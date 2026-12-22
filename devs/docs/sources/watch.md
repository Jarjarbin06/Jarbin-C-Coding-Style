# watch

Code:    sources/watch/
Plans:   devs/plans/14-watch-and-shell.md, devs/plans/02-cli-specification.md, devs/plans/17-terminal-ui.md,
         devs/plans/ui/05-live-mode.md, devs/plans/25-inline-suppression.md, devs/plans/36-speed-and-review.md
Checked: 2026-12-22

The session of `jccs watch`: what is polled, the loop and its debounce, one run, the frames, the JSON lines, the
report files, the `--on-change` hook and the alternate screen.

## 1. Responsibility

`sources/watch/` runs the check again after each change and shows the result. The handler
(`sources/subcommands/watch/handler.py`, `devs/docs/sources/subcommands.md` §16) validates the flags, merges the
settings and builds the objects of this package; `run_watch` drives them.

- It calls the engine through `sources/engine/api.py:check_project` and `hide_below` only.
- It reuses the public helpers of `sources/subcommands/check/handler.py` (`CheckSettings`, `render_check_report`,
  `check_report_view`, `check_render_options`, `write_run_status`) so that a run renders exactly like `check`.
- It MUST NOT record history or write the snapshot, and MUST NOT apply a fix (plan 14 §2.12).
- It MUST NOT stop the session on an error of a run: a `JccsError` becomes an error run (WATCH-05).
- `poller.py` and `loop.py` do not import the engine. The live mode of `jccs ui` (`sources/ui/backend/live.py`, ui/05
  UIL-01, UIJ-07) reuses `loop.py:WatchStepper` and the module-level helpers of `session.py` (section 6.1), not
  `WatchSession` nor `watch_loop`.

## 2. Files

| File         | Holds                                                                                                                 |
|--------------|-----------------------------------------------------------------------------------------------------------------------|
| `poller.py`  | `Stamp`, `Snapshot`, `Poller` (`snapshot`, `_walk`, `_stat`, `_excluded`), `changed_paths`                            |
| `loop.py`    | `Polling`, `Running` (protocols), `Keyboard` (`wait`), `key_of`, `WatchStepper`, `watch_loop`                         |
| `session.py` | `WatchSettings`, `RunOutcome`, `WatchSession` (`run`, `frame`, `json_line`, `stop`), `FOOTER`                         |
| `session.py` | Helpers: `fingerprints`, `counted_fingerprints`, `new_and_fixed`, `new_fixed_suppressed`, `notification`, `hook_runs` |
| `session.py` | Helpers: `hook_environment`, `run_json_line`, `stop_json_line`, `write_report_targets`                                |
| `screen.py`  | `Screen` (`start`, `draw`, `stop`): alternate screen through `jarbin_toolkit_console`                                 |

## 3. Data flow

```text
subcommands/watch/handler.py:run_watch
  |  build_session -> WatchSession, Poller, WatchSettings
  v
watch/screen.py:Screen.start                      alternate screen (redraw mode only)
watch/session.py:WatchSession.run                 first run
watch/loop.py:watch_loop
  |   WatchStepper.step --- snapshot ---> watch/poller.py:Poller.snapshot (os.scandir, stat)
  |   Keyboard.wait(WatchStepper.delay)  <- stdin (terminal only)
  |   changed_paths(before, after)
  v
watch/session.py:WatchSession.run(changed)
  -> engine/api.py:check_project -> hide_below
  -> subcommands/check/handler.py:write_run_status -> <root>/.JCCS/status
  -> _render -> Screen.draw (frame) | stdout (JSON line)
  -> _write_reports -> outputs/report.py:write_atomically
  -> _notify -> integrations/notify/notifier.py:should_notify, Notifier.send
  -> _hook -> /bin/sh -c <command>
WatchSession.stop -> stop JSON line | Screen.stop (normal screen, last frame)
```

## 4. Poller

`Poller.snapshot` maps each polled path (absolute, as text) to `(st_mtime_ns, st_size)`:

| Input                    | How                                                                                  |
|--------------------------|--------------------------------------------------------------------------------------|
| `targets` (or the root)  | A file is stat-ed; a directory is walked with `os.scandir`                           |
| Walked entries           | Kept by `_source`: `assign_kind` with the addon `kinds` and `[files]`, else vanilla  |
| `inputs`                 | Stat-ed on every poll; an absent file is `(-1, -1)`, so its creation is a change     |
| `input_directories`      | Every `*.ini` under them (`rglob`), stat-ed                                          |

A walked file without extension that `assign_kind` puts in `other` is read for its first `SHEBANG_HEAD_BYTES` (256)
when a kind of `kinds` has a shebang claim (`_has_shebang_claims`), and kept when its shebang makes it a source (plan
36, POLISH-05): the `jccs ui` live mode uses the same poller (`build_poller`).

- The walk skips names starting with `.` (so `.git` and `.JCCS` are never entered) and does not follow symlinks
  (`is_dir` and `is_file` with `follow_symlinks=False`).
- `_excluded` prunes a directory or skips a file whose root-relative path matches an `exclude` glob
  (`sources/utils/globs.py:match_any_glob`) or starts with `<pattern>/`. The handler passes `-e` plus
  `[jccs] exclude`.
- An `OSError` on one entry or directory skips it; a poll never raises.
- `changed_paths(before, after, root)` returns the sorted paths added, removed or with another stamp, relative to the
  root when inside it.

The footer count (`WatchSession.watched`) is the number of stamps with `st_mtime_ns >= 0` in the first snapshot:
sources plus the config inputs that exist.

## 5. Loop

The states live in `WatchStepper(poller, root, debounce, clock)`, one poll per `step()`; the caller waits
`delay(interval)` between two steps (`debounce` while `debouncing`, else `interval`):

1. `start()`: take the reference snapshot and drop any debounce (STARTING).
2. IDLE: `step()` polls and compares with the reference; no change returns None.
3. DEBOUNCE: the first change records `started = clock()` and the changed paths. Each later `step()` polls again and
   accumulates the changes; it stays while a poll sees a new change and the time since `started` is below
   `debounce + WATCH_DEBOUNCE_CAP` (cap 2 s).
4. RUNNING: `step()` calls `start()` (new reference) and returns the sorted changed paths: a run is due.

`watch_loop(poller, session, keyboard, root, interval, debounce, clock)` drives a stepper:
`keyboard.wait(stepper.delay(interval))`, then `stepper.step()`, then `session.run(due)` when a run is due. Every wait
returns a `WatchKey` (`sources/enums.py`): `QUIT` ends the loop; `RERUN` (WATCH-16, plan 36 POLISH-12) runs at once
with the paths of the debounce so far (`stepper.changed`, often none) after `stepper.start()`, so the debounce does not
start a second run; `NONE` goes on. The live mode of `jccs ui` drives its own stepper in
its worker (`sources/ui/backend/live.py`).

`Keyboard.wait(timeout)`:

- stdin not a terminal: sleeps, never reads (EOF does not stop watch).
- terminal with a file descriptor: `select.select([fd], [], [], timeout)`; a ready line goes through `key_of`:
  `WATCH_QUIT_WORDS` (`q`, `quit`) gives `QUIT`, `WATCH_RERUN_WORDS` (`r`, `run`) gives `RERUN`, stripped and lower
  case; any other line gives `NONE` and the wait ends early.
- terminal without a file descriptor (test doubles): reads a line; sleeps unless it gives `QUIT` or `RERUN`.

## 6. Run

`WatchSession.run(changed)` increments `runs`, then:

| Step   | Success                                                              | `JccsError`                                       |
|--------|----------------------------------------------------------------------|---------------------------------------------------|
| Check  | `options()` then `check_project(start, options)`, `hide_below`       | Error `RunOutcome`, logged at `ERROR`             |
| Status | `write_run_status(root, options, check_settings, analysed)`          | Error status when the options were built          |
| Render | Frame or JSON line                                                   | Error frame or `error` JSON line                  |
| Report | `_write_reports(report)`                                             | Skipped: the previous files stay                  |
| Notify | `_notify(counted, outcome)`                                          | `_notify(None, outcome)`                          |
| Hook   | `_hook(outcome, counted)` when the exit code is `0` or `84`          | Skipped                                           |

