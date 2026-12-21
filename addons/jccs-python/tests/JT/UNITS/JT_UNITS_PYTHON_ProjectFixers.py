import ast
import configparser
from collections.abc import Mapping
from types import MappingProxyType, SimpleNamespace
from typing import Any

from jarbin_toolkit_jartest import JarTest, Assertion

from jccs_api.fixers import Edit, FixContext, Fixer
from jccs_python.fixers import FIXERS
from jccs_python.fixers.code import ExplicitOptional
from jccs_python.fixers.imports import SortImports, same_imports
from jccs_python.fixers.layout import FixQuotes, file_layout
from jccs_python.fixers.project import fix_hints
from jccs_python.fixers.proofs import parse, transformed_tree
from jccs_python.fixers.rename import RenameLocal, RenamePlan, RenameSymbol, alpha_proof, plan_rename, resolve, scopes_of
from jccs_python.primitives.code import PRIMITIVES
from jccs_python.primitives.layout import with_defaults
from jccs_python.settings import running_version

from ..helpers import source, suite_exit_code
from ..projects import RULESETS_DIRECTORY
from .JT_UNITS_PYTHON_Code import _View


class _Project:
    """
        Stand-in for the project view of a fix context (`FixContext.project`, plan 28 C5): the hints and settings of a
        run, no frontend.

        Attributes
        ----------
        available : bool
            Always True.
        values : Mapping[str, Any]
            The hints.
        configured : Mapping[str, Any]
            The `[addon:python]` settings.
    """

    available: bool = True

    def __init__(self, hints: Mapping[str, Any], settings: Mapping[str, Any] | None = None) -> None:
        """
            Create a view.

            Parameters
            ----------
            hints : Mapping[str, Any]
                Hints of the Python pre-pass (`target_version`, `first_party`, `third_party`).
            settings : Mapping[str, Any] | None
                `[addon:python]` values.

            Returns
            ----------
            None
                Nothing.
        """
        self.values: Mapping[str, Any] = hints
        self.configured: Mapping[str, Any] = settings or {}

    def hints(self, language: str | None = None) -> Mapping[str, Any]:
        """
            Hints of the run.

            Parameters
            ----------
            language : str | None
                Unused.

            Returns
            ----------
            Mapping[str, Any]
                The hints.
        """
        return self.values

    def settings(self, addon: str | None = None) -> Mapping[str, Any]:
        """
            Settings of the addon.

            Parameters
            ----------
            addon : str | None
                Unused.

            Returns
            ----------
            Mapping[str, Any]
                The settings.
        """
        return self.configured

    def analyse(self, source_file: Any) -> None:
        """
            No frontend: the fixers fall back on their own.

            Parameters
            ----------
            source_file : Any
                Unused.

            Returns
            ----------
            None
                Nothing.
        """
        return None


def _target(version: tuple[int, int], first_party: tuple[str, ...] = ()) -> _Project:
    """
        Project view of a target version.

        Parameters
        ----------
        version : tuple[int, int]
            The target version.
        first_party : tuple[str, ...]
            First-party names.

        Returns
        ----------
        _Project
            The view.
    """
    return _Project({"target_version": version, "first_party": first_party, "third_party": ()})


def _apply(text: str, edits: tuple[Edit, ...]) -> str:
    """
        Text after edits.

        Parameters
        ----------
        text : str
            The text.
        edits : tuple[Edit, ...]
            The edits.

        Returns
        ----------
        str
            The new text.
    """
    for edit in sorted(edits, key=lambda item: -item.start):
        text = text[:edit.start] + edit.replacement + text[edit.end:]
    return text


