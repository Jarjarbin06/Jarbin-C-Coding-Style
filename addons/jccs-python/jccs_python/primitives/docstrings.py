"""
    Primitives of the Python addon: docstrings family (plan 23, section 5.2).

    `python:docstrings` checks the docstrings of modules, packages, classes and functions. One `aspect` per check
    maps one rule file to one statement of its guide; `style` chooses the guide that reads the docstring (`pep8`: only
    presence and closing quotes; `pep257`: summary, blank lines, quotes and indentation, with the semantics of the
    pydocstyle checks the `PYPEP257-D<nnn>` rules alias; `google`: the summary line and the `Args:`, `Returns:`,
    `Yields:`, `Raises:` and `Attributes:` sections). Docstrings are read from the tree (`docstring` nodes and their
    string value) and from the source text (quotes, indentation, blank lines).
"""
import re
from collections.abc import Iterator, Mapping, Sequence
from dataclasses import dataclass
from fnmatch import fnmatchcase
from pathlib import PurePosixPath
from types import MappingProxyType
from typing import Any

from jccs_api.primitives import ArgumentSpec, ArgumentType, CheckRun, Finding, Layer, Primitive, project_view
from jccs_python.constants import ADDON_NAME, DEFAULT_TEST_FILES, PACKAGE_STEM, TEST_FILES_KEY
from jccs_python.frontend import PythonUnit, unit_memo
from jccs_python.tree import PythonNode


__all__ = [
    "ASPECTS",
    "PRIMITIVES",
    "Definition",
    "Docstrings",
    "Section",
    "definitions",
    "docstring_body",
    "documented_parameters",
    "is_test_file",
    "mood_of",
    "parse_sections",
    "third_person",
]


# Aspects of `python:docstrings` (plan 23, section 5.2): one statement of a guide each.
ASPECTS: tuple[str, ...] = (
    "present", "comment_after_def", "closing_quotes", "one_line", "blank_before", "blank_after", "summary_blank", "indentation",
    "triple_double", "raw_backslash", "summary_period", "summary_mood", "mood_consistency", "not_signature", "summary_line",
    "args_section", "returns_section", "yields_section", "raises_section", "attributes_section", "section_format",
)

# Guides that read docstrings differently.
STYLES: tuple[str, ...] = ("pep8", "pep257", "google")

# Categories of documented items (`scope`): a module, a package (`__init__`), a module-level class, a class inside a
# class or a function, a module-level function, a function inside a function, a method, `__init__`, a magic method.
SCOPES: tuple[str, ...] = ("module", "package", "class", "nested_class", "function", "nested_function", "method", "init", "magic")

# Categories of function definitions.
FUNCTION_SCOPES: frozenset[str] = frozenset({"function", "nested_function", "method", "init", "magic"})

# Categories of class definitions.
CLASS_SCOPES: frozenset[str] = frozenset({"class", "nested_class"})

# Categories of files.
FILE_SCOPES: frozenset[str] = frozenset({"module", "package"})

# Key of the documentable items of a unit in its memo (`unit_memo`).
DEFINITIONS_MEMO: str = "docstrings.definitions"

# Default section indents of Google docstrings: items 2 or 4 spaces deeper than their header.
DEFAULT_SECTION_INDENT: tuple[int, ...] = (2, 4)

# Values of `direction`, for the `indentation` aspect: under-indented lines, over-indented lines, or both.
DIRECTIONS: tuple[str, ...] = ("both", "under", "over")

# Words describing a category in messages (`{category}`).
CATEGORY_WORDS: Mapping[str, str] = MappingProxyType({
    "module": "module", "package": "package", "class": "class", "nested_class": "nested class", "function": "function",
    "nested_function": "nested function", "method": "method", "init": "__init__", "magic": "magic method",
})

# Name of the constructor.
INIT_NAME: str = "__init__"

# Dunder methods pydocstyle does not count as magic (they take variable arguments and are checked as methods).
VARIADIC_MAGIC: frozenset[str] = frozenset({"__init__", "__call__", "__new__"})

# Decorators of an `@overload` signature (no body to document).
OVERLOAD_DECORATORS: frozenset[str] = frozenset({"overload", "typing.overload", "typing_extensions.overload"})

# Decorators of an explicit override (Google 3.8.3.1: no docstring needed).
OVERRIDE_DECORATORS: frozenset[str] = frozenset({"override", "typing.override", "typing_extensions.override"})

# Decorators of a property (documented like an attribute, Google 3.8.3; not in the imperative mood, pydocstyle D401).
PROPERTY_DECORATORS: frozenset[str] = frozenset({"property", "functools.cached_property", "cached_property", "abc.abstractproperty"})

# Decorators of a static method (no `self` or `cls` to skip in `Args:`).
STATIC_DECORATORS: frozenset[str] = frozenset({"staticmethod"})

# String prefix letters before the opening quotes of a docstring.
PREFIX_PATTERN: re.Pattern[str] = re.compile(r"[rRuUbBfFtT]*")

# Accepted opening of a docstring for pydocstyle D300: triple double quotes and a character that is not a quote.
TRIPLE_DOUBLE_PATTERN: re.Pattern[str] = re.compile(r'[uU]?[rR]?"""[^"]')

# Accepted opening for pydocstyle D300 when the docstring holds `"""`.
TRIPLE_SINGLE_PATTERN: re.Pattern[str] = re.compile(r"[uU]?[rR]?'''[^']")

# Quotes that open a docstring, for messages.
QUOTES_PATTERN: re.Pattern[str] = re.compile(r"""[uU]?[rR]?("+|'+)""")

# A backslash that is not a line continuation nor the start of a `\u` or `\N` escape (pydocstyle D301).
BACKSLASH_PATTERN: re.Pattern[str] = re.compile(r"\\[^\nuN]")

# What may follow one blank line after a function docstring (pydocstyle D202): an inner class, function or decorator.
INNER_DEFINITION_PATTERN: re.Pattern[str] = re.compile(r"\s+(?:(?:class|def|async\s+def)\s|@)")

# Characters stripped around the first word of a summary.
WORD_STRIP: str = "\"'`*_([{<>}]).,:;!?"

# Endings of a Google summary line.
SUMMARY_ENDINGS: tuple[str, ...] = (".", "?", "!")

# Headers of the Google sections (plan 23, section 5.2).
SECTION_NAMES: tuple[str, ...] = ("Args", "Returns", "Yields", "Raises", "Attributes")

# Sections whose items are named (`name: text`, `name (type): text`).
NAMED_SECTIONS: frozenset[str] = frozenset({"Args", "Attributes"})

# Sections whose text may start on the header line (`Returns: The value.`).
INLINE_SECTIONS: frozenset[str] = frozenset({"Returns", "Yields"})

# A section header: its name, its colon, and the text after it.
SECTION_PATTERN: re.Pattern[str] = re.compile(r"(Args|Returns|Yields|Raises|Attributes)[ \t]*(:?)[ \t]*(.*)")

# An item of `Args:` or `Attributes:`: `name: text`, `*args: text`, `name (type): text`, `name:` alone.
NAMED_ITEM_PATTERN: re.Pattern[str] = re.compile(r"(\*{0,2}[^\W\d]\w*)[ \t]*(\([^)]*\)(?:\))*)?[ \t]*:(?:[ \t]+\S.*)?")

# An item of `Raises:`: an exception name, possibly dotted, then a colon.
RAISES_ITEM_PATTERN: re.Pattern[str] = re.compile(r"([^\W\d][\w.]*)[ \t]*:(?:[ \t]+\S.*)?")

# Exception raised by abstract code, not part of the interface (no `Raises:` needed).
NOT_IMPLEMENTED: frozenset[str] = frozenset({"NotImplementedError", "NotImplemented"})

# First words of a summary that already say what is returned or yielded (Google 3.8.3).
RETURN_WORDS: tuple[str, ...] = ("return", "returns", "yield", "yields")

# Node kinds that start a new scope: their returns, yields and raises are not those of the enclosing function.
SCOPE_KINDS: frozenset[str] = frozenset({"function_definition", "lambda", "class_definition"})

# Node kinds of a yield expression.
YIELD_KINDS: frozenset[str] = frozenset({"yield", "yield_from"})

# Node kinds of a class attribute assignment.
ASSIGN_KINDS: frozenset[str] = frozenset({"assign", "ann_assign"})

