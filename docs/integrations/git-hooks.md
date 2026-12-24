# Check staged files with git hooks

[Documentation](../README.md) › Integrations › Git hooks

Run **JCCS** on the files you commit, before each commit, with the **pre-commit** framework or with a plain git
hook.

## Contents

- [Before you start](#before-you-start)
- [Install with jccs init](#install-with-jccs-init)
- [Use pre-commit](#use-pre-commit)
- [Use a plain git hook](#use-a-plain-git-hook)
- [Check the layout](#check-the-layout)
- [Check only the changed lines](#check-only-the-changed-lines)
- [Select files in other ways](#select-files-in-other-ways)
- [Skip or remove a hook](#skip-or-remove-a-hook)
- [See also](#see-also)

## Before you start

- `jccs` is on your `PATH`: see [Installation](../getting-started/installation.md). The hooks run the `jccs` command
  they find there; they install nothing.
- For the first method, **pre-commit** is installed: see the [pre-commit documentation](https://pre-commit.com/).

## Install with jccs init

Since 2.2.0, `jccs init --hooks` writes either hook of this page for you:

```bash
jccs init --hooks git
```

```bash
jccs init --hooks pre-commit
```

With `git`, the output names the hook it wrote:

```text
created   .git/hooks/pre-commit            jccs check --changed-only :staged --ci --cache .JCCS/cache (executable)
```

- **`git`:** writes the [plain git hook](#use-a-plain-git-hook) where git looks for it, executable, with a check that
  `jccs` is on `PATH` and a `cd` when the project is a subdirectory of the repository. A hook that **JCCS** did not
  write stops the command with exit code `4`, unless you add `--force` (a backup `pre-commit.bak` is kept).
- **`pre-commit`:** adds the `jccs-check` entry, with `rev` set to the running version and `args: [--cache,
  .JCCS/cache]`, to `.pre-commit-config.yaml`, and creates the file when needed. It prints
  `Run pre-commit install, ...` as a next step while the git hook of **pre-commit** is not installed.

The details, and the layouts of `.pre-commit-config.yaml` it refuses to edit, are in
[Set up a project](../guides/init.md#git-hooks).

## Use pre-commit

The **JCCS** repository ships three hooks in [.pre-commit-hooks.yaml](../../.pre-commit-hooks.yaml):

| Hook          | Runs                                       | Stage  | Effect                                              |
|---------------|--------------------------------------------|--------|-----------------------------------------------------|
| `jccs-check`  | `jccs check --ci --no-log`                 | commit | Checks the staged `.c` and `.h` files               |
| `jccs-format` | `jccs format --check`                      | commit | Fails when `jccs format` would change a staged file |
| `jccs-fix`    | `jccs check --fix --no-backup --no-log -s` | manual | Applies the safe fixes to the same files            |

1. Add the hooks to `.pre-commit-config.yaml` at the root of your project:

   ```yaml
   repos:
     - repo: https://github.com/Jarjarbin06/Jarbin-C-Coding-Style
       rev: v3.8.0
       hooks:
         - id: jccs-check
         - id: jccs-fix
   ```

   `rev` is a release tag or a commit of the **JCCS** repository. Use the release you installed.

2. Install the git hook of **pre-commit**:

   ```bash
   pre-commit install
   ```

3. Commit as usual. When a staged file has findings, the commit stops and the output looks like this:

   ```text
   jccs check (Epitech C coding style)......................................Failed
   - hook id: jccs-check
   - exit code: 84

   src/add.c:12:18: minor [C-G7] trailing space(s)
   src/add.c:14:5: major [C-G4] 'x' is a global variable, not a constant

   Findings by rule:
     C-G4     1  Global variables
     C-G7     1  Trailing spaces

   Files analysed: 1  |  Findings: 2 (0 fatal, 1 major, 1 minor, 0 info)  |  To review: 0  |  Hidden: 6 below minor
   Result: FAILED (2 finding(s) >= minor exceeded max_errors 0)
   ```

**pre-commit** passes the staged C files to `jccs check` as paths. **JCCS** still loads the whole project, so rules
that look across files stay right, and it reports on the staged files only.

The hook runs with `--ci`, so the result cache is off. Since 2.1.0, on a large project, add `args` to reuse the cache
of your local runs:

```yaml
      hooks:
        - id: jccs-check
          args: [--cache, .JCCS/cache]
```

### Apply the safe fixes

`jccs-fix` is on the `manual` stage: a plain `git commit` never runs it, because a hook that rewrites files
unannounced surprises people. Run it yourself on the staged files:

```bash
pre-commit run jccs-fix --hook-stage manual
```

It rewrites the files and fails while findings remain. Review the changes with `git diff`, stage them, and commit.

> [!WARNING]
> `jccs-fix` uses `--no-backup`: it writes no fix journal, so `jccs check --rollback` cannot undo it. Use
> `git diff` and `git restore` to review or drop its changes.

### Check the formatting

Since 3.10.0, `jccs-format` stops a commit when [`jccs format`](../guides/formatting.md) would change a staged file.
It writes nothing. Add it next to `jccs-check`, with a `rev` of 3.10.0 or later:

```yaml
    hooks:
      - id: jccs-check
      - id: jccs-format
```

**pre-commit** passes the staged files as paths, so the hook runs `jccs format --check src/main.c src/twice.c`. When a
file is not formatted, it prints this and exits with code `84`:

```text
would format src/main.c
jccs: format: 1 file would be formatted, 1 unchanged
```

Run `jccs format`, review the changes with `git diff`, stage them and commit again.

## Use a plain git hook

Without **pre-commit**, write the hook yourself.

1. Create `.git/hooks/pre-commit` with this content:

   ```bash
   #!/bin/sh
   exec jccs check --changed-only :staged --ci --cache .JCCS/cache
   ```

   `--cache .JCCS/cache` reuses the results of your local runs; remove it to analyse every file each time.

2. Make it executable:

   ```bash
   chmod +x .git/hooks/pre-commit
   ```

[`--changed-only :staged`](../reference/cli/check.md#--changed-only) reports on the files staged in the index. A
commit that stages no C file passes.

> [!NOTE]
> `:staged` selects the staged files but reads their content from the working tree. If you edit a file after
> `git add`, the hook checks the edited version, not the staged one.

## Check the layout

To check the formatting with a plain git hook, add a line before the `exec` of the hook of
[Use a plain git hook](#use-a-plain-git-hook):

```bash
#!/bin/sh
jccs format --check || exit 1
exec jccs check --changed-only :staged --ci --cache .JCCS/cache
```

`jccs format --check` checks the whole project, lists the files it would change, and writes nothing. With
**pre-commit**, use the [`jccs-format` hook](#check-the-formatting) instead: it checks the staged files only.

## Check only the changed lines

Since 3.8.0, [`--changed-lines :staged`](../reference/cli/check.md#--changed-lines) blocks a commit only for the
findings on the lines it adds or changes, and for every finding of a new file. Old findings of the same files no
longer block it. Use it when the project has findings you have not fixed yet.

- **pre-commit:** add it to the `args` of `jccs-check`:

  ```yaml
        hooks:
          - id: jccs-check
            args: [--changed-lines, ":staged", --cache, .JCCS/cache]
  ```

- **Plain git hook:** replace `--changed-only :staged`:

  ```bash
  #!/bin/sh
  exec jccs check --changed-lines :staged --ci --cache .JCCS/cache
  ```

A finding on an unchanged line is not reported, even when your change causes it: a prototype edited in a header can
make a call wrong in a file you did not touch. `:staged` compares the index with `HEAD`, and reads the files from the
work tree: stage every change of a file before you commit it.

When a commit adds a function with `a-b` to a file that already has findings, the hook reports only the new line:

```text
src/add.c:17:13: minor [C-L3:binary_operator] operator '-' must have one space on both sides
...
Changed lines: 1 file(s), 5 line(s) staged  (6 finding(s) outside them)
Result: FAILED (1 finding(s) >= minor exceeded max_errors 0)
```

 See
[Adopt JCCS on an existing project](../guides/adopting.md) for the baseline, which hides the old findings everywhere.

## Select files in other ways

The same selection works outside hooks:

```bash
jccs check --changed-only main
git diff --name-only -z --diff-filter=d main | jccs check --stdin-filelist --null
find src -name '*.c' | jccs check --stdin-filelist
```

- **`--changed-only main`:** the files changed since the merge base with `main`, plus staged, unstaged and untracked
  files that git does not ignore. Deleted files are left out, renamed files are checked under their new name, and
  submodules are ignored.
- **`--stdin-filelist`:** the paths read from standard input, one per line, or separated by NUL characters with
  `--null`. An empty list stops with exit code `2`, and a path that does not exist with exit code `4`:
  `--diff-filter=d` keeps deleted files out of the list.

An empty list prints:

```text
jccs: error: --stdin-filelist read no path.
hint: Pipe the files to check, e.g. git diff --name-only | jccs check --stdin-filelist
```

## Skip or remove a hook

No `jccs` command removes a hook: it is a file of your repository, which you edit or delete yourself.

- **Skip it once:** commit with `--no-verify`. Git runs no hook for that commit.

  ```bash
  git commit --no-verify
  ```

- **Plain git hook:** delete the file, or rename it to keep it aside (git runs only the exact name `pre-commit`).
  `git rev-parse --git-path hooks/pre-commit` prints where it is, `.git/hooks/pre-commit` unless `core.hooksPath`
  moves it:

  ```bash
  mv "$(git rev-parse --git-path hooks/pre-commit)" "$(git rev-parse --git-path hooks/pre-commit).disabled"
  ```

  When `jccs init --hooks git --force` replaced a hook of yours, your hook is in `pre-commit.bak` next to it: rename
  it back to `pre-commit` to restore it.
- **pre-commit:** delete the `jccs-check` entry (and `jccs-format`, `jccs-fix`) from `.pre-commit-config.yaml`, and
  commit the change so that everyone stops running it. `pre-commit uninstall` removes the git hook of **pre-commit**
  itself, with every other hook of the file.

The hook lives in `.git/`, so deleting a plain git hook changes your clone only. `jccs doctor` then reports no hook:

```text
  ok       hooks                 none (optional)
```

## See also

- [Fixing](../guides/fixing.md): what the safe fixes change and how to undo them
- [`jccs check` reference](../reference/cli/check.md): `--changed-only`, `--stdin-filelist` and the other flags
- [GitHub Actions](ci-github.md): run the same check on every pull request
- [Configuration](../guides/configuration.md): tune the rules the hooks apply
- [Set up a project](../guides/init.md): install a hook with `jccs init --hooks`
