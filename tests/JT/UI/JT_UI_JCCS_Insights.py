import json
import sqlite3
import tempfile
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

from jarbin_toolkit_jartest import Assertion, JarTest

from sources.application import main
from sources.constants import (
    HISTORY_FILE_NAME,
    ROOT_COMMAND,
    SNAPSHOT_DIRECTORY_NAME,
    STORE_BUSY,
    STORE_NEWER,
    STORE_NO_DIRECTORY,
)
from sources.services import Services
from sources.ui.backend.insights import (
    NO_RUN_RECORDED,
    ONLY_PARTIAL_RUNS,
    STORE_CORRUPT,
    HistoryLoad,
    InsightsBackend,
    StoreProblem,
    classify,
)
from sources.ui.backend.core import CoreBackend
from sources.ui.controls import missing_controls
from sources.ui.keymap import all_keys, conflicts
from sources.ui.jobs import JobKind
from sources.ui.modals.dialogs import ChoiceModal, InputModal
from sources.ui.tabs.insights import keys as insights_keys
from sources.ui.tabs.insights.controls import CONTROLS
from sources.ui.tabs.insights.modals import BadgeModal, ChecklistModal, CompareModal
from sources.ui.tabs.insights.model import (
    HistoryRange, ScoreOptions, StatsOptions, bar_cells, bar_layout, column_units, command_text, history_argv, lower_min_severity, next_metric,
    score_argv, sparkline, stats_argv, validate_fail_under, validate_limit, validate_top,
)
from tests.JT.UI.helpers import CLEAN_SOURCE, DIRTY_SOURCE, make_app, make_project, make_services, run_pilot, screen_text, temporary_global, tree_snapshot, wait_for, wait_idle
from tests.JT.helpers import suite_exit_code


# Two files: one dirty, one with a single trailing space, so that the sections have several rows.
SOURCES: dict[str, str] = {"src/main.c": DIRTY_SOURCE, "src/util.c": CLEAN_SOURCE.replace("return 0;", "return 0; "), "top.c": CLEAN_SOURCE}


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def jccs(env: Mapping[str, str], cwd: Path, argv: Sequence[str]) -> tuple[int, str, str]:
    """
        Run `jccs <argv>` in process with the test environment.

        Parameters
        ----------
        env : Mapping[str, str]
            Environment.
        cwd : Path
            Working directory.
        argv : Sequence[str]
            Arguments.

        Returns
        ----------
        tuple[int, str, str]
            Exit code, stdout, stderr.
    """
    services: Services = make_services(env, cwd)
    code: int = main(list(argv), services)
    return code, services.stdout.getvalue(), services.stderr.getvalue()


def record(env: Mapping[str, str], root: Path, count: int = 1, argv: Sequence[str] = ("check",)) -> None:
    """
        Record check runs in the temporary history (a plain `jccs check`).

        Parameters
        ----------
        env : Mapping[str, str]
            Environment.
        root : Path
            Project root.
        count : int
            Runs.
        argv : Sequence[str]
            Command line of each run.

        Returns
        ----------
        None
            Nothing.
    """
    for _ in range(count):
        code, _, err = jccs(env, root, argv)
        Assertion(code in (0, 84), f"check failed: {code} {err}")


def backend_of(env: Mapping[str, str], cwd: Path) -> InsightsBackend:
    """
        An insights backend over the test environment.

        Parameters
        ----------
        env : Mapping[str, str]
            Environment.
        cwd : Path
            Working directory.

        Returns
        ----------
        InsightsBackend
            The backend.
    """
    services: Services = make_services(env, cwd)
    return InsightsBackend(services, CoreBackend(services))


async def settle(app: Any, pilot: Any) -> None:
    """
        Wait until the jobs and the callbacks they post are done.

        Parameters
        ----------
        app : Any
            The app.
        pilot : Any
            The pilot.

        Returns
        ----------
        None
            Nothing.
    """
    for _ in range(4):
        await wait_idle(app, pilot)
        await pilot.pause(0.1)
    await wait_idle(app, pilot)


async def wait_modal(app: Any, pilot: Any, kind: type, selector: str) -> bool:
    """
        Wait until a modal of a class is shown and composed.

        Parameters
        ----------
        app : Any
            The app.
        pilot : Any
            The pilot.
        kind : type
            Modal class.
        selector : str
            A widget the composed modal holds.

        Returns
        ----------
        bool
            Whether it showed in time.
    """
    return await wait_for(pilot, lambda: isinstance(app.screen, kind) and bool(app.screen.query(selector)), 10)


def last_job(app: Any, title: str) -> Any:
    """
        Newest job with a title.

        Parameters
        ----------
        app : Any
            The app.
        title : str
            Title.

        Returns
        ----------
        Any
            The job, None when there is none.
    """
    return next((job for job in reversed(app.jobs.jobs) if job.title == title), None)


def text_of(app: Any) -> str:
    """
        The screen as one text.

        Parameters
        ----------
        app : Any
            The app.

        Returns
        ----------
        str
            The text.
    """
    return "\n".join(screen_text(app))


class Context:
    """
        Smallest job context for a body run outside the job manager (the bodies only use `services`).

        Attributes
        ----------
        services : Services
            Seams of the body.
    """

    def __init__(self, services: Services) -> None:
        """
            Create the context.

            Parameters
            ----------
            services : Services
                Seams.

            Returns
            ----------
            None
                Nothing.
        """
        self.services: Services = services


# ---------------------------------------------------------------------------
# Code moves and payload parity (UII-15, UII-18)
# ---------------------------------------------------------------------------

