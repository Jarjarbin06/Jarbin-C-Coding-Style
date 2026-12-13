import dataclasses
from collections.abc import Mapping
from typing import Any

from jarbin_toolkit_jartest import JarTest, Assertion

from sources.analysis.project import ProjectContext, build_project_context
from sources.analysis.source import SourceFile, build_source_file
from sources.analysis.unit import CUnit, build_unit
from sources.configs.project import ProjectConfig
from sources.constants import GLOB_STRENGTH
from sources.engine.plan import ActivePlan, build_plan
from sources.engine.runner import run_plan
from sources.enums import FixApplicability
from sources.fixers.engine import FixOptions, collect_fixes, fix_file, fix_project
from sources.fixers.model import Fix
from sources.fixers.verify import syntax_health, whitespace_only
from sources.languages.c.frontend import CFrontend, CVerifier
from sources.languages.frontend import Health, LanguageFrontend, TextUnit, TokenVerifier, Unit, Verifier
from sources.languages.kinds import VANILLA_KINDS, Claim, KindRegistry, KindSpec
from sources.languages.make.frontend import MakeFrontend, MakeVerifier, logical_lines, make_stream
from sources.languages.registry import LanguageRegistry
from sources.rules.catalog import RuleCatalog
from tests.JT.helpers import suite_exit_code
from tests.JT.LANG.demo_addon.frontend import DemoFrontend, DemoUnit


# Catalog of the built-in rules, loaded once.
CATALOG: RuleCatalog = RuleCatalog.load()

# Rule whose safe fix strips trailing whitespace (C-G7).
TRAILING_RULE: str = "jccs:epitech/global_scope/trailing_spaces"

# Content with trailing whitespace, valid as C and as text.
TRAILING: bytes = b"int a; \t\nint b;\n"

# Pairs (name, before, after) of C contents compared by the verifier.
PAIRS: tuple[tuple[str, bytes, bytes], ...] = (
    ("same", b"int f(void)\n{\n    return 0;\n}\n", b"int f(void)\n{\n    return 0;\n}\n"),
    ("layout", b"int f(void)\n{\n    return 0;\n}\n", b"int f(void)\n{\n\treturn   0;\n}\n\n"),
    ("token", b"int f(void)\n{\n    return 0;\n}\n", b"int f(void)\n{\n    return 1;\n}\n"),
    ("new function", b"int f(void)\n{\n    return 0;\n}\n", b"int f(void)\n{\n    return 0;\n}\nint g(void)\n{\n    return 1;\n}\n"),
    ("lost function", b"int f(void)\n{\n    return 0;\n}\nint g(void)\n{\n    return 1;\n}\n", b"int f(void)\n{\n    return 0;\n}\n"),
    ("broken", b"int f(void)\n{\n    return 0;\n}\n", b"int f( {\n    return 0;\n}\n"),
    ("repaired", b"int f( {\n    return 0;\n}\n", b"int f(void)\n{\n    return 0;\n}\n"),
)


class _DemoFrontend(LanguageFrontend):
    """
        Frontend of a test-only text language `demo` (`*.demo` files), without a verifier.
        (LanguageFrontend)
    """

    name = "demo"

    def analyse(self, source: SourceFile, hints: Mapping[str, Any]) -> Unit:
        """
            Wrap the file in a text unit.

            Parameters
            ----------
            source : SourceFile
                The file.
            hints : Mapping[str, Any]
                Unused.

            Returns
            ----------
            Unit
                The TextUnit.
        """
        return TextUnit(source)


class _LineVerifier(Verifier):
    """
        Test-only verifier that relies on the default `structure`: the health of a text unit is its number of lines.
        (Verifier)
    """

    def same_program(self, before: Any, after: Any) -> str | None:
        """
            Equal texts once whitespace is removed.

            Parameters
            ----------
            before : Any
                Unit before the fix.
            after : Any
                Unit after the fix.

            Returns
            ----------
            str | None
                None when equivalent, else the reason.
        """
        return None if before.source.text.split() == after.source.text.split() else "text changed"

    def health(self, unit: Any) -> Health:
        """
            No error, one item per line.

            Parameters
            ----------
            unit : Any
                The unit.

            Returns
            ----------
            Health
                Its health.
        """
        return Health(0, len(unit.source.lines))


def _unit(content: bytes) -> CUnit:
    """
        C unit of a content, as `a.c`.

        Parameters
        ----------
        content : bytes
            The content.

        Returns
        ----------
        CUnit
            The unit.
    """
    return build_unit(build_source_file("a.c", content))


