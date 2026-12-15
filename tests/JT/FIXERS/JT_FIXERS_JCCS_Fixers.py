import dataclasses
from pathlib import Path
from types import MappingProxyType
from typing import Any

from jarbin_toolkit_jartest import JarTest, Assertion

from jccs_api.testing import run_check, run_fix

from sources.configs.project import ProjectConfig
from sources.constants import BUILTIN_RULES_DIRECTORY, INTERNAL_FIXER_KINDS
from sources.fixers.names import VANILLA_FIXER_NAMES as FIX_KINDS
from sources.errors.config import RuleDefinitionError
from sources.rules.loader import load_rule_text
from sources.enums import FixApplicability
from sources.fixers.engine import FixOptions
from sources.fixers.conflicts import Resolution, apply_edits, conflicts, resolve_conflicts
from sources.analysis.source import Line
from sources.fixers.base import Fixer
from sources.fixers.model import Edit, Fix, FixContext
from sources.fixers.names import vanilla_fixer_names
from sources.registries.registry import Registry
from sources.rules.definition import RuleDefinition
from sources.rules.loader import RuleFileReader
from sources.diagnostics.model import Diagnostic, Location
from sources.enums import SeverityLevel
from sources.engine.plan import ActivePlan, build_plan
from sources.fixers.engine import FixOutcome, fix_project
from sources.fixers.interactive import fix_project_interactive
from sources.constants import ANSWER_YES
from sources.fixers.registry import FIXERS
from sources.fixers.text import expand_tabs, nearest_multiple
from sources.fixers.engine import collect_fixes, indent_styles
from sources.fixers.model import IndentStyle
from sources.fixers.verify import comment_layout_only, comments_only, stream_proof
from sources.analysis.source import build_source_file
from sources.analysis.unit import build_unit
from sources.engine.runner import run_plan
from sources.analysis.project import build_project_context
from sources.languages.c.frontend import CVerifier
from sources.rules.catalog import RuleCatalog
from tests.JT.helpers import suite_exit_code
from tests.JT.LANG.demo_addon.addon import ADDON as DEMO


# Catalog of the built-in rules, loaded once.
CATALOG: RuleCatalog = RuleCatalog.load()


def fix(rule: str, text: str, path: str = "a.c") -> str:
    """
        Fix one file with one rule and return the fixed text.

        Parameters
        ----------
        rule : str
            Rule ID (`<category>/<name>`).
        text : str
            Content of the file.
        path : str
            File name.

        Returns
        ----------
        str
            The fixed content.
    """
    return outcome(rule, text.encode("utf-8"), path).contents[path].decode("utf-8")


def outcome(rule: str, content: bytes, path: str = "a.c") -> FixOutcome:
    """
        Fix one file with one rule.

        Parameters
        ----------
        rule : str
            Rule ID.
        content : bytes
            Content of the file.
        path : str
            File name.

        Returns
        ----------
        FixOutcome
            The outcome.
    """
    plan: ActivePlan = build_plan(CATALOG, ProjectConfig(), only=(rule,))
    return fix_project(plan, {path: content})


def JT_fixers_registry() -> None:
    """
        Every fix kind the loader accepts has a fixer, and every fixer is declared.

        Returns
        ----------
        None
            Nothing.
    """
    Assertion.eq(set(FIXERS), set(FIX_KINDS), "FIX_KINDS and FIXERS differ")
    used: set[str] = {check.fix_kind for rule in CATALOG.rules.values() for check in rule.checks if check.fix_kind}
    Assertion.eq(used | INTERNAL_FIXER_KINDS, set(FIX_KINDS), "a fixer is not used by any rule")
    Assertion.eq(used & INTERNAL_FIXER_KINDS, set(), "a rule uses an internal fixer")
    path: Path = BUILTIN_RULES_DIRECTORY / "global_scope/trailing_spaces.ini"
    text: str = path.read_text(encoding="utf-8").replace("fix.kind = strip_trailing_whitespace", "fix.kind = strip_trailing_whitespaces")
    try:
        load_rule_text(text, "global_scope", "trailing_spaces", base_directory=path.parent)
    except RuleDefinitionError as error:
        Assertion("Did you mean 'strip_trailing_whitespace'?" in str(error), "no suggestion for an unknown fix.kind")
    else:
        Assertion(False, "unknown fix.kind accepted")


def JT_fixers_helpers() -> None:
    """
        Tab expansion and nearest indentation level.

        Returns
        ----------
        None
            Nothing.
    """
    Assertion.eq(expand_tabs("\t", 4), "    ", "tab not expanded")
    Assertion.eq(expand_tabs("  \t ", 4), "     ", "tab stop ignored")
    Assertion.eq(nearest_multiple(5, 4), 4, "5 not rounded down")
    Assertion.eq(nearest_multiple(6, 4), 8, "tie not rounded up")
    Assertion.eq(nearest_multiple(2, 4, low=8), 8, "low bound ignored")
    Assertion.eq(nearest_multiple(6, 4, high=4), 4, "high bound ignored")


def JT_fixers_file_layout() -> None:
    """
        C-G7, C-G8, C-A3 and C-G6 fixes (`backslash_end`: plan 28, V-10).

        Returns
        ----------
        None
            Nothing.
    """
    Assertion.eq(fix("jccs:epitech/global_scope/trailing_spaces", "int a; \t\nint b;\n"), "int a;\nint b;\n", "C-G7")
    Assertion.eq(fix("jccs:epitech/global_scope/leading_trailing_lines", "\n \n\nint a;\n\n\n\n"), "int a;\n\n", "C-G8")
    Assertion.eq(fix("jccs:epitech/advanced/line_break_at_end_of_file", "int a;"), "int a;\n", "C-A3")
    Assertion.eq(fix("jccs:epitech/global_scope/line_endings", "int a;\r\nint b;\rint c;\n"), "int a;\nint b;\nint c;\n", "C-G6")
    joined: str = fix("jccs:epitech/global_scope/line_endings", "#define A 1 + \\\n    2\n")
    Assertion.eq(joined, "#define A 1 + 2\n", "backslash ending not joined (V-10)")


def JT_fixers_indentation() -> None:
    """
        C-L2 (tabs, whole levels) and C-G3 fixes.

        Returns
        ----------
        None
            Nothing.
    """
    rule: str = "jccs:epitech/layout_inside_a_function_scope/indentation"
    Assertion.eq(fix(rule, "int f(void)\n{\n\treturn 0;\n}\n"), "int f(void)\n{\n    return 0;\n}\n", "tab not replaced")
    Assertion.eq(fix(rule, "int f(void)\n{\n      return 0;\n}\n"), "int f(void)\n{\n    return 0;\n}\n", "6 spaces not set to the expected level")
    directive: str = "#ifndef A\n#define A\n  #ifdef B\n#include <b.h>\n  #endif\n#endif\n"
    expected: str = "#ifndef A\n    #define A\n    #ifdef B\n        #include <b.h>\n    #endif\n#endif\n"
    Assertion.eq(fix("jccs:epitech/global_scope/indentation_of_preprocessor", directive, "a.h"), expected, "C-G3")


