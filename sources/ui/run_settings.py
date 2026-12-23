import shlex
from collections.abc import Mapping
from dataclasses import asdict, dataclass, field, fields, replace
from pathlib import Path
from typing import Any

from sources.constants import (
    BUILTIN_PRESETS,
    GROUP_MODES,
    RUN_ANALYSIS_FIELDS,
    RUN_SECTION_FIELDS,
    SCOPE_CHANGED,
    SEVERITY_NAMES_ASCENDING,
)


# Scopes of a run (ui/04 section 3.1).
SCOPE_WHOLE: str = "whole"
SCOPE_PATHS: str = "paths"
SCOPE_LIST: str = "list"
SCOPES: tuple[str, ...] = (SCOPE_WHOLE, SCOPE_PATHS, SCOPE_CHANGED, SCOPE_LIST)

# Cache modes of the Advanced section (ui/04 section 3.7).
CACHE_MODES: tuple[str, ...] = ("config", "directory", "off")

# Trace levels of the Advanced section.
TRACE_LEVELS: tuple[str, ...] = ("off", "verbose", "super")

# Run log formats.
LOG_FORMATS: tuple[str, ...] = ("jar", "json")

# Default of `--min-severity` on the command line (the UI default is `info`, ui/04 UIK-11).
CLI_MIN_SEVERITY: str = "minor"

# Separator of a `--ruleset <language>=<set>` value.
RULESET_SEPARATOR: str = "="

# Fields that are never restored from the state file (ui/04 UIK-03).
NOT_RESTORED: tuple[str, ...] = ("record_history",)

# Length limits of a run preset name (ui/04 section 2.5).
PRESET_NAME_LIMITS: tuple[int, int] = (1, 40)


@dataclass(frozen=True, slots=True)
class ConfigValues:
    """
        What the configuration (or the built-in default) gives for each run field: the `config:` and `default:`
        values the run panel shows next to a field (ui/04 section 2.3). Plain values, no JCCS objects.
        (dataclass)

        Attributes
        ----------
        include : tuple[str, ...]
            `[jccs] include`.
        exclude : tuple[str, ...]
            `[jccs] exclude`.
        fail_on : str
            `[jccs] fail_on`.
        strict : bool
            `[jccs] strict_heuristics`.
        max_errors : int
            `[jccs] max_errors`.
        cache : bool
            `[jccs] cache`.
        cache_dir : str
            `[jccs] cache_dir`.
        explain : bool
            `[jccs] explain`.
        group_by : str
            `[jccs] group_by` (text reports).
        history : bool
            Whether `[jccs] history` allows recording (both files).
        limits : str | None
            `[limits]` line (`Limits (Epitech TA): fatal 0, major 0, minor 3`), None without limits.
        source : str
            Configuration file used (`defaults` without one).
        keys : Mapping[str, str]
            Configuration key of each field that has one (`fail_on` -> `[jccs] fail_on`), for tooltips.
        set_keys : frozenset[str]
            Fields whose key is set in the configuration (`config:`), the others are built-in defaults (`default:`).
        rulesets : Mapping[str, str]
            Ruleset of each language without the run's own choice: `jccs ui --ruleset`, else `[rulesets]`, else the
            default set of the language (plan 22, SET-13).
        ruleset_sources : Mapping[str, str]
            Where each of these sets comes from: `ui --ruleset`, `config` or `default`.
        ruleset_choices : Mapping[str, tuple[str, ...]]
            Sets of each language (values of the Ruleset fields, ui/04 section 3.3).
        baseline : str
            `[jccs] baseline`, "" for none (the placeholder of the Baseline field, plan 36 POLISH-03).
    """

    include: tuple[str, ...] = ()
    exclude: tuple[str, ...] = ()
    fail_on: str = "minor"
    strict: bool = False
    max_errors: int = 0
    cache: bool = True
    cache_dir: str = ".JCCS/cache"
    explain: bool = False
    group_by: str = "file"
    history: bool = True
    limits: str | None = None
    source: str = "defaults"
    keys: Mapping[str, str] = field(default_factory=lambda: {
        "include": "[jccs] include", "exclude": "[jccs] exclude", "fail_on": "[jccs] fail_on",
        "strict": "[jccs] strict_heuristics", "max_errors": "[jccs] max_errors", "cache": "[jccs] cache",
        "cache_dir": "[jccs] cache_dir", "explain": "[jccs] explain", "group_by": "[jccs] group_by",
    })
    set_keys: frozenset[str] = frozenset()
    rulesets: Mapping[str, str] = field(default_factory=dict)
    ruleset_sources: Mapping[str, str] = field(default_factory=dict)
    ruleset_choices: Mapping[str, tuple[str, ...]] = field(default_factory=dict)
    baseline: str = ""

    def source_of(self, name: str) -> str:
        """
            Source word of a configuration value: `config` when the key is set, else `default`.

            Parameters
            ----------
            name : str
                Field name.

            Returns
            ----------
            str
                `config` or `default`.
        """
        return "config" if name in self.set_keys else "default"


