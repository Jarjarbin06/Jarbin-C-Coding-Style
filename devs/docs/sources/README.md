# sources

Code:    sources/__init__.py, sources/__main__.py, sources/application.py, sources/services.py, sources/constants.py,
         sources/enums.py
Plans:   devs/plans/01-core-architecture.md, devs/plans/02-cli-specification.md, devs/plans/13-insights.md,
         devs/plans/14-watch-and-shell.md, devs/plans/15-explanations.md, devs/plans/16-project-setup.md,
         devs/plans/17-terminal-ui.md, devs/plans/18-addon-system.md, devs/plans/32-team-adoption.md,
         devs/plans/34-format-and-lsp.md, devs/plans/35-update-notice.md, devs/plans/37-hardening.md
Checked: 2026-12-24

The top-level modules of `sources/` (the process entry, the seams, the CLI tree, the enums) and the map of its
packages.

## 1. Responsibility

`sources/` is the JCCS import package. Its top-level modules hold what every package shares; everything else lives
in a package with its own page (section 7). `jccs_api/`, next to it, is the public API for addons
(`devs/docs/jccs_api.md`); no module of `sources` outside `sources/addons/` imports it.

| File             | Holds                                                            |
|------------------|------------------------------------------------------------------|
| `__init__.py`    | Empty                                                            |
| `__main__.py`    | `python -m sources` calls `sources/application.py:run`           |
| `application.py` | Process entry: `main`, `run`, `report_error`                     |
| `services.py`    | `Services`: streams, environment and working directory, injected |
| `constants.py`   | Program identity and the declarative CLI tree (`ROOT_COMMAND`)   |
| `enums.py`       | Every enum of the program                                        |

## 2. application.py

### 2.1 Entry points

| Symbol                                | Role                                                                     |
|---------------------------------------|--------------------------------------------------------------------------|
| `sources/application.py:run`          | The only call to `sys.exit`; used by `bin/jccs` and `__main__.py`        |
| `sources/application.py:main`         | `main(argv, services) -> int`: parse, dispatch, map errors to exit codes |
| `sources/application.py:report_error` | Writes `jccs: error: <message>` then `hint: <line>` lines on stderr      |

`main` parses with `sources/cli/parser.py:ArgumentParser(ROOT_COMMAND)` and hands the result to
`sources/subcommands/runner.py:dispatch`, imported inside `main` so that importing `application` stays cheap.

When `dispatch` returns and `Services.user_session` is true, `main` calls `_after_command(services, tokens)` before it
returns the exit code (plan 35). `_after_command` imports and runs `sources/setup/update_notice.py:after_command`: start
the background update check when due, ask the update notice question once, or print the notice line
(`devs/docs/sources/setup.md` §6.8). It catches `JccsError`, `OSError` and `ValueError`, so nothing it does changes the
exit code. A command that raises (a `JccsError` mapped to its exit code) skips it.

### 2.2 Error mapping

| Raised                                                   | Output on stderr                                                                           | Exit code                    |
|----------------------------------------------------------|--------------------------------------------------------------------------------------------|------------------------------|
| `JccsError` and subclasses                               | `report_error`: message, then one `hint:` per line                                         | `error.exit_code`            |
| `KeyboardInterrupt`                                      | `jccs: interrupted`                                                                        | `ExitCode.INTERRUPTED` (130) |
| `BrokenPipeError` (the reader of stdout went away)       | nothing; stdout is pointed at the null device (`_silence_closed_stdout`)                   | `ExitCode.OK` (0)            |
| `OSError` whose `errno` is in `OUTPUT_ERRNOS`            | `jccs: error: cannot write the output: <strerror>.`; stdout is silenced                    | `ExitCode.ENVIRONMENT` (4)   |
| `ModuleNotFoundError` of a module outside `OWN_PACKAGES` | `the Python module '<name>' is missing` and `MISSING_MODULE_HINT`, written without `Style` | `ExitCode.ENVIRONMENT` (4)   |
| any other `Exception`                                    | `jccs: internal error: <type>: <message>` and a hint                                       | `ExitCode.INTERNAL` (1)      |

