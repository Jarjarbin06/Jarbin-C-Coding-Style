import dataclasses
import json
import tempfile
from collections.abc import Iterator
from pathlib import Path
from types import MappingProxyType
from typing import Any

from jarbin_toolkit_jartest import JarTest, Assertion

from sources.analysis.project import ProjectContext, build_project_context
from sources.analysis.source import SourceFile
from sources.configs.project import ProjectConfig
from sources.constants import ANSWER_NO, ANSWER_YES
from sources.diagnostics.model import Diagnostic, Location
from sources.engine.plan import ActivePlan, BoundCheck, BoundRule, build_plan
from sources.engine.runner import run_plan
from sources.enums import FixApplicability, FixDecision, Layer, SeverityLevel
from sources.fixers.base import Fixer
from sources.fixers.conflicts import Resolution, resolve_conflicts
from sources.fixers.diff import project_diff
from sources.fixers.engine import FixOptions, FixOutcome, collect_fixes, fix_project
from sources.fixers.interactive import fix_project_interactive
from sources.fixers.journal import GROUP_KEPT_REASON, MANIFEST_VERSION, create_journal, merge_groups, rollback
from sources.fixers.model import Edit, Fix, FixContext, split_edits
from sources.fixers.names import vanilla_fixer_names
from sources.fixers.session import FixDecisions, FixSession, compute_fixes, fix_lines
from sources.outputs.terminal.style import Style
from sources.registries.registry import Registry
from sources.rules.catalog import RuleCatalog
from sources.rules.definition import RuleDefinition
from sources.rules.loader import RuleFileReader
from sources.rules.primitives.base import CheckRun, Finding, Primitive
from sources.subcommands.check.fixing import journal_files, journal_groups
from sources.subcommands.check.interactive import fix_hunk
from sources.fixers.writer import sha256_hex
from tests.JT.helpers import suite_exit_code


# Applicability of an `--unsafe-fixes` run.
UNSAFE_RUN: FixOptions = FixOptions(applicability=frozenset({FixApplicability.SAFE, FixApplicability.UNSAFE}))

# Fix kind of the test fixer.
TEST_KIND: str = "test:multi"

# Rule of the test fixer, and the rule without a fix that some fixers break.
MULTI_RULE: str = "project:team/multi"
FORBIDDEN_RULE: str = "project:team/forbidden"

# A name defined in a.c and read by b.c: one finding of the test rule in each file.
TWO_FILES: dict[str, bytes] = {
    "a.c": b"int old_name;\n",
    "b.c": b"int get(void)\n{\n    return old_name;\n}\n",
}

# The same files once the name is renamed in both.
RENAMED: dict[str, bytes] = {
    "a.c": b"int new_name;\n",
    "b.c": b"int get(void)\n{\n    return new_name;\n}\n",
}

# Files whose finding the safe fixer (layout only) clears: two spaces before the name.
SPACED: dict[str, bytes] = {
    "a.c": b"int  old_name;\n",
    "b.c": b"int get(void)\n{\n    return  old_name;\n}\n",
}

# A variable of a.c that b.c reads (finding of project scope in a.c).
USED_ELSEWHERE: dict[str, bytes] = {
    "a.c": b"int dup;\n",
    "b.c": b"int read_dup(void)\n{\n    return dup;\n}\n",
}


