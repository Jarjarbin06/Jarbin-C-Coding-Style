"""
    Declaration rewriter of the C++ fixers (plan 28, CPP4) and the unsafe fixers built on it. The rewriter reads the
    token ranges of a declaration: its attributes and template header, its decl-specifiers, each declarator, the
    parameter list of a function and the end of its declarator (qualifiers, `noexcept`, trailing return type), and its
    virt-specifiers. The fixers change the specifiers (`cpp:virtual_specifiers`, `cpp:add_explicit`) or rewrite the
    declaration (`cpp:typedef_to_using`, `cpp:split_declaration`). Each one is a `ProvenFixer`: its proof runs on the
    fix alone before JCCS proposes it, and every case it cannot change without guessing (a macro, a directive or a
    comment in the declaration) gets no fix.
"""
import dataclasses
import re
from collections import Counter
from collections.abc import Iterator
from dataclasses import dataclass
from typing import Any

from jccs_api.fixers import Edit, FixContext
from jccs_cpp.constants import FUNCTION_DECLARATION_KINDS, NOT_SYNTAX_KINDS
from jccs_cpp.facts import scope_prefix
from jccs_cpp.fixers.common import ProvenFixer, analysed, diagnostic_context, diagnostic_position, innermost, project_sources
from jccs_cpp.lexer import CppToken
from jccs_cpp.nodes import CppNode
from jccs_cpp.primitives.classes import class_of, parameters_of, special_kind
from jccs_cpp.primitives.layout import leading, starts_line, syntax_after, syntax_before
from jccs_cpp.unit import CppUnit
from jccs_cpp.verifier import token_changes


__all__ = [
    "AddExplicit", "ConstReferenceParameter", "DeclarationParts", "ReferenceSite", "SplitDeclaration", "TypedefToUsing", "VirtualSpecifiersFixer",
    "attached_declarator", "clean_range", "closing", "declaration_parts", "declarator_end", "parameter_list", "specifier_start", "virt_specifiers",
]


# Bracket pairs `closing` matches.
BRACKETS: dict[str, str] = {"(": ")", "[": "]", "{": "}"}

# Tokens of a function declarator after its parameter list that `declarator_end` steps over one by one.
DECLARATOR_QUALIFIERS: frozenset[str] = frozenset({"const", "volatile", "&", "&&"})

# Tokens that may follow the declarator of a member function (`;`, a body, `= 0`, `= default`, a function try block).
DECLARATOR_FOLLOWERS: frozenset[str] = frozenset({";", "{", "=", "try"})

# Virt-specifiers: contextual keywords, lexed as identifiers.
VIRT_SPECIFIERS: frozenset[str] = frozenset({"override", "final"})

# Pointer operators a split declaration attaches to the type (`int* p`).
POINTER_OPERATORS: frozenset[str] = frozenset({"*", "&", "&&"})

# Parent kinds of a declaration statement `cpp:split_declaration` may split (never a `for` or a condition).
SPLIT_PARENTS: frozenset[str] = frozenset({"block", "file", "namespace_definition", "class_definition", "linkage_specification"})

# Spaces and tabs before a pointer operator that ends an alias type (`int *` becomes `int*`).
SPACE_BEFORE_POINTER: re.Pattern[str] = re.compile(r"[ \t]+(?=[*&]+$)")


@dataclass(frozen=True, slots=True)
class DeclarationParts:
    """
        Token ranges of a simple declaration (plan 28, CPP4): `first` to `last` inclusive for each part.
        (dataclass)

        Attributes
        ----------
        specifiers : tuple[CppToken, CppToken]
            Attributes and decl-specifiers, up to the first declarator.
        declarators : tuple[tuple[CppToken, CppToken], ...]
            Each declarator with its initialiser, in order.
        end : CppToken
            The closing `;`.
    """

    specifiers: tuple[CppToken, CppToken]
    declarators: tuple[tuple[CppToken, CppToken], ...]
    end: CppToken


def clean_range(unit: CppUnit, first: CppToken, last: CppToken, *, comments: bool = False) -> bool:
    """
        Whether a token range holds no directive line, no macro body token, no line splice and (unless `comments`) no
        comment: a fixer refuses rather than guess around them.

        Parameters
        ----------
        unit : CppUnit
            The unit.
        first : CppToken
            First token.
        last : CppToken
            Last token (inclusive).
        comments : bool
            Whether comments are accepted.

        Returns
        ----------
        bool
            True when the range is plain code.
    """
    for token in unit.tokens[first.index:last.index + 1]:
        if token.in_directive or token.in_macro_body or token.kind == "line_splice" or (token.kind == "comment" and not comments):
            return False
    return True


def closing(unit: CppUnit, opening: CppToken) -> CppToken | None:
    """
        Token that closes a `(`, `[` or `{` (directive lines skipped).

        Parameters
        ----------
        unit : CppUnit
            The unit.
        opening : CppToken
            The opening token.

        Returns
        ----------
        CppToken | None
            The closing token, or None when unbalanced.
    """
    wanted: str | None = BRACKETS.get(opening.value)
    if wanted is None:
        return None
    depth: int = 0
    token: CppToken | None = opening
    while token is not None:
        if token.value == opening.value:
            depth += 1
        elif token.value == wanted:
            depth -= 1
            if depth == 0:
                return token
        token = syntax_after(unit, token)
    return None


