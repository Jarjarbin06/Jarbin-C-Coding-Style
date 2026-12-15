from collections.abc import Iterable
from dataclasses import dataclass
from typing import Any

from sources.constants import VANILLA_COMMENT_MARKERS
from sources.enums import SeverityLevel
from sources.rules.definition import RuleDefinition


# Source of a suppressible rule, or of a rule its file declares `suppressible = false` (plan 25, section 9.3).
SUPPRESSIBLE_FROM_RULE: str = "rule"

# Source of a fatal rule, never suppressible (plan 03, section 6).
SUPPRESSIBLE_FROM_FATAL: str = "fatal"

# Source of a rule the project tightens with `[rule:<id>] suppressible = false` (plan 25, section 10.2).
SUPPRESSIBLE_FROM_PROJECT: str = "project"

# Source of an internal `jccs/*` code, never suppressible (plan 25, section 3.1).
SUPPRESSIBLE_FROM_INTERNAL: str = "internal"

# Words of `Suppressible: no (<words>)` for each source of a non-suppressible rule.
NOT_SUPPRESSIBLE_WORDS: dict[str, str] = {
    SUPPRESSIBLE_FROM_FATAL: "fatal",
    SUPPRESSIBLE_FROM_RULE: "rule file",
    SUPPRESSIBLE_FROM_PROJECT: "project",
    SUPPRESSIBLE_FROM_INTERNAL: "internal code",
}

# Comment marker written before the directive of a language whose markers are unknown.
UNKNOWN_COMMENT_MARKER: str = "<comment>"

# Text written after `--` in the directive shown for a rule.
REASON_PLACEHOLDER: str = "<reason>"


@dataclass(frozen=True, slots=True)
class Suppressibility:
    """
        Whether inline directives may suppress a rule, why, and the directive that does it (plan 25, section 9.3).
        (dataclass)

        Attributes
        ----------
        suppressible : bool
            Whether a directive suppresses its findings.
        source : str
            What decides it: `rule` (its file), `fatal`, `project` (`[rule:<id>] suppressible = false`) or `internal`.
        directive : str
            A line directive for the rule in its language (`// jccs: ignore[C-L3] -- <reason>`), "" when not
            suppressible.
    """

    suppressible: bool
    source: str
    directive: str

    def text(self) -> str:
        """
            Value of the `Suppressible:` line of `explain` and `rule --show`.

            Returns
            ----------
            str
                `yes`, or `no (fatal)`, `no (rule file)`, `no (project)`.
        """
        return "yes" if self.suppressible else f"no ({NOT_SUPPRESSIBLE_WORDS[self.source]})"

    def to_dict(self) -> dict[str, Any]:
        """
            JSON form, as in `explain --json` and `rule --json`.

            Returns
            ----------
            dict[str, Any]
                `{suppressible, source, directive}` (directive None when not suppressible).
        """
        return {"suppressible": self.suppressible, "source": self.source, "directive": self.directive or None}


def comment_markers(language: str, addons: Any = None) -> tuple[str, ...]:
    """
        Line comment markers of a language: the vanilla ones, else what the addon that provides it declares
        (`Language.comment_syntax`), read from the manifests without loading the frontends.

        Parameters
        ----------
        language : str
            The language.
        addons : AddonSet | None
            Addons of the run, or None.

        Returns
        ----------
        tuple[str, ...]
            The markers (empty when unknown).
    """
    if language in VANILLA_COMMENT_MARKERS:
        return VANILLA_COMMENT_MARKERS[language]
    for addon in addons or ():
        for item in getattr(addon.manifest, "languages", ()):
            if item.name == language:
                return tuple(item.comment_syntax or ())
    return ()


def directive_for(rule: RuleDefinition, addons: Any = None) -> str:
    """
        A line directive that suppresses a rule, in its language: `// jccs: ignore[C-L3] -- <reason>` for C,
        `# jccs: ignore[C-G1] -- <reason>` for Make.

        Parameters
        ----------
        rule : RuleDefinition
            The rule.
        addons : AddonSet | None
            Addons of the run (comment markers of their languages), or None.

        Returns
        ----------
        str
            The directive.
    """
    markers: tuple[str, ...] = comment_markers(rule.language, addons)
    marker: str = markers[0] if markers else UNKNOWN_COMMENT_MARKER
    return f"{marker} jccs: ignore[{rule.code or rule.id}] -- {REASON_PLACEHOLDER}"


def tightened_rules(catalog: Any, settings: Iterable[Any]) -> frozenset[str]:
    """
        Rule IDs that `[rule:<id>] suppressible = false` sections tighten, as `build_context` resolves them.

        Parameters
        ----------
        catalog : RuleCatalog
            Known rules.
        settings : Iterable[RuleSettings]
            `[rule:<id>]` sections of the project.

        Returns
        ----------
        frozenset[str]
            The rule IDs.
    """
    tightened: set[str] = set()
    for item in settings:
        if getattr(item, "suppressible", None) is False:
            try:
                tightened.update(selected.rule_id for selected in catalog.resolve(item.rule_id))
            except Exception:  # noqa: BLE001 - an unknown [rule:<id>] is reported by the plan, not here
                continue
    return frozenset(tightened)


def rule_suppressibility(rule: RuleDefinition, tightened: frozenset[str] = frozenset(), addons: Any = None) -> Suppressibility:
    """
        Whether inline directives may suppress a rule, with the order of `build_context`: a fatal rule never, then the
        `suppressible` key of its file, then the project tightening.

        Parameters
        ----------
        rule : RuleDefinition
            The rule.
        tightened : frozenset[str]
            Rule IDs the project tightens (`tightened_rules`).
        addons : AddonSet | None
            Addons of the run (comment markers), or None.

        Returns
        ----------
        Suppressibility
            The answer.
    """
    if rule.severity is SeverityLevel.FATAL:
        return Suppressibility(False, SUPPRESSIBLE_FROM_FATAL, "")
    if not rule.suppressible:
        return Suppressibility(False, SUPPRESSIBLE_FROM_RULE, "")
    if rule.id in tightened:
        return Suppressibility(False, SUPPRESSIBLE_FROM_PROJECT, "")
    return Suppressibility(True, SUPPRESSIBLE_FROM_RULE, directive_for(rule, addons))


# Answer for an internal `jccs/*` code.
INTERNAL_SUPPRESSIBILITY: Suppressibility = Suppressibility(False, SUPPRESSIBLE_FROM_INTERNAL, "")
