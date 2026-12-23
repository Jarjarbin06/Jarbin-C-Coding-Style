# addons

Code:    sources/addons/, sources/subcommands/addons/, sources/errors/addons.py, sources/services.py
Plans:   devs/plans/18-addon-system.md, devs/plans/19-public-api.md, devs/plans/20-language-frontends.md,
         devs/plans/21-extension-registries.md, devs/plans/22-rulesets.md, devs/plans/05-configuration-system.md,
         devs/plans/37-hardening.md
Checked: 2026-12-23

The addon loader: discovery of the installed and path addons, validation of their manifests, the `AddonSet` that
extends the registries of a run, the two-phase loading of a project, and `jccs addons`.

## 1. Responsibility

`sources/addons/` turns the `jccs.addons` entry points of the Python environment, and the source directories of
`JCCS_ADDON_PATH`, into the addons of one run (plan 18 §5):

- find candidates from metadata only, without importing addon code (`discovery.py`);
- parse PEP 440 requirements and versions (`versions.py`), validate a manifest (`manifest.py`);
- load the addons a project enables and the addons they require, in dependency order (`loader.py`);
- hold the loaded addons and build, on first use, the registries they extend (`addon_set.py`);
- load a project in two phases and decide the checked languages (`project.py`);
- inspect any installed addon for `jccs addons` (`inspection.py`), and print the install command of an addon for the
  install method of the running JCCS (`install.py`);
- run the examples of addon rules with the addon registries (`examples.py`), build the tests of `jccs addons --test`
  (`selftest.py`), and give JCCS tests the official addons of `addons/` (`testing.py`).

It does not run checks, read rule files or render output: the engine, the rule loader and
`sources/subcommands/addons/` consume an `AddonSet`.

| Import                                      | Why                                                                           |
|---------------------------------------------|-------------------------------------------------------------------------------|
| `jccs_api`                                  | `Addon`, `LazyRef`, `RESERVED_NAMES`, `API_VERSION`, `API_REVISION`           |
| `sources/registries/registry.py`            | `Registry`; `BUILTIN_PACKAGE` (constants) for the qualified names             |
| `sources/languages/`                        | `KindRegistry`, `VANILLA_KINDS`, `LanguageRegistry`, the C and Make frontends |
| `sources/rules/primitives/`, `fixers/`      | Vanilla primitive registry and fixer names, `Primitive` and `Fixer` types     |
| `sources/configs/project.py`                | `load_project_config`, `load_project_config_file`, `load_global_config`       |
| `sources/integrations/update/installers.py` | `detect_install` (`install.py`)                                               |
| `sources/errors/`                           | `AddonLoadError`, `AddonApiError`, `AddonConflictError`, `AddonMissingError`  |

- `sources/addons/` is the only package of `sources` that imports `jccs_api` (`JT_sources_never_imports_jccs_api`).
- Heavy imports (`jccs_api`, frontends, registries, configs) are made inside functions, so that importing
  `sources.addons` stays cheap.

## 2. Files

| File            | Holds                                                                                                                                        |
|-----------------|----------------------------------------------------------------------------------------------------------------------------------------------|
| `versions.py`   | `Version`, `parse_version`, `Specifier`, `Requirement`, `parse_requirement`                                                                  |
| `discovery.py`  | `AddonCandidate`, `ManifestCandidate`, `manifest_candidate`, `find_candidates`, `installed_candidates`, `path_candidates`, `addons_disabled` |
| `manifest.py`   | `validate_manifest`, `check_api`                                                                                                             |
| `install.py`    | `install_command`                                                                                                                            |
| `addon_set.py`  | `LoadedAddon`, `AddonSet`, `EMPTY_ADDONS`, `resolve_reference`                                                                               |
| `loader.py`     | `parse_requirements`, `import_candidate`, `load_addons`, `AddonStatus`, `addon_statuses`, `run_disabled`                                     |
| `project.py`    | `load_project`, `project_addons`, `machine_disabled`, `disabled_reason`, `checked_languages`, `CheckedLanguages`                             |
| `inspection.py` | `check_candidate`, `api_text`, `peek_manifest`, `ruleset_names`, `preset_files`, `rule_count`                                                |
| `examples.py`   | `run_addon_example`, `run_addon_rule_examples`, `default_settings`                                                                           |
| `selftest.py`   | `addon_test_cases`, `ADDONS_SUITE`: the tests of `jccs addons --test`                                                                        |
| `testing.py`    | `fixture_addons`, `fixture_addon_set`, `official_addon_names`, `OFFICIAL_ADDONS_DIRECTORY` (JCCS tests only)                                 |

