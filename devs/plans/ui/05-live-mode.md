# 05: Live mode

Code:    sources/ui/tabs/live/, sources/ui/backend/live.py, sources/watch/loop.py, sources/watch/session.py,
         sources/integrations/notify/notifier.py
Plans:   17-terminal-ui.md, 00-coverage.md, 01-shell-and-navigation.md, 02-jobs-and-backend.md, 03-visual-design.md,
         04-check-findings-fixes.md, 14-watch-and-shell.md, 02-cli-specification.md, 05-configuration-system.md
Checked: 2026-12-17
Status:  partial
Version: 2.2.0
Prefix:  UIL-

The Live tab of `jccs ui`: every `watch` option, the live session and its states, notifications, the on-change hook,
per-run exports, the run log, and how each live run updates the other screens.

## 1. Purpose and scope

Plan 17 section 7.1 defines live mode with the `[watch]` interval and debounce only. The coverage matrix
(`00-coverage.md` section 4.3) asks for a control for every `watch` flag. This plan designs the Live tab (`6`) and the
behaviour of live runs across the application.

In scope: the live session (start, stop, pause, states, polling, back-off), the session fields and their saving to
`[watch]`, notifications, the hook, per-run exports, the run log, propagation of live runs to Overview, Findings,
File and Fixes, interactions with manual runs, writes and other jobs, error runs, toasts, keys, mouse, jobs and locks.

Out of scope: the run settings shared with `check` (`04-check-findings-fixes.md` section 2), the poller and the
notification backends themselves (plan 14), the shell and modals (plan 01), the job model (plan 02), colours and
widgets (plan 03, named generically).

`--no-clear` is console only (UIC-07): the UI redraws.

## 2. Live session

### 2.1 Model

The live session runs one `live` job (plan 02 section 3) per session (UIL-01):
`sources/ui/tabs/live/session.py:LiveController` in the UI thread (states, runs, bookkeeping, toasts) and
`sources/ui/backend/live.py:LiveEngine` in the job thread (polling, effects of each run):

```text
LiveEngine (live job, worker thread)
   |  Poller.snapshot() every effective interval        sources/watch/poller.py:Poller
   |  debounce, cap debounce + 2 s                       sources/watch/loop.py:WatchStepper (plan 14 section 2.4)
   v
 check job (analysis group) with RunSettings           sources/ui/app.py:JccsApp.run_check
   |  report -> app (same path as a manual run, UIJ-05)
   v
 bookkeeping: shown and counted sets, new, fixed       sources/watch/session.py
   |  status file, report rewrite, JSON line, notification, hook
   v
 IDLE again
```

- The states, the debounce and its cap are those of plan 14 sections 2.1 and 2.4, from the same code:
  `sources/watch/loop.py:WatchStepper` takes the clock, the poller and a run callback (UIJ-07); `jccs watch`
  (`watch_loop`) and the UI both drive it.
- The per-run bookkeeping of `sources/watch/session.py` (reference sets of plan 14 section 2.6, the notification
  decision and text of section 3.3, the hook of section 2.9, the report rewrite of section 2.11, the JSON line of
  section 2.10) is a set of functions that take a report and return what to do, without a `Screen` (`new_and_fixed`,
  `notification`, `hook_environment`, `run_json_line`, `write_report_targets`; UIJ-07). `WatchSession.run` calls
  them; the live session calls them after each check job.
- Each run is a `check` job of the analysis group (plan 02 section 4) with the current run settings; the live job
  only polls, waits and posts. A run never starts while another run of the session is running (plan 14 section 2.4).

### 2.2 States

| State      | Shown in the Live tab               | Header part      | Leaves to                                                               |
|------------|-------------------------------------|------------------|-------------------------------------------------------------------------|
| `OFF`      | `Live mode is off. w starts it.`    | none             | `STARTING` on `w`                                                       |
| `STARTING` | `Starting: scanning 42 files...`    | `live`           | `RUNNING` (first run)                                                   |
| `RUNNING`  | `RUNNING run #8` and a spinner      | `live` + spinner | `IDLE`                                                                  |
| `IDLE`     | `IDLE  run #7 at 14:03:12`          | `live`           | `DEBOUNCE` on a change, `RUNNING` on `r`, `PAUSED` on `p`, `OFF` on `w` |
| `DEBOUNCE` | `Change seen: waiting 0.2 s`        | `live`           | `RUNNING`                                                               |
| `PAUSED`   | `PAUSED since 14:05:40. p resumes.` | `live paused`    | `DEBOUNCE` or `IDLE` on resume, `OFF` on `w`                            |

The last run being an error run adds `(error)` to the state and `live error` to the header (section 11).

### 2.3 Equivalent command line

