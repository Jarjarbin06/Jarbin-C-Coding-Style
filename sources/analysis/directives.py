from dataclasses import dataclass

from sources.analysis.tokens import Token
from sources.constants import CONDITIONAL_BRANCHES, CONDITIONAL_OPENERS
from sources.enums import TokenKind


@dataclass(frozen=True, slots=True)
class Directive:
    """
        One preprocessor directive, continuation lines included.
        (dataclass)

        Attributes
        ----------
        name : str
            Directive name (`include`, `define`, `ifndef`...), or "" for a null directive (`#` alone).
        tokens : tuple[Token, ...]
            Tokens of the directive, from the `#` to the last token before the end of line.
        operand : str
            Text after the directive name, with line splices removed and spaces trimmed.
        depth : int
            Conditional nesting depth: number of enclosing `#if*` blocks (`#else`/`#elif`/`#endif` are at the
            depth of their opener).
        continued : bool
            Whether the directive spans several physical lines (line splices).
    """

    name: str
    tokens: tuple[Token, ...]
    operand: str
    depth: int
    continued: bool

    @property
    def line(self) -> int:
        """
            1-based line of the `#`.

            Returns
            ----------
            int
                The line.
        """
        return self.tokens[0].line

    @property
    def column(self) -> int:
        """
            1-based column of the `#`.

            Returns
            ----------
            int
                The column.
        """
        return self.tokens[0].column

    @property
    def end_line(self) -> int:
        """
            1-based line of the last token of the directive.

            Returns
            ----------
            int
                The line.
        """
        return self.tokens[-1].end_line

    @property
    def operand_tokens(self) -> tuple[Token, ...]:
        """
            Non-trivia tokens after the directive name.

            Returns
            ----------
            tuple[Token, ...]
                The operand tokens.
        """
        return tuple(token for token in self.tokens[1:] if not token.is_trivia)


@dataclass(frozen=True, slots=True)
class MacroDefinition:
    """
        A `#define` directive, split into its parts.
        (dataclass)

        Attributes
        ----------
        name : str
            Macro name.
        name_token : Token
            Token of the macro name.
        parameters : tuple[str, ...] | None
            Parameter names of a function-like macro (`...` kept as is), or None for an object-like macro.
        body : tuple[Token, ...]
            Tokens of the replacement list (trivia included).
        directive : Directive
            The directive itself.
    """

    name: str
    name_token: Token
    parameters: tuple[str, ...] | None
    body: tuple[Token, ...]
    directive: Directive

    @property
    def code(self) -> tuple[Token, ...]:
        """
            Significant tokens of the replacement list: neither trivia nor line splices (plan 28, C10).

            Returns
            ----------
            tuple[Token, ...]
                The tokens, in order.
        """
        return tuple(token for token in self.body if not token.is_trivia and token.kind is not TokenKind.LINE_SPLICE)

    @property
    def parameter_tokens(self) -> tuple[Token, ...]:
        """
            Tokens of the parameter names of a function-like macro, `...` included (plan 28, C10).

            Returns
            ----------
            tuple[Token, ...]
                The tokens, in order (empty for an object-like macro).
        """
        if self.parameters is None:
            return ()
        operand: tuple[Token, ...] = self.directive.operand_tokens
        names: list[Token] = []
        for token in operand[2:]:
            if token.text == ")":
                break
            if token.text != ",":
                names.append(token)
        return tuple(names)

    def parameter_uses(self, name: str | None = None) -> tuple[Token, ...]:
        """
            Identifier tokens of the replacement list that name a parameter (plan 28, C10).

            Parameters
            ----------
            name : str | None
                Only the uses of this parameter (None: of every parameter).

            Returns
            ----------
            tuple[Token, ...]
                The tokens, in order (empty for an object-like macro).
        """
        names: frozenset[str] = frozenset(self.parameters or ()) if name is None else frozenset({name}) & frozenset(self.parameters or ())
        return tuple(token for token in self.code if token.kind is TokenKind.IDENTIFIER and token.text in names)