def JT_insights_history_payload_parity() -> None:
    """
        The History payload equals `jccs history --json` with the same range flags (limit, since, all scopes).

        Returns
        ----------
        None
            Nothing.
    """
    with temporary_global() as env, tempfile.TemporaryDirectory() as directory:
        root: Path = make_project(Path(directory) / "demo", SOURCES)
        record(env, root, 2)
        record(env, root, 1, ("check", "src/main.c"))
        backend: InsightsBackend = backend_of(env, root)
        for limit, since, every in ((20, "", False), (2, "7d", True), (0, "2020-01-01", True)):
            loaded: HistoryLoad = backend.load_history(root, limit=limit, since=since, all_scopes=every)
            argv: tuple[str, ...] = history_argv(root, HistoryRange(limit, since, every), as_json=True)
            code, out, _ = jccs(env, root, argv)
            Assertion.eq(code, 0, f"history exit code {argv}")
            Assertion.eq(json.dumps(loaded.payload, indent=2) + "\n", out, f"payload differs for {argv}")
        loaded = backend.load_history(root, limit=20, since="", all_scopes=False)
        Assertion.eq((loaded.recorded, loaded.project_runs, loaded.projects), (2, 3, 1), "counts of the store")
        Assertion(loaded.snapshot_run == loaded.rows[0].id, "snapshot run not marked")


def JT_insights_stats_payload_parity() -> None:
    """
        The Stats export equals `jccs stats --json` with the toolbar flags; `--graph` and `--all-rows` never change it.

        Returns
        ----------
        None
            Nothing.
    """
    with temporary_global() as env, tempfile.TemporaryDirectory() as directory:
        root: Path = make_project(Path(directory) / "demo", SOURCES)
        record(env, root)
        backend: InsightsBackend = backend_of(env, root)
        snapshot: Any = backend.load_snapshot(root).snapshot
        Assertion(snapshot is not None, "no snapshot")
        cases: list[StatsOptions] = [
            StatsOptions(),
            StatsOptions(sections=("rule", "file"), top=1, fail_on="major", min_severity="minor"),
            StatsOptions(sections=("severity",), graph=True, all_rows=True, fail_on="info"),
        ]
        for options in cases:
            loaded: Any = backend.build_stats(snapshot, sections=options.sections, top=options.top, all_rows=options.all_rows,
                                              fail_on=options.fail_on, min_severity=options.min_severity)
            argv: tuple[str, ...] = stats_argv(root, options, as_json=True)
            Assertion("--graph" not in argv and "--all-rows" not in argv, f"export argv: {argv}")
            code, out, _ = jccs(env, root, argv)
            Assertion.eq(code, 0, f"stats exit code {argv}")
            Assertion.eq(json.dumps(loaded.payload, indent=2) + "\n", out, f"payload differs for {argv}")


def JT_insights_stats_sections_named() -> None:
    """
        Every section of `stats` has a title and a row noun (singular, plural): Insights > Stats draws each one,
        Languages included, without a missing key (regression: the UI copy of the nouns had no `language`).

        Returns
        ----------
        None
            Nothing.
    """
    from sources.constants import STATS_SECTION_NOUNS, STATS_SECTION_TITLES
    from sources.enums import StatsSection

    Assertion.eq(sorted(STATS_SECTION_TITLES), sorted(StatsSection), "section titles")
    Assertion.eq(sorted(STATS_SECTION_NOUNS), sorted(StatsSection), "section nouns")
    Assertion(all(len(nouns) == 2 and all(nouns) for nouns in STATS_SECTION_NOUNS.values()), f"nouns: {STATS_SECTION_NOUNS}")


def JT_insights_score_payload_parity() -> None:
    """
        Score JSON, shields JSON and badge equal `jccs score --json`, `--shields` and `--badge`, strict or not, with
        fail under.

        Returns
        ----------
        None
            Nothing.
    """
    with temporary_global() as env, tempfile.TemporaryDirectory() as directory:
        root: Path = make_project(Path(directory) / "demo", SOURCES)
        record(env, root, 2)
        backend: InsightsBackend = backend_of(env, root)
        snapshot: Any = backend.load_snapshot(root).snapshot
        for options in (ScoreOptions(), ScoreOptions(True, 60), ScoreOptions(False, 99)):
            loaded: Any = backend.build_score(root, snapshot, strict=options.strict, fail_under=options.fail_under)
            _, out, _ = jccs(env, root, score_argv(root, options, extra=("--json",)))
            Assertion.eq(json.dumps(loaded.payload, indent=2) + "\n", out, f"score JSON differs for {options}")
            _, out, _ = jccs(env, root, score_argv(root, options, extra=("--shields",)))
            Assertion.eq(InsightsBackend.to_json(loaded.shields, indent=None), out, f"shields differ for {options}")
            badge: Path = Path(directory) / "out" / "badge.svg"
            jccs(env, root, score_argv(root, options, extra=("--badge", str(badge))))
            Assertion.eq(badge.read_text(encoding="utf-8"), loaded.badge, f"badge differs for {options}")
        strict: Any = backend.build_score(root, snapshot, strict=True, fail_under=None)
        Assertion(strict.payload["trend"] is None and strict.reference is not None, "strict: no exported trend, a shown reference")


def JT_insights_history_handler_unchanged() -> None:
    """
        `history --forget` still asks without -y, refuses without a terminal, and forgets through `forget_projects`.

        Returns
        ----------
        None
            Nothing.
    """
    with temporary_global() as env, tempfile.TemporaryDirectory() as directory:
        root: Path = make_project(Path(directory) / "demo")
        code, out, _ = jccs(env, root, ("history", "--forget", "-y"))
        Assertion.eq((code, out), (0, "nothing to forget\n"), "nothing to forget")
        Assertion(not (Path(env["JCCS_GLOBAL_DIR"]) / HISTORY_FILE_NAME).exists(), "forget created the store")
        record(env, root, 2)
        code, _, err = jccs(env, root, ("history", "--forget"))
        Assertion.eq(code, 2, f"forget without a terminal: {err}")
        code, out, _ = jccs(env, root, ("history", "--forget", "-y"))
        Assertion.eq(out, f"forgot 2 runs of {root}\n", "forget output")


# ---------------------------------------------------------------------------
# Model
# ---------------------------------------------------------------------------