With `JCCS_DEBUG` set (`sources/application.py:DEBUG_VARIABLE`), an internal error also prints its Python traceback.
`OUTPUT_ERRNOS` (plan 37, HARDEN-10) holds `ENOSPC`, `EDQUOT`, `EIO`, `EBADF` and `EFBIG`: a full device
(`/dev/full`), a quota, an input/output error or a closed descriptor; the handler re-raises any other `OSError`. `main`
flushes stdout before it returns the code of `dispatch`, so a write error of the buffered output reaches this mapping.

Closed standard streams (HARDEN-10): `Services.stderr` None (fd 2 closed at start) is replaced by the null device, so
a closed stderr never changes the exit code; `Services.stdout` None ends the run before `dispatch` with
`jccs: error: standard output is closed.` and a hint on stderr, exit `4`. The streams are flushed in a `finally`
block: a stdout flush error silences stdout (`_silence_closed_stdout`), a stderr flush error is ignored.

`report_error` splits the hint from the message (`sources/application.py:_error_parts`) because
`sources/errors/base.py:JccsError` stores both joined by a line break.

## 3. services.py

`sources/services.py:Services` is a frozen dataclass of the process seams: `stdin`, `stdout`, `stderr`, `env`, `cwd`,
`addon_candidates`, `user_session` and `update_starter`. Handlers receive it and never read `sys.stdin`,
`sys.stdout`, `os.environ` or `Path.cwd()` themselves.

| Member                    | Role                                                                                                  |
|---------------------------|-------------------------------------------------------------------------------------------------------|
| `Services.from_process`   | Real streams, a frozen copy of `os.environ`, the current directory, `user_session=True`               |
| `Services.user_session`   | True only for the real process: enables `application._after_command` (update notice, plan 35)         |
| `Services.update_starter` | Starter of the background update check (`notice.Starter`); None starts a detached process             |
| `Services.is_tty`         | Whether a stream is a terminal (false on any error)                                                   |
| `Services.color_enabled`  | Off with a flag, `NO_COLOR` or `JCCS_NO_COLOR`; on with `FORCE_COLOR`; else tty and `TERM` not `dumb` |
| `Services.candidates`     | `addon_candidates` when injected, else `sources/addons/discovery.py:find_candidates(env, cwd)`        |

Tests build `Services(io.StringIO(), stdout, stderr, env, cwd)` and call `main` in-process
(`tests/JT/APPLICATION/JT_APPLICATION_JCCS_Entry.py:run_main`). The addon tests also pass `addon_candidates`, so that
no test reads the entry points of the real environment (ADD-15, `devs/docs/sources/addons.md`). Test services keep
`user_session` False, so no test starts an update check or touches the real update state; the update notice tests set
it with a recording `update_starter` (`tests/JT/APPLICATION/JT_APPLICATION_JCCS_UpdateNotice.py`).

## 4. constants.py

Two kinds of content, in this order:

1. Program identity: `PROGRAM_NAME`, `PROGRAM_DESCRIPTION`, `PROGRAM_VERSION`, `PROGRAM_AUTHOR`, `PROGRAM_URL`,
   `PROGRAM_CONTACT`, `PROGRAM_LICENSE`, `PROGRAM_LICENSE_URL`, `MINIMUM_PYTHON`, `RUNTIME_DEPENDENCIES`,
   `UI_DEPENDENCIES` (the exact pins of the optional `[ui]` extra: `textual` `8.2.8`).
2. The CLI tree, built from `sources/cli/arguments.py` specs:

```text
shared value specs        VALUE_PATH, VALUE_CATEGORY, VALUE_RULE, VALUE_RULE_ARGUMENT, VALUE_RULE_ARGUMENT_VALUE,
                          VALUE_SECONDS
GLOBAL_FLAGS              + GLOBAL_EXCLUSIVE_GROUPS
CHECK_FLAGS               + CHECK_EXCLUSIVE_GROUPS   -> CHECK_COMMAND
WATCH_FLAGS               (from WATCH_SHARED_FLAGS)  -> WATCH_COMMAND
FORMAT_FLAGS              (from FORMAT_SHARED_FLAGS) -> FORMAT_COMMAND
RULE_FLAGS                + RULE_EXCLUSIVE_GROUPS    -> RULE_COMMAND
INFO_FLAGS                + INFO_EXCLUSIVE_GROUPS    -> INFO_COMMAND
UPDATE_FLAGS              + UPDATE_EXCLUSIVE_GROUPS  -> UPDATE_COMMAND
TEST_FLAGS                                           -> TEST_COMMAND
HISTORY_FLAGS                                        -> HISTORY_COMMAND
EXPLAIN_FLAGS                                        -> EXPLAIN_COMMAND
STATS_FLAGS                                          -> STATS_COMMAND
SCORE_FLAGS                                          -> SCORE_COMMAND
DOCTOR_FLAGS                                         -> DOCTOR_COMMAND
INIT_FLAGS                                           -> INIT_COMMAND
PROMPT_FLAGS              + PROMPT_EXCLUSIVE_GROUPS  -> PROMPT_COMMAND
UI_FLAGS                                             -> UI_COMMAND
ADDONS_FLAGS              + ADDONS_EXCLUSIVE_GROUPS  -> ADDONS_COMMAND
ROOT_COMMAND              program name, GLOBAL_FLAGS, the sixteen subcommands
```

Each subcommand block starts with a banner comment (`# === ... ===`), and every `FlagSpec` has a one-line comment
above it. The tree is data only: parsing (`sources/cli/parser.py`), help (`sources/cli/help.py`) and shell completion
(`sources/cli/completion.py`) are generated from it.

Shared constants of `jccs explain` sit before the CLI tree: `CATEGORY_PAGES` and `REPOSITORY_FILE_URL` (reference links;
`CATEGORY_PAGES` also orders the pages of `sources/docs/rules.py`), `INTERNAL_CODE_PREFIX`, `EXPLAIN_SUGGESTION_COUNT`,
`EXPLAIN_SUGGESTION_CUTOFF`, `EXPLAIN_INDENT`, `EXPLAIN_SCHEMA_VERSION`, `EXPLAIN_WRAP_WIDTH`, `EXPLAIN_SEPARATOR`, the
example truncation budget (`EXAMPLE_LINE_BUDGET`, `EXAMPLE_HEAD_LINES`, `EXAMPLE_CONTEXT_LINES`, `EXAMPLE_TAIL_LINES`),
and the rule file schemas (`RULE_SCHEMA_VERSION`, `SUPPORTED_RULE_SCHEMAS`, `RULE_KEY_SCHEMAS`). See
`devs/docs/sources/explain.md` and `devs/docs/sources/rules.md` §4.1.

Shared constants of the insights and terminal layout sit there too: `ANY_RULE` (`*`; since 3.0.0 `check` takes selectors
and no longer reads it), `LINES_PER_KLOC` (score and stats densities), `STORE_TIME_FORMAT` (UTC times of the history
store and the snapshots) and `LOCAL_TIME_FORMAT` (local times of the `history` tables and the `stats` header),
`SNAPSHOT_DIRECTORY_NAME` (`projects-3`; the 2.x `LEGACY_SNAPSHOT_DIRECTORY_NAME`, `projects`, is never read) and
`SNAPSHOT_SCHEMA_VERSION` (snapshot files), `MAXIMUM_SCORE` (highest score, `--fail-under` bound), `BADGE_LABEL` and
`SCORE_SCHEMA_VERSION` (`jccs score`), `STATS_SCHEMA_VERSION`, `DEFAULT_STATS_TOP`, `STATS_BAR_WIDTH`, `STATS_BAR_CHARS`
and `ASCII_STATS_BAR_CHARS` (`stats --graph`), and `DEFAULT_TERMINAL_WIDTH`
(`sources/outputs/terminal/layout.py:terminal_width`). See `devs/docs/sources/insights.md` §3, §6.5 and §7 and
`devs/docs/sources/subcommands.md` §12 and §13.