def JT_fixers_spacing() -> None:
    """
        C-L3 and C-V3 spacing fixes, and the cases that must be left alone.

        Returns
        ----------
        None
            Nothing.
    """
    rule: str = "jccs:epitech/layout_inside_a_function_scope/spaces"
    source: str = (
        "int f(int a, int b)\n{\n    int  c = a+b*2;\n\n    g (a , b);\n    c = sizeof (int);\n"
        "    for (c = 0;c < 2; c++)\n        c++ ;\n    if(a)\n        return(c);\n    return !a;\n}\n"
    )
    expected: str = (
        "int f(int a, int b)\n{\n    int c = a + b * 2;\n\n    g(a, b);\n    c = sizeof(int);\n"
        "    for (c = 0; c < 2; c++)\n        c++;\n    if (a)\n        return (c);\n    return !a;\n}\n"
    )
    Assertion.eq(fix(rule, source), expected, "C-L3")
    Assertion.eq(fix(rule, "int f(int a)\n{\n    return a\t+ 1;\n}\n"), "int f(int a)\n{\n    return a + 1;\n}\n", "tab separator")
    pointers: str = "int f(char* s, char const * t)\n{\n    return (int*)s == * t;\n}\n"
    Assertion.eq(fix("jccs:epitech/variables_and_types/pointers", pointers), "int f(char *s, char const *t)\n{\n    return (int *)s == *t;\n}\n", "C-V3")
    hostile: str = "int f(int y)\n{\n    return - -y;\n}\n"
    result: FixOutcome = outcome(rule, hostile.encode())
    Assertion(result.contents["a.c"].decode() == hostile, "'- -y' merged into '--y'")
    Assertion(any("more than whitespace" in item.reason for file in result.files for item in file.rejected), "token change not rejected")
    split: str = "int f(int a)\n{\n    return g(a,\n        a);\n}\n"
    Assertion.eq(fix(rule, split), split, "line break after a comma removed")


def JT_fixers_braces() -> None:
    """
        C-L4 fixes: function bodies, blocks, else, records; comments stop the fix.

        Returns
        ----------
        None
            Nothing.
    """
    rule: str = "jccs:epitech/layout_inside_a_function_scope/curly_brackets"
    source: str = (
        "struct s\n{\n    int a;\n};\n\nint f(int c) {\n    if (c)\n    {\n        return 1;\n    }\n"
        "    if (c) {\n        return 2;\n    }\n    else {\n        return 3;\n    }\n}\n"
    )
    expected: str = (
        "struct s {\n    int a;\n};\n\nint f(int c)\n{\n    if (c) {\n        return 1;\n    }\n"
        "    if (c) {\n        return 2;\n    } else {\n        return 3;\n    }\n}\n"
    )
    Assertion.eq(fix(rule, source), expected, "C-L4")
    inline: str = "int f(int c)\n{\n    if (c) { return 1; }\n    return 0;\n}\n"
    Assertion.eq(fix(rule, inline), "int f(int c)\n{\n    if (c) {\n        return 1;\n    }\n    return 0;\n}\n", "single-line block")
    block: str = "int f(int c)\n{\n    if (c) /* why */\n    {\n        return 1;\n    }\n    return 0;\n}\n"
    Assertion.eq(fix(rule, block), block.replace("/* why */\n    {", "/* why */ {"), "brace not joined after a block comment")
    line: str = "int f(int c)\n{\n    if (c) // why\n    {\n        return 1;\n    }\n    return 0;\n}\n"
    Assertion.eq(fix(rule, line), line, "brace moved into a line comment")


def JT_fixers_blank_lines() -> None:
    """
        C-G2 and C-L6 fixes.

        Returns
        ----------
        None
            Nothing.
    """
    functions: str = "int a(void)\n{\n    return 0;\n}\nint b(void)\n{\n    return 1;\n}\n\n\n/* doc */\nint c(void)\n{\n    return 2;\n}\n"
    expected: str = "int a(void)\n{\n    return 0;\n}\n\nint b(void)\n{\n    return 1;\n}\n\n/* doc */\nint c(void)\n{\n    return 2;\n}\n"
    Assertion.eq(fix("jccs:epitech/global_scope/separation_of_functions", functions), expected, "C-G2")
    body: str = "int f(int a)\n{\n    int b = a;\n    b++;\n\n    return b;\n}\n"
    Assertion.eq(fix("jccs:epitech/layout_inside_a_function_scope/blank_lines", body), "int f(int a)\n{\n    int b = a;\n\n    b++;\n    return b;\n}\n", "C-L6")


def JT_fixers_encoding() -> None:
    """
        Inserted line breaks follow the file, the BOM is kept, invalid UTF-8 files are never touched.

        Returns
        ----------
        None
            Nothing.
    """
    crlf: bytes = b"int a(void)\r\n{\r\n    return 0;\r\n}\r\nint b(void)\r\n{\r\n    return 1;\r\n}\r\n"
    fixed: bytes = outcome("jccs:epitech/global_scope/separation_of_functions", crlf).contents["a.c"]
    Assertion(b"}\r\n\r\nint b" in fixed and b"\n" not in fixed.replace(b"\r\n", b""), "inserted line break is not CRLF")
    bom: bytes = b"\xef\xbb\xbfint a; \n"
    Assertion.eq(outcome("jccs:epitech/global_scope/trailing_spaces", bom).contents["a.c"], b"\xef\xbb\xbfint a;\n", "BOM lost")
    invalid: bytes = b"int a; \n/* \xff */\n"
    result: FixOutcome = outcome("jccs:epitech/global_scope/trailing_spaces", invalid)
    Assertion(result.contents["a.c"] == invalid and not result.files, "invalid UTF-8 file fixed")


def JT_fixers_engine() -> None:
    """
        Passes reach a fixpoint, fixing twice changes nothing, and the remaining diagnostics are reported.

        Returns
        ----------
        None
            Nothing.
    """
    plan: ActivePlan = build_plan(CATALOG, ProjectConfig())
    source: bytes = (
        b"\n/*\n** EPITECH PROJECT, 2026\n** x\n** File description:\n** x\n*/\n\nint f(int a) {\n\tint  b = a+1;\n"
        b"    if(b)\n    {\n        b++ ;\n    }\n    return b; \n}\nint g(void)\n{\n    return 0;\n}"
    )
    first: FixOutcome = fix_project(plan, {"src/a.c": source})
    Assertion(first.converged and first.files and first.files[0].changed, "nothing fixed or no fixpoint")
    Assertion(not any(file.rejected for file in first.files), "a fix was rejected")
    Assertion(not [item for item in first.result.diagnostics if item.fix_kind and not item.review], "fixable findings remain")
    second: FixOutcome = fix_project(plan, dict(first.contents))
    Assertion(not any(file.changed for file in second.files), "fixing twice changed the file")


