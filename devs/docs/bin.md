# bin

Code:    bin/jccs, bin/install-launcher.sh, Makefile
Plans:   devs/plans/12-distribution-and-maintenance.md
Checked: 2026-12-22

The `jccs` command of a source checkout: the POSIX shell launcher and the script that installs it on the `PATH`.

## 1. Responsibility

`bin/` turns a checkout of the repository into a `jccs` command usable from any directory. It does not install
Python dependencies (`make install` runs `uv sync` first) and is not used by PyPI or GitHub release installs, which
have their own entry points (plan 12). The portable archive of plan 33 has its own `bin/jccs` and `install.sh`,
written by `scripts/build_archive.py` (`LAUNCHER`, `INSTALLER`; `devs/docs/scripts.md` §9): the same isolated `-I`
start, with the embedded CPython found next to the launcher.

| File                      | Role                                                                     |
|---------------------------|--------------------------------------------------------------------------|
| `bin/jccs`                | Launcher: finds the checkout, then runs `sources/application.py:run`     |
| `bin/install-launcher.sh` | Copies `bin/jccs` into a bin directory with the checkout path written in |

Both are POSIX `sh` (no bash feature), run with `set -eu`.

## 2. Launcher

### 2.1 Locating the checkout

`bin/jccs` holds the line `JCCS_HOME='@JCCS_HOME@'`.

- Installed copy: the installer replaced the placeholder with the absolute path of the checkout.
- Copy inside the repository: the placeholder is still there. The launcher resolves its own path (`readlink -f
  "$0"` when available, else `$0` as given) and takes its parent directory's parent as `JCCS_HOME`.

### 2.2 Checks

Before starting Python, in this order:

1. `$JCCS_HOME/sources/application.py` exists, else exit `4` with the hint to run `make install` again.
2. `$JCCS_HOME/.venv/bin/python` is executable, else exit `4` with the hint to run `make install` in the checkout.

Errors use the program format: `jccs: error: <message>` then `hint: <hint>` on stderr.

### 2.3 Start

```text
exec "$JCCS_HOME/.venv/bin/python" -I -c '<bootstrap>' "$JCCS_HOME" "$@"
```

- `-I` (isolated mode): Python ignores `PYTHON*` variables, the user site-packages and the current directory.
  The project being checked cannot put modules in front of JCCS.
- Isolated mode also drops the script directory from `sys.path`, so the bootstrap inserts `JCCS_HOME` itself:

  ```python
  import sys
  sys.path.insert(0, sys.argv.pop(1))
  from sources.application import run
  run()
  ```

  `sys.argv.pop(1)` removes `JCCS_HOME`, so `sys.argv[1:]` is exactly the user's arguments.
- `JARBIN_CONSOLE_NO_BANNER=1` is exported: `jarbin_toolkit_console` otherwise prints a banner and sleeps at import.
  `sources/outputs/terminal/style.py` sets the same variable for in-process callers.
- `exec` replaces the shell: the exit code, signals and standard streams are those of Python.

## 3. Installer

```bash
sh bin/install-launcher.sh install <jccs-home> <bin-directory>
sh bin/install-launcher.sh uninstall <bin-directory>
```

### 3.1 install

1. Resolve `<jccs-home>` to a physical absolute path (`cd -P`), and refuse a path that contains a line break.
2. Create `<bin-directory>` when missing.
3. Write a temporary file in `<bin-directory>` (`mktemp`), removed on exit or signal if anything fails.
4. Replace the `JCCS_HOME` line with `sed`. The path is escaped twice: for a single-quoted shell string (`'` becomes
   `'\''`), then for the `sed` replacement (`\`, `&`, `|`).
5. Refuse the result (exit `1`) if the placeholder is still present.
6. `chmod 755`, then `mv -f` over `<bin-directory>/jccs` (atomic within one file system).
7. Print the installed path on stdout; warn on stderr when `<bin-directory>` is not in `PATH`.

### 3.2 uninstall

Removes `<bin-directory>/jccs` only if it is a regular file containing `launcher of Jarbin-C-Coding-Style` (the
header comment of `bin/jccs`). Any other file with that name is left untouched (exit `4`). A missing file is not an
error.

### 3.3 Exit codes

| Code | Cause                                                                        |
|------|------------------------------------------------------------------------------|
| `0`  | Installed, removed, or nothing to remove                                     |
| `1`  | The placeholder could not be replaced                                        |
| `2`  | Wrong arguments                                                              |
| `4`  | `bin/jccs` missing, path with a line break, or target is not a jccs launcher |

## 4. Makefile targets

| Target          | Runs                                                                                                                |
|-----------------|---------------------------------------------------------------------------------------------------------------------|
| `install`       | `uv venv`, `uv sync`, then `install-bin`                                                                            |
| `install-bin`   | `sh bin/install-launcher.sh install "$(CURDIR)" "$(PREFIX)"`                                                        |
| `uninstall`     | `bin/jccs init --remove-update-notice` unless `KEEP_UPDATE_NOTICE`, `uninstall-bin`, removes `.venv`                |
| `uninstall-bin` | `sh bin/install-launcher.sh uninstall "$(PREFIX)"`                                                                  |

The update notice step of `uninstall` (plan 35, NOTICE-04) ignores its output and its exit code, so the target never
fails on it; `reinstall` passes `KEEP_UPDATE_NOTICE=1`, so a reinstall keeps the block and the choice.

`PREFIX` defaults to `~/.local/bin`, or `/usr/local/bin` when `make` runs as root, so `sudo make install` never
installs into root's home. Override with `make install PREFIX=<directory>`.

## 5. Data flow

```text
make install
  -> uv venv, uv sync                           (.venv/)
  -> bin/install-launcher.sh install            (<PREFIX>/jccs with JCCS_HOME=<checkout>)

jccs <args>
  -> <PREFIX>/jccs (sh)                         checks sources/ and .venv/
  -> .venv/bin/python -I -c <bootstrap>         sys.path[0] = <checkout>
  -> sources/application.py:run                 exit code returned to the shell
```

## 6. Interactions

- `jccs update` on a checkout (`sources/integrations/update/installers.py:_install_git`) checks out a release tag and
  runs `uv sync` in `JCCS_HOME`; the installed launcher keeps working because the path does not change.
- `jccs info --build` reads git from the same checkout (`sources/utils/build_info.py:collect_build_info`).
- The tests use the in-repository copy: `bin/jccs` is run directly in manual checks, never installed by tests.

## 7. Invariants and limits

INVARIANT: the launcher always runs Python with `-I`, so `PYTHONPATH` and the current directory never reach JCCS
(`bin/jccs`).
INVARIANT: uninstall never deletes a file that is not a jccs launcher (marker check in `bin/install-launcher.sh`).
INVARIANT: an install either fully replaces `<bin-directory>/jccs` or leaves it unchanged (temporary file and `mv`).
LIMIT:     an installed launcher holds an absolute path: moving or deleting the checkout breaks it (exit `4` with a
hint).
LIMIT:     POSIX only: `.venv/bin/python` does not exist on Windows.
LIMIT:     without `readlink -f`, a symbolic link to the in-repository `bin/jccs` resolves to the link's directory
and fails the checks; installed copies are not affected.
LIMIT:     `make install PREFIX=<system directory>` needs write access to it; the Makefile never calls `sudo`.
