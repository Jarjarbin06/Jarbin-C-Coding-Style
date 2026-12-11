from collections.abc import Mapping
from pathlib import Path
from typing import Any

from sources.addons.discovery import AddonCandidate
from sources.addons.loader import AddonStatus, addon_statuses, import_candidate, parse_requirements, run_disabled
from sources.addons.project import machine_disabled
from sources.addons.versions import Requirement, parse_requirement
from sources.configs.preset import AddonPresets
from sources.constants import PROJECT_DIRECTORY_NAME
from sources.errors.base import JccsError
from sources.services import Services


def project_requirements(root: Path | None) -> tuple[Requirement, ...]:
    """
        `[addons] enable` of a project, first phase only (no addon is imported).

        Parameters
        ----------
        root : Path | None
            Project root, or None outside a project.

        Returns
        ----------
        tuple[Requirement, ...]
            The requirements (none outside a project or without `.JCCS`).

        Raises
        ----------
        JccsError
            The project configuration or `[addons] enable` is invalid.
    """
    from sources.configs.project import load_project_config

    if root is None or not (root / PROJECT_DIRECTORY_NAME).is_dir():
        return ()
    return parse_requirements(load_project_config(root / PROJECT_DIRECTORY_NAME).addons)


def installed_statuses(services: Services, root: Path | None, *, no_addons: bool = False) -> tuple[AddonStatus, ...]:
    """
        State of every installed or enabled addon for a project, manifests only (`info --addons`, plan 18 section
        11.5). A broken project configuration counts as a project that enables nothing.

        Parameters
        ----------
        services : Services
            Process seams (environment, candidates).
        root : Path | None
            Project root, or None.
        no_addons : bool
            Whether `--no-addons` was given.

        Returns
        ----------
        tuple[AddonStatus, ...]
            One status per addon, sorted by name (empty without addon).
    """
    candidates: tuple[AddonCandidate, ...] = tuple(services.candidates())
    try:
        requirements: tuple[Requirement, ...] = project_requirements(root)
    except JccsError:
        requirements = ()
    if not candidates and not requirements:
        return ()
    return addon_statuses(requirements, candidates, disabled=run_disabled(services.env, no_addons), machine_disabled=machine_disabled(services.env))


def usable_manifests(services: Services, *, no_addons: bool = False) -> dict[str, Any]:
    """
        Validated manifests of the installed addons this machine may load (not disabled by `--no-addons`,
        JCCS_DISABLE_ADDONS or the global `[addons] disable`); an invalid addon is left out silently (`jccs addons`
        and `jccs doctor` report it).

        Parameters
        ----------
        services : Services
            Process seams.
        no_addons : bool
            Whether `--no-addons` was given.

        Returns
        ----------
        dict[str, Any]
            The `Addon` manifests by name, sorted by name.
    """
    if run_disabled(services.env, no_addons):
        return {}
    candidates: tuple[AddonCandidate, ...] = tuple(services.candidates())
    if not candidates:
        return {}
    off: frozenset[str] = frozenset(machine_disabled(services.env))
    manifests: dict[str, Any] = {}
    for candidate in candidates:
        if candidate.name in off:
            continue
        try:
            manifests[candidate.name] = import_candidate(candidate)
        except JccsError:
            continue
    return dict(sorted(manifests.items()))


def required_chain(name: str, manifests: Mapping[str, Any]) -> tuple[str, ...]:
    """
        An addon, then the addons it requires, recursively (each once, in visit order).

        Parameters
        ----------
        name : str
            Addon name.
        manifests : Mapping[str, Any]
            Manifests by name.

        Returns
        ----------
        tuple[str, ...]
            The names.
    """
    found: list[str] = []
    pending: list[str] = [name]
    while pending:
        current: str = pending.pop(0)
        if current in found:
            continue
        found.append(current)
        manifest: Any = manifests.get(current)
        for item in getattr(manifest, "requires", ()) if manifest is not None else ():
            try:
                pending.append(parse_requirement(item).name)
            except JccsError:
                continue
    return tuple(found)


