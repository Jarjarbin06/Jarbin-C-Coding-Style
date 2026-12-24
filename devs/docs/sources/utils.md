# utils

Code:    sources/utils/
Plans:   devs/plans/01-core-architecture.md, devs/plans/08-output-and-reporting.md,
         devs/plans/12-distribution-and-maintenance.md, devs/plans/34-format-and-lsp.md, devs/plans/37-hardening.md
Checked: 2026-12-24

Small helpers shared by several packages: path globs, version constraints, the run log, the git runner, build
information, JSON schema validation and the bounded read of standard input.

## 1. Responsibility

`sources/utils/` holds helpers with no knowledge of rules, diagnostics or the CLI. Each module is independent.

- It MUST NOT import `engine`, `rules`, `analysis`, `outputs`, `cli` or `subcommands`.
- Today it imports `sources/constants.py` (`build_info.py`, `stdin.py`), `sources/errors/environment.py`
  (`logging.py`), `sources/errors/usage.py` and `sources/services.py` (`stdin.py`), and its own `git.py`
  (`build_info.py`).

## 2. Files

| File            | Holds                                                                                    |
|-----------------|------------------------------------------------------------------------------------------|
| `globs.py`      | `compile_glob`, `match_glob`, `match_any_glob`                                           |
| `versions.py`   | `parse_version`, `check_constraint`                                                      |
| `logging.py`    | `RunLog`                                                                                 |
| `git.py`        | `git_run`, `git_environment`, `GIT_ENVIRONMENT`                                          |
| `build_info.py` | `BuildInfo`, `collect_build_info`, `write_build_info`, `compiled_binary`, `INSTALL_ROOT` |
| `schema.py`     | `schema_errors`                                                                          |
| `sizes.py`      | `parse_memory_size`, `MEMORY_UNITS`, `MAX_MEMORY_FLOOR`, `MAX_MEMORY_NONE` (plan 38)     |
| `stdin.py`      | `read_stdin_bytes` (plan 37, HARDEN-47; shared by `check` and `format` since 3.10.0)     |

| File            | Used by                                                                                                                         |
|-----------------|---------------------------------------------------------------------------------------------------------------------------------|
| `globs.py`      | `engine/api.py`, `engine/plan.py`, `engine/scanner.py`, `rules/primitives/repository.py`                                        |
| `versions.py`   | `configs/project.py`, `engine/plan.py`                                                                                          |
| `logging.py`    | `subcommands/check/handler.py`                                                                                                  |
| `git.py`        | `integrations/git/repository.py`, `engine/scanner.py`, `subcommands/check/fixing.py`, `utils/build_info.py`                     |
| `build_info.py` | `subcommands/info`, `subcommands/test`, `subcommands/update`, `scripts/write_build_info.py`, `ui/children.py`, `engine/pool.py` |
| `schema.py`     | `selftest/cases.py`, `tests/` (report schema contract)                                                                          |
| `sizes.py`      | `cli/converters.py` (`--max-memory`), `engine/memory.py`, `configs/project.py` (`[jccs] max_memory`)                            |
| `stdin.py`      | `subcommands/check/handler.py` (`--stdin`, `--stdin-filelist`), `subcommands/format/handler.py` (`--stdin`)                     |

## 3. globs.py

`compile_glob` turns a POSIX glob into an anchored regular expression (cached, 512 entries):

| Pattern part          | Matches                                                        |
|-----------------------|----------------------------------------------------------------|
| `*`, `?`              | Within one path segment, never `/`                             |
| `**/`, `**`           | Any number of directories                                      |
| `[...]`, `[!...]`     | Character class, negated with `!`                              |
| No `/` in the pattern | The file name or any directory name of the path (`.gitignore`) |
| Trailing `/`          | Everything below that directory                                |

A pattern also matches everything below a matching directory. `match_any_glob` is false for an empty pattern list.

## 4. versions.py

`parse_version` accepts dotted integers only (`2`, `2.1`, `2.1.0`) and raises `ValueError` otherwise.
`check_constraint` evaluates comma-separated constraints (`>=2.0, <3`), a bare version meaning `>=`; shorter versions
are padded with zeros.

Used for `requires_jccs` of rule files and the minimum JCCS version of a project config. Release versions with
pre-release labels are parsed elsewhere (`sources/integrations/update/releases.py:parse_release_version`).

## 5. logging.py

`RunLog` is the adapter over `jarbin_toolkit_log` (plan 01, ARCH-04): one execution trace per run.

- `RunLog(None)` is a disabled log: every call is accepted and nothing is written (`--no-log`).
- Default format: JAR-LOG through `jarbin_toolkit_log.Log`, file named by the toolkit.
- `json_format=True` (`--json-log`): entries buffered in memory and written as JSON lines
  (`time`, `level`, `scope`, `message`) to `jccs_<UTC timestamp><JSON_LOG_SUFFIX>` (`.jsonl`) on `close` (JSON Lines,
  plan 37 HARDEN-29).
