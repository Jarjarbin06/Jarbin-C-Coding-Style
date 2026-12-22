# 09: System

Code:    sources/ui/tabs/system/, sources/ui/backend/system.py, sources/ui/children.py
Plans:   17-terminal-ui.md, 00-coverage.md, 01-shell-and-navigation.md, 02-jobs-and-backend.md, 03-visual-design.md,
         08-project-and-setup.md, 11-testing-and-quality-assurance.md, 12-distribution-and-maintenance.md,
         14-watch-and-shell.md, 16-project-setup.md, 18-addon-system.md
Checked: 2026-12-17
Status:  partial
Version: 2.2.0
Prefix:  UIS-

The System tab of `jccs ui`: `doctor` with its repairs, `update` with channels, pins and rollback, the self-test
`jccs test` with live progress, `info`, shell completion and prompt, and the logs of JCCS.

## 1. Purpose and scope

In scope: tab `8` System and its sub-tabs Doctor, Update, Self-test, Info, Shell and Logs. They give a control to
`doctor`, `update`, `test`, `info`, `prompt` and every one of their flags, the global flags `--version` and
`--completion`, and the log flags of `check` on the reading side (plan `00-coverage.md` sections 4.1 and 4.7).

Out of scope: what the commands compute (plans 11, 12, 14, 16), the job model (plan `02-jobs-and-backend.md`), the
look of widgets (plan `03-visual-design.md`; widget names here are indicative), the run options that write logs
(Run panel, plan `04-check-findings-fixes.md`).

## 2. System tab

### 2.1 Sub-tabs

| Sub-tab   | Command                       | Needs a project            | Default focus  |
|-----------|-------------------------------|----------------------------|----------------|
| Doctor    | `doctor`                      | No (project group skipped) | Results tree   |
| Update    | `update`                      | No                         | Action buttons |
| Self-test | `test`                        | No                         | Test tree      |
| Info      | `info`, `--version`           | No (project values empty)  | Info list      |
| Shell     | `--completion`, `prompt`      | No (status preview empty)  | Shell selector |
| Logs      | `.JCCS/logs`, `<global>/logs` | No (global logs only)      | Log list       |

- `[` and `]` switch sub-tabs (plan 01). The System tab is enabled with or without a project.
- The tab and the sub-tab show the attention mark `•` of plan 01 section 2 in these cases (UIS-01):

| Mark on           | When                                                                                     | Cleared                        |
|-------------------|------------------------------------------------------------------------------------------|--------------------------------|
| System, Doctor    | The last doctor run of the session has at least one `error`                              | A run without `error`          |
| System, Update    | The last update check of the session found a newer release, or an update needs a restart | Restart, or a check up to date |
| System, Self-test | The last self-test of the session has a failure or an error                              | A passing run                  |
| System, Logs      | A crash log `ui-*.log` newer than the previous session start exists (section 8.5)        | The log is opened              |

### 2.2 Start-up doctor

Once per session, after the first paint and after the first check (or 2 s after start without a project), the app
runs `doctor --offline` as a `doctor` job in the `free` group (UIS-02). It feeds the Doctor sub-tab and the mark of
section 2.1; it writes nothing (doctor without `--fix`, SETUP-18) and uses no network (`--offline`, SETUP-15). It
shows no toast unless the result has an `error`: `Doctor: 1 error (System > Doctor)`.

The UI never uses the network on its own: update checks, release lists and online doctor runs start only from a user
action (UIS-03).

### 2.3 Child jobs

`test` and `update` run in a child interpreter (UIJ-02): `sources/ui/children.py:run_child` starts it through a
`ChildLauncher` (UIS-04):

- argv: `sys.executable -I -c '<install root put first on sys.path>; from sources.application import run; run()'
  <jccs argv>` (`child_command`), the command `bin/jccs` builds; never a shell.
- Environment: a copy of the UI environment; for dedicated controls `FORCE_COLOR` is unset and `NO_COLOR=1` is set, so
  that parsed output carries no ANSI; console jobs keep the colours of plan 02 section 5. `COLUMNS` is the width of
  the output view.
- stdout and stderr are read by one thread each, line by line, and posted to the job output at most every 50 ms
  (plan 02 section 5).
- stdin: `/dev/null`, since the UI passes `-y` after its own confirmation (UIJ-06).
- Cancel: `SIGINT`, then `SIGTERM`, then `SIGKILL`, 3 s apart (`CANCEL_GRACE`); the job ends `cancelled` with the
  exit code the child returned (130 for an interrupted command).
- Exit codes follow UIJ-01: 0, 10 and 84 are `done`; 1 to 5 are `failed`; 130 after a cancel is `cancelled`, 130
  without one is `failed` (`interrupted by a signal`).
- A child that cannot start (interpreter missing, `ENOEXEC`) ends `failed` with `Cannot start jccs: <reason>`.

## 3. Doctor

### 3.1 Layout

```text
+- jccs 2.2.0 -- ~/epitech/my_ls -- run #3 10:12:04 -- FAILED 12 ------------------------------------------------ [?] -+
| 0 Projects  1 Overview  2 Findings  3 Rules  4 Insights  5 Fixes  6 Live  7 Project  8 System•                       |
+----------------------------------------------------------------------------------------------------------------------+
| Doctor•  Update  Self-test  Info  Shell  Logs                                                                        |
+----------------------------------------------------------------------------------------------------------------------+
| Groups: [x] install [x] shell [x] project [x] global [x] integrations   [x] offline   [ Run (c) ] [ Repair (f) ]     |
| Last run 10:12:06 (offline, 0.3 s)   20 ok  1 warning  1 error  2 skipped   1 problem can be repaired                |
+----------------------------------------------------------------------+-----------------------------------------------+
| v install                                                            | shell.completion.zsh                error     |
|   ok       python          3.12.7 (>= 3.12 required)                 | ~/.zfunc/_jccs: old script, file name         |
|   ok       dependencies    5 pinned packages                         | completion fails                              |
|   ok       rules           42 built-in rules load                    |                                               |
|   ok       method          pipx                                      | Fix: jccs --completion zsh > ~/.zfunc/_jccs   |
|   warning  path            another jccs is first on PATH: /usr/lo..  | && rm -f ~/.zcompdump*                        |
|   skipped  update          offline                                   | Repairable (f): regenerate the file           |
|   ok       ui              textual <pin> (pinned)                    |                                               |
| v shell                                                              | Details                                       |
|   skipped  completion.bash not installed                             |   path   /home/user/.zfunc/_jccs              |
|>  error    completion.zsh  /home/user/.zfunc/_jccs: old script, ..   |   shell  zsh                                  |
|   skipped  completion.fish not installed                             |                                               |
|   ok       prompt          not installed (optional)                  | [ Copy fix ]  [ Copy as JSON ]                |
| > project  7 ok                                                      |                                               |
| > global   4 ok                                                      |                                               |
| > integrations  2 ok                                                 |                                               |
+----------------------------------------------------------------------+-----------------------------------------------+
| c run  o offline  f repair  X export JSON  l repair log  space toggle group  ? help                                  |
+----------------------------------------------------------------------------------------------------------------------+
```