The Live tab shows the `jccs watch` line that gives the same runs (UIL-03): the flags of the run settings that
`watch` shares with `check` (`sources/constants.py:WATCH_SHARED_FLAGS`), positional PATHs for the `paths` and `list`
scopes, then `--interval`, `--debounce`, `--notify`, `--notify-on`, `--on-change` and `--report` when they differ
from `[watch]` and the defaults, and `-f json > <path>` for the JSON lines export. Parts that `watch` cannot express
are listed under the line:

| Run setting         | In live mode                                                          | Note under the line                          |
|---------------------|-----------------------------------------------------------------------|----------------------------------------------|
| `-S` overrides      | Applied to every run (`CheckOptions.argument_overrides`)              | `not expressible: -S (applied by the UI)`    |
| `--since-last`      | Display filter of Findings, unchanged; not applied to per-run exports | none (watch refuses it, plan 14 section 4.3) |
| `Record in history` | Ignored: live runs are never recorded                                 | `live runs are never recorded`               |
| Trace (`-V`)        | Job log of each run                                                   | none                                         |
| `Write a run log`   | One log file per session in `.JCCS/logs/` (plan 14 section 2.5)       | none                                         |

Live runs never record history (plan 14 section 2.12, UI-06); `Record in history` in the run panel is disabled while
live mode is on, tooltip `Live runs are never recorded` (UIL-02).

## 3. Live tab

Default focus: the run log. At 120x40:

```text
+- jccs 2.2.0 -- ~/epitech/my_ls -- run #7 14:03:12 0.41 s -- FAILED 37 -- live --------------------------------- [?] -+
| 0 Projects  1 Overview  2 Findings  3 Rules  4 Insights  5 Fixes  6 Live  7 Project  8 System                        |
+--------------------------------------------------+-------------------------------------------------------------------+
| Live   IDLE   run #7 at 14:03:12                 | Runs                                            7 runs, 1 error   |
| [ Stop  w ]  [ Pause  p ]  [ Run now  r ]        |  #  Time      Took   Trigger  Result    Cnt   New  Fix  Hook      |
| watching 42 files, one poll takes 3 ms           |> 7 14:03:12  0.41s  change   FAILED     37   +1   -3   0          |
|--------------------------------------------------|  6 14:02:50  0.39s  change   FAILED     39   +2   -0   0          |
| Session                                  *       |  5 14:01:02  0.02s  config   ERROR  invalid value 'mnor'          |
|  Interval  [ 0.5 ] s     config 0.5              |  4 14:00:40  0.40s  manual   FAILED     37   +0   -0   0          |
|  Debounce  [ 0.5 ] s     config 0.2  *           |  3 13:58:31  0.44s  settings FAILED     37   +0   -1   1          |
|  [x] Auto back-off       effective 0.5 s         |  2 13:57:02  0.42s  change   FAILED     38   +1   -0   0          |
|  [ Save to [watch] of .jccs.ini ]                |  1 13:56:59  0.95s  start    FAILED     37    -    -   0          |
|--------------------------------------------------|                                                                   |
| Notifications                                    |-------------------------------------------------------------------|
|  [x] Desktop notifications   notify-send         | Run #7  14:03:12  0.41 s  change  FAILED  37 counted              |
|  When [ change v ]           [ Send test ]       | Changed (1): src/parser.c                                         |
|  last: 14:03:12  1 new, 3 fixed - 37 (FAILED)    | New (1):   src/parser.c:88:5    C-L3  missing space after...      |
|--------------------------------------------------| Fixed (3): src/parser.c:12:1    C-G7  trailing space(s)           |
| Hook   confirmed for this session                |            src/parser.c:40:9    C-L3  space before a comma        |
|  [ make -s test                           ]      |            src/parser.c:41:18   C-G7  trailing space(s)           |
|  [x] Run after each run   runs in /bin/sh -c     | Notification: sent, normal urgency                                |
|  run #7: exit 0 in 1.2 s            [ Kill ]     | Hook: exit 0 in 1.2 s (stdout 2 lines, stderr 0)                  |
|  | ok: 12 tests passed                           |  | ok: 12 tests passed                                            |
|--------------------------------------------------|  | all tests ok                                                   |
| Export each run                                  |                                                                   |
|  [x] JSON lines  [ .JCCS/live.jsonl        ]     |                                                                   |
|  [x] Reports     sarif:jccs.sarif   [ Edit ]     |                                                                   |
|--------------------------------------------------|                                                                   |
| jccs watch --notify --on-change 'make -s test'   |                                                                   |
|   --debounce 0.5 --report sarif:jccs.sarif  y    |                                                                   |
|                                                  |                                                                   |
|                                                  |                                                                   |
|                                                  |                                                                   |
|                                                  |                                                                   |
|                                                  |                                                                   |
|                                                  |                                                                   |
+--------------------------------------------------+-------------------------------------------------------------------+
| Live run #7: 1 new, 3 fixed - 37 findings                                                                            |
| w stop  p pause  r run now  Enter run details  h hook output  t test notification  y copy  ? help                    |
+----------------------------------------------------------------------------------------------------------------------+
```

