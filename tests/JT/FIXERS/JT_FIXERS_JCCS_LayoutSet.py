from typing import Any

from jarbin_toolkit_jartest import Assertion, JarTest

from sources.configs.project import ProjectConfig
from sources.diagnostics.model import Diagnostic, Location
from sources.engine.plan import ActivePlan, build_plan
from sources.enums import FixApplicability, SeverityLevel
from sources.fixers.base import Fixer
from sources.fixers.layout_set import LAYOUT_PROOFS, is_layout_check, is_layout_fixer, layout_diagnostics, layout_fixer_names, layout_plan, layout_rule_ids
from sources.fixers.registry import FIXERS
from sources.rules.catalog import RuleCatalog
from tests.JT.helpers import suite_exit_code


# Plan of the built-in `epitech` set, built once.
PLAN: ActivePlan = build_plan(RuleCatalog.load(), ProjectConfig())


class _AddonFixer(Fixer):
    """
        Fixer of a fake addon, with the proofs given.
        (ABC -> Fixer -> _AddonFixer)
    """

    kind = "fake:spacing"

    def __init__(self, proofs: tuple[str, ...]) -> None:
        """
            Create the fixer.

            Parameters
            ----------
            proofs : tuple[str, ...]
                Its proofs.

            Returns
            ----------
            None
                Nothing.
        """
        self.proofs = proofs

    def propose(self, context: Any) -> tuple[Any, ...]:
        """
            No edit.

            Parameters
            ----------
            context : Any
                Ignored.

            Returns
            ----------
            tuple[Any, ...]
                Empty.
        """
        return ()


def JT_layout_vanilla_fixers() -> None:
    """
        Plan 34, EDIT-02: a vanilla fixer is a layout fixer exactly when its proofs are empty or layout proofs; the
        whitespace and indentation fixers are, the fixers that change a token, a comment text or a literal are not.

        Returns
        ----------
        None
            Nothing.
    """
    names: frozenset[str] = layout_fixer_names()
    for kind, fixer in FIXERS.items():
        Assertion.eq(kind in names, set(fixer.declared_proofs()) <= LAYOUT_PROOFS, kind)
    for kind in ("strip_trailing_whitespace", "fix_spacing", "place_braces", "split_statements", "indent_with_spaces", "reindent_line", "ensure_final_newline"):
        Assertion(kind in names, f"{kind} is layout")
    for kind in ("void_parameter_list", "insert_function_comment", "rename_identifier", "replace_escape_e", "join_continued_lines", "comment_sentences", "add_const"):
        Assertion(kind not in names, f"{kind} is not layout")


def JT_layout_addon_fixers() -> None:
    """
        Plan 34, EDIT-02 as built for 3.10.0: no addon fixer is a layout fixer, with or without proofs (an empty
        `proofs` means the default verifier of the addon language, which accepts token changes); an addon entry with
        a vanilla name keeps the vanilla answer.

        Returns
        ----------
        None
            Nothing.
    """
    Assertion(not is_layout_fixer(_AddonFixer(()), False) and not is_layout_fixer(_AddonFixer(("comment_layout_only",)), False), "addon fixer")
    names: frozenset[str] = layout_fixer_names({"fake:spacing": _AddonFixer(()), "fix_spacing": FIXERS["fix_spacing"]})
    Assertion("fake:spacing" not in names and "fix_spacing" in names, str(sorted(names)))
    Assertion.eq(layout_fixer_names({}), layout_fixer_names(), "empty mapping")


