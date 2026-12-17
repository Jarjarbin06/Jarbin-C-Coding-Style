# 18: Addon system

Code:    sources/addons/, jccs_api/, sources/subcommands/addons/
Plans:   01-core-architecture.md, 03-rule-system.md, 05-configuration-system.md, 11-testing-and-quality-assurance.md,
         12-distribution-and-maintenance.md, 19-public-api.md, 20-language-frontends.md, 21-extension-registries.md,
         22-rulesets.md, ui/08-project-and-setup.md
Checked: 2026-12-17
Status:  partial (shipped in 3.0.0; left: the `[<addon>]` error prefix of ADD-10, addon suites in `make tests`
         of ADD-21, and the TODO lines of section 16)
Version: 3.0.0
Prefix:  ADD-

How JCCS, a checker of the Epitech C coding style, gains other languages through addons: pip packages named
`jccs-<language>` that bring a language frontend, primitives, rules, fixers, presets, errors and tests, found
through Python entry points and enabled explicitly by each project.

## 1. Purpose and scope

JCCS checks C (and the Makefiles of C projects) and nothing else. It MUST stay that way out of the box: no other
language is built in. Other languages come from addons, the way `pytest-asyncio` extends `pytest`:
`pip install jccs-python`, then the project enables `python`.

This plan decides the addon model: what an addon is, how it is packaged, found, enabled, versioned, loaded, tested,
reported and diagnosed, and how it interacts with every command. Three plans hold the details:

| Plan                         | Decides                                                                                |
|------------------------------|----------------------------------------------------------------------------------------|
| `19-public-api.md`           | `jccs_api`, the only package an addon imports: surface, stability, errors, test kit    |
| `20-language-frontends.md`   | The language frontend interface, the generic analysis model, the C and Make frontends  |
| `21-extension-registries.md` | Qualified names and registries of primitives, rules, fixers and presets; rule schema 4 |
| `22-rulesets.md`             | Rulesets: several conventions per language, one selected per language; rule IDs        |

In scope for 3.0.0:

- the addon contract (manifest, entry point, naming, API version);
- languages, primitives, rulesets (plan 22), fixers, presets, configuration sections, errors, self-test cases;
- discovery, explicit activation per project, the global kill switch;
- every command that must know about addons (`check`, `rule`, `explain`, `init`, `test`, `doctor`, `info`,
  `update`, `stats`, `score`, `history`, completion, reports, cache);
- the test kit and the test strategy of JCCS and of addons, `jccs addons --test`;
- the layout of the official addons in this repository (`addons/<name>/`, section 3.4);
- the official sample addon `addons/jccs-sample/`, used by the tests of JCCS and as the template of real addons.

Out of scope (ADD-14):

- report formats and subcommands contributed by addons;
- installing addons from JCCS (`jccs addons install`): users install them with their package manager;
- the official language addons `jccs-cpp` (C++ Core Guidelines, hand-written error-tolerant frontend),
  `jccs-python` (checkable core of PEP 8, frontend on the standard `tokenize` and `ast`, safe layout fixers) and
  `jccs-typescript`: they live in `addons/` of this repository (section 3.4), with their own releases and their own
  plans (`23-python-addon.md`, `24-cpp-addon.md`, `27-typescript-addon.md`);
- per-language `[limits]` (section 10.3, TODO);
- `[addons] enable` naming a URL or a local path: only installed distributions are enabled (ADD-24).

## 2. Vocabulary

| Term           | Meaning                                                                                        |
|----------------|------------------------------------------------------------------------------------------------|
| vanilla        | What the `jarbin-c-coding-style` distribution ships: the `jccs` package name, C and Make       |
| addon          | A distribution named `jccs-<name>` that registers an entry point in the group `jccs.addons`    |
| addon name     | `<name>`: lower-case letters, digits and `-`, never a reserved name (ADD-03)                   |
| official addon | An addon maintained in `addons/<name>/` of this repository (section 3.4)                       |
| package        | Who provides an item: `jccs` (vanilla) or an addon name; the left part of every qualified name |
| qualified name | `<package>:<name>` (`python:docstring`); a bare name means the vanilla package (plan 21)       |
| language       | A set of file kinds analysed by one frontend (`c`, `make`, `python`, `cpp`)                    |
| frontend       | The object that turns the files of a language into tokens, trees and facts (plan 20)           |
| manifest       | The `Addon` object the entry point points to: everything an addon contributes (section 4)      |
| enabled        | Listed in `[addons] enable` of the project: only then is the addon loaded for that project     |
| installed      | Importable in the Python environment of JCCS (pipx venv, uv tool, `.venv` of a checkout)       |

By convention an addon is named after its main language (`jccs-python` provides the language `python`); an addon
MAY provide several languages (`jccs-cpp` could provide `cpp` and `cuda`), and a language name MUST be unique
among the loaded packages.

## 3. Packaging

### 3.1 Distribution and entry point

An addon is a normal Python distribution:

```toml
[project]
name = "jccs-python"
version = "1.0.0"
dependencies = ["jarbin-c-coding-style>=3.0,<4"]

[project.entry-points."jccs.addons"]
python = "jccs_python.addon:ADDON"
```

- The distribution name MUST be `jccs-<name>` and the entry point name MUST be `<name>` (ADD-02). Any other entry
  point of the group is refused with `AddonLoadError` (section 9).
- The entry point value MUST name a module attribute holding an `jccs_api.Addon` (section 4).
- The import package name is free; `jccs_<name>` is RECOMMENDED.
- The addon depends on `jarbin-c-coding-style`, which ships `jccs_api` (plan 19). It MUST NOT import `sources`.
- Rule files, preset files and other data are package data of the addon (`importlib.resources`), never paths
  outside the distribution.

### 3.2 Installation

JCCS never installs an addon. `jccs addons --show <name>` and every "addon missing" message print the command for
the install method of the running JCCS (`sources/integrations/update/installers.py:detect_install`):

