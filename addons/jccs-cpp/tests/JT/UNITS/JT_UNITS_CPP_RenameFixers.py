import dataclasses
import re
from collections.abc import Mapping
from types import MappingProxyType, SimpleNamespace
from typing import Any

from jarbin_toolkit_jartest import JarTest, Assertion

from jccs_api.fixers import Edit, FixContext
from jccs_api.testing import run_fix
from jccs_cpp.addon import ADDON
from jccs_cpp.facts import CppFacts, build_facts, build_index
from jccs_cpp.fixers import FIXERS
from jccs_cpp.fixers.common import analysed
from jccs_cpp.frontend import CppFrontend
from jccs_cpp.naming import conforming_name
from jccs_cpp.primitives.declarations import collect_entities
from jccs_cpp.scopes import binding_of, entity_at
from jccs_cpp.verifier import renamed_only

from ..helpers import analyse, source, suite_exit_code
from .JT_UNITS_CPP_Fixers import _fix


# Parameters of a snake_case naming check (CPPCORE-NL10).
SNAKE: Mapping[str, Any] = MappingProxyType({"style": ("snake_case",)})

# Parameters of the Hungarian prefix check (CPPCORE-NL5, its default pattern).
HUNGARIAN: Mapping[str, Any] = MappingProxyType({"forbid_pattern": re.compile(r"^(?:lpsz|psz|sz|lp|str|dw|ul|ui|ch|by|i|n|b|f|d|w|u)[A-Z]")})


def _check(text: str, line: int, column: int, expected: str, label: str, parameters: Mapping[str, Any] = SNAKE, path: str = "a.cc") -> None:
    """
        Assert the text `cpp:rename` gives for a diagnostic, and that fixing the result at the same place changes
        nothing (idempotence; a refused case is its own fixed text).

        Parameters
        ----------
        text : str
            The C++ text.
        line : int
            Line of the diagnostic.
        column : int
            Column of the diagnostic.
        expected : str
            The fixed text (the text itself for a refused case).
        label : str
            Assertion label.
        parameters : Mapping[str, Any]
            Parameters of the naming check.
        path : str
            Relative path of the file.

        Returns
        ----------
        None
            Nothing.
    """
    fixed: str = _fix("rename", text, line, column, parameters, path=path)
    Assertion.eq(fixed, expected, label)
    Assertion.eq(_fix("rename", fixed, line, column, parameters, path=path), fixed, f"{label} (idempotent)")


def JT_conforming_name() -> None:
    """
        CPP6: the new name follows the first style of the check, keeps or adds the required affixes, drops a Hungarian
        prefix, and is refused when it would be a keyword or would still be reported.

        Returns
        ----------
        None
            Nothing.
    """
    unit = analyse("int theResult;\nint strNew;\nint iCount;\nclass Url_table {};\n#define max_items 1\n", "a.cc")
    entities = {entity.name: entity for entity in collect_entities(unit)}
    Assertion.eq(conforming_name(entities["theResult"], SNAKE), "the_result", "snake_case")
    Assertion.eq(conforming_name(entities["theResult"], {"style": ("snake_case",), "suffix": "_"}, suffix="_"), "the_result_", "suffix added")
    Assertion.eq(conforming_name(entities["iCount"], HUNGARIAN), "count", "type prefix dropped")
    Assertion.eq(conforming_name(entities["strNew"], HUNGARIAN), None, "keyword refused")
    Assertion.eq(conforming_name(entities["Url_table"], {"style": ("upper_camel",)}), "UrlTable", "upper_camel")
    Assertion.eq(conforming_name(entities["max_items"], {"style": ("upper_snake",), "prefix": "DEMO_"}, prefix="DEMO_"), "DEMO_MAX_ITEMS", "prefix added")
    Assertion.eq(conforming_name(entities["theResult"], {"forbid_style": ("upper_snake",)}), None, "nothing to change")


