"""
    Constants of the Python addon shared by several of its modules. The module imports nothing from the addon, so the
    manifest (`jccs_python.addon`) stays cheap to import (ADD-07) and every other module may import it without a cycle.
"""
import ast
import re
from collections.abc import Mapping
from types import MappingProxyType


# ---------------------------------------------------------------------------
# Addon and language
# ---------------------------------------------------------------------------

# Name of the addon, for the manifest and `project_view(run).settings`.
ADDON_NAME: str = "python"

# Language of the addon, named by the manifest and by every primitive and fixer.
LANGUAGE: str = "python"

# Project file read by the frontend: `requires-python` gives `target_version = auto` (plan 23, section 8.3).
PYPROJECT_FILE: str = "pyproject.toml"

# Module file of a package (stem of `__init__.py`).
PACKAGE_STEM: str = "__init__"

# Key of `FixContext.parameters` the core sets from `[jccs] rename_public` (plan 37, HARDEN-02): whether an unsafe
# rename may change a public name of a package.
RENAME_PUBLIC_PARAMETER: str = "rename_public"

# ---------------------------------------------------------------------------
# Native suppression forms (plan 25, section 6.3; plan 23, section 4.7)
# ---------------------------------------------------------------------------

# Tool name of the flake8 and ruff `noqa` comments, for `[suppressions] native`.
NOQA_TOOL: str = "noqa"

# Tool name of the pylint pragmas, for `[suppressions] native`.
PYLINT_TOOL: str = "pylint"

# Literal the pre-scan looks for in the file text before reading the `noqa` forms.
NOQA_MARKER: str = "noqa"

# Literal the pre-scan looks for in the file text before reading the pylint forms.
PYLINT_MARKER: str = "pylint"

# A list of names separated by commas (`E501, W291`, `line-too-long,C0303`).
_NAME_LIST: str = r"[\w-]+(?:[ \t]*,[ \t]*[\w-]+)*"

# A noqa code list: codes separated by commas or by spaces (`E501, W291`, `E501 W291`), as flake8 and ruff read it;
# after a space, only a word shaped like a code (`W291`) goes on the list, so that `# noqa: E501 long URL` reads
# `E501` only.
_NOQA_LIST: str = r"[\w-]+(?:[ \t]*,[ \t]*[\w-]+|[ \t]+[A-Za-z]+[0-9]+(?![\w-]))*"

# Separator of the noqa codes: a comma with spaces around it, or spaces.
NOQA_SEPARATOR: str = r"[ \t]*,[ \t]*|[ \t]+"

# `# noqa: E501,W291`: the codes of its line (flake8, ruff). A bare `# noqa`, or `# noqa E501` without the colon
# (flake8 reads it as bare too), leaves `names` empty: recognised, never honoured.
NOQA_LINE_PATTERN: str = r"\A#[ \t]*noqa(?![\w-])(?:[ \t]*:[ \t]*(?P<names>" + _NOQA_LIST + r"))?"

# `# ruff: noqa: E501`: the codes of the whole file, own line in the module header. A bare `# ruff: noqa` leaves
# `names` empty.
RUFF_FILE_PATTERN: str = r"\A#[ \t]*ruff[ \t]*:[ \t]*noqa(?![\w-])(?:[ \t]*:[ \t]*(?P<names>" + _NOQA_LIST + r"))?"

# `# flake8: noqa`: flake8 skips the whole file, and does not honour a code list after it either; always bare.
FLAKE8_FILE_PATTERN: str = r"\A#[ \t]*flake8[ \t]*:[ \t]*noqa(?![\w-])(?P<names>)"

# Start of a pylint pragma: `# pylint:` and any spaces.
_PYLINT_PREFIX: str = r"\A#[ \t]*pylint[ \t]*:[ \t]*"

# `# pylint: skip-file`, `disable-all`, and a `disable=` or `disable-next=` list holding `all` or a category letter
# (`C`, `R`, `W`, `E`, `I`, `F`): blanket forms, recognised and never honoured (`names` always empty).
PYLINT_BLANKET_PATTERN: str = (_PYLINT_PREFIX + r"(?:skip-file(?![\w-])|disable-all(?![\w-])|disable(?:-next)?[ \t]*=[ \t]*(?:[\w-]+[ \t]*,[ \t]*)*"
                               r"(?:all|[CRWEIF])(?![\w-]))(?P<names>)")