def _angle_end(unit: CppUnit, opening: CppToken) -> CppToken | None:
    """
        Token that closes a template argument or parameter list `<...>` (brackets inside skipped).

        Parameters
        ----------
        unit : CppUnit
            The unit.
        opening : CppToken
            The `<` token.

        Returns
        ----------
        CppToken | None
            The `>` or `>>` token, or None.
    """
    depth: int = 0
    token: CppToken | None = opening
    while token is not None:
        if token.value in BRACKETS:
            token = closing(unit, token)
            if token is None:
                return None
        elif token.value == "<":
            depth += 1
        elif token.value in (">", ">>"):
            depth -= 1 if token.value == ">" else 2
            if depth <= 0:
                return token
        token = syntax_after(unit, token)
    return None


def specifier_start(unit: CppUnit, token: CppToken | None) -> CppToken | None:
    """
        First decl-specifier of a declaration from its first token: `[[...]]` attributes, `alignas(...)` and
        `template<...>` headers skipped.

        Parameters
        ----------
        unit : CppUnit
            The unit.
        token : CppToken | None
            First token of the declaration.

        Returns
        ----------
        CppToken | None
            The token, or None.
    """
    while token is not None:
        following: CppToken | None = syntax_after(unit, token)
        if token.value == "[" and following is not None and following.value == "[":
            end: CppToken | None = closing(unit, token)
            token = syntax_after(unit, end) if end is not None else None
        elif token.text == "alignas" and following is not None and following.value == "(":
            end = closing(unit, following)
            token = syntax_after(unit, end) if end is not None else None
        elif token.text == "template" and following is not None and following.value == "<":
            end = _angle_end(unit, following)
            token = syntax_after(unit, end) if end is not None else None
        else:
            return token
    return None


def declaration_parts(unit: CppUnit, node: CppNode) -> DeclarationParts | None:
    """
        Token ranges of a variable, field or typedef declaration: specifiers, each declarator, the `;`.

        Parameters
        ----------
        unit : CppUnit
            The unit.
        node : CppNode
            The declaration.

        Returns
        ----------
        DeclarationParts | None
            The parts, or None when the declaration has no declarator, does not end with `;`, or a declarator starts
            its declaration.
    """
    declarators: list[CppNode] = [child for child in node.children if child.kind == "declarator"]
    if node.first is None or node.last is None or node.last.value != ";" or not declarators:
        return None
    ranges: list[tuple[CppToken, CppToken]] = []
    for declarator in declarators:
        if declarator.first is None or declarator.last is None:
            return None
        ranges.append((declarator.first, declarator.last))
    last_specifier: CppToken | None = syntax_before(unit, ranges[0][0])
    if last_specifier is None or last_specifier.index < node.first.index:
        return None
    return DeclarationParts((node.first, last_specifier), tuple(ranges), node.last)


def parameter_list(unit: CppUnit, function: CppNode) -> tuple[CppToken, CppToken] | None:
    """
        `(` and `)` of the parameter list of a function declaration or definition.

        Parameters
        ----------
        unit : CppUnit
            The unit.
        function : CppNode
            The function.

        Returns
        ----------
        tuple[CppToken, CppToken] | None
            The two tokens, or None.
    """
    name: Any = function.fields.get("name_token")
    if not isinstance(name, CppToken):
        return None
    token: CppToken | None = syntax_after(unit, name)
    if str(function.name or "").endswith("()") and token is not None and token.value == "(":
        end: CppToken | None = closing(unit, token)
        token = syntax_after(unit, end) if end is not None else None
    while token is not None and token.value != "(" and token.index <= (function.last.index if function.last is not None else -1):
        if token.value in (";", "{", "="):
            return None
        token = syntax_after(unit, token)
    if token is None or token.value != "(":
        return None
    end = closing(unit, token)
    return (token, end) if end is not None else None


def declarator_end(unit: CppUnit, function: CppNode) -> tuple[CppToken, CppToken] | None:
    """
        Last token of the declarator of a function (after the parameter list: cv and ref qualifiers, `noexcept(...)`,
        `throw(...)`, attributes, a trailing return type) and the token after it.

        Parameters
        ----------
        unit : CppUnit
            The unit.
        function : CppNode
            The function.

        Returns
        ----------
        tuple[CppToken, CppToken] | None
            (last token of the declarator, next token), or None when an unknown token (a macro) follows.
    """
    parameters: tuple[CppToken, CppToken] | None = parameter_list(unit, function)
    if parameters is None:
        return None
    current: CppToken = parameters[1]
    token: CppToken | None = syntax_after(unit, current)
    while token is not None:
        following: CppToken | None = syntax_after(unit, token)
        if token.value in DECLARATOR_QUALIFIERS:
            current = token
        elif token.text in ("noexcept", "throw"):
            current = token
            if following is not None and following.value == "(":
                end: CppToken | None = closing(unit, following)
                if end is None:
                    return None
                current = end
        elif token.value == "[" and following is not None and following.value == "[":
            end = closing(unit, token)
            if end is None:
                return None
            current = end
        elif token.value == "->":
            current = token
            cursor: CppToken | None = following
            while cursor is not None and cursor.value not in DECLARATOR_FOLLOWERS and cursor.text not in VIRT_SPECIFIERS:
                if cursor.value in BRACKETS:
                    cursor = closing(unit, cursor)
                elif cursor.value == "<":
                    cursor = _angle_end(unit, cursor)
                if cursor is None:
                    return None
                current = cursor
                cursor = syntax_after(unit, cursor)
        else:
            return current, token
        token = syntax_after(unit, current)
    return None


