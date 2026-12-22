import json
import os
import subprocess
import time
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from sources.constants import STORE_TIME_FORMAT, WATCH_JSON_SCHEMA_VERSION
from sources.engine.api import CheckOptions, CheckReport, check_project, hide_below
from sources.engine.outcome import counts_toward_failure
from sources.enums import ExitCode, NotifyOn, OutputFormat, ReportFormat, SeverityLevel
from sources.errors.base import JccsError, error_message
from sources.errors.environment import ProjectEnvironmentError
from sources.integrations.notify.notifier import Notifier, should_notify
from sources.outputs.registry import render_report
from sources.outputs.report import write_atomically
from sources.outputs.terminal.style import Style
from sources.services import Services
from sources.subcommands.check.handler import (
    CheckSettings,
    check_render_options,
    check_report_view,
    render_check_report,
    write_run_status,
)
from sources.utils.logging import RunLog
from sources.watch.screen import Screen


# Footer of a frame on a terminal.
FOOTER: str = "watching {count} files - r + Enter to run, q + Enter to quit, Ctrl-C to stop"


@dataclass(frozen=True, slots=True)
class WatchSettings:
    """
        Everything a watch session needs besides the check flags (plan 14, section 4.1), once the flags, the
        project config, the global config and the defaults are merged.
        (dataclass)

        Attributes
        ----------
        interval : float
            Seconds between two polls.
        debounce : float
            Quiet seconds before a run.
        clear : bool
            Whether frames redraw the screen (alternate screen) on a terminal.
        notify : bool
            Whether desktop notifications are sent.
        notify_on : NotifyOn
            When to notify.
        on_change : str | None
            Hook command, or None.
        min_severity : SeverityLevel
            Lowest severity shown.
    """

    interval: float
    debounce: float
    clear: bool
    notify: bool
    notify_on: NotifyOn
    on_change: str | None
    min_severity: SeverityLevel


@dataclass(frozen=True, slots=True)
class RunOutcome:
    """
        Result of one run of a watch session.
        (dataclass)

        Attributes
        ----------
        number : int
            Run number, from 1.
        started : float
            Unix time of the start.
        duration : float
            Seconds.
        changed : tuple[str, ...]
            Paths seen changed since the previous run.
        report : CheckReport | None
            Shown report (after --min-severity), or None for an error run.
        error : JccsError | None
            Error of an error run.
        new : int
            Shown findings new since the previous successful run.
        fixed : int
            Shown findings gone since the previous successful run, those now suppressed left out.
        exit_code : ExitCode
            Exit code the check would have.
        suppressed : int
            Shown findings of the previous successful run that an inline directive now suppresses (plan 25,
            section 7.6).
    """

    number: int
    started: float
    duration: float
    changed: tuple[str, ...]
    report: CheckReport | None
    error: JccsError | None
    new: int
    fixed: int
    exit_code: ExitCode
    suppressed: int = 0


def _fingerprints(report: CheckReport) -> frozenset[str]:
    """
        Fingerprints of the diagnostics of a report.

        Parameters
        ----------
        report : CheckReport
            The report.

        Returns
        ----------
        frozenset[str]
            The fingerprints.
    """
    return frozenset(item.fingerprint for item in report.result.diagnostics)


def _counted(report: CheckReport) -> frozenset[str]:
    """
        Fingerprints of the diagnostics that count toward failure.

        Parameters
        ----------
        report : CheckReport
            The report (before the display filters).

        Returns
        ----------
        frozenset[str]
            The fingerprints.
    """
    return frozenset(item.fingerprint for item in report.result.diagnostics if counts_toward_failure(item, report.fail_on, report.strict_heuristics))


def fingerprints(report: CheckReport) -> frozenset[str]:
    """
        Fingerprints of the shown diagnostics of a report (plan 14, section 2.6).

        Parameters
        ----------
        report : CheckReport
            The shown report.

        Returns
        ----------
        frozenset[str]
            The fingerprints.
    """
    return _fingerprints(report)


def counted_fingerprints(report: CheckReport) -> frozenset[str]:
    """
        Fingerprints of the diagnostics that count toward failure (plan 14, section 2.6).

        Parameters
        ----------
        report : CheckReport
            The analysed report.

        Returns
        ----------
        frozenset[str]
            The fingerprints.
    """
    return _counted(report)


