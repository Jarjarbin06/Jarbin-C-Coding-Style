from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path

from sources.addons.discovery import AddonCandidate
from sources.addons.inspection import check_candidate
from sources.addons.install import install_command
from sources.addons.loader import AddonStatus, addon_statuses, parse_requirements, run_disabled
from sources.addons.project import machine_disabled
from sources.addons.versions import Requirement
from sources.cli.context import CommandArguments, ParsedArguments
from sources.configs.project import ProjectConfig, find_project_root, load_project_config
from sources.constants import DISABLE_ADDONS_VARIABLE, PROJECT_DIRECTORY_NAME
from sources.enums import AddonState, ExitCode, SelfTestFormat
from sources.errors.usage import UsageError
from sources.outputs.terminal.style import Style
from sources.services import Services
from sources.subcommands.test.runner import TestCase
from sources.subcommands.addons.render import (
    CheckRow,
    render_check_json,
    render_check_text,
    render_list_json,
    render_list_text,
    render_show_json,
    render_show_text,
    render_test_empty,
)


# Why the addons of the run are disabled, by source (shown in the state column and in messages).
REASON_FLAG: str = "--no-addons"
REASON_MACHINE: str = "[addons] disable of the global config"


@dataclass(frozen=True, slots=True)
class AddonsContext:
    """
        What every action of `jccs addons` reads: the candidates, the project's `[addons] enable` and the states.
        (dataclass)

        Attributes
        ----------
        candidates : tuple[AddonCandidate, ...]
            Every addon JCCS can see.
        statuses : tuple[AddonStatus, ...]
            State of every installed or enabled addon for the project.
        run_reason : str
            Why addons are disabled for this run (`--no-addons`, `JCCS_DISABLE_ADDONS`), or "".
        machine : tuple[str, ...]
            Addons the global `[addons] disable` turns off.
    """

    candidates: tuple[AddonCandidate, ...]
    statuses: tuple[AddonStatus, ...]
    run_reason: str
    machine: tuple[str, ...]

    def reason(self, name: str) -> str:
        """
            Why an addon is disabled.

            Parameters
            ----------
            name : str
                Addon name.

            Returns
            ----------
            str
                The reason, or "" when it is not disabled.
        """
        if self.run_reason:
            return self.run_reason
        return REASON_MACHINE if name in self.machine else ""

    def status(self, name: str) -> AddonStatus | None:
        """
            Status of one addon.

            Parameters
            ----------
            name : str
                Addon name.

            Returns
            ----------
            AddonStatus | None
                The status, or None when the addon is neither installed nor enabled.
        """
        return next((status for status in self.statuses if status.name == name), None)


def _project_requirements(services: Services) -> tuple[Requirement, ...]:
    """
        `[addons] enable` of the project of the working directory (first phase: addons are not loaded yet).

        Parameters
        ----------
        services : Services
            Process seams.

        Returns
        ----------
        tuple[Requirement, ...]
            The requirements (none outside a project).

        Raises
        ----------
        ProjectConfigError
            The project configuration is invalid.
    """
    root: Path = find_project_root(services.cwd)
    config: ProjectConfig = load_project_config(root / PROJECT_DIRECTORY_NAME)
    return parse_requirements(config.addons)


def _context(arguments: ParsedArguments, services: Services) -> AddonsContext:
    """
        Candidates, project requirements and states (manifests only, never a full load).

        Parameters
        ----------
        arguments : ParsedArguments
            Parsed command line.
        services : Services
            Process seams.

        Returns
        ----------
        AddonsContext
            The context.

        Raises
        ----------
        ProjectConfigError
            The project configuration is invalid.
    """
    no_addons: bool = bool(arguments.value("no_addons"))
    disabled: bool = run_disabled(services.env, no_addons)
    run_reason: str = (REASON_FLAG if no_addons else DISABLE_ADDONS_VARIABLE) if disabled else ""
    machine: tuple[str, ...] = machine_disabled(services.env)
    candidates: tuple[AddonCandidate, ...] = tuple(services.candidates())
    statuses: tuple[AddonStatus, ...] = addon_statuses(_project_requirements(services), candidates, disabled=disabled, machine_disabled=machine)
    return AddonsContext(candidates, statuses, run_reason, machine)


def _installed(name: str, context: AddonsContext) -> AddonCandidate:
    """
        The candidate of an addon named on the command line.

        Parameters
        ----------
        name : str
            Addon name.
        context : AddonsContext
            The context.

        Returns
        ----------
        AddonCandidate
            The candidate.

        Raises
        ----------
        UsageError
            No installed addon has that name (exit 2).
    """
    for candidate in context.candidates:
        if candidate.name == name:
            return candidate
    listed: str = ", ".join(candidate.name for candidate in context.candidates) or "none"
    raise UsageError(f"The addon '{name}' is not installed (installed addons: {listed}).", f"Install it with: {install_command(name)}")


def _refuse_disabled(context: AddonsContext, action: str) -> None:
    """
        Refuse `--show` and `--check` when addons are disabled for the run: they import addon code.

        Parameters
        ----------
        context : AddonsContext
            The context.
        action : str
            The flag (`--show`, `--check`).

        Returns
        ----------
        None
            Nothing.

        Raises
        ----------
        UsageError
            Addons are disabled for this run (exit 2).
    """
    if context.run_reason:
        raise UsageError(f"{action} imports addons, but addons are disabled for this run ({context.run_reason}).",
                         f"Run it without --no-addons and with {DISABLE_ADDONS_VARIABLE} unset.")


