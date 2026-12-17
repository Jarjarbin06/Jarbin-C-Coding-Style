import configparser
import tempfile
from collections import Counter
from collections.abc import Mapping
from pathlib import Path
from types import MappingProxyType, SimpleNamespace
from typing import Any

from jarbin_toolkit_jartest import JarTest, Assertion

from jccs_api.fixers import Edit, FixContext, Fixer
from jccs_api.testing import FixResult, run_check, run_fix
from jccs_python.addon import ADDON
from jccs_python.constants import TARGET_HINT
from jccs_python.fixers import FIXERS
from jccs_python.fixers.code import (AnnotateNoneReturn, CompareSingleton, ExplicitReturnNone, LambdaToDef, LenTruth, LoggingArgs, MapToComprehension,
                                     NoneDefault, PlusToFstring, Startswith, TypeIdentity, string_literal)
from jccs_python.fixers.imports import AbsoluteImport, package_path
from jccs_python.primitives.code import Comparisons, Constructs, Imports, code_of

from ..helpers import analyse, source, suite_exit_code
from ..projects import RULESETS_DIRECTORY, SET_CONFIGS


# Kinds of the fixers of plan 28 M4 in this group, and the proof each one names.
M4_KINDS: tuple[str, ...] = ("type_identity", "len_truth", "startswith", "map_to_comprehension", "lambda_to_def", "none_default",
                             "annotate_none_return", "explicit_return_none", "plus_to_fstring", "logging_args", "absolute_import", "compare_singleton")

# Codes of the rules whose findings the end-to-end projects fix, per ruleset.
FIXED_CODES: dict[str, tuple[str, ...]] = {
    "pep8": ("PYPEP8-P1001", "PYPEP8-E721", "PYPEP8-P1003", "PYPEP8-P1002", "PYPEP8-E731", "PYPEP8-P1005"),
    "google": ("PYGOOGLE-F5", "PYGOOGLE-Q5", "PYGOOGLE-Q1", "PYGOOGLE-X2"),
}


class _Project:
    """
        Project view of a fix context with fixed hints (the target version of a project), for the fixers that read them.

        Attributes
        ----------
        available : bool
            Always True.
        values : Mapping[str, Any]
            The hints.
    """

    def __init__(self, values: Mapping[str, Any]) -> None:
        """
            Keep the hints.

            Parameters
            ----------
            values : Mapping[str, Any]
                The hints.

            Returns
            ----------
            None
                Nothing.
        """
        self.available: bool = True
        self.values: Mapping[str, Any] = values

    def hints(self, language: str | None = None) -> Mapping[str, Any]:
        """
            Hints of the Python pre-pass.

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
            `[addon:python]` values (none).

            Parameters
            ----------
            addon : str | None
                Unused.

            Returns
            ----------
            Mapping[str, Any]
                Empty.
        """
        return {}

    def analyse(self, source_file: Any) -> Any:
        """
            Unit of a text (unused by these fixers).

            Parameters
            ----------
            source_file : Any
                The file.

            Returns
            ----------
            Any
                None.
        """
        return None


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


def _positions(primitive: Any, aspect: str, text: str, parameters: Mapping[str, Any] | None = None, path: str = "a.py") -> list[tuple[int, int]]:
    """
        Positions of the findings of one aspect of a code primitive on a text (the diagnostics a fixer receives).

        Parameters
        ----------
        primitive : Any
            The primitive (`Comparisons()`, `Constructs()`, `Imports()`).
        aspect : str
            The aspect.
        text : str
            Python text.
        parameters : Mapping[str, Any] | None
            Check parameters besides the aspect.
        path : str
            Path of the file.

        Returns
        ----------
        list[tuple[int, int]]
            (line, column) of each finding.
    """
    code: Any = code_of(analyse(text, path))
    if code is None:
        return []
    values: dict[str, Any] = {"aspect": aspect, **(parameters or {})}
    return [(finding.line, finding.column) for finding in getattr(primitive, f"_{aspect}")(code, path, values, {})]


