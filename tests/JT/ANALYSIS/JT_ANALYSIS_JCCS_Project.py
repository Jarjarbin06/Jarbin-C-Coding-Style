from jarbin_toolkit_jartest import JarTest, Assertion

from sources.analysis.project import ProjectContext, build_project_context
from sources.enums import CodeContext, FileKind
from tests.JT.helpers import suite_exit_code


def _project() -> ProjectContext:
    """
        Small multi-file project used by the tests.

        Returns
        ----------
        ProjectContext
            The project context.
    """
    return build_project_context({
        "include/list.h": b"#ifndef LIST_H\n#define LIST_H\ntypedef struct node { int v; } t_node;\nint add(t_node *a, t_node *b);\nextern int counter;\n#endif\n",
        "src/list.c": b"#include \"../include/list.h\"\nint counter = 0;\nstatic const int LIMIT = 3;\nint add(t_node *a, t_node *b)\n{\n    return a->v + b->v;\n}\n\nstatic int unused(void)\n{\n    static int calls;\n\n    return calls++;\n}\n",
        "src/main.c": b"#include \"list.h\"\nint main(void)\n{\n    t_node a;\n\n    counter++;\n    return add(&a, &a);\n}\n",
        "Makefile": b"all:\n\tcc src/*.c\n",
        "big.c": b"",
    }, skipped={"big.c": "too large"})


def JT_project_files() -> None:
    """
        Every file is loaded (sorted); only C/H files with content get a unit.

        Returns
        ----------
        None
            Nothing.
    """
    project = _project()
    Assertion.eq(list(project.files), ["Makefile", "big.c", "include/list.h", "src/list.c", "src/main.c"], "invalid file list")
    Assertion.eq(sorted(project.units), ["include/list.h", "src/list.c", "src/main.c"], "invalid units")
    Assertion.eq([source.path for source in project.files_of_kind(FileKind.MAKE)], ["Makefile"], "invalid Makefile lookup")
    Assertion(project.unit("Makefile") is None, "a Makefile got a C unit")


def JT_project_type_names() -> None:
    """
        A typedef of a header is known when parsing the source files.

        Returns
        ----------
        None
            Nothing.
    """
    project = _project()
    Assertion("t_node" in project.type_names, "typedef name not collected")
    Assertion.eq(project.unit("src/main.c").confidence, "full", "a project type broke the parsing")


def JT_project_functions_and_calls() -> None:
    """
        Cross-file indexes answer: is a function defined, called, used outside its file?

        Returns
        ----------
        None
            Nothing.
    """
    project = _project()
    Assertion(project.function_exists("add") and not project.function_exists("missing"), "invalid definition lookup")
    Assertion(project.is_called("add") and not project.is_called("unused"), "invalid call lookup")
    Assertion.eq([call.item.caller for call in project.callers("add")], ["main"], "invalid caller")
    Assertion(project.is_used_outside("add", "src/list.c"), "cross-file use missed")
    Assertion(not project.is_used_outside("unused", "src/list.c"), "local function seen as used outside")
    Assertion(project.is_used_outside("counter", "src/list.c"), "cross-file variable use missed")
    Assertion.eq([info.path for info in project.function_prototypes["add"]], ["include/list.h"], "invalid prototype lookup")


def JT_project_variables() -> None:
    """
        File-scope variables and static locals are indexed with their linkage and constness.

        Returns
        ----------
        None
            Nothing.
    """
    project = _project()
    counter = {(item.path, item.item.is_definition) for item in project.variables["counter"]}
    Assertion.eq(counter, {("include/list.h", False), ("src/list.c", True)}, "invalid extern/definition split")
    Assertion(project.variables["LIMIT"][0].item.is_constant, "const variable not constant")
    Assertion(project.variables["calls"][0].item.local, "static local not flagged local")


def JT_project_includes_and_macros() -> None:
    """
        Includes resolve to project files; macros are indexed by name.

        Returns
        ----------
        None
            Nothing.
    """
    project = _project()
    main_include = project.includes["src/main.c"][0]
    Assertion.eq(project.resolve_include(main_include, "src/main.c"), "include/list.h", "unique-name resolution failed")
    list_include = project.includes["src/list.c"][0]
    Assertion.eq(project.resolve_include(list_include, "src/list.c"), "include/list.h", "relative resolution failed")
    Assertion.eq(list(project.macros), ["LIST_H"], "invalid macros")


def JT_unit_contexts() -> None:
    """
        Tokens know whether they are in a function body, header, condition or at file scope.

        Returns
        ----------
        None
            Nothing.
    """
    project = build_project_context({"a.c": b"int g;\nint f(int a)\n{\n    if (a)\n        return \"s\"[0];\n    return 0;\n}\n"})
    unit = project.unit("a.c")
    by_text = {token.text: unit.token_contexts(token) for token in unit.tokens if not token.is_trivia}
    Assertion(CodeContext.FILE_SCOPE in by_text["g"], "global not at file scope")
    Assertion(CodeContext.FUNCTION_HEADER in by_text["f"], "function name not in header")
    condition_token = next(token for token in unit.tokens if token.text == "a" and token.line == 4)
    Assertion({CodeContext.FUNCTION_BODY, CodeContext.CONDITION, CodeContext.CONTROL_HEADER} <= unit.token_contexts(condition_token), "invalid condition contexts")
    Assertion(CodeContext.STRING in by_text["\"s\""], "string context missing")


# ---------------------------------------------------------------------------
# Run
# ---------------------------------------------------------------------------

# Test group of sources/analysis/project.py and sources/analysis/unit.py.
JTT_JCCS_ANALYSIS_Project: JarTest = JarTest()
JTT_JCCS_ANALYSIS_Project.fetch()

if __name__ == "__main__":
    JTT_EXIT_CODE: int = JTT_JCCS_ANALYSIS_Project.run()
    raise SystemExit(JTT_EXIT_CODE or suite_exit_code(JTT_JCCS_ANALYSIS_Project))
