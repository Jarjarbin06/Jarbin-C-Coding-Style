import os
import re
from collections.abc import Iterable, Iterator
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from sources.analysis.directives import MacroDefinition
from sources.analysis.syntax import Node
from sources.analysis.tokens import Token
from sources.analysis.unit import CUnit
from sources.constants import C_LANGUAGE, IGNORED_DIRECTORIES, KEYWORDS, MEMBER_OPERATORS, RENAME_PUBLIC_PARAMETER, TAG_KEYWORDS
from sources.diagnostics.model import Diagnostic
from sources.enums import NodeKind, TokenKind
from sources.fixers.base import Fixer, token_at
from sources.fixers.case import convert_case, is_reserved_name
from sources.fixers.model import Edit, FixContext
from sources.fixers.tokens import macro_names, mentioned_elsewhere
from sources.fixers.verify import consistent_rename, reparse, type_names_of
from sources.rules.primitives.layout import next_code, previous_code
from sources.rules.primitives.naming import NamedItem, declared_names


# Keys of the memo of a project (`ProjectContext._memo`) that keep, once per pass, what every rename of the pass reads
# again (plan 30): the C files that mention each word, and per file its declared names and identifier tokens by name.
WORDS_MEMO_KEY: str = "fix:rename-words"
DECLARED_MEMO_KEY: str = "fix:rename-declared"
IDENTIFIERS_MEMO_KEY: str = "fix:rename-identifiers"

# A run of the characters of a C word (`_word` matches a name between two characters outside this set).
WORD_RUN: re.Pattern[str] = re.compile(r"[A-Za-z0-9_$]+")


# Scope groups of a declared name (plan 28, C12): a rename keeps every declaration of the name in the file in one group.
# `local`: parameters and the variables of a function body, renamed in the regions of their declarations; `label`: goto
# labels, per function; `macro_parameter`: per directive; `field`: record members, reached through `.` and `->`;
# `file`: the names of the file scope (functions, variables, typedefs, tags, enumerators, macros).
LOCAL_GROUP: str = "local"
LABEL_GROUP: str = "label"
MACRO_PARAMETER_GROUP: str = "macro_parameter"
FIELD_GROUP: str = "field"
FILE_GROUP: str = "file"

# Classes of the variables and constants (`naming` primitive), which belong to the local or the file group by scope.
VARIABLE_CLASSES: frozenset[str] = frozenset({"variable", "constant"})

# Classes of the file group that the rename helper accepts (`naming` primitive classes).
FILE_CLASSES: frozenset[str] = frozenset({"function", "variable", "constant", "typedef", "tag", "enumerator", "macro"})

# Classes of the file group whose names have a linkage: renamed only with internal linkage, or in a program.
LINKED_CLASSES: frozenset[str] = frozenset({"function", "variable", "constant"})

# Tokens before a use of a label (`goto x`, the GNU label address `&&x`).
LABEL_JUMPS: frozenset[str] = frozenset({"goto", "&&"})

# Preprocessor operators that build names (`##`) or strings (`#`) from their operands.
MACRO_OPERATORS: frozenset[str] = frozenset({"#", "##", "%:", "%:%:"})

# Names fixed by an external API, never renamed (the program entry point).
FIXED_NAMES: frozenset[str] = frozenset({"main"})

# Naming styles a rename tries, in order, with the suffixes a type name may need (C-V1 `typedef`: `_t`).
RENAME_STYLES: tuple[str, ...] = ("snake_case", "upper_snake")
RENAME_SUFFIXES: tuple[str, ...] = ("", "_t")

# Suffixes of the source files whose code can use a C name (C, C++ including a C header, assembly): such a file under the
# project root that the project view cannot read (excluded, ignored by git, skipped) refuses a rename of a name it
# mentions (plan 28, V-54).
SOURCE_SUFFIXES: frozenset[str] = frozenset({".c", ".h", ".i", ".cc", ".cp", ".cpp", ".cxx", ".c++", ".hh", ".hpp", ".hxx", ".h++", ".inl", ".ipp", ".tpp",
                                             ".m", ".mm", ".s", ".S", ".asm", ".sx"})

# Largest unseen source file read, in bytes: a larger one refuses the rename (it cannot be searched cheaply).
UNSEEN_MAX_SIZE: int = 4 * 1024 * 1024

# Pattern of the constant macros of CLINUX-V2 `constant_macros` (a `directive` check without a `case.macro` pattern).
UPPER_NAME: re.Pattern[str] = re.compile(r"[A-Z0-9_]+")


@dataclass(frozen=True, slots=True)
class Declared:
    """
        A declaration of a name in a C file, with what the rename helper needs to place it.
        (dataclass)

        Attributes
        ----------
        token : Token
            The name token.
        name_class : str
            Its `naming` class (`variable`, `parameter`, `macro_parameter`...).
        group : str
            Its scope group (LOCAL_GROUP, LABEL_GROUP, MACRO_PARAMETER_GROUP, FIELD_GROUP, FILE_GROUP).
        region : tuple[int, int]
            Offsets `[start, end)` where the name refers to this declaration: the block from the declaration on for a
            local variable, the function or the parameter list for a parameter, the function for a label, the
            directive for a macro parameter, the whole file otherwise.
    """

    token: Token
    name_class: str
    group: str
    region: tuple[int, int]


