"""
    Statement and linkage fixers of the C++ addon (plan 28, section 8.2, M6). All are unsafe: `[[fallthrough]];` at the
    end of a case that falls into the next label (`cpp:mark_fallthrough`), `constinit` on a namespace-scope
    `thread_local` variable (`cpp:add_constinit`), `static` namespace-scope functions and variables moved into an
    unnamed namespace (`cpp:unnamed_namespace`), and an index loop rewritten as a range-for (`cpp:range_for`). Each one
    is a `ProvenFixer` whose proof is the exact multiset of code tokens the edit removes and inserts
    (`common.token_delta`); every case it cannot change without guessing gets no fix.
"""
import re
from collections.abc import Iterable, Sequence
from typing import Any

from jccs_api.fixers import Edit, FixContext
from jccs_cpp.fixers.common import ProvenFixer, analysed, diagnostic_position, innermost, is_header, token_delta
from jccs_cpp.fixers.declarations import clean_range
from jccs_cpp.fixers.includes import conditional_depth
from jccs_cpp.lexer import CppToken, keywords_of
from jccs_cpp.nodes import CppNode
from jccs_cpp.primitives.expressions import ends_case, loop_container, modified_names, switch_sections
from jccs_cpp.primitives.layout import leading, syntax_after
from jccs_cpp.unit import CppUnit


__all__ = ["AddConstinit", "MarkFallthrough", "RangeFor", "UnnamedNamespace"]


# Lowest C++ standard with the `[[fallthrough]]` attribute.
FALLTHROUGH_STANDARD: int = 17

# Lowest C++ standard with the `constinit` specifier.
CONSTINIT_STANDARD: int = 20

# Tokens of the fallthrough statement `cpp:mark_fallthrough` inserts.
FALLTHROUGH_TOKENS: tuple[str, ...] = ("[", "[", "fallthrough", "]", "]", ";")

# Text of that statement.
FALLTHROUGH_TEXT: str = "[[fallthrough]];"

# Default value of the `constinit_macros` argument of CPPGOOGLE-S8.
DEFAULT_CONSTINIT_MACROS: tuple[str, ...] = ("ABSL_CONST_INIT",)

# Declaration kinds `cpp:unnamed_namespace` moves.
LINKAGE_KINDS: tuple[str, ...] = ("function_definition", "function_declaration", "variable_declaration")

# Parents whose `static` children have namespace scope.
NAMESPACE_PARENTS: frozenset[str] = frozenset({"file", "namespace_definition"})

# Element types a range-for cannot bind with `auto&` (proxy references).
PROXY_TYPES: re.Pattern[str] = re.compile(r"vector\s*<\s*bool\s*>|bitset\s*<")

# Element name used when the container name gives no singular.
DEFAULT_ELEMENT_NAMES: tuple[str, ...] = ("item", "element")

# Operators whose operand an element use writes to (the loop then binds `auto&`, not `const auto&`).
WRITING_UNARY: frozenset[str] = frozenset({"++", "--"})


def _code(unit: CppUnit, first: CppToken, last: CppToken) -> list[str]:
    """
        Texts of the code tokens of a range (comments, whitespace and newlines aside).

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
        list[str]
            The texts.
    """
    return [token.text for token in unit.tokens[first.index:last.index + 1] if token.is_significant]


def _line_end(context: FixContext, unit: CppUnit, last: CppToken) -> int | None:
    """
        Offset of the end of the line of a token (before its line break), when only whitespace or a `//` comment follows
        the token on that line.

        Parameters
        ----------
        context : FixContext
            The context.
        unit : CppUnit
            The unit.
        last : CppToken
            The token.

        Returns
        ----------
        int | None
            The offset, or None when code or a block comment follows it.
    """
    for token in unit.tokens[last.index + 1:]:
        if token.line != last.end_line or token.kind == "newline":
            break
        if token.kind == "whitespace":
            continue
        if token.kind == "comment" and token.text.startswith("//"):
            continue
        return None
    line: Any = context.source.lines[last.end_line - 1]
    return int(line.start + len(line.text))