def _fix(fixer: Fixer, text: str, line: int, column: int, parameters: Mapping[str, Any] | None = None, data: Mapping[str, Any] | None = None,
         project: Any = None) -> str:
    """
        Text after the fix a fixer proposes for a diagnostic, once its proof holds.

        Parameters
        ----------
        fixer : Fixer
            The fixer.
        text : str
            Python text.
        line : int
            1-based line of the diagnostic.
        column : int
            1-based column.
        parameters : Mapping[str, Any] | None
            Check parameters.
        data : Mapping[str, Any] | None
            Data of the diagnostic.
        project : Any
            Project view (None: the empty view).

        Returns
        ----------
        str
            The new text (the text itself when nothing is proposed or proven).
    """
    diagnostic: Any = SimpleNamespace(location=SimpleNamespace(line=line, column=column), data=dict(data or {}))
    context: FixContext = FixContext(source(text), None, diagnostic, MappingProxyType(dict(parameters or {})))
    if project is not None:
        context = FixContext(source(text), None, diagnostic, MappingProxyType(dict(parameters or {})), project=project)
    edits: tuple[Edit, ...] = fixer.propose(context)
    if not edits:
        return text
    after: str = _apply(text, edits)
    return after if fixer.proof(context, after) else text


def _findings(text: str, kind: str, parameters: Mapping[str, Any], target: str | None = None) -> list[Any]:
    """
        Findings of one check of the code family on `a.py`.

        Parameters
        ----------
        text : str
            Python text.
        kind : str
            Bare kind of the primitive.
        parameters : Mapping[str, Any]
            Check parameters.
        target : str | None
            `target` of a naming check.

        Returns
        ----------
        list[Any]
            The findings.
    """
    primitive: Any = next(item for item in PRIMITIVES if item.kind == kind)
    values: dict[str, Any] = with_defaults(parameters, primitive.parameters)
    view: _View = _View({"a.py": text}, MappingProxyType({}))
    run: Any = SimpleNamespace(project=view, files=tuple(unit.source for unit in view.units.values()), parameters=values,
                               selection=SimpleNamespace(target=target))
    return list(primitive.run(run))


def _check_fix(fixer: Fixer, text: str, kind: str, parameters: Mapping[str, Any], target: str | None = None) -> str:
    """
        Text after the first proven fix a fixer proposes for the findings of a check.

        Parameters
        ----------
        fixer : Fixer
            The fixer.
        text : str
            Python text.
        kind : str
            Bare kind of the primitive.
        parameters : Mapping[str, Any]
            Check parameters.
        target : str | None
            `target` of a naming check.

        Returns
        ----------
        str
            The new text (the text itself when no fix is proposed or proven).
    """
    for item in _findings(text, kind, parameters, target):
        fixed: str = _fix(fixer, text, item.line, item.column, parameters, item.data)
        if fixed != text:
            return fixed
    return text


def _rename_cases(fixer: Fixer, kind: str, parameters: Mapping[str, Any], target: str | None, cases: tuple[tuple[str, str, str], ...]) -> None:
    """
        Assert the result of a rename fixer on each case, that the check reports nothing left on a renamed name, and
        that a second pass proposes nothing (idempotence: every case has one finding).

        Parameters
        ----------
        fixer : Fixer
            The fixer.
        kind : str
            Bare kind of the primitive.
        parameters : Mapping[str, Any]
            Check parameters.
        target : str | None
            `target` of the check.
        cases : tuple[tuple[str, str, str], ...]
            (text, expected text, label); the expected text equals the text for a refused case.

        Returns
        ----------
        None
            Nothing.
    """
    for text, expected, label in cases:
        fixed: str = _check_fix(fixer, text, kind, parameters, target)
        Assertion.eq(fixed, expected, f"{fixer.kind}: {label}")
        if fixed != text:
            Assertion.eq(len(_findings(fixed, kind, parameters, target)), len(_findings(text, kind, parameters, target)) - 1,
                         f"{fixer.kind}: {label}: one finding less")
        Assertion.eq(_check_fix(fixer, fixed, kind, parameters, target), fixed, f"{fixer.kind}: {label}: idempotent")