`sources/subcommands/addons/` holds the command: `command.py` (`AddonsCommand`), `handler.py` (`run_addons`,
`AddonsContext`, `_run_tests`), `render.py` (text and JSON of `--list`, `--show`, `--check`, `render_test_empty`). See
`devs/docs/sources/subcommands.md`.

## 3. Data flow

```text
importlib.metadata entry points (group jccs.addons)     JCCS_ADDON_PATH directories (pyproject.toml)
  -> discovery.py:installed_candidates                   -> discovery.py:path_candidates
  -> discovery.py:find_candidates                         path first, then installed; first name wins; sorted
  -> services.py:Services.candidates                      injected addon_candidates (tests), else find_candidates
       |
jccs.ini, first phase (addons=None)
  -> configs/project.py:load_project_config              [addons] enable kept as normalised requirements
  -> addons/project.py:project_addons                    disabled -> AddonSet(disabled=True, skipped=...)
                                                         no requirement -> EMPTY_ADDONS (no discovery)
  -> addons/loader.py:load_addons                        requires first, cycles, versions, global [addons] disable
       -> loader.py:import_candidate -> manifest.py:validate_manifest
  -> addons/addon_set.py:AddonSet                        nothing resolved yet
jccs.ini, second phase (addons=AddonSet)
  -> configs/project.py:load_project_config              [addon:<name>] typed, languages and kinds checked
  -> addons/project.py:checked_languages                 [jccs] languages or every loaded language
       |
  -> AddonSet.kinds, .languages, .primitives, .fixers, .fixer_names, .fixer_languages, .ruleset_folders(), .config_keys()
  -> rules/catalog.py:RuleCatalog.load(addons=)          addon rulesets, reader_registries
  -> engine/plan.py:build_plan(primitives=, languages=)  rules of other languages never bound
  -> engine/api.py:check_project                         file kinds, frontends, cache run_fingerprint(addons)
```

`addons/project.py:load_project` is the entry of every command that checks or explains: `engine/api.py:check_project`
(`check`, `watch`, the jobs of `ui`), `subcommands/rule/handler.py` and `explain/build.py`.

### 3.1 Discovery

- `installed_candidates` reads `importlib.metadata.entry_points(group=ADDON_ENTRY_POINT_GROUP)` and never imports the
  value. The distribution name MUST normalise to `jccs-<entry point name>` and the value MUST name a module
  (`_check_names`); otherwise the candidate carries a `problem` and is refused at import.
- `path_candidates` reads `pyproject.toml` of each `:`-separated directory (relative ones from `cwd`): the name and
  version of `[project]` and every entry of `[project.entry-points."jccs.addons"]`. A directory without a readable
  file or without the table gives a refused candidate named after the directory.
- `AddonCandidate.import_manifest` puts the directory of a path addon (or its `src/`) at the front of `sys.path`,
  imports the module and walks the dotted attribute.
- `addons_disabled(env)`: `JCCS_DISABLE_ADDONS` set to anything but `FALSE_VALUES` (`""`, `0`, `false`, `no`, `off`,
  any case). `loader.py:run_disabled` adds `--no-addons`.

### 3.2 Loading

`load_addons(requirements, candidates, disabled=, machine_disabled=, supported=)` visits each requirement
depth-first:

1. a name already on the stack raises `AddonLoadError` (`The addons require each other: a -> b -> a.`);
2. a name of the global `[addons] disable` is recorded in `skipped` and not loaded;
3. a name without candidate, or whose version the requirement refuses, raises `AddonMissingError` with
   `install_command` in the hint (`_missing`), naming the requiring addon when there is one;
4. `import_candidate` imports the manifest (any exception becomes `AddonLoadError` naming the distribution) and
   `validate_manifest` checks it: an `Addon`, the entry point name, not reserved, the API (`check_api`), the
   `rulesets` and `presets` package-data folders, a `ruleset.ini` in every ruleset folder;
5. the `requires` of the manifest are visited first, then the addon is appended: `ENABLED` when the project lists
   it, `REQUIRED` otherwise, with `required_by`.

`addon_statuses` gives the state of every candidate and requirement for `jccs addons` without loading anything fully
and without raising for one broken addon: `enabled`, `required`, `available`, `missing` (not installed, or out of
range), `invalid` (refused at import or validation), `disabled` (`AddonState`).

### 3.3 AddonSet

`AddonSet(addons, disabled=, skipped=)` keeps the `LoadedAddon`s in dependency order. Its registries are
`cached_property`s, built on first use:

| Member                     | Builds                                                                                                                                                                       | Raises                                            |
|----------------------------|------------------------------------------------------------------------------------------------------------------------------------------------------------------------------|---------------------------------------------------|
| `kinds`                    | `KindRegistry` of `VANILLA_KINDS` plus every `Language.kind_specs`                                                                                                           | `AddonConflictError` (language, claim)            |
| `languages`                | `LanguageRegistry` of the C, Make and addon frontends (`LazyRef` resolved, name checked), with a `LanguageOrigin` (addon, version, issues, project files) per addon language | `AddonLoadError`, `AddonConflictError`            |
| `primitives`               | Copy of the vanilla primitive registry plus `<addon>:<kind>` entries, frozen                                                                                                 | `AddonLoadError`                                  |
| `fixers`                   | `<addon>:<kind>` -> fixer instance                                                                                                                                           | `AddonLoadError`                                  |
| `fixer_names`              | Copy of the vanilla fixer-name registry plus the addon fixer names, frozen                                                                                                   | -                                                 |
| `fixer_languages`          | Languages of every fixer by `fix.kind` name: `VANILLA_FIXER_LANGUAGES` plus each addon fixer's `languages` (the addon's languages when empty, REG-11)                        | `AddonLoadError` (through `fixers`)               |
| `ruleset_folders`          | `(addon, folder)` of every `<rulesets>/<set>/`                                                                                                                               | -                                                 |
| `preset_directories`       | `(addon, directory)` of every `presets` folder                                                                                                                               | -                                                 |
| `config_keys(name)`        | `ArgumentSpec`s of the manifest `config` of one addon                                                                                                                        | -                                                 |
| `settings_validator(name)` | The function of the manifest `validate_settings` (resolved on each call), None without one; called by `configs/project.py:_validate_addon_settings`                          | `AddonLoadError` (broken reference, not callable) |

Without addons, `primitives` and `fixer_names` return the frozen vanilla registries themselves. `EMPTY_ADDONS` is the
set of a run without addons. Other members: `names`, `packages` (`jccs` then the addon names), `versions`,
`addon_languages`, `language_owner`, `get`.

### 3.4 Project and checked languages

- `project_addons(config, services, no_addons=)`: disabled for the run gives `AddonSet((), disabled=True,
  skipped=<enabled names>)`; no requirement gives `EMPTY_ADDONS` without calling `Services.candidates`; else
  `load_addons` with `machine_disabled(env)` (global `[addons] disable`, empty when the global config is broken).
- `load_project(directory, services, config_file=, no_addons=)` returns `(ProjectConfig, AddonSet)`: phase 1 without
  addons, `project_addons`, phase 2 bound (`devs/docs/sources/configs.md` §6.13).
- `disabled_reason` names the cause for messages: `--no-addons`, `JCCS_DISABLE_ADDONS`, or
  `[addons] disable of the global config`.
