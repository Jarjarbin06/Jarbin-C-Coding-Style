from dataclasses import dataclass

from sources.enums import Detection, ExampleKind, ExplanationKind, RuleStatus, SeverityLevel
from sources.rules.definition import ExpectedFinding
from sources.rules.suppressible import Suppressibility


@dataclass(frozen=True, slots=True)
class ArgumentValue:
    """
        One argument of a rule with its effective value (plan 15, section 4).
        (dataclass)

        Attributes
        ----------
        name : str
            Argument name (`[argument:<name>]`).
        type : str
            Argument type name.
        default : str
            Default value as written in an INI file.
        value : str
            Effective value as written in an INI file.
        origin : str
            "default" or "project".
        description : str
            Description of the argument.
    """

    name: str
    type: str
    default: str
    value: str
    origin: str
    description: str


@dataclass(frozen=True, slots=True)
class CheckExplanation:
    """
        One check of a rule with its effective settings.
        (dataclass)

        Attributes
        ----------
        id : str
            Check ID.
        description : str
            Description of the check.
        severity : SeverityLevel
            Effective severity.
        detection : Detection
            Detection level.
        enabled : bool | None
            Whether the check runs in the project; None outside a project.
        safe_fix : bool
            Whether `check --fix` rewrites its findings.
        arguments : tuple[str, ...]
            Arguments referenced by its parameters (`@name`).
    """

    id: str
    description: str
    severity: SeverityLevel
    detection: Detection
    enabled: bool | None
    safe_fix: bool
    arguments: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class ExampleFileExcerpt:
    """
        One file of an example, possibly truncated.
        (dataclass)

        Attributes
        ----------
        path : str
            File name inside the example.
        lines : tuple[tuple[int, str], ...]
            Numbered lines kept.
        marks : tuple[ExpectedFinding, ...]
            Expected findings of the file.
        elided : bool
            Whether lines were cut.
    """

    path: str
    lines: tuple[tuple[int, str], ...]
    marks: tuple[ExpectedFinding, ...]
    elided: bool


@dataclass(frozen=True, slots=True)
class ExampleExcerpt:
    """
        One example of a rule.
        (dataclass)

        Attributes
        ----------
        id : str
            Example ID.
        kind : ExampleKind
            good or bad.
        description : str
            Description of the example.
        files : tuple[ExampleFileExcerpt, ...]
            Its files.
    """

    id: str
    kind: ExampleKind
    description: str
    files: tuple[ExampleFileExcerpt, ...]


@dataclass(frozen=True, slots=True)
class TurnOff:
    """
        How to disable a rule or a check (plan 15, section 6.7).
        (dataclass)

        Attributes
        ----------
        project : str
            Config snippet that disables it for the whole project.
        per_file : str
            Config snippet that disables it for some files.
        disabled_by : tuple[str, ...]
            Entries of the project config that already disable it.
    """

    project: str
    per_file: str
    disabled_by: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class Explanation:
    """
        Everything `jccs explain` says about one rule or internal code (plan 15, section 4).
        (dataclass)

        Attributes
        ----------
        kind : ExplanationKind
            rule or internal.
        code : str
            Rule code or internal code.
        rule_id : str | None
            Rule ID (None for an internal code).
        title : str
            Title.
        severity : SeverityLevel | None
            Effective severity (None for an internal code).
        default_severity : SeverityLevel | None
            Severity of the rule file.
        detection : Detection | None
            Detection level of the rule (None for an internal code).
        status : RuleStatus | None
            Lifecycle status of the rule.
        builtin : bool
            Whether the rule ships with JCCS (True for internal codes).
        source : str | None
            Rule file.
        enabled : bool | None
            Whether the rule runs in the project; None outside a project.
        rationale : str
            Why the rule exists (the summary when the rule has no rationale).
        rationale_origin : str
            "rationale", "summary", or "none" when the rule has neither.
        summary : str
            Paraphrase of the rule.
        advice : str
            How to fix a finding by hand.
        doc : str | None
            Documentation link.
        arguments : tuple[ArgumentValue, ...]
            Arguments with their effective values.
        checks : tuple[CheckExplanation, ...]
            Checks.
        examples : tuple[ExampleExcerpt, ...]
            Examples shown.
        selected_check : str | None
            Check named by a check selector.
        turn_off : TurnOff | None
            How to disable it (None for an internal code).
        suppressibility : Suppressibility | None
            Whether inline directives may suppress it, and the directive (plan 25, section 9.3); None when unknown.
    """

    kind: ExplanationKind
    code: str
    rule_id: str | None
    title: str
    severity: SeverityLevel | None
    default_severity: SeverityLevel | None
    detection: Detection | None
    status: RuleStatus | None
    builtin: bool
    source: str | None
    enabled: bool | None
    rationale: str
    rationale_origin: str
    summary: str
    advice: str
    doc: str | None
    arguments: tuple[ArgumentValue, ...]
    checks: tuple[CheckExplanation, ...]
    examples: tuple[ExampleExcerpt, ...]
    selected_check: str | None
    turn_off: TurnOff | None
    suppressibility: Suppressibility | None = None


@dataclass(frozen=True, slots=True)
class ShortExplanation:
    """
        What `check --explain` adds to a diagnostic (plan 15, section 9).
        (dataclass)

        Attributes
        ----------
        lead : str
            First sentence of the rationale.
        rationale : str
            Whole rationale.
        advice : str
            How to fix a finding by hand ("" when the rule has none).
        doc : str | None
            Documentation link.
    """

    lead: str
    rationale: str
    advice: str
    doc: str | None


@dataclass(frozen=True, slots=True)
class InternalCode:
    """
        Explanation of an internal diagnostic code (plan 15, section 10).
        (dataclass)

        Attributes
        ----------
        title : str
            Title.
        rationale : str
            Why JCCS emits it.
        advice : str
            What to do.
    """

    title: str
    rationale: str
    advice: str