# Base verbs of summaries in the imperative mood (PEP 257 One-line Docstrings; Google 3.8.3 mood consistency).
IMPERATIVE_VERBS: frozenset[str] = frozenset({
    "accept", "access", "activate", "add", "adjust", "allocate", "allow", "analyse", "analyze", "append", "apply", "ask",
    "assert", "assign", "attach", "authenticate", "build", "cache", "calculate", "call", "cancel", "capture", "change",
    "check", "choose", "clean", "clear", "close", "collect", "combine", "compare", "compile", "complete", "compute",
    "configure", "confirm", "connect", "consume", "contain", "convert", "copy", "count", "create", "decode", "decorate",
    "define", "delete", "deliver", "describe", "deserialize", "destroy", "detect", "determine", "disable", "display",
    "do", "download", "draw", "drop", "dump", "emit", "enable", "encode", "end", "ensure", "enter", "escape",
    "evaluate", "execute", "exit", "expand", "export", "extend", "extract", "fail", "fetch", "fill", "filter", "find",
    "finish", "fix", "flush", "format", "generate", "get", "give", "group", "guess", "handle", "hash", "hold", "ignore",
    "implement", "import", "include", "increment", "index", "initialise", "initialize", "insert", "inspect", "install",
    "invoke", "iterate", "join", "keep", "kill", "launch", "list", "load", "locate", "lock", "log", "look", "make",
    "map", "mark", "match", "measure", "merge", "move", "normalise", "normalize", "notify", "open", "order", "output",
    "override", "pack", "parse", "pass", "patch", "perform", "pick", "place", "plot", "poll", "pop", "post", "prepare",
    "print", "process", "produce", "provide", "publish", "pull", "push", "put", "query", "raise", "read", "receive",
    "record", "reduce", "refresh", "register", "reject", "release", "reload", "remove", "rename", "render", "repeat",
    "replace", "report", "represent", "request", "reset", "resolve", "restore", "retrieve", "retry", "return", "reverse",
    "run", "save", "scan", "schedule", "search", "select", "send", "serialize", "serve", "set", "setup", "show", "shut",
    "skip", "sort", "split", "start", "stop", "store", "strip", "submit", "swap", "switch", "sync", "take", "tell",
    "terminate", "test", "throw", "toggle", "track", "transform", "translate", "trigger", "truncate", "try", "turn",
    "unlock", "unpack", "unregister", "update", "upload", "use", "validate", "verify", "visit", "wait", "walk", "warn",
    "watch", "wrap", "write", "yield",
})

# First words that are never the verb of a summary (`This function ...`), so the mood is not judged on them.
NON_VERB_WORDS: frozenset[str] = frozenset({"a", "an", "the", "this", "these", "that", "it", "function", "method", "helper", "wrapper",
                                            "constructor"})

# Mood of a summary in the imperative (`Return the path.`).
MOOD_IMPERATIVE: str = "imperative"

# Mood of a summary in the descriptive third person (`Returns the path.`).
MOOD_DESCRIPTIVE: str = "descriptive"

# Endings of verbs whose third person takes `es` (`fix` -> `fixes`, `push` -> `pushes`, `do` -> `does`).
ES_ENDINGS: tuple[str, ...] = ("s", "sh", "ch", "x", "z", "o")

# Vowels, which keep the `y` of a verb in its third person (`play` -> `plays`, `apply` -> `applies`).
VOWELS: str = "aeiou"

# Prefix of test functions, whose docstrings pydocstyle does not judge on the mood.
TEST_PREFIX: str = "test"


@dataclass(frozen=True, slots=True)
class Definition:
    """
        One documentable item of a file: a module, a class or a function, with its docstring.
        (dataclass)

        Attributes
        ----------
        node : PythonNode
            The `file`, `class_definition` or `function_definition` node.
        category : str
            One of SCOPES.
        name : str
            Name of the item (the path for a module).
        public : bool
            Whether the item is public (pydocstyle's model: `__all__`, leading underscores, enclosing class).
        decorators : tuple[str, ...]
            Decorator texts, without `@`.
        docstring : PythonNode | None
            The `docstring` node, or None.
        raw : str
            Source text of the docstring, prefix and quotes included ("" without docstring).
        value : str
            Value of the docstring ("" without docstring).
    """

    node: PythonNode
    category: str
    name: str
    public: bool
    decorators: tuple[str, ...]
    docstring: PythonNode | None
    raw: str
    value: str


@dataclass(frozen=True, slots=True)
class Section:
    """
        One section of a Google docstring.
        (dataclass)

        Attributes
        ----------
        name : str
            Header (`Args`, `Returns`, ...).
        line : int
            Index of the header among the lines of the docstring value.
        items : tuple[str, ...]
            Names of the items (`Args`, `Attributes`, `Raises`), stars kept (`*args`).
        problems : tuple[tuple[int, str], ...]
            Format problems: index of the line, and what is wrong.
    """

    name: str
    line: int
    items: tuple[str, ...]
    problems: tuple[tuple[int, str], ...]


def is_test_file(path: str, patterns: Sequence[str]) -> bool:
    """
        Whether a file is a test module (`[addon:python] test_files`): a glob matches the path or one of its suffixes
        (`test_*.py` matches `pkg/test_a.py`, `tests/**` matches `pkg/tests/a.py`).

        Parameters
        ----------
        path : str
            Relative POSIX path.
        patterns : Sequence[str]
            Globs.

        Returns
        ----------
        bool
            True for a test module.
    """
    parts: tuple[str, ...] = PurePosixPath(path).parts
    suffixes: list[str] = ["/".join(parts[index:]) for index in range(len(parts))]
    return any(fnmatchcase(suffix, pattern) for pattern in patterns for suffix in suffixes)


def _private_name(name: str) -> bool:
    """
        Whether a name is private: a leading underscore, unless it is a dunder name.

        Parameters
        ----------
        name : str
            The name.

        Returns
        ----------
        bool
            True for `_name`, False for `name` and `__name__`.
    """
    return name.startswith("_") and not (name.startswith("__") and name.endswith("__"))


def _module_public(path: str) -> bool:
    """
        Whether a module is public (pydocstyle): its name and the folders above it are not private.

        Parameters
        ----------
        path : str
            Relative POSIX path.

        Returns
        ----------
        bool
            True for a public module.
    """
    item: PurePosixPath = PurePosixPath(path)
    return not _private_name(item.stem) and not any(_private_name(part) for part in item.parent.parts)


def _dunder_all(root: PythonNode) -> frozenset[str] | None:
    """
        Names of a literal `__all__` list or tuple at the top of a module.

        Parameters
        ----------
        root : PythonNode
            The `file` node.

        Returns
        ----------
        frozenset[str] | None
            The names, or None when the module has no literal `__all__`.
    """
    for statement in root.children:
        if statement.kind != "assign" or len(statement.children) < 2:
            continue
        targets: list[PythonNode] = statement.children[:-1]
        if not any(target.kind == "identifier" and target.fields.get("name") == "__all__" for target in targets):
            continue
        value: PythonNode = statement.children[-1]
        if value.kind in ("list", "tuple") and all(child.kind == "string" for child in value.children):
            return frozenset(str(child.fields.get("value")) for child in value.children)
        return None
    return None


def _decorator_names(node: PythonNode) -> tuple[str, ...]:
    """
        Decorators of a definition, without their call arguments (`app.route("/")` -> `app.route`).

        Parameters
        ----------
        node : PythonNode
            A class or function definition.

        Returns
        ----------
        tuple[str, ...]
            The names.
    """
    return tuple(re.sub(r"\s+", "", str(text)).split("(", 1)[0] for text in node.fields.get("decorators", ()) or ())


def _docstring_of(node: PythonNode) -> PythonNode | None:
    """
        Docstring node of a module, class or function.

        Parameters
        ----------
        node : PythonNode
            The definition.

        Returns
        ----------
        PythonNode | None
            The `docstring` child, or None.
    """
    for child in node.children:
        if child.kind == "docstring":
            return child
    return None


def _function_category(node: PythonNode) -> str:
    """
        Category of a function definition.

        Parameters
        ----------
        node : PythonNode
            The `function_definition` node.

        Returns
        ----------
        str
            `function`, `nested_function`, `method`, `init` or `magic`.
    """
    name: str = str(node.fields.get("name", ""))
    scope: str = str(node.fields.get("scope", "module"))
    if scope == "module":
        return "function"
    if scope == "function":
        return "nested_function"
    if name == INIT_NAME:
        return "init"
    if name.startswith("__") and name.endswith("__") and name not in VARIADIC_MAGIC:
        return "magic"
    return "method"