- Left: a tree of groups in run order (`DoctorGroup`), each node with its counts; a group with only `ok` results is
  collapsed. Rows show the status word (always written, plan 17 UI-12), the short id, the message.
- Right: the selected result: id, status, message, fix hint (a command is shown in code style with `Copy fix`),
  `fixable`, and the `details` object as a key and value table.
- Group checkboxes are `--only`; all checked is no `--only`; none checked is refused (`Choose at least one group`).
  `offline` is `--offline`, checked by default (UIS-03); unchecking it shows `install.update makes one request with a
  3 s timeout`.
- `-r`: the open project root; without a project the project checks are `skipped` (`not inside a project`, D8).

### 3.2 Run

- `c` runs `sources/setup/doctor.py:run_checks` with the selected groups and the offline switch in a `doctor` job
  (`free` group); progress is `checks done / total` and the current group (plan 02 section 6). The equivalent command
  line is in the job: `jccs doctor -r ~/epitech/my_ls --only shell --only project --offline`.
- The tree is replaced when the job ends; while it runs, finished rows appear as they come and the others show
  `...`.
- A second `c` while a doctor job runs is refused with `Doctor is already running`.

### 3.3 Repair

- `f` is enabled when the last results hold at least one `fixable` result with status `warning` or `error`;
  otherwise disabled with `Nothing to repair` (D9).
- `ConfirmModal` lists the repairs, one line each, as the command prints them (`regenerate ~/.zfunc/_jccs`, `move
  ~/.JCCS-global/history.sqlite aside`), states `Repairs are local; corrupt files are moved, never deleted;
  shell files, packages and git hooks are never changed (SETUP-17)`, and has the primary `Apply 2 repairs`.
- On confirm, a `doctor` job in the `write` group (plan 02 section 4) runs the equivalent of `doctor --fix -y` with
  the same groups and offline switch: `Repair.apply` for each, then the checks again. A failed repair is reported
  and does not stop the others (plan 16 §4.7).
- The result shows the second run and a `Repairs` box (`done` or `failed` with the message of each). The repair log
  path `<global>/logs/doctor-<UTC timestamp>.log` is shown with `Open (l)`, which opens it in Logs.
- zsh repairs add the step `Run rm -f ~/.zcompdump*` with `Copy` (doctor never deletes it).
- Reload after a repair: Paths, Shell, and, when `project.directory` was repaired, the project (UIJ-05).

### 3.4 Export

`X` opens the export dialog with format `json` only and a path (default `jccs-doctor.json` in the project root or
`~`): the payload is the `doctor --json` object of plan 16 §4.5 (`schema_version`, `checks`, `summary`, `repairs`)
rendered by the function the command uses (UIJ-07). `Copy as JSON` copies the selected result as its JSON entry.
The support text of plan 12 §11 (`jccs doctor --offline --json`) is offered as `Copy support report` in the menu.

### 3.5 States

| State                                | Display                                                                                  |
|--------------------------------------|------------------------------------------------------------------------------------------|
| No run yet (start-up doctor pending) | `Doctor has not run yet. c runs it.` with a spinner when the start-up run is queued      |
| Outside a project                    | `project` group shows `skipped  not inside a project`                                    |
| No global directory                  | `global.directory ok  not created yet` (plan 16 §4.3); repairs on it disabled            |
| Online check fails or times out      | `install.update warning  could not check for updates: <reason>` (never an error)         |
| A check raises (bug)                 | Job `failed`; `ErrorModal` with `Copy` and the job log; previous results kept and dimmed |
| Repair fails (permission)            | `failed` line in `Repairs` with the system error; the result stays `error`               |
| 3.0.0 addons group                   | Group `addons` after `project` (plan 16 §4.10); `--no-addons` marks it `skipped`         |

## 4. Update

### 4.1 Layout

```text
+- jccs 2.2.0 -- ~/epitech/my_ls -- run #3 10:12:04 -- FAILED 12 ------------------------------------------------ [?] -+
| 0 Projects  1 Overview  2 Findings  3 Rules  4 Insights  5 Fixes  6 Live  7 Project  8 System•                       |
+----------------------------------------------------------------------------------------------------------------------+
| Doctor  Update•  Self-test  Info  Shell  Logs                                                                        |
+----------------------------------------------------------------------------------------------------------------------+
| Installed     jccs 2.2.0                                Channel   (o) stable  ( ) beta                               |
| Method        pypi (pipx)                               Pin       none                                               |
| Location      ~/.local/share/pipx/venvs/jarbin-c-coding-style                                                        |
| Updatable     yes                                       Previous  2.1.0 (rollback available)                         |
| Last check    10:20:31  update available: 3.0.0 (stable)                                                             |
+----------------------------------------------------------------------------------------------------------------------+
| [ Check (c) ]  [ Notes (n) ]  [ Update to 3.0.0 (u) ]  [ Pin a version (p) ]  [ Roll back to 2.1.0 (b) ]             |
+----------------------------------------------------------------------------------------------------------------------+
| Release notes 3.0.0                                                                                       [ Copy ]   |
| ### Added                                                                                                            |
| - jccs addons: list, show and check installed addons (plan 18).                                                      |
| - Configuration schema 3: [jccs] languages, [addons], [addon:<name>], [files].                                       |
| ...                                                                                                                  |
+----------------------------------------------------------------------------------------------------------------------+
| c check  n notes  u update  p pin  b roll back  C channel  ? help                                                    |
+----------------------------------------------------------------------------------------------------------------------+
```