Shared constants of `jccs doctor`: `DOCTOR_HTTP_TIMEOUT` (3 s, update check), `DOCTOR_SCHEMA_VERSION` (`--json`),
`CACHE_WARNING_SIZE` (512 MiB, `project.cache`), `HOOK_MARKER` (`# jccs-hook:`, `project.hooks`),
`DIRECTORY_PRIVATE_MODE` (`0700`, global directory, also used by `sources/insights/store.py`) and
`UTC_STAMP_FORMAT` (UTC time of a file moved aside). See `devs/docs/sources/setup.md` §4.

Shared constants of `jccs doctor` and `jccs init`: `COMPLETION_HEADER`, `COMPLETION_LOADER`, `PROMPT_LOADER`,
`PRE_COMMIT_ENTRY` and `PRE_COMMIT_FILE` (texts looked for in completion scripts, rc files and
`.pre-commit-config.yaml`). Constants of the presets of `jccs init`: `BUILTIN_PRESETS_DIRECTORY`,
`GLOBAL_PRESETS_DIRECTORY_NAME` (`presets`), `PRESET_FILE_SUFFIX`, `PRESET_SECTION`, `PRESET_SCHEMA_VERSION` (`2`),
`PRESET_NAME_PATTERN`, `NO_PRESET` (`none`), `DEFAULT_PRESET` (`epitech`), `PRESET_EXTENDS_DEPTH` (`8`) and
`PRESET_KEYS`. See `devs/docs/sources/configs.md` §6.8 and `devs/docs/sources/setup.md` §6.

Constants of the `jccs.ini` schema: `PROJECT_CONFIG_VERSION` (`8`), `FIXED_SECTIONS` (with `limits` and `watch`),
`CONFIG_SECTION_SCHEMAS` (`limits` and `watch` need schema `2`, `rulesets`, `addons` and `files` schema `3`),
`LIMITS_KEYS`, `DEFAULT_LIMITS_NAME` (`limits`), `WATCH_KEYS` (`[watch]`, also in `GLOBAL_SECTIONS`). See
`devs/docs/sources/configs.md` §6.2 and §6.9.

Constants of the memory budget (plan 38): `MEMORY_SAMPLE_SECONDS` (0.1), `MEMORY_STOP_RATIO` (0.95),
`MEMORY_BASE_BYTES` (96 MiB), `WORKER_BASE_BYTES` (64 MiB) and `DEFAULT_MEMORY_GOAL` (1 GiB, the worker count of
`-p` without a budget), read by `sources/engine/memory.py` (`devs/docs/sources/engine.md` §3.5.3); the estimates
`TOKEN_BYTES_PER_SOURCE_BYTE` (46), `UNIT_BYTES_PER_SOURCE_BYTE` (95) and `DERIVED_BYTES_PER_SOURCE_BYTE` (12); the
caps `CONTEXT_TOKEN_CACHE_BYTES` (64 MiB), `CONTEXT_UNIT_KEEP_BYTES` (256 MiB), `CONTEXT_UNITS_KEPT` (4) and
`DERIVED_SOURCE_BYTES` (32 MiB) of the project context and the lazy source files (`devs/docs/sources/analysis.md` §4,
§9.2); `VALUE_MEMORY` (`<size>` of `--max-memory`). The size units and the floor are in `sources/cli/converters.py`
(`MEMORY_UNITS`, `MAX_MEMORY_FLOOR`, `MAX_MEMORY_NONE`).

