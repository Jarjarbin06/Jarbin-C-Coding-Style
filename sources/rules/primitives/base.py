from abc import ABC, abstractmethod
from collections.abc import Iterable, Iterator, Mapping
from dataclasses import dataclass, field
from types import MappingProxyType
from typing import Any, ClassVar

from sources.analysis.project import ProjectContext
from sources.analysis.source import SourceFile
from sources.analysis.syntax import Node
from sources.analysis.tokens import Token
from sources.analysis.unit import CUnit
from sources.constants import DEFAULT_TOKEN_EXCLUDED_CONTEXTS
from sources.enums import CodeContext, Layer
from sources.languages.frontend import Vocabulary
from sources.rules.arguments import ArgumentSpec
from sources.rules.definition import CheckDefinition, RuleDefinition, Selection


@dataclass(frozen=True, slots=True)
class Finding:
    """
        A problem found by a primitive. The engine turns it into a Diagnostic (message, severity, rule...).
        (dataclass)

        Attributes
        ----------
        path : str
            File of the problem.
        line : int
            1-based line.
        column : int
            1-based column.
        end_line : int | None
            1-based line of the end of the span.
        end_column : int | None
            1-based column just after the span.
        name : str | None
            Name of the item (function, token...), for `{name}`.
        value : Any
            Measured or found value, for `{value}`.
        limit : Any
            Limit that was exceeded, for `{limit}`.
        node_key : Any
            Identity of the node the finding belongs to (used by `report = once_per_node`).
        review : bool
            Whether the finding must be reviewed by a human even for an automatic check.
        data : Mapping[str, Any]
            Extra structured data (also usable as message placeholders).
        message : str | None
            Message override (already rendered), e.g. a manual review question.
    """

    path: str
    line: int
    column: int
    end_line: int | None = None
    end_column: int | None = None
    name: str | None = None
    value: Any = None
    limit: Any = None
    node_key: Any = None
    review: bool = False
    data: Mapping[str, Any] = field(default_factory=lambda: MappingProxyType({}))
    message: str | None = None


def node_finding(path: str, node: Node, **values: Any) -> Finding:
    """
        Build a finding located on a whole node.

        Parameters
        ----------
        path : str
            File of the node.
        node : Node
            The node.
        **values : Any
            Other Finding fields (name, value, limit, data...).

        Returns
        ----------
        Finding
            The finding (`node_key` is the node).
    """
    values.setdefault("name", node.name)
    return Finding(path, node.line, node.column, node.end_line, node.end_column, node_key=id(node), **values)


def token_finding(path: str, token: Token, **values: Any) -> Finding:
    """
        Build a finding located on a token.

        Parameters
        ----------
        path : str
            File of the token.
        token : Token
            The token.
        **values : Any
            Other Finding fields.

        Returns
        ----------
        Finding
            The finding.
    """
    values.setdefault("name", token.text)
    return Finding(path, token.line, token.column, token.end_line, token.end_column, **values)


