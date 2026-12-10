# 11: UI testing

Code:    tests/JT/UI/, tests/JT/JT_UI.py, tests/JT/APPLICATION/JT_APPLICATION_JCCS_Ui.py, sources/selftest/ui.py,
         sources/ui/keymap.py, sources/ui/controls.py, benchmarks/ui/
Plans:   17-terminal-ui.md, 00-coverage.md, 01-shell-and-navigation.md, 02-jobs-and-backend.md, 10-common-cases.md,
         11-testing-and-quality-assurance.md, 09-performance.md
Checked: 2026-12-09
Status:  accepted
Version: 2.2.0
Prefix:  UIQ-

How the whole of `jccs ui` is tested with JarTest: the `UI` area and its groups, the fakes, pilot scenarios, text
snapshots, the coverage, parity, keymap and accessibility gates, job and lock tests, common-case tests, end-to-end
tests, performance budgets, and what `jccs test` runs.

## 1. Purpose and scope

Plan 17 section 14 sets the base: JarTest functions that drive `App.run_test()` with `asyncio.run`, a fake backend
and plain-text snapshots. The plans of this folder grow the UI to every command (UIC-01), add jobs, a console and a
catalogue of common cases. This plan extends the test design to all of it and fixes the gates that keep the UI
complete as the command line grows.

In scope: layout of the tests, seams and fakes, every kind of UI test, how they run, and the self-test cases. Out of
scope: the engine and command tests that already exist (`devs/docs/tests.md`), and the benchmark harness itself
(plan 09).

## 2. Principles

- JarTest only (`jarbin_toolkit_jartest`), never pytest or unittest (QA-01). Every test is a `JT_*` function without
  parameters, with type hints and the numpy-style docstring of the project; asynchronous scenarios run inside it with
  `asyncio.run` (QA-13, UI-15).
- No sleep. Time comes from a fake clock; jobs finish when the test releases them; the pilot waits with
  `pilot.pause()`, `app.workers.wait_for_complete()` and `pilot.wait_for_scheduled_animations()` (QA-11).
- No network, no real home: every test sets `JCCS_GLOBAL_DIR` to a temporary directory through
  `tests/JT/helpers.py:global_dir` (QA-12; the helper is a TODO of plan 11), and `HOME` to another one when a
  command reads it.
- No write outside `tempfile.TemporaryDirectory()`; snapshots are the only committed outputs and are rewritten only
  on request (section 6).
- Animations off: `TEXTUAL_ANIMATIONS=none` in the environment of every pilot run; cursor blink off.
- Behaviour is asserted on state (selected row, filters, screen stack, job states, files written); rendered text is
  asserted only in `Visual` and in the accessibility gate (UIQ-05).

## 3. Layout

### 3.1 Area and groups

The `UI` area follows `devs/docs/tests.md` section 8.3: folder `tests/JT/UI/`, aggregator `tests/JT/JT_UI.py`
(`JTT_JCCS_UI`), imported by `tests/__main__.py` after `JT_APPLICATION`. Group files are
`tests/JT/UI/JT_UI_JCCS_<Name>.py` with the object `JTT_JCCS_UI_<Name>` (UIQ-01).

| Group           | Needs Textual | Tests                                                                                     |
|-----------------|---------------|-------------------------------------------------------------------------------------------|
| `Coverage`      | partly        | Coverage gate of UIC-05: command tree against the matrix and the control registry (§7.1)  |
| `Keymap`        | no            | Keymap data: conflicts, scopes, help, palette, footer, custom keys (§7.3)                 |
| `Shell`         | yes           | Header, tab bar, sub-tabs, overlays, context menus, palette, help, focus, session state, quit |
| `Jobs`          | yes (partly)  | Job model, lock groups, cancellation, reload, jobs panel, child jobs (§8)                 |
| `Console`       | yes           | Console parsing, completion, history, input channel, refusals, output buffer             |
| `Check`         | yes           | Run panel (every `check` flag of the matrix), run settings, progress, Overview           |
| `Findings`      | yes           | Findings table, filters, grouping, since-last, File screen, explain pane, exports         |
| `Fixes`         | yes           | Fix session, per-hunk preview, Fix all, journals, rollback                                |
| `Live`          | yes           | Live mode with the fake poller and clock, notifications, hook, live updates of tables    |
| `Rules`         | yes           | Rules tree, rule detail, editor, custom rules, every `rule` action                        |
| `Explain`       | yes           | Explain viewer and browser, examples, JSON copy                                           |
| `Insights`      | yes           | History, Stats, Score, badges and exports                                                 |
| `Project`       | yes           | Projects tab, init wizard, configuration editor, presets, maintenance, paths              |
| `System`        | yes           | Doctor, update, self-test, info, shell, logs                                              |
| `Writes`        | yes           | Write invariants of plan 17 section 9 on temporary projects (journal, configuration restore) |
| `Parity`        | yes           | Same argv through the UI and through `run_main` (§7.2)                                    |
| `Accessibility` | yes           | No colour-only signal, visible focus, keyboard-only use (§7.4)                            |
| `Cases`         | yes (partly)  | Common cases of `10-common-cases.md`, catalogue coverage, signals through a pty (§9)      |
| `Visual`        | yes           | Monochrome text snapshots at 80x24 and 160x50 (§6)                                        |
| `EndToEnd`      | yes           | `EngineBackend` on temporary projects with the real engine (§10)                           |

