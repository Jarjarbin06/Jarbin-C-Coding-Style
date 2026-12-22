import dataclasses
import os
import sqlite3
import stat
import subprocess
import tempfile
from fractions import Fraction
from pathlib import Path

from jarbin_toolkit_jartest import JarTest, Assertion

from sources.constants import HISTORY_FILE_NAME, LEGACY_HISTORY_FILE_NAME, PROJECT_GITIGNORE, SCHEMA_VERSION, STATUS_FILE_NAME
from sources.diagnostics.model import Diagnostic, Location
from sources.enums import Detection, ExitCode, RunScope, RunState, SeverityLevel
from sources.errors.environment import HistoryStoreError
from sources.insights.recorder import RunStatus, format_status, state_of, write_status
from sources.insights.score import ScoreCounts, compute_score, count_code_lines, count_diagnostics, grade_of, score_files
from sources.insights.recorder import git_metadata, utc_timestamp
from sources.insights.store import HistoryStore, RunRecord, global_directory, legacy_history_file, project_id
from tests.JT.helpers import expect_error, suite_exit_code


# Worked examples of plan 13 section 7.2: fatal, major, minor, review, lines, expected score and grade. The review
# column only counts with strict heuristics, which is how count_diagnostics fills it.
SCORE_VECTORS: tuple[tuple[int, int, int, int, int, int, str], ...] = (
    (0, 0, 0, 0, 2400, 100, "A"),
    (0, 0, 3, 0, 4000, 93, "A"),
    (0, 1, 2, 0, 2400, 83, "B"),
    (0, 2, 4, 0, 5000, 83, "B"),
    (0, 1, 2, 4, 2400, 77, "C"),
    (0, 2, 6, 0, 2000, 63, "D"),
    (0, 3, 5, 0, 2000, 59, "E"),
    (0, 6, 31, 0, 6214, 56, "E"),
    (0, 0, 12, 0, 600, 45, "F"),
    (1, 4, 10, 0, 1500, 32, "F"),
)


def _diagnostic(severity: SeverityLevel, *, review: bool = False, detection: Detection = Detection.AUTOMATIC) -> Diagnostic:
    """
        A minimal diagnostic.

        Parameters
        ----------
        severity : SeverityLevel
            Its severity.
        review : bool
            Whether it is a heuristic review item.
        detection : Detection
            Its detection level.

        Returns
        ----------
        Diagnostic
            The diagnostic.
    """
    return Diagnostic("c/r", None, "C-X1", severity, "m", Location("a.c", 1, 1), detection, review)


def JT_score_formula_vectors() -> None:
    """
        The score follows the worked examples of plan 13 (rounding half up: 62.5 gives 63).

        Returns
        ----------
        None
            Nothing.
    """
    for fatal, major, minor, review, lines, expected, grade in SCORE_VECTORS:
        score = compute_score(ScoreCounts(fatal, major, minor, 0, review), lines)
        Assertion.eq((score.value, score.grade), (expected, grade), f"score of {(fatal, major, minor, review, lines)}")
    Assertion.eq(compute_score(ScoreCounts(0, 2, 6, 0, 0), 2000).density, Fraction(6), "density")
    Assertion.eq(compute_score(ScoreCounts(), 0).value, 100, "empty project")
    Assertion.eq(compute_score(ScoreCounts(info=50), 100).value, 100, "info weighs 0")
    Assertion.eq(compute_score(ScoreCounts(minor=3), 10).lines, 10, "lines kept")
    Assertion.eq(compute_score(ScoreCounts(minor=3), 10).density, compute_score(ScoreCounts(minor=3), 1000).density, "kloc at least 1")


def JT_score_grades() -> None:
    """
        Grade thresholds: A from 90, B from 80, C from 70, D from 60, E from 50, F below.

        Returns
        ----------
        None
            Nothing.
    """
    cases: dict[int, str] = {100: "A", 90: "A", 89: "B", 80: "B", 79: "C", 70: "C", 69: "D", 60: "D", 59: "E", 50: "E", 49: "F", 0: "F"}
    for value, grade in cases.items():
        Assertion.eq(grade_of(value), grade, f"grade of {value}")


