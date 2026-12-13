from collections.abc import Iterable, Mapping, Sequence
from types import MappingProxyType
from typing import Any

from sources.analysis.facts import FileFacts, extract_facts, lexical_typedef_names
from sources.analysis.source import SourceFile
from sources.analysis.unit import CUnit, build_unit, lex_unit
from sources.enums import CodeContext, Layer, NodeKind, TokenKind
from sources.fixers.verify import syntax_health, whitespace_only
from sources.languages.frontend import Health, LanguageFrontend, Unit, Verifier, Vocabulary


# Token kinds of C that carry no meaning.
C_TRIVIA_KINDS: frozenset[str] = frozenset({TokenKind.WHITESPACE.value, TokenKind.NEWLINE.value, TokenKind.COMMENT.value})

# Common node kinds of the C vocabulary that stand for several C kinds (plan 20, section 5.3).
C_ALIASES: Mapping[str, frozenset[str]] = MappingProxyType({
    "loop": frozenset({NodeKind.WHILE_STATEMENT.value, NodeKind.FOR_STATEMENT.value, NodeKind.DO_STATEMENT.value}),
})


class CVerifier(Verifier):
    """
        Safe-fix verification of C (plan 20, section 8, LANG-09): the significant tokens are unchanged and the
        syntax is not worse (no new error region, same number of functions).
        (Verifier)
    """

    def same_program(self, before: Any, after: Any, proofs: Iterable[str] = ()) -> str | None:
        """
            Whether a fix changed nothing but layout, and kept the syntax healthy. The named stream proofs of the fixes
            (plan 28, C2: `comment_layout_only` for "safe with proof" fixes) are accepted besides `whitespace_only`;
            an unknown name accepts nothing more.

            Parameters
            ----------
            before : Any
                CUnit before the fix.
            after : Any
                CUnit after the fix.
            proofs : Iterable[str]
                Names of the stream proofs of the fixes (`sources/fixers/verify.py:STREAM_PROOFS`).

            Returns
            ----------
            str | None
                None when accepted, else the reason.
        """
        names: frozenset[str] = frozenset(proofs)
        if not whitespace_only(before, after, names):
            return "the fix would change more than whitespace" if not names else f"the fix would change more than whitespace and {', '.join(sorted(names))} allow"
        return syntax_health(before, after)

    def structure(self, before: Any, after: Any) -> str | None:
        """
            Syntax checks of a fixed C file (`syntax_health`): no new error region, same number of functions.

            Parameters
            ----------
            before : Any
                CUnit before the fix.
            after : Any
                CUnit after the fix.

            Returns
            ----------
            str | None
                None when healthy, else the reason.
        """
        return syntax_health(before, after)

    def health(self, unit: Any) -> Health:
        """
            Error regions and functions of a unit.

            Parameters
            ----------
            unit : Any
                A CUnit.

            Returns
            ----------
            Health
                Its health.
        """
        return Health(len(unit.errors), len(unit.functions))


class CFrontend(LanguageFrontend):
    """
        The C frontend: the lexer, parser, unit and facts of `sources/analysis/`, behind the interface, without
        behaviour change (plan 20, section 9.1, LANG-10).
        (LanguageFrontend)
    """

    name = "c"
    version = "1"
    layers = frozenset(Layer)
    vocabulary = Vocabulary(
        token_kinds=frozenset(kind.value for kind in TokenKind),
        trivia_kinds=C_TRIVIA_KINDS,
        node_kinds=frozenset(kind.value for kind in NodeKind),
        contexts=frozenset(context.value for context in CodeContext),
        aliases=C_ALIASES,
    )

    def hints(self, sources: Sequence[SourceFile], cached: Mapping[str, Any]) -> Mapping[str, Any]:
        """
            Typedef names of the whole project, found by lexing every C file (cached per file).

            Parameters
            ----------
            sources : Sequence[SourceFile]
                C files.
            cached : Mapping[str, Any]
                `lexical_typedef_names` already known, by path.

            Returns
            ----------
            Mapping[str, Any]
                `{"type_names": frozenset[str]}`.
        """
        names: set[str] = set()
        for source in sources:
            known: Any = cached.get(source.path)
            names.update(known if known is not None else lexical_typedef_names(source, lex_unit(source)))
        return MappingProxyType({"type_names": frozenset(names)})

    def analyse(self, source: SourceFile, hints: Mapping[str, Any]) -> Unit:
        """
            Lex and parse one C file with the typedef names of the project.

            Parameters
            ----------
            source : SourceFile
                The file.
            hints : Mapping[str, Any]
                Result of `hints`.

            Returns
            ----------
            Unit
                The CUnit.
        """
        unit: CUnit = build_unit(source, hints.get("type_names", frozenset()))
        return unit

    def facts(self, unit: Unit) -> FileFacts:
        """
            Facts of a C unit (functions, calls, typedefs, macros, includes...).

            Parameters
            ----------
            unit : Unit
                A CUnit.

            Returns
            ----------
            FileFacts
                The facts.
        """
        return extract_facts(unit)  # type: ignore[arg-type]

    def dependency_digest(self, path: str, project: Any) -> str:
        """
            Include graph and names a C file depends on (`ProjectContext.dependency_digest`).

            Parameters
            ----------
            path : str
                Relative POSIX path.
            project : Any
                The project context.

            Returns
            ----------
            str
                The digest.
        """
        return project.dependency_digest(path)

    def verifier(self) -> Verifier | None:
        """
            The C verifier.

            Returns
            ----------
            Verifier | None
                CVerifier.
        """
        return CVerifier()