def _declares(path: str, checks: tuple[str, ...], kind: str) -> None:
    """
        Assert that checks of a rule file declare an unsafe fix of a kind.

        Parameters
        ----------
        path : str
            Rule file, relative to the rulesets directory.
        checks : tuple[str, ...]
            Check identifiers.
        kind : str
            Fix kind, qualified.

        Returns
        ----------
        None
            Nothing.
    """
    parser: configparser.ConfigParser = configparser.ConfigParser(interpolation=None)
    parser.read(RULESETS_DIRECTORY / path, encoding="utf-8")
    for check in checks:
        section: Any = parser[f"check:{check}"]
        Assertion.eq((section.get("fix"), section.get("fix.kind")), ("unsafe", kind), f"{path}: {check}: unsafe fix")


def JT_project_fixers_declared() -> None:
    """
        The fixers of plan 28 M3 are registered once for `python`, name their proof, and are declared unsafe by the
        rules they serve.

        Returns
        ----------
        None
            Nothing.
    """
    kinds: list[str] = [fixer.kind for fixer in FIXERS]
    for fixer, proof in ((ExplicitOptional(), "expected_tree"), (SortImports(), "import_multiset"), (RenameLocal(), "alpha"), (RenameSymbol(), "alpha")):
        Assertion.eq(kinds.count(fixer.kind), 1, f"{fixer.kind} registered once")
        Assertion.eq((fixer.languages, fixer.proofs), (("python",), (proof,)), f"{fixer.kind} language and proof")
    _declares("google/types/explicit_optional.ini", ("optional",), "python:explicit_optional")
    for path in ("pep8/imports/groups.ini", "google/imports/groups.ini", "google/imports/sorted.ini"):
        _declares(path, ("order",), "python:sort_imports")
    for path, check in (("pep8/naming/function_variables.ini", "lowercase"), ("pep8/naming/classmethod_cls.ini", "cls"), ("pep8/naming/method_self.ini", "self"),
                        ("pep8/naming/argument_names.ini", "lowercase"), ("pep8/naming/global_mixed_case.ini", "mixed_case"),
                        ("google/naming/prefer_single_underscore.ini", "mangled")):
        _declares(path, (check,), "python:rename_local")
    _declares("google/naming/variable_names.ini", ("argument", "local", "global"), "python:rename_local")
    for path, check in (("pep8/naming/class_names.ini", "cap_words"), ("pep8/naming/function_names.ini", "lowercase"),
                        ("pep8/naming/type_variable_names.ini", "cap_words"), ("pep8/naming/class_scope_mixed_case.ini", "mixed_case"),
                        ("pep8/naming/exception_suffix.ini", "suffix"), ("pep8/naming/constants.ini", "upper_case"), ("google/naming/class_names.ini", "cap_words"),
                        ("google/naming/function_names.ini", "snake_case"), ("google/naming/constants.ini", "caps"), ("google/naming/variable_names.ini", "class"),
                        ("google/exceptions/class_definition.ini", "definition")):
        _declares(path, (check,), "python:rename_symbol")


def JT_project_fixers_hints() -> None:
    """
        The fixers read the target version and the first-party and third-party names from the project view (PY5): the
        running interpreter and the `known_*` settings without hints, nothing without a project.

        Returns
        ----------
        None
            Nothing.
    """
    diagnostic: Any = SimpleNamespace(location=SimpleNamespace(line=1, column=1), data={})
    empty: FixContext = FixContext(source("x = 1\n"), None, diagnostic)
    Assertion.eq(fix_hints(empty).target_version, running_version(), "no project: running interpreter")
    Assertion.eq((fix_hints(empty).first_party, fix_hints(empty).third_party), (frozenset(), frozenset()), "no project: no names")
    full: FixContext = FixContext(source("x = 1\n"), None, diagnostic, project=_Project({"target_version": (3, 9), "first_party": ("app",), "third_party": ("np",)}))
    Assertion.eq((fix_hints(full).target_version, fix_hints(full).first_party, fix_hints(full).third_party), ((3, 9), frozenset({"app"}), frozenset({"np"})),
                 "hints of the run")
    settings: FixContext = FixContext(source("x = 1\n"), None, diagnostic, project=_Project({}, {"known_first_party": ("lib",)}))
    Assertion.eq(fix_hints(settings).first_party, frozenset({"lib"}), "settings without hints")


