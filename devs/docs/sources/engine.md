# engine

Code:    sources/engine/
Plans:   devs/plans/01-core-architecture.md, devs/plans/03-rule-system.md, devs/plans/05-configuration-system.md,
         devs/plans/06-diagnostic-system.md, devs/plans/09-performance.md, devs/plans/15-explanations.md,
         devs/plans/13-insights.md, devs/plans/20-language-frontends.md, devs/plans/22-rulesets.md,
         devs/plans/18-addon-system.md, devs/plans/26-check-speed.md, devs/plans/25-inline-suppression.md,
         devs/plans/32-team-adoption.md, devs/plans/36-speed-and-review.md, devs/plans/37-hardening.md,
         devs/plans/38-memory.md
Checked: 2026-12-23

Orchestration of a check run: project discovery, rule selection, rule execution with the result cache, outcome.

## 1. Responsibility

`sources/engine/` turns a directory and run settings into a `CheckReport`: it finds the project, loads its config and
rule catalog, selects and binds the active rules, loads every project file in memory, runs the checks (reusing the
result cache when there is one) and computes the exit code. It renders nothing and writes nothing except `.JCCS/`
when it is missing and the result cache (`sources/cache/`).

Callers: `sources/subcommands/check/handler.py:run_check`, `sources/subcommands/check/fixing.py:run_fixes`,
`sources/fixers/engine.py:fix_project`, `sources/selftest/cases.py`.

Dependency rules (plan 01): the engine MAY import `analysis`, `cache`, `rules`, `configs`, `diagnostics`, `utils`,
`errors`; it MUST NOT import `cli`, `subcommands`, `outputs`. Only `incremental.py`, `api.py` and `pool.py` (the codec
of the worker results) import `sources/cache/`. See section 7 for the current exceptions.

## 2. Files

| File             | Holds                                                                                                                                                                                                                                                                                                               |
|------------------|---------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------|
| `api.py`         | `CheckOptions`, `CheckReport`, `FixRecord`, `SinceLast`, `BaselineSummary`, `ChangedLinesSummary`, `check_project` (the public entry point), `prepare_run`, `PreparedRun`, `project_context`, `run_memory_budget`, `run_spec`, `rebuild_run`, `run_digest`, `hide_below`, `resolve_cache_directory`, `analysis_settings`, `remember_run` |
| `incremental.py` | `CacheStatistics`, `CachedProject`, `PlanSigner`, `open_cache`, `load_project`, `remember_project`, `run_with_cache`, `store_results`                                                                                                                                                                               |
| `scanner.py`     | `discover_files`, `load_files`, `LoadedFiles`, `read_project_files`: listing and reading project files                                                                                                                                                                                                              |
| `plan.py`        | `build_plan`, `rule_settings`, `ActivePlan`, `BoundRule`, `BoundCheck`, `ResolvedOverride`, `CheckSelection`                                                                                                                                                                                                        |
| `runner.py`      | `run_plan`, `execute_plan`, `finish_diagnostics`, `RunResult`, `render_message`, `compile_message`, `spans_files`, `FILE_SET_CHECKS`: running checks, building diagnostics                                                                                                                                          |
| `outcome.py`     | `counts_toward_failure`, `evaluate_outcome`, `describe_outcome`, `Outcome`, `LimitsVerdict`, `judge_limits`, `limits_status`, `limits_payload`, `limits_record`, `limits_sentence`                                                                                                                                  |
| `examples.py`    | `run_example`, `run_rule_examples`, `ExampleResult`: rule `[example:*]` verification                                                                                                                                                                                                                                |
| `forecast.py`    | `RunForecast`, `RunEstimate`, `estimate_run`, `estimate_fix`, `describe_duration`, `long_run_warning`: the long-run warning of `check`                                                                                                                                                                                              |
| `pool.py`        | `resolve_workers`, `usable_cpus`, `make_batches`, `run_pool`, `BatchResult`, `PoolResult`, `RunSpec`, `LoopSpec`, `loop_spec`, `rebuild_loop`, `set_pool_start`, `pool_start`, `start_forkserver`: the process pool of the per-file checks (section 3.5.1)                                                          |
| `progress.py`    | `CheckProgress` (`percent`, `text`), `StepCallback`: the file progress of a check (section 3.1.2)                                                                                                                                                                                                                   |
| `budget.py`      | `RunBudget` (`expired`, `leave`, `reason`, `diagnostics`): the time budget of `check --timeout` (section 3.5.2)                                                                                                                                                                                                     |
| `memory.py`      | `read_pss`, `run_memory`, `admit_workers`, `refuse_large_files`, `file_estimate`, `MemoryGuard`, `memory_guard`, `checkpoint`, `current_guard`: the memory budget (section 3.5.3)                                                                                                                                   |

## 3. Data flow

`sources/engine/api.py:check_project` runs these phases; each one is timed by `_Stopwatch` and reported in
`CheckReport.timing` (`configure`, `discover`, `analyze`, `rules`). Everything up to `read_project_files` is
`api.py:prepare_run` (a `PreparedRun`), and the project context is `api.py:project_context`: the `forkserver` workers
of the pool rebuild the run with the same two functions (section 3.5.1).

```text
start directory, CheckOptions
  |
  v
configs.project.find_project_root -> ensure_project_directory (.JCCS/, unless create_project_directory=False)
  |
  v
addons.project.load_project -> ProjectConfig (bound), AddonSet      (two phases, no_addons)
  |
  v
addons.project.checked_languages -> CheckedLanguages               (exit 4 when none is left)
  |
  v
rules.catalog.RuleCatalog.load (built-in, addon rulesets, custom rules)
  |
  v
engine.plan.build_plan(primitives=, languages=) -> ActivePlan            [configure]
  |
  v
engine.api.resolve_cache_directory -> cache directory or None
  |
  v
engine.scanner.discover_files -> engine.api._without_caches
  -> engine.scanner.load_files (+ --stdin buffer)                              [discover]
  |
  v
engine.scanner.read_project_files(root, registry.project_files(checked))  (addon languages only)
  |
  v
engine.incremental.open_cache(addons=) -> CacheStore or None     (run_fingerprint)
  |
  v
engine.api.run_memory_budget -> budget or None; engine.memory.refuse_large_files      (section 3.5.3)
  |
  v
engine.pool.resolve_workers(parallel, estimate_run(forecast).seconds, checked files) -> workers
  -> engine.memory.admit_workers(workers, budget or DEFAULT_MEMORY_GOAL, run_memory(), largest file)
  |
  v
engine.api._analysed_files over every file -> targets
  |
  v
engine.memory.memory_guard(budget)  (watchdog until the end of the rules phase)
  |
  v
engine.incremental.load_project (with a store)                                 [analyze]
  or analysis.project.build_project_context -> ProjectContext (every file)
     languages=AddonSet.languages, checked=CheckedLanguages.checked, file_kinds=[files],
     addon_settings=[addon:*] values, project_files=texts read above,
     keep_units=False, targets=targets, parse_context=C has a rule at the project layer,
     stop=api._stopper(budget): memory checkpoint, then RunBudget.expired
  |
  v
engine.api._analysed_files: targets, include globs, restrict_to -> analysed paths
  |
  v
engine.incremental.run_with_cache (with a store)                               [rules]
  or engine.runner.run_plan -> RunResult (sorted, de-duplicated, fingerprinted)
     workers > 1: the per-file part runs in engine.pool.run_pool (section 3.5.1)
  |
  v
CacheStore.close -> CacheStatistics
  |
  v
engine.outcome.describe_outcome -> Outcome (exit code, counted, reason)
  |
  v
CheckReport
```

### 3.1 Options and report

`CheckOptions` holds what does not come from `jccs.ini`: `targets` (positional paths), `only`, `argument_overrides`,
`rulesets` (the `--ruleset` values, merged over `[rulesets]` by `sources/engine/plan.py:with_ruleset_flags` once the
catalog is loaded),
`config_file`, `include`/`exclude` (added to the config lists), `fail_on`, `max_errors`, `strict_heuristics`,
`create_project_directory`, `restrict_to` (files from `--changed-only`), `buffer` (`--stdin` path and bytes),
`contents` (files whose bytes come from the caller and replace the loaded ones, the file analysed like the others: the
index versions of `:staged`, plan 37 HARDEN-11; a path that is neither loaded nor skipped is ignored),
`use_cache` (None: the config decides; False: `--no-cache` or `--ci` without `--cache`; True: `--cache`) and
`cache_directory` (the `--cache` directory, replacing `[jccs] cache_dir`), `no_addons` (`--no-addons`) and `services`
(the `Services` whose `env` and `candidates` find the addons; None: the process), `on_forecast` (called once
with a `RunForecast` after the files are loaded and the cache is opened, before the project context is built; never
with a `buffer`), `parallel` (`--parallel`: None for auto, 1 for serial, N workers; section 3.5.1) and `timeout`
(`--timeout`: seconds, or None; section 3.5.2).