Command-line behaviour of `jccs ui` before the app starts (refusals, start-up checks, lazy import) stays in
`tests/JT/APPLICATION/JT_APPLICATION_JCCS_Ui.py` (`JTT_JCCS_APPLICATION_Ui`), through `run_main`, as plan 11 section
10.1 lists it.

Plan 11 section 10.1 names one group `UI/JT_UI_JCCS_Screens.py`, and plan 17 section 16 names `JT_UI_JCCS_Screens` in
its monochrome INVARIANT. Screens are now tested by their area group and rendered by `Visual`; `Screens` does not
exist, and the monochrome INVARIANT is guarded by `Visual` and `Accessibility` (UIQ-14). `JT_UI_JCCS_Writes` keeps the
name plan 17 gives it.

### 3.2 Aggregator and Textual

```text
tests/JT/JT_UI.py
  always:            Coverage (static part), Keymap, Jobs (model part), Cases (catalogue part)
  textual present:   every other group, and the Textual parts of the groups above
  textual missing:   one test JT_ui_group_skipped: Assertion(True, "UI group skipped: textual not installed")
```

- The aggregator checks `importlib.util.find_spec("textual")` once. Group files never test for Textual themselves;
  a group with a Textual part splits it into a second file imported only when Textual is present
  (`JT_UI_JCCS_CoverageReach.py`, `JT_UI_JCCS_JobsPanel.py`, `JT_UI_JCCS_CasesPilot.py`) (UIQ-02).
- `sources/ui/keymap.py`, `sources/ui/controls.py` and `sources/ui/jobs.py` MUST NOT import `textual`, so that the
  gates run in every environment that has the development suite (UIQ-02). `sources/ui/__init__.py` imports nothing.
- Textual is in the `dev` dependency group (plan 11 section 10.8, plan 12), so `make tests` runs every group.

## 4. Seams and fakes

### 4.1 Seams in sources

The UI code receives its collaborators; tests replace them without patching modules (UIQ-15):

| Seam                                 | Production                         | Test replacement                                         |
|--------------------------------------|------------------------------------|----------------------------------------------------------|
| `sources/ui/backend.py:Backend`      | `EngineBackend`                    | `FakeBackend`                                            |
| `sources/ui/jobs.py:Executor`        | `ThreadExecutor` (Textual workers) | `StepExecutor`                                           |
| `sources/ui/jobs.py:ChildLauncher`   | `subprocess.Popen` launcher        | `FakeChildLauncher`                                      |
| Clock (`Services`)                   | `time.monotonic`, `time.time`      | `FakeClock` (from plan 11 section 10.2)                  |
| Poller factory                       | `sources/watch/poller.py:Poller`   | `FakePoller`                                             |
| Notifier                             | `sources/integrations/notify/`     | `RecordingNotifier` (QA-14)                              |
| Global directory                     | `JCCS_GLOBAL_DIR`, `HOME`          | temporary directories                                    |
| Clipboard                            | `App.copy_to_clipboard`            | recorded by `FakeBackend.clipboard`                      |

`JccsApp(backend=..., executor=..., launcher=..., clock=..., size=...)` takes them as keyword arguments; the handler
builds the production ones. No test code lives under `sources/`, except the self-test cases of section 13.

### 4.2 Helpers

`tests/JT/UI/helpers.py` (no tests, no `JT_` names):

| Helper                    | Role                                                                                                       |
|---------------------------|------------------------------------------------------------------------------------------------------------|
| `FakeBackend`             | Implements `Backend` with canned results per call (reports, fix runs, journals, catalog, history rows, doctor results, explanations); records every call with its thread; fixed version `0.0.0-test` and root `~/demo` |
| `StepExecutor`            | Holds each job body until the test calls `finish(job_id)`, `fail(job_id, error)` or `progress(job_id, ...)`; records the order of state transitions |
| `FakeChildLauncher`       | Returns `FakeChild` objects with scripted stdout lines and a return code; records argv, environment, `start_new_session` and signals sent |
| `FakePoller`              | `emit(paths)` makes the next poll return those changes                                                    |
| `FakeClock`               | `now()`, `advance(seconds)`; drives debounce, throttling, watchdogs and toasts                             |
| `RecordingNotifier`       | Stores `(title, body, urgency)`                                                                            |
| `run_pilot(app, scenario, size)` | `asyncio.run` around `app.run_test(size=size)`; returns what the scenario returns                    |
| `screen_text(app)`        | Current screen as plain lines, no style (section 6)                                                        |
| `focus_marker(app)`       | Style attributes (reverse, bold, underline, border) of the focused widget region in monochrome            |
| `tree_snapshot(*roots)`   | Paths, sizes and SHA-256 under the roots, for no-write and parity checks (QA-17)                          |