def JT_project_fixers_nested_quotes() -> None:
    """
        fix_quotes rewrites a string inside an f-string field delimited by the new quote only for a 3.12 or later
        target read from the project (P-05 completed with PY5); never without a project view.

        Returns
        ----------
        None
            Nothing.
    """
    text: str = "a = \"x\"\nb = \"y\"\nc = f\"{d['k']}\"\n"
    fixed: str = "a = \"x\"\nb = \"y\"\nc = f\"{d[\"k\"]}\"\n"
    parameters: dict[str, str] = {"aspect": "consistent", "prefer": "consistent"}
    Assertion.eq(_fix(FixQuotes(), text, 3, 10, parameters, project=_target((3, 12))), fixed, "3.12 target: rewritten")
    Assertion.eq(_fix(FixQuotes(), fixed, 3, 10, parameters, project=_target((3, 12))), fixed, "idempotent")
    Assertion.eq(ast.dump(parse(fixed)), ast.dump(parse(text)), "same tree")
    Assertion.eq(_fix(FixQuotes(), text, 3, 10, parameters, project=_target((3, 11))), text, "3.11 target: refused")
    Assertion.eq(_fix(FixQuotes(), text, 3, 10, parameters), text, "no project: refused")
    escaped: str = "m = f'{d[\"k\"]}\\'s'\n"
    Assertion.eq(_fix(FixQuotes(), escaped, 1, 5, {"aspect": "avoid_escape", "prefer": "consistent"}, project=_target((3, 12))), escaped,
                 "avoid_escape: the other quote is in a field, not reported")


