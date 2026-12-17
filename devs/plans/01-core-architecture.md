# 01: Core architecture

Code:    sources/
Plans:   02-cli-specification.md, 03-rule-system.md, 04-c-source-analysis.md, 05-configuration-system.md,
         13-insights.md, 14-watch-and-shell.md, 15-explanations.md, 16-project-setup.md, 17-terminal-ui.md,
         18-addon-system.md, 19-public-api.md, 20-language-frontends.md, 21-extension-registries.md
Checked: 2026-12-17
Status:  partial
Version: 2.0.0
Prefix:  ARCH-

The packages of JCCS, the dependency rules between them, the public API tiers, the life of a process and of a
`check` run, the storage locations, and how errors become exit codes.

## 1. Purpose and scope

Roadmap definition: define modules, responsibilities, dependencies, public APIs and execution lifecycle.

In scope:

- The package and module map (based on `tree.md`) and what each package owns, including the 2.2.0 packages and
  the 3.0.0 packages of the addon system (`addons`, `languages`, `registries`, and the public package `jccs_api`).
- Allowed dependency directions between packages, and how they are enforced.
- The public API surface: what is a contract, what is internal.
- The execution lifecycle of a process and of a `check` run.
- Storage locations: the project directory `.JCCS/` and the global directory `~/.JCCS-global/`.
- Cross-cutting rules: error handling, exit-code mapping, logging, I/O seams, startup cost.

Out of scope, owned by other plans: flag semantics (02-cli-specification.md), rule semantics (03-rule-system.md),
parsing (04-c-source-analysis.md), config file format (05-configuration-system.md), diagnostic model
(06-diagnostic-system.md), fixing (07-automatic-fixing.md), output formats (08-output-and-reporting.md), performance
(09-performance.md), integrations (10-integrations.md), test strategy (11-testing-and-quality-assurance.md),
packaging (12-distribution-and-maintenance.md), and the 2.2.0 features: global store and history (13-insights.md),
`watch` and `prompt` (14-watch-and-shell.md), `explain` (15-explanations.md), `init` and `doctor`
(16-project-setup.md), `ui` (17-terminal-ui.md), and the 3.0.0 addon system: addons (18-addon-system.md), the public
API `jccs_api` (19-public-api.md), language frontends (20-language-frontends.md), qualified registries
(21-extension-registries.md).

## 2. Inputs reviewed

- `tree.md`: repository layout (`sources/` with `cli`, `subcommands`, `engine`, `rules`, `diagnostics`, `configs`,
  `fixers`, `integrations`, `outputs`, `utils`, `errors`).
- `flags.md`: a global surface plus the subcommands. Adding or changing a subcommand MUST be a local change.
- Legacy sources (flag system and helper), mined for lessons in section 11.
- Product constraints: two audiences (developer, CI/CD); rules and config live in `.ini` files; no backward
  compatibility with the legacy tool.
- The shared 2.2.0 specification: nine new subcommands (`watch`, `explain`, `stats`, `score`, `history`, `doctor`,
  `init`, `ui`, `prompt`), the packages of its section 8, and the global directory `~/.JCCS-global/`.

## 3. Architectural principles

| ID   | Principle                      | Consequence                                                                                                                                                                                                                       |
|------|--------------------------------|-----------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------|
| `P1` | One responsibility per package | Subcommand handlers are thin; logic lives in domain packages                                                                                                                                                                      |
| `P2` | Pure core, impure edges        | `analysis`, `rules`, `diagnostics` and fix planning are pure functions of their inputs; I/O lives in `utils`, `integrations`, `outputs`, `application` and the stores                                                             |
| `P3` | Explicit data flow             | Immutable values passed explicitly; no module-level mutable state; no import-time side effects                                                                                                                                    |
| `P4` | Declarative first              | Flags, rules, config schema and formats are data from which help, docs, completion and validation are generated                                                                                                                   |
| `P5` | Deterministic by construction  | Same inputs give a byte-identical report (stable ordering; no wall-clock data in `--ci`)                                                                                                                                          |
| `P6` | Fail loud, fail typed          | Errors are exceptions from `errors/`; they become exit codes only at the process edge                                                                                                                                             |
| `P7` | Extension by registration      | Commands, rules, output formats, CI providers register through registries of the same shape; in 3.0.0 addons register languages, primitives, fixers, rules and presets in qualified registries (plans 18, 21)                     |
| `P8` | Cheap startup                  | Commands that do not scan (`--help`, `--version`, `info`, `explain`, `prompt`, `history`) never import the engine, rules parser or Textual; `--help`, `--version`, `prompt`, `history`, `update` never import addon code (ADD-05) |
| `P9` | Testable seams                 | Streams, environment and working directory are injected through a `Services` object                                                                                                                                               |

## 4. Layered module map

### 4.1 Layers

```text
                  __main__  ->  application   (entry, error -> exit code, sys.exit)
                                     |
                  cli  ->  subcommands/runner.py, subcommands/registry.py
                                     |
     subcommands/<name>/  (check rule info update test | watch explain stats score history
                           doctor init ui prompt | addons)
                                     |
       +---------+---------+---------+---------+---------+---------+---------+
       |         |         |         |         |         |         |         |
       ui      watch     setup    explain   insights   outputs  integrations selftest
       |         |         |         |         |         |         |
       +----+----+----+----+         |         |         |         |
            |         |              |         |         |         |
          engine    fixers           |         |         |         |
            |         |              |         |         |         |
          cache     rules  <---------+         |         |         |
            |         |                        |         |         |
            |       configs                    |         |         |
            |         |                        |         |         |
         analysis  diagnostics  <--------------+---------+         |
            |         |                                            |
     enums  constants  errors  utils  services  <------------------+
```

3.0.0 adds three domain packages and one public package (18-addon-system.md, 20-language-frontends.md,
21-extension-registries.md, 19-public-api.md): `languages` sits between `engine` and `analysis` (the C analysis
becomes the C frontend), `registries` sits under `rules`, `fixers` and `configs`, `addons` builds the addon set
for `engine`, `configs` and the subcommands, and `jccs_api` sits outside `sources`, above it. The edge package `docs`
holds the Markdown helpers and rule pages shared by `scripts/generate_docs.py` and `jccs_api/docs.py`.