At 80x24 the settings are one line each and the details one line; `Tab` moves to the settings line, `Enter` on it
opens the settings as a modal form:

```text
+- jccs -- ~/epitech/my_ls -- FAILED 37 -- live ------------------------- [?] -+
| 0 Proj 1 Over 2 Find 3 Rules 4 Insi 5 Fixes 6 Live 7 Proj 8 Sys              |
+------------------------------------------------------------------------------+
| Live IDLE run #7  [ Stop w ] [ Pause p ] [ Run r ]  42 files, poll 3 ms      |
| Interval [ 0.5 ] Debounce [ 0.5 ]*  Notify [x] change  Hook [x] make -s..    |
+------------------------------------------------------------------------------+
|  #  Time      Took   Trigger  Result    Cnt   New  Fix  Hook                 |
|> 7 14:03:12  0.41s  change   FAILED     37   +1   -3   0                     |
|  6 14:02:50  0.39s  change   FAILED     39   +2   -0   0                     |
|  5 14:01:02  0.02s  config   ERROR  invalid value 'mnor' for fail_on         |
|  4 14:00:40  0.40s  manual   FAILED     37   +0   -0   0                     |
|                                                                              |
|                                                                              |
|                                                                              |
|                                                                              |
|                                                                              |
|                                                                              |
|                                                                              |
+------------------------------------------------------------------------------+
| #7 changed src/parser.c  new C-L3 88:5  fixed 3   hook exit 0 (1.2 s)        |
+------------------------------------------------------------------------------+
| Live run #7: 1 new, 3 fixed - 37 findings                                    |
| w stop  p pause  r run  Enter details  Tab settings  ? help                  |
+------------------------------------------------------------------------------+
```

| Part          | Content                                                                                                                |
|---------------|------------------------------------------------------------------------------------------------------------------------|
| State         | State (section 2.2), run number and time, buttons Stop or Start, Pause or Resume, Run now; files watched and poll time |
| Session       | Interval, Debounce, Auto back-off, Save to `[watch]` (section 4)                                                       |
| Notifications | Toggle and backend, trigger menu, Send test, last notification (section 6)                                             |
| Hook          | Command field, `Run after each run`, confirmation state, last output, Kill (section 7)                                 |
| Export        | JSON lines file, report targets (section 8)                                                                            |
| Command       | Equivalent `jccs watch` line (section 2.3), `Y` copies it                                                              |
| Runs          | Run log (section 9)                                                                                                    |
| Details       | The selected run: changed files, new and fixed findings, notification, hook, exports, error                            |

## 4. Start, stop, pause and polling

### 4.1 Start and stop

- `w` (global, plan 01), the header part `live`, the Live tab button, or `jccs ui --watch` (plan 17 U7) start the
  session. `w` again, or `Stop`, stops it.
- Start needs an open project and valid run settings; otherwise the toast `Live mode needs <reason>` and nothing
  starts. An invalid configuration does not prevent the start: the first run is an error run and the session keeps
  polling until the file is fixed (UIL-04; `jccs watch` exits 3 instead, W14, because it has nothing on screen yet).
- Initial values: interval, debounce, notifications and trigger from `[watch]` (project, then global, then defaults:
  `sources/subcommands/watch/handler.py:watch_settings` order); hook empty; exports off.
- The first run starts at once (trigger `start`).
- Stop: polling ends; a running check run ends and is shown (UIJ cancellation table); a running hook is waited for
  (plan 14 section 2.9) with the state `Stopping: waiting for the hook (Kill)`; the JSON lines file gets its `stop`
  line. The run log stays, with a separator row `session stopped at 14:10:02, 12 runs`.
- Live mode is not restored across sessions of the app: only `--watch` starts it at launch (UIL-04).
- Switching project stops the session; when it was on, a new session starts on the new project (UIL-17).

### 4.2 Pause

- `p` (Live tab) or the palette entry `Pause live mode` pauses: no poll, no run; the snapshot and the reference sets are
  kept. `p` again resumes: one poll at once against the kept snapshot; a difference goes to `DEBOUNCE` and runs with
  the trigger `resume` (UIL-07).
- `r` while paused runs once and stays paused.
- The session pauses by itself, and resumes after, during `App.suspend` (editor `o`, `Ctrl+Z`) and during jobs that
  change the project tree: `maintenance` (`--clean`, `--clean-all`, `--restore`), `init`. An `update` job stops it
  (the UI asks to restart, UIJ-05).

### 4.3 What is polled

The poller of plan 14 section 2.2, built from the run settings (UIL-01):