def JT_score_counts() -> None:
    """
        Only counted diagnostics weigh; review items count apart and only with strict heuristics; manual items never.

        Returns
        ----------
        None
            Nothing.
    """
    diagnostics: list[Diagnostic] = [
        _diagnostic(SeverityLevel.FATAL),
        _diagnostic(SeverityLevel.MAJOR),
        _diagnostic(SeverityLevel.MINOR),
        _diagnostic(SeverityLevel.INFO),
        _diagnostic(SeverityLevel.MAJOR, review=True, detection=Detection.HEURISTIC),
        _diagnostic(SeverityLevel.MAJOR, detection=Detection.MANUAL),
    ]
    Assertion.eq(count_diagnostics(diagnostics, SeverityLevel.MINOR, False), ScoreCounts(1, 1, 1, 0, 0), "default counts")
    Assertion.eq(count_diagnostics(diagnostics, SeverityLevel.MAJOR, False), ScoreCounts(1, 1, 0, 0, 0), "fail_on major")
    Assertion.eq(count_diagnostics(diagnostics, SeverityLevel.INFO, True), ScoreCounts(1, 1, 1, 1, 1), "strict counts")
    Assertion.eq(count_code_lines("int a;\n\n  \t\r\n// c\n#define X 1\n\f\n"), 3, "non-blank lines")
    Assertion.eq(count_code_lines(""), 0, "empty text")
    score = score_files(diagnostics, {"a.c": "x\n" * 2000}, fail_on=SeverityLevel.MINOR, strict_heuristics=False)
    Assertion.eq((score.lines, score.weighted), (2000, Fraction(14)), "score of files")


def JT_status_line() -> None:
    """
        The status line has six fields; an error writes "-" for the counts and the score.

        Returns
        ----------
        None
            Nothing.
    """
    Assertion.eq(format_status(RunStatus(RunState.FAIL, 37, 5, 56, 1764853392, RunScope.FULL)), "fail 37 5 56 1764853392 full\n", "fail line")
    Assertion.eq(format_status(RunStatus(RunState.PASS, 0, 0, 100, 1, RunScope.PARTIAL)), "pass 0 0 100 1 partial\n", "pass line")
    Assertion.eq(format_status(RunStatus(RunState.ERROR, 3, 1, 90, 2, RunScope.FULL)), "error - - - 2 full\n", "error line")
    Assertion.eq((state_of(ExitCode.OK), state_of(ExitCode.FINDINGS)), (RunState.PASS, RunState.FAIL), "states")
    for code in (ExitCode.INTERNAL, ExitCode.CONFIG, ExitCode.ENVIRONMENT):
        Assertion.eq(state_of(code), RunState.ERROR, f"state of {code}")
    Assertion("status" in PROJECT_GITIGNORE.splitlines(), "status file not git-ignored")


def JT_status_write() -> None:
    """
        The status file is replaced atomically, only in an existing JCCS directory, without temporary leftovers.

        Returns
        ----------
        None
            Nothing.
    """
    with tempfile.TemporaryDirectory() as temporary:
        directory: Path = Path(temporary) / ".JCCS"
        status: RunStatus = RunStatus(RunState.PASS, 0, 0, 100, 10, RunScope.FULL)
        Assertion(not write_status(directory, status), "JCCS directory created")
        Assertion(not directory.exists(), "JCCS directory created")
        directory.mkdir()
        Assertion(write_status(directory, status), "status not written")
        Assertion(write_status(directory, RunStatus(RunState.FAIL, 2, 0, 80, 11, RunScope.FULL)), "status not replaced")
        Assertion.eq((directory / STATUS_FILE_NAME).read_text(encoding="ascii"), "fail 2 0 80 11 full\n", "content")
        Assertion.eq(sorted(os.listdir(directory)), [STATUS_FILE_NAME], "temporary file left")


