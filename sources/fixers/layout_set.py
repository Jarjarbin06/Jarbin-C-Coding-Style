"""
    Layout fixers and layout checks (plan 34, EDIT-02): the fixers whose proofs change nothing but whitespace and line
    breaks, and the plan of `jccs format` reduced to the checks they fix.
"""
import dataclasses
from collections.abc import Iterable, Mapping

from sources.diagnostics.model import Diagnostic
from sources.engine.plan import ActivePlan, BoundCheck, BoundRule
from sources.enums import FixApplicability
from sources.fixers.base import Fixer
from sources.fixers.registry import FIXERS


# Proofs of a vanilla fixer that still make it a layout fixer: the indentation of comments changes, their text does
# not (`verify.py:comment_layout_only`). A fixer without proofs passes the `whitespace_only` invariant of the verifier.
LAYOUT_PROOFS: frozenset[str] = frozenset({"comment_layout_only"})


def is_layout_fixer(fixer: Fixer, vanilla: bool) -> bool:
    """
        Whether a fixer is a layout fixer (EDIT-02): a vanilla fixer whose proofs are empty (the `whitespace_only`
        invariant of the C verifier) or layout proofs only. A fixer that changes a token, the text of a comment or a
        literal is never one. A fixer of an addon is not one yet: an empty `proofs` there means the default verifier
        of its language, which accepts token changes (quotes, semicolons, `let` to `const`); the addons will name their
        layout fixers through the service API of 3.11.0 (plan 34, section 5.3).

        Parameters
        ----------
        fixer : Fixer
            The fixer.
        vanilla : bool
            Whether it is a vanilla fixer (`registry.FIXERS`), rather than a fixer of an addon.

        Returns
        ----------
        bool
            True for a layout fixer.
    """
    return vanilla and frozenset(fixer.declared_proofs()) <= LAYOUT_PROOFS


def layout_fixer_names(addon_fixers: Mapping[str, Fixer] | None = None) -> frozenset[str]:
    """
        Names (`fix.kind`) of the layout fixers: the vanilla ones by bare name, those of the addons by qualified name
        (none before plan 34, section 5.3).

        Parameters
        ----------
        addon_fixers : Mapping[str, Fixer] | None
            Fixers of the loaded addons by qualified name (`ActivePlan.fixers`), or None.

        Returns
        ----------
        frozenset[str]
            The names.
    """
    vanilla: set[str] = {kind for kind, fixer in FIXERS.items() if is_layout_fixer(fixer, True)}
    return frozenset(vanilla | {kind for kind, fixer in (addon_fixers or {}).items() if kind not in FIXERS and is_layout_fixer(fixer, False)})


def is_layout_check(bound: BoundCheck, names: frozenset[str]) -> bool:
    """
        Whether a check is fixed by a layout fixer with a safe fix.

        Parameters
        ----------
        bound : BoundCheck
            The check.
        names : frozenset[str]
            Layout fixer names (`layout_fixer_names`).

        Returns
        ----------
        bool
            True for a layout check.
    """
    return bound.check.fix is FixApplicability.SAFE and bound.check.fix_kind in names


def layout_plan(plan: ActivePlan, names: frozenset[str], ignored: Iterable[tuple[str, str | None]] = ()) -> ActivePlan:
    """
        The plan reduced to its layout checks, check by check (a rule may hold layout and token checks), without the
        ignored rules or checks. A rule left without a check is dropped.

        Parameters
        ----------
        plan : ActivePlan
            The plan of the run.
        names : frozenset[str]
            Layout fixer names (`layout_fixer_names`).
        ignored : Iterable[tuple[str, str | None]]
            Rule IDs with a check ID, or None for the whole rule (`--ignore`).

        Returns
        ----------
        ActivePlan
            The reduced plan.
    """
    left_out: frozenset[tuple[str, str | None]] = frozenset(ignored)

    def reduce(rules: tuple[BoundRule, ...]) -> tuple[BoundRule, ...]:
        """
            Keep the layout checks of rules.

            Parameters
            ----------
            rules : tuple[BoundRule, ...]
                Rules of the plan.

            Returns
            ----------
            tuple[BoundRule, ...]
                The rules with at least one layout check, reduced to them.
        """
        kept: list[BoundRule] = []
        for rule in rules:
            if (rule.rule.id, None) in left_out:
                continue
            checks: tuple[BoundCheck, ...] = tuple(bound for bound in rule.checks if is_layout_check(bound, names) and (rule.rule.id, bound.check.id) not in left_out)
            if checks:
                kept.append(dataclasses.replace(rule, checks=checks))
        return tuple(kept)

    return dataclasses.replace(plan, rules=reduce(plan.rules), dormant=reduce(plan.dormant))


def layout_rule_ids(plan: ActivePlan) -> frozenset[str]:
    """
        Rules of a reduced plan (`layout_plan`), active or dormant.

        Parameters
        ----------
        plan : ActivePlan
            The plan.

        Returns
        ----------
        frozenset[str]
            Their IDs.
    """
    return frozenset(rule.rule.id for rule in (*plan.rules, *plan.dormant))


def layout_diagnostics(plan: ActivePlan, diagnostics: Iterable[Diagnostic]) -> tuple[Diagnostic, ...]:
    """
        Diagnostics of the checks of a reduced plan (`layout_plan`).

        Parameters
        ----------
        plan : ActivePlan
            The reduced plan.
        diagnostics : Iterable[Diagnostic]
            Diagnostics of a run of the whole plan.

        Returns
        ----------
        tuple[Diagnostic, ...]
            Those of its checks, in order.
    """
    checks: frozenset[tuple[str, str]] = frozenset((rule.rule.id, bound.check.id) for rule in (*plan.rules, *plan.dormant) for bound in rule.checks)
    return tuple(item for item in diagnostics if (item.rule_id, item.check_id) in checks)
