import json
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from sources.cli.context import CommandArguments, ParsedArguments
from sources.constants import (
    CONFIRMATIONS,
    INSTALL_ROOT,
    INSTALLER_PIPX,
    INSTALLER_UV,
    METHOD_ARCHIVE,
    METHOD_GIT,
    METHOD_RELEASE,
    PIN_LATEST,
    PROGRAM_NAME,
    PROGRAM_VERSION,
)
from sources.enums import ExitCode
from sources.errors.base import JccsError
from sources.errors.environment import ProjectEnvironmentError
from sources.errors.usage import UsageError
from sources.integrations.git.repository import run_git
from sources.integrations.update.addons import (
    AddonDistribution,
    TargetApi,
    api_problem,
    installed_addons,
    invalid_addons,
    revision_warning,
    target_api,
)
from sources.integrations.update.installers import (
    CommandRunner,
    InstallTarget,
    available_releases,
    detect_install,
    install,
    manual_command,
    restore,
    run_command,
)
from sources.integrations.update.notice import remember_latest
from sources.integrations.update.releases import Fetcher, Release, Version, find_release, http_fetcher, parse_release_version, release_notes, select_latest
from sources.integrations.update.state import PreviousInstall, UpdateState, load_state, save_state, state_directory
from sources.services import Services
from sources.utils.build_info import BuildInfo, collect_build_info


# Version of the `update --json` output.
UPDATE_REPORT_VERSION: int = 1


@dataclass(frozen=True, slots=True)
class UpdateContext:
    """
        Everything `update` works with; the network and the commands are injectable for tests.
        (dataclass)

        Attributes
        ----------
        services : Services
            Process seams.
        environment : Any
            Environment used for git and HTTP (None: the process environment).
        fetch : Fetcher
            HTTP fetcher.
        runner : CommandRunner
            Command runner (installers, uv).
        build : BuildInfo
            Where the running JCCS comes from.
        target : InstallTarget
            Install method.
        current : Version
            Running version.
        state_directory : Path
            Update state directory.
        state : UpdateState
            Remembered channel, pin and previous install.
        addons : tuple[AddonDistribution, ...]
            Addon distributions installed next to JCCS (metadata only, plan 18 section 11.8).
    """

    services: Services
    environment: Any
    fetch: Fetcher
    runner: CommandRunner
    build: BuildInfo
    target: InstallTarget
    current: Version
    state_directory: Path
    state: UpdateState
    addons: tuple[AddonDistribution, ...] = ()


def _context(services: Services, fetch: Fetcher | None, runner: CommandRunner | None, build: BuildInfo | None, target: InstallTarget | None,
             addons: Sequence[AddonDistribution] | None = None) -> UpdateContext:
    """
        Build the context of a run.

        Parameters
        ----------
        services : Services
            Process seams.
        fetch : Fetcher | None
            HTTP fetcher (default: the network).
        runner : CommandRunner | None
            Command runner (default: subprocess).
        build : BuildInfo | None
            Build information (default: detected).
        target : InstallTarget | None
            Install method (default: detected).
        addons : Sequence[AddonDistribution] | None
            Installed addons (default: read from the distribution metadata of the running environment).

        Returns
        ----------
        UpdateContext
            The context.
    """
    environment: Any = services.env or None
    build = build or collect_build_info()
    current: Version = parse_release_version(build.version) or parse_release_version(PROGRAM_VERSION)  # type: ignore[assignment]
    directory: Path = state_directory(services.env)
    return UpdateContext(
        services=services,
        environment=environment,
        fetch=fetch or http_fetcher(services.env),
        runner=runner or run_command,
        build=build,
        target=target or detect_install(build.source, INSTALL_ROOT),
        current=current,
        state_directory=directory,
        state=load_state(directory),
        addons=tuple(installed_addons() if addons is None else addons),
    )


def _describe(context: UpdateContext) -> str:
    """
        Short description of the installation.

        Parameters
        ----------
        context : UpdateContext
            The context.

        Returns
        ----------
        str
            e.g. "jccs 2.0.0 (pypi via pipx)".
    """
    target: InstallTarget = context.target
    method: str = f"{target.method} via {target.installer}" if target.installer else target.method
    return f"{PROGRAM_NAME} {context.current.text} ({method})"


