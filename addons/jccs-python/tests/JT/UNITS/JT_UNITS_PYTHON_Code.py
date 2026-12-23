from collections.abc import Mapping
from pathlib import Path
from types import MappingProxyType, SimpleNamespace
from typing import Any

from jarbin_toolkit_jartest import JarTest, Assertion

from jccs_api.testing import CheckResult, run_check
from jccs_python.addon import ADDON
from jccs_python.primitives import code
from jccs_python.primitives.code import PRIMITIVES, code_of

from ..helpers import analyse, suite_exit_code


# Folder of the rulesets of the addon.
RULESETS: Path = Path(code.__file__).resolve().parent.parent / "rulesets"

# Kinds of the primitives of the code family.
CODE_KINDS: tuple[str, ...] = ("statements", "imports", "comparisons", "constructs", "naming", "metrics")


class _View:
    """
        Read-only project view over files held in memory (the ProjectView protocol of jccs_api).

        Attributes
        ----------
        root : Path
            Unused root.
        units : dict[str, Any]
            Unit of each path.
        values : Mapping[str, Any]
            `[addon:python]` values.
    """

    def __init__(self, files: Mapping[str, str], values: Mapping[str, Any]) -> None:
        """
            Analyse the files.

            Parameters
            ----------
            files : Mapping[str, str]
                Content by path.
            values : Mapping[str, Any]
                `[addon:python]` values.

            Returns
            ----------
            None
                Nothing.
        """
        self.root: Path = Path(".")
        self.units: dict[str, Any] = {path: analyse(text, path) for path, text in files.items()}
        self.values: Mapping[str, Any] = values

    def files(self, language: str | None = None, kinds: Any = ()) -> tuple[Any, ...]:
        """
            Files of the project.

            Parameters
            ----------
            language : str | None
                Unused.
            kinds : Any
                Unused.

            Returns
            ----------
            tuple[Any, ...]
                The sources.
        """
        return tuple(unit.source for unit in self.units.values())

    def unit(self, path: str) -> Any:
        """
            Unit of a file.

            Parameters
            ----------
            path : str
                Relative path.

            Returns
            ----------
            Any
                The unit.
        """
        return self.units.get(path)

    def index(self, language: str) -> None:
        """
            No cross-file index.

            Parameters
            ----------
            language : str
                Unused.

            Returns
            ----------
            None
                Nothing.
        """
        return None

    def settings(self, addon: str) -> Mapping[str, Any]:
        """
            `[addon:python]` values.

            Parameters
            ----------
            addon : str
                Unused.

            Returns
            ----------
            Mapping[str, Any]
                The values.
        """
        return self.values


def _run(kind: str, files: str | Mapping[str, str], target: str | None = None, settings: Mapping[str, Any] | None = None, **parameters: Any) -> list[tuple[Any, ...]]:
    """
        Run a primitive of the code family on files held in memory, with its default parameters completed by the given
        ones.

        Parameters
        ----------
        kind : str
            Bare kind of the primitive.
        files : str | Mapping[str, str]
            Content of `a.py`, or content by path.
        target : str | None
            `target` of the check (naming).
        settings : Mapping[str, Any] | None
            `[addon:python]` values.
        **parameters : Any
            Parameters of the check.

        Returns
        ----------
        list[tuple[Any, ...]]
            (path, line, column, name) of each finding.
    """
    contents: Mapping[str, str] = {"a.py": files} if isinstance(files, str) else files
    primitive: Any = next(item for item in PRIMITIVES if item.kind == kind)
    values: dict[str, Any] = {spec.name: spec.default for spec in primitive.parameters}
    values.update(parameters)
    view: _View = _View(contents, MappingProxyType(dict(settings or {})))
    run: Any = SimpleNamespace(project=view, files=tuple(unit.source for unit in view.units.values()), parameters=values,
                               selection=SimpleNamespace(target=target))
    return [(item.path, item.line, item.column, item.name) for item in primitive.run(run)]


def _lines(kind: str, files: str | Mapping[str, str], target: str | None = None, **parameters: Any) -> list[int]:
    """
        Lines of the findings of a primitive on files held in memory.

        Parameters
        ----------
        kind : str
            Bare kind of the primitive.
        files : str | Mapping[str, str]
            Content of `a.py`, or content by path.
        target : str | None
            `target` of the check.
        **parameters : Any
            Parameters of the check.

        Returns
        ----------
        list[int]
            The lines.
    """
    return [item[1] for item in _run(kind, files, target, **parameters)]


