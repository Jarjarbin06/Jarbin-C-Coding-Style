import copy
from abc import ABC, abstractmethod
from collections.abc import Iterator, Mapping, Sequence
from dataclasses import dataclass, field
from types import MappingProxyType
from typing import Any, ClassVar, Protocol, Self, runtime_checkable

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

    def node_kinds_of(self, name: str) -> frozenset[str]:
        """
            Node kinds of the language a name stands for: the name itself when it is a node kind, and the node kinds a
            common kind is an alias of (`loop` -> the loop statements of the language).

            Parameters
            ----------
            name : str
                A node kind or a common kind.

            Returns
            ----------
            frozenset[str]
                The node kinds (empty: the language has no such node).
        """
        return (frozenset({name}) | self.aliases.get(name, frozenset())) & self.node_kinds

    def token_kinds_of(self, name: str) -> frozenset[str]:
        """
            Token kinds of the language a name stands for: the name itself when it is a token kind, and the token kinds
            a common kind is an alias of (`identifier` -> `word`).

            Parameters
            ----------
            name : str
                A token kind or a common kind.

            Returns
            ----------
            frozenset[str]
                The token kinds (empty: the language has no such token).
        """
        return (frozenset({name}) | self.aliases.get(name, frozenset())) & self.token_kinds

    @property
    def node_names(self) -> frozenset[str]:
        """
            Every name a rule may give to a node of the language: its node kinds and the common kinds aliased to them.

            Returns
            ----------
            frozenset[str]
                The names.
        """
        return self.node_kinds | frozenset(name for name, kinds in self.aliases.items() if kinds & self.node_kinds)

    @property
    def token_names(self) -> frozenset[str]:
        """
            Every name a rule may give to a token of the language: its token kinds and the common kinds aliased to them.

            Returns
            ----------
            frozenset[str]
                The names.
        """
        return self.token_kinds | frozenset(name for name, kinds in self.aliases.items() if kinds & self.token_kinds)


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


