import json

from jarbin_toolkit_jartest import JarTest, Assertion

from sources.analysis.facts import FileFacts, extract_facts, lexical_typedef_names
from sources.analysis.project import ProjectContext, build_project_context
from sources.analysis.source import build_source_file
from sources.configs.project import ProjectConfig
from sources.engine.plan import build_plan
from sources.engine.runner import run_plan
from sources.rules.catalog import RuleCatalog
from tests.JT.helpers import expect_error, suite_exit_code


# Multi-file project: typedefs across headers, static candidates, const pointer candidates, records by copy.
FILES: dict[str, bytes] = {
    "include/types.h": b"#ifndef TYPES_H\n#define TYPES_H\ntypedef struct rect_s {\n    int w;\n} rect_t;\ntypedef enum color_e {\n    RED\n} color_t;\n#endif\n",
    "include/shapes.h": b"#ifndef SHAPES_H\n#define SHAPES_H\n#include \"types.h\"\ntypedef union value_u {\n    int i;\n} value_t;\nint area(rect_t rect);\nint length(char const *str);\nvoid fill(int *buffer);\nextern int g_counter;\n#endif\n",
    "src/shapes.c": b"#include \"shapes.h\"\n\nint g_counter = 0;\nint g_unused = 4;\n\nint area(rect_t rect)\n{\n    return rect.w;\n}\n\nint length(char const *str)\n{\n    return str[0];\n}\n\nvoid fill(int *buffer)\n{\n    buffer[0] = 0;\n}\n\nint helper(int *data, value_t value, color_t color)\n{\n    return data[0] + value.i + color;\n}\n",
    "src/main.c": b"#include \"../include/shapes.h\"\n\nstatic int show(char *text, int *values)\n{\n    return length(text) + values[0];\n}\n\nint pass(int *ptr, char *str)\n{\n    fill(ptr);\n    return length(str);\n}\n\nint main(void)\n{\n    rect_t r = {1};\n    int values[1] = {1};\n\n    g_counter = area(r);\n    return show(\"a\", values) + pass(values, \"x\");\n}\n",
    "Makefile": b"all:\n\tcc src/*.c\n",
}


def _facts_of(project: ProjectContext) -> dict[str, FileFacts]:
    """
        Facts of every file of a project, after a JSON round trip (as a cache gives them back).

        Parameters
        ----------
        project : ProjectContext
            The project.

        Returns
        ----------
        dict[str, FileFacts]
            The facts by path.
    """
    return {path: FileFacts.from_dict(json.loads(json.dumps(facts.to_dict()))) for path, facts in project.facts.items()}


def _cached_context(files: dict[str, bytes]) -> ProjectContext:
    """
        Context built only from facts and lexical names extracted by a first, complete build.

        Parameters
        ----------
        files : dict[str, bytes]
            Project files.

        Returns
        ----------
        ProjectContext
            The facts-only context (no unit built yet).
    """
    first: ProjectContext = build_project_context(files)
    names: dict[str, frozenset[str]] = {path: lexical_typedef_names(first.file(path)) for path in first.facts}
    return build_project_context(files, facts=_facts_of(first), lexical_names=names)


def JT_facts_round_trip() -> None:
    """
        FileFacts survive a JSON round trip exactly; malformed or foreign data is refused with ValueError.

        Returns
        ----------
        None
            Nothing.
    """
    project: ProjectContext = build_project_context(FILES)
    for path, facts in project.facts.items():
        Assertion.eq(FileFacts.from_dict(json.loads(json.dumps(facts.to_dict()))), facts, f"{path}: round trip changed the facts")
    main: FileFacts = project.facts["src/main.c"]
    Assertion.eq([function.name for function in main.functions], ["show", "pass", "main"], "invalid functions")
    Assertion(main.functions[0].is_static, "static lost")
    Assertion.eq([call.caller for call in main.calls if call.name == "length"], ["show", "pass"], "invalid callers")
    Assertion("const" in project.facts["include/shapes.h"].prototypes[1].parameters[0].qualifiers, "parameter qualifier lost")
    Assertion.eq([typedef.record_kind for typedef in project.facts["include/types.h"].typedefs], ["struct", "enum"], "invalid record kinds")
    Assertion("Makefile" not in project.facts, "a Makefile got facts")
    data: dict = main.to_dict()
    expect_error(ValueError, FileFacts.from_dict, {**data, "format": 0}, message="foreign format accepted")
    expect_error(ValueError, FileFacts.from_dict, {"format": data["format"]}, message="truncated facts accepted")


def JT_facts_lexical_names() -> None:
    """
        Lexical typedef names come from the tokens only and match what the project collects.

        Returns
        ----------
        None
            Nothing.
    """
    source = build_source_file("a.h", b"typedef struct s { int a; } t_s;\ntypedef int (*t_fn)(int);\nint t_not;\n")
    Assertion.eq(lexical_typedef_names(source), frozenset({"t_s", "t_fn"}), "invalid lexical names")
    project: ProjectContext = build_project_context(FILES)
    union: set[str] = set()
    for path in project.facts:
        union |= lexical_typedef_names(project.file(path))
    Assertion.eq(frozenset(union), project.type_names, "lexical names differ from the project type names")


