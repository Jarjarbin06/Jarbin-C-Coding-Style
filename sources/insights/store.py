import hashlib
import json
import os
import sqlite3
from collections.abc import Callable, Iterator, Mapping
from contextlib import contextmanager
from dataclasses import asdict, dataclass, fields
from pathlib import Path
from types import MappingProxyType

from sources.constants import DIRECTORY_PRIVATE_MODE, GLOBAL_DIRECTORY_VARIABLE, HISTORY_FILE_NAME, LEGACY_HISTORY_FILE_NAME, PROGRAM_VERSION, SCHEMA_VERSION
from sources.enums import RunScope
from sources.errors.environment import HistoryStoreError


# Name of the global directory in the home directory.
GLOBAL_DIRECTORY_NAME: str = ".JCCS-global"


# Milliseconds a writer waits for a lock held by another process before giving up.
BUSY_TIMEOUT_MS: int = 2000

# Number of hexadecimal characters of a project id.
PROJECT_ID_LENGTH: int = 16

# umask applied while the store creates directories and files (files 0600, directories 0700).
CREATION_UMASK: int = 0o077

# Pages freed after a prune that removed rows.
VACUUM_PAGES: int = 64

# Statements creating the current schema (plan 13, section 3.1; schema 3 adds `runs.rulesets`, plan 13, INS-25, and
# `runs.addons`, plan 18, section 10.5; schema 4 adds `runs.suppressed`, plan 25, section 7.6; schema 5 adds `runs.rules`,
# plan 36, POLISH-10).
SCHEMA_STATEMENTS: tuple[str, ...] = (
    "CREATE TABLE meta (name TEXT PRIMARY KEY, value TEXT NOT NULL)",
    "CREATE TABLE projects (id TEXT PRIMARY KEY, root TEXT NOT NULL, name TEXT NOT NULL, first_seen TEXT NOT NULL, "
    "last_run TEXT NOT NULL)",
    "CREATE TABLE runs (id INTEGER PRIMARY KEY AUTOINCREMENT, "
    "project_id TEXT NOT NULL REFERENCES projects (id) ON DELETE CASCADE, started_at TEXT NOT NULL, "
    "version TEXT NOT NULL, scope TEXT NOT NULL CHECK (scope IN ('full', 'partial')), files INTEGER NOT NULL, "
    "lines INTEGER NOT NULL, counted INTEGER NOT NULL, review INTEGER NOT NULL, fatal INTEGER NOT NULL, "
    "major INTEGER NOT NULL, minor INTEGER NOT NULL, info INTEGER NOT NULL, hidden INTEGER NOT NULL, "
    "score INTEGER NOT NULL, grade TEXT NOT NULL CHECK (grade IN ('A', 'B', 'C', 'D', 'E', 'F')), "
    "exit_code INTEGER NOT NULL CHECK (exit_code IN (0, 84)), fail_on TEXT NOT NULL, strict INTEGER NOT NULL, "
    "duration_ms INTEGER NOT NULL, git_branch TEXT NOT NULL DEFAULT '-', git_commit TEXT NOT NULL DEFAULT '-', "
    "selection TEXT NOT NULL, rulesets TEXT NOT NULL DEFAULT '{}', addons TEXT NOT NULL DEFAULT '{}', "
    "suppressed INTEGER NOT NULL DEFAULT 0, rules TEXT NOT NULL DEFAULT '')",
    "CREATE INDEX runs_project_id ON runs (project_id, id DESC)",
    "CREATE INDEX runs_project_scope ON runs (project_id, scope, id DESC)",
)

# Statements that bring the schema from version n to n + 1 (forward only; plan 13, section 3.3). The 3.0.0 store is a new
# file created at schema 3 (plan 22, SET-12); 3 -> 4 adds the suppressed count of each run (plan 25, section 7.6), 0 for
# the runs recorded before it; 4 -> 5 adds the findings of each rule (plan 36, POLISH-10), "" (unknown) for the runs
# recorded before it.
MIGRATIONS: MappingProxyType[int, tuple[str, ...]] = MappingProxyType({
    3: ("ALTER TABLE runs ADD COLUMN suppressed INTEGER NOT NULL DEFAULT 0",),
    4: ("ALTER TABLE runs ADD COLUMN rules TEXT NOT NULL DEFAULT ''",),
})