| Layer   | Packages and modules                                                                                                                           | Role                                                                            |
|---------|------------------------------------------------------------------------------------------------------------------------------------------------|---------------------------------------------------------------------------------|
| Entry   | `application.py`, `__main__.py`                                                                                                                | Process boundary                                                                |
| Command | `cli`, `subcommands`                                                                                                                           | Parse argv, run one command                                                     |
| Front   | `ui`, `watch`, `setup`                                                                                                                         | Long-running or interactive fronts over the engine API (2.2.0)                  |
| Domain  | `engine`, `cache`, `fixers`, `rules`, `configs`, `analysis`, `diagnostics`, `explain`, `insights`, `addons`, `languages`, `registries` (3.0.0) | Check and fix projects (C, Make, addon languages); cache; explanations; history |
| Edges   | `outputs`, `integrations`, `selftest`, `docs`                                                                                                  | Serialise results, talk to git, CI, network, desktop, shells; reference pages   |
| Base    | `enums.py`, `constants.py`, `errors`, `utils`, `services.py`                                                                                   | Shared definitions                                                              |
| Public  | `jccs_api` (3.0.0, second top-level package)                                                                                                   | The only module addons import (19-public-api.md)                                |

### 4.2 Packages

| Package                   | Responsibility                                                                                                 | MAY depend on                                                                            | MUST NOT depend on                                                | Public surface                                                                             |
|---------------------------|----------------------------------------------------------------------------------------------------------------|------------------------------------------------------------------------------------------|-------------------------------------------------------------------|--------------------------------------------------------------------------------------------|
| `__main__`, `application` | Process entry; build `Services`; map exceptions to exit codes; only place that calls `sys.exit`                | `cli`, `subcommands.runner`, `errors`, `utils`                                           | domain packages directly                                          | `sources/application.py:main`, `run`                                                       |
| `cli`                     | Declarative flag and command specs, parsing, help and shell-completion generation                              | `constants`, `enums`, `errors`                                                           | `subcommands`, `engine`, `rules`, `analysis`                      | `sources/cli/parser.py:ArgumentParser`                                                     |
| `subcommands/<name>`      | `command.py` declares and registers, `handler.py` runs                                                         | every domain, front and edge package                                                     | other subcommand packages                                         | `sources/subcommands/base.py:Command`                                                      |
| `engine`                  | Orchestrates a scan: discover, plan, analyse, collect, evaluate the outcome                                    | `analysis`, `cache`, `rules`, `configs`, `diagnostics`, `utils`                          | `cli`, `subcommands`, `outputs`, fronts                           | `sources/engine/api.py:check_project`, `CheckReport`                                       |
| `analysis`                | Read, tokenise, parse and model C sources (04-c-source-analysis.md); the C frontend's internals in 3.0.0       | `enums`; `languages/model.py` (3.0.0, leaf module)                                       | every other package                                               | `sources/analysis/project.py:build_project_context`                                        |
| `cache`                   | Result cache in `.JCCS/cache/` (09-performance.md)                                                             | `constants`, `diagnostics`, `enums`, `errors`                                            | `analysis`, `engine`, `rules`, `configs`                          | `sources/cache/store.py:CacheStore`                                                        |
| `rules`                   | Rule definitions, loader, catalog, primitives (03-rule-system.md)                                              | `analysis`, `diagnostics`, `utils`                                                       | `engine`, `outputs`, `cli`, `configs`                             | `sources/rules/catalog.py:RuleCatalog`                                                     |
| `configs`                 | Discover, parse, merge, validate and edit config; presets; global config reader (2.2.0)                        | `rules` (catalog metadata), `utils`, `errors`                                            | `engine`, rule implementations                                    | `sources/configs/project.py:load_project_config`                                           |
| `diagnostics`             | `Diagnostic`, `Location`, severities, fingerprints, baseline                                                   | `enums`                                                                                  | every other package                                               | model types                                                                                |
| `fixers`                  | Collect fixes, resolve conflicts, verify, apply, journal                                                       | `analysis`, `diagnostics`, `utils`                                                       | `outputs`, `cli`                                                  | `sources/fixers/engine.py`                                                                 |
| `outputs`                 | Render a report into a format                                                                                  | `diagnostics`, `explain` (model), `utils`                                                | `engine`, `rules`                                                 | `sources/outputs/registry.py:render_report`                                                |
| `integrations`            | Git, CI detection, update, desktop notifications and shell prompt snippets (2.2.0)                             | `utils`, `errors`, `constants`                                                           | domain packages                                                   | per sub-package                                                                            |
| `explain` (2.2.0)         | Rule explanation model and text (15-explanations.md)                                                           | `rules`, `configs`, `diagnostics`, `utils`                                               | `engine`, `outputs`, fronts                                       | explanation model                                                                          |
| `insights` (2.2.0)        | Global store, run recording, score, stats, badge (13-insights.md)                                              | `diagnostics`, `utils`, `errors`, `constants`, `enums`                                   | `engine`, `outputs`, fronts                                       | store, recorder, score                                                                     |
| `watch` (2.2.0)           | Change detection and the watch loop (14-watch-and-shell.md)                                                    | `engine` (API only), `insights`, `integrations.notify`, `utils`                          | `outputs`, `subcommands`, `ui`                                    | poller, loop                                                                               |
| `setup` (2.2.0)           | Presets, `init` wizard, `doctor` checks (16-project-setup.md)                                                  | `configs`, `cache`, `insights`, `integrations`, `cli.completion`, `utils`                | `engine`, `ui`, `subcommands`                                     | init, doctor checks                                                                        |
| `ui` (2.2.0)              | Textual application (17-terminal-ui.md)                                                                        | `engine` (API only), `fixers`, `configs`, `rules`, `explain`, `insights`, `watch.poller` | `subcommands`, `cli`; nothing imports `ui` but `subcommands/ui`   | Textual app                                                                                |
| `addons` (3.0.0)          | Discover entry points, validate manifests, build the `AddonSet`, fixture addons for tests (18-addon-system.md) | `jccs_api`, `registries`, `languages`, `configs`, `errors`, `utils`                      | `engine`, `outputs`, `cli`, `subcommands`, fronts                 | `sources/addons/loader.py:load_addons`, `sources/addons/addon_set.py:AddonSet`             |
| `languages` (3.0.0)       | File kinds, language assignment, generic analysis model, C and Make frontends (20-language-frontends.md)       | `analysis`, `enums`, `errors`                                                            | `engine`, `rules`, `configs`, `outputs`, `cli`                    | `sources/languages/kinds.py:assign_kind`, `sources/languages/frontend.py:LanguageFrontend` |
| `registries` (3.0.0)      | Generic registry keyed by qualified names (21-extension-registries.md)                                         | `errors`                                                                                 | every other package                                               | `sources/registries/registry.py:Registry`                                                  |
| `jccs_api` (3.0.0)        | Public API for addons: re-exports and narrow views over `sources` (19-public-api.md)                           | `sources` (any package it re-exports)                                                    | nothing in `sources` imports it except `sources/addons/` (API-03) | every name in `__all__` (API-S1)                                                           |
| `selftest`                | Packaged self-test cases for `jccs test`                                                                       | domain packages, `outputs`, `services`                                                   | -                                                                 | `sources/selftest/cases.py`                                                                |
| `docs` (3.0.0)            | Markdown helpers and rule reference pages for `make docs` and addon docs (18-addon-system.md §13)              | `rules`, `explain`, `constants`, `enums`, `errors`                                       | -                                                                 | `sources/docs/rules.py`                                                                    |
| `utils`, `errors`         | Filesystem, git, logging, schema helpers; exception hierarchy                                                  | standard library, `constants`, `enums`, jarbin toolkit                                   | every package above                                               | -                                                                                          |