def _fix(fixer: Fixer, primitive: Any, aspect: str, text: str, *, path: str = "a.py", root: str = ".", project: Any = None) -> str:
    """
        Text after the first fix a fixer proposes and proves for the findings of an aspect.

        Parameters
        ----------
        fixer : Fixer
            The fixer.
        primitive : Any
            The primitive that reports the aspect.
        aspect : str
            The aspect.
        text : str
            Python text.
        path : str
            Path of the file, relative to the root.
        root : str
            Project root.
        project : Any
            Project view of the context (None: the empty view).

        Returns
        ----------
        str
            The new text (the text itself when nothing is proposed or proven).
    """
    for line, column in _positions(primitive, aspect, text, path=path):
        diagnostic: Any = SimpleNamespace(location=SimpleNamespace(line=line, column=column), data={})
        extra: dict[str, Any] = {"project": project} if project is not None else {}
        context: FixContext = FixContext(source(text, path), None, diagnostic, MappingProxyType({"aspect": aspect}), root=root, **extra)
        edits: tuple[Edit, ...] = fixer.propose(context)
        if edits:
            after: str = _apply(text, edits)
            return after if fixer.proof(context, after) else text
    return text


def _cases(fixer: Fixer, primitive: Any, aspect: str, cases: tuple[tuple[str, str, str], ...], **options: Any) -> None:
    """
        Assert the result of a fixer on each case, that its aspect reports nothing on a fixed text, and that a second
        pass proposes nothing (idempotence).

        Parameters
        ----------
        fixer : Fixer
            The fixer.
        primitive : Any
            The primitive that reports the aspect.
        aspect : str
            The aspect.
        cases : tuple[tuple[str, str, str], ...]
            (text, expected text, label); the expected text equals the text for a refused case.
        options : Any
            `path`, `root` and `project` of `_fix`.

        Returns
        ----------
        None
            Nothing.
    """
    for text, expected, label in cases:
        fixed: str = _fix(fixer, primitive, aspect, text, **options)
        Assertion.eq(fixed, expected, f"{fixer.kind}: {label}")
        if fixed != text:
            Assertion.eq(_positions(primitive, aspect, fixed, path=options.get("path", "a.py")), [], f"{fixer.kind}: {label}: no finding left")
        Assertion.eq(_fix(fixer, primitive, aspect, fixed, **options), fixed, f"{fixer.kind}: {label}: idempotent")


def _declared(path: str, check: str) -> tuple[str | None, str | None]:
    """
        Fix and fix kind a check of a rule file declares.

        Parameters
        ----------
        path : str
            Rule file, relative to the rulesets directory.
        check : str
            Check identifier.

        Returns
        ----------
        tuple[str | None, str | None]
            (`fix`, `fix.kind`).
    """
    parser: configparser.ConfigParser = configparser.ConfigParser(interpolation=None)
    parser.read(RULESETS_DIRECTORY / path, encoding="utf-8")
    section: Any = parser[f"check:{check}"]
    return section.get("fix"), section.get("fix.kind")


