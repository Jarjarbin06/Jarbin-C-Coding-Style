import fnmatch
from collections.abc import Callable, Iterable
from dataclasses import dataclass, field, replace
from typing import Any

from sources.constants import SEVERITY_NAMES_ASCENDING
from sources.ui.backend.check import CheckRun, FindingRow, ReportModel, natural_key
from sources.ui.run_settings import RunSettings, current, store


# Keys of the shared state in `session.extra` (several tabs read them).
EXTRA_RUN: str = "check.run"
EXTRA_MODEL: str = "check.model"
EXTRA_STARTED: str = "check.started"
EXTRA_RAN: str = "check.ran"
EXTRA_STALE: str = "check.stale"
EXTRA_FILTERS: str = "findings.filters"
EXTRA_REF_ERROR: str = "check.ref_error"

# Stale reasons (ui/04 section 8).
STALE_SETTINGS: str = "run settings changed"
STALE_CONFIG: str = "configuration changed"
STALE_FIXES: str = "fixes written"


@dataclass(frozen=True, slots=True)
class ViewFilters:
    """
        View filters of the Findings tab (ui/04 section 5.2): UI only, combined with AND, never exported in `Report`
        mode.
        (dataclass)

        Attributes
        ----------
        severities : frozenset[str]
            Severities listed (`F M W i` toggles).
        review : bool
            Whether review items are listed.
        rules : str
            Comma-separated codes or rule ids.
        category : str
            Category.
        path : str
            Path prefix or glob.
        fix : str
            `any`, `safe` or `none`.
        search : str
            Substring of the message, code or path (case-insensitive).
        files : frozenset[str]
            Exact files (summary view, Overview top files), empty for all.
        language : str
            Language of the rows (3.0.0, only with addons, UI-17), "" for every language.
        suppressed : bool
            Whether the findings an inline directive suppresses are listed too (the Suppressed toggle, plan 25,
            section 11); off by default, like `check` without `--show-suppressed`.
        known : bool
            Whether the known findings the baseline hid are listed too (the Known toggle, plan 36 POLISH-03).
    """

    severities: frozenset[str] = frozenset(SEVERITY_NAMES_ASCENDING)
    review: bool = True
    rules: str = ""
    category: str = ""
    path: str = ""
    fix: str = "any"
    search: str = ""
    files: frozenset[str] = frozenset()
    language: str = ""
    suppressed: bool = False
    known: bool = False

    @property
    def active(self) -> bool:
        """
            Whether any filter hides rows.

            Returns
            ----------
            bool
                True when a filter is set.
        """
        return self != ViewFilters()

    def matches(self, row: FindingRow) -> bool:
        """
            Whether a row passes every filter.

            Parameters
            ----------
            row : FindingRow
                The row.

            Returns
            ----------
            bool
                True when kept.
        """
        if row.review:
            if not self.review:
                return False
        elif row.severity not in self.severities:
            return False
        if self.rules:
            wanted: set[str] = {item.strip().lower() for item in self.rules.split(",") if item.strip()}
            if wanted and not ({row.rule_code.lower(), row.code.lower(), row.rule_id.lower()} & wanted):
                return False
        if self.category and row.category.lower() != self.category.strip().lower():
            return False
        if self.path and not path_matches(row.path, self.path.strip()):
            return False
        if self.fix == "safe" and not row.safe_fix:
            return False
        if self.fix == "none" and row.safe_fix:
            return False
        if self.search:
            needle: str = self.search.lower()
            if needle not in row.message.lower() and needle not in row.code.lower() and needle not in row.path.lower():
                return False
        if self.files and row.path not in self.files:
            return False
        if self.language and row.language != self.language:
            return False
        return True


def path_matches(path: str, pattern: str) -> bool:
    """
        Path filter: a prefix (`src/`) or a glob (`src/**/*.c`).

        Parameters
        ----------
        path : str
            Row path.
        pattern : str
            Prefix or glob.

        Returns
        ----------
        bool
            True when the path matches.
    """
    if not pattern:
        return True
    if any(character in pattern for character in "*?["):
        return fnmatch.fnmatch(path, pattern) or fnmatch.fnmatch(path, pattern.replace("**/", ""))
    return path.startswith(pattern)


def candidate_rows(model: ReportModel, filters: ViewFilters) -> tuple[FindingRow, ...]:
    """
        Rows the view filters apply to: the rows shown by the minimum severity, then the suppressed ones when the
        Suppressed toggle is on (plan 25, section 11), then the known ones when the Known toggle is on (plan 36).

        Parameters
        ----------
        model : ReportModel
            The model.
        filters : ViewFilters
            View filters.

        Returns
        ----------
        tuple[FindingRow, ...]
            The rows.
    """
    return model.shown + (model.suppressed if filters.suppressed else ()) + (model.known if filters.known else ())


