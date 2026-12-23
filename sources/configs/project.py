import difflib
import os
import re
from collections.abc import Iterable, Mapping
from configparser import ConfigParser, Error as ConfigParserError
from dataclasses import dataclass, field
from pathlib import Path
from types import MappingProxyType
from typing import TYPE_CHECKING, Any

from jarbin_toolkit_config import Config, ConfigFileNotFoundJError, ConfigRuntimeJError
from jarbin_toolkit_error import JException

from sources.constants import (
    ADDON_SECTION_PREFIX,
    ADDONS_KEYS,
    BUILTIN_RULESETS_DIRECTORY,
    CACHE_DISABLED,
    CHECK_KEY_PREFIX,
    CHECK_SETTING_KEYS,
    CONFIG_FILE_NAME,
    CONFIG_SECTION_SCHEMAS,
    DEFAULT_CACHE_DIRECTORY,
    DEFAULT_CUSTOM_PREFIX,
    DEFAULT_HISTORY_LIMIT,
    FILES_NONE,
    FILES_SECTION,
    FIXED_SECTIONS,
    GIT_MARKER,
    GLOBAL_ADDONS_KEYS,
    GLOBAL_UPDATE_KEYS,
    GLOBAL_SECTIONS,
    IDENTIFIER_PATTERN,
    HISTORY_KEYS,
    JCCS_KEYS,
    JOURNAL_DIRECTORY,
    LIMITS_KEYS,
    LIST_VALUE_INDENT,
    PROJECT_GITIGNORE_HEADER,
    UI_KEYS,
    WATCH_KEYS,
    LOG_DIRECTORY_NAME,
    MIGRATION_GUIDE,
    MIN_PROJECT_CONFIG_VERSION,
    OVERRIDE_KEYS,
    OVERRIDE_SECTION_PREFIX,
    PATHS_KEYS,
    PROGRAM_VERSION,
    PROJECT_DIRECTORY_NAME,
    PROJECT_GITIGNORE,
    RULE_SECTION_PREFIX,
    RULE_SETTING_KEYS,
    RULES_KEYS,
    RULESETS_KEYS,
    SUPPRESSION_NATIVE_ALL,
    SUPPRESSION_NATIVE_NONE,
    SUPPRESSIONS_KEYS,
    VANILLA_LANGUAGES,
)
from sources.configs.legacy import current_config_path, rename_legacy_config
from sources.enums import SeverityLevel, SuppressionPolicy
from sources.errors.base import JccsError
from sources.errors.config import ConfigError, ProjectConfigError
from sources.errors.environment import ProjectEnvironmentError
from sources.errors.internal import InternalError
from sources.errors.usage import UsageError, ValueConversionError
from sources.rules.arguments import ArgumentSpec
from sources.utils.versions import check_constraint

if TYPE_CHECKING:
    from sources.configs.preset import Preset, PresetEntry, PresetSection


@dataclass(frozen=True, slots=True)
class RuleSettings:
    """
        Content of one `[rule:<id>]` section.
        (dataclass)

        Attributes
        ----------
        rule_id : str
            Rule ID or alias as written.
        enabled : bool | None
            Forced state, or None.
        severity : SeverityLevel | None
            Severity override, or None.
        include : tuple[str, ...]
            Only check files matching these globs.
        exclude : tuple[str, ...]
            Never check files matching these globs.
        check_enabled : Mapping[str, bool]
            Per-check state overrides.
        check_severity : Mapping[str, SeverityLevel]
            Per-check severity overrides.
        arguments : Mapping[str, str]
            Raw argument values (typed later with the rule argument specs).
        suppressible : bool | None
            `suppressible = false` keeps inline directives from suppressing the rule (plan 25, section 10.2); None
            when not set.
    """

    rule_id: str
    enabled: bool | None = None
    severity: SeverityLevel | None = None
    include: tuple[str, ...] = ()
    exclude: tuple[str, ...] = ()
    check_enabled: Mapping[str, bool] = field(default_factory=lambda: MappingProxyType({}))
    check_severity: Mapping[str, SeverityLevel] = field(default_factory=lambda: MappingProxyType({}))
    arguments: Mapping[str, str] = field(default_factory=lambda: MappingProxyType({}))
    suppressible: bool | None = None


@dataclass(frozen=True, slots=True)
class PathOverride:
    """
        Content of one `[override:<glob>]` section.
        (dataclass)

        Attributes
        ----------
        glob : str
            Files the override applies to.
        enable : tuple[str, ...]
            Selectors enabled for those files.
        disable : tuple[str, ...]
            Selectors disabled for those files.
    """

    glob: str
    enable: tuple[str, ...] = ()
    disable: tuple[str, ...] = ()


@dataclass(frozen=True, slots=True)
class SeverityLimits:
    """
        Content of the `[limits]` section: findings tolerated per severity before an external grader (the Epitech
        automated tests) rejects the project (plan 05, section 4.6).
        (dataclass)

        Attributes
        ----------
        name : str
            Name of the grader, shown in the verdict ("" when not set).
        maxima : Mapping[SeverityLevel, int]
            Tolerated findings of each limited severity; a severity without a limit is absent.
    """

    name: str = ""
    maxima: Mapping[SeverityLevel, int] = field(default_factory=lambda: MappingProxyType({}))

    @property
    def active(self) -> bool:
        """
            Whether at least one severity has a limit.

            Returns
            ----------
            bool
                True when the verdict includes the limits.
        """
        return bool(self.maxima)


@dataclass(frozen=True, slots=True)
class SuppressionSettings:
    """
        Content of the `[suppressions]` section (plan 25, section 10.1); every value is None when the file does not
        set it.
        (dataclass)

        Attributes
        ----------
        policy : SuppressionPolicy | None
            Which directives are honoured (None: allow).
        native : tuple[str, ...] | None
            Native tools honoured, `all` or `none` as written (None: all).
        unused : str | None
            Severity of `jccs/unused-suppression`, or `off` (None: info).
    """

    policy: SuppressionPolicy | None = None
    native: tuple[str, ...] | None = None
    unused: str | None = None


@dataclass(frozen=True, slots=True)
class WatchConfig:
    """
        Content of a `[watch]` section (plan 05, section 4.7): every value is None when the file does not set it, so
        that the flag, then the project, then the global config, then the default decide (plan 14, section 4.1).
        (dataclass)

        Attributes
        ----------
        interval : float | None
            Seconds between two polls.
        debounce : float | None
            Quiet seconds before a run.
        clear : bool | None
            Whether the screen is cleared before each run.
        notify : bool | None
            Whether desktop notifications are sent.
        notify_on : str | None
            When to notify (`change`, `new`, `always`).
    """

    interval: float | None = None
    debounce: float | None = None
    clear: bool | None = None
    notify: bool | None = None
    notify_on: str | None = None


def read_watch_section(reader: "_ConfigReader") -> WatchConfig:
    """
        Read the `[watch]` section of a project or global config.

        Parameters
        ----------
        reader : _ConfigReader
            The config.

        Returns
        ----------
        WatchConfig
            The values (None when not set).

        Raises
        ----------
        ProjectConfigError
            A value is invalid.
    """
    values: dict[str, Any] = {spec.name: reader.typed("watch", spec) for spec in WATCH_KEYS}
    return WatchConfig(**values)


@dataclass(frozen=True, slots=True)
class UiConfig:
    """
        The `[ui]` section of the global config (plan 05 section 12.2): settings of `jccs ui`. Every value is None
        when the file does not set it.
        (dataclass)

        Attributes
        ----------
        theme : str | None
            Colour theme name.
        mouse : bool | None
            Whether the mouse is used.
        keys : str | None
            Custom key bindings, `action:key` pairs separated by commas (ui/01 UIN-03).
        bell : bool | None
            Whether the bell rings on job failures and PASSED to FAILED.
        symbols : str | None
            Symbol set (`auto`, `unicode`, `ascii`).
        animations : bool | None
            Whether drawers and scrolling are animated.
    """

    theme: str | None = None
    mouse: bool | None = None
    keys: str | None = None
    bell: bool | None = None
    symbols: str | None = None
    animations: bool | None = None