def JT_fixers_review_items() -> None:
    """
        A review item (heuristic check) whose check declares a fix is fixed like a finding, with its applicability:
        a safe one by `--fix`, an unsafe one only with `--unsafe-fixes`; the verification counts it.

        Returns
        ----------
        None
            Nothing.
    """
    for fix_value in ("safe", "unsafe"):
        text: str = (
            "[rule]\nschema = 5\nid = team/trailing\ntitle = T\nsummary = S.\nrationale = R.\nadvice = A.\napplies_to = c\n"
            "severity = minor\ndetection = heuristic\nstatus = preview\n\n"
            f"[check:trailing]\nkind = text_regex\npattern = [ \\t]+$\nfix = {fix_value}\nfix.kind = strip_trailing_whitespace\n"
        )
        rule = load_rule_text(text, "team", "trailing")
        plan: ActivePlan = build_plan(RuleCatalog([rule]), ProjectConfig(), only=(rule.id,))
        source: bytes = b"int a; \n"
        Assertion(all(item.review for item in fix_project(plan, {"a.c": source}).result.diagnostics), f"{fix_value}: not a review item")
        safe_only: FixOutcome = fix_project(plan, {"a.c": source})
        both: FixOutcome = fix_project(plan, {"a.c": source}, options=FixOptions(applicability=frozenset(FixApplicability) - {FixApplicability.NONE}))
        Assertion.eq(both.contents["a.c"], b"int a;\n", f"{fix_value}: review item not fixed")
        Assertion(not both.files[0].rejected and len(both.files[0].applied) == 1, f"{fix_value}: fix rejected")
        Assertion.eq(safe_only.contents["a.c"], b"int a;\n" if fix_value == "safe" else source, f"{fix_value}: wrong applicability")


def JT_fixers_conflicts() -> None:
    """
        Two different insertions at the same offset conflict (the later one waits for the next pass), identical
        edits merge, insertions at other offsets and disjoint ranges do not conflict.

        Returns
        ----------
        None
            Nothing.
    """
    Assertion(conflicts(Edit(4, 4, "/* a */"), Edit(4, 4, "/* b */")), "same-offset insertions do not conflict")
    Assertion(not conflicts(Edit(4, 4, "x"), Edit(4, 4, "x")), "identical insertions conflict")
    Assertion(not conflicts(Edit(4, 4, "x"), Edit(5, 5, "y")), "insertions at two offsets conflict")
    Assertion(conflicts(Edit(4, 4, "x"), Edit(2, 4, "")), "insertion at the edge of a range does not conflict")
    Assertion(not conflicts(Edit(0, 2, ""), Edit(3, 5, "")), "disjoint ranges conflict")
    diagnostic: Diagnostic = Diagnostic("jccs:r/a", None, "X", SeverityLevel.MINOR, "m", Location("a.c", 1, 1))
    first: Fix = Fix("a.c", "jccs:r/a", None, "k", "d", (Edit(0, 0, "A\n"),), FixApplicability.UNSAFE, diagnostic)
    second: Fix = Fix("a.c", "jccs:r/b", None, "k", "d", (Edit(0, 0, "B\n"),), FixApplicability.UNSAFE, diagnostic)
    same: Fix = Fix("a.c", "jccs:r/c", None, "k", "d", (Edit(0, 0, "A\n"),), FixApplicability.UNSAFE, diagnostic)
    resolution: Resolution = resolve_conflicts([second, same, first])
    Assertion.eq((resolution.kept, resolution.dropped), ((first, same), (second,)), "wrong resolution")
    Assertion.eq(apply_edits("x\n", resolution.edits), "A\nx\n", "wrong text")


def JT_fixers_mapped_header() -> None:
    """
        A `.h` file mapped to another language (`[files]`, `[jccs] languages`) keeps that language in the one-file
        project that verifies its fixes, so its fixes are applied instead of rejected.

        Returns
        ----------
        None
            Nothing.
    """
    config: str = "[jccs]\nlanguages = demo\n\n[files]\n*.h = demo:source\n"
    fixed: Any = run_fix({"a.h": "print   a\nprint b  \n"}, config, addons=(DEMO,), only=("demo:demo/layout/spaces",))
    Assertion.eq(fixed.files["a.h"], "print a\nprint b\n", "mapped header not fixed")
    Assertion.eq(sorted(fix.kind for fix in fixed.applied), ["squeeze_spaces", "strip_trailing_whitespace"], "applied")


class WrongSafeFixer(Fixer):
    """
        Deliberately wrong fixer of the mixed batch test: it removes the trailing whitespace of the line but also
        renames `a` to `b`, so it changes the program while its rule count decreases and no parse error appears.
        (Fixer)
    """

    kind = "test:wrong"
    languages = ("*",)
    description = "remove trailing whitespace and rename a variable"

    def propose(self, context: FixContext) -> tuple[Edit, ...]:
        """
            Compute the edits (see class description).

            Parameters
            ----------
            context : FixContext
                File, diagnostic and check parameters.

            Returns
            ----------
            tuple[Edit, ...]
                The edits.
        """
        line: Line | None = context.line(context.diagnostic.location.line)
        return (Edit(line.start, line.end, line.text.rstrip(" \t").replace("a", "b")),) if line is not None else ()


def _mixed_plan(kind: str) -> ActivePlan:
    """
        Plan of the mixed batch test: the unsafe C-G1 header rule and a custom safe trailing whitespace rule whose
        fixer is `kind` (`WrongSafeFixer` registered for the test, or the vanilla `strip_trailing_whitespace`).

        Parameters
        ----------
        kind : str
            `fix.kind` of the custom rule.

        Returns
        ----------
        ActivePlan
            The plan, with `WrongSafeFixer` among its fixers.
    """
    fixers: Registry[str] = vanilla_fixer_names()
    fixers.register("test", "wrong", "wrong", origin="addon:test")
    text: str = "[rule]\nschema = 4\nid = team/trailing\nseverity = minor\n[check:trailing]\nkind = text_regex\npattern = [ \\t]+$\nfix = safe\nfix.kind = " + kind + "\n"
    rule: RuleDefinition = RuleFileReader(Path("team/trailing.ini"), text, "team/trailing.ini", fixers=fixers.freeze()).read("team", "trailing", False)
    custom: ActivePlan = build_plan(RuleCatalog([rule]), ProjectConfig(), only=(rule.id,))
    header: ActivePlan = build_plan(CATALOG, ProjectConfig(), only=("jccs:epitech/global_scope/file_header",))
    return dataclasses.replace(header, rules=header.rules + custom.rules, fixers=MappingProxyType({"test:wrong": WrongSafeFixer()}))