def _starts_line(context: FixContext, token: CppToken) -> bool:
    """
        Whether only whitespace precedes a token on its line.

        Parameters
        ----------
        context : FixContext
            The context.
        token : CppToken
            The token.

        Returns
        ----------
        bool
            True when the token is the first of its line.
    """
    line: Any = context.source.lines[token.line - 1]
    return not context.source.text[line.start:token.offset].strip()


class MarkFallthrough(ProvenFixer):
    """
        `[[fallthrough]];` on its own line at the end of a non-empty case that falls into the next label (`CPPCORE-ES78`,
        `CPPGOOGLE-X14`), at the indentation of the last statement of the case. The finding may be a missing `break`:
        the fix states the fallthrough the code already has, and each one is to be reviewed. Only from C++17 (the
        project standard); a case whose last statement shares its line with code or a block comment, and a case with a
        directive or a macro body inside, are left alone. The proof: `[[fallthrough]];` is the only code inserted.
        (ProvenFixer)

        Attributes
        ----------
        kind : str
            `mark_fallthrough`.
        description : str
            What the fix does.
        proofs : tuple[str, ...]
            `inserted_fallthrough_only`.
    """

    kind = "mark_fallthrough"
    description = "Mark the fallthrough with [[fallthrough]];."
    proofs = ("inserted_fallthrough_only",)

    def propose(self, context: FixContext) -> tuple[Edit, ...]:
        """
            Insert `[[fallthrough]];` after the last statement of the case before the label at the diagnostic.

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
        if unit.standard < FALLTHROUGH_STANDARD:
            return ()
        line, column = diagnostic_position(context)
        label: CppNode | None = innermost(unit, ("case", "default"), line, column)
        block: CppNode | None = label.parent if label is not None else None
        if label is None or block is None or block.kind != "block" or label.first is None:
            return ()
        sections: list[tuple[list[CppNode], list[CppNode]]] = switch_sections(block)
        position: int | None = next((index for index, (labels, _) in enumerate(sections) if labels and labels[0] is label), None)
        if not position:
            return ()
        statements: list[CppNode] = sections[position - 1][1]
        if not statements or ends_case(statements[-1]) or statements[0].first is None or statements[-1].last is None:
            return ()
        if not clean_range(unit, statements[0].first, label.first, comments=True):
            return ()
        end: int | None = _line_end(context, unit, statements[-1].last)
        if end is None:
            return ()
        indent: str = leading(unit, statements[-1].line)
        return (Edit(end, end, f"{context.eol}{indent}{FALLTHROUGH_TEXT}"),)

    def prove(self, context: FixContext, before: CppUnit, after: CppUnit) -> str | None:
        """
            `[[fallthrough]];` inserted, nothing removed.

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
        return token_delta(before, after, (), FALLTHROUGH_TOKENS)


def _macros_in_use(context: FixContext, names: Iterable[str]) -> bool:
    """
        Whether one of some macro names is spelled in the file or in another file of the project.

        Parameters
        ----------
        context : FixContext
            The context.
        names : Iterable[str]
            The macro names.

        Returns
        ----------
        bool
            True when one of them appears as a word.
    """
    words: list[str] = [name for name in names if name]
    if not words:
        return False
    pattern: re.Pattern[str] = re.compile(r"\b(?:" + "|".join(re.escape(word) for word in words) + r")\b")
    texts: list[str] = [context.source.text]
    project: Any = getattr(context, "project", None)
    if project is not None and project.available:
        texts.extend(file.text for file in project.files("cpp"))
    return any(pattern.search(text) for text in texts)


def _macro_list(value: Any) -> tuple[str, ...]:
    """
        Macro names of the `constinit_macros` argument (a list or a comma-separated text; the default when unset).

        Parameters
        ----------
        value : Any
            The bound argument.

        Returns
        ----------
        tuple[str, ...]
            The names.
    """
    if value is None:
        return DEFAULT_CONSTINIT_MACROS
    items: Sequence[Any] = value if isinstance(value, (list, tuple, frozenset, set)) else str(value).split(",")
    return tuple(str(item).strip() for item in items if str(item).strip())


