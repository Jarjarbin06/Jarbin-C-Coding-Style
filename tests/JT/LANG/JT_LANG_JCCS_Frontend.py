from collections.abc import Mapping
from types import SimpleNamespace
from typing import Any

from jarbin_toolkit_jartest import JarTest, Assertion

from sources.analysis.project import ProjectContext, build_project_context
from sources.analysis.source import SourceFile, build_source_file
from sources.analysis.unit import CUnit, build_unit
from sources.enums import Layer, NodeKind, TokenKind
from sources.languages.c.frontend import CFrontend, CVerifier
from sources.languages.frontend import LanguageFrontend, LanguageIndex, TextUnit, Unit, Vocabulary
from sources.languages.make.frontend import MakeFrontend, MakeVerifier
from sources.languages.registry import VANILLA_LANGUAGES
from sources.languages.view import INDEXES_MEMO_KEY, ContextView
from tests.JT.helpers import suite_exit_code
from tests.JT.LANG.demo_addon.frontend import DemoFrontend, VOCABULARY


# A C file that uses a typedef declared in another file of the project.
USES_TYPEDEF: bytes = b"my_t add(my_t a, my_t b)\n{\n    return (my_t)(a + b);\n}\n"

# A header that declares the typedef.
DECLARES_TYPEDEF: bytes = b"typedef int my_t;\n"

# Broken or unusual inputs a frontend must analyse without raising.
BROKEN_INPUTS: tuple[bytes, ...] = (
    b"",
    b"\n\n\n",
    b"int f( {\n",
    b"}}}} )))) ;;;;",
    b"#if\n#else\n#endif\n#endif\n",
    b"\xff\xfe\x00{{{",
    b"/* unterminated comment",
    b"\"unterminated string\n",
    b"\t\t\x0c\r\r\n",
    b"all:\n\tcc main.c \\\n",
)


def _shape(unit: CUnit) -> list[str]:
    """
        Structure of a C unit: every node of the tree (kind and position), then the error regions.

        Parameters
        ----------
        unit : CUnit
            The unit.

        Returns
        ----------
        list[str]
            One line per node, then one per error.
    """
    return [repr(node) for node in unit.tree.walk()] + ["error " + repr(node) for node in unit.errors]


# ---------------------------------------------------------------------------
# Contract
# ---------------------------------------------------------------------------

def JT_frontend_identity() -> None:
    """
        The vanilla frontends are `LanguageFrontend`s with a name, a version (part of the cache keys) and their
        layers: C produces every layer, Make only REPOSITORY and TEXT (plan 20, LANG-13).

        Returns
        ----------
        None
            Nothing.
    """
    c: CFrontend = CFrontend()
    make: MakeFrontend = MakeFrontend()
    Assertion(isinstance(c, LanguageFrontend) and isinstance(make, LanguageFrontend), "not frontends")
    Assertion.eq((c.name, c.version, make.name, make.version), ("c", "1", "make", "1"), "names and versions")
    Assertion.eq(c.layers, frozenset(Layer), "C layers")
    Assertion.eq(make.layers, frozenset({Layer.REPOSITORY, Layer.TEXT}), "Make layers")
    Assertion(Layer.TEXT in c.layers and Layer.TEXT in make.layers, "TEXT missing")


def JT_frontend_vocabulary() -> None:
    """
        The C vocabulary is non-empty: every token kind, the trivia kinds (whitespace, newline, comment), every node
        kind, the code contexts, and `loop` as an alias of the three C loops; Make has an empty vocabulary.

        Returns
        ----------
        None
            Nothing.
    """
    vocabulary: Vocabulary = CFrontend.vocabulary
    Assertion.eq(vocabulary.token_kinds, frozenset(kind.value for kind in TokenKind), "token kinds")
    Assertion.eq(vocabulary.node_kinds, frozenset(kind.value for kind in NodeKind), "node kinds")
    Assertion.eq(vocabulary.trivia_kinds, frozenset({"whitespace", "newline", "comment"}), "trivia kinds")
    Assertion(vocabulary.trivia_kinds <= vocabulary.token_kinds and {"comment", "string", "function_body"} <= vocabulary.contexts, "contexts or trivia")
    Assertion.eq(dict(vocabulary.aliases), {"loop": frozenset({"while_statement", "for_statement", "do_statement"})}, "aliases")
    Assertion(all(kinds <= vocabulary.node_kinds for kinds in vocabulary.aliases.values()), "alias of an unknown node kind")
    Assertion.eq(MakeFrontend.vocabulary, Vocabulary(), "Make vocabulary")


