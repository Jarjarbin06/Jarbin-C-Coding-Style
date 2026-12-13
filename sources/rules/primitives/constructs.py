import re
from collections.abc import Iterator, Mapping
from typing import Any

from sources.analysis.syntax import Node
from sources.analysis.tokens import Token
from sources.analysis.unit import CUnit, FunctionInfo
from sources.constants import ASM_KEYWORDS, BEFORE_COMMENT, LINE_END, LINE_START
from sources.enums import ArgumentType, Layer, NodeKind, TokenKind
from sources.rules.arguments import ArgumentSpec
from sources.rules.definition import CheckDefinition
from sources.rules.primitives.base import CheckRun, Finding, Primitive, node_finding, token_finding
from sources.rules.primitives.layout import gap_after, gap_before, next_code


# Accepted gaps on the side of a token that must not be followed or preceded by whitespace.
ATTACHED_BEFORE: frozenset[str] = frozenset({"", LINE_START})

# Accepted gaps after a token that must not be followed by whitespace.
ATTACHED_AFTER: frozenset[str] = frozenset({"", LINE_END, BEFORE_COMMENT})

# Sides of `token_gap`: "none" forbids whitespace on that side, "any" does not check it.
GAP_SIDES: tuple[str, ...] = ("none", "any")

# Aspects of `brace_usage`.
BRACE_USAGE_ASPECTS: tuple[str, ...] = ("unnecessary", "all_arms", "loop_body")

# Statements that count as one simple statement for `brace_usage`.
SIMPLE_STATEMENT_KINDS: frozenset[NodeKind] = frozenset({
    NodeKind.EXPRESSION_STATEMENT, NodeKind.RETURN_STATEMENT, NodeKind.BREAK_STATEMENT,
    NodeKind.CONTINUE_STATEMENT, NodeKind.GOTO_STATEMENT,
})

# Loops whose body is checked by `brace_usage` (a do-while keeps its braces).
BRACED_LOOP_KINDS: frozenset[NodeKind] = frozenset({NodeKind.WHILE_STATEMENT, NodeKind.FOR_STATEMENT})

# Parts of a multi-line block comment checked by `block_comment`.
BLOCK_COMMENT_PARTS: tuple[str, ...] = ("opening", "leading_star", "closing")

# Aspects of `prototype_form`.
PROTOTYPE_ASPECTS: tuple[str, ...] = ("extern", "parameter_names")

# Kinds of typedef told apart by `typedef_kind`.
TYPEDEF_KINDS: tuple[str, ...] = ("struct", "union", "enum", "pointer", "function_pointer", "other")

# Number literals that stand for false and true.
BOOLEAN_NUMBERS: frozenset[str] = frozenset({"0", "1"})

# Aspects of `bool_value`.
BOOL_ASPECTS: tuple[str, ...] = ("integer_value", "double_negation", "field")

# Qualifiers that may follow the inline assembly keyword.
ASM_QUALIFIERS: frozenset[str] = frozenset({"volatile", "__volatile__", "__volatile", "inline", "__inline__", "goto"})

# Aspects of `asm_template`.
ASM_ASPECTS: tuple[str, ...] = ("one_instruction_per_string", "size")

# Separator that ends every instruction string of a template but the last one.
ASM_INSTRUCTION_END: str = "\\n\\t"


def _function_bodies(unit: CUnit) -> list[tuple[int, int]]:
    """
        Character spans of the function bodies of a file.

        Parameters
        ----------
        unit : CUnit
            The file.

        Returns
        ----------
        list[tuple[int, int]]
            (start offset, end offset) of each body.
    """
    return [(function.node.fields["body"].start_offset, function.node.fields["body"].end_offset) for function in unit.functions]


