# Glossary

Code:    sources/
Plans:   devs/plans/03-rule-system.md, devs/plans/05-configuration-system.md, devs/plans/06-diagnostic-system.md,
         devs/plans/07-automatic-fixing.md, devs/plans/09-performance.md, devs/plans/13-insights.md,
         devs/plans/14-watch-and-shell.md, devs/plans/15-explanations.md, devs/plans/16-project-setup.md,
         devs/plans/08-output-and-reporting.md, devs/plans/17-terminal-ui.md, devs/plans/22-rulesets.md
Checked: 2026-12-10

One line per term used in the code, with the symbol that defines it.

## 1. Project and analysis

| Term              | Meaning                                                                             | Defined by                                        |
|-------------------|-------------------------------------------------------------------------------------|---------------------------------------------------|
| project root      | Nearest directory upwards holding `.JCCS` or `.git`, else the start directory       | `sources/configs/project.py:find_project_root`    |
| project directory | `.JCCS/` at the project root: config, custom rules, logs, fix journal, cache        | `sources/constants.py:PROJECT_DIRECTORY_NAME`     |
| project config    | Resolved `.JCCS/.jccs.ini` (or defaults)                                            | `sources/configs/project.py:ProjectConfig`        |
| path override     | `[override:<glob>]` section enabling or disabling rules for some files              | `sources/configs/project.py:PathOverride`         |
| source file       | One decoded file with its physical lines                                            | `sources/analysis/source.py:SourceFile`           |
| line              | One physical line: text, start offset, end of line                                  | `sources/analysis/source.py:Line`                 |
| file kind         | `c`, `h`, `make` or other, from the file name                                       | `sources/enums.py:FileKind`                       |
| token             | Lossless lexer token with offset, line and column                                   | `sources/analysis/tokens.py:Token`                |
| node              | Syntax tree node of the hand-written parser                                         | `sources/analysis/syntax.py:Node`                 |
| unit              | A parsed C/H file: tokens, tree, directives, functions                              | `sources/analysis/unit.py:CUnit`                  |
| project context   | Every file of the project in memory, with cross-file indexes                        | `sources/analysis/project.py:ProjectContext`      |
| facts             | Plain-data summary of one C/H file (functions, calls, typedefs...), no path or line | `sources/analysis/facts.py:FileFacts`             |
| lexical names     | Typedef names a file declares, found from its tokens only                           | `sources/analysis/facts.py:lexical_typedef_names` |
| lazy unit         | Unit parsed on first `unit(path)`, not when the context is built                    | `sources/analysis/project.py:LazyUnits`           |
| located fact      | A fact with the path of its file, entry of a cross-file index                       | `sources/analysis/project.py:Located`             |
| dependency digest | Hash of every cross-file fact a check on a file may read                            | `ProjectContext.dependency_digest`                |
| layer             | Analysis depth a check needs: repository, text, tokens, syntax, project             | `sources/enums.py:Layer`                          |
| code context      | Where a token or node sits (file scope, function body, condition...)                | `sources/enums.py:CodeContext`                    |

## 2. Rules