def _smallest(unit: CUnit, offset: int, *kinds: NodeKind) -> Node | None:
    """
        Smallest node of some kinds that contains an offset.

        Parameters
        ----------
        unit : CUnit
            The file.
        offset : int
            The offset.
        *kinds : NodeKind
            Kinds accepted.

        Returns
        ----------
        Node | None
            The node, or None.
    """
    found: Node | None = None
    for node in unit.nodes(*kinds):
        if node.first is not None and node.start_offset <= offset < node.end_offset:
            if found is None or node.end_offset - node.start_offset < found.end_offset - found.start_offset:
                found = node
    return found


def _span(node: Node) -> tuple[int, int]:
    """
        Offsets of a node.

        Parameters
        ----------
        node : Node
            The node.

        Returns
        ----------
        tuple[int, int]
            `[start, end)`.
    """
    return node.start_offset, node.end_offset


def _declared(unit: CUnit, item: NamedItem) -> Declared | None:
    """
        Scope group and region of a declaration found by the `naming` primitive.

        Parameters
        ----------
        unit : CUnit
            The file.
        item : NamedItem
            The declared name.

        Returns
        ----------
        Declared | None
            The declaration, or None when its token or its region cannot be found.
    """
    token: Token | None = token_at(unit, item.line, item.column)
    if token is None or token.text != item.name:
        return None
    whole: tuple[int, int] = (0, len(unit.source.text))
    function: Node | None = _smallest(unit, token.offset, NodeKind.FUNCTION_DEFINITION)
    if item.name_class == "macro_parameter":
        macro: MacroDefinition | None = next((macro for macro in unit.macros if macro.directive.tokens[0].offset <= token.offset <= macro.directive.tokens[-1].offset), None)
        if macro is None:
            return None
        return Declared(token, item.name_class, MACRO_PARAMETER_GROUP, (macro.directive.tokens[0].offset, macro.directive.tokens[-1].end_offset))
    if item.name_class == "label":
        return Declared(token, item.name_class, LABEL_GROUP, _span(function)) if function is not None else None
    if item.name_class == "parameter":
        parameters: Node | None = _smallest(unit, token.offset, NodeKind.PARAMETER_LIST)
        if parameters is None:
            return None
        if function is not None and function.fields["declarator"].fields.get("own_parameters") is parameters:
            return Declared(token, item.name_class, LOCAL_GROUP, _span(function))
        return Declared(token, item.name_class, LOCAL_GROUP, _span(parameters))
    if item.name_class in VARIABLE_CLASSES and function is not None:
        block: Node | None = _smallest(unit, token.offset, NodeKind.COMPOUND_STATEMENT, NodeKind.FOR_STATEMENT)
        declaration: Node | None = _smallest(unit, token.offset, NodeKind.DECLARATION)
        if block is None or declaration is None or "extern" in declaration.fields.get("storage", frozenset()):
            return None
        return Declared(token, item.name_class, LOCAL_GROUP, (token.offset, block.end_offset))
    if item.name_class == "field":
        return Declared(token, item.name_class, FIELD_GROUP, whole)
    return Declared(token, item.name_class, FILE_GROUP, whole)


def declarations(unit: CUnit, name: str, items: Iterable[NamedItem] | None = None) -> tuple[Declared, ...] | None:
    """
        Every declaration of a name in a C file, with its scope group and region.

        Parameters
        ----------
        unit : CUnit
            The file.
        name : str
            The name.
        items : Iterable[NamedItem] | None
            The declared names of the file that are this name (`_declared_in`), or None to read them from the unit.

        Returns
        ----------
        tuple[Declared, ...] | None
            The declarations, or None when one of them cannot be placed.
    """
    found: list[Declared] = []
    seen: set[int] = set()
    for item in (declared_names(unit) if items is None else items):
        if item.name != name:
            continue
        declared: Declared | None = _declared(unit, item)
        if declared is None:
            return None
        if declared.token.offset not in seen:
            seen.add(declared.token.offset)
            found.append(declared)
    return tuple(found)


def _macro_hazards(context: FixContext) -> tuple[frozenset[str], frozenset[str], bool]:
    """
        Macros of the file and of the project that turn their arguments into strings or build names: the names of the
        macros with `#parameter`, the identifiers pasted by `##` as written, and whether a `##` joins two parameters
        (it can build any name).

        Parameters
        ----------
        context : FixContext
            The fix context.

        Returns
        ----------
        tuple[frozenset[str], frozenset[str], bool]
            (stringifying macros, pasted identifiers, paste of two parameters).
    """
    units: list[CUnit] = [context.unit] if context.unit is not None else []
    own: str = context.project.path or context.source.path
    for source in context.project.files("c"):
        if source.path != own and "#" in source.text.replace("#include", ""):
            unit: object = context.project.unit(source.path)
            if isinstance(unit, CUnit):
                units.append(unit)
    stringifying: set[str] = set()
    pasted: set[str] = set()
    wild: bool = False
    for unit in units:
        for macro in unit.macros:
            body: list[Token] = [token for token in macro.body if not token.is_trivia and token.kind is not TokenKind.LINE_SPLICE]
            parameters: frozenset[str] = frozenset(macro.parameters or ())
            for index, token in enumerate(body):
                if token.text in ("#", "%:") and index + 1 < len(body) and body[index + 1].text in parameters:
                    stringifying.add(macro.name)
                elif token.text in ("##", "%:%:"):
                    sides: list[Token] = [body[position] for position in (index - 1, index + 1) if 0 <= position < len(body)]
                    literal: list[str] = [side.text for side in sides if side.kind is TokenKind.IDENTIFIER and side.text not in parameters]
                    pasted.update(literal)
                    if len(sides) == 2 and not literal and all(side.text in parameters for side in sides):
                        wild = True
    return frozenset(stringifying), frozenset(pasted), wild