`CheckReport` bundles the root, config, catalog, plan, project context, result, outcome, thresholds, timing,
`cache` (`sources/engine/incremental.py:CacheStatistics`, section 3.8), `addons` (the `AddonSet`, `EMPTY_ADDONS`
without addons), `languages` (`CheckedLanguages`: checked, skipped, reason) and `unchecked_files` (number of project
files of each skipped language, for the warning of `check`), `workers` (the worker processes the run used, 1
when serial) and `parallel` (the worker count asked, `CheckOptions.parallel`, None for auto: `--fix` uses it for its
passes, plan 30 FIXSPEED-06).
`CheckReport.other_files_analysed` counts the analysed files of kind `other` (no checked language: they get the
repository checks only); the terminal summary gives them apart from `Files analysed:` (plan 37, HARDEN-31,
`outputs.md`).
`fixing` and `fixes` are set only by `sources/subcommands/check/fixing.py:_fixed_report` after `--fix`.
`min_severity` (default `info`) and `hidden` (default `0`) are set only by `hide_below` (section 3.7).
`since_last` (default None) is a `SinceLast` (`reference`, `new`, `fixed`) set only by
`sources/insights/since_last.py:compare_since_last` for `check --since-last`, after `hide_below`; the renderers read it
(`devs/docs/sources/insights.md` §6.6, `outputs.md` §6.1).
`baseline` (default None) is a `BaselineSummary` (`path`, `hidden`: the hidden findings, `fixed`: the entries that
match no finding) set only by `sources/insights/baseline.py:apply_baseline` for `check --baseline` or
`[jccs] baseline`; `changed_lines` (default None) is a `ChangedLinesSummary` (`ref`, `files`, `lines`, `hidden`) set
only by `sources/insights/changed_lines.py:apply_changed_lines` for `check --changed-lines`. Both run after `--fix`
and before the status file and `hide_below`, and remove findings from `result.diagnostics` (`insights.md` §6.8, §6.9).

### 3.1.1 Run forecast

`check_project` builds the `RunForecast` with `_forecast`: the analysed files (`_analysed_files` on the loaded paths,
so targets, `include` and `restrict_to` apply) that a checked language analyses (`_language_files`: `assign_kind` is
not `other`, as in the project context; Markdown, scripts and files of unchecked languages only get the cheap
repository checks), how many have a row in the result cache
(`sources/cache/store.py:CacheStore.known_paths`, whatever its key) and the size of the others. `estimate_run` adds
`SECONDS_PER_CACHED_FILE` per cached file to the larger of the size model (`SECONDS_PER_BYTE`, measured on a
benchmark of 400 files of 1.6 kB: about 5.5 s per MB) and the seconds per file of the last recorded full run times
the uncached files. `RunForecast.total_bytes` is the size of every file to analyse, cached or not; `estimate_fix`
(plan 37, HARDEN-45) adds `SECONDS_PER_FIX_BYTE` (`1e-4` s per byte, measured on the field projects of 3.9.1) times
`total_bytes` to `estimate_run`, because every fix pass analyses its files again, cached or not; its source is
`FROM_FIX_COST`. `long_run_warning` returns the text from `LONG_RUN_SECONDS` (10 s):
`<n> files to analyse: this check may take about <d> (estimated from the last run|the file sizes)`, or
`<n> files to analyse: this check and its fixes may take about <d> (estimated from the file sizes and the cost of
fixing)` for `estimate_fix`.
`sources/subcommands/check/handler.py:_warn_long_run` reads the last run (`_last_run`: `HistoryStore.open_reader`,
`runs(limit=1)`), uses `estimate_fix` with `--fix` and `estimate_run` otherwise, prints the warning on stderr below
`--silent`, logs it and passes it to `run_check(notice=...)`.

### 3.1.2 Progress

`CheckOptions.on_progress` receives a `CheckProgress(step, done, total, unit)` after each file of each step, in this
order:

| Step (`sources/constants.py`) | Files counted                                                  | Reported by                                                             |
|-------------------------------|----------------------------------------------------------------|-------------------------------------------------------------------------|
| `PROGRESS_READING`            | C/H files lexed for their typedef names (not the cached names) | `analysis/project.py:build_project_context`, `incremental.load_project` |
| `PROGRESS_PARSING`            | C/H files parsed into units and facts (not the cached facts)   | `build_project_context`                                                 |
| `PROGRESS_CHECKING`           | Analysed files of a checked language (not of kind `other`)     | `api._checking_progress`, fed by `execute_plan` and `run_with_cache`    |

`PROGRESS_CHECKING` counts the same files as the run forecast (section 3.1.1): `execute_plan(on_file=)` and
`run_with_cache(on_file=)` give the paths of the files done, and `_checking_progress` counts only the paths whose
kind is not `other`; Markdown, scripts and files of unchecked languages still get the repository checks, uncounted.
With a process pool (section 3.5.1), `on_file` receives each batch once it is done, in completion order.
A step with nothing to do is not reported. In `run_with_cache`, the files served by the cache count at once, then each
miss after it is checked; the fresh checks run after the last report. `CheckProgress.text()` gives
`Checking 80/150 files (53%)` (percentage rounded down, 100 for an empty step; `unit`, "file" by default, is
pluralised).

`fix_project(progress=)` (`devs/docs/sources/fixers.md` §6.4) reports the fix passes with the same class:
`PROGRESS_COLLECTING` over the files with fixable diagnostics (`_collect`: proposals and proofs, from 0, also for the
collection that finds no fix left), `PROGRESS_FIXING` over the files with fixes of one file (from 0), then over the
groups of multi-file fixes (unit
`PROGRESS_FIX_GROUP`), then `PROGRESS_CHECKING` over the files checked again; from the second pass on, the step is
`PROGRESS_PASS` (`Fixing (pass 2)`). `run_check` passes its progress line to `_run_fix`, which gives `line.update` to
`run_fixes(progress=)` (not with `--interactive`) and erases the line before the fix summary.

Steps of a check, in run order (`PROGRESS_*` in `sources/constants.py`), each with its count and where it is reported:
`Configuring` (`api.prepare_run`, unit `step`: 0 before the configuration, 1 before the rule catalog, 2 before the
plan, `CONFIGURING_STEPS` (3) before the files; plan 36, POLISH-05), `Loading` (`scanner.load_files`, every `LOAD_BATCH`
files), `Indexing` (`incremental.load_project`: hashes, then the two cache lookups of the C files, every
`INDEX_BATCH`), `Building context` (`analysis/project.py:build_project_context`, every `CONTEXT_BATCH` files decoded,
plan 36), `Reading` and `Parsing` (`analysis/project.py`, cache misses only),
`Reading cache` (`run_with_cache`, every `CACHE_READ_BATCH`), `Checking` (from 0 when `execute_plan` starts),
`Collecting results` (`pool._merge`, every `MERGE_BATCH`), `Saving cache` (`_store_files`), `Checking project rules`
(the checks of `spans_files`, unit `check`), `Finishing` (`apply_suppressions` per file, then `assign_fingerprints`
every `PROGRESS_FINDING_BATCH` findings, unit `finding`), then in the handler `Writing report` and `Recording history`
(`_show_step`, shown before the step and erased after it). `StepCallback` takes an optional `unit=`.

`sources/subcommands/check/handler.py:run_check` shows it with `sources/outputs/terminal/progress.py:ProgressLine`
when `_progress_line` allows it (stderr is a terminal, below `--silent`, no `--ci`, no `--stdin`): the line is
rewritten with a carriage return and `ScreenErase.erase_line` only when the step, the unit, the percentage or the
terminal width changes, and erased when `check_project` returns or raises, before any other output. With colours on
stderr (`Services.color_enabled`), `render_bar` draws the label then a bar filling the terminal width minus one column:
done cells on a red-to-green `ColorRGB` background, the rest on `EMPTY_BACKGROUND` (`ColorHEX`), the percentage in the
middle in the `opposite` colour of each cell; without colours, or below `MIN_BAR_WIDTH`, the line is `progress.text()`. `jccs ui` passes
`run_check(progress=...)` instead (`devs/docs/sources/ui.md`).

### 3.2 Context versus analysed files

The project context always holds every discovered file, so cross-file checks see the whole project. Only the
analysed paths receive diagnostics. A path is analysed when it matches:

1. a target prefix (`_relative_targets`; none means every file), and
2. the `include` globs (none means every file), and
3. `restrict_to`, when set (`--changed-only`).

With a `buffer`, the buffer path is the only analysed file and its content replaces the file on disk.

### 3.3 Discovery

`sources/engine/scanner.py:discover_files`:

- In a git work tree whose root is not itself ignored (`_root_ignored`), files come from
  `git ls-files --cached --others --exclude-standard` (`_git_files`). Both run git through
  `sources/utils/git.py:git_run`; any git failure falls back to the walk.
- Otherwise, or with `use_gitignore = false`, a filesystem walk (`_walk_files`) that never follows symbolic links.
- `.git/` and `.JCCS/` are always skipped (`IGNORED_DIRECTORIES`); `exclude` globs are applied last.
- `sources/engine/api.py:_without_caches` then removes the files under the config cache directory and under the run
  cache directory, whether the run uses a cache or not; a cache directory equal to the project root removes only
  `cache.sqlite`.

`load_files` reads files into memory. Files above `max_file_size` or unreadable are listed in `LoadedFiles.skipped`
with a reason and become `jccs/file-skipped` diagnostics. If no file at all can be read, it raises
`ProjectEnvironmentError`.