`tests/JT/UI/reports.py` builds reports in code: `sample_report()` (every severity, review items, a fixable finding,
a `jccs/internal-error`, a `jccs/encoding`), `big_report(rows)`, `passing_report()`, `limits_report()`. Reports are
the frozen dataclasses of the engine, so a change of their fields breaks the builders at once.

### 4.3 Pilot scenario

```python
import asyncio

from jarbin_toolkit_jartest import Assertion

from sources.ui.app import JccsApp
from tests.JT.UI.helpers import FakeBackend
from tests.JT.UI.reports import sample_report


def JT_findings_major_filter() -> None:
    """
        The M key keeps only the major findings.

        Returns
        ----------
        None
            Nothing.
    """
    async def scenario() -> int:
        app: JccsApp = JccsApp(backend=FakeBackend(report=sample_report()), start_tab="findings")
        async with app.run_test(size=(120, 40)) as pilot:
            await app.workers.wait_for_complete()
            await pilot.press("M")
            await pilot.pause()
            return app.findings_table.row_count

    Assertion.eq(asyncio.run(scenario()), 4, "M did not keep the 4 major findings")
```

Mouse interactions use `pilot.click("#id")`, double-click with `times=2`, `pilot.hover`, and `pilot.mouse_down` /
`mouse_up` for splitters. Every widget a test reaches has a stable `id` from the screen plan.

## 5. Per-area groups

Each area group covers, for its screens: every key and every click of the screen plan, the empty states, the
default focus, the run settings or arguments it passes to its jobs (by asserting `Job.argv`), and the reload after
its jobs (UIJ-05).

| Group      | Main tests                                                                                                                       |
|------------|----------------------------------------------------------------------------------------------------------------------------------|
| `Shell`    | Header parts dropped in order at narrow widths (UIN-01); tabs 1 to 6 disabled without a project; overlays trap and return focus (UIN-04); one drawer per side; context menu entries per target; palette entries per provider; `state.json` round trip, invalid and newer files (E23, E24); quit rules of plan 01 section 13 |
| `Jobs`     | Section 8                                                                                                                        |
| `Console`  | Parse with `ROOT_COMMAND`; completion equals shell completion data; history of 200 lines; stdin questions answered in the input; `Ctrl+D`; `ui` refused (E101); parse errors (E102); 5 000-line buffer; `Ctrl+S` save; reload after a writing command |
| `Check`    | Every Run panel control produces the flag of its matrix row in `Job.argv`; invalid selectors inline (E47); disabled `-p`, `--timeout`, `--baseline`; `Record in history` adds or removes `--no-history`; progress phases |
| `Findings` | Filters, sort, grouping, `Top N`, since-last toggle and its disabled reasons (E50 to E52); File screen markers, `n`/`N`, banners (E30 to E35, E38); export dialog for every format with `-o` paths |
| `Fixes`    | Preview per hunk, `a`, accepted set passed to the fix session (UI-09); confirmations naming files, pruned journal and dirty files (E63, E64); rejected and conflicting fixes (E57, E59); rollback lists (E65) |
| `Live`     | Debounce with `FakeClock`; one pending run (E78); selection kept by fingerprint; `new` highlight for 5 s; notifications through `RecordingNotifier` (E76, E77); hook exit codes, start failure, stop control (E73 to E75); continuous-change banners (E68 to E70) |
| `Rules`    | Toggles, argument validation equal to `jccs rule`, pending changes guard, diff preview before save, custom rule create, duplicate, delete, reset, validate, import, export, JSON copy |
| `Explain`  | Viewer for a selected code and a typed code; browser equals `explain --list`; examples first, all, hidden; effective arguments of the open project |
| `Insights` | History range, metric, partial runs, forget with confirmation; Stats sections, `--by`, `--top`, `--all-rows`; Score strict, badge, shields; stale and missing snapshot states (E85 to E87); store states (E80 to E83) |
| `Project`  | Projects add, remove, missing; init wizard answers mapped to flags (UIJ-06); configuration editor with every section; presets list; maintenance with typed confirmations (UIN-07); paths |
| `System`   | Doctor groups, `--only`, `--offline`, `--fix` confirmation; update check, notes, pin, rollback, restart prompt and job refusal after update (E91 to E95); self-test progress parsing, watchdog, failures (E96 to E98); info, prompt, completion |
| `Writes`   | Plan 17 section 9 against temporary projects with `EngineBackend`: journal created for a UI fix; configuration restored after an invalid save; no write without confirmation; hash conflict cancels a save (E107) |

## 6. Text snapshots

- `Visual` renders each target at 80x24 and at 160x50, the two layouts of plan 17 section 6.1 (stacked and side by
  side), with `NO_COLOR=1`, the `jccs-dark` theme and the fakes of section 4 (UIQ-05).
- `screen_text(app)` returns the characters of the current screen, one string per line, trailing spaces removed. It
  hides the Textual rendering API behind one helper, so a Textual upgrade changes one function.
