import difflib
import hashlib
import os
import re
import tempfile
import time
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any

from sources.configs.cleanup import (
    ProjectBackup,
    backup_keys_to_remove,
    backup_project,
    clean_generated,
    count_backups,
    find_backup,
    generated_entries,
    remove_backups,
    remove_project_directory,
    restore_project,
)
from sources.configs.editor import IniEditor
from sources.configs.preset import PresetListing, available_presets, global_presets_directory, load_preset_file
from sources.configs.project import (
    default_text,
    ensure_project_directory,
    find_project_root,
    load_config_text,
    load_global_config,
    project_paths,
    render_config_template,
    resolve_config_argument,
)
from sources.constants import (
    ADDON_SECTION_PREFIX,
    ALL_BACKUPS,
    BACKUP_ORIGIN_FILE_NAME,
    CHECK_SETTING_KEYS,
    CONFIG_ABSENT,
    CONFIG_EDITED,
    CONFIG_FILE_NAME,
    CONFIG_SCOPE_GLOBAL,
    CONFIG_SECTION_SCHEMAS,
    CONFIG_UNTOUCHED,
    DEFAULT_PRESET,
    DISK_DELETED,
    DISK_SAME,
    DISK_UNREADABLE,
    FILES_NONE,
    FILES_SECTION,
    FIXED_SECTIONS,
    GLOBAL_CONFIG_FILE_NAME,
    GLOBAL_PRESETS_DIRECTORY_NAME,
    GLOBAL_SECTIONS,
    JCCS_KEYS,
    JOURNAL_DIRECTORY,
    LOG_DIRECTORY_NAME,
    NO_PRESET,
    OPEN_ERROR,
    OPEN_NESTED,
    OPEN_NOT_SET_UP,
    OVERRIDE_KEYS,
    OVERRIDE_SECTION_PREFIX,
    PRE_COMMIT_FILE,
    PRESET_EXTENDS_DEPTH,
    PRESET_FILE_SUFFIX,
    PRESET_NAME_PATTERN,
    PROJECT_BACKUP_RETENTION,
    PROJECT_BACKUPS_DIRECTORY_NAME,
    PROJECT_CONFIG_VERSION,
    PROJECT_DIRECTORY_NAME,
    RULE_SECTION_PREFIX,
    RULE_SETTING_KEYS,
    SECTION_HEADER_PATTERN,
)
from sources.enums import ArgumentType, ExitCode, HookKind, InitAction, PresetSource
from sources.errors.base import JccsError, error_message
from sources.errors.environment import ProjectEnvironmentError
from sources.errors.usage import ValueConversionError
from sources.insights.snapshot import delete_snapshots
from sources.insights.store import HistoryStore, HistoryStoreError, ProjectEntry, global_directory, private_creation, project_id
from sources.rules.arguments import ArgumentSpec
from sources.services import Services
from sources.setup.actions import Action, target_width, write_atomic
from sources.setup.project_init import (
    InitAnswers,
    InitInspection,
    InitPlan,
    StepPreview,
    apply_init,
    inspect_init,
    load_rules,
    plan_answers,
)
from sources.ui.backend.core import CoreBackend
from sources.ui.jobs import JobContext, JobResult
from sources.utils.globs import match_glob


# Names the project screens use from the setup code (screens import only this module, plan 17 section 3.1).
SETUP_NAMES: tuple[object, ...] = (CONFIG_ABSENT, CONFIG_EDITED, CONFIG_UNTOUCHED, StepPreview, HookKind, InitAction, target_width)

# Full runs drawn in the Trend column of Projects.
TREND_RUNS: int = 12

# Attempts to read a history store locked by a running check, over about one second (ui/08 section 2.7).
STORE_ATTEMPTS: int = 3

# Seconds between two attempts.
STORE_RETRY_DELAY: float = 0.33

# Text of the source column of Projects.
SOURCE_STORE: str = "store"
SOURCE_RECENT: str = "recent"
SOURCE_BOTH: str = "store+recent"

# Kinds of the decision of section 2.5 (UIP-02).
OPEN_PROJECT: str = "open"

# Scopes of a configuration draft.
SCOPE_PROJECT: str = "project"
SCOPE_CONFIG_ARGUMENT: str = "-c"

# Origins of a field (ui/08 section 4.5).
ORIGIN_DEFAULT: str = "default"
ORIGIN_PENDING: str = "pending"
ORIGIN_INVALID: str = "invalid"

# Message of a verdict key typed in the global file (CFG-14).
PROJECT_ONLY_MESSAGE: str = "Project-only key: {key} changes the verdict and is read from the project file only (CFG-14)"

# Description of the generated entries of `.JCCS` (ui/08 section 7.1).
GENERATED_DESCRIPTIONS: dict[str, str] = {
    "cache": "result cache, rebuilt by the next check",
    LOG_DIRECTORY_NAME: "run logs",
    JOURNAL_DIRECTORY: "backups of --fix runs: check --rollback cannot undo them once removed",
    "status": "last result, read by the shell prompt",
}

# Rows of Paths read from the global directory (ui/08 section 8).
GLOBAL_PATH_ROWS: tuple[tuple[str, str], ...] = (
    ("global_directory", ""), ("global_config", GLOBAL_CONFIG_FILE_NAME), ("presets", GLOBAL_PRESETS_DIRECTORY_NAME),
    ("backups", PROJECT_BACKUPS_DIRECTORY_NAME), ("global_logs", "logs"),
)

# Prefix of a key line (`key =` or `key:`), for line numbers; a `[files]` key is a glob (`src/**/*.inc`, POLISH-13).
KEY_LINE: re.Pattern[str] = re.compile(r"([A-Za-z0-9_.+*?/!{},~@%-]+)[ \t]*[=:]")


# ====================================================================== projects


@dataclass(frozen=True, slots=True)
class ProjectRow:
    """
        One row of the Projects tab (ui/08 section 2.2).
        (dataclass)

        Attributes
        ----------
        root : Path
            Project root.
        name : str
            Last path component.
        last_run : float | None
            Wall-clock time of the last recorded run, None for a recent-only row.
        result : str | None
            `PASSED` or `FAILED` of the last full run.
        counted : int | None
            Counted findings of that run.
        score : int | None
            Score of that run.
        grade : str | None
            Grade of that run.
        runs : int
            Recorded runs.
        trend : tuple[int, ...]
            Counted findings of the last full runs, oldest first.
        source : str
            `store`, `recent` or `store+recent`.
        missing : bool
            Whether the root no longer exists.
        opened : float | None
            Last opening time in the UI.
        first_seen : float | None
            First recorded run.
    """

    root: Path
    name: str
    last_run: float | None = None
    result: str | None = None
    counted: int | None = None
    score: int | None = None
    grade: str | None = None
    runs: int = 0
    trend: tuple[int, ...] = ()
    source: str = SOURCE_RECENT
    missing: bool = False
    opened: float | None = None
    first_seen: float | None = None

    @property
    def in_store(self) -> bool:
        """
            Whether the history store knows the project.

            Returns
            ----------
            bool
                True for `store` and `store+recent` rows.
        """
        return self.source != SOURCE_RECENT


@dataclass(frozen=True, slots=True)
class ProjectListing:
    """
        Rows of the Projects tab and the problem of the store.
        (dataclass)

        Attributes
        ----------
        rows : tuple[ProjectRow, ...]
            Rows, last run first.
        problem : str | None
            Why the store rows are missing (banner), None when read.
        busy : bool
            Whether the store stayed locked (banner with Retry).
    """

    rows: tuple[ProjectRow, ...]
    problem: str | None = None
    busy: bool = False


@dataclass(frozen=True, slots=True)
class OpenDecision:
    """
        What opening a directory does (ui/08 section 2.5, UIP-02).
        (dataclass)

        Attributes
        ----------
        kind : str
            OPEN_PROJECT, OPEN_NOT_SET_UP, OPEN_NESTED or OPEN_ERROR.
        root : Path
            Root used.
        parent : Path | None
            Project holding the directory (OPEN_NESTED).
        message : str
            Error message (OPEN_ERROR).
    """

    kind: str
    root: Path
    parent: Path | None = None
    message: str = ""


def _epoch(text: str | None) -> float | None:
    """
        Seconds since the epoch of an ISO 8601 time of the store.

        Parameters
        ----------
        text : str | None
            The time.

        Returns
        ----------
        float | None
            The seconds, None when absent or invalid.
    """
    if not text:
        return None
    try:
        return datetime.fromisoformat(text.replace("Z", "+00:00")).timestamp()
    except ValueError:
        return None


# ====================================================================== configuration


@dataclass(frozen=True, slots=True)
class FieldInfo:
    """
        One key of a section in the configuration editor (ui/08 sections 4.4 and 4.5).
        (dataclass)

        Attributes
        ----------
        section : str
            Section name.
        key : str
            Key.
        spec : ArgumentSpec | None
            Type of the value, None for a key the editor does not know (raw text).
        raw : str | None
            Value written in the draft, None when the key is absent or empty (not set).
        line : int | None
            Line of the key in the draft.
        default : str
            Effective value when not set (built-in default or global value).
        origin : str
            `project :<line>`, `-c :<line>`, `global :<line>`, `default`, `pending` or `invalid`.
        error : str
            Message of an invalid value ("" when valid).
        read_only : bool
            Whether the field cannot be edited (version, schema 1 sections).
        note : str
            Extra text shown with the description.
    """

    section: str
    key: str
    spec: ArgumentSpec | None
    raw: str | None
    line: int | None
    default: str
    origin: str
    error: str = ""
    read_only: bool = False
    note: str = ""

    @property
    def description(self) -> str:
        """
            Generic comment of the key (the text of `render_config_template`).

            Returns
            ----------
            str
                The description.
        """
        return self.spec.description if self.spec is not None else "Key the editor does not know: edited as text."

    @property
    def shown(self) -> str:
        """
            Value shown in the table: the value, else the effective one.

            Returns
            ----------
            str
                The text.
        """
        if self.raw is not None:
            return self.raw.replace("\n", ", ")
        return self.default or "not set"


@dataclass(frozen=True, slots=True)
class Problem:
    """
        One problem of a validation (ui/08 section 4.6).
        (dataclass)

        Attributes
        ----------
        message : str
            Text, as the command line prints it.
        line : int | None
            Line of the draft, None when unknown.
        section : str | None
            Section of that line.
    """

    message: str
    line: int | None = None
    section: str | None = None


