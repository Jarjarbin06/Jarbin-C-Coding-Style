# errors

Code:    sources/errors/, sources/application.py
Plans:   devs/plans/01-core-architecture.md, devs/plans/02-cli-specification.md, devs/plans/13-insights.md
Checked: 2026-12-10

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

| File             | Holds                                                                        |
|------------------|------------------------------------------------------------------------------|
| `base.py`        | `JccsError`, `suggestion_hint` ("Did you mean ...?" hint)                    |
| `internal.py`    | `InternalError`, `FlagDefinitionError`, `CacheCodecError`                    |
| `usage.py`       | `ValueConversionError`, `UsageError` and its subclasses (§3)                 |
| `config.py`      | `ConfigError` and its subclasses, `_located` (path and line prefix)          |
| `environment.py` | `ProjectEnvironmentError`, `HistoryStoreError`, `UiUnavailableError`         |
| `control.py`     | Control flow, never shown: `ParseError`, `UnstableValueError`, `TestTimeout` |

Imports between the files:

```text
base.py <- internal.py, usage.py, config.py, environment.py
control.py -> sources/analysis/tokens.py   (independent of base.py)
```

Control-flow exceptions, each raised and caught in one place:

| Class                | Raised by                                         | Caught by                                     |
|----------------------|---------------------------------------------------|-----------------------------------------------|
| `ParseError`         | `sources/analysis/parser.py:Parser`               | `Parser`, which turns the region into `ERROR` |
| `UnstableValueError` | `sources/engine/incremental.py:_stable`           | `sources/engine/incremental.py:PlanSigner`    |
| `TestTimeout`        | `sources/subcommands/test/runner.py:_time_budget` | `sources/subcommands/test/runner.py:run_case` |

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
    ProjectEnvironmentError         exit 4 (ENVIRONMENT)
    HistoryStoreError               exit 4 (ENVIRONMENT), history store, snapshot or global directory unusable
    UiUnavailableError              exit 4 (ENVIRONMENT), jccs ui without a working Textual
  JErrorValue (jarbin_toolkit_error)
    ValueConversionError            raised by CLI converters, never reaches the entry point

Exception
  ParseError, UnstableValueError    control flow (control.py)
BaseException
  TestTimeout                       control flow (control.py), passes through `except Exception`
```

| Base                      | Exit | Raised for                                                                                             |
|---------------------------|------|--------------------------------------------------------------------------------------------------------|
| `UsageError`              | `2`  | Bad command line, refused combination, unavailable feature                                             |
| `ConfigError`             | `3`  | Invalid `.jccs.ini`, rule `.ini`, INI syntax, unknown selector, invalid preset of `jccs init`          |
| `ProjectEnvironmentError` | `4`  | Filesystem, git, network, missing dependency, write failure                                            |
| `HistoryStoreError`       | `4`  | Unusable store or snapshot, relative `JCCS_GLOBAL_DIR`; `stats`, `score` with no snapshot or no global |
| `UiUnavailableError`      | `4`  | `jccs ui` without Textual, or Textual fails to import (hint: the install command of the `[ui]` extra)  |
|                           |      | directory                                                                                              |
| `InternalError`           | `1`  | Bugs: invalid flag specification, unencodable diagnostic                                               |

## 4. Messages

- `JccsError(message, hint=None)`: the message is one sentence; the hint is an optional next step. `str(error)` is
  the message and the hint on separate lines; `error.hint` keeps the hint alone.
- `ConfigError` prefixes the message with `<path>:<line>: ` when known (`config.py:_located`).
- `base.py:error_message(error)` returns the message without its hint. Code MUST use it rather than `error.args[0]`:
  some subclasses pass other constructor arguments (`UnknownSelectorError(selector, ...)`), which `args` keeps.
  `sources/application.py:_error_parts`, `sources/configs/preset.py` and `sources/setup/project_init.py` call
  it; `sources/configs/preset.py:bare_message` also strips the `<path>:<line>: ` prefix before re-locating a message.
- Unknown names carry suggestions as the hint, "Did you mean 'x' or 'y'?" (`base.py:suggestion_hint`).
- `UnknownPresetError(preset, suggestions, is_path)`: `Unknown preset '<name>'.` with close names, else the hint
  `List the presets with: jccs init --list-presets`; for a path, `No preset file at '<path>'.` (exit `2`).
- `PresetError` (exit `3`) is raised by `sources/configs/preset.py` and `sources/setup/project_init.py`; a
  `ConfigError` of the `.jccs.ini` loader, or a binding error of `build_plan`, is re-raised as `PresetError` with the
  preset path (and the same line when known).
- `ValueConversionError(reason, raw)` is turned into `InvalidFlagValueError` by the parser, which adds the flag.

## 5. Reporting

```text
raise SomeError(...) -> ... -> application.py:main
  except JccsError          -> application.py:report_error   "jccs: error: <message>" + "hint: <hint>" on stderr
                            -> return error.exit_code
  except KeyboardInterrupt  -> "jccs: interrupted", exit 130
  except Exception          -> "jccs: internal error: <type>: <message>", exit 1
                               traceback printed when JCCS_DEBUG is set
```

`application.py:run` is the only call to `sys.exit`.

## 6. Extension points

- New error: subclass the base whose exit code fits (`UsageError`, `ConfigError`, `ProjectEnvironmentError`), with a
  message and a hint, in the file of that base (§2); keep the class docstring layout
  (`(JException -> JccsError -> <Base>)`).
- New control-flow exception (never reaches the user): `control.py`, deriving from `Exception` (or `BaseException`
  when user code catching `Exception` MUST let it through, like `TestTimeout`).
- New exit code: a member of `sources/enums.py:ExitCode` (values are tested by `JT_JCCS_Enums`), then a base class
  that sets `exit_code`.

## 7. Invariants and limits

INVARIANT: every `JccsError` reaching the entry point is printed once and returns its own `exit_code`
(`sources/application.py:main`).
INVARIANT: a crash never masks findings: unexpected exceptions return exit `1`, not `0` or `84`.
LIMIT:     `HistoryStoreError` subclasses `JccsError`, not `ProjectEnvironmentError`: `except ProjectEnvironmentError`
does not catch it. `jccs history` lets it reach `main` (exit `4`); `check` turns it into a warning
(`sources/subcommands/check/handler.py:_record_history`).
LIMIT:     the CLI parser converts `ValueConversionError` itself; raised elsewhere, it would be reported as an internal
error.
LIMIT:     plan 01 limits `errors` to the standard library; the package depends on `jarbin_toolkit_error`,
`sources/enums.py` and (`control.py`) `sources/analysis/tokens.py`.
LIMIT:     the control-flow exceptions of `control.py` do not derive from `JccsError`; one that escaped its
catcher would be reported as an internal error (exit `1`).