@dataclass(frozen=True, slots=True)
class RunSettings:
    """
        Every option of one check run that the command line takes and the open project does not fix (ui/04
        section 2.1). A field set to None follows the configuration, or the built-in default. Never imports Textual
        nor JCCS code, so the coverage and parity tests can build it alone.
        (dataclass)

        Attributes
        ----------
        scope : str
            `whole`, `paths`, `changed` or `list`.
        paths : tuple[str, ...]
            Project-relative files and directories (`Paths` mode, or `Limit to paths` in the other modes).
        changed_ref : str | None
            Git ref of `changed` mode, or `:staged`.
        list_paths : tuple[str, ...]
            Paths of `list` mode.
        list_nul : bool
            Whether a loaded list file is NUL-separated (`--null`).
        list_file : str | None
            File the list was loaded from (None when pasted).
        include : tuple[str, ...]
            Globs added to `[jccs] include`.
        exclude : tuple[str, ...]
            Globs added to `[jccs] exclude`.
        rulesets : tuple[tuple[str, str], ...]
            `(language, set)` pairs of `--ruleset <language>=<set>`: the sets this run uses instead of the session's
            (plan 22, SET-13).
        only : tuple[str, ...] | None
            Selectors of `-R`: qualified rule IDs or groups (`jccs:epitech/functions/*`), None for the
            configuration.
        overrides : tuple[tuple[str, str, str], ...]
            `(qualified rule id, argument, value)` triples of `-S`.
        fail_on : str | None
            Failure threshold.
        strict : bool | None
            `--strict` (True), None for the configuration.
        max_errors : int | None
            Error budget.
        cache : str
            `config`, `directory` or `off`.
        cache_dir : str | None
            Cache directory of `directory` mode, relative to the project root.
        record_history : bool
            Whether the run is recorded (`--no-history` when false).
        run_log : bool
            Whether the run log is written (`--no-log` when false).
        log_format : str
            `jar` or `json` (`-j`).
        show_log : bool
            Whether the log opens after the run (`--show-log`).
        trace : str
            `off`, `verbose` (`-V`) or `super` (`--super-verbose`).
        parallel : int | None
            Worker processes of `--parallel` (>= 1), None for `auto`. Neither an analysis nor a display field: the
            worker count never changes the result, so a change does not make the report stale.
        min_severity : str
            Lowest severity shown (`--min-severity`).
        since_last : bool
            Only what is new since the last recorded full run (`--since-last`).
        group_by : str
            `flat`, `file`, `rule` or `severity`.
        top : int | None
            Largest groups kept, None for all.
        explain : bool | None
            Explanations in exports, None for `[jccs] explain`.
        summary_only : bool
            Totals only (`--summary-only`).
        baseline : str | None
            Baseline file of the run (`--baseline`), relative to the project root; None follows `[jccs] baseline`
            (plan 36, POLISH-03).
        no_baseline : bool
            Whether the run ignores `[jccs] baseline` (`--no-baseline`).
        changed_lines : str | None
            Git ref or `:staged` of `--changed-lines`: only the findings of the lines changed since it; None for all.
    """

    scope: str = SCOPE_WHOLE
    paths: tuple[str, ...] = ()
    changed_ref: str | None = None
    list_paths: tuple[str, ...] = ()
    list_nul: bool = False
    list_file: str | None = None
    include: tuple[str, ...] = ()
    exclude: tuple[str, ...] = ()
    rulesets: tuple[tuple[str, str], ...] = ()
    only: tuple[str, ...] | None = None
    overrides: tuple[tuple[str, str, str], ...] = ()
    fail_on: str | None = None
    strict: bool | None = None
    max_errors: int | None = None
    cache: str = "config"
    cache_dir: str | None = None
    record_history: bool = False
    run_log: bool = False
    log_format: str = "jar"
    show_log: bool = False
    trace: str = "off"
    parallel: int | None = None
    min_severity: str = "info"
    since_last: bool = False
    group_by: str = "flat"
    top: int | None = None
    explain: bool | None = None
    summary_only: bool = False
    baseline: str | None = None
    no_baseline: bool = False
    changed_lines: str | None = None

    # ------------------------------------------------------------------ conversions

    def to_dict(self) -> dict[str, Any]:
        """
            JSON form (session and `state.json`).

            Returns
            ----------
            dict[str, Any]
                The values; tuples become lists.
        """
        data: dict[str, Any] = asdict(self)
        for key, value in data.items():
            if isinstance(value, tuple):
                data[key] = [list(item) if isinstance(item, tuple) else item for item in value]
        return data

    @classmethod
    def from_dict(cls, data: Mapping[str, Any] | None) -> "RunSettings":
        """
            Settings of a JSON form; unknown keys and values of a wrong type are ignored (default kept).

            Parameters
            ----------
            data : Mapping[str, Any] | None
                The values.

            Returns
            ----------
            RunSettings
                The settings.
        """
        if not data:
            return cls()
        default: RunSettings = cls()
        values: dict[str, Any] = {}
        for item in fields(cls):
            if item.name not in data:
                continue
            raw: Any = data[item.name]
            current: Any = getattr(default, item.name)
            try:
                values[item.name] = _coerce(item.name, raw, current)
            except (TypeError, ValueError):
                continue
        return replace(default, **values)

    def changed(self, **values: Any) -> "RunSettings":
        """
            Copy with some fields changed.

            Parameters
            ----------
            **values : Any
                New values.

            Returns
            ----------
            RunSettings
                The copy.
        """
        return replace(self, **values)

    # ------------------------------------------------------------------ effective values

    def effective_fail_on(self, config: ConfigValues) -> str:
        """
            Failure threshold of the run (`--strict` locks it at `info`, K8).

            Parameters
            ----------
            config : ConfigValues
                Configuration values.

            Returns
            ----------
            str
                The severity.
        """
        if self.strict:
            return "info"
        return self.fail_on or config.fail_on

    def effective_strict(self, config: ConfigValues) -> bool:
        """
            Whether heuristic findings count.

            Parameters
            ----------
            config : ConfigValues
                Configuration values.

            Returns
            ----------
            bool
                The value.
        """
        return config.strict if self.strict is None else self.strict

    def effective_max_errors(self, config: ConfigValues) -> int:
        """
            Error budget of the run.

            Parameters
            ----------
            config : ConfigValues
                Configuration values.

            Returns
            ----------
            int
                The value.
        """
        return config.max_errors if self.max_errors is None else self.max_errors

    def effective_explain(self, config: ConfigValues) -> bool:
        """
            Whether exports carry explanations.

            Parameters
            ----------
            config : ConfigValues
                Configuration values.

            Returns
            ----------
            bool
                The value.
        """
        return config.explain if self.explain is None else self.explain

    def effective_min_severity(self, config: ConfigValues) -> str:
        """
            Lowest severity shown: the minimum severity of the settings, whatever the failure threshold (`hide_below`
            semantics).

            Parameters
            ----------
            config : ConfigValues
                Configuration values.

            Returns
            ----------
            str
                The severity.
        """
        return self.min_severity

    @property
    def partial(self) -> bool:
        """
            Whether the run checks a subset (paths, changed files, a list, `-R` or include globs), like
            `run_scope` of `check`.

            Returns
            ----------
            bool
                True for a partial run.
        """
        return self.scope != SCOPE_WHOLE or bool(self.paths) or self.only is not None or bool(self.include)

    def analysis_key(self) -> tuple[Any, ...]:
        """
            Values of the analysis fields, to know whether the report is stale.

            Returns
            ----------
            tuple[Any, ...]
                The values.
        """
        return tuple(getattr(self, name) for name in RUN_ANALYSIS_FIELDS)

    # ------------------------------------------------------------------ differences

    def differing(self, config: ConfigValues | None = None) -> list[str]:
        """
            Fields that differ from the configuration (analysis) or the UI defaults (display) (ui/04 section 2.3).

            Parameters
            ----------
            config : ConfigValues | None
                Configuration values (default: built-in defaults).

            Returns
            ----------
            list[str]
                Field names, in field order.
        """
        values: ConfigValues = config or ConfigValues()
        default: RunSettings = RunSettings()
        result: list[str] = []
        for item in fields(self):
            name: str = item.name
            if name in ("list_nul", "list_file", "cache_dir", "changed_ref", "list_paths"):
                continue
            value: Any = getattr(self, name)
            if name == "fail_on":
                differs: bool = value is not None and value != values.fail_on
            elif name == "strict":
                differs = value is not None and value != values.strict
            elif name == "max_errors":
                differs = value is not None and value != values.max_errors
            elif name == "explain":
                differs = value is not None and value != values.explain
            elif name == "scope":
                differs = value != SCOPE_WHOLE
            else:
                differs = value != getattr(default, name)
            if differs:
                result.append(name)
        return result

    def normalized(self, config: ConfigValues) -> "RunSettings":
        """
            Values equal to the configuration stored as None, so they never count as a difference and follow later
            configuration changes (ui/04 UIK-05).

            Parameters
            ----------
            config : ConfigValues
                Configuration values.

            Returns
            ----------
            RunSettings
                The normalized settings.
        """
        values: dict[str, Any] = {}
        if self.fail_on is not None and self.fail_on == config.fail_on:
            values["fail_on"] = None
        if self.strict is not None and self.strict == config.strict:
            values["strict"] = None
        if self.max_errors is not None and self.max_errors == config.max_errors:
            values["max_errors"] = None
        if self.explain is not None and self.explain == config.explain:
            values["explain"] = None
        if self.strict is False:
            values["strict"] = None
        kept: tuple[tuple[str, str], ...] = tuple(pair for pair in self.rulesets if config.rulesets.get(pair[0]) != pair[1])
        if kept != self.rulesets:
            values["rulesets"] = kept
        return replace(self, **values) if values else self

    def reset_field(self, name: str) -> "RunSettings":
        """
            One field back to its default (None or the UI default), with its dependent fields (ui/04 section 2.7).

            Parameters
            ----------
            name : str
                Field name.

            Returns
            ----------
            RunSettings
                The settings.
        """
        default: RunSettings = RunSettings()
        values: dict[str, Any] = {name: getattr(default, name)}
        if name == "scope":
            values.update(paths=(), changed_ref=None, list_paths=(), list_nul=False, list_file=None)
        elif name == "cache":
            values["cache_dir"] = None
        elif name == "run_log":
            values.update(log_format="jar", show_log=False)
        return replace(self, **values)

    # ------------------------------------------------------------------ command line

    def to_argv(self, root: Path | str | None, config_file: Path | str | None = None, session_rulesets: tuple[str, ...] = (), *,
                no_suppressions: bool = False, max_memory: str | None = None) -> tuple[str, ...]:
        """
            Equivalent `jccs check` command line (ui/04 section 2.2): `--no-history` unless `record_history`,
            `--no-log` unless `run_log`, and every display flag that differs from the command-line default. In
            `list` mode the paths are read from stdin (`--stdin-filelist`). The `--ruleset` values of `jccs ui` come
            first, the run's own sets after them (the last one of a language wins).

            Parameters
            ----------
            root : Path | str | None
                Project root (`-r`), None to leave it out.
            config_file : Path | str | None
                Configuration file (`-c`).
            session_rulesets : tuple[str, ...]
                `--ruleset` values `jccs ui` was started with.
            no_suppressions : bool
                Whether `jccs ui` was started with `--no-suppressions` (added to every check, plan 25).
            max_memory : str | None
                `--max-memory` of `jccs ui` (added to every check, plan 38), or None.

            Returns
            ----------
            tuple[str, ...]
                The arguments, without the program name.
        """
        argv: list[str] = ["check"]
        operands: list[str] = list(self.paths) if self.scope in (SCOPE_PATHS, SCOPE_CHANGED, SCOPE_LIST) else []
        if root is not None:
            argv += ["-r", str(root)]
        if config_file is not None:
            argv += ["-c", str(config_file)]
        if self.scope == SCOPE_CHANGED and self.changed_ref:
            argv += ["--changed-only", self.changed_ref]
        if self.scope == SCOPE_LIST:
            argv.append("--stdin-filelist")
            if self.list_nul:
                argv.append("--null")
        for pattern in self.include:
            argv += ["--include", pattern]
        for pattern in self.exclude:
            argv += ["-e", pattern]
        for value in session_rulesets:
            argv += ["--ruleset", value]
        if no_suppressions:
            argv.append("--no-suppressions")
        if max_memory is not None:
            argv += ["--max-memory", max_memory]
        for language, name in self.rulesets:
            argv += ["--ruleset", f"{language}{RULESET_SEPARATOR}{name}"]
        for selector in self.only or ():
            argv += ["-R", selector]
        for rule_id, argument, value in self.overrides:
            argv += ["-S", rule_id, argument, value]
        if self.no_baseline:
            argv.append("--no-baseline")
        elif self.baseline:
            argv += ["--baseline", self.baseline]
        if self.changed_lines:
            argv += ["--changed-lines", self.changed_lines]
        if self.strict:
            argv.append("--strict")
        elif self.fail_on is not None:
            argv += ["--fail-on", self.fail_on]
        if self.max_errors is not None:
            argv += ["--max-errors", str(self.max_errors)]
        if self.cache == "directory" and self.cache_dir:
            argv += ["--cache", self.cache_dir]
        elif self.cache == "off":
            argv.append("--no-cache")
        if not self.record_history:
            argv.append("--no-history")
        if not self.run_log:
            argv.append("--no-log")
        else:
            if self.log_format == "json":
                argv.append("-j")
            if self.show_log:
                argv.append("--show-log")
        if self.trace == "verbose":
            argv.append("-V")
        elif self.trace == "super":
            argv.append("--super-verbose")
        if self.parallel is not None:
            argv += ["--parallel", str(self.parallel)]
        if self.min_severity != CLI_MIN_SEVERITY:
            argv += ["--min-severity", self.min_severity]
        if self.since_last:
            argv.append("--since-last")
        if self.summary_only:
            argv.append("--summary-only")
        else:
            if self.group_by != "flat":
                argv += ["--group-by", self.group_by]
                if self.top is not None:
                    argv += ["--top", str(self.top)]
            if self.explain:
                argv.append("--explain")
        if operands:
            argv += ["--", *operands]
        return tuple(argv)

    def stdin_text(self) -> str | None:
        """
            What the run reads on stdin: the paths of `list` mode (one per line, or NUL-separated).

            Returns
            ----------
            str | None
                The text, None outside `list` mode.
        """
        if self.scope != SCOPE_LIST:
            return None
        return ("\0" if self.list_nul else "\n").join(self.list_paths) + ("" if self.list_nul else "\n")

    def command_line(self, root: Path | str | None, config_file: Path | str | None = None, *, program: str = "jccs", session_rulesets: tuple[str, ...] = (),
                     no_suppressions: bool = False, max_memory: str | None = None) -> str:
        """
            The command line as shown and copied (shell quoting); in `list` mode it ends with `< <file>` when the
            list came from a file, or the note `(N paths on stdin)` when it was pasted.

            Parameters
            ----------
            root : Path | str | None
                Project root, None to leave `-r` out (the panel shows the line run in the root).
            config_file : Path | str | None
                Configuration file.
            program : str
                Program name.
            session_rulesets : tuple[str, ...]
                `--ruleset` values `jccs ui` was started with.
            no_suppressions : bool
                Whether `jccs ui` was started with `--no-suppressions`.
            max_memory : str | None
                `--max-memory` of `jccs ui`, or None.

            Returns
            ----------
            str
                The line.
        """
        line: str = shlex.join([program, *self.to_argv(root, config_file, session_rulesets, no_suppressions=no_suppressions, max_memory=max_memory)])
        if self.scope == SCOPE_LIST:
            if self.list_file:
                line += f" < {shlex.quote(self.list_file)}"
            else:
                count: int = len(self.list_paths)
                line += f"  ({count} path{'s' if count != 1 else ''} on stdin)"
        return line

    # ------------------------------------------------------------------ validation

    def errors(self, root: Path | None = None) -> dict[str, str]:
        """
            Field errors that block a run (ui/04 section 2.9): every combination `check` refuses is caught here.

            Parameters
            ----------
            root : Path | None
                Project root, to check that paths exist inside it.

            Returns
            ----------
            dict[str, str]
                Error by field name; empty when the settings can run.
        """
        problems: dict[str, str] = {}
        if self.scope not in SCOPES:
            problems["scope"] = f"Unknown scope {self.scope}."
        if self.scope == SCOPE_PATHS and not self.paths:
            problems["paths"] = "No path selected."
        if self.scope == SCOPE_CHANGED and not (self.changed_ref or "").strip():
            problems["changed_ref"] = "Enter a git ref."
        if self.scope == SCOPE_LIST and not self.list_paths:
            problems["list_paths"] = "The list holds no path."
        if root is not None:
            checked: tuple[str, ...] = self.paths if self.scope != SCOPE_WHOLE else ()
            for name, entries in (("paths", checked), ("list_paths", self.list_paths if self.scope == SCOPE_LIST else ())):
                for entry in entries:
                    problem: str | None = path_problem(root, entry)
                    if problem is not None and name not in problems:
                        problems[name] = f"{entry}: {problem}"
        if any(not pattern.strip() for pattern in self.include):
            problems["include"] = "An empty glob is refused."
        if any(not pattern.strip() for pattern in self.exclude):
            problems["exclude"] = "An empty glob is refused."
        if self.only is not None and not self.only:
            problems["only"] = "No active rule."
        if any(not language or not name for language, name in self.rulesets):
            problems["rulesets"] = "Choose a ruleset."
        for rule_id, argument, value in self.overrides:
            if not rule_id.strip() or not argument or value == "":
                problems["overrides"] = f"Incomplete override: {rule_id} {argument}".strip() + "."
                break
        if self.fail_on is not None and self.fail_on not in SEVERITY_NAMES_ASCENDING:
            problems["fail_on"] = f"Unknown severity {self.fail_on}."
        if self.max_errors is not None and self.max_errors < 0:
            problems["max_errors"] = "Enter an integer >= 0."
        if self.parallel is not None and self.parallel < 1:
            problems["parallel"] = "Enter a number >= 1, or auto."
        if self.cache == "directory" and not (self.cache_dir or "").strip():
            problems["cache_dir"] = "Choose a cache directory."
        if self.top is not None and self.top < 1:
            problems["top"] = "Enter an integer >= 1, or nothing for all."
        if self.min_severity not in SEVERITY_NAMES_ASCENDING:
            problems["min_severity"] = f"Unknown severity {self.min_severity}."
        if self.group_by not in GROUP_MODES:
            problems["group_by"] = f"Unknown group mode {self.group_by}."
        if self.changed_lines is not None and not self.changed_lines.strip():
            problems["changed_lines"] = "Enter a git ref, or clear Changed lines since."
        elif self.changed_lines and self.scope in (SCOPE_CHANGED, SCOPE_LIST):
            problems["changed_lines"] = "Changed lines since cannot be used with the Changed since or list scope."
        if self.baseline is not None and not self.no_baseline and not self.baseline.strip():
            problems["baseline"] = "Enter a baseline file, or clear the field."
        elif self.baseline and not self.no_baseline and self.since_last:
            problems["baseline"] = "A baseline file cannot be used with Since last."
        return problems