def _record(score: int = 90, scope: str = "full", started: str = "2026-12-07T10:00:00Z") -> RunRecord:
    """
        A history row.

        Parameters
        ----------
        score : int
            Its score.
        scope : str
            "full" or "partial".
        started : str
            Its start time.

        Returns
        ----------
        RunRecord
            The row.
    """
    return RunRecord(started, "2.2.0", scope, 3, 100, 2, 1, 0, 1, 1, 0, 0, score, grade_of(score), 84, "minor", 0, 12, "main", "abc", "0123456789abcdef")


def JT_store_location() -> None:
    """
        The global directory is JCCS_GLOBAL_DIR (absolute only), else $HOME/.JCCS-global, else none; project ids are
        16 hexadecimal characters of the resolved root.

        Returns
        ----------
        None
            Nothing.
    """
    Assertion.eq(global_directory({"JCCS_GLOBAL_DIR": "/data/g", "HOME": "/home/u"}), Path("/data/g"), "override")
    Assertion.eq(global_directory({"HOME": "/home/u"}), Path("/home/u/.JCCS-global"), "home")
    Assertion(global_directory({}) is None, "directory without HOME")
    expect_error(HistoryStoreError, global_directory, {"JCCS_GLOBAL_DIR": "relative"})
    with tempfile.TemporaryDirectory() as directory:
        root: Path = Path(directory)
        identifier: str = project_id(root)
        Assertion(len(identifier) == 16 and int(identifier, 16) >= 0, "id format")
        Assertion.eq(project_id(root / "x" / ".."), identifier, "id of the same resolved root")
        Assertion(project_id(root / "other") != identifier, "same id for another root")
    Assertion.eq(utc_timestamp(0), "1970-01-01T00:00:00Z", "UTC timestamp")


def JT_store_write_read() -> None:
    """
        The store is created private (0700 directory, 0600 file), records and prunes in one transaction, lists full
        or every run newest first, filters by time, and forgets one or every project.

        Returns
        ----------
        None
            Nothing.
    """
    with tempfile.TemporaryDirectory() as temporary:
        directory: Path = Path(temporary) / "global"
        Assertion(HistoryStore.open_reader(directory) is None, "reader created a store")
        Assertion(HistoryStore.open_writer(directory, create=False) is None, "writer created a store")
        Assertion(not directory.exists(), "directory created")
        store = HistoryStore.open_writer(directory)
        assert store is not None
        for index in range(15):
            store.record("p1", Path("/x/one"), _record(score=50 + index, scope="partial" if index == 7 else "full", started=f"2026-12-07T10:00:{index:02d}Z"), 10)
        store.record("p2", Path("/x/two"), _record(), 10)
        store.close()
        Assertion.eq(stat.S_IMODE(directory.stat().st_mode), 0o700, "directory mode")
        Assertion.eq(stat.S_IMODE((directory / HISTORY_FILE_NAME).stat().st_mode), 0o600, "file mode")
        reader = HistoryStore.open_reader(directory)
        assert reader is not None
        full = reader.runs("p1")
        every = reader.runs("p1", all_scopes=True)
        Assertion.eq((len(full), len(every)), (9, 10), "retention and scopes")
        Assertion.eq([run.record.score for run in every[:2]], [64, 63], "newest first")
        Assertion.eq(len(reader.runs("p1", all_scopes=True, since="2026-12-07T10:00:12Z")), 3, "since")
        Assertion.eq(len(reader.runs("p1", limit=2)), 2, "limit")
        projects = reader.projects()
        Assertion.eq([(entry.id, entry.runs) for entry in projects], [("p1", 10), ("p2", 1)], "registry order (newest run first)")
        Assertion.eq(projects[0].last_full.record.score if projects[0].last_full else None, 64, "last full run")
        reader.close()
        writer = HistoryStore.open_writer(directory, create=False)
        assert writer is not None
        Assertion.eq([(item.id, item.runs) for item in writer.forget("p1")], [("p1", 10)], "forget one")
        Assertion.eq(writer.forget("p1"), [], "forget twice")
        Assertion.eq([item.id for item in writer.forget(None)], ["p2"], "forget all")
        writer.close()