def JT_code_primitive_declarations() -> None:
    """
        The six primitives of the code family read SYNTAX, accept only `python`, and every aspect has its method.

        Returns
        ----------
        None
            Nothing.
    """
    kinds: list[str] = [item.kind for item in code.PRIMITIVES]
    Assertion.eq(kinds, list(CODE_KINDS), "kinds")
    for primitive in code.PRIMITIVES:
        Assertion.eq((primitive.layer.name, primitive.languages), ("SYNTAX", ("python",)), f"{primitive.kind} layer and language")
        selectors: tuple[str, ...] = primitive.targets if primitive.kind == "naming" else primitive.aspects
        Assertion(all(callable(getattr(primitive, f"_{name}", None)) for name in selectors), f"{primitive.kind} methods")


def JT_code_view_positions() -> None:
    """
        The parsed view maps `ast` byte columns to character columns on non-ASCII lines and is memoised per unit (not
        shared between units: a unit keeps its own view, freed with it).

        Returns
        ----------
        None
            Nothing.
    """
    text: str = "é = 1; x = None == y\n"
    Assertion.eq(_run("comparisons", text, aspect="none_equality"), [("a.py", 1, 17, "None")], "column after a non-ASCII character")
    unit: Any = analyse(text)
    Assertion(code_of(unit) is code_of(unit), "memoised view")
    Assertion(code_of(analyse(text)) is not code_of(unit), "one view per unit")
    Assertion(code_of(object()) is None, "a unit of another frontend")


def JT_code_broken_file() -> None:
    """
        On a file with syntax errors, the healthy top-level statements are still checked and the broken ones skipped.

        Returns
        ----------
        None
            Nothing.
    """
    text: str = "if a == None:\n    pass\ndef broken(:\n    pass\nif b == None:\n    pass\ns = 'open\nif c == None:\n    pass\n"
    Assertion.eq(_lines("comparisons", text, aspect="none_equality"), [1, 5, 8], "healthy chunks")
    Assertion.eq(_run("comparisons", "x = (\n", aspect="none_equality"), [], "nothing parses")


def JT_code_statements_colon() -> None:
    """
        colon_compound reports every compound one-liner but `def` (unless include_def), `elif` once, and accepts a
        simple `if` with allow_simple_if; multi_clause_one_line reports only statements with several clauses.

        Returns
        ----------
        None
            Nothing.
    """
    text: str = "if a: b()\nelif c: d()\nelse: e()\nfor x in y: f()\ndef g(): pass\nclass C: pass\nwhile t:\n    u()\nx: int = 1\nif z: w()\n"
    Assertion.eq(_run("statements", text, aspect="colon_compound"), [("a.py", 1, 5, None), ("a.py", 2, 7, None), ("a.py", 3, 5, None), ("a.py", 4, 11, None),
                                                                     ("a.py", 6, 8, None), ("a.py", 10, 5, None)], "colon")
    Assertion.eq(_lines("statements", text, aspect="colon_compound", include_def=True), [1, 2, 3, 4, 5, 6, 10], "include_def")
    Assertion.eq(_lines("statements", text, aspect="colon_compound", allow_simple_if=True, include_def=True), [1, 2, 3, 4, 5, 6], "allow_simple_if")
    Assertion.eq(_lines("statements", text, aspect="multi_clause_one_line"), [1, 2, 3], "multi-clause")
    Assertion.eq(_lines("statements", "try: a()\nexcept E: b()\nelse: c()\nfinally: d()\nfor i in x: f()\nelse: g()\n", aspect="multi_clause_one_line"),
                 [1, 2, 3, 4, 5, 6], "try and loops with else")


def JT_code_statements_semicolons() -> None:
    """
        semicolon_compound reports a semicolon followed by a statement; semicolon reports every semicolon, never one in
        a string or a comment.

        Returns
        ----------
        None
            Nothing.
    """
    text: str = "a = 1; b = 2;\nc = ';'  # ;\nd();  # trailing\n"
    Assertion.eq(_run("statements", text, aspect="semicolon_compound"), [("a.py", 1, 6, None)], "compound")
    Assertion.eq(_run("statements", text, aspect="semicolon"), [("a.py", 1, 6, None), ("a.py", 1, 13, None), ("a.py", 3, 4, None)], "every semicolon")