- Sources: the project root, or each path of the `paths` and `list` scopes (a file is stat-ed, a directory walked),
  keeping the kinds `detect_file_kind` does not call `OTHER`, pruning hidden directories and the `exclude` globs of the
  configuration and of the run settings.
- Configuration inputs: the project configuration (or the `-c` file), every `*.ini` under the rules directory, the
  global `config.ini`, `<root>/.gitignore`.
- `Changed since` scope: `.git/HEAD` and `.git/index` too, so staging and commits run the check; the changed files are
  computed again at each run.
- A change of the scope or of the exclude globs rebuilds the poller; its first snapshot is the new reference, so the
  rebuild itself is not a change.
- Writes of the UI under `.JCCS/` (status, cache, logs, journals) and export files are never polled (section 8.3).

### 4.4 Session fields

| Field         | Range       | Initial value                  | Invalid input                        | Flag         |
|---------------|-------------|--------------------------------|--------------------------------------|--------------|
| Interval      | 0.1 to 10 s | `[watch] interval`, else `0.5` | field error `0.1 to 10 seconds` (W1) | `--interval` |
| Debounce      | 0 to 5 s    | `[watch] debounce`, else `0.2` | field error `0 to 5 seconds` (W2)    | `--debounce` |
| Auto back-off | on, off     | on                             | -                                    | -            |

- A valid value applies at the next poll; an invalid one keeps the previous value. Each field shows `config <value>`
  and `*` when it differs (as the run panel, plan 04 section 2.3).
- `Save to [watch]` (`Ctrl+W`) writes the session values that differ (interval, debounce, notify, notify_on) to the
  `[watch]` section of the project configuration (or the `-c` file): `DiffPreviewModal`, then a `config-write` job
  with `edit_config_file` (UI-08) (UIL-05). The global `config.ini` is never written (plan 05 section 12.1); the
  button tooltip says `To change the global default, edit <global>/config.ini`.
- A project file with `version = 1` cannot hold `[watch]` (plan 05 section 4.7): the button is disabled with
  `[watch] needs version = 2 in [jccs] (Project > Configuration)`.
- The write changes a polled file: the poller sees it and runs once (trigger `config`), which re-reads `[watch]`;
  session values that now equal the configuration lose their `*`.

### 4.5 Auto back-off

The UI watches large trees on laptops; `jccs watch` keeps a fixed interval. The live session adapts (UIL-06):

- The effective interval starts at the interval field. When a poll takes more than 25% of the effective interval for
  3 polls in a row, the effective interval doubles, up to 10 s.
- When polls take less than 10% of the effective interval for 10 polls in a row, it halves, down to the field value.
- The Session part shows `effective 2.0 s (one poll takes 300 ms)`; each increase gives one information toast
  (section 12). Auto back-off off keeps the field value; polls never overlap (plan 14 section 2.3).
- With more than 5 000 watched files or a poll over 50 ms, the state part adds
  `Large tree: exclude globs (R) make polls faster`.
- Battery state is not read (LIMIT).

## 5. Interactions

### 5.1 Manual runs and run settings

| Event while live                                  | Effect                                                                                       |
|---------------------------------------------------|----------------------------------------------------------------------------------------------|
| `r` in `IDLE` or `DEBOUNCE`                       | Run now (trigger `manual`); the debounce is dropped                                          |
| `r` in `RUNNING`                                  | One run queued after the current one (trigger `manual`); more `r` do not add runs            |
| `r` in `PAUSED`                                   | One run, the session stays paused                                                            |
| Analysis run setting changed (run panel, presets) | Run at once without debounce (trigger `settings`); scope or exclude rebuild the poller first |
| Display setting changed                           | No run; the shown report is re-filtered (plan 04 section 2.6)                                |
| Run settings invalid                              | No run until valid; the state part says `Run settings invalid: R`                            |

A live run is numbered in the session (`run #8`), counted in the run log, and goes through the notifications, the hook
and the exports like a run caused by a change (UIL-13).

### 5.2 Writes

- Fix apply, rollback and configuration writes take the write lock; a live run waits for them and they wait for a
  running live run (plan 02 section 4).
- In live mode, the check that UIJ-05 runs after a write is the live run: the end of the write job starts a live run
  at once (trigger `write`), and the poller takes a new snapshot after it, so the files the write changed do not cause
  a second run (UIL-14). Plan 17 section 7.1 ("writes trigger a run through the same poller, no special case") is
  replaced by this rule, which gives one run instead of a debounced one plus the reload.
- Live mode never applies a fix (plan 17, FIX-11).

### 5.3 Other jobs

