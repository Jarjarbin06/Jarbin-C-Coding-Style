# selftest

Code:    sources/selftest/
Plans:   devs/plans/11-testing-and-quality-assurance.md
Checked: 2026-12-10

The self-test shipped with the program: the tests `jccs test` runs in every installation, including releases that
do not contain `tests/`.

## 1. Responsibility

`sources/selftest/` proves that an installed JCCS works: its environment, every rule example, and a few golden runs
of the whole pipeline (plan 11 §8). It is not a development suite: `tests/` (JarTest) stays the source of truth for
the repository (see `devs/docs/tests.md`).

- It MUST NOT depend on `tests/` or on `jarbin-toolkit-jartest` (a development dependency absent from releases).
- It MUST stay fast: the whole self-test is meant to run in seconds.
- Tests are plain functions: they raise `AssertionError` to fail; any other exception is a test error.
- Files are written only in temporary directories.

## 2. Files

| File       | Holds                                                                           |
|------------|---------------------------------------------------------------------------------|
| `cases.py` | `selftest_cases`, `GOLDEN_CASES`, the golden test functions, the sample project |

## 3. Cases

`cases.py:selftest_cases(services)` returns `(id, function)` pairs in a fixed order; IDs are relative to the
`selftest/` suite.

| ID prefix                      | Built from                                                                                                 | Passes when                                                                 |
|--------------------------------|------------------------------------------------------------------------------------------------------------|-----------------------------------------------------------------------------|
| `environment/<check>`          | `_environment_case`, one per check of `info --check-env` (Python, each runtime dependency, built-in rules) | The check status is not `fail` (warnings pass)                              |
| `rules/<rule-id>/<example-id>` | `_example_case`, one per `[example:*]` of every built-in rule                                              | `sources/engine/examples.py:run_example` reports no problem, fixes included |
| `golden/<name>`                | `GOLDEN_CASES`                                                                                             | See section 4                                                               |

The environment checks are computed once per run and cached (`_environment`, `functools.cache`).

## 4. Golden cases

| Name              | Checks                                                                                                                            |
|-------------------|-----------------------------------------------------------------------------------------------------------------------------------|
| `lexer_lossless`  | `LEXER_SAMPLE` (CRLF, directives, splices, strings, comments) is rebuilt byte for byte from its tokens and parses to one function |
| `config_template` | The `.jccs.ini` template (`sources/configs/project.py:render_config_template`) loads without error                                |
| `project_run`     | `SAMPLE_PROJECT` checked from disk gives exactly `SAMPLE_EXPECTED` and exit code `84`                                             |
| `report_formats`  | The sample report renders in JSON (valid against `report.schema.json`), JUnit, SARIF, HTML and GitHub                             |
| `fix_roundtrip`   | Fixing the sample reaches a fixpoint without rejected fixes, and fixing again changes nothing                                     |

`_sample_root` writes `SAMPLE_PROJECT` with a `.git` marker into a temporary directory; `_sample_report` runs
`sources/engine/api.py:check_project` on it with `create_project_directory=False`.

## 5. Data flow

```text
jccs test
  -> subcommands.test.handler._cases
       -> selftest.cases.selftest_cases(services)            (id, function) pairs
       -> subcommands.test.runner.plain_call(function)       TestCase(id="selftest/<id>", suite="selftest")
  -> subcommands.test.runner.run_cases                       captured output, --timeout budget, on_result progress
  -> subcommands.test.render                                 text / json / junit
```

`--filter selftest/...` skips loading the JarTest suite entirely (`subcommands/test/handler.py:_targets_only`).

## 6. Extension points

| Change                | Where                                                                                    |
|-----------------------|------------------------------------------------------------------------------------------|
| New golden test       | A function in `cases.py` and an entry in `GOLDEN_CASES`                                  |
| New environment check | `sources/setup/info.py:environment_checks`; add its name to the list in `selftest_cases` |
| New rule example      | An `[example:*]` section in the rule `.ini`: picked up automatically                     |

A change of the rule set or of the report format can change `SAMPLE_EXPECTED` or the golden results: update them in
the same change.

## 7. Invariants and limits

INVARIANT: every `[example:*]` of every built-in rule is a self-test case, so a release cannot ship a rule whose
examples fail.
INVARIANT: the JSON report produced by the pipeline validates against the shipped schema
(`sources/utils/schema.py:schema_errors`).
LIMIT:     `cases.py` imports `environment_checks` and `REPORT_SCHEMA_FILE` from `sources/subcommands/info/handler.py`,
which re-exports them from `sources/setup/info.py` and `sources/constants.py`, so the self-test depends on a
subcommand module.
LIMIT:     environment check names are listed by hand in `selftest_cases` (`python`, `RUNTIME_DEPENDENCIES`,
`builtin_rules`); a new check of `environment_checks` is not tested until it is added there.
LIMIT:     when the built-in rules fail to load, the `rules/...` cases are omitted and only
`environment/builtin_rules` fails.
LIMIT:     `project_run` pins exact findings: a rule change that adds or moves a finding on the sample changes
`SAMPLE_EXPECTED`.
