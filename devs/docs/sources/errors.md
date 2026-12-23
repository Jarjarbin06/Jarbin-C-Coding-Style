# errors

Code:    sources/errors/, sources/application.py
Plans:   devs/plans/01-core-architecture.md, devs/plans/02-cli-specification.md, devs/plans/13-insights.md,
         devs/plans/22-rulesets.md, devs/plans/18-addon-system.md, devs/plans/19-public-api.md,
         devs/plans/37-hardening.md, devs/plans/38-memory.md
Checked: 2026-12-23

The exception hierarchy of JCCS and how each error becomes a message and an exit code.

## 1. Responsibility

`sources/errors/` defines every error JCCS raises on purpose, one file per kind of error. Each user-facing class
carries its exit code. Library code raises; only `sources/application.py:main` catches, prints and returns the exit
code (plan 01, ARCH-05).

- It depends on `sources/enums.py:ExitCode`, `jarbin_toolkit_error` and, for `control.py` only,
  `sources/analysis/tokens.py:Token`.
- Code below `application.py` MUST NOT print an error or call `sys.exit`.
- A new error class goes in the file of its kind (table of §2); a constant shared by several files goes in
  `sources/constants.py`, not in this package.

## 2. Files

| File             | Holds                                                                                                        |
|------------------|--------------------------------------------------------------------------------------------------------------|
| `base.py`        | `JccsError`, `InvalidErrorDefinition`, `suggestion_hint` ("Did you mean ...?" hint)                          |
| `internal.py`    | `InternalError`, `FlagDefinitionError`, `CacheCodecError`, `RegistryError`, `GenerationError`                |
| `usage.py`       | `ValueConversionError`, `UsageError` and its subclasses (§3)                                                 |
| `config.py`      | `ConfigError` and its subclasses, `_located` (path and line prefix)                                          |
| `environment.py` | `ProjectEnvironmentError`, `MemoryLimitError`, `HistoryStoreError`, `UiUnavailableError`                     |
| `addons.py`      | `AddonError`, `AddonLoadError`, `AddonApiError`, `AddonConflictError`, `AddonMissingError`                   |
| `control.py`     | Control flow, never shown: `ParseError`, `UnstableValueError`, `TestTimeout`, `WatchStopped`, `JobCancelled` |
| `ui.py`          | Refusals of the terminal UI, shown as a toast or in the console: `JobRefused`, `ConsoleRefused`              |

Imports between the files:

```text
base.py <- internal.py, usage.py, config.py, environment.py
base.py, config.py, environment.py <- addons.py
control.py -> sources/analysis/tokens.py   (independent of base.py)
ui.py                                      (independent of base.py)
```

Control-flow exceptions, each raised and caught in one place:

| Class                | Raised by                                               | Caught by                                        |
|----------------------|---------------------------------------------------------|--------------------------------------------------|
| `ParseError`         | `sources/analysis/parser.py:Parser`                     | `Parser`, which turns the region into `ERROR`    |
| `UnstableValueError` | `sources/engine/incremental.py:_stable`                 | `sources/engine/incremental.py:PlanSigner`       |
| `TestTimeout`        | `sources/subcommands/test/runner.py:_time_budget`       | `sources/subcommands/test/runner.py:run_case`    |
| `WatchStopped`       | `sources/subcommands/watch/handler.py:_stop_on_sigterm` | `sources/subcommands/watch/handler.py:run_watch` |
| `JobCancelled`       | `sources/ui/jobs.py:JobContext.check_cancelled`         | `sources/ui/jobs.py` (the job runner)            |

## 3. Hierarchy