- `checked_languages(config, addons, reason)` keeps the languages of `[jccs] languages` (or every vanilla and loaded
  language) that a loaded package provides; the others are `skipped` (the warning of `check`). Without
  `[jccs] languages` and with addons disabled (`reason` given), the names of `AddonSet.skipped` that are official
  addon languages (`sources/constants.py:OFFICIAL_ADDON_LANGUAGES`: `python`, `cpp`, `typescript`) are skipped too,
  so the text and JSON reports name them; `sources/engine/api.py:_unchecked_files` counts their files by the suffixes
  of that mapping. None left raises `ProjectEnvironmentError` (exit `4`, ADD-23) with a hint that depends on the
  reason.

### 3.5 Inspection

`check_candidate(candidate, candidates)` is `jccs addons --check`: import and validate, check the `requires` against the
candidates, then build a one-addon `AddonSet` and touch `kinds`, `languages` (and each `vocabulary` reference),
`primitives`, `fixers`, the `errors` and `selftest` references, `settings_validator` (stage `validate_settings`), every
rule file (`jccs_api._rulesets.package_rules`) and every preset (`parse_preset_text`). It returns the first problem
prefixed with the stage, or `None`; nothing is kept. `peek_manifest` imports without validation, to show the API of an
invalid addon.

`package_rules(manifest, addons)` reads the rules of an addon with the registries of the given `AddonSet` (its own
languages, kinds, primitives and fixer names, through `load_ruleset(..., languages)` and `load_rule_file(addons=)`),
so that a ruleset may belong to a language of the addon.

### 3.6 Rule examples of addons

`engine/examples.py:run_example` runs a vanilla rule only (vanilla languages, primitives and fixers).
`examples.py:run_addon_example(rule, example, addons, rulesets)` is the same algorithm with the registries of an
`AddonSet`:

```text
example files
  -> analysis/project.py:build_project_context(languages=addons.languages, addon_settings=default_settings(addons))
  -> rules/catalog.py:RuleCatalog([rule], rulesets, addons=addons)
  -> engine/plan.py:build_plan(only=(rule.id,), primitives=addons.primitives)
  -> engine/runner.py:run_plan                              expect compared, crashes reported
  -> fixers/engine.py:fix_project(analysis=...)             fixpoint, no rejected fix, idempotent
```

`default_settings` gives every `[addon:<name>]` key its manifest default, as a project without the section would.
Without addons, `run_addon_example` is `run_example`.

### 3.7 `jccs addons --test`

`selftest.py:addon_test_cases(candidate, candidates)` builds the tests of one addon (plan 18 §12.3), in order:

| ID                                                      | Runs                                                                                       |
|---------------------------------------------------------|--------------------------------------------------------------------------------------------|
| `addons/<name>/manifest`                                | `inspection.py:check_candidate`, then `jccs_api.testing.check_manifest`                    |
| `addons/<name>/rules/<set>/<category>/<rule>/<example>` | `run_addon_example`, the addon and its `requires` loaded by `load_addons`                  |
| `addons/<name>/native/<language>/<tool>/<n>`            | `_native_test`: one `NativeExample` of a native suppression form, numbered from 1 per tool |
| `addons/<name>/selftest/<case id>`                      | `SelfTestCase.run` of the manifest `selftest` function, through `runner.py:plain_call`     |

- A manifest that cannot be imported gives the failing `manifest` test only.
- A native example passes when `diagnostics/directives.py:read_native_comment` gives its own form (not an earlier
  one) and the names it reads resolve to the example's codes: the `names` tables of the tool's forms, then the codes
  and aliases of the language's rules in the addon catalog. The example of a `TRAILING` form is read after code.
- Rules that cannot be loaded give one failing `addons/<name>/rules` test; a `selftest` function that raises gives
  one `addons/<name>/selftest` error.
- The tests are `TestCase`s of the suite `addons`. `subcommands/addons/handler.py:_run_tests` collects them for every
  candidate (or the operand), skips the addons of the global `[addons] disable` with a notice, and hands them to
  `subcommands/test/handler.py:run_test_cases`: the runner, flags and output of `jccs test`.