def addon_presets(services: Services, *, no_addons: bool = False, manifests: Mapping[str, Any] | None = None) -> tuple[AddonPresets, ...]:
    """
        Presets of the installed addons, from their manifests only (plan 18, sections 5.2 and 11.7): one entry per
        addon whose `presets` directory exists, with the addons a preset of it enables and their config keys.

        Parameters
        ----------
        services : Services
            Process seams.
        no_addons : bool
            Whether `--no-addons` was given.
        manifests : Mapping[str, Any] | None
            Manifests already read (`usable_manifests`), or None to read them.

        Returns
        ----------
        tuple[AddonPresets, ...]
            The addons with presets, sorted by name.
    """
    manifests = usable_manifests(services, no_addons=no_addons) if manifests is None else manifests
    found: list[AddonPresets] = []
    for name, manifest in manifests.items():
        directory: Path | None = manifest.data_directory(manifest.presets)
        if directory is None or not directory.is_dir():
            continue
        enable: tuple[str, ...] = required_chain(name, manifests)
        settings: tuple[tuple[str, tuple[Any, ...]], ...] = tuple(
            (item, tuple(key.spec() for key in manifests[item].config)) for item in enable if item in manifests
        )
        found.append(AddonPresets(name, directory, enable, settings))
    return tuple(found)


def completion_addons(services: Services, *, no_addons: bool = False) -> Any:
    """
        Installed addons a completion script embeds when it is generated (plan 18, section 11.9): names, versions,
        languages, preset names, rulesets, and the names, categories and codes of their rules, from the manifests and
        the data directories only (preset, ruleset and rule files; no frontend, primitive or fixer is imported).

        Parameters
        ----------
        services : Services
            Process seams.
        no_addons : bool
            Whether `--no-addons` was given (the script is then vanilla).

        Returns
        ----------
        CompletionAddons
            The data (`NO_ADDONS` without usable addon).
    """
    from sources.cli.completion import NO_ADDONS, CompletionAddons, code_prefixes, ruleset_rows, set_rules
    from sources.configs.preset import parse_preset_text
    from sources.constants import PRESET_FILE_SUFFIX, PRESET_NAME_PATTERN, PRESET_SECTION

    manifests: dict[str, Any] = usable_manifests(services, no_addons=no_addons)
    if not manifests:
        return NO_ADDONS
    versions: dict[str, str] = {candidate.name: candidate.version for candidate in services.candidates()}
    rows: list[tuple[str, str]] = []
    for owner in addon_presets(services, manifests=manifests):
        for path in sorted(owner.directory.glob(f"*{PRESET_FILE_SUFFIX}")):
            if not PRESET_NAME_PATTERN.fullmatch(path.stem):
                continue
            try:
                meta: Any = parse_preset_text(path.read_text(encoding="utf-8"), str(path)).get(PRESET_SECTION)
            except (OSError, UnicodeDecodeError, JccsError):
                continue
            entry: Any = meta.entries.get("description") if meta is not None else None
            summary: str = entry.values[0] if entry is not None and entry.values else f"preset of the addon {owner.addon}"
            rows.append((f"{owner.addon}:{path.stem}", summary))
    rules: list[Any] = []
    rulesets: list[tuple[str, str, str]] = []
    prefixes: set[str] = set()
    for name, manifest in manifests.items():
        folders: list[Path] = ruleset_folders(manifest)
        rules.extend(set_rules(name, folders))
        rulesets.extend(ruleset_rows(folders))
        prefixes.update(code_prefixes(folders))
    return CompletionAddons(
        addons=tuple((name, versions.get(name, "0"), str(manifest.summary)) for name, manifest in manifests.items()),
        languages=tuple(language.name for manifest in manifests.values() for language in manifest.languages),
        presets=tuple(rows),
        rules=tuple(rules),
        rulesets=tuple(rulesets),
        code_prefixes=tuple(sorted(prefixes)),
    )


def ruleset_folders(manifest: Any) -> list[Path]:
    """
        Set folders of an addon (sub-directories of its `rulesets` package-data directory), read without importing
        anything but the manifest (plan 18, section 11.9).

        Parameters
        ----------
        manifest : Any
            The `Addon`.

        Returns
        ----------
        list[Path]
            The folders that hold a `ruleset.ini`, sorted by name (hidden and `_` folders skipped).
    """
    from sources.constants import RULESET_FILE_NAME

    directory: Path | None = manifest.data_directory(manifest.rulesets)
    if directory is None or not directory.is_dir():
        return []
    return sorted(path for path in directory.iterdir() if path.is_dir() and not path.name.startswith(("_", ".")) and (path / RULESET_FILE_NAME).is_file())