### 4.3 Boundary rules

- `outputs` is pure serialisation: data in, text or bytes out. `integrations/ci` is environment interaction (detect
  GitHub Actions, write `$GITHUB_STEP_SUMMARY`). A `--format github` renderer lives in `outputs`; deciding to write a
  step summary lives in `integrations/ci`.
- `configs` needs rule metadata (argument names and types) to validate config; `rules` MUST NOT import `configs`.
  `sources/rules/catalog.py:RuleCatalog` is the metadata-only catalog: `configs` consumes it, and `engine` binds the
  project config and the catalog into the active plan (`sources/engine/plan.py:build_plan`).
- Logging (execution trace) and reporting (findings) are separate. Logs go through `sources/utils/logging.py:RunLog`;
  findings only through `CheckReport` to `outputs`.
- Fronts (`ui`, `watch`) call `sources/engine/api.py:check_project` in-process and never parse CLI output. `engine`
  never imports a front.
- `ui` writes only through the code paths the CLI commands use (rule operations, fix engine, config writer), so the
  CLI invariants (journal, validation) hold.
- `insights` receives plain records built by the `check` handler from `CheckReport`; it MUST NOT import `engine`
  (today it does: LIMIT in section 14).
- `explain` builds a pure model from a rule definition and the effective config; `outputs` renders it for
  `check --explain`, `subcommands/explain` renders it for `jccs explain`.

## 5. Dependency enforcement

- The table of section 4.2 SHOULD be encoded as `import-linter` contracts (layers and forbidden imports) and run in
  CI (11-testing-and-quality-assurance.md). Today the import table of `devs/docs/architecture.md` §2, regenerated by
  a shell command, is the only check.
- Third-party dependency policy: standard library first. Every new runtime dependency needs a short decision record
  (what, why, size, licence, platform wheels). Runtime dependencies today: `jarbin-toolkit-error`,
  `jarbin-toolkit-config`, `jarbin-toolkit-time`, `jarbin-toolkit-log`, `jarbin-toolkit-console` (`pyproject.toml`).
- Textual is the only 2.2.0 dependency and it is optional: extra `[ui]` (12-distribution-and-maintenance.md). Only
  `sources/ui/` imports it, and only when `jccs ui` runs.
- In-house libraries SHOULD sit behind adapters so they can be replaced without touching callers:
  `sources/outputs/terminal/style.py:Style` (console), `sources/utils/logging.py:RunLog` (log).

## 6. Storage locations

| Location                              | Owner plan                         | Holds                                                                                             | Written by                                        |
|---------------------------------------|------------------------------------|---------------------------------------------------------------------------------------------------|---------------------------------------------------|
| `<root>/.JCCS/jccs.ini`               | 05-configuration-system.md         | Project config (`.JCCS/.jccs.ini` before 3.2.0, renamed at first load)                            | `rule` writes, `init`, `ui` config writer         |
| `<root>/.JCCS/rules/`                 | 03-rule-system.md                  | Custom rules                                                                                      | `rule --create` and others                        |
| `<root>/.JCCS/logs/`                  | 01-core-architecture.md            | Run logs                                                                                          | `sources/utils/logging.py:RunLog`                 |
| `<root>/.JCCS/cache/`                 | 09-performance.md                  | SQLite result cache (2.1.0)                                                                       | `sources/cache/store.py:CacheStore`               |
| `<root>/.JCCS/fix-journal/`           | 07-automatic-fixing.md             | Originals of fixed files                                                                          | `sources/fixers/journal.py:create_journal`        |
| `<root>/.JCCS/status`                 | 14-watch-and-shell.md              | One-line prompt status (2.2.0)                                                                    | `check` on disk (13 §4.6), `watch`, `ui`          |
| `~/.JCCS-global/config.ini`           | 05-configuration-system.md         | User defaults (display and personal keys only) (2.2.0)                                            | the user, `doctor --fix` never edits it           |
| `~/.JCCS-global/history-3.sqlite`     | 13-insights.md                     | Project registry and run summaries (2.2.0; `history.sqlite` before 3.0.0)                         | `sources/insights/store.py:HistoryStore`          |
| `~/.JCCS-global/projects-3/<id>.json` | 13-insights.md                     | Last full result of each project, read by `stats`, `score`, `--since-last`, `ui` (2.2.0, 13 §4.4) | `sources/insights/snapshot.py:write_snapshot`     |
| `~/.JCCS-global/logs/`                | 13-insights.md                     | Logs of commands without a project (`doctor --fix`, `ui` launcher) (2.2.0)                        | `doctor --fix`, `ui`                              |
| `~/.JCCS-global/backups/`             | 05-configuration-system.md         | `--clean-all` backups of `.JCCS` (2.2.0)                                                          | `sources/configs/cleanup.py:backup_project`       |
| `~/.JCCS-global/presets/`             | 16-project-setup.md                | Presets of the user, read by `init` (2.2.0)                                                       | the user                                          |
| `~/.JCCS-global/ui/`                  | 17-terminal-ui.md                  | UI state and console history (2.2.0)                                                              | `sources/ui/state.py:UiState`                     |
| `$XDG_STATE_HOME/jccs/update.json`    | 12-distribution-and-maintenance.md | Update check state                                                                                | `sources/integrations/update/state.py:save_state` |