def _in_arguments(unit: CUnit, token: Token, callees: frozenset[str]) -> bool:
    """
        Whether a token lies inside the arguments of a call of one of some names (a stringifying macro).

        Parameters
        ----------
        unit : CUnit
            The file.
        token : Token
            The token.
        callees : frozenset[str]
            Names of the callees.

        Returns
        ----------
        bool
            True when it does.
    """
    if not callees:
        return False
    depth: int = 0
    for index in range(token.index - 1, -1, -1):
        current: Token = unit.tokens[index]
        if current.kind is not TokenKind.PUNCTUATOR:
            continue
        if current.text == ")":
            depth += 1
        elif current.text == "(":
            if depth == 0:
                callee: Token | None = previous_code(unit, current)
                if callee is not None and callee.text in callees:
                    return True
            else:
                depth -= 1
        elif current.text in (";", "{", "}") and depth == 0:
            return False
    return False


def _string_holds(unit: CUnit, name: str) -> bool:
    """
        Whether a string or character literal of the file holds a name as a word (a symbol looked up by name, the text
        of a stringified argument).

        Parameters
        ----------
        unit : CUnit
            The file.
        name : str
            The name.

        Returns
        ----------
        bool
            True when one does.
    """
    word: re.Pattern[str] = _word(name)
    return any(token.kind in (TokenKind.STRING, TokenKind.CHAR) and word.search(token.text) for token in unit.tokens)


def _word(name: str) -> re.Pattern[str]:
    """
        Pattern of a name as a whole word of a C text.

        Parameters
        ----------
        name : str
            The name.

        Returns
        ----------
        re.Pattern[str]
            The pattern.
    """
    return re.compile(rf"(?<![A-Za-z0-9_$]){re.escape(name)}(?![A-Za-z0-9_$])")


def _unseen_sources(context: FixContext) -> Iterator[Path]:
    """
        Source files (`SOURCE_SUFFIXES`) under the project root that the project view does not hold as readable C:
        files outside the project (excluded, ignored by git) and files the check skipped. Only a project read from
        disk (an absolute root) has any.

        Parameters
        ----------
        context : FixContext
            The fix context.

        Returns
        ----------
        Iterator[Path]
            The files.
    """
    root: Path = Path(context.root)
    if not root.is_absolute() or not root.is_dir():
        return
    seen: frozenset[str] = frozenset(source.path for source in context.project.files() if source.skipped is None)
    for directory, subdirectories, names in os.walk(root, followlinks=False):
        subdirectories[:] = sorted(name for name in subdirectories if name not in IGNORED_DIRECTORIES)
        for name in sorted(names):
            path: Path = Path(directory) / name
            if path.suffix in SOURCE_SUFFIXES and path.relative_to(root).as_posix() not in seen and path.is_file() and not path.is_symlink():
                yield path


def mentioned_outside(context: FixContext, names: Iterable[str]) -> bool:
    """
        Whether a file the C index of the project cannot read mentions one of some names (plan 28, V-54): a project file
        of another language (C++ through a shared header, a Makefile with `-DNAME`, assembly), or a source file under
        the project root that the project view does not hold (excluded, ignored by git, skipped by the check). A name
        right after `-D` or `-U` counts (compiler flags). Files without a language (documents) do not count. An unreadable or too large unseen file counts as a mention.

        Parameters
        ----------
        context : FixContext
            The fix context.
        names : Iterable[str]
            The names.

        Returns
        ----------
        bool
            True when such a file mentions one (False without a project).
    """
    words: list[re.Pattern[str]] = [re.compile(rf"(?:(?<![A-Za-z0-9_$])|(?<=-[DU])){re.escape(name)}(?![A-Za-z0-9_$])") for name in names]
    if not context.project.available or not words:
        return False
    for source in context.project.files():
        if source.language not in ("", C_LANGUAGE) and source.skipped is None and any(word.search(source.text) for word in words):
            return True
    for path in _unseen_sources(context):
        try:
            if path.stat().st_size > UNSEEN_MAX_SIZE:
                return True
            text: str = path.read_bytes().decode("utf-8", "replace")
        except OSError:
            return True
        if any(word.search(text) for word in words):
            return True
    return False


def renames_public(context: FixContext) -> bool:
    """
        Whether the project lets `--unsafe-fixes` rename its public names (`[jccs] rename_public`, plan 37 HARDEN-02):
        the functions and globals of a library (no `main`) that headers or other files see. The names stay within the
        project (one definition, no `static` twin, no mention outside the C index): an outside user of the library
        must follow the rename.

        Parameters
        ----------
        context : FixContext
            The fix context.

        Returns
        ----------
        bool
            True when public names may be renamed.
    """
    return bool(context.parameters.get(RENAME_PUBLIC_PARAMETER, False))