def new_and_fixed(shown_before: frozenset[str] | None, shown: frozenset[str]) -> tuple[int, int]:
    """
        Shown findings new and gone since the previous successful run (plan 14, section 2.6); both 0 on the first.

        Parameters
        ----------
        shown_before : frozenset[str] | None
            Shown fingerprints of the previous successful run, None before the first one.
        shown : frozenset[str]
            Shown fingerprints of this run.

        Returns
        ----------
        tuple[int, int]
            New and fixed counts.
    """
    if shown_before is None:
        return 0, 0
    return len(shown - shown_before), len(shown_before - shown)


def new_fixed_suppressed(shown_before: frozenset[str] | None, shown: frozenset[str], suppressed: frozenset[str]) -> tuple[int, int, int]:
    """
        New, fixed and suppressed counts since the previous successful run, with the rule of `--since-last` (plan 25,
        section 7.6): a finding gone because a directive now suppresses it counts in `suppressed`, never in `fixed`;
        all 0 on the first run.

        Parameters
        ----------
        shown_before : frozenset[str] | None
            Shown fingerprints of the previous successful run, None before the first one.
        shown : frozenset[str]
            Shown fingerprints of this run.
        suppressed : frozenset[str]
            Fingerprints of the suppressed diagnostics of this run.

        Returns
        ----------
        tuple[int, int, int]
            New, fixed and suppressed counts.
    """
    if shown_before is None:
        return 0, 0, 0
    gone: frozenset[str] = shown_before - shown
    hidden: int = len(gone & suppressed)
    return len(shown - shown_before), len(gone) - hidden, hidden


def notification(root: Path, mode: NotifyOn, number: int, counted_before: frozenset[str] | None,
                 counted: frozenset[str] | None, last_error: bool, last_passed: bool | None, exit_code: ExitCode,
                 error_text: str | None) -> tuple[str, str, bool] | None:
    """
        Desktop notification of a run (plan 14, section 3.3): whether `--notify-on` asks for one, its title, body and
        urgency.

        Parameters
        ----------
        root : Path
            Project root (the title names it).
        mode : NotifyOn
            `--notify-on`.
        number : int
            Run number, from 1.
        counted_before : frozenset[str] | None
            Counted fingerprints of the previous successful run.
        counted : frozenset[str] | None
            Counted fingerprints of this run, None for an error run.
        last_error : bool
            Whether the previous run was an error run.
        last_passed : bool | None
            Verdict of the previous successful run.
        exit_code : ExitCode
            Exit code of this run.
        error_text : str | None
            First line of the error of an error run.

        Returns
        ----------
        tuple[str, str, bool] | None
            Title, body and critical urgency, or None when nothing is sent.
    """
    first: bool = number == 1
    if not should_notify(mode, first, counted_before, counted, last_error, counted is None):
        return None
    title: str = f"JCCS: {root.name}"
    if counted is None:
        return title, "Error - " + (error_text or ""), False
    before: frozenset[str] = counted_before or frozenset()
    parts: list[str] = [part for part in (f"{len(counted - before)} new" if counted - before and not first else "",
                                          f"{len(before - counted)} fixed" if before - counted and not first else "") if part]
    passed: bool = exit_code is ExitCode.OK
    verdict: str = "PASSED" if passed else "FAILED"
    body: str = "Clean - PASSED" if not counted and passed else ", ".join(parts) + (" - " if parts else "") + f"{len(counted)} findings ({verdict})"
    return title, body, last_passed is True and not passed


def hook_runs(exit_code: ExitCode) -> bool:
    """
        Whether `--on-change` runs after a run (plan 14, section 2.9): not after an exit 1 to 4.

        Parameters
        ----------
        exit_code : ExitCode
            Exit code of the run.

        Returns
        ----------
        bool
            True after exit 0 or 84.
    """
    return exit_code in (ExitCode.OK, ExitCode.FINDINGS)


def hook_environment(base: Mapping[str, str], exit_code: ExitCode, counted: int, new: int, fixed: int) -> dict[str, str]:
    """
        Environment of the `--on-change` command (plan 14, section 2.9).

        Parameters
        ----------
        base : Mapping[str, str]
            Environment it starts from.
        exit_code : ExitCode
            Exit code of the run.
        counted : int
            Counted findings.
        new : int
            New shown findings.
        fixed : int
            Fixed shown findings.

        Returns
        ----------
        dict[str, str]
            The environment, with JCCS_EXIT, JCCS_COUNTED, JCCS_NEW and JCCS_FIXED.
    """
    return {**base, "JCCS_EXIT": str(int(exit_code)), "JCCS_COUNTED": str(counted), "JCCS_NEW": str(new), "JCCS_FIXED": str(fixed)}