@dataclass(frozen=True, slots=True)
class Validation:
    """
        Result of a validation job, tagged with the draft generation it checked (UI-05: stale results are dropped).
        (dataclass)

        Attributes
        ----------
        path : Path
            File of the draft.
        generation : int
            Draft generation validated.
        problems : tuple[Problem, ...]
            Problems (empty when valid).
        finished : float
            Wall-clock time of the validation.
    """

    path: Path
    generation: int
    problems: tuple[Problem, ...]
    finished: float


@dataclass(frozen=True, slots=True)
class SaveResult:
    """
        Result of a configuration save job.
        (dataclass)

        Attributes
        ----------
        path : Path
            File written.
        text : str
            Text on disk after the job.
        conflict : bool
            Whether the file changed on disk since the draft started (nothing written, E107).
        message : str
            Toast text, or the error.
    """

    path: Path
    text: str
    conflict: bool = False
    message: str = ""


def text_hash(text: str | None) -> str:
    """
        SHA-256 of a text, "" for an absent file.

        Parameters
        ----------
        text : str | None
            The text.

        Returns
        ----------
        str
            The digest.
    """
    return hashlib.sha256(text.encode("utf-8")).hexdigest() if text is not None else ""


def read_disk(path: Path) -> tuple[str, str | None]:
    """
        State and text of a file on disk (ui/08 section 4.10).

        Parameters
        ----------
        path : Path
            The file.

        Returns
        ----------
        tuple[str, str | None]
            DISK_SAME (read), DISK_DELETED or DISK_UNREADABLE, and the text when read.
    """
    if not path.exists():
        return DISK_DELETED, None
    try:
        return DISK_SAME, path.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError):
        return DISK_UNREADABLE, None


def section_lines(text: str) -> dict[str, int]:
    """
        Line of each section header of an INI text (first occurrence).

        Parameters
        ----------
        text : str
            The text.

        Returns
        ----------
        dict[str, int]
            1-based line by section name, in text order.
    """
    lines: dict[str, int] = {}
    for number, line in enumerate(text.splitlines(), start=1):
        match: re.Match[str] | None = SECTION_HEADER_PATTERN.fullmatch(line)
        if match is not None:
            lines.setdefault(match.group(1).strip(), number)
    return lines


def key_values(text: str) -> dict[str, dict[str, tuple[str, int]]]:
    """
        Raw value and line of every key of an INI text, as `_ConfigReader.line_of` scans it (continuation lines
        joined with newlines).

        Parameters
        ----------
        text : str
            The text.

        Returns
        ----------
        dict[str, dict[str, tuple[str, int]]]
            (value, line) by key (lower case, except the case-sensitive globs of `[files]`) by section.
    """
    result: dict[str, dict[str, tuple[str, int]]] = {}
    current: str | None = None
    last: tuple[str, str] | None = None
    for number, line in enumerate(text.splitlines(), start=1):
        stripped: str = line.strip()
        header: re.Match[str] | None = SECTION_HEADER_PATTERN.fullmatch(line)
        if header is not None:
            current = header.group(1).strip()
            result.setdefault(current, {})
            last = None
            continue
        if current is None or not stripped or stripped[0] in "#;":
            if not stripped:
                last = None
            continue
        if line[0].isspace() and last is not None:
            value, start = result[last[0]][last[1]]
            result[last[0]][last[1]] = ((value + "\n" + stripped) if value else stripped, start)
            continue
        match: re.Match[str] | None = KEY_LINE.match(stripped)
        if match is None:
            continue
        key: str = match.group(1) if current == FILES_SECTION else match.group(1).lower()
        result[current][key] = (stripped[match.end():].strip(), number)
        last = (current, key)
    return result


def section_kind(section: str) -> str:
    """
        Kind of a section name: a fixed name, `rule` or `override`.

        Parameters
        ----------
        section : str
            The name.

        Returns
        ----------
        str
            The kind.
    """
    if section.startswith(RULE_SECTION_PREFIX):
        return "rule"
    if section.startswith(OVERRIDE_SECTION_PREFIX):
        return "override"
    return section


def check_value(spec: ArgumentSpec, raw: str) -> str:
    """
        Field-level validation (ui/08 section 4.6 level 1): the converter of the spec.

        Parameters
        ----------
        spec : ArgumentSpec
            The type.
        raw : str
            The value as typed.

        Returns
        ----------
        str
            The message, "" when valid.
    """
    if not raw.strip():
        return ""
    try:
        spec.coerce(raw)
    except ValueConversionError as error:
        return f"Invalid value '{raw}': {error.reason}."
    except (JccsError, ValueError) as error:
        return str(error)
    return ""


class ConfigDraft:
    """
        Pending edits of one configuration file for the session (ui/08 section 4.2, UIP-04): the text read when the
        draft started, its hash, the current text, and an undo stack of whole texts. Every edit goes through
        `IniEditor`, so lines it does not touch are kept byte for byte.

        Attributes
        ----------
        path : Path
            The file.
        scope : str
            SCOPE_PROJECT, SCOPE_CONFIG_ARGUMENT or CONFIG_SCOPE_GLOBAL.
        base_text : str | None
            Text read when the draft started, None when the file was absent.
        template : str
            Text the draft starts from when the file is absent.
        text : str
            Current text of the draft.
        changes : list[tuple[str, str]]
            (description, text before) of each pending change, oldest first.
        redo_stack : list[tuple[str, str]]
            Undone changes.
        generation : int
            Incremented on each change (stale validations are dropped).
        problems : tuple[Problem, ...]
            Problems of the last validation.
        validated : float | None
            Wall-clock time of the last validation.
        raw_mode : bool
            Whether the raw editor is shown.
    """

    def __init__(self, path: Path, scope: str, base_text: str | None, template: str = "") -> None:
        """
            Start a draft.

            Parameters
            ----------
            path : Path
                The file.
            scope : str
                Scope of the file.
            base_text : str | None
                Text on disk, None when absent.
            template : str
                Text of an absent file.

            Returns
            ----------
            None
                Nothing.
        """
        self.path: Path = path
        self.scope: str = scope
        self.template: str = template
        self.base_text: str | None = base_text
        self.text: str = base_text if base_text is not None else template
        self.changes: list[tuple[str, str]] = []
        self.redo_stack: list[tuple[str, str]] = []
        self.generation: int = 0
        self.problems: tuple[Problem, ...] = ()
        self.validated: float | None = None
        self.raw_mode: bool = False

    @property
    def base_hash(self) -> str:
        """
            SHA-256 of the base text ("" for an absent file).

            Returns
            ----------
            str
                The digest.
        """
        return text_hash(self.base_text)

    @property
    def start_text(self) -> str:
        """
            Text the draft started from.

            Returns
            ----------
            str
                The base text, or the template of an absent file.
        """
        return self.base_text if self.base_text is not None else self.template

    @property
    def pending(self) -> int:
        """
            Number of unsaved changes (0 when the text is back to its start).

            Returns
            ----------
            int
                The count.
        """
        return len(self.changes) if self.text != self.start_text else 0

    def restart(self, base_text: str | None) -> None:
        """
            Start again from a text read on disk (after a save, a revert or a reload).

            Parameters
            ----------
            base_text : str | None
                Text on disk, None when absent.

            Returns
            ----------
            None
                Nothing.
        """
        self.base_text = base_text
        self.text = base_text if base_text is not None else self.template
        self.changes.clear()
        self.redo_stack.clear()
        self.generation += 1
        self.problems = ()

    def _apply(self, description: str, text: str) -> bool:
        """
            Record a change.

            Parameters
            ----------
            description : str
                What changed.
            text : str
                New text.

            Returns
            ----------
            bool
                Whether the text changed.
        """
        if text == self.text:
            return False
        self.changes.append((description, self.text))
        self.redo_stack.clear()
        self.text = text
        self.generation += 1
        return True

    def edit(self, description: str, change: Callable[[IniEditor], Any]) -> bool:
        """
            Apply a structured change through `IniEditor`.

            Parameters
            ----------
            description : str
                What changed.
            change : Callable[[IniEditor], Any]
                Receives the editor of the current text.

            Returns
            ----------
            bool
                Whether the text changed.
        """
        editor: IniEditor = IniEditor(self.text)
        change(editor)
        return self._apply(description, editor.text())

    def set_value(self, section: str, key: str, value: str | list[str]) -> bool:
        """
            Set a key; a missing section is created where `render_config_template` would put it.

            Parameters
            ----------
            section : str
                Section.
            key : str
                Key.
            value : str | list[str]
                Value (a list of more than one item is written one per line).

            Returns
            ----------
            bool
                Whether the text changed.
        """
        if isinstance(value, list) and len(value) == 1:
            value = value[0]
        if isinstance(value, list) and not value:
            value = ""
        text: str = self.text if section in section_lines(self.text) else insert_section(self.text, section)
        editor: IniEditor = IniEditor(text)
        editor.set(section, key, value)
        return self._apply(f"[{section}] {key}", editor.text())

    def unset(self, section: str, key: str) -> bool:
        """
            `Unset`: write `key =` (CFG-10), so that the comment and line of the template stay.

            Parameters
            ----------
            section : str
                Section.
            key : str
                Key.

            Returns
            ----------
            bool
                Whether the text changed.
        """
        if key not in key_values(self.text).get(section, {}):
            return False
        return self.edit(f"[{section}] {key} unset", lambda editor: editor.set(section, key, ""))

    def add_section(self, section: str) -> bool:
        """
            Add an empty section at its place.

            Parameters
            ----------
            section : str
                Section name.

            Returns
            ----------
            bool
                Whether the text changed.
        """
        if section in section_lines(self.text):
            return False
        return self._apply(f"[{section}] added", insert_section(self.text, section))

    def remove_section(self, section: str) -> bool:
        """
            Remove a section with its lines.

            Parameters
            ----------
            section : str
                Section name.

            Returns
            ----------
            bool
                Whether the text changed.
        """
        return self.edit(f"[{section}] removed", lambda editor: editor.remove_section(section))

    def rename_section(self, section: str, new: str) -> bool:
        """
            Rename a section in place (the glob of an override).

            Parameters
            ----------
            section : str
                Section name.
            new : str
                New name.

            Returns
            ----------
            bool
                Whether the text changed.
        """
        lines: list[str] = self.text.split("\n")
        for index, line in enumerate(lines):
            match: re.Match[str] | None = SECTION_HEADER_PATTERN.fullmatch(line)
            if match is not None and match.group(1).strip() == section:
                lines[index] = f"[{new}]"
                return self._apply(f"[{section}] renamed [{new}]", "\n".join(lines))
        return False

    def move_section(self, section: str, step: int) -> bool:
        """
            Move an override section before the previous or after the next override (their order matters).

            Parameters
            ----------
            section : str
                Section name.
            step : int
                -1 (up) or 1 (down).

            Returns
            ----------
            bool
                Whether the text changed.
        """
        blocks: list[tuple[str | None, list[str]]] = split_blocks(self.text)
        overrides: list[int] = [index for index, (name, _) in enumerate(blocks) if name is not None and name.startswith(OVERRIDE_SECTION_PREFIX)]
        position: int | None = next((index for index in overrides if blocks[index][0] == section), None)
        if position is None:
            return False
        order: int = overrides.index(position)
        target: int = order + step
        if not 0 <= target < len(overrides):
            return False
        other: int = overrides[target]
        blocks[position], blocks[other] = blocks[other], blocks[position]
        text: str = "\n".join(line for _, lines in blocks for line in lines)
        return self._apply(f"[{section}] moved {'up' if step < 0 else 'down'}", text)

    def replace_text(self, text: str, merge: bool = False) -> bool:
        """
            Raw mode: the whole text replaced (one change, ui/08 section 4.8); with `merge`, keystrokes that follow a
            raw edit extend it instead of adding a change each.

            Parameters
            ----------
            text : str
                New text.
            merge : bool
                Whether to extend the last raw edit.

            Returns
            ----------
            bool
                Whether the text changed.
        """
        if merge and self.changes and self.changes[-1][0] == "raw edit" and not self.redo_stack:
            if text == self.text:
                return False
            self.text = text
            self.generation += 1
            return True
        return self._apply("raw edit", text)

    def set_many(self, section: str, values: list[tuple[str, str]], description: str) -> bool:
        """
            Set several keys of a section as one change (`Epitech TA values`).

            Parameters
            ----------
            section : str
                Section.
            values : list[tuple[str, str]]
                (key, value) pairs.
            description : str
                What changed.

            Returns
            ----------
            bool
                Whether the text changed.
        """
        text: str = self.text if section in section_lines(self.text) else insert_section(self.text, section)
        editor: IniEditor = IniEditor(text)
        for key, value in values:
            editor.set(section, key, value)
        return self._apply(description, editor.text())

    def section_pending(self, section: str) -> bool:
        """
            Whether a section differs from the start text.

            Parameters
            ----------
            section : str
                Section.

            Returns
            ----------
            bool
                True with pending changes.
        """
        now: dict[str, tuple[str, int]] = key_values(self.text).get(section, {})
        before: dict[str, tuple[str, int]] = key_values(self.start_text).get(section, {})
        present_now: bool = section in section_lines(self.text)
        present_before: bool = section in section_lines(self.start_text)
        return present_now != present_before or {key: value for key, (value, _) in now.items()} != {key: value for key, (value, _) in before.items()}

    def undo(self) -> bool:
        """
            `Alt+Z`: undo the last change.

            Returns
            ----------
            bool
                Whether something was undone.
        """
        if not self.changes:
            return False
        description, before = self.changes.pop()
        self.redo_stack.append((description, self.text))
        self.text = before
        self.generation += 1
        return True

    def redo(self) -> bool:
        """
            `Alt+Shift+Z`: redo the last undone change.

            Returns
            ----------
            bool
                Whether something was redone.
        """
        if not self.redo_stack:
            return False
        description, after = self.redo_stack.pop()
        self.changes.append((description, self.text))
        self.text = after
        self.generation += 1
        return True

    def diff(self, other: str | None = None) -> list[str]:
        """
            Unified diff of the start text against the draft (or another text).

            Parameters
            ----------
            other : str | None
                Text to compare with (default: the draft).

            Returns
            ----------
            list[str]
                Diff lines without line endings.
        """
        after: str = self.text if other is None else other
        return [line.rstrip("\n") for line in difflib.unified_diff(self.start_text.splitlines(True), after.splitlines(True),
                                                                   f"a/{self.path.name}", f"b/{self.path.name}")]