- The global directory is `$HOME/.JCCS-global/`, or `$JCCS_GLOBAL_DIR` when set. It MUST be created on first need
  with mode `0700`, and MUST NOT be created by read-only commands (`explain`, `prompt --status`, `doctor` without
  `--fix`, `history` reading).
- The project directory stays the only place for state that changes the verdict. Verdict keys (`fail_on`,
  `max_errors`, rules) are project-only (05-configuration-system.md).
- A corrupt or unreadable global store MUST NOT fail a `check`: warning on stderr, history not recorded, exit code
  unchanged (13-insights.md).

## 7. Public APIs

### 7.1 Tiers

| Tier                    | What                                                                                                                                                                                                                | Stability promise                                                                                             |
|-------------------------|---------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------|---------------------------------------------------------------------------------------------------------------|
| 1, contract             | CLI (commands, flags, exit codes), report schemas (`json`, SARIF subset, 2.2.0 JSON outputs), config and rule file formats, rule IDs, `info --json`; in 3.0.0 the `jccs_api` surface and the addon manifest (API 1) | SemVer (12-distribution-and-maintenance.md); `jccs_api` by `API_VERSION`/`API_REVISION` (19-public-api.md §3) |
| 2, documented, unstable | Python types needed by rule authors and fronts (`sources/rules/definition.py`, `sources/diagnostics/model.py`, `sources/engine/api.py`); addons never use them, they use `jccs_api`                                 | MAY change in minor releases, with changelog notes                                                            |
| 3, internal             | Everything else                                                                                                                                                                                                     | No promise                                                                                                    |

### 7.2 Key types

| Symbol                                       | Role                                                                                                                    |
|----------------------------------------------|-------------------------------------------------------------------------------------------------------------------------|
| `sources/enums.py:ExitCode`                  | Every exit code (section 9)                                                                                             |
| `sources/cli/arguments.py`                   | `FlagSpec`, `CommandSpec`: declarative specs; `sources/constants.py` holds the instances                                |
| `sources/cli/context.py:ParsedArguments`     | Result of parsing, handed to the command                                                                                |
| `sources/subcommands/base.py:Command`        | `run(arguments, services) -> ExitCode`                                                                                  |
| `sources/subcommands/registry.py:COMMANDS`   | `"name": "module:Class"`, imported lazily by `load_command`                                                             |
| `sources/rules/primitives/base.py:Primitive` | `run(run) -> Iterator[Finding]` (03-rule-system.md §7)                                                                  |
| `sources/engine/api.py:check_project`        | `check_project(start, options) -> CheckReport`; the engine API used by `check` and fronts                               |
| `sources/outputs/registry.py:render_report`  | `render_report(view, report_format, options) -> str`                                                                    |
| `sources/services.py:Services`               | Injected seams: `stdin`, `stdout`, `stderr`, `env`, `cwd`; `addon_candidates` in 3.0.0 (ADD-15)                         |
| `jccs_api/frontend.py:LanguageFrontend`      | One language: `analyse` a file into a `Unit`, optional hints, facts, index, verifier (3.0.0)                            |
| `sources/addons/addon_set.py:AddonSet`       | Loaded addons of a project, built by `sources/addons/project.py:load_project` from the candidates of `Services` (3.0.0) |
| `sources/registries/registry.py:Registry`    | Qualified registry of primitives, fixers, rules, presets, error codes (3.0.0)                                           |

`Services` holds no filesystem, git or clock seam: git goes through `sources/utils/git.py:git_run`, files through
the standard library. A clock seam for `watch` and history timestamps (fake clock in tests,
11-testing-and-quality-assurance.md) is decided and not built: `sources/watch/session.py` reads `time.time` and
`time.monotonic` (TODO in section 14).

## 8. Execution lifecycle

### 8.1 Process lifecycle (all commands)

1. `__main__` calls `sources/application.py:run`, which calls `main(argv)`.
2. `main` builds `Services` from the process and parses argv with `sources/cli/parser.py:ArgumentParser`.
3. `sources/subcommands/runner.py:dispatch` resolves the subcommand through the registry and calls `Command.run`.
4. `Command.run` returns an `ExitCode` or raises a `JccsError` subclass.
5. `application` turns the result into an integer, flushes log and output sinks, then calls `sys.exit` exactly once.
   `KeyboardInterrupt` becomes `ExitCode.INTERRUPTED` after flushing partial results, except in `watch` and `ui`,
   whose handlers treat Ctrl-C as the normal stop and return `ExitCode.OK`.

### 8.2 check pipeline

