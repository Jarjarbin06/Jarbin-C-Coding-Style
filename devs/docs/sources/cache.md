# cache

Code:    sources/cache/
Plans:   devs/plans/09-performance.md, devs/plans/18-addon-system.md, devs/plans/32-team-adoption.md,
         devs/plans/36-speed-and-review.md
Checked: 2026-12-22

Storage of the result cache of `jccs check`: one SQLite file, the engine fingerprint, and the diagnostic codec.

## 1. Responsibility

`sources/cache/` stores and reads cache entries. It does not decide what a key holds, when an entry is valid or which
files are analysed: that is `sources/engine/incremental.py` (`devs/docs/sources/engine.md` §3.8).

- `store.py` imports the standard library and `sources/constants.py` (`CACHE_SCHEMA_VERSION`, `CACHE_FILE_NAME`,
  `CACHE_ROW_SIZES`). `fingerprint.py` imports `sources/constants.py` (`PROGRAM_VERSION`, `CACHE_SCHEMA_VERSION`).
  `codec.py` imports `sources/diagnostics/model.py`, `sources/enums.py` and `sources/errors/internal.py`.
- It MUST NOT import `analysis`, `engine`, `rules`, `configs`, `outputs`, `cli` or `subcommands`.
- It MUST NOT raise for an unusable cache: `CacheStore.open_with_reason` returns no store or a read-only store with a
  reason, and `CacheStore.close` records a failed write in `CacheStore.problem`.
- It is reached only through `sources/engine/incremental.py` and `sources/engine/api.py`.

## 2. Files

| File             | Holds                                                                                          |
|------------------|------------------------------------------------------------------------------------------------|
| `store.py`       | `CacheStore`, `CACHE_SCHEMA`, `CACHE_PRUNE_STATEMENT`, busy timeout                            |
| `fingerprint.py` | `engine_fingerprint`: hash of the installed `sources/` package; `run_fingerprint`: with addons |
| `codec.py`       | `encode_diagnostic`, `decode_diagnostic`                                                       |

`CACHE_SCHEMA_VERSION`, `CACHE_FILE_NAME`, the size limits (`CACHE_MAX_*`) and `CACHE_ROW_SIZES` are in
`sources/constants.py` (section RESULT CACHE); `CacheCodecError` is in `sources/errors/internal.py`.

## 3. Data flow

```text
engine.incremental.open_cache(directory, writable)
  -> cache.fingerprint.engine_fingerprint()                    memoised per process
  -> cache.store.CacheStore.open_with_reason(directory, engine)
       directory not writable  -> _open_read_only    valid database: read-only store, else None
       directory writable      -> _open_writable
            _read_meta: DatabaseError (corrupted) -> _remove_database, new file, problem set
            meta != {schema, engine}             -> _reset: drop every table, CACHE_SCHEMA, VACUUM
            OperationalError (locked > 1 s)      -> None
  <- (CacheStore | None, reason)

engine.incremental.load_project / run_with_cache / store_results
  -> CacheStore.get_facts(key), put_facts(key, dict)          facts table
  -> CacheStore.get_file(path, key), put_file(path, key, list) files table
       cache.codec.encode_diagnostic / decode_diagnostic      diagnostics <-> JSON data
  -> CacheStore.close()                                        one transaction: touch, insert, prune
```

Reads go to the database (or to the pending writes of the same run). Writes and use times stay in memory until
`CacheStore.close`, which commits them in one `BEGIN IMMEDIATE` transaction, prunes, then runs
`PRAGMA incremental_vacuum`. `CacheStore` is also a context manager (`with store:` closes it).

### 3.1 Database layout

File `<cache directory>/cache.sqlite` (`CACHE_FILE_NAME`), created by `CACHE_SCHEMA`:

| Table   | Columns                            | Key    | One row per                                                  |
|---------|------------------------------------|--------|--------------------------------------------------------------|
| `meta`  | `name`, `value`                    | `name` | `schema` (`CACHE_SCHEMA_VERSION`) and `engine` (fingerprint) |
| `facts` | `key`, `data`, `last_used`         | `key`  | Lexical typedef names, facts or directives of one content    |
| `files` | `path`, `key`, `data`, `last_used` | `path` | Encoded diagnostics of one file, newest state only           |

- `data` is compact JSON text (`store.py:_dumps`, `allow_nan=False`); `last_used` is `time.time_ns()`.
- `facts_last_used` and `files_last_used` index `last_used` for the pruning.
- A `files` row is replaced when the same path is stored with another key; `get_file` with another key is a miss.
- `known_paths` lists the paths that have a `files` row, whatever its key, for the run forecast
  (`devs/docs/sources/engine.md` §3.1.1).

### 3.2 Keys

Keys are built by `sources/engine/incremental.py`; the store treats them as opaque text.