- The top block reads without network, in a `read` job: the install target of
  `sources/integrations/update/installers.py:detect_install` (method, installer, location, `problem`) and the update
  state of `sources/integrations/update/state.py:load_state` (channel, pin, previous install). These are reads of
  local files; plan 02 section 3 runs every `update` command line in a child, and reading this state in a thread is
  not one (UIS-05).
- `Last check` is the result of the last check of the session; no check runs on its own (UIS-03).
- Default focus: the `Check` button.

### 4.2 Actions

Every action is the command line in a child job (UIJ-02), with `--json` so that the result is structured:

| Action            | Command line                                            | Group     | Confirmation                                                                          |
|-------------------|---------------------------------------------------------|-----------|---------------------------------------------------------------------------------------|
| `c` Check         | `jccs update --check --json [--channel beta]`           | `free`    | none                                                                                  |
| `n` Notes         | `jccs update --notes --json [--pin <version>]`          | `free`    | none                                                                                  |
| `u` Update        | `jccs update -y --json [--channel <c>]`                 | `install` | `ConfirmModal` (section 4.3)                                                          |
| `p` Pin a version | `jccs update --pin <version> -y --json [--channel <c>]` | `install` | version picker, then `ConfirmModal`                                                   |
| `p` then `latest` | `jccs update --pin latest -y --json [--channel <c>]`    | `install` | `ConfirmModal` `Remove the pin and install the latest ...`                            |
| `b` Roll back     | `jccs update --rollback -y --json`                      | `install` | `ConfirmModal` naming the previous version; removes the pin                           |
| `C` Channel       | Next update, pin or check uses it                       | -         | none; the channel is remembered by `update` once an install runs with it (plan 12 §8) |

- Check and notes install nothing: they run in the `free` group, in parallel with other work (UIS-17); every other
  action is `install`.
- `--check` exits 10 when an update is available: a `done` result (UIJ-01), shown as `update available: <v>`.
- Notes show the `CHANGELOG.md` section returned in `notes`, rendered as Markdown (Textual `Markdown` widget), with
  `Copy`. With a pin selected in the picker, notes are those of that version.
- `install` jobs are exclusive (plan 02 section 4): queued jobs wait, new jobs are refused with `Update in progress`.
  The update starts only when no `write` job runs; running read jobs are cancelled first, after the confirmation
  says so (`2 running jobs will be cancelled`).

### 4.3 Update confirmation and progress

- `ConfirmModal`: `Update jccs 2.2.0 (pipx) to 3.0.0?`, the installer command that will run (`pipx install --force
  jarbin-c-coding-style==3.0.0`, from `manual_command`), the notes link, the note `Your projects, history and settings
  are kept (plan 12 §10.3)`, and, with unsaved configuration drafts, `Save or discard 2 unsaved changes first` (the
  button is disabled until then, since a restart follows).
- 3.0.0: the addon constraint check of plan 12 §8 (DIST-17) runs before the modal in a `read` job; addons that would
  become `invalid` are listed in the modal.
- Progress: `ProgressModal` (plan 01 section 11) with an indeterminate bar and the last stderr line of the child as
  the stage (`download`, `install`, `verify` when the installer prints them); `Run in background` keeps the job in the
  jobs panel; there is no `Cancel` once the child started installing (plan 12 rollback rules apply to an interrupt).

### 4.4 After an update

- `result` `updated`: `ConfirmModal` `Restart jccs ui?` (`JCCS was updated. The UI still runs the old code until it
  restarts.`) with `Restart now` (default) and `Later` (UIS-06).
- `Restart now`: the app waits for running write jobs, saves the session state (UIN-08), exits, and runs `os.execv`
  of the same `jccs ui` argv (UIJ-05). Live mode and its hook stop first.
- `Later`: the System and Update marks stay; a header part `restart needed` is shown; jobs keep running in the old
  process. The console prints `jccs was updated to 3.0.0; this session still runs 2.2.0` before each command.
- `result` `up_to_date` or `pinned`: toast with the text of the command; no restart.
- A pin, `--pin latest` and a rollback that install a version follow the same restart flow.

### 4.5 Pin picker

`p` opens a `ChoiceModal` of releases (UIS-07):

- The list comes from `available_releases(target, fetch, environment)` with the `select` rules of the channel
  (stable hides pre-releases), in a `read` thread job with the network timeout of plan 12 §8 (15 s); no command line
  prints this list, and fetching it changes nothing.
- Rows: version, date when the source gives it, `installed`, `pinned`, `latest`; `latest` at the top removes the pin.
- Choosing a row shows its notes (`--notes --pin <v>`) under the list before the confirmation.

### 4.6 States

| State                            | Display                                                                                                                              |
|----------------------------------|--------------------------------------------------------------------------------------------------------------------------------------|
| Method `unknown`                 | Actions disabled except Check; `Install method unknown: update JCCS by hand` with the reinstall hint of doctor `install.method`      |
| Not updatable (`problem` set)    | Update, Pin, Roll back disabled with the problem (`system Python`, `git checkout has local changes`) and the manual command (`Copy`) |
| Network down, DNS, TLS, timeout  | Child exits 4; the result line shows `Could not reach <service>: <reason>` and `Retry`; proxy hint `HTTPS_PROXY`                     |
| No release on the channel        | `no release on the beta channel` (exit 0)                                                                                            |
| Unknown version in the picker    | Cannot happen from the picker; from the console, exit 2 with `Recent releases: ...`                                                  |
| Nothing to roll back             | Roll back disabled with `No previous install recorded`                                                                               |
| Permission denied during install | Child exits 4; `ErrorModal` with the message; nothing to restart                                                                     |
| Checksum mismatch (binary)       | Child exits 4; `ErrorModal` `The download does not match its .sha256`                                                                |
| Standalone binary                | `jccs ui` exits 4 there (plan 12 §6): the screen never runs from a binary                                                            |
| Child fails to start or crashes  | Job `failed`; `ErrorModal` with the stderr tail and `Show log`                                                                       |
| Pinned                           | Header `Pin 2.2.0`; Check says `pinned to 2.2.0 (latest stable: 3.0.0)`; Update replaced by `Pin latest`                             |

## 5. Self-test

### 5.1 Layout