| Job                                    | Effect on the live session                                          |
|----------------------------------------|---------------------------------------------------------------------|
| `check` started by `r` outside live    | Not applicable (live mode is off)                                   |
| `fix`, `rollback`, `config-write`      | Section 5.2                                                         |
| `maintenance`, `init`                  | Pause, then resume with a new snapshot and a run (trigger `resume`) |
| `update`                               | Stop                                                                |
| `read`, `export`, `doctor`, `selftest` | None                                                                |
| Console `watch`                        | None; it is a separate loop with its own poller (LIMIT)             |

## 6. Notifications

### 6.1 Controls

| Control               | Behaviour                                                                                                                    | Flag          |
|-----------------------|------------------------------------------------------------------------------------------------------------------------------|---------------|
| Desktop notifications | Toggle; initial value `[watch] notify`                                                                                       | `--notify`    |
| When                  | Select `change`, `new`, `always` with one-line help each; initial `[watch] notify_on`; disabled while the toggle is off (W4) | `--notify-on` |
| Backend               | Read-only: `notify-send`, `gdbus`, or `unavailable: <reason>`                                                                | -             |
| Send test             | Sends `JCCS: <project>` / `Test notification from jccs ui`                                                                   | -             |
| Last notification     | Time, body, `sent` or the failure                                                                                            | -             |

- Turning the toggle on selects the backend with `sources/integrations/notify/notifier.py:select_backend` on the
  environment of the UI process (UIL-08). Without a backend the toggle stays on, nothing is sent, the backend line
  says `unavailable: neither notify-send nor gdbus found` or `unavailable: no D-Bus session bus` (W13), and the
  `Detect again` button repeats the selection.
- Decisions, texts, urgency and the 2 s rate limit are those of plan 14 sections 3.3 and 3.4, from the shared
  bookkeeping (section 2.1): the same run sequence gives the same notifications as `jccs watch --notify`.
- A failure (non-zero exit, timeout) shows on the last-notification line and in the run details, with one warning
  toast. After 3 failures in a row the toggle turns off with the reason
  `Turned off after 3 failures: <first stderr line>` (plan 14 section 3.4).
- The test notification bypasses the rate limit and the trigger, never the failure counter.
- Command lines are argument lists (plan 14 section 3.2); no shell is involved.

### 6.2 What notifications follow

Desktop notifications come only from live runs (plan 01 section 9). They are sent whatever tab is shown and whether
the terminal has focus or not.

## 7. On-change hook

### 7.1 Field and confirmation

- `Hook` is a one-line command field and the check box `Run after each run`. The command is kept for the session only:
  it is never written to `state.json` or to a configuration file (configuration values are never executed, plan 05
  section 11) (UIL-09).
- Checking the box, or pressing `Enter` in the field while it is checked, opens the confirmation when the command
  text has not been confirmed in this session:

```text
+- Run this command after each live run? -------------------------------------------------- Esc -+
| Command      make -s test                                                                      |
| Runs with    /bin/sh -c, in ~/epitech/my_ls, stdin /dev/null, after each run of this session   |
| Environment  your environment plus JCCS_EXIT, JCCS_COUNTED, JCCS_NEW, JCCS_FIXED               |
| Skipped      after a run that ends in an error (exit 1 to 4)                                   |
+------------------------------------------------------------------------------------------------+
| The command runs with your rights: anything it does, it does as you. JCCS never stores it;     |
| it is asked again in each session and whenever the text changes.                               |
+------------------------------------------------------------------------------------------------+
| [ Run it after each run ]   [ Cancel ]                       Enter = Cancel                    |
+------------------------------------------------------------------------------------------------+
```

- `Enter` cancels (UIN-07). Confirmed, the box stays checked and the part says `confirmed for this session`. Any
  change of the text unchecks the box until the new text is confirmed.
- An empty command cannot be checked (W5).

### 7.2 Execution

- After the bookkeeping of a run (plan 14 section 2.9, `RENDER`), the live job runs
  `["/bin/sh", "-c", command]` with the project root as working directory, stdin `/dev/null`, the UI environment plus
  `JCCS_EXIT`, `JCCS_COUNTED`, `JCCS_NEW`, `JCCS_FIXED`, in a new process group.
- The first run of the session runs the hook too. A hook confirmed during a session runs after the next run.
- Not run after a run that ended with exit 1 to 4 (W20); the run log shows `-` in the Hook column.
- Polling resumes when the hook exits (plan 14 section 2.9); the state part says `Hook running 12 s` with `Kill`.
- `Kill` sends `SIGTERM` to the process group, then `SIGKILL` after 2 s; the run log shows `kill`.
- Output is captured (stdout and stderr, tagged), at most 64 kB per run with the line `[output truncated]`, shown in
  the Hook part for the last run and in the run details. A non-zero exit shows `exit <code>` and one warning toast per
  streak of failures. A start failure shows `could not start: <reason>`, unchecks the box, and gives an error toast.
- This is the only shell the UI runs (plan 02 INVARIANT).

## 8. Exports of each run

### 8.1 JSON lines

