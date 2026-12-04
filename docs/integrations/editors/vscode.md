# Show findings in VS Code

[Documentation](../../README.md) › Integrations › [Editors](README.md) › VS Code

Run `jccs check` from a **VS Code** task and list its findings in the **Problems** panel, for the whole project or
for the file you are editing.

## Contents

- [Before you start](#before-you-start)
- [Add the tasks](#add-the-tasks)
- [Run a check](#run-a-check)
- [See and open the findings](#see-and-open-the-findings)
- [Variants](#variants)
- [Check the result](#check-the-result)
- [Troubleshooting](#troubleshooting)
- [See also](#see-also)

## Before you start

- `jccs` works in a terminal: `jccs info` prints the version. See [Installation](../../getting-started/installation.md).
- You open the **project root** in **VS Code** (**File** › **Open Folder**): the folder that holds `.git` or
  `.JCCS/`. The reported paths are relative to it.
- You know where `jccs` is installed. In a terminal, run:

  ```bash
  command -v jccs
  ```

  ```text
  /home/user/.local/bin/jccs
  ```

  If **VS Code** is started from the desktop menu, its `PATH` can lack that directory. Then write this absolute
  path instead of `jccs` in the steps below.

## Add the tasks

A **VS Code** task runs a command and reads its output with a problem matcher. You add two tasks: one for the whole
project, one for the current file.

1. Create the folder `.vscode` at the project root, if it does not exist.
2. Create `.vscode/tasks.json` with this content. If the file exists, add the two objects to its `tasks` array.

   ```json
   {
     "version": "2.0.0",
     "tasks": [
       {
         "label": "jccs: check project",
         "type": "process",
         "command": "jccs",
         "args": ["check", "--ci", "--no-log"],
         "options": {
           "cwd": "${workspaceFolder}"
         },
         "presentation": {
           "reveal": "silent",
           "clear": true
         },
         "problemMatcher": {
           "owner": "jccs",
           "source": "jccs",
           "fileLocation": ["relative", "${workspaceFolder}"],
           "severity": "warning",
           "pattern": {
             "regexp": "^(.*):(\\d+):(\\d+): (info|minor|major|fatal) \\[([^\\]]+)\\] (.*)$",
             "file": 1,
             "line": 2,
             "column": 3,
             "code": 5,
             "message": 6
           }
         }
       },
       {
         "label": "jccs: check current file",
         "type": "process",
         "command": "jccs",
         "args": ["check", "--ci", "--no-log", "${relativeFile}"],
         "options": {
           "cwd": "${workspaceFolder}"
         },
         "presentation": {
           "reveal": "silent",
           "clear": true
         },
         "problemMatcher": {
           "owner": "jccs",
           "source": "jccs",
           "fileLocation": ["relative", "${workspaceFolder}"],
           "severity": "warning",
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

3. Save the file. **VS Code** reads it at once: no restart is needed.

What each part does:

- **`"version": "2.0.0"`:** the version of the `tasks.json` schema of **VS Code**, not the version of **JCCS**.
- **`"type": "process"`:** runs `jccs` directly, without a shell, so a path with spaces needs no quoting.
- **`"cwd"` and `"fileLocation"`:** run `jccs` from the opened folder and open the reported paths relative to it.
- **`"regexp"`:** matches one diagnostic line. Groups 1 to 3 are the path, line and column, group 5 the rule code,
  group 6 the message. The summary lines do not match and are ignored.
- **`"severity": "warning"`:** the **Problems** panel shows every diagnostic as a warning. **VS Code** only knows
  `error`, `warning` and `info`, not the four **JCCS** severities.
- **`${relativeFile}`:** the path of the active file, relative to the opened folder.

## Run a check

1. Open the command palette with <kbd>Ctrl</kbd>+<kbd>Shift</kbd>+<kbd>P</kbd>.
2. Run **Tasks: Run Task**.
3. Choose **jccs: check project** for the whole project, or **jccs: check current file** for the active file.

Before the task starts, **VS Code** saves the modified editors (setting `task.saveBeforeRun`, `always` by default),
so the task checks what you see on screen.

## See and open the findings

1. Open the **Problems** panel with <kbd>Ctrl</kbd>+<kbd>Shift</kbd>+<kbd>M</kbd> (**View** › **Problems**). Each
   finding shows its message, the rule code and `jccs` as its source, under the file it belongs to.
2. Click a finding: **VS Code** opens the file at its line and column.
3. Press <kbd>F8</kbd> to go to the next problem, and <kbd>Shift</kbd>+<kbd>F8</kbd> to go to the previous one.

The raw output stays in the **Terminal** panel, under the task name. A new run of a task replaces the findings it
listed before.

## Variants

### Bind a key

1. Open the command palette and run **Preferences: Open Keyboard Shortcuts (JSON)**. **VS Code** opens your
   `keybindings.json`.
2. Add this object to the array. If the file is empty, paste the whole array:

   ```json
   [
     {
       "key": "ctrl+alt+j",
       "command": "workbench.action.tasks.runTask",
       "args": "jccs: check current file"
     }
   ]
   ```

3. Save the file, then press <kbd>Ctrl</kbd>+<kbd>Alt</kbd>+<kbd>J</kbd> in a C file.

`args` is the exact `label` of the task. Choose another key if **VS Code** reports a conflict.

### Show review items

Add `--min-severity info` to the `args` of a task:

```json
"args": ["check", "--ci", "--no-log", "--min-severity", "info"],
```

The review items appear in the **Problems** panel too. Their message ends with `(to review)`.

### Reuse the cache

`--ci` turns the result cache off. On a large project, add `--cache .JCCS/cache` to reuse the cache of your terminal
runs:

```json
"args": ["check", "--ci", "--no-log", "--cache", ".JCCS/cache"],
```

### Check when the folder opens

Add `runOptions` to the **jccs: check project** task:

```json
"runOptions": {
  "runOn": "folderOpen"
},
```

The first time, **VS Code** asks whether to allow automatic tasks in this folder. Answer **Allow**, or run
**Tasks: Manage Automatic Tasks** later.

**VS Code** has no setting to run a task each time you save. Use the key binding after saving.

## Check the result

1. Add a trailing space at the end of a line of a C file of the project.
2. Run **jccs: check current file**.
3. The **Problems** panel lists `trailing space(s)` with the code `C-G7`, at that line. The **Terminal** panel shows
   the same diagnostic:

   ```text
   src/add.c:14:18: minor [C-G7] trailing space(s)
   ```

4. Remove the space and run the task again: the finding disappears.

## Troubleshooting

### The task cannot find jccs

The task fails to launch, and the **Terminal** panel reports that `jccs` does not exist.

**Cause:** **VS Code** cannot find `jccs` in its `PATH`. This happens when it is started from the desktop menu, which
does not read your shell startup file.

**Fix:** replace `"command": "jccs"` with the absolute path that `command -v jccs` prints:

```json
"command": "/home/user/.local/bin/jccs",
```

### The task ends with exit code 84

**Cause:** exit code `84` means that `jccs check` found diagnostics at or above the failure threshold. The task
worked.

**Fix:** nothing to fix in the task. Open the **Problems** panel and fix the findings.

### The Problems panel stays empty

**Cause:** the file has no finding, or its diagnostics are below `minor` and hidden. The last line of the output in
the **Terminal** panel tells which: `Findings: 0`, or `Hidden: <n> below minor`.

**Fix:** to list the review items too, add `--min-severity info`, as in [Show review items](#show-review-items).

### A finding opens a missing file

**Cause:** the opened folder is not the project root, for example `src/` or a parent of the repository. The reported
paths are relative to the project root.

**Fix:** open the project root with **File** › **Open Folder**, and keep `.vscode/tasks.json` in it.

## See also

- [Editors](README.md): the line format, flags and common problems of every editor setup
- [Caching](../../guides/caching.md): what `--cache` reuses
- [Reviewing](../../guides/reviewing.md): what to do with the review items
- [`jccs check` reference](../../reference/cli/check.md): every flag of the command