def virt_specifiers(unit: CppUnit, function: CppNode) -> list[CppToken]:
    """
        `override` and `final` tokens of a member function, after its declarator.

        Parameters
        ----------
        unit : CppUnit
            The unit.
        function : CppNode
            The function.

        Returns
        ----------
        list[CppToken]
            The tokens, in order.
    """
    end: tuple[CppToken, CppToken] | None = declarator_end(unit, function)
    found: list[CppToken] = []
    token: CppToken | None = end[1] if end is not None else None
    while token is not None and token.kind == "identifier" and token.text in VIRT_SPECIFIERS:
        found.append(token)
        token = syntax_after(unit, token)
    return found


def _decl_specifiers(unit: CppUnit, function: CppNode) -> Iterator[CppToken]:
    """
        Tokens of a function declaration before its name (attributes and template header skipped).

        Parameters
        ----------
        unit : CppUnit
            The unit.
        function : CppNode
            The function.

        Returns
        ----------
        Iterator[CppToken]
            The tokens.
    """
    name: Any = function.fields.get("name_token")
    token: CppToken | None = specifier_start(unit, function.first)
    while token is not None and isinstance(name, CppToken) and token.index < name.index:
        yield token
        token = syntax_after(unit, token)


def _gap_after(unit: CppUnit, token: CppToken) -> int | None:
    """
        End of the spaces and tabs after a token, when a syntax token follows on its line.

        Parameters
        ----------
        unit : CppUnit
            The unit.
        token : CppToken
            The token.

        Returns
        ----------
        int | None
            The offset, or None when a newline, a comment or the end of the file follows.
    """
    index: int = token.index + 1
    while index < len(unit.tokens) and unit.tokens[index].kind == "whitespace":
        index += 1
    if index >= len(unit.tokens) or unit.tokens[index].kind in ("newline", "comment", "line_splice"):
        return None
    return unit.tokens[index].offset


def _gap_before(unit: CppUnit, token: CppToken) -> int | None:
    """
        Start of the spaces and tabs before a token, when a syntax token precedes it on its line.

        Parameters
        ----------
        unit : CppUnit
            The unit.
        token : CppToken
            The token.

        Returns
        ----------
        int | None
            The offset, or None when a newline or a comment precedes it.
    """
    index: int = token.index - 1
    while index >= 0 and unit.tokens[index].kind == "whitespace":
        index -= 1
    if index < 0 or unit.tokens[index].kind in ("newline", "comment", "line_splice"):
        return None
    return unit.tokens[index].end_offset


def _function_at(unit: CppUnit, context: FixContext) -> CppNode | None:
    """
        Function declaration or definition at the diagnostic, when no directive or macro body splits it.

        Parameters
        ----------
        unit : CppUnit
            The unit.
        context : FixContext
            The context.

        Returns
        ----------
        CppNode | None
            The node.
    """
    line, column = diagnostic_position(context)
    node: CppNode | None = innermost(unit, FUNCTION_DECLARATION_KINDS, line, column)
    if node is None or node.first is None or node.last is None or not clean_range(unit, node.first, node.last, comments=True):
        return None
    return node


class VirtualSpecifiersFixer(ProvenFixer):
    """
        Exactly one of `virtual`, `override` and `final` (`CPPCORE-C128`, `CPPGOOGLE-C4`). With two of them
        (`specifiers`): `virtual ... override` drops `virtual`, `override final` drops `override`, `virtual ... override
        final` keeps `final`. Without any but a base function it overrides (`missing_override`): ` override` goes after
        the declarator (after its qualifiers, `noexcept`, a trailing return type), before `= 0`, `= default`, the body,
        `;` or `try`, and a leading `virtual` goes. `virtual ... final` without `override` is left alone, and so is a
        function split by a macro or a directive. The proof: the only tokens removed are `virtual` and `override`, the
        only one inserted is `override`, and no parse error is added.
        (ProvenFixer)

        Attributes
        ----------
        kind : str
            `virtual_specifiers`.
        description : str
            What the fix does.
        proofs : tuple[str, ...]
            `virt_specifiers_only`.
    """

    kind = "virtual_specifiers"
    description = "Write exactly one of virtual, override and final."
    proofs = ("virt_specifiers_only",)

    def propose(self, context: FixContext) -> tuple[Edit, ...]:
        """
            The edits of the member function at the diagnostic.

            Parameters
            ----------
            context : FixContext
                File and diagnostic.

            Returns
            ----------
            tuple[Edit, ...]
                The edits, or none.
        """
        unit: CppUnit = analysed(context)
        node: CppNode | None = _function_at(unit, context)
        if node is None or class_of(node) is None or node.fields.get("role") == "constructor":
            return ()
        virtual: CppToken | None = next((token for token in _decl_specifiers(unit, node) if token.text == "virtual"), None)
        specifiers: list[CppToken] = virt_specifiers(unit, node)
        texts: list[str] = [token.text for token in specifiers]
        edits: list[Edit] = []
        if virtual is not None and ("override" in texts or not texts):
            end: int | None = _gap_after(unit, virtual)
            if end is None:
                return ()
            edits.append(Edit(virtual.offset, end, ""))
        if "override" in texts and "final" in texts:
            override: CppToken = specifiers[texts.index("override")]
            start: int | None = _gap_before(unit, override)
            if start is None:
                return ()
            edits.append(Edit(start, override.end_offset, ""))
        if not texts:
            end_tokens: tuple[CppToken, CppToken] | None = declarator_end(unit, node)
            if end_tokens is None or end_tokens[1].value not in DECLARATOR_FOLLOWERS:
                return ()
            edits.append(Edit(end_tokens[0].end_offset, end_tokens[0].end_offset, " override"))
        return tuple(edits)

    def prove(self, context: FixContext, before: CppUnit, after: CppUnit) -> str | None:
        """
            Only `virtual` and `override` removed, at most one `override` inserted (and then only `virtual` removed),
            no parse error added.

            Parameters
            ----------
            context : FixContext
                The context.
            before : CppUnit
                Unit before the fix.
            after : CppUnit
                Unit after the fix.

            Returns
            ----------
            str | None
                None when the proof holds, else the reason.
        """
        changes: tuple[list[str], list[str]] | None = token_changes(before, after)
        if changes is None:
            return "the fix adds a parse error"
        removed, inserted = changes
        if inserted == ["override"] and set(removed) <= {"virtual"}:
            return None
        if not inserted and removed and set(removed) <= {"virtual", "override"}:
            return None
        return f"the fix removes {removed} and inserts {inserted}"