| Term                    | Meaning                                                                          | Defined by                                          |
|-------------------------|----------------------------------------------------------------------------------|-----------------------------------------------------|
| rule                    | One `.ini` file: identity, arguments, checks, examples                           | `sources/rules/definition.py:RuleDefinition`        |
| rule ID                 | Qualified ID `<package>:<set>/<category>/<name>`, `project:<category>/<name>`    | `RuleDefinition.id`                                 |
| qualified rule ID       | Same as rule ID; the 2.x bare form `<category>/<name>` is refused                | `sources/errors/config.py:BareRuleIdError`          |
| local ID                | `<category>/<name>`: the `id` key of a rule file, the ID without package and set | `RuleDefinition.local_id`                           |
| ruleset                 | Named collection of rules of one language for one guide (`epitech`, `linux`)     | `sources/rules/rulesets.py:Ruleset`                 |
| package                 | Who provides a ruleset (`jccs`) or a rule (`project` for custom rules)           | `RuleDefinition.package`                            |
| selected set            | Set a run uses for a language: `--ruleset`, `[rulesets]`, else the default       | `sources/rules/rulesets.py:RulesetSelection`        |
| default set             | Set of a language when nothing selects one (`epitech` for C)                     | `sources/rules/rulesets.py:RulesetRegistry.default` |
| code prefix             | Prefix every code of a set starts with (`C-`, `LNX-`, `GNU-`)                    | `Ruleset.code_prefix`                               |
| custom prefix           | Prefix every code of a custom rule starts with (`PRJ-` by default)               | `ProjectConfig.custom_prefix`                       |
| category                | Folder of a rule (`global_scope`, `functions`...)                                | `RuleDefinition.category`                           |
| code                    | Display code of a rule (`C-L3`, `LNX-G1`), else its ID; unique per language      | `RuleDefinition.code`                               |
| alias                   | Other name a selector may use for a rule (the code)                              | `RuleDefinition.aliases`                            |
| selector                | Code, alias, qualified ID, group, code pattern or `*` naming rules               | `sources/rules/catalog.py:RuleCatalog`              |
| catalog                 | Rules of every built-in set plus custom rules, loaded and indexed                | `sources/rules/catalog.py:RuleCatalog`              |
| argument                | User-tunable value of a rule, referenced as `@name` in checks                    | `sources/rules/arguments.py:ArgumentSpec`           |
| check                   | One `[check:<id>]` section: a primitive and its parameters                       | `sources/rules/definition.py:CheckDefinition`       |
| primitive               | Reusable check implementation selected by `kind`                                 | `sources/rules/primitives/base.py:Primitive`        |
| selection               | `target` and `where.*` filters of a check                                        | `sources/rules/definition.py:Selection`             |
| detection               | `automatic`, `heuristic` or `manual`                                             | `sources/enums.py:Detection`                        |
| rule status             | `preview`, `stable`, `deprecated`                                                | `sources/enums.py:RuleStatus`                       |
| example                 | `[example:*]` section: files and the findings they must produce                  | `sources/rules/definition.py:ExampleDefinition`     |
| plan                    | Rules bound to the config and arguments of one run                               | `sources/engine/plan.py:ActivePlan`                 |
| bound rule, bound check | A rule or check with its effective arguments, severity and detection             | `sources/engine/plan.py:BoundRule`, `BoundCheck`    |
| dormant rule            | Off by default, enabled by a path override for some files                        | `ActivePlan.dormant`                                |
| check run               | What a primitive receives: project, files, parameters, selection                 | `sources/rules/primitives/base.py:CheckRun`         |
| finding (primitive)     | Raw result of a primitive, before it becomes a diagnostic                        | `sources/rules/primitives/base.py:Finding`          |

## 3. Results

| Term          | Meaning                                                                                  | Defined by                                               |
|---------------|------------------------------------------------------------------------------------------|----------------------------------------------------------|
| diagnostic    | One reported result: rule, check, severity, message, location, data                      | `sources/diagnostics/model.py:Diagnostic`                |
| finding       | A diagnostic that is not a review item                                                   | `sources/outputs/report.py:ReportView.findings`          |
| review item   | A diagnostic flagged `review` (heuristic, manual or uncertain); never counted by default | `Diagnostic.review`                                      |
| severity      | `info`, `minor`, `major`, `fatal`                                                        | `sources/enums.py:SeverityLevel`                         |
| internal code | `jccs/*` diagnostic about JCCS itself (crash, encoding, skipped file, rejected fix)      | `sources/diagnostics/model.py`                           |
| counted       | Counts toward failure: severity at or above `fail_on`, not review, not informational     | `sources/engine/outcome.py:counts_toward_failure`        |
| outcome       | Exit code of a check run and its reason                                                  | `sources/engine/outcome.py:Outcome`                      |
| fingerprint   | Hash of rule, path, normalised line text and occurrence; ignores line numbers            | `sources/diagnostics/fingerprint.py:compute_fingerprint` |
| check report  | Everything a check run produced, for the outputs                                         | `sources/engine/api.py:CheckReport`                      |
| hidden        | Diagnostic removed from the outputs by `--min-severity`; never counted, never `jccs/*`   | `sources/engine/api.py:hide_below`                       |
| group         | Block of the text report: one file, rule or severity, chosen by `--group-by`             | `sources/enums.py:GroupBy`                               |
| top groups    | The N groups with the most counted findings, then review items, kept by `--top`          | `sources/outputs/terminal/renderer.py:_ranked`           |
| since last    | Comparison with the snapshot of the last full run: new and fixed counts (`--since-last`) | `sources/engine/api.py:SinceLast`                        |
| reference run | Last recorded full run that `--since-last` compares with; None without a snapshot        | `sources/insights/since_last.py:compare_since_last`      |
| report view   | Read-only view of a report shared by the renderers                                       | `sources/outputs/report.py:ReportView`                   |
| renderer      | Pure function from a report view to text, one per format                                 | `sources/outputs/registry.py:RENDERERS`                  |
| report target | One `--report [FORMAT:]PATH` artifact                                                    | `sources/outputs/registry.py:ReportTarget`               |
| limits        | `[limits]`: findings tolerated per severity by an external grader; schema 2              | `sources/configs/project.py:SeverityLimits`              |
| grader        | The external judge the limits model, such as the Epitech automated tests (TA)            | `[limits] name`, `DEFAULT_LIMITS_NAME`                   |
| TA            | Epitech automated tests; the `epitech` preset names its limits `Epitech TA`              | `sources/configs/presets/epitech.ini`                    |
| verdict       | `accepted` or `rejected`: a run compared with the limits, every severity counted         | `sources/engine/outcome.py:LimitsVerdict`                |
| schema        | `[jccs] version` of `.jccs.ini`: `1` or `2`; a section may need a later one              | `sources/constants.py:CONFIG_SECTION_SCHEMAS`            |

