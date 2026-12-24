# Architecture

Code:    sources/
Plans:   devs/plans/01-core-architecture.md, devs/plans/09-performance.md, devs/plans/13-insights.md,
         devs/plans/14-watch-and-shell.md, devs/plans/15-explanations.md, devs/plans/16-project-setup.md,
         devs/plans/17-terminal-ui.md, devs/plans/ui/02-jobs-and-backend.md, devs/plans/20-language-frontends.md,
         devs/plans/22-rulesets.md, devs/plans/19-public-api.md, devs/plans/21-extension-registries.md,
         devs/plans/18-addon-system.md, devs/plans/32-team-adoption.md, devs/plans/34-format-and-lsp.md
Checked: 2026-12-24

The layers of `sources/`, the dependencies they really have, the path of a `jccs check` run, and where JCCS touches
the outside world.

## 1. Layers

```text
                 application.py   (entry, error -> exit code, sys.exit)
                        |
                 cli  ->  subcommands/runner.py, registry.py
                        |
                 subcommands/<name>/   (check, watch, format, rule, info, test, update, explain, stats, score,
                                        history, doctor, init, prompt, ui, addons)
                        |
                 ui  (only through subcommands/ui/handler.py:run_ui; ui/backend/ calls the packages below)
                        |
          +-------------+--------------+---------------+---------------+
          |             |              |               |               |
        engine        fixers        outputs       integrations      selftest
          |             |              |               |
          |             |           explain            |
          |             |              |               |
          +------+------+------+-------+               |
          |      |             |                       |
        cache  rules        configs                    |
                 |             |                       |
             languages         |                       |
                 |             |                       |
             analysis     diagnostics                  |
                 |             |                       |
       enums  constants  errors  utils  services  <---+
```

| Layer   | Packages and modules                                                                              | Role                                                         |
|---------|---------------------------------------------------------------------------------------------------|--------------------------------------------------------------|
| Entry   | `application.py`, `__main__.py`                                                                   | Process boundary                                             |
| Command | `cli`, `subcommands`                                                                              | Parse argv, run one command                                  |
| UI      | `ui`                                                                                              | `jccs ui`: Textual application, jobs                         |
| Domain  | `engine`, `cache`, `fixers`, `rules`, `configs`, `addons`, `languages`, `analysis`, `diagnostics` | Check and fix projects; result cache; addon loader           |
| Measure | `insights`                                                                                        | Score, status, history, snapshot, stats                      |
| Explain | `explain`                                                                                         | Rule explanations, links to the reference                    |
| Setup   | `setup`                                                                                           | `doctor` checks, repairs, `init` operations                  |
| Watch   | `watch`                                                                                           | Poller, loop, runs and screen of `watch`                     |
| Edges   | `outputs`, `integrations`, `selftest`, `docs`                                                     | Serialise results, git, CI, network, shells, generated pages |
| Base    | `enums.py`, `constants.py`, `errors`, `utils`, `services.py`, `registries`                        | Shared definitions                                           |

`jccs_api/`, outside `sources/`, sits above every layer: it imports the domain packages and re-exports their public
objects for addons; no package of `sources` but the addon loader imports it (`devs/docs/jccs_api.md`).

## 2. Dependencies

Imports between packages of `sources/` (module-level and function-level), as found in the code:

| Package        | Imports from                                                                                                                                               |
|----------------|------------------------------------------------------------------------------------------------------------------------------------------------------------|
| `addons`       | `configs`, `constants`, `enums`, `errors`, `fixers`, `insights`, `integrations`, `languages`, `registries`, `rules`, `utils`; `jccs_api`                   |
| `analysis`     | `constants`, `enums`, `errors`, `languages`                                                                                                                |
| `languages`    | `analysis`, `enums`, `fixers`, `utils`                                                                                                                     |
| `diagnostics`  | `enums`                                                                                                                                                    |
| `cache`        | `constants`, `diagnostics`, `enums`, `errors`                                                                                                              |
| `errors`       | `analysis`, `enums`                                                                                                                                        |
| `cli`          | `constants`, `enums`, `errors`, `explain` (function-level, completion), `languages`                                                                        |
| `utils`        | `constants`, `errors`                                                                                                                                      |
| `integrations` | `addons`, `constants`, `enums`, `errors`, `utils`                                                                                                          |
| `insights`     | `constants`, `diagnostics`, `engine`, `enums`, `errors`, `utils`                                                                                           |
| `configs`      | `addons`, `constants`, `engine`, `enums`, `errors`, `insights`, `languages`, `outputs`, `rules`, `utils`                                                   |
| `registries`   | nothing (standard library only)                                                                                                                            |
| `rules`        | `analysis`, `configs`, `constants`, `engine`, `enums`, `errors`, `fixers` (`names.py` only), `languages`, `registries`, `utils`                            |
| `docs`         | `constants`, `enums`, `explain`, `rules`                                                                                                                   |
| `explain`      | `addons`, `configs`, `constants`, `engine`, `enums`, `errors`, `outputs`, `rules`                                                                          |
| `engine`       | `addons`, `analysis`, `cache`, `configs`, `constants`, `diagnostics`, `enums`, `errors`, `fixers`, `languages`, `registries`, `rules`, `services`, `utils` |
| `fixers`       | `analysis`, `constants`, `diagnostics`, `engine`, `enums`, `errors`, `languages`, `registries`, `rules`                                                    |
| `outputs`      | `addons`, `analysis`, `constants`, `diagnostics`, `engine`, `enums`, `errors`, `explain`, `rules`, `services`                                              |
| `selftest`     | `analysis`, `configs`, `constants`, `engine`, `enums`, `fixers`, `outputs`, `rules`, `services`, `subcommands`, `utils`                                    |
| `setup`        | `addons`, `cli`, `configs`, `constants`, `engine`, `enums`, `errors`, `fixers`, `insights`, `integrations`, `rules`, `services`, `utils`                   |
| `watch`        | `analysis`, `constants`, `engine`, `enums`, `errors`, `integrations`, `outputs`, `services`, `subcommands`, `utils`                                        |
| `subcommands`  | every package except `cache` directly (`ui` from `subcommands/ui/handler.py:run_ui` only)                                                                  |
| `ui`           | every package except `cache` and `diagnostics`, plus `application` (console) and `subcommands` (backend)                                                   |
| `constants.py` | `cli`, `enums`, `integrations`, `rules` (leaf modules only, see §6)                                                                                        |
| `services.py`  | `addons` (function-level, `Services.candidates`)                                                                                                           |

Command to regenerate the table:

```bash
for p in addons analysis cache cli configs diagnostics docs engine errors explain fixers insights integrations languages outputs registries rules selftest setup subcommands ui utils watch; do
    echo "$p: $(grep -rhoE '^\s*(from|import) sources\.[a-z_]+' sources/$p | sed -E 's/.*sources\.//' | sort -u | grep -v "^$p$" | tr '\n' ' ')"
done
```

Rules followed by the code:

- `cli` MUST NOT import `subcommands`, `engine` or `rules`: the parser and the generated help and completion only
  read `sources/constants.py`. `sources/cli/completion.py:builtin_rule_details` reads the rule files of the built-in
  sets under `sources/constants.py:BUILTIN_RULESETS_DIRECTORY` instead of loading the catalog.
- `analysis` imports nothing but `constants`, `enums`, `errors` (`sources/errors/control.py:ParseError`) and
  `languages` (`sources/languages/kinds.py` at module level, `sources/languages/registry.py` inside
  `build_project_context`); `diagnostics` imports nothing but `enums`.
- `languages` holds the language-specific entry points (`devs/docs/sources/languages.md`); the engine, the fixer and
  the rule loader reach file kinds, frontends and verifiers through it.
- A module-level constant used by more than one file lives in `sources/constants.py`; an error class lives in the
  file of its kind under `sources/errors/` (`devs/docs/sources/errors.md` §2).
- `cache` MUST NOT import `analysis`, `engine`, `rules`, `configs` or any upper layer: it stores opaque keys and JSON
  data. Only `engine` imports `cache` (`sources/engine/incremental.py`, `sources/engine/api.py`); the facts it stores
  are serialised by `sources/analysis/facts.py:FileFacts.to_dict` before they reach it.