def JT_project_fixers_explicit_optional() -> None:
    """
        explicit_optional writes `X | None` from a 3.10 target or with `from __future__ import annotations`, else
        `Optional[X]` (an existing import, `typing.Optional`, or a new sorted import), edits string annotations inside
        the string, and refuses comments, tuples, a rebound `Optional` and a missing standard-library group.

        Returns
        ----------
        None
            Nothing.
    """
    new: tuple[int, int] = (3, 10)
    old: tuple[int, int] = (3, 8)
    cases: tuple[tuple[str, int, int, tuple[int, int], str, str], ...] = (
        ("def f(a: str = None) -> str:\n    return a\n", 1, 7, new, "def f(a: str | None = None) -> str:\n    return a\n", "union"),
        ("def f(*, b: lambda: 1 = None):\n    pass\n", 1, 10, new, "def f(*, b: (lambda: 1) | None = None):\n    pass\n", "parenthesised"),
        ("def f(a: int | str = None):\n    pass\n", 1, 7, new, "def f(a: int | str | None = None):\n    pass\n", "union of a union"),
        ("from __future__ import annotations\n\n\ndef f(a: str = None):\n    pass\n", 4, 7, old,
         "from __future__ import annotations\n\n\ndef f(a: str | None = None):\n    pass\n", "future annotations"),
        ("import os\nimport sys\n\n\ndef f(a: str = None):\n    pass\n", 5, 7, old,
         "import os\nimport sys\nfrom typing import Optional\n\n\ndef f(a: Optional[str] = None):\n    pass\n", "Optional imported"),
        ("import abc\nimport zlib\n\n\ndef f(a: str = None):\n    pass\n", 5, 7, old,
         "import abc\nfrom typing import Optional\nimport zlib\n\n\ndef f(a: Optional[str] = None):\n    pass\n", "import at its sorted place"),
        ("from typing import Optional\n\n\ndef f(a: str = None):\n    pass\n", 4, 7, old,
         "from typing import Optional\n\n\ndef f(a: Optional[str] = None):\n    pass\n", "Optional already imported"),
        ("import typing\n\n\ndef f(a: 'str' = None):\n    pass\n", 4, 7, old, "import typing\n\n\ndef f(a: 'typing.Optional[str]' = None):\n    pass\n",
         "string annotation, typing module"),
        ("def f(a: 'int | str' = None):\n    pass\n", 1, 7, new, "def f(a: 'int | str | None' = None):\n    pass\n", "string annotation"),
        ("def f(a: str = None):\n    pass\n", 1, 7, old, "def f(a: str = None):\n    pass\n", "no import group: refused"),
        ("import os\n\nOptional = 1\n\n\ndef f(a: str = None):\n    pass\n", 6, 7, old, "import os\n\nOptional = 1\n\n\ndef f(a: str = None):\n    pass\n",
         "Optional rebound: refused"),
        ("def f(a: (int  # c\n          ) = None):\n    pass\n", 1, 7, new, "def f(a: (int  # c\n          ) = None):\n    pass\n", "comment: refused"),
        ("def f(a: r'str' = None):\n    pass\n", 1, 7, new, "def f(a: r'str' = None):\n    pass\n", "prefixed string: refused"),
        ("def f(a: str = 1):\n    pass\n", 1, 7, new, "def f(a: str = 1):\n    pass\n", "default not None: refused"),
    )
    for text, line, column, version, expected, label in cases:
        fixed: str = _fix(ExplicitOptional(), text, line, column, project=_target(version))
        Assertion.eq(fixed, expected, label)
        if fixed != text:
            Assertion.eq(len(_findings(fixed, "constructs", {"aspect": "implicit_optional"})), 0, f"{label}: no finding left")
        Assertion.eq(_fix(ExplicitOptional(), fixed, line, column, project=_target(version)), fixed, f"{label}: idempotent")
    tree: Any = parse("x = 1\n")
    Assertion(not transformed_tree(tree, lambda copied: False, "x = 1\n"), "a transform that cannot apply fails the proof")


def JT_project_fixers_sort_imports() -> None:
    """
        sort_imports rewrites the top-of-file block in group order (`__future__` first, the first-party names of the
        project), sorted, one blank line between groups, comments moving with the import below them; it refuses a
        detached comment, a shared line and a diagnostic outside the block, and its proof refuses a lost import.

        Returns
        ----------
        None
            Nothing.
    """
    google: dict[str, Any] = {"groups": ["future", "stdlib", "third_party", "first_party"], "blank_between_groups": True}
    pep8: dict[str, Any] = {"groups": ["stdlib", "third_party", "first_party"], "blank_between_groups": True}
    project: _Project = _target((3, 12), ("app",))
    cases: tuple[tuple[str, int, dict[str, Any], str, str], ...] = (
        ("\"\"\"Doc.\"\"\"\n# header\nimport tensorflow as tf\nimport sys\n\nfrom app import util\n# about os\nimport os  # inline\n\nx = 1\n", 4, google,
         "\"\"\"Doc.\"\"\"\n# header\n# about os\nimport os  # inline\nimport sys\n\nimport tensorflow as tf\n\nfrom app import util\n\nx = 1\n",
         "groups, comments kept"),
        ("from __future__ import annotations\nimport sys\nimport collections\n", 3, pep8,
         "from __future__ import annotations\n\nimport collections\nimport sys\n", "future first, sorted"),
        ("import sys\nimport os", 2, pep8, "import os\nimport sys", "no final newline"),
        ("import sys\nimport Abc\n", 2, {**pep8, "blank_between_groups": False}, "import sys\nimport Abc\n",
         "already in order: nothing"),
        ("import sys\n# detached\n\nimport os\n", 4, pep8, "import sys\n# detached\n\nimport os\n", "detached comment: refused"),
        ("import sys; import os\n", 1, pep8, "import sys; import os\n", "shared line: refused"),
        ("import requests\n\nx = 1\nimport os\n", 4, pep8, "import requests\n\nx = 1\nimport os\n", "import after code: refused"),
    )
    for text, line, parameters, expected, label in cases:
        fixed: str = _fix(SortImports(), text, line, 1, parameters, project=project)
        Assertion.eq(fixed, expected, label)
        Assertion.eq(_fix(SortImports(), fixed, line, 1, parameters, project=project), fixed, f"{label}: idempotent")
    Assertion(same_imports("import b\nimport a\n", "import a\nimport b\n", 0, 2), "proof: same imports")
    Assertion(not same_imports("import b\nimport a\n", "import a\n", 0, 2), "proof: lost import")
    Assertion(not same_imports("import b  # c\nimport a\n", "import a\nimport b\n", 0, 2), "proof: lost comment")


