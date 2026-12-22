import re
from collections.abc import Mapping
from dataclasses import dataclass, field
from enum import Enum
from types import MappingProxyType
from typing import Any

from sources.constants import PACKAGE_SEPARATOR, WHERE_FIELD_NONE
from sources.enums import (
    BananaSupport,
    CodeContext,
    Detection,
    ExampleKind,
    FixApplicability,
    NodeKind,
    ReportMode,
    RuleStatus,
    SeverityLevel,
    StorageFilter,
)
from sources.rules.arguments import ArgumentSpec
from sources.rules.rulesets import StandardInfo


@dataclass(frozen=True, slots=True)
class EpitechInfo:
    """
        `[epitech]` section of a rule: link to the official coding style.
        (dataclass)

        Attributes
        ----------
        ref : str | None
            Official reference, e.g. "C-L3".
        version : int | None
            Coding-style document version the rule implements.
        banana : BananaSupport | None
            Support level of the official checker.
        manual_part : str
            What remains to be checked by a human.
    """

    ref: str | None = None
    version: int | None = None
    banana: BananaSupport | None = None
    manual_part: str = ""


def field_text(value: Any) -> str:
    """
        A node field written as the text a `where.field.<name>` value is compared with: `none` for None (or a missing
        field), `true` / `false` for a boolean, the value of an enumeration member, the text of a token, else `str`.

        Parameters
        ----------
        value : Any
            The field value.

        Returns
        ----------
        str
            The text.
    """
    if value is None:
        return WHERE_FIELD_NONE
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, Enum):
        return str(value.value)
    if isinstance(value, str):
        return value
    text: Any = getattr(value, "text", None)
    return text if isinstance(text, str) else str(value)


@dataclass(frozen=True, slots=True)
class Selection:
    """
        `target` and `where.*` keys of a check (plan 03, section 6.2).
        (dataclass)

        Attributes
        ----------
        target : str | None
            What the check looks at (primitive-specific), or None for the primitive default.
        file_kinds : frozenset[str]
            `where.file_kind` (empty: no restriction besides `applies_to`).
        contexts : frozenset[CodeContext]
            `where.context`: the item must be in at least one of them (empty: no restriction).
        not_contexts : frozenset[CodeContext] | None
            `where.not_context`: the item must be in none of them (None: primitive default).
        nodes : frozenset[NodeKind]
            `where.node`: accepted node kinds (empty: no restriction).
        name : re.Pattern[str] | None
            `where.name`: regular expression searched in the item name.
        storage : StorageFilter | None
            `where.storage`: storage class filter.
        fields : tuple[tuple[str, frozenset[str]], ...]
            `where.field.<name>`: (field name, accepted values) pairs, sorted by name; the node must match each of
            them (empty: no restriction).
        min_lines : int | None
            `where.min_lines`: smallest number of lines the node spans (None: no restriction).
    """

    target: str | None = None
    file_kinds: frozenset[str] = frozenset()
    contexts: frozenset[CodeContext] = frozenset()
    not_contexts: frozenset[CodeContext] | None = None
    nodes: frozenset[NodeKind] = frozenset()
    name: re.Pattern[str] | None = None
    storage: StorageFilter | None = None
    fields: tuple[tuple[str, frozenset[str]], ...] = ()
    min_lines: int | None = None

    @property
    def filters_contexts(self) -> bool:
        """
            Whether `where.context` or `where.not_context` is set (the contexts of an item matter).

            Returns
            ----------
            bool
                True when one of them is set.
        """
        return bool(self.contexts) or self.not_contexts is not None

    def fields_match(self, fields: Mapping[str, Any]) -> bool:
        """
            Whether the fields of a node pass every `where.field.<name>` filter: the field, written as text
            (`field_text`), is one of the accepted values.

            Parameters
            ----------
            fields : Mapping[str, Any]
                Fields of the node.

            Returns
            ----------
            bool
                True when accepted.
        """
        return all(field_text(fields.get(name)) in values for name, values in self.fields)

    def lines_match(self, line: int, end_line: int) -> bool:
        """
            Whether a node spanning some lines passes `where.min_lines`.

            Parameters
            ----------
            line : int
                1-based first line of the node.
            end_line : int
                1-based last line of the node.

            Returns
            ----------
            bool
                True when accepted.
        """
        return self.min_lines is None or end_line - line + 1 >= self.min_lines

    def storage_matches(self, storage: frozenset[str]) -> bool:
        """
            Whether a set of storage specifiers passes `where.storage`.

            Parameters
            ----------
            storage : frozenset[str]
                Storage specifiers of the item.

            Returns
            ----------
            bool
                True when accepted.
        """
        match self.storage:
            case None:
                return True
            case StorageFilter.STATIC:
                return "static" in storage
            case StorageFilter.EXTERN:
                return "extern" in storage
            case StorageFilter.NONE:
                return not storage & {"static", "extern"}
            case StorageFilter.NOT_STATIC:
                return "static" not in storage
        return True

    def name_matches(self, name: str | None) -> bool:
        """
            Whether a name passes `where.name`.

            Parameters
            ----------
            name : str | None
                Name of the item.

            Returns
            ----------
            bool
                True when accepted (items without name fail a name filter).
        """
        if self.name is None:
            return True
        return name is not None and self.name.search(name) is not None

    def contexts_match(self, contexts: frozenset[CodeContext], default_excluded: frozenset[CodeContext]) -> bool:
        """
            Whether the contexts of an item pass `where.context` and `where.not_context`.

            Parameters
            ----------
            contexts : frozenset[CodeContext]
                Contexts of the item.
            default_excluded : frozenset[CodeContext]
                Contexts excluded when `where.not_context` is not set.

            Returns
            ----------
            bool
                True when accepted.
        """
        excluded: frozenset[CodeContext] = default_excluded if self.not_contexts is None else self.not_contexts
        if contexts & excluded:
            return False
        return not self.contexts or bool(contexts & self.contexts)