| ID  | Phase                                                                                                                                                       | Owner                                                              | Produces                    | Failure -> exit                                         |
|-----|-------------------------------------------------------------------------------------------------------------------------------------------------------------|--------------------------------------------------------------------|-----------------------------|---------------------------------------------------------|
| 1   | Bootstrap                                                                                                                                                   | `application`                                                      | `Services`                  | 1                                                       |
| 2   | Parse and validate the command line                                                                                                                         | `cli`, `subcommands/check/handler.py`                              | `CheckOptions`              | 2                                                       |
| 3   | Find the project root, create `.JCCS/` when absent, load the project config; 3.0.0: phase 1 (`[jccs]`, `[addons]`), load the `AddonSet`, phase 2 (the rest) | `configs/project.py`, `addons/loader.py`                           | `ProjectConfig`, `AddonSet` | 3 (config, broken addon), 4 (filesystem, missing addon) |
| 4   | Load the rule catalog (built-in, addon and custom rules; 3.0.0: registries)                                                                                 | `rules/catalog.py`, `registries`                                   | `RuleCatalog`               | 3                                                       |
| 5   | Bind: select active rules, apply `--only` and overrides, validate arguments                                                                                 | `engine/plan.py`                                                   | `ActivePlan`                | 2 (CLI selector), 3 (config)                            |
| 6   | Discover and load files (include, exclude, gitignore, changed files, stdin list)                                                                            | `engine/scanner.py`                                                | file contents               | 4                                                       |
| 7   | Open the cache; assign each file a language (3.0.0); build the project context, one `LanguageContext` per checked language, reusing cached facts            | `engine/incremental.py`, `languages`, `analysis/project.py`        | `ProjectContext`            | per-file faults become `jccs/*` diagnostics             |
| 8   | Run the checks, reusing cached results of unchanged files                                                                                                   | `engine/runner.py`, `engine/incremental.py`                        | `RunResult`                 | a crashed check gives `jccs/internal-error`, exit 1     |
| 9   | Close the cache (one write transaction, pruning)                                                                                                            | `cache/store.py`                                                   | -                           | cache errors never fail the run                         |
| 10  | Evaluate the outcome: threshold, error budget, heuristics, `--exit-zero`                                                                                    | `engine/outcome.py`                                                | `Outcome`, exit code        | -                                                       |
| 11  | Optional fix pass, outcome recomputed on the fixed files                                                                                                    | `subcommands/check/fixing.py`, `fixers`                            | fix records                 | 4 (write failure)                                       |
| 12  | Record the run, write `.JCCS/status` and `projects-3/<id>.json` (2.2.0)                                                                                     | `insights/recorder.py`, `insights/snapshot.py`                     | history row, snapshot       | never changes the exit code                             |
| 13  | Display pipeline: `--min-severity`, `--since-last`, `--group-by`, `--top`, `--explain`                                                                      | `engine/api.py:hide_below`, `outputs` (08-output-and-reporting.md) | report view                 | -                                                       |
| 14  | Render and write outputs (`-o`, `--report`, CI files), flush the log                                                                                        | `outputs`, `integrations/ci`                                       | stdout, files               | 4                                                       |
| 15  | Exit                                                                                                                                                        | `application`                                                      | process exit                | -                                                       |

The exit code is decided at phase 10 (or 11 after `--fix`), before the display pipeline; display flags, history and
the global directory never change it.

### 8.3 Other subcommands

| Command   | Packages used                                                                       | Engine                   | Writes                                                       |
|-----------|-------------------------------------------------------------------------------------|--------------------------|--------------------------------------------------------------|
| `rule`    | `rules`, `configs`, `engine/examples.py` and `engine/plan.py` (`--validate`)        | examples and plan only   | `jccs.ini`, `.JCCS/rules/`                                   |
| `info`    | `constants`, `rules` catalog for some flags                                         | no                       | nothing                                                      |
| `update`  | `integrations/update`, `utils`; only network access                                 | no                       | installed package, update state                              |
| `test`    | `selftest`                                                                          | yes                      | temporary directories                                        |
| `watch`   | `watch`, `engine` API, `insights` (status), `integrations/notify`                   | yes                      | `.JCCS/status`, `--report` file; never history               |
| `explain` | `explain`, `rules`, `configs`                                                       | no                       | nothing                                                      |
| `stats`   | `insights` (snapshot of the last full `check`)                                      | no                       | nothing                                                      |
| `score`   | `insights` (snapshot of the last full `check`), `insights/badge.py`                 | no                       | `--badge` file                                               |
| `history` | `insights`                                                                          | no                       | only with `--forget`                                         |
| `doctor`  | `setup`, `cli/completion.py`, `cache`, `insights`, `integrations`                   | plan only                | only with `--fix` (an installer only after its own question) |
| `init`    | `setup`, `configs/presets/`, `integrations` (git hooks, shell)                      | no                       | `.JCCS/`, hooks, `.gitignore`, completion file               |
| `ui`      | `ui` (Textual), `engine` API, `fixers`, `configs`, `insights`                       | yes                      | through CLI code paths only                                  |
| `prompt`  | `integrations/shell`, `.JCCS/status` reader                                         | no                       | nothing                                                      |
| `addons`  | `addons` (manifests; full load with `--check`; shipped tests with `--test`) (3.0.0) | examples only (`--test`) | nothing (`--test -o` report file)                            |

### 8.4 Error propagation

- `sources/errors/base.py:JccsError` is the base class (it derives from the jarbin toolkit `JException`). Its
  families are `UsageError` (exit 2), `ConfigError` (exit 3), `ProjectEnvironmentError` (exit 4) and
  `InternalError` (exit 1), each with subclasses. Each error carries its exit code, a user message and an optional
  hint.
- Each family lives in its own file of `sources/errors/` (`usage.py`, `config.py`, `environment.py`, `internal.py`);
  exceptions used only for control flow, never shown to the user, live in `sources/errors/control.py`.
- Library code raises; it never prints and never exits. `sources/application.py:report_error` is the single
  translator (message to stderr, log entry, exit code).
- Per-file failures (unreadable file, encoding problem, rule crash) are data, not control flow: they become `jccs/*`
  diagnostics (06-diagnostic-system.md), so one bad file cannot hide the results of the rest of the project.
- Global store failures are warnings, never errors, for `check` and `watch`; they are errors (exit 4) for `history`,
  `stats` and `score` (a missing or unreadable snapshot); an unusable store only removes the `score` trend
  (13-insights.md).

## 9. Exit codes

| Code  | `ExitCode` member  | Meaning                                                                 |
|-------|--------------------|-------------------------------------------------------------------------|
| `0`   | `OK`               | Run completed, nothing blocking                                         |
| `1`   | `INTERNAL`         | Internal failure, crashed check                                         |
| `2`   | `USAGE`            | Invalid command line, refused flag combination                          |
| `3`   | `CONFIG`           | Invalid config or rule file                                             |
| `4`   | `ENVIRONMENT`      | Filesystem, git, network, missing dependency                            |
| `5`   | `TIMEOUT`          | `check --timeout` budget reached (3.6.0)                                |
| `10`  | `UPDATE_AVAILABLE` | `update --check` found a newer version (10 to 19: command-specific)     |
| `84`  | `FINDINGS`         | Coding-style violations found (Epitech convention)                      |
| `130` | `INTERRUPTED`      | Interrupted by the user                                                 |

Use by the 2.2.0 subcommands (02-cli-specification.md holds the full matrix):

