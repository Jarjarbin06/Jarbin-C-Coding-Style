# 14: Watch and shell

Code:    sources/watch/, sources/integrations/notify/, sources/integrations/shell/, sources/insights/recorder.py,
         sources/subcommands/watch/, sources/subcommands/prompt/handler.py
Plans:   01-core-architecture.md, 02-cli-specification.md, 05-configuration-system.md, 08-output-and-reporting.md,
         09-performance.md, 10-integrations.md, 13-insights.md, 17-terminal-ui.md
Checked: 2026-12-17
Status:  partial
Version: 2.2.0
Prefix:  WATCH-

How `jccs watch` re-checks a project on file changes, how it notifies the desktop, and how `jccs prompt` shows the
last result in a shell prompt without running Python. `watch` (sections 2 to 4) and `prompt` (section 5) are
implemented, `--group-by` and `--top` included (WATCH-21), except the starship snippet (WATCH-13) and the
`[prompt] symbols` key. The deviations from the first version of this plan are WATCH-17 to WATCH-20.

## 1. Purpose and scope

In scope:

- `jccs watch`: loop states, change detection by polling, debounce, cache use, in-session new/fixed, screen, keyboard,
  non-TTY behaviour, `--on-change`, JSON lines, `--report` rewrite, flags, interactions, exit codes.
- `watch --notify`: backends, command lines, texts, `--notify-on`, urgency, rate limit, failures.
- `jccs prompt`: the `.JCCS/status` file, the snippets for bash, zsh, fish, starship and powerlevel10k, the walk-up,
  staleness, symbols, budget, flags.

Out of scope:

- When `check` writes `.JCCS/status` (plan 13 §4.6); this plan defines its format and its readers.
- Installing the snippets (`init --prompt`, plan 16) and detecting them (`doctor`, plan 16).
- `ui --watch` (plan 17); it reuses the poller of §2.3 but has its own screen.
- inotify or any other kernel notification API (WATCH-02).

## 2. Watch

### 2.1 Loop states

```text
  start
    |  config invalid -> exit 3, root unreadable -> exit 4, usage -> exit 2
    v
+----------+   initial run    +----------+
| STARTING | ---------------> | RUNNING  | <-----------------------------------+
+----------+                  +----------+                                     |
                                   | report or error                           |
                                   v                                           |
                              +----------+  status, report file, notify,       |
                              |  RENDER  |  --on-change                        |
                              +----------+                                     |
                                   |                                           |
                                   v                                           |
            q + Enter         +----------+   change seen    +----------+  quiet |
  exit 0 <------------------- |   IDLE   | ---------------> | DEBOUNCE | -------+
            Ctrl-C, SIGTERM   +----------+                  +----------+
                               poll every                    re-poll after
                               --interval                    --debounce
```

| State      | Does                                                                 | Leaves to                          |
|------------|----------------------------------------------------------------------|------------------------------------|
| `STARTING` | Parse flags, load config, resolve root, select notify backend        | `RUNNING`, or exit 2, 3, 4         |
| `RUNNING`  | Take the poll snapshot, then one `check_project` (§2.5)              | `RENDER`                           |
| `RENDER`   | Screen or JSON line, `.JCCS/status`, `--report`, notification, hook  | `IDLE`                             |
| `IDLE`     | Wait `--interval` (keyboard wait, §2.8), poll                        | `DEBOUNCE` on change, exit on quit |
| `DEBOUNCE` | Wait, poll again until quiet                                         | `RUNNING`, exit on quit            |

An error after the start (invalid config, unreadable root, internal error) is a run result, not a state: `RENDER`
shows it, writes `error` in `.JCCS/status`, and the loop goes back to `IDLE` and keeps polling until a change fixes
it (WATCH-05).

### 2.2 What is polled

`sources/watch/poller.py:Poller.snapshot` returns a mapping `path -> (st_mtime_ns, st_size)` of:

- Source files: an `os.scandir` walk of the root (or of each positional PATH: a file is stat-ed, a directory is
  walked) that keeps C sources, headers and Makefiles (`sources/analysis/source.py:detect_file_kind` not `OTHER`,
  WATCH-20), prunes hidden directories and directories matching `-e/--exclude` or `[jccs] exclude` before
  descending, and does not follow symlinks.
- Config inputs: the project config (`.JCCS/jccs.ini` or the `-c` path), every `*.ini` under the custom rules
  directory (`.JCCS/rules/`), the global `config.ini` (plan 13 §2.2), `<root>/.gitignore`.
- With `--changed-only`: `.git/HEAD` and `.git/index`, so staging and commits re-run the check.

The walk never enters `.JCCS/` (hidden), so writes to `.JCCS/status`, `.JCCS/cache/` and `.JCCS/logs/` by watch
itself never trigger a run. Report formats never have a polled kind, so `--report` files never trigger a run.

Each poll compares the new snapshot with the previous one. A change is a path added, removed, or with a different
`(st_mtime_ns, st_size)`. New and deleted files are therefore found by the same walk, on every poll (no separate
re-discovery step). The authoritative file list of a run is still the engine's (`discover_files`, git aware): a new
untracked file ignored by git triggers one run that reports the same result.

The poller stats a config input that does not exist as absent; its creation is a change.

### 2.3 Polling cost

For 1000 C files in 60 directories, one poll is 60 `scandir` calls and 1000 `DirEntry.stat()` calls (one `stat`
system call each; `is_dir()` uses `d_type` and costs none). At about 3 to 6 microseconds per entry in CPython 3.12,
a poll costs 3 to 6 ms, so 0.6 to 1.2 % of one core at the default 0.5 s interval. The snapshot holds about 100 bytes
per file (100 kB for 1000 files).

