from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from sources.addons.addon_set import AddonSet, LoadedAddon
from sources.addons.discovery import AddonCandidate, addons_disabled, find_candidates
from sources.addons.install import install_command
from sources.addons.manifest import validate_manifest
from sources.addons.versions import Requirement, parse_requirement
from sources.enums import AddonState
from sources.errors.addons import AddonLoadError, AddonMissingError
from sources.errors.base import JccsError, error_message


@dataclass(frozen=True, slots=True)
class AddonStatus:
    """
        One addon as `jccs addons` lists it for a project (plan 18, section 6.2).
        (dataclass)

        Attributes
        ----------
        name : str
            Addon name.
        state : AddonState
            Its state for this project.
        candidate : AddonCandidate | None
            Where it is installed (None for a missing addon).
        manifest : Any
            The validated `Addon`, or None (missing, invalid, disabled, or not imported).
        problem : str | None
            Why it is invalid or missing.
        required_by : tuple[str, ...]
            Addons that require it.
        constraint : str
            Version constraint of the project (`>=1.0`), or "".
    """

    name: str
    state: AddonState
    candidate: AddonCandidate | None = None
    manifest: Any = None
    problem: str | None = None
    required_by: tuple[str, ...] = ()
    constraint: str = ""


def parse_requirements(values: Iterable[str], *, owner: str = "[addons] enable") -> tuple[Requirement, ...]:
    """
        Parse the requirements of `[addons] enable`, refusing an addon listed twice.

        Parameters
        ----------
        values : Iterable[str]
            The entries.
        owner : str
            Where they were written, for messages.

        Returns
        ----------
        tuple[Requirement, ...]
            The requirements.

        Raises
        ----------
        AddonLoadError
            An entry is malformed, reserved, or repeated.
    """
    from jccs_api.addon import RESERVED_NAMES

    found: dict[str, Requirement] = {}
    for value in values:
        if not value.strip():
            continue
        requirement: Requirement = parse_requirement(value, owner=owner)
        if requirement.name in RESERVED_NAMES:
            raise AddonLoadError(f"{owner}: '{requirement.name}' is built into JCCS, not an addon.", "Remove it from [addons] enable.")
        if requirement.name in found:
            raise AddonLoadError(f"{owner}: the addon '{requirement.name}' is listed twice.")
        found[requirement.name] = requirement
    return tuple(found.values())


def _missing(requirement: Requirement, candidate: AddonCandidate | None, installed: Sequence[str], required_by: str | None) -> AddonMissingError:
    """
        Error for an addon that is not installed or not in the required version range.

        Parameters
        ----------
        requirement : Requirement
            What is needed.
        candidate : AddonCandidate | None
            What is installed under that name.
        installed : Sequence[str]
            Names of the installed addons.
        required_by : str | None
            Addon that requires it, or None when the project enables it.

        Returns
        ----------
        AddonMissingError
            The error.
    """
    source: str = f"required by the addon {required_by}" if required_by else "enabled in [addons] enable"
    command: str = install_command(requirement.name)
    if candidate is None:
        listed: str = ", ".join(installed) if installed else "none"
        return AddonMissingError(f"The addon '{requirement.name}' ({source}) is not installed (installed addons: {listed}).",
                                 f"Install it with: {command}")
    return AddonMissingError(
        f"The addon '{requirement.name}' {candidate.version} is installed, but '{requirement}' is {source}.",
        f"Install a matching version with: {command}=='<version>' (or change the constraint).",
    )


def import_candidate(candidate: AddonCandidate, supported: tuple[int, int] | None = None) -> Any:
    """
        Import and validate the manifest of a candidate.

        Parameters
        ----------
        candidate : AddonCandidate
            The candidate.
        supported : tuple[int, int] | None
            API (major, revision) of the running JCCS; None reads `jccs_api`.

        Returns
        ----------
        Any
            The validated `Addon`.

        Raises
        ----------
        AddonLoadError
            The candidate is refused, the import fails, or the manifest is invalid.
    """
    if candidate.problem is not None:
        raise AddonLoadError(f"{candidate.label}: {candidate.problem}.")
    try:
        value: Any = candidate.import_manifest()
    except JccsError as error:
        raise AddonLoadError(f"{candidate.label}: invalid manifest: {error_message(error)}", error.hint) from None
    except Exception as error:  # noqa: BLE001 - addon code may raise anything while importing
        raise AddonLoadError(f"{candidate.label}: cannot import the manifest {candidate.value}: {type(error).__name__}: {error}") from None
    return validate_manifest(value, candidate, supported)