def _enclosing(node: PythonNode) -> PythonNode | None:
    """
        Nearest class or function definition around a definition.

        Parameters
        ----------
        node : PythonNode
            The definition.

        Returns
        ----------
        PythonNode | None
            The enclosing definition, or None at module level.
    """
    return node.nearest("class_definition", "function_definition")


def _class_public(node: PythonNode, exported: frozenset[str] | None) -> bool:
    """
        Whether a class is public (pydocstyle): a module-level class through `__all__` or its name; a nested class when
        its name is public and its enclosing class is public.

        Parameters
        ----------
        node : PythonNode
            The `class_definition` node.
        exported : frozenset[str] | None
            Names of `__all__`, or None.

        Returns
        ----------
        bool
            True for a public class.
    """
    name: str = str(node.fields.get("name", ""))
    outer: PythonNode | None = _enclosing(node)
    if outer is None:
        return name in exported if exported is not None else not name.startswith("_")
    return outer.kind == "class_definition" and not name.startswith("_") and _class_public(outer, exported)


def _function_public(node: PythonNode, category: str, decorators: Sequence[str], exported: frozenset[str] | None) -> bool:
    """
        Whether a function is public (pydocstyle): a module-level function through `__all__` or its name; a method when
        its class is public, it is not a property setter or deleter, and its name is public, magic or `__init__`.

        Parameters
        ----------
        node : PythonNode
            The `function_definition` node.
        category : str
            Its category.
        decorators : Sequence[str]
            Its decorator names.
        exported : frozenset[str] | None
            Names of `__all__`, or None.

        Returns
        ----------
        bool
            True for a public function or method.
    """
    name: str = str(node.fields.get("name", ""))
    if category == "function":
        return name in exported if exported is not None else not name.startswith("_")
    if category == "nested_function":
        return False
    outer: PythonNode | None = _enclosing(node)
    if outer is None or outer.kind != "class_definition" or not _class_public(outer, exported):
        return False
    if any(decorator.startswith(f"{name}.") for decorator in decorators):
        return False
    return not name.startswith("_") or category in ("magic", "init")


def _raw_of(text: str, docstring: PythonNode) -> str:
    """
        Source text of a docstring, from its first to its last token.

        Parameters
        ----------
        text : str
            Text of the file.
        docstring : PythonNode
            The `docstring` node.

        Returns
        ----------
        str
            The text, prefix and quotes included.
    """
    if docstring.first is None or docstring.last is None:
        return ""
    return text[docstring.first.offset:docstring.last.end_offset]


def _value_of(docstring: PythonNode) -> str:
    """
        Value of a docstring.

        Parameters
        ----------
        docstring : PythonNode
            The `docstring` node.

        Returns
        ----------
        str
            The string value ("" when it cannot be read).
    """
    for child in docstring.children:
        if child.kind == "string" and isinstance(child.fields.get("value"), str):
            return child.fields["value"]
    return ""


def definitions(unit: PythonUnit) -> tuple[Definition, ...]:
    """
        Every documentable item of a unit: the module, then its classes and functions in source order. Items inside a
        chunk that did not parse are not in the tree, so they are not given. Built once per unit and shared by every
        docstring check (`unit_memo`, plan 26, SPEED-01).

        Parameters
        ----------
        unit : PythonUnit
            The unit.

        Returns
        ----------
        tuple[Definition, ...]
            The items.
    """
    return unit_memo(unit, DEFINITIONS_MEMO, lambda: tuple(_build_definitions(unit)))


def _build_definitions(unit: PythonUnit) -> Iterator[Definition]:
    """
        Every documentable item of a unit, computed (see `definitions`).

        Parameters
        ----------
        unit : PythonUnit
            The unit.

        Returns
        ----------
        Iterator[Definition]
            The items.
    """
    text: str = unit.source.text
    root: PythonNode = unit.tree
    path: str = unit.source.path
    exported: frozenset[str] | None = _dunder_all(root)
    package: bool = PurePosixPath(path).stem == PACKAGE_STEM
    module_doc: PythonNode | None = _docstring_of(root)
    yield Definition(root, "package" if package else "module", path, _module_public(path), (), module_doc,
                     _raw_of(text, module_doc) if module_doc else "", _value_of(module_doc) if module_doc else "")
    for node in root.descendants("class_definition", "function_definition"):
        if node.first is None:
            continue
        decorators: tuple[str, ...] = _decorator_names(node)
        if node.kind == "class_definition":
            category: str = "class" if _enclosing(node) is None else "nested_class"
            public: bool = _class_public(node, exported)
        else:
            category = _function_category(node)
            public = _function_public(node, category, decorators, exported)
        docstring: PythonNode | None = _docstring_of(node)
        yield Definition(node, category, str(node.fields.get("name", "")), public, decorators, docstring,
                         _raw_of(text, docstring) if docstring else "", _value_of(docstring) if docstring else "")


def docstring_body(raw: str) -> str:
    """
        Text of a docstring between its quotes, as written in the source (escapes not decoded).

        Parameters
        ----------
        raw : str
            Source text of the docstring.

        Returns
        ----------
        str
            The text inside the quotes.
    """
    prefix: re.Match[str] | None = PREFIX_PATTERN.match(raw)
    rest: str = raw[prefix.end() if prefix else 0:]
    for quotes in ('"""', "'''", '"', "'"):
        if rest.startswith(quotes) and rest.endswith(quotes) and len(rest) >= 2 * len(quotes):
            return rest[len(quotes):len(rest) - len(quotes)]
    return rest


def _blank(line: str) -> bool:
    """
        Whether a line holds only whitespace.

        Parameters
        ----------
        line : str
            The line.

        Returns
        ----------
        bool
            True for a blank line.
    """
    return not line.strip()


def _summary(value: str) -> str:
    """
        Summary line of a docstring: the first line of its stripped value (pydocstyle).

        Parameters
        ----------
        value : str
            Docstring value.

        Returns
        ----------
        str
            The summary ("" for an empty docstring).
    """
    return value.strip().split("\n")[0]


def _first_word(value: str) -> str:
    """
        First word of a summary, without surrounding punctuation.

        Parameters
        ----------
        value : str
            Docstring value.

        Returns
        ----------
        str
            The word ("" for an empty docstring).
    """
    words: list[str] = value.strip().split()
    return words[0].strip(WORD_STRIP) if words else ""


def _verb_base(word: str) -> str | None:
    """
        Base verb of a third-person form (`Returns` -> `return`, `Applies` -> `apply`, `Fixes` -> `fix`).

        Parameters
        ----------
        word : str
            A word.

        Returns
        ----------
        str | None
            The imperative form, or None when the word is not the third person of a known verb.
    """
    lower: str = word.lower()
    if lower in IMPERATIVE_VERBS or not lower.endswith("s") or lower.endswith("ss"):
        return None
    candidates: list[str] = [lower[:-1]]
    if lower.endswith("ies"):
        candidates.insert(0, lower[:-3] + "y")
    if lower.endswith("es"):
        candidates.append(lower[:-2])
    for candidate in candidates:
        if candidate in IMPERATIVE_VERBS:
            return candidate
    return None


def mood_of(value: str) -> tuple[str | None, str]:
    """
        Mood of the summary of a docstring, from its first word and a list of verbs (heuristic).

        Parameters
        ----------
        value : str
            Docstring value.

        Returns
        ----------
        tuple[str | None, str]
            MOOD_IMPERATIVE, MOOD_DESCRIPTIVE or None (not a known verb), and the imperative form of the verb.
    """
    word: str = _first_word(value)
    lower: str = word.lower()
    if not lower or lower in NON_VERB_WORDS:
        return None, ""
    if lower in IMPERATIVE_VERBS:
        return MOOD_IMPERATIVE, lower
    base: str | None = _verb_base(word)
    if base is not None:
        return MOOD_DESCRIPTIVE, base
    return None, ""