# Columns of `runs` added to schema 3 while 3.0.0 was developed, with their definition: a writer adds the missing ones
# to a store created before them (no schema step: 3.0.0 is the first release of schema 3); readers use the default.
LATE_COLUMNS: MappingProxyType[str, str] = MappingProxyType({"addons": "TEXT NOT NULL DEFAULT '{}'"})


@dataclass(frozen=True, slots=True)
class RunRecord:
    """
        Summary of one recorded `check` run, one row of the `runs` table (plan 13, section 3.1). It holds no source
        text and no message.
        (dataclass)

        Attributes
        ----------
        started_at : str
            Start of the run, UTC ISO 8601 with Z.
        version : str
            JCCS version.
        scope : str
            "full" or "partial".
        files : int
            Files analysed.
        lines : int
            Non-blank lines of the analysed files.
        counted : int
            Diagnostics counting toward failure.
        review : int
            Review items.
        fatal : int
            Diagnostics of each severity, counted or not, before --min-severity.
        major : int
            See fatal.
        minor : int
            See fatal.
        info : int
            See fatal.
        hidden : int
            Diagnostics hidden by --min-severity.
        score : int
            Score from 0 to 100.
        grade : str
            Letter grade.
        exit_code : int
            Outcome of the analysis, 0 or 84 (before --exit-zero).
        fail_on : str
            Lowest failing severity.
        strict : int
            1 with strict heuristics, else 0.
        duration_ms : int
            Duration of the run.
        git_branch : str
            Branch, "HEAD" when detached, "-" without git.
        git_commit : str
            Full commit hash, "-" without git.
        selection : str
            Selection signature (16 hexadecimal characters).
        rulesets : str
            JSON object of the qualified set of each language (`{"c": "jccs:linux"}`, plan 22, section 9).
        addons : str
            JSON object of the version of each enabled addon (`{"python": "1.0.0"}`, plan 18, section 10.5).
        suppressed : int
            Diagnostics an inline directive suppressed, never counted in the severity columns (plan 25, section 7.6).
        rules : str
            JSON object of the unsuppressed diagnostics of each qualified rule that has some (`{"jccs:c/C-L3": 4}`,
            plan 36, POLISH-10); "" for a run recorded before 3.9.0 (unknown).
    """

    started_at: str
    version: str
    scope: str
    files: int
    lines: int
    counted: int
    review: int
    fatal: int
    major: int
    minor: int
    info: int
    hidden: int
    score: int
    grade: str
    exit_code: int
    fail_on: str
    strict: int
    duration_ms: int
    git_branch: str
    git_commit: str
    selection: str
    rulesets: str = "{}"
    addons: str = "{}"
    suppressed: int = 0
    rules: str = ""

    def ruleset_map(self) -> dict[str, str]:
        """
            The sets of the run.

            Returns
            ----------
            dict[str, str]
                Qualified set by language (empty when the column cannot be read).
        """
        try:
            value: object = json.loads(self.rulesets)
        except ValueError:
            return {}
        return {str(key): str(item) for key, item in value.items()} if isinstance(value, dict) else {}

    def addon_map(self) -> dict[str, str]:
        """
            The addons of the run.

            Returns
            ----------
            dict[str, str]
                Version by addon name (empty for a vanilla run, or when the column cannot be read).
        """
        try:
            value: object = json.loads(self.addons)
        except ValueError:
            return {}
        return {str(key): str(item) for key, item in value.items()} if isinstance(value, dict) else {}

    def rule_map(self) -> dict[str, int] | None:
        """
            The findings of each rule of the run.

            Returns
            ----------
            dict[str, int] | None
                Count by qualified rule ID (rules without finding left out); None for a run recorded before 3.9.0, or
                when the column cannot be read.
        """
        if not self.rules:
            return None
        try:
            value: object = json.loads(self.rules)
        except ValueError:
            return None
        if not isinstance(value, dict):
            return None
        return {str(key): int(item) for key, item in value.items() if isinstance(item, int)}