def JT_project_fixers_scopes() -> None:
    """
        The scope resolver (PY3): a comprehension variable shadows a local, a class body is skipped by its methods, a
        `global` declaration refers to the module, a walrus in a comprehension binds in the function.

        Returns
        ----------
        None
            Nothing.
    """
    text: str = ("x = 0\n\n\ndef f():\n    x = 1\n    y = [x for x in range(3)]\n    if (z := [w for w in y if (q := w)]):\n        pass\n\n    class C:\n"
                 "        x = 2\n\n        def m(self):\n            return x\n    return q\n\n\ndef g():\n    global x\n    x = 3\n")
    layout: Any = file_layout(FixContext(source(text), None, SimpleNamespace(location=None, data={})))
    tree: Any = parse(text)
    scopes: Any = scopes_of(layout, tree)
    function: Any = scopes.all[1]
    kinds: list[str] = [scope.kind for scope in scopes.all]
    Assertion.eq(kinds, ["module", "function", "comprehension", "comprehension", "class", "function", "function"], "scopes in order")
    Assertion(resolve(scopes, scopes.all[2], "x") is scopes.all[2], "comprehension variable shadows the local")
    Assertion(resolve(scopes, scopes.all[5], "x") is function, "a method skips the class body")
    Assertion("q" in function.bound, "a walrus in a comprehension binds in the function")
    Assertion(resolve(scopes, scopes.all[6], "x") is scopes.module, "global declaration")
    Assertion(not scopes.unsupported, "supported")
    Assertion(scopes_of(layout, parse("from os import *\n")).unsupported, "star import unsupported")