# `# pylint: disable-next=<names>`: the very next physical line.
PYLINT_NEXT_PATTERN: str = _PYLINT_PREFIX + r"disable-next[ \t]*=[ \t]*(?P<names>" + _NAME_LIST + r")?"

# `# pylint: disable=<names>`: after code, its line; on its own line in the module header, the whole file (pylint
# scopes it to the enclosing block, which JCCS honours only at module level).
PYLINT_DISABLE_PATTERN: str = _PYLINT_PREFIX + r"disable[ \t]*=[ \t]*(?P<names>" + _NAME_LIST + r")?"

# Rules that check the statement of `line-too-long`.
_LINE_LENGTH: tuple[str, ...] = ("PYPEP8-E501", "PYGOOGLE-L1")

# Rules that check the statement of `trailing-whitespace`.
_TRAILING_WHITESPACE: tuple[str, ...] = ("PYPEP8-W291", "PYGOOGLE-W8")

# Rules that check the statement of `multiple-imports`.
_MULTIPLE_IMPORTS: tuple[str, ...] = ("PYPEP8-E401", "PYGOOGLE-I4")

# Rules that check the statement of `wrong-import-position`.
_IMPORT_POSITION: tuple[str, ...] = ("PYPEP8-E402", "PYGOOGLE-I7")

# Rules that check the statement of `wildcard-import`.
_WILDCARD_IMPORT: tuple[str, ...] = ("PYPEP8-P202",)

# Rules that check the statement of `bare-except`.
_BARE_EXCEPT: tuple[str, ...] = ("PYPEP8-E722",)

# Rules that check the statement of `unidiomatic-typecheck`.
_TYPECHECK: tuple[str, ...] = ("PYPEP8-E721",)

# Rules that check the statement of `unnecessary-lambda-assignment`.
_LAMBDA_ASSIGNMENT: tuple[str, ...] = ("PYPEP8-E731",)

# Rules that check the statement of `inconsistent-return-statements`.
_RETURNS: tuple[str, ...] = ("PYPEP8-P1005",)

# Rules that check the statement of `lost-exception`.
_FINALLY_EXIT: tuple[str, ...] = ("PYPEP8-P1006",)

# Rules that check the statement of `use-implicit-booleaness-not-len`.
_LEN_AS_CONDITION: tuple[str, ...] = ("PYPEP8-P1003", "PYGOOGLE-X5")

# Rules that check the statement of `multiple-statements`.
_MULTIPLE_STATEMENTS: tuple[str, ...] = ("PYPEP8-E701", "PYPEP8-E702", "PYGOOGLE-L12")

# Rules that check the statement of `singleton-comparison`.
_SINGLETON_COMPARISON: tuple[str, ...] = ("PYPEP8-E711", "PYPEP8-E712", "PYGOOGLE-X3", "PYGOOGLE-X4")

# Rules that check the statement of `bad-classmethod-argument`.
_CLASSMETHOD_ARGUMENT: tuple[str, ...] = ("PYPEP8-N804",)

# Rules that check the statement of `no-self-argument`.
_SELF_ARGUMENT: tuple[str, ...] = ("PYPEP8-N805",)

# Rules that check the statement of `missing-module-docstring`.
_MODULE_DOCSTRING: tuple[str, ...] = ("PYPEP257-D100", "PYPEP8-P801", "PYGOOGLE-D4")

# Rules that check the statement of `missing-class-docstring`.
_CLASS_DOCSTRING: tuple[str, ...] = ("PYPEP257-D101", "PYPEP8-P801", "PYGOOGLE-D13")

# Rules that check the statement of `missing-function-docstring`.
_FUNCTION_DOCSTRING: tuple[str, ...] = ("PYPEP257-D102", "PYPEP257-D103", "PYPEP8-P801", "PYGOOGLE-D6")

# Rules that check the statement of `bad-docstring-quotes`.
_DOCSTRING_QUOTES: tuple[str, ...] = ("PYPEP257-D300", "PYGOOGLE-D1")

# Rules that check the statement of `dangerous-default-value`.
_MUTABLE_DEFAULT: tuple[str, ...] = ("PYGOOGLE-F5",)

# Rules that check the statement of `superfluous-parens`.
_PARENTHESES: tuple[str, ...] = ("PYGOOGLE-L4",)

# Rules that check the statement of the logging-*-interpolation and logging-not-lazy messages.
_LOGGING_FORMAT: tuple[str, ...] = ("PYGOOGLE-Q5",)