```text
+- jccs 2.2.0 -- ~/epitech/my_ls -- run #3 10:12:04 -- FAILED 12 ------------------------------------------------ [?] -+
| 0 Projects  1 Overview  2 Findings  3 Rules  4 Insights  5 Fixes  6 Live  7 Project  8 System                        |
+----------------------------------------------------------------------------------------------------------------------+
| Doctor  Update  Self-test  Info  Shell  Logs                                                                         |
+----------------------------------------------------------------------------------------------------------------------+
| Filter [ jartest/APPLICATION/*    ] 212 of 549 match    Seed [ 1234 ] [Random]    Timeout [ 10 ] s    [ Run (t) ]    |
| [##################################.........................]  [131/212]  0:41  128 passed  2 failed  1 error        |
| running: jartest/APPLICATION/Watch/watch_refusals                                                                    |
+----------------------------------------+-----------------------------------------------------------------------------+
| Tests                                  | Status  Test                                                       Time     |
| v selftest              (37)           |>FAIL    jartest/APPLICATION/Init/init_wizard                       2.31 s   |
|   > environment         (3)            | ERROR   jartest/APPLICATION/Doctor/doctor_fix                      0.12 s   |
|   > examples            (25)           | FAIL    jartest/APPLICATION/Watch/watch_notify                     1.02 s   |
|   > golden              (9)            | PASS    jartest/APPLICATION/Check/check_since_last                 0.44 s   |
| v jartest               (512)          | PASS    jartest/APPLICATION/Check/check_group_by                   0.38 s   |
|   v APPLICATION         (212)  *       | ...                                                                         |
|     > Check             (41)           +-----------------------------------------------------------------------------|
|     > Init              (6)            | FAIL jartest/APPLICATION/Init/init_wizard                                   |
|     > Watch             (18)           |     assertion failed: exit code 0 != 2                                      |
|   > CLI                 (88)           |     output:                                                                 |
|   > ENGINE              (97)           |       jccs init: set up /tmp/jt-81/project                                  |
|                                        |       Preset (none, epitech, relaxed, strict) [epitech]:                    |
+----------------------------------------+-----------------------------------------------------------------------------+
| t run  T rerun failed  c cancel  l reload list  X export  F failures only  / search  ? help                          |
+----------------------------------------------------------------------------------------------------------------------+
```

- Left: the tree of test ids from `jccs test --list -f json` (child job, `free` group, on entering the sub-tab and on
  `l`), grouped by the `/` segments of the ids, with counts. `jartest/...` is absent with the notice of the command
  when the suite is unavailable (`JarTest suite skipped: <reason>`), shown as a banner.
- Right top: results of the current or last run, in execution order; sortable (status, id, time); `F` shows failures
  and errors only.
- Right bottom: the selected result: status, id, message, captured output (scrollable, searchable).
- Default focus: the tree.

### 5.2 Selection

- Choosing a tree node sets the filter to `<node id>/*` (a group) or the exact id (a test); typing in `Filter` edits
  the glob directly. One run has one filter, as `--filter` takes one pattern (UIS-08).
- The match count is computed on the listed ids with the matching rule of `sources/subcommands/test/runner.py:matches`
  (glob or group prefix), reached through the backend (UIJ-07). `0 match` disables Run, as the command would exit 2.
- `Seed`: empty (declaration order) or an integer; `Random` fills a random 32-bit seed, so that the run can be
  repeated.
- `Timeout`: empty (none) or seconds > 0; disabled with `Needs POSIX interval timers` when
  `timeout_supported()` is false.
- `--list` conflicts with `--seed` and `--timeout`: the listing job never passes them.

### 5.3 Run and progress

- `t` runs a `selftest` child job (UIJ-02) in the `free` group:
  `jccs test [--filter <glob>] [--seed <n>] [--timeout <s>] -f json -o <session dir>/selftest-<job id>.json`.
- The child's stderr is a pseudo-terminal (`pty.openpty`) and its stdout a pipe (UIS-09). With `-o`, `run_test`
  streams the per-test lines to stderr only when stderr is a terminal; the pseudo-terminal keeps that rule without a
  change to `test`. The UI parses each line (`[ 12/499] PASS  <id>  (1.2 ms)`, ANSI removed) into the progress bar,
  the counters, the current id and a provisional row.
- When the child ends, the JSON report (`schema_version`, `seed`, `summary`, `tests` with `id`, `suite`, `status`,
  `duration_ms`, `message`, `output`) replaces the provisional rows; it is the only source of messages and outputs.
- Plan 02 section 6 says progress is parsed from the child stdout; with `-o` the lines are on stderr, so UIS-09
  refines that row (same lines, other stream).
- ETA: mean duration of the finished tests times the remaining count, shown after 10 tests.
- The job title holds the equivalent command without the `-o` of the session file.

### 5.4 Cancel, failures, rerun

- `c` cancels: `SIGINT` to the child (section 2.3). The command stops at once with exit 130 and writes no report;
  the table keeps the provisional rows (status and time, no message) under the banner `Interrupted after 131 of 212
  tests`. Plan 02 section 9 says the self-test "stops after the current case and reports"; it does not report
  (`run_cases` has no interrupt handling), so the UI keeps what it parsed (UIS-10).
- Exit 84 (a failure or an error) is a `done` result (UIJ-01); the System and Self-test marks are set.
- Exit 2 (no match, unsupported timeout), exit 4 (JarTest suite targeted but unavailable): job `failed`, the message
  of the command under the filter, nothing in the table changes.
- `T` reruns the failed and errored tests of the last run: one child job per id with `--filter <id>` and the same
  seed and timeout, queued one after the other (at most 20; more asks to rerun their common groups instead). Results
  replace the rows of the same id, marked `rerun` (UIS-08).

### 5.5 Export

`X` opens the export dialog: format `text`, `json` or `junit` and a path (default `jccs-test.<ext>` in the project
root or `~`) (UIS-11):

- `json` copies the report file of the run.
- `text` and `junit` are rendered from that report by `render_text` and `render_junit` of
  `sources/subcommands/test/render.py`, reachable from a report document through the backend (UIJ-07: the loader
  `sources/ui/backend/system.py:report_results` turns the JSON `tests` back into `TestResult` values, without
  behaviour change). The text export is the text the command prints with `-o`, colours off.
- An interrupted run has no report: export is disabled with `The run was interrupted; no report was written`.
- The written file follows `write_atomically` (plan 08 of the root plans); an error shows `ErrorModal`.