def filter_rows(rows: Iterable[FindingRow], filters: ViewFilters, *, new_only: bool = False,
                new_indexes: frozenset[int] = frozenset()) -> list[FindingRow]:
    """
        Rows kept by the view filters and the since-last toggle.

        Parameters
        ----------
        rows : Iterable[FindingRow]
            Rows shown by the minimum severity.
        filters : ViewFilters
            View filters.
        new_only : bool
            Since-last toggle.
        new_indexes : frozenset[int]
            Rows new since the reference.

        Returns
        ----------
        list[FindingRow]
            The rows.
    """
    return [row for row in rows if filters.matches(row) and (not new_only or row.index in new_indexes)]


def sort_key(column: str, new_indexes: frozenset[int]) -> Callable[[FindingRow], Any]:
    """
        Sort key of a column; ties keep the default order (severity, path, line, column).

        Parameters
        ----------
        column : str
            Column id.
        new_indexes : frozenset[int]
            Rows new since the reference.

        Returns
        ----------
        Callable[[FindingRow], Any]
            The key.
    """
    def base(row: FindingRow) -> tuple[Any, ...]:
        return (row.review, -SEVERITY_NAMES_ASCENDING.index(row.severity), natural_key(row.path), row.line, row.column)

    keys: dict[str, Callable[[FindingRow], Any]] = {
        "sev": base,
        "code": lambda row: (row.code, base(row)),
        "location": lambda row: (natural_key(row.path), row.line, row.column),
        "message": lambda row: (row.message.lower(), base(row)),
        "fix": lambda row: (not row.safe_fix, base(row)),
        "new": lambda row: (row.index not in new_indexes, base(row)),
        "cnt": lambda row: (not row.counted, base(row)),
        "rule": lambda row: (row.rule_id, base(row)),
        "category": lambda row: (row.category, base(row)),
        "language": lambda row: (row.language, base(row)),
    }
    return keys.get(column, base)


def sort_rows(rows: Iterable[FindingRow], column: str = "sev", reverse: bool = False,
              new_indexes: frozenset[int] = frozenset()) -> list[FindingRow]:
    """
        Rows sorted by a column (default: severity, fatal first, then path, line, column).

        Parameters
        ----------
        rows : Iterable[FindingRow]
            Rows.
        column : str
            Column id.
        reverse : bool
            Reverse order.
        new_indexes : frozenset[int]
            Rows new since the reference.

        Returns
        ----------
        list[FindingRow]
            The rows.
    """
    return sorted(rows, key=sort_key(column, new_indexes), reverse=reverse)


def current_run(app: Any) -> CheckRun | None:
    """
        CheckRun of the report the session shows: the result of the check job that produced `session.analysed`.

        Parameters
        ----------
        app : Any
            The JccsApp.

        Returns
        ----------
        CheckRun | None
            The run, None without a report.
    """
    session: Any = app.session
    analysed: Any = session.analysed
    if analysed is None:
        return None
    kept: Any = session.extra.get(EXTRA_RUN)
    if isinstance(kept, CheckRun) and kept.analysed is analysed:
        return kept
    found: CheckRun | None = None
    for job in reversed(list(app.jobs.jobs)):
        if isinstance(job.result, CheckRun) and job.result.analysed is analysed:
            found = job.result
            break
    if found is None:
        found = CheckRun(analysed, session.report)
    session.extra[EXTRA_RUN] = found
    return found


def current_model(app: Any) -> ReportModel | None:
    """
        Model of the shown report with the current minimum severity, cached per report and severity.

        Parameters
        ----------
        app : Any
            The JccsApp.

        Returns
        ----------
        ReportModel | None
            The model, None without a report.
    """
    run: CheckRun | None = current_run(app)
    if run is None:
        return None
    settings: RunSettings = current(app.session)
    key: tuple[int, str] = (id(run.analysed), settings.min_severity)
    cached: Any = app.session.extra.get(EXTRA_MODEL)
    if isinstance(cached, tuple) and cached[0] == key:
        return cached[1]
    model: ReportModel | None = app.backend.check.model(run, settings.min_severity)
    app.session.extra[EXTRA_MODEL] = (key, model)
    return model


def view_filters(app: Any) -> ViewFilters:
    """
        View filters of the Findings tab (shared so other tabs can ask for a filtered view).

        Parameters
        ----------
        app : Any
            The JccsApp.

        Returns
        ----------
        ViewFilters
            The filters.
    """
    filters: Any = app.session.extra.get(EXTRA_FILTERS)
    return filters if isinstance(filters, ViewFilters) else ViewFilters()


def set_view_filters(app: Any, filters: ViewFilters) -> None:
    """
        Replace the view filters of the Findings tab.

        Parameters
        ----------
        app : Any
            The JccsApp.
        filters : ViewFilters
            The filters.

        Returns
        ----------
        None
            Nothing.
    """
    app.session.extra[EXTRA_FILTERS] = filters


