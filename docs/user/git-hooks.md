# JCCS in git hooks

## pre-commit

The repository ships `.pre-commit-hooks.yaml` with two hooks. They use `language: system`, so `jccs` must be on the
`PATH` (`make install`).

```yaml
# .pre-commit-config.yaml
repos:
  - repo: https://github.com/Jarjarbin06/Jarbin-C-Coding-Style
    rev: v2.0.0
    hooks:
      - id: jccs-check
      # Opt-in, never automatic: rewrites files.
      - id: jccs-fix
```

- `jccs-check` runs `jccs check --ci` on the staged `.c` and `.h` files (pre-commit passes them as positional
  paths). The whole project stays loaded, so rules that look across files stay right; findings are reported for the
  staged files only.
- `jccs-fix` is on the `manual` stage: run it with `pre-commit run jccs-fix --hook-stage manual`. A commit hook
  that silently modifies files surprises people, so it is never on by default.

## Plain git hook

```sh
#!/bin/sh
# .git/hooks/pre-commit
exec jccs check --changed-only :staged --ci -s
```

`--changed-only :staged` checks the files staged in the index. Other forms:

```sh
jccs check --changed-only main                   # changes since the merge base with main, plus uncommitted ones
git diff --name-only -z main | jccs check --stdin-filelist --null
find src -name '*.c' | jccs check --stdin-filelist
```

With a ref, `--changed-only` also includes staged, unstaged and untracked (not ignored) files. Deleted files are left
out, renamed files are checked under their new name, submodules are ignored.