- New, fixed and suppressed: `new_fixed_suppressed` compares the shown fingerprints (after `hide_below`) with
  `shown_before`, the shown set of the previous successful run, and with the fingerprints of
  `analysed.result.suppressed`; the first run gives `0`, `0` and `0`. A gone fingerprint now suppressed counts in
  `RunOutcome.suppressed`, never in `fixed` (plan 25 §7.6), as `--since-last` does. `counted_before` keeps the
  counted set for the notifications (`sources/engine/outcome.py:counts_toward_failure`).
- An error run keeps both reference sets and sets `last_error`, so the next successful run compares with the last
  successful one.
- The session log is one `RunLog` in `.JCCS/logs/` (scope `watch`): one line per run, one at stop.

### 6.1 Shared helpers

The decisions of a run are module-level functions of `session.py`, called by `WatchSession` and by the live mode of
`jccs ui`, so both behave the same (plan 14 §2.6 to §2.11):

| Function               | Returns                                                                         |
|------------------------|---------------------------------------------------------------------------------|
| `fingerprints`         | Fingerprints of the shown diagnostics of a report                               |
| `counted_fingerprints` | Fingerprints of the diagnostics that count toward failure                       |
| `new_and_fixed`        | `(new, fixed)` against the previous shown set; `(0, 0)` on the first run        |
| `new_fixed_suppressed` | `(new, fixed, suppressed)`: gone fingerprints now suppressed leave `fixed`      |
| `notification`         | `(title, body, critical)` of a run, or None when `--notify-on` sends nothing    |
| `hook_runs`            | Whether `--on-change` runs: after exit `0` or `84` only                         |
| `hook_environment`     | The base environment plus `JCCS_EXIT`, `JCCS_COUNTED`, `JCCS_NEW`, `JCCS_FIXED` |
| `run_json_line`        | The `run` or `error` JSON object of a run                                       |
| `stop_json_line`       | The `stop` JSON object                                                          |
| `write_report_targets` | Writes every `--report` file; returns `(path, reason)` of each failed write     |

## 7. Output

### 7.1 Frames

`WatchSession.frame(outcome, footer)`:

```text
jccs watch  <root>  run #<n>  <HH:MM:SS>  <duration> s

<render_check_report output, or "error: <first line>" and "waiting for a change...">
New: <n>  Fixed: <m>[  Suppressed: <k>][  (first run)]
<FOOTER, on a terminal only>
```

`Screen` shows frames:

| Mode    | When                                                             | `draw`                                                     |
|---------|------------------------------------------------------------------|------------------------------------------------------------|
| Redraw  | stdout is a terminal, `clear` is true, format text               | Cursor home, erase display, frame                          |
| Append  | `--no-clear`, `[watch] clear = false`, not a terminal, `-f json` | Frame below the previous one, after a blank line           |

- The report part is `render_check_report(report, check_settings, services)`, so `CheckSettings.group_by` and `top`
  (`--group-by`, `--top`) or `[jccs] group_by` give every frame the same layout; `--report text:` files follow it
  through `check_render_options` (`devs/docs/sources/subcommands.md` §4.5, §16).
- Redraw mode starts with `ScreenBuffer.xterm_alternate_with_cursor` and a hidden cursor (`Screen.start`). The user's
  scrollback is never erased.
- `Screen.stop(final)` shows the cursor, restores the normal screen and prints `final`: `WatchSession.stop` passes
  the last frame without its footer, so the last result stays visible after watch exits.
- The footer is added when `terminal` is true (stdout is a terminal and the format is text), in redraw and append
  modes.

### 7.2 JSON lines

With `-f json` (`WatchSession.json_lines`), `_render` writes one object per run and flushes:

| `kind`  | Keys                                                                                                                       |
|---------|----------------------------------------------------------------------------------------------------------------------------|
| `run`   | `schema_version`, `run`, `started_at` (UTC), `duration_ms`, `changed`, `exit_code`, `new`, `fixed`, `suppressed`, `report` |
| `error` | `schema_version`, `run`, `started_at`, `exit_code`, `message`                                                              |
| `stop`  | `schema_version`, `runs`                                                                                                   |

