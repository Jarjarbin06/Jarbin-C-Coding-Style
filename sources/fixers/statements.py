from sources.analysis.lexer import tokenize
from sources.analysis.source import Line
from sources.analysis.syntax import Node
from sources.analysis.tokens import Token
from sources.analysis.unit import CUnit, FunctionInfo
from sources.constants import CONDITIONAL_OPENERS
from sources.enums import NodeKind, TokenKind
from sources.fixers.base import Fixer, leading_whitespace, token_at
from sources.fixers.model import Edit, FixContext
from sources.fixers.tokens import has_trivia_between, healthy, macro_names, nodes_at, plain_declarator, visible_declarators
from sources.fixers.verify import code_items, stream_proof, token_permutation
from sources.rules.primitives.layout import ends_line, next_code, previous_code, starts_line


# Operators after which the right operand is evaluated only sometimes (`hoist_condition_assignment` refuses an
# assignment there).
CONDITIONAL_OPERATORS: frozenset[str] = frozenset({"&&", "||"})

# Nodes an assignment of a condition may sit in for `hoist_condition_assignment`: its value is then read once, after it
# is evaluated, whatever the rest of the condition does.
CONDITION_WRAPPERS: frozenset[NodeKind] = frozenset({NodeKind.PARENTHESIZED_EXPRESSION, NodeKind.BINARY_EXPRESSION, NodeKind.UNARY_EXPRESSION})

# Storage classes a hoisted declaration may not have (`hoist_declaration`): a static or extern local keeps its
# initializer, a typedef is not a variable.
FIXED_STORAGE: frozenset[str] = frozenset({"static", "extern", "typedef", "_Thread_local", "__thread"})

# Statement kinds that jump (`hoist_declaration` refuses a function that holds one: it may jump over the declaration).
JUMP_KINDS: frozenset[NodeKind] = frozenset({NodeKind.GOTO_STATEMENT, NodeKind.LABELED_STATEMENT})

# Literal operands of a ternary statement: they have no effect, so `ternary_to_if` leaves their arm out.
LITERAL_NODES: frozenset[NodeKind] = frozenset({NodeKind.NUMBER_LITERAL, NodeKind.STRING_LITERAL, NodeKind.CHAR_LITERAL})

# Token kinds of layout, left out when token texts are compared.
LAYOUT_TOKENS: frozenset[TokenKind] = frozenset({TokenKind.WHITESPACE, TokenKind.NEWLINE, TokenKind.LINE_SPLICE})

# Qualifiers whose objects `split_assignments` does not touch: each access of such an object counts.
UNSPLIT_QUALIFIERS: frozenset[str] = frozenset({"volatile", "_Atomic"})

# Nodes that declare a type, a tag or a constant: `move_declaration_up` refuses a declaration that uses one declared
# between the place it goes to and the place it leaves.
TYPE_DECLARING_KINDS: frozenset[NodeKind] = frozenset({
    NodeKind.TYPE_DEFINITION, NodeKind.ENUMERATOR, NodeKind.STRUCT_SPECIFIER, NodeKind.UNION_SPECIFIER, NodeKind.ENUM_SPECIFIER,
})

# Record specifiers whose tag `split_record_declaration` declares apart from the variables or typedef.
RECORD_KINDS: frozenset[NodeKind] = frozenset({NodeKind.STRUCT_SPECIFIER, NodeKind.UNION_SPECIFIER})

# Storage classes, left out when `split_assignments` compares the types of two objects.
STORAGE_WORDS: frozenset[str] = frozenset({"static", "extern", "register", "auto", "_Thread_local", "__thread"})


def whole_lines(unit: CUnit, first: Token, last: Token) -> bool:
    """
        Whether two tokens start and end their lines, with nothing but layout around them on those lines (no comment):
        the lines they cover can be moved whole (plan 28, C9).

        Parameters
        ----------
        unit : CUnit
            The file.
        first : Token
            First token of the statement.
        last : Token
            Last token of the statement.

        Returns
        ----------
        bool
            True when the lines hold the statement alone.
    """
    return starts_line(unit, first) and ends_line(unit, last) and not has_trivia_between(unit, first, last) \
        and not any(token.kind is TokenKind.COMMENT for token in (*unit.tokens_on_line(first.line), *unit.tokens_on_line(last.end_line)))


def blank(line: Line | None) -> bool:
    """
        Whether a line exists and holds only whitespace.

        Parameters
        ----------
        line : Line | None
            The line.

        Returns
        ----------
        bool
            True for a blank line.
    """
    return line is not None and not line.text.strip()


