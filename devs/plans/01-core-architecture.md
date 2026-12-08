# 01: Core architecture

Code:    sources/
Plans:   02-cli-specification.md, 03-rule-system.md, 04-c-source-analysis.md, 05-configuration-system.md,
         13-insights.md, 14-watch-and-shell.md, 15-explanations.md, 16-project-setup.md, 17-terminal-ui.md,
         18-addon-system.md, 19-public-api.md, 20-language-frontends.md, 21-extension-registries.md
Checked: 2026-12-08
Status:  partial
Version: 2.0.0
Prefix:  ARCH-

The packages of JCCS, the dependency rules between them, the public API tiers, the life of a process and of a
`check` run, the storage locations, and how errors become exit codes.

## 1. Purpose and scope

Roadmap definition: define modules, responsibilities, dependencies, public APIs and execution lifecycle.

In scope:

- The package and module map (based on `tree.md`) and what each package owns, including the 2.2.0 packages and
  the 2.3.0 packages of the addon system (`addons`, `languages`, `registries`, and the public package `jccs_api`).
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
(16-project-setup.md), `ui` (17-terminal-ui.md), and the 2.3.0 addon system: addons (18-addon-system.md), the public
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
| `P7` | Extension by registration      | Commands, rules, output formats, CI providers register through registries of the same shape; in 2.3.0 addons register languages, primitives, fixers, rules and presets in qualified registries (plans 18, 21)                     |
| `P8` | Cheap startup                  | Commands that do not scan (`--help`, `--version`, `info`, `explain`, `prompt`, `history`) never import the engine, rules parser or Textual; `--help`, `--version`, `prompt`, `history`, `update` never import addon code (ADD-05) |
| `P9` | Testable seams                 | Streams, environment and working directory are injected through a `Services` object                                                                                                                                               |

## 4. Layered module map

### 4.1 Layers

