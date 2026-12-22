import dataclasses
import json
import sqlite3
import tempfile
from pathlib import Path

from jarbin_toolkit_jartest import JarTest, Assertion

from sources.configs.project import RuleSettings
from sources.constants import HISTORY_FILE_NAME, SCHEMA_VERSION, SNAPSHOT_SCHEMA_VERSION
from sources.enums import Detection, SeverityLevel, StatsSection
from sources.errors.environment import HistoryStoreError
from sources.insights.snapshot import Snapshot, SnapshotDiagnostic, read_snapshot, snapshot_counts, snapshot_path
from sources.insights.stats import build_stats, stats_payload
from sources.insights.store import HistoryStore, RunRecord
from sources.rules.catalog import RuleCatalog
from sources.rules.suppressible import (
    INTERNAL_SUPPRESSIBILITY,
    comment_markers,
    rule_suppressibility,
    tightened_rules,
)
from sources.watch.session import new_and_fixed, new_fixed_suppressed
from tests.JT.helpers import expect_error, suite_exit_code


# Rule ID of C-L3 (Spaces), a suppressible rule.
SPACES_RULE: str = "jccs:epitech/layout_inside_a_function_scope/spaces"


def _record(suppressed: int = 0) -> RunRecord:
    """
        A history row.

        Parameters
        ----------
        suppressed : int
            Its suppressed count.

        Returns
        ----------
        RunRecord
            The row.
    """
    return RunRecord("2026-12-07T10:00:00Z", "3.5.0", "full", 1, 10, 1, 0, 0, 0, 1, 0, 0, 90, "A", 84, "minor", 0, 5, "-", "-",
                     "0123456789abcdef", suppressed=suppressed)


def _diagnostic(code: str, rule_id: str, fingerprint: str, *, suppressed: str = "", counted: bool = True) -> SnapshotDiagnostic:
    """
        A snapshot diagnostic.

        Parameters
        ----------
        code : str
            Rule code.
        rule_id : str
            Rule ID.
        fingerprint : str
            Fingerprint.
        suppressed : str
            Suppression kind ("" when not suppressed).
        counted : bool
            Recorded counted flag.

        Returns
        ----------
        SnapshotDiagnostic
            The diagnostic.
    """
    return SnapshotDiagnostic(rule_id, code, None, SeverityLevel.MINOR, "a.c", 1, counted, Detection.AUTOMATIC, False, False,
                              fingerprint, "c", suppressed)


def _snapshot() -> Snapshot:
    """
        A snapshot with two counted C-L3 findings, one C-L6 finding, one suppressed C-L3 finding and one suppressed
        C-F8 finding (a rule whose only finding is suppressed).

        Returns
        ----------
        Snapshot
            The snapshot.
    """
    diagnostics: tuple[SnapshotDiagnostic, ...] = (
        _diagnostic("C-L3", SPACES_RULE, "f1"),
        _diagnostic("C-L3", SPACES_RULE, "f2"),
        _diagnostic("C-L6", "jccs:epitech/layout_inside_a_function_scope/blank_lines", "f3"),
        _diagnostic("C-L3", SPACES_RULE, "f4", suppressed="inline", counted=False),
        _diagnostic("C-F8", "jccs:epitech/functions/comments_inside_a_function", "f5", suppressed="inline", counted=False),
    )
    run: dict[str, object] = {"id": 1, "started_at": "2026-12-07T10:00:00Z", "version": "3.5.0", "fail_on": "minor", "strict": False}
    return Snapshot("p", "/x", run, {"a.c": 100}, diagnostics, {SPACES_RULE: "Spaces"})


def JT_store_suppressed_column() -> None:
    """
        A new store has `runs.suppressed` (schema 4); a recorded count reads back.

        Returns
        ----------
        None
            Nothing.
    """
    with tempfile.TemporaryDirectory() as temporary:
        directory: Path = Path(temporary)
        store = HistoryStore.open_writer(directory)
        assert store is not None
        store.record("p", Path("/x"), _record(3), 10)
        store.close()
        reader = HistoryStore.open_reader(directory)
        assert reader is not None
        runs = reader.runs("p")
        reader.close()
        Assertion.eq((SCHEMA_VERSION >= 4, [run.record.suppressed for run in runs]), (True, [3]), "suppressed count recorded")
        Assertion.eq(_record().suppressed, 0, "default count")


