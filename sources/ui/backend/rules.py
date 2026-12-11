import difflib
import os
from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass, field
from enum import StrEnum
from pathlib import Path
from typing import Any

from sources.services import Services
from sources.ui.backend.core import CoreBackend
from sources.ui.jobs import JobContext, JobResult


# Built-in categories in the order of the Epitech document (ui/03 section 5.2); others follow, then `extensions`.
CATEGORY_ORDER: tuple[str, ...] = (
    "files_organization", "global_scope", "functions", "layout_inside_a_function_scope", "variables_and_types",
    "control_structures", "header_files", "advanced",
)

# Category listed last (rules outside the Epitech document).
LAST_CATEGORY: str = "extensions"

# Severities from the highest to the lowest (sorting, `<` and `>`).
SEVERITIES: tuple[str, ...] = ("fatal", "major", "minor", "info")

# Short names of the detection levels (Det column).
DETECTION_SHORT: dict[str, str] = {"automatic": "auto", "heuristic": "heu", "manual": "man"}

# Largest JSON payload copied with OSC 52; a larger one is saved to a file (ui/06 section 8.9).
COPY_LIMIT: int = 64 * 1024

# Group of the internal codes in the Explain browser.
INTERNAL_GROUP: str = "Internal codes"

# Group of the custom rules in the Explain browser.
CUSTOM_GROUP: str = "Custom rules of this project"

# State of an off rule of a set the run does not use (ui/06 section 2, plan 22 SET-09).
NOT_SELECTED: str = "not selected"


class ChangeKind(StrEnum):
    """
        What a pending change does to the configuration file (ui/06 section 7.2).
        (StrEnum)

        Attributes
        ----------
        SET : str
            Write one key of the section of a rule (`rule --set`, `--enable`, `--disable`).
        UNSET : str
            Remove one key, back to inherit (no command).
        OVERRIDE_ADD : str
            Add a selector to an `[override:<glob>]` list (no command).
        OVERRIDE_REMOVE : str
            Remove a selector from an `[override:<glob>]` list (no command).
    """

    # Write a key.
    SET = "set"
    # Remove a key.
    UNSET = "unset"
    # Add an override selector.
    OVERRIDE_ADD = "override-add"
    # Remove an override selector.
    OVERRIDE_REMOVE = "override-remove"


@dataclass(frozen=True, slots=True)
class PendingChange:
    """
        One unsaved settings change (ui/06 section 7.1).
        (dataclass)

        Attributes
        ----------
        kind : ChangeKind
            What it does.
        rule_id : str
            Rule it belongs to.
        code : str
            Code of the rule (pending pane).
        key : str
            Key of the section of the rule, or `enable` / `disable` of an override.
        before : str | None
            Value read from the file, None when absent.
        after : str | None
            New value, None for a removal.
        glob : str
            Glob of an override change.
        selector : str
            Selector of an override change.
        origin_widget : str
            Control that recorded it (`catalogue`, `editor`, `explain`).
    """

    kind: ChangeKind
    rule_id: str
    code: str
    key: str
    before: str | None
    after: str | None
    glob: str = ""
    selector: str = ""
    origin_widget: str = ""

    @property
    def identity(self) -> tuple[str, ...]:
        """
            Key of the change in a change set: a second change with the same identity replaces the first.

            Returns
            ----------
            tuple[str, ...]
                The identity.
        """
        if self.kind in (ChangeKind.OVERRIDE_ADD, ChangeKind.OVERRIDE_REMOVE):
            return ("override", self.glob, self.key, self.selector)
        return ("rule", self.rule_id, self.key)

    @property
    def category(self) -> str:
        """
            Category of the rule.

            Returns
            ----------
            str
                The category (the folder before the name of the qualified ID).
        """
        return self.rule_id.rsplit("/", 2)[-2] if self.rule_id.count("/") >= 1 else ""

    @property
    def name(self) -> str:
        """
            Name of the rule.

            Returns
            ----------
            str
                The name.
        """
        return self.rule_id.rpartition("/")[2]

    def describe(self) -> str:
        """
            One line of the pending pane: `C-F4  max_lines  20 -> 25`.

            Returns
            ----------
            str
                The text.
        """
        if self.kind is ChangeKind.OVERRIDE_ADD:
            return f"{self.code}  [override:{self.glob}] {self.key} += {self.selector}"
        if self.kind is ChangeKind.OVERRIDE_REMOVE:
            return f"{self.code}  [override:{self.glob}] {self.key} -= {self.selector}"
        return f"{self.code}  {self.key}  {self.before if self.before is not None else '-'} -> {self.after if self.after is not None else '-'}"

    def command(self) -> tuple[str, ...] | None:
        """
            The `jccs rule` command that makes this change, None when there is none (ui/06 section 7.2).

            Returns
            ----------
            tuple[str, ...] | None
                The arguments, without the program name.
        """
        if self.kind is not ChangeKind.SET or self.after is None:
            return None
        if self.key == "enabled" and self.after in ("true", "false"):
            return ("rule", "--enable" if self.after == "true" else "--disable", self.rule_id)
        return ("rule", "--set", self.rule_id, self.key, self.after)

    def command_text(self, section: str = "") -> str:
        """
            Equivalent command line, or the note of a change without one.

            Parameters
            ----------
            section : str
                Section of the rule (`rule:C-F4`), for the note of an unset.

            Returns
            ----------
            str
                The text.
        """
        command: tuple[str, ...] | None = self.command()
        if command is not None:
            return "jccs " + " ".join(_quote(part) for part in command)
        if self.kind is ChangeKind.UNSET:
            return f"(no jccs rule command: removes {self.key} from [{section or 'rule:' + self.rule_id}])"
        operator: str = "+=" if self.kind is ChangeKind.OVERRIDE_ADD else "-="
        return f"(no jccs rule command: [override:{self.glob}] {self.key} {operator} {self.selector})"


def _quote(part: str) -> str:
    """
        Shell form of one argument.

        Parameters
        ----------
        part : str
            The argument.

        Returns
        ----------
        str
            The argument, quoted when needed.
    """
    if part and all(character.isalnum() or character in "-_./:=,*+@" for character in part):
        return part
    return "'" + part.replace("'", "'\\''") + "'"


class ChangeSet:
    """
        Pending settings changes of one project (ui/06 section 7.1, UIR-02): ordered by first change, a second change
        of the same key replaces the first, a change back to the file value is dropped.

        Attributes
        ----------
        changes : list[PendingChange]
            The changes, in order.
    """

    def __init__(self) -> None:
        """
            Create an empty set.

            Returns
            ----------
            None
                Nothing.
        """
        self.changes: list[PendingChange] = []

    def __len__(self) -> int:
        """
            Number of changes.

            Returns
            ----------
            int
                The count.
        """
        return len(self.changes)

    def __iter__(self) -> Any:
        """
            The changes, in order.

            Returns
            ----------
            Any
                An iterator.
        """
        return iter(list(self.changes))

    def record(self, change: PendingChange) -> None:
        """
            Add a change: it replaces a change of the same identity in place (keeping the first `before`); a change
            whose value equals the file value is dropped, an override removal cancels a pending addition.

            Parameters
            ----------
            change : PendingChange
                The change.

            Returns
            ----------
            None
                Nothing.
        """
        index: int | None = next((position for position, item in enumerate(self.changes) if item.identity == change.identity), None)
        if index is not None:
            previous: PendingChange = self.changes[index]
            if change.kind in (ChangeKind.OVERRIDE_ADD, ChangeKind.OVERRIDE_REMOVE):
                if previous.kind is not change.kind:
                    del self.changes[index]
                return
            change = PendingChange(change.kind, change.rule_id, change.code, change.key, previous.before, change.after,
                                   change.glob, change.selector, change.origin_widget)
            if change.after == change.before:
                del self.changes[index]
                return
            self.changes[index] = change
            return
        if change.kind in (ChangeKind.SET, ChangeKind.UNSET) and change.after == change.before:
            return
        self.changes.append(change)

    def revert(self, identity: tuple[str, ...]) -> bool:
        """
            Drop one change.

            Parameters
            ----------
            identity : tuple[str, ...]
                Its identity.

            Returns
            ----------
            bool
                True when it was pending.
        """
        before: int = len(self.changes)
        self.changes = [item for item in self.changes if item.identity != identity]
        return len(self.changes) != before

    def clear(self) -> None:
        """
            Drop every change.

            Returns
            ----------
            None
                Nothing.
        """
        self.changes = []

    def drop_rule(self, rule_id: str) -> None:
        """
            Drop the changes of one rule (after its delete or reset).

            Parameters
            ----------
            rule_id : str
                The rule.

            Returns
            ----------
            None
                Nothing.
        """
        self.changes = [item for item in self.changes if item.rule_id != rule_id]

    def of_rule(self, rule_id: str) -> list[PendingChange]:
        """
            Changes of one rule.

            Parameters
            ----------
            rule_id : str
                The rule.

            Returns
            ----------
            list[PendingChange]
                The changes.
        """
        return [item for item in self.changes if item.rule_id == rule_id]

    def value(self, rule_id: str, key: str) -> tuple[bool, str | None]:
        """
            Pending value of a key.

            Parameters
            ----------
            rule_id : str
                The rule.
            key : str
                The key.

            Returns
            ----------
            tuple[bool, str | None]
                (whether a change is pending, its value; None for a removal).
        """
        for item in self.changes:
            if item.identity == ("rule", rule_id, key):
                return True, item.after
        return False, None


@dataclass(frozen=True, slots=True)
class CheckView:
    """
        One check of a rule as the Rules tab shows it.
        (dataclass)

        Attributes
        ----------
        id : str
            Check ID.
        description : str
            Description.
        severity : str
            Effective severity.
        severity_origin : str
            `project (check)`, `project`, `rule file`.
        file_severity : str
            Severity of the rule file.
        detection : str
            Detection level.
        safe_fix : bool
            Whether it has a safe fix.
        enabled : bool
            Whether it runs when its rule is on.
        enabled_origin : str
            `project`, `[rules] disable = <selector>`, `default`.
        configured_enabled : str | None
            `check.<id>.enabled` of the file.
        configured_severity : str | None
            `check.<id>.severity` of the file.
        arguments : tuple[str, ...]
            Arguments it references.
        hits : int | None
            Findings of the check in the current report, None before a check.
    """

    id: str
    description: str
    severity: str
    severity_origin: str
    file_severity: str
    detection: str
    safe_fix: bool
    enabled: bool
    enabled_origin: str
    configured_enabled: str | None
    configured_severity: str | None
    arguments: tuple[str, ...]
    hits: int | None


@dataclass(frozen=True, slots=True)
class ArgumentView:
    """
        One argument of a rule with its value and origin (ui/06 section 3.2).
        (dataclass)

        Attributes
        ----------
        name : str
            Name.
        type : str
            Type (`int`, `list`...).
        value : str
            Effective value as written.
        origin : str
            `override`, `project`, `rule file`, `default`.
        default : str
            Value of the rule file.
        constraint : str
            Range or choices (`min 1`, `one of a, b`).
        description : str
            Description.
        configured : str | None
            Value of the configuration file.
        run_override : str | None
            `-S` value of the Run panel.
        choices : tuple[str, ...]
            Choices of an enum.
    """

    name: str
    type: str
    value: str
    origin: str
    default: str
    constraint: str
    description: str
    configured: str | None
    run_override: str | None
    choices: tuple[str, ...] = ()


