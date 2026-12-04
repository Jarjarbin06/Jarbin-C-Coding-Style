# subcommands

Code:    sources/subcommands/
Plans:   devs/plans/01-core-architecture.md, devs/plans/02-cli-specification.md, devs/plans/07-automatic-fixing.md,
         devs/plans/10-integrations.md, devs/plans/11-testing-and-quality-assurance.md,
         devs/plans/12-distribution-and-maintenance.md, devs/plans/09-performance.md, devs/plans/13-insights.md,
         devs/plans/14-watch-and-shell.md
Checked: 2026-12-04

The commands of JCCS: the dispatcher, the global actions, and one handler per subcommand (`check`, `rule`, `info`,
`test`, `update`, `prompt`).

## 1. Responsibility

`sources/subcommands/` reads a `ParsedArguments`, calls the domain packages, writes the result on the `Services`
streams and returns an `ExitCode`.

- Handlers MAY depend on every domain package (plan 01). They MUST NOT print errors or exit: they raise a
  `JccsError` subclass, and `sources/application.py:main` prints it and returns its `exit_code`.
- Handlers MUST NOT read `sys` or `os.environ`: streams, environment and working directory come from
  `sources/services.py:Services`.
- A subcommand package MUST NOT import another subcommand package (plan 01). See section 11 for the exceptions.
- Handler modules are imported only when their command runs (`registry.py`), so `--help`, `--version` and `info`
  never load the engine.

## 2. Files

| File                | Holds                                                             |
|---------------------|-------------------------------------------------------------------|
| `base.py`           | `Command`: abstract base, `spec` (a `CommandSpec`) and `run`      |
| `registry.py`       | `COMMANDS` (name to `"module:Class"`), `load_command`             |
| `runner.py`         | `dispatch`, global actions                                        |
| `check/command.py`  | `CheckCommand`                                                    |
| `check/handler.py`  | `run_check`, settings, options, rendering, rollback, run status   |
| `check/fixing.py`   | `run_fixes`: `--fix`, `--diff`, journal, rewrite, post-fix report |
| `rule/command.py`   | `RuleCommand`                                                     |
| `rule/handler.py`   | `run_rule`, `RuleActions`, `Workspace`                            |
| `rule/render.py`    | Text and JSON views of rules (`RuleState`)                        |
| `info/command.py`   | `InfoCommand`                                                     |
| `info/handler.py`   | `run_info`, `environment_checks`, renderers                       |
| `test/command.py`   | `TestCommand`                                                     |
| `test/handler.py`   | `run_test`                                                        |
| `test/runner.py`    | `TestCase`, JarTest adapter, selection, timeout, execution        |
| `test/render.py`    | Text, JSON, JUnit reports and `--list`                            |
| `update/command.py` | `UpdateCommand`                                                   |
| `update/handler.py` | `run_update`, `UpdateContext`                                     |
| `prompt/command.py` | `PromptCommand`                                                   |
| `prompt/handler.py` | `run_prompt`                                                      |

Every `<name>/command.py` has the same shape: a `Command` subclass whose `spec` is the matching
`sources/constants.py` command and whose `run` imports `<name>/handler.py` and calls `run_<name>`.

## 3. Dispatch

```text
application.main(argv, services)
  -> cli.parser.ArgumentParser(ROOT_COMMAND).parse(argv)
  -> subcommands.runner.dispatch(arguments, services)
       --help            -> cli.help.render_help(chain)         exit 0
       -h                -> cli.help.render_usage(chain)        exit 0
       no subcommand     -> runner._global_action               --version, --paths, --completion, else usage (exit 2)
       subcommand        -> registry.load_command(name).run(arguments, services)
```

- `load_command` imports `"module:Class"` from `COMMANDS` and instantiates it; a name declared in
  `sources/constants.py` but absent from `COMMANDS` raises `FeatureUnavailableError` (exit `2`).
- `jccs --paths` prints `sources/configs/project.py:project_paths` (root, `.JCCS/`, config, custom rules, logs, fix
  journal, then `cache: <directory>` or `cache: disabled`); `jccs info --config-path` uses the same function.

How flags reach a handler: the handler reads its own flags from `arguments.command[<name>]` (`FlagValue.value`,
`is_called`, `token`), inherited global flags such as `no_color` with `arguments.value(<name>)`, and operands from
`arguments.operands` (`sources/cli/context.py`).

## 4. check

### 4.1 Flow

`check/handler.py:run_check`:

1. `read_settings`: console level, verbosity, output format and destination, `--report` targets, CI mode, fixing
   flags. Refuses unavailable flags (`UNAVAILABLE_FLAGS`: `--baseline`, `--parallel`, `--timeout`;
   `FeatureUnavailableError`) and invalid combinations
   (K3: `--extreme-silent` with a machine format on stdout; K8: `--strict` with another `--fail-on`; K9: two writers
   on one destination; `--diff` with a non-text format).