@dataclass(frozen=True, slots=True)
class ProjectConfig:
    """
        The resolved project configuration (`.JCCS/jccs.ini`, or the defaults).
        (dataclass)

        Attributes
        ----------
        source : str | None
            Config file the values come from (None for the defaults).
        directory : Path | None
            JCCS directory (custom rules and relative paths are resolved against it).
        version : int
            Schema version of the file.
        min_jccs_version : str
            Oldest JCCS version able to check the project.
        include : tuple[str, ...]
            Only analyse files matching these globs.
        exclude : tuple[str, ...]
            Files removed from the project.
        max_file_size : int
            Size cap of loaded files, in bytes.
        use_gitignore : bool
            Whether git-ignored files are skipped.
        fail_on : SeverityLevel
            Lowest failing severity.
        max_errors : int
            Tolerated failing findings.
        strict_heuristics : bool
            Whether heuristic checks may fail the run.
        cache : bool
            Whether the result cache is used (plan 09, section 6).
        cache_dir : Path
            Result cache directory as written; a relative path is resolved against the project root
            (`cache_directory`).
        history : bool
            Whether check runs are recorded in the history (plan 13, section 4.1).
        explain : bool
            Whether `check` explains the shown diagnostics by default (plan 15, section 9.1).
        group_by : str
            Blocks of the text report by default (`file`, `rule`, `severity`; plan 08, section 4.4).
        baseline : str
            Baseline file of known findings hidden on every check, relative to the project root, or "" for none
            (plan 32, TEAM-01).
        editorconfig : bool
            Whether `.editorconfig` sets the rule arguments that declare a property (plan 36, POLISH-04).
        rename_public : bool
            Whether unsafe renames may change public names (plan 37, HARDEN-02).
        max_memory : int | None
            `[jccs] max_memory` in bytes, or None for no limit (plan 38, MEM-07).
        history_limit : int | None
            `[history] limit`, or None when the file does not set it.
        rules_dir : str
            Custom rules directory, relative to the JCCS directory.
        enable : tuple[str, ...]
            Selectors enabled on top of the stable rules.
        disable : tuple[str, ...]
            Selectors disabled.
        custom_prefix : str
            Prefix of the codes of custom rules (`[rules] custom_prefix`).
        rulesets : Mapping[str, str]
            `[rulesets]` (then `--ruleset`): set per language as written (bare or qualified), validated when the
            plan is built.
        rules : Mapping[str, RuleSettings]
            Per-rule settings, by rule ID or alias as written.
        overrides : tuple[PathOverride, ...]
            Path-scoped overrides, in file order.
        limits : SeverityLimits
            `[limits]`: findings tolerated per severity before an external grader rejects the project.
        watch : WatchConfig
            `[watch]`: settings of `jccs watch`.
        suppressions : SuppressionSettings
            `[suppressions]`: inline suppression policy (plan 25).
        languages : tuple[str, ...]
            `[jccs] languages`: languages whose files are checked (empty: every loaded language).
        addons : tuple[str, ...]
            `[addons] enable`: addons the project needs, with their constraints (normalised, `python>=1.0`).
        addon_settings : Mapping[str, Mapping[str, Any]]
            `[addon:<name>]` values by addon: typed when the configuration is bound to the loaded addons, raw strings
            otherwise.
        files : tuple[tuple[str, str], ...]
            `[files]` entries as (glob, value), in file order: value is a language, `<language>:<kind>` or `none`.
        addons_bound : bool
            Whether the addon parts were validated against the loaded addons (second phase, CFG-22).
    """

    source: str | None = None
    directory: Path | None = None
    version: int = 1
    min_jccs_version: str = ""
    include: tuple[str, ...] = ()
    exclude: tuple[str, ...] = ()
    max_file_size: int = 1048576
    use_gitignore: bool = True
    fail_on: SeverityLevel = SeverityLevel.MINOR
    max_errors: int = 0
    strict_heuristics: bool = False
    cache: bool = True
    cache_dir: Path = Path(DEFAULT_CACHE_DIRECTORY)
    history: bool = True
    history_limit: int | None = None
    explain: bool = False
    group_by: str = "file"
    baseline: str = ""
    editorconfig: bool = True
    rename_public: bool = False
    max_memory: int | None = None
    rules_dir: str = "rules"
    enable: tuple[str, ...] = ()
    disable: tuple[str, ...] = ()
    custom_prefix: str = DEFAULT_CUSTOM_PREFIX
    rulesets: Mapping[str, str] = field(default_factory=lambda: MappingProxyType({}))
    rules: Mapping[str, RuleSettings] = field(default_factory=lambda: MappingProxyType({}))
    overrides: tuple[PathOverride, ...] = ()
    limits: SeverityLimits = SeverityLimits()
    watch: WatchConfig = WatchConfig()
    suppressions: SuppressionSettings = SuppressionSettings()
    languages: tuple[str, ...] = ()
    addons: tuple[str, ...] = ()
    addon_settings: Mapping[str, Mapping[str, Any]] = field(default_factory=lambda: MappingProxyType({}))
    files: tuple[tuple[str, str], ...] = ()
    addons_bound: bool = False

    @property
    def custom_rules_directory(self) -> Path | None:
        """
            Directory of the custom rules.

            Returns
            ----------
            Path | None
                The directory, or None without a JCCS directory.
        """
        return self.directory / self.rules_dir if self.directory is not None else None

    def cache_directory(self, root: Path) -> Path:
        """
            Result cache directory of the project, whether or not the cache is enabled.

            Parameters
            ----------
            root : Path
                Project root.

            Returns
            ----------
            Path
                `cache_dir`, resolved against the root when relative.
        """
        return root / self.cache_dir


def require_root_directory(start: Path) -> None:
    """
        Refuse a `-r` / `--root` that is not a directory: a file gets its own message (plan 37, HARDEN-32).

        Parameters
        ----------
        start : Path
            The root given on the command line, resolved against the working directory.

        Returns
        ----------
        None
            Nothing.

        Raises
        ----------
        UsageError
            The root is a file.
        ProjectEnvironmentError
            The root does not exist.
    """
    if start.is_dir():
        return
    if start.exists():
        raise UsageError(f"'{start}' is a file, not a directory: give its folder with -r, or the file as a path.")
    raise ProjectEnvironmentError(f"Root directory '{start}' does not exist.")


def find_project_root(start: Path) -> Path:
    """
        Find the project root (plan 05, section 5): walking up from `start`, the first directory holding a `.JCCS`
        directory; the search stops at the root of the enclosing git repository, which is the project root when
        no `.JCCS` was found below it; without a repository, `start` itself. The `.jccs.ini` of a JCCS 3.1.0 project
        found there is renamed to `jccs.ini` (`rename_legacy_config`, until 4.0.0).

        Parameters
        ----------
        start : Path
            Directory where the search starts.

        Returns
        ----------
        Path
            The project root (absolute).
    """
    start = start.resolve()
    for directory in (start, *start.parents):
        if (directory / PROJECT_DIRECTORY_NAME).is_dir():
            try:
                rename_legacy_config(directory / PROJECT_DIRECTORY_NAME)
            except JccsError:
                pass  # The config load that follows reports it.
            return directory
        if (directory / GIT_MARKER).exists():
            return directory
    return start


def _comment_block(text: str) -> list[str]:
    """
        Turn a description into comment lines.

        Parameters
        ----------
        text : str
            The description.

        Returns
        ----------
        list[str]
            Lines starting with "# ".
    """
    return [f"# {line}" for line in text.split("\n")]


def default_text(spec: ArgumentSpec) -> str:
    """
        Text of a default value as written in an INI file.

        Parameters
        ----------
        spec : ArgumentSpec
            The value specification.

        Returns
        ----------
        str
            The text ("" for no value).
    """
    value: Any = spec.default
    if value is None:
        return ""
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, (tuple, frozenset)):
        return ", ".join(sorted(str(item) for item in value)) if isinstance(value, frozenset) else ", ".join(str(item) for item in value)
    if hasattr(value, "pattern"):
        return value.pattern
    if hasattr(value, "lines"):
        return ""
    return str(value)