def third_person(base: str) -> str:
    """
        Third person of a verb of the imperative list (`return` -> `returns`, `apply` -> `applies`, `fix` -> `fixes`).

        Parameters
        ----------
        base : str
            The verb, in lower case.

        Returns
        ----------
        str
            The descriptive form, in lower case.
    """
    if base.endswith("y") and len(base) > 1 and base[-2] not in VOWELS:
        return base[:-1] + "ies"
    if base.endswith(ES_ENDINGS):
        return base + "es"
    return base + "s"


def _value_lines(value: str) -> list[str]:
    """
        Lines of a docstring value, the first stripped and the others without their common indentation (the indices
        stay the physical line offsets from the opening quotes).

        Parameters
        ----------
        value : str
            Docstring value.

        Returns
        ----------
        list[str]
            The lines.
    """
    lines: list[str] = value.expandtabs().split("\n")
    margins: list[int] = [len(line) - len(line.lstrip()) for line in lines[1:] if line.strip()]
    margin: int = min(margins) if margins else 0
    return [lines[0].strip(), *(line[margin:].rstrip() for line in lines[1:])]


def _indent(line: str) -> int:
    """
        Indentation width of a line.

        Parameters
        ----------
        line : str
            The line.

        Returns
        ----------
        int
            Leading spaces.
    """
    return len(line) - len(line.lstrip())


def parse_sections(value: str, allowed_indents: Sequence[int] = DEFAULT_SECTION_INDENT) -> list[Section]:
    """
        Google sections of a docstring (plan 23, section 5.2): a header line (`Args:`), then items indented deeper.
        A header without its colon is a section with a problem when indented lines follow it.

        Parameters
        ----------
        value : str
            Docstring value.
        allowed_indents : Sequence[int]
            Accepted indents of the items relative to their header.

        Returns
        ----------
        list[Section]
            The sections, in order.
    """
    lines: list[str] = _value_lines(value)
    sections: list[Section] = []
    index: int = 1
    while index < len(lines):
        line: str = lines[index]
        match: re.Match[str] | None = SECTION_PATTERN.fullmatch(line.strip())
        if not match:
            index += 1
            continue
        name, colon, inline = match.group(1), match.group(2), match.group(3)
        header_indent: int = _indent(line)
        end: int = index + 1
        while end < len(lines) and (_blank(lines[end]) or _indent(lines[end]) > header_indent):
            end += 1
        body: list[tuple[int, str]] = [(position, lines[position]) for position in range(index + 1, end) if not _blank(lines[position])]
        if not colon:
            if inline or not body:
                index += 1
                continue
            problems: list[tuple[int, str]] = [(index, f"header '{name}' must end with a colon")]
        else:
            problems = []
        if inline and name not in INLINE_SECTIONS:
            problems.append((index, f"'{name}:' must be alone on its line, with its items below it"))
        if not body and not inline:
            problems.append((index, f"'{name}:' has no content"))
        items: list[str] = []
        if body:
            item_indent: int = _indent(body[0][1])
            if item_indent - header_indent not in allowed_indents:
                problems.append((body[0][0], f"'{name}:' content is indented {item_indent - header_indent} spaces under its header "
                                             f"(expected {' or '.join(str(size) for size in allowed_indents)})"))
            for position, text in body:
                indent: int = _indent(text)
                if indent < item_indent:
                    problems.append((position, f"'{name}:' line is indented less than the first item"))
                    continue
                if indent > item_indent or name in INLINE_SECTIONS:
                    continue
                pattern: re.Pattern[str] = NAMED_ITEM_PATTERN if name in NAMED_SECTIONS else RAISES_ITEM_PATTERN
                item: re.Match[str] | None = pattern.fullmatch(text.strip())
                if item is None:
                    expected: str = "'name: description'" if name in NAMED_SECTIONS else "'ExceptionName: description'"
                    problems.append((position, f"'{name}:' item '{text.strip()}' is not written {expected}"))
                else:
                    items.append(item.group(1))
        sections.append(Section(name, index, tuple(items), tuple(problems)))
        index = end
    return sections


def _item_indent(value: str, allowed_indents: Sequence[int]) -> int | None:
    """
        Indent of the first section items of a docstring relative to their header.

        Parameters
        ----------
        value : str
            Docstring value.
        allowed_indents : Sequence[int]
            Accepted indents.

        Returns
        ----------
        int | None
            The indent, or None without a section holding items.
    """
    lines: list[str] = _value_lines(value)
    for section in parse_sections(value, allowed_indents):
        for position in range(section.line + 1, len(lines)):
            if not _blank(lines[position]):
                delta: int = _indent(lines[position]) - _indent(lines[section.line])
                return delta if delta > 0 else None
    return None


def _own_nodes(node: PythonNode) -> Iterator[PythonNode]:
    """
        Nodes of the body of a function that belong to it: nested functions, lambdas and classes are not entered.

        Parameters
        ----------
        node : PythonNode
            The `function_definition` node.

        Returns
        ----------
        Iterator[PythonNode]
            The nodes, depth first.
    """
    stack: list[PythonNode] = list(reversed(node.children))
    while stack:
        current: PythonNode = stack.pop()
        yield current
        if current.kind not in SCOPE_KINDS:
            stack.extend(reversed(current.children))


def _returns_value(node: PythonNode) -> bool:
    """
        Whether a function returns a value other than None.

        Parameters
        ----------
        node : PythonNode
            The `function_definition` node.

        Returns
        ----------
        bool
            True when one of its own `return` statements has a value that is not the constant None.
    """
    for item in _own_nodes(node):
        if item.kind == "return" and item.children:
            value: PythonNode = item.children[0]
            if not (value.kind == "constant" and value.fields.get("value") is None):
                return True
    return False


def _is_generator(node: PythonNode) -> bool:
    """
        Whether a function is a generator (a `yield` in its own body).

        Parameters
        ----------
        node : PythonNode
            The `function_definition` node.

        Returns
        ----------
        bool
            True for a generator.
    """
    return any(item.kind in YIELD_KINDS for item in _own_nodes(node))


def _raised_names(node: PythonNode) -> list[str]:
    """
        Exceptions a function raises itself (`raise Name` or `raise Name(...)`), NotImplementedError excepted.

        Parameters
        ----------
        node : PythonNode
            The `function_definition` node.

        Returns
        ----------
        list[str]
            Exception names, in order, without repetition.
    """
    names: list[str] = []
    for item in _own_nodes(node):
        if item.kind != "raise" or not item.children:
            continue
        target: PythonNode = item.children[0]
        if target.kind == "call" and target.children:
            target = target.children[0]
        name: str = ""
        if target.kind == "identifier":
            name = str(target.fields.get("name", ""))
        elif target.kind == "attribute":
            name = str(target.fields.get("attr", ""))
        if name and name not in NOT_IMPLEMENTED and name not in names:
            names.append(name)
    return names


def documented_parameters(unit: PythonUnit, definition: Definition) -> list[tuple[str, bool]]:
    """
        Parameters a Google `Args:` section documents, with whether each one has a type annotation: every parameter
        of the function, `*args` and `**kwargs` with their stars, without the `self` or `cls` of a method.

        Parameters
        ----------
        unit : PythonUnit
            The unit.
        definition : Definition
            The function.

        Returns
        ----------
        list[tuple[str, bool]]
            (name, annotated) pairs, in order.
    """
    arguments: PythonNode | None = next((child for child in definition.node.children if child.kind == "arguments"), None)
    if arguments is None:
        return []
    found: list[tuple[str, bool]] = []
    for parameter in arguments.children:
        if parameter.kind != "parameter" or parameter.first is None:
            continue
        stars: str = ""
        index: int = parameter.first.index - 1
        while index >= 0 and unit.tokens[index].kind in ("whitespace", "nl", "continuation", "comment"):
            index -= 1
        if index >= 0 and unit.tokens[index].text in ("*", "**"):
            stars = unit.tokens[index].text
        found.append((stars + str(parameter.fields.get("name", "")), bool(parameter.children)))
    method: bool = definition.category in ("method", "init", "magic")
    if method and found and not found[0][0].startswith("*") and not any(decorator in STATIC_DECORATORS for decorator in definition.decorators):
        found = found[1:]
    return found


def _parameters(unit: PythonUnit, definition: Definition) -> list[str]:
    """
        Parameters a Google `Args:` section documents (see `documented_parameters`).

        Parameters
        ----------
        unit : PythonUnit
            The unit.
        definition : Definition
            The function.

        Returns
        ----------
        list[str]
            Parameter names, in order.
    """
    return [name for name, _ in documented_parameters(unit, definition)]