def JT_store_rulesets() -> None:
    """
        The 3.0.0 store is a new file created at schema 3 with `runs.rulesets` and `runs.addons` (plan 13, INS-25;
        plan 22, SET-12; plan 18, section 10.5):
        runs keep their sets, a row without sets reads as none, an unreadable value as none, and the 2.x file next to
        it is neither opened nor changed.

        Returns
        ----------
        None
            Nothing.
    """
    with tempfile.TemporaryDirectory() as temporary:
        directory: Path = Path(temporary)
        Assertion(legacy_history_file(directory) is None and legacy_history_file(None) is None, "2.x store found in an empty directory")
        (directory / LEGACY_HISTORY_FILE_NAME).write_bytes(b"2.x" * 100)
        Assertion.eq(legacy_history_file(directory), directory / LEGACY_HISTORY_FILE_NAME, "2.x store not found")
        store = HistoryStore.open_writer(directory)
        assert store is not None
        store.record("p1", Path("/x/one"), dataclasses.replace(_record(), rulesets='{"c":"jccs:linux"}'), 10)
        store.record("p1", Path("/x/one"), _record(started="2026-12-07T10:00:01Z"), 10)
        store.close()
        Assertion.eq((directory / LEGACY_HISTORY_FILE_NAME).read_bytes(), b"2.x" * 100, "2.x store changed")
        connection = sqlite3.connect(directory / HISTORY_FILE_NAME)
        version: str = connection.execute("SELECT value FROM meta WHERE name = 'schema_version'").fetchone()[0]
        columns: list[str] = [row[1] for row in connection.execute("PRAGMA table_info(runs)")]
        connection.close()
        Assertion.eq((version, SCHEMA_VERSION, columns[-4:]), (str(SCHEMA_VERSION), 5, ["rulesets", "addons", "suppressed", "rules"]),
                     "schema 5 with runs.rulesets, runs.addons, runs.suppressed and runs.rules")
        reader = HistoryStore.open_reader(directory)
        assert reader is not None
        runs = reader.runs("p1")
        reader.close()
        Assertion.eq([run.record.ruleset_map() for run in runs], [{}, {"c": "jccs:linux"}], "recorded sets")
        Assertion.eq(dataclasses.replace(_record(), rulesets="not json").ruleset_map(), {}, "unreadable sets")
        Assertion.eq(dataclasses.replace(_record(), rulesets="[1]").ruleset_map(), {}, "sets that are not an object")


def JT_store_rule_counts() -> None:
    """
        Schema 5 keeps the findings of each rule of a run (plan 36, POLISH-10): `rule_map` reads them back, None for a
        run recorded before (""), or an unreadable column; a schema 4 store is read as is and migrated by the next
        writer, its runs keeping "".

        Returns
        ----------
        None
            Nothing.
    """
    Assertion.eq(dataclasses.replace(_record(), rules='{"jccs:c/a":2,"jccs:c/b":1}').rule_map(), {"jccs:c/a": 2, "jccs:c/b": 1}, "counts")
    Assertion.eq((_record().rule_map(), dataclasses.replace(_record(), rules="{}").rule_map()), (None, {}), "unknown and clean")
    Assertion.eq([dataclasses.replace(_record(), rules=text).rule_map() for text in ("not json", "[1]")], [None, None], "unreadable")
    with tempfile.TemporaryDirectory() as temporary:
        directory: Path = Path(temporary)
        store = HistoryStore.open_writer(directory)
        assert store is not None
        store.record("p", Path("/x"), _record(), 10)
        store.close()
        connection = sqlite3.connect(directory / HISTORY_FILE_NAME)
        connection.execute("ALTER TABLE runs DROP COLUMN rules")
        connection.execute("UPDATE meta SET value = '4' WHERE name = 'schema_version'")
        connection.commit()
        connection.close()
        reader = HistoryStore.open_reader(directory)
        assert reader is not None
        Assertion.eq([run.record.rule_map() for run in reader.runs("p")], [None], "schema 4 run read")
        reader.close()
        writer = HistoryStore.open_writer(directory)
        assert writer is not None
        writer.record("p", Path("/x"), dataclasses.replace(_record(), rules='{"jccs:c/a":1}'), 10)
        writer.close()
        reader = HistoryStore.open_reader(directory)
        assert reader is not None
        Assertion.eq([run.record.rule_map() for run in reader.runs("p")], [{"jccs:c/a": 1}, None], "migrated, old run kept")
        reader.close()