def _payload(context: UpdateContext, action: str, channel: str, latest: Release | None, **extra: Any) -> dict[str, Any]:
    """
        JSON output of a run.

        Parameters
        ----------
        context : UpdateContext
            The context.
        action : str
            "check", "update", "pin", "rollback" or "notes".
        channel : str
            Channel used.
        latest : Release | None
            Latest release of the channel.
        **extra : Any
            Action-specific keys.

        Returns
        ----------
        dict[str, Any]
            The object.
    """
    return {
        "schema_version": UPDATE_REPORT_VERSION,
        "action": action,
        "current": context.current.text,
        "latest": latest.version.text if latest else None,
        "channel": channel,
        "pinned": context.state.pinned,
        "install": {
            "method": context.target.method,
            "installer": context.target.installer,
            "location": str(context.target.location),
            "updatable": context.target.problem is None,
        },
        **extra,
    }


def _emit(context: UpdateContext, as_json: bool, payload: dict[str, Any], text: str) -> None:
    """
        Write the result (JSON object or text) on stdout.

        Parameters
        ----------
        context : UpdateContext
            The context.
        as_json : bool
            JSON output.
        payload : dict[str, Any]
            JSON object.
        text : str
            Text output.

        Returns
        ----------
        None
            Nothing.
    """
    context.services.stdout.write(json.dumps(payload, indent=2) + "\n" if as_json else text.rstrip("\n") + "\n")


def _confirm(context: UpdateContext, question: str, assume_yes: bool) -> bool:
    """
        Ask before changing the installation (plan 02: never hang without a terminal).

        Parameters
        ----------
        context : UpdateContext
            The context.
        question : str
            The question.
        assume_yes : bool
            `--yes`.

        Returns
        ----------
        bool
            True to proceed.

        Raises
        ----------
        UsageError
            No --yes and standard input is not a terminal.
    """
    if assume_yes:
        return True
    services: Services = context.services
    if not services.is_tty(services.stdin):
        raise UsageError("Cannot prompt for confirmation: standard input is not a terminal.", "Add --yes to update without confirmation.")
    services.stderr.write(f"{question} [y/N] ")
    services.stderr.flush()
    return services.stdin.readline().strip().lower() in CONFIRMATIONS


def _save(context: UpdateContext) -> None:
    """
        Save the update state.

        Parameters
        ----------
        context : UpdateContext
            The context.

        Returns
        ----------
        None
            Nothing.

        Raises
        ----------
        ProjectEnvironmentError
            The state directory cannot be written.
    """
    try:
        save_state(context.state_directory, context.state)
    except OSError as error:
        raise ProjectEnvironmentError(f"Cannot write the update state in '{context.state_directory}': {error.strerror}.") from None


def _target_api(context: UpdateContext, version: str, release: Release | None) -> TargetApi:
    """
        Addon API of the target release (plan 18, section 8): the `Addon API:` line of its release notes, read only
        when an addon is installed; when the notes cannot be read (offline, no section), the API major tied to the
        JCCS major.

        Parameters
        ----------
        context : UpdateContext
            The context.
        version : str
            Target JCCS version.
        release : Release | None
            Target release (None for a rollback: no notes are read).

        Returns
        ----------
        TargetApi
            The API.
    """
    notes: str | None = None
    if context.addons and release is not None:
        try:
            notes = release_notes(context.fetch, context.environment or context.services.env, release)
        except (JccsError, OSError, ValueError):
            notes = None
    return target_api(version, notes)


def _warn_conflicts(context: UpdateContext, version: str, release: Release | None = None) -> frozenset[str]:
    """
        Warn, before installing, about every addon the target release would make invalid (plan 18, sections 8 and
        11.8): its `Requires-Dist` refuses the target JCCS version, or the target provides another API major (read
        from its release notes, else from its version). The update goes on: the addon stays installed and unused
        until a compatible version is installed. No addon code is imported.

        Parameters
        ----------
        context : UpdateContext
            The context.
        version : str
            Target JCCS version.
        release : Release | None
            Target release, for its notes.

        Returns
        ----------
        frozenset[str]
            Names of the addons that would be invalid.
    """
    if not context.addons:
        return frozenset()
    from sources.addons.manifest import supported_api

    current: tuple[int, int] = supported_api()
    target: TargetApi = _target_api(context, version, release)
    reason: str | None = api_problem(target, current)
    invalid: list[str] = []
    for name, message in invalid_addons(context.addons, version, target, current):
        context.services.stderr.write(f"jccs: warning: {message}\n")
        invalid.append(name)
    older: str | None = revision_warning(target, current) if reason is None else None
    if older is not None:
        context.services.stderr.write(f"jccs: warning: {older}\n")
    return frozenset(invalid)


