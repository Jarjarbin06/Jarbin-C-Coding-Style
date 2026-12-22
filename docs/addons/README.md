# Write addons

[Documentation](../README.md) › Addon authors

How to write, test and release an addon: a **Python** package that teaches **JCCS** a new language, new rulesets,
rules, primitives and fixers. These pages are for addon authors; to install and enable an addon in a project, read
[Use addons](../guides/addons.md).

## Reading order

| Page | You learn to |
|---|---|
| [Write an addon](writing-an-addon.md) | Start from the sample addon, run it, test it, package and release it |
| [Manifest](manifest.md) | Fill every field of `Addon`, `Language` and `ConfigKey` |
| [Frontend](frontend.md) | Turn the files of a language into tokens, facts and a fix verifier |
| [Primitives and fixers](primitives-and-fixers.md) | Write the checks and the fixes that rule files use |
| [Test an addon](testing.md) | Check the contract, run in-memory checks and ship self-test cases |
| [API reference](../reference/api/README.md) | Look up every public name of `jccs_api` (generated) |

## What an addon is

An addon named `<name>` is the **Python** distribution `jccs-<name>`. It declares one entry point in the group
`jccs.addons`, which names its manifest: an `Addon` object of the `jccs_api` package. From the manifest, **JCCS**
finds the rest of the addon:

| Part | What it brings | Page |
|---|---|---|
| Languages | File kinds and a frontend that analyses the files | [Frontend](frontend.md) |
| Primitives | Check implementations that rule files name with `kind =` | [Primitives and fixers](primitives-and-fixers.md) |
| Fixers | Fix implementations that rule files name with `fix.kind =` | [Primitives and fixers](primitives-and-fixers.md) |
| Rulesets | Rule files, in the [rule file format](../reference/rule-file-format.md) | [Write an addon](writing-an-addon.md#write-the-rules) |
| Presets | Project configurations for `jccs init --preset <name>:<preset>` | [Write an addon](writing-an-addon.md#add-presets) |
| Settings | Keys of the `[addon:<name>]` section of `.JCCS/jccs.ini`  | [Manifest](manifest.md#configkey) |
| Errors | Error classes with codes that `jccs explain` reads | [Write an addon](writing-an-addon.md#define-errors) |
| Self-test | Cases that `jccs addons --test` runs on an installed addon | [Test an addon](testing.md#ship-self-test-cases) |

An addon imports `jccs_api` only, never the internal `sources` package. The API keeps its names for the whole
**JCCS** 3.x series: see [Release the addon](writing-an-addon.md#release-the-addon).

## The sample addon

The repository of **JCCS** holds a complete addon, `addons/jccs-sample/`, for a tiny language named `sample` (`*.smp`
files). It is the template of every addon and the example used by these pages. It is never published.

```text
addons/jccs-sample/
├── pyproject.toml            Distribution jccs-sample, entry point sample
├── README.md
├── CHANGELOG.md
├── jccs_sample/
│   ├── addon.py              The manifest
│   ├── constants.py          Constants shared by several modules
│   ├── frontend.py           Tokenizer, frontend and fix verifier
│   ├── primitives.py         keyword_case and statement_count
│   ├── fixers.py             lowercase_keyword
│   ├── settings.py           validate_settings of [addon:sample]
│   ├── errors.py             SampleSettingsError, code sample:E0001
│   ├── selftest.py           Cases run by jccs addons --test sample
│   ├── rulesets/             Rulesets sample (default) and strict
│   └── presets/              Presets sample:relaxed and sample:strict
└── tests/                    Its own JarTest suite
```

To try it without installing it, point `JCCS_ADDON_PATH` at the folder and run its checks:

```bash
export JCCS_ADDON_PATH=/home/user/tools/Jarbin-C-Coding-Style/addons/jccs-sample
jccs addons --check sample
```

The output looks like this:

```text
Checking addons (jccs.addons entry points):
  sample  0.1.0  ok
1 addon checked: 1 ok, 0 broken.
```

## See also

- [Write an addon](writing-an-addon.md): the step-by-step guide, from a copy of the sample to a release
- [Use addons](../guides/addons.md): what users do with your addon once it is published
- [Rule file format](../reference/rule-file-format.md): the format of the rule files of an addon
- [API reference](../reference/api/README.md): every public name of `jccs_api`
