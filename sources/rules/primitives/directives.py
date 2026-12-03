import re
from collections.abc import Iterator

from sources.analysis.directives import Directive, MacroDefinition
from sources.analysis.tokens import Token
from sources.analysis.unit import CUnit
from sources.enums import ArgumentType, Layer, TokenKind
from sources.rules.arguments import ArgumentSpec
from sources.rules.primitives.base import CheckRun, Finding, Primitive


# Token kinds accepted as the whole body of a "literal" macro.
LITERAL_KINDS: frozenset[TokenKind] = frozenset({TokenKind.NUMBER, TokenKind.STRING, TokenKind.CHAR})


def _directive_finding(unit: CUnit, directive: Directive, **values: object) -> Finding:
    """
        Finding located on a directive (from its `#` to the end of its last line).

        Parameters
        ----------
        unit : CUnit
            The file.
        directive : Directive
            The directive.
        **values : object
            Other Finding fields.

        Returns
        ----------
        Finding
            The finding.
    """
    last: Token = directive.tokens[-1]
    values.setdefault("name", directive.name)
    return Finding(unit.path, directive.line, directive.column, last.end_line, last.end_column, node_key=id(directive), **values)  # type: ignore[arg-type]


def _is_literal_body(macro: MacroDefinition) -> bool:
    """
        Whether a macro body is a single literal, possibly signed and parenthesised (`42`, `(-1)`, `"text"`).

        Parameters
        ----------
        macro : MacroDefinition
            The macro.

        Returns
        ----------
        bool
            True for a literal body.
    """
    significant: list[Token] = [token for token in macro.body if not token.is_trivia]
    while len(significant) >= 2 and significant[0].text == "(" and significant[-1].text == ")":
        significant = significant[1:-1]
    if significant and significant[0].text in ("-", "+"):
        significant = significant[1:]
    if significant and all(token.kind is TokenKind.STRING for token in significant):
        return True
    return len(significant) == 1 and significant[0].kind in LITERAL_KINDS


class DirectiveCheck(Primitive):
    """
        Constraints on preprocessor directives: required or forbidden operand, no line continuation, forbidden
        tokens in macro bodies, literal-only bodies for object-like macros.
        (ABC -> Primitive)

        Attributes
        ----------
        kind : str
            "directive".
    """

    kind = "directive"
    layer = Layer.TOKENS
    parameters = (
        ArgumentSpec("names", ArgumentType.LIST, required=True, description="Directive names checked (include, define, pragma...)."),
        ArgumentSpec("operand_pattern", ArgumentType.REGEX, description="The operand must match (search) this pattern."),
        ArgumentSpec("operand_forbid", ArgumentType.REGEX, description="The operand must not match (search) this pattern."),
        ArgumentSpec("forbid_continuation", ArgumentType.BOOL, default=False, description="Forbid line continuations (backslash-newline)."),
        ArgumentSpec("body_forbid", ArgumentType.LIST, default=(), description="Token texts forbidden in macro bodies."),
        ArgumentSpec("require_literal_body", ArgumentType.BOOL, default=False, description="Object-like macros with a body must expand to a single literal."),
        ArgumentSpec("any_directive", ArgumentType.BOOL, default=False, description="Report every directive of the given names (no other condition)."),
    )
    default_message = "{code}: invalid #{name} directive"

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
        names: frozenset[str] = frozenset(run.parameters["names"])
        required: re.Pattern[str] | None = run.parameters["operand_pattern"]
        forbidden: re.Pattern[str] | None = run.parameters["operand_forbid"]
        body_forbid: frozenset[str] = frozenset(run.parameters["body_forbid"])
        for unit in run.units():
            macros: dict[int, MacroDefinition] = {id(macro.directive): macro for macro in unit.macros}
            for directive in unit.directives:
                if directive.name not in names:
                    continue
                if run.parameters["any_directive"]:
                    yield _directive_finding(unit, directive, value=directive.operand)
                    continue
                if required is not None and not required.search(directive.operand):
                    yield _directive_finding(unit, directive, value=directive.operand)
                    continue
                if forbidden is not None and forbidden.search(directive.operand):
                    yield _directive_finding(unit, directive, value=directive.operand)
                    continue
                if run.parameters["forbid_continuation"] and directive.continued:
                    yield _directive_finding(unit, directive, value=directive.operand)
                    continue
                macro: MacroDefinition | None = macros.get(id(directive))
                if macro is None:
                    continue
                bad: list[Token] = [token for token in macro.body if token.text in body_forbid and token.kind is TokenKind.PUNCTUATOR]
                if bad:
                    yield _directive_finding(unit, directive, value=bad[0].text, name=macro.name)
                    continue
                has_body: bool = any(not token.is_trivia for token in macro.body)
                if run.parameters["require_literal_body"] and macro.parameters is None and has_body and not _is_literal_body(macro):
                    yield _directive_finding(unit, directive, value=directive.operand, name=macro.name)


class IncludeGuard(Primitive):
    """
        Headers are wrapped in `#ifndef X` / `#define X` / ... / `#endif`: the guard is the first directive, its
        `#endif` is the last one, and only comments and blank lines are outside it (`#pragma once` does not count).
        (ABC -> Primitive)

        Attributes
        ----------
        kind : str
            "include_guard".
    """

    kind = "include_guard"
    layer = Layer.TOKENS
    default_message = "{code}: header is not protected by an include guard ({value})"

    def _problem(self, unit: CUnit) -> tuple[int, int, str] | None:
        """
            First problem of the include guard of a header.

            Parameters
            ----------
            unit : CUnit
                The header.

            Returns
            ----------
            tuple[int, int, str] | None
                (line, column, reason), or None when the guard is correct.
        """
        directives: tuple[Directive, ...] = unit.directives
        code: list[Token] = [token for token in unit.tokens if token.is_significant]
        if not directives or directives[0].name != "ifndef":
            return 1, 1, "missing #ifndef"
        opening: Directive = directives[0]
        guard: str = opening.operand.split()[0] if opening.operand.split() else ""
        if code and code[0].offset < opening.tokens[0].offset:
            return code[0].line, code[0].column, "code before #ifndef"
        if len(directives) < 3 or directives[1].name != "define" or (directives[1].operand.split() or [""])[0] != guard:
            return opening.line, opening.column, f"#ifndef {guard} is not followed by #define {guard}"
        closing: Directive = directives[-1]
        if closing.name != "endif" or closing.depth != 0:
            return closing.line, closing.column, "the last directive is not the closing #endif"
        for directive in directives[1:-1]:
            if directive.depth == 0:
                return directive.line, directive.column, "directive outside the include guard"
        after: list[Token] = [token for token in code if token.offset > closing.tokens[0].offset]
        if after:
            return after[0].line, after[0].column, "code after #endif"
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
        for unit in run.units():
            problem: tuple[int, int, str] | None = self._problem(unit)
            if problem is not None:
                yield Finding(unit.path, problem[0], problem[1], value=problem[2], node_key=unit.path)