def move_lines(context: FixContext, first: int, last: int, destination: int, drop: frozenset[int] = frozenset(), *, indent: str | None = None, suffix: str = "") -> tuple[Edit, ...]:
    """
        Statement mover of C (plan 28, C9): the edits that move the whole lines `first` to `last` so that they start at
        line `destination` (the line they go before; the number of lines plus one for the end of the file), keeping
        their text and indentation. The lines in `drop`, next to the moved lines, are removed with them, so that a
        fixer keeps the blank-line rules (C-L6, CLINUX-G2). A far move is an insertion and a removal, so that it does
        not overlap the fixes in between; a move next to the removed lines is one edit of the lines it touches. Every
        line keeps its end of line, and a moved last line without one gets the file's. With `indent`, the leading
        whitespace of the first moved line is replaced by it on every moved line (the lines move to another level: a
        declaration out of a function, a comment above it); `suffix` is written after the moved lines (an end of line
        for a blank line after them).

        Parameters
        ----------
        context : FixContext
            The fix context.
        first : int
            First line moved.
        last : int
            Last line moved.
        destination : int
            Line the moved lines go before (outside `first`..`last + 1`).
        drop : frozenset[int]
            Lines removed too, next to the moved lines (with them, one contiguous range).
        indent : str | None
            New leading whitespace of the moved lines, or None to keep it.
        suffix : str
            Text written after the moved lines.

        Returns
        ----------
        tuple[Edit, ...]
            The edits (empty when the lines do not exist, the destination is inside the moved lines, the dropped lines
            are not next to them, or a moved line does not start with the indentation of the first one when `indent`
            is given).
    """
    lines: tuple[Line, ...] = context.source.lines
    removed: list[int] = sorted({*range(first, last + 1), *drop})
    if not 1 <= first <= last <= len(lines) or not 1 <= destination <= len(lines) + 1 or first <= destination <= last + 1:
        return ()
    if removed != list(range(removed[0], removed[-1] + 1)) or removed[0] < 1 or removed[-1] > len(lines):
        return ()

    def texts(numbers: range) -> list[str]:
        """
            Text of some lines with their ends of line (the file's for a last line without one), dropped lines left
            out.

            Parameters
            ----------
            numbers : range
                Line numbers.

            Returns
            ----------
            list[str]
                The texts.
        """
        return [lines[number - 1].text + (lines[number - 1].eol or context.eol) for number in numbers if number not in drop]

    def span(start: int, end: int, text: str) -> Edit:
        """
            Edit replacing whole lines, without the final end of line when the last line has none.

            Parameters
            ----------
            start : int
                First line replaced.
            end : int
                Last line replaced.
            text : str
                New text, ending with an end of line.

            Returns
            ----------
            Edit
                The edit.
        """
        final: Line = lines[end - 1]
        if not final.eol and text.endswith(context.eol):
            text = text[:-len(context.eol)]
        return Edit(lines[start - 1].start, final.end + len(final.eol), text)

    moved: list[str] = texts(range(first, last + 1))
    if indent is not None:
        prefix: str = leading_whitespace(lines[first - 1])
        if any(text.strip() and not text.startswith(prefix) for text in moved):
            return ()
        moved = [indent + text[len(prefix):] if text.strip() else text for text in moved]
    if suffix:
        moved.append(suffix)
    if removed[0] <= destination <= removed[-1] + 1:
        start: int = min(removed[0], destination)
        end: int = max(removed[-1], destination - 1)
        region: list[str] = moved + texts(range(destination, removed[0])) if destination <= removed[0] else texts(range(removed[-1] + 1, destination)) + moved
        return (span(start, end, "".join(region)),)
    if destination > len(lines):
        final: Line = lines[-1]
        insertion: Edit = Edit(final.end + len(final.eol), final.end + len(final.eol), ("" if final.eol else context.eol) + "".join(moved))
        if not final.eol:
            insertion = Edit(insertion.start, insertion.end, insertion.replacement.removesuffix(context.eol))
    else:
        insertion = Edit(lines[destination - 1].start, lines[destination - 1].start, "".join(moved))
    removal: Edit = Edit(lines[removed[0] - 1].start, lines[removed[-1] - 1].end + len(lines[removed[-1] - 1].eol), "")
    if removed[-1] == len(lines) and not lines[-1].eol and removed[0] > 1:
        previous: Line = lines[removed[0] - 2]
        removal = Edit(previous.end, lines[-1].end, "")
    return tuple(sorted((insertion, removal)))


def conditional_depth(unit: CUnit, offset: int) -> int:
    """
        Number of `#if`, `#ifdef` or `#ifndef` blocks open at an offset of a file.

        Parameters
        ----------
        unit : CUnit
            The file.
        offset : int
            The offset.

        Returns
        ----------
        int
            The depth.
    """
    depth: int = 0
    for directive in unit.directives:
        if directive.tokens[0].offset >= offset:
            break
        if directive.name in CONDITIONAL_OPENERS:
            depth += 1
        elif directive.name == "endif":
            depth = max(depth - 1, 0)
    return depth


class MoveExport(Fixer):
    """
        CLINUX-G3 `export` (plan 28, V-25): move `EXPORT_SYMBOL(name);` to the line right after the closing bracket of
        the function it exports (the statement mover, C9). When the export left a blank line on each side, one of them
        goes with it, so the CLINUX-G2 blank line before the next function stays single. Left alone: an export or a
        function inside a conditional block (`#ifdef`), an export that does not hold its lines alone or holds a comment,
        a function defined more than once or whose bracket does not end its line, a function already followed by an
        export. Proof: the tokens moved as one run (`token_permutation`), and no new parse error (`health`).
        (Fixer)
    """

    kind = "move_export"
    languages = ("c",)
    description = "move the export under its function"
    proofs = ("token_permutation", "health")

    def proof(self, context: FixContext, after: str) -> bool:
        """
            One run of tokens moved (or only blank lines, when the export moves over them alone), and the fixed file is
            healthy.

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
        before: str = context.source.text
        moved: bool = token_permutation(before, after) or stream_proof(before, after, ("whitespace_only",))
        return moved and healthy(context, after)

    def propose(self, context: FixContext) -> tuple[Edit, ...]:
        """
            Compute the edits (see class description).

            Parameters
            ----------
            context : FixContext
                File, diagnostic and check parameters.

            Returns
            ----------
            tuple[Edit, ...]
                The edits.
        """
        unit: CUnit | None = context.unit
        location = context.diagnostic.location
        macro: Token | None = token_at(unit, location.line, location.column) if unit is not None else None
        if unit is None or macro is None or macro.kind is not TokenKind.IDENTIFIER or unit.in_error(macro.offset):
            return ()
        opening: Token | None = next_code(unit, macro)
        argument: Token | None = next_code(unit, opening) if opening is not None and opening.text == "(" else None
        closing: Token | None = next_code(unit, argument) if argument is not None else None
        end: Token | None = next_code(unit, closing) if closing is not None and closing.text == ")" else None
        if argument is None or end is None or end.text != ";" or end.line != macro.line or not whole_lines(unit, macro, end):
            return ()
        functions: list[FunctionInfo] = [function for function in unit.functions if function.name == argument.text]
        if len(functions) != 1 or functions[0].node.last is None:
            return ()
        bracket: Token = functions[0].node.last
        if bracket.text != "}" or not ends_line(unit, bracket) or conditional_depth(unit, macro.offset) or conditional_depth(unit, bracket.offset):
            return ()
        following: Token | None = next_code(unit, bracket)
        texts: list[str] = []
        while following is not None and following.line == bracket.line + 1 and len(texts) < 4:
            texts.append(following.text)
            following = next_code(unit, following)
        if len(texts) == 4 and texts[1:] == ["(", argument.text, ")"]:
            return ()
        line: int = macro.line
        destination: int = bracket.line + 1
        drop: set[int] = set()
        if blank(context.line(line - 1)) and (blank(context.line(line + 1)) or context.line(line + 1) is None):
            drop.add(line - 1 if destination < line else line + 1)
        return move_lines(context, line, line, destination, frozenset(drop))


class HoistConditionAssignment(Fixer):
    """
        C-L1 `assignment_in_condition`, CGNU-C2 `assignment` (plan 28, V-22): move an assignment out of an `if`
        condition, `if ((x = f()) == NULL)` becoming `x = f();` then `if (x == NULL)`, the new statement at the
        indentation of the `if`. Only an `=` assignment to a plain name, evaluated first and always (its parents are
        parentheses, `!` or a binary operator that is not `&&` or `||`, and it is the left operand of each), in the
        condition of an `if` that is a statement of a block and starts its line (not an `else if`, not a `while` or a
        `for`). Left alone: an assignment over several lines, a comment, a splice or a directive in the statement, an
        unparsed region. A statement that makes the function too long is rejected by the regression check (plan 28,
        C3). Proof: no new parse error (`health`).
        (Fixer)
    """

    kind = "hoist_condition_assignment"
    languages = ("c",)
    description = "move the assignment before the if"
    proofs = ("health",)

    def proof(self, context: FixContext, after: str) -> bool:
        """
            The fixed file is healthy.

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
        return healthy(context, after)

    @staticmethod
    def _assignment(unit: CUnit, line: int, column: int) -> Node | None:
        """
            The assignment of the diagnostic: the node that starts there, or whose operator is there.

            Parameters
            ----------
            unit : CUnit
                The file.
            line : int
                1-based line.
            column : int
                1-based column.

            Returns
            ----------
            Node | None
                The ASSIGNMENT_EXPRESSION, or None.
        """
        found: list[Node] = nodes_at(unit, line, column, NodeKind.ASSIGNMENT_EXPRESSION)
        if found:
            return found[-1]
        for node in unit.nodes(NodeKind.ASSIGNMENT_EXPRESSION):
            operator: Token | None = node.fields.get("operator_token")
            if operator is not None and operator.line == line and operator.column == column:
                return node
        return None

    def propose(self, context: FixContext) -> tuple[Edit, ...]:
        """
            Compute the edits (see class description).

            Parameters
            ----------
            context : FixContext
                File, diagnostic and check parameters.

            Returns
            ----------
            tuple[Edit, ...]
                The edits.
        """
        unit: CUnit | None = context.unit
        location = context.diagnostic.location
        assignment: Node | None = self._assignment(unit, location.line, location.column) if unit is not None else None
        if unit is None or assignment is None or assignment.fields.get("operator") != "=" or assignment.first is None or assignment.last is None:
            return ()
        target: Node | None = assignment.fields.get("left")
        if target is None or target.kind is not NodeKind.IDENTIFIER or not target.name or assignment.first.line != assignment.last.end_line:
            return ()
        replaced: Node = assignment
        while replaced.parent is not None and replaced.parent.kind is NodeKind.PARENTHESIZED_EXPRESSION:
            replaced = replaced.parent
        node: Node = replaced
        while node.parent is not None and node.parent.kind in CONDITION_WRAPPERS:
            parent: Node = node.parent
            if parent.kind is NodeKind.BINARY_EXPRESSION and (parent.fields.get("operator") in CONDITIONAL_OPERATORS or parent.fields.get("left") is not node):
                return ()
            node = parent
        condition: Node | None = node.parent
        statement: Node | None = condition.parent if condition is not None else None
        if condition is None or statement is None or condition.kind is not NodeKind.CONDITION or statement.kind is not NodeKind.IF_STATEMENT or statement.fields.get("condition") is not condition:
            return ()
        block: Node | None = statement.parent
        keyword: Token | None = statement.first
        if block is None or block.kind is not NodeKind.COMPOUND_STATEMENT or keyword is None or condition.last is None or not starts_line(unit, keyword):
            return ()
        if has_trivia_between(unit, keyword, condition.last) or unit.in_error(keyword.offset):
            return ()
        text: str = context.source.text
        line: Line = context.source.line(keyword.line)
        hoisted: str = leading_whitespace(line) + text[assignment.start_offset:assignment.end_offset] + ";" + context.eol
        return Edit(line.start, line.start, hoisted), Edit(replaced.start_offset, replaced.end_offset, target.name)