Constants of `jccs ui`: `UI_KEYS` (the `[ui]` section of the global config, in `GLOBAL_SECTIONS` only; every key
without a default), `UI_DEFAULT_THEME` (`jccs-dark`, when neither `--theme` nor `[ui] theme` names one),
`UI_SYMBOL_SETS` (`auto`, `unicode`, `ascii`; `[ui] symbols`), and its CLI block `UI_FLAGS` (`--screen`, `--watch`,
`--theme`, `--no-mouse`, `-c`) and `UI_COMMAND` (one optional path operand). See `devs/docs/sources/configs.md` §6.12
and `devs/docs/sources/ui.md`.

Constants of the update notice (plan 35): `NOTICE_FILE_NAME` (`update-notice`), `NO_UPDATE_CHECK_VARIABLE`
(`JCCS_NO_UPDATE_CHECK`), `UPDATE_NOTICE_SHELL`, `UPDATE_NOTICE_OUTPUT`, `UPDATE_NOTICE_OFF` (values of
`[update] notice`), `GLOBAL_UPDATE_KEYS` (`check`, `notice`; the `[update]` section of `GLOBAL_SECTIONS`), and the
`update` mark of each `SYMBOL_SETS` entry (` ⬆`, ` ^`, nerd U+F062). The intervals, timeout and lock name are in
`sources/integrations/update/notice.py` (`devs/docs/sources/integrations.md` §5.6).

Constants of `jccs watch`, in its CLI block: `WATCH_SHARED_FLAGS` (check flags copied into `WATCH_FLAGS`),
`WATCH_UNAVAILABLE_FLAGS` (`group_by`, `top`), `WATCH_FORMATS` (`text`, `json`), `WATCH_DEFAULT_INTERVAL` (0.5 s),
`WATCH_DEFAULT_DEBOUNCE` (0.2 s), `WATCH_DEBOUNCE_CAP` (2 s), `WATCH_QUIT_WORDS`, `WATCH_JSON_SCHEMA_VERSION` (`4`),
and the notification constants `NOTIFY_MIN_GAP` (2 s), `NOTIFY_TIMEOUT` (2 s), `NOTIFY_EXPIRE_MS` (5000) and
`NOTIFY_MAX_FAILURES` (3). See `devs/docs/sources/watch.md` and `devs/docs/sources/integrations.md`.

Constants of `jccs format` (3.10.0, plan 34), in its CLI block: `FORMAT_SHARED_FLAGS` (check flags copied into
`FORMAT_FLAGS`), `FORMAT_FIRST_VERSION` (`3.10.0`, the `since` of every flag) and `FORMAT_STDIN_CONFLICTS` (`diff`,
`parallel`). `FORMAT_MAX_PASSES` stays in `sources/subcommands/format/handler.py`, its only user. See
`devs/docs/sources/subcommands.md` §19.

Every constant used by two modules or more lives in `constants.py`, under the section banner of its package
(`ANALYSIS`, `RULES AND PRIMITIVES`, `PROJECT AND GLOBAL CONFIGURATION`, `FIXERS`, `INSIGHTS`, `INTEGRATIONS`,
`SUBCOMMANDS`, `ADDONS`, `SETUP`, `DOCUMENTATION PAGES`, `UI`); a constant used by one module stays in that module.
The UI tab contracts stay with their tabs: `KEYS`, `*_KEYS` and `SCOPE_*` of `sources/ui/tabs/<tab>/keys.py`, the
key tables of `sources/ui/keymap.py`, `CONTROLS` of each `controls.py`.