```text
JException (jarbin_toolkit_error)
  JccsError                         exit 1 (INTERNAL)
    InternalError                   exit 1
      FlagDefinitionError           invalid CLI spec in sources/constants.py
      CacheCodecError               diagnostic the result cache cannot encode, never shown
    UsageError                      exit 2 (USAGE)
      UnknownFlagError, UnknownCommandError, UnexpectedArgumentError, MissingFlagValueError,
      UnexpectedFlagValueError, InvalidFlagValueError, DuplicateFlagError, ConflictingFlagsError,
      MissingRequiredFlagError, InvalidOperandError, FeatureUnavailableError, MissingCommandError,
      UnknownRuleError, UnknownPresetError
    ConfigError                     exit 3 (CONFIG), optional path and line
      IniSyntaxError, RuleDefinitionError, ProjectConfigError, PresetError, UnknownSelectorError
        BareRuleIdError             a 2.x rule ID (functions/number_of_lines) where 3.0.0 needs a qualified one
      AddonLoadError                invalid manifest, lazy reference, rule file, preset or config key of an addon
        AddonApiError               the manifest targets a jccs_api version this JCCS does not provide
      AddonConflictError            two packages provide one language, claim, qualified name or code
    ProjectEnvironmentError         exit 4 (ENVIRONMENT)
      AddonMissingError             an enabled addon is not installed, or not in the required version range
      MemoryLimitError              a check needs more memory than [jccs] max_memory or --max-memory (plan 38)
    AddonError                      exit 4 (ENVIRONMENT) by default, base of the errors an addon defines
    HistoryStoreError               exit 4 (ENVIRONMENT), history store, snapshot or global directory unusable
    UiUnavailableError              exit 4 (ENVIRONMENT), jccs ui without a working Textual
  JErrorValue (jarbin_toolkit_error)
    ValueConversionError            raised by CLI converters, never reaches the entry point

Exception
  ParseError, UnstableValueError    control flow (control.py)
  WatchStopped, JobCancelled        control flow (control.py)
  JobRefused, ConsoleRefused        UI refusals (ui.py), caught by ui/app.py and ui/overlays/console.py
  GenerationError                   code make docs cannot document (internal.py), caught by generate_docs.py
ValueError
  RegistryError                     registry name registered twice, after the freeze, or unknown (internal.py)
TypeError
  InvalidErrorDefinition            an error class defined outside sources uses an outcome exit code (base.py)
BaseException
  TestTimeout                       control flow (control.py), passes through `except Exception`
```

| Base                      | Exit | Raised for                                                                                                       |
|---------------------------|------|------------------------------------------------------------------------------------------------------------------|
| `UsageError`              | `2`  | Bad command line, refused combination, unavailable feature                                                       |
| `ConfigError`             | `3`  | Invalid `jccs.ini`, rule `.ini`, INI syntax, unknown selector, 2.x rule ID or schema, invalid preset             |
| `ProjectEnvironmentError` | `4`  | Filesystem, git, network, missing dependency, write failure                                                      |
| `HistoryStoreError`       | `4`  | Unusable store or snapshot, relative `JCCS_GLOBAL_DIR`; `stats`, `score` with no snapshot or no global directory |
| `MemoryLimitError`        | `4`  | A file larger than the memory budget, or a run stopped near it (`engine/memory.py`); no report written           |
| `UiUnavailableError`      | `4`  | `jccs ui` without Textual, or Textual fails to import (hint: the install command of the `[ui]` extra)            |
| `InternalError`           | `1`  | Bugs: invalid flag specification, unencodable diagnostic, an addon settings validator that raised something else |
| `AddonError`              | `4`  | Errors defined by an addon that are neither configuration nor usage errors (its default)                         |

### 3.1 Addon errors and the exit-code guard

`addons.py` holds the errors of the addon system (plan 18 §9). `jccs_api.errors` re-exports `AddonError`,
`AddonLoadError` and the base classes (`devs/docs/jccs_api.md` §3.3). Who raises them:

| Class                | Exit | Raised by                                                                                                                                            |
|----------------------|------|------------------------------------------------------------------------------------------------------------------------------------------------------|
| `AddonLoadError`     | `3`  | `jccs_api` manifest objects; `sources/addons/`: refused candidate, import failure, manifest, lazy reference, `requires` cycle, malformed requirement |
| `AddonApiError`      | `3`  | `jccs_api.require`; `sources/addons/manifest.py:check_api` (another API major, or a newer revision)                                                  |
| `AddonConflictError` | `3`  | `sources/addons/addon_set.py:AddonSet.kinds`: one language or one file pattern claimed by two packages                                               |
| `AddonMissingError`  | `4`  | `sources/addons/loader.py:load_addons`: enabled or required addon not installed, or out of range                                                     |

A malformed `[addons] enable` entry becomes a `ProjectConfigError` with the file line
(`configs/project.py:_read_addon_requirements`). "No language to check" (ADD-23) is a `ProjectEnvironmentError`
(exit `4`, `sources/addons/project.py:checked_languages`). In `jccs addons`, a broken addon is a state or an
`--check` row, never a raised error; only its exit code becomes `3`.

`JccsError` has two class attributes for `jccs explain` (plan 18 §9.1), both None on every class of `sources`:

| Attribute | Value                                                  |
|-----------|--------------------------------------------------------|
| `code`    | Code of the error class, `<addon>:<id>`                |
| `advice`  | How to solve the error, shown with the class docstring |

`JccsError.__init_subclass__` refuses an outcome exit code on a class defined outside `sources` (API-06): when the
module of the new class does not start with `INTERNAL_MODULE_PREFIX` (`sources.`) and its `exit_code` is in
`OUTCOME_EXIT_CODES` (`OK` 0, `UPDATE_AVAILABLE` 10, `FINDINGS` 84, `INTERRUPTED` 130), it raises
`InvalidErrorDefinition` (a `TypeError`) with the message `Error class '<module>.<name>' uses exit code <n> (<NAME>),
which belongs to an outcome; use CONFIG, USAGE, ENVIRONMENT or INTERNAL.` The check runs when the class is created,
so in the addon's own tests, never during a user's run.

