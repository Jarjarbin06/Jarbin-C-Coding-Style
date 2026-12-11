"""
    Constants of the Python addon shared by several of its modules. The module imports nothing from the addon, so the
    manifest (`jccs_python.addon`) stays cheap to import (ADD-07) and every other module may import it without a cycle.
"""
import ast
import re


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
# Tokens
# ---------------------------------------------------------------------------

# Flag of the string tokens of a docstring (first statement of a module, class or function).
FLAG_DOCSTRING: str = "docstring"

# Token kinds that carry no meaning.
TRIVIA_KINDS: frozenset[str] = frozenset({"whitespace", "comment", "nl", "continuation"})

# Kinds of the tokens a node never starts or ends on, and that carry no meaning for the positions of the checks
# (layout and markers).
LAYOUT_KINDS: frozenset[str] = TRIVIA_KINDS | {"newline", "indent", "dedent"}

# Token kinds of a line break (pycodestyle NEWLINE): they end a logical line.
LINE_BREAK_KINDS: frozenset[str] = frozenset({"newline", "nl"})

# Token kinds of the literal parts of an f-string or a t-string: they own every character up to the next token.
FSTRING_MIDDLE_KINDS: frozenset[str] = frozenset({"fstring_middle", "tstring_middle"})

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
