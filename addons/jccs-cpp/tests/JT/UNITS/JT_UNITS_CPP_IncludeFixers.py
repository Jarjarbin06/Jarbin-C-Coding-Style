from types import MappingProxyType, SimpleNamespace
from typing import Any

from jarbin_toolkit_jartest import JarTest, Assertion

from jccs_api.fixers import Edit, FixContext
from jccs_api.testing import run_fix
from jccs_cpp.addon import ADDON
from jccs_cpp.fixers import FIXERS
from jccs_cpp.fixers.common import analysed, apply_edits
from jccs_cpp.fixers.tokens import include_edits

from ..helpers import source, suite_exit_code
from .JT_UNITS_CPP_Fixers import _fix


# Configuration of the Google runs: headers named *.h are C++ headers.
GOOGLE: str = "[rulesets]\ncpp = google\n[files]\n*.h = cpp:header\n"

# Configuration of the core runs.
CORE: str = "[rulesets]\ncpp = core\n[files]\n*.h = cpp:header\n"

# A project header with a guard.
HEADER: str = "#ifndef SRC_B_H_\n#define SRC_B_H_\n\nint B();\n\n#endif  // SRC_B_H_\n"


def _inserted(text: str, target: str, angled: bool = True, path: str = "a.cc") -> str:
    """
        Text after the include insertion helper (CPP5) adds an include.

        Parameters
        ----------
        text : str
            The C++ text.
        target : str
            Text between the delimiters.
        angled : bool
            Whether the include uses `<...>`.
        path : str
            Relative path.

        Returns
        ----------
        str
            The text with the include (unchanged when none is needed or the place is unknown).
    """
    diagnostic: Any = SimpleNamespace(location=SimpleNamespace(line=1, column=1), data=MappingProxyType({}))
    context: FixContext = FixContext(source(text, path), None, diagnostic, MappingProxyType({}))
    edits: tuple[Edit, ...] | None = include_edits(context, analysed(context), target, angled)
    return apply_edits(text, edits or ())


def _project_fix(kind: str, text: str, path: str, paths: tuple[str, ...], data: dict[str, str], check: str = "") -> str:
    """
        Text after one fixer, for a diagnostic at line 1, in a project view that lists some files (`project.files`; a
        stub of the C5 view: the engine verifies the fixes of project checks on the file alone, so `run_fix` cannot show
        them).

        Parameters
        ----------
        kind : str
            Kind of the fixer.
        text : str
            The C++ text.
        path : str
            Relative path of the file.
        paths : tuple[str, ...]
            The other files of the project.
        data : dict[str, str]
            Data of the diagnostic.
        check : str
            The `check` parameter of a `cpp:include_graph` check ("" for none).

        Returns
        ----------
        str
            The fixed text, when the fixer proposes edits and its proof holds.
    """
    fixer: Any = next(item for item in FIXERS if item.kind == kind)
    files: tuple[Any, ...] = tuple(SimpleNamespace(path=item) for item in (path, *paths))
    project: Any = SimpleNamespace(available=True, settings=lambda addon=None: {}, hints=lambda language=None: MappingProxyType({}),
                                   files=lambda language=None, kinds=(): files, unit=lambda target=None: None)
    diagnostic: Any = SimpleNamespace(location=SimpleNamespace(line=1, column=1), data=MappingProxyType(data))
    context: FixContext = FixContext(source(text, path), None, diagnostic, MappingProxyType({"check": check} if check else {}), project=project)
    edits: tuple[Edit, ...] = fixer.propose(context)
    fixed: str = apply_edits(text, edits)
    return fixed if edits and fixer.proof(context, fixed) else text


def JT_include_insertion() -> None:
    """
        CPP5: a new include goes to its group in alphabetical order, a blank line between groups, after the guard of a
        file without includes, and never twice.

        Returns
        ----------
        None
            Nothing.
    """
    Assertion.eq(_inserted("#include <string>\n#include <vector>\n", "memory"), "#include <memory>\n#include <string>\n#include <vector>\n", "sorted in its group")
    Assertion.eq(_inserted("#include <string>\n", "vector"), "#include <string>\n#include <vector>\n", "last of its group")
    Assertion.eq(_inserted("#include <stdio.h>\n\nint x;\n", "memory"), "#include <stdio.h>\n\n#include <memory>\n\nint x;\n", "after a lower group")
    Assertion.eq(_inserted('#include "b.h"\n', "memory"), '#include <memory>\n\n#include "b.h"\n', "before a higher group")
    Assertion.eq(_inserted("#include <memory>\n", "memory"), "#include <memory>\n", "never twice")
    Assertion.eq(_inserted(HEADER, "memory", path="b.h"), HEADER.replace("#define SRC_B_H_\n", "#define SRC_B_H_\n\n#include <memory>\n"), "after the guard")
    Assertion.eq(_inserted("// Licence.\n\nint x;\n", "memory"), "// Licence.\n\n#include <memory>\n\nint x;\n", "after the file comment")


