# tests

Code:    tests/, sources/subcommands/test/, Makefile
Plans:   devs/plans/11-testing-and-quality-assurance.md, devs/plans/14-watch-and-shell.md, devs/plans/15-explanations.md,
         devs/plans/16-project-setup.md, devs/plans/07-automatic-fixing.md, devs/plans/08-output-and-reporting.md,
         devs/plans/ui/11-testing.md, devs/plans/22-rulesets.md
Checked: 2026-12-10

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

| Command                                                  | Runs                                                   |
|----------------------------------------------------------|--------------------------------------------------------|
| `make tests`                                             | `uv run python -m tests`: every group, JarTest display |
| `uv run python -m tests.JT.JT_ENGINE`                    | One area and its groups                                |
| `uv run python -m tests.JT.ENGINE.JT_ENGINE_JCCS_Runner` | One group                                              |
| `bin/jccs test --filter jartest/ENGINE`                  | Same tests through the JCCS runner (filter, seed, ...) |
| `bin/jccs test --list --filter jartest`                  | IDs of every JarTest test, without running them        |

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
    JT_SETUP.py      SETUP/        area
    JT_APPLICATION.py APPLICATION/ area
    JT_UI.py         UI/           area (auto-discovered groups, helpers.py, fakes_*.py, snapshots/)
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
| `JT_RULES`          | `sources/rules/`, `sources/configs/ini.py` and the rationales of the built-in rules      |
| `JT_ENGINE`         | `sources/engine/`, `sources/cache/`, `sources/insights/`, `sources/configs/project.py`   |
| `JT_FIXERS`         | `sources/fixers/`                                                                        |
| `JT_SETUP`          | `sources/setup/` (file operations of `init`), `sources/configs/preset.py`                |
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

| Group     | Tests                                                                                                                    |
|-----------|--------------------------------------------------------------------------------------------------------------------------|
| `Source`  | File kinds, line splitting and ends of line, decoding, visual columns                                                    |
| `Lexer`   | Lossless tokenisation, positions, directives, comments, strings, splices                                                 |
| `Parser`  | Syntax tree: functions, declarations, statements, records, error recovery                                                |
| `Project` | `build_project_context`: files, cross-file typedef names, indexes                                                        |
| `Facts`   | `FileFacts` JSON round trip, lexical names, lazy units, dependency digest, facts-only context gives the same diagnostics |

### 5.3 JT_RULES

