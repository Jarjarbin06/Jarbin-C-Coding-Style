import dataclasses
import io
import json
import re
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from sources.addons.discovery import DISABLE_ADDONS_VARIABLE
from sources.addons.install import install_command
from sources.constants import ROOT_COMMAND
from sources.enums import AddonState, ExitCode
from sources.errors.base import JccsError, error_message
from sources.services import Services
from sources.ui.jobs import JobContext, JobResult


# Columns of the Project > Addons table (ui/08 section 9).
ADDON_COLUMNS: tuple[str, ...] = ("Name", "Version", "Source", "API", "State", "Summary")

# Why every addon is off in a UI session started with `--no-addons` (the handler sets JCCS_DISABLE_ADDONS for every
# job, so both sources read the same here).
SESSION_DISABLED_REASON: str = f"jccs ui --no-addons or {DISABLE_ADDONS_VARIABLE}"

# Start of the message of the check refusal when no language is left to check (plan 18 ADD-23, ui/10 E140).
NO_LANGUAGE_PREFIX: str = "no language to check"

# Colour sequences of a job stderr (jobs run with FORCE_COLOR).
COLOUR_SEQUENCE: re.Pattern[str] = re.compile(r"\x1b\[[0-9;]*m")


@dataclass(frozen=True, slots=True)
class AddonRow:
    """
        One addon of Project > Addons, read from `jccs addons --list --json` (ui/08 section 9).
        (dataclass)

        Attributes
        ----------
        name : str
            Addon name.
        version : str
            Installed version, `-` for a missing addon.
        source : str
            `installed`, `path`, or `-`.
        api : str
            API of its manifest, `-` when unknown.
        state : str
            State for the project (`enabled`, `required`, `available`, `missing`, `invalid`, `disabled`).
        text : str
            Last column: summary, problem (`invalid: <reason>`) or why it is disabled.
        entry : Mapping[str, Any]
            The JSON object of the addon.
    """

    name: str
    version: str
    source: str
    api: str
    state: str
    text: str
    entry: Mapping[str, Any]


@dataclass(frozen=True, slots=True)
class AddonsOutput:
    """
        Output of one `jccs addons` command run in the UI process (read-only: manifests and imports only).
        (dataclass)

        Attributes
        ----------
        exit_code : ExitCode
            Exit code of the command.
        text : str
            Its stdout.
        data : Mapping[str, Any] | None
            The JSON document of `--json`, else None.
        error : str
            The `jccs: error:` message and hint, or "".
    """

    exit_code: ExitCode
    text: str
    data: Mapping[str, Any] | None = None
    error: str = ""


def row_text(entry: Mapping[str, Any]) -> str:
    """
        Last column of a row, as `jccs addons --list` prints it; an invalid addon reads `invalid: <reason>` (ui/10
        E136).

        Parameters
        ----------
        entry : Mapping[str, Any]
            JSON object of the addon.

        Returns
        ----------
        str
            The text.
    """
    state: str = str(entry.get("state") or "")
    if state == AddonState.DISABLED.value:
        reason: str = str(entry.get("disabled_reason") or "")
        return f"disabled by {reason}" if reason else ""
    problem: str = str(entry.get("problem") or "")
    if state == AddonState.INVALID.value:
        return f"invalid: {problem}"
    if problem:
        return problem
    summary: str = str(entry.get("summary") or "")
    required: list[str] = [str(item) for item in entry.get("required_by") or ()]
    if state == AddonState.REQUIRED.value and required:
        return f"{summary} (required by {', '.join(required)})"
    return summary


def addon_rows(data: Mapping[str, Any] | None) -> tuple[AddonRow, ...]:
    """
        Rows of the table from the `--list --json` document.

        Parameters
        ----------
        data : Mapping[str, Any] | None
            The document.

        Returns
        ----------
        tuple[AddonRow, ...]
            One row per addon, in the order of the command (sorted by name).
    """
    rows: list[AddonRow] = []
    for entry in (data or {}).get("addons", ()):
        rows.append(AddonRow(
            str(entry.get("name")),
            str(entry.get("version") or "-"),
            str(entry.get("source") or "-"),
            str(entry.get("api") or "-"),
            str(entry.get("state") or ""),
            row_text(entry),
            entry,
        ))
    return tuple(rows)


def missing_message(row: AddonRow, config: str) -> str:
    """
        Banner of an addon the project enables but that is not installed (ui/10 E135).

        Parameters
        ----------
        row : AddonRow
            The `missing` row.
        config : str
            Configuration file shown to the user (`.JCCS/.jccs.ini`).

        Returns
        ----------
        str
            The message.
    """
    if row.version != "-":
        return f"Addon {row.name} is enabled in {config} but {row.text}. Install a matching version: {install_command(row.name)}."
    return (f"Addon {row.name} is enabled in {config} but not installed. Install it: {install_command(row.name)}, "
            "or remove it from [addons] enable.")