### 3.8 Fixtures of JCCS tests

`testing.py` reads the official addons of the repository (`addons/jccs-<name>/` with a `pyproject.toml`, ADD-20):

- `fixture_addons(*names)` gives their path candidates, as `JCCS_ADDON_PATH` would; tests inject them through
  `Services(addon_candidates=...)` (ADD-15). An unknown name raises `ValueError`.
- `fixture_addon_set(*names)` loads them with `load_addons`, as a project enabling them would.

`discovery.py:manifest_candidate(manifest)` wraps a manifest object already imported (`ManifestCandidate`, whose
`import_manifest` returns it): `jccs_api.testing` runs addons given as objects this way, never reading entry points.

## 4. Extension points

| To add                           | Where                                                                                         |
|----------------------------------|-----------------------------------------------------------------------------------------------|
| A registry contributed by addons | A `cached_property` of `AddonSet`, built from a manifest field; touch it in `check_candidate` |
| A manifest check at load         | `manifest.py:validate_manifest` (cheap, no lazy reference resolved)                           |
| An addon state                   | `sources/enums.py:AddonState`, `loader.py:addon_statuses`, `subcommands/addons/render.py`     |
| An install method                | `install.py:install_command`, from `integrations/update/installers.py:detect_install`         |

Tests inject candidates through `Services(addon_candidates=...)` and build path addons with
`tests/JT/ADDONS/sandbox.py` (`devs/docs/tests.md` §5.11).

## 5. Invariants and limits

INVARIANT: a project without `[addons] enable` never discovers nor imports an addon (`project.py:project_addons`).
INVARIANT: an installed addon that a project does not enable is never imported by `check` (ADD-04,
`loader.py:load_addons` imports the requested names only).
INVARIANT: no lazy reference is resolved by `load_addons` nor `addon_statuses`; registries resolve them on first use.
INVARIANT: required addons come before the addons that need them in `AddonSet.addons`
(`JT_ADDONS_JCCS_Loader:JT_loader_requires`).
INVARIANT: a `JCCS_ADDON_PATH` addon shadows an installed addon of the same name
(`JT_ADDONS_JCCS_Discovery:JT_discovery_path_shadows_installed`).
INVARIANT: two addons providing one language, or claiming one file pattern with the same strength, raise
`AddonConflictError` (`JT_ADDONS_JCCS_AddonSet:JT_set_kind_conflicts`).
LIMIT:     `AddonSet` is built per command from the project, not once per process: `Services` carries candidates
(`addon_candidates`), not an `AddonSet` as plan 18 §5.1 describes.
LIMIT:     `[addons] enable` cannot hold a comma inside a constraint (`devs/docs/sources/configs.md` §6.13).
LIMIT:     with addons disabled, a `[rulesets]` entry that selects an addon ruleset of a vanilla language
(`make = fake:fakeset`) is refused (exit `3`) instead of ignored.
LIMIT:     `jccs rule --validate <path>` reads the rule file without the project's addons: an addon language or
primitive is unknown there.
LIMIT:     an unknown qualified primitive (`fake:nope`) lists only the vanilla primitives in its hint.
LIMIT:     with addons disabled, only the official addons are listed as skipped languages: the language of a third-party
addon is unknown without importing it (`project.py:checked_languages`, `OFFICIAL_ADDON_LANGUAGES`).
INVARIANT: an unknown language in `--ruleset` or `[rulesets]` gets the hint that an addon language needs its addon in
`[addons] enable` (`sources/rules/rulesets.py:parse_ruleset_values`).
INVARIANT: every example of the sample addon passes with its registries (`JT_ADDONS_JCCS_Fixtures:JT_sample_examples`).
LIMIT:     `run_addon_example` duplicates `engine/examples.py:run_example` with the addon registries; the two must
change together.
LIMIT:     the fix session of the UI (`fixers/session.py`) analyses files without the addon languages.