class RenameEverywhere(Fixer):
    """
        Test fixer of several files: replaces `old` by `new` in the file of the diagnostic, and by `other` in every other
        file of the project that holds `old` (the multi-file fix of plan 28, C6); `extra` is inserted at the start of
        the other files. `refuse` names a file whose proof fails.
        (Fixer)

        Attributes
        ----------
        old : str
            Text replaced.
        new : str
            Replacement in the file of the diagnostic.
        other : str
            Replacement in the other files.
        extra : str
            Text inserted at the start of the other files.
        refuse : str
            File whose proof fails ("" for none).
    """

    kind = TEST_KIND
    languages = ("*",)
    description = "rename everywhere"
    proofs = ("test_proof",)

    def __init__(self, old: str = "old_name", new: str = "new_name", other: str | None = None, extra: str = "", refuse: str = "") -> None:
        """
            Keep the texts.

            Parameters
            ----------
            old : str
                Text replaced.
            new : str
                Replacement in the file of the diagnostic.
            other : str | None
                Replacement in the other files (None: `new`).
            extra : str
                Text inserted at the start of the other files.
            refuse : str
                File whose proof fails.

            Returns
            ----------
            None
                Nothing.
        """
        self.old: str = old
        self.new: str = new
        self.other: str = new if other is None else other
        self.extra: str = extra
        self.refuse: str = refuse

    def _edits(self, text: str, replacement: str, path: str) -> list[Edit]:
        """
            Edits replacing every `old` of a text.

            Parameters
            ----------
            text : str
                The text.
            replacement : str
                New text.
            path : str
                Path given to the edits ("" for the file of the diagnostic).

            Returns
            ----------
            list[Edit]
                The edits.
        """
        edits: list[Edit] = []
        start: int = text.find(self.old)
        while start >= 0:
            edits.append(Edit(start, start + len(self.old), replacement, path))
            start = text.find(self.old, start + len(self.old))
        return edits

    def propose(self, context: FixContext) -> tuple[Edit, ...]:
        """
            Compute the edits of every file (see class description).

            Parameters
            ----------
            context : FixContext
                File, diagnostic, check parameters and project.

            Returns
            ----------
            tuple[Edit, ...]
                The edits, those of the other files with their `path`.
        """
        edits: list[Edit] = self._edits(context.source.text, self.new, "")
        for source in context.project.files():
            if source.path == context.source.path:
                continue
            found: list[Edit] = self._edits(source.text, self.other, source.path)
            if found and self.extra:
                found.insert(0, Edit(0, 0, self.extra, source.path))
            edits.extend(found)
        return tuple(edits)

    def proof(self, context: FixContext, after: str) -> bool:
        """
            Test proof: holds in every file but `refuse`.

            Parameters
            ----------
            context : FixContext
                Context of one file of the fix.
            after : str
                Its text with the edits of the fix.

            Returns
            ----------
            bool
                True when the proof holds.
        """
        return context.source.path != self.refuse