- Check box `JSON lines` and a path (default `.JCCS/live.jsonl`). The file is truncated when the session starts (or
  when the box is checked), then each run appends one line in the format of plan 14 section 2.10 (`run` or `error`),
  flushed after each line; `stop` is written when the session stops (UIL-10).
- Equivalent: `jccs watch -f json ... > <path>`.

### 8.2 Report files

- `Reports`: list editor of targets `FORMAT:PATH`, every format of `check` (`text`, `json`, `junit`, `sarif`,
  `github`, `html`), edited with the target rows of the export dialog (plan 04 section 5.10).
- Each run that produced a report rewrites every target atomically (plan 14 section 2.11); an error run leaves the
  previous files. The display settings of the run apply as in a Report-mode export (plan 04 section 5.10), except
  `since_last`, which `watch` refuses.
- Equivalent: `--report FORMAT:PATH`, repeatable.

### 8.3 Paths and failures

- A target path that the poller would watch (a kind `detect_file_kind` accepts, inside a watched directory) is refused
  in the field: `This path is watched: writing it would start a run after each run.`
- Two targets on one path are refused (W9).
- A failed write: the run row gets the flag `E`, the details give the path and the reason, and one warning toast is
  shown for the first failure of a streak per path. Live mode continues.

## 9. Run log

- One row per run of the app session, newest first, at most 1 000 rows (the oldest are dropped with the note
  `older runs dropped`). Sessions are separated by a row `session stopped at <time>, <n> runs`; run numbers restart at 1
  in each session, as `jccs watch` (UIL-11).

| Column    | Content                                                                                          |
|-----------|--------------------------------------------------------------------------------------------------|
| `#`       | Run number in the session                                                                        |
| `Time`    | Local start time                                                                                 |
| `Took`    | Duration, two decimals                                                                           |
| `Trigger` | `start`, `change`, `config`, `settings`, `manual`, `write`, `resume`                             |
| `Result`  | `PASSED`, `FAILED`, or `ERROR` followed by the first line of the message                         |
| `Cnt`     | Counted findings                                                                                 |
| `New`     | Shown findings new since the previous successful run (plan 14 section 2.6); `-` on the first run |
| `Fix`     | Shown findings gone since the previous successful run                                            |
| `Hook`    | Exit code, `-` not run, `kill`                                                                   |
| flags     | `N` notification sent, `E` export failed                                                         |

- Details of the selected run: changed files (all, from the poller), new and fixed findings (code, location, message;
  at most 50 each, the rest counted), notification text and result, hook output, export results, and for an error run
  the message, its hint and `Show log`.
- Fixed findings are described from the previous successful report of the session, kept until the next successful
  run.
- `Enter` focuses the details; `o` on a new finding or a changed file opens the File screen; `y` copies the JSON line
  of the run (plan 14 section 2.10); `Y` copies the equivalent command line.

## 10. Propagation of a live run

A successful live run replaces the report exactly as a manual run does (UIJ-05); the screens keep the user's place
(UIL-12):

| Screen   | Update                                                                                           |
|----------|--------------------------------------------------------------------------------------------------|
| Header   | Run number, time, duration, verdict, `live` state                                                |
| Overview | Verdict, limits, tiles, top lists, last run; NEW and FIXED keep their since-last meaning         |
| Findings | Place kept (below); `Live` column; gone rows removed                                             |
| File     | Source re-read, markers updated, selected diagnostic and scroll kept, stale banner removed       |
| Fixes    | Session rebuilt, or stale banner when decisions exist (plan 04 section 7.5)                      |
| Tab bar  | Badge on Findings when a run adds counted findings and Findings is not shown (plan 01 section 2) |

- Overview: the trend does not change (live runs are not recorded); NEW and FIXED use the since-last reference
  (plan 04 section 5.4).
- Findings: the selection and the top visible row are kept by fingerprint; rows new in this run get `new` in the
  `Live` column until the next successful run and a highlight for 5 s; rows gone are removed; marks and folded groups
  are kept by fingerprint and group key; filters, sort, group mode and top are kept.
- When the selected row is gone, the selection moves to the row now at the same position (or the last row) and the
  footer says `The selected finding is gone.` for 5 s.
- The `Live` column and the new rows of the run log use the session reference (previous successful run). The `New`
  column of Findings uses the since-last reference (last recorded full run). They never mix (plan 04 UIK-13).
- `live new` is a view filter of Findings (chip in the filter bar, cleared by `x`) that keeps the rows marked `new`
  in the `Live` column.

## 11. Error runs

- An error after the start (invalid configuration or rule file, root missing or unreadable, internal error) is a run
  result, not a stop (W15, W17, plan 14 WATCH-05): the run log row says `ERROR <message>`, `.JCCS/status` gets
  `error`, the hook does not run, the notification follows its trigger (entering the error state notifies with
  `change` and `always`), report files keep their previous content, the JSON lines file gets an `error` line.