def JT_analyse_never_raises() -> None:
    """
        `analyse` never raises on broken input (plan 20, section 4.1): C gives a unit with a tree and error regions,
        Make a text unit, for empty, unbalanced, binary, unterminated and badly encoded files.

        Returns
        ----------
        None
            Nothing.
    """
    c: CFrontend = CFrontend()
    make: MakeFrontend = MakeFrontend()
    for index, raw in enumerate(BROKEN_INPUTS):
        source: SourceFile = build_source_file(f"broken_{index}.c", raw)
        try:
            unit: Unit = c.analyse(source, c.hints([source], {}))
            Assertion(isinstance(unit, CUnit) and unit.tree is not None and unit.source is source, f"C unit of input {index}")
        except Exception as error:  # noqa: BLE001 - any raise is the failure under test
            Assertion(False, f"C frontend raised on input {index}: {type(error).__name__}: {error}")
        makefile: SourceFile = build_source_file(f"broken_{index}.mk", raw)
        try:
            text: Unit = make.analyse(makefile, make.hints([makefile], {}))
            Assertion(isinstance(text, TextUnit) and text.source is makefile, f"Make unit of input {index}")
        except Exception as error:  # noqa: BLE001 - any raise is the failure under test
            Assertion(False, f"Make frontend raised on input {index}: {type(error).__name__}: {error}")
    Assertion(len(c.analyse(build_source_file("bad.c", b"int f( {\n"), {}).errors) > 0, "broken C has no error region")


def JT_c_frontend_matches_build_unit() -> None:
    """
        `CFrontend` gives the same unit as `build_unit` (plan 20, LANG-10): `hints` collects the typedef names of every
        C file, and `analyse` with them gives the same tokens, tree and errors as `build_unit` with those names.

        Returns
        ----------
        None
            Nothing.
    """
    c: CFrontend = CFrontend()
    header: SourceFile = build_source_file("inc/types.h", DECLARES_TYPEDEF)
    source: SourceFile = build_source_file("src/add.c", USES_TYPEDEF)
    hints: Any = c.hints([header, source], {})
    Assertion.eq(dict(hints), {"type_names": frozenset({"my_t"})}, "typedef names")
    Assertion.eq(dict(c.hints([source], {"src/add.c": frozenset({"cached_t"})})), {"type_names": frozenset({"cached_t"})}, "cached names reused")
    Assertion.eq(dict(c.hints([], {})), {"type_names": frozenset()}, "no file")
    for names in (hints, {}):
        unit: Unit = c.analyse(source, names)
        expected: CUnit = build_unit(source, names.get("type_names", frozenset()))
        Assertion(isinstance(unit, CUnit), "not a CUnit")
        Assertion.eq(unit.tokens, expected.tokens, f"tokens with {dict(names)}")
        Assertion.eq(_shape(unit), _shape(expected), f"tree with {dict(names)}")  # type: ignore[arg-type]
        Assertion.eq(len(unit.functions), len(expected.functions), "functions")  # type: ignore[attr-defined]
    Assertion.eq(type(c.facts(c.analyse(source, hints))).__name__, "FileFacts", "facts")
    Assertion(isinstance(c.verifier(), CVerifier), "C verifier")


def JT_make_frontend_text_unit() -> None:
    """
        Make gives a `TextUnit` (the file, no token, no tree) and keeps the neutral defaults: empty hints, no facts,
        an empty index and an empty dependency digest; its verifier is `MakeVerifier` (plan 28, C11).

        Returns
        ----------
        None
            Nothing.
    """
    make: MakeFrontend = MakeFrontend()
    makefile: SourceFile = build_source_file("Makefile", b"all:\n\tcc main.c\n")
    unit: Unit = make.analyse(makefile, make.hints([makefile], {}))
    Assertion.eq(unit, TextUnit(makefile), "text unit")
    Assertion.eq((tuple(unit.tokens), unit.tree), ((), None), "no token, no tree")
    Assertion(isinstance(unit, Unit), "TextUnit is not a Unit")
    Assertion.eq((dict(make.hints([makefile], {})), make.facts(unit), make.link({}, {}), make.dependency_digest("Makefile", None)), ({}, None, LanguageIndex(), ""), "defaults")
    Assertion(isinstance(make.verifier(), MakeVerifier), "Make has no verifier")