`api._relative_targets` checks the positional paths first: a path that does not exist, is not a regular file nor a
directory (a FIFO, a socket, a device), or is a file the process cannot read raises `ProjectEnvironmentError` (exit
`4`); a path that is not valid UTF-8 is shown with `backslashreplace` (plan 37, HARDEN-12).

`read_project_files(root, paths)` reads the project files the checked addon languages declare
(`jccs_api.Language.project_files`, `LanguageRegistry.project_files(checked)`), once per run, before the cache opens. It
returns a read-only mapping path -> text, sorted, without the declared files the root does not have. A declared file
that is not a regular file, larger than `PROJECT_FILE_MAX_SIZE` (256 KiB), not UTF-8 or unreadable raises
`ProjectConfigError` (exit 3) with the relative path and `PROJECT_FILE_HINT`. The texts reach the frontends through
`ProjectContext.project_files` (`languages.md` §4.6), `fixers/engine.py:analysis_of` and `_single_file`.

### 3.4 Plan

`sources/engine/plan.py:build_plan` selects and binds rules. `check_project` loads the catalog with every built-in
set and the custom rules (`RuleCatalog.load(..., custom_prefix=config.custom_prefix)`). First,
`config_rulesets(catalog, config)` gives the `RulesetSelection`, one set per language: `[rulesets]` (with the
`--ruleset` values merged), else the default set of the language (plan 22, SET-13). An unknown set raises
`ProjectConfigError`; `with_ruleset_flags` raises `UsageError` for a bad `--ruleset`. The selection is kept as
`ActivePlan.rulesets`.

`[limits]` follow the rulesets they were written for (plan 37, HARDEN-28): `api.prepare_run` passes the config read
from the file and the one with the `--ruleset` values to `plan.py:limits_for_rulesets`. When the two selections
differ (`--ruleset c=gnu` on a project whose limits judge `c=epitech`), the run gets empty `SeverityLimits` and the
note `[limits] (<name>) ignored: they were written for <sets>, this run uses <sets>`, passed to `build_plan(notices=)`
and printed as one warning; the limits then change neither the reason nor the exit code.

`ActivePlan.rename_public` copies `ProjectConfig.rename_public` (`[jccs] rename_public`, plan 37 HARDEN-02); the fix
engine passes it to the fixers (`fixers.md`). Then:

1. Without `only`: every rule in scope (`sources/rules/catalog.py:rule_in_scope`: a rule of a selected set, or a custom
   rule whose `[rule] rulesets` allows the selection) whose status is not `preview`, plus `[rules] enable` (which may
   name single rules of sets that are not selected, SET-09), minus `[rules] disable`, then the `enabled` key of
   `[rule:<id>]`. With `only`: exactly the selected rules or checks, of any set. Selectors resolve through
   `sources/rules/catalog.py` with the selection (codes, qualified IDs, groups, code patterns); a 2.x ID raises
   `BareRuleIdError` (exit `3`) from the configuration, and `UsageError` (exit `2`, `--only: ` or `--override: `) from
   the command line.
2. Rules enabled only by a path override (`[override:<glob>]`) are bound as dormant: they run only on matching paths
   (`ActivePlan.check_enabled_for`).
3. Rules whose `requires_jccs` does not match `PROGRAM_VERSION` are skipped with a warning.
4. `supersedes` disables the superseded rule with a warning; `conflicts_with` raises `ProjectConfigError`.
5. Each rule is bound (`_bind_rule`): effective arguments (defaults, `.editorconfig`, config, `--override`), check
   parameters (`sources/rules/loader.py:bind_parameters`), effective severity and detection. An unknown argument or
   an invalid value is built by `_argument_error`: a `UsageError` (exit `2`) when it comes from `--override`, which
   no file holds (plan 37, HARDEN-27), else a `ProjectConfigError` (exit `3`) naming the config file.
6. `ActivePlan.layer` is the highest analysis layer used by any check; `ActivePlan.language_layer(language)` the
   highest layer of the active and dormant rules of one language (`RuleDefinition.language`).

With addons (plan 18 §10.2), `build_plan` takes `primitives` (the registry of the `AddonSet`; None: the one the
catalog was loaded with, else vanilla) and `languages` (the checked languages): a rule of another language is never
bound, run nor counted. `skipped_packages(catalog, config)` gives the addons of `[addons] enable` that the catalog
did not load (disabled for the run or on the machine). For them:

- a qualified selector or `[rule:<addon>:...]` section is ignored (`_skipped`);
- an unqualified selector that matches nothing (a code of an addon rule) is ignored with the warning
  `selector '<s>' matches no loaded rule; ignored while the addon(s) <names> are not loaded`; a 2.x ID is still
  refused;
- a selector of a custom rule that `RuleCatalog.left_out` lists (it needs a disabled addon) is ignored.

Editorconfig arguments (plan 36, POLISH-04): once the files are loaded, `api.prepare_run` calls
`api._with_editorconfig` when `[jccs] editorconfig` is on. `engine/editorconfig.py:editorconfig_arguments` looks at the
active and dormant rules whose definition has bindings (`RuleDefinition.editorconfig`); without such a rule, or
without any `.editorconfig` among the files and at the root, it returns at once. Otherwise it reads, with
`configs/editorconfig.py:EditorconfigReader`, the property of every file of the rule's language (the language of a
file comes from `assign_kind`, as for `_language_files`) and skips the arguments of `plan.fixed_arguments` (set by
`[rule:<id>]` or `--override`). A file without a suffix in its name (a script recognised by its shebang) reads the
sections of `<path><suffix>`, where `suffix_of` (`api._with_editorconfig`) gives the first `*.<suffix>` claim of the
first kind of its language (plan 37, HARDEN-21). A value equal to `EDITORCONFIG_OFF` (`off`) counts as not set.
One value for all the files that set the property, accepted by the binding (an int
within `editorconfig.min`/`.max`, a bool, an enum choice), becomes a raw value; different values or a refused value
give one notice. With a value or a notice, `build_plan` runs again with `editorconfig=` (the lowest layer of
`_effective_arguments`, above the defaults) and `notices=` (first in `ActivePlan.warnings`, printed as
`jccs: warning:`), and the suppression context is built again. The values change the bound arguments, so the plan
signature and the result cache keys follow them.

LIMIT:     one value per argument and run: the files of one language that disagree keep the ruleset value.
LIMIT:     only the arguments a rule file binds are read; no built-in rule binds `indent_style` or the other properties
           yet (the rulesets impose them).

`sources/engine/plan.py:config_rulesets` accepts a `[rulesets]` key of an addon language and a set qualified by an
addon (`devs/docs/sources/rules.md`).

`sources/engine/plan.py:rule_settings(catalog, config, selection)` maps the `[rule:<id>]` sections to resolved rule IDs
(codes, qualified IDs and aliases accepted; a 2.x ID raises `ProjectConfigError`
`[rule:<id>] names a rule by its 2.x ID; write [rule:<qualified ID>].`); `build_plan` uses it, and so does
`sources/explain/build.py:project_view`, which shows the effective values of a project without running the engine
(`devs/docs/sources/explain.md` §3.2). An unknown rule raises `UnknownSelectorError`, two sections naming one rule raise
`ProjectConfigError`.

### 3.5 Run

`sources/engine/runner.py:run_plan` is `execute_plan` (steps 1 to 5, raw diagnostics and counters) followed by
`finish_diagnostics` (step 6). `execute_plan` takes `include` (a filter on `BoundCheck`; only accepted checks run) and
`file_diagnostics` (False skips step 1, which parses every C/H target); `sources/engine/incremental.py:run_with_cache`
uses both to run part of the plan. It processes the analysed files one by one, in path order (steps 1 to 5 for one
file, then `on_file(<files done>)`), then runs the checks that span the file set (`spans_files`: `FILE_SET_CHECKS`,
`naming` on `path_component`) once on every file. A check whose findings for a file depend only on that file gives the
same findings run file by file as on the whole set: the result cache already relies on it.

Once a file is done, `runner.check_file` drops its analysis (`ProjectContext.release`, `analysis.md` §9.2; plan 26,
SPEED-04): its C unit or language unit and the memo of that unit, in the serial loop and in every pool worker. The
paths of a spanning check that needs tokens or more stay (`FileLoop.kept`, built by `build_file_loop`); today's only
spanning check reads paths, so `kept` is empty. What reads the analysis after the loop, and why the drop is safe:

| Reader after the loop                                     | Reads                                                              |
|-----------------------------------------------------------|--------------------------------------------------------------------|
| Spanning checks (`naming` on `path_component`)            | Paths only (`Layer.REPOSITORY`)                                    |
| `analysis_error_of` (`jccs/analysis-error`)               | `unit_failures` and the None units, never dropped                  |
| `finish_diagnostics` (fingerprints)                       | `SourceFile.lines`                                                 |
| `incremental.py:store_results`                            | Diagnostics and file hashes                                        |
| `incremental.py:remember_project` (after `--fix`)         | `ProjectContext.lexical_names`, else the unit, else a new lex      |
| `fixers/engine.py:collect_fixes` (`--fix`)                | `ProjectContext.unit(path)`: a dropped C unit is parsed again      |

