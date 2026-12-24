# subcommands

Code:    sources/subcommands/
Plans:   devs/plans/01-core-architecture.md, devs/plans/02-cli-specification.md, devs/plans/07-automatic-fixing.md,
         devs/plans/10-integrations.md, devs/plans/11-testing-and-quality-assurance.md,
         devs/plans/12-distribution-and-maintenance.md, devs/plans/09-performance.md, devs/plans/13-insights.md,
         devs/plans/14-watch-and-shell.md, devs/plans/05-configuration-system.md, devs/plans/15-explanations.md,
         devs/plans/16-project-setup.md, devs/plans/17-terminal-ui.md, devs/plans/ui/02-jobs-and-backend.md,
         devs/plans/18-addon-system.md, devs/plans/32-team-adoption.md, devs/plans/35-update-notice.md,
         devs/plans/34-format-and-lsp.md, devs/plans/37-hardening.md
Checked: 2026-12-24

The commands of JCCS: the dispatcher, the global actions, and one handler per subcommand (`check`, `watch`, `format`,
`rule`, `info`, `test`, `update`, `explain`, `stats`, `score`, `history`, `doctor`, `init`, `prompt`, `ui`, `addons`).

## 1. Responsibility

`sources/subcommands/` reads a `ParsedArguments`, calls the domain packages, writes the result on the `Services`
streams and returns an `ExitCode`.

- Handlers MAY depend on every domain package (plan 01). They MUST NOT print errors or exit: they raise a
  `JccsError` subclass, and `sources/application.py:main` prints it and returns its `exit_code`.
- Handlers MUST NOT read `sys` or `os.environ`: streams, environment and working directory come from
  `sources/services.py:Services`.
- A subcommand package MUST NOT import another subcommand package (plan 01). See section 18 for the exceptions.
- Handler modules are imported only when their command runs (`registry.py`), so `--help`, `--version` and `info`
  never load the engine.
- Logic that `jccs ui` also runs lives in a domain package, not in a handler (UIJ-07): rule settings and custom rules
  in `sources/configs/`, rule JSON and validation in `sources/rules/`, explanation context in `sources/explain/`,
  history, stats and score payloads in `sources/insights/`, `init` planning and `info` data in `sources/setup/`, the
  fix session in `sources/fixers/session.py`, the polling states and run decisions of `watch` in `sources/watch/`.
  The handlers of `check`, `doctor` and `watch` keep public helpers that the UI backend imports (section 18).

## 2. Files

| File                   | Holds                                                                                                               |
|------------------------|---------------------------------------------------------------------------------------------------------------------|
| `base.py`              | `Command`: abstract base, `spec` (a `CommandSpec`) and `run`                                                        |
| `registry.py`          | `COMMANDS` (name to `"module:Class"`), `load_command`                                                               |
| `runner.py`            | `dispatch`, global actions                                                                                          |
| `clean.py`             | `run_clean` (`--clean`, `--clean-all`), `run_restore` (`--restore`), `run_clean_backups`                            |
| `check/command.py`     | `CheckCommand`                                                                                                      |
| `check/handler.py`     | `run_check`, settings, options, rendering, rollback, run status, history recording, baseline and changed lines      |
| `check/fixing.py`      | `run_fixes`: `--fix`, `--diff`, `--interactive`, `--unsafe-fixes`, journal, rewrite, post-fix report                |
| `check/interactive.py` | `make_asker`, `fix_hunk`, `PROMPT`, `HELP`: the question of `--fix --interactive`                                   |
| `watch/command.py`     | `WatchCommand`                                                                                                      |
| `watch/handler.py`     | `run_watch`, `build_session`, `watch_settings`, `options_builder`, `_reject`, `_poller`, SIGTERM handler            |
| `watch/handler.py`     | Shared with the UI: `load_watch_configs`, `merge_watch_settings`, `build_poller`, `git_state_files`                 |
| `format/command.py`    | `FormatCommand`                                                                                                     |
| `format/handler.py`    | `run_format`, `read_options`, `FORMAT_MAX_PASSES`; shared with the UI: `format_report`, `FormatRun`, `write_format` |
| `rule/command.py`      | `RuleCommand`                                                                                                       |
| `rule/handler.py`      | `run_rule`, `RuleActions`, `Workspace`, `_edit_config`                                                              |
| `rule/render.py`       | Text views of rules; re-exports the JSON views of `sources/rules/payload.py`                                        |
| `info/command.py`      | `InfoCommand`                                                                                                       |
| `info/handler.py`      | `run_info`, `render_human`, `_Painter`; re-exports `sources/setup/info.py` names                                    |
| `test/command.py`      | `TestCommand`                                                                                                       |
| `test/handler.py`      | `run_test`, `run_test_cases`, `TestOptions`, `test_options` (shared with `addons --test`)                           |
| `test/runner.py`       | `TestCase`, JarTest adapter, selection, timeout, execution                                                          |
| `test/render.py`       | Text, JSON, JUnit reports and `--list`                                                                              |
| `update/command.py`    | `UpdateCommand`                                                                                                     |
| `update/handler.py`    | `run_update`, `UpdateContext`                                                                                       |
| `explain/command.py`   | `ExplainCommand`                                                                                                    |
| `explain/handler.py`   | `run_explain`, `_context` (project discovery, warnings), `_columns`                                                 |
| `stats/command.py`     | `StatsCommand`                                                                                                      |
| `stats/handler.py`     | `run_stats`                                                                                                         |
| `stats/render.py`      | `render_stats` (text and `--graph`), `render_stats_json`                                                            |
| `score/command.py`     | `ScoreCommand`                                                                                                      |
| `score/handler.py`     | `run_score`, `render_score`                                                                                         |
| `history/command.py`   | `HistoryCommand`                                                                                                    |
| `history/handler.py`   | `run_history`, `render_runs`, `render_graph`, `render_projects`, `_forget`                                          |
| `doctor/command.py`    | `DoctorCommand`                                                                                                     |
| `doctor/handler.py`    | `run_doctor`, `_context`, `summary`, `render_text`, `render_json`, `_repair`                                        |
| `doctor/handler.py`    | Shared with the UI: `doctor_context`, `apply_repairs`, `write_repair_log`                                           |
| `init/command.py`      | `InitCommand`                                                                                                       |
| `init/handler.py`      | `run_init`, `_choose` (wizard questions); planning in `sources/setup/project_init.py`                               |
| `prompt/command.py`    | `PromptCommand`                                                                                                     |
| `prompt/handler.py`    | `run_prompt`                                                                                                        |
| `ui/command.py`        | `UiCommand`                                                                                                         |
| `ui/handler.py`        | `run_ui`, start-up checks, `start_check_workers`, `install_command`, `has_project`, `UiUnavailableError`, crash log |
| `addons/command.py`    | `AddonsCommand`                                                                                                     |
| `addons/handler.py`    | `run_addons`, `AddonsContext`, `_action`, `_installed`, `_refuse_disabled`, `_check_rows`, `_run_tests`             |
| `addons/render.py`     | `render_list_text`, `render_list_json`, `render_show_text`, `render_show_json`, `render_check_*`, `CheckRow`        |

Every `<name>/command.py` has the same shape: a `Command` subclass whose `spec` is the matching
`sources/constants.py` command and whose `run` imports `<name>/handler.py` and calls `run_<name>`.

## 3. Dispatch

```text
application.main(argv, services)
  -> cli.parser.ArgumentParser(ROOT_COMMAND).parse(argv)
  -> subcommands.runner.dispatch(arguments, services)
       --help            -> cli.help.render_help(chain)         exit 0
       -h                -> cli.help.render_usage(chain)        exit 0
       --clean-all, --restore, --clean-backups + subcommand -> UsageError   exit 2
       --clean, --clean-all   -> clean.run_clean                first; a declined --clean-all stops here (exit 0)
       no subcommand     -> runner._global_action               --version, --paths, --restore, --clean-backups,
                                                                --completion, --clean alone (exit 0), else usage (exit 2)
       subcommand        -> registry.load_command(name).run(arguments, services)
```

- `load_command` imports `"module:Class"` from `COMMANDS` and instantiates it; a name declared in
  `sources/constants.py` but absent from `COMMANDS` raises `FeatureUnavailableError` (exit `2`).
- `--clean` acts on the project of the subcommand's `-r` when it is called, else of the cwd (`clean._target_root`);
  `--clean-all` is not inherited and runs alone, on the project of the cwd. Their messages go to stderr before a
  subcommand, to stdout alone. File operations live in
  `sources/configs/cleanup.py` (plan 05, section 10.1).
- `jccs --paths` prints `sources/configs/project.py:project_paths` (root, `.JCCS/`, config, custom rules, logs, fix
  journal, then `cache: <directory>` or `cache: disabled`); `jccs info --config-path` uses the same function.

How flags reach a handler: the handler reads its own flags from `arguments.command[<name>]` (`FlagValue.value`,
`is_called`, `token`), inherited global flags such as `no_color` with `arguments.value(<name>)`, and operands from
`arguments.operands` (`sources/cli/context.py`).

## 4. check

### 4.1 Flow

`check/handler.py:run_check`:

1. `read_settings`: console level, verbosity, output format and destination, `--report` targets, CI mode, fixing
   flags, `--baseline`, `--baseline-write`, `--no-baseline` and `--changed-lines` (`CheckSettings.baseline`,
   `baseline_write`, `no_baseline`, `changed_lines`). Refuses unavailable flags (`_reject_unavailable` on
   `UNAVAILABLE_FLAGS`, empty since 3.8.0; `FeatureUnavailableError`) and invalid combinations
   (K3: `--extreme-silent` with a machine format on stdout; K8: `--strict` with another `--fail-on`; K9: two writers
   on one destination; `--diff` with a non-text format; K20: `check_text_layout`, `--group-by` or `--top` without a
   text output, section 4.5). `--group-by` (`GroupBy`), `--top`, `--since-last` and `--interactive` fill
   `CheckSettings.group_by`, `top`, `since_last` and `interactive`.
2. `sources/configs/project.py:require_root_directory` checks `--root` (a file is a `UsageError`, exit `2`, that
   says to give its folder; a missing path a `ProjectEnvironmentError`, exit `4`), then `read_options` builds
   `sources/engine/api.py:CheckOptions`: operands and `--stdin-filelist` paths as targets, `--changed-only` files
   from `sources/integrations/git/repository.py:changed_files` (with `--changed-lines`, the same function with its
   ref: only the touched files are analysed; with the ref `:staged` (`STAGED_REF`), `staged_contents` reads the index
   version of each added, copied, modified or renamed file into `CheckOptions.contents`, so the engine checks what
   the commit holds, not the work tree), the `--stdin` buffer, rule
   selection (`--only` selectors as typed), overrides (`--override <rule> <arg> <value>`, by rule as typed), the
   `--ruleset` values (`CheckOptions.rulesets`), the thresholds. `--strict` sets both `fail_on = info` and
   `strict_heuristics = True`. Cache fields: `--no-cache` sets `use_cache = False`; `--cache <dir>` sets
   `use_cache = True` and `cache_directory` (relative to the current directory); otherwise `--ci` sets
   `use_cache = False`, and without any of them the config decides (`use_cache = None`). `--parallel` sets
   `CheckOptions.parallel` (None for `auto` and without the flag, else N >= 1); with `--stdin` it is always `1`
   (plan 26 §5.1; the engine enforces it too). `--timeout` sets `CheckOptions.timeout` (seconds, engine.md §3.5.2);
   its `FlagSpec` conflicts with `--fix` and `--rollback`. `--cache` and `--no-cache`
   conflict in their `FlagSpec` (`sources/constants.py:CHECK_FLAGS`), so the parser refuses both together (exit `2`).
   K19: with `--interactive`, stdin and stdout MUST both be terminals (`Services.is_tty`), else `UsageError`
   `--interactive needs a terminal.` (exit `2`). With `--since-last`, `read_reference` reads the reference snapshot now,
   before the analysis (section 4.6). Standard input is read by `sources/utils/stdin.py:read_stdin_bytes` in chunks of
   `STDIN_CHUNK_BYTES` up to a limit (`STDIN_MAX_BYTES` for `--stdin`, `FILELIST_MAX_BYTES` for `--stdin-filelist`):
   a closed stdin or a larger input is a `UsageError` (exit `2`), so `/dev/zero` never fills the memory.
   `_stdin_filelist` refuses NUL bytes without `--null` (hint: add `--null`) and more than `FILELIST_MAX_PATHS`
   paths, both `UsageError` (exit `2`).
3. Opens the run log (`sources/utils/logging.py:RunLog`) in `.JCCS/logs/` unless `--no-log`.
4. `--rollback`: `_run_rollback` restores a fix journal and returns (no analysis).
5. `sources/engine/api.py:check_project` analyses the project. Through `CheckOptions.on_forecast`, `_warn_long_run`
   warns before the analysis when the run is estimated to last at least `LONG_RUN_SECONDS`; with `--fix` the estimate
   is `sources/engine/forecast.py:estimate_fix` (scan plus fix passes), else `estimate_run`. Then `_trace_report`
   writes warnings and verbose traces, including `workers: <n>` (`CheckReport.workers`, the processes actually used)
   and the `describe_cache` line: `cache: off`, `cache: unusable (<reason>), every file analysed`, or
   `cache: <hits>/<total> file(s) from cache (<directory>[; read only][; <problem>])`. Cache problems are never
   warnings or errors.
