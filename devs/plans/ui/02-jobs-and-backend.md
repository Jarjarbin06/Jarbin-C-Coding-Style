# 02: Jobs and backend

Code:    sources/ui/backend/, sources/ui/jobs.py, sources/ui/children.py, sources/ui/console/runner.py,
         sources/ui/overlays/jobs_panel.py
Plans:   17-terminal-ui.md, 00-coverage.md, 01-shell-and-navigation.md, 01-core-architecture.md
Checked: 2026-12-17
Status:  implemented
Version: 2.2.0
Prefix:  UIJ-

How `jccs ui` runs every command of JCCS: each action is a job with a kind, a lock group, progress, captured output,
an outcome and a cancellation rule; jobs run the same code as the command line, in worker threads or, for the few
commands that touch process-wide state, in a child interpreter.

## 1. Purpose and scope

Plan 17 section 3.2 defines thread workers for checks and writes. With every command available (plan 00, UIC-01),
the UI runs long operations of many kinds at once: a check, a self-test of 550 cases, a doctor with network, an
update that replaces the installation. This plan generalises the worker model into jobs.

In scope: the `Job` model, kinds and lock groups, execution (thread or child), progress, output, input, cancellation,
completion and data reload, the jobs panel, and the table that maps every command to its backend function.

## 2. Job model

```python
@dataclass
class Job:
    id: int                      # session-unique, increasing
    kind: JobKind                # section 3
    title: str                   # "Check", "Self-test", "Doctor --offline"
    argv: tuple[str, ...]        # equivalent jccs command line (shown, copyable, rerunnable)
    group: LockGroup             # section 4
    state: JobState              # queued, running, cancelling, done, failed, cancelled
    progress: Progress | None    # section 6
    output: OutputBuffer         # captured stdout and stderr, with stream tags and ANSI
    exit_code: ExitCode | None   # the code the command line would return
    result: object | None        # structured result for the screen (CheckReport, TestRun, list of CheckResult...)
    started: float | None
    ended: float | None
```

`JobState` transitions: `queued -> running -> done | failed | cancelled`, `running -> cancelling -> cancelled`.
`failed` means an exception or an exit code of 1 to 5; `done` covers 0, 10 (update available) and 84 (findings or
failed tests), because they are results, not failures (UIJ-01).

## 3. Kinds

| Kind           | Commands                                                                                                                                      | Execution                                  | Result              |
|----------------|-----------------------------------------------------------------------------------------------------------------------------------------------|--------------------------------------------|---------------------|
| `check`        | `check` (analysis only)                                                                                                                       | thread                                     | `CheckReport`       |
| `fix`          | `check --fix`, `--fix --diff`, interactive session, per-hunk apply                                                                            | thread                                     | `FixRun`            |
| `rollback`     | `check --rollback`                                                                                                                            | thread                                     | `RollbackResult`    |
| `live`         | live mode (plan 05): one long job, each run a child `check` job                                                                               | thread                                     | -                   |
| `config-write` | `rule --set/--enable/--disable/--create/--delete/--reset/--duplicate/--import`, configuration editor, `init`, presets                         | thread                                     | written paths       |
| `maintenance`  | `--clean`, `--clean-all`, `--restore`, `--clean-backups`, `history --forget`                                                                  | thread                                     | summary             |
| `read`         | `rule --list/--show/--search/--validate/--export`, `explain`, `stats`, `score`, `history`, `info`, `prompt`, `--paths`, `init --list-presets` | thread                                     | structured data     |
| `doctor`       | `doctor` and `doctor --fix`                                                                                                                   | thread                                     | `list[CheckResult]` |
| `selftest`     | `test`                                                                                                                                        | child                                      | `TestRun`           |
| `update`       | `update` (install, `--pin`, `--rollback`); `--check` and `--notes` are `read` jobs (UIS-17)                                                   | child                                      | `UpdateResult`      |
| `export`       | report, badge, shields, JSON exports, completion script, prompt snippet                                                                       | thread                                     | written path        |
| `console`      | any command line typed in the console (plan 01 section 8)                                                                                     | thread or child (same rule as its command) | captured output     |