def JT_code_fixers_declared() -> None:
    """
        The fixers of plan 28 M4 are registered once for `python`, name the expected-tree proof, and are declared
        unsafe by the checks they serve.

        Returns
        ----------
        None
            Nothing.
    """
    kinds: list[str] = [fixer.kind for fixer in FIXERS]
    for fixer in FIXERS:
        if fixer.kind in M4_KINDS:
            Assertion.eq(kinds.count(fixer.kind), 1, f"{fixer.kind} once")
            Assertion.eq(fixer.declared_proofs(), ("expected_tree",), f"{fixer.kind} proof")
            Assertion.eq(fixer.languages, ("python",), f"{fixer.kind} language")
    Assertion.eq(sorted(kind for kind in kinds if kind in M4_KINDS), sorted(M4_KINDS), "every M4 fixer registered")
    declared: tuple[tuple[str, str, str], ...] = (
        ("pep8/programming/bool_identity.ini", "identity", "compare_singleton"),
        ("pep8/programming/isinstance.ini", "type", "type_identity"),
        ("pep8/programming/sequence_truth.ini", "length", "len_truth"),
        ("google/expressions/implicit_false.ini", "length", "len_truth"),
        ("pep8/programming/startswith.ini", "slicing", "startswith"),
        ("google/expressions/map_filter_lambda.ini", "lambda", "map_to_comprehension"),
        ("pep8/programming/lambda_assignment.ini", "lambda", "lambda_to_def"),
        ("google/functions/mutable_default.ini", "mutable", "none_default"),
        ("google/types/annotate_public.ini", "annotations", "annotate_none_return"),
        ("pep8/programming/consistent_returns.ini", "returns", "explicit_return_none"),
        ("google/strings/no_plus_formatting.ini", "plus", "plus_to_fstring"),
        ("google/strings/logging_format.ini", "pattern", "logging_args"),
        ("google/imports/full_package_path.ini", "relative", "absolute_import"),
    )
    for path, check, kind in declared:
        Assertion.eq(_declared(path, check), ("unsafe", f"python:{kind}"), f"{path}: {check}")


def JT_code_fixers_bool_identity() -> None:
    """
        compare_singleton drops an identity test on True or False (P-22, PYPEP8-P1001), parenthesises a low-precedence
        operand and refuses two singletons and a comment.

        Returns
        ----------
        None
            Nothing.
    """
    _cases(CompareSingleton(), Comparisons(), "bool_identity", (
        ("if x is True:\n    pass\n", "if x:\n    pass\n", "is True"),
        ("if x is False:\n    pass\n", "if not x:\n    pass\n", "is False"),
        ("if x is not True:\n    pass\n", "if not x:\n    pass\n", "is not True"),
        ("if x is not False:\n    pass\n", "if x:\n    pass\n", "is not False"),
        ("ok = c and (a or b) is True\n", "ok = c and (a or b)\n", "operand keeps its parentheses"),
        ("if True is False:\n    pass\n", "if True is False:\n    pass\n", "two singletons: refused"),
        ("if (x  # c\n        is True):\n    pass\n", "if (x  # c\n        is True):\n    pass\n", "comment: refused"),
    ))


def JT_code_fixers_type_identity() -> None:
    """
        type_identity compares types with `is` (P-23, PYPEP8-E721), spaces the operator, and refuses a chained
        comparison and a module that rebinds `type`.

        Returns
        ----------
        None
            Nothing.
    """
    _cases(TypeIdentity(), Comparisons(), "type_equality", (
        ("if type(a) == type(b):\n    pass\n", "if type(a) is type(b):\n    pass\n", "=="),
        ("if type(a) != int:\n    pass\n", "if type(a) is not int:\n    pass\n", "!="),
        ("ok = type(a)==type(b)\n", "ok = type(a) is type(b)\n", "operator without spaces"),
        ("if a < type(a) == type(b):\n    pass\n", "if a < type(a) == type(b):\n    pass\n", "chained: refused"),
        ("def f(type):\n    return type(a) == type(b)\n", "def f(type):\n    return type(a) == type(b)\n", "type rebound: refused"),
    ))


