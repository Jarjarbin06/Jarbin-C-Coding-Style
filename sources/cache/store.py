from __future__ import annotations

import json
import os
import sqlite3
import time
from pathlib import Path
from types import TracebackType
from typing import Any

from sources.constants import CACHE_FILE_NAME, CACHE_ROW_SIZES, CACHE_SCHEMA_VERSION


# Longest wait for a lock held by another JCCS process, in seconds (writers hold it only while closing).
CACHE_BUSY_TIMEOUT: float = 1.0


# Statements creating the database layout (after `meta` is read, everything else is dropped on a mismatch).
CACHE_SCHEMA: tuple[str, ...] = (
    "CREATE TABLE meta (name TEXT PRIMARY KEY, value TEXT NOT NULL)",
    "CREATE TABLE facts (key TEXT PRIMARY KEY, data TEXT NOT NULL, last_used INTEGER NOT NULL)",
    "CREATE TABLE files (path TEXT PRIMARY KEY, key TEXT NOT NULL, data TEXT NOT NULL, last_used INTEGER NOT NULL)",
    "CREATE INDEX facts_last_used ON facts (last_used)",
    "CREATE INDEX files_last_used ON files (last_used)",
)

# Statement deleting the least recently used rows of a table beyond an entry count or a byte size, among the rows
# last used before a time ({table} and {size} are filled in; parameters: entries, bytes, time in nanoseconds). The rows
# a run read or wrote are never deleted by that run, so a project whose results exceed the limits keeps them all
# (plan 36, POLISH-01: the limits pruned the entries of the run that had just written them).
CACHE_PRUNE_STATEMENT: str = (
    "DELETE FROM {table} WHERE rowid IN (SELECT rowid FROM ("
    "SELECT rowid, last_used, ROW_NUMBER() OVER recent AS position, SUM({size}) OVER recent AS total FROM {table} "
    "WINDOW recent AS (ORDER BY last_used DESC, rowid DESC)) WHERE (position > ? OR total > ?) AND last_used < ?)"
)

# `last_used` limit of `compact_database`, which runs outside a run: every row may be pruned.
PRUNE_EVERY_ROW: int = 2 ** 63 - 1


def _connect(path: Path, *, read_only: bool) -> sqlite3.Connection:
    """
        Open the database in autocommit mode (transactions are explicit).

        Parameters
        ----------
        path : Path
            Database file.
        read_only : bool
            Open it without write access (it must exist).

        Returns
        ----------
        sqlite3.Connection
            The connection.
    """
    target: str = f"{path.absolute().as_uri()}?mode={'ro' if read_only else 'rwc'}"
    return sqlite3.connect(target, uri=True, timeout=CACHE_BUSY_TIMEOUT, isolation_level=None)


def _read_meta(connection: sqlite3.Connection) -> tuple[bool, dict[str, str]]:
    """
        Read the `meta` table.

        Parameters
        ----------
        connection : sqlite3.Connection
            Open database.

        Returns
        ----------
        tuple[bool, dict[str, str]]
            Whether the database has any table, and the meta values (empty without a `meta` table).
    """
    tables: set[str] = {row[0] for row in connection.execute("SELECT name FROM sqlite_master WHERE type = 'table'")}
    if "meta" not in tables:
        return bool(tables), {}
    return True, {str(name): str(value) for name, value in connection.execute("SELECT name, value FROM meta")}


def _expected_meta(engine: str) -> dict[str, str]:
    """
        Meta values a usable database must hold.

        Parameters
        ----------
        engine : str
            Engine fingerprint.

        Returns
        ----------
        dict[str, str]
            Values by name.
    """
    return {"schema": str(CACHE_SCHEMA_VERSION), "engine": engine}


def _reset(connection: sqlite3.Connection, engine: str, had_tables: bool) -> None:
    """
        Drop everything and create an empty database for this engine.

        Parameters
        ----------
        connection : sqlite3.Connection
            Writable database.
        engine : str
            Engine fingerprint.
        had_tables : bool
            Whether the database held tables (its file is then compacted).

        Returns
        ----------
        None
            Nothing.
    """
    connection.execute("PRAGMA auto_vacuum = INCREMENTAL")
    connection.execute("BEGIN IMMEDIATE")
    try:
        names: list[str] = [row[0] for row in connection.execute("SELECT name FROM sqlite_master WHERE type = 'table' AND name NOT LIKE 'sqlite_%'")]
        for name in names:
            connection.execute('DROP TABLE IF EXISTS "{}"'.format(name.replace('"', '""')))
        for statement in CACHE_SCHEMA:
            connection.execute(statement)
        connection.executemany("INSERT INTO meta (name, value) VALUES (?, ?)", _expected_meta(engine).items())
        connection.execute("COMMIT")
    except BaseException:
        connection.execute("ROLLBACK")
        raise
    if had_tables:
        try:
            connection.execute("VACUUM")
        except sqlite3.Error:
            pass