def load_addons(
        requirements: Sequence[Requirement],
        candidates: Sequence[AddonCandidate],
        *,
        disabled: bool = False,
        machine_disabled: Iterable[str] = (),
        supported: tuple[int, int] | None = None,
) -> AddonSet:
    """
        Load the addons a project enables, and the addons they require (plan 18, sections 4.3 and 5.1; ADD-19).

        Parameters
        ----------
        requirements : Sequence[Requirement]
            `[addons] enable` of the project.
        candidates : Sequence[AddonCandidate]
            Every addon JCCS can see (`find_candidates`).
        disabled : bool
            `--no-addons` or JCCS_DISABLE_ADDONS: load nothing.
        machine_disabled : Iterable[str]
            Global `[addons] disable`: never loaded on this machine.
        supported : tuple[int, int] | None
            API (major, revision) of the running JCCS; None reads `jccs_api`.

        Returns
        ----------
        AddonSet
            The loaded addons, required ones first.

        Raises
        ----------
        AddonMissingError
            An enabled or required addon is not installed, or not in range.
        AddonLoadError
            A manifest is invalid, targets another API, or `requires` form a cycle.
    """
    if disabled:
        return AddonSet((), disabled=True, skipped=tuple(requirement.name for requirement in requirements))
    off: frozenset[str] = frozenset(machine_disabled)
    by_name: Mapping[str, AddonCandidate] = {candidate.name: candidate for candidate in candidates}
    installed: tuple[str, ...] = tuple(sorted(name for name, candidate in by_name.items() if candidate.problem is None))
    loaded: dict[str, LoadedAddon] = {}
    required_by: dict[str, list[str]] = {}
    skipped: list[str] = []
    order: list[str] = []

    def visit(requirement: Requirement, parent: str | None, stack: tuple[str, ...]) -> None:
        """
            Load one addon and, first, the addons it requires.

            Parameters
            ----------
            requirement : Requirement
                The addon and its constraints.
            parent : str | None
                Addon that requires it, or None.
            stack : tuple[str, ...]
                Addons being loaded (cycle detection).

            Returns
            ----------
            None
                Nothing.
        """
        name: str = requirement.name
        if name in stack:
            raise AddonLoadError("The addons require each other: " + " -> ".join((*stack[stack.index(name):], name)) + ".",
                                 "Remove one of the requirements.")
        if parent is not None:
            required_by.setdefault(name, []).append(parent)
        if name in off:
            if name not in skipped:
                skipped.append(name)
            return
        candidate: AddonCandidate | None = by_name.get(name)
        if candidate is None:
            raise _missing(requirement, None, installed, parent)
        if not requirement.accepts(candidate.version):
            raise _missing(requirement, candidate, installed, parent)
        if name in loaded:
            return
        manifest: Any = import_candidate(candidate, supported)
        for item in manifest.requires:
            visit(parse_requirement(item, owner=f"{candidate.label} requires"), name, (*stack, name))
        loaded[name] = LoadedAddon(candidate, manifest, AddonState.ENABLED if parent is None else AddonState.REQUIRED)
        order.append(name)

    for requirement in requirements:
        visit(requirement, None, ())
    enabled: frozenset[str] = frozenset(requirement.name for requirement in requirements)
    addons: list[LoadedAddon] = []
    for name in order:
        addon: LoadedAddon = loaded[name]
        state: AddonState = AddonState.ENABLED if name in enabled else AddonState.REQUIRED
        addons.append(LoadedAddon(addon.candidate, addon.manifest, state, tuple(dict.fromkeys(required_by.get(name, ())))))
    return AddonSet(addons, skipped=skipped)