def JT_fixers_mixed_batch() -> None:
    """
        In a batch that holds an unsafe fix, the safe fixes are still verified with `same_program` (plan 28, C1): a
        safe fix that changes the program is rejected and the unsafe fix of the batch is still applied; a correct
        safe fix is applied with it; an unsafe-only batch and a safe-only batch are unaffected.

        Returns
        ----------
        None
            Nothing.
    """
    both: FixOptions = FixOptions(applicability=frozenset({FixApplicability.SAFE, FixApplicability.UNSAFE}))
    source: bytes = b"int x;\nint a; \n"
    wrong: FixOutcome = fix_project(_mixed_plan("test:wrong"), {"a.c": source}, options=both)
    text: str = wrong.contents["a.c"].decode("utf-8")
    Assertion(text.startswith("/*\n** EPITECH PROJECT"), f"unsafe header not applied: {text!r}")
    Assertion(text.endswith("int x;\nint a; \n"), f"wrong safe fix applied: {text!r}")
    rejected: list[str] = [item.fix.kind for item in wrong.files[0].rejected]
    Assertion(rejected and set(rejected) == {"test:wrong"}, f"wrong safe fix not rejected: {rejected}")
    Assertion.eq([fix.kind for fix in wrong.files[0].applied], ["insert_epitech_header"], "applied fixes")
    right: FixOutcome = fix_project(_mixed_plan("strip_trailing_whitespace"), {"a.c": source}, options=both)
    Assertion(right.contents["a.c"].endswith(b"int x;\nint a;\n") and not right.files[0].rejected, "correct safe fix of a mixed batch rejected")
    Assertion.eq(sorted(fix.kind for fix in right.files[0].applied), ["insert_epitech_header", "strip_trailing_whitespace"], "mixed batch")
    header: FixOutcome = fix_project(build_plan(CATALOG, ProjectConfig(), only=("jccs:epitech/global_scope/file_header",)), {"a.c": source}, options=both)
    Assertion(header.contents["a.c"].endswith(source) and not header.files[0].rejected, "unsafe-only batch changed")
    Assertion.eq([fix.kind for fix in header.files[0].applied], ["insert_epitech_header"], "unsafe-only batch")
    safe_only: FixOutcome = fix_project(_mixed_plan("test:wrong"), {"a.c": source})
    Assertion.eq(safe_only.contents["a.c"], source, "safe-only batch: wrong fix applied")
    Assertion(safe_only.files[0].rejected, "safe-only batch: wrong fix not rejected")
    again: FixOutcome = fix_project(_mixed_plan("test:wrong"), dict(wrong.contents), options=both)
    Assertion.eq(again.contents["a.c"], wrong.contents["a.c"], "fixing twice changed the file")


def _unit(text: str) -> Any:
    """
        C unit of a text (file `a.c`).

        Parameters
        ----------
        text : str
            Content.

        Returns
        ----------
        Any
            The CUnit.
    """
    return build_unit(build_source_file("a.c", text.encode("utf-8")))


def JT_fixers_stream_proofs() -> None:
    """
        The named stream proofs (plan 28, C2): `comment_layout_only` accepts a new indentation of the lines of a comment
        after the first and nothing else, an unknown proof name fails, and `CVerifier.same_program` accepts the proofs
        of a "safe with proof" fix only when they are named.

        Returns
        ----------
        None
            Nothing.
    """
    tab: str = "/*\n\t * body\n */\nint x;\n"
    spaces: str = "/*\n     * body\n */\nint x;\n"
    Assertion(comment_layout_only(tab, spaces), "comment indentation refused")
    Assertion(not comment_layout_only("/*\n * a\n */\n", "/*\n * b\n */\n"), "comment text change accepted")
    Assertion(not comment_layout_only("/* a  b */\n", "/* a b */\n"), "space inside a comment line accepted")
    Assertion(not comment_layout_only("char *s = \"a\\\n\tb\";\n", "char *s = \"a\\\n    b\";\n"), "string continuation accepted")
    Assertion(not stream_proof("int a;\n", "int a;\n", ("no_such_proof",)), "unknown proof accepted")
    Assertion(comments_only("int a;\n", "/* A. */\nint a;\n") and not comments_only("int a;\n", "int b;\n"), "comments_only")
    verifier: CVerifier = CVerifier()
    Assertion(verifier.same_program(_unit(tab), _unit(spaces)) is not None, "comment indentation accepted without proof")
    Assertion.eq(verifier.same_program(_unit(tab), _unit(spaces), proofs=("comment_layout_only",)), None, "comment_layout_only proof refused")
    Assertion(verifier.same_program(_unit(tab), _unit(spaces), proofs=("no_such_proof",)) is not None, "unknown proof accepted by the verifier")
    Assertion(verifier.same_program(_unit("int a;\n"), _unit("int b;\n"), proofs=("comment_layout_only",)) is not None, "token change accepted")


def JT_fixers_comment_indentation() -> None:
    """
        V-55: `indent_with_spaces` fixes a tab in the body of a block comment (`comment_layout_only`), never one in
        the continuation line of a string; fixing twice changes nothing.

        Returns
        ----------
        None
            Nothing.
    """
    rule: str = "jccs:epitech/layout_inside_a_function_scope/indentation"
    comment: str = "/*\n\t * body\n */\nint f(void)\n{\n\treturn 0;\n}\n"
    fixed: str = fix(rule, comment)
    Assertion.eq(fixed, "/*\n     * body\n */\nint f(void)\n{\n    return 0;\n}\n", "comment line not fixed")
    Assertion.eq(fix(rule, fixed), fixed, "fixing twice changed the file")
    string: str = "int f(void)\n{\n    char *s = \"ab\\\n\tcd\";\n\n    return s[0];\n}\n"
    Assertion.eq(fix(rule, string), string, "string continuation re-indented")