def split_blocks(text: str) -> list[tuple[str | None, list[str]]]:
    """
        Lines of a text grouped by section: the lines before the first header, then each section with its header,
        its keys and the comments that follow it up to the next header.

        Parameters
        ----------
        text : str
            The text.

        Returns
        ----------
        list[tuple[str | None, list[str]]]
            (section name, lines) blocks, None for the head.
    """
    blocks: list[tuple[str | None, list[str]]] = [(None, [])]
    for line in text.split("\n"):
        match: re.Match[str] | None = SECTION_HEADER_PATTERN.fullmatch(line)
        if match is not None:
            blocks.append((match.group(1).strip(), []))
        blocks[-1][1].append(line)
    return blocks


def insert_section(text: str, section: str) -> str:
    """
        Text with a new empty section where `render_config_template` would put it (ui/08 section 4.2): fixed sections
        in FIXED_SECTIONS order before the rule sections, rule sections after the last rule section, overrides last.

        Parameters
        ----------
        text : str
            The text.
        section : str
            Section name.

        Returns
        ----------
        str
            The new text.
    """
    if not text.strip():
        return f"[{section}]\n"
    blocks: list[tuple[str | None, list[str]]] = split_blocks(text.rstrip("\n"))
    names: list[str | None] = [name for name, _ in blocks]
    fixed: list[str] = list(FIXED_SECTIONS) + [name for name in GLOBAL_SECTIONS if name not in FIXED_SECTIONS]
    kind: str = section_kind(section)
    index: int = len(blocks)
    if kind == "rule":
        rules: list[int] = [position for position, name in enumerate(names) if name is not None and name.startswith(RULE_SECTION_PREFIX)]
        overrides: list[int] = [position for position, name in enumerate(names) if name is not None and name.startswith(OVERRIDE_SECTION_PREFIX)]
        index = rules[-1] + 1 if rules else (overrides[0] if overrides else len(blocks))
    elif kind != "override":
        rank: int = fixed.index(section) if section in fixed else len(fixed)
        for position, name in enumerate(names):
            if name is None:
                continue
            other: int = fixed.index(name) if name in fixed else len(fixed)
            if other > rank or section_kind(name) in ("rule", "override"):
                index = position
                break
    block: list[str] = [f"[{section}]", ""]
    if index > 0 and blocks[index - 1][1] and blocks[index - 1][1][-1].strip():
        block = ["", *block]
    blocks.insert(index, (section, block))
    lines: list[str] = [line for _, part in blocks for line in part]
    while lines and not lines[-1].strip():
        lines.pop()
    return "\n".join(lines) + "\n"


# ====================================================================== presets and maintenance


@dataclass(frozen=True, slots=True)
class PresetRow:
    """
        One preset of the Presets sub-tab and of the Init preset step (ui/08 sections 5.4 and 6.1).
        (dataclass)

        Attributes
        ----------
        name : str
            Name.
        source : str
            `built-in`, `global`, `file`.
        path : Path
            File.
        state : str
            `default`, `ok`, `invalid` or `shadowed`.
        summary : str
            First description line, or the error.
        description : str
            Full description.
        chain : tuple[str, ...]
            Presets applied, deepest first.
        error : str
            Why it is invalid.
        text : str
            Text of the preset file.
        rendered : str
            `jccs.ini` that `init --preset <name>` writes ("" when invalid).
        keys : tuple[str, ...]
            `key = value` lines of the keys it sets, for the summary.
    """

    name: str
    source: str
    path: Path
    state: str
    summary: str
    description: str = ""
    chain: tuple[str, ...] = ()
    error: str = ""
    text: str = ""
    rendered: str = ""
    keys: tuple[str, ...] = ()

    @property
    def valid(self) -> bool:
        """
            Whether the preset can be chosen.

            Returns
            ----------
            bool
                True when loaded.
        """
        return not self.error

    @property
    def editable(self) -> bool:
        """
            Whether the preset file belongs to the user (global presets only, UIP-14).

            Returns
            ----------
            bool
                True for a global preset.
        """
        return self.source == PresetSource.GLOBAL.value


@dataclass(frozen=True, slots=True)
class CleanEntry:
    """
        One entry `--clean` removes (ui/08 section 7.1).
        (dataclass)

        Attributes
        ----------
        path : Path
            The entry.
        shown : str
            Path relative to the root.
        amount : str
            Size or count.
        description : str
            What it is.
    """

    path: Path
    shown: str
    amount: str
    description: str


@dataclass(frozen=True, slots=True)
class MaintenanceState:
    """
        Generated state of a project and what `--clean-all` keeps.
        (dataclass)

        Attributes
        ----------
        root : Path | None
            Project root.
        has_directory : bool
            Whether `.JCCS/` exists.
        entries : tuple[CleanEntry, ...]
            What `--clean` removes.
        kept : tuple[str, ...]
            What `--clean-all` saves.
        journals : int
            Fix journals (warning).
        key : str
            Backup key of the project.
    """

    root: Path | None
    has_directory: bool = False
    entries: tuple[CleanEntry, ...] = ()
    kept: tuple[str, ...] = ()
    journals: int = 0
    key: str = ""


@dataclass(frozen=True, slots=True)
class BackupRow:
    """
        One backup folder `<global>/backups/<key>/<stamp>/` (ui/08 section 7.4).
        (dataclass)

        Attributes
        ----------
        key : str
            Backup key.
        stamp : str
            Folder name (UTC time).
        path : Path
            Folder.
        origin : str
            Root recorded in `origin`.
        files : tuple[str, ...]
            Files saved, relative to the folder.
        size : int
            Bytes.
        latest : bool
            Whether it is the latest backup of its key (the one `--restore` restores).
    """

    key: str
    stamp: str
    path: Path
    origin: str
    files: tuple[str, ...]
    size: int
    latest: bool


@dataclass(frozen=True, slots=True)
class PathRow:
    """
        One row of Paths (ui/08 section 8).
        (dataclass)

        Attributes
        ----------
        name : str
            Name, as `--paths` prints it.
        path : Path | None
            Path (None for `disabled`).
        text : str
            Path as printed.
        state : str
            `dir`, `file`, `absent`, `unreadable`, `disabled`, with a size or count.
        group : str
            `project` or `global`.
    """

    name: str
    path: Path | None
    text: str
    state: str
    group: str


@dataclass(frozen=True, slots=True)
class PathsResult:
    """
        Rows of Paths and the error of an invalid configuration.
        (dataclass)

        Attributes
        ----------
        rows : tuple[PathRow, ...]
            Rows, project first.
        error : str
            Loader message when `--paths` exits 3.
        text : str
            Output of `jccs --paths`.
    """

    rows: tuple[PathRow, ...]
    error: str = ""
    text: str = ""


