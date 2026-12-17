# Installation

[Documentation](../README.md) › [Getting started](README.md) › Installation

Install **JCCS** with **pipx**, or from a checkout of its repository, put the `jccs` command on your `PATH`, and check
that it works.

> [!WARNING]
> **JCCS** supports **Linux** only for now. macOS and Windows are not tested, and the `jccs` launcher does not run on
> native Windows.

## Contents

- [Before you start](#before-you-start)
- [Prepare your PATH](#prepare-your-path)
- [Install with pipx](#install-with-pipx)
- [Install from a checkout](#install-from-a-checkout)
- [Check the installation](#check-the-installation)
- [Install the terminal UI](#install-the-terminal-ui)
- [Uninstall](#uninstall)
- [See also](#see-also)

## Before you start

You need **Python** 3.12 or later and **git**. Then, for the method you choose:

- **pipx** for [Install with pipx](#install-with-pipx), the recommended method;
- **make** and a POSIX shell for [Install from a checkout](#install-from-a-checkout).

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

## Install from a checkout

Use this method to run the code of a branch, or to contribute. The installed `jccs` command runs the code of the
checkout. Keep the checkout where you clone it.

1. Clone the repository into a directory you keep, for example `~/tools`:

   ```bash
   mkdir -p ~/tools
   cd ~/tools
   git clone --branch v3.6.1 https://github.com/Jarjarbin06/Jarbin-C-Coding-Style.git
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

   The last line reads `[INSTALL] (Jarbin-C-Coding-Style) Script installed`.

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
   jccs 3.6.1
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
     ok    builtin_rules           45 built-in rules of 3 rulesets load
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

The output ends with these lines:

```text
  ok       ui                    textual 8.2.8 installed

Summary: 6 ok, 0 warning, 0 error, 1 skipped.
```

Without **Textual**, the line reads `not installed (optional, needed by jccs ui)`, and `jccs ui` stops with exit code
`4` and the command to run for your installation. [`jccs update`](../guides/updating.md) keeps the extra.

## Uninstall

With **pipx**:

```bash
pipx uninstall jarbin-c-coding-style
```

From a checkout:

1. Go to the checkout and remove the launcher and the virtual environment:

   ```bash
   cd ~/tools/Jarbin-C-Coding-Style
   make uninstall
   ```

   If you installed with `sudo make install`, run `sudo make uninstall`.

2. Delete the checkout directory.

`make uninstall` removes the `jccs` launcher only if it is the one **JCCS** installed. The `.JCCS/` directories that
`jccs check` created in your projects stay in place: delete them by hand if you no longer need them.

## See also

- [First check](first-check.md): run **JCCS** on a small C project
- [Updating](../guides/updating.md): move to a newer release with `jccs update`
- [Use the terminal UI](../guides/ui.md): run every command from one full-screen application
- [Shell completion](../guides/shell-completion.md): complete `jccs` flags in your shell
- [Troubleshooting](../troubleshooting.md): `jccs info --check-env` reports a problem
- [Doctor](../guides/doctor.md): what each `jccs doctor` check means and what `--fix` repairs