- Targets: every tab and sub-tab with a report, every tab in its empty state, every overlay (run panel, jobs panel,
  console, notifications, explain viewer, palette, help), every modal type of plan 01 section 11, the too-small
  screen (E6), and the banners of degraded mode (E16, E19, E82), live errors (E71) and git operations (E40).
- Files: `tests/JT/UI/snapshots/<target>-<cols>x<rows>.txt`, compared exactly. A mismatch prints a unified diff.
- `JCCS_UPDATE_SNAPSHOTS=1` rewrites the files of the groups run; the diff of the snapshot files is reviewed in the
  pull request like code (QA-03 for the UI).
- Snapshots are deterministic: fixed version, root, clock, sizes and data; no animation; no wall-clock text.

## 7. Gates

### 7.1 Coverage (`JT_UI_JCCS_Coverage`)

The gate of UIC-05, in both directions (UIQ-06):

| Test                                   | Asserts                                                                                                  |
|----------------------------------------|----------------------------------------------------------------------------------------------------------|
| `JT_every_flag_has_a_matrix_row`       | Walking `sources/constants.py:ROOT_COMMAND`, every subcommand but `ui` and every flag (long name, else short) appears in the first column of a table of `devs/plans/ui/00-coverage.md` section 4 |
| `JT_every_matrix_row_is_a_flag`        | Every flag named in that column exists in `ROOT_COMMAND`, except rows tagged `(2.3.0)` and the `Every shared check flag` row |
| `JT_every_flag_has_a_control`          | `sources/ui/controls.py:CONTROLS` maps every `(command, flag)` to a control id or to `CONSOLE`; `CONSOLE` is allowed only for the flags of UIC-07 (`CONSOLE_ONLY_FLAGS`) |
| `JT_controls_are_reachable`            | Textual part (`JT_UI_JCCS_CoverageReach`): for each control id, the pilot opens its screen, finds the widget, activates it, and the job created carries the flag in `Job.argv` |
| `JT_console_runs_every_command`        | `:<command> --help` in the console prints what `run_main([<command>, "--help"])` prints, for every subcommand but `ui` |

The failure message names the flag and the table to edit: `--foo of check has no row in 00-coverage.md section 4.2`.

### 7.2 Parity (`JT_UI_JCCS_Parity`)

For each case of a table of argv lists, the same fixture project is copied three times and the action is run (UIQ-07):

1. through `run_main(argv)` (the command line);
2. through the console job (`EngineBackend`, plan 02 section 5);
3. through the dedicated control, whose job MUST carry the same `argv`.

Asserted: same exit code (UIJ-01 maps it to the job state), same stdout and stderr for 1 and 2, same
`tree_snapshot` of the project and of `JCCS_GLOBAL_DIR` for 1, 2 and 3. Normalised before comparison: journal ids
(`\d{8}T\d{6}Z-[0-9a-f]{6}` to `<journal>`), timestamps and durations of JSON reports and snapshots, absolute
temporary paths (`<root>`, `<global>`). The clock is the same `FakeClock` for the three runs.

| Family      | Cases                                                                                                                      |
|-------------|----------------------------------------------------------------------------------------------------------------------------|
| Check       | `check`, `-R`, `-e`, `--include`, PATHs, `--changed-only` (git fixture), `--fail-on`, `--strict`, `--max-errors`, `--since-last`, `--no-history` and its absence |
| Reports     | `-f` and `-o` for text, json, junit, sarif, github, html; `--report` with two outputs; `--max-annotations`                 |
| Fixes       | `--fix`, `--fix --diff`, `--fix --no-backup`, `--rollback latest`, `--rollback <id>`, interactive with a scripted accepted set |
| Rules       | `rule --set`, `--enable`, `--disable`, `--create`, `--duplicate`, `--delete -y`, `--reset`, `--import`, `--export`, `--validate` |
| Insights    | `history --forget -y`, `history --json`, `stats --json`, `score --badge`, `score --shields`                                |
| Setup       | `init --preset epitech -y`, `init --dry-run`, `--clean`, `--clean-all -y`, `--restore`, `--clean-backups`, `doctor --offline --json`, `doctor --fix -y --offline` |
| Read        | `explain <code> --json`, `info --json`, `prompt --shell zsh`, `--paths`, `--completion bash`, `init --list-presets`        |
| Child       | `test --list --filter 'selftest/env*'`: the child launcher argv is `sys.executable -I -c ...` with the same argv (UIJ-02), `start_new_session=True` (UIE-20), and its stdout equals `run_main` |

`update` parity covers the argv and environment of the child only; its behaviour is tested by
`APPLICATION/Update` with the fake network (LIMIT).

### 7.3 Keymap (`JT_UI_JCCS_Keymap`)

On the data of `sources/ui/keymap.py`, without Textual (UIQ-08):

- no key bound twice in overlapping scopes; no screen key equal to a global key (UIN-02);
- every action has a description, appears in the help text generated for its scope, in the palette provider list,
  and in the footer when it is flagged for the footer (UIN-06);
