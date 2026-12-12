import difflib
import fnmatch
import re
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
from types import MappingProxyType
from typing import Any

from sources.constants import (
    ANY_RULE,
    BUILTIN_RULES_DIRECTORY,
    DEFAULT_CUSTOM_PREFIX,
    GLOB_CHARACTERS,
    IDENTIFIER_PATTERN,
    MIGRATION_GUIDE,
    PACKAGE_SEPARATOR,
    PROJECT_PACKAGE,
    RULESET_FILE_NAME,
)
from sources.errors.base import error_message
from sources.errors.config import BareRuleIdError, RuleDefinitionError, UnknownSelectorError
from sources.rules.definition import RuleDefinition
from sources.rules.loader import load_rule_file
from sources.rules.rulesets import Ruleset, RulesetRegistry, RulesetSelection, builtin_rulesets, load_ruleset


# Prefix of the selector of every selected rule of one language (`language:make`, plan 21 REG-10).
LANGUAGE_SELECTOR: str = "language"

# Rules of the addon ruleset files already loaded by this process, by file: (key, rule), where the key is the stat
# of the file (mtime_ns, size, inode), its folder, ruleset and language, and the addons of the run with their versions
# (plan 26, SPEED-05). `jccs watch` and `jccs ui` run several checks per process; each would read and validate every
# addon rule file again. Custom rule files are never kept: they may name word files or fixtures edited between runs.
_ADDON_RULES: dict[str, tuple[tuple[Any, ...], RuleDefinition]] = {}

__all__ = ["BUILTIN_RULES_DIRECTORY", "RuleCatalog", "SelectedRule", "matches_keyword", "rule_in_scope"]


@dataclass(frozen=True, slots=True)
class SelectedRule:
    """
        Result of resolving a selector: a rule, and optionally one of its checks.
        (dataclass)

        Attributes
        ----------
        rule_id : str
            Selected rule (qualified ID).
        check_id : str | None
            Selected check, or None for the whole rule.
    """

    rule_id: str
    check_id: str | None = None


def _rule_files(directory: Path) -> list[Path]:
    """
        Rule files of a categories directory, sorted.

        Parameters
        ----------
        directory : Path
            Directory holding `<category>/<name>.ini` files.

        Returns
        ----------
        list[Path]
            The files (none when the directory does not exist).
    """
    if not directory.is_dir():
        return []
    return sorted(path for path in directory.glob("*/*.ini") if path.is_file())


@lru_cache(maxsize=1)
def _builtin_rules() -> tuple[tuple[Ruleset, ...], tuple[RuleDefinition, ...]]:
    """
        The built-in sets and their rules, loaded once per process (they never change while JCCS runs).

        Returns
        ----------
        tuple[tuple[Ruleset, ...], tuple[RuleDefinition, ...]]
            The sets and the rules.
    """
    sets: tuple[Ruleset, ...] = builtin_rulesets()
    rules: list[RuleDefinition] = []
    for ruleset in sets:
        rules.extend(
            load_rule_file(path, ruleset.directory, builtin=True, package=ruleset.package, ruleset=ruleset.name, language=ruleset.language)
            for path in _rule_files(ruleset.directory)
        )
    return sets, tuple(rules)


def _addon_rule(path: Path, folder: Path, package: str, ruleset: Ruleset, addons: Any) -> RuleDefinition:
    """
        Rule of an addon ruleset file, loaded once per process while the file and the addons of the run stay the same
        (`_ADDON_RULES`); a file that fails to load is never kept.

        Parameters
        ----------
        path : Path
            The rule file.
        folder : Path
            The ruleset folder of the addon.
        package : str
            Name of the addon.
        ruleset : Ruleset
            The ruleset of the folder.
        addons : Any
            `AddonSet` of the run.

        Returns
        ----------
        RuleDefinition
            The rule.

        Raises
        ----------
        RuleDefinitionError
            The file is misplaced, unreadable or invalid.
        IniSyntaxError
            The file breaks the INI dialect.
    """
    try:
        stat: Any = path.stat()
    except OSError:
        stat = None
    key: tuple[Any, ...] | None = None
    if stat is not None:
        key = (stat.st_mtime_ns, stat.st_size, stat.st_ino, str(folder), package, ruleset.name, ruleset.language, tuple(sorted(addons.versions.items())))
        kept: tuple[tuple[Any, ...], RuleDefinition] | None = _ADDON_RULES.get(str(path))
        if kept is not None and kept[0] == key:
            return kept[1]
    rule: RuleDefinition = load_rule_file(path, folder, builtin=False, package=package, ruleset=ruleset.name, language=ruleset.language, addons=addons)
    if key is not None:
        _ADDON_RULES[str(path)] = (key, rule)
    return rule


