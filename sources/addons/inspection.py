from collections.abc import Sequence
from pathlib import Path
from typing import Any

from sources.addons.addon_set import AddonSet, LoadedAddon, resolve_reference
from sources.addons.discovery import AddonCandidate
from sources.addons.loader import import_candidate
from sources.addons.versions import Requirement, parse_requirement
from sources.constants import PRESET_FILE_SUFFIX, RULESET_FILE_NAME
from sources.errors.base import JccsError, error_message


# Manifest fields that hold lazy references, in the order `jccs addons --show` lists them.
REFERENCE_FIELDS: tuple[str, ...] = ("primitives", "fixers", "errors", "selftest")


def api_text(manifest: Any) -> str:
    """
        API a manifest targets, as `jccs addons` prints it: `1`, or `1.2` when it needs a revision.

        Parameters
        ----------
        manifest : Any
            The `Addon`, or None.

        Returns
        ----------
        str
            The API, or "" when unknown.
    """
    version: Any = getattr(manifest, "api_version", None)
    if not isinstance(version, tuple) or len(version) != 2:
        return ""
    major, revision = version
    return f"{major}.{revision}" if revision else str(major)


def peek_manifest(candidate: AddonCandidate) -> Any:
    """
        The object an entry point names, without validation (the API of an invalid addon, for listings).

        Parameters
        ----------
        candidate : AddonCandidate
            The candidate.

        Returns
        ----------
        Any
            The object, or None when it cannot be imported or the candidate was refused before import.
    """
    if candidate.problem is not None:
        return None
    try:
        return candidate.import_manifest()
    except Exception:  # noqa: BLE001 - addon code may raise anything while importing
        return None


def ruleset_names(manifest: Any) -> tuple[str, ...]:
    """
        Ruleset folders of an addon (sub-directories of its `rulesets` package-data directory).

        Parameters
        ----------
        manifest : Any
            The `Addon`.

        Returns
        ----------
        tuple[str, ...]
            Folder names, sorted.
    """
    return tuple(folder.name for folder in _ruleset_folders(manifest))


def _ruleset_folders(manifest: Any) -> tuple[Path, ...]:
    """
        Ruleset folders of an addon.

        Parameters
        ----------
        manifest : Any
            The `Addon`.

        Returns
        ----------
        tuple[Path, ...]
            The folders, sorted (hidden and `_` folders skipped).
    """
    directory: Path | None = manifest.data_directory(manifest.rulesets)
    if directory is None or not directory.is_dir():
        return ()
    return tuple(sorted(path for path in directory.iterdir() if path.is_dir() and not path.name.startswith(("_", "."))))


def preset_files(manifest: Any) -> tuple[Path, ...]:
    """
        Preset files of an addon (`*.ini` of its `presets` package-data directory).

        Parameters
        ----------
        manifest : Any
            The `Addon`.

        Returns
        ----------
        tuple[Path, ...]
            The files, sorted.
    """
    directory: Path | None = manifest.data_directory(manifest.presets)
    if directory is None or not directory.is_dir():
        return ()
    return tuple(sorted(path for path in directory.iterdir() if path.is_file() and path.suffix == PRESET_FILE_SUFFIX))


def rule_count(manifest: Any) -> int:
    """
        Number of rule files of an addon, without importing them (`<set>/<category>/<rule>.ini`).

        Parameters
        ----------
        manifest : Any
            The `Addon`.

        Returns
        ----------
        int
            The count.
    """
    return sum(1 for folder in _ruleset_folders(manifest) for path in folder.glob("*/*.ini") if path.name != RULESET_FILE_NAME)


def _requirement_problem(manifest: Any, candidate: AddonCandidate, candidates: Sequence[AddonCandidate]) -> str | None:
    """
        Why the addons a manifest requires cannot be loaded: not installed, or not in range.

        Parameters
        ----------
        manifest : Any
            The `Addon`.
        candidate : AddonCandidate
            Its candidate.
        candidates : Sequence[AddonCandidate]
            Every addon JCCS can see.

        Returns
        ----------
        str | None
            The problem, or None.
    """
    by_name: dict[str, AddonCandidate] = {item.name: item for item in candidates}
    for item in manifest.requires:
        requirement: Requirement = parse_requirement(item, owner=f"{candidate.label} requires")
        found: AddonCandidate | None = by_name.get(requirement.name)
        if found is None:
            return f"{candidate.label}: requires the addon '{requirement}', which is not installed"
        if not requirement.accepts(found.version):
            return f"{candidate.label}: requires '{requirement}', but {found.label} is installed"
    return None


def check_candidate(candidate: AddonCandidate, candidates: Sequence[AddonCandidate] = (), supported: tuple[int, int] | None = None) -> str | None:
    """
        Full load of one addon (`jccs addons --check`, plan 18 section 6.2): manifest, required addons, every lazy
        reference (frontends, primitives, fixers, errors, self-test), ruleset and rule files, presets. Nothing is
        kept: the addon is loaded in its own `AddonSet`.

        Parameters
        ----------
        candidate : AddonCandidate
            The addon.
        candidates : Sequence[AddonCandidate]
            Every addon JCCS can see (its `requires`).
        supported : tuple[int, int] | None
            API (major, revision) of the running JCCS; None reads `jccs_api`.

        Returns
        ----------
        str | None
            The first problem, naming the addon, or None when it loads.
    """
    from jccs_api._rulesets import package_rules
    from sources.configs.preset import parse_preset_text

    stage: str = "manifest"
    try:
        manifest: Any = import_candidate(candidate, supported)
        problem: str | None = _requirement_problem(manifest, candidate, candidates)
        if problem is not None:
            return problem
        addon: LoadedAddon = LoadedAddon(candidate, manifest)
        addons: AddonSet = AddonSet((addon,))
        stage = "languages"
        _ = addons.kinds
        _ = addons.languages
        for language in manifest.languages:
            if language.vocabulary is not None:
                resolve_reference(addon, f"languages.{language.name}.vocabulary", language.vocabulary)
        stage = "primitives"
        _ = addons.primitives
        stage = "fixers"
        _ = addons.fixers
        for label in ("errors", "selftest"):
            stage = label
            if getattr(manifest, label) is not None:
                resolve_reference(addon, label, getattr(manifest, label))
        stage = "validate_settings"
        addons.settings_validator(addon.name)
        stage = "rulesets"
        package_rules(manifest, addons)
        stage = "presets"
        for path in preset_files(manifest):
            parse_preset_text(path.read_text(encoding="utf-8"), str(path))
    except JccsError as error:
        message: str = error_message(error)
        return message if message.startswith(candidate.label) else f"{candidate.label}: {stage}: {message}"
    except Exception as error:  # noqa: BLE001 - addon code may raise anything while it is loaded
        return f"{candidate.label}: {stage}: {type(error).__name__}: {error}"
    return None