def JT_code_fixers_len_truth() -> None:
    """
        len_truth tests the sequence itself (P-24, PYPEP8-P1003, PYGOOGLE-X5), parenthesises a low-precedence argument,
        and refuses a call argument, a non-empty test whose value is kept, a comment and a rebound `len`.

        Returns
        ----------
        None
            Nothing.
    """
    _cases(LenTruth(), Comparisons(), "len_truth", (
        ("if len(seq):\n    pass\n", "if seq:\n    pass\n", "truth value"),
        ("if not len(seq):\n    pass\n", "if not seq:\n    pass\n", "not"),
        ("if len(seq) == 0:\n    pass\n", "if not seq:\n    pass\n", "== 0"),
        ("while 0 < len(seq):\n    pass\n", "while seq:\n    pass\n", "0 < len"),
        ("if len(seq) >= 1 and ok:\n    pass\n", "if seq and ok:\n    pass\n", ">= 1 in and"),
        ("empty = len(seq) == 0\n", "empty = not seq\n", "empty test outside a condition"),
        ("if len(a or b) == 0:\n    pass\n", "if not (a or b):\n    pass\n", "low-precedence argument"),
        ("full = len(seq) > 0\n", "full = len(seq) > 0\n", "non-empty value kept: refused"),
        ("if len(items()):\n    pass\n", "if len(items()):\n    pass\n", "call argument: refused"),
        ("if len(seq  # c\n       ):\n    pass\n", "if len(seq  # c\n       ):\n    pass\n", "comment: refused"),
        ("len = size\nif len(seq):\n    pass\n", "len = size\nif len(seq):\n    pass\n", "len rebound: refused"),
    ))


def JT_code_fixers_startswith() -> None:
    """
        startswith writes `str.startswith()` or `str.endswith()` (P-25, PYPEP8-P1002), `not` for `!=`, keeps the
        parentheses of the receiver, and refuses a bound that is not the literal's length and a step.

        Returns
        ----------
        None
            Nothing.
    """
    _cases(Startswith(), Comparisons(), "slice_prefix", (
        ("if foo[:3] == 'bar':\n    pass\n", "if foo.startswith('bar'):\n    pass\n", "prefix"),
        ("if foo[-3:] != 'bar':\n    pass\n", "if not foo.endswith('bar'):\n    pass\n", "suffix, !="),
        ("ok = 'ab' == (x + y)[:2]\n", "ok = (x + y).startswith('ab')\n", "literal first, parenthesised receiver"),
        ("if foo[:2] == 'bar':\n    pass\n", "if foo[:2] == 'bar':\n    pass\n", "other length: refused"),
        ("if foo[:3:1] == 'bar':\n    pass\n", "if foo[:3:1] == 'bar':\n    pass\n", "step: refused"),
        ("if foo[:len(p)] == p:\n    pass\n", "if foo[:len(p)] == p:\n    pass\n", "not a literal: refused"),
    ))


def JT_code_fixers_map_to_comprehension() -> None:
    """
        map_to_comprehension writes a list comprehension or a generator expression (P-27, PYGOOGLE-X2), and refuses
        several parameters, a default, several iterables, a walrus and a rebound builtin.

        Returns
        ----------
        None
            Nothing.
    """
    _cases(MapToComprehension(), Constructs(), "map_filter_lambda", (
        ("ys = list(map(lambda x: x * 2, xs))\n", "ys = [x * 2 for x in xs]\n", "list(map())"),
        ("ys = map(lambda x: x * 2, xs)\n", "ys = (x * 2 for x in xs)\n", "bare map"),
        ("total = sum(map(lambda x: x * 2, xs))\n", "total = sum(x * 2 for x in xs)\n", "only argument"),
        ("ys = list(filter(lambda x: x > 1, xs))\n", "ys = [x for x in xs if x > 1]\n", "list(filter())"),
        ("ys = map(lambda x: x if x else 0, a if c else b)\n", "ys = (x if x else 0 for x in (a if c else b))\n", "conditional iterable"),
        ("ys = map(lambda x, y: x + y, xs, zs)\n", "ys = map(lambda x, y: x + y, xs, zs)\n", "two parameters: refused"),
        ("ys = map(lambda x=1: x, xs)\n", "ys = map(lambda x=1: x, xs)\n", "default: refused"),
        ("ys = map(lambda x: (y := x), xs)\n", "ys = map(lambda x: (y := x), xs)\n", "walrus: refused"),
        ("map = dict\nys = map(lambda x: x, xs)\n", "map = dict\nys = map(lambda x: x, xs)\n", "map rebound: refused"),
    ))


