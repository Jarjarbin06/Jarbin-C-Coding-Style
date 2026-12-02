# JCCS in editors

The text report has a stable one-line form (without a terminal, or with `--ci`):

```
<path>:<line>:<column>: <severity> [<code>] <message>
```

Severities are `info`, `minor`, `major`, `fatal`. Use `jccs check --ci` so the output is never grouped or coloured.

## Unsaved buffers

```bash
jccs check --ci --stdin --stdin-filename src/main.c < buffer.c
jccs check --stdin --stdin-filename src/main.c --fix --diff < buffer.c   # fixes as a unified diff
```

`--stdin-filename` decides the file kind, the rules that apply and the reported path; the rest of the project is
read from disk. A buffer is never written: `--fix` needs `--diff` with `--stdin`.

## VS Code

`.vscode/tasks.json`:

```json
{
  "version": "2.0.0",
  "tasks": [
    {
      "label": "jccs",
      "type": "shell",
      "command": "jccs check --ci",
      "problemMatcher": {
        "owner": "jccs",
        "fileLocation": ["relative", "${workspaceFolder}"],
        "pattern": {
          "regexp": "^(.*):(\\d+):(\\d+): (info|minor|major|fatal) \\[([^\\]]+)\\] (.*)$",
          "file": 1, "line": 2, "column": 3, "code": 5, "message": 6
        }
      }
    }
  ]
}
```

## Vim / Neovim

```vim
set makeprg=jccs\ check\ --ci
set errorformat=%f:%l:%c:\ %m
```

Then `:make` and `:copen`.

## Emacs

```elisp
(add-to-list 'compilation-error-regexp-alist 'jccs)
(add-to-list 'compilation-error-regexp-alist-alist
             '(jccs "^\\(.*\\):\\([0-9]+\\):\\([0-9]+\\): \\(info\\|minor\\|major\\|fatal\\)" 1 2 3))
```

Run `M-x compile` with `jccs check --ci`.

## CLion

Add a File Watcher (or an External Tool) running `jccs check --ci $FilePathRelativeToProjectRoot$` from
`$ProjectFileDir$`, with the output filter `$FILE_PATH$:$LINE$:$COLUMN$: $MESSAGE$`.

## Richer integrations

`jccs check --format json` gives every finding with its rule, severity, span and fix availability (schema:
`jccs info --schema`).
