# Watch a project

[Documentation](../README.md) › Guides › Watch

Keep the result of `jccs check` on screen while you edit, with `jccs watch` (since 2.2.0): it checks the project once,
then again after each change of a source file or of the configuration, until you stop it.

## Contents

- [Start watching](#start-watching)
- [What you see](#what-you-see)
- [Stop watching](#stop-watching)
- [Run again without a change](#run-again-without-a-change)
- [What starts a run](#what-starts-a-run)
- [Interval and debounce](#interval-and-debounce)
- [Errors while watching](#errors-while-watching)
- [Run a command after each check](#run-a-command-after-each-check)
- [Desktop notifications](#desktop-notifications)
- [JSON lines](#json-lines)
- [Report files](#report-files)
- [Settings in the configuration](#settings-in-the-configuration)
- [Flags shared with check](#flags-shared-with-check)
- [Flags watch refuses](#flags-watch-refuses)
- [Exit codes](#exit-codes)
- [Troubleshooting](#troubleshooting)
- [See also](#see-also)

## Start watching

From any folder of the project:

```bash
jccs watch
```

- The first run starts at once. After that, a run starts each time a watched file changes.
- Each run is a full `jccs check` with the same flags. The [result cache](caching.md) is used, so a run after one edit
  analyses the changed file only.
- Each run writes `.JCCS/status`, so your [shell prompt](../integrations/shell-prompt.md) follows the result.
- `jccs watch` never fixes a file and never records a run in the [history](history.md).

Give paths to report on part of the project only, as with `jccs check`:

```bash
jccs watch src
```

## What you see

On a terminal, `jccs watch` switches to the alternate screen, like `less` or `vim`. After each run it erases the
screen and draws the new result from the top. Your scrollback is never touched. A run that finds two problems looks
like this:

```text
jccs watch  /home/user/project  run #2  13:43:41  0.04 s

src/main.c
  12:5     minor  C-L3:keyword  missing space around keyword 'if'
            if(x)
            ^
  13:18    minor  C-G7  trailing space(s)
                return 1;
                         ^

Findings by rule:
  C-G7     1  Trailing spaces
  C-L3     1  Spaces

Files analysed: 3  |  Findings: 2 (0 fatal, 0 major, 2 minor, 0 info)  |  To review: 0  |  Hidden: 5 below minor
Result: FAILED (2 finding(s) >= minor exceeded max_errors 0; Epitech TA limits respected (fatal 0/0, major 0/0, minor 2/3))
Limits (Epitech TA): ACCEPTED - fatal 0/0, major 0/0, minor 2/3 (findings/tolerated). Epitech TA would accept this project.
New: 2  Fixed: 0
watching 4 files - r + Enter to run, q + Enter to quit, Ctrl-C to stop
```

| Part               | Content                                                                                     |
|--------------------|---------------------------------------------------------------------------------------------|
| Header             | Project root, run number from 1, local start time, duration in seconds                      |
| Report             | The text report of `jccs check`, with the same flags (`-s`, `--summary-only`, `--group-by`) |
| `New` and `Fixed`  | Shown findings that appeared or went away since the previous run; `(first run)` on run 1    |
| `Suppressed`       | Shown findings of the previous run that an inline directive now suppresses; when not `0`    |
| Footer             | Number of watched files, how to run again and how to stop; on a terminal only               |

`New` and `Fixed` compare each run with the previous run that ended without an error, never with the
[history](history.md).

Since 3.5.0, a finding that goes away because you add an [inline directive](suppressing-findings.md) is not fixed:
it is counted after `Suppressed:`, and the summary gets the `Suppressed:` line of `jccs check`:

```text
Files analysed: 1  |  Findings: 0 (0 fatal, 0 major, 0 minor, 0 info)  |  To review: 0  |  Hidden: 4 below minor
Suppressed: 2 inline
Result: PASSED (0 finding(s) >= minor within max_errors 0)
New: 0  Fixed: 0  Suppressed: 1
```

Removing the directive makes the finding new again. The summary counts every suppressed diagnostic, the last line
only the shown ones.

**Frames one after the other.** Each run is printed below the previous one, without the alternate screen, when:

- you pass `--no-clear`, or set `clear = false` in [`[watch]`](#settings-in-the-configuration);
- the standard output is not a terminal (`jccs watch | tee watch.log`); there is no colour and no footer;
- you use [`-f json`](#json-lines).

## Stop watching

| Action                                    | Works when                       | Exit code |
|-------------------------------------------|----------------------------------|----------:|
| Type `q` or `quit`, then <kbd>Enter</kbd> | The standard input is a terminal | `0`       |
| <kbd>Ctrl</kbd>+<kbd>C</kbd>              | Always                           | `0`       |
| `kill -TERM <pid>`                        | Always                           | `0`       |

When it stops, `jccs watch` restores the normal screen and prints the last result there, without the footer, so it
stays visible in your terminal.

When the standard input is not a terminal (`< /dev/null`, `nohup`, a service), `jccs watch` never reads it: the end
of the input does not stop it. Stop it with a signal.

## Run again without a change

Since 3.9.0, type `r` or `run`, then <kbd>Enter</kbd>, to run the check again at once, for example after changing a
file `jccs watch` does not watch, or to see the report again after scrolling. The new run counts `New` and `Fixed`
like any other. A change seen while waiting for the debounce is included in that run, and does not start another.
As with `q`, this works only when the standard input is a terminal. With [`-f json`](#json-lines), the `changed` list
of that run holds the paths changed so far, often none.

## What starts a run

`jccs watch` polls the files: it reads their modification time and size every 0.5 seconds by default. A run starts
when a file is added, removed or changed among:

- the source files under the project root, or under the paths you gave: C sources, headers, `Makefile` files, and
  the files of the [addon](addons.md) languages of the project, such as `*.py`, and since 3.9.0 a file without
  extension that a language recognises by its shebang line (`#!/usr/bin/env python3`);
- the project configuration `.JCCS/jccs.ini`, or the file given with `-c`;
- the custom rules, every `*.ini` file under `.JCCS/rules/`;
- the global configuration `~/.JCCS-global/config.ini`;
- the `.gitignore` file at the project root;
- with `--changed-only`, `.git/HEAD` and `.git/index`, so a commit or `git add` starts a run.

Hidden folders (`.git`, `.JCCS`, `.vscode`) are never searched, and folders matched by `-e` or by `exclude` in
`[jccs]` are skipped. Symbolic links are not followed. The files **JCCS** writes itself (status, cache, logs) never
start a run.

> [!NOTE]
> Changing another file of the project, such as a `README.md`, does not start a run. Save a watched file to start
> one.

## Interval and debounce

| Setting  | Flag         | Range         | Default | Effect                                             |
|----------|--------------|---------------|--------:|----------------------------------------------------|
| Interval | `--interval` | `0.1` to `10` | `0.5`   | Seconds between two scans for changes              |
| Debounce | `--debounce` | `0` to `5`    | `0.2`   | Quiet seconds after a change before the check runs |

After a change, `jccs watch` waits until the files stay unchanged for the debounce time, so an editor that saves
several files gives one run. A program that keeps writing cannot delay the run forever: the run starts at the latest
2 seconds after the debounce time. `--debounce 0` runs at once.

```bash
jccs watch --interval 1 --debounce 0.5
```

A change made during a run is not lost: the next scan sees it and starts another run.

## Errors while watching

A problem found when `jccs watch` starts stops it, with the exit code of `jccs check`:

```text
jccs: error: /home/user/project/.JCCS/jccs.ini:27: Invalid value 'mnor' for 'fail_on' in [jccs]: must be one of: info, minor, major, fatal.
```

The same problem after the start does not stop it. The run shows the error, `.JCCS/status` says `error`, and
`jccs watch` keeps scanning until a change fixes it:

```text
jccs watch  /home/user/project  run #4  13:43:26  0.01 s

error: /home/user/project/.JCCS/jccs.ini:27: Invalid value 'mnor' for 'fail_on' in [jccs]: must be one of: info, minor, major, fatal.
waiting for a change...
```

The next run compares its findings with the last run that ended without an error, so `New` and `Fixed` stay
meaningful.

## Run a command after each check

`--on-change <command>` runs a shell command after each run, the first one included:

```bash
jccs watch --summary-only \
    --on-change 'echo "exit=$JCCS_EXIT counted=$JCCS_COUNTED new=$JCCS_NEW fixed=$JCCS_FIXED"'
```

The output looks like this, after the first run, then after an edit that adds two findings:

```text
jccs watch  /home/user/project  run #1  13:44:18  0.07 s

Files analysed: 3  |  Findings: 0 (0 fatal, 0 major, 0 minor, 0 info)  |  To review: 0  |  Hidden: 5 below minor
Result: PASSED (0 finding(s) >= minor within max_errors 0; Epitech TA limits respected (fatal 0/0, major 0/0, minor 0/3))
Limits (Epitech TA): ACCEPTED - fatal 0/0, major 0/0, minor 0/3 (findings/tolerated). Epitech TA would accept this project.
New: 0  Fixed: 0  (first run)
exit=0 counted=0 new=0 fixed=0

jccs watch  /home/user/project  run #2  13:44:21  0.04 s

Findings by rule:
  C-G7     1  Trailing spaces
  C-L3     1  Spaces
...
New: 2  Fixed: 0
exit=84 counted=2 new=2 fixed=0
```

The command runs with `/bin/sh -c`, in the project root, with no standard input, and with these variables:

| Variable       | Value                                                          |
|----------------|----------------------------------------------------------------|
| `JCCS_EXIT`    | Exit code `jccs check` would give: `0` or `84`                 |
| `JCCS_COUNTED` | Findings that count toward failure                             |
| `JCCS_NEW`     | Shown findings new since the previous run                      |
| `JCCS_FIXED`   | Shown findings gone since the previous run                     |

- `jccs watch` waits for the command, then prints what it wrote. With `-f json`, the command's standard output goes
  to the standard error, so the standard output stays JSON lines.
- The command does not run after a run that ended with an error.
- A command that exits with a code other than `0` prints `jccs: warning: --on-change exited with <code>`;
  `jccs watch` goes on.
- `--on-change` has no configuration key: a command is never read from a file.

## Desktop notifications

`--notify` sends a desktop notification after a run, through `notify-send`, or `gdbus` when `notify-send` is not
installed. Both talk to the D-Bus session bus of your desktop.

```bash
jccs watch --notify
```

The title is `JCCS: <project>`, the name of the project folder. The body gives the change and the result, such as
`2 new - 2 findings (FAILED)`, `1 fixed - 1 findings (FAILED)`, `Clean - PASSED` or `Error - <message>`. The
notification is critical when the result goes from passed to failed, and stays on screen for 5 seconds.

`--notify-on` chooses when a notification is sent. It compares the findings that count toward failure with the
previous run:

| Run                               | `change` (default) | `new`                  | `always` |
|-----------------------------------|--------------------|------------------------|----------|
| First run                         | No                 | No                     | Yes      |
| Same findings as the previous run | No                 | No                     | Yes      |
| New findings                      | Yes                | Yes                    | Yes      |
| Findings gone, none new           | Yes                | No                     | Yes      |
| First run with an error           | Yes                | No                     | Yes      |
| Another run with an error         | No                 | No                     | Yes      |
| Back from an error                | Yes                | Only with new findings | Yes      |

```bash
jccs watch --notify --notify-on new
```

- **Rate limit:** at most one notification every 2 seconds. A notification inside that window is dropped.
- **Failures:** a notification that fails prints `jccs: warning: notification failed: <reason>`. After 3 failures in a
  row, notifications stop for the session. `jccs watch` itself never stops because of a notification.
- **No desktop:** without a session bus or without both programs, `jccs watch` prints a warning and runs without
  notifications. See [Troubleshooting](#troubleshooting).

## JSON lines

With `-f json`, each run writes one JSON object on one line, for a script or an editor:

```bash
jccs watch -f json
```

The output looks like this, with each `report` object replaced by `{}` to keep the lines short:

```text
{"schema_version": 4, "kind": "run", "run": 1, "started_at": "2026-12-15T15:16:48Z", "duration_ms": 161, "changed": [], "exit_code": 84, "new": 0, "fixed": 0, "suppressed": 0, "report": {}}
{"schema_version": 4, "kind": "run", "run": 2, "started_at": "2026-12-15T15:16:52Z", "duration_ms": 19, "changed": ["src/table.c"], "exit_code": 0, "new": 0, "fixed": 0, "suppressed": 1, "report": {}}
{"schema_version": 4, "kind": "error", "run": 3, "started_at": "2026-12-15T15:16:55Z", "exit_code": 3, "message": "/home/user/project/.JCCS/jccs.ini:27: Invalid value 'mnor' for 'fail_on' in [jccs]: must be one of: info, minor, major, fatal."}
{"schema_version": 4, "kind": "run", "run": 4, "started_at": "2026-12-15T15:16:58Z", "duration_ms": 16, "changed": [".JCCS/jccs.ini"], "exit_code": 0, "new": 0, "fixed": 0, "suppressed": 0, "report": {}}
{"schema_version": 4, "kind": "stop", "runs": 4}
```

| `kind`  | Written                    | Fields                                                                           |
|---------|----------------------------|----------------------------------------------------------------------------------|
| `run`   | After each run             | `run`, `started_at` (UTC), `duration_ms`, `changed`, `exit_code`, `new`, `fixed`, `suppressed`, `report` |
| `error` | After a run with an error  | `run`, `started_at`, `exit_code` (the code of `jccs check`), `message`           |
| `stop`  | When `jccs watch` stops    | `runs`                                                                           |

- `report` is the full JSON report of `jccs check -f json`, described in [Report formats](../reference/report-formats.md).
- `changed` lists the paths seen changed since the previous run, relative to the project root; it is empty for run 1.
- Each line is flushed at once. There is no header, footer or colour.
- Since 3.8.0, `schema_version` is `4` (`3` from 3.5.0 to 3.7.x, `2` from 3.0.0 to 3.4.x): the embedded `report` is
  of contract version `4`. The lines themselves have the same fields as in version `3`.
- Since 3.5.0, a `run` line has `suppressed`: the findings of the previous run that an inline directive now
  suppresses.

## Report files

`--report [FORMAT:]PATH` works as with `jccs check`, and can be repeated. Each file is written again after each run
that ends without an error, so an editor or a browser can reload it:

```bash
jccs watch --report html:report.html --report json:jccs.json
```

- Each file is replaced in one step: a reader never sees a half-written file.
- A run with an error leaves the previous file.
- A file that cannot be written prints `jccs: warning: --report <path> not written: <reason>`; `jccs watch` goes on.

Every format of `jccs check` is accepted here, `sarif` and `junit` included. Only `-f` is limited to `text` and `json`.

## Settings in the configuration

The `[watch]` section sets your defaults. It goes in the project configuration `.JCCS/jccs.ini` or in your global
configuration `~/.JCCS-global/config.ini`:

```ini
[watch]
interval = 1
debounce = 0.5
clear = false
notify = true
notify_on = new
```

| Key         | Flag                     | Not set  |
|-------------|--------------------------|----------|
| `interval`  | `--interval`             | `0.5`    |
| `debounce`  | `--debounce`             | `0.2`    |
| `clear`     | `--no-clear` sets false  | `true`   |
| `notify`    | `--notify` sets true     | `false`  |
| `notify_on` | `--notify-on`            | `change` |

For each setting, the first value set wins: the flag, then the project file, then the global file, then the default.
The values are read when `jccs watch` starts; restart it after you change them. Every key is described in
[Configuration file](../reference/configuration-file.md#watch).

## Flags shared with check

These flags of `jccs check` work the same way and apply to every run: `-r`, `-c`, `-e`, `--include`, `-R`,
`--ruleset`, `--cache`, `--no-cache`, `--fail-on`, `--strict`, `--min-severity`, `--max-errors`, `--explain`, `-s`,
`--summary-only`, `-f text|json`, `--report`, `--changed-only`, `--group-by`, `--top`, `-p`, since 3.5.0
`--show-suppressed` and `--no-suppressions`, and since 3.9.2 `--max-memory`. The global flags `--no-color` and
`--no-addons` work too. With a memory budget, from `--max-memory` or `[jccs] max_memory`, each run stays under it or
shows the error of [Limit the memory of a check](configuration.md#limit-the-memory-of-a-check).

`jccs watch` does not apply a baseline, even with `baseline` set in `.JCCS/jccs.ini`, and has no `--changed-lines`:
every run shows every finding. Both are [`jccs check`](../reference/cli/check.md) flags only, since 3.8.0.

`--group-by` and `--top` keep the same layout for every run, so the largest groups stay on screen while you fix
them:

```bash
jccs watch --group-by rule --top 2
```

A run looks like this:

```text
jccs watch  /home/user/demo  run #1  09:40:32  0.10 s

C-F2 jccs:epitech/functions/naming_functions (2)
  src/utils.c:8:5 function name 'myAdd' is not in snake_case
  src/utils.h:1:5 function name 'myAdd' is not in snake_case

C-G1 jccs:epitech/global_scope/file_header (1)
  src/utils.h:1:1 missing or invalid standard header

... 1 more rules hidden (--top 2)
...
```

Each group is headed by the code and the qualified ID of its rule.

Without `--group-by`, the `group_by` key of `[jccs]` in `.JCCS/jccs.ini` decides. Both flags change the text
layout only: with `-f json` and no text `--report`, they stop with exit code `2`. See
[Group the text report](reports.md#group-the-text-report).

`--changed-only <ref>` computes the changed files again at each run, and `.git/HEAD` and `.git/index` are watched,
so the report follows your commits and your staging:

```bash
jccs watch --changed-only :staged
```

Every flag is listed in [`jccs watch`](../reference/cli/watch.md).

## Flags watch refuses

| Flag                                                          | Message                                                       |
|---------------------------------------------------------------|---------------------------------------------------------------|
| `--fix`, `--diff`, `--rollback`, `--ci`, `--exit-zero`, `-o`, `--stdin`, `--no-history` | `Unknown flag '<flag>' for 'watch'.` |
| `--baseline`, `--no-baseline`, `--changed-lines`              | `Unknown flag '<flag>' for 'watch'.`                          |
| `-f junit`, `-f sarif`, `-f github` and the other formats     | `Invalid value '<format>' for <format> of '-f': ...`          |
| `--interval 20`, `--debounce 6`                               | `Invalid value '20' for <seconds> of '--interval': ...`       |
| `--group-by`, `--top` with `-f json` and no text `--report`   | `<flag> only changes the text format.`                        |
| `--notify-on` without notifications                           | `--notify-on needs --notify.`                                 |
| `--on-change ''`                                              | `--on-change needs a command.`                                |
| `--strict` with another `--fail-on`                           | `Flags '--strict', '--fail-on' cannot be used together.`      |

Each one stops with exit code `2`. Write another format to a file with `--report` instead of `-f`, as the full
message says:

```text
jccs: error: Invalid value 'junit' for <format> of '-f': must be text or json with watch (write other formats with --report FORMAT:PATH)
hint: Expected one of: text, json.
```

## Exit codes

| Exit code | Meaning                                                                     |
|----------:|-----------------------------------------------------------------------------|
| `0`       | Stopped by you: `q` + <kbd>Enter</kbd>, <kbd>Ctrl</kbd>+<kbd>C</kbd> or `SIGTERM` |
| `1`       | Internal error outside a run                                                |
| `2`       | Bad command line                                                            |
| `3`       | Invalid project configuration at start                                      |
| `4`       | Project root missing at start                                               |

`jccs watch` never exits with `84` or `130`. The result of each run is on screen, in the JSON lines, in
`.JCCS/status` and in `JCCS_EXIT`.

## Troubleshooting

### No D-Bus session bus

```text
jccs: warning: --notify: no D-Bus session bus; notifications disabled
```

**Cause:** `DBUS_SESSION_BUS_ADDRESS` is not set and `$XDG_RUNTIME_DIR/bus` does not exist: you run over SSH, in a
container or outside a desktop session. **Fix:** run `jccs watch --notify` from a terminal of your desktop session.

### Neither notify-send nor gdbus

```text
jccs: warning: --notify: neither notify-send nor gdbus found; notifications disabled
```

**Cause:** neither program is on your `PATH`. **Fix:** install `notify-send` (package `libnotify-bin` on Debian and
Ubuntu, `libnotify` on Fedora and Arch).

### Notifications failed

```text
jccs: warning: notification failed: Failed to show notification: Unable to create socket: Operation not permitted
jccs: warning: --notify: 3 notifications failed in a row; notifications disabled
```

**Cause:** the backend cannot reach the notification service, for example from a sandbox. **Fix:** check that
`notify-send test` shows a notification from the same terminal.

### A change does not start a run

**Cause:** the file is not a source of a checked language (a C source, a header, a `Makefile`, or a file of an enabled
addon), it is in a hidden or excluded folder, or it is reached through a symbolic link. **Fix:** save a watched file,
or press <kbd>Ctrl</kbd>+<kbd>C</kbd> and start `jccs watch` again.

### Quit with q does not work

The same applies to `r` + <kbd>Enter</kbd>.

**Cause:** the standard input is not a terminal, so `jccs watch` does not read it. **Fix:** press
<kbd>Ctrl</kbd>+<kbd>C</kbd>, or send `SIGTERM`.

## See also

- [`jccs watch`](../reference/cli/watch.md): every flag, with its syntax and default
- [Shell prompt](../integrations/shell-prompt.md): show the result of the last run in your prompt
- [Caching](caching.md): why a run after one edit is fast
- [Reports](reports.md): the report formats `--report` writes
- [Configuration file](../reference/configuration-file.md#watch): every key of `[watch]`