### 5.6 States

| State                                         | Display                                                                        |
|-----------------------------------------------|--------------------------------------------------------------------------------|
| Listing running                               | Tree skeleton; Run enabled with the default filter only after the list arrives |
| JarTest suite unavailable (installed package) | Banner with the notice; tree has `selftest` only                               |
| A self-test already running                   | Run replaced by `Running (c cancels)`; a second run is refused                 |
| Update in progress                            | Run refused with `Update in progress` (plan 02 `install` group)                |
| Child crash (exit 1)                          | Job `failed`; `ErrorModal` with the stderr tail; partial rows kept             |
| 3.0.0 addons                                  | Tree gains `addons/<name>/...`; `--no-addons` removes them (plan 18 §12.3)     |

## 6. Info

```text
+- jccs 2.2.0 -- ~/epitech/my_ls -- FAILED 12 --------------------------- [?] -+
| 0 Projects 1 Overview 2 Findings 3 Rules 4 Insights 5 Fixes 6 Live 7 Pro..   |
+------------------------------------------------------------------------------+
| Doctor  Update  Self-test  Info  Shell  Logs                                 |
+------------------------------------------------------------------------------+
| Key            Value                                                         |
|>version        2.2.0                           jccs 2.2.0 by <author>        |
| author         <author>                                                      |
| contact        <contact address>                                             |
| build          pypi 2.2.0, commit 1a2b3c4, Python 3.12.7                     |
| rules count    42 rules (40 built-in, 2 custom), 9 categories                |
| config path    ~/epitech/my_ls/.JCCS/.jccs.ini  (8 paths)                    |
| check env      7 ok, 0 warning, 0 fail                                       |
| schema         check report JSON schema               [ View ]               |
| license        MIT  https://...  LICENSE              [ View ]               |
| ui             textual <pin>, state ~/.JCCS-global/ui/state.json             |
| terminal       120x40, truecolor, mouse on, UTF-8                            |
|                                                                              |
|                                                                              |
+------------------------------------------------------------------------------+
| Enter details  y copy value  p copy plain  o copy JSON  ? help               |
+------------------------------------------------------------------------------+
```

- One row per `info` query flag, in the order of `INFO_FLAGS` (UIS-12): `--version`, `--author`, `--contact`,
  `--build`, `--rules-count`, `--config-path`, `--check-env`, `--schema`, `--license`; then two UI rows: `ui`
  (Textual version and its pin, the session state file of plan 01 UIN-08) and `terminal` (size, colour depth, mouse,
  encoding), useful in bug reports. The `version` row also shows the line of the global `-v`.
- Values come from the functions of `jccs info` in `sources/setup/info.py` (`info_value`, `info_summary`,
  `environment_checks`), through `SystemBackend.info_body` (UIJ-07); one `read` job fills the list.
- `Enter` opens the detail of a row:

| Row           | Detail                                                                                                               |
|---------------|----------------------------------------------------------------------------------------------------------------------|
| `build`       | Every key of the build object (source, version, commit, date, Python, platform)                                      |
| `rules count` | categories, rules, builtin, custom, checks, fixable_checks; `Open Rules`                                             |
| `config path` | The `--paths` entries; `Open Paths` (plan `08-project-and-setup.md` section 8)                                       |
| `check env`   | One row per check with `ok`, `warn`, `fail` and the text; `Run doctor` (Doctor is the superset)                      |
| `schema`      | The JSON schema of `check --format json`, in a JSON viewer: collapsible tree, raw view, search, `Copy`, `Save as...` |
| `license`     | SPDX id, URL (`Copy`), and the local `LICENSE` file text in a read-only viewer when it exists                        |

- `y` copies the value of the row; `p` copies the whole `info --plain` text (`key=value` lines, nested keys joined
  with dots); `o` copies the `info --json` object. Both are produced by the functions of the command
  (`sources/setup/info.py:render_plain`, the `info_summary` object), so the text equals the command output.
- Invalid project configuration: `rules count` and `config path` show `unavailable: <loader message>` (the summary
  keeps working, as `info_summary` sets them to null); `Open in Configuration`.
- Outside a project: values of the current directory, as `jccs info` there.
- 3.0.0: an `addons` row (`info --addons`), and `rules count` per package.

## 7. Shell

### 7.1 Layout

```text
+- jccs 2.2.0 -- ~/epitech/my_ls -- run #3 10:12:04 -- FAILED 12 ------------------------------------------------ [?] -+
| 0 Projects  1 Overview  2 Findings  3 Rules  4 Insights  5 Fixes  6 Live  7 Project  8 System                        |
+----------------------------------------------------------------------------------------------------------------------+
| Doctor  Update  Self-test  Info  Shell  Logs                                                                         |
+----------------------------------------------------------------------------------------------------------------------+
| Login shell: zsh ($SHELL=/bin/zsh)                                                                                   |
+-------------------------------------------------------+--------------------------------------------------------------+
| Completion                                            | Prompt                                                       |
|  Shell  Status   Path                                 |  Shell    ( ) bash  (o) zsh  ( ) fish  ( ) p10k              |
|  bash   skipped  not installed                        |  Symbols  ( ) ascii (o) unicode ( ) nerd  [Save as default]  |
|> zsh    error    ~/.zfunc/_jccs: old script           |  Status   installed: ~/.zshrc sources ~/.jccs-prompt.zsh     |
|  fish   skipped  not installed                        |  Preview  pass  ✔ jccs    fail  ✘ 12    error  ! jccs        |
|                                                       |  Current  ✘ 12~   (fail, 12 counted, 2 h old)                |
| [ Install (i) ]  [ View script (v) ]  [ Save as (e) ] |                                                              |
|                                                       |  Snippet                       [ Copy ]  [ Save as (p) ]     |
| Install writes ~/.zfunc/_jccs (JCCS file of 2.1.0,    |  # jccs 2.2.0 prompt segment for zsh (symbols: unicode)      |
| replaced). Then add to ~/.zshrc, before compinit:     |  # Add to ~/.zshrc, after any prompt framework.              |
|   fpath=(~/.zfunc $fpath)                    [ Copy ] |  ...                                                         |
| and run: rm -f ~/.zcompdump*                 [ Copy ] |  Install: jccs prompt --shell zsh > ~/.jccs-prompt.zsh       |
| JCCS never edits your shell files.                    |  then add to ~/.zshrc: source ~/.jccs-prompt.zsh             |
+-------------------------------------------------------+--------------------------------------------------------------+
| i install  v view script  e save script  p save snippet  ? help                                                      |
+----------------------------------------------------------------------------------------------------------------------+
```

