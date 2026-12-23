# jccs_api

Code:    jccs_api/, sources/errors/addons.py, sources/languages/model.py, sources/languages/view.py,
         sources/fixers/project.py, sources/fixers/case.py, tests/JT/API/
Plans:   devs/plans/19-public-api.md, devs/plans/18-addon-system.md, devs/plans/20-language-frontends.md,
         devs/plans/21-extension-registries.md
Checked: 2026-12-17

The public Python API of JCCS for addons: the `jccs_api` package, its modules, its stability rule and the snapshot
that guards its surface.

## 1. Responsibility

`jccs_api/` is the second top-level package of the repository (API-01). An addon imports `jccs_api` only, never
`sources`. The package holds no logic of its own beyond the manifest objects, the test kit and the rule page writer:
most public names are the JCCS objects themselves, re-exported, so that `isinstance` checks and the error handling
of `sources/application.py:main` work unchanged.

- `jccs_api` imports `sources`; `sources` MUST NOT import `jccs_api` (API-03), except `sources/addons/`, the addon
  loader of plan 18.
- `import jccs_api` MUST stay light: it loads no module of `sources.analysis`, `sources.engine`, `sources.rules`,
  `sources.fixers`, `sources.languages` and not `jccs_api.testing` (plan 19 §11, plan 18 ADD-07).
- Every name in `__all__` of a public module is public; nothing else is (API-S1). `jccs_api/_rulesets.py` is private.
- JCCS loads addons through `sources/addons/` (`devs/docs/sources/addons.md`); the test kit of this package does
  not use that loader yet (section 7).

## 2. Files

| File            | Holds                                                                                                                                                        |
|-----------------|--------------------------------------------------------------------------------------------------------------------------------------------------------------|
| `__init__.py`   | `API_VERSION`, `API_REVISION`, `require`; re-exports `Addon`, `Language`, `ConfigKey`, `LazyRef`, `ref`, `ExitCode`, `JccsError`, `AddonError`               |
| `addon.py`      | The manifest: `Addon`, `Language`, `ConfigKey`, `LazyRef`, `ref`, `RESERVED_NAMES`                                                                           |
| `analysis.py`   | Generic analysis model: `SourceFile`, `Line`, `build_source_file`, `Unit`, `Token`, `Node`, `Facts`, `Position`, `CommonNodeKind`, `CommonTokenKind`         |
| `frontend.py`   | Frontend interface: `LanguageFrontend`, `Vocabulary`, `Verifier`, `TokenVerifier`, `Health`, `LanguageIndex`, `TextUnit`, `FileKindSpec`, `ProjectHints`     |
| `primitives.py` | `Primitive`, `CheckRun`, `Finding`, `node_finding`, `token_finding`, `Layer`, `ArgumentSpec`, `ArgumentType`, `ProjectView`, `project_view`                  |
| `fixers.py`     | `Fixer`, `FixContext`, `Edit`, `FixApplicability`, `IndentStyle`, `FixProject`, `NameUse`                                                                    |
| `naming.py`     | `CASE_STYLES`, `KNOWN_ACRONYMS`, `NameParts`, `split_name`, `split_words`, `convert_case`, `is_reserved_name`                                                |
| `errors.py`     | `JccsError`, `ConfigError`, `UsageError`, `ProjectEnvironmentError`, `AddonError`, `AddonLoadError`, `InvalidErrorDefinition`, `ExitCode`, `suggestion_hint` |
| `testing.py`    | The test kit: `check_*` helpers, `run_check`, `run_fix`, `CheckResult`, `FixResult`, `SelfTestCase`, `addon_contract_suite`                                  |
| `docs.py`       | `generate_rule_pages`                                                                                                                                        |
| `_rulesets.py`  | Private: `addon_set`, `ruleset_folders`, `package_rules`, `package_catalog` (addons of a test run, rulesets and rules of one package)                        |
| `py.typed`      | Marker: type checkers read the annotations of the package                                                                                                    |

The exact names of every module are in its `__all__` and in `tests/JT/API/surface.json` (section 4.2). The user
reference of the package, `docs/reference/api/`, is generated from the docstrings by `make docs`; the author guide is
`docs/addons/`.