def JT_facts_lazy_units() -> None:
    """
        With every fact given, building the context parses nothing; `unit(path)` parses that file only, once.

        Returns
        ----------
        None
            Nothing.
    """
    eager: ProjectContext = build_project_context(FILES)
    Assertion.eq(eager.units.built, tuple(sorted(eager.units)), "extracted facts did not keep their units")
    lazy: ProjectContext = _cached_context(FILES)
    Assertion.eq(lazy.units.built, (), "building from facts parsed files")
    Assertion.eq(sorted(lazy.units), ["include/shapes.h", "include/types.h", "src/main.c", "src/shapes.c"], "listing units changed")
    Assertion.eq(lazy.units.built, (), "listing units parsed files")
    unit = lazy.unit("src/main.c")
    Assertion(unit is lazy.unit("src/main.c"), "unit not memoised")
    Assertion.eq(lazy.units.built, ("src/main.c",), "unit() parsed other files")
    Assertion.eq(extract_facts(unit), eager.facts["src/main.c"], "lazy unit differs from the eager one")
    Assertion(lazy.unit("Makefile") is None, "a Makefile got a unit")
    Assertion.eq(lazy.function_prototypes.keys(), eager.function_prototypes.keys(), "indexes differ")


def JT_facts_dependency_digest() -> None:
    """
        The digest is stable, changes when another file changes a fact about a name the file uses, and stays
        the same when another file changes something unrelated.

        Returns
        ----------
        None
            Nothing.
    """
    base: ProjectContext = build_project_context(FILES)
    digest: str = base.dependency_digest("src/main.c")
    Assertion.eq(_cached_context(FILES).dependency_digest("src/main.c"), digest, "digest not stable")
    Assertion.eq(len(digest), 64, "digest is not a SHA-256")
    unrelated: dict[str, bytes] = {**FILES, "src/shapes.c": FILES["src/shapes.c"] + b"\nstatic int other(void)\n{\n    return 1;\n}\n"}
    Assertion.eq(build_project_context(unrelated).dependency_digest("src/main.c"), digest, "unrelated change changed the digest")
    moved: dict[str, bytes] = {**FILES, "src/shapes.c": b"\n\n" + FILES["src/shapes.c"]}
    Assertion.eq(build_project_context(moved).dependency_digest("src/main.c"), digest, "moving lines changed the digest")
    const: dict[str, bytes] = {**FILES, "include/shapes.h": FILES["include/shapes.h"].replace(b"void fill(int *buffer)", b"void fill(const int *buffer)")}
    Assertion(build_project_context(const).dependency_digest("src/main.c") != digest, "changed prototype kept the digest")
    user: dict[str, bytes] = {**FILES, "src/extra.c": b"int g_unused;\nint use(void)\n{\n    return g_unused;\n}\n"}
    shapes: str = base.dependency_digest("src/shapes.c")
    Assertion(build_project_context(user).dependency_digest("src/shapes.c") != shapes, "new user of a name kept the digest")
    Assertion.eq(build_project_context(user).dependency_digest("src/main.c"), digest, "unrelated new file changed the digest")
    dropped: dict[str, bytes] = {**FILES, "src/main.c": FILES["src/main.c"].replace(b"g_counter = area(r);", b"area(r);")}
    Assertion(build_project_context(dropped).dependency_digest("src/shapes.c") != shapes, "lost use of a defined name kept the digest")
    Assertion.eq(base.dependency_digest("Makefile"), build_project_context(const).dependency_digest("Makefile"), "Makefile digest depends on C facts")


def JT_facts_only_context_diagnostics() -> None:
    """
        A context built from facts gives the same diagnostics as a complete one, every rule included, and a
        run on one target parses only that file.

        Returns
        ----------
        None
            Nothing.
    """
    plan = build_plan(RuleCatalog.load(), ProjectConfig())
    expected = run_plan(plan, build_project_context(FILES)).diagnostics
    Assertion(any(diagnostic.rule_id == "jccs:epitech/advanced/static" for diagnostic in expected), "project has no static finding")
    Assertion(any(diagnostic.rule_id == "jccs:epitech/advanced/constant_pointers" for diagnostic in expected), "project has no const finding")
    Assertion.eq(run_plan(plan, _cached_context(FILES)).diagnostics, expected, "facts-only context changed the diagnostics")
    cached: ProjectContext = _cached_context(FILES)
    targeted = run_plan(plan, cached, targets=["src/main.c"]).diagnostics
    Assertion.eq(targeted, tuple(diagnostic for diagnostic in expected if diagnostic.location.path == "src/main.c"), "targeted run differs")
    Assertion.eq(cached.units.parsed, frozenset({"src/main.c"}), "a targeted run parsed other files")


# ---------------------------------------------------------------------------
# Run
# ---------------------------------------------------------------------------

# Test group of sources/analysis/facts.py and the facts-based project context.
JTT_JCCS_ANALYSIS_Facts: JarTest = JarTest()
JTT_JCCS_ANALYSIS_Facts.fetch()

if __name__ == "__main__":
    JTT_EXIT_CODE: int = JTT_JCCS_ANALYSIS_Facts.run()
    raise SystemExit(JTT_EXIT_CODE or suite_exit_code(JTT_JCCS_ANALYSIS_Facts))