class HoistDeclaration(Fixer):
    """
        C-L5 `beginning_of_function` (plan 28, V-23): move a declaration to the declarations that open the function
        body (the statement mover, C9). A declaration with an initializer leaves an assignment in its place,
        `long rest = 3;` becoming `long rest;` at the top and `rest = 3;`. The moved declaration goes after the last
        declaration that opens the body, or first in the body followed by the C-L6 blank line when there is none. Only
        one declarator, on one line that it holds alone. Left alone: `const`, `static`, `extern` or `typedef`, an
        initializer list, an array whose size is not a number or a macro (a VLA), a name declared more than once in the
        function or also at file scope or as a parameter (shadowing), a function with a `goto` or a label, a
        declaration inside a `switch`, specifiers that define a body, a comment, a splice or a directive in the way, an
        unparsed region. Proof: the declaration moved and its initializer become an assignment in place
        (`hoisted_declaration`), and no new parse error (`health`).
        (Fixer)
    """

    kind = "hoist_declaration"
    languages = ("c",)
    description = "move the declaration to the beginning of the function"
    proofs = ("hoisted_declaration", "health")

    def _plan(self, context: FixContext) -> tuple[Node, Node, Node | None, Token, tuple[Edit, ...]] | None:
        """
            The declaration, its declarator, its initializer, the token the declaration goes after, and the edits (see
            class description).

            Parameters
            ----------
            context : FixContext
                File, diagnostic and check parameters.

            Returns
            ----------
            tuple[Node, Node, Node | None, Token, tuple[Edit, ...]] | None
                (declaration, declarator, initializer, anchor token, edits), or None when refused.
        """
        unit: CUnit | None = context.unit
        location = context.diagnostic.location
        if unit is None:
            return None
        found: list[Node] = nodes_at(unit, location.line, location.column, NodeKind.DECLARATION)
        declaration: Node | None = found[0] if found else None
        function: Node | None = declaration.nearest(NodeKind.FUNCTION_DEFINITION) if declaration is not None else None
        body: Node | None = function.fields.get("body") if function is not None else None
        if declaration is None or body is None or declaration.parent is None or declaration.parent.kind is not NodeKind.COMPOUND_STATEMENT:
            return None
        first: Token | None = declaration.first
        last: Token | None = declaration.last
        items: tuple[Node, ...] = tuple(declaration.fields.get("declarators") or ())
        if first is None or last is None or last.text != ";" or len(items) != 1 or first.line != last.end_line or not starts_line(unit, first) or not ends_line(unit, last):
            return None
        if has_trivia_between(unit, first, last) or unit.in_error(first.offset) or declaration.nearest(NodeKind.SWITCH_STATEMENT) is not None:
            return None
        specifiers: object = declaration.fields.get("specifiers")
        storage: set[str] = set(declaration.fields.get("storage") or ()) | set(getattr(specifiers, "storage", ()))
        qualifiers: set[str] = set(declaration.fields.get("qualifiers") or ()) | set(getattr(specifiers, "qualifiers", ()))
        type_node: Node | None = getattr(specifiers, "type_node", None)
        if storage & FIXED_STORAGE or "const" in qualifiers or (type_node is not None and type_node.fields.get("has_body")):
            return None
        item: Node = items[0]
        declarator: Node = plain_declarator(item)
        value: Node | None = item.fields.get("value") if item.kind is NodeKind.INIT_DECLARATOR else None
        if not declarator.name or declarator.last is None or (value is not None and value.kind is NodeKind.INITIALIZER_LIST):
            return None
        if any(token.text == "const" for token in unit.tokens[declarator.first.index:declarator.last.index + 1]):  # type: ignore[union-attr]
            return None
        if "array" in (declarator.fields.get("suffixes") or ()) and not self._constant_sizes(unit, context, declarator):
            return None
        if len(visible_declarators(unit, declaration, declarator.name)) != 1 or any(True for _ in body.descendants(*JUMP_KINDS)):
            return None
        anchor: Token | None = self._anchor(body)
        if anchor is None or anchor.index >= first.index:
            return None
        text: str = context.source.text
        line: Line = context.source.line(first.line)
        own: str = text[first.offset:declarator.last.end_offset] + ";"
        indent: str = leading_whitespace(line) if declaration.parent is body else context.indent.indentation(1, leading_whitespace(context.source.line(body.first.line)))  # type: ignore[union-attr]
        anchor_line: Line = context.source.line(anchor.line)
        inserted: str = context.eol + indent + own
        if anchor.text == "{":
            inserted += context.eol
        edits: list[Edit] = [Edit(anchor_line.end, anchor_line.end, inserted)]
        if value is None:
            edits.append(Edit(line.start, line.end + len(line.eol), ""))
        else:
            edits.append(Edit(first.offset, last.end_offset, f"{declarator.name} = {text[value.start_offset:value.end_offset]};"))
        return declaration, declarator, value, anchor, tuple(edits)

    @staticmethod
    def _constant_sizes(unit: CUnit, context: FixContext, declarator: Node) -> bool:
        """
            Whether every array size of a declarator is a number or a macro name (not a VLA).

            Parameters
            ----------
            unit : CUnit
                The file.
            context : FixContext
                The fix context.
            declarator : Node
                The declarator.

            Returns
            ----------
            bool
                True when the sizes are constant.
        """
        macros: frozenset[str] = macro_names(context)
        inside: bool = False
        for token in unit.tokens[declarator.first.index:declarator.last.index + 1]:  # type: ignore[union-attr]
            if token.text == "[":
                inside = True
            elif token.text == "]":
                inside = False
            elif inside and token.kind not in (TokenKind.NUMBER, TokenKind.WHITESPACE) and not (token.kind is TokenKind.IDENTIFIER and token.text in macros):
                return False
        return True

    @staticmethod
    def _anchor(body: Node) -> Token | None:
        """
            Token the hoisted declaration goes after: the `;` of the last declaration that opens the body, or its `{`.

            Parameters
            ----------
            body : Node
                The COMPOUND_STATEMENT of the function.

            Returns
            ----------
            Token | None
                The token, or None.
        """
        anchor: Token | None = body.first
        for child in body.children:
            if child.kind is not NodeKind.DECLARATION:
                break
            anchor = child.last
        return anchor

    def proof(self, context: FixContext, after: str) -> bool:
        """
            `hoisted_declaration`: the significant tokens of the fixed text are the original ones with the specifiers
            and declarator moved after the anchor and the initializer left as `name = value;`; and the fixed file is
            healthy.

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
        planned: tuple[Node, Node, Node | None, Token, tuple[Edit, ...]] | None = self._plan(context)
        if planned is None or context.unit is None:
            return False
        declaration, declarator, value, anchor, _ = planned
        tokens: tuple[Token, ...] = context.unit.tokens
        items: tuple[tuple[str, str], ...] = code_items(tokens)
        positions: list[int] = [token.index for token in tokens if token.kind not in (TokenKind.WHITESPACE, TokenKind.NEWLINE)]
        where: dict[int, int] = {index: position for position, index in enumerate(positions)}
        start: int = where[declaration.first.index]  # type: ignore[union-attr]
        end: int = where[declaration.last.index]  # type: ignore[union-attr]
        own: list[tuple[str, str]] = list(items[start:where[declarator.last.index] + 1]) + [items[end]]  # type: ignore[union-attr]
        left: list[tuple[str, str]] = []
        if value is not None:
            left = [(TokenKind.IDENTIFIER.value, declarator.name or ""), (TokenKind.PUNCTUATOR.value, "=")]
            left += list(items[where[value.first.index]:where[value.last.index] + 1]) + [items[end]]  # type: ignore[union-attr]
        point: int = where[anchor.index] + 1
        expected: list[tuple[str, str]] = list(items[:point]) + own + list(items[point:start]) + left + list(items[end + 1:])
        return tuple(expected) == code_items(tokenize(after)) and healthy(context, after)

    def propose(self, context: FixContext) -> tuple[Edit, ...]:
        """
            Compute the edits (see class description).

            Parameters
            ----------
            context : FixContext
                File, diagnostic and check parameters.

            Returns
            ----------
            tuple[Edit, ...]
                The edits.
        """
        planned: tuple[Node, Node, Node | None, Token, tuple[Edit, ...]] | None = self._plan(context)
        return planned[4] if planned is not None else ()


def lone_statement(unit: CUnit, statement: Node) -> bool:
    """
        Whether a statement is a statement of a block, ends with `;` and holds one line alone, with no comment, splice
        or directive on it, outside any unparsed region: it can be rewritten as whole lines.

        Parameters
        ----------
        unit : CUnit
            The file.
        statement : Node
            The statement.

        Returns
        ----------
        bool
            True when the statement can be rewritten.
    """
    first: Token | None = statement.first
    last: Token | None = statement.last
    if statement.parent is None or statement.parent.kind is not NodeKind.COMPOUND_STATEMENT or first is None or last is None:
        return False
    return last.text == ";" and first.line == last.end_line and whole_lines(unit, first, last) and not unit.in_error(first.offset)


def node_items(unit: CUnit, node: Node) -> tuple[tuple[str, str], ...]:
    """
        (kind, text) of the significant tokens of a node, compared like `code_items` does.

        Parameters
        ----------
        unit : CUnit
            The file.
        node : Node
            The node.

        Returns
        ----------
        tuple[tuple[str, str], ...]
            The items.
    """
    if node.first is None or node.last is None:
        return ()
    return code_items(unit.tokens[node.first.index:node.last.index + 1])


def condition_pieces(condition: Node, negated: bool) -> tuple[Node | str, ...]:
    """
        Pieces of the header of an `if` testing an expression: `if (c)`, or `if (!(c))` when negated; an expression
        already in parentheses keeps them as the parentheses of the `if`.

        Parameters
        ----------
        condition : Node
            The tested expression.
        negated : bool
            Whether the test is negated.

        Returns
        ----------
        tuple[Node | str, ...]
            The pieces (nodes are written as their source text).
    """
    wrapped: bool = condition.kind is NodeKind.PARENTHESIZED_EXPRESSION
    if negated:
        return ("if (!", condition, ")") if wrapped else ("if (!(", condition, "))")
    return ("if ", condition) if wrapped else ("if (", condition, ")")


class StatementRewrite(Fixer):
    """
        Base of the fixers that rewrite one expression statement of a block as other statements built from the nodes
        of its expression (plan 28, V-30 to V-32). A subclass gives the statement and the pieces of its replacement:
        nodes, written as their source text, and fixed text (keywords, punctuation, line breaks and indentation).
        Proof (`rewritten_statement`): the significant tokens of the fixed file are the original ones with those of
        the statement replaced by the tokens of the pieces, so that every node keeps its tokens and nothing else
        changes; and no new parse error (`health`).
        (Fixer)
    """

    languages = ("c",)
    proofs = ("rewritten_statement", "health")

    def pieces(self, context: FixContext) -> tuple[Node, tuple[Node | str, ...]] | None:
        """
            The statement rewritten and the pieces of its replacement.

            Parameters
            ----------
            context : FixContext
                File, diagnostic and check parameters.

            Returns
            ----------
            tuple[Node, tuple[Node | str, ...]] | None
                (statement, pieces), or None when refused.
        """
        return None

    def proof(self, context: FixContext, after: str) -> bool:
        """
            `rewritten_statement` (see class description), and the fixed file is healthy.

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
        planned: tuple[Node, tuple[Node | str, ...]] | None = self.pieces(context)
        unit: CUnit | None = context.unit
        if planned is None or unit is None:
            return False
        statement, pieces = planned
        tokens: tuple[Token, ...] = unit.tokens
        replacement: list[tuple[str, str]] = []
        for piece in pieces:
            replacement.extend(node_items(unit, piece) if isinstance(piece, Node) else code_items(tokenize(piece)))
        before: tuple[tuple[str, str], ...] = code_items(tokens[:statement.first.index])  # type: ignore[union-attr]
        rest: tuple[tuple[str, str], ...] = code_items(tokens[statement.last.index + 1:])  # type: ignore[union-attr]
        return before + tuple(replacement) + rest == code_items(tokenize(after)) and healthy(context, after)

    def propose(self, context: FixContext) -> tuple[Edit, ...]:
        """
            Compute the edits (see class description).

            Parameters
            ----------
            context : FixContext
                File, diagnostic and check parameters.

            Returns
            ----------
            tuple[Edit, ...]
                The edits.
        """
        planned: tuple[Node, tuple[Node | str, ...]] | None = self.pieces(context)
        if planned is None:
            return ()
        statement, pieces = planned
        text: str = context.source.text
        written: str = "".join(text[piece.start_offset:piece.end_offset] if isinstance(piece, Node) else piece for piece in pieces)
        return (Edit(statement.start_offset, statement.end_offset, written),)

    @staticmethod
    def layout(context: FixContext, statement: Node) -> tuple[str, str]:
        """
            Line break and indentation of a new statement at the level of a statement, and of the body of an `if` that
            replaces it.

            Parameters
            ----------
            context : FixContext
                The fix context.
            statement : Node
                The statement.

            Returns
            ----------
            tuple[str, str]
                (same level, body level), each starting with the end of line of the file.
        """
        base: str = leading_whitespace(context.source.line(statement.first.line))  # type: ignore[union-attr]
        return context.eol + base, context.eol + context.indent.indentation(1, base)