class TokenVerifier(Verifier):
    """
        Generic safe-fix verifier for any frontend with tokens (plan 20, section 8, LANG-09): a fix is accepted when the
        significant tokens (kinds that are not trivia) keep their kinds and texts, in order, and the other trivia that
        are not whitespace or newlines (comments) keep their text up to whitespace. So only layout may change. Health
        counts the error nodes (common kind `error`) and the top-level items of the tree (both 0 without a tree).
        (Verifier -> TokenVerifier)

        Attributes
        ----------
        vocabulary : Vocabulary
            Vocabulary of the frontend: trivia kinds, and the aliases of `whitespace`, `newline` and `error`.
    """

    def __init__(self, vocabulary: Vocabulary) -> None:
        """
            Build the verifier of a vocabulary.

            Parameters
            ----------
            vocabulary : Vocabulary
                Vocabulary of the frontend (`LanguageFrontend.vocabulary`).

            Returns
            ----------
            None
                Nothing.
        """
        self.vocabulary: Vocabulary = vocabulary
        self._layout: frozenset[str] = vocabulary.token_kinds_of("whitespace") | vocabulary.token_kinds_of("newline")

    def _significant(self, unit: Any) -> tuple[tuple[str, str], ...]:
        """
            Kind and text of the significant tokens of a unit.

            Parameters
            ----------
            unit : Any
                The unit.

            Returns
            ----------
            tuple[tuple[str, str], ...]
                (kind, text) of every token that is not trivia.
        """
        return tuple((str(token.kind), token.text) for token in unit.tokens if token.kind not in self.vocabulary.trivia_kinds)

    def _comments(self, unit: Any) -> tuple[str, ...]:
        """
            Text of the trivia tokens that are not layout (comments), with whitespace runs collapsed.

            Parameters
            ----------
            unit : Any
                The unit.

            Returns
            ----------
            tuple[str, ...]
                The texts.
        """
        return tuple(" ".join(token.text.split()) for token in unit.tokens if token.kind in self.vocabulary.trivia_kinds and token.kind not in self._layout)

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
                None when only whitespace and newlines changed, else the reason.
        """
        if self._significant(before) != self._significant(after):
            return "the fix would change more than whitespace"
        if self._comments(before) != self._comments(after):
            return "the fix would change a comment"
        return self.structure(before, after)

    def health(self, unit: Any) -> Health:
        """
            Error nodes and top-level items of a unit.

            Parameters
            ----------
            unit : Any
                The unit.

            Returns
            ----------
            Health
                Its health (0 errors and 0 items without a tree).
        """
        tree: Any = unit.tree
        if tree is None:
            return Health(0, 0)
        errors: frozenset[str] = self.vocabulary.node_kinds_of("error")
        nodes: Iterator[Any] = tree.walk()
        return Health(sum(1 for node in nodes if node.kind in errors), len(tree.children))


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
        settings : Mapping[str, Any]
            Typed values of the `[addon:<name>]` section of the addon that provides the language, as the project sets
            them (empty for the vanilla languages and when the section is absent); read them in `hints` and `analyse`.
        project_files : Mapping[str, str]
            Text of the project files the `Language` of the manifest declares (`project_files`), by relative path, read
            once per run from the project root; a declared file the project does not have is absent. Read them in
            `hints` and `analyse` instead of reading the disk.
    """

    name: ClassVar[str]
    version: ClassVar[str] = "1"
    layers: ClassVar[frozenset[Layer]] = frozenset({Layer.REPOSITORY, Layer.TEXT})
    vocabulary: ClassVar[Vocabulary] = Vocabulary()
    _settings: Mapping[str, Any] = MappingProxyType({})
    _project_files: Mapping[str, str] = MappingProxyType({})

    @property
    def settings(self) -> Mapping[str, Any]:
        """
            Typed `[addon:<name>]` values of the project this frontend analyses (plan 24, section 6).

            Returns
            ----------
            Mapping[str, Any]
                The values (empty when none is set).
        """
        return self._settings

    def with_settings(self, settings: Mapping[str, Any]) -> Self:
        """
            The frontend configured for one project: a shallow copy whose `settings` are the given values. JCCS calls it
            once per run with the `[addon:<name>]` values of the addon of the language; the values are part of the
            cache keys of the files of the language. Override it (calling `super()`) to prepare something from them.

            Parameters
            ----------
            settings : Mapping[str, Any]
                Typed `[addon:<name>]` values.

            Returns
            ----------
            Self
                The configured frontend (this one when there is nothing to set).
        """
        if not settings and not self._settings:
            return self
        configured: Self = copy.copy(self)
        configured._settings = MappingProxyType(dict(settings))
        return configured

    @property
    def project_files(self) -> Mapping[str, str]:
        """
            Text of the declared project files of the project this frontend analyses (`Language.project_files`).

            Returns
            ----------
            Mapping[str, str]
                Text by relative POSIX path (empty when none is declared or present).
        """
        return self._project_files

    def with_project_files(self, files: Mapping[str, str]) -> Self:
        """
            The frontend given the project files of one project: a shallow copy whose `project_files` are the given
            texts. JCCS calls it once per run, after `with_settings`, with the files the `Language` declares that the
            project root holds; their text is part of the cache keys of the files of the language. Override it
            (calling `super()`) to prepare something from them; raise a `ConfigError` subclass for an invalid file.

            Parameters
            ----------
            files : Mapping[str, str]
                Text by relative POSIX path.

            Returns
            ----------
            Self
                The configured frontend (this one when there is nothing to set).
        """
        if not files and not self._project_files:
            return self
        configured: Self = copy.copy(self)
        configured._project_files = MappingProxyType(dict(files))
        return configured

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

    def syntax_errors(self, unit: Unit) -> Sequence[Any]:
        """
            Regions of a unit the frontend could not parse, reported as `jccs/syntax-error` when a rule of the language
            needs the SYNTAX layer (plan 20, section 6.3). Each region has `line`, `column`, `end_line` and
            `end_column` (1-based). Default: `unit.errors` when the unit has it (the C units), else the nodes of the
            tree whose kind the common kind `error` stands for, in file order.

            Parameters
            ----------
            unit : Unit
                The unit.

            Returns
            ----------
            Sequence[Any]
                The regions, first one first (empty for a healthy unit or a language without tree).
        """
        errors: Any = getattr(unit, "errors", None)
        if isinstance(errors, Sequence) and not isinstance(errors, str | bytes):
            return tuple(errors)
        tree: Any = getattr(unit, "tree", None)
        kinds: frozenset[str] = self.vocabulary.node_kinds_of("error")
        if tree is None or not kinds:
            return ()
        return tuple(sorted((node for node in tree.walk() if node.kind in kinds), key=lambda node: (node.line, node.column)))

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