6. `--fix`: `_run_fix` calls `check/fixing.py:run_fixes` (with `make_asker` under `--interactive`, section 4.7;
   `unsafe=True` under `--unsafe-fixes`, which adds `unsafe` to `FixOptions.applicability`). With `--changed-lines`,
   `_run_fix` first computes the changed lines (`changed_lines_report`) and passes them as `changed_lines`: every line
   of a new file (`None`), else the changed lines of each file (section 4.2).
   With `--diff`, `_finish_diff` prints the diff and returns the exit code of the analysis before fixing. When
   `FixRun.interrupted`, it writes `jccs: interrupted: N file(s) fixed before Ctrl-C were kept`, closes the log with
   `INTERRUPTED` and returns `ExitCode.INTERRUPTED` (130): no status, no report, no history. Otherwise the report
   becomes the post-fix report, kept as `recorded`. Then the two filters of plan 32 run, in this order, on the
   post-fix report (section 4.8): `baseline_report` (TEAM-01) and `changed_lines_report` (TEAM-02). The `--diff` path
   applies them too before `_finish_diff`, so its exit code counts only the findings both filters keep. After the
   filters, when `--changed-lines` is given without `--fix` and a `sarif` or `review` report is asked for,
   `sources/integrations/review/suggest.py:fix_suggestions` runs on `hide_below` of the filtered report, so only the
   findings shown after `--min-severity` get a suggestion; `review_suggestions` then combines them.
7. `write_run_status` writes `<root>/.JCCS/status` for the shell prompt (`devs/docs/sources/insights.md` §4):
   state from the exit code of the report (before `--exit-zero`), counted findings, review items, `report_score`,
   end time and `run_scope`. It runs after `--fix` and before `--min-severity`, so the status describes the post-fix
   report and every counted diagnostic. It writes nothing under `--ci`, for a `--stdin` buffer or with `--diff`
   (step 6 returns first), and never creates `.JCCS/`; a write error is ignored. When `check_project` raises a
   `JccsError` other than a usage error, `run_check` writes an error status (`error - - - <epoch> <scope>`) before
   re-raising.
8. `sources/engine/api.py:hide_below` removes the diagnostics below `--min-severity` (counted ones included, since
   3.3.0), except `jccs/` ones other than `jccs/fix-rejected` (it follows the filter like any `info` item), and
   records the minimum, the hidden count and the hidden counted count (`CheckReport.hidden_counted`, shown as
   `(N counted)` by the text summary) in the report. The outcome is
   already computed and does not change. Every output below sees the filtered report; `_trace_report` (step 5) and
   the `--diff` path (step 6) and the status (step 7) see the full one. With `--since-last`, `since_last_report`
   then keeps the new diagnostics only (section 4.6). Then the optional `observe(analysed, shown)` callback of
   `run_check(arguments, services, observe=)` receives the report before `hide_below` and the shown one, before any
   output is written; `jccs ui` uses it to get the structured reports of the same run (ui/02 UIC-06).
9. `render_check_report` renders the report (text through `sources/outputs/terminal/`, other formats through
   `sources/outputs/registry.py:render_report`) to stdout or `--output`. The view comes from `check_report_view`
   (section 4.4), the renderer options from `check_render_options`.
10. `write_report_files` writes the `--report` artifacts (view from `check_report_view` too). `_github_files`,
    under `--ci`, writes `sources/engine/outcome.py:limits_record` on stderr when `report.outcome.limits` is set
    (`jccs: limits: status=rejected name="Epitech TA" fatal=0/0 major=5/0 minor=12/3`), whatever the format, then,
    in GitHub Actions, the job summary and outputs (`sources/integrations/ci/github.py`).
11. `_record_history` records the run in the history store (`devs/docs/sources/insights.md` §6). It receives
    `recorded`, the report before the filters of step 6 and before `hide_below` (post-fix with `--fix`), and the hidden
    count after it. It returns without recording
    with `--no-history` (`CheckSettings.no_history`), under `--ci`, for a `--stdin` buffer, when the outcome is
    neither `0` nor `84`, without a global directory (no `JCCS_GLOBAL_DIR`, no `HOME`: warning
    `history not recorded: <NO_GLOBAL_DIRECTORY>`, `sources/insights/store.py`), or when
    `sources/configs/project.py:history_settings` says off. `--fix --diff` (step 6) and `--rollback` (step 4) return
    before it. A relative `JCCS_GLOBAL_DIR` or a `HistoryStoreError` of the store gives the warning
    `history not recorded: <message> <hint>` (the hint of the error, when it has one); an invalid global config
    gives `global config ignored: <message>` and the defaults. `_warn` writes `jccs: warning: <text>` on stderr
    unless `--super-silent` or `--extreme-silent`, and always to the run log (scope `history`); `_error_text` keeps
    the first line of the message, without the hint.
    For a `full` run (`run_scope`), it then writes the snapshot `<global>/projects-3/<id>.json` read by `stats`
    (`sources/insights/snapshot.py:build_snapshot`, `write_snapshot`; `devs/docs/sources/insights.md` §6.5) with the
    run id `HistoryStore.record` returned. A `HistoryStoreError` there gives the warning
    `history snapshot not written: <message>`; the history row stays.
12. Exit code: the report's, the result of `write_baseline_file` with `--baseline-write` (section 4.8), `0` instead
    of `84` with `--exit-zero`, `4` when a fixed file could not be written. The history step never changes it.

Public helpers reused by `watch` (section 16): `CheckSettings`, `read_report_targets` (the `--report` targets and the
K9 refusal), `render_check_report`, `check_report_view`, `check_render_options`, `write_report_files` and
`write_run_status`. The UI backend (`sources/ui/backend/check.py`, `live.py`, `fixes.py`) imports `run_check`,
`report_score`, `describe_cache`, `CheckSettings` and `check/fixing.py:run_fixes`, `dirty_files`.

### 4.2 Fixing

`check/fixing.py:run_fixes` runs `sources/fixers/engine.py:fix_project` on the analysed files (or
`sources/fixers/interactive.py:fix_project_interactive` when an `ask` callback is given), then:

| Mode     | Effect                                                                                                                                    |
|----------|-------------------------------------------------------------------------------------------------------------------------------------------|
| `--diff` | `sources/fixers/diff.py:project_diff` of the changed files; nothing written, no journal                                                   |
| `--fix`  | Journal (`sources/fixers/journal.py:create_journal`) unless `--no-backup`, then each file through `sources/fixers/writer.py:replace_file` |

`_fixed_report` rebuilds the `CheckReport`: remaining diagnostics (original ones for files that could not be
written), rejected fixes as `jccs/fix-rejected` info diagnostics, fingerprints, a recomputed outcome and the
`FixRecord` list. `_unexplained` adds one more `jccs/fix-rejected` info diagnostic
(`fix for <code> not applied: no <level> edit could be proved here`) for each remaining finding that claims a fix of
an applied level, in a written file the run could fix, with no rejected fix on the same path, line and rule: the
fixer found no edit it could prove. `dirty_files` lists files with uncommitted changes for a verbose warning.

`run_fixes(..., changed_lines=)` (`--fix --changed-lines`) maps each path to the lines fixes may edit (`None`: the
whole file, for a new file). It sets `FixOptions.changed_lines` and makes one pass (`max_passes = 1`,
`max_multi_file_passes = 1`), since the line numbers belong to the text before the fixes. A finding is eligible for
`_unexplained` only when one of its lines (`sources/fixers/engine.py:diagnostic_lines`) is a changed line.

When at least one file was written, `run_fixes` calls `sources/engine/api.py:remember_run` with the project and
result of the final fix pass, so the next `check` serves the fixed files from the result cache. `--diff` writes
nothing, so it stores nothing. The fix engine itself never reads the cache.

### 4.3 Exit codes

| Code  | When                                                                                                 |
|-------|------------------------------------------------------------------------------------------------------|
| `0`   | No failing finding, or `--exit-zero`                                                                 |
| `84`  | Findings above the threshold and budget, or a `[limits]` severity exceeded                           |
| `1`   | A check crashed                                                                                      |
| `2`   | Usage error, `-r <file>`, closed or oversized stdin, NUL bytes without `--null`                      |
| `3`   | Invalid `jccs.ini`, `--config`, rule file or baseline file                                           |
| `4`   | Missing root or path, unreadable target, git problem, write failure, rollback kept a file            |
| `130` | Ctrl-C during `--fix --interactive` (files finished before are written)                              |

### 4.4 Explanations

`check --explain` (`CheckSettings.explain`) or `[jccs] explain = true` in the project config
(`sources/configs/project.py:ProjectConfig.explain`) turns on the decoration of plan 15 §9.
`check/handler.py:check_report_view` builds the `ReportView` given to every renderer of steps 9 and 10:

- off: `ReportView.build(report)`;
- on: `ReportView.build(report, short_explanations(report.catalog, <rule IDs>))`, with
  `sources/explain/build.py:short_explanations`. The rule IDs are those of the shown diagnostics (the report after
  `hide_below`) and those of the active plan (`report.plan.rules`), so the SARIF rule descriptors of rules without a
  finding carry their help too.

The renderers print the decoration (`devs/docs/sources/outputs.md` §4.1). The outcome, the counts, the status file,
the history row and the GitHub job files (`_github_files` builds its own view without explanations) do not change.
`--explain` conflicts with `--summary-only`, `--super-silent` and `--extreme-silent` in its `FlagSpec`
(`sources/constants.py:CHECK_FLAGS`, K21 of plan 02): the parser refuses them together (exit `2`). The config key
never raises an error; with those flags it has nothing to decorate.

### 4.5 Text layout

`--group-by <file|rule|severity>` and `--top <n>` (plan 08 §4.4, §4.5) reach the text renderer through
`render_check_report` (`TextOptions`) and `check_render_options` (`RenderOptions`, for `--report text:`). Without
`--group-by`, both use `GroupBy(report.config.group_by)` (`[jccs] group_by`). The layout itself is in
`devs/docs/sources/outputs.md` §6.1.

- K20, `check_text_layout`: the flags need the text format on stdout or a text `--report`; otherwise `UsageError`
  `<flag> only changes the text format.` (exit `2`). The config key is never refused.
- K21: both flags conflict with `--summary-only`, `--super-silent` and `--extreme-silent` in their `FlagSpec`.
- K30: `--top` uses the `positive_int` converter, so `--top 0` is a parser error (exit `2`).

### 4.6 Since last

`--since-last` (plan 13 §5) shows only the diagnostics new since the last recorded full run.

1. `read_reference` (before the analysis): `sources/insights/snapshot.py:read_snapshot` of
   `<global>/projects/<project_id>.json`. No global directory, no snapshot or a `HistoryStoreError` give None and the
   notice `jccs: note: no previous run: every finding is new` (unless `--super-silent` or `--extreme-silent`).
2. `since_last_report` (after `hide_below`): `selection_signature` of the run, then
   `sources/insights/since_last.py:compare_since_last(shown, analysed, reference, partial, selection)`; `partial` is
   `run_scope(options) is not RunScope.FULL`. A reference with `selection_changed` gives the notice
   `jccs: note: the previous run used a different rule selection; new and fixed may include rule changes`.
3. The renderers read `CheckReport.since_last` (`devs/docs/sources/outputs.md` §6.1, §6.2, §6.6). A reference finding
   that a directive now suppresses counts in `SinceLast.suppressed`, never in `fixed`; the text line ends with
   `Suppressed: <n>` when it is not 0 (plan 25).

The exit code, the status file and the history row use the report before `since_last_report`. K22: the flag
conflicts with `--stdin`, `--diff` and `--rollback` in its `FlagSpec`.

### 4.8 Baseline and changed lines

The filters of plan 32 run after `--fix` (step 6) and before `write_run_status` (step 7). Each one removes findings
from the report and computes the outcome again on the kept ones (`devs/docs/sources/insights.md` §6.8, §6.9).

| Helper                                            | Behaviour                                                                     |
|---------------------------------------------------|-------------------------------------------------------------------------------|
| `baseline_report(report, options, settings, ...)` | `--baseline` (relative to the working directory), else `[jccs] baseline`      |
|                                                   | (relative to the project root) unless `--no-baseline`; nothing with           |
|                                                   | `--baseline-write`; `partial` is `run_scope(options) is not RunScope.FULL`    |
| `changed_lines_report(report, settings, ...)`     | `--changed-lines`: `integrations.git.repository.changed_lines` of the root,   |
|                                                   | then `insights.changed_lines.apply_changed_lines`                             |
| `write_baseline_file(report, settings, ...)`      | `--baseline-write`: writes `recorded` and returns `OK`; a run whose exit code |
|                                                   | is `1` or `5` writes nothing, prints `jccs: baseline not written: <reason>`   |
|                                                   | and keeps its exit code                                                       |

- The status file, `hide_below`, the outputs and `--report` see the filtered report; the history row and the
  snapshot see `recorded`, so `--since-last` (refused with `--baseline`) and `stats` stay comparable with runs
  without a filter.