class TernaryToIf(StatementRewrite):
    """
        C-C2 `unused_value` (plan 28, V-30): a ternary used as a statement becomes an `if`, `c ? a() : b();` becoming
        `if (c)` then `a();`, `else` then `b();`, the arms one level deeper (`FixContext.indent`). An arm that is a
        literal (`first() ? second() : 0;`) has no effect and is left out: the other arm goes under `if (c)`, or
        `if (!(c))` for the second arm. Only a ternary that is the whole statement of a block, on one line. Left alone:
        a nested ternary, a comma expression in the ternary, two literal arms, a comment, a splice or a directive in the
        statement (a macro body), an unparsed region. A statement that makes the function too long is rejected by the
        regression check (plan 28, C3). Proof: `rewritten_statement` and `health` (`StatementRewrite`).
        (StatementRewrite)
    """

    kind = "ternary_to_if"
    description = "write the ternary statement as an if"

    def pieces(self, context: FixContext) -> tuple[Node, tuple[Node | str, ...]] | None:
        """
            The statement rewritten and the pieces of its replacement (see class description).

            Parameters
            ----------
            context : FixContext
                File, diagnostic and check parameters.

            Returns
            ----------
            tuple[Node, tuple[Node | str, ...]] | None
                (statement, pieces), or None when refused.
        """
        unit: CUnit | None = context.unit
        location = context.diagnostic.location
        if unit is None:
            return None
        found: list[Node] = nodes_at(unit, location.line, location.column, NodeKind.CONDITIONAL_EXPRESSION)
        expression: Node | None = found[-1] if found else None
        statement: Node | None = expression.parent if expression is not None else None
        if expression is None or statement is None or statement.kind is not NodeKind.EXPRESSION_STATEMENT or not lone_statement(unit, statement):
            return None
        if any(True for _ in expression.descendants(NodeKind.CONDITIONAL_EXPRESSION, NodeKind.COMMA_EXPRESSION)):
            return None
        condition: Node | None = expression.fields.get("condition")
        consequence: Node | None = expression.fields.get("consequence")
        alternative: Node | None = expression.fields.get("alternative")
        if condition is None or consequence is None or alternative is None:
            return None
        same, inner = self.layout(context, statement)
        if alternative.kind in LITERAL_NODES and consequence.kind in LITERAL_NODES:
            return None
        if alternative.kind in LITERAL_NODES:
            return statement, (*condition_pieces(condition, False), inner, consequence, ";")
        if consequence.kind in LITERAL_NODES:
            return statement, (*condition_pieces(condition, True), inner, alternative, ";")
        return statement, (*condition_pieces(condition, False), inner, consequence, ";", same, "else", inner, alternative, ";")