def JT_layout_plan_per_check() -> None:
    """
        Plan 34, EDIT-02: the reduced plan keeps, rule by rule, the safe checks of a layout fixer only; a rule without
        one is dropped, a rule with one keeps its other settings.

        Returns
        ----------
        None
            Nothing.
    """
    names: frozenset[str] = layout_fixer_names()
    reduced: ActivePlan = layout_plan(PLAN, names)
    Assertion(reduced.rules, "some layout rules")
    by_id: dict[str, Any] = {rule.rule.id: rule for rule in PLAN.rules}
    for rule in reduced.rules:
        expected: list[str] = [bound.check.id for bound in by_id[rule.rule.id].checks if is_layout_check(bound, names)]
        Assertion.eq([bound.check.id for bound in rule.checks], expected, rule.rule.code)
        Assertion.eq(rule.arguments, by_id[rule.rule.id].arguments, f"{rule.rule.code} arguments")
        for bound in rule.checks:
            Assertion(bound.check.fix is FixApplicability.SAFE and bound.check.fix_kind in names, f"{rule.rule.code}:{bound.check.id}")
    kept: frozenset[str] = layout_rule_ids(reduced)
    for rule in PLAN.rules:
        Assertion.eq(rule.rule.id in kept, any(is_layout_check(bound, names) for bound in rule.checks), rule.rule.code)
    Assertion(not layout_plan(PLAN, frozenset()).rules, "no layout fixer, no rule")


def JT_layout_plan_ignored() -> None:
    """
        Plan 34, section 2.3: `--ignore` leaves out a whole rule, or one check of a rule.

        Returns
        ----------
        None
            Nothing.
    """
    names: frozenset[str] = layout_fixer_names()
    reduced: ActivePlan = layout_plan(PLAN, names)
    several: Any = next(rule for rule in reduced.rules if len(rule.checks) > 1)
    first: str = several.checks[0].check.id
    without_rule: ActivePlan = layout_plan(PLAN, names, [(several.rule.id, None)])
    Assertion(several.rule.id not in layout_rule_ids(without_rule), "rule left out")
    without_check: ActivePlan = layout_plan(PLAN, names, [(several.rule.id, first)])
    left: Any = next(rule for rule in without_check.rules if rule.rule.id == several.rule.id)
    Assertion.eq([bound.check.id for bound in left.checks], [bound.check.id for bound in several.checks[1:]], "check left out")


def JT_layout_diagnostics_filter() -> None:
    """
        Plan 34, section 2.1: only the diagnostics of the checks of the reduced plan are kept, in order.

        Returns
        ----------
        None
            Nothing.
    """
    reduced: ActivePlan = layout_plan(PLAN, layout_fixer_names())
    layout: Any = reduced.rules[0]
    other: Any = next(rule for rule in PLAN.rules if rule.rule.id not in layout_rule_ids(reduced))

    def finding(rule_id: str, check_id: str, line: int) -> Diagnostic:
        """
            A finding of a check.

            Parameters
            ----------
            rule_id : str
                Rule.
            check_id : str
                Check.
            line : int
                Line.

            Returns
            ----------
            Diagnostic
                The finding.
        """
        return Diagnostic(rule_id, check_id, "X-1", SeverityLevel.MINOR, "message", Location("a.c", line, 1))

    items: list[Diagnostic] = [finding(layout.rule.id, layout.checks[0].check.id, 1), finding(other.rule.id, other.checks[0].check.id, 2),
                               finding(layout.rule.id, "unknown", 3), finding(layout.rule.id, layout.checks[0].check.id, 4)]
    Assertion.eq([item.location.line for item in layout_diagnostics(reduced, items)], [1, 4], "kept")


# ---------------------------------------------------------------------------
# Run
# ---------------------------------------------------------------------------

# Test group of sources/fixers/layout_set.py (plan 34, EDIT-02).
JTT_JCCS_FIXERS_LayoutSet: JarTest = JarTest()
JTT_JCCS_FIXERS_LayoutSet.fetch()

if __name__ == "__main__":
    JTT_EXIT_CODE: int = JTT_JCCS_FIXERS_LayoutSet.run()
    raise SystemExit(JTT_EXIT_CODE or suite_exit_code(JTT_JCCS_FIXERS_LayoutSet))