# Rules that check the statement of `missing-docstring`, the old message that covers modules, classes and functions.
_ANY_DOCSTRING: tuple[str, ...] = ("PYPEP257-D100", "PYPEP257-D101", "PYPEP257-D102", "PYPEP257-D103", "PYPEP8-P801", "PYGOOGLE-D4", "PYGOOGLE-D13",
                                   "PYGOOGLE-D6")

# pylint message (symbolic name, message ID, and the old name pylint still reads) -> rule codes of the addon that
# check the same statement as the message (PYTHON-09): the rule of each ruleset, since a project selects one; every
# code that exists in the language is tried. flake8, pycodestyle and pydocstyle codes need no table: they are aliases.
# Left out because a rule is broader than the message: bare-except (PYGOOGLE-E1 also forbids catching Exception),
# unnecessary-semicolon (PYGOOGLE-L3 also forbids two statements on a line); and invalid-name, bad-indentation,
# wrong-import-order, broad-exception-caught, consider-iterating-dictionary, consider-using-with, which no rule
# checks as stated.
PYLINT_NAMES: dict[str, tuple[str, ...]] = {
    "line-too-long": _LINE_LENGTH, "C0301": _LINE_LENGTH,
    "trailing-whitespace": _TRAILING_WHITESPACE, "C0303": _TRAILING_WHITESPACE,
    "multiple-imports": _MULTIPLE_IMPORTS, "C0410": _MULTIPLE_IMPORTS,
    "wrong-import-position": _IMPORT_POSITION, "C0413": _IMPORT_POSITION,
    "wildcard-import": _WILDCARD_IMPORT, "W0401": _WILDCARD_IMPORT,
    "bare-except": _BARE_EXCEPT, "W0702": _BARE_EXCEPT,
    "unidiomatic-typecheck": _TYPECHECK, "C0123": _TYPECHECK,
    "unnecessary-lambda-assignment": _LAMBDA_ASSIGNMENT, "C3001": _LAMBDA_ASSIGNMENT,
    "inconsistent-return-statements": _RETURNS, "R1710": _RETURNS,
    "lost-exception": _FINALLY_EXIT, "W0150": _FINALLY_EXIT,
    "use-implicit-booleaness-not-len": _LEN_AS_CONDITION, "len-as-condition": _LEN_AS_CONDITION, "C1802": _LEN_AS_CONDITION,
    "multiple-statements": _MULTIPLE_STATEMENTS, "C0321": _MULTIPLE_STATEMENTS,
    "singleton-comparison": _SINGLETON_COMPARISON, "C0121": _SINGLETON_COMPARISON,
    "bad-classmethod-argument": _CLASSMETHOD_ARGUMENT, "C0202": _CLASSMETHOD_ARGUMENT,
    "no-self-argument": _SELF_ARGUMENT, "E0213": _SELF_ARGUMENT,
    "missing-module-docstring": _MODULE_DOCSTRING, "C0114": _MODULE_DOCSTRING,
    "missing-class-docstring": _CLASS_DOCSTRING, "C0115": _CLASS_DOCSTRING,
    "missing-function-docstring": _FUNCTION_DOCSTRING, "C0116": _FUNCTION_DOCSTRING,
    "missing-docstring": _ANY_DOCSTRING, "C0111": _ANY_DOCSTRING,
    "bad-docstring-quotes": _DOCSTRING_QUOTES, "C0198": _DOCSTRING_QUOTES,
    "dangerous-default-value": _MUTABLE_DEFAULT, "W0102": _MUTABLE_DEFAULT,
    "superfluous-parens": _PARENTHESES, "C0325": _PARENTHESES,
    "logging-not-lazy": _LOGGING_FORMAT, "W1201": _LOGGING_FORMAT,
    "logging-format-interpolation": _LOGGING_FORMAT, "W1202": _LOGGING_FORMAT,
    "logging-fstring-interpolation": _LOGGING_FORMAT, "W1203": _LOGGING_FORMAT,
}

# ---------------------------------------------------------------------------
# Settings of `[addon:python]`
# ---------------------------------------------------------------------------

# Key of `[addon:python]` holding the target version.
TARGET_VERSION_KEY: str = "target_version"

# Key of `[addon:python]` holding the first-party top-level modules.
FIRST_PARTY_KEY: str = "known_first_party"

# Key of `[addon:python]` holding the third-party top-level modules.
THIRD_PARTY_KEY: str = "known_third_party"

# Key of `[addon:python]` holding the test file globs.
TEST_FILES_KEY: str = "test_files"