- `log(level, message, scope=...)`, `close(result=...)`, `read()` (used by `--show-log`). `log` writes a message
  that holds lone surrogates (a path that is not UTF-8) with `backslashreplace`.
- A log that cannot be created (`Cannot create the log in '<directory>': <cause>`) or written
  (`Cannot write the log '<path>': <cause>`) raises `ProjectEnvironmentError` with the hint `LOG_HINT`
  (`Use --no-log, or make '<directory>' a writable directory.`, plan 37 HARDEN-33); `_cause` gives the `strerror` of
  an `OSError` (`No space left on device`), else the text of the error.

## 6. git.py

`git_run(directory, *arguments, environment, timeout)` is the only place where JCCS starts git:

- `git -C <directory> <arguments>` as an argument list, output captured, timeout (default 30 s).
- Environment from `git_environment`: the given mapping (or `os.environ`) without any `GIT_*` variable (`GIT_DIR`,
  `GIT_WORK_TREE`... could point git at another repository), plus `GIT_ENVIRONMENT` (`LC_ALL=C`, no optional locks,
  no prompt).
- It returns the completed process whatever the exit code and lets `FileNotFoundError`, `subprocess.TimeoutExpired`
  and `OSError` through: callers decide. `sources/integrations/git/repository.py:run_git` turns them into
  `ProjectEnvironmentError`; the scanner, `dirty_files` and `build_info.py` fall back silently.

## 7. build_info.py

`collect_build_info` answers where the running JCCS comes from, without network:

1. `.git` in `INSTALL_ROOT`: source `git`, commit, commit date and dirty state from git (5 s timeout per call).
2. else a valid `sources/build_info.json` (`source` in `RELEASE_SOURCES`): its source, version, date and commit.
3. else source `unknown`, with `PROGRAM_VERSION`.

Runtime fields (implementation, Python version, platform) are always filled. `write_build_info` writes the file for
the release pipeline (see `devs/docs/scripts.md`). `INSTALL_ROOT` is the directory that holds `sources/`, also used
as the root of the JarTest suite and of git updates.

`compiled_binary()` tells whether JCCS runs as a binary compiled by Nuitka: each compiled module has the global
`__compiled__`. Then `sys.executable` is that binary, which takes jccs arguments and no Python option, so
`sources/ui/children.py:child_command` runs the binary itself and `sources/engine/pool.py:start_forkserver` starts no
server (plan 33, ARCH-02). It is always false in a Python install, the archive of plan 33 included.

## 8. schema.py

`schema_errors(schema, value)` validates a value against the JSON Schema subset used by
`sources/outputs/json/report.schema.json`: `type`, `const`, `enum`, `required`, `properties`, `additionalProperties`
(schema form), `items`, `minimum`. Booleans are not numbers. It returns messages with a `$.path` and never raises.

## 9. stdin.py

`read_stdin_bytes(services, limit, what)` reads `Services.stdin` as bytes (its binary `buffer` when there is one, so
the encoding of the file is kept; a text stream is encoded with `surrogateescape`), in chunks of
`sources/constants.py:STDIN_CHUNK_BYTES`, and stops one chunk past `limit`. A closed stdin (`Services.stdin` None) or
more than `limit` bytes raises `UsageError` (exit `2`) whose message starts with `what` (`--stdin`,
`--stdin-filelist`). The callers pass `STDIN_MAX_BYTES` for a buffer and `FILELIST_MAX_BYTES` for a file list. It
moved from `subcommands/check/handler.py:_read_stdin_bytes` in 3.10.0, when `format --stdin` needed it.

## 10. Extension points

- A helper goes here only when two or more packages need it and it has no domain knowledge; otherwise it stays in its
  package.
- A new JSON Schema keyword used by a shipped schema needs support in `schema.py:schema_errors`, or the contract test
  passes without checking it.

## 11. Invariants and limits

INVARIANT: `collect_build_info` never uses the network and never raises (git failures fall back to the next source).
INVARIANT: a disabled `RunLog` writes nothing on disk.
INVARIANT: every git call of JCCS goes through `git.py:git_run`, so no `GIT_*` variable of the caller reaches git.
INVARIANT: `read_stdin_bytes` never holds more than `limit` plus one chunk in memory (`JT_hardening_standard_input`).
LIMIT:     `schema.py` ignores unknown keywords (`$ref`, `pattern`, `oneOf`...); schemas using them are only partly
checked.
LIMIT:     two version parsers exist: `versions.py` (dotted integers, constraints) and
`sources/integrations/update/releases.py` (release versions with pre-releases).
LIMIT:     plan 01 limits `utils` to the standard library; `build_info.py` imports `sources/constants.py` and
`git.py`, `logging.py` imports `sources/errors/environment.py` and `jarbin_toolkit_log`, `stdin.py` imports
`sources/constants.py`, `sources/errors/usage.py` and `sources/services.py`.