## 4. Messages

- `JccsError(message, hint=None)`: the message is one sentence; the hint is an optional next step. `str(error)` is
  the message and the hint on separate lines; `error.hint` keeps the hint alone.
- `ConfigError` prefixes the message with `<path>:<line>: ` when known (`config.py:_located`). It keeps the bare
  message in `detail` and an optional `key` (the configuration key at fault, given by an addon settings validator);
  `locate(path, line)` re-initialises the error with a location, keeping its class, hint and key
  (`sources/configs/project.py:_validate_addon_settings`).
- `base.py:error_message(error)` returns the message without its hint. Code MUST use it rather than `error.args[0]`:
  some subclasses pass other constructor arguments (`UnknownSelectorError(selector, ...)`), which `args` keeps.
  `sources/application.py:_error_parts`, `sources/configs/preset.py` and `sources/setup/project_init.py` call
  it; `sources/configs/preset.py:bare_message` also strips the `<path>:<line>: ` prefix before re-locating a message.
- Unknown names carry suggestions as the hint, "Did you mean 'x' or 'y'?" (`base.py:suggestion_hint`).
- `UnknownPresetError(preset, suggestions, is_path)`: `Unknown preset '<name>'.` with close names, else the hint
  `List the presets with: jccs init --list-presets`; for a path, `No preset file at '<path>'.` (exit `2`).
- `PresetError` (exit `3`) is raised by `sources/configs/preset.py` and `sources/setup/project_init.py`; a
  `ConfigError` of the `jccs.ini` loader, or a binding error of `build_plan`, is re-raised as `PresetError` with the
  preset path (and the same line when known).
- `BareRuleIdError(selector, suggestion, guide, path=)` (exit `3`, a subclass of `UnknownSelectorError`):
  `'<selector>' is not a rule ID in JCCS 3.0.0; did you mean <qualified ID> (<code>)?`, with the hint
  `Rule IDs are qualified since 3.0.0. See the migration guide: <guide>` (`sources/constants.py:MIGRATION_GUIDE`). It
  is raised by `sources/rules/catalog.py` when a selector resolves; callers that read it from the command line turn
  it into a `UsageError` (exit `2`): `sources/engine/plan.py:build_plan` (with `--only: ` or `--override: ` before
  the message), `sources/configs/custom_rules.py:find_rule` (`jccs rule`) and `sources/explain/resolve.py:_refuse_bare`
  (`jccs explain`). A `[rule:<id>]` section with a 2.x ID becomes a
  `ProjectConfigError`: `[rule:<id>] names a rule by its 2.x ID; write [rule:<qualified ID>].`
- `MemoryLimitError` (exit `4`, plan 38 MEM-08) has two messages, both with a hint
  (`sources/engine/memory.py`): `<path> needs about <n> MB, more than [jccs] max_memory = <b> MB.` (hint `Raise
  max_memory (or --max-memory), exclude the file, or lower [jccs] max_file_size.`, `refuse_large_files`) and
  `The check stopped at <n> MB, near its budget [jccs] max_memory = <b> MB.` (hint `Raise max_memory (or
  --max-memory), check fewer files at once, or use fewer workers (-p).`, `MemoryGuard.check`). Sizes are in MiB,
  written `MB` (`describe_size`). The message names `[jccs] max_memory` also when the budget came from the flag.
- 2.x configuration files: `jccs.ini` of schema 1 or 2 (`ProjectConfigError`) and presets of schema 1
  (`PresetError`) carry `configuration schema <n> is from JCCS 2.x; ...` or `preset schema 1 is from JCCS 2.x; ...`
  and the same migration hint (plan 22, SET-11).
- An unknown set raises `ProjectConfigError` (`Unknown ruleset '<name>' for <language> in [rulesets].`) or, for
  `--ruleset`, `UsageError` (`--ruleset: Unknown ruleset '<name>'.`), with the known sets as hint. A custom rule code
  without the `[rules] custom_prefix` raises `RuleDefinitionError` (`sources/rules/catalog.py`).
- `ValueConversionError(reason, raw)` is turned into `InvalidFlagValueError` by the parser, which adds the flag.

## 5. Reporting