def _value_lines(key: str, values: tuple[str, ...]) -> list[str]:
    """
        Lines of one `key = value` entry as a preset wrote it: the text after `=`, then one indented line per
        continuation line.

        Parameters
        ----------
        key : str
            The key.
        values : tuple[str, ...]
            Text after `=` (may be empty), then the continuation lines.

        Returns
        ----------
        list[str]
            The lines.
    """
    first: str = values[0] if values else ""
    return [f"{key} = {first}" if first else f"{key} =", *(f"{LIST_VALUE_INDENT}{line}" for line in values[1:])]


def _preset_section_lines(section: "PresetSection") -> list[str]:
    """
        Lines of a preset section copied as is (`[rule:<id>]`, `[override:<glob>]`): its comments, its header, then
        each key with its comments.

        Parameters
        ----------
        section : PresetSection
            The section.

        Returns
        ----------
        list[str]
            The lines, ending with a blank line.
    """
    lines: list[str] = [*section.comments, f"[{section.name}]"]
    for entry in section.entries.values():
        lines.extend(entry.comments)
        lines.extend(_value_lines(entry.key, entry.values))
    lines.append("")
    return lines


def _enable_entry(given: "PresetSection | None", addons: tuple[str, ...]) -> "PresetEntry | None":
    """
        `[addons] enable` of a preset that enables addons (plan 18, section 7.5): the entries the preset writes, then
        every addon of its chain that they do not name yet, on one line.

        Parameters
        ----------
        given : PresetSection | None
            `[addons]` section of the preset, or None.
        addons : tuple[str, ...]
            Addons the preset enables.

        Returns
        ----------
        PresetEntry | None
            The entry, or None when the preset enables no addon (its own entry, if any, is then written as is).
    """
    from sources.constants import ADDON_REQUIREMENT_PATTERN
    from sources.configs.preset import PresetEntry

    entry: PresetEntry | None = given.entries.get("enable") if given is not None else None
    if not addons:
        return entry
    items: list[str] = [item.strip() for value in (entry.values if entry is not None else ()) for item in value.split(",") if item.strip()]
    named: set[str] = {match.group("name") for item in items if (match := ADDON_REQUIREMENT_PATTERN.fullmatch(item))}
    items.extend(name for name in addons if name not in named)
    return PresetEntry("enable", (", ".join(items),), entry.comments if entry is not None else (), entry.line if entry is not None else 0)


def _addon_lines(preset: "Preset | None") -> list[str]:
    """
        `[addon:<name>]` blocks of a new `jccs.ini` (plan 18, section 7.3): for each addon the preset enables, its
        section as the preset writes it, else a commented block with each key, its description and its default;
        then the other `[addon:<name>]` sections of the preset.

        Parameters
        ----------
        preset : Preset | None
            The preset, or None.

        Returns
        ----------
        list[str]
            The lines (none for a vanilla preset).
    """
    if preset is None:
        return []
    lines: list[str] = []
    written: set[str] = set()
    for name, specs in preset.addon_settings:
        section: PresetSection | None = preset.sections.get(ADDON_SECTION_PREFIX + name)
        written.add(ADDON_SECTION_PREFIX + name)
        if section is not None:
            lines.extend(_preset_section_lines(section))
            continue
        lines.append(f"# [{ADDON_SECTION_PREFIX}{name}]")
        for spec in specs:
            lines.extend(_comment_block(spec.description))
            lines.append(f"# {spec.name} = {default_text(spec)}".rstrip())
        if not specs:
            lines.append("# (no settings)")
        lines.append("")
    for name, section in preset.sections.items():
        if name.startswith(ADDON_SECTION_PREFIX) and name not in written:
            lines.extend(_preset_section_lines(section))
    return lines


def _preset_languages(sections: Mapping[str, "PresetSection"]) -> frozenset[str] | None:
    """
        Languages a preset restricts the project to (`[jccs] languages`; plan 37, HARDEN-40).

        Parameters
        ----------
        sections : Mapping[str, PresetSection]
            Sections of the preset.

        Returns
        ----------
        frozenset[str] | None
            The languages, or None when the preset does not restrict them.
    """
    section: PresetSection | None = sections.get("jccs")
    entry = section.entries.get("languages") if section is not None else None
    if entry is None:
        return None
    names: frozenset[str] = frozenset(item for value in entry.values for item in re.split(r"[,\s]+", value) if item)
    return names or None


def render_config_template(rules: Iterable[Any] = (), preset: "Preset | None" = None) -> str:
    """
        Text of a new `jccs.ini`: every key with its documented default, and one commented `[rule:<id>]`
        block per known rule listing its arguments and default values. With a preset (plan 16, section 2.3), its
        name and description go in the header, its values and comments replace the defaults of the keys it sets,
        and its `[rule:<id>]` and `[override:<glob>]` sections are written as active sections. A preset of an addon
        adds its addons to `[addons] enable` and writes one `[addon:<name>]` block per addon (plan 18, section 7.3).

        Parameters
        ----------
        rules : Iterable[Any]
            Known rules (RuleDefinition), listed as commented examples.
        preset : Preset | None
            Preset to apply, or None for the built-in defaults.

        Returns
        ----------
        str
            The file content.
    """
    lines: list[str] = [
        "# JCCS project configuration (read with jarbin-toolkit-config).",
        "# Generated by JCCS when the .JCCS directory was created; edit it freely.",
        "# An empty value means \"not set\": the documented default applies.",
        "# Lists: one item per indented line, or comma-separated on one line.",
        "# Write a literal % as %% (configparser syntax).",
    ]
    sections: Mapping[str, PresetSection] = preset.sections if preset is not None else {}
    if preset is not None:
        lines.append(f"# Preset: {preset.name} (jccs init --preset {preset.name}).")
        if len(preset.chain) > 1:
            lines.append(f"# Built on: {', '.join(preset.chain[:-1])}.")
        lines.extend(_comment_block(preset.description) if preset.description else [])
    lines.append("")
    for section, specs in FIXED_SECTIONS.items():
        given: PresetSection | None = sections.get(section)
        lines.extend(given.comments if given is not None else ())
        lines.append(f"[{section}]")
        for spec in specs:
            lines.extend(_comment_block(spec.description))
            if spec.choices:
                lines.append("# One of: " + ", ".join(spec.choices) + ".")
            entry = given.entries.get(spec.name) if given is not None else None
            if section == "addons" and spec.name == "enable" and preset is not None:
                entry = _enable_entry(given, preset.addons)
            if entry is not None:
                lines.extend(entry.comments)
                lines.extend(_value_lines(spec.name, entry.values))
            else:
                lines.append(f"{spec.name} = {default_text(spec)}".rstrip() if default_text(spec) else f"{spec.name} =")
        known: set[str] = {spec.name for spec in specs}
        for name, entry in (given.entries.items() if given is not None else ()):
            # Keys the section declares for addons only (`[rulesets] sample = strict` of an addon preset).
            if name not in known:
                lines.extend(entry.comments)
                lines.extend(_value_lines(name, entry.values))
        lines.append("")
    lines.extend([
        "# Per-rule settings. Uncomment a block to change a rule. Universal keys:",
        "#   enabled = true|false, severity = info|minor|major|fatal, include = <globs>, exclude = <globs>,",
        "#   check.<check_id>.enabled = true|false, check.<check_id>.severity = <level>,",
        "# plus the rule arguments listed with their default values.",
        "",
    ])
    set_rules: set[str] = set()
    for name, section_value in sections.items():
        if name.startswith(RULE_SECTION_PREFIX):
            set_rules.add(name[len(RULE_SECTION_PREFIX):])
            lines.extend(_preset_section_lines(section_value))
    languages: frozenset[str] | None = _preset_languages(sections)
    for rule in rules:
        if set_rules & set(getattr(rule, "selectors", (rule.id,))):
            continue
        if languages is not None and getattr(rule, "language", None) not in languages:
            # A preset for other languages (`languages = python`) leaves out the blocks of rules it never runs.
            continue
        lines.append(f"# [rule:{rule.id}]")
        lines.append(f"# ({rule.code}, {rule.severity}, {rule.status}) {rule.title}")
        for name, spec in rule.arguments.items():
            lines.append(f"# {name} = {default_text(spec)}".rstrip())
        lines.append("")
    lines.extend([
        "# Path-scoped overrides: [override:<glob>] with enable / disable selectors. Example:",
        "# [override:tests/**]",
        "# disable = jccs:epitech/functions/*",
        "",
    ])
    for name, section_value in sections.items():
        if name.startswith(OVERRIDE_SECTION_PREFIX):
            lines.extend(_preset_section_lines(section_value))
    if FILES_SECTION in sections:
        lines.extend(_preset_section_lines(sections[FILES_SECTION]))
    lines.extend([
        "# Language of files whose kind is ambiguous or unknown: [files] with <glob> = <language>, <language>:<kind>",
        "# or none (the files stay in the project but no language checks them). Example:",
        "# [files]",
        "# *.inl = c:header",
        "# build/generated/*.c = none",
        "",
        "# Settings of an enabled addon: [addon:<name>] with the keys its manifest declares (jccs addons --show <name>).",
        "",
    ])
    lines.extend(_addon_lines(preset))
    return "\n".join(lines)