- `write_baseline_file` writes the report after `--fix`: `--fix --baseline-write` prunes the fixed findings. It prints
  `jccs: baseline written to <path>: <n> finding(s)[ (<m> below --min-severity <level>)][; <k> fatal, review or
  unsuppressible item(s) not written]` on stderr below `--extreme-silent`, and the same text in a log line. `<m>`
  counts the written findings (`sources/insights/baseline.py:hideable`) below the effective `--min-severity`
  (`effective_min_severity`); `<k>` counts the findings `hideable` refuses, internal `jccs/` items left out. Each
  part is printed only when its count is not 0.
- `--baseline` and `[jccs] baseline` files are read up to `BASELINE_MAX_BYTES`
  (`sources/insights/baseline.py:read_baseline`); a larger file is a `ConfigError` (exit `3`).
- Refusals in the `FlagSpec` conflicts (`sources/constants.py:CHECK_FLAGS`, exit `2`): `--baseline` with
  `--baseline-write`, `--no-baseline` or `--since-last`; `--baseline-write` with `--stdin`, `--diff` or `--rollback`;
  `--no-baseline` with `--baseline-write`; `--changed-lines` with `--changed-only`, `--stdin-filelist`, `--stdin` or
  `--baseline-write` (plan 32, open question 1).
- A missing or invalid baseline file is a `ConfigError` (exit `3`); `--changed-lines` outside a work tree, without
  git or with an unknown ref is a `ProjectEnvironmentError` (exit `4`), as `--changed-only`.

### 4.7 Interactive fixing

`-i`, `--interactive` (plan 07 §12) needs `--fix` (`FlagSpec.requires`, K16) and conflicts with `--diff`, `--ci`,
`--stdin`, `--stdin-filelist`, `--rollback` (K17), `--super-silent` and `--extreme-silent` (K18); K19 is checked in
`run_check` (section 4.1, step 2).

`check/interactive.py:make_asker` returns the `ask` callback of `fix_project_interactive`
(`devs/docs/sources/fixers.md` §6.8). It writes on stderr, coloured by a `Style` of stderr (`--no-color` honoured):

```text
<path>:<line>:<col> [<code>] <message>
<fix_hunk: unified diff of this fix alone, a/<path> b/<path>, FIX_CONTEXT_LINES (3), tabs as `→` + 3 spaces (TAB_MARK)>
Apply? [y]es [n]o [a]ll in file [A]ll [q]uit [?]help
```

A multi-file fix (plan 28, C6) is passed its other files (`ask(fix, source, others)`); `fix_hunk` then shows one hunk
per file, the file of the diagnostic first. `y`, `n`, `a`, `A` and `q` (`ANSWERS`) are returned; `?` prints `HELP` and
asks again; any other line asks again; end of input returns `q`. Ctrl-C raises `KeyboardInterrupt` inside the session.
The journal and the report hold only the accepted fixes.

## 5. rule

`rule/handler.py:run_rule` selects one action (`_selected_action`, `list` by default), checks the modifiers
(`--category` only with `list`/`search`, `--language` only with `create` (`LANGUAGE_ACTIONS`), `--json` only with
`list`, `show`, `search`, `validate`), then:

- `--show` prints `suppressible: yes` with the directive of the rule's language, or `no (fatal)`, `no (rule file)`,
  `no (project)` (`sources/rules/suppressible.py:rule_suppressibility`, plan 25); `--json` carries `suppressible`
  with its source (rule JSON schema 3).

- `--validate <path>` runs without a project: `RuleActions.validate` calls
  `sources/rules/validation.py:validate_rule_file` (load, then `run_rule_examples`); exit `3` when there are problems.
- Every other action opens a `Workspace` (`_open_workspace`): project root, `.JCCS/` (created if missing, except for
  the actions of `READ_ONLY_ACTIONS`: `list`, `show`, `search`, `export` and `list_rulesets` create nothing and load
  the default config when the project has no `.JCCS/`), the
  project config loaded with its addons (`sources/addons/project.py:load_project`, honouring `--no-addons`), the
  `AddonSet` and the custom rules directory; `--ruleset` values are merged into the config with
  `sources/engine/plan.py:with_ruleset_flags` (exit `2` on an unknown set). `_catalog` loads the rules of every
  built-in set plus the custom rules, with the `[rules] custom_prefix` of the project.
- Every flag that names a rule (`--show`, `--set`, `--enable`, `--disable`, `--delete`, `--reset`, `--duplicate`,
  `--export`) takes one reference, a code or a qualified ID, resolved by `custom_rules.find_rule`: a 2.x ID
  (`functions/number_of_lines`) is a `UsageError` (exit `2`) with the qualified suggestion (plan 22, SET-04).
- `list` and `search` print the rules of every set, grouped by `<set> / <category> (<language>)`, with the state
  `on`, `off` or `not selected` (`rule_settings.rule_states` with the `RulesetSelection` of the plan); `--list --json`
  and `--show --json` carry `schema_version` 2 (`package`, `ruleset`, `language`, `selected`, `origin`,
  `sources/rules/payload.py`).
- `show` prints `package:` before `ruleset:` and `language:`, and the origin after the source path
  (`rule/render.py:_origin_text`: `built-in`, `addon <name>` or `custom`).
- `--create <category> <name> --language <language>` passes the language to `custom_rules.create_rule`.
  `_selected_action` checks it first with `custom_rules.check_language`: an unknown language is a `UsageError`
  (exit `2`, `Unknown language 'mak'. Did you mean 'make'?`, hint `Languages: c, make.`), and so is `--language`
  with another action (`--language only applies to --create.`).
- `list_rulesets` (`--list-rulesets`) prints one row per set of `catalog.rulesets` (qualified name, language,
  `code_prefix`, number of rules, `selected` and `default`) with its title and summary; the name, language and
  prefix columns are as wide as their longest value or header, so they stay aligned; `--json` gives
  `schema_version` 1 and `rulesets` (`id`, `package`, `name`, `language`, `title`, `summary`, `code_prefix`,
  `default`, `selected`, `rules`, `silent`, `standard`).
- `RuleActions` parses the flags and prints; the work is done by `sources/configs/rule_settings.py` (settings),
  `sources/configs/custom_rules.py` (rule files), `sources/rules/catalog.py:matches_keyword` (`--search`) and
  `sources/rules/payload.py` (JSON), shared with `jccs ui` (`devs/docs/sources/configs.md` §5.1, §5.2).

| Action                     | Writes                                                                                                                 |
|----------------------------|------------------------------------------------------------------------------------------------------------------------|
| `list`, `search`, `show`   | Nothing; text from `rule/render.py`, JSON from `sources/rules/payload.py`                                              |
| `list_rulesets`            | Nothing; text or JSON of the rulesets                                                                                  |
| `create`                   | A custom rule skeleton (`custom_rules.create_rule`), of the `--language` given                                         |
| `set`, `enable`, `disable` | `.JCCS/jccs.ini` through `_edit_config` (`sources/configs/editor.py:edit_config_file`)                                 |
| `delete`                   | Removes a custom rule file (`custom_rules.delete_rule`) and its settings (`rule_settings.reset_rule`); when that file  |
|                            | is the invalid one that stops the catalog, `_broken_rule_file` finds it and only the file is removed                  |
| `reset`                    | Re-renders a custom rule skeleton in the rule's language (`custom_rules.reset_rule_file`); removes the rule's sections |
| `duplicate`, `import_rule` | A new custom rule file `project:<category>/<name>` (fixtures copied by `custom_rules.install_rule`)                    |
| `export`                   | A rule file at the given path, with its current values (`custom_rules.export_rule`)                                    |

Built-in rule files are never modified: `delete` on one raises `UsageError` with the hint to use `--disable`.
`_catalog` passes `Workspace.addons` to `RuleCatalog.load`, so `list`, `show`, `search` and `list_rulesets` include
the rulesets of the enabled addons. `--validate <path>` loads no addon.

`duplicate` copies a rule of any set under the same `<category>/<name>`, code `<custom_prefix><code>` (`PRJ-C-F4`),
the original code as alias (SET-14); it refuses a custom rule. Unknown rules raise `UnknownRuleError` with
suggestions.

## 6. info

`info/handler.py:run_info` picks at most one query flag (`QUERY_FLAGS`) and one output mode (human, `--json`,
`--plain`). The data comes from `sources/setup/info.py` (`devs/docs/sources/setup.md` §6.7), shared with the System
tab of `jccs ui`; the handler keeps the human rendering (`render_human`, `_Painter`) and the exit codes:

- `info_value` computes one key; `info_summary` computes all of them and replaces project-dependent keys by `null`
  when the project config or a custom rule is invalid.
- `--schema` prints `REPORT_SCHEMA_FILE`; `--check-env` runs `environment_checks` and exits `4` on a `fail` status.
  `environment_checks` gets the Python, dependency and built-in rule results from `sources/setup/environment.py`
  (`python_status`, `dependency_status`, `builtin_rules_status`), shared with `doctor` (section 14); it adds the git
  and project configuration lines itself.
- `--plain` writes `sources/setup/info.py:render_plain`.
- `--rules-count`: `sources/setup/info.py:rules_count` adds `by_ruleset` (rules per qualified set, custom rules under
  `project`), `by_package` and `by_language`; `render_human` prints one `ruleset <set>: <n>`, `package <name>: <n>`
  and `language <name>: <n>` line per entry, and `--plain` flattens them to `rules_count.by_ruleset.<set>=<n>`,
  `rules_count.by_package.<name>=<n>` and `rules_count.by_language.<name>=<n>`.
- `report_schema_versions` is `REPORT_SCHEMA_VERSIONS` (`[4]` since 3.8.0, plan 32).
- `--cache-key` (plan 32, TEAM-04): `info_value("cache_key")` is `sources/setup/info.py:cache_key`
  (`devs/docs/sources/setup.md`); `render_human` prints the key alone on its line, `--json` gives
  `{"schema_version": 3, "cache_key": "<key>"}` (`INFO_SCHEMA_VERSION` `3`). The flag is in `QUERY_FLAGS` and in the
  first group of `INFO_EXCLUSIVE_GROUPS`, so it excludes every other query flag.
- `--addons` (plan 18 §11.5): `info_value("addons")` is `sources/setup/info.py:addon_rows`; `_addons_text` aligns
  `name version state api` per row, or prints `No addon installed.`; `--plain` gives `addons.<name>.<field>=`.
  The summary gains an `Addons:` row (`_addons_line`) and `--json` an `addons` key only when a row exists.
  `--check-env` adds the `addon.<name>` lines; `FAILING_STATUSES` (`fail`, `invalid`, `missing`) give exit `4`.
  The global `--no-addons` is passed down as `no_addons` (every row `disabled`, no manifest imported).
- Build information comes from `sources/utils/build_info.py:collect_build_info`; paths from
  `sources/configs/project.py:project_paths`.
- The styling library is imported only for coloured human output (`_Painter`); the engine is never imported.

## 7. test

`test/handler.py:run_test`:

1. `_cases` builds the test list: the self-test (`sources/selftest/cases.py:selftest_cases`, IDs `selftest/...`)
   and, unless the filter targets only the self-test, the JarTest suite (`test/runner.py:jartest_cases`, IDs
   `jartest/...`). An unavailable JarTest suite is a notice, or exit `4` when `--filter` targets it.
2. `test/runner.py:matches` applies `--filter` (glob, or group prefix); no match is exit `2`.
3. `--list` prints IDs (`test/render.py:render_list`); otherwise `order_cases` applies `--seed` and `run_cases` runs
   each test with captured output and the `--timeout` budget (`_time_budget`, `SIGALRM`), from the installation root.
4. Progress: `run_cases(on_result=...)` calls back after each test, and `test/render.py:result_line` prints
   `[<i>/<N>] <STATUS> <id>  (<ms> ms)` at once: on stdout for a text report on stdout (the final report then
   leaves these lines out, `render_text(with_lines=False)`), else on stderr only when stderr is a terminal, so a
   JSON or JUnit stdout and CI logs stay clean.
5. The report goes to stdout or `--output` in text, JSON or JUnit (`test/render.py`); a text report file numbers its
   lines the same way. Exit `0` when every test passed, `84` otherwise.

`test/runner.py:TestCase.execute` returns `(status, message)`: `plain_call` wraps self-test functions,
`jartest_call` runs a JarTest test in a fresh `Benchmark`. See `devs/docs/tests.md` §6 for the ID mapping.

Steps 2 to 5 are `run_test_cases(cases, options, services, no_color=, unavailable=, list_command=, allow_empty=)`, and
`test_options(flags, report_format=)` reads `--filter`, `--format`, `--output`, `--seed`, `--timeout`, `--list` into a
`TestOptions` (refusing `--list` as JUnit and an unsupported `--timeout`): `jccs addons --test` reuses both (§18).
`jccs test` never loads an addon.

## 8. update

`update/handler.py:run_update` builds an `UpdateContext` (`_context`): services, HTTP fetcher, command runner,
build information, install target (`sources/integrations/update/installers.py:detect_install`), running version and
the per-user state (`sources/integrations/update/state.py`). Fetcher, runner, build and target are parameters, so
tests inject fakes.

| Flags           | Flow                                                                                                    |
|-----------------|---------------------------------------------------------------------------------------------------------|
| `--rollback`    | `_rollback`: `installers.restore`, then the two installs swap in the state                              |
| `--notes`       | `releases.release_notes` of the latest or `--pin` release                                               |
| `--check`       | Compare the latest release of the channel with the running version; exit `10` when newer and not pinned |
| none, `--pin X` | Choose the target (latest, or X), confirm (`_confirm`), `installers.install`, save the state            |