def update_settings(app: Any, **values: Any) -> RunSettings:
    """
        Change run settings, store them (session and state file) and tell every tab (`run-settings`).

        Parameters
        ----------
        app : Any
            The JccsApp.
        **values : Any
            New values.

        Returns
        ----------
        RunSettings
            The new settings.
    """
    settings: RunSettings = replace(current(app.session), **values)
    save_settings(app, settings)
    return settings


def save_settings(app: Any, settings: RunSettings, *, preset: str | None = None, keep_preset: bool = False) -> None:
    """
        Store run settings: session, `state.json` (without `record_history`, UIK-03), then broadcast.

        Parameters
        ----------
        app : Any
            The JccsApp.
        settings : RunSettings
            The settings.
        preset : str | None
            Preset just applied (None: the settings are a change).
        keep_preset : bool
            Whether the applied preset stays unmodified.

        Returns
        ----------
        None
            Nothing.
    """
    from sources.constants import EVENT_RUN_SETTINGS
    from sources.ui.run_settings import persistable

    session: Any = app.session
    old_preset: Any = session.run_settings.get("_preset") if isinstance(session.run_settings, dict) else None
    store(session, settings)
    if preset is not None:
        session.run_settings["_preset"] = {"name": preset, "modified": False}
    elif isinstance(old_preset, dict):
        session.run_settings["_preset"] = {"name": old_preset.get("name"), "modified": bool(old_preset.get("modified")) or not keep_preset}
    if session.root is not None:
        entry: dict[str, Any] = app.state.project(session.root)
        entry["run_settings"] = persistable(settings)
        if "_preset" in session.run_settings:
            entry["run_preset"] = session.run_settings["_preset"]
    app.broadcast(EVENT_RUN_SETTINGS)


def applied_preset(session: Any) -> tuple[str | None, bool]:
    """
        Name of the applied preset and whether a field changed since.

        Parameters
        ----------
        session : Any
            The ProjectSession.

        Returns
        ----------
        tuple[str | None, bool]
            (name, modified).
    """
    preset: Any = session.run_settings.get("_preset") if isinstance(session.run_settings, dict) else None
    if not isinstance(preset, dict):
        return None, False
    return preset.get("name"), bool(preset.get("modified"))


def stale_reasons(app: Any) -> list[str]:
    """
        Why the shown report is stale (ui/04 section 8): run settings changed since the run, configuration changed,
        files changed on disk, fixes written.

        Parameters
        ----------
        app : Any
            The JccsApp.

        Returns
        ----------
        list[str]
            Reasons, empty when the report is current.
    """
    session: Any = app.session
    if session.report is None:
        return []
    reasons: list[str] = []
    ran: Any = session.extra.get(EXTRA_RAN)
    if ran is not None and ran != current(session).analysis_key():
        reasons.append(STALE_SETTINGS)
    for reason in sorted(session.extra.get(EXTRA_STALE, set())):
        if reason not in reasons:
            reasons.append(reason)
    if session.check_error is not None and "the last check failed" not in reasons:
        reasons.append("the last check failed")
    return reasons


def mark_stale(app: Any, reason: str) -> None:
    """
        Mark the report stale for a reason until the next report.

        Parameters
        ----------
        app : Any
            The JccsApp.
        reason : str
            The reason.

        Returns
        ----------
        None
            Nothing.
    """
    reasons: Any = app.session.extra.setdefault(EXTRA_STALE, set())
    if reason not in reasons:
        reasons.add(reason)
        app.refresh_shell()


def track_event(app: Any, event: str) -> None:
    """
        Follow the session events that change the staleness and the cached run (called by the Overview pane, the
        first tab of this plan to receive each event).

        Parameters
        ----------
        app : Any
            The JccsApp.
        event : str
            Session event.

        Returns
        ----------
        None
            Nothing.
    """
    session: Any = app.session
    if event == "check-started":
        session.extra[EXTRA_STARTED] = current(session).analysis_key()
    elif event == "report":
        session.extra[EXTRA_RAN] = session.extra.get(EXTRA_STARTED, current(session).analysis_key())
        session.extra[EXTRA_STALE] = set()
        session.extra.pop(EXTRA_MODEL, None)
        current_run(app)
    elif event == "config" and session.report is not None:
        mark_stale(app, STALE_CONFIG)


@dataclass
class FileNavigation:
    """
        Files of the Findings order, for `{` and `}` on the File screen.
        (dataclass)

        Attributes
        ----------
        files : list[str]
            Files with findings, in the order of the Findings table.
    """

    files: list[str] = field(default_factory=list)

    def neighbour(self, path: str, step: int) -> str | None:
        """
            Previous or next file with findings.

            Parameters
            ----------
            path : str
                Current file.
            step : int
                +1 or -1.

            Returns
            ----------
            str | None
                The file, None at an end.
        """
        if path not in self.files:
            return self.files[0] if self.files else None
        index: int = self.files.index(path) + step
        return self.files[index] if 0 <= index < len(self.files) else None