- every action reachable by a click (the `clickable` flag of controls and hints) has a key (plan 01 INVARIANT);
- `[ui] keys` remaps an action; an unknown action, an invalid key or a rebinding onto a screen key gives the warning
  and keeps the default (UIN-03, E22);
- every action bound to `Ctrl+Tab` or an `F` key has another key (E119).

The Textual part checks that the `BINDINGS` of every screen equal the keymap entries of its scope.

### 7.4 Accessibility (`JT_UI_JCCS_Accessibility`)

| Test                               | Asserts                                                                                                  |
|------------------------------------|----------------------------------------------------------------------------------------------------------|
| `JT_no_colour_only_signal`         | In monochrome, each state of a fixed table is present as text: severity words and letters, `PASSED`/`FAILED`, `new`, `safe`, `review`, `limits: rejected`, selection marker, disabled reason in help (UI-12) |
| `JT_focus_is_visible`              | On every tab, `Tab` through the focus chain; `focus_marker` of each focused widget is not empty in monochrome and in `jccs-high-contrast` |
| `JT_keyboard_only_tour`            | With `mouse=False`, a scripted tour opens every tab, sub-tab and overlay and runs the main action of each with keys only (E112) |
| `JT_tooltips_are_not_the_only_source` | Each tooltip of the tooltip registry has its text, or the full value, in the detail line, the help or a modal |
| `JT_ascii_symbols`                 | With an ASCII output encoding, no rendered character is outside ASCII (E116, UIE-17)                     |

## 8. Jobs and locks

`JT_UI_JCCS_Jobs` uses the real `sources/ui/jobs.py:JobManager` with `StepExecutor` and `FakeChildLauncher`, so
ordering is decided by the test, not by threads (UIQ-03).

| Test                                  | Asserts                                                                                          |
|---------------------------------------|--------------------------------------------------------------------------------------------------|
| `JT_job_states_from_exit_codes`       | 0, 10, 84 are `done`; 1 to 5 and exceptions are `failed` (UIJ-01)                                |
| `JT_analysis_is_exclusive`            | A second check cancels the first; its result is dropped by generation (UI-05, E54)               |
| `JT_write_waits_for_check`            | A write queued during a check starts after it; a check queued during a write starts after it (E55) |
| `JT_writes_are_serialised`            | Writes run one at a time in FIFO order; none is cancelled once started (E105, E109)              |
| `JT_install_excludes_everything`      | During an update, new jobs are refused with `Update in progress` (E106)                          |
| `JT_free_jobs_limit`                  | A fifth `free` job waits (E108)                                                                  |
| `JT_cancel_per_kind`                  | The table of plan 02 section 9, one case per kind                                                 |
| `JT_console_job_group`                | A console line gets the group of its command (`:check --fix` is `write`)                         |
| `JT_reload_per_kind`                  | The invalidated set of each kind equals plan 02 section 7 (UIJ-05)                               |
| `JT_backend_calls_off_the_loop`       | Textual part: every `FakeBackend` call happens on a worker thread, never the event loop thread (plan 17 INVARIANT) |
| `JT_output_throttle`                  | `JobOutput` messages at most every 50 ms of `FakeClock`                                          |
| `JT_child_jobs`                       | Argv, environment, new session, `SIGINT` on cancel, 5 s then `SIGKILL` on quit for the self-test, no signal for the update on quit (E127, E128) |
| `JT_restart_after_update`             | After a successful update job, new jobs are refused until restart (UIE-19, E95)                   |
| `JT_jobs_panel`                       | Textual part (`JT_UI_JCCS_JobsPanel`): rows, log tail, `c`, rerun, copy, 100 finished jobs kept  |

## 9. Common cases

- `JT_UI_JCCS_Cases` holds `CASE_TESTS: dict[str, str]`, which maps each ID of `10-common-cases.md` to the id of the
  JarTest test that covers it (`jartest/UI/Live/hook_exit_codes`, `jartest/APPLICATION/Ui/no_tty`). A test may cover
  several IDs; its docstring names them (UIQ-10).
- `JT_case_catalogue_is_covered` reads the IDs of the tables of `10-common-cases.md` and asserts that each one is in
  `CASE_TESTS`, `MANUAL_CASES` or `DEFERRED_CASES`, and that each mapped test exists in the collected tree.
- `JT_case_messages_follow_the_pattern` checks every template of `sources/ui/texts.py` against UIE-01: one or two
  sentences, a colon after the first part, a final full stop, no "please", no exclamation mark.
- Case tests assert the exact rendered message and the surface (modal type, banner on which tabs, toast severity).

| Set              | IDs                                                                                     | How                                                  |
|------------------|-----------------------------------------------------------------------------------------|------------------------------------------------------|
| Command line     | E1 to E5, E13, E14, E25, E120                                                           | `APPLICATION/Ui` through `run_main`: fake terminal streams for E2; `sys.modules["textual"] = None` for E3; a `None` entry for `textual.app` for E5; `sources/subcommands/ui/handler.py:installed_textual_version` replaced for E4; a `KeyboardInterrupt` raised by a replaced app factory for E120 |
| Pilot            | every other ID of sections 3 to 12, except the sets below                                | The area group of the screen, or `Cases` for shell-wide ones |
| Signals          | E130, E131, E132                                                                        | `JT_UI_JCCS_CasesPilot`: `bin/jccs ui` on a pty in a temporary project, read with `select` and a deadline until the first frame, then the signal (or a test hook that raises in the event loop); exit code, log line, files intact |
| Manual           | E117, E119, E134                                                                        | `MANUAL_CASES`: not detectable, or not reproducible in a test; checked before a release |
| Deferred         | E135 to E138                                                                            | `DEFERRED_CASES`, until the 2.3.0 plans of this folder |

