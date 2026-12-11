import difflib
import re
from dataclasses import dataclass

from sources.constants import (
    EXPLAIN_SUGGESTION_COUNT,
    EXPLAIN_SUGGESTION_CUTOFF,
    INTERNAL_CODE_PREFIX,
    PACKAGE_SEPARATOR,
)
from sources.enums import MatchKind
from sources.errors.base import error_message, suggestion_hint
from sources.errors.config import BareRuleIdError, ConfigError
from sources.errors.usage import UsageError
from sources.explain.internal import INTERNAL_CODES
from sources.rules.catalog import RuleCatalog
from sources.rules.definition import RuleDefinition
from sources.rules.rulesets import RulesetSelection


# Shape of a rule code of any set (`C-F4`, `c-l3`, `CLINUX-F1`, `PRJ-T1`).
EPITECH_CODE_PATTERN: re.Pattern[str] = re.compile(r"[A-Za-z]+-[A-Za-z]+[0-9]+")

# Hint of an identifier that matches nothing and resembles nothing.
LIST_HINT: str = "Run 'jccs explain --list' to see every code."


@dataclass(frozen=True, slots=True)
class Resolution:
    """
        What an identifier names (plan 15, section 3).
        (dataclass)

        Attributes
        ----------
        matched_by : MatchKind
            Resolution step that matched.
        rules : tuple[RuleDefinition, ...]
            Matched rules, built-in first, then custom, each group by ID (empty for an internal code).
        check : str | None
            Check ID of a check selector.
        internal : str | None
            Internal code.
    """

    matched_by: MatchKind
    rules: tuple[RuleDefinition, ...] = ()
    check: str | None = None
    internal: str | None = None


def ordered(rules: list[RuleDefinition]) -> tuple[RuleDefinition, ...]:
    """
        Rules in explanation order: built-in first, then custom, each group sorted by ID.

        Parameters
        ----------
        rules : list[RuleDefinition]
            The rules.

        Returns
        ----------
        tuple[RuleDefinition, ...]
            The sorted rules, without duplicates.
    """
    unique: dict[str, RuleDefinition] = {rule.id: rule for rule in rules}
    return tuple(sorted(unique.values(), key=lambda rule: (not rule.builtin, rule.id)))


def _case_match(identifier: str, names: dict[str, list[RuleDefinition]]) -> list[RuleDefinition]:
    """
        Rules of a name index: exact match first, then a case-insensitive match when exactly one name matches.

        Parameters
        ----------
        identifier : str
            The identifier.
        names : dict[str, list[RuleDefinition]]
            Rules by name.

        Returns
        ----------
        list[RuleDefinition]
            The matched rules (empty when none).
    """
    if identifier in names:
        return names[identifier]
    folded: list[str] = [name for name in names if name.casefold() == identifier.casefold()]
    return names[folded[0]] if len(folded) == 1 else []


def _resolve_rules(catalog: RuleCatalog, identifier: str) -> tuple[MatchKind, list[RuleDefinition]] | None:
    """
        Steps 3 to 6 of the resolution: rule code (Epitech code or code of another set), qualified rule ID, alias,
        custom code.

        Parameters
        ----------
        catalog : RuleCatalog
            Known rules.
        identifier : str
            The identifier, stripped.

        Returns
        ----------
        tuple[MatchKind, list[RuleDefinition]] | None
            The step and its rules, or None when nothing matches.
    """
    if EPITECH_CODE_PATTERN.fullmatch(identifier):
        upper: str = identifier.upper()
        rules: list[RuleDefinition] = [rule for rule in catalog.rules.values() if upper == rule.epitech.ref or (not rule.custom and upper == rule.code)]
        if rules:
            return (MatchKind.EPITECH_CODE if any(upper == rule.epitech.ref for rule in rules) else MatchKind.RULE_CODE), rules
    if PACKAGE_SEPARATOR in identifier and identifier.lower() in catalog.rules:
        return MatchKind.RULE_ID, [catalog.rules[identifier.lower()]]
    aliases: dict[str, list[RuleDefinition]] = {}
    codes: dict[str, list[RuleDefinition]] = {}
    for rule in catalog.rules.values():
        for alias in rule.aliases:
            aliases.setdefault(alias, []).append(rule)
        codes.setdefault(rule.code, []).append(rule)
    matched: list[RuleDefinition] = _case_match(identifier, aliases)
    if matched:
        return MatchKind.ALIAS, matched
    matched = _case_match(identifier, codes)
    if matched:
        return MatchKind.CUSTOM_CODE, matched
    return None