def export_calls(unit: CUnit, pattern: re.Pattern[str]) -> Iterator[tuple[Token, Token]]:
    """
        File-scope calls of the export macros, such as `EXPORT_SYMBOL(name);`, outside directives and function bodies.

        Parameters
        ----------
        unit : CUnit
            The file.
        pattern : re.Pattern[str]
            Full-match pattern of the export macro names.

        Returns
        ----------
        Iterator[tuple[Token, Token]]
            (macro name token, argument token) of each call with a single identifier argument.
    """
    bodies: list[tuple[int, int]] = _function_bodies(unit)
    for token in unit.tokens:
        if token.kind is not TokenKind.IDENTIFIER or token.in_directive or pattern.fullmatch(token.text) is None:
            continue
        if any(start <= token.offset < end for start, end in bodies):
            continue
        opening: Token | None = next_code(unit, token)
        argument: Token | None = next_code(unit, opening) if opening is not None and opening.text == "(" else None
        closing: Token | None = next_code(unit, argument) if argument is not None else None
        if argument is not None and argument.kind is TokenKind.IDENTIFIER and closing is not None and closing.text == ")":
            yield token, argument


class TokenGap(Primitive):
    """
        Whitespace on each side of tokens given by text (`values`) or of the operator of syntax nodes (`node`,
        e.g. the `.` and `->` of member expressions): `none` forbids whitespace on that side (a line break is
        accepted), `any` does not check it. Directives are not checked.
        (ABC -> Primitive)

        Attributes
        ----------
        kind : str
            "token_gap".
    """

    kind = "token_gap"
    layer = Layer.SYNTAX
    parameters = (
        ArgumentSpec("values", ArgumentType.LIST, default=(), description="Punctuator texts checked."),
        ArgumentSpec("node", ArgumentType.LIST, default=(), item_type=ArgumentType.ENUM, choices=tuple(kind.value for kind in NodeKind), description="Node kinds whose operator token is checked."),
        ArgumentSpec("before", ArgumentType.ENUM, default="any", choices=GAP_SIDES, description="Whitespace before the token."),
        ArgumentSpec("after", ArgumentType.ENUM, default="any", choices=GAP_SIDES, description="Whitespace after the token."),
    )
    default_message = "{code}: no space around '{name}'"

    def validate(self, parameters: Mapping[str, Any], check: CheckDefinition) -> None:
        """
            Require `values` or `node`, and one checked side.

            Parameters
            ----------
            parameters : Mapping[str, Any]
                Bound parameter values.
            check : CheckDefinition
                The check definition.

            Returns
            ----------
            None
                Nothing.

            Raises
            ----------
            ValueError
                Nothing to check.
        """
        if not parameters["values"] and not parameters["node"]:
            raise ValueError("token_gap needs 'values', 'node' or both")
        if parameters["before"] == "any" and parameters["after"] == "any":
            raise ValueError("token_gap needs 'before' or 'after' set to none")

    def _tokens(self, unit: CUnit, values: frozenset[str], kinds: list[NodeKind]) -> list[Token]:
        """
            Tokens checked in a file.

            Parameters
            ----------
            unit : CUnit
                The file.
            values : frozenset[str]
                Punctuator texts.
            kinds : list[NodeKind]
                Node kinds whose operator is checked.

            Returns
            ----------
            list[Token]
                The tokens, in file order.
        """
        found: dict[int, Token] = {}
        if values:
            for token in unit.tokens:
                if token.kind is TokenKind.PUNCTUATOR and token.text in values and not token.in_directive:
                    found[token.index] = token
        if kinds:
            for node in unit.nodes(*kinds):
                operator: Token | None = node.fields.get("operator_token")
                if operator is not None and not operator.in_directive:
                    found[operator.index] = operator
        return [found[index] for index in sorted(found)]

    def run(self, run: CheckRun) -> Iterator[Finding]:
        """
            Run the check (see class description).

            Parameters
            ----------
            run : CheckRun
                Project context, files and parameters.

            Returns
            ----------
            Iterator[Finding]
                The problems found.
        """
        values: frozenset[str] = frozenset(run.parameters["values"])
        kinds: list[NodeKind] = [NodeKind(kind) for kind in run.parameters["node"]]
        before: bool = run.parameters["before"] == "none"
        after: bool = run.parameters["after"] == "none"
        for unit in run.units():
            for token in self._tokens(unit, values, kinds):
                if (before and gap_before(unit, token) not in ATTACHED_BEFORE) or (after and gap_after(unit, token) not in ATTACHED_AFTER):
                    yield token_finding(unit.path, token, value=token.text)


