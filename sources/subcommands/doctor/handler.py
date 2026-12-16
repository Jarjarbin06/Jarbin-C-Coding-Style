import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from sources.cli.context import CommandArguments, ParsedArguments
from sources.configs.project import find_project_root
from sources.constants import (
    CONFIRMATIONS,
    DOCTOR_ID_ALIASES,
    DOCTOR_LEVEL_CONFIRM,
    DOCTOR_SCHEMA_VERSION,
    DOCTOR_STATUS_WIDTH,
    PROGRAM_VERSION,
    PROJECT_DIRECTORY_NAME,
    TEXT_INDENT,
    UTC_STAMP_FORMAT,
)
from sources.enums import DoctorGroup, DoctorStatus, ExitCode
from sources.errors.base import JccsError
from sources.errors.usage import UsageError
from sources.insights.store import global_directory, private_creation
from sources.outputs.terminal.style import Style
from sources.services import Services
from sources.setup.doctor import CheckResult, DoctorContext, run_checks


# Style of each status word.
STATUS_STYLES: dict[DoctorStatus, str] = {
    DoctorStatus.OK: "success",
    DoctorStatus.WARNING: "notice",
    DoctorStatus.ERROR: "error",
    DoctorStatus.SKIPPED: "dim",
}

# Width of the status and name columns of the text output.
NAME_WIDTH: int = 22

# Indent of the rows of a group, and of a fix hint under its row.
HINT_INDENT: str = " " * (len(TEXT_INDENT) + DOCTOR_STATUS_WIDTH)

# Folder of the global directory holding the `doctor --fix` logs.
LOG_DIRECTORY: str = "logs"


def doctor_context(services: Services, start: Path, root_given: bool, offline: bool) -> DoctorContext:
    """
        What the checks look at: the project (when the discovered root holds `.JCCS` or `.git`, or `-r` is given),
        the global directory and the network setting. Shared by `jccs doctor` and `jccs ui` (UIJ-07).

        Parameters
        ----------
        services : Services
            Process seams.
        start : Path
            Directory the project is looked for from (`-r`, else the working directory).
        root_given : bool
            Whether `-r` was given (then the directory is a project even without `.JCCS` or `.git`).
        offline : bool
            Whether the network check is skipped (`--offline`).

        Returns
        ----------
        DoctorContext
            The context.

        Raises
        ----------
        UsageError
            `start` is not an existing directory.
    """
    if not start.is_dir():
        raise UsageError(f"'{start}' is not a directory.", "Give -r an existing project directory.")
    root: Path = find_project_root(start).resolve()
    in_project: bool = root_given or (root / PROJECT_DIRECTORY_NAME).is_dir() or (root / ".git").exists()
    try:
        directory: Path | None = global_directory(services.env)
    except JccsError:
        directory = None
    return DoctorContext(services, root if in_project else None, directory, offline, (root / ".git").exists() if in_project else False)


def _context(flags: CommandArguments, services: Services) -> DoctorContext:
    """
        Context of the command line (see `doctor_context`).

        Parameters
        ----------
        flags : CommandArguments
            Flags of the command.
        services : Services
            Process seams.

        Returns
        ----------
        DoctorContext
            The context.

        Raises
        ----------
        UsageError
            `-r` is not an existing directory.
    """
    return doctor_context(services, services.cwd / Path(flags["root"].value), flags["root"].is_called, flags["offline"].is_called)


def summary(results: list[CheckResult]) -> dict[str, int]:
    """
        Counts of the results by status, and of the repairable ones.

        Parameters
        ----------
        results : list[CheckResult]
            The results.

        Returns
        ----------
        dict[str, int]
            ok, warning, error, skipped, fixable (level `auto`) and confirm counts.
    """
    counts: dict[str, int] = {status.value: sum(1 for result in results if result.status is status) for status in DoctorStatus}
    counts["fixable"] = sum(1 for result in results if result.fixable)
    counts["confirm"] = sum(1 for result in results if result.level == DOCTOR_LEVEL_CONFIRM)
    return counts


