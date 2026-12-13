"""
    Declaration and statement fixers of the C++ addon (plan 28, section 8.2, M4), built on the declaration rewriter
    (CPP4) and the include insertion helper (CPP5). All are unsafe: `Widget w();` becomes `Widget w{};`
    (`cpp:vexing_parse`), `int a;` becomes `int a{};` (`cpp:value_initialize`), a trailing return type becomes a
    leading one (`cpp:leading_return_type`), a smart pointer built from `new` becomes `std::make_unique` or
    `std::make_shared` (`cpp:make_smart_pointer`), a definition in a header gets `inline` (`cpp:make_inline`), and a
    switch gets a `default:` case (`cpp:add_default_case`). Each one is a `ProvenFixer`: its proof runs on the fix alone
    before JCCS proposes it, and every case it cannot change without guessing gets no fix.
"""
from collections.abc import Iterable
from typing import Any

from jccs_api.fixers import Edit, FixContext
from jccs_cpp.fixers.common import ProvenFixer, analysed, diagnostic_position, innermost, is_header, project_paths, resolved_include
from jccs_cpp.fixers.declarations import clean_range, closing, declarator_end, parameter_list, specifier_start
from jccs_cpp.fixers.tokens import include_edits
from jccs_cpp.lexer import CppToken
from jccs_cpp.nodes import CppNode
from jccs_cpp.primitives.classes import base_name
from jccs_cpp.primitives.layout import leading, syntax_after, syntax_before
from jccs_cpp.unit import CppUnit
from jccs_cpp.verifier import token_changes


__all__ = ["AddDefaultCase", "LeadingReturnType", "MakeInline", "MakeSmartPointer", "ValueInitialize", "VexingParse"]


# Lowest C++ standard with `std::make_unique`.
MAKE_UNIQUE_STANDARD: int = 14

# Lowest C++ standard with inline variables.
INLINE_VARIABLE_STANDARD: int = 17

# Factory of each smart pointer `cpp:make_smart_pointer` rewrites.
FACTORIES: dict[str, str] = {"unique_ptr": "make_unique", "shared_ptr": "make_shared"}

# Header that declares the factories.
MEMORY_HEADER: str = "memory"

# Statements after which control never reaches the next label of a switch.
JUMP_KINDS: frozenset[str] = frozenset({"break", "return", "continue", "goto", "throw"})

# Tokens a trailing return type may not hold for `cpp:leading_return_type` (a function or array type, whose leading
# form puts the declarator inside the type).
UNMOVABLE_RETURN_TOKENS: frozenset[str] = frozenset({"(", "[", "decltype"})

# Declaration kinds `cpp:value_initialize` rewrites.
VARIABLE_KINDS: tuple[str, ...] = ("variable_declaration",)


def _tokens(unit: CppUnit, first: CppToken, last: CppToken) -> list[CppToken]:
    """
        Syntax tokens of a range, trivia aside.

        Parameters
        ----------
        unit : CppUnit
            The unit.
        first : CppToken
            First token.
        last : CppToken
            Last token (inclusive).

        Returns
        ----------
        list[CppToken]
            The tokens.
    """
    return [token for token in unit.tokens[first.index:last.index + 1] if not token.is_trivia]


def _changes_are(before: CppUnit, after: CppUnit, removed: Iterable[str], inserted: Iterable[str]) -> str | None:
    """
        Proof of an edit that removes and inserts known tokens only: the code tokens it removed and inserted are those,
        in any order, and no parse error is added.

        Parameters
        ----------
        before : CppUnit
            Unit before the fix.
        after : CppUnit
            Unit after the fix.
        removed : Iterable[str]
            Texts of the tokens the fix must remove.
        inserted : Iterable[str]
            Texts of the tokens the fix must insert.

        Returns
        ----------
        str | None
            None when the proof holds, else the reason.
    """
    changes: tuple[list[str], list[str]] | None = token_changes(before, after)
    if changes is None:
        return "the fix adds a parse error"
    if sorted(changes[0]) != sorted(removed) or sorted(changes[1]) != sorted(inserted):
        return f"the fix removes {changes[0]} and inserts {changes[1]}"
    return None