def _is_single(unit: CUnit, compound: Node) -> bool:
    """
        Whether a block holds one simple statement on one line, and no comment.

        Parameters
        ----------
        unit : CUnit
            The file.
        compound : Node
            A COMPOUND_STATEMENT.

        Returns
        ----------
        bool
            True when the braces are not needed.
    """
    if len(compound.children) != 1:
        return False
    statement: Node = compound.children[0]
    if statement.kind not in SIMPLE_STATEMENT_KINDS or statement.line != statement.end_line:
        return False
    first: Token = compound.first  # type: ignore[assignment]
    last: Token = compound.last  # type: ignore[assignment]
    return not any(token.kind is TokenKind.COMMENT for token in unit.tokens[first.index:last.index])


def _arms(statement: Node) -> list[Node]:
    """
        Branches of an if / else if / else chain.

        Parameters
        ----------
        statement : Node
            The first IF_STATEMENT of the chain.

        Returns
        ----------
        list[Node]
            The body of each branch, in order.
    """
    arms: list[Node] = []
    current: Node | None = statement
    while current is not None and current.kind is NodeKind.IF_STATEMENT:
        consequence: Node | None = current.fields.get("consequence")
        if consequence is not None:
            arms.append(consequence)
        current = current.fields.get("alternative")
    if current is not None:
        arms.append(current)
    return arms


class BraceUsage(Primitive):
    """
        Braces around the bodies of control statements. Aspects: `unnecessary` (an if chain where no branch
        needs braces but some have them, or a while/for loop whose braced body is one simple statement),
        `all_arms` (an if chain where one branch needs braces and another has none), `loop_body` (a while, for
        or do loop whose body is neither braced nor a simple statement). A branch needs braces when it holds more
        than one simple statement on one line, or a comment.
        (ABC -> Primitive)

        Attributes
        ----------
        kind : str
            "brace_usage".
    """

    kind = "brace_usage"
    layer = Layer.SYNTAX
    parameters = (
        ArgumentSpec("aspect", ArgumentType.ENUM, required=True, choices=BRACE_USAGE_ASPECTS, description="What is checked."),
    )
    default_message = "{code}: braces"

    def _chain(self, unit: CUnit, statement: Node, aspect: str) -> Iterator[Finding]:
        """
            Problems of one if chain.

            Parameters
            ----------
            unit : CUnit
                The file.
            statement : Node
                The first IF_STATEMENT of the chain.
            aspect : str
                The aspect checked.

            Returns
            ----------
            Iterator[Finding]
                The problems found.
        """
        arms: list[Node] = _arms(statement)
        braced: list[Node] = [arm for arm in arms if arm.kind is NodeKind.COMPOUND_STATEMENT]
        needing: list[Node] = [arm for arm in braced if not _is_single(unit, arm)]
        bare: list[Node] = [arm for arm in arms if arm.kind is not NodeKind.COMPOUND_STATEMENT]
        if aspect == "unnecessary" and braced and not needing and all(arm.kind in SIMPLE_STATEMENT_KINDS for arm in bare):
            yield token_finding(unit.path, braced[0].first, value="unnecessary")  # type: ignore[arg-type]
        elif aspect == "all_arms" and needing and bare:
            yield node_finding(unit.path, bare[0], value="all_arms")

    def run(self, run: CheckRun) -> Iterator[Finding]:
        """
            Run the check (see class description).

            Parameters
            ----------
            run : CheckRun
                Project context, files and parameters.

            Returns
            ----------
            Iterator[Finding]
                The problems found.
        """
        aspect: str = run.parameters["aspect"]
        for unit in run.units():
            found: list[Finding] = []
            if aspect in ("unnecessary", "all_arms"):
                for statement in unit.nodes(NodeKind.IF_STATEMENT):
                    parent: Node | None = statement.parent
                    if parent is not None and parent.kind is NodeKind.IF_STATEMENT and parent.fields.get("alternative") is statement:
                        continue
                    found.extend(self._chain(unit, statement, aspect))
            if aspect == "unnecessary":
                for loop in unit.nodes(*BRACED_LOOP_KINDS):
                    body: Node | None = loop.fields.get("body")
                    if body is not None and body.kind is NodeKind.COMPOUND_STATEMENT and _is_single(unit, body):
                        found.append(token_finding(unit.path, body.first, value="unnecessary"))  # type: ignore[arg-type]
            if aspect == "loop_body":
                for loop in unit.nodes(*BRACED_LOOP_KINDS, NodeKind.DO_STATEMENT):
                    body = loop.fields.get("body")
                    if body is not None and body.kind is not NodeKind.COMPOUND_STATEMENT and body.kind not in SIMPLE_STATEMENT_KINDS:
                        found.append(node_finding(unit.path, body, value="loop_body"))
            yield from sorted(found, key=lambda finding: (finding.line, finding.column))