- Default focus: the completion table on the row of the login shell (`sources/setup/shells.py:login_shell`).

### 7.2 Completion

- Status rows are the `shell.completion.*` results of doctor (`run_checks` with the `shell` group, offline) in a
  `read` job, with the decision table of plan 16 §4.4: `ok current`, `ok loaded at start-up`, `warning stale`,
  `warning not installed`, `warning not generated by jccs`, `error old script`, `skipped` (UIS-13).
- `v` shows the script of the selected shell, `sources/cli/completion.py:generate_completion(<root spec>, <shell>)`,
  the bytes of `jccs --completion <shell>`, in a read-only viewer with `Copy`.
- `e` saves it to a chosen file (`export` job, `write_atomically`), as `jccs --completion <shell> > <file>` does.
- `i` installs it for the selected shell at the first candidate path of plan 16 §3.7 (bash
  `${XDG_DATA_HOME:-~/.local/share}/bash-completion/completions/jccs`, zsh `${ZDOTDIR:-~}/.zfunc/_jccs`, fish
  `${XDG_CONFIG_HOME:-~/.config}/fish/completions/jccs.fish`), with the rules of `init --completion`: identical bytes
  `keep`, a JCCS file of any version `replace`, any other file needs `Replace it (a backup is kept)`, parent
  directories created, rc files read and never written (SETUP-35). It runs the completion step of `init`, made
  callable for a given shell without the rest of `init` (UIJ-07), in a `config-write` job (UIS-14).
- `init --completion` installs for `$SHELL` only; the Shell sub-tab also installs for the other two shells, with the
  same paths and rules. A shell outside bash, zsh and fish cannot be selected; with `HOME` unset, Install is
  disabled with the reason `init --completion` gives.
- After the install: the result lines (`created ~/.zfunc/_jccs`), the rc line to add and, for zsh, `rm -f
  ~/.zcompdump*`, each with `Copy`; then the status rows are read again.
- A file found at a system path (`/usr/share/...`) is reported with its status; Install writes the user path and
  says `The system file stays; the user file comes first in fpath only if ~/.zfunc is before it`.

### 7.3 Prompt

- Shell selector: the values of `prompt --shell` (`PromptShell`: `bash`, `zsh`, `fish`, `p10k`), the login shell
  first. Symbols selector: `ascii`, `unicode`, `nerd`; default from the global `[prompt] symbols`, else `unicode`
  (`--symbols`).
- Snippet: `sources/integrations/shell/snippets.py:render_snippet(shell, symbols, version)`, the stdout of
  `jccs prompt --shell <shell> --symbols <symbols>`, highlighted, with `Copy` and `p` Save as (`export` job), whose
  default path is the one `init --prompt` names (`~/.jccs-prompt.<shell>`; fish `~/.config/fish/conf.d/
  jccs-prompt.fish`).
- Preview: the three segments (`pass`, `fail` with 12, `error`) and the stale suffix, rendered with
  `render_segment` for the chosen symbols; nerd glyphs need a Nerd Font, which the UI cannot detect: the row says so.
- Current: `read_segment(<project root>, symbols, now)`, the output of `jccs prompt --status`, refreshed after each
  check of the session (the status file changes then, plan 14 §5.1) and every 60 s for the stale suffix; `no
  segment` outside a project or without a status file (P8), and `malformed status file: no segment` (P7).
- Status: the `shell.prompt` doctor result for the login shell (`installed` or `not installed (optional)`).
- Install instructions: those `init --prompt` prints for the selected shell (plan 16 §3.8), with `Copy` on each
  command. The UI never writes rc files.
- `Save as default` sets the global `[prompt] symbols`: a pending change of the global configuration draft, saved
  through its diff and confirmation (plan `08-project-and-setup.md` section 4.12, UIP-11).
- `prompt` is read-only (P9); nothing in this section writes except the explicit `Save as` exports and
  `Save as default`.

## 8. Logs

### 8.1 Sources

| Source             | Files                                                                  | Written by                                           |
|--------------------|------------------------------------------------------------------------|------------------------------------------------------|
| Project run logs   | `<root>/.JCCS/logs/`: JAR-LOG files, `jccs_<time>.json` (`--json-log`) | `check`, `watch` (`sources/utils/logging.py:RunLog`) |
| Doctor repair logs | `<global>/logs/doctor-<UTC timestamp>.log`                             | `doctor --fix` (SETUP-18)                            |
| UI crash logs      | `<global>/logs/ui-<UTC timestamp>.log`                                 | `jccs ui` on an internal error (plan 17 section 10)  |

The job logs of the session are in the jobs panel (plan 02 section 11), not files, and are not listed here.

### 8.2 Layout

```text
+- jccs 2.2.0 -- ~/epitech/my_ls -- run #3 10:12:04 -- FAILED 12 ------------------------------------------------ [?] -+
| 0 Projects  1 Overview  2 Findings  3 Rules  4 Insights  5 Fixes  6 Live  7 Project  8 System                        |
+----------------------------------------------------------------------------------------------------------------------+
| Doctor  Update  Self-test  Info  Shell  Logs                                                                         |
+------------------------------------------+---------------------------------------------------------------------------+
| Log                         Size   Kind  | jccs_2026-12-09T10-12-03-120443.json        search: [ C-F4     ] 3 of 7   |
| v project  ~/epitech/my_ls/.JCCS/logs    | Time          Level  Scope   Message                                      |
|>  jccs_2026-12-09T10-12...  4 KiB  run   | 10:12:03.12   INFO   check   check started                                |
|   jccs_2026-12-08T18-40...  4 KiB  run   | 10:12:03.31   INFO   rules   C-F4 on src/parse.c: 1 finding               |
|   jccs (JAR-LOG)            88 KiB run   | 10:12:03.44   INFO   check   check finished: FAILED (12)                  |
| v global  ~/.JCCS-global/logs            |                                                                           |
|   doctor-20261209T101207Z   2 KiB  doctor|                                                                           |
|   ui-20261208T221503Z       9 KiB  crash |                                                                           |
|                                          | [x] follow   (o) table ( ) raw                                            |
+------------------------------------------+---------------------------------------------------------------------------+
| Enter open  / search  n next  N previous  f follow  t table/raw  e open in $EDITOR  c clean project logs  ? help     |
+----------------------------------------------------------------------------------------------------------------------+
```