- `--channel` and the pin are saved only when an update or pin action runs; `--notes` is read-only. Since 3.8.0,
  `--check` records the latest release of the remembered channel with
  `sources/integrations/update/notice.py:remember_latest` (`last_check`, `latest`, `checked_version`, notice file);
  a `--channel` other than the remembered one records nothing. A successful update, pin or rollback calls
  `remember_latest(env, None)`, which removes the notice file (plan 35).
- Without `--yes`, `_confirm` prompts on stderr; without a terminal it raises `UsageError` (exit `2`).
- Network, git, installer and permission problems raise `ProjectEnvironmentError` (exit `4`).
- `_emit` writes the text result, or the JSON object of `_payload` with `--json`.
- Addons (plan 18 §11.8): `UpdateContext.addons` comes from `sources/integrations/update/addons.py:installed_addons`
  (a parameter, so tests inject them). Before the confirmation, `_warn_conflicts` warns on stderr about each addon
  whose `Requires-Dist` refuses the target (also for `--rollback`); `install` and `restore` get the addons and return
  the failed `pipx inject` commands; `_addons_kept` warns with each command, adds the line `Addons injected again: ...`
  (`reinstalled`, `kept in the environment`) to the text result and `addons` to the JSON result. Without addon, the
  output is unchanged.

## 9. prompt

`prompt/handler.py:run_prompt` prints the shell integration of the status file (plan 14 §5.11). It never writes a
file and never loads the engine.

| Flags             | Output                                                                                                      |
|-------------------|-------------------------------------------------------------------------------------------------------------|
| `--shell <shell>` | `sources/integrations/shell/snippets.py:render_snippet` for `bash`, `zsh`, `fish` or `p10k` (`PromptShell`) |
| `--status`        | `sources/integrations/shell/status.py:read_segment` from `Services.cwd`, or nothing outside a project       |
| neither           | `UsageError` (exit `2`) with the hint `jccs prompt --shell zsh`                                             |

- `--shell` and `--status` are an exclusive group (`sources/constants.py:PROMPT_EXCLUSIVE_GROUPS`); the parser
  refuses both together (exit `2`).
- `--symbols <ascii|unicode|nerd>` (`PromptSymbols`, default `unicode`) selects the texts of both outputs.
- Exit `0` in every other case, also when `--status` finds no status file.
- Spec: `sources/constants.py:PROMPT_FLAGS`, `PROMPT_COMMAND`; registry entry `"prompt"` in `registry.py:COMMANDS`.

See `devs/docs/sources/integrations.md` §6 for the segment and the snippets.

## 10. history

`history/handler.py:run_history` reads the history store of the global directory (`devs/docs/sources/insights.md` §5).
It never analyses, never reads the global config, and never creates `.JCCS/`, the global directory or the store.

1. `sources/insights/store.py:global_directory` from `Services.env` (a relative `JCCS_GLOBAL_DIR` raises
   `HistoryStoreError`, exit `4`). No global directory (no `JCCS_GLOBAL_DIR`, no `HOME`) raises `HistoryStoreError`
   `No history: <NO_GLOBAL_DIRECTORY>.` with `NO_GLOBAL_DIRECTORY_HINT` (exit `4`).
2. `_project_root`: the project root of `-r/--root` (`find_project_root`), or the resolved path itself when it is
   not a directory, so a removed project can still be forgotten. The project id is `project_id(root)`.
3. `--forget`: `_forget` (below) and return.
4. `--since <when>`: `sources/insights/history_view.py:parse_since` gives a UTC lower bound; `YYYY-MM-DD` is local
   midnight, `Nm`, `Nh`, `Nd`, `Nw` (`DURATION_PATTERN`) count back from now; anything else raises `UsageError`
   (exit `2`).
5. `HistoryStore.open_reader` (`history_view.py:load_runs` for the runs); no store reads as no run.
6. `--projects`: `HistoryStore.projects(limit)`, rendered by `render_projects` (path, `(missing)` when the root is
   gone, last run, `PASSED` or `FAILED` of the newest full run, score, run count) or `_projects_payload` with
   `--json`.
7. Otherwise `load_runs` (`HistoryStore.runs(id, all_scopes, since, limit)`), newest first; full runs only unless
   `--all-scopes`. `--json` prints the object of section 10.2; no run prints `no history yet` (`NO_HISTORY`);
   `--graph` prints `render_graph`; else `render_runs`.
8. Text only: when `sources/insights/store.py:legacy_history_file` finds the 2.x `history.sqlite` and the project has
   no run in the 3.0.0 store (any scope, any date), `HISTORY_RESTART_NOTE` comes first:
   `History starts again with JCCS 3.0.0 (rule IDs changed); 2.x runs are kept in <file>.` `--projects` prints it
   when the 3.0.0 store lists no project (plan 22 §9, SET-12).

### 10.1 Flags

Spec: `sources/constants.py:HISTORY_FLAGS`, `HISTORY_COMMAND`; registry entry `"history"` in `registry.py:COMMANDS`.

| Flag             | Effect                                                                                                  |
|------------------|---------------------------------------------------------------------------------------------------------|
| `-r`, `--root`   | Project whose history is shown (default `.`)                                                            |
| `--limit <n>`    | Rows or projects, `0` for all; default `20` (`DEFAULT_HISTORY_ROWS`), the terminal width with `--graph` |
| `--since <when>` | Runs started at or after a date or a duration (`parse_since`)                                           |
| `--all-scopes`   | Partial runs too                                                                                        |
| `--graph`        | Chart instead of the table; takes no value                                                              |
| `--metric <m>`   | `HistoryMetric`: `counted` (default), `score` or `severity`; series drawn by `--graph`                  |
| `--projects`     | Registry of every recorded project                                                                      |
| `--forget`       | Removes the runs of the project                                                                         |
| `--all`          | With `--forget`: every project                                                                          |
| `-y`, `--yes`    | With `--forget`: no confirmation                                                                        |
| `--json`         | JSON output of the runs, the projects or the forgotten projects                                         |

Relations checked by the parser (exit `2`): `--graph` conflicts with `--json`; `--projects` with `--graph`,
`--since` and `--all-scopes`; `--forget` with `--graph`, `--projects`, `--limit`, `--since` and `--all-scopes`;
`--all` and `--yes` require `--forget`; `--metric` requires `--graph`. Checked by `_forget` (exit `2`): `--all` with
`-r`, and no `-y` while stdin or stdout is not a terminal.

### 10.2 Outputs

- `render_runs`: a title line (`jccs history  <root>  (full runs, newest first)` or `all runs`), then a table of
  date (local time), version, scope, files, the four severities, counted, `Supp.` (the suppressed findings of the run,
  history store schema 4), score and grade, delta and the commit
  shortened to 7 characters (`SHORT_COMMIT_LENGTH`). The delta (`history_view.py:deltas`) is the counted findings
  minus those of the next older listed run, `-` for the oldest and when the two runs are not `comparable` (other
  rulesets, `devs/docs/sources/insights.md` §6.7). When the listed runs hold more than one set of rulesets, a blank
  line and `RULESETS_NOTE` follow the table: `Runs are compared only with the same rulesets (Delta -): <sets>.`, the
  distinct `rulesets_text` values newest first, joined by `; `.
- `render_graph(runs, metric, width, ascii_only, all_scopes)`: one column per run, oldest left, the newest runs that
  fit in the width (minus the 7-character labels of `severity`). `counted` and `score` draw one row with a header
  `<metric>  <n> full runs  max <x>  min <y>  last <z>`; `severity` draws one row per severity on one shared scale.
  Levels are `CHART_LEVELS` (eight block characters), or `ASCII_CHART_LEVELS` when the encoding of stdout is not
  UTF-8; equal values use `FLAT_LEVEL`. A last line shows the first and last dates when they fit. The handler passes
  only the runs `comparable` with the newest listed run; when it leaves some out, `GRAPH_RULESETS_NOTE` follows:
  `<n> run(s) with other rulesets left out; the chart shows the runs with <sets>.`
- The width is `COLUMNS` when it is a positive integer, else the terminal size, else `80`
  (`sources/outputs/terminal/layout.py:terminal_width`, `sources/constants.py:DEFAULT_TERMINAL_WIDTH`); the ASCII
  fallback is `layout.py:ascii_only`. The run and project tables use `layout.py:text_table`.
- `--json`: `history_view.py:history_payload`: `schema_version` (`HISTORY_SCHEMA_VERSION`, `2`), `project` (`id`,
  `root`), `scopes`, and `runs`, each from `run_payload` (every `RunRecord` column, `rulesets` decoded as an object by
  `RunRecord.ruleset_map`, `delta` (`null` across other rulesets), and `git` as `branch` and `commit`).
  `--projects --json` prints `projects`; `--forget --json` prints `forgotten` (`id`, `root`, `runs`,
  `history_view.py:forget_result`).

### 10.3 Forget

`_forget` calls `sources/insights/store.py:forget_projects` (`devs/docs/sources/insights.md` §5.3) with a `confirm`
callback; no store, or no matching project, prints `nothing to forget` (or an empty `forgotten` list) and exits `0`.
Without `-y` the callback asks `Forget <n> runs of <root>? [y/N]` (or `Forget <n> projects (<m> runs)? [y/N]` with
`--all`) on stdout and reads one line of stdin; `y` or `yes` (`CONFIRMATIONS`, any case) confirms, anything else
prints `nothing forgotten`. Then `forget_projects` removes the project (or every project) and the snapshots of the
forgotten projects (every snapshot with `--all`), and `forget_result` gives `forgot <n> runs of <root>` or
`forgot <n> projects (<m> runs)`.

Exit codes: `0`, also with no history; `2` for usage errors; `4` for `HistoryStoreError` (unreadable, corrupt or newer
store, relative `JCCS_GLOBAL_DIR`); `130` when interrupted.

## 11. explain

`explain/handler.py:run_explain` explains a rule or an internal code, or lists every code (plan 15). It never runs
the engine, never writes a file, never creates `.JCCS/` and never reads the global directory.

1. Operand checks (exit `2`): `--list` with a code, no code without `--list`, more than one code
   (`CommandSpec.operands` has no count). `--examples`, `--no-examples` and `--list` conflict in their `FlagSpec`
   (`sources/constants.py:EXPLAIN_FLAGS`), so the parser refuses them together.
2. `_context` finds the root (`find_project_root(<cwd>/<-r>)`) and the `-c` file, then calls
   `sources/explain/build.py:explain_context`, which builds an `ExplainContext` (`catalog`, `view`, `project`):
   - built-in catalog (`RuleCatalog.load`);
   - `-c`: `resolve_config_argument` (in `_context`); a path that names no configuration is a `UsageError` (exit `2`,
     E8);
   - no `-c` and no `<root>/.JCCS/` directory: built-in values, `view` and `project` are `None`;
   - else `load_project_config_file` or `load_project_config`, the custom rules directory loaded into the catalog,
     and `sources/explain/build.py:project_view` (the plan of `check`, without `--only` and without file discovery);
   - a `JccsError` while loading the config, or a `ConfigError` from the custom rules or the plan, prints
     `jccs: warning: <first line of the message>; showing built-in values.` on stderr (`_warn`) and falls back to the
     built-in catalog with `project.valid = false` (E9); `_warn` is the `warn` callback of `explain_context`. The exit
     code stays `0`.
3. `--list`: `sources/explain/render.py:list_entries` (the rules of every set, grouped by language and set, the
   selected set marked, plus the titles of `INTERNAL_CODES`) and `render_list` (tab-separated text, or JSON with
   `--json`, whose entries carry `language`, `ruleset`, `ruleset_title` and `selected`).
4. Otherwise `sources/explain/resolve.py:resolve_identifier` (unknown identifiers raise `UsageError`, exit `2`),
   `sources/explain/build.py:build_explanations` with the `ExampleMode` of `--examples` (`ALL`), `--no-examples`
   (`NONE`) or neither (`FIRST`), then `render_json` with `--json`, else `render_text` with a `Style` from
   `Services.color_enabled` (`--no-color`, `NO_COLOR`) and the width of `_columns` (`COLUMNS`, else the terminal size,
   else `EXPLAIN_WRAP_WIDTH`).

Spec: `sources/constants.py:EXPLAIN_FLAGS`, `EXPLAIN_COMMAND` (operand metavar `code`); registry entry `"explain"` in
`registry.py:COMMANDS`. The resolution, the model and the renderers are documented in `devs/docs/sources/explain.md`.

| Flag             | Effect                                                                    |
|------------------|---------------------------------------------------------------------------|
| `<code>`         | Code, qualified rule ID, alias, check selector, custom code, `jccs/` code |
| `--ruleset`      | Ruleset of a language for the values shown and for `--list` (repeatable)  |
| `--list`         | Every code with its title (step 3)                                        |
| `--json`         | JSON output of the explanation or of the list                             |
| `--examples`     | Every example, untruncated                                                |
| `--no-examples`  | No example                                                                |
| `-c`, `--config` | Configuration file or directory whose values are shown                    |
| `-r`, `--root`   | Start directory of the project discovery (default `.`)                    |

Exit codes: `0` (also with a configuration warning), `2` for usage errors and unknown codes, `1` for an internal
error, `130` when interrupted.

## 12. stats