class VexingParse(ProvenFixer):
    """
        `Widget w();` becomes `Widget w{};` (`CPPCORE-ES23`): the parentheses declared a function, the braces
        value-initialise a variable. A declaration whose name is called later in its block (`w()`: a real function),
        and one with a comment, a directive or a macro body inside, are left alone. The proof: `(` and `)` removed, `{`
        and `}` inserted, nothing else.
        (ProvenFixer)

        Attributes
        ----------
        kind : str
            `vexing_parse`.
        description : str
            What the fix does.
        proofs : tuple[str, ...]
            `parentheses_to_braces`.
    """

    kind = "vexing_parse"
    description = "Write the empty initializer with braces."
    proofs = ("parentheses_to_braces",)

    def propose(self, context: FixContext) -> tuple[Edit, ...]:
        """
            Replace the empty parentheses after the name at the diagnostic by braces.

            Parameters
            ----------
            context : FixContext
                File and diagnostic.

            Returns
            ----------
            tuple[Edit, ...]
                Two edits, or none.
        """
        unit: CppUnit = analysed(context)
        line, column = diagnostic_position(context)
        node: CppNode | None = innermost(unit, ("function_declaration",), line, column)
        name: Any = node.fields.get("name_token") if node is not None else None
        if node is None or node.first is None or node.last is None or not isinstance(name, CppToken) or node.fields.get("scope") != "block":
            return ()
        if not clean_range(unit, node.first, node.last):
            return ()
        opening: CppToken | None = syntax_after(unit, name)
        close: CppToken | None = syntax_after(unit, opening) if opening is not None else None
        end: CppToken | None = syntax_after(unit, close) if close is not None else None
        if opening is None or close is None or end is None or (opening.value, close.value, end.value) != ("(", ")", ";"):
            return ()
        block: CppNode | None = node.nearest("block")
        if block is None or block.last is None:
            return ()
        for token in unit.tokens[end.index + 1:block.last.index]:
            following: CppToken | None = syntax_after(unit, token) if token.kind == "identifier" and token.text == name.text else None
            if following is not None and following.value == "(":
                return ()
        return (Edit(opening.offset, opening.end_offset, "{"), Edit(close.offset, close.end_offset, "}"))

    def prove(self, context: FixContext, before: CppUnit, after: CppUnit) -> str | None:
        """
            `(` and `)` became `{` and `}`, nothing else changed.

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
        return _changes_are(before, after, ("(", ")"), ("{", "}"))


class ValueInitialize(ProvenFixer):
    """
        `int a;` becomes `int a{};` (`CPPCORE-ES20`, `CPPGOOGLE-S9`): the variable is value-initialised, so an
        indeterminate value becomes zero (a class type is default-constructed as before, an aggregate gets its members
        zeroed). For Google S9 it meets only the letter of the rule (initialise at the declaration); moving the
        declaration to its first use stays a choice for the reader. Arrays, `auto`, structured bindings, `extern`
        declarations, function pointers, a declaration in a `for` or a condition, and one with a comment, a directive or
        a macro body inside are left alone. The proof: `{` and `}` are the only tokens inserted.
        (ProvenFixer)

        Attributes
        ----------
        kind : str
            `value_initialize`.
        description : str
            What the fix does.
        proofs : tuple[str, ...]
            `inserted_braces_only`.
    """

    kind = "value_initialize"
    description = "Value-initialize the variable."
    proofs = ("inserted_braces_only",)

    def propose(self, context: FixContext) -> tuple[Edit, ...]:
        """
            Insert `{}` after the declarator at the diagnostic.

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
        line, column = diagnostic_position(context)
        declaration: CppNode | None = innermost(unit, VARIABLE_KINDS, line, column)
        if declaration is None or declaration.first is None or declaration.last is None or declaration.last.value != ";":
            return ()
        if declaration.parent is None or declaration.parent.kind not in ("block", "file", "namespace_definition"):
            return ()
        if not clean_range(unit, declaration.first, declaration.last) or "extern" in declaration.fields.get("storage", frozenset()):
            return ()
        if "auto" in str(declaration.fields.get("type") or "").split():
            return ()
        declarator: CppNode | None = next((child for child in declaration.children if child.kind == "declarator" and (child.line, child.column) <= (line, column) <= (child.end_line, child.end_column)), None)
        if (declarator is None or declarator.last is None or declarator.fields.get("initializer") is not None or declarator.fields.get("array")
                or declarator.fields.get("bindings") or declarator.fields.get("function_pointer") or declarator.fields.get("reference")):
            return ()
        following: CppToken | None = syntax_after(unit, declarator.last)
        if following is None or following.value not in (",", ";"):
            return ()
        return (Edit(declarator.last.end_offset, declarator.last.end_offset, "{}"),)

    def prove(self, context: FixContext, before: CppUnit, after: CppUnit) -> str | None:
        """
            `{` and `}` inserted, nothing removed.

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
        return _changes_are(before, after, (), ("{", "}"))


class LeadingReturnType(ProvenFixer):
    """
        `auto Add(int x, int y) -> int {` becomes `int Add(int x, int y) {` (`CPPGOOGLE-F3`): the trailing return type
        replaces `auto`, attributes and other specifiers kept. A return type holding `(`, `[` or `decltype`, one that
        names a parameter, a member function defined outside its class (the type may be a member type of the class),
        a function whose `auto` is not a plain decl-specifier, and a declaration with a comment, a directive or a macro
        body in its head are left alone. The proof: `auto` and `->` removed, the other tokens moved.
        (ProvenFixer)

        Attributes
        ----------
        kind : str
            `leading_return_type`.
        description : str
            What the fix does.
        proofs : tuple[str, ...]
            `moved_return_type`.
    """

    kind = "leading_return_type"
    description = "Write the return type before the function name."
    proofs = ("moved_return_type",)

    def propose(self, context: FixContext) -> tuple[Edit, ...]:
        """
            Move the trailing return type of the function at the diagnostic in place of its `auto`.

            Parameters
            ----------
            context : FixContext
                File and diagnostic.

            Returns
            ----------
            tuple[Edit, ...]
                Two edits, or none.
        """
        unit: CppUnit = analysed(context)
        line, column = diagnostic_position(context)
        function: CppNode | None = innermost(unit, ("function_definition", "function_declaration"), line, column)
        name: Any = function.fields.get("name_token") if function is not None else None
        if function is None or function.first is None or not isinstance(name, CppToken) or "::" in str(function.fields.get("qualified_name") or ""):
            return ()
        parameters: tuple[CppToken, CppToken] | None = parameter_list(unit, function)
        end: tuple[CppToken, CppToken] | None = declarator_end(unit, function)
        if parameters is None or end is None or not clean_range(unit, function.first, end[0]):
            return ()
        arrow: CppToken | None = next((token for token in _tokens(unit, parameters[1], end[0]) if token.value == "->"), None)
        if arrow is None or arrow is end[0]:
            return ()
        moved: list[CppToken] = _tokens(unit, syntax_after(unit, arrow) or arrow, end[0])
        parameter_names: set[str] = {str(item.name) for item in function.fields.get("parameters", ()) if isinstance(item, CppNode) and item.name}
        if not moved or any(token.text in UNMOVABLE_RETURN_TOKENS or token.text in parameter_names for token in moved):
            return ()
        specifiers: list[CppToken] = []
        token: CppToken | None = specifier_start(unit, function.first)
        while token is not None and token.index < name.index:
            specifiers.append(token)
            token = syntax_after(unit, token)
        autos: list[CppToken] = [item for item in specifiers if item.text == "auto"]
        if len(autos) != 1 or syntax_after(unit, autos[0]) is not name:
            return ()
        text: str = context.source.text
        type_text: str = text[moved[0].offset:moved[-1].end_offset]
        before_arrow: CppToken | None = syntax_before(unit, arrow)
        if before_arrow is None:
            return ()
        return (Edit(autos[0].offset, autos[0].end_offset, type_text), Edit(before_arrow.end_offset, moved[-1].end_offset, ""))

    def prove(self, context: FixContext, before: CppUnit, after: CppUnit) -> str | None:
        """
            `auto` and `->` removed, the return type tokens moved, nothing else changed.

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
        rest: list[str] = list(changes[0])
        for item in ("auto", "->", *changes[1]):
            if item not in rest:
                return f"the fix removes {changes[0]} and inserts {changes[1]}"
            rest.remove(item)
        return None if not rest else f"the fix removes {changes[0]} and inserts {changes[1]}"