def JT_code_statements_parentheses() -> None:
    """
        redundant_parens reports parentheses around conditions, return values, loop targets and iterables, but not
        tuples, calls, line continuations or parenthesised operands of a larger expression.

        Returns
        ----------
        None
            Nothing.
    """
    text: str = ("if (x):\n    pass\nif (a) and (b):\n    pass\nif f(x):\n    pass\nif (a <\n        b):\n    pass\nwhile not (x):\n    pass\n"
                 "for (i, j) in (pairs):\n    pass\nfor i, j in pairs:\n    pass\ndef g():\n    return (1, 2)\ndef h():\n    return ((x))\n")
    Assertion.eq(_run("statements", text, aspect="redundant_parens"), [("a.py", 1, 4, None), ("a.py", 10, 11, None), ("a.py", 12, 5, None),
                                                                       ("a.py", 12, 15, None), ("a.py", 19, 13, None)], "parentheses")
    grouped: str = ("if not (a or b):\n    pass\nwhile not (a == b):\n    pass\nif not (a if b else c):\n    pass\nif not (lambda: a):\n    pass\n"
                    "if not (x := f()):\n    pass\nif not (a.b):\n    pass\nif not (f(x)) and not (a and b):\n    pass\n")
    Assertion.eq(_run("statements", grouped, aspect="redundant_parens"), [("a.py", 11, 8, None), ("a.py", 13, 8, None)],
                 "operand of not that binds looser kept")


def JT_code_imports_layout() -> None:
    """
        one_per_line, top_of_file, wildcard, relative and dunder_order on the cases of PEP 8 and Google.

        Returns
        ----------
        None
            Nothing.
    """
    text: str = ('"""Doc."""\nfrom __future__ import annotations\n__all__ = ["x"]\nimport os, sys\nfrom typing import Any, List\n'
                 'from os.path import join, split\ntry:\n    import ujson\nexcept ImportError:\n    ujson = None\nfrom . import sibling\n'
                 'from x import *\n__version__ = "1"\nVALUE = 1\nimport late\n')
    Assertion.eq(_lines("imports", text, aspect="one_per_line"), [4], "pep8: import statements only")
    Assertion.eq(_lines("imports", text, aspect="one_per_line", from_imports=True, exempt_modules=("typing",)), [4, 6], "google: from imports, typing exempt")
    Assertion.eq(_lines("imports", text, aspect="top_of_file"), [15], "top of file")
    Assertion.eq(_lines("imports", text, aspect="wildcard"), [12], "wildcard")
    Assertion.eq(_lines("imports", text, aspect="relative"), [11], "relative")
    Assertion.eq(_lines("imports", text, aspect="dunder_order"), [13], "dunder after imports")


def JT_code_imports_groups() -> None:
    """
        groups classifies `__future__`, the standard library, third-party and first-party imports (module index,
        relative imports, `known_first_party`, `known_third_party`) and requires a blank line between groups; sorted
        compares full package paths ignoring case within each group.

        Returns
        ----------
        None
            Nothing.
    """
    files: dict[str, str] = {"app/__init__.py": "", "app/util.py": "",
                             "app/main.py": "from __future__ import annotations\nimport os\n\nimport requests\n\nfrom app import util\nfrom . import util as u\n"}
    google: dict[str, Any] = {"aspect": "groups", "groups": ("future", "stdlib", "third_party", "first_party")}
    Assertion.eq(_lines("imports", files, **google), [2], "future group needs a blank line")
    Assertion.eq(_lines("imports", files, aspect="groups"), [], "pep8: __future__ is stdlib")
    files["app/main.py"] = "import requests\nimport os\n\nimport mine\n"
    Assertion.eq(_lines("imports", files, aspect="groups"), [2], "stdlib after third party")
    Assertion.eq(_run("imports", files, settings={"known_first_party": ["mine"]}, aspect="groups"), [("app/main.py", 2, 1, None)], "known_first_party")
    Assertion.eq(_lines("imports", {"a.py": "import app\nimport os\n"}, settings={"known_third_party": ["os"]}, aspect="groups"), [], "known_third_party")
    Assertion.eq(_lines("imports", "import zeta\nimport Alpha\nfrom beta import path\nimport sys\nimport os\n", aspect="sorted"), [2, 3, 5], "sorted")