class LogicToIf(StatementRewrite):
    """
        C-L1 `logic_statement` (plan 28, V-31): a logical operator used as a statement becomes an `if`, `ok && run();`
        becoming `if (ok)` then `run();`, and `a || b();` becoming `if (!(a))` then `b();`, the statement one level
        deeper (`FixContext.indent`). Only an expression that is the whole statement of a block, on one line. Left
        alone: a chain of several logical operators (`a && b && c()`; a parenthesized operand is one operand), a
        comment, a splice or a directive in the statement, an unparsed region. A statement that makes the function too
        long is rejected by the regression check (plan 28, C3). Proof: `rewritten_statement` and `health`
        (`StatementRewrite`).
        (StatementRewrite)
    """

    kind = "logic_to_if"
    description = "write the logical statement as an if"

    def pieces(self, context: FixContext) -> tuple[Node, tuple[Node | str, ...]] | None:
        """
            The statement rewritten and the pieces of its replacement (see class description).

            Parameters
            ----------
            context : FixContext
                File, diagnostic and check parameters.

            Returns
            ----------
            tuple[Node, tuple[Node | str, ...]] | None
                (statement, pieces), or None when refused.
        """
        unit: CUnit | None = context.unit
        location = context.diagnostic.location
        if unit is None:
            return None
        found: list[Node] = [node for node in nodes_at(unit, location.line, location.column, NodeKind.LOGICAL_EXPRESSION)
                             if node.parent is not None and node.parent.kind is NodeKind.EXPRESSION_STATEMENT]
        expression: Node | None = found[0] if found else None
        statement: Node | None = expression.parent if expression is not None else None
        if expression is None or statement is None or not lone_statement(unit, statement):
            return None
        left: Node | None = expression.fields.get("left")
        right: Node | None = expression.fields.get("right")
        operator: object = expression.fields.get("operator")
        if left is None or right is None or operator not in CONDITIONAL_OPERATORS or NodeKind.LOGICAL_EXPRESSION in (left.kind, right.kind):
            return None
        _, inner = self.layout(context, statement)
        return statement, (*condition_pieces(left, operator == "||"), inner, right, ";")


