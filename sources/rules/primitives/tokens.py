from collections.abc import Iterator, Mapping
from typing import Any

from sources.constants import DEFAULT_TOKEN_EXCLUDED_CONTEXTS
from sources.enums import ArgumentType, CodeContext, Layer, TokenKind
from sources.rules.arguments import ArgumentSpec
from sources.rules.definition import CheckDefinition
from sources.rules.primitives.base import CheckRun, Finding, Primitive, token_finding


class TokenForbid(Primitive):
    """
        Forbid tokens by kind and/or exact text, in the selected contexts. Comments and strings are skipped by
        default, unless the forbidden kinds are comments or strings themselves.
        (ABC -> Primitive)

        Attributes
        ----------
        kind : str
            "token_forbid".
    """

    kind = "token_forbid"
    layer = Layer.TOKENS
    parameters = (
        ArgumentSpec("kinds", ArgumentType.LIST, default=(), item_type=ArgumentType.ENUM, choices=tuple(kind.value for kind in TokenKind), description="Forbidden token kinds (empty: any kind)."),
        ArgumentSpec("values", ArgumentType.LIST, default=(), description="Forbidden token texts (empty: any text)."),
    )
    where_keys = frozenset({"context", "not_context", "name"})
    default_message = "{code}: '{name}' is forbidden"

    def validate(self, parameters: Mapping[str, Any], check: CheckDefinition) -> None:
        """
            Require `kinds` or `values`.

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
                Neither `kinds` nor `values` is given.
        """
        if not parameters["kinds"] and not parameters["values"]:
            raise ValueError("token_forbid needs 'kinds', 'values' or both")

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
        kinds: frozenset[TokenKind] = frozenset(TokenKind(kind) for kind in run.parameters["kinds"])
        values: frozenset[str] = frozenset(run.parameters["values"])
        excluded: set[CodeContext] = set(DEFAULT_TOKEN_EXCLUDED_CONTEXTS)
        if TokenKind.COMMENT in kinds:
            excluded.discard(CodeContext.COMMENT)
        if kinds & {TokenKind.STRING, TokenKind.CHAR, TokenKind.HEADER_NAME}:
            excluded.discard(CodeContext.STRING)
        default_excluded: frozenset[CodeContext] = frozenset(excluded)
        for unit in run.units():
            for token in unit.tokens:
                if kinds and token.kind not in kinds:
                    continue
                if values and token.text not in values:
                    continue
                if run.token_selected(unit, token, default_excluded):
                    yield token_finding(unit.path, token, value=token.text)