- The last good report stays on every screen, marked stale with the error banner of plan 04 section 8 (`Invalid
  configuration: <loader message>` with `Open configuration`); the header shows `live error`.
- No `ErrorModal` opens by itself: one error toast when the session enters the error state, one information toast
  when a run succeeds again; the banner and the run details open the `ErrorModal` (UIL-15, supersedes plan 17 section
  7.1 "an `ErrorModal` once").
- Polling continues; the configuration inputs are polled, so saving a fixed file runs the check.
- An exception in the live job itself (outside a run) stops the session: state `OFF`, `ErrorModal`
  `Live mode stopped: <reason>` with `Show log`; the traceback goes to the UI log (plan 17 section 10).

## 12. Toasts

| Event                                 | Severity      | Text                                                | When                          |
|---------------------------------------|---------------|-----------------------------------------------------|-------------------------------|
| Run adds counted findings             | `warning`     | `3 new findings: C-L3 x2, C-F4`                     | Live tab not shown            |
| Run removes counted findings only     | `information` | `2 findings fixed`                                  | Live tab not shown            |
| PASSED to FAILED                      | `error`       | `Now FAILED: 12 findings`                           | always                        |
| FAILED to PASSED                      | `information` | `PASSED`                                            | always                        |
| Enters the error state                | `error`       | `Live run failed: <first line of the message>`      | always, once per streak       |
| Leaves the error state                | `information` | `Live runs work again: FAILED 12`                   | always                        |
| Hook exits non-zero                   | `warning`     | `Hook exited with 2`                                | first failure of a streak     |
| Hook cannot start                     | `error`       | `Hook could not start: <reason>`                    | always (the hook turns off)   |
| Notification fails                    | `warning`     | `Notification failed: <first stderr line>`          | first failure of a streak     |
| Notifications turned off              | `warning`     | `Desktop notifications turned off after 3 failures` | always                        |
| Export fails                          | `warning`     | `Report not written: <path>: <reason>`              | first failure per path streak |
| Back-off increases                    | `information` | `Live polling slowed to 2 s: one poll takes 300 ms` | each increase                 |
| Run without change of the counted set | -             | none                                                | -                             |

- Live toasts are rate limited to one per 2 s; a newer live toast replaces an unread older one on screen. The
  notifications drawer keeps every one (plan 01 section 9) (UIL-16).
- Clicking a new-findings toast opens Findings with the `live new` filter (supersedes the "new-since-last filter" of
  plan 17 section 7.2, which mixed the two references).
- `[ui] bell` rings on PASSED to FAILED and on entering the error state (plan 01 section 9).

## 13. Keys and mouse

| Key      | Action                                           | Key      | Action                                                                 |
|----------|--------------------------------------------------|----------|------------------------------------------------------------------------|
| `w`      | Start or stop live mode (global)                 | `p`      | Pause or resume                                                        |
| `r`      | Run now (global, section 5.1)                    | `Enter`  | Details of the selected run                                            |
| `h`      | Focus the hook output                            | `t`      | Send a test notification                                               |
| `o`      | Open the selected file or finding of the details | `y`, `Y` | Copy the JSON line of the run, the command                             |
| `Ctrl+W` | Save session values to `[watch]`                 | `Tab`    | Next part (state, session, notifications, hook, export, runs, details) |

Mouse: click the buttons; click a run row selects it; double-click opens its details; click the header part `live`
starts or stops live mode (plan 01 section 4); click a file or finding of the details opens it; right-click a run row
opens its context menu (`Copy JSON line`, `Open changed files`, `Show hook output`, `Show log`).

## 14. Jobs and locks

| Action                    | Kind                        | Group                           | Equivalent command line                  |
|---------------------------|-----------------------------|---------------------------------|------------------------------------------|
| Live session              | `live`                      | `free` (no file lock)           | `jccs watch ...` (section 2.3)           |
| Each run                  | `check`                     | `analysis`, shared `write_lock` | `jccs check --no-history <run settings>` |
| Hook                      | inside the run's `live` job | -                               | `--on-change`                            |
| Test notification         | `read`                      | `free`                          | -                                        |
| Save to `[watch]`         | `config-write`              | `write`                         | -                                        |
| Report rewrite, JSON line | inside the `live` job       | -                               | `--report`, `-f json`                    |

- The Jobs panel shows the live job with its state and run count; `Cancel` on it stops the session.
- Each run is also listed in the Jobs panel as a `check` job titled `Live run #8`; finished live runs are folded into
  the live job row to keep the panel readable (TODO, section 17).

## 15. Coverage

