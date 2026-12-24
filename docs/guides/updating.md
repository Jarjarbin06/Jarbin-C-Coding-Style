# Update JCCS

[Documentation](../README.md) › Guides › Updating

Check for a new version of **JCCS**, read its release notes, install it, pin a version, and go back to the previous
one with `jccs update`.

## Contents

- [Before you start](#before-you-start)
- [Check for an update](#check-for-an-update)
- [Get told about new releases](#get-told-about-new-releases)
- [Read the release notes](#read-the-release-notes)
- [Install the update](#install-the-update)
- [Keep your addons](#keep-your-addons)
- [Choose a channel](#choose-a-channel)
- [Pin a version](#pin-a-version)
- [Roll back](#roll-back)
- [Uninstall](#uninstall)
- [See also](#see-also)

## Before you start

- `jccs update` and the [daily update check](#the-daily-check) are the only parts of **JCCS** that use the network.
  Behind a proxy, set `HTTPS_PROXY`.
- Find out how **JCCS** was installed; `jccs update` works differently for each method:

  ```bash
  jccs info --build
  ```

  The `source` line gives the method:

  ```text
  source: git
  version: 3.10.0
  ...
  ```

| `source`         | Releases come from               | `jccs update` installs with                                |
|------------------|----------------------------------|------------------------------------------------------------|
| `git`            | `v*` tags of the `origin` remote | `git fetch --tags`, `git checkout` of the tag, `uv sync`   |
| `pypi`           | **PyPI**                         | The installer that owns it: **pipx**, **uv** or **pip**    |
| `github-release` | **GitHub** releases              | Download of the binary, checked against its `.sha256` file |
| `archive`        | **GitHub** releases              | Download of the archive, checked, then the folder replaced |
| `unknown`        | Nothing                          | Nothing: update **JCCS** by hand                           |

> [!IMPORTANT]
> On a git checkout, commit or stash your changes to **JCCS** first: `jccs update` refuses to move a checkout with
> local changes. A **JCCS** installed in the system **Python** is never modified either.

## Check for an update

Compare the running version with the latest release of the channel:

```bash
jccs update --check
```

It prints one line and changes nothing:

| Line                                                                      | Exit code |
|---------------------------------------------------------------------------|----------:|
| `jccs <version> (<method>): up to date (<channel>)`                       | `0`       |
| `jccs <version> (<method>): update available: <latest> (<channel>)`       | `10`      |
| `jccs <version> (<method>): pinned to <pin> (latest <channel>: <latest>)` | `0`       |
| `jccs <version> (<method>): no release on the <channel> channel`          | `0`       |

Exit code `10` lets a script react to a new version. Add `--json` for an object with `current`, `latest`,
`channel`, `pinned`, `install` and `update_available`. A network or **git** failure exits with exit code `4`, for
example on a git checkout that cannot reach its `origin` remote:

```text
jccs: error: git ls-remote failed: fatal: Could not read from remote repository.
```

Since 3.8.0, `jccs update --check` also records what it found for the [update notice](#get-told-about-new-releases):
a newer release shows in the next terminal without another check.

## Get told about new releases

Since 3.8.0, **JCCS** tells you when a new release exists, without `jccs update --check`. It never installs anything:
`jccs update` stays your decision.

### The daily check

When you run any `jccs` command in a terminal, **JCCS** looks at the time of the last check. After 24 hours, it starts
one check in the background and finishes your command at once: no command waits for the network.

- **Source:** the same release list as `jccs update --check` for your install method and channel, with a 5-second
  limit.
- **Result:** the latest release is written in the update state file. While it is newer than the running version, one
  line is kept in `${XDG_STATE_HOME:-~/.local/state}/jccs/update-notice`, the notice file:

  ```text
  jccs 3.9.1 is available (you have 3.8.0): run jccs update
  ```

- **Failure:** offline, a timeout or a server error changes nothing but the time of the check. The next try is the
  next day, and nothing is printed.
- **Never checked:** under `--ci`, when `CI` is set, without a terminal, with a [pinned version](#pin-a-version), when
  [turned off](#turn-the-notice-off), and by `jccs update`, `jccs prompt` and `jccs --completion`. A command that
  stops with an error starts no check either.

`jccs update --check` and the `install.update` check of [`jccs doctor`](doctor.md) record their result the same way.
The notice file goes away when the background check finds no newer release, and after a successful `jccs update` or
`jccs update --rollback`.

### The question

The first time a `jccs` command ends in a terminal, it asks once, on standard error, after its own output:

```text
Show a line in new terminals when a JCCS update is available? [Y/n]:
```

| Answer                | What **JCCS** does                                                         | `[update] notice` |
|-----------------------|----------------------------------------------------------------------------|-------------------|
| <kbd>Enter</kbd>, `y` | Adds the [notice block](#the-line-in-new-terminals) to your start-up files | `shell`           |
| `n`                   | Removes the block if any, then prints the [notice line](#the-line-after-jccs-output) | `output` |

With <kbd>Enter</kbd>, the output looks like this:

```text
Show a line in new terminals when a JCCS update is available? [Y/n]:
jccs: update notice added to /home/user/.bashrc (backup .bashrc.bak-20261222T104547Z)
jccs: update notice added to /home/user/.zshrc (backup .zshrc.bak-20261222T104547Z)
jccs: update notice added to /home/user/.config/fish/config.fish (backup config.fish.bak-20261222T104547Z)
```

The answer goes to `~/.JCCS-global/config.ini` and the question never comes back. <kbd>Ctrl</kbd>+<kbd>C</kbd> stores
nothing: the next command asks again. The question is not asked with `--ci`, `-y`,
`--json`, `--plain`, `--stdin`, `-s` and the quieter levels, `-f` other than `text`, `--help`, `--version`, by
`jccs ui` and `jccs watch`, or when standard input or standard error is not a terminal. Change your answer later with
[`jccs init`](init.md#update-notice).

### The line in new terminals

With `[update] notice = shell`, **JCCS** adds a block at the end of the start-up file of each shell it finds:
`~/.bashrc`, `${ZDOTDIR:-~}/.zshrc` and `${XDG_CONFIG_HOME:-~/.config}/fish/config.fish`.

- **Shells:** every shell among **Bash**, **Zsh** and **fish** found on your `PATH`, and the shell of `$SHELL`. A
  start-up file that does not exist is created for the shell of `$SHELL` only.
- **Backup:** before each change, the file is copied to `<file>.bak-<time>`, with the UTC time as
  `YYYYMMDDTHHMMSSZ`. The file keeps its permissions.
- **Once:** running the install again changes nothing; a block of an older **JCCS** is rewritten in place.

The block for **Bash** and **Zsh**:

```bash
# >>> jccs update notice >>>
# jccs update notice 1
case $- in *i*)
    _jccs_notice="${XDG_STATE_HOME:-$HOME/.local/state}/jccs/update-notice"
    if [ -r "$_jccs_notice" ]; then while IFS= read -r _jccs_line || [ -n "$_jccs_line" ]; do printf '%s\n' "$_jccs_line"; done < "$_jccs_notice"; fi
    unset _jccs_notice _jccs_line ;;
esac
# <<< jccs update notice <<<
```

The block for **fish**:

```bash
# >>> jccs update notice >>>
# jccs update notice 1
if status is-interactive
    set -l _jccs_state $HOME/.local/state
    set -q XDG_STATE_HOME; and set _jccs_state $XDG_STATE_HOME
    test -r $_jccs_state/jccs/update-notice; and while read -l _jccs_line; echo $_jccs_line; end < $_jccs_state/jccs/update-notice
end
# <<< jccs update notice <<<
```

The block uses shell builtins only: opening a terminal runs neither **Python** nor `jccs`, and never the network. It
prints the notice file in every new interactive shell while the file exists, and nothing in scripts:

```text
jccs 3.9.1 is available (you have 3.8.0): run jccs update
```

> [!NOTE]
> A terminal opened before the background check ended shows the notice only from the next terminal on. The notice can
> come up to one day after a release.

### The line after jccs output

With `[update] notice = output`, a command run in a terminal ends with one dim line on standard error, at most once a
day, while a newer release is known:

```text
jccs: notice: jccs 3.9.1 is available (you have 3.8.0): run jccs update
```

The line follows the same exclusions as the question, and needs standard error to be a terminal. It also shows while
`notice` is not set and the question cannot be asked, for example when standard input is a pipe. It is never printed
with `[update] notice = shell`, where the start-up files show the notice, nor with `notice = off`.

### Other places that show it

- **Prompt:** the [prompt segment](../integrations/shell-prompt.md#update-mark) ends with `⬆` while the notice file
  exists, for example `JCCS(✔ ⬆)`.
- **Terminal UI:** [`jccs ui`](ui.md#update-notice) shows `⬆` next to the version in its header and an information
  banner on the **System** tab.
- **Doctor:** [`jccs doctor`](doctor.md#update-notice-checks) checks the block of your start-up files and a notice file
  left behind.

### Turn the notice off

| Setting                            | Effect                                                                  |
|------------------------------------|-------------------------------------------------------------------------|
| `[update] notice = off`            | No notice line and no question; the check, the prompt mark and the UI stay |
| `[update] check = false`           | No daily check, no question, no notice line                             |
| `JCCS_NO_UPDATE_CHECK=1`           | Same as `check = false`, for the commands that see the variable         |
| `jccs init --remove-update-notice` | Removes the block from the start-up files and sets `notice = output`    |

The two keys go in the `[update]` section of `~/.JCCS-global/config.ini`:

```ini
[update]
check = false
```

A pinned version and CI jobs never check and never print a notice: nothing to turn off there. With `check = false`,
the notice file of an earlier check stays, and with it the prompt mark, until `jccs update` removes it: delete
`~/.local/state/jccs/update-notice` to remove it at once. See
[Configuration file](../reference/configuration-file.md#update).

## Read the release notes

Print the `CHANGELOG.md` section of the latest release, or of one version with `--pin`:

```bash
jccs update --notes
jccs update --notes --pin 2.0.0
```

The notes are downloaded from **GitHub**, whatever the install method. The version is first looked up in the release
list of the install method (`git ls-remote` on a checkout), so `--notes` needs the same network access as `--check`.
`--notes` installs nothing.

## Install the update

1. Run the update:

   ```bash
   jccs update
   ```

2. Read the question, for example `Update jccs 2.2.0 (git) to 3.0.0? [y/N]`, and answer `y`.
3. Check the new version:

   ```bash
   jccs --version
   ```

Any other answer prints `jccs: update cancelled` and changes nothing. Without a terminal (CI, scripts), `jccs update`
cannot ask and stops with exit code `2`: add `--yes` (`-y`) to skip the question.

```text
jccs: error: Cannot prompt for confirmation: standard input is not a terminal.
hint: Add --yes to update without confirmation.
```

When the installed version is already the latest, `jccs update` says so and changes nothing, for example
`jccs 3.10.0 (git) is up to date.`

Since 3.8.0, a [portable archive](../getting-started/installation.md#install-from-the-archive) install is updated
from the GitHub release: `jccs update` downloads `jccs-<version>-linux-x86_64.tar.gz`, checks it against its
`.sha256`, unpacks it next to the current folder, then puts it in its place. The old folder is kept for
`--rollback`. The folder must be writable (`jccs` never uses `sudo`).

Since 2.2.0, the update keeps the optional `[ui]` extra of [`jccs ui`](ui.md) when **Textual** is installed: a
**PyPI** installation reinstalls `jarbin-c-coding-style[ui]`, and a git checkout runs `uv sync --extra ui`. From
**System** > **Update** in `jccs ui`, the UI asks `Restart jccs ui?` after the update, and runs nothing else until it
restarts.

## Keep your addons

Since 3.0.0, `jccs update` keeps the [addons](addons.md) installed next to **JCCS**. It reads their package metadata
only and never runs their code.

| Install method       | What happens to the addons                                                   |
|----------------------|------------------------------------------------------------------------------|
| **pipx**             | Each addon is injected again with `pipx inject` after `pipx install --force` |
| **uv** tool          | The reinstall adds one `--with jccs-<name>` per addon                        |
| **pip** (virtualenv) | They stay in the environment                                                 |
| git checkout         | They stay in the `.venv`: `uv sync` runs with `--inexact`                    |

An addon is installed again at the same version when it accepts the new **JCCS**, else without a version, so that
the installer picks the newest compatible one. Before installing, `jccs update` warns about every addon whose
package declares that it does not support the new version; the update still runs, and the addon is `invalid` until
you install a version that supports it. After the update, a line lists the addons kept:

```text
jccs: warning: the addon jccs-python 1.0.0 requires jarbin-c-coding-style>=3.0,<3.1; JCCS 3.1.0 does not satisfy it, the addon will be invalid until a compatible version is installed
jccs: warning: the addon jccs-python was not injected again; run: pipx inject jarbin-c-coding-style jccs-python
Updated jccs from 3.0.0 to 3.1.0.
Addons injected again: jccs-cpp 1.2.0.
```

A failed `pipx inject` does not undo the update: run the command of the warning yourself. With `--json`, the result
gains an `addons` list (`name`, `distribution`, `version`, `compatible`, `result`, `command`) when an addon is
installed. `jccs update --rollback` keeps the addons the same way.

Before installing, `jccs update` also reads the addon API of the target version. An addon is written for one API
major version: API 1 is the API of every **JCCS** 3.x, API 2 will come with **JCCS** 4.0.0. The target API comes
from the `Addon API:` line of the release notes of the version when they have one, else from its major version, so
the check also works offline. When the API major changes, every addon gets a warning, even one whose package
accepts the new version:

```text
jccs: warning: the addon jccs-python 1.0.0 will be invalid: JCCS 4.0.0 provides jccs_api 2 and this JCCS jccs_api 1.0; it stays unused until a version for that API is installed
jccs: warning: the addon jccs-cpp 1.2.0 requires jarbin-c-coding-style>=3.0,<4; JCCS 4.0.0 does not satisfy it, the addon will be invalid until a compatible version is installed
Updated jccs from 3.0.0 to 4.0.0.
Addons kept in the environment: jccs-python 1.0.0, jccs-cpp 1.2.0.
```

Each addon gets one warning, and `compatible` is `false` for it in the `--json` result. A pin to an older 3.x whose
notes state an older API revision gives one more warning: an addon that needs a newer revision would be invalid, and
`jccs addons --check` tells which one after the update.

## Choose a channel

| Channel  | Installs                                                |
|----------|---------------------------------------------------------|
| `stable` | Final releases only (default)                           |
| `beta`   | Pre-releases too (`2.1.0-beta.1`, `2.1.0rc1`)           |

```bash
jccs update --channel beta
```

The channel is remembered for the next runs once an update or a pin runs with it. `--check` and `--notes` use it for
one run only: `jccs update --check --channel beta`.

## Pin a version

Install one version and stay on it:

```bash
jccs update --pin 2.0.0
```

- While pinned, `jccs update` installs nothing and `jccs update --check` exits with exit code `0`.
- Remove the pin and install the latest release of the channel with `jccs update --pin latest`.
- An unknown version stops with exit code `2` and lists the most recent releases in the hint.

> [!NOTE]
> There is no flag to list every release. `jccs update --check` gives the latest one; on a git checkout,
> `git ls-remote --tags origin` lists the tags.

## Roll back

Go back to the version installed before the last update:

```bash
jccs update --rollback
```

- The rollback asks for confirmation like an update, and removes the pin.
- The two versions swap: a second `jccs update --rollback` returns to the newer version.
- Without a recorded update, it stops with exit code `4`:

  ```text
  jccs: error: Nothing to roll back to: no update was recorded.
  ```

- It works only with the install method used for the update (a `git` update cannot be rolled back after a switch
  to **pipx**).

Channel, pin, previous version and the result of the last update check are stored per user in
`$XDG_STATE_HOME/jccs/update.json` (by default `~/.local/state/jccs/update.json`), with the notice file
`update-notice`, the kept binaries of `github-release` updates and the kept folders of archive updates in `backups/`
next to it.

## Uninstall

Remove the [notice block](#the-line-in-new-terminals) from your start-up files first, while `jccs` still runs:

```bash
jccs init --remove-update-notice
```

```text
jccs init: update notice
  update notice removed from /home/user/.bashrc (backup .bashrc.bak-20261222T104430Z)
  update notice removed from /home/user/.zshrc (backup .zshrc.bak-20261222T104430Z)
  update notice removed from /home/user/.config/fish/config.fish (backup config.fish.bak-20261222T104430Z)
```

Then uninstall **JCCS** as described in [Installation](../getting-started/installation.md#uninstall). From a checkout,
`make uninstall` runs this step for you. The block alone does no harm: without the notice file it prints nothing.

## See also

- [`jccs update`](../reference/cli/update.md): every flag and exit code of the command
- [Installation](../getting-started/installation.md): install methods and how to install by hand
- [Environment variables](../reference/environment-variables.md): proxies, mirrors and the state directory
- [Troubleshooting](../troubleshooting.md): network and permission errors
- [Addons](addons.md): install, enable and check addons