def _trailing_fix(plan: ActivePlan, path: str) -> Fix:
    """
        The C-G7 fix of `TRAILING` in a C file, moved to another path with the same content.

        Parameters
        ----------
        plan : ActivePlan
            Plan with C-G7 only.
        path : str
            Path the fix is moved to.

        Returns
        ----------
        Fix
            The fix.
    """
    project: ProjectContext = build_project_context({"a.c": TRAILING})
    fixes: list[Fix] = collect_fixes(plan, project, run_plan(plan, project, ["a.c"]).diagnostics)
    return dataclasses.replace(fixes[0], path=path)


# ---------------------------------------------------------------------------
# C verifier
# ---------------------------------------------------------------------------

def JT_c_verifier_unchanged() -> None:
    """
        `CVerifier` gives the answers of `whitespace_only` and `syntax_health` (plan 20, LANG-09): `same_program`
        accepts only layout changes that keep the syntax healthy, `structure` is `syntax_health`, `health` counts
        error regions and functions.

        Returns
        ----------
        None
            Nothing.
    """
    verifier: CVerifier = CVerifier()
    Assertion(isinstance(CFrontend().verifier(), CVerifier), "C frontend verifier")
    for name, before_text, after_text in PAIRS:
        before: CUnit = _unit(before_text)
        after: CUnit = _unit(after_text)
        expected: str | None = syntax_health(before, after) if whitespace_only(before, after) else "the fix would change more than whitespace"
        Assertion.eq(verifier.same_program(before, after), expected, f"same_program: {name}")
        Assertion.eq(verifier.structure(before, after), syntax_health(before, after), f"structure: {name}")
        Assertion.eq(verifier.health(after), Health(len(after.errors), len(after.functions)), f"health: {name}")
    results: dict[str, str | None] = {name: verifier.same_program(_unit(before), _unit(after)) for name, before, after in PAIRS}
    Assertion.eq((results["same"], results["layout"], results["token"]), (None, None, "the fix would change more than whitespace"), "same_program answers")
    structures: dict[str, str | None] = {name: verifier.structure(_unit(before), _unit(after)) for name, before, after in PAIRS}
    Assertion.eq(
        (structures["new function"], structures["lost function"], structures["broken"], structures["repaired"]),
        ("function count went from 1 to 2", "function count went from 2 to 1", "parse errors went from 0 to 1", "function count went from 0 to 1"), "structure answers",
    )


def JT_default_structure() -> None:
    """
        The default `Verifier.structure` compares the healths: more errors or another item count is refused.

        Returns
        ----------
        None
            Nothing.
    """
    verifier: _LineVerifier = _LineVerifier()
    one: TextUnit = TextUnit(build_source_file("a.demo", b"a\n"))
    two: TextUnit = TextUnit(build_source_file("a.demo", b"a\nb\n"))
    Assertion.eq((verifier.structure(one, one), verifier.structure(one, two)), (None, "item count went from 1 to 2"), "item count")

    class _Broken(_LineVerifier):
        """
            Verifier whose units after a fix have one more error.
            (Verifier)
        """

        def health(self, unit: Any) -> Health:
            """
                One error for `b`, none otherwise.

                Parameters
                ----------
                unit : Any
                    The unit.

                Returns
                ----------
                Health
                    Its health.
            """
            return Health(1 if "b" in unit.source.text else 0, 1)

    Assertion.eq(_Broken().structure(one, two), "parse errors went from 0 to 1", "error count")


def _demo(text: str) -> DemoUnit:
    """
        Unit of a demo file.

        Parameters
        ----------
        text : str
            Content.

        Returns
        ----------
        DemoUnit
            The unit.
    """
    frontend: DemoFrontend = DemoFrontend()
    source: SourceFile = build_source_file("a.demo", text.encode())
    return frontend.analyse(source, frontend.hints([source], {}))