def render_text(results: list[CheckResult], root: Path | None, style: Style) -> str:
    """
        Text output of `jccs doctor` (plan 16, section 4.5): one block per group, one line per check (status word
        always written, never only a colour), the fix hint under problems, then a summary.

        Parameters
        ----------
        results : list[CheckResult]
            The results.
        root : Path | None
            Project root, or None outside a project.
        style : Style
            Styling.

        Returns
        ----------
        str
            The text, ending with a newline.
    """
    lines: list[str] = [f"{style.bold('jccs doctor')}  JCCS {PROGRAM_VERSION}  {root if root is not None else '(not inside a project)'}", ""]
    group: DoctorGroup | None = None
    for result in results:
        if result.group is not group:
            group = result.group
            lines.append(style.bold(group.value))
        word: str = getattr(style, STATUS_STYLES[result.status])(f"{result.status.value:<{DOCTOR_STATUS_WIDTH}}")
        name: str = result.id.split(".", 1)[1]
        lines.append(f"{TEXT_INDENT}{word}{name:<{NAME_WIDTH}}{result.message}".rstrip())
        if result.hint and result.status in (DoctorStatus.WARNING, DoctorStatus.ERROR):
            suffix: str = "   (jccs doctor --fix)" if result.fixable and "jccs doctor --fix" not in result.hint else \
                "   (jccs doctor --fix, asks first)" if result.level == DOCTOR_LEVEL_CONFIRM else ""
            lines.append(f"{HINT_INDENT}{style.dim('fix: ' + result.hint + suffix)}")
    counts: dict[str, int] = summary(results)
    text: str = f"Summary: {counts['ok']} ok, {counts['warning']} warning, {counts['error']} error, {counts['skipped']} skipped."
    if counts["fixable"]:
        text += f" {counts['fixable']} problem{'s' if counts['fixable'] != 1 else ''} can be repaired with jccs doctor --fix."
    if counts["confirm"]:
        text += f" {counts['confirm']} more after a question each (jccs doctor --fix, in a terminal)."
    lines.extend(["", text])
    return "\n".join(lines) + "\n"


def _json_checks(result: CheckResult) -> list[dict[str, Any]]:
    """
        JSON objects of one result: the result, and a copy under its old ID with `deprecated` (`DOCTOR_ID_ALIASES`,
        plan 29, DOCTOR-07).

        Parameters
        ----------
        result : CheckResult
            The result.

        Returns
        ----------
        list[dict[str, Any]]
            One or two objects.
    """
    check: dict[str, Any] = {"id": result.id, "group": result.group.value, "status": result.status.value, "message": result.message,
                             "hint": result.hint or None, "fixable": result.fixable, "level": result.level, "details": result.details}
    aliases: list[dict[str, Any]] = [{**check, "id": old, "group": old.split(".", 1)[0], "deprecated": result.id}
                                     for old, new in DOCTOR_ID_ALIASES.items() if new == result.id]
    return [check, *aliases]


def render_json(results: list[CheckResult], root: Path | None, offline: bool, groups: list[DoctorGroup], repairs: list[dict[str, str]]) -> str:
    """
        JSON output of `jccs doctor` (plan 16, section 4.5).

        Parameters
        ----------
        results : list[CheckResult]
            The (final) results.
        root : Path | None
            Project root, or None.
        offline : bool
            Whether `--offline` was given.
        groups : list[DoctorGroup]
            Groups run.
        repairs : list[dict[str, str]]
            Repairs applied by `--fix`.

        Returns
        ----------
        str
            The JSON text, ending with a newline.
    """
    payload: dict[str, Any] = {
        "schema_version": DOCTOR_SCHEMA_VERSION,
        "jccs_version": PROGRAM_VERSION,
        "root": None if root is None else str(root),
        "offline": offline,
        "groups": [group.value for group in groups],
        "checks": [check for result in results for check in _json_checks(result)],
        "summary": summary(results),
        "repairs": repairs,
    }
    return json.dumps(payload, indent=2) + "\n"


def write_repair_log(context: DoctorContext, repairs: list[dict[str, str]]) -> Path | None:
    """
        Log of the repairs of `--fix`, in `<global>/logs/doctor-<UTC time>.log` (plan 16, section 4.7). Best effort:
        without a global directory, or when it cannot be written, there is no log.

        Parameters
        ----------
        context : DoctorContext
            Context.
        repairs : list[dict[str, str]]
            The repairs and their results.

        Returns
        ----------
        Path | None
            The log file, or None when none was written.
    """
    if context.global_directory is None or not repairs:
        return None
    stamp: str = datetime.now(timezone.utc).strftime(UTC_STAMP_FORMAT)
    try:
        with private_creation():
            folder: Path = context.global_directory / LOG_DIRECTORY
            folder.mkdir(parents=True, exist_ok=True)
            log: Path = folder / f"doctor-{stamp}.log"
            log.write_text(
                "".join(f"{item['result']}  {item['id']}  {item['action']}  {item['message']}".rstrip() + "\n" for item in repairs), encoding="utf-8"
            )
    except OSError:
        return None
    return log


def apply_repairs(todo: list[CheckResult], services: Services) -> list[dict[str, str]]:
    """
        Apply the repair of each result; a failed repair is reported on stderr and does not stop the others (plan 16,
        section 4.7). Shared by `jccs doctor --fix` and `jccs ui` (UIJ-07).

        Parameters
        ----------
        todo : list[CheckResult]
            Fixable results.
        services : Services
            Process seams (stderr).

        Returns
        ----------
        list[dict[str, str]]
            One entry per repair: id, action, result (`done` or `failed`), message.
    """
    done: list[dict[str, str]] = []
    for result in todo:
        assert result.repair is not None
        try:
            result.repair.apply()
            done.append({"id": result.id, "action": result.repair.action, "result": "done", "message": ""})
        except (OSError, JccsError) as error:
            message: str = getattr(error, "strerror", None) or str(error).splitlines()[0]
            done.append({"id": result.id, "action": result.repair.action, "result": "failed", "message": message})
            services.stderr.write(f"repair failed: {result.repair.action}: {message}\n")
    return done