`report` is the `check -f json` document of the shown report (`check_report_view`, `render_report`). The schema
version is `WATCH_JSON_SCHEMA_VERSION` (`3`: `suppressed` of a `run` line, plan 25; `4`: the embedded report is the
JSON report `4`, plan 32).

### 7.3 Report files and hook

- `_write_reports` renders each `--report` target from the shown report and writes it with
  `sources/outputs/report.py:write_atomically`; a `ProjectEnvironmentError` becomes the warning
  `--report <path> not written: <message>`.
- `_hook` runs `["/bin/sh", "-c", command]` with `cwd=root`, stdin `DEVNULL`, the environment of the process and of
  `Services.env` plus `JCCS_EXIT`, `JCCS_COUNTED`, `JCCS_NEW`, `JCCS_FIXED`. Output is captured, then written: stdout
  to stdout (stderr with `-f json`), stderr to stderr. A non-zero exit gives `--on-change exited with <code>`; an
  `OSError` gives `--on-change could not start: <reason>`.

## 8. Extension points

| Change                  | Where                                                                               |
|-------------------------|-------------------------------------------------------------------------------------|
| Another polled input    | `sources/subcommands/watch/handler.py:build_poller` (`inputs`, `input_directories`) |
| Another key in the loop | A `WatchKey` member, its words in `sources/constants.py`, `key_of`, `watch_loop`    |
| Another JSON line field | `WatchSession.json_line`; bump `WATCH_JSON_SCHEMA_VERSION` for a breaking change    |
| Another hook variable   | `session.py:hook_environment`                                                       |
| Another run decision    | A helper of `session.py` (section 6.1), called by `WatchSession` and the UI         |

## 9. Invariants and limits

INVARIANT: an error of a run never stops the session (`WatchSession.run`;
`JT_APPLICATION_JCCS_Watch:JT_watch_session_runs`).
INVARIANT: the poller never enters a hidden directory, so writes of watch to `.JCCS/` never start a run
(`Poller._walk`).
INVARIANT: a burst of changes gives one run (`WatchStepper.step`; `JT_watch_poller_and_loop`), and a continuous
writer delays a run by at most `debounce + WATCH_DEBOUNCE_CAP` (`WatchStepper.step`).
INVARIANT: `jccs watch` and the live mode of `jccs ui` share the polling states and the run decisions
(`WatchStepper`, section 6.1 helpers).
INVARIANT: with `-f json`, stdout holds JSON lines only; the hook's stdout goes to stderr (`WatchSession._hook`).
INVARIANT: watch never records history nor writes the snapshot: the session never calls the recording step of
`check` (`JT_watch_first_run_and_quit` checks that no history file is created).
INVARIANT: a finding gone because a directive now suppresses it is counted as suppressed, never as fixed, in the
frame, the JSON line and `JCCS_FIXED` (`JT_ENGINE_JCCS_SuppressionInsights:JT_watch_new_fixed_suppressed`).
INVARIANT: the live mode of `jccs ui` counts Fixed like `jccs watch`: a finding a directive now suppresses is not fixed
(`sources/ui/backend/live.py:LiveBackend.new_and_fixed`, `sources/ui/tabs/live/session.py`).
INVARIANT: `r` + Enter during a debounce runs once, with the paths seen so far (`JT_APPLICATION_JCCS_Watch`, the loop
           test with `FakeKeyboard(rerun_at=...)`).
LIMIT:     a change that keeps the same size within the same `st_mtime_ns` tick is not seen.
LIMIT:     a poll stats every source file; its cost grows with the number of files.
LIMIT:     the hook and the notification command block polling while they run.
LIMIT:     the hook output is shown only when the hook exits, not while it runs.
LIMIT:     only C sources, headers and Makefiles start a run; another analysed file (a `README.md`) does not.
LIMIT:     a run started by a change of the global `config.ini` or of `[watch]` keys does not reload the watch settings.