class AddExplicit(ProvenFixer):
    """
        `explicit ` before the first decl-specifier of an in-class constructor callable with one argument, or of a
        conversion operator (`CPPCORE-C46`, `CPPGOOGLE-C1`), after its `[[...]]` attributes and `template<...>` header.
        Callers relying on the implicit conversion stop compiling (never a silent change). Out-of-class definitions,
        copy, move and `std::initializer_list` constructors, and declarations split by a macro or a directive are left
        alone. The proof: `explicit` is the only token inserted, none is removed.
        (ProvenFixer)

        Attributes
        ----------
        kind : str
            `add_explicit`.
        description : str
            What the fix does.
        proofs : tuple[str, ...]
            `inserted_explicit_only`.
    """

    kind = "add_explicit"
    description = "Declare the constructor or conversion operator explicit."
    proofs = ("inserted_explicit_only",)

    def propose(self, context: FixContext) -> tuple[Edit, ...]:
        """
            Insert `explicit ` before the constructor or conversion operator at the diagnostic.

            Parameters
            ----------
            context : FixContext
                File and diagnostic.

            Returns
            ----------
            tuple[Edit, ...]
                One insertion, or none.
        """
        unit: CppUnit = analysed(context)
        node: CppNode | None = _function_at(unit, context)
        if node is None or node.fields.get("explicit") or node.fields.get("friend") or "::" in str(node.fields.get("qualified_name") or ""):
            return ()
        owner: CppNode | None = class_of(node)
        role: str = str(node.fields.get("role") or "")
        if owner is None or role not in ("constructor", "conversion"):
            return ()
        if role == "constructor":
            parameters: list[CppNode] = parameters_of(node)
            if not parameters or special_kind(node, str(owner.fields.get("name") or "")) in ("copy_constructor", "move_constructor"):
                return ()
            if "initializer_list" in str(parameters[0].fields.get("type") or ""):
                return ()
        start: CppToken | None = specifier_start(unit, node.first)
        if start is None or start.in_macro_body:
            return ()
        return (Edit(start.offset, start.offset, "explicit "),)

    def prove(self, context: FixContext, before: CppUnit, after: CppUnit) -> str | None:
        """
            `explicit` inserted, nothing removed, no parse error added.

            Parameters
            ----------
            context : FixContext
                The context.
            before : CppUnit
                Unit before the fix.
            after : CppUnit
                Unit after the fix.

            Returns
            ----------
            str | None
                None when the proof holds, else the reason.
        """
        changes: tuple[list[str], list[str]] | None = token_changes(before, after)
        if changes is None or changes != ([], ["explicit"]):
            return "the fix changes more than an inserted explicit"
        return None


def _declaration_at(unit: CppUnit, context: FixContext, kinds: tuple[str, ...]) -> CppNode | None:
    """
        Declaration of some kinds at the diagnostic, written without directive, macro body or comment.

        Parameters
        ----------
        unit : CppUnit
            The unit.
        context : FixContext
            The context.
        kinds : tuple[str, ...]
            Node kinds.

        Returns
        ----------
        CppNode | None
            The node.
    """
    line, column = diagnostic_position(context)
    node: CppNode | None = innermost(unit, kinds, line, column)
    if node is None or node.first is None or node.last is None or not clean_range(unit, node.first, node.last):
        return None
    return node


