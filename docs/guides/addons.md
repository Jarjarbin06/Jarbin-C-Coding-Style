# Use addons

[Documentation](../README.md) › Guides › Addons

Install an addon, enable it in a project, set its options and turn it off when you need to. Since 3.0.0, addons let
**JCCS** check more than C and Makefiles: an addon brings its own languages, rulesets, rules and fixers.

## Contents

- [Before you start](#before-you-start)
- [Official addons](#official-addons)
- [Install an addon](#install-an-addon)
- [Enable an addon in a project](#enable-an-addon-in-a-project)
- [Require a version](#require-a-version)
- [Set the options of an addon](#set-the-options-of-an-addon)
- [Choose the checked languages](#choose-the-checked-languages)
- [Inspect the installed addons](#inspect-the-installed-addons)
- [Test an installed addon](#test-an-installed-addon)
- [Start from a preset of an addon](#start-from-a-preset-of-an-addon)
- [Turn addons off](#turn-addons-off)
- [Develop an addon without installing it](#develop-an-addon-without-installing-it)
- [Exit codes](#exit-codes)
- [See also](#see-also)

## Before you start

- **JCCS** 3.0.0 or later is installed: see [Installation](../getting-started/installation.md).
- You know the name of the addon. An addon named `<name>` is the **Python** distribution `jccs-<name>`: the addon
  `python` is installed as `jccs-python`.
- The project has a `.JCCS/jccs.ini`: `jccs init` or a first `jccs check` writes it.

Out of the box, **JCCS** checks the vanilla languages `c` and `make` only. Installing an addon changes nothing until a
project enables it: an addon that is installed but not enabled is never imported by `jccs check`.

## Official addons

The **JCCS** repository holds the official addons, each in its own `addons/jccs-<name>/` folder, with its own
version and README:

| Addon        | Distribution      | Languages    | Rulesets                                                                 | Presets                                                           |
|--------------|-------------------|--------------|--------------------------------------------------------------------------|-------------------------------------------------------------------|
| `cpp`        | `jccs-cpp`        | `cpp`        | `core` (C++ Core Guidelines, default), `google` (Google C++)             | `cpp:core`, `cpp:google`                                          |
| `python`     | `jccs-python`     | `python`     | `pep8` (PEP 8, default), `google` (Google Python), `pep257`              | `python:pep8`, `python:google`, `python:pep257`, `python:relaxed` |
| `typescript` | `jccs-typescript` | `typescript` | `google` (Google TypeScript, default), `core` (TypeScript team guidance) | `typescript:google`, `typescript:core`                            |

- **`cpp`:** C++ sources and headers, with a pure-**Python** frontend. Read the
  [jccs-cpp README](../../addons/jccs-cpp/README.md) for its rulesets, presets and settings.
- **`python`:** **Python** sources and stubs, on the standard `tokenize` and `ast` modules. Read the
  [jccs-python README](../../addons/jccs-python/README.md) for its rulesets, presets and settings.
- **`typescript`:** **TypeScript** sources, declaration files and TSX, with a pure-**Python** frontend: no
  **Node.js**, no `tsc`. Install it with `pipx inject jarbin-c-coding-style jccs-typescript` (other install methods
  below). Read the [jccs-typescript README](../../addons/jccs-typescript/README.md) for its rulesets, presets and
  settings.

## Install an addon

**JCCS** never installs an addon on its own. Install it in the same **Python** environment as `jccs`, with the command
of your install method, or let [`jccs doctor --fix`](doctor.md#repairs-after-a-question) run it after a question
(since 3.6.0):

| Install method of **JCCS** | Command                                                                     |
|----------------------------|-----------------------------------------------------------------------------|
| **pipx**                   | `pipx inject jarbin-c-coding-style jccs-<name>`                             |
| **uv** tool                | `uv tool install --with jccs-<name> jarbin-c-coding-style`                  |
| **pip** in a venv          | `<venv>/bin/python -m pip install jccs-<name>`                              |
| Git checkout               | `uv pip install --python <checkout>/.venv/bin/python jccs-<name>`           |
| Portable archive           | None: the archive holds no addon (see below)                                |
| Unknown                    | `pip install jccs-<name>` in the environment that runs `jccs`               |

`<venv>` is the virtual environment of `jccs`, and `<checkout>` the directory of a `git clone` installed with
`make install`. You do not need to remember the table: `jccs addons` prints the command of your install method.

The [portable archive](../getting-started/installation.md#install-from-the-archive) (since 3.8.0) cannot hold an
addon. From the archive, `jccs addons` prints a command that installs **JCCS** with **pipx**, then the addon into it:

```text
pipx install 'jarbin-c-coding-style[ui]' && pipx inject jarbin-c-coding-style jccs-<name> (the archive holds no addon)
```

```bash
jccs addons
```

With no addon installed, in a git checkout, the output looks like this:

```text
Addons (jccs.addons entry points): none installed.
Vanilla languages: c, make.
Install an addon with: uv pip install --python /home/user/tools/Jarbin-C-Coding-Style/.venv/bin/python jccs-<name>
```

## Enable an addon in a project

1. List the installed addons. An installed addon that the project does not enable is `available`:

   ```bash
   jccs addons
   ```

   With the example addon `fake` installed, the output looks like this:

   ```text
   Addons (jccs.addons entry points):
     fake  1.2.0  path  api 1  available  Test addon of the API group.
   Vanilla languages: c, make.
   Enable an addon in .JCCS/jccs.ini: [addons] enable = fake
   ```

2. Add the addon to `[addons] enable` in `.JCCS/jccs.ini`:

   ```ini
   [addons]
   enable = fake
   ```

3. Run `jccs addons` again: the state is now `enabled`.

   ```text
   Addons (jccs.addons entry points):
     fake  1.2.0  path  api 1  enabled  Test addon of the API group.
   Vanilla languages: c, make.
   ```

From then on, `jccs check`, `jccs watch`, `jccs rule` and `jccs explain` load the addon for this project. An addon that
needs another addon loads it too, even when the project does not list it: `jccs addons` shows it as `required`.

> [!IMPORTANT]
> Every machine that checks the project needs the addon installed: a CI job included. An enabled addon that is not
> installed stops the run with exit code `4`.

Enabling is a decision of the project only: the global configuration file cannot enable an addon, so a project is
checked the same way on every machine.

In [`jccs ui`](ui.md#addons), **Project** > **Addons** does the same with `e`: the UI checks the file with the loader
of `jccs check`, shows the diff of `.JCCS/jccs.ini`, and writes it on **Save**:

```diff
+[addons]
+enable = fake
```

`d` disables the addon again, and removes what only exists with it: its `[addon:<name>]` section, its languages in
`[jccs] languages`, `[rulesets]` and `[files]`, and its rule selectors. The UI never installs or removes an addon.

## Require a version

Add a [PEP 440](https://peps.python.org/pep-0440/) constraint after the name. **JCCS** refuses to run with an
installed version outside it:

```ini
[addons]
enable = fake>=1.0
```

- The operators are `==`, `!=`, `<=`, `>=`, `<`, `>` and `~=`. A `.*` version (`fake==1.*`) works with `==` and
  `!=` only.
- `[addons] enable` is a list: a comma separates two addons. A comma followed by an operator continues the
  constraint of the previous addon, so `fake>=1.0,<2, cpp` is two entries: `fake>=1.0,<2` and `cpp`.
- Names are lowercase letters and digits, words joined by `-`. An addon listed twice, or a built-in name such as
  `make`, is refused with exit code `3`, at the line of the key:

  ```text
  jccs: error: /home/user/project/.JCCS/jccs.ini:63: [addons] enable: 'make' is built into JCCS, not an addon.
  hint: Remove it from [addons] enable.
  ```


With `fake>=2.0` and version 1.2.0 installed, `jccs check` stops with exit code `4`:

```text
jccs: error: The addon 'fake' 1.2.0 is installed, but 'fake>=2.0' is enabled in [addons] enable.
hint: Install a matching version with: uv pip install --python /home/user/tools/Jarbin-C-Coding-Style/.venv/bin/python jccs-fake=='<version>' (or change the constraint).
```

## Set the options of an addon

An addon may declare settings. They go in an `[addon:<name>]` section of `.JCCS/jccs.ini`. `jccs addons --show`
lists them, with their type, default and limits. Its `validation` line says whether the addon checks the values
further when the configuration loads, and `project_files` names the project files its languages read:

```bash
jccs addons --show fake
```

The `config` line of the output names the section and its keys:

```text
fake 1.2.0: Fake
Test addon of the API group.

  distribution  jccs-fake
  source        path
  location      /home/user/jccs-fake
  api           1
  state         enabled
...
  config        [addon:fake]
                width (int, default 80, minimum 1): Longest line.
...
```

Set a key like any other key of the file:

```ini
[addon:fake]
width = 120
```

- The values are checked with the types the addon declares. An invalid value stops the run with exit code `3`, at
  the line of the key:

  ```text
  jccs: error: /home/user/project/.JCCS/jccs.ini:540: Invalid value '0' for 'width' in [addon:fake]: must be >= 1.
  ```

- A key the addon does not declare is refused, with its line: `Unknown key 'height' in [addon:fake].`
- An addon may check its values further when the configuration loads, with its own message and error code, also
  with the line of the key and exit code `3`: see the example of
  [Validate the settings](../addons/manifest.md#validate-the-settings).
- The section of an addon that is not in `[addons] enable` is refused, with the hint to enable it:

  ```text
  jccs: error: /home/user/project/.JCCS/jccs.ini:539: Unknown section [addon:fake]: the addon 'fake' is not enabled.
  hint: Enable it in [addons] enable = fake, or remove the section.
  ```

- The checks of the addon read the values, and a changed value changes the cache key: the next `jccs check` runs
  again on the files of the addon.

In `jccs ui`, `o` on the addon in **Project** > **Addons** opens a form generated from these settings: one field per
key, with its type, default and description. A value of the wrong type disables **Save**, and the section is written
after the diff.

## Choose the checked languages

Each language of an addon is checked like C: its files get a language and a file kind from their name, and the rules
of the selected ruleset of that language run on them. Three settings change what is checked.

| Setting            | Default                                     | Effect                                          |
|--------------------|---------------------------------------------|-------------------------------------------------|
| `[jccs] languages` | empty: `c`, `make` and every addon language | Only the files of these languages are checked   |
| `[files]`          | empty                                       | The language of files whose name says nothing   |
| `[rulesets]`       | the default ruleset of each language        | The ruleset of a language, an addon one allowed |

`[jccs] languages` keeps some languages only:

```ini
[jccs]
languages = c, make, fake
```

A language no loaded addon provides is refused with exit code `3`:

```text
jccs: error: /home/user/project/.JCCS/jccs.ini:39: Unknown language 'nope' in [jccs] languages.
hint: Languages: c, make, fake. An addon language needs its addon in [addons] enable.
```

`[files]` gives a language, a file kind or `none` to the files that match a glob. The glob keeps its case:

```ini
[files]
*.TXT = fake
scripts/run = fake:source
gen/*.c = none
```

`none` keeps the files in the project for project-wide rules, but no language checks them. The kinds of a language
are listed by `jccs addons --show <name>` (here `fake:source` and `fake:build`).

An addon can also bring rulesets, for its languages or for the vanilla ones. `jccs rule --list-rulesets` lists them
with their package:

```text
RULESET       LANGUAGE  PREFIX   RULES  STATE
fake:fakeset  make      FK-          1  -
              Fake Makefile rules: Makefile rules of the fake addon.
...
```

Select one with its qualified name in `[rulesets]`:

```ini
[rulesets]
make = fake:fakeset
```

Its rules then run like built-in ones. With a `Makefile` whose second line is 23 columns long, `jccs check` reports:

```text
Addons: fake 1.2.0
Rulesets: make=fakeset

Makefile:2:18: minor [FK-L1] line is 23 columns long (max 20)
...
```

`jccs explain FK-L1` and `[rule:fake:fakeset/lines/long_lines]` work as for
any rule. Custom rules can use the primitives of an enabled addon too (`kind = fake:fake_lines`): see
[Rule file format](../reference/rule-file-format.md#checkid). A rule may name an addon fixer
(`fix.kind = fake:fake_fix`): `jccs check --fix` runs it on the files of a language whose frontend can verify fixes.

## Inspect the installed addons

`jccs addons` is read-only. It lists every addon **JCCS** can see and its state for the project of the working
directory:

| Flag               | Shows                                                                                    |
|--------------------|------------------------------------------------------------------------------------------|
| `--list`           | Every addon: name, version, source, API, state; the default                              |
| `--show <name>`    | One addon: manifest, languages and file kinds, settings, rulesets, presets, install line |
| `--check [<name>]` | Loads every addon (or one) completely and reports each one as `ok` or `error`            |
| `--test [<name>]`  | Runs the tests each addon (or one) ships: manifest, rule examples, native suppression examples, self-test cases |
| `--json`           | The same as JSON                                                                         |

The states:

| State       | Meaning                                                                         |
|-------------|---------------------------------------------------------------------------------|
| `enabled`   | Listed in `[addons] enable` and loadable                                        |
| `required`  | Loaded because an enabled addon requires it                                     |
| `available` | Installed, not enabled by this project                                          |
| `missing`   | Enabled but not installed, or installed in a version outside the constraint     |
| `invalid`   | Installed, but its manifest is refused (wrong API version, broken entry point)  |
| `disabled`  | Turned off by `--no-addons`, `JCCS_DISABLE_ADDONS` or the global configuration  |

`jccs addons` imports only the manifest of each addon. The heavy parts (language frontends, primitives, fixers) are
shown as `unchecked` until `jccs addons --check` loads them:

```bash
jccs addons --check
```

With a sound addon and one written for another API, the output looks like this, and the exit code is `3`:

```text
Checking addons (jccs.addons entry points):
  broken  0.1.0  error  jccs-broken 0.1.0 targets API 2; this JCCS provides API 1.
  fake    1.2.0  ok
2 addons checked: 1 ok, 1 broken.
```

`jccs addons --check fake` checks one addon:

```text
Checking addons (jccs.addons entry points):
  fake  1.2.0  ok
1 addon checked: 1 ok, 0 broken.
```

A name that is not installed stops with exit code `2` and the install command:

```text
jccs: error: The addon 'nope' is not installed (installed addons: broken, fake).
hint: Install it with: uv pip install --python /home/user/tools/Jarbin-C-Coding-Style/.venv/bin/python jccs-nope
```

`jccs addons --json` prints the same list as JSON, for scripts:

```json
{
  "schema_version": 1,
  "addons": [
    {
      "name": "fake",
      "version": "1.2.0",
      "distribution": "jccs-fake",
      "source": "path",
...
```

Three other commands report on addons:

- `jccs info --addons` prints one line per installed addon, for scripts:

  ```text
  sample  0.1.0  enabled  api 1
  ```

- `jccs doctor --only addons` checks that each manifest loads quickly with a supported API, and that the project has
  every addon it enables. See [Addon checks](doctor.md#addon-checks).

  ```text
  addons
    ok       fake.manifest         jccs-fake 1.2.0 (path)
    ok       fake.api              API 1
    ok       fake.startup          manifest imported in 0 ms
  ...
    ok       project               enabled and installed: fake
  ```

- `jccs explain <addon>:<code>` explains an error code of an installed addon, such as `jccs explain sample:E0001`.
  In a project that enables the addon, `jccs explain <rule code>` explains its rules like any other rule. See
  [Understand a rule](explaining.md).

## Test an installed addon

An addon ships checks with its package: its manifest check, the examples of its rules, the example comments of its
native suppression forms, and its own self-test cases.
`jccs addons --test` runs them on the installed addon, so you can tell whether it works on your machine:

```bash
jccs addons --test sample
```

With the sample addon of the repository, the output looks like this, and the exit code is `0`:

```text
[ 1/13] PASS  addons/sample/manifest  (11.7 ms)
[ 2/13] PASS  addons/sample/rules/sample/layout/line_length/good_1  (0.3 ms)
...
[13/13] PASS  addons/sample/selftest/settings-error  (0.2 ms)

Tests: 13 passed, 0 failed, 0 errors (13 total) in 0.016 s
```

- Without a name, every installed addon is tested.
- A failing test prints `FAIL`, its reason after the results, and the run exits with `84`. Report it to the addon,
  at the `issues` address that `jccs addons --show <name>` prints.
- `--list`, `--filter`, `--format`, `--output`, `--seed` and `--timeout` work as with `jccs test`:
  `jccs addons --test --format junit --output addon-tests.xml` writes a report for a CI job.

`jccs test` never loads an addon: it is the self-test of **JCCS** alone.

## Start from a preset of an addon

An addon can ship presets, named `<addon>:<preset>`. `jccs init --list-presets` lists them after the presets of
**JCCS**, and writing one enables the addon:

```bash
jccs init --preset sample:strict
```

See [Use a preset of an addon](init.md#use-a-preset-of-an-addon).

## Turn addons off

Three switches turn addons off without editing the project:

| Switch                                            | Scope                               |
|---------------------------------------------------|-------------------------------------|
| `jccs --no-addons <command>`                      | One run, any command                |
| `JCCS_DISABLE_ADDONS=1`                           | Every command run with the variable |
| `[addons] disable` in `~/.JCCS-global/config.ini` | Named addons, on this machine only  |

With addons off, only the vanilla languages are checked, and the project stays usable:

- A `[rule:<id>]` section or a qualified selector (`fake:*`) of a disabled addon is ignored.
- A rule code that matches no loaded rule is ignored with a warning, such as
  `jccs: warning: selector 'FK-L1' matches no loaded rule; ignored while the addon(s) fake are not loaded`.
- A custom rule that needs the addon (its language, a file kind, a `fake:` primitive or fixer) is left out:
  `jccs: warning: custom rule project:team/x needs an addon that is not loaded; left out`.
- `[addon:<name>]` and the `[files]` entries of its languages are accepted without a check.
- A `[rulesets]` entry that selects a ruleset of the addon (`make = fake:fakeset`) is skipped: the default ruleset of
  the language applies.

When `[jccs] languages` names a language of a disabled addon, `jccs check` says so on standard error:

```bash
jccs check --no-addons
```

```text
jccs: warning: addons are disabled (--no-addons): fake files are not checked (1 file)
```

When no language is left, the run stops with exit code `4` and records nothing:

```text
jccs: error: no language to check: fake needs an addon (addons are disabled: --no-addons).
hint: Run without --no-addons, or add a vanilla language (c, make) to [jccs] languages.
```

The hint names the switch that turned addons off: `Unset JCCS_DISABLE_ADDONS` for the variable, `Remove the addon
from [addons] disable of the global config` for the global configuration file.

To keep an addon off on your machine whatever the projects enable, list it in the global configuration file:

```ini
[addons]
disable = fake
```

`jccs addons` then shows it as `disabled by [addons] disable of the global config`. `jccs addons --show` and
`--check` refuse to run with `--no-addons` or `JCCS_DISABLE_ADDONS` (exit code `2`): they import addon code.
`jccs ui --no-addons` turns addons off for every command the UI runs.
In `jccs ui`, `D` on the addon in **Project** > **Addons** adds it to this list, or removes it, after the diff of
the global `config.ini`.

## Develop an addon without installing it

`JCCS_ADDON_PATH` lists source directories of addons, separated by `:`. Each one holds a `pyproject.toml` that declares
the addon:

```toml
[project]
name = "jccs-fake"
version = "1.2.0"

[project.entry-points."jccs.addons"]
fake = "jt_api_fake.addon:ADDON"
```

```bash
export JCCS_ADDON_PATH=/home/user/jccs-fake
jccs addons --check fake
```

- These addons are listed with the source `path` instead of `installed`, and win over an installed addon of the same
  name.
- The directory, or its `src/` folder when there is one, is added to the import path.
- A directory without a readable `pyproject.toml` or entry point is listed as `invalid`.

> [!WARNING]
> `JCCS_ADDON_PATH` is for addon authors. Unset it before you check a project for real, or its results depend on
> your working copy.

To write an addon, start from the sample addon of the repository: see [Write addons](../addons/README.md).

## Exit codes

| Exit code | Meaning                                                                                       |
|----------:|-----------------------------------------------------------------------------------------------|
| `0`       | `jccs addons`: listing done; `--check`: every addon loads; `--test`: every test passed        |
| `2`       | Unknown addon name, extra argument, `--show` or `--check` with addons disabled                |
| `3`       | Invalid `[addons]`, `[addon:<name>]`, language or addon (manifest, API, conflict)             |
| `4`       | Enabled addon not installed or outside its constraint; no language left to check              |
| `84`      | `--test`: at least one test of an addon failed                                                |

## See also

- [`jccs addons`](../reference/cli/addons.md): every flag of the command
- [Configuration file](../reference/configuration-file.md#addons): `[addons]`, `[addon:<name>]` and `[files]`
- [Environment variables](../reference/environment-variables.md#addons): `JCCS_DISABLE_ADDONS` and `JCCS_ADDON_PATH`
- [Troubleshooting](../troubleshooting.md#addon-is-not-installed): the messages of a missing or refused addon
- [Terminal UI](ui.md#addons): enable, set and turn off addons from **Project** > **Addons**
- [Update JCCS](updating.md#keep-your-addons): what `jccs update` does with the installed addons
- [Write addons](../addons/README.md): the author guide, to write your own addon
