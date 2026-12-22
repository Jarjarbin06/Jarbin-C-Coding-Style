# Test an addon

[Documentation](../README.md) › [Addon authors](README.md) › Test an addon

Test an addon with the test kit of **JCCS**, `jccs_api.testing`: check the contract of every part, run `jccs check`
on files held in memory, and ship self-test cases that users run with `jccs addons --test`. The examples come from
the suite of the sample addon, `addons/jccs-sample/tests/`.

## Contents

- [Before you start](#before-you-start)
- [Two test runs](#two-test-runs)
- [Lay out the suite](#lay-out-the-suite)
- [Check the contract](#check-the-contract)
- [Run checks in memory](#run-checks-in-memory)
- [Test the parts directly](#test-the-parts-directly)
- [Ship self-test cases](#ship-self-test-cases)
- [Test native suppression forms](#test-native-suppression-forms)
- [Run the tests](#run-the-tests)
- [See also](#see-also)

## Before you start

- The addon declares the test library in an extra, as the sample does in `pyproject.toml`:

  ```toml
  [project.optional-dependencies]
  dev = [
      "jarbin-toolkit-jartest==0.3.0.3",
  ]
  ```

- The tests run in an environment where `jccs_api` can be imported: the environment of **JCCS**, or one where
  `jarbin-c-coding-style` is installed.

## Two test runs

| Run | Where it lives | Who runs it | What it checks |
|---|---|---|---|
| The suite of the addon | `tests/`, not installed | You and your CI | Contract of every part, in-memory checks, unit tests |
| `jccs addons --test <name>` | The installed package | You, and users on their machine | Manifest, every rule example, the native suppression examples, the self-test cases |

The helpers of the kit never read the global directory of the user nor the installed addons: the addon under test
is the manifest object you give them.

## Lay out the suite

The suite of the sample is a JarTest suite with the layout of the suite of **JCCS**:

```text
tests/
├── __init__.py
├── __main__.py               Collects every group, run by python -m tests
└── JT/
    ├── helpers.py            Exit code of a group and its sub-groups
    ├── JT_CONTRACT.py        addon_contract_suite(ADDON, SAMPLES)
    ├── JT_UNITS.py           Groups of UNITS/
    ├── JT_RUNS.py            Groups of RUNS/
    ├── UNITS/                Tests of the frontend, primitives, fixers and errors
    └── RUNS/                 In-memory jccs check and jccs check --fix
```

A test function is named `JT_<what_is_checked>` and asserts with `Assertion` of **jarbin-toolkit-jartest**.

## Check the contract

`addon_contract_suite(addon, samples)` returns a JarTest group with one test per helper of the kit. The sample builds
it from its manifest and sample files of its language:

```python
from jccs_api.testing import addon_contract_suite
from jccs_sample.addon import ADDON


# Sample files of the `sample` language for the frontend contract: every token kind, an unterminated string, CRLF.
SAMPLES: Mapping[str, Mapping[str, str | bytes]] = {
    "sample": {
        "main.smp": "# Greets the world.\nlet name = \"world\"\nprint name\n",
        "loop.smp": "IF ready\r\n\tPrint 42 + x\r\nend\r\n",
        "broken.smp": b"let s = \"unterminated\n\xff@@\n",
    },
}

# Contract of the addon (jccs_api.testing): manifest, rules and their examples, primitives, fixers, frontend.
JTT_SAMPLE_CONTRACT: JarTest = addon_contract_suite(ADDON, SAMPLES)
```

The group holds the tests `manifest`, `rules`, `primitives`, `fixers` and one `frontend_<language>` per language of
`samples`. Each test calls one helper:

| Helper | Checks |
|---|---|
| `check_manifest(addon)` | API version, every lazy reference (import and type), no vanilla file kind, package-data folders, no module importing `sources`, `validate_settings` accepts the defaults, the `selftest` cases are valid |
| `check_rules(addon, rules=())` | Every rule file loads, every example passes, fixes reach a fixpoint and are idempotent |
| `check_primitives(addon, rules=())` | Declarations, bare unique kinds, known languages, the same findings on two runs of the examples |
| `check_fixers(addon, rules=())` | Bare unique kind, a description, used by a rule of the addon, idempotent on its examples |
| `check_frontend(language, samples)` | `analyse` never raises (broken copies too), lossless tokens, positions, vocabulary, determinism, facts, `link`, verifier |

Each helper returns the problems it found as sentences; an empty tuple means the contract holds, so the helpers also
fit plain `assert` statements. `rules` takes glob patterns on rule IDs or codes, to run the examples of some rules
only. With `addon=None`, the helpers check vanilla **JCCS**.

On a copy of the sample whose example `bad_1` of `SMP-S1` expects line 3 instead of line 2, `check_rules(ADDON)`
returns:

```text
('sample:sample/style/keyword_case (SMP-S1) example bad_1: missing main.smp:3:1:case', 'sample:sample/style/keyword_case (SMP-S1) example bad_1: unexpected main.smp:2:1:case')
```

On a copy whose frontend reference names a missing class, `check_manifest(ADDON)` returns:

```text
("languages.sample.frontend: The reference 'jccs_sample.frontend:SampleFrontEnd' names a missing attribute 'SampleFrontEnd'.",)
```

## Run checks in memory

`run_check(files, config, addons, languages, only=())` runs `jccs check` on files held in memory, in a temporary
project removed afterwards: no cache, no history, no global configuration, no installed addon. It returns a
`CheckResult`; its `codes` property gives `path:line:rule` of every diagnostic. The default set of the sample also
asks to review the file name (`SMP-N1`, a review item on line 1):

```python
# Qualified IDs of the rules of the addon.
KEYWORD_CASE: str = "sample:sample/style/keyword_case"
LINE_LENGTH: str = "sample:sample/layout/line_length"
FILE_NAMES: str = "sample:sample/naming/file_names"

# A sample file with two keywords in upper case and a line of 56 columns.
DIRTY: str = "# Greets the world.\nLET name = \"world\"\nPrint name\nprint \"a line that is far too long for the sample style\"\n"


def JT_check_default_set() -> None:
    result: CheckResult = run_check({"hello.smp": DIRTY}, addons=(ADDON,))
    Assertion.eq(result.codes, (f"hello.smp:1:{FILE_NAMES}", f"hello.smp:2:{KEYWORD_CASE}", f"hello.smp:3:{KEYWORD_CASE}", f"hello.smp:4:{LINE_LENGTH}"), "findings")
    Assertion.eq(result.outcome.exit_code, ExitCode.FINDINGS, "exit code")
```

| Argument    | Meaning                                                                                 |
|-------------|-----------------------------------------------------------------------------------------|
| `files`     | Content by relative path, `str` or `bytes`                                              |
| `config`    | Content of `.JCCS/jccs.ini`; `""` for the defaults                                      |
| `addons`    | Manifests to load, added to `[addons] enable`; give the addons they require too         |
| `languages` | Languages to check, written to `[jccs] languages`; `None` lets the configuration decide |
| `only`      | Selectors that replace the active rules, like `--only`                                  |

`config` selects rulesets and sets the keys of the addon, like a real project:

```python
text: str = "".join(f"print {index}\n" for index in range(1, 6))
strict: str = "[rulesets]\nsample = strict\n"
limited: CheckResult = run_check({"a.smp": text}, strict + "\n[addon:sample]\nmax_statements = 3\n", addons=(ADDON,))
Assertion.eq(limited.codes, (f"a.smp:4:{STATEMENT_COUNT}",), "limit 3")
Assertion.eq(limited.diagnostics[0].message, "SMS-L1: 5 statements in the file (max 3)", "message")
```

A diagnostic that an inline directive suppresses is not in `diagnostics`. The `suppressed` property gives these
diagnostics, and `suppressed_codes` gives `path:line:rule@form` of each, where the form is `jccs` or the tool of a
[native form](#test-native-suppression-forms). Both need **JCCS** 3.5.0 or later (`api=(1, 2)`):

```python
result: CheckResult = run_check({"hello.smp": "LET x = 1 # jccs: ignore[SMP-S1] -- old\n"}, addons=(ADDON,), only=("SMP-S1",))
Assertion.eq(result.codes, (), "nothing left")
Assertion.eq(result.suppressed_codes, (f"hello.smp:1:{KEYWORD_CASE}@jccs",), "suppressed")
```

`run_fix` takes the same arguments, applies the safe fixes with the fixers of the addon and the verifier of its
frontend, and returns a `FixResult`: the fixed `files`, the `applied` fixes, whether fixing `converged`, and the
`diagnostics` left:

```python
result: FixResult = run_fix({"hello.smp": DIRTY}, addons=(ADDON,))
Assertion.eq(result.files["hello.smp"], DIRTY.replace("LET", "let").replace("Print", "print"), "fixed text")
Assertion.eq([fix.kind for fix in result.applied], ["lowercase_keyword", "lowercase_keyword"], "applied")
Assertion.eq([diagnostic.rule_id for diagnostic in result.diagnostics], [FILE_NAMES, LINE_LENGTH], "left")
```

Add `unsafe=True` to apply the unsafe fixes too, as `jccs check --fix --unsafe-fixes` does. It needs **JCCS** 3.4.0
or later: declare `api=(1, 1)` in the manifest, or call `jccs_api.require(1)` before using it.

Both raise `ValueError` for a path that leaves the project, an addon given twice, or an argument that repeats a key
of `config`, and the errors of **JCCS** for an invalid configuration, addon or rule.

## Test the parts directly

The frontend, primitives, fixers and errors are plain **Python**: test them without **JCCS** too. The sample checks
that its tokenizer is lossless on broken input:

```python
def JT_tokens_lossless_and_tolerant() -> None:
    for text in ("", "\n\n", "\"open\nlet", "@@\x00\t\r", "print \"x\"\rend"):
        Assertion.eq("".join(token.text for token in tokenize(text)), text, f"lossless {text!r}")
```

`jccs_api.analysis.build_source_file(path, raw, kind=..., language=...)` builds the `SourceFile` that `analyse`
receives, so a test can call the frontend on any content:

```python
def JT_keyword_any_case() -> None:
    source: SourceFile = build_source_file("main.smp", b"LET x = 1\n", kind="sample:source", language="sample")
    unit: SampleUnit = SampleFrontend().analyse(source, {})
    Assertion.eq(unit.tokens[0].kind, "keyword", "LET is a keyword")
```

## Ship self-test cases

The `tests/` folder is not installed with the addon. The checks users can run on their machine are the
self-test cases: the `selftest` reference of the manifest names a function that returns `SelfTestCase`s.

```python
def cases() -> tuple[SelfTestCase, ...]:
    return (
        SelfTestCase("tokens-lossless", "The tokenizer keeps every character of a file.", _tokens_lossless),
        SelfTestCase("settings-error", "An invalid max_statements raises sample:E0001.", _settings_error),
    )
```

- **`id`:** letters, digits, `_`, `.` and `-`, unique in the addon. The test ID is `addons/<name>/selftest/<id>`.
  Another character raises `ValueError` when the case is built:
  `Invalid self-test case id 'bad id': letters, digits, '_', '.' and '-' only.`
- **`description`:** one line.
- **`run`:** a function without argument. It returns on success and raises `AssertionError` with a message on
  failure. Import the heavy modules inside it, so that listing the cases stays cheap.

`jccs addons --test <name>` runs, in this order, the manifest check, every example of every rule of the addon, the
examples of its native suppression forms, and the self-test cases. A failing test never stops the others. On a copy
of the sample with a wrong example and a wrong self-test assertion:

```bash
jccs addons --test sample
```

```text
[ 1/13] PASS  addons/sample/manifest  (8.7 ms)
[ 2/13] PASS  addons/sample/rules/sample/layout/line_length/good_1  (0.3 ms)
[ 3/13] PASS  addons/sample/rules/sample/layout/line_length/bad_1  (0.3 ms)
[ 4/13] PASS  addons/sample/rules/sample/naming/file_names/good_1  (0.3 ms)
[ 5/13] PASS  addons/sample/rules/sample/naming/file_names/bad_1  (0.3 ms)
[ 6/13] PASS  addons/sample/rules/sample/style/keyword_case/good_1  (0.2 ms)
[ 7/13] FAIL  addons/sample/rules/sample/style/keyword_case/bad_1  (1.5 ms)
[ 8/13] PASS  addons/sample/rules/sample/style/no_semicolon/good_1  (0.2 ms)
[ 9/13] PASS  addons/sample/rules/sample/style/no_semicolon/bad_1  (0.3 ms)
[10/13] PASS  addons/sample/rules/strict/layout/statement_count/good_1  (0.2 ms)
[11/13] PASS  addons/sample/rules/strict/layout/statement_count/bad_1  (0.3 ms)
[12/13] PASS  addons/sample/selftest/tokens-lossless  (0.1 ms)
[13/13] FAIL  addons/sample/selftest/settings-error  (0.1 ms)

FAIL addons/sample/rules/sample/style/keyword_case/bad_1
    missing main.smp:3:1:case; unexpected main.smp:2:1:case
FAIL addons/sample/selftest/settings-error
    unexpected code sample:E0001

Tests: 11 passed, 2 failed, 0 errors (13 total) in 0.013 s
```

The exit code is `84` when a test fails, `0` when every test passes. The flags of `jccs test` work the same way:

| Flag                                | Effect                                            |
|-------------------------------------|---------------------------------------------------|
| `--list`                            | List the test IDs without running them            |
| `--filter <pattern>`                | Run the tests whose ID matches a glob, or a group |
| `--format json`, `--format junit`   | Report format                                     |
| `--output <path>`                   | Write the report to a file                        |
| `--seed <n>`, `--timeout <seconds>` | Random order, time limit per test                 |

List the test IDs of the sample without running them:

```bash
jccs addons --test --list sample
```

```text
addons/sample/manifest
addons/sample/rules/sample/layout/line_length/good_1
addons/sample/rules/sample/layout/line_length/bad_1
...
```

Run only the self-test cases of the sample:

```bash
jccs addons --test --filter addons/sample/selftest
```

```text
[1/2] PASS  addons/sample/selftest/tokens-lossless  (0.1 ms)
[2/2] PASS  addons/sample/selftest/settings-error  (0.2 ms)

Tests: 2 passed, 0 failed, 0 errors (2 total) in 0.000 s
```

## Test native suppression forms

When your language honours the suppression comments of another tool (`NativeSuppression`, see
[Manifest reference](manifest.md#nativesuppression)), give each form example comments. Each one is a test of
`jccs addons --test`. The **C++** addon gives its `NOLINT` form two examples:

```python
NativeSuppression(CLANG_TIDY_TOOL, "NOLINT", NOLINT_PATTERN, scope=NativeScope.LINE, names=CLANG_TIDY_NAMES,
                  case_sensitive=True,
                  examples=(NativeExample("// NOLINT(google-build-using-namespace, bugprone-unknown-check)", ("CPPGOOGLE-S1",)),
                            NativeExample("// NOLINT")))
```

- **`comment`:** the comment as written in a file; a block comment keeps `/*` and `*/` and may span several lines.
- **`codes`:** the codes its names suppress, in any order; empty for a bare form or for names of the other tool only.

The test fails when no form reads the comment, when an earlier form of the language reads it first, or when the
names resolve to other codes:

```text
'# demolint: disable=bad-name' reads bad-name, so it suppresses DEMO-N1; expected DEMO-N2
```

The test IDs are `addons/<name>/native/<language>/<tool>/<n>`, numbered from 1 per tool:

```bash
jccs addons --test --filter addons/cpp/native cpp
```

```text
[1/6] PASS  addons/cpp/native/cpp/clang-tidy/1  (0.3 ms)
[2/6] PASS  addons/cpp/native/cpp/clang-tidy/2  (0.2 ms)
[3/6] PASS  addons/cpp/native/cpp/clang-tidy/3  (0.3 ms)
[4/6] PASS  addons/cpp/native/cpp/clang-tidy/4  (0.2 ms)
[5/6] PASS  addons/cpp/native/cpp/clang-tidy/5  (0.1 ms)
[6/6] PASS  addons/cpp/native/cpp/clang-tidy/6  (0.1 ms)

Tests: 6 passed, 0 failed, 0 errors (6 total) in 0.001 s
```

## Run the tests

1. From the folder of the addon, run its suite in the environment of **JCCS**. The current folder goes on the module
   path, so that the package of the addon is found:

   ```bash
   PYTHONPATH=. uv run --project /home/user/tools/Jarbin-C-Coding-Style python -m tests
   ```

   The suite exits with `0` when every test passes. One group runs alone as a module, such as
   `python -m tests.JT.JT_CONTRACT`.

2. With the addon on `JCCS_ADDON_PATH` or installed, run the checks it ships:

   ```bash
   jccs addons --check demo
   jccs addons --test demo
   ```

In a CI job, run both steps, then `jccs addons --test demo --format junit --output addon-tests.xml` to publish the
results. In the repository of **JCCS**, `make tests-addons` runs the suite of each addon of `addons/`.

## See also

- [Write an addon](writing-an-addon.md): where testing fits in the steps of an addon
- [Frontend](frontend.md#rules-every-frontend-follows): the rules `check_frontend` checks
- [`jccs addons`](../reference/cli/addons.md#--test): every flag of `--test`
- [`jccs_api.testing`](../reference/api/testing.md): the generated reference of the test kit