def JT_include_form() -> None:
    """
        C-32 and C-33: an angled project header gets quotes, a path with `..` becomes the path from the project root;
        a target that several files match and a target without an extension are left alone.

        Returns
        ----------
        None
            Nothing.
    """
    files: dict[str, str] = {"lib/c.cc": '#include "../src/b.h"\n', "src/b.h": HEADER}
    result = run_fix(files, GOOGLE, (ADDON,), ("cpp",), only=("CPPGOOGLE-H5",), unsafe=True)
    Assertion.eq(result.files["lib/c.cc"], '#include "src/b.h"\n', "relative path")
    twice: dict[str, str] = {**files, "lib/src/b.h": HEADER}
    result = run_fix(twice, GOOGLE, (ADDON,), ("cpp",), only=("CPPGOOGLE-H5",), unsafe=True)
    Assertion.eq(result.files["lib/c.cc"], '#include "../src/b.h"\n', "new path names another file")
    data: dict[str, str] = {"detail": "#include <src/b.h> names a project header: use quotes"}
    Assertion.eq(_fix("include_form", "#include <vector>\n", 1, 1, path="src/a.cc", data=data), "#include <vector>\n", "unresolved header")
    angled: str = _project_fix("include_form", "#include <src/b.h>\n", "src/a.cc", ("src/b.h",), data, "quoted_project")
    Assertion.eq(angled, '#include "src/b.h"\n', "angled project header")
    Assertion.eq(_project_fix("include_form", angled, "src/a.cc", ("src/b.h",), data, "quoted_project"), angled, "angled project header (idempotent)")
    Assertion.eq(_project_fix("include_form", "#include <src/b.h>\n", "src/a.cc", ("src/b.h", "src/src/b.h"), data, "quoted_project"), "#include <src/b.h>\n",
                 "quotes would name another file")
    quoted: str = _project_fix("include_form", '#include "lib/c.h"\n', "lib/c.cc", ("lib/c.h",), {}, "form")
    Assertion.eq(quoted, "#include <lib/c.h>\n", "quoted header not relative to the file")
    Assertion.eq(_project_fix("include_form", quoted, "lib/c.cc", ("lib/c.h",), {}, "form"), quoted, "quoted header (idempotent)")
    Assertion.eq(_project_fix("include_form", "#include <c.h>\n", "lib/c.cc", ("lib/c.h",), {}, "form"), '#include "c.h"\n', "angled header relative to the file")
    Assertion.eq(_project_fix("include_form", "#include <memory>\n", "lib/c.cc", ("lib/c.h",), data, "quoted_project"), "#include <memory>\n", "standard header")


def JT_include_own_header() -> None:
    """
        C-34: the own header becomes the first include; a file whose first directive is not an include and a header
        that is already there are left alone.

        Returns
        ----------
        None
            Nothing.
    """
    data: dict[str, str] = {"detail": "a.cc does not include its interface a.h"}
    Assertion.eq(_fix("include_own_header", "#include <vector>\n\nint x;\n", 1, 1, path="a.cc", data=data), "#include <vector>\n\nint x;\n",
                 "header unknown without a project")
    first: str = "#define _GNU_SOURCE\n#include <vector>\n"
    Assertion.eq(_project_fix("include_own_header", first, "a.cc", ("a.h",), data), first, "first directive is not an include")
    own: str = _project_fix("include_own_header", "#include <vector>\n\nint x;\n", "a.cc", ("a.h",), data)
    Assertion.eq(own, '#include "a.h"\n\n#include <vector>\n\nint x;\n', "same directory")
    other: dict[str, str] = {"detail": "src/a.cc does not include its interface include/a.h"}
    Assertion.eq(_project_fix("include_own_header", "int x;\n", "src/a.cc", ("include/a.h",), other), '#include "include/a.h"\n\nint x;\n', "path from the root")
    Assertion.eq(_project_fix("include_own_header", "int x;\n", "src/a.cc", ("include/a.h", "lib/include/a.h"), other), "int x;\n", "several files match")


