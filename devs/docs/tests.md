# tests

Code:    tests/, sources/subcommands/test/, sources/addons/testing.py, addons/jccs-sample/tests/, Makefile
Plans:   devs/plans/11-testing-and-quality-assurance.md, devs/plans/14-watch-and-shell.md,
         devs/plans/15-explanations.md, devs/plans/16-project-setup.md, devs/plans/07-automatic-fixing.md,
         devs/plans/08-output-and-reporting.md, devs/plans/ui/11-testing.md, devs/plans/22-rulesets.md,
         devs/plans/19-public-api.md, devs/plans/21-extension-registries.md, devs/plans/18-addon-system.md,
         devs/plans/32-team-adoption.md, devs/plans/34-format-and-lsp.md, devs/plans/37-hardening.md,
         devs/plans/38-memory.md
Checked: 2026-12-24

The development test suite: JarTest groups under `tests/`, how they are collected and run, and how to add tests,
groups and areas.

## 1. Responsibility

`tests/` is the source of truth for the correctness of the repository. It is written with JarTest
(`jarbin-toolkit-jartest`, a development dependency) and never with pytest or unittest.

- `tests/` MUST NOT be imported by `sources/`. The only bridge is `jccs test`, which loads `tests.__main__`
  dynamically when the checkout has it (section 6).
- Tests MUST NOT write inside the repository: they use `tempfile.TemporaryDirectory()` for every project, report or
  state file.
- Tests MUST NOT use the network. Network code is tested with injected fetchers and runners
  (`JT_APPLICATION_JCCS_Update`).

The shipped self-test (`sources/selftest/`) is a separate, smaller suite run by `jccs test` in every installation; it
is not part of `tests/`.

## 2. Running

| Command                                                   | Runs                                                                        |
|-----------------------------------------------------------|-----------------------------------------------------------------------------|
| `make tests`                                              | `uv run python -m tests`: every JCCS group, JarTest display; no addon suite |
| `make tests-addons`                                       | The suite of every official addon (§11), each in its own process            |
| `uv run python -m tests.JT.ADDONS.JT_ADDONS_JCCS_Install` | Opt-in: the sample wheel built with `uv` and installed next to JCCS (§5.11) |
| `make tests-doctor-install`                               | Opt-in: `jccs doctor` on each install method, offline (§5.12)               |
| `uv run python -m tests.JT.JT_ENGINE`                     | One area and its groups                                                     |
| `uv run python -m tests.JT.ENGINE.JT_ENGINE_JCCS_Runner`  | One group                                                                   |
| `bin/jccs test --filter jartest/ENGINE`                   | Same tests through the JCCS runner (filter, seed, ...)                      |
| `bin/jccs test --list --filter jartest`                   | IDs of every JarTest test, without running them                             |

Every module of `tests/` is runnable on its own: run from the repository root, with `-m`.

Exit codes of `python -m tests...`: `0` all passed, `1` an assertion failed, `84` a test raised (`tests/JT/helpers.py`
constants `EXIT_SUCCESS`, `EXIT_FAILURE`, `EXIT_CRITICAL`).

## 3. Layout

Three levels: the main suite, one aggregator per area, one file per group.

```text
tests/
  __main__.py                      main suite          JTT_JCCS
  JT/
    helpers.py                     shared helpers (no tests)
    JT_JCCS_Constants.py           global group         JTT_JCCS_Constants
    JT_JCCS_Enums.py               global group         JTT_JCCS_Enums
    JT_JCCS_Errors.py              global group         JTT_JCCS_Errors
    JT_CLI.py                      area aggregator      JTT_JCCS_CLI
    CLI/
      JT_CLI_JCCS_Parser.py        group                JTT_JCCS_CLI_Parser
      ...
    JT_ANALYSIS.py   ANALYSIS/     area
    JT_RULES.py      RULES/        area
    JT_ENGINE.py     ENGINE/       area
    JT_FIXERS.py     FIXERS/       area
    JT_LANG.py       LANG/         area
    JT_API.py        API/          area (fake_addon.py helper, surface.json snapshot)
    JT_ADDONS.py     ADDONS/       area (sandbox.py helper)
    JT_SETUP.py      SETUP/        area
    JT_DOCTOR.py     DOCTOR/       area (sandbox.py, faults.py helpers)
    JT_APPLICATION.py APPLICATION/ area
    JT_UI.py         UI/           area (auto-discovered groups, helpers.py, fakes_*.py, snapshots/)
    ARCHIVE/                       opt-in group, not in the main suite (section 5.13)
```

| Level      | File                                       | JarTest object           | Contains                        |
|------------|--------------------------------------------|--------------------------|---------------------------------|
| Main suite | `tests/__main__.py`                        | `JTT_JCCS`               | Global groups and area objects  |
| Global     | `tests/JT/JT_JCCS_<Name>.py`               | `JTT_JCCS_<Name>`        | `JT_*` test functions           |
| Area       | `tests/JT/JT_<AREA>.py`                    | `JTT_JCCS_<AREA>`        | The group objects of its folder |
| Group      | `tests/JT/<AREA>/JT_<AREA>_JCCS_<Name>.py` | `JTT_JCCS_<AREA>_<Name>` | `JT_*` test functions           |

Execution order is the import order in `tests/__main__.py`, then in each aggregator, then the definition order of
the `JT_*` functions in each file.

## 4. Collection

Collection is done by JarTest itself: `JarTest.fetch()` reads the globals of the module that calls it.

- A global callable whose name starts with `JT_` and that takes no parameter becomes a test (the `JT_` prefix is
  removed from the displayed name).
- A global `JarTest` object becomes a sub-group, keyed by its variable name, and inherits the output context.
- Anything else is ignored: helpers named `_name` or without the `JT_` prefix are never collected.

`JarTest.run()` only computes the exit code from the tests of the group it is called on, not of its sub-groups.
Every runnable module therefore ends with:

```python
if __name__ == "__main__":
    JTT_EXIT_CODE: int = JTT_JCCS_ENGINE.run()
    raise SystemExit(JTT_EXIT_CODE or suite_exit_code(JTT_JCCS_ENGINE))
```

`tests/JT/helpers.py:suite_exit_code` walks the group tree and returns the worst result.

The main suite sets the display context (`show_context` off, `show_test` on) and calls `update_context()` so every
group inherits it.

## 5. Groups

Global groups test `sources/` top-level modules; areas test one layer each.

| Group               | Tests                                                                                    |
|---------------------|------------------------------------------------------------------------------------------|
| `JT_JCCS_Constants` | The CLI tree of `sources/constants.py`: every flag documented, every switch parses alone |
| `JT_JCCS_Enums`     | `sources/enums.py`: exit code values and uniqueness, values of every enum                |
| `JT_JCCS_Errors`    | `sources/errors/` (all files): messages, hints, exit codes of each error                 |
| `JT_CLI`            | `sources/cli/`                                                                           |
| `JT_ANALYSIS`       | `sources/analysis/`                                                                      |
| `JT_LANG`           | `sources/languages/`: file kinds, assignment, frontends, verifiers, the `jccs:make` set  |
| `JT_RULES`          | `sources/rules/`, `sources/configs/ini.py` and the rationales of the built-in rules      |
| `JT_ENGINE`         | `sources/engine/`, `sources/cache/`, `sources/insights/`, `sources/configs/project.py`   |
| `JT_FIXERS`         | `sources/fixers/`, `sources/fixers/names.py` and the fixer-name registry                 |
| `JT_API`            | `jccs_api/`: public surface, manifest objects, addon errors, test kit, rule pages        |
| `JT_ADDONS`         | `sources/addons/` and the schema 3 addon keys of `sources/configs/project.py`            |
| `JT_SETUP`          | `sources/setup/` (file operations of `init`), `sources/configs/preset.py`                |
| `JT_DOCTOR`         | `jccs doctor` against a sandbox machine: fault catalogue and coverage (plan 29)          |
| `JT_APPLICATION`    | End to end: `sources/application.py:main` with in-memory streams, per subcommand         |
| `JT_UI`             | `sources/ui/` and the UI seams of the domain packages, through Textual pilots and fakes  |

### 5.1 JT_CLI

| Group        | Tests                                                                            |
|--------------|----------------------------------------------------------------------------------|
| `Arguments`  | `ValueSpec`, `FlagSpec`, `CommandSpec` definitions and their validation errors   |
| `Context`    | `FlagValue`, `CommandArguments`, `ParsedArguments`: defaults, immutability       |
| `Converters` | `sources/cli/converters.py`: each converter, valid and invalid input             |
| `Parser`     | `ArgumentParser`: tokens, values, repeat policies, conflicts, requires, operands |

### 5.2 JT_ANALYSIS

| Group        | Tests                                                                                                                                                                                                                                                                                                                                                                                                                          |
|--------------|--------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------|
| `Source`     | File kinds, line splitting and ends of line (fast path equal to the general one), decoding, visual columns                                                                                                                                                                                                                                                                                                                     |
| `Lexer`      | Lossless tokenisation, positions, directives, comments, strings, splices                                                                                                                                                                                                                                                                                                                                                       |
| `Parser`     | Syntax tree: functions, declarations, statements, records, error recovery; macros of real projects (plan 37 HARDEN-25: return-type and export macros, `extern "C"`, casts to unknown names, statement macros with a body)                                                                                                                                                                                                      |
| `Project`    | `build_project_context`: files, cross-file typedef names, indexes; `release` of a C or language unit (built again, failure kept, kept units of a fix run)                                                                                                                                                                                                                                                                      |
| `Facts`      | `FileFacts` JSON round trip, lexical names, lazy units, dependency digest, facts-only context gives the same diagnostics                                                                                                                                                                                                                                                                                                       |
| `Directives` | `jccs:` directive grammar, case and spacing, reasons, malformed and prose comments, strings never read, line comment segments, block continuation lines, pre-scan, Make text fallback, scopes (next line skips blank and comment lines, multi-line tokens, blocks pair and nest, ignore-file position), native separator as a regex, native name list wrapped over a block comment, pre-scan skips files that only name `jccs` |

### 5.3 JT_RULES

| Group                 | Tests                                                                                                                                                                |
|-----------------------|----------------------------------------------------------------------------------------------------------------------------------------------------------------------|
| `Ini`                 | Strict INI reader: sections, values, code lines, errors with line numbers                                                                                            |
| `Arguments`           | Rule argument types, `@argument` references, conversions                                                                                                             |
| `Loader`              | `.ini` rule schema: defaults, full rule, errors and hints, schemas 2 to 5                                                                                            |
| `Catalog`             | Built-in rules load, selectors and aliases; addon rule files kept per process, custom ones read again                                                                |
| `Rulesets`            | Set files, prefixes, unique codes, default set, one set per language, errors                                                                                         |
| `Selection`           | `--ruleset`, `[rulesets]`, single rules of other sets, custom rules, groups                                                                                          |
| `Linux`               | Identity, examples, a clean and a sample project of the 32 rules of `linux`                                                                                          |
| `Gnu`                 | Identity, categories, examples and a sample project of the 49 rules of `gnu`                                                                                         |
| `Primitives`          | Check primitives on small sources (text, tokens, layout); shared walk by kind, bytes pattern cache; `where.field.*`, `min_lines`, positional contexts, review labels |
| `Primitives_Extended` | Structural primitives, GNU parameters, virtual fields, comment and scope checks                                                                                      |
| `Primitives_Kernel`   | Primitives of the `linux` set: tabs, token gaps, braces, constructs, macros                                                                                          |
| `Rationales`          | Rationale and advice of every built-in rule (plan 15 §11), `INTERNAL_CODES`                                                                                          |
| `Registry`            | `Registry`: register, freeze, duplicates, resolution order, suggestions, vanilla primitives                                                                          |
| `Schema4`             | `[rule] language`, `requires`, `[standard]`, qualified `kind`, schemas 2 and 3                                                                                       |
| `Selectors`           | `jccs:*`, `project:*`, `language:<name>`, unselected sets, unknown language                                                                                          |
| `PrimitiveLanguages`  | Defaults of `languages`, generic primitives, layer per target, vocabulary of an addon language, refusals, `fix = safe` without verifier                              |
| `Editorconfig`        | Plan 36 POLISH-04: editorconfig globs, the reader (nearer files, `root = true`), schema 6 `editorconfig` keys and refusals                                           |

The registry and schema 4 groups of plan 21 §9:

- `tests/JT/RULES/JT_RULES_JCCS_Registry.py` (`JTT_JCCS_RULES_Registry`): `JT_registry_register_and_get`,
  `JT_registry_freeze`, `JT_registry_duplicate`, `JT_registry_resolution_order`, `JT_registry_suggestions` and
  `JT_registry_vanilla_primitives`.
- `tests/JT/RULES/JT_RULES_JCCS_Schema4.py` (`JTT_JCCS_RULES_Schema4`): `JT_schema4_language`,
  `JT_schema4_requires`, `JT_schema4_standard`, `JT_schema4_qualified_kinds` and `JT_schema4_older_schemas`.