class TypedefToUsing(ProvenFixer):
    """
        `typedef A B;` becomes `using B = A;`, and a function pointer typedef `typedef void (*F)(int);` becomes
        `using F = void (*)(int);` (`CPPGOOGLE-X16`). A typedef of several names, one that defines a class or an enum
        (`typedef struct {...} X;`), one inside `extern "C"`, and one with a comment, a macro or a directive inside are
        left alone. The proof: the same tokens but `typedef`, `using` and `=`, and the new declaration is an alias of the
        same name.
        (ProvenFixer)

        Attributes
        ----------
        kind : str
            `typedef_to_using`.
        description : str
            What the fix does.
        proofs : tuple[str, ...]
            `alias_declaration`.
    """

    kind = "typedef_to_using"
    description = "Write the typedef as a using alias."
    proofs = ("alias_declaration",)

    def propose(self, context: FixContext) -> tuple[Edit, ...]:
        """
            Rewrite the typedef at the diagnostic.

            Parameters
            ----------
            context : FixContext
                File and diagnostic.

            Returns
            ----------
            tuple[Edit, ...]
                One edit, or none.
        """
        unit: CppUnit = analysed(context)
        node: CppNode | None = _declaration_at(unit, context, ("typedef",))
        if node is None or node.first is None or node.last is None or node.first.text != "typedef" or node.last.value != ";":
            return ()
        if node.nearest("linkage_specification") is not None or any(child.kind in ("class_definition", "enum_definition") for child in node.walk()):
            return ()
        declarators: list[CppNode] = [child for child in node.children if child.kind == "declarator"]
        name: Any = declarators[0].fields.get("name_token") if len(declarators) == 1 else None
        if not isinstance(name, CppToken) or not name.text:
            return ()
        text: str = context.source.text
        head: str = text[node.first.end_offset:name.offset].strip()
        tail: str = text[name.end_offset:node.last.offset].strip()
        alias: str = head + tail if tail else SPACE_BEFORE_POINTER.sub("", head)
        if not alias:
            return ()
        return (Edit(node.first.offset, node.last.end_offset, f"using {name.text} = {alias};"),)

    def prove(self, context: FixContext, before: CppUnit, after: CppUnit) -> str | None:
        """
            The removed tokens plus `using` and `=` are the inserted ones plus `typedef`, and an alias declaration
            declares the name.

            Parameters
            ----------
            context : FixContext
                The context.
            before : CppUnit
                Unit before the fix.
            after : CppUnit
                Unit after the fix.

            Returns
            ----------
            str | None
                None when the proof holds, else the reason.
        """
        changes: tuple[list[str], list[str]] | None = token_changes(before, after)
        if changes is None:
            return "the fix adds a parse error"
        removed, inserted = changes
        if Counter(removed) + Counter({"using": 1, "=": 1}) != Counter(inserted) + Counter({"typedef": 1}):
            return "the alias does not hold the tokens of the typedef"
        names: set[str] = {str(node.name) for node in before.nodes("typedef")} - {str(node.name) for node in after.nodes("typedef")}
        aliases: set[str] = {str(node.name) for node in after.nodes("alias_declaration")}
        if len(names) != 1 or not names <= aliases:
            return "the alias declares another name"
        return None


def attached_declarator(text: str, unit: CppUnit, first: CppToken, last: CppToken) -> tuple[str, str]:
    """
        A declarator split into the pointer operators attached to the type (`*`, `&`, `&&`, `* const`) and the rest:
        `*b = f()` gives (`*`, `b = f()`).

        Parameters
        ----------
        text : str
            Text of the file.
        unit : CppUnit
            The unit.
        first : CppToken
            First token of the declarator.
        last : CppToken
            Last token of the declarator (inclusive).

        Returns
        ----------
        tuple[str, str]
            (pointer operators, rest).
    """
    pointer: str = ""
    token: CppToken | None = first
    while token is not None and token.index <= last.index and token.value in POINTER_OPERATORS:
        pointer += token.value
        token = syntax_after(unit, token)
        while token is not None and token.index <= last.index and token.text in ("const", "volatile"):
            pointer += " " + token.text
            token = syntax_after(unit, token)
    if token is None or token.index > last.index:
        return pointer, ""
    return pointer, text[token.offset:last.end_offset]


class SplitDeclaration(ProvenFixer):
    """
        One declaration per name (`CPPCORE-NL21`, `CPPGOOGLE-L7` `pointer_in_multi`): `int a, *b = f();` becomes
        `int a;` and `int* b = f();` on lines of their own at the indentation of the declaration, the specifiers
        repeated and pointer operators attached to the type (`cpp:declarator_layout`); initialisers keep their order. A
        `for` init-statement or a condition, specifiers that define a class or an enum, structured bindings, `auto`,
        member pointers, a declarator over several lines, and a declaration with a comment, a macro or a directive inside
        are left alone. The proof: as many declarations as names, each with the type, the name, the pointer operators
        and the initialiser of its declarator.
        (ProvenFixer)

        Attributes
        ----------
        kind : str
            `split_declaration`.
        description : str
            What the fix does.
        proofs : tuple[str, ...]
            `same_declarations`.
    """

    kind = "split_declaration"
    description = "Declare each name on its own."
    proofs = ("same_declarations",)

    def propose(self, context: FixContext) -> tuple[Edit, ...]:
        """
            Split the declaration at the diagnostic.

            Parameters
            ----------
            context : FixContext
                File and diagnostic.

            Returns
            ----------
            tuple[Edit, ...]
                One edit, or none.
        """
        unit: CppUnit = analysed(context)
        node: CppNode | None = _declaration_at(unit, context, ("variable_declaration", "field_declaration"))
        if node is None or node.parent is None or node.parent.kind not in SPLIT_PARENTS or node.first is None or not starts_line(unit, node.first):
            return ()
        if any(child.kind in ("class_definition", "enum_definition") for child in node.walk()):
            return ()
        parts: DeclarationParts | None = declaration_parts(unit, node)
        if parts is None or len(parts.declarators) < 2:
            return ()
        specifier_tokens: list[CppToken] = unit.tokens[parts.specifiers[0].index:parts.specifiers[1].index + 1]
        if any(token.text in ("auto", "{") or token.kind == "newline" for token in specifier_tokens):
            return ()
        text: str = context.source.text
        specifiers: str = text[parts.specifiers[0].offset:parts.specifiers[1].end_offset]
        lines: list[str] = []
        for declarator, (first, last) in zip([child for child in node.children if child.kind == "declarator"], parts.declarators):
            if declarator.fields.get("bindings") or not declarator.fields.get("name") or "::" in str(declarator.fields.get("pointer") or ""):
                return ()
            if any(token.kind == "newline" for token in unit.tokens[first.index:last.index + 1]):
                return ()
            pointer, rest = attached_declarator(text, unit, first, last)
            if not rest:
                return ()
            lines.append(f"{specifiers}{pointer} {rest};" if pointer else f"{specifiers} {rest};")
        separator: str = context.eol + leading(unit, node.line)
        return (Edit(node.first.offset, parts.end.end_offset, separator.join(lines)),)

    def prove(self, context: FixContext, before: CppUnit, after: CppUnit) -> str | None:
        """
            One declaration per name of the split declaration, with its type, name, pointer operators and initialiser
            tokens, in order.

            Parameters
            ----------
            context : FixContext
                The context.
            before : CppUnit
                Unit before the fix.
            after : CppUnit
                Unit after the fix.

            Returns
            ----------
            str | None
                None when the proof holds, else the reason.
        """
        if token_changes(before, after) is None:
            return "the fix adds a parse error"
        old: list[tuple[Any, ...]] = [item for node in _declarations(before) for item in _parts(before, node)]
        new: list[tuple[Any, ...]] = [item for node in _declarations(after) for item in _parts(after, node)]
        if old != new:
            return "the declarations changed"
        if len(_declarations(after)) - len(_declarations(before)) < 1:
            return "the declaration was not split"
        return None