def _upgrade_gitignore(path: Path) -> None:
    """
        Add the entries of PROJECT_GITIGNORE missing from a `.JCCS/.gitignore` generated by an older JCCS. A file
        that does not start with the generated header was written by the user and is left untouched.

        Parameters
        ----------
        path : Path
            The `.JCCS/.gitignore` file.

        Returns
        ----------
        None
            Nothing.

        Raises
        ----------
        OSError
            The file cannot be read or written.
    """
    text: str = path.read_text(encoding="utf-8")
    if not text.startswith(PROJECT_GITIGNORE_HEADER):
        return
    present: set[str] = {line.strip() for line in text.splitlines()}
    missing: list[str] = [line for line in PROJECT_GITIGNORE.splitlines()[1:] if line not in present]
    if missing:
        separator: str = "" if text.endswith("\n") else "\n"
        path.write_text(text + separator + "".join(f"{line}\n" for line in missing), encoding="utf-8")


def ensure_project_directory(root: Path, rules: Iterable[Any] = ()) -> Path:
    """
        Create the `.JCCS` directory of a project when it does not exist yet: config file (with every key),
        custom rules directory and `.gitignore`. An existing directory is used as is (missing parts are added,
        nothing is overwritten).

        Parameters
        ----------
        root : Path
            Project root.
        rules : Iterable[Any]
            Known rules, listed as commented examples in a new config file.

        Returns
        ----------
        Path
            The JCCS directory.

        Raises
        ----------
        ProjectEnvironmentError
            The directory or its files cannot be created.
    """
    directory: Path = root / PROJECT_DIRECTORY_NAME
    rename_legacy_config(directory)
    try:
        directory.mkdir(exist_ok=True)
        (directory / "rules").mkdir(exist_ok=True)
        config_path: Path = directory / CONFIG_FILE_NAME
        if not config_path.exists():
            config_path.write_text(render_config_template(rules), encoding="utf-8")
        gitignore: Path = directory / ".gitignore"
        if not gitignore.exists():
            gitignore.write_text(PROJECT_GITIGNORE, encoding="utf-8")
        else:
            _upgrade_gitignore(gitignore)
    except OSError as error:
        raise ProjectEnvironmentError(f"Cannot create the JCCS directory '{directory}': {error.strerror}.") from None
    return directory


class _ConfigReader:
    """
        Typed access to a `jccs.ini` opened with jarbin-toolkit-config.

        Attributes
        ----------
        path : str
            Config file, for messages.
        parser : ConfigParser
            Parser holding the file content.
    """

    def __init__(self, path: str, parser: ConfigParser) -> None:
        """
            Wrap a parsed config.

            Parameters
            ----------
            path : str
                Config file, for messages.
            parser : ConfigParser
                Parser holding the file content.

            Returns
            ----------
            None
                Nothing.
        """
        self.path: str = path
        self.parser: ConfigParser = parser

    def raw(self, section: str, key: str) -> str | None:
        """
            Raw value of a key (no interpolation), None when absent or empty.

            Parameters
            ----------
            section : str
                Section name.
            key : str
                Key.

            Returns
            ----------
            str | None
                The value.
        """
        if not self.parser.has_option(section, key):
            return None
        value: str = self.parser.get(section, key, raw=True).strip()
        return value or None

    def typed(self, section: str, spec: ArgumentSpec, key: str | None = None) -> Any:
        """
            Typed value of a key, or the spec default when absent or empty.

            Parameters
            ----------
            section : str
                Section name.
            spec : ArgumentSpec
                Type of the value.
            key : str | None
                Key (default: the spec name).

            Returns
            ----------
            Any
                The value.

            Raises
            ----------
            ProjectConfigError
                The value does not match the type.
        """
        name: str = key or spec.name
        raw: str | None = self.raw(section, name)
        if raw is None:
            return spec.default
        try:
            return spec.coerce(raw)
        except ValueConversionError as error:
            raise ProjectConfigError(f"Invalid value '{error.raw}' for '{name}' in [{section}]: {error.reason}.", path=self.path, line=self.line_of(section, name)) from None

    def line_of(self, section: str, key: str) -> int | None:
        """
            Line of a key in the config file (configparser does not keep positions, so the file is scanned again).

            Parameters
            ----------
            section : str
                Section name.
            key : str
                Key, as stored by the parser (lower case).

            Returns
            ----------
            int | None
                1-based line of the last definition of the key in the section, or None when it cannot be found.
        """
        try:
            text: str = Path(self.path).read_text(encoding="utf-8", errors="replace")
        except OSError:
            return None
        current: str | None = None
        found: int | None = None
        for number, line in enumerate(text.splitlines(), start=1):
            stripped: str = line.strip()
            if stripped.startswith("[") and stripped.endswith("]"):
                current = stripped[1:-1].strip()
                continue
            if current != section or not stripped or line[0].isspace() or stripped[0] in "#;":
                continue
            name: str = stripped.split("=", 1)[0].split(":", 1)[0].strip().lower()
            if name == key:
                found = number
        return found

    def check_keys(self, section: str, allowed: Iterable[str]) -> None:
        """
            Reject unknown keys of a section (CFG-05).

            Parameters
            ----------
            section : str
                Section name.
            allowed : Iterable[str]
                Accepted keys.

            Returns
            ----------
            None
                Nothing.

            Raises
            ----------
            ProjectConfigError
                A key is unknown.
        """
        known: list[str] = sorted(allowed)
        for key in self.parser.options(section):
            if key not in known:
                matches: list[str] = difflib.get_close_matches(key, known, n=1)
                raise ProjectConfigError(
                    f"Unknown key '{key}' in [{section}].",
                    f"Did you mean '{matches[0]}'?" if matches else None,
                    path=self.path,
                    line=self.line_of(section, key),
                )


def _read_rule_settings(reader: _ConfigReader, section: str) -> RuleSettings:
    """
        Read one `[rule:<id>]` section. Arguments stay raw: their types are known only from the rule.

        Parameters
        ----------
        reader : _ConfigReader
            The config.
        section : str
            Section name.

        Returns
        ----------
        RuleSettings
            The settings.

        Raises
        ----------
        ProjectConfigError
            A universal key has an invalid value, or a `check.*` key is malformed.
    """
    universal: dict[str, ArgumentSpec] = {spec.name: spec for spec in RULE_SETTING_KEYS}
    check_specs: dict[str, ArgumentSpec] = {spec.name: spec for spec in CHECK_SETTING_KEYS}
    check_enabled: dict[str, bool] = {}
    check_severity: dict[str, SeverityLevel] = {}
    arguments: dict[str, str] = {}
    for key in reader.parser.options(section):
        if key in universal:
            continue
        if key.startswith(CHECK_KEY_PREFIX):
            parts: list[str] = key.split(".")
            if len(parts) != 3 or parts[2] not in check_specs:
                raise ProjectConfigError(
                    f"Invalid key '{key}' in [{section}].", "Expected check.<check_id>.enabled or check.<check_id>.severity.", path=reader.path,
                )
            value: Any = reader.typed(section, check_specs[parts[2]], key)
            if value is None:
                continue
            if parts[2] == "enabled":
                check_enabled[parts[1]] = value
            else:
                check_severity[parts[1]] = SeverityLevel(value)
            continue
        raw: str | None = reader.raw(section, key)
        if raw is not None:
            arguments[key] = raw
    severity: str | None = reader.typed(section, universal["severity"])
    return RuleSettings(
        rule_id=section[len(RULE_SECTION_PREFIX):],
        enabled=reader.typed(section, universal["enabled"]),
        severity=SeverityLevel(severity) if severity else None,
        include=reader.typed(section, universal["include"]),
        exclude=reader.typed(section, universal["exclude"]),
        check_enabled=MappingProxyType(check_enabled),
        check_severity=MappingProxyType(check_severity),
        arguments=MappingProxyType(arguments),
        suppressible=reader.typed(section, universal["suppressible"]),
    )