| Table   | Key                              | Value                                       |
|---------|----------------------------------|---------------------------------------------|
| `facts` | `lex:<content sha256>`           | `{"names": [...]}`: `lexical_typedef_names` |
| `facts` | `facts:<content sha256>:<types>` | `FileFacts.to_dict()`                       |
| `facts` | `directives:<sha256>`            | `encode_directives` of one file             |
| `files` | path + file key                  | List of `encode_diagnostic` objects         |

The file key recipe is in `devs/docs/sources/engine.md` §3.8.

### 3.3 Engine fingerprint

`sources/cache/fingerprint.py:engine_fingerprint` hashes `jccs <PROGRAM_VERSION> cache schema <CACHE_SCHEMA_VERSION>`
then the relative path, size and bytes of every file of the installed `sources/` package (`SOURCES_DIRECTORY`):
code, built-in rule files, data. `__pycache__` directories and `.pyc`/`.pyo` files are skipped
(`CACHE_IGNORED_DIRECTORIES`, `IGNORED_SUFFIXES`). Without `root`, the result is computed once per process
(`_INSTALLED_FINGERPRINT`). A different fingerprint in `meta` drops every entry.

`run_fingerprint(addons)` is what `sources/engine/incremental.py:open_cache` stores (plan 18 §10.4, ADD-11). Without
an addon it is `engine_fingerprint()` itself, so vanilla caches stay valid. With addons it is the sha256 of
`engine_fingerprint()`, the hash of `jccs_api/` (`API_DIRECTORY`), then for each loaded addon, in load order, its
name, its version and the hash of its files. `addon_directory` gives those files: the source directory of a path
addon (`JCCS_ADDON_PATH`), else the package directory of its manifest module. These directories are hashed with
hidden files and folders left out (`skip_hidden`: `.git`, `.venv` of a source directory), once per process and
directory (`_DIRECTORY_HASHES`). Enabling, disabling or updating an addon, or editing one of its files, therefore
empties the whole cache once.

### 3.4 Codec

`sources/cache/codec.py:encode_diagnostic` stores every field of `DIAGNOSTIC_FIELDS` (the fingerprint is left out:
`sources/engine/runner.py:finish_diagnostics` assigns it after the merge). Enums are stored by value, the location as
a 5-item list, and `data` with tagged containers (`TUPLE_TAG`, `LIST_TAG`, `DICT_TAG`, `PROXY_TAG`) so the decoded
value is equal and of the same type. Plain values are `str`, `int`, `bool`, `None` and finite `float`
(`PLAIN_TYPES`, checked by exact type, so enum members are refused).

`CacheCodecError` (an `InternalError`, `sources/errors/internal.py`) is never shown to the user: an unencodable
diagnostic means the file is not stored, an undecodable entry is a miss.

### 3.5 Pruning

`CacheStore._write` runs `CACHE_PRUNE_STATEMENT` on each table of `CACHE_ROW_SIZES`: rows are ranked by `last_used`
(newest first) and every row beyond the entry limit or the cumulative byte limit is deleted, except the rows the store
read or wrote: a row whose `last_used` is at or after `CacheStore.opened` stays. `CacheStore.pruned` counts the rows
deleted. `compact_database` (`jccs doctor --fix`) runs outside a run and passes `PRUNE_EVERY_ROW`, so every row may go.

| Table   | Entries                  | Bytes                           |
|---------|--------------------------|---------------------------------|
| `facts` | `CACHE_MAX_FACT_ENTRIES` | `CACHE_MAX_FACT_BYTES` (64 MiB) |
| `files` | `CACHE_MAX_FILE_ENTRIES` | `CACHE_MAX_FILE_BYTES` (32 MiB) |

`CACHE_MAX_FACT_ENTRIES` is 50 000 and `CACHE_MAX_FILE_ENTRIES` is 20 000. Every hit updates `last_used` of its row
at close time, so the entries of deleted files and old contents go first.

INVARIANT: a run never prunes the entries it read or wrote, so the next run of the same unchanged project serves every
           file from the cache (plan 36, POLISH-01).
LIMIT:     the limits bound only the entries the last run did not use: a project whose results are larger than
           `CACHE_MAX_FILE_BYTES` keeps them all (the JCCS repository: about 60 MB for 134 000 findings). Before 3.9.0
           the pruning deleted the entries the run had just written, and a warm run served only half of the files.

`CacheStore.stored_key(path)` gives the key of the entry of a file whatever its data; only the miss trace of
`JCCS_DEBUG_CACHE` uses it (`devs/docs/sources/engine.md` §3.8).

### 3.6 Degraded states