# ---------------------------------------------------------------------------
# Project context
# ---------------------------------------------------------------------------

def JT_project_language_unit() -> None:
    """
        `ProjectContext.language_unit` dispatches to the frontend of each file: the CUnit of `unit()` for C, a kept
        TextUnit for Make, None for `other`, binary and skipped files; `unit()` stays C only; `files_of_language`
        lists the files of a language; the project hints are the typedef names of the whole project.

        Returns
        ----------
        None
            Nothing.
    """
    project: ProjectContext = build_project_context(
        {"src/add.c": USES_TYPEDEF, "inc/types.h": DECLARES_TYPEDEF, "Makefile": b"all:\n", "README": b"hi\n", "logo.c": b"\0\0"},
        skipped={"big.c": "too large"},
    )
    Assertion(project.languages is VANILLA_LANGUAGES, "vanilla languages by default")
    unit: Any = project.language_unit("src/add.c")
    Assertion(isinstance(unit, CUnit) and unit is project.unit("src/add.c"), "C unit not the unit of unit()")
    Assertion.eq(_shape(unit), _shape(build_unit(project.files["src/add.c"], {"my_t"})), "C unit without the project typedef names")
    text: Any = project.language_unit("Makefile")
    Assertion(isinstance(text, TextUnit) and text.source is project.files["Makefile"], "Make unit")
    Assertion(project.language_unit("Makefile") is text, "Make unit not kept")
    Assertion.eq(project.unit("Makefile"), None, "unit() gives a Make unit")
    for path in ("README", "logo.c", "big.c", "missing.c"):
        Assertion.eq(project.language_unit(path), None, f"unit of {path}")
    Assertion.eq([source.path for source in project.files_of_language("c")], ["big.c", "inc/types.h", "logo.c", "src/add.c"], "C files")
    Assertion.eq([source.path for source in project.files_of_language("make")], ["Makefile"], "Make files")
    Assertion.eq([source.path for source in project.files_of_language("")], ["README"], "other files")
    Assertion.eq(project.files_of_language("perl"), (), "unknown language")
    Assertion("my_t" in project.type_names, "project typedef names")


def JT_vocabulary_lookups() -> None:
    """
        A vocabulary resolves a kind or a common kind to the kinds of its language, separately for nodes and tokens,
        and lists every name a rule may use (C keeps `loop` for its three loop statements).

        Returns
        ----------
        None
            Nothing.
    """
    Assertion.eq(VOCABULARY.node_kinds_of("loop"), frozenset({"while_loop"}), "node alias")
    Assertion.eq(VOCABULARY.node_kinds_of("while_loop"), frozenset({"while_loop"}), "node kind")
    Assertion.eq(VOCABULARY.node_kinds_of("identifier"), frozenset(), "token alias as node")
    Assertion.eq(VOCABULARY.token_kinds_of("identifier"), frozenset({"word"}), "token alias")
    Assertion.eq(VOCABULARY.token_kinds_of("if"), frozenset(), "unknown kind")
    Assertion({"loop", "function_definition", "parameter", "while_loop"} <= VOCABULARY.node_names and "identifier" not in VOCABULARY.node_names, "node names")
    Assertion({"identifier", "punctuator", "word"} <= VOCABULARY.token_names and "loop" not in VOCABULARY.token_names, "token names")
    Assertion.eq(CFrontend.vocabulary.node_kinds_of("loop"), frozenset({"while_statement", "for_statement", "do_statement"}), "C loop")


def JT_frontend_with_settings() -> None:
    """
        `with_settings` gives a configured copy whose `settings` are the values, never changes the frontend it is
        called on, and gives the frontend itself when there is nothing to set.

        Returns
        ----------
        None
            Nothing.
    """
    frontend: DemoFrontend = DemoFrontend()
    Assertion.eq(dict(frontend.settings), {}, "default settings")
    Assertion(frontend.with_settings({}) is frontend, "copy without settings")
    configured: DemoFrontend = frontend.with_settings({"keyword": "def"})
    Assertion(configured is not frontend and isinstance(configured, DemoFrontend), "not a copy")
    Assertion.eq((dict(configured.settings), dict(frontend.settings)), ({"keyword": "def"}, {}), "settings")
    Assertion.eq(dict(configured.with_settings({}).settings), {}, "settings not cleared")
    source: SourceFile = build_source_file("a.demo", b"def f(a)\nend\n")
    Assertion.eq(configured.analyse(source, {}).tree.children[0].kind, "function", "setting not read")
    Assertion.eq(frontend.analyse(source, {}).tree.children[0].kind, "statement", "default keyword")