## 3. Modules

### 3.1 addon

The manifest an addon distribution exposes (plan 18 §4). Every object is a frozen dataclass that validates its static
fields in `__post_init__` and raises `sources/errors/addons.py:AddonLoadError` on a mistake, so that importing the
manifest in the addon's own tests catches it.

| Class       | Main fields                                                                                                                                                              |
|-------------|--------------------------------------------------------------------------------------------------------------------------------------------------------------------------|
| `Addon`     | `name`, `api`, `title`, `summary`, `languages`, `primitives`, `fixers`, `rulesets`, `presets`, `config`, `errors`, `selftest`, `requires`, `validate_settings`, `module` |
| `Language`  | `name`, `kinds` (kind name -> patterns), `frontend`, `shebangs`, `vocabulary`, `comment_syntax`, `project_files`, `native_suppressions`                                  |
| `ConfigKey` | `name`, `type` (`ArgumentType` or its string), `default`, `minimum`, `maximum`, `choices`, `description`                                                                 |
| `LazyRef`   | `target` (`package.module` or `package.module:attribute`), imported on the first `resolve` only                                                                          |

- Names: an addon name matches `ADDON_NAME_PATTERN` (`python`, `my-style`); language, kind and key names are
  snake_case. `RESERVED_NAMES` (`jccs`, `project`, `none`, `all`, `any`, `other`, `language`, `c`, `h`, `make`) are
  refused as addon and language names.
- `Addon.requires` holds other addons with PEP 440 constraints (`REQUIREMENT_PATTERN` of `addon.py`); `Addon.docs_url`
  accepts the placeholders `{category}`, `{name}`, `{code}`, `{id}`, `{set}` (ruleset name of the rule) only.
- `Addon.module` is recorded from the calling module; `package_directory` and `data_directory` find the package data
  (`rulesets`, `presets`) next to it.
- `Addon.validate_settings` is a `LazyRef` (like every field of `REFERENCE_FIELDS`) to a function `(values) -> None`
  that the configuration loader calls on the typed `[addon:<name>]` values (`devs/docs/sources/configs.md` §6.13); it
  raises a `ConfigError` subclass of the addon, with `key=` the key at fault.
- `Language.project_files` holds relative POSIX file paths (no glob, no `..`, no leading `/`, each once,
  `_project_files`); `check_project` reads them and the frontend receives their text (`devs/docs/sources/languages.md`
  §4.6).
- `Language.native_suppressions` holds `NativeSuppression` forms (revision 2, plan 25 §6): `tool`, `marker`,
  `pattern` (compiled at load, with a named group `names`), `scope` (`NativeScope`), `next_line` (`NextLine`),
  `separator` (a regular expression that never matches an empty string), `names` (native name -> one code or a tuple
  of codes), `case_sensitive`, `position` (`NativePosition`: `ANY`, `HEADER`, `TRAILING`), `header_file`, `examples`
  (`NativeExample(comment, codes)`, run by `sources/addons/selftest.py:_native_cases`). Forms need `comment_syntax`. The
  enums live in `sources/enums.py` and are re-exported; `sources/diagnostics/directives.py:_native` reads the forms,
  `suppression.py:_resolve_native` their names.
- `Language.kind_specs(package)` gives the `sources/languages/kinds.py:KindSpec` of each kind: an exact file name is
  a claim of strength 3, a glob of strength 2, a shebang word of strength 1 (`devs/docs/sources/languages.md` §3).

### 3.2 analysis, frontend, primitives, fixers, naming

These modules re-export `sources` objects (plan 19 §2.2, checked by `JT_reexports_are_the_jccs_objects`):

