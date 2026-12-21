from collections.abc import Mapping
from types import MappingProxyType, SimpleNamespace
from typing import Any

from jarbin_toolkit_jartest import JarTest, Assertion

from sources.analysis.project import ProjectContext, build_project_context
from sources.analysis.source import SourceFile, build_source_file
from sources.configs.project import ProjectConfig
from sources.engine.plan import ActivePlan, build_plan
from sources.fixers.engine import fix_project
from sources.fixers.model import Edit, FixContext
from sources.fixers.project import USES_MEMO_KEY, FixProject, NameUse
from sources.fixers.text import StripTrailingWhitespace
from sources.rules.catalog import RuleCatalog
from tests.JT.helpers import suite_exit_code


# A small C project: a header with a macro and a prototype, two files that define, call and use names.
PROJECT_FILES: Mapping[str, bytes] = MappingProxyType({
    "include/tools.h": b"#ifndef TOOLS_H\n#define TOOLS_H\n\n#define LIMIT 4\n\ntypedef int count_t;\n\nint helper(int value);\nextern int shared;\n\n#endif\n",
    "src/tools.c": b"#include \"tools.h\"\n\nint shared = 1;\nstatic int hidden = 2;\n\nint helper(int value)\n{\n    return value + hidden;\n}\n\nint local_only(void)\n{\n    return helper(shared);\n}\n",
    "src/main.c": b"#include \"../include/tools.h\"\n\nint main(void)\n{\n    count_t total = helper(LIMIT);\n\n    return total + shared;\n}\n",
})

# Rule of the trailing-spaces fixer, whose `propose` the wiring test wraps to see the context the engine builds.
TRAILING_RULE: tuple[str, ...] = ("jccs:epitech/global_scope/trailing_spaces",)


def _project() -> ProjectContext:
    """
        Project context of PROJECT_FILES.

        Returns
        ----------
        ProjectContext
            The context.
    """
    return build_project_context(dict(PROJECT_FILES))


def JT_fix_project_uses_callers_definitions() -> None:
    """
        `FixProject` gives the uses, calls and definitions of a name with their positions, by path then offset, and
        `is_used_outside` answers for the file it is bound to.

        Returns
        ----------
        None
            Nothing.
    """
    project: ProjectContext = _project()
    view: FixProject = FixProject(project, "src/tools.c")
    Assertion.eq(view.path, "src/tools.c", "bound path")
    Assertion(view.available, "a view over a project is available")
    Assertion.eq(view.callers("helper"), (NameUse("src/main.c", 5, 21, 68, "main"), NameUse("src/tools.c", 13, 12, 148, "local_only")), "callers of helper")
    Assertion.eq([(use.path, use.line, use.function) for use in view.uses("shared")], [("src/main.c", 7, "main"), ("src/tools.c", 13, "local_only")], "uses of shared")
    Assertion.eq(view.definitions("helper"), (NameUse("src/tools.c", 6, 5, 64, None),), "definition of helper (not the prototype)")
    Assertion.eq([(use.path, use.line, use.column) for use in view.definitions("shared")], [("src/tools.c", 3, 5)], "definition of shared (not the extern)")
    Assertion.eq(view.definitions("hidden")[0].line, 4, "a static variable is defined too")
    Assertion(view.is_used_outside("helper") and view.is_used_outside("shared"), "helper and shared are used by main.c")
    Assertion(not view.is_used_outside("hidden") and not view.is_used_outside("local_only"), "hidden and local_only are not")
    Assertion(FixProject(project, "src/main.c").is_used_outside("helper"), "helper is used by tools.c for main.c")
    Assertion.eq((view.uses("missing"), view.callers("missing"), view.definitions("missing")), ((), (), ()), "an unknown name")
    source: str = project.files["src/main.c"].text
    use: NameUse = view.callers("helper")[0]
    Assertion.eq(source[use.offset:use.offset + len("helper")], "helper", "the offset points at the name")