def JT_scope_resolver() -> None:
    """
        CPP1: a local is bound from its declaration to the end of its scope without member names; a namespace-scope
        name is bound in the whole file; a name declared again in the region has no binding.

        Returns
        ----------
        None
            Nothing.
    """
    text: str = "struct P { int val; };\nint f(P p)\n{\n    int val = p.val;\n    return val;\n}\n"
    unit = analyse(text, "a.cc")
    local = binding_of(unit, entity_at(unit, 4, 9))
    Assertion(local is not None and local.kind == "local", "local binding")
    Assertion.eq([unit.tokens[index].line for index in local.references], [4, 5], "member name not bound")
    member = binding_of(unit, entity_at(unit, 1, 16))
    Assertion.eq(member, None, "member spelled like a local: refused")
    nested = analyse("int f()\n{\n    int val = 1;\n    {\n        int val = 2;\n        return val;\n    }\n}\n", "a.cc")
    Assertion.eq(binding_of(nested, entity_at(nested, 3, 9)), None, "declared again inside the region")


def JT_renamed_only_proof() -> None:
    """
        The proof of the renames: the same tokens but the renamed ones.

        Returns
        ----------
        None
            Nothing.
    """
    before = analyse("int f(int a) { return a; }\n", "a.cc")
    after = analyse("int f(int b) { return b; }\n", "a.cc")
    indexes = tuple(token.index for token in before.tokens if token.text == "a")
    Assertion.eq(renamed_only(before, after, "a", "b", indexes), None, "rename")
    Assertion(renamed_only(before, after, "a", "b", indexes[:1]) is not None, "a rename outside the indexes")
    Assertion(renamed_only(before, analyse("int f(int b) { return 0; }\n", "a.cc"), "a", "b", indexes) is not None, "other change")


def JT_rename_local() -> None:
    """
        C-38: a local variable, a parameter, a template parameter and a loop variable are renamed with every use in their
        scope (lambda captures included); member names and designated initialisers are not references. Refused: a new
        name already used in the function, a name used in a macro body, a name declared again in a nested scope.

        Returns
        ----------
        None
            Nothing.
    """
    _check("int f(int requestedSize)\n{\n    int theResult = requestedSize;\n    return theResult;\n}\n", 3, 9,
           "int f(int requestedSize)\n{\n    int the_result = requestedSize;\n    return the_result;\n}\n", "variable")
    _check("int f(int requestedSize)\n{\n    return requestedSize;\n}\n", 1, 11, "int f(int requested_size)\n{\n    return requested_size;\n}\n",
           "parameter")
    _check("template <int MaxSize>\nint f(int x)\n{\n    return x > MaxSize ? MaxSize : x;\n}\n", 1, 15,
           "template <int max_size>\nint f(int x)\n{\n    return x > max_size ? max_size : x;\n}\n", "template parameter")
    _check("int f()\n{\n    int theSum = 0;\n    auto g = [theSum](int x) { return x + theSum; };\n    return g(1);\n}\n", 3, 9,
           "int f()\n{\n    int the_sum = 0;\n    auto g = [the_sum](int x) { return x + the_sum; };\n    return g(1);\n}\n", "lambda capture")
    _check("int f()\n{\n    int s = 0;\n    for (int theIndex = 0; theIndex < 3; ++theIndex) { s += theIndex; }\n    return s;\n}\n", 4, 14,
           "int f()\n{\n    int s = 0;\n    for (int the_index = 0; the_index < 3; ++the_index) { s += the_index; }\n    return s;\n}\n", "loop variable")
    struct: str = "struct P { int myVal; };\n"
    _check(struct + "P f()\n{\n    int myVal = 2;\n    P p{.myVal = myVal};\n    p.myVal = myVal;\n    return p;\n}\n", 4, 9,
           struct + "P f()\n{\n    int my_val = 2;\n    P p{.myVal = my_val};\n    p.myVal = my_val;\n    return p;\n}\n", "member names kept")
    for text, line, column, label in (
        ("int f()\n{\n    int theResult = 1;\n    int the_result = 2;\n    return theResult + the_result;\n}\n", 3, 9, "new name in scope"),
        ("#define USE theResult\nint f()\n{\n    int theResult = 1;\n    return USE;\n}\n", 4, 9, "macro body"),
        ("int f()\n{\n    int theResult = 1;\n    {\n        int theResult = 2;\n        return theResult;\n    }\n}\n", 3, 9, "declared again"),
        ("int f()\n{\n    int New = 1;\n    return New;\n}\n", 3, 9, "keyword"),
    ):
        _check(text, line, column, text, label)


