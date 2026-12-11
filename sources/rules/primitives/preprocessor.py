from collections.abc import Iterator

from sources.analysis.directives import Directive, MacroDefinition
from sources.analysis.tokens import Token
from sources.analysis.unit import CUnit
from sources.enums import ArgumentType, Layer, TokenKind
from sources.rules.arguments import ArgumentSpec
from sources.rules.primitives.base import CheckRun, Finding, Primitive


# Aspects of `macro_shape`.
MACRO_ASPECTS: tuple[str, ...] = (
    "multiple_statements", "control_flow", "unused_parameters", "void_cast", "constant_parentheses", "parameter_parentheses",
)

# Keywords that leave the function that expands a macro.
CONTROL_FLOW_KEYWORDS: frozenset[str] = frozenset({"return", "goto"})

# Operators that make the body of an object-like macro an expression.
EXPRESSION_OPERATORS: frozenset[str] = frozenset({
    "+", "-", "*", "/", "%", "|", "&", "^", "~", "!", "<<", ">>", "<", ">", "<=", ">=", "==", "!=", "&&", "||", "?", ":",
})

# Tokens after which a macro parameter needs no parentheses.
SAFE_BEFORE_PARAMETER: frozenset[str] = frozenset({"(", ",", "[", "{", ";", "=", "#", "##", "return"})

# Tokens before which a macro parameter needs no parentheses.
SAFE_AFTER_PARAMETER: frozenset[str] = frozenset({")", ",", "]", "}", ";", "##"})

# Tokens after which a parameter name is a member name, not a parameter use.
MEMBER_OPERATORS: frozenset[str] = frozenset({".", "->"})

# Directives that open a conditional block.
CONDITIONAL_OPENERS: frozenset[str] = frozenset({"if", "ifdef", "ifndef"})

# Every conditional directive.
CONDITIONAL_DIRECTIVES: frozenset[str] = frozenset({"if", "ifdef", "ifndef", "elif", "elifdef", "elifndef", "else", "endif"})

# Aspects of `conditional_block`.
CONDITIONAL_ASPECTS: tuple[str, ...] = ("in_function", "endif_comment")


def _directive_finding(directive: Directive, path: str, name: str, value: object) -> Finding:
    """
        Finding located on a directive.

        Parameters
        ----------
        directive : Directive
            The directive.
        path : str
            File of the directive.
        name : str
            Name shown by `{name}`.
        value : object
            Value shown by `{value}`.

        Returns
        ----------
        Finding
            The finding.
    """
    last: Token = directive.tokens[-1]
    return Finding(path, directive.line, directive.column, last.end_line, last.end_column, name=name, value=value, node_key=(id(directive), value))


def _significant(macro: MacroDefinition) -> list[Token]:
    """
        Tokens of a macro body that are not trivia.

        Parameters
        ----------
        macro : MacroDefinition
            The macro.

        Returns
        ----------
        list[Token]
            The tokens.
    """
    return [token for token in macro.body if not token.is_trivia and token.kind is not TokenKind.LINE_SPLICE]


def _wrapped(tokens: list[Token], opening: str, closing: str) -> bool:
    """
        Whether a token list is one bracketed group (`(...)`), the first bracket closing at the last token.

        Parameters
        ----------
        tokens : list[Token]
            The tokens.
        opening : str
            Opening bracket.
        closing : str
            Closing bracket.

        Returns
        ----------
        bool
            True when wrapped.
    """
    if len(tokens) < 2 or tokens[0].text != opening or tokens[-1].text != closing:
        return False
    depth: int = 0
    for position, token in enumerate(tokens):
        if token.text == opening:
            depth += 1
        elif token.text == closing:
            depth -= 1
            if depth == 0 and position != len(tokens) - 1:
                return False
    return True


def _multiple_statements(tokens: list[Token]) -> bool:
    """
        Whether a macro body holds several statements that are not wrapped in `do { ... } while (0)` or in a
        statement expression `({ ... })`.

        Parameters
        ----------
        tokens : list[Token]
            Significant tokens of the body.

        Returns
        ----------
        bool
            True for unwrapped statements.
    """
    if not tokens or tokens[0].text == "do" or (len(tokens) > 1 and tokens[0].text == "(" and tokens[1].text == "{"):
        return False
    depth: int = 0
    semicolons: list[int] = []
    for position, token in enumerate(tokens):
        if token.text == "(":
            depth += 1
        elif token.text == ")":
            depth -= 1
        elif token.text == ";" and depth == 0:
            semicolons.append(position)
    return len(semicolons) > 1 or (len(semicolons) == 1 and semicolons[0] != len(tokens) - 1)


def _unparenthesized(tokens: list[Token], parameters: tuple[str, ...]) -> list[Token]:
    """
        Uses of macro parameters next to a token that may bind more tightly than the argument.

        Parameters
        ----------
        tokens : list[Token]
            Significant tokens of the body.
        parameters : tuple[str, ...]
            Parameter names.

        Returns
        ----------
        list[Token]
            The parameter tokens that need parentheses.
    """
    found: list[Token] = []
    for position, token in enumerate(tokens):
        if token.kind is not TokenKind.IDENTIFIER or token.text not in parameters:
            continue
        before: str = tokens[position - 1].text if position > 0 else "("
        after: str = tokens[position + 1].text if position + 1 < len(tokens) else ")"
        if before in MEMBER_OPERATORS:
            continue
        if before not in SAFE_BEFORE_PARAMETER or after not in SAFE_AFTER_PARAMETER:
            found.append(token)
    return found