def _linkage_allowed(context: FixContext, unit: CUnit, name: str, name_class: str) -> bool:
    """
        Whether a function or a file-scope variable may be renamed in its file: it is defined in the file, and it has
        internal linkage (`static`) or the file is a program (it defines `main`), so that no library user can see it,
        or the project lets its public names be renamed (`[jccs] rename_public`, plan 37 HARDEN-02).

        Parameters
        ----------
        context : FixContext
            The fix context.
        unit : CUnit
            The file.
        name : str
            The name.
        name_class : str
            Its class.

        Returns
        ----------
        bool
            True when it may.
    """
    if name_class == "function":
        items: list[object] = [function for function in unit.functions + unit.prototypes if function.name == name]
        defined: bool = any(function.name == name and function.is_definition for function in unit.functions)
    else:
        items = [variable for variable in unit.variables if variable.name == name and not variable.local]
        defined = any(variable.is_definition for variable in items)  # type: ignore[attr-defined]
    if not defined or not items:
        return False
    if any("static" in getattr(item, "storage", ()) for item in items):
        return True
    if not (any(function.name == "main" and function.is_definition for function in unit.functions) or renames_public(context)):
        return False
    return not context.project.is_used_outside(name)


def _file_scope_uses(unit: CUnit, uses: Iterable[Token], own: frozenset[int], group: str, name_class: str) -> bool:
    """
        Whether the uses of a file-scope name or of a field in a file all refer to it: a field only after `.` or `->`, a
        file-scope name never after them, a tag only after its keyword (declarations excepted).

        Parameters
        ----------
        unit : CUnit
            The file.
        uses : Iterable[Token]
            Identifier tokens of the name.
        own : frozenset[int]
            Offsets of the declarations of the name in the file.
        group : str
            FILE_GROUP or FIELD_GROUP.
        name_class : str
            Class of the renamed name.

        Returns
        ----------
        bool
            True when they do.
    """
    for use in uses:
        before: Token | None = previous_code(unit, use)
        member: bool = before is not None and before.text in MEMBER_OPERATORS
        if group == FIELD_GROUP and use.offset not in own and not member:
            return False
        if group == FILE_GROUP and member:
            return False
        if name_class == "tag" and use.offset not in own and (before is None or before.text not in TAG_KEYWORDS):
            return False
    return True


def _hazard_free(unit: CUnit, name: str, uses: Iterable[Token], group: str, hazards: tuple[frozenset[str], frozenset[str], bool]) -> bool:
    """
        Whether a file holds none of the uses a rename cannot follow: the name in a string or a character literal, next
        to `#` or `##` in a directive, given to a stringifying macro, or built by `##` (macro parameters excepted).

        Parameters
        ----------
        unit : CUnit
            The file.
        name : str
            The name.
        uses : Iterable[Token]
            Identifier tokens of the name in the file.
        group : str
            Scope group of the renamed declaration.
        hazards : tuple[frozenset[str], frozenset[str], bool]
            `_macro_hazards` of the project.

        Returns
        ----------
        bool
            True when it holds none.
    """
    if _string_holds(unit, name):
        return False
    stringifying, pasted, wild = hazards
    if group == MACRO_PARAMETER_GROUP:
        return True
    if wild or any(part and (name.startswith(part) or name.endswith(part)) for part in pasted):
        return False
    for use in uses:
        neighbours: list[Token | None] = [previous_code(unit, use), next_code(unit, use)]
        if any(item is not None and item.in_directive and item.text in MACRO_OPERATORS for item in neighbours):
            return False
        if _in_arguments(unit, use, stringifying):
            return False
    return True


def _project_memo(context: FixContext) -> dict[str, Any] | None:
    """
        Memo of the project of a fix context (`ProjectContext._memo`), shared by every fix of a pass.

        Parameters
        ----------
        context : FixContext
            The fix context.

        Returns
        ----------
        dict[str, Any] | None
            The memo, or None without a project.
    """
    memo: Any = getattr(getattr(context.project, "_context", None), "_memo", None)
    return memo if isinstance(memo, dict) else None


def _per_unit(context: FixContext, key: str, path: str, unit: CUnit, build: Any) -> Any:
    """
        A table derived from the unit of a file, built once per project (the unit is kept with it, so a file analysed
        again gets a new table).

        Parameters
        ----------
        context : FixContext
            The fix context.
        key : str
            Memo key of the table kind.
        path : str
            The file.
        unit : CUnit
            Its unit.
        build : Any
            Builds the table from the unit.

        Returns
        ----------
        Any
            The table.
    """
    memo: dict[str, Any] | None = _project_memo(context)
    if memo is None:
        return build(unit)
    tables: dict[str, tuple[CUnit, Any]] = memo.setdefault(key, {})
    entry: tuple[CUnit, Any] | None = tables.get(path)
    if entry is None or entry[0] is not unit:
        entry = (unit, build(unit))
        tables[path] = entry
    return entry[1]


