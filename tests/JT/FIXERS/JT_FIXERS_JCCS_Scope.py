import dataclasses
from collections.abc import Iterator
from pathlib import Path
from types import MappingProxyType

from jarbin_toolkit_jartest import JarTest, Assertion

from sources.analysis.project import ProjectContext, build_project_context
from sources.configs.project import ProjectConfig
from sources.engine.plan import ActivePlan, BoundCheck, BoundRule, build_plan
from sources.enums import FixApplicability, Layer
from sources.fixers.base import Fixer
from sources.fixers.engine import FixOptions, FixOutcome, fix_project
from sources.fixers.model import Edit, FixContext
from sources.fixers.names import vanilla_fixer_names
from sources.fixers.scope import ScopedCounter, project_scoped
from sources.registries.registry import Registry
from sources.rules.catalog import RuleCatalog
from sources.rules.definition import RuleDefinition
from sources.rules.loader import RuleFileReader
from sources.rules.primitives.base import CheckRun, Finding, Primitive
from tests.JT.helpers import suite_exit_code


# Catalog of the built-in rules, loaded once.
CATALOG: RuleCatalog = RuleCatalog.load()

# Applicability of an `--unsafe-fixes` run.
UNSAFE_RUN: FixOptions = FixOptions(applicability=frozenset({FixApplicability.SAFE, FixApplicability.UNSAFE}))

# Fix kind of the test fixer.
TEST_KIND: str = "test:scope"

# A file whose variable `dup` another file reads: one finding of the test rule, in a.c only.
USED_ELSEWHERE: dict[str, bytes] = {
    "a.c": b"int dup;\n",
    "b.c": b"int keep;\n\nint read_dup(void)\n{\n    return dup;\n}\n",
}


class UsedOutside(Primitive):
    """
        Test primitive of project scope: a file-scope variable defined in a C file and read by another file of the
        project (its finding depends on the other files, like CPPCORE-SF12 or C-A4).
        (Primitive)

        Attributes
        ----------
        kind : str
            `test_used_outside`.
        layer : Layer
            PROJECT.
    """

    kind = "test_used_outside"
    layer = Layer.PROJECT
    languages = ("c",)
    default_message = "{code}: '{name}' is read by another file"

    def run(self, run: CheckRun) -> Iterator[Finding]:
        """
            Report the variables of each file that another file reads.

            Parameters
            ----------
            run : CheckRun
                Project, files and parameters.

            Returns
            ----------
            Iterator[Finding]
                One finding per variable.
        """
        for source in run.files:
            facts = run.project.facts.get(source.path)
            if facts is None:
                continue
            for variable in facts.variables:
                if variable.local or not run.project.is_used_outside(variable.name, source.path):
                    continue
                number: int = next((index for index, line in enumerate(source.text.splitlines(), 1) if variable.name in line), 1)
                yield Finding(source.path, number, 1, name=variable.name)


class ReplaceDeclaration(Fixer):
    """
        Test fixer: replaces the declaration `int dup;` by its `replacement` (a name no other file reads, or one that
        makes the file read a variable of another file).
        (Fixer)

        Attributes
        ----------
        replacement : str
            New declaration.
    """

    kind = TEST_KIND
    languages = ("*",)
    description = "replace the declaration"

    def __init__(self, replacement: str) -> None:
        """
            Keep the replacement.

            Parameters
            ----------
            replacement : str
                New declaration.

            Returns
            ----------
            None
                Nothing.
        """
        self.replacement: str = replacement

    def propose(self, context: FixContext) -> tuple[Edit, ...]:
        """
            Compute the edit (see class description).

            Parameters
            ----------
            context : FixContext
                File, diagnostic and check parameters.

            Returns
            ----------
            tuple[Edit, ...]
                The edit, or none when the file has no `int dup;`.
        """
        start: int = context.source.text.find("int dup;")
        return (Edit(start, start + len("int dup;"), self.replacement),) if start >= 0 else ()


def _scope_plan(fixer: Fixer) -> ActivePlan:
    """
        Plan made of one custom rule (`team/scope`) whose check runs `UsedOutside`, fixed (unsafe) by `fixer`.

        Parameters
        ----------
        fixer : Fixer
            The fixer registered under TEST_KIND.

        Returns
        ----------
        ActivePlan
            The plan.
    """
    fixers: Registry[str] = vanilla_fixer_names()
    fixers.register("test", "scope", "scope", origin="addon:test")
    text: str = f"[rule]\nschema = 4\nid = team/scope\nseverity = minor\n[check:outside]\nkind = text_regex\npattern = dup\nfix = unsafe\nfix.kind = {TEST_KIND}\n"
    rule: RuleDefinition = RuleFileReader(Path("team/scope.ini"), text, "team/scope.ini", fixers=fixers.freeze()).read("team", "scope", False)
    plan: ActivePlan = build_plan(RuleCatalog([rule]), ProjectConfig(), only=(rule.id,))
    bound: BoundRule = plan.rules[0]
    checks: tuple[BoundCheck, ...] = tuple(dataclasses.replace(check, primitive=UsedOutside()) for check in bound.checks)
    return dataclasses.replace(plan, rules=(dataclasses.replace(bound, checks=checks),), layer=Layer.PROJECT, fixers=MappingProxyType({TEST_KIND: fixer}))