- `tests/JT/RULES/JT_RULES_JCCS_Selectors.py` (`JTT_JCCS_RULES_Selectors`): `JT_selectors_package`,
  `JT_selectors_language`, `JT_selectors_unselected_set` and `JT_selectors_unknown_language`.
- `tests/JT/RULES/JT_RULES_JCCS_PrimitiveLanguages.py` (`JTT_JCCS_RULES_PrimitiveLanguages`):
  `JT_primitive_languages_defaults`, `JT_primitive_languages_text_accepted`, `JT_primitive_languages_refused`,
  `JT_primitive_languages_safe_fix`, `JT_primitive_languages_layer_per_target`,
  `JT_primitive_languages_vocabulary_accepted`, `JT_primitive_languages_vocabulary_refused`,
  `JT_primitive_languages_where_filters_accepted` and `JT_primitive_languages_where_filters_refused` (the last four
  with the test-only `demo` addon, §5.9).
- `tests/JT/RULES/JT_RULES_JCCS_Primitives.py` (`JTT_JCCS_RULES_Primitives`), generic selection of 3.4.0:
  `JT_where_field_filters`, `JT_where_min_lines`, `JT_where_positional_contexts`, `JT_where_filters_c_unchanged` and
  `JT_manual_review_label`.

The ruleset groups of plan 22 §11:

- `tests/JT/RULES/JT_RULES_JCCS_Rulesets.py` (`JTT_JCCS_RULES_Rulesets`): `JT_builtin_set_files` (the sets `epitech`,
  `gnu` and `linux`, each a folder of `sources/rules/sets/` with its `ruleset.ini`), `JT_prefixes_enforced` (every
  code starts with the prefix of its set; two sets of a language cannot share one), `JT_codes_unique_per_language`,
  `JT_default_set`, `JT_one_set_per_language`, `JT_ruleset_values_errors` (unknown set or language, set of another
  language, ambiguous bare name) and `JT_ruleset_file_errors` (a broken `ruleset.ini`).
- `tests/JT/RULES/JT_RULES_JCCS_Selection.py` (`JTT_JCCS_RULES_Selection`): `JT_selection_ruleset_flag` (every form
  of `--ruleset`, exit `2` on an unknown set), `JT_selection_config_rulesets` (`[rulesets]`, `--ruleset` wins, exit
  `3`), `JT_selection_single_rules` (a rule of an unselected set through `--only` or `[rules] enable`),
  `JT_selection_custom_rules` (custom rules always run; `rulesets =` restricts them) and
  `JT_selection_wildcards_groups_patterns` (`*`, `jccs:linux/*`, `jccs:epitech/functions/*`, `project:*`, `C-F*`).
- `tests/JT/RULES/JT_RULES_JCCS_Linux.py` (`JTT_JCCS_RULES_Linux`) and `JT_RULES_JCCS_Gnu.py` (`JTT_JCCS_RULES_Gnu`):
  `JT_linux_rules_identity` and `JT_gnu_rules_identity` (qualified ID, `CLINUX-` or `CGNU-` code, `[standard] ref`,
  rationale), `JT_linux_rule_examples` and `JT_gnu_rule_examples`, `JT_linux_sample_project` and
  `JT_gnu_sample_project` (a sample project checked with `--ruleset <set>` gives the expected findings, and none with
  the default set for `linux`); `JT_linux_clean_project` (a project in the kernel style gives only review items) and
  `JT_gnu_covers_every_category` (`gnu` has rules in every category and no `silent` list).

The primitive groups of the `linux` and `gnu` sets (`devs/docs/sources/rules.md` §5.1-5.2):

- `tests/JT/RULES/JT_RULES_JCCS_Primitives_Kernel.py` (`JTT_JCCS_RULES_Primitives_Kernel`), the primitives of the
  `linux` set: `JT_tab_indentation_spaces`, `JT_tab_indentation_levels`, `JT_tab_indentation_depth` (the three modes
  of `tab_indentation`), `JT_token_gap`, `JT_brace_usage`, `JT_block_comment`, `JT_prototype_form`,
  `JT_typedef_kind`, `JT_bool_value`, `JT_asm_template`, `JT_split_string_and_export` (`split_string` and
  `export_placement`), `JT_specifier_body`, `JT_macro_shape` and `JT_conditional_block`.
- `tests/JT/RULES/JT_RULES_JCCS_Primitives_Extended.py` (`JTT_JCCS_RULES_Primitives_Extended`), besides the
  structural primitives of `epitech`, the parameters and primitives of the `gnu` set:
  `JT_spacing_space_before_paren_and_operator_break`, `JT_braces_own_line_and_no_cuddle` (`open_line`, `cuddle`),
  `JT_indentation_gnu_levels` (`brace_levels`, `split_heads`), `JT_node_forbid_gnu_fields` (the virtual fields of
  `node_fields.py`), `JT_column_one_items`, `JT_comment_primitives` (`token_regex`, `preceding_comment`,
  `header_comment`, `sentence_start`), `JT_conditional_comments_modes`, `JT_result_and_free_primitives`
  (`result_checked`, `freed_block_use`) and `JT_scope_and_cast_primitives` (`shadowing`, `static_written`,
  `pointer_integer_cast`).

### 5.4 JT_ENGINE

| Group                 | Tests                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                      |
|-----------------------|----------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------|
| `Plan`                | Active plan: default selection, enable/disable, `--only`, overrides; `CheckSelection` against the check-by-check filter, memoised per path and kind                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                        |
| `Runner`              | `run_plan`: targets and file kinds, crash isolation, de-duplication, fingerprints; outcome of `jccs/analysis-error`; files one by one (`on_file`, one crash per check); `compile_message` and messages same as `string.Formatter`; `execute_plan(selection=...)`; units dropped after their file and rebuilt (`FileLoop.kept`); bytes of a non-UTF-8 file escaped in diagnostics                                                                                                                                                                                                                                                                                           |
| `Examples`            | Every `[example:*]` of every built-in rule, findings and fixes (`engine/examples.py`)                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                      |
| `Project`             | Globs, discovery (git, walk, ignored root), `read_project_files`, `.JCCS` creation, root and config, schema 2 and `[limits]`, limits verdict, `check_project`                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                              |
| `Cache`               | `CacheStore` round trip, mismatch wipe, corrupted file, unwritable directory, lock, pruning; `engine_fingerprint`, `run_fingerprint` with addons, `analysis_settings`; codec                                                                                                                                                                                                                                                                                                                                                                                                                                                                                               |
| `Incremental`         | Cold, warm and uncached runs equal; invalidation by content, typedef, new caller, settings, rename; spanning check; `--stdin`, corrupted and read-only cache (crash entries refused); stable setting texts; hints hash per language; `PlanSigner.applicable` with include/exclude and overrides; `remember_project` after dropped units                                                                                                                                                                                                                                                                                                                                    |
| `AddonPlan`           | `build_plan` with addons: checked languages, `language_layer`, the ruleset of an addon language, skipped packages and their selectors, `[rulesets]` values of addons                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                       |
| `Insights`            | Score formula vectors, grades, counted and review counts; status line, atomic write, never creates `.JCCS/`; global directory resolution, store write, read, prune and forget, private modes, unusable stores, git metadata                                                                                                                                                                                                                                                                                                                                                                                                                                                |
| `Forecast`            | `estimate_run` (file sizes, last run, cache), `describe_duration`, `long_run_warning` threshold and text; `check_project` `on_forecast` with targets, `include`, warm cache, never under `--stdin`; `estimate_fix` and its `--fix` warning (plan 37 HARDEN-45)                                                                                                                                                                                                                                                                                                                                                                                                             |
| `Progress`            | `CheckProgress` percent and text; `check_project` `on_progress`: `Reading`, `Parsing`, `Checking` counts, targets, warm and changed cache, `fix_project` progress, same diagnostics                                                                                                                                                                                                                                                                                                                                                                                                                                                                                        |
| `Pool`                | `resolve_workers` (auto, thresholds, explicit count, `--stdin`), `make_batches`; serial and pool reports identical on 60 C files, on a Python project (skipped without `jccs_python`) and on a C++ project whose index the pool links once before the fork (skipped without `jccs_cpp`); crash merge, analysis errors, progress paths once, worker process crash (`jccs:pool`, data shape of a serial crash); `forkserver` workers (plan 26 §5.3): same report as serial and fork on 60 C files and a Python project, `rebuild_run`, a project changed on disk checked by the parent, refusals of `rebuild_loop`, unpicklable candidates and `PoolStart.SERIAL` run serial |
| `Budget`              | `RunBudget` of `check --timeout`: clock, serial and pool cuts (pending batches cancelled), spanning checks skipped, parse phase stopped, outcome `5`, nothing cached for the files left                                                                                                                                                                                                                                                                                                                                                                                                                                                                                    |
| `Memory`              | Plan 38 memory budget: `parse_memory_size` sizes and refusals, `memory_budget` precedence (flag, project, global, `none`), `admit_workers` and `refuse_large_files`, `MemoryGuard` stop and `checkpoint` (fake measure), `read_pss` and `run_memory` on Linux, `jccs check` with `--max-memory` and `[jccs] max_memory` (exit `2`, `3`, `4`), schema 8                                                                                                                                                                                                                                                                                                                     |
| `Suppressions`        | `check_project` with directives: suppressed and never counted, `code:check` selectors, next-line and block scopes, unused and inactive selectors, `unused = off`, invalid selectors, `forbid` / `require-reason` / `--no-suppressions`, `[rule:<id>] suppressible = false`, `[suppressions]` needs schema 4, directives served from the cache on a warm run (and with another policy), directive codec                                                                                                                                                                                                                                                                     |
| `SuppressionInsights` | Plan 25 counts: `runs.suppressed` (schema 4) and the migration of a schema 3 store, snapshot `suppressed` entries (never counted, read back from schema 2), stats totals and rule rows, watch `new_fixed_suppressed`, `rule_suppressibility` (fatal, rule file, project, internal)                                                                                                                                                                                                                                                                                                                                                                                         |

`tests/JT/ENGINE/JT_ENGINE_JCCS_Memory.py` (`JTT_JCCS_ENGINE_Memory`, plan 38): `JT_memory_size_parsing`,
`JT_memory_budget_sources`, `JT_memory_admission_and_refusal`, `JT_memory_guard_stop` (a fake measure, so no test
allocates memory) and `JT_memory_command_line` (`jccs check` through `sources/application.py:main` in a temporary
project).

### 5.5 JT_FIXERS

| Group       | Tests                                                                                                              |
|-------------|--------------------------------------------------------------------------------------------------------------------|
| `Fixers`    | Each fixer, rejected edits, encodings, passes, idempotence, fixable review items, conflicts, mapped `.h`           |
| `Comments`  | Documentation templates (GNU, kernel-doc), refusals, re-check of `gnu` and `linux`, `--unsafe-fixes`               |
| `Registry`  | `FIXER_NAME_REGISTRY`, `FIX_KINDS` removed, qualified `fix.kind`, `fix = safe` without verifier, fixer languages   |
| `Tokens`    | Unsafe token fixers of `sources/fixers/tokens.py`, their refusals and proofs, re-check of `linux`                  |
| `Project`   | Project view of the fix context (`FixProject`, plan 28 C5): C answers, cache, settings, hints, engine wiring       |
| `Case`      | Name-case converter (`sources/fixers/case.py`, `jccs_api.naming`, plan 28 C7): styles, refusals, round trips       |
| `Rename`    | Renames (`sources/fixers/rename.py`, plan 28 V-53, V-54, C12): in-file and project renames, refusals, proofs       |
| `Coverage`  | Plan 28 M4 layout, line and comment fixes (V-07, V-08, V-10, V-49 to V-51, V-57 to V-59): good, refused, twice     |
| `Speed`     | Speed of the fix engine (plans 30, 31 and 37): groups, pool, ratio, incremental passes, kept counts, suspect fixes |
| `Fuzz`      | Saved cases of the fuzzer of the fixers (plan 31 FIXQ-02) and its helpers                                          |
| `LayoutSet` | Layout fixers of `fixers/layout_set.py` (plan 34 EDIT-02): vanilla, addons, reduced plan                           |

`tests/JT/FIXERS/JT_FIXERS_JCCS_Registry.py` (`JTT_JCCS_FIXERS_Registry`): `JT_fixer_names_registry`,
`JT_fixer_kinds_constant_removed`, `JT_fixer_qualified_fix_kind`, `JT_fixer_safe_needs_verifier`,
`JT_fixer_languages_declared`, `JT_fixer_languages_refused` and `JT_fixer_languages_of_addons`.

`tests/JT/FIXERS/JT_FIXERS_JCCS_Comments.py` (`JTT_JCCS_FIXERS_Comments`): the template fixers of
`sources/fixers/comments.py` on whole files, with the `gnu` and `linux` sets re-checked after fixing, and one run of
`jccs check --ruleset gnu --fix --unsafe-fixes` through `run_main`.

`tests/JT/FIXERS/JT_FIXERS_JCCS_Tokens.py` (`JTT_JCCS_FIXERS_Tokens`): one test per token fixer
(`JT_tokens_void_parameter_list` to `JT_tokens_include_guard`; `fixed_files` fixes a project of several files, for
the macros and names of other files), `JT_tokens_proof_helpers` for the proofs of
`sources/fixers/verify.py`, and `JT_tokens_rulesets` for a whole `linux` file fixed and re-checked.