def JT_code_fixers_lambda_to_def() -> None:
    """
        lambda_to_def writes a `def` (P-28, PYPEP8-E731) in a function body or for a private module-level name with its
        blank lines, keeps a trailing comment, and refuses a public module-level name, a class body, an annotated
        target, a statement sharing its line and a generator body.

        Returns
        ----------
        None
            Nothing.
    """
    _cases(LambdaToDef(), Constructs(), "lambda_assignment", (
        ("def f():\n    g = lambda v, *a, k=1: v + k  # add\n    return g\n",
         "def f():\n    def g(v, *a, k=1):\n        return v + k  # add\n    return g\n", "nested"),
        ('"""M."""\nimport os\n_h = lambda: os.sep\nX = 1\n', '"""M."""\nimport os\n\n\ndef _h():\n    return os.sep\n\n\nX = 1\n', "private module name"),
        ("h = lambda: 0\n", "h = lambda: 0\n", "public module name: refused"),
        ("class A:\n    h = lambda self: 0\n", "class A:\n    h = lambda self: 0\n", "class body: refused"),
        ("def f():\n    g: Any = lambda: 0\n    return g\n", "def f():\n    g: Any = lambda: 0\n    return g\n", "annotated: refused"),
        ("def f():\n    g = lambda: 0; x = 1\n    return g\n", "def f():\n    g = lambda: 0; x = 1\n    return g\n", "shared line: refused"),
        ("def f():\n    g = lambda: (yield)\n    return g\n", "def f():\n    g = lambda: (yield)\n    return g\n", "yield: refused"),
    ))


def JT_code_fixers_none_default() -> None:
    """
        none_default defaults to None and builds the value after the docstring (P-29, PYGOOGLE-F5), writes `T | None`
        from Python 3.10, and refuses a lambda, a body on the header line, an older target with an annotation and a
        default on several lines.

        Returns
        ----------
        None
            Nothing.
    """
    _cases(NoneDefault(), Constructs(), "mutable_default", (
        ('def f(a=[]):\n    """Doc."""\n    return a\n', 'def f(a=None):\n    """Doc."""\n    if a is None:\n        a = []\n    return a\n', "after the docstring"),
        ("def f(*, b: dict = {}) -> dict:\n    return b", "def f(*, b: dict | None = None) -> dict:\n    if b is None:\n        b = {}\n    return b",
         "keyword-only, annotated, no final line break"),
        ("f = lambda a=[]: a\n", "f = lambda a=[]: a\n", "lambda: refused"),
        ("def f(a=[]): return a\n", "def f(a=[]): return a\n", "body on the header line: refused"),
        ("def f(a=[\n        1]):\n    return a\n", "def f(a=[\n        1]):\n    return a\n", "default on several lines: refused"),
    ))
    old: _Project = _Project({TARGET_HINT: (3, 9)})
    _cases(NoneDefault(), Constructs(), "mutable_default", (
        ("def f(a: list = []):\n    return a\n", "def f(a: list = []):\n    return a\n", "3.9 annotation: refused"),
        ("def f(a=[]):\n    return a\n", "def f(a=None):\n    if a is None:\n        a = []\n    return a\n", "3.9 without annotation"),
    ), project=old)