def _coerce(name: str, raw: Any, current: Any) -> Any:
    """
        Value of a JSON field converted to the type of its default.

        Parameters
        ----------
        name : str
            Field name.
        raw : Any
            JSON value.
        current : Any
            Default value (gives the type).

        Returns
        ----------
        Any
            The value.

        Raises
        ----------
        TypeError
            The value has a wrong type.
        ValueError
            The value is not allowed.
    """
    if name == "only":
        if raw is None:
            return None
        if not isinstance(raw, (list, tuple)) or any(not isinstance(item, str) for item in raw):
            raise TypeError(name)
        return tuple(raw)
    if name == "rulesets":
        return tuple((str(language), str(value)) for language, value in raw)
    if name == "overrides":
        return tuple((str(rule), str(argument), str(value)) for rule, argument, value in raw)
    if name in ("paths", "list_paths", "include", "exclude"):
        if not isinstance(raw, (list, tuple)):
            raise TypeError(name)
        return tuple(str(item) for item in raw)
    if name in ("fail_on", "changed_ref", "list_file", "cache_dir", "baseline", "changed_lines"):
        if raw is None:
            return None
        if not isinstance(raw, str):
            raise TypeError(name)
        if name == "fail_on" and raw not in SEVERITY_NAMES_ASCENDING:
            raise ValueError(raw)
        return raw
    if name in ("strict", "explain"):
        if raw is None:
            return None
        if not isinstance(raw, bool):
            raise TypeError(name)
        return raw
    if name in ("max_errors", "top", "parallel"):
        if raw is None:
            return None
        if isinstance(raw, bool) or not isinstance(raw, int):
            raise TypeError(name)
        if name == "parallel" and raw < 1:
            raise ValueError(raw)
        return raw
    if isinstance(current, bool):
        if not isinstance(raw, bool):
            raise TypeError(name)
        return raw
    if isinstance(current, str):
        allowed: dict[str, tuple[str, ...]] = {
            "scope": SCOPES, "cache": CACHE_MODES, "log_format": LOG_FORMATS, "trace": TRACE_LEVELS,
            "min_severity": SEVERITY_NAMES_ASCENDING, "group_by": GROUP_MODES,
        }
        if not isinstance(raw, str) or (name in allowed and raw not in allowed[name]):
            raise ValueError(name)
        return raw
    raise TypeError(name)