## 4. Fixes

| Term                | Meaning                                                                                                    | Defined by                                              |
|---------------------|------------------------------------------------------------------------------------------------------------|---------------------------------------------------------|
| edit                | One text replacement at character offsets                                                                  | `sources/fixers/model.py:Edit`                          |
| fix                 | Edits resolving one diagnostic, applied all together or not at all                                         | `sources/fixers/model.py:Fix`                           |
| fix kind            | Name of the fixer a check declares in `fix.kind`                                                           | `sources/constants.py:FIX_KINDS`                        |
| applicability       | `safe` (whitespace only) or `unsafe`                                                                       | `sources/enums.py:FixApplicability`                     |
| fixer               | Turns a diagnostic into edits                                                                              | `sources/fixers/base.py:Fixer`                          |
| conflict            | Two edits that overlap or touch ambiguously; the lower-priority fix is dropped                             | `sources/fixers/conflicts.py:conflicts`                 |
| rejected fix        | A fix the verification refused; reported as `jccs/fix-rejected`                                            | `sources/fixers/engine.py:RejectedFix`                  |
| pass                | One analyse-and-fix round; at most 5                                                                       | `sources/fixers/engine.py:MAX_PASSES`                   |
| journal             | Copy of the originals and a manifest saved before `--fix` writes                                           | `sources/fixers/journal.py:create_journal`              |
| interactive session | `--fix -i`: one question per verified fix, file by file; only accepted fixes written                       | `sources/fixers/interactive.py:fix_project_interactive` |
| declined fix        | Fix answered `n` (or refused alone); never asked again in the session                                      | `sources/fixers/interactive.py:fix_key`                 |
| fix session         | `jccs ui`: the safe fixes of the analysed files, a changeable decision per fix, the content each file gets | `sources/fixers/session.py:FixSession`                  |
| fix decision        | `pending`, `accepted` or `skipped` of one fix, of a file (`a`, `z`) or of every file (`A`, `Z`)            | `sources/enums.py:FixDecision`                          |
| fix item state      | `pending`, `accepted`, `skipped` or `rejected` (refused by the verification or left out by a conflict)     | `sources/enums.py:FixItemState`                         |
| hunk                | Unified diff of one fix alone, 3 lines of context, shown before the question                               | `sources/subcommands/check/interactive.py:fix_hunk`     |

## 5. Commands and environment

| Term            | Meaning                                                                    | Defined by                                                |
|-----------------|----------------------------------------------------------------------------|-----------------------------------------------------------|
| services        | Injected streams, environment and working directory                        | `sources/services.py:Services`                            |
| command spec    | Declarative description of a command: flags, operands, groups, subcommands | `sources/cli/arguments.py:CommandSpec`                    |
| flag spec       | Declarative description of one flag                                        | `sources/cli/arguments.py:FlagSpec`                       |
| operand         | Positional argument of a command (`check` paths)                           | `CommandSpec.operands`                                    |
| exclusive group | Flags of which at most one may be given                                    | `CommandSpec.exclusive_groups`                            |
| build info      | Where the running JCCS comes from: git, PyPI, GitHub release or unknown    | `sources/utils/build_info.py:BuildInfo`                   |
| install target  | Install method and installer that `jccs update` acts on                    | `sources/integrations/update/installers.py:InstallTarget` |
| channel         | `stable` or `beta` releases for `jccs update`                              | `sources/enums.py:UpdateChannel`                          |
| pin             | Version `jccs update` keeps until unpinned                                 | `sources/integrations/update/state.py:UpdateState`        |
| test case       | One test of `jccs test`, ID `selftest/...` or `jartest/...`                | `sources/subcommands/test/runner.py:TestCase`             |