| Module       | Source of the names                                                                                                                        |
|--------------|--------------------------------------------------------------------------------------------------------------------------------------------|
| `analysis`   | `sources/analysis/source.py`, `sources/languages/frontend.py:Unit`, `sources/languages/model.py`, `sources/enums.py`                       |
| `frontend`   | `sources/languages/frontend.py`, `sources/languages/kinds.py:KindSpec` (as `FileKindSpec`), `model.py:ProjectHints`                        |
| `primitives` | `sources/rules/primitives/base.py`, `sources/rules/arguments.py:ArgumentSpec`, `sources/enums.py`, `sources/languages/view.py:ProjectView` |
| `fixers`     | `sources/fixers/base.py:Fixer`, `sources/fixers/model.py`, `sources/fixers/project.py`, `sources/enums.py:FixApplicability`                |
| `naming`     | `sources/fixers/case.py` (in `sources` so that the vanilla fixers use it too, API-03)                                                      |

- Token and node kinds are plain strings in the API (API-05): `analysis.Token` and `analysis.Node` are the protocols
  of `sources/languages/model.py`, not the C classes; `CommonNodeKind` and `CommonTokenKind` give the shared names.
- `primitives.project_view(run)` returns the read-only `ProjectView` of a check run: the run's project when it is one
  already, else a `sources/languages/view.py:ContextView` around the `ProjectContext`. An addon primitive reads the
  project through it, never through the C indexes of `ProjectContext` (`JT_project_view_is_narrow`).
- `fixers.FixContext.project` is a `FixProject` bound to the fixed file (`devs/docs/sources/fixers.md` §4.3): the
  members of `ProjectView` plus `hints`, `analyse` and the C answers `is_used_outside`, `uses`, `callers`,
  `definitions` (as `NameUse`), `resolve_include`, `macro_names`. It wraps the `ProjectContext` but exposes none of
  its C indexes nor fact types.
- `fixers.Edit.path` names the file of an edit (plan 28 C6, `devs/docs/sources/fixers.md` §4.5): "" for the file of
  the diagnostic, another project path for a multi-file fix; `Fixer.proof` is then called once per file, with a
  `FixContext` of that file. `Fix` itself stays internal (a fixer never builds one); `API_REVISION` stays 1 (the
  revision of this unreleased cycle).
- `naming` is the shared name-case converter of plan 28 C7 (`devs/docs/sources/fixers.md` §4.4).
- Added in 3.0.0 before its release (no `API_REVISION` change: 3.0.0 is unpublished): `frontend.TokenVerifier`,
  `LanguageFrontend.settings` and `with_settings`, `Vocabulary.node_kinds_of`, `token_kinds_of`, `node_names`,
  `token_names`, `Primitive.required_layer`, `accepted_targets`, `check_vocabulary`, `vocabulary_parameters`,
  `CheckRun.language_units`, `Fixer.languages` (`devs/docs/sources/languages.md` §4, `rules.md` §5.4,
  `fixers.md` §2).

### 3.3 errors

`errors.py` re-exports the error classes an addon raises or subclasses. `AddonError` (exit `4`) is the base of
addon errors that are neither configuration nor usage errors. A subclass MAY set `code` (`<addon>:<id>`) and `advice`
for `jccs explain`, and MUST NOT use an outcome exit code (`0`, `10`, `84`, `130`): `JccsError.__init_subclass__`
raises `InvalidErrorDefinition` when such a class is created outside `sources` (API-06,
`devs/docs/sources/errors.md` §3.1).

### 3.4 testing

The test kit of addons (plan 19 §8, plan 18 §12.2). With `addon=None` every helper checks vanilla JCCS. Each `check_*`
helper returns the problems it found as sentences; an empty tuple means the contract holds.