class BlockComment(Primitive):
    """
        Layout of block comments that span several lines: the opening line holds only `/*` (or `/**`), every
        inner line starts with `*`, and the closing line holds only `*/`.
        (ABC -> Primitive)

        Attributes
        ----------
        kind : str
            "block_comment".
    """

    kind = "block_comment"
    layer = Layer.TOKENS
    parameters = (
        ArgumentSpec("parts", ArgumentType.LIST, default=BLOCK_COMMENT_PARTS, item_type=ArgumentType.ENUM, choices=BLOCK_COMMENT_PARTS, description="Parts of the comment checked."),
    )
    default_message = "{code}: multi-line comment layout ({value})"

    def _problem(self, text: str, parts: frozenset[str]) -> tuple[int, str] | None:
        """
            First layout problem of a multi-line block comment.

            Parameters
            ----------
            text : str
                Text of the comment, from `/*` to `*/`.
            parts : frozenset[str]
                Parts checked.

            Returns
            ----------
            tuple[int, str] | None
                (0-based line inside the comment, part), or None when the layout is right.
        """
        lines: list[str] = text.split("\n")
        if "opening" in parts and lines[0].rstrip().lstrip("/").lstrip("*").strip() != "":
            return 0, "opening"
        if "leading_star" in parts:
            for number, line in enumerate(lines[1:-1], start=1):
                if not line.lstrip().startswith("*"):
                    return number, "leading_star"
        if "closing" in parts and lines[-1].strip() != "*/":
            return len(lines) - 1, "closing"
        return None

    def run(self, run: CheckRun) -> Iterator[Finding]:
        """
            Run the check (see class description).

            Parameters
            ----------
            run : CheckRun
                Project context, files and parameters.

            Returns
            ----------
            Iterator[Finding]
                The problems found.
        """
        parts: frozenset[str] = frozenset(run.parameters["parts"])
        for unit in run.units():
            for token in unit.tokens:
                if not token.is_block_comment or token.line == token.end_line or not token.terminated:
                    continue
                problem: tuple[int, str] | None = self._problem(token.text, parts)
                if problem is not None:
                    yield Finding(unit.path, token.line + problem[0], token.column if problem[0] == 0 else 1, name="/*", value=problem[1], node_key=token.index)


def _has_type(declaration: Node) -> bool:
    """
        Whether a declaration names a type (a call of a macro at file scope, such as `EXPORT_SYMBOL(f);`, is
        parsed as a declaration without one).

        Parameters
        ----------
        declaration : Node
            A DECLARATION node.

        Returns
        ----------
        bool
            True when a type is written.
    """
    specifiers = declaration.fields.get("specifiers")
    return specifiers is not None and (bool(specifiers.type_words) or specifiers.type_node is not None)


class PrototypeForm(Primitive):
    """
        Form of function declarations (prototypes). Aspects: `extern` (a prototype written with the `extern`
        storage class), `parameter_names` (a parameter of a prototype without a name; `void` and `...` are
        not parameters). Calls of macros at file scope, which parse as declarations without a type, are ignored.
        (ABC -> Primitive)

        Attributes
        ----------
        kind : str
            "prototype_form".
    """

    kind = "prototype_form"
    layer = Layer.SYNTAX
    parameters = (
        ArgumentSpec("aspect", ArgumentType.ENUM, required=True, choices=PROTOTYPE_ASPECTS, description="What is checked."),
    )
    where_keys = frozenset({"name"})
    default_message = "{code}: prototype of '{name}'"

    def run(self, run: CheckRun) -> Iterator[Finding]:
        """
            Run the check (see class description).

            Parameters
            ----------
            run : CheckRun
                Project context, files and parameters.

            Returns
            ----------
            Iterator[Finding]
                The problems found.
        """
        aspect: str = run.parameters["aspect"]
        for unit in run.units():
            for function in unit.prototypes:
                if not _has_type(function.node) or not run.selection.name_matches(function.name):
                    continue
                if aspect == "extern":
                    if "extern" in function.storage:
                        keyword: Token | None = next((token for token in function.node.fields["specifiers"].tokens if token.text == "extern"), None)
                        if keyword is not None:
                            yield token_finding(unit.path, keyword, name=function.name, value="extern")
                    continue
                for position, parameter in enumerate(function.parameters, start=1):
                    if parameter.name is None:
                        yield node_finding(unit.path, parameter.node, name=function.name, value=position)