def run_addons_command(services: Services, root: Path | None, argv: Sequence[str]) -> AddonsOutput:
    """
        Run `jccs addons ...` in the calling thread with captured streams, without colours, from the project root
        (the command reads `[addons] enable` of the project of its working directory).

        Parameters
        ----------
        services : Services
            Seams of the job (environment, injected addon candidates).
        root : Path | None
            Project root, None outside a project.
        argv : Sequence[str]
            Arguments after `addons` (`--list`, `--json`, ...).

        Returns
        ----------
        AddonsOutput
            The output; the JSON document is parsed when `--json` is given.
    """
    from sources.cli.parser import ArgumentParser
    from sources.subcommands.addons.handler import run_addons

    stdout: io.StringIO = io.StringIO()
    stderr: io.StringIO = io.StringIO()
    env: dict[str, str] = {key: value for key, value in services.env.items() if key not in ("FORCE_COLOR", "CLICOLOR_FORCE")}
    captured: Services = dataclasses.replace(services, stdout=stdout, stderr=stderr, env=env, cwd=root or services.cwd)
    try:
        parsed: Any = ArgumentParser(ROOT_COMMAND).parse(["--no-color", "addons", *argv])
        code: ExitCode = run_addons(parsed, captured)
    except JccsError as error:
        hint: str = f"\nhint: {error.hint}" if error.hint else ""
        return AddonsOutput(error.exit_code, "", None, error_message(error) + hint)
    text: str = stdout.getvalue()
    data: Mapping[str, Any] | None = None
    if "--json" in argv:
        try:
            data = json.loads(text)
        except ValueError:
            data = None
    return AddonsOutput(code, text, data)


def addons_body(root: Path | None, argv: Sequence[str]) -> Callable[[JobContext], JobResult]:
    """
        Body of a `read` job running `jccs addons ...` (ui/08 section 10: list, show, check): the output goes to the
        job stdout, an error to its stderr as the command line prints it.

        Parameters
        ----------
        root : Path | None
            Project root.
        argv : Sequence[str]
            Arguments after `addons`.

        Returns
        ----------
        Callable[[JobContext], JobResult]
            The body; the result is an AddonsOutput.
    """
    def body(context: JobContext) -> JobResult:
        output: AddonsOutput = run_addons_command(context.services, root, argv)
        if output.text:
            context.services.stdout.write(output.text)
        if output.error:
            context.services.stderr.write(f"jccs: error: {output.error}\n")
        return JobResult(output.exit_code, output)
    return body


def languages_line(report: Any) -> str:
    """
        Languages of a check report, for the Run panel (plan 18 section 7.2): the checked languages and those the
        project asks for that no loaded package provides (addons disabled). Empty for a run without addons, so that
        a vanilla project sees no change (ADD-13).

        Parameters
        ----------
        report : Any
            The CheckReport, or None.

        Returns
        ----------
        str
            `Languages: c, make, fake` with `  skipped: python (addons disabled: <reason>)`, or "".
    """
    languages: Any = getattr(report, "languages", None)
    addons: Any = getattr(report, "addons", None)
    if languages is None or (not (addons is not None and len(addons)) and not languages.skipped and not languages.skipped_addons):
        return ""
    line: str = f"Languages: {', '.join(languages.checked) or '-'}"
    if languages.skipped:
        line += f"  skipped: {', '.join(languages.skipped)}"
        if languages.reason:
            line += f" (addons disabled: {languages.reason})"
    elif languages.skipped_addons:
        line += f"  addons not loaded: {', '.join(languages.skipped_addons)}" + (f" ({languages.reason})" if languages.reason else "")
    return line


def no_language_banner(check_error: str | None) -> str | None:
    """
        Banner of Overview and Findings when the check refuses to run because no language is left to check (addons
        disabled and only addon languages selected; ui/10 E140, exit 4): the check message and hint as the CLI prints
        them, then where to see why.

        Parameters
        ----------
        check_error : str | None
            stderr of the failed check job (colour sequences are removed).

        Returns
        ----------
        str | None
            The banner, None for another failure.
    """
    lines: list[str] = [line.strip() for line in COLOUR_SEQUENCE.sub("", check_error or "").splitlines() if line.strip()]
    message: str = lines[0].removeprefix("jccs: error:").strip() if lines else ""
    if not message.startswith(NO_LANGUAGE_PREFIX):
        return None
    hint: str = next((line.removeprefix("hint:").strip() for line in lines[1:] if line.startswith("hint:")), "")
    return f"Check refused: {message[0].upper()}{message[1:]}" + (f" {hint}" if hint else "") + " Project > Addons (7) shows why."


def addons_test_argv(name: str | None, pattern: str | None, seed: int | None, timeout: float | None) -> tuple[str, ...]:
    """
        Command line of a Test run of Project > Addons (ui/08 section 9): `addons --test [<name>]` with the fields of
        the System > Self-test screen, in JSON (the job adds `-o <report>`, as for `jccs test`).

        Parameters
        ----------
        name : str | None
            Addon to test, None for every addon.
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
    argv: list[str] = ["addons", "--test"]
    if name:
        argv.append(name)
    if pattern:
        argv += ["--filter", pattern]
    if seed is not None:
        argv += ["--seed", str(seed)]
    if timeout is not None:
        argv += ["--timeout", f"{timeout:g}"]
    return tuple(argv + ["-f", "json"])