@dataclass(frozen=True, slots=True)
class Include:
    """
        An `#include` directive.
        (dataclass)

        Attributes
        ----------
        target : str
            Included path, without its delimiters (empty when the operand is a macro).
        system : bool
            True for `<...>`, False for `"..."`.
        directive : Directive
            The directive itself.
    """

    target: str
    system: bool
    directive: Directive


def _operand_text(tokens: tuple[Token, ...]) -> str:
    """
        Text of the operand tokens of a directive, without line splices.

        Parameters
        ----------
        tokens : tuple[Token, ...]
            Tokens after the directive name.

        Returns
        ----------
        str
            The trimmed operand text.
    """
    return "".join(" " if token.kind is TokenKind.LINE_SPLICE else token.text for token in tokens).strip()


def collect_directives(tokens: tuple[Token, ...]) -> tuple[Directive, ...]:
    """
        Group the tokens of a file into preprocessor directives.

        Parameters
        ----------
        tokens : tuple[Token, ...]
            Every token of the file.

        Returns
        ----------
        tuple[Directive, ...]
            The directives, in order.
    """
    directives: list[Directive] = []
    depth: int = 0
    index: int = 0
    while index < len(tokens):
        token: Token = tokens[index]
        if token.kind is not TokenKind.DIRECTIVE:
            index += 1
            continue
        end: int = index + 1
        while end < len(tokens) and tokens[end].in_directive:
            end += 1
        group: tuple[Token, ...] = tokens[index:end]
        name: str = token.text.lstrip("#%:").strip()
        if name in CONDITIONAL_BRANCHES or name == "endif":
            depth = max(depth - 1, 0)
        directives.append(Directive(
            name=name,
            tokens=group,
            operand=_operand_text(group[1:]),
            depth=depth,
            continued=any(part.kind is TokenKind.LINE_SPLICE for part in group),
        ))
        if name in CONDITIONAL_OPENERS or name in CONDITIONAL_BRANCHES:
            depth += 1
        index = end
    return tuple(directives)


def collect_macros(directives: tuple[Directive, ...]) -> tuple[MacroDefinition, ...]:
    """
        Extract the `#define` directives.

        Parameters
        ----------
        directives : tuple[Directive, ...]
            Directives of a file.

        Returns
        ----------
        tuple[MacroDefinition, ...]
            The macro definitions, in order.
    """
    macros: list[MacroDefinition] = []
    for directive in directives:
        if directive.name != "define":
            continue
        significant: tuple[Token, ...] = directive.operand_tokens
        if not significant or significant[0].kind not in (TokenKind.IDENTIFIER, TokenKind.KEYWORD):
            continue
        name_token: Token = significant[0]
        parameters: tuple[str, ...] | None = None
        if len(significant) > 1 and significant[1].text == "(" and significant[1].offset == name_token.end_offset:
            names: list[str] = []
            for part in significant[2:]:
                if part.text == ")":
                    break
                if part.text != ",":
                    names.append(part.text)
            parameters = tuple(names)
        body: tuple[Token, ...] = tuple(part for part in directive.tokens if part.in_macro_body)
        macros.append(MacroDefinition(name_token.text, name_token, parameters, body, directive))
    return tuple(macros)


def collect_includes(directives: tuple[Directive, ...]) -> tuple[Include, ...]:
    """
        Extract the `#include` directives.

        Parameters
        ----------
        directives : tuple[Directive, ...]
            Directives of a file.

        Returns
        ----------
        tuple[Include, ...]
            The includes, in order.
    """
    includes: list[Include] = []
    for directive in directives:
        if directive.name != "include":
            continue
        operand: tuple[Token, ...] = directive.operand_tokens
        if operand and operand[0].kind is TokenKind.HEADER_NAME:
            includes.append(Include(operand[0].text[1:-1], True, directive))
        elif operand and operand[0].kind is TokenKind.STRING:
            includes.append(Include(operand[0].text.strip('"'), False, directive))
        else:
            includes.append(Include("", False, directive))
    return tuple(includes)