# Columns of RunRecord, in table order.
RUN_COLUMNS: tuple[str, ...] = tuple(item.name for item in fields(RunRecord))


@dataclass(frozen=True, slots=True)
class StoredRun:
    """
        A recorded run with its id.
        (dataclass)

        Attributes
        ----------
        id : int
            Run id; a greater id is a newer run.
        record : RunRecord
            The run.
    """

    id: int
    record: RunRecord


@dataclass(frozen=True, slots=True)
class ProjectEntry:
    """
        One project of the registry (plan 13, section 9.3).
        (dataclass)

        Attributes
        ----------
        id : str
            Project id.
        root : str
            Absolute project root.
        name : str
            Last component of the root.
        first_seen : str
            First recorded run, UTC ISO 8601.
        last_run : str
            Newest recorded run, UTC ISO 8601.
        runs : int
            Number of rows kept.
        last_full : StoredRun | None
            Newest full run, or None.
    """

    id: str
    root: str
    name: str
    first_seen: str
    last_run: str
    runs: int
    last_full: StoredRun | None


@dataclass(frozen=True, slots=True)
class ForgottenProject:
    """
        A project removed by `history --forget`.
        (dataclass)

        Attributes
        ----------
        id : str
            Project id.
        root : str
            Absolute project root.
        runs : int
            Number of rows removed.
    """

    id: str
    root: str
    runs: int


# SQLite messages of a corrupt store (plan 37, HARDEN-37).
STORE_CORRUPT_MARKERS: tuple[str, ...] = ("not a database", "malformed")

# Why there is no history when neither JCCS_GLOBAL_DIR nor HOME is set (plan 37, HARDEN-36).
NO_GLOBAL_DIRECTORY: str = f"neither {GLOBAL_DIRECTORY_VARIABLE} nor HOME is set, so JCCS has no global directory for the history"

# Hint of NO_GLOBAL_DIRECTORY.
NO_GLOBAL_DIRECTORY_HINT: str = f"Set {GLOBAL_DIRECTORY_VARIABLE} to an absolute path."


def store_error(verb: str, path: Path, error: Exception) -> HistoryStoreError:
    """
        The error of a store that cannot be opened or read. A corrupt store gets the way to recover (plan 37,
        HARDEN-37): move it aside, or let `jccs doctor --fix` do it.

        Parameters
        ----------
        verb : str
            `use` or `read`.
        path : Path
            The store.
        error : Exception
            The OSError or sqlite3.Error.

        Returns
        ----------
        HistoryStoreError
            The error to raise.
    """
    corrupt: bool = type(error) is sqlite3.DatabaseError or any(marker in str(error) for marker in STORE_CORRUPT_MARKERS)
    hint: str | None = f"Move '{path}' aside, or run jccs doctor --fix." if corrupt else None
    return HistoryStoreError(f"Cannot {verb} the history store '{path}': {error}.", hint)


def global_directory(env: Mapping[str, str]) -> Path | None:
    """
        The global directory: `JCCS_GLOBAL_DIR` when set, else `$HOME/.JCCS-global` (plan 13, section 2.1).

        Parameters
        ----------
        env : Mapping[str, str]
            Environment variables.

        Returns
        ----------
        Path | None
            The directory (it may not exist), or None when neither variable gives one: history is then off.

        Raises
        ----------
        HistoryStoreError
            JCCS_GLOBAL_DIR is not an absolute path.
    """
    override: str = env.get(GLOBAL_DIRECTORY_VARIABLE, "")
    if override:
        path: Path = Path(override)
        if not path.is_absolute():
            raise HistoryStoreError(f"{GLOBAL_DIRECTORY_VARIABLE} must be an absolute path (got '{override}').")
        return path
    home: str = env.get("HOME", "")
    return Path(home) / GLOBAL_DIRECTORY_NAME if home else None