2. Checks `--root`, then `read_options` builds `sources/engine/api.py:CheckOptions`: operands and
   `--stdin-filelist` paths as targets, `--changed-only` files from `sources/integrations/git/repository.py`, the
   `--stdin` buffer, rule selection and overrides, the thresholds. `--strict` sets both `fail_on = info` and
   `strict_heuristics = True`. Cache fields: `--no-cache` sets `use_cache = False`; `--cache <dir>` sets
   `use_cache = True` and `cache_directory` (relative to the current directory); otherwise `--ci` sets
   `use_cache = False`, and without any of them the config decides (`use_cache = None`). `--cache` and `--no-cache`
   conflict in their `FlagSpec` (`sources/constants.py:CHECK_FLAGS`), so the parser refuses both together (exit `2`).
3. Opens the run log (`sources/utils/logging.py:RunLog`) in `.JCCS/logs/` unless `--no-log`.
4. `--rollback`: `_run_rollback` restores a fix journal and returns (no analysis).
5. `sources/engine/api.py:check_project` analyses the project; `_trace_report` writes warnings and verbose traces,
   including the `describe_cache` line: `cache: off`, `cache: unusable (<reason>), every file analysed`, or
   `cache: <hits>/<total> file(s) from cache (<directory>[; read only][; <problem>])`. Cache problems are never
   warnings or errors.
6. `--fix`: `_run_fix` calls `check/fixing.py:run_fixes`. With `--diff`, `_finish_diff` prints the diff and returns
   the exit code of the analysis before fixing; otherwise the report becomes the post-fix report.
7. `_write_run_status` writes `<root>/.JCCS/status` for the shell prompt (`devs/docs/sources/insights.md` §4):
   state from the exit code of the report (before `--exit-zero`), counted findings, review items, `report_score`,
   end time and `run_scope`. It runs after `--fix` and before `--min-severity`, so the status describes the post-fix
   report and every counted diagnostic. It writes nothing under `--ci`, for a `--stdin` buffer or with `--diff`
   (step 6 returns first), and never creates `.JCCS/`; a write error is ignored. When `check_project` raises a
   `JccsError` other than a usage error, `run_check` writes an error status (`error - - - <epoch> <scope>`) before
   re-raising.
8. `sources/engine/api.py:hide_below` removes the diagnostics below `--min-severity` (lowered to `--fail-on`),
   except counted and `jccs/` ones, and records the minimum and the hidden count in the report. The outcome is
   already computed and does not change. Every output below sees the filtered report; `_trace_report` (step 5) and
   the `--diff` path (step 6) and the status (step 7) see the full one.
9. `_render` renders the report (text through `sources/outputs/terminal/`, other formats through
   `sources/outputs/registry.py:render_report`) to stdout or `--output`.
10. `_write_reports` writes the `--report` artifacts; `_github_files` writes the GitHub job summary and outputs under
    `--ci` in GitHub Actions (`sources/integrations/ci/github.py`).
11. Exit code: the report's, `0` instead of `84` with `--exit-zero`, `4` when a fixed file could not be written.

### 4.2 Fixing

`check/fixing.py:run_fixes` runs `sources/fixers/engine.py:fix_project` on the analysed files, then:

| Mode     | Effect                                                                                                                                    |
|----------|-------------------------------------------------------------------------------------------------------------------------------------------|
| `--diff` | `sources/fixers/diff.py:project_diff` of the changed files; nothing written, no journal                                                   |
| `--fix`  | Journal (`sources/fixers/journal.py:create_journal`) unless `--no-backup`, then each file through `sources/fixers/writer.py:replace_file` |

`_fixed_report` rebuilds the `CheckReport`: remaining diagnostics (original ones for files that could not be
written), rejected fixes as `jccs/fix-rejected` info diagnostics, fingerprints, a recomputed outcome and the
`FixRecord` list. `dirty_files` lists files with uncommitted changes for a verbose warning.

When at least one file was written, `run_fixes` calls `sources/engine/api.py:remember_run` with the project and
result of the final fix pass, so the next `check` serves the fixed files from the result cache. `--diff` writes
nothing, so it stores nothing. The fix engine itself never reads the cache.

### 4.3 Exit codes

| Code | When                                                                            |
|------|---------------------------------------------------------------------------------|
| `0`  | No failing finding, or `--exit-zero`                                            |
| `84` | Findings above the threshold and budget                                         |
| `1`  | A check crashed                                                                 |
| `2`  | Usage error                                                                     |
| `3`  | Invalid `.jccs.ini`, `--config` or rule file                                    |
| `4`  | Missing root or path, git or stdin problem, write failure, rollback kept a file |

## 5. rule

`rule/handler.py:run_rule` selects one action (`_selected_action`, `list` by default), checks the modifiers
(`--category` only with `list`/`search`, `--json` only with `list`, `show`, `search`, `validate`), then:

- `--validate <path>` runs without a project: `RuleActions.validate` loads the file and runs its examples
  (`sources/engine/examples.py:run_rule_examples`); exit `3` when there are problems.
- Every other action opens a `Workspace` (`_open_workspace`): project root, `.JCCS/` (created if missing), the
  project config and the custom rules directory. `_catalog` loads built-in plus custom rules.

| Action                     | Writes                                                                        |
|----------------------------|-------------------------------------------------------------------------------|
| `list`, `search`, `show`   | Nothing; text or JSON from `rule/render.py`                                   |
| `create`                   | A custom rule skeleton (`sources/rules/template.py:render_rule_skeleton`)     |
| `set`, `enable`, `disable` | `.JCCS/.jccs.ini` through `sources/configs/editor.py:IniEditor`               |
| `delete`                   | Removes a custom rule file and its settings in `.jccs.ini`                    |
| `reset`                    | Re-renders a custom rule skeleton; removes the rule's sections in `.jccs.ini` |
| `duplicate`, `import_rule` | A new custom rule file (fixtures copied by `_install_rule`)                   |
| `export`                   | A rule file at the given path, with its current values                        |

Built-in rule files are never modified: `delete` on one raises `UsageError` with the hint to use `--disable`, and
custom rules cannot reuse a built-in name. Unknown rules raise `UnknownRuleError` with suggestions.

## 6. info

`info/handler.py:run_info` picks at most one query flag (`QUERY_FLAGS`) and one output mode (human, `--json`,
`--plain`):

- `_value` computes one key; `_summary` computes all of them and replaces project-dependent keys by `null` when the
  project config or a custom rule is invalid.
- `--schema` prints `REPORT_SCHEMA_FILE`; `--check-env` runs `environment_checks` and exits `4` on a `fail` status.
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
4. The report goes to stdout or `--output` in text, JSON or JUnit (`test/render.py`). Exit `0` when every test
   passed, `84` otherwise.

`test/runner.py:TestCase.execute` returns `(status, message)`: `plain_call` wraps self-test functions,
`jartest_call` runs a JarTest test in a fresh `Benchmark`. See `devs/docs/tests.md` §6 for the ID mapping.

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

- `--channel` and the pin are saved only when an update or pin action runs; `--check` and `--notes` are read-only.
- Without `--yes`, `_confirm` prompts on stderr; without a terminal it raises `UsageError` (exit `2`).
- Network, git, installer and permission problems raise `ProjectEnvironmentError` (exit `4`).
- `_emit` writes the text result, or the JSON object of `_payload` with `--json`.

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

## 10. Extension points

| Change                    | Where                                                                                                     |
|---------------------------|-----------------------------------------------------------------------------------------------------------|
| New subcommand            | Spec in `sources/constants.py`, package `<name>/` with `command.py` and `handler.py`, entry in `COMMANDS` |
| New global action         | `runner._global_action` and a flag in `sources/constants.py:ROOT_COMMAND`                                 |
| New `check` output format | `sources/outputs/registry.py`; the handler needs no change                                                |
| New `rule` action         | `ACTIONS`, a `RuleActions` method, a case in `run_rule`                                                   |
| New `info` query          | `QUERY_FLAGS`, `SUMMARY_KEYS` if it belongs to the summary, `_value`, `render_human`                      |

See `devs/docs/howto/add-subcommand.md`.

## 11. Invariants and limits

INVARIANT: every subcommand declared in `sources/constants.py:ROOT_COMMAND` is registered in `COMMANDS`
(`JT_APPLICATION_JCCS_Entry`).
INVARIANT: handlers return an `ExitCode` or raise a `JccsError`; only `sources/application.py:main` prints errors.
INVARIANT: `info` never imports the engine and imports the styling library only for coloured output
(`JT_APPLICATION_JCCS_Info`).
INVARIANT: `--fix --diff`, `--check` of `update` and `prompt` write nothing.
INVARIANT: `check` writes `.JCCS/status` only into an existing `.JCCS/`, never under `--ci`, `--diff` or `--stdin`
(`JT_APPLICATION_JCCS_Prompt:JT_prompt_check_writes_status`, `JT_prompt_status_skipped`).
INVARIANT: `--min-severity` never changes the exit code of `check`: `hide_below` runs after the outcome and keeps
every counted diagnostic (`check/handler.py:run_check`, `JT_check_min_severity`).
LIMIT:     `test` reaches `info` indirectly: `sources/selftest/cases.py` imports `environment_checks` and
`REPORT_SCHEMA_FILE` from `info/handler.py`, against the "no subcommand imports another" rule of plan 01.
LIMIT:     `check/handler.py` and `info/handler.py` call `Services.color_enabled` separately; there is no shared
colour policy object.
TODO:      `UNAVAILABLE_FLAGS` of `check` (`--baseline`, `--parallel`, `--timeout`) are refused until plans 06 and 09
are implemented.