def JT_code_imports_modules_only() -> None:
    """
        modules_only is exact for first-party packages and reports CapWords or UPPER_CASE names of other packages,
        unless exempt or a known standard library submodule.

        Returns
        ----------
        None
            Nothing.
    """
    files: dict[str, str] = {"pkg/__init__.py": "", "pkg/sub.py": "", "pkg/main.py":
                             "from pkg import sub\nfrom pkg.sub import helper\nfrom . import sub\nfrom .sub import thing\nfrom os import path\n"
                             "from json import JSONDecoder\nfrom typing import Any\nfrom lib import CONSTANT, module\n"}
    found: list[tuple[Any, ...]] = _run("imports", files, aspect="modules_only", exempt_modules=("typing",))
    Assertion.eq([(line, name) for _path, line, _column, name in found], [(2, "helper"), (4, "thing"), (6, "JSONDecoder"), (8, "CONSTANT")], "modules only")


def JT_code_imports_modules_only_project() -> None:
    """
        PYGOOGLE-I1 through JCCS: `from app import util` imports a module when `app/util.py` exists, else a name; the
        first-party names come from the hints and the module names from the same file list.

        Returns
        ----------
        None
            Nothing.
    """
    files: dict[str, str] = {"app/__init__.py": "", "app/main.py": "from app import util\n"}
    settings: str = "[rulesets]\npython = google\n"
    result: CheckResult = run_check(files, settings, addons=(ADDON,), only=("PYGOOGLE-I1",))
    Assertion.eq([(item.location.path, item.location.line) for item in result.diagnostics], [("app/main.py", 1)], "util is not a module")
    result = run_check({**files, "app/util.py": ""}, settings, addons=(ADDON,), only=("PYGOOGLE-I1",))
    Assertion.eq(list(result.diagnostics), [], "util is a module")


def JT_code_comparisons_singletons() -> None:
    """
        none_equality, bool_equality and bool_identity report the operator, on either side and in chains; not_is reads
        a single-word left operand only.

        Returns
        ----------
        None
            Nothing.
    """
    text: str = "if None == x != None:\n    pass\nif x == True or False != y:\n    pass\nif x is True:\n    pass\nif not x is None:\n    pass\nif not f(x) is None:\n    pass\nif x is None:\n    pass\n"
    Assertion.eq([item[1:3] for item in _run("comparisons", text, aspect="none_equality")], [(1, 9), (1, 14)], "None")
    Assertion.eq([item[1:3] for item in _run("comparisons", text, aspect="bool_equality")], [(3, 6), (3, 23)], "booleans")
    Assertion.eq(_lines("comparisons", text, aspect="bool_identity"), [5], "identity")
    Assertion.eq(_lines("comparisons", text, aspect="not_is"), [7], "not is")


def JT_code_comparisons_values() -> None:
    """
        type_equality, len_truth and slice_prefix on their normal and borderline cases.

        Returns
        ----------
        None
            Nothing.
    """
    text: str = ("if type(a) == type(b) or type(c) is int:\n    pass\nif len(s) and not len(t) or len(u) == 0 or 0 < len(v):\n    pass\n"
                 "n = len(w)\nif len(x) > 2:\n    pass\nk = [i for i in y if len(i)]\nif s[:3] == 'abc' or s[-len(t):] == t or s[:n] == t:\n    pass\n")
    Assertion.eq(_lines("comparisons", text, aspect="type_equality"), [1], "type")
    Assertion.eq([item[1:3] for item in _run("comparisons", text, aspect="len_truth")], [(3, 4), (3, 19), (3, 29), (3, 48), (8, 22)], "len")
    Assertion.eq([item[1:3] for item in _run("comparisons", text, aspect="slice_prefix")], [(9, 4), (9, 22)], "slices")
    quoted: str = "if item[:1] == item[-1:] == '\"':\n    pass\nif item[-1:] == item[:1]:\n    pass\nif s[:1] == '\"' == t:\n    pass\n"
    Assertion.eq([item[1:3] for item in _run("comparisons", quoted, aspect="slice_prefix")], [(5, 4)], "two slices compared: not a prefix test (HARDEN-24)")