class MacroShape(Primitive):
    """
        Shape of `#define` bodies. Aspects: `multiple_statements` (several statements not wrapped in a do-while
        block or a statement expression), `control_flow` (`return` or `goto` in the body), `unused_parameters`
        (a named parameter of a function-like macro absent from its body), `void_cast` (a `(void)` cast in the
        body), `constant_parentheses` (an object-like macro whose body is an expression with an operator, not
        wrapped in parentheses), `parameter_parentheses` (a parameter used next to a token that may bind more
        tightly than the argument, outside parentheses).
        (ABC -> Primitive)

        Attributes
        ----------
        kind : str
            "macro_shape".
    """

    kind = "macro_shape"
    layer = Layer.TOKENS
    parameters = (
        ArgumentSpec("aspect", ArgumentType.ENUM, required=True, choices=MACRO_ASPECTS, description="What is checked."),
    )
    default_message = "{code}: macro '{name}'"

    def _problems(self, macro: MacroDefinition, aspect: str) -> list[str]:
        """
            Problems of one macro for an aspect.

            Parameters
            ----------
            macro : MacroDefinition
                The macro.
            aspect : str
                The aspect.

            Returns
            ----------
            list[str]
                One value per problem (empty when the macro is fine).
        """
        tokens: list[Token] = _significant(macro)
        parameters: tuple[str, ...] = tuple(name for name in macro.parameters or () if name != "...")
        if aspect == "multiple_statements":
            return ["statements"] if _multiple_statements(tokens) else []
        if aspect == "control_flow":
            return [token.text for token in tokens if token.text in CONTROL_FLOW_KEYWORDS][:1]
        if aspect == "unused_parameters":
            if macro.parameters is None:
                return []
            used: set[str] = {token.text for token in tokens if token.kind is TokenKind.IDENTIFIER}
            return [name for name in parameters if name not in used]
        if aspect == "void_cast":
            texts: list[str] = [token.text for token in tokens]
            return ["(void)"] if any(texts[position:position + 3] == ["(", "void", ")"] for position in range(len(texts))) else []
        if aspect == "constant_parentheses":
            if macro.parameters is not None or len(tokens) < 2 or _wrapped(tokens, "(", ")"):
                return []
            return [macro.directive.operand] if any(token.kind is TokenKind.PUNCTUATOR and token.text in EXPRESSION_OPERATORS for token in tokens) else []
        if macro.parameters is None:
            return []
        return list(dict.fromkeys(token.text for token in _unparenthesized(tokens, parameters)))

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
            for macro in unit.macros:
                if not run.selection.name_matches(macro.name):
                    continue
                for value in self._problems(macro, aspect):
                    yield _directive_finding(macro.directive, unit.path, macro.name, value)


def _endif_openers(directives: tuple[Directive, ...]) -> dict[int, Directive]:
    """
        Opening directive of each `#endif`.

        Parameters
        ----------
        directives : tuple[Directive, ...]
            Directives of a file, in order.

        Returns
        ----------
        dict[int, Directive]
            Opener by id of the `#endif`.
    """
    openers: dict[int, Directive] = {}
    stack: list[Directive] = []
    for directive in directives:
        if directive.name in CONDITIONAL_OPENERS:
            stack.append(directive)
        elif directive.name == "endif" and stack:
            openers[id(directive)] = stack.pop()
    return openers


def _has_comment(unit: CUnit, directive: Directive) -> bool:
    """
        Whether a comment follows a directive on its line.

        Parameters
        ----------
        unit : CUnit
            The file.
        directive : Directive
            The directive.

        Returns
        ----------
        bool
            True when a comment is on the line.
    """
    return any(token.kind is TokenKind.COMMENT for token in unit.tokens_on_line(directive.end_line))


class ConditionalBlock(Primitive):
    """
        Conditional preprocessor blocks. Aspects: `in_function` (a conditional directive inside a function
        body), `endif_comment` (an `#endif` closing a block of more than `max_lines` lines without a comment on
        its line).
        (ABC -> Primitive)

        Attributes
        ----------
        kind : str
            "conditional_block".
    """

    kind = "conditional_block"
    layer = Layer.SYNTAX
    parameters = (
        ArgumentSpec("aspect", ArgumentType.ENUM, required=True, choices=CONDITIONAL_ASPECTS, description="What is checked."),
        ArgumentSpec("max_lines", ArgumentType.INT, default=10, minimum=0, description="Longest block that may end without a comment (endif_comment aspect)."),
    )
    default_message = "{code}: #{name}"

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
            if aspect == "in_function":
                bodies: list[tuple[int, int]] = [(function.node.fields["body"].start_offset, function.node.fields["body"].end_offset) for function in unit.functions]
                for directive in unit.directives:
                    offset: int = directive.tokens[0].offset
                    if directive.name in CONDITIONAL_DIRECTIVES and any(start < offset < end for start, end in bodies):
                        yield _directive_finding(directive, unit.path, directive.name, directive.operand)
                continue
            openers: dict[int, Directive] = _endif_openers(unit.directives)
            for directive in unit.directives:
                opener: Directive | None = openers.get(id(directive))
                if opener is None:
                    continue
                length: int = directive.line - opener.end_line - 1
                if length > run.parameters["max_lines"] and not _has_comment(unit, directive):
                    yield Finding(unit.path, directive.line, directive.column, name=opener.operand, value=length, limit=run.parameters["max_lines"], node_key=id(directive))