class SplitAssignments(StatementRewrite):
    """
        C-L1, CLINUX-L2 `several_assignments` (plan 28, V-32): a chain of assignments becomes one assignment per line,
        from the right, `a = b = 0;` becoming `b = 0;` then `a = b;`, at the indentation of the statement. Only `=`
        assignments to plain names in an expression statement of a block, on one line, the names all different and all
        of the same type: each has one declaration in sight (the parameters, the body of the function and the file
        scope), with the same type words and declarator (storage classes aside), neither `volatile` nor `_Atomic`, not
        an array. Left alone: a compound operator (`a += b = 0`), a declaration (`int a = b = 0;`), a value that
        assigns or increments, two types that may convert (`int` and `long`), a comment, a splice or a directive in
        the statement, an unparsed region. Proof: `rewritten_statement` and `health` (`StatementRewrite`).
        (StatementRewrite)
    """

    kind = "split_assignments"
    description = "write one assignment per line"

    @staticmethod
    def object_type(unit: CUnit, statement: Node, name: str) -> tuple[str, ...] | None:
        """
            Type of an object a statement assigns, as the texts of its type words and of its declarator without the
            name (storage classes left out).

            Parameters
            ----------
            unit : CUnit
                The file.
            statement : Node
                The statement.
            name : str
                Name of the object.

            Returns
            ----------
            tuple[str, ...] | None
                The texts, or None when the name has not exactly one declaration in sight, is volatile or atomic, an
                array, a function or a typedef.
        """
        found: list[tuple[Node, Node]] = visible_declarators(unit, statement, name)
        if len(found) != 1:
            return None
        owner, declarator = found[0]
        if declarator.fields.get("suffixes") or owner.first is None or declarator.first is None or declarator.last is None:
            return None
        items: tuple[Node, ...] = tuple(owner.fields.get("declarators") or ())
        end: int = items[0].first.index if owner.kind is NodeKind.DECLARATION and items and items[0].first is not None else declarator.first.index
        head: list[str] = [token.text for token in unit.tokens[owner.first.index:end] if token.kind not in LAYOUT_TOKENS]
        own: list[str] = [token.text for token in unit.tokens[declarator.first.index:declarator.last.index + 1]
                          if token.kind not in LAYOUT_TOKENS and token is not declarator.fields.get("name_token")]
        if UNSPLIT_QUALIFIERS & {*head, *own} or "typedef" in head:
            return None
        return (*(word for word in head if word not in STORAGE_WORDS), "|", *own)

    def pieces(self, context: FixContext) -> tuple[Node, tuple[Node | str, ...]] | None:
        """
            The statement rewritten and the pieces of its replacement (see class description).

            Parameters
            ----------
            context : FixContext
                File, diagnostic and check parameters.

            Returns
            ----------
            tuple[Node, tuple[Node | str, ...]] | None
                (statement, pieces), or None when refused.
        """
        unit: CUnit | None = context.unit
        location = context.diagnostic.location
        if unit is None:
            return None
        found: list[Node] = nodes_at(unit, location.line, location.column, NodeKind.ASSIGNMENT_EXPRESSION)
        top: Node | None = found[0] if found else None
        while top is not None and top.parent is not None and top.parent.kind is NodeKind.ASSIGNMENT_EXPRESSION:
            top = top.parent
        statement: Node | None = top.parent if top is not None else None
        if top is None or statement is None or statement.kind is not NodeKind.EXPRESSION_STATEMENT or not lone_statement(unit, statement):
            return None
        targets: list[Node] = []
        value: Node | None = top
        while value is not None and value.kind is NodeKind.ASSIGNMENT_EXPRESSION:
            target: Node | None = value.fields.get("left")
            if value.fields.get("operator") != "=" or target is None or target.kind is not NodeKind.IDENTIFIER or not target.name:
                return None
            targets.append(target)
            value = value.fields.get("right")
        names: list[str] = [target.name or "" for target in targets]
        if value is None or len(targets) < 2 or len(set(names)) != len(names):
            return None
        if value.kind is NodeKind.UPDATE_EXPRESSION or any(True for _ in value.descendants(NodeKind.ASSIGNMENT_EXPRESSION, NodeKind.UPDATE_EXPRESSION)):
            return None
        types: set[tuple[str, ...] | None] = {self.object_type(unit, statement, name) for name in names}
        if len(types) != 1 or None in types:
            return None
        same, _ = self.layout(context, statement)
        pieces: list[Node | str] = [targets[-1], " = ", value, ";"]
        for index in range(len(targets) - 2, -1, -1):
            pieces.extend((same, targets[index], f" = {names[index + 1]};"))
        return statement, tuple(pieces)