def JT_code_constructs_exceptions() -> None:
    """
        bare_except, broad_except (re-raise accepted), base_exception and exception_class (base, suffix, stutter,
        warnings excluded).

        Returns
        ----------
        None
            Nothing.
    """
    text: str = ("try:\n    a()\nexcept:\n    pass\ntry:\n    a()\nexcept (ValueError, Exception):\n    log()\ntry:\n    a()\nexcept Exception:\n"
                 "    raise\nclass FooError(Exception):\n    pass\nclass Odd(BaseException):\n    pass\nclass LoneError:\n    pass\nclass Note(UserWarning):\n"
                 "    pass\nclass Error(Exception):\n    pass\n")
    files: dict[str, str] = {"foo.py": text}
    Assertion.eq(_lines("constructs", files, aspect="bare_except"), [3], "bare")
    Assertion.eq(_lines("constructs", files, aspect="broad_except"), [3, 7], "broad")
    Assertion.eq(_lines("constructs", files, aspect="base_exception"), [15], "BaseException")
    Assertion.eq([(line, name) for _path, line, _column, name in _run("constructs", files, aspect="exception_class")],
                 [(13, "FooError"), (15, "Odd"), (17, "LoneError")], "exception classes")


def JT_code_constructs_functions() -> None:
    """
        lambda_assignment, mutable_default, call_default, inconsistent_return (exits, endless loops, generators),
        finally_exit, staticmethod and nested_function.

        Returns
        ----------
        None
            Nothing.
    """
    text: str = ("f = lambda: 0\ng: Any = lambda: 1\nh.attr = lambda: 2\ndef d(a=[], b=dict(), c=time.time(), e=frozenset(), *, k={}):\n    pass\n"
                 "def r1(x):\n    if x:\n        return 1\ndef r2(x):\n    if x:\n        return 1\n    sys.exit(1)\ndef r3():\n    while True:\n"
                 "        return 1\ndef r4(x):\n    yield x\n    return\ndef r5(x):\n    if x:\n        return\n    return 2\n"
                 "def fin():\n    for i in x:\n        try:\n            pass\n        finally:\n            for j in y:\n                break\n            continue\n"
                 "class K:\n    @staticmethod\n    def s():\n        pass\ndef outer(v):\n    def keep():\n        return v\n    def hide():\n        return 1\n"
                 "    return keep, hide\n")
    Assertion.eq(_lines("constructs", text, aspect="lambda_assignment"), [1, 2], "lambda")
    Assertion.eq([item[1:3] for item in _run("constructs", text, aspect="mutable_default")], [(4, 9), (4, 15), (4, 58)], "mutable")
    Assertion.eq([item[1:3] for item in _run("constructs", text, aspect="call_default")], [(4, 25)], "call")
    Assertion.eq(_lines("constructs", text, aspect="inconsistent_return"), [6, 21], "returns")
    Assertion.eq(_lines("constructs", text, aspect="finally_exit"), [30], "finally")
    Assertion.eq(_lines("constructs", text, aspect="staticmethod"), [32], "staticmethod")
    Assertion.eq([item[3] for item in _run("constructs", text, aspect="nested_function")], ["hide"], "nested")


def JT_code_constructs_strings() -> None:
    """
        string_concat_loop, string_plus_format and logging_format, with their heuristics.

        Returns
        ----------
        None
            Nothing.
    """
    text: str = ("s = ''\nn = 0\nfor x in y:\n    s += x\n    n += 1\n    t = t + 'a'\nz = 'a' + b + c\nw = a + b\nv = a + b + c\nu = str(a) + b + c\n"
                 "logging.info(f'{x}')\nlog.debug('%s' % x)\nself.logger.error('a' + b)\nlogger.log(10, '{}'.format(x))\nlogger.info('%s', x)\n"
                 "printer.info(f'{x}')\n")
    Assertion.eq(_lines("constructs", text, aspect="string_concat_loop"), [4, 6], "loops")
    Assertion.eq(_lines("constructs", text, aspect="string_plus_format"), [7, 10], "plus")
    Assertion.eq(_lines("constructs", text, aspect="logging_format"), [11, 12, 13, 14], "logging")