def _typedef_category(definition: Node, declarator: Node) -> str:
    """
        Kind of a typedef (see TYPEDEF_KINDS).

        Parameters
        ----------
        definition : Node
            The TYPE_DEFINITION.
        declarator : Node
            One of its declarators.

        Returns
        ----------
        str
            The kind.
    """
    if declarator.kind is NodeKind.FUNCTION_DECLARATOR:
        return "function_pointer" if declarator.fields.get("pointer_depth") else "other"
    if declarator.fields.get("pointer_depth"):
        return "pointer"
    type_node: Node | None = definition.fields.get("type_node")
    if type_node is not None:
        return {NodeKind.STRUCT_SPECIFIER: "struct", NodeKind.UNION_SPECIFIER: "union", NodeKind.ENUM_SPECIFIER: "enum"}.get(type_node.kind, "other")
    return "other"


class TypedefKind(Primitive):
    """
        Typedefs of the given kinds: struct, union, enum, pointer (to data), function_pointer, or other (any
        remaining type, such as an integer type). The finding is on the new type name.
        (ABC -> Primitive)

        Attributes
        ----------
        kind : str
            "typedef_kind".
    """

    kind = "typedef_kind"
    layer = Layer.SYNTAX
    parameters = (
        ArgumentSpec("kinds", ArgumentType.LIST, required=True, item_type=ArgumentType.ENUM, choices=TYPEDEF_KINDS, description="Typedef kinds reported."),
    )
    where_keys = frozenset({"name"})
    default_message = "{code}: typedef '{name}' ({value})"

    def run(self, run: CheckRun) -> Iterator[Finding]:
        """
            Run the check (see class description).

            Parameters
            ----------
            run : CheckRun
                Project context, files and parameters.

            Returns
            ----------
            Iterator[Finding]
                The problems found.
        """
        kinds: frozenset[str] = frozenset(run.parameters["kinds"])
        for unit in run.units():
            for definition in unit.nodes(NodeKind.TYPE_DEFINITION):
                for item in definition.fields.get("declarators", ()):
                    declarator: Node = item.fields["declarator"] if item.kind is NodeKind.INIT_DECLARATOR else item
                    token: Token | None = declarator.fields.get("name_token")
                    category: str = _typedef_category(definition, declarator)
                    if token is not None and category in kinds and run.selection.name_matches(token.text):
                        yield token_finding(unit.path, token, name=token.text, value=category)


def _type_words(specifiers: Any) -> list[str]:
    """
        Type words of declaration specifiers.

        Parameters
        ----------
        specifiers : Any
            A Specifiers value, or None.

        Returns
        ----------
        list[str]
            The words.
    """
    return list(specifiers.type_words) if specifiers is not None else []


def _is_boolean_literal(node: Node | None) -> bool:
    """
        Whether an expression is the literal 0 or 1.

        Parameters
        ----------
        node : Node | None
            The expression.

        Returns
        ----------
        bool
            True for 0 or 1.
    """
    return node is not None and node.kind is NodeKind.NUMBER_LITERAL and node.fields.get("value") in BOOLEAN_NUMBERS


def _is_double_negation(node: Node | None) -> bool:
    """
        Whether an expression is `!!x`.

        Parameters
        ----------
        node : Node | None
            The expression.

        Returns
        ----------
        bool
            True for a double negation.
    """
    if node is None or node.kind is not NodeKind.UNARY_EXPRESSION or node.fields.get("operator") != "!":
        return False
    operand: Node | None = node.fields.get("operand")
    return operand is not None and operand.kind is NodeKind.UNARY_EXPRESSION and operand.fields.get("operator") == "!"