def _declarations(unit: CppUnit) -> list[CppNode]:
    """
        Variable and field declarations of a unit, in source order.

        Parameters
        ----------
        unit : CppUnit
            The unit.

        Returns
        ----------
        list[CppNode]
            The nodes.
    """
    return [node for node in unit.tree.walk() if node.kind in ("variable_declaration", "field_declaration")]


def _parts(unit: CppUnit, node: CppNode) -> Iterator[tuple[Any, ...]]:
    """
        What a split must keep of each declarator of a declaration: type, specifiers, scope, name, pointer operators,
        array and initialiser tokens.

        Parameters
        ----------
        unit : CppUnit
            Its unit.
        node : CppNode
            A variable or field declaration.

        Returns
        ----------
        Iterator[tuple[Any, ...]]
            One tuple per declarator.
    """
    for declarator in node.children:
        if declarator.kind != "declarator":
            continue
        initializer: Any = declarator.fields.get("initializer")
        tokens: tuple[str, ...] = ()
        if isinstance(initializer, CppNode) and initializer.first is not None and initializer.last is not None:
            tokens = tuple(token.text for token in unit.tokens[initializer.first.index:initializer.last.index + 1] if not token.is_trivia and token.kind != "line_splice")
        yield (str(node.fields.get("type")), frozenset(node.fields.get("specifiers") or ()), node.fields.get("scope"), declarator.name,
               str(declarator.fields.get("pointer") or "").replace(" ", ""), declarator.fields.get("array"), declarator.fields.get("bitfield"), tokens)


# Operators after a parameter name that write to it (the body would need a copy: no `const&` fix).
WRITING_OPERATORS: frozenset[str] = frozenset({"=", "+=", "-=", "*=", "/=", "%=", "&=", "|=", "^=", "<<=", ">>=", "++", "--"})

# Operators before a parameter name that write to it or take its address (`++s`, `cin >> s`, `&s`).
WRITING_PREFIXES: frozenset[str] = frozenset({"++", "--", ">>", "&"})

# Member functions of the standard strings and containers that modify the object (a call on the parameter refuses the
# fix: on a `const&` it would not compile).
MUTATING_MEMBERS: frozenset[str] = frozenset({
    "append", "assign", "clear", "emplace", "emplace_back", "emplace_front", "emplace_hint", "erase", "insert", "insert_or_assign", "merge",
    "pop_back", "pop_front", "push_back", "push_front", "remove", "remove_if", "replace", "reserve", "resize", "reverse", "shrink_to_fit", "sort",
    "splice", "swap", "try_emplace", "unique", "operator", "extract",
})

# Functions that write to an argument (`std::swap(s, t)`, `std::getline(in, s)`).
WRITING_CALLS: frozenset[str] = frozenset({"swap", "getline", "exchange", "iter_swap"})


@dataclass(frozen=True, slots=True)
class ReferenceSite:
    """
        One parameter a `cpp:const_reference_parameter` fix rewrites: the definition's or one declaration's.
        (dataclass)

        Attributes
        ----------
        path : str
            File of the declaration ("" for the file of the diagnostic).
        const_offset : int | None
            Offset where `const ` is inserted (None when the parameter is already `const`).
        reference_offset : int
            Offset where `&` is inserted (after the last token of the type).
    """

    path: str
    const_offset: int | None
    reference_offset: int


def _function_key(node: CppNode) -> str:
    """
        Qualified name of a function declaration or definition, the same for every declaration of one function
        (`ns::A::f` for `f` declared in class `A` of namespace `ns` and for `int A::f(...)` defined in `ns`).

        Parameters
        ----------
        node : CppNode
            A function node.

        Returns
        ----------
        str
            The name.
    """
    return scope_prefix(node) + str(node.fields.get("qualified_name") or node.fields.get("name") or "")


def _signature(node: CppNode) -> tuple[tuple[str, str, frozenset[str]], ...]:
    """
        Parameter types of a function node: (type, pointer, specifiers) of each parameter.

        Parameters
        ----------
        node : CppNode
            A function node.

        Returns
        ----------
        tuple[tuple[str, str, frozenset[str]], ...]
            The types, in order.
    """
    return tuple((str(item.fields.get("type") or ""), str(item.fields.get("pointer") or ""), frozenset(item.fields.get("specifiers") or ()))
                 for item in parameters_of(node))