Budget: a poll of 1000 files SHOULD take under 20 ms on a generated tree; no JarTest measures it (§8 TODO). A poll
that takes longer than the interval delays the next one; polls never overlap.

### 2.4 Debounce

1. `IDLE` sees a change at time `t0` and enters `DEBOUNCE`.
2. `DEBOUNCE` waits `--debounce` seconds, then polls.
3. If that poll sees a change, go to step 2.
4. If it sees none, or when `now - t0 >= debounce + 2 s`, go to `RUNNING`.

`--debounce 0` runs at once after the change. The `debounce + 2 s` cap keeps a continuous writer (a build that
rewrites files) from postponing the run forever. A burst of saves inside the debounce window gives one run.

The snapshot of a run is taken when `RUNNING` starts. A change during the run is not lost and cancels nothing: the
first poll after the run sees it and the loop goes to `DEBOUNCE` at once.

### 2.5 One run

- Each run builds `CheckOptions` again from the flags and calls `sources/engine/api.py:check_project` in the main
  thread. `--changed-only <ref>` recomputes the changed files at each run.
- A changed config input reloads the project and global config, the rule catalog and the plan before the run.
- The result cache (plan 09 §6.1) is on unless `--no-cache`; `--cache <dir>` moves it. Unchanged files are served
  from the cache, so a run after one edit parses one file plus its dependents.
- The display pipeline is the one of `check` (outcome, `--min-severity`, `--group-by`, `--top`, `--explain`); the
  text layout is the same at each run (WATCH-21).
- `watch` creates `.JCCS/` like `check` when it is absent.
- The engine run logs go to one log file per session in `.JCCS/logs/`, not one per run.

### 2.6 New and fixed within the session

- Each run keeps two fingerprint sets: shown (after `--min-severity`) and counted.
- The screen line `New: N  Fixed: M`, `JCCS_NEW` and `JCCS_FIXED` compare the shown set with the shown set of the
  previous successful run: new = now minus before, fixed = before minus now. Same rules as plan 13 §5.3, with the
  previous iteration as reference and the whole analysed scope.
- Notifications compare counted sets (§3.3).
- The first run has no reference: the line reads `New: 0  Fixed: 0  (first run)`, both variables are `0`.
- An error run keeps the previous successful sets as reference for the next run.
- Since 3.5.0 the line adds `Suppressed: <n>` for findings of the previous run now suppressed by an inline directive;
  they never count as fixed (plan 25 §7.6).
- The previous snapshot of `projects-3/<id>.json` is not used and not written (WATCH-07).

### 2.7 Screen

On a TTY with clearing on (no `--no-clear`, `[watch] clear` not false) and the text format, watch switches to the
alternate screen at start (`sources/watch/screen.py:Screen`, through `jarbin_toolkit_console`), and after each run
erases it completely (cursor home, `ESC [2J`) and draws the whole frame (WATCH-17). The scrollback of the user is
never touched. When watch stops, it restores the normal screen and prints the last frame there, without the footer.
Otherwise frames are printed one after the other. A frame:

```text
jccs watch  /home/user/minishell  run #7  14:03:12  0.41 s

src/parser.c
  88:5   minor  C-L3  missing space after keyword
  121:1  major  C-F4  function is 27 lines long (maximum 20)

FAILED: 37 findings (fatal 0, major 6, minor 31), 5 to review
New: 1  Fixed: 3
watching 42 files - q + Enter to quit, Ctrl-C to stop
```

- Header: `jccs watch`, root, run number from 1, local time of the run start, duration with two decimals.
- Body: the text report of `check` with the same flags (`-s`, `--summary-only`, `--explain`).
- `New/Fixed` line, then the footer (TTY only).
- An error run prints the header, then `error: <message>` (the message of the exception class of `sources/errors`)
  and `waiting for a change...` instead of the report.

Non-TTY stdout (pipe, file, CI log): no alternate screen, no colour, no footer; a blank line and the header line
separate runs. Everything else is the same, so `jccs watch | tee watch.log` works. `--no-clear` on a TTY appends the
frames with their footer.

### 2.8 Keyboard and signals

- When stdin is a TTY, the wait of `IDLE` and `DEBOUNCE` is `select.select([stdin], [], [], timeout)`. A line read
  as `q` or `quit` (stripped, case-insensitive) stops watch with exit 0. Other lines are ignored.
- When stdin is not a TTY, watch never reads stdin (EOF does not stop it), so it runs under `nohup` or `< /dev/null`.
- Ctrl-C (SIGINT) and SIGTERM stop watch with exit 0, in any state. During a run the run is abandoned; the cache
  write is a transaction (plan 09) and is rolled back. A `--report` file is either the previous or the new one
  (§2.11). `.JCCS/status` keeps the last finished run.
- Exit 130 is never used by watch (WATCH-06).

### 2.9 On-change hook

`--on-change <command>` runs after `RENDER` of each run, the first run included:

- Command line: `["/bin/sh", "-c", command]`, working directory the project root, stdin `/dev/null`.
- Environment: the environment of watch plus:

| Variable       | Value                                                                           |
|----------------|---------------------------------------------------------------------------------|
| `JCCS_EXIT`    | Exit code the check would have: `0` or `84` (outcome, `--exit-zero` is refused) |
| `JCCS_COUNTED` | Counted findings                                                                |
| `JCCS_NEW`     | New shown findings vs the previous run (§2.6)                                   |
| `JCCS_FIXED`   | Fixed shown findings vs the previous run (§2.6)                                 |

- Output is captured, then written when the hook exits (WATCH-19): its stdout on the stdout of watch (on the stderr
  of watch with `-f json`, so stdout stays valid JSON lines), its stderr on the stderr of watch.