def JT_fixers_indent_style() -> None:
    """
        C8: the indentation style of each ruleset comes from its indentation rule (Epitech 4 spaces, Linux one tab of
        8, GNU 2 spaces with one brace level, 4 spaces without a rule); `IndentStyle` and `FixContext.insert_line`
        build the whitespace of a level. V-56: with `indent_unit = 3`, `indent_with_spaces` and `place_braces` indent
        by 3 spaces.

        Returns
        ----------
        None
            Nothing.
    """
    styles: dict[str, IndentStyle] = {}
    for ruleset in ("epitech", "linux", "gnu"):
        config: ProjectConfig = dataclasses.replace(ProjectConfig(), rulesets=MappingProxyType({"c": ruleset}))
        styles[ruleset] = indent_styles(build_plan(CATALOG, config)).get("c", IndentStyle())
    Assertion.eq(styles["epitech"], IndentStyle(4, False, 4, 0), "epitech style")
    Assertion.eq(styles["linux"], IndentStyle(8, True, 8, 0), "linux style")
    Assertion.eq(styles["gnu"], IndentStyle(2, False, 2, 1), "gnu style")
    Assertion.eq(indent_styles(build_plan(CATALOG, ProjectConfig(), only=("jccs:epitech/global_scope/trailing_spaces",))), {}, "style without an indentation rule")
    gnu: IndentStyle = styles["gnu"]
    Assertion.eq((gnu.step, gnu.brace("  "), gnu.body("  ")), ("  ", "    ", "      "), "gnu levels")
    Assertion.eq((styles["linux"].indentation(2), styles["linux"].width("\t  ")), ("\t\t", 10), "linux levels")
    diagnostic: Diagnostic = Diagnostic("jccs:r/a", None, "X", SeverityLevel.MINOR, "m", Location("a.c", 2, 1))
    context: FixContext = FixContext(build_source_file("a.c", b"{\r\n}\r\n"), None, diagnostic, indent=styles["linux"])
    Assertion.eq(context.insert_line(2, "x++;", 1), Edit(3, 3, "\tx++;\r\n"), "insert before")
    Assertion.eq(context.insert_line(1, "x++;", 1, after=True), Edit(3, 3, "\tx++;\r\n"), "insert after")
    Assertion.eq(context.insert_line(9, "x++;", 1), None, "missing line")
    config: str = "[rule:C-L2]\nindent_unit = 3\n"
    tabs: Any = run_fix({"a.c": "int f(int a)\n{\n\treturn a;\n}\n"}, config, only=("C-L2",))
    Assertion.eq(tabs.files["a.c"], "int f(int a)\n{\n   return a;\n}\n", "tab not expanded to the unit")
    braces: Any = run_fix({"a.c": "int g(int a)\n{\n   if (a) { return 1; }\n   return a;\n}\n"}, config, only=("C-L2", "C-L4"))
    Assertion.eq(braces.files["a.c"], "int g(int a)\n{\n   if (a) {\n      return 1;\n   }\n   return a;\n}\n", "body not indented by the unit")


class ChainFixer(Fixer):
    """
        Fixer of the chained fix test: `a=` becomes `a =` and the line gets a trailing space, a finding of C-G7 that
        the C-G7 fix clears in the next pass.
        (Fixer)
    """

    kind = "test:chain"
    languages = ("*",)
    description = "space before = and a trailing space"

    def propose(self, context: FixContext) -> tuple[Edit, ...]:
        """
            Compute the edits (see class description).

            Parameters
            ----------
            context : FixContext
                File, diagnostic and check parameters.

            Returns
            ----------
            tuple[Edit, ...]
                The edits.
        """
        line: Line | None = context.line(context.diagnostic.location.line)
        if line is None or "a=" not in line.text:
            return ()
        offset: int = line.start + line.text.index("a=") + 1
        return Edit(offset, offset, " "), Edit(line.end, line.end, " ")


class FallbackFixer(Fixer):
    """
        Fixer of the fallback test: no safe edit; its unsafe fallback (`fallback`) removes the trailing whitespace and
        renames `a` to `b`, proven by `fallback_proof` when the `proven` attribute is set.
        (Fixer)

        Attributes
        ----------
        proven : bool
            Answer of `fallback_proof`.
    """

    kind = "test:fallback"
    languages = ("*",)
    description = "unsafe fallback"

    def __init__(self, proven: bool) -> None:
        """
            Build the fixer.

            Parameters
            ----------
            proven : bool
                Answer of `fallback_proof`.

            Returns
            ----------
            None
                Nothing.
        """
        self.proven: bool = proven

    def propose(self, context: FixContext) -> tuple[Edit, ...]:
        """
            No safe edit.

            Parameters
            ----------
            context : FixContext
                File, diagnostic and check parameters.

            Returns
            ----------
            tuple[Edit, ...]
                No edit.
        """
        return ()

    def fallback(self, context: FixContext) -> tuple[Edit, ...]:
        """
            The unsafe edit (see class description).

            Parameters
            ----------
            context : FixContext
                File, diagnostic and check parameters.

            Returns
            ----------
            tuple[Edit, ...]
                The edits.
        """
        line: Line | None = context.line(context.diagnostic.location.line)
        return (Edit(line.start, line.end, line.text.rstrip(" \t").replace("a", "b")),) if line is not None else ()

    def fallback_proof(self, context: FixContext, after: str) -> bool:
        """
            The proof of the test.

            Parameters
            ----------
            context : FixContext
                File, diagnostic and check parameters.
            after : str
                Fixed text.

            Returns
            ----------
            bool
                `proven`.
        """
        return self.proven


class CodeChangingTemplate(Fixer):
    """
        Fixer of the proof hook test: declares the `comments_only` proof but inserts code after its comment at the
        start of the line when the line holds `code`, only the comment otherwise.
        (Fixer)
    """

    kind = "test:template"
    languages = ("*",)
    description = "insert a comment"
    proofs = ("comments_only",)

    def propose(self, context: FixContext) -> tuple[Edit, ...]:
        """
            Compute the edits (see class description).

            Parameters
            ----------
            context : FixContext
                File, diagnostic and check parameters.

            Returns
            ----------
            tuple[Edit, ...]
                The edits.
        """
        line: Line | None = context.line(context.diagnostic.location.line)
        if line is None:
            return ()
        return (Edit(line.start, line.start, "/* Z. */ char z; " if "code" in line.text else "/* Z. */ "),)


def _custom_plan(kind: str, fix_value: str, pattern: str, fixer: Fixer, *rules: str) -> ActivePlan:
    """
        Plan made of one custom rule (`team/custom`, `text_regex` on `pattern`, fixed by `fixer` as `kind`) and some
        built-in rules.

        Parameters
        ----------
        kind : str
            `fix.kind` of the custom rule.
        fix_value : str
            `safe` or `unsafe`.
        pattern : str
            Regular expression of the check.
        fixer : Fixer
            The fixer registered under `kind`.
        *rules : str
            Built-in rules added to the plan.

        Returns
        ----------
        ActivePlan
            The plan.
    """
    fixers: Registry[str] = vanilla_fixer_names()
    fixers.register("test", kind.split(":")[1], kind.split(":")[1], origin="addon:test")
    text: str = f"[rule]\nschema = 4\nid = team/custom\nseverity = minor\n[check:custom]\nkind = text_regex\npattern = {pattern}\nfix = {fix_value}\nfix.kind = {kind}\n"
    rule: RuleDefinition = RuleFileReader(Path("team/custom.ini"), text, "team/custom.ini", fixers=fixers.freeze()).read("team", "custom", False)
    custom: ActivePlan = build_plan(RuleCatalog([rule]), ProjectConfig(), only=(rule.id,))
    builtin: ActivePlan = build_plan(CATALOG, ProjectConfig(), only=rules) if rules else custom
    return dataclasses.replace(builtin, rules=(builtin.rules if rules else ()) + custom.rules, fixers=MappingProxyType({kind: fixer}))