`jccs/syntax-error` regions are read inside `check_file`, before the drop. Peak RSS on `.bench/corpus-full` (1642
files, `ru_maxrss`): serial 1759 MiB before, 860 MiB after; with the pool (12 workers) the largest worker went from 283
to 239 MiB and the parent stays at 294 MiB. The remaining serial peak is mostly the `lru_cache` of
`jccs_python/primitives/code.py:_parsed`, which keeps 256 units alive (251 MiB without it, measured).

1. For each analysed file, internal diagnostics (`_file_diagnostics`): `jccs/file-skipped`, `jccs/encoding`, a
   source file of a checked kind whose content is binary (`SourceFile.binary`) and not skipped gets a `minor`
   `jccs/encoding` (`file is UTF-16 text, not UTF-8; it is not checked`) when it starts with a byte order mark of
   `WIDE_ENCODING_BOMS`, else a `minor` `jccs/file-skipped` (`file not analysed: binary content (NUL bytes) in a
   source file`) (plan 37, HARDEN-12), and
   `jccs/syntax-error` when `plan.language_layer(<language of the file>)` is SYNTAX or more and the file has error
   regions (plan 20 §6.3): `_syntax_regions` takes `CUnit.errors` for a C file, else
   `LanguageFrontend.syntax_errors(ProjectContext.language_unit(path))` (none when the analysis raised). One `info`
   diagnostic at the first region, `{count} region(s) could not be parsed; syntax checks skip them`, data `regions`.
2. For each bound check of the active and dormant rules: the files of the right kinds, accepted by the rule and
   enabled for the path. `plan.py:CheckSelection` gives this list per file: the checks are indexed by file kind, the
   include/exclude globs of a rule and the overrides matching the path are evaluated once per file, and the list is
   memoised per path; `execute_plan(selection=)` reuses the one of `PlanSigner` in a cached run. Before the checks of a
   file run, `_analyse` asks `ProjectContext.language_unit` for it when a check with
   `Primitive.required_layer(check) >= TOKENS` receives it; a file whose frontend raised
   (`ProjectContext.analysis_failure`, `languages.md` §4.7) is removed from every check, and gets one
   `jccs/analysis-error` diagnostic (`_analysis_error`, fatal, with `file_diagnostics` only): the language, the addon
   and its version from `LanguageRegistry.origin`, the exception, and the issues page; `data` holds `language`, `addon`,
   `version`. Each such file counts in `internal_errors`. Then `_run_check` builds a `CheckRun` and calls
   `Primitive.run` on the remaining files.
3. Findings outside the given files are dropped; the check's `report` mode de-duplicates them (`_report_key`).
4. Each finding becomes a `Diagnostic` (`_to_diagnostic`): message from the template (unknown placeholders kept;
   `compile_message` parses each template once, and a placeholder value is looked up on demand with the precedence
   finding fields, then finding data, then rule arguments; a template with a non-plain placeholder (attribute, index,
   positional, nested spec) goes through `string.Formatter`, as `render_message` does), `data` with `value`/`limit`,
   review flag for non-automatic checks, fix applicability and kind.
5. A crashing check yields one `jccs/internal-error` diagnostic (`_internal_error`), located on the file it crashed
   on, whose `data.files` also names the files it had left; it does not run again in this run, and the other checks
   still run. `checks_run` counts the checks run on at least one file. When
   the rule or one of its primitives comes from an addon, `BoundRule.addon` and `addon_issues` (set by
   `plan.py:_with_addon`) name the distribution, its version and its issues page in the message and in `data.addon`.
6. Diagnostics are de-duplicated, sorted by `Diagnostic.sort_key`, and fingerprinted
   (`sources/diagnostics/fingerprint.py:assign_fingerprints`).

### 3.5.1 Process pool

`check_project` picks the worker count with `sources/engine/pool.py:resolve_workers(parallel, estimate, files)` (plan
26 §5.1): `parallel` N is kept (even above the CPUs; 1 is serial); None (auto) gives `usable_cpus()`
(`os.process_cpu_count` when it exists, else `len(os.sched_getaffinity(0))`), but 1 when the forecast of the run
(`forecast.estimate_run` on the `RunForecast` of section 3.1.1, size model only: the engine does not read the history)
is below `PARALLEL_MIN_SECONDS` (2 s) or the run has fewer than `PARALLEL_MIN_FILES` (50) analysed files of a checked
language. A `--stdin` buffer and a platform other than Linux always run serial. The forecast is built for auto even
without `on_forecast`. `CheckReport.workers` records the count; `run_plan(workers=)` and
`run_with_cache(workers=)` pass it to `execute_plan` (with the cache, for the misses and the fresh checks only).

`execute_plan(workers=N)` with N > 1, more than one file and per-file work calls `run_pool`; otherwise it runs the
serial loop. Both call `runner.check_file(loop, source, failures, skip, lost)` per file, the body of the serial loop
(analysis, `_file_diagnostics`, the per-file checks, then the inline directives of the file when `FileLoop.directives`
is set: `diagnostics.md` §5), on the run state `runner.FileLoop` (plan, project, selected checks, `per_file`,
`analysed`, `file_diagnostics`, layers, `kept`, `directives`).

```text
run_pool(loop, sources, workers, on_file)
  _warm_hints: ProjectContext.language_hints of every language the loop would analyse (before the fork)
  _warm_indexes (fork only): for each of those languages with a PROJECT check and a frontend that overrides
                `link`, a first fork pool (_parallel_facts, _facts_batch: language_unit + facts per file, unit
                released) computes the facts of every file; the parent links them (ContextView.link_index), so
                the check workers inherit the index instead of each analysing every file to link its own
  make_batches: files by weight (size + POOL_FILE_OVERHEAD_BYTES), largest first, cut into about
                workers x POOL_BATCHES_PER_WORKER (4) batches of equal weight, each batch in path order
  _STATE = loop                     (module variable inherited by the forked workers, nothing pickled in)
  ProcessPoolExecutor(min(workers, batches), mp_context=get_context("fork"), initializer=_initialize_worker)
    worker: _run_batch(paths) -> check_file per path (each drops its analysis when done) -> BatchResult
            (diagnostics as codec dicts tagged with their check index, failed paths, encoded
             jccs/analysis-error per path, checks run, first crashing path per check, paths, and the
             DirectiveFile of each path that may hold a directive)
  parent, in completion order: on_file(batch paths)
  _STATE = None
  _merge: per path in path order, drop the findings of a crashed check after its first crashing path,
          set data.files of its jccs/internal-error to that path + every later file of the check
  remember_directives of every BatchResult.directives in the parent project
  -> PoolResult(diagnostics, failed, analysis_errors, ran, crashed, broken)
execute_plan: spanning checks (parent), analysis errors in path order, pool error, then finish_diagnostics
```

The index pre-pass exists because a cross-file index is linked on first use from the units of every file of its
language: built in each forked worker, it made every worker analyse the whole language (plan 26, step 6; `jccs-cpp`
before 3.3.0). When a pre-pass worker fails, the parent links the index itself; a `frontend.facts` or `link` that
raises there is left to raise again in the check that asks for the index, as serially. `forkserver` workers do not
inherit it and link their own (no pre-pass).

INVARIANT: the pre-pass changes no output: the index is the one `ContextView.index` links serially, and the analysis
failures of the pre-pass workers are not kept (the check workers analyse their files again and record them).

The start method is process-wide (`pool.py:set_pool_start`, read by `pool_start`, a `PoolStart`): `FORK` by default
(the command line), `FORKSERVER` once `jccs ui` started its server (`start_forkserver`, `devs/docs/sources/ui.md`),
`SERIAL` when that start failed (`resolve_workers` then always gives 1). A process-wide setting rather than a
`CheckOptions` field, because the UI runs checks through `run_check` from an argv and every check of the UI process,
whatever its caller, must not fork. With `FORKSERVER`, `check_project` builds a `RunSpec` (`api.py:run_spec`, plain
picklable values) and passes it as `rebuild=` through `run_plan` / `run_with_cache` to `execute_plan`, which gives
`run_pool` a `LoopSpec` (`pool.py:loop_spec`):

| `RunSpec` field       | Content                                                                                                    |
|-----------------------|------------------------------------------------------------------------------------------------------------|
| `start`, `cwd`        | Directory given to `check_project`; working directory of the checking process (the worker `chdir`s there)  |
| `options`             | `api.py:REBUILD_OPTIONS` fields of `CheckOptions` (`argument_overrides` as dicts)                          |
| `env`, `services_cwd` | Environment and cwd of the `Services` of the check (addon discovery, JCCS_DISABLE_ADDONS)                  |
| `candidates`          | Injected addon candidates, or None to discover them; candidates that cannot be pickled make the run serial |
| `digest`              | `api.py:run_digest`: BLAKE2b of the configuration file, every loaded file and every skipped file           |