def path_problem(root: Path, entry: str) -> str | None:
    """
        Why a project-relative path cannot be checked: `does not exist` or `outside the project`.

        Parameters
        ----------
        root : Path
            Project root.
        entry : str
            The path as stored.

        Returns
        ----------
        str | None
            The problem, None when the path is fine.
    """
    path: Path = (root / entry) if not Path(entry).is_absolute() else Path(entry)
    try:
        resolved: Path = path.resolve()
        resolved.relative_to(root.resolve())
    except ValueError:
        return "outside the project"
    except OSError:
        return "does not exist"
    if not path.exists():
        return "does not exist"
    return None


def builtin_preset(name: str) -> RunSettings | None:
    """
        Settings of a built-in preset.

        Parameters
        ----------
        name : str
            Preset name.

        Returns
        ----------
        RunSettings | None
            The settings, None for an unknown name.
    """
    for preset, values in BUILTIN_PRESETS:
        if preset == name:
            return RunSettings(**values)
    return None


def is_builtin_preset(name: str) -> bool:
    """
        Whether a preset name is a built-in one (cannot be renamed nor deleted).

        Parameters
        ----------
        name : str
            Preset name.

        Returns
        ----------
        bool
            True for a built-in name.
    """
    return any(preset == name for preset, _ in BUILTIN_PRESETS)