| Group                 | Tests                                                                           |
|-----------------------|---------------------------------------------------------------------------------|
| `Ini`                 | Strict INI reader: sections, values, code lines, errors with line numbers       |
| `Arguments`           | Rule argument types, `@argument` references, conversions                        |
| `Loader`              | `.ini` rule schema: defaults, full rule, errors and hints, schemas 2 to 4       |
| `Catalog`             | Built-in rules load, selectors and aliases                                      |
| `Rulesets`            | Set files, prefixes, unique codes, default set, one set per language, errors    |
| `Selection`           | `--ruleset`, `[rulesets]`, single rules of other sets, custom rules, groups     |
| `Linux`               | Identity, examples, a clean and a sample project of the 32 rules of `linux`     |
| `Gnu`                 | Identity, categories, examples and a sample project of the 49 rules of `gnu`    |
| `Primitives`          | Check primitives on small sources (text, tokens, layout)                        |
| `Primitives_Extended` | Structural primitives, GNU parameters, virtual fields, comment and scope checks |
| `Primitives_Kernel`   | Primitives of the `linux` set: tabs, token gaps, braces, constructs, macros     |
| `Rationales`          | Rationale and advice of every built-in rule (plan 15 §11), `INTERNAL_CODES`     |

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
  `JT_linux_rules_identity` and `JT_gnu_rules_identity` (qualified ID, `LNX-` or `GNU-` code, `[standard] ref`,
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

| Group         | Tests                                                                                                                                                                                                                       |
|---------------|-----------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------|
| `Plan`        | Active plan: default selection, enable/disable, `--only`, overrides                                                                                                                                                         |
| `Runner`      | `run_plan`: targets and file kinds, crash isolation, de-duplication, fingerprints                                                                                                                                           |
| `Examples`    | Every `[example:*]` of every built-in rule, findings and fixes (`engine/examples.py`)                                                                                                                                       |
| `Project`     | Globs, discovery (git, walk, ignored root), `.JCCS` creation, root and config, schema 2 and `[limits]`, limits verdict, `check_project`                                                                                     |
| `Cache`       | `CacheStore` round trip, mismatch wipe, corrupted file, unwritable directory, lock, pruning; `engine_fingerprint`; codec                                                                                                    |
| `Incremental` | Cold, warm and uncached runs equal; invalidation by content, typedef, new caller, settings, rename; spanning check; `--stdin`, corrupted and read-only cache; stable setting texts                                          |
| `Insights`    | Score formula vectors, grades, counted and review counts; status line, atomic write, never creates `.JCCS/`; global directory resolution, store write, read, prune and forget, private modes, unusable stores, git metadata |

### 5.5 JT_FIXERS

| Group    | Tests                                                                                   |
|----------|-----------------------------------------------------------------------------------------|
| `Fixers` | Registry against `fix.kind`, each fixer, rejected edits, encodings, passes, idempotence |

### 5.6 JT_SETUP

Aggregator `tests/JT/JT_SETUP.py` (`JTT_JCCS_SETUP`), imported by `tests/__main__.py` after `JT_FIXERS`. The doctor
checks are not here: they go through the command line in `JT_APPLICATION_JCCS_Doctor` (SETUP-24).

| Group       | Tests                                                                                                                                      |
|-------------|--------------------------------------------------------------------------------------------------------------------------------------------|
| `Presets`   | Preset reader, any `.jccs.ini` key, default rendering unchanged, `extends`, refusals, listing, built-in presets, `epitech`, `linux`, `gnu` |
| `Hooks`     | Git hook script, existing-hook table, backups and atomic writes, step lines, root `.gitignore`, wizard answers                             |
| `PreCommit` | `.pre-commit-config.yaml` creation and keep, insertion, refused layouts                                                                    |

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
`JT_pre_commit_insert` and `JT_pre_commit_refusals`.

### 5.7 JT_APPLICATION

| Group          | Tests                                                                                                                                                                                                           |
|----------------|-----------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------|
| `Entry`        | `main`: usage, help, version, paths, completion flag, error format, subcommand registry                                                                                                                         |
| `Check`        | `jccs check`: exit codes, console levels, `--min-severity`, paths and selection, usage errors, limits outputs, logs, result cache (config keys, flags, directory resolution, `--paths`, runs, after `--fix`)    |
| `Rule`         | `jccs rule`: INI editor, skeleton, every action                                                                                                                                                                 |
| `Completion`   | Generated bash, zsh and fish scripts, executed in the real shells when installed; descriptions; backup names; preset names; `explain` codes; `--on-change` command names; zsh also inside compinit (`zsh/zpty`) |
| `Formats`      | Report formats, `--report`, fingerprints, GitHub selection under `--ci`                                                                                                                                         |
| `Fix`          | `--fix`, `--diff`, journal, `--rollback`, usage errors                                                                                                                                                          |
| `Info`         | `jccs info`: every query, JSON and plain output, build info, schema contract, check-env                                                                                                                         |
| `Test`         | `jccs test`: list, filter, formats, seed, failures and timeout                                                                                                                                                  |
| `Integrations` | `--changed-only` in real git repositories, `--stdin-filelist`, `--stdin`, GitHub files                                                                                                                          |
| `Update`       | `jccs update` with a fake network and runner, real git remote for checkouts                                                                                                                                     |
| `Prompt`       | `jccs prompt` usage; `check` writes `.JCCS/status` and skips `--ci`, `--diff`, `--stdin`; segment rules; snippets builtins only, run in bash, zsh, fish; p10k segment; 1000-hook budget                         |
| `History`      | `check` recording and skips, project and global `history` and `limit` keys, warnings, `jccs history` table, `--since`, `--json`, `--graph`, `--metric`, `--projects`, `--forget`, refusals                      |
| `Explain`      | `jccs explain`: text, resolution steps, project values and warnings, examples and JSON, `--list`, refusals; `check --explain` text, JSON, SARIF, html, config key, refusal                                      |
| `Stats`        | `jccs stats`: density, wording, Next block, check snapshot (kept, forgotten), no analysis, `--by`, `--top`, `--all-rows`, `--json`, `--graph`, `--fail-on`, `--min-severity`, `-r`, refusals                    |
| `Score`        | `jccs score`: badge (deterministic SVG, grade colour, text widths), shields object, text equals the recorded score, trend, no analysis, `--json`, `--badge`, `--strict`, `--fail-under`, refusals               |
| `Doctor`       | `jccs doctor`: read-only report, completion decision table, `--fix` (terminal, `-y`, repairs, log), project checks, refusals                                                                                    |
| `Init`         | `jccs init`: creation and idempotence, dry run, presets and existing configuration, git hook, pre-commit entry, completion and prompt, wizard                                                                   |
| `Watch`        | `jccs watch`: first run and quit, refusals and start errors, `[watch]` precedence, session runs (new/fixed, error run, reports, hook), poller and loop with fakes, notifications                                |
| `Ui`           | `jccs ui` start-up: no TTY, `TERM=dumb`, bad PATH, `--screen` without project, unknown flag and theme, Textual missing (exit `4` and hint), lazy import, `install_command`                                      |
| `Display`      | `check --group-by` layouts and `[jccs] group_by`, `--top` and its refusals (K20, K21, K30), `--since-last` (text, JSON, K22), `--fix --interactive` with a fake terminal (answers, journal, K16, K17, K19)      |
| `Clean`        | `--clean` (generated entries, outside cache, before a subcommand, `-r`), `--clean-all` (backup, confirmation, refusals, alone only), `--restore` (by name, by key, ambiguous), backup retention                             |
| `Docs`         | `docs/`: generated pages up to date, STYLE.md rules, links and anchors, coverage                                                                                                                                |
| `Migration`    | 2.x to 3.0.0: `.jccs.ini` schemas 1 and 2 refused, 2.x rule IDs in the config and in flags refused with the suggestion, 2.x presets refused                                                                     |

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
(`tests/JT/RULES/JT_RULES_JCCS_Loader.py`) covers schemas 2 and 3 and the refusal of `advice` in schema 2.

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
names in bash (`compgen -c`), zsh (`_cmdstring`) and fish (`__fish_complete_command`). `JT_completion_watch_groups` checks that zsh offers
the flags `watch` shares with `check` in their own `check options` group, after the flags of `watch`, the global flags
last in the `global` group, and that `check` has only its own and the global groups. `JT_completion_zsh_compsys` checks
the `-- options --` and `-- global options --` headers of `jccs init --` in a real zsh. `JT_completion_every_flag`
checks, in the three shells, that every command offers all its flags and only them, and every fixed choice.
`JT_completion_custom_rules` checks that the custom rules of the project are offered live (`project:`, a custom code
prefix, `[paths] rules_dir`, from a sub-folder) and never for an empty word, a built-in prefix or outside a project.

`tests/JT/APPLICATION/JT_APPLICATION_JCCS_Init.py` (`JTT_JCCS_APPLICATION_Init`) has `JT_init_creates_and_is_idempotent`
(steps, next steps, a second run keeps everything, `--dry-run` writes nothing), `JT_init_presets_and_existing_config`
(preset rendering, untouched file replaced with the root `.gitignore` lines added, edited file kept or refused, an
unknown preset reported before the edited refusal, `.bak` then `.bak.1`, `--preset none`, an invalid preset naming its
file and the unknown selector, `--list-presets`), `JT_init_git_hook` (also the `jccs: warning:` lines of a nested
project and of `--hooks pre-commit` outside a work tree), `JT_init_pre_commit`, `JT_init_completion_and_prompt` and
`JT_init_wizard` (the default preset `epitech` in the steps, the listing and the wizard; the wizard question offers
`none`, `epitech`, `gnu`, `linux` and the global presets, grouped by ruleset, `strict` and `relaxed` absent). Together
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

### 5.8 JT_UI

Aggregator `tests/JT/JT_UI.py` (`JTT_JCCS_UI`), imported last by `tests/__main__.py`. It has no import list:
`_load_groups` imports every `tests/JT/UI/JT_UI_JCCS_<Name>.py` in name order and exposes its `JTT_JCCS_UI_<Name>`
object, so a new group needs no aggregator change. Without Textual (`TEXTUAL_PRESENT` false), only the groups of
`TEXTUAL_FREE_GROUPS` run (`Keymap`, `JobsModel`, `ConsoleRunner`, `Coverage`) and `JT_ui_group_skipped` says so.
Textual is in the `dev` dependency group, so `make tests` runs every group.

| Group           | Tests                                                                                                     |
|-----------------|-----------------------------------------------------------------------------------------------------------|
| `Keymap`        | `sources/ui/keymap.py`: no conflict, overrides, a digit per tab, key display, `[ui] keys` parsing         |
| `JobsModel`     | `sources/ui/jobs.py`: states of exit codes, lock groups, free limit, cancel rules, keys, output, input    |
| `ConsoleRunner` | `sources/ui/console/runner.py`: `ui` refused, leading `jccs`, groups, child commands, completion, history |
| `Coverage`      | `sources/ui/controls.py`: every flag of every command has a control or is console-only (ui/00 gate)       |
| `Shell`         | Disabled tabs, check at start, tab keys and clicks, overlays, console, state file, invalid config, size   |
| `Check`         | Run settings and their argv, Run panel, presets, persistence, Overview tiles and banners                  |
| `Findings`      | Filters, sort, groups, marks, summary, File screen, export dialog and parity with `--report`              |
| `Fixes`         | Fix session decisions, apply, journals, rollback, diff views, Fix all                                     |
| `Writes`        | Write invariants of plan 17 §9: journal, confirmation, hash guard, lock groups, reported results          |
| `Live`          | Live stepper, back-off, notifications, hook, exports, session fields, parity with `jccs watch`            |
| `Rules`         | Change set, validation equal to `rule --set`, save parity and conflicts, custom rules, JSON copies        |
| `Explain`       | Explain viewer and browser equal to `jccs explain`, example modes, disable through the diff               |
| `Insights`      | History, stats and score payloads equal to the commands, store states, forget, record a full check        |
| `Project`       | Projects tab, init wizard equal to `jccs init`, configuration drafts and saves, maintenance, paths        |
| `System`        | Doctor, update (fake network, child install, restart), self-test, info, shell, logs                       |
| `Parity`        | Same files and outputs as the command line for check, fix all, rule toggle, init, export, forget, console |
| `Visual`        | Text snapshots of every tab, overlay and modal at 80x24 and 160x50 in `tests/JT/UI/snapshots/`            |

Helpers (no tests), in `tests/JT/UI/`:

| Helper                                      | Use                                                                          |
|---------------------------------------------|------------------------------------------------------------------------------|
| `helpers.py:FakeClock`                      | Monotonic and wall clock moved by the test                                   |
| `helpers.py:StepExecutor`                   | Executor that runs job bodies when the test says so                          |
| `helpers.py:FakeChild`, `FakeChildLauncher` | Child processes with scripted output and exit codes                          |
| `helpers.py:temporary_global`               | Temporary `HOME` and `JCCS_GLOBAL_DIR`, never the real global directory      |
| `helpers.py:make_project`                   | C project in a temporary directory, with or without `.JCCS/`                 |
| `helpers.py:make_services`, `make_app`      | `Services` with in-memory streams, a `JccsApp` with the fakes given (UIQ-15) |
| `helpers.py:run_pilot`                      | `asyncio.run` around `App.run_test` (120x40 by default), animations off      |
| `helpers.py:screen_text`, `tree_snapshot`   | Text of the screen; file contents of folders for no-write checks             |
| `fakes_check.py`, `fakes_fixes.py`          | `run_cli` (the command line for parity), reports, refusing fixers            |
| `fakes_live.py`                             | `FakePoller`, `RecordingNotifier`, `FakeHookRunner`, `live_backend`          |
| `fakes_system.py`                           | `FakeNetwork`, fake builds and install targets, reporting launchers          |

Run one group with `uv run python -m tests.JT.UI.JT_UI_JCCS_<Name>`, the area with `uv run python -m tests.JT.JT_UI`.
`JCCS_UPDATE_SNAPSHOTS=1` rewrites the snapshots of `Visual` instead of comparing them.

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

## 7. Shared helpers

| Helper                                                       | Use                                                    |
|--------------------------------------------------------------|--------------------------------------------------------|
| `tests/JT/helpers.py:suite_exit_code`                        | Exit code of a group tree (section 4)                  |
| `tests/JT/helpers.py:expect_error`                           | Assert that a call raises a given error type           |
| `tests/JT/APPLICATION/JT_APPLICATION_JCCS_Entry.py:run_main` | Run `main(argv)` with in-memory streams in a directory |
| `tests/JT/APPLICATION/JT_APPLICATION_JCCS_Check.py:_project` | Create a project (git marker plus files) in a temp dir |
| `tests/JT/APPLICATION/JT_APPLICATION_JCCS_Check.py:HEADER`   | C file header, with `CLEAN_SOURCE` and `DIRTY_SOURCE`  |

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