| Command   | `0`             | `2`                                                  | `3`                                                               | `4`                                                 | `84`                    |
|-----------|-----------------|------------------------------------------------------|-------------------------------------------------------------------|-----------------------------------------------------|-------------------------|
| `watch`   | stopped by user | usage                                                | config (start)                                                    | root or environment (start)                         | never                   |
| `explain` | shown           | usage, unknown code                                  | -                                                                 | -                                                   | never                   |
| `stats`   | shown           | usage                                                | -                                                                 | no recorded check, store, environment               | never                   |
| `score`   | shown           | usage                                                | -                                                                 | no recorded check, snapshot, badge                  | `--fail-under` not met  |
| `history` | shown           | usage                                                | -                                                                 | store unreadable                                    | never                   |
| `doctor`  | no error        | usage                                                | -                                                                 | at least one error                                  | never                   |
| `init`    | created         | usage, unknown preset, edited config with `--preset` | invalid preset                                                    | not a git tree for hooks, foreign hook, write error | never                   |
| `ui`      | quit            | usage, no TTY, `TERM` unset or `dumb`                | - (an invalid config opens Project > Configuration, ui/10 UIE-04) | Textual missing, `-c` file missing                  | never                   |
| `prompt`  | printed         | usage                                                | -                                                                 | -                                                   | never                   |
| `addons`  | shown           | usage, unknown addon, addons disabled                | broken addon (`--check`), invalid project config                  | project config unreadable                           | failing test (`--test`) |

In 3.0.0 every command that loads the addons of a project exits 4 when an enabled addon is missing or out of range
(ADD-18) and 3 when an enabled addon is invalid (`AddonLoadError`, 18-addon-system.md §9.2).

All of them exit 1 on an internal error, and 130 on Ctrl-C except `watch` and `ui` (0).

## 10. Amendments to tree.md

| ID   | Amendment                                                                                                                                                                                                                                           | State                                                                                                                                                                    |
|------|-----------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------|--------------------------------------------------------------------------------------------------------------------------------------------------------------------------|
| `1`  | Add `sources/analysis/`; remove `engine/parser.py`                                                                                                                                                                                                  | Done: `source.py`, `lexer.py`, `tokens.py`, `directives.py`, `syntax.py`, `parser.py`, `unit.py`, `facts.py`, `project.py`                                               |
| `2`  | Add `engine/plan.py` (rules and layers) and `engine/outcome.py` (threshold, budget)                                                                                                                                                                 | Done                                                                                                                                                                     |
| `3`  | Add `errors/exit_codes.py`                                                                                                                                                                                                                          | Replaced: `ExitCode` lives in `sources/enums.py`                                                                                                                         |
| `4`  | Add `rules/catalog.py`                                                                                                                                                                                                                              | Done                                                                                                                                                                     |
| `5`  | Add `configs/ini.py` and `configs/presets/*.ini`                                                                                                                                                                                                    | Done: `ini.py`; presets `epitech.ini` (default of `init`), `gnu.ini`, `linux.ini`                                                                                        |
| `6`  | Add `diagnostics/baseline.py`, `diagnostics/fingerprint.py`                                                                                                                                                                                         | `fingerprint.py` done; baseline not built (`--baseline` refused)                                                                                                         |
| `7`  | Add `fixers/verify.py`, `fixers/journal.py`                                                                                                                                                                                                         | Done                                                                                                                                                                     |
| `8`  | Expand `outputs/` to `terminal/`, `json/`, `junit/`, `sarif/`, `github/`, `html/`                                                                                                                                                                   | Done                                                                                                                                                                     |
| `9`  | Add `sources/services.py`                                                                                                                                                                                                                           | Done                                                                                                                                                                     |
| `10` | Add `sources/selftest/` (`tests/` is not in the wheel, `jccs test` needs a packaged suite)                                                                                                                                                          | Done                                                                                                                                                                     |
| `11` | Generate the flag and rule references instead of writing them                                                                                                                                                                                       | Done: `make docs` writes `docs/reference/flags.md`, `docs/reference/cli/`, `docs/reference/rules/`                                                                       |
| `12` | Add `benchmarks/` and `.github/workflows/`                                                                                                                                                                                                          | `.github/workflows/` done (`codeql`, `tests`, `tests-addons`, `tests-doctor-install`, `notify-profile`); `benchmarks/` not built: `scripts/bench_check.py` times `check` |
| `13` | Add `sources/py.typed`                                                                                                                                                                                                                              | Not done (`jccs_api/py.typed` exists)                                                                                                                                    |
| `14` | Add `sources/cache/` (2.1.0)                                                                                                                                                                                                                        | Done                                                                                                                                                                     |
| `15` | Add the 2.2.0 packages: `insights/`, `watch/`, `explain/`, `setup/`, `ui/`, `integrations/notify/`, `integrations/shell/`, `configs/presets/`, `configs/global_config.py`, `subcommands/<watch,explain,stats,score,history,doctor,init,ui,prompt>/` | Done; the global config reader is `sources/configs/project.py:load_global_config`, no `configs/global_config.py`                                                         |
| `16` | Add the 3.0.0 packages: `jccs_api/`, `sources/addons/`, `sources/languages/`, `sources/registries/`, `sources/errors/addons.py`, `subcommands/addons/`, `addons/jccs-sample/`                                                                       | Done; `addons/` also holds `jccs-cpp`, `jccs-python` and `jccs-typescript`                                                                                               |

## 11. Lessons from the legacy code