- The list is read in a `read` job when the sub-tab gains focus and after each check and clean; newest first per
  source; files that cannot be read show `unreadable` and their error.
- Default focus: the list.

### 8.3 Viewer

- Read-only (UIS-15). Files up to 5 MiB load whole; larger files load their last 5 MiB with the banner `Showing the
  last 5 MiB of 23 MiB` and `Load all` (a `read` job).
- JSON lines (`--json-log`) show as a table (time, level, scope, message, other keys in the detail line) or raw
  (`t`); JAR-LOG files and doctor and crash logs show as text.
- `/` searches (plain text, case-insensitive), `n` and `N` move between matches, the count is shown.
- `f` follow: polls the size every 500 ms and appends new lines, scrolled to the end while the user does not scroll
  up; on by default for a run log modified in the last 10 s. A file that shrinks or is replaced (rotation, clean) is
  reloaded with a note.
- `e` opens the file in `$VISUAL` or `$EDITOR` with `App.suspend` (UI-16).
- `y` copies the selected line; a mouse selection copies text (plan 01 section 4).

### 8.4 Deleting logs

- Project logs are deleted only by `--clean` (UIS-16): `c` opens the clean confirmation of plan
  `08-project-and-setup.md` section 7.2, which names every entry it removes (logs, cache, fix journals, status);
  there is no command that deletes one log file, so the UI offers none.
- Global logs (doctor, crash) have no command that deletes them; the UI does not delete them and shows their folder
  with `Copy path` and the note `Remove them by hand when you no longer need them`.

### 8.5 Crash logs

- At start, the app compares the newest `ui-*.log` with the previous session start recorded in `state.json`
  (UIN-08); a newer one gives the toast `The last jccs ui session crashed. Open the log (System > Logs)` and the Logs
  mark (section 2.1).
- The crash viewer offers `Copy for a bug report`: the log text with the `info --plain` text and the `doctor
  --offline --json` summary, never source text (plan 12 §11).

### 8.6 States

| State                                 | Display                                                                                                                    |
|---------------------------------------|----------------------------------------------------------------------------------------------------------------------------|
| No project                            | Global logs only                                                                                                           |
| No `.JCCS/logs`                       | `No run log. check writes one per run unless --no-log; jccs ui runs write none unless the Run panel enables it (plan 04).` |
| No global directory or no `logs/`     | `No global log.`                                                                                                           |
| Permission denied on a folder or file | Row `unreadable: permission denied`                                                                                        |
| File removed while open               | Viewer keeps the text with the banner `The file was removed`                                                               |

## 9. Jobs, locks and reload

| Action                          | Kind (plan 02) | Execution | Group     | Backend or command line                                        | Reload after                                |
|---------------------------------|----------------|-----------|-----------|----------------------------------------------------------------|---------------------------------------------|
| Start-up doctor, Doctor run     | `doctor`       | thread    | `free`    | `run_checks` (`--offline` at start-up)                         | Doctor, marks                               |
| Doctor repair                   | `doctor`       | thread    | `write`   | `Repair.apply`, then `run_checks`                              | Doctor, Shell, Paths, project when repaired |
| Doctor export                   | `export`       | thread    | `free`    | doctor JSON renderer, `write_atomically`                       | -                                           |
| Update state                    | `read`         | thread    | `free`    | `detect_install`, `load_state`                                 | -                                           |
| Release list for the pin picker | `read`         | thread    | `free`    | `available_releases` (network)                                 | -                                           |
| Check, notes                    | `update`       | child     | `free`    | `jccs update --check --json`, `--notes --json`                 | Update                                      |
| Update, pin, rollback           | `update`       | child     | `install` | `jccs update ... -y --json`                                    | restart flow (section 4.4)                  |
| Test list                       | `selftest`     | child     | `free`    | `jccs test --list -f json`                                     | Self-test tree                              |
| Test run, rerun                 | `selftest`     | child     | `free`    | `jccs test ... -f json -o <file>`, stderr on a pseudo-terminal | Self-test table, marks                      |
| Test export                     | `export`       | thread    | `free`    | report renderers (UIJ-07), `write_atomically`                  | -                                           |
| Info                            | `read`         | thread    | `free`    | `info` building blocks                                         | -                                           |
| Completion status, script       | `read`         | thread    | `free`    | `run_checks` (shell group), `generate_completion`              | -                                           |
| Completion install              | `config-write` | thread    | `write`   | completion step of `init` (UIJ-07)                             | Shell, Doctor shell rows                    |
| Script and snippet save         | `export`       | thread    | `free`    | `write_atomically`                                             | -                                           |
| Prompt snippet, segment         | `read`         | thread    | `free`    | `render_snippet`, `render_segment`, `read_segment`             | -                                           |
| Log list, log read              | `read`         | thread    | `free`    | directory listing, file read                                   | -                                           |

- At most 4 `free` jobs run at once (UIJ-08); the start-up doctor yields: it is queued last.
- A console command (`:doctor --fix -y`, `:update --check`, `:test --filter ...`) runs with the same execution and
  group as its row, and reloads the same data (UIJ-05). In the console, `test` keeps its text output on a pipe: the
  per-test lines are printed by the command to stdout (text format, no `-o`).

## 10. Common states

| Case                                        | Behaviour                                                                                                                                                                    |
|---------------------------------------------|------------------------------------------------------------------------------------------------------------------------------------------------------------------------------|
| Offline (no network)                        | Nothing breaks: start-up doctor is offline; Update actions fail with exit 4 and `Retry`; online doctor gives a `warning`                                                     |
| No global directory                         | Doctor `global` rows `ok not created yet`; Logs without global source; prompt `Save as default` disabled; crash logs not written (plan 17 writes them to the global `logs/`) |
| `JCCS_GLOBAL_DIR` relative                  | Doctor `global.directory` error with the message; same disabled controls                                                                                                     |
| Permission errors                           | Every write shows `ErrorModal` with the system error and the path; reads show `unreadable` rows                                                                              |
| Child job fails (1, 4, crash, cannot start) | Job `failed`; `ErrorModal` with the stderr tail, `Show log` (jobs panel), `Copy`; previous results kept and dimmed                                                           |
| Update in progress                          | Every new job is refused with `Update in progress` (plan 02 `install` group)                                                                                                 |
| Write job running                           | Doctor repair, completion install and update wait, with `Waiting for <job>` in the button                                                                                    |
| Small terminal (80x24)                      | Split panes stack (plan 17 section 6.1): list on top, detail below, `Tab` switches                                                                                           |
| `--no-color`, `NO_COLOR`                    | Status words carry the meaning; progress bars use `#` and `.`                                                                                                                |