def JT_fixers_regression_check() -> None:
    """
        C3 and V-61: a fix that creates a finding of another rule that no fix of the run clears is rejected (a blank
        line pushing a body past the 20 lines of C-F4); one body line less, it is applied. A new finding that a fix of
        the run clears is accepted and fixed in the next pass (chained fixes), but not when that fix is unsafe and the
        run is safe only.

        Returns
        ----------
        None
            Nothing.
    """
    long_body: str = "int f(void)\n{\n    int a = 0;\n" + "    a++;\n" * 19 + "}\n"
    plan: ActivePlan = build_plan(CATALOG, ProjectConfig(), only=("C-L6", "C-F4"))
    refused: FixOutcome = fix_project(plan, {"a.c": long_body.encode()})
    Assertion.eq(refused.contents["a.c"], long_body.encode(), "C-L6 fix pushed the body past C-F4")
    reasons: list[str] = [item.reason for file in refused.files for item in file.rejected]
    Assertion(reasons and "number_of_lines gets a new finding" in reasons[0], f"wrong rejection: {reasons}")
    short_body: str = long_body.replace("    a++;\n", "", 1)
    Assertion.eq(fix_project(plan, {"a.c": short_body.encode()}).contents["a.c"].decode(), short_body.replace("= 0;\n", "= 0;\n\n"), "C-L6 fix refused within the budget")
    chain: ActivePlan = _custom_plan("test:chain", "safe", "a=", ChainFixer(), "C-G7")
    chained: FixOutcome = fix_project(chain, {"a.c": b"int a=1;\n"})
    Assertion.eq(chained.contents["a.c"], b"int a =1;\n", "chained fix not applied")
    Assertion.eq(sorted(fix.kind for fix in chained.files[0].applied), ["strip_trailing_whitespace", "test:chain"], "chain")
    Assertion.eq(fix_project(chain, dict(chained.contents)).contents["a.c"], chained.contents["a.c"], "fixing twice changed the file")
    unsafe_tail: ActivePlan = _custom_plan("test:chain", "safe", "a=", ChainFixer())
    trailing: str = "[rule]\nschema = 4\nid = team/tail\nseverity = minor\n[check:tail]\nkind = text_regex\npattern = [ \\t]+$\nfix = unsafe\nfix.kind = strip_trailing_whitespace\n"
    tail: RuleDefinition = RuleFileReader(Path("team/tail.ini"), trailing, "team/tail.ini").read("team", "tail", False)
    unsafe_tail = dataclasses.replace(unsafe_tail, rules=unsafe_tail.rules + build_plan(RuleCatalog([tail]), ProjectConfig(), only=(tail.id,)).rules)
    Assertion.eq(fix_project(unsafe_tail, {"a.c": b"int a=1;\n"}).contents["a.c"], b"int a=1;\n", "chain through an unsafe fix applied by a safe run")
    both: FixOptions = FixOptions(applicability=frozenset({FixApplicability.SAFE, FixApplicability.UNSAFE}))
    Assertion.eq(fix_project(unsafe_tail, {"a.c": b"int a=1;\n"}, options=both).contents["a.c"], b"int a =1;\n", "chain through an unsafe fix refused")


def JT_fixers_fallback() -> None:
    """
        C4: a fixer of a safe check without a safe edit may give an unsafe fallback, applied only with
        `--unsafe-fixes`, as an unsafe fix, and only when `fallback_proof` holds.

        Returns
        ----------
        None
            Nothing.
    """
    both: FixOptions = FixOptions(applicability=frozenset({FixApplicability.SAFE, FixApplicability.UNSAFE}))
    source: bytes = b"int a; \n"
    plan: ActivePlan = _custom_plan("test:fallback", "safe", "[ \\t]+$", FallbackFixer(True))
    Assertion.eq(fix_project(plan, {"a.c": source}).contents["a.c"], source, "fallback applied without --unsafe-fixes")
    unsafe: FixOutcome = fix_project(plan, {"a.c": source}, options=both)
    Assertion.eq(unsafe.contents["a.c"], b"int b;\n", "fallback not applied")
    Assertion.eq([fix.applicability for fix in unsafe.files[0].applied], [FixApplicability.UNSAFE], "fallback applicability")
    diagnostics: Any = run_plan(plan, build_project_context({"a.c": source}), None).diagnostics
    Assertion.eq([item.fix for item in diagnostics], [FixApplicability.SAFE], "the check stays safe")
    unproven: ActivePlan = _custom_plan("test:fallback", "safe", "[ \\t]+$", FallbackFixer(False))
    Assertion.eq(collect_fixes(unproven, build_project_context({"a.c": source}), run_plan(unproven, build_project_context({"a.c": source}), None).diagnostics, both), [], "unproven fallback proposed")


def JT_fixers_proof_hook() -> None:
    """
        C2: a fixer that declares a proof gets each fix checked alone before it is proposed: an unsafe template that
        would change code proposes nothing, one that adds a comment only is applied.

        Returns
        ----------
        None
            Nothing.
    """
    both: FixOptions = FixOptions(applicability=frozenset({FixApplicability.SAFE, FixApplicability.UNSAFE}))
    plan: ActivePlan = _custom_plan("test:template", "unsafe", "^int", CodeChangingTemplate())
    code: bytes = b"int code;\n"
    Assertion.eq(fix_project(plan, {"a.c": code}, options=both).contents["a.c"], code, "code change proposed")
    project: Any = build_project_context({"a.c": code})
    Assertion.eq(collect_fixes(plan, project, run_plan(plan, project, None).diagnostics, both), [], "unproven fix collected")
    comment: FixOutcome = fix_project(plan, {"a.c": b"int x;\n"}, options=both)
    Assertion.eq(comment.contents["a.c"], b"/* Z. */ int x;\n", "comment-only fix not applied")
    Assertion.eq([fix.proofs for fix in comment.files[0].applied][:1], [("comments_only",)], "proofs of the fix")


def ruleset_fix(ruleset: str, text: str, *rules: str) -> Any:
    """
        `jccs check --fix` of one C file `a.c` with a ruleset, restricted to some rules.

        Parameters
        ----------
        ruleset : str
            Ruleset of C (`epitech`, `gnu`, `linux`).
        text : str
            Content of the file.
        *rules : str
            Rules kept (codes or IDs; the indentation rule gives the indentation style).

        Returns
        ----------
        Any
            The `FixResult`.
    """
    return run_fix({"a.c": text}, f"[rulesets]\nc = {ruleset}\n", only=rules)


def fixed_once(ruleset: str, text: str, *rules: str) -> str:
    """
        Fixed text of `a.c`, checked to be a fixpoint: fixing it again changes nothing and applies no fix.

        Parameters
        ----------
        ruleset : str
            Ruleset of C.
        text : str
            Content of the file.
        *rules : str
            Rules kept.

        Returns
        ----------
        str
            The fixed text.
    """
    first: str = ruleset_fix(ruleset, text, *rules).files["a.c"]
    again: Any = ruleset_fix(ruleset, first, *rules)
    Assertion.eq((again.files["a.c"], again.applied), (first, ()), f"fixing {ruleset} twice changed the file")
    return first