`tests/JT/FIXERS/JT_FIXERS_JCCS_Statements.py` (`JTT_JCCS_FIXERS_Statements`): one test per token or statement fix of
plan 28 M4 (`JT_statements_replace_escape_e` to `JT_statements_hoist_declaration`: `replace_escape_e`,
`bool_literals`, `split_comma_statement`, `kernel_macros`, the `structure_name` part of `kernel_alloc`, the
`parameter_names` part of `prototype_form`, `add_static`, `add_const`, the `parameter_parentheses` and
`multiple_statements` parts of `macro_body`, `move_export`, `hoist_condition_assignment`, `hoist_declaration`). Each
runs its rule through `stable` (fixed text, then a second pass that changes nothing) or `fixed_files` (projects of
several files), keeps every refused case unchanged, and checks the proof of the fixer and of `verify.py` (C9
`move_lines`, C10 `MacroDefinition.parameter_uses`, `same_literal_values`, `replaced_tokens_only`,
`token_permutation`, `parenthesized_parameters`, `do_while_body`).

`tests/JT/FIXERS/JT_FIXERS_JCCS_Movers.py` (`JTT_JCCS_FIXERS_Movers`): one test per statement or comment mover of plan
28 M6 (`JT_movers_place_form_feed` to `JT_movers_move_body_comment`: `place_form_feed`, `ternary_to_if`,
`logic_to_if`, `split_assignments`, `move_declaration_up`, `split_record_declaration`, `move_body_comment`). Each runs
its rule through `stable`, keeps every refused case unchanged, and checks the proof of the fixer (and `move_lines` with
`indent` and `suffix`, `token_permutation` with `comment_layout_only`).

`tests/JT/FIXERS/JT_FIXERS_JCCS_Rewrites.py` (`JTT_JCCS_FIXERS_Rewrites`): one test per token rewrite of plan 28 M6
(`JT_rewrites_kernel_alloc_array` to `JT_rewrites_split_asm_template`: the `array` part of `kernel_alloc`, the
`double_negation` part of `bool_literals`, `standard_keyword`, `define_to_enum`, `explicit_int`, `gnu_message_text`,
`include_instead_of_declaration`, `warn_once`, `join_string`, `split_asm_template`). Each runs its rule through
`stable`, keeps every refused case unchanged, and checks the proof of the fixer and of `verify.py` (`alias_tokens`,
`same_concatenated_literals` with and without the assembly layout, `one_literal_changed`); `JT_rewrites_join_string`
also checks that a joined line beyond the column limit is rejected by the regression check (C3).

`tests/JT/FIXERS/JT_FIXERS_JCCS_Project.py` (`JTT_JCCS_FIXERS_Project`): `JT_fix_project_uses_callers_definitions`,
`JT_fix_project_is_cached`, `JT_fix_project_includes_and_macros`, `JT_fix_project_units_hints_settings`,
`JT_fix_project_addon_language` (a stand-in context of an addon language), `JT_fix_project_empty` (the default view
of a hand-built `FixContext`) and `JT_engine_gives_the_project_view` (wraps `StripTrailingWhitespace.propose` for one
`fix_project` run, then restores it).

`tests/JT/FIXERS/JT_FIXERS_JCCS_Suppressions.py` (`JTT_JCCS_FIXERS_Suppressions`): inline suppression and fixes (plan
25): `JT_fix_never_on_suppressed`, the unused-directive fixer (`JT_unused_directive_fixer_cases`, `_blocks`,
`_is_unsafe`, `JT_fixer_proposes_planned_edits`) and the directive guard of `_directives_kept`
(`JT_fix_changing_a_directive_is_rejected`).

`tests/JT/FIXERS/JT_FIXERS_JCCS_Scope.py` (`JTT_JCCS_FIXERS_Scope`): the verification of the rules of project scope
(`sources/fixers/scope.py`) with a test primitive at `Layer.PROJECT` (`UsedOutside`: a variable another file reads)
bound to a custom rule: `JT_scope_detection`, `JT_scope_affected_files` (the substituted project and the files whose
dependency digest changed), `JT_scope_fix_accepted` (a fix the one-file project rejected with "0 finding(s) before, 0
after", idempotence, a safe-only run) and `JT_scope_regression_in_another_file` (a fix that moves the finding to
another file is refused).

`tests/JT/FIXERS/JT_FIXERS_JCCS_MultiFile.py` (`JTT_JCCS_FIXERS_MultiFile`): the multi-file fixes (plan 28, C6) with a
test fixer that renames a name in every file (`RenameEverywhere`) bound to a custom rule: `JT_multi_file_shape`
(`Edit.path`, `split_edits`, `Fix.paths`), `JT_multi_file_accepted` (both files, one diff, idempotence, a safe-only
run), `JT_multi_file_rejected_by_one_file` (a parse error, a new finding, a failing proof or an edit out of reach in
one file rejects the whole fix), `JT_multi_file_project_scope` (rules of project scope counted with every file
replaced), `JT_multi_file_conflicts`, `JT_multi_file_journal_and_rollback`, `JT_multi_file_atomic_rollback` (fix groups
of the manifest restored whole or kept whole, a failed write, a version 1 manifest) and `JT_multi_file_interactive`
(`check -i` and the fix session of `jccs ui`).

`tests/JT/FIXERS/JT_FIXERS_JCCS_Speed.py` (`JTT_JCCS_FIXERS_Speed`): the speed of the fix engine (plan 30) on the C
project of plan 30 section 2, built in memory: `JT_multi_file_group_one_pass` (the `add_const` fixes of a shared header
go together, at most 3 passes, none left), `JT_multi_file_group_beyond_old_limit` (30 of them, more than
`MAX_MULTI_FILE_PASSES`), `JT_fix_pool_same_output` (`FixOptions.parallel=2` gives the serial result),
`JT_fix_time_grows_with_size` (40 files take at most 3 times as long as 20: a ratio, not a budget),
`JT_later_pass_analyses_changed_files` (FIXSPEED-07), `JT_one_file_counts_kept` (FIXSPEED-04),
`JT_overlay_mapping` (`scope.Overlay`) and `JT_suspect_fix_rejected_at_once` (plan 37 HARDEN-44: a fix that puts a
new finding of another rule on its own line is rejected with that rule and line, and the other fixes of the batch are
applied, in three tries instead of a bisection).

`tests/JT/FIXERS/JT_FIXERS_JCCS_Fuzz.py` (`JTT_JCCS_FIXERS_Fuzz`): the fuzzer of the fixers (plan 31 FIXQ-02,
`devs/docs/scripts.md` §8). `JT_fuzz_saved_cases` replays every case saved under `tests/JT/FIXERS/fuzz_cases/`
(`<rule>-<scope>-<mode>-<seed>/`, its `files/` and `case.json`) with the checks of `fuzz_checks.check_variant`;
`JT_fuzz_mutations_are_seeded` and `JT_fuzz_case_round_trip` cover the helpers. `tests/JT/FIXERS/fuzz_checks.py`
holds no test: the fuzzer imports it. A case saved by `scripts/fuzz_fixers.py --format` has the mode `format`
(`FORMAT_MODE`) and is replayed by `check_format_variant` (3.10.0); `make fuzz` runs both modes.

`tests/JT/FIXERS/JT_FIXERS_JCCS_LayoutSet.py` (`JTT_JCCS_FIXERS_LayoutSet`, plan 34 EDIT-02): `JT_layout_vanilla_fixers`
(the vanilla layout fixers, and the fixers with a token, comment or literal proof that are not),
`JT_layout_addon_fixers` (no addon fixer is a layout fixer in 3.10.0), `JT_layout_plan_per_check` (a rule keeps only its
layout checks), `JT_layout_plan_ignored` (`--ignore` of a rule or a check) and `JT_layout_diagnostics_filter`.

`tests/JT/FIXERS/JT_FIXERS_JCCS_Case.py` (`JTT_JCCS_FIXERS_Case`): `JT_case_split_words`, `JT_case_convert_styles`,
`JT_case_affixes`, `JT_case_refusals`, `JT_case_round_trips` (every lossless style to every other and back) and
`JT_case_idempotent_on_acronyms`, through the public `jccs_api.naming`.