def _declared_in(context: FixContext, path: str, unit: CUnit, name: str) -> tuple[NamedItem, ...]:
    """
        Declared names of a file that are one name (`declared_names`, grouped once per file and project).

        Parameters
        ----------
        context : FixContext
            The fix context.
        path : str
            The file.
        unit : CUnit
            Its unit.
        name : str
            The name.

        Returns
        ----------
        tuple[NamedItem, ...]
            The items, in the order of `declared_names`.
    """
    def build(source: CUnit) -> dict[str, tuple[NamedItem, ...]]:
        grouped: dict[str, list[NamedItem]] = {}
        for item in declared_names(source):
            grouped.setdefault(item.name, []).append(item)
        return {key: tuple(items) for key, items in grouped.items()}

    return _per_unit(context, DECLARED_MEMO_KEY, path, unit, build).get(name, ())


def _uses_in(context: FixContext, path: str, unit: CUnit, name: str) -> tuple[Token, ...]:
    """
        `_identifier_uses`, from identifier tokens grouped by text once per file and project.

        Parameters
        ----------
        context : FixContext
            The fix context.
        path : str
            The file.
        unit : CUnit
            Its unit.
        name : str
            The name.

        Returns
        ----------
        tuple[Token, ...]
            The tokens, in order.
    """
    def build(source: CUnit) -> dict[str, tuple[Token, ...]]:
        grouped: dict[str, list[Token]] = {}
        for item in source.tokens:
            if item.kind is TokenKind.IDENTIFIER:
                grouped.setdefault(item.text, []).append(item)
        return {key: tuple(items) for key, items in grouped.items()}

    return _per_unit(context, IDENTIFIERS_MEMO_KEY, path, unit, build).get(name, ())


def _mentioning(context: FixContext, name: str) -> tuple[Any, ...]:
    """
        The C files of the project whose text holds a name as a whole word (`_word`), in the order of
        `FixProject.files`; the words of every file are read once per project.

        Parameters
        ----------
        context : FixContext
            The fix context.
        name : str
            The name.

        Returns
        ----------
        tuple[Any, ...]
            The files (`SourceFile`).
    """
    sources: tuple[Any, ...] = context.project.files(C_LANGUAGE)
    memo: dict[str, Any] | None = _project_memo(context)
    if memo is None:
        word: re.Pattern[str] = _word(name)
        return tuple(source for source in sources if word.search(source.text) is not None)
    index: dict[str, tuple[Any, ...]] | None = memo.get(WORDS_MEMO_KEY)
    if index is None:
        grouped: dict[str, list[Any]] = {}
        for source in sources:
            for run in set(WORD_RUN.findall(source.text)):
                grouped.setdefault(run, []).append(source)
        index = {key: tuple(items) for key, items in grouped.items()}
        memo[WORDS_MEMO_KEY] = index
    return index.get(name, ())


def _identifier_uses(unit: CUnit, name: str) -> tuple[Token, ...]:
    """
        Identifier tokens of a name in a file (directives included).

        Parameters
        ----------
        unit : CUnit
            The file.
        name : str
            The name.

        Returns
        ----------
        tuple[Token, ...]
            The tokens, in order.
    """
    return tuple(item for item in unit.tokens if item.kind is TokenKind.IDENTIFIER and item.text == name)


def rename_targets(context: FixContext, token: Token, name_class: str) -> tuple[Token, ...] | None:
    """
        C rename helper (plan 28, C12): the tokens a rename of a declared name must change in its file, every one
        resolved to a declaration of the same scope group, or None when the rename is refused. Refused: a name used
        outside the regions of its declarations, a file-scope name or a field without a project view (`FixContext`
        built by hand), declarations of several groups (or classes at file scope), a name
        another file can see (declared in a header, or mentioned by another project file: `project_rename_targets`
        renames those across the project), a name a file outside the C index mentions (`mentioned_outside`), a function
        or variable with external linkage outside a program, `main`, a field used otherwise
        than through `.` or `->` or declared twice, a tag used without its keyword, a file-scope name used as a
        member, a name in a string, next to `#` or `##`, given to a stringifying macro, built by `##` (an identifier
        pasted as written is a prefix or a suffix of the name, or a `##` joins two parameters), or inside an unparsed
        region.

        Parameters
        ----------
        context : FixContext
            The fix context (C file).
        token : Token
            Name token of the declaration the diagnostic points at.
        name_class : str
            Its `naming` class.

        Returns
        ----------
        tuple[Token, ...] | None
            The tokens to rename, in order, or None.
    """
    unit: CUnit | None = context.unit
    name: str = token.text
    if unit is None or name in FIXED_NAMES:
        return None
    declared: tuple[Declared, ...] | None = declarations(unit, name, _declared_in(context, context.source.path, unit, name))
    target: Declared | None = next((item for item in declared or () if item.token is token), None)
    if declared is None or target is None or target.name_class != name_class:
        return None
    if any(item.group != target.group for item in declared):
        return None
    uses: tuple[Token, ...] = _uses_in(context, context.source.path, unit, name)
    if any(unit.in_error(item.offset) for item in uses):
        return None
    own: frozenset[int] = frozenset(item.token.offset for item in declared)
    group: str = target.group
    if group == FILE_GROUP or group == FIELD_GROUP:
        classes: set[str] = {item.name_class for item in declared}
        accepted: frozenset[str] = VARIABLE_CLASSES if name_class in VARIABLE_CLASSES else frozenset({name_class})
        if not context.project.available or context.source.kind != "c" or not classes <= accepted or name_class not in FILE_CLASSES | {"field"}:
            return None
        if mentioned_elsewhere(context, name) or context.project.is_used_outside(name):
            return None
        if name_class in LINKED_CLASSES and not _linkage_allowed(context, unit, name, name_class):
            return None
        if not _file_scope_uses(unit, uses, own, group, name_class):
            return None
        if group == FIELD_GROUP and len(declared) != 1:
            return None
        if mentioned_outside(context, (name,)):
            return None
    else:
        for use in uses:
            if not any(start <= use.offset < end for start, end in (item.region for item in declared)):
                return None
            if group == LABEL_GROUP and use.offset not in own:
                before: Token | None = previous_code(unit, use)
                if before is None or before.text not in LABEL_JUMPS:
                    return None
            if group == LOCAL_GROUP and use.offset not in own:
                before = previous_code(unit, use)
                if before is not None and before.text in MEMBER_OPERATORS:
                    return None
    if not _hazard_free(unit, name, uses, group, _macro_hazards(context)):
        return None
    return uses