def JT_code_fixers_annotate_none_return() -> None:
    """
        annotate_none_return writes `-> None` (P-31, PYGOOGLE-T1) when the return is the only missing annotation, and
        refuses a value return, a generator, an abstract method, a stub and a missing parameter annotation.

        Returns
        ----------
        None
            Nothing.
    """
    _cases(AnnotateNoneReturn(), Constructs(), "missing_annotations", (
        ("def run(a: int):\n    print(a)\n", "def run(a: int) -> None:\n    print(a)\n", "function"),
        ("class A:\n    def run(self, a: int):\n        return\n", "class A:\n    def run(self, a: int) -> None:\n        return\n", "method"),
        ("def run(a: int):\n    return a\n", "def run(a: int):\n    return a\n", "value: refused"),
        ("def run(a: int):\n    yield a\n", "def run(a: int):\n    yield a\n", "generator: refused"),
        ("def run(a):\n    print(a)\n", "def run(a):\n    print(a)\n", "parameter missing: refused"),
        ("class A:\n    @abstractmethod\n    def run(self):\n        print(1)\n", "class A:\n    @abstractmethod\n    def run(self):\n        print(1)\n",
         "abstract: refused"),
        ("def run():\n    raise NotImplementedError\n", "def run():\n    raise NotImplementedError\n", "not implemented: refused"),
        ("def run():\n    ...\n", "def run():\n    ...\n", "stub: refused"),
    ))


def JT_code_fixers_explicit_return_none() -> None:
    """
        explicit_return_none writes `return None` for a bare return and at a reachable end (P-32, PYPEP8-P1005), and
        refuses a `finally` that returns and an end after a nested function.

        Returns
        ----------
        None
            Nothing.
    """
    _cases(ExplicitReturnNone(), Constructs(), "inconsistent_return", (
        ("def f(x):\n    if x:\n        return 1\n    return\n", "def f(x):\n    if x:\n        return 1\n    return None\n", "bare return"),
        ("def f(x):\n    if x:\n        return 1\n", "def f(x):\n    if x:\n        return 1\n    return None\n", "reachable end"),
        ("def f(x):\n    if x:\n        return 1", "def f(x):\n    if x:\n        return 1\n    return None", "reachable end, no final line break"),
        ("def f(x):\n    try:\n        return 1\n    finally:\n        if x:\n            return\n",
         "def f(x):\n    try:\n        return 1\n    finally:\n        if x:\n            return\n", "finally returns: refused"),
        ("def f(x):\n    if x:\n        return 1\n    def g():\n        pass\n", "def f(x):\n    if x:\n        return 1\n    def g():\n        pass\n",
         "nested function at the end: refused"),
    ))


def JT_code_fixers_plus_to_fstring() -> None:
    """
        plus_to_fstring writes an f-string (P-35, PYGOOGLE-Q1), doubles braces and drops `str()`, and refuses a chain
        that may add numbers first, mixed quotes, `%`, a field holding a quote and bytes.

        Returns
        ----------
        None
            Nothing.
    """
    _cases(PlusToFstring(), Constructs(), "string_plus_format", (
        ("s = 'a' + x + 'b'\n", "s = f'a{x}b'\n", "literal, field, literal"),
        ('s = "{" + str(n) + "} " + name\n', 's = f"{{{n}}} {name}"\n', "braces and str()"),
        ("s = x + y + 'c'\n", "s = x + y + 'c'\n", "first operand not a string: refused"),
        ("s = 'a' + x + \"b\"\n", "s = 'a' + x + \"b\"\n", "mixed quotes: refused"),
        ("s = '100%' + x + 'b'\n", "s = '100%' + x + 'b'\n", "percent: refused"),
        ("s = 'a' + d['k'] + 'b'\n", "s = 'a' + d['k'] + 'b'\n", "quote in a field: refused"),
    ))