@dataclass(frozen=True, slots=True)
class OverrideView:
    """
        One entry of an `[override:<glob>]` section that names a rule (ui/06 section 6.3).
        (dataclass)

        Attributes
        ----------
        glob : str
            Files it applies to.
        key : str
            `enable` or `disable`.
        selector : str
            Selector as written.
        editable : bool
            Whether it names this rule (or one of its checks) only; category entries are read-only here.
        effect : str
            `disables C-F4 for tests/**`.
    """

    glob: str
    key: str
    selector: str
    editable: bool
    effect: str


@dataclass(frozen=True, slots=True)
class RuleView:
    """
        One rule as the Rules tab shows it: definition, project state, origins and hits.
        (dataclass)

        Attributes
        ----------
        rule_id : str
            `<category>/<name>`.
        category : str
            Category.
        name : str
            Name.
        code : str
            Code.
        title : str
            Title.
        summary : str
            Summary.
        rationale : str
            Rationale on one line.
        advice : str
            Advice on one line.
        origin : str
            `builtin`, `addon:<name>` or `custom`.
        source : str
            Rule file.
        status : str
            `preview`, `stable`, `deprecated`.
        detection : str
            Detection level.
        severity : str
            Effective severity of the rule.
        severity_origin : str
            `project` or `rule file`.
        file_severity : str
            Severity of the rule file.
        state : str
            `on`, `partly`, `off`.
        active : bool
            Whether `check` runs it.
        enabled_origin : str
            Where the enabled state comes from.
        checks : tuple[CheckView, ...]
            Checks.
        arguments : tuple[ArgumentView, ...]
            Arguments.
        overrides : tuple[OverrideView, ...]
            Override entries naming it.
        configured : Mapping[str, str]
            Raw values of its section.
        section : str
            Section name written (`rule:C-F4` or `rule:functions/number_of_lines`).
        aliases : tuple[str, ...]
            Extra selectors.
        tags : tuple[str, ...]
            Tags.
        applies_to : tuple[str, ...]
            File kinds.
        suppressible : bool
            Whether suppressions may hide it.
        epitech : Mapping[str, str]
            `ref`, `version`, `banana`, `manual_part` (empty strings when absent).
        safe_fix : bool
            Whether a check has a safe fix.
        hits : int | None
            Findings in the current report.
        doc : str
            Documentation link.
        examples : int
            Number of examples.
        run_only : bool | None
            Whether `-R` of the Run panel selects it (None without `-R`).
        lifecycle : Mapping[str, str]
            `since`, `deprecated_by`, `requires_jccs` (non-empty ones).
        package : str
            Package of the rule (`jccs`, `project`).
        ruleset : str | None
            Qualified set of the rule (`jccs:epitech`), None for a custom rule.
        language : str
            Language the rule checks.
        selected : bool
            Whether the rule belongs to a selected set (or is a custom rule in scope); a rule of another set shows
            `not selected` and runs only when named (plan 22, SET-09).
    """

    rule_id: str
    category: str
    name: str
    code: str
    title: str
    summary: str
    rationale: str
    advice: str
    origin: str
    source: str
    status: str
    detection: str
    severity: str
    severity_origin: str
    file_severity: str
    state: str
    active: bool
    enabled_origin: str
    checks: tuple[CheckView, ...]
    arguments: tuple[ArgumentView, ...]
    overrides: tuple[OverrideView, ...]
    configured: Mapping[str, str]
    section: str
    aliases: tuple[str, ...]
    tags: tuple[str, ...]
    applies_to: tuple[str, ...]
    suppressible: bool
    epitech: Mapping[str, str]
    safe_fix: bool
    hits: int | None
    doc: str
    examples: int
    run_only: bool | None = None
    lifecycle: Mapping[str, str] = field(default_factory=dict)
    package: str = "jccs"
    ruleset: str | None = None
    language: str = "c"
    selected: bool = True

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
    def group(self) -> str:
        """
            Key of the category node of the rule in the Catalogue tree (ui/06 section 2).

            Returns
            ----------
            str
                `jccs:epitech/functions`, or `project:functions` for a custom rule.
        """
        return self.rule_id[:-len(self.name) - 1]

    @property
    def group_keys(self) -> tuple[str, ...]:
        """
            Keys of every tree node above the rule: package, set (not for a custom rule), category.

            Returns
            ----------
            tuple[str, ...]
                `("jccs", "jccs:epitech", "jccs:epitech/functions")`.
        """
        if self.ruleset is None:
            return (self.package, self.group)
        return (self.package, self.ruleset, self.group)

    @property
    def builtin(self) -> bool:
        """
            Whether the rule belongs to a ruleset of JCCS or of an addon (its file is read-only, UIR-19).

            Returns
            ----------
            bool
                True for a built-in or addon rule.
        """
        return self.origin != "custom"

    def check(self, check_id: str) -> CheckView | None:
        """
            One check.

            Parameters
            ----------
            check_id : str
                Its ID.

            Returns
            ----------
            CheckView | None
                The check.
        """
        return next((item for item in self.checks if item.id == check_id), None)


@dataclass(frozen=True, slots=True)
class CustomFile:
    """
        One `*.ini` file of the custom rules directory (ui/06 section 8.1).
        (dataclass)

        Attributes
        ----------
        path : Path
            The file.
        category : str
            Its directory.
        name : str
            Its stem.
        text : str
            Its content (empty when unreadable).
        digest : str
            SHA-256 of the content.
        error : str | None
            Load error (`<line>: <message>`), None when valid.
    """

    path: Path
    category: str
    name: str
    text: str
    digest: str
    error: str | None

    @property
    def rule_id(self) -> str:
        """
            Qualified ID of the custom rule of the file.

            Returns
            ----------
            str
                `project:<category>/<name>`.
        """
        from sources.constants import PROJECT_PACKAGE

        return f"{PROJECT_PACKAGE}:{self.category}/{self.name}"


@dataclass(frozen=True, slots=True)
class ExplainEntry:
    """
        One code of `explain --list` in the Explain browser (ui/06 section 9).
        (dataclass)

        Attributes
        ----------
        code : str
            Code.
        title : str
            Title.
        rule_id : str | None
            Rule ID, None for an internal code.
        kind : str
            `builtin`, `custom`, `internal`.
        group : str
            Category group (`functions  C-F`, `Custom rules of this project`, `Internal codes`).
        severity : str
            Effective severity, `-` for internal codes.
        state : str
            `on`, `partly`, `off`, `-` for internal codes.
    """

    code: str
    title: str
    rule_id: str | None
    kind: str
    group: str
    severity: str
    state: str


@dataclass(frozen=True, slots=True)
class RulesetInfo:
    """
        One ruleset as the Catalogue tree shows it (ui/06 section 2, plan 22).
        (dataclass)

        Attributes
        ----------
        qualified : str
            `jccs:epitech`.
        package : str
            `jccs`.
        name : str
            `epitech`.
        language : str
            `c`.
        title : str
            Display name.
        code_prefix : str
            Prefix of its codes.
        default : bool
            Whether it is the default set of its language.
        selected : bool
            Whether the run uses it.
    """

    qualified: str
    package: str
    name: str
    language: str
    title: str
    code_prefix: str
    default: bool
    selected: bool


@dataclass
class RulesModel:
    """
        Immutable view the Rules sub-tabs render (ui/06 section 3.1), built by a `read` job.
        (dataclass)

        Attributes
        ----------
        root : Path
            Project root.
        config_path : Path
            File the settings are written to.
        config_label : str
            Project-relative name of that file (`.JCCS/.jccs.ini`).
        session_config : bool
            Whether the session uses a `-c` file (UIR-22).
        config_exists : bool
            Whether the file exists (a first save creates `.JCCS/`).
        config_text : str
            Text of the file (the template that a first save creates when missing).
        config_digest : str
            SHA-256 of the file as read ("" when it is missing).
        config_error : str | None
            Loader message of an invalid configuration (built-in values shown).
        read_only_reason : str | None
            Why settings cannot be written, None when they can.
        rules_directory : Path
            Custom rules directory.
        rules_directory_reason : str | None
            Why custom rule files cannot be written, None when they can.
        rules : dict[str, RuleView]
            Rules by ID, in tree order.
        categories : list[str]
            Categories in tree order.
        prefixes : dict[str, str]
            Epitech prefix of each category (`C-F`), or `custom`.
        custom_files : list[CustomFile]
            Custom rule files.
        explain_entries : list[ExplainEntry]
            Codes of `explain --list`.
        has_report : bool
            Whether a check ran in the session.
        list_json : str
            `rule --list --json` of every rule.
        explain_list_json : str
            `explain --list --json`.
        rule_json : dict[str, str]
            `rule --show --json` by rule ID.
        catalog : Any
            Rule catalog (backend only).
        config : Any
            Project configuration (backend only).
        rulesets : dict[str, RulesetInfo]
            Known sets by qualified name, in tree order.
        selection : dict[str, str]
            Qualified set of each language (`--ruleset`, then `[rulesets]`, then the default set).
    """

    root: Path
    config_path: Path
    config_label: str
    session_config: bool
    config_exists: bool
    config_text: str
    config_digest: str
    config_error: str | None
    read_only_reason: str | None
    rules_directory: Path
    rules_directory_reason: str | None
    rules: dict[str, RuleView]
    categories: list[str]
    prefixes: dict[str, str]
    custom_files: list[CustomFile]
    explain_entries: list[ExplainEntry]
    has_report: bool
    list_json: str
    explain_list_json: str
    rule_json: dict[str, str]
    catalog: Any = None
    config: Any = None
    rulesets: dict[str, "RulesetInfo"] = field(default_factory=dict)
    selection: dict[str, str] = field(default_factory=dict)

    def rule(self, rule_id: str | None) -> RuleView | None:
        """
            A rule by ID.

            Parameters
            ----------
            rule_id : str | None
                The ID.

            Returns
            ----------
            RuleView | None
                The rule.
        """
        return self.rules.get(rule_id) if rule_id is not None else None

    def by_code(self, code: str) -> RuleView | None:
        """
            First rule with a code, ID or alias.

            Parameters
            ----------
            code : str
                The code.

            Returns
            ----------
            RuleView | None
                The rule.
        """
        name: str = strip_check(code)
        if name in self.rules:
            return self.rules[name]
        for view in self.rules.values():
            if name == view.code:
                return view
        for view in self.rules.values():
            if name in view.aliases:
                return view
        return None

    def invalid_files(self) -> list[CustomFile]:
        """
            Custom rule files that do not load.

            Returns
            ----------
            list[CustomFile]
                The files.
        """
        return [item for item in self.custom_files if item.error is not None]


@dataclass(frozen=True, slots=True)
class ChangePreview:
    """
        The configuration text a change set gives, before any write (ui/06 section 7.3).
        (dataclass)

        Attributes
        ----------
        text : str
            New text.
        errors : list[tuple[PendingChange, str]]
            Changes refused, with the message.
        diff : list[str]
            Unified diff of the file.
    """

    text: str
    errors: list[tuple[PendingChange, str]]
    diff: list[str]