| Install method of JCCS      | Command printed                                                       |
|-----------------------------|-----------------------------------------------------------------------|
| pipx                        | `pipx inject jarbin-c-coding-style jccs-<name>`                       |
| uv tool                     | `uv tool install --with jccs-<name> jarbin-c-coding-style`            |
| pip in a venv               | `<venv>/bin/python -m pip install jccs-<name>`                        |
| git checkout (`make install`) | `uv pip install --python <repo>/.venv/bin/python jccs-<name>`       |
| unknown                     | `pip install jccs-<name>` in the environment that runs `jccs`         |

`jccs update` MUST keep the installed addons (section 11.8, DIST decisions of plan 12).

### 3.3 Development without installing

An addon author runs JCCS on the addon sources without building it: `JCCS_ADDON_PATH` (section 7.4) lists source
directories whose `pyproject.toml` declares the entry point. Those addons are found as if installed, marked
`source: path` in listings. This is for development only; `jccs doctor` warns when it is set.

### 3.4 Official addons in this repository

The addons maintained with JCCS live in this repository, apart from `sources/` (ADD-20):

```text
addons/
  jccs-sample/                 the sample addon (3.0.0), template of every addon
    pyproject.toml             distribution jccs-sample, entry point sample, own version
    CHANGELOG.md               its own changes (Keep a Changelog)
    jccs_sample/               import package: manifest, frontend, primitives, fixers, errors, selftest
      rulesets/<set>/...       rule files (package data)
      presets/<name>.ini       presets (package data)
    tests/                     its own JarTest suite (tests/__main__.py, tests/JT/...)
  jccs-cpp/                    C++ (plan 24), released from 1.0.0 after JCCS 3.0.0
  jccs-python/                 Python (plan 23), released from 1.0.0 after JCCS 3.0.0
  jccs-typescript/             TypeScript (plan 27), released from 1.0.0 after JCCS 3.4.0
```

- Each official addon is a separate distribution with its own semantic version, released independently of JCCS
  (`jarbin-c-coding-style>=3.<minor>,<4` in its dependencies, `>=3.5,<4` for the three language addons since their
  suppression releases); users install it explicitly, like any addon.
- It imports only `jccs_api` (ADD-06); `make tests-addons` runs its suite like the suite of an external addon.
- `jccs-sample` is never published to PyPI: tests build it locally (ADD-12).

## 4. The manifest

### 4.1 Shape

The entry point loads one object, declared with `jccs_api.Addon` (plan 19, section 4):

```python
from jccs_api import Addon, ConfigKey, Language, ref

ADDON = Addon(
    name="python",
    api=1,
    title="Python",
    summary="PEP 8 style checks for Python sources.",
    homepage="https://github.com/example/jccs-python",
    issues="https://github.com/example/jccs-python/issues",
    docs_url="https://example.github.io/jccs-python/rules/{category}.html#{name}",
    languages=(
        Language(
            name="python",
            kinds={"source": ("*.py",), "stub": ("*.pyi",)},
            shebangs=("python", "python3"),
            frontend=ref("jccs_python.frontend:PythonFrontend"),
        ),
    ),
    primitives=ref("jccs_python.primitives:PRIMITIVES"),
    fixers=ref("jccs_python.fixers:FIXERS"),
    rulesets="rulesets",
    presets="presets",
    config=(
        ConfigKey("line_length", "int", default=79, minimum=40, description="Longest line of a module."),
    ),
    errors=ref("jccs_python.errors"),
    selftest=ref("jccs_python.selftest:cases"),
)
```

| Field        | Required | Meaning                                                                                                 |
|--------------|----------|---------------------------------------------------------------------------------------------------------|
| `name`       | yes      | Addon name; MUST equal the entry point name and the distribution suffix                                 |
| `api`        | yes      | Major version of `jccs_api` the addon is written for (section 8)                                        |
| `title`      | yes      | Display name                                                                                            |
| `summary`    | yes      | One line, shown by `jccs addons` and `--list-presets`                                                   |
| `homepage`   | no       | Project page                                                                                            |
| `issues`     | no       | Where to report bugs; printed with every internal error of the addon (section 9.3)                      |
| `docs_url`   | no       | Rule documentation template with `{category}`, `{name}`, `{code}`, `{id}` (plan 21)                     |
| `languages`  | no       | Languages it provides (plan 20)                                                                         |
| `primitives` | no       | Lazy reference to a sequence of primitive instances (plan 21)                                           |
| `fixers`     | no       | Lazy reference to a sequence of fixer instances (plan 21)                                               |
| `rulesets`   | no       | Package-data directory of rulesets `<set>/ruleset.ini` and `<set>/<category>/<name>.ini` (plan 22)      |
| `presets`    | no       | Package-data directory of preset files `<name>.ini` (plan 21)                                           |
| `config`     | no       | Keys of the `[addon:<name>]` section of `.jccs.ini` (section 7.3)                                       |
| `errors`     | no       | Lazy reference to the module of the addon errors, for `jccs explain` of their codes (section 9)         |
| `selftest`   | no       | Lazy reference to a function returning self-test cases (section 12.3)                                   |
| `requires`   | no       | Other addons it needs, with version constraints (`("cpp>=1.0",)`); loaded first, automatically (ADD-19) |

### 4.2 Lazy references

The manifest MUST be cheap to import: its module MUST NOT import a lexer, a parser, primitives or fixers at module
level. Heavy parts are `ref("module:attribute")` strings, imported only when a command needs them (ADD-07). A
manifest import that takes more than 50 ms is reported by `jccs doctor` (`addons.<name>.startup`).

This keeps the startup rule of plan 01 (P8): `--help`, `--version`, `prompt` and `history` never read entry points;
commands that list addons read the manifests only; only commands that analyse import frontends and primitives.

### 4.3 Validation

`sources/addons/manifest.py:validate_manifest` checks, at load time, in this order (each failure is an
`AddonLoadError` naming the addon, its distribution and version):

1. the object is an `Addon`;
2. `name` matches the entry point name and the distribution `jccs-<name>`, and is not reserved;
3. `api` is supported by the running `jccs_api` (section 8);
4. `requires` are installed and compatible (no cycle); they are loaded automatically, even when the project does
   not list them (ADD-19), and `jccs addons` shows them as `required by <name>`;