def JT_insights_command_lines() -> None:
    """
        Every toolbar value gives the flag of its command (ui/00 section 4.6).

        Returns
        ----------
        None
            Nothing.
    """
    root: Path = Path("/p")
    Assertion.eq(history_argv(root, HistoryRange()), ("history", "-r", "/p", "--limit", "20"), "history default")
    Assertion.eq(history_argv(None, HistoryRange(0, "7d", True), metric="severity"),
                 ("history", "--limit", "0", "--since", "7d", "--all-scopes", "--graph", "--metric", "severity"), "history range and metric")
    Assertion.eq(history_argv(None, HistoryRange(50), metric="score", as_json=True), ("history", "--limit", "50", "--json"), "history JSON")
    Assertion.eq(stats_argv(None, StatsOptions()), ("stats",), "stats default")
    options: StatsOptions = StatsOptions(("file", "rule"), True, 3, True, "major", "minor")
    Assertion.eq(stats_argv(None, options), ("stats", "--by", "rule", "--by", "file", "--top", "3", "--all-rows", "--graph", "--fail-on", "major",
                                             "--min-severity", "minor"), "stats flags")
    Assertion.eq(stats_argv(None, options, as_json=True), ("stats", "--by", "rule", "--by", "file", "--top", "3", "--fail-on", "major",
                                                           "--min-severity", "minor", "--json"), "stats JSON")
    Assertion.eq(score_argv(None, ScoreOptions(True, 60)), ("score", "--strict", "--fail-under", "60"), "score flags")
    Assertion.eq(command_text(("stats", "--top", "5")), "jccs stats --top 5", "command text")
    Assertion.eq(StatsOptions(("rule",)).toggle_section("rule").sections, ("rule",), "the last section stays")
    Assertion.eq(StatsOptions(("rule",)).toggle_section("severity").sections, ("rule", "severity"), "sections keep the CLI order")
    Assertion.eq([next_metric(name) for name in ("counted", "score", "severity")], ["score", "severity", "counted"], "metric cycle")
    Assertion.eq(lower_min_severity("major", "minor"), "minor", "min severity lowered to fail on (ST8)")
    Assertion.eq(HistoryRange.from_state({"limit": -3, "since": 4}), HistoryRange(), "invalid saved range")


def JT_insights_validators() -> None:
    """
        Custom values are checked like the CLI: limit >= 0, top >= 1, fail under 0 to 100, since with the message of
        `history --since`.

        Returns
        ----------
        None
            Nothing.
    """
    Assertion(validate_limit("0") is None and validate_limit("-1") is not None and validate_limit("x") is not None, "limit")
    Assertion(validate_top("1") is None and validate_top("0") is not None, "top")
    Assertion(validate_fail_under("") is None and validate_fail_under("100") is None, "fail under accepted")
    Assertion.eq(validate_fail_under("101"), "--fail-under must be between 0 and 100 (got 101).", "fail under message (SC2)")
    with temporary_global() as env:
        backend: InsightsBackend = backend_of(env, Path(env["HOME"]))
        Assertion(backend.check_since("7d") is None and backend.check_since("2026-11-01") is None, "valid since refused")
        Assertion.eq(backend.check_since("7x"), "Invalid --since value '7x'. Give a date (2026-11-01) or a duration (30m, 12h, 7d, 2w).",
                     "since message")


def JT_insights_chart_levels() -> None:
    """
        The chart uses the levels of `history --graph`: the sparkline equals the CLI row, bars stack eighths, the bar
        width shrinks with the run count.

        Returns
        ----------
        None
            Nothing.
    """
    from sources.subcommands.history.handler import CHART_LEVELS, _levels

    values: list[int] = [37, 48, 40, 41, 37, 52]
    Assertion.eq(sparkline(values, CHART_LEVELS), _levels(values, min(values), max(values), CHART_LEVELS), "sparkline differs from the CLI")
    Assertion.eq(sparkline([5, 5], CHART_LEVELS), _levels([5, 5], 5, 5, CHART_LEVELS), "flat series")
    Assertion.eq(column_units(10, 0, 10, 4), 32, "highest value fills the chart")
    Assertion.eq(column_units(0, 0, 10, 4), 1, "lowest value keeps one eighth")
    Assertion.eq(bar_cells(12, 2, CHART_LEVELS), ["▄", "█"], "bar cells")
    Assertion.eq(bar_layout(5, 100), (4, 1), "few runs: wide bars")
    Assertion.eq(bar_layout(40, 100), (1, 1), "many runs: thin bars")
    Assertion.eq(bar_layout(200, 100), (1, 0), "more runs than columns: no gap")


# ---------------------------------------------------------------------------
# Backend states (ui/10 E80 to E86)
# ---------------------------------------------------------------------------

def JT_insights_store_states() -> None:
    """
        No global directory, relative JCCS_GLOBAL_DIR, corrupt store, newer store, busy errors, missing and malformed
        snapshots are told apart.

        Returns
        ----------
        None
            Nothing.
    """
    with temporary_global() as env, tempfile.TemporaryDirectory() as directory:
        root: Path = make_project(Path(directory) / "demo", SOURCES)
        bare: dict[str, str] = {key: value for key, value in env.items() if key not in ("HOME", "JCCS_GLOBAL_DIR")}
        problem: Any = backend_of(bare, root).load_history(root, limit=20, since="", all_scopes=False).problem
        Assertion(problem is not None and problem.kind == STORE_NO_DIRECTORY, "no global directory")
        relative: dict[str, str] = {**env, "JCCS_GLOBAL_DIR": "relative/dir"}
        problem = backend_of(relative, root).load_snapshot(root).problem
        Assertion(problem is not None and problem.kind == STORE_NO_DIRECTORY and "absolute" in problem.message, "relative JCCS_GLOBAL_DIR")
        backend: InsightsBackend = backend_of(env, root)
        empty: HistoryLoad = backend.load_history(root, limit=20, since="", all_scopes=False)
        Assertion(empty.problem is None and not empty.store_exists and not empty.rows, "no store yet")
        Assertion.eq(backend.load_snapshot(root).missing_reason, NO_RUN_RECORDED, "no run recorded")
        record(env, root, 1, ("check", "src/main.c"))
        Assertion.eq(backend.load_snapshot(root).missing_reason, ONLY_PARTIAL_RUNS, "only partial runs")
        record(env, root)
        global_dir: Path = Path(env["JCCS_GLOBAL_DIR"])
        snapshot_file: Path = next((global_dir / SNAPSHOT_DIRECTORY_NAME).glob("*.json"))
        snapshot_file.write_text("{not json", encoding="utf-8")
        problem = backend.load_snapshot(root).problem
        Assertion(problem is not None and problem.kind == STORE_CORRUPT and "snapshot" in problem.message, "malformed snapshot")
        connection: sqlite3.Connection = sqlite3.connect(global_dir / HISTORY_FILE_NAME)
        connection.execute("UPDATE meta SET value = '999' WHERE name = 'schema_version'")
        connection.commit()
        connection.close()
        problem = backend.load_history(root, limit=20, since="", all_scopes=False).problem
        Assertion(problem is not None and problem.kind == STORE_NEWER, f"newer store: {problem}")
        (global_dir / HISTORY_FILE_NAME).write_bytes(b"this is not a database" * 100)
        for suffix in ("-wal", "-shm"):
            (global_dir / f"{HISTORY_FILE_NAME}{suffix}").unlink(missing_ok=True)
        problem = backend.load_history(root, limit=20, since="", all_scopes=False).problem
        Assertion(problem is not None and problem.kind == STORE_CORRUPT, f"corrupt store: {problem}")
        from sources.errors.environment import HistoryStoreError

        Assertion.eq(classify(HistoryStoreError("Cannot read the history store 'x': database is locked.")).kind, STORE_BUSY, "busy")