def JT_rename_file() -> None:
    """
        C-39: a name of internal linkage (static, unnamed namespace) is renamed in the whole file, qualified uses by a
        scope of the file included. Without a project view a name of external linkage is refused, as are a header, a
        library name, an override, a use qualified by a scope the file does not declare and a member used in a template.

        Returns
        ----------
        None
            Nothing.
    """
    _check("static int clampSize(int x)\n{\n    return x;\n}\nint g() { return clampSize(1); }\n", 1, 12,
           "static int clamp_size(int x)\n{\n    return x;\n}\nint g() { return clamp_size(1); }\n", "static function")
    _check("namespace {\nenum class Color { RED, LIGHT_BLUE };\nColor c = Color::RED;\n}\n", 2, 20,
           "namespace {\nenum class Color { red, LIGHT_BLUE };\nColor c = Color::red;\n}\n", "enumerator", {"forbid_style": ("upper_snake",)})
    _check("namespace {\nclass Queue {\n    int count;\n    int Get() { return count; }\n};\n}\n", 3, 9,
           "namespace {\nclass Queue {\n    int count_;\n    int Get() { return count_; }\n};\n}\n", "class member suffix",
           {"style": ("snake_case",), "suffix": "_"})
    for text, line, column, label, path in (
        ("int clampSize(int x)\n{\n    return x;\n}\n", 1, 5, "external linkage", "a.cc"),
        ("static int clampSize(int x)\n{\n    return x;\n}\n", 1, 12, "header", "a.h"),
        ("namespace {\nstruct B {\n    int Size() const;\n};\n}\n", 3, 9, "library name", "a.cc"),
        ("struct A { virtual int getValue(); };\nnamespace {\nstruct B : A {\n    int getValue() override;\n};\n}\n", 4, 9, "override", "a.cc"),
        ("namespace {\nint fooBar();\n}\nint x = lib::fooBar();\n", 2, 5, "foreign qualifier", "a.cc"),
        ("namespace {\nstruct S { int myVal; };\ntemplate <typename T>\nint g(T t) { return t.myVal; }\n}\n", 2, 16, "member in a template", "a.cc"),
    ):
        _check(text, line, column, text, label, path=path)


def JT_rename_macro() -> None:
    """
        C-41: a macro of a source file is renamed from its `#define`, prefix added; refused when the name appears
        before the definition, after an `#undef`, when an include follows, and in a header.

        Returns
        ----------
        None
            Nothing.
    """
    upper: Mapping[str, Any] = {"style": ("upper_snake",)}
    _check("#define max_items 16\n#ifdef max_items\nint f() { return max_items; }\n#endif\n", 1, 9,
           "#define MAX_ITEMS 16\n#ifdef MAX_ITEMS\nint f() { return MAX_ITEMS; }\n#endif\n", "macro", upper)
    _check("#define round_up(x) ((x) + 1)\nint f() { return round_up(1); }\n", 1, 9,
           "#define DEMO_ROUND_UP(x) ((x) + 1)\nint f() { return DEMO_ROUND_UP(1); }\n", "prefix", {"style": ("upper_snake",), "prefix": "DEMO_"})
    for text, line, label, path in (
        ("#ifndef max_items\n#define max_items 16\n#endif\n", 2, "tested before", "a.cc"),
        ("#define max_items 16\n#undef max_items\nint max_items;\n", 1, "used after undef", "a.cc"),
        ("#define max_items 16\n#include \"b.h\"\n", 1, "include after", "a.cc"),
        ("#define max_items 16\n", 1, "header", "a.h"),
    ):
        _check(text, line, 9, text, label, upper, path)


def JT_rename_type_prefix() -> None:
    """
        C-42: the Hungarian prefix is dropped (`iCount` becomes `count`); refused when the rest is a keyword or clashes.

        Returns
        ----------
        None
            Nothing.
    """
    _check("int f(const char* szName)\n{\n    return szName != nullptr;\n}\n", 1, 19, "int f(const char* name)\n{\n    return name != nullptr;\n}\n",
           "parameter", HUNGARIAN)
    _check("int f()\n{\n    int strNew = 1;\n    return strNew;\n}\n", 3, 9, "int f()\n{\n    int strNew = 1;\n    return strNew;\n}\n", "keyword", HUNGARIAN)
    _check("int f(int count)\n{\n    int iCount = 1;\n    return iCount + count;\n}\n", 3, 9, "int f(int count)\n{\n    int iCount = 1;\n    return iCount + count;\n}\n",
           "clash", HUNGARIAN)