def _project_linkage(context: FixContext, units: dict[str, CUnit], name: str) -> bool:
    """
        Whether a function or a file-scope variable that other files see is one entity of the project: exactly one
        definition in the project, and no file declares it `static` (two internal names of one spelling are two
        entities).

        Parameters
        ----------
        context : FixContext
            The fix context.
        units : dict[str, CUnit]
            The files that mention the name, by path.
        name : str
            The name.

        Returns
        ----------
        bool
            True when it is.
    """
    if len(context.project.definitions(name)) != 1:
        return False
    for unit in units.values():
        items: list[object] = [item for item in (*unit.functions, *unit.prototypes) if item.name == name]
        items.extend(variable for variable in unit.variables if variable.name == name and not variable.local)
        if any("static" in getattr(item, "storage", ()) for item in items):
            return False
    return True


def project_rename_targets(context: FixContext, token: Token, name_class: str) -> dict[str, tuple[Token, ...]] | None:
    """
        C rename helper across the project (plan 28, V-54 with C6 and C12): the tokens a rename of a file-scope name or
        of a field must change in every C file of the project that uses it, by path (the file being fixed under its
        path), or None when the rename is refused. Each file is checked as `rename_targets` checks one file: every
        declaration of the name in it belongs to the group and the class of the renamed one, every use refers to it
        (`_file_scope_uses`), and no use is a hazard (`_hazard_free`). A name that other files use, or that a header
        declares, is refused in a project that is not a program (no `main` definition: its names are the API of a
        library that unseen files use) unless `[jccs] rename_public` lets the project rename its public names (plan 37,
        HARDEN-02), and, for a function or a variable, without exactly one definition in the
        project or when declared `static` anywhere (a library symbol, or two entities); a name that the other files
        only mention in comments keeps the linkage rule of one file (`_linkage_allowed`). Also refused: `main`, a field
        declared more than once in the project, a name a file outside the C index mentions
        (`mentioned_outside`), a file whose unit cannot be read, and a use in an unparsed region.

        Parameters
        ----------
        context : FixContext
            The fix context (C file of the diagnostic).
        token : Token
            Name token of the declaration the diagnostic points at.
        name_class : str
            Its `naming` class.

        Returns
        ----------
        dict[str, tuple[Token, ...]] | None
            The tokens to rename by path (files without any omitted), or None.
    """
    unit: CUnit | None = context.unit
    name: str = token.text
    if unit is None or name in FIXED_NAMES or not context.project.available or name_class not in FILE_CLASSES | {"field"}:
        return None
    own: str = context.project.path or context.source.path
    units: dict[str, CUnit] = {own: unit}
    for source in _mentioning(context, name):
        if source.path == own:
            continue
        other: object = context.project.unit(source.path)
        if source.skipped is not None or not isinstance(other, CUnit):
            return None
        units[source.path] = other
    group: str = FIELD_GROUP if name_class == "field" else FILE_GROUP
    accepted: frozenset[str] = VARIABLE_CLASSES if name_class in VARIABLE_CLASSES else frozenset({name_class})
    hazards: tuple[frozenset[str], frozenset[str], bool] = _macro_hazards(context)
    targets: dict[str, tuple[Token, ...]] = {}
    count: int = 0
    for path, file_unit in units.items():
        declared: tuple[Declared, ...] | None = declarations(file_unit, name, _declared_in(context, path, file_unit, name))
        if declared is None or any(item.group != group or item.name_class not in accepted for item in declared):
            return None
        if path == own and not any(item.token is token for item in declared):
            return None
        count += len(declared)
        uses: tuple[Token, ...] = _uses_in(context, path, file_unit, name)
        if any(file_unit.in_error(item.offset) for item in uses):
            return None
        if not _file_scope_uses(file_unit, uses, frozenset(item.token.offset for item in declared), group, name_class):
            return None
        if not _hazard_free(file_unit, name, uses, group, hazards):
            return None
        if uses:
            targets[path] = uses
    if group == FIELD_GROUP and count != 1:
        return None
    if set(targets) != {own} or context.source.kind != "c":
        if not context.project.definitions("main") and not renames_public(context):
            return None
        if name_class in LINKED_CLASSES and not _project_linkage(context, units, name):
            return None
    elif name_class in LINKED_CLASSES and not _linkage_allowed(context, unit, name, name_class):
        return None
    if mentioned_outside(context, (name,)):
        return None
    return targets