def _addons_kept(context: UpdateContext, version: str, failed: tuple[str, ...], invalid: frozenset[str] = frozenset()) -> tuple[list[dict[str, Any]], str]:
    """
        What happened to the addons during an install (plan 18, section 11.8): re-injected (pipx), reinstalled
        (uv tool), or left in the environment (pip, git checkout). A failed `pipx inject` is reported on stderr with
        the exact command to run; the update is not undone (ADD-22).

        Parameters
        ----------
        context : UpdateContext
            The context.
        version : str
            Version installed.
        failed : tuple[str, ...]
            `pipx inject` commands that failed.
        invalid : frozenset[str]
            Addons the installed version makes invalid (`_warn_conflicts`): `compatible` is false for them.

        Returns
        ----------
        tuple[list[dict[str, Any]], str]
            One JSON object per addon, and the text line ("" without addon).
    """
    if not context.addons:
        return [], ""
    installer: str | None = context.target.installer
    done: str = {INSTALLER_PIPX: "reinjected", INSTALLER_UV: "reinstalled"}.get(installer or "", "kept")
    entries: list[dict[str, Any]] = []
    for addon in context.addons:
        command: str | None = next((item for item in failed if item.split()[-1] in (addon.pinned, addon.distribution)), None)
        if command is not None:
            context.services.stderr.write(f"jccs: warning: the addon {addon.distribution} was not injected again; run: {command}\n")
        entries.append({
            "name": addon.name, "distribution": addon.distribution, "version": addon.version, "compatible": addon.accepts(version) and addon.name not in invalid,
            "result": "failed" if command is not None else done, "command": command,
        })
    kept: list[str] = [f"{entry['distribution']} {entry['version']}" for entry in entries if entry["result"] != "failed"]
    verb: str = {"reinjected": "injected again", "reinstalled": "reinstalled", "kept": "kept in the environment"}[done]
    return entries, f"Addons {verb}: {', '.join(kept)}." if kept else ""


def _rollback(context: UpdateContext, as_json: bool, assume_yes: bool) -> ExitCode:
    """
        `--rollback`: reinstall the version recorded before the last update; the pin is removed and the two
        installs swap (a second --rollback goes forward again).

        Parameters
        ----------
        context : UpdateContext
            The context.
        as_json : bool
            JSON output.
        assume_yes : bool
            `--yes`.

        Returns
        ----------
        ExitCode
            OK.

        Raises
        ----------
        ProjectEnvironmentError
            Nothing to roll back to, or the rollback failed.
    """
    previous = context.state.previous
    if previous is None:
        raise ProjectEnvironmentError("Nothing to roll back to: no update was recorded.")
    if not _confirm(context, f"Roll back {_describe(context)} to {previous.version}?", assume_yes):
        context.services.stderr.write("jccs: rollback cancelled\n")
        return ExitCode.OK
    invalid: frozenset[str] = _warn_conflicts(context, previous.version)
    failed: tuple[str, ...] = restore(context.target, previous, runner=context.runner, environment=context.environment, addons=context.addons)
    entries, line = _addons_kept(context, previous.version, failed, invalid)
    reference: str = previous.reference if context.target.method in (METHOD_RELEASE, METHOD_ARCHIVE) else ""
    if context.target.method == METHOD_GIT:
        reference = run_git(context.target.location, "rev-parse", "HEAD", environment=context.environment).decode().strip()
    context.state.previous = PreviousInstall(context.current.text, context.target.method, reference)
    context.state.pinned = None
    _save(context)
    remember_latest(context.services.env, None)
    _emit(context, as_json, _payload(context, "rollback", context.state.channel, None, result="rolled_back", to=previous.version, **({"addons": entries} if entries else {})),
          f"Rolled back {PROGRAM_NAME} from {context.current.text} to {previous.version}." + (f"\n{line}" if line else ""))
    return ExitCode.OK