def _remove_database(path: Path) -> None:
    """
        Delete a database file and its rollback journal.

        Parameters
        ----------
        path : Path
            Database file.

        Returns
        ----------
        None
            Nothing.

        Raises
        ----------
        OSError
            A file exists and cannot be deleted.
    """
    for candidate in (path, path.with_name(path.name + "-journal")):
        candidate.unlink(missing_ok=True)


def _describe(error: BaseException) -> str:
    """
        Short text of a database or filesystem error, for `CacheStore.problem`.

        Parameters
        ----------
        error : BaseException
            The error.

        Returns
        ----------
        str
            e.g. "database is locked".
    """
    if isinstance(error, OSError) and error.strerror:
        return error.strerror.lower()
    return str(error) or type(error).__name__


class CacheStore:
    """
        Result cache of `jccs check` in one SQLite file, `<directory>/cache.sqlite` (plan 09, sections 6 and 8).
        Tables: `meta` (schema version and engine fingerprint; any mismatch drops everything), `facts` (per-content
        analysis facts, by key) and `files` (diagnostics of one file, one entry per path, the newest wins).
        Reads go to the database; writes stay in memory and are committed in one transaction by `close()`, which
        also prunes the least recently used entries. The store never raises for an unusable cache: `open` returns
        None, or a read-only store, and `problem` says why.
        (class)

        Attributes
        ----------
        path : Path
            Database file.
        engine : str
            Engine fingerprint the entries belong to.
        read_only : bool
            Whether `close()` writes nothing (directory or file not writable).
        problem : str | None
            Why the cache is degraded (read-only, recreated, write failed...), None when all is well.
        fact_hits : int
            `get_facts` calls that found an entry.
        fact_misses : int
            `get_facts` calls that found nothing.
        file_hits : int
            `get_file` calls that found an entry with the same key.
        file_misses : int
            `get_file` calls that found nothing usable.
        dropped : int
            `put_*` calls refused because the data is not JSON-compatible.
        opened : int
            Time the store was opened (nanoseconds): rows used since then are never pruned by `close()`.
        pruned : int
            Rows `close()` deleted to keep the limits (`CACHE_ROW_SIZES`).
    """

    __slots__ = (
        "path", "engine", "read_only", "problem", "fact_hits", "fact_misses", "file_hits", "file_misses", "dropped",
        "opened", "pruned", "_connection", "_facts", "_files", "_touched_facts", "_touched_files",
    )

    def __init__(self, connection: sqlite3.Connection | None, path: Path, engine: str, *, read_only: bool, problem: str | None = None) -> None:
        """
            Wrap an open database (use `CacheStore.open`).

            Parameters
            ----------
            connection : sqlite3.Connection | None
                Open database, with a valid `meta`; None for a store kept in memory only.
            path : Path
                Database file.
            engine : str
                Engine fingerprint.
            read_only : bool
                Whether `close()` writes nothing.
            problem : str | None
                Why the cache is degraded.

            Returns
            ----------
            None
                Nothing.
        """
        self.path: Path = path
        self.engine: str = engine
        self.read_only: bool = read_only
        self.problem: str | None = problem
        self.fact_hits: int = 0
        self.fact_misses: int = 0
        self.file_hits: int = 0
        self.file_misses: int = 0
        self.dropped: int = 0
        self.opened: int = time.time_ns()
        self.pruned: int = 0
        self._connection: sqlite3.Connection | None = connection
        self._facts: dict[str, tuple[str, int]] = {}
        self._files: dict[str, tuple[str, str, int]] = {}
        self._touched_facts: dict[str, int] = {}
        self._touched_files: dict[str, int] = {}

    @classmethod
    def open(cls, directory: Path, engine: str) -> CacheStore | None:
        """
            Open (or create) the cache of a directory. Never raises: see `open_with_reason`.

            Parameters
            ----------
            directory : Path
                Cache directory (created when missing and possible).
            engine : str
                Engine fingerprint (`engine_fingerprint()`).

            Returns
            ----------
            CacheStore | None
                The store (possibly read-only), or None when no cache can be used.
        """
        return cls.open_with_reason(directory, engine)[0]

    @classmethod
    def open_with_reason(cls, directory: Path, engine: str) -> tuple[CacheStore | None, str | None]:
        """
            Open (or create) the cache of a directory, without ever raising. A corrupted file or a database of
            another engine or schema is recreated when writable. An unwritable directory or file gives a read-only
            store when the database is valid, else no store. A database locked longer than CACHE_BUSY_TIMEOUT
            gives no store.

            Parameters
            ----------
            directory : Path
                Cache directory (created when missing and possible).
            engine : str
                Engine fingerprint (`engine_fingerprint()`).

            Returns
            ----------
            tuple[CacheStore | None, str | None]
                The store or None, and why the cache is unusable or degraded (None when all is well; also
                available as `store.problem`).
        """
        path: Path = directory / CACHE_FILE_NAME
        try:
            directory.mkdir(parents=True, exist_ok=True)
        except OSError as error:
            if not directory.is_dir():
                return None, f"cannot create the cache directory: {_describe(error)}"
        try:
            writable: bool = os.access(directory, os.W_OK | os.X_OK) and (not path.exists() or os.access(path, os.R_OK | os.W_OK))
            if not writable:
                return cls._open_read_only(path, engine)
            return cls._open_writable(path, engine)
        except (sqlite3.Error, OSError) as error:
            return None, f"cannot open the cache: {_describe(error)}"

    @classmethod
    def _open_read_only(cls, path: Path, engine: str) -> tuple[CacheStore | None, str | None]:
        """
            Open a cache that cannot be written: usable only when it exists and matches this engine.

            Parameters
            ----------
            path : Path
                Database file.
            engine : str
                Engine fingerprint.

            Returns
            ----------
            tuple[CacheStore | None, str | None]
                The read-only store or None, and why.
        """
        if not path.is_file():
            return None, "the cache directory is not writable and holds no cache"
        connection: sqlite3.Connection = _connect(path, read_only=True)
        try:
            meta: dict[str, str] = _read_meta(connection)[1]
        except sqlite3.Error as error:
            connection.close()
            return None, f"the cache is not writable and cannot be read: {_describe(error)}"
        if meta != _expected_meta(engine):
            connection.close()
            return None, "the cache is not writable and was written by another JCCS version"
        problem: str = "the cache is not writable: results are read but not saved"
        return cls(connection, path, engine, read_only=True, problem=problem), problem

    @classmethod
    def _open_writable(cls, path: Path, engine: str) -> tuple[CacheStore | None, str | None]:
        """
            Open a writable cache, recreating it when it is corrupted or belongs to another engine or schema.

            Parameters
            ----------
            path : Path
                Database file.
            engine : str
                Engine fingerprint.

            Returns
            ----------
            tuple[CacheStore | None, str | None]
                The store or None, and why.

            Raises
            ----------
            sqlite3.Error
                The database cannot be used (locked, I/O error); `open_with_reason` turns it into None.
            OSError
                A corrupted file cannot be deleted; `open_with_reason` turns it into None.
        """
        problem: str | None = None
        connection: sqlite3.Connection = _connect(path, read_only=False)
        try:
            had_tables: bool
            meta: dict[str, str]
            had_tables, meta = _read_meta(connection)
        except sqlite3.OperationalError:
            connection.close()
            raise
        except sqlite3.DatabaseError as error:
            connection.close()
            _remove_database(path)
            problem = f"the corrupted cache was recreated ({_describe(error)})"
            connection = _connect(path, read_only=False)
            had_tables, meta = False, {}
        try:
            if meta != _expected_meta(engine):
                _reset(connection, engine, had_tables)
        except BaseException:
            connection.close()
            raise
        return cls(connection, path, engine, read_only=False, problem=problem), problem

    def _select(self, statement: str, parameters: tuple[str, ...]) -> tuple[Any, ...] | None:
        """
            Run a one-row query; a database error disables further reads instead of raising.

            Parameters
            ----------
            statement : str
                SQL query.
            parameters : tuple[str, ...]
                Its parameters.

            Returns
            ----------
            tuple[Any, ...] | None
                The row, or None when there is none or the database failed.
        """
        if self._connection is None:
            return None
        try:
            row: tuple[Any, ...] | None = self._connection.execute(statement, parameters).fetchone()
        except sqlite3.Error as error:
            self.problem = f"the cache cannot be read: {_describe(error)}"
            self.read_only = True
            self._connection.close()
            self._connection = None
            return None
        return row

    def get_facts(self, key: str) -> dict[str, Any] | None:
        """
            Facts stored under a key.

            Parameters
            ----------
            key : str
                Facts key (e.g. "lex:<content hash>").

            Returns
            ----------
            dict[str, Any] | None
                A fresh copy of the facts, or None on a miss.
        """
        text: str | None = self._facts[key][0] if key in self._facts else None
        if text is None:
            row: tuple[Any, ...] | None = self._select("SELECT data FROM facts WHERE key = ?", (key,))
            text = row[0] if row is not None else None
        value: Any = _loads(text)
        if type(value) is not dict:
            self.fact_misses += 1
            return None
        self.fact_hits += 1
        self._touched_facts[key] = time.time_ns()
        return value

    def put_facts(self, key: str, data: dict[str, Any]) -> None:
        """
            Store facts under a key (written by `close()`).

            Parameters
            ----------
            key : str
                Facts key.
            data : dict[str, Any]
                JSON-compatible facts; anything else is dropped (counted in `dropped`).

            Returns
            ----------
            None
                Nothing.
        """
        text: str | None = _dumps(data)
        if text is None:
            self.dropped += 1
            return
        self._facts[key] = (text, time.time_ns())

    def known_paths(self) -> set[str]:
        """
            Files with stored diagnostics (whatever their key): those of a run that are likely reused (run forecast).

            Returns
            ----------
            set[str]
                Relative POSIX paths; empty when the database cannot be read.
        """
        known: set[str] = set(self._files)
        if self._connection is None:
            return known
        try:
            known.update(row[0] for row in self._connection.execute("SELECT path FROM files"))
        except sqlite3.Error:
            return known
        return known

    def get_file(self, path: str, key: str) -> list[dict[str, Any]] | None:
        """
            Encoded diagnostics of a file, when they were stored under the same key.

            Parameters
            ----------
            path : str
                File, relative POSIX path.
            key : str
                Key of the file's current state (content, types, plan, dependencies).

            Returns
            ----------
            list[dict[str, Any]] | None
                A fresh copy of the encoded diagnostics, or None on a miss (no entry, or an entry of another key).
        """
        stored: tuple[str, str] | None = self._files[path][:2] if path in self._files else None
        if stored is None:
            row: tuple[Any, ...] | None = self._select("SELECT key, data FROM files WHERE path = ?", (path,))
            stored = (row[0], row[1]) if row is not None else None
        value: Any = _loads(stored[1]) if stored is not None and stored[0] == key else None
        if type(value) is not list or any(type(item) is not dict for item in value):
            self.file_misses += 1
            return None
        self.file_hits += 1
        self._touched_files[path] = time.time_ns()
        return value

    def stored_key(self, path: str) -> str | None:
        """
            Key of the entry of a file, whatever its data (the miss trace of `JCCS_DEBUG_CACHE`, plan 36 POLISH-01).

            Parameters
            ----------
            path : str
                File, relative POSIX path.

            Returns
            ----------
            str | None
                The key, or None without an entry.
        """
        if path in self._files:
            return self._files[path][0]
        row: tuple[Any, ...] | None = self._select("SELECT key FROM files WHERE path = ?", (path,))
        return str(row[0]) if row is not None else None

    def put_file(self, path: str, key: str, items: list[dict[str, Any]]) -> None:
        """
            Store the encoded diagnostics of a file, replacing its previous entry (written by `close()`).

            Parameters
            ----------
            path : str
                File, relative POSIX path.
            key : str
                Key of the file's current state.
            items : list[dict[str, Any]]
                Encoded diagnostics (`encode_diagnostic`); anything not JSON-compatible is dropped.

            Returns
            ----------
            None
                Nothing.
        """
        text: str | None = _dumps(items)
        if text is None:
            self.dropped += 1
            return
        self._files[path] = (key, text, time.time_ns())

    def close(self) -> None:
        """
            Write the new entries and the use times in one transaction, prune the least recently used entries
            beyond the limits (never one this store read or wrote), and close the database. A failure (lock, full disk...) loses the new entries and is
            recorded in `problem`; it never raises. Calling it again does nothing.

            Returns
            ----------
            None
                Nothing.
        """
        connection: sqlite3.Connection | None = self._connection
        self._connection = None
        if connection is None:
            return
        try:
            if not self.read_only and (self._facts or self._files or self._touched_facts or self._touched_files):
                self._write(connection)
        except sqlite3.Error as error:
            self.problem = f"the cache could not be saved: {_describe(error)}"
        finally:
            connection.close()
            self._facts.clear()
            self._files.clear()

    def _write(self, connection: sqlite3.Connection) -> None:
        """
            Commit the pending entries and prune (see `close`).

            Parameters
            ----------
            connection : sqlite3.Connection
                Writable database.

            Returns
            ----------
            None
                Nothing.

            Raises
            ----------
            sqlite3.Error
                The database failed; nothing is written.
        """
        connection.execute("BEGIN IMMEDIATE")
        try:
            connection.executemany("UPDATE facts SET last_used = ? WHERE key = ?", [(stamp, key) for key, stamp in self._touched_facts.items()])
            connection.executemany("UPDATE files SET last_used = ? WHERE path = ?", [(stamp, path) for path, stamp in self._touched_files.items()])
            connection.executemany("INSERT OR REPLACE INTO facts (key, data, last_used) VALUES (?, ?, ?)", [(key, text, stamp) for key, (text, stamp) in self._facts.items()])
            connection.executemany("INSERT OR REPLACE INTO files (path, key, data, last_used) VALUES (?, ?, ?, ?)", [(path, key, text, stamp) for path, (key, text, stamp) in self._files.items()])
            for table, size, entries, size_limit in CACHE_ROW_SIZES:
                self.pruned += connection.execute(CACHE_PRUNE_STATEMENT.format(table=table, size=size), (entries, size_limit, self.opened)).rowcount
            connection.execute("COMMIT")
        except BaseException:
            connection.execute("ROLLBACK")
            raise
        connection.execute("PRAGMA incremental_vacuum")

    def __enter__(self) -> CacheStore:
        """
            Use the store in a `with` block (closed at the end).

            Returns
            ----------
            CacheStore
                The store.
        """
        return self

    def __exit__(self, kind: type[BaseException] | None, error: BaseException | None, trace: TracebackType | None) -> None:
        """
            Close the store at the end of a `with` block.

            Parameters
            ----------
            kind : type[BaseException] | None
                Type of the error that ends the block, if any.
            error : BaseException | None
                The error, if any.
            trace : TracebackType | None
                Its traceback, if any.

            Returns
            ----------
            None
                Nothing.
        """
        self.close()


