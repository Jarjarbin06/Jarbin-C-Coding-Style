# jccs-python

The official **Python** addon of **JCCS**: the language `python` on the standard `tokenize` and `ast` modules, and
three rulesets that each hold only what their own guide states: **PEP 8**, the **Google Python Style Guide** and
**PEP 257**. It requires **JCCS** 3.0 or later (`jarbin-c-coding-style>=3.0,<4`) and **Python** 3.12 or later.

## Contents

- [Install](#install)
- [Enable](#enable)
- [Language](#language)
- [Rulesets](#rulesets)
- [Presets](#presets)
- [Combine rulesets](#combine-rulesets)
- [Settings](#settings)
- [Limits](#limits)
- [Develop](#develop)

## Install

**JCCS** never installs an addon. Install `jccs-python` in the same **Python** environment as `jccs`, with the
command of your install method:

| Install method of **JCCS** | Command                                                           |
|----------------------------|-------------------------------------------------------------------|
| **uv** tool                | `uv tool install --with jccs-python jarbin-c-coding-style`        |
| **pip** in a venv          | `<venv>/bin/python -m pip install jccs-python`                    |
| Git checkout               | `uv pip install --python <checkout>/.venv/bin/python jccs-python` |
| Unknown                    | `pip install jccs-python` in the environment that runs `jccs`     |

`jccs addons` prints the command of your install method. Then check that the addon works on your machine:

```sh
jccs addons --test python
```

## Enable

An installed addon is used only by the projects that enable it. The quickest way is a preset, which writes
`[addons] enable = python` with the rest of the configuration:

```sh
jccs init --preset python:pep8 --yes
```

Or enable it by hand in `.JCCS/.jccs.ini`:

```ini
[jccs]
version = 3

[addons]
enable = python
```

Every machine that checks the project needs the addon installed, a CI job included.

## Language

| Kind            | Files                                                             |
|-----------------|-------------------------------------------------------------------|
| `python:source` | `*.py`, `*.pyw`, and scripts with a `python` or `python3` shebang |
| `python:stub`   | `*.pyi`                                                           |

Rules about runtime code (docstring presence, `main` guard, function length, mutable defaults) apply to
`python:source` only.

## Rulesets

| Set      | Guide                                                                         | Default | Prefix      | Rules |
|----------|-------------------------------------------------------------------------------|---------|-------------|-------|
| `pep8`   | [PEP 8](https://peps.python.org/pep-0008/), Style Guide for Python Code       | yes     | `PYPEP8-`   | 103   |
| `google` | [Google Python Style Guide](https://google.github.io/styleguide/pyguide.html) | no      | `PYGOOGLE-` | 91    |
| `pep257` | [PEP 257](https://peps.python.org/pep-0257/), Docstring Conventions           | no      | `PYPEP257-` | 23    |

- A code is the language, the ruleset and the rule: `PYPEP8-E501`, `PYGOOGLE-D1`, `PYPEP257-D100`.

- Every rule cites the section of its guide in `[standard] ref`; no ruleset holds a rule of another guide.
- `pep8` checks code lines of 79 characters (`PYPEP8-E501`) and comments and docstrings of 72 (`PYPEP8-W505`); `google`
  checks lines of 80 characters.
- A rule of `pep8` or `pep257` that checks exactly what a **pycodestyle**, **pep8-naming** or **pydocstyle** code
  checks has that code as an alias (`--disable E501`); `google` has no aliases.
- Layout fixes (whitespace, blank lines, indentation, comments, trailing commas, quotes) are safe: each one is
  applied only when the syntax tree and the comments are unchanged.

The rule reference, generated from the rule files, is in [docs/rules](docs/rules/README.md). The documentation link of
a rule (`jccs explain`, SARIF `helpUri`) opens its row in the page of its ruleset, `docs/rules/<set>/README.md#<code>`.

## Presets

| Preset           | Ruleset  | Fails on | Notes                                                                                   |
|------------------|----------|----------|-----------------------------------------------------------------------------------------|
| `python:pep8`    | `pep8`   | `minor`  | `max_errors = 0`                                                                        |
| `python:google`  | `google` | `minor`  | `max_errors = 0`                                                                        |
| `python:pep257`  | `pep257` | `minor`  | `max_errors = 0`; docstrings only                                                       |
| `python:relaxed` | `pep8`   | `major`  | Built on `python:pep8`; code lines of 99 characters, as PEP 8 allows a team that agrees |

Every preset sets `[jccs] languages = python` and selects one ruleset: no preset mixes two guides. In a scratch
project with one file, `app.py`:

```sh
jccs init --preset python:pep8 --yes
jccs check
```

```text
Addons: python 1.0.1

app.py:1:1: minor [PYPEP8-P801] missing docstring in public module 'app.py'
app.py:2:1: minor [PYPEP8-E302] expected 2 blank lines, found 0
app.py:2:1: minor [PYPEP8-P801] missing docstring in public function 'f'
app.py:3:80: minor [PYPEP8-E501] line too long (101 > 79 characters)

Findings by rule:
  PYPEP8-P801     2  Docstrings for public items
  PYPEP8-E302     1  Two blank lines around top-level definitions
  PYPEP8-E501     1  Code lines of 79 characters
```

With `python:relaxed`, the same findings are reported, and the run passes:

```text
Files analysed: 1  |  Findings: 4 (0 fatal, 0 major, 4 minor, 0 info)  |  To review: 0  |  Hidden: 9 below minor
Result: PASSED (0 finding(s) >= major within max_errors 0)
```

## Combine rulesets

A project selects one ruleset per language, and adds the rules of another one by name. To check **PEP 8** and the
docstrings of **PEP 257**, start from `python:pep8` and enable the `pep257` rules in `.JCCS/.jccs.ini`:

```ini
[rulesets]
python = pep8

[rules]
enable = python:pep257/*
```

On the same `app.py`, `jccs check` reports both sets:

```text
Findings by rule:
  PYPEP8-P801      2  Docstrings for public items
  PYPEP8-E302      1  Two blank lines around top-level definitions
  PYPEP8-E501      1  Code lines of 79 characters
  PYPEP257-D100     1  Public module docstring
  PYPEP257-D103     1  Public function docstring

Files analysed: 1  |  Findings: 6 (0 fatal, 0 major, 6 minor, 0 info)  |  To review: 0  |  Hidden: 12 below minor
Result: FAILED (6 finding(s) >= minor exceeded max_errors 0)
```

## Settings

Keys of `[addon:python]` in `.JCCS/.jccs.ini`:

| Key                 | Type | Default                              | Meaning                                                      |
|---------------------|------|--------------------------------------|--------------------------------------------------------------|
| `target_version`    | str  | `auto`                               | Oldest **Python** version the code supports: `auto` or `3.N` |
| `known_first_party` | list | empty                                | Top-level modules of the project (import groups)             |
| `known_third_party` | list | empty                                | Top-level modules forced into the third-party group          |
| `test_files`        | list | `test_*.py`, `*_test.py`, `tests/**` | Test modules (Google docstring exemptions, `assert`)         |

- **`target_version = auto`:** the lowest lower bound of `[project] requires-python` in the `pyproject.toml` at the
  project root (`>=3.10`, `~=3.11`, `==3.12.*`); without that file or key, the running interpreter.
- A version older than 3.7 or newer than the interpreter that runs **JCCS** stops the run (`python:E0001`): the
  standard parser cannot read syntax newer than itself. With `requires-python = ">=3.15"` on **Python** 3.12:

  ```text
  jccs: error: pyproject.toml:2: the lowest version allowed by requires-python of pyproject.toml (3.15) is newer than the running Python 3.12: its syntax cannot be parsed.
  hint: Set target_version to 3.7 to 3.12, or fix requires-python.
  ```

- An item of `known_first_party` or `known_third_party` that is not a module name stops the run (`python:E0002`).
- Line lengths and other limits are rule arguments: `[rule:PYPEP8-E501] max_line_length = 99`.

`jccs explain python:E0001` explains an error code.

## Limits

- Results depend on the interpreter that runs **JCCS**: syntax newer than it is a syntax error.
- After a syntax error, recovery is per top-level statement: a broken method hides the rest of its class.
- Trailing whitespace inside a multi-line string is reported, never removed.
- Shebangs with a version (`python3.12`) are not claimed: assign such scripts in `[files]`.
- Notebooks (`*.ipynb`) are not checked in the 1.x series.
- Inline suppression (`# noqa`, `# pylint: disable=`) comes in 1.1.0, with **JCCS** 3.1.0.

## Develop

Without installing it, point `JCCS_ADDON_PATH` to this folder:

```sh
export JCCS_ADDON_PATH=/path/to/Jarbin-C-Coding-Style/addons/jccs-python
```

From this folder, with the environment of **JCCS** (which provides `jccs_api` and `jarbin-toolkit-jartest`):

```sh
PYTHONPATH=. uv run --project ../.. python -m tests
```

```sh
PYTHONPATH=. uv run --project ../.. python scripts/generate_docs.py
```

The first command runs the suite of the addon, the second regenerates `docs/rules/` (the suite fails when the pages
are out of date). The suite runs each ruleset, the presets and `--fix` end to end on small projects, and compares the
aliased rules with **pycodestyle**, **pep8-naming** and **pydocstyle** when they are installed
(`pip install 'jccs-python[dev]'`); the comparison with a tool that is not installed is skipped and names it, the
others still run. `scripts/bench.py` measures the frontend speed and the manifest import time. In the **JCCS**
repository, `make tests-addons` runs this suite.

## See also

- [Use addons](../../docs/guides/addons.md): install, enable and inspect addons
- [Rule reference](docs/rules/README.md): every rule of the three rulesets
- [Changelog](CHANGELOG.md)