LIMIT:     a shared value built from a class of another package stays in that package, because `constants.py` would
import it in a cycle: `EMPTY_ADDONS` (`addons/addon_set.py`), `NO_ADDONS` (`cli/completion.py`), `INTERNAL_CODES`
(`explain/internal.py`), `FIXER_NAME_REGISTRY` (`fixers/names.py`), `VANILLA_KINDS` and `VANILLA_KIND_REGISTRY`
(`languages/kinds.py`), `VANILLA_LANGUAGES` (`languages/registry.py`), `PRIMITIVES` and `PRIMITIVE_REGISTRY`
(`rules/primitives/registry.py`), `RUN_COLUMNS` (`ui/tabs/insights/model.py`).

`RUNTIME_DEPENDENCIES` and `MINIMUM_PYTHON` mirror `pyproject.toml`; `jccs info --check-env` checks the installed
versions against them, and `tests/JT/APPLICATION/JT_APPLICATION_JCCS_Info.py` checks the mirror.

## 5. enums.py

Every enum of the program, so that `constants.py`, the CLI and the domain packages share one definition. Each member
has a comment above it and the class docstring lists every member.

| Group           | Enums                                                                                                                                               |
|-----------------|-----------------------------------------------------------------------------------------------------------------------------------------------------|
| Process and CLI | `ExitCode`, `RepeatPolicy`, `OutputFormat`, `ReportFormat`, `SelfTestFormat`, `Shell`, `UpdateChannel`, `GroupBy` (`--group-by`, `[jccs] group_by`) |
| Analysis        | `FileKind`, `Layer`, `TokenKind`, `NodeKind`, `CodeContext`, `StorageFilter`                                                                        |
| Rules           | `SeverityLevel`, `Detection`, `RuleStatus`, `ReportMode`, `FixApplicability`, `BananaSupport`, `ArgumentType`, `ExampleKind`                        |
| Shell prompt    | `PromptShell` (`prompt --shell`), `PromptSymbols` (`prompt --symbols`), `RunState`, `RunScope` (fields of `.JCCS/status`)                           |
| History, stats  | `HistoryMetric` (`history --metric`), `StatsSection` (`stats --by`); `RunScope` is also a column of the history store                               |
| Explanations    | `ExplanationKind` (rule or internal), `MatchKind` (resolution step, JSON `matched_by`), `ExampleMode` (`explain` examples)                          |
| Doctor          | `DoctorGroup` (`doctor --only`, run order of the groups), `DoctorStatus` (`ok`, `warning`, `error`, `skipped`)                                      |
| Init            | `PresetSource` (`built-in`, `global`, `file`), `HookKind` (`init --hooks`), `InitAction` (kind of a step of `init`)                                 |
| Watch           | `NotifyOn` (`watch --notify-on`, `[watch] notify_on`: `change`, `new`, `always`)                                                                    |
| Terminal UI     | `UiScreen` (`ui --screen`: the tabs, `history` an alias of `insights`)                                                                              |
| Addons          | `AddonSource` (`installed`, `path`), `AddonState` (`enabled`, `required`, `available`, `missing`, `invalid`, `disabled`)                            |
| Fix session     | `FixDecision` (`pending`, `accepted`, `skipped`), `FixItemState` (`pending`, `accepted`, `skipped`, `rejected`); `devs/docs/sources/fixers.md` §6.9 |

`ExitCode` values are part of the CLI contract (plan 02, section 8); `tests/JT/JT_JCCS_Enums.py` pins them.

## 6. Data flow

```text
bin/jccs or python -m sources
  -> sources/application.py:run
  -> sources/application.py:main          Services.from_process()
  -> sources/cli/parser.py:ArgumentParser.parse(argv)
  -> sources/subcommands/runner.py:dispatch
  -> sources/subcommands/registry.py:load_command -> <Command>.run -> <handler>
  -> sources/application.py:_after_command  user_session only: sources/setup/update_notice.py:after_command
  <- ExitCode, or a JccsError mapped by main
```

## 7. Package map