@dataclass(frozen=True, slots=True)
class CheckRun:
    """
        Everything a primitive receives to run one check: the whole project context and the files to analyse.
        (dataclass)

        Attributes
        ----------
        project : ProjectContext
            The whole project (every file and every cross-file index).
        files : tuple[SourceFile, ...]
            Files to analyse for this check (already filtered by file kind, include/exclude and overrides).
        parameters : Mapping[str, Any]
            Bound parameter values (`@argument` references resolved, defaults applied).
        selection : Selection
            `target` and `where.*` of the check.
        check : CheckDefinition
            The check definition.
        rule : RuleDefinition
            The rule definition.
    """

    project: ProjectContext
    files: tuple[SourceFile, ...]
    parameters: Mapping[str, Any]
    selection: Selection
    check: CheckDefinition
    rule: RuleDefinition

    def units(self) -> Iterator[CUnit]:
        """
            Analysed C/H units of the files to analyse.

            Returns
            ----------
            Iterator[CUnit]
                The units, in file order.
        """
        for source in self.files:
            unit: CUnit | None = self.project.unit(source.path)
            if unit is not None:
                yield unit

    def language_units(self) -> Iterator[tuple[Any, Vocabulary]]:
        """
            Units of the files to analyse that are not C units, by the frontend of their language, with the vocabulary
            of that frontend (plan 21, section 4.2: generic primitives on any language).

            Returns
            ----------
            Iterator[tuple[Any, Vocabulary]]
                (unit, vocabulary) pairs, in file order; files without unit are skipped.
        """
        for source in self.files:
            if self.project.unit(source.path) is not None:
                continue
            unit: Any = self.project.language_unit(source.path)
            frontend: Any = self.project.frontend(source.language) if unit is not None else None
            if frontend is not None:
                yield unit, frontend.vocabulary

    def node_selected(self, unit: CUnit, node: Node, storage: frozenset[str] | None = None) -> bool:
        """
            Whether a node passes the `where.*` filters (node kind, name, storage, fields, lines, context).

            Parameters
            ----------
            unit : CUnit
                File of the node.
            node : Node
                The node.
            storage : frozenset[str] | None
                Storage specifiers of the item (default: the node `storage` field, if any).

            Returns
            ----------
            bool
                True when the node is selected.
        """
        if self.selection.nodes and node.kind not in self.selection.nodes:
            return False
        if not self.selection.name_matches(node.name):
            return False
        if not self.selection.storage_matches(storage if storage is not None else node.fields.get("storage", frozenset())):
            return False
        if self.selection.fields and not self.selection.fields_match(node.fields):
            return False
        if not self.selection.lines_match(node.line, node.end_line):
            return False
        return self.selection.contexts_match(unit.node_contexts(node), frozenset())

    def token_selected(self, unit: CUnit, token: Token, default_excluded: frozenset[CodeContext] = DEFAULT_TOKEN_EXCLUDED_CONTEXTS) -> bool:
        """
            Whether a token passes the `where.*` filters (name and context; by default comments and strings are
            excluded unless `where.not_context` says otherwise).

            Parameters
            ----------
            unit : CUnit
                File of the token.
            token : Token
                The token.
            default_excluded : frozenset[CodeContext]
                Contexts excluded when `where.not_context` is not set.

            Returns
            ----------
            bool
                True when the token is selected.
        """
        if not self.selection.name_matches(token.text):
            return False
        return self.selection.contexts_match(unit.token_contexts(token), default_excluded)


def unknown_vocabulary(label: str, names: Iterable[str], known: frozenset[str], language: str) -> None:
    """
        Refuse names that the vocabulary of a language does not know.

        Parameters
        ----------
        label : str
            What the names are (`node kind`, `token kind`, `context`).
        names : Iterable[str]
            Names given by the check.
        known : frozenset[str]
            Names of the vocabulary.
        language : str
            Language of the rule.

        Returns
        ----------
        None
            Nothing.

        Raises
        ----------
        ValueError
            A name is unknown (the message lists the known ones).
    """
    unknown: list[str] = sorted(str(name) for name in names if name not in known)
    if unknown:
        expected: str = ", ".join(sorted(known)) if known else "none"
        raise ValueError(f"'{unknown[0]}' is not a {label} of language {language} (known: {expected})")