Child execution (UIJ-02): `test` and `update` run `sources.application:main` in a child Python interpreter, with the
command `bin/jccs` builds: `sys.executable -I -c 'import sys; sys.path.insert(0, HOME); from sources.application
import run; run()' <argv>`, where `HOME` is the installation root written into the code string (`-I` ignores the
Python environment variables, so the path is set by the code itself), because the self-test loads the JarTest suite
and redirects process-wide streams, and the update replaces the files of the running installation. The child is still
JCCS code with the same argv; it is never run through a shell (`sources/ui/children.py:child_command`). Every other
kind runs in a thread of the UI process (`sources/ui/jobs.py:Executor`).

## 4. Lock groups

| Group      | Kinds                                                                                           | Rule                                                                                               |
|------------|-------------------------------------------------------------------------------------------------|----------------------------------------------------------------------------------------------------|
| `analysis` | `check`, `live` runs, fix previews (UIK-24)                                                     | Share the file lock; a new check of a project supersedes the previous one (job key `check:<root>`) |
| `write`    | `fix` (except `--diff` and session building, UIK-24), `rollback`, `config-write`, `maintenance` | One at a time, queued, never cancelled once started; takes the file lock alone                     |
| `install`  | `update`                                                                                        | Exclusive with everything: queued jobs wait, new jobs are refused with `Update in progress`        |
| `free`     | `read`, `doctor`, `export`, `selftest`, `console` (read commands), `live`                       | Run in parallel, at most 4 at once (others queued); no file lock                                   |

- An `analysis` job takes the readers-writer file lock shared (`sources/ui/jobs.py:_FileLock`), a `write` or
  `install` job takes it alone, so a write waits for a running check and a check waits for a running write (plan 17
  section 3.2, kept).
- A `console` job gets the group of the command it runs (`:check --fix` is `write`).
- `doctor --fix` is `write`; `doctor` alone is `free`.
- `init` and `--restore` change the project tree: `write`, and when they end the project is reloaded (section 7).

## 5. Execution in a thread

- The job builds a `Services` with in-memory streams: `stdout` and `stderr` are `JobStream` objects that append to
  the job output (tagged by stream) and post a `JobOutput` message to the app at most every 50 ms; `stdin` is a
  `JobInput` fed by the console input field or the job's modal (section 8); `env` is a copy of the UI process
  environment; `cwd` is the project root (UIJ-03).
- `is_tty` answers what the command needs: true for stdin when the job has an input channel (so confirmations are
  asked), false for stdout (no ANSI cursor sequences in captured output; colours follow `color_enabled` with
  `FORCE_COLOR` set, so the output keeps its colours in the output view).
- Dedicated controls call the domain functions listed in section 10 and get structured results; the console calls
  `sources/application.py:main` with the parsed line (`sources/ui/console/runner.py:in_process_body`). Both paths run
  the same functions (UIC-06).

## 6. Progress

| Kind       | Progress source                                                                                                                                                                                         |
|------------|---------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------|
| `check`    | Step and files done / files of the step (`Reading`, `Parsing`, `Checking`) from the optional callback `CheckOptions.on_progress` (`sources/engine/progress.py:CheckProgress`)                           |
| `fix`      | Pass number and files done                                                                                                                                                                              |
| `selftest` | The `[n/N] PASS id` lines of `jccs test`: the child runs with `-f json -o <temp file>` and its stderr on a pseudo-terminal, where the progress lines go (UIS-09); the JSON file gives the final results |
| `doctor`   | Checks done / total, the current group                                                                                                                                                                  |
| `update`   | Steps of the update (`download`, `install`, `verify`) from its output                                                                                                                                   |
| others     | Indeterminate spinner                                                                                                                                                                                   |

`CheckOptions.on_progress(CheckProgress)` is the only engine addition of this plan; it is optional and never changes
results (UIJ-04). Since 3.6.0 the callback of a check job also stops a cancelled check at its next file
(`sources/ui/backend/check.py:_job_progress`).

## 7. Completion and reload

When a job ends, the app reloads what it invalidated (UIJ-05):