def JT_project_standard() -> None:
    """
        C-52: the fixers analyse a text at the project's `[addon:cpp] standard`, as the check did (`char8_t` is an
        identifier in C++17, a keyword in C++20); without a project view, at the default standard.

        Returns
        ----------
        None
            Nothing.
    """
    diagnostic: Any = SimpleNamespace(location=SimpleNamespace(line=1, column=1), data=MappingProxyType({}))
    project: Any = SimpleNamespace(available=True, settings=lambda addon=None: {"standard": 17}, hints=lambda language=None: MappingProxyType({}))
    configured: FixContext = FixContext(source("int char8_t = 1;\n", "a.cc"), None, diagnostic, project=project)
    plain: FixContext = FixContext(source("int char8_t = 2;\n", "a.cc"), None, diagnostic)
    Assertion.eq(analysed(configured).standard, 17, "project standard")
    Assertion.eq(analysed(configured).tokens[2].kind, "identifier", "C++17 lexing")
    Assertion.eq(analysed(plain).standard, 20, "default standard")
    Assertion.eq(analysed(plain).tokens[2].kind, "keyword", "C++20 lexing")


def JT_rename_comment_mentions() -> None:
    """
        A rename also rewrites the backticked mentions of the old name in the comments of its region (as comment
        templates write them); other words of the comments stay. The proof accepts that comment change only with
        `comments`.

        Returns
        ----------
        None
            Nothing.
    """
    kcamel: Mapping[str, Any] = {"style": ("k_camel",)}
    _check("// Describe what `maxSize` holds; maxSize stays.\nstatic const int maxSize = 8;\nint f() { return maxSize; }\n", 2, 18,
           "// Describe what `kMaxSize` holds; maxSize stays.\nstatic const int kMaxSize = 8;\nint f() { return kMaxSize; }\n", "file rename", kcamel)
    _check("int f()\n{\n    // `theSum` counts.\n    int theSum = 0;\n    return theSum;\n}\n", 4, 9,
           "int f()\n{\n    // `the_sum` counts.\n    int the_sum = 0;\n    return the_sum;\n}\n", "local rename")
    before = analyse("// `a`\nint a;\n", "a.cc")
    after = analyse("// `b`\nint b;\n", "a.cc")
    indexes = tuple(token.index for token in before.tokens if token.text == "a")
    Assertion.eq(renamed_only(before, after, "a", "b", indexes, comments=True), None, "comments mapped")
    Assertion(renamed_only(before, after, "a", "b", indexes) is not None, "comments compared exactly")


def JT_rename_with_comment_template() -> None:
    """
        The Google pass with `comment_template` and `rename` on one global constant and one class: the template is
        written with the new name (the two fixes conflict, the template waits for the next pass).

        Returns
        ----------
        None
            Nothing.
    """
    text: str = "const int maxSize = 8;\n\nclass url_table {\n public:\n  int Get() const { return 1; }\n};\n"
    result = run_fix({"a.cc": text}, "[rulesets]\ncpp = google\n", (ADDON,), ("cpp",),
                     only=("CPPGOOGLE-D5", "CPPGOOGLE-D6", "CPPGOOGLE-N2", "CPPGOOGLE-N4"), unsafe=True)
    Assertion.eq(result.files["a.cc"], ("// Describe what `kMaxSize` holds and why it is global.\nconst int kMaxSize = 8;\n\n"
                                        "// Describe what `UrlTable` is for and how to use it.\nclass UrlTable {\n public:\n  int Get() const { return 1; }\n};\n"),
                 "template names the new name")
    Assertion(result.converged, "converged")