# Default of `target_version`: the lower bound of `requires-python`, else the running interpreter (plan 23, 8.3).
DEFAULT_TARGET_VERSION: str = "auto"

# Default of `test_files`: the test modules of Google 3.8.2.1 (globs on project paths).
DEFAULT_TEST_FILES: tuple[str, ...] = ("test_*.py", "*_test.py", "tests/**")

# ---------------------------------------------------------------------------
# Project hints and symbol index
# ---------------------------------------------------------------------------

# Hint key: the target version of the parser, (3, N).
TARGET_HINT: str = "target_version"

# Hint key: top-level names of the first-party modules (module index and `known_first_party`).
FIRST_PARTY_HINT: str = "first_party"

# Hint key: top-level names forced into the third-party group (`known_third_party`).
THIRD_PARTY_HINT: str = "third_party"

# Key of the project symbol index in the `LanguageIndex` data of the language (`PythonFrontend.link`, plan 28 PY4).
SYMBOL_INDEX_KEY: str = "symbols"

# ---------------------------------------------------------------------------
# Tokens
# ---------------------------------------------------------------------------

# Flag of the string tokens of a docstring (first statement of a module, class or function).
FLAG_DOCSTRING: str = "docstring"

# Token kinds that carry no meaning.
TRIVIA_KINDS: frozenset[str] = frozenset({"whitespace", "comment", "nl", "continuation"})

# Token kinds of the trivia that does not end a logical line (whitespace, comments, line continuations): skipped to
# find the next code token of a line, after a semicolon or after the colon of a definition header.
INLINE_TRIVIA_KINDS: frozenset[str] = frozenset({"whitespace", "comment", "continuation"})

# Kinds of the tokens a node never starts or ends on, and that carry no meaning for the positions of the checks
# (layout and markers).
LAYOUT_KINDS: frozenset[str] = TRIVIA_KINDS | {"newline", "indent", "dedent"}

# Token kinds of a line break (pycodestyle NEWLINE): they end a logical line.
LINE_BREAK_KINDS: frozenset[str] = frozenset({"newline", "nl"})

# Token kinds of the literal parts of an f-string or a t-string: they own every character up to the next token.
FSTRING_MIDDLE_KINDS: frozenset[str] = frozenset({"fstring_middle", "tstring_middle"})

# Token kinds of a name (tokenize NAME).
NAME_KINDS: frozenset[str] = frozenset({"keyword", "identifier"})

# Every token kind the frontend produces.
TOKEN_KINDS: frozenset[str] = frozenset({
    "keyword", "identifier", "number", "string", "fstring_start", "fstring_middle", "fstring_end", "tstring_start",
    "tstring_middle", "tstring_end", "punctuator", "operator", "comment", "newline", "nl", "indent", "dedent",
    "whitespace", "continuation", "unknown",
})

# Opening brackets.
OPENING_BRACKETS: frozenset[str] = frozenset({"(", "[", "{"})

# Closing brackets: a line starting with one continues the statement above it.
CLOSING_BRACKETS: frozenset[str] = frozenset({")", "]", "}"})

# Keywords that start a compound statement (its block colon is not an annotation).
COMPOUND_KEYWORDS: frozenset[str] = frozenset({"if", "elif", "else", "while", "for", "try", "except", "finally", "with", "def", "class", "async"})

# A physical line break, as `SourceFile` splits lines and `ast` counts them.
EOL_PATTERN: re.Pattern[str] = re.compile(r"\r\n|\r|\n")

# Prefix and quote (delimiter) of a string literal.
STRING_PREFIX_PATTERN: re.Pattern[str] = re.compile(r"(?i)([a-z]*)('''|\"\"\"|'|\")")

# ---------------------------------------------------------------------------
# Syntax tree
# ---------------------------------------------------------------------------

# Kind of the node of a chunk that does not parse.
ERROR_KIND: str = "error"

# `ast` classes of function definitions.
FUNCTION_CLASSES: tuple[type, ...] = (ast.FunctionDef, ast.AsyncFunctionDef)

# `ast` classes of the function and class definitions: named statements with decorators, whose body is a new scope.
DEFINITION_CLASSES: tuple[type[ast.stmt], ...] = (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)

# Top-level statements that run the program, as PYGOOGLE-M1 reads them (with an expression statement that is a call or
# an `await`): a module holding one is a script (`fix_shebang` keeps its `#!` line, `wrap_main_guard` guards them).
RUNNING_STATEMENTS: tuple[type[ast.stmt], ...] = (ast.For, ast.AsyncFor, ast.While, ast.With, ast.AsyncWith)