def rule_in_scope(rule: RuleDefinition, selection: RulesetSelection) -> bool:
    """
        Whether a rule belongs to the run by default: a rule of a selected set, or a custom rule whose `rulesets`
        restriction (if any) names a selected set (plan 22, sections 5.1 and 5.4).

        Parameters
        ----------
        rule : RuleDefinition
            The rule.
        selection : RulesetSelection
            The set of each language.

        Returns
        ----------
        bool
            True when in scope.
    """
    if rule.custom:
        if not rule.rulesets:
            return True
        names: frozenset[str] = selection.names() | selection.qualified
        return any(item in names for item in rule.rulesets)
    return rule.qualified_set in selection.qualified


def _needs_missing_addon(error: RuleDefinitionError) -> bool:
    """
        Whether a custom rule was refused only because it uses a language or a qualified primitive or fixer that no
        loaded package provides: with addons disabled (`--no-addons`, global `[addons] disable`), such a rule belongs
        to a disabled addon and is left out of the run instead of stopping it (plan 18, section 6.1).

        Parameters
        ----------
        error : RuleDefinitionError
            The refusal.

        Returns
        ----------
        bool
            True for an unknown language, file kind, or qualified primitive or fixer.
    """
    text: str = error_message(error)
    if "Unknown language '" in text or "Unknown file kind '" in text:
        return True
    quoted: re.Match[str] | None = re.search(r"(?:Unknown primitive|unknown fix\.kind) '([^']*)'", text)
    return quoted is not None and ":" in quoted.group(1)


