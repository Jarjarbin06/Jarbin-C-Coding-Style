# errors

Code:    sources/errors/, sources/application.py
Plans:   devs/plans/01-core-architecture.md, devs/plans/02-cli-specification.md, devs/plans/13-insights.md
Checked: 2026-12-07

The exception hierarchy of JCCS and how each error becomes a message and an exit code.

## 1. Responsibility

`sources/errors/exceptions.py` defines every error JCCS raises on purpose. Each class carries its exit code.
Library code raises; only `sources/application.py:main` catches, prints and returns the exit code (plan 01, ARCH-05).

- It depends on `sources/enums.py:ExitCode` and `jarbin_toolkit_error` only.
- Code below `application.py` MUST NOT print an error or call `sys.exit`.

## 2. Files

| File            | Holds                                                           |
|-----------------|-----------------------------------------------------------------|
| `exceptions.py` | `JccsError` and its subclasses, `ValueConversionError`, helpers |

## 3. Hierarchy

```text
JException (jarbin_toolkit_error)
  JccsError                         exit 1 (INTERNAL)
    InternalError                   exit 1
      FlagDefinitionError           invalid CLI spec in sources/constants.py
    UsageError                      exit 2 (USAGE)
      UnknownFlagError, UnknownCommandError, UnexpectedArgumentError, MissingFlagValueError,
      UnexpectedFlagValueError, InvalidFlagValueError, DuplicateFlagError, ConflictingFlagsError,
      MissingRequiredFlagError, InvalidOperandError, FeatureUnavailableError, MissingCommandError,
      UnknownRuleError
    ConfigError                     exit 3 (CONFIG), optional path and line
      IniSyntaxError, RuleDefinitionError, ProjectConfigError, UnknownSelectorError
    ProjectEnvironmentError         exit 4 (ENVIRONMENT)
    HistoryStoreError               exit 4 (ENVIRONMENT), history store or global directory unusable
  JErrorValue (jarbin_toolkit_error)
    ValueConversionError            raised by CLI converters, never reaches the entry point
```

| Base                      | Exit | Raised for                                                     |
|---------------------------|------|----------------------------------------------------------------|
| `UsageError`              | `2`  | Bad command line, refused combination, unavailable feature     |
| `ConfigError`             | `3`  | Invalid `.jccs.ini`, rule `.ini`, INI syntax, unknown selector |
| `ProjectEnvironmentError` | `4`  | Filesystem, git, network, missing dependency, write failure    |
| `HistoryStoreError`       | `4`  | Unusable history store, relative `JCCS_GLOBAL_DIR`             |
| `InternalError`           | `1`  | Bugs: invalid flag specification                               |

## 4. Messages

- `JccsError(message, hint=None)`: the message is one sentence; the hint is an optional next step. `str(error)` is
  the message and the hint on separate lines; `error.hint` keeps the hint alone.
- `ConfigError` prefixes the message with `<path>:<line>: ` when known (`exceptions.py:_located`).
- Unknown names carry suggestions as the hint, "Did you mean 'x' or 'y'?" (`exceptions.py:_suggestion_hint`).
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
  message and a hint; keep the class docstring layout (`(JException -> JccsError -> <Base>)`).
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
LIMIT:     plan 01 limits `errors` to the standard library; the package depends on `jarbin_toolkit_error` and
`sources/enums.py`.