def JT_code_fixers_logging_args() -> None:
    """
        logging_args passes the pattern and its arguments (P-36, PYGOOGLE-Q5): from `%` with a tuple or a literal and
        from an f-string (`%` doubled, conversions kept), and refuses a mapping, a name, an empty tuple, a format spec
        and `{{`.

        Returns
        ----------
        None
            Nothing.
    """
    _cases(LoggingArgs(), Constructs(), "logging_format", (
        ("log.info('x %s %d' % (a, b))\n", "log.info('x %s %d', a, b)\n", "% tuple"),
        ("logger.warning('x %s' % 'y', exc_info=True)\n", "logger.warning('x %s', 'y', exc_info=True)\n", "% literal"),
        ("logging.info(f'got {n!r} for {name}, 100%')\n", "logging.info('got %r for %s, 100%%', n, name)\n", "f-string"),
        ("log.log(level, f'x {a}')\n", "log.log(level, 'x %s', a)\n", "log() with a level"),
        ("log.info('x %(a)s' % values)\n", "log.info('x %(a)s' % values)\n", "mapping: refused"),
        ("log.info('x %s' % value)\n", "log.info('x %s' % value)\n", "name: refused"),
        ("log.info('x' % ())\n", "log.info('x' % ())\n", "empty tuple: refused"),
        ("log.info(f'x {a:>10}')\n", "log.info(f'x {a:>10}')\n", "format spec: refused"),
        ("log.info(f'{{x}} {a}')\n", "log.info(f'{{x}} {a}')\n", "doubled brace: refused"),
    ))


def JT_code_fixers_string_literal() -> None:
    """
        string_literal escapes the backslash, the quote and control characters, so the literal gives the value back.

        Returns
        ----------
        None
            Nothing.
    """
    for value in ("plain", "it's", 'say "hi"', "a\\b", "line\nbreak\ttab\x00", "é ü"):
        for quote in ("'", '"'):
            literal: str = string_literal(value, quote)
            Assertion.eq(eval(literal), value, f"{value!r} in {quote}")  # noqa: S307 - a literal written by the test itself
            Assertion("\n" not in literal, f"{value!r}: one line")


def JT_code_fixers_absolute_import() -> None:
    """
        absolute_import writes the full package path from the `__init__.py` chain (P-41, PYGOOGLE-I3), and refuses a
        project in memory, a file outside a package, dots above the top package and a namespace package.

        Returns
        ----------
        None
            Nothing.
    """
    with tempfile.TemporaryDirectory(prefix="jccs-python-absolute-") as name:
        root: Path = Path(name)
        for folder in ("app/pkg/sub", "loose", "space/inner"):
            (root / folder).mkdir(parents=True)
        for marker in ("app/pkg/__init__.py", "app/pkg/sub/__init__.py", "space/inner/__init__.py"):
            (root / marker).write_text("", encoding="utf-8")
        Assertion.eq(package_path(str(root), "app/pkg/sub/mod.py"), ["pkg", "sub"], "package of a module")
        Assertion.eq(package_path(str(root), "loose/mod.py"), None, "outside a package")
        Assertion.eq(package_path(".", "app/pkg/sub/mod.py"), None, "in memory")
        options: dict[str, Any] = {"path": "app/pkg/sub/mod.py", "root": str(root)}
        _cases(AbsoluteImport(), Imports(), "relative", (
            ("from . import helper\n", "from pkg.sub import helper\n", "same package"),
            ("from ..core import (thing,\n                    other)\n", "from pkg.core import (thing,\n                    other)\n", "parent package"),
            ("from ...x import y\n", "from ...x import y\n", "above the top package: refused"),
        ), **options)
        _cases(AbsoluteImport(), Imports(), "relative", (("from . import x\n", "from . import x\n", "outside a package: refused"),),
               path="loose/mod.py", root=str(root))
        _cases(AbsoluteImport(), Imports(), "relative", (("from . import x\n", "from . import x\n", "in memory: refused"),),
               path="app/pkg/sub/mod.py", root=".")
        _cases(AbsoluteImport(), Imports(), "relative", (("from . import x\n", "from . import x\n", "namespace package above: refused"),),
               path="space/inner/mod.py", root=str(root), project=_Project({"first_party": ("space",)}))