def preset_name_error(name: str, existing: list[str], *, replacing: bool = False) -> str | None:
    """
        Inline error of a preset name: 1 to 40 characters, not a built-in name.

        Parameters
        ----------
        name : str
            The name typed.
        existing : list[str]
            Names of the user presets.
        replacing : bool
            Whether an existing user name is allowed (it asks to replace).

        Returns
        ----------
        str | None
            The error, None when valid.
    """
    text: str = name.strip()
    low, high = PRESET_NAME_LIMITS
    if not low <= len(text) <= high:
        return f"A preset name has {low} to {high} characters."
    if is_builtin_preset(text):
        return f"{text} is a built-in preset."
    if text in existing and not replacing:
        return f"A preset named {text} exists."
    return None


def current(session: Any) -> RunSettings:
    """
        Run settings of the open project (kept in `session.run_settings` as a JSON form).

        Parameters
        ----------
        session : Any
            The ProjectSession.

        Returns
        ----------
        RunSettings
            The settings.
    """
    return RunSettings.from_dict(getattr(session, "run_settings", None))


def store(session: Any, settings: RunSettings) -> None:
    """
        Keep the run settings of the open project in the session (the caller broadcasts `run-settings`).

        Parameters
        ----------
        session : Any
            The ProjectSession.
        settings : RunSettings
            The settings.

        Returns
        ----------
        None
            Nothing.
    """
    preset: Any = session.run_settings.get("_preset") if isinstance(session.run_settings, dict) else None
    data: dict[str, Any] = settings.to_dict()
    if preset is not None:
        data["_preset"] = preset
    session.run_settings = data