def JT_store_migration_3_to_4() -> None:
    """
        A schema 3 store (no `runs.suppressed`, no `runs.rules`) is read as is (0 suppressed) and migrated to the
        current schema by the next writer, keeping its runs.

        Returns
        ----------
        None
            Nothing.
    """
    with tempfile.TemporaryDirectory() as temporary:
        directory: Path = Path(temporary)
        store = HistoryStore.open_writer(directory)
        assert store is not None
        store.record("p", Path("/x"), _record(), 10)
        store.close()
        connection = sqlite3.connect(directory / HISTORY_FILE_NAME)
        connection.execute("ALTER TABLE runs DROP COLUMN rules")
        connection.execute("ALTER TABLE runs DROP COLUMN suppressed")
        connection.execute("UPDATE meta SET value = '3' WHERE name = 'schema_version'")
        connection.commit()
        connection.close()
        reader = HistoryStore.open_reader(directory)
        assert reader is not None
        Assertion.eq([run.record.suppressed for run in reader.runs("p")], [0], "schema 3 run read with 0 suppressed")
        reader.close()
        writer = HistoryStore.open_writer(directory)
        assert writer is not None
        writer.record("p", Path("/x"), _record(2), 10)
        writer.close()
        connection = sqlite3.connect(directory / HISTORY_FILE_NAME)
        version: str = connection.execute("SELECT value FROM meta WHERE name = 'schema_version'").fetchone()[0]
        values: list[int] = [row[0] for row in connection.execute("SELECT suppressed FROM runs ORDER BY id")]
        connection.close()
        Assertion.eq((version, values), (str(SCHEMA_VERSION), [0, 2]), "migrated to the current schema, old run kept")


def JT_snapshot_suppressed_entries() -> None:
    """
        A snapshot entry with `suppressed` reads back as suppressed, never counts and stays out of the score
        counts; an entry without the key (schema 2) is not suppressed.

        Returns
        ----------
        None
            Nothing.
    """
    item: SnapshotDiagnostic = _diagnostic("C-L3", SPACES_RULE, "f", suppressed="inline", counted=False)
    Assertion(not item.counts(SeverityLevel.INFO, True), "a suppressed diagnostic counts with another threshold")
    counts = snapshot_counts(_snapshot(), SeverityLevel.INFO, True)
    Assertion.eq(counts.minor, 3, "suppressed diagnostics left out of the score counts")
    with tempfile.TemporaryDirectory() as temporary:
        directory: Path = Path(temporary)
        path: Path = snapshot_path(directory, "p")
        path.parent.mkdir(parents=True)
        entry: dict[str, object] = {"fingerprint": "f", "rule_id": SPACES_RULE, "code": "C-L3", "check": None, "severity": "minor", "path": "a.c",
                                    "line": 1, "counted": False, "detection": "automatic", "review": False, "fixable": False, "language": "c"}
        document: dict[str, object] = {
            "schema_version": SNAPSHOT_SCHEMA_VERSION, "project": {"id": "p", "root": "/x"}, "run": {"fail_on": "minor"}, "files": {"a.c": 3},
            "diagnostics": [entry, {**entry, "fingerprint": "g", "suppressed": "inline"}],
        }
        path.write_text(json.dumps(document), encoding="utf-8")
        snapshot = read_snapshot(directory, "p")
        assert snapshot is not None
        Assertion.eq([item.suppressed for item in snapshot.diagnostics], ["", "inline"], "suppressed read back")
        path.write_text(json.dumps({**document, "schema_version": SNAPSHOT_SCHEMA_VERSION + 1}), encoding="utf-8")
        expect_error(HistoryStoreError, read_snapshot, directory, "p", message="newer snapshot read")