def JT_scope_detection() -> None:
    """
        A check is of project scope when its primitive needs `Layer.PROJECT` (C-A4 `symbol_linkage`, the test
        primitive), not when it reads the file only (C-G7); a plan without such a rule keeps the one-file
        verification only (the counter is inactive).

        Returns
        ----------
        None
            Nothing.
    """
    linkage: ActivePlan = build_plan(CATALOG, ProjectConfig(), only=("C-A4",))
    trailing: ActivePlan = build_plan(CATALOG, ProjectConfig(), only=("C-G7",))
    Assertion(all(project_scoped(check) for check in linkage.rules[0].checks), "C-A4 reads the project")
    Assertion(not any(project_scoped(check) for check in trailing.rules[0].checks), "C-G7 reads the file only")
    project: ProjectContext = build_project_context(dict(USED_ELSEWHERE))
    Assertion(not ScopedCounter(trailing, project, "a.c").active, "no rule of project scope")
    counter: ScopedCounter = ScopedCounter(_scope_plan(ReplaceDeclaration("int solo;")), project, "a.c")
    Assertion(counter.active and counter.rule_ids == frozenset({"project:team/scope"}), "the test rule is of project scope")


def JT_scope_affected_files() -> None:
    """
        The substituted project replaces the fixed file only; the other files are counted when their cross-file
        dependencies change (b.c reads `dup`, which a.c no longer defines), never when the facts of the fixed file
        stay the same (a comment added). The patched indexes equal those of a full analysis, also when the facts or
        the typedef names of the file change.

        Returns
        ----------
        None
            Nothing.
    """
    project: ProjectContext = build_project_context(dict(USED_ELSEWHERE))
    counter: ScopedCounter = ScopedCounter(_scope_plan(ReplaceDeclaration("int solo;")), project, "a.c")
    renamed: ProjectContext = counter.substituted(b"int solo;\n")
    Assertion.eq(renamed.files["a.c"].raw, b"int solo;\n", "the fixed file is replaced")
    Assertion(renamed.files["b.c"] is project.files["b.c"], "the other files are reused")
    Assertion.eq(counter.affected(renamed), ("b.c",), "b.c reads a name a.c declared")
    Assertion.eq(counter.affected(counter.substituted(b"/* Note. */\nint dup;\n")), (), "same facts: no other file")
    for content in (b"int solo;\n", b"int keep2;\n\nint read_keep(void)\n{\n    return keep;\n}\n", b"typedef int dup_t;\n"):
        patched: ProjectContext = counter.substituted(content)
        full: ProjectContext = build_project_context({**USED_ELSEWHERE, "a.c": content})
        for index in ("function_definitions", "function_prototypes", "calls", "references", "variables", "typedefs", "macros", "includes", "facts"):
            Assertion.eq(dict(sorted(getattr(patched, index).items())), dict(sorted(getattr(full, index).items())), f"{index} after {content!r}")
        Assertion.eq(patched.type_names, full.type_names, f"type names after {content!r}")


def JT_scope_fix_accepted() -> None:
    """
        A fix of a rule of project scope is verified on the real project with the file replaced: its finding (which
        the one-file project cannot see) goes away and the fix is applied, once; a safe-only run leaves it.

        Returns
        ----------
        None
            Nothing.
    """
    plan: ActivePlan = _scope_plan(ReplaceDeclaration("int solo;"))
    outcome: FixOutcome = fix_project(plan, dict(USED_ELSEWHERE), options=UNSAFE_RUN)
    Assertion.eq(outcome.contents["a.c"], b"int solo;\n", "the fix of project scope was rejected")
    Assertion.eq([file.rejected for file in outcome.files], [()], "no rejected fix")
    Assertion.eq([item.rule_id for item in outcome.result.diagnostics if item.rule_id == "project:team/scope"], [], "the finding is gone")
    Assertion.eq(fix_project(plan, dict(outcome.contents), options=UNSAFE_RUN).contents, outcome.contents, "fixing twice changed the files")
    Assertion.eq(fix_project(plan, dict(USED_ELSEWHERE)).contents["a.c"], USED_ELSEWHERE["a.c"], "an unsafe fix applied by a safe run")


def JT_scope_regression_in_another_file() -> None:
    """
        A fix that clears its finding in the fixed file but creates one of the same rule in another file is refused:
        a.c stops defining `dup` but now reads `keep` of b.c, which gets the finding.

        Returns
        ----------
        None
            Nothing.
    """
    plan: ActivePlan = _scope_plan(ReplaceDeclaration("int solo = keep;"))
    outcome: FixOutcome = fix_project(plan, dict(USED_ELSEWHERE), options=UNSAFE_RUN)
    Assertion.eq(dict(outcome.contents), USED_ELSEWHERE, "the fix moving the finding to b.c was applied")
    reasons: list[str] = [item.reason for file in outcome.files for item in file.rejected]
    Assertion.eq(reasons, ["rule project:team/scope: 1 finding(s) before, 1 after"], "wrong rejection")


# ---------------------------------------------------------------------------
# Run
# ---------------------------------------------------------------------------

# Test group of the verification of the rules of project scope (sources/fixers/scope.py).
JTT_JCCS_FIXERS_Scope: JarTest = JarTest()
JTT_JCCS_FIXERS_Scope.fetch()

if __name__ == "__main__":
    JTT_EXIT_CODE: int = JTT_JCCS_FIXERS_Scope.run()
    raise SystemExit(JTT_EXIT_CODE or suite_exit_code(JTT_JCCS_FIXERS_Scope))
