# engine

Code:    sources/engine/
Plans:   devs/plans/01-core-architecture.md, devs/plans/03-rule-system.md, devs/plans/06-diagnostic-system.md
Checked: 2026-12-04

Orchestration of a check run: project discovery, rule selection, rule execution, outcome.

## 1. Responsibility

`sources/engine/` turns a directory and run settings into a `CheckReport`: it finds the project, loads its config and
rule catalog, selects and binds the active rules, loads every project file in memory, runs the checks and computes
the exit code. It renders nothing and writes nothing except `.JCCS/` when it is missing.

Callers: `sources/subcommands/check/handler.py:run_check`, `sources/subcommands/check/fixing.py:run_fixes`,
`sources/fixers/engine.py:fix_project`, `sources/selftest/cases.py`.

Dependency rules (plan 01): the engine MAY import `analysis`, `rules`, `configs`, `diagnostics`, `utils`, `errors`;
it MUST NOT import `cli`, `subcommands`, `outputs`. See section 7 for the current exceptions.

## 2. Files

| File          | Holds                                                                                              |
|---------------|----------------------------------------------------------------------------------------------------|
| `api.py`      | `CheckOptions`, `CheckReport`, `FixRecord`, `check_project` (the public entry point), `hide_below` |
| `scanner.py`  | `discover_files`, `load_files`, `LoadedFiles`: listing and reading project files                   |
| `plan.py`     | `build_plan`, `ActivePlan`, `BoundRule`, `BoundCheck`, `ResolvedOverride`                          |
| `runner.py`   | `run_plan`, `RunResult`, `render_message`: running checks, building diagnostics                    |
| `outcome.py`  | `counts_toward_failure`, `evaluate_outcome`, `describe_outcome`, `Outcome`                         |
| `examples.py` | `run_example`, `run_rule_examples`, `ExampleResult`: rule `[example:*]` verification               |

## 3. Data flow

`sources/engine/api.py:check_project` runs these phases; each one is timed by `_Stopwatch` and reported in
`CheckReport.timing` (`configure`, `discover`, `analyze`, `rules`).

```text
start directory, CheckOptions
  |
  v
configs.project.find_project_root -> ensure_project_directory (.JCCS/, unless create_project_directory=False)
  |
  v
configs.project.load_project_config[_file] -> ProjectConfig
  |
  v
rules.catalog.RuleCatalog.load (built-in + custom_rules_directory)
  |
  v
engine.plan.build_plan -> ActivePlan                                         [configure]
  |
  v
engine.scanner.discover_files -> engine.scanner.load_files (+ --stdin buffer) [discover]
  |
  v
analysis.project.build_project_context -> ProjectContext (every file)          [analyze]
  |
  v
targets, include globs, restrict_to -> analysed paths
  |
  v
engine.runner.run_plan -> RunResult (sorted, de-duplicated, fingerprinted)     [rules]
  |
  v
engine.outcome.describe_outcome -> Outcome (exit code, counted, reason)
  |
  v
CheckReport
```

### 3.1 Options and report

`CheckOptions` holds what does not come from `.jccs.ini`: `targets` (positional paths), `only`, `argument_overrides`,
`config_file`, `include`/`exclude` (added to the config lists), `fail_on`, `max_errors`, `strict_heuristics`,
`create_project_directory`, `restrict_to` (files from `--changed-only`), `buffer` (`--stdin` path and bytes).

`CheckReport` bundles the root, config, catalog, plan, project context, result, outcome, thresholds and timing.
`fixing` and `fixes` are set only by `sources/subcommands/check/fixing.py:_fixed_report` after `--fix`.
`min_severity` (default `info`) and `hidden` (default `0`) are set only by `hide_below` (section 3.7).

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

`load_files` reads files into memory. Files above `max_file_size` or unreadable are listed in `LoadedFiles.skipped`
with a reason and become `jccs/file-skipped` diagnostics. If no file at all can be read, it raises
`ProjectEnvironmentError`.

### 3.4 Plan

`sources/engine/plan.py:build_plan` selects and binds rules:

1. Without `only`: every rule whose status is not `preview`, plus `[rules] enable`, minus `[rules] disable`, then the
   `enabled` key of `[rule:<id>]`. With `only`: exactly the selected rules or checks.
2. Rules enabled only by a path override (`[override:<glob>]`) are bound as dormant: they run only on matching paths
   (`ActivePlan.check_enabled_for`).
3. Rules whose `requires_jccs` does not match `PROGRAM_VERSION` are skipped with a warning.
4. `supersedes` disables the superseded rule with a warning; `conflicts_with` raises `ProjectConfigError`.
5. Each rule is bound (`_bind_rule`): effective arguments (defaults, config, `--override`), check parameters
   (`sources/rules/loader.py:bind_parameters`), effective severity and detection.
6. `ActivePlan.layer` is the highest analysis layer used by any check.

### 3.5 Run

`sources/engine/runner.py:run_plan`:

1. For each analysed file, internal diagnostics (`_file_diagnostics`): `jccs/file-skipped`, `jccs/encoding`, and
   `jccs/syntax-error` when the plan uses the syntax layer and the parser left error regions.