## 6. Result cache

| Term               | Meaning                                                                                  | Defined by                                        |
|--------------------|------------------------------------------------------------------------------------------|---------------------------------------------------|
| result cache       | SQLite file reusing names, facts and diagnostics of unchanged files between runs         | `sources/cache/store.py:CacheStore`               |
| engine fingerprint | Hash of every file of the installed `sources/`, the version and the cache schema version | `sources/cache/fingerprint.py:engine_fingerprint` |
| type hash          | Hash of the typedef names of the whole project                                           | `sources/engine/incremental.py:_type_hash`        |
| plan signature     | Hash of the cached checks that run on a file, the layer and the analysis settings        | `sources/engine/incremental.py:PlanSigner`        |
| file key           | Hash of path, content, type hash, plan signature and dependency digest of a file         | `sources/engine/incremental.py:_file_keys`        |
| cache hit          | Analysed file whose stored entry has the same file key; its diagnostics are reused       | `sources/engine/incremental.py:CacheStatistics`   |
| plan digest        | Hash of the analysis settings and every check of the plan, for the selection signature   | `PlanSigner.plan_digest`                          |
| fresh check        | Check never cached, run on every analysed file at each run (spans files, unstable text)  | `PlanSigner.fresh`, `FILE_SET_CHECKS`             |

## 7. Insights, statistics, history and prompt

| Term                | Meaning                                                                                                                                                         | Defined by                                            |
|---------------------|-----------------------------------------------------------------------------------------------------------------------------------------------------------------|-------------------------------------------------------|
| score               | 0 to 100 from weighted counted diagnostics per thousand lines of code, with a grade                                                                             | `sources/insights/score.py:compute_score`             |
| grade               | Letter of a score: A from 90, B 80, C 70, D 60, E 50, else F                                                                                                    | `sources/insights/score.py:grade_of`                  |
| score density       | Weighted counted findings per kLOC, at least 1 kLOC; 10 halves the score; one decimal in `jccs score`                                                           | `sources/insights/score.py:Score`                     |
| badge               | Flat SVG of a score: `coding style`, then `<score> <grade>` in the grade colour; byte-identical for the same score (`jccs score --badge`)                       | `sources/insights/badge.py:render_badge`              |
| shields endpoint    | shields.io endpoint JSON of a score (`schemaVersion`, `label`, `message`, `color`), printed by `jccs score --shields`                                           | `sources/insights/badge.py:shields_payload`           |
| trend reference     | Run a score is compared with: newest same-selection full run before today, else oldest of today, never the scored run                                           | `sources/insights/score.py:trend_reference`           |
| lines of code       | Non-blank lines of the analysed files; comment and preprocessor lines count                                                                                     | `sources/insights/score.py:count_code_lines`          |
| density             | `jccs stats`: failing (counted) findings per 1000 lines of code (kLOC), two decimals; raw, not the weighted density of the score                                | `sources/insights/stats.py:density`                   |
| stats section       | One table of `jccs stats` (rules, files, categories, directories, severities), chosen by `--by`, cut by `--top`                                                 | `sources/enums.py:StatsSection`                       |
| status file         | `.JCCS/status`: one line with state, counts, score, epoch and scope of the last check or watch run                                                              | `sources/insights/recorder.py:RunStatus`              |
| run scope           | `full`, or `partial` when paths, changed files, `--only` or `--include` limit the run; `history` lists full runs unless `--all-scopes`                          | `sources/enums.py:RunScope`                           |
| global directory    | Per-user directory: `JCCS_GLOBAL_DIR` (absolute), else `$HOME/.JCCS-global`, else none (history off)                                                            | `sources/insights/store.py:global_directory`          |
| global config       | `<global directory>/config.ini`: personal keys (`[jccs] history`, `[history] limit`, `[watch]`)                                                                 | `sources/configs/project.py:GlobalConfig`             |
| history store       | `<global directory>/history-3.sqlite`: project registry and one row per recorded check run                                                                      | `sources/insights/store.py:HistoryStore`              |
| snapshot            | `<global directory>/projects-3/<id>.json`: last recorded full run of a project with its diagnostics, no message, read by `stats`, `score`, `check --since-last` | `sources/insights/snapshot.py:Snapshot`               |
| project id          | First 16 hexadecimal characters of the SHA-256 of the resolved project root                                                                                     | `sources/insights/store.py:project_id`                |
| run record          | One row of the history: counts, score, exit code, versions, git, selection; no message                                                                          | `sources/insights/store.py:RunRecord`                 |
| selection signature | Hash of `--only`, include and exclude globs, path overrides and plan digest of a run                                                                            | `sources/insights/recorder.py:selection_signature`    |
| prompt segment      | Short text a shell prompt shows for the status file of the current project                                                                                      | `sources/integrations/shell/status.py:render_segment` |