def JT_frontend_with_project_files() -> None:
    """
        `with_project_files` gives a configured copy whose `project_files` are the texts, keeps the settings, never
        changes the frontend it is called on, and gives the frontend itself when there is nothing to set; the demo
        frontend reads its keyword from `demo.toml` when no setting gives one.

        Returns
        ----------
        None
            Nothing.
    """
    frontend: DemoFrontend = DemoFrontend()
    Assertion.eq(dict(frontend.project_files), {}, "default project files")
    Assertion(frontend.with_project_files({}) is frontend, "copy without files")
    configured: DemoFrontend = frontend.with_settings({"keyword": "fn"}).with_project_files({"demo.toml": "keyword = def\n"})
    Assertion(configured is not frontend and isinstance(configured, DemoFrontend), "not a copy")
    Assertion.eq((dict(configured.project_files), dict(configured.settings), dict(frontend.project_files)),
                 ({"demo.toml": "keyword = def\n"}, {"keyword": "fn"}, {}), "project files and settings")
    Assertion.eq(dict(configured.with_project_files({}).project_files), {}, "files not cleared")
    source: SourceFile = build_source_file("a.demo", b"def f(a)\nend\n")
    from_file: DemoFrontend = frontend.with_project_files({"demo.toml": "# comment\nkeyword = def\n"})
    Assertion.eq(from_file.analyse(source, {}).tree.children[0].kind, "function", "project file not read")
    Assertion.eq(configured.analyse(source, {}).tree.children[0].kind, "statement", "setting does not win over the project file")


def JT_frontend_syntax_errors() -> None:
    """
        `LanguageFrontend.syntax_errors` gives `unit.errors` when the unit has it (C units), else the error nodes of
        the tree in file order (common kind `error`), and nothing without tree or without an error kind.

        Returns
        ----------
        None
            Nothing.
    """
    c_unit: CUnit = build_unit(build_source_file("a.c", b"int f(void)\n{\n    x = ;\n}\n"), frozenset())
    Assertion(len(c_unit.errors) > 0 and CFrontend().syntax_errors(c_unit) == tuple(c_unit.errors), "C errors")
    demo: DemoFrontend = DemoFrontend()
    unit: Any = demo.analyse(build_source_file("a.demo", b"fn f(a)\nwhile a\nend\nend\nend\n"), {})
    Assertion.eq([(node.kind, node.line, node.column) for node in demo.syntax_errors(unit)], [("error", 5, 1)], "unmatched end")
    unclosed: Any = demo.analyse(build_source_file("b.demo", b"fn f(a)\nwhile a\n"), {})
    Assertion.eq([(node.line, node.column) for node in demo.syntax_errors(unclosed)], [(1, 7), (2, 7)], "unclosed blocks in file order")
    Assertion.eq(demo.syntax_errors(demo.analyse(build_source_file("c.demo", b"fn f(a)\nend\n"), {})), (), "healthy file")
    Assertion.eq(MakeFrontend().syntax_errors(TextUnit(build_source_file("Makefile", b"all:\n"))), (), "no tree")

    class Plain(DemoFrontend):
        """
            The demo frontend with a vocabulary that has no error kind.
            (DemoFrontend)
        """

        vocabulary = Vocabulary(node_kinds=frozenset({"file", "statement"}))

    Assertion.eq(Plain().syntax_errors(unit), (), "error nodes without an error kind")


def JT_project_analysis_failure() -> None:
    """
        `ProjectContext.language_unit` never raises: a frontend that raises gives None and `analysis_failure`, a
        `hints` pre-pass that raises fails every file of the language (`hints_failure`).

        Returns
        ----------
        None
            Nothing.
    """
    from jccs_api._rulesets import addon_set
    from tests.JT.LANG.demo_addon.addon import ADDON

    languages: Any = addon_set((ADDON,)).languages
    project: ProjectContext = build_project_context({"a.demo": b"CRASH\n", "b.demo": b"fn f()\nend\n"}, languages=languages)
    Assertion.eq(project.analysis_failure("a.demo"), None, "failure before analysis")
    Assertion.eq((project.language_unit("a.demo"), str(project.analysis_failure("a.demo"))), (None, "demo frontend bug"), "analyse failure")
    Assertion(project.language_unit("b.demo") is not None and project.analysis_failure("b.demo") is None, "other file failed")
    broken: ProjectContext = build_project_context({"a.demo": b"HINTSBUG\n", "b.demo": b"fn f()\nend\n"}, languages=languages)
    Assertion.eq(broken.language_unit("b.demo"), None, "unit despite hints failure")
    Assertion.eq((str(broken.analysis_failure("b.demo")), str(broken.hints_failure("demo"))), ("demo hints bug", "demo hints bug"), "hints failure")
    Assertion.eq(broken.hints_failure("c"), None, "C hints failure")


