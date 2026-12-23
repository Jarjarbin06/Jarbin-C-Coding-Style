import io
import json
import os
import pty
import queue
import re
import subprocess
import threading
import time
from collections.abc import Callable, Iterator, Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from types import MappingProxyType
from typing import Any

from sources.constants import (
    DOCTOR_LEVEL_CONFIRM,
    INSTALL_ROOT,
    LOG_DIRECTORY_NAME,
    LOG_LOAD_LIMIT,
    NO_UPDATE_CHECK_VARIABLE,
    PROGRAM_NAME,
    PROGRAM_VERSION,
    PROJECT_DIRECTORY_NAME,
    REPORT_SCHEMA_FILE,
    ROOT_COMMAND,
    STATUS_PASSED,
    UI_DEPENDENCIES,
)
from sources.enums import DoctorGroup, DoctorStatus, ExitCode, PromptShell, PromptSymbols, Shell
from sources.errors.base import JccsError
from sources.services import Services
from sources.ui.backend.core import CoreBackend
from sources.ui.children import ChildLauncher, ChildOutcome, ChildProcess, child_job_result, run_child
from sources.ui.jobs import JobContext, JobResult


# Pattern of a per-test line of `jccs test` (`[ 12/499] PASS  <id>  (1.2 ms)`), ANSI removed (ui/09 UIS-09).
PROGRESS_LINE: re.Pattern[str] = re.compile(r"^\[\s*(\d+)/(\d+)\]\s+(PASS|FAIL|ERROR)\s+(\S+)\s+\(([\d.]+) ms\)\s*$")

# ANSI escape sequences, removed before parsing child output.
ANSI_SEQUENCE: re.Pattern[str] = re.compile(r"\x1b\[[0-9;?]*[A-Za-z]")

# Status of a parsed progress line, by its label.
PROGRESS_STATUSES: MappingProxyType[str, str] = MappingProxyType({"PASS": "passed", "FAIL": "failed", "ERROR": "error"})

# Prefix and suffix of the crash logs of `jccs ui` (plan 17 section 10).
CRASH_LOG_PREFIX: str = "ui-"
CRASH_LOG_SUFFIX: str = ".log"

# Prefix of the repair logs of `doctor --fix` (plan 16 section 4.7).
DOCTOR_LOG_PREFIX: str = "doctor-"

# Counted findings shown in the `fail` preview of the prompt segment (ui/09 section 7.3).
PREVIEW_COUNTED: str = "12"

# Seconds older than the stale limit used for the stale preview of the prompt segment.
PREVIEW_STALE_AGE: int = 2 * 3600

# Prefix of the error and hint lines a jccs child prints on stderr (plan 02 section 8).
ERROR_PREFIX: str = f"{PROGRAM_NAME}: error: "
HINT_PREFIX: str = "hint: "


@dataclass(slots=True)
class DoctorRun:
    """
        One doctor job (ui/09 section 3): what was asked, the results as they come, the repairs.
        (dataclass)

        Attributes
        ----------
        groups : tuple[DoctorGroup, ...]
            Groups run, in run order.
        offline : bool
            Whether `--offline` was given.
        fix : bool
            Whether the repairs are applied (`--fix -y`).
        root : Path | None
            Project root (`-r`), None outside a project.
        results : list[Any]
            CheckResult objects, appended group by group.
        repairs : list[dict[str, str]]
            Repairs applied (id, action, result, message).
        log : Path | None
            Repair log written, if any.
        done_groups : int
            Groups finished.
        error : str | None
            Message of a refused run (`-r` not a directory).
    """

    groups: tuple[DoctorGroup, ...]
    offline: bool
    fix: bool
    root: Path | None
    results: list[Any] = field(default_factory=list)
    repairs: list[dict[str, str]] = field(default_factory=list)
    log: Path | None = None
    done_groups: int = 0
    error: str | None = None

    def counts(self) -> dict[str, int]:
        """
            Counts by status and of the repairable results (the `summary` of `doctor --json`).

            Returns
            ----------
            dict[str, int]
                ok, warning, error, skipped, fixable.
        """
        from sources.subcommands.doctor.handler import summary

        return summary(list(self.results))


@dataclass(frozen=True, slots=True)
class UpdateInfo:
    """
        Local update state of the installation, read without network (ui/09 UIS-05).
        (dataclass)

        Attributes
        ----------
        current : str
            Running version.
        method : str
            Install method (`git`, `pypi`, `github-release`, `unknown`).
        installer : str | None
            pipx, uv or pip for a PyPI install.
        location : Path
            Install location.
        problem : str | None
            Why JCCS cannot update itself, None when it can.
        channel : str
            Remembered channel.
        pinned : str | None
            Pinned version.
        previous : str | None
            Version a rollback restores.
        manual : str
            Command to install the running version by hand (`manual_command`).
    """

    current: str
    method: str
    installer: str | None
    location: Path
    problem: str | None
    channel: str
    pinned: str | None
    previous: str | None
    manual: str


@dataclass(frozen=True, slots=True)
class TestProgress:
    """
        One per-test line of a running self-test (ui/09 section 5.3).
        (dataclass)

        Attributes
        ----------
        index : int
            1-based position.
        total : int
            Tests that run.
        status : str
            passed, failed or error.
        id : str
            Test id.
        duration_ms : float
            Duration.
    """

    index: int
    total: int
    status: str
    id: str
    duration_ms: float


@dataclass(frozen=True, slots=True)
class LogEntry:
    """
        One log file of System > Logs (ui/09 section 8.1).
        (dataclass)

        Attributes
        ----------
        path : Path
            The file.
        source : str
            `project` or `global`.
        kind : str
            `run`, `json`, `doctor`, `crash` or `other`.
        size : int
            Size in bytes (0 when unreadable).
        modified : float
            Modification time (0 when unreadable).
        error : str | None
            Why it cannot be read, None when it can.
    """

    path: Path
    source: str
    kind: str
    size: int
    modified: float
    error: str | None = None