# ---------------------------------------------------------------------------
# Code: names, imports and classes
# ---------------------------------------------------------------------------

# Module of the `__future__` imports: always the first group (Python requires them before any other statement).
FUTURE_MODULE: str = "__future__"

# Names a dunder assignment of PEP 8 Module Level Dunder Names may take.
DUNDER_PATTERN: re.Pattern[str] = re.compile(r"__\w+__")

# CapWords type variable names, optionally private, with the optional variance suffix of PEP 8.
TYPE_VAR_PATTERN: re.Pattern[str] = re.compile(r"_?[A-Z][A-Za-z0-9]*(?:_co|_contra)?")

# Ordering methods among the rich comparisons (PEP 8 Programming Recommendations); `add_total_ordering` needs exactly
# one of them, with `__eq__`.
ORDERING_METHODS: frozenset[str] = frozenset({"__lt__", "__le__", "__gt__", "__ge__"})

# ---------------------------------------------------------------------------
# Docstrings (plan 23, section 5.2)
# ---------------------------------------------------------------------------

# Categories of function definitions.
FUNCTION_SCOPES: frozenset[str] = frozenset({"function", "nested_function", "method", "init", "magic"})

# Categories of class definitions.
CLASS_SCOPES: frozenset[str] = frozenset({"class", "nested_class"})

# Categories of files.
FILE_SCOPES: frozenset[str] = frozenset({"module", "package"})

# Words describing a category in messages (`{category}`).
CATEGORY_WORDS: Mapping[str, str] = MappingProxyType({
    "module": "module", "package": "package", "class": "class", "nested_class": "nested class", "function": "function",
    "nested_function": "nested function", "method": "method", "init": "__init__", "magic": "magic method",
})

# Decorators of an `@overload` signature (no body to document).
OVERLOAD_DECORATORS: frozenset[str] = frozenset({"overload", "typing.overload", "typing_extensions.overload"})

# Decorators of a property (documented like an attribute, Google 3.8.3; not in the imperative mood, pydocstyle D401).
PROPERTY_DECORATORS: frozenset[str] = frozenset({"property", "functools.cached_property", "cached_property", "abc.abstractproperty"})

# String prefix letters before the opening quotes of a docstring.
PREFIX_PATTERN: re.Pattern[str] = re.compile(r"[rRuUbBfFtT]*")

# An item of `Args:` or `Attributes:`: `name: text`, `*args: text`, `name (type): text`, `name:` alone.
NAMED_ITEM_PATTERN: re.Pattern[str] = re.compile(r"(\*{0,2}[^\W\d]\w*)[ \t]*(\([^)]*\)(?:\))*)?[ \t]*:(?:[ \t]+\S.*)?")

# Endings of a summary line: a Google summary ends with one, and a blank line is inserted only after a summary line
# ending with one (a summary that ends elsewhere wraps).
SUMMARY_ENDINGS: tuple[str, ...] = (".", "?", "!")

# Mood of a summary in the imperative (`Return the path.`).
MOOD_IMPERATIVE: str = "imperative"

# Mood of a summary in the descriptive third person (`Returns the path.`).
MOOD_DESCRIPTIVE: str = "descriptive"

# ---------------------------------------------------------------------------
# Fixers and proofs (plan 28)
# ---------------------------------------------------------------------------

# Any run of whitespace, removed from comments before they are compared (safe-fix verifier, `fix_comment`).
WHITESPACE_PATTERN: re.Pattern[str] = re.compile(r"\s+")

# Name of the proof of the fixers that change docstrings only (`Fixer.proofs`).
CODE_DUMP_PROOF: str = "code_dump"

# Name of the proof of the fixers that change comments only (`Fixer.proofs`).
COMMENTS_ONLY_PROOF: str = "comments_only"

# Name of the proof of the fixers that replace one node by an expected one (`Fixer.proofs`).
EXPECTED_TREE_PROOF: str = "expected_tree"

# Roles of the occurrences that bind a name (the others are uses, declarations and keyword arguments).
BINDING_ROLES: frozenset[str] = frozenset({"store", "arg", "def", "except", "alias", "import", "match"})

# Parameter key a fixer adds to the parameters of a `python:quotes` check when the project targets Python 3.12 or
# later (plan 28, P-05): strings of the quote of an f-string may then be written inside its replacement fields.
NESTED_QUOTES_KEY: str = "nested_quotes"
