# Write an addon

[Documentation](../README.md) › [Addon authors](README.md) › Write an addon

Build an addon step by step from the sample addon of the repository: copy and rename it, replace its parts, run it
without installing it, test it, then package and release it. Each step names the page that describes the part in
full.

## Contents

- [Before you start](#before-you-start)
- [Copy the sample addon](#copy-the-sample-addon)
- [Name the distribution](#name-the-distribution)
- [Write the manifest](#write-the-manifest)
- [Declare the language](#declare-the-language)
- [Write the frontend](#write-the-frontend)
- [Write the rules](#write-the-rules)
- [Write primitives and fixers](#write-primitives-and-fixers)
- [Add presets](#add-presets)
- [Declare settings](#declare-settings)
- [Define errors](#define-errors)
- [Ship self-test cases](#ship-self-test-cases)
- [Run it without installing it](#run-it-without-installing-it)
- [Check a project with it](#check-a-project-with-it)
- [Test the addon](#test-the-addon)
- [Publish the rule pages](#publish-the-rule-pages)
- [Package the addon](#package-the-addon)
- [Release the addon](#release-the-addon)
- [See also](#see-also)

## Before you start

- **JCCS** 3.0.0 or later runs from a git checkout: see [Installation](../getting-started/installation.md). The
  checkout holds the sample addon, `addons/jccs-sample/`, and its environment provides `jccs_api` and
  **jarbin-toolkit-jartest**, the test library of the addon suite.
- You know **Python** 3.12 and the [rule file format](../reference/rule-file-format.md) of **JCCS**.
- You picked a name for the addon: lowercase letters and digits, words joined by `-` (`demo`, `my-style`). The
  names `jccs`, `project`, `none`, `all`, `any`, `other`, `language`, `c`, `h` and `make` are reserved.

The steps below use the name `demo`. The outputs are those of the sample addon, whose name is `sample`.

## Copy the sample addon

1. Copy the folder of the sample addon, out of the **JCCS** checkout:

   ```bash
   cp -r /home/user/tools/Jarbin-C-Coding-Style/addons/jccs-sample jccs-demo
   cd jccs-demo
   ```

2. Rename the package and the default ruleset, then every `sample` in the files:

   ```bash
   mv jccs_sample jccs_demo
   mv jccs_demo/rulesets/sample jccs_demo/rulesets/demo
   grep -rl sample . | xargs sed -i 's/sample/demo/g'
   ```

3. Rename by hand what the command leaves: the class names (`SampleFrontend`, `SampleSettingsError`), the rule
   codes and code prefixes (`SMP-`, `SMS-`), the titles of the rulesets, the `description` of `pyproject.toml`, the
   README and the CHANGELOG. This command lists what is left:

   ```bash
   grep -rn 'Sample\|SMP-\|SMS-' --include='*.py' --include='*.ini' --include='*.toml' .
   ```

The copy is a working addon named `demo`. Run `jccs addons --check demo` on it now (see
[Run it without installing it](#run-it-without-installing-it)), then replace its parts one by one.

> [!IMPORTANT]
> The sample declares the classifier `Private :: Do Not Upload`, which makes PyPI refuse it. Remove it from
> `pyproject.toml` before you publish.

## Name the distribution

`pyproject.toml` ties the three names of an addon together: the distribution `jccs-<name>`, the entry point
`<name>` in the group `jccs.addons`, and the `name` of the manifest. **JCCS** refuses an addon where they differ.
The `pyproject.toml` of the sample, without its `description`, `readme`, `license`, `classifiers` and sdist lines:

```toml
[project]
name = "jccs-sample"
version = "0.1.0"
requires-python = ">=3.12"
dependencies = [
    "jarbin-c-coding-style>=3.0,<4",
]

[project.optional-dependencies]
dev = [
    "jarbin-toolkit-jartest==0.3.0.3",
]

[project.entry-points."jccs.addons"]
sample = "jccs_sample.addon:ADDON"

[build-system]
requires = ["hatchling>=1.27"]
build-backend = "hatchling.build"

[tool.hatch.build.targets.wheel]
packages = ["jccs_sample"]
```

- The entry point value names the module attribute that holds the manifest: `<package>.addon:ADDON` by convention.
- The import package name is free; `jccs_<name>` is the convention.
- The rule files and presets are package data: they ship inside the package folder, next to the manifest module.
- The `dev` extra pulls the test library of the addon suite: see [Test an addon](testing.md).

## Write the manifest

The manifest is an `Addon` object in a module that stays cheap to import: the heavy parts are lazy references,
`ref("module:attribute")`, imported only when a command needs them. The manifest of the sample addon:

```python
from jccs_api import Addon, ConfigKey, Language, ref
from jccs_sample.constants import DEFAULT_MAX_STATEMENTS, MAX_STATEMENTS_KEY


# The manifest.
ADDON: Addon = Addon(
    name="sample",
    api=1,
    title="Sample",
    summary="Sample language (*.smp): the template of JCCS addons.",
    homepage="https://github.com/Jarjarbin06/Jarbin-C-Coding-Style/tree/main/addons/jccs-sample",
    issues="https://github.com/Jarjarbin06/Jarbin-C-Coding-Style/issues",
    docs_url="https://github.com/Jarjarbin06/Jarbin-C-Coding-Style/blob/main/addons/jccs-sample/README.md#{category}",
    languages=(
        Language(
            name="sample",
            kinds={"source": ("*.smp",)},
            frontend=ref("jccs_sample.frontend:SampleFrontend"),
            comment_syntax=("#",),
        ),
    ),
    primitives=ref("jccs_sample.primitives:PRIMITIVES"),
    fixers=ref("jccs_sample.fixers:FIXERS"),
    rulesets="rulesets",
    presets="presets",
    config=(
        ConfigKey(MAX_STATEMENTS_KEY, "int", default=DEFAULT_MAX_STATEMENTS, minimum=1, description="Most statements in one sample file."),
    ),
    validate_settings=ref("jccs_sample.settings:validate_settings"),
    errors=ref("jccs_sample.errors"),
    selftest=ref("jccs_sample.selftest:cases"),
)
```

- The constants that several modules share (`MAX_STATEMENTS_KEY`, `DEFAULT_MAX_STATEMENTS`, `KEYWORD_KIND`) live in
  `jccs_sample/constants.py`, a module that imports nothing from the addon, so the manifest stays cheap to import.
- `api=1` is the major version of `jccs_api` the addon is written for. Write `api=(1, <revision>)` when the addon
  needs names added later in the 3.x series.
- `issues` is printed with every internal error of the addon, so that users report crashes to you.
- Each object validates its fields when it is created: a plain `import` of the manifest raises
  `AddonLoadError` on a mistake.

Every field, its type, its default and its validation message: [Manifest](manifest.md).

## Declare the language

A `Language` of the manifest claims files by name. Each entry of `kinds` maps a file kind to patterns: an exact file
name or a glob. The sample language has one kind, `source`, for `*.smp` files; its qualified name is `sample:source`.

- A file claimed by no language is `other`: it stays in the project, but no language checks it.
- The first kind is the one `[files] *.x = <language>` gives; `shebangs` claim scripts without an extension.
- An exact name (`SConstruct`) wins over a glob, and a glob wins over a shebang word.
- Between two kinds of your language, the most specific glob wins: `*.d.ts` beats `*.ts` (**JCCS** 3.4.0 or later).

A language with two kinds, a shebang word and a project file:

```python
Language(
    name="demo",
    kinds={"source": ("*.dm",), "build": ("Demofile",)},
    frontend=ref("jccs_demo.frontend:DemoFrontend"),
    shebangs=("demo",),
    comment_syntax=("#",),
    project_files=("demo.toml",),
)
```

`jccs addons --show <name>` prints the kinds with their patterns. An addon that only brings rulesets for C or
Makefiles declares no language.

## Write the frontend

The frontend analyses one file of the language and returns a unit: the file, a lossless token stream and an optional
syntax tree. The sample frontend tokenizes and declares the layers it produces:

```python
class SampleFrontend(LanguageFrontend):
    name = "sample"
    version = "1"
    layers = frozenset({Layer.REPOSITORY, Layer.TEXT, Layer.TOKENS})
    vocabulary = Vocabulary(token_kinds=TOKEN_KINDS, trivia_kinds=TRIVIA_KINDS, contexts=frozenset({"comment", "string"}), aliases=TOKEN_ALIASES)

    def analyse(self, source: SourceFile, hints: Mapping[str, Any]) -> SampleUnit:
        return SampleUnit(source, tokenize(source.text))

    def verifier(self) -> Verifier | None:
        return SampleVerifier()
```

- `analyse` never raises: broken input gives a unit anyway.
- `version` is part of every cache key. Increase it whenever the output of the frontend changes.
- Without a `verifier`, **JCCS** never applies a fix to the files of the language.

The hooks, the unit, the vocabulary and the verifier: [Frontend](frontend.md).

## Write the rules

The rules of an addon are rule files in the [rule file format](../reference/rule-file-format.md), schema 5, grouped
in rulesets under the `rulesets` folder of the manifest. Schema 5 files need **JCCS** 3.4 or later: an addon that
supports an older **JCCS** keeps schema 4 in the rules that do not use `where.field.<name>` or `where.min_lines`.

```text
jccs_sample/rulesets/
├── sample/
│   ├── ruleset.ini
│   ├── layout/line_length.ini
│   ├── naming/file_names.ini
│   ├── style/keyword_case.ini
│   └── style/no_semicolon.ini
└── strict/
    ├── ruleset.ini
    └── layout/statement_count.ini
```

Each folder is a ruleset with a `ruleset.ini`; one ruleset per language is the default:

```ini
[ruleset]
name = sample
language = sample
title = Sample style
summary = The style of the sample language: lower-case keywords and lines of 40 columns at most.
code_prefix = SMP-
default = true
silent =

[standard]
name = Sample style guide
version = 1
url =
```

A rule names the primitives and fixers of the addon with the addon prefix, `kind = <addon>:<primitive>` and
`fix.kind = <addon>:<fixer>`. Built-in primitives such as `line_metric` keep their bare name:

```ini
[check:case]
kind = sample:keyword_case
message = {code}: keyword '{name}' must be written '{expected}'
fix = safe
fix.kind = sample:lowercase_keyword
```

- `applies_to` names kinds of the language of the rule: `sample` or `sample:*` for every kind, `sample:source` for
  one.
- Every rule has `[example:<id>]` sections. Good examples report nothing, bad examples report exactly their
  `expect` lines: they are the first tests of the addon, run by `jccs addons --test`.
- Rule IDs are qualified with the addon name, `sample:sample/style/keyword_case`; codes are not (`SMP-S1`).

## Write primitives and fixers

A primitive is the code behind `kind =`; a fixer, the code behind `fix.kind =`. The manifest references a sequence
of instances of each:

```python
# Every primitive of the addon (the manifest `primitives` reference).
PRIMITIVES: tuple[Primitive, ...] = (KeywordCase(), StatementCount())

# Every fixer of the addon (the manifest `fixers` reference).
FIXERS: tuple[Fixer, ...] = (LowercaseKeyword(),)
```

Kinds are bare, snake_case names (`keyword_case`): **JCCS** adds the addon prefix. A primitive yields findings and
reads the project through `project_view(run)`; a fixer returns edits and never writes a file.

How to write both: [Primitives and fixers](primitives-and-fixers.md).

## Add presets

A preset is a project configuration that `jccs init --preset <addon>:<preset>` writes. The presets of an addon are
the `<preset>.ini` files of the `presets` folder of the manifest, in the [preset format](../reference/preset-format.md).
The `strict` preset of the sample selects the `strict` ruleset and sets a key of the addon:

```ini
[preset]
name = strict
description = Short sample files: the strict set, at most 10 statements per file; any finding fails the run.
schema = 2

# Ruleset of the sample files: the strict variant.
[rulesets]
sample = strict

[jccs]
# Findings of severity minor and above fail the run.
fail_on = minor
# No failing finding is tolerated.
max_errors = 0

# Statements allowed in one sample file.
[addon:sample]
max_statements = 10
```

`jccs init --list-presets` lists them after the presets of **JCCS**, one block per addon:

```text
...
Addon sample
  sample:relaxed     addon:sample      The sample style with room to grow: only major and fatal findings fail the run.
  sample:strict      addon:sample      Short sample files: the strict set, at most 10 statements per file; any finding fails the run.
...
```

Writing one enables the addon in `[addons] enable`. See [Use a preset of an addon](../guides/init.md#use-a-preset-of-an-addon).

## Declare settings

A setting is a key of the `[addon:<name>]` section of `.JCCS/jccs.ini`, declared by a `ConfigKey` of the manifest.
**JCCS** checks the value with the declared type and limits, refuses unknown keys, and hands the typed values to the
primitives:

```python
view: Any = project_view(run)
limit: int = statement_limit(view.settings(ADDON.name))
```

`view.settings(<name>)` is empty when the project has no section: read the default of the key yourself. Use a
setting, rather than a rule argument, for a value that several rules of the addon share.

A value outside the limits of the key, or an unknown key, stops `jccs check` with exit code `3`:

```text
jccs: error: /home/user/project/.JCCS/jccs.ini:9: Invalid value '0' for 'max_statements' in [addon:sample]: must be >= 1.
```

```text
jccs: error: /home/user/project/.JCCS/jccs.ini:9: Unknown key 'max_statement' in [addon:sample].
hint: Did you mean 'max_statements'?
```

A rule that the type and limits cannot express goes in the `validate_settings` function of the manifest. **JCCS**
calls it with the typed values when the configuration loads, so a bad value stops the run with exit code `3` before
any rule runs. The sample addon refuses a `max_statements` that is not a whole number of 1 or more (the `minimum=1`
of its key already refuses `0`; the function shows the contract):

```python
def validate_settings(values: Mapping[str, Any]) -> None:
    value: Any = values.get(MAX_STATEMENTS_KEY, DEFAULT_MAX_STATEMENTS)
    if isinstance(value, bool) or not isinstance(value, int) or value < 1:
        raise SampleSettingsError(f"[addon:{ADDON.name}] {MAX_STATEMENTS_KEY} = {value!r} is not a whole number of 1 or more.", SampleSettingsError.advice,
                                  key=MAX_STATEMENTS_KEY)
```

See [Validate the settings](manifest.md#validate-the-settings) for the contract.

## Define errors

An addon error inherits from a class of `jccs_api.errors`, so **JCCS** reports it like its own. A `code` of the form
`<addon>:<id>` and an `advice` make it explainable:

```python
from jccs_api.errors import ConfigError


class SampleSettingsError(ConfigError):
    """
        The `[addon:sample]` section of `jccs.ini` holds a value the sample primitives cannot use.
        (ConfigError)
    """

    code = "sample:E0001"
    advice = "Set max_statements in [addon:sample] to a whole number of 1 or more."
```

The manifest field `errors=ref("jccs_sample.errors")` names the module, and `jccs explain` reads the code:

```bash
jccs explain sample:E0001
```

The first line of the docstring is the title, `advice` the fix, and `issues` of the manifest the link:

```text
sample:E0001  The `[addon:sample]` section of `jccs.ini` holds a value the sample primitives cannot use
Detection: internal

Why
  The `[addon:sample]` section of `jccs.ini` holds a value the sample primitives cannot use.

Fix
  Set max_statements in [addon:sample] to a whole number of 1 or more.

See https://github.com/Jarjarbin06/Jarbin-C-Coding-Style/issues
```

| Base class                | Exit code | For                                        |
|---------------------------|----------:|--------------------------------------------|
| `ConfigError`             | `3`       | A configuration value the addon cannot use |
| `UsageError`              | `2`       | A bad command line                         |
| `ProjectEnvironmentError` | `4`       | A project that cannot be read              |
| `AddonError`              | `4`       | Any other error of the addon               |

An error class that sets the exit code of an outcome (`0`, `10`, `84`, `130`) is refused when it is created:

```text
Error class '__main__.BadError' uses exit code 84 (FINDINGS), which belongs to an outcome; use CONFIG, USAGE, ENVIRONMENT or INTERNAL.
```

## Ship self-test cases

The `tests/` folder of the addon is not installed with it. To check an installed addon, `jccs addons --test` runs the
cases that the `selftest` function of the manifest returns:

```python
def cases() -> tuple[SelfTestCase, ...]:
    return (
        SelfTestCase("tokens-lossless", "The tokenizer keeps every character of a file.", _tokens_lossless),
        SelfTestCase("settings-error", "An invalid max_statements raises sample:E0001.", _settings_error),
    )
```

A case passes when its function returns, and fails on `AssertionError`. See
[Ship self-test cases](testing.md#ship-self-test-cases).

## Run it without installing it

`JCCS_ADDON_PATH` lists source folders of addons, separated by `:`. **JCCS** reads their `pyproject.toml` and loads
them as if they were installed, with the source `path`:

```bash
export JCCS_ADDON_PATH=/home/user/tools/Jarbin-C-Coding-Style/addons/jccs-sample
jccs addons
```

The output looks like this, with the official addons `cpp`, `python` and `typescript` installed:

```text
Addons (jccs.addons entry points):
  cpp         1.2.2  installed  api 1.2  available  C++ Core Guidelines and Google C++ Style Guide checks for C++ sources.
  python      1.4.0  installed  api 1.2  available  PEP 8, Google and PEP 257 style checks for Python sources.
  sample      0.1.0  path       api 1    available  Sample language (*.smp): the template of JCCS addons.
  typescript  1.1.1  installed  api 1.2  available  Google TypeScript Style Guide and TypeScript team guidance checks for TypeScript sources.
Vanilla languages: c, make.
Enable an addon in .JCCS/jccs.ini: [addons] enable = cpp
```

`jccs addons --show <name>` prints what the manifest declares: languages and their project files, settings and their
`validate_settings` function, rulesets. It imports the manifest only, so the lazy parts are `unchecked`:

```bash
jccs addons --show sample
```

```text
sample 0.1.0: Sample
Sample language (*.smp): the template of JCCS addons.

  distribution  jccs-sample
  source        path
  location      /home/user/tools/Jarbin-C-Coding-Style/addons/jccs-sample
  api           1
  state         available
...
  languages     sample
                sample:source  *.smp
  project_files -
  config        [addon:sample]
                max_statements (int, default 20, minimum 1): Most statements in one sample file.
  validation    validate_settings, unchecked (run jccs addons --check)
  rulesets      sample, strict
  presets       relaxed.ini, strict.ini
  rules         5
  primitives    unchecked (run jccs addons --check)
  fixers        unchecked (run jccs addons --check)
  errors        unchecked (run jccs addons --check)
  selftest      unchecked (run jccs addons --check)
...
```

`jccs addons --check <name>` loads every part: references, frontends, primitives, fixers, rulesets and presets. It
exits with `3` when one is broken:

```bash
jccs addons --check sample
```

```text
Checking addons (jccs.addons entry points):
  sample  0.1.0  ok
1 addon checked: 1 ok, 0 broken.
```

> [!WARNING]
> `JCCS_ADDON_PATH` wins over an installed addon of the same name, and `jccs doctor` warns while it is set. Unset it
> when you are done.

## Check a project with it

1. In a scratch project, enable the addon in `.JCCS/jccs.ini`:

   ```ini
   [jccs]
   version = 3

   [addons]
   enable = sample
   ```

2. Add a file of the language. Here `hello.smp` has two keywords in upper case and a long line:

   ```text
   # Greets the world.
   LET name = "world"
   Print name
   print "a line that is far too long for the sample style"
   ```

3. Check the project:

   ```bash
   jccs check
   ```

   The rules of the default ruleset of the language run. The hidden diagnostic is the `info` review question of
   `SMP-N1` on the file name; `--min-severity info` shows it:

   ```text
   Addons: sample 0.1.0

   hello.smp:2:1: minor [SMP-S1] keyword 'LET' must be written 'let'
   hello.smp:3:1: minor [SMP-S1] keyword 'Print' must be written 'print'
   hello.smp:4:41: minor [SMP-L1] line is 56 columns long (max 40)

   Findings by rule:
     SMP-S1     2  Keyword case
     SMP-L1     1  Line length

   Files analysed: 1  |  Findings: 3 (0 fatal, 0 major, 3 minor, 0 info)  |  To review: 0  |  Hidden: 1 below minor
   Result: FAILED (3 finding(s) >= minor exceeded max_errors 0)
   ```

4. Apply the safe fixes. The addon fixer rewrites the keywords, and the verifier of the frontend accepts the result:

   ```bash
   jccs check --fix
   ```

   ```text
   Addons: sample 0.1.0

   hello.smp:4:41: minor [SMP-L1] line is 56 columns long (max 40)

   Findings by rule:
     SMP-L1     1  Line length

   Files analysed: 1  |  Findings: 1 (0 fatal, 0 major, 1 minor, 0 info)  |  To review: 0  |  Hidden: 1 below minor
   Fixed: 2 fix(es) in 1 file(s)
   Result: FAILED (1 finding(s) >= minor exceeded max_errors 0)
   ```

`jccs explain SMP-S1`, `jccs rule --list` and `jccs rule --list-rulesets` show the rules of the addon like built-in
ones. To try the `strict` ruleset, set `sample = strict` in `[rulesets]`, or start from the preset:

```bash
jccs init --preset sample:strict
```

## Test the addon

Two test runs cover an addon:

- **The suite of the addon:** a JarTest suite in its `tests/` folder, built on the test kit `jccs_api.testing`. It
  checks the contract of every part and runs in-memory checks. Run it from the addon folder, in the environment of
  **JCCS**:

  ```bash
  PYTHONPATH=. uv run --project /home/user/tools/Jarbin-C-Coding-Style python -m tests
  ```

- **The checks the addon ships:** `jccs addons --test` runs the manifest check, every rule example and the
  self-test cases on the installed addon. Users run it too:

  ```bash
  jccs addons --test sample
  ```

  ```text
  [ 1/13] PASS  addons/sample/manifest  (9.8 ms)
  [ 2/13] PASS  addons/sample/rules/sample/layout/line_length/good_1  (0.4 ms)
  ...
  [13/13] PASS  addons/sample/selftest/settings-error  (0.2 ms)

  Tests: 13 passed, 0 failed, 0 errors (13 total) in 0.015 s
  ```

Every helper of the kit, failures included: [Test an addon](testing.md).

## Publish the rule pages

`jccs_api.docs.generate_rule_pages` writes the pages of every ruleset of the addon in the format of the
[rule reference](../reference/rules/README.md) of **JCCS**: one `README.md` per ruleset with its rule table, and one
page per category. Run it from the addon folder:

```bash
PYTHONPATH=. uv run --project /home/user/tools/Jarbin-C-Coding-Style python -c \
    "from pathlib import Path; from jccs_api.docs import generate_rule_pages; from jccs_sample.addon import ADDON; generate_rule_pages(ADDON, Path('docs/rules'))"
```

It writes `docs/rules/sample/README.md`, `layout.md`, `naming.md`, `style.md`, then `README.md` and `layout.md` for
`strict`, and returns the paths of every page. Links to the rest of the **JCCS** documentation point online, and
unchanged pages are not rewritten. Point `docs_url` of the manifest, or the `docs_url` key of each rule, to the
published pages.

## Package the addon

1. Check the addon once more:

   ```bash
   jccs addons --check demo
   jccs addons --test demo
   ```

2. Build the wheel and the source distribution with the build backend of `pyproject.toml`:

   ```bash
   uv build
   ```

   It writes `dist/jccs_demo-0.1.0.tar.gz` and `dist/jccs_demo-0.1.0-py3-none-any.whl`; the wheel holds the rule
   files and presets of the package.

3. Install the wheel next to **JCCS** with the command of its install method (see
   [Install an addon](../guides/addons.md#install-an-addon)), unset `JCCS_ADDON_PATH`, and run
   `jccs addons --check demo` again.

## Release the addon

An addon has its own version and its own release cycle. These versions decide whether it keeps working:

| Version                       | Owner    | Rule                                                                 |
|-------------------------------|----------|----------------------------------------------------------------------|
| `jccs_api.API_VERSION`        | **JCCS** | Major version of the API: `1` for the whole **JCCS** 3.x series      |
| `jccs_api.API_REVISION`       | **JCCS** | One more per addition to the API; `api=(1, <revision>)` requires one |
| Addon version                 | Addon    | Free, semantic versioning recommended; shown in the reports          |
| Frontend `version`            | Addon    | Part of every cache key: increase it when the analysis changes       |
| `[addons] enable` constraints | Project  | PEP 440 specifiers, checked when the addon loads                     |

- Depend on `jarbin-c-coding-style>=3.0,<4`. Within 3.x no public name of `jccs_api` is removed or narrowed, and a
  name deprecated during 3.x keeps working until the last 3.x release. API 2 comes with **JCCS** 4.0.0.
- An addon written for another API major version is `invalid`, with a message that says which side to update.
- Call `jccs_api.require(<revision>)` at the start of a module that uses a name added after the first 3.x release:
  it raises `AddonApiError` with the hint `Update JCCS.` on an older **JCCS**.
- Keep a CHANGELOG, like the sample. Increase the frontend `version` and the addon version together when the
  findings of a file can change.
- `jccs update` keeps the installed addons, and warns when an addon does not accept the new version of **JCCS**: see
  [Keep your addons](../guides/updating.md#keep-your-addons).

## See also

- [Manifest](manifest.md): every field of the manifest and its validation messages
- [Frontend](frontend.md): analyse the files of a language and verify the fixes
- [Primitives and fixers](primitives-and-fixers.md): the checks and fixes the rules use
- [Test an addon](testing.md): the test kit, the contract suite and `jccs addons --test`
- [Use addons](../guides/addons.md): what users do with the released addon