| `LoopSpec` field   | Content                                                                                                        |
|--------------------|----------------------------------------------------------------------------------------------------------------|
| `run`              | The `RunSpec`                                                                                                  |
| `paths`            | Files of the `execute_plan` call, in path order                                                                |
| `allowed`          | Per entry of the `CheckSelection`: the `include` predicate of the call (`PlanSigner.is_cached` with the cache) |
| `entries`          | Key of each entry: rule, check, severity, active by default                                                    |
| `file_diagnostics` | As in `execute_plan`                                                                                           |

```text
run_pool(loop, sources, workers, on_file, rebuild=LoopSpec)
  ProcessPoolExecutor(..., mp_context=get_context("forkserver"), initializer=_initialize_rebuilt, initargs=(spec,))
    worker: _initialize_rebuilt -> chdir(cwd) -> api.rebuild_run(spec.run)
              prepare_run(start, CheckOptions(**options, create_project_directory=False, services=...))
              run_digest == spec.digest, else PoolRebuildError
              project_context(prepared, store=None)      (no cache in a worker)
            -> pool.rebuild_loop: CheckSelection(plan), entry keys == spec.entries, every path present
            -> runner.build_file_loop (the code of execute_plan) -> _STATE
            a failure is kept in _REBUILD_ERROR; _run_batch then raises PoolRebuildError for each batch
    worker: _run_batch(paths) -> _check_batch, as with fork
  parent: a batch answered with PoolRebuildError, or every batch when submit fails (no server), is checked
          after the pool by _check_batch on the parent loop (same code, same crash table rules)
  _merge as with fork
```

`runner.build_file_loop` (selected checks, `per_file`, `analysed`) is shared by `execute_plan` and `rebuild_loop`,
so check indexes agree. One pool per `execute_plan` call, not per UI session (plan 26 §5.3): the run state of a
worker is the project contents of one check. The forkserver itself, with the interpreter and its imports, lives for
the whole UI session. Measured on `.bench/corpus-s1` (32 files, 6787 diagnostics, digest `108bf6b7b55a4824`): 2.1 s
serial, 0.8 s with 4 forked workers, 0.9 to 1.0 s with 4 `forkserver` workers (each rebuilds the run, about 0.2 s).

A worker does not run again a check that crashed in it on a later path (`_WORKER_CRASHES`), but still runs it on an
earlier path of a later batch, so the first crash in path order is always found. The workers ignore SIGINT; on
Ctrl+C the parent calls `shutdown(wait=False, cancel_futures=True)` and re-raises. A worker process that dies
(`BrokenProcessPool`) gives one `jccs/internal-error` on the first unfinished file, message
`check 'jccs:pool' crashed: <error>`, `data` `rule`, `check`, `files` (the unfinished files, a tuple like
`_internal_error`); it counts in `internal_errors` (exit 1) and the unfinished files are still reported to `on_file`.
Diagnostics whose `data` the codec refuses come back as the `Diagnostic` with read-only mappings detached (`_pack`).
Measured on the 1642-file benchmark corpus (`scripts/bench_check.py`, 12 logical CPUs, 4 P-cores with HT and 4
E-cores): 27.9 s serial, 10.6 s with 4 workers, 8.2 s with 12 (auto); same digest.

### 3.5.2 Time budget

`check --timeout <seconds>` (3.6.0, IDEAS 1.2) gives `CheckOptions.timeout`; `check_project` starts a
`budget.RunBudget` before `prepare_run`, so the budget counts the whole run. Nothing interrupts a file: the run asks
`RunBudget.expired()` between files, and once it answers True (and from then on), it stops:

| Point                                                   | Once the budget is spent                                                       |
|---------------------------------------------------------|--------------------------------------------------------------------------------|
| `build_project_context(stop=)`, `load_project(stop=)`   | The C/H files left are neither lexed nor parsed (no facts); nothing is checked |
| `execute_plan`, serial loop                             | `RunBudget.leave` records the files left; they get no diagnostic here          |
| `pool._check_batch`, in a worker, between files         | The files left return in `BatchResult.left`; `run_pool` leaves them            |
| `pool.run_pool`, after each batch                       | The batches not started are cancelled and left; the running ones finish        |
| `execute_plan`, before each check spanning the file set | It and the next ones do not run (the run is cut even when no file is left)     |
| `incremental.run_with_cache`, before the fresh checks   | They do not run; a miss left is never stored                                   |

`run_plan` and `run_with_cache` add `RunBudget.diagnostics()`, one `jccs/timeout` (`TIMEOUT_CODE`, `info`, in
`NEVER_COUNTED_CODES`) per file left, before `finish_diagnostics`; `files_analyzed` leaves them out, and their
directives are not read. `RunBudget.cut` makes `describe_outcome(timeout=RunBudget.reason())` return exit `5`
(section 3.6). `run_pool` copies `RunBudget.deadline` into `FileLoop.deadline` before the pool starts, so a worker
compares `time.monotonic()` with it before each file (plan 37, HARDEN-42). The files served by the cache are never
left: they cost nothing. The pool cancels every pending batch
before it waits for the running ones: waiting first would let the executor start the pending ones meanwhile.

### 3.5.3 Memory budget

`[jccs] max_memory`, the global `[jccs] max_memory` and `--max-memory` (3.9.2, plan 38 MEM-07, MEM-08) give the
budget of a run in bytes: `api.py:run_memory_budget` returns `CheckOptions.max_memory` parsed when given (`none` gives
None), else `ProjectConfig.max_memory`, else `GlobalConfig.max_memory` (`configs/project.py:memory_budget`). The
global file is read only when neither of the others sets a value; an invalid global value raises
`ProjectConfigError` (exit `3`) there, although the other readers of the global file only warn.

The measure is `memory.py:run_memory`: the `Pss` of `/proc/<pid>/smaps_rollup` (`read_pss`) of the process plus that
of every live `multiprocessing` child; Pss splits the shared copy-on-write pages between the processes, so the sum
does not count them twice. Without `/proc`, it is the `ru_maxrss` peak of the process alone. The estimate of a file
is `file_estimate(size)`: `FILE_PEAK_BYTES_PER_SOURCE_BYTE` (220) per byte, the measured peak of the analysis of a C
file (unit, tokens and temporary objects), whatever the language.

| Step                                     | Code                                       | Without budget                           |
|------------------------------------------|--------------------------------------------|------------------------------------------|
| Refusal of a file larger than the budget | `refuse_large_files(sizes, budget)`        | Not done                                 |
| Worker count                             | `admit_workers(workers, budget, now, max)` | `-p auto` only, `DEFAULT_MEMORY_GOAL`    |
| Watchdog                                 | `memory_guard(budget)`, `MemoryGuard`      | None: `checkpoint` does nothing          |
| Stop                                     | `checkpoint()` raises `MemoryLimitError`   | Never                                    |

- Refusal: before the worker count, `check_project` gives `refuse_large_files` every file of a checked language
  (`_language_files` of the loaded files), targets or files read for their facts only; a file whose estimate is above `budget - MEMORY_BASE_BYTES` (96 MiB) raises
  `MemoryLimitError` (exit `4`): `<path> needs about <n> MB, more than [jccs] max_memory = <b> MB.`
- Worker count: when `resolve_workers` gives more than 1, `admit_workers` keeps at most
  `(budget - run_memory()) // (WORKER_BASE_BYTES + file_estimate(largest))` workers, at least 1. Without budget the
  same rule runs with `DEFAULT_MEMORY_GOAL`, for `-p <n>` as for `-p auto`.
- Watchdog: `memory_guard(budget)` starts a `MemoryGuard` daemon thread (`jccs-memory`) that samples
  `run_memory` every `MEMORY_SAMPLE_SECONDS` (0.1) and keeps `peak`; at `MEMORY_STOP_RATIO` (0.95) of the budget it
  sets `stopped`. The guard is a module variable (`_GUARD`), restored when the block ends, so `checkpoint()` needs no
  argument.
- Checkpoints: `api._stopper` (before each C/H file the project context lexes or parses), `runner.execute_plan`
  (before each file of the serial loop and each spanning check), `pool.run_pool` (after each batch, and before each
  batch checked in the parent), `fixers/engine.py:_try` (before each fix proof), and once after the rules phase.
  `MemoryGuard.check` raises `MemoryLimitError` (exit `4`):
  `The check stopped at <peak> MB, near its budget [jccs] max_memory = <b> MB.` The handler writes no report and no
  history; `--fix` writes no file.

The workers do not run the guard: their memory is in the parent's sum, and the parent stops the run at its next
checkpoint after a batch. A run stopped this way never ends with a partial report.

### 3.6 Outcome

`sources/engine/outcome.py:counts_toward_failure` decides whether a diagnostic counts: severity at or above
`fail_on`, never for manual checks or `NEVER_COUNTED_CODES`, heuristic ones only with `strict_heuristics`.
`describe_outcome` returns exit code `1` when any code of `sources/constants.py:CRASH_CODES` exists
(`jccs/internal-error`, `jccs/analysis-error`), with the reason `N check(s) crashed`, `N file(s) could not be
analysed` or both joined by `; `; `84` when more than `max_errors` diagnostics count, else `0`, with a reason such as
`3 finding(s) >= minor exceeded max_errors 0`. When heuristic
review items are counted, the reason adds `(including N heuristic review item(s))` after the threshold.

