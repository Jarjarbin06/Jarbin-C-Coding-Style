# Manifest

[Documentation](../README.md) › [Addon authors](README.md) › Manifest

Every field of the addon manifest: `Addon`, `Language`, `ConfigKey` and the lazy references, with the checks
**JCCS** runs on them and the messages it prints. For the steps around the manifest, see
[Write an addon](writing-an-addon.md).

## Contents

- [Shape](#shape)
- [`Addon`](#addon)
- [`Language`](#language)
- [`ConfigKey`](#configkey)
- [Lazy references](#lazy-references)
- [Names](#names)
- [When the manifest is checked](#when-the-manifest-is-checked)
- [Validation messages](#validation-messages)
- [See also](#see-also)

## Shape

The entry point of the group `jccs.addons` names one module attribute that holds an `Addon`. All the classes come
from `jccs_api`:

```python
from jccs_api import Addon, ConfigKey, Language, ref

ADDON: Addon = Addon(
    name="sample",
    api=1,
    title="Sample",
    summary="Sample language (*.smp): the template of JCCS addons.",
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
        ConfigKey("max_statements", "int", default=20, minimum=1, description="Most statements in one sample file."),
    ),
    errors=ref("jccs_sample.errors"),
    selftest=ref("jccs_sample.selftest:cases"),
)
```

The objects are frozen dataclasses. Each one checks its own fields when it is created and raises `AddonLoadError`
on a mistake, so importing the manifest is enough to catch one.

## `Addon`

All fields are keyword-only.

| Field | Type | Default | Meaning |
|---|---|---|---|
| `name` | `str` | required | Addon name: entry point name, suffix of the distribution `jccs-<name>` |
| `api` | `int` or `(int, int)` | required | `jccs_api` major version, or (major, minimum revision) |
| `title` | `str` | required | Display name, one line |
| `summary` | `str` | required | One line shown by `jccs addons` and `jccs init --list-presets` |
| `homepage` | `str` | `None` | Project page, an `http(s)` URL |
| `issues` | `str` | `None` | Where to report bugs, an `http(s)` URL printed with every internal error |
| `docs_url` | `str` | `None` | Rule documentation URL template, shown by `jccs addons --show` |
| `languages` | `tuple[Language, ...]` | `()` | Languages the addon provides |
| `primitives` | `LazyRef` | `None` | Reference to a sequence of primitive instances |
| `fixers` | `LazyRef` | `None` | Reference to a sequence of fixer instances |
| `rulesets` | `str` | `None` | Package-data folder of the rulesets, relative to the manifest module |
| `presets` | `str` | `None` | Package-data folder of the presets (`<name>.ini`) |
| `config` | `tuple[ConfigKey, ...]` | `()` | Keys of the `[addon:<name>]` section of `.JCCS/.jccs.ini` |
| `errors` | `LazyRef` | `None` | Reference to the module of the addon errors, for `jccs explain <code>` |
| `selftest` | `LazyRef` | `None` | Reference to a function that returns `SelfTestCase`s |
| `requires` | `tuple[str, ...]` | `()` | Other addons it needs, with PEP 440 constraints: `("cpp>=1.0",)` |
| `module` | `str` | automatic | Module that created the manifest; package data is found next to it |

- **`api`:** `1` for the whole **JCCS** 3.x series. `(1, 3)` also requires `API_REVISION` 3 or later.
- **`docs_url`:** accepts the placeholders `{category}`, `{name}`, `{code}` and `{id}` only. A rule that sets its own
  `docs_url` key is linked by `jccs explain` and in SARIF reports.
- **`rulesets`:** holds one folder per ruleset, each with a `ruleset.ini` and `<category>/<name>.ini` rule files. The
  folder names are the ruleset names, qualified with the addon name (`sample:strict`).
- **`requires`:** each item is an addon name, optionally followed by one specifier list (`cpp>=1.0,<2`). A project
  that enables the addon loads the required addons too, even when it does not list them.
- **`module`:** leave it unset; it is recorded from the module that creates the `Addon`.

Two read-only properties help tests: `api_version` gives `(major, revision)`, and `required_names` the names in
`requires` without their constraints.

## `Language`

| Field | Type | Default | Meaning |
|---|---|---|---|
| `name` | `str` | required | Language name, snake_case, unique among the loaded addons |
| `kinds` | `Mapping[str, tuple[str, ...]]` | required | File kind name -> patterns that claim files |
| `frontend` | `LazyRef` or a frontend | required | `ref(...)` to the `LanguageFrontend` class or instance |
| `shebangs` | `tuple[str, ...]` | `()` | Interpreter words of `#!` lines (`python3`) |
| `vocabulary` | `Vocabulary`, `LazyRef` or `None` | `None` | The kinds the frontend produces; `None` takes the frontend's |
| `comment_syntax` | `tuple[str, ...]` or `None` | `None` | Line comment markers (`#`) |

- **`kinds`:** at least one kind. A kind name is snake_case; its qualified name is `<language>:<kind>`
  (`sample:source`). A pattern is an exact file name (`SConstruct`) or a relative glob (`*.py`, `src/**/*.inl`),
  without spaces, `..` or a leading `/`.
- **Claims:** an exact name claims a file before a glob, and a glob before a shebang word. Shebang words claim the
  first kind. The first kind is also the one `[files] *.x = <language>` gives.
- **`frontend`:** the frontend object, a class or an instance; `check_manifest` and `jccs addons --check` resolve it
  and check that its `name` is the language name.

## `ConfigKey`

A key of the `[addon:<name>]` section of `.JCCS/.jccs.ini`. The first two fields are positional.

| Field         | Type                    | Default  | Meaning                                                 |
|---------------|-------------------------|----------|---------------------------------------------------------|
| `name`        | `str`                   | required | Key name, snake_case                                    |
| `type`        | `str` or `ArgumentType` | required | Value type, such as `"int"`                             |
| `default`     | any                     | `None`   | Value when the key is absent; `None` means no value     |
| `minimum`     | number                  | `None`   | Smallest number: `int`, `float` and `list` keys only    |
| `maximum`     | number                  | `None`   | Largest number: `int`, `float` and `list` keys only     |
| `choices`     | `tuple[str, ...]`       | `()`     | Accepted values: required by `enum`, allowed for `list` |
| `description` | `str`                   | `""`     | One line, shown by `jccs addons --show` and `jccs init` |

The types are those of rule arguments: `int`, `float`, `bool`, `str`, `enum`, `regex`, `list`, `glob`, `path`,
`template` and `word_set`. The default must have the type of the key and fit its limits and choices.

`jccs addons --show` prints each key the way users read it:

```text
  config        [addon:sample]
                max_statements (int, default 20, minimum 1): Most statements in one sample file.
```

## Lazy references

`ref("<package.module>:<attribute>")` returns a `LazyRef`: the module is imported the first time **JCCS** needs the
value, never when the manifest is imported. `ref("<package.module>")` references a module.

| Field        | Referenced value                                      | Imported by                                 |
|--------------|-------------------------------------------------------|---------------------------------------------|
| `frontend`   | A `LanguageFrontend` class or instance                | Commands that analyse files of the language |
| `vocabulary` | A `Vocabulary`                                        | Commands that analyse files of the language |
| `primitives` | A sequence of `Primitive` instances                   | Commands that load the rules                |
| `fixers`     | A sequence of `Fixer` instances                       | Commands that load the rules                |
| `errors`     | The module of the addon errors                        | `jccs explain <addon>:<code>`               |
| `selftest`   | A function that returns a sequence of `SelfTestCase`s | `jccs addons --test`                        |

`primitives`, `fixers`, `errors` and `selftest` must be references: a manifest that imports them directly is
refused. Keep the manifest module free of imports of the frontend, the primitives and the fixers, so that
`jccs addons` and the startup of every command stay fast: `jccs doctor` warns when a manifest takes more than 50 ms
to import.

## Names

| Name           | Pattern                                           | Examples             |
|----------------|---------------------------------------------------|----------------------|
| Addon          | lowercase letters and digits, words joined by `-` | `sample`, `my-style` |
| Language       | snake_case                                        | `sample`, `python`   |
| File kind      | snake_case                                        | `source`, `header`   |
| Config key     | snake_case                                        | `max_statements`     |
| Primitive kind | snake_case, bare                                  | `keyword_case`       |
| Fixer kind     | snake_case, bare                                  | `lowercase_keyword`  |
| Error code     | `<addon>:<id>`                                    | `sample:E0001`       |

`jccs`, `project`, `none`, `all`, `any`, `other`, `language`, `c`, `h` and `make` are reserved: neither an addon nor a
language can take them. The constant `jccs_api.addon.RESERVED_NAMES` holds the list.

## When the manifest is checked

| When | What is checked |
|---|---|
| The manifest module is imported | Every static field: names, types, URLs, patterns, keys, requirements |
| Any command lists the addon | The entry point names an `Addon`, the names match, the API, the package-data folders |
| A command needs a reference | The import and the type of the referenced value |
| `jccs addons --check` or `check_manifest` | Every reference, the rulesets and presets, no import of `sources` |

An addon that fails one of the first two checks is listed as `invalid` by `jccs addons`. A broken reference is only
found by the command that needs it: `jccs addons` still lists the addon as `available`, and `jccs addons --check`
reports it.

## Validation messages

Messages raised when the manifest module is imported (`AddonLoadError`):

| Mistake | Message |
|---|---|
| Addon name with `_` or upper case | `Invalid addon 'My_Addon': the name must be lower-case letters and digits, words joined by '-'.` |
| Reserved name | `Invalid addon 'make': 'make' is reserved by JCCS.` |
| `api` that is not a version | `Invalid addon 'demo': 'api' must be a major version (1) or (major, revision), not 0.` |
| Empty `summary` | `Invalid addon 'demo': 'summary' is empty.` |
| `primitives` given as a string | `Invalid addon 'demo': 'primitives' must be ref('module:attribute'), not str.` |
| One `Language` without a tuple | `Invalid addon 'demo': 'languages' must be a tuple of Language.` |
| Unknown `docs_url` placeholder | `Invalid addon 'demo': 'docs_url' uses unknown placeholder(s): rule.` |
| Addon that requires itself | `Invalid addon 'demo': an addon cannot require itself.` |
| Kind patterns given as a string | `Invalid language 'demo': 'kinds['source']' must be a tuple of strings.` |
| Absolute kind pattern | `Invalid language 'demo': pattern '/abs/*.dm' of kind 'source' must be a file name or a relative glob.` |
| `frontend` given as a string | `Invalid language 'demo': 'frontend' must be ref('module:Class') or the frontend itself.` |
| Malformed reference | `Invalid reference 'demo/frontend': expected 'package.module' or 'package.module:attribute'.` |
| Unknown key type | `Invalid config key 'width': unknown type 'integer'.` |
| `enum` key without choices | `Invalid config key 'mode': an enum key needs 'choices'.` |
| Default out of range | `Invalid config key 'width': default 0 is below the minimum 1.` |
| Limit on a key that is not a number | `Invalid config key 'name': 'minimum' only applies to int, float and list keys, not str.` |

Most messages come with a hint on the next line, such as `Write languages=(Language(...),).`.

Messages of `jccs addons --check` and of the commands that load the addon. Each one starts with the distribution and
its version:

| Mistake | Message |
|---|---|
| Static field refused | `jccs-sample 0.1.0: invalid manifest: Invalid addon 'my_sample': the name must be lower-case letters and digits, words joined by '-'.` |
| Manifest name differs from the entry point | `jccs-sample 0.1.0: the manifest is named 'demo' but its entry point is 'sample'.` |
| Distribution not named `jccs-<name>` | `sample-addon 0.1.0: the entry point 'sample' of sample-addon must belong to the distribution jccs-sample.` |
| Other API major version | `jccs-sample 0.1.0 targets API 2; this JCCS provides API 1.` |
| Reference to a missing attribute | `jccs-sample 0.1.0: languages.sample.frontend: The reference 'jccs_sample.frontend:SampleFrontEnd' names a missing attribute 'SampleFrontEnd'.` |
| Rule file naming an unknown primitive | `jccs-sample 0.1.0: rulesets: /home/user/jccs-sample/jccs_sample/rulesets/sample/style/keyword_case.ini:18: Unknown primitive 'sample:keyword_cases'.` |

In a project that enables the addon, `jccs check` stops with exit code `3` and prints the same message after
`jccs: error:`. See [Troubleshooting](../troubleshooting.md#invalid-addon-manifest).

## See also

- [Write an addon](writing-an-addon.md): the steps around the manifest, from the sample addon
- [Frontend](frontend.md): what the `frontend` reference points to
- [Primitives and fixers](primitives-and-fixers.md): what the `primitives` and `fixers` references point to
- [`jccs_api.addon`](../reference/api/addon.md): the generated reference of the manifest classes