5. every language name is new; every file kind pattern is valid;
6. `rulesets`, `presets` exist as package-data directories when given; every ruleset has a `ruleset.ini` (plan 22);
7. `config` keys have valid specs and no duplicate.

References (`ref(...)`) are resolved and checked (types, qualified names, collisions) only when first used: a
broken frontend reference fails the command that needs it, not `jccs addons`, which reports it as `unchecked`
until `jccs addons --check` (section 6.2).

## 5. Discovery and loading

### 5.1 Lifecycle

```text
installed distributions --(entry points, group jccs.addons)--> AddonCandidate (name, distribution, version, value)
        + JCCS_ADDON_PATH directories                         (no import)
        |
        v  filtered by: --no-addons / JCCS_DISABLE_ADDONS, [addons] enable of the project, global [addons] disable
AddonCandidate --(import of the manifest module)--> LoadedAddon (manifest validated)
        |
        v  on demand: frontends, primitives, fixers, rule and preset directories
Registries (plan 21): languages, file kinds, primitives, fixers, rules, presets, config sections, error codes
```

- `sources/addons/discovery.py:find_candidates(env) -> list[AddonCandidate]` reads entry point metadata only
  (`importlib.metadata.entry_points(group="jccs.addons")`), plus `JCCS_ADDON_PATH`.
- `sources/addons/loader.py:load_addons(names, env) -> AddonSet` imports the manifests of the requested names,
  validates them, orders them by `requires`, and builds the registries lazily (ADD-05).
- The candidates are passed through `Services` (field `addon_candidates`), so tests inject their own without
  touching the real environment (ADD-15); the `AddonSet` is built per command from the project
  (`sources/addons/project.py:load_project`).

### 5.2 Which addons a command loads

| Command                         | Addons loaded                                                                              |
|---------------------------------|--------------------------------------------------------------------------------------------|
| `check`, `watch`, `ui`          | the ones enabled by the project (and their `requires`)                                     |
| `rule`, `explain`               | enabled by the project; `explain <package>:<code>` also loads that installed addon         |
| `stats`, `score`, `history`     | none: they read recorded data; rule titles of addons come from the snapshot (section 11.6) |
| `init`                          | every installed addon, manifest only, to list presets; the chosen preset's addon fully     |
| `test`                          | none: the self-test is vanilla (section 12.3)                                              |
| `addons --test`                 | every installed addon (or one), fully (section 12.3)                                       |
| `doctor`                        | every installed addon (section 11.4)                                                       |
| `info --addons`, `jccs addons`  | every installed addon, manifest only (full with `--check`)                                 |
| `--completion`                  | every installed addon, manifest and data directories only (section 11.9)                   |
| `--help`, `--version`, `prompt` | none                                                                                       |
| `update`                        | none imported: entry point and distribution metadata only (section 11.8)                   |

An addon that is installed but not enabled is never imported by `check` (ADD-04): installing an addon does not
change the result of any existing project.

## 6. Commands

### 6.1 Global flag `--no-addons`

`jccs --no-addons <command>` (inherited by every subcommand) loads no addon, like `JCCS_DISABLE_ADDONS=1`. A project
that enables addons is then checked for its vanilla languages only; every skipped language is reported once:

```text
jccs: warning: addons are disabled (--no-addons): python files are not checked (12 files)
```

The run records `addons: disabled` in its reports and is never written to the history (it is not comparable).

### 6.2 `jccs addons`

New subcommand (ADD-09), read-only:

```text
jccs addons [--list | --show <name> | --check [<name>] | --test [<name>]] [--json]
```

| Flag               | Effect                                                                                                                               |
|--------------------|--------------------------------------------------------------------------------------------------------------------------------------|
| `--list`           | Default. Every installed addon: name, version, source (`installed`, `path`), API, state for this project                             |
| `--show <name>`    | One addon: manifest fields, languages and file kinds, primitives, fixers, rules count, presets, config keys, install command         |
| `--check [<name>]` | Full load of every installed addon (or one): references, rule files, presets, examples; exit 3 on a broken addon                     |
| `--test [<name>]`  | Shipped checks of every installed addon (or one): manifest, rule examples, `selftest` cases (section 12.3); exit 84 on a failed case |
| `--json`           | JSON (schema `ADDONS_SCHEMA_VERSION = 1`)                                                                                            |

```text
$ jccs addons
Addons (jccs.addons entry points):
  cpp     1.2.0  installed  api 1  enabled    C++ (Epitech second-year style)
  python  1.0.0  installed  api 1  available  PEP 8 style checks for Python sources.
  broken  0.1.0  installed  api 0  invalid    jccs-broken targets API 0; JCCS 3.0.0 provides API 1
Vanilla languages: c, make.
Enable an addon in .JCCS/.jccs.ini: [addons] enable = python
```

States: `enabled` (listed by the project and loadable), `required` (loaded because an enabled addon requires it),
`available` (installed, not enabled), `missing` (enabled, not installed), `invalid` (manifest refused), `disabled`
(`--no-addons` or global `[addons] disable`).

- `--show`, `--check` and `--test` with a name that is not installed: exit 2 with the names that are, and the install
  command when the name looks like an addon (`jccs-<name>` exists in no environment JCCS can see: same hint).
- `--test` takes `--filter`, `--seed`, `--timeout`, `-f`, `-o` of `jccs test` and prints the same progress and
  summary lines; its ids are `addons/<name>/manifest`, `addons/<name>/rules/<set>/<category>/<rule>/<example>`,
  `addons/<name>/selftest/<case>`.

### 6.3 Changes to existing commands

Every addition of this table and of section 10.6 that changes an output (columns, keys, header lines) appears only
when at least one addon is installed (listings) or enabled (runs), so that vanilla output stays byte-identical
(ADD-13). New flags and values are always accepted.