class UsedOutside(Primitive):
    """
        Test primitive of project scope: a file-scope variable defined in a C file and read by another file.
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
                if not variable.local and run.project.is_used_outside(variable.name, source.path):
                    yield Finding(source.path, 1, 1, name=variable.name)


def _plan(fixer: Fixer, *, pattern: str = "old_name", fix: str = "unsafe", scoped: bool = False) -> ActivePlan:
    """
        Plan of the test rule `team/multi` (a `text_regex` check, or `UsedOutside` with `scoped`), fixed by `fixer`, and
        of `team/forbidden` (the word `forbidden`, no fix).

        Parameters
        ----------
        fixer : Fixer
            The fixer registered under TEST_KIND.
        pattern : str
            Pattern of the test rule.
        fix : str
            Applicability of its fix.
        scoped : bool
            Whether its check is of project scope (`UsedOutside`).

        Returns
        ----------
        ActivePlan
            The plan.
    """
    fixers: Registry[str] = vanilla_fixer_names()
    fixers.register("test", "multi", "multi", origin="addon:test")
    texts: dict[str, str] = {
        "multi": f"[rule]\nschema = 4\nid = team/multi\nseverity = minor\n[check:main]\nkind = text_regex\npattern = {pattern}\nfix = {fix}\nfix.kind = {TEST_KIND}\n",
        "forbidden": "[rule]\nschema = 4\nid = team/forbidden\nseverity = minor\n[check:main]\nkind = text_regex\npattern = forbidden\n",
    }
    rules: list[RuleDefinition] = [RuleFileReader(Path(f"team/{name}.ini"), text, f"team/{name}.ini", fixers=fixers.freeze()).read("team", name, False)
                                   for name, text in texts.items()]
    plan: ActivePlan = build_plan(RuleCatalog(rules), ProjectConfig(), only=tuple(rule.id for rule in rules))
    bound_rules: list[BoundRule] = []
    for bound in plan.rules:
        if scoped and bound.rule.id == MULTI_RULE:
            checks: tuple[BoundCheck, ...] = tuple(dataclasses.replace(check, primitive=UsedOutside()) for check in bound.checks)
            bound = dataclasses.replace(bound, checks=checks)
        bound_rules.append(bound)
    return dataclasses.replace(plan, rules=tuple(bound_rules), layer=Layer.PROJECT if scoped else plan.layer, fixers=MappingProxyType({TEST_KIND: fixer}))


def _reasons(outcome: FixOutcome) -> list[str]:
    """
        Reasons of the rejected fixes of a run.

        Parameters
        ----------
        outcome : FixOutcome
            The run.

        Returns
        ----------
        list[str]
            The reasons.
    """
    return [item.reason for file in outcome.files for item in file.rejected]


def _diagnostic(path: str) -> Diagnostic:
    """
        Diagnostic of the test rule at the start of a file (for hand-built fixes).

        Parameters
        ----------
        path : str
            The file.

        Returns
        ----------
        Diagnostic
            The diagnostic.
    """
    return Diagnostic(rule_id=MULTI_RULE, check_id="main", code="T-1", severity=SeverityLevel.MINOR, message="test", location=Location(path, 1, 1))


def _fix(path: str, edits: tuple[Edit, ...], extra: tuple[tuple[str, tuple[Edit, ...]], ...] = (), rule: str = MULTI_RULE) -> Fix:
    """
        Hand-built fix.

        Parameters
        ----------
        path : str
            File of the diagnostic.
        edits : tuple[Edit, ...]
            Its edits.
        extra : tuple[tuple[str, tuple[Edit, ...]], ...]
            Edits of other files.
        rule : str
            Rule of the fix (decides the priority).

        Returns
        ----------
        Fix
            The fix.
    """
    return Fix(path, rule, "main", TEST_KIND, "test", edits, FixApplicability.UNSAFE, _diagnostic(path), (), extra)


def JT_multi_file_shape() -> None:
    """
        `Edit.path` names the file of an edit ("" for the file of the diagnostic); `split_edits` groups the edits of the
        other files by path, sorted, with their path reset; a collected fix carries them in `Fix.extra_edits`, lists
        every file in `Fix.paths` and its edits per file in `Fix.files` and `edits_for`.

        Returns
        ----------
        None
            Nothing.
    """
    own, extra = split_edits("a.c", (Edit(4, 5, "x"), Edit(9, 9, "y", "b.c"), Edit(1, 2, "z", "b.c"), Edit(0, 1, "w", "a.c")))
    Assertion.eq(own, (Edit(4, 5, "x"), Edit(0, 1, "w")), "edits of the file of the diagnostic")
    Assertion.eq(extra, (("b.c", (Edit(1, 2, "z"), Edit(9, 9, "y"))),), "edits of the other file")
    project: ProjectContext = build_project_context(dict(TWO_FILES))
    plan: ActivePlan = _plan(RenameEverywhere())
    fixes: list[Fix] = collect_fixes(plan, project, run_plan(plan, project).diagnostics, UNSAFE_RUN)
    first: Fix = next(fix for fix in fixes if fix.path == "a.c")
    Assertion(first.multi_file, "the fix edits two files")
    Assertion.eq(first.paths, ("a.c", "b.c"), "files of the fix")
    Assertion.eq(first.edits, (Edit(4, 12, "new_name"),), "edits of a.c")
    Assertion.eq(first.edits_for("b.c"), (Edit(27, 35, "new_name"),), "edits of b.c")
    Assertion.eq(first.edits_for("c.c"), (), "no edit of another file")
    Assertion.eq(set(first.files), {"a.c", "b.c"}, "edits by file")
    Assertion(not _fix("a.c", (Edit(0, 1, ""),)).multi_file, "a fix of one file")


def JT_multi_file_accepted() -> None:
    """
        A multi-file fix is applied to every file it edits in one pass, recorded once (in the file of its diagnostic),
        every file gets a result, and both appear in one diff; fixing again changes nothing.

        Returns
        ----------
        None
            Nothing.
    """
    plan: ActivePlan = _plan(RenameEverywhere())
    outcome: FixOutcome = fix_project(plan, dict(TWO_FILES), options=UNSAFE_RUN)
    Assertion.eq(dict(outcome.contents), RENAMED, "the rename was not applied to both files")
    Assertion.eq(_reasons(outcome), [], "no rejected fix")
    Assertion.eq([(file.path, len(file.applied), file.changed) for file in outcome.files], [("a.c", 1, True), ("b.c", 0, True)], "results by file")
    Assertion.eq([item.rule_id for item in outcome.result.diagnostics if item.rule_id == MULTI_RULE], [], "the findings are gone")
    Assertion(outcome.converged, "the run converged")
    diff: str = project_diff((file.path, file.original, file.fixed) for file in outcome.files if file.changed)
    Assertion("--- a/a.c" in diff and "--- a/b.c" in diff and "+    return new_name;" in diff, "the diff shows both files")
    Assertion.eq(dict(fix_project(plan, dict(outcome.contents), options=UNSAFE_RUN).contents), RENAMED, "fixing twice changed the files")
    Assertion.eq(dict(fix_project(plan, dict(TWO_FILES)).contents), TWO_FILES, "an unsafe fix applied by a safe run")


def JT_multi_file_rejected_by_one_file() -> None:
    """
        A file that fails rejects the whole fix, the other files included: a parse error in b.c (health), a new
        finding without a fix in b.c (C3), a proof that fails in b.c (the fix is not even proposed), an edit of a file
        outside the project or out of its text. The reason names the failing file.

        Returns
        ----------
        None
            Nothing.
    """
    broken: FixOutcome = fix_project(_plan(RenameEverywhere(other="new_name +")), dict(TWO_FILES), options=UNSAFE_RUN)
    Assertion.eq(dict(broken.contents), TWO_FILES, "a fix breaking b.c changed a file")
    Assertion(any(reason.startswith("in b.c: parse errors went from 0 to") for reason in _reasons(broken)), f"wrong rejection: {_reasons(broken)}")
    grown: FixOutcome = fix_project(_plan(RenameEverywhere(extra="/* forbidden */\n")), dict(TWO_FILES), options=UNSAFE_RUN)
    Assertion.eq(dict(grown.contents), TWO_FILES, "a fix giving b.c a new finding changed a file")
    Assertion(f"in b.c: rule {FORBIDDEN_RULE} gets a new finding: 0 finding(s) before, 1 after" in _reasons(grown), f"wrong rejection: {_reasons(grown)}")
    project: ProjectContext = build_project_context(dict(TWO_FILES))
    plan: ActivePlan = _plan(RenameEverywhere(refuse="b.c"))
    Assertion.eq([fix.path for fix in collect_fixes(plan, project, run_plan(plan, project).diagnostics, UNSAFE_RUN)], [], "a fix whose proof fails in b.c")
    outside: ActivePlan = _plan(RenameEverywhere())
    diagnostics: list[Diagnostic] = [item for item in run_plan(outside, project).diagnostics if item.location.path == "a.c"]

    class Outside(RenameEverywhere):
        """
            Fixer editing a file that is not in the project, then an offset out of b.c.
            (RenameEverywhere)
        """

        def propose(self, context: FixContext) -> tuple[Edit, ...]:
            """
                Edits of a.c and of a missing file.

                Parameters
                ----------
                context : FixContext
                    The context.

                Returns
                ----------
                tuple[Edit, ...]
                    The edits.
            """
            return (Edit(4, 12, "new_name"), Edit(0, 0, "x", self.extra))

    for target in ("missing.c", "b.c"):
        fixer: Outside = Outside(extra=target)
        if target == "b.c":
            fixer.propose = lambda context: (Edit(4, 12, "new_name"), Edit(500, 501, "x", "b.c"))  # type: ignore[method-assign]
        plan = dataclasses.replace(outside, fixers=MappingProxyType({TEST_KIND: fixer}))
        Assertion.eq(collect_fixes(plan, project, diagnostics, UNSAFE_RUN), [], f"a fix editing {target} out of reach")


def JT_multi_file_project_scope() -> None:
    """
        The rules of project scope are counted on the project with every edited file replaced: renaming `dup` in a.c
        and b.c keeps the variable read by another file (rejected, though a.c alone would look fixed); making b.c stop
        reading it clears the finding (accepted).

        Returns
        ----------
        None
            Nothing.
    """
    renamed: FixOutcome = fix_project(_plan(RenameEverywhere("dup;", "solo;"), scoped=True), dict(USED_ELSEWHERE), options=UNSAFE_RUN)
    Assertion.eq(dict(renamed.contents), USED_ELSEWHERE, "a rename keeping the finding was applied")
    Assertion.eq(_reasons(renamed), [f"in a.c: rule {MULTI_RULE}: 1 finding(s) before, 1 after"], "wrong rejection")
    cleared: FixOutcome = fix_project(_plan(RenameEverywhere("dup;", "solo;", "0;"), scoped=True), dict(USED_ELSEWHERE), options=UNSAFE_RUN)
    Assertion.eq(dict(cleared.contents), {"a.c": b"int solo;\n", "b.c": b"int read_dup(void)\n{\n    return 0;\n}\n"}, "the fix of project scope was rejected")
    Assertion.eq(_reasons(cleared), [], "no rejected fix")


def JT_multi_file_conflicts() -> None:
    """
        Conflicts are resolved across files: a multi-file fix is dropped whole when one of its files conflicts with a
        fix of higher priority, identical edits are merged, and `Resolution.files` holds the edits of every file. In a
        run, the fixes of one file go first and a multi-file fix whose file they changed follows in a later pass.

        Returns
        ----------
        None
            Nothing.
    """
    multi: Fix = _fix("a.c", (Edit(4, 12, "new_name"),), (("b.c", (Edit(27, 35, "new_name"),)),), rule="project:team/z")
    single: Fix = _fix("b.c", (Edit(30, 31, "X"),), rule="project:team/a")
    resolution: Resolution = resolve_conflicts([multi, single])
    Assertion.eq((resolution.kept, resolution.dropped), ((single,), (multi,)), "the multi-file fix conflicting in b.c is dropped whole")
    Assertion.eq((resolution.edits, dict(resolution.files)), ((), {"b.c": (Edit(30, 31, "X"),)}), "no edit of a.c is kept")
    twin: Fix = _fix("b.c", (Edit(27, 35, "new_name"),), (("a.c", (Edit(4, 12, "new_name"),)),))
    merged: Resolution = resolve_conflicts([dataclasses.replace(multi, rule_id=MULTI_RULE), twin], "b.c")
    Assertion.eq(len(merged.kept), 2, "identical edits do not conflict")
    Assertion.eq(dict(merged.files), {"a.c": (Edit(4, 12, "new_name"),), "b.c": (Edit(27, 35, "new_name"),)}, "edits by file, merged")
    Assertion.eq(merged.edits, (Edit(27, 35, "new_name"),), "edits of the file asked")

    class First(Fixer):
        """
            Fixer of one file of higher priority: removes the space before `old_name` in b.c.
            (Fixer)
        """

        kind = "test:first"
        languages = ("*",)
        description = "first"

        def propose(self, context: FixContext) -> tuple[Edit, ...]:
            """
                The edit.

                Parameters
                ----------
                context : FixContext
                    The context.

                Returns
                ----------
                tuple[Edit, ...]
                    The edit.
            """
            start: int = context.source.text.find("return old_name")
            return (Edit(start + 6, start + 7, "  "),) if start >= 0 else ()

    plan: ActivePlan = _plan(RenameEverywhere())
    fixers: Registry[str] = vanilla_fixer_names()
    fixers.register("test", "first", "first", origin="addon:test")
    text: str = "[rule]\nschema = 4\nid = team/aaa\nseverity = minor\n[check:main]\nkind = text_regex\npattern = return old\nfix = safe\nfix.kind = test:first\n"
    rule: RuleDefinition = RuleFileReader(Path("team/aaa.ini"), text, "team/aaa.ini", fixers=fixers.freeze()).read("team", "aaa", False)
    extra: ActivePlan = build_plan(RuleCatalog([rule]), ProjectConfig(), only=(rule.id,))
    combined: ActivePlan = dataclasses.replace(plan, rules=(*extra.rules, *plan.rules), fixers=MappingProxyType({TEST_KIND: RenameEverywhere(), "test:first": First()}))
    outcome: FixOutcome = fix_project(combined, dict(TWO_FILES), options=UNSAFE_RUN)
    Assertion.eq(dict(outcome.contents), {"a.c": b"int new_name;\n", "b.c": b"int get(void)\n{\n    return  new_name;\n}\n"}, "both fixes applied, in turn")
    Assertion.eq(outcome.passes, 2, "the multi-file fix waits for the next pass")


def JT_multi_file_journal_and_rollback() -> None:
    """
        The files of a multi-file fix are journalled together, each with the rule of the fix, and `rollback` restores
        them together.

        Returns
        ----------
        None
            Nothing.
    """
    outcome: FixOutcome = fix_project(_plan(RenameEverywhere()), dict(TWO_FILES), options=UNSAFE_RUN)
    entries = journal_files(outcome)
    Assertion.eq([(entry.path, entry.rules) for entry in entries], [("a.c", (MULTI_RULE,)), ("b.c", (MULTI_RULE,))], "journal entries")
    with tempfile.TemporaryDirectory() as directory:
        root: Path = Path(directory)
        for entry in entries:
            (root / entry.path).write_bytes(entry.fixed)
        journal_id: str = create_journal(root / ".JCCS", entries)
        result = rollback(root, root / ".JCCS", journal_id)
        Assertion.eq((result.restored, result.skipped), (("a.c", "b.c"), ()), "both files restored")
        Assertion.eq({path: (root / path).read_bytes() for path in TWO_FILES}, TWO_FILES, "original contents back")
        Assertion.eq(sha256_hex((root / "a.c").read_bytes()), sha256_hex(TWO_FILES["a.c"]), "a.c restored")


def JT_multi_file_atomic_rollback() -> None:
    """
        The journal records the files of each multi-file fix as one group (manifest version 2, groups that share a file
        merged), and `rollback` restores a group all or none: a file of the group edited since keeps the others, a
        failed write puts back the files of its group already restored; a manifest of version 1 (no groups) restores
        each file alone.

        Returns
        ----------
        None
            Nothing.
    """
    Assertion.eq(merge_groups([("a.c", "b.c"), ("c.c", "b.c"), ("d.c",), ("e.c", "f.c")], ("a.c", "b.c", "c.c", "d.c", "e.c")),
                 [["a.c", "b.c", "c.c"]], "groups merged, filtered and single files dropped")
    outcome: FixOutcome = fix_project(_plan(RenameEverywhere()), dict(TWO_FILES), options=UNSAFE_RUN)
    Assertion.eq(journal_groups(outcome), [("a.c", "b.c")], "group of the multi-file fix")
    entries = journal_files(outcome)
    with tempfile.TemporaryDirectory() as directory:
        root: Path = Path(directory)
        project: Path = root / ".JCCS"

        def write_fixed() -> None:
            """
                Write the fixed files.

                Returns
                ----------
                None
                    Nothing.
            """
            for entry in entries:
                (root / entry.path).unlink(missing_ok=True)
                (root / entry.path).write_bytes(entry.fixed)

        write_fixed()
        journal_id: str = create_journal(project, entries, groups=journal_groups(outcome))
        manifest = json.loads((project / "fix-journal" / journal_id / "manifest.json").read_text(encoding="utf-8"))
        Assertion.eq((manifest["schema_version"], manifest["groups"]), (MANIFEST_VERSION, [["a.c", "b.c"]]), "manifest groups")
        (root / "b.c").write_bytes(RENAMED["b.c"] + b"/* edited */\n")
        result = rollback(root, project, journal_id)
        Assertion.eq((result.restored, result.skipped), ((), (("a.c", GROUP_KEPT_REASON.format(path="b.c")), ("b.c", "modified since the fix"))), "group kept whole")
        Assertion.eq((root / "a.c").read_bytes(), RENAMED["a.c"], "a.c restored without b.c")
        write_fixed()
        (root / "b.c").unlink()
        (root / "b.target").write_bytes(RENAMED["b.c"])
        (root / "b.c").symlink_to(root / "b.target")
        result = rollback(root, project, journal_id)
        Assertion.eq((result.restored, [path for path, _ in result.skipped]), ((), ["a.c", "b.c"]), "failed write kept the group")
        Assertion.eq((root / "a.c").read_bytes(), RENAMED["a.c"], "a.c not put back after the failed write")
        write_fixed()
        result = rollback(root, project, journal_id)
        Assertion.eq((result.restored, result.skipped), (("a.c", "b.c"), ()), "group restored")
        write_fixed()
        manifest.pop("groups")
        manifest["schema_version"] = 1
        (project / "fix-journal" / journal_id / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")
        (root / "b.c").write_bytes(RENAMED["b.c"] + b"/* edited */\n")
        result = rollback(root, project, journal_id)
        Assertion.eq((result.restored, [path for path, _ in result.skipped]), (("a.c",), ["b.c"]), "version 1 manifest restores each file alone")


def JT_multi_file_interactive() -> None:
    """
        `check -i` asks a multi-file fix once, as one unit, with the other files; `y` applies it to every file, `n`
        changes nothing; the hunk of the question and of the UI session shows both files; the UI session keeps a
        result for the other file and recomputes the linked files together.

        Returns
        ----------
        None
            Nothing.
    """
    plan: ActivePlan = _plan(RenameEverywhere())
    asked: list[tuple[str, tuple[str, ...]]] = []

    def ask(fix: Fix, source: SourceFile, others: Any = None) -> str:
        asked.append((fix.path, tuple(others or ())))
        Assertion("--- a/b.c" in fix_hunk(fix, source, Style(False), others), "the question shows b.c")
        return ANSWER_YES

    accepted = fix_project_interactive(plan, dict(TWO_FILES), ask, options=UNSAFE_RUN)
    Assertion.eq(dict(accepted.outcome.contents), RENAMED, "an accepted multi-file fix")
    Assertion.eq(asked, [("a.c", ("b.c",))], "asked once, with the other file")
    declined = fix_project_interactive(plan, dict(TWO_FILES), lambda fix, source, others=None: ANSWER_NO, options=UNSAFE_RUN)
    Assertion.eq(dict(declined.outcome.contents), TWO_FILES, "a declined multi-file fix changed a file")
    safe: ActivePlan = _plan(RenameEverywhere("  old_name", " old_name"), pattern="[ ]{2}old_name", fix="safe")
    files = compute_fixes(safe, dict(SPACED), FixDecisions(default=FixDecision.ACCEPTED))
    Assertion.eq({path: item.fixed for path, item in files.items()}, {"a.c": b"int old_name;\n", "b.c": b"int get(void)\n{\n    return old_name;\n}\n"},
                 "the session applies both files")
    item = files["a.c"].items[0]
    Assertion.eq((item.fix.paths, item.hunk[0], "--- a/b.c" in item.hunk), (("a.c", "b.c"), "--- a/a.c", True), "the item shows both files")
    Assertion.eq(fix_lines(item.fix, build_project_context(dict(SPACED)).files["a.c"]), ("--- a/a.c", "+++ b/a.c", "@@ -1 +1 @@", "-int  old_name;", "+int old_name;"),
                 "hunk without the other file")
    session: FixSession = FixSession(safe, dict(SPACED), targets=("a.c", "b.c"))
    session.files = files
    Assertion.eq(session.linked(["a.c"]), {"a.c", "b.c"}, "a.c is linked to b.c")
    Assertion.eq(set(session.compute(["a.c"], FixDecisions(default=FixDecision.SKIPPED))), {"a.c", "b.c"}, "linked files recomputed together")


# ---------------------------------------------------------------------------
# Run
# ---------------------------------------------------------------------------

# Test group of the multi-file fixes (plan 28, C6).
JTT_JCCS_FIXERS_MultiFile: JarTest = JarTest()
JTT_JCCS_FIXERS_MultiFile.fetch()

if __name__ == "__main__":
    JTT_EXIT_CODE: int = JTT_JCCS_FIXERS_MultiFile.run()
    raise SystemExit(JTT_EXIT_CODE or suite_exit_code(JTT_JCCS_FIXERS_MultiFile))