def JT_rename_run() -> None:
    """
        `jccs check --fix --unsafe-fixes` renames in-file names of the core and Google rules, and leaves a name another
        file of the project names (FIXES-08: multi-file renames wait for C6).

        Returns
        ----------
        None
            Nothing.
    """
    core: str = ("#define max_items 16\n\nnamespace jobQueue {\n\nconstexpr int maxJobs = 8;\n\nint clampSize(int requestedSize)\n{\n"
                 "    int theResult = requestedSize;\n    return theResult > maxJobs ? max_items : theResult;\n}\n\n}\n")
    other: str = "namespace jobQueue {\nint clampSize(int requestedSize);\n}\n"
    result = run_fix({"a.cpp": core, "b.cpp": other}, "[rulesets]\ncpp = core\n", (ADDON,), ("cpp",), only=("CPPCORE-NL10", "CPPCORE-NL9"), unsafe=True)
    Assertion.eq(result.files["a.cpp"], ("#define MAX_ITEMS 16\n\nnamespace jobQueue {\n\nconstexpr int max_jobs = 8;\n\nint clampSize(int requested_size)\n{\n"
                                         "    int the_result = requested_size;\n    return the_result > max_jobs ? MAX_ITEMS : the_result;\n}\n\n}\n"), "core")
    Assertion.eq(result.files["b.cpp"], "namespace jobQueue {\nint clampSize(int requested_size);\n}\n", "other file: parameter only")
    google: str = ("#define round_up(x) ((x) + 1)\n\nclass url_table {\n public:\n  int Get() const { return round_up(count); }\n\n private:\n"
                   "  int count;\n};\n")
    fixed = run_fix({"a.cc": google}, "[rulesets]\ncpp = google\n\n[addon:cpp]\nproject_name = demo\n", (ADDON,), ("cpp",),
                    only=("CPPGOOGLE-N2", "CPPGOOGLE-N3", "CPPGOOGLE-N7"), unsafe=True)
    Assertion.eq(fixed.files["a.cc"], ("#define DEMO_ROUND_UP(x) ((x) + 1)\n\nclass UrlTable {\n public:\n  int Get() const { return DEMO_ROUND_UP(count_); }\n\n"
                                       " private:\n  int count_;\n};\n"), "google")
    Assertion(result.converged and fixed.converged, "converged")


def _run_until_stable(files: Mapping[str, str], only: tuple[str, ...], config: str = "[rulesets]\ncpp = core\n") -> tuple[dict[str, str], int]:
    """
        Run `jccs check --fix --unsafe-fixes` again until it applies nothing (a multi-file fix is applied alone in its
        pass, so a project with several renames needs more than one run of five passes).

        Parameters
        ----------
        files : Mapping[str, str]
            Content by path.
        only : tuple[str, ...]
            Selectors of the run.
        config : str
            Content of `.JCCS/jccs.ini`.

        Returns
        ----------
        tuple[dict[str, str], int]
            (texts after the last run, fixes applied by the last run: 0 when stable).
    """
    texts: dict[str, str] = dict(files)
    applied: int = 0
    for _ in range(4):
        result: Any = run_fix(texts, config, (ADDON,), ("cpp",), only=only, unsafe=True)
        texts = dict(result.files)
        applied = len(result.applied)
        if not applied:
            break
    return texts, applied


def _unchanged(files: Mapping[str, str], only: tuple[str, ...], label: str) -> None:
    """
        Assert that `jccs check --fix --unsafe-fixes` changes no file of a project (a refused project rename).

        Parameters
        ----------
        files : Mapping[str, str]
            Content by path.
        only : tuple[str, ...]
            Selectors of the run.
        label : str
            Assertion label.

        Returns
        ----------
        None
            Nothing.
    """
    result: Any = run_fix(files, "[rulesets]\ncpp = core\n", (ADDON,), ("cpp",), only=only, unsafe=True)
    Assertion.eq(dict(result.files), dict(files), label)


# A header, its source file and a user of it, with names of the core naming rules in the wrong style.
PROJECT: Mapping[str, str] = MappingProxyType({
    "include/queue.h": ("#ifndef QUEUE_H\n#define QUEUE_H\n\n#define max_items 16\n\nnamespace taskQueue {\n\nconstexpr int maxJobs = 8;\n\n"
                        "enum class Mode { Fast, Slow };\n\nclass job_queue {\npublic:\n    int pushJob(int job_id);\n    int jobCount;\n};\n\n"
                        "int clampSize(int requested);\n\n}\n\n#endif\n"),
    "src/queue.cpp": ("#include \"queue.h\"\n\nnamespace taskQueue {\n\n// Add `jobCount` jobs.\nint job_queue::pushJob(int job_id)\n{\n"
                      "    jobCount = jobCount + job_id;\n    return jobCount > maxJobs ? max_items : jobCount;\n}\n\n"
                      "int clampSize(int requested)\n{\n    return requested;\n}\n\n}\n"),
    "src/main.cpp": ("#include \"queue.h\"\n\nint main()\n{\n    taskQueue::job_queue queue;\n    taskQueue::Mode mode = taskQueue::Mode::Fast;\n\n"
                     "    queue.pushJob(taskQueue::clampSize(3));\n    return mode == taskQueue::Mode::Slow ? 0 : queue.jobCount;\n}\n"),
})