class _CountingFrontend:
    """
        Fake frontend for `ContextView.index`: counts its `link` calls.

        Attributes
        ----------
        links : int
            Number of `link` calls.
    """

    def __init__(self) -> None:
        """
            Build the frontend.

            Returns
            ----------
            None
                Nothing.
        """
        self.links: int = 0

    def facts(self, unit: Any) -> Any:
        """
            Facts of a unit (none here).

            Parameters
            ----------
            unit : Any
                The unit.

            Returns
            ----------
            Any
                None.
        """
        return None

    def link(self, facts: Mapping[str, Any], sources: Mapping[str, SourceFile]) -> LanguageIndex:
        """
            Build a new index and count the call.

            Parameters
            ----------
            facts : Mapping[str, Any]
                Facts by path.
            sources : Mapping[str, SourceFile]
                Files by path.

            Returns
            ----------
            LanguageIndex
                A new index.
        """
        self.links += 1
        return LanguageIndex({"links": self.links})


def _fake_context(frontend: _CountingFrontend, memo: bool = True) -> Any:
    """
        Fake project context for `ContextView`: no file, one frontend for every language.

        Parameters
        ----------
        frontend : _CountingFrontend
            The frontend.
        memo : bool
            Whether the context has a `_memo` dict.

        Returns
        ----------
        Any
            The context.
    """
    context: Any = SimpleNamespace(files={}, languages=None, addon_settings={}, frontend=lambda language: frontend)
    if memo:
        context._memo = {}
    return context


def JT_context_view_shared_indexes() -> None:
    """
        The indexes of a `ContextView` live in the memo of its context: two views of one context share them (one
        `link` per language), another context builds its own, and a context without `_memo` keeps them per view.

        Returns
        ----------
        None
            Nothing.
    """
    project: ProjectContext = build_project_context({"a.c": b"int f(void)\n{\n    return 0;\n}\n", "Makefile": b"all:\n"})
    first: ContextView = ContextView(project)
    second: ContextView = ContextView(project)
    index: LanguageIndex | None = first.index("c")
    Assertion(index is not None and second.index("c") is index, "views of one context do not share the C index")
    Assertion(project._memo[INDEXES_MEMO_KEY]["c"] is index, "index not kept in the context memo")
    Assertion(second.index("perl") is None and "perl" in project._memo[INDEXES_MEMO_KEY], "missing frontend not kept")
    other: ProjectContext = build_project_context({"a.c": b"int f(void)\n{\n    return 0;\n}\n"})
    Assertion(ContextView(other).index("c") is not index, "another context shares the index")
    frontend: _CountingFrontend = _CountingFrontend()
    context: Any = _fake_context(frontend)
    views: list[ContextView] = [ContextView(context) for _ in range(3)]
    indexes: list[LanguageIndex | None] = [view.index("demo") for view in views]
    Assertion.eq(frontend.links, 1, "index linked more than once for one context")
    Assertion(all(item is indexes[0] for item in indexes), "views of one context give other indexes")
    ContextView(_fake_context(frontend)).index("demo")
    Assertion.eq(frontend.links, 2, "another context did not link its own index")
    bare: Any = _fake_context(frontend, memo=False)
    ContextView(bare).index("demo")
    ContextView(bare).index("demo")
    Assertion.eq(frontend.links, 4, "views of a context without memo share indexes")


# ---------------------------------------------------------------------------
# Run
# ---------------------------------------------------------------------------

# Test group of the frontend contract on the C and Make frontends (sources/languages/, plan 20 section 4).
JTT_JCCS_LANG_Frontend: JarTest = JarTest()
JTT_JCCS_LANG_Frontend.fetch()

if __name__ == "__main__":
    JTT_EXIT_CODE: int = JTT_JCCS_LANG_Frontend.run()
    raise SystemExit(JTT_EXIT_CODE or suite_exit_code(JTT_JCCS_LANG_Frontend))