def left_alone(ruleset: str, text: str, *rules: str) -> list[str]:
    """
        Check that a fix leaves a file unchanged, and give the checks whose fixable findings remain.

        Parameters
        ----------
        ruleset : str
            Ruleset of C.
        text : str
            Content of the file.
        *rules : str
            Rules kept.

        Returns
        ----------
        list[str]
            `<line>:<check>` of the remaining diagnostics that declare a fix.
    """
    result: Any = ruleset_fix(ruleset, text, *rules)
    Assertion.eq(result.files["a.c"], text, f"{ruleset}: a refused case was changed")
    return [f"{item.location.line}:{item.check_id}" for item in result.diagnostics if item.fix_kind]


def JT_fixers_split_statements() -> None:
    """
        V-01 `split_statements` (C-L1, CLINUX-L2): a second statement and the statement of a control header (or of
        `else`) go to their own line at the ruleset indentation; a comment between, a case or goto label, a one-line
        block, a directive and a function pushed past C-F4 are left alone.

        Returns
        ----------
        None
            Nothing.
    """
    body: str = "int f(int a)\n{\n%s    return a;\n}\n"
    source: str = body % "    a++; a--; a++;\n    if (a) return (a);\n    if (a) a++; else a--;\n"
    expected: str = body % "    a++;\n    a--;\n    a++;\n    if (a)\n        return (a);\n    if (a)\n        a++;\n    else\n        a--;\n"
    Assertion.eq(fixed_once("epitech", source, "C-L1", "C-L2"), expected, "epitech")
    linux: str = "int f(int a)\n{\n\tif (a &&\n\t    a > 2) do_this();\n\ta = 1; a++;\n\treturn a;\n}\n"
    Assertion.eq(fixed_once("linux", linux, "CLINUX-L2", "CLINUX-L1"), "int f(int a)\n{\n\tif (a &&\n\t    a > 2)\n\t\tdo_this();\n\ta = 1;\n\ta++;\n\treturn a;\n}\n", "linux")
    refused: dict[str, str] = {
        "case label": "    switch (a) {\n    case 1: a++; break;\n    }\n",
        "comment between": "    a++; /* c */ a--;\n",
        "comment in the header": "    if (a) /* c */ a++;\n",
        "one-line block": "    if (a) { a++; a--; }\n",
        "goto label": "out: a++; a--;\n",
    }
    for name, part in refused.items():
        Assertion(left_alone("epitech", body % part, "C-L1"), f"{name}: no finding left")
    left_alone("epitech", "#define X a++; a--;\nint f(int a)\n{\n    a++; X\n    return a;\n}\n", "C-L1")
    long_body: str = "int f(void)\n{\n    int a = 0;\n\n" + "    a++;\n" * 17 + "    a++; a--;\n}\n"
    plan: ActivePlan = build_plan(CATALOG, ProjectConfig(), only=("C-L1", "C-F4"))
    refused_long: FixOutcome = fix_project(plan, {"a.c": long_body.encode()})
    Assertion.eq(refused_long.contents["a.c"], long_body.encode(), "split pushed the body past C-F4")
    reasons: list[str] = [item.reason for file in refused_long.files for item in file.rejected]
    Assertion(reasons and "number_of_lines gets a new finding" in reasons[0], f"wrong rejection: {reasons}")


def JT_fixers_reindent_line() -> None:
    """
        V-02 `reindent_line` (C-L2, CGNU-L2, CLINUX-L1 `level`, heuristic checks): a review item fix that sets a line
        to its expected level (spaces of `unit` with GNU brace levels, or tabs); a line accepted at several levels, a
        continuation line and a goto label are left alone.

        Returns
        ----------
        None
            Nothing.
    """
    epitech: str = "int f(int b)\n{\n        int c = b;\n\n    if (b)\n    b++;\n    return c;\n}\n"
    result: Any = ruleset_fix("epitech", epitech, "C-L2")
    Assertion(any(item.check_id == "level" and item.review for item in run_check({"a.c": epitech}, only=("C-L2",)).diagnostics), "level is not a review item")
    Assertion.eq(result.files["a.c"], "int f(int b)\n{\n    int c = b;\n\n    if (b)\n        b++;\n    return c;\n}\n", "epitech")
    Assertion.eq({fix.kind for fix in result.applied}, {"reindent_line"}, "fixer")
    gnu: str = "/* F.  */\nint\nf (int a)\n{\n   int b;\n\n  if (a)\n      {\n        a++;\n  }\n  return a;\n}\n"
    Assertion.eq(fixed_once("gnu", gnu, "CGNU-L2"), "/* F.  */\nint\nf (int a)\n{\n  int b;\n\n  if (a)\n    {\n      a++;\n    }\n  return a;\n}\n", "gnu")
    linux: str = "int f(int a)\n{\n\t do_this();\n\tif (a)\n\t\t\tgoto out;\n  out:\n\treturn a;\n}\n"
    Assertion.eq(fixed_once("linux", linux, "CLINUX-L1"), "int f(int a)\n{\n\tdo_this();\n\tif (a)\n\t\tgoto out;\n  out:\n\treturn a;\n}\n", "linux")
    switch: str = "int f(int a)\n{\n    switch (a) {\n            case 1:\n        break;\n    }\n    if (a\n    && a)\n        a++;\n    return a;\n}\n"
    Assertion.eq(left_alone("epitech", switch, "C-L2"), ["4:level", "8:level"], "range or continuation line changed")


def JT_fixers_indent_with_tabs() -> None:
    """
        V-03 `indent_with_tabs` (CLINUX-L1 `spaces`): leading whitespace becomes tabs then fewer than 8 spaces of the
        same width (a space before a tab removed, 8 spaces a tab); a continuation line aligned on an open parenthesis
        is left alone.

        Returns
        ----------
        None
            Nothing.
    """
    source: str = "int f(int a)\n{\n \tint b = a;\n        b++;\n\treturn foo(b,\n\t           a);\n}\n"
    result: Any = ruleset_fix("linux", source, "CLINUX-L1")
    Assertion.eq(result.files["a.c"], source.replace(" \tint", "\tint").replace("        b++", "\tb++"), "tabs")
    Assertion.eq([(item.location.line, item.check_id) for item in result.diagnostics if item.fix_kind], [(6, "spaces")], "aligned line changed")
    Assertion.eq(ruleset_fix("linux", result.files["a.c"], "CLINUX-L1").applied, (), "not idempotent")


def JT_fixers_close_token_gap() -> None:
    """
        V-04 `close_token_gap` (CLINUX-L4 `token_gap` checks): the space inside parentheses and around member operators
        is removed; line breaks, comments and directives are left alone.

        Returns
        ----------
        None
            Nothing.
    """
    source: str = "int f(int *a)\n{\n\treturn g( a[0],\n\t\t a[1] ) + s . x + p -> y + h(/* c */ a[2] ) + k(\n\t\ta[3]);\n}\n"
    expected: str = "int f(int *a)\n{\n\treturn g(a[0],\n\t\t a[1]) + s.x + p->y + h(/* c */ a[2]) + k(\n\t\ta[3]);\n}\n"
    Assertion.eq(fixed_once("linux", source, "CLINUX-L4"), expected, "gaps")
    left_alone("linux", "#define G( x ) ( x )\nint f(int a)\n{\n\treturn g( /* c */ a);\n}\n", "CLINUX-L4")