class _PtyChild(ChildProcess):
    """
        Child whose stdout is a pipe and whose stderr is a pseudo-terminal (ui/09 UIS-09), so that `jccs test -o`
        streams its per-test lines there.
    """

    def __init__(self, process: subprocess.Popen[str], master: int) -> None:
        """
            Wrap a process.

            Parameters
            ----------
            process : subprocess.Popen[str]
                The process.
            master : int
                Master side of the stderr pseudo-terminal.

            Returns
            ----------
            None
                Nothing.
        """
        self._process: subprocess.Popen[str] = process
        self._master: int = master

    def lines(self) -> Iterator[tuple[str, str]]:
        """
            Output lines of both streams, merged in arrival order (`\\r` of the terminal removed).

            Returns
            ----------
            Iterator[tuple[str, str]]
                (stream, line) pairs.
        """
        lines: queue.Queue[tuple[str, str] | None] = queue.Queue()

        def pump_stdout() -> None:
            assert self._process.stdout is not None
            for line in iter(self._process.stdout.readline, ""):
                lines.put(("stdout", line.rstrip("\n")))
            lines.put(None)

        def pump_stderr() -> None:
            pending: str = ""
            while True:
                try:
                    chunk: bytes = os.read(self._master, 4096)
                except OSError:
                    break
                if not chunk:
                    break
                pending += chunk.decode("utf-8", "replace")
                while "\n" in pending:
                    line, pending = pending.split("\n", 1)
                    lines.put(("stderr", line.rstrip("\r")))
            if pending:
                lines.put(("stderr", pending.rstrip("\r")))
            try:
                os.close(self._master)
            except OSError:
                pass
            lines.put(None)

        threading.Thread(target=pump_stdout, daemon=True).start()
        threading.Thread(target=pump_stderr, daemon=True).start()
        open_streams: int = 2
        while open_streams:
            item: tuple[str, str] | None = lines.get()
            if item is None:
                open_streams -= 1
                continue
            yield item

    def send_signal(self, number: int) -> None:
        """
            Send a signal to the process group of the child.

            Parameters
            ----------
            number : int
                The signal.

            Returns
            ----------
            None
                Nothing.
        """
        try:
            os.killpg(self._process.pid, number)
        except (ProcessLookupError, PermissionError):
            pass

    def wait(self, timeout: float | None = None) -> int | None:
        """
            Wait for the end of the child.

            Parameters
            ----------
            timeout : float | None
                Seconds.

            Returns
            ----------
            int | None
                The exit code, or None on timeout.
        """
        try:
            return self._process.wait(timeout)
        except subprocess.TimeoutExpired:
            return None


class PtyChildLauncher(ChildLauncher):
    """
        Launcher of the self-test child: stderr on a pseudo-terminal (ui/09 UIS-09), stdout a pipe, stdin
        `/dev/null`, a new session (UIE-20).
        (ChildLauncher -> PtyChildLauncher)
    """

    def launch(self, command: Sequence[str], env: Mapping[str, str], cwd: Path) -> ChildProcess:
        """
            Start a child.

            Parameters
            ----------
            command : Sequence[str]
                Full command.
            env : Mapping[str, str]
                Environment.
            cwd : Path
                Working directory.

            Returns
            ----------
            ChildProcess
                The child.
        """
        master, slave = pty.openpty()
        try:
            process: subprocess.Popen[str] = subprocess.Popen(
                list(command), env={**env, NO_UPDATE_CHECK_VARIABLE: "1"}, cwd=cwd, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=slave,
                text=True, encoding="utf-8", errors="replace", start_new_session=True,
            )
        except BaseException:
            os.close(master)
            raise
        finally:
            os.close(slave)
        return _PtyChild(process, master)


def strip_ansi(text: str) -> str:
    """
        A line without its ANSI sequences.

        Parameters
        ----------
        text : str
            The line.

        Returns
        ----------
        str
            The plain text.
    """
    return ANSI_SEQUENCE.sub("", text)


def parse_progress(line: str) -> TestProgress | None:
    """
        A per-test line of `jccs test` (`render.result_line`), None for any other line.

        Parameters
        ----------
        line : str
            The line, with or without ANSI sequences.

        Returns
        ----------
        TestProgress | None
            The parsed line.
    """
    match: re.Match[str] | None = PROGRESS_LINE.match(strip_ansi(line).strip())
    if match is None:
        return None
    return TestProgress(int(match.group(1)), int(match.group(2)), PROGRESS_STATUSES[match.group(3)], match.group(4), float(match.group(5)))


def child_error(lines: Sequence[str]) -> tuple[str, str | None]:
    """
        Message and hint of a failed jccs child, from its stderr lines (`jccs: error: ...`, `hint: ...`).

        Parameters
        ----------
        lines : Sequence[str]
            stderr lines.

        Returns
        ----------
        tuple[str, str | None]
            The message (the last lines when no error line exists) and the hint.
    """
    plain: list[str] = [strip_ansi(line) for line in lines]
    message: str | None = None
    hints: list[str] = []
    for line in plain:
        if line.startswith(ERROR_PREFIX):
            message, hints = line[len(ERROR_PREFIX):], []
        elif line.startswith(HINT_PREFIX) and message is not None:
            hints.append(line[len(HINT_PREFIX):])
    if message is None:
        tail: list[str] = [line for line in plain if line.strip()][-5:]
        return ("\n".join(tail) or "no output"), None
    return message, ("\n".join(hints) or None)