def _public_attributes(node: PythonNode) -> list[str]:
    """
        Public attributes of a class: names assigned in its body and `self.<name>` assigned in its `__init__`.

        Parameters
        ----------
        node : PythonNode
            The `class_definition` node.

        Returns
        ----------
        list[str]
            Attribute names, in order, without repetition.
    """
    names: list[str] = []
    for child in node.children:
        if child.kind in ASSIGN_KINDS and child.children:
            targets: list[PythonNode] = child.children[:-1] if child.kind == "assign" else child.children[:1]
            names.extend(str(target.fields.get("name", "")) for target in targets if target.kind == "identifier")
        elif child.kind == "function_definition" and child.fields.get("name") == INIT_NAME:
            for item in _own_nodes(child):
                if item.kind not in ASSIGN_KINDS or not item.children:
                    continue
                targets = item.children[:-1] if item.kind == "assign" else item.children[:1]
                for target in targets:
                    owner: PythonNode | None = target.children[0] if target.kind == "attribute" and target.children else None
                    if owner is not None and owner.kind == "identifier" and owner.fields.get("name") == "self":
                        names.append(str(target.fields.get("attr", "")))
    unique: list[str] = []
    for name in names:
        if name and not name.startswith("_") and name not in unique:
            unique.append(name)
    return unique