def run_update(
        arguments: ParsedArguments,
        services: Services,
        *,
        fetch: Fetcher | None = None,
        runner: CommandRunner | None = None,
        build: BuildInfo | None = None,
        target: InstallTarget | None = None,
        addons: Sequence[AddonDistribution] | None = None,
) -> ExitCode:
    """
        `jccs update` (plan 02 section 7, plan 12): check, install, pin, roll back JCCS itself, and print release
        notes. The install method (git checkout, PyPI, GitHub release binary) decides how; the channel and the pin
        are remembered per user. The only command that uses the network (plan 01).

        Parameters
        ----------
        arguments : ParsedArguments
            Parsed command line.
        services : Services
            Process seams.
        fetch : Fetcher | None
            HTTP fetcher (tests).
        runner : CommandRunner | None
            Command runner (tests).
        build : BuildInfo | None
            Build information (tests).
        target : InstallTarget | None
            Install method (tests).
        addons : Sequence[AddonDistribution] | None
            Installed addons (tests; default: read from the distribution metadata).

        Returns
        ----------
        ExitCode
            OK, or UPDATE_AVAILABLE (10) for `--check` when a newer version exists.

        Raises
        ----------
        UsageError
            Unknown --pin version, or no terminal to confirm.
        ProjectEnvironmentError
            Network failure, unsupported install method, or failed installation.
    """
    flags: CommandArguments = arguments.command
    context: UpdateContext = _context(services, fetch, runner, build, target, addons)
    as_json: bool = flags["json"].is_called
    assume_yes: bool = flags["yes"].is_called
    if flags["rollback"].is_called:
        return _rollback(context, as_json, assume_yes)
    channel: str = str(flags["channel"].value) if flags["channel"].is_called else context.state.channel
    releases: list[Release] = available_releases(context.target, context.fetch, context.environment or services.env)
    latest: Release | None = select_latest(releases, beta=channel == "beta")
    pin: str | None = str(flags["pin"].value) if flags["pin"].is_called else None
    if flags["notes"].is_called:
        wanted: Release | None = latest if pin in (None, PIN_LATEST) else find_release(releases, pin)
        if wanted is None:
            raise UsageError(f"No release {pin or 'on the ' + channel + ' channel'}.")
        notes: str = release_notes(context.fetch, services.env, wanted)
        _emit(context, as_json, _payload(context, "notes", channel, latest, version=wanted.version.text, notes=notes), notes)
        return ExitCode.OK
    if flags["check"].is_called:
        pinned: str | None = context.state.pinned
        available: bool = latest is not None and latest.version > context.current and pinned is None
        if latest is None:
            text: str = f"{_describe(context)}: no release on the {channel} channel"
        elif pinned is not None:
            text = f"{_describe(context)}: pinned to {pinned} (latest {channel}: {latest.version.text})"
        elif available:
            text = f"{_describe(context)}: update available: {latest.version.text} ({channel})"
        else:
            text = f"{_describe(context)}: up to date ({channel})"
        if latest is not None and channel == context.state.channel:
            remember_latest(services.env, latest.version.text, current=context.current.text)
        _emit(context, as_json, _payload(context, "check", channel, latest, update_available=available), text)
        return ExitCode.UPDATE_AVAILABLE if available else ExitCode.OK
    new_pin: str | None = context.state.pinned
    if pin is not None:
        desired: Release | None = latest if pin == PIN_LATEST else find_release(releases, pin)
        if desired is None:
            known: str = ", ".join(release.version.text for release in sorted(releases, key=lambda item: item.version, reverse=True)[:5]) or "none"
            raise UsageError(f"No release {pin}." if pin != PIN_LATEST else f"No release on the {channel} channel.", f"Recent releases: {known}.")
        new_pin = None if pin == PIN_LATEST else desired.version.text
    elif context.state.pinned is not None:
        _emit(context, as_json, _payload(context, "update", channel, latest, result="pinned"),
              f"{_describe(context)} is pinned to {context.state.pinned}; run jccs update --pin latest to unpin.")
        return ExitCode.OK
    else:
        desired = latest
    if desired is None:
        raise ProjectEnvironmentError(f"No release published on the {channel} channel.")
    action: str = "pin" if pin is not None else "update"
    if desired.version == context.current:
        context.state.channel = channel
        context.state.pinned = new_pin
        _save(context)
        status: str = f"pinned to {new_pin}" if new_pin else "up to date"
        _emit(context, as_json, _payload(context, action, channel, latest, result="up_to_date", to=desired.version.text), f"{_describe(context)} is {status}.")
        return ExitCode.OK
    invalid: frozenset[str] = _warn_conflicts(context, desired.version.text, desired)
    if not _confirm(context, f"Update {_describe(context)} to {desired.version.text}?", assume_yes):
        services.stderr.write("jccs: update cancelled\n")
        return ExitCode.OK
    if context.target.problem is not None:
        raise ProjectEnvironmentError(f"Cannot update: {context.target.problem}.", f"Install it yourself: {manual_command(context.target, desired.version.text)}")
    previous, failed = install(
        context.target, desired, context.current.text,
        fetch=context.fetch, runner=context.runner, environment=context.environment, state_directory=context.state_directory, addons=context.addons,
    )
    entries, line = _addons_kept(context, desired.version.text, failed, invalid)
    remember_latest(services.env, None)
    context.state.previous = previous
    context.state.channel = channel
    context.state.pinned = new_pin
    _save(context)
    pinned_note: str = " and pinned it" if new_pin else ""
    _emit(context, as_json, _payload(context, action, channel, latest, result="updated", to=desired.version.text, **({"addons": entries} if entries else {})),
          f"Updated {PROGRAM_NAME} from {context.current.text} to {desired.version.text}{pinned_note}." + (f"\n{line}" if line else ""))
    return ExitCode.OK