def JT_rename_project() -> None:
    """
        C-40: a type, a function, a method, a data member, an enumerator, a namespace, a constant and a macro of a header
        are renamed in every file of the project that names them, as one multi-file fix each, comment mentions
        included; a second run changes nothing (idempotence). A namespace and a class whose names share a collision key
        (`jobQueue`, `job_queue`) both keep their names (plan 37, HARDEN-01).

        Returns
        ----------
        None
            Nothing.
    """
    texts, applied = _run_until_stable(PROJECT, ("CPPCORE-NL10", "CPPCORE-NL9", "CPPCORE-NL17B", "CPPCORE-ENUM5"))
    Assertion.eq(texts["include/queue.h"], ("#ifndef QUEUE_H\n#define QUEUE_H\n\n#define MAX_ITEMS 16\n\nnamespace task_queue {\n\n"
                                            "constexpr int max_jobs = 8;\n\nenum class Mode { fast, slow };\n\nclass Job_queue {\npublic:\n"
                                            "    int push_job(int job_id);\n    int job_count;\n};\n\nint clamp_size(int requested);\n\n}\n\n#endif\n"), "header")
    Assertion.eq(texts["src/queue.cpp"], ("#include \"queue.h\"\n\nnamespace task_queue {\n\n// Add `job_count` jobs.\nint Job_queue::push_job(int job_id)\n{\n"
                                          "    job_count = job_count + job_id;\n    return job_count > max_jobs ? MAX_ITEMS : job_count;\n}\n\n"
                                          "int clamp_size(int requested)\n{\n    return requested;\n}\n\n}\n"), "source")
    Assertion.eq(texts["src/main.cpp"], ("#include \"queue.h\"\n\nint main()\n{\n    task_queue::Job_queue queue;\n    task_queue::Mode mode = task_queue::Mode::fast;\n\n"
                                         "    queue.push_job(task_queue::clamp_size(3));\n    return mode == task_queue::Mode::slow ? 0 : queue.job_count;\n}\n"), "user")
    Assertion.eq(applied, 0, "idempotent")
    clash: dict[str, str] = {path: text.replace("taskQueue", "jobQueue") for path, text in PROJECT.items()}
    texts, _ = _run_until_stable(clash, ("CPPCORE-NL10", "CPPCORE-NL9", "CPPCORE-NL17B", "CPPCORE-ENUM5"))
    Assertion(all("jobQueue" in text for text in texts.values()) and "class job_queue" in texts["include/queue.h"],
              "namespace jobQueue and class job_queue share a collision key: both kept (HARDEN-01)")


def JT_rename_project_refused() -> None:
    """
        C-40 refusals: a file that names the function without including its header, an override of a base outside the
        project, a library name, a call in a template (dependent), a `using namespace` of another library, a new name
        another file already uses, a member of the same spelling in another file, and macros tested before their
        `#define` (a build flag default) or before the include of their header.

        Returns
        ----------
        None
            Nothing.
    """
    header: str = "int clampSize(int value);\n"
    source_file: str = "#include \"a.h\"\n\nint clampSize(int value)\n{\n    return value;\n}\n"
    nl10: tuple[str, ...] = ("CPPCORE-NL10",)
    _unchanged({"a.h": header, "a.cpp": source_file, "b.cpp": "int clampSize(int value);\n\nint g()\n{\n    return clampSize(1);\n}\n"}, nl10,
               "header not included")
    _unchanged({"a.h": "#include <lib/base.h>\n\nclass Widget : public lib::Base {\npublic:\n    void onEvent() override;\n};\n",
                "b.cpp": "#include \"a.h\"\n\nvoid g(Widget& w)\n{\n    w.onEvent();\n}\n"}, nl10, "override of an outside base")
    _unchanged({"a.h": "class Box {\npublic:\n    int Size() const;\n};\n", "b.cpp": "#include \"a.h\"\n\nint g(const Box& b)\n{\n    return b.Size();\n}\n"},
               nl10, "library name")
    _unchanged({"a.h": header, "a.cpp": source_file, "b.cpp": "#include \"a.h\"\n\ntemplate <typename T>\nint g(T t)\n{\n    return clampSize(t);\n}\n"},
               nl10, "call in a template")
    _unchanged({"a.h": header, "a.cpp": source_file, "b.cpp": "#include \"a.h\"\n\nusing namespace std;\n\nint g()\n{\n    return clampSize(1);\n}\n"},
               nl10, "using namespace of another library")
    _unchanged({"a.h": header, "a.cpp": source_file, "b.cpp": "#include \"a.h\"\n\nint g()\n{\n    int clamp_size = 1;\n    return clampSize(clamp_size);\n}\n"},
               nl10, "new name used elsewhere")
    _unchanged({"a.h": header, "a.cpp": source_file, "b.cpp": "#include \"a.h\"\n\nstruct Limits {\n    int clampSize;\n};\n"},
               nl10, "member of the same spelling")
    nl9: tuple[str, ...] = ("CPPCORE-NL9",)
    _unchanged({"a.h": "#ifndef buffer_size\n#define buffer_size 64\n#endif\n", "b.cpp": "#include \"a.h\"\n\nint g()\n{\n    return buffer_size;\n}\n"},
               nl9, "build flag default")
    _unchanged({"a.h": "#define buffer_size 64\n", "b.cpp": "#ifdef buffer_size\n#error no\n#endif\n#include \"a.h\"\n\nint g()\n{\n    return buffer_size;\n}\n"},
               nl9, "tested before the include")