@dataclass(frozen=True, slots=True)
class ParameterValue:
    """
        Value of one primitive parameter in a `[check:*]` section.
        (dataclass)

        Attributes
        ----------
        key : str
            Parameter key.
        raw : str
            Value as written.
        line : int
            1-based line in the rule file.
        reference : str | None
            Name of the argument for `@argument` values, else None.
        value : Any
            Coerced literal value (None for references).
    """

    key: str
    raw: str
    line: int
    reference: str | None
    value: Any


@dataclass(frozen=True, slots=True)
class CheckDefinition:
    """
        One `[check:<id>]` section.
        (dataclass)

        Attributes
        ----------
        id : str
            Check identifier.
        kind : str
            Primitive name.
        description : str
            Human-readable description.
        severity : SeverityLevel | None
            Severity override (None: the rule severity).
        detection : Detection | None
            Detection override (None: the rule detection).
        applies_to : frozenset[str] | None
            File kinds override (None: the rule file kinds).
        selection : Selection
            `target` and `where.*` keys.
        parameters : Mapping[str, ParameterValue]
            Primitive parameters, by key.
        report : ReportMode
            Report granularity.
        message : str
            Message template ("" for the primitive default).
        fix : FixApplicability
            Fix applicability.
        fix_kind : str | None
            Fix primitive (plan 07).
        line : int
            1-based line of the section header.
    """

    id: str
    kind: str
    description: str
    severity: SeverityLevel | None
    detection: Detection | None
    applies_to: frozenset[str] | None
    selection: Selection
    parameters: Mapping[str, ParameterValue]
    report: ReportMode
    message: str
    fix: FixApplicability
    fix_kind: str | None
    line: int