```text
application.py:main, before dispatch
  stderr is None            -> stderr replaced by the null device (a closed stderr never changes the exit code)
  stdout is None            -> "jccs: error: standard output is closed." + hint on stderr, exit 4

raise SomeError(...) -> ... -> application.py:main
  except JccsError          -> application.py:report_error   "jccs: error: <message>" + "hint: <hint>" on stderr
                            -> return error.exit_code
  except KeyboardInterrupt  -> "jccs: interrupted", exit 130
  except BrokenPipeError    -> silent, stdout pointed at the null device, exit 0 (`jccs ... | head`)
  except OSError            -> errno in OUTPUT_ERRNOS (ENOSPC, EDQUOT, EIO, EBADF, EFBIG): stdout pointed at the
                               null device, "jccs: error: cannot write the output: <strerror>.", exit 4
                               (`/dev/full`, full disk); any other errno goes on to `except Exception`
  except Exception          -> ModuleNotFoundError of a module outside OWN_PACKAGES: "jccs: error: the Python module
                               '<name>' is missing: ...", hint MISSING_MODULE_HINT, exit 4 (broken install, 3.6.0)
                            -> else "jccs: internal error: <type>: <message>", exit 1
                               traceback printed when JCCS_DEBUG is set
```

`main` flushes stdout at the end of a successful dispatch, inside the `try`, so a write error of buffered output
reaches the `OSError` branch. The `finally` block flushes stdout and stderr again; an `OSError` or `ValueError` there
points stdout at the null device (`_silence_closed_stdout`) or is ignored for stderr.

`application.py:run` is the only call to `sys.exit`.

`application.py:_after_command` (the update notice, plan 35) runs after a successful dispatch and swallows
`JccsError`, `OSError` and `ValueError`: it never reports an error nor changes the exit code. The `init` flags
`--install-update-notice` and `--remove-update-notice` raise `ProjectEnvironmentError` (exit `4`,
`Cannot change the shell start-up files: <reason>.`) when a start-up file cannot be read or written.

## 6. Extension points

- New error: subclass the base whose exit code fits (`UsageError`, `ConfigError`, `ProjectEnvironmentError`), with a
  message and a hint, in the file of that base (§2); keep the class docstring layout
  (`(JException -> JccsError -> <Base>)`).
- New control-flow exception (never reaches the user): `control.py`, deriving from `Exception` (or `BaseException`
  when user code catching `Exception` MUST let it through, like `TestTimeout`).
- New exit code: a member of `sources/enums.py:ExitCode` (values are tested by `JT_JCCS_Enums`), then a base class
  that sets `exit_code`. An outcome exit code is allowed only for a class of `sources`
  (`base.py:OUTCOME_EXIT_CODES`).
- New addon error: `addons.py`, deriving from the base whose exit code fits; re-export it from `jccs_api/errors.py`
  only when addons raise it, then update the surface snapshot (`devs/docs/jccs_api.md` §4.2).

## 7. Invariants and limits

INVARIANT: every `JccsError` reaching the entry point is printed once and returns its own `exit_code`
(`sources/application.py:main`).
INVARIANT: a crash never masks findings: unexpected exceptions return exit `1`, not `0` or `84`.
INVARIANT: an exception of a check or of a language frontend never reaches `main`: it becomes a `jccs/internal-error`
or `jccs/analysis-error` diagnostic, the other checks and files still run, and the run exits `1`
(`sources/engine/runner.py`, `engine.md` §3.5).
LIMIT:     `HistoryStoreError` subclasses `JccsError`, not `ProjectEnvironmentError`: `except ProjectEnvironmentError`
does not catch it. `jccs history` lets it reach `main` (exit `4`); `check` turns it into a warning
(`sources/subcommands/check/handler.py:_record_history`).
LIMIT:     the CLI parser converts `ValueConversionError` itself; raised elsewhere, it would be reported as an internal
error.
LIMIT:     plan 01 limits `errors` to the standard library; the package depends on `jarbin_toolkit_error`,
`sources/enums.py` and (`control.py`) `sources/analysis/tokens.py`.
LIMIT:     the control-flow exceptions of `control.py` do not derive from `JccsError`; one that escaped its
catcher would be reported as an internal error (exit `1`).
INVARIANT: an error class defined outside `sources` cannot use exit code `0`, `10`, `84` or `130`
(`JccsError.__init_subclass__`, `JT_API_JCCS_Addon:JT_addon_error_definitions`).
LIMIT:     `code` and `advice` are read by nothing yet: `jccs explain` does not resolve error codes of addons.
INVARIANT: a closed stdout or a full device ends with exit `4` and one message, and a closed stderr never changes the
exit code (`sources/application.py:main`, `JT_APPLICATION_JCCS_Hardening:JT_hardening_output_streams`).
LIMIT:     `main` matches `OUTPUT_ERRNOS` on any `OSError` that reaches it, so an `EIO` or `EBADF` raised by a read
that no handler caught is also reported as `cannot write the output` (exit `4`).