class RuleCatalog:
    """
        Every known rule (rulesets and custom rules), with selector resolution (plan 03, section 12; plan 22,
        section 4). Metadata only: nothing here depends on the project configuration.

        Attributes
        ----------
        rules : Mapping[str, RuleDefinition]
            Rules by qualified ID, sorted by ID.
        rulesets : RulesetRegistry
            Known sets.
        addons : Any
            `AddonSet` the rules were loaded with (None: vanilla).
        left_out : frozenset[str]
            Qualified IDs of the custom rules left out because they need a disabled addon (plan 18, section 6.1).
    """

    def __init__(self, rules: Iterable[RuleDefinition], rulesets: RulesetRegistry | None = None, *, custom_prefix: str = DEFAULT_CUSTOM_PREFIX, addons: Any = None) -> None:
        """
            Index the rules.

            Parameters
            ----------
            rules : Iterable[RuleDefinition]
                The rules.
            rulesets : RulesetRegistry | None
                Known sets (None: the built-in sets).
            custom_prefix : str
                Prefix an explicit code of a custom rule must start with ("" accepts any code).
            addons : Any
                `AddonSet` the rules were loaded with (None: vanilla), kept for the primitives of the plan.

            Returns
            ----------
            None
                Nothing.

            Raises
            ----------
            RuleDefinitionError
                Two rules share an ID, or a code or another selector within one language, or a code does not start
                with the prefix of its set. Two languages may use the same code (`C-G1` for C files and for
                Makefiles): the code then selects both rules.
        """
        self.rulesets: RulesetRegistry = rulesets if rulesets is not None else RulesetRegistry(_builtin_rules()[0])
        self.addons: Any = addons
        self.left_out: frozenset[str] = frozenset()
        indexed: dict[str, RuleDefinition] = {}
        for rule in rules:
            if rule.id in indexed:
                raise RuleDefinitionError(f"Rule '{rule.id}' is defined twice.", path=rule.source)
            indexed[rule.id] = rule
        self.rules: Mapping[str, RuleDefinition] = MappingProxyType(dict(sorted(indexed.items())))
        owners: dict[str, list[str]] = {}
        codes: dict[tuple[str, str], str] = {}
        for rule in self.rules.values():
            self._check_code(rule, custom_prefix)
            if rule.code != rule.id:
                other: str | None = codes.get((rule.language, rule.code))
                if other is not None:
                    raise RuleDefinitionError(f"Code '{rule.code}' of '{rule.id}' is already used by '{other}'.", path=rule.source)
                codes[(rule.language, rule.code)] = rule.id
        for rule in self.rules.values():
            for selector in rule.selectors[1:]:
                taken: list[str] = owners.get(selector, [])
                same_language: list[str] = [owner for owner in taken if self.rules[owner].language == rule.language]
                if selector in self.rules or any(not self._shared_alias(self.rules[owner], rule, selector) for owner in same_language):
                    raise RuleDefinitionError(f"Selector '{selector}' of '{rule.id}' is already used.", path=rule.source)
                owners.setdefault(selector, []).append(rule.id)
        self._selectors: Mapping[str, tuple[str, ...]] = MappingProxyType({
            selector: tuple(sorted(ids, key=lambda rule_id: (self.rules[rule_id].custom, rule_id))) for selector, ids in owners.items()
        })

    def _check_code(self, rule: RuleDefinition, custom_prefix: str) -> None:
        """
            Refuse a code that does not start with the prefix of the rule's set (SET-07) or, for a custom rule with
            an explicit code, with the custom prefix.

            Parameters
            ----------
            rule : RuleDefinition
                The rule.
            custom_prefix : str
                Prefix of custom rule codes ("" accepts any code).

            Returns
            ----------
            None
                Nothing.

            Raises
            ----------
            RuleDefinitionError
                The code has the wrong prefix.
        """
        if rule.code == rule.id:
            return
        if rule.custom:
            if custom_prefix and not rule.code.startswith(custom_prefix):
                raise RuleDefinitionError(f"Code '{rule.code}' of custom rule '{rule.id}' does not start with '{custom_prefix}'.", f"Custom rule codes start with the [rules] custom_prefix ('{custom_prefix}').", path=rule.source)
            return
        ruleset: Ruleset | None = self.rulesets.rulesets.get(rule.qualified_set or "")
        if ruleset is not None and not rule.code.startswith(ruleset.code_prefix):
            raise RuleDefinitionError(f"Code '{rule.code}' of '{rule.id}' does not start with '{ruleset.code_prefix}', the prefix of '{ruleset.qualified}'.", path=rule.source)

    @staticmethod
    def _shared_alias(owner: RuleDefinition, rule: RuleDefinition, selector: str) -> bool:
        """
            Whether two rules may share a selector: a custom rule may take the code of a set rule as its alias
            (`rule --duplicate`, SET-14).

            Parameters
            ----------
            owner : RuleDefinition
                The rule already holding the selector.
            rule : RuleDefinition
                The rule adding it.
            selector : str
                The selector.

            Returns
            ----------
            bool
                True when sharing is allowed.
        """
        set_rule, copy = (owner, rule) if rule.custom else (rule, owner)
        return set_rule.custom is False and copy.custom and selector == set_rule.code and selector in copy.aliases

    @classmethod
    def load(cls, custom_directories: Iterable[Path] = (), *, include_builtin: bool = True, custom_prefix: str = DEFAULT_CUSTOM_PREFIX,
             addons: Any = None) -> "RuleCatalog":
        """
            Load the rules of the built-in sets and the custom rules of some directories.

            Parameters
            ----------
            custom_directories : Iterable[Path]
                Directories holding custom `<category>/<name>.ini` files.
            include_builtin : bool
                Whether the rules of the built-in sets are loaded.
            custom_prefix : str
                Prefix of custom rule codes.
            addons : Any
                `AddonSet` of the run: the rulesets of its addons are loaded too, and every rule may use its
                languages, file kinds, primitives and fixers (None: vanilla only).

            Returns
            ----------
            RuleCatalog
                The catalog.

            Raises
            ----------
            RuleDefinitionError
                A rule or ruleset file is invalid.
            IniSyntaxError
                A rule file breaks the INI dialect.
        """
        sets, builtin = _builtin_rules()
        rules: list[RuleDefinition] = list(builtin) if include_builtin else []
        all_sets: list[Ruleset] = list(sets)
        if addons is not None and len(addons):
            languages: tuple[str, ...] = addons.languages.languages
            for addon, folder in addons.ruleset_folders():
                ruleset: Ruleset = load_ruleset(folder, addon.name, languages)
                all_sets.append(ruleset)
                rules.extend(_addon_rule(path, folder, addon.name, ruleset, addons) for path in _rule_files(folder) if path.name != RULESET_FILE_NAME)
        lenient: bool = addons is not None and bool(addons.disabled or addons.skipped)
        left_out: list[str] = []
        for directory in custom_directories:
            for path in _rule_files(directory):
                try:
                    rules.append(load_rule_file(path, directory, builtin=False, addons=addons))
                except RuleDefinitionError as error:
                    if not (lenient and _needs_missing_addon(error)):
                        raise
                    left_out.append(f"{PROJECT_PACKAGE}{PACKAGE_SEPARATOR}{path.parent.name}/{path.stem}")
        catalog: RuleCatalog = cls(rules, RulesetRegistry(all_sets), custom_prefix=custom_prefix, addons=addons)
        catalog.left_out = frozenset(left_out)
        return catalog

    @property
    def categories(self) -> tuple[str, ...]:
        """
            Categories that hold at least one rule (bare names, every set).

            Returns
            ----------
            tuple[str, ...]
                The categories, sorted.
        """
        return tuple(sorted({rule.category for rule in self.rules.values()}))

    def selection(self, chosen: Mapping[str, str] | None = None) -> RulesetSelection:
        """
            Selection of one set per language (the defaults, replaced by the chosen sets).

            Parameters
            ----------
            chosen : Mapping[str, str] | None
                Qualified set per language.

            Returns
            ----------
            RulesetSelection
                The selection.
        """
        return self.rulesets.selection(chosen)

    def in_scope(self, selection: RulesetSelection | None = None) -> tuple[RuleDefinition, ...]:
        """
            Rules of the selected sets and the custom rules in scope.

            Parameters
            ----------
            selection : RulesetSelection | None
                The selection (None: the default sets).

            Returns
            ----------
            tuple[RuleDefinition, ...]
                The rules, sorted by ID.
        """
        chosen: RulesetSelection = selection or self.selection()
        return tuple(rule for rule in self.rules.values() if rule_in_scope(rule, chosen))

    def get(self, rule_id: str, *, source: str | None = None, selection: RulesetSelection | None = None) -> RuleDefinition:
        """
            Get a rule by qualified ID, code or alias. A code shared by a set rule and its copy (SET-14) gives the
            set rule.

            Parameters
            ----------
            rule_id : str
                Qualified ID, code or alias.
            source : str | None
                File the name comes from, for error messages.
            selection : RulesetSelection | None
                Selected sets, to rank the suggestion of a bare 2.x ID.

            Returns
            ----------
            RuleDefinition
                The rule.

            Raises
            ----------
            BareRuleIdError
                The name is a 2.x ID.
            UnknownSelectorError
                No rule has this ID, code or alias.
        """
        text: str = rule_id.strip()
        if text in self.rules:
            return self.rules[text]
        if text in self._selectors:
            return self.rules[self._selectors[text][0]]
        self._refuse_bare(text, source, selection)
        raise UnknownSelectorError(rule_id, self._suggestions(text), path=source)

    def owners(self, selector: str) -> tuple[str, ...]:
        """
            Rules a code or alias selects.

            Parameters
            ----------
            selector : str
                Code or alias.

            Returns
            ----------
            tuple[str, ...]
                Qualified IDs (set rule first), empty when unknown.
        """
        return self._selectors.get(selector, ())

    def _suggestions(self, selector: str) -> list[str]:
        """
            Close matches of an unknown selector.

            Parameters
            ----------
            selector : str
                The unknown selector.

            Returns
            ----------
            list[str]
                Up to two suggestions.
        """
        known: list[str] = [*self.rules, *self._selectors]
        return difflib.get_close_matches(selector, known, n=2)

    def qualified_suggestion(self, text: str, selection: RulesetSelection | None) -> str | None:
        """
            Qualified form of a 2.x selector, preferring the selected sets.

            Parameters
            ----------
            text : str
                `<category>/<name>[:<check>]`, `<category>` or `<category>/*`.
            selection : RulesetSelection | None
                Selected sets.

            Returns
            ----------
            str | None
                `jccs:epitech/functions/number_of_lines (C-F4)`, `jccs:epitech/functions/*`, or None.
        """
        chosen: RulesetSelection = selection or self.selection()
        name, _, check = text.partition(":")
        category, _, rule_name = name.partition("/")
        ranked: list[RuleDefinition] = sorted(self.rules.values(), key=lambda rule: (not rule_in_scope(rule, chosen), rule.custom, rule.id))
        if rule_name in ("", "*"):
            for rule in ranked:
                if rule.category == category:
                    return rule.id[:-len(rule.name)] + "*"
            return None
        for rule in ranked:
            if rule.local_id == name:
                return f"{rule.id}{':' + check if check else ''} ({rule.code})" if rule.code != rule.id else rule.id
        return None

    def _refuse_bare(self, text: str, source: str | None, selection: RulesetSelection | None) -> None:
        """
            Raise the 3.0.0 error of a 2.x selector (`functions/number_of_lines`, `functions`, `functions/*`).

            Parameters
            ----------
            text : str
                The selector.
            source : str | None
                File the selector comes from.
            selection : RulesetSelection | None
                Selected sets.

            Returns
            ----------
            None
                Nothing when the selector is not a 2.x form.

            Raises
            ----------
            BareRuleIdError
                The selector is a 2.x form.
        """
        if PACKAGE_SEPARATOR in text.partition("/")[0]:
            return
        name: str = text.partition(":")[0]
        category, slash, rest = name.partition("/")
        if not IDENTIFIER_PATTERN.fullmatch(category) or (slash and rest != "*" and not IDENTIFIER_PATTERN.fullmatch(rest)):
            return
        if not slash and category not in self.categories:
            return
        suggestion: str | None = self.qualified_suggestion(text, selection)
        if suggestion is not None or slash:
            raise BareRuleIdError(text, suggestion, MIGRATION_GUIDE, path=source)

    def _package_rules(self, package: str, rest: str, selection: RulesetSelection | None = None) -> list[RuleDefinition] | None:
        """
            Rules of a qualified group selector: `<package>:*` (the rules of the package in the selected sets, plan 21
            section 5.3), `<package>:<set>/*`, `<package>:<set>/<category>`, `<package>:<set>/<category>/*`
            (`project:<category>` and `project:<category>/*` for custom rules).

            Parameters
            ----------
            package : str
                Package part.
            rest : str
                Text after `<package>:`.
            selection : RulesetSelection | None
                Selected sets, for `<package>:*` (None: the default sets).

            Returns
            ----------
            list[RuleDefinition] | None
                The rules, or None when the text is not a group selector.
        """
        rules: list[RuleDefinition] = [rule for rule in self.rules.values() if rule.package == package]
        if rest == ANY_RULE:
            chosen: RulesetSelection = selection or self.selection()
            return [rule for rule in rules if rule_in_scope(rule, chosen)]
        parts: list[str] = rest.split("/")
        wildcard: bool = parts[-1] == ANY_RULE
        if wildcard:
            parts = parts[:-1]
        if package == PROJECT_PACKAGE:
            if len(parts) != 1 or ":" in parts[0]:
                return None
            return [rule for rule in rules if rule.category == parts[0]]
        if not 1 <= len(parts) <= 2 or (len(parts) == 1 and not wildcard) or any(":" in part for part in parts):
            return None
        if len(parts) == 1:
            return [rule for rule in rules if rule.ruleset == parts[0]]
        return [rule for rule in rules if rule.ruleset == parts[0] and rule.category == parts[1]]

    def resolve(self, selector: str, *, source: str | None = None, selection: RulesetSelection | None = None) -> tuple[SelectedRule, ...]:
        """
            Resolve a selector (plan 22, section 4): `*` (the selected sets and the custom rules), a qualified ID
            (`jccs:epitech/functions/number_of_lines`), a qualified group (`jccs:epitech/*`,
            `jccs:epitech/functions/*`, `project:*`), a code or alias (`C-F4`) or a code pattern (`C-F*`), the ID and
            the code forms optionally followed by `:<check_id>`. 2.x forms are refused with the qualified suggestion.

            Parameters
            ----------
            selector : str
                The selector.
            source : str | None
                File the selector comes from, for error messages.
            selection : RulesetSelection | None
                Selected sets (None: the default sets); used by `*` and by suggestions.

            Returns
            ----------
            tuple[SelectedRule, ...]
                The selected rules (and check).

            Raises
            ----------
            BareRuleIdError
                The selector is a 2.x form.
            UnknownSelectorError
                The selector matches nothing.
        """
        text: str = selector.strip()
        if text == ANY_RULE:
            return tuple(SelectedRule(rule.id) for rule in self.in_scope(selection))
        head, separator, rest = text.partition(PACKAGE_SEPARATOR)
        if separator and head == LANGUAGE_SELECTOR:
            chosen: RulesetSelection = selection or self.selection()
            in_language: list[RuleDefinition] = [rule for rule in self.rules.values() if rule.language == rest and rule_in_scope(rule, chosen)]
            if not in_language:
                languages: list[str] = sorted({rule.language for rule in self.rules.values()})
                raise UnknownSelectorError(selector, [f"{LANGUAGE_SELECTOR}:{item}" for item in difflib.get_close_matches(rest, languages, n=2)], path=source)
            return tuple(SelectedRule(rule.id) for rule in in_language)
        if separator and "/" not in head and (head in {rule.package for rule in self.rules.values()} or head == PROJECT_PACKAGE or head in {ruleset.package for ruleset in self.rulesets.rulesets.values()}):
            group: list[RuleDefinition] | None = self._package_rules(head, rest, selection)
            if group is not None:
                if not group:
                    raise UnknownSelectorError(selector, self._suggestions(text), path=source)
                return tuple(SelectedRule(rule.id) for rule in group)
            name, _, check = rest.rpartition(":") if rest.count(":") else (rest, "", "")
            return self._one(f"{head}{PACKAGE_SEPARATOR}{name}", check, selector, source)
        if GLOB_CHARACTERS & set(text) and ":" not in text:
            matched: list[str] = sorted({rule_id for code, ids in self._selectors.items() if fnmatch.fnmatchcase(code, text) for rule_id in ids})
            if matched:
                return tuple(SelectedRule(rule_id) for rule_id in matched)
        name, _, check = text.partition(":")
        if name in self._selectors:
            if not check:
                return tuple(SelectedRule(rule_id) for rule_id in self._selectors[name])
            owners: tuple[str, ...] = self._selectors[name]
            having: list[str] = [rule_id for rule_id in owners if check in {item.id for item in self.rules[rule_id].checks}]
            if len(having) > 1:
                return tuple(SelectedRule(rule_id, check) for rule_id in having)
            return self._one(having[0] if having else owners[0], check, selector, source)
        self._refuse_bare(text, source, selection)
        raise UnknownSelectorError(selector, self._suggestions(name), path=source)

    def _one(self, rule_id: str, check: str, selector: str, source: str | None) -> tuple[SelectedRule, ...]:
        """
            Selection of one rule, or one of its checks.

            Parameters
            ----------
            rule_id : str
                Qualified ID.
            check : str
                Check ID ("" for the whole rule).
            selector : str
                The selector as written, for errors.
            source : str | None
                File the selector comes from.

            Returns
            ----------
            tuple[SelectedRule, ...]
                The selection.

            Raises
            ----------
            UnknownSelectorError
                No such rule or check.
        """
        if rule_id not in self.rules:
            raise UnknownSelectorError(selector, self._suggestions(rule_id), path=source)
        if not check:
            return (SelectedRule(rule_id),)
        if check not in {item.id for item in self.rules[rule_id].checks}:
            raise UnknownSelectorError(selector, [f"{rule_id}:{item.id}" for item in self.rules[rule_id].checks][:2], path=source)
        return (SelectedRule(rule_id, check),)


def matches_keyword(rule: RuleDefinition, keyword: str) -> bool:
    """
        Whether a rule matches a `rule --search` keyword: case-insensitive substring of its selectors (qualified ID,
        code, Epitech reference, aliases), title, summary and tags.

        Parameters
        ----------
        rule : RuleDefinition
            The rule.
        keyword : str
            The keyword.

        Returns
        ----------
        bool
            True when the keyword is found.
    """
    haystack: str = " ".join((*rule.selectors, rule.title, rule.summary, *rule.tags)).lower()
    return keyword.lower() in haystack