| Helper                                                         | Checks                                                                                                                                                                    |
|----------------------------------------------------------------|---------------------------------------------------------------------------------------------------------------------------------------------------------------------------|
| `check_manifest(addon)`                                        | API version, every `LazyRef` (import and type), package-data folders, no module importing `sources`; `validate_settings` is callable and accepts the defaults of `config` |
| `check_rules(addon, rules=)`                                   | Every rule file loads with its rulesets and the addon registries, every example passes, fixes reach a fixpoint                                                            |
| `check_primitives(addon, rules=)`                              | Declarations, bare unique kinds, known languages, the same findings twice on the examples                                                                                 |
| `check_fixers(addon, rules=)`                                  | Bare unique kind, description, used by a rule of the package, idempotent on its examples                                                                                  |
| `check_frontend(language, samples)`                            | `analyse` never raises (broken inputs too), lossless tokens, positions, vocabulary, facts round trip, `link`, verifier                                                    |
| `run_check(files, config=, addons=, languages=, only=)`        | `jccs check` on in-memory files in a temporary project: `CheckResult` (`diagnostics`, `outcome`, `report`, `codes`)                                                       |
| `run_fix(files, config=, addons=, languages=, only=, unsafe=)` | `jccs check --fix` the same way (`unsafe=True`: `--unsafe-fixes`, revision 1): `FixResult` (`files`, `applied`, `converged`, `diagnostics`)                               |
| `addon_contract_suite(addon, samples=)`                        | A JarTest group of the helpers above (`manifest`, `rules`, `primitives`, `fixers`, `frontend_<language>`)                                                                 |

`SelfTestCase(id, description, run)` is the case type of the `selftest` reference of a manifest; `jccs addons --test`
runs the cases (`devs/docs/sources/addons.md` §3.7).

`run_check` and `run_fix` use no cache, no history, no global configuration and no entry point:

- `addons` are manifest objects. `_rulesets.py:addon_set` wraps each one in a
  `sources/addons/discovery.py:ManifestCandidate`; the run gets them through `Services(addon_candidates=...)` and
  `CheckOptions(services=...)`, so the project can only load them. Give the addons they require too.
- `_run_config` adds `[addons] enable = <names>` and, with `languages`, `[jccs] languages = <names>` to the given
  configuration (`_set_key` inserts the key under the section, or appends the section). A key the configuration
  already sets raises `ValueError`, as does an addon given twice or an empty or malformed language name.
- `run_fix` fixes with `fixers/engine.py:fix_project(analysis=analysis_of(report))`, so the files of addon languages
  are analysed by their frontend and fixed by the addon fixers.

The rules of an addon are read and their examples run with the registries of the addon: `package_rules` builds an
`AddonSet` of the addon alone (`addon_set`), and `check_rules`, `check_primitives`, `check_fixers` run the examples
through `sources/addons/examples.py:run_addon_rule_examples` when the catalog has addons (`_examples`).

### 3.5 docs

`generate_rule_pages(addon, output)` writes the pages of every ruleset of a package, `<output>/<set>/README.md` and
`<output>/<set>/<category>.md`, with the builders of `sources/docs/rules.py` (`devs/docs/sources/docs.md`). Links that
leave the ruleset folder are rewritten to the JCCS documentation online (`JCCS_DOCS_URL`), the first line is
`API_MARKER` instead of `GENERATED_MARKER`, and unchanged files are not rewritten.

## 4. Stability

### 4.1 Versions

| Name           | Value | Meaning                                                                                 |
|----------------|------:|-----------------------------------------------------------------------------------------|
| `API_VERSION`  | `1`   | Major version of the API, for the whole JCCS 3.x series (plan 19 §7)                    |
| `API_REVISION` | `4`   | Additions made to `API_VERSION` since its first release; one more per addition (API-S3) |

Revisions: `1` (3.4.0) adds the keyword parameter `unsafe` of `testing.run_fix`, the fixer hooks `Fixer.proofs`,
`proof`, `fallback`, `fallback_proof`, `fixers.IndentStyle` and `FixContext.indent`, `insert_line`, the project view
`FixContext.project` (`fixers.FixProject`, `NameUse`) and the module `naming`. 3.4.0 is unpublished, so they share
one revision. `2` (3.5.0) adds `NativeSuppression`, `NativeScope`, `NextLine`, `NativePosition` and
`Language.native_suppressions` (plan 25). `3` (3.9.0) adds the rule files of schema 6 and the `editorconfig` keys of
`[argument:*]` (plan 36). `4` (3.9.2) adds `analysis.SourceFile.lazy` and the keyword parameter `lazy` of
`build_source_file` (plan 38, MEM-03): `text` and `lines` stay readable as before, now as properties.

Within one `API_VERSION`, a public name is never removed or renamed, a parameter never removed and a return type
never narrowed (API-S2); abstract methods are never added to a public base class (API-S5). A removal or a narrowing
needs a new `API_VERSION`.