@dataclass(frozen=True, slots=True)
class SaveOutcome:
    """
        Result of a settings save job.
        (dataclass)

        Attributes
        ----------
        written : bool
            Whether the file was written.
        conflict : bool
            Whether the file changed on disk since the model was read (nothing written).
        disk_text : str
            Text found on disk (conflicts).
        created_directory : Path | None
            `.JCCS` directory created by this first write.
    """

    written: bool
    conflict: bool = False
    disk_text: str = ""
    created_directory: Path | None = None


@dataclass(frozen=True, slots=True)
class FileOutcome:
    """
        Result of a custom rule file job (create, duplicate, import, delete, reset, export, save).
        (dataclass)

        Attributes
        ----------
        path : Path | None
            File written or removed.
        conflict : bool
            Whether the file changed on disk since it was read (save only; nothing written).
        message : str
            What happened, for the toast.
        kept : tuple[str, ...]
            Fixture files kept by a delete.
    """

    path: Path | None
    conflict: bool = False
    message: str = ""
    kept: tuple[str, ...] = ()


@dataclass(frozen=True, slots=True)
class Validation:
    """
        Result of `rule --validate` on a buffer or a file, for the screens.
        (dataclass)

        Attributes
        ----------
        path : Path
            The file.
        loads : bool
            Whether the rule loads.
        problems : tuple[tuple[int | None, str, str | None], ...]
            (line, message, hint) of each problem.
        examples_run : bool
            Whether the examples ran.
        examples_total : int
            Examples run.
        examples_passed : int
            Examples passed.
        json : str
            `rule --validate --json`.
        id_matches : bool
            Whether the `[rule] id` matches the file name.
        notes : tuple[tuple[str, str | None], ...]
            (message, hint) of each note: remarks that do not make the rule invalid.
    """

    path: Path
    loads: bool
    problems: tuple[tuple[int | None, str, str | None], ...]
    examples_run: bool
    examples_total: int
    examples_passed: int
    json: str
    id_matches: bool = True
    notes: tuple[tuple[str, str | None], ...] = ()

    @property
    def valid(self) -> bool:
        """
            Whether nothing is wrong.

            Returns
            ----------
            bool
                True when valid.
        """
        return not self.problems

    def lines(self) -> list[str]:
        """
            Problems as `rule --validate` prints them (`<line>: <message> (<hint>)`).

            Returns
            ----------
            list[str]
                The lines.
        """
        return [(f"{line}: " if line else "") + message + (f" ({hint})" if hint else "") for line, message, hint in self.problems]

    def note_lines(self) -> list[str]:
        """
            Notes as `rule --validate` prints them (`note: <message> (<hint>)`).

            Returns
            ----------
            list[str]
                The lines.
        """
        return [f"note: {message}" + (f" ({hint})" if hint else "") for message, hint in self.notes]


@dataclass(frozen=True, slots=True)
class ImportCheck:
    """
        What an import would do (ui/06 section 8.8).
        (dataclass)

        Attributes
        ----------
        source : Path
            The file picked.
        text : str
            Its content.
        rule_id : str
            Its `[rule] id` ("" when missing).
        title : str
            Its title.
        target : Path | None
            Where it would be installed.
        validation : Validation | None
            Load and examples result.
        fixtures : tuple[tuple[str, bool], ...]
            (fixture, found) pairs.
        refusal : str | None
            Why the import is refused (built-in name, clash, load error, missing fixture).
        exists : bool
            Whether a custom rule with this ID exists.
    """

    source: Path
    text: str
    rule_id: str
    title: str
    target: Path | None
    validation: Validation | None
    fixtures: tuple[tuple[str, bool], ...]
    refusal: str | None
    exists: bool


@dataclass(frozen=True, slots=True)
class ExplainResult:
    """
        Result of an explain job (ui/06 section 10).
        (dataclass)

        Attributes
        ----------
        query : str
            Identifier as typed.
        text : str
            `jccs explain <code>` text output without styling (copied with `Y`).
        json : str
            `jccs explain <code> --json` (copied with `c`).
        entries : tuple[dict[str, Any], ...]
            One summary per explanation: `code`, `rule_id`, `kind`, `doc`, `source`, `builtin`, `selected_check`,
            `internal`.
        built_in_values : bool
            Whether the built-in values are shown (no project, or an invalid configuration).
        warning : str | None
            Warning of an invalid configuration (plan 15, E9).
        error : str | None
            Message of an unknown identifier.
        hint : str | None
            Hint of the error (`Did you mean ...`).
        suggestions : tuple[str, ...]
            Close identifiers, clickable.
    """

    query: str
    text: str
    json: str
    entries: tuple[dict[str, Any], ...]
    built_in_values: bool
    warning: str | None = None
    error: str | None = None
    hint: str | None = None
    suggestions: tuple[str, ...] = ()


def package_key(package: str) -> tuple[int, str]:
    """
        Tree order of a package: `jccs`, then `project`, then the addons by name (ui/06 section 2).

        Parameters
        ----------
        package : str
            The package.

        Returns
        ----------
        tuple[int, str]
            The key.
    """
    from sources.constants import BUILTIN_PACKAGE, PROJECT_PACKAGE

    return ({BUILTIN_PACKAGE: 0, PROJECT_PACKAGE: 1}.get(package, 2), package)


def category_key(category: str) -> tuple[int, int, str]:
    """
        Sort key of a category in the tree: built-in order, other categories, then `extensions`.

        Parameters
        ----------
        category : str
            The category.

        Returns
        ----------
        tuple[int, int, str]
            The key.
    """
    if category in CATEGORY_ORDER:
        return 0, CATEGORY_ORDER.index(category), category
    if category == LAST_CATEGORY:
        return 2, 0, category
    return 1, 0, category


def strip_check(selector: str) -> str:
    """
        A selector without its `:<check>` suffix (`C-L3:comma`, `jccs:epitech/layout/spaces:comma`); the package
        separator of a qualified ID is kept.

        Parameters
        ----------
        selector : str
            The selector.

        Returns
        ----------
        str
            The rule part.
    """
    head, separator, tail = selector.rpartition(":")
    return selector if not separator or "/" in tail or not head else head


def natural_key(code: str) -> tuple[Any, ...]:
    """
        Natural sort key of a code (`C-G9` before `C-G10`).

        Parameters
        ----------
        code : str
            The code.

        Returns
        ----------
        tuple[Any, ...]
            The key.
    """
    head: str = code.rstrip("0123456789")
    tail: str = code[len(head):]
    return (head, int(tail) if tail else -1, code)


def unified_diff(before: str, after: str, label: str) -> list[str]:
    """
        Unified diff lines of two texts.

        Parameters
        ----------
        before : str
            Old text.
        after : str
            New text.
        label : str
            File name.

        Returns
        ----------
        list[str]
            The lines, without line endings.
    """
    return [line.rstrip("\n") for line in difflib.unified_diff(before.splitlines(True), after.splitlines(True), f"a/{label}", f"b/{label}")]


def _writable(path: Path) -> str | None:
    """
        Why a file (or the directory that will hold it) cannot be written.

        Parameters
        ----------
        path : Path
            The file.

        Returns
        ----------
        str | None
            The reason, None when writable.
    """
    target: Path = path
    while not target.exists():
        if target.parent == target:
            return f"{path} cannot be created"
        target = target.parent
    if not os.access(target, os.W_OK):
        return "permission denied" if target == path else f"{target} is not writable"
    if target == path and path.is_file() and not os.access(path.parent, os.W_OK):
        return f"{path.parent} is not writable"
    return None