def JT_fix_project_is_cached() -> None:
    """
        Answers are kept in the memo of the project, shared by every view of the run (one per fix).

        Returns
        ----------
        None
            Nothing.
    """
    project: ProjectContext = _project()
    first: tuple[NameUse, ...] = FixProject(project, "src/tools.c").callers("helper")
    Assertion(("callers", "helper") in project._memo[USES_MEMO_KEY], "the calls are in the memo")
    Assertion(FixProject(project, "src/main.c").callers("helper") is first, "another view reads the memo")
    Assertion(FixProject(project, "a.c").index("c") is FixProject(project, "b.c").index("c"), "the index is linked once")


def JT_fix_project_includes_and_macros() -> None:
    """
        `resolve_include` resolves a quoted target like the checks (relative, root, unique file name), from the bound
        file or another one; `macro_names` gives the macros of the project.

        Returns
        ----------
        None
            Nothing.
    """
    project: ProjectContext = _project()
    view: FixProject = FixProject(project, "src/main.c")
    Assertion.eq(view.resolve_include("../include/tools.h"), "include/tools.h", "relative to the file")
    Assertion.eq(view.resolve_include("tools.h"), "include/tools.h", "by unique file name")
    Assertion.eq(view.resolve_include("tools.h", "src/tools.c"), "include/tools.h", "from another file")
    Assertion.eq(view.resolve_include("stdio.h"), None, "a system header")
    Assertion.eq(view.resolve_include(""), None, "an empty target")
    Assertion.eq(view.macro_names(), frozenset({"TOOLS_H", "LIMIT"}), "macro names")


def JT_fix_project_units_hints_settings() -> None:
    """
        Files, units, the C index, hints and settings: the C hints are the typedef names of the project, `analyse`
        parses a new text with them, a vanilla language has no addon settings, and an explicit addon name reads its
        section.

        Returns
        ----------
        None
            Nothing.
    """
    project: ProjectContext = build_project_context(dict(PROJECT_FILES), addon_settings={"cpp": {"standard": "c++20"}})
    view: FixProject = FixProject(project, "src/main.c")
    Assertion.eq([source.path for source in view.files("c")], ["include/tools.h", "src/main.c", "src/tools.c"], "files of a language")
    Assertion(view.unit() is project.unit("src/main.c") and view.unit("src/tools.c") is project.unit("src/tools.c"), "units as checked")
    Assertion(view.index() is not None and view.index("python") is None, "index of the language of the file, None for another")
    Assertion.eq(dict(view.hints()), {"type_names": frozenset({"count_t"})}, "C hints")
    Assertion.eq(dict(view.settings()), {}, "a vanilla language has no addon section")
    Assertion.eq(dict(view.settings("cpp")), {"standard": "c++20"}, "an explicit section")
    Assertion(view.analyse(project.files["src/main.c"]) is project.language_unit("src/main.c"), "the text of the project gives its unit")
    edited: SourceFile = build_source_file("src/main.c", project.files["src/main.c"].raw + b"\n", language="c")
    unit: Any = view.analyse(edited)
    Assertion(unit is not None and unit is not project.language_unit("src/main.c"), "analyse builds a new unit for a new text")
    Assertion(not unit.errors, "the typedef name of the header is known: the declaration parses")
    Assertion(view.analyse(edited) is unit, "the unit of a new text is kept")


