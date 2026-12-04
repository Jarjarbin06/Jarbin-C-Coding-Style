# Show findings in your editor

[Documentation](../README.md) › Integrations › Editors

Run **JCCS** from **VS Code**, **Vim**, **Neovim**, **Emacs** or **CLion** and jump from each finding to its line.
**JCCS** has no editor plugin: every setup on this page reads the text output of `jccs check --ci`.

## Contents

- [The line format](#the-line-format)
- [Check an unsaved buffer](#check-an-unsaved-buffer)
- [VS Code](#vs-code)
- [Vim and Neovim](#vim-and-neovim)
- [Emacs](#emacs)
- [CLion](#clion)
- [Richer integrations](#richer-integrations)
- [See also](#see-also)

## The line format

With `--ci`, or when the output is not a terminal, `jccs check` writes one line per diagnostic:

```text
<path>:<line>:<column>: <severity> [<code>] <message>
```

For example:

```text
src/add.c:12:18: minor [C-G7] trailing space(s)
src/main.c:1:1: info [C-O3:logical_entity] Does src/main.c match a single logical entity, grouping only related functions? (to review)
```

`<severity>` is `info`, `minor`, `major` or `fatal`. Review items end with `(to review)`. Since 2.1.0, diagnostics
below `minor`, most review items included, are hidden by default: add `--min-severity info` to the editor command to
list them, as in the second line above. In a terminal without
`--ci`, the output is grouped by file instead, so always pass `--ci` from an editor. Add `--no-log` to keep the
editor runs out of `.JCCS/logs/`. `--ci` also turns the result cache off: since 2.1.0, add `--cache .JCCS/cache` to
reuse the results of your terminal runs. With `--stdin`, the cache is read but never written.

## Check an unsaved buffer

Pipe the buffer to `jccs check` with [`--stdin`](../reference/cli/check.md#--stdin), and name the file it belongs to
with `--stdin-filename`:

```bash
jccs check --ci --stdin --stdin-filename src/main.c < buffer.c
```

`--stdin-filename` decides the file kind, the rules that apply and the reported path. The rest of the project is read
from disk, so rules that look across files stay right.

To get the safe fixes of the buffer as a unified diff, add `--fix --diff`:

```bash
jccs check --stdin --stdin-filename src/add.c --fix --diff < buffer.c
```

For a buffer with `a+b`, `sum*2` (rule `C-L3`) and no blank line after the declarations (rule `C-L6`), the output
looks like this:

```diff
--- a/src/add.c
+++ b/src/add.c
@@ -7,7 +7,8 @@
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

## VS Code

Add a task with a problem matcher to `.vscode/tasks.json`:

```json
{
  "version": "2.0.0",
  "tasks": [
    {
      "label": "jccs",
      "type": "shell",
      "command": "jccs check --ci --no-log",
      "problemMatcher": {
        "owner": "jccs",
        "fileLocation": ["relative", "${workspaceFolder}"],
        "pattern": {
          "regexp": "^(.*):(\\d+):(\\d+): (info|minor|major|fatal) \\[([^\\]]+)\\] (.*)$",
          "file": 1,
          "line": 2,
          "column": 3,
          "code": 5,
          "message": 6
        }
      }
    }
  ]
}
```

Run it with **Tasks: Run Task**, then `jccs`. The findings appear in the **Problems** panel.

## Vim and Neovim

Add to your `.vimrc` or `init.vim`:

```text
set makeprg=jccs\ check\ --ci\ --no-log
set errorformat=%f:%l:%c:\ %m
```

Run `:make`, then `:copen` to list the findings.

## Emacs

Add to your init file:

```text
(add-to-list 'compilation-error-regexp-alist 'jccs)
(add-to-list 'compilation-error-regexp-alist-alist
             '(jccs "^\\(.*\\):\\([0-9]+\\):\\([0-9]+\\): \\(info\\|minor\\|major\\|fatal\\)" 1 2 3))
```

Run <kbd>M-x</kbd> `compile` with the command `jccs check --ci --no-log`.

## CLion

Add an **External Tool** (or a **File Watcher**) with these settings:

| Setting           | Value                                                 |
|-------------------|-------------------------------------------------------|
| Program           | `jccs`                                                |
| Arguments         | `check --ci --no-log $FilePathRelativeToProjectRoot$` |
| Working directory | `$ProjectFileDir$`                                    |
| Output filter     | `$FILE_PATH$:$LINE$:$COLUMN$: $MESSAGE$`              |

The output filter turns each line into a link to the file and line.

## Richer integrations

For a tool that needs more than the line format, `jccs check --format json` gives every diagnostic with its rule,
severity, location, review flag and fix. `jccs info --schema` prints the JSON schema of that report.

```bash
jccs check --ci --format json --stdin --stdin-filename src/main.c < buffer.c
```

## See also

- [Report formats](../reference/report-formats.md): the text and JSON formats in detail
- [Fixing](../guides/fixing.md): what the safe fixes change
- [Findings and review items](../concepts/findings-and-review-items.md): how review items differ from findings
- [`jccs check` reference](../reference/cli/check.md): `--stdin`, `--stdin-filename` and the other flags