def _read_suppressions(reader: "_ConfigReader") -> SuppressionSettings:
    """
        Read the `[suppressions]` section (plan 25, section 10.1). Tool names of `native` are checked against the
        enabled addons when the plan is built (`sources/diagnostics/suppression.py`).

        Parameters
        ----------
        reader : _ConfigReader
            The config.

        Returns
        ----------
        SuppressionSettings
            The settings (every value None without the section).

        Raises
        ----------
        ProjectConfigError
            `native` mixes `all` or `none` with tool names, or has an empty name.
    """
    policy: str | None = reader.typed("suppressions", SUPPRESSIONS_KEYS[0])
    native: Any = reader.typed("suppressions", SUPPRESSIONS_KEYS[1])
    tools: tuple[str, ...] | None = None
    if native:
        tools = tuple(str(item).strip() for item in native)
        if any(not item for item in tools):
            raise ProjectConfigError("[suppressions] native has an empty tool name.", "List tool names, or write all or none.", path=reader.path)
        if len(tools) > 1 and ({SUPPRESSION_NATIVE_ALL, SUPPRESSION_NATIVE_NONE} & set(tools)):
            raise ProjectConfigError("[suppressions] native mixes all or none with tool names.", "Write all, none, or a list of tool names.", path=reader.path)
    return SuppressionSettings(SuppressionPolicy(policy) if policy else None, tools, reader.typed("suppressions", SUPPRESSIONS_KEYS[2]))


def _open_config(path: Path) -> ConfigParser:
    """
        Open a project config file with jarbin-toolkit-config and return the underlying parser (the toolkit has
        no public way to list sections and keys, which unknown-key detection needs).

        Parameters
        ----------
        path : Path
            The config file (`.ini` extension optional).

        Returns
        ----------
        ConfigParser
            The parsed file.

        Raises
        ----------
        ProjectConfigError
            The file is not valid INI, or not UTF-8 (plan 37, HARDEN-08).
        ProjectEnvironmentError
            The file cannot be read.
    """
    has_extension: bool = path.suffix == ".ini"
    try:
        with open(path if path.suffix == ".ini" or path.is_file() else path.with_suffix(".ini"), "rb") as handle:
            handle.read(1)
    except OSError as error:
        raise ProjectConfigError(f"Cannot read the file: {error.strerror or error}.", "Fix its permissions, or remove it.", path=str(path)) from None
    try:
        config: Config = Config.open(path.parent, path.stem if has_extension else path.name, has_extension=has_extension)
    except ConfigParserError as error:
        raise ProjectConfigError(f"Invalid INI syntax: {error}", path=str(path)) from None
    except UnicodeDecodeError as error:
        raise ProjectConfigError(f"The file is not UTF-8 text (byte 0x{error.object[error.start]:02x} at offset {error.start}).",
                                 "Save it as UTF-8 text, or remove it and run jccs init.", path=str(path)) from None
    except (ConfigFileNotFoundJError, ConfigRuntimeJError, OSError) as error:
        raise ProjectEnvironmentError(f"Cannot read '{path}': {error}") from None
    except JException as error:
        raise ProjectEnvironmentError(f"Cannot read '{path}': {error}") from None
    return config._config


def load_project_config(directory: Path | None, addons: Any = None) -> ProjectConfig:
    """
        Load `.JCCS/jccs.ini`. Without directory or file, the defaults apply.

        Parameters
        ----------
        directory : Path | None
            JCCS directory.

        Returns
        ----------
        ProjectConfig
            The configuration.

        Raises
        ----------
        ProjectConfigError
            The file has an unknown section or key, or an invalid value.
        ProjectEnvironmentError
            The file cannot be read.
    """
    rename_legacy_config(directory)
    if directory is None or not os.path.lexists(directory / CONFIG_FILE_NAME):
        return ProjectConfig(directory=directory, addons_bound=addons is not None)
    if not (directory / CONFIG_FILE_NAME).is_file():
        raise ProjectConfigError("The project configuration is not a regular file (a directory, a device or a broken link).",
                                 "Replace it with the file jccs init writes.", path=str(directory / CONFIG_FILE_NAME))
    return load_project_config_file(directory / CONFIG_FILE_NAME, addons)


def resolve_config_argument(argument: Path) -> Path:
    """
        Config file named by `--config`: the file itself, or `jccs.ini` inside a directory (a `.JCCS` directory,
        or a project root holding one).

        Parameters
        ----------
        argument : Path
            Value of `--config`.

        Returns
        ----------
        Path
            The config file.

        Raises
        ----------
        ProjectEnvironmentError
            No config file exists there.
    """
    rename_legacy_config(argument if argument.is_dir() else None)
    argument = current_config_path(argument)
    candidates: list[Path] = [argument] if not argument.is_dir() else [argument / CONFIG_FILE_NAME, argument / PROJECT_DIRECTORY_NAME / CONFIG_FILE_NAME]
    for candidate in candidates:
        if candidate.is_file():
            return candidate
    raise ProjectEnvironmentError(f"No config file at '{argument}'.")


def load_project_config_file(config_file: Path, addons: Any = None) -> ProjectConfig:
    """
        Load a project config file. Relative paths it holds (custom rules directory) are resolved against the
        directory of the file.

        Parameters
        ----------
        config_file : Path
            The config file.

        Returns
        ----------
        ProjectConfig
            The configuration.

        Raises
        ----------
        ProjectConfigError
            The file has an unknown section or key, or an invalid value.
        ProjectEnvironmentError
            The file cannot be read.
    """
    config_file = current_config_path(config_file)
    return _build_config(_ConfigReader(str(config_file), _open_config(config_file)), config_file.parent, addons=addons)


def load_config_text(text: str, path: str, directory: Path, ignored_sections: Iterable[str] = (), addons: Any = None) -> ProjectConfig:
    """
        Load a project configuration from a text with the same rules as `jccs.ini` (validation of a preset, or of
        a file before it is written). Messages name `path`, and give line numbers when `path` is a file holding
        the same text.

        Parameters
        ----------
        text : str
            The configuration text.
        path : str
            File the text comes from, for messages.
        directory : Path
            JCCS directory the relative paths are resolved against.
        ignored_sections : Iterable[str]
            Sections skipped without error (`[preset]` of a preset file).

        Returns
        ----------
        ProjectConfig
            The configuration.

        Raises
        ----------
        ProjectConfigError
            The text is not valid INI, or has an unknown section or key, or an invalid value.
    """
    parser: ConfigParser = ConfigParser()
    try:
        parser.read_string(text, source=path)
    except ConfigParserError as error:
        raise ProjectConfigError(f"Invalid INI syntax: {error}", path=path) from None
    return _build_config(_ConfigReader(path, parser), directory, frozenset(ignored_sections), addons=addons)


def _section_entries(reader: "_ConfigReader", section: str) -> list[tuple[str, str, int | None]]:
    """
        Entries of a section with the case of their keys kept (configparser lowers keys; `[files]` globs are case
        sensitive), read from the file when it holds the parsed text.

        Parameters
        ----------
        reader : _ConfigReader
            The parsed configuration.
        section : str
            Section name.

        Returns
        ----------
        list[tuple[str, str, int | None]]
            (key, value, line) in file order.
    """
    parsed: list[tuple[str, str]] = [(key, (reader.parser.get(section, key, raw=True) or "").strip()) for key in reader.parser.options(section)]
    try:
        text: str = Path(reader.path).read_text(encoding="utf-8", errors="replace")
    except OSError:
        text = ""
    found: list[tuple[str, str, int | None]] = []
    current: str | None = None
    for number, line in enumerate(text.splitlines(), start=1):
        stripped: str = line.strip()
        if stripped.startswith("[") and stripped.endswith("]"):
            current = stripped[1:-1].strip()
            continue
        if current != section or not stripped or line[0].isspace() or stripped[0] in "#;":
            continue
        position: int = min((index for index in (stripped.find("="), stripped.find(":")) if index > 0), default=-1)
        if position > 0:
            found.append((stripped[:position].strip(), stripped[position + 1:].strip(), number))
    if sorted(key.lower() for key, _, _ in found) != sorted(key for key, _ in parsed):
        return [(key, value, reader.line_of(section, key)) for key, value in parsed]
    values: dict[str, str] = dict(parsed)
    return [(key, values[key.lower()], number) for key, _, number in found]