| Observation in legacy sources                                                                                                         | Problem                                                       | New approach                                                     |
|---------------------------------------------------------------------------------------------------------------------------------------|---------------------------------------------------------------|------------------------------------------------------------------|
| `error()` and `log_exit()` call `exit()` deep inside flag handling                                                                    | Untestable; skips cleanup; hides control flow                 | Typed exceptions, single exit point (`ARCH-05`)                  |
| `print = Console.Console.print` rebinding and `Console.init(...)` at import time                                                      | Import side effects; slower startup; shadowing of `print`     | Console adapter created explicitly (`ARCH-04`, `ARCH-10`)        |
| Mutable `Context` modified by handlers; `ctx.rules = ctx.rules.select(pairs)`                                                         | Result depends on flag order (`-R` before or after `-S`)      | Parse to immutable arguments, resolve, then build (`ARCH-06`)    |
| `handle_json` deletes and recreates the log while parsing                                                                             | Side effects during parsing; order-dependent                  | Logging configured after parsing                                 |
| `Flag.handler: str or Callable`, built-ins special-cased by string compare in the main loop                                           | Stringly-typed dispatch                                       | `CommandSpec` plus handlers; informational actions are commands  |
| Help written twice (`print_help`, `print_usage`), already inconsistent: `-R <rule1> [rule2 ...]` versus `<CATEGORY> <RULE>` pairs     | Documentation drift                                           | Help and usage generated from the spec (`ARCH-08`)               |
| `-e` splits quoted values on spaces by hand                                                                                           | Re-implements shell behaviour; ambiguous with spaces in paths | Plain repeatable values (02-cli-specification.md)                |
| Rule arguments stored as `VAR_<name>` entries, sometimes `(value, description)` tuples                                                | Untyped, convention-based                                     | Typed `ArgumentSpec` (03-rule-system.md)                         |

## 12. Risks

| Risk                                | Impact                      | Mitigation                                                                                          |
|-------------------------------------|-----------------------------|-----------------------------------------------------------------------------------------------------|
| Over-engineering for a small tool   | Slow delivery               | Walking skeleton first (done in 2.0.0); widen one layer at a time                                   |
| Registry and spec abstractions leak | Hard to change later        | Keep protocols small; document only tier-1 contracts                                                |
| Dependency cycles reappear          | Painful refactors           | `import-linter` contracts; until then the import table of `devs/docs/architecture.md`               |
| Python startup and import cost      | Poor CLI feel, slow hooks   | Lazy imports; `JT_info_startup` checks that `info --plain` loads neither the engine nor the console |
| Fronts duplicate CLI logic          | Divergent behaviour         | `ui` and `watch` call the engine API and the CLI write paths only (section 4.3)                     |
| Optional Textual dependency         | `jccs ui` fails at run time | Import only inside `sources/ui/`; exit 4 with the install command                                   |

## 13. Decisions

| ID        | Topic                     | Decision                                                                                                                                                                              | Status      |
|-----------|---------------------------|---------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------|-------------|
| `ARCH-01` | Import name               | The wheel ships the import package `sources` (`pyproject.toml`), run as `python -m sources` or the console script `jccs` (`sources.application:run`); no `jccs` import package exists | implemented |
| `ARCH-02` | Minimum Python            | Python 3.12 (`requires-python = ">=3.12"`); Linux only                                                                                                                                | implemented |
| `ARCH-03` | Python API as a contract  | Tier model (section 7.1): CLI and schemas are the contract; the Python API is unstable                                                                                                | implemented |
| `ARCH-04` | In-house libraries        | `jarbin_toolkit_*` behind adapters                                                                                                                                                    | partial     |
| `ARCH-05` | Exit handling             | Single exit point in `sources/application.py:run`                                                                                                                                     | implemented |
| `ARCH-06` | State management          | Immutable values and `Services`                                                                                                                                                       | implemented |
| `ARCH-07` | Parsing location          | `sources/analysis/` package                                                                                                                                                           | implemented |
| `ARCH-08` | Source of truth for flags | Specs in `sources/constants.py`; help, completion and `docs/reference/` are generated                                                                                                 | implemented |
| `ARCH-09` | Dependency policy         | A decision record per runtime dependency                                                                                                                                              | accepted    |
| `ARCH-10` | Startup budget            | Lazy imports; `--version`, `--help`, `--paths`, `--completion`, `info` never load the engine                                                                                          | implemented |
| `ARCH-11` | Dispatcher location       | The dispatcher lives in `sources/subcommands/runner.py`, not in `cli`                                                                                                                 | implemented |
| `ARCH-12` | Fronts over the engine    | `ui` and `watch` call `sources/engine/api.py:check_project` in-process; `engine` never imports them                                                                                   | implemented |
| `ARCH-13` | New 2.2.0 packages        | `insights`, `watch`, `explain`, `setup`, `ui`, `integrations/notify`, `integrations/shell` with the dependency rules of section 4.2                                                   | implemented |
| `ARCH-14` | Global directory          | `~/.JCCS-global/` (override `JCCS_GLOBAL_DIR`), mode `0700`, created on first need, never by read-only commands                                                                       | implemented |
| `ARCH-15` | Optional dependency       | Textual only through the `[ui]` extra, imported only by `sources/ui/`                                                                                                                 | implemented |
| `ARCH-16` | Verdict independence      | The exit code of `check` never depends on the global directory, history or display flags                                                                                              | implemented |
| `ARCH-17` | Extension by addons       | P7 covers addons: pip distributions found through the entry point group `jccs.addons`, enabled per project (ADD-01, ADD-04); no other code-loading mechanism                          | implemented |
| `ARCH-18` | Public package            | The wheel also ships `jccs_api`, the only module addons import, a tier-1 contract versioned by `API_VERSION` (API-01, API-02); `sources` stays private and keeps its name             | implemented |
| `ARCH-19` | Language frontends        | One engine; language-specific analysis behind `LanguageFrontend` in `sources/languages/`; `sources/analysis/` becomes the C frontend's internals (LANG-01, LANG-02, LANG-10)          | implemented |
| `ARCH-20` | New 3.0.0 packages        | `addons`, `languages`, `registries` and `jccs_api` with the dependency rules of section 4.2; `sources` imports `jccs_api` only in `sources/addons/` (API-03)                          | implemented |

## 14. Invariants and limits