`describe_outcome(..., limits=config.limits)` also compares the run with `[limits]` (plan 05 §4.6, configs.md §6.9):

1. `judge_limits(diagnostics, limits, strict_heuristics)` returns None when `SeverityLimits.active` is false. Else it
   counts, per severity, the diagnostics for which `counts_toward_failure(diagnostic, SeverityLevel.INFO,
   strict_heuristics)` holds: every severity, with the exclusions of `fail_on` (manual, `NEVER_COUNTED_CODES`,
   heuristic without `strict_heuristics`).
2. `LimitsVerdict` holds `name` (`DEFAULT_LIMITS_NAME` when empty), `counts` and `maxima`; `exceeded` lists the
   severities over their maximum, most severe first; `passed` is true when none is.
3. The reason gets `; <name> limits exceeded (<summary>)` or `; <name> limits respected (<summary>)`, where
   `LimitsVerdict.summary()` is `fatal 0/0, major 5/0, minor 12/3` (findings/tolerated, most severe first).
4. The exit code is `84` when the count exceeds `max_errors` or the verdict did not pass; a crash still gives `1`.
   `Outcome.limits` keeps the verdict for the outputs.

`describe_outcome(..., timeout=)` (section 3.5.2): with a reason, the exit code is `5` (`ExitCode.TIMEOUT`) whatever
the count and the limits, with the reason `<budget reason>; N finding(s) >= <fail_on> in the files analysed`; a crash
still gives `1`, its reason followed by the budget one.

Helpers shared by the outputs (outputs.md §6) and `check` (subcommands.md §4.1):