class AddConstinit(ProvenFixer):
    """
        `constinit ` before a namespace-scope `thread_local` variable, or an `inline` one of class scope
        (`CPPGOOGLE-S8`): a dynamic initialiser then stops compiling (never a silent change). Only from C++20 (the
        project standard). An `extern` declaration, a class-scope declaration that is not `inline` (`constinit` would
        also be needed on its definition), a declaration with a directive or a macro body inside, and every declaration
        of a project where one of the `constinit_macros` is in use (the project chose its macro) are left alone. The
        proof: `constinit` is the only token inserted.
        (ProvenFixer)

        Attributes
        ----------
        kind : str
            `add_constinit`.
        description : str
            What the fix does.
        proofs : tuple[str, ...]
            `inserted_constinit_only`.
    """

    kind = "add_constinit"
    description = "Declare the thread_local variable constinit."
    proofs = ("inserted_constinit_only",)

    def propose(self, context: FixContext) -> tuple[Edit, ...]:
        """
            Insert `constinit ` before the declaration at the diagnostic.

            Parameters
            ----------
            context : FixContext
                File, diagnostic and check parameters.

            Returns
            ----------
            tuple[Edit, ...]
                One insertion, or none.
        """
        unit: CppUnit = analysed(context)
        if unit.standard < CONSTINIT_STANDARD:
            return ()
        line, column = diagnostic_position(context)
        node: CppNode | None = innermost(unit, ("variable_declaration", "field_declaration"), line, column)
        if node is None or node.first is None or node.last is None:
            return ()
        specifiers: frozenset[str] = frozenset(node.fields.get("specifiers") or ())
        scope: str = str(node.fields.get("scope", ""))
        if "thread_local" not in specifiers or specifiers & {"constinit", "constexpr", "extern"} or scope not in ("file", "namespace", "class"):
            return ()
        if scope == "class" and "inline" not in specifiers:
            return ()
        if any(child.kind == "macro_specifier" for child in node.children) or not clean_range(unit, node.first, node.last, comments=True):
            return ()
        if _macros_in_use(context, _macro_list(context.parameters.get("constinit_macros"))):
            return ()
        anchor: CppToken | None = node.first
        if anchor.value == "[":
            anchor = next((token for token in unit.tokens[node.first.index:node.last.index + 1] if token.text == "thread_local"), None)
        if anchor is None:
            return ()
        return (Edit(anchor.offset, anchor.offset, "constinit "),)

    def prove(self, context: FixContext, before: CppUnit, after: CppUnit) -> str | None:
        """
            `constinit` inserted, nothing removed.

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
        return token_delta(before, after, (), ("constinit",))


def _static_token(unit: CppUnit, node: CppNode) -> CppToken | None:
    """
        The `static` specifier of a declaration (before its first name).

        Parameters
        ----------
        unit : CppUnit
            The unit.
        node : CppNode
            A function or variable declaration.

        Returns
        ----------
        CppToken | None
            The token, or None.
    """
    if node.first is None or node.last is None:
        return None
    names: list[CppToken] = [item for item in (node.fields.get("name_token"),) if isinstance(item, CppToken)]
    names += [child.fields["name_token"] for child in node.children if child.kind == "declarator" and isinstance(child.fields.get("name_token"), CppToken)]
    stop: int = min((token.index for token in names), default=node.last.index)
    return next((token for token in unit.tokens[node.first.index:stop] if token.kind == "keyword" and token.text == "static"), None)


def _is_static_item(node: CppNode) -> bool:
    """
        Whether a node is a `static` function or variable of namespace scope.

        Parameters
        ----------
        node : CppNode
            The node.

        Returns
        ----------
        bool
            True for the declarations `cpp:unnamed_namespace` moves.
    """
    return node.kind in LINKAGE_KINDS and "static" in (node.fields.get("storage") or ()) and node.fields.get("scope") in ("file", "namespace")


def _declared_names(node: CppNode) -> set[str]:
    """
        Names a declaration introduces.

        Parameters
        ----------
        node : CppNode
            A function or variable declaration.

        Returns
        ----------
        set[str]
            The names.
    """
    if node.kind == "variable_declaration":
        return {str(name) for name in node.fields.get("names") or (node.name,) if name}
    return {str(node.name)} if node.name else set()


class UnnamedNamespace(ProvenFixer):
    """
        `static` namespace-scope functions and variables of a source file moved into an unnamed namespace, `static`
        dropped (`CPPCORE-SF22`): the run of consecutive `static` declarations (comments between them included) around
        the diagnostic gets one `namespace {` line before it and one `}` line after it, in declaration order. Headers,
        a declaration inside a conditional block, a run with a directive or a macro body inside, a run that does not
        start or end its lines, a declaration inside `extern "C"`, and a name also declared outside the run in the file
        (a declaration without `static` would then name another entity) are left alone. The proof: the `static`
        specifiers removed, `namespace`, `{` and `}` inserted, nothing else.
        (ProvenFixer)

        Attributes
        ----------
        kind : str
            `unnamed_namespace`.
        description : str
            What the fix does.
        proofs : tuple[str, ...]
            `internal_linkage_kept`.
    """

    kind = "unnamed_namespace"
    description = "Move the static declarations into an unnamed namespace."
    proofs = ("internal_linkage_kept",)

    def _run(self, context: FixContext, unit: CppUnit) -> list[CppNode] | None:
        """
            The run of `static` declarations around the diagnostic, when it can move.

            Parameters
            ----------
            context : FixContext
                File and diagnostic.
            unit : CppUnit
                Its unit.

            Returns
            ----------
            list[CppNode] | None
                The declarations, in order, or None.
        """
        if is_header(context):
            return None
        line, column = diagnostic_position(context)
        node: CppNode | None = innermost(unit, LINKAGE_KINDS, line, column)
        parent: CppNode | None = node.parent if node is not None else None
        if node is None or parent is None or parent.kind not in NAMESPACE_PARENTS or not _is_static_item(node):
            return None
        siblings: list[CppNode] = list(parent.children)
        position: int = next(index for index, child in enumerate(siblings) if child is node)
        first: int = position
        while first > 0 and (_is_static_item(siblings[first - 1]) or (siblings[first - 1].kind == "comment" and first > 1 and _is_static_item(siblings[first - 2]))):
            first -= 1
        last: int = position
        while last + 1 < len(siblings) and (_is_static_item(siblings[last + 1]) or (siblings[last + 1].kind == "comment" and last + 2 < len(siblings)
                                                                                    and _is_static_item(siblings[last + 2]))):
            last += 1
        run: list[CppNode] = siblings[first:last + 1]
        if any(item.first is None or item.last is None for item in run):
            return None
        if not clean_range(unit, run[0].first, run[-1].last, comments=True) or conditional_depth(unit, run[0].first) > 0:  # type: ignore[arg-type]
            return None
        names: set[str] = set().union(*(_declared_names(item) for item in run if item.kind != "comment"))
        inside: set[int] = {id(item) for item in run}
        for other in unit.nodes(*LINKAGE_KINDS, "class_definition", "enum_definition", "alias_declaration", "typedef"):
            if (id(other) not in inside and other.fields.get("scope") not in ("block", "class") and other.nearest(*LINKAGE_KINDS) is None
                    and _declared_names(other) & names):
                return None
        return run

    def propose(self, context: FixContext) -> tuple[Edit, ...]:
        """
            Drop each `static` of the run and wrap the run in `namespace {` ... `}`.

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
        run: list[CppNode] | None = self._run(context, unit)
        if not run or not _starts_line(context, run[0].first):  # type: ignore[arg-type]
            return ()
        end: int | None = _line_end(context, unit, run[-1].last)  # type: ignore[arg-type]
        if end is None:
            return ()
        edits: list[Edit] = []
        for item in run:
            if item.kind == "comment":
                continue
            static: CppToken | None = _static_token(unit, item)
            following: CppToken | None = unit.tokens[static.index + 1] if static is not None and static.index + 1 < len(unit.tokens) else None
            if static is None or following is None or following.kind != "whitespace" or following.line != static.line:
                return ()
            edits.append(Edit(static.offset, following.end_offset, ""))
        indent: str = leading(unit, run[0].line)
        start: int = int(context.source.lines[run[0].line - 1].start)
        edits.append(Edit(start, start, f"{indent}namespace {{{context.eol}"))
        edits.append(Edit(end, end, f"{context.eol}{indent}}}"))
        return tuple(edits)

    def prove(self, context: FixContext, before: CppUnit, after: CppUnit) -> str | None:
        """
            Every `static` of the run removed, `namespace`, `{` and `}` inserted.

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
        run: list[CppNode] | None = self._run(context, before)
        if not run:
            return "no static declaration to move"
        statics: int = sum(1 for item in run if item.kind != "comment")
        return token_delta(before, after, ("static",) * statics, ("namespace", "{", "}"))


def _subscript_of(use: CppNode, container: str) -> CppNode | None:
    """
        The `container[index]` node of an index use.

        Parameters
        ----------
        use : CppNode
            Identifier node of the index.
        container : str
            Container name.

        Returns
        ----------
        CppNode | None
            The subscript node, or None when the use is something else.
    """
    parent: CppNode | None = use.parent
    if parent is None or parent.kind != "binary" or parent.fields.get("operator") != "[]" or parent.fields.get("right") is not use:
        return None
    left: Any = parent.fields.get("left")
    return parent if isinstance(left, CppNode) and left.kind == "identifier" and left.name == container else None


def _writes(subscript: CppNode) -> bool:
    """
        Whether an element use is written: the target of an assignment, `++` or `--`.

        Parameters
        ----------
        subscript : CppNode
            The `container[index]` node.

        Returns
        ----------
        bool
            True when the loop must bind the element by `auto&`.
    """
    parent: CppNode | None = subscript.parent
    if parent is None:
        return False
    if parent.kind == "binary" and parent.fields.get("assignment") and parent.fields.get("left") is subscript:
        return True
    return parent.kind == "unary" and parent.fields.get("operator") in WRITING_UNARY


def _element_name(unit: CppUnit, function: CppNode, container: str) -> str | None:
    """
        Name of the loop element: the singular of the container (`values` gives `value`), else `item` or `element`;
        a name already spelled in the function or a keyword is never used.

        Parameters
        ----------
        unit : CppUnit
            The unit.
        function : CppNode
            The function that holds the loop.
        container : str
            Container name.

        Returns
        ----------
        str | None
            The name, or None when every candidate clashes.
    """
    taken: set[str] = set()
    if function.first is not None and function.last is not None:
        taken = {token.text for token in unit.tokens[function.first.index:function.last.index + 1] if token.kind == "identifier"}
    taken |= {token.text.split()[1] for token in unit.tokens if token.kind == "directive" and len(token.text.split()) > 1}
    candidates: list[str] = []
    if len(container) > 2 and container.endswith("s") and not container.endswith("ss"):
        candidates.append(container[:-1])
    candidates.extend(DEFAULT_ELEMENT_NAMES)
    keywords: frozenset[str] = keywords_of(unit.standard)
    return next((name for name in candidates if name not in taken and name not in keywords), None)


def _container_type(function: CppNode, container: str, loop: CppNode) -> str:
    """
        Declared type of the container inside the function (a parameter or a variable declared before the loop).

        Parameters
        ----------
        function : CppNode
            The function.
        container : str
            Container name.
        loop : CppNode
            The loop.

        Returns
        ----------
        str
            The type text ("" when not declared in the function).
    """
    for item in function.walk():
        if item.kind == "parameter" and item.name == container:
            return str(item.fields.get("type", ""))
        if item.kind == "variable_declaration" and item.start_offset < loop.start_offset and container in (item.fields.get("names") or ()):
            return str(item.fields.get("type", ""))
    return ""


class RangeFor(ProvenFixer):
    """
        `for (size_t i = 0; i < v.size(); ++i)` whose index is only used as `v[i]` becomes `for (const auto& value : v)`
        (`CPPCORE-ES71`), each `v[i]` becoming the element name (`auto&` when an element is assigned, incremented or
        decremented). The element is named after the container (`values` gives `value`), else `item` or `element`.
        A container used otherwise in the body (it could change), a proxy element type (`std::vector<bool>`,
        `std::bitset`), every candidate name already spelled in the function, and a loop with a directive or a macro
        body inside are left alone. The proof: the tokens of the loop header and of each `v[i]` replaced by the new
        header and the element name, nothing else.
        (ProvenFixer)

        Attributes
        ----------
        kind : str
            `range_for`.
        description : str
            What the fix does.
        proofs : tuple[str, ...]
            `index_uses_replaced`.
    """

    kind = "range_for"
    description = "Write the index loop as a range-for."
    proofs = ("index_uses_replaced",)

    def _plan(self, context: FixContext, unit: CppUnit) -> tuple[list[Edit], list[str], list[str]] | None:
        """
            Edits of the loop at the diagnostic, with the code tokens they remove and insert.

            Parameters
            ----------
            context : FixContext
                File and diagnostic.
            unit : CppUnit
                Its unit.

            Returns
            ----------
            tuple[list[Edit], list[str], list[str]] | None
                (edits, removed token texts, inserted token texts), or None.
        """
        line, column = diagnostic_position(context)
        loop: CppNode | None = innermost(unit, ("for_statement",), line, column)
        if loop is None or loop.first is None or loop.last is None or not clean_range(unit, loop.first, loop.last, comments=True):
            return None
        init: Any = loop.fields.get("init")
        body: Any = loop.fields.get("body")
        opening: Any = loop.fields.get("open_paren")
        close: Any = loop.fields.get("close_paren")
        increment: Any = loop.fields.get("increment")
        function: CppNode | None = loop.nearest("function_definition", "lambda")
        if (not isinstance(init, CppNode) or init.kind != "variable_declaration" or not isinstance(body, CppNode) or not isinstance(opening, CppToken)
                or not isinstance(close, CppToken) or function is None or not isinstance(increment, CppNode) or increment.kind != "unary"
                or increment.fields.get("operator") != "++"):
            return None
        declarators: list[CppNode] = [child for child in init.children if child.kind == "declarator"]
        if len(declarators) != 1:
            return None
        variable: str = str(declarators[0].name)
        container: str | None = loop_container(loop.fields.get("condition"), variable)
        if container is None or any(name in (variable, container) for name, _ in modified_names(body)):
            return None
        subscripts: list[CppNode] = []
        for item in body.walk():
            if item.kind != "identifier" or item.name not in (variable, container):
                continue
            if item.name == container:
                index: Any = item.parent.fields.get("right") if item.parent is not None and item.parent.fields.get("left") is item else None
                if not isinstance(index, CppNode) or index.kind != "identifier" or index.name != variable or _subscript_of(index, container) is None:
                    return None
                continue
            subscript: CppNode | None = _subscript_of(item, container)
            if subscript is None:
                return None
            subscripts.append(subscript)
        if not subscripts or PROXY_TYPES.search(_container_type(function, container, loop)):
            return None
        name: str | None = _element_name(unit, function, container)
        if name is None:
            return None
        reference: str = "auto&" if any(_writes(item) for item in subscripts) else "const auto&"
        first: CppToken | None = syntax_after(unit, opening)
        last: CppToken | None = unit.tokens[close.index - 1] if close.index > 0 else None
        if first is None or last is None:
            return None
        header: str = f"{reference} {name} : {container}"
        edits: list[Edit] = [Edit(first.offset, close.offset, header)]
        removed: list[str] = _code(unit, first, last)
        inserted: list[str] = [*reference.replace("&", " &").split(), name, ":", container]
        for item in subscripts:
            if item.first is None or item.last is None:
                return None
            edits.append(Edit(item.start_offset, item.end_offset, name))
            removed.extend(_code(unit, item.first, item.last))
            inserted.append(name)
        return edits, removed, inserted

    def propose(self, context: FixContext) -> tuple[Edit, ...]:
        """
            Rewrite the loop header and every element use.

            Parameters
            ----------
            context : FixContext
                File and diagnostic.

            Returns
            ----------
            tuple[Edit, ...]
                The edits, or none.
        """
        plan: tuple[list[Edit], list[str], list[str]] | None = self._plan(context, analysed(context))
        return tuple(plan[0]) if plan is not None else ()

    def prove(self, context: FixContext, before: CppUnit, after: CppUnit) -> str | None:
        """
            The header and the element uses replaced, nothing else.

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
        plan: tuple[list[Edit], list[str], list[str]] | None = self._plan(context, before)
        if plan is None:
            return "no index loop to rewrite"
        return token_delta(before, after, plan[1], plan[2])