def JT_add_undef() -> None:
    """
        C-35: `#undef` after the top-level item of the last use, or at the end of the file after a use in a function; a
        macro used by another macro, an include after the definition and a use in a conditional block are left alone.

        Returns
        ----------
        None
            Nothing.
    """
    top: str = "#define SIZE 4\nint table[SIZE];\nint other;\n"
    Assertion.eq(_fix("add_undef", top, 1, 9, path="a.cc"), "#define SIZE 4\nint table[SIZE];\n#undef SIZE\nint other;\n", "top-level use")
    body: str = "#define TWICE(x) ((x) * 2)\nint F(int v) {\n  return TWICE(v);\n}\n"
    Assertion.eq(_fix("add_undef", body, 1, 9, path="a.cc"), body + "\n#undef TWICE\n", "use in a function")
    nested: str = "#define SIZE 4\n#define DOUBLE (SIZE * 2)\nint table[DOUBLE];\n"
    Assertion.eq(_fix("add_undef", nested, 1, 9, path="a.cc"), nested, "used by another macro")
    later: str = "#define SIZE 4\n#include \"b.h\"\nint table[SIZE];\n"
    Assertion.eq(_fix("add_undef", later, 1, 9, path="a.cc"), later, "include after the definition")
    conditional: str = "#define SIZE 4\n#ifdef BIG\nint table[SIZE];\n#endif\n"
    Assertion.eq(_fix("add_undef", conditional, 1, 9, path="a.cc"), conditional, "use in a conditional block")
    result = run_fix({"a.cc": body}, GOOGLE, (ADDON,), ("cpp",), only=("CPPGOOGLE-X7",), unsafe=True)
    Assertion.eq(result.files["a.cc"], body + "\n#undef TWICE\n", "end to end")
    Assertion(result.converged, "converged")


def JT_include_guard_forms() -> None:
    """
        C-48: a configuration default at the top of a header is not a guard, `#if !defined(X)` guards are renamed, and
        the `#pragma once` style writes `#pragma once`.

        Returns
        ----------
        None
            Nothing.
    """
    default: str = "#ifndef BUFFER_SIZE\n#define BUFFER_SIZE 64\n#endif\n\nint F();\n"
    expected: dict[str, str] = {"expected": "A_H_"}
    Assertion.eq(_fix("add_include_guard", default, 1, 1, path="a.h", data=expected), "#ifndef A_H_\n#define A_H_\n\n" + default + "\n#endif  // A_H_\n",
                 "configuration default")
    defined: str = "#if !defined(OLD_H)\n#define OLD_H\n\nint B();\n\n#endif  // OLD_H\n"
    Assertion.eq(_fix("add_include_guard", defined, 1, 1, path="a.h", data=expected), defined.replace("OLD_H", "A_H_"), "#if !defined")
    pragma: dict[str, str] = {"expected": "#pragma once"}
    Assertion.eq(_fix("add_include_guard", HEADER, 1, 1, path="b.h", data=pragma), "#pragma once\n\nint B();\n", "guard replaced by #pragma once")
    Assertion.eq(_fix("add_include_guard", "// Licence.\n\nint B();\n", 1, 1, path="b.h", data=pragma), "// Licence.\n\n#pragma once\n\nint B();\n", "pragma added")
    Assertion.eq(_fix("add_include_guard", "#pragma once\nint B();\n", 1, 1, path="b.h", data=pragma), "#pragma once\nint B();\n", "pragma kept")
    trailing: str = HEADER + "// After.\n"
    Assertion.eq(_fix("add_include_guard", trailing, 1, 1, path="b.h", data=pragma), trailing, "comment after the #endif")


def JT_sort_includes_groups() -> None:
    """
        C-49: the groups of `cpp:include_order` (test suffix of the related header, angled `.h` libraries, unresolved
        quoted headers), a comment kept above its include; a block with a comment of its own is left alone.

        Returns
        ----------
        None
            Nothing.
    """
    text: str = '// Licence.\n\n#include <GL/gl.h>\n#include "unknown/x.h"\n// Needed for Foo.\n#include "foo.h"\n#include <vector>\n\nint F();\n'
    result = run_fix({"foo_test.cc": text, "foo.h": "#ifndef FOO_H_\n#define FOO_H_\n#endif  // FOO_H_\n"}, GOOGLE, (ADDON,), ("cpp",), only=("CPPGOOGLE-H4",),
                     unsafe=True)
    Assertion.eq(result.files["foo_test.cc"], '// Licence.\n\n// Needed for Foo.\n#include "foo.h"\n\n#include <GL/gl.h>\n\n#include <vector>\n\n#include "unknown/x.h"\n\nint F();\n',
                 "groups of the check")
    Assertion(result.converged, "converged")
    loose: str = "#include <vector>\n// Section.\n\n#include <map>\n"
    Assertion.eq(_fix("sort_includes", loose, 4, 1), loose, "comment of its own")