`stats/handler.py:run_stats` prints the statistics of the last full `check` of the project (plan 13 §6 and §8). It
never analyses files: it reads the snapshot that `check` writes (section 4.1 step 11). It writes nothing (no
`.JCCS/`, no status, no history row, no snapshot, no global directory) and never fails on findings.

1. The root is `find_project_root(<cwd>/<-r>)` when the start is a directory, else the resolved start.
2. `sources/insights/store.py:global_directory`; `None` (no `JCCS_GLOBAL_DIR`, no `HOME`) raises `HistoryStoreError`
   (exit `4`) with the hint `Set JCCS_GLOBAL_DIR to an absolute path.`; a relative `JCCS_GLOBAL_DIR` raises it too.
3. `sources/insights/snapshot.py:read_snapshot` with `project_id(root)`. No snapshot raises `HistoryStoreError`
   `No recorded check for '<root>'.` with `NO_SNAPSHOT_HINT`; an unreadable or newer snapshot raises it from
   `read_snapshot` (exit `4`).
4. `sources/insights/stats.py:build_stats` with the `--by` sections (without `--by`,
   `sources/insights/stats.py:default_sections`: every `StatsSection`, `RULESET` only when the snapshot holds more
   than one set, `LANGUAGE` only for a run with addons and more than one language), `--top`,
   `--min-severity`, `--fail-on` (`None` when not given: the threshold of the recorded run) and `failing_only`, true
   unless `--all-rows` or `--json` is given (`devs/docs/sources/insights.md` §7).
5. `--json`: `render_stats_json` (`sources/insights/stats.py:stats_payload`) with `Snapshot.project_id`; else
   `render_stats` with a `Style` from `Services.color_enabled` (`--no-color`, `NO_COLOR`), `--graph`,
   `layout.py:terminal_width` and `layout.py:ascii_only(stdout)`. Exit `0`.

### 12.1 Flags

Spec: `sources/constants.py:STATS_FLAGS`, `STATS_COMMAND` (no operands); registry entry `"stats"` in
`registry.py:COMMANDS`.

| Flag                 | Effect                                                                                   |
|----------------------|------------------------------------------------------------------------------------------|
| `-r`, `--root`       | Project whose last recorded check is shown (default `.`)                                 |
| `--by <section>`     | `StatsSection`, repeatable, `ruleset` and `language` since 3.0.0; totals always shown    |
| `--top <n>`          | Rows per section, `positive_int`, default `10` (`DEFAULT_STATS_TOP`); Severities not cut |
| `--all-rows`         | Keep the rows without failing findings in the text (`failing_only=False`); JSON always   |
| `--graph`            | Bars instead of tables                                                                   |
| `--json`             | JSON output                                                                              |
| `--fail-on <level>`  | Lowest severity of a counted (failing) finding (default: the one of the recorded check)  |
| `--min-severity <l>` | Lowest severity entering the section tables, default `info` (failing findings included)  |

Relations checked by the parser (exit `2`): `--graph` conflicts with `--json`; `--top` below `1` and an unknown
`--by` value are refused by their converters; a path operand and the analysis flags of `check` (`-c`, `-e`,
`--include`, `-R`, `--cache`, `--no-cache`) are unknown to `stats`.

### 12.2 Outputs

- `render_stats`: the title `jccs stats  <root>  (<run label>)`, where `sources/insights/snapshot.py:describe_run`
  gives `last check <local time>, jccs <version>` (`started_at` read with `STORE_TIME_FORMAT`, shown in local time with
  `LOCAL_TIME_FORMAT`; the raw value or `unknown time` when it does not parse). Then `_header`: the Totals block, one
  `_labelled` line each (label, value, dim explanation): `files`, `lines of code` (`non-blank lines`), `diagnostics`
  (the four severities in their colours), `failing` (`ProjectStats.counted`, `at or above <fail_on>: these make jccs
  check fail`), `to review` (`heuristic or manual checks: never fail, read them by hand`) and `score`
  (`<score>/100 (<grade>)` from `ProjectStats.run`, only when the run holds both), and `suppressed` when the run holds
  suppressed findings (the rule table then gains a `suppressed` column; `stats --json` always carries both). Then the
  `Density` line (`failing findings per 1000 lines of code (lower is better)`) and the `Fixable` line
  (`<n> of <diagnostics> diagnostics have a safe fix`, with `; jccs check --fix applies them` when `n > 0`).
- Then one block per section titled by `STATS_SECTION_TITLES` (`Rulesets` for `RULESET`, between `Categories` and
  `Directories`). A section without rows prints `none`. `_left_out` ends a
  section with `... <n> more (--top)` (`SectionStats.dropped`) and
  `... <n> <noun> without failing findings (--all-rows)` (`SectionStats.clean`, singular or plural noun from
  `STATS_SECTION_NOUNS`).
- Tables (`_table`) use `layout.py:text_table` with the columns `failing` and `all`. `_row_name` gives the rule code and
  `StatsRow.title` for rules (the rule ID when the title is empty), `(root)` (`STATS_ROOT_LABEL`) for the
  `STATS_ROOT_DIRECTORY` row of the directories section, the name elsewhere. The files and directories sections
  (`STATS_DENSITY_SECTIONS`) add a `per kLOC` column (`_density_text`: two decimals, `n/a` without lines). A Severities
  row below the threshold ends with `below <fail_on>: never fails` (`_severity_note`).
- `--graph` (`_bars`): one dim legend line before the sections,
  `Bars: █ failing  ░ not failing, scaled on the largest row of each section`. One bar per row, the counted part in
  `STATS_BAR_CHARS[0]` (`█`) then the rest of the total in `STATS_BAR_CHARS[1]` (`░`), scaled on the largest total
  of the section. The bar width is `min(STATS_BAR_WIDTH, width - indent - label - numbers - 4)`, at least `10`. A
  non-zero count never rounds to an empty part. Each bar ends with `<counted> of <total>`, `<density> per kLOC` for
  the density sections, and the severity note for Severities rows. The counted part of a severity row takes the
  colour of its severity. `ASCII_STATS_BAR_CHARS` (`#`, `.`) replace the blocks when stdout is not UTF-8.
- `_next_steps` ends the text, with or without `--graph`: the `Next` block, one command per line with a dim
  explanation: `jccs explain <ProjectStats.top_rule>` and `jccs check <ProjectStats.top_file>` when a finding counts,
  `jccs check --fix` when `fixable > 0`, then `jccs history --graph`.
- `--json` (`sources/insights/stats.py:stats_payload`, `devs/docs/sources/insights.md` §7.3): `schema_version`
  (`STATS_SCHEMA_VERSION`, `2`), `project` (`id`, `root`), `source` (`last`), `run` (the `run` object of the snapshot),
  `fail_on` (effective threshold), `totals`, `density`, `fixable` (`count`, `share` rounded to 4 decimals), `sections`
  (selected sections only; qualified `rule_id` and `title` for rules, `density` for files and directories, only
  `name`, `counted` and `total` for rulesets; the root directory stays `.`) and `truncated`. `run` holds `rulesets`.
  It keeps every row (`failing_only=False`) and its keys keep the `counted` and `total` names.

Exit codes: `0` shown, `2` for usage errors, `4` without a global directory, without a recorded full check of the
project, or for an unreadable snapshot, `1` for an internal error, `130` when interrupted. Never `3` (no
configuration is loaded) nor `84`.

## 13. score

`score/handler.py:run_score` prints the score of the last full `check` of the project (plan 13 §7). Like `stats`, it
never analyses files: it reads the snapshot that `check` writes (section 4.1 step 11). It writes only the `--badge`
file (no `.JCCS/`, no status, no history row, no snapshot, no global directory).

1. `--fail-under` above `MAXIMUM_SCORE` raises `UsageError` (exit `2`); its converter `non_negative_int` already
   refuses negative and non-integer values.
2. The root, the global directory and the snapshot are read as in `stats` (section 12, steps 1 to 3), with the
   messages `score reads the recorded checks, and neither HOME nor JCCS_GLOBAL_DIR is set.` and
   `No recorded check for '<root>'.` with `NO_SNAPSHOT_HINT` (exit `4`).
3. Without `--strict`, `fail_on` and strict heuristics are those of the recorded run (`run["fail_on"]`,
   `run["strict"]`), so `snapshot_counts` uses the recorded `counted` flags and the score equals the recorded one.
   With `--strict`, `fail_on = info` and strict heuristics: the counts are recomputed
   (`devs/docs/sources/insights.md` §6.5). `compute_score` gets those counts and the sum of `Snapshot.files`. Both
   are done by `sources/insights/snapshot.py:snapshot_score(snapshot, strict)`.
4. `sources/insights/score.py:trend_reference(directory, project, snapshot)` (skipped with `--strict`): the runs of the
   store (`HistoryStore.open_reader`, read-only) with the selection signature and the `rulesets` of the snapshot run,
   the scored run excluded; the newest one started before today (local date of `started_at`), else the oldest of
   today. No store, or a `HistoryStoreError`, gives `None`. Without a reference and without `--strict`,
   `sources/insights/score.py:other_rulesets` tells whether an earlier full run used other rulesets.
5. Output: `--shields` writes `shields_payload` on one line; `--json` writes `sources/insights/score.py:score_payload`
   (indent 2); else `render_score` with a `Style` from `Services.color_enabled` (`--no-color`, `NO_COLOR`).
6. `--badge`: `sources/outputs/report.py:write_atomically(<cwd>/<path>, render_badge(...))`, after the output, so an
   unwritable path raises `ProjectEnvironmentError` (exit `4`) with the score already printed. Missing parent folders
   are created.
7. Exit `84` (`ExitCode.FINDINGS`) when `--fail-under` is given and the score is below it, else `0`.

### 13.1 Flags

Spec: `sources/constants.py:SCORE_FLAGS`, `SCORE_COMMAND` (no operands); registry entry `"score"` in
`registry.py:COMMANDS`.

| Flag               | Effect                                                                            |
|--------------------|-----------------------------------------------------------------------------------|
| `-r`, `--root`     | Project whose last recorded check is scored (default `.`)                         |
| `--json`           | JSON output; conflicts with `--shields`                                           |
| `--badge <path>`   | Also write the SVG badge (`sources/insights/badge.py:render_badge`)               |
| `--shields`        | Print the shields.io endpoint object instead of the text; conflicts with `--json` |
| `--fail-under <n>` | `non_negative_int`, at most `MAXIMUM_SCORE`; exit `84` when the score is below    |
| `--strict`         | `fail_on = info`, strict heuristics: review items count and weigh `0.5`           |

Relations checked by the parser (exit `2`): `--json` conflicts with `--shields`. A path operand, `--last` and the
selection flags of `check` (`-c`, `-e`, `--include`, `-R`, `--cache`, `--no-cache`) are unknown to `score`.

### 13.2 Outputs

- `render_score`: the title `jccs score  <root>  (<describe_run>)`, a blank line, then one row per line: a bold label
  padded to `SCORE_LABEL_WIDTH`, the value padded to the widest value, and a dim note. Rows: `Score`
  (`<value>/100 (<grade>)`, bold, note on the grade thresholds), `Density` (`weighted / kLOC` with one decimal, note
  on the weights, `review 0.5` added with `--strict`), `Counted` (`fatal major minor`, `review` added with
  `--strict`; note `failing findings (fail on <fail_on>)` or the strict note), `Lines`, and `Trend`
  (`+N since <local date>`, note `score then: <reference score>`) when `trend_reference` found a run, or `-` with
  `OTHER_RULESETS_NOTE` (`not compared: the earlier runs used other rulesets`) when `other_rulesets` is true.
- `score_payload` (`--json`): `schema_version` (`SCORE_SCHEMA_VERSION`, `2`), `project` (`id`, `root`), `source`
  (`last`), `run` (the snapshot run), `score`, `grade`, `weighted` (float), `lines`, `density` (rounded to 3
  decimals), `strict`, `counts` (`fatal`, `major`, `minor`, `review`), `trend` (`delta`, `reference_run`, `since`)
  or `null` (also when the earlier runs used other rulesets), `fail_under`, `passed`.
- `shields_payload` (`--shields`): `schemaVersion` `1`, `label` `BADGE_LABEL`, `message` `<score> <grade>`, `color`
  the shields name of the grade (`sources/constants.py:GRADE_COLOURS`).

Exit codes: `0`, `84` when `--fail-under` is not met, `2` for usage errors, `4` without a global directory, without a
recorded full check of the project, for an unreadable snapshot or an unwritable badge, `1` for an internal error,
`130` when interrupted. Never `3` (no configuration is loaded).

## 14. doctor

`doctor/handler.py:run_doctor` checks the installation, the shell files, the project, the global directory and git
(plan 16 §4). The checks live in `sources/setup/doctor.py` (`devs/docs/sources/setup.md`); the handler builds their
context, runs them, applies `--fix` and renders the results. Without `--fix` it writes nothing.

1. `_context` calls `doctor_context(services, start, root_given, offline)`, shared with the System tab of `jccs ui`
   (UIJ-07): `-r` (default `.`) relative to `Services.cwd`; a path that is not a directory raises `UsageError`
   (exit `2`). `find_project_root` from there; the project is kept when `-r` is called or the root holds `.JCCS/` or
   `.git`, else `DoctorContext.root` is `None`. `global_directory(Services.env)` gives the global directory; a
   `JccsError` (no `HOME`, relative `JCCS_GLOBAL_DIR`) gives `None`. `git_work_tree` is `.git` existing at the root.