def JT_insights_never_creates() -> None:
    """
        Loading History, Stats and Score never creates the global directory, the store, a snapshot or `.JCCS/`
        (ui/07 INVARIANT).

        Returns
        ----------
        None
            Nothing.
    """
    with temporary_global() as env, tempfile.TemporaryDirectory() as directory:
        root: Path = make_project(Path(directory) / "demo", SOURCES, jccs=False)
        before: dict[str, str] = tree_snapshot(Path(directory), Path(env["HOME"]))
        backend: InsightsBackend = backend_of(env, root)
        backend.load_history(root, limit=20, since="", all_scopes=False)
        backend.load_snapshot(root)
        backend.recording_state(root, None, True, backend.global_config_file(), None)
        Assertion(not Path(env["JCCS_GLOBAL_DIR"]).exists(), "global directory created")
        Assertion(not (root / ".JCCS").exists(), ".JCCS created")
        Assertion.eq(tree_snapshot(Path(directory), Path(env["HOME"])), before, "files written")


def JT_insights_no_analysis() -> None:
    """
        Insights never analyses: the loads run with every reference of `check_project` (the engine and each module
        that imported it by name) and `run_check` replaced by a failing function.

        Returns
        ----------
        None
            Nothing.
    """
    import sources.engine.api as engine_api
    import sources.subcommands.check.handler as check_handler
    import sources.watch.session as watch_session

    with temporary_global() as env, tempfile.TemporaryDirectory() as directory:
        root: Path = make_project(Path(directory) / "demo", SOURCES)
        record(env, root, 2)
        calls: list[str] = []

        def refuse(*args: Any, **kwargs: Any) -> Any:
            calls.append("analysis")
            raise AssertionError("analysis called")
        targets: tuple[tuple[Any, str], ...] = ((engine_api, "check_project"), (check_handler, "check_project"),
                                                (watch_session, "check_project"), (check_handler, "run_check"))
        saved: list[tuple[Any, str, Any]] = [(module, name, getattr(module, name)) for module, name in targets]
        try:
            for module, name in targets:
                setattr(module, name, refuse)
            backend: InsightsBackend = backend_of(env, root)
            backend.load_history(root, limit=0, since="", all_scopes=True)
            snapshot: Any = backend.load_snapshot(root).snapshot
            backend.build_stats(snapshot, sections=("rule",), top=3, all_rows=True, fail_on="major", min_severity="info")
            backend.build_score(root, snapshot, strict=True, fail_under=50)
        finally:
            for module, name, value in saved:
                setattr(module, name, value)
        Assertion.eq(calls, [], "an analysis ran")


def JT_insights_forget_body() -> None:
    """
        The forget job body forgets the project (runs and snapshot) with the CLI line, or says nothing to forget;
        `--all` forgets every project.

        Returns
        ----------
        None
            Nothing.
    """
    with temporary_global() as env, tempfile.TemporaryDirectory() as directory:
        first: Path = make_project(Path(directory) / "one", SOURCES)
        second: Path = make_project(Path(directory) / "two", SOURCES)
        record(env, first, 2)
        record(env, second, 1)
        backend: InsightsBackend = backend_of(env, first)
        services: Services = make_services(env, first)
        result: Any = backend.forget_body(first)(Context(services))  # type: ignore[arg-type]
        Assertion.eq(services.stdout.getvalue(), f"forgot 2 runs of {first}\n", "CLI line")
        Assertion.eq(len(result.result), 1, "forgotten projects")
        Assertion(backend.load_snapshot(first).snapshot is None and backend.load_snapshot(second).snapshot is not None, "snapshots")
        services = make_services(env, first)
        backend.forget_body(first)(Context(services))  # type: ignore[arg-type]
        Assertion.eq(services.stdout.getvalue(), "nothing to forget\n", "nothing to forget")
        services = make_services(env, first)
        backend.forget_body(None)(Context(services))  # type: ignore[arg-type]
        Assertion.eq(services.stdout.getvalue(), "forgot 1 projects (1 runs)\n", "forget all line")


def JT_insights_current_numbers() -> None:
    """
        The numbers of the current report equal the run `jccs check` records for the same full check (files,
        lines, severities, counted, review, score, selection signature).

        Returns
        ----------
        None
            Nothing.
    """
    from sources.cli.parser import ArgumentParser
    from sources.subcommands.check.handler import run_check

    with temporary_global() as env, tempfile.TemporaryDirectory() as directory:
        root: Path = make_project(Path(directory) / "demo", SOURCES)
        reports: list[Any] = []
        run_check(ArgumentParser(ROOT_COMMAND).parse(["check"]), make_services(env, root), observe=lambda analysed, shown: reports.append(analysed))
        backend: InsightsBackend = backend_of(env, root)
        current: Any = backend.current_numbers(reports[-1], ("check", "-r", str(root)))
        run: dict[str, Any] = backend.load_history(root, limit=1, since="", all_scopes=False).rows[0].payload
        for key in ("files", "lines", "fatal", "major", "minor", "info", "counted", "review", "score", "grade", "selection"):
            Assertion.eq(getattr(current, key), run[key], f"{key} differs from the recorded run")
        Assertion(not current.partial, "full run seen as partial")
        Assertion(backend.current_numbers(reports[-1], ("check", "src")).partial, "paths not seen as partial")