def legacy_history_file(directory: Path | None) -> Path | None:
    """
        The history store of JCCS 2.x, kept on disk by 3.0.0 and never opened (plan 22, SET-12).

        Parameters
        ----------
        directory : Path | None
            Global directory (None: no history).

        Returns
        ----------
        Path | None
            `<global>/history.sqlite` when it exists, else None.
    """
    if directory is None:
        return None
    path: Path = directory / LEGACY_HISTORY_FILE_NAME
    return path if path.is_file() else None


def project_id(root: Path) -> str:
    """
        Id of a project: the first 16 hexadecimal characters of the SHA-256 of its resolved absolute root.

        Parameters
        ----------
        root : Path
            Project root.

        Returns
        ----------
        str
            The id.
    """
    text: str = str(root.resolve())
    return hashlib.sha256(text.encode("utf-8", "surrogateescape")).hexdigest()[:PROJECT_ID_LENGTH]


@contextmanager
def private_creation() -> Iterator[None]:
    """
        Apply CREATION_UMASK while creating directories and files, then restore the previous umask.

        Returns
        ----------
        Iterator[None]
            Context.
    """
    previous: int = os.umask(CREATION_UMASK)
    try:
        yield
    finally:
        os.umask(previous)


def _run_from_row(row: sqlite3.Row) -> StoredRun:
    """
        A run from a `runs` row.

        Parameters
        ----------
        row : sqlite3.Row
            The row (every column of `runs`).

        Returns
        ----------
        StoredRun
            The run.
    """
    present: set[str] = set(row.keys())
    return StoredRun(row["id"], RunRecord(**{name: row[name] for name in RUN_COLUMNS if name in present}))