@dataclass(frozen=True, slots=True)
class InitApplyResult:
    """
        Result of an init job (ui/08 section 5.9).
        (dataclass)

        Attributes
        ----------
        plan : InitPlan
            Plan applied (or the new one when it changed since the review).
        changed : bool
            Whether the plan differs from the reviewed one (nothing written, UIP-13).
        done : tuple[Action, ...]
            Steps done.
        failed : Action | None
            Step that failed.
        error : str
            Message of the failure.
    """

    plan: InitPlan
    changed: bool = False
    done: tuple[Action, ...] = ()
    failed: Action | None = None
    error: str = ""


def _size(path: Path) -> int:
    """
        Size of a file or of everything under a directory.

        Parameters
        ----------
        path : Path
            The entry.

        Returns
        ----------
        int
            Bytes.
    """
    try:
        if path.is_file():
            return path.stat().st_size
        return sum(child.stat().st_size for child in path.rglob("*") if child.is_file())
    except OSError:
        return 0


def _human(size: int) -> str:
    """
        Size with a binary unit.

        Parameters
        ----------
        size : int
            Bytes.

        Returns
        ----------
        str
            `12.4 MiB`.
    """
    from sources.ui.text import size as size_text

    return size_text(size)


def _plural(count: int, word: str) -> str:
    """
        A count and its noun.

        Parameters
        ----------
        count : int
            The count.
        word : str
            The noun.

        Returns
        ----------
        str
            `3 files`.
    """
    return f"{count} {word}" if count == 1 else f"{count} {word}s"