@dataclass(frozen=True, slots=True)
class ExpectedFinding:
    """
        One `<path>:<line>:<column>:<check_id>` entry of an example `expect` list.
        (dataclass)

        Attributes
        ----------
        path : str
            File of the finding.
        line : int
            1-based line.
        column : int
            1-based column.
        check : str
            Check identifier.
    """

    path: str
    line: int
    column: int
    check: str

    def __str__(self) -> str:
        """
            Render the entry as written in rule files.

            Returns
            ----------
            str
                "path:line:column:check".
        """
        return f"{self.path}:{self.line}:{self.column}:{self.check}"


@dataclass(frozen=True, slots=True)
class ExampleFile:
    """
        One file of an example project.
        (dataclass)

        Attributes
        ----------
        path : str
            Relative path inside the example project.
        content : bytes
            Exact content.
    """

    path: str
    content: bytes


@dataclass(frozen=True, slots=True)
class ExampleDefinition:
    """
        One `[example:<id>]` with its files.
        (dataclass)

        Attributes
        ----------
        id : str
            Example identifier.
        kind : ExampleKind
            good or bad.
        description : str
            Human-readable description.
        expect : tuple[ExpectedFinding, ...]
            Findings the example must produce (review items included).
        files : tuple[ExampleFile, ...]
            Files of the example project.
    """

    id: str
    kind: ExampleKind
    description: str
    expect: tuple[ExpectedFinding, ...]
    files: tuple[ExampleFile, ...]


@dataclass(frozen=True, slots=True)
class EditorconfigBinding:
    """
        `.editorconfig` property a rule argument takes its value from (`[argument:<name>] editorconfig`, schema 6,
        plan 36 POLISH-04), with the bounds the standard of the ruleset allows.
        (dataclass)

        Attributes
        ----------
        property : str
            The property (`max_line_length`, `indent_size`...).
        minimum : float | None
            Smallest value taken (`editorconfig.min`), for an int argument.
        maximum : float | None
            Largest value taken (`editorconfig.max`), for an int argument.
    """

    property: str
    minimum: float | None = None
    maximum: float | None = None


