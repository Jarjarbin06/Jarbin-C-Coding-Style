# Troubleshooting

[Documentation](README.md) › Troubleshooting

Each entry starts from what you see in the terminal, then gives the cause and the fix. Every message below was
produced by `jccs` itself; paths in them are examples.

## Contents

- [Start with jccs doctor](#start-with-jccs-doctor)
- [Find the entry by exit code](#find-the-entry-by-exit-code)
- [Command not found](#command-not-found)
- [JCCS was not found](#jccs-was-not-found)
- [The virtual environment is missing](#the-virtual-environment-is-missing)
- [Environment check reports broken](#environment-check-reports-broken)
- [A Python module is missing](#a-python-module-is-missing)
- [Bad interpreter](#bad-interpreter)
- [pipx cannot reinstall JCCS](#pipx-cannot-reinstall-jccs)
- [Locale is not UTF-8](#locale-is-not-utf-8)
- [Flag is not available yet](#flag-is-not-available-yet)
- [Unknown flag or command](#unknown-flag-or-command)
- [Flags cannot be used together](#flags-cannot-be-used-together)
- [Group-by needs the text format](#group-by-needs-the-text-format)
- [Override value refused](#override-value-refused)
- [Unknown report format](#unknown-report-format)
- [NUL bytes in the file list](#nul-bytes-in-the-file-list)
- [Error in jccs.ini](#error-in-jccsini)
- [Configuration from JCCS 2.x](#configuration-from-jccs-2x)
- [Rule ID from JCCS 2.x](#rule-id-from-jccs-2x)
- [Unknown ruleset](#unknown-ruleset)
- [Failed within max_errors](#failed-within-max_errors)
- [Limits ignored under another ruleset](#limits-ignored-under-another-ruleset)
- [No active rule](#no-active-rule)
- [Unknown rule selector](#unknown-rule-selector)
- [Wrong custom rule code prefix](#wrong-custom-rule-code-prefix)
- [Not inside a git work tree](#not-inside-a-git-work-tree)
- [Unknown git ref](#unknown-git-ref)
- [Path outside the project root](#path-outside-the-project-root)
- [Root is a file](#root-is-a-file)
- [Target is not a regular file](#target-is-not-a-regular-file)
- [No file to analyse](#no-file-to-analyse)
- [Log cannot be created](#log-cannot-be-created)
- [Cannot write the output](#cannot-write-the-output)
- [Check may take a while](#check-may-take-a-while)
- [Time budget exceeded](#time-budget-exceeded)
- [Check stopped near its memory budget](#check-stopped-near-its-memory-budget)
- [File needs more memory than the budget](#file-needs-more-memory-than-the-budget)
- [Invalid max_memory](#invalid-max_memory)
- [A rule reports nothing](#a-rule-reports-nothing)
- [A directive suppresses nothing](#a-directive-suppresses-nothing)
- [A tool comment is not honoured](#a-tool-comment-is-not-honoured)
- [Directives are not honoured](#directives-are-not-honoured)
- [Review items no longer show](#review-items-no-longer-show)
- [Results look out of date](#results-look-out-of-date)
- [The cache is not used](#the-cache-is-not-used)
- [File not analysed or partly parsed](#file-not-analysed-or-partly-parsed)
- [No fix journal](#no-fix-journal)
- [Rollback keeps a file](#rollback-keeps-a-file)
- [Interactive fix needs a terminal](#interactive-fix-needs-a-terminal)
- [Format did not settle after 10 passes](#format-did-not-settle-after-10-passes)
- [Select has no layout fix](#select-has-no-layout-fix)
- [Since-last shows every finding](#since-last-shows-every-finding)
- [Baseline file cannot be read](#baseline-file-cannot-be-read)
- [Known findings show again](#known-findings-show-again)
- [Escape codes in CI logs](#escape-codes-in-ci-logs)
- [Zsh completion error](#zsh-completion-error)
- [Unknown code for explain](#unknown-code-for-explain)
- [Explain shows built-in values](#explain-shows-built-in-values)
- [Project is already set up](#project-is-already-set-up)
- [Unknown preset](#unknown-preset)
- [Invalid preset](#invalid-preset)
- [Preset from JCCS 2.x](#preset-from-jccs-2x)
- [Hook not written by jccs](#hook-not-written-by-jccs)
- [Cannot edit the pre-commit file](#cannot-edit-the-pre-commit-file)
- [The git hook blocks every commit](#the-git-hook-blocks-every-commit)
- [Format not available with watch](#format-not-available-with-watch)
- [Notify-on needs notify](#notify-on-needs-notify)
- [Watch notifications are disabled](#watch-notifications-are-disabled)
- [jccs ui needs a terminal](#jccs-ui-needs-a-terminal)
- [TERM cannot draw the UI](#term-cannot-draw-the-ui)
- [Textual is not installed](#textual-is-not-installed)
- [Screen needs a project](#screen-needs-a-project)
- [Unknown theme](#unknown-theme)
- [Terminal too small](#terminal-too-small)
- [Mouse does nothing in tmux](#mouse-does-nothing-in-tmux)
- [UI checks run on one core](#ui-checks-run-on-one-core)
- [Copy does not reach the clipboard](#copy-does-not-reach-the-clipboard)
- [Global configuration ignored](#global-configuration-ignored)
- [History not recorded](#history-not-recorded)
- [No global directory for the history](#no-global-directory-for-the-history)
- [Corrupt history store](#corrupt-history-store)
- [Update notice stays after an update](#update-notice-stays-after-an-update)
- [Update notice printed twice](#update-notice-printed-twice)
- [Update notice block without end marker](#update-notice-block-without-end-marker)
- [Remove the update notice by hand](#remove-the-update-notice-by-hand)
- [Addon is not installed](#addon-is-not-installed)
- [Addon version out of range](#addon-version-out-of-range)
- [Addon requirement refused](#addon-requirement-refused)
- [Addon section of a disabled addon](#addon-section-of-a-disabled-addon)
- [Unknown language](#unknown-language)
- [No language to check](#no-language-to-check)
- [Addon written for another API](#addon-written-for-another-api)
- [Invalid addon manifest](#invalid-addon-manifest)
- [Broken addon reference](#broken-addon-reference)
- [Rule of an addon refused](#rule-of-an-addon-refused)
- [Addon test fails](#addon-test-fails)
- [A frontend raised on a file](#a-frontend-raised-on-a-file)
- [A worker process crashed](#a-worker-process-crashed)
- [Addon setting refused](#addon-setting-refused)
- [Unreadable project file](#unreadable-project-file)
- [See also](#see-also)

## Start with jccs doctor

Since 2.2.0, `jccs doctor` checks the installation, the completion scripts, the project, the global folder and git in
one run. Each problem comes with a `fix:` line, and `jccs doctor --fix` repairs the safe cases after a confirmation,
then asks about each repair that runs an installer or edits a file you commit (since 3.6.0):

```bash
jccs doctor
```

Lines marked `error` make `jccs doctor` exit with exit code `4`. See [Doctor](guides/doctor.md) for what each check
means and what `--fix` repairs.

## Find the entry by exit code

| Exit code | Meaning                                   | Entries                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                     |
|----------:|-------------------------------------------|---------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------|
|       `2` | Bad command line                          | [Flag is not available yet](#flag-is-not-available-yet), [Unknown flag or command](#unknown-flag-or-command), [Flags cannot be used together](#flags-cannot-be-used-together), [Group-by needs the text format](#group-by-needs-the-text-format), [Rule ID from JCCS 2.x](#rule-id-from-jccs-2x), [Unknown ruleset](#unknown-ruleset), [Interactive fix needs a terminal](#interactive-fix-needs-a-terminal), [Unknown code for explain](#unknown-code-for-explain), [Project is already set up](#project-is-already-set-up), [Unknown preset](#unknown-preset), [Format not available with watch](#format-not-available-with-watch), [Notify-on needs notify](#notify-on-needs-notify), [jccs ui needs a terminal](#jccs-ui-needs-a-terminal), [TERM cannot draw the UI](#term-cannot-draw-the-ui), [Screen needs a project](#screen-needs-a-project), [Unknown theme](#unknown-theme), [Override value refused](#override-value-refused), [Unknown report format](#unknown-report-format), [NUL bytes in the file list](#nul-bytes-in-the-file-list), [Root is a file](#root-is-a-file), [Invalid max_memory](#invalid-max_memory), [Select has no layout fix](#select-has-no-layout-fix) |
|       `3` | Invalid configuration                     | [Error in jccs.ini](#error-in-jccsini), [Configuration from JCCS 2.x](#configuration-from-jccs-2x), [Rule ID from JCCS 2.x](#rule-id-from-jccs-2x), [Unknown ruleset](#unknown-ruleset), [No active rule](#no-active-rule), [Unknown rule selector](#unknown-rule-selector), [Wrong custom rule code prefix](#wrong-custom-rule-code-prefix), [Invalid preset](#invalid-preset), [Preset from JCCS 2.x](#preset-from-jccs-2x), [Addon requirement refused](#addon-requirement-refused), [Addon section of a disabled addon](#addon-section-of-a-disabled-addon), [Unknown language](#unknown-language), [Addon written for another API](#addon-written-for-another-api), [Invalid addon manifest](#invalid-addon-manifest), [Broken addon reference](#broken-addon-reference), [Rule of an addon refused](#rule-of-an-addon-refused), [Addon setting refused](#addon-setting-refused), [Unreadable project file](#unreadable-project-file), [Baseline file cannot be read](#baseline-file-cannot-be-read), [Invalid max_memory](#invalid-max_memory)                                                                                                                                        |
|       `4` | Environment problem (git, network, files) | [Start with jccs doctor](#start-with-jccs-doctor), launcher, git, paths, environment check, [A Python module is missing](#a-python-module-is-missing), rollback and `jccs init` entries, [Textual is not installed](#textual-is-not-installed), [Addon is not installed](#addon-is-not-installed), [Addon version out of range](#addon-version-out-of-range), [No language to check](#no-language-to-check), [Target is not a regular file](#target-is-not-a-regular-file), [Log cannot be created](#log-cannot-be-created), [Cannot write the output](#cannot-write-the-output), [No global directory for the history](#no-global-directory-for-the-history), [Corrupt history store](#corrupt-history-store), [Check stopped near its memory budget](#check-stopped-near-its-memory-budget), [File needs more memory than the budget](#file-needs-more-memory-than-the-budget)                                                                                                                                                                                                                                                                                                            |
|       `5` | Time budget of `--timeout` exceeded       | [Time budget exceeded](#time-budget-exceeded)                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                               |
|       `1` | A check, a frontend or JCCS crashed       | [A frontend raised on a file](#a-frontend-raised-on-a-file), [A worker process crashed](#a-worker-process-crashed), [Format did not settle after 10 passes](#format-did-not-settle-after-10-passes)                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                         |
|      `84` | Findings at or above the threshold        | Not a problem: see [Findings and review items](concepts/findings-and-review-items.md), [Failed within max_errors](#failed-within-max_errors), [Addon test fails](#addon-test-fails)                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                         |
|     `127` | The shell found no `jccs` command         | [Command not found](#command-not-found)                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                     |

## Command not found

```text
bash: jccs: command not found
```

**Cause:** the `jccs` launcher is not installed, or its directory is not in your `PATH`.

**Fix:** with **pipx**, `pipx ensurepath` adds its directory to your `PATH`; open a new terminal afterwards. From a
**JCCS** checkout, install the virtual environment and the launcher, then make sure the launcher directory
(`~/.local/bin` by default) is in your `PATH`:

```bash
make install
echo "$PATH" | tr ':' '\n' | grep -x "$HOME/.local/bin"
```

If the second command prints nothing, add `export PATH="$HOME/.local/bin:$PATH"` to your shell startup file.

## JCCS was not found

```text
jccs: error: JCCS was not found in '/home/user/tools/Jarbin-C-Coding-Style'.
hint: The repository was moved or deleted: run 'make install' again from it.
```

**Cause:** the installed launcher points to the checkout by its absolute path, and the checkout was moved or deleted.

**Fix:** run the installation again from the checkout's new location:

```bash
make install
```

## The virtual environment is missing

```text
jccs: error: The virtual environment of JCCS is missing ('/home/user/tools/Jarbin-C-Coding-Style/.venv/bin/python').
hint: Run 'make install' in '/home/user/tools/Jarbin-C-Coding-Style'.
```

**Cause:** the checkout has no `.venv/`: it was deleted, or the launcher was copied from another machine.

**Fix:** recreate it from the checkout:

```bash
make install
```

## Environment check reports broken

```text
  fail  jarbin-toolkit-time     not installed (1.0.0.2 required)
  fail  jarbin-toolkit-log      1.0.0.9 installed, 1.0.1.2 required
...
Environment: broken (2 problem(s))
```

**Cause:** `jccs info --check-env` exits with code `4` when Python is older than required, when a dependency is
missing or at another version than the pinned one, or when the built-in rules fail to load. A `warn` line (git
missing, invalid project configuration) does not change the exit code.

**Fix:** reinstall the pinned dependencies from the checkout, then check again:

```bash
make update
jccs info --check-env
```

## A Python module is missing

```text
jccs: error: the Python module 'jarbin_toolkit_time' is missing: this installation of JCCS is incomplete.
hint: Reinstall JCCS with its installer (pipx reinstall jarbin-c-coding-style, or uv sync in a checkout), then run jccs doctor.
```

**Cause:** a package **JCCS** depends on was removed from its environment, for example by a `pip uninstall` or a
`uv pip` command run in the wrong environment. Every command stops with exit code `4`, `jccs doctor` included, since
3.6.0 (before, the message was an internal error).

**Fix:** reinstall **JCCS** with the installer you used, then check the installation:

```bash
pipx reinstall jarbin-c-coding-style
```

```bash
jccs doctor --offline
```

From a checkout, run `uv sync` in it, then `make install-addons` to install the official addons again.

## Bad interpreter

```text
bash: /home/user/.local/bin/jccs: /home/user/.local/share/pipx/venvs/jarbin-c-coding-style/bin/python: bad interpreter: No such file or directory
```

**Cause:** the first line of the `jccs` command names a **Python** that no longer exists, usually after a **Python**
upgrade removed the one **pipx** used. `jccs doctor` reports it as an `error` on `install.interpreters` when another
`jccs` can still run.

**Fix:** reinstall **JCCS** so that its environment uses an existing **Python**:

```bash
pipx reinstall jarbin-c-coding-style
```

When a working `jccs` is left, `jccs doctor --fix` runs this command after a question of its own (since 3.6.0). See
[Repairs after a question](guides/doctor.md#repairs-after-a-question).

## pipx cannot reinstall JCCS

`pipx install --force jarbin-c-coding-style` stops with an error that ends with
`this record has no preinstall history`.

**Cause:** the environment of **JCCS** was created by an older **pipx**, and the newer one cannot replace it in place.
`pipx install --force` also drops the addons you injected: `jccs check` then says
[Addon is not installed](#addon-is-not-installed).

**Fix:** remove the environment, install **JCCS** again, then inject the addons again:

```bash
pipx uninstall jarbin-c-coding-style
```

```bash
pipx install "jarbin-c-coding-style[ui]"
```

```bash
pipx inject --force jarbin-c-coding-style jccs-python
```

`jccs doctor --fix` offers the `pipx inject` of an enabled addon that is missing, after a question (since 3.6.0).

## Locale is not UTF-8

```text
environment
  warning  encoding              the output encodes iso8859-1, not UTF-8: names and messages are escaped
           fix: export LANG=C.UTF-8 (or another UTF-8 locale)
```

**Cause:** the output or the locale is not **UTF-8**. **JCCS** writes **UTF-8** symbols and the text of your files:
with another encoding they can show wrong, and some views draw ASCII instead. `jccs doctor` reports it on
`environment.encoding` (since 3.6.0); a locale variable that names another character set while the output is
**UTF-8** gives `the locale <name> is not UTF-8` instead. A source file that is not **UTF-8** is another matter:
since 3.5.1, its bytes show as `\xNN` in the findings.

**Fix:** use a **UTF-8** locale, in your shell start-up file to keep it:

```bash
export LANG=C.UTF-8
```

## Flag is not available yet

```text
jccs: error: '--timeout' is not available yet in this version of JCCS.
```

**Cause:** the installed **JCCS** is older than the flag. Such a flag exits with code `2`. `--cache` and `--no-cache`
work since 2.1.0, `--parallel` since 3.3.0, `--timeout` since 3.6.0, `--baseline` and `--baseline-write` since 3.8.0.
Since 3.8.0, every flag of `jccs check` is available.

**Fix:** update **JCCS** (see [Update JCCS](guides/updating.md)), or remove the flag. To tolerate the existing findings
of a project, write a baseline:

```bash
jccs check --baseline-write .JCCS/baseline.json
```

## Unknown flag or command

```text
jccs: error: Unknown flag '--fixx' for 'check'.
hint: Did you mean '--fix' or '--ci'?
```

**Cause:** a typing error in a flag or a command (`Unknown command 'chek' for 'jccs'`). The hint lists the closest
names.

**Fix:** use a name from the hint, or list the flags of the command:

```bash
jccs check --help
```

## Flags cannot be used together

```text
jccs: error: Flags '--strict', '--fail-on' cannot be used together.
```

**Cause:** `--strict` already sets the threshold to `info`, so it refuses any other `--fail-on` level. In the same
way, `Flags '--cache', '--no-cache' cannot be used together.` comes from turning the cache on and off in one run.

**Fix:** keep one of the two:

```bash
jccs check --fail-on major
```

## Group-by needs the text format

```text
jccs: error: --group-by only changes the text format.
hint: Use -f text, or add --report text:PATH.
```

**Cause:** `--group-by` and `--top` change the layout of the text report only. With `-f json` (or another format) and
no `text` report file, they would change nothing, so `jccs check` and `jccs watch` stop with exit code `2`. The
message names `--top` when that flag is the one given.

**Fix:** drop the flag, or add a text report:

```bash
jccs check -f json --group-by rule --report text:jccs.txt
```

The `group_by` key of `.JCCS/jccs.ini` is never refused: other formats ignore it.

## Override value refused

```text
jccs: error: Invalid value 'abc' for 'max_lines' of rule 'jccs:epitech/functions/number_of_lines' in --override: must be an integer.
```

**Cause:** a value or an argument given to `-S` / `--override` does not fit the rule. Since 3.9.1 the run stops with
exit code `2`, a bad command line, and the message names `--override`, not `.JCCS/jccs.ini`. An unknown argument
gives `Unknown argument 'nope' for rule '<rule>' in --override.` with the arguments of the rule in the hint, and a
missing value gives `Wrong number of values for '-S'.`

**Fix:** give the rule, one of its arguments and a valid value. `jccs rule --show <rule>` lists the arguments:

```bash
jccs rule --show C-F4
jccs check -S C-F4 max_lines 25
```

## Unknown report format

```text
jccs: error: Unknown report format 'jsno' in --report 'jsno:out.json' (formats: text, json, junit, sarif, github, html, codeclimate, checkstyle, jsonl, markdown, review).
hint: For a file whose name holds a colon, give its format first: --report <format>:jsno:out.json.
```

**Cause:** the part of `--report` before the first `:` is not a report format. Since 3.9.1 the run stops with exit
code `2`.

**Fix:** correct the format. For a file whose name holds a colon, give the format first, or an absolute path:

```bash
jccs check --report json:out.json
jccs check --report json:jsno:out.json
```

## NUL bytes in the file list

```text
jccs: error: --stdin-filelist: the list holds NUL bytes.
hint: Add --null to read NUL-separated paths (git ls-files -z, find -print0).
```

**Cause:** the list given on standard input is separated by NUL bytes, but `--null` is missing. The run stops with
exit code `2` (since 3.9.1). Standard input, file lists and baselines are also read within a size limit, so a
device such as `/dev/zero` is refused instead of filling the memory.

**Fix:** add `--null`:

```bash
git ls-files -z '*.c' | jccs check --stdin-filelist --null
```

## Error in jccs.ini

```text
jccs: error: /home/user/project/.JCCS/jccs.ini:30: Unknown key 'max_error' in [jccs].
hint: Did you mean 'max_errors'?
```

**Cause:** the project configuration has an unknown key, an invalid value or broken INI syntax (`Invalid INI syntax`,
followed by the line). `jccs check` exits with code `3`. Since 2.1.0, an invalid value gives its line after the path,
and since 3.0.0 an unknown key does too:

```text
jccs: error: /home/user/project/.JCCS/jccs.ini:22: Invalid value 'huge' for 'fail_on' in [jccs]: must be one of: info, minor, major, fatal.
```

**Fix:** correct the line named in the message, then run the check again:

```bash
jccs check --summary-only
```

An invalid `min_jccs_version` is quoted as written (since 3.9.1):

```text
jccs: error: /home/user/project/.JCCS/jccs.ini: Invalid min_jccs_version 'banana': expected a version such as 3.9 or 3.9.1.
```

A file that is not UTF-8 text, cannot be read or is not a regular file is an error too, with the offset of the first
bad byte (since 3.9.1):

```text
jccs: error: /home/user/project/.JCCS/jccs.ini: The file is not UTF-8 text (byte 0xe9 at offset 6715).
hint: Save it as UTF-8 text, or remove it and run jccs init.
```

## Configuration from JCCS 2.x

```text
jccs: error: /home/user/project/.JCCS/jccs.ini: configuration schema 2 is from JCCS 2.x; JCCS 3.0.0 and later read schema 3 or later.
hint: Rule IDs are qualified since 3.0.0. See the migration guide: https://github.com/Jarjarbin06/Jarbin-C-Coding-Style/blob/main/docs/guides/migrating-to-3.md
```

**Cause:** the `[jccs]` section of `.JCCS/jccs.ini` says `version = 1` or `version = 2`: the file was written by
**JCCS** 2.x, whose rule IDs changed in 3.0.0. Every command that reads it stops with exit code `3`. **JCCS** never
rewrites the file for you.

**Fix:** set `version = 3` in `[jccs]`, replace the 2.x rule IDs as [Migrate to JCCS 3](guides/migrating-to-3.md)
shows, then run the check again:

```bash
jccs check --summary-only
```

## Rule ID from JCCS 2.x

```text
jccs: error: --only: 'functions/number_of_lines' is not a rule ID in JCCS 3.0.0; did you mean jccs:epitech/functions/number_of_lines (C-F4)?
hint: Rule IDs are qualified since 3.0.0. See the migration guide: https://github.com/Jarjarbin06/Jarbin-C-Coding-Style/blob/main/docs/guides/migrating-to-3.md
```

**Cause:** a flag or a configuration file names a rule, or a group of rules, in the 2.x form:
`functions/number_of_lines`, `functions/*` or `functions`. Since 3.0.0, rule IDs name their ruleset. On the command
line the run stops with exit code `2`; in `.JCCS/jccs.ini` or a preset, the message starts with the file and the run
stops with exit code `3`.

A `[rule:<id>]` section named with a 2.x ID gives the section to write instead:

```text
jccs: error: /home/user/project/.JCCS/jccs.ini: [rule:functions/number_of_lines] names a rule by its 2.x ID; write [rule:jccs:epitech/functions/number_of_lines].
hint: Rule IDs are qualified since 3.0.0. See the migration guide: https://github.com/Jarjarbin06/Jarbin-C-Coding-Style/blob/main/docs/guides/migrating-to-3.md
```

**Fix:** use the code or the qualified ID the message suggests, or a code pattern for a group:

```bash
jccs check --only C-F4
jccs check --only 'C-F*'
```

The [migration guide](guides/migrating-to-3.md#old-and-new-rule-ids) gives the 3.0.0 ID of every 2.x rule.

## Unknown ruleset

```text
jccs: error: --ruleset: Unknown ruleset 'kernel'.
hint: Known rulesets: epitech, gnu, linux, make.
```

**Cause:** `--ruleset` names a ruleset that does not exist, and the run stops with exit code `2`. In the `[rulesets]`
section of `.JCCS/jccs.ini`, the same mistake stops the run with exit code `3`:

```text
jccs: error: /home/user/project/.JCCS/jccs.ini: Unknown ruleset 'kernel' for c in [rulesets].
hint: Known rulesets of c: epitech, gnu, linux.
```

**Fix:** use a name of the hint, or list the rulesets with their language:

```bash
jccs rule --list-rulesets
```

## Failed within max_errors

```text
Result: FAILED (0 finding(s) >= fatal within max_errors 0; Epitech TA limits exceeded (fatal 0/0, major 5/0, minor 12/3))
Limits (Epitech TA): REJECTED - fatal 0/0, major 5/0, minor 12/3 (findings/tolerated). Epitech TA would reject this project: major 5/0, minor 12/3.
```

**Cause:** the count is within `max_errors`, but a severity has more findings than its
[`[limits]`](reference/configuration-file.md#limits). The limits count every severity, whatever `fail_on`, and fail
the run with exit code `84`. The `epitech` preset of `jccs init` sets them; `linux` and `gnu` do not.

**Fix:** correct the findings of the severities named after `would reject this project`. To keep the verdict without
failing, add `--exit-zero`; to remove it, leave the keys of `[limits]` empty. See
[Compare with grader limits](guides/limits.md).

## Limits ignored under another ruleset

```text
jccs: warning: [limits] (Epitech TA) ignored: they were written for c=epitech, make=make, this run uses c=gnu
```

**Cause:** the `[limits]` of `.JCCS/jccs.ini` judge the rulesets of that file only. A run with another
[`--ruleset`](reference/cli/check.md#--ruleset), such as `c=gnu` on a project set up with the **Epitech** TA limits,
ignores them (since 3.9.1): no `Limits` line, no verdict in the reports, and no effect on the exit code. Only
`fail_on` and `max_errors` decide.

**Fix:** nothing is required for a one-off run with another ruleset. To judge that ruleset with limits, change
`[rulesets]` in `.JCCS/jccs.ini` instead of passing `--ruleset`. See [Grader limits](guides/limits.md).

## No active rule

```text
jccs: error: /home/user/project/.JCCS/jccs.ini: No active rule.
hint: Check the [rules] selection of the config and --only.
```

**Cause:** `[rules] disable` removes every rule, for example `disable = *`, or `--only` selects nothing that is
enabled.

**Fix:** narrow the `disable` list in `.JCCS/jccs.ini`, then list what is active:

```bash
jccs rule --list
```

## Unknown rule selector

```text
jccs: error: Unknown rule selector 'C-X9'.
hint: Did you mean 'C-G9'?
```

**Cause:** `--only`, `--override` or the `[rules]` section names a code, a rule or a group that does not exist. The
command stops with exit code `3`. A selector in the 2.x form gets another message: see
[Rule ID from JCCS 2.x](#rule-id-from-jccs-2x).

**Fix:** find the right name. A rule is named by its code (`C-L3`) or its qualified ID
(`jccs:epitech/layout_inside_a_function_scope/spaces`):

```bash
jccs rule --search spaces
```

## Wrong custom rule code prefix

```text
jccs: error: /home/user/project/.JCCS/rules/team/no_todo.ini: Code 'TEAM-1' of custom rule 'project:team/no_todo' does not start with 'PRJ-'.
hint: Custom rule codes start with the [rules] custom_prefix ('PRJ-').
```

**Cause:** since 3.0.0, the `code` of a custom rule must start with the prefix of `[rules] custom_prefix` in
`.JCCS/jccs.ini` (`PRJ-` by default), so that it never takes the code of a built-in rule. Every run stops with exit
code `3`. `jccs rule --validate` reports the same problem on the rule file.

**Fix:** change the `code` of the rule (`code = PRJ-T1`), leave it empty to name the rule by its ID, or set the
prefix your codes already use:

```ini
[rules]
custom_prefix = TEAM-
```

## Not inside a git work tree

```text
jccs: error: '/home/user/project' is not inside a git work tree (git rev-parse failed: fatal: not a git repository (or any parent up to mount point /))
hint: --changed-only and --changed-lines only work in a git repository.
```

**Cause:** `--changed-only` compares files with git, and the project is not a git repository. Since 3.8.0,
`--changed-lines` gives the same message. It ends with `(git is not installed.)` when git is missing from `PATH`.
Without these flags, **JCCS** does not need git.

**Fix:** run the check without `--changed-only` or `--changed-lines`, or install git and run it inside the repository:

```bash
jccs check
```

## Unknown git ref

```text
jccs: error: Unknown git ref 'main'.
hint: Fetch it first: git fetch origin main
```

**Cause:** `--changed-only <git-ref>` or `--changed-lines <git-ref>` (since 3.8.0) names a branch or commit that the
local repository does not have. CI jobs often clone a single branch, or only the last commit.

**Fix:** fetch the ref, then check again:

```bash
git fetch origin main
jccs check --changed-only origin/main
```

## Path outside the project root

```text
jccs: error: '/home/user/project/../other/main.c' is outside the project root '/home/user/project'.
```

**Cause:** a positional path is not under the project root. **JCCS** finds the root by walking up to the first
directory with `.JCCS/` or `.git`; see [How JCCS works](concepts/how-jccs-works.md#the-project-and-its-root).

**Fix:** run the check from the other project, or point `--root` at it:

```bash
jccs check --root ../other
```

## Root is a file

```text
jccs: error: '/home/user/project/main.c' is a file, not a directory: give its folder with -r, or the file as a path.
```

**Cause:** `-r` / `--root` names a file. Since 3.9.1 the run stops with exit code `2`. A root that does not exist
stays an environment problem, with exit code `4`: `Root directory '<path>' does not exist.`

**Fix:** give the folder with `-r`, or the file as a path:

```bash
jccs check -r /home/user/project
jccs check main.c
```

## Target is not a regular file

```text
jccs: error: '/home/user/project/ff.c' is not a regular file (a pipe, a socket or a device).
hint: Name the files to check.
```

**Cause:** a path given to `jccs check` is a FIFO, a socket or a device, or cannot be read
(`'<path>' cannot be read: permission denied.`, with the hint `Fix its permissions, or leave it out.`). Since 3.9.1
the run stops with exit code `4` instead of passing silently. A file found while walking the project that cannot
be read gets a `jccs/file-skipped` item instead.

**Fix:** name regular files, or fix the permissions:

```bash
chmod u+r main.c
```

## No file to analyse

```text
jccs: warning: no file to analyse under '/home/user/project' (check the include/exclude settings and .gitignore)
```

**Cause:** the run found no file to analyse and passes with exit code `0`. In a git repository, files listed in
`.gitignore` are not part of the project; the `include` and `exclude` keys of `.JCCS/jccs.ini` filter the rest.

**Fix:** check where the files are and what filters them. To check git-ignored files, set `use_gitignore = false` in
the `[jccs]` section of `.JCCS/jccs.ini`:

```bash
git check-ignore -v build/gen.c
jccs info --config-path
```

## Log cannot be created

```text
jccs: error: Cannot create the log in '/home/user/project/.JCCS/logs': Permission denied
hint: Use --no-log, or make '/home/user/project/.JCCS/logs' a writable directory.
```

**Cause:** `jccs check` writes a log of each run in `.JCCS/logs/`, and that folder cannot be created or written: it
is read-only, or a file has its name (`File exists`). The run stops with exit code `4`.

**Fix:** make the folder writable, or run without a log:

```bash
chmod u+w .JCCS/logs
jccs check --no-log
```

## Cannot write the output

```text
jccs: error: cannot write the output: No space left on device.
```

**Cause:** the standard output cannot take the report: the disk is full, or the output goes to a full device such as
`/dev/full`. The run stops with exit code `4` (since 3.9.1). A closed standard output gives
`jccs: error: standard output is closed.`, and a report file of `-o` or `--report` that cannot be written gives its
real cause: `Cannot write '/dev/full': No space left on device.` A pipe closed by its reader, such as `| head`, ends
quietly, and a closed standard error never changes the exit code.

**Fix:** free some space, or send the output to a file or to `/dev/null`:

```bash
jccs check > jccs.txt
```

## Check may take a while

```text
jccs: warning: 1600 files to analyse: this check may take about 14 s (estimated from the file sizes)
```

**Cause:** the check is estimated to last 10 seconds or more. The estimate counts the files to analyse and their size;
when the history of the project has a full run, a slower last run raises it. Files whose results are in the
[result cache](guides/caching.md) count as fast. The check runs anyway; the warning goes to stderr only, so reports on
stdout and the exit code do not change. `jccs ui` shows it as a notification.

**Fix:** nothing is required. To make runs shorter, keep the result cache on (the default) or check only some files
(a directory, or [`--changed-only`](reference/cli/check.md#--changed-only)). To hide the warning, run with `-s`:

```bash
jccs check src/
jccs check -s
```

With `--fix`, the estimate also counts the cost of fixing, which follows the size of every file to analyse, even the
files of the result cache (since 3.9.1):

```text
jccs: warning: 80 files to analyse: this check and its fixes may take about 14 s (estimated from the file sizes and the cost of fixing)
```

## Time budget exceeded

```text
main.c:1:1: info [jccs/timeout] file not analysed: the run reached its time budget of 30 s (--timeout)
tree.c:1:1: info [jccs/timeout] file not analysed: the run reached its time budget of 30 s (--timeout)
...
Result: TIMEOUT (time budget of 30 s exceeded: 2 file(s) not analysed; 0 finding(s) >= minor in the files analysed)
```

**Cause:** the run took longer than the budget of `--timeout` (since 3.6.0). **JCCS** stopped before the files listed,
kept the findings of the files it checked, and exited with exit code `5`, whatever the findings. The run is not
recorded in the history, and the files it did not check are not stored in the result cache. A file in progress is
never interrupted, so a run can end a little after its budget.

**Fix:** raise the budget, or check less at once, for example only the files changed in the pull request. A warm
result cache makes the next run much faster:

```bash
jccs check --timeout 120 --changed-only origin/main
```

## Check stopped near its memory budget

```text
jccs: error: The check stopped at 440 MB, near its budget [jccs] max_memory = 256 MB.
hint: Raise max_memory (or --max-memory), check fewer files at once, or use fewer workers (-p).
```

**Cause:** the check reached 95 % of its memory budget, set by `[jccs] max_memory`, the global `config.ini` or
`--max-memory` (since 3.9.2). **JCCS** stopped it with exit code `4`, whatever the findings. It wrote no report, no
fix and no history entry. The memory is checked between two files, so the peak shown can be above the budget.

**Fix:** raise the budget for one run, or check less at once with fewer workers:

```bash
jccs check --max-memory 2G
jccs check -p 1 src/
```

To keep the budget, raise `max_memory` in `.JCCS/jccs.ini`. See
[Limit the memory of a check](guides/configuration.md#limit-the-memory-of-a-check).

## File needs more memory than the budget

```text
jccs: error: src/big.c needs about 181 MB, more than [jccs] max_memory = 256 MB.
hint: Raise max_memory (or --max-memory), exclude the file, or lower [jccs] max_file_size.
```

**Cause:** the estimated memory of this one file, plus the base of **JCCS**, is above the memory budget (since
3.9.2). The estimate is about 220 bytes per byte of source. The check stops before it starts, with exit code `4`.
Every file of a checked language counts, even one outside the paths you check: it is analysed for its facts.

**Fix:** raise the budget, or keep the file out of the project. A generated or vendored file belongs in `exclude`;
`max_file_size` keeps large files listed but not loaded:

```ini
[jccs]
exclude = src/big.c
```

## Invalid max_memory

```text
jccs: error: /home/user/project/.JCCS/jccs.ini: Invalid max_memory: 'lots' is not a memory size (write it as 768M, 1G or 1.5G, or none).
```

**Cause:** `max_memory` in `.JCCS/jccs.ini` or in `~/.JCCS-global/config.ini` is not a size, or is below `256M`
(`is below the smallest budget, 256M`). The command stops with exit code `3`. The same value given to `--max-memory`
stops with exit code `2`:

```text
jccs: error: Invalid value '100M' for <size> of '--max-memory': '100M' is below the smallest budget, 256M
```

**Fix:** write a size with the unit `K`, `M` or `G`, at least `256M`, or leave the value empty for no limit:

```ini
[jccs]
max_memory = 1G
```

## A rule reports nothing

**Cause:** the rule is not active: it is disabled in `[rules] disable` or in its `[rule:<id>]` section, or it is a
`preview` rule that is not enabled. `jccs rule --search` shows `off` in its active column, and `jccs rule --show`
prints `active: no`.

**Fix:** find the rule and its state, then enable it with `jccs rule --enable <rule>` or by removing it from the
`disable` list:

```bash
jccs rule --search spaces
jccs rule --show C-L3
```

A rule of a ruleset the project does not use shows `not selected`: choose its ruleset, or add the rule alone with
`[rules] enable`. See [Select rules](guides/selecting-rules.md#choose-a-ruleset).

## A directive suppresses nothing

```text
src/table.c:8:28: info [jccs/unused-suppression] 'C-V1' suppresses nothing here
```

**Cause:** the rule the directive names reports nothing in its scope: another rule reports the finding (`C-F2` for a
function name, `C-V1` for a variable), or the scope misses its line (`ignore` covers the line of the directive,
`ignore-next` the next line of code).

**Fix:** list the findings with their codes, then name the right rule or move the directive. Remove an unused
selector with the unsafe fixes:

```bash
jccs check --show-suppressed
jccs check --fix --unsafe-fixes --diff
```

See [Suppress findings in the code](guides/suppressing-findings.md#choose-the-scope).

## A tool comment is not honoured

**Cause:** a comment of another tool (`# noqa: E501`, `// NOLINT(...)`, `// eslint-disable-next-line ...`) is
honoured only when its addon declares the form, the tool is in `[suppressions] native`, the policy is `allow`, and
one of its names matches a rule that checks the same thing. A comment without a rule list is never honoured: it is
reported as `jccs/ignored-suppression`.

**Fix:** check the `[suppressions]` section, then write the **JCCS** form, which works for every rule:

```bash
jccs check --show-suppressed --min-severity info
```

```python
url = "https://example.org/a/very/long/path"  # jccs: ignore[PYPEP8-E501] -- URL
```

## Directives are not honoured

```text
src/table.c:8:4: info [jccs/ignored-suppression] suppression directives are not honoured in this project ([suppressions] policy = forbid)
src/table.c:8:4: minor [jccs/invalid-suppression] this project requires a reason ([suppressions] policy = require-reason) (add ` -- <reason>`)
```

**Cause:** the `[suppressions] policy` of `.JCCS/jccs.ini` refuses the directive. `jccs init` writes `forbid` with the
`epitech` preset, so that **JCCS** counts what the graders count, and `require-reason` with `linux` and `gnu`.

**Fix:** fix the finding, or add a reason after ` -- `. Change the policy only when the project allows directives:

```ini
[suppressions]
policy = require-reason
```

The `[suppressions]` section needs `version = 4` or later in `[jccs]`; with an older schema, every run stops with
`[suppressions] needs the configuration schema 4 (this file declares version = 3).`

See [Set the project policy](guides/suppressing-findings.md#set-the-project-policy).

## Review items no longer show

```text
Files analysed: 3  |  Findings: 3 (0 fatal, 0 major, 3 minor, 0 info)  |  To review: 0  |  Hidden: 12 below minor
```

**Cause:** since 2.1.0, `jccs check` hides diagnostics below `minor` by default, in the output and in every report.
Most review items, and `info` findings, have the severity `info`. The `Hidden` count gives how many were left out.

**Fix:** lower the minimum severity shown. The exit code stays the same:

```bash
jccs check --min-severity info
```

A rule whose findings are `info` looks silent for the same reason, even when `--fail-on info` or `--strict` makes
them count: the summary line then says how many hidden results count (`Hidden: 26 below minor (3 counted)`).

## Results look out of date

**Cause:** since 2.1.0, `jccs check` reuses stored results for files that did not change. A result that looks stale
points to a change the cache did not see, for example a file edited by a tool that restores its content, or a bug.
The `-V` line `cache: 3/3 file(s) from cache` shows that the results came from the cache.

**Fix:** run the check without the cache. If the results differ, delete the cache, and report the difference:

```bash
jccs check --no-cache
rm -rf .JCCS/cache
```

`jccs --paths` prints the cache directory on its `cache:` line when `cache_dir` moves it.

## The cache is not used

```text
jccs: info: cache: unusable (cannot open the cache: database is locked), every file analysed
```

**Cause:** the cache never stops a run, so a problem with it shows only in the `-V` trace (`--verbose`):

- **`cache: off`:** `--no-cache`, `cache = false`, or `--ci` without `--cache <dir>`.
- **`database is locked`:** another `jccs check` held the cache for more than one second.
- **`read only; the cache is not writable`:** results are read but not saved; the directory is not writable.
- **`the corrupted cache was recreated`:** the file was damaged and is now empty; the next run is fast again.
- **`cannot create the cache directory: file exists`:** `--cache` or `cache_dir` names a file.

**Fix:** let the other run finish, make the directory writable, or point the cache at a directory. Then check the
trace again:

```bash
chmod u+w .JCCS/cache
jccs check -V
```

## File not analysed or partly parsed

```text
big.c:1:1: info [jccs/file-skipped] file not analysed: larger than 1048576 bytes
odd.c:10:5: info [jccs/syntax-error] 1 region(s) could not be parsed; syntax checks skip them
```

**Cause:** `jccs/file-skipped` marks a file above `max_file_size` or unreadable. `jccs/syntax-error` marks code the
parser could not read: **JCCS** does not expand macros, so unusual macro code or a type from a header outside the
project can confuse it. Since 3.9.1 the parser reads the common macros of real projects (a macro giving the return
type, `extern "C"` blocks, export macros, statement macros with a body), and code nested more than 100 levels deep
becomes one unparsed region. For a file of an addon language, the frontend of the addon reports the regions it could
not parse. Both are `info` items.

Since 3.9.1, a source file with binary content, or saved as UTF-16 or UTF-32, is not checked either, and says so:

```text
bin.c:1:1: minor [jccs/file-skipped] file not analysed: binary content (NUL bytes) in a source file
u.c:1:1: minor [jccs/encoding] file is UTF-16 text, not UTF-8; it is not checked
```

The binary file never counts toward failure; the `jccs/encoding` finding does. Save the file as UTF-8, or exclude
it.

**Fix:** raise `max_file_size` in `.JCCS/jccs.ini`, or exclude the file when it is generated. For a parse error,
check that the reported line compiles, then run the check on that file alone to see what remains:

```bash
jccs check odd.c
```

## No fix journal

```text
jccs: error: No fix journal in '/home/user/project/.JCCS/fix-journal'.
hint: Journals are written by check --fix (unless --no-backup).
```

**Cause:** `jccs check --rollback` found nothing to undo: no `--fix` run wrote files in this project, or they ran with
`--no-backup`. A wrong journal ID gives `No fix journal '<id>'` with the list of available IDs.

**Fix:** use an ID from the hint, or `latest`. Without a journal, restore the files with git:

```bash
git restore src/main.c
```

## Rollback keeps a file

```text
kept src/main.c (modified since the fix)
jccs: rollback of 20261203T143203Z-039414: 0 restored, 0 already original, 1 kept
```

**Cause:** the file changed after the fix, so **JCCS** does not overwrite it and exits with code `4`. See
[Safe fixes](concepts/safe-fixes.md#rollback).

**Fix:** compare the file with its original copy in the journal, then merge by hand:

```bash
diff .JCCS/fix-journal/20261203T143203Z-039414/originals/src/main.c src/main.c
```

## Interactive fix needs a terminal

```text
jccs: error: --interactive needs a terminal.
hint: Run it in a terminal, or use --fix without -i.
```

**Cause:** `jccs check --fix -i` asks a question before each fix, so standard input and standard output must both be
a terminal. A pipe, a redirection, an editor task or a CI job has none, and the run stops with exit code `2` before
the analysis.

**Fix:** run the command in a terminal, or apply every safe fix without questions and review them with **git**:

```bash
jccs check --fix
git diff
```

## Format did not settle after 10 passes

```text
formatted src/main.c
jccs: format: 1 file formatted, 1 unchanged
jccs: format: undo with jccs check --rollback 20261224T111236Z-bd0d5f
jccs: error: format did not settle after 10 passes; these files still change: src/main.c
hint: this is a bug of JCCS: report it with the files at https://github.com/Jarjarbin06/Jarbin-C-Coding-Style/issues
```

**Cause:** `jccs format` repeats the layout fixes until a pass changes nothing, at most 10 times. Two fixes that undo
each other never reach that point: this is a bug of **JCCS**, and the run exits with code `1`. The files are written
anyway, with a fix journal; `--check` and `--diff` write nothing and exit with code `1` too.

**Fix:** report the bug with the files named on the error line, then undo the format if the result is wrong:

```bash
jccs check --rollback latest
```

## Select has no layout fix

```text
jccs: error: --select: C-F4 has no layout fix.
hint: Select layout rules only (jccs format applies no other fix); run jccs check --fix for the others.
```

**Cause:** `jccs format --select` names a rule or a check that `jccs format` cannot fix: it has no safe fix, or its
safe fix changes more than the layout. The run stops with exit code `2` before writing anything.

**Fix:** select layout rules only, and fix the others with `jccs check --fix` or by hand (`C-F4` has no fix):

```bash
jccs format --select C-L3 C-L4
```

## Since-last shows every finding

```text
jccs: note: no previous run: every finding is new
```

**Cause:** `jccs check --since-last` found no snapshot of a full run of the project: first run, `--forget`, the
history turned off, only partial or `--ci` runs so far, or no global directory. Since 3.0.0, the snapshots of
**JCCS** 2.x (`~/.JCCS-global/projects/`) are not read either: the first run after the update has no reference.

**Fix:** run one full check, then use `--since-last`:

```bash
jccs check
jccs check --since-last
```

## Baseline file cannot be read

```text
jccs: error: baseline file 'missing.json' does not exist.
hint: Write it with: jccs check --baseline-write <path>
```

**Cause:** the file of [`--baseline`](reference/cli/check.md#--baseline) or of `baseline` in `[jccs]` is missing. The
path of the flag is relative to the working directory, the path of the key to the project root. The same exit code
`3` comes for a file that is not valid JSON, or that a newer **JCCS** wrote:

```text
jccs: error: baseline file 'bad.json' is not valid JSON: Expecting property name enclosed in double quotes (line 1).
hint: Write it with: jccs check --baseline-write <path>
jccs: error: baseline file 'new.json' has schema_version 9; this JCCS reads 1.
hint: Update JCCS, or write the file again.
```

**Fix:** write the file again from the current findings, or run once without it:

```bash
jccs check --baseline-write .JCCS/baseline.json
jccs check --no-baseline
```

## Known findings show again

**Cause:** a baseline matches a finding by its fingerprint: the rule, the path and the text of its line. A finding
whose line was edited, or whose file was renamed, is new for the baseline, even when only the words around it changed.

**Fix:** fix the finding, or accept it again by writing the baseline again. Review the diff of the file before you
commit it:

```bash
jccs check --baseline-write .JCCS/baseline.json
git diff .JCCS/baseline.json
```

## Escape codes in CI logs

```text
Result: ^[[38;2;200;0;0mFAILED^[[39m (3 finding(s) >= minor exceeded max_errors 0)
```

**Cause:** colours are on because the CI sets `FORCE_COLOR` or runs the job in a terminal, and the log viewer does
not render them.

**Fix:** use `--ci`, which turns colours off, or `--no-color`. Setting `NO_COLOR` in the environment has the same
effect and wins over `FORCE_COLOR`:

```bash
jccs check --ci
```

## Zsh completion error

```text
(eval):1: no matches found: *:globbed-files
```

**Cause:** the **Zsh** completion script was generated by a version up to `2.1.0`. It changes the options that file
name completion needs, so <kbd>Tab</kbd> after `jccs check` fails.

**Fix:** generate the script again (see [Shell completion](guides/shell-completion.md)):

```bash
jccs --completion zsh > ~/.zfunc/_jccs && rm -f ~/.zcompdump*
```

A shell that already completed `jccs` keeps the old script in memory: the error stays there until you reload it.
Open a new terminal, or run `exec zsh` in each terminal already open. Reinstalling **JCCS** (`make install`,
`pipx`) does not change the script.

`jccs doctor` reports the old script as an `error` on `shell.completion.zsh`, and `jccs doctor --fix` writes the new
one over it when the file is writable (see [Doctor](guides/doctor.md#shell-checks)).

## Unknown code for explain

```text
jccs: error: Unknown rule or code 'C-F44'.
hint: Did you mean 'C-F4' or 'C-O4' or 'C-L4'?
```

**Cause:** `jccs explain` found no rule, check or internal code with that name, and stops with exit code `2`. A
category name gives `'functions' is a category, not a rule.`, and an unknown check of a known rule gives
`Rule 'C-L3' has no check 'comas'.` with the closest checks in the hint.

**Fix:** take a code from the hint, or list every code with its title:

```bash
jccs explain --list
```

Custom rules are found only inside their project: run the command from the project, or name it with `-r <dir>`.

## Explain shows built-in values

```text
jccs: warning: Invalid value 'loud' for 'fail_on' in [jccs]: must be one of: info, minor, major, fatal; showing built-in values.
```

**Cause:** `.JCCS/jccs.ini` or a custom rule file is invalid. `jccs explain` still answers, with the values of the
built-in rules, and exits with `0`. The status line ends with `(built-in values)`.

**Fix:** correct the key named in the warning. `jccs check` stops on the same problem and gives its line (see
[Error in jccs.ini](#error-in-jccsini)):

```bash
jccs check
```

## Project is already set up

```text
jccs: error: /home/user/project is already set up (.JCCS/jccs.ini was edited).
hint: Use --force to replace it (a backup is kept).
```

**Cause:** `jccs init --preset <name>` would replace a `.JCCS/jccs.ini` that was edited since **JCCS** generated it.
A file that `jccs check` generated and nobody edited is replaced without this error.

**Fix:** keep your file and drop `--preset` (`jccs init` still installs the hook, the completion and the `.gitignore`
lines), or replace it after a backup to `.JCCS/jccs.ini.bak`:

```bash
jccs init --preset epitech --force
```

## Unknown preset

```text
jccs: error: Unknown preset 'epitec'.
hint: Did you mean 'epitech'?
```

**Cause:** `--preset` names no built-in preset and no file of your global `presets/` folder. The preset is looked up
first, so this error comes before `already set up` on an edited project. A value with a `/` or ending in `.ini` is
read as a path instead, and a missing file gives `No preset file at './nope.ini'.` When no name is close, the hint
reads `List the presets with: jccs init --list-presets`.

**Fix:** list the presets that exist, then use one of the names:

```bash
jccs init --list-presets
```

## Invalid preset

```text
jccs: error: /home/user/presets/team.ini:6: Invalid value 'huge' for 'fail_on' in [jccs]: must be one of: info, minor, major, fatal.
```

**Cause:** the preset breaks the [preset format](reference/preset-format.md): a bad `[preset]` section, a broken
`extends` chain, or content that `.JCCS/jccs.ini` would refuse (unknown key, wrong value, unknown rule). The command
stops with exit code `3` before it writes anything.

**Fix:** correct the line or key named in the message. `jccs init --list-presets` shows each invalid preset of your
global folder with its error.

## Preset from JCCS 2.x

```text
jccs: error: /home/user/.JCCS-global/presets/school.ini:4: preset schema 1 is from JCCS 2.x; JCCS 3.0.0 and later need preset schema 2.
hint: Rule IDs are qualified since 3.0.0. See the migration guide: https://github.com/Jarjarbin06/Jarbin-C-Coding-Style/blob/main/docs/guides/migrating-to-3.md
```

**Cause:** the `[preset]` section says `schema = 1`: the preset was written for **JCCS** 2.x, whose rule IDs changed
in 3.0.0. `jccs init` stops with exit code `3` before it writes anything, and `jccs init --list-presets` lists the
preset under **Invalid**.

**Fix:** set `schema = 2` in `[preset]` and replace its 2.x rule IDs, as for `.JCCS/jccs.ini` (see
[Migrate to JCCS 3](guides/migrating-to-3.md#update-custom-rules-and-presets)). Then check that it loads:

```bash
jccs init --list-presets
```

The built-in presets `strict` and `relaxed` were removed in 3.0.0: `jccs init --preset strict` gives
[Unknown preset](#unknown-preset).

## Hook not written by jccs

```text
jccs: error: /home/user/project/.git/hooks/pre-commit is a pre-commit hook that jccs did not write.
hint: Use --hooks pre-commit to run JCCS from the pre-commit framework, or --force to replace it (a backup is kept).
```

**Cause:** `jccs init --hooks git` found a git hook without the `# jccs-hook:` marker: yours, or one of another tool.
It never replaces it on its own. A completion file that **JCCS** did not generate stops
`jccs init --install-completion` the same way: `... exists and was not generated by jccs.`

**Fix:** move your checks into **pre-commit** with `--hooks pre-commit`, or replace the file after a backup to
`pre-commit.bak`:

```bash
jccs init --hooks git --force
```

## Cannot edit the pre-commit file

```text
jccs: error: Cannot edit .pre-commit-config.yaml: its repos list is in flow style ([...]).
hint: Add this entry under repos: by hand:
hint:   - repo: https://github.com/Jarjarbin06/Jarbin-C-Coding-Style
hint:     rev: v3.10.0
hint:     hooks:
hint:       - id: jccs-check
hint:         args: [--cache, .JCCS/cache]
```

**Cause:** `jccs init --hooks pre-commit` edits `.pre-commit-config.yaml` line by line and refuses the layouts it
cannot edit safely: no top-level `repos:` key, a flow-style list, tab indentation, YAML anchors or aliases, several
documents. `--force` does not change this.

**Fix:** paste the block of the hint under `repos:` yourself, then run:

```bash
pre-commit install
```

## The git hook blocks every commit

Every `git commit` stops with the findings of `jccs check`, also on files that you did not mean
**JCCS** to check.

**Cause:** the git hook of `jccs init` runs `jccs check` on the staged files of every language that the configuration
checks. When the configuration does not fit the code of the repository, every commit fails. `jccs doctor` names the
languages the hook checks, with their file counts, on `project.hook_languages`:

```text
  ok       hook_languages        the hook checks c (40 files), python (512 files)
```

It warns only when a checked language has no tracked file, or tracked files of an installed language are not
checked; it cannot tell that the rules of a language do not fit your code.

**Fix:** set the languages the hook checks in `.JCCS/jccs.ini`, then check again; skip the hook once with
`git commit --no-verify`:

```ini
[jccs]
languages = c
```

```bash
jccs doctor --offline --only project
```

## Format not available with watch

```text
jccs: error: Invalid value 'sarif' for <format> of '-f': must be text or json with watch (write other formats with --report FORMAT:PATH)
hint: Expected one of: text, json.
```

**Cause:** `jccs watch` prints its runs as text or as JSON lines only. `-f junit`, `-f sarif` and `-f github` stop
with exit code `2`.

**Fix:** keep the screen in text, and write the other format to a file that is rewritten after each run:

```bash
jccs watch --report sarif:jccs.sarif
```

## Notify-on needs notify

```text
jccs: error: --notify-on needs --notify.
hint: Add --notify, or set notify = true in [watch].
```

**Cause:** `--notify-on` chooses when notifications are sent, but notifications are off: no `--notify` flag and no
`notify = true` in the `[watch]` section of the project or global configuration.

**Fix:**

```bash
jccs watch --notify --notify-on new
```

## Watch notifications are disabled

```text
jccs: warning: --notify: no D-Bus session bus; notifications disabled
```

**Cause:** `jccs watch --notify` found no desktop session: `DBUS_SESSION_BUS_ADDRESS` is not set and
`$XDG_RUNTIME_DIR/bus` does not exist (SSH, container, CI). With `neither notify-send nor gdbus found` as the reason,
neither program is on your `PATH`. `jccs watch` goes on without notifications.

**Fix:** run `jccs watch --notify` from a terminal of your desktop session, and install `notify-send` (package
`libnotify-bin` on **Debian** and **Ubuntu**, `libnotify` on **Fedora** and **Arch**). Check that this shows a
notification:

```bash
notify-send test
```

## jccs ui needs a terminal

```text
jccs: error: jccs ui needs a terminal: stdin or stdout is not a TTY.
hint: run jccs ui in a terminal; use jccs check in scripts and pipes.
```

**Cause:** [`jccs ui`](guides/ui.md) draws a full-screen application, so both its input and its output must be a
terminal. A pipe, a redirection, a CI job or an editor task is not. The command stops with exit code `2`.

**Fix:** run `jccs ui` in a terminal, and `jccs check` in scripts and pipes:

```bash
jccs check --summary-only
```

## TERM cannot draw the UI

```text
jccs: error: jccs ui needs a terminal with cursor control: TERM=dumb.
hint: set TERM (for example TERM=xterm-256color), or use jccs check.
```

**Cause:** the terminal type `dumb`, or no `TERM` at all (`TERM=(unset)` in the message), cannot move the cursor. Some
editor consoles set it. The command stops with exit code `2`.

**Fix:** run it from a full terminal, or set the type for one run:

```bash
TERM=xterm-256color jccs ui
```

## Textual is not installed

```text
jccs: error: jccs ui needs the optional package textual, which /home/user/tools/Jarbin-C-Coding-Style/.venv/bin/python cannot import.
hint: uv sync --extra ui (in /home/user/tools/Jarbin-C-Coding-Style)
```

**Cause:** **Textual**, the optional `[ui]` extra, is not installed for the **Python** the error names. The hint gives
the command for your installation: `uv sync --extra ui` in a checkout, `pipx inject jarbin-c-coding-style
textual==8.2.8` for **pipx**. The command stops
with exit code `4`. When **Textual** is installed but fails to load, the error reads
`jccs: error: cannot load textual: <error>.` and the hint `reinstall it: <command>`.

**Fix:** run the command of the hint, for example:

```bash
pipx inject jarbin-c-coding-style textual==8.2.8
```

When the error names another **Python** than the one you installed **Textual** for, another `jccs` comes first on
`PATH`, such as a `pip install --user` copy next to a **pipx** install. Its installer is unknown, and the hint says so:

```text
jccs: error: jccs ui needs the optional package textual, which /usr/bin/python3 cannot import.
hint: the installer of this JCCS is unknown. If you installed textual with pipx or uv, another jccs is first on PATH: run jccs doctor. Otherwise install it for this Python: /usr/bin/python3 -m pip install textual==8.2.8
```

Remove the other copy and reinstall the one you keep, then check that one `jccs` is left:

```bash
pip uninstall --user jarbin-c-coding-style
```

```bash
pipx reinstall jarbin-c-coding-style
```

```bash
jccs doctor --offline
```

`install.launchers` and `install.pipx` are `ok` once a single `jccs` is on `PATH`. See [Doctor](guides/doctor.md).

Another version of **Textual** than `8.2.8` only prints `jccs: warning: Textual <version> is installed: jccs ui is
tested with 8.2.8. Display problems can come from it; run <command>.` and the UI starts. See
[Install the terminal UI](getting-started/installation.md#install-the-terminal-ui).

## Screen needs a project

```text
jccs: error: --screen findings needs a project.
hint: Run it inside a project, or give its directory: jccs ui <project> --screen findings.
```

**Cause:** no folder above the current one has `.JCCS/` or is a git work tree, and only the **Projects** tab works
without a project. The command stops with exit code `2`.

**Fix:** give the project directory:

```bash
jccs ui ~/projects/my-project --screen findings
```

## Unknown theme

```text
jccs: error: Unknown theme 'nope'.
hint: Expected one of: jccs-dark, jccs-light, jccs-high-contrast, jccs-ansi, textual-dark, textual-light, nord, gruvbox, catppuccin-mocha, dracula, tokyo-night, monokai, flexoki, catppuccin-latte, catppuccin-frappe, catppuccin-macchiato, solarized-light, solarized-dark, rose-pine, rose-pine-moon, rose-pine-dawn, atom-one-dark, atom-one-light, ansi-dark, ansi-light.
```

**Cause:** `--theme` names a theme that does not exist. The command stops with exit code `2`. An unknown `theme` in
the `[ui]` section does not stop the UI: it shows `[ui] theme ignored: unknown theme '<name>'. The default is used.`

**Fix:** pick a name of the hint:

```bash
jccs ui --theme jccs-light
```

## Terminal too small

```text
Terminal too small: 70x20, need 80x24. Resize the terminal; nothing is lost.
```

**Cause:** `jccs ui` needs at least 80 columns and 24 lines. It hides the tabs until the terminal is large enough; the
jobs keep running.

**Fix:** enlarge the window, or make the font smaller. The tabs come back as soon as the size fits.

## Mouse does nothing in tmux

**Cause:** inside **tmux**, the mouse events of `jccs ui` need the mouse mode of **tmux**. The keys work without it.

**Fix:** add this line to `~/.tmux.conf`, then reload it with `tmux source-file ~/.tmux.conf`:

```text
set -g mouse on
```

To keep the selection of your terminal instead, start the UI with `jccs ui --no-mouse`, or set `mouse = false` in the
[`[ui]` section](reference/configuration-file.md#ui).

## UI checks run on one core

```text
Checks run on one core: the check workers could not start (PermissionError: [Errno 1] Operation not permitted).
```

**Cause:** at start, `jccs ui` starts a server for the worker processes of its checks. A sandbox or a security policy
that forbids local sockets or new processes keeps it from starting. The UI then checks every file in its own process:
the results are the same, only slower on a large project.

**Fix:** run `jccs ui` outside the sandbox, or allow it to create local sockets. The warning stays in the
notifications drawer until the UI quits.

## Copy does not reach the clipboard

**Cause:** `jccs ui` copies with the clipboard tool of your session (`wl-copy` on Wayland, `xclip` or `xsel` on X11,
`clip.exe` under WSL, `termux-clipboard-set`, or the tmux buffer), then with the OSC 52 escape sequence. When none of
these tools is installed and the terminal disables OSC 52, the text never reaches the clipboard, but the UI cannot
tell and still shows `Copied`.

**Fix:** install the tool of your session (for example `wl-clipboard` on Wayland, `xclip` on X11), or allow programs
to write the clipboard in the settings of your terminal. Until then, select the text with the mouse after
`jccs ui --no-mouse`, or save it to a file: the export dialog, the console (<kbd>Ctrl</kbd>+<kbd>S</kbd>) and the diff
views write files.

## Global configuration ignored

```text
Global configuration ignored: Invalid value 'loud' for 'bell' in [ui]: must be 'true' or 'false'. (/home/user/.JCCS-global/config.ini). Defaults are used; fix the file, then press Ctrl+R.
```

**Cause:** a value of `~/.JCCS-global/config.ini` is invalid, here in the `[ui]` section. `jccs ui` shows this notice
at start and uses the defaults for every section; `jccs check` prints `jccs: warning: global config ignored: <reason>`.
An invalid `max_memory` is the exception: a check that takes its budget from the global file then stops with exit
code `3` (since 3.9.2). See [Invalid max_memory](#invalid-max_memory).

**Fix:** correct the value, for example `bell = true`, then press <kbd>Ctrl</kbd>+<kbd>R</kbd> in the UI. The keys are
in [Configuration file](reference/configuration-file.md#ui).

## History not recorded

```text
jccs: warning: history not recorded: Cannot write the history store '/home/user/.JCCS-global/history-3.sqlite': attempt to write a readonly database.
```

**Cause:** the history store, or one of the `-wal` and `-shm` files SQLite keeps next to it, is read-only. SQLite
creates those two files with the mode of the store, so a store that was read-only once can keep read-only ones after
it is writable again. The check result does not change; the run is not recorded.

**Fix:** let `jccs doctor --fix` make the three files writable, when they are yours:

```text
  warning  history               ~/.JCCS-global/history-3.sqlite (history-3.sqlite, history-3.sqlite-wal, history-3.sqlite-shm): read-only, runs are not recorded
           fix: made writable by jccs doctor --fix (chmod u+w)
```

```bash
jccs doctor --fix --only global
```

Before 3.6.0, `--fix` made only the store writable. See [History](guides/history.md).

## No global directory for the history

```text
jccs: warning: history not recorded: neither JCCS_GLOBAL_DIR nor HOME is set, so JCCS has no global directory for the history
```

**Cause:** the history lives in the global folder, `$JCCS_GLOBAL_DIR` or else `$HOME/.JCCS-global`, and neither
variable is set, as in some containers and CI runners. The check result does not change; the run is not recorded.
Since 3.9.1, `jccs history` then stops with exit code `4`:

```text
jccs: error: No history: neither JCCS_GLOBAL_DIR nor HOME is set, so JCCS has no global directory for the history.
hint: Set JCCS_GLOBAL_DIR to an absolute path.
```

**Fix:** set `JCCS_GLOBAL_DIR` to an absolute path, or `HOME`:

```bash
export JCCS_GLOBAL_DIR="$PWD/.jccs-global"
```

## Corrupt history store

```text
jccs: error: Cannot read the history store '/home/user/.JCCS-global/history-3.sqlite': file is not a database.
hint: Move '/home/user/.JCCS-global/history-3.sqlite' aside, or run jccs doctor --fix.
```

**Cause:** the history store is damaged or is not an SQLite database. `jccs history` stops with exit code `4`;
`jccs check` warns `history not recorded: ...` with the same advice and keeps its result.

**Fix:** let `jccs doctor --fix` move the store aside (it asks first), or rename it yourself. The next run creates a
new, empty store:

```bash
jccs doctor --fix --only global
```

## Update notice stays after an update

```text
jccs 3.9.1 is available (you have 3.8.0): run jccs update
```

**Cause:** the notice file `~/.local/state/jccs/update-notice` is removed by `jccs update` and by the next daily
check. After an update made another way (`pipx upgrade`, `git pull`, a new archive), it can stay for up to one day.
A terminal opened before the update also keeps the line on its screen.

**Fix:** let `jccs doctor` move the stale file aside, then open a new terminal:

```bash
jccs doctor --fix --only install
```

`install.update_notice` reads `stale update notice: no newer release is known`, and `--fix` renames the file
`update-notice.corrupt-<time>`. Deleting the file yourself works too. See
[Get told about new releases](guides/updating.md#get-told-about-new-releases).

## Update notice printed twice

**Cause:** **JCCS** writes one block per start-up file, and writing it again changes nothing. A new terminal prints
the line twice when it runs two blocks: one start-up file sources another (`~/.zshrc` sourcing `~/.bashrc`), or a copy
of the block was pasted into another file, such as `~/.bash_profile` or `~/.profile`.

**Fix:** list the blocks, then keep one per shell:

```bash
grep -n ">>> jccs update notice" ~/.bashrc ~/.bash_profile ~/.profile ~/.zshrc ~/.zprofile ~/.config/fish/config.fish
```

Each block starts with `# >>> jccs update notice >>>`. Remove the copies that **JCCS** did not write, as described in
[Remove the update notice by hand](#remove-the-update-notice-by-hand), or stop sourcing one start-up file from the
other.

## Update notice block without end marker

```text
  warning  update_notice         /home/user/.zshrc: update notice block without its end marker
           fix: remove the lines from '# >>> jccs update notice >>>' in /home/user/.zshrc, then run jccs init --install-update-notice
```

**Cause:** the line `# <<< jccs update notice <<<` was deleted or changed. **JCCS** never edits a block it cannot
delimit: `jccs init` prints `update notice left as is (no end marker) in <file>`, and `jccs doctor --fix` does not
repair it.

**Fix:** open the file, delete the line `# >>> jccs update notice >>>` and the lines of the block after it, then write
the block again:

```bash
jccs init --install-update-notice
```

## Remove the update notice by hand

**Cause:** you want the block out of a start-up file without `jccs`, for example after removing **JCCS**.

**Fix:** delete the lines from `# >>> jccs update notice >>>` to `# <<< jccs update notice <<<`, both included. With
**GNU sed**, for each start-up file, after a copy:

```bash
cp ~/.bashrc ~/.bashrc.bak
sed -i '/^# >>> jccs update notice >>>$/,/^# <<< jccs update notice <<<$/d' ~/.bashrc
```

While `jccs` still runs, `jccs init --remove-update-notice` does the same for every start-up file and keeps a backup
of each. Then set `[update] notice = output` or `off` in `~/.JCCS-global/config.ini`, else `jccs doctor` reports a
missing block when `notice = shell`.

## Addon is not installed

```text
jccs: error: The addon 'python' (enabled in [addons] enable) is not installed (installed addons: cpp, typescript).
hint: Install it with: uv pip install --python /home/user/tools/Jarbin-C-Coding-Style/.venv/bin/python jccs-python
```

**Cause:** `[addons] enable` of `.JCCS/jccs.ini` lists an addon that is not installed in the environment of `jccs`.
`jccs check` and `jccs rule` stop with exit code `4`. The `hint:` line is the install command of your install method.
When the message says `required by the addon <name>`, an enabled addon needs it.

**Fix:** run the command of the hint, then check that the addon is `enabled`:

```bash
jccs addons
```

To check the project without its addons for now, run `jccs check --no-addons`. See
[Use addons](guides/addons.md#install-an-addon).

From the [portable archive](getting-started/installation.md#install-from-the-archive), the hint says that the archive
holds no addon:

```text
jccs: error: The addon 'python' (enabled in [addons] enable) is not installed (installed addons: none).
hint: Install it with: pipx install 'jarbin-c-coding-style[ui]' && pipx inject jarbin-c-coding-style jccs-python (the archive holds no addon)
```

Addons need a **pipx** (or checkout) install of **JCCS**: install it as the hint says, or run `jccs check --no-addons`
with the archive.

## Addon version out of range

```text
jccs: error: The addon 'python' 1.4.0 is installed, but 'python>=2.0' is enabled in [addons] enable.
hint: Install a matching version with: uv pip install --python /home/user/tools/Jarbin-C-Coding-Style/.venv/bin/python jccs-python=='<version>' (or change the constraint).
```

**Cause:** the installed version of the addon does not match the constraint of `[addons] enable`. The run stops with
exit code `4`. `jccs addons` shows the addon as `missing`, with the installed and the required versions.

**Fix:** install a version that matches, replacing `<version>` in the hint, or change the constraint in
`.JCCS/jccs.ini`:

```ini
[addons]
enable = python>=1.0
```

## Addon requirement refused

```text
jccs: error: /home/user/project/.JCCS/jccs.ini:70: [addons] enable: 'Python' is not an addon requirement.
hint: Write an addon name, optionally with PEP 440 constraints: python, cpp>=1.0,<2.
```

**Cause:** an entry of `[addons] enable` is not an addon name followed by an optional constraint: the name has an
upper-case letter or a character other than lower-case letters, digits and `-` (`my_addon`), or a constraint follows
a comma without a name (`enable = python, <2` gives `'python,<2'`). A constraint with several parts on one entry,
such as `python>=1.0,<2`, is accepted. Every command that reads the file stops with exit code `3`.

**Fix:** write the name as `jccs addons` lists it, followed by its constraint:

```ini
[addons]
enable = python>=1.0,<2
```

## Addon section of a disabled addon

```text
jccs: error: /home/user/project/.JCCS/jccs.ini:72: Unknown section [addon:python]: the addon 'python' is not enabled.
hint: Enable it in [addons] enable = python, or remove the section.
```

**Cause:** `.JCCS/jccs.ini` has an `[addon:<name>]` section, but `<name>` is not in `[addons] enable`. The run stops
with exit code `3`.

**Fix:** add the addon to `[addons] enable`, or remove the section. `jccs addons --show <name>` lists the keys the
addon accepts.

## Unknown language

```text
jccs: error: /home/user/project/.JCCS/jccs.ini:46: Unknown language 'python' in [jccs] languages.
hint: Languages: c, make. An addon language needs its addon in [addons] enable.
```

**Cause:** `[jccs] languages`, a `[rulesets]` key or a `[files]` value names a language that neither **JCCS** nor an
enabled addon provides. The run stops with exit code `3`.

**Fix:** enable the addon that provides the language, or remove the language. `jccs addons --show <name>` prints the
languages of an addon:

```bash
jccs addons --show python
```

## No language to check

```text
jccs: error: no language to check: python needs an addon (addons are disabled: --no-addons).
hint: Run without --no-addons, or add a vanilla language (c, make) to [jccs] languages.
```

**Cause:** `[jccs] languages` lists only languages of addons, and addons are turned off for this run: by
`--no-addons`, `JCCS_DISABLE_ADDONS` or `[addons] disable` of `~/.JCCS-global/config.ini`. The run stops with exit
code `4` and records nothing.

The hint follows the cause: `Unset JCCS_DISABLE_ADDONS, ...` for the variable, `Remove the addon from [addons]
disable of the global config, ...` for the global configuration file.

**Fix:** follow the hint, or add `c` or `make` to `[jccs] languages`:

```ini
[jccs]
languages = c, make, python
```

## Addon written for another API

```text
jccs: error: jccs-broken 0.1.0 targets API 2; this JCCS provides API 1.
hint: Update JCCS.
```

**Cause:** the addon was written for another version of the addon interface of **JCCS**. An enabled addon in this
state stops the run with exit code `3`; `jccs addons` lists it as `invalid`.

**Fix:** follow the hint: update **JCCS**, or install a version of the addon written for your **JCCS**. Then check
every installed addon:

```bash
jccs addons --check
```

`jccs update` warns before it installs a version that would leave an addon in this state (since 3.0.0):

```text
jccs: warning: the addon jccs-python 1.0.0 will be invalid: JCCS 4.0.0 provides jccs_api 2 and this JCCS jccs_api 1.0; it stays unused until a version for that API is installed
```

The update still runs. Install a version of the addon for the new API, or go back with `jccs update --rollback`. See
[Keep your addons](guides/updating.md#keep-your-addons).

## Invalid addon manifest

```text
jccs: error: jccs-sample 0.1.0: the manifest is named 'demo' but its entry point is 'sample'.
hint: The entry point name, the manifest name and the distribution suffix (jccs-<name>) must be the same.
```

**Cause:** the manifest of an enabled addon is refused when it loads: a field has a wrong value, or the names of the
distribution, the entry point and the manifest differ. Every command that loads the addon stops with exit code `3`;
`jccs addons` lists the addon as `invalid`. A refused field gives a message with `invalid manifest:`, such as:

```text
jccs: error: jccs-sample 0.1.0: invalid manifest: Invalid addon 'my_sample': the name must be lower-case letters and digits, words joined by '-'.
```

**Fix:** as a user, report it to the addon and run without it for now (`jccs check --no-addons`). As the author, fix
the field the message names, then check the addon:

```bash
jccs addons --check sample
```

Every field and its rules: [Manifest](addons/manifest.md#validation-messages).

## Broken addon reference

```text
jccs: error: jccs-sample 0.1.0: languages.sample.frontend: The reference 'jccs_sample.frontend:SampleFrontEnd' names a missing attribute 'SampleFrontEnd'.
```

**Cause:** a lazy reference of the manifest, here the frontend of the language `sample`, names a module that cannot
be imported or an attribute that does not exist. `jccs addons` only imports the manifest, so it still lists the
addon as `available` (or `enabled`), not `invalid`; the commands that need the reference stop with exit code `3`.

**Fix:** as the author, correct the `ref("module:attribute")` of the field the message names (here
`languages.sample.frontend`), then load every reference:

```bash
jccs addons --check sample
```

```text
Checking addons (jccs.addons entry points):
  sample  0.1.0  ok
1 addon checked: 1 ok, 0 broken.
```

## Rule of an addon refused

```text
jccs: error: /home/user/jccs-sample/jccs_sample/rulesets/sample/style/keyword_case.ini:18: Unknown primitive 'sample:keyword_cases'.
hint: Did you mean 'sample:keyword_case'?
```

**Cause:** a rule file shipped by an enabled addon breaks the [rule file format](reference/rule-file-format.md#load-time-checks):
here its check names a primitive the addon does not provide. The rules of every enabled addon load with the project,
so `jccs check` stops with exit code `3`, and `jccs addons --check` reports the addon as `error`.

**Fix:** as a user, report it to the addon and run without it for now (`jccs check --no-addons`). As the author, fix
the line the message names, then run the examples of the rules:

```bash
jccs addons --test sample
```

## Addon test fails

```text
FAIL addons/sample/rules/sample/style/keyword_case/bad_1
    missing main.smp:3:1:case; unexpected main.smp:2:1:case
```

**Cause:** `jccs addons --test` ran a check the addon ships, and it failed: here a bad example of a rule expects a
finding on line 3, and the rule reports it on line 2. Tests under `addons/<name>/selftest/` are self-test cases of the
addon. The run exits with `84`.

**Fix:** as a user, report the output to the addon, at the `issues` address of `jccs addons --show <name>`. As the
author, fix the rule, its example or the code under test, then run the failing test alone:

```bash
jccs addons --test --filter addons/sample/rules/sample/style/keyword_case/bad_1
```

See [Test an addon](addons/testing.md#ship-self-test-cases).

## A frontend raised on a file

```text
broken.smp:1:1: fatal [jccs/analysis-error] the sample frontend (addon sample 0.1.0) raised on this file, so its checks were skipped: RuntimeError: cannot tokenize this file; report it at https://github.com/Jarjarbin06/Jarbin-C-Coding-Style/issues
```

```text
Result: ERROR (1 file(s) could not be analysed)
```

**Cause:** the frontend of the file's language, provided by the addon the message names, crashed while analysing the
file. It is a bug of the addon, not of the checked code. No rule checked that file; the other files were checked, and
`jccs check` exits with `1`, even with `--exit-zero`. The results of the run are not cached.

**Fix:** report the message to the addon, at the address it gives, with the output of `jccs info --build` and the
smallest file that reproduces it. Until a fixed version is installed, exclude the file, or check the project without
the addon:

```bash
jccs check --no-addons
```

`jccs explain jccs/analysis-error` prints this advice. See [When a frontend raises](addons/frontend.md#when-a-frontend-raises).

## A worker process crashed

```text
src/f1.c:1:1: fatal [jccs/internal-error] check 'jccs:pool' crashed: concurrent.futures.process.BrokenProcessPool: A process in the process pool was terminated abruptly while the future was running or pending.
```

```text
Result: ERROR (1 check(s) crashed)
```

**Cause:** a worker process of `--parallel` stopped while it checked files: killed by the system (often for lack of
memory), or crashed by a native library. The files it was checking get no result; the finding names the first one,
and `data.files` of the JSON report lists them all. `jccs check` exits with `1`, even with `--exit-zero`.

**Fix:** check the project in one process, which uses less memory and shows the real error if there is one:

```bash
jccs check -p 1
```

If the crash comes back with `-p 1`, report it with the output of `jccs info --build`. On a machine with little
memory, a smaller worker count, such as `-p 2`, also helps. See
[Run on several cores](guides/caching.md#run-on-several-cores).

## Addon setting refused

```text
jccs: error: /home/user/project/.JCCS/jccs.ini:7: target_version (2.7) is older than Python 3.7.
hint: Set target_version to 3.7 to 3.12, or fix requires-python.
```

**Cause:** the addon checks its `[addon:<name>]` values when the configuration loads, and refused the value of the key
at that line. The message and the hint come from the addon. A file the frontend reads, such as `pyproject.toml`, may be
refused the same way, with its own path and line
(`pyproject.toml:2: Invalid requires-python specifier '>=banana'.`). The run stops with exit code `3` before any file
is analysed.

**Fix:** change the value as the hint says. `jccs addons --show <name>` lists the keys of the addon and their
defaults, and `jccs explain <addon>:<code>` explains an error code of the addon.

## Unreadable project file

```text
jccs: error: pyproject.toml: Unreadable project file: it is not valid UTF-8.
hint: The frontend of an enabled addon reads this file (project_files of its language): make it a small UTF-8 text file.
```

**Cause:** the language of an enabled addon reads this file of the project root to resolve a setting, and **JCCS**
cannot give it its text: the file is not valid UTF-8, is larger than 256 KiB, is not a regular file, or cannot be read.
The run stops with exit code `3`.

**Fix:** save the file as UTF-8 text, or check its permissions. When the project does not use the language, leave it
out of `[jccs] languages`: **JCCS** reads the files of the checked languages only.

## See also

- [FAQ](faq.md): short answers about compatibility, licence and the official checker
- [Exit codes](reference/exit-codes.md): every exit code of every command
- [Installation](getting-started/installation.md): install **JCCS** from the checkout
- [Configuration file](reference/configuration-file.md): every key of `.JCCS/jccs.ini`
- [Caching](guides/caching.md): what the result cache reuses and how to turn it off
- [Set up a project](guides/init.md): what `jccs init` writes and when it refuses
- [History](guides/history.md): history warnings and how to turn the history off
- [Cleaning](guides/cleaning.md): `--clean`, `--clean-all` and `--restore` messages
- [Use the terminal UI](guides/ui.md): how `jccs ui` starts, its keys and its limits
- [Use addons](guides/addons.md): install, enable and turn off addons