def JT_insights_recording_state() -> None:
    """
        `Record a full check` is disabled with the file that turns history off, or without a global directory.

        Returns
        ----------
        None
            Nothing.
    """
    with temporary_global() as env, tempfile.TemporaryDirectory() as directory:
        root: Path = make_project(Path(directory) / "demo", SOURCES)
        backend: InsightsBackend = backend_of(env, root)
        Assertion(backend.recording_state(root, None, True, None, None).reason is None, "recording refused")
        global_file: Path = Path(env["JCCS_GLOBAL_DIR"]) / "config.ini"
        state: Any = backend.recording_state(root, None, False, global_file, None)
        Assertion(state.config_file == global_file and str(global_file) in str(state.reason), "global history = false")
        (root / ".JCCS" / ".jccs.ini").write_text("[jccs]\nhistory = false\n", encoding="utf-8")
        state = backend.recording_state(root, None, True, global_file, None)
        Assertion(state.reason is not None and ".jccs.ini" in state.reason, f"project history = false: {state}")
        bare: dict[str, str] = {key: value for key, value in env.items() if key not in ("HOME", "JCCS_GLOBAL_DIR")}
        Assertion(backend_of(bare, root).recording_state(root, None, True, None, None).reason is not None, "no global directory")


# ---------------------------------------------------------------------------
# Keys and coverage
# ---------------------------------------------------------------------------

def JT_insights_keys_and_controls() -> None:
    """
        Every Insights key has its action on the widget that binds it, no key conflicts with a global key, and every
        `history` (but `--projects`, owned by the Projects tab), `stats` and `score` flag has a control row.

        Returns
        ----------
        None
            Nothing.
    """
    from sources.ui.tabs.insights.history import HistoryView
    from sources.ui.tabs.insights.pane import Pane
    from sources.ui.tabs.insights.score import ScoreSparkline, ScoreView
    from sources.ui.tabs.insights.stats import StatsView
    from sources.ui.widgets.run_chart import RunChart

    Assertion(not conflicts(all_keys()), f"conflicts: {conflicts(all_keys())}")
    owners: dict[tuple[str, ...], Any] = {
        tuple(binding.action for binding in insights_keys.TAB_KEYS): Pane,
        tuple(binding.action for binding in insights_keys.STATS_KEYS): StatsView,
    }
    special: dict[str, tuple[Any, str]] = {
        "insights.chart_previous": (RunChart, "cursor"), "insights.chart_next": (RunChart, "cursor"),
        "insights.chart_oldest": (RunChart, "cursor_end"), "insights.chart_newest": (RunChart, "cursor_end"),
        "insights.open_badge": (BadgeModal, "open_badge"), "insights.spark_open": (ScoreSparkline, "open"),
    }
    for binding in insights_keys.KEYS:
        name: str = binding.action.rsplit(".", 1)[-1]
        if binding.action in special:
            owner, name = special[binding.action]
        elif binding in insights_keys.HISTORY_KEYS:
            owner = HistoryView
        elif binding in insights_keys.SCORE_KEYS:
            owner = ScoreView
        else:
            owner = next(cls for actions, cls in owners.items() if binding.action in actions)
        Assertion(hasattr(owner, f"action_{name}"), f"{binding.action}: {owner.__name__}.action_{name} missing")
    missing: list[str] = [item for item in missing_controls(ROOT_COMMAND) if item.split()[0] in ("history", "stats", "score")]
    Assertion(set(missing) <= {"history --projects"}, f"flags without control: {missing}")
    Assertion(all(control.command in ("history", "stats", "score") for control in CONTROLS), "foreign control row")


# ---------------------------------------------------------------------------
# Pilot scenarios
# ---------------------------------------------------------------------------

def JT_insights_history_screen() -> None:
    """
        History lists the recorded runs (UI checks are not recorded), draws the chart, and its range, partial runs
        and metric controls change the `history` flags; the range is kept per project.

        Returns
        ----------
        None
            Nothing.
    """
    with temporary_global() as env, tempfile.TemporaryDirectory() as directory:
        root: Path = make_project(Path(directory) / "demo", SOURCES)
        record(env, root, 3)
        record(env, root, 1, ("check", "src/main.c"))
        app: Any = make_app(env, root, start_tab="insights")

        async def scenario(app: Any, pilot: Any) -> dict[str, Any]:
            await settle(app, pilot)
            seen: dict[str, Any] = {"screen": text_of(app), "rows": app.query_one("#history-table").row_count}
            await pilot.press("a")
            await settle(app, pilot)
            seen["partial"] = (last_job(app, "Load history").argv, app.query_one("#history-table").row_count, last_job(app, "Load history").kind)
            await pilot.press("M")
            await pilot.pause()
            seen["metric"] = (app.pane("insights").metric, app.query_one("#history-command").render())
            await pilot.press("l")
            await wait_modal(app, pilot, ChoiceModal, "#choices")
            app.screen.dismiss("limit:50")
            await settle(app, pilot)
            seen["range"] = last_job(app, "Load history").argv
            seen["state"] = app.state.project(root)["insights"]["range"]
            return seen
        seen: dict[str, Any] = run_pilot(app, scenario)
        Assertion("3 recorded runs, 3 shown. Checks run in this UI are not recorded." in seen["screen"], f"strip: {seen['screen']}")
        Assertion("recorded full check" in seen["screen"], "freshness line missing")
        Assertion.eq(seen["rows"], 3, "full runs listed")
        argv, rows, kind = seen["partial"]
        Assertion("--all-scopes" in argv and rows == 4 and kind is JobKind.READ, f"partial runs: {argv} {rows}")
        Assertion.eq(seen["metric"][0], "score", "metric")
        Assertion("--metric score" in str(seen["metric"][1]), "command shows the metric")
        Assertion("--limit" in seen["range"] and seen["range"][seen["range"].index("--limit") + 1] == "50", f"range argv: {seen['range']}")
        Assertion.eq(seen["state"], {"limit": 50, "since": "", "all_scopes": True}, "range not kept")