def run_json_line(number: int, started: float, duration: float, changed: tuple[str, ...], exit_code: ExitCode, new: int,
                  fixed: int, report: CheckReport | None, error_text: str | None, check_settings: CheckSettings, suppressed: int = 0) -> dict[str, Any]:
    """
        JSON object of a run (plan 14, section 2.10): `run` with the JSON report, or `error` with the message.

        Parameters
        ----------
        number : int
            Run number.
        started : float
            Unix time of the start.
        duration : float
            Seconds.
        changed : tuple[str, ...]
            Paths seen changed.
        exit_code : ExitCode
            Exit code of the run.
        new : int
            New shown findings.
        fixed : int
            Fixed shown findings.
        report : CheckReport | None
            Shown report, None for an error run.
        error_text : str | None
            First line of the error of an error run.
        check_settings : CheckSettings
            Output settings (explanations, summary).
        suppressed : int
            Findings of the previous run now suppressed by an inline directive (plan 25, section 7.6).

        Returns
        ----------
        dict[str, Any]
            The object.
    """
    stamp: str = datetime.fromtimestamp(started, timezone.utc).strftime(STORE_TIME_FORMAT)
    if report is None:
        return {"schema_version": WATCH_JSON_SCHEMA_VERSION, "kind": "error", "run": number, "started_at": stamp,
                "exit_code": int(exit_code), "message": error_text or ""}
    view = check_report_view(report, check_settings)
    rendered: dict[str, Any] = json.loads(render_report(view, ReportFormat.JSON, check_render_options(check_settings)))
    return {"schema_version": WATCH_JSON_SCHEMA_VERSION, "kind": "run", "run": number, "started_at": stamp,
            "duration_ms": int(duration * 1000), "changed": list(changed), "exit_code": int(exit_code),
            "new": new, "fixed": fixed, "suppressed": suppressed, "report": rendered}


def stop_json_line(runs: int) -> dict[str, Any]:
    """
        JSON object written when a session stops (plan 14, section 2.10).

        Parameters
        ----------
        runs : int
            Runs done.

        Returns
        ----------
        dict[str, Any]
            The object.
    """
    return {"schema_version": WATCH_JSON_SCHEMA_VERSION, "kind": "stop", "runs": runs}


def write_report_targets(report: CheckReport, check_settings: CheckSettings, cwd: Path) -> list[tuple[str, str]]:
    """
        Rewrite every `--report` file of a run atomically (plan 14, section 2.11).

        Parameters
        ----------
        report : CheckReport
            The shown report.
        check_settings : CheckSettings
            Output settings with the report targets.
        cwd : Path
            Directory the target paths are relative to.

        Returns
        ----------
        list[tuple[str, str]]
            (path, first line of the reason) of each write that failed.
    """
    failures: list[tuple[str, str]] = []
    if not check_settings.reports:
        return failures
    view = check_report_view(report, check_settings)
    for target in check_settings.reports:
        content: str = render_report(view, target.format, check_render_options(check_settings))
        try:
            write_atomically(cwd / target.path, content)
        except ProjectEnvironmentError as error:
            failures.append((target.path, error_message(error).splitlines()[0]))
    return failures


