"""
    Private helpers of `jccs_api.testing` and `jccs_api.docs`: the addons of a test run built from manifest objects,
    and the rulesets and rules of one package (vanilla JCCS, or an addon read from its package data, with the
    registries of its own languages, primitives and fixers). Not part of the public API.
"""
from collections.abc import Sequence
from pathlib import Path
from typing import Any

from jccs_api.addon import Addon
from sources.addons.addon_set import AddonSet, LoadedAddon
from sources.addons.discovery import manifest_candidate
from sources.constants import RULESET_FILE_NAME
from sources.rules.catalog import RuleCatalog
from sources.rules.definition import RuleDefinition
from sources.rules.loader import load_rule_file
from sources.rules.rulesets import Ruleset, RulesetRegistry, load_ruleset


def addon_set(addons: Sequence[Addon]) -> AddonSet:
    """
        The `AddonSet` of some manifest objects, in the given order (no entry point is read; `requires` are not
        resolved: give the required addons too).

        Parameters
        ----------
        addons : Sequence[Addon]
            The manifests.

        Returns
        ----------
        AddonSet
            The set (empty for no manifest).

        Raises
        ----------
        ValueError
            Two manifests have the same name.
    """
    names: list[str] = [addon.name for addon in addons]
    repeated: set[str] = {name for name in names if names.count(name) > 1}
    if repeated:
        raise ValueError("The addon(s) " + ", ".join(sorted(repeated)) + " are given twice.")
    return AddonSet(tuple(LoadedAddon(manifest_candidate(addon), addon) for addon in addons))


def ruleset_folders(addon: Addon) -> tuple[Path, ...]:
    """
        Ruleset folders of an addon: the sub-directories of its `rulesets` package-data directory.

        Parameters
        ----------
        addon : Addon
            The manifest.

        Returns
        ----------
        tuple[Path, ...]
            The folders, sorted (none when the addon has no rulesets or the directory is missing).
    """
    directory: Path | None = addon.data_directory(addon.rulesets)
    if directory is None or not directory.is_dir():
        return ()
    return tuple(sorted(path for path in directory.iterdir() if path.is_dir() and not path.name.startswith(("_", "."))))


def _addons_of(addon: Addon, addons: AddonSet | None) -> AddonSet:
    """
        The addons a package is read with: the given set, else a set of the addon alone.

        Parameters
        ----------
        addon : Addon
            The addon.
        addons : AddonSet | None
            The set of the run, or None.

        Returns
        ----------
        AddonSet
            The set.
    """
    return addons if addons is not None else addon_set((addon,))


def package_rules(addon: Addon | None, addons: AddonSet | None = None) -> tuple[tuple[Ruleset, ...], tuple[RuleDefinition, ...]]:
    """
        Rulesets and rules of a package. The rules of an addon are read with the registries of the addons (its own
        languages, file kinds, primitives and fixers), so that its rulesets may belong to its languages.

        Parameters
        ----------
        addon : Addon | None
            The addon, or None for vanilla JCCS.
        addons : AddonSet | None
            Addons the rules are read with (None: the addon alone).

        Returns
        ----------
        tuple[tuple[Ruleset, ...], tuple[RuleDefinition, ...]]
            The sets and their rules.

        Raises
        ----------
        RuleDefinitionError
            A ruleset or rule file is missing or invalid.
        IniSyntaxError
            A file breaks the INI dialect.
        AddonLoadError
            A reference of the addons (frontend, primitives, fixers) is broken.
        AddonConflictError
            Two addons provide the same language or file pattern.
    """
    if addon is None:
        catalog: RuleCatalog = RuleCatalog.load()
        return tuple(catalog.rulesets.rulesets.values()), tuple(catalog.rules.values())
    folders: tuple[Path, ...] = ruleset_folders(addon)
    if not folders:
        return (), ()
    registries: AddonSet = _addons_of(addon, addons)
    languages: tuple[str, ...] = registries.languages.languages
    sets: list[Ruleset] = []
    rules: list[RuleDefinition] = []
    for folder in folders:
        ruleset: Ruleset = load_ruleset(folder, addon.name, languages)
        sets.append(ruleset)
        rules.extend(
            load_rule_file(path, folder, builtin=False, package=addon.name, ruleset=ruleset.name, language=ruleset.language, addons=registries)
            for path in sorted(folder.glob("*/*.ini")) if path.name != RULESET_FILE_NAME
        )
    return tuple(sets), tuple(rules)


def package_catalog(addon: Addon | None, addons: AddonSet | None = None) -> RuleCatalog:
    """
        Catalog of the rules of one package, with its rulesets (code prefixes and collisions checked).

        Parameters
        ----------
        addon : Addon | None
            The addon, or None for vanilla JCCS.
        addons : AddonSet | None
            Addons the rules are read with (None: the addon alone).

        Returns
        ----------
        RuleCatalog
            The catalog; for an addon, it keeps the addons (`catalog.addons`) for its examples.

        Raises
        ----------
        RuleDefinitionError
            A file is invalid, or two rules collide.
        IniSyntaxError
            A file breaks the INI dialect.
        AddonLoadError
            A reference of the addons is broken.
    """
    sets, rules = package_rules(addon, addons)
    registry: Any = RulesetRegistry(sets)
    return RuleCatalog(rules, registry, custom_prefix="", addons=_addons_of(addon, addons) if addon is not None else None)