def JT_insights_exports() -> None:
    """
        `c` copies the JSON of the shown sub-tab, equal to the command with the same flags; `B` copies the shields.

        Returns
        ----------
        None
            Nothing.
    """
    with temporary_global() as env, tempfile.TemporaryDirectory() as directory:
        root: Path = make_project(Path(directory) / "demo", SOURCES)
        record(env, root, 2)
        app: Any = make_app(env, root, start_tab="insights")

        async def scenario(app: Any, pilot: Any) -> list[str]:
            await settle(app, pilot)
            copies: list[str] = []
            await pilot.press("c")
            copies.append(app.clipboard)
            await pilot.press("]")
            await settle(app, pilot)
            await pilot.press("c")
            copies.append(app.clipboard)
            await pilot.press("]")
            await settle(app, pilot)
            await pilot.press("c")
            copies.append(app.clipboard)
            await pilot.press("B")
            copies.append(app.clipboard)
            return copies
        history, stats, score, shields = run_pilot(app, scenario)
        Assertion.eq(history, jccs(env, root, ("history", "--limit", "20", "--json"))[1], "history JSON")
        Assertion.eq(stats, jccs(env, root, ("stats", "--json"))[1], "stats JSON")
        Assertion.eq(score, jccs(env, root, ("score", "--json"))[1], "score JSON")
        Assertion.eq(shields, jccs(env, root, ("score", "--shields"))[1], "shields JSON")


def JT_insights_forget_confirmation() -> None:
    """
        Forget runs only after its confirmation (`Escape` keeps everything), as a `maintenance` job with `-y`; forget
        all needs the typed word.

        Returns
        ----------
        None
            Nothing.
    """
    from sources.ui.modals.dialogs import ConfirmModal, TypedConfirmModal

    with temporary_global() as env, tempfile.TemporaryDirectory() as directory:
        root: Path = make_project(Path(directory) / "demo", SOURCES)
        other: Path = make_project(Path(directory) / "other", SOURCES)
        record(env, root, 2)
        record(env, other, 1)
        app: Any = make_app(env, root, start_tab="insights")

        async def scenario(app: Any, pilot: Any) -> dict[str, Any]:
            await settle(app, pilot)
            seen: dict[str, Any] = {}
            await pilot.press("F")
            seen["modal"] = await wait_modal(app, pilot, ConfirmModal, "#confirm")
            await pilot.press("escape")
            await settle(app, pilot)
            seen["kept"] = last_job(app, "Forget this project") is None
            await pilot.press("F")
            await wait_modal(app, pilot, ConfirmModal, "#confirm")
            await pilot.click("#confirm")
            await settle(app, pilot)
            job: Any = last_job(app, "Forget this project")
            seen["job"] = (job.argv, job.kind, job.group.value) if job is not None else None
            seen["screen"] = text_of(app)
            app.pane("insights").forget_all()
            seen["typed"] = await wait_modal(app, pilot, TypedConfirmModal, "#confirm")
            seen["disabled"] = app.screen.query_one("#confirm").disabled
            await pilot.click("#typed")
            await pilot.press("a", "l", "l")
            await pilot.click("#confirm")
            await settle(app, pilot)
            job = last_job(app, "Forget all projects")
            seen["all"] = job.argv if job is not None else None
            return seen
        seen: dict[str, Any] = run_pilot(app, scenario)
        Assertion(seen["modal"] and seen["kept"], "forget ran without its confirmation")
        Assertion.eq(seen["job"], (("history", "-r", str(root), "--forget", "-y"), JobKind.MAINTENANCE, "write"), "forget job")
        Assertion("No history yet" in seen["screen"], f"after forget: {seen['screen']}")
        Assertion(seen["typed"] and seen["disabled"], "forget all without a typed confirmation")
        Assertion.eq(seen["all"], ("history", "--forget", "--all", "-y"), "forget all job")
        Assertion.eq(jccs(env, other, ("history", "--json"))[1].count('"id"'), 1, "forget all left the other project")
        Assertion(json.loads(jccs(env, other, ("history", "--json"))[1])["runs"] == [], "other project not forgotten")


def JT_insights_empty_states() -> None:
    """
        Without history: History says so and offers `Record a full check`; Stats and Score say there is no recorded
        full check with the reason (E85); a malformed snapshot is an error state with doctor (E86).

        Returns
        ----------
        None
            Nothing.
    """
    with temporary_global() as env, tempfile.TemporaryDirectory() as directory:
        root: Path = make_project(Path(directory) / "demo", SOURCES)
        app: Any = make_app(env, root, start_tab="insights")

        async def scenario(app: Any, pilot: Any) -> list[str]:
            await settle(app, pilot)
            screens: list[str] = [text_of(app)]
            await pilot.press("]")
            await settle(app, pilot)
            screens.append(text_of(app))
            await pilot.press("]")
            await settle(app, pilot)
            screens.append(text_of(app))
            return screens
        history, stats, score = run_pilot(app, scenario)
        Assertion("No history yet. Each recorded jccs check run is listed here." in history, f"history: {history}")
        Assertion("Record a full check" in history, "no record button")
        for screen in (stats, score):
            Assertion("No recorded full check for this project." in screen and NO_RUN_RECORDED in screen, f"no snapshot: {screen}")
        record(env, root, 1, ("check", "src/main.c"))
        app = make_app(env, root, start_tab="insights")

        async def partial(app: Any, pilot: Any) -> tuple[str, str]:
            await settle(app, pilot)
            history: str = text_of(app)
            await pilot.press("]")
            await settle(app, pilot)
            return history, text_of(app)
        history, stats = run_pilot(app, partial)
        Assertion("only partial runs. a shows them." in history, f"partial only: {history}")
        Assertion(ONLY_PARTIAL_RUNS in stats, f"stats reason: {stats}")
        record(env, root)
        snapshot_file: Path = next((Path(env["JCCS_GLOBAL_DIR"]) / SNAPSHOT_DIRECTORY_NAME).glob("*.json"))
        snapshot_file.write_text("[]", encoding="utf-8")
        app = make_app(env, root, start_tab="insights")

        async def broken(app: Any, pilot: Any) -> tuple[str, bool]:
            await settle(app, pilot)
            await pilot.press("]")
            await settle(app, pilot)
            return text_of(app), app.pane("insights").badge
        screen, badge = run_pilot(app, broken)
        Assertion("Cannot read the recorded check" in screen and "Run doctor" in screen, f"malformed snapshot: {screen}")
        Assertion(badge, "error sub-tab not marked")


