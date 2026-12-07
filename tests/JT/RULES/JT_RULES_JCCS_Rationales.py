import re

from jarbin_toolkit_jartest import JarTest, Assertion

import sources.constants as constants
from sources.configs.project import default_text
from sources.constants import INTERNAL_CODE_PREFIX, RULE_SCHEMA_VERSION
from sources.explain.build import lead_sentence, one_line
from sources.explain.internal import INTERNAL_CODES
from sources.rules.catalog import RuleCatalog
from sources.rules.definition import RuleDefinition
from tests.JT.helpers import suite_exit_code


# Longest rationale (rule R1 of plan 15, section 11).
MAX_RATIONALE_LENGTH: int = 600

# Longest lead, the first sentence of a rationale (rule R2).
MAX_LEAD_LENGTH: int = 100

# Longest advice.
MAX_ADVICE_LENGTH: int = 250

# Words a rationale or an advice must not contain (rule R4).
TONE_WORDS: re.Pattern[str] = re.compile(r"\b(you|your|simply|just)\b|!", re.IGNORECASE)

# Markup a rationale or an advice must not contain (rule R1).
MARKUP: re.Pattern[str] = re.compile(r"`|\*\*|__|https?://|^\s*[-#]", re.MULTILINE)


def _rules() -> list[RuleDefinition]:
    """
        Built-in rules.

        Returns
        ----------
        list[RuleDefinition]
            The rules, sorted by ID.
    """
    return list(RuleCatalog.load().rules.values())


def _sentences(text: str) -> int:
    """
        Number of sentences of a text (ends of ". ", "? " or the final period).

        Parameters
        ----------
        text : str
            The text, on one line.

        Returns
        ----------
        int
            The count.
    """
    return len([part for part in re.split(r"(?<=[.?])\s+", text.strip()) if part])


def JT_every_builtin_rule_has_a_rationale() -> None:
    """
        Every built-in rule has a rationale and an advice, and uses the current rule schema.

        Returns
        ----------
        None
            Nothing.
    """
    for rule in _rules():
        Assertion(one_line(rule.rationale) != "", f"{rule.id}: no rationale")
        Assertion(one_line(rule.advice) != "", f"{rule.id}: no advice")
        with open(rule.source, encoding="utf-8") as handle:
            Assertion(f"schema = {RULE_SCHEMA_VERSION}\n" in handle.read(), f"{rule.id}: not schema {RULE_SCHEMA_VERSION}")


def JT_rationale_lead_fits_one_line() -> None:
    """
        R2: the lead of each rationale is at most 100 characters.

        Returns
        ----------
        None
            Nothing.
    """
    for rule in _rules():
        lead: str = lead_sentence(one_line(rule.rationale))
        Assertion(len(lead) <= MAX_LEAD_LENGTH, f"{rule.id}: lead of {len(lead)} characters")


def JT_rationale_length_is_bounded() -> None:
    """
        R1: a rationale has 1 to 4 sentences and at most 600 characters; an advice 1 or 2 sentences and at most
        250 characters.

        Returns
        ----------
        None
            Nothing.
    """
    for rule in _rules():
        rationale: str = one_line(rule.rationale)
        advice: str = one_line(rule.advice)
        Assertion(len(rationale) <= MAX_RATIONALE_LENGTH and 1 <= _sentences(rationale) <= 4, f"{rule.id}: rationale too long")
        Assertion(len(advice) <= MAX_ADVICE_LENGTH and 1 <= _sentences(advice) <= 2, f"{rule.id}: advice too long")


def JT_rationale_is_not_the_summary() -> None:
    """
        R3: the rationale explains why, it does not restate the summary.

        Returns
        ----------
        None
            Nothing.
    """
    for rule in _rules():
        Assertion(one_line(rule.rationale).lower() != one_line(rule.summary).lower(), f"{rule.id}: rationale equals summary")


def JT_rationale_has_no_markup() -> None:
    """
        R1: no backtick, emphasis marker, URL, or line starting with `-` or `#` in a rationale.

        Returns
        ----------
        None
            Nothing.
    """
    for rule in _rules():
        Assertion(MARKUP.search(rule.rationale) is None, f"{rule.id}: markup in the rationale")
        Assertion("http" not in rule.advice, f"{rule.id}: URL in the advice")


def JT_rationale_has_no_tone_words() -> None:
    """
        R4: no "you", "your", "simply", "just" nor "!" in a rationale or an advice.

        Returns
        ----------
        None
            Nothing.
    """
    for rule in _rules():
        for name, text in (("rationale", rule.rationale), ("advice", rule.advice)):
            match = TONE_WORDS.search(text)
            Assertion(match is None, f"{rule.id}: '{match.group(0) if match else ''}' in the {name}")


def JT_rationale_has_no_digit_limit() -> None:
    """
        R6: no number equal to the default of an argument, so the text stays true when a project changes it.

        Returns
        ----------
        None
            Nothing.
    """
    for rule in _rules():
        defaults: set[str] = {part for spec in rule.arguments.values() for part in re.findall(r"\d+", default_text(spec))}
        for name, text in (("rationale", rule.rationale), ("advice", rule.advice)):
            numbers: set[str] = set(re.findall(r"\d+", text))
            Assertion(not numbers & defaults, f"{rule.id}: argument default {sorted(numbers & defaults)} in the {name}")


def JT_internal_codes_are_explained() -> None:
    """
        INTERNAL_CODES covers every internal `jccs/` code of sources/constants.py, with a title, a rationale and an advice.

        Returns
        ----------
        None
            Nothing.
    """
    codes: set[str] = {
        value for name, value in vars(constants).items()
        if name.endswith("_CODE") and isinstance(value, str) and value.startswith(INTERNAL_CODE_PREFIX)
    }
    Assertion(bool(codes), "no internal code found")
    Assertion.eq(set(INTERNAL_CODES), codes, "internal codes")
    for code, entry in INTERNAL_CODES.items():
        Assertion(bool(entry.title and entry.rationale and entry.advice), f"{code}: incomplete")
        Assertion(len(lead_sentence(entry.rationale)) <= MAX_LEAD_LENGTH, f"{code}: lead too long")


# ---------------------------------------------------------------------------
# Run
# ---------------------------------------------------------------------------

# Test group of the rationales of the built-in rules and of the internal codes (plan 15, section 11).
JTT_JCCS_RULES_Rationales: JarTest = JarTest()
JTT_JCCS_RULES_Rationales.fetch()

if __name__ == "__main__":
    JTT_EXIT_CODE: int = JTT_JCCS_RULES_Rationales.run()
    raise SystemExit(JTT_EXIT_CODE or suite_exit_code(JTT_JCCS_RULES_Rationales))