INVARIANT: `sources/application.py:run` is the only caller of `sys.exit`.
INVARIANT: `cli` builds help, parsing and completion from `sources/constants.py` alone (`devs/docs/architecture.md`).
INVARIANT: every git call goes through `sources/utils/git.py:git_run`.
INVARIANT: the only network access is in `sources/integrations/update/`, reached only by `jccs update` (and by
`doctor` without `--offline`, 16-project-setup.md, and the System tab of `jccs ui`, which runs `update`).
INVARIANT: `info --plain` loads neither `sources.engine` nor `jarbin_toolkit_console` (`JT_info_startup`).
INVARIANT: `explain`, `prompt`, `history` (read), `stats`, `score` without `--badge` and `doctor` without `--fix`
never write (02-cli-specification.md section 19.4; tests in 11-testing-and-quality-assurance.md).
INVARIANT: history, status file and since-last data never contain source text (13-insights.md).
INVARIANT: `--help`, `--version`, `prompt`, `history` and `update` never import addon code (18-addon-system.md,
`JT_info_startup` extended).
INVARIANT: with no addon enabled, every output and exit code is the 2.2.0 one (ADD-13, LANG-10).
INVARIANT: only `sources/addons/` imports `jccs_api` inside `sources` (API-03, `JT_sources_never_imports_jccs_api`).
LIMIT:     `rules` imports `configs` (`sources/rules/loader.py` and `rulesets.py` use
`sources/configs/ini.py:parse_ini`, `sources/rules/validation.py` reads the project config) and `engine`
(`sources/rules/validation.py` runs `sources/engine/plan.py:build_plan` and the rule examples for `rule --validate`),
which section 4.2 forbids.
LIMIT:     `sources/constants.py` holds every module-level constant used by more than one file; it imports leaf
modules of `cli`, `rules` and `integrations` (`arguments.py`, `converters.py`, `symbols.py`), which MUST NOT import it.
LIMIT:     `engine` and `fixers` import each other (`sources/engine/examples.py`, `sources/fixers/engine.py`), with no
module-level cycle.
LIMIT:     `fixers` imports private helpers of `rules` (`sources/rules/primitives/indentation.py:_Layout`,
`sources/rules/primitives/tabs.py:_TabLayout`, `sources/rules/primitives/braces.py:_required_follower`).
LIMIT:     `outputs` imports `engine` (`sources/outputs/report.py` uses `sources/engine/api.py:CheckReport`, the
renderers use `sources/engine/outcome.py`) and `rules` (`sources/rules/definition.py` for SARIF metadata), which
section 4.2 forbids.
LIMIT:     `configs` imports `engine` (`sources/configs/custom_rules.py` runs
`sources/engine/examples.py:run_rule_examples`), which section 4.2 forbids.
LIMIT:     `insights` imports `engine` (`CheckReport` in `recorder.py`, `snapshot.py`, `since_last.py`;
`sources/engine/outcome.py:counts_toward_failure` in `score.py` and `snapshot.py`; `effective_min_severity` in
`stats.py`), which sections 4.2 and 4.3 forbid.
LIMIT:     `setup` imports `engine` (`sources/setup/doctor.py` and `project_init.py` call
`sources/engine/plan.py:build_plan`) and `subcommands` (`sources/setup/doctor.py` uses
`sources/subcommands/ui/handler.py:install_command`), which section 4.2 forbids.
LIMIT:     `watch` imports `outputs` (`render_report`, `write_atomically`, `Style`) and `subcommands`
(`sources/watch/session.py` reuses the render helpers of `sources/subcommands/check/handler.py`), which section 4.2
forbids.
LIMIT:     `ui` imports `cli` (parser, completion), `application` (`report_error`, `main`) and `subcommands`
(`run_check`, `run_fixes`, the `doctor`, `update`, `test`, `watch` and `addons` handlers) to run commands in
process, which section 4.2 forbids; its checks go through `sources/subcommands/check/handler.py:run_check`, which
calls `check_project`.
LIMIT:     `addons` imports `engine` (`sources/addons/examples.py` runs the rule examples) and `subcommands`
(`sources/addons/selftest.py` uses `sources/subcommands/test/runner.py:TestCase`), which section 4.2 forbids.
LIMIT:     `subcommands/addons` imports `subcommands/test`, and `subcommands/watch` imports `subcommands/check`, which
section 4.2 forbids.
LIMIT:     `integrations` imports `addons` (`sources/integrations/update/addons.py` uses
`sources/addons/versions.py:parse_requirement`), which section 4.2 forbids.
LIMIT:     `errors` imports `analysis` (`sources/errors/control.py` uses `sources/analysis/tokens.py:Token`), which
section 4.2 forbids.
LIMIT:     `analysis` imports `languages` beyond `languages/model.py` (`assign_kind`, `VANILLA_LANGUAGES`), and
`diagnostics` imports `analysis` (`sources/diagnostics/directives.py`) and `languages`
(`sources/diagnostics/suppression.py` uses `CFrontend`), which section 4.2 forbids.
LIMIT:     `errors`, `cli/context.py`, `configs/project.py`, `outputs/terminal/progress.py` and `watch/screen.py` use
the jarbin toolkit directly, not through adapters; `subcommands/test/runner.py` imports `jarbin_toolkit_jartest`
when `jccs test` runs.
LIMIT:     the import name `sources` is generic and can clash with another installed top-level package.
LIMIT:     `explain` imports `sources/engine/plan.py` (`build_plan`, `rule_settings`) to show the effective values of a
project, and `sources/explain/render.py` renders `jccs explain` with `sources/outputs/terminal/style.py`
(15-explanations.md, EXP-17); it never imports `sources/engine/api.py`.
LIMIT:     `jccs explain` loads the rule catalog and the rules parser, against P8; it still never runs the engine.
LIMIT:     `cli` imports `sources/explain/internal.py` inside `sources/cli/completion.py:builtin_explain_codes`.
LIMIT:     an addon runs in-process with the rights of the user; JCCS does not sandbox it (18-addon-system.md §16).
TODO:      `import-linter` contracts for section 4.2 (11-testing-and-quality-assurance.md).
TODO:      clock seam in `Services` for `watch` and history timestamps (14-watch-and-shell.md, 13-insights.md).
TODO:      `sources/py.typed` (amendment 13) and `benchmarks/` (amendment 12; 12-distribution-and-maintenance.md,
09-performance.md).
TODO:      one decision record per runtime dependency (ARCH-09); `devs/docs/decisions/` does not exist yet.

## 15. Open questions

1. Should rule and engine code be importable as a library by third parties, or stay CLI-only (tier 2 or tier 1)?
   Answered for addons by ARCH-18: third parties import `jccs_api` only; `sources` stays tier 2 and 3.
2. Keep the `jarbin_toolkit_*` libraries as hard dependencies, or make terminal styling optional?
3. Should `insights` own the `.JCCS/status` writer, or should it move to `integrations/shell` next to its reader?