def JT_fix_project_addon_language() -> None:
    """
        For an addon language, `settings()` reads the section of the addon that provides it, `hints()` the hints of
        its pre-pass, and `analyse` gives them to the configured frontend of the run.

        Returns
        ----------
        None
            Nothing.
    """
    received: list[Mapping[str, Any]] = []
    source: SourceFile = build_source_file("app.fake", b"x\n", language="fake")
    frontend: Any = SimpleNamespace(analyse=lambda item, hints: received.append(hints) or ("unit", item.path))
    context: Any = SimpleNamespace(
        files={"app.fake": source}, addon_settings={"fake": {"width": 100}}, _memo={}, root=".", type_names=frozenset(),
        languages=SimpleNamespace(origin=lambda language: SimpleNamespace(addon="fake") if language == "fake" else None),
        frontend=lambda language: frontend if language == "fake" else None,
        language_hints=lambda language: MappingProxyType({"first_party": ("app",)}) if language == "fake" else MappingProxyType({}),
    )
    view: FixProject = FixProject(context, "app.fake")
    Assertion.eq(dict(view.settings()), {"width": 100}, "section of the addon of the language")
    Assertion.eq(dict(view.settings("other")), {}, "an absent section")
    Assertion.eq(dict(view.hints()), {"first_party": ("app",)}, "hints of the language")
    Assertion.eq(view.analyse(source), ("unit", "app.fake"), "unit of the configured frontend")
    Assertion.eq([dict(hints) for hints in received], [{"first_party": ("app",)}], "the frontend received the hints")
    Assertion(view.analyse(build_source_file("x.txt", b"x\n")) is None, "a file without language")


def JT_fix_project_empty() -> None:
    """
        The default view of a hand-built `FixContext` has no project and answers empty.

        Returns
        ----------
        None
            Nothing.
    """
    view: FixProject = FixContext.__dataclass_fields__["project"].default  # type: ignore[assignment]
    Assertion(not view.available and view.path == "", "no project")
    Assertion.eq((view.files(), view.unit(), view.index("c"), dict(view.settings()), dict(view.hints())), ((), None, None, {}, {}), "empty answers")
    Assertion.eq((view.uses("x"), view.callers("x"), view.definitions("x"), view.macro_names()), ((), (), (), frozenset()), "no C facts")
    Assertion(not view.is_used_outside("x") and view.resolve_include("a.h") is None, "nothing outside, no include")
    Assertion(view.analyse(build_project_context({"a.c": b"int x;\n"}).files["a.c"]) is None, "no frontend")


def JT_engine_gives_the_project_view() -> None:
    """
        `collect_fixes` hands each fixer a `FixProject` bound to the file of its diagnostic, over the project of the
        pass.

        Returns
        ----------
        None
            Nothing.
    """
    seen: list[FixProject] = []
    original: Any = StripTrailingWhitespace.propose

    def spy(self: StripTrailingWhitespace, context: FixContext) -> tuple[Edit, ...]:
        """
            Record the project view, then propose as usual.

            Parameters
            ----------
            self : StripTrailingWhitespace
                The fixer.
            context : FixContext
                The context.

            Returns
            ----------
            tuple[Edit, ...]
                The edits of the real fixer.
        """
        seen.append(context.project)
        return original(self, context)

    plan: ActivePlan = build_plan(RuleCatalog.load(), ProjectConfig(), only=TRAILING_RULE)
    StripTrailingWhitespace.propose = spy  # type: ignore[method-assign]
    try:
        fix_project(plan, {"a.c": b"int x; \n", "b.c": b"int y;\n"})
    finally:
        StripTrailingWhitespace.propose = original  # type: ignore[method-assign]
    Assertion(seen and all(view.available and view.path == "a.c" for view in seen), "a view bound to the file of the diagnostic")
    Assertion.eq([source.path for source in seen[0].files()], ["a.c", "b.c"], "the whole project")


# ---------------------------------------------------------------------------
# Run
# ---------------------------------------------------------------------------

# Test group of the project view of the fix context (sources/fixers/project.py, plan 28 C5).
JTT_JCCS_FIXERS_Project: JarTest = JarTest()
JTT_JCCS_FIXERS_Project.fetch()

if __name__ == "__main__":
    JTT_EXIT_CODE: int = JTT_JCCS_FIXERS_Project.run()
    raise SystemExit(JTT_EXIT_CODE or suite_exit_code(JTT_JCCS_FIXERS_Project))