def JT_code_constructs_expressions() -> None:
    """
        dict_keys_iteration, readlines_iteration, map_filter_lambda, power_feature and open_without_with.

        Returns
        ----------
        None
            Nothing.
    """
    text: str = ("for k in d.keys():\n    pass\nif k in d.keys():\n    pass\nx = [line for line in f.readlines()]\nm = map(lambda a: a, y)\n"
                 "n = map(str, y)\nclass P(metaclass=M):\n    def __del__(self):\n        pass\n__import__('os')\nf = open('x')\n"
                 "with open('y') as g:\n    pass\nwith closing(open('z')) as h:\n    pass\ndef opener():\n    return open('w')\n")
    Assertion.eq(_lines("constructs", text, aspect="dict_keys_iteration"), [1, 3], "keys")
    Assertion.eq(_lines("constructs", text, aspect="readlines_iteration"), [5], "readlines")
    Assertion.eq(_lines("constructs", text, aspect="map_filter_lambda"), [6], "map")
    Assertion.eq(_lines("constructs", text, aspect="power_feature", names=("__import__",)), [8, 9, 11], "power")
    Assertion.eq(_lines("constructs", text, aspect="power_feature"), [8, 9], "names default empty")
    Assertion.eq(_lines("constructs", text, aspect="open_without_with", names=("open",)), [12], "open")


def JT_code_constructs_modules() -> None:
    """
        assert_statement (test files exempt), total_ordering, public_without_all (scripts exempt), mutable_global,
        main_guard and shebang_without_main.

        Returns
        ----------
        None
            Nothing.
    """
    library: str = "#!/usr/bin/env python3\nitems = []\n_cache = {}\nLIMITS = [1]\nassert items\nclass V:\n    def __lt__(self, o):\n        return 1\nprint(1)\n"
    script: str = "def main():\n    pass\nif __name__ == '__main__':\n    main()\n"
    Assertion.eq(_lines("constructs", {"lib.py": library, "tests/test_lib.py": "assert 1\n"}, aspect="assert_statement"), [5], "assert")
    Assertion.eq(_lines("constructs", {"lib.py": library, "test_x.py": "assert 1\n"}, aspect="assert_statement", settings=None), [5], "test_*.py")
    Assertion.eq(_lines("constructs", library, aspect="total_ordering"), [6], "ordering")
    Assertion.eq(_lines("constructs", {"lib.py": library, "run.py": script}, aspect="public_without_all"), [6], "__all__")
    Assertion.eq(_lines("constructs", library, aspect="mutable_global"), [2], "globals")
    Assertion.eq(_lines("constructs", {"lib.py": library, "run.py": script, "pkg/__init__.py": "setup()\n"}, aspect="main_guard"), [9], "main guard")
    Assertion.eq(_lines("constructs", {"lib.py": library, "run.py": "#!/usr/bin/env python3\n" + script}, aspect="shebang_without_main"), [1], "shebang")


def JT_code_constructs_annotations() -> None:
    """
        implicit_optional accepts every spelling of an optional type; missing_annotations checks public functions and
        methods only, without self, cls and the return of __init__.

        Returns
        ----------
        None
            Nothing.
    """
    text: str = ("def f(a: int = None, b: int | None = None, c: Optional[int] = None, d: 'int | None' = None, e: Any = None,\n"
                 "      g: Union[int, None] = None, *, h: str = None):\n    pass\nclass C:\n    def __init__(self, x: int):\n        pass\n"
                 "    def m(self, y) -> None:\n        pass\n    @classmethod\n    def c(cls) -> None:\n        pass\ndef _private(z):\n    pass\n"
                 "def public(z: int):\n    def inner(q):\n        pass\n")
    Assertion.eq([item[3] for item in _run("constructs", text, aspect="implicit_optional")], ["a", "h"], "optional")
    Assertion.eq([item[3] for item in _run("constructs", text, aspect="missing_annotations")], ["f", "m", "public"], "annotations")