def JT_token_verifier() -> None:
    """
        The generic token verifier (LANG-09): whitespace and newlines may change; a significant token, a comment (up
        to whitespace) or the tree health may not; health counts the `error` nodes and the top-level items.

        Returns
        ----------
        None
            Nothing.
    """
    verifier: TokenVerifier = TokenVerifier(DemoFrontend.vocabulary)
    before: DemoUnit = _demo("fn f(a)  # note  here\n    print   a\nend\n")
    cases: dict[str, tuple[str, str | None]] = {
        "same": ("fn f(a)  # note  here\n    print   a\nend\n", None),
        "layout": ("fn f( a )  # note here\n\tprint a\n\nend\n", None),
        "token": ("fn f(b)  # note here\n    print a\nend\n", "the fix would change more than whitespace"),
        "comment": ("fn f(a)  # other note\n    print a\nend\n", "the fix would change a comment"),
    }
    for label, (text, expected) in cases.items():
        Assertion.eq(verifier.same_program(before, _demo(text)), expected, f"same_program: {label}")
    Assertion.eq(verifier.health(before), Health(0, 1), "health")
    Assertion.eq(verifier.health(_demo("end\nwhile x\n")), Health(2, 2), "health with errors")
    Assertion.eq(verifier.health(TextUnit(build_source_file("a.txt", b"x\n"))), Health(0, 0), "health without tree")
    unbalanced: DemoUnit = _demo("fn f(a)\nend\nfn g(b)\nend\n")
    Assertion.eq(verifier.structure(before, unbalanced), "item count went from 1 to 2", "structure")


# ---------------------------------------------------------------------------
# No verifier, no fix
# ---------------------------------------------------------------------------

def JT_no_verifier_no_fix() -> None:
    """
        Through the fix engine, a fix of a file whose language has no verifier is rejected with the language named
        (a test-only language `demo`), while the same fix of a C file is applied (plan 20, LANG-09); the same fix of a
        Makefile goes to the Make verifier (plan 28, C11), which refuses it: make keeps the trailing whitespace of a
        line it reads.

        Returns
        ----------
        None
            Nothing.
    """
    plan: ActivePlan = build_plan(CATALOG, ProjectConfig(), only=(TRAILING_RULE,))
    c_project: ProjectContext = build_project_context({"a.c": TRAILING})
    content, applied, rejected = fix_file(plan, c_project, "a.c", [_trailing_fix(plan, "a.c")])
    Assertion.eq((content, len(applied), rejected), (b"int a;\nint b;\n", 1, ()), "C fix not applied")
    make_project: ProjectContext = build_project_context({"Makefile": TRAILING})
    content, applied, rejected = fix_file(plan, make_project, "Makefile", [_trailing_fix(plan, "Makefile")])
    Assertion.eq((content, applied, [item.reason for item in rejected]), (TRAILING, (), ["the fix would change a line that make reads"]), "Make fix applied")
    demo: KindSpec = KindSpec("demo:text", "demo", "text", (Claim("*.demo", GLOB_STRENGTH),), package="other")
    languages: LanguageRegistry = LanguageRegistry((CFrontend(), MakeFrontend(), _DemoFrontend()), KindRegistry((*VANILLA_KINDS, demo)))
    demo_project: ProjectContext = build_project_context({"notes.demo": TRAILING, "a.c": TRAILING}, languages=languages)
    Assertion.eq((demo_project.files["notes.demo"].kind, demo_project.files["notes.demo"].language), ("demo:text", "demo"), "test language not assigned")
    Assertion(isinstance(demo_project.language_unit("notes.demo"), TextUnit), "test language unit")
    content, applied, rejected = fix_file(plan, demo_project, "notes.demo", [_trailing_fix(plan, "notes.demo")])
    Assertion.eq((content, applied, [item.reason for item in rejected]), (TRAILING, (), ["the demo language has no fix verifier"]), "fix of a language without verifier applied")
    content, applied, _ = fix_file(plan, demo_project, "a.c", [_trailing_fix(plan, "a.c")])
    Assertion.eq((content, len(applied)), (b"int a;\nint b;\n", 1), "C fix in a project with the test language")


# ---------------------------------------------------------------------------
# Make verifier
# ---------------------------------------------------------------------------

# Makefile compared by the Make verifier: an assignment, a comment, a rule with a continued recipe, a define block.
MAKEFILE: str = "NAME = prog\n# Build it.\n\nall:\n\tcc main.c \\\n\t-o $(NAME)\n\ndefine HELP\nUsage:\n\nmake all\nendef\n"


def _make(text: str) -> TextUnit:
    """
        Text unit of a Makefile.

        Parameters
        ----------
        text : str
            Content.

        Returns
        ----------
        TextUnit
            The unit.
    """
    return TextUnit(build_source_file("Makefile", text.encode("utf-8")))