def explain_candidates(catalog: RuleCatalog) -> list[str]:
    """
        Every identifier `jccs explain` knows: codes, rule IDs, aliases, check selectors and internal codes.

        Parameters
        ----------
        catalog : RuleCatalog
            Known rules.

        Returns
        ----------
        list[str]
            The identifiers, sorted.
    """
    names: set[str] = set(INTERNAL_CODES)
    for rule in catalog.rules.values():
        names.update((rule.id, rule.code, *rule.aliases))
        names.update(f"{rule.code}:{check.id}" for check in rule.checks)
    return sorted(names)


def _unknown(catalog: RuleCatalog, identifier: str) -> UsageError:
    """
        Error of an identifier that names nothing, with up to 3 close identifiers as a hint.

        Parameters
        ----------
        catalog : RuleCatalog
            Known rules.
        identifier : str
            The identifier.

        Returns
        ----------
        UsageError
            The error.
    """
    code_like: bool = EPITECH_CODE_PATTERN.fullmatch(identifier.split(":")[0]) is not None
    normalise = str.upper if code_like else str.lower
    candidates: dict[str, str] = {normalise(name): name for name in explain_candidates(catalog)}
    close: list[str] = difflib.get_close_matches(normalise(identifier), list(candidates), n=EXPLAIN_SUGGESTION_COUNT, cutoff=EXPLAIN_SUGGESTION_CUTOFF)
    return UsageError(f"Unknown rule or code '{identifier}'.", suggestion_hint([candidates[name] for name in close]) or LIST_HINT)


def _refuse_bare(catalog: RuleCatalog, identifier: str, selection: RulesetSelection | None) -> None:
    """
        Refuse a 2.x rule ID (`functions/number_of_lines`, `functions/number_of_lines:check`) with the qualified
        suggestion (plan 22, SET-04).

        Parameters
        ----------
        catalog : RuleCatalog
            Known rules.
        identifier : str
            The identifier, stripped.
        selection : RulesetSelection | None
            Selected sets, to rank the suggestion.

        Returns
        ----------
        None
            Nothing when the identifier is not a 2.x rule ID.

        Raises
        ----------
        UsageError
            The identifier is a 2.x rule ID.
    """
    if "/" not in identifier or PACKAGE_SEPARATOR in identifier.partition("/")[0]:
        return
    try:
        catalog.get(identifier.lower(), selection=selection)
    except BareRuleIdError as error:
        raise UsageError(error_message(error), error.hint) from None
    except ConfigError:
        return


def resolve_identifier(catalog: RuleCatalog, raw: str, selection: RulesetSelection | None = None) -> Resolution:
    """
        Resolve a `jccs explain` identifier (plan 15, section 3.2; plan 22, section 4): internal code, rule code,
        qualified rule ID, alias, custom code, then check selector (`<code or ID>:<check>`); the first step that
        matches wins. A 2.x rule ID is refused with its qualified form.

        Parameters
        ----------
        catalog : RuleCatalog
            Known rules (every set, and custom rules).
        raw : str
            The identifier as typed.
        selection : RulesetSelection | None
            Selected sets, to rank the suggestion of a 2.x rule ID (None: the default sets).

        Returns
        ----------
        Resolution
            What it names.

        Raises
        ----------
        UsageError
            Empty identifier, category name, 2.x rule ID, unknown identifier or unknown check of a known rule.
    """
    identifier: str = raw.strip()
    if not identifier:
        raise UsageError("explain needs a code or --list.", "Example: jccs explain C-F4")
    if identifier.lower().startswith(INTERNAL_CODE_PREFIX):
        if identifier.lower() in INTERNAL_CODES:
            return Resolution(MatchKind.INTERNAL, internal=identifier.lower())
        raise _unknown(catalog, identifier)
    _refuse_bare(catalog, identifier, selection)
    found: tuple[MatchKind, list[RuleDefinition]] | None = _resolve_rules(catalog, identifier)
    if found is not None:
        return Resolution(found[0], ordered(found[1]))
    left, separator, check = (part.strip() for part in identifier.rpartition(":"))
    if separator and left and "/" not in check:
        found = _resolve_rules(catalog, left)
        if found is None:
            raise _unknown(catalog, identifier)
        with_check: list[RuleDefinition] = [rule for rule in found[1] if any(item.id == check.lower() for item in rule.checks)]
        if not with_check:
            known: list[str] = [f"{rule.code}:{item.id}" for rule in found[1] for item in rule.checks]
            close: list[str] = difflib.get_close_matches(f"{found[1][0].code}:{check.lower()}", known, n=EXPLAIN_SUGGESTION_COUNT, cutoff=0.0)
            raise UsageError(f"Rule '{left}' has no check '{check}'.", suggestion_hint(close))
        return Resolution(MatchKind.CHECK_SELECTOR, ordered(with_check), check=check.lower())
    if identifier.lower() in catalog.categories:
        raise UsageError(
            f"'{identifier}' is a category, not a rule.",
            f"Run 'jccs rule --list --category {identifier.lower()}' or 'jccs explain --list'.",
        )
    raise _unknown(catalog, identifier)