def _new_parts(unit: CppUnit, node: CppNode) -> tuple[str, str] | None:
    """
        Type and arguments of a `new` expression (`new T(a, b)` gives `T` and `a, b`; `new T` gives `T` and "").

        Parameters
        ----------
        unit : CppUnit
            The unit.
        node : CppNode
            The `new_expression`.

        Returns
        ----------
        tuple[str, str] | None
            The texts, or None for an array, a braced initialiser or a form it cannot read.
    """
    if node.first is None or node.last is None or node.first.text != "new" or node.fields.get("array") or node.fields.get("placement"):
        return None
    text: str = unit.source.text
    depth: int = 0
    token: CppToken | None = syntax_after(unit, node.first)
    start: CppToken | None = token
    while token is not None and token.index <= node.last.index:
        if token.value == "<":
            depth += 1
        elif token.value in (">", ">>"):
            depth -= 1 if token.value == ">" else 2
        elif depth <= 0 and token.value in ("{", "["):
            return None
        elif depth <= 0 and token.value == "(" and token is not start:
            close: CppToken | None = closing(unit, token)
            if close is not node.last:
                return None
            return text[start.offset:token.offset].strip(), text[token.end_offset:close.offset].strip()  # type: ignore[union-attr]
        token = syntax_after(unit, token)
    if start is None:
        return None
    return text[start.offset:node.last.end_offset].strip(), ""