| Command   | Change                                                                                                                                                                                       |
|-----------|----------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------|
| `check`   | Checks every language of the project (plan 20); reports name addon versions; new section 11.1                                                                                                |
| `rule`    | `--list`/`--search`/`--show` include addon rules (origin column); `--create --language <name>`; `--delete`/`--reset`/`--set` refuse addon rules like built-in ones (copy with `--duplicate`) |
| `explain` | Explains addon rules and addon error codes (`python:E0001`); links follow `docs_url`                                                                                                         |
| `init`    | Lists addon presets (`python:pep8`); writing one enables its addon (section 7.2)                                                                                                             |
| `test`    | Unchanged: vanilla only; addons are tested with `jccs addons --test` (section 12.3)                                                                                                          |
| `ui`      | Project > Addons sub-tab, Rules tree by package and set, `language` filter, `addons off` header tag (ui/08 section 9, ui/10 section 13)                                                      |
| `doctor`  | New group `addons` (section 11.4)                                                                                                                                                            |
| `info`    | `--addons`; `--json` and `--rules-count` gain per-package data; `--check-env` lists addons                                                                                                   |
| `stats`   | `--by language`; rule rows show the qualified id                                                                                                                                             |
| `update`  | Keeps addons; warns when the new JCCS drops the API of an installed addon (section 11.8)                                                                                                     |
| global    | `--no-addons`; `--paths` lists the location of each enabled addon                                                                                                                            |

## 7. Configuration

### 7.1 Principle

Enabling is explicit and per project (ADD-04): the project says which addons it needs, the user decides what is
installed. A repository can never make JCCS run code the user did not install. This replaces the reserved
`kind = plugin` of plan 03 (RULE-02) and the `[plugins]` section proposed by plan 05: both are superseded by
ADD-01 and ADD-04.

### 7.2 Project configuration (schema 3)

`.jccs.ini` schema 3 (plan 05, CFG decisions of 3.0.0, with the `[rulesets]` of plan 22; schema 4 since 3.5.0 adds
`[suppressions]` of plan 25) adds:

```ini
[jccs]
version = 3
# Languages checked; empty: the vanilla languages (c, make) plus every language of the enabled addons.
languages =

[addons]
# Addons this project needs, with optional version constraints. An addon that is not installed stops the run.
enable =
    python>=1.0
    cpp

[addon:python]
# Keys declared by the manifest of jccs-python (section 7.3).
target_version = 3.12

[rulesets]
# Ruleset of each language (plan 22); absent: the default set of the language.
python = pep8

[files]
# Language (or <language>:<kind>, or none) of the files whose kind is ambiguous or unknown (plan 20, section 3.3).
*.h = cpp
scripts/run = python
build/gen/*.c = none
```

| Key or section            | Default          | Effect                                                                                         |
|---------------------------|------------------|------------------------------------------------------------------------------------------------|
| `[jccs] languages`        | empty (auto)     | Languages whose files are checked; `python` alone checks no C at all                           |
| `[addons] enable`         | empty            | Addons loaded for this project, `name` or `name<op>version` (PEP 440 specifiers)               |
| `[addon:<name>]`          | -                | Settings of one enabled addon, validated with the `config` specs of its manifest               |
| `[rulesets] <language>`   | language default | Ruleset of the language (plan 22)                                                              |
| `[files] <glob> = <lang>` | -                | Language (or `<language>:<kind>`, or `none`) of matching files, overriding detection (plan 20) |

Rules:

- `[addon:<name>]` for an addon not in `enable` is an error (unknown section, with the hint to enable it).
- A language in `[jccs] languages` that no loaded package provides is an error naming the addon that provides it
  when it is installed, else the install hint.
- An enabled addon that is not installed: exit 4 (`AddonMissingError`, section 9) with the install command.
- An enabled addon whose version does not match the constraint: exit 4, with installed and required versions.
- `version = 1` and `version = 2` files are refused by 3.0.0 with the migration message of plan 22 (SET-11);
  `jccs init` and `check` write the current schema (`version = 3` in 3.0.0, `version = 4` since 3.5.0).
- No checked language at all (for example `[jccs] languages = python` with `--no-addons`, or the only language's
  addon disabled on the machine): exit 4, `jccs: error: no language to check: python needs the addon python (addons
  are disabled)`, nothing recorded (ADD-23).

### 7.3 Addon settings

The manifest `config` keys use the `ArgumentSpec` types of rule arguments (int, float, bool, str, enum, regex, list,
glob, path, word_set). They are read by the same reader as every other section (typed values, unknown keys with a
suggestion, `path:line:` errors) and handed to the frontend and to primitives through `ProjectView.settings(<addon>)` of
the `CheckRun` (plan 19, section 5.3). The rendered template of a new `.jccs.ini` writes a commented `[addon:<name>]`
block per enabled addon, like the commented `[rule:<id>]` blocks.

### 7.4 Global configuration and environment

| Setting                                        | Effect                                                                                           |
|------------------------------------------------|--------------------------------------------------------------------------------------------------|
| `~/.JCCS-global/config.ini` `[addons] disable` | Addons never loaded on this machine, whatever the projects say (they are reported as `disabled`) |
| `JCCS_DISABLE_ADDONS=1`                        | Same as `--no-addons` for every command                                                          |
| `JCCS_ADDON_PATH`                              | `:`-separated source directories of addons in development (section 3.3)                          |

The global configuration MUST NOT enable an addon: enabling stays a decision of the project, so that two machines
check a project the same way (ADD-04).

### 7.5 Presets

Presets of an addon are named `<addon>:<preset>` (`python:relaxed`, `cpp:core`); vanilla presets keep their bare
names (`epitech`) and accept the `jccs:` prefix (plan 21, REG decisions). A preset of an addon MAY set any key of
`.jccs.ini`, including `[jccs] languages = python` and `[rules] disable = jccs:*`: such a preset checks only its
language and turns the Epitech C coding style off entirely. When `jccs init` writes a preset of an addon, it adds
the addon to `[addons] enable` (and every addon of its `extends` chain).

## 8. Versions and compatibility

| Version                       | Owner   | Rule                                                                                        |
|-------------------------------|---------|---------------------------------------------------------------------------------------------|
| `jccs_api.API_VERSION`        | JCCS    | Major version of the public API; incremented only on a breaking change (plan 19, section 7) |
| `jccs_api.API_REVISION`       | JCCS    | Incremented on additions; an addon MAY require a minimum revision (`api=(1, 3)`)            |
| addon distribution version    | addon   | Free (semantic versioning RECOMMENDED); part of the cache key and of every report           |
| frontend `version`            | addon   | Incremented when the analysis of a language changes (plan 20); part of the cache key        |
| `[addons] enable` constraints | project | PEP 440 specifiers checked at load                                                          |