def _may_be_virtual(node: CppNode) -> bool:
    """
        Whether a function may be virtual: `virtual`, `override` or `final`, or a method of a class with bases.

        Parameters
        ----------
        node : CppNode
            A function node.

        Returns
        ----------
        bool
            True when it may.
    """
    if node.fields.get("virtual") or node.fields.get("override") or node.fields.get("final"):
        return True
    owner: CppNode | None = node.nearest("class_definition")
    return owner is not None and bool(owner.fields.get("bases"))


def _writes(unit: CppUnit, body: CppNode, name: str) -> bool:
    """
        Whether a body may write to a name: an assignment, an increment, `>> name`, `&name`, a call of a mutating member
        (`name.push_back(...)`), the name passed to `swap` or `getline`, or a name it cannot follow (a directive or a
        macro body).

        Parameters
        ----------
        unit : CppUnit
            The unit.
        body : CppNode
            The function body.
        name : str
            The parameter name.

        Returns
        ----------
        bool
            True when it may.
    """
    if body.first is None or body.last is None:
        return True
    for token in unit.tokens[body.first.index:body.last.index + 1]:
        if token.kind != "identifier" or token.text != name:
            continue
        if token.in_directive or token.in_macro_body:
            return True
        before: CppToken | None = syntax_before(unit, token)
        after: CppToken | None = syntax_after(unit, token)
        if before is not None and before.text in (".", "->", "::"):
            continue
        if after is not None and after.text in WRITING_OPERATORS or before is not None and before.text in WRITING_PREFIXES:
            return True
        if after is not None and after.text == "[":
            bracket: CppToken | None = closing(unit, after)
            following: CppToken | None = syntax_after(unit, bracket) if bracket is not None else None
            if following is None or following.text in WRITING_OPERATORS:
                return True
        if after is not None and after.text in (".", "->"):
            member: CppToken | None = syntax_after(unit, after)
            if member is None or member.text in MUTATING_MEMBERS:
                return True
        if before is not None and before.text in ("(", ","):
            callee: CppToken | None = before
            while callee is not None and callee.text != "(":
                callee = syntax_before(unit, callee)
            called: CppToken | None = syntax_before(unit, callee) if callee is not None else None
            if called is not None and called.text in WRITING_CALLS:
                return True
    return False


def _parameter_sites(unit: CppUnit, node: CppNode, position: int, path: str) -> ReferenceSite | None:
    """
        Where `const ` and `&` go in one parameter of a function node.

        Parameters
        ----------
        unit : CppUnit
            The unit.
        node : CppNode
            The function node.
        position : int
            Index of the parameter.
        path : str
            File of the node ("" for the file of the diagnostic).

        Returns
        ----------
        ReferenceSite | None
            The site, or None when the parameter holds an attribute, a directive, a macro or a comment.
    """
    parameters: list[CppNode] = parameters_of(node)
    if position >= len(parameters):
        return None
    parameter: CppNode = parameters[position]
    if parameter.first is None or parameter.last is None or not clean_range(unit, parameter.first, parameter.last) or parameter.first.text == "[":
        return None
    name: str = str(parameter.fields.get("name") or "")
    last: CppToken | None = None
    for token in unit.tokens[parameter.first.index:parameter.last.index + 1]:
        if name and token.kind == "identifier" and token.text == name or token.text == "=":
            break
        if token.kind not in NOT_SYNTAX_KINDS:
            last = token
    if last is None or last.text in ("&", "&&", "*"):
        return None
    const: bool = "const" in (parameter.fields.get("specifiers") or ())
    return ReferenceSite(path, None if const else parameter.first.offset, last.end_offset)