def collision_key(name: str) -> str:
    """
        Key two names share when a case conversion can give them the same new name: the name in lower case, without
        underscores (`has_e`, `has_E` and `HAS_E` share `hase`; plan 37, HARDEN-01).

        Parameters
        ----------
        name : str
            The name.

        Returns
        ----------
        str
            The key.
    """
    return name.lower().replace("_", "")


def name_collides(context: FixContext, new: str, group: str, old: str = "") -> bool:
    """
        Whether a new name cannot be given (plan 28, C12): a keyword, a reserved form, an identifier the file already
        holds (in code or directives), a macro or a typedef name of the project, and, for a file-scope name or a field,
        a name another project file mentions or a file outside the C index mentions (`mentioned_outside`); for a local
        name, a function or a file-scope variable of the project (the new local would shadow it, CGNU-V5). Another
        name of the file, or a macro or type name of the project, that shares the `collision_key` of the new name also
        collides: renamed in the same pass it would get the same name (plan 37, HARDEN-01, `has_e` and `has_E`).

        Parameters
        ----------
        context : FixContext
            The fix context.
        new : str
            The new name.
        group : str
            Scope group of the renamed declaration.
        old : str
            The name being renamed (left out of the shared-key check).

        Returns
        ----------
        bool
            True when it collides.
    """
    unit: CUnit | None = context.unit
    if unit is None or new in KEYWORDS or is_reserved_name(new) or not new.isidentifier():
        return True
    if any(token.text == new for token in unit.tokens if token.kind in (TokenKind.IDENTIFIER, TokenKind.KEYWORD)):
        return True
    type_names: object = context.project.hints().get("type_names", ())
    known_types: frozenset[str] = frozenset(type_names) if isinstance(type_names, (frozenset, set, tuple, list)) else frozenset()
    macros: frozenset[str] = frozenset(macro_names(context))
    if new in macros or new in known_types:
        return True
    key: str = collision_key(new)
    file_names: set[str] = {token.text for token in unit.tokens if token.kind is TokenKind.IDENTIFIER}
    if any(name != old and collision_key(name) == key for name in file_names | macros | known_types):
        return True
    if group in (FILE_GROUP, FIELD_GROUP):
        return mentioned_elsewhere(context, new) or mentioned_outside(context, (new,))
    return group == LOCAL_GROUP and bool(context.project.definitions(new))


def rename_edits(tokens: Iterable[Token], new: str, path: str = "") -> tuple[Edit, ...]:
    """
        Edits writing a new name over some tokens.

        Parameters
        ----------
        tokens : Iterable[Token]
            The tokens.
        new : str
            The new name.
        path : str
            File of the tokens ("" for the file of the diagnostic, plan 28 C6).

        Returns
        ----------
        tuple[Edit, ...]
            The edits, in order.
    """
    return tuple(sorted(Edit(token.offset, token.end_offset, new, path) for token in tokens))