2. Groups: the `--only` values, or every `DoctorGroup`, in enum order. `run_checks(context, groups)`.
3. `--fix`: `_repair` (below). When it applied at least one repair, `run_checks` runs again and its results replace
   the first ones.
4. Output: `render_json` with `--json`, else `render_text` with a `Style` from `Services.color_enabled`.
5. Exit `4` (`ExitCode.ENVIRONMENT`) when a result is `DoctorStatus.ERROR`, else `0`.

`_repair` takes the `fixable` results (level `auto`) and the results of level `confirm` (plan 29 §5, DOCTOR-04).
With `--no-install`, each `confirm` one is written `not offered (--no-install): <action>` and dropped. None left:
`Nothing to repair.` on stderr. Otherwise it writes `repair: <action>` per `auto` result on stderr; without `-y`, a
stdin that is not a terminal raises `UsageError` (`--fix needs a terminal to confirm.`, hint
`Add -y to repair without a question.`, exit `2`), else it asks `Apply N repairs? [y/N]` on stderr and an answer
outside `CONFIRMATIONS` prints `Nothing repaired.`. Then each `confirm` result: without a terminal, `needs a terminal:
<action> (run jccs doctor --fix in a terminal to be asked)`; on a terminal, the question `<Action>? [y/N]` (never
answered by `-y`), applied on a `y`, else `skipped: <action>`. It returns None (first results kept) only when the
first question was declined and nothing ran. `apply_repairs(todo, services)` runs each `Repair.apply` in order; an
`OSError` or `JccsError` is recorded as `failed`, printed as `repair failed: <action>: <reason>`, and the next
repair runs.
`write_repair_log(context, repairs)` then writes
`<global directory>/logs/doctor-<UTC UTC_STAMP_FORMAT>.log` under `private_creation`, one line
`<result>  <id>  <action>  <message>` per repair and returns its path; an `OSError`, no global directory or no repair
means no log (`None`). `apply_repairs` and `write_repair_log` are also called by `sources/ui/backend/system.py`.

### 14.1 Flags

Spec: `sources/constants.py:DOCTOR_FLAGS`, `DOCTOR_COMMAND` (no operands); registry entry `"doctor"` in
`registry.py:COMMANDS`.

| Flag             | Effect                                                                                   |
|------------------|------------------------------------------------------------------------------------------|
| `-r`, `--root`   | Start of the project discovery; when called, the project checks run even without `.JCCS` |
| `--only <group>` | `DoctorGroup` value, `RepeatPolicy.ACCUMULATE`: the groups add up (`addons` since 3.0.0) |
| `--offline`      | `DoctorContext.offline`: `install.update` is `skipped`                                   |
| `--json`         | JSON output (`render_json`)                                                              |
| `--fix`          | Apply the `auto` repairs, ask about each `confirm` one, then check again                 |
| `-y`, `--yes`    | No confirmation of the `auto` repairs; `requires=("fix",)`                               |
| `--no-install`   | Offer no `confirm` repair (3.6.0); `requires=("fix",)`                                   |

Relations checked by the parser (exit `2`): `-y` and `--no-install` require `--fix`; an unknown `--only` value is
refused by the `DoctorGroup` converter.

### 14.2 Outputs

- `render_text`: the title `jccs doctor  JCCS <version>  <root or (not inside a project)>`, a blank line, then a
  bold group name before the first result of each group, and one row per result: `TEXT_INDENT`, the status word
  padded to `DOCTOR_STATUS_WIDTH` and styled by `STATUS_STYLES`, the check name without its group padded to
  `NAME_WIDTH`, the message. A `warning` or `error` with a hint adds a dim `fix: <hint>` row at `HINT_INDENT`, ending
  with `   (jccs doctor --fix)` when the result is fixable, `   (jccs doctor --fix, asks first)` when its level is
  `confirm`. Last, a blank line and `Summary: N ok, N warning, N error, N skipped.`, followed by
  `N problem(s) can be repaired with jccs doctor --fix.` when some are, and
  `N more after a question each (jccs doctor --fix, in a terminal).` when some are `confirm`.
- `render_json`: `schema_version` (`DOCTOR_SCHEMA_VERSION`, `3`), `jccs_version`, `root` (or `null`), `offline`,
  `groups`, `checks` (`id`, `group`, `status`, `message`, `hint` or `null`, `fixable`, `level`, `details`; the
  copies of `DOCTOR_ID_ALIASES` add `deprecated`), `summary` (`ok`, `warning`, `error`, `skipped`, `fixable`,
  `confirm`), `repairs` (`id`, `action`, `result` `done` or `failed`, `message`). With `--fix`, `checks` and
  `summary` are those of the second run.

Exit codes: `0`, `4` when a result is an `error` (after the repairs with `--fix`), `2` for usage errors, `1` for an
internal error, `130` when interrupted. Never `3`: an invalid configuration is the `project.config` or
`global.config` result.

## 15. init

`init/handler.py:run_init` sets up a project (plan 16 §3): `.JCCS/` with a configuration rendered from a preset, the
root `.gitignore`, a git hook or a pre-commit entry, the completion script, the prompt instructions and, since 3.8.0,
the update notice block of the shell start-up files (plan 35, NOTICE-04). The planning
lives in `sources/setup/project_init.py` (`devs/docs/sources/setup.md` §6.6), shared with the Project tab of
`jccs ui`; the file operations in `sources/setup/` (`actions.py`, `hooks.py`, `precommit.py`, `gitignore.py`,
`shells.py`, `wizard.py`; `devs/docs/sources/setup.md` §6), the preset format in `sources/configs/preset.py`
(`devs/docs/sources/configs.md` §6.8). The handler keeps `run_init`, the wizard questions (`_choose`) and the output.
Unless named otherwise, the functions below are in `project_init.py`.

```text
run_init
  addon_presets(services) (sources/setup/addons.py; none with --no-addons)
  --list-presets -> available_presets -> render_presets -> stdout                       exit 0
  --install-update-notice | --remove-update-notice without PROJECT_FLAGS -> _update_notice  exit 0
  root (-r, resolved, no upward search) -> config_state (absent | untouched | edited)
  initial_preset: --preset other than none -> load_preset (UnknownPresetError exit 2, PresetError exit 3)
  refuse_edited: edited + --preset + no --force -> UsageError                           exit 2
  parent_project with .JCCS/ -> "jccs: warning: ..." on stderr
  _choose (flags, then wizard on stderr when stdin and stdout are TTYs and -y is absent)
  build_actions:
    write_config: render_config_template(rules, preset) -> validated_config (load_config_text + build_plan)
    else:         load_project_config (cache_dir of the kept file)
    plan_init -> list[Action]          every refusal raised here, nothing written yet
  --dry-run -> Action.line(False, target_width) per step                                exit 0
  apply_init -> Action.line(True, target_width) per non-print step, "Next steps:"      exit 0
  update notice (flag, or the wizard answer) -> _update_notice(header=False), after the steps or the dry run
```

`_update_notice(services, install, dry_run, header)` calls `sources/setup/update_notice.py:apply_choice` and prints
`jccs init: update notice` (or the dry-run line), then one indented line per `describe_changes` line, else
`update notice already in place` or `no update notice to remove`. An `OSError` becomes `ProjectEnvironmentError`
(`Cannot change the shell start-up files: <reason>.`, exit `4`). `PROJECT_FLAGS` (`preset`, `force`, `hooks`,
`install_completion`, `install_prompt`, `gitignore`, `no_gitignore`) decides whether the notice flags run alone.
Without a notice flag, when stdin and stdout are terminals, `-y` is absent and a global directory exists, the handler
asks `Show update notices in new terminals?` with `ask_yes_no`, default yes when `[update] notice` is unset or
`shell`; the question is asked after `_choose`, whatever other flags are given.

1. `config_state` compares `.JCCS/jccs.ini` with `render_config_template(rules)` of the built-in rules: equal
   bytes are `CONFIG_UNTOUCHED`, anything else (unreadable included) `CONFIG_EDITED` (SETUP-29).
2. `run_init` loads `--preset` (other than `NO_PRESET`) with `load_preset` before the edited-configuration refusal,
   so an unknown or invalid preset is reported first (`UnknownPresetError` exit `2`, `PresetError` exit `3`).
   Without `--preset`, it loads `DEFAULT_PRESET` (`epitech`) from the built-in folder when that file exists
   (SETUP-38); `--preset none` gives no preset. The default preset never triggers the edited-configuration refusal:
   an edited file is kept unless `--force`.
   `_choose(flags, context, state, preset)` builds `InitChoices`; `write_config` is
   `state != CONFIG_EDITED or --force` (SETUP-30). The wizard
   (`sources/setup/wizard.py:ask_choice`, `ask_yes_no`) asks only what the flags left open: the preset when
   `write_config`, `--preset` absent and `available_presets` has a valid entry (answers `none` then every valid
   preset, default the loaded default preset, so `epitech`); the hook (`git` offered only when
   `InitContext.top` is set); the completion when `login_shell` and `home_of` are known and the rc file does not
   mention `COMPLETION_LOADER`; the prompt when the shell is known. Every question comes before any write (SETUP-06).
3. `validated_config` loads the rendered text with `load_config_text` and binds it with
   `sources/engine/plan.py:build_plan` over `RuleCatalog.load` (built-in plus the custom rules directory of the
   config), so an unknown rule, selector or argument raises `PresetError` (exit `3`) before any write (SETUP-36).
4. `plan_init` returns the steps in order: `config_actions` (`.JCCS/`, `jccs.ini`, `rules/`, `.JCCS/.gitignore`
   through `ensure_project_directory`), `gitignore_action`, `git_hook_actions` or `pre_commit_actions`,
   `completion_actions`, `prompt_actions`; `print` steps are moved last. Refusals are `ProjectEnvironmentError`
   (exit `4`).
5. `target_width(actions)` gives the target column width, shared by every printed line. `apply_init` runs each
   `Action.apply` through `apply_actions`; an `OSError` becomes `ProjectEnvironmentError` (`Cannot write: ...`,
   exit `4`) and the steps already done stay.

| Step builder         | Kinds                                 | Refusal (exit `4`)                                              |
|----------------------|---------------------------------------|-----------------------------------------------------------------|
| `config_actions`     | create, keep, replace, backup, append | none                                                            |
| `gitignore_action`   | create, append, keep                  | none                                                            |
| `git_hook_actions`   | create, keep, replace, backup         | no work tree; `HOOK_FOREIGN` without `--force`                  |
| `pre_commit_actions` | create, insert, keep, print           | `PreCommitMerge.refusal` (block printed in the hint)            |
| `completion_actions` | create, keep, replace, backup, print  | no supported shell or no `HOME`; foreign file without `--force` |
| `prompt_actions`     | keep, print                           | none                                                            |

`shown` prints a path relative to the root inside it, with `~/` inside `HOME`, relative with `..` inside the work
tree, else absolute. `render_presets` writes the `--list-presets` text: the presets grouped by the ruleset they
select (`<language>=<set>: <title>`, then `Default rulesets`, then `Addon <name>`, then `Invalid`; plan 22, SET-10;
plan 18 §11.7), one row per
`PresetListing` (name, source, summary or `invalid: <error>`), a `built on:` row for a chain,
`none: the built-in defaults.` and the global folder. `sources/setup/project_init.py:group_presets` makes the groups;
the preset question of the wizard uses them too.

### 15.1 Flags

Spec: `sources/constants.py:INIT_FLAGS`, `INIT_COMMAND` (no operands); registry entry `"init"` in
`registry.py:COMMANDS`.

| Flag                      | Effect                                                                               |
|---------------------------|--------------------------------------------------------------------------------------|
| `-r`, `--root`            | Directory set up, relative to `Services.cwd`; not a directory raises `UsageError`    |
| `--preset <preset>`       | Name, `<addon>:<preset>`, path or `none`; absent: `DEFAULT_PRESET`; kind `preset`    |
| `--list-presets`          | Prints `render_presets` and exits; conflicts with every other flag of `init`         |
| `--force`                 | Replace an edited `jccs.ini`, a foreign hook or completion file, after `next_backup` |
| `--hooks <kind>`          | `HookKind`: `none`, `git`, `pre-commit`                                              |
| `--install-completion`    | `completion_actions`                                                                 |
| `--install-prompt`        | `prompt_actions`                                                                     |
| `--install-update-notice` | `apply_choice(shell=True)`; alone, only this step; conflicts with the next flag      |
| `--remove-update-notice`  | `apply_choice(shell=False)`; alone, only this step                                   |
| `--gitignore`             | Default; conflicts with `--no-gitignore`                                             |
| `--no-gitignore`          | No `gitignore_action`                                                                |
| `-y`, `--yes`             | No wizard                                                                            |
| `--dry-run`               | Print the planned steps, apply none                                                  |

Exit codes: `0`; `2` usage (bad `-r`, edited config with `--preset` and no `--force`, unknown preset, three invalid
answers); `3` invalid preset; `4` environment refusals and write errors; `1` internal error; `130` interrupted
(end of input in the wizard raises `KeyboardInterrupt`).

## 16. watch