- JCCS 3.x supports exactly one API major version at a time (API 1, starting with 3.0.0); a manifest with another
  `api` is `invalid`, with a message saying which side to update.
- JCCS MUST keep an API major version for the whole 3.x series once 3.0.0 is out (ADD-08); API 2 can only come with
  JCCS 4.0.0.
- A name deprecated during 3.x keeps working until the last 3.x release and is removed by 4.0.0 (API 2).
- `jccs update` reads the API version of the target release (release notes metadata) and warns before updating when
  an installed addon would become `invalid`. It never imports an addon: it compares the target version with the
  `Requires-Dist` constraint of each addon distribution on `jarbin-c-coding-style` (an API major is tied to a JCCS
  major, ADD-08).

## 9. Errors

### 9.1 Addons define their own errors

An addon MAY define errors; they MUST inherit from the classes of `jccs_api.errors` (plan 19, section 6), which are
the classes of `sources/errors/` re-exported, so that the application reports them like every JCCS error:

```python
from jccs_api import ExitCode
from jccs_api.errors import AddonError


class TargetVersionError(AddonError):
    """The configured target Python version is not supported."""

    code = "python:E0001"
    exit_code = ExitCode.CONFIG
    advice = "Set target_version in [addon:python] to 3.8 or newer."
```

- `AddonError(JccsError)` is the base of addon-defined errors that are not configuration or usage errors. Its
  exit code defaults to `ENVIRONMENT` (4).
- An addon MAY also subclass `ConfigError` (exit 3, `path`/`line`), `UsageError` (exit 2) and
  `ProjectEnvironmentError` (exit 4) directly. It MUST NOT use exit codes `0`, `84`, `10` or `130`, which belong to
  outcomes; `jccs_api` refuses such a subclass at class creation (`InvalidErrorDefinition`, raised in the addon's
  own test suite, never at a user's run).
- Every addon error MAY carry a `code` (`<addon>:<id>`), explained by `jccs explain python:E0001` from the class
  docstring and the optional `advice` attribute.
- The application prefixes messages of addon errors with the addon name:
  `jccs: error: [python] the target version 2.7 is not supported` (ADD-10; not built, section 16).

### 9.2 Errors of the addon system itself

New classes in `sources/errors/addons.py`:

| Class                | Base                      | Exit | Raised when                                                                          |
|----------------------|---------------------------|------|--------------------------------------------------------------------------------------|
| `AddonLoadError`     | `ConfigError`             | 3    | A manifest, reference, rule file, preset or config key of an addon is invalid        |
| `AddonMissingError`  | `ProjectEnvironmentError` | 4    | An enabled addon is not installed, or not in the required version range              |
| `AddonConflictError` | `ConfigError`             | 3    | Two packages provide the same language, file kind claim, qualified name or rule code |
| `AddonApiError`      | `AddonLoadError`          | 3    | The manifest targets an unsupported API version                                      |

Every message names the addon, its distribution, its version and, for files, `path:line`.

### 9.3 Crashes

- A primitive or fixer of an addon that raises is isolated like a vanilla one: a diagnostic `jccs/internal-error`
  whose message names the addon and its version, and whose hint is the `issues` URL of the manifest
  (`sources/explain/internal.py` learns the addon variant).
- A frontend that raises on a file: diagnostic `jccs/analysis-error` on that file (plan 20, section 6.3); the other
  files and languages are still checked; the outcome is `INTERNAL` (1), never masked (plan 06, DIAG-14).
- An unexpected exception elsewhere in addon code (manifest, config reader hooks): `jccs: internal error in addon
  jccs-python 1.0.0: <type>: <message>`, then the `issues` hint, exit 1. With `JCCS_DEBUG=1`, the traceback. Built
  for `validate_settings` (`sources/configs/project.py`); an exception raised while importing the manifest is an
  `AddonLoadError` instead (exit 3, no `issues` hint, `sources/addons/loader.py:import_candidate`, section 16).

## 10. Interactions

### 10.1 With the configuration

`load_project_config` becomes two-phase (plan 05): phase 1 reads `[jccs]` and `[addons]`, the addon set is loaded,
phase 2 validates the whole file with the sections and rule settings the addons declare. `--config`, presets and
the global config follow the same order.

### 10.2 With rules and selection

Addon rules join the catalog with the origin `addon:<name>` (plan 21). Selectors accept qualified names
(`python:pep8/naming/*`, `python:*`, `jccs:*`); `[rule:python:pep8/naming/function_names]` configures one. Rules of
a language not in `[jccs] languages` are dormant: never run, never counted, listed by `rule --list` with the state
`language off` (not built, section 16).

### 10.3 With limits, score and outcome

`[limits]`, `fail_on`, `max_errors` and the score count the findings of every checked language together (one
verdict per run). Per-language limits are not in 3.0.0 (TODO).

### 10.4 With the cache

`sources/cache/fingerprint.py:engine_fingerprint` hashes `sources/` today. In 3.0.0 the fingerprint is
`sha256(vanilla fingerprint, jccs_api fingerprint, for each enabled addon: name, version, hash of its files)`
(ADD-11). Facts and file keys gain the language and the frontend version (plan 20, section 7); the plan signature
holds the `[addon:<name>]` values, `[files]`, `[rulesets]` and the checked languages (plan 05, CFG-24). Enabling or
updating an addon changes the fingerprint, so every file key changes and the whole cache is rebuilt once (the
cache is coarse by design, plan 09).

### 10.5 With history and insights

- Snapshots and history runs record `addons: {name: version}` and the qualified id of every rule.
- `stats` shows a note when the addon set or versions differ between two compared runs (`--since-last`, trends).
- `score` is unchanged (lines of code of every checked language).

### 10.6 With reports

| Format | Addition                                                                                                                                                          |
|--------|-------------------------------------------------------------------------------------------------------------------------------------------------------------------|
| text   | Header line `Addons: python 1.0.0, cpp 1.2.0` when any is enabled; skipped languages with `--no-addons`                                                           |
| JSON   | `tool.addons: [{name, version, api}]`, `run.languages`, `diagnostics[].language`; additive optional keys (`schema_version` 2 in 3.0.0 for plan 22, 3 since 3.5.0) |
| SARIF  | `runs[0].tool.extensions[]` (one per addon: name, version, informationUri, rules of that addon)                                                                   |
| JUnit  | `properties` with one `addon.<name>` per addon                                                                                                                    |
| github | Unchanged annotations; the job summary lists the addons                                                                                                           |
| HTML   | Addons in the header; a language filter beside the severity filter                                                                                                |

### 10.7 With fixes

Fixers of addons go through the same engine, journal and rollback. A safe fix of an addon language is verified by
that language's frontend (plan 20, section 8); a language without a verifier cannot have safe fixes (its fixers
are accepted only with `fix = unsafe`).