## 10. End to end with the real engine

`JT_UI_JCCS_EndToEnd` runs `EngineBackend` with the default `ThreadExecutor` on projects built in temporary
directories with `tests/JT/APPLICATION/JT_APPLICATION_JCCS_Check.py:_project`, `HEADER`, `CLEAN_SOURCE` and
`DIRTY_SOURCE` (imported by names without the `JT_` prefix, `devs/docs/tests.md` section 10) (UIQ-12):

| Test                              | Asserts                                                                                            |
|-----------------------------------|----------------------------------------------------------------------------------------------------|
| `JT_e2e_verdict_equals_check`     | Header verdict and counts equal the exit code and summary of `run_main(["check"])` (plan 17 INVARIANT) |
| `JT_e2e_fix_all_equals_fix`       | Fix all writes the same files and an equal journal as `check --fix`                                |
| `JT_e2e_rollback`                 | Rollback from Fixes restores the files byte for byte                                                |
| `JT_e2e_rule_editor_equals_rule`  | Saving an argument writes the same `.JCCS/.jccs.ini` as `jccs rule --set`                          |
| `JT_e2e_live_one_change`          | Real `Poller`, `FakeClock`, a file changed with `os.utime`: one run, cache hit count of the unchanged files |
| `JT_e2e_record_in_history`        | With `Record in history`, one row in the temporary store; without it, none (UI-06)                 |
| `JT_e2e_status_file`              | `.JCCS/status` written after each run                                                              |
| `JT_e2e_invalid_config_start`     | An invalid `.jccs.ini` opens Project > Configuration with the loader message; fixing it runs a check (E19, UIE-04) |

## 11. Performance

- Budgets are those of plan 17 section 11. They are measured by `benchmarks/ui/`, a scenario set of the plan 09
  harness, and recorded with its trend; they are not CI gates in 2.2.0 and warn at plus 15 percent (UIQ-11).

| Scenario (plan 17 section 11)          | Measure                                                                                           |
|----------------------------------------|---------------------------------------------------------------------------------------------------|
| First paint                            | `bin/jccs ui` on a pty, warm Python: time from spawn to the first frame holding `Overview`        |
| Key press to repaint                   | Pilot, `time.perf_counter` around `press` and `pause`, 100 presses, median and p95                |
| Filter keystroke, 10 000 rows          | Pilot on `big_report(10_000)`, after the 150 ms debounce of the fake clock                        |
| Findings first fill, 10 000 rows       | Pilot, from report message to table ready                                                         |
| File open, 5 000 lines                 | Pilot, from `Enter` to the first rendered frame                                                   |
| Live re-check, one file of 300         | `EngineBackend` on the 300-file corpus of plan 09, change to repaint, minus engine time            |
| Memory over the report                 | `tracemalloc` peak with the UI against the report alone                                          |

- JarTest asserts structure instead of time, so it never flakes on a slow machine:
  `JT_findings_widget_count_is_constant` (same widget count for 10 and 10 000 rows),
  `JT_source_view_renders_visible_lines` (rendered lines at most the visible height plus a margin),
  `JT_explanations_cached` (one backend call per code per session), and in `APPLICATION/Ui`
  `JT_ui_import_is_lazy` (`--version`, `--help` and `check` leave `textual` and `sources.ui` out of `sys.modules`,
  PERF-07).

## 12. Test data

- Reports are built in code (`tests/JT/UI/reports.py`); projects are built in temporary directories; nothing large is
  committed (plan 11 section 13).
- Hostile inputs are generated by the test: `_many_files(n)` for E28 and E70, `_long_line(columns)` for E32,
  non-UTF-8 and NUL bytes for E30 and E31, symbolic links for E33, a read-only directory for E37, E61 and E62, a git
  repository with `.git/index.lock` for E40 and E79, a corrupt and a newer-schema store for E82 and E83.
- Committed data: the snapshots of section 6, and nothing else.

## 13. Running

| Command                                                         | Runs                                                       |
|-----------------------------------------------------------------|------------------------------------------------------------|
| `make tests`                                                    | Every area, `UI` included (Textual is in the `dev` group)  |
| `uv run python -m tests.JT.JT_UI`                               | The `UI` area                                              |
| `uv run python -m tests.JT.UI.JT_UI_JCCS_Findings`              | One group                                                  |
| `uv run python -m tests.JT.APPLICATION.JT_APPLICATION_JCCS_Ui`  | Command-line behaviour of `jccs ui`                        |
| `JCCS_UPDATE_SNAPSHOTS=1 uv run python -m tests.JT.UI.JT_UI_JCCS_Visual` | Rewrites the snapshots of `Visual`                |
| `bin/jccs test --filter 'jartest/UI/*'`                         | The same tests through the JCCS runner                     |
| `uv run python benchmarks/ui/run.py`                            | The performance scenarios of section 11 (not part of `make tests`) |