```text
                  __main__  ->  application   (entry, error -> exit code, sys.exit)
                                     |
                  cli  ->  subcommands/runner.py, subcommands/registry.py
                                     |
     subcommands/<name>/  (check rule info update test | watch explain stats score history doctor init ui prompt)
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

2.3.0 adds three domain packages and one public package (18-addon-system.md, 20-language-frontends.md,
21-extension-registries.md, 19-public-api.md): `languages` sits between `engine` and `analysis` (the C analysis
becomes the C frontend), `registries` sits under `rules`, `fixers` and `configs`, `addons` builds the addon set
for `engine`, `configs` and the subcommands, and `jccs_api` sits outside `sources`, above it.

| Layer   | Packages and modules                                                                                                                           | Role                                                                            |
|---------|------------------------------------------------------------------------------------------------------------------------------------------------|---------------------------------------------------------------------------------|
| Entry   | `application.py`, `__main__.py`                                                                                                                | Process boundary                                                                |
| Command | `cli`, `subcommands`                                                                                                                           | Parse argv, run one command                                                     |
| Front   | `ui`, `watch`, `setup`                                                                                                                         | Long-running or interactive fronts over the engine API (2.2.0)                  |
| Domain  | `engine`, `cache`, `fixers`, `rules`, `configs`, `analysis`, `diagnostics`, `explain`, `insights`, `addons`, `languages`, `registries` (2.3.0) | Check and fix projects (C, Make, addon languages); cache; explanations; history |
| Edges   | `outputs`, `integrations`, `selftest`                                                                                                          | Serialise results, talk to git, CI, network, desktop, shells                    |
| Base    | `enums.py`, `constants.py`, `errors`, `utils`, `services.py`                                                                                   | Shared definitions                                                              |
| Public  | `jccs_api` (2.3.0, second top-level package)                                                                                                   | The only module addons import (19-public-api.md)                                |

### 4.2 Packages

| Package                   | Responsibility                                                                                                 | MAY depend on                                                                            | MUST NOT depend on                                                | Public surface                                                    |
|---------------------------|----------------------------------------------------------------------------------------------------------------|------------------------------------------------------------------------------------------|-------------------------------------------------------------------|-------------------------------------------------------------------|
| `__main__`, `application` | Process entry; build `Services`; map exceptions to exit codes; only place that calls `sys.exit`                | `cli`, `subcommands.runner`, `errors`, `utils`                                           | domain packages directly                                          | `sources/application.py:main`, `run`                              |
| `cli`                     | Declarative flag and command specs, parsing, help and shell-completion generation                              | `constants`, `enums`, `errors`                                                           | `subcommands`, `engine`, `rules`, `analysis`                      | `sources/cli/parser.py:ArgumentParser`                            |
| `subcommands/<name>`      | `command.py` declares and registers, `handler.py` runs                                                         | every domain, front and edge package                                                     | other subcommand packages                                         | `sources/subcommands/base.py:Command`                             |
| `engine`                  | Orchestrates a scan: discover, plan, analyse, collect, evaluate the outcome                                    | `analysis`, `cache`, `rules`, `configs`, `diagnostics`, `utils`                          | `cli`, `subcommands`, `outputs`, fronts                           | `sources/engine/api.py:check_project`, `CheckReport`              |
| `analysis`                | Read, tokenise, parse and model C sources (04-c-source-analysis.md); the C frontend's internals in 2.3.0       | `enums`; `languages/model.py` (2.3.0, leaf module)                                       | every other package                                               | `sources/analysis/project.py:build_project_context`               |
| `cache`                   | Result cache in `.JCCS/cache/` (09-performance.md)                                                             | `constants`, `diagnostics`, `enums`, `errors`                                            | `analysis`, `engine`, `rules`, `configs`                          | `sources/cache/store.py:CacheStore`                               |
| `rules`                   | Rule definitions, loader, catalog, primitives (03-rule-system.md)                                              | `analysis`, `diagnostics`, `utils`                                                       | `engine`, `outputs`, `cli`, `configs`                             | `sources/rules/catalog.py:RuleCatalog`                            |
| `configs`                 | Discover, parse, merge, validate and edit config; presets; global config reader (2.2.0)                        | `rules` (catalog metadata), `utils`, `errors`                                            | `engine`, rule implementations                                    | `sources/configs/project.py:load_project_config`                  |
| `diagnostics`             | `Diagnostic`, `Location`, severities, fingerprints, baseline                                                   | `enums`                                                                                  | every other package                                               | model types                                                       |
| `fixers`                  | Collect fixes, resolve conflicts, verify, apply, journal                                                       | `analysis`, `diagnostics`, `utils`                                                       | `outputs`, `cli`                                                  | `sources/fixers/engine.py`                                        |
| `outputs`                 | Render a report into a format                                                                                  | `diagnostics`, `explain` (model), `utils`                                                | `engine`, `rules`                                                 | `sources/outputs/registry.py:render_report`                       |
| `integrations`            | Git, CI detection, update, desktop notifications and shell prompt snippets (2.2.0)                             | `utils`, `errors`, `constants`                                                           | domain packages                                                   | per sub-package                                                   |
| `explain` (2.2.0)         | Rule explanation model and text (15-explanations.md)                                                           | `rules`, `configs`, `diagnostics`, `utils`                                               | `engine`, `outputs`, fronts                                       | explanation model                                                 |
| `insights` (2.2.0)        | Global store, run recording, score, stats, badge (13-insights.md)                                              | `diagnostics`, `utils`, `errors`, `constants`, `enums`                                   | `engine`, `outputs`, fronts                                       | store, recorder, score                                            |
| `watch` (2.2.0)           | Change detection and the watch loop (14-watch-and-shell.md)                                                    | `engine` (API only), `insights`, `integrations.notify`, `utils`                          | `outputs`, `subcommands`, `ui`                                    | poller, loop                                                      |
| `setup` (2.2.0)           | Presets, `init` wizard, `doctor` checks (16-project-setup.md)                                                  | `configs`, `cache`, `insights`, `integrations`, `cli.completion`, `utils`                | `engine`, `ui`, `subcommands`                                     | init, doctor checks                                               |
| `ui` (2.2.0)              | Textual application (17-terminal-ui.md)                                                                        | `engine` (API only), `fixers`, `configs`, `rules`, `explain`, `insights`, `watch.poller` | `subcommands`, `cli`; nothing imports `ui` but `subcommands/ui`   | Textual app                                                       |
| `addons` (2.3.0)          | Discover entry points, validate manifests, build the `AddonSet`, fixture addons for tests (18-addon-system.md) | `jccs_api`, `registries`, `languages`, `configs`, `errors`, `utils`                      | `engine`, `outputs`, `cli`, `subcommands`, fronts                 | `sources/addons/loader.py:load_addons`, `AddonSet`                |
| `languages` (2.3.0)       | File kinds, language assignment, generic analysis model, C and Make frontends (20-language-frontends.md)       | `analysis`, `enums`, `errors`                                                            | `engine`, `rules`, `configs`, `outputs`, `cli`                    | `sources/languages/assign.py:assign_language`, `LanguageFrontend` |
| `registries` (2.3.0)      | Generic registry keyed by qualified names (21-extension-registries.md)                                         | `errors`                                                                                 | every other package                                               | `sources/registries/registry.py:Registry`                         |
| `jccs_api` (2.3.0)        | Public API for addons: re-exports and narrow views over `sources` (19-public-api.md)                           | `sources` (any package it re-exports)                                                    | nothing in `sources` imports it except `sources/addons/` (API-03) | every name in `__all__` (API-S1)                                  |
| `selftest`                | Packaged self-test cases for `jccs test`                                                                       | domain packages, `outputs`, `services`                                                   | -                                                                 | `sources/selftest/cases.py`                                       |
| `utils`, `errors`         | Filesystem, git, logging, schema helpers; exception hierarchy                                                  | standard library, `constants`, `enums`, jarbin toolkit                                   | every package above                                               | -                                                                 |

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
- `insights` receives plain records built by the `check` handler from `CheckReport`; it never imports `engine`.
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

| Location                            | Owner plan                         | Holds                                                                                          | Written by                                        |
|-------------------------------------|------------------------------------|------------------------------------------------------------------------------------------------|---------------------------------------------------|
| `<root>/.JCCS/.jccs.ini`            | 05-configuration-system.md         | Project config                                                                                 | `rule` writes, `init`, `ui` config writer         |
| `<root>/.JCCS/rules/`               | 03-rule-system.md                  | Custom rules                                                                                   | `rule --create` and others                        |
| `<root>/.JCCS/logs/`                | 01-core-architecture.md            | Run logs                                                                                       | `sources/utils/logging.py:RunLog`                 |
| `<root>/.JCCS/cache/`               | 09-performance.md                  | SQLite result cache (2.1.0)                                                                    | `sources/cache/store.py:CacheStore`               |
| `<root>/.JCCS/fix-journal/`         | 07-automatic-fixing.md             | Originals of fixed files                                                                       | `sources/fixers/journal.py:create_journal`        |
| `<root>/.JCCS/status`               | 14-watch-and-shell.md              | One-line prompt status (2.2.0)                                                                 | `check` on disk (13 §4.6), `watch`, `ui`          |
| `~/.JCCS-global/config.ini`         | 05-configuration-system.md         | User defaults (display and personal keys only) (2.2.0)                                         | the user, `doctor --fix` never edits it           |
| `~/.JCCS-global/history.sqlite`     | 13-insights.md                     | Project registry and run summaries (2.2.0)                                                     | `sources/insights/store.py:HistoryStore`          |
| `~/.JCCS-global/projects/<id>.json` | 13-insights.md                     | Last full result of each project, read by `stats`, `--since-last`, `ui` (2.2.0, 13 §4.4)       | `sources/insights/snapshot.py:write_snapshot`     |
| `~/.JCCS-global/logs/`              | 13-insights.md                     | Logs of commands without a project (`doctor --fix`, `ui` launcher) (2.2.0)                     | `doctor --fix`, `ui`                              |
| `$XDG_STATE_HOME/jccs/update.json`  | 12-distribution-and-maintenance.md | Update check state                                                                             | `sources/integrations/update/state.py:save_state` |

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
| 1, contract             | CLI (commands, flags, exit codes), report schemas (`json`, SARIF subset, 2.2.0 JSON outputs), config and rule file formats, rule IDs, `info --json`; in 2.3.0 the `jccs_api` surface and the addon manifest (API 1) | SemVer (12-distribution-and-maintenance.md); `jccs_api` by `API_VERSION`/`API_REVISION` (19-public-api.md §3) |
| 2, documented, unstable | Python types needed by rule authors and fronts (`sources/rules/definition.py`, `sources/diagnostics/model.py`, `sources/engine/api.py`); addons never use them, they use `jccs_api`                                 | MAY change in minor releases, with changelog notes                                                            |
| 3, internal             | Everything else                                                                                                                                                                                                     | No promise                                                                                                    |

### 7.2 Key types

| Symbol                                       | Role                                                                                         |
|----------------------------------------------|----------------------------------------------------------------------------------------------|
| `sources/enums.py:ExitCode`                  | Every exit code (section 9)                                                                  |
| `sources/cli/arguments.py`                   | `FlagSpec`, `CommandSpec`: declarative specs; `sources/constants.py` holds the instances     |
| `sources/cli/context.py:ParsedArguments`     | Result of parsing, handed to the command                                                     |
| `sources/subcommands/base.py:Command`        | `run(arguments, services) -> ExitCode`                                                       |
| `sources/subcommands/registry.py:COMMANDS`   | `"name": "module:Class"`, imported lazily by `load_command`                                  |
| `sources/rules/primitives/base.py:Primitive` | `run(run) -> Iterator[Finding]` (03-rule-system.md §7)                                       |
| `sources/engine/api.py:check_project`        | `check_project(start, options) -> CheckReport`; the engine API used by `check` and fronts    |
| `sources/outputs/registry.py:render_report`  | `render_report(view, report_format, options) -> str`                                         |
| `sources/services.py:Services`               | Injected seams: `stdin`, `stdout`, `stderr`, `env`, `cwd`; `addons` in 2.3.0 (ADD-15)        |
| `jccs_api/frontend.py:LanguageFrontend`      | One language: `analyse` a file into a `Unit`, optional hints, facts, index, verifier (2.3.0) |
| `sources/addons/loader.py:AddonSet`          | Loaded addons of a process, built once, injected through `Services` (2.3.0)                  |
| `sources/registries/registry.py:Registry`    | Qualified registry of primitives, fixers, rules, presets, error codes (2.3.0)                |

`Services` holds no filesystem, git or clock seam: git goes through `sources/utils/git.py:git_run`, files through
the standard library. 2.2.0 adds a clock seam for `watch` and history timestamps (fake clock in tests,
11-testing-and-quality-assurance.md).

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
| 3   | Find the project root, create `.JCCS/` when absent, load the project config; 2.3.0: phase 1 (`[jccs]`, `[addons]`), load the `AddonSet`, phase 2 (the rest) | `configs/project.py`, `addons/loader.py`                           | `ProjectConfig`, `AddonSet` | 3 (config, broken addon), 4 (filesystem, missing addon) |
| 4   | Load the rule catalog (built-in, addon and custom rules; 2.3.0: registries)                                                                                 | `rules/catalog.py`, `registries`                                   | `RuleCatalog`               | 3                                                       |
| 5   | Bind: select active rules, apply `--only` and overrides, validate arguments                                                                                 | `engine/plan.py`                                                   | `ActivePlan`                | 2 (CLI selector), 3 (config)                            |
| 6   | Discover and load files (include, exclude, gitignore, changed files, stdin list)                                                                            | `engine/scanner.py`                                                | file contents               | 4                                                       |
| 7   | Open the cache; assign each file a language (2.3.0); build the project context, one `LanguageContext` per checked language, reusing cached facts            | `engine/incremental.py`, `languages`, `analysis/project.py`        | `ProjectContext`            | per-file faults become `jccs/*` diagnostics             |
| 8   | Run the checks, reusing cached results of unchanged files                                                                                                   | `engine/runner.py`, `engine/incremental.py`                        | `RunResult`                 | a crashed check gives `jccs/internal-error`, exit 1     |
| 9   | Close the cache (one write transaction, pruning)                                                                                                            | `cache/store.py`                                                   | -                           | cache errors never fail the run                         |
| 10  | Evaluate the outcome: threshold, error budget, heuristics, `--exit-zero`                                                                                    | `engine/outcome.py`                                                | `Outcome`, exit code        | -                                                       |
| 11  | Optional fix pass, outcome recomputed on the fixed files                                                                                                    | `subcommands/check/fixing.py`, `fixers`                            | fix records                 | 4 (write failure)                                       |
| 12  | Record the run, write `.JCCS/status` and `projects/<id>.json` (2.2.0)                                                                                       | `insights/recorder.py`, `insights/snapshot.py`                     | history row, snapshot       | never changes the exit code                             |
| 13  | Display pipeline: `--min-severity`, `--since-last`, `--group-by`, `--top`, `--explain`                                                                      | `engine/api.py:hide_below`, `outputs` (08-output-and-reporting.md) | report view                 | -                                                       |
| 14  | Render and write outputs (`-o`, `--report`, CI files), flush the log                                                                                        | `outputs`, `integrations/ci`                                       | stdout, files               | 4                                                       |
| 15  | Exit                                                                                                                                                        | `application`                                                      | process exit                | -                                                       |

The exit code is decided at phase 10 (or 11 after `--fix`), before the display pipeline; display flags, history and
the global directory never change it.

### 8.3 Other subcommands

| Command   | Packages used                                                    | Engine | Writes                                                       |
|-----------|------------------------------------------------------------------|--------|--------------------------------------------------------------|
| `rule`    | `rules`, `configs`, `engine/examples.py` (`--validate`)          | examples only | `.jccs.ini`, `.JCCS/rules/`                           |
| `info`    | `constants`, `rules` catalog for some flags                      | no     | nothing                                                      |
| `update`  | `integrations/update`, `utils`; only network access              | no     | installed package, update state                              |
| `test`    | `selftest`                                                       | yes    | temporary directories                                        |
| `watch`   | `watch`, `engine` API, `insights` (status), `integrations/notify`| yes    | `.JCCS/status`, `--report` file; never history               |
| `explain` | `explain`, `rules`, `configs`                                    | no     | nothing                                                      |
| `stats`   | `insights` (snapshot of the last full `check`)                   | no     | nothing                                                      |
| `score`   | `insights` (snapshot of the last full `check`), `insights/badge.py` | no  | `--badge` file                                               |
| `history` | `insights`                                                       | no     | only with `--forget`                                         |
| `doctor`  | `setup`, `cli/completion.py`, `cache`, `insights`, `integrations`| no     | only with `--fix`                                            |
| `init`    | `setup`, `configs/presets/`, `integrations` (git hooks, shell)   | no     | `.JCCS/`, hooks, `.gitignore`, completion file               |
| `ui`      | `ui` (Textual), `engine` API, `fixers`, `configs`, `insights`    | yes    | through CLI code paths only                                  |
| `prompt`  | `integrations/shell`, `.JCCS/status` reader                      | no     | nothing                                                      |
| `addons`  | `addons` (manifests; full load with `--check`) (2.3.0)           | no     | nothing                                                      |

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
| `5`   | `TIMEOUT`          | Reserved; unused while `--timeout` is deferred                          |
| `10`  | `UPDATE_AVAILABLE` | `update --check` found a newer version (10 to 19: command-specific)     |
| `84`  | `FINDINGS`         | Coding-style violations found (Epitech convention)                      |
| `130` | `INTERRUPTED`      | Interrupted by the user                                                 |

Use by the 2.2.0 subcommands (02-cli-specification.md holds the full matrix):

| Command   | `0`             | `2`                        | `3`            | `4`                                    | `84`                   |
|-----------|-----------------|----------------------------|----------------|----------------------------------------|------------------------|
| `watch`   | stopped by user | usage                      | config (start) | root or environment (start)            | never                  |
| `explain` | shown           | usage, unknown code        | -              | -                                      | never                  |
| `stats`   | shown           | usage                      | -              | no recorded check, store, environment  | never                  |
| `score`   | shown           | usage                      | -              | no recorded check, snapshot, badge     | `--fail-under` not met |
| `history` | shown           | usage                      | -              | store unreadable                       | never                  |
| `doctor`  | no error        | usage                      | -              | at least one error                     | never                  |
| `init`    | created         | usage, already initialised | -              | not a git tree for hooks, write error  | never                  |
| `ui`      | quit            | usage, no TTY              | config         | Textual missing                        | never                  |
| `prompt`  | printed         | usage                      | -              | -                                      | never                  |
| `addons`  | shown           | usage, unknown addon       | broken addon (`--check`) | -                            | never                  |

In 2.3.0 every command that loads the addons of a project exits 4 when an enabled addon is missing or out of range
(ADD-18) and 3 when an enabled addon is invalid (`AddonLoadError`, 18-addon-system.md §9.2).

All of them exit 1 on an internal error, and 130 on Ctrl-C except `watch` and `ui` (0).

## 10. Amendments to tree.md

| ID   | Amendment                                                                                                                                                                                                                                           | State                                                                                                                      |
|------|-----------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------|----------------------------------------------------------------------------------------------------------------------------|
| `1`  | Add `sources/analysis/`; remove `engine/parser.py`                                                                                                                                                                                                  | Done: `source.py`, `lexer.py`, `tokens.py`, `directives.py`, `syntax.py`, `parser.py`, `unit.py`, `facts.py`, `project.py` |
| `2`  | Add `engine/plan.py` (rules and layers) and `engine/outcome.py` (threshold, budget)                                                                                                                                                                 | Done                                                                                                                       |
| `3`  | Add `errors/exit_codes.py`                                                                                                                                                                                                                          | Replaced: `ExitCode` lives in `sources/enums.py`                                                                           |
| `4`  | Add `rules/catalog.py`                                                                                                                                                                                                                              | Done                                                                                                                       |
| `5`  | Add `configs/ini.py` and `configs/presets/*.ini`                                                                                                                                                                                                    | `ini.py` done; presets come with `init` (16-project-setup.md)                                                              |
| `6`  | Add `diagnostics/baseline.py`, `diagnostics/fingerprint.py`                                                                                                                                                                                         | `fingerprint.py` done; baseline not built (`--baseline` refused)                                                           |
| `7`  | Add `fixers/verify.py`, `fixers/journal.py`                                                                                                                                                                                                         | Done                                                                                                                       |
| `8`  | Expand `outputs/` to `terminal/`, `json/`, `junit/`, `sarif/`, `github/`, `html/`                                                                                                                                                                   | Done                                                                                                                       |
| `9`  | Add `sources/services.py`                                                                                                                                                                                                                           | Done                                                                                                                       |
| `10` | Add `sources/selftest/` (`tests/` is not in the wheel, `jccs test` needs a packaged suite)                                                                                                                                                          | Done                                                                                                                       |
| `11` | Generate the flag and rule references instead of writing them                                                                                                                                                                                       | Done: `make docs` writes `docs/reference/flags.md`, `docs/reference/cli/`, `docs/reference/rules/`                         |
| `12` | Add `benchmarks/` and `.github/workflows/`                                                                                                                                                                                                          | `.github/workflows/codeql.yml` only                                                                                        |
| `13` | Add `sources/py.typed`                                                                                                                                                                                                                              | Not done                                                                                                                   |
| `14` | Add `sources/cache/` (2.1.0)                                                                                                                                                                                                                        | Done                                                                                                                       |
| `15` | Add the 2.2.0 packages: `insights/`, `watch/`, `explain/`, `setup/`, `ui/`, `integrations/notify/`, `integrations/shell/`, `configs/presets/`, `configs/global_config.py`, `subcommands/<watch,explain,stats,score,history,doctor,init,ui,prompt>/` | Accepted for 2.2.0                                                                                                         |
| `16` | Add the 2.3.0 packages: `jccs_api/`, `sources/addons/`, `sources/languages/`, `sources/registries/`, `sources/errors/addons.py`, `subcommands/addons/`, `tests/fixtures/addons/jccs-sample/`                                                        | Accepted for 2.3.0 (`tree.md`)                                                                                             |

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

| Risk                              | Impact                    | Mitigation                                                                                          |
|-----------------------------------|---------------------------|-----------------------------------------------------------------------------------------------------|
| Over-engineering for a small tool | Slow delivery             | Walking skeleton first (done in 2.0.0); widen one layer at a time                                   |
| Registry and spec abstractions leak | Hard to change later    | Keep protocols small; document only tier-1 contracts                                                |
| Dependency cycles reappear        | Painful refactors         | `import-linter` contracts; until then the import table of `devs/docs/architecture.md`               |
| Python startup and import cost    | Poor CLI feel, slow hooks | Lazy imports; `JT_info_startup` checks that `info --plain` loads neither the engine nor the console |
| Fronts duplicate CLI logic        | Divergent behaviour       | `ui` and `watch` call the engine API and the CLI write paths only (section 4.3)                     |
| Optional Textual dependency       | `jccs ui` fails at run time | Import only inside `sources/ui/`; exit 4 with the install command                                 |

## 13. Decisions

| ID        | Topic                     | Decision                                                                                                                                                                              | Status      |
|-----------|---------------------------|---------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------|-------------|
| `ARCH-01` | Import name               | The wheel ships the import package `sources` (`pyproject.toml`), run as `python -m sources` or the console script `jccs` (`sources.application:run`); no `jccs` import package exists | implemented |
| `ARCH-02` | Minimum Python            | Python 3.12 (`requires-python = ">=3.12"`); Linux only                                                                                                                                | implemented |
| `ARCH-03` | Python API as a contract  | Tier model (section 7.1): CLI and schemas are the contract; the Python API is unstable                                                                                                | accepted    |
| `ARCH-04` | In-house libraries        | `jarbin_toolkit_*` behind adapters                                                                                                                                                    | partial     |
| `ARCH-05` | Exit handling             | Single exit point in `sources/application.py:run`                                                                                                                                     | implemented |
| `ARCH-06` | State management          | Immutable values and `Services`                                                                                                                                                       | implemented |
| `ARCH-07` | Parsing location          | `sources/analysis/` package                                                                                                                                                           | implemented |
| `ARCH-08` | Source of truth for flags | Specs in `sources/constants.py`; help, completion and `docs/reference/` are generated                                                                                                 | implemented |
| `ARCH-09` | Dependency policy         | A decision record per runtime dependency                                                                                                                                              | accepted    |
| `ARCH-10` | Startup budget            | Lazy imports; `--version`, `--help`, `--paths`, `--completion`, `info` never load the engine                                                                                          | implemented |
| `ARCH-11` | Dispatcher location       | The dispatcher lives in `sources/subcommands/runner.py`, not in `cli`                                                                                                                 | implemented |
| `ARCH-12` | Fronts over the engine    | `ui` and `watch` call `sources/engine/api.py:check_project` in-process; `engine` never imports them                                                                                   | accepted    |
| `ARCH-13` | New 2.2.0 packages        | `insights`, `watch`, `explain`, `setup`, `ui`, `integrations/notify`, `integrations/shell` with the dependency rules of section 4.2                                                   | accepted    |
| `ARCH-14` | Global directory          | `~/.JCCS-global/` (override `JCCS_GLOBAL_DIR`), mode `0700`, created on first need, never by read-only commands                                                                       | accepted    |
| `ARCH-15` | Optional dependency       | Textual only through the `[ui]` extra, imported only by `sources/ui/`                                                                                                                 | accepted    |
| `ARCH-16` | Verdict independence      | The exit code of `check` never depends on the global directory, history or display flags                                                                                              | accepted    |
| `ARCH-17` | Extension by addons       | P7 covers addons: pip distributions found through the entry point group `jccs.addons`, enabled per project (ADD-01, ADD-04); no other code-loading mechanism                          | accepted    |
| `ARCH-18` | Public package            | The wheel also ships `jccs_api`, the only module addons import, a tier-1 contract versioned by `API_VERSION` (API-01, API-02); `sources` stays private and keeps its name             | accepted    |
| `ARCH-19` | Language frontends        | One engine; language-specific analysis behind `LanguageFrontend` in `sources/languages/`; `sources/analysis/` becomes the C frontend's internals (LANG-01, LANG-02, LANG-10)          | accepted    |
| `ARCH-20` | New 2.3.0 packages        | `addons`, `languages`, `registries` and `jccs_api` with the dependency rules of section 4.2; `sources` imports `jccs_api` only in `sources/addons/` (API-03)                          | accepted    |

## 14. Invariants and limits

INVARIANT: `sources/application.py:run` is the only caller of `sys.exit`.
INVARIANT: `cli` builds help, parsing and completion from `sources/constants.py` alone (`devs/docs/architecture.md`).
INVARIANT: every git call goes through `sources/utils/git.py:git_run`.
INVARIANT: the only network access is in `sources/integrations/update/`, reached only by `jccs update` (and `doctor`
without `--offline` in 2.2.0, 16-project-setup.md).
INVARIANT: `info --plain` loads neither `sources.engine` nor `jarbin_toolkit_console` (`JT_info_startup`).
INVARIANT: `explain`, `prompt`, `history` (read), `stats`, `score` without `--badge` and `doctor` without `--fix`
never write (02-cli-specification.md section 19.4; tests in 11-testing-and-quality-assurance.md).
INVARIANT: history, status file and since-last data never contain source text (13-insights.md).
INVARIANT: `--help`, `--version`, `prompt`, `history` and `update` never import addon code (18-addon-system.md,
`JT_info_startup` extended).
INVARIANT: with no addon enabled, every output and exit code is the 2.2.0 one (ADD-13, LANG-10).
LIMIT:     `rules` imports `configs` (`sources/rules/loader.py` uses `sources/configs/ini.py:parse_ini`), which
section 4.2 forbids.
LIMIT:     `sources/constants.py` holds every module-level constant used by more than one file; it imports leaf
modules of `cli`, `rules` and `integrations` (`arguments.py`, `converters.py`, `symbols.py`), which MUST NOT import it.
LIMIT:     `engine` and `fixers` import each other (`sources/engine/examples.py`, `sources/fixers/engine.py`), with no
module-level cycle.
LIMIT:     `fixers` imports private helpers of `rules` (`sources/rules/primitives/indentation.py:_Layout`).
LIMIT:     `outputs` imports `engine` (`sources/outputs/report.py` uses `sources/engine/api.py:CheckReport`) and
`rules` (`sources/rules/definition.py` for SARIF metadata), which section 4.2 forbids.
LIMIT:     `errors`, `cli/context.py` and `configs/project.py` use the jarbin toolkit directly, not through adapters.
LIMIT:     the import name `sources` is generic and can clash with another installed top-level package.
LIMIT:     `ExitCode.TIMEOUT` is defined and never returned.
LIMIT:     `explain` imports `sources/engine/plan.py` (`build_plan`, `rule_settings`) to show the effective values of a
project, and `sources/explain/render.py` renders `jccs explain` with `sources/outputs/terminal/style.py`
(15-explanations.md, EXP-17); it never imports `sources/engine/api.py`.
LIMIT:     `jccs explain` loads the rule catalog and the rules parser, against P8; it still never runs the engine.
LIMIT:     `cli` imports `sources/explain/internal.py` inside `sources/cli/completion.py:builtin_explain_codes`.
LIMIT:     an addon runs in-process with the rights of the user; JCCS does not sandbox it (18-addon-system.md §16).
TODO:      `import-linter` contracts for section 4.2 (11-testing-and-quality-assurance.md).
TODO:      move the rule operations `ui` needs out of `sources/subcommands/rule/handler.py` into a domain package
before `ui` uses them (17-terminal-ui.md).
TODO:      clock seam in `Services` for `watch` and history timestamps (14-watch-and-shell.md, 13-insights.md).
TODO:      `sources/py.typed` and `benchmarks/` (12-distribution-and-maintenance.md, 09-performance.md).
TODO:      update `tree.md` with the 2.2.0 packages (amendment 15).

## 15. Open questions

1. Should rule and engine code be importable as a library by third parties, or stay CLI-only (tier 2 or tier 1)?
   Answered for addons by ARCH-18: third parties import `jccs_api` only; `sources` stays tier 2 and 3.
2. Keep the `jarbin_toolkit_*` libraries as hard dependencies, or make terminal styling optional?
3. Should `insights` own the `.JCCS/status` writer, or should it move to `integrations/shell` next to its reader?