def _dumps(data: Any) -> str | None:
    """
        Serialize cache data to compact JSON.

        Parameters
        ----------
        data : Any
            The data.

        Returns
        ----------
        str | None
            The JSON text, or None when the data is not JSON-compatible (or holds a non-finite float).
    """
    try:
        return json.dumps(data, ensure_ascii=False, separators=(",", ":"), allow_nan=False)
    except (TypeError, ValueError):
        return None


def _loads(text: str | None) -> Any:
    """
        Parse cached JSON, a damaged entry giving None.

        Parameters
        ----------
        text : str | None
            The JSON text.

        Returns
        ----------
        Any
            The data, or None.
    """
    if type(text) is not str:
        return None
    try:
        return json.loads(text)
    except ValueError:
        return None


def compact_database(path: Path) -> None:
    """
        Prune and compact a result cache in place (`jccs doctor --fix`, plan 29, `project.cache`): the least recently
        used rows beyond `CACHE_ROW_SIZES` go, and `VACUUM` returns the free pages to the file system (a database
        written before incremental vacuum keeps them forever).

        Parameters
        ----------
        path : Path
            The cache database.

        Returns
        ----------
        None
            Nothing.

        Raises
        ----------
        OSError
            The database cannot be opened or written (`sqlite3.Error` is raised as `OSError`).
    """
    try:
        connection: sqlite3.Connection = _connect(path, read_only=False)
        try:
            tables: set[str] = {row[0] for row in connection.execute("SELECT name FROM sqlite_master WHERE type = 'table'")}
            if {"facts", "files"} <= tables:
                connection.execute("BEGIN IMMEDIATE")
                for table, size, entries, size_limit in CACHE_ROW_SIZES:
                    connection.execute(CACHE_PRUNE_STATEMENT.format(table=table, size=size), (entries, size_limit, PRUNE_EVERY_ROW))
                connection.execute("COMMIT")
            connection.execute("PRAGMA auto_vacuum = INCREMENTAL")
            connection.execute("VACUUM")
        finally:
            connection.close()
    except sqlite3.Error as error:
        raise OSError(f"cannot compact {path}: {error}") from error