def _section_line(reader: "_ConfigReader", section: str) -> int | None:
    """
        Line of a section header in the configuration file.

        Parameters
        ----------
        reader : _ConfigReader
            The parsed configuration.
        section : str
            Section name.

        Returns
        ----------
        int | None
            1-based line, or None when the file cannot be read.
    """
    try:
        text: str = Path(reader.path).read_text(encoding="utf-8", errors="replace")
    except OSError:
        return None
    for number, line in enumerate(text.splitlines(), start=1):
        if line.strip() == f"[{section}]":
            return number
    return None

def _lenient(addons: Any) -> bool:
    """
        Whether unknown addon languages are kept instead of refused: the configuration is not bound yet, or some
        enabled addons are disabled for this run (their languages are unknown without importing them).

        Parameters
        ----------
        addons : Any
            `AddonSet`, or None.

        Returns
        ----------
        bool
            True when lenient.
    """
    return addons is None or bool(addons.disabled or addons.skipped)


def _known_languages(addons: Any) -> tuple[str, ...]:
    """
        Languages of the run: vanilla, then the languages of the loaded addons.

        Parameters
        ----------
        addons : Any
            `AddonSet`, or None.

        Returns
        ----------
        tuple[str, ...]
            The names.
    """
    return (*VANILLA_LANGUAGES, *(addons.addon_languages if addons is not None else ()))


def _read_addon_requirements(reader: "_ConfigReader", ignored_sections: frozenset[str]) -> tuple[str, ...]:
    """
        `[addons] enable`, validated and normalised (plan 18, section 7.2).

        Parameters
        ----------
        reader : _ConfigReader
            The parsed configuration.
        ignored_sections : frozenset[str]
            Sections skipped without error.

        Returns
        ----------
        tuple[str, ...]
            The requirements (`python>=1.0`).

        Raises
        ----------
        ProjectConfigError
            An entry is malformed, reserved or repeated.
    """
    from sources.addons.loader import parse_requirements
    from sources.errors.addons import AddonLoadError
    from sources.errors.base import error_message

    if "addons" in ignored_sections:
        return ()
    values: list[str] = []
    for item in reader.typed("addons", ADDONS_KEYS[0]):
        # A comma inside a requirement (`fake>=1.0,<2`) splits the list: an item that starts with an operator
        # continues the previous one.
        if values and item.strip()[:1] in ("<", ">", "=", "!", "~"):
            values[-1] = f"{values[-1]},{item.strip()}"
        else:
            values.append(item)
    try:
        return tuple(str(requirement) for requirement in parse_requirements(values))
    except AddonLoadError as error:
        raise ProjectConfigError(error_message(error), error.hint, path=reader.path, line=reader.line_of("addons", "enable")) from None


def _check_ruleset_keys(reader: "_ConfigReader", addons: Any) -> None:
    """
        Refuse a `[rulesets]` key that names no language of the run (addon languages are accepted before binding).

        Parameters
        ----------
        reader : _ConfigReader
            The parsed configuration.
        addons : Any
            `AddonSet`, or None.

        Returns
        ----------
        None
            Nothing.

        Raises
        ----------
        ProjectConfigError
            A key is not a language.
    """
    known: tuple[str, ...] = _known_languages(addons)
    for key in reader.parser.options("rulesets"):
        if key in known or (_lenient(addons) and IDENTIFIER_PATTERN.fullmatch(key)):
            continue
        matches: list[str] = difflib.get_close_matches(key, known, n=1)
        hint: str = f"Did you mean '{matches[0]}'? " if matches else ""
        raise ProjectConfigError(f"Unknown language '{key}' in [rulesets].", hint + "Languages: " + ", ".join(known) + ".",
                                 path=reader.path, line=reader.line_of("rulesets", key))


def _read_rulesets(reader: "_ConfigReader") -> dict[str, str]:
    """
        `[rulesets]`: the set of each language, as written.

        Parameters
        ----------
        reader : _ConfigReader
            The parsed configuration.

        Returns
        ----------
        dict[str, str]
            Language -> set (unset languages are left out).
    """
    if not reader.parser.has_section("rulesets"):
        return {}
    found: dict[str, str] = {spec.name: value for spec in RULESETS_KEYS if (value := reader.typed("rulesets", spec))}
    for key in reader.parser.options("rulesets"):
        if key not in found and (value := reader.raw("rulesets", key)):
            found[key] = value
    return found


def _read_addon_settings(reader: "_ConfigReader", section: str, name: str, enabled: tuple[str, ...], addons: Any) -> Mapping[str, Any]:
    """
        One `[addon:<name>]` section (plan 18, section 7.3): typed with the `config` keys of the manifest once the
        addon is loaded, raw before.

        Parameters
        ----------
        reader : _ConfigReader
            The parsed configuration.
        section : str
            Section name.
        name : str
            Addon name.
        enabled : tuple[str, ...]
            `[addons] enable` requirements.
        addons : Any
            `AddonSet`, or None.

        Returns
        ----------
        Mapping[str, Any]
            Key -> value; every manifest key with its default once bound.

        Raises
        ----------
        ProjectConfigError
            The addon is not enabled, or a key is unknown or invalid.
    """
    from sources.constants import ADDON_REQUIREMENT_PATTERN

    names: list[str] = [match.group("name") for item in enabled if (match := ADDON_REQUIREMENT_PATTERN.fullmatch(item))]
    if name not in names:
        raise ProjectConfigError(f"Unknown section [{section}]: the addon '{name}' is not enabled.",
                                 f"Enable it in [addons] enable = {name}, or remove the section.", path=reader.path, line=_section_line(reader, section))
    if addons is None or name not in addons:
        return MappingProxyType({key: (reader.parser.get(section, key, raw=True) or "").strip() for key in reader.parser.options(section)})
    specs: tuple[ArgumentSpec, ...] = addons.config_keys(name)
    reader.check_keys(section, (spec.name for spec in specs))
    return MappingProxyType({spec.name: reader.typed(section, spec) for spec in specs})


def _validate_addon_settings(reader: "_ConfigReader", addons: Any, settings: Mapping[str, Mapping[str, Any]], ignored_sections: frozenset[str]) -> None:
    """
        Run the settings validator of every loaded addon (`Addon.validate_settings`, plan 18 section 7.3) on its typed
        `[addon:<name>]` values, the defaults when the section is absent, so that a bad value is a configuration error
        when the configuration is loaded. An addon error without a location gets the configuration file and the line
        of the key it names (`ConfigError.key`), else of the section.

        Parameters
        ----------
        reader : _ConfigReader
            The parsed configuration.
        addons : Any
            `AddonSet` of the run.
        settings : Mapping[str, Mapping[str, Any]]
            Typed values of the `[addon:<name>]` sections the file has, by addon.
        ignored_sections : frozenset[str]
            Sections skipped without error (their addon is not validated).

        Returns
        ----------
        None
            Nothing.

        Raises
        ----------
        ConfigError
            A validator refused a value (the addon's own subclass, located).
        AddonLoadError
            The validator reference is broken.
        InternalError
            A validator raised something else than a JCCS error (a bug of the addon).
    """
    for addon in addons:
        section: str = ADDON_SECTION_PREFIX + addon.name
        if section in ignored_sections:
            continue
        validator: Any = addons.settings_validator(addon.name)
        if validator is None:
            continue
        values: Mapping[str, Any] = settings.get(addon.name) or MappingProxyType({spec.name: spec.default for spec in addons.config_keys(addon.name)})
        try:
            validator(values)
        except ConfigError as error:
            if error.path is None:
                present: bool = reader.parser.has_section(section)
                line: int | None = reader.line_of(section, error.key.lower()) if present and error.key else None
                error.locate(reader.path, line if line is not None else (_section_line(reader, section) if present else None))
            raise
        except JccsError:
            raise
        except Exception as error:  # noqa: BLE001 - a bug of the addon is reported as an internal error that names it
            issues: str | None = addon.manifest.issues
            raise InternalError(f"internal error in addon {addon.candidate.label}: validate_settings raised {type(error).__name__}: {error}",
                                f"Report it at {issues}." if issues else "Report it to the authors of the addon.") from error