Without Textual, the `UI` area prints `UI group skipped: textual not installed` and runs only its Textual-free groups
(section 3.2); `bin/jccs test --filter 'jartest/UI/*'` then lists those groups only.

## 14. Self-test

`jccs test` runs the `UI` area as part of `jartest/` in a checkout with JarTest and Textual, through the bridge of
`devs/docs/tests.md` section 6, with no change. Installations without `tests/` get three shipped cases in
`sources/selftest/ui.py` (UIQ-13):

| Case id                  | Needs Textual | Asserts                                                                                          |
|--------------------------|---------------|--------------------------------------------------------------------------------------------------|
| `selftest/ui/keymap`     | no            | The keymap has no conflict and every action has a key and a description                        |
| `selftest/ui/import`     | yes           | `sources.ui.app` imports; the Textual version is printed with the pin; a different version is a note, not a failure (doctor `install.ui` owns it) |
| `selftest/ui/mount`      | yes           | `JccsApp` with `sources/selftest/ui.py:SampleBackend` (the golden sample project report of the self-test) mounts headless at 80x24, shows the verdict, quits; under 1 s |

Without Textual, `import` and `mount` are skipped with the notice `textual not installed`, as `jartest/` cases are
when the suite is absent. The self-test of System > Self-test runs in a child interpreter (UIJ-02); UI tests never
start the real `jccs test`, so the suite never recurses.

## 15. Tests and the plan sections they guard

| Test file                                   | Guards                                                                                                 |
|---------------------------------------------|--------------------------------------------------------------------------------------------------------|
| `JT_UI_JCCS_Coverage.py`, `CoverageReach.py` | `00-coverage.md` §4, §5, UIC-01, UIC-02, UIC-05, UIC-07                                               |
| `JT_UI_JCCS_Keymap.py`                      | `01-shell-and-navigation.md` §3, §4, §10, UIN-02, UIN-03, UIN-06; plan 17 UI-12                        |
| `JT_UI_JCCS_Shell.py`                       | `01-shell-and-navigation.md` §2, §5 to §7, §9, §11 to §13, UIN-01, UIN-04, UIN-07 to UIN-10            |
| `JT_UI_JCCS_Jobs.py`, `JobsPanel.py`        | `02-jobs-and-backend.md` §2 to §9, §11, UIJ-01 to UIJ-08; plan 17 §3.2, UI-04, UI-05; UIE-19, UIE-20    |
| `JT_UI_JCCS_Console.py`                     | `01-shell-and-navigation.md` §8, UIN-05; `02-jobs-and-backend.md` §5, §8                               |
| `JT_UI_JCCS_Check.py`                       | `00-coverage.md` §4.2; plan `04-check-findings-fixes.md` (run panel, Overview); plan 17 §5.2          |
| `JT_UI_JCCS_Findings.py`                    | plan 04 of this folder (Findings, File, exports); plan 17 §5.3, §5.4, §6.1                             |
| `JT_UI_JCCS_Fixes.py`                       | plan 04 of this folder (fixes); plan 17 §5.7, §9.1, UI-09; plan 07 §12                                 |
| `JT_UI_JCCS_Live.py`                        | plan `05-live-mode.md`; plan 17 §7.1, §7.2; plan 14 §2.9, §3                                           |
| `JT_UI_JCCS_Rules.py`                       | plan `06-rules-and-explain.md` (rules); plan 17 §5.5, §9.2, UI-08                                      |
| `JT_UI_JCCS_Explain.py`                     | plan `06-rules-and-explain.md` (explain); `00-coverage.md` §4.5                                        |
| `JT_UI_JCCS_Insights.py`                    | plan `07-insights.md`; plan 17 §5.6; `00-coverage.md` §4.6                                             |
| `JT_UI_JCCS_Project.py`                     | plan `08-project-and-setup.md`; plan 17 §5.1; `00-coverage.md` §4.1, §4.7                              |
| `JT_UI_JCCS_System.py`                      | plan `09-system.md`; `00-coverage.md` §4.7                                                             |
| `JT_UI_JCCS_Writes.py`                      | plan 17 §9, UI-07, UI-08 and the write INVARIANTs of §16                                               |
| `JT_UI_JCCS_Parity.py`                      | `00-coverage.md` §5, UIC-06; `02-jobs-and-backend.md` §10 and its parity INVARIANT                     |
| `JT_UI_JCCS_Accessibility.py`               | plan 17 §8.3, UI-12; `01-shell-and-navigation.md` §5; plan `03-visual-design.md` (states, symbols)    |
| `JT_UI_JCCS_Cases.py`, `CasesPilot.py`      | `10-common-cases.md` §3 to §13, UIE-01 to UIE-20                                                       |
| `JT_UI_JCCS_Visual.py`                      | plan 17 §6, UI-13; plan `03-visual-design.md`; monochrome INVARIANT of plan 17 §16                     |
| `JT_UI_JCCS_EndToEnd.py`                    | plan 17 UI-02, UI-06, verdict INVARIANT of §16; UIE-04                                                 |
| `APPLICATION/JT_APPLICATION_JCCS_Ui.py`     | plan 17 §2, §10, §12 (U1 to U3, U6, U8, U14), §13, UI-14; UIE-05, UIE-06; PERF-07                       |
| `sources/selftest/ui.py`                    | this plan §14; plan 11 §8                                                                              |