- The hook runs synchronously; polling resumes when it exits. Changes made meanwhile (by the hook too) are seen by the
  next poll.
- Not run when the run ended with exit 1, 2, 3 or 4 (internal error, config or environment problem).
- A non-zero exit is reported as `jccs: warning: --on-change exited with <code>`, a failure to start as
  `jccs: warning: --on-change could not start: <reason>`; watch continues. Ctrl-C reaches the hook through the
  process group; watch waits for it, then exits 0.

### 2.10 JSON lines

With `-f json`, each run writes one compact JSON object and a line break on stdout; no clear, header, footer or
colour:

```json
{"schema_version": 3, "kind": "run", "run": 7, "started_at": "2026-12-04T13:03:12Z", "duration_ms": 410, "changed": ["src/parser.c"], "exit_code": 84, "new": 1, "fixed": 3, "suppressed": 0, "report": {"schema_version": 3, "summary": {}, "diagnostics": []}}
{"schema_version": 3, "kind": "error", "run": 8, "started_at": "2026-12-04T13:04:01Z", "exit_code": 3, "message": "invalid value 'mnor' for fail_on"}
{"schema_version": 3, "kind": "stop", "runs": 8}
```

- `report` is the JSON document of `check -f json` for that run (plan 08), unchanged.
- `schema_version` is `sources/constants.py:WATCH_JSON_SCHEMA_VERSION`: 2 since 3.0.0 (qualified rule ids, rulesets
  and addons in `report`), 3 since 3.5.0 (`suppressed`, the count of §2.6).
- `changed` lists the project-relative paths seen changed since the previous run, sorted; `[]` for run 1.
- `stop` is written when watch stops normally (q, Ctrl-C, SIGTERM).
- stdout is flushed after each line.

### 2.11 Report files

`--report [FORMAT:]PATH` (repeatable, same syntax and formats as `check`) rewrites each file after each run that
produced a report: write `<path>.<pid>.tmp` in the same directory, then `os.replace`. A reader never sees a partial
file. An error run leaves the previous file. A write failure prints a warning and watch continues.

### 2.12 What watch never does

- Never records history and never writes `projects-3/<id>.json` (plan 13 §4.1), the final state included.
- Never applies a fix (`--fix` is refused).
- Writes only `.JCCS/` (status, cache, logs, creation like `check`) and the `--report` paths.

## 3. Notifications

### 3.1 Backends

Selected once in `STARTING` when notifications are on (`--notify` or `[watch] notify = true`):

1. `notify-send` found on `PATH` (`shutil.which`).
2. Else `gdbus` found on `PATH`.
3. Else: warning `jccs: warning: --notify: neither notify-send nor gdbus found; notifications disabled`, watch
   continues without notifications.

When `DBUS_SESSION_BUS_ADDRESS` is unset and `$XDG_RUNTIME_DIR/bus` does not exist, there is no session bus: same
warning with `no D-Bus session bus` as reason.

### 3.2 Command lines

Argument lists, never a shell string. `sources/integrations/notify/` builds them:

```text
notify-send:
  ["notify-send", "--app-name=jccs", "--urgency=<normal|critical>", "--expire-time=5000",
   "--", <title>, <body>]

gdbus:
  ["gdbus", "call", "--session",
   "--dest=org.freedesktop.Notifications",
   "--object-path=/org/freedesktop/Notifications",
   "--method=org.freedesktop.Notifications.Notify",
   "'jccs'", "0", "''", <gv(title)>, <gv(body)>, "[]", "{'urgency': <byte N>}", "5000"]
```