def _read_languages(reader: "_ConfigReader", values: tuple[str, ...], addons: Any) -> tuple[str, ...]:
    """
        `[jccs] languages`, refusing a language no loaded package provides (plan 18, section 7.2).

        Parameters
        ----------
        reader : _ConfigReader
            The parsed configuration.
        values : tuple[str, ...]
            The entries.
        addons : Any
            `AddonSet`, or None.

        Returns
        ----------
        tuple[str, ...]
            The languages, without duplicates.

        Raises
        ----------
        ProjectConfigError
            A language is unknown.
    """
    known: tuple[str, ...] = _known_languages(addons)
    found: list[str] = []
    for value in values:
        if value in found:
            continue
        if value not in known and not (_lenient(addons) and IDENTIFIER_PATTERN.fullmatch(value)):
            matches: list[str] = difflib.get_close_matches(value, known, n=1)
            hint: str = f"Did you mean '{matches[0]}'? " if matches else ""
            raise ProjectConfigError(f"Unknown language '{value}' in [jccs] languages.",
                                     hint + "Languages: " + ", ".join(known) + ". An addon language needs its addon in [addons] enable.",
                                     path=reader.path, line=reader.line_of("jccs", "languages"))
        found.append(value)
    return tuple(found)


def _read_files(reader: "_ConfigReader", addons: Any) -> tuple[tuple[str, str], ...]:
    """
        `[files]`: the language of files whose kind is ambiguous or unknown (plan 20, section 3.3; LANG-04, LANG-12).

        Parameters
        ----------
        reader : _ConfigReader
            The parsed configuration.
        addons : Any
            `AddonSet`, or None.

        Returns
        ----------
        tuple[tuple[str, str], ...]
            (glob, value) in file order.

        Raises
        ----------
        ProjectConfigError
            A value is not `none`, a language or `<language>:<kind>` of the run.
    """
    from sources.languages.kinds import VANILLA_KIND_REGISTRY

    registry: Any = addons.kinds if addons is not None else VANILLA_KIND_REGISTRY
    known: tuple[str, ...] = _known_languages(addons)
    found: list[tuple[str, str]] = []
    for glob, value, line in _section_entries(reader, FILES_SECTION):
        hint: str = "Write none, a language (" + ", ".join(known) + ") or <language>:<kind> (c:header)."
        language, _, kind = value.partition(":")
        if value != FILES_NONE and (not IDENTIFIER_PATTERN.fullmatch(language) or (kind and not IDENTIFIER_PATTERN.fullmatch(kind))):
            raise ProjectConfigError(f"Invalid value '{value}' for '{glob}' in [files].", hint, path=reader.path, line=line)
        if value != FILES_NONE and not registry.resolve(value) and not (_lenient(addons) and language not in known):
            raise ProjectConfigError(f"Unknown language or file kind '{value}' for '{glob}' in [files].", hint, path=reader.path, line=line)
        found.append((glob, value))
    return tuple(found)


def _build_config(reader: "_ConfigReader", directory: Path, ignored_sections: frozenset[str] = frozenset(), *, addons: Any = None) -> ProjectConfig:
    """
        Validate a parsed project configuration and build its typed form.

        Parameters
        ----------
        reader : _ConfigReader
            The parsed configuration.
        directory : Path
            JCCS directory the relative paths are resolved against.
        ignored_sections : frozenset[str]
            Sections skipped without error.
        addons : Any
            `AddonSet` of the run: the addon parts (`[addon:<name>]`, addon languages and kinds) are validated
            against it; None reads them without validation (first phase, CFG-22).

        Returns
        ----------
        ProjectConfig
            The configuration.

        Raises
        ----------
        ProjectConfigError
            The configuration has an unknown section or key, or an invalid value.
    """
    path: str = reader.path
    enabled: tuple[str, ...] = _read_addon_requirements(reader, ignored_sections)
    addon_settings: dict[str, Mapping[str, Any]] = {}
    rules: dict[str, RuleSettings] = {}
    overrides: list[PathOverride] = []
    for section in reader.parser.sections():
        if section in ignored_sections:
            continue
        if section == "rulesets":
            _check_ruleset_keys(reader, addons)
        elif section in FIXED_SECTIONS:
            reader.check_keys(section, (spec.name for spec in FIXED_SECTIONS[section]))
        elif section == FILES_SECTION:
            continue
        elif section.startswith(ADDON_SECTION_PREFIX) and len(section) > len(ADDON_SECTION_PREFIX):
            name: str = section[len(ADDON_SECTION_PREFIX):]
            addon_settings[name] = _read_addon_settings(reader, section, name, enabled, addons)
        elif section.startswith(RULE_SECTION_PREFIX) and len(section) > len(RULE_SECTION_PREFIX):
            rules[section[len(RULE_SECTION_PREFIX):]] = _read_rule_settings(reader, section)
        elif section.startswith(OVERRIDE_SECTION_PREFIX) and len(section) > len(OVERRIDE_SECTION_PREFIX):
            reader.check_keys(section, (spec.name for spec in OVERRIDE_KEYS))
            overrides.append(PathOverride(
                glob=section[len(OVERRIDE_SECTION_PREFIX):],
                enable=reader.typed(section, OVERRIDE_KEYS[0]),
                disable=reader.typed(section, OVERRIDE_KEYS[1]),
            ))
        else:
            known: list[str] = [*FIXED_SECTIONS, FILES_SECTION, "addon:<name>", "rule:<id>", "override:<glob>"]
            raise ProjectConfigError(f"Unknown section [{section}].", "Expected one of: " + ", ".join(f"[{name}]" for name in known) + ".", path=path)
    if addons is not None:
        _validate_addon_settings(reader, addons, addon_settings, ignored_sections)
    values: dict[str, Any] = {spec.name: reader.typed("jccs", spec) for spec in JCCS_KEYS}
    if values["version"] < MIN_PROJECT_CONFIG_VERSION:
        raise ProjectConfigError(
            f"configuration schema {values['version']} is from JCCS 2.x; JCCS 3.0.0 and later read schema {MIN_PROJECT_CONFIG_VERSION} or later.",
            f"Rule IDs are qualified since 3.0.0. See the migration guide: {MIGRATION_GUIDE}", path=path,
        )
    for section, schema in CONFIG_SECTION_SCHEMAS.items():
        if reader.parser.has_section(section) and section not in ignored_sections and values["version"] < schema:
            raise ProjectConfigError(
                f"[{section}] needs the configuration schema {schema} (this file declares version = {values['version']}).",
                f"Set version = {schema} in [jccs].", path=path,
            )
    maxima: dict[SeverityLevel, int] = {}
    for spec in LIMITS_KEYS[1:]:
        value: Any = reader.typed("limits", spec)
        if value is not None:
            maxima[SeverityLevel(spec.name)] = value
    limits: SeverityLimits = SeverityLimits(reader.typed("limits", LIMITS_KEYS[0]), MappingProxyType(maxima))
    min_version: str = values["min_jccs_version"]
    if min_version:
        try:
            compatible: bool = check_constraint(f">={min_version}", PROGRAM_VERSION)
        except ValueError:
            raise ProjectConfigError(f"Invalid min_jccs_version '{min_version}': expected a version such as 3.9 or 3.9.1.", path=path) from None
        if not compatible:
            raise ProjectConfigError(f"This project needs JCCS {min_version} or newer (running {PROGRAM_VERSION}).", "Update JCCS.", path=path)
    return ProjectConfig(
        source=path,
        directory=directory,
        version=values["version"],
        min_jccs_version=min_version,
        include=values["include"],
        exclude=values["exclude"],
        max_file_size=values["max_file_size"],
        use_gitignore=values["use_gitignore"],
        fail_on=SeverityLevel(values["fail_on"]),
        max_errors=values["max_errors"],
        strict_heuristics=values["strict_heuristics"],
        cache=values["cache"],
        cache_dir=Path(values["cache_dir"]),
        history=values["history"],
        history_limit=reader.typed("history", HISTORY_KEYS[0]),
        explain=values["explain"],
        group_by=values["group_by"],
        baseline=values["baseline"],
        editorconfig=values["editorconfig"],
        rename_public=values["rename_public"],
        max_memory=_memory_budget(values["max_memory"], path),
        rules_dir=reader.typed("paths", PATHS_KEYS[0]),
        enable=reader.typed("rules", RULES_KEYS[0]),
        disable=reader.typed("rules", RULES_KEYS[1]),
        custom_prefix=reader.typed("rules", RULES_KEYS[2]),
        rulesets=MappingProxyType(_read_rulesets(reader)),
        rules=MappingProxyType(rules),
        overrides=tuple(overrides),
        limits=limits,
        watch=read_watch_section(reader),
        suppressions=_read_suppressions(reader) if "suppressions" not in ignored_sections else SuppressionSettings(),
        languages=_read_languages(reader, values["languages"], addons),
        addons=enabled,
        addon_settings=MappingProxyType(addon_settings),
        files=_read_files(reader, addons) if reader.parser.has_section(FILES_SECTION) and FILES_SECTION not in ignored_sections else (),
        addons_bound=addons is not None,
    )