`watch/handler.py:run_watch` checks the project, then checks it again after each change, until `q` + Enter, Ctrl-C
or SIGTERM (plan 14 §2 to §4). The loop, the poller and the runs live in `sources/watch/`
(`devs/docs/sources/watch.md`); the handler builds them.

1. `_reject` refuses a `-f` outside `WATCH_FORMATS` (`UsageError`, `-f <format> is not available with watch.`),
   `--strict` with another `--fail-on` (K8) and an empty `--on-change` (W5). Flags of `check` that watch refuses
   (`--fix`, `--ci`, `-o`, `--stdin`, `--exit-zero`...) are not in `WATCH_FLAGS`, so the parser reports them as unknown
   (exit `2`).
2. `build_session` checks `-r` with `sources/configs/project.py:require_root_directory` (a file: `UsageError`, exit
   `2`; missing: `ProjectEnvironmentError`, exit `4`), then `_configs` calls
   `load_watch_configs(start, config_file, services)`: the project config (the `-c` file, else the one of the
   project found from `start`; invalid: `ProjectConfigError`, exit `3`) and the global config (invalid: warning on
   stderr, defaults).
3. `watch_settings` passes the flags to `merge_watch_settings(project, global_config, interval=, ...)`, which merges
   each setting with `_setting`: given value, project `[watch]`, global `[watch]`, default
   (`WATCH_DEFAULT_INTERVAL`, `WATCH_DEFAULT_DEBOUNCE`, clear `True`, notify `False`, `NotifyOn.CHANGE`). `--notify-on`
   while notify is off raises `UsageError` (W4).
4. `check_text_layout` refuses `--group-by` and `--top` without a text output (W6, same as K20). A `CheckSettings` is
   built from the shared flags (`read_report_targets` for `--report`, `group_by`, `top`; no `--output`, no `--ci`, no
   history, log on), so every run has the same layout. `options_builder` returns a closure that builds `CheckOptions` at
   each run, so `--changed-only` is computed again each time, and passes `--parallel` as `CheckOptions.parallel`.
   The run log line of each run is `run <n>: <outcome reason> (workers: <n>)` (`sources/watch/session.py`).
5. Redraw mode is on when stdout is a terminal, `clear` is true and the format is text. With notifications on,
   `select_backend` picks the backend; none gives a warning and no `Notifier`.
6. `_poller` calls `build_poller(root, targets, exclude, config, services, ...)`: root or operands, `-e` plus
   `[jccs] exclude`, the config file (or `-c`), the root `.gitignore`, the global `config.ini`, the custom rules
   directory, and with `--changed-only` the files of `git_state_files`: the HEAD and index that git resolves for the
   root (linked worktrees, a root below the top of the work tree), else `.git/HEAD` and `.git/index` of the root.
   `load_watch_configs`, `merge_watch_settings`, `build_poller` and `git_state_files` are shared with the live mode of
   `jccs ui` (`sources/ui/backend/live.py`, ui/05 §4.4, UIJ-07).
7. `run_watch` installs `_stop_on_sigterm` (raises `WatchStopped`), starts the screen, counts the watched files,
   runs the session once, then calls `sources/watch/loop.py:watch_loop`. `KeyboardInterrupt` and `WatchStopped` end
   the loop; `session.stop()` always runs, and the previous SIGTERM handler is restored. The exit code is `0`.

| Code | When                                                                                                      |
|------|-----------------------------------------------------------------------------------------------------------|
| `0`  | The user quit (also `Ctrl+C` without a selection)                                                         |
| `1`  | The application crashed (crash log)                                                                       |
| `2`  | No TTY, `TERM` unset or `dumb`, bad or extra `PATH`, `--screen` without project, unknown theme or ruleset |
| `4`  | Textual missing or not importable, `-c` path without a file                                               |

