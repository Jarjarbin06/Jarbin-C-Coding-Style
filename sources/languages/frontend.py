from abc import ABC, abstractmethod
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from types import MappingProxyType
from typing import Any, ClassVar, Protocol, runtime_checkable

from sources.analysis.source import SourceFile
from sources.enums import Layer


@dataclass(frozen=True, slots=True)
class Vocabulary:
    """
        What a frontend produces: token kinds, trivia token kinds, node kinds and code contexts, with aliases of the
        common kinds (plan 20, section 5.2).
        (dataclass)

        Attributes
        ----------
        token_kinds : frozenset[str]
            Token kinds.
        trivia_kinds : frozenset[str]
            Token kinds that carry no meaning (whitespace, newlines, comments).
        node_kinds : frozenset[str]
            Syntax node kinds.
        contexts : frozenset[str]
            Code contexts (`comment`, `string`, ...).
        aliases : Mapping[str, frozenset[str]]
            Common kind -> kinds of the language it stands for (`loop` -> the C loop statements).
    """

    token_kinds: frozenset[str] = frozenset()
    trivia_kinds: frozenset[str] = frozenset()
    node_kinds: frozenset[str] = frozenset()
    contexts: frozenset[str] = frozenset()
    aliases: Mapping[str, frozenset[str]] = field(default_factory=lambda: MappingProxyType({}))


@dataclass(frozen=True, slots=True)
class Health:
    """
        Analysis health of a unit, compared before and after a fix (plan 20, section 8).
        (dataclass)

        Attributes
        ----------
        errors : int
            Number of error nodes.
        items : int
            Number of top-level items.
    """

    errors: int
    items: int


@runtime_checkable
class Unit(Protocol):
    """
        The analysis of one file by its frontend: the generic part every language provides (plan 20, section 5.1).
        `CUnit` implements it, with its C extras.
        (Protocol)

        Attributes
        ----------
        source : SourceFile
            The file.
        tokens : Sequence[Any]
            Lossless token stream (empty for a text-only language).
        tree : Any
            Root node of the syntax tree, or None when the language has no parser.
    """

    source: SourceFile
    tokens: Sequence[Any]
    tree: Any


class Verifier(ABC):
    """
        Safe-fix verification of a language (plan 20, section 8).
        (ABC)
    """

    @abstractmethod
    def same_program(self, before: Any, after: Any) -> str | None:
        """
            Whether a fix changed nothing but layout.

            Parameters
            ----------
            before : Any
                Unit before the fix.
            after : Any
                Unit after the fix.

            Returns
            ----------
            str | None
                None when equivalent, else the reason.
        """

    def structure(self, before: Any, after: Any) -> str | None:
        """
            Whether a fixed file is still healthy: no new error node, same number of items (default: from `health`).

            Parameters
            ----------
            before : Any
                Unit before the fix.
            after : Any
                Unit after the fix.

            Returns
            ----------
            str | None
                None when healthy, else the reason.
        """
        old: Health = self.health(before)
        new: Health = self.health(after)
        if new.errors > old.errors:
            return f"parse errors went from {old.errors} to {new.errors}"
        if new.items != old.items:
            return f"item count went from {old.items} to {new.items}"
        return None

    @abstractmethod
    def health(self, unit: Any) -> Health:
        """
            Analysis health of a unit.

            Parameters
            ----------
            unit : Any
                The unit.

            Returns
            ----------
            Health
                Its health.
        """


@dataclass(frozen=True, slots=True)
class LanguageIndex:
    """
        Cross-file index of a language, built from the facts of its files (`LanguageFrontend.link`).
        (dataclass)

        Attributes
        ----------
        data : Mapping[str, Any]
            Index content, language-specific.
    """

    data: Mapping[str, Any] = field(default_factory=lambda: MappingProxyType({}))


class LanguageFrontend(ABC):
    """
        Everything JCCS needs to analyse the files of one language (plan 20, section 4.1, LANG-01). Only `analyse`
        is required; the other hooks have neutral defaults. A frontend is pure and deterministic: same input, same
        output, no I/O outside the given sources (section 4.2). One instance per run.
        (ABC)

        Attributes
        ----------
        name : str
            Language name (`c`, `make`, `python`).
        version : str
            Analysis version, part of every cache key: change it whenever the output of the frontend changes.
        layers : frozenset[Layer]
            Layers the frontend can produce (TEXT always).
        vocabulary : Vocabulary
            Kinds and contexts it produces.
    """

    name: ClassVar[str]
    version: ClassVar[str] = "1"
    layers: ClassVar[frozenset[Layer]] = frozenset({Layer.REPOSITORY, Layer.TEXT})
    vocabulary: ClassVar[Vocabulary] = Vocabulary()

    def hints(self, sources: Sequence[SourceFile], cached: Mapping[str, Any]) -> Mapping[str, Any]:
        """
            Lexical pre-pass over every file of the language (C: the typedef names of the project).

            Parameters
            ----------
            sources : Sequence[SourceFile]
                Files of the language.
            cached : Mapping[str, Any]
                Results of the pre-pass already known, by path (cache).

            Returns
            ----------
            Mapping[str, Any]
                Hints given to `analyse` (empty by default).
        """
        return MappingProxyType({})

    @abstractmethod
    def analyse(self, source: SourceFile, hints: Mapping[str, Any]) -> Unit:
        """
            Analyse one file. MUST never raise on bad input: broken code gives error nodes.

            Parameters
            ----------
            source : SourceFile
                The file.
            hints : Mapping[str, Any]
                Result of `hints`.

            Returns
            ----------
            Unit
                The analysis.
        """

    def facts(self, unit: Unit) -> Any:
        """
            JSON-serialisable summary of a unit, cached by content and hints.

            Parameters
            ----------
            unit : Unit
                The unit.

            Returns
            ----------
            Any
                The facts (None by default).
        """
        return None

    def link(self, facts: Mapping[str, Any], sources: Mapping[str, SourceFile]) -> LanguageIndex:
        """
            Cross-file index built from the facts of every file of the language.

            Parameters
            ----------
            facts : Mapping[str, Any]
                Facts by path.
            sources : Mapping[str, SourceFile]
                Files by path.

            Returns
            ----------
            LanguageIndex
                The index (empty by default).
        """
        return LanguageIndex()

    def dependency_digest(self, path: str, project: Any) -> str:
        """
            What else the results of a file depend on, as a digest (default: nothing besides the file itself).

            Parameters
            ----------
            path : str
                Relative POSIX path.
            project : Any
                The project context.

            Returns
            ----------
            str
                The digest ("" for none).
        """
        return ""

    def verifier(self) -> Verifier | None:
        """
            Safe-fix verification of the language.

            Returns
            ----------
            Verifier | None
                The verifier, or None: the fixers of the language are never applied by `--fix` (LANG-09).
        """
        return None


@dataclass(frozen=True, slots=True)
class TextUnit:
    """
        Unit of a text-only language: the file, no token, no tree (Make in 3.0.0, plan 20 section 9.2).
        (dataclass)

        Attributes
        ----------
        source : SourceFile
            The file.
        tokens : Sequence[Any]
            Always empty.
        tree : Any
            Always None.
    """

    source: SourceFile
    tokens: Sequence[Any] = ()
    tree: Any = None