| Job                                    | Reloads                                                                                               |
|----------------------------------------|-------------------------------------------------------------------------------------------------------|
| `check`, `live` run                    | report, Overview, Findings, File markers, status line                                                 |
| `fix`, `rollback`                      | report (a check runs), Fixes journals                                                                 |
| `config-write`                         | configuration, catalog, then a check                                                                  |
| `maintenance`, `init`                  | project (directory, configuration, catalog, backups), then a check when `.JCCS` exists                |
| `update`                               | asks to restart the UI (`Restart now` runs `os.execv` of the same `jccs ui` argv after the app exits) |
| console command                        | the reload of the kind of its command                                                                 |
| `read`, `export`, `doctor`, `selftest` | nothing (their own screen shows the result)                                                           |

## 8. Input and questions

A command that asks (`[y/N]`, a wizard, `check -i`) reads `stdin`. In a dedicated control the UI never lets the
command ask: it asks first with a modal and passes the answer as flags (`-y`, `--preset`) (UIJ-06). In the console the
question is shown as output and the input field under it sends lines to `JobInput`; end of input is sent with
`Ctrl+D`.

## 9. Cancellation

| Kind                         | Cancel                                                                                                                                                                                                  |
|------------------------------|---------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------|
| `check`                      | Result dropped (generation, plan 17 UI-05); since 3.6.0 the check stops at its next file                                                                                                                |
| `read`, `export`             | Result dropped; the thread ends on its own                                                                                                                                                              |
| `fix` (interactive)          | `q` semantics: accepted fixes are kept; no cancel during the write itself                                                                                                                               |
| `write` kinds                | Not cancellable once started; `Cancel` removes a queued job                                                                                                                                             |
| `live`                       | Stops polling; a running check run ends and is shown                                                                                                                                                    |
| `selftest`, `update` (child) | `SIGINT`, then `SIGTERM`, then `SIGKILL` (UIS-04): `jccs test` exits 130 without a report, so the results shown are the progress lines read so far; the update follows its own rollback rules (plan 12) |
| `console`                    | Same as its command's kind; `watch` from the console receives `q` on its stdin                                                                                                                          |

## 10. Command to backend table

| Command                                                  | Backend function (dedicated controls)                                                                                                                                                                                           |
|----------------------------------------------------------|---------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------|
| `check`                                                  | `sources/subcommands/check/handler.py:run_check` (`observe=`, `progress=`), `sources/engine/api.py:hide_below`, `sources/insights/since_last.py:compare_since_last`                                                             |
| `check --fix`, `--diff`, `-i`                            | `sources/subcommands/check/fixing.py:run_fixes` (`ask` from the UI session for per-fix choices)                                                                                                                                 |
| `check --rollback`                                       | `sources/fixers/journal.py:rollback`                                                                                                                                                                                            |
| `check -f/-o/--report`                                   | `sources/outputs/registry.py:render_report`, `write_atomically`                                                                                                                                                                 |
| `watch`                                                  | `sources/watch/poller.py:Poller`, `sources/watch/session.py` building blocks (plan 05)                                                                                                                                          |
| `rule ...`                                               | `sources/configs/rule_settings.py` (plan 17 UI-08), rule file operations in `sources/configs/custom_rules.py` and `sources/rules/validation.py` (UIR-18), `sources/rules/catalog.py`, `loader.py`, `sources/engine/examples.py` |
| `explain`                                                | `sources/explain/build.py`, `resolve.py`                                                                                                                                                                                        |
| `stats`                                                  | `sources/insights/snapshot.py:read_snapshot`, `sources/insights/stats.py:build_stats`                                                                                                                                           |
| `score`                                                  | `sources/insights/score.py:score_payload` (moved out of `sources/subcommands/score/`, UII-18), `sources/insights/badge.py`                                                                                                      |
| `history`                                                | `sources/insights/store.py:HistoryStore`                                                                                                                                                                                        |
| `doctor`                                                 | `sources/setup/doctor.py:run_checks`, `sources/subcommands/doctor/handler.py:doctor_context`, `apply_repairs`                                                                                                                   |
| `init`                                                   | `sources/setup/project_init.py:plan_init`, `inspect_init`, `sources/setup/actions.py:apply_actions` (UIJ-07)                                                                                                                    |
| `--clean`, `--clean-all`, `--restore`, `--clean-backups` | `sources/configs/cleanup.py`                                                                                                                                                                                                    |
| `--paths`                                                | `sources/configs/project.py:project_paths`                                                                                                                                                                                      |
| `--completion`                                           | `sources/cli/completion.py:generate_completion`, `sources/setup/shells.py`                                                                                                                                                      |
| `info`                                                   | `sources/setup/info.py` (UIJ-07)                                                                                                                                                                                                |
| `prompt`                                                 | `sources/integrations/shell/snippets.py:render_snippet`, `status.py:read_segment`                                                                                                                                               |
| `test`                                                   | child interpreter (UIJ-02)                                                                                                                                                                                                      |
| `update`                                                 | child interpreter (UIJ-02)                                                                                                                                                                                                      |