`tests/JT/FIXERS/JT_FIXERS_JCCS_Rename.py` (`JTT_JCCS_FIXERS_Rename`): `JT_rename_epitech`, `JT_rename_scopes` (labels,
fields, locals of two functions, a function of a program, a prototype parameter, the GNU and Linux names),
`JT_rename_refusals` (one file, and projects of several files through `fixed_files`), `JT_rename_helper` (the C12
helper and `consistent_rename`), `JT_rename_project` (a name renamed in every file of the project as one multi-file
fix, V-54), `JT_rename_project_refusals` and `JT_rename_project_helper` (the proof in a file other than the
diagnostic's).

`tests/JT/FIXERS/JT_FIXERS_JCCS_Coverage.py` (`JTT_JCCS_FIXERS_Coverage`): one test per fix of plan 28 M4 owned by the
layout, line and comment fixers (`JT_break_before_operator`, `JT_join_else_if`, `JT_join_continued_lines` with the
`splice_only` proof, `JT_place_braces_comment_fallback`, `JT_reflow_block_comment`, `JT_remove_modeline`,
`JT_header_file_name`, `JT_conditional_elif_chains`, `JT_kernel_doc_from_comment`), each through `run_fix` with a
ruleset: the fixed text is a fixpoint (`fixed`), every refused case is left unchanged (`refused`). The Make verifier
(C11) and the Make line-ending fix (V-60) are tested in `JT_LANG_JCCS_Verifier` (`JT_make_verifier`,
`JT_make_safe_fix`).

### 5.6 JT_SETUP

Aggregator `tests/JT/JT_SETUP.py` (`JTT_JCCS_SETUP`), imported by `tests/__main__.py` after `JT_FIXERS`. The doctor
checks are not here: they go through the command line in `JT_APPLICATION_JCCS_Doctor` (SETUP-24).

| Group         | Tests                                                                                                                                     |
|---------------|-------------------------------------------------------------------------------------------------------------------------------------------|
| `Presets`     | Preset reader, any `jccs.ini` key, default rendering unchanged, `extends`, refusals, listing, built-in presets, `epitech`, `linux`, `gnu` |
| `Hooks`       | Git hook script, existing-hook table, backups and atomic writes, step lines, root `.gitignore`, wizard answers                            |
| `PreCommit`   | `.pre-commit-config.yaml` creation and keep, insertion, refused layouts                                                                   |
| `NoticeBlock` | Plan 35 update notice block: write, backup, mode, idempotence, rewrite of an older block, exact removal, broken block kept; real shells   |

`tests/JT/SETUP/JT_SETUP_JCCS_Presets.py` (`JTT_JCCS_SETUP_Presets`) has `JT_preset_parse_keeps_layout`,
`JT_preset_sets_any_key` (every key of every section, `[rule:<id>]` and `[override:<glob>]`: the rendered file loads and
gives the preset values), `JT_preset_default_rendering_unchanged`, `JT_preset_extends`, `JT_preset_refusals`,
`JT_preset_listing_and_lookup`, `JT_builtin_presets_load` (every file of `sources/configs/presets/`) and
`JT_epitech_preset` (the `epitech` set, the strict settings and the `Epitech TA` limits of the built-in `epitech`
preset) and `JT_linux_and_gnu_presets` (each selects its set, fails on `minor`, keeps every stable rule and has no
`[limits]`; `strict` and `relaxed` are no longer found).
`JT_preset_sets_any_key` also sets `[limits]`. `JT_SETUP_JCCS_Hooks.py` has `JT_git_hook_script`, `JT_hook_state_table`,
`JT_backups_and_atomic_writes`, `JT_action_lines` (also the target column widened to a long completion path),
`JT_root_gitignore_lines` and `JT_wizard_answers`; `JT_SETUP_JCCS_PreCommit.py` has `JT_pre_commit_create_and_keep`,
`JT_pre_commit_insert` and `JT_pre_commit_refusals`. `JT_SETUP_JCCS_NoticeBlock.py` (`JTT_JCCS_SETUP_NoticeBlock`) has
`JT_notice_block_write_and_remove` (`sources/setup/notice_block.py` in a scratch `HOME`) and `JT_notice_block_bash`,
`JT_notice_block_zsh`, `JT_notice_block_fish`, which run the rendered block in the real shell (interactive: the
notice is printed; a script or `-c` alone: nothing) and pass when the shell is not installed.

### 5.7 JT_APPLICATION

| Group                 | Tests                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                |
|-----------------------|------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------|
| `Entry`               | `main`: usage, help, version, paths, completion flag, error format, subcommand registry                                                                                                                                                                                                                                                                                                                                                                                                              |
| `Check`               | `jccs check`: exit codes, console levels, `--min-severity`, paths and selection, usage errors, limits outputs, logs, result cache (keys, flags, directory, `--paths`, runs, after `--fix`), long-run warning, progress line, a non-UTF-8 file (JSON, cache, text)                                                                                                                                                                                                                                    |
| `Rule`                | `jccs rule`: INI editor, skeleton, every action                                                                                                                                                                                                                                                                                                                                                                                                                                                      |
| `Completion`          | Generated bash, zsh and fish scripts, executed in the real shells when installed; descriptions; backup names; preset names; `explain` codes; `--on-change` command names; addon names, rules, categories and rulesets; zsh also inside compinit (`zsh/zpty`)                                                                                                                                                                                                                                         |
| `Formats`             | Report formats, `--report`, fingerprints (single pass against a direct computation), GitHub selection under `--ci`, `codeclimate`, `checkstyle`, `jsonl`, `markdown`, the HTML history and rule trend, streamed JSON, SARIF, JSON Lines and HTML byte-identical to the string renderers (`JT_formats_streamed_documents`, plan 38)                                                                                                                                                                   |
| `Fix`                 | `--fix`, `--diff`, journal, `--rollback`, usage errors                                                                                                                                                                                                                                                                                                                                                                                                                                               |
| `Info`                | `jccs info`: every query, JSON and plain output, build info, schema contract, check-env, `--cache-key` (`JT_info_cache_key`: same key and warm cache for a copied project)                                                                                                                                                                                                                                                                                                                           |
| `Test`                | `jccs test`: list, filter, formats, seed, failures and timeout                                                                                                                                                                                                                                                                                                                                                                                                                                       |
| `Integrations`        | `--changed-only` in real git repositories, `--stdin-filelist`, `--stdin`, GitHub files                                                                                                                                                                                                                                                                                                                                                                                                               |
| `Update`              | `jccs update` with a fake network and runner, real git remote for checkouts, archive install, update and rollback                                                                                                                                                                                                                                                                                                                                                                                    |
| `Prompt`              | `jccs prompt` usage; `check` writes `.JCCS/status` and skips `--ci`, `--diff`, `--stdin`; segment rules; snippets builtins only, run in bash, zsh, fish; update mark; p10k segment; 1000-hook budget                                                                                                                                                                                                                                                                                                 |
| `History`             | `check` recording and skips, project and global `history` and `limit` keys, warnings, `jccs history` table, `--since`, `--json`, `--graph`, `--metric`, `--projects`, `--forget`, refusals, long-run estimate                                                                                                                                                                                                                                                                                        |
| `Explain`             | `jccs explain`: text, resolution steps, project values and warnings, examples and JSON, `--list`, refusals; `check --explain` text, JSON, SARIF, html, config key, refusal                                                                                                                                                                                                                                                                                                                           |
| `Stats`               | `jccs stats`: density, wording, Next block, check snapshot (kept, forgotten), no analysis, `--by`, `--top`, `--all-rows`, `--json`, `--graph`, `--fail-on`, `--min-severity`, `-r`, refusals                                                                                                                                                                                                                                                                                                         |
| `Score`               | `jccs score`: badge (deterministic SVG, grade colour, text widths), shields object, text equals the recorded score, trend, no analysis, `--json`, `--badge`, `--strict`, `--fail-under`, refusals                                                                                                                                                                                                                                                                                                    |
| `Doctor`              | `jccs doctor`: read-only report, completion decision table, `--fix` (terminal, `-y`, repairs, log), project checks, refusals, launchers on a fake `PATH`, pipx link                                                                                                                                                                                                                                                                                                                                  |
| `Init`                | `jccs init`: creation and idempotence, dry run, presets and existing configuration, git hook, pre-commit entry, completion and prompt, wizard, update notice flags and question                                                                                                                                                                                                                                                                                                                      |
| `Watch`               | `jccs watch`: first run and quit, refusals and start errors, `[watch]` precedence, session runs (new/fixed, error run, reports, hook), poller and loop with fakes, notifications                                                                                                                                                                                                                                                                                                                     |
| `Ui`                  | `jccs ui` start-up: no TTY, `TERM=dumb`, bad PATH, `--screen` without project, unknown flag and theme, Textual missing (exit `4` and hint, the interpreter named, unknown installer), lazy import, `install_command`                                                                                                                                                                                                                                                                                 |
| `Display`             | `check --group-by` layouts and `[jccs] group_by`, `--top` and its refusals (K20, K21, K30), `--since-last` (text, JSON, K22), `--fix --interactive` with a fake terminal (answers, journal, K16, K17, K19)                                                                                                                                                                                                                                                                                           |
| `Clean`               | `--clean` (generated entries, outside cache, before a subcommand, `-r`), `--clean-all` (backup, confirmation, refusals, alone only), `--restore` (by name, by key, ambiguous), backup retention                                                                                                                                                                                                                                                                                                      |
| `Docs`                | `docs/`: generated pages up to date, STYLE.md rules, links and anchors, coverage                                                                                                                                                                                                                                                                                                                                                                                                                     |
| `Addons`              | `jccs addons`: none installed, list (`required`, JSON), disabled states, `--show` (text, JSON, refusals), `--check` (rulesets, JSON), usage errors, help                                                                                                                                                                                                                                                                                                                                             |
| `AddonTests`          | `jccs addons --test` on the official sample addon: pass, a failing example, failing and erroring self-test cases, a broken manifest, `--filter`, `--list` and JSON, JUnit file, refusals and machine disable; `check` and `check --fix` on a sample project                                                                                                                                                                                                                                          |
| `AddonRuns`           | `check`, `rule`, `explain` with a path addon: findings, JSON, `--only`, `[files]` assignment, cache, `--no-addons`, disabled elsewhere, no language left, missing addon, config refusals, custom rule                                                                                                                                                                                                                                                                                                |
| `AddonReports`        | Reports, cache and history with a path addon: vanilla byte-identity, text header, JSON keys, SARIF extensions, JUnit and GitHub summary, HTML language filter, `--no-addons` markers, cache rebuilt on a new addon version, history and `stats --by language`, late `runs.addons` column                                                                                                                                                                                                             |
| `Migration`           | 2.x to 3.0.0: `jccs.ini` schemas 1 and 2 refused, 2.x rule IDs in the config and in flags refused with the suggestion, 2.x presets refused                                                                                                                                                                                                                                                                                                                                                           |
| `Suppressions`        | Plan 25 reports: `--show-suppressed` text section and `Suppressed:` line, `--no-suppressions` and its conflict (exit 2), JSON schema 3 keys validated against the schema, SARIF `suppressions`, JUnit skipped testcases, GitHub and HTML, `policy = forbid`                                                                                                                                                                                                                                          |
| `SuppressionInsights` | Plan 25 through `run_main`: `history` `Supp.` column and JSON `suppressed`, snapshot without reasons, `stats` suppressed total and column, `--since-last` and `watch` Suppressed counts, `explain` of the three directive codes and `Suppressible:`, `rule --show` and `--json` `suppressible`                                                                                                                                                                                                       |
| `Baseline`            | Plan 32 TEAM-01: `--baseline-write` file, known findings hidden, fixed count and prune, partial run, `[jccs] baseline` and `--no-baseline`, refusals (exit 2, 3), JSON `summary.baseline` and SARIF `baselineState`, `--fix`, once per entry                                                                                                                                                                                                                                                         |
| `Editorconfig`        | Plan 36 POLISH-04: `.editorconfig` sets CLINUX-F1 within 80..100, out-of-range and disagreeing warnings, `[rule:<id>]` and `--override` win, `editorconfig = false`, cache key                                                                                                                                                                                                                                                                                                                       |
| `UpdateNotice`        | Plan 35: background check start rules (fake starter, lock, interval, CI, pin, variable, setting), `record_check` with a fake network, first-call question, notice line once a day and its exclusions, `JCCS_NO_UPDATE_CHECK`, test services never check                                                                                                                                                                                                                                              |
| `ChangedLines`        | Plan 32 TEAM-02: `parse_unified_zero`, span overlap, `--changed-lines` in a scratch git repository, refusals (exit 2, 4), composition with `--baseline`, `action.yml` input `changed-lines`                                                                                                                                                                                                                                                                                                          |
| `Review`              | Plan 36 POLISH-06, POLISH-11: `--report review:` suggestions in a scratch git repository (changed lines only, work tree paths), SARIF `fixes`, refusals (exit 2), `line_span`, the poster on fake GitHub and GitLab APIs, `action.yml` input `review`                                                                                                                                                                                                                                                |
| `Release`             | Plan 36 POLISH-15: `scripts/release.py prepare` and `check` on scratch checkouts (three version places, CHANGELOG heading, refusals that write nothing), this checkout agrees                                                                                                                                                                                                                                                                                                                        |
| `Hardening`           | Plan 37: include without facts, deep nesting, `jccs.ini` read errors, bounded stdin and baseline, closed and full outputs, unreadable and binary sources, `--report` prefix, disabled addon languages, directive comments, file-level fingerprints, `language` of other files, `--timeout` workers, context lookup, `--override` errors, `[limits]` under another ruleset, written file modes, summary and `-r <file>`, config and history messages, silent levels, `rule` listing, preset languages |
| `Format`              | Plan 34: `jccs format` in place, idempotence, `--check`, `--diff`, `--stdin`, `--select`, `--ignore`, no fixpoint (exit `1`), refusals, the `format-check` step of `action.yml`, the `jccs-format` hook                                                                                                                                                                                                                                                                                              |

Test IDs per group: `bin/jccs test --list --filter jartest/<AREA>/<Group>`.

`tests/JT/APPLICATION/JT_APPLICATION_JCCS_Migration.py` (`JTT_JCCS_APPLICATION_Migration`) has
`JT_migration_config_schemas` (schemas 1 and 2 refused with exit `3` by `check`, `rule --list` and `doctor`, the file
never rewritten), `JT_migration_bare_ids_in_config` (2.x IDs in `[rules]`, `[override:<glob>]`, `[rule:<id>]`, exit
`3`), `JT_migration_bare_ids_in_flags` (`check --only`, `--override`, every `rule` action, `explain`, exit `2`) and
`JT_migration_presets` (a preset of schema 1 refused by `init`, nothing written).

`JT_check_limits_outputs` (`tests/JT/APPLICATION/JT_APPLICATION_JCCS_Check.py`) checks the `[limits]` verdict in the
text `Limits` line (rejected, then accepted), the `--ci` stderr line, JSON `run.limits`, SARIF `properties.limits`,
the GitHub annotation, job summary and `limits` step output, exit `84` over a limit, and no trace without limits.
`tests/JT/ENGINE/JT_ENGINE_JCCS_Project.py` has `JT_project_config_limits` (template at schema 3 with an empty
`[limits]`, values read), `JT_check_project_limits` (verdict independent of `fail_on`, exit `84` when exceeded) and,
in `JT_project_config_errors`, `version = 1` and `version = 2` (files of JCCS 2.x) and `version = 4`.

The result cache tests of `Check` are `JT_check_cache_config_keys`, `JT_check_cache_flags`,
`JT_check_cache_directory_resolution`, `JT_check_cache_paths`, `JT_check_cache_runs` and `JT_check_cache_after_fix`
(`tests/JT/APPLICATION/JT_APPLICATION_JCCS_Check.py`). `tests/JT/ENGINE/JT_ENGINE_JCCS_Incremental.py` compares every
cached run with an uncached one; a change of the cache keys or of a cross-file primitive needs a case there.

The history tests of `Insights` are `JT_store_location`, `JT_store_write_read`, `JT_store_unusable` and
`JT_git_metadata` (`tests/JT/ENGINE/JT_ENGINE_JCCS_Insights.py`). `tests/JT/APPLICATION/JT_APPLICATION_JCCS_History.py`
(`JTT_JCCS_APPLICATION_History`) has `JT_history_recording`, `JT_history_settings`, `JT_history_listing`,
`JT_history_graph_and_projects`, `JT_history_forget` and `JT_history_refusals`; it passes `JCCS_GLOBAL_DIR` set to a
temporary directory in the environment of each run (`_run`), and a terminal stream (`TerminalStream`) for the
`--forget` confirmation.

`tests/JT/RULES/JT_RULES_JCCS_Rationales.py` (`JTT_JCCS_RULES_Rationales`) enforces plan 15 §11 on every built-in
rule: `JT_every_builtin_rule_has_a_rationale` (rationale, advice, current schema), `JT_rationale_lead_fits_one_line`,
`JT_rationale_length_is_bounded`, `JT_rationale_is_not_the_summary`, `JT_rationale_has_no_markup`,
`JT_rationale_has_no_tone_words`, `JT_rationale_has_no_digit_limit`, and `JT_internal_codes_are_explained` (every
`jccs/` code of `sources/constants.py` is in `INTERNAL_CODES`). `JT_loader_rule_schemas`
(`tests/JT/RULES/JT_RULES_JCCS_Loader.py`) covers schemas 2 to 5, the refusal of `advice` in schema 2 and of
`where.field.<name>` / `where.min_lines` before schema 5.

`tests/JT/APPLICATION/JT_APPLICATION_JCCS_Explain.py` (`JTT_JCCS_APPLICATION_Explain`) has `JT_explain_rule_text`,
`JT_explain_resolution`, `JT_explain_project_values`, `JT_explain_examples_and_json`, `JT_explain_list`,
`JT_explain_refusals`, `JT_check_explain` and `JT_check_explain_sarif_html` (SARIF `help.markdown` and `helpUri`,
the collapsed html panel, JSON `advice`, and neither addition without the flag); `_project` builds a temporary
project with a first check run, and
`JT_explain_project_values` compares the project tree before and after `explain`. `JT_completion_explain_codes`
(`tests/JT/APPLICATION/JT_APPLICATION_JCCS_Completion.py`) checks the `explain` codes in the three scripts.

`tests/JT/APPLICATION/JT_APPLICATION_JCCS_Stats.py` (`JTT_JCCS_APPLICATION_Stats`) has `JT_stats_measures`
(`density`, `directory_of`), `JT_stats_snapshot` (a full `check` writes `projects/<id>.json`; a partial run,
`--no-history` and `--ci` keep it; `history --forget` removes it), `JT_stats_text` (a file changed after the check
does not change the output), `JT_stats_sections_and_top`, `JT_stats_wording` (totals with their meaning and the
score, `failing` and `all` columns, rule titles, `(root)`, `n/a`, rows without failing findings left out unless
`--all-rows`, the Next block, JSON titles and every row), `JT_stats_json`, `JT_stats_graph` (one legend line,
`1 of 1`, severity notes) and `JT_stats_thresholds_and_refusals` (exit `2` for removed flags and path operands,
exit `4` without a recorded check or a global directory). Its `_project` builds a project (git marker and sample
files) with `JCCS_GLOBAL_DIR` in the temporary directory, then runs one full `check` so that the project has a
snapshot. `JT_history_settings` empties the global directory with `shutil.rmtree`, since it now holds a `projects/`
folder.

`tests/JT/APPLICATION/JT_APPLICATION_JCCS_Score.py` (`JTT_JCCS_APPLICATION_Score`) has `JT_score_badge` (the same
score gives the same SVG, grade colour, no script, shields key names, `text_width`), `JT_score_text` (the score
equals `run.score` of the snapshot, the text explains each line, a file added after the check does not change the
output, a second check gives a `Trend` line), `JT_score_outputs` (JSON keys, `--shields`, `--badge` with
`--shields`, `--strict`, `--fail-under` exit `84` and `passed`) and `JT_score_refusals` (exit `2` for `--json` with
`--shields`, `--fail-under 101`, a path, `--last`, `--no-cache`; exit `4` without a recorded check, without a global
directory, and for an unwritable badge after the score is printed). Its `_project` builds a project with
`JCCS_GLOBAL_DIR` in the temporary directory and runs one full `check`, as the `Stats` group does.

`tests/JT/APPLICATION/JT_APPLICATION_JCCS_Doctor.py` (`JTT_JCCS_APPLICATION_Doctor`) has `JT_doctor_report` (every
group, a status per check, the summary, `--offline`, and the tree of the project, `HOME` and the global directory
unchanged), `JT_doctor_completion` (old zsh script `error` and exit `4`, stale script repairable `warning`, current
script `ok`, foreign file `warning` without repair, rc loader `ok`), `JT_doctor_fix` (exit `2` without a terminal, a
declined answer changes nothing, `--fix -y --json` applies five repairs: completion, `.JCCS/`, mode `0700`, history
and snapshot moved aside, log written; then `Nothing to repair.`) and `JT_doctor_project_and_refusals` (corrupt cache
repairable `warning`, ignored local state `ok`, invalid configuration `error` and exit `4`, project checks `skipped`
outside a project with `root` `null`, exit `2` for `-y` without `--fix`, an unknown group and a `-r` that is not a
directory). Its `_sandbox` builds a temporary `HOME` with `SHELL=/bin/zsh`, a `JCCS_GLOBAL_DIR` path and a project in
a real git work tree; `_run` gives a `TerminalStream` stdin when an answer is typed. The doctor tests live in
`APPLICATION` and go through `run_main` (SETUP-24); the `SETUP` group holds the internals of `init` (§5.6).
`JT_JCCS_Constants` expects thirteen subcommands, `watch` among them.

`tests/JT/APPLICATION/JT_APPLICATION_JCCS_Watch.py` (`JTT_JCCS_APPLICATION_Watch`) has `JT_watch_first_run_and_quit`
(`q` on stdin after the first run: header, `New: 0  Fixed: 0  (first run)`, no ANSI and no footer off a terminal,
`.JCCS/status` written, no history file; `-f json` gives a `run` and a `stop` line; check display flags apply),
`JT_watch_refusals` (exit `2` for refused and unknown flags, W4, W5, out-of-range values; exit `4` for a missing root,
`3` for an invalid config at start), `JT_watch_settings_precedence` (flag, project, global, default),
`JT_watch_session_runs` (new and fixed against the last successful run, the error run and its frame, the `--report`
file rewritten, the hook variables and no hook after an error run), `JT_watch_poller_and_loop` (what is polled,
excluded and absent inputs, `changed_paths`; a burst debounced into one run with a fake poller, keyboard and clock)
and `JT_watch_notifications` (backend selection, command lines, the `--notify-on` table, rate limit, off after three
failures). `JT_watch_first_run_and_quit` also checks that `--group-by severity` applies to every run;
`JT_watch_refusals` covers W6 (`--group-by` with `-f json`), `--top 0` and `--top` with `--summary-only`.
`JT_SETUP_JCCS_Presets:JT_preset_sets_any_key` also sets a `[watch]` key and `[jccs] group_by`.

`tests/JT/APPLICATION/JT_APPLICATION_JCCS_Display.py` (`JTT_JCCS_APPLICATION_Display`) has `JT_group_by_layouts`
(`rule`, `severity` and `file` blocks, the config key as default and in `--report text:`), `JT_top_and_refusals`
(largest groups, hidden line, summary unchanged; K20, K21, K30), `JT_since_last` (no previous run notice, new
findings and `New: N  Fixed: M`, JSON `summary.since_last`, exit code unchanged, K22) and `JT_interactive_fix`
(`?`, `n`, `a`, `q` and end of input through a `TerminalStream` whose `isatty` is true, accepted fixes journaled;
K16, K17, K19).
`JT_completion_commands` (`JT_APPLICATION_JCCS_Completion.py`) checks that `watch --on-change` completes command
names in bash (`compgen -c`), zsh (`_cmdstring`) and fish (`__fish_complete_command`). `JT_completion_watch_groups`
checks that zsh offers the flags `watch` shares with `check` in their own `check options` group, after the flags of
`watch`, the global flags last in the `global` group, and that `check` has only its own and the global groups.
`JT_completion_zsh_compsys` checks the `-- options --` and `-- global options --` headers of `jccs init --` in a real
zsh. `JT_completion_every_flag` checks, in the three shells, that every command offers all its flags and only them, and
every fixed choice. `JT_completion_custom_rules` checks that the custom rules of the project are offered live
(`project:`, a custom code prefix, `[paths] rules_dir`, from a sub-folder) and never for an empty word, a built-in
prefix or outside a project.

`tests/JT/APPLICATION/JT_APPLICATION_JCCS_Init.py` (`JTT_JCCS_APPLICATION_Init`) has `JT_init_creates_and_is_idempotent`
(steps, next steps, a second run keeps everything, `--dry-run` writes nothing), `JT_init_presets_and_existing_config`
(preset rendering, untouched file replaced with the root `.gitignore` lines added, edited file kept or refused, an
unknown preset reported before the edited refusal, `.bak` then `.bak.1`, `--preset none`, an invalid preset naming its
file and the unknown selector, `--list-presets`), `JT_init_git_hook` (also the `jccs: warning:` lines of a nested
project and of `--hooks pre-commit` outside a work tree), `JT_init_pre_commit`, `JT_init_completion_and_prompt` and
`JT_init_wizard` (the default preset `epitech` in the steps, the listing and the wizard; the wizard question offers
`none`, `epitech`, `gnu`, `linux` and the global presets, grouped by ruleset, `strict` and `relaxed` absent), and
`JT_init_update_notice` (`--install-update-notice` alone writes the block of the login shell and stores
`notice = shell` with nothing else set up, `--dry-run` writes nothing, `--remove-update-notice` removes it and stores
`notice = output`, the two flags together exit `2`, the wizard question takes the current choice as default). Together
they cover the
interactions I1 to I10, I12 to I15, I17 and I18 of plan 16 §3.11; I11 and I16 have no assertion of their own. Its
`_sandbox` builds a temporary `HOME` with `SHELL=/bin/zsh`, a global directory holding a `team` preset, and a project in
a git work tree; `_run` makes stdin and stdout terminals when answers are given; `_tree` snapshots folders for the
no-write checks. `JT_completion_presets` (`JT_APPLICATION_JCCS_Completion.py`) checks that `init --preset` completes
the built-in presets (`epitech`, `gnu`, `linux`, never `strict` or `relaxed`), the valid global preset names and
`none` in bash, zsh and fish;
`JT_completion_themes` checks that `ui --theme` completes `UI_THEME_NAMES` in the three shells.

`tests/JT/APPLICATION/JT_APPLICATION_JCCS_Clean.py` (`JTT_JCCS_APPLICATION_Clean`) covers `--clean`, `--clean-all` and
`--restore`; its `_run` makes stdin and stderr terminals when an answer is given, for the `--clean-all` question.

`tests/JT/APPLICATION/JT_APPLICATION_JCCS_Format.py` (`JTT_JCCS_APPLICATION_Format`, plan 34) runs `main(["format",
...])` with in-memory streams: `JT_format_in_place` (journal and rollback), `JT_format_idempotent`,
`JT_format_check_and_diff`, `JT_format_stdin`, `JT_format_select_and_ignore`, `JT_format_not_settled` (wraps
`handler.fix_project` to return a non-converged outcome, then restores it: exit `1`, files written anyway) and
`JT_format_refusals`. `JT_format_action_input` runs the `Run jccs format --check` and `Report result` steps of
`action.yml` in `bash` with a fake `jccs` function, and `JT_format_pre_commit_hook` reads the `jccs-format` entry of
`.pre-commit-hooks.yaml`. Its sample sources come from `JT_APPLICATION_JCCS_Check` (`HEADER`, `CLEAN_SOURCE`,
`_project`).

### 5.8 JT_UI

Aggregator `tests/JT/JT_UI.py` (`JTT_JCCS_UI`), imported last by `tests/__main__.py`. It has no import list:
`_load_groups` imports every `tests/JT/UI/JT_UI_JCCS_<Name>.py` in name order and exposes its `JTT_JCCS_UI_<Name>`
object, so a new group needs no aggregator change. Without Textual (`TEXTUAL_PRESENT` false), only the groups of
`TEXTUAL_FREE_GROUPS` run (`Keymap`, `JobsModel`, `ConsoleRunner`, `Coverage`) and `JT_ui_group_skipped` says so.
Textual is in the `dev` dependency group, so `make tests` runs every group.

| Group           | Tests                                                                                                                                                                                                                                 |
|-----------------|---------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------|
| `Keymap`        | `sources/ui/keymap.py`: no conflict, overrides, a digit per tab, key display, `[ui] keys` parsing                                                                                                                                     |
| `JobsModel`     | `sources/ui/jobs.py`: states of exit codes, lock groups, free limit, cancel rules, keys, output, input, check progress                                                                                                                |
| `ConsoleRunner` | `sources/ui/console/runner.py`: `ui` refused, leading `jccs`, groups, child commands, completion, history                                                                                                                             |
| `Coverage`      | `sources/ui/controls.py`: every flag of every command has a control or is console-only (ui/00 gate)                                                                                                                                   |
| `Shell`         | Disabled tabs, check at start, tab keys and clicks, overlays, console (a line right after a command ended), state file, invalid config, size, check workers (forkserver start, serial fallback toast, no `os.fork` from a job thread) |
| `Check`         | Run settings and their argv, Run panel, presets, persistence, Overview tiles and banners, long-run toast                                                                                                                              |
| `Findings`      | Filters, sort, groups, marks, summary, File screen, export dialog and parity with `--report`                                                                                                                                          |
| `Fixes`         | Fix session decisions, apply, journals, rollback, diff views, Fix all, Include unsafe fixes                                                                                                                                           |
| `Writes`        | Write invariants of plan 17 §9: journal, confirmation, hash guard, lock groups, reported results, unsafe accepted only                                                                                                                |
| `Live`          | Live stepper, back-off, notifications, hook, exports, session fields, parity with `jccs watch`                                                                                                                                        |
| `Rules`         | Change set, validation equal to `rule --set`, save parity and conflicts, custom rules, JSON copies                                                                                                                                    |
| `Explain`       | Explain viewer and browser equal to `jccs explain`, example modes, disable through the diff                                                                                                                                           |
| `Insights`      | History, stats and score payloads equal to the commands, store states, forget, record a full check                                                                                                                                    |
| `Project`       | Projects tab, init wizard equal to `jccs init`, configuration drafts and saves, maintenance, paths                                                                                                                                    |
| `System`        | Doctor, update (fake network, child install, restart), self-test, info, shell, logs; update notice banner and header mark                                                                                                             |
| `Parity`        | Same files and outputs as the command line for check, fix all, rule toggle, init, export, forget, console                                                                                                                             |
| `Addons`        | Project > Addons (list, check, test, export, enable, disable, settings, machine disable), `addons off`, addon rules, Language Select, E135 to E140, presets                                                                           |
| `Baseline`      | Plan 36 POLISH-03: Run panel baseline, no-baseline and changed-lines fields (argv, refusals, summary, saved), `ReportModel.known` and the Known toggle, `ProjectBackend.write_baseline`                                               |
| `Format`        | Plan 34 EDIT-05: `ProjectBackend.format_preview` and `format_write`, the Maintenance action (`f`, preview, cancel, write job)                                                                                                         |
| `Suppressed`    | Plan 25 in the UI: `ReportModel.suppressed`, since-last `suppressed` and banner, Findings toggle `u` and `suppressed <n>` tile, `directive:` detail line, no mark on a suppressed row, `jccs ui --no-suppressions`                    |
| `Accessibility` | Monochrome states as text, visible focus on every tab, a key for every mouse action, keyboard-only tour, ASCII symbol set (ui/11 §7.4)                                                                                                |
| `Cases`         | Common cases of `devs/plans/ui/10-common-cases.md` (UIQ-10): start-up variants, concurrent checks and cancels, Ctrl+C, resize with a modal, crash log, JCCS 2 configuration, addon crash banner; every case ID covered                |
| `Clipboard`     | `sources/ui/clipboard.py`: native tools by session, `native_copy` fallbacks; `JccsApp.copy_to_clipboard` (native, then OSC 52)                                                                                                        |
| `EndToEnd`      | Real engine (UIQ-12): verdict equal to `jccs check`, fix journal and `check --rollback`, live run after a change, `:test --list` child                                                                                                |
| `Visual`        | Text snapshots of every tab, overlay and modal at 80x24 and 160x50 in `tests/JT/UI/snapshots/`                                                                                                                                        |

Helpers (no tests), in `tests/JT/UI/`:

| Helper                                         | Use                                                                                               |
|------------------------------------------------|---------------------------------------------------------------------------------------------------|
| `helpers.py:FakeClock`                         | Monotonic and wall clock moved by the test                                                        |
| `helpers.py:StepExecutor`                      | Executor that runs job bodies when the test says so                                               |
| `helpers.py:FakeChild`, `FakeChildLauncher`    | Child processes with scripted output and exit codes                                               |
| `helpers.py:temporary_global`                  | Temporary `HOME` and `JCCS_GLOBAL_DIR`, never the real global directory                           |
| `helpers.py:make_project`                      | C project in a temporary directory, with or without `.JCCS/`                                      |
| `helpers.py:make_services`, `make_app`         | `Services` with in-memory streams, a `JccsApp` with the fakes given (UIQ-15) and addon candidates |
| `helpers.py:run_pilot`                         | `asyncio.run` around `App.run_test` (120x40 by default), animations off                           |
| `helpers.py:wait_for`, `wait_idle`, `show_tab` | Wait for a condition, for the end of jobs and mounts, for the mount of a shown tab                |
| `helpers.py:screen_text`, `tree_snapshot`      | Text of the screen; file contents of folders for no-write checks                                  |
| `fakes_check.py`, `fakes_fixes.py`             | `run_cli` (the command line for parity), reports, refusing fixers                                 |
| `fakes_live.py`                                | `FakePoller`, `RecordingNotifier`, `FakeHookRunner`, `live_backend`                               |
| `fakes_system.py`                              | `FakeNetwork`, fake builds and install targets, reporting launchers                               |

`make_app` turns the start-up doctor off unless `startup_doctor=True`, never prefetches the lazy tabs, and sends
copies to `helpers.COPIED`.

`JT_UI_JCCS_Addons` uses the addon sandbox of `tests/JT/ADDONS/sandbox.py` (`fake_with_rules`, `minimal`): its
candidates go to `Services.addon_candidates`, through `make_app(addon_candidates=...)` for pilots; the job services
copy them (`JobManager._services_for`). Its `AddonTestLauncher` runs the `addons --test` children in the test process
with the same candidates. It never sees the addons installed on the machine.

Run one group with `uv run python -m tests.JT.UI.JT_UI_JCCS_<Name>`, the area with `uv run python -m tests.JT.JT_UI`.
`JCCS_UPDATE_SNAPSHOTS=1` rewrites the snapshots of `Visual` instead of comparing them.

Every `pilot.pause()` walks every widget of the screen (about 800 with every tab mounted), so it costs about 50 ms:
wait on a condition (`wait_for`, `wait_idle`) rather than adding pauses, and never wait for the end of the jobs
while a job of the test is held (a `wait_idle` then lasts its whole 30 s timeout; `Visual.capture(idle=False)`).
Lazy tabs (`TabPane.LAZY`) are mounted on their first show only: show a tab with `await helpers.show_tab(app, pilot,
tab, sub_tab)` (it waits for the mount) before querying its widgets; `wait_idle` also waits for `mounts_pending`.
`wait_for` polls with `asyncio.sleep(0.02)` and makes one `pilot.pause()` once the condition holds.

### 5.9 JT_LANG

Aggregator `tests/JT/JT_LANG.py` (`JTT_JCCS_LANG`), registered in `tests/__main__.py` (plan 20, section 10).

| Group      | Tests                                                                                                                                                                                                                                                                                                                       |
|------------|-----------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------|
| `Kinds`    | `vanilla_kinds`, `resolve_names`, `registry_refusals`, `applies_to_values`, `applies_to_refusals`, `custom_rule_language`                                                                                                                                                                                                   |
| `Assign`   | `vanilla_claims`, `claim_strengths`, `vanilla_wins_tie`, `files_entries`, `unchecked_languages`, `project_assignment`                                                                                                                                                                                                       |
| `Frontend` | `frontend_identity`, `frontend_vocabulary`, `analyse_never_raises`, `c_frontend_matches_build_unit`, `make_frontend_text_unit`, `project_language_unit`, `vocabulary_lookups`, `frontend_with_settings`, `frontend_with_project_files`, `frontend_syntax_errors`, `project_analysis_failure`, `context_view_shared_indexes` |
| `Verifier` | `c_verifier_unchanged`, `default_structure`, `token_verifier`, `no_verifier_no_fix` (through `fix_file`, with Make and a test-only language), `make_verifier` and `make_safe_fix` (plan 28 C11 and V-60)                                                                                                                    |
| `Make`     | `make_set_rules`, `make_selectors`, `makefiles_checked_by_default`, `makefiles_follow_c_set`, `makefile_only_selection`                                                                                                                                                                                                     |
| `Mixed`    | `mixed_demo_contracts`, `mixed_one_report`, `mixed_settings_reach_frontend`, `mixed_project_files`, `mixed_syntax_errors`, `mixed_analysis_error`, `mixed_hints_error`, `mixed_generic_fix`                                                                                                                                 |

`tests/JT/LANG/demo_addon/` is a test-only addon (`demo`, `*.demo` files) imported as `tests.JT.LANG.demo_addon`: a
frontend with a syntax tree, aliases of common token and node kinds, `hints`, a setting (`[addon:demo] keyword`) checked
by a settings validator (`settings.py:validate_settings`, `demo:E0001`; `CRASHVALIDATOR` makes it raise), a project
file (`demo.toml`, `keyword = <word>` lines; a malformed line is `demo:E0002` from `hints`) and deliberate bugs (`CRASH`
makes `analyse` raise, `HINTSBUG` makes `hints` raise), statement fields `unknown_call` and `verb`, a positional
context `in_loop` (`DemoUnit.node_contexts`), a fixer, and a ruleset `demo` whose
rules use the vanilla generic primitives (`manual_review`, `token_forbid`, `node_forbid`, `node_metric`, `naming`,
`text_regex`). Pass `ADDON` to `jccs_api.testing.run_check`, or to `jccs_api._rulesets.addon_set` for the registries.
The `Mixed`, `PrimitiveLanguages`, `Primitives`, `FIXERS/Registry`, `ENGINE/Incremental` and `ADDONS/Config`
groups use it.

### 5.10 JT_API

Aggregator `tests/JT/JT_API.py` (`JTT_JCCS_API`), registered in `tests/__main__.py` after `JT_LANG` (plan 19 §9).

| Group     | Tests                                                                                                                                                                                                                                                                                               |
|-----------|-----------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------|
| `Surface` | `surface_matches_snapshot`, `surface_all_names_exist`, `surface_versions`, `surface_typed_package`, `reexports_are_the_jccs_objects`, `no_internal_type_exported`, `project_view_is_narrow`, `fix_project_is_narrow`, `project_view_fast_path`, `import_is_light`, `sources_never_imports_jccs_api` |
| `Addon`   | Manifest objects (`addon_*`, `language_*`, `config_key_validation`, `lazy_references`), `require_revision`, `addon_error_definitions`, `check_manifest_*`, `addon_rule_pages`                                                                                                                       |
| `Testing` | The test kit on vanilla JCCS (`kit_vanilla_*`), broken frontends, `run_check`, `run_fix` (vanilla and with the sample addon, `languages`) and their refusals, the sample and fake addons, self-test cases, `contract_suite`                                                                         |

- `tests/JT/API/surface.json` is the snapshot of the public surface. Regenerate it after a deliberate change of
  `jccs_api`, together with `API_REVISION` or `API_VERSION` (`devs/docs/jccs_api.md` §4.2):

  ```bash
  uv run python -m tests.JT.API.JT_API_JCCS_Surface --update
  ```

- `tests/JT/API/fake_addon.py` holds no test. `addon_package(files=FAKE_FILES, overrides=)` is a context manager that
  writes an addon package to a temporary directory, puts it on `sys.path`, yields its imported `addon` module and
  removes every trace on exit. `FAKE_FILES` is a small sound addon, `jt_api_fake`, that imports only `jccs_api`: a
  text-only language `fake`, one primitive, one fixer, one error, one self-test case and a ruleset `fakeset` of the
  vanilla language `make`; `overrides` replaces or removes files to build broken variants.
- `fake_addon.py` also holds two context managers used by the `API` and `ADDONS` groups. `restored_imports()` restores
  `sys.path` on exit and forgets the modules imported from the entries added meanwhile (the official sample addon,
  imported from `addons/jccs-sample/` by `fixture_addons`, never stays in `sys.path` or `sys.modules`); modules of
  entries already on `sys.path` stay cached, so JCCS classes keep their identity. `environment(**values)` sets or
  removes variables of `os.environ` and restores them on exit.
- `JT_import_is_light` runs `import jccs_api` in a subprocess from the repository root.

### 5.11 JT_ADDONS

Aggregator `tests/JT/JT_ADDONS.py` (`JTT_JCCS_ADDONS`), registered in `tests/__main__.py` after `JT_API` (plan 18).

| Group                | Tests                                                                                                                                                                                                                                                                                                                                                                                                                                                                       |
|----------------------|-----------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------|
| `Versions`           | `version_parse`, `version_refusals`, `version_order`, `specifier_contains`, `requirement_parse`, `requirement_accepts`, `requirement_refusals`                                                                                                                                                                                                                                                                                                                              |
| `Discovery`          | `discovery_constants`, `discovery_entry_points`, `discovery_distribution_names`, `discovery_disable_variable`, `discovery_path_addon`, `discovery_path_refusals`, `discovery_path_shadows_installed`                                                                                                                                                                                                                                                                        |
| `Loader`             | `loader_parse_requirements`, `loader_enable`, `loader_version_mismatch`, `loader_requires`, `loader_requires_refusals`, `loader_api_mismatch`, `loader_invalid_manifests`, `loader_disabled`, `loader_statuses`                                                                                                                                                                                                                                                             |
| `AddonSet`           | `set_empty`, `set_fake_addon`, `set_qualified_registries`, `set_kind_conflicts`, `set_broken_references`, `set_resolve_reference`                                                                                                                                                                                                                                                                                                                                           |
| `Config`             | `config_defaults`, `config_languages`, `config_addons_enable`, `config_addon_section`, `config_rulesets`, `config_files`, `config_global_disable`, `config_addon_validation`                                                                                                                                                                                                                                                                                                |
| `Fixtures`           | `official_addons`, `fixture_addons`, `fixture_addon_set`, `manifest_candidate`, `sample_examples` (every sample example, and a broken copy)                                                                                                                                                                                                                                                                                                                                 |
| `NativeSuppressions` | Native forms of a test tool on the demo addon: line and next-line forms through the `names` table, the JCCS form in an addon language, foreign names silent, bare forms ignored, `native = none`, unknown tool (exit 3), `require-reason`; declaration refusals of `NativeSuppression` (separator that matches nothing or does not compile, examples) and `Language`; header forms; the `jccs addons --test` cases of `NativeExample` (pass, other codes, shadowed, unread) |

`tests/JT/ADDONS/sandbox.py` holds no test. `addon_sandbox()` is a context manager that yields an `AddonSandbox`, a
temporary directory of path addons (the layout `JCCS_ADDON_PATH` reads), and on exit removes the directory, the
imported modules and their `sys.path` entries:

| Method                                             | Writes                                                                                        |
|----------------------------------------------------|-----------------------------------------------------------------------------------------------|
| `fake(name=, version=, replace=)`                  | A renamed copy of `FAKE_FILES` (`tests/JT/API/fake_addon.py`); `replace` edits its `addon.py` |
| `fake_with_rules(name=, version=)`                 | The same, plus the ruleset `fakelang` of its own language (`FAKELANG_FILES`)                  |
| `minimal(name, version=, api=, requires=, extra=)` | A manifest with no language, reference or data                                                |
| `sample_copy(edits=)`                              | A copy of `addons/jccs-sample` under a new package name, with text edits (broken variants)    |
| `candidates(*directories)`                         | The `AddonCandidate`s of some directories, as `path_candidates` reads them                    |

The text edits of `fake(replace=)` and `sample_copy(edits=)` raise `ValueError` when an old text is not found, so a
broken variant never silently tests the sound addon.

Tests pass the candidates through `Services(addon_candidates=...)` or set `JCCS_ADDON_PATH` in the environment of
`run_main`; neither touches the real Python environment. `JT_APPLICATION_JCCS_Addons`,
`JT_APPLICATION_JCCS_AddonRuns`, `JT_APPLICATION_JCCS_AddonTests` and `JT_ENGINE_JCCS_AddonPlan` use the same sandbox.

The official sample addon is the fixture of the addon tests (ADD-12, ADD-15): `sources/addons/testing.py:fixture_addons`
gives its candidates from `addons/jccs-sample/`, `fixture_addon_set` its loaded `AddonSet`
(`devs/docs/sources/addons.md` §3.8).

`JT_ADDONS_JCCS_Install.py` is an opt-in group, not imported by `tests/JT/JT_ADDONS.py`: it builds the sample wheel
with `uv build --offline`, installs it with `uv pip install --offline --no-deps --target` and runs `jccs addons`,
`jccs addons --test sample` and `jccs check` with that directory on `PYTHONPATH`, in about one second. It needs `uv`
and hatchling in the uv cache.

### 5.12 JT_DOCTOR

Aggregator `tests/JT/JT_DOCTOR.py` (`JTT_JCCS_DOCTOR`), registered in `tests/__main__.py` after `JT_SETUP` (plan 29,
section 6.1): `jccs doctor` against a sandbox machine, through `sources/application.py:main` in this process.

| Group      | Tests                                                                                                                                                                                                                                                                                                                 |
|------------|-----------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------|
| `Faults`   | `baseline_healthy`, `faults_combined`, and one `fault_<id>` per fault below, generated from `faults.py:FAULTS`                                                                                                                                                                                                        |
| `Coverage` | `coverage_ids_match_code`, `coverage_every_check_has_a_fault`, `coverage_faults_documented`                                                                                                                                                                                                                           |
| `Contract` | `contract_fix_needs_terminal_or_yes`, `contract_failing_repair_reported`, `contract_foreign_files_untouched`, `contract_doctor_writes_nothing_with_stores`, `contract_addon_copies_through_links`, `contract_confirm_needs_an_answer`, `contract_installer_failure_reported`, `contract_history_records_after_repair` |
| `Install`  | Opt-in (`make tests-doctor-install`): `install_checkout`, `install_pipx`, `install_uv_tool`, `install_pip_venv`, `install_pip_user`                                                                                                                                                                                   |

- `tests/JT/DOCTOR/sandbox.py` holds no test. `sandbox(setup=None)` yields a `Sandbox`: its own `HOME`, `XDG_*`,
  `PIPX_HOME`, `PIPX_BIN_DIR` and `JCCS_GLOBAL_DIR` (created, mode `0700`), a `PATH` of a fake-command directory (with a
  healthy `jccs` launcher) and the directory of `git`, and a git project with `.JCCS/`. `run` calls `main` with its
  environment and `patches` (attributes replaced during the run); `doctor` returns the checks of
  `doctor --offline --json` by ID; `fix` runs `doctor --offline --fix -y`; `fix_asking(answers)` runs
  `doctor --offline --fix` on a fake terminal that answers each question in turn; `command` writes a fake command that
  records its arguments in `calls/<name>.log` (`recorded`), runs `calls/<name>.py` when it exists and exits with the
  status in `calls/<name>.status` (0 by default): the fake installers `uv`, `pipx` and `make` are such commands; `tree`
  lists every file with its mode and hash; `addon_box` gives an `AddonSandbox` (section 5.11) for broken addons. The
  completion files of the system are left out, so the machine never changes a result.
- `tests/JT/DOCTOR/faults.py` holds the `Fault`s: ID, check, status, level (`auto`: `fixable`; `confirm`: asked one by
  one; `hint`), `apply`, the expected message text, `repaired` (the state after `--fix`), `changes` (path prefixes the
  repair may touch) and `installer` (the fake command and arguments a `confirm` repair must run).
- Each `fault_<id>` test runs four steps: `doctor` reports the check with its status, message and level, and writes
  nothing; `--fix -y` repairs an `auto` fault (`repaired`, the check `ok` again) and leaves a `hint` fault untouched;
  for a `confirm` fault, `--fix -y` runs nothing and lists it as needing a terminal, then `fix_asking("y")` runs it (the
  `installer` call is checked); a second `--fix` repairs nothing; the tree changes only under `changes` and the repair
  log, and no file disappears without its `.corrupt-` or `.bak-` copy.
- Faults with status `ok` and no level replay an incident `doctor` cannot see (a LIMIT): the test checks it stays `ok`
  and `--fix` changes nothing (`hook_blocks_commits`). The incident replays of plan 29 section 6.2 are
  `pip_user_shadow`, `pipx_force_lost_addons`, `checkout_venv_gone`, `hook_blocks_commits`, `history_read_only`,
  `history_sidecars_read_only`, `bad_interpreter` and `stdout_latin1`; the pipx "no preinstall history" incident has
  no fault (it needs the metadata of an older pipx) and is a troubleshooting entry only.
- `JT_DOCTOR_JCCS_Install.py` is an opt-in group, not imported by `tests/JT/JT_DOCTOR.py` (`make tests-doctor-install`,
  run by the `Doctor install tests` workflow):
  it copies the checkout (the files git knows, with `uv.lock`), commits the copy, builds its wheel as a PyPI release,
  then installs it by `make install` (checkout), `pipx install --backend uv` with a moved `PIPX_HOME`,
  `uv tool install` with a moved `UV_TOOL_DIR`, a `python -m venv`, and a `pip install --user` layout; every install
  runs offline (`UV_OFFLINE`). Before the group, the target installs the dependencies of JCCS into a throwaway venv,
  online, so that the uv cache holds the registry entries an offline `uv pip install` reads: a `uv sync` alone does
  not cache them, and a fresh cache (a CI runner) failed every method but the checkout. Offline, that step only
  warns. Each `jccs` runs `doctor --json` with its own home and a `PATH` without the user's
  `jccs`: the install method, the launchers, and the addon installer `--fix --no-install` would offer. The checkout
  test removes a dependency (the missing-module error, then `uv sync`); the pipx test removes the link and lets
  `doctor --fix` run the real `pipx reinstall` after a `y` on a pseudo-terminal.
- `Coverage` checks `sources/constants.py:DOCTOR_CHECK_IDS` against the runs and the literal IDs of
  `sources/setup/doctor.py`, a fault (or an `UNBREAKABLE` reason) per check, a fault of the same level for every check a
  run gives an `auto` or `confirm` repair, and that each fault is listed here.

| Fault                              | Check                     | Status    | Level   |
|------------------------------------|---------------------------|-----------|---------|
| `old_python`                       | `install.python`          | `error`   | hint    |
| `dependency_missing`               | `install.dependencies`    | `error`   | confirm |
| `rules_broken`                     | `install.rules`           | `error`   | confirm |
| `unknown_method`                   | `install.method`          | `warning` | hint    |
| `no_jccs_on_path`                  | `install.path`            | `warning` | hint    |
| `pip_user_shadow`                  | `install.launchers`       | `warning` | hint    |
| `foreign_interpreter`              | `install.launchers`       | `warning` | hint    |
| `pipx_link_taken`                  | `install.pipx`            | `warning` | confirm |
| `pipx_bad_interpreter`             | `install.interpreters`    | `error`   | confirm |
| `checkout_launcher_shadow`         | `install.launchers`       | `warning` | confirm |
| `update_unreachable`               | `install.update`          | `warning` | hint    |
| `bash_completion_stale`            | `shell.completion.bash`   | `warning` | auto    |
| `zsh_completion_old`               | `shell.completion.zsh`    | `error`   | auto    |
| `fish_completion_foreign`          | `shell.completion.fish`   | `warning` | hint    |
| `no_project_directory`             | `project.directory`       | `warning` | auto    |
| `config_invalid`                   | `project.config`          | `error`   | hint    |
| `custom_rule_invalid`              | `project.rules`           | `error`   | hint    |
| `cache_too_large`                  | `project.cache`           | `warning` | auto    |
| `cache_corrupt`                    | `project.cache`           | `warning` | auto    |
| `journal_unreadable`               | `project.journal`         | `warning` | auto    |
| `hook_stale`                       | `project.hooks`           | `warning` | auto    |
| `gitignore_incomplete`             | `project.gitignore`       | `warning` | auto    |
| `global_mode_open`                 | `global.directory`        | `warning` | auto    |
| `global_read_only`                 | `global.directory`        | `error`   | hint    |
| `global_config_invalid`            | `global.config`           | `error`   | hint    |
| `history_corrupt`                  | `global.history`          | `error`   | auto    |
| `history_read_only`                | `global.history`          | `warning` | auto    |
| `history_sidecars_read_only`       | `global.history`          | `warning` | auto    |
| `snapshot_invalid`                 | `global.projects`         | `warning` | auto    |
| `no_git`                           | `integrations.git`        | `warning` | hint    |
| `addon_manifest_invalid`           | `addons.broken.manifest`  | `error`   | hint    |
| `addon_api_newer`                  | `addons.future.api`       | `error`   | hint    |
| `addon_slow_import`                | `addons.slow.startup`     | `warning` | hint    |
| `pipx_force_lost_addons`           | `addons.project`          | `error`   | confirm |
| `addon_path_set`                   | `environment.addons`      | `warning` | hint    |
| `addons_disabled_set`              | `environment.addons`      | `warning` | hint    |
| `bad_interpreter`                  | `install.interpreters`    | `error`   | hint    |
| `checkout_venv_gone`               | `install.checkout`        | `error`   | confirm |
| `pipx_not_on_path`                 | `install.pipx_path`       | `warning` | hint    |
| `textual_other_version`            | `install.ui`              | `warning` | confirm |
| `no_home`                          | `environment.home`        | `error`   | hint    |
| `global_dir_file`                  | `environment.global_dir`  | `error`   | hint    |
| `global_dir_relative`              | `environment.global_dir`  | `error`   | hint    |
| `update_notice_missing`            | `shell.update_notice`     | `warning` | confirm |
| `update_notice_stray`              | `shell.update_notice`     | `warning` | confirm |
| `update_notice_stale`              | `install.update_notice`   | `warning` | auto    |
| `stdout_latin1`                    | `environment.encoding`    | `warning` | hint    |
| `dumb_terminal`                    | `environment.terminal`    | `warning` | hint    |
| `prompt_without_jccs`              | `shell.prompt`            | `warning` | hint    |
| `project_read_only`                | `project.writable`        | `error`   | hint    |
| `config_old_schema`                | `project.schema`          | `warning` | confirm |
| `config_newer_schema`              | `project.schema`          | `error`   | hint    |
| `precommit_rev_old`                | `project.hooks`           | `warning` | confirm |
| `precommit_not_installed`          | `project.hooks`           | `warning` | hint    |
| `hook_languages_unchecked`         | `project.hook_languages`  | `warning` | hint    |
| `hook_blocks_commits`              | `project.hook_languages`  | `ok`      | -       |
| `history_old_store`                | `global.history_old`      | `warning` | hint    |
| `backups_large`                    | `global.backups`          | `warning` | hint    |
| `notify_wanted_missing`            | `integrations.notify`     | `warning` | hint    |
| `precommit_missing_tool`           | `integrations.pre_commit` | `warning` | hint    |
| `action_old`                       | `integrations.action`     | `warning` | hint    |
| `addon_requires_other`             | `addons.needy.requires`   | `error`   | confirm |
| `addon_installed_twice`            | `addons.twice.copies`     | `warning` | hint    |
| `installed_addon_manifest_invalid` | `addons.cracked.manifest` | `error`   | confirm |
| `installed_addon_api_newer`        | `addons.ahead.api`        | `error`   | confirm |

`UNBREAKABLE` is empty since plan 29 M3: every check has a fault.

### 5.13 ARCHIVE (opt-in)

`tests/JT/ARCHIVE/JT_ARCHIVE_JCCS_Matrix.py` (`JTT_JCCS_ARCHIVE_Matrix`) is the feature matrix of plan 33 (ARCH-08):
every subcommand run through one command, checked for its exit code and a key line of its output. The command is
`JCCS_TEST_COMMAND` (the launcher of an unpacked archive, set by `scripts/build_archive.py --test`) or `bin/jccs` of
this checkout. Each test has its own `HOME` and scratch git project, and `PATH` holds the system tools only.

| Test                                | Checks                                                                                  |
|-------------------------------------|-----------------------------------------------------------------------------------------|
| `JT_matrix_version_and_info`        | `--version`, `info --build` (from an archive: `source: archive`)                        |
| `JT_matrix_check_fix_rollback`      | `check` exit 84, `--fix --diff`, `--fix` then `--rollback latest`                       |
| `JT_matrix_parallel_and_cache`      | `-p 2` equals `-p 1`; a second run is served by the result cache                        |
| `JT_matrix_watch_once`              | `watch` reports, then stops on SIGINT                                                   |
| `JT_matrix_rules_and_explain`       | `rule --list`, `explain C-G1`                                                           |
| `JT_matrix_history_stats_score`     | `history`, `stats`, `score` after two recorded checks                                   |
| `JT_matrix_self_test_and_doctor`    | `test --filter 'selftest/*'` with no failure, `doctor --offline` exit 0                 |
| `JT_matrix_init_prompt_completion`  | `init --yes`, `prompt --shell bash`, `--completion bash`                                |
| `JT_matrix_update_check`            | From an archive only: `update --check` against a local fake GitHub API                  |
| `JT_matrix_ui_starts`               | `jccs ui` draws its tabs in a pseudo-terminal                                           |

It is not imported by `tests/__main__.py`: run it with `uv run python -m tests.JT.ARCHIVE.JT_ARCHIVE_JCCS_Matrix`.
`JCCS_TESTS_SKIP_UI_GROUPS` (comma-separated module names) leaves UI groups out of `JT_UI` (the archive test leaves
out `JT_UI_JCCS_Visual`).

## 6. Bridge with jccs test

`sources/subcommands/test/runner.py:jartest_cases` imports `tests.__main__`, walks `JTT_JCCS` and turns each test into
a `TestCase` with the ID `jartest/<area>/<group>/<name>`:

```text
JTT_JCCS / JTT_JCCS_CLI / JTT_JCCS_CLI_Parser / JT_is_flag_token
  -> jartest/CLI/Parser/is_flag_token
```

Each segment is the group name without its parent's name (`sources/subcommands/test/runner.py:_segment`). Each test
runs in a fresh `Benchmark` (`sources/subcommands/test/runner.py:jartest_call`), with its output captured and from the
repository root. A group or test added under `tests/` is therefore visible to `jccs test` with no change.

A test that needs a tool declares it after `fetch()` with `tests/JT/helpers.py:require(group, "JT_<name>",
program_command("git"))` (or `module_command("textual")`): it sets the JarTest context of the test with those setup
commands. When one fails, the test is not run and is reported `SKIP` with the command, by `python -m tests` (JarTest)
and by `jccs test` (`jartest_call` returns `STATUS_SKIPPED`; the environment the context set is restored). A test that
its group marked with `Benchmark.skip()` is `SKIP` too. `SKIP` never fails a run (exit 0); it is counted in the summary
line (`, <n> skipped`), the JSON report (`summary.skipped`, `status: "skipped"`, `TEST_REPORT_VERSION` 2) and JUnit
(`skipped`). Tests that skip only part of their checks (one shell of several) keep a visible
`Assertion(True, "<what> skipped: <why>")`.

## 7. Shared helpers

| Helper                                                       | Use                                                    |
|--------------------------------------------------------------|--------------------------------------------------------|
| `tests/JT/helpers.py:suite_exit_code`                        | Exit code of a group tree (section 4)                  |
| `tests/JT/helpers.py:expect_error`                           | Assert that a call raises a given error type           |
| `tests/JT/APPLICATION/JT_APPLICATION_JCCS_Entry.py:run_main` | Run `main(argv)` with in-memory streams in a directory |
| `tests/JT/APPLICATION/JT_APPLICATION_JCCS_Check.py:_project` | Create a project (git marker plus files) in a temp dir |
| `tests/JT/APPLICATION/JT_APPLICATION_JCCS_Check.py:HEADER`   | C file header, with `CLEAN_SOURCE` and `DIRTY_SOURCE`  |
| `tests/JT/ADDONS/sandbox.py:addon_sandbox`                   | Temporary path addons and their candidates (§5.11)     |
| `sources/addons/testing.py:fixture_addons`                   | Candidates of the official addons of `addons/` (§5.11) |

Assertions come from JarTest: `Assertion(condition, message)` and `Assertion.eq(actual, expected, message)`. Every
assertion carries a message that says what broke.

## 8. Adding tests

### 8.1 A test in an existing group

1. Add a function `JT_<what>_<case>()` to the group file, above the `Run` section. It takes no parameter.
2. Give it the project docstring layout (one sentence of behaviour, `Returns / None / Nothing`).
3. Use temporary directories for any file; never the repository.
4. Run the group: `uv run python -m tests.JT.<AREA>.JT_<AREA>_JCCS_<Name>`.

### 8.2 A new group

1. Create `tests/JT/<AREA>/JT_<AREA>_JCCS_<Name>.py`:

   ```python
   from jarbin_toolkit_jartest import JarTest, Assertion

   from tests.JT.helpers import suite_exit_code


   def JT_example_behaviour() -> None:
       """
           One sentence: the behaviour under test.

           Returns
           ----------
           None
               Nothing.
       """
       Assertion.eq(1 + 1, 2, "addition broke")


   # ---------------------------------------------------------------------------
   # Run
   # ---------------------------------------------------------------------------

   # Test group of <what it covers>.
   JTT_JCCS_<AREA>_<Name>: JarTest = JarTest()
   JTT_JCCS_<AREA>_<Name>.fetch()

   if __name__ == "__main__":
       JTT_EXIT_CODE: int = JTT_JCCS_<AREA>_<Name>.run()
       raise SystemExit(JTT_EXIT_CODE or suite_exit_code(JTT_JCCS_<AREA>_<Name>))
   ```

2. Import its object in the aggregator `tests/JT/JT_<AREA>.py`, after the existing imports:

   ```python
   from .<AREA>.JT_<AREA>_JCCS_<Name> import JTT_JCCS_<AREA>_<Name>
   ```

3. Add a row to the table of section 5.

A group of the `UI` area skips step 2: `tests/JT/JT_UI.py` imports every `JT_UI_JCCS_<Name>.py` it finds. Add the
group to `TEXTUAL_FREE_GROUPS` when it never imports Textual.

### 8.3 A new area

1. Create `tests/JT/<AREA>/__init__.py` (empty) and its first group (8.2).
2. Create the aggregator `tests/JT/JT_<AREA>.py`:

   ```python
   from jarbin_toolkit_jartest import JarTest

   from .helpers import suite_exit_code

   from .<AREA>.JT_<AREA>_JCCS_<Name> import JTT_JCCS_<AREA>_<Name>


   # ---------------------------------------------------------------------------
   # Run
   # ---------------------------------------------------------------------------

   # Test group of sources/<package>/.
   JTT_JCCS_<AREA>: JarTest = JarTest()
   JTT_JCCS_<AREA>.fetch()

   if __name__ == "__main__":
       JTT_EXIT_CODE: int = JTT_JCCS_<AREA>.run()
       raise SystemExit(JTT_EXIT_CODE or suite_exit_code(JTT_JCCS_<AREA>))
   ```

3. Import it in `tests/__main__.py` with the other areas: `from .JT.JT_<AREA> import JTT_JCCS_<AREA>`.
4. Add the area to sections 3 and 5.

### 8.4 A new global group

For a top-level module of `sources/` (like `constants.py`, `enums.py`):

1. Create `tests/JT/JT_JCCS_<Name>.py` with the group template of 8.2 and the object `JTT_JCCS_<Name>`.
2. Import it in `tests/__main__.py` with the other global groups: `from .JT.JT_JCCS_<Name> import JTT_JCCS_<Name>`.

### 8.5 Done when

- `make tests` passes and shows the new tests.
- `bin/jccs test --list --filter jartest/<AREA>` lists them.

## 9. Naming

| Item          | Pattern                    | Example                     |
|---------------|----------------------------|-----------------------------|
| Area folder   | `<AREA>` uppercase         | `ENGINE`                    |
| Aggregator    | `JT_<AREA>.py`             | `JT_ENGINE.py`              |
| Group file    | `JT_<AREA>_JCCS_<Name>.py` | `JT_ENGINE_JCCS_Runner.py`  |
| Global file   | `JT_JCCS_<Name>.py`        | `JT_JCCS_Enums.py`          |
| Group object  | `JTT_JCCS_<AREA>_<Name>`   | `JTT_JCCS_ENGINE_Runner`    |
| Test function | `JT_<subject>_<case>`      | `JT_runner_crash_isolation` |
| Helper        | `_name` or no `JT_` prefix | `_project`, `run_main`      |

## 10. Invariants and limits

INVARIANT: every test module is runnable alone and exits non-zero on failure (`suite_exit_code` in each `Run` section).
INVARIANT: tests write only in temporary directories; the repository is never modified by `make tests`.
LIMIT:     `fetch()` collects every global `JT_*` callable, including one imported from another module: import helpers
by a name without the `JT_` prefix, never a test function.
LIMIT:     `fetch()` collects every global `JarTest` object: a group file MUST NOT import another group's `JTT_*`
object, only aggregators do.
INVARIANT: no test records into the real `~/.JCCS-global`: `run_main` passes an empty environment (no `HOME`, so no
global directory) and the history tests set `JCCS_GLOBAL_DIR` to a temporary directory.
LIMIT:     tests needing external tools (git, bash, zsh, fish) run only the parts whose tool is installed.
INVARIANT: the shell completion tests give the same result with fish 3 and 4 (only the candidates that start with the
completed word are compared) and with a zsh that colours the completed word (escapes removed), as on the Ubuntu
runner of the CI.
INVARIANT: `JT_UI_JCCS_Visual` shows the built-in rules through a link in its HOME (`BUILTIN_RULES_LINK`), so that
Project > Paths has the same path and column widths on every machine (the CI failed on it from 3.3.0 to 3.5.1).
LIMIT:     without Textual, `JT_UI` runs only `TEXTUAL_FREE_GROUPS`; the pilot, parity and snapshot groups are skipped.
LIMIT:     `JCCS_UPDATE_SNAPSHOTS=1` makes `JT_UI_JCCS_Visual` write `tests/JT/UI/snapshots/` in the repository; without
it the group only reads them.
INVARIANT: UI tests never use the real global directory or a real terminal: `temporary_global`, `make_services` and
Textual pilots (`run_pilot`).
LIMIT:     the timeout test of `JT_APPLICATION_JCCS_Test` needs POSIX interval timers and is skipped elsewhere.
LIMIT:     `JT_APPLICATION_JCCS_Test` runs `jccs test` on filtered subsets only; running the whole suite from inside
the suite would recurse.
LIMIT:     `JT_APPLICATION_JCCS_Doctor` runs every check with `--offline`: `install.update` online and the
`project.gitignore` repair have no test.
LIMIT:     the install path of an addon (`JT_ADDONS_JCCS_Install`) is opt-in: `make tests` does not build wheels.
LIMIT:     the install matrix of `doctor` (`JT_DOCTOR_JCCS_Install`) is out of `make tests` and runs outside a
           sandbox that keeps the uv cache read-only; its own workflow runs it, in parallel with `make tests`
           and `make tests-addons`.
LIMIT:     `python -m tests.JT.API.JT_API_JCCS_Surface --update` writes `tests/JT/API/surface.json` in the repository;
without it the group only reads the snapshot.

## 11. Suites of the official addons

Each official addon (`addons/jccs-<name>/`) has its own JarTest suite, with the layout of JCCS: `tests/__main__.py`
(`JTT_<NAME>`), `tests/JT/JT_<AREA>.py` aggregators, groups under `tests/JT/<AREA>/`, and its own `helpers.py`
(`suite_exit_code`): an addon suite imports `jccs_api` and the addon, never `sources` nor the JCCS `tests` package.

`make tests-addons` runs, for every folder of `ADDON_DIRS` (`addons/jccs-*/` with a `pyproject.toml`), from that
folder:

```bash
PYTHONPATH=<repo>/addons/jccs-<name> JCCS_ADDON_PATH=<repo>/addons/jccs-<name> uv run --project <repo> python -m tests
```

Every suite runs even when one fails; the target fails when any suite fails (ADD-21). `make tests` does not run it:
the addon suites run with `make tests-addons` only.

| Suite of `jccs-sample` | Groups                                                                                                          |
|------------------------|-----------------------------------------------------------------------------------------------------------------|
| `JTT_SAMPLE_CONTRACT`  | `jccs_api.testing.addon_contract_suite(ADDON, SAMPLES)`: manifest, rules, primitives, fixers, frontend          |
| `JTT_SAMPLE_UNITS`     | `Frontend` (tokenizer, statements, frontend, verifier), `Parts` (manifest, primitives, error, cases)            |
| `JTT_SAMPLE_RUNS`      | `Check`: `run_check` (default set, `languages`, vanilla primitives, strict set and `max_statements`), `run_fix` |

INVARIANT: an addon suite never imports `sources` (it is the suite an external addon would have).