class SystemBackend:
    """
        Calls of the system screens to JCCS code (ui/09-system.md, ui/02 section 10): doctor, update, self-test,
        info, shell completion and prompt, logs. The update seams (`fetch`, `runner`, `build`, `target`) are None in
        production; tests set them so that no network is used.

        Attributes
        ----------
        services : Services
            Seams of the UI process.
        core : CoreBackend
            Shell calls (child jobs, command lines).
        fetch : Any
            HTTP fetcher of the in-process update reads (None: the network).
        runner : Any
            Command runner of the in-process update calls (None: subprocess).
        build : Any
            Build information (None: detected).
        target : Any
            Install target (None: detected).
        fetch_calls : int
            Number of network reads started by this backend (UIS-03 checks).
        addons : Any
            Installed addon distributions seen by the update confirmation (None: `installed_addons()`).
    """

    def __init__(self, services: Services, core: CoreBackend) -> None:
        """
            Create the backend.

            Parameters
            ----------
            services : Services
                Seams of the UI process.
            core : CoreBackend
                Shell calls.

            Returns
            ----------
            None
                Nothing.
        """
        self.services: Services = services
        self.core: CoreBackend = core
        self.fetch: Any = None
        self.runner: Any = None
        self.build: Any = None
        self.target: Any = None
        self.fetch_calls: int = 0
        self.addons: Any = None

    # ------------------------------------------------------------------ doctor

    def doctor_argv(self, root: Path | None, groups: Sequence[DoctorGroup], offline: bool, fix: bool = False, as_json: bool = False) -> tuple[str, ...]:
        """
            Equivalent command line of a doctor run (ui/09 section 3.2).

            Parameters
            ----------
            root : Path | None
                Project root (`-r`).
            groups : Sequence[DoctorGroup]
                Groups; every group is no `--only`.
            offline : bool
                `--offline`.
            fix : bool
                `--fix -y --no-install`: the UI never runs a `confirm` repair (plan 29, section 5).
            as_json : bool
                `--json`.

            Returns
            ----------
            tuple[str, ...]
                The arguments.
        """
        argv: list[str] = ["doctor"]
        if root is not None:
            argv += ["-r", str(root)]
        if set(groups) != set(DoctorGroup):
            for group in DoctorGroup:
                if group in groups:
                    argv += ["--only", group.value]
        if offline:
            argv.append("--offline")
        if as_json:
            argv.append("--json")
        if fix:
            argv += ["--fix", "-y", "--no-install"]
        return tuple(argv)

    def doctor_body(self, run: DoctorRun) -> Callable[[JobContext], JobResult]:
        """
            Body of a doctor job: `run_checks` group by group (progress: groups done / total, current group), and
            with `fix` the repairs, the repair log and the checks again (plan 16 section 4.7, UIJ-07).

            Parameters
            ----------
            run : DoctorRun
                What to run; filled as the job goes.

            Returns
            ----------
            Callable[[JobContext], JobResult]
                The body; the exit code is the one of `jccs doctor` (4 with an error result).
        """
        def body(context: JobContext) -> JobResult:
            from sources.application import report_error
            from sources.setup.doctor import CheckResult, run_checks
            from sources.subcommands.doctor.handler import apply_repairs, doctor_context, write_repair_log

            services: Services = context.services
            try:
                doctor = doctor_context(services, run.root or services.cwd, run.root is not None, run.offline)
            except JccsError as error:
                report_error(services, error)
                run.error = str(error.args[0]) if error.args else type(error).__name__
                return JobResult(error.exit_code, run)
            total: int = len(run.groups)

            def check_all() -> None:
                run.results.clear()
                run.done_groups = 0
                for index, group in enumerate(run.groups):
                    context.progress(group.value, index, total)
                    run.results.extend(run_checks(doctor, [group]))
                    run.done_groups = index + 1
                context.progress("done", total, total)
            check_all()
            if run.fix:
                todo: list[CheckResult] = [result for result in run.results if result.fixable]
                for result in run.results:
                    if result.level == DOCTOR_LEVEL_CONFIRM and result.repair is not None:
                        services.stderr.write(f"not offered (--no-install): {result.repair.action}\n")
                if todo:
                    for result in todo:
                        assert result.repair is not None
                        services.stderr.write(f"repair: {result.repair.action}\n")
                    run.repairs = apply_repairs(todo, services)
                    run.log = write_repair_log(doctor, run.repairs)
                    check_all()
                else:
                    services.stderr.write("Nothing to repair.\n")
            from sources.outputs.terminal.style import Style
            from sources.subcommands.doctor.handler import render_text

            services.stdout.write(render_text(list(run.results), run.root, Style(services.color_enabled(services.stdout))))
            failed: bool = any(result.status is DoctorStatus.ERROR for result in run.results)
            return JobResult(ExitCode.ENVIRONMENT if failed else ExitCode.OK, run)
        return body

    def doctor_json(self, run: DoctorRun) -> str:
        """
            `doctor --json` text of a run (plan 16 section 4.5), rendered by the function the command uses.

            Parameters
            ----------
            run : DoctorRun
                The run.

            Returns
            ----------
            str
                The JSON text.
        """
        from sources.subcommands.doctor.handler import render_json

        return render_json(list(run.results), run.root, run.offline, list(run.groups), run.repairs)

    def doctor_entry_json(self, result: Any) -> str:
        """
            JSON entry of one doctor result (the `checks` item of `doctor --json`).

            Parameters
            ----------
            result : Any
                A CheckResult.

            Returns
            ----------
            str
                The JSON text.
        """
        entry: dict[str, Any] = {"id": result.id, "group": result.group.value, "status": result.status.value, "message": result.message,
                                 "hint": result.hint or None, "fixable": result.fixable, "details": result.details}
        return json.dumps(entry, indent=2) + "\n"

    # ------------------------------------------------------------------ update

    def _update_parts(self, services: Services) -> tuple[Any, Any]:
        """
            Build information and install target of the running JCCS (seams first).

            Parameters
            ----------
            services : Services
                Seams.

            Returns
            ----------
            tuple[Any, Any]
                BuildInfo and InstallTarget.
        """
        from sources.integrations.update.installers import detect_install
        from sources.utils.build_info import collect_build_info

        build: Any = self.build or collect_build_info()
        return build, self.target or detect_install(build.source, INSTALL_ROOT)

    def update_info(self, services: Services) -> UpdateInfo:
        """
            Install target and update state, read from local files only (ui/09 UIS-05).

            Parameters
            ----------
            services : Services
                Seams (environment for the state directory).

            Returns
            ----------
            UpdateInfo
                The information.
        """
        from sources.integrations.update.installers import manual_command
        from sources.integrations.update.releases import parse_release_version
        from sources.integrations.update.state import load_state, state_directory

        build, target = self._update_parts(services)
        version: Any = parse_release_version(build.version) or parse_release_version(PROGRAM_VERSION)
        current: str = version.text if version is not None else PROGRAM_VERSION
        state: Any = load_state(state_directory(services.env))
        return UpdateInfo(current, target.method, target.installer, target.location, target.problem, state.channel, state.pinned,
                          state.previous.version if state.previous is not None else None, manual_command(target, current))

    def update_manual(self, info: UpdateInfo, version: str) -> str:
        """
            Command that installs a version by hand for this installation (`manual_command`).

            Parameters
            ----------
            info : UpdateInfo
                The installation.
            version : str
                Version.

            Returns
            ----------
            str
                The command.
        """
        from sources.integrations.update.installers import InstallTarget, manual_command

        return manual_command(InstallTarget(info.method, info.installer, info.location, info.problem), version)

    def update_addon_warnings(self, version: str, notes: str | None = None) -> list[str]:
        """
            Installed addons a target version would make invalid, as `jccs update` warns before installing (ui/09
            section 4.3, plan 18 section 8): from the addon metadata and the API of the target (its notes when given,
            else its major version). No addon code is imported, no network is used.

            Parameters
            ----------
            version : str
                Target JCCS version.
            notes : str | None
                Release notes of the target, None when not read.

            Returns
            ----------
            list[str]
                One line per invalid addon, then the API revision warning; empty without addon.
        """
        from sources.addons.manifest import supported_api
        from sources.integrations.update.addons import api_problem, installed_addons, invalid_addons, revision_warning, target_api

        addons: tuple[Any, ...] = tuple(installed_addons() if self.addons is None else self.addons)
        if not addons:
            return []
        current: tuple[int, int] = supported_api()
        target: Any = target_api(version, notes)
        lines: list[str] = [message for _, message in invalid_addons(addons, version, target, current)]
        older: str | None = revision_warning(target, current) if api_problem(target, current) is None else None
        return lines + ([older] if older is not None else [])

    def update_info_body(self) -> Callable[[JobContext], JobResult]:
        """
            Body of the `read` job of the Update header.

            Returns
            ----------
            Callable[[JobContext], JobResult]
                The body; the result is an UpdateInfo.
        """
        def body(context: JobContext) -> JobResult:
            return JobResult(ExitCode.OK, self.update_info(context.services))
        return body

    def update_read_body(self, argv: Sequence[str]) -> Callable[[JobContext], JobResult]:
        """
            Body of `update --check --json` and `update --notes --json`, run in the UI process (UIS-17): they install
            nothing. The JSON object printed is the result.

            Parameters
            ----------
            argv : Sequence[str]
                Arguments (`update`, ...).

            Returns
            ----------
            Callable[[JobContext], JobResult]
                The body; the result is the JSON object, or None on an error.
        """
        def body(context: JobContext) -> JobResult:
            from sources.application import report_error
            from sources.cli.parser import ArgumentParser
            from sources.subcommands.update.handler import run_update

            services: Services = context.services
            stdout: io.StringIO = io.StringIO()
            captured: Services = Services(services.stdin, stdout, services.stderr, services.env, services.cwd)
            self.fetch_calls += 1
            try:
                parsed: Any = ArgumentParser(ROOT_COMMAND).parse(list(argv))
                code: ExitCode = run_update(parsed, captured, fetch=self.fetch, runner=self.runner, build=self.build, target=self.target)
            except JccsError as error:
                report_error(services, error)
                return JobResult(error.exit_code, None)
            text: str = stdout.getvalue()
            services.stdout.write(text)
            try:
                return JobResult(code, json.loads(text))
            except ValueError:
                return JobResult(code, None)
        return body

    def update_child_body(self, argv: Sequence[str], on_line: Callable[[str, str], None] | None = None) -> Callable[[JobContext], JobResult]:
        """
            Body of an installing `update` (install, pin, rollback): a child interpreter (UIJ-02), `NO_COLOR` set;
            the JSON object of `--json` on stdout is the result.

            Parameters
            ----------
            argv : Sequence[str]
                Arguments (`update`, ..., `-y`, `--json`).
            on_line : Callable[[str, str], None] | None
                Called with each output line.

            Returns
            ----------
            Callable[[JobContext], JobResult]
                The body.
        """
        def body(context: JobContext) -> JobResult:
            stdout: list[str] = []

            def line(stream: str, text: str) -> None:
                if stream == "stdout":
                    stdout.append(text)
                if on_line is not None:
                    on_line(stream, text)
            try:
                outcome: ChildOutcome = run_child(context, self.core.launcher, argv, on_line=line, env=plain_environment(context.services.env))
            except OSError as error:
                context.services.stderr.write(f"Cannot start jccs: {error.strerror or error}\n")
                return JobResult(ExitCode.ENVIRONMENT, None)
            try:
                result: Any = json.loads("\n".join(stdout)) if stdout else None
            except ValueError:
                result = None
            return child_job_result(outcome, result)
        return body

    def releases_body(self, channel: str) -> Callable[[JobContext], JobResult]:
        """
            Body of the release list of the pin picker (ui/09 UIS-07): `available_releases` with the channel rules
            (stable hides pre-releases), newest first. Uses the network; started by a user action only.

            Parameters
            ----------
            channel : str
                `stable` or `beta`.

            Returns
            ----------
            Callable[[JobContext], JobResult]
                The body; the result is a list of (version, prerelease) pairs.
        """
        def body(context: JobContext) -> JobResult:
            from sources.application import report_error
            from sources.integrations.update.installers import available_releases
            from sources.integrations.update.releases import http_fetcher

            services: Services = context.services
            self.fetch_calls += 1
            try:
                _, target = self._update_parts(services)
                releases: list[Any] = available_releases(target, self.fetch or http_fetcher(services.env), services.env)
            except JccsError as error:
                report_error(services, error)
                return JobResult(error.exit_code, None)
            shown: list[Any] = [release for release in releases if channel == "beta" or not release.prerelease]
            ordered: list[tuple[str, bool]] = [(release.version.text, release.prerelease) for release in sorted(shown, key=lambda item: item.version, reverse=True)]
            for version, _ in ordered:
                services.stdout.write(version + "\n")
            return JobResult(ExitCode.OK, ordered)
        return body

    # ------------------------------------------------------------------ self-test

    def test_launcher(self) -> ChildLauncher:
        """
            Launcher of the self-test run: the pseudo-terminal launcher in production, the test launcher otherwise.

            Returns
            ----------
            ChildLauncher
                The launcher.
        """
        return PtyChildLauncher() if type(self.core.launcher) is ChildLauncher else self.core.launcher

    def test_list_body(self) -> Callable[[JobContext], JobResult]:
        """
            Body of `jccs test --list -f json` in a child (ui/09 section 5.1).

            Returns
            ----------
            Callable[[JobContext], JobResult]
                The body; the result is the JSON document (`tests`, `unavailable`), None when unreadable.
        """
        return self.update_child_body(("test", "--list", "-f", "json"))

    def test_run_argv(self, pattern: str | None, seed: int | None, timeout: float | None) -> tuple[str, ...]:
        """
            Equivalent command line of a self-test run, without the `-o` of the session file (ui/09 section 5.3).

            Parameters
            ----------
            pattern : str | None
                `--filter`.
            seed : int | None
                `--seed`.
            timeout : float | None
                `--timeout`.

            Returns
            ----------
            tuple[str, ...]
                The arguments.
        """
        argv: list[str] = ["test"]
        if pattern:
            argv += ["--filter", pattern]
        if seed is not None:
            argv += ["--seed", str(seed)]
        if timeout is not None:
            argv += ["--timeout", f"{timeout:g}"]
        return tuple(argv + ["-f", "json"])

    def test_run_body(self, argv: Sequence[str], report: Path, on_progress: Callable[[TestProgress], None]) -> Callable[[JobContext], JobResult]:
        """
            Body of a self-test run: a child with `-o <report>` and its stderr on a pseudo-terminal (UIS-09); each
            per-test line becomes a progress; the JSON report is the result (None when interrupted or missing).

            Parameters
            ----------
            argv : Sequence[str]
                Arguments of `test_run_argv`.
            report : Path
                Report file of the run.
            on_progress : Callable[[TestProgress], None]
                Called (worker thread) with each parsed line.

            Returns
            ----------
            Callable[[JobContext], JobResult]
                The body.
        """
        def body(context: JobContext) -> JobResult:
            def line(stream: str, text: str) -> None:
                progress: TestProgress | None = parse_progress(text) if stream == "stderr" else None
                if progress is not None:
                    context.progress(progress.id, progress.index, progress.total)
                    on_progress(progress)
            try:
                report.unlink(missing_ok=True)
                report.parent.mkdir(parents=True, exist_ok=True)
            except OSError:
                pass
            environment: dict[str, str] = plain_environment(context.services.env)
            try:
                outcome: ChildOutcome = run_child(context, self.test_launcher(), [*argv, "-o", str(report)], on_line=line, env=environment)
            except OSError as error:
                context.services.stderr.write(f"Cannot start jccs: {error.strerror or error}\n")
                return JobResult(ExitCode.ENVIRONMENT, None)
            return child_job_result(outcome, None if outcome.cancelled else load_test_report(report))
        return body

    def test_matches(self, test_id: str, pattern: str) -> bool:
        """
            Whether a test id matches a `--filter` pattern, with the rule of `jccs test` (UIJ-07).

            Parameters
            ----------
            test_id : str
                Test id.
            pattern : str
                Pattern (glob, or id and group prefix).

            Returns
            ----------
            bool
                True when selected.
        """
        from sources.subcommands.test.runner import TestCase, matches

        return matches(TestCase(test_id, test_id.split("/", 1)[0], lambda: ("", "")), pattern)

    def timeout_supported(self) -> bool:
        """
            Whether `--timeout` works on this platform (POSIX interval timers; the child runs tests in its main
            thread).

            Returns
            ----------
            bool
                True when supported.
        """
        import signal

        return hasattr(signal, "setitimer")

    def test_export(self, report: dict[str, Any], report_format: str) -> str:
        """
            A self-test report in an export format (ui/09 UIS-11): `json` is the report itself; `text` and `junit`
            are rendered by the command's renderers from the results loaded back (colours off).

            Parameters
            ----------
            report : dict[str, Any]
                The JSON report.
            report_format : str
                `text`, `json` or `junit`.

            Returns
            ----------
            str
                The text.
        """
        from sources.subcommands.test.render import render_json, render_junit, render_text

        results: list[Any] = report_results(report)
        seed: int | None = report.get("seed")
        if report_format == "junit":
            return render_junit(results)
        if report_format == "json":
            return render_json(results, seed)
        return render_text(results, seed, lambda kind, text: text, with_lines=True)

    # ------------------------------------------------------------------ info

    def info_body(self, root: Path | None) -> Callable[[JobContext], JobResult]:
        """
            Body of the Info read job: the `info --json` summary, `--check-env` checks, the error of the project
            values (ui/09 UIS-12).

            Parameters
            ----------
            root : Path | None
                Project root (working directory of the values), None for the current directory.

            Returns
            ----------
            Callable[[JobContext], JobResult]
                The body; the result is a dict (`summary`, `checks`, `problem`, `schema` text, `license_text`).
        """
        def body(context: JobContext) -> JobResult:
            from sources.setup.info import environment_checks, info_summary, info_value

            services: Services = context.services if root is None else Services(context.services.stdin, context.services.stdout, context.services.stderr, context.services.env, root)
            summary: dict[str, Any] = info_summary(services)
            problem: str | None = None
            if summary.get("rules_count") is None or summary.get("config_path") is None:
                try:
                    info_value("rules_count", services)
                    info_value("config_path", services)
                except JccsError as error:
                    problem = str(error.args[0]).splitlines()[0] if error.args else type(error).__name__
            checks: list[Any] = environment_checks(services)
            license_value: dict[str, Any] = summary.get("license") or {}
            return JobResult(ExitCode.OK, {"summary": summary, "checks": checks, "problem": problem, "schema": self.schema_text(),
                                           "license_text": self.license_text(license_value.get("file"))})
        return body

    def info_plain(self, summary: dict[str, Any]) -> str:
        """
            `info --plain` text of a summary (`render_plain` of the command).

            Parameters
            ----------
            summary : dict[str, Any]
                The `info --json` object.

            Returns
            ----------
            str
                The records.
        """
        from sources.setup.info import render_plain

        return render_plain(summary)

    def info_json(self, summary: dict[str, Any]) -> str:
        """
            `info --json` text of a summary.

            Parameters
            ----------
            summary : dict[str, Any]
                The object.

            Returns
            ----------
            str
                The JSON text.
        """
        return json.dumps(summary, indent=2, ensure_ascii=False) + "\n"

    def schema_text(self) -> str:
        """
            JSON schema of `check --format json` (`info --schema`).

            Returns
            ----------
            str
                The schema, indented.
        """
        return json.dumps(json.loads(REPORT_SCHEMA_FILE.read_text(encoding="utf-8")), indent=2, ensure_ascii=False) + "\n"

    def license_text(self, path: str | None) -> str | None:
        """
            Text of the local license file.

            Parameters
            ----------
            path : str | None
                The file (`info --license` `file`).

            Returns
            ----------
            str | None
                The text, None when absent or unreadable.
        """
        if not path:
            return None
        try:
            return Path(path).read_text(encoding="utf-8", errors="replace")
        except OSError:
            return None

    def textual_line(self) -> str:
        """
            Textual version of the running UI and its pin (ui/09 section 6, row `ui`).

            Returns
            ----------
            str
                e.g. `textual 8.2.8 (pinned)`.
        """
        from importlib import metadata

        try:
            installed: str = metadata.version("textual")
        except metadata.PackageNotFoundError:
            installed = "unknown"
        pin: str | None = UI_DEPENDENCIES.get("textual")
        return f"textual {installed} ({'pinned' if pin == installed else f'pin {pin}'})"

    # ------------------------------------------------------------------ shell

    def login_shell(self, env: Mapping[str, str]) -> Shell | None:
        """
            Login shell of `$SHELL`.

            Parameters
            ----------
            env : Mapping[str, str]
                Environment.

            Returns
            ----------
            Shell | None
                bash, zsh or fish, None otherwise.
        """
        from sources.setup.shells import login_shell

        return login_shell(env)

    def shell_status_body(self) -> Callable[[JobContext], JobResult]:
        """
            Body of the completion and prompt status: the doctor `shell` group, offline (ui/09 UIS-13).

            Returns
            ----------
            Callable[[JobContext], JobResult]
                The body; the result is the list of CheckResult.
        """
        def body(context: JobContext) -> JobResult:
            from sources.setup.doctor import DoctorContext, run_checks

            doctor: DoctorContext = DoctorContext(context.services, None, None, True, False)
            return JobResult(ExitCode.OK, run_checks(doctor, [DoctorGroup.SHELL]))
        return body

    def completion_script(self, shell: Shell, services: Services | None = None) -> str:
        """
            Bytes of `jccs --completion <shell>`, with the installed addons embedded as the command embeds them (plan
            18 section 11.9; none with `--no-addons`).

            Parameters
            ----------
            shell : Shell
                The shell.
            services : Services | None
                Seams of the job (environment, addon candidates), default: the UI ones.

            Returns
            ----------
            str
                The script.
        """
        from sources.cli.completion import generate_completion
        from sources.setup.addons import completion_addons

        return generate_completion(ROOT_COMMAND, shell, completion_addons(services or self.services))

    def completion_target(self, shell: Shell, env: Mapping[str, str]) -> Path | None:
        """
            Path Install writes for a shell (first candidate of plan 16 section 3.7), None without HOME.

            Parameters
            ----------
            shell : Shell
                The shell.
            env : Mapping[str, str]
                Environment.

            Returns
            ----------
            Path | None
                The user path.
        """
        from sources.setup.shells import completion_candidates, home_of

        if home_of(env) is None:
            return None
        return completion_candidates(shell, env)[0]

    def completion_install_body(self, shell: Shell, force: bool) -> Callable[[JobContext], JobResult]:
        """
            Body of the completion install: the completion step of `init` for a given shell (ui/09 UIS-14, UIJ-07);
            rc files are read, never written.

            Parameters
            ----------
            shell : Shell
                The shell.
            force : bool
                Replace a file JCCS did not write (a backup is kept).

            Returns
            ----------
            Callable[[JobContext], JobResult]
                The body; the result is the list of lines printed (`created ~/.zfunc/_jccs`, instructions).
        """
        def body(context: JobContext) -> JobResult:
            from sources.application import report_error
            from sources.setup.actions import Action, apply_actions
            from sources.setup.project_init import InitContext, completion_actions

            services: Services = context.services
            init: InitContext = InitContext(services, services.cwd, None, force, [])
            lines: list[str] = []
            try:
                actions: list[Action] = completion_actions(init, shell)

                def done(action: Action) -> None:
                    text: str = action.line(True).strip()
                    lines.append(text)
                    services.stdout.write(text + "\n")
                apply_actions(actions, done)
            except JccsError as error:
                report_error(services, error)
                return JobResult(error.exit_code, lines)
            except OSError as error:
                services.stderr.write(f"{PROGRAM_NAME}: error: {error.strerror or error}: {error.filename or ''}\n")
                return JobResult(ExitCode.ENVIRONMENT, lines)
            return JobResult(ExitCode.OK, lines)
        return body

    def prompt_snippet(self, shell: PromptShell, symbols: PromptSymbols) -> str:
        """
            Stdout of `jccs prompt --shell <shell> --symbols <symbols>`.

            Parameters
            ----------
            shell : PromptShell
                The shell.
            symbols : PromptSymbols
                The symbol set.

            Returns
            ----------
            str
                The snippet.
        """
        from sources.integrations.shell.snippets import render_snippet

        return render_snippet(shell, symbols, PROGRAM_VERSION)

    def prompt_preview(self, symbols: PromptSymbols, now: int) -> dict[str, str]:
        """
            The prompt segments of each state for a symbol set (ui/09 section 7.3).

            Parameters
            ----------
            symbols : PromptSymbols
                The symbol set.
            now : int
                Unix time.

            Returns
            ----------
            dict[str, str]
                Segment of `pass`, `fail`, `error` and `stale` (a stale fail).
        """
        from sources.enums import RunState
        from sources.integrations.shell.status import PromptStatus, render_segment

        return {
            "pass": render_segment(PromptStatus(RunState.PASS, "0", now), symbols, now),
            "fail": render_segment(PromptStatus(RunState.FAIL, PREVIEW_COUNTED, now), symbols, now),
            "error": render_segment(PromptStatus(RunState.ERROR, "-", now), symbols, now),
            "stale": render_segment(PromptStatus(RunState.FAIL, PREVIEW_COUNTED, now - PREVIEW_STALE_AGE), symbols, now),
        }

    def prompt_current(self, root: Path | None, symbols: PromptSymbols, now: int) -> str:
        """
            Output of `jccs prompt --status` in the project (P7, P8).

            Parameters
            ----------
            root : Path | None
                Project root, None outside a project.
            symbols : PromptSymbols
                The symbol set.
            now : int
                Unix time.

            Returns
            ----------
            str
                The segment, `no segment`, or `malformed status file: no segment`.
        """
        from sources.integrations.shell.status import find_status, read_segment

        if root is None:
            return "no segment"
        segment: str | None = read_segment(root, symbols, now)
        if segment is not None:
            return segment
        return "malformed status file: no segment" if find_status(root) is not None else "no segment"

    def prompt_file(self, shell: PromptShell) -> str:
        """
            File the snippet is saved to, as `init --install-prompt` names it (plan 16 section 3.8).

            Parameters
            ----------
            shell : PromptShell
                The shell.

            Returns
            ----------
            str
                The path, with `~`.
        """
        from sources.constants import FISH_PROMPT_FILE

        return FISH_PROMPT_FILE if shell is PromptShell.FISH else f"~/.jccs-prompt.{shell.value}"

    def prompt_instructions(self, shell: PromptShell, env: Mapping[str, str]) -> list[tuple[str, str]]:
        """
            Install steps for a shell, as `init --install-prompt` prints them (plan 16 section 3.8); nothing is written.

            Parameters
            ----------
            shell : PromptShell
                The shell.
            env : Mapping[str, str]
                Environment (start-up file).

            Returns
            ----------
            list[tuple[str, str]]
                (what to do, text to copy) pairs.
        """
        from sources.setup.shells import rc_file

        snippet: str = self.prompt_file(shell)
        steps: list[tuple[str, str]] = [("Run", f"jccs prompt --shell {shell.value} > {snippet}")]
        if shell is PromptShell.FISH:
            return steps + [("fish loads it by itself", "")]
        rc: Path | None = rc_file(Shell.ZSH if shell is PromptShell.P10K else Shell(shell.value), env)
        where: str = home_text(rc, env) if rc is not None else "the start-up file"
        return steps + [(f"Then add to {where}, after any prompt theme", f"source {snippet}")]

    # ------------------------------------------------------------------ files and logs

    def write_text(self, path: Path, text: str) -> None:
        """
            Write an export (`write_atomically`, plan 08 section 9).

            Parameters
            ----------
            path : Path
                Destination.
            text : str
                Content.

            Returns
            ----------
            None
                Nothing.

            Raises
            ----------
            OSError
                The file cannot be written.
        """
        from sources.outputs.report import write_atomically

        write_atomically(path, text)

    def write_body(self, path: Path, text: str) -> Callable[[JobContext], JobResult]:
        """
            Body of an `export` job that writes a text file.

            Parameters
            ----------
            path : Path
                Destination.
            text : str
                Content.

            Returns
            ----------
            Callable[[JobContext], JobResult]
                The body; the result is the path, or the error message.
        """
        def body(context: JobContext) -> JobResult:
            try:
                self.write_text(path, text)
            except OSError as error:
                message: str = f"Cannot write {path}: {error.strerror or error}."
                context.services.stderr.write(message + "\n")
                return JobResult(ExitCode.ENVIRONMENT, message)
            context.services.stdout.write(f"wrote {path}\n")
            return JobResult(ExitCode.OK, path)
        return body

    def log_entries(self, root: Path | None, global_directory: Path | None) -> list[LogEntry]:
        """
            Log files of the project and of the global directory, newest first per source (ui/09 section 8.1).

            Parameters
            ----------
            root : Path | None
                Project root.
            global_directory : Path | None
                Global directory.

            Returns
            ----------
            list[LogEntry]
                The files; a folder that cannot be listed gives one entry with its error.
        """
        entries: list[LogEntry] = []
        folders: list[tuple[str, Path]] = []
        if root is not None:
            folders.append(("project", root / PROJECT_DIRECTORY_NAME / LOG_DIRECTORY_NAME))
        if global_directory is not None:
            folders.append(("global", global_directory / LOG_DIRECTORY_NAME))
        for source, folder in folders:
            if not folder.is_dir():
                continue
            try:
                files: list[Path] = [path for path in folder.iterdir() if path.is_file()]
            except OSError as error:
                entries.append(LogEntry(folder, source, "other", 0, 0.0, f"unreadable: {(error.strerror or str(error)).lower()}"))
                continue
            found: list[LogEntry] = []
            for path in files:
                try:
                    status: os.stat_result = path.stat()
                    readable: bool = os.access(path, os.R_OK)
                    found.append(LogEntry(path, source, log_kind(path), status.st_size, status.st_mtime, None if readable else "unreadable: permission denied"))
                except OSError as error:
                    found.append(LogEntry(path, source, log_kind(path), 0, 0.0, f"unreadable: {(error.strerror or str(error)).lower()}"))
            entries.extend(sorted(found, key=lambda entry: entry.modified, reverse=True))
        return entries

    def log_list_body(self, root: Path | None, global_directory: Path | None) -> Callable[[JobContext], JobResult]:
        """
            Body of the log list read job.

            Parameters
            ----------
            root : Path | None
                Project root.
            global_directory : Path | None
                Global directory.

            Returns
            ----------
            Callable[[JobContext], JobResult]
                The body; the result is the list of LogEntry.
        """
        def body(context: JobContext) -> JobResult:
            return JobResult(ExitCode.OK, self.log_entries(root, global_directory))
        return body

    def read_log(self, path: Path, limit: int | None = LOG_LOAD_LIMIT) -> tuple[str, int, bool]:
        """
            Text of a log file; above the limit, its last `limit` bytes (ui/09 section 8.3).

            Parameters
            ----------
            path : Path
                The file.
            limit : int | None
                Bytes loaded at most, None for the whole file.

            Returns
            ----------
            tuple[str, int, bool]
                The text, the file size, whether it was cut.

            Raises
            ----------
            OSError
                The file cannot be read.
        """
        size: int = path.stat().st_size
        with path.open("rb") as stream:
            if limit is not None and size > limit:
                stream.seek(size - limit)
                data: bytes = stream.read()
                newline: int = data.find(b"\n")
                return data[newline + 1:].decode("utf-8", "replace") if newline >= 0 else data.decode("utf-8", "replace"), size, True
            return stream.read().decode("utf-8", "replace"), size, False

    def read_log_body(self, path: Path, limit: int | None = LOG_LOAD_LIMIT) -> Callable[[JobContext], JobResult]:
        """
            Body of a log read job.

            Parameters
            ----------
            path : Path
                The file.
            limit : int | None
                Bytes loaded at most.

            Returns
            ----------
            Callable[[JobContext], JobResult]
                The body; the result is (text, size, cut) or the error text.
        """
        def body(context: JobContext) -> JobResult:
            try:
                return JobResult(ExitCode.OK, self.read_log(path, limit))
            except OSError as error:
                return JobResult(ExitCode.ENVIRONMENT, f"unreadable: {(error.strerror or str(error)).lower()}")
        return body

    def newest_crash_log(self, global_directory: Path | None) -> LogEntry | None:
        """
            Newest crash log `ui-*.log` of the global directory (ui/09 section 8.5).

            Parameters
            ----------
            global_directory : Path | None
                Global directory.

            Returns
            ----------
            LogEntry | None
                The log, None when there is none.
        """
        crashes: list[LogEntry] = [entry for entry in self.log_entries(None, global_directory) if entry.kind == "crash"]
        return max(crashes, key=lambda entry: entry.modified) if crashes else None

    def clean_argv(self) -> tuple[str, ...]:
        """
            Command line that deletes project logs (UIS-16: only `--clean`).

            Returns
            ----------
            tuple[str, ...]
                The arguments.
        """
        return ("--clean",)