class ConstReferenceParameter(ProvenFixer):
    """
        Pass an expensive parameter by reference to const (plan 28, C-31, `CPPCORE-F16` `by_value`): `std::string s`
        becomes `const std::string& s` in the definition and in every declaration of the function, in its file and in
        the other files of the project (a multi-file fix, C6). Refused: a function defined with a qualified name
        (`A::f`) whose declaration is not found, a body that may write to the parameter (an assignment, an increment,
        `>> s`, `&s`, a write through `s[i]`, a mutating member call, `swap` or `getline`), a function that may be
        virtual, a template, a function in `extern "C"`, overloads (another declaration with other parameters), a
        declaration whose parameter type differs, a use of the function that is not a call (its type changes), a file
        the index cannot list, a name a C file uses, and a parameter written with a macro, a directive, a comment or an
        attribute. The body may still alias the parameter with a global it changes (a silent change: review the fix).
        The proof: in each edited file, only `const` and `&` are inserted, one `&` per rewritten parameter.
        (ProvenFixer)

        Attributes
        ----------
        kind : str
            `const_reference_parameter`.
        description : str
            What the fix does.
        proofs : tuple[str, ...]
            `const_reference_only`.
    """

    kind = "const_reference_parameter"
    description = "Pass the parameter by reference to const, in the definition and every declaration."
    proofs = ("const_reference_only",)

    def propose(self, context: FixContext) -> tuple[Edit, ...]:
        """
            Insert `const ` and `&` in the parameter at the diagnostic and in the same parameter of every declaration.

            Parameters
            ----------
            context : FixContext
                File and diagnostic.

            Returns
            ----------
            tuple[Edit, ...]
                The insertions (those of other files carry their path), or none.
        """
        sites: tuple[ReferenceSite, ...] | None = self.plan(context, analysed(context))
        if sites is None:
            return ()
        edits: list[Edit] = []
        for site in sites:
            if site.const_offset is not None:
                edits.append(Edit(site.const_offset, site.const_offset, "const ", site.path))
            edits.append(Edit(site.reference_offset, site.reference_offset, "&", site.path))
        return tuple(sorted(edits, key=lambda edit: (edit.path, edit.start)))

    def plan(self, context: FixContext, unit: CppUnit) -> tuple[ReferenceSite, ...] | None:
        """
            The parameters the fix rewrites.

            Parameters
            ----------
            context : FixContext
                Context of the file of the diagnostic.
            unit : CppUnit
                Its unit.

            Returns
            ----------
            tuple[ReferenceSite, ...] | None
                The sites, or None when the fix is refused.
        """
        line, column = diagnostic_position(context)
        parameter: CppNode | None = innermost(unit, ("parameter",), line, column)
        function: CppNode | None = parameter.parent if parameter is not None else None
        if parameter is None or function is None or function.kind != "function_definition":
            return None
        fields: dict[str, Any] = parameter.fields
        name: str = str(fields.get("name") or "")
        body: Any = function.fields.get("body")
        if not name or fields.get("pointer") or fields.get("pack") or fields.get("array") or fields.get("function") or not isinstance(body, CppNode):
            return None
        if _may_be_virtual(function) or function.fields.get("template") or function.nearest("template_declaration", "linkage_specification",
                                                                                             "lambda"):
            return None
        if _writes(unit, body, name):
            return None
        position: int = parameters_of(function).index(parameter)
        key: str = _function_key(function)
        simple: str = str(function.fields.get("name") or "")
        signature: tuple[tuple[str, str, frozenset[str]], ...] = _signature(function)
        units: dict[str, CppUnit] = {context.source.path: unit}
        if context.project.available:
            others: dict[str, CppUnit] | None = self._naming_units(context, simple)
            if others is None:
                return None
            units.update(others)
        sites: list[ReferenceSite] = []
        for path, other in sorted(units.items()):
            for token in other.tokens:
                if token.kind == "identifier" and token.text == simple and not self._called_or_declared(other, token):
                    return None
            for node in other.nodes(*FUNCTION_DECLARATION_KINDS):
                if str(node.fields.get("name") or "") != simple or _function_key(node) != key:
                    continue
                if node.fields.get("friend") or _may_be_virtual(node) or _signature(node) != signature:
                    return None
                if node.kind == "function_definition" and node is not function:
                    return None
                site: ReferenceSite | None = _parameter_sites(other, node, position, "" if path == context.source.path else path)
                if site is None:
                    return None
                sites.append(site)
        if not sites or "::" in str(function.fields.get("qualified_name") or "") and len(sites) < 2:
            return None
        return tuple(sites)

    @staticmethod
    def _naming_units(context: FixContext, name: str) -> dict[str, CppUnit] | None:
        """
            Units of the other C++ files of the project that name a function.

            Parameters
            ----------
            context : FixContext
                Context of the file of the diagnostic.
            name : str
                Simple name of the function.

            Returns
            ----------
            dict[str, CppUnit] | None
                Units by path, or None when the index cannot list every file that names it, or a C file uses it.
        """
        index: Any = context.project.index()
        if index is None or context.project.is_used_outside(name):
            return None
        sources: dict[str, Any] = project_sources(context)
        units: dict[str, CppUnit] = {}
        for path, facts in index.data.get("facts", {}).items():
            references: Any = getattr(facts, "references", None)
            if references is None:
                return None
            if path == context.source.path or name not in references:
                continue
            if path not in sources:
                return None
            units[path] = analysed(dataclasses.replace(context, source=sources[path]))
        return units

    @staticmethod
    def _called_or_declared(unit: CppUnit, token: CppToken) -> bool:
        """
            Whether a token of the function's name is a call or a declarator (followed by `(`): any other use (`&f`,
            a function pointer) would see the type of the function change.

            Parameters
            ----------
            unit : CppUnit
                The unit.
            token : CppToken
                The token.

            Returns
            ----------
            bool
                True for a call or a declaration.
        """
        after: CppToken | None = syntax_after(unit, token)
        return not token.in_directive and after is not None and after.text == "("

    def prove(self, context: FixContext, before: CppUnit, after: CppUnit) -> str | None:
        """
            In the file of the context, only `const` and `&` are inserted, one `&` per parameter the plan rewrites in
            it, and no parse error is added.

            Parameters
            ----------
            context : FixContext
                Context of one file of the fix.
            before : CppUnit
                Unit before the fix.
            after : CppUnit
                Unit after the fix.

            Returns
            ----------
            str | None
                None when the proof holds, else the reason.
        """
        main: FixContext | None = diagnostic_context(context)
        if main is None:
            return "the file of the diagnostic is not in the project"
        sites: tuple[ReferenceSite, ...] | None = self.plan(main, before if main is context else analysed(main))
        if sites is None:
            return "the parameter cannot be rewritten"
        path: str = "" if main is context else context.source.path
        mine: list[ReferenceSite] = [site for site in sites if site.path == path]
        changes: tuple[list[str], list[str]] | None = token_changes(before, after)
        if changes is None or changes[0]:
            return "the fix removes a token or adds a parse error"
        expected: Counter[str] = Counter({"&": len(mine), "const": sum(1 for site in mine if site.const_offset is not None)})
        if Counter(changes[1]) != +expected:
            return "the fix inserts more than const and &"
        return None