class BoolValue(Primitive):
    """
        Values given to boolean objects (type names in `type_names`). Aspects: `integer_value` (0 or 1 given to
        a boolean variable or parameter, by its initializer, an assignment, or returned by a boolean function),
        `double_negation` (`!!x` given to a boolean the same ways), `field` (every boolean structure member, for
        review). Variables are known from the declarations and parameters of the enclosing function and from the
        file-scope declarations of the file.
        (ABC -> Primitive)

        Attributes
        ----------
        kind : str
            "bool_value".
    """

    kind = "bool_value"
    layer = Layer.SYNTAX
    parameters = (
        ArgumentSpec("aspect", ArgumentType.ENUM, required=True, choices=BOOL_ASPECTS, description="What is checked."),
        ArgumentSpec("type_names", ArgumentType.LIST, default=("bool", "_Bool"), description="Names of the boolean type."),
    )
    default_message = "{code}: boolean value"

    def _names(self, unit: CUnit, types: frozenset[str], scope: Node) -> set[str]:
        """
            Boolean variables and parameters declared directly in a scope (a function or the file).

            Parameters
            ----------
            unit : CUnit
                The file.
            types : frozenset[str]
                Names of the boolean type.
            scope : Node
                A FUNCTION_DEFINITION or the TRANSLATION_UNIT.

            Returns
            ----------
            set[str]
                The names.
        """
        names: set[str] = set()
        function: bool = scope.kind is NodeKind.FUNCTION_DEFINITION
        declarations: list[Node] = list(scope.descendants(NodeKind.DECLARATION)) if function else [child for child in scope.children if child.kind is NodeKind.DECLARATION]
        for declaration in declarations:
            if not set(_type_words(declaration.fields.get("specifiers"))) & types:
                continue
            for item in declaration.fields.get("declarators", ()):
                declarator: Node = item.fields["declarator"] if item.kind is NodeKind.INIT_DECLARATOR else item
                if not declarator.fields.get("pointer_depth") and not declarator.fields.get("suffixes") and declarator.name:
                    names.add(declarator.name)
        if function:
            for parameter in scope.fields["declarator"].descendants(NodeKind.PARAMETER):
                if parameter.fields.get("type_text") in types and parameter.name:
                    names.add(parameter.name)
        return names

    def _values(self, unit: CUnit, types: frozenset[str]) -> Iterator[Node]:
        """
            Expressions given to boolean objects.

            Parameters
            ----------
            unit : CUnit
                The file.
            types : frozenset[str]
                Names of the boolean type.

            Returns
            ----------
            Iterator[Node]
                The expressions.
        """
        globals_: set[str] = self._names(unit, types, unit.tree)
        for declaration in unit.nodes(NodeKind.DECLARATION):
            if set(_type_words(declaration.fields.get("specifiers"))) & types:
                for item in declaration.fields.get("declarators", ()):
                    if item.kind is NodeKind.INIT_DECLARATOR and not item.fields["declarator"].fields.get("pointer_depth"):
                        yield item.fields["value"]
        for function in unit.functions:
            names: set[str] = globals_ | self._names(unit, types, function.node)
            boolean: bool = bool(set(_type_words(function.node.fields.get("specifiers"))) & types) and not function.declarator.fields.get("pointer_depth")
            for node in function.node.descendants(NodeKind.ASSIGNMENT_EXPRESSION, NodeKind.RETURN_STATEMENT):
                if node.kind is NodeKind.RETURN_STATEMENT:
                    if boolean:
                        yield node.fields.get("value")
                    continue
                left: Node | None = node.fields.get("left")
                if node.fields.get("operator") == "=" and left is not None and left.kind is NodeKind.IDENTIFIER and left.name in names:
                    yield node.fields.get("right")

    def run(self, run: CheckRun) -> Iterator[Finding]:
        """
            Run the check (see class description).

            Parameters
            ----------
            run : CheckRun
                Project context, files and parameters.

            Returns
            ----------
            Iterator[Finding]
                The problems found.
        """
        aspect: str = run.parameters["aspect"]
        types: frozenset[str] = frozenset(run.parameters["type_names"])
        for unit in run.units():
            found: list[Finding] = []
            if aspect == "field":
                for member in unit.nodes(NodeKind.FIELD_DECLARATION):
                    if set(_type_words(member.fields.get("specifiers"))) & types:
                        for item in member.fields.get("declarators", ()):
                            if not item.fields.get("pointer_depth") and item.fields.get("name_token") is not None:
                                found.append(token_finding(unit.path, item.fields["name_token"], name=item.name, value="field"))
            else:
                test = _is_boolean_literal if aspect == "integer_value" else _is_double_negation
                seen: set[int] = set()
                for value in self._values(unit, types):
                    if value is not None and id(value) not in seen and test(value):
                        seen.add(id(value))
                        found.append(node_finding(unit.path, value, value=value.fields.get("value", "!!")))
            yield from sorted(found, key=lambda finding: (finding.line, finding.column))


