# Show findings in your editor

[Documentation](../../README.md) › Integrations › Editors

Run **JCCS** from your editor and jump from each finding to its line. This page explains what every editor setup
relies on, then points to one step-by-step page per editor.

## Contents

- [Choose your editor](#choose-your-editor)
- [How the setups work](#how-the-setups-work)
- [The command to run](#the-command-to-run)
- [Paths and the project root](#paths-and-the-project-root)
- [Check an unsaved buffer](#check-an-unsaved-buffer)
- [Preview the safe fixes](#preview-the-safe-fixes)
- [Format a buffer](#format-a-buffer)
- [Richer integrations](#richer-integrations)
- [Troubleshooting](#troubleshooting)
- [See also](#see-also)

## Choose your editor

1. [VS Code](vscode.md): two tasks, a problem matcher and a key binding; findings in the **Problems** panel.
2. [Vim and Neovim](vim.md): a compiler file for `:make`; findings in the quickfix list.
3. [Emacs](emacs.md): an error regexp for `M-x compile`; findings in the `*compilation*` buffer.
4. [CLion](clion.md): an **External Tool** and a **File Watcher**; findings as links in the tool console.

## How the setups work

**JCCS** has no editor plugin. Every setup runs `jccs check --ci` and reads its text output. With `--ci`, or when the
output is not a terminal, `jccs check` writes one line per diagnostic:

```text
<path>:<line>:<column>: <severity> [<code>] <message>
```

- **`<path>`:** the file, relative to the project root.
- **`<line>`, `<column>`:** the position, both starting at `1`.
- **`<severity>`:** `info`, `minor`, `major` or `fatal`.
- **`<code>`:** the rule code, with the check after a colon when the rule has several (`C-L3:binary_operator`).
- **`<message>`:** the text. Review items end with `(to review)`.

In a scratch project with one badly spaced function, `jccs check --ci --no-log` prints:

```text
src/add.c:12:16: minor [C-L3:binary_operator] operator '+' must have one space on both sides
src/add.c:13:20: minor [C-L3:binary_operator] operator '*' must have one space on both sides
src/add.c:14:5: minor [C-L6:after_declarations] 0 blank line(s) after the declarations (expected 1)
src/add.c:14:18: minor [C-G7] trailing space(s)

Findings by rule:
  C-L3     2  Spaces
  C-G7     1  Trailing spaces
  C-L6     1  Blank lines

Files analysed: 3  |  Findings: 4 (0 fatal, 0 major, 4 minor, 0 info)  |  To review: 0  |  Hidden: 11 below minor
Result: FAILED (4 finding(s) >= minor exceeded max_errors 0)
```

Each editor matches the diagnostic lines with a pattern and ignores the summary below them.

## The command to run

Every editor page builds its command from these flags:

| Flag                  | Why                                                                 |
|-----------------------|---------------------------------------------------------------------|
| `--ci`                | One line per diagnostic, no colour, whatever the editor's output is |
| `--no-log`            | Keeps the editor runs out of `.JCCS/logs/`                          |
| `--min-severity info` | Also lists the review items and `info` findings (optional)          |
| `--cache .JCCS/cache` | Reuses the results of your terminal runs (optional, since 2.1.0)    |

- **Review items:** since 2.1.0, diagnostics below `minor`, most review items included, are hidden by default. Add
  `--min-severity info` to list them:

  ```text
  include/demo.h:1:1: info [C-O3:logical_entity] Does include/demo.h match a single logical entity, grouping only related functions? (to review)
  ```

- **Cache:** `--ci` turns the [result cache](../../guides/caching.md) off. Add `--cache .JCCS/cache` to reuse the
  cache of your terminal runs. The directory is relative to the working directory, so run the command from the
  project root.
- **Paths:** without a path, `jccs check` checks the whole project. Add one or more paths to check only those files.

## Paths and the project root

**JCCS** finds the project root by walking up from the working directory: the first directory that holds `.JCCS/` or
`.git`, never above the root of the git repository. The reported paths are always relative to that root, even when
you run `jccs` from a subfolder:

```bash
cd src
jccs check --ci --no-log add.c
```

```text
src/add.c:12:16: minor [C-L3:binary_operator] operator '+' must have one space on both sides
...
```

The editor opens `src/add.c` relative to its own working folder. Every editor page therefore runs `jccs` from the
project root: open the project root as the editor's folder or project.

> [!NOTE]
> Editor files in the repository are review items of rule `C-O1` (`Is '.vscode/tasks.json' necessary in the
> repository?`). To keep a file local, list it in `.git/info/exclude`: **JCCS** then skips it.

## Check an unsaved buffer

Pipe the buffer to `jccs check` with [`--stdin`](../../reference/cli/check.md#--stdin), and name the file it belongs
to with `--stdin-filename`:

```bash
jccs check --ci --no-log --stdin --stdin-filename src/add.c < buffer.c
```

`--stdin-filename` decides the file kind, the rules that apply and the reported path. The rest of the project is read
from disk, so rules that look across files stay right. With `--stdin`, the cache is read but never written. The
[Vim](vim.md#check-unsaved-changes) and [Emacs](emacs.md#check-unsaved-changes) pages use it.

## Preview the safe fixes

Add `--fix --diff` to get the safe fixes of the buffer as a unified diff:

```bash
jccs check --no-log --stdin --stdin-filename src/add.c --fix --diff < buffer.c
```

For a buffer with `a+b`, `sum*2` (rule `C-L3`) and no blank line after the declarations (rule `C-L6`), the output
looks like this:

```diff
--- a/src/add.c
+++ b/src/add.c
@@ -8,7 +8,8 @@
 #include "demo.h"
 int add(int a, int b)
 {
-    int sum = a+b;
-    int twice = sum*2;
+    int sum = a + b;
+    int twice = sum * 2;
+
     return twice;
 }
```

The diff goes to standard output and the summary line to standard error. **JCCS** never writes a buffer read from
standard input: `--fix` without `--diff` stops with exit code `2`.

## Format a buffer

Since 3.10.0, `jccs format --stdin` prints the buffer with the layout fixes applied, ready to replace the text of the
editor:

```bash
jccs format --stdin --stdin-filename src/main.c < buffer.c
```

Nothing is written. With `--check`, nothing is printed and the exit code is `84` when the buffer would change. See
[Format one buffer](../../guides/formatting.md#format-one-buffer).

## Richer integrations

For a tool that needs more than the line format, `jccs check --format json` gives every diagnostic with its rule,
severity, location, review flag and fix. `jccs info --schema` prints the JSON schema of that report.

```bash
jccs check --ci --no-log --format json --stdin --stdin-filename src/add.c < buffer.c
```

Each entry of `diagnostics` looks like this:

```text
{
  "rule": "jccs:epitech/layout_inside_a_function_scope/spaces",
  "check": "binary_operator",
  "code": "C-L3:binary_operator",
  "severity": "minor",
  "detection": "automatic",
  "review": false,
  "message": "operator '+' must have one space on both sides",
  "path": "src/add.c",
  "line": 11,
  "column": 16,
...
}
```

The [report formats reference](../../reference/report-formats.md) describes every field.

## Troubleshooting

### jccs is not found from the editor

```text
/bin/bash: line 1: jccs: command not found
```

**Cause:** an editor started from the desktop menu does not read your shell startup file, so its `PATH` can lack
`~/.local/bin`, where the `jccs` launcher is installed.

**Fix:** print the absolute path of `jccs` in a terminal, and use it in the editor instead of `jccs`:

```bash
command -v jccs
```

```text
/home/user/.local/bin/jccs
```

### The editor reports exit code 84

**Cause:** exit code `84` means that `jccs check` found diagnostics at or above the failure threshold. The
integration works: the findings are listed.

**Fix:** nothing to fix in the editor. Fix the findings, or read [Exit codes](../../reference/exit-codes.md) for the
other codes.

### No finding is listed

**Cause:** either the files have no finding, or the diagnostics are below `minor` and hidden. The summary line tells
which: `Findings: 0` means a clean run, `Hidden: <n> below minor` counts the hidden ones.

**Fix:** to list the review items and `info` findings too, add `--min-severity info` to the command:

```bash
jccs check --ci --no-log --min-severity info
```

### A finding does not open its file

**Cause:** the editor's working folder is not the project root. The reported path is relative to the root, so the
editor looks for `src/add.c` in the wrong folder.

**Fix:** open the project root as the editor's folder or project, or set the working directory of the command to it.
Each editor page shows where.

## See also

- [Report formats](../../reference/report-formats.md): the text and JSON formats in detail
- [Fixing](../../guides/fixing.md): what the safe fixes change
- [Findings and review items](../../concepts/findings-and-review-items.md): how review items differ from findings
- [`jccs check` reference](../../reference/cli/check.md): `--stdin`, `--stdin-filename` and the other flags