| Package        | Page              | Role                                                                                                |
|----------------|-------------------|-----------------------------------------------------------------------------------------------------|
| `addons`       | `addons.md`       | Addon discovery, manifests, loader, `AddonSet` registries, two-phase project loading                |
| `analysis`     | `analysis.md`     | Decode, lex and parse C/H files; facts; the project context                                         |
| `cache`        | `cache.md`        | Result cache: SQLite store, engine fingerprint, diagnostic codec                                    |
| `cli`          | `cli.md`          | Flag and command specs, parser, help, shell completion                                              |
| `configs`      | `configs.md`      | Strict INI reader and editor, `.JCCS/jccs.ini` and global config, rule settings, custom rule files  |
| `diagnostics`  | `diagnostics.md`  | `Diagnostic`, `Location`, fingerprints                                                              |
| `docs`         | `docs.md`         | Markdown helpers and rule pages of the generated reference (`make docs`, `jccs_api.docs`)           |
| `engine`       | `engine.md`       | `check_project` with result cache: plan, run, outcome; rule examples                                |
| `explain`      | `explain.md`      | Rule explanations: resolution, model, text and JSON, reference links                                |
| `errors`       | `errors.md`       | `JccsError` hierarchy with hints and exit codes                                                     |
| `fixers`       | `fixers.md`       | Fix model, fixers, conflicts, verification, journal, writer, diff                                   |
| `insights`     | `insights.md`     | Score, `.JCCS/status` file, history store and snapshots, statistics from the snapshot               |
| `integrations` | `integrations.md` | git, GitHub Actions files, self-update (network), shell prompt, notifications                       |
| `languages`    | `languages.md`    | File kinds and their assignment, language frontends (C, Make), fix verifiers, the language registry |
| `registries`   | `registries.md`   | `Registry` of qualified names (`<package>:<name>`); primitive and fixer-name registries             |
| `outputs`      | `outputs.md`      | Report renderers (text, json, junit, sarif, github, html), terminal layout helpers                  |
| `rules`        | `rules.md`        | Rule `.ini` loader, catalog, check primitives, built-in rules                                       |
| `selftest`     | `selftest.md`     | Self-test shipped with the program (`jccs test`, `selftest/...`)                                    |
| `setup`        | `setup.md`        | `jccs doctor` checks and repairs, environment checks, `jccs init` planning, `info` data             |
| `subcommands`  | `subcommands.md`  | Dispatcher, registry, one package per subcommand                                                    |
| `utils`        | `utils.md`        | Globs, versions, run log, build information, JSON schema validator                                  |
| `watch`        | `watch.md`        | `jccs watch` session: poller, loop, runs, frames, JSON lines, alternate screen                      |
| `ui`           | `ui.md`           | `jccs ui`: Textual application, tabs, jobs, backend over the domain packages                        |

## 8. Invariants and limits

INVARIANT: `sys.exit` is called only by `sources/application.py:run`.
INVARIANT: no exception escapes `sources/application.py:main` except an `OSError` outside `OUTPUT_ERRNOS`; every
           other path returns an `int`.
LIMIT:     an `OSError` outside `OUTPUT_ERRNOS` that reaches `main` (a `PermissionError` no package wrapped) is
           re-raised by its handler and escapes with a traceback, instead of the internal error of 3.9.0
           (`application.py:main`).
INVARIANT: `_after_command` never changes the exit code of a command and runs only for `Services.user_session`
(`JT_APPLICATION_JCCS_UpdateNotice:JT_notice_tests_never_check`).
INVARIANT: every flag description ends with a period (`tests/JT/JT_JCCS_Constants.py:JT_tree_flags_documented`).
LIMIT:     `UI_DEPENDENCIES` mirrors `[project.optional-dependencies] ui` of `pyproject.toml` by hand; no test compares
them, and `info --check-env` does not check it (`sources/subcommands/ui/handler.py` and the System tab of `jccs ui`
read the pin).