Rule: `sources/ui/` imports these through `sources/ui/backend/` (plan 17 dependency rule; the direct imports left
are listed in `devs/docs/sources/ui.md` §16). Where a handler holds logic the UI needs (`init`, `score`, `info`), the
logic moves to a reusable function first, without behaviour change, as plan 17 UI-08 did for rule settings (UIJ-07).

## 11. Jobs panel

```text
+- Jobs ------------------------------------------------------------------------------- J close -+
|    #  State      Kind      Title                    Started   Time    Result                     |
|>✕  7  running    selftest  Self-test                10:14:02  0:21    [312/549]                  |
| ✕  6  done       check     Check                    10:13:58  0.4 s   FAILED 12                  |
| ✕  5  failed     export    Export sarif:jccs.sarif  10:12:40  0.1 s   permission denied          |
+------------------------------------------------------------------------------------------------+
| log of #7 (tail, follows)                                                                       |
| [311/549] PASS  jartest/APPLICATION/Watch/watch_refusals  (1.2 s)                              |
+------------------------------------------------------------------------------------------------+
| Enter log  c cancel  t rerun  y copy command line  D clear finished                            |
+------------------------------------------------------------------------------------------------+
```

- Each row starts with a stop button (`✕`, `x` in ASCII), bold when a click stops the job (queued, or running and
  not a write), dim otherwise; one click cancels the job like `c` (3.6.0). A click on a dim button only says why.
- Finished jobs are kept for the session (last 100). Rerun (`t`) builds the same job from its argv. The panel keys
  never reuse a global key (`R` is the Run panel) nor a list key (`x` clears filters) (UIN-02).

## 12. Decisions

| ID       | Topic          | Decision                                                                                       | Status      |
|----------|----------------|------------------------------------------------------------------------------------------------|-------------|
| `UIJ-01` | States         | 0, 10 and 84 are `done` (results); 1 to 5 and exceptions are `failed`                          | implemented |
| `UIJ-02` | Child jobs     | `test` and `update` run the same entry point in a child interpreter; never a shell             | implemented |
| `UIJ-03` | Services       | Thread jobs get in-memory streams, an input channel, a copied environment and the project root | implemented |
| `UIJ-04` | Progress       | Optional `CheckOptions.on_progress`; other kinds parse their own output                        | implemented |
| `UIJ-05` | Reload         | Each kind declares what it invalidates; the app reloads it when the job ends                   | implemented |
| `UIJ-06` | Questions      | Dedicated controls ask with modals and pass flags; only the console lets a command ask         | implemented |
| `UIJ-07` | Reusable logic | Handler logic the UI needs moves to functions first, without behaviour change                  | implemented |
| `UIJ-08` | Lock groups    | `analysis`, `write`, `install`, `free` (at most 4 parallel)                                    | implemented |

## 13. Invariants and limits

INVARIANT: a job and the command line with the same argv give the same exit code and write the same files
           (`JT_UI_JCCS_Parity`).
INVARIANT: no two write jobs run at once, and no check reads a file while a write job writes it
           (`JT_UI_JCCS_JobsModel:JT_jobs_writes_one_at_a_time`, `JT_jobs_check_waits_for_write`).
INVARIANT: the UI never runs a shell (`/bin/sh`), except the live-mode hook the user typed (plan 05).
LIMIT:     a thread job cannot be killed: it stops at its safe points only (a check at its next file since 3.6.0;
           an export or a read when it ends; a running write never).
LIMIT:     child jobs start a new interpreter (about 150 ms).

## 14. Open questions

1. Should `check` also run in a child interpreter when the project is large, so that cancel really stops it?