def _view(files: Mapping[str, str], unknown: str = "", used_by_c: bool = False) -> Any:
    """
        Project view of C++ texts held in memory, as `FixContext.project` gives it (files, units' hints, facts index,
        macros, C uses).

        Parameters
        ----------
        files : Mapping[str, str]
            Content by path.
        unknown : str
            A path whose facts have no `references` (an index that cannot list every reference).
        used_by_c : bool
            Whether a C file of the project uses every name.

        Returns
        ----------
        Any
            The view.
    """
    sources: dict[str, Any] = {path: source(text, path) for path, text in files.items()}
    frontend: CppFrontend = CppFrontend()
    hints: Mapping[str, Any] = frontend.hints(tuple(sources.values()), {})
    facts: dict[str, CppFacts] = {}
    for path, file in sources.items():
        unit: Any = frontend.analyse(file, hints)
        facts[path] = build_facts(unit.tree, unit.tokens)
        if path == unknown:
            facts[path] = dataclasses.replace(facts[path], references=None)
    index: Any = build_index(facts)
    return SimpleNamespace(available=True, index=lambda language=None: index, macro_names=lambda: frozenset(), is_used_outside=lambda name: used_by_c,
                           files=lambda language=None, kinds=(): tuple(sources.values()), settings=lambda addon=None: MappingProxyType({}),
                           hints=lambda language=None: hints)


def JT_rename_project_proof() -> None:
    """
        C-40 proof: the multi-file fix carries the edits of the other files (`Edit.path`), the proof holds in each file
        with its own context, and fails on a file where one reference is left; an index without the spellings of a
        file and a name a C file uses give no fix.

        Returns
        ----------
        None
            Nothing.
    """
    files: dict[str, str] = {"a.h": "int clampSize(int value);\n", "b.cpp": "#include \"a.h\"\n\nint g()\n{\n    return clampSize(1) + clampSize(2);\n}\n"}
    diagnostic: Any = SimpleNamespace(location=SimpleNamespace(path="a.h", line=1, column=5), data=MappingProxyType({}))
    fixer: Any = next(item for item in FIXERS if item.kind == "rename")

    def context(path: str, view: Any) -> FixContext:
        """
            Fix context of one file of the project, with the diagnostic in `a.h`.

            Parameters
            ----------
            path : str
                The file.
            view : Any
                The project view.

            Returns
            ----------
            FixContext
                The context.
        """
        return FixContext(source(files[path], path), None, diagnostic, SNAKE, project=view)

    view: Any = _view(files)
    edits: tuple[Edit, ...] = fixer.propose(context("a.h", view))
    Assertion.eq(sorted({edit.path for edit in edits}), ["", "b.cpp"], "edits of two files")
    other: str = files["b.cpp"]
    for edit in sorted((edit for edit in edits if edit.path == "b.cpp"), reverse=True):
        other = other[:edit.start] + edit.replacement + other[edit.end:]
    Assertion.eq(other, "#include \"a.h\"\n\nint g()\n{\n    return clamp_size(1) + clamp_size(2);\n}\n", "other file")
    Assertion(fixer.proof(context("b.cpp", view), other), "proof in the other file")
    Assertion(not fixer.proof(context("b.cpp", view), other.replace("clamp_size(2)", "clampSize(2)")), "one reference left")
    Assertion.eq(fixer.propose(context("a.h", _view(files, unknown="b.cpp"))), (), "unknown spellings")
    Assertion.eq(fixer.propose(context("a.h", _view(files, used_by_c=True))), (), "used by a C file")