## 16. Decisions

| ID       | Topic                | Decision                                                                                                                            | Status   |
|----------|----------------------|-------------------------------------------------------------------------------------------------------------------------------------|----------|
| `UIQ-01` | Layout               | Area `UI` with the groups of section 3.1; command-line behaviour of `jccs ui` in `APPLICATION/Ui`                                    | accepted |
| `UIQ-02` | Textual optional     | Aggregator skip with `UI group skipped: textual not installed`; keymap, controls and job model are Textual-free and always tested   | accepted |
| `UIQ-03` | Job fakes            | Real `JobManager` with `StepExecutor` and `FakeChildLauncher`; ordering decided by the test                                         | accepted |
| `UIQ-04` | Pilot                | `run_pilot` and `asyncio.run` inside `JT_*` functions; no sleep; animations off                                                     | accepted |
| `UIQ-05` | Snapshots            | Monochrome text snapshots at 80x24 and 160x50 in `Visual` only; other groups assert state; narrows plan 11 §10.8 "never the rendered characters" to the non-visual groups | accepted |
| `UIQ-06` | Coverage gate        | Both directions between `ROOT_COMMAND`, the matrix of `00-coverage.md` and `sources/ui/controls.py:CONTROLS`, plus reachability     | accepted |
| `UIQ-07` | Parity               | Three runs (CLI, console, control) on copies of one fixture; exit code, output and normalised file trees equal                      | accepted |
| `UIQ-08` | Keymap gate          | Tests on `sources/ui/keymap.py` data, and screen `BINDINGS` equal to it                                                             | accepted |
| `UIQ-09` | Accessibility gate   | No colour-only signal, visible focus, keyboard-only tour, tooltips duplicated, ASCII fallback                                       | accepted |
| `UIQ-10` | Case mapping         | Every ID of `10-common-cases.md` maps to a test, or is listed as manual or deferred                                                | accepted |
| `UIQ-11` | Performance          | Budgets measured by `benchmarks/ui/`, warn-only; JarTest asserts structure, never time                                              | accepted |
| `UIQ-12` | End to end           | `EngineBackend` with the real engine on temporary projects, compared with `run_main`                                                | accepted |
| `UIQ-13` | Self-test            | Shipped cases `selftest/ui/keymap`, `import`, `mount`; skipped without Textual                                                      | accepted |
| `UIQ-14` | Group names          | No `Screens` group; supersedes the `UI/JT_UI_JCCS_Screens.py` row of plan 11 §10.1; `Writes` kept                                   | accepted |
| `UIQ-15` | Seams                | Collaborators passed to `JccsApp`; no module patching except the start-up checks of `APPLICATION/Ui`                                | accepted |

## 17. Invariants and limits

INVARIANT: every flag of `ROOT_COMMAND` has a matrix row and a control or `CONSOLE` (`JT_UI_JCCS_Coverage`).
INVARIANT: a control, the console and the command line give the same exit code and files (`JT_UI_JCCS_Parity`).
INVARIANT: no UI test sleeps, uses the network, or writes outside a temporary directory, except snapshot rewrites
           under `JCCS_UPDATE_SNAPSHOTS=1`.
INVARIANT: every case ID has a test or a manual or deferred entry (`JT_UI_JCCS_Cases:JT_case_catalogue_is_covered`).
LIMIT:     `update` parity covers the child argv and environment only; its behaviour is tested in `APPLICATION/Update`.
LIMIT:     signal tests need a pty and a Textual install; they are skipped without Textual.
LIMIT:     snapshots depend on the Textual pin: a Textual upgrade rewrites them in one reviewed change.
LIMIT:     a thread job cannot be killed, so `EndToEnd` waits for every check it starts before the temporary directory
           is removed.
TODO:      `tests/JT/helpers.py:global_dir` (plan 11 TODO), needed by every UI group.
TODO:      `benchmarks/` of plan 09 (PERF-01) before `benchmarks/ui/`.
TODO:      list the `UI` area and its groups in `devs/docs/tests.md` sections 3 and 5 when the first group lands.

## 18. Open questions

1. Which Textual API backs `screen_text` (compositor lines or an exported screenshot), and does it stay stable across
   the pins (plan 11 open question 3)?
2. Should `Visual` also snapshot the `jccs-high-contrast` theme with styles, as SVG, for review only?
3. Should the parity table be generated from `CONTROLS` so that every control has a parity case?