def _asm_templates(unit: CUnit) -> Iterator[list[Token]]:
    """
        String tokens of the template of each inline assembly statement (before the first `:` or the closing
        parenthesis).

        Parameters
        ----------
        unit : CUnit
            The file.

        Returns
        ----------
        Iterator[list[Token]]
            The strings of each template, in order.
    """
    tokens: tuple[Token, ...] = unit.tokens
    for token in tokens:
        if token.text not in ASM_KEYWORDS or token.in_directive or token.kind not in (TokenKind.IDENTIFIER, TokenKind.KEYWORD):
            continue
        following: Token | None = next_code(unit, token)
        while following is not None and following.text in ASM_QUALIFIERS:
            following = next_code(unit, following)
        if following is None or following.text != "(":
            continue
        strings: list[Token] = []
        depth: int = 0
        index: int = following.index
        while index < len(tokens):
            current: Token = tokens[index]
            if current.text == "(" and current.kind is TokenKind.PUNCTUATOR:
                depth += 1
            elif current.text == ")" and current.kind is TokenKind.PUNCTUATOR:
                depth -= 1
                if depth == 0:
                    break
            elif current.text in (":", "::") and depth == 1:
                break
            elif current.kind is TokenKind.STRING and depth == 1:
                strings.append(current)
            index += 1
        yield strings


def _string_body(token: Token) -> str:
    """
        Content of a string literal, without its prefix and quotes.

        Parameters
        ----------
        token : Token
            A STRING token.

        Returns
        ----------
        str
            The content, escapes kept as written.
    """
    text: str = token.text
    start: int = text.find('"')
    return text[start + 1:-1] if start >= 0 and text.endswith('"') else text


class AsmTemplate(Primitive):
    """
        Template of inline assembly statements. Aspects: `one_instruction_per_string` (each instruction is a
        string of its own on its own line, and every string but the last ends with a newline and a tab escape),
        `size` (statements with more than `max` instruction strings).
        (ABC -> Primitive)

        Attributes
        ----------
        kind : str
            "asm_template".
    """

    kind = "asm_template"
    layer = Layer.TOKENS
    parameters = (
        ArgumentSpec("aspect", ArgumentType.ENUM, required=True, choices=ASM_ASPECTS, description="What is checked."),
        ArgumentSpec("max", ArgumentType.INT, default=10, minimum=1, description="Most instruction strings in one statement (size aspect)."),
    )
    default_message = "{code}: inline assembly template"

    def run(self, run: CheckRun) -> Iterator[Finding]:
        """
            Run the check (see class description).

            Parameters
            ----------
            run : CheckRun
                Project context, files and parameters.

            Returns
            ----------
            Iterator[Finding]
                The problems found.
        """
        aspect: str = run.parameters["aspect"]
        for unit in run.units():
            for strings in _asm_templates(unit):
                if not strings:
                    continue
                if aspect == "size":
                    if len(strings) > run.parameters["max"]:
                        yield token_finding(unit.path, strings[0], value=len(strings), limit=run.parameters["max"])
                    continue
                for position, string in enumerate(strings):
                    body: str = _string_body(string)
                    last: bool = position == len(strings) - 1
                    inner: str = body if last else body.removesuffix(ASM_INSTRUCTION_END)
                    shares_line: bool = position > 0 and strings[position - 1].end_line == string.line
                    if (not last and not body.endswith(ASM_INSTRUCTION_END)) or "\\n" in inner or shares_line:
                        yield token_finding(unit.path, string, value=body)