class HistoryStore:
    """
        The history database of the global directory (plan 13, section 3). Writers create it on first use; readers
        open it read-only and never create nor migrate it.
        (class)

        Attributes
        ----------
        path : Path
            The database file.
        connection : sqlite3.Connection
            Open connection.
    """

    def __init__(self, path: Path, connection: sqlite3.Connection) -> None:
        """
            Wrap an open connection (use open_writer or open_reader).

            Parameters
            ----------
            path : Path
                The database file.
            connection : sqlite3.Connection
                Open connection.

            Returns
            ----------
            None
                Nothing.
        """
        self.path: Path = path
        self.connection: sqlite3.Connection = connection
        self.connection.row_factory = sqlite3.Row

    @classmethod
    def open_writer(cls, directory: Path, *, create: bool = True) -> "HistoryStore | None":
        """
            Open the store for writing: create the directory (0700) and the database (0600) when `create`, apply the
            missing migrations.

            Parameters
            ----------
            directory : Path
                Global directory.
            create : bool
                Whether a missing store is created (False: None is returned instead).

            Returns
            ----------
            HistoryStore | None
                The store, or None when it does not exist and `create` is False.

            Raises
            ----------
            HistoryStoreError
                The directory or the database cannot be used.
        """
        path: Path = directory / HISTORY_FILE_NAME
        if not create and not path.is_file():
            return None
        try:
            with private_creation():
                directory.mkdir(mode=DIRECTORY_PRIVATE_MODE, parents=True, exist_ok=True)
                new: bool = not path.exists()
                connection: sqlite3.Connection = sqlite3.connect(path, timeout=BUSY_TIMEOUT_MS / 1000, isolation_level=None)
            store: HistoryStore = cls(path, connection)
            store._configure()
            if new:
                store._create_schema()
            else:
                store._migrate()
                store._add_late_columns()
            return store
        except (OSError, sqlite3.Error) as error:
            raise store_error("use", path, error) from None

    @classmethod
    def open_reader(cls, directory: Path, immutable: bool = False) -> "HistoryStore | None":
        """
            Open the store for reading, without creating, writing or migrating it.

            Parameters
            ----------
            directory : Path
                Global directory.
            immutable : bool
                Open it as an immutable file (`jccs doctor`): SQLite then creates no `-wal` nor `-shm` file next to
                it, and does not see the runs still in a `-wal` file of a writer.

            Returns
            ----------
            HistoryStore | None
                The store, or None when there is no database yet.

            Raises
            ----------
            HistoryStoreError
                The database is unreadable, corrupt or written by a newer JCCS.
        """
        path: Path = directory / HISTORY_FILE_NAME
        if not path.is_file():
            return None
        try:
            connection: sqlite3.Connection = sqlite3.connect(f"{path.as_uri()}?mode=ro{'&immutable=1' if immutable else ''}", uri=True,
                                                             timeout=BUSY_TIMEOUT_MS / 1000)
            store: HistoryStore = cls(path, connection)
            store.connection.execute(f"PRAGMA busy_timeout = {BUSY_TIMEOUT_MS}")
            version: int = store._schema_version()
        except (OSError, sqlite3.Error) as error:
            raise store_error("read", path, error) from None
        if version > SCHEMA_VERSION:
            store.close()
            raise HistoryStoreError(f"History store written by a newer jccs (schema {version}).", "Update JCCS.")
        return store

    def close(self) -> None:
        """
            Close the connection.

            Returns
            ----------
            None
                Nothing.
        """
        self.connection.close()

    def _configure(self) -> None:
        """
            Connection settings of a writer: WAL journal (kept as returned on file systems without shared memory),
            lock timeout, foreign keys (cascade on forget), normal synchronisation.

            Returns
            ----------
            None
                Nothing.
        """
        self.connection.execute(f"PRAGMA busy_timeout = {BUSY_TIMEOUT_MS}")
        self.connection.execute("PRAGMA journal_mode = WAL")
        self.connection.execute("PRAGMA foreign_keys = ON")
        self.connection.execute("PRAGMA synchronous = NORMAL")

    def _create_schema(self) -> None:
        """
            Create the current schema in a new database, in one transaction.

            Returns
            ----------
            None
                Nothing.
        """
        self.connection.execute("PRAGMA auto_vacuum = INCREMENTAL")
        self.connection.execute("BEGIN IMMEDIATE")
        try:
            for statement in SCHEMA_STATEMENTS:
                self.connection.execute(statement)
            self.connection.execute("INSERT INTO meta VALUES ('schema_version', ?), ('created_by', ?)", (str(SCHEMA_VERSION), f"jccs {PROGRAM_VERSION}"))
            self.connection.execute("COMMIT")
        except sqlite3.Error:
            self.connection.execute("ROLLBACK")
            raise

    def _add_late_columns(self) -> None:
        """
            Add to the `runs` table the LATE_COLUMNS it lacks (a schema 3 store created by an earlier 3.0.0 build).

            Returns
            ----------
            None
                Nothing.
        """
        present: set[str] = {str(row["name"]) for row in self.connection.execute("PRAGMA table_info(runs)").fetchall()}
        for name, definition in LATE_COLUMNS.items():
            if name not in present:
                self.connection.execute(f"ALTER TABLE runs ADD COLUMN {name} {definition}")

    def _schema_version(self) -> int:
        """
            Schema version stored in `meta`.

            Returns
            ----------
            int
                The version.

            Raises
            ----------
            HistoryStoreError
                The version is missing or not an integer.
        """
        row: sqlite3.Row | None = self.connection.execute("SELECT value FROM meta WHERE name = 'schema_version'").fetchone()
        if row is None or not str(row["value"]).isdigit():
            raise HistoryStoreError(f"History store '{self.path}' has no valid schema version.")
        return int(row["value"])

    def _migrate(self) -> None:
        """
            Bring an older schema to SCHEMA_VERSION in one transaction (forward only).

            Returns
            ----------
            None
                Nothing.

            Raises
            ----------
            HistoryStoreError
                The store was written by a newer JCCS, or a step is missing.
        """
        version: int = self._schema_version()
        if version > SCHEMA_VERSION:
            raise HistoryStoreError(f"History store written by a newer jccs (schema {version}).", "Update JCCS.")
        if version == SCHEMA_VERSION:
            return
        self.connection.execute("BEGIN IMMEDIATE")
        try:
            for step in range(version, SCHEMA_VERSION):
                if step not in MIGRATIONS:
                    raise HistoryStoreError(f"No migration of the history store from schema {step}.")
                for statement in MIGRATIONS[step]:
                    self.connection.execute(statement)
            self.connection.execute("UPDATE meta SET value = ? WHERE name = 'schema_version'", (str(SCHEMA_VERSION),))
            self.connection.execute("COMMIT")
        except BaseException:
            self.connection.execute("ROLLBACK")
            raise

    def record(self, project: str, root: Path, run: RunRecord, limit: int) -> int:
        """
            Add a run: upsert the project, insert the run, prune the rows of the project beyond `limit`, in one
            transaction.

            Parameters
            ----------
            project : str
                Project id.
            root : Path
                Resolved project root.
            run : RunRecord
                The run.
            limit : int
                Rows kept for the project.

            Returns
            ----------
            int
                Id of the new run.

            Raises
            ----------
            HistoryStoreError
                The transaction failed (lock timeout, disk full...).
        """
        values: dict[str, object] = asdict(run)
        columns: str = ", ".join(RUN_COLUMNS)
        placeholders: str = ", ".join("?" for _ in RUN_COLUMNS)
        try:
            self.connection.execute("BEGIN IMMEDIATE")
            try:
                self.connection.execute(
                    "INSERT INTO projects VALUES (?, ?, ?, ?, ?) ON CONFLICT (id) DO UPDATE SET root = excluded.root, "
                    "name = excluded.name, last_run = excluded.last_run",
                    (project, str(root), root.name, run.started_at, run.started_at),
                )
                cursor: sqlite3.Cursor = self.connection.execute(
                    f"INSERT INTO runs (project_id, {columns}) VALUES (?, {placeholders})",
                    (project, *(values[name] for name in RUN_COLUMNS)),
                )
                run_id: int = int(cursor.lastrowid or 0)
                pruned: int = self.connection.execute(
                    "DELETE FROM runs WHERE project_id = ? AND id NOT IN "
                    "(SELECT id FROM runs WHERE project_id = ? ORDER BY id DESC LIMIT ?)",
                    (project, project, limit),
                ).rowcount
                self.connection.execute("COMMIT")
            except BaseException:
                self.connection.execute("ROLLBACK")
                raise
            if pruned > 0:
                self.connection.execute(f"PRAGMA incremental_vacuum({VACUUM_PAGES})")
        except sqlite3.Error as error:
            raise HistoryStoreError(f"Cannot write the history store '{self.path}': {error}.") from None
        return run_id

    def runs(self, project: str, *, all_scopes: bool = False, since: str | None = None, limit: int = 0) -> list[StoredRun]:
        """
            Runs of a project, newest first.

            Parameters
            ----------
            project : str
                Project id.
            all_scopes : bool
                Whether partial runs are included (default: full runs only).
            since : str | None
                Only runs started at or after this UTC ISO 8601 time.
            limit : int
                Maximum number of runs; 0 for all.

            Returns
            ----------
            list[StoredRun]
                The runs.
        """
        query: str = "SELECT * FROM runs WHERE project_id = ?"
        parameters: list[object] = [project]
        if not all_scopes:
            query += " AND scope = ?"
            parameters.append(RunScope.FULL.value)
        if since is not None:
            query += " AND started_at >= ?"
            parameters.append(since)
        query += " ORDER BY id DESC"
        if limit > 0:
            query += " LIMIT ?"
            parameters.append(limit)
        try:
            return [_run_from_row(row) for row in self.connection.execute(query, parameters)]
        except sqlite3.Error as error:
            raise store_error("read", self.path, error) from None

    def projects(self, limit: int = 0) -> list[ProjectEntry]:
        """
            Every project of the registry, newest run first.

            Parameters
            ----------
            limit : int
                Maximum number of projects; 0 for all.

            Returns
            ----------
            list[ProjectEntry]
                The projects.
        """
        query: str = (
            "SELECT p.id, p.root, p.name, p.first_seen, p.last_run, "
            "(SELECT count(*) FROM runs WHERE project_id = p.id) AS run_count, "
            "(SELECT max(id) FROM runs WHERE project_id = p.id AND scope = 'full') AS last_full "
            "FROM projects p ORDER BY p.last_run DESC, p.root"
        )
        if limit > 0:
            query += f" LIMIT {int(limit)}"
        try:
            entries: list[ProjectEntry] = []
            for row in self.connection.execute(query).fetchall():
                last: StoredRun | None = None
                if row["last_full"] is not None:
                    last = _run_from_row(self.connection.execute("SELECT * FROM runs WHERE id = ?", (row["last_full"],)).fetchone())
                entries.append(ProjectEntry(row["id"], row["root"], row["name"], row["first_seen"], row["last_run"], row["run_count"], last))
            return entries
        except sqlite3.Error as error:
            raise store_error("read", self.path, error) from None

    def project(self, project: str) -> ProjectEntry | None:
        """
            One project of the registry.

            Parameters
            ----------
            project : str
                Project id.

            Returns
            ----------
            ProjectEntry | None
                The project, or None when it is not recorded.
        """
        return next((entry for entry in self.projects() if entry.id == project), None)

    def forget(self, project: str | None) -> list[ForgottenProject]:
        """
            Remove one project (or every project with None) and its runs.

            Parameters
            ----------
            project : str | None
                Project id, or None for every project.

            Returns
            ----------
            list[ForgottenProject]
                The removed projects with their run counts.

            Raises
            ----------
            HistoryStoreError
                The transaction failed.
        """
        removed: list[ForgottenProject] = [
            ForgottenProject(entry.id, entry.root, entry.runs) for entry in self.projects() if project is None or entry.id == project
        ]
        if not removed:
            return []
        try:
            self.connection.execute("BEGIN IMMEDIATE")
            try:
                if project is None:
                    self.connection.execute("DELETE FROM runs")
                    self.connection.execute("DELETE FROM projects")
                else:
                    self.connection.execute("DELETE FROM runs WHERE project_id = ?", (project,))
                    self.connection.execute("DELETE FROM projects WHERE id = ?", (project,))
                self.connection.execute("COMMIT")
            except BaseException:
                self.connection.execute("ROLLBACK")
                raise
            self.connection.execute(f"PRAGMA incremental_vacuum({VACUUM_PAGES})")
        except sqlite3.Error as error:
            raise HistoryStoreError(f"Cannot write the history store '{self.path}': {error}.") from None
        return removed