class ProjectBackend:
    """
        Calls of the project screens to JCCS code (ui/08-project-and-setup.md, ui/02 section 10): the project
        registry, opening a directory, configuration drafts, init, presets, maintenance and paths. Every method
        that reads the disk runs inside a job body.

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
        self._rules: list[Any] | None = None

    # ------------------------------------------------------------------ common

    def rules(self) -> list[Any]:
        """
            Built-in rules (loaded once).

            Returns
            ----------
            list[Any]
                The rules.
        """
        if self._rules is None:
            self._rules = load_rules()
        return self._rules

    def global_directory(self) -> Path | None:
        """
            The global directory, None when unusable.

            Returns
            ----------
            Path | None
                The directory.
        """
        try:
            return global_directory(self.services.env)
        except JccsError:
            return None

    @staticmethod
    def body(work: Callable[[JobContext], Any], exit_code: ExitCode = ExitCode.OK) -> Callable[[JobContext], JobResult]:
        """
            Job body around a function whose result is the job result; a JCCS error becomes its exit code, with the
            message on the job stderr.

            Parameters
            ----------
            work : Callable[[JobContext], Any]
                The work.
            exit_code : ExitCode
                Exit code of a success.

            Returns
            ----------
            Callable[[JobContext], JobResult]
                The body.
        """
        def run(context: JobContext) -> JobResult:
            try:
                return JobResult(exit_code, work(context))
            except JccsError as error:
                context.services.stderr.write(f"jccs: error: {error_message(error)}\n" + (f"hint: {error.hint}\n" if error.hint else ""))
                return JobResult(error.exit_code if isinstance(getattr(error, "exit_code", None), ExitCode) else ExitCode.INTERNAL, error)
        return run

    # ------------------------------------------------------------------ projects

    def list_projects(self, directory: Path | None, recent: list[tuple[str, float]], context: JobContext | None = None) -> ProjectListing:
        """
            Rows of the Projects tab (ui/08 section 2.1, UIP-01): the store read as `history --projects --json`,
            merged with the recent list of the UI. The store is never written.

            Parameters
            ----------
            directory : Path | None
                Global directory, None in degraded mode.
            recent : list[tuple[str, float]]
                (root, opening time) of the recent list, newest first.
            context : JobContext | None
                Job context (cancellation).

            Returns
            ----------
            ProjectListing
                The rows.
        """
        entries: list[ProjectEntry] = []
        trends: dict[str, tuple[int, ...]] = {}
        problem: str | None = None
        busy: bool = False
        if directory is not None:
            for attempt in range(STORE_ATTEMPTS):
                try:
                    store: HistoryStore | None = HistoryStore.open_reader(directory)
                    if store is not None:
                        try:
                            entries = store.projects()
                            for entry in entries:
                                trends[entry.id] = tuple(run.record.counted for run in reversed(store.runs(entry.id, limit=TREND_RUNS)))
                        finally:
                            store.close()
                    problem = None
                    busy = False
                    break
                except HistoryStoreError as error:
                    problem = error_message(error)
                    busy = "locked" in problem.lower() or "busy" in problem.lower()
                    if not busy:
                        break
                    if attempt + 1 < STORE_ATTEMPTS:
                        time.sleep(STORE_RETRY_DELAY)
            if busy:
                problem = "History store busy: a check is writing it."
        opened: dict[str, float] = {}
        for root, when in recent:
            opened.setdefault(str(Path(root)), when)
        rows: list[ProjectRow] = []
        seen: set[str] = set()
        for entry in entries:
            root = Path(entry.root)
            last: Any = entry.last_full
            record: Any = last.record if last is not None else None
            source: str = SOURCE_BOTH if entry.root in opened else SOURCE_STORE
            seen.add(entry.root)
            rows.append(ProjectRow(root, entry.name, _epoch(entry.last_run), ("PASSED" if record.exit_code == 0 else "FAILED") if record is not None else None,
                                   record.counted if record is not None else None, record.score if record is not None else None,
                                   record.grade if record is not None else None, entry.runs, trends.get(entry.id, ()), source,
                                   not root.is_dir(), opened.get(entry.root), _epoch(entry.first_seen)))
        for root_text, when in opened.items():
            if root_text in seen:
                continue
            root = Path(root_text)
            rows.append(ProjectRow(root, root.name, source=SOURCE_RECENT, missing=not root.is_dir(), opened=when))
        rows.sort(key=lambda row: -(row.last_run if row.last_run is not None else (row.opened or 0.0)))
        return ProjectListing(tuple(rows), problem, busy)

    def project_detail(self, row: ProjectRow) -> str:
        """
            Detail line of a selected project, read from the disk (ui/08 section 2.2).

            Parameters
            ----------
            row : ProjectRow
                The row.

            Returns
            ----------
            str
                `.JCCS/ present, preset epitech, git hook installed, 41 runs since 2026-11-02`.
        """
        from sources.ui.text import home_relative

        root: Path = row.root
        where: str = home_relative(root, self.services.env)
        if row.missing:
            return f"{where}  -  missing: the directory no longer exists"
        parts: list[str] = []
        directory: Path = root / PROJECT_DIRECTORY_NAME
        parts.append(".JCCS/ present" if directory.is_dir() else "not set up (no .JCCS/)")
        config: Path = directory / CONFIG_FILE_NAME
        if config.is_file():
            try:
                header: re.Match[str] | None = re.search(r"^# Preset: ([a-z0-9][a-z0-9_-]*) ", config.read_text(encoding="utf-8", errors="replace"), re.M)
            except OSError:
                header = None
            parts.append(f"preset {header.group(1)}" if header is not None else "custom configuration")
        hook: str = "no git hook"
        hook_file: Path = root / ".git" / "hooks" / "pre-commit"
        try:
            if hook_file.is_file() and "jccs" in hook_file.read_text(encoding="utf-8", errors="replace").lower():
                hook = "git hook installed"
            elif (root / PRE_COMMIT_FILE).is_file() and "jccs" in (root / PRE_COMMIT_FILE).read_text(encoding="utf-8", errors="replace").lower():
                hook = "pre-commit entry"
        except OSError:
            pass
        parts.append(hook)
        if row.runs:
            since: str = datetime.fromtimestamp(row.first_seen).strftime("%Y-%m-%d") if row.first_seen is not None else "?"
            parts.append(f"{_plural(row.runs, 'run')} since {since}")
        else:
            parts.append("never checked")
        return f"{where}  -  " + ", ".join(parts)

    def forget(self, root: Path | None) -> str:
        """
            `history --forget -r <root> -y` or `history --forget --all -y` (plan 13 section 9.4): the store rows and
            the snapshots; the project directory is never touched.

            Parameters
            ----------
            root : Path | None
                Project root, None for every project.

            Returns
            ----------
            str
                The message of the command.

            Raises
            ----------
            HistoryStoreError
                The store cannot be written.
        """
        directory: Path | None = global_directory(self.services.env)
        store: HistoryStore | None = HistoryStore.open_writer(directory, create=False) if directory is not None else None
        if store is None or directory is None:
            return "nothing to forget"
        target: str | None = project_id(root) if root is not None else None
        try:
            removed = store.forget(target)
        finally:
            store.close()
        if not removed:
            return "nothing to forget"
        delete_snapshots(directory, None if target is None else [item.id for item in removed])
        if target is not None:
            return f"forgot {removed[0].runs} runs of {removed[0].root}"
        return f"forgot {len(removed)} projects ({sum(item.runs for item in removed)} runs)"

    def decide_open(self, directory: Path) -> OpenDecision:
        """
            What opening a directory does (ui/08 section 2.5, UIP-02).

            Parameters
            ----------
            directory : Path
                The directory.

            Returns
            ----------
            OpenDecision
                The decision.
        """
        try:
            directory = directory.expanduser().resolve()
        except OSError as error:
            return OpenDecision(OPEN_ERROR, directory, message=f"Cannot open {directory}: {error.strerror or error}.")
        if not directory.exists():
            return OpenDecision(OPEN_ERROR, directory, message=f"Cannot open {directory}: no such directory.")
        if not directory.is_dir():
            return OpenDecision(OPEN_ERROR, directory, message=f"Cannot open {directory}: not a directory.")
        if not os.access(directory, os.R_OK | os.X_OK):
            return OpenDecision(OPEN_ERROR, directory, message=f"Cannot open {directory}: permission denied.")
        if (directory / PROJECT_DIRECTORY_NAME).is_dir():
            return OpenDecision(OPEN_PROJECT, directory)
        if (directory / ".git").exists():
            return OpenDecision(OPEN_NOT_SET_UP, directory)
        parent: Path = find_project_root(directory)
        if parent != directory:
            return OpenDecision(OPEN_NESTED, directory, parent)
        return OpenDecision(OPEN_NOT_SET_UP, directory)

    # ------------------------------------------------------------------ configuration

    def config_path(self, root: Path | None, config_file: Path | None) -> tuple[Path | None, str]:
        """
            File the project editor edits: the `-c` file, else `<root>/.JCCS/jccs.ini`.

            Parameters
            ----------
            root : Path | None
                Project root.
            config_file : Path | None
                `-c` file of the session.

            Returns
            ----------
            tuple[Path | None, str]
                The file (None without a project) and its scope.
        """
        if config_file is not None:
            return config_file, SCOPE_CONFIG_ARGUMENT
        if root is None:
            return None, SCOPE_PROJECT
        return root / PROJECT_DIRECTORY_NAME / CONFIG_FILE_NAME, SCOPE_PROJECT

    def global_config_path(self) -> Path | None:
        """
            `<global>/config.ini`, None without a global directory.

            Returns
            ----------
            Path | None
                The file.
        """
        directory: Path | None = self.global_directory()
        return directory / GLOBAL_CONFIG_FILE_NAME if directory is not None else None

    def open_draft(self, path: Path, scope: str) -> ConfigDraft:
        """
            Start a draft of a file (read job): the disk text, or the template of an absent file.

            Parameters
            ----------
            path : Path
                The file.
            scope : str
                Scope.

            Returns
            ----------
            ConfigDraft
                The draft.
        """
        state, text = read_disk(path)
        template: str = render_config_template(self.rules()) if scope != CONFIG_SCOPE_GLOBAL else ""
        draft: ConfigDraft = ConfigDraft(path, scope, text if state == DISK_SAME else None, template)
        if state == DISK_UNREADABLE:
            draft.problems = (Problem(f"Cannot read {path}: permission denied."),)
        return draft

    def resolve_config_file(self, value: Path) -> Path:
        """
            Value of the `-c file...` picker, through the resolver of the command line (ui/08 section 4.11).

            Parameters
            ----------
            value : Path
                File or directory.

            Returns
            ----------
            Path
                The configuration file.

            Raises
            ----------
            ProjectEnvironmentError
                No configuration file there.
        """
        return resolve_config_argument(value)

    def fields(self, draft: ConfigDraft, section: str, global_text: str | None = None, base_lines: dict[str, dict[str, tuple[str, int]]] | None = None) -> list[FieldInfo]:
        """
            Fields of a section, generated from the specs of `sources/constants.py` (UIP-05) and, for a rule section,
            from the rule of the catalogue.

            Parameters
            ----------
            draft : ConfigDraft
                The draft.
            section : str
                Section.
            global_text : str | None
                Text of the global file (origin `global :<line>` of personal keys).
            base_lines : dict[str, dict[str, tuple[str, int]]] | None
                Keys of the start text (a key whose value differs is `pending`).

            Returns
            ----------
            list[FieldInfo]
                The fields.
        """
        values: dict[str, tuple[str, int]] = key_values(draft.text).get(section, {})
        base: dict[str, tuple[str, int]] = (base_lines if base_lines is not None else key_values(draft.start_text)).get(section, {})
        global_values: dict[str, tuple[str, int]] = key_values(global_text).get(section, {}) if global_text else {}
        version_text: str = key_values(draft.text).get("jccs", {}).get("version", ("", 0))[0]
        try:
            version: int = int(version_text) if version_text else (PROJECT_CONFIG_VERSION if draft.scope == CONFIG_SCOPE_GLOBAL else 1)
        except ValueError:
            version = PROJECT_CONFIG_VERSION
        specs: list[tuple[str, ArgumentSpec | None]] = []
        if draft.scope == CONFIG_SCOPE_GLOBAL:
            specs = [(spec.name, spec) for spec in GLOBAL_SECTIONS.get(section, ())]
        elif section in FIXED_SECTIONS:
            specs = [(spec.name, spec) for spec in FIXED_SECTIONS[section]]
        elif section == FILES_SECTION:
            specs = [(key, self.files_spec(key)) for key in values]
        elif section.startswith(OVERRIDE_SECTION_PREFIX):
            specs = [(spec.name, spec) for spec in OVERRIDE_KEYS]
        elif section.startswith(ADDON_SECTION_PREFIX):
            specs = [(spec.name, spec) for spec in self.addon_config_specs(section[len(ADDON_SECTION_PREFIX):])]
        elif section.startswith(RULE_SECTION_PREFIX):
            specs = [(spec.name, spec) for spec in RULE_SETTING_KEYS]
            rule: Any = self.rule(section[len(RULE_SECTION_PREFIX):])
            if rule is not None:
                specs.extend((name, spec) for name, spec in rule.arguments.items())
                for check in rule.checks:
                    for check_spec in CHECK_SETTING_KEYS:
                        specs.append((f"check.{check.id}.{check_spec.name}", check_spec))
        known: set[str] = {name for name, _ in specs}
        specs.extend((key, None) for key in values if key not in known)
        prefix: str = "-c" if draft.scope == SCOPE_CONFIG_ARGUMENT else ("global" if draft.scope == CONFIG_SCOPE_GLOBAL else "project")
        needs: int | None = CONFIG_SECTION_SCHEMAS.get(section) if draft.scope != CONFIG_SCOPE_GLOBAL else None
        read_only_section: bool = needs is not None and version < needs
        result: list[FieldInfo] = []
        for key, spec in specs:
            raw_line: tuple[str, int] | None = values.get(key)
            raw: str | None = raw_line[0] if raw_line is not None and raw_line[0] else None
            line: int | None = raw_line[1] if raw_line is not None else None
            default: str = default_text(spec) if spec is not None else ""
            origin: str = f"{prefix} :{line}" if raw is not None else ORIGIN_DEFAULT
            if raw is None and spec is not None and draft.scope != CONFIG_SCOPE_GLOBAL and section in GLOBAL_SECTIONS and key in global_values and global_values[key][0]:
                if any(item.name == key for item in GLOBAL_SECTIONS[section]):
                    default = global_values[key][0]
                    origin = f"global :{global_values[key][1]}"
            if (raw_line[0] if raw_line is not None else None) != (base.get(key, ("", 0))[0] if key in base else None):
                origin = ORIGIN_PENDING
            error: str = check_value(spec, raw) if spec is not None and raw is not None else ""
            if error:
                origin = ORIGIN_INVALID
            read_only: bool = (key == "version" and section == "jccs" and draft.scope != CONFIG_SCOPE_GLOBAL) or read_only_section
            note: str = f"needs schema {needs}" if read_only_section else ""
            if draft.scope == CONFIG_SCOPE_GLOBAL:
                note = "applies to every project on this machine unless the project file sets the key"
                if section == "addons":
                    note = "applies to every project on this machine"
            result.append(FieldInfo(section, key, spec, raw, line, default, origin, error, read_only, note))
        return result

    def addon_config_specs(self, name: str) -> tuple[ArgumentSpec, ...]:
        """
            Keys of the `[addon:<name>]` section: the `config` specs of the manifest of the installed addon (plan 18,
            section 7.3), the same specs the configuration reader types the section with. Only the manifest is
            imported (no frontend, primitive or fixer).

            Parameters
            ----------
            name : str
                Addon name.

            Returns
            ----------
            tuple[ArgumentSpec, ...]
                The specs; none when the addon is not installed, invalid, or addons are disabled.
        """
        from sources.setup.addons import usable_manifests

        manifest: Any = usable_manifests(self.services).get(name)
        return tuple(key.spec() for key in manifest.config) if manifest is not None else ()

    def files_values(self) -> tuple[str, ...]:
        """
            Values of a `[files]` entry the editor offers: `none`, then each language and `<language>:<kind>` of the
            vanilla kinds and of the languages of the usable installed addons (plan 36, POLISH-13).

            Returns
            ----------
            tuple[str, ...]
                The values, without repeats.
        """
        from sources.languages.kinds import VANILLA_KINDS
        from sources.setup.addons import usable_manifests

        values: list[str] = [FILES_NONE]
        for kind in VANILLA_KINDS:
            values += [kind.language, kind.qualified]
        try:
            manifests: dict[str, Any] = usable_manifests(self.services)
        except JccsError:
            manifests = {}
        for manifest in manifests.values():
            for language in manifest.languages:
                values += [language.name, *(f"{language.name}:{kind}" for kind in language.kinds)]
        return tuple(dict.fromkeys(values))

    def files_spec(self, glob: str) -> ArgumentSpec:
        """
            Type of a `[files]` entry in the editor: one of `files_values` (plan 36, POLISH-13).

            Parameters
            ----------
            glob : str
                The glob (key of the entry).

            Returns
            ----------
            ArgumentSpec
                An enum spec named after the glob.
        """
        return ArgumentSpec(glob, ArgumentType.ENUM, choices=self.files_values(),
                            description=f"Language of the files {glob} matches: none, <language> or <language>:<kind>.")

    def rule(self, rule_id: str) -> Any:
        """
            A rule of the catalogue by id or alias, None when unknown.

            Parameters
            ----------
            rule_id : str
                Id.

            Returns
            ----------
            Any
                The rule.
        """
        for rule in self.rules():
            if rule.id == rule_id or rule_id in rule.aliases or rule.code == rule_id:
                return rule
        return None

    @staticmethod
    def syntax_error(text: str) -> str | None:
        """
            INI syntax error of a text (phase 1 of plan 05): raw mode stays on while there is one (UIP-07).

            Parameters
            ----------
            text : str
                The text.

            Returns
            ----------
            str | None
                The message, None when the syntax is valid.
        """
        from configparser import ConfigParser, Error

        try:
            ConfigParser().read_string(text)
        except Error as error:
            return str(error).splitlines()[0]
        return None

    def rule_ids(self) -> list[str]:
        """
            Ids of the built-in rules (completion of `+ Rule section`).

            Returns
            ----------
            list[str]
                The ids, sorted.
        """
        return sorted(rule.id for rule in self.rules())

    def sections(self, draft: ConfigDraft) -> list[tuple[str, bool]]:
        """
            Sections of the editor: those of the file in file order, then the fixed sections (and `[files]` for a
            project file) absent from it.

            Parameters
            ----------
            draft : ConfigDraft
                The draft.

            Returns
            ----------
            list[tuple[str, bool]]
                (section, present in the file).
        """
        present: list[str] = list(section_lines(draft.text))
        names: list[str] = list(GLOBAL_SECTIONS) if draft.scope == CONFIG_SCOPE_GLOBAL else [*FIXED_SECTIONS, FILES_SECTION]
        return [(name, True) for name in present] + [(name, False) for name in names if name not in present]

    def validate(self, draft_path: Path, scope: str, text: str, root: Path | None, generation: int) -> Validation:
        """
            File and binding validation of a draft (ui/08 section 4.6, UIP-06): the loader of the command line on the
            text (phases 1 to 4 of plan 05), then `build_plan` (unknown rule, selector, argument or check). Messages
            cite `<path>:<line>:` as the command line does.

            Parameters
            ----------
            draft_path : Path
                File of the draft.
            scope : str
                Scope.
            text : str
                Draft text.
            root : Path | None
                Project root.
            generation : int
                Draft generation.

            Returns
            ----------
            Validation
                The problems.
        """
        problems: list[Problem] = []
        with tempfile.TemporaryDirectory(prefix="jccs-ui-") as folder:
            temporary: Path = Path(folder) / draft_path.name
            temporary.write_text(text, encoding="utf-8")

            def problem(error: JccsError) -> Problem:
                message: str = error_message(error).replace(str(temporary), str(draft_path))
                if error.hint:
                    message += f" ({error.hint})"
                line: int | None = getattr(error, "line", None)
                if line is None:
                    found: re.Match[str] | None = re.search(re.escape(str(draft_path)) + r":(\d+):", message)
                    line = int(found.group(1)) if found is not None else None
                return Problem(message, line, _section_at(text, line))
            if scope == CONFIG_SCOPE_GLOBAL:
                verdict: set[str] = {spec.name for spec in JCCS_KEYS} - {spec.name for spec in GLOBAL_SECTIONS["jccs"]}
                for key, (_, line) in key_values(text).get("jccs", {}).items():
                    if key in verdict:
                        problems.append(Problem(PROJECT_ONLY_MESSAGE.format(key=key), line, "jccs"))
                if not problems:
                    try:
                        load_global_config(temporary)
                    except JccsError as error:
                        problems.append(problem(error))
            else:
                directory: Path = draft_path.parent
                try:
                    config: Any = load_config_text(text, str(temporary), directory)
                    config = self._bind_addons(config, text, str(temporary), directory)
                except JccsError as error:
                    problems.append(problem(error))
                else:
                    from sources.engine.plan import build_plan
                    from sources.rules.catalog import RuleCatalog

                    try:
                        custom: Path | None = config.custom_rules_directory
                        build_plan(RuleCatalog.load([custom] if custom is not None and custom.is_dir() else []), config)
                    except JccsError as error:
                        problems.append(problem(error))
        return Validation(draft_path, generation, tuple(problems), time.time())

    def _bind_addons(self, config: Any, text: str, path: str, directory: Path) -> Any:
        """
            Second phase of the loading of a project configuration (plan 18 section 10.1, CFG-22): with the enabled
            addons loaded, `[addon:<name>]` keys, addon languages and `[files]` are checked by the same reader as
            `jccs check`. An addon that cannot be loaded (missing, invalid, disabled) leaves the first phase as it is:
            Project > Addons reports it, it is not a problem of the file.

            Parameters
            ----------
            config : Any
                First-phase ProjectConfig.
            text : str
                The text.
            path : str
                File named in messages.
            directory : Path
                JCCS directory.

            Returns
            ----------
            Any
                The bound configuration, or `config`.

            Raises
            ----------
            ProjectConfigError
                The text is invalid for the loaded addons.
        """
        from sources.addons.project import project_addons
        from sources.errors.config import ProjectConfigError

        if not config.addons:
            return config
        try:
            addons: Any = project_addons(config, self.services)
        except JccsError:
            return config
        if addons.disabled or not len(addons):
            return config
        try:
            return load_config_text(text, path, directory, addons=addons)
        except ProjectConfigError:
            raise
        except JccsError:
            return config

    def save_config(self, path: Path, scope: str, text: str, base_hash: str, root: Path | None) -> SaveResult:
        """
            Write a draft (ui/08 section 4.9, UI-08): the hash of the disk is compared with the base first (E107);
            the file is written atomically, reloaded, and restored on any error. An absent project file is created
            with `.JCCS/` as `check` creates it; the global file is created `0600` in a `0700` directory (UIP-11).

            Parameters
            ----------
            path : Path
                File.
            scope : str
                Scope.
            text : str
                Draft text.
            base_hash : str
                Hash of the text the draft started from ("" for an absent file).
            root : Path | None
                Project root.

            Returns
            ----------
            SaveResult
                The result (conflict: nothing written).

            Raises
            ----------
            JccsError
                The text is invalid or the file cannot be written (the original is restored).
        """
        state, current = read_disk(path)
        if state == DISK_UNREADABLE:
            raise ProjectEnvironmentError(f"Cannot read '{path}': permission denied.")
        if text_hash(current) != base_hash:
            return SaveResult(path, current or "", True, f"{path.name} changed on disk")
        if scope == CONFIG_SCOPE_GLOBAL:
            with private_creation():
                path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
            self._write_checked(path, text, current, lambda: load_global_config(path), 0o600)
        else:
            if current is None and scope == SCOPE_PROJECT and root is not None:
                ensure_project_directory(root, self.rules())
                current_after: str | None = read_disk(path)[1]
                self._write_checked(path, text, current_after, lambda: self._load_project(path))
            else:
                try:
                    from sources.configs.editor import edit_config_file
                except ImportError:
                    edit_config_file = None  # type: ignore[assignment]
                if edit_config_file is not None and current is not None:
                    def replace(editor: IniEditor) -> None:
                        editor.lines = IniEditor(text).lines
                    edit_config_file(path, replace)
                    if read_disk(path)[1] != text:
                        self._write_checked(path, text, current, lambda: self._load_project(path))
                else:
                    self._write_checked(path, text, current, lambda: self._load_project(path))
        return SaveResult(path, read_disk(path)[1] or "", False, f"{path.name} saved")

    @staticmethod
    def _load_project(path: Path) -> None:
        """
            Load a project file (validation after a write).

            Parameters
            ----------
            path : Path
                The file.

            Returns
            ----------
            None
                Nothing.
        """
        from sources.configs.project import load_project_config_file

        load_project_config_file(path)

    @staticmethod
    def _write_checked(path: Path, text: str, original: str | None, check: Callable[[], Any], mode: int | None = None) -> None:
        """
            Write a file atomically, then load it; on any error the original is restored (or the new file removed).

            Parameters
            ----------
            path : Path
                File.
            text : str
                New text.
            original : str | None
                Text before, None when the file did not exist.
            check : Callable[[], Any]
                Loads the file; raises when invalid.
            mode : int | None
                Mode of a new file.

            Returns
            ----------
            None
                Nothing.

            Raises
            ----------
            JccsError
                The file is invalid or cannot be written.
        """
        try:
            write_atomic(path, text, mode if original is None else None)
        except OSError as error:
            raise ProjectEnvironmentError(f"Cannot write '{path}': {error.strerror or error}.") from None
        try:
            check()
        except BaseException:
            try:
                if original is None:
                    path.unlink(missing_ok=True)
                else:
                    write_atomic(path, original)
            except OSError:
                pass
            raise

    def test_glob(self, pattern: str, files: list[str]) -> list[str]:
        """
            Files of the last discovery that an override glob matches (ui/08 section 4.4, LIMIT: no new walk).

            Parameters
            ----------
            pattern : str
                Glob.
            files : list[str]
                Relative paths of the last check.

            Returns
            ----------
            list[str]
                The matching paths.
        """
        return [path for path in files if match_glob(path, pattern)]

    # ------------------------------------------------------------------ init

    def addon_presets(self) -> tuple[Any, ...]:
        """
            Presets of the installed addons (`<addon>:<preset>`, plan 18 section 11.7), from their manifests; none
            with `--no-addons` or when the addons cannot be read (`jccs addons` reports why).

            Returns
            ----------
            tuple[Any, ...]
                The AddonPresets.
        """
        from sources.setup.addons import addon_presets

        try:
            return addon_presets(self.services)
        except JccsError:
            return ()

    def inspect(self, root: Path) -> InitInspection:
        """
            Step 1 of the wizard (ui/08 section 5.3): `inspect_init` (UIJ-07). A file written from an addon preset
            (`# Preset: <addon>:<preset>`) is untouched when it still has the bytes of that preset, as `init` decides.

            Parameters
            ----------
            root : Path
                Directory.

            Returns
            ----------
            InitInspection
                The inspection.
        """
        from dataclasses import replace

        from sources.setup.project_init import config_state

        inspection: InitInspection = inspect_init(root, self.services, self.rules())
        if inspection.state == CONFIG_EDITED and inspection.current_preset is not None and ":" in inspection.current_preset:
            presets: tuple[Any, ...] = self.addon_presets()
            if presets:
                path: Path = inspection.root / PROJECT_DIRECTORY_NAME / CONFIG_FILE_NAME
                inspection = replace(inspection, state=config_state(path, self.rules(), self.services.env, presets))
        return inspection

    def plan_init(self, answers: InitAnswers, services: Services | None = None) -> InitPlan:
        """
            Review step (ui/08 section 5.8): `plan_init` with `--dry-run` semantics, nothing written.

            Parameters
            ----------
            answers : InitAnswers
                Answers.
            services : Services | None
                Seams (default: the UI process).

            Returns
            ----------
            InitPlan
                The plan.
        """
        return plan_answers(answers, services or self.services, self.rules())

    def apply_init(self, answers: InitAnswers, reviewed: tuple[tuple[str, str, str], ...], services: Services | None = None) -> InitApplyResult:
        """
            Apply (ui/08 section 5.9, UIP-13): plan again, stop before the first write when the steps differ from the
            reviewed ones, else run `apply_actions` and report the steps done and the failure (exit 4 of the
            command).

            Parameters
            ----------
            answers : InitAnswers
                Answers.
            reviewed : tuple[tuple[str, str, str], ...]
                Signature of the reviewed plan.
            services : Services | None
                Seams (default: the UI process).

            Returns
            ----------
            InitApplyResult
                The result.
        """
        plan: InitPlan = self.plan_init(answers, services)
        if plan.signature != reviewed:
            return InitApplyResult(plan, changed=True)
        done: list[Action] = []
        try:
            apply_init(list(plan.actions), done.append)
        except ProjectEnvironmentError as error:
            failed: Action | None = plan.actions[len(done)] if len(done) < len(plan.actions) else None
            return InitApplyResult(plan, False, tuple(done), failed, error_message(error))
        return InitApplyResult(plan, False, tuple(done))

    # ------------------------------------------------------------------ presets

    def presets(self, directory: Path | None = None) -> list[PresetRow]:
        """
            Every preset (ui/08 section 6.1): `available_presets`, the data of `init --list-presets` (SETUP-34), with
            the file text and the rendered `jccs.ini`; addon presets follow, qualified (`python:pep8`, source `addon`).

            Parameters
            ----------
            directory : Path | None
                Global directory (default: from the environment).

            Returns
            ----------
            list[PresetRow]
                The presets, built-in first.
        """
        gdir: Path | None = directory if directory is not None else self.global_directory()
        rows: list[PresetRow] = []
        listing: PresetListing
        for listing in available_presets(gdir, self.addon_presets()):
            try:
                text: str = listing.path.read_text(encoding="utf-8")
            except (OSError, UnicodeDecodeError):
                text = ""
            preset: Any = listing.preset
            if preset is None:
                state: str = "shadowed" if "built-in preset" in listing.error else "invalid"
                rows.append(PresetRow(listing.name, listing.source.value, listing.path, state, f"invalid: {listing.error}", error=listing.error, text=text))
                continue
            keys: list[str] = []
            for name, section in preset.sections.items():
                for key, entry in section.entries.items():
                    keys.append(f"[{name}] {key} = {', '.join(entry.values)}" if name != "jccs" else f"{key} = {', '.join(entry.values)}")
            rows.append(PresetRow(listing.name, listing.source.value, listing.path, "default" if listing.name == DEFAULT_PRESET else "ok",
                                  preset.summary, preset.description, preset.chain, "", text, render_config_template(self.rules(), preset), tuple(keys)))
        return rows

    def load_preset_path(self, path: Path) -> PresetRow:
        """
            A preset file chosen with `Preset file...` (ui/08 section 5.4), validated at once.

            Parameters
            ----------
            path : Path
                The file.

            Returns
            ----------
            PresetRow
                The preset (with its error when invalid).
        """
        try:
            preset: Any = load_preset_file(path.resolve(), PresetSource.FILE, self.global_directory())
        except JccsError as error:
            return PresetRow(path.stem, PresetSource.FILE.value, path, "invalid", "invalid", error=error_message(error))
        return PresetRow(preset.name, PresetSource.FILE.value, path, "ok", preset.summary, preset.description, preset.chain, "",
                         path.read_text(encoding="utf-8"), render_config_template(self.rules(), preset))

    def validate_preset(self, name: str, text: str, original: str | None, existing: list[PresetRow]) -> tuple[list[Problem], str]:
        """
            Validation of the global preset editor (ui/08 section 6.2, UIP-14): the name rules, then `load_preset_file`
            on the text (the `[preset]` keys, the `jccs.ini` loader, each base of `extends`), then the binding of the
            rendering with `build_plan`.

            Parameters
            ----------
            name : str
                Name of the preset.
            text : str
                Text of the preset file.
            original : str | None
                Name of the edited preset (None for a new one).
            existing : list[PresetRow]
                Presets known.

            Returns
            ----------
            tuple[list[Problem], str]
                The problems, and the rendered `jccs.ini` ("" when invalid).
        """
        problems: list[Problem] = []
        if not PRESET_NAME_PATTERN.fullmatch(name) or name == NO_PRESET:
            problems.append(Problem(f"Invalid preset name '{name}': use lower-case letters, digits, '-' and '_' ('{NO_PRESET}' is reserved)."))
        elif any(row.name == name and row.source == PresetSource.BUILTIN.value for row in existing):
            problems.append(Problem(f"'{name}' is the name of a built-in preset, which wins: choose another name."))
        elif name != original and any(row.name == name and row.source == PresetSource.GLOBAL.value for row in existing):
            problems.append(Problem(f"A global preset named '{name}' already exists."))
        if problems:
            return problems, ""
        gdir: Path | None = self.global_directory()
        target: Path = (global_presets_directory(gdir) or Path(".")) / f"{name}{PRESET_FILE_SUFFIX}"
        extends: str = key_values(text).get("preset", {}).get("extends", ("", 0))[0]
        if extends and (extends == name or self._chain_contains(extends, name, existing)):
            return [Problem(f"The extends chain loops back to this preset ({extends} is built on {name}).")], ""
        with tempfile.TemporaryDirectory(prefix="jccs-ui-") as folder:
            temporary: Path = Path(folder) / f"{name}{PRESET_FILE_SUFFIX}"
            temporary.write_text(text, encoding="utf-8")
            try:
                preset: Any = load_preset_file(temporary, PresetSource.GLOBAL, gdir)
                rendered: str = render_config_template(self.rules(), preset)
                directory: Path = Path(folder) / PROJECT_DIRECTORY_NAME
                directory.mkdir()
                config: Any = load_config_text(rendered, str(target), directory)
                from sources.engine.plan import build_plan
                from sources.rules.catalog import RuleCatalog

                build_plan(RuleCatalog.load(), config)
            except JccsError as error:
                message: str = error_message(error).replace(str(temporary), str(target))
                return [Problem(message, getattr(error, "line", None))], ""
        return [], rendered

    @staticmethod
    def _chain_contains(start: str, name: str, existing: list[PresetRow]) -> bool:
        """
            Whether the chain of a preset contains another one (cycle check of `extends`).

            Parameters
            ----------
            start : str
                Preset named by `extends`.
            name : str
                The edited preset.
            existing : list[PresetRow]
                Presets known.

            Returns
            ----------
            bool
                True when `start` is built on `name`.
        """
        row: PresetRow | None = next((item for item in existing if item.name == start), None)
        return row is not None and name in row.chain[:-1][-PRESET_EXTENDS_DEPTH:]

    def save_preset(self, name: str, text: str, old_name: str | None) -> Path:
        """
            Write `<global>/presets/<name>.ini` (`0600`, folder created `0700`), and remove the old file of a renamed
            preset (ui/08 section 6.2).

            Parameters
            ----------
            name : str
                Name.
            text : str
                Text.
            old_name : str | None
                Previous name of a renamed preset.

            Returns
            ----------
            Path
                The file written.

            Raises
            ----------
            ProjectEnvironmentError
                No global directory, or the file cannot be written.
        """
        folder: Path | None = global_presets_directory(self.global_directory())
        if folder is None:
            raise ProjectEnvironmentError("No global directory: the preset cannot be written.", "Set JCCS_GLOBAL_DIR to an absolute path.")
        path: Path = folder / f"{name}{PRESET_FILE_SUFFIX}"
        try:
            with private_creation():
                folder.mkdir(mode=0o700, parents=True, exist_ok=True)
            write_atomic(path, text, 0o600)
            if old_name and old_name != name:
                (folder / f"{old_name}{PRESET_FILE_SUFFIX}").unlink(missing_ok=True)
        except OSError as error:
            raise ProjectEnvironmentError(f"Cannot write '{path}': {error.strerror or error}.") from None
        return path

    def delete_preset(self, name: str) -> Path:
        """
            Remove a global preset file.

            Parameters
            ----------
            name : str
                Name.

            Returns
            ----------
            Path
                The file removed.

            Raises
            ----------
            ProjectEnvironmentError
                The file cannot be removed.
        """
        folder: Path | None = global_presets_directory(self.global_directory())
        if folder is None:
            raise ProjectEnvironmentError("No global directory.")
        path: Path = folder / f"{name}{PRESET_FILE_SUFFIX}"
        try:
            path.unlink()
        except OSError as error:
            raise ProjectEnvironmentError(f"Cannot remove '{path}': {error.strerror or error}.") from None
        return path

    # ------------------------------------------------------------------ maintenance

    def maintenance(self, root: Path | None) -> MaintenanceState:
        """
            What `--clean` removes and `--clean-all` keeps (ui/08 section 7.2), through `generated_entries` which
            removes nothing (UIJ-07).

            Parameters
            ----------
            root : Path | None
                Project root.

            Returns
            ----------
            MaintenanceState
                The state.
        """
        if root is None:
            return MaintenanceState(None)
        from sources.configs.cleanup import backup_key

        directory: Path = root / PROJECT_DIRECTORY_NAME
        if not directory.is_dir():
            return MaintenanceState(root, False, key=backup_key(root))
        entries: list[CleanEntry] = []
        generated: list[Path] = generated_entries(root)
        journals: int = 0
        for path in generated:
            shown: str = str(path.relative_to(root)) if path.is_relative_to(root) else str(path)
            if path.is_dir():
                count: int = sum(1 for _ in path.iterdir())
                if path.name == JOURNAL_DIRECTORY:
                    journals = count
                    amount: str = _plural(count, "journal")
                elif path.name == LOG_DIRECTORY_NAME:
                    amount = _plural(count, "file")
                else:
                    amount = _human(_size(path))
                shown += "/"
            else:
                amount = _human(_size(path))
            description: str = GENERATED_DESCRIPTIONS.get(path.name, GENERATED_DESCRIPTIONS["cache"] if "cache" in path.name else "")
            entries.append(CleanEntry(path, shown, amount, description))
        generated_set: set[Path] = {path.resolve() for path in generated}
        kept: list[str] = []
        for entry in sorted(directory.iterdir()):
            if entry.resolve() in generated_set or entry.name in GENERATED_DESCRIPTIONS:
                continue
            if entry.name == "rules" and entry.is_dir():
                kept.append(f"rules/ ({_plural(sum(1 for _ in entry.rglob('*.ini')), 'custom rule')})")
            else:
                kept.append(entry.name + ("/" if entry.is_dir() else ""))
        return MaintenanceState(root, True, tuple(entries), tuple(kept), journals, backup_key(root))

    def clean(self, root: Path) -> str:
        """
            `--clean` (plan 05 section 10): `clean_generated`, with the message of the command.

            Parameters
            ----------
            root : Path
                Project root.

            Returns
            ----------
            str
                `cleaned <root>: ...` or `nothing to clean in <root>`.
        """
        removed: list[Path] = clean_generated(root)
        if not removed:
            return f"nothing to clean in {root}"
        return f"cleaned {root}: " + ", ".join(str(path.relative_to(root)) if path.is_relative_to(root) else str(path) for path in removed)

    def write_baseline(self, root: Path, target: str) -> str:
        """
            `check --baseline-write <target>` (plan 36, POLISH-03): a full check of the project without baseline, then
            every finding a baseline may hold written to the file; a crashed or timed-out run writes nothing.

            Parameters
            ----------
            root : Path
                Project root.
            target : str
                Baseline file, relative to the root.

            Returns
            ----------
            str
                `baseline written to <target>: <n> finding(s)`.

            Raises
            ----------
            RuntimeError
                The check crashed: no file is written.
        """
        from sources.engine.api import CheckOptions, check_project
        from sources.enums import ExitCode
        from sources.insights.baseline import write_baseline

        report: Any = check_project(root, CheckOptions())
        if report.outcome.exit_code in (ExitCode.INTERNAL, ExitCode.TIMEOUT):
            raise RuntimeError(f"the check did not finish ({report.outcome.reason}): {target} is not written")
        count: int = write_baseline(root / target, report)
        return f"baseline written to {target}: {count} finding(s)"

    def format_preview(self, root: Path) -> Any:
        """
            `format --diff` (plan 34, EDIT-05): the layout fixes of the project computed in memory, nothing written.

            Parameters
            ----------
            root : Path
                Project root.

            Returns
            ----------
            FormatRun
                What `format` would change (`sources/subcommands/format/handler.py`).
        """
        from sources.engine.api import CheckOptions, check_project
        from sources.subcommands.format.handler import format_report

        return format_report(check_project(root, CheckOptions()), False)

    def format_write(self, run: Any) -> str:
        """
            `format` once its preview is accepted: the changed files are written with a fix journal; a file edited
            since the preview is not written.

            Parameters
            ----------
            run : FormatRun
                The preview (`format_preview`).

            Returns
            ----------
            str
                `formatted <n> file(s) (undo with check --rollback <id>)`.

            Raises
            ----------
            RuntimeError
                A file could not be written (the others are).
        """
        from sources.subcommands.format.handler import write_format

        journal_id, written, failed = write_format(run)
        if failed:
            raise RuntimeError("; ".join(f"{path}: {problem}" for path, problem in failed))
        return f"formatted {len(written)} file(s)" + (f" (undo with check --rollback {journal_id})" if journal_id is not None else "")

    def clean_all(self, root: Path) -> str:
        """
            `--clean-all` once confirmed (plan 05 section 10): `backup_project` then `remove_project_directory`; a
            backup failure removes nothing.

            Parameters
            ----------
            root : Path
                Project root.

            Returns
            ----------
            str
                The messages of the command.

            Raises
            ----------
            ProjectEnvironmentError
                No global directory, or the backup or the removal failed.
        """
        directory: Path = root / PROJECT_DIRECTORY_NAME
        if not directory.exists() and not directory.is_symlink():
            return f"nothing to clean in {root}"
        folder: Path | None = global_directory(self.services.env)
        if folder is None:
            raise ProjectEnvironmentError("--clean-all needs the global directory, and neither HOME nor JCCS_GLOBAL_DIR is set.", "Set JCCS_GLOBAL_DIR to an absolute path.")
        backup: ProjectBackup | None = backup_project(root, folder)
        remove_project_directory(root)
        lines: list[str] = []
        if backup is not None:
            lines.append(f"saved {directory} to {backup.path}")
        lines.append(f"removed {directory}")
        if backup is not None:
            lines.append(f"restore it with: jccs --restore {backup.key.rsplit('-', 1)[0]}")
        return "; ".join(lines)

    def backups(self) -> list[BackupRow]:
        """
            Every `<global>/backups/<key>/<stamp>/` folder, newest first per key (ui/08 section 7.4).

            Returns
            ----------
            list[BackupRow]
                The backups.
        """
        directory: Path | None = self.global_directory()
        folder: Path | None = directory / PROJECT_BACKUPS_DIRECTORY_NAME if directory is not None else None
        rows: list[BackupRow] = []
        if folder is None or not folder.is_dir():
            return rows
        for key_folder in sorted(path for path in folder.iterdir() if path.is_dir()):
            stamps: list[Path] = sorted((path for path in key_folder.iterdir() if path.is_dir()), reverse=True)
            for index, stamp in enumerate(stamps):
                try:
                    origin: str = (stamp / BACKUP_ORIGIN_FILE_NAME).read_text(encoding="utf-8").strip()
                except (OSError, UnicodeDecodeError):
                    origin = ""
                files: tuple[str, ...] = tuple(sorted(str(path.relative_to(stamp)) for path in stamp.rglob("*") if path.is_file() and path.name != BACKUP_ORIGIN_FILE_NAME))
                rows.append(BackupRow(key_folder.name, stamp.name, stamp, origin, files, _size(stamp), index == 0))
        return rows

    def retention_note(self, key: str, rows: list[BackupRow]) -> str:
        """
            Note of `--clean-all` when a new backup removes the oldest one (PROJECT_BACKUP_RETENTION).

            Parameters
            ----------
            key : str
                Backup key of the project.
            rows : list[BackupRow]
                Known backups.

            Returns
            ----------
            str
                The note ("" when nothing is removed).
        """
        own: list[BackupRow] = [row for row in rows if row.key == key]
        if len(own) + 1 <= PROJECT_BACKUP_RETENTION:
            return ""
        oldest: str = min(row.stamp for row in own)
        return f"Each project keeps its last {PROJECT_BACKUP_RETENTION} backups; the oldest ({oldest}) is removed."

    def restore(self, key: str, root: Path) -> str:
        """
            `--restore <key>`: the latest backup of the key into the `.JCCS` of the root (UIP-16).

            Parameters
            ----------
            key : str
                Full backup key (never ambiguous, ui/08 section 7.4).
            root : Path
                Project root.

            Returns
            ----------
            str
                The message of the command.

            Raises
            ----------
            JccsError
                No backup, or the files cannot be copied.
        """
        directory: Path | None = global_directory(self.services.env)
        if directory is None:
            raise ProjectEnvironmentError("--restore needs the global directory, and neither HOME nor JCCS_GLOBAL_DIR is set.", "Set JCCS_GLOBAL_DIR to an absolute path.")
        backup: ProjectBackup = find_backup(directory, key)
        restored: list[Path] = restore_project(backup, root)
        message: str = f"restored {', '.join(str(path.relative_to(root)) for path in restored)} from {backup.path}"
        if backup.origin and Path(backup.origin) != root.resolve():
            message += f"; note: the backup was made from {backup.origin}"
        return message

    def delete_backups(self, name: str) -> str:
        """
            `--clean-backups <key|all>` once confirmed.

            Parameters
            ----------
            name : str
                Full key or ALL_BACKUPS.

            Returns
            ----------
            str
                The message of the command.

            Raises
            ----------
            JccsError
                No backup has this name, or a backup cannot be removed.
        """
        directory: Path | None = global_directory(self.services.env)
        if directory is None:
            raise ProjectEnvironmentError("--clean-backups needs the global directory, and neither HOME nor JCCS_GLOBAL_DIR is set.", "Set JCCS_GLOBAL_DIR to an absolute path.")
        keys: list[str] = backup_keys_to_remove(directory, name)
        if not keys:
            return "no backup to remove"
        count: int = count_backups(directory, keys)
        remove_backups(directory, keys)
        target: str = _plural(len(keys), "project") if name == ALL_BACKUPS else keys[0]
        return f"removed {_plural(count, 'backup')} of {target}"

    # ------------------------------------------------------------------ paths

    def paths(self, root: Path | None) -> PathsResult:
        """
            Rows of Paths (ui/08 section 8, UIP-17): `project_paths` in `--paths` order, then the global locations.

            Parameters
            ----------
            root : Path | None
                Project root.

            Returns
            ----------
            PathsResult
                The rows.
        """
        rows: list[PathRow] = []
        error: str = ""
        text: str = ""
        if root is not None:
            try:
                entries: list[tuple[str, Path | str]] = project_paths(root)
            except JccsError as failure:
                error = error_message(failure)
                entries = []
            text = "\n".join(f"{name}: {path}" for name, path in entries)
            for name, path in entries:
                if isinstance(path, Path):
                    rows.append(PathRow(name, path, str(path), _state(path), "project"))
                else:
                    rows.append(PathRow(name, None, path, path, "project"))
        directory: Path | None = self.global_directory()
        if directory is not None:
            for name, relative in GLOBAL_PATH_ROWS:
                path = directory / relative if relative else directory
                rows.append(PathRow(name, path, str(path), _state(path, name), "global"))
        update: Path | None = self._update_state()
        if update is not None:
            rows.append(PathRow("update_state", update, str(update), _state(update), "global"))
        return PathsResult(tuple(rows), error, text)

    def _update_state(self) -> Path | None:
        """
            File of the update check state (plan 12 section 8), None when unknown.

            Returns
            ----------
            Path | None
                The file.
        """
        env: Mapping[str, str] = self.services.env
        base: str = env.get("XDG_STATE_HOME", "") or (str(Path(env["HOME"]) / ".local" / "state") if env.get("HOME") else "")
        return Path(base) / "jccs" / "update.json" if base else None


def _section_at(text: str, line: int | None) -> str | None:
    """
        Section holding a line of a text.

        Parameters
        ----------
        text : str
            The text.
        line : int | None
            1-based line.

        Returns
        ----------
        str | None
            The section, None before the first header or without a line.
    """
    if line is None:
        return None
    current: str | None = None
    for number, content in enumerate(text.splitlines(), start=1):
        if number > line:
            break
        match: re.Match[str] | None = SECTION_HEADER_PATTERN.fullmatch(content)
        if match is not None:
            current = match.group(1).strip()
    return current


def _state(path: Path, name: str = "") -> str:
    """
        State column of Paths: `dir`, `file  2.1 KiB`, `absent`, `unreadable`, with a cheap count (one `scandir`).

        Parameters
        ----------
        path : Path
            The entry.
        name : str
            Row name (counts of presets and backups).

        Returns
        ----------
        str
            The state.
    """
    try:
        if path.is_dir():
            if not os.access(path, os.R_OK | os.X_OK):
                return "unreadable"
            entries: list[os.DirEntry[str]] = list(os.scandir(path))
            if name == "presets":
                return f"dir  {_plural(sum(1 for entry in entries if entry.name.endswith(PRESET_FILE_SUFFIX)), 'preset')}"
            if name == "backups":
                return f"dir  {_plural(len(entries), 'key')}"
            if name == "global_directory":
                return f"dir  {oct(path.stat().st_mode & 0o777)[2:].zfill(4)}"
            return f"dir  {len(entries)} {'entry' if len(entries) == 1 else 'entries'}" if entries else "dir"
        if path.is_file():
            if not os.access(path, os.R_OK):
                return "unreadable"
            return f"file  {_human(path.stat().st_size)}"
    except OSError:
        return "unreadable"
    return "absent"


def missing_project(root: Path | None) -> bool:
    """
        Whether an open project root no longer exists (ui/08 section 2.4, ui/10 E41).

        Parameters
        ----------
        root : Path | None
            Project root.

        Returns
        ----------
        bool
            True when the root is gone.
    """
    return root is not None and not root.is_dir()