## 8. Watch

| Term           | Meaning                                                                                        | Defined by                                               |
|----------------|------------------------------------------------------------------------------------------------|----------------------------------------------------------|
| watch session  | One `jccs watch` process: run counter, reference fingerprint sets, screen, notifier, log       | `sources/watch/session.py:WatchSession`                  |
| run (watch)    | One check of a session, numbered from 1; an error run has no report                            | `sources/watch/session.py:RunOutcome`                    |
| poll snapshot  | Stamp `(st_mtime_ns, st_size)` of every polled path; not the history snapshot of section 7     | `sources/watch/poller.py:Snapshot`                       |
| debounce       | Quiet time after a change before a run, capped at `debounce + WATCH_DEBOUNCE_CAP`              | `sources/watch/loop.py:WatchStepper`                     |
| stepper        | The IDLE and DEBOUNCE states as one poll per step, shared by `watch` and the live mode of `ui` | `sources/watch/loop.py:WatchStepper`                     |
| frame          | Header, report or error, `New/Fixed` line and footer of one run                                | `sources/watch/session.py:WatchSession.frame`            |
| redraw mode    | Frames drawn over each other on the alternate screen, the last one reprinted at stop           | `sources/watch/screen.py:Screen`                         |
| JSON lines     | `-f json` of `watch`: one `run`, `error` or `stop` object per line                             | `sources/watch/session.py:WatchSession.json_line`        |
| on-change hook | `--on-change` command run with `/bin/sh -c` after each successful run, with `JCCS_*` variables | `sources/watch/session.py:hook_environment`              |
| notify backend | `notify-send`, else `gdbus`, chosen once when notifications are on                             | `sources/integrations/notify/notifier.py:select_backend` |

## 9. Explanations

| Term              | Meaning                                                                                     | Defined by                                             |
|-------------------|---------------------------------------------------------------------------------------------|--------------------------------------------------------|
| rationale         | `[rule] rationale`: why a rule exists, plain sentences                                      | `sources/rules/definition.py:RuleDefinition.rationale` |
| advice            | `[rule] advice` (rule schema 3): how to fix a finding by hand, printed in `Fix`             | `sources/rules/definition.py:RuleDefinition.advice`    |
| lead              | First sentence of a rationale (up to the first `. `); the `why:` line of `check --explain`  | `sources/explain/build.py:lead_sentence`               |
| explanation       | What `jccs explain` prints about one rule or internal code                                  | `sources/explain/model.py:Explanation`                 |
| short explanation | Lead, rationale, advice and link of a rule, carried by the report view under `--explain`    | `sources/explain/model.py:ShortExplanation`            |
| check selector    | `<code>:<check>` naming one check of a rule (`C-L3:binary_operator`)                        | `sources/explain/resolve.py:resolve_identifier`        |
| custom code       | `[rule] code` of a custom rule; several rules MAY share one                                 | `sources/explain/resolve.py:_resolve_rules`            |
| effective value   | Argument or severity of a rule after the project config, shown by `explain`                 | `sources/explain/build.py:explain_rule`                |
| reference link    | `docs_url`, else the generated reference page of a built-in rule at the version tag         | `sources/explain/links.py:reference_link`              |
| explain context   | Catalog, project plan and project object an explanation is computed with; built-in on error | `sources/explain/build.py:ExplainContext`              |

