from collections.abc import Iterator, Mapping
from types import MappingProxyType
from typing import Any

from sources.constants import DEFAULT_TOKEN_EXCLUDED_CONTEXTS, TOKEN_KIND_CONTEXTS
from sources.diagnostics.directives import is_directive_comment
from sources.enums import ArgumentType, CodeContext, Layer, TokenKind
from sources.rules.arguments import ArgumentSpec
from sources.rules.definition import CheckDefinition
from sources.languages.frontend import Vocabulary
from sources.rules.primitives import generic
from sources.rules.primitives.base import CheckRun, Finding, Primitive, token_finding, unknown_vocabulary


class TokenForbid(Primitive):
    """
        Forbid tokens by kind and/or exact text, in the selected contexts. Comments and strings are skipped by
        default, unless the forbidden kinds are comments or strings themselves; a JCCS directive comment is never
        forbidden (plan 37, HARDEN-16). It accepts every language whose
        frontend gives tokens: on a language other than C, `kinds` names token kinds of its vocabulary or common kinds
        aliased to them, and the contexts of a token come from its kind (`comment`, `string`).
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
    languages = ("*",)
    vocabulary_parameters = MappingProxyType({"kinds": "token"})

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

    def check_vocabulary(self, check: CheckDefinition, parameters: Mapping[str, Any], language: str, vocabulary: Vocabulary) -> None:
        """
            Also require the `kinds` to be token names of the language.

            Parameters
            ----------
            check : CheckDefinition
                The check.
            parameters : Mapping[str, Any]
                Bound parameter values.
            language : str
                Language of the rule.
            vocabulary : Vocabulary
                Vocabulary of its frontend.

            Returns
            ----------
            None
                Nothing.

            Raises
            ----------
            ValueError
                A kind or a context is unknown to the language.
        """
        super().check_vocabulary(check, parameters, language, vocabulary)
        unknown_vocabulary("token kind", parameters["kinds"], vocabulary.token_names, language)

    def _generic(self, run: CheckRun, values: frozenset[str]) -> Iterator[Finding]:
        """
            The check on the files of a language other than C, through the generic `Token` protocol.

            Parameters
            ----------
            run : CheckRun
                Project context, files and parameters.
            values : frozenset[str]
                Forbidden token texts (empty: any text).

            Returns
            ----------
            Iterator[Finding]
                The problems found.
        """
        for unit, vocabulary in run.language_units():
            kinds: frozenset[str] = generic.expand_tokens(vocabulary, run.parameters["kinds"])
            excluded: set[str] = set(TOKEN_KIND_CONTEXTS)
            excluded.difference_update(context for context in TOKEN_KIND_CONTEXTS if kinds & vocabulary.token_kinds_of(context))
            for token in unit.tokens:
                if run.parameters["kinds"] and token.kind not in kinds:
                    continue
                if values and token.text not in values:
                    continue
                if is_directive_comment(token.text) and vocabulary.token_kinds_of("comment") and token.kind in vocabulary.token_kinds_of("comment"):
                    continue
                if run.selection.name_matches(token.text) and run.selection.contexts_match(generic.token_contexts(token, vocabulary), frozenset(excluded)):  # type: ignore[arg-type]
                    yield token_finding(unit.source.path, token, value=token.text)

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
        yield from self._generic(run, values)
        units: list[Any] = list(run.units())
        if not units:
            return
        kinds: frozenset[TokenKind] = frozenset(TokenKind(kind) for kind in run.parameters["kinds"])
        excluded: set[CodeContext] = set(DEFAULT_TOKEN_EXCLUDED_CONTEXTS)
        if TokenKind.COMMENT in kinds:
            excluded.discard(CodeContext.COMMENT)
        if kinds & {TokenKind.STRING, TokenKind.CHAR, TokenKind.HEADER_NAME}:
            excluded.discard(CodeContext.STRING)
        default_excluded: frozenset[CodeContext] = frozenset(excluded)
        for unit in units:
            for token in unit.tokens:
                if kinds and token.kind not in kinds:
                    continue
                if values and token.text not in values:
                    continue
                if token.kind is TokenKind.COMMENT and is_directive_comment(token.text):
                    continue
                if run.token_selected(unit, token, default_excluded):
                    yield token_finding(unit.path, token, value=token.text)