def JT_code_naming_styles() -> None:
    """
        Naming targets class, exception, function, method, argument and the variables of each scope, with styles,
        ignore_names, type bindings and constants accepted where they should be.

        Returns
        ----------
        None
            Nothing.
    """
    text: str = ("from typing import TypeVar, NamedTuple\nmyVar = 1\nMAX = 2\nAlias = dict[str, int]\nPoint = NamedTuple('Point', [])\n"
                 "class my_class:\n    classVar = 1\n    CONST = 2\n    def Method(self, Arg):\n        localVar = 1\n        Pair = namedtuple('Pair', 'a b')\n"
                 "        global myVar\n        myVar = 3\n    def setUp(self):\n        pass\nclass Boom(ValueError):\n    pass\ndef camelFunc():\n    pass\n")
    Assertion.eq([item[3] for item in _run("naming", text, "class", style="cap_words")], ["my_class"], "class")
    Assertion.eq([item[3] for item in _run("naming", text, "exception", suffix="Error")], ["Boom"], "exception")
    Assertion.eq([item[3] for item in _run("naming", text, "function", style="lower", ignore_names=("setup",))], ["Method", "camelFunc"], "function")
    Assertion.eq([item[3] for item in _run("naming", text, "method", style="snake_case")], ["Method", "setUp"], "method")
    Assertion.eq([item[3] for item in _run("naming", text, "argument", style="lower")], ["Arg"], "argument")
    Assertion.eq([item[3] for item in _run("naming", text, "function_variable", style="lower")], ["localVar"], "function variable")
    Assertion.eq([item[3] for item in _run("naming", text, "class_variable", style="no_mixed_case")], ["classVar"], "class variable")
    Assertion.eq([item[3] for item in _run("naming", text, "global_variable", style="snake_case")], ["myVar"], "global variable")
    Assertion.eq(_run("naming", text, "global_variable"), [], "no style, no check")


def JT_code_naming_special() -> None:
    """
        Naming targets constant, type_var, first_argument, dunder, single_char, mangled and type_in_name.

        Returns
        ----------
        None
            Nothing.
    """
    text: str = ("from typing import TypeVar\nimport numpy as l\nT = TypeVar('T')\nbad_t = TypeVar('bad_t')\nlimit = 10\ncount = 0\ncount += 1\n"
                 "class K:\n    __hidden = 1\n    @classmethod\n    def make(this):\n        pass\n    def __new__(klass):\n        pass\n"
                 "    def plain(me):\n        self.__x = 1\n    def none():\n        pass\n    def __custom__(self):\n        pass\n"
                 "def __getattr__(name):\n    pass\ndef __weird__():\n    pass\nfor O in x:\n    I: int = 1\n    a, l = 1, 2\n    names_list = []\n"
                 "with f() as f:\n    pass\n")
    Assertion.eq([item[3] for item in _run("naming", text, "constant", style="upper_snake")], ["limit"], "constant")
    Assertion.eq([item[3] for item in _run("naming", text, "type_var")], ["bad_t"], "type variable")
    Assertion.eq([item[3] for item in _run("naming", text, "first_argument", method_kind="class", first_name="cls")], ["this", "klass"], "cls")
    Assertion.eq([item[3] for item in _run("naming", text, "first_argument")], ["me", "none"], "self")
    Assertion.eq([item[3] for item in _run("naming", text, "dunder")], ["__weird__"], "dunder functions")
    Assertion.eq([item[3] for item in _run("naming", text, "dunder", dunder_scope="all")], ["__custom__", "__weird__"], "every dunder")
    Assertion.eq([item[1:4] for item in _run("naming", text, "single_char", forbidden=("l", "O", "I"))], [(2, 17, "l"), (25, 5, "O"), (27, 8, "l")], "E741")
    Assertion.eq([item[3] for item in _run("naming", text, "single_char", allowed_single=("f",))], ["l", "T", "O", "I", "a", "l"], "one letter")
    Assertion.eq([item[3] for item in _run("naming", text, "mangled")], ["__hidden", "__x"], "mangled")
    Assertion.eq([item[3] for item in _run("naming", text, "type_in_name")], ["names_list"], "type in name")


def JT_code_metrics() -> None:
    """
        comprehension_clauses, lambda_length, conditional_lines and try_statements with their limits.

        Returns
        ----------
        None
            Nothing.
    """
    text: str = ("a = [x for x in y for z in x]\nb = {x for x in y if x if x}\nc = (x for x in y if x)\nf = lambda v: v.some_rather_long_name\n"
                 "g = (lambda v:\n     v)\nh = (one if (condition and\n             other) else two)\ntry:\n    a = 1\n    if a:\n        b = 2\nexcept E:\n    pass\n"
                 "try:\n    a = 1\n    b = 2\n    c = 3\nfinally:\n    pass\n")
    Assertion.eq([item[1:3] for item in _run("metrics", text, aspect="comprehension_clauses", max=1)], [(1, 5), (2, 5)], "comprehensions")
    Assertion.eq(_lines("metrics", text, aspect="lambda_length", max=20), [4, 5], "lambdas")
    Assertion.eq(_lines("metrics", text, aspect="conditional_lines", max=1), [7], "conditional")
    Assertion.eq(_lines("metrics", text, aspect="try_statements", max=2), [9], "try with handlers only")
    Assertion.eq(_lines("metrics", text, aspect="try_statements", max=3), [], "limit")