| Helper            | Returns                                                                                 |
|-------------------|-----------------------------------------------------------------------------------------|
| `limits_status`   | `LIMITS_ACCEPTED` (`accepted`) or `LIMITS_REJECTED` (`rejected`)                        |
| `limits_payload`  | `{name, status, exceeded, severities: {<sev>: {findings, tolerated}}}`, or None         |
| `limits_record`   | `jccs: limits: status=<status> name="<name>" <sev>=<n>/<max> ...` (`"` and `\` escaped) |
| `limits_sentence` | `<name> would reject this project: major 5/0, minor 12/3.` or `<name> would accept ...` |

### 3.7 Hiding low severities

`sources/engine/api.py:hide_below` applies `--min-severity` to a finished `CheckReport`. It is not part of
`check_project`: the caller (`sources/subcommands/check/handler.py:run_check`) calls it after the outcome is computed.

1. `effective_min_severity(requested, fail_on)` returns the lower of the two levels, so the minimum never rises above
   the failure threshold.
2. A diagnostic is kept when its severity is at or above that minimum, when its `rule_id` starts with
   `INTERNAL_CODE_PREFIX` (`jccs/`) and is not `FIX_REJECTED_CODE` (`jccs/fix-rejected` follows the filter like any
   `info` item, plan 37 HARDEN-05), or when `counts_toward_failure` holds for it.
3. The report is copied (`dataclasses.replace`) with the kept diagnostics in `result`, `min_severity` set to the
   effective minimum and `hidden` increased by the number removed.

`outcome`, `timing` and every other field stay as they were.

### 3.8 Result cache

`sources/engine/incremental.py` reuses, between runs, the lexical typedef names, the facts and the diagnostics of
files whose inputs did not change. Storage is `sources/cache/` (`devs/docs/sources/cache.md`).

`sources/engine/api.py:resolve_cache_directory` picks the directory: `use_cache = False` gives None, then
`cache_directory` wins, then `[jccs] cache = false` gives None unless `use_cache` is True, else
`ProjectConfig.cache_directory(root)`. `open_cache` opens it; with a `--stdin` buffer (`writable=False`) the store is
made read-only. An unusable cache (`CacheStore` is None) makes `check_project` run without it.

```text
check_project
  |
  v
open_cache(directory, writable, addons) -> CacheStore.open_with_reason(directory, run_fingerprint(addons))
  |
  v
load_project(contents, store)
  |  get_facts("lex:c:<v>:<sha>") per C file   no hit at all: build_project_context + remember_project
  |  miss: facts.lexical_typedef_names, put_facts("lex:c:<v>:<sha>")
  |  type hash = sha256 of the sorted union of the names
  |  get_facts(facts_key("c", <v>, <sha>, <type hash>)) -> FileFacts.from_dict (ValueError: miss)
  |  build_project_context(facts=known, lexical_names=names)  only missing files are parsed
  |  put_facts of the new facts
  v
CachedProject(project, hashes, type_hash)
  |
  v
run_with_cache(plan, loaded, analysed, store, analysis_settings(config, languages.checked))
  |  PlanSigner(plan, settings); _file_keys -> file key per analysed path
  |  get_file(path, key) -> _decode                hit: cached diagnostics
  |  misses: execute_plan(include=PlanSigner.is_cached) -> _store_files unless a check crashed or an analysis failed
  |  every analysed path: execute_plan(include=PlanSigner.is_fresh, file_diagnostics=False)
  |  finish_diagnostics(cached + fresh + spanning)
  v
RunResult, hits -> CacheStore.close() -> CacheStatistics
```

Keys (`_sha256` hashes each part followed by a NUL byte):

| Key            | Recipe                                                                                                                                                                                                                                                                                                                                                                      |
|----------------|-----------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------|
| lexical names  | `lex:c:<CFrontend.version>:<sha256 of the content>` (`LEXICAL_KEY_PREFIX`)                                                                                                                                                                                                                                                                                                  |
| facts          | `facts:<language>:<frontend version>:<sha256 of the content>:<hints hash>` (`facts_key`); stored for C only, with the type hash as hints hash                                                                                                                                                                                                                               |
| hints hash     | `hints_hash(loaded, language)`: C, the type hash (`_type_hash`); `other`, `""`; another language, sha256 of `jccs-hints`, language, frontend version, `_stable(frontend.settings)`, `_stable(frontend.project_files)`, `_stable(hints)` (hints computed only when the frontend overrides `hints`); None (file never cached) when they have no stable text or `hints` raised |
| file key       | sha256 of `jccs-file`, `FILE_KEY_VERSION` (2), path, language, frontend version, content sha256, hints hash of the language, plan signature, `ProjectContext.dependency_digest(path)`, then `addon-deps` and the addon digest when `_addon_digest` is not empty; no key (file never cached) when `_addon_digest` is None                                                    |
| plan signature | `PlanSigner.signature`: sha256 of `jccs-plan`, `plan.layer`, analysis settings, text of every cached check that runs on the file                                                                                                                                                                                                                                            |

The language is `SourceFile.language` (`""` for `other`) and the frontend version is `LanguageFrontend.version` of
that language (`incremental.py:_frontend_version`, `""` without frontend): changing the analysis of a language
invalidates the files of that language only. The hints hash (plan 20 §7) replaces the type hash: a typedef added in
C changes the keys of the C files only, and another `[addon:<name>]` value or another `hints` result changes the
keys of the files of that addon's language only. `_file_keys` computes it once per language and run. The lexical-name
key exists for C only, so its prefix carries `c` and `CFrontend.version` as constants. `FILE_KEY_VERSION` and
`sources/constants.py:CACHE_SCHEMA_VERSION` are `2` since these keys gained the language (plan 20, LANG-08): the first
run after the update empties the cache (`cache.md` §3).

`_addon_digest(project, language, path)` is the cross-file dependency digest an addon frontend declares for a file
(`LanguageFrontend.dependency_digest(path, project)`, plan 26 SPEED-05): the C++ frontend digests the facts of the
headers a file includes and of the files of its base classes. It is `""` for C (C keeps
`ProjectContext.dependency_digest`), for `other` files and for a frontend that does not override the method; then the
key has no extra part and is the 3.2.0 key, so `FILE_KEY_VERSION` stays `2`: an entry stored without the addon digest
is served only for a file that declares no dependency, and a file that declares one gets a key no 3.2.0 entry has. A
digest that raises gives None: the file has no key, so it is analysed on every run and never stored, and the run goes
on (a frontend bug costs the cache of that file only; its analysis failure, if any, is reported by the run). A
`ConfigError` from the digest stops the run, as from `hints`.

`PlanSigner._check_text` is the text of one check: rule ID, code and tags, the sha256 of the `.ini` file of a custom
rule (built-in rules are covered by the engine fingerprint), effective arguments, check definition, bound
parameters, severity, detection, file kinds, primitive kind, and whether the rule is dormant. `_stable` writes
settings in a form that is the same in every process (sets sorted, patterns by source, dataclasses field by field);
a value without such a form (an object shown by its address) or an unreadable rule file makes the check fresh.
`PlanSigner.applicable` is `CheckSelection.indexes`, the filter of `execute_plan` (file kind, rule include/exclude,
overrides), and signatures are memoised per set of applicable checks.

`sources/engine/api.py:analysis_settings(config, languages)` gives the project settings that change diagnostics
without changing the plan (plan 05, CFG-24), one `name=value` line each: `max_file_size` always; then, only when they
differ from a vanilla run so that vanilla keys and plan digests do not change, `languages=` (the checked languages,
when they are not `VANILLA_LANGUAGES`), `files=` (`[files]` entries) and one `addon:<name>=` line per
`[addon:<name>]` section (keys sorted, values by `repr`). `remember_run` and the history (`insights.md` §6.3) pass
the checked languages of the report through `checked_of(report)`. `open_cache` hashes the enabled addons into the
store fingerprint (`cache.md` §3.3, ADD-11): built-in and addon rules have no per-rule source hash.

Miss trace: when `JCCS_DEBUG_CACHE` is `1` (`sources/constants.py:DEBUG_CACHE_VARIABLE`), `check_project` passes
`api._cache_trace(services)` as `run_with_cache(trace=)`. It writes `jccs: cache: <text>` lines on stderr: one per
missed file with the reason of `incremental._miss_reason` (`no key (skipped file)`, `no key (no content hash)`,
`no key (no stable hints or addon dependency digest)`, `no entry`, `entry of another key`, `entry unreadable`), then
`<hits> of <total> files served, <misses> missed`, and after `CacheStore.close()` the rows pruned on save
(`CacheStore.pruned`) with the store problem, if any. The fix passes (`fixers/engine.py:_Passes`) pass no trace.

Fresh checks are never cached and run on every analysed file at every run (`PlanSigner.fresh`): the checks of
`FILE_SET_CHECKS` (`spans_files`), whose findings for one file depend on the other files analysed in the same run
(`naming` on `path_component` reports each directory once, on the first analysed file inside it), and the checks
without a stable text.

`PlanSigner.plan_digest` is the SHA-256 of the analysis settings and the text of every check of the plan, a fresh
check without a stable text standing as `fresh:<rule ID>:<position>`. It does not depend on a file; the history uses
it in `sources/insights/recorder.py:selection_signature` (`devs/docs/sources/insights.md` §6.3).

Never stored:

- the files of a run where a check crashed or a frontend raised (`internal_errors` non-zero), and entries holding a
  code of `CRASH_CODES` (`jccs/internal-error`, `jccs/analysis-error`) are refused when read (`_decode`);
- skipped files (oversize, unreadable): they have no key and are always analysed (`_file_keys`);
- a file with a diagnostic that `encode_diagnostic` refuses (`_store_files`);
- anything from a `--stdin` run, and anything from `--fix --diff`.

`RunResult` of `run_with_cache` equals that of `run_plan`: `checks_run` counts every check that runs on at least one
analysed file, cached or not (`_file_keys` returns them as `used`), and `internal_errors` counts the crashes of this
run only (a cached file never holds one). The second value returned is the number of files served from the cache.

`CacheStatistics` fields: `directory` (None when the cache is off), `enabled` (a store was opened), `writable`,
`problem`, `hits`, `analysed`. `sources/subcommands/check/handler.py:describe_cache` turns it into the `-V` line;
`sources/outputs/json/renderer.py:json_document` writes `run.cache` and `summary.files.cache_hits`.

After `check --fix`, `sources/subcommands/check/fixing.py:run_fixes` calls `sources/engine/api.py:remember_run` with
the project and result of the last fix pass, which are built without the cache. When the report's cache was writable,
it reopens the store, stores the lexical names and facts (`remember_project`) and the diagnostics (`store_results`,
fresh checks left out, nothing when a check crashed). The fix verification never reads the cache.

Since 3.9.2 (plan 38, MEM-01), `remember_project` takes the names of a file from `ProjectContext.lexical_names` (the
lex pass of the context) first, then from its built unit, then lexes a released file again. `load_project` passes
`keep_units`, `targets` and `parse_context` to `build_project_context` (`analysis.md` §9.2): `project_context` gives
`keep_units=False`, the targets of the run, and `parse_context` True only when the C plan has a rule at the project
layer (`ActivePlan.language_layer(C_LANGUAGE) >= Layer.PROJECT`, MEM-02).

### 3.9 Inline suppression (plan 25)

- `api.py:prepare_run` attaches `ActivePlan.suppressions` (`sources/diagnostics/suppression.py:build_context`): the
  rules of the catalog by name and language, the `[suppressions]` policy, the native forms of the loaded addons, and
  `honoured = not CheckOptions.no_suppressions`. A plan built by hand has none: its runs honour no directive.
- `runner.py:finish_diagnostics(project, diagnostics, plan, files)` de-duplicates, applies the directives of the
  analysed files (`apply_suppressions`), sorts and fingerprints; `RunResult.split` keeps the suppressed diagnostics in
  `RunResult.suppressed`, out of `RunResult.diagnostics`, so every counter and the fix engine skip them.
- `incremental.py:run_with_cache` applies them the same way after merging cached and fresh diagnostics, with the
  reader of `directive_reader`: the directives of a file that may hold one (`suppression.py:may_hold_directives`) are
  kept in the `facts` table under `DIRECTIVES_KEY_PREFIX` and a hash of the path, the language, its frontend version
  and hints hash, the content and `suppression.py:directive_signature` (comment markers and native forms), never the
  plan; a warm run never analyses a file again only to read its comments (3.5.1, IDEAS 1.8);
  `store_results` stores the suppressed diagnostics without their mark and never the hygiene codes, so the cache does
  not depend on the directives.
- `outcome.py:counts_toward_failure` returns false for a suppressed diagnostic and for `jccs/ignored-suppression`.

## 4. Examples

`sources/engine/examples.py:run_example` builds an in-memory project from one `[example:*]` section, runs only that
rule with default arguments, and compares the produced `path:line:column:check` keys with `expect`. A good example
must report no non-review finding. When the rule produced fixable findings, `_fix_problems` also fixes the example
and requires a fixpoint without rejected fix, and an idempotent second run.

Used by `jccs rule --validate` (`sources/rules/validation.py`) and `--export`
(`sources/configs/custom_rules.py:export_text`), the rule editor of `jccs ui`, the self-test
(`selftest/rules/...`) and `JT_ENGINE_JCCS_Examples`.

## 5. Extension points

| Change                               | Where                                                                    |
|--------------------------------------|--------------------------------------------------------------------------|
| New run setting                      | Field of `CheckOptions`, read in `check_project`                         |
| New setting that changes diagnostics | Into `analysis_settings` or the plan, so that it is part of the file key |
| New check spanning files             | `(kind, target)` in `runner.py:FILE_SET_CHECKS`                          |
| New internal diagnostic              | Code in `sources/diagnostics/model.py`, emitted in `runner.py`           |
| New report mode                      | `sources/enums.py:ReportMode` and `runner.py:_report_key`                |
| New phase timing                     | `watch.lap("<name>")` in `check_project`                                 |

Rules and primitives are added in `sources/rules/` without touching the engine (see `howto/add-rule.md`,
`howto/add-primitive.md`).

## 6. Exit codes produced

| Code | Source                                                                               |
|------|--------------------------------------------------------------------------------------|
| `0`  | `describe_outcome`: counted diagnostics within `max_errors`                          |
| `1`  | `describe_outcome`: a check crashed, or a frontend raised on a file                  |
| `3`  | `ProjectConfigError` from config loading or `build_plan`                             |
| `4`  | `ProjectEnvironmentError`: missing start directory, unreadable project, outside root |
| `4`  | `MemoryLimitError`: a file larger than the memory budget, or the watchdog stop       |
| `5`  | `describe_outcome`: the `--timeout` budget cut the run (section 3.5.2)               |
| `84` | `describe_outcome`: counted diagnostics above `max_errors`, or a `[limits]` exceeded |

## 7. Invariants and limits

INVARIANT: `checkpoint` raises `MemoryLimitError` inside `memory_guard` once the guard measured `MEMORY_STOP_RATIO`
of the budget, and never without a guard (`JT_ENGINE_JCCS_Memory:JT_memory_guard_stop`).
INVARIANT: a budget smaller than the estimate of one file ends `jccs check` with exit `4` and the path
(`JT_ENGINE_JCCS_Memory:JT_memory_command_line`).
LIMIT:     the guard is asked between files only: one large file can take the run past the budget before the next
           checkpoint (measured: a 1.6 MB C file under `--max-memory 256M` stops at 440 MB).
LIMIT:     `refuse_large_files` uses the estimate of a C file for every language.
LIMIT:     without `/proc` (`read_pss` None) the measure is the `ru_maxrss` peak of the parent: it never goes down,
           and the workers are not counted.

INVARIANT: a rule of a language outside `CheckedLanguages.checked` is never bound (`plan.py:build_plan`,
`JT_ENGINE_JCCS_AddonPlan:JT_addon_plan_languages`).
INVARIANT: selectors of an enabled addon that is not loaded never stop the run; a 2.x ID still does
(`JT_ENGINE_JCCS_AddonPlan:JT_addon_skipped_selectors`).

INVARIANT: the policy and `[suppressions] native` never change a cache key: directives apply after the cache
(`incremental.py:store_results`, `JT_ENGINE_JCCS_Suppressions`).
INVARIANT: a suppressed diagnostic is in `RunResult.suppressed`, never in `RunResult.diagnostics`
(`runner.py:RunResult.split`).

INVARIANT: diagnostics of a run are sorted and de-duplicated, so two runs on the same input give the same order
(`runner.py:finish_diagnostics`).
INVARIANT: cached and uncached results are identical: diagnostics, fingerprints, counters and outcome
(`JT_ENGINE_JCCS_Incremental`, `JT_check_cache_runs`).
INVARIANT: a run with a crashed check stores no file entry (`incremental.py:run_with_cache`, `store_results`).
INVARIANT: the cache directory is never analysed (`api.py:_without_caches`).
INVARIANT: `FILE_SET_CHECKS` lists every primitive and target whose findings for one file depend on the set of
analysed files (`JT_incremental_spanning_check`).
INVARIANT: a crash in one check never stops the others and always gives exit code `1` (`runner.py:_run_check`,
`outcome.py:describe_outcome`).
INVARIANT: the project context holds every discovered file even when only some are analysed (`api.py:check_project`).
INVARIANT: internal codes in `NEVER_COUNTED_CODES` never count toward failure (`outcome.py:counts_toward_failure`).
INVARIANT: `hide_below` never removes a counted or `jccs/` diagnostic other than `jccs/fix-rejected`, and never
changes `outcome`, so the exit code does not depend on `--min-severity` (`api.py:hide_below`,
`JT_check_min_severity`).
INVARIANT: `[limits]` written for other rulesets than those of the run never change the exit code
(`plan.py:limits_for_rulesets`).
INVARIANT: a bad `--override` argument is a usage error (exit `2`), a bad config argument a config error (exit `3`)
(`plan.py:_argument_error`).
INVARIANT: the `[limits]` verdict does not depend on `fail_on` or `max_errors`, and an exceeded verdict gives `84`
(`JT_ENGINE_JCCS_Project:JT_check_project_limits`).
LIMIT:     the limits are compared with the analysed files only: positional paths and `--changed-only` give a verdict
on part of the project (`outcome.py:judge_limits` receives the diagnostics of the run).
LIMIT:     `check_project` always loads every project file, also for `--changed-only` and positional paths; the cache
saves parsing and checking, not reading.
LIMIT:     the run forecast counts a file with any cache row as reused: a file changed since the last run is
           estimated as cached; the last recorded run includes rendering, `--fix` and interactive time.
LIMIT:     `estimate_fix` charges every file to analyse at `SECONDS_PER_FIX_BYTE`, whether it has findings to fix or
           not (`forecast.py:estimate_fix`, `JT_ENGINE_JCCS_Forecast:JT_forecast_fix_estimate`).
INVARIANT: the long-run warning goes to stderr only, never to the report or its exit code
           (`JT_APPLICATION_JCCS_Check:JT_check_long_run_warning`).
INVARIANT: the progress line goes to a terminal stderr only and is erased before the report; a run gives the same
           diagnostics with or without `on_progress` (`JT_ENGINE_JCCS_Progress`,
           `JT_APPLICATION_JCCS_Check:JT_check_progress_line`, `JT_check_fix_progress_line`); a fix run gives the same
           outcome with or without `progress` (`JT_ENGINE_JCCS_Progress:JT_progress_fix_project_steps`).
LIMIT:     a check run file by file costs one `CheckRun` and one `Primitive.run` call per file: about 5 % more time on
           the rules phase than one call per file set (benchmark of 150 C files and of `tests/`).
LIMIT:     a typedef name added or removed anywhere changes the type hash, so it invalidates every file of the project
(`incremental.py:_type_hash`).
LIMIT:     the hints and facts of a language other than C are not stored: `load_project` reads and stores lexical names
and facts of C files only (`incremental.py:load_project`); only the hints hash enters the file keys.
INVARIANT: the file key of a file holds the hints hash of its language: another hints result, another
`[addon:<name>]` value or another text of a declared project file changes the keys of that language only
(`JT_ENGINE_JCCS_Incremental:JT_incremental_hints_hash`).
INVARIANT: the file key of a file of an addon language holds the dependency digest its frontend declares: editing a
file it depends on (a C++ header it includes) makes it a cache miss, the other files stay cached; a digest that
raises leaves the file uncached without stopping the run
(`JT_ENGINE_JCCS_Incremental:JT_incremental_addon_dependencies`, `JT_incremental_cpp_header_change`).
INVARIANT: `jccs/syntax-error` on a file is gated by the layer of the rules of its own language: a syntax rule of one
language never reports the error regions of another (`JT_LANG_JCCS_Mixed:JT_mixed_syntax_errors`,
`JT_ENGINE_JCCS_AddonPlan:JT_addon_plan_language_layer`).
INVARIANT: a `ConfigError` raised by a frontend's `hints` stops the run with exit 3, never `jccs/analysis-error`
(`analysis/project.py:ProjectContext.language_hints`, `JT_LANG_JCCS_Mixed:JT_mixed_project_files`).
LIMIT:     the project files are read for the checked languages only, and only when the project enables an addon;
a declared file that `[jccs] exclude` or `.gitignore` hides is still read (`api.py:check_project`).
INVARIANT: a file whose frontend raised is never checked nor cached, and the run exits `1`
(`runner.py:execute_plan`, `incremental.py:_decode`, `JT_LANG_JCCS_Mixed:JT_mixed_analysis_error`,
`JT_ENGINE_JCCS_Runner:JT_outcome_analysis_errors`).
LIMIT:     with `--ci --cache`, reports of a cold and a warm run differ in `summary.files.cache_hits`
(`api.py:check_project`).
LIMIT:     `check_project` loads the built-in catalog a second time only to write a new project config file
(`api.py:_builtin_rules`, iterated by `ensure_project_directory` only then).
HACK:      `examples.py` imports `sources/fixers/engine.py`, outside the engine's allowed dependencies (plan 01), to
verify the fixes of rule examples.
LIMIT:     the budget is asked between files only, in the parent and in the workers: one slow file, or one slow
           check spanning the file set, can make the run end after its budget (`budget.py`, `pool.py:_check_batch`,
           `JT_ENGINE_JCCS_Budget`).
INVARIANT: with a budget, every file to analyse is analysed or left, never both, and each file left has exactly one
           diagnostic, its `jccs/timeout` (`JT_ENGINE_JCCS_Budget:JT_budget_pool_cut`).
INVARIANT: a run with a process pool gives the same report as a serial run: diagnostics, order, data, fingerprints,
           counters and exit code, whatever the completion order of the batches (`pool.py:_merge`,
           `JT_ENGINE_JCCS_Pool`, `scripts/bench_check.py` digests).
INVARIANT: the result cache is written by the parent process only; the workers never open it
           (`incremental.py:run_with_cache`).
INVARIANT: the run state reaches the `fork` workers by inheritance only (`pool.py:_STATE`), set before the pool starts
           and cleared after it; the `forkserver` workers rebuild it with `prepare_run` and `project_context`, the code
           of `check_project` (`JT_ENGINE_JCCS_Pool:JT_pool_forkserver_same_report_c`).
INVARIANT: a `forkserver` worker never checks a project that differs from the one the checking process loaded: the
           run digest and the check keys must match, else the parent checks the batch
           (`JT_pool_forkserver_rebuild_refused`, `JT_pool_forkserver_refusals`).
INVARIANT: with `PoolStart.FORKSERVER` or `SERIAL`, the checking process never calls `os.fork`
           (`JT_UI_JCCS_Shell:JT_shell_check_workers`).
LIMIT:     the process pool relies on `fork` and `forkserver`, which JCCS supports on Linux only (plan 12): another
           platform runs serial (`pool.py:resolve_workers`).
LIMIT:     a `forkserver` worker re-imports the main module of the process (`multiprocessing` spawn rules): a script
           that starts checks with `forkserver` MUST guard its code with `if __name__ == "__main__"`; `bin/jccs`
           (`python -c`) and the `jccs` entry point are safe.
LIMIT:     addon candidates injected by the test kit cannot be pickled: such a run is serial with `forkserver`
           (`api.py:run_spec`).
LIMIT:     `ProjectContext` units built in a worker stay there: after a pool run, the parent's context has the C units
           built before the run only, and builds another language's unit again on demand.
INVARIANT: the analysis of a file is dropped once its file is done, unless a spanning check needing tokens or more
           runs on it (`FileLoop.kept`); a later reader builds it again, the same, so a context checked twice gives the
           same diagnostics (`JT_ENGINE_JCCS_Runner:JT_runner_releases_units`,
           `JT_ENGINE_JCCS_Incremental:JT_incremental_remember_released_units`).
LIMIT:     the drop does not lower the peak of a C project: `build_project_context` parses every C/H file and keeps
           its unit before the loop (facts pass); it only frees them file by file during the loop.
LIMIT:     the units of a language whose cross-file index is built (`ContextView.index`) are all built at once and
           dropped only as their files are done; `--fix` parses again the C files it collects fixes for.
LIMIT:     a dropped Python unit holds reference cycles (parent links of its tree): the cyclic garbage collector frees
           it, which costs collection time instead of being skipped at exit: about 1.5 to 3 s more on a 25 s serial
           run of `.bench/corpus-full`, none visible with the pool. Breaking the parent links on release (measured by
           hand) removes that cost; it belongs to the frontend that builds the tree.
LIMIT:     auto ignores the last recorded run: its forecast uses the file sizes only (`api.py:check_project`).
TODO:      make "spans files" an attribute of `Primitive` instead of the `FILE_SET_CHECKS` list (plan 09, section 8).