## 11. Command details

### 11.1 `check`

1. Read `[jccs]` and `[addons]`; build the `AddonSet` (section 5).
2. Build the registries (plan 21) and the catalog; validate the rest of the configuration.
3. Discover files; assign each file to a language (plan 20, section 4); keep the files of `[jccs] languages`.
4. Analyse per language (frontends), run the plan, compute the outcome (one verdict).
5. Report, record history (with the addon versions), update the cache.

### 11.2 `rule`

- `--list` gains the columns `package` and `language`; `--category` accepts `python:naming`.
- `--create <category> <name> --language <lang>` writes a schema 4 rule with `language =` set; custom rules of an
  addon language need the addon enabled.
- `--validate` loads the enabled addons so that their primitives are known.

### 11.3 `explain`

Resolves `PYPEP8-N801`, `python:pep8/naming/class_names`, `python:E0001` (addon error codes). The rationale, advice and
examples come from the addon rule file; the link from `docs_url` of the manifest (or the rule's own `docs_url`).

### 11.4 `doctor`

New group `addons` (`DoctorGroup.ADDONS`), checks run for every installed addon:

| ID                       | Checks                                                                   | Status on failure |
|--------------------------|--------------------------------------------------------------------------|-------------------|
| `addons.<name>.manifest` | Manifest loads and validates                                             | error             |
| `addons.<name>.api`      | API version supported                                                    | error             |
| `addons.<name>.startup`  | Manifest import time under 50 ms                                         | warning           |
| `addons.<name>.requires` | The addon's `jarbin-c-coding-style` range holds the running JCCS         | error             |
| `addons.<name>.copies`   | One distribution of the addon in the running Python                      | warning           |
| `addons.project`         | Every addon enabled by the project is installed and in range             | error             |
| `environment.addons`     | `JCCS_ADDON_PATH` and `JCCS_DISABLE_ADDONS` unset (development settings) | warning           |

`addons.path` became `environment.addons` in 3.6.0 (plan 29, DOCTOR-07), which also added `.requires` and `.copies`.
`doctor --fix` never removes an addon; since 3.6.0 it installs a missing or broken one only after a question of its
own (R2, plan 29 DOCTOR-03, which supersedes the package part of SETUP-17).

### 11.5 `info`

`info --addons` prints one line per installed addon (`name version state api`); `info --json` gains `addons`;
`info --rules-count` gains `by_package`; `info --check-env` prints `check_env.addon.<name>=ok|invalid|missing`.

### 11.6 `stats`, `score`, `history`

They read recorded data and load no addon. The snapshot keeps the title, code and language of every rule, so
rules of an addon uninstalled since the check are still shown. `stats --by language` is new (plan 13).

### 11.7 `init`

The wizard lists the presets of every installed addon after the vanilla ones
(`Preset (none, epitech, gnu, linux, python:pep8, python:relaxed) [epitech]`). Writing `python:pep8` writes
`[addons] enable = python` and the preset content. `--list-presets` shows the source `addon:python`.

### 11.8 `update`

- pipx: before installing, list the injected `jccs-*` distributions and their versions from the pipx venv
  metadata; install the target with `pipx install --force` (needed for `--pin` and `--rollback`, and to keep the
  `[ui]` extra); then `pipx inject` every listed addon again, at the same version when it still satisfies its
  constraint on JCCS, else the newest compatible one. A failed re-inject does not undo the update: it is reported
  with the exact command to run (ADD-22).
- uv tool: reinstall with every `--with jccs-<name>` of the installed addons.
- pip venv and git checkout: addons stay in the environment; JCCS warns if an installed addon declares
  `jarbin-c-coding-style<NEW` (dependency conflict).
- Before updating, the target release is compared with the `Requires-Dist` constraint of every installed addon on
  `jarbin-c-coding-style` (section 8), from distribution metadata, without importing addon code.

### 11.9 Completion

Completion scripts stay static. `jccs --completion <shell>` embeds the rule names, categories, codes and presets of
every installed addon at generation time (manifest import and data directories only; no frontend, primitive or
fixer import), and `jccs doctor`
reports the script as stale when the installed addons changed (the header gains the list of addons it was made
with).

## 12. Tests

### 12.1 Tests of JCCS

| Group (new)   | Content                                                                                                                                  |
|---------------|------------------------------------------------------------------------------------------------------------------------------------------|
| `API`         | `jccs_api` surface snapshot (every exported name), no `sources` type leaks, error base classes                                           |
| `ADDONS`      | discovery (fake distributions), manifest validation, activation, `requires`, conflicts, `--no-addons`, global disable, `JCCS_ADDON_PATH` |
| `LANG`        | frontend contract on C and Make, file assignment, `[files]`, multi-language projects (plan 20)                                           |
| `APPLICATION` | `jccs addons`, `check` with the sample addon, `init` with addon presets, doctor and info output                                          |

- JCCS tests never use the real environment: they build an `AddonSet` from the official addons of `addons/` with
  `sources/addons/testing.py:fixture_addons(*names)` (ADD-15), or point `JCCS_ADDON_PATH` to `addons/`.
- `addons/jccs-sample/` is a complete addon (language `sample`, files `*.smp`, a tiny frontend, two primitives, one
  fixer, two rulesets with five rules and their examples, two presets, one config key, one error, two self-test
  cases). It is the template of real addons and the fixture of JCCS tests (ADD-12); it is never published.
- Tests of the install path build the sample locally into a temporary virtual environment (wheel of JCCS and of the
  sample), then exercise `pipx inject`-like layouts and the re-inject of `update` against that environment.
- Every existing test keeps passing without any addon (vanilla behaviour unchanged, with qualified rule IDs).

### 12.2 Tests of an addon

An addon has its own JarTest suite in its own repository, with the layout of JCCS (`tests/__main__.py`,
`tests/JT/JT_<AREA>.py`) and the helpers of `jccs_api.testing` (plan 19, section 8):

| Helper                                        | Checks                                                                                  |
|-----------------------------------------------|-----------------------------------------------------------------------------------------|
| `check_manifest(ADDON)`                       | Manifest validation, references import, no `sources` import                             |
| `check_rules(ADDON)`                          | Every rule file loads; every example passes (good: none, bad: expect)                   |
| `check_primitives(ADDON)` / `check_fixers`    | Contracts: kinds qualified, parameters valid, purity, fixer idempotence on the examples |
| `check_frontend(language, samples)`           | Lossless tokens, positions, error tolerance on broken input                             |
| `run_check(files, config, addons=(ADDON,))`   | In-memory `jccs check`, returns the report (diagnostics, outcome)                       |
| `JarTest` group `addon_contract_suite(ADDON)` | All of the above, ready to `fetch()` in the addon's `tests/__main__.py`                 |

The addon template (`addons/jccs-sample/`) ships such a suite; `jccs_api.testing` is part of the API (section 8)
so addon suites keep working across JCCS 3.x.

In this repository, `make tests` runs the JCCS suite, then the suite of each official addon (`addons/<name>/tests`)
in its own process with the addon on the module path, as `JCCS_ADDON_PATH` does; `make tests-addons` runs the addon
suites only. A failure in any suite fails `make tests` (ADD-21). Built: `make tests-addons` and the workflow
`.github/workflows/tests-addons.yml`; `make tests` runs the JCCS suite only (section 16).

### 12.3 Self-test and `jccs addons --test`

`jccs test` stays the self-test of vanilla JCCS: it never loads an addon.

`jccs addons --test [<name>]` runs, for every installed addon (or the named one), the checks the addon ships with
its distribution (its `tests/` folder is not installed):

- `addons/<name>/manifest`: the manifest validates and every reference imports;
- `addons/<name>/rules/<set>/<category>/<rule>/<example>`: the rule examples of the addon;
- `addons/<name>/selftest/<case>`: the cases returned by the manifest `selftest` function (`SelfTestCase` of
  `jccs_api.testing`: id, description, callable raising `AssertionError` on failure).

It reuses the runner, the output and the flags of `jccs test` (`--filter`, `--seed`, `--timeout`, `-f`, `-o`,
`--list`); a failing case exits 84 and never stops the other cases (ADD-21). The UI runs it from Project > Addons.

## 13. Documentation

| Audience        | Pages                                                                                                                                                                                                                                                                                                                              |
|-----------------|------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------|
| Users           | `docs/guides/addons.md` (install, enable, list, test, presets, troubleshooting), `docs/guides/selecting-rules.md` (section "Choose a ruleset") and `docs/guides/migrating-to-3.md` (plan 22), `docs/reference/configuration-file.md` (`[addons]`, `[addon:*]`, `[files]`, `languages`), `docs/reference/cli/addons.md` (generated) |
| Addon authors   | `docs/addons/README.md`, `docs/addons/writing-an-addon.md` (step by step from the sample), `docs/addons/manifest.md`, `docs/addons/frontend.md`, `docs/addons/primitives-and-fixers.md`, `docs/addons/testing.md`, `docs/reference/api/` (generated from `jccs_api` docstrings)                                                    |
| JCCS developers | `devs/docs/sources/addons.md`, `devs/docs/jccs_api.md`, `devs/docs/howto/add-language-frontend.md`, `devs/docs/tests.md` (groups `API`, `ADDONS`, `LANG`)                                                                                                                                                                          |

Addon rule documentation is published by the addon; `scripts/generate_docs.py` gains a reusable entry
(`jccs_api.docs.generate_rule_pages(ADDON, output)`) that addons call to produce pages in the JCCS format.

## 14. Delivery

| Step | Content                                                                                    | Plans  | User-visible           |
|------|--------------------------------------------------------------------------------------------|--------|------------------------|
| 1    | Language frontend interface; C and Make behind it; open file kinds; generic analysis model | 20     | no                     |
| 2    | Registries with qualified names (vanilla only); rule schema 4; preset and rule origins     | 21     | rule schema 4 accepted |
| 2b   | Rulesets: `sources/rules/sets/epitech/`, qualified IDs, selection, migration refusals      | 22     | yes (breaking)         |
| 2c   | Vanilla rulesets `linux` and `gnu`, their presets and rule pages                           | 22     | yes                    |
| 3    | `jccs_api` package, errors, test kit                                                       | 19     | API published          |
| 4    | Discovery, manifest, activation, config schema 3, `--no-addons`, `jccs addons`             | 18, 05 | yes                    |
| 5    | Interactions: reports, cache, history, doctor, info, update, completion, `init`, `test`    | 18     | yes                    |
| 6    | `addons/jccs-sample/`, `jccs addons --test`, `make tests-addons`, addon documentation      | 18, 19 | yes                    |

Each step leaves `make tests` and `jccs test` green; from step 2b on, vanilla outputs differ from 2.2.0 only by the
qualified rule IDs (ADD-13).

## 15. Decisions

| ID       | Topic               | Decision                                                                                                                                                                                   | Status      |
|----------|---------------------|--------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------|-------------|
| `ADD-01` | Extension mechanism | Addons are pip distributions found through the entry point group `jccs.addons`; supersedes `kind = plugin` (RULE-02) and `[plugins]` (plan 05)                                             | implemented |
| `ADD-02` | Naming              | Distribution `jccs-<name>`, entry point `<name>`, package prefix `<name>:` in every qualified name                                                                                         | implemented |
| `ADD-03` | Reserved names      | `jccs`, `project`, `none`, `all`, `any`, `other`, `language`, `c`, `h`, `make`, and names of vanilla languages, can never be addon names (they are keywords, aliases or selector prefixes) | implemented |
| `ADD-04` | Activation          | Explicit per project in `[addons] enable`; installed alone changes nothing; global config can only disable                                                                                 | implemented |
| `ADD-05` | Loading             | Entry point metadata first, manifest import second, heavy parts through lazy references; registries built once per command                                                                 | implemented |
| `ADD-06` | Public API          | Addons import only `jccs_api`, a second top-level package of the same distribution (plan 19)                                                                                               | implemented |
| `ADD-07` | Manifest cost       | The manifest module must import nothing heavy; `doctor` warns over 50 ms                                                                                                                   | implemented |
| `ADD-08` | Compatibility       | One API major version per JCCS major version; additions bump `API_REVISION`                                                                                                                | implemented |
| `ADD-09` | Inspection command  | `jccs addons` (`--list`, `--show`, `--check`, `--json`), read-only                                                                                                                         | implemented |
| `ADD-10` | Addon errors        | Inherit from `jccs_api.errors` (re-exports of `JccsError` and its families); outcome exit codes forbidden; messages prefixed `[<addon>]`                                                   | partial     |
| `ADD-11` | Cache               | Fingerprint includes `jccs_api` and each enabled addon (name, version, files); keys include language and frontend version                                                                  | implemented |
| `ADD-12` | Sample addon        | `addons/jccs-sample/` is the test fixture and the template of real addons; never published to PyPI; tests build it locally                                                                 | implemented |
| `ADD-13` | Vanilla stability   | Without addons and with the `epitech` set, diagnostics, codes, outcomes and exit codes of 2.2.0 are unchanged; only rule IDs are qualified (plan 22)                                       | implemented |
| `ADD-14` | Scope of 3.0.0      | Languages, primitives, rules, fixers, presets, config sections, errors, self-tests; no formats, no subcommands, no installer                                                               | implemented |
| `ADD-15` | Test isolation      | The addon candidates are injected through `Services` (`addon_candidates`); JCCS tests never read the real entry points                                                                     | implemented |
| `ADD-16` | Kill switch         | `--no-addons` and `JCCS_DISABLE_ADDONS=1`; skipped languages are warned, the run is not recorded                                                                                           | implemented |
| `ADD-17` | Development         | `JCCS_ADDON_PATH` loads addons from source directories; `doctor` warns when set                                                                                                            | implemented |
| `ADD-18` | Missing addon       | An enabled addon not installed (or out of range) stops `check` with exit 4 and the install command                                                                                         | implemented |
| `ADD-19` | Requires            | Addons required by an enabled addon are loaded automatically (state `required`); the project lists only what it uses directly                                                              | implemented |
| `ADD-20` | Official addons     | Maintained in `addons/<name>/` of this repository, each its own distribution, version and CHANGELOG, released independently                                                                | implemented |
| `ADD-21` | Addon tests         | `jccs addons --test [<name>]` runs the shipped checks; `jccs test` stays vanilla; `make tests` also runs every official addon suite in its own process (`make tests-addons`)               | partial     |
| `ADD-22` | Update and pipx     | `update` lists injected addons, installs with `--force`, then re-injects them; a failed re-inject is reported with its command                                                             | implemented |
| `ADD-23` | No language         | A run with no language left to check exits 4 and records nothing                                                                                                                           | implemented |
| `ADD-24` | Enable sources      | `[addons] enable` names installed distributions only, never a URL or a path (`JCCS_ADDON_PATH` covers development)                                                                         | implemented |

## 16. Invariants and limits

INVARIANT: an addon that is installed but not enabled by the project is never imported by `check`
           (`JT_ADDONS_JCCS_Loader:JT_loader_enable`).
INVARIANT: without addons and with the `epitech` set, every command gives the 2.2.0 results; only rule IDs are
           qualified (`JT_APPLICATION_*`, IDs updated).
INVARIANT: no command imports addon code for `--help`, `--version`, `prompt`, `history`, `update`: none of them
           calls `sources/addons/discovery.py:find_candidates` (`update` reads distribution metadata only).
INVARIANT: addon code never runs from repository content alone: enabling needs an installed distribution chosen by
           the user.
INVARIANT: every error raised by addon code reaches the user as a `jccs: error:` message or a diagnostic naming the
           addon; never as a bare traceback.
LIMIT:     an addon runs with the full rights of the user; JCCS does not sandbox it (like pytest plugins).
LIMIT:     completion scripts list the addons installed when the script was generated.
LIMIT:     the cache is invalidated entirely when the addon set or an addon version changes.
TODO:      per-language `[limits]` (not in 3.0.0).
TODO:      `jccs addons install` (out of scope, ADD-14).
TODO:      the `[<addon>]` prefix of addon error messages (ADD-10): `sources/application.py` prints them unprefixed.
TODO:      an exception raised while importing a manifest is an `AddonLoadError` (exit 3) without the `issues` hint;
           section 9.3 wants an internal error (exit 1) with it (ADD-10, `sources/addons/loader.py:import_candidate`).
TODO:      `make tests` does not run the official addon suites: `make tests-addons` and `tests-addons.yml` do (ADD-21).
TODO:      `--paths` does not list the location of each enabled addon (section 6.3,
           `sources/configs/project.py:project_paths`).
TODO:      `rule --list` has no `language off` state for the rules of a language that is not checked (section 10.2).
TODO:      `devs/docs/howto/add-language-frontend.md` (section 13); the addon author pages of `docs/addons/` cover it.
TODO:      a startup test that `--help`, `--version`, `prompt`, `history` and `update` import no addon module
           (`JT_info_startup` covers `info` only).

## 17. Open questions

None: the questions of the first version of this plan were decided on 2026-12-10 (ADD-19 to ADD-24, `jccs-cpp` stays
an addon, per-language limits stay a TODO). The plans of `jccs-cpp`, `jccs-python` and `jccs-typescript` hold their
own questions (plans 24, 23 and 27).