def check_argv(session: Any) -> tuple[str, ...]:
    """
        Command line of every check of the app (`JccsApp.check_argv`, ui/04 section 2.2): `check -r <root>`
        [`-c <config>`], the `--ruleset` values of `jccs ui`, `--no-suppressions` when `jccs ui` was started with it (plan
        25) and the run settings, `--no-history` unless `Record in history` is checked (ui/00 UIC-08).

        Parameters
        ----------
        session : Any
            The ProjectSession.

        Returns
        ----------
        tuple[str, ...]
            The arguments.
    """
    return current(session).to_argv(session.root, session.config_file, tuple(getattr(session, "rulesets", ()) or ()),
                                    no_suppressions=bool(getattr(session, "no_suppressions", False)), max_memory=getattr(session, "max_memory", None))


def persistable(settings: RunSettings) -> dict[str, Any]:
    """
        JSON form kept in `state.json`, without the fields that are never restored (UIK-03).

        Parameters
        ----------
        settings : RunSettings
            The settings.

        Returns
        ----------
        dict[str, Any]
            The values.
    """
    data: dict[str, Any] = settings.to_dict()
    for name in NOT_RESTORED:
        data.pop(name, None)
    return data


def restore(data: Mapping[str, Any] | None, root: Path, *, git: bool, rules: set[str] | None = None,
            arguments: Mapping[str, set[str]] | None = None) -> tuple[RunSettings, list[str]]:
    """
        Settings restored from the state file, without the values that no longer apply (ui/04 section 2.4): a path
        that does not exist, a rule selector or override argument the catalog no longer has, the `changed` scope
        outside git. `record_history` is never restored.

        Parameters
        ----------
        data : Mapping[str, Any] | None
            Stored values.
        root : Path
            Project root.
        git : bool
            Whether the project is a git work tree.
        rules : set[str] | None
            Qualified rule ids, group selectors and codes of the catalog (None: not checked).
        arguments : Mapping[str, set[str]] | None
            Argument names by rule id (None: not checked).

        Returns
        ----------
        tuple[RunSettings, list[str]]
            The settings and one line per dropped value.
    """
    settings: RunSettings = RunSettings.from_dict({key: value for key, value in (data or {}).items() if key not in NOT_RESTORED})
    dropped: list[str] = []
    kept_paths: list[str] = []
    for entry in settings.paths:
        if path_problem(root, entry) is None:
            kept_paths.append(entry)
        else:
            dropped.append(f"path {entry} no longer exists")
    kept_list: list[str] = []
    for entry in settings.list_paths:
        if path_problem(root, entry) is None:
            kept_list.append(entry)
        else:
            dropped.append(f"path {entry} no longer exists")
    settings = replace(settings, paths=tuple(kept_paths), list_paths=tuple(kept_list))
    if settings.scope == SCOPE_CHANGED and not git:
        dropped.append(f"ref {settings.changed_ref} needs git")
        settings = replace(settings, scope=SCOPE_WHOLE, changed_ref=None)
    if settings.scope == SCOPE_PATHS and not settings.paths:
        settings = replace(settings, scope=SCOPE_WHOLE)
    if settings.scope == SCOPE_LIST and not settings.list_paths:
        settings = replace(settings, scope=SCOPE_WHOLE, list_file=None)
    if settings.only is not None:
        kept_only: list[str] = []
        for selector in settings.only:
            if is_bare_selector(selector):
                dropped.append(f"rule {selector} uses a 2.x rule ID")
            elif rules is not None and selector not in rules:
                dropped.append(f"rule {selector} is not in the catalog")
            else:
                kept_only.append(selector)
        settings = replace(settings, only=tuple(kept_only) or None)
    bare: list[tuple[str, str, str]] = [item for item in settings.overrides if is_bare_selector(item[0])]
    if bare:
        dropped.extend(f"override {rule_id} {argument} uses a 2.x rule ID" for rule_id, argument, _ in bare)
        settings = replace(settings, overrides=tuple(item for item in settings.overrides if item not in bare))
    if arguments is not None:
        kept_overrides: list[tuple[str, str, str]] = []
        for rule_id, argument, value in settings.overrides:
            if argument in arguments.get(rule_id, set()):
                kept_overrides.append((rule_id, argument, value))
            else:
                dropped.append(f"override {rule_id} {argument} no longer applies")
        settings = replace(settings, overrides=tuple(kept_overrides))
    return settings, dropped