def _check_rows(candidates: Sequence[AddonCandidate], context: AddonsContext) -> list[CheckRow]:
    """
        Full load of some addons, one row each; addons turned off on this machine are skipped.

        Parameters
        ----------
        candidates : Sequence[AddonCandidate]
            The addons to check.
        context : AddonsContext
            The context.

        Returns
        ----------
        list[CheckRow]
            The rows, in the order of the candidates.
    """
    rows: list[CheckRow] = []
    for candidate in candidates:
        status: AddonStatus | None = context.status(candidate.name)
        reason: str = context.reason(candidate.name)
        if reason:
            rows.append(CheckRow(candidate, status, AddonState.DISABLED.value, reason))
            continue
        problem: str | None = check_candidate(candidate, context.candidates)
        rows.append(CheckRow(candidate, status, "ok" if problem is None else "error", problem or ""))
    return rows


def _run_tests(arguments: ParsedArguments, services: Services, context: AddonsContext) -> ExitCode:
    """
        `jccs addons --test [<name>]` (plan 18, section 12.3): the checks every installed addon (or the named one)
        ships, run by the runner of `jccs test` with its flags and output. Addons turned off on this machine are
        skipped with a notice.

        Parameters
        ----------
        arguments : ParsedArguments
            Parsed command line.
        services : Services
            Process seams.
        context : AddonsContext
            The context.

        Returns
        ----------
        ExitCode
            OK when every test passed (or for `--list`), FINDINGS (84) when one failed.

        Raises
        ----------
        UsageError
            Addons are disabled for this run, the named addon is not installed, or nothing matches `--filter` (exit 2).
    """
    from sources.addons.selftest import addon_test_cases
    from sources.subcommands.test.handler import TestOptions, run_test_cases, test_options

    _refuse_disabled(context, "--test")
    flags: CommandArguments = arguments.command
    options: TestOptions = test_options(flags, SelfTestFormat.JSON if flags["json"].is_called else None)
    chosen: tuple[AddonCandidate, ...] = (_installed(flags.operands[0], context),) if flags.operands else context.candidates
    cases: list[TestCase] = []
    for candidate in chosen:
        reason: str = context.reason(candidate.name)
        if reason:
            services.stderr.write(f"jccs: notice: addon {candidate.name} skipped: disabled by {reason}\n")
            continue
        cases.extend(addon_test_cases(candidate, context.candidates))
    if not cases and options.pattern is None and options.report_format is SelfTestFormat.TEXT and options.output is None:
        services.stdout.write(render_test_empty(bool(context.candidates)))
        return ExitCode.OK
    return run_test_cases(cases, options, services, no_color=bool(arguments.value("no_color")), list_command="jccs addons --test --list", allow_empty=True)


def _action(flags: CommandArguments) -> str:
    """
        Action of the command line: `show`, `check`, `test` or `list` (the default).

        Parameters
        ----------
        flags : CommandArguments
            Flags of the command.

        Returns
        ----------
        str
            The action.

        Raises
        ----------
        UsageError
            An addon name is given without `--check` or `--test`, or more than one is given (exit 2).
    """
    action: str = "show" if flags["show"].is_called else "check" if flags["check"].is_called else "test" if flags["test"].is_called else "list"
    if len(flags.operands) > 1:
        raise UsageError(f"Too many addon names: {' '.join(str(item) for item in flags.operands)}.",
                         "--check and --test take one addon name, or none for every addon.")
    if flags.operands and action not in ("check", "test"):
        raise UsageError(f"Unexpected argument '{flags.operands[0]}'.",
                         f"An addon name goes after --check or --test (jccs addons --test {flags.operands[0]}), or --show.")
    return action


def run_addons(arguments: ParsedArguments, services: Services) -> ExitCode:
    """
        Entry point of `jccs addons` (plan 18, section 6.2): read-only listing, details and full load of the
        installed addons.

        Parameters
        ----------
        arguments : ParsedArguments
            Parsed command line.
        services : Services
            Process seams.

        Returns
        ----------
        ExitCode
            OK; CONFIG (3) when `--check` finds a broken addon or `--show` an invalid manifest; FINDINGS (84) when a
            test of `--test` fails.

        Raises
        ----------
        UsageError
            Unknown addon name, a name without `--check`/`--test`, `--show`/`--check`/`--test` with addons disabled,
            or a `--filter` that matches nothing (exit 2).
        ProjectConfigError
            The project configuration is invalid.
    """
    flags: CommandArguments = arguments.command
    action: str = _action(flags)
    as_json: bool = flags["json"].is_called
    style: Style = Style(services.color_enabled(services.stdout, disabled=bool(arguments.value("no_color"))))
    context: AddonsContext = _context(arguments, services)
    if action == "test":
        return _run_tests(arguments, services, context)
    if action == "show":
        _refuse_disabled(context, "--show")
        candidate: AddonCandidate = _installed(flags["show"].value, context)
        status: AddonStatus | None = context.status(candidate.name)
        reason: str = context.reason(candidate.name)
        services.stdout.write(render_show_json(candidate, status, reason) if as_json else render_show_text(candidate, status, reason, style))
        return ExitCode.CONFIG if status is not None and status.state is AddonState.INVALID else ExitCode.OK
    if action == "check":
        _refuse_disabled(context, "--check")
        chosen: tuple[AddonCandidate, ...] = (_installed(flags.operands[0], context),) if flags.operands else context.candidates
        rows: list[CheckRow] = _check_rows(chosen, context)
        services.stdout.write(render_check_json(rows) if as_json else render_check_text(rows, style))
        return ExitCode.CONFIG if any(row.result == "error" for row in rows) else ExitCode.OK
    services.stdout.write(render_list_json(context.statuses, context.reason) if as_json else render_list_text(context.statuses, context.reason, style))
    return ExitCode.OK