def JT_project_fixers_rename_local() -> None:
    """
        rename_local renames a function variable in its scope and closures, the first parameter of a method, a
        parameter of a private or nested function with its keyword arguments, a private global with its `global`
        declarations and a mangled name; it refuses collisions, dynamic access, `nonlocal`, public names and names
        another module can see.

        Returns
        ----------
        None
            Nothing.
    """
    local: dict[str, Any] = {"style": "lower"}
    _rename_cases(RenameLocal(), "naming", local, "function_variable", (
        ("def run(a):\n    totalCount = a\n\n    def inner():\n        return totalCount\n    return [totalCount for _ in inner()]\n",
         "def run(a):\n    total_count = a\n\n    def inner():\n        return total_count\n    return [total_count for _ in inner()]\n", "closure and comprehension"),
        ("def run(a):\n    totalCount = a\n    return [totalCount for totalCount in a]\n",
         "def run(a):\n    total_count = a\n    return [totalCount for totalCount in a]\n", "shadowing comprehension kept"),
        ("def run(a):\n    totalCount = a\n    print(f'{totalCount!r}')\n", "def run(a):\n    total_count = a\n    print(f'{total_count!r}')\n", "f-string field"),
        ("def run(a):\n    totalCount = a\n    total_count = 1\n    return totalCount\n", "def run(a):\n    totalCount = a\n    total_count = 1\n    return totalCount\n",
         "collision: refused"),
        ("def run(a):\n    totalCount = a\n    return locals()\n", "def run(a):\n    totalCount = a\n    return locals()\n", "locals: refused"),
        ("def run(a):\n    totalCount = a\n\n    def g():\n        nonlocal totalCount\n    return totalCount\n",
         "def run(a):\n    totalCount = a\n\n    def g():\n        nonlocal totalCount\n    return totalCount\n", "nonlocal: refused"),
        ("def run(a):\n    for itemValue in a:\n        yield itemValue\n", "def run(a):\n    for item_value in a:\n        yield item_value\n", "loop target"),
    ))
    _rename_cases(RenameLocal(), "naming", {"method_kind": "instance", "first_name": "self"}, "first_argument", (
        ("class A:\n    def go(this, x):\n        return this.x + x\n", "class A:\n    def go(self, x):\n        return self.x + x\n", "self"),
        ("class A:\n    def go(this, self):\n        return this\n", "class A:\n    def go(this, self):\n        return this\n", "self taken: refused"),
    ))
    _rename_cases(RenameLocal(), "naming", {"style": "lower"}, "argument", (
        ("def _f(argName):\n    return argName\n\n\nx = _f(argName=1)\n", "def _f(arg_name):\n    return arg_name\n\n\nx = _f(arg_name=1)\n", "private function"),
        ("def f(argName, /):\n    return argName\n", "def f(arg_name, /):\n    return arg_name\n", "positional-only"),
        ("def f(argName):\n    return argName\n", "def f(argName):\n    return argName\n", "public function without a project: refused"),
        ("def _f(argName):\n    return argName\n\n\ng = _f\n", "def _f(argName):\n    return argName\n\n\ng = _f\n", "function escapes: refused"),
        ("def _f(argName):\n    return argName\n\n\nx = g(argName=1)\n", "def _f(argName):\n    return argName\n\n\nx = g(argName=1)\n",
         "keyword of another call: refused"),
    ))
    _rename_cases(RenameLocal(), "naming", {"style": "no_mixed_case"}, "global_variable", (
        ("_myVar = 1\n\n\ndef f():\n    global _myVar\n    _myVar = 2\n    return _myVar\n",
         "_my_var = 1\n\n\ndef f():\n    global _my_var\n    _my_var = 2\n    return _my_var\n", "private global"),
        ("__all__ = ['f']\nmyVar = 1\n", "__all__ = ['f']\nmy_var = 1\n", "left out of __all__"),
        ("myVar = 1\n", "myVar = 1\n", "public global: refused"),
        ("_myVar = 1\nx = getattr(m, '_myVar')\n", "_myVar = 1\nx = getattr(m, '_myVar')\n", "named in a string: refused"),
    ))
    _rename_cases(RenameLocal(), "naming", {}, "mangled", (
        ("class A:\n    __x = 1\n\n    def f(self):\n        return self.__x\n", "class A:\n    _x = 1\n\n    def f(self):\n        return self._x\n", "mangled"),
        ("class A:\n    __x = 1\n\n\ny = A._A__x\n", "class A:\n    __x = 1\n\n\ny = A._A__x\n", "mangled form used: refused"),
        ("class A:\n    __x = 1\n    _x = 2\n", "class A:\n    __x = 1\n    _x = 2\n", "collision: refused"),
    ))