- Spec: `sources/constants.py:WATCH_FLAGS` (the `CHECK_FLAGS` named by `WATCH_SHARED_FLAGS`, copied with
  `dataclasses.replace` to drop conflicts with flags watch does not have and to set `since` to the later of the
  flag's release and `WATCH_FIRST_VERSION` (2.2.0, the release of `watch`), plus its own flags), `WATCH_COMMAND`;
  registry entry `"watch"` in `registry.py:COMMANDS`.
- Converters: `sources/cli/converters.py:watch_interval` (0.1 to 10) and `watch_debounce` (0 to 5).

## 17. ui

`ui/handler.py:run_ui` runs the start-up checks of plan 17 §10 (extended by ui/10 UIE-04 and UIE-05), then
`sources/ui/app.py:run_app`. It is the only module that imports `sources.ui` (`devs/docs/sources/ui.md`).

1. `-c`: `resolve_config_argument`; a missing file raises `ProjectEnvironmentError` (exit `4`).
2. `_project_root`: more than one operand, or an operand that is not a directory, raises `UsageError`. With an
   operand, the root is `find_project_root(operand)`. Without one, the root of the cwd is kept only when
   `has_project` (`.JCCS/` or `.git`) or `-c` is given; else `None` (Projects tab).
3. `--screen` other than `projects` without a root raises `UsageError` (`--screen <name> needs a project.`).
4. `_check_terminal`: stdin and stdout must be TTYs (`services.is_tty`), and `TERM` not in `DUMB_TERMINALS` (`""`,
   `dumb`); else `UsageError` (exit `2`).
5. `_check_textual`: `importlib.util.find_spec("textual")` is None raises `UiUnavailableError` (exit `4`), whose
   message names `sys.executable`, with the hint `install_hint()`: `install_command()`, chosen from
   `sources/integrations/update/installers.py:detect_install` (`uv sync --extra ui` for a git checkout,
   `uv tool install`, `pip install` or `pipx inject`); with no known installer (system Python, `pip install --user`),
   the hint says so, points to `jccs doctor` and gives `<sys.executable> -m pip install textual==<pin>` (3.5.1). A
   version other than `UI_DEPENDENCIES["textual"]` prints a warning on stderr and is passed on as
   `UiOptions.pin_warning`.
6. Import of `sources.ui.app` and `sources.ui.themes`; any exception becomes `UiUnavailableError`
   (`cannot load textual: ...`). An unknown `--theme` (not in `themes.theme_names()`) raises `UsageError`.
   Each `--ruleset` value is checked with `sources/rules/rulesets.py:parse_ruleset_values` against
   `RulesetRegistry.builtin()`; a problem raises `UsageError` (`--ruleset: Unknown ruleset '<value>'.`).
7. `UiOptions` (`sources/ui/options.py`) carries root, config file, screen, watch, theme, mouse, rulesets,
   monochrome (`--no-color`, `NO_COLOR`, `JCCS_NO_COLOR`), `config_error` and `pin_warning`. `_configuration_error`
   loads the project configuration and returns the loader message instead of raising (UIE-04): the UI opens on
   Project > Configuration.
8. `start_check_workers` starts the forkserver of the check workers before Textual starts its threads (plan 26
   §5.3, `devs/docs/sources/ui.md` §5.1); when it cannot start, its warning becomes `UiOptions.pool_warning`.
9. `run_app` returns `ExitCode.OK` on quit. Any exception from it is written by `_crash_log` to
   `<global>/logs/ui-<UTC timestamp>.log`, else to the temporary directory, and `run_ui` prints
   `jccs: internal error: the traceback is in <file>` and returns `ExitCode.INTERNAL`.

| Code | When                                                                                                      |
|------|-----------------------------------------------------------------------------------------------------------|
| `0`  | The user quit (also `Ctrl+C` without a selection)                                                         |
| `1`  | The application crashed (crash log)                                                                       |
| `2`  | No TTY, `TERM` unset or `dumb`, bad or extra `PATH`, `--screen` without project, unknown theme or ruleset |
| `4`  | Textual missing or not importable, `-c` path without a file                                               |

- Spec: `sources/constants.py:UI_FLAGS`, `UI_COMMAND` (`--screen` takes `sources/enums.py:UiScreen`); registry entry
  `"ui"` in `registry.py:COMMANDS`.
- `UiUnavailableError` is defined in the handler, not in `sources/errors/`.
- `--no-addons` (inherited) adds `JCCS_DISABLE_ADDONS=1` to `Services.env` before `run_app`, so every job of the UI
  runs without addons.
- After an update from the UI, `run_app` re-executes the process (`os.execv(sys.executable, sys.orig_argv)`) when the
  user accepts the restart.

## 18. addons

`addons/handler.py:run_addons` (plan 18 §6.2) is read-only. `_action` picks `show`, `check`, `test` or `list` (the
default; `ADDONS_EXCLUSIVE_GROUPS` makes `--list`, `--show`, `--check` exclusive, and `--show`, `--check`, `--test`;
`--list` with `--test` lists the tests) and refuses more than one operand or an operand without `--check` or `--test`.
`_context` builds an `AddonsContext`:

- `candidates`: `Services.candidates()`;
- `statuses`: `sources/addons/loader.py:addon_statuses` with the `[addons] enable` of the project of the cwd, read in
  the first phase (`_project_requirements`), `run_disabled` and `machine_disabled`;
- `run_reason` (`--no-addons` or `JCCS_DISABLE_ADDONS`) and `machine` (global `[addons] disable`).

| Action  | Does                                                                                                         | Exit                         |
|---------|--------------------------------------------------------------------------------------------------------------|------------------------------|
| `list`  | One row per status: name, version, source, API, state, summary or problem; the vanilla languages; a hint     | `0`                          |
| `show`  | Manifest fields, languages, kinds, `project_files`, config keys, `validate_settings`, rulesets, rules        | `3` for an `invalid` addon   |
| `check` | `sources/addons/inspection.py:check_candidate` per addon (or the one operand); `disabled` rows skipped       | `3` when one row is an error |
| `test`  | `_run_tests`: `sources/addons/selftest.py:addon_test_cases` per addon, then `test/handler.py:run_test_cases` | `84` when one test fails     |

- `--show`, `--check` and `--test` import addon code: with the run disabled, `_refuse_disabled` raises `UsageError`
  (exit `2`).
- `--test` (plan 18 §12.3): `--filter`, `-f/--format`, `-o/--output`, `--seed` and `--timeout` require it; `--json`
  is `--format json` (the two conflict); `--seed` and `--timeout` conflict with `--list`. Addons of the global
  `[addons] disable` are skipped with `jccs: notice: addon <name> skipped: disabled by ...`. Without any test and
  with a text report on stdout, `render_test_empty` says that nothing is installed or that every addon is disabled
  (exit `0`); a JSON or JUnit report is then empty. A failing test never stops the others.
- A name that is not a candidate raises `UsageError` (exit `2`) listing the installed names, with `install_command`
  in the hint.
- `--json` gives `schema_version` 1 and `addons` (one object per addon, with `check` for `--check`) and
  `vanilla_languages`.
- Spec: `sources/constants.py:ADDONS_FLAGS`, `ADDONS_EXCLUSIVE_GROUPS`, `ADDONS_COMMAND`; registry entry `"addons"`.

## 19. format

`format/handler.py:run_format` applies the safe layout fixes of the active rules until none applies (plan 34 §2,
EDIT-01, EDIT-02). It adds no printer: it is the check of `check`, reduced to the layout checks, followed by the fix
engine of `--fix` (`devs/docs/sources/fixers.md` §2, `layout_set.py`).

```text
run_format(arguments, services)
  -> configs.project.require_root_directory(start)      -r a file: exit 2; missing: exit 4
  -> read_options                                       CheckOptions, --select as only, buffer
  -> engine.api.check_project(start, options)           full plan, result cache of check
  -> format_report(report, selected, ignore)
       -> fixers.layout_set.layout_fixer_names(report.plan.fixers)
       -> fixers.layout_set.layout_plan(plan, names, ignored)     reduced check by check
       -> fixers.layout_set.layout_diagnostics(plan, diagnostics)
       -> fixers.engine.fix_project(..., start=(project, result), max_passes=10)
       -> FormatRun(report, outcome, changed, plan, analysed, left)
  -> --stdin           _write_stdin: buffer on stdout; --check: exit 84 when it changes
  -> --diff, --check   fixers.diff.project_diff or `would format <path>`; exit 84 on a change
  -> in place          _write_files -> write_format -> fixers.journal.create_journal,
                                                       fixers.writer.replace_file
  -> not converged     _unsettled: exit 1
```

1. `read_options` builds the `CheckOptions` of the run from the flags shared with `check`
   (`sources/constants.py:FORMAT_SHARED_FLAGS`). `--select` becomes `CheckOptions.only`, so the check itself runs
   only the selected rules. `--stdin` with operands raises `UsageError` (exit `2`); `--stdin` with `--diff` or `-p` is
   refused by the parser (`FORMAT_STDIN_CONFLICTS`). A buffer always runs in one process (`parallel=1`).
2. `check_project` is the same call as `check`, with the same cache: on a formatted project no fix pass runs, and the
   run costs one check (plan 34 §3, EDIT-03). The cache keeps the files as read, before the format.
3. `format_report` reduces the plan with `layout_plan` (`--ignore` resolved by `_ignored` through
   `report.catalog.resolve`; a 2.x rule ID raises `UsageError`). With `--select`, a selected rule left without a layout
   check raises `UsageError` (`--select: <codes> has no layout fix.`, exit `2`). The result is reduced to the layout
   findings with `layout_diagnostics`, and `fix_project` starts from it (`start=`), with `analysis_of(report)`, so the
   first pass analyses nothing again. `FixOptions.max_passes` is `FORMAT_MAX_PASSES` (10).
4. `FormatRun.left` counts the layout findings of the analysed files that the last pass still reports: those that no
   safe fix removes. The summary names them (`<n> layout finding(s) left (run jccs check)`); `format` never lists them.
   `FormatRun.analysed` counts the checked files, without the files read for their facts only
   (`CheckReport.other_files_analysed`), as the summary of `check` does; the summary says `<m> unchanged` from it.
5. `write_format` returns `(journal_id, written, failed)`: it writes the journal first (`create_journal`, a failure
   raises `ProjectEnvironmentError` and nothing is rewritten), then each changed file with
   `replace_file(target, fixed, expected=original)`; a file outside the root or changed since it was read is reported
   in `failed` and does not stop the others. `_write_files` prints `jccs: error: cannot rewrite <path>: <problem>` per
   failure and returns `ENVIRONMENT` (exit `4`).
6. Output: `formatted <path>` (in place) or `would format <path>` (`--check`) on stdout, one per changed file; the
   summary `jccs: format: <n> file(s) formatted|would be formatted, <m> unchanged[, <k> layout finding(s) left (run
   jccs check)]` and `jccs: format: undo with jccs check --rollback <id>` on stderr. `--quiet` drops the file lines
   and the summary, never the errors.
7. A run whose `FixOutcome.converged` is false writes what it has (in place), then `_unsettled` prints
   `jccs: error: format did not settle after 10 passes; these files still change: <paths>` (the files a pass would
   still fix, `collect_fixes` on the reduced plan, else the changed files) and a hint to report the
   bug, and returns `INTERNAL` (exit `1`), also with `--check`, `--diff` and `--stdin`.

| Code  | When                                                                                     |
|-------|------------------------------------------------------------------------------------------|
| `0`   | Formatted, or nothing to change                                                          |
| `84`  | `--check` or `--diff` (or `--stdin --check`) and a file would change                     |
| `1`   | No fixpoint after `FORMAT_MAX_PASSES` passes, or an internal error                       |
| `2`   | Bad command line, `--stdin` with paths, `--select` of a rule without a layout fix        |
| `3`   | Invalid configuration, unknown selector                                                  |
| `4`   | Root missing, journal or file that cannot be written, environment of `check`             |
| `130` | Interrupted                                                                              |

- `format` writes no history, no `.JCCS/status` and no run log: it calls `check_project`, not `run_check`.
- The baseline of `[jccs] baseline` is not applied to the layout findings: a known finding is formatted too.
- `format_report`, `FormatRun` and `write_format` are shared with `jccs ui` (`sources/ui/backend/project.py:
  ProjectBackend.format_preview`, `format_write`; `devs/docs/sources/ui.md`).
- Spec: `sources/constants.py:FORMAT_FLAGS` (the `CHECK_FLAGS` named by `FORMAT_SHARED_FLAGS`, copied with
  `dataclasses.replace` to keep only the conflicts with shared flags, add `FORMAT_STDIN_CONFLICTS` to `--stdin`, and
  set `since` to `FORMAT_FIRST_VERSION` (3.10.0), plus `--check`, `--diff`, `--select`, `--ignore`, `-q`),
  `FORMAT_COMMAND`; registry entry `"format"` in `registry.py:COMMANDS`.
- Integrations: the pre-commit hook `jccs-format` and the `format-check` input of `action.yml`
  (`devs/docs/repository.md`).

## 20. Extension points

| Change                    | Where                                                                                                                        |
|---------------------------|------------------------------------------------------------------------------------------------------------------------------|
| New subcommand            | Spec in `sources/constants.py`, package `<name>/` with `command.py` and `handler.py`, entry in `COMMANDS`                    |
| New global action         | `runner._global_action` and a flag in `sources/constants.py:ROOT_COMMAND`                                                    |
| New `check` output format | `sources/outputs/registry.py`; the handler needs no change                                                                   |
| New `rule` action         | `ACTIONS`, a `RuleActions` method, a case in `run_rule`; the work in `sources/configs/custom_rules.py` or `rule_settings.py` |
| New `info` query          | `QUERY_FLAGS`, `SUMMARY_KEYS` if it belongs to the summary, `sources/setup/info.py:info_value`, `render_human`               |
| New `doctor` check        | A function of `sources/setup/doctor.py` in its group (`devs/docs/sources/setup.md` §4)                                       |
| New `init` step           | A step builder returning `Action`s, called from `sources/setup/project_init.py:plan_init` in its place                       |
| Logic also used by the UI | A function of the domain package, called by the handler and by `sources/ui/backend/` (section 1)                             |

See `devs/docs/howto/add-subcommand.md`.

## 21. Invariants and limits

INVARIANT: every subcommand declared in `sources/constants.py:ROOT_COMMAND` is registered in `COMMANDS`
(`JT_APPLICATION_JCCS_Entry`).
INVARIANT: handlers return an `ExitCode` or raise a `JccsError`; only `sources/application.py:main` prints errors.
INVARIANT: `info` never imports the engine and imports the styling library only for coloured output
(`JT_APPLICATION_JCCS_Info`).
INVARIANT: `--fix --diff`, `--check` of `update` (except the update state, plan 35), `prompt` and `explain` write
nothing (`explain`: `JT_APPLICATION_JCCS_Explain:JT_explain_project_values` compares the project tree before and
after).
INVARIANT: `--explain` and `[jccs] explain` never change the exit code or the counts of `check`
(`JT_APPLICATION_JCCS_Explain:JT_check_explain`).
INVARIANT: `check` writes `.JCCS/status` only into an existing `.JCCS/`, never under `--ci`, `--diff` or `--stdin`
(`JT_APPLICATION_JCCS_Prompt:JT_prompt_check_writes_status`, `JT_prompt_status_skipped`).
INVARIANT: the history never changes the exit code of `check`; its problems are warnings
(`check/handler.py:_record_history`, `JT_APPLICATION_JCCS_History:JT_history_settings`).
INVARIANT: `history` never creates `.JCCS/`, the global directory or the store (`JT_history_listing`,
`JT_history_forget`).
INVARIANT: `stats` never analyses and writes nothing; it exits `0` whatever the findings
(`JT_APPLICATION_JCCS_Stats:JT_stats_text`).
INVARIANT: the text of `stats` leaves out only rows without failing findings, and says how many
(`JT_APPLICATION_JCCS_Stats:JT_stats_wording`); `--json` keeps every row.
INVARIANT: `doctor` without `--fix` writes nothing, inside or outside the project, and never creates the global
directory (`JT_APPLICATION_JCCS_Doctor:JT_doctor_report`); with `--fix` it repairs only after a confirmation or `-y`
(`JT_doctor_fix`), and a `confirm` repair only after its own `y` on a terminal
(`JT_DOCTOR_JCCS_Contract:JT_contract_confirm_needs_an_answer`).
INVARIANT: `score` never analyses and writes only the `--badge` file; without `--strict` it prints the score the
check recorded (`JT_APPLICATION_JCCS_Score:JT_score_text`, `JT_score_outputs`).
INVARIANT: only a recorded `full` run of `check` writes the snapshot; `history --forget` removes it
(`JT_APPLICATION_JCCS_Stats:JT_stats_snapshot`).
INVARIANT: `--min-severity` never changes the exit code of `check`: `hide_below` runs after the outcome and keeps
every counted diagnostic (`check/handler.py:run_check`, `JT_check_min_severity`).
INVARIANT: `init` writes nothing before the last question and the last refusal: `plan_init` raises every refusal
before `apply_init` (`JT_APPLICATION_JCCS_Init:JT_init_git_hook`, `JT_init_wizard`).
INVARIANT: `init --dry-run` writes nothing (`JT_APPLICATION_JCCS_Init:JT_init_creates_and_is_idempotent`).
INVARIANT: `init` replaces a file it does not own (edited config, foreign hook or completion file) only with `--force`
and after a backup that is never overwritten (`JT_init_presets_and_existing_config`, `JT_init_git_hook`).
LIMIT:     `init` imports `sources.engine.plan.build_plan` (in `sources/setup/project_init.py:validated_config`) to
validate a preset (SETUP-36); it runs no analysis.
LIMIT:     a file written from a preset differs from `render_config_template(rules)`, so a second `init` without
`--preset` sees it as edited and keeps it (`already set up`); `--force` rewrites it from `epitech` after a backup.
INVARIANT: the `--ci` limits line is printed only when the project sets a limit
(`JT_APPLICATION_JCCS_Check:JT_check_limits_outputs`).
INVARIANT: only `ui/handler.py:run_ui` imports `sources.ui`, after the terminal checks; other commands never import
Textual (`JT_APPLICATION_JCCS_Ui:JT_ui_lazy_import`).
LIMIT:     `ui` checks that stdin and stdout are TTYs, not stderr; the start-up messages go to stderr.
INVARIANT: `addons` writes nothing and never loads a frontend, primitive or fixer outside `--check`
(`sources/addons/loader.py:addon_statuses` imports manifests only).
INVARIANT: `watch` exits `0` when the user stops it, never `84` or `130`
(`JT_APPLICATION_JCCS_Watch:JT_watch_first_run_and_quit`).
LIMIT:     `watch` imports `check/handler.py` (settings, report targets, rendering, status), against the "no
subcommand imports another" rule of plan 01; the helpers are public for that reason.
LIMIT:     the `[watch]` settings are read once at start; a change of the config file reloads the check config at the
next run, not the watch settings.
LIMIT:     `test` reaches `info` indirectly: `sources/selftest/cases.py` imports `environment_checks` and
`REPORT_SCHEMA_FILE` from `info/handler.py` (re-exported from `sources/setup/info.py` and `sources/constants.py`),
against the "no subcommand imports another" rule of plan 01.
LIMIT:     the doctor, watch and check helpers shared with `jccs ui` stay in their handlers
(`doctor/handler.py:doctor_context`, `apply_repairs`, `write_repair_log`; `watch/handler.py:load_watch_configs`,
`merge_watch_settings`, `build_poller`; `check/handler.py:run_check`), so `sources/ui/backend/` imports subcommand
modules.
INVARIANT: `rule/render.py` and `info/handler.py` re-export the names moved to `sources/rules/payload.py` and
`sources/setup/info.py` (`__all__`), so their old import paths keep working.
LIMIT:     `history` reads the project of `-r` without loading its config: a project whose config turns history off
still shows the runs recorded before.
LIMIT:     `doctor` prints no line for an applied repair: the second run shows the result, and the log keeps the list.
LIMIT:     `score --strict` shows no trend: the history keeps only the normal score of each check.
LIMIT:     the handlers of `check`, `info`, `rule`, `test`, `explain`, `stats`, `score` and `doctor` call
`Services.color_enabled` separately; there is no shared colour policy object.
LIMIT:     `stats` shows the project as of its last full `check`; edits since then are not counted, and a project
checked only with paths, `--only`, `--include`, `--ci` or `--no-history` has no statistics.
INVARIANT: `--baseline-write` writes the findings of `recorded`, never the report after a filter
           (`check/handler.py:run_check`; `JT_APPLICATION_JCCS_Baseline`).
INVARIANT: `rule --list`, `--show`, `--search`, `--export` and `--list-rulesets` create no `.JCCS/` outside a project
(`rule/handler.py:READ_ONLY_ACTIONS`, `JT_APPLICATION_JCCS_Hardening:JT_hardening_rule_listing`).
INVARIANT: `--stdin` and `--stdin-filelist` read at most `STDIN_MAX_BYTES` and `FILELIST_MAX_BYTES` from standard
input (`sources/utils/stdin.py:read_stdin_bytes`, `JT_hardening_standard_input`); `format --stdin` reads at most
`STDIN_MAX_BYTES` with the same function.
LIMIT:     `--fix --changed-lines` makes one fix pass: a fix that a first fix makes possible waits for the next run
(`check/fixing.py:run_fixes`).
INVARIANT: `format` applies only the fixes of the layout checks, with safe fixes only and no fallback
           (`format/handler.py:format_report`, `fixers/layout_set.py:layout_plan`; `JT_FIXERS_JCCS_LayoutSet`).
INVARIANT: `format` is idempotent: a second run changes nothing (`JT_APPLICATION_JCCS_Format:JT_format_idempotent`,
           `scripts/fuzz_fixers.py --format`, the `format_again` field of `scripts/corpus.py`).
INVARIANT: `format --check`, `--diff` and `--stdin` write no source file and no journal
           (`JT_APPLICATION_JCCS_Format:JT_format_check_and_diff`, `JT_format_stdin`).
LIMIT:     a run that does not settle after `FORMAT_MAX_PASSES` passes still writes its files in place, with a journal
           (`format/handler.py:run_format`; `JT_format_not_settled`).
LIMIT:     in 3.10.0 no fixer of an addon is a layout fixer: only the vanilla fixers declared for every language
           (`*`) format the files of addon languages (`fixers/layout_set.py:is_layout_fixer`; plan 34 §5.3).
LIMIT:     `format` changes only what a rule reports: two clean layouts of the same code stay different (plan 34 §13).
LIMIT:     `format` imports `fixers/` and `engine/` directly, and `sources/ui/backend/project.py` imports
           `format/handler.py` (`format_report`, `write_format`), like the helpers of `check`, `doctor` and `watch`.