| Situation                                   | Result                                                            |
|---------------------------------------------|-------------------------------------------------------------------|
| Directory cannot be created                 | No store, `cannot create the cache directory: ...`                |
| Directory or file not writable, valid cache | Read-only store, `the cache is not writable: ...`                 |
| Not writable, no cache or another engine    | No store, with the reason                                         |
| Corrupted file, writable                    | File deleted and recreated, store, `the corrupted cache ...`      |
| Locked longer than `CACHE_BUSY_TIMEOUT`     | No store, `cannot open the cache: database is locked`             |
| Read error after open                       | `_select` closes the connection; the store becomes read-only      |
| Write error in `close`                      | New entries lost, `problem` = `the cache could not be saved: ...` |

`CacheStore` counters (`fact_hits`, `fact_misses`, `file_hits`, `file_misses`, `dropped`) count calls; `dropped`
counts `put_*` calls refused because the data is not JSON-compatible.

### 3.7 CI cache key

A CI job restores the cache directory between runs with a key from `jccs info --cache-key`
(`sources/setup/info.py:cache_key`, `devs/docs/sources/setup.md` §6.7; plan 32, TEAM-04). The key hashes what makes
the cached entries valid: the program version, `engine_fingerprint`, the enabled addons with their versions, and the
project configuration files with paths relative to the project root. It never hashes an absolute path.

The cache does not depend on the absolute path of the project either: the `files` rows are keyed by the project path
of each file (section 3.1), and `meta` holds the engine or run fingerprint only. A project copied to another folder
with its cache directory is served from that cache.

## 4. Extension points

| Change                                  | Where                                                                          |
|-----------------------------------------|--------------------------------------------------------------------------------|
| Table layout or JSON form of any entry  | Increase `sources/constants.py:CACHE_SCHEMA_VERSION` in the same change        |
| Value type allowed in `Diagnostic.data` | `_encode_value` and `_decode_value` in `codec.py`, then `CACHE_SCHEMA_VERSION` |
| Field of `Diagnostic`                   | `DIAGNOSTIC_FIELDS`, `encode_diagnostic`, `decode_diagnostic`                  |
| Size limits                             | `CACHE_MAX_*` constants of `sources/constants.py`                              |

`CACHE_SCHEMA_VERSION` is part of `meta` and of the engine fingerprint: increasing it drops every existing entry on
the next open. A change of the facts layout increases `sources/analysis/facts.py:FACTS_FORMAT`; a change of the key
recipes increases `sources/engine/incremental.py:FILE_KEY_VERSION` or
`sources/analysis/project.py:DIGEST_VERSION`. Any change of a file under `sources/` changes the engine fingerprint
anyway, so these versions matter for readers of a cache written by the same code.

## 5. Invariants and limits

INVARIANT: no method of `CacheStore` raises for a database or filesystem problem; it returns None, a miss or a
read-only store (`JT_store_corrupted_file`, `JT_store_unwritable`, `JT_store_locked`).
INVARIANT: a database whose `meta` differs from (`CACHE_SCHEMA_VERSION`, engine fingerprint) is emptied before use
(`store.py:_open_writable`, `JT_store_mismatch_wipes`).
INVARIANT: an encoded diagnostic decodes to an equal diagnostic with the same value types
(`JT_codec_real_diagnostics`, `JT_codec_values`).
INVARIANT: the engine fingerprint ignores byte code and changes with any other file of `sources/` (`JT_fingerprint`).
INVARIANT: the run fingerprint equals the engine fingerprint without addons, and changes with the addon set, an addon
           version and the files of an addon (`JT_fingerprint_addons`,
           `JT_APPLICATION_JCCS_AddonReports:JT_reports_cache_addon_version`).
LIMIT:     the files of an addon are hashed once per process: an addon edited while `jccs watch` or `jccs ui` runs
           keeps its old cache entries until the process restarts (`fingerprint.py:_DIRECTORY_HASHES`).
LIMIT:     an installed addon whose package shares its directory with other modules hashes that whole directory.
LIMIT:     a run writes nothing until `close`; a crash of the process loses the entries of that run
(`CacheStore.close`).
LIMIT:     two concurrent runs on one cache: the second writer waits at most `CACHE_BUSY_TIMEOUT` (1 s), then its new
entries are lost (`store.py:_write`).
LIMIT:     the engine fingerprint reads every file of `sources/` once per process (`fingerprint.py:_hash_package`).
LIMIT:     the cache trusts its content: a cache restored from an untrusted source can hide findings
(`CacheStore.get_file`).
INVARIANT: the result cache gives the same hits for a project copied to another directory with its cache, and
           `info --cache-key` gives the same key there (`JT_APPLICATION_JCCS_Info:JT_info_cache_key`).
LIMIT:     the CI cache key does not hash the run fingerprint of the addons (their files), only their names and
           versions: an addon edited in place without a version change keeps the key, while the cache drops its entries.