def _codes(set_name: str) -> list[tuple[str, str, str, str]]:
    """
        (category/name, code, aliases, ref) of the code-family rules of a ruleset, read from the rule files.

        Parameters
        ----------
        set_name : str
            `pep8` or `google`.

        Returns
        ----------
        list[tuple[str, str, str, str]]
            The rules whose checks use a primitive of the code family.
    """
    found: list[tuple[str, str, str, str]] = []
    for path in sorted((RULESETS / set_name).glob("*/*.ini")):
        text: str = path.read_text()
        if not any(f"kind = python:{kind}\n" in text for kind in CODE_KINDS):
            continue
        values: dict[str, str] = {}
        for line in text.splitlines():
            key, _, value = line.partition(" = ")
            if key in ("code", "aliases", "ref") and key not in values:
                values[key] = value
        found.append((f"{path.parent.name}/{path.stem}", values.get("code", ""), values.get("aliases", ""), values.get("ref", "")))
    return found


def JT_code_rulesets_codes() -> None:
    """
        The code-family rules: 37 in pep8 (PYPEP8- codes, a tool alias only on PYPEP8-<tool code>) and 44 in google
        (PYGOOGLE- codes, no alias), each citing a section of its own guide.

        Returns
        ----------
        None
            Nothing.
    """
    pep8: list[tuple[str, str, str, str]] = _codes("pep8")
    google: list[tuple[str, str, str, str]] = _codes("google")
    Assertion.eq((len(pep8), len(google)), (37, 44), "counts")
    Assertion(all(code.startswith("PYPEP8-") and (alias == "" or code == f"PYPEP8-{alias}") for _id, code, alias, _ref in pep8), "pep8 codes and aliases")
    Assertion(all(code.startswith("PYGOOGLE-") and alias == "" for _id, code, alias, _ref in google), "google codes, no alias")
    pep8_sections: tuple[str, ...] = ("Code Lay-out", "Whitespace in Expressions", "Naming Conventions", "Programming Recommendations", "Public and Internal")
    Assertion(all(ref.startswith(pep8_sections) for *_rest, ref in pep8), "pep8 refs are PEP 8 sections")
    Assertion(all(ref[:1].isdigit() for *_rest, ref in google), "google refs are numbered sections of the Google guide")


def JT_code_rules_in_a_run() -> None:
    """
        The rules run through JCCS on a project: pep8 by default, google when selected, aliases as selectors.

        Returns
        ----------
        None
            Nothing.
    """
    files: dict[str, str] = {"app.py": "import os, sys\n\nif os == None:\n    pass\n"}
    result: CheckResult = run_check(files, addons=(ADDON,), only=("PYPEP8-E401", "E711"))
    Assertion.eq([(item.location.line, item.code) for item in result.diagnostics], [(1, "PYPEP8-E401"), (3, "PYPEP8-E711")], "pep8 and an alias selector")
    result = run_check(files, "[rulesets]\npython = google\n", addons=(ADDON,), only=("PYGOOGLE-I4", "PYGOOGLE-X3"))
    Assertion.eq([(item.location.line, item.code) for item in result.diagnostics], [(1, "PYGOOGLE-I4"), (3, "PYGOOGLE-X3")], "google")


# ---------------------------------------------------------------------------
# Run
# ---------------------------------------------------------------------------

# Tests of jccs_python.primitives.code (statements, imports, comparisons, constructs, naming, metrics) and its rules.
JTT_PYTHON_UNITS_Code: JarTest = JarTest()
JTT_PYTHON_UNITS_Code.fetch()

if __name__ == "__main__":
    JTT_EXIT_CODE: int = JTT_PYTHON_UNITS_Code.run()
    raise SystemExit(JTT_EXIT_CODE or suite_exit_code(JTT_PYTHON_UNITS_Code))