| Flag (`00-coverage.md` section 4.3) | Control                                                   | Section  |
|-------------------------------------|-----------------------------------------------------------|----------|
| Every shared `check` flag           | Run settings (plan 04); live runs use them, `-S` included | 2.3, 5.1 |
| `--interval`, `--debounce`          | Session fields, `Save to [watch]`                         | 4.4      |
| `--no-clear`                        | Console only (UIC-07)                                     | -        |
| `--notify`, `--notify-on`           | Desktop notifications toggle, `When` select               | 6        |
| `--on-change`                       | Hook field with confirmation                              | 7        |
| `-f json`, `--report`               | JSON lines file, report targets                           | 8        |

## 16. Decisions

| ID       | Topic          | Decision                                                                                                                                       | Status      |
|----------|----------------|------------------------------------------------------------------------------------------------------------------------------------------------|-------------|
| `UIL-01` | Live session   | One `live` job drives `Poller` with the plan 14 loop rules; each run is a `check` job; the watch loop and bookkeeping are shared code (UIJ-07) | implemented |
| `UIL-02` | Run settings   | Live runs use every run setting, `-S` included; they are never recorded; since-last stays a display filter                                     | implemented |
| `UIL-03` | Command line   | The Live tab shows the equivalent `jccs watch` line and lists what `watch` cannot express                                                      | implemented |
| `UIL-04` | Start          | `w`, the header or `--watch`; an invalid configuration starts the session with an error run (W14 differs); not restored across sessions        | implemented |
| `UIL-05` | Session fields | Interval and debounce per session with the W1 and W2 ranges; saved to the project `[watch]` only, never to the global file                     | implemented |
| `UIL-06` | Auto back-off  | Effective interval doubles when polls are slow, up to 10 s, and returns; on by default                                                         | implemented |
| `UIL-07` | Pause          | `p` pauses polling and keeps references; automatic during suspend and tree-changing jobs                                                       | implemented |
| `UIL-08` | Notifications  | Toggle, trigger select, backend detection on enable, test, failures shown, off after 3 failures                                                | implemented |
| `UIL-09` | Hook           | Session-only command, confirmed per text, run with `/bin/sh -c` in its own process group, Kill, output pane                                    | implemented |
| `UIL-10` | Exports        | JSON lines file truncated at start; report targets rewritten each run; watched paths refused                                                   | implemented |
| `UIL-11` | Run log        | In memory, 1 000 rows, session separators, details with new and fixed findings                                                                 | implemented |
| `UIL-12` | Propagation    | Place kept by fingerprint; `Live` column and 5 s highlight; removed rows; marks and folds kept                                                 | partial     |
| `UIL-13` | Manual runs    | `r` runs now or queues one run; an analysis settings change runs at once                                                                       | implemented |
| `UIL-14` | Writes         | The check after a write is the live run, then a new snapshot; supersedes the "no special case" bullet of plan 17 section 7.1                   | implemented |
| `UIL-15` | Error runs     | No modal by itself; banner, one toast per streak, last good report kept; supersedes plan 17 section 7.1 on `ErrorModal`                        | implemented |
| `UIL-16` | Toasts         | Table of section 12, rate limit 2 s, `live new` filter on click; supersedes the click target of plan 17 section 7.2                            | implemented |
| `UIL-17` | Project switch | Live mode follows the open project                                                                                                             | implemented |

## 17. Invariants and limits

INVARIANT: live mode never applies a fix and never records history (`JT_UI_JCCS_Live`).
INVARIANT: for the same sequence of changes, live runs give the same new and fixed counts, notifications and hook
           environment as `jccs watch` (shared bookkeeping, fake poller and clock, `JT_UI_JCCS_Live`).
INVARIANT: the hook is the only command the UI runs through a shell, and only after its confirmation in the session.
INVARIANT: notification command lines are argument lists (`sources/integrations/notify/notifier.py`).
INVARIANT: export files and `.JCCS/` writes never start a live run (section 8.3, plan 14 section 2.2).
LIMIT:     auto back-off delays the detection of changes on slow trees by up to 10 s.
LIMIT:     battery and power state are not read; the interval does not follow them.
LIMIT:     a running hook delays the next poll until it exits, as in `jccs watch`.
LIMIT:     a `watch` started from the console polls on its own, beside the live session.
TODO:      the 5 s highlight of the rows a live run adds, and the footer line `The selected finding is gone.` when
           the selected row is gone (section 10, UIL-12): the `Live` column and the kept selection exist.
TODO:      fold the finished live runs into the live job row of the Jobs panel (section 14): each run is its own
           `check` row (`sources/ui/overlays/jobs_panel.py:JobsTable`).

## 18. Open questions

1. Should live mode pause when the terminal loses focus (Textual focus events), to save power? Proposed: no, the user
   expects notifications while working in the editor.
2. Should a hook be remembered across sessions and confirmed again at each start, instead of typed again?
3. Should live runs record history on request (one row per N minutes), for long sessions?