def JT_project_fixers_rename_symbol() -> None:
    """
        rename_symbol renames a private or nested class, function, constant, type variable (with its name string),
        exception and private class attribute in the file; it refuses public names and class attributes it cannot
        resolve.

        Returns
        ----------
        None
            Nothing.
    """
    _rename_cases(RenameSymbol(), "naming", {"style": "cap_words"}, "class", (
        ("class _bad_name:\n    pass\n\n\nx = _bad_name()\n", "class _BadName:\n    pass\n\n\nx = _BadName()\n", "private class"),
        ("def f():\n    class bad_name:\n        pass\n    return bad_name\n", "def f():\n    class BadName:\n        pass\n    return BadName\n", "nested class"),
        ("class bad_name:\n    pass\n", "class bad_name:\n    pass\n", "public class: refused"),
    ))
    _rename_cases(RenameSymbol(), "naming", {"style": "lower"}, "function", (
        ("def _myFunc():\n    return _myFunc\n", "def _my_func():\n    return _my_func\n", "private function"),
        ("class A:\n    def _fooBar(self):\n        return self._fooBar()\n", "class A:\n    def _foo_bar(self):\n        return self._foo_bar()\n", "private method"),
        ("class A:\n    def _fooBar(self):\n        return other._fooBar()\n", "class A:\n    def _fooBar(self):\n        return other._fooBar()\n",
         "unresolved access: refused"),
        ("class A(Base):\n    def _fooBar(self):\n        pass\n", "class A(Base):\n    def _fooBar(self):\n        pass\n", "class with a base: refused"),
    ))
    _rename_cases(RenameSymbol(), "naming", {}, "type_var", (
        ("from typing import TypeVar\n_myT = TypeVar('_myT')\n", "from typing import TypeVar\n_MyT = TypeVar('_MyT')\n", "type variable and its name"),
    ))
    _rename_cases(RenameSymbol(), "naming", {"suffix": "Error"}, "exception", (
        ("class _Bad(Exception):\n    pass\n\n\nraise _Bad()\n", "class _BadError(Exception):\n    pass\n\n\nraise _BadError()\n", "exception suffix"),
    ))
    _rename_cases(RenameSymbol(), "naming", {"style": "upper_snake"}, "constant", (
        ("_maxSize = 10\n", "_MAX_SIZE = 10\n", "private constant"),
    ))
    _rename_cases(RenameSymbol(), "constructs", {"aspect": "exception_class"}, None, (
        ("class _Bad(ValueError):\n    pass\n", "class _BadError(ValueError):\n    pass\n", "Google E4"),
    ))


def JT_project_fixers_alpha_proof() -> None:
    """
        The alpha proof refuses an incomplete rename and a rename to a name the file already holds.

        Returns
        ----------
        None
            Nothing.
    """
    text: str = "def run(a):\n    totalCount = a\n    return totalCount\n"
    context: FixContext = FixContext(source(text), None, SimpleNamespace(location=None, data={}))
    layout: Any = file_layout(context)
    plan: RenamePlan | None = plan_rename(layout, parse(text), text.index("totalCount"), "total_count")
    Assertion(plan is not None and len(plan.offsets) == 2, "planned")
    assert plan is not None
    after: str = _apply(text, plan.edits())
    after_layout: Any = file_layout(FixContext(source(after), None, SimpleNamespace(location=None, data={})))
    Assertion(alpha_proof(layout, after_layout, plan), "complete rename proven")
    partial: str = _apply(text, plan.edits()[:1])
    partial_layout: Any = file_layout(FixContext(source(partial), None, SimpleNamespace(location=None, data={})))
    Assertion(not alpha_proof(layout, partial_layout, plan), "incomplete rename refused")
    Assertion(plan_rename(layout, parse(text), text.index("totalCount"), "print") is None, "builtin refused")
    Assertion(plan_rename(layout, parse(text), text.index("totalCount"), "class") is None, "keyword refused")


# ---------------------------------------------------------------------------
# Run
# ---------------------------------------------------------------------------

# Tests of the fixers that read the project view or rename (plan 28 M3): project hints, nested quotes,
# explicit_optional, sort_imports, the scope resolver, rename_local, rename_symbol and the alpha proof.
JTT_PYTHON_UNITS_ProjectFixers: JarTest = JarTest()
JTT_PYTHON_UNITS_ProjectFixers.fetch()

if __name__ == "__main__":
    JTT_EXIT_CODE: int = JTT_PYTHON_UNITS_ProjectFixers.run()
    raise SystemExit(JTT_EXIT_CODE or suite_exit_code(JTT_PYTHON_UNITS_ProjectFixers))
