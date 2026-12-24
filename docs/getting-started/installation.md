# Installation

[Documentation](../README.md) › [Getting started](README.md) › Installation

Install **JCCS** with **pipx**, from the portable archive (no **Python** needed), or from a checkout of its repository,
put the `jccs` command on your `PATH`, and check that it works.

> [!WARNING]
> **JCCS** supports **Linux** only for now. macOS and Windows are not tested, and the `jccs` launcher does not run on
> native Windows.

## Contents

- [Before you start](#before-you-start)
- [Prepare your PATH](#prepare-your-path)
- [Install with pipx](#install-with-pipx)
- [Install from the archive](#install-from-the-archive)
- [Install from a checkout](#install-from-a-checkout)
- [Check the installation](#check-the-installation)
- [Install the terminal UI](#install-the-terminal-ui)
- [Uninstall](#uninstall)
- [See also](#see-also)

## Before you start

Choose a method:

| Method                                              | For                                                   | Needs                               |
|-----------------------------------------------------|-------------------------------------------------------|-------------------------------------|
| [pipx](#install-with-pipx)                          | Most users; addons and `jccs update`                  | **Python** 3.12 or later, **pipx**  |
| [Archive](#install-from-the-archive)                | A machine without **Python**, or no installer at all  | Linux x86_64, `tar`                 |
| [Checkout](#install-from-a-checkout)                | The code of a branch, contributors                    | **Python** 3.12+, **git**, **make** |

For pipx or a checkout you need **Python** 3.12 or later. **git** is optional for a pipx install: `jccs` uses it for
`.gitignore` support and `--changed-only`. Then, for the method you choose:

- **pipx** for [Install with pipx](#install-with-pipx), the recommended method;
- **git**, **make** and **bash** for [Install from a checkout](#install-from-a-checkout).

Check that each one is installed:

```bash
python3 --version
git --version
pipx --version
```

Your distribution packages **pipx**: install it with your package manager (`sudo apt install pipx`,
`sudo dnf install pipx`) if the last command fails.

## Prepare your PATH

Both methods put the `jccs` command in `~/.local/bin`. The checkout method also installs the **uv** package manager
there when `uv` is missing.

1. Check whether `~/.local/bin` is on your `PATH`:

   ```bash
   echo "$PATH" | tr ':' '\n' | grep -x "$HOME/.local/bin"
   ```

2. If the command prints nothing, add the directory to your shell profile, then open a new terminal:

   ```bash
   echo 'export PATH="$HOME/.local/bin:$PATH"' >> ~/.bashrc
   ```

   With **zsh**, write the same line to `~/.zshrc` instead.

## Install with pipx

**pipx** installs **JCCS** from **PyPI** in its own environment, so it never conflicts with your other **Python**
packages.

```bash
pipx install jarbin-c-coding-style
```

The output ends with `These apps are now available` and `- jccs`. Continue with
[Check the installation](#check-the-installation).

## Install from the archive

Since 3.8.0, each release has a portable archive, `jccs-<version>-linux-x86_64.tar.gz`: a folder with **JCCS**, its
dependencies, the terminal UI and its own **Python**, so nothing else is needed on the machine. It runs as fast as a
**pipx** install. Addons are not available in it.

1. Download the archive and its checksum from the
   [releases page](https://github.com/Jarjarbin06/Jarbin-C-Coding-Style/releases), into a directory you keep, for
   example `~/tools`, and check the download:

   ```bash
   mkdir -p ~/tools && cd ~/tools
   sha256sum -c jccs-3.10.0-linux-x86_64.tar.gz.sha256
   ```

2. Unpack it:

   ```bash
   tar -xzf jccs-3.10.0-linux-x86_64.tar.gz
   ```

3. Put `jccs` on your `PATH`: `install.sh` links `bin/jccs` into `~/.local/bin`, or `$XDG_BIN_HOME` when it is set
   (no root):

   ```bash
   ./jccs-3.10.0-linux-x86_64/install.sh
   ```

   The output looks like this:

   ```text
   jccs: linked /home/user/.local/bin/jccs -> /home/user/tools/jccs-3.10.0-linux-x86_64/bin/jccs
   ```

   When a `jccs` is already there, `install.sh` stops with exit code `1` and leaves it in place; run it again with
   `--force` to replace it:

   ```text
   jccs: /home/user/.local/bin/jccs already exists; run ./install.sh --force to replace it
   ```

   When the directory is not on your `PATH`, a last line gives the `export PATH=...` line to add.

4. Check that `jccs info --build` says `source: archive`.

`jccs update` replaces the folder with the archive of the new release (see [Updating](../guides/updating.md)). To
uninstall, run `jccs init --remove-update-notice`, then remove the link `~/.local/bin/jccs` and the folder.

## Install from a checkout

Use this method to run the code of a branch, or to contribute. The installed `jccs` command runs the code of the
checkout. Keep the checkout where you clone it.

1. Clone the repository into a directory you keep, for example `~/tools`:

   ```bash
   mkdir -p ~/tools
   cd ~/tools
   git clone --branch v3.10.0 https://github.com/Jarjarbin06/Jarbin-C-Coding-Style.git
   cd Jarbin-C-Coding-Style
   ```

2. Run the installation:

   ```bash
   make install
   ```

   `make install` does four things:

   - installs **uv** with `python3.12 -m pip install --user uv` when the `uv` command is missing;
   - creates the virtual environment `.venv/` in the checkout and installs the dependencies into it (`uv venv`,
     `uv sync`);
   - installs the official addons of the checkout into `.venv/` (`jccs-cpp`, `jccs-python`, `jccs-typescript`), in
     editable mode, so they follow the checkout; enable them per project in `[addons] enable`;
   - installs the `jccs` launcher in `~/.local/bin`. The launcher holds the absolute path of the checkout.

   The last line reads `[INSTALL] (Jarbin-C-Coding-Style) Package installed`.

> [!IMPORTANT]
> Moving or deleting the checkout breaks the `jccs` command. If you move it, run `make install` again from the new
> location.

When you run `sudo make install`, the launcher goes to `/usr/local/bin` instead of root's home directory. If
`make install` prints `warning: ... is not in your PATH`, go back to [Prepare your PATH](#prepare-your-path).

## Check the installation

1. Open a new terminal and print the version:

   ```bash
   jccs --version
   ```

   The output looks like this:

   ```text
   jccs 3.10.0
   Author: NathanAMARAGGI
   ```

2. Check the environment: Python, the dependencies, the built-in rulesets and git.

   ```bash
   jccs info --check-env
   ```

   The output looks like this:

   ```text
     ok    python                  3.12.16 (>= 3.12 required)
     ok    jarbin-toolkit-error    1.0.1.2
     ok    jarbin-toolkit-config   1.0.0.2
     ok    jarbin-toolkit-time     1.0.0.2
     ok    jarbin-toolkit-log      1.0.1.2
     ok    jarbin-toolkit-console  1.0.0.2
     ok    builtin_rules           126 built-in rules of 4 rulesets load
     ok    git                     /usr/bin/git
   ...
   Environment: healthy
   ```

   Every line starts with `ok`, and the last line reads `Environment: healthy`. The command exits with exit code `0`.
   Any other result exits with exit code `4`: see [Troubleshooting](../troubleshooting.md).

3. Since 2.2.0, check the whole setup: the install method, your `PATH`, the completion scripts and the global
   folder. `--offline` skips the update check.

   ```bash
   jccs doctor --offline
   ```

   No line reads `error`, and the command exits with exit code `0`. Lines marked `warning` are worth a look: see
   [Doctor](../guides/doctor.md).

**JCCS** is installed. Continue with [First check](first-check.md).

## Install the terminal UI

Since 2.2.0, [`jccs ui`](../guides/ui.md) opens a full-screen terminal application. It needs the **Textual** package,
the optional `[ui]` extra of **JCCS**, which the steps above do not install with **pipx**.

- **With pipx:** add **Textual** to the environment of **JCCS**:

  ```bash
  pipx inject jarbin-c-coding-style textual==8.2.8
  ```

  Or install **JCCS** with the extra from the start:

  ```bash
  pipx install "jarbin-c-coding-style[ui]"
  ```

- **From a checkout:** `make install` already installs **Textual** with the development dependencies. To install it
  in a checkout synced without them, run from the checkout:

  ```bash
  uv sync --extra ui
  ```

Check that it is installed:

```bash
jccs doctor --offline --only install
```

The output ends with these lines (the counts depend on the install method; this one is a checkout):

```text
  skipped  update                offline
  ok       ui                    textual 8.2.8 installed

Summary: 9 ok, 0 warning, 0 error, 1 skipped.
```

Without **Textual**, the line reads `not installed (optional, needed by jccs ui)`, and `jccs ui` stops with exit code
`4` and the command to run for your installation. [`jccs update`](../guides/updating.md) keeps the extra.

## Uninstall

Since 3.8.0, first remove the update notice block that **JCCS** may have added to your shell start-up files, while
`jccs` still runs:

```bash
jccs init --remove-update-notice
```

It prints `no update notice to remove` when there is none. See
[Get told about new releases](../guides/updating.md#get-told-about-new-releases).

With **pipx**:

```bash
pipx uninstall jarbin-c-coding-style
```

From the archive: remove the link and the folder (`rm ~/.local/bin/jccs`, then the `jccs-<version>-linux-x86_64`
folder).

From a checkout:

1. Go to the checkout and remove the launcher and the virtual environment:

   ```bash
   cd ~/tools/Jarbin-C-Coding-Style
   make uninstall
   ```

   If you installed with `sudo make install`, run `sudo make uninstall`.

2. Delete the checkout directory.

`make uninstall` runs `jccs init --remove-update-notice` first, then removes the `jccs` launcher only if it is the one
**JCCS** installed. The `.JCCS/` directories that
`jccs check` created in your projects stay in place: delete them by hand if you no longer need them.

## See also

- [First check](first-check.md): run **JCCS** on a small C project
- [Updating](../guides/updating.md): move to a newer release with `jccs update`
- [Use the terminal UI](../guides/ui.md): run every command from one full-screen application
- [Shell completion](../guides/shell-completion.md): complete `jccs` flags in your shell
- [Troubleshooting](../troubleshooting.md): `jccs info --check-env` reports a problem
- [Doctor](../guides/doctor.md): what each `jccs doctor` check means and what `--fix` repairs