def JT_rename_collision_key() -> None:
    """
        A rename is refused when another name of the file, or for a project rename a name a project file references,
        shares the collision key of the new name (plan 37, HARDEN-01): `fooBar` and `FooBar` never both become
        `foo_bar`, whatever the scope; a name of another key is still renamed.

        Returns
        ----------
        None
            Nothing.
    """
    both: str = "int f(int fooBar, int FooBar)\n{\n    return fooBar - FooBar;\n}\n"
    _check(both, 1, 11, both, "parameters of one function")
    _check(both, 1, 23, both, "the other parameter")
    nested: str = "static int countAll = 1;\n\nint f()\n{\n    int count_all = 2;\n    return countAll + count_all;\n}\n"
    _check(nested, 1, 12, nested, "file name and a local of the same key")
    _check("int f(int fooBar, int other)\n{\n    return fooBar - other;\n}\n", 1, 11,
           "int f(int foo_bar, int other)\n{\n    return foo_bar - other;\n}\n", "no other name of the key")
    files: dict[str, str] = {"a.h": "int clampSize(int value);\n", "a.cpp": "#include \"a.h\"\n\nint clampSize(int value)\n{\n    return value;\n}\n",
                             "b.cpp": "#include \"a.h\"\n\nint ClampSize = 2;\n\nint g()\n{\n    return clampSize(ClampSize);\n}\n"}
    _unchanged(files, ("CPPCORE-NL10",), "project name of the same key")
    result: Any = run_fix({"a.cpp": both}, "[rulesets]\ncpp = core\n", (ADDON,), ("cpp",), only=("CPPCORE-NL10",), unsafe=True)
    Assertion.eq((len(result.applied), result.files["a.cpp"]), (0, both), "run: nothing applied")


def JT_rename_public_name() -> None:
    """
        A non-static name of a header that a file outside the project's C++ files uses is not renamed (plan 37,
        HARDEN-02, the rule of plan 28 kept), whatever `rename_public` says; the same name used inside the project only
        is renamed in every file.

        Returns
        ----------
        None
            Nothing.
    """
    files: dict[str, str] = {"include/api.h": "int clampSize(int value);\n",
                             "src/api.cpp": "#include \"api.h\"\n\nint clampSize(int value)\n{\n    return value;\n}\n"}
    diagnostic: Any = SimpleNamespace(location=SimpleNamespace(path="include/api.h", line=1, column=5), data=MappingProxyType({}))
    fixer: Any = next(item for item in FIXERS if item.kind == "rename")
    for public in (False, True):
        parameters: Mapping[str, Any] = MappingProxyType({**SNAKE, "rename_public": public})
        outside: FixContext = FixContext(source(files["include/api.h"], "include/api.h"), None, diagnostic, parameters, project=_view(files, used_by_c=True))
        Assertion.eq(fixer.propose(outside), (), f"used outside the project, rename_public={public}")
    inside: FixContext = FixContext(source(files["include/api.h"], "include/api.h"), None, diagnostic, SNAKE, project=_view(files))
    Assertion.eq(sorted({edit.path for edit in fixer.propose(inside)}), ["", "src/api.cpp"], "used inside the project only")


# ---------------------------------------------------------------------------
# Run
# ---------------------------------------------------------------------------

# Tests of the rename fixer of plan 28 (C-38 to C-42), its scope resolver (CPP1), naming adapter (CPP6) and
# the analysis at the project standard (C-52).
JTT_CPP_UNITS_RenameFixers: JarTest = JarTest()
JTT_CPP_UNITS_RenameFixers.fetch()

if __name__ == "__main__":
    JTT_EXIT_CODE: int = JTT_CPP_UNITS_RenameFixers.run()
    raise SystemExit(JTT_EXIT_CODE or suite_exit_code(JTT_CPP_UNITS_RenameFixers))
