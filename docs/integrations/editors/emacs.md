# Show findings in Emacs

[Documentation](../../README.md) › Integrations › [Editors](README.md) › Emacs

Run `jccs check` with `M-x compile` in **Emacs** and jump from each finding to its line with `next-error`, for the
whole project or for the current file.

## Contents

- [Before you start](#before-you-start)
- [Set up Emacs](#set-up-emacs)
- [Run a check](#run-a-check)
- [Move between findings](#move-between-findings)
- [Variants](#variants)
- [Check the result](#check-the-result)
- [Troubleshooting](#troubleshooting)
- [See also](#see-also)

## Before you start

- `jccs` works in a terminal: `jccs info` prints the version. See [Installation](../../getting-started/installation.md).
- **Emacs** 28 or later, for the `project` commands (<kbd>C-x</kbd> <kbd>p</kbd>).
- Your project is a git repository. **Emacs** and **JCCS** both find the project root from it.

## Set up Emacs

1. Open your init file: `~/.emacs.d/init.el`, or `~/.config/emacs/init.el` if you use that folder.
2. Add this code at the end of the file:

   ```text
   (require 'project)

   ;; Read the jccs line format in compilation buffers.
   (with-eval-after-load 'compile
     (add-to-list 'compilation-error-regexp-alist-alist
                  '(jccs
                    "^\\([^:\n]+\\):\\([0-9]+\\):\\([0-9]+\\): \\(?:\\(info\\)\\|\\(minor\\|major\\)\\|fatal\\) \\["
                    1 2 3 (5 . 4)))
     (add-to-list 'compilation-error-regexp-alist 'jccs))

   (defun jccs-check-file ()
     "Check the file of the current buffer with jccs, from the project root."
     (interactive)
     (let ((default-directory (project-root (project-current t))))
       (compile (concat "jccs check --ci --no-log "
                        (shell-quote-argument (file-relative-name buffer-file-name))))))
   ```

3. Create `.dir-locals.el` at the project root, so that the project's compile command is `jccs`:

   ```text
   ((nil . ((compile-command . "jccs check --ci --no-log "))))
   ```

   `.dir-locals.el` in the repository is a review item of rule `C-O1`. To keep it local, list it in
   `.git/info/exclude`.

4. Restart **Emacs**, or evaluate the code with <kbd>M-x</kbd> `eval-buffer` in the init file.

What each part does:

- **The regexp:** groups 1 to 3 are the path, line and column. `info` (group 4) is shown as an information,
  `minor` and `major` (group 5) as warnings, `fatal` as an error. The summary lines do not match.
- **`jccs-check-file`:** runs `jccs` from the project root on the file of the current buffer, whatever folder the
  file is in.
- **`.dir-locals.el`:** sets `compile-command` for every buffer of the project. **Emacs** accepts this string without
  asking.

## Run a check

| To check            | Run                                                                               |
|---------------------|-----------------------------------------------------------------------------------|
| The whole project   | <kbd>C-x</kbd> <kbd>p</kbd> <kbd>c</kbd> (`project-compile`), then <kbd>RET</kbd> |
| The current file    | <kbd>M-x</kbd> `jccs-check-file`                                                  |
| Again, the same way | <kbd>g</kbd> in the `*compilation*` buffer                                        |

`project-compile` runs the command from the project root and proposes `compile-command`: edit it before
<kbd>RET</kbd> to add a flag or a path. Plain <kbd>M-x</kbd> `compile` runs from the folder of the current buffer:
use it only from a buffer at the project root.

Before it runs, `compile` offers to save the modified buffers, so the check reads what you see.

## Move between findings

The output goes to the `*compilation*` buffer. Each diagnostic line is a link.

| Key                                           | Effect                                                |
|-----------------------------------------------|-------------------------------------------------------|
| <kbd>M-g</kbd> <kbd>n</kbd>                   | Goes to the next finding (`next-error`)               |
| <kbd>M-g</kbd> <kbd>p</kbd>                   | Goes to the previous finding (`previous-error`)       |
| <kbd>RET</kbd> on a line of `*compilation*`   | Opens the file at the line and column of that finding |
| <kbd>n</kbd>, <kbd>p</kbd> in `*compilation*` | Moves to the next or previous line with a location    |

The buffer ends with the result of the run:

```text
Compilation exited abnormally with code 84 at Fri Dec  4 12:30:53, duration 0.17 s
```

## Variants

### Show review items

Add `--min-severity info` to the command, in `.dir-locals.el` or when `project-compile` asks for it:

```text
jccs check --ci --no-log --min-severity info
```

Review items are `info`, and `next-error` skips `info` lines by default. To stop on them too, add this line to your
init file, or run <kbd>M-x</kbd> `compilation-set-skip-threshold` once:

```text
(setq compilation-skip-threshold 0)
```

### Reuse the cache

`--ci` turns the result cache off. On a large project, add the cache of your terminal runs to the command in
`.dir-locals.el`:

```text
((nil . ((compile-command . "jccs check --ci --no-log --cache .JCCS/cache "))))
```

`project-compile` runs from the project root, so the relative directory points to the project's cache.

### Check unsaved changes

This command sends the buffer to `jccs check --stdin` and shows the result in a `*jccs*` buffer, without saving. Add
it to your init file:

```text
(defun jccs-check-buffer ()
  "Check the unsaved content of the current buffer with jccs."
  (interactive)
  (let* ((root (project-root (project-current t)))
         (name (file-relative-name buffer-file-name root))
         (output (get-buffer-create "*jccs*")))
    (with-current-buffer output
      (let ((inhibit-read-only t))
        (erase-buffer)))
    (let ((default-directory root))
      (call-process-region nil nil "jccs" nil output nil
                           "check" "--ci" "--no-log" "--stdin" "--stdin-filename" name))
    (with-current-buffer output
      (setq default-directory root)
      (compilation-mode))
    (display-buffer output)))
```

Run <kbd>M-x</kbd> `jccs-check-buffer`. The `*jccs*` buffer works like `*compilation*`: <kbd>RET</kbd> on a line and
<kbd>M-g</kbd> <kbd>n</kbd> open the findings.

### Check on save

Add this code to your init file to check each C file when you save it:

```text
(add-hook 'c-mode-hook
          (lambda () (add-hook 'after-save-hook #'jccs-check-file nil t)))
```

With the tree-sitter mode, use `c-ts-mode-hook` instead of `c-mode-hook`.

### Bind a key

Add this line to your init file to check the current file with <kbd>C-c</kbd> <kbd>j</kbd>:

```text
(global-set-key (kbd "C-c j") #'jccs-check-file)
```

## Check the result

1. Open `src/add.c` of your project.
2. Run <kbd>M-x</kbd> `jccs-check-file`.
3. The `*compilation*` buffer lists the findings, each path a link:

   ```text
   -*- mode: compilation; default-directory: "~/project/" -*-
   Compilation started at Tue Dec 22 09:36:09

   jccs check --ci --no-log src/add.c
   src/add.c:12:16: minor [C-L3:binary_operator] operator '+' must have one space on both sides
   src/add.c:13:20: minor [C-L3:binary_operator] operator '*' must have one space on both sides
   src/add.c:14:5: minor [C-L6:after_declarations] 0 blank line(s) after the declarations (expected 1)
   src/add.c:14:18: minor [C-G7] trailing space(s)
   ...
   ```

4. Press <kbd>M-g</kbd> <kbd>n</kbd>: the cursor moves to line 12, column 16 of `src/add.c`.

## Troubleshooting

### jccs is not found

```text
/bin/bash: line 1: jccs: command not found

Compilation exited abnormally with code 127 at Fri Dec  4 12:31:22, duration 0.00 s
```

**Cause:** **Emacs** started from the desktop menu does not read your shell startup file, so its `PATH` can lack
`~/.local/bin`.

**Fix:** add the directory to the `PATH` of **Emacs** in your init file, or write the absolute path that
`command -v jccs` prints in the commands:

```text
(add-to-list 'exec-path (expand-file-name "~/.local/bin"))
(setenv "PATH" (concat (expand-file-name "~/.local/bin") ":" (getenv "PATH")))
```

### Emacs asks where to find the file

**Cause:** the command ran from the folder of the current buffer, not from the project root. This happens with plain
<kbd>M-x</kbd> `compile` in a buffer of `src/`: **Emacs** looks for `src/src/add.c`.

**Fix:** run the project check with <kbd>C-x</kbd> <kbd>p</kbd> <kbd>c</kbd>, and the file check with
<kbd>M-x</kbd> `jccs-check-file`. Both run from the project root.

### The lines are not links

**Cause:** the regexp is not loaded: the init file was not evaluated, or an error stopped it before the `jccs` code.

**Fix:** evaluate the init file with <kbd>M-x</kbd> `eval-buffer`, then check that the entry exists:

```text
M-: (assq 'jccs compilation-error-regexp-alist-alist)
```

### next-error skips the review items

**Cause:** review items are `info`, and `compilation-skip-threshold` is `1` by default: `next-error` stops on warnings
and errors only.

**Fix:** set it to `0`, as in [Show review items](#show-review-items).

### The backup files are findings

```text
src/add.c~:1:1: major [C-O1:temporary] temporary file 'src/add.c~' in the repository
```

**Cause:** **Emacs** writes its backup (`add.c~`) and auto-save (`#add.c#`) files next to the file you edit, inside
the repository, and **JCCS** checks them.

**Fix:** list them in `.git/info/exclude` (or in `.gitignore`), so **JCCS** skips them. The backslash keeps `#` from
starting a comment:

```bash
printf '%s\n' '*~' '\#*#' >> .git/info/exclude
```

## See also

- [Editors](README.md): the line format, flags and common problems of every editor setup
- [Caching](../../guides/caching.md): what `--cache` reuses
- [Reviewing](../../guides/reviewing.md): what to do with the review items
- [`jccs check` reference](../../reference/cli/check.md): every flag of the command
