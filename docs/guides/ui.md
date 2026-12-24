# Use the terminal UI

[Documentation](../README.md) › Guides › Terminal UI

Run every `jccs` command from one full-screen terminal application, with the keyboard or the mouse, with `jccs ui`
(since 2.2.0). Use it to browse findings, review fixes, edit rules and the configuration, and follow a project live.

## Contents

- [Before you start](#before-you-start)
- [Start the UI](#start-the-ui)
- [The screen](#the-screen)
- [The tabs](#the-tabs)
- [Keys](#keys)
- [Run a check](#run-a-check)
- [Rulesets](#rulesets)
- [The Rules tab](#the-rules-tab)
- [Addons](#addons)
- [Configurations from JCCS 2.x](#configurations-from-jccs-2x)
- [Suppressed findings](#suppressed-findings)
- [Known findings of a baseline](#known-findings-of-a-baseline)
- [Fix files](#fix-files)
- [Live mode](#live-mode)
- [The command console](#the-command-console)
- [Jobs](#jobs)
- [Writes and confirmations](#writes-and-confirmations)
- [Update notice](#update-notice)
- [Themes and symbols](#themes-and-symbols)
- [Settings](#settings)
- [Limits](#limits)
- [Exit codes](#exit-codes)
- [See also](#see-also)

## Before you start

- **The `[ui]` extra:** `jccs ui` needs the **Textual** package, which the default installation does not include.
  Install it with **pipx**, or from a checkout, as [Installation](../getting-started/installation.md#install-the-terminal-ui)
  explains:

  ```bash
  pipx inject jarbin-c-coding-style textual==8.2.8
  ```

- **A terminal:** both standard input and standard output must be a terminal, with `TERM` set to a type that moves
  the cursor (not `dumb`). The screen needs at least 80 columns and 24 lines.
- **Scripts and pipes:** use `jccs check` there. `jccs ui` refuses to start without a terminal.

## Start the UI

From any folder of a project:

```bash
jccs ui
```

**JCCS** finds the project as `jccs check` does: the nearest parent folder with `.JCCS/` or a git work tree. Give a
directory to open another project:

```bash
jccs ui ../other-project
```

- **With a project:** the UI opens the project on its last tab (else **Overview**) and starts a check.
- **Without a project:** the UI opens the last project you used, else the **Projects** tab.
- **A folder without `.JCCS/`:** **Overview** shows `Not set up: <root> has no .JCCS directory.` and no check runs.
  Its **Set up with a preset** and **Check with the defaults** buttons, `i` in **Projects**, or **Project** >
  **Init** set it up or check it anyway.
- **An invalid configuration:** the UI still starts, on **Project** > **Configuration**, with the loader message.
  **Overview**, **Findings** and **Fixes** stay disabled until the file is valid.
- **A configuration from JCCS 2.x:** see [Configurations from JCCS 2.x](#configurations-from-jccs-2x).

The flags choose the first tab, start live mode, set the theme, turn the mouse off, choose a ruleset, turn the
addons off or honour no inline directive:

```bash
jccs ui --screen findings
jccs ui --watch
jccs ui --theme jccs-light
jccs ui --no-mouse
jccs ui --ruleset linux
jccs ui --no-addons
jccs ui --no-suppressions
```

`--screen history` opens **Insights** > **History**. Every other tab than `projects` needs a project.
`--ruleset` (since 3.0.0) is described in [Rulesets](#rulesets), `--no-addons` (since 3.0.0) in [Addons](#addons),
`--no-suppressions` (since 3.5.0) in [Suppressed findings](#suppressed-findings). Since 3.9.2,
`jccs ui --max-memory <size>` gives every check of the session a memory budget, as `jccs check --max-memory` does;
see [Limit the memory of a check](configuration.md#limit-the-memory-of-a-check).
Every flag is in the [`jccs ui` reference](../reference/cli/ui.md).

## The screen

From top to bottom:

```text
 jccs 3.10.0 │ /tmp/demo │ run #1 │ 09:36:12 │ 0.45 s │ ✘ FAILED 6 │ Epitech TA: rejected │ 2 unread             [?]
 0 Projects  1 Overview  2 Findings  3 Rules  4 Insights  5 Fixes  6 Live  7 Project  8 System•
```

| Part              | Shows                                                                                            |
|-------------------|--------------------------------------------------------------------------------------------------|
| Header            | Version, project, run number, time and duration, verdict, limits, live mark, `addons off`, check progress, jobs, unread notices |
| Tab bar           | The nine tabs, numbered `0` to `8`; short labels below 120 columns                               |
| Sub-tab bar       | The sub-tabs of the current tab, when it has some                                                |
| Tab content       | Tables, forms and views of the tab                                                               |
| Notification line | The last notice                                                                                  |
| Footer            | The main keys of the focused screen                                                              |

- **Verdict:** `PASSED <n>`, `FAILED <n>` or `ERROR` after its symbol (`✘ FAILED 6`), `not checked` before the
  first run, with `(stale)` when the files or the run settings changed since the run. `<n>` is the number of findings
  that count toward failure.
- **Update mark:** since 3.8.0, `⬆` (`^` with ASCII symbols) follows the version while a newer release of **JCCS**
  is known, as in `jccs 3.9.1 ⬆`. See [Update notice](#update-notice).
- **Check progress:** while a check runs, the header shows its step and the files done, as `Checking 80/150 files
  (53%)` (steps `Reading`, `Parsing`, `Checking`).
- **Clicks:** a click on the verdict opens **Overview**, on the live mark toggles live mode, on the check progress or
  the jobs opens the jobs panel, on the project opens **Projects**, on `addons off` opens **Project** > **Addons**.
- **Narrow terminals:** the header drops the jobs, the live mark, the duration, the time, the run number,
  `addons off` and the check progress, in that order, when the line is too long.
- **Notices:** every message also goes to the notifications drawer (<kbd>N</kbd>). Opening it marks them read.

Below 80 columns or 24 lines, the UI shows `Terminal too small: <width>x<height>, need 80x24. Resize the terminal;
nothing is lost.` until you resize the terminal.

## The tabs

| Key | Tab      | Sub-tabs                                              | You use it to                                                       |
|----:|----------|-------------------------------------------------------|---------------------------------------------------------------------|
| `0` | Projects | -                                                     | Open, create, set up and forget projects                            |
| `1` | Overview | -                                                     | See the verdict, score, limits, severity tiles, trend, top rules    |
| `2` | Findings | -                                                     | Filter, group and sort the findings, open a file, export a report   |
| `3` | Rules    | Catalogue, Detail, Editor, Custom, Explain            | Turn rules on and off, change their settings, write custom rules    |
| `4` | Insights | History, Stats, Score                                 | Follow the recorded runs, the statistics, the score and the badge   |
| `5` | Fixes    | Session, Journals                                     | Accept or skip each fix, apply them, roll back a fix run            |
| `6` | Live     | -                                                     | Check again after every change, with a hook, notifications, exports |
| `7` | Project  | Configuration, Init, Presets, Maintenance, Paths, Addons | Edit `jccs.ini` and `config.ini`, set up, clean, see the addons  |
| `8` | System   | Doctor, Update, Self-test, Info, Shell, Logs          | Check and repair the installation, update, read the logs            |

Tabs `1` to `6` are disabled without a project. Each tab is the screen of one or more commands:

- **Projects:** the projects of the [history](history.md) and the projects you opened recently. `a` opens a
  directory, `n` creates a project, `i` sets up the selected one, `d` forgets its history (or removes it from the
  recent list), `M` shows the missing projects only, and `D` forgets every project after you type `all`.
- **Overview:** the tiles `fatal`, `major`, `minor`, `info`, `review`, `hidden`, `new` and `fixed` open
  **Findings** filtered on them. `f` fixes every safe fix, `X` exports the report.
- **Findings:** the table of `jccs check`, with the line `<n> of <m> shown  <h> hidden below <level>  <k> filtered`,
  for example `15 of 15 shown  0 hidden below info  0 filtered`.
  <kbd>Enter</kbd> opens the File screen: the source with a gutter, the diagnostics of the file, the fix preview, and
  `o` to open your `$VISUAL` or `$EDITOR` at the line.
- **Rules:** the settings of `jccs rule`, kept as pending changes until <kbd>Ctrl</kbd>+<kbd>S</kbd> saves them
  after a diff. The Catalogue groups the rules by package, ruleset and category (see
  [The Rules tab](#the-rules-tab)). The Custom sub-tab edits rule files and validates them as you type.
- **Insights:** the data of `jccs history`, `jccs stats` and `jccs score`. `!` records a full check. **Stats** has a
  **Rulesets** section, shown by default only when the results come from more than one ruleset, and a **Languages**
  section, shown by default only for a run with addons whose results cover more than one language.
- **Project:** the configuration editor has a structured view and a raw view (`t`), checks the file with the same
  loader as `jccs check`, and saves after a diff. `f` switches to the global `config.ini`. The context line shows the
  schema of the file (`config .JCCS/jccs.ini (schema 5)`), and the structured view lists the `[rulesets]` and
  `[addons]` sections. Below the current schema, the `[jccs]` section offers `U upgrade to schema <n>`. In the global
  file, `[addons] disable` applies to every project on this machine. **Presets** lists the addon presets after
  the others, qualified (`python:pep8`, source `addon`) and read-only.
- **System:** the UI runs `jccs doctor --offline` once per session; a sub-tab that needs attention is marked.

The Explain viewer (<kbd>E</kbd>, or `e` on a row) shows the same text as [`jccs explain`](explaining.md), and can
disable the rule for the project, a file or a glob. The **Rules** > **Explain** sub-tab groups the codes by
`<set>/<category>` (`epitech/functions`); custom rules have `project:` IDs.

## Keys

Press <kbd>?</kbd> or <kbd>F1</kbd> on any screen for its keys, the list keys and the global keys. The help is
built from the key map, so it always matches. These keys work on every screen:

| Key                                                         | Does                                                   |
|-------------------------------------------------------------|--------------------------------------------------------|
| <kbd>0</kbd> to <kbd>8</kbd>                                | Go to a tab                                            |
| <kbd>[</kbd>, <kbd>]</kbd>                                  | Previous and next sub-tab                              |
| <kbd>Ctrl</kbd>+<kbd>Tab</kbd>, <kbd>Ctrl</kbd>+<kbd>Shift</kbd>+<kbd>Tab</kbd> | Next and previous tab              |
| <kbd>r</kbd>, <kbd>F5</kbd>                                 | Run the check                                          |
| <kbd>R</kbd>                                                | Run panel: the options of the next runs                |
| <kbd>w</kbd>                                                | Toggle live mode                                       |
| <kbd>:</kbd>                                                | Command console                                        |
| <kbd>J</kbd>                                                | Jobs panel                                             |
| <kbd>N</kbd>                                                | Notifications                                          |
| <kbd>E</kbd>                                                | Explain the selected code, or ask for one              |
| <kbd>Ctrl</kbd>+<kbd>P</kbd>                                | Command palette: tabs, actions, themes, recent lines   |
| <kbd>?</kbd>, <kbd>F1</kbd>                                 | Help                                                   |
| <kbd>q</kbd>, <kbd>Esc</kbd>                                | Back: close the overlay, leave the view, or quit       |
| <kbd>Ctrl</kbd>+<kbd>Q</kbd>                                | Quit                                                   |
| <kbd>Ctrl</kbd>+<kbd>C</kbd>                                | Copy the selected text, or quit without a selection    |
| <kbd>Ctrl</kbd>+<kbd>Z</kbd>                                | Suspend to the shell; `fg` comes back                  |
| <kbd>Ctrl</kbd>+<kbd>L</kbd>                                | Redraw                                                 |
| <kbd>Ctrl</kbd>+<kbd>R</kbd>                                | Reload the project and the global configuration        |

Every table and list takes the same keys:

| Key                                                        | Does                          |
|------------------------------------------------------------|-------------------------------|
| <kbd>j</kbd>, <kbd>k</kbd> or the arrows                   | Move down and up              |
| <kbd>g</kbd>, <kbd>G</kbd> or <kbd>Home</kbd>, <kbd>End</kbd> | First and last row         |
| <kbd>Ctrl</kbd>+<kbd>D</kbd>, <kbd>Ctrl</kbd>+<kbd>U</kbd> | Half a page down and up       |
| <kbd>Enter</kbd>                                           | Open the row                  |
| <kbd>/</kbd>                                               | Search                        |
| <kbd>s</kbd>, <kbd>S</kbd>                                 | Sort, reverse the sort        |
| <kbd>m</kbd>, <kbd>Ctrl</kbd>+<kbd>A</kbd>                 | Mark the row, mark every row  |
| <kbd>y</kbd>, <kbd>Y</kbd>                                 | Copy the value, copy the row  |
| <kbd>.</kbd>, <kbd>Shift</kbd>+<kbd>F10</kbd>              | Menu of the row               |
| <kbd>x</kbd>                                               | Clear the filters             |

In **Findings**, `F`, `M`, `W`, `i` and `v` show or hide the `fatal`, `major`, `minor` and `info` findings and the
review items, `u` the suppressed findings, and `K` the known findings of a baseline. `<` and `>` lower and raise the
minimum severity, `b` cycles the grouping, `f` fixes the selection.

With the mouse, click a tab, a button, a row or a header part. Drag over text to select it, then press
<kbd>Ctrl</kbd>+<kbd>C</kbd> to copy it. `--no-mouse` leaves the mouse to the terminal, for its own selection.

## Run a check

<kbd>r</kbd> runs `jccs check` on the project with the current run settings. A new check replaces the result of the
previous one, and every tab follows the new result. The header shows the progress of the running check.
Large checks use every core, like `jccs check`: the UI starts its worker processes once, when it opens, and a project
with few files is checked in one process ([UI checks run on one core](../troubleshooting.md#ui-checks-run-on-one-core)).
A check estimated to last 10 seconds or more shows a warning notification with the estimate when it starts, the one
`jccs check` prints ([Check may take a while](../troubleshooting.md#check-may-take-a-while)).

<kbd>R</kbd> opens the Run panel, a drawer with the options of `jccs check` in sections: Scope, Files, Rules,
Overrides, Outcome, Display and Advanced. It shows the equivalent command line, and its keys are:

| Key                          | Does                                                      |
|------------------------------|-----------------------------------------------------------|
| <kbd>F5</kbd>                | Run with these settings                                   |
| <kbd>F2</kbd>                | Presets: `Configuration`, `Staged files`, yours           |
| <kbd>Ctrl</kbd>+<kbd>S</kbd> | Save the settings as a preset                             |
| <kbd>F8</kbd>, <kbd>F9</kbd> | Reset the focused field, reset every field                |
| <kbd>Ctrl</kbd>+<kbd>W</kbd> | Write the chosen fields to the project configuration      |
| <kbd>y</kbd>                 | Copy the command line                                     |
| <kbd>R</kbd>                 | Close the panel                                           |

- **Display fields** (minimum severity, since last, group by, top) change the shown result at once, without a run.
- **Analysis fields** (scope, files, rules, outcome) mark the result `(stale)` until the next run.
- **Parallel workers** (Advanced section): `auto` by default, or a number of worker processes (`1` runs in one
  process), as `--parallel` of `jccs check`. `0` or a word other than `auto` is refused in the field. The worker count
  never changes the result, so a change does not mark it `(stale)`.
- **Saved per project:** the UI keeps the run settings and presets of each project for the next session.
- **Rule IDs:** the command line names rules by qualified ID, as `-R jccs:epitech/functions/*` and
  `-S jccs:epitech/functions/number_of_lines max_lines 30`. A saved setting with a 2.x rule ID is dropped when the
  project opens, and **Overview** says so: `Dropped: rule functions/number_of_lines uses a 2.x rule ID.`

> [!NOTE]
> A check of the UI is not recorded in the [history](history.md): it runs with `--no-history`. Tick **Record in
> history** in the Advanced section for the next runs, or press `!` in **Insights** to record a full check.

## Rulesets

Each language has rulesets: C has `epitech` (the default), `linux` and `gnu`. A check uses one set per language, as
[Select rules](selecting-rules.md) explains. The UI chooses it in this order:

1. The **Ruleset** field of the Run panel, for the next runs.
2. `jccs ui --ruleset <[language=]set>`, for every check of the session: the Run panel, live mode, exports and
   **Insights**. The flag can be repeated; an unknown set stops the UI at start with exit code `2`.
3. The `[rulesets]` section of `.JCCS/jccs.ini`, else the default set of the language.

The output of an unknown set looks like this:

```text
jccs: error: --ruleset: Unknown ruleset 'bsd'.
hint: Known rulesets: epitech, gnu, linux, make.
```

In the Run panel, the Rules section has a **Ruleset** field for each language with several sets. The source of the
current set is shown next to it (`ui --ruleset: linux`, `config: gnu` or `default: epitech`), with a **reset** button.
Choosing another set:

- adds `--ruleset c=<set>` to the command line and marks the result `(stale)`;
- changes the rules that **Only these rules** offers: groups such as `jccs:epitech/functions/*` and qualified IDs;
- shows `c=<set>` in the summary of the collapsed section when the set is not the default.

The **Rules** tab follows the same choice: the chosen set is `selected`, the others are `not selected`.

To change the set of the project, put the cursor on a package or a ruleset of the **Catalogue** and press `L` (or
choose **Ruleset of** in the menu of the node). Choose the language when the package has several, then the set. The
UI checks the file with the loader of `jccs check`, shows the diff of `.JCCS/jccs.ini`, and writes it on **Save**:

```diff
 [rulesets]
-c =
+c = linux
```

The default set of the language writes an empty value. The action is refused while the **Rules** tab has unsaved
changes: save or revert them first. A set given with `jccs ui --ruleset` still wins for the session.

## The Rules tab

The **Catalogue** tree has three levels: package, ruleset, category. The `jccs` package holds the built-in sets, the
selected one first and open, the others closed. In a 140-column terminal it looks like this:

```text
▾ [-] jccs  package (126)  15 hits
├ ▾ [x] epitech  Epitech C Coding Style  C- (42)  selected  15 hits
│ ├ ▾ [x] files_organization  C-O (4)  5 hits
│ │ ├ ▸ [x] C-O1    Contents of the r… major  auto stable     builtin         1
...
```

- **Custom rules:** the `project` package holds them, by category, without a ruleset level. A custom rule may reuse the
  name of a rule of a set.
- **New custom rule (`n`):** besides the category and the name, a **Language** field chooses the files the rule
  checks: **Not set (C)** or `make`, as `jccs rule --create --language` does (since 3.0.0). The preview of the file
  follows the choice.
- **Rules of another set:** they show `not selected`, and the state filter has that value. <kbd>Space</kbd> on such a
  rule adds `enabled = true` for that rule alone to the pending changes, as `jccs rule --enable <id>` does.
- **Rule details:** they show the ruleset (`Ruleset  jccs:epitech`) and the rule file under `sources/rules/sets/`.
- **Duplicate (`D`):** a confirmation names the copy, `project:<category>/<name>`, its code `PRJ-<code>`, and the old
  code kept as an alias. There is no name to choose. When the copy already exists, a notice says so.
- **Import:** a rule file that keeps a built-in code (`C-...`) is refused: custom codes start with `PRJ-`.
- **Equivalent commands:** each action shows its command with the qualified ID, for example
  `jccs rule --disable jccs:epitech/functions/number_of_lines`. The same holds for `--enable`, `--set`, `--reset`,
  `--delete`, `--export`, `--duplicate` and `--show`.

## Addons

[Addons](addons.md) add languages and rules (since 3.0.0). The UI reads them as the command line does, and never
installs or removes one: install them in the terminal. Enabling one, its settings, and turning one off on this
machine are changes of the configuration, shown as a diff before they are written.

**Project** > **Addons** shows `jccs addons --list`: one row per installed or enabled addon, with its version, source
(`installed` or `path`), API, state for the project and summary. The state is `enabled`, `required`, `available`,
`missing`, `invalid` or `disabled`:

```text
 Name        Version  Source     API  State      Summary
 cpp         1.2.2    installed  1.2  available  C++ Core Guidelines and Google C++
 python      1.4.0    installed  1.2  available  PEP 8, Google and PEP 257 style che
 typescript  1.1.1    installed  1.2  available  Google TypeScript Style Guide and T
```

| Key | Does                                                                                |
|-----|-------------------------------------------------------------------------------------|
| `c` | Check the selected addon with `jccs addons --check <name>` (full load)              |
| `C` | Check every addon with `jccs addons --check`                                        |
| `y` | Copy the `jccs addons --list --json` document                                       |
| `I` | Copy the install command of the selected addon                                      |
| `t` | Test the selected addon with `jccs addons --test <name>`                            |
| `T` | Test every addon with `jccs addons --test`                                          |
| `F` | Rerun the failed tests of the last test run                                         |
| `X` | Export the report of the last test run as text, json or junit                       |
| `e` | Enable the selected addon in the project: adds it to `[addons] enable`              |
| `d` | Disable the selected addon in the project                                           |
| `o` | Settings of the selected addon: the `[addon:<name>]` form                           |
| `D` | Disable the selected addon on this machine, or enable it again                      |

The buttons above the table (**Check**, **Check all**, **Copy JSON**, **Enable**, **Disable**, **Settings**,
**Machine disable**) and of the test bar (**Test**, **All**, **Rerun failed**, **Export**) do the same; a button that
cannot act now is dimmed, with the reason as its tooltip.

- **Details:** the right pane shows `jccs addons --show <name>` for the selected addon, then the output of the last
  check. A broken addon shows its error, and the check ends with exit code `3`.
- **Tests:** `t` and `T` run the checks that the addons ship, in a child process, as **System** > **Self-test**
  runs `jccs test`. The test tree lists `jccs addons --test --list`, grouped by addon; selecting a group or a test
  sets the **Filter**. The **Filter**, **Seed** and **Timeout** fields of the test bar become `--filter`, `--seed` and
  `--timeout`. While the tests run, a progress bar and the counters follow them. The results table lists the
  failures first, and the line above it gives the counts and the exit code: `84` when a test fails. `F` (**Rerun
  failed**) runs each failed test again with `jccs addons --test --filter <id>`, and marks its row `rerun`; more than
  20 failures ask to rerun their groups instead.
- **Update:** the confirmation of **System** > **Update** (update, pin and roll back) lists the installed addons that
  the target version would make invalid, with the warnings of `jccs update`:

  ```text
  Addons that would become invalid with 2.4.0:
  - the addon jccs-sample 0.1.0 will be invalid: JCCS 2.4.0 has no addon support (addons need JCCS 3.0.0 or newer); it stays unused until JCCS is updated again
  ```

- **Missing addon:** an addon that the project enables but that is not installed gives a banner, with the command
  to install it:

  ```text
  Addon ghost is enabled in .JCCS/jccs.ini but not installed. Install it: uv pip install --python <python> jccs-ghost, or remove it from [addons] enable.
  ```

  `<python>` is the Python interpreter of **JCCS**.

- **Invalid addon:** its row reads `invalid: <reason>`, for example an addon written for another API. It cannot be
  enabled.
- **Enable and Disable:** `e` adds the addon to `[addons] enable` of `.JCCS/jccs.ini`. `d` removes it with
  everything that only exists with it: its `[addon:<name>]` section, its languages in `[jccs] languages`,
  `[rulesets]` and `[files]`, and its rules in `[rules]`, `[override:<glob>]` and `[rule:<id>]`. Each change is
  checked with the loader of `jccs check`, then shown as a diff; **Save** writes the file, **Cancel** keeps the
  change unsaved in **Project** > **Configuration** (<kbd>Ctrl</kbd>+<kbd>S</kbd> saves it, `u` reverts it).
- **Settings:** `o` opens a form with one field per setting of the addon (from `jccs addons --show <name>`): its
  type, default and description. A value of the wrong type disables **Save**; an empty field means the default. The
  diff then shows the `[addon:<name>]` section:

  ```diff
  +[addon:sample]
  +max_statements = 12
  ```

- **Machine disable:** `D` adds the addon to `[addons] disable` of the global `config.ini`: no project loads it on
  this machine, and its row reads `disabled`. `D` again removes it.
- **Crash of an addon check:** for the `jccs/internal-error` rows of **Findings**, **Overview** names the addon and
  where to report the bug:

  ```text
  1 internal error in addon sample 0.1.0: a check crashed on main.smp. Report them to the addon author at https://github.com/Jarjarbin06/Jarbin-C-Coding-Style/issues.
  ```

- **Rules:** the **Rules** tab lists the rules of the enabled addons in their own package, after `jccs` and
  `project`, with the origin `addon:<name>`, as `jccs rule --list` does. Their files are read-only.
- **Languages:** after a check of a project with addons, the Rules section of the Run panel names the checked
  languages (`Languages: c, fake`) and the skipped ones. **Findings** gains a **Language** list in its filter bar
  (`lang: all`, then each language of the report) and an optional **Language** column. A project without addons
  shows neither.
- **Completion:** **System** > **Shell** previews and installs the completion script with the installed addons, as
  `jccs --completion` does: their names, languages, presets, rulesets, rule codes, IDs and categories.

`jccs ui --no-addons` (or `JCCS_DISABLE_ADDONS=1`) runs every job of the session without addons. The header shows
`addons off`, every row of **Project** > **Addons** is `disabled` with a banner, `c`, `C`, `t` and `T` are refused,
and the addon rules are absent from **Rules**. `e`, `d` and `D` still edit the configuration; `o` needs the addons.

When the project only checks addon languages and the addons are off, the check is refused with exit code `4`.
**Overview** and **Findings** show the message of `jccs check`:

```text
Check refused: No language to check: typescript needs an addon (addons are disabled: JCCS_DISABLE_ADDONS). Unset JCCS_DISABLE_ADDONS, or add a vanilla language (c, make) to [jccs] languages. Project > Addons (7) shows why.
```

## Configurations from JCCS 2.x

A `jccs.ini` of schema 1 or 2, or one that names a 2.x rule ID such as `functions/number_of_lines`, is refused as by
`jccs check`. The UI opens **Project** > **Configuration** in the raw view, with this banner and the loader message:

```text
Configuration from JCCS 2.x: rule IDs changed in 3.0.0. See the migration guide.
```

The **Open the migration guide** button opens [Migrate to JCCS 3](migrating-to-3.md), and a notice repeats the
banner. The UI never rewrites the file: edit it, then save.

## Suppressed findings

Since 3.5.0, the findings that [inline directives](suppressing-findings.md) suppress stay out of **Findings**, as
they stay out of `jccs check` without `--show-suppressed`. When the last check has some, the filter bar shows the
toggle `suppressed <n>`:

- **`u` or a click on the toggle:** lists them too, dimmed and struck through. They never count.
- **Detail pane:** the reason reads `suppressed: never counted, never fixed`, and one more line names the directive,
  for example `directive: jccs next line, line 8: name of the specification`.
- **Fixes:** a suppressed row cannot be marked, and `f` never fixes it: remove its directive to work on it.
- **New since the last run:** the banner adds `<n> suppressed` for the findings of the reference run that a
  directive now suppresses; they are never counted as fixed.

`jccs ui --no-suppressions` honours no directive in any check of the session, and the Run panel shows
`--no-suppressions` in its command line. Those checks are not recorded in the history.

## Known findings of a baseline

Since 3.9.0, the [baseline](adopting.md) and the changed lines of `jccs check` have their place in `jccs ui`:

- **Run panel, Advanced section:** `Baseline` takes a baseline file for the run (`--baseline`; empty follows
  `[jccs] baseline`), `No baseline` ignores the project baseline (`--no-baseline`), and `Changed lines` keeps only the
  findings of the lines changed since a ref (`--changed-lines`), with `Pick` for the refs and `:staged`. `Changed
  lines` cannot be used with the `Changed since` or list scopes, and a baseline file not with `Since last`.
- **Findings:** when the baseline hid findings, the filter bar shows `known <n>`; `K` or a click lists them too,
  dimmed, with `known` in the `New` column. The detail pane reads `known: the baseline <file> hides it, never
  counted`. A known finding can still be fixed.
- **Overview:** the `KNOWN` tile counts them, next to `NEW`, when the run has a baseline; a click opens them in
  **Findings**.
- **Project > Maintenance:** `Baseline (B)` writes the baseline (`check --baseline-write`) to `[jccs] baseline`, or
  to a file it asks for, after a confirmation that says what the file will hold.

## Fix files

**Fixes** > **Session** lists every safe fix of the last result, file by file, as `jccs check --fix -i` does:

| Key                                    | Does                                              |
|----------------------------------------|---------------------------------------------------|
| <kbd>y</kbd>, <kbd>Space</kbd>         | Accept the fix                                    |
| <kbd>n</kbd>                           | Skip the fix                                      |
| <kbd>a</kbd>, <kbd>A</kbd>             | Accept the rest of the file, every pending fix    |
| <kbd>z</kbd>, <kbd>Z</kbd>             | Skip the rest of the file, every pending fix      |
| <kbd>d</kbd>, <kbd>D</kbd>             | Diff of the accepted fixes, of every safe fix     |
| <kbd>Ctrl</kbd>+<kbd>S</kbd>           | Apply the accepted fixes                          |

Since 3.7.0, the **Include unsafe fixes** check box (**Unsafe** in a narrow terminal) lists the unsafe fixes too (the
fixes of `--unsafe-fixes`, which may change more than whitespace), marked `unsafe`. Each one starts skipped:
<kbd>a</kbd> and <kbd>A</kbd> never accept it, <kbd>y</kbd> on the fix does. The box is off at each start and when
another project opens; the equivalent command line of the session then holds `--unsafe-fixes`. The `f` key of
**Overview** and <kbd>D</kbd> stay safe.

Applying asks `Write <n> fixes to <m> files? A journal is kept (jccs check --rollback).`, then reports
`<n> fixes written to <m> files (journal <id>)` and runs a check. **Fixes** > **Journals** lists the fix journals:
`u` rolls one back, as `jccs check --rollback` does, and keeps a file edited since the fix.

The `f` key of **Overview** writes every safe fix after the same question, with a **Review first** button that
opens the session instead. In **Findings**, `f` fixes the selected or marked rows. See [Fixing](fixing.md) for what a
safe fix changes.

Since 3.10.0, **Project** > **Maintenance** has a **Layout** row with a `Format (f)` button, the
[`jccs format`](formatting.md) of the project. `f` computes the layout fixes first, as `jccs format --diff` does, and
shows their diff in a preview titled `Format <n> files?`. `Format` writes the files with a fix journal, then the report
is checked again. A formatted project gets the toast `nothing to format` instead. The flags of `jccs format`
(`--select`, `--check`, `--stdin`...) are for the [command console](#the-command-console).

## Live mode

<kbd>w</kbd> starts or stops live mode, as [`jccs watch`](watch.md) does: the UI checks the project again after
every change of a source file or of the configuration. `--watch` starts it with the UI.

The **Live** tab holds the session: **Start**, **Pause** (`p`), **Run now** (<kbd>r</kbd>), the interval (`0.1` to
`10` seconds) and the debounce (`0` to `5` seconds), desktop notifications, a hook command, JSON lines
(`.JCCS/live.jsonl` by default) and report files, and the log of the runs. <kbd>Ctrl</kbd>+<kbd>W</kbd> writes the
session values that differ from the `[watch]` section to the project configuration, after a preview.

- **No record, no fix:** live runs never record the history and never fix a file.
- **Hook:** the command runs with `/bin/sh -c` in the project after each run. The UI asks
  `Run this command after each live run?` in each session and whenever the text changes, and never stores it.

## The command console

<kbd>:</kbd> opens the console. Type any `jccs` command line, with or without `jccs` in front, and press
<kbd>Enter</kbd>:

```text
check --summary-only
```

- **Output:** the console shows the output with its colours and the exit code. A `check` of the open project also
  updates the tabs.
- **Questions:** a command that asks a question, such as `jccs check --fix -i`, reads the answer from the same field.
- **Keys:** <kbd>Tab</kbd> completes, <kbd>Up</kbd> and <kbd>Down</kbd> walk the history of the last 200 lines,
  <kbd>Ctrl</kbd>+<kbd>C</kbd> cancels the running command, <kbd>Ctrl</kbd>+<kbd>D</kbd> ends its input,
  <kbd>Ctrl</kbd>+<kbd>S</kbd> saves the output to a file, <kbd>Ctrl</kbd>+<kbd>F</kbd> searches it.
- **Refused:** `jccs ui` inside the console prints `jccs ui cannot run inside jccs ui.`

`jccs test` and `jccs update` (except `--check` and `--notes`) run in a separate **Python** process; every other
command runs inside the UI.

## Jobs

Each action of the UI is a job: a check, a write, an export, a console command. <kbd>J</kbd> opens the jobs panel,
with the columns `#`, `State`, `Kind`, `Title`, `Started`, `Time` and `Result`, and the output of the selected job.
While a job runs, `Result` shows its progress, as `Checking [80/150] 53%`. Right after the start, it looks like this:

```text
    #  State   Kind    Title                   Started   Time       Result
 ✕  5  failed  doctor  Doctor --offline        09:39:09  1.0 s      exit 4
 ✕  4  done    check   Check                   09:39:09  0.45 s     exit 84
 ✕  3  done    read    Read the history trend  09:39:09  0.0052 s   exit 0
```

Since 3.6.0, each row starts with a stop button, `✕` (`x` with ASCII symbols). It is bright when a click stops the
job, and dim when the job has ended or cannot be stopped; one click is enough, with no confirmation. A click on a dim
button says why, for example `Job #6 has already ended.`

Stopping a job, with the button or <kbd>c</kbd>:

- **Queued job:** removed before it starts.
- **Check:** stops at the next file it would check, and keeps no report. Before 3.6.0, it went on to its end in the
  background.
- **Self-test, update:** the process receives <kbd>Ctrl</kbd>+<kbd>C</kbd>, then is terminated, then killed, 3 seconds
  apart.
- **Export, listing:** ends on its own; its result is dropped.
- **Write:** cannot be stopped once it has started.

Its keys:

| Key              | Does                         |
|------------------|------------------------------|
| <kbd>Enter</kbd> | Show the output of the job   |
| <kbd>c</kbd>     | Stop the job (as its `✕`)    |
| <kbd>t</kbd>     | Run the job again            |
| <kbd>y</kbd>     | Copy its command line        |
| <kbd>D</kbd>     | Clear the finished jobs      |

Jobs run side by side, with these rules:

- **Checks** read the files together. A new check of the project cancels the running one.
- **Writes** (fixes, `format` in place, rollbacks, configuration and rule files, `init`, clean and restore) run one
  at a time, never during a check. A write cannot be cancelled once it has started. `format --check`, `--diff` and
  `--stdin` write nothing and run like read-only jobs.
- **Read-only jobs** (listings, exports, doctor, self-test) run four at a time; the others wait in the queue.
- **An update** runs alone: every new job is refused with `Update in progress: wait for it to end.`

The header shows the number of running jobs. A failed job shows a notice; <kbd>J</kbd> shows its output.

## Writes and confirmations

Every action that writes a file shows what it changes first, then asks:

- **Configuration and rule files:** a diff of the whole file, then **Apply**. When the file changed on disk since the
  UI read it, choose **Reapply**, **Discard** or **Cancel**.
- **Destructive actions:** forgetting histories, deleting backups and similar actions name what they remove.
  <kbd>Enter</kbd> cancels them: click the confirm button, or move the focus to it first.
- **Typed confirmations:** forgetting every project and deleting every backup need the word `all`. Removing `.JCCS/`
  needs the name of the project folder.
- **Quit:** with unsaved changes, the UI asks `Discard <n> unsaved changes and quit?` (`Discard <n> accepted fixes and
  quit?` for a fix session). A running write or update ends first: the UI shows `Finishing a write...` and quits after.

After an update from **System** > **Update** or the console, the UI asks `Restart jccs ui?`. Until it restarts, every
new action is refused with `JCCS was updated: restart jccs ui before running anything else (System > Update).`, and
the header shows `restart needed`.

## Update notice

Since 3.8.0, the UI tells you when a newer release of **JCCS** is known, from the result of the last update check
(see [Get told about new releases](updating.md#get-told-about-new-releases)):

- **Header:** `⬆` (`^` with ASCII symbols) next to the version.
- **System tab:** an information banner above the sub-tabs, with the notice text and where to update:
  `jccs 3.9.1 is available (you have 3.8.0): run jccs update (Update sub-tab).`

The UI reads the result once, when it starts, and never starts a check itself: the `jccs ui` command starts the
daily check like any other command, without asking the question of the first run. The commands the UI runs for you
get `JCCS_NO_UPDATE_CHECK=1`, so they neither check nor print the notice line. After an update from **System** >
**Update**, the mark and the banner go away when the UI restarts.

## Themes and symbols

| Theme                | Use                                                |
|----------------------|----------------------------------------------------|
| `jccs-dark`          | Default                                            |
| `jccs-light`         | Light terminal background                          |
| `jccs-high-contrast` | Strong contrast                                    |
| `jccs-ansi`          | The 16 colours of your terminal palette            |

Every **Textual** theme name is accepted too: the error of an unknown name lists them, and the shell completion offers
every name after `jccs ui --theme` (see [Shell completion](shell-completion.md)). The theme comes from
`--theme`, else `theme` in the `[ui]` section, else `jccs-dark`. The command palette (<kbd>Ctrl</kbd>+<kbd>P</kbd>)
changes it for the session.

`--no-color`, `NO_COLOR` or `JCCS_NO_COLOR` turn the UI monochrome and stop the animations. On a terminal that is not
UTF-8, or with `TERM=linux`, the UI draws ASCII symbols.

## Settings

The `[ui]` section of the global configuration file `~/.JCCS-global/config.ini` holds your settings of `jccs ui`:

```ini
[ui]
theme = jccs-light
mouse = true
keys = run:f6, quit:ctrl+x
bell = true
symbols = auto
animations = false
```

- **`keys`:** `action:key` pairs, separated by commas, change the global keys. The action names are in the help
  screen (`run`, `run_panel`, `console`, `jobs`, `quit`...). A key of a screen, or a key already used, is refused.
- **Warnings:** an unknown theme or a refused key is a notice at start, and the default stays. An invalid value
  ignores the whole file: the UI starts with the defaults and says `Global configuration ignored: <reason>`.
- **Reload:** <kbd>Ctrl</kbd>+<kbd>R</kbd> reads the file again.

Every key is in [Configuration file](../reference/configuration-file.md#ui). The UI also keeps its own state in
`~/.JCCS-global/ui/`: the last project, the tab and run settings of each project, the recent projects
(`state.json`), and the console history (`console-history`). A broken `state.json` is ignored.

## Limits

- **Clipboard:** copies use the clipboard tool of your session (`wl-copy`, `xclip`, `xsel`, `clip.exe` under WSL,
  `termux-clipboard-set`, or the tmux buffer), then the OSC 52 escape sequence. Without any of them the UI cannot
  tell, and the notice says `Copied` anyway (see
  [Copy does not reach the clipboard](../troubleshooting.md#copy-does-not-reach-the-clipboard)). Large rule payloads
  (over 64 KiB) are saved to a file instead, and a report over 1 MB is not copied: export it to a file.
- **tmux:** inside **tmux**, the mouse needs `set -g mouse on` in your `~/.tmux.conf`. The keys work without it.
- **Run panel:** the panel has no Baseline field. Since 3.8.0, a run of the UI applies `baseline` of
  `.JCCS/jccs.ini`, but `--baseline`, `--baseline-write`, `--no-baseline` and `--changed-lines` are `jccs check` flags
  only. It has no Timeout field either: `--timeout` is a time budget for CI runs, and a run of the UI can be cancelled.
- **One project at a time:** opening another project closes the current one.
- **Crash:** the UI restores the terminal, prints `jccs: internal error: the traceback is in <file>`, and exits with
  exit code `1`. The file is `~/.JCCS-global/logs/ui-<time>.log`; **System** > **Logs** lists it.

## Exit codes

| Exit code | Meaning                                                                                                 |
|----------:|---------------------------------------------------------------------------------------------------------|
| `0`       | You quit the UI                                                                                         |
| `1`       | The UI crashed; the traceback is in the crash log                                                       |
| `2`       | No terminal, `TERM` unset or `dumb`, bad path, `--screen` without a project, unknown theme or ruleset   |
| `4`       | **Textual** is missing or cannot be imported, `--config` path without a file                            |

An invalid project configuration never stops the UI, so it never returns `3`. The messages are in
[Troubleshooting](../troubleshooting.md#jccs-ui-needs-a-terminal).

## See also

- [`jccs ui`](../reference/cli/ui.md): every flag of the command
- [Select rules](selecting-rules.md): rulesets and rule selectors on the command line
- [Use addons](addons.md): install, enable and turn off addons
- [Fixing](fixing.md): what a safe fix changes and how to undo it
- [Configuration file](../reference/configuration-file.md#ui): every key of the `[ui]` section
- [Troubleshooting](../troubleshooting.md#jccs-ui-needs-a-terminal): start-up messages and their fix