def JT_fixers_place_braces_rulesets() -> None:
    """
        V-05 `place_braces` on GNU (`open_line = own`, `cuddle = false`, brackets one level in) and Linux (tabs, `case`
        labels at the level of the switch); a comment between a bracket and its `else` refuses the whole fix.

        Returns
        ----------
        None
            Nothing.
    """
    gnu: str = (
        "/* S.  */\nstruct foo { int a;\n  int b; };\n\n/* F.  */\nint\nf (int a)\n{\n  if (a) {\n    a++;\n  } else if (a > 2) {\n    a--;\n  } else\n"
        "    a = 0;\n  do {\n    a--;\n  } while (a);\n  switch (a) {\n    case 1:\n      return 1;\n  }\n  return a;\n}\n"
    )
    expected: str = (
        "/* S.  */\nstruct foo\n{\n  int a;\n  int b;\n};\n\n/* F.  */\nint\nf (int a)\n{\n  if (a)\n    {\n      a++;\n    }\n  else if (a > 2)\n    {\n"
        "      a--;\n    }\n  else\n    a = 0;\n  do\n    {\n      a--;\n    }\n  while (a);\n  switch (a)\n    {\n    case 1:\n      return 1;\n    }\n"
        "  return a;\n}\n"
    )
    Assertion.eq(fixed_once("gnu", gnu, "CGNU-L3", "CGNU-L2"), expected, "gnu")
    linux: str = "int f(int x) {\n\tif (x == 1)\n\t{\n\t\tdo_this();\n\t}\n\telse {\n\t\totherwise(); }\n\tswitch (x) { case 1:\n\t\treturn 1;\n\t}\n\treturn x;\n}\n"
    expected = "int f(int x)\n{\n\tif (x == 1) {\n\t\tdo_this();\n\t} else {\n\t\totherwise();\n\t}\n\tswitch (x) {\n\tcase 1:\n\t\treturn 1;\n\t}\n\treturn x;\n}\n"
    Assertion.eq(fixed_once("linux", linux, "CLINUX-L3", "CLINUX-L1"), expected, "linux")
    Assertion.eq(left_alone("linux", "int f(int x)\n{\n\tif (x) {\n\t\tx++;\n\t} /* c */\n\telse {\n\t\tx--;\n\t}\n\treturn x;\n}\n", "CLINUX-L3"), ["5:closing"], "linux comment")
    Assertion.eq(left_alone("epitech", "int f(int a)\n{\n    if (a) {\n        a++; } // c\n    else\n        a--;\n    return a;\n}\n", "C-L4"), ["4:closing"], "partial fix")


def JT_fixers_column_one() -> None:
    """
        V-06 `column_one` (CGNU-F2, CGNU-V2, CGNU-L1): the function name and brace and the brackets of a file-scope
        record go to column one, an opener in column one inside a body is indented; a nested declarator and a comment
        before the name are left alone.

        Returns
        ----------
        None
            Nothing.
    """
    functions: str = "/* C.  */\nstatic char *concat (char *s1, char *s2) {\n  return s1;\n}\n\n/* G.  */\nint\n  get_one (void)\n  {\n  return 1;\n}\n"
    expected: str = "/* C.  */\nstatic char *\nconcat (char *s1, char *s2)\n{\n  return s1;\n}\n\n/* G.  */\nint\nget_one (void)\n{\n  return 1;\n}\n"
    Assertion.eq(fixed_once("gnu", functions, "CGNU-F2", "CGNU-L2"), expected, "functions")
    records: str = "/* S.  */\ntypedef struct foo {\n  int a, b;\n  } foo_t;\n"
    Assertion.eq(fixed_once("gnu", records, "CGNU-V2", "CGNU-L2"), "/* S.  */\ntypedef struct foo\n{\n  int a, b;\n} foo_t;\n", "records")
    opener: str = "/* S.  */\nint\nsum (int x, int y)\n{\n  int total = x\n(+ y);\n  if (total)\n{\n      total++;\n    }\n  return total;\n}\n"
    Assertion.eq(fixed_once("gnu", opener, "CGNU-L1", "CGNU-L2"), opener.replace("\n(+", "\n    (+").replace("\n{\n      total", "\n    {\n      total"), "openers")
    Assertion.eq(left_alone("gnu", "/* K.  */\nint (*getf (void)) (int)\n{\n  return 0;\n}\n", "CGNU-F2"), ["2:name_column"], "nested declarator")
    Assertion.eq(left_alone("gnu", "/* K.  */\nint /* x */ f (int a)\n{\n  return a;\n}\n", "CGNU-F2"), ["2:name_column"], "comment before the name")


def JT_fixers_interactive_options() -> None:
    """
        C3 in `--fix --interactive` and the fix session: `fix_file` gets the options of the run, so a new finding that
        only an unsafe fix clears is no regression with `--unsafe-fixes`, and is one without.

        Returns
        ----------
        None
            Nothing.
    """
    plan: ActivePlan = _custom_plan("test:chain", "safe", "a=", ChainFixer())
    trailing: str = "[rule]\nschema = 4\nid = team/tail\nseverity = minor\n[check:tail]\nkind = text_regex\npattern = [ \\t]+$\nfix = unsafe\nfix.kind = strip_trailing_whitespace\n"
    tail: RuleDefinition = RuleFileReader(Path("team/tail.ini"), trailing, "team/tail.ini").read("team", "tail", False)
    plan = dataclasses.replace(plan, rules=plan.rules + build_plan(RuleCatalog([tail]), ProjectConfig(), only=(tail.id,)).rules)
    both: FixOptions = FixOptions(applicability=frozenset({FixApplicability.SAFE, FixApplicability.UNSAFE}))
    accepted: Any = fix_project_interactive(plan, {"a.c": b"int a=1;\n"}, lambda fix, source: ANSWER_YES, options=both)
    Assertion.eq(accepted.outcome.contents["a.c"], b"int a =1;\n", "unsafe chain refused with --unsafe-fixes")
    refused: Any = fix_project_interactive(plan, {"a.c": b"int a=1;\n"}, lambda fix, source: ANSWER_YES)
    Assertion.eq(refused.outcome.contents["a.c"], b"int a=1;\n", "unsafe chain applied by a safe run")


# ---------------------------------------------------------------------------
# Run
# ---------------------------------------------------------------------------

# Test group of the fixers (sources/fixers/).
JTT_JCCS_FIXERS_Fixers: JarTest = JarTest()
JTT_JCCS_FIXERS_Fixers.fetch()

if __name__ == "__main__":
    JTT_EXIT_CODE: int = JTT_JCCS_FIXERS_Fixers.run()
    raise SystemExit(JTT_EXIT_CODE or suite_exit_code(JTT_JCCS_FIXERS_Fixers))
