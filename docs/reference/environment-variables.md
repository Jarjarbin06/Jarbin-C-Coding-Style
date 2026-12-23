# Environment variables

[Documentation](../README.md) › Reference › Environment variables

Every environment variable that **JCCS** reads or sets, its effect, the commands that use it and its default. Flags
are described in the [generated reference](flags.md); this page lists only what comes from the environment.

## Contents

- [Colour and output](#colour-and-output)
- [Debugging](#debugging)
- [GitHub Actions](#github-actions)
- [History](#history)
- [Updates](#updates)
- [Doctor](#doctor)
- [Init](#init)
- [Watch](#watch)
- [Terminal UI](#terminal-ui)
- [Addons](#addons)
- [Git and Python](#git-and-python)
- [See also](#see-also)

## Colour and output

| Variable        | Value               | Used by      | Default             | Effect                                             |
|-----------------|---------------------|--------------|---------------------|----------------------------------------------------|
| `NO_COLOR`      | Any, even empty     | All commands | Not set             | No colour on standard output and in error messages |
| `JCCS_NO_COLOR` | Any, even empty     | All commands | Not set             | Same as `NO_COLOR`, for **JCCS** only              |
| `FORCE_COLOR`   | Any non-empty value | All commands | Not set             | Colour even when the output is not a terminal      |
| `TERM`          | `dumb`              | All commands | Set by the terminal | No colour on that terminal                         |

**JCCS** decides per output stream, in this order:

1. No colour with [`--no-color`](cli/global.md#--no-color) or [`--ci`](cli/check.md#--ci) (standard output only), or
   when `NO_COLOR` or `JCCS_NO_COLOR` is set.
2. Colour when `FORCE_COLOR` is set to a non-empty value. `FORCE_COLOR=0` also forces colour.
3. Otherwise, colour only on a terminal whose `TERM` is not `dumb`.

For example, `FORCE_COLOR=1 jccs check | less -R` keeps the colours through the pipe, and
`FORCE_COLOR=1 NO_COLOR= jccs check` has none: an empty `NO_COLOR` still counts.

These variables change colours only. The grouped layout of the text report, with source excerpts, depends on standard
output being a terminal and on `--ci`: see [Report formats](report-formats.md#text).

> [!NOTE]
> `--no-color` does not reach error messages on standard error. Set `NO_COLOR` to remove colour there too.

## Debugging

| Variable           | Value               | Used by      | Default | Effect                                                                    |
|--------------------|---------------------|--------------|---------|---------------------------------------------------------------------------|
| `JCCS_DEBUG`       | Any non-empty value | All commands | Not set | An internal error (exit code `1`) also prints the Python traceback        |
| `JCCS_DEBUG_CACHE` | `1`                 | `jccs check` | Not set | Standard error explains each file the result cache missed (3.9.0)         |

Without it, an internal error prints one line and a hint:

```text
jccs: internal error: <type>: <message>
hint: set JCCS_DEBUG=1 to print the traceback, and please report the issue.
```

`JCCS_DEBUG` has no effect on a crash inside one rule check: that crash becomes a `jccs/internal-error` diagnostic of
the report.

`JCCS_DEBUG_CACHE=1` shows why a check analysed files again instead of reusing the
[result cache](configuration-file.md#jccs). Here `src/main.c` was edited and `src/extra.c` is new since the last run:

```text
jccs: cache: miss src/extra.c: no entry
jccs: cache: miss src/main.c: entry of another key
jccs: cache: 1 of 3 files served, 2 missed
jccs: cache: 0 rows pruned on save
```

| Reason                  | Meaning                                                                                  |
|-------------------------|------------------------------------------------------------------------------------------|
| `no entry`              | The file was never stored: a new file, or the first run after a cache reset              |
| `entry of another key`  | The file, a header it includes, the rules or their settings changed since it was stored |
| `entry unreadable`      | The stored entry is damaged; the file is checked and stored again                        |
| `no key (...)`          | The file is never cached: skipped, or its addon gives no stable settings                 |

## GitHub Actions

**GitHub Actions** sets these variables in every job. **JCCS** reads them only in `jccs check --ci`.

| Variable              | Value     | Used by           | Default           | Effect                                                                                |
|-----------------------|-----------|-------------------|-------------------|---------------------------------------------------------------------------------------|
| `GITHUB_ACTIONS`      | `true`    | `jccs check --ci` | Not set           | Default format becomes `github`; job files below are written                          |
| `GITHUB_STEP_SUMMARY` | File path | `jccs check --ci` | Set by **GitHub** | The job summary is appended to this file                                              |
| `GITHUB_OUTPUT`       | File path | `jccs check --ci` | Set by **GitHub** | Step outputs `findings`, `counted`, `exit_code`, `exit_reason`, `limits` are appended |

- An explicit [`--format`](cli/check.md#--format) wins over the `github` default; `--fix --diff` keeps the diff.
- For a failing run, `GITHUB_OUTPUT` receives lines such as these:

  ```text
  findings=4
  counted=4
  exit_code=84
  exit_reason=4 finding(s) >= minor exceeded max_errors 0
  limits=none
  ```

- Without `--ci`, or when `GITHUB_ACTIONS` is not `true`, **JCCS** ignores the three variables.
- A file that cannot be written gives `jccs: warning: cannot write <path>: <reason>` on standard error; the exit code
  does not change.

The content of the summary and outputs is in [Report formats](report-formats.md#github).

## History

Read by `jccs check` (recording), `jccs history`, `jccs stats`, `--clean-all`, `--restore` and `--clean-backups`
(backups), and by `jccs init` (presets).

| Variable          | Value              | Used for                                                                      | Default              |
|-------------------|--------------------|-------------------------------------------------------------------------------|----------------------|
| `JCCS_GLOBAL_DIR` | Absolute directory | Global folder: `history-3.sqlite`, `projects-3/`, `config.ini`, `backups/`... | `$HOME/.JCCS-global` |
| `HOME`            | Directory          | Global folder when `JCCS_GLOBAL_DIR` is not set                               | Home of the user     |

- A relative `JCCS_GLOBAL_DIR` is refused: `jccs check` prints a warning, `jccs history` stops with exit code `4`, and
  `jccs doctor` reports an `error` on `environment.global_dir`:

  ```text
  jccs: warning: history not recorded: JCCS_GLOBAL_DIR must be an absolute path (got 'rel').
  jccs: error: JCCS_GLOBAL_DIR must be an absolute path (got 'rel').
  ```

- Without `JCCS_GLOBAL_DIR` and without `HOME`, the history is off: `jccs check` warns that the run is not recorded,
  and `jccs history` stops with exit code `4` (since 3.9.1). `jccs stats`, `--clean-all`, `--restore` and
  `--clean-backups` stop with exit code `4` too:

  ```text
  jccs: warning: history not recorded: neither JCCS_GLOBAL_DIR nor HOME is set, so JCCS has no global directory for the history
  jccs: error: No history: neither JCCS_GLOBAL_DIR nor HOME is set, so JCCS has no global directory for the history.
  hint: Set JCCS_GLOBAL_DIR to an absolute path.
  ```
- `projects-3/` holds one snapshot per project, the last full `jccs check`, read by `jccs stats`. The 2.x files
  `history.sqlite` and `projects/` stay in the folder and are never read since 3.0.0. See
  [Files of the global folder](../guides/history.md#files-of-the-global-folder).
- `presets/` holds the presets you write for `jccs init --preset <name>`. See
  [Preset format](preset-format.md).

See [Follow your progress with the history](../guides/history.md).

## Updates

Read by `jccs update`, by `jccs doctor` for `install.update`, and since 3.8.0 by the daily update check that any
command run in a terminal can start (see
[Get told about new releases](../guides/updating.md#get-told-about-new-releases)).

| Variable                                | Value                                  | Used for                                                  | Default                             |
|-----------------------------------------|----------------------------------------|-----------------------------------------------------------|-------------------------------------|
| `XDG_STATE_HOME`                        | Absolute directory                     | Update state: channel, pin, backup, update notice file    | `$HOME/.local/state`                |
| `HOME`                                  | Directory                              | Update state when `XDG_STATE_HOME` is not set or relative | Home of the user                    |
| `GITHUB_TOKEN`                          | **GitHub** token                       | Higher API rate limit for release installs                | Not set                             |
| `JCCS_GITHUB_API_URL`                   | `https://`, `http://` or `file://` URL | Release list of release installs                          | `https://api.github.com`            |
| `JCCS_PYPI_URL`                         | Same                                   | Release list of PyPI installs                             | `https://pypi.org/pypi`             |
| `JCCS_GITHUB_RAW_URL`                   | Same                                   | `CHANGELOG.md` for `--notes`                              | `https://raw.githubusercontent.com` |
| `https_proxy`, `http_proxy`, `no_proxy` | Proxy URLs, host list                  | Every download                                            | Not set                             |
| `JCCS_NO_UPDATE_CHECK`                  | `1`                                    | No daily check, no question, no notice line (3.8.0)       | Not set                             |
| `CI`                                    | Any non-empty value                    | No daily check, no question, no notice line (3.8.0)       | Set by CI services                  |

- The state file is `<state directory>/jccs/update.json`; backups for `--rollback` go to
  `<state directory>/jccs/backups/`.
- The update notice file is `<state directory>/jccs/update-notice`. The block of your shell start-up files and the
  prompt snippets read it with `${XDG_STATE_HOME:-$HOME/.local/state}`: set `XDG_STATE_HOME` the same way for your
  shell and for `jccs`.
- `JCCS_NO_UPDATE_CHECK` turns the daily check off for the commands that see it; only the value `1` counts. The
  commands `jccs ui` runs for you get it. `jccs update --check` ignores it. The setting that lasts is
  `[update] check = false` in the [global configuration file](configuration-file.md#update).
- `GITHUB_TOKEN` is sent only to the `JCCS_GITHUB_API_URL` host, only over `https://`, and is never printed.
- The `JCCS_*_URL` variables point **JCCS** to a mirror or a local copy. Any other scheme stops `jccs update` with
  exit code `4`: `jccs: error: JCCS_GITHUB_API_URL must be an http(s) or file URL.`
- A git checkout lists its releases with `git ls-remote` on its `origin` remote, not through these URLs.
- The proxy variables are read by the **Python** standard library.

## Doctor

Read by `jccs doctor` (since 2.2.0), besides `JCCS_GLOBAL_DIR`, `HOME`, the update variables above and `PATH`.

| Variable                     | Value           | Used for                                                                                  | Default              |
|------------------------------|-----------------|-------------------------------------------------------------------------------------------|----------------------|
| `SHELL`                      | Path of a shell | Your shell: a missing completion file is a `warning` for it only                          | Not set              |
| `XDG_DATA_HOME`              | Directory       | **Bash** completion file `bash-completion/completions/jccs` under it                      | `$HOME/.local/share` |
| `XDG_CONFIG_HOME`            | Directory       | **fish** completion file and `fish/config.fish` under it                                  | `$HOME/.config`      |
| `ZDOTDIR`                    | Directory       | **Zsh** completion file `.zfunc/_jccs` and `.zshrc` under it                              | `$HOME`              |
| `LC_ALL`, `LC_CTYPE`, `LANG` | Locale          | `environment.encoding`: the first one set names no other character set than UTF-8 (3.6.0) | Not set              |
| `TERM`                       | Terminal type   | `environment.terminal`: empty or `dumb` cannot draw `jccs ui` (since 3.6.0)               | Not set              |

- `PATH` tells `install.path` which `jccs` comes first, `install.launchers`, `install.interpreters` and
  `install.checkout` every `jccs` on it, and `integrations.git`, `integrations.notify` and `integrations.pre_commit`
  where `git`, `notify-send` or `gdbus`, and `pre-commit` are.
- `PIPX_HOME` and `PIPX_BIN_DIR` (default `~/.local/share/pipx` and `~/.local/bin`) tell `install.pipx` where the
  **pipx** environment of **JCCS** and its `jccs` link are, and `install.pipx_path` which folder must be on `PATH`.
- `HOME`, `JCCS_GLOBAL_DIR`, `JCCS_ADDON_PATH` and `JCCS_DISABLE_ADDONS` are checked by the `environment` group
  (since 3.6.0); `DBUS_SESSION_BUS_ADDRESS` and `XDG_RUNTIME_DIR` tell `integrations.notify` whether a desktop session
  runs.
- A locale without a character set, such as `C` or `POSIX`, is accepted: `jccs doctor` then reads the encoding of
  the output only. `LC_ALL=C` gives `ok  encoding  UTF-8 (C)`; `LANG=fr_FR.ISO-8859-1` gives a `warning`.
- `jccs doctor` only reads these files. Since 3.8.0, `--fix` edits a shell start-up file only for the update notice
  block, after a question and a backup. See [Doctor](../guides/doctor.md).

## Init

Read by `jccs init` (since 2.2.0), besides `PATH` for `git`.

| Variable          | Value              | Used for                                                                     | Default              |
|-------------------|--------------------|------------------------------------------------------------------------------|----------------------|
| `JCCS_GLOBAL_DIR` | Absolute directory | Your presets, in its `presets/` folder                                       | `$HOME/.JCCS-global` |
| `HOME`            | Directory          | Global folder, completion paths, start-up files, `~` in the printed paths    | Home of the user     |
| `SHELL`           | Path of a shell    | Shell of `init --install-completion` and `--install-prompt`: `bash`, `zsh` or `fish`              | Not set              |
| `XDG_DATA_HOME`   | Directory          | **Bash** completion file `bash-completion/completions/jccs` under it         | `$HOME/.local/share` |
| `XDG_CONFIG_HOME` | Directory          | **fish** completion file `fish/completions/jccs.fish` and `fish/config.fish` | `$HOME/.config`      |
| `ZDOTDIR`         | Directory          | **Zsh** completion file `.zfunc/_jccs` and `.zshrc` under it                 | `$HOME`              |

- Without a supported `SHELL`, or without `HOME`, `jccs init --install-completion` stops with exit code `4`;
  `--install-prompt` prints the list of shells instead:

  ```text
  jccs: error: Cannot install the completion: no supported shell (SHELL=).
  hint: Write it by hand: jccs --completion <bash|zsh|fish> > <file>
  ```

- `jccs init` reads the start-up file of your shell to skip a completion or prompt it already loads. It writes the
  start-up files for the update notice only (since 3.8.0): `--install-update-notice` adds the block for `SHELL` and
  for every **Bash**, **Zsh** or **fish** found on `PATH`. See [Set up a project](../guides/init.md#update-notice).

## Watch

Read by `jccs watch --notify` (since 2.2.0), besides `PATH` to find `notify-send` or `gdbus`, and `JCCS_GLOBAL_DIR`
and `HOME` for the global `config.ini`.

| Variable                   | Value       | Used for                                                        | Default            |
|----------------------------|-------------|-----------------------------------------------------------------|--------------------|
| `DBUS_SESSION_BUS_ADDRESS` | Bus address | The D-Bus session bus of your desktop                           | Set by the desktop |
| `XDG_RUNTIME_DIR`          | Directory   | Session bus `$XDG_RUNTIME_DIR/bus`, when the address is not set | Set by the system  |

Without both, `jccs watch --notify` prints `jccs: warning: --notify: no D-Bus session bus; notifications disabled`
and runs without notifications.

Set by `jccs watch` for the command of `--on-change`, which also gets the environment of `jccs watch`:

| Variable       | Value                                                      |
|----------------|------------------------------------------------------------|
| `JCCS_EXIT`    | Exit code `jccs check` would give for the run: `0` or `84` |
| `JCCS_COUNTED` | Findings that count toward failure                         |
| `JCCS_NEW`     | Shown findings new since the previous run                  |
| `JCCS_FIXED`   | Shown findings gone since the previous run                 |

See [Run a command after each check](../guides/watch.md#run-a-command-after-each-check).

## Terminal UI

Read by [`jccs ui`](../guides/ui.md) (since 2.2.0), besides the variables of the commands it runs.

| Variable                   | Value              | Used for                                                                   | Default              |
|----------------------------|--------------------|----------------------------------------------------------------------------|----------------------|
| `TERM`                     | Terminal type      | Unset or `dumb` stops `jccs ui` with exit code `2`; `linux` draws ASCII symbols | Set by the terminal  |
| `NO_COLOR`, `JCCS_NO_COLOR` | Any, even empty   | Monochrome UI, no animations                                               | Not set              |
| `VISUAL`, `EDITOR`         | Editor command     | `o` and `e`: open a file at the line, `VISUAL` first                       | Not set              |
| `JCCS_GLOBAL_DIR`          | Absolute directory | `config.ini` (`[ui]`), `ui/state.json`, `ui/console-history`, `logs/` for crash logs | `$HOME/.JCCS-global` |

The live hook of the **Live** tab gets the same `JCCS_EXIT`, `JCCS_COUNTED`, `JCCS_NEW` and `JCCS_FIXED` variables as
the `--on-change` command of [Watch](#watch).

## Addons

Read by every command that loads or lists addons: `jccs check`, `jccs watch`, `jccs rule`, `jccs explain` and
`jccs addons`. Since 3.0.0. See [Use addons](../guides/addons.md).

| Variable              | Value                      | Effect                                              | Default |
|-----------------------|----------------------------|-----------------------------------------------------|---------|
| `JCCS_DISABLE_ADDONS` | `1`, `true`, `yes`         | No addon is loaded, as with `--no-addons`           | Not set |
| `JCCS_ADDON_PATH`     | Directories, `:`-separated | Addons in development, found as if installed        | Not set |

- **`JCCS_DISABLE_ADDONS`:** only the vanilla languages `c` and `make` are checked, and `jccs check` warns about
  the files left out: `jccs: warning: addons are disabled (JCCS_DISABLE_ADDONS): the files of the addon(s) python are
  not checked`. Any value turns addons off,
  except an empty one and `0`, `false`, `no` or `off`, in any case. `jccs ui --no-addons` sets it to `1` for every
  command the UI runs.
- **`JCCS_ADDON_PATH`:** each directory holds the `pyproject.toml` of an addon, with its
  `[project.entry-points."jccs.addons"]` table. A relative directory starts from the working directory. An addon
  found there wins over an installed addon of the same name and is listed with the source `path`. It is meant for
  addon authors: unset it to check a project with the installed addons only.

## Git and Python

| Variable                                    | Effect                                                                                                                |
|---------------------------------------------|-----------------------------------------------------------------------------------------------------------------------|
| `PATH`                                      | Where `git` is found, for `use_gitignore`, `--changed-only`, `jccs update`, `jccs info --check-env` and `jccs doctor` |
| `GIT_*`                                     | Removed from the environment of every git call **JCCS** makes                                                         |
| `LC_ALL`                                    | Forced to `C` for git calls, so messages are stable                                                                   |
| `PYTHONPATH`, `PYTHONHOME`, other `PYTHON*` | Ignored: the `jccs` launcher runs **Python** in isolated mode (`-I`)                                                  |
| `JARBIN_CONSOLE_NO_BANNER`                  | Set to `1` by **JCCS** for its console library; not meant to be changed                                               |

Git calls also get `GIT_OPTIONAL_LOCKS=0` and `GIT_TERMINAL_PROMPT=0`: **JCCS** never takes optional locks in your
repository and git never waits for a password.

## See also

- [Global flags](cli/global.md): `--no-color` and the other flags of every command
- [GitHub Actions](../integrations/ci-github.md): a workflow that uses the job summary and outputs
- [Update JCCS](../guides/updating.md): channels, pins and rollback
- [Exit codes](exit-codes.md): what an internal error returns
- [Use addons](../guides/addons.md): enable, inspect and turn off addons