`require(revision)` takes a minimum `API_REVISION`, or `(major, revision)`. It raises `AddonApiError` (exit `3`) when
the running API is another major version or an older revision, with the hint `Update JCCS.` or `Update the addon.`,
and `TypeError` for a malformed argument. `Addon.api` declares the same thing in a manifest.

### 4.2 Surface snapshot

`tests/JT/API/surface.json` describes every name of `__all__` of every public module (`API_MODULES` of
`tests/JT/API/JT_API_JCCS_Surface.py`): kind, bases, fields, signatures, constant values. `JT_surface_matches_snapshot`
fails on any difference (API-04). To change the surface:

1. Change the code and its `__all__`.
2. Increase `API_REVISION` for an addition, or `API_VERSION` for a removal or a narrowing.
3. Regenerate the snapshot, then review its diff:

   ```bash
   uv run python -m tests.JT.API.JT_API_JCCS_Surface --update
   ```

4. Run the group: `uv run python -m tests.JT.JT_API`.

## 5. Packaging

`jccs_api` ships in the same wheel and sdist as `sources` (API-02, API-11): `pyproject.toml` lists
`packages = ["sources", "jccs_api"]`. `tool.uv.package = true` installs the project itself into `.venv/` on
`uv sync`, so an addon checkout can depend on a JCCS checkout (API-08, `devs/docs/repository.md` §2).

## 6. Data flow

```text
addon manifest module
  -> jccs_api.addon:Addon, Language, ConfigKey, ref     static validation, AddonLoadError
  -> jccs_api.testing:check_manifest                     LazyRef.resolve, package data, imports of sources
  -> jccs_api.testing:check_rules, check_primitives,     jccs_api._rulesets:package_catalog
     check_fixers                                        -> sources/rules/loader.py (addon registries),
                                                            sources/addons/examples.py, sources/engine/examples.py
  -> jccs_api.testing:run_check, run_fix                 _rulesets:addon_set -> ManifestCandidate -> Services
                                                         -> sources/engine/api.py:check_project,
                                                            sources/fixers/engine.py:fix_project(analysis=)
  -> jccs_api.docs:generate_rule_pages                   -> sources/docs/rules.py
```

## 7. Invariants and limits

INVARIANT: the public surface equals `tests/JT/API/surface.json` (`JT_API_JCCS_Surface:JT_surface_matches_snapshot`).
INVARIANT: every name of every `__all__` exists, and `py.typed` ships with the package (`JT_surface_all_names_exist`,
`JT_surface_typed_package`).
INVARIANT: no public name is the project context, the C unit, facts, tokens, nodes, their enums, the catalog or the
plan (`JT_no_internal_type_exported`).
INVARIANT: `import jccs_api` loads no heavy module (`JT_import_is_light`), and no module of `sources` outside
`sources/addons/` imports `jccs_api` (`JT_sources_never_imports_jccs_api`).
INVARIANT: `ProjectView` has the members `root`, `files`, `unit`, `index`, `settings` only
(`JT_project_view_is_narrow`).
INVARIANT: `fixers.FixProject` exposes no C index of `ProjectContext` and returns `NameUse` positions, never facts
(`JT_fix_project_is_narrow`).
INVARIANT: the official sample addon passes every helper of the kit (`JT_API_JCCS_Testing:JT_kit_sample_addon`) and
its own suite (`make tests-addons`).
LIMIT:     an addon given to `run_check` that is not installed has the version `0` in reports
(`discovery.py:UNKNOWN_VERSION`).
LIMIT:     `addon_contract_suite` needs `jarbin-toolkit-jartest`; `pyproject.toml` has no `addon-dev` extra that pulls
it (API-09), so an addon declares the dependency itself.
INVARIANT: every name of every `__all__` has a docstring, or a comment above its assignment for a constant or type
alias: `scripts/generate_docs.py` documents it in `docs/reference/api/` (API-07, `devs/docs/scripts.md` §4.3) and
raises `GenerationError` otherwise; `JT_docs_up_to_date` fails when a docstring changed without `make docs`.