class RenameIdentifier(Fixer):
    """
        C-F2 `snake_case`, C-V1 `snake_case`, `typedef`, `upper_snake_case`, CGNU-V8 `lower_case`, `upper_case`,
        CLINUX-V2 `mixed_case`, `enum_labels`, `constant_macros` (plan 28, V-53 and V-54): rename a name to the case
        its check requires, at its declaration and at every use. The new name is the first of `snake_case`, then
        `upper_snake` (each without, then with the `_t` suffix of a type name) that matches the `case.<class>` pattern
        of the check (`upper_snake` for `constant_macros`), from the shared converter (`case.py`, C7). A name of one
        file is renamed in it (`rename_targets`, C12); a file-scope name or a field that other files see is renamed in
        every file of the project that uses it, as one multi-file fix (`project_rename_targets`, C6). Collisions are
        refused by `name_collides`; a name the converter cannot convert reversibly is refused, and a longer name that
        passes a column or line limit is rejected by the regression check (C3). Proof, in each edited file:
        `consistent_rename` (the stream is the same once the old name is mapped to the new one, which did not exist),
        and no new parse error.
        (Fixer)
    """

    kind = "rename_identifier"
    languages = ("c",)
    description = "rename the identifier to the required case"
    proofs = ("consistent_rename",)

    @staticmethod
    def _target(unit: CUnit | None, diagnostic: Diagnostic) -> tuple[Token, str] | None:
        """
            Name token and `naming` class of the diagnostic: the declared name at its position, or the name of the
            macro defined by the directive at its line (`constant_macros`).

            Parameters
            ----------
            unit : CUnit | None
                File of the diagnostic.
            diagnostic : Diagnostic
                The diagnostic.

            Returns
            ----------
            tuple[Token, str] | None
                (token, class), or None.
        """
        location = diagnostic.location
        if unit is None:
            return None
        token: Token | None = token_at(unit, location.line, location.column)
        name_class: object = diagnostic.data.get("class")
        if token is not None and token.kind is TokenKind.IDENTIFIER and isinstance(name_class, str):
            return token, name_class.replace(" ", "_")
        macro: MacroDefinition | None = next((macro for macro in unit.macros if macro.directive.line == location.line), None)
        if token is not None and token.kind is TokenKind.DIRECTIVE and macro is not None:
            return macro.name_token, "macro"
        return None

    @staticmethod
    def new_name(name: str, pattern: re.Pattern[str]) -> str | None:
        """
            First conversion of a name that matches a pattern (`RENAME_STYLES`, then `RENAME_SUFFIXES`).

            Parameters
            ----------
            name : str
                The name.
            pattern : re.Pattern[str]
                Full-match pattern of the required case.

            Returns
            ----------
            str | None
                The new name, or None when no reversible conversion matches.
        """
        for style in RENAME_STYLES:
            for suffix in RENAME_SUFFIXES:
                converted: str | None = convert_case(name, style, suffix=suffix)
                if converted is not None and converted != name and pattern.fullmatch(converted):
                    return converted
        return None

    def _names(self, context: FixContext, unit: CUnit | None) -> tuple[Token, str, str] | None:
        """
            Name token, class and new name of the diagnostic, read in the unit of its file.

            Parameters
            ----------
            context : FixContext
                The fix context (its diagnostic and check parameters).
            unit : CUnit | None
                Unit of the file of the diagnostic.

            Returns
            ----------
            tuple[Token, str, str] | None
                (token, class, new name), or None when no new name matches.
        """
        target: tuple[Token, str] | None = self._target(unit, context.diagnostic)
        if target is None:
            return None
        token, name_class = target
        pattern: object = context.parameters.get(f"case.{name_class}")
        if not isinstance(pattern, re.Pattern):
            pattern = UPPER_NAME if context.diagnostic.data.get("class") is None and name_class == "macro" else None
        if pattern is None:
            return None
        new: str | None = self.new_name(token.text, pattern)
        return (token, name_class, new) if new is not None else None

    def _plan(self, context: FixContext) -> tuple[str, str, dict[str, tuple[Token, ...]]] | None:
        """
            Old name, new name and tokens of the rename by path (the file of the diagnostic under "", see class
            description).

            Parameters
            ----------
            context : FixContext
                The fix context.

            Returns
            ----------
            tuple[str, str, dict[str, tuple[Token, ...]]] | None
                (old, new, tokens by path), or None when refused.
        """
        if context.unit is None:
            return None
        names: tuple[Token, str, str] | None = self._names(context, context.unit)
        if names is None:
            return None
        token, name_class, new = names
        declared: tuple[Declared, ...] | None = declarations(context.unit, token.text, _declared_in(context, context.source.path, context.unit, token.text))
        group: str = next((item.group for item in declared or () if item.token is token), FILE_GROUP)
        tokens: tuple[Token, ...] | None = rename_targets(context, token, name_class)
        targets: dict[str, tuple[Token, ...]] | None = {"": tokens} if tokens is not None else None
        if targets is None and group in (FILE_GROUP, FIELD_GROUP):
            found: dict[str, tuple[Token, ...]] | None = project_rename_targets(context, token, name_class)
            own: str = context.project.path or context.source.path
            targets = {("" if path == own else path): uses for path, uses in found.items()} if found is not None else None
        if targets is None or not targets.get("") or name_collides(context, new, group, token.text):
            return None
        return token.text, new, targets

    def proof(self, context: FixContext, after: str) -> bool:
        """
            Consistent rename, and no new parse error (both versions parsed with the type names, the renamed one
            mapped), in the file of the diagnostic (whose rename is planned again) and in each other file of a
            multi-file rename (the names read in the unit of the file of the diagnostic).

            Parameters
            ----------
            context : FixContext
                File (text before the fix), diagnostic and check parameters.
            after : str
                Text of the file with the edits of the fix applied.

            Returns
            ----------
            bool
                True when the proof holds.
        """
        if context.unit is None:
            return False
        if context.source.path == context.diagnostic.location.path:
            planned: tuple[str, str, dict[str, tuple[Token, ...]]] | None = self._plan(context)
            if planned is None:
                return False
            old, new = planned[0], planned[1]
        else:
            home: object = context.project.unit(context.diagnostic.location.path)
            names: tuple[Token, str, str] | None = self._names(context, home) if isinstance(home, CUnit) else None
            if names is None:
                return False
            old, new = names[0].text, names[2]
        if not consistent_rename(context.source.text, after, {old: new}):
            return False
        known: frozenset[str] = type_names_of(context.unit)
        renamed: frozenset[str] = frozenset(new if name == old else name for name in known)
        path: str = context.source.path
        return len(reparse(path, after, renamed).errors) <= len(reparse(path, context.source.text, known).errors)

    def propose(self, context: FixContext) -> tuple[Edit, ...]:
        """
            Compute the edits (see class description): those of the file of the diagnostic, then those of the other
            files of a multi-file rename (`Edit.path`).

            Parameters
            ----------
            context : FixContext
                File, diagnostic and check parameters.

            Returns
            ----------
            tuple[Edit, ...]
                The edits.
        """
        planned: tuple[str, str, dict[str, tuple[Token, ...]]] | None = self._plan(context)
        if planned is None:
            return ()
        return tuple(edit for path, tokens in sorted(planned[2].items()) for edit in rename_edits(tokens, planned[1], path))
