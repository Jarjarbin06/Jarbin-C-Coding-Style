import difflib
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from pathlib import Path
from types import MappingProxyType

from sources.constants import BUILTIN_RULES_DIRECTORY
from sources.errors.config import RuleDefinitionError, UnknownSelectorError
from sources.rules.definition import RuleDefinition
from sources.rules.loader import load_rule_file


# Selector matching every rule.
ALL_RULES_SELECTOR: str = "*"


@dataclass(frozen=True, slots=True)
class SelectedRule:
    """
        Result of resolving a selector: a rule, and optionally one of its checks.
        (dataclass)

        Attributes
        ----------
        rule_id : str
            Selected rule.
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


class RuleCatalog:
    """
        Every known rule (built-in and custom), with selector resolution (plan 03, section 12). Metadata only:
        nothing here depends on the project configuration.

        Attributes
        ----------
        rules : Mapping[str, RuleDefinition]
            Rules by ID, sorted by ID.
    """

    def __init__(self, rules: Iterable[RuleDefinition]) -> None:
        """
            Index the rules.

            Parameters
            ----------
            rules : Iterable[RuleDefinition]
                The rules.

            Returns
            ----------
            None
                Nothing.

            Raises
            ----------
            RuleDefinitionError
                Two rules share an ID or a selector, or a custom rule reuses a built-in rule name.
        """
        indexed: dict[str, RuleDefinition] = {}
        builtin_names: set[str] = set()
        for rule in rules:
            if rule.id in indexed:
                raise RuleDefinitionError(f"Rule '{rule.id}' is defined twice.", path=rule.source)
            indexed[rule.id] = rule
            if rule.builtin:
                builtin_names.add(rule.name)
        for rule in indexed.values():
            if not rule.builtin and rule.name in builtin_names:
                raise RuleDefinitionError(f"Custom rule '{rule.id}' reuses the name of a built-in rule.", "Choose another rule name.", path=rule.source)
        self.rules: Mapping[str, RuleDefinition] = MappingProxyType(dict(sorted(indexed.items())))
        aliases: dict[str, str] = {}
        for rule in self.rules.values():
            for selector in rule.selectors[1:]:
                if selector in aliases or selector in self.rules:
                    raise RuleDefinitionError(f"Selector '{selector}' of '{rule.id}' is already used.", path=rule.source)
                aliases[selector] = rule.id
        self._aliases: Mapping[str, str] = MappingProxyType(aliases)

    @classmethod
    def load(cls, custom_directories: Iterable[Path] = (), *, include_builtin: bool = True) -> "RuleCatalog":
        """
            Load the built-in rules and the custom rules of some directories.

            Parameters
            ----------
            custom_directories : Iterable[Path]
                Directories holding custom `<category>/<name>.ini` files.
            include_builtin : bool
                Whether the built-in rules are loaded.

            Returns
            ----------
            RuleCatalog
                The catalog.

            Raises
            ----------
            RuleDefinitionError
                A rule file is invalid.
            IniSyntaxError
                A rule file breaks the INI dialect.
        """
        rules: list[RuleDefinition] = []
        if include_builtin:
            rules.extend(load_rule_file(path, BUILTIN_RULES_DIRECTORY, builtin=True) for path in _rule_files(BUILTIN_RULES_DIRECTORY))
        for directory in custom_directories:
            rules.extend(load_rule_file(path, directory, builtin=False) for path in _rule_files(directory))
        return cls(rules)

    @property
    def categories(self) -> tuple[str, ...]:
        """
            Categories that hold at least one rule.

            Returns
            ----------
            tuple[str, ...]
                The categories, sorted.
        """
        return tuple(sorted({rule.category for rule in self.rules.values()}))

    def get(self, rule_id: str, *, source: str | None = None) -> RuleDefinition:
        """
            Get a rule by ID or alias.

            Parameters
            ----------
            rule_id : str
                Rule ID or alias.
            source : str | None
                File the name comes from, for error messages.

            Returns
            ----------
            RuleDefinition
                The rule.

            Raises
            ----------
            UnknownSelectorError
                No rule has this ID or alias.
        """
        resolved: str = self._aliases.get(rule_id, rule_id)
        if resolved not in self.rules:
            raise UnknownSelectorError(rule_id, self._suggestions(rule_id), path=source)
        return self.rules[resolved]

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
        known: list[str] = [*self.rules, *self._aliases, *self.categories]
        return difflib.get_close_matches(selector, known, n=2)

    def resolve(self, selector: str, *, source: str | None = None) -> tuple[SelectedRule, ...]:
        """
            Resolve a selector: `*`, `<category>`, `<category>/*`, `<category>/<name>`, an alias (`C-L1`), each
            optionally followed by `:<check_id>` when it names one rule.

            Parameters
            ----------
            selector : str
                The selector.
            source : str | None
                File the selector comes from, for error messages.

            Returns
            ----------
            tuple[SelectedRule, ...]
                The selected rules (and check).

            Raises
            ----------
            UnknownSelectorError
                The selector matches nothing.
        """
        text: str = selector.strip()
        if text == ALL_RULES_SELECTOR:
            return tuple(SelectedRule(rule_id) for rule_id in self.rules)
        if text in self.categories:
            return tuple(SelectedRule(rule.id) for rule in self.rules.values() if rule.category == text)
        if text.endswith("/*") and text[:-2] in self.categories:
            return tuple(SelectedRule(rule.id) for rule in self.rules.values() if rule.category == text[:-2])
        name, _, check = text.partition(":")
        rule_id: str = self._aliases.get(name, name)
        if rule_id not in self.rules:
            raise UnknownSelectorError(selector, self._suggestions(name), path=source)
        if not check:
            return (SelectedRule(rule_id),)
        if check not in {item.id for item in self.rules[rule_id].checks}:
            raise UnknownSelectorError(selector, [f"{name}:{item.id}" for item in self.rules[rule_id].checks][:2], path=source)
        return (SelectedRule(rule_id, check),)


def matches_keyword(rule: RuleDefinition, keyword: str) -> bool:
    """
        Whether a rule matches a `rule --search` keyword: case-insensitive substring of its selectors (ID, Epitech
        reference, aliases), title, summary and tags.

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