def _private_constructors(unit: CppUnit, type_text: str) -> bool:
    """
        Whether the file defines the class of a type with a constructor that is not public (a factory cannot call it).

        Parameters
        ----------
        unit : CppUnit
            The unit.
        type_text : str
            The type of the `new` expression.

        Returns
        ----------
        bool
            True when such a constructor exists.
    """
    name: str = base_name(type_text)
    for owner in unit.nodes("class_definition"):
        if owner.fields.get("name") != name:
            continue
        for child in owner.children:
            if child.fields.get("role") == "constructor" and child.fields.get("access", "public") != "public" and not child.fields.get("delete"):
                return True
    return False


class MakeSmartPointer(ProvenFixer):
    """
        A smart pointer built from `new` becomes its factory (`CPPCORE-R22`, `CPPCORE-R23`):
        `std::unique_ptr<T> p(new T(a));` becomes `std::unique_ptr<T> p = std::make_unique<T>(a);`, and
        `std::shared_ptr<T>(new T)` becomes `std::make_shared<T>()`, with `#include <memory>` added when the file lacks it
        (CPP5). `make_shared` allocates the object and its control block together (the memory is released with the last
        weak pointer), and `new T` default-initialises where the factory value-initialises. A custom deleter, `new T[n]`,
        `new T{...}`, a placement `new`, a class of the file with a constructor that is not public, `make_unique` below
        C++14, and an expression with a comment, a directive or a macro body inside are left alone. The proof: one `new`
        removed, the factory, no parse error added.
        (ProvenFixer)

        Attributes
        ----------
        kind : str
            `make_smart_pointer`.
        description : str
            What the fix does.
        proofs : tuple[str, ...]
            `smart_pointer_factory`.
    """

    kind = "make_smart_pointer"
    description = "Build the smart pointer with its factory."
    proofs = ("smart_pointer_factory",)

    def propose(self, context: FixContext) -> tuple[Edit, ...]:
        """
            Rewrite the smart pointer construction around the `new` at the diagnostic.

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
        line, column = diagnostic_position(context)
        node: CppNode | None = next((item for item in unit.nodes("new_expression") if (item.line, item.column) == (line, column)), None)
        parts: tuple[str, str] | None = _new_parts(unit, node) if node is not None else None
        if node is None or parts is None or _private_constructors(unit, parts[0]):
            return ()
        parent: CppNode | None = node.parent
        if parent is not None and parent.kind == "braced_init":
            parent = parent.parent
        if parent is None or parent.first is None or parent.last is None or not clean_range(unit, parent.first, parent.last):
            return ()
        if parent.kind == "call":
            pointer: str = str(parent.fields.get("name") or "")
            if len(parent.fields.get("arguments", ())) != 1:
                return ()
            edit: Edit | None = self._factory_edit(pointer, parts, parent.first.offset, parent.last.end_offset, "")
        elif parent.kind == "initializer" and parent.fields.get("style") != "=" and parent.parent is not None and parent.parent.parent is not None:
            declaration: CppNode = parent.parent.parent
            pointer = str(declaration.fields.get("type") or "")
            if [child for child in parent.children if child.kind != "comment"] != [node] or len([child for child in declaration.children if child.kind == "declarator"]) != 1:
                return ()
            edit = self._factory_edit(pointer, parts, parent.first.offset, parent.last.end_offset, " = ")
        else:
            return ()
        if edit is None or (FACTORIES.get(base_name(pointer)) == "make_unique" and unit.standard < MAKE_UNIQUE_STANDARD):
            return ()
        include: tuple[Edit, ...] | None = include_edits(context, unit, MEMORY_HEADER, True)
        if include is None:
            return ()
        return (*include, edit)

    @staticmethod
    def _factory_edit(pointer: str, parts: tuple[str, str], start: int, end: int, prefix: str) -> Edit | None:
        """
            Edit writing the factory call in place of a construction.

            Parameters
            ----------
            pointer : str
                Spelling of the smart pointer type (`std::unique_ptr<T>`).
            parts : tuple[str, str]
                Type and arguments of the `new` expression.
            start : int
                Start offset of the replaced text.
            end : int
                End offset of the replaced text.
            prefix : str
                Text written before the call (` = ` for an initialiser).

            Returns
            ----------
            Edit | None
                The edit, or None when the type is not a smart pointer.
        """
        template: str = pointer.split("<", 1)[0].strip()
        simple: str = template.rsplit("::", 1)[-1]
        factory: str | None = FACTORIES.get(simple)
        if factory is None or "<" not in pointer:
            return None
        qualifier: str = template[:len(template) - len(simple)]
        return Edit(start, end, f"{prefix}{qualifier}{factory}<{parts[0]}>({parts[1]})")

    def prove(self, context: FixContext, before: CppUnit, after: CppUnit) -> str | None:
        """
            One `new` removed, a factory inserted, no parse error added.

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
        if changes[0].count("new") != 1 or "new" in changes[1] or not set(changes[1]) & set(FACTORIES.values()):
            return f"the fix removes {changes[0]} and inserts {changes[1]}"
        return None