- `gv(s)` is a GVariant string literal: `'` + `s` with `\` doubled and `'` escaped as `\'` + `'`.
- `N` is `1` for normal and `2` for critical.
- Both run with stdin and stdout `DEVNULL`, stderr captured, timeout 2 s.

### 3.3 Texts and triggers

- Title: `JCCS: <project>`, where project is the last component of the root.
- Body, from the counted sets (§2.6): the parts `<n> new` and `<m> fixed` when non-zero, joined by `, `, then
  ` - <counted> findings (FAILED|PASSED)`; when counted is 0 and the run passed: `Clean - PASSED`; an error run:
  `Error - <first line of the message>`. Example: `3 new, 1 fixed - 12 findings (FAILED)`.
- Urgency: `critical` when the verdict goes from PASSED to FAILED, `normal` otherwise.

Per run, with P the counted fingerprint set of the previous successful run and C the current one:

| Run                                     | `change` (default) | `new` | `always` |
|-----------------------------------------|--------------------|-------|----------|
| First run                               | no                 | no    | yes      |
| C equal to P, same state                | no                 | no    | yes      |
| C has fingerprints not in P, none gone  | yes                | yes   | yes      |
| Fingerprints gone, none new             | yes                | no    | yes      |
| Both new and gone                       | yes                | yes   | yes      |
| Entering the error state                | yes                | no    | yes      |
| Leaving the error state, C equal to P   | yes                | no    | yes      |
| Leaving the error state, C has new      | yes                | yes   | yes      |

### 3.4 Rate limit and failures

- At most one notification per 2 s (monotonic clock). A notification inside the window is dropped, not delayed
  (WATCH-10); it is logged at verbose level.
- A backend that exits non-zero or times out: one warning `jccs: warning: notification failed: <stderr first line>`.
  After 3 consecutive failures notifications are disabled for the session with a warning. Watch never stops
  because of a notification.

## 4. Watch flags and interactions

### 4.1 Own flags

| Flag            | Value                     | Default  | Config key (`[watch]`) | Meaning                          |
|-----------------|---------------------------|----------|------------------------|----------------------------------|
| `--interval`    | seconds, 0.1 to 10        | `0.5`    | `interval`             | Time between polls               |
| `--debounce`    | seconds, 0 to 5           | `0.2`    | `debounce`             | Quiet time before a run          |
| `--no-clear`    | -                         | off      | `clear` (inverted)     | Do not clear the screen          |
| `--notify`      | -                         | off      | `notify`               | Desktop notifications            |
| `--notify-on`   | `change\|new\|always`     | `change` | `notify_on`            | When to notify (§3.3)            |
| `--on-change`   | `<command>`               | -        | -                      | Hook after each run (§2.9)       |

Precedence: flag > project `jccs.ini` > global `config.ini` > default (plan 05).

### 4.2 Flags accepted from check

Same meaning as `check`, applied at each run: `-r/--root`, `-c/--config`, `-e/--exclude`, `--include`,
`-R/--only`, `--cache <dir>`, `--no-cache`, `[PATH ...]`, `--fail-on`, `--strict`, `--min-severity`, `--max-errors`,
`--explain`, `-s`, `--summary-only`, `-f text|json`, `--report [FORMAT:]PATH`, `--changed-only <ref>`, `--group-by`,
`--top`, `--ruleset` (3.0.0), `-p/--parallel` (3.3.0), `--show-suppressed` and `--no-suppressions` (3.5.0)
(`sources/constants.py:WATCH_SHARED_FLAGS`); `--no-color` and `--no-addons` are global flags. Without `--group-by`,
`[jccs] group_by` of the project decides; `--report text:` follows the same layout (WATCH-21).

### 4.3 Refused flags

The other flags of `check`, among them `--fix`, `--diff`, `--rollback`, `--interactive`, `--stdin`,
`--stdin-filelist`, `--ci`, `--exit-zero`, `-o/--output`, `--baseline`, `--since-last`, `--no-history` and
`--timeout`, are not declared by `watch`: the parser reports them as unknown flags
(`Unknown flag '<flag>' for 'watch'.`, exit 2, WATCH-18). `-f junit`, `-f sarif` and `-f github` exit 2
with `-f <format> is not available with watch.` and the hint `Use -f text or -f json, and --report FORMAT:PATH for
other formats.`

### 4.4 Interaction rules

| ID  | Rule                                                                                    | Result                                |
|-----|-----------------------------------------------------------------------------------------|---------------------------------------|
| W1  | `--interval` outside 0.1 to 10, or not a number                                         | exit 2                                |
| W2  | `--debounce` outside 0 to 5, or not a number                                            | exit 2                                |
| W3  | A refused flag of §4.3 (unknown flag, or `-f` other than text and json)                 | exit 2                                |
| W4  | `--notify-on` given while notifications are off (no `--notify`, `[watch] notify` false) | exit 2 ("--notify-on needs --notify") |
| W5  | `--on-change` with an empty command                                                     | exit 2                                |
| W6  | `--group-by` or `--top` with `-f json` and no text `--report`                           | exit 2 (same as K20)                  |
| W7  | `--group-by`, `--top` or `--explain` with `--summary-only`                              | exit 2 (K21)                          |
| W8  | `--cache` with `--no-cache`                                                             | exit 2 (K5)                           |
| W9  | Two `--report` with the same path                                                       | exit 2 (K9)                           |
| W10 | `--top` < 1                                                                             | exit 2 (converter)                    |
| W11 | `--changed-only` with positional PATHs                                                  | allowed: intersection (K6)            |
| W12 | `--no-clear` with `-f json` or a non-TTY stdout                                         | allowed: redundant                    |
| W13 | `--notify` with no backend or no session bus                                            | warning, watch continues              |
| W14 | Config or rule file invalid at start                                                    | exit 3                                |
| W15 | Config or rule file invalid after start                                                 | error run, watch keeps polling        |
| W16 | Root missing or unreadable at start                                                     | exit 4                                |
| W17 | Root missing or unreadable after start                                                  | error run, watch keeps polling        |
| W18 | `--strict` with a different `--fail-on`                                                 | exit 2 (K8)                           |

### 4.5 Exit codes

| Code | When                                                     |
|------|----------------------------------------------------------|
| `0`  | Stopped by the user: `q` + Enter, Ctrl-C, SIGTERM        |
| `1`  | Internal error outside a run (a run error is shown)      |
| `2`  | Usage                                                    |
| `3`  | Config invalid at start                                  |
| `4`  | Root unreadable at start, environment                    |

`84` and `130` are never returned. The check result of each run is in `JCCS_EXIT`, the JSON lines and the status
file, not in the exit code of watch.

## 5. Prompt

### 5.1 Status file

`<root>/.JCCS/status`, one line, ASCII, at most 64 bytes, ending with a line feed:

```text
<state> <counted> <review> <score> <epoch> <scope>
fail 37 5 56 1764853392 full
```

| Field     | Value                                                               |
|-----------|---------------------------------------------------------------------|
| `state`   | `pass` (outcome 0), `fail` (outcome 84), `error` (exit 1, 3, 4, 5)  |
| `counted` | Counted findings, `-` for an `error` without a report               |
| `review`  | Review items, `-` for an `error` without a report                   |
| `score`   | Score 0 to 100 (plan 13 §7), `-` for an `error` without a report    |
| `epoch`   | Unix time of the end of the run, integer seconds                    |
| `scope`   | `full` or `partial` (plan 13 §4.2)                                  |

- Writers: `check` (plan 13 §4.6), each watch iteration and each `ui` run (plan 17), through
  `sources/insights/recorder.py:write_status`, which never creates `.JCCS/`. Never `stats`, `score`, `explain`,
  `history`, `doctor`, `prompt`.
- Atomic write: `.JCCS/status.<pid>.tmp`, then `os.replace`. A failed write is ignored (logged at verbose level).
- Readers split on spaces, use the first six fields and ignore extra fields, so a later field can be appended
  without breaking older snippets. A line with an unknown state is ignored (no segment).
- `.JCCS/status` is git-ignored: `init` and its `.gitignore` upgrade add it (plan 16).

### 5.2 Segment

The segment is `JCCS(<mark><stale>)` (`sources/constants.py:SEGMENT_LABEL`, `SYMBOL_SETS`):

| State        | `unicode` (default) | `ascii`             | `nerd`                             |
|--------------|---------------------|---------------------|------------------------------------|
| `pass`       | `JCCS(✔)`           | `JCCS(+)`           | `JCCS(` + `U+F00C` + `)`           |
| `fail`       | `JCCS(✘ <counted>)` | `JCCS(x <counted>)` | `JCCS(` + `U+F00D` + ` <counted>)` |
| `error`      | `JCCS(!)`           | `JCCS(!)`           | `JCCS(` + `U+F071` + `)`           |
| stale suffix | `~`                 | `~`                 | ` U+F017`                          |

- Nerd glyphs are Font Awesome code points of Nerd Fonts (check, times, warning, clock).
- The stale suffix is appended inside the parentheses (`JCCS(✘ 12~)`) when `now - epoch > 3600`
  (`STALE_AFTER_SECONDS`). Comparing with the source modification times is not done: it needs a walk of the sources
  on every prompt.
- No status file between `$PWD` and `/`: no segment.
- Symbols are chosen when the snippet is generated: `--symbols` > global `[prompt] symbols` > `unicode`. The
  `[prompt]` section is global-only (plan 05). Changing symbols means generating the snippet again. The
  `[prompt] symbols` key is not built: `--symbols` falls back to `unicode` (§8 TODO).

### 5.3 Walk-up algorithm

Pure shell builtins, no subprocess, no command substitution of an external command:

```text
d = $PWD
loop:
    if readable(d + "/.JCCS/status"): found
    if d is empty: not found
    d = d without its last "/component"        (${d%/*} in bash and zsh, string replace in fish)
```

`/home/u/p` tests `/home/u/p`, `/home/u`, `/home`, then `` (the file `/.JCCS/status`), then stops. The cost is one
`access` system call per directory level plus one `open`/`read` of the found file.

### 5.4 Snippets, common part

`jccs prompt --shell <shell>` prints the snippet on stdout (`sources/integrations/shell/snippets.py:render_snippet`),
with a first comment line naming the jccs version, the shell and the symbols, then comment lines saying how to install
it. Every snippet defines one hook that, before each prompt, walks up, reads the status, and sets the exported
variables:

| Variable            | Value                                                  |
|---------------------|--------------------------------------------------------|
| `JCCS_PROMPT`       | The segment (§5.2); unset when there is no status      |
| `JCCS_PROMPT_PASS`  | The segment when the state is `pass`; unset otherwise  |
| `JCCS_PROMPT_FAIL`  | The segment when the state is `fail`; unset otherwise  |
| `JCCS_PROMPT_ERROR` | The segment when the state is `error`; unset otherwise |

The variables are exported so that starship, a separate process, reads them (§5.8).

### 5.5 Bash snippet

Hook prepended once to `PROMPT_COMMAND` (works for the string and the bash 5.1 array form, since element 0 is
prepended); it returns the exit status of the last command (`$?`), so the rest of the prompt still sees it. The
segment is prepended once to `PS1` as `[JCCS(...)] `. Clock: `printf -v now '%(%s)T' -1` (builtin, bash 4.2 and
later). Output of `jccs prompt --shell bash` (3.6.0):

```bash
# jccs 3.6.0 prompt segment for bash (symbols: unicode), generated by `jccs prompt`.
# Install:
#   jccs prompt --shell bash > ~/.jccs-prompt.bash
#   then add `source ~/.jccs-prompt.bash` to ~/.bashrc, after any prompt framework.
# The segment is prepended to PS1; it is also exported in JCCS_PROMPT for a custom PS1.
_jccs_prompt() {
    local last=$? d=$PWD f= s c r sc t sp rest now seg
    unset JCCS_PROMPT JCCS_PROMPT_PASS JCCS_PROMPT_FAIL JCCS_PROMPT_ERROR
    while :; do
        if [[ -r $d/.JCCS/status ]]; then f=$d/.JCCS/status; break; fi
        [[ -z $d ]] && return "$last"
        d=${d%/*}
    done
    IFS=' ' read -r s c r sc t sp rest < "$f" || [[ -n $s ]] || return "$last"
    case $s in
        pass) seg='✔' ;;
        fail) seg="✘ $c" ;;
        error) seg='!' ;;
        *) return "$last" ;;
    esac
    if [[ $t =~ ^[0-9]+$ ]]; then
        printf -v now '%(%s)T' -1
        if (( now - t > 3600 )); then seg+='~'; fi
    fi
    seg="JCCS($seg)"
    export JCCS_PROMPT=$seg
    case $s in
        pass) export JCCS_PROMPT_PASS=$seg ;;
        fail) export JCCS_PROMPT_FAIL=$seg ;;
        error) export JCCS_PROMPT_ERROR=$seg ;;
    esac
    return "$last"
}
if [[ ${PROMPT_COMMAND[*]} != *_jccs_prompt* ]]; then
    PROMPT_COMMAND="_jccs_prompt${PROMPT_COMMAND:+;$PROMPT_COMMAND}"
fi
if [[ $PS1 != *JCCS_PROMPT* ]]; then
    PS1='${JCCS_PROMPT:+[$JCCS_PROMPT] }'"$PS1"
fi
```

### 5.6 Zsh snippet

Hook added with `add-zsh-hook precmd`; the segment also goes to `psvar[9]` so `PROMPT` uses `%(9V.[%9v] .)` without
`prompt_subst`. `PROMPT` is left alone when powerlevel10k is loaded or already holds `%9v`. Clock: `EPOCHSECONDS`
from the builtin module `zsh/datetime`; without the module no `~`. Output of `jccs prompt --shell zsh` (3.6.0):

```bash
# jccs 3.6.0 prompt segment for zsh (symbols: unicode), generated by `jccs prompt`.
# Install:
#   jccs prompt --shell zsh > ~/.jccs-prompt.zsh
#   then add `source ~/.jccs-prompt.zsh` to ~/.zshrc, after oh-my-zsh and any prompt theme.
# The segment is prepended to PROMPT through psvar[9] (%9v); it is also exported in JCCS_PROMPT.
# With powerlevel10k, use `jccs prompt --shell p10k` instead.
zmodload -F zsh/datetime p:EPOCHSECONDS 2>/dev/null
_jccs_prompt() {
    emulate -L zsh
    local d=$PWD f= s c r sc t sp rest seg
    unset JCCS_PROMPT JCCS_PROMPT_PASS JCCS_PROMPT_FAIL JCCS_PROMPT_ERROR
    psvar[9]=
    while :; do
        if [[ -r $d/.JCCS/status ]]; then f=$d/.JCCS/status; break; fi
        [[ -z $d ]] && return 0
        d=${d%/*}
    done
    IFS=' ' read -r s c r sc t sp rest < $f || [[ -n $s ]] || return 0
    case $s in
        (pass) seg='✔' ;;
        (fail) seg="✘ $c" ;;
        (error) seg='!' ;;
        (*) return 0 ;;
    esac
    if [[ -n $EPOCHSECONDS && $t == <-> ]] && (( EPOCHSECONDS - t > 3600 )); then seg+='~'; fi
    seg="JCCS($seg)"
    export JCCS_PROMPT=$seg
    export JCCS_PROMPT_${(U)s}=$seg
    psvar[9]=$seg
    return 0
}
autoload -Uz add-zsh-hook
add-zsh-hook precmd _jccs_prompt
if (( ! ${+functions[p10k]} )) && [[ $PROMPT != *'%9v'* ]]; then
    PROMPT='%(9V.[%9v] .)'$PROMPT
fi
```

### 5.7 Fish snippet

Event handler on `fish_prompt` (runs before the prompt function). Fish has no builtin clock; staleness uses
`path mtime --relative` (builtin, fish 3.6 and later), the age of the status file, which equals `now - epoch` because
the file is replaced at each write. Command substitutions of builtins do not fork in fish. `fish_right_prompt` is
defined only when none exists. Output of `jccs prompt --shell fish` (3.6.0):

```text
# jccs 3.6.0 prompt segment for fish (symbols: unicode), generated by `jccs prompt`.
# Install:
#   jccs prompt --shell fish > ~/.config/fish/conf.d/jccs-prompt.fish
# The segment is shown in the right prompt when you have none; it is also exported in JCCS_PROMPT for your own
# fish_prompt or fish_right_prompt.
function _jccs_prompt --on-event fish_prompt
    set -e JCCS_PROMPT JCCS_PROMPT_PASS JCCS_PROMPT_FAIL JCCS_PROMPT_ERROR
    set -l d $PWD
    set -l f
    while true
        if test -r "$d/.JCCS/status"
            set f "$d/.JCCS/status"
            break
        end
        test -z "$d"; and return
        set d (string replace -r '/[^/]*$' '' -- $d)
    end
    read -l line < $f; or test -n "$line"; or return
    set -l v (string split ' ' -- $line)
    set -l seg
    switch $v[1]
        case pass
            set seg '✔'
        case fail
            set seg "✘ $v[2]"
        case error
            set seg '!'
        case '*'
            return
    end
    set -l age (path mtime --relative $f 2>/dev/null)
    if test -n "$age"; and test "$age" -gt 3600
        set seg "$seg~"
    end
    set seg "JCCS($seg)"
    set -gx JCCS_PROMPT $seg
    set -gx JCCS_PROMPT_(string upper $v[1]) $seg
end
if not functions -q fish_right_prompt
    function fish_right_prompt
        set -q JCCS_PROMPT; and echo -n $JCCS_PROMPT
    end
end
```

The block is `text` because the style guide has no `fish` language name (devs/docs/STYLE.md §6).

### 5.8 Starship snippet

A starship `custom` module always spawns a shell to run its `when` and `command`, which breaks the no-subprocess
budget. The snippet uses `env_var` modules fed by the bash, zsh or fish hook instead (WATCH-13):

```text
# jccs 2.2.0 prompt segment for starship
# 1. Add the hook of your shell AFTER the starship init line:  jccs prompt --shell bash|zsh|fish
# 2. Add these modules to ~/.config/starship.toml; with a custom format, add
#    ${env_var.JCCS_PROMPT_PASS}${env_var.JCCS_PROMPT_FAIL}${env_var.JCCS_PROMPT_ERROR} to it.
[env_var.JCCS_PROMPT_PASS]
variable = "JCCS_PROMPT_PASS"
format = "[$env_value]($style) "
style = "bold green"

[env_var.JCCS_PROMPT_FAIL]
variable = "JCCS_PROMPT_FAIL"
format = "[$env_value]($style) "
style = "bold red"

[env_var.JCCS_PROMPT_ERROR]
variable = "JCCS_PROMPT_ERROR"
format = "[$env_value]($style) "
style = "bold yellow"
```

The bash and zsh hooks run before `starship_precmd` (prepended), the fish hook runs on the `fish_prompt` event before
the starship `fish_prompt` function; the hooks leave `PS1`/`PROMPT` alone when `STARSHIP_SHELL` is set. An unset
variable hides its module.

Not built (WATCH-13): `jccs prompt --shell starship` is refused (`starship` is not a `sources/enums.py:PromptShell`
value, exit 2), and the hooks of §5.5 to §5.7 do not check `STARSHIP_SHELL`; the zsh hook is appended to
`precmd_functions` by `add-zsh-hook`.

### 5.9 Powerlevel10k snippet

The zsh hook function of §5.6 (without the `add-zsh-hook` and `PROMPT` lines) plus a custom segment, which p10k calls
in process before each prompt, and its instant prompt variant. End of `jccs prompt --shell p10k` (3.6.0), after the
hook:

```text
prompt_jccs() {
    _jccs_prompt
    [[ -n $JCCS_PROMPT ]] || return
    local color=2
    [[ -n $JCCS_PROMPT_FAIL ]] && color=1
    [[ -n $JCCS_PROMPT_ERROR ]] && color=3
    p10k segment -f $color -t "$JCCS_PROMPT"
}
instant_prompt_jccs() {
    prompt_jccs
}
```

`-t` text is escaped by p10k; the instant prompt shows the segment of the previous prompt. The install comment of
the snippet says to add `jccs` to `POWERLEVEL9K_LEFT_PROMPT_ELEMENTS` or `POWERLEVEL9K_RIGHT_PROMPT_ELEMENTS`.

### 5.10 Performance budget

- The hook MUST NOT start a process: builtins only (`[[ -r ]]`, `read`, `printf -v`, parameter expansion, `string`,
  `path`, `test`). `tests/JT/APPLICATION/JT_APPLICATION_JCCS_Prompt.py:JT_prompt_snippets_builtins_only` greps the
  generated snippets for `$(`, backticks and external command names.
- The hook SHOULD take under 1 ms at a depth of 10 directories: `JT_APPLICATION_JCCS_Prompt:JT_prompt_snippet_budget`
  sources the bash and zsh snippets (when the shell is installed) 8 directories below the project, runs the hook 1000
  times and asserts under 1 s in total.

### 5.11 `jccs prompt` command

| Flag        | Value                             | Default   | Meaning                                                           |
|-------------|-----------------------------------|-----------|-------------------------------------------------------------------|
| `--shell`   | `bash\|zsh\|fish\|starship\|p10k` | -         | Print the snippet (§5.4 to §5.9); `starship` not built (WATCH-13) |
| `--status`  | -                                 | -         | Print the segment for the current directory                       |
| `--symbols` | `ascii\|unicode\|nerd`            | `unicode` | Symbols (config `[prompt] symbols`, global, not built)            |

- `--status` uses `sources/integrations/shell/status.py:read_segment`: the same walk-up, parsing and staleness as the
  snippets, in Python. It prints the segment and a line feed, or nothing when there is no status; exit 0 in both
  cases. It is for debugging and scripts.
- `prompt` never writes and never creates `.JCCS/` nor the global directory. An invalid global `config.ini` is
  ignored with a warning (plan 05).

| ID  | Rule                                                 | Result                                        |
|-----|------------------------------------------------------|-----------------------------------------------|
| P1  | `--shell` with `--status`                            | exit 2                                        |
| P2  | Neither `--shell` nor `--status`                     | exit 2 ("prompt needs --shell or --status")   |
| P3  | `--shell` unknown value                              | exit 2                                        |
| P4  | `--symbols` unknown value                            | exit 2                                        |
| P5  | `--symbols` with `--status` or `--shell`             | allowed                                       |
| P6  | A positional argument                                | exit 2                                        |
| P7  | Malformed status file with `--status`                | nothing printed, exit 0                       |

Exit codes: 0 printed (also when nothing to print), 2 usage, 1 internal, 130 Ctrl-C.

## 6. Data flow

```text
sources/subcommands/watch/handler.py
   |
   v
sources/watch/loop.py:watch_loop ---- poll ----> sources/watch/poller.py:Poller.snapshot (os.scandir)
   |
   | run
   v
sources/watch/session.py:WatchSession.run -> sources/engine/api.py:check_project <-> .JCCS/cache (plan 09)
   |
   v
WatchSession._render --> sources/watch/screen.py:Screen (alternate screen) or JSON lines on stdout
   |--> sources/subcommands/check/handler.py:write_run_status --> sources/insights/recorder.py:write_status
   |--> WatchSession._write_reports --> --report files (os.replace)
   |--> sources/integrations/notify/notifier.py:Notifier.send --> notify-send | gdbus --> desktop
   +--> WatchSession._hook --> /bin/sh -c <command>

<root>/.JCCS/status --> bash/zsh/fish hook (sources/integrations/shell/ snippets) --> JCCS_PROMPT*
                                                                                      |
                                        PS1 / PROMPT / fish_right_prompt / starship env_var / p10k
<root>/.JCCS/status --> sources/integrations/shell/status.py:read_segment --> jccs prompt --status
```

## 7. Decisions

| ID         | Topic                 | Decision                                                                                                                                                                                   | Status      |
|------------|-----------------------|--------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------|-------------|
| `WATCH-01` | Change detection      | Polling with `os.scandir`, `(mtime_ns, size)` per file, whole walk on every poll                                                                                                           | implemented |
| `WATCH-02` | inotify               | Not used: no new dependency, same code on every file system                                                                                                                                | rejected    |
| `WATCH-03` | Debounce              | Quiet window `--debounce`, capped at `debounce + 2 s`                                                                                                                                      | implemented |
| `WATCH-04` | Run threading         | Runs in the main thread; changes during a run are seen by the next poll                                                                                                                    | implemented |
| `WATCH-05` | Errors after start    | Shown as a run result, watch keeps polling                                                                                                                                                 | implemented |
| `WATCH-06` | Stop                  | `q` + Enter, Ctrl-C, SIGTERM all exit 0; 130 never                                                                                                                                         | implemented |
| `WATCH-07` | New and fixed         | Against the previous iteration, shown set; never history nor snapshot                                                                                                                      | implemented |
| `WATCH-08` | On-change hook        | `/bin/sh -c`, synchronous, root as cwd, four `JCCS_*` variables, not after exit 1 to 4                                                                                                     | implemented |
| `WATCH-09` | Notification backends | `notify-send`, else `gdbus`, argument lists, 2 s timeout                                                                                                                                   | implemented |
| `WATCH-10` | Rate limit            | One notification per 2 s; extra ones dropped                                                                                                                                               | implemented |
| `WATCH-11` | Notification trigger  | Counted fingerprint sets, truth table §3.3                                                                                                                                                 | implemented |
| `WATCH-12` | Status file           | One line, six space-separated fields, atomic replace, extra fields ignored                                                                                                                 | implemented |
| `WATCH-13` | Starship              | `env_var` modules fed by the shell hook; no `custom` module                                                                                                                                | accepted    |
| `WATCH-14` | Prompt staleness      | One hour from the status epoch (fish: file age)                                                                                                                                            | implemented |
| `WATCH-15` | Report formats        | `--report` accepts every `check` report format                                                                                                                                             | implemented |
| `WATCH-16` | Force a re-run key    | `r` + Enter to re-run without a change                                                                                                                                                     | implemented |
| `WATCH-17` | Screen                | Alternate screen through `jarbin_toolkit_console`, erased and redrawn after each run; last frame reprinted on the normal screen at stop (instead of `ESC [H ESC [2J` on the normal screen) | implemented |
| `WATCH-18` | Refused check flags   | Not declared by `watch`, so reported as unknown flags (instead of a dedicated `not available with watch` message); only `-f` keeps a dedicated message                                     | implemented |
| `WATCH-19` | Hook output           | Captured, then written when the hook exits (instead of inherited streams)                                                                                                                  | implemented |
| `WATCH-20` | Polled kinds          | C sources, headers and Makefiles (`detect_file_kind`), not every extension of discovery; its second part (`--group-by` and `--top` declared and refused) is superseded by `WATCH-21`       | implemented |
| `WATCH-21` | Group-by and top      | `--group-by` and `--top` shared with `check`: same layout at each run, W6 refused with the K20 message (`check_text_layout`); supersedes the refusal of `WATCH-20`                         | implemented |

## 8. Invariants and limits

INVARIANT: watch never records history, never writes `projects-3/<id>.json` and never applies a fix
           (`JT_APPLICATION_JCCS_Watch:JT_watch_first_run_and_quit` checks that no history file is created).
INVARIANT: watch never writes outside `.JCCS/` and the `--report` paths.
INVARIANT: the exit code of watch never reflects the check result; it is 0 when the user stops it.
INVARIANT: the prompt hooks never start a process (`JT_APPLICATION_JCCS_Prompt:JT_prompt_snippets_builtins_only`
           scans the generated snippets).
INVARIANT: `jccs prompt` never writes.
INVARIANT: `.JCCS/status` holds no source text and no message (six fields of §5.1).
LIMIT:     a change that keeps the same size within the same `st_mtime_ns` tick is not seen (coarse-timestamp file
           systems).
LIMIT:     polling cost grows with the number of files: 10 000 files cost about 30 to 60 ms per poll.
LIMIT:     the prompt shows the last result, not the state of the files; staleness is time-based only.
LIMIT:     symbols are fixed in the snippet at generation time.
LIMIT:     fish before 3.6 has no `path mtime`: the stale suffix is never shown there.
LIMIT:     zsh without the `zsh/datetime` module shows no stale suffix.
LIMIT:     the `--on-change` hook blocks polling while it runs.
LIMIT:     the `[watch]` settings are read once at start; a change of the config reloads the check config at the
           next run, not the watch settings.
LIMIT:     the hook output is shown only when the hook exits.
LIMIT:     `sources/watch/session.py` imports the public helpers of `sources/subcommands/check/handler.py`.
LIMIT:     the poller keeps the vanilla kinds only (`detect_file_kind`): an edit of a file of an addon language
           (Python, C++, TypeScript) starts no run until a polled file or config input changes (WATCH-20).
TODO:      `jccs prompt --shell starship` and the `STARSHIP_SHELL` checks of the hooks (WATCH-13).
TODO:      the global `[prompt] symbols` key; `--symbols` falls back to `unicode` (plan 05 CFG-17).
TODO:      no JarTest measures the poll budget of §2.3 (1000 files under 20 ms).

## 9. Open questions

1. `--on-change` also runs after the first run (§2.9). Should it get a `JCCS_RUN` variable so the hook can skip it?
2. Should `watch` accept a `--no-notify` flag to override `[watch] notify = true` for one session?
3. Should the first watch run compare with `projects-3/<id>.json` so that New/Fixed are meaningful from run 1?
4. Should `r` + Enter force a re-run (WATCH-16)? Yes: implemented in 3.9.0 (plan 36, POLISH-12).
