# Show findings in CLion

[Documentation](../../README.md) › Integrations › [Editors](README.md) › CLion

Run `jccs check` from **CLion** with an **External Tool**, on demand, or with a **File Watcher**, each time you save
a C file. Both show the findings in a console where each path is a link to its line.

## Contents

- [Before you start](#before-you-start)
- [Add an External Tool](#add-an-external-tool)
- [Run the External Tool](#run-the-external-tool)
- [Add a File Watcher](#add-a-file-watcher)
- [See and open the findings](#see-and-open-the-findings)
- [Variants](#variants)
- [Check the result](#check-the-result)
- [Troubleshooting](#troubleshooting)
- [See also](#see-also)

## Before you start

- `jccs` works in a terminal: `jccs info` prints the version. See [Installation](../../getting-started/installation.md).
- The **CLion** project is the project root: the folder that holds `.git` or `.JCCS/`. The reported paths are
  relative to it.
- You know the absolute path of `jccs`. **CLion** started from the desktop menu does not read your shell startup
  file, so give it the full path. In a terminal, run:

  ```bash
  command -v jccs
  ```

  ```text
  /home/user/.local/bin/jccs
  ```

  Use your own output wherever this page shows `/home/user/.local/bin/jccs`.

## Add an External Tool

An **External Tool** runs a command when you ask for it. You add two: one for the current file, one for the whole
project.

1. Open **File** › **Settings** (<kbd>Ctrl</kbd>+<kbd>Alt</kbd>+<kbd>S</kbd>), then **Tools** › **External Tools**.
2. Click **+**. The **Create Tool** dialog opens.
3. Fill in the fields:

   | Field             | Value                                                                     |
   |-------------------|---------------------------------------------------------------------------|
   | Name              | `jccs: check file`                                                        |
   | Group             | `External Tools`                                                          |
   | Program           | `/home/user/.local/bin/jccs`                                              |
   | Arguments         | `check --ci --cache .JCCS/cache --no-log $FilePathRelativeToProjectRoot$` |
   | Working directory | `$ProjectFileDir$`                                                        |

4. Under **Advanced Options**:

   | Option                            | Value                            |
   |-----------------------------------|----------------------------------|
   | Synchronize files after execution | Unchecked                        |
   | Open console for tool output      | Checked                          |
   | Output filters                    | `$FILE_PATH$:$LINE$:$COLUMN$:.*` |

5. Click **OK**.
6. Click **+** again and create `jccs: check project` with the same values, except **Arguments**:

   ```text
   check --ci --no-log
   ```

7. Click **OK** to close the settings.

What each value does:

- **`$FilePathRelativeToProjectRoot$`:** the path of the file open in the editor, relative to the project root.
- **`$ProjectFileDir$`:** runs `jccs` from the project root, so the reported paths match the project files.
- **Output filters:** turns each line that starts with a path, a line and a column into a link.

## Run the External Tool

- **From the menu:** **Tools** › **External Tools** › **jccs: check file** or **jccs: check project**.
- **From the editor:** right-click in a C file, then **External Tools** › **jccs: check file**.
- **With a key:** see [Bind a key](#bind-a-key).

The **Run** tool window opens with the output of `jccs`.

## Add a File Watcher

A **File Watcher** runs a command each time a file of a given type changes and is saved.

1. Open **File** › **Settings**, then **Tools** › **File Watchers**.
2. Click **+**, then **\<custom\>**. The **New Watcher** dialog opens.
3. Fill in the fields:

   | Field                   | Value                                                                     |
   |-------------------------|---------------------------------------------------------------------------|
   | Name                    | `jccs`                                                                    |
   | File type               | `C/C++`                                                                   |
   | Scope                   | `Project Files`                                                           |
   | Program                 | `/home/user/.local/bin/jccs`                                              |
   | Arguments               | `check --ci --cache .JCCS/cache --no-log $FilePathRelativeToProjectRoot$` |
   | Output paths to refresh | Empty                                                                     |
   | Working directory       | `$ProjectFileDir$`                                                        |

4. Under **Advanced Options**:

   | Option                                          | Value                            |
   |-------------------------------------------------|----------------------------------|
   | Auto-save edited files to trigger the watcher   | Checked                          |
   | Trigger the watcher on external changes         | Unchecked                        |
   | Trigger the watcher regardless of syntax errors | Checked                          |
   | Create output file from stdout                  | Unchecked                        |
   | Show console                                    | `Always`                         |
   | Output filters                                  | `$FILE_PATH$:$LINE$:$COLUMN$:.*` |

5. Click **OK**. The watcher appears in the list with its checkbox checked: it is enabled.
6. Click **OK** to close the settings.

Why these options:

- **Regardless of syntax errors:** without it, **CLion** never runs the watcher while its own analyser sees an error
  in the file.
- **Create output file from stdout:** `jccs` writes a report, not a file to keep. Checked, the option writes the
  output into a new file of the project.
- **Show console `Always`:** with `On error`, the console opens only when `jccs` exits with code `84`, so a clean
  run shows nothing.

The watcher runs only when a C file changes and is saved, manually or by auto-save. To check a file you did not
change, use the **External Tool**.

## See and open the findings

The console shows the output of `jccs`. Each diagnostic line starts with a link:

```text
src/add.c:12:16: minor [C-L3:binary_operator] operator '+' must have one space on both sides
src/add.c:13:20: minor [C-L3:binary_operator] operator '*' must have one space on both sides
src/add.c:14:5: minor [C-L6:after_declarations] 0 blank line(s) after the declarations (expected 1)
src/add.c:14:18: minor [C-G7] trailing space(s)
...
```

Click the path of a line: **CLion** opens the file at that line and column. The console ends with
`Process finished with exit code 84` when there are findings, and `0` when there are none.

## Variants

### Bind a key

1. Open **File** › **Settings**, then **Keymap**.
2. Expand **External Tools** › **External Tools** and select **jccs: check file**.
3. Right-click it, choose **Add Keyboard Shortcut**, press your keys, for example
   <kbd>Ctrl</kbd>+<kbd>Alt</kbd>+<kbd>J</kbd>, then click **OK**.

### Show review items

Add `--min-severity info` to **Arguments**:

```text
check --ci --no-log --min-severity info $FilePathRelativeToProjectRoot$
```

### Reuse the cache

`--ci` turns the result cache off. With a **File Watcher**, which runs often, add the cache of your terminal runs to
**Arguments**:

```text
check --ci --no-log --cache .JCCS/cache $FilePathRelativeToProjectRoot$
```

The directory is relative to the working directory, `$ProjectFileDir$`: it is the cache of the project.

### Check unsaved changes

**CLion** saves the modified files before it runs an **External Tool**, and the **File Watcher** runs after a save.
Both check what you see in the editor: `--stdin` is not needed.

## Check the result

1. Open `src/add.c` of your project and add a space at the end of a line.
2. Save with <kbd>Ctrl</kbd>+<kbd>S</kbd>. The **File Watcher** console opens and shows:

   ```text
   src/add.c:14:18: minor [C-G7] trailing space(s)
   ```

3. Click `src/add.c:14:18`: the cursor moves to the end of line 14.
4. Remove the space and save again: the finding disappears from the new output.

## Troubleshooting

### Nothing happens when you save

**Cause:** one of these:

- The watcher is disabled: its checkbox in **Tools** › **File Watchers** is unchecked.
- The file did not change: a save without a change does not trigger the watcher.
- The file is not of type `C/C++`, or is outside the scope `Project Files`.
- **Trigger the watcher regardless of syntax errors** is unchecked, and **CLion** sees an error in the file.
- **Show console** is `On error` or `Never`, and the file has no finding: the watcher ran, but shows nothing.

**Fix:** check each setting of [Add a File Watcher](#add-a-file-watcher), then change the file and save it.

### The console shows No such file or directory

**Cause:** **Program** is `jccs`, and **CLion** cannot find it in its `PATH`. **CLion** started from the desktop
menu does not read your shell startup file.

**Fix:** set **Program** to the absolute path that `command -v jccs` prints, such as `/home/user/.local/bin/jccs`.

### The paths are not links

**Cause:** **Output filters** is empty or wrong, or the working directory is not the project root, so **CLion**
cannot find the files.

**Fix:** set **Output filters** to `$FILE_PATH$:$LINE$:$COLUMN$:.*` and **Working directory** to
`$ProjectFileDir$`.

### The watcher runs too often

**Cause:** **Auto-save edited files to trigger the watcher** runs the watcher each time **CLion** saves on its own,
for example after a pause in typing. On a large project, each run takes time.

**Fix:** add `--cache .JCCS/cache` to **Arguments**, as in [Reuse the cache](#reuse-the-cache). To check only when
you press <kbd>Ctrl</kbd>+<kbd>S</kbd>, uncheck the auto-save option.

### The run ends with exit code 84

**Cause:** exit code `84` means that `jccs check` found diagnostics at or above the failure threshold. The tool
worked.

**Fix:** nothing to fix in **CLion**. Click the links and fix the findings.

## See also

- [Editors](README.md): the line format, flags and common problems of every editor setup
- [Caching](../../guides/caching.md): what `--cache` reuses
- [Reviewing](../../guides/reviewing.md): what to do with the review items
- [`jccs check` reference](../../reference/cli/check.md): every flag of the command