class RulesBackend:
    """
        Calls of the rules screens to JCCS code (ui/06-rules-and-explain.md, ui/02 section 10).

        Attributes
        ----------
        services : Services
            Seams of the UI process.
        core : CoreBackend
            Shell calls (child jobs, command lines).
    """

    def __init__(self, services: Services, core: CoreBackend) -> None:
        """
            Create the backend.

            Parameters
            ----------
            services : Services
                Seams of the UI process.
            core : CoreBackend
                Shell calls.

            Returns
            ----------
            None
                Nothing.
        """
        self.services: Services = services
        self.core: CoreBackend = core

    # ------------------------------------------------------------------ model

    def config_path(self, root: Path, config_file: Path | None) -> Path:
        """
            File the settings of a session are written to: the `-c` file, else `.JCCS/.jccs.ini` (UIR-22).

            Parameters
            ----------
            root : Path
                Project root.
            config_file : Path | None
                Session `-c` file.

            Returns
            ----------
            Path
                The file.
        """
        from sources.constants import CONFIG_FILE_NAME, PROJECT_DIRECTORY_NAME

        return config_file if config_file is not None else root / PROJECT_DIRECTORY_NAME / CONFIG_FILE_NAME

    def watched_files(self, model: RulesModel) -> list[Path]:
        """
            Files the watcher of the Rules tab stats (ui/06 section 3.4, UIR-21).

            Parameters
            ----------
            model : RulesModel
                The model.

            Returns
            ----------
            list[Path]
                The configuration file and every custom rule file.
        """
        return [model.config_path, *(item.path for item in model.custom_files)]

    def stat(self, paths: Iterable[Path]) -> dict[str, tuple[int, int]]:
        """
            Size and mtime of some files (a cheap stat, allowed in the UI thread every 2 s).

            Parameters
            ----------
            paths : Iterable[Path]
                The files.

            Returns
            ----------
            dict[str, tuple[int, int]]
                (size, mtime in ns) by path; (-1, -1) for a missing file.
        """
        result: dict[str, tuple[int, int]] = {}
        for path in paths:
            try:
                info: os.stat_result = path.stat()
                result[str(path)] = (info.st_size, info.st_mtime_ns)
            except OSError:
                result[str(path)] = (-1, -1)
        return result

    def custom_directory_files(self, directory: Path) -> list[Path]:
        """
            `*.ini` files of a custom rules directory (two levels).

            Parameters
            ----------
            directory : Path
                The directory.

            Returns
            ----------
            list[Path]
                The files, sorted.
        """
        return sorted(directory.glob("*/*.ini")) if directory.is_dir() else []

    def model_body(self, root: Path, config_file: Path | None, report: Any, run_settings: Any, session_rulesets: tuple[str, ...] = ()) -> Callable[[JobContext], JobResult]:
        """
            Body of the job that builds the rules model (`jccs rule --list --json`, ui/06 section 14).

            Parameters
            ----------
            root : Path
                Project root.
            config_file : Path | None
                Session `-c` file.
            report : Any
                Current report of the session (hits), or None.
            run_settings : Any
                Run settings of the session (RunSettings or None).
            session_rulesets : tuple[str, ...]
                `jccs ui --ruleset` values.

            Returns
            ----------
            Callable[[JobContext], JobResult]
                The body; its result is a RulesModel.
        """
        def body(context: JobContext) -> JobResult:
            context.progress("load rules")
            return JobResult(result=self.build_model(root, config_file, report, run_settings, session_rulesets))
        return body

    def build_model(self, root: Path, config_file: Path | None, report: Any = None, run_settings: Any = None, session_rulesets: tuple[str, ...] = ()) -> RulesModel:
        """
            Build the rules model; never writes (unlike `jccs rule`, `.JCCS` is not created, ui/06 section 3.1). The
            addons the project enables are loaded as `rule --list` loads them (two-phase configuration, plan 18
            section 10.1): their packages join the tree; none with `--no-addons` (ui/10 E138).

            Parameters
            ----------
            root : Path
                Project root.
            config_file : Path | None
                Session `-c` file.
            report : Any
                Current report (hits), or None.
            run_settings : Any
                Run settings (`rulesets`, `only`, `overrides`), or None.
            session_rulesets : tuple[str, ...]
                `jccs ui --ruleset` values (the sets shown as selected, with the Ruleset fields of the Run panel).

            Returns
            ----------
            RulesModel
                The model.
        """
        from sources.addons.project import project_addons
        from sources.configs.editor import text_digest
        from sources.configs.project import ProjectConfig, load_project_config_file, render_config_template
        from sources.constants import PROJECT_DIRECTORY_NAME
        from sources.errors.base import JccsError, error_message
        from sources.rules.catalog import RuleCatalog
        from sources.rules.loader import load_rule_file

        path: Path = self.config_path(root, config_file)
        builtin: RuleCatalog = RuleCatalog.load()
        exists: bool = path.is_file()
        text: str = ""
        digest: str = ""
        read_only: str | None = None
        if exists:
            try:
                text = path.read_text(encoding="utf-8")
                digest = text_digest(text)
            except (OSError, UnicodeDecodeError) as error:
                read_only = f"cannot be read: {error}"
        else:
            text = render_config_template(builtin.rules.values())
        config_error: str | None = None
        config: Any = ProjectConfig(directory=root / PROJECT_DIRECTORY_NAME)
        addons: Any = None
        if exists and read_only is None:
            try:
                config = load_project_config_file(path)
                addons = project_addons(config, self.services)
                if len(addons):
                    config = load_project_config_file(path, addons)
                    builtin = RuleCatalog.load(addons=addons)
            except JccsError as error:
                config_error = error_message(error) + (f" ({error.hint})" if error.hint else "")
                config = ProjectConfig(directory=root / PROJECT_DIRECTORY_NAME)
                addons = None
        rules_directory: Path = config.custom_rules_directory or root / PROJECT_DIRECTORY_NAME / "rules"
        custom_files: list[CustomFile] = []
        valid_rules: list[Any] = []
        for file in self.custom_directory_files(rules_directory):
            content: str = ""
            try:
                content = file.read_text(encoding="utf-8")
                rule: Any = load_rule_file(file, rules_directory, builtin=False, addons=addons)
                valid_rules.append(rule)
                custom_files.append(CustomFile(file, file.parent.name, file.stem, content, text_digest(content), None))
            except (OSError, UnicodeDecodeError) as error:
                custom_files.append(CustomFile(file, file.parent.name, file.stem, content, text_digest(content), f"cannot be read: {error}"))
            except JccsError as error:
                line: Any = getattr(error, "line", None)
                custom_files.append(CustomFile(file, file.parent.name, file.stem, content, text_digest(content),
                                               (f"{line}: " if line else "") + error_message(error).split("\n")[0]))
        catalog: Any = builtin
        if valid_rules:
            try:
                catalog = RuleCatalog([*builtin.rules.values(), *valid_rules], builtin.rulesets, custom_prefix=config.custom_prefix)
            except JccsError as error:
                message: str = error_message(error).split("\n")[0]
                source: str = str(getattr(error, "path", "") or "")
                custom_files = [replace_error(item, message) if str(item.path) == source or not source else item for item in custom_files]
        from sources.engine.plan import build_plan

        flags: tuple[str, ...] = tuple(session_rulesets) + tuple(f"{language}={name}" for language, name in getattr(run_settings, "rulesets", ()) or ())
        plan: Any = None
        if config_error is None:
            try:
                plan = build_plan(catalog, self._with_rulesets(config, catalog, flags))
            except JccsError as error:
                config_error = error_message(error) + (f" ({error.hint})" if error.hint else "")
                config = ProjectConfig(directory=root / PROJECT_DIRECTORY_NAME)
        if plan is None:
            plan = build_plan(catalog, self._with_rulesets(config, catalog, flags))
        if read_only is None:
            reason: str | None = _writable(path if exists else root / PROJECT_DIRECTORY_NAME / path.name)
            if reason is not None:
                read_only = reason
        if config_error is not None and read_only is None:
            read_only = "the configuration is invalid"
        return self._assemble(root, path, config_file is not None, exists, text, digest, config_error, read_only, rules_directory,
                              custom_files, catalog, config, plan, report, run_settings)

    @staticmethod
    def _with_rulesets(config: Any, catalog: Any, flags: tuple[str, ...]) -> Any:
        """
            The configuration with the `--ruleset` values of the session and the Run panel; values that do not
            resolve are left out (the check reports them).

            Parameters
            ----------
            config : Any
                ProjectConfig.
            catalog : Any
                RuleCatalog.
            flags : tuple[str, ...]
                `--ruleset` values, the last one of a language wins.

            Returns
            ----------
            Any
                The configuration.
        """
        from sources.engine.plan import with_ruleset_flags
        from sources.errors.base import JccsError

        kept: list[str] = []
        for value in flags:
            try:
                with_ruleset_flags(config, catalog, [value])
            except JccsError:
                continue
            kept.append(value)
        return with_ruleset_flags(config, catalog, kept)

    def _assemble(self, root: Path, path: Path, session_config: bool, exists: bool, text: str, digest: str, config_error: str | None,
                  read_only: str | None, rules_directory: Path, custom_files: list[CustomFile], catalog: Any, config: Any, plan: Any,
                  report: Any, run_settings: Any) -> RulesModel:
        """
            Turn the loaded catalog, configuration and plan into the model.

            Parameters
            ----------
            root : Path
                Project root.
            path : Path
                Configuration file.
            session_config : bool
                Whether it is a `-c` file.
            exists : bool
                Whether it exists.
            text : str
                Its text.
            digest : str
                Its SHA-256.
            config_error : str | None
                Loader message.
            read_only : str | None
                Why settings cannot be written.
            rules_directory : Path
                Custom rules directory.
            custom_files : list[CustomFile]
                Custom rule files.
            catalog : Any
                RuleCatalog.
            config : Any
                ProjectConfig.
            plan : Any
                ActivePlan.
            report : Any
                Current report, or None.
            run_settings : Any
                Run settings, or None.

            Returns
            ----------
            RulesModel
                The model.
        """
        from sources.configs import rule_settings
        from sources.configs.project import default_text
        from sources.explain.build import one_line
        from sources.explain.internal import INTERNAL_CODES
        from sources.explain.links import reference_link
        from sources.explain.render import list_entries, render_list
        from sources.rules.payload import RuleState, render_rule_json, render_rules_json
        from sources.ui.text import project_relative

        hits: dict[str, int] | None = None
        check_hits: dict[tuple[str, str], int] = {}
        if report is not None:
            hits = {}
            for diagnostic in report.result.diagnostics:
                hits[diagnostic.rule_id] = hits.get(diagnostic.rule_id, 0) + 1
                if diagnostic.check_id:
                    check_hits[(diagnostic.rule_id, diagnostic.check_id)] = check_hits.get((diagnostic.rule_id, diagnostic.check_id), 0) + 1
        from sources.rules.catalog import rule_in_scope

        active: dict[str, Any] = {bound.rule.id: bound for bound in plan.rules}
        selection: Any = plan.rulesets if plan.rulesets is not None else catalog.selection()
        only: set[str] | None = None
        run_overrides: dict[tuple[str, str], str] = {}
        if run_settings is not None:
            selected: Any = getattr(run_settings, "only", None)
            if selected is not None:
                only = {item.rule_id for _, items in self._resolve_list(catalog, selected, selection) for item in items}
            for rule_id, argument, value in getattr(run_settings, "overrides", ()) or ():
                run_overrides[(rule_id, argument)] = value
        enabled_selectors: list[tuple[str, Any]] = self._resolve_list(catalog, config.enable, selection)
        disabled_selectors: list[tuple[str, Any]] = self._resolve_list(catalog, config.disable, selection)
        states: dict[str, Any] = {}
        views: list[RuleView] = []
        for rule in catalog.rules.values():
            settings: Any = rule_settings.rule_settings_of(config, rule)
            configured: dict[str, str] = rule_settings.configured_values(config, rule)
            in_scope: bool = rule_in_scope(rule, selection)
            states[rule.id] = RuleState(rule, rule.id in active, configured, in_scope)
            bound: Any = active.get(rule.id)
            checks: list[CheckView] = []
            for check in rule.checks:
                disabled_by: str | None = next((f"[rules] disable = {written}" for written, selected in disabled_selectors
                                                if any(item.rule_id == rule.id and item.check_id == check.id for item in selected)), None)
                configured_enabled: str | None = configured.get(f"check.{check.id}.enabled")
                if configured_enabled is not None:
                    enabled, enabled_origin = configured_enabled == "true", "project"
                elif disabled_by is not None:
                    enabled, enabled_origin = False, disabled_by
                else:
                    enabled, enabled_origin = True, "default"
                if bound is not None:
                    enabled = any(item.check.id == check.id for item in bound.checks)
                file_severity: str = (check.severity or rule.severity).value
                severity, severity_origin = file_severity, "rule file"
                if settings is not None and settings.severity is not None:
                    severity, severity_origin = settings.severity.value, "project"
                if f"check.{check.id}.severity" in configured:
                    severity, severity_origin = configured[f"check.{check.id}.severity"], "project (check)"
                checks.append(CheckView(
                    id=check.id, description=check.description, severity=severity, severity_origin=severity_origin,
                    file_severity=file_severity, detection=(check.detection or rule.detection).value,
                    safe_fix=check.fix.value == "safe", enabled=enabled, enabled_origin=enabled_origin,
                    configured_enabled=configured_enabled, configured_severity=configured.get(f"check.{check.id}.severity"),
                    arguments=tuple(dict.fromkeys(parameter.reference for parameter in check.parameters.values() if parameter.reference)),
                    hits=None if hits is None else check_hits.get((rule.id, check.id), 0),
                ))
            arguments: list[ArgumentView] = []
            for name, spec in rule.arguments.items():
                default: str = default_text(spec)
                value, origin = default, ("default" if rule.builtin else "rule file")
                if name in configured:
                    value, origin = configured[name], "project"
                run_value: str | None = run_overrides.get((rule.id, name))
                if run_value is not None:
                    value, origin = run_value, "override"
                constraint: list[str] = []
                if spec.minimum is not None:
                    constraint.append(f"min {_number(spec.minimum)}")
                if spec.maximum is not None:
                    constraint.append(f"max {_number(spec.maximum)}")
                if spec.choices:
                    constraint.append("one of " + ", ".join(spec.choices))
                arguments.append(ArgumentView(name, spec.type.value, value, origin, default, ", ".join(constraint), spec.description,
                                              configured.get(name), run_value, tuple(spec.choices)))
            state: str = "off"
            if bound is not None:
                state = "on" if all(item.enabled for item in checks) else "partly"
            enabled_origin: str = self._enabled_origin(rule, settings, enabled_selectors, disabled_selectors, in_scope)
            run_only: bool | None = None if only is None else rule.id in only
            if run_only is not None:
                enabled_origin = f"run (-R {'selects' if run_only else 'leaves out'} it); file: {enabled_origin}"
            severity_view: str = rule.severity.value
            severity_view_origin: str = "rule file"
            if settings is not None and settings.severity is not None:
                severity_view, severity_view_origin = settings.severity.value, "project"
            lifecycle: dict[str, str] = {key: value for key, value in (("since", rule.since), ("deprecated_by", rule.deprecated_by),
                                                                      ("requires_jccs", rule.requires_jccs)) if value}
            views.append(RuleView(
                rule_id=rule.id, category=rule.category, name=rule.name, code=rule.code, title=rule.title,
                summary=one_line(rule.summary), rationale=one_line(rule.rationale), advice=one_line(rule.advice),
                origin="custom" if rule.custom else rule.origin, source=rule.source, status=rule.status.value,
                detection=rule.detection.value, severity=severity_view, severity_origin=severity_view_origin,
                file_severity=rule.severity.value, state=state, active=bound is not None, enabled_origin=enabled_origin,
                checks=tuple(checks), arguments=tuple(arguments), overrides=tuple(self._overrides(catalog, config, rule)),
                configured=configured, section=rule_settings.section_name(config, rule), aliases=tuple(rule.selectors[1:]),
                tags=tuple(rule.tags), applies_to=tuple(sorted(str(kind) for kind in rule.applies_to)), suppressible=rule.suppressible,
                epitech={"ref": rule.epitech.ref or "", "version": str(rule.epitech.version or ""),
                         "banana": rule.epitech.banana.value if rule.epitech.banana else "", "manual_part": rule.epitech.manual_part or ""},
                safe_fix=any(item.safe_fix for item in checks), hits=None if hits is None else hits.get(rule.id, 0),
                doc=reference_link(rule, catalog.addons), examples=len(rule.examples), run_only=run_only, lifecycle=lifecycle,
                package=rule.package, ruleset=rule.qualified_set, language=rule.language, selected=in_scope,
            ))
        selected_sets: frozenset[str] = selection.qualified
        rulesets: dict[str, RulesetInfo] = {}
        for ruleset in sorted(catalog.rulesets.rulesets.values(), key=lambda item: (item.package != "jccs", item.package, item.qualified not in selected_sets, item.name)):
            rulesets[ruleset.qualified] = RulesetInfo(ruleset.qualified, ruleset.package, ruleset.name, ruleset.language, ruleset.title,
                                                      ruleset.code_prefix, ruleset.default, ruleset.qualified in selected_sets)
        set_rank: dict[str, int] = {name: index for index, name in enumerate(rulesets)}
        views.sort(key=lambda view: (package_key(view.package), set_rank.get(view.ruleset or "", len(set_rank)), category_key(view.category),
                                     natural_key(view.code), view.rule_id))
        categories: list[str] = sorted(dict.fromkeys(view.category for view in views), key=category_key)
        prefixes: dict[str, str] = {}
        for group in dict.fromkeys(view.group for view in views):
            members: list[RuleView] = [view for view in views if view.group == group]
            codes: list[str] = [view.code for view in members if view.code != view.rule_id]
            prefix: str = codes[0].rstrip("0123456789") if codes else ""
            prefixes[group] = prefix if prefix and all(code.startswith(prefix) for code in codes) else "custom" if all(
                view.origin == "custom" for view in members) else ""
        by_id: dict[str, RuleView] = {view.rule_id: view for view in views}
        entries_raw: list[dict[str, Any]] = list_entries(catalog, {code: entry.title for code, entry in INTERNAL_CODES.items()})
        entries: list[ExplainEntry] = []
        for entry in entries_raw:
            view: RuleView | None = by_id.get(entry["rule_id"]) if entry["rule_id"] else None
            if view is None:
                entries.append(ExplainEntry(entry["code"], entry["title"], None, "internal", INTERNAL_GROUP, "-", "-"))
            else:
                set_name: str = (view.ruleset or "").partition(":")[2]
                group: str = CUSTOM_GROUP if view.origin == "custom" else f"{set_name}/{view.category}  {prefixes.get(view.group, '')}".rstrip()
                entries.append(ExplainEntry(entry["code"], entry["title"], view.rule_id, view.origin, group, view.severity, view.state))
        label: str = project_relative(path, root, self.services.env)
        rules_reason: str | None = _writable(rules_directory)
        return RulesModel(
            root=root, config_path=path, config_label=label, session_config=session_config, config_exists=exists, config_text=text,
            config_digest=digest, config_error=config_error, read_only_reason=read_only, rules_directory=rules_directory,
            rules_directory_reason=rules_reason, rules=by_id, categories=categories, prefixes=prefixes, custom_files=custom_files,
            explain_entries=entries, has_report=report is not None,
            list_json=render_rules_json([states[view.rule_id] for view in views]),
            explain_list_json=render_list(entries_raw, True),
            rule_json={rule_id: render_rule_json(state) for rule_id, state in states.items()},
            catalog=catalog, config=config, rulesets=rulesets, selection=dict(selection.sets),
        )

    def _resolve_list(self, catalog: Any, selectors: Iterable[str], selection: Any = None) -> list[tuple[str, Any]]:
        """
            Selectors of a `[rules]` list with what they select (unknown ones are left out).

            Parameters
            ----------
            catalog : Any
                RuleCatalog.
            selectors : Iterable[str]
                The selectors.
            selection : Any
                RulesetSelection of `*`, None for the default sets.

            Returns
            ----------
            list[tuple[str, Any]]
                (selector, selected rules) pairs.
        """
        from sources.errors.base import JccsError

        result: list[tuple[str, Any]] = []
        for selector in selectors:
            try:
                result.append((selector, catalog.resolve(selector, selection=selection)))
            except JccsError:
                continue
        return result

    def _enabled_origin(self, rule: Any, settings: Any, enabled: list[tuple[str, Any]], disabled: list[tuple[str, Any]], in_scope: bool = True) -> str:
        """
            Origin of the enabled state of a rule (ui/06 section 3.2).

            Parameters
            ----------
            rule : Any
                RuleDefinition.
            settings : Any
                Its RuleSettings, or None.
            enabled : list[tuple[str, Any]]
                `[rules] enable` selectors.
            disabled : list[tuple[str, Any]]
                `[rules] disable` selectors.
            in_scope : bool
                Whether the rule belongs to a selected set.

            Returns
            ----------
            str
                The origin.
        """
        if settings is not None and settings.enabled is not None:
            text: str = f"project ([rule:{settings.rule_id}] enabled = {'true' if settings.enabled else 'false'})"
            for written, selected in disabled:
                if any(item.rule_id == rule.id and item.check_id is None for item in selected):
                    text += f"; overrides [rules] disable = {written}"
            return text
        for written, selected in disabled:
            if any(item.rule_id == rule.id and item.check_id is None for item in selected):
                return f"[rules] disable = {written}"
        for written, selected in enabled:
            if any(item.rule_id == rule.id for item in selected):
                return f"[rules] enable = {written}"
        if not in_scope:
            return f"not selected (ruleset {rule.qualified_set} is not selected; enable it to add this rule alone)"
        return "default (stable rule)" if rule.status.value != "preview" else "default (preview rules are off)"

    def _overrides(self, catalog: Any, config: Any, rule: Any) -> list[OverrideView]:
        """
            `[override:<glob>]` entries that name a rule, in file order.

            Parameters
            ----------
            catalog : Any
                RuleCatalog.
            config : Any
                ProjectConfig.
            rule : Any
                RuleDefinition.

            Returns
            ----------
            list[OverrideView]
                The entries.
        """
        from sources.errors.base import JccsError

        result: list[OverrideView] = []
        for override in config.overrides:
            for key, selectors in (("enable", override.enable), ("disable", override.disable)):
                for selector in selectors:
                    try:
                        selected: Any = catalog.resolve(selector)
                    except JccsError:
                        continue
                    mine: list[Any] = [item for item in selected if item.rule_id == rule.id]
                    if not mine:
                        continue
                    editable: bool = len(selected) == 1
                    target: str = rule.code + (f":{mine[0].check_id}" if mine[0].check_id else "")
                    verb: str = "enables" if key == "enable" else "disables"
                    result.append(OverrideView(override.glob, key, selector, editable,
                                               f"{verb} {target} for {override.glob}" + ("" if editable else f" ({'group' if selector.endswith('*') else 'selector'})")))
        return result

    # ------------------------------------------------------------------ settings

    def validate_value(self, model: RulesModel, rule_id: str, key: str, value: str) -> str | None:
        """
            Error of a value typed in the editor, through the validation of `rule --set` (in-memory, ui/06 6.2).

            Parameters
            ----------
            model : RulesModel
                The model.
            rule_id : str
                The rule.
            key : str
                The key.
            value : str
                Raw value.

            Returns
            ----------
            str | None
                The reason, None when valid.
        """
        from sources.configs.rule_settings import setting_spec
        from sources.errors.base import JccsError
        from sources.errors.usage import ValueConversionError

        rule: Any = model.catalog.rules.get(rule_id) if model.catalog is not None else None
        if rule is None:
            return f"Unknown rule '{rule_id}'."
        try:
            spec: Any = setting_spec(rule, key)
            spec.coerce(value, model.config_path.parent)
        except ValueConversionError as error:
            return str(error.reason)
        except JccsError as error:
            from sources.errors.base import error_message

            return error_message(error)
        except (ValueError, TypeError) as error:
            return str(error)
        return None

    def validate_glob(self, value: str) -> str | None:
        """
            Error of an override glob typed in a modal.

            Parameters
            ----------
            value : str
                The glob.

            Returns
            ----------
            str | None
                The reason, None when valid.
        """
        if not value.strip():
            return "Give a glob, for example tests/**."
        if "[" in value or "]" in value:
            return "A section name cannot hold [ or ]."
        if value.strip().startswith("/"):
            return "Give a project-relative glob."
        return None

    def apply_changes(self, model: RulesModel, changes: Iterable[PendingChange], base_text: str | None = None) -> ChangePreview:
        """
            Text of the configuration once a change set is applied, in change order, through `rule_settings` (ui/06
            section 7.3); in memory, nothing is written.

            Parameters
            ----------
            model : RulesModel
                The model (catalog and configuration).
            changes : Iterable[PendingChange]
                The changes.
            base_text : str | None
                Text to start from (default: the text of the model).

            Returns
            ----------
            ChangePreview
                The text, the refused changes and the diff.
        """
        from sources.configs.editor import IniEditor

        base: str = model.config_text if base_text is None else base_text
        editor: IniEditor = IniEditor(base)
        errors: list[tuple[PendingChange, str]] = self._apply(editor, model, changes)
        text: str = editor.text() if base or editor.lines else base
        return ChangePreview(text, errors, unified_diff(base, text, model.config_label))

    def _apply(self, editor: Any, model: RulesModel, changes: Iterable[PendingChange]) -> list[tuple[PendingChange, str]]:
        """
            Apply changes to an editor.

            Parameters
            ----------
            editor : Any
                IniEditor.
            model : RulesModel
                The model.
            changes : Iterable[PendingChange]
                The changes.

            Returns
            ----------
            list[tuple[PendingChange, str]]
                Changes refused, with the message.
        """
        from sources.configs import rule_settings
        from sources.errors.base import JccsError, error_message

        errors: list[tuple[PendingChange, str]] = []
        for change in changes:
            rule: Any = model.catalog.rules.get(change.rule_id)
            try:
                if change.kind is ChangeKind.OVERRIDE_ADD:
                    rule_settings.add_override_selector(editor, change.glob, change.key, change.selector)
                elif change.kind is ChangeKind.OVERRIDE_REMOVE:
                    rule_settings.remove_override_selector(editor, change.glob, change.key, change.selector)
                elif rule is None:
                    errors.append((change, f"Unknown rule '{change.rule_id}'."))
                elif change.kind is ChangeKind.UNSET or change.after is None:
                    rule_settings.unset_setting(editor, model.config, rule, change.key)
                elif change.key == "enabled":
                    rule_settings.toggle_rule(editor, model.config, rule, change.after == "true")
                elif change.key.startswith("check.") and change.key.endswith(".enabled"):
                    rule_settings.toggle_check(editor, model.config, rule, change.key.split(".")[1], change.after == "true")
                else:
                    rule_settings.set_setting(editor, model.config, rule, change.key, change.after)
            except JccsError as error:
                errors.append((change, error_message(error)))
        return errors

    def save_argv(self, changes: Iterable[PendingChange]) -> tuple[str, ...]:
        """
            Command line of a settings save: the equivalent `jccs rule` commands joined by `&&`; a change without one
            is a `#` note (ui/06 section 14).

            Parameters
            ----------
            changes : Iterable[PendingChange]
                The changes.

            Returns
            ----------
            tuple[str, ...]
                The arguments.
        """
        argv: list[str] = []
        for change in changes:
            if argv:
                argv.append("&&")
            command: tuple[str, ...] | None = change.command()
            argv.extend(command if command is not None else ("#", change.command_text()))
        return tuple(argv)

    def save_body(self, model: RulesModel, changes: list[PendingChange]) -> Callable[[JobContext], JobResult]:
        """
            Body of a settings save (`config-write`, ui/06 section 7.3): compare the SHA-256 of the file with the one
            of the model (a difference is a conflict, nothing is written), create `.JCCS` on a first save, then
            apply the changes through `edit_config_file` (atomic write, reload, restore on error).

            Parameters
            ----------
            model : RulesModel
                The model the changes were made on.
            changes : list[PendingChange]
                The changes.

            Returns
            ----------
            Callable[[JobContext], JobResult]
                The body; its result is a SaveOutcome.
        """
        def body(context: JobContext) -> JobResult:
            from sources.configs.editor import edit_config_file, text_digest
            from sources.configs.project import ensure_project_directory
            from sources.constants import PROJECT_DIRECTORY_NAME
            from sources.errors.base import JccsError
            from sources.errors.environment import ProjectEnvironmentError
            from sources.rules.catalog import RuleCatalog

            path: Path = model.config_path
            created: Path | None = None
            context.progress("compare")
            if not path.is_file():
                if model.config_exists or model.session_config:
                    return JobResult(result=SaveOutcome(False, conflict=True, disk_text=""))
                directory: Path = model.root / PROJECT_DIRECTORY_NAME
                existed: bool = directory.is_dir()
                ensure_project_directory(model.root, RuleCatalog.load().rules.values())
                created = None if existed else directory
            try:
                current: str = path.read_text(encoding="utf-8")
            except OSError as error:
                raise ProjectEnvironmentError(f"Cannot read '{path}': {error.strerror}.") from None
            expected: str = model.config_digest if model.config_exists else text_digest(model.config_text)
            if text_digest(current) != expected:
                return JobResult(result=SaveOutcome(False, conflict=True, disk_text=current))
            for change in changes:
                context.services.stdout.write(change.command_text(model.rules[change.rule_id].section if change.rule_id in model.rules else "") + "\n")
            context.progress("write")
            refused: list[str] = []

            def change_file(editor: Any) -> None:
                refused.extend(f"{change.describe()}: {message}" for change, message in self._apply(editor, model, changes))
                if refused:
                    raise ProjectEnvironmentError("Some changes are invalid: " + "; ".join(refused))
            try:
                edit_config_file(path, change_file)
            except JccsError:
                raise
            context.services.stdout.write(f"wrote {path}\n")
            return JobResult(result=SaveOutcome(True, created_directory=created))
        return body

    # ------------------------------------------------------------------ JSON

    def rules_list_json(self, model: RulesModel, rule_ids: Iterable[str]) -> str:
        """
            `rule --list --json` of some rules (the rules the filters show).

            Parameters
            ----------
            model : RulesModel
                The model.
            rule_ids : Iterable[str]
                The rules.

            Returns
            ----------
            str
                The document.
        """
        import json

        from sources.rules.payload import RULE_JSON_SCHEMA_VERSION

        full: dict[str, Any] = json.loads(model.list_json)
        wanted: list[str] = list(rule_ids)
        objects: dict[str, Any] = {item["id"]: item for item in full["rules"]}
        payload: dict[str, Any] = {"schema_version": RULE_JSON_SCHEMA_VERSION, "rules": [objects[rule_id] for rule_id in wanted if rule_id in objects]}
        return json.dumps(payload, indent=2, ensure_ascii=False) + "\n"

    def write_text_body(self, path: Path, text: str) -> Callable[[JobContext], JobResult]:
        """
            Body of an export job that writes a text to a new file (JSON too large to copy, ui/06 section 8.9).

            Parameters
            ----------
            path : Path
                Destination (refused when it exists, like `--export`).
            text : str
                Content.

            Returns
            ----------
            Callable[[JobContext], JobResult]
                The body; its result is a FileOutcome.
        """
        def body(context: JobContext) -> JobResult:
            from sources.configs.custom_rules import require_new
            from sources.outputs.report import write_atomically

            require_new(path)
            write_atomically(path, text)
            return JobResult(result=FileOutcome(path, message=f"Saved {path}"))
        return body

    # ------------------------------------------------------------------ custom rules

    def skeleton(self, category: str, name: str, language: str | None = None) -> str:
        """
            Text `rule --create` writes (preview of the New modal; a template render, in memory).

            Parameters
            ----------
            category : str
                Category.
            name : str
                Name.
            language : str | None
                `--language` (None: not set, a C rule).

            Returns
            ----------
            str
                The skeleton.
        """
        from sources.rules.template import render_rule_skeleton

        return render_rule_skeleton(category or "category", name or "name", language)

    def languages(self) -> tuple[str, ...]:
        """
            Languages a new custom rule can be written for (`rule --create --language`).

            Returns
            ----------
            tuple[str, ...]
                The language names, in registration order.
        """
        from sources.languages.registry import VANILLA_LANGUAGES

        return VANILLA_LANGUAGES.languages

    def check_new_name(self, model: RulesModel, category: str, name: str) -> str | None:
        """
            Error of the category and name of a new custom rule (`rule --create` validation, plus an existing file).

            Parameters
            ----------
            model : RulesModel
                The model.
            category : str
                Category.
            name : str
                Name.

            Returns
            ----------
            str | None
                The reason, None when valid.
        """
        from sources.configs.custom_rules import check_new_name, custom_file
        from sources.errors.base import JccsError, error_message

        try:
            check_new_name(category, name)
        except JccsError as error:
            return error_message(error) + (f" {error.hint}" if error.hint else "")
        if custom_file(model.rules_directory, category, name).exists():
            return f"{project_path(model, custom_file(model.rules_directory, category, name))} already exists."
        return None

    def create_body(self, model: RulesModel, category: str, name: str, language: str | None = None) -> Callable[[JobContext], JobResult]:
        """
            Body of `rule --create <category> <name> [--language <language>]`.

            Parameters
            ----------
            model : RulesModel
                The model.
            category : str
                Category.
            name : str
                Name.
            language : str | None
                `--language` (None: not set, a C rule).

            Returns
            ----------
            Callable[[JobContext], JobResult]
                The body; its result is a FileOutcome.
        """
        def body(context: JobContext) -> JobResult:
            from sources.configs.custom_rules import create_rule

            path: Path = create_rule(model.rules_directory, category, name, language)
            context.services.stdout.write(f"{path}\n")
            return JobResult(result=FileOutcome(path, message=f"Created {project_path(model, path)}"))
        return body

    def duplicate_target(self, model: RulesModel, rule_id: str) -> tuple[str, str, str | None]:
        """
            What `rule --duplicate <id>` gives (SET-14): the qualified ID and code of the copy, and why it cannot be
            made (the rule is custom, or the file exists).

            Parameters
            ----------
            model : RulesModel
                The model.
            rule_id : str
                Rule copied.

            Returns
            ----------
            tuple[str, str, str | None]
                (`project:<category>/<name>`, `PRJ-<code>` or the ID when the rule has no code, refusal or None).
        """
        from sources.configs.custom_rules import custom_file
        from sources.constants import DEFAULT_CUSTOM_PREFIX, PROJECT_PACKAGE

        view: RuleView | None = model.rules.get(rule_id)
        if view is None:
            return rule_id, rule_id, f"Unknown rule '{rule_id}'."
        target_id: str = f"{PROJECT_PACKAGE}:{view.category}/{view.name}"
        prefix: str = getattr(model.config, "custom_prefix", DEFAULT_CUSTOM_PREFIX)
        code: str = f"{prefix}{view.code}" if view.code != view.rule_id else target_id
        if view.origin == "custom":
            return target_id, code, f"{rule_id} is already a custom rule of the project."
        target: Path = custom_file(model.rules_directory, view.category, view.name)
        if target.exists():
            return target_id, code, f"{project_path(model, target)} already exists: {target_id} is already in the project."
        return target_id, code, None

    def duplicate_body(self, model: RulesModel, rule_id: str) -> Callable[[JobContext], JobResult]:
        """
            Body of `rule --duplicate <id>`: the copy is `project:<category>/<name>`, its code `PRJ-<code>`, the
            original code its alias (SET-14).

            Parameters
            ----------
            model : RulesModel
                The model.
            rule_id : str
                Rule copied.

            Returns
            ----------
            Callable[[JobContext], JobResult]
                The body; its result is a FileOutcome.
        """
        target_id, code, _ = self.duplicate_target(model, rule_id)
        prefix: str = getattr(model.config, "custom_prefix", "PRJ-")

        def body(context: JobContext) -> JobResult:
            from sources.configs.custom_rules import duplicate_rule

            path: Path = duplicate_rule(model.rules_directory, lambda: model.catalog, rule_id, prefix)
            context.services.stdout.write(f"{path}\n")
            return JobResult(result=FileOutcome(path, message=f"Duplicated {rule_id} as {target_id} ({code})"))
        return body

    def delete_body(self, model: RulesModel, rule_id: str) -> Callable[[JobContext], JobResult]:
        """
            Body of `rule --delete <id>`: the file, then its sections of the configuration (fixtures kept).

            Parameters
            ----------
            model : RulesModel
                The model.
            rule_id : str
                The rule.

            Returns
            ----------
            Callable[[JobContext], JobResult]
                The body; its result is a FileOutcome.
        """
        def body(context: JobContext) -> JobResult:
            from sources.configs import rule_settings
            from sources.configs.custom_rules import delete_rule
            from sources.configs.editor import edit_config_file

            kept: tuple[str, ...] = self.fixtures_of(model, rule_id)
            rule: Any = model.catalog.rules[rule_id]
            path: Path = delete_rule(model.rules_directory, model.catalog, rule_id)
            if model.config_path.is_file() and rule_settings.rule_sections(model.config, rule.selectors):
                edit_config_file(model.config_path, lambda editor: rule_settings.reset_rule(editor, model.config, rule.selectors))
            context.services.stdout.write(f"deleted {path}\n")
            return JobResult(result=FileOutcome(path, message=f"Deleted {rule_id}", kept=kept))
        return body

    def fixtures_of(self, model: RulesModel, rule_id: str) -> tuple[str, ...]:
        """
            Fixture files a custom rule file references (kept by a delete).

            Parameters
            ----------
            model : RulesModel
                The model.
            rule_id : str
                The rule.

            Returns
            ----------
            tuple[str, ...]
                Relative paths.
        """
        from sources.configs.custom_rules import fixture_paths
        from sources.errors.base import JccsError

        item: CustomFile | None = next((file for file in model.custom_files if file.rule_id == rule_id), None)
        if item is None:
            return ()
        try:
            return tuple(fixture_paths(item.text, str(item.path)))
        except JccsError:
            return ()

    def reset_preview(self, model: RulesModel, rule_id: str) -> tuple[list[str], list[str]]:
        """
            Diffs of `rule --reset`: the custom rule file against the template, and the configuration without the
            sections of the rule (in memory).

            Parameters
            ----------
            model : RulesModel
                The model.
            rule_id : str
                The rule.

            Returns
            ----------
            tuple[list[str], list[str]]
                (file diff, configuration diff); empty lists when nothing changes.
        """
        from sources.configs import rule_settings
        from sources.configs.editor import IniEditor
        from sources.rules.template import render_rule_skeleton

        view: RuleView | None = model.rules.get(rule_id)
        selectors: tuple[str, ...] = (rule_id, *(view.aliases if view is not None else ()))
        file_diff: list[str] = []
        item: CustomFile | None = next((file for file in model.custom_files if file.rule_id == rule_id), None)
        if item is not None:
            language: str | None = view.language if view is not None and view.language != "c" else None
            file_diff = unified_diff(item.text, render_rule_skeleton(item.category, item.name, language), project_path(model, item.path))
        editor: IniEditor = IniEditor(model.config_text)
        rule_settings.reset_rule(editor, model.config, selectors)
        config_diff: list[str] = unified_diff(model.config_text, editor.text(), model.config_label) if model.config_exists else []
        return file_diff, config_diff

    def reset_body(self, model: RulesModel, rule_id: str) -> Callable[[JobContext], JobResult]:
        """
            Body of `rule --reset <id>`.

            Parameters
            ----------
            model : RulesModel
                The model.
            rule_id : str
                The rule.

            Returns
            ----------
            Callable[[JobContext], JobResult]
                The body; its result is a FileOutcome.
        """
        def body(context: JobContext) -> JobResult:
            from sources.configs import custom_rules, rule_settings
            from sources.configs.editor import edit_config_file

            rule: Any = custom_rules.find_rule(model.catalog, rule_id)
            selectors: tuple[str, ...] = custom_rules.reset_selectors(rule)
            target: Path | None = custom_rules.reset_rule_file(model.rules_directory, rule)
            if model.config_path.is_file() and rule_settings.rule_sections(model.config, selectors):
                edit_config_file(model.config_path, lambda editor: rule_settings.reset_rule(editor, model.config, selectors))
            context.services.stdout.write(f"reset {rule_id}" + (f" ({target} re-rendered)" if target is not None else "") + "\n")
            return JobResult(result=FileOutcome(target, message=f"Reset {rule_id}"))
        return body

    def export_body(self, model: RulesModel, rule_id: str, target: Path) -> Callable[[JobContext], JobResult]:
        """
            Body of `rule --export <id> <path>`.

            Parameters
            ----------
            model : RulesModel
                The model.
            rule_id : str
                The rule.
            target : Path
                Destination (refused when it exists, UIR-12).

            Returns
            ----------
            Callable[[JobContext], JobResult]
                The body; its result is a FileOutcome.
        """
        def body(context: JobContext) -> JobResult:
            from sources.configs.custom_rules import export_rule

            configured: dict[str, str] = dict(model.rules[rule_id].configured) if rule_id in model.rules else {}
            path: Path = export_rule(model.catalog, rule_id, configured, model.config_path, target)
            context.services.stdout.write(f"{path}\n")
            return JobResult(result=FileOutcome(path, message=f"Exported {rule_id} to {path}"))
        return body

    def _validation(self, result: Any) -> Validation:
        """
            Screen form of a RuleValidation.

            Parameters
            ----------
            result : Any
                RuleValidation.

            Returns
            ----------
            Validation
                The result.
        """
        import json

        id_matches: bool = not any("must be named" in str(problem["message"]) for problem in result.problems)
        return Validation(result.path, result.loads, tuple((problem["line"], str(problem["message"]), problem["hint"]) for problem in result.problems),
                          result.examples_run, result.examples_total, result.examples_passed, json.dumps(result.payload(), indent=2), id_matches,
                          tuple((str(note["message"]), note["hint"]) for note in result.notes))

    def validate_text_body(self, text: str, path: Path, examples: bool) -> Callable[[JobContext], JobResult]:
        """
            Body of the live validation of a buffer (`rule --validate` on unsaved text, ui/06 section 8.5).

            Parameters
            ----------
            text : str
                Buffer.
            path : Path
                File of the buffer.
            examples : bool
                Whether the examples run once the rule loads.

            Returns
            ----------
            Callable[[JobContext], JobResult]
                The body; its result is a Validation.
        """
        def body(context: JobContext) -> JobResult:
            from sources.rules.validation import validate_rule_text

            context.progress("validate")
            return JobResult(result=self._validation(validate_rule_text(text, path, examples=examples)))
        return body

    def validate_file_body(self, path: Path) -> Callable[[JobContext], JobResult]:
        """
            Body of `rule --validate <path>` (`Validate a file...`).

            Parameters
            ----------
            path : Path
                The file.

            Returns
            ----------
            Callable[[JobContext], JobResult]
                The body; its result is a Validation.
        """
        def body(context: JobContext) -> JobResult:
            from sources.enums import ExitCode
            from sources.rules.validation import validate_rule_file

            validation: Validation = self._validation(validate_rule_file(path))
            for line in [*(validation.lines() or ["valid"]), *validation.note_lines()]:
                context.services.stdout.write(f"{path}: {line}\n")
            return JobResult(ExitCode.OK if validation.valid else ExitCode.CONFIG, validation)
        return body

    def save_rule_file_body(self, model: RulesModel, path: Path, text: str, expected_digest: str | None) -> Callable[[JobContext], JobResult]:
        """
            Body of a custom rule file save: refuses a file that does not load, an ID that does not match the file
            name and a built-in file; a file changed on disk since it was read is a conflict (nothing written).

            Parameters
            ----------
            model : RulesModel
                The model.
            path : Path
                The file.
            text : str
                Buffer.
            expected_digest : str | None
                SHA-256 of the file when it was read (None: a new file, which must not exist).

            Returns
            ----------
            Callable[[JobContext], JobResult]
                The body; its result is a FileOutcome.
        """
        def body(context: JobContext) -> JobResult:
            from sources.configs.editor import text_digest
            from sources.constants import BUILTIN_RULES_DIRECTORY
            from sources.errors.config import RuleDefinitionError
            from sources.errors.environment import ProjectEnvironmentError
            from sources.outputs.report import write_atomically
            from sources.rules.validation import validate_rule_text

            if BUILTIN_RULES_DIRECTORY in path.resolve().parents:
                raise ProjectEnvironmentError("Built-in rule files are read-only.", "Duplicate the rule with D to change a copy.")
            result: Any = validate_rule_text(text, path, examples=False)
            if not result.loads:
                problem: dict[str, Any] = result.problems[0]
                raise RuleDefinitionError(f"Cannot save: {problem['message']}", problem["hint"], path=str(path), line=problem["line"])
            if any("must be named" in str(problem["message"]) for problem in result.problems):
                raise RuleDefinitionError(f"The id must stay {path.parent.name}/{path.stem}; use D to copy under a new name.", path=str(path))
            on_disk: str | None = None
            if path.exists():
                try:
                    on_disk = path.read_text(encoding="utf-8")
                except (OSError, UnicodeDecodeError) as error:
                    raise ProjectEnvironmentError(f"Cannot read '{path}': {error}.") from None
            if (expected_digest is None and on_disk is not None) or (expected_digest is not None and (on_disk is None or text_digest(on_disk) != expected_digest)):
                return JobResult(result=FileOutcome(None, conflict=True, message=on_disk or ""))
            write_atomically(path, text)
            context.services.stdout.write(f"wrote {path}\n")
            return JobResult(result=FileOutcome(path, message=f"Saved {project_path(model, path)}"))
        return body

    def read_file_body(self, path: Path) -> Callable[[JobContext], JobResult]:
        """
            Body of a read-only view of a rule file (built-in rules, Detail `o`).

            Parameters
            ----------
            path : Path
                The file.

            Returns
            ----------
            Callable[[JobContext], JobResult]
                The body; its result is the text.
        """
        def body(context: JobContext) -> JobResult:
            return JobResult(result=path.read_text(encoding="utf-8"))
        return body

    def import_check_body(self, model: RulesModel, source: Path) -> Callable[[JobContext], JobResult]:
        """
            Body of the checks of an import (`rule --import` then `--validate`, ui/06 section 8.8), nothing written.

            Parameters
            ----------
            model : RulesModel
                The model.
            source : Path
                The file picked.

            Returns
            ----------
            Callable[[JobContext], JobResult]
                The body; its result is an ImportCheck.
        """
        def body(context: JobContext) -> JobResult:
            return JobResult(result=self.check_import(model, source))
        return body

    def check_import(self, model: RulesModel, source: Path) -> ImportCheck:
        """
            What an import would do.

            Parameters
            ----------
            model : RulesModel
                The model.
            source : Path
                The file.

            Returns
            ----------
            ImportCheck
                The checks.
        """
        from sources.configs import custom_rules
        from sources.errors.base import JccsError, error_message
        from sources.rules.catalog import RuleCatalog
        from sources.rules.validation import validate_rule_text

        try:
            text: str = source.read_text(encoding="utf-8")
        except (OSError, UnicodeDecodeError) as error:
            return ImportCheck(source, "", "", "", None, None, (), f"Cannot read '{source}': {error}.", False)
        try:
            category, name = custom_rules.rule_id_of(text, str(source))
        except JccsError as error:
            return ImportCheck(source, text, "", "", None, None, (), error_message(error), False)
        from sources.constants import PROJECT_PACKAGE

        rule_id: str = f"{PROJECT_PACKAGE}:{category}/{name}"
        target: Path = custom_rules.custom_file(model.rules_directory, category, name)
        fixtures: list[tuple[str, bool]] = []
        try:
            fixtures = [(fixture, (source.parent / fixture).is_file()) for fixture in custom_rules.fixture_paths(text, str(source))]
        except JccsError:
            fixtures = []
        refusal: str | None = None
        validation: Validation = self._validation(validate_rule_text(text, source.parent.parent / category / f"{name}.ini", examples=True))
        if refusal is None and not validation.loads:
            refusal = "The file does not load: " + "; ".join(validation.lines())
        if refusal is None and any(not found for _, found in fixtures):
            refusal = "Missing fixture: " + ", ".join(fixture for fixture, found in fixtures if not found)
        exists: bool = target.exists()
        title: str = ""
        if refusal is None:
            from sources.rules.loader import load_rule_text

            imported: Any = load_rule_text(text, category, name, base_directory=source.parent.parent)
            title = imported.title
            others: list[Any] = [rule for rule in model.catalog.rules.values() if rule.id != rule_id]
            try:
                RuleCatalog([*others, imported], model.catalog.rulesets, custom_prefix=getattr(model.config, "custom_prefix", "PRJ-"))
            except JccsError as error:
                refusal = error_message(error)
        return ImportCheck(source, text, rule_id, title, target, validation, tuple(fixtures), refusal, exists)

    def import_body(self, model: RulesModel, check: ImportCheck, mode: str, new_name: str = "") -> Callable[[JobContext], JobResult]:
        """
            Body of an import: `import` (`rule --import <path>`), `as` (Import as: ID rewritten under a new name) or
            `replace` (the existing custom file is replaced, settings kept); the last two have no command (UIR-11).

            Parameters
            ----------
            model : RulesModel
                The model.
            check : ImportCheck
                The checks done.
            mode : str
                `import`, `as` or `replace`.
            new_name : str
                New name for `as`.

            Returns
            ----------
            Callable[[JobContext], JobResult]
                The body; its result is a FileOutcome.
        """
        def body(context: JobContext) -> JobResult:
            from sources.configs import custom_rules
            from sources.configs.editor import IniEditor
            from sources.rules.loader import load_rule_text

            if mode == "import":
                path: Path = custom_rules.import_rule(model.rules_directory, lambda: model.catalog, check.source, getattr(model.config, "custom_prefix", "PRJ-"))
            else:
                category, _, name = check.rule_id.partition(":")[2].partition("/")
                text: str = check.text
                if mode == "as":
                    custom_rules.check_new_name(category, new_name)
                    editor: IniEditor = IniEditor(text)
                    editor.set("rule", "id", f"{category}/{new_name}")
                    text = editor.text()
                    name = new_name
                    load_rule_text(text, category, name, base_directory=check.source.parent.parent)
                    path = custom_rules.custom_file(model.rules_directory, category, name)
                    custom_rules.require_new(path)
                else:
                    path = custom_rules.custom_file(model.rules_directory, category, name)
                custom_rules.install_rule(text, check.source.parent, path)
            context.services.stdout.write(f"{path}\n")
            return JobResult(result=FileOutcome(path, message=f"Imported {project_path(model, path)}"))
        return body

    def rule_file_vocabulary(self) -> dict[str, tuple[str, ...]]:
        """
            Words of the rule file dialect for the highlighter and the completion of the Custom editor (ui/06 8.4):
            keys of each section kind, section names, enum values, primitive names.

            Returns
            ----------
            dict[str, tuple[str, ...]]
                Keys `sections`, `rule`, `epitech`, `argument`, `check`, `example`, `example_file`, `severity`,
                `detection`, `status`, `kind`, `fix`, `type`.
        """
        from sources.enums import ArgumentType, Detection, FixApplicability, RuleStatus, SeverityLevel
        from sources.rules import loader
        from sources.rules.primitives.registry import PRIMITIVES

        return {
            "sections": ("rule", "epitech", "argument:", "check:", "example:"),
            "rule": tuple(sorted(loader.RULE_KEYS)),
            "epitech": tuple(sorted(loader.EPITECH_KEYS)),
            "argument": tuple(sorted(loader.ARGUMENT_KEYS)),
            "check": tuple(sorted(loader.CHECK_GENERIC_KEYS | {loader.WHERE_PREFIX + key for key in loader.WHERE_KEYS})),
            "example": tuple(sorted(loader.EXAMPLE_KEYS)),
            "example_file": tuple(sorted(loader.EXAMPLE_FILE_KEYS)),
            "severity": tuple(level.value for level in SeverityLevel),
            "detection": tuple(item.value for item in Detection),
            "status": tuple(item.value for item in RuleStatus),
            "kind": tuple(sorted(PRIMITIVES)),
            "fix": tuple(item.value for item in FixApplicability),
            "type": tuple(item.value for item in ArgumentType),
        }

    def key_help(self) -> dict[str, str]:
        """
            Comment of each key of the rule template (`sources/rules/template.py:RULE_SKELETON`), for the hover help.

            Returns
            ----------
            dict[str, str]
                Comment by key.
        """
        from sources.rules.template import RULE_SKELETON

        help_text: dict[str, str] = {}
        comments: list[str] = []
        for line in RULE_SKELETON.splitlines():
            stripped: str = line.strip()
            if stripped.startswith("#"):
                comments.append(stripped.lstrip("#").strip())
            elif "=" in stripped and not stripped.startswith("["):
                key: str = stripped.split("=", 1)[0].strip()
                if comments and key not in help_text:
                    help_text[key] = " ".join(comments)
                comments = []
            else:
                comments = []
        return help_text

    # ------------------------------------------------------------------ explain

    def explain_body(self, query: str, root: Path | None, config_file: Path | None, mode: str) -> Callable[[JobContext], JobResult]:
        """
            Body of `jccs explain <code> [-c <path>] -r <root>` with an example mode (ui/06 section 10).

            Parameters
            ----------
            query : str
                The identifier.
            root : Path | None
                Project root, None for the built-in values.
            config_file : Path | None
                Session `-c` file.
            mode : str
                `first`, `all` or `none`.

            Returns
            ----------
            Callable[[JobContext], JobResult]
                The body; its result is an ExplainResult.
        """
        def body(context: JobContext) -> JobResult:
            return JobResult(result=self.explain(query, root, config_file, mode))
        return body

    def explain(self, query: str, root: Path | None, config_file: Path | None, mode: str) -> ExplainResult:
        """
            Explanations of an identifier, as `jccs explain` prints them (text without styling, JSON).

            Parameters
            ----------
            query : str
                The identifier.
            root : Path | None
                Project root, None for the built-in values.
            config_file : Path | None
                Session `-c` file.
            mode : str
                `first`, `all` or `none`.

            Returns
            ----------
            ExplainResult
                The result.
        """
        from sources.constants import EXPLAIN_WRAP_WIDTH
        from sources.enums import ExampleMode
        from sources.errors.base import JccsError, error_message
        from sources.explain.build import ExplainContext, build_explanations, explain_context
        from sources.explain.render import render_json, render_text
        from sources.explain.resolve import resolve_identifier
        from sources.outputs.terminal.style import Style
        from sources.rules.catalog import RuleCatalog

        warnings: list[str] = []

        def warn(error: JccsError) -> None:
            warnings.append(str(error.args[0]).split("\n", 1)[0].rstrip(".") + "; showing built-in values.")
        context: ExplainContext
        if root is None:
            from sources.explain.build import ExplainContext as Context

            context = Context(RuleCatalog.load(), None, None)
        else:
            context = explain_context(root, config_file, warn)
        try:
            resolution: Any = resolve_identifier(context.catalog, query)
        except JccsError as error:
            hint: str | None = error.hint
            suggestions: tuple[str, ...] = ()
            if hint and "'" in hint:
                suggestions = tuple(part for index, part in enumerate(hint.split("'")) if index % 2 == 1)
            return ExplainResult(query, "", "", (), context.view is None, warnings[0] if warnings else None, error_message(error), hint, suggestions)
        example_mode: ExampleMode = ExampleMode(mode)
        explanations: tuple[Any, ...] = build_explanations(context.catalog, resolution, context.view, example_mode)
        text: str = render_text(explanations, example_mode, Style(False), EXPLAIN_WRAP_WIDTH)
        payload: str = render_json(query, resolution.matched_by, context.project, explanations)
        entries: tuple[dict[str, Any], ...] = tuple(
            {"code": item.code, "rule_id": item.rule_id, "kind": str(item.kind), "doc": item.doc, "source": item.source,
             "builtin": item.builtin, "selected_check": item.selected_check, "internal": item.rule_id is None, "title": item.title}
            for item in explanations
        )
        return ExplainResult(query, text, payload, entries, context.view is None, warnings[0] if warnings else None)

    def explain_candidates(self, model: RulesModel | None) -> list[str]:
        """
            Identifiers `explain` knows (completion of the code prompt).

            Parameters
            ----------
            model : RulesModel | None
                The model (custom rules), None for the built-in rules.

            Returns
            ----------
            list[str]
                The identifiers.
        """
        from sources.explain.resolve import explain_candidates
        from sources.rules.catalog import RuleCatalog

        return explain_candidates(model.catalog if model is not None and model.catalog is not None else RuleCatalog.load())

    def explain_argv(self, query: str, root: Path | None, config_file: Path | None, mode: str, as_json: bool = False) -> tuple[str, ...]:
        """
            Command line of an explain job.

            Parameters
            ----------
            query : str
                The identifier.
            root : Path | None
                Project root.
            config_file : Path | None
                Session `-c` file.
            mode : str
                `first`, `all` or `none`.
            as_json : bool
                Whether `--json` is added.

            Returns
            ----------
            tuple[str, ...]
                The arguments.
        """
        argv: list[str] = ["explain", query]
        if root is not None:
            argv += ["-r", str(root)]
        if config_file is not None:
            argv += ["-c", str(config_file)]
        if mode == "all":
            argv.append("--examples")
        elif mode == "none":
            argv.append("--no-examples")
        if as_json:
            argv.append("--json")
        return tuple(argv)


def replace_error(item: CustomFile, message: str) -> CustomFile:
    """
        A custom file marked invalid with a catalogue message (selector clash).

        Parameters
        ----------
        item : CustomFile
            The file.
        message : str
            The message.

        Returns
        ----------
        CustomFile
            The file with its error.
    """
    return CustomFile(item.path, item.category, item.name, item.text, item.digest, item.error or message)


def project_path(model: RulesModel, path: Path) -> str:
    """
        Project-relative form of a path (`.JCCS/rules/my_rules/no_todo.ini`).

        Parameters
        ----------
        model : RulesModel
            The model.
        path : Path
            The path.

        Returns
        ----------
        str
            The text.
    """
    try:
        return path.relative_to(model.root).as_posix()
    except ValueError:
        return str(path)


def _number(value: float) -> str:
    """
        A bound without a useless `.0`.

        Parameters
        ----------
        value : float
            The bound.

        Returns
        ----------
        str
            The text.
    """
    return str(int(value)) if float(value).is_integer() else str(value)