## 10. Doctor

| Term             | Meaning                                                                                 | Defined by                                    |
|------------------|-----------------------------------------------------------------------------------------|-----------------------------------------------|
| doctor check     | One health check of `jccs doctor`, ID `<group>.<name>` (`shell.completion.zsh`)         | `sources/setup/doctor.py:CheckResult`         |
| check group      | `install`, `shell`, `project`, `global` or `integrations`; the run order of the checks  | `sources/enums.py:DoctorGroup`                |
| doctor status    | `ok`, `warning`, `error` or `skipped`; only `error` gives exit `4`                      | `sources/enums.py:DoctorStatus`               |
| repair           | Local change `doctor --fix` applies to a fixable result, after a confirmation or `-y`   | `sources/setup/doctor.py:Repair`              |
| fixable          | A result with a repair and a `warning` or `error` status                                | `sources/setup/doctor.py:CheckResult.fixable` |
| moved aside      | Corrupt file renamed `<name>.corrupt-<UTC time>` in its folder instead of being deleted | `sources/setup/repairs.py:move_aside`         |
| stale completion | Completion file with the JCCS header whose bytes differ from the running version script | `sources/setup/doctor.py:_completion_check`   |

## 11. Init

| Term               | Meaning                                                                                  | Defined by                                   |
|--------------------|------------------------------------------------------------------------------------------|----------------------------------------------|
| preset             | `.jccs.ini` overlay with a `[preset]` section, rendered by `jccs init --preset`          | `sources/configs/preset.py:Preset`           |
| default preset     | Preset of `init` without `--preset`: `epitech`; `none` means no preset                   | `sources/constants.py:DEFAULT_PRESET`        |
| preset source      | Where a preset was found: `built-in`, `global` (`<global>/presets/`) or `file` (a path)  | `sources/enums.py:PresetSource`              |
| preset chain       | Names of the presets applied through `extends`, deepest base first                       | `sources/configs/preset.py:Preset.chain`     |
| untouched config   | `.JCCS/.jccs.ini` whose bytes equal the built-in rendering of the running version        | `sources/setup/project_init.py:config_state` |
| edited config      | Any other existing `.JCCS/.jccs.ini`; only `--force` replaces it, after a backup         | `sources/setup/project_init.py:config_state` |
| step (init action) | One planned operation of `init`: kind, target, detail, apply callable                    | `sources/setup/actions.py:Action`            |
| JCCS-owned file    | Git hook with the `# jccs-hook:` marker, or completion file with the JCCS header         | `sources/setup/hooks.py:hook_state`          |
| next steps         | The `print` steps of `init`, listed after the applied ones                               | `sources/setup/project_init.py:next_step`    |
| init plan          | Steps `init` runs for answers given as flags with `-y`; its signature compares two plans | `sources/setup/project_init.py:InitPlan`     |

## 12. Terminal UI

| Term            | Meaning                                                                                 | Defined by                               |
|-----------------|-----------------------------------------------------------------------------------------|------------------------------------------|
| job             | One action of `jccs ui` run in a worker: kind, argv, body, state, output, exit code     | `sources/ui/jobs.py:Job`                 |
| lock group      | Scheduling class of a job: `analysis`, `write`, `install` or `free`                     | `sources/ui/jobs.py:LockGroup`           |
| backend seam    | Per-area object through which the UI calls JCCS code; tests replace it                  | `sources/ui/backend/__init__.py:Backend` |
| keymap          | Every key binding of the UI as data: global, list, tab and overlay scopes               | `sources/ui/keymap.py:all_keys`          |
| control         | Row of the coverage registry: where a command or flag lives in the UI, or console-only  | `sources/ui/controls.py:Control`         |
| run settings    | Per-project options of the UI checks, turned into a `check` argv                        | `sources/ui/run_settings.py:RunSettings` |
| project session | The open project of the UI: root, configuration error, last report, run counters        | `sources/ui/session.py:ProjectSession`   |
| session event   | Name broadcast to every tab when the session changes (`project`, `report`, `config`...) | `sources/ui/session.py`                  |
| superseded job  | A job cancelled by a newer job with the same key; its `on_done` is not called           | `sources/ui/jobs.py:JobManager.submit`   |