def leading_comment_line(unit: CUnit, node: Node) -> int:
    """
        First line of a file-scope item with the comments right above it (each one alone on its lines, no blank line
        between them and the item): where a line inserted before the item and its comment goes.

        Parameters
        ----------
        unit : CUnit
            The file.
        node : Node
            The item (a function definition).

        Returns
        ----------
        int
            The line.
    """
    line: int = node.first.line  # type: ignore[union-attr]
    previous: Token | None = previous_code(unit, node.first)  # type: ignore[arg-type]
    while previous is not None and previous.kind is TokenKind.COMMENT and previous.end_line == line - 1 and starts_line(unit, previous):
        line = previous.line
        previous = previous_code(unit, previous)
    return line


def removal_drop(context: FixContext, first: int, last: int, body: Node | None) -> frozenset[int]:
    """
        Blank line removed with lines that leave a place (plan 28, C9, the blank-line rules C-L6 and CLINUX-G2): one
        of two blank lines around them, or the blank line the removal would leave right after the opening bracket or
        right before the closing bracket of a body.

        Parameters
        ----------
        context : FixContext
            The fix context.
        first : int
            First line removed.
        last : int
            Last line removed.
        body : Node | None
            Body the lines are in (None at file scope).

        Returns
        ----------
        frozenset[int]
            The line to drop too, or nothing.
    """
    above: bool = blank(context.line(first - 1))
    below: bool = blank(context.line(last + 1))
    if above and (below or context.line(last + 1) is None):
        return frozenset({first - 1})
    if body is not None and body.first is not None and body.last is not None:
        if below and body.first.line == first - 1:
            return frozenset({last + 1})
        if above and body.last.line == last + 1:
            return frozenset({first - 1})
    return frozenset()


def declared_names(node: Node) -> set[str]:
    """
        Names a node declares for the code after it: typedef names, record and enumeration tags with a body,
        enumeration constants, and the names of its declarations.

        Parameters
        ----------
        node : Node
            The node.

        Returns
        ----------
        set[str]
            The names.
    """
    names: set[str] = set()
    for inner in node.walk():
        if inner.kind in (NodeKind.STRUCT_SPECIFIER, NodeKind.UNION_SPECIFIER, NodeKind.ENUM_SPECIFIER) and inner.fields.get("has_body") and inner.name:
            names.add(inner.name)
        elif inner.kind is NodeKind.ENUMERATOR and inner.name:
            names.add(inner.name)
        elif inner.kind in (NodeKind.TYPE_DEFINITION, NodeKind.DECLARATION):
            names.update(plain_declarator(item).name or "" for item in inner.fields.get("declarators") or ())
    names.discard("")
    return names