def is_bare_selector(selector: str) -> bool:
    """
        Whether a rule selector is a 2.x ID (`functions/number_of_lines`, `functions/*`), refused since 3.0.0 (plan 22,
        SET-04): it has a `/` and no package.

        Parameters
        ----------
        selector : str
            The selector.

        Returns
        ----------
        bool
            True for a 2.x ID.
    """
    head: str = selector.partition("/")[0]
    return "/" in selector and ":" not in head


def ruleset_text(settings: RunSettings, config: ConfigValues) -> str:
    """
        Sets the run uses, `c=epitech` (the run's choices over the session ones).

        Parameters
        ----------
        settings : RunSettings
            The settings.
        config : ConfigValues
            Configuration values.

        Returns
        ----------
        str
            The text, empty without a ruleset.
    """
    chosen: dict[str, str] = {**config.rulesets, **dict(settings.rulesets)}
    return ", ".join(f"{language}={name}" for language, name in sorted(chosen.items()))


def summary(settings: RunSettings, section: str, config: ConfigValues | None = None) -> str:
    """
        One-line summary of a collapsed run panel section (ui/04 section 3).

        Parameters
        ----------
        settings : RunSettings
            The settings.
        section : str
            `scope`, `files`, `rules`, `overrides`, `outcome`, `display` or `advanced`.
        config : ConfigValues | None
            Configuration values.

        Returns
        ----------
        str
            The summary.
    """
    values: ConfigValues = config or ConfigValues()
    if section == "scope":
        if settings.scope == SCOPE_PATHS:
            return f"{len(settings.paths)} path{'s' if len(settings.paths) != 1 else ''}"
        if settings.scope == SCOPE_CHANGED:
            return f"changed since {settings.changed_ref or '?'}"
        if settings.scope == SCOPE_LIST:
            return f"list of {len(settings.list_paths)} path{'s' if len(settings.list_paths) != 1 else ''}"
        return "whole project"
    if section == "files":
        extra_include: str = f" ({', '.join(settings.include)})" if settings.include else ""
        return f"include +{len(settings.include)}{extra_include}, exclude +{len(settings.exclude)}"
    if section == "rules":
        shown: bool = bool(settings.rulesets) or any(source != "default" for source in values.ruleset_sources.values())
        sets: str = ruleset_text(settings, values) if shown else ""
        prefix: str = f"{sets}, " if sets else ""
        if settings.only is None:
            return f"{prefix}every enabled rule"
        return f"{prefix}only {len(settings.only)} selector{'s' if len(settings.only) != 1 else ''}"
    if section == "overrides":
        if not settings.overrides:
            return "none"
        first: tuple[str, str, str] = settings.overrides[0]
        return f"{len(settings.overrides)}: {first[0]} {first[1]} {first[2]}"
    if section == "outcome":
        strict: str = ", strict" if settings.effective_strict(values) else ""
        return f"fail on {settings.effective_fail_on(values)}{strict}, max errors {settings.effective_max_errors(values)}"
    if section == "display":
        top: str = f"top {settings.top}" if settings.top is not None else "no top"
        return f"min {settings.min_severity}, {settings.group_by}, {top}, since-last {'on' if settings.since_last else 'off'}"
    cache: str = {"config": "cache project", "directory": f"cache {settings.cache_dir or '?'}", "off": "no cache"}[settings.cache]
    history: str = "history on" if settings.record_history else "history off"
    log: str = f"run log {settings.log_format}" if settings.run_log else "no run log"
    trace: str = "" if settings.trace == "off" else f", trace {settings.trace}"
    parallel: str = "" if settings.parallel is None else f", {settings.parallel} worker{'s' if settings.parallel != 1 else ''}"
    baseline: str = ", no baseline" if settings.no_baseline else f", baseline {settings.baseline}" if settings.baseline else ""
    changed: str = f", lines changed since {settings.changed_lines}" if settings.changed_lines else ""
    return f"{cache}, {history}, {log}{trace}{parallel}{baseline}{changed}"


def section_of(name: str) -> str:
    """
        Section of a field.

        Parameters
        ----------
        name : str
            Field name.

        Returns
        ----------
        str
            Section id.
    """
    if name in ("changed_ref", "list_paths", "list_nul", "list_file"):
        return "scope"
    if name == "cache_dir":
        return "advanced"
    for section, names in RUN_SECTION_FIELDS.items():
        if name in names:
            return section
    return "advanced"