@dataclass(frozen=True, slots=True)
class RuleDefinition:
    """
        A rule loaded from its `.ini` file (schema 2 to 4).
        (dataclass)

        Attributes
        ----------
        id : str
            Qualified ID: `<package>:<set>/<category>/<name>`, or `project:<category>/<name>` for a custom rule
            (plan 22, section 4.1).
        category : str
            Category directory.
        name : str
            Rule name.
        source : str
            File the rule was loaded from.
        origin : str
            Where the rule comes from: `builtin` (a ruleset of JCCS), `addon:<name>`, or `custom` (plan 21, REG-07).
        code : str
            Code shown in reports (`code`, else the Epitech reference, else the ID).
        title : str
            Short title.
        summary : str
            Paraphrase of the rule.
        rationale : str
            Why the rule exists (`jccs explain`, `check --explain`).
        advice : str
            How to fix a finding by hand (schema 3; `jccs explain`, section Fix).
        applies_to : frozenset[str]
            File kinds the rule checks.
        severity : SeverityLevel
            Default severity.
        detection : Detection
            Default detection level of the checks.
        status : RuleStatus
            Lifecycle status.
        since : str
            JCCS version that introduced the rule.
        deprecated_by : str
            Replacement rule, if deprecated.
        aliases : tuple[str, ...]
            Extra selectors resolving to this rule (the Epitech reference is added automatically).
        tags : tuple[str, ...]
            Free tags.
        docs_url : str
            Documentation link.
        suppressible : bool
            Whether inline suppressions and baselines may hide the rule (always False for fatal rules).
        requires_jccs : str
            JCCS version constraint.
        supersedes : tuple[str, ...]
            Rules disabled when this one is active.
        conflicts_with : tuple[str, ...]
            Rules that may not be active together with this one.
        epitech : EpitechInfo
            Link to the official coding style.
        arguments : Mapping[str, ArgumentSpec]
            Tunable arguments, by name.
        checks : tuple[CheckDefinition, ...]
            Checks, in file order.
        examples : tuple[ExampleDefinition, ...]
            Executable examples.
        package : str
            Package of the rule (`jccs`, `project`).
        ruleset : str | None
            Set of the rule (None for a custom rule).
        language : str
            Language the rule checks.
        rulesets : tuple[str, ...]
            `[rule] rulesets` of a custom rule: the sets it runs with (empty: every set).
        standard : StandardInfo
            `[standard]` section: the guide section the rule follows.
        requires : tuple[str, ...]
            `[rule] requires`: packages and version constraints the rule needs (schema 4).
        editorconfig : Mapping[str, EditorconfigBinding]
            Arguments that `.editorconfig` may set, by argument name (schema 6).
    """

    id: str
    category: str
    name: str
    source: str
    origin: str
    code: str
    title: str
    summary: str
    rationale: str
    advice: str
    applies_to: frozenset[str]
    severity: SeverityLevel
    detection: Detection
    status: RuleStatus
    since: str
    deprecated_by: str
    aliases: tuple[str, ...]
    tags: tuple[str, ...]
    docs_url: str
    suppressible: bool
    requires_jccs: str
    supersedes: tuple[str, ...]
    conflicts_with: tuple[str, ...]
    epitech: EpitechInfo
    arguments: Mapping[str, ArgumentSpec]
    checks: tuple[CheckDefinition, ...]
    examples: tuple[ExampleDefinition, ...]
    package: str = "project"
    ruleset: str | None = None
    language: str = "c"
    rulesets: tuple[str, ...] = ()
    standard: StandardInfo = StandardInfo()
    requires: tuple[str, ...] = ()
    editorconfig: Mapping[str, EditorconfigBinding] = field(default_factory=lambda: MappingProxyType({}))

    @property
    def builtin(self) -> bool:
        """
            Whether the rule ships with JCCS.

            Returns
            ----------
            bool
                True for `origin == "builtin"`.
        """
        return self.origin == "builtin"

    @property
    def from_addon(self) -> bool:
        """
            Whether the rule comes from an addon.

            Returns
            ----------
            bool
                True for `origin == "addon:<name>"`.
        """
        return self.origin.startswith("addon:")

    @property
    def local_id(self) -> str:
        """
            ID of the rule inside its set, as written in its file.

            Returns
            ----------
            str
                `<category>/<name>`.
        """
        return f"{self.category}/{self.name}"

    @property
    def qualified_set(self) -> str | None:
        """
            Qualified name of the set of the rule.

            Returns
            ----------
            str | None
                `<package>:<set>`, or None for a custom rule.
        """
        return f"{self.package}{PACKAGE_SEPARATOR}{self.ruleset}" if self.ruleset is not None else None

    @property
    def custom(self) -> bool:
        """
            Whether the rule is a custom rule of the project.

            Returns
            ----------
            bool
                True for `project:` rules.
        """
        return self.ruleset is None

    def check(self, check_id: str) -> CheckDefinition:
        """
            Get a check by its identifier.

            Parameters
            ----------
            check_id : str
                Check identifier.

            Returns
            ----------
            CheckDefinition
                The check.

            Raises
            ----------
            KeyError
                The rule has no such check.
        """
        for check in self.checks:
            if check.id == check_id:
                return check
        raise KeyError(check_id)

    @property
    def selectors(self) -> tuple[str, ...]:
        """
            Every name that selects this rule: qualified ID, code, Epitech reference and aliases.

            Returns
            ----------
            tuple[str, ...]
                The selectors.
        """
        names: list[str] = [self.id]
        if self.code != self.id:
            names.append(self.code)
        if self.epitech.ref and self.epitech.ref not in names:
            names.append(self.epitech.ref)
        names.extend(alias for alias in self.aliases if alias not in names)
        return tuple(names)