2. For each bound check of the active and dormant rules: the files of the right kinds, accepted by the rule and
   enabled for the path; then `_run_check` builds a `CheckRun` and calls `Primitive.run`.
3. Findings outside the given files are dropped; the check's `report` mode de-duplicates them (`_report_key`).
4. Each finding becomes a `Diagnostic` (`_to_diagnostic`): message from the template (`render_message`, unknown
   placeholders kept), `data` with `value`/`limit`, review flag for non-automatic checks, fix applicability and kind.
5. A crashing check yields one `jccs/internal-error` diagnostic (`_internal_error`); other checks still run.
6. Diagnostics are de-duplicated, sorted by `Diagnostic.sort_key`, and fingerprinted
   (`sources/diagnostics/fingerprint.py:assign_fingerprints`).

### 3.6 Outcome

`sources/engine/outcome.py:counts_toward_failure` decides whether a diagnostic counts: severity at or above
`fail_on`, never for manual checks or `NEVER_COUNTED_CODES`, heuristic ones only with `strict_heuristics`.
`describe_outcome` returns exit code `1` when any `jccs/internal-error` exists, `84` when more than `max_errors`
diagnostics count, else `0`, with a reason such as `3 finding(s) >= minor exceeded max_errors 0`. When heuristic
review items are counted, the reason adds `(including N heuristic review item(s))` after the threshold.

### 3.7 Hiding low severities

`sources/engine/api.py:hide_below` applies `--min-severity` to a finished `CheckReport`. It is not part of
`check_project`: the caller (`sources/subcommands/check/handler.py:run_check`) calls it after the outcome is computed.

1. `effective_min_severity(requested, fail_on)` returns the lower of the two levels, so the minimum never rises above
   the failure threshold.
2. A diagnostic is kept when its severity is at or above that minimum, when its `rule_id` starts with
   `INTERNAL_PREFIX` (`jccs/`), or when `counts_toward_failure` holds for it.
3. The report is copied (`dataclasses.replace`) with the kept diagnostics in `result`, `min_severity` set to the
   effective minimum and `hidden` increased by the number removed.

`outcome`, `timing` and every other field stay as they were.

## 4. Examples

`sources/engine/examples.py:run_example` builds an in-memory project from one `[example:*]` section, runs only that
rule with default arguments, and compares the produced `path:line:column:check` keys with `expect`. A good example
must report no non-review finding. When the rule produced fixable findings, `_fix_problems` also fixes the example
and requires a fixpoint without rejected fix, and an idempotent second run.

Used by `jccs rule --validate` and `--export` (`sources/subcommands/rule/handler.py`), the self-test
(`selftest/rules/...`) and `JT_ENGINE_JCCS_Examples`.

## 5. Extension points

| Change                  | Where                                                          |
|-------------------------|----------------------------------------------------------------|
| New run setting         | Field of `CheckOptions`, read in `check_project`               |
| New internal diagnostic | Code in `sources/diagnostics/model.py`, emitted in `runner.py` |
| New report mode         | `sources/enums.py:ReportMode` and `runner.py:_report_key`      |
| New phase timing        | `watch.lap("<name>")` in `check_project`                       |

Rules and primitives are added in `sources/rules/` without touching the engine (see `howto/add-rule.md`,
`howto/add-primitive.md`).

## 6. Exit codes produced

| Code | Source                                                                               |
|------|--------------------------------------------------------------------------------------|
| `0`  | `describe_outcome`: counted diagnostics within `max_errors`                          |
| `1`  | `describe_outcome`: a check crashed                                                  |
| `3`  | `ProjectConfigError` from config loading or `build_plan`                             |
| `4`  | `ProjectEnvironmentError`: missing start directory, unreadable project, outside root |
| `84` | `describe_outcome`: counted diagnostics above `max_errors`                           |

## 7. Invariants and limits

INVARIANT: diagnostics of a run are sorted and de-duplicated, so two runs on the same input give the same order
(`runner.py:run_plan`).
INVARIANT: a crash in one check never stops the others and always gives exit code `1` (`runner.py:_run_check`,
`outcome.py:describe_outcome`).
INVARIANT: the project context holds every discovered file even when only some are analysed (`api.py:check_project`).
INVARIANT: internal codes in `NEVER_COUNTED_CODES` never count toward failure (`outcome.py:counts_toward_failure`).
INVARIANT: `hide_below` never removes a counted or `jccs/` diagnostic and never changes `outcome`, so the exit code
does not depend on `--min-severity` (`api.py:hide_below`, `JT_check_min_severity`).
LIMIT:     `check_project` always loads every project file, also for `--changed-only` and positional paths.
LIMIT:     `RuleCatalog.load()` runs twice when the project has custom rules (built-in, then built-in plus custom).
HACK:      `examples.py` imports `sources/fixers/engine.py`, outside the engine's allowed dependencies (plan 01), to
verify the fixes of rule examples.
TODO:      `--parallel`, `--timeout`, `--cache` and `--baseline` are refused before reaching the engine (plan 02).