def JT_make_verifier() -> None:
    """
        Plan 28, C11: the Make frontend has a verifier that compares logical lines. CRLF line ends, blank lines outside
        `define` blocks and the trailing whitespace of comments may change; a recipe, an assignment (trailing whitespace
        included), a line of a `define` block, a continuation or a lone carriage return may not. `comments_only` also
        accepts a changed comment; health counts the logical lines that are not comments.

        Returns
        ----------
        None
            Nothing.
    """
    verifier: Any = MakeFrontend().verifier()
    Assertion(isinstance(verifier, MakeVerifier), "Make frontend verifier")
    before: TextUnit = _make(MAKEFILE)
    accepted: dict[str, str] = {
        "unchanged": MAKEFILE,
        "crlf": MAKEFILE.replace("\n", "\r\n"),
        "blank line": MAKEFILE.replace("prog\n", "prog\n\n\n"),
        "comment trailing space": MAKEFILE.replace("# Build it.", "# Build it.  "),
    }
    for label, text in accepted.items():
        Assertion.eq(verifier.same_program(before, _make(text)), None, f"refused: {label}")
        Assertion.eq(verifier.same_program(_make(text), before), None, f"refused back: {label}")
    refused: dict[str, str] = {
        "assignment trailing space": MAKEFILE.replace("= prog", "= prog "),
        "recipe": MAKEFILE.replace("\tcc", "    cc"),
        "joined continuation": MAKEFILE.replace(" \\\n\t-o", " -o"),
        "define blank line": MAKEFILE.replace("Usage:\n\n", "Usage:\n"),
        "lone carriage return": MAKEFILE.replace("prog\n", "prog\r"),
        "comment": MAKEFILE.replace("Build it.", "Build all."),
    }
    for label, text in refused.items():
        Assertion.eq(verifier.same_program(before, _make(text)), "the fix would change a line that make reads", f"accepted: {label}")
    Assertion.eq(verifier.same_program(before, _make(refused["comment"]), proofs=("comments_only",)), None, "comments_only")
    Assertion.eq(verifier.same_program(before, _make(refused["recipe"]), proofs=("comments_only", "unknown")), "the fix would change a line that make reads", "unknown proof")
    Assertion.eq(verifier.health(before), Health(0, 8), "health")
    Assertion.eq(logical_lines("a = 1 \\\r\n  2\r\nb:\n"), ["a = 1 \\\n  2", "b:"], "logical lines")
    Assertion.eq([kind for kind, _ in make_stream(MAKEFILE)], ["line", "comment", "line", "recipe", "line", "define", "define", "define", "define"], "stream kinds")


def JT_make_safe_fix() -> None:
    """
        Plan 28, V-60: through the fix engine, the safe C-G6 fix of the make set converts the CRLF line ends of a
        Makefile, and with unsafe fixes the header comes in the next pass; a second run changes nothing.

        Returns
        ----------
        None
            Nothing.
    """
    rules: tuple[str, ...] = ("jccs:make/global_scope/line_endings", "jccs:make/global_scope/file_header")
    plan: ActivePlan = build_plan(CATALOG, ProjectConfig(), only=rules)
    source: bytes = b"all:\r\n\tcc main.c\r\n"
    safe: Any = fix_project(plan, {"Makefile": source})
    Assertion.eq(safe.contents["Makefile"], b"all:\n\tcc main.c\n", "line endings")
    both: Any = fix_project(plan, {"Makefile": source}, options=FixOptions(applicability=frozenset({FixApplicability.SAFE, FixApplicability.UNSAFE})))
    fixed: str = both.contents["Makefile"].decode("utf-8")
    Assertion(fixed.startswith("##\n## EPITECH PROJECT, ") and fixed.endswith("##\n\nall:\n\tcc main.c\n") and "\r" not in fixed, f"header: {fixed!r}")
    again: Any = fix_project(plan, {"Makefile": both.contents["Makefile"]}, options=FixOptions(applicability=frozenset({FixApplicability.SAFE, FixApplicability.UNSAFE})))
    Assertion(not any(file.changed for file in again.files), "a second run changed the Makefile")


# ---------------------------------------------------------------------------
# Run
# ---------------------------------------------------------------------------

# Test group of fix verification per language (Verifier, CVerifier, the fix engine without verifier; plan 20 section 8).
JTT_JCCS_LANG_Verifier: JarTest = JarTest()
JTT_JCCS_LANG_Verifier.fetch()

if __name__ == "__main__":
    JTT_EXIT_CODE: int = JTT_JCCS_LANG_Verifier.run()
    raise SystemExit(JTT_EXIT_CODE or suite_exit_code(JTT_JCCS_LANG_Verifier))