@dataclass(slots=True)
class WatchSession:
    """
        State of a `jccs watch` session across its runs (plan 14, sections 2.5 to 2.11): run counter, reference sets of
        the previous successful run, the screen, the notifier and the session log.
        (dataclass)

        Attributes
        ----------
        services : Services
            Process seams.
        start : Path
            Directory the project is discovered from.
        root : Path
            Project root.
        settings : WatchSettings
            Watch settings.
        check_settings : CheckSettings
            Output settings of each run (format, level, reports, explain).
        options : Callable[[], CheckOptions]
            Builds the check options of a run (`--changed-only` is recomputed each time).
        screen : Screen
            Terminal output.
        style : Style
            Colours of the header and the footer.
        log : RunLog
            Log of the session (one file per session).
        notifier : Notifier | None
            Desktop notifications, or None.
        terminal : bool
            Whether stdout is a terminal (footer shown).
        runs : int
            Runs done.
        shown_before : frozenset[str] | None
            Shown fingerprints of the previous successful run.
        counted_before : frozenset[str] | None
            Counted fingerprints of the previous successful run.
        last_error : bool
            Whether the previous run was an error run.
        last_passed : bool | None
            Verdict of the previous successful run.
        watched : int
            Number of polled files, for the footer.
        warn : Callable[[str], None]
            Prints a warning on stderr.
    """

    services: Services
    start: Path
    root: Path
    settings: WatchSettings
    check_settings: CheckSettings
    options: Callable[[], CheckOptions]
    screen: Screen
    style: Style
    log: RunLog
    notifier: Notifier | None = None
    terminal: bool = False
    runs: int = 0
    shown_before: frozenset[str] | None = None
    counted_before: frozenset[str] | None = None
    last_error: bool = False
    last_passed: bool | None = None
    watched: int = 0
    warn: Callable[[str], None] = field(default=lambda text: None)

    @property
    def json_lines(self) -> bool:
        """
            Whether each run is one JSON line (`-f json`).

            Returns
            ----------
            bool
                True for JSON lines.
        """
        return self.check_settings.output_format is OutputFormat.JSON

    def run(self, changed: tuple[str, ...] = ()) -> RunOutcome:
        """
            One run (plan 14, section 2.5): check, render, status file, report files, notification, hook. An error of
            the check is a run result, never a stop of the session (WATCH-05).

            Parameters
            ----------
            changed : tuple[str, ...]
                Paths seen changed since the previous run.

            Returns
            ----------
            RunOutcome
                The result.
        """
        self.runs += 1
        started: float = time.time()
        clock: float = time.monotonic()
        options: CheckOptions | None = None
        try:
            options = self.options()
            analysed: CheckReport = check_project(self.start, options)
        except JccsError as error:
            outcome: RunOutcome = RunOutcome(self.runs, started, time.monotonic() - clock, changed, None, error, 0, 0, error.exit_code)
            self.log.log("ERROR", f"run {self.runs}: {error_message(error).splitlines()[0]}", scope="watch")
            if options is not None:
                write_run_status(self.root, options, self.check_settings, None)
            self._render(outcome)
            self._notify(None, outcome)
            self.last_error = True
            return outcome
        report: CheckReport = hide_below(analysed, self.settings.min_severity)
        shown: frozenset[str] = _fingerprints(report)
        counted: frozenset[str] = _counted(analysed)
        new, fixed, suppressed = new_fixed_suppressed(self.shown_before, shown, frozenset(item.fingerprint for item in analysed.result.suppressed))
        outcome = RunOutcome(self.runs, started, time.monotonic() - clock, changed, report, None, new, fixed, analysed.exit_code, suppressed)
        self.log.log("INFO", f"run {self.runs}: {analysed.outcome.reason} (workers: {analysed.workers})", scope="watch")
        write_run_status(analysed.root, options, self.check_settings, analysed)
        self._render(outcome)
        self._write_reports(report)
        self._notify(counted, outcome)
        self._hook(outcome, len(counted))
        self.shown_before = shown
        self.counted_before = counted
        self.last_error = False
        self.last_passed = analysed.exit_code is ExitCode.OK
        return outcome

    def header(self, outcome: RunOutcome) -> str:
        """
            Header line of a frame: `jccs watch  <root>  run #N  HH:MM:SS  0.41 s`.

            Parameters
            ----------
            outcome : RunOutcome
                The run.

            Returns
            ----------
            str
                The line.
        """
        moment: str = datetime.fromtimestamp(outcome.started).strftime("%H:%M:%S")
        return f"{self.style.bold('jccs watch')}  {self.root}  run #{outcome.number}  {moment}  {outcome.duration:.2f} s"

    def frame(self, outcome: RunOutcome, footer: bool = True) -> str:
        """
            Text of one frame (plan 14, section 2.7): header, report or error, `New/Fixed` line (with `Suppressed`
            when a directive hid findings since the previous run, plan 25), footer.

            Parameters
            ----------
            outcome : RunOutcome
                The run.
            footer : bool
                Whether the footer is added (terminal only).

            Returns
            ----------
            str
                The frame, ending with a newline.
        """
        lines: list[str] = [self.header(outcome), ""]
        if outcome.report is None:
            assert outcome.error is not None
            lines.append(self.style.error("error") + ": " + error_message(outcome.error).splitlines()[0])
            lines.append("waiting for a change...")
        else:
            body: str = render_check_report(outcome.report, self.check_settings, self.services)
            lines.append(body.rstrip("\n"))
            first: str = "  (first run)" if outcome.number == 1 or self.shown_before is None else ""
            hidden: str = f"  Suppressed: {outcome.suppressed}" if outcome.suppressed else ""
            lines.append(f"New: {outcome.new}  Fixed: {outcome.fixed}{hidden}{first}")
        if footer and self.terminal:
            lines.append(self.style.dim(FOOTER.format(count=self.watched)))
        return "\n".join(lines) + "\n"

    def _render(self, outcome: RunOutcome) -> None:
        """
            Show a run: a frame on the screen, or one JSON line.

            Parameters
            ----------
            outcome : RunOutcome
                The run.

            Returns
            ----------
            None
                Nothing.
        """
        if self.json_lines:
            self.services.stdout.write(json.dumps(self.json_line(outcome), separators=(", ", ": ")) + "\n")
            self.services.stdout.flush()
            return
        frame: str = self.frame(outcome)
        self.screen.draw(frame if self.screen.active or outcome.number == 1 else "\n" + frame)

    def json_line(self, outcome: RunOutcome) -> dict[str, Any]:
        """
            JSON object of a run (plan 14, section 2.10).

            Parameters
            ----------
            outcome : RunOutcome
                The run.

            Returns
            ----------
            dict[str, Any]
                The object.
        """
        error_text: str | None = error_message(outcome.error).splitlines()[0] if outcome.error is not None else None
        return run_json_line(outcome.number, outcome.started, outcome.duration, outcome.changed, outcome.exit_code, outcome.new,
                             outcome.fixed, outcome.report, error_text, self.check_settings, outcome.suppressed)

    def _write_reports(self, report: CheckReport) -> None:
        """
            Rewrite every `--report` file (plan 14, section 2.11); a failed write is a warning.

            Parameters
            ----------
            report : CheckReport
                The shown report.

            Returns
            ----------
            None
                Nothing.
        """
        for path, reason in write_report_targets(report, self.check_settings, self.services.cwd):
            self.warn(f"--report {path} not written: {reason}")

    def _notify(self, counted: frozenset[str] | None, outcome: RunOutcome) -> None:
        """
            Send the desktop notification of a run when `--notify-on` asks for it (plan 14, section 3.3).

            Parameters
            ----------
            counted : frozenset[str] | None
                Counted fingerprints of the run, or None for an error run.
            outcome : RunOutcome
                The run.

            Returns
            ----------
            None
                Nothing.
        """
        if self.notifier is None:
            return
        error_text: str | None = error_message(outcome.error).splitlines()[0] if outcome.error is not None else None
        sent: tuple[str, str, bool] | None = notification(self.root, self.settings.notify_on, outcome.number, self.counted_before, counted,
                                                          self.last_error, self.last_passed, outcome.exit_code, error_text)
        if sent is None:
            return
        for warning in self.notifier.send(*sent):
            self.warn(warning)

    def _hook(self, outcome: RunOutcome, counted: int) -> None:
        """
            Run `--on-change` after a run (plan 14, section 2.9), not after an exit 1 to 4; its output is captured, then
            written to stdout (to stderr with `-f json`, so stdout stays JSON lines) and its errors to stderr. A failure
            is a warning.

            Parameters
            ----------
            outcome : RunOutcome
                The run.
            counted : int
                Counted findings.

            Returns
            ----------
            None
                Nothing.
        """
        command: str | None = self.settings.on_change
        if command is None or not hook_runs(outcome.exit_code):
            return
        env: dict[str, str] = hook_environment({**os.environ, **self.services.env}, outcome.exit_code, counted, outcome.new, outcome.fixed)
        try:
            completed = subprocess.run(["/bin/sh", "-c", command], cwd=self.root, stdin=subprocess.DEVNULL, capture_output=True, env=env, check=False)
        except OSError as error:
            self.warn(f"--on-change could not start: {error.strerror or error}")
            return
        output: str = completed.stdout.decode("utf-8", "replace")
        (self.services.stderr if self.json_lines else self.services.stdout).write(output)
        self.services.stderr.write(completed.stderr.decode("utf-8", "replace"))
        if completed.returncode != 0:
            self.warn(f"--on-change exited with {completed.returncode}")

    def stop(self) -> None:
        """
            End the session: the `stop` JSON line, or the normal screen back with the last frame (without the footer).

            Returns
            ----------
            None
                Nothing.
        """
        if self.json_lines:
            self.services.stdout.write(json.dumps(stop_json_line(self.runs)) + "\n")
            self.services.stdout.flush()
        else:
            self.screen.stop(self.screen.last_frame.rsplit("\n", 2)[0] + "\n" if self.terminal and self.screen.last_frame else None)
        self.log.log("INFO", f"watch stopped after {self.runs} run(s)", scope="watch")
        self.log.close()