class Docstrings(Primitive):
    """
        Docstrings of modules, classes and functions, read by one guide (`style`); `aspect` chooses the statement.
        (Primitive)

        Attributes
        ----------
        kind : str
            `docstrings`.
        layer : Layer
            SYNTAX.
        languages : tuple[str, ...]
            `python` only.
        parameters : tuple[ArgumentSpec, ...]
            `aspect`, `style`, `scope`, `public_only`, `min_lines`, `skip_overrides`, `skip_test_files`,
            `max_summary`, `section_indent`, `direction`.
        data_keys : frozenset[str]
            `category` (kind of item), `detail` (what is wrong), `expected` (a suggestion).
        default_message : str
            Message when the check sets none.
    """

    kind = "docstrings"
    layer = Layer.SYNTAX
    languages = ("python",)
    parameters = (
        ArgumentSpec("aspect", ArgumentType.ENUM, required=True, choices=ASPECTS, description="What is checked."),
        ArgumentSpec("style", ArgumentType.ENUM, default="pep257", choices=STYLES, description="Guide that reads the docstrings."),
        ArgumentSpec("scope", ArgumentType.LIST, default=SCOPES, item_type=ArgumentType.ENUM, choices=SCOPES, description="Items checked."),
        ArgumentSpec("public_only", ArgumentType.BOOL, default=True, description="Presence: only public items need a docstring."),
        ArgumentSpec("min_lines", ArgumentType.INT, default=0, minimum=0,
                     description="Presence: items of at least this many lines need a docstring even when not public (0: off)."),
        ArgumentSpec("skip_overrides", ArgumentType.BOOL, default=False, description="Presence: methods decorated with @override need none."),
        ArgumentSpec("skip_test_files", ArgumentType.BOOL, default=False, description="Presence: test modules ([addon:python] test_files) need none."),
        ArgumentSpec("max_summary", ArgumentType.INT, default=0, minimum=0, description="Longest summary line, in characters (0: no limit)."),
        ArgumentSpec("section_indent", ArgumentType.LIST, default=DEFAULT_SECTION_INDENT, item_type=ArgumentType.INT, minimum=1,
                     description="Accepted indents of section items under their header."),
        ArgumentSpec("direction", ArgumentType.ENUM, default="both", choices=DIRECTIONS, description="Indentation: lines reported."),
    )
    data_keys = frozenset({"category", "detail", "expected"})
    default_message = "{code}: docstring of '{name}': {detail}"

    def run(self, run: CheckRun) -> Iterator[Finding]:
        """
            Check the docstrings of the files of the run.

            Parameters
            ----------
            run : CheckRun
                Project, files and parameters.

            Returns
            ----------
            Iterator[Finding]
                The findings, file by file.
        """
        view: Any = project_view(run)
        parameters: Mapping[str, Any] = run.parameters
        aspect: str = str(parameters["aspect"])
        settings: Mapping[str, Any] = view.settings(ADDON_NAME)
        test_files: tuple[str, ...] = tuple(settings.get(TEST_FILES_KEY, DEFAULT_TEST_FILES) or ())
        for source in run.files:
            unit: Any = view.unit(source.path)
            if not isinstance(unit, PythonUnit):
                continue
            if aspect == "mood_consistency":
                yield from self._mood_consistency(unit, parameters)
                continue
            for definition in definitions(unit):
                if definition.category not in parameters["scope"]:
                    continue
                yield from self._check(unit, definition, aspect, parameters, test_files)

    def _check(self, unit: PythonUnit, definition: Definition, aspect: str, parameters: Mapping[str, Any], test_files: Sequence[str]) -> Iterator[Finding]:
        """
            Check one item for one aspect.

            Parameters
            ----------
            unit : PythonUnit
                The unit.
            definition : Definition
                The item.
            aspect : str
                The aspect.
            parameters : Mapping[str, Any]
                Bound parameters.
            test_files : Sequence[str]
                Globs of the test modules.

            Returns
            ----------
            Iterator[Finding]
                The findings.
        """
        if aspect == "present":
            yield from self._present(unit, definition, parameters, test_files)
            return
        if aspect == "comment_after_def":
            yield from self._comment_after_def(unit, definition)
            return
        if definition.docstring is None:
            return
        handler: Any = getattr(self, f"_{aspect}")
        yield from handler(unit, definition, parameters)

    # ------------------------------------------------------------------
    # Findings
    # ------------------------------------------------------------------

    @staticmethod
    def _at_item(unit: PythonUnit, definition: Definition, detail: str, expected: str = "") -> Finding:
        """
            Finding on the item itself (its `def` or `class` keyword, line 1 for a module).

            Parameters
            ----------
            unit : PythonUnit
                The unit.
            definition : Definition
                The item.
            detail : str
                What is wrong.
            expected : str
                A suggestion.

            Returns
            ----------
            Finding
                The finding.
        """
        node: PythonNode = definition.node
        line, column = (1, 1) if definition.category in FILE_SCOPES else (node.line, node.column)
        if definition.category not in FILE_SCOPES and node.first is not None and node.first.text == "async":
            keyword: Any = next((token for token in unit.tokens[node.first.index + 1:] if token.text in ("def", "class")), None)
            if keyword is not None:
                line, column = keyword.line, keyword.column
        data: dict[str, str] = {"category": CATEGORY_WORDS[definition.category], "detail": detail, "expected": expected}
        return Finding(unit.source.path, line, column, name=definition.name, node_key=id(node), data=MappingProxyType(data))

    @staticmethod
    def _at_docstring(unit: PythonUnit, definition: Definition, detail: str, expected: str = "", offset: int = 0) -> Finding:
        """
            Finding on the docstring (its opening quotes, or a line of it).

            Parameters
            ----------
            unit : PythonUnit
                The unit.
            definition : Definition
                The item.
            detail : str
                What is wrong.
            expected : str
                A suggestion.
            offset : int
                Line of the docstring, counted from the opening quotes (0: the opening quotes).

            Returns
            ----------
            Finding
                The finding.
        """
        docstring: PythonNode | None = definition.docstring
        line: int = docstring.line if docstring is not None else 1
        column: int = docstring.column if docstring is not None else 1
        if offset > 0:
            line += offset
            physical: list[str] = unit.source.text.splitlines()
            column = _indent(physical[line - 1]) + 1 if line - 1 < len(physical) else 1
        data: dict[str, str] = {"category": CATEGORY_WORDS[definition.category], "detail": detail, "expected": expected}
        return Finding(unit.source.path, line, column, name=definition.name, node_key=id(definition.node), data=MappingProxyType(data))

    # ------------------------------------------------------------------
    # Presence
    # ------------------------------------------------------------------

    def _present(self, unit: PythonUnit, definition: Definition, parameters: Mapping[str, Any], test_files: Sequence[str]) -> Iterator[Finding]:
        """
            `present`: a docstring that is missing or blank (pydocstyle D1xx; PEP 8, Google 3.8).

            Parameters
            ----------
            unit : PythonUnit
                The unit.
            definition : Definition
                The item.
            parameters : Mapping[str, Any]
                `public_only`, `min_lines`, `skip_overrides`, `skip_test_files`.
            test_files : Sequence[str]
                Globs of the test modules.

            Returns
            ----------
            Iterator[Finding]
                At most one finding, on the item.
        """
        if definition.docstring is not None and not _blank(definition.value):
            return
        if any(decorator in OVERLOAD_DECORATORS for decorator in definition.decorators):
            return
        if parameters["skip_overrides"] and any(decorator in OVERRIDE_DECORATORS for decorator in definition.decorators):
            return
        if definition.category in FILE_SCOPES:
            if parameters["skip_test_files"] and is_test_file(unit.source.path, test_files):
                return
            if unit.tree.children and unit.tree.children[0].kind == "error":
                return
        node: PythonNode = definition.node
        size: int = node.end_line - node.line + 1 if definition.category not in FILE_SCOPES else 0
        long_enough: bool = parameters["min_lines"] > 0 and size >= parameters["min_lines"]
        if parameters["public_only"] and not definition.public and not long_enough:
            return
        state: str = "blank" if definition.docstring is not None else "missing"
        public: str = "public " if definition.public else ""
        yield self._at_item(unit, definition, f"{state} docstring in {public}{CATEGORY_WORDS[definition.category]} '{definition.name}'")

    def _comment_after_def(self, unit: PythonUnit, definition: Definition) -> Iterator[Finding]:
        """
            `comment_after_def`: a non-public method without docstring has a comment after its `def` line (PEP 8).

            Parameters
            ----------
            unit : PythonUnit
                The unit.
            definition : Definition
                The item.

            Returns
            ----------
            Iterator[Finding]
                At most one finding, on the method.
        """
        if definition.category not in ("method", "init", "magic") or definition.public or definition.docstring is not None:
            return
        node: PythonNode = definition.node
        if node.first is None:
            return
        tokens: Sequence[Any] = unit.tokens
        depth: int = 0
        index: int = node.first.index
        while index < len(tokens) and tokens[index].text != "def":
            index += 1
        while index < len(tokens):
            token: Any = tokens[index]
            if token.text in ("(", "[", "{"):
                depth += 1
            elif token.text in (")", "]", "}"):
                depth -= 1
            elif token.text == ":" and depth == 0 and token.kind == "punctuator":
                break
            index += 1
        for token in tokens[index + 1:]:
            if token.kind in ("whitespace", "nl", "newline", "indent", "dedent", "continuation"):
                continue
            if token.kind == "comment":
                return
            break
        yield self._at_item(unit, definition, f"non-public method '{definition.name}' has no docstring nor a comment after its def line")

    # ------------------------------------------------------------------
    # Quotes and layout
    # ------------------------------------------------------------------

    def _triple_double(self, unit: PythonUnit, definition: Definition, parameters: Mapping[str, Any]) -> Iterator[Finding]:
        """
            `triple_double`: the docstring is written with `\"\"\"` (pydocstyle D300 for `pep257`, which accepts
            `'''` when the docstring holds `\"\"\"`; always for `google`, 3.8.1).

            Parameters
            ----------
            unit : PythonUnit
                The unit.
            definition : Definition
                The item.
            parameters : Mapping[str, Any]
                `style`.

            Returns
            ----------
            Iterator[Finding]
                At most one finding, on the docstring.
        """
        raw: str = definition.raw
        if parameters["style"] == "google":
            prefix: re.Match[str] | None = PREFIX_PATTERN.match(raw)
            if raw[prefix.end() if prefix else 0:].startswith('"""'):
                return
        else:
            pattern: re.Pattern[str] = TRIPLE_SINGLE_PATTERN if '"""' in definition.value else TRIPLE_DOUBLE_PATTERN
            if pattern.match(raw):
                return
        quotes: re.Match[str] | None = QUOTES_PATTERN.match(raw)
        used: str = quotes.group(1) if quotes else raw[:3]
        yield self._at_docstring(unit, definition, f"written with {used} instead of \"\"\"", '"""')

    def _raw_backslash(self, unit: PythonUnit, definition: Definition, parameters: Mapping[str, Any]) -> Iterator[Finding]:
        """
            `raw_backslash`: a docstring holding a backslash is a raw string (pydocstyle D301).

            Parameters
            ----------
            unit : PythonUnit
                The unit.
            definition : Definition
                The item.
            parameters : Mapping[str, Any]
                Unused.

            Returns
            ----------
            Iterator[Finding]
                At most one finding, on the docstring.
        """
        raw: str = definition.raw
        if BACKSLASH_PATTERN.search(raw) and not raw.startswith(("r", "ur")):
            yield self._at_docstring(unit, definition, "holds backslashes but is not a raw string", 'r"""')

    def _one_line(self, unit: PythonUnit, definition: Definition, parameters: Mapping[str, Any]) -> Iterator[Finding]:
        """
            `one_line`: a one-line docstring fits on one line with its quotes. `pep257` (pydocstyle D200): one
            non-blank line of value spread over several lines; `pep8`: the closing quotes of a one-line docstring on
            another line.

            Parameters
            ----------
            unit : PythonUnit
                The unit.
            definition : Definition
                The item.
            parameters : Mapping[str, Any]
                `style`.

            Returns
            ----------
            Iterator[Finding]
                At most one finding, on the docstring.
        """
        lines: list[str] = definition.value.split("\n")
        if len(lines) <= 1 or sum(1 for line in lines if not _blank(line)) != 1:
            return
        if parameters["style"] == "pep8":
            raw_lines: list[str] = definition.raw.split("\n")
            if len(raw_lines) < 2 or raw_lines[-1].strip() not in ('"""', "'''"):
                return
            yield self._at_docstring(unit, definition, "the closing quotes of a one-line docstring go on the same line")
            return
        yield self._at_docstring(unit, definition, "a one-line docstring fits on one line with its quotes")

    def _closing_quotes(self, unit: PythonUnit, definition: Definition, parameters: Mapping[str, Any]) -> Iterator[Finding]:
        """
            `closing_quotes`: the closing quotes of a multi-line docstring are on a line by themselves (pydocstyle
            D209; PEP 8 Documentation Strings).

            Parameters
            ----------
            unit : PythonUnit
                The unit.
            definition : Definition
                The item.
            parameters : Mapping[str, Any]
                Unused.

            Returns
            ----------
            Iterator[Finding]
                At most one finding, on the docstring.
        """
        if sum(1 for line in definition.value.split("\n") if not _blank(line)) <= 1:
            return
        if definition.raw.split("\n")[-1].strip() not in ('"""', "'''"):
            yield self._at_docstring(unit, definition, "the closing quotes of a multi-line docstring go on a line by themselves")

    def _source_lines(self, unit: PythonUnit) -> list[str]:
        """
            Physical lines of a file.

            Parameters
            ----------
            unit : PythonUnit
                The unit.

            Returns
            ----------
            list[str]
                The lines, without their line breaks.
        """
        return unit.source.text.splitlines()

    def _blank_before(self, unit: PythonUnit, definition: Definition, parameters: Mapping[str, Any]) -> Iterator[Finding]:
        """
            `blank_before`: no blank line between a function header and its docstring (pydocstyle D201).

            Parameters
            ----------
            unit : PythonUnit
                The unit.
            definition : Definition
                The item.
            parameters : Mapping[str, Any]
                Unused.

            Returns
            ----------
            Iterator[Finding]
                At most one finding, on the docstring.
        """
        if definition.category not in FUNCTION_SCOPES or definition.docstring is None:
            return
        lines: list[str] = self._source_lines(unit)
        count: int = 0
        line: int = definition.docstring.line - 1
        while line > definition.node.line and line - 1 < len(lines) and _blank(lines[line - 1]):
            count += 1
            line -= 1
        if count:
            yield self._at_docstring(unit, definition, f"{count} blank line{'s' if count > 1 else ''} before the docstring", "0")

    def _blank_after(self, unit: PythonUnit, definition: Definition, parameters: Mapping[str, Any]) -> Iterator[Finding]:
        """
            `blank_after`: blank lines after a docstring, when code follows it in the item. A function: none, or one
            before an inner function or class (pydocstyle D202); a class: exactly one (pydocstyle D204).

            Parameters
            ----------
            unit : PythonUnit
                The unit.
            definition : Definition
                The item.
            parameters : Mapping[str, Any]
                Unused.

            Returns
            ----------
            Iterator[Finding]
                At most one finding, on the docstring.
        """
        if definition.docstring is None or definition.category in FILE_SCOPES:
            return
        lines: list[str] = self._source_lines(unit)
        last: int = min(definition.node.end_line, len(lines))
        count: int = 0
        line: int = definition.docstring.end_line + 1
        while line <= last and _blank(lines[line - 1]):
            count += 1
            line += 1
        if line > last:
            return
        if definition.category in CLASS_SCOPES:
            if count != 1:
                yield self._at_docstring(unit, definition, f"{count} blank lines after a class docstring", "1")
            return
        if count == 0:
            return
        if count == 1 and INNER_DEFINITION_PATTERN.match("\n" + lines[line - 1]):
            return
        yield self._at_docstring(unit, definition, f"{count} blank line{'s' if count > 1 else ''} after the docstring", "0")

    def _summary_blank(self, unit: PythonUnit, definition: Definition, parameters: Mapping[str, Any]) -> Iterator[Finding]:
        """
            `summary_blank`: one blank line between the summary and the description of a multi-line docstring
            (pydocstyle D205 for `pep257`: exactly one; Google 3.8.1: at least one).

            Parameters
            ----------
            unit : PythonUnit
                The unit.
            definition : Definition
                The item.
            parameters : Mapping[str, Any]
                `style`.

            Returns
            ----------
            Iterator[Finding]
                At most one finding, on the docstring.
        """
        lines: list[str] = definition.value.strip().split("\n")
        if len(lines) <= 1:
            return
        count: int = 0
        for line in lines[1:]:
            if not _blank(line):
                break
            count += 1
        if count == 1 or (parameters["style"] == "google" and count > 1):
            return
        yield self._at_docstring(unit, definition, f"{count} blank lines between the summary line and the description", "1")

    def _indentation(self, unit: PythonUnit, definition: Definition, parameters: Mapping[str, Any]) -> Iterator[Finding]:
        """
            `indentation`: the lines of a docstring are indented like its opening quotes (pydocstyle D207 for
            under-indented lines, D208 for over-indented ones; `direction` chooses).

            Parameters
            ----------
            unit : PythonUnit
                The unit.
            definition : Definition
                The item.
            parameters : Mapping[str, Any]
                `direction`.

            Returns
            ----------
            Iterator[Finding]
                At most one finding per direction, on the docstring.
        """
        docstring: PythonNode | None = definition.docstring
        if docstring is None or docstring.first is None:
            return
        text: str = unit.source.text
        start: int = docstring.first.offset
        indent: str = text[text.rfind("\n", 0, start) + 1:start]
        lines: list[str] = definition.raw.split("\n")
        if len(lines) <= 1:
            return
        kept: list[str] = [line for position, line in enumerate(lines) if position and not lines[position - 1].endswith("\\")]
        indents: list[str] = [line[:len(line) - len(line.lstrip())] for line in kept if not _blank(line)]
        direction: str = parameters["direction"]
        if direction in ("both", "over") and ((len(indents) > 1 and min(indents[:-1]) > indent) or (indents and indents[-1] > indent)):
            yield self._at_docstring(unit, definition, "over-indented", indent)
        if direction in ("both", "under") and indents and min(indents) < indent:
            yield self._at_docstring(unit, definition, "under-indented", indent)

    # ------------------------------------------------------------------
    # Summary
    # ------------------------------------------------------------------

    def _summary_period(self, unit: PythonUnit, definition: Definition, parameters: Mapping[str, Any]) -> Iterator[Finding]:
        """
            `summary_period`: the summary line ends with a period (pydocstyle D400).

            Parameters
            ----------
            unit : PythonUnit
                The unit.
            definition : Definition
                The item.
            parameters : Mapping[str, Any]
                Unused.

            Returns
            ----------
            Iterator[Finding]
                At most one finding, on the docstring.
        """
        summary: str = _summary(definition.value)
        if summary and not summary.endswith("."):
            yield self._at_docstring(unit, definition, f"the summary line ends with '{summary[-1]}', not a period", ".")

    def _summary_mood(self, unit: PythonUnit, definition: Definition, parameters: Mapping[str, Any]) -> Iterator[Finding]:
        """
            `summary_mood`: the summary of a function is a command, not a description (`Return`, not `Returns`). A
            heuristic on a list of verbs; test functions and properties are skipped.

            Parameters
            ----------
            unit : PythonUnit
                The unit.
            definition : Definition
                The item.
            parameters : Mapping[str, Any]
                Unused.

            Returns
            ----------
            Iterator[Finding]
                At most one finding, on the docstring.
        """
        if definition.category not in FUNCTION_SCOPES or definition.name.startswith(TEST_PREFIX):
            return
        if any(decorator in PROPERTY_DECORATORS or decorator.endswith((".setter", ".getter", ".deleter")) for decorator in definition.decorators):
            return
        mood, base = mood_of(definition.value)
        if mood == MOOD_DESCRIPTIVE:
            word: str = _first_word(definition.value)
            yield self._at_docstring(unit, definition, f"the summary starts with '{word}', not a command", base.capitalize())

    def _not_signature(self, unit: PythonUnit, definition: Definition, parameters: Mapping[str, Any]) -> Iterator[Finding]:
        """
            `not_signature`: the summary of a function does not repeat its signature (pydocstyle D402).

            Parameters
            ----------
            unit : PythonUnit
                The unit.
            definition : Definition
                The item.
            parameters : Mapping[str, Any]
                Unused.

            Returns
            ----------
            Iterator[Finding]
                At most one finding, on the docstring.
        """
        if definition.category not in FUNCTION_SCOPES:
            return
        if f"{definition.name}(" in _summary(definition.value).replace(" ", ""):
            yield self._at_docstring(unit, definition, f"the summary line repeats the signature of '{definition.name}'")

    def _summary_line(self, unit: PythonUnit, definition: Definition, parameters: Mapping[str, Any]) -> Iterator[Finding]:
        """
            `summary_line`: the summary is one physical line of at most `max_summary` characters, ending with a period,
            a question mark or an exclamation point (Google 3.8.1).

            Parameters
            ----------
            unit : PythonUnit
                The unit.
            definition : Definition
                The item.
            parameters : Mapping[str, Any]
                `max_summary`.

            Returns
            ----------
            Iterator[Finding]
                Up to two findings, on the summary line.
        """
        lines: list[str] = docstring_body(definition.raw).split("\n")
        index: int = next((position for position, line in enumerate(lines) if not _blank(line)), -1)
        if index < 0:
            return
        summary: str = _summary(definition.value)
        if summary and not summary.rstrip().endswith(SUMMARY_ENDINGS):
            yield self._at_docstring(unit, definition, "the summary line does not end with a period, a question mark or an exclamation point",
                                     ".", index)
        limit: int = parameters["max_summary"]
        physical: list[str] = self._source_lines(unit)
        line: int = (definition.docstring.line if definition.docstring else 1) + index
        if limit and line - 1 < len(physical) and len(physical[line - 1]) > limit:
            yield self._at_docstring(unit, definition, f"the summary line is {len(physical[line - 1])} characters long (max {limit})",
                                     str(limit), index)

    def _mood_consistency(self, unit: PythonUnit, parameters: Mapping[str, Any]) -> Iterator[Finding]:
        """
            `mood_consistency`: the summaries of the functions of a file are all imperative or all descriptive; the
            first one that has a known verb sets the mood (Google 3.8.3, heuristic).

            Parameters
            ----------
            unit : PythonUnit
                The unit.
            parameters : Mapping[str, Any]
                `scope`.

            Returns
            ----------
            Iterator[Finding]
                One finding per summary in the other mood.
        """
        reference: str | None = None
        for definition in definitions(unit):
            if definition.category not in FUNCTION_SCOPES or definition.category not in parameters["scope"] or definition.docstring is None:
                continue
            if any(decorator in PROPERTY_DECORATORS for decorator in definition.decorators):
                continue
            mood, base = mood_of(definition.value)
            if mood is None:
                continue
            if reference is None:
                reference = mood
                continue
            if mood != reference:
                word: str = _first_word(definition.value)
                expected: str = base.capitalize() if reference == MOOD_IMPERATIVE else third_person(base).capitalize()
                yield self._at_docstring(unit, definition, f"the summary starts with '{word}' ({mood}), but the file uses the {reference} style",
                                         expected)

    # ------------------------------------------------------------------
    # Google sections
    # ------------------------------------------------------------------

    @staticmethod
    def _multi_line(definition: Definition) -> bool:
        """
            Whether a docstring is more than a one-line summary (Google sections may be omitted otherwise).

            Parameters
            ----------
            definition : Definition
                The item.

            Returns
            ----------
            bool
                True when the stripped value has several lines.
        """
        return "\n" in definition.value.strip()

    @staticmethod
    def _section(sections: Sequence[Section], name: str) -> Section | None:
        """
            First section of a name.

            Parameters
            ----------
            sections : Sequence[Section]
                The sections.
            name : str
                The header.

            Returns
            ----------
            Section | None
                The section, or None.
        """
        return next((section for section in sections if section.name == name), None)

    def _args_section(self, unit: PythonUnit, definition: Definition, parameters: Mapping[str, Any]) -> Iterator[Finding]:
        """
            `args_section`: a multi-line function docstring lists each parameter by name in `Args:`, and only them
            (Google 3.8.3).

            Parameters
            ----------
            unit : PythonUnit
                The unit.
            definition : Definition
                The item.
            parameters : Mapping[str, Any]
                `section_indent`.

            Returns
            ----------
            Iterator[Finding]
                One finding per missing or unknown name.
        """
        if definition.category not in FUNCTION_SCOPES or not self._multi_line(definition):
            return
        names: list[str] = _parameters(unit, definition)
        section: Section | None = self._section(parse_sections(definition.value, parameters["section_indent"]), "Args")
        if section is None:
            if names:
                yield self._at_docstring(unit, definition, f"no Args: section for {', '.join(names)}", "Args:")
            return
        documented: set[str] = {item.lstrip("*") for item in section.items}
        known: set[str] = {name.lstrip("*") for name in names}
        for name in names:
            if name.lstrip("*") not in documented:
                yield self._at_docstring(unit, definition, f"parameter '{name}' is not in Args:", name, section.line)
        for item in section.items:
            if item.lstrip("*") not in known:
                yield self._at_docstring(unit, definition, f"Args: names '{item}', which is not a parameter", "", section.line)

    def _returns_section(self, unit: PythonUnit, definition: Definition, parameters: Mapping[str, Any]) -> Iterator[Finding]:
        """
            `returns_section`: a multi-line docstring of a function that returns a value has a `Returns:` section,
            unless its summary starts with Returns or Yields; properties and generators are skipped (Google 3.8.3).

            Parameters
            ----------
            unit : PythonUnit
                The unit.
            definition : Definition
                The item.
            parameters : Mapping[str, Any]
                `section_indent`.

            Returns
            ----------
            Iterator[Finding]
                At most one finding, on the docstring.
        """
        if definition.category not in FUNCTION_SCOPES or not self._multi_line(definition):
            return
        if _first_word(definition.value).lower() in RETURN_WORDS:
            return
        if any(decorator in PROPERTY_DECORATORS for decorator in definition.decorators) or _is_generator(definition.node):
            return
        if not _returns_value(definition.node):
            return
        if self._section(parse_sections(definition.value, parameters["section_indent"]), "Returns") is None:
            yield self._at_docstring(unit, definition, f"'{definition.name}' returns a value but its docstring has no Returns: section", "Returns:")

    def _yields_section(self, unit: PythonUnit, definition: Definition, parameters: Mapping[str, Any]) -> Iterator[Finding]:
        """
            `yields_section`: a multi-line docstring of a generator has a `Yields:` section (not `Returns:`), unless its
            summary starts with Yields or Returns (Google 3.8.3, 2.9).

            Parameters
            ----------
            unit : PythonUnit
                The unit.
            definition : Definition
                The item.
            parameters : Mapping[str, Any]
                `section_indent`.

            Returns
            ----------
            Iterator[Finding]
                At most one finding, on the docstring.
        """
        if definition.category not in FUNCTION_SCOPES or not self._multi_line(definition) or not _is_generator(definition.node):
            return
        sections: list[Section] = parse_sections(definition.value, parameters["section_indent"])
        if self._section(sections, "Yields") is not None:
            return
        returns: Section | None = self._section(sections, "Returns")
        if returns is not None:
            yield self._at_docstring(unit, definition, f"generator '{definition.name}' documents Returns: instead of Yields:", "Yields:", returns.line)
            return
        if _first_word(definition.value).lower() not in RETURN_WORDS:
            yield self._at_docstring(unit, definition, f"generator '{definition.name}' has no Yields: section", "Yields:")

    def _raises_section(self, unit: PythonUnit, definition: Definition, parameters: Mapping[str, Any]) -> Iterator[Finding]:
        """
            `raises_section`: a multi-line docstring of a function that raises exceptions lists them in `Raises:`
            (Google 3.8.3, heuristic: `raise` statements of the function itself, NotImplementedError excepted).

            Parameters
            ----------
            unit : PythonUnit
                The unit.
            definition : Definition
                The item.
            parameters : Mapping[str, Any]
                `section_indent`.

            Returns
            ----------
            Iterator[Finding]
                At most one finding, on the docstring.
        """
        if definition.category not in FUNCTION_SCOPES or not self._multi_line(definition):
            return
        raised: list[str] = _raised_names(definition.node)
        if not raised:
            return
        section: Section | None = self._section(parse_sections(definition.value, parameters["section_indent"]), "Raises")
        if section is None:
            yield self._at_docstring(unit, definition, f"'{definition.name}' raises {', '.join(raised)} but has no Raises: section", "Raises:")

    def _attributes_section(self, unit: PythonUnit, definition: Definition, parameters: Mapping[str, Any]) -> Iterator[Finding]:
        """
            `attributes_section`: the docstring of a class with public attributes has an `Attributes:` section
            (Google 3.8.4, heuristic: names assigned in the class body and `self.<name>` in `__init__`).

            Parameters
            ----------
            unit : PythonUnit
                The unit.
            definition : Definition
                The item.
            parameters : Mapping[str, Any]
                `section_indent`.

            Returns
            ----------
            Iterator[Finding]
                At most one finding, on the docstring.
        """
        if definition.category not in CLASS_SCOPES:
            return
        attributes: list[str] = _public_attributes(definition.node)
        if not attributes:
            return
        if self._section(parse_sections(definition.value, parameters["section_indent"]), "Attributes") is None:
            yield self._at_docstring(unit, definition, f"class '{definition.name}' has public attributes ({', '.join(attributes)}) but no "
                                                       f"Attributes: section", "Attributes:")

    def _section_format(self, unit: PythonUnit, definition: Definition, parameters: Mapping[str, Any]) -> Iterator[Finding]:
        """
            `section_format`: section headers end with a colon, items are indented 2 or 4 spaces under them, the
            same way in the whole file, and are written `name: description` (Google 3.8.3).

            Parameters
            ----------
            unit : PythonUnit
                The unit.
            definition : Definition
                The item.
            parameters : Mapping[str, Any]
                `section_indent`.

            Returns
            ----------
            Iterator[Finding]
                One finding per problem, on its line.
        """
        allowed: tuple[int, ...] = tuple(parameters["section_indent"])
        reference: int | None = self._file_indent(unit, allowed)
        expected: tuple[int, ...] = (reference,) if reference is not None else allowed
        for section in parse_sections(definition.value, expected):
            for line, detail in section.problems:
                if reference is not None and "is indented" in detail and "under its header" in detail:
                    detail = f"{detail.split(' (expected')[0]} (the file uses {reference})"
                yield self._at_docstring(unit, definition, detail, "", line)

    def _file_indent(self, unit: PythonUnit, allowed: Sequence[int]) -> int | None:
        """
            Section item indent used by a file: the indent of the first section items with an accepted indent.

            Parameters
            ----------
            unit : PythonUnit
                The unit.
            allowed : Sequence[int]
                Accepted indents.

            Returns
            ----------
            int | None
                The indent, or None when no docstring of the file has sections.
        """
        for definition in definitions(unit):
            if definition.docstring is None:
                continue
            indent: int | None = _item_indent(definition.value, allowed)
            if indent is not None and indent in allowed:
                return indent
        return None


# Primitive instances of this family, registered by `jccs_python.primitives.PRIMITIVES`.
PRIMITIVES: tuple[Any, ...] = (Docstrings(),)
