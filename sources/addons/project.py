from dataclasses import dataclass
from pathlib import Path
from typing import Any

from sources.addons.addon_set import EMPTY_ADDONS, AddonSet
from sources.addons.loader import load_addons, run_disabled
from sources.addons.versions import Requirement, parse_requirement
from sources.constants import DISABLE_ADDONS_VARIABLE, GLOBAL_CONFIG_FILE_NAME, OFFICIAL_ADDON_LANGUAGES, VANILLA_LANGUAGES
from sources.errors.base import JccsError
from sources.errors.environment import ProjectEnvironmentError


@dataclass(frozen=True, slots=True)
class CheckedLanguages:
    """
        Languages a run checks, and the languages the project asks for that it cannot check (plan 18, section 6.1).
        (dataclass)

        Attributes
        ----------
        checked : tuple[str, ...]
            Languages whose files are checked.
        skipped : tuple[str, ...]
            Languages of `[jccs] languages` that no loaded package provides because addons are disabled.
        reason : str
            Why they are skipped (`--no-addons`, `JCCS_DISABLE_ADDONS`, `[addons] disable`), or "".
        skipped_addons : tuple[str, ...]
            Addons the project enables that are not loaded (their languages are unknown without importing them).
    """

    checked: tuple[str, ...]
    skipped: tuple[str, ...] = ()
    reason: str = ""
    skipped_addons: tuple[str, ...] = ()


def machine_disabled(env: Any) -> tuple[str, ...]:
    """
        `[addons] disable` of the global config; a broken global config disables nothing (its own command reports it).

        Parameters
        ----------
        env : Mapping[str, str]
            Environment variables.

        Returns
        ----------
        tuple[str, ...]
            Addon names.
    """
    from sources.configs.project import load_global_config
    from sources.insights.store import global_directory

    try:
        home: Path | None = global_directory(env)
        return load_global_config(home / GLOBAL_CONFIG_FILE_NAME if home is not None else None).disabled_addons
    except JccsError:
        return ()


def project_addons(config: Any, services: Any, *, no_addons: bool = False) -> AddonSet:
    """
        The addons of a project for one run: `[addons] enable` and their `requires`, unless addons are disabled
        (plan 18, sections 5.2 and 7). A project without addons discovers nothing (vanilla runs stay as fast as 2.x).

        Parameters
        ----------
        config : ProjectConfig
            The project configuration (first phase is enough).
        services : Services
            Environment and injected candidates.
        no_addons : bool
            Whether `--no-addons` was given.

        Returns
        ----------
        AddonSet
            The addons.

        Raises
        ----------
        AddonMissingError
            An enabled or required addon is not installed, or not in range.
        AddonLoadError
            A manifest is invalid.
    """
    requirements: list[Requirement] = [parse_requirement(item) for item in config.addons]
    if run_disabled(services.env, no_addons):
        return AddonSet((), disabled=True, skipped=tuple(requirement.name for requirement in requirements))
    if not requirements:
        return EMPTY_ADDONS
    return load_addons(requirements, services.candidates(), machine_disabled=machine_disabled(services.env))


def load_project(directory: Path | None, services: Any, *, config_file: Path | None = None, no_addons: bool = False) -> tuple[Any, AddonSet]:
    """
        Two-phase loading of a project configuration (plan 18 section 10.1, CFG-22): read `[addons]`, load the
        addons, then validate the whole file against them.

        Parameters
        ----------
        directory : Path | None
            The `.JCCS` directory, or None.
        services : Services
            Environment and injected candidates.
        config_file : Path | None
            Explicit configuration file (`--config`), already resolved.
        no_addons : bool
            Whether `--no-addons` was given.

        Returns
        ----------
        tuple[ProjectConfig, AddonSet]
            The bound configuration and the addons.

        Raises
        ----------
        ProjectConfigError
            The configuration is invalid.
        AddonMissingError
            An enabled addon is not installed.
        AddonLoadError
            A manifest is invalid.
    """
    from sources.configs.project import load_project_config, load_project_config_file

    first: Any = load_project_config_file(config_file) if config_file is not None else load_project_config(directory)
    addons: AddonSet = project_addons(first, services, no_addons=no_addons)
    bound: Any = load_project_config_file(config_file, addons) if config_file is not None else load_project_config(directory, addons)
    return bound, addons


def disabled_reason(env: Any, no_addons: bool, addons: AddonSet) -> str:
    """
        Why the addons of a project are not loaded, for messages.

        Parameters
        ----------
        env : Mapping[str, str]
            Environment variables.
        no_addons : bool
            Whether `--no-addons` was given.
        addons : AddonSet
            The addons of the run.

        Returns
        ----------
        str
            `--no-addons`, `JCCS_DISABLE_ADDONS`, `[addons] disable` of the global config, or "".
    """
    if no_addons:
        return "--no-addons"
    if addons.disabled:
        return DISABLE_ADDONS_VARIABLE
    if addons.skipped:
        return "[addons] disable of the global config"
    return ""


def _enable_hint(reason: str) -> str:
    """
        How to turn the addons back on, for the reason they are off.

        Parameters
        ----------
        reason : str
            `disabled_reason` of the run.

        Returns
        ----------
        str
            The first part of the hint.
    """
    if reason == DISABLE_ADDONS_VARIABLE:
        return f"Unset {DISABLE_ADDONS_VARIABLE}"
    if reason.startswith("[addons] disable"):
        return "Remove the addon from [addons] disable of the global config"
    return "Run without --no-addons"


def checked_languages(config: Any, addons: AddonSet, reason: str = "") -> CheckedLanguages:
    """
        Languages a run checks: `[jccs] languages`, or every loaded language (plan 18, section 7.2; ADD-23). Without
        `[jccs] languages`, the languages of the official addons the project enables while addons are disabled are
        skipped languages too, so that reports name them (plan 37, HARDEN-15).

        Parameters
        ----------
        config : ProjectConfig
            The bound configuration.
        addons : AddonSet
            The addons of the run.
        reason : str
            Why addons are disabled (`disabled_reason`), for the message.

        Returns
        ----------
        CheckedLanguages
            Checked and skipped languages.

        Raises
        ----------
        ProjectEnvironmentError
            No language is left to check (exit 4).
    """
    available: tuple[str, ...] = (*VANILLA_LANGUAGES, *addons.addon_languages)
    wanted: tuple[str, ...] = config.languages or available
    checked: tuple[str, ...] = tuple(language for language in wanted if language in available)
    skipped: tuple[str, ...] = tuple(language for language in wanted if language not in available)
    if not config.languages and reason:
        skipped += tuple(name for name in addons.skipped if name in OFFICIAL_ADDON_LANGUAGES and name not in skipped)
    if not checked:
        names: str = ", ".join(skipped)
        because: str = f" (addons are disabled: {reason})" if reason else ""
        raise ProjectEnvironmentError(
            f"no language to check: {names} need{'s' if len(skipped) == 1 else ''} an addon{because}.",
            _enable_hint(reason) + ", or add a vanilla language (c, make) to [jccs] languages.",
        )
    return CheckedLanguages(checked, skipped, reason, tuple(addons.skipped))