- `integrations` MUST NOT import the domain packages: it receives plain data (paths, JSON documents, environment).
- `explain` imports `sources/engine/plan.py` only, never `sources/engine/api.py`: it builds the plan of a project
  without running the engine. `outputs` imports `sources/explain/model.py` only.
- `insights` imports `engine` for types and counting rules only: `sources/engine/api.py` (`CheckReport`,
  `analysis_settings`, `effective_min_severity`), `sources/engine/outcome.py:counts_toward_failure` (`score.py`,
  `snapshot.py`) and `sources/engine/incremental.py:PlanSigner`; it never runs `check_project`.
- `sources/subcommands/stats/` and `sources/subcommands/score/` import no `engine` module: `stats` and `score` read
  the snapshot of the last full `check` (`sources/insights/snapshot.py:read_snapshot`) and never analyse.
- `setup` MUST NOT import `engine` for `doctor` and `info` (plan 16 §5): no analysis runs there. Its imports of
  `fixers` (`journal.py`), `insights` (`store.py`), `integrations`, `rules` (`catalog.py`) and `utils` sit inside the
  check functions, and none of them loads an `engine` module. `subcommands` (`doctor`, `info`, `init`) and
  `ui/backend` import `setup`.
- `sources/setup/project_init.py:validated_config` imports `sources/engine/plan.py:build_plan` (function-level) to
  bind the configuration a preset renders: selection and binding only, no analysis (plan 16, SETUP-36).
- Only `sources/subcommands/ui/handler.py:run_ui` imports `sources.ui` (function-level, after the Textual check), so
  no other command loads Textual. No package other than `subcommands` imports `ui`.
- `sources/ui/` calls JCCS logic through `sources/ui/backend/` (one object per area,
  `sources/ui/backend/__init__.py:Backend`), which tests replace with fakes. The logic it shares with the commands
  lives in domain packages (UIJ-07, `devs/docs/sources/subcommands.md` §1); the backend imports the public helpers of
  the `check`, `doctor`, `watch`, `test`, `update` and `format` handlers for the rest.
- No package imports `application`, except `ui`: the console runs `sources/application.py:main` in process
  (`sources/ui/console/runner.py`) and the backend prints job errors with `report_error`.
- A subcommand package MUST NOT import another subcommand package. Shared helpers live in a domain package:
  `--paths` and `info --config-path` both use `sources/configs/project.py:project_paths`.

## 3. Lazy imports

Commands that do not scan (`--help`, `--version`, `--paths`, `--completion`, `info`) never import the engine or the
styling library (plan 01, P8). `--paths` reads the built-in rules directory from
`sources/constants.py:BUILTIN_RULES_DIRECTORY`; the `info` summary loads the rule catalog, not the engine.

| Mechanism                                      | Effect                                                               |
|------------------------------------------------|----------------------------------------------------------------------|
| `sources/subcommands/registry.py:COMMANDS`     | `"name": "module:Class"` strings, imported by `load_command`         |
| `<Command>.run` in each `command.py`           | Imports its `handler` inside `run`                                   |
| `sources/application.py:main`                  | Imports `sources/subcommands/runner.py:dispatch` inside the function |
| `sources/application.py:report_error`          | Imports `sources/outputs/terminal/style.py:Style` on error only      |
| `sources/subcommands/info/handler.py:_Painter` | Imports `Style` only when colours are on                             |
| `sources/subcommands/test/handler.py:_cases`   | Loads `tests.__main__` only when the filter can select `jartest/`    |
| `sources/subcommands/ui/handler.py:run_ui`     | Imports `sources.ui` and Textual only when `jccs ui` runs            |

`tests/JT/APPLICATION/JT_APPLICATION_JCCS_Info.py:JT_info_startup` checks that `info --plain` loads neither
`sources.engine` nor `jarbin_toolkit_console`.

## 4. Data flow of jccs check