def _repair(results: list[CheckResult], flags: CommandArguments, services: Services, context: DoctorContext) -> list[dict[str, str]] | None:
    """
        `--fix`: list the `auto` repairs, ask for one confirmation (unless `-y`) and apply them; then ask about each
        `confirm` repair on its own (plan 29, section 2: an installer or a committed file), which `-y` never answers
        and which are only listed without a terminal or with `--no-install`. A failure does not stop the others; every
        repair is logged.

        Parameters
        ----------
        results : list[CheckResult]
            Results of the first run.
        flags : CommandArguments
            Flags of the command.
        services : Services
            Process seams.
        context : DoctorContext
            Context.

        Returns
        ----------
        list[dict[str, str]] | None
            The repairs and their results, or None when the user declined.

        Raises
        ----------
        UsageError
            No terminal to ask and no `-y`.
    """
    todo: list[CheckResult] = [result for result in results if result.fixable]
    asked: list[CheckResult] = [result for result in results if result.level == DOCTOR_LEVEL_CONFIRM]
    if flags["no_install"].is_called:
        for result in asked:
            assert result.repair is not None
            services.stderr.write(f"not offered (--no-install): {result.repair.action}\n")
        asked = []
    if not todo and not asked:
        services.stderr.write("Nothing to repair.\n")
        return []
    done: list[dict[str, str]] = []
    declined: bool = False
    if todo:
        for result in todo:
            assert result.repair is not None
            services.stderr.write(f"repair: {result.repair.action}\n")
        if not flags["yes"].is_called:
            if not services.is_tty(services.stdin):
                raise UsageError("--fix needs a terminal to confirm.", "Add -y to repair without a question.")
            services.stderr.write(f"Apply {len(todo)} repair{'s' if len(todo) != 1 else ''}? [y/N] ")
            services.stderr.flush()
            if services.stdin.readline().strip().lower() not in CONFIRMATIONS:
                services.stderr.write("Nothing repaired.\n")
                declined = True
        if not declined:
            done.extend(apply_repairs(todo, services))
    terminal: bool = services.is_tty(services.stdin)
    for result in asked:
        assert result.repair is not None
        if not terminal:
            services.stderr.write(f"needs a terminal: {result.repair.action} (run jccs doctor --fix in a terminal to be asked)\n")
            continue
        services.stderr.write(f"{result.repair.action[:1].upper()}{result.repair.action[1:]}? [y/N] ")
        services.stderr.flush()
        if services.stdin.readline().strip().lower() in CONFIRMATIONS:
            done.extend(apply_repairs([result], services))
        else:
            services.stderr.write(f"skipped: {result.repair.action}\n")
    if declined and not done:
        return None
    write_repair_log(context, done)
    return done


def run_doctor(arguments: ParsedArguments, services: Services) -> ExitCode:
    """
        `jccs doctor`: check the installation, the shell files, the project, the global folder and the tools, and
        with `--fix` apply the safe local repairs (plan 16, section 4). Without `--fix` nothing is written.

        Parameters
        ----------
        arguments : ParsedArguments
            Parsed command line.
        services : Services
            Process seams.

        Returns
        ----------
        ExitCode
            OK without error results, ENVIRONMENT (4) with at least one (after the repairs with `--fix`).

        Raises
        ----------
        UsageError
            `-r` is not a directory, or `--fix` has no terminal to ask and no `-y`.
    """
    flags: CommandArguments = arguments.command
    context: DoctorContext = _context(flags, services)
    chosen: set[DoctorGroup] = {DoctorGroup(value) for value in flags["only"].value} or set(DoctorGroup)
    groups: list[DoctorGroup] = [group for group in DoctorGroup if group in chosen]
    results: list[CheckResult] = run_checks(context, groups)
    repairs: list[dict[str, str]] = []
    if flags["fix"].is_called:
        applied: list[dict[str, str]] | None = _repair(results, flags, services, context)
        if applied:
            repairs = applied
            results = run_checks(context, groups)
    if flags["json"].is_called:
        services.stdout.write(render_json(results, context.root, context.offline, groups, repairs))
    else:
        style: Style = Style(services.color_enabled(services.stdout, disabled=bool(arguments.value("no_color"))))
        services.stdout.write(render_text(results, context.root, style))
    return ExitCode.ENVIRONMENT if any(result.status is DoctorStatus.ERROR for result in results) else ExitCode.OK
