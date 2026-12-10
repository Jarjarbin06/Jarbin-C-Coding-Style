# jccs-sample

The sample addon of JCCS: a complete addon for a tiny language, `sample` (`*.smp` files). It is the template of every
addon and the fixture of the JCCS tests. It is never published to PyPI.

Copy this folder to start an addon: rename `sample` (addon, language, entry point, codes) and `jccs_sample` (package)
everywhere, then replace the frontend, the primitives, the fixers and the rules.

## The sample language

One statement per line; keywords are case-insensitive; `#` starts a comment; strings are between double quotes.

```text
# Greets the world.
let name = "world"
print name
```

## Contents

| Path                          | What it is                                                                          |
|-------------------------------|-------------------------------------------------------------------------------------|
| `pyproject.toml`              | Distribution `jccs-sample`, entry point `sample = "jccs_sample.addon:ADDON"`        |
| `jccs_sample/addon.py`        | The manifest: language, lazy references, rulesets, presets, config key              |
| `jccs_sample/frontend.py`     | Lossless tokenizer, `SampleFrontend` and its fix verifier                           |
| `jccs_sample/primitives.py`   | `keyword_case` (tokens) and `statement_count` (reads `[addon:sample]`)              |
| `jccs_sample/fixers.py`       | `lowercase_keyword`                                                                 |
| `jccs_sample/errors.py`       | `SampleSettingsError`, code `sample:E0001`                                          |
| `jccs_sample/selftest.py`     | Self-test cases run by `jccs addons --test sample`                                  |
| `jccs_sample/rulesets/`       | Sets `sample` (default: `SMP-S1`, `SMP-L1`) and `strict` (`SMS-L1`), with examples  |
| `jccs_sample/presets/`        | Presets `sample:relaxed` and `sample:strict`                                        |
| `tests/`                      | The addon's own JarTest suite, built on `jccs_api.testing`                          |

The addon imports `jccs_api` only, never `sources`.

## Rules

| Code     | Rule                               | Set      | Fix  |
|----------|------------------------------------|----------|------|
| `SMP-S1` | Keywords are written in lower case | `sample` | safe |
| `SMP-L1` | Lines are 40 columns at most       | `sample` | -    |
| `SMS-L1` | At most `max_statements` per file  | `strict` | -    |

`max_statements` is a key of `[addon:sample]` in `.jccs.ini` (default 20, minimum 1).

## Use it from the repository

Without installing it, point `JCCS_ADDON_PATH` to this folder, and enable it in the project:

```sh
export JCCS_ADDON_PATH=/path/to/Jarbin-C-Coding-Style/addons/jccs-sample
```

```ini
[jccs]
version = 3

[addons]
enable = sample
```

Then `jccs check` checks the `*.smp` files, `jccs addons --test sample` runs the checks the addon ships, and
`jccs init --preset sample:strict` writes a project configuration from a preset.

## Install it locally

The addon depends on `jarbin-c-coding-style>=3.0,<4`, which a development checkout of JCCS 3.x provides. Install it
next to JCCS without its dependencies, so that the installer keeps the JCCS of the checkout instead of fetching one
from PyPI.

```sh
uv pip install --python /path/to/Jarbin-C-Coding-Style/.venv/bin/python --no-deps ./addons/jccs-sample
```

## Tests

From this folder, with the environment of JCCS (which provides `jccs_api` and `jarbin-toolkit-jartest`):

```sh
PYTHONPATH=. uv run --project ../.. python -m tests
```

In the JCCS repository, `make tests-addons` runs this suite, and `make tests` runs it after the JCCS suite.