## 11. Decisions

| ID       | Topic                 | Decision                                                                                                                                                          | Status      |
|----------|-----------------------|-------------------------------------------------------------------------------------------------------------------------------------------------------------------|-------------|
| `UIS-01` | Attention marks       | System and its sub-tabs show `•` for doctor errors, a known update or pending restart, a failed self-test, a new crash log                                        | implemented |
| `UIS-02` | Start-up doctor       | One `doctor --offline` job per session after the first check; no toast unless an error                                                                            | implemented |
| `UIS-03` | No silent network     | The UI never uses the network on its own; update checks, release lists and online doctor runs are user actions; doctor's offline switch is on by default          | implemented |
| `UIS-04` | Child job runner      | `run_child`: same argv as `bin/jccs`, no shell, stdin `/dev/null`, `SIGINT` then `SIGTERM` then `SIGKILL` on cancel                                               | implemented |
| `UIS-05` | Update state reads    | Install target and update state are read in a thread; every `update` command line runs in a child (UIJ-02)                                                        | partial     |
| `UIS-06` | Restart after update  | `Restart now` (default) execs the same `jccs ui` argv after saving state; `Later` keeps a `restart needed` mark                                                   | implemented |
| `UIS-07` | Pin picker            | Release list from `available_releases` in a read job, filtered by channel; notes shown before the confirmation                                                    | implemented |
| `UIS-08` | One filter per run    | A self-test run has one `--filter`; rerunning failures queues one run per id (at most 20)                                                                         | implemented |
| `UIS-09` | Self-test progress    | Child runs `-f json -o <file>` with stderr on a pseudo-terminal; progress parsed from the stderr lines, results from the JSON; refines plan 02 section 6 (stdout) | implemented |
| `UIS-10` | Interrupted self-test | Cancel keeps the parsed rows; no report, no export; plan 02 section 9 "reports" does not hold for `test`                                                          | implemented |
| `UIS-11` | Self-test export      | Export renders text and JUnit from the JSON report with the command's renderers                                                                                   | implemented |
| `UIS-12` | Info rows             | One row per `info` query flag in spec order, plus `ui` and `terminal`; copy as plain and JSON from the command's renderers                                        | implemented |
| `UIS-13` | Completion status     | Completion rows are the doctor `shell.completion.*` results                                                                                                       | implemented |
| `UIS-14` | Completion install    | Install for bash, zsh or fish with the completion step of `init`; never writes rc files                                                                           | implemented |
| `UIS-15` | Log viewer            | Read-only viewer with search, follow, table view for JSON lines, last 5 MiB of large files                                                                        | implemented |
| `UIS-16` | Log deletion          | Project logs only through `--clean`; global logs are never deleted by the UI                                                                                      | implemented |
| `UIS-17` | Read-only update runs | `update --check` and `update --notes` run in the `free` group, since they install nothing; supersedes the `install` group of plan 02 section 4 for these two      | implemented |

## 12. Invariants and limits

INVARIANT: no network access happens without a user action (`JT_UI_JCCS_System`, fake fetcher that fails the test
           when called at start-up).
INVARIANT: `test` and the installing `update` runs (update, pin, rollback) never run in the UI process (UIJ-02;
           `JT_UI_JCCS_System:JT_system_update_install_child_and_restart` asserts the child argv).
INVARIANT: an action of this tab and the command line shown in its job write the same files and return the same exit
           code (`JT_UI_JCCS_Parity`).
INVARIANT: doctor repairs, completion installs and the prompt section never write a shell rc file (SETUP-17,
           SETUP-35).
LIMIT:     `Later` after an update keeps the old version in memory; modules imported lazily afterwards come from the
           new installation, so a restart is the only supported state.
LIMIT:     an interrupted self-test has no messages or outputs, only statuses and times.
LIMIT:     rerunning failures starts one child per id (about 150 ms each, plus the suite load).
LIMIT:     the update progress is indeterminate: installers print no machine-readable progress.
LIMIT:     nerd-font glyphs in the prompt preview render only with a Nerd Font, which the UI cannot detect.
LIMIT:     `SystemBackend` imports `summary`, `doctor_context`, `apply_repairs`, `write_repair_log`, `render_text` and
           `render_json` of `sources/subcommands/doctor/handler.py`, `matches`, `TestCase` and `TestResult` of
           `sources/subcommands/test/runner.py`, the renderers of `sources/subcommands/test/render.py` and
           `run_update` (`devs/docs/sources/ui.md` §17).
TODO:      UIS-05: `update --check` and `update --notes` of the Update sub-tab run in the UI process, as `read` jobs
           (`SystemBackend.update_read_body` calls `run_update` with the backend fetcher); only update, pin and
           rollback run in a child (`update_child_body`).
TODO:      move the doctor functions and renderers and the `test` matcher and renderers above out of
           `sources/subcommands/` (UIJ-07); the info renderers (`sources/setup/info.py`), the completion step of
           `init` (`sources/setup/project_init.py:completion_actions`) and the report loader
           (`sources/ui/backend/system.py:report_results`) are done.
TODO:      `COLUMNS` is not set in the environment of the children of section 2.3.

## 13. Open questions

1. Should `jccs test` accept several `--filter` values (union), so that rerunning failures is one child run?
2. Should `jccs test` stream the per-test lines to stderr whenever `-o` is given, so that the pseudo-terminal of
   UIS-09 is not needed?
3. Should `jccs update --list-releases` exist, so that the pin picker uses a command line (parity) instead of
   `available_releases` directly?
4. Should a setting allow the start-up doctor to run online (`install.update`), for users who want the update mark
   without opening Update?