class MoveDeclarationUp(Fixer):
    """
        CGNU-G8 `after_definition`, CGNU-L6 `extern` and `prototype` (plan 28, V-34): move a function declaration that
        follows a function definition, or an extern or function declaration inside a function, before the first
        function definition of the file, above its comment (the statement mover, C9). The declaration joins the
        declarations that end right before that place (one blank line between them and the function), or goes there
        followed by a blank line; a declaration out of a function loses its indentation. The blank line the removal
        would leave twice, or right inside a bracket, goes with it. Only a declaration that holds its lines alone,
        with no initializer and no `typedef` (inside a function: `extern`, or only function declarators). Left alone:
        a comment right above the declaration or on its lines, a directive between the first function and the
        declaration, a type, tag, constant or name the declaration uses that is declared between them (it would be
        used before its declaration), a name declared again at file scope, or by a parameter or another declaration of
        the function (a collision), an unparsed region. Proof: the tokens moved as one run (`token_permutation`), and
        no new parse error (`health`).
        (Fixer)
    """

    kind = "move_declaration_up"
    languages = ("c",)
    description = "move the declaration before the first function definition"
    proofs = ("token_permutation", "health")

    def proof(self, context: FixContext, after: str) -> bool:
        """
            One run of tokens moved, and the fixed file is healthy.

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
        return token_permutation(context.source.text, after) and healthy(context, after)

    @staticmethod
    def _movable(unit: CUnit, declaration: Node, function: Node | None) -> bool:
        """
            Whether the declaration itself can move (see class description): storage, initializers, names.

            Parameters
            ----------
            unit : CUnit
                The file.
            declaration : Node
                The DECLARATION.
            function : Node | None
                The function it is in (None at file scope).

            Returns
            ----------
            bool
                True when it can move.
        """
        items: tuple[Node, ...] = tuple(declaration.fields.get("declarators") or ())
        storage: set[str] = set(declaration.fields.get("storage") or ())
        if not items or any(item.kind is NodeKind.INIT_DECLARATOR for item in items) or storage - {"extern", "static"}:
            return False
        declarators: list[Node] = [plain_declarator(item) for item in items]
        functions: bool = all(declarator.fields.get("declares_function") for declarator in declarators)
        if function is not None and ("static" in storage or not ("extern" in storage or functions)):
            return False
        for declarator in declarators:
            name: str = declarator.name or ""
            if not name or (function is not None and len(visible_declarators(unit, declaration, name)) != 1):
                return False
            for child in unit.tree.children:
                if child is declaration or child.kind is NodeKind.FUNCTION_DEFINITION and declarator.fields.get("declares_function"):
                    continue
                if child.kind is NodeKind.FUNCTION_DEFINITION and child.name == name or child.kind is not NodeKind.FUNCTION_DEFINITION and name in declared_names(child):
                    return False
        return True

    def propose(self, context: FixContext) -> tuple[Edit, ...]:
        """
            Compute the edits (see class description).

            Parameters
            ----------
            context : FixContext
                File, diagnostic and check parameters.

            Returns
            ----------
            tuple[Edit, ...]
                The edits.
        """
        unit: CUnit | None = context.unit
        location = context.diagnostic.location
        if unit is None:
            return ()
        found: list[Node] = nodes_at(unit, location.line, location.column, NodeKind.DECLARATION)
        declaration: Node | None = found[0] if found else None
        first: Token | None = declaration.first if declaration is not None else None
        last: Token | None = declaration.last if declaration is not None else None
        if declaration is None or first is None or last is None or last.text != ";" or not whole_lines(unit, first, last) or unit.in_error(first.offset):
            return ()
        function: Node | None = declaration.nearest(NodeKind.FUNCTION_DEFINITION)
        target: Node | None = next((child for child in unit.tree.children if child.kind is NodeKind.FUNCTION_DEFINITION), None)
        if target is None or target.first is None or target.start_offset >= first.offset or not self._movable(unit, declaration, function):
            return ()
        above: Token | None = previous_code(unit, first)
        if above is not None and above.kind is TokenKind.COMMENT and above.end_line == first.line - 1:
            return ()
        destination: int = leading_comment_line(unit, target)
        start: int = context.source.line(destination).start
        if any(start <= directive.tokens[0].offset < first.offset for directive in unit.directives):
            return ()
        used: set[str] = {token.text for token in unit.tokens[first.index:last.index + 1] if token.kind is TokenKind.IDENTIFIER}
        for node in unit.tree.walk():
            if start <= node.start_offset < first.offset and node.kind in TYPE_DECLARING_KINDS and used & declared_names(node):
                return ()
        body: Node | None = function.fields.get("body") if function is not None else None
        drop: frozenset[int] = removal_drop(context, first.line, last.end_line, body)
        indent: str | None = "" if function is not None else None
        if self._joins(unit, context, destination):
            return move_lines(context, first.line, last.end_line, destination - 1, drop, indent=indent)
        return move_lines(context, first.line, last.end_line, destination, drop, indent=indent, suffix=context.eol)

    @staticmethod
    def _joins(unit: CUnit, context: FixContext, destination: int) -> bool:
        """
            Whether the line before the destination is blank and follows a file-scope declaration: the moved
            declaration then goes right after that declaration, before the blank line.

            Parameters
            ----------
            unit : CUnit
                The file.
            context : FixContext
                The fix context.
            destination : int
                Line of the first function definition or of its comment.

            Returns
            ----------
            bool
                True when the declaration joins the one above.
        """
        if not blank(context.line(destination - 1)) or destination < 3:
            return False
        line: Line = context.source.line(destination - 2)
        tokens: list[Token] = [token for token in unit.tokens_on_line(line.number) if token.kind not in LAYOUT_TOKENS]
        if not tokens or tokens[-1].text != ";" or tokens[-1].in_directive:
            return False
        return any(child.kind is NodeKind.DECLARATION and child.last is tokens[-1] for child in unit.tree.children)


class SplitRecordDeclaration(Fixer):
    """
        CGNU-V6 `combined` (plan 28, V-37): declare a structure tag apart from the variables or the typedef of its
        declaration, `struct s { ... } x;` becoming `struct s { ... };` then `struct s x;` on the next line, at the
        indentation of the declaration, and `typedef struct s { ... } s_t;` becoming `struct s { ... };` then
        `typedef struct s s_t;`: the words before the tag (`typedef`, storage classes, qualifiers) go to the second
        declaration. Only a declaration that starts its line, whose declarators follow the closing bracket on the line
        of the `;`. Left alone: an anonymous record (no tag to reuse), anything between `struct` and its tag (an
        attribute), a comment, a splice or a directive before the opening bracket or after the closing one, an
        unparsed region. Proof (`split_record`): the significant tokens of the fixed file are the original ones with
        the words before the tag moved to a new declaration made of them, the tag and the declarators, after a `;`
        written after the record; and no new parse error (`health`).
        (Fixer)
    """

    kind = "split_record_declaration"
    languages = ("c",)
    description = "declare the structure tag on its own"
    proofs = ("split_record", "health")

    def _plan(self, context: FixContext) -> tuple[Node, Node, list[Token], list[Token], tuple[Edit, ...]] | None:
        """
            The declaration, its record, the tokens before the tag keyword, the tokens after the closing bracket, and
            the edits (see class description).

            Parameters
            ----------
            context : FixContext
                File, diagnostic and check parameters.

            Returns
            ----------
            tuple[Node, Node, list[Token], list[Token], tuple[Edit, ...]] | None
                (declaration, record, head tokens, tail tokens, edits), or None when refused.
        """
        unit: CUnit | None = context.unit
        location = context.diagnostic.location
        if unit is None:
            return None
        found: list[Node] = nodes_at(unit, location.line, location.column, NodeKind.DECLARATION, NodeKind.TYPE_DEFINITION)
        declaration: Node | None = found[0] if found else None
        record: Node | None = declaration.fields.get("type_node") if declaration is not None else None
        if declaration is None or record is None or record.kind not in RECORD_KINDS or not record.fields.get("has_body") or not record.name:
            return None
        first: Token | None = declaration.first
        last: Token | None = declaration.last
        keyword: Token | None = record.first
        name: Token | None = record.fields.get("name_token")
        opening: Token | None = record.fields.get("body_open")
        closing: Token | None = record.fields.get("body_close")
        if first is None or last is None or keyword is None or name is None or opening is None or closing is None or last.text != ";":
            return None
        if next_code(unit, keyword) is not name or next_code(unit, name) is not opening or closing.line != last.line or not starts_line(unit, first) or not ends_line(unit, last):
            return None
        if has_trivia_between(unit, first, opening) or has_trivia_between(unit, closing, last) or unit.in_error(first.offset):
            return None
        head: list[Token] = [token for token in unit.tokens[first.index:keyword.index] if token.kind not in LAYOUT_TOKENS]
        tail: list[Token] = [token for token in unit.tokens[closing.index + 1:last.index] if token.kind not in LAYOUT_TOKENS]
        if not tail:
            return None
        text: str = context.source.text
        indent: str = leading_whitespace(context.source.line(first.line))
        words: str = "".join(token.text + " " for token in head)
        declarators: str = text[tail[0].offset:tail[-1].end_offset]
        edits: list[Edit] = []
        if head:
            edits.append(Edit(first.offset, keyword.offset, ""))
        edits.append(Edit(closing.end_offset, last.end_offset, f";{context.eol}{indent}{words}{keyword.text} {name.text} {declarators};"))
        return declaration, record, head, tail, tuple(edits)

    def proof(self, context: FixContext, after: str) -> bool:
        """
            `split_record` (see class description), and the fixed file is healthy.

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
        planned: tuple[Node, Node, list[Token], list[Token], tuple[Edit, ...]] | None = self._plan(context)
        unit: CUnit | None = context.unit
        if planned is None or unit is None:
            return False
        declaration, record, head, tail, _ = planned
        tokens: tuple[Token, ...] = unit.tokens
        keyword: Token = record.first  # type: ignore[assignment]
        name: Token = record.fields["name_token"]
        end: Token = declaration.last  # type: ignore[assignment]
        expected: tuple[tuple[str, str], ...] = (
            code_items(tokens[:declaration.first.index]) + node_items(unit, record) + code_items(tokenize(";"))  # type: ignore[union-attr]
            + code_items(tuple(head)) + code_items((keyword, name)) + code_items(tuple(tail)) + code_items((end,)) + code_items(tokens[end.index + 1:])
        )
        return expected == code_items(tokenize(after)) and healthy(context, after)

    def propose(self, context: FixContext) -> tuple[Edit, ...]:
        """
            Compute the edits (see class description).

            Parameters
            ----------
            context : FixContext
                File, diagnostic and check parameters.

            Returns
            ----------
            tuple[Edit, ...]
                The edits.
        """
        planned: tuple[Node, Node, list[Token], list[Token], tuple[Edit, ...]] | None = self._plan(context)
        return planned[4] if planned is not None else ()