def JT_stats_suppressed_counts() -> None:
    """
        Stats totals leave suppressed diagnostics out and count them in `suppressed`; rule rows carry their
        suppressed count, a rule whose findings are all suppressed comes last with 0 findings; the JSON has the keys.

        Returns
        ----------
        None
            Nothing.
    """
    stats = build_stats(_snapshot(), sections=(StatsSection.RULE, StatsSection.FILE), top=10, min_severity=SeverityLevel.INFO)
    Assertion.eq((stats.diagnostics, stats.counted, stats.suppressed), (3, 3, 2), "totals")
    rules = {row.name: (row.counted, row.total, row.suppressed) for row in stats.sections[0].rows}
    Assertion.eq(rules, {"C-L3": (2, 2, 1), "C-L6": (1, 1, 0), "C-F8": (0, 0, 1)}, "rule rows")
    Assertion.eq(stats.sections[0].rows[-1].name, "C-F8", "suppressed-only rule last")
    Assertion.eq(stats.sections[1].rows[0].total, 3, "file rows without suppressed diagnostics")
    payload = stats_payload(stats, "p")
    Assertion.eq(payload["totals"]["suppressed"], 2, "JSON total")
    Assertion.eq([row["suppressed"] for row in payload["sections"]["rule"]], [1, 0, 1], "JSON rule column")
    Assertion("suppressed" not in payload["sections"]["file"][0], "suppressed column outside the rule section")
    failing = build_stats(_snapshot(), sections=(StatsSection.RULE,), top=10, min_severity=SeverityLevel.INFO, failing_only=True)
    Assertion.eq([row.name for row in failing.sections[0].rows], ["C-L3", "C-L6"], "failing only drops the suppressed-only rule")


def JT_watch_new_fixed_suppressed() -> None:
    """
        Between two watch runs, a finding gone because a directive now suppresses it counts as suppressed, never as
        fixed; all counts are 0 on the first run.

        Returns
        ----------
        None
            Nothing.
    """
    Assertion.eq(new_fixed_suppressed(None, frozenset({"a"}), frozenset()), (0, 0, 0), "first run")
    Assertion.eq(new_fixed_suppressed(frozenset({"a", "b", "c"}), frozenset({"a", "d"}), frozenset({"b"})), (1, 1, 1), "one of each")
    Assertion.eq(new_fixed_suppressed(frozenset({"a"}), frozenset({"a"}), frozenset({"z"})), (0, 0, 0), "suppressed before: no change")
    Assertion.eq(new_and_fixed(frozenset({"a", "b"}), frozenset()), (0, 2), "new_and_fixed unchanged")


def JT_rule_suppressibility() -> None:
    """
        A rule is suppressible with the directive of its language; a fatal rule, a rule file `suppressible = false`
        and a project tightening say why not; internal codes never are.

        Returns
        ----------
        None
            Nothing.
    """
    catalog: RuleCatalog = RuleCatalog.load()
    spaces = catalog.rules[SPACES_RULE]
    header = catalog.rules["jccs:make/global_scope/file_header"]
    fatal = catalog.rules["jccs:epitech/global_scope/inline_assembly"]
    answer = rule_suppressibility(spaces)
    Assertion.eq((answer.suppressible, answer.source, answer.directive, answer.text()), (True, "rule", "// jccs: ignore[C-L3] -- <reason>", "yes"), "C rule")
    Assertion.eq(rule_suppressibility(header).directive, "# jccs: ignore[C-G1] -- <reason>", "Make rule")
    Assertion.eq(rule_suppressibility(fatal).text(), "no (fatal)", "fatal rule")
    Assertion.eq(rule_suppressibility(dataclasses.replace(spaces, suppressible=False)).text(), "no (rule file)", "rule file")
    tightened = tightened_rules(catalog, [RuleSettings("C-L3", suppressible=False), RuleSettings("C-L6"), RuleSettings("C-NOPE", suppressible=False)])
    Assertion.eq(tightened, frozenset({SPACES_RULE}), "tightened rules (unknown selector ignored)")
    project = rule_suppressibility(spaces, tightened)
    Assertion.eq((project.text(), project.to_dict()), ("no (project)", {"suppressible": False, "source": "project", "directive": None}), "project")
    Assertion.eq(INTERNAL_SUPPRESSIBILITY.text(), "no (internal code)", "internal code")
    Assertion.eq((comment_markers("c"), comment_markers("make"), comment_markers("cobol")), (("//",), ("#",), ()), "comment markers")
    Assertion.eq(rule_suppressibility(dataclasses.replace(spaces, language="cobol")).directive, "<comment> jccs: ignore[C-L3] -- <reason>", "unknown language")


# ---------------------------------------------------------------------------
# Run
# ---------------------------------------------------------------------------

# Test group of the suppressed counts of the history, snapshots, stats, watch and rule suppressibility (plan 25).
JTT_JCCS_ENGINE_SuppressionInsights: JarTest = JarTest()
JTT_JCCS_ENGINE_SuppressionInsights.fetch()

if __name__ == "__main__":
    JTT_EXIT_CODE: int = JTT_JCCS_ENGINE_SuppressionInsights.run()
    raise SystemExit(JTT_EXIT_CODE or suite_exit_code(JTT_JCCS_ENGINE_SuppressionInsights))