@dataclass(frozen=True, slots=True)
class GlobalConfig:
    """
        The resolved global configuration (`~/.JCCS-global/config.ini`, or the defaults): personal settings shared by
        every project (plan 05, section 2).
        (dataclass)

        Attributes
        ----------
        source : str | None
            Config file the values come from (None for the defaults).
        history : bool
            Whether check runs are recorded in the history; false wins over every project.
        history_limit : int | None
            `[history] limit`, or None when the file does not set it.
        max_memory : int | None
            `[jccs] max_memory` in bytes, the budget of the projects that set none, or None (plan 38, MEM-07).
        watch : WatchConfig
            `[watch]`: personal defaults of `jccs watch`.
        ui : UiConfig
            `[ui]`: settings of `jccs ui`.
        disabled_addons : tuple[str, ...]
            `[addons] disable`: addons never loaded on this machine (plan 18, section 7.4).
        update_check : bool
            `[update] check`: whether JCCS looks for a new release in the background (plan 35, NOTICE-01).
        update_notice : str | None
            `[update] notice`: `shell`, `output`, `off`, or None when the user was not asked yet (NOTICE-04).
    """

    source: str | None = None
    history: bool = True
    history_limit: int | None = None
    max_memory: int | None = None
    watch: WatchConfig = WatchConfig()
    ui: UiConfig = UiConfig()
    disabled_addons: tuple[str, ...] = ()
    update_check: bool = True
    update_notice: str | None = None


def load_global_config(config_file: Path | None) -> GlobalConfig:
    """
        Load the global config file with the same reader and rules as the project config: unknown sections and keys
        are errors, values are typed. Only the personal keys of GLOBAL_SECTIONS are accepted.

        Parameters
        ----------
        config_file : Path | None
            `<global directory>/config.ini`, or None without a global directory.

        Returns
        ----------
        GlobalConfig
            The configuration (defaults when the file does not exist).

        Raises
        ----------
        ProjectConfigError
            The file has an unknown section or key, or an invalid value.
        ProjectEnvironmentError
            The file cannot be read.
    """
    if config_file is None or not config_file.is_file():
        return GlobalConfig()
    path: str = str(config_file)
    reader: _ConfigReader = _ConfigReader(path, _open_config(config_file))
    for section in reader.parser.sections():
        if section not in GLOBAL_SECTIONS:
            raise ProjectConfigError(f"Unknown section [{section}].", "Expected one of: " + ", ".join(f"[{name}]" for name in GLOBAL_SECTIONS) + ".", path=path)
        reader.check_keys(section, (spec.name for spec in GLOBAL_SECTIONS[section]))
    return GlobalConfig(
        source=path,
        history=reader.typed("jccs", GLOBAL_SECTIONS["jccs"][0]),
        history_limit=reader.typed("history", HISTORY_KEYS[0]),
        max_memory=_memory_budget(reader.typed("jccs", GLOBAL_SECTIONS["jccs"][1]), path),
        watch=read_watch_section(reader),
        ui=UiConfig(**{spec.name: reader.typed("ui", spec) for spec in UI_KEYS}),
        disabled_addons=reader.typed("addons", GLOBAL_ADDONS_KEYS[0]),
        update_check=reader.typed("update", GLOBAL_UPDATE_KEYS[0]),
        update_notice=reader.typed("update", GLOBAL_UPDATE_KEYS[1]),
    )


def _memory_budget(value: str, path: str | None) -> int | None:
    """
        `[jccs] max_memory` in bytes (plan 38, MEM-07).

        Parameters
        ----------
        value : str
            The value as written ("" for no limit).
        path : str | None
            The config file, for the error.

        Returns
        ----------
        int | None
            Bytes, or None for no limit.

        Raises
        ----------
        ProjectConfigError
            The value is not a size or is below the smallest budget (exit 3).
    """
    from sources.utils.sizes import parse_memory_size

    try:
        return parse_memory_size(value)
    except ValueError as error:
        raise ProjectConfigError(f"Invalid max_memory: {error}.", path=path) from None


def memory_budget(project: ProjectConfig, global_config: GlobalConfig, flag: str | None = None) -> int | None:
    """
        Memory budget of a run (plan 38, MEM-07): `--max-memory` when given (`none` lifts the budget of the files), else
        the project `[jccs] max_memory`, else the global one; None for no limit.

        Parameters
        ----------
        project : ProjectConfig
            The project config.
        global_config : GlobalConfig
            The global config.
        flag : str | None
            The value of `--max-memory`, or None when not given (already checked by the parser).

        Returns
        ----------
        int | None
            Bytes, or None.
    """
    if flag is not None:
        from sources.utils.sizes import parse_memory_size

        return parse_memory_size(flag)
    return project.max_memory if project.max_memory is not None else global_config.max_memory


def history_settings(project: ProjectConfig, global_config: GlobalConfig) -> tuple[bool, int]:
    """
        Effective history settings of a project (plan 13, sections 3.4 and 4.1): recording needs both configs to
        allow it (a global `history = false` always wins); the limit comes from the project, else the global
        config, else DEFAULT_HISTORY_LIMIT.

        Parameters
        ----------
        project : ProjectConfig
            The project config.
        global_config : GlobalConfig
            The global config.

        Returns
        ----------
        tuple[bool, int]
            Whether runs are recorded, and the number of runs kept per project.
    """
    limit: int | None = project.history_limit if project.history_limit is not None else global_config.history_limit
    return project.history and global_config.history, limit if limit is not None else DEFAULT_HISTORY_LIMIT


def project_paths(cwd: Path) -> list[tuple[str, Path | str]]:
    """
        Directories and files JCCS uses for the project of a directory (`--paths`, `info --config-path`).

        Parameters
        ----------
        cwd : Path
            Directory inside the project.

        Returns
        ----------
        list[tuple[str, Path | str]]
            (name, path) entries; the cache entry is the text "disabled" when `[jccs] cache = false`.

        Raises
        ----------
        ProjectConfigError
            The project config is invalid.
    """
    root: Path = find_project_root(cwd)
    directory: Path = root / PROJECT_DIRECTORY_NAME
    config = load_project_config(directory if directory.is_dir() else None)
    custom: Path = config.custom_rules_directory or directory / "rules"
    return [
        ("root", root),
        ("jccs_directory", directory),
        ("config", directory / CONFIG_FILE_NAME),
        ("custom_rules", custom),
        ("builtin_rules", BUILTIN_RULESETS_DIRECTORY),
        ("logs", directory / LOG_DIRECTORY_NAME),
        ("fix_journal", directory / JOURNAL_DIRECTORY),
        ("cache", config.cache_directory(root) if config.cache else CACHE_DISABLED),
    ]