def JT_insights_store_errors() -> None:
    """
        A corrupt store is an error state with doctor and retry (E82); a busy store retries three times, then asks
        for Retry (E81).

        Returns
        ----------
        None
            Nothing.
    """
    import sources.ui.tabs.insights.pane as pane_module

    with temporary_global() as env, tempfile.TemporaryDirectory() as directory:
        root: Path = make_project(Path(directory) / "demo", SOURCES)
        record(env, root)
        (Path(env["JCCS_GLOBAL_DIR"]) / HISTORY_FILE_NAME).write_bytes(b"garbage" * 200)
        app: Any = make_app(env, root, start_tab="insights")

        async def scenario(app: Any, pilot: Any) -> str:
            await settle(app, pilot)
            return text_of(app)
        screen: str = run_pilot(app, scenario)
        Assertion("Cannot read the history store" in screen and "Run doctor" in screen and "Retry" in screen, f"corrupt: {screen}")

    class BusyBackend(InsightsBackend):
        """
            Backend whose store is always busy.
            (InsightsBackend -> BusyBackend)
        """

        def load_history(self, root: Path, *, limit: int, since: str, all_scopes: bool) -> HistoryLoad:
            """
                A busy store.

                Parameters
                ----------
                root : Path
                    Root.
                limit : int
                    Limit.
                since : str
                    Since.
                all_scopes : bool
                    All scopes.

                Returns
                ----------
                HistoryLoad
                    The busy state.
            """
            return HistoryLoad("x", problem=StoreProblem(STORE_BUSY, "Cannot read the history store: database is locked."))

    saved: float = pane_module.BUSY_DELAY
    pane_module.BUSY_DELAY = 0.05
    try:
        with temporary_global() as env, tempfile.TemporaryDirectory() as directory:
            root = make_project(Path(directory) / "demo", SOURCES)
            app = make_app(env, root, start_tab="insights")
            app.backend.insights = BusyBackend(app.services, app.backend.core)

            async def busy(app: Any, pilot: Any) -> tuple[str, int]:
                await wait_for(pilot, lambda: app.pane("insights").busy_tries >= 3, 20)
                await settle(app, pilot)
                return text_of(app), sum(1 for job in app.jobs.jobs if job.title == "Load history")
            screen, loads = run_pilot(app, busy)
            Assertion("History is locked by another jccs process. Press Retry." in screen, f"busy: {screen}")
            Assertion(loads >= 4, f"retries: {loads}")
    finally:
        pane_module.BUSY_DELAY = saved


def JT_insights_record_full_check() -> None:
    """
        `!` runs a recording `jccs check` (no `--no-history`): one more run in the store, History reloads, and the
        stale strip goes away.

        Returns
        ----------
        None
            Nothing.
    """
    with temporary_global() as env, tempfile.TemporaryDirectory() as directory:
        root: Path = make_project(Path(directory) / "demo", SOURCES)
        app: Any = make_app(env, root, start_tab="insights")

        async def scenario(app: Any, pilot: Any) -> tuple[tuple[str, ...], str]:
            await settle(app, pilot)
            await pilot.press("!")
            await settle(app, pilot)
            check: Any = next(job for job in reversed(app.jobs.jobs) if job.kind is JobKind.CHECK)
            await pilot.press("]")
            await settle(app, pilot)
            return check.argv, text_of(app)
        argv, stats = run_pilot(app, scenario)
        Assertion.eq(argv, ("check", "-r", str(root)), "record argv")
        runs: list[Any] = json.loads(jccs(env, root, ("history", "--json"))[1])["runs"]
        Assertion.eq(len(runs), 1, "the check was not recorded")
        Assertion("Top rules" in stats and "is newer and not recorded" not in stats, f"stats after record: {stats}")


def JT_insights_stats_toolbar() -> None:
    """
        Stats controls: view, top, all rows, fail on, min severity and sections change the `stats` flags; another
        fail on says the counts were recomputed; a UI check newer than the snapshot shows the stale strip.

        Returns
        ----------
        None
            Nothing.
    """
    with temporary_global() as env, tempfile.TemporaryDirectory() as directory:
        root: Path = make_project(Path(directory) / "demo", SOURCES)
        record(env, root)
        app: Any = make_app(env, root, start_tab="insights")

        async def scenario(app: Any, pilot: Any) -> dict[str, Any]:
            await settle(app, pilot)
            await pilot.press("]")
            await settle(app, pilot)
            seen: dict[str, Any] = {"screen": text_of(app)}
            view: Any = app.pane("insights").stats_view
            view.focus()
            await pilot.press("v")
            await settle(app, pilot)
            seen["graph"] = str(app.query_one("#stats-command").render())
            await pilot.press("plus")
            await pilot.pause(0.3)
            await settle(app, pilot)
            seen["top"] = last_job(app, "Recompute stats").argv
            await pilot.press("a", "greater_than_sign")
            await pilot.pause(0.3)
            await settle(app, pilot)
            seen["rows"] = last_job(app, "Recompute stats").argv
            await pilot.press("f")
            await wait_modal(app, pilot, ChoiceModal, "#choices")
            app.screen.dismiss("major")
            await pilot.pause(0.3)
            await settle(app, pilot)
            seen["fail_on"] = (last_job(app, "Recompute stats").argv, text_of(app))
            await pilot.press("b")
            await wait_modal(app, pilot, ChecklistModal, "#checklist")
            app.screen.dismiss(["rule"])
            await pilot.pause(0.3)
            await settle(app, pilot)
            seen["by"] = last_job(app, "Recompute stats").argv
            return seen
        seen: dict[str, Any] = run_pilot(app, scenario)
        Assertion("is newer and not recorded" in seen["screen"], "stale strip missing (E87)")
        Assertion("Top rules" in seen["screen"] and "Severities" in seen["screen"], "sections missing")
        Assertion(seen["graph"].endswith("--graph"), f"bars view: {seen['graph']}")
        Assertion("--top" in seen["top"] and "11" in seen["top"], f"top: {seen['top']}")
        Assertion("--all-rows" in seen["rows"] and "--min-severity" in seen["rows"], f"all rows and min severity: {seen['rows']}")
        argv, screen = seen["fail_on"]
        Assertion("--fail-on" in argv and "major" in argv and "recomputed for fail on major" in screen, f"fail on: {argv}")
        Assertion(seen["by"][seen["by"].index("--by") + 1] == "rule" and seen["by"].count("--by") == 1, f"by: {seen['by']}")