def JT_sort_includes_conditional() -> None:
    """
        C-49: the includes on both sides of a conditional block on predefined macros are sorted as one sequence, the
        block kept in place; a block on a macro a header may define, a block holding a `#define` and a comment above
        the block are left alone; the fix is idempotent.

        Returns
        ----------
        None
            Nothing.
    """
    text: str = "#include <vector>\n#ifdef _WIN32\n#include <windows.h>\n#endif\n#include <map>\n\nint F();\n"
    fixed: str = text.replace("#include <vector>", "#include <@>").replace("#include <map>", "#include <vector>").replace("<@>", "<map>")
    Assertion.eq(_fix("sort_includes", text, 5, 1), fixed, "around a block")
    Assertion.eq(_fix("sort_includes", fixed, 5, 1), fixed, "idempotent")
    has: str = text.replace("#ifdef _WIN32", "#if defined(__linux__) && __has_include(<sys/epoll.h>)")
    Assertion.eq(_fix("sort_includes", has, 5, 1), has.replace("#include <vector>", "#include <@>").replace("#include <map>", "#include <vector>").replace("<@>", "<map>"),
                 "__has_include")
    config: str = text.replace("_WIN32", "HAVE_WINDOWS")
    Assertion.eq(_fix("sort_includes", config, 5, 1), config, "macro a header may define")
    define: str = text.replace("#include <windows.h>", "#define NOMINMAX\n#include <windows.h>")
    Assertion.eq(_fix("sort_includes", define, 6, 1), define, "define in the block")
    comment: str = text.replace("#ifdef _WIN32", "// Windows only.\n#ifdef _WIN32")
    Assertion.eq(_fix("sort_includes", comment, 6, 1), comment, "comment above the block")
    result = run_fix({"a.cc": text}, GOOGLE, (ADDON,), ("cpp",), only=("CPPGOOGLE-H4",), unsafe=True)
    Assertion.eq(result.files["a.cc"], fixed, "run")


def JT_move_include() -> None:
    """
        C-36: a late include moves into the first include block at its sorted place, one blank line around it goes
        too; a file without an early include, a `#define` between, a late include in a namespace and a commented
        include are left alone.

        Returns
        ----------
        None
            Nothing.
    """
    text: str = "#include <string>\n\nstd::string name;\n\n#include <vector>\n\nstd::vector<int> values;\n"
    fixed: str = "#include <string>\n#include <vector>\n\nstd::string name;\n\nstd::vector<int> values;\n"
    Assertion.eq(_fix("move_include", text, 5, 1), fixed, "late include")
    Assertion.eq(_fix("move_include", fixed, 2, 1), fixed, "idempotent")
    none: str = "int a;\n#include <vector>\n"
    Assertion.eq(_fix("move_include", none, 2, 1), none, "no early include")
    define: str = text.replace("std::string name;\n", "std::string name;\n#define X 1\n")
    Assertion.eq(_fix("move_include", define, 6, 1), define, "define between")
    namespace: str = "#include <string>\n\nnamespace n {\n#include <vector>\n}\n"
    Assertion.eq(_fix("move_include", namespace, 4, 1), namespace, "inside a namespace")
    commented: str = text.replace("#include <vector>", "#include <vector>  // values")
    Assertion.eq(_fix("move_include", commented, 5, 1), commented, "comment on the line")
    result = run_fix({"a.cpp": text}, CORE, (ADDON,), ("cpp",), only=("CPPCORE-SF4",), unsafe=True)
    Assertion.eq(result.files["a.cpp"], fixed, "run")


# ---------------------------------------------------------------------------
# Run
# ---------------------------------------------------------------------------

# Tests of the include and macro fixers of plan 28 M4 (jccs_cpp.fixers.includes, include insertion, guards, sorting).
JTT_CPP_UNITS_IncludeFixers: JarTest = JarTest()
JTT_CPP_UNITS_IncludeFixers.fetch()

if __name__ == "__main__":
    JTT_EXIT_CODE: int = JTT_CPP_UNITS_IncludeFixers.run()
    raise SystemExit(JTT_EXIT_CODE or suite_exit_code(JTT_CPP_UNITS_IncludeFixers))
