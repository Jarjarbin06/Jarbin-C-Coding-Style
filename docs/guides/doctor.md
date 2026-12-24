# Check your setup

[Documentation](../README.md) › Guides › Doctor

Check the installation of **JCCS**, your shell completion files, the project, the global folder and the tools
**JCCS** relies on, with `jccs doctor` (since 2.2.0). Use it when something does not work as expected, and
repair the safe cases with `--fix`.

## Contents

- [When to run it](#when-to-run-it)
- [Read the output](#read-the-output)
- [What each group checks](#what-each-group-checks)
- [Repair with fix](#repair-with-fix)
- [Run only some checks](#run-only-some-checks)
- [Use the JSON output](#use-the-json-output)
- [Exit codes](#exit-codes)
- [Troubleshooting](#troubleshooting)
- [See also](#see-also)

## When to run it

- **After an installation or an update:** to see that Python, the pinned dependencies and the built-in rulesets
  load.
- **When completion misbehaves:** `jccs doctor` finds completion scripts saved by another version.
- **When a project acts strangely:** an invalid `.JCCS/jccs.ini`, a corrupt result cache, local state that git
  does not ignore.
- **When the history fails:** a corrupt `~/.JCCS-global/history-3.sqlite` or snapshot.
- **Before you report a bug:** paste the output, or the [JSON output](#use-the-json-output), in the report.

Without `--fix`, `jccs doctor` only reads: it writes no file, creates no folder, and needs no recorded check.

## Read the output

Run it from any folder of a project:

```bash
jccs doctor
```

The output looks like this:

```text
jccs doctor  JCCS 3.10.0  /home/user/project

install
  ok       python                3.12.16 (>= 3.12 required)
  ok       dependencies          5 pinned packages
  ok       rules                 126 built-in rules of 4 rulesets load
  ok       method                git
  ok       path                  /home/user/.local/bin/jccs
  ok       launchers             ~/.local/bin/jccs (launcher)
  ok       interpreters          1 jccs with an existing interpreter
  ok       checkout              1 checkout launcher with a usable checkout
  skipped  update                offline
  ok       update_notice         no update notice
  ok       ui                    textual 8.2.8 installed
environment
  ok       home                  /home/user
  ok       global_dir            JCCS_GLOBAL_DIR unset (~/.JCCS-global)
  ok       encoding              UTF-8 (en_GB.UTF-8)
  ok       addons                JCCS_ADDON_PATH and JCCS_DISABLE_ADDONS unset
  skipped  terminal              not a terminal
shell
  warning  completion.bash       /etc/bash_completion.d/jccs: stale, generated with other addons
           fix: jccs --completion bash > /etc/bash_completion.d/jccs
  error    completion.zsh        ~/.zfunc/_jccs: old script, file name completion fails
           fix: jccs --completion zsh > ~/.zfunc/_jccs && rm -f ~/.zcompdump*   (jccs doctor --fix)
  skipped  completion.fish       not installed
  ok       prompt                not installed (optional)
  ok       update_notice         not in the start-up files ([update] notice = not set, asked once)
project
  ok       directory             /home/user/project/.JCCS
  ok       writable              /home/user/project/.JCCS writable
  ok       config                .JCCS/jccs.ini valid
  ok       schema                schema 5
  ok       rules                 no custom rules
  warning  cache                 ~/project/.JCCS/cache/cache.sqlite: corrupt (file is not a database)
           fix: moved aside by jccs doctor --fix; the next check rebuilds it
  ok       journal               0 fix journals
  ok       hooks                 none (optional)
  skipped  hook_languages        no JCCS hook
  warning  gitignore             not ignored by git: .JCCS/status, .JCCS/cache/, .JCCS/logs/, .JCCS/fix-journal/
           fix: add them to .JCCS/.gitignore   (jccs doctor --fix)
global
  warning  directory             ~/.JCCS-global: mode 755, other users can read it
           fix: chmod 700 ~/.JCCS-global   (jccs doctor --fix)
  ok       config                no config.ini (built-in defaults)
  ok       history               32 runs, healthy
  ok       history_old           no older history store
  ok       projects              6 project files
  ok       backups               0.0 MiB of --clean-all backups
integrations
  ok       git                   /usr/bin/git
  ok       notify                notify-send
  skipped  pre_commit            no pre-commit entry jccs-check
  skipped  action                no workflow uses the JCCS action
addons
  ok       python.manifest       jccs-python 1.4.0 (installed)
  ok       python.api            API 1.2
  ok       python.startup        manifest imported in 0 ms
  ok       python.requires       needs jarbin-c-coding-style<4,>=3.5
  ok       python.copies         one copy
...
  ok       project               the project enables no addon

Summary: 46 ok, 4 warning, 1 error, 6 skipped. 4 problems can be repaired with jccs doctor --fix.
```

This run used `--offline`, so the update check is `skipped`. The first line names the **JCCS** version and the
project root, or `(not inside a project)`. Then each group lists its checks, one per line: the status, the name of
the check and a message.

| Status    | Meaning                                                         | Exit code |
|-----------|-----------------------------------------------------------------|-----------|
| `ok`      | Nothing to do, including an optional part that is not installed | No change |
| `warning` | Worth a look: **JCCS** works, but something is stale or unusual | No change |
| `error`   | Broken: a command of **JCCS** fails because of it               | `4`       |
| `skipped` | Not checked: not relevant here, or a check it depends on failed | No change |

- **fix line:** under each `warning` and `error`, `fix:` gives the command or the action that solves it.
- **`(jccs doctor --fix)`:** the problem is one that [`--fix`](#repair-with-fix) repairs for you.
- **`(jccs doctor --fix, asks first)`:** `--fix` can repair it too, but it runs an installer or edits a file you
  commit, so it [asks about it on its own](#repairs-after-a-question), in a terminal (since 3.6.0).
- **Summary:** the count of each status, the number of problems `--fix` can repair, then the number it repairs after
  a question each.

The status word is always written: the colours only repeat it. `--no-color` removes them.

## What each group checks

The checks run in this order. Every check has an ID, the group and the name joined by a dot (`shell.completion.zsh`),
used by the [JSON output](#use-the-json-output).

### Installation checks

| Check                   | Looks at                                             | Typical fix                                   |
|-------------------------|------------------------------------------------------|-----------------------------------------------|
| `install.python`        | Python version, error under the required minimum     | Install a newer Python, then reinstall        |
| `install.dependencies`  | Each pinned package installed at its pinned version  | Reinstall **JCCS** with its installer         |
| `install.rules`         | The built-in rulesets and their rules load           | Reinstall **JCCS**                            |
| `install.method`        | How **JCCS** was installed (`git`, `pipx`, ...)      | Reinstall with **pipx** or from a checkout    |
| `install.path`          | The `jccs` found first on `PATH` is the one running  | Fix the order of `PATH`, or add its directory |
| `install.launchers`     | One `jccs` on `PATH`, with the Python of **JCCS**    | Remove the extra copy, reinstall the other    |
| `install.interpreters`  | Each `jccs` on `PATH` names a Python that exists     | `pipx reinstall jarbin-c-coding-style`        |
| `install.checkout`      | A checkout launcher names a checkout and its `.venv` | `make install` in the checkout                |
| `install.pipx`          | The `jccs` link of a **pipx** install is in place    | `pipx reinstall jarbin-c-coding-style`        |
| `install.pipx_path`     | The command folder of **pipx** is on `PATH`          | `pipx ensurepath`                             |
| `install.update`        | A newer stable release exists                        | `jccs update`                                 |
| `install.update_notice` | The update notice file names a newer release         | `jccs doctor --fix` moves a stale one aside   |
| `install.ui`            | **Textual** at the version `jccs ui` is tested with  | The install command of the fix line           |

`install.launchers` and `install.pipx` find a second install that hides the first one, such as a `pip install --user`
next to **pipx**: each copy has its own packages, so `jccs ui` can miss **Textual** although you installed it.
`install.pipx` and `install.pipx_path` appear only when **JCCS** has a **pipx** environment. `install.interpreters`
is an `error` when a **Python** upgrade removed the interpreter of a `jccs` ("bad interpreter"), and
`install.checkout` when the launcher of `make install-bin` names a checkout or a `.venv` that is gone.
`install.ui` is `ok` without **Textual**, a `warning` with another version than the one `jccs ui` is tested with.

With a `pip install --user` copy in `~/.local/bin`, the lines read:

```text
  warning  launchers             ~/.local/bin/jccs runs /usr/bin/python3, not the Python of this JCCS (/home/user/.local/share/pipx/venvs/jarbin-c-coding-style/bin/python)
           fix: packages installed for one are missing in the other: run ~/.local/bin/jccs doctor, or reinstall JCCS with one installer
  warning  pipx                  the pipx environment of JCCS has no jccs link: ~/.local/bin/jccs is another file (pipx list: symlink missing)
           fix: remove the other jccs in ~/.local/bin if any, then run pipx reinstall jarbin-c-coding-style
```

`install.update` is the only check that uses the network. It gives up after 3 seconds, for the release page and for
`git ls-remote`, and a failure is a `warning`, never an `error`. Online, its line reads one of:

```text
  ok       update                3.10.0 is the latest release
  warning  update                <version> is available (running 3.4.0)
  warning  update                could not check for updates: git ls-remote failed: fatal: Could not read from remote repository
```

The fix line of the second one is `jccs update`, of the third one `retry later, or use --offline`. `--offline`
skips the check (see [Run only some checks](#run-only-some-checks)). Since 3.8.0, the release found is also recorded
for the [update notice](updating.md#get-told-about-new-releases), as the daily background check does.

### Environment checks

Since 3.6.0, the `environment` group checks the variables **JCCS** reads:

| Check                    | Looks at                                                               | Typical fix                          |
|--------------------------|------------------------------------------------------------------------|--------------------------------------|
| `environment.home`       | `HOME` is set to a writable folder, `error` otherwise                  | Set `HOME`                           |
| `environment.global_dir` | `JCCS_GLOBAL_DIR`, when set, is absolute and names a possible folder   | Point it to a folder, or unset it    |
| `environment.encoding`   | The output and the locale are **UTF-8**, `warning` otherwise           | `export LANG=C.UTF-8`                |
| `environment.addons`     | `JCCS_ADDON_PATH` and `JCCS_DISABLE_ADDONS` are unset                  | Unset them outside addon development |
| `environment.terminal`   | `TERM` can draw `jccs ui`; `skipped` when the output is not a terminal | Set `TERM`                           |

```text
environment
  ok       home                  /home/user
  ok       global_dir            JCCS_GLOBAL_DIR=/home/user/.JCCS-global
  ok       encoding              UTF-8 (C.UTF-8)
  ok       addons                JCCS_ADDON_PATH and JCCS_DISABLE_ADDONS unset
  skipped  terminal              not a terminal
```

`environment.addons` replaces `addons.path`, which the [JSON output](#use-the-json-output) still gives until 3.7.0.

### Shell checks

| Check                   | Looks at                                                    |
|-------------------------|-------------------------------------------------------------|
| `shell.completion.bash` | The **Bash** completion file                                |
| `shell.completion.zsh`  | The **Zsh** completion file                                 |
| `shell.completion.fish` | The **fish** completion file                                |
| `shell.prompt`          | Whether the start-up file of your shell loads `jccs prompt` |
| `shell.update_notice`   | The update notice block of your start-up files (3.8.0)      |

Each completion check takes the first file that exists among:

| Shell    | Files, in order                                                                                                                                           |
|----------|-----------------------------------------------------------------------------------------------------------------------------------------------------------|
| **Bash** | `${XDG_DATA_HOME:-~/.local/share}/bash-completion/completions/jccs`, `/usr/share/bash-completion/completions/jccs`, `/etc/bash_completion.d/jccs`         |
| **Zsh**  | `${ZDOTDIR:-~}/.zfunc/_jccs`, `~/.oh-my-zsh/custom/completions/_jccs`, `/usr/local/share/zsh/site-functions/_jccs`, `/usr/share/zsh/site-functions/_jccs` |
| **fish** | `${XDG_CONFIG_HOME:-~/.config}/fish/completions/jccs.fish`, `/usr/share/fish/vendor_completions.d/jccs.fish`                                              |

Then it compares the file with the script of the running version:

| File found                                             | Status    | Repaired by `--fix`      |
|--------------------------------------------------------|-----------|--------------------------|
| Same as `jccs --completion <shell>`                    | `ok`      | -                        |
| **Zsh** script of 2.1.0 or earlier (`emulate -L zsh`)  | `error`   | Yes, when it is writable |
| Script of another version of **JCCS**, or other addons | `warning` | Yes, when it is writable |
| A file that **JCCS** did not generate                  | `warning` | No                       |
| No file, the start-up file runs `jccs --completion`    | `ok`      | -                        |
| No file, and it is the shell of `$SHELL`               | `warning` | No                       |
| No file, another shell                                 | `skipped` | -                        |

The message names the case: `stale, generated by another version`, `stale, generated with other addons` (the
script lists the addons it completes, since 3.0.0) or `not generated by jccs (not repaired)`. **JCCS** recognises its
scripts by their header comment, which names `jccs --completion <shell>`.

The old **Zsh** script breaks file name completion: see
[Zsh completion error](../troubleshooting.md#zsh-completion-error). A file that **JCCS** did not generate is never
rewritten: it may be yours, or come from a package. The start-up files are `~/.bashrc`, `${ZDOTDIR:-~}/.zshrc` and
`${XDG_CONFIG_HOME:-~/.config}/fish/config.fish`.

`shell.prompt` is `ok` with or without the [shell prompt](../integrations/shell-prompt.md), which is optional. It is a
`warning` when the start-up file loads `jccs prompt` but no `jccs` is on `PATH`.

### Update notice checks

Since 3.8.0, two checks follow the [update notice](updating.md#get-told-about-new-releases):

| Check                   | Status    | Message                                                                   | Repaired by `--fix`   |
|-------------------------|-----------|---------------------------------------------------------------------------|-----------------------|
| `install.update_notice` | `ok`      | `no update notice`, or `<version> is available (running <version>)`       | -                     |
| `install.update_notice` | `warning` | `stale update notice: no newer release is known`                          | Yes: moved aside      |
| `shell.update_notice`   | `ok`      | `installed in <n> start-up file(s)`, or `not in the start-up files (...)` | -                     |
| `shell.update_notice`   | `warning` | `update notice missing from the start-up file of the login shell`         | Yes, after a question |
| `shell.update_notice`   | `warning` | `update notice <file>: block of another JCCS version`                     | Yes, after a question |
| `shell.update_notice`   | `warning` | `<file>: update notice block while [update] notice = <value>`             | Yes, after a question |
| `shell.update_notice`   | `warning` | `<file>: update notice block without its end marker`                      | No                    |

- **Stale file:** the notice file exists, but the update state knows no newer release, for example after an update
  made outside `jccs update`, or with a pinned version. `--fix` renames it `update-notice.corrupt-<time>`.
- **Block:** it must be in the start-up file of your login shell (`$SHELL`) when `[update] notice = shell`, and in no
  start-up file otherwise. The fix line is `jccs init --install-update-notice` or `jccs init --remove-update-notice`.
- **No end marker:** **JCCS** never removes a block it cannot delimit. The fix line tells you to delete the lines from
  `# >>> jccs update notice >>>` yourself, then to run `jccs init --install-update-notice`.

For example, with the block in `~/.bashrc` after you chose `notice = output`:

```text
  warning  update_notice         /home/user/.bashrc: update notice block while [update] notice = output
           fix: jccs init --remove-update-notice   (jccs doctor --fix, asks first)
```

### Project checks

The project checks run when the project root found from the current folder holds `.JCCS/` or `.git`, or when you
name it with `-r`. Elsewhere they are all `skipped` with `not inside a project`.

| Check                    | Looks at                                                                | Typical fix                             |
|--------------------------|-------------------------------------------------------------------------|-----------------------------------------|
| `project.directory`      | `.JCCS/` exists; when missing, the other project checks skip            | `jccs init`, `jccs check`, or `--fix`   |
| `project.writable`       | `.JCCS/`, `jccs.ini`, the cache and the status can be written           | `chmod u+w` on the paths named          |
| `project.config`         | `.JCCS/jccs.ini` is valid, rule selectors and rulesets too              | Fix the key named in the message        |
| `project.schema`         | `[jccs] version` is the current schema (`warning` older, `error` newer) | `jccs ui`, Project > Configuration, `U` |
| `project.rules`          | The custom rules of the project load; `error` otherwise                 | `jccs rule --validate <file>`           |
| `project.cache`          | The result cache opens, is not corrupt, and stays under 512 MiB         | `--fix`, or `jccs --clean`              |
| `project.journal`        | Every fix journal has a readable manifest                               | `--fix` moves the journal aside         |
| `project.hooks`          | A pre-commit entry `jccs-check` or a **JCCS** git hook, if any          | `ok` without one; `--fix` if outdated   |
| `project.hook_languages` | The languages the hook checks, against the files git tracks             | `[jccs] languages` of `jccs.ini`        |
| `project.gitignore`      | Git ignores the cache, logs, fix journals and status                    | `--fix` adds the lines                  |

Outside a git work tree, `project.gitignore` is `skipped`, and so is `project.hooks` unless `.pre-commit-config.yaml`
holds the entry. With that entry, `project.hooks` is a `warning` when its `rev:` is older than **JCCS**, or when
`pre-commit install` was not run in the repository.

`project.hook_languages` runs only with a **JCCS** hook. It lists the languages the hook checks with their tracked
files (`the hook checks c (40 files), python (512 files)`), and warns when `[jccs] languages` names a language
without a tracked file, or leaves out tracked files of a loaded language. It never runs a check: a hook that fails on
code that does not follow the rules of a checked language is still `ok`. `project.gitignore` asks
`git check-ignore` about `.JCCS/status`, `.JCCS/cache/`, `.JCCS/logs/` and `.JCCS/fix-journal/`, so an entry in the
root `.gitignore` counts too.

The fix line of a missing `.JCCS/` reads `jccs init (or jccs check, which creates it with the defaults)`:
[`jccs init`](init.md) creates it from a preset and can add a hook and the completion, while `jccs check` and `--fix`
create it with the built-in defaults.

### Global folder checks

The global folder is `~/.JCCS-global`, or the folder named by `JCCS_GLOBAL_DIR`. `jccs doctor` never creates it.

| Check                | Looks at                                                                          | Typical fix                           |
|----------------------|-----------------------------------------------------------------------------------|---------------------------------------|
| `global.directory`   | It is writable (`error` otherwise) and private: mode `700`                        | `chmod 700`, or `--fix`               |
| `global.config`      | `config.ini` is valid; `error` otherwise                                          | Fix the key named in the message      |
| `global.history`     | `history-3.sqlite` opens, is not corrupt, not from a newer **JCCS**, and writable | `--fix`                               |
| `global.history_old` | No history store of an older **JCCS** is left (`history.sqlite`...)               | Delete them by hand                   |
| `global.projects`    | Every snapshot `projects-3/<id>.json` is valid JSON                               | `--fix` moves them aside              |
| `global.backups`     | The `--clean-all` backups stay under 256 MiB                                      | `jccs --clean-backups <project\|all>` |

Before the first recorded `jccs check`, the folder does not exist: `global.directory` is `ok` with
`not created yet`, and the other global checks are `skipped`.

### Integration checks

| Check                     | Looks at                                                                 | Typical fix                        |
|---------------------------|--------------------------------------------------------------------------|------------------------------------|
| `integrations.git`        | A `git` command on `PATH`                                                | Install git                        |
| `integrations.notify`     | `notify-send` or `gdbus` in a desktop session, for `watch --notify`      | Install libnotify                  |
| `integrations.pre_commit` | A `pre-commit` command, when `.pre-commit-config.yaml` runs `jccs-check` | Install pre-commit                 |
| `integrations.action`     | The workflows use the **JCCS** action at this version or newer           | Change the `@v` of the lines named |

Without git, `.gitignore` support, `--changed-only` and git hooks do not work, so the check is a `warning`.
`integrations.notify` is a `warning` only when `[watch] notify = true` in the project; otherwise the notifications
are optional and the check is `ok`.

### Addon checks

Since 3.0.0, the `addons` group checks every installed [addon](addons.md) and the addons your project enables.
Without any addon installed or enabled, it is a single line: `ok  project  no addon installed or enabled`.

| Check                    | Looks at                                                                 | Typical fix                           |
|--------------------------|--------------------------------------------------------------------------|---------------------------------------|
| `addons.<name>.manifest` | The manifest of the addon imports and is valid                           | Update or uninstall the addon         |
| `addons.<name>.api`      | The addon targets the API of this **JCCS**                               | Update the addon or **JCCS**          |
| `addons.<name>.startup`  | The manifest imports in less than 50 ms, `warning` otherwise             | Report it to the addon authors        |
| `addons.<name>.requires` | Its `jarbin-c-coding-style` range holds this **JCCS** (installed addons) | Install the version made for **JCCS** |
| `addons.<name>.copies`   | One distribution of the addon in the **Python** of **JCCS**              | Uninstall the extra copy              |
| `addons.project`         | Every addon of `[addons] enable` is installed, in its version range      | The install command of the fix line   |

For a project that enables `python>=1.0, ghost` with only `python` installed:

```bash
jccs doctor --offline --only addons
```

```text
addons
  ok       python.manifest       jccs-python 1.4.0 (installed)
  ok       python.api            API 1.2
  ok       python.startup        manifest imported in 0 ms
  ok       python.requires       needs jarbin-c-coding-style<4,>=3.5
  ok       python.copies         one copy
...
  error    project               ghost: not installed
           fix: uv pip install --python /home/user/Jarbin-C-Coding-Style/.venv/bin/python jccs-ghost   (jccs doctor --fix, asks first)

Summary: 15 ok, 0 warning, 1 error, 0 skipped. 1 more after a question each (jccs doctor --fix, in a terminal).
```

An addon installed from a source folder of `JCCS_ADDON_PATH` reads `(path)` after its version, and its `requires`
check is `skipped`: it has no distribution metadata.

Since 3.6.0, `JCCS_ADDON_PATH` is checked by `environment.addons`.

The install command of the fix line follows the install method of **JCCS**. With `JCCS_DISABLE_ADDONS=1`, the
`manifest`, `api` and `startup` checks of each addon are `skipped` with `disabled (JCCS_DISABLE_ADDONS)`, and no addon
code runs; `requires` and `copies` still read the installed metadata, and `environment.addons` is a `warning`.

## Repair with fix

`--fix` runs the checks, lists the repairs on standard error, asks for a confirmation, applies them, then runs the
checks again. The output and the exit code come from the second run. Since 3.6.0, the repairs that run an installer
or edit a file you commit come after, with [one question each](#repairs-after-a-question).

```bash
jccs doctor --fix
```

On the example above, the start of the output looks like this:

```text
repair: regenerate ~/.zfunc/_jccs
repair: move ~/project/.JCCS/cache/cache.sqlite aside
repair: update .JCCS/.gitignore
repair: chmod 700 ~/.JCCS-global
Apply 4 repairs? [y/N] y
jccs doctor  JCCS 3.10.0  /home/user/project
...
  ok       completion.zsh        ~/.zfunc/_jccs: current
...
Summary: 50 ok, 2 warning, 0 error, 5 skipped.
```

The **Bash** file is still a `warning`: it is not writable by you, so it is not repaired. In a terminal, the second
run also checks `environment.terminal`, here a `warning` because `TERM` is not set.

### What it repairs

| Check                      | Repair                                                                                                           |
|----------------------------|------------------------------------------------------------------------------------------------------------------|
| `shell.completion.<shell>` | Writes the script of the running version over a stale script of **JCCS**                                         |
| `project.directory`        | Creates `.JCCS/`, as `jccs check` does                                                                           |
| `project.cache`            | Moves a corrupt cache aside; compacts one over 512 MiB (old entries pruned)                                      |
| `project.journal`          | Moves a journal with an unreadable manifest aside                                                                |
| `project.hooks`            | Rewrites a **JCCS** git hook that differs from the one `jccs init` writes now                                    |
| `project.gitignore`        | Adds the missing lines to `.JCCS/.gitignore` (never to the root `.gitignore`)                                    |
| `global.directory`         | Sets the mode of the global folder to `700`                                                                      |
| `global.history`           | Moves a corrupt history aside; makes a read-only history yours, with its `-wal` and `-shm` files, writable again |
| `global.projects`          | Moves the unreadable snapshots aside                                                                             |
| `install.update_notice`    | Moves a stale update notice file aside (since 3.8.0)                                                             |

A file moved aside is renamed `<name>.corrupt-<time>` in its folder, with the UTC time as `YYYYMMDDTHHMMSSZ`
(`cache.sqlite.corrupt-20261208T111945Z`). You can still inspect it, or delete it yourself. A rewritten git hook is
first copied to `pre-commit.bak-<time>`. A hook that **JCCS** did not write reads `git hook not written by jccs (not
checked)` and is never touched.

After a **Zsh** script is regenerated, open a new terminal, or run `exec zsh`: a running shell keeps the old script.
`--fix` does not delete `~/.zcompdump*`.

### Repairs after a question

Since 3.6.0, some problems are repaired by running the installer of **JCCS**, or by editing a file of the project
that you commit, or, since 3.8.0, a shell start-up file. `--fix` asks about each of them on its own, after the other
repairs, with the command it runs:

```text
repair: move ~/project/.JCCS/cache/cache.sqlite aside
Apply 1 repair? [y/N] y
Run uv sync (in ~/Jarbin-C-Coding-Style)? [y/N] y
Set rev: v3.10.0 for jccs-check in .pre-commit-config.yaml (backup .bak-<time>)? [y/N] n
skipped: set rev: v3.10.0 for jccs-check in .pre-commit-config.yaml (backup .bak-<time>)
```

| Check                                       | Repair after a question                                                                   |
|---------------------------------------------|-------------------------------------------------------------------------------------------|
| `install.dependencies`, `install.rules`     | Reinstalls **JCCS** with its installer                                                    |
| `install.ui`                                | Installs **Textual** at the version `jccs ui` is tested with, next to **JCCS**            |
| `install.launchers`                         | Moves aside the launchers of another checkout that hide this one                          |
| `install.interpreters`                      | `pipx reinstall jarbin-c-coding-style` when only the **pipx** link names a missing Python |
| `install.checkout`                          | Moves aside a launcher whose checkout is gone, or runs `make install` in the checkout     |
| `install.pipx`                              | Moves aside the file that takes the place of the **pipx** link, then reinstalls with pipx |
| `shell.update_notice`                       | Writes, rewrites or removes the update notice block of the start-up files, after a backup |
| `project.schema`                            | Sets `[jccs] version` of `.JCCS/jccs.ini` to the current schema, after a backup           |
| `project.hooks`                             | Sets the `rev:` of the `jccs-check` entry of `.pre-commit-config.yaml`, after a backup    |
| `addons.project`                            | Installs the one addon that is missing or out of range, with the installer of **JCCS**    |
| `addons.<name>.manifest`, `api`, `requires` | Installs the addon again with the installer of **JCCS**                                   |

The installer is the one of **JCCS**: `uv sync` or `uv pip install` in a checkout, `pipx reinstall` or
`pipx inject --force` for **pipx**, `uv tool install` for **uv**, `python -m pip` for **pip**. Each one runs with a
5-minute limit, and its output is shown. A file edited is first copied to `<name>.bak-<time>`. When the installer of
**JCCS** is unknown, the problem keeps its fix line and no repair is offered.

These repairs never run without your answer:

- `-y` answers only the first question: it never answers a repair of this kind.
- Without a terminal, as in a script or a pipeline, each one is listed and not run:

  ```text
  needs a terminal: run uv sync (in ~/Jarbin-C-Coding-Style) (run jccs doctor --fix in a terminal to be asked)
  ```

- `--no-install` does not offer them at all, for CI and scripts:

  ```bash
  jccs doctor --fix -y --no-install
  ```

  ```text
  not offered (--no-install): run uv sync (in ~/Jarbin-C-Coding-Style)
  ```

### What it never does

- It never installs, upgrades or removes a package without a question of its own: run `jccs update` to upgrade.
- It never removes a copy of **JCCS** installed by another installer (a `pip install --user` copy): the fix line
  names it, and you remove it.
- It never edits a shell start-up file (`~/.bashrc`, `~/.zshrc`, `config.fish`) without a question, and then only the
  update notice block of **JCCS**, after a backup.
- It never writes a git hook that **JCCS** did not write.
- It never deletes a file: it moves corrupt files aside, and backs up the files it edits.
- It never touches the network beyond the update check and the installers you accept.

### Confirm or skip the question

The question `Apply N repairs? [y/N]` is written on standard error. Answer `y` or `yes` to apply them; any other
answer prints `Nothing repaired.`, keeps the files as they are, and prints the results of the first run.

`-y` (`--yes`) applies the repairs without the question. It needs `--fix`. It does not answer the
[repairs after a question](#repairs-after-a-question). Without a terminal to ask, as in a script or a pipeline,
`--fix` stops with exit code `2` unless you add `-y`:

```bash
jccs doctor --fix -y
```

When there is nothing to repair, `--fix` prints `Nothing to repair.` and the results. A repair that fails prints
`repair failed: <action>: <reason>`; the other repairs still run. For an installer, the reason is its exit status and
the last line of its output, or `timed out after 300 s`.

### The repair log

Each `--fix` that applies repairs writes a log in the global folder: `~/.JCCS-global/logs/doctor-<time>.log`, with
the UTC time. One line per repair gives its result (`done` or `failed`), the check ID, the action and the reason of a
failure:

```text
done  shell.completion.zsh  regenerate ~/.zfunc/_jccs
done  project.cache  move ~/project/.JCCS/cache/cache.sqlite aside
done  project.gitignore  update .JCCS/.gitignore
done  global.directory  chmod 700 ~/.JCCS-global
```

A repair accepted after a question adds its line too, such as
`done  install.dependencies  run uv sync (in ~/Jarbin-C-Coding-Style)`.

The log is best effort: without a global folder, or when it cannot be written, there is none.

## Run only some checks

| Flag             | Effect                                                                                                 |
|------------------|--------------------------------------------------------------------------------------------------------|
| `--only <group>` | Runs only this group: `install`, `environment`, `shell`, `project`, `global`, `integrations`, `addons` |
| `--offline`      | Skips `install.update`, the only check that uses the network                                           |
| `-r <path>`      | Looks for the project from `<path>`, and runs the project checks there                                 |

`--only` can be given several times; the groups add up and keep their usual order:

```bash
jccs doctor --offline --only shell --only project
```

Outside a project, the project checks are skipped:

```text
jccs doctor  JCCS 3.10.0  (not inside a project)

shell
  warning  completion.bash       /etc/bash_completion.d/jccs: stale, generated with other addons
           fix: jccs --completion bash > /etc/bash_completion.d/jccs
  ok       completion.zsh        ~/.zfunc/_jccs: current
  skipped  completion.fish       not installed
  ok       prompt                not installed (optional)
project
  skipped  directory             not inside a project
  skipped  writable              not inside a project
  skipped  config                not inside a project
  skipped  schema                not inside a project
  skipped  rules                 not inside a project
  skipped  cache                 not inside a project
  skipped  journal               not inside a project
  skipped  hooks                 not inside a project
  skipped  hook_languages        not inside a project
  skipped  gitignore             not inside a project

Summary: 2 ok, 1 warning, 0 error, 11 skipped.
```

## Use the JSON output

`--json` prints one JSON object instead of the text. With `--fix`, the `repair:` lines and the question still go to
standard error.

```bash
jccs doctor --offline --only global --json
```

```json
{
  "schema_version": 3,
  "jccs_version": "3.10.0",
  "root": "/home/user/project",
  "offline": true,
  "groups": [
    "global"
  ],
  "checks": [
    {
      "id": "global.directory",
      "group": "global",
      "status": "warning",
      "message": "~/.JCCS-global: mode 755, other users can read it",
      "hint": "chmod 700 ~/.JCCS-global",
      "fixable": true,
      "level": "auto",
      "details": {
        "path": "/home/user/.JCCS-global"
      }
    },
    {
      "id": "global.config",
      "group": "global",
      "status": "ok",
      "message": "no config.ini (built-in defaults)",
      "hint": null,
      "fixable": false,
      "level": null,
      "details": {}
    },
    ...
  ],
  "summary": {
    "ok": 5,
    "warning": 1,
    "error": 0,
    "skipped": 0,
    "fixable": 1,
    "confirm": 0
  },
  "repairs": []
}
```

| Field            | Content                                                                                                     |
|------------------|-------------------------------------------------------------------------------------------------------------|
| `schema_version` | Always `3`                                                                                                  |
| `jccs_version`   | Version of **JCCS**                                                                                         |
| `root`           | Project root, or `null` outside a project                                                                   |
| `offline`        | Whether `--offline` was given                                                                               |
| `groups`         | Groups that ran, in order                                                                                   |
| `checks`         | One object per check: `id`, `group`, `status`, `message`, `hint` (or `null`), `fixable`, `level`, `details` |
| `summary`        | Count of each status, `fixable`: the problems `--fix` can repair, `confirm`: those it asks about one by one |
| `repairs`        | With `--fix`: `id`, `action`, `result` (`done` or `failed`) and `message` of each repair                    |

Since 3.0.0, `schema_version` is `2`: the `addons` group and the checks of the selectors and rulesets of the
project are new, and the messages name rules by qualified ID.

Since 3.6.0, `schema_version` is `3`:

- **`level`:** how a problem is repaired: `auto` (`--fix` repairs it, as `fixable` says), `confirm` (`--fix` repairs
  it [after a question of its own](#repairs-after-a-question)), `hint` (you act from the hint), or `null` for `ok`
  and `skipped`. `summary.confirm` counts the `confirm` problems.
- **New group and checks:** the `environment` group and the checks of this page marked since 3.6.0.
- **`addons.path`:** replaced by `environment.addons`. Until 3.7.0, the output also holds a copy of it under the old
  ID, with `"deprecated": "environment.addons"`.

`details` holds free values for scripts, such as `path`, `count` or `runs`; its keys depend on the check. With
`--fix`, `checks` and `summary` come from the second run. Select a check with **jq**, for example:

```bash
jccs doctor --offline --json | jq -r '.checks[] | select(.status == "error") | .id'
```

Since 3.9.0, a JSON Schema of this output ships with **JCCS**: `sources/outputs/json/doctor.schema.json`, next to the
schema of the `check` report (in a checkout, or under the `sources` package of an installation).

## Exit codes

| Exit code | Meaning                                                           |
|----------:|-------------------------------------------------------------------|
| `0`       | No check is an `error`; warnings do not change the exit code      |
| `1`       | Internal error in **JCCS**                                        |
| `2`       | Bad command line                                                  |
| `4`       | At least one check is an `error` (after the repairs with `--fix`) |
| `130`     | Interrupted (<kbd>Ctrl</kbd>+<kbd>C</kbd>)                        |

Exit code `2` covers `-y` or `--no-install` without `--fix`, an unknown `--only` group, a `-r` path that is not a
directory, and `--fix` without a terminal and without `-y` when there are repairs to confirm.

## Troubleshooting

| Message or problem                                  | Cause and fix                                                      |
|-----------------------------------------------------|--------------------------------------------------------------------|
| `--fix needs a terminal to confirm.`                | No terminal to ask: add `-y` to repair without a question          |
| `Flag '-y' requires '--fix'.`                       | `-y` only skips the question of `--fix`: add `--fix`               |
| `needs a terminal: <action> ...`                    | A repair that asks first: run `jccs doctor --fix` in a terminal    |
| `repair failed: run <command> ...: exited with 1`   | The installer failed: read its output above, fix, run it again     |
| `Invalid value 'nope' for <group> of '--only': ...` | Use a group of the hint, such as `shell` or `project`              |
| `'/home/user/project/nowhere' is not a directory.`  | Give `-r` an existing folder                                       |
| `could not check for updates: ...`                  | No network or a slow server: retry later, or add `--offline`       |
| `not generated by jccs (not repaired)`              | Replace the file yourself with the command of the fix line         |
| `update notice block without its end marker`        | Delete the block by hand, then `jccs init --install-update-notice` |
| The **Zsh** `error` stays after `--fix`             | The file is not writable: run the command of the fix line          |
| Project checks are all `skipped`                    | No `.JCCS/` or `.git` above: run it in the project, or use `-r`    |
| `config` says `... is not a rule ID in JCCS 3.0.0`  | A 2.x rule ID: use the one suggested, see the migration guide      |

The usage errors print a hint, for example:

```text
jccs: error: --fix needs a terminal to confirm.
hint: Add -y to repair without a question.
```

## See also

- [`jccs doctor` reference](../reference/cli/doctor.md): every flag of `jccs doctor`
- [Shell completion](shell-completion.md): install and regenerate the completion scripts
- [Troubleshooting](../troubleshooting.md): symptoms, their cause and the fix
- [Set up a project](init.md): create `.JCCS/`, a hook and the completion with `jccs init`
- [Exit codes](../reference/exit-codes.md): what each exit code means