def JT_code_fixers_end_to_end() -> None:
    """
        `jccs check --fix --unsafe-fixes` applies the M4 fixes on a pep8 and a google project: their findings are gone,
        no other finding appears (manual review items aside: a new `def` has its own), and a second run changes
        nothing.

        Returns
        ----------
        None
            Nothing.
    """
    projects: dict[str, tuple[dict[str, str], dict[str, str]]] = {
        "pep8": ({"m.py": ('"""Module."""\n\n\ndef f(x, y, s):\n    """Do."""\n    if x is True:\n        pass\n    if type(x) == type(y):\n        pass\n'
                           "    if len(s) == 0:\n        pass\n    if s[:3] == 'abc':\n        pass\n    g = lambda v: v + 1\n    return g\n\n\n"
                           'def h(x):\n    """Do."""\n    if x:\n        return 1\n')},
                 {"m.py": ('"""Module."""\n\n\n__all__ = [\'f\', \'h\']\n\n\ndef f(x, y, s):\n    """Do."""\n    if x:\n        pass\n    if type(x) is type(y):\n        pass\n'
                           "    if not s:\n        pass\n    if s.startswith('abc'):\n        pass\n    def g(v):\n        return v + 1\n    return g\n\n\n"
                           'def h(x):\n    """Do."""\n    if x:\n        return 1\n    return None\n')}),
        "google": ({"m.py": ('"""Module."""\n\nimport logging\n\n\ndef run(items: list, name: str, values: list = []) -> list:\n    """Run.\n\n    Args:\n'
                             "        items: Items.\n        name: Name.\n        values: Values.\n\n    Returns:\n        The values.\n    \"\"\"\n"
                             "    logging.info('got %s' % (name,))\n    label = 'name: ' + name + '!'\n    return [label, *values, *list(map(lambda i: i * 2, items))]\n")},
                   {"m.py": ('"""Module."""\n\nimport logging\n\n\ndef run(items: list, name: str, values: list | None = None) -> list:\n    """Run.\n\n'
                             "    Args:\n        items: Items.\n        name: Name.\n        values: Values.\n\n    Returns:\n        The values.\n    \"\"\"\n"
                             "    if values is None:\n        values = []\n    logging.info('got %s', name)\n    label = f'name: {name}!'\n"
                             "    return [label, *values, *[i * 2 for i in items]]\n")}),
    }
    for set_name, (files, expected) in projects.items():
        first: FixResult = run_fix(files, SET_CONFIGS[set_name], addons=(ADDON,), languages=("python",), unsafe=True)
        Assertion.eq(dict(first.files), expected, f"{set_name}: fixed")
        checked: Any = run_check(files, SET_CONFIGS[set_name], addons=(ADDON,), languages=("python",))
        before: Counter[str] = Counter(diagnostic.code for diagnostic in checked.diagnostics if not diagnostic.is_manual)
        after: Counter[str] = Counter(diagnostic.code for diagnostic in first.diagnostics if not diagnostic.is_manual)
        Assertion.eq({code: after[code] for code in FIXED_CODES[set_name] if after[code]}, {}, f"{set_name}: no finding of the fixed rules")
        Assertion(all(before[code] > 0 for code in FIXED_CODES[set_name]), f"{set_name}: every fixed rule reported before")
        Assertion.eq({code: (before[code], after[code]) for code in after if after[code] > before[code]}, {}, f"{set_name}: no new finding")
        second: FixResult = run_fix(dict(first.files), SET_CONFIGS[set_name], addons=(ADDON,), languages=("python",), unsafe=True)
        Assertion.eq(dict(second.files), expected, f"{set_name}: idempotent")


# ---------------------------------------------------------------------------
# Run
# ---------------------------------------------------------------------------

# Tests of the unsafe code fixers of plan 28 M4, proven by their expected tree.
JTT_PYTHON_UNITS_CodeFixers: JarTest = JarTest()
JTT_PYTHON_UNITS_CodeFixers.fetch()

if __name__ == "__main__":
    JTT_EXIT_CODE: int = JTT_PYTHON_UNITS_CodeFixers.run()
    raise SystemExit(JTT_EXIT_CODE or suite_exit_code(JTT_PYTHON_UNITS_CodeFixers))