class SplitString(Primitive):
    """
        String literals made of several pieces on different lines (a string broken across lines).
        (ABC -> Primitive)

        Attributes
        ----------
        kind : str
            "split_string".
    """

    kind = "split_string"
    layer = Layer.SYNTAX
    default_message = "{code}: string broken across lines"

    def run(self, run: CheckRun) -> Iterator[Finding]:
        """
            Run the check (see class description).

            Parameters
            ----------
            run : CheckRun
                Project context, files and parameters.

            Returns
            ----------
            Iterator[Finding]
                The problems found.
        """
        for unit in run.units():
            for literal in unit.nodes(NodeKind.STRING_LITERAL):
                if literal.line != literal.end_line:
                    yield node_finding(unit.path, literal)


class ExportPlacement(Primitive):
    """
        File-scope calls of the export macros (names matching `macros`) whose argument is a function defined in
        the same file must start on the line right after the closing bracket of that function.
        (ABC -> Primitive)

        Attributes
        ----------
        kind : str
            "export_placement".
    """

    kind = "export_placement"
    layer = Layer.SYNTAX
    parameters = (
        ArgumentSpec("macros", ArgumentType.REGEX, required=True, description="Full-match pattern of the export macro names."),
    )
    default_message = "{code}: '{name}' does not follow its function"

    def run(self, run: CheckRun) -> Iterator[Finding]:
        """
            Run the check (see class description).

            Parameters
            ----------
            run : CheckRun
                Project context, files and parameters.

            Returns
            ----------
            Iterator[Finding]
                The problems found.
        """
        pattern: re.Pattern[str] = run.parameters["macros"]
        for unit in run.units():
            definitions: dict[str, FunctionInfo] = {function.name: function for function in unit.functions}
            for token, argument in export_calls(unit, pattern):
                function: FunctionInfo | None = definitions.get(argument.text)
                if function is not None and token.line != function.node.end_line + 1:
                    yield token_finding(unit.path, token, name=argument.text, value=token.text)


class SpecifierBody(Primitive):
    """
        Functions defined with a specifier (such as `inline`) whose body holds more than `max` lines of code
        (lines with code between the braces; blank and comment-only lines do not count).
        (ABC -> Primitive)

        Attributes
        ----------
        kind : str
            "specifier_body".
    """

    kind = "specifier_body"
    layer = Layer.SYNTAX
    parameters = (
        ArgumentSpec("specifier", ArgumentType.STR, required=True, description="Specifier or storage class of the functions measured."),
        ArgumentSpec("max", ArgumentType.INT, required=True, minimum=0, description="Most lines of code in the body."),
    )
    where_keys = frozenset({"name"})
    default_message = "{code}: '{name}' has {value} lines of code (max {limit})"

    def run(self, run: CheckRun) -> Iterator[Finding]:
        """
            Run the check (see class description).

            Parameters
            ----------
            run : CheckRun
                Project context, files and parameters.

            Returns
            ----------
            Iterator[Finding]
                The problems found.
        """
        specifier: str = run.parameters["specifier"]
        limit: int = run.parameters["max"]
        for unit in run.units():
            for function in unit.functions:
                specifiers = function.node.fields.get("specifiers")
                written: set[str] = {token.text for token in specifiers.tokens} if specifiers is not None else set()
                if specifier not in function.storage and specifier not in written:
                    continue
                if not run.selection.name_matches(function.name):
                    continue
                body: Node = function.node.fields["body"]
                first: Token = body.first  # type: ignore[assignment]
                last: Token = body.last  # type: ignore[assignment]
                lines: set[int] = {token.line for token in unit.tokens[first.index + 1:last.index] if token.is_significant or (token.in_directive and token.kind is not TokenKind.WHITESPACE)}
                if len(lines) > limit:
                    yield node_finding(unit.path, function.node, name=function.name, value=len(lines), limit=limit)