class Primitive(ABC):
    """
        Generic check implementation, configured by data from `[check:*]` sections (plan 03, section 6).
        Primitives are stateless: one instance serves every check of its kind. `run` must be pure: no I/O,
        no global state, no mutation of the project context.
        (ABC)

        Attributes
        ----------
        kind : str
            Name used by `kind =` in rule files.
        layer : Layer
            Highest analysis layer the primitive needs.
        parameters : tuple[ArgumentSpec, ...]
            Accepted parameter keys with their types and defaults.
        targets : tuple[str, ...]
            Accepted `target` values; the first one is the default (empty: `target` is not accepted).
        where_keys : frozenset[str]
            Accepted `where.*` keys (without the `where.` prefix).
        data_keys : frozenset[str]
            Extra message placeholders the primitive provides in `Finding.data`.
        default_message : str
            Message template used when the check sets none.
        languages : tuple[str, ...]
            Languages the primitive accepts (`*`: every language); empty means the default of its layer: every
            language for repository and text primitives, `c` for the others (plan 21, section 4.1).
        vocabulary_parameters : Mapping[str, str]
            Parameters whose values are kinds of the rule's language, by name: `token` or `node`. On a language other
            than C their choices are the token or node names of the frontend vocabulary instead of the C kinds.
    """

    kind: ClassVar[str]
    layer: ClassVar[Layer]
    languages: ClassVar[tuple[str, ...]] = ()
    vocabulary_parameters: ClassVar[Mapping[str, str]] = MappingProxyType({})
    parameters: ClassVar[tuple[ArgumentSpec, ...]] = ()
    targets: ClassVar[tuple[str, ...]] = ()
    where_keys: ClassVar[frozenset[str]] = frozenset()
    data_keys: ClassVar[frozenset[str]] = frozenset()
    default_message: ClassVar[str] = "{code}: style violation"

    def supported_languages(self) -> tuple[str, ...]:
        """
            Languages the primitive accepts.

            Returns
            ----------
            tuple[str, ...]
                `languages` when set, else `("*",)` up to the TEXT layer and `("c",)` above.
        """
        if self.languages:
            return self.languages
        return ("*",) if self.layer <= Layer.TEXT else ("c",)

    def accepts_language(self, language: str) -> bool:
        """
            Whether a rule of a language may use the primitive.

            Parameters
            ----------
            language : str
                Language of the rule.

            Returns
            ----------
            bool
                True when accepted.
        """
        supported: tuple[str, ...] = self.supported_languages()
        return "*" in supported or language in supported

    def required_layer(self, check: CheckDefinition) -> Layer:
        """
            Layer one check of the primitive needs (default: `layer`); a primitive whose lower targets need less
            overrides it (`manual_review` on `file` needs TEXT). The rule loader compares it with the layers of the
            frontend of the rule's language, and the engine analyses a file only when a check needs TOKENS or more.

            Parameters
            ----------
            check : CheckDefinition
                The check.

            Returns
            ----------
            Layer
                The layer.
        """
        return self.layer

    def accepted_targets(self, vocabulary: Vocabulary | None) -> tuple[str, ...]:
        """
            Accepted `target` values on a language (default: `targets`).

            Parameters
            ----------
            vocabulary : Vocabulary | None
                Vocabulary of the rule's language, or None for C (whose targets are the C kinds of `targets`).

            Returns
            ----------
            tuple[str, ...]
                The targets.
        """
        return self.targets

    def check_vocabulary(self, check: CheckDefinition, parameters: Mapping[str, Any], language: str, vocabulary: Vocabulary) -> None:
        """
            Validate the kinds a check names against the vocabulary of its rule's language (plan 21, section 4.3, step
            4), run at rule load for every language whose frontend provides tokens. The default checks `where.node`
            and `where.context`; override it (calling `super()`) to check kinds given in parameters.

            Parameters
            ----------
            check : CheckDefinition
                The check.
            parameters : Mapping[str, Any]
                Bound parameter values (rule argument defaults).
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
                A kind or a context is not part of the vocabulary.
        """
        unknown_vocabulary("node kind", check.selection.nodes, vocabulary.node_names, language)
        unknown_vocabulary("context", check.selection.contexts | (check.selection.not_contexts or frozenset()), vocabulary.contexts, language)

    def parameter(self, key: str) -> ArgumentSpec | None:
        """
            Specification of a parameter key.

            Parameters
            ----------
            key : str
                Parameter key.

            Returns
            ----------
            ArgumentSpec | None
                The specification, or None for an unknown key.
        """
        for spec in self.parameters:
            if spec.name == key:
                return spec
        return None

    def validate(self, parameters: Mapping[str, Any], check: CheckDefinition) -> None:
        """
            Cross-parameter validation, run once the values are bound. Override when needed.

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
                The combination of parameters is invalid (message shown to the rule author).
        """

    @abstractmethod
    def run(self, run: CheckRun) -> Iterator[Finding]:
        """
            Run the check on the files to analyse.

            Parameters
            ----------
            run : CheckRun
                Project context, files and parameters.

            Returns
            ----------
            Iterator[Finding]
                The problems found.
        """