def JT_store_unusable() -> None:
    """
        A corrupt store, a store without schema version, or one written by a newer JCCS raises HistoryStoreError.

        Returns
        ----------
        None
            Nothing.
    """
    with tempfile.TemporaryDirectory() as temporary:
        directory: Path = Path(temporary)
        store = HistoryStore.open_writer(directory)
        assert store is not None
        store.close()
        connection = sqlite3.connect(directory / HISTORY_FILE_NAME)
        connection.execute("UPDATE meta SET value = ? WHERE name = 'schema_version'", (str(SCHEMA_VERSION + 1),))
        connection.commit()
        connection.close()
        expect_error(HistoryStoreError, HistoryStore.open_reader, directory, message="newer store opened for reading")
        expect_error(HistoryStoreError, HistoryStore.open_writer, directory, message="newer store opened for writing")
        connection = sqlite3.connect(directory / HISTORY_FILE_NAME)
        connection.execute("DELETE FROM meta WHERE name = 'schema_version'")
        connection.commit()
        connection.close()
        expect_error(HistoryStoreError, HistoryStore.open_reader, directory, message="store without schema version opened for reading")
        expect_error(HistoryStoreError, HistoryStore.open_writer, directory, message="store without schema version opened for writing")
        for name in os.listdir(directory):
            os.unlink(directory / name)
        (directory / HISTORY_FILE_NAME).write_bytes(b"not a database" * 100)
        expect_error(HistoryStoreError, HistoryStore.open_reader, directory)
        expect_error(HistoryStoreError, HistoryStore.open_writer, directory)


def JT_git_metadata() -> None:
    """
        Branch and full commit of a work tree; "-" outside git.

        Returns
        ----------
        None
            Nothing.
    """
    with tempfile.TemporaryDirectory() as temporary:
        root: Path = Path(temporary).resolve()
        isolation: dict[str, str] = {"GIT_CONFIG_GLOBAL": "/dev/null", "GIT_CONFIG_NOSYSTEM": "1", "GIT_CEILING_DIRECTORIES": str(root.parent)}
        saved: dict[str, str | None] = {name: os.environ.get(name) for name in isolation}
        try:
            os.environ.update(isolation)
            Assertion.eq(git_metadata(root), ("-", "-"), "outside git")
            for command in (["init", "-q", "-b", "trunk"], ["-c", "user.email=a@b", "-c", "user.name=t", "commit", "-q", "--allow-empty", "-m", "x"]):
                subprocess.run(["git", "-C", str(root), *command], check=True, capture_output=True)
            branch, commit = git_metadata(root)
            Assertion.eq((branch, len(commit)), ("trunk", 40), "work tree")
        finally:
            for name, value in saved.items():
                if value is None:
                    os.environ.pop(name, None)
                else:
                    os.environ[name] = value


# ---------------------------------------------------------------------------
# Run
# ---------------------------------------------------------------------------

# Test group of sources/insights/.
JTT_JCCS_ENGINE_Insights: JarTest = JarTest()
JTT_JCCS_ENGINE_Insights.fetch()

if __name__ == "__main__":
    JTT_EXIT_CODE: int = JTT_JCCS_ENGINE_Insights.run()
    raise SystemExit(JTT_EXIT_CODE or suite_exit_code(JTT_JCCS_ENGINE_Insights))