def plain_environment(env: Mapping[str, str]) -> dict[str, str]:
    """
        Environment of a child of a dedicated control: `NO_COLOR` set, `FORCE_COLOR` unset (ui/09 section 2.3).

        Parameters
        ----------
        env : Mapping[str, str]
            Job environment.

        Returns
        ----------
        dict[str, str]
            The environment.
    """
    environment: dict[str, str] = {key: value for key, value in env.items() if key != "FORCE_COLOR"}
    environment["NO_COLOR"] = "1"
    return environment


def load_test_report(path: Path) -> dict[str, Any] | None:
    """
        The JSON report of a self-test run.

        Parameters
        ----------
        path : Path
            Report file.

        Returns
        ----------
        dict[str, Any] | None
            The document, None when missing or unreadable.
    """
    try:
        document: Any = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return document if isinstance(document, dict) else None


def report_results(report: dict[str, Any]) -> list[Any]:
    """
        TestResult values of a JSON self-test report (the loader of ui/09 UIS-11, UIJ-07).

        Parameters
        ----------
        report : dict[str, Any]
            The report.

        Returns
        ----------
        list[Any]
            TestResult objects, in execution order.
    """
    from sources.subcommands.test.runner import TestCase, TestResult

    results: list[Any] = []
    for entry in report.get("tests", []):
        case: TestCase = TestCase(str(entry.get("id", "")), str(entry.get("suite", "")), lambda: (STATUS_PASSED, ""))
        results.append(TestResult(case, str(entry.get("status", "")), str(entry.get("message") or ""), float(entry.get("duration_ms") or 0) / 1000, str(entry.get("output") or "")))
    return results


def log_kind(path: Path) -> str:
    """
        Kind of a log file by its name.

        Parameters
        ----------
        path : Path
            The file.

        Returns
        ----------
        str
            `crash`, `doctor`, `json` (JSON lines run log), `run` (JAR-LOG) or `other`.
    """
    name: str = path.name
    if name.startswith(CRASH_LOG_PREFIX) and name.endswith(CRASH_LOG_SUFFIX):
        return "crash"
    if name.startswith(DOCTOR_LOG_PREFIX):
        return "doctor"
    if name.endswith((".json", ".jsonl")):
        return "json"
    if name.startswith("jccs"):
        return "run"
    return "other"


def home_text(path: Path, env: Mapping[str, str]) -> str:
    """
        A path with `~` for the home directory.

        Parameters
        ----------
        path : Path
            The path.
        env : Mapping[str, str]
            Environment.

        Returns
        ----------
        str
            The text.
    """
    home: str = env.get("HOME", "")
    if home and (path == Path(home) or Path(home) in path.parents):
        return "~/" + str(path.relative_to(home)) if path != Path(home) else "~"
    return str(path)


def unix_now() -> int:
    """
        Current Unix time in seconds.

        Returns
        ----------
        int
            The time.
    """
    return int(time.time())