```text
argv
 -> application.main
 -> cli.parser.ArgumentParser.parse                       ParsedArguments
 -> subcommands.runner.dispatch -> registry.load_command("check")
 -> subcommands.check.handler.run_check
      read_settings, read_options                         CheckSettings, CheckOptions
      (integrations.git.repository.changed_files)         --changed-only, --changed-lines
 -> engine.api.check_project
      configs.project.find_project_root, ensure_project_directory
      addons.project.load_project                         ProjectConfig (two phases), AddonSet
      addons.project.checked_languages                    CheckedLanguages (exit 4: none left)
      rules.catalog.RuleCatalog.load                      built-in and addon rulesets, custom rules
      engine.plan.with_ruleset_flags                      --ruleset over [rulesets]
      engine.plan.build_plan                              ActivePlan (one ruleset per language)
      engine.api.resolve_cache_directory                  cache directory or None
      engine.scanner.discover_files, load_files           file contents (cache directory excluded)
      engine.incremental.open_cache                       cache.store.CacheStore or None
      engine.incremental.load_project                     ProjectContext from cached names and facts
        or analysis.project.build_project_context         ProjectContext (no cache)
          languages.kinds.assign_kind                     kind and language of every file
          AddonSet.languages or VANILLA_LANGUAGES         frontends of C, Make and addons, ProjectContext.languages
      engine.incremental.run_with_cache                   RunResult, cached files reused
        or engine.runner.run_plan                         RunResult (diagnostics with fingerprints)
      cache.store.CacheStore.close                        one write transaction, pruning
      engine.outcome.describe_outcome                     Outcome
    <- CheckReport
 -> (subcommands.check.fixing.run_fixes)                  --fix, --diff
      (engine.api.remember_run)                           after --fix wrote files: store final pass
 -> subcommands.check.handler.baseline_report             insights.baseline: --baseline, [jccs] baseline
 -> subcommands.check.handler.changed_lines_report        insights.changed_lines: --changed-lines
 -> subcommands.check.handler.write_run_status            insights.recorder.write_status: .JCCS/status
 -> engine.api.hide_below                                 --min-severity (outcome unchanged)
 -> subcommands.check.handler.render_check_report         outputs.registry.render_report or terminal renderer
 -> stdout or --output, then write_report_files (--report), _github_files (--ci in GitHub Actions)
 -> subcommands.check.handler._record_history             insights.store.HistoryStore.record
      (insights.snapshot.write_snapshot)                  full runs: <global directory>/projects-3/<id>.json
 -> (subcommands.check.handler.write_baseline_file)       --baseline-write: insights.baseline.write_baseline
 -> ExitCode returned to application.main
```

Other commands follow the same path up to `dispatch`, then their own handler.

## 5. Side effects

Every place where JCCS leaves the process:

| Effect             | Where                                                                                                                                                                                            |
|--------------------|--------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------|
| Network            | `sources/integrations/update/releases.py:http_fetcher` (`jccs update`, and `jccs doctor` for `install.update` with a 3 s timeout)                                                                |
| git subprocess     | `sources/utils/git.py:git_run`, the only call site of git (sanitised environment, timeout)                                                                                                       |
| Other subprocesses | `sources/integrations/update/installers.py:run_command` (pipx, uv, pip), `sources/integrations/notify/notifier.py:Notifier.send` (`notify-send`, `gdbus`)                                        |
| UI subprocesses    | `sources/ui/children.py:ChildLauncher.launch` (`jccs` child commands of `jccs ui`), `sources/ui/backend/system.py` (child on a pty), `$VISUAL`/`$EDITOR` from `sources/ui/tabs/projects/pane.py` |
| UI live hook       | `sources/ui/backend/live.py` (`/bin/sh -c <hook>` of the live mode, killed on request)                                                                                                           |
| Watch hook         | `sources/watch/session.py:WatchSession._hook` (`/bin/sh -c <--on-change command>`, the only shell JCCS starts, no timeout)                                                                       |
| Source rewrites    | `sources/fixers/writer.py:replace_file` (`--fix`, `--rollback`, `jccs format`)                                                                                                                   |
| Report files       | `sources/outputs/report.py:write_atomically` (`--output`, `--report`; mode `0666 & ~umask`, or the mode of the replaced file)                                                                    |
| Result cache       | `sources/cache/store.py:CacheStore` (`<cache directory>/cache.sqlite`, default `.JCCS/cache/`), opened by `sources/engine/incremental.py:open_cache`                                             |
| Project state      | `sources/configs/project.py:ensure_project_directory`, `sources/utils/logging.py:RunLog`, `sources/fixers/journal.py:create_journal`, `sources/configs/custom_rules.py` (custom rules)           |
| Config edits       | `sources/configs/editor.py:edit_config_file` (`jccs rule`, settings writes of `jccs ui`)                                                                                                         |
| UI state           | `sources/ui/state.py` (`<global directory>/ui/state.json`), `sources/ui/console/runner.py` (`<global directory>/ui/console-history`)                                                             |
| Prompt status      | `sources/insights/recorder.py:write_status` (`.JCCS/status`), called by `sources/subcommands/check/handler.py:write_run_status` (`check`, each `watch` run)                                      |
| History store      | `sources/insights/store.py:HistoryStore` (`<global directory>/history-3.sqlite`, 0600), written by `sources/subcommands/check/handler.py:_record_history` and `history --forget`                 |
| Run snapshot       | `sources/insights/snapshot.py:write_snapshot` (`<global directory>/projects-3/<id>.json`, 0600), called by `_record_history` for full runs; `delete_snapshots` by `history --forget`             |
| User state         | `sources/integrations/update/state.py:save_state`, `sources/integrations/update/installers.py:_install_release`                                                                                  |
| CI files           | `sources/integrations/ci/github.py:write_github_files`                                                                                                                                           |
| Doctor repairs     | `sources/setup/repairs.py` and the `Repair` callables of `sources/setup/doctor.py`, run by `sources/subcommands/doctor/handler.py:apply_repairs`; log by `write_repair_log` (`<global>/logs/`)   |
| Process exit       | `sources/application.py:run`                                                                                                                                                                     |

## 6. Invariants and limits