def JT_insights_score_screen() -> None:
    """
        Score shows the gauge, the formula and the trend; strict recomputes; fail under is informational and kept;
        the badge is saved through the badge dialog as `jccs score --badge` writes it.

        Returns
        ----------
        None
            Nothing.
    """
    with temporary_global() as env, tempfile.TemporaryDirectory() as directory:
        root: Path = make_project(Path(directory) / "demo", SOURCES)
        record(env, root, 2)
        app: Any = make_app(env, root, start_tab="insights")
        badge: Path = root / "badges" / "style.svg"

        async def scenario(app: Any, pilot: Any) -> dict[str, Any]:
            await settle(app, pilot)
            app.pane("insights").select_sub_tab("score")
            await settle(app, pilot)
            seen: dict[str, Any] = {"screen": text_of(app)}
            app.pane("insights").score_view.focus()
            await pilot.press("t")
            await settle(app, pilot)
            seen["strict"] = (last_job(app, "Load score").argv, app.pane("insights").score.payload["strict"], text_of(app))
            await pilot.press("u")
            await wait_modal(app, pilot, InputModal, "#value")
            app.screen.dismiss("100")
            await settle(app, pilot)
            seen["fail_under"] = (text_of(app), app.state.project(root)["insights"]["fail_under"])
            await pilot.press("b")
            await wait_modal(app, pilot, BadgeModal, "#badge-path")
            app.screen.query_one("#badge-path").value = str(badge)
            await pilot.click("#confirm")
            await settle(app, pilot)
            seen["status"] = str(app.screen.query_one("#badge-status").render())
            return seen
        seen: dict[str, Any] = run_pilot(app, scenario)
        screen: str = seen["screen"]
        Assertion("/ 100" in screen and "grade" in screen and "weighted = 10 x fatal" in screen, f"score: {screen}")
        Assertion("Trend" in screen, "trend missing")
        Assertion("Current report of this UI (not recorded)" in screen, "current report line missing")
        argv, strict, strict_screen = seen["strict"]
        Assertion("--strict" in argv and strict and "review" in strict_screen, f"strict: {argv}")
        Assertion("not met" in seen["fail_under"][0] and seen["fail_under"][1] == 100, f"fail under: {seen['fail_under']}")
        Assertion(badge.is_file(), "badge not written")
        expected: Path = Path(directory) / "expected.svg"
        jccs(env, root, ("score", "--strict", "--badge", str(expected)))
        Assertion.eq(badge.read_text(encoding="utf-8"), expected.read_text(encoding="utf-8"), "badge differs from score --strict --badge")
        Assertion("o opens it" in seen["status"], f"badge status: {seen['status']}")


def JT_insights_compare() -> None:
    """
        `Enter` on the snapshot run compares it with the current report and adds the new and fixed findings; two
        marked runs compare with each other.

        Returns
        ----------
        None
            Nothing.
    """
    with temporary_global() as env, tempfile.TemporaryDirectory() as directory:
        root: Path = make_project(Path(directory) / "demo", SOURCES)
        record(env, root, 2)
        app: Any = make_app(env, root, start_tab="insights")

        async def scenario(app: Any, pilot: Any) -> list[str]:
            await settle(app, pilot)
            texts: list[str] = []
            app.query_one("#history-table").focus()
            await pilot.press("enter")
            await settle(app, pilot)
            await wait_modal(app, pilot, CompareModal, "#compare-text")
            texts.append(app.screen.text + str(app.screen.query("#compare-findings").first().render() if app.screen.query("#compare-findings") else ""))
            await pilot.press("escape")
            await wait_for(pilot, lambda: not isinstance(app.screen, CompareModal), 10)
            await pilot.press("m", "down", "m", "enter")
            await wait_modal(app, pilot, CompareModal, "#compare-text")
            texts.append(app.screen.text if isinstance(app.screen, CompareModal) else "")
            return texts
        current, runs = run_pilot(app, scenario)
        Assertion("Current report (UI run #1)" in current and "Score" in current and "Counted" in current, f"compare: {current}")
        Assertion("same selection signature" in current, f"selection note: {current}")
        Assertion("New 0" in current, f"new and fixed: {current}")
        Assertion(runs.count("Run #") == 2 and "fail on minor in both runs" in runs, f"two runs: {runs}")


# ---------------------------------------------------------------------------
# Run
# ---------------------------------------------------------------------------

# Test group of the Insights tab of jccs ui (ui/07, ui/11 Insights).
JTT_JCCS_UI_Insights: JarTest = JarTest()
JTT_JCCS_UI_Insights.fetch()

if __name__ == "__main__":
    JTT_EXIT_CODE: int = JTT_JCCS_UI_Insights.run()
    raise SystemExit(JTT_EXIT_CODE or suite_exit_code(JTT_JCCS_UI_Insights))