class MakeInline(ProvenFixer):
    """
        `inline ` before a function or a namespace-scope variable a header defines (`CPPCORE-SF2`): the definition may
        then appear in every file that includes the header. The guideline also allows moving the definition to a source
        file; the fix chooses `inline`. Inline variables need C++17. A definition inside `extern "C"` (a header shared
        with C), a declaration split by a directive or a macro, and a template are left alone. The proof: `inline` is the
        only token inserted.
        (ProvenFixer)

        Attributes
        ----------
        kind : str
            `make_inline`.
        description : str
            What the fix does.
        proofs : tuple[str, ...]
            `inserted_inline_only`.
    """

    kind = "make_inline"
    description = "Declare the definition inline."
    proofs = ("inserted_inline_only",)

    def propose(self, context: FixContext) -> tuple[Edit, ...]:
        """
            Insert `inline ` before the first decl-specifier of the definition at the diagnostic.

            Parameters
            ----------
            context : FixContext
                File and diagnostic.

            Returns
            ----------
            tuple[Edit, ...]
                One insertion, or none.
        """
        if not is_header(context):
            return ()
        unit: CppUnit = analysed(context)
        line, column = diagnostic_position(context)
        node: CppNode | None = innermost(unit, ("function_definition", "variable_declaration"), line, column)
        if node is None or node.first is None or node.last is None or node.nearest("linkage_specification", "template_declaration") is not None:
            return ()
        if node.kind == "variable_declaration" and unit.standard < INLINE_VARIABLE_STANDARD:
            return ()
        body: Any = node.fields.get("body")
        head_end: CppToken = body.first if isinstance(body, CppNode) and body.first is not None else node.last
        if not clean_range(unit, node.first, head_end, comments=True) or "inline" in node.fields.get("specifiers", frozenset()):
            return ()
        start: CppToken | None = specifier_start(unit, node.first)
        if start is None or start.in_macro_body:
            return ()
        return (Edit(start.offset, start.offset, "inline "),)

    def prove(self, context: FixContext, before: CppUnit, after: CppUnit) -> str | None:
        """
            `inline` inserted, nothing removed.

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
        return _changes_are(before, after, (), ("inline",))


def _known_enums(context: FixContext, unit: CppUnit) -> tuple[frozenset[str], frozenset[str]]:
    """
        Enumerations the file can see: those of the file and of the project headers it includes (directly).

        Parameters
        ----------
        context : FixContext
            The context.
        unit : CppUnit
            Unit of the file.

        Returns
        ----------
        tuple[frozenset[str], frozenset[str]]
            (enumeration names, enumerator names).
    """
    units: list[Any] = [unit]
    project: Any = getattr(context, "project", None)
    if project is not None and project.available:
        paths: frozenset[str] = project_paths(context)
        for include in unit.nodes("include"):
            path: str | None = resolved_include(context, str(include.fields.get("target", "")), paths=paths)
            other: Any = project.unit(path) if path is not None else None
            if other is not None and hasattr(other, "nodes"):
                units.append(other)
    names: set[str] = set()
    enumerators: set[str] = set()
    for item in units:
        for enumeration in item.nodes("enum_definition"):
            names.add(str(enumeration.fields.get("name") or ""))
            enumerators.update(str(child.name) for child in enumeration.children if child.kind == "enumerator")
    return frozenset(names - {""}), frozenset(enumerators)


def _switch_on_enum(context: FixContext, unit: CppUnit, switch: CppNode, block: CppNode) -> bool:
    """
        Whether a switch tests a value of a known enumeration: a case label names one of its enumerators, or the tested
        name is declared with its type (a `default:` would silence `-Wswitch`).

        Parameters
        ----------
        context : FixContext
            The context.
        unit : CppUnit
            The unit.
        switch : CppNode
            The switch.
        block : CppNode
            Its body.

        Returns
        ----------
        bool
            True when the switch may be on an enumeration.
    """
    names, enumerators = _known_enums(context, unit)
    for case in (child for child in block.children if child.kind == "case"):
        value: Any = case.fields.get("value")
        if isinstance(value, CppNode) and value.kind in ("identifier", "qualified_name") and base_name(str(value.name or "")) in enumerators:
            return True
    condition: Any = switch.fields.get("condition")
    tested: str = str(condition.name or "") if isinstance(condition, CppNode) and condition.kind == "identifier" else ""
    function: CppNode | None = switch.nearest("function_definition", "lambda")
    if not tested or function is None:
        return not isinstance(condition, CppNode) or condition.kind != "identifier"
    for item in function.walk():
        if item.kind in ("parameter", "variable_declaration") and tested in (item.fields.get("names") or (item.name,)):
            words: list[str] = str(item.fields.get("type") or "").replace("::", " ").split()
            if any(word in names for word in words):
                return True
    return False


class AddDefaultCase(ProvenFixer):
    """
        `default:` and `break;` at the end of a switch without a default case (`CPPGOOGLE-X14`), at the indentation of
        its case labels and of their statements. A switch on a value of an enumeration of the file or of the project
        headers it includes (a `default:` would silence `-Wswitch`), on an expression that is not a name, a switch whose
        last case falls through to its end, a closing brace that shares its line, and a switch with a directive or a
        macro body inside are left alone. The proof: `default`, `:`, `break` and `;` are the only tokens inserted.
        (ProvenFixer)

        Attributes
        ----------
        kind : str
            `add_default_case`.
        description : str
            What the fix does.
        proofs : tuple[str, ...]
            `inserted_default_only`.
    """

    kind = "add_default_case"
    description = "Add a default case to the switch."
    proofs = ("inserted_default_only",)

    def propose(self, context: FixContext) -> tuple[Edit, ...]:
        """
            Insert the default case before the closing brace of the switch at the diagnostic.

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
        line, column = diagnostic_position(context)
        switch: CppNode | None = innermost(unit, ("switch",), line, column)
        block: Any = switch.fields.get("body") if switch is not None else None
        if switch is None or switch.first is None or not isinstance(block, CppNode) or block.kind != "block" or block.first is None or block.last is None:
            return ()
        if not clean_range(unit, switch.first, block.last, comments=True):
            return ()
        items: list[CppNode] = [child for child in block.children if child.kind != "comment"]
        labels: list[CppNode] = [child for child in items if child.kind == "case"]
        if not labels or any(child.kind == "default" for child in items) or items[-1].kind not in JUMP_KINDS and not self._throws(items[-1]):
            return ()
        if _switch_on_enum(context, unit, switch, block):
            return ()
        if context.source.text[context.source.lines[block.last.line - 1].start:block.last.offset].strip():
            return ()
        label_indent: str = leading(unit, labels[-1].line)
        statement: CppNode | None = next((child for child in items if child.line > labels[-1].line), None)
        body_indent: str = leading(unit, statement.line) if statement is not None else label_indent + context.indent.step
        start: int = context.source.lines[block.last.line - 1].start
        return (Edit(start, start, f"{label_indent}default:{context.eol}{body_indent}break;{context.eol}"),)

    @staticmethod
    def _throws(node: CppNode) -> bool:
        """
            Whether a statement is a `throw` expression statement.

            Parameters
            ----------
            node : CppNode
                The statement.

            Returns
            ----------
            bool
                True for `throw ...;`.
        """
        return node.kind == "expression_statement" and node.first is not None and node.first.text == "throw"

    def prove(self, context: FixContext, before: CppUnit, after: CppUnit) -> str | None:
        """
            `default`, `:`, `break` and `;` inserted, nothing removed.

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
        return _changes_are(before, after, (), ("default", ":", "break", ";"))