INVARIANT: the only network access is in `sources/integrations/update/` and is reached only by `jccs update` and the
`install.update` check of `jccs doctor` (`sources/setup/doctor.py:_update_check`, skipped with `--offline`).
INVARIANT: every subprocess runs with an argument list and a timeout, never through a shell, except the `--on-change`
hook of `watch` and the hook of the live mode of `jccs ui`: the user's command through `/bin/sh -c`, without a timeout
(`sources/watch/session.py:WatchSession._hook`, `sources/ui/backend/live.py`).
LIMIT:     the child processes of `jccs ui` and the editor it opens have no timeout: the user stops them from the UI
(`sources/ui/children.py`, `sources/ui/tabs/projects/pane.py`).
INVARIANT: every git call goes through `sources/utils/git.py:git_run`, so no `GIT_*` variable of the caller reaches
git.
INVARIANT: the history store and the snapshots are created only by
`sources/insights/store.py:HistoryStore.open_writer` and `sources/insights/snapshot.py:write_snapshot`, called by a
recording `check`; readers (`history`, `stats`, `score`, `doctor`) open them read-only. `doctor --fix` only changes
the mode of the global directory, moves corrupt files aside and writes its log there.
LIMIT:     besides a recording `check`, `jccs ui` creates the global directory at start
(`sources/ui/backend/core.py`, `Path.mkdir`, not under `private_creation`), so its mode follows the umask, not
`DIRECTORY_PRIVATE_MODE`.
INVARIANT: `cli` builds help and parsing from `sources/constants.py` alone.
LIMIT:     completion also reads the built-in rule files with `configparser` and imports
`sources/explain/internal.py:INTERNAL_CODES` inside `sources/cli/completion.py:builtin_explain_codes`.
LIMIT:     `explain` and `outputs` import each other: `sources/explain/render.py` uses
`sources/outputs/terminal/style.py:Style`, and `sources/outputs/report.py` uses `sources/explain/model.py`; there is
no module-level cycle.
LIMIT:     `rules` imports `configs` (`sources/rules/loader.py` uses `sources/configs/ini.py:parse_ini`,
`sources/rules/validation.py` uses `sources/configs/custom_rules.py`); plan 01 forbids it.
LIMIT:     `rules` and `configs` import `engine` (`sources/rules/validation.py`, `sources/configs/custom_rules.py` use
`sources/engine/examples.py:run_rule_examples`); `configs` also imports `outputs` (`write_atomically`). There is no
module-level cycle.
LIMIT:     `ui` imports a few domain modules outside `sources/ui/backend/`: `sources/cli/` and
`sources/application.py:main` (console runner), `sources/engine/api.py:CheckReport` (types),
`sources/outputs/terminal/layout.py:ascii_only` (`symbols.py`) and `sources/setup/info.py:flatten`
(`tabs/system/info.py`).
LIMIT:     `ui/backend` imports subcommand handlers (`check`, `doctor`, `watch`, `test`, `update`), a package of a
higher layer than the domain.
LIMIT:     `sources/constants.py` imports leaf modules of upper packages (`sources/cli/arguments.py`,
`sources/cli/converters.py`, `sources/rules/arguments.py`, `sources/integrations/shell/symbols.py`); those modules
MUST NOT import `sources/constants.py`, which would create an import cycle.
LIMIT:     `analysis` and `languages` import each other: `sources/languages/frontend.py` uses
`sources/analysis/source.py:SourceFile`, and `sources/analysis/project.py` imports `sources/languages/registry.py`
inside `build_project_context`; `sources/languages/kinds.py` imports no `analysis` module, so there is no
module-level cycle.
LIMIT:     `languages` imports `fixers` (`sources/languages/c/frontend.py` uses `sources/fixers/verify.py`), and
`fixers` imports `languages` (`sources/fixers/engine.py` uses `Verifier`); `verify.py` imports no `languages` module.
LIMIT:     `errors` imports `analysis` (`sources/errors/control.py` uses `sources/analysis/tokens.py:Token` for
`ParseError`); `tokens.py` does not import `errors`, so there is no cycle.
LIMIT:     registries built from classes or handlers (`PRIMITIVES`, `FIXERS`, `COMMANDS`) and `AUTO_KEYWORD` stay in
their packages: moving them to `sources/constants.py` creates import cycles.
LIMIT:     `engine` and `fixers` import each other: `sources/engine/examples.py` uses `sources/fixers/engine.py`, which
uses `sources/engine/plan.py` and `sources/engine/runner.py`; there is no module-level cycle.
LIMIT:     `fixers` imports private helpers of `rules` (`sources/rules/primitives/indentation.py:_Layout`,
`sources/rules/primitives/braces.py:_required_follower`).
LIMIT:     `outputs` imports `engine` (`sources/outputs/report.py` uses `sources/engine/api.py:CheckReport`); plan 01
says `outputs` MUST NOT depend on `engine`.
LIMIT:     `outputs` imports `services` (`sources/outputs/terminal/layout.py:terminal_width` reads `COLUMNS` from
`Services.env`); the layout helpers are shared by `history` and `stats`, not used by the report renderers.
LIMIT:     `configs` imports `insights` (`sources/configs/cleanup.py` uses `sources/insights/store.py:private_creation`
and `project_id`).
LIMIT:     `utils` and `integrations` import `sources/constants.py` (version, program name); plan 01 lists `utils` as
standard library only.
LIMIT:     `selftest` imports `sources/subcommands/info/handler.py` (environment checks, schema path).
LIMIT:     plan 01 names the dispatcher `cli`; the code has it in `sources/subcommands/runner.py`.
LIMIT:     `watch` imports `subcommands` (`sources/watch/session.py` uses the public helpers of
`sources/subcommands/check/handler.py`), a domain package depending on the command layer.
LIMIT:     there is no import-linter contract; the table of section 2 is the only check.
LIMIT:     `rules` imports `fixers`, but only `sources/fixers/names.py`, which imports nothing but
`sources/registries/`: the rule loader validates `fix.kind` without loading a fixer.
INVARIANT: no module of `sources` outside `sources/addons/` imports `jccs_api`
(`JT_API_JCCS_Surface:JT_sources_never_imports_jccs_api`).
LIMIT:     `addons` and `configs` import each other, function-level only: `configs/project.py` uses
`addons/loader.py:parse_requirements`, `addons/project.py` uses `load_project_config`.
LIMIT:     `docs` is imported only by `scripts/generate_docs.py` and `jccs_api/docs.py`, never by a command.