def addon_statuses(
        requirements: Sequence[Requirement],
        candidates: Sequence[AddonCandidate],
        *,
        disabled: bool = False,
        machine_disabled: Iterable[str] = (),
        supported: tuple[int, int] | None = None,
) -> tuple[AddonStatus, ...]:
    """
        State of every installed or enabled addon for a project, importing manifests only (`jccs addons`,
        `info --addons`, `doctor`). Never raises for one broken addon: it is listed as invalid.

        Parameters
        ----------
        requirements : Sequence[Requirement]
            `[addons] enable` of the project.
        candidates : Sequence[AddonCandidate]
            Every addon JCCS can see.
        disabled : bool
            `--no-addons` or JCCS_DISABLE_ADDONS.
        machine_disabled : Iterable[str]
            Global `[addons] disable`.
        supported : tuple[int, int] | None
            API (major, revision) of the running JCCS.

        Returns
        ----------
        tuple[AddonStatus, ...]
            One status per addon, sorted by name.
    """
    off: frozenset[str] = frozenset(machine_disabled)
    wanted: dict[str, Requirement] = {requirement.name: requirement for requirement in requirements}
    manifests: dict[str, Any] = {}
    problems: dict[str, str] = {}
    for candidate in candidates:
        if disabled or candidate.name in off:
            continue
        try:
            manifests[candidate.name] = import_candidate(candidate, supported)
        except JccsError as error:
            problems[candidate.name] = error_message(error)
    required: dict[str, list[str]] = {}
    pending: list[str] = [name for name in wanted if name in manifests]
    seen: set[str] = set()
    while pending:
        name: str = pending.pop(0)
        if name in seen:
            continue
        seen.add(name)
        for item in manifests[name].required_names:
            required.setdefault(item, []).append(name)
            if item in manifests:
                pending.append(item)
    statuses: list[AddonStatus] = []
    by_name: dict[str, AddonCandidate] = {candidate.name: candidate for candidate in candidates}
    for name in sorted(set(by_name) | set(wanted) | set(required)):
        candidate: AddonCandidate | None = by_name.get(name)
        constraint: str = wanted[name].constraint if name in wanted else ""
        parents: tuple[str, ...] = tuple(dict.fromkeys(required.get(name, ())))
        state: AddonState
        problem: str | None = None
        if disabled or name in off:
            state = AddonState.DISABLED
        elif candidate is None:
            state, problem = AddonState.MISSING, f"not installed; install it with: {install_command(name)}"
        elif name in problems:
            state, problem = AddonState.INVALID, problems[name]
        elif name in wanted and not wanted[name].accepts(candidate.version):
            state, problem = AddonState.MISSING, f"{candidate.version} is installed, the project needs {wanted[name]}"
        elif name in wanted:
            state = AddonState.ENABLED
        elif parents:
            state = AddonState.REQUIRED
        else:
            state = AddonState.AVAILABLE
        statuses.append(AddonStatus(name, state, candidate, manifests.get(name), problem, parents, constraint))
    return tuple(statuses)


def discover(env: Mapping[str, str], cwd: Path) -> tuple[AddonCandidate, ...]:
    """
        Every addon JCCS can see from the environment of the process.

        Parameters
        ----------
        env : Mapping[str, str]
            Environment variables.
        cwd : Path
            Working directory.

        Returns
        ----------
        tuple[AddonCandidate, ...]
            The candidates.
    """
    return find_candidates(env, cwd)


def run_disabled(env: Mapping[str, str], no_addons: bool) -> bool:
    """
        Whether addons are disabled for this run (`--no-addons` or JCCS_DISABLE_ADDONS).

        Parameters
        ----------
        env : Mapping[str, str]
            Environment variables.
        no_addons : bool
            Whether `--no-addons` was given.

        Returns
        ----------
        bool
            True when disabled.
    """
    return no_addons or addons_disabled(env)