def forget_projects(directory: Path | None, project: str | None,
                    confirm: Callable[[list[ProjectEntry]], bool] | None = None) -> list[ForgottenProject] | None:
    """
        `history --forget` without its prompt (plan 13, section 9.4): remove one project (or every project with None),
        its runs and its snapshot. Never creates the global directory nor the store.

        Parameters
        ----------
        directory : Path | None
            Global directory (None: nothing to forget).
        project : str | None
            Project id, or None for every project.
        confirm : Callable[[list[ProjectEntry]], bool] | None
            Asked with the projects about to be forgotten (never with an empty list); False keeps them.

        Returns
        ----------
        list[ForgottenProject] | None
            The removed projects (empty when there was nothing to forget), or None when `confirm` said no.

        Raises
        ----------
        HistoryStoreError
            The store cannot be used.
    """
    from sources.insights.snapshot import delete_snapshots

    store: HistoryStore | None = HistoryStore.open_writer(directory, create=False) if directory is not None else None
    if store is None or directory is None:
        return []
    try:
        entries: list[ProjectEntry] = [entry for entry in store.projects() if project is None or entry.id == project]
        if not entries:
            return []
        if confirm is not None and not confirm(entries):
            return None
        removed: list[ForgottenProject] = store.forget(project)
    finally:
        store.close()
    delete_snapshots(directory, None if project is None else [item.id for item in removed])
    return removed
