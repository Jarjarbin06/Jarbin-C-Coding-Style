# Show the result in your shell prompt

[Documentation](../README.md) › Integrations › Shell prompt

Show the result of the last `jccs check` of the current project in your prompt, in **Bash**, **Zsh**,
**Powerlevel10k** or **fish**.

```text
[JCCS(✘ 2)] user@host:~/project/src$
```

## Contents

- [Before you start](#before-you-start)
- [How it works](#how-it-works)
- [Get the steps from jccs init](#get-the-steps-from-jccs-init)
- [Bash](#bash)
- [Zsh](#zsh)
- [Powerlevel10k](#powerlevel10k)
- [fish](#fish)
- [Check the result](#check-the-result)
- [Choose the symbols](#choose-the-symbols)
- [Update mark](#update-mark)
- [Use the segment in your own prompt](#use-the-segment-in-your-own-prompt)
- [After an update](#after-an-update)
- [Troubleshooting](#troubleshooting)
- [See also](#see-also)

## Before you start

- `jccs` is on your `PATH`: see [Installation](../getting-started/installation.md).
- The prompt shows the result of the last `jccs check` run in the project. Run `jccs check` once in your project
  before you look at the prompt.

## How it works

Each `jccs check`, and each run of [`jccs watch`](../guides/watch.md), writes one line to `.JCCS/status` in the
project. Before each prompt, a small shell function reads that file from the current directory or one of its parents,
and shows a segment:

| Last check                     | Segment                                         |
|--------------------------------|-------------------------------------------------|
| Passed                         | `JCCS(✔)`                                       |
| Failed                         | `JCCS(✘ 2)`: the number of findings that count  |
| Ended with an error            | `JCCS(!)`: invalid configuration, crash         |
| Older than one hour            | `~` added after the mark, e.g. `JCCS(✔~)`       |
| A **JCCS** update is available | ` ⬆` added at the end, e.g. `JCCS(✔ ⬆)` (3.8.0) |
| Outside a project              | nothing                                         |

The function uses shell builtins only: it starts no program and does not run **JCCS**, so the prompt stays as fast as
before. **JCCS** does not write `.JCCS/status` with `--ci`, `--stdin` or `--fix --diff`. The file is git-ignored
through `.JCCS/.gitignore`.

> [!NOTE]
> The prompt shows the last result, not the current state of your files: edit a file, and the segment keeps the old
> result until the next `jccs check`. Keep `jccs watch` running in another terminal to update it after each save.

## Get the steps from jccs init

Since 2.2.0, `jccs init --install-prompt` (`--prompt` before 3.0.0) prints the steps of the sections below for the
shell named by `$SHELL`. It never edits your start-up file. Like any `jccs init` run, it also sets up `.JCCS/` and
the root `.gitignore` of the project; add `--dry-run` to write nothing:

```bash
jccs init --install-prompt
```

With **Zsh**, the next steps read:

```text
Next steps:
  Run jccs prompt --shell zsh > ~/.jccs-prompt.zsh (with powerlevel10k, use --shell p10k).
  ~/.zshrc: add source ~/.jccs-prompt.zsh after any prompt theme
  Check the project: jccs check
```

When your start-up file already sources the snippet, the step reads `kept ~/.zshrc already loads the JCCS prompt
segment`, the wizard does not ask the question, and the next steps tell how to refresh the snippet after an update:

```text
Next steps:
  The prompt segment is already installed; after a JCCS update, refresh it with jccs prompt --shell zsh > ~/.jccs-prompt.zsh (the file ~/.zshrc sources).
  Check the project: jccs check
```

Without a supported `$SHELL`, it prints the command to adapt:

```text
Next steps:
  Print the snippet of your shell with jccs prompt --shell <bash|zsh|fish|p10k> and source it from its start-up file.
  Check the project: jccs check
```

See [Set up a project](../guides/init.md#shell-prompt).

## Bash

1. Save the snippet:

   ```bash
   jccs prompt --shell bash > ~/.jccs-prompt.bash
   ```

2. Add this line at the end of `~/.bashrc`, after any prompt framework:

   ```bash
   source ~/.jccs-prompt.bash
   ```

3. Open a new terminal.

The segment is added in front of `PS1`. The exit status of your last command is kept, so a `PS1` that shows `$?`
still works.

## Zsh

For **Zsh** with or without **Oh My Zsh**. With **Powerlevel10k**, follow [Powerlevel10k](#powerlevel10k) instead.

1. Save the snippet:

   ```bash
   jccs prompt --shell zsh > ~/.jccs-prompt.zsh
   ```

2. Add this line at the end of `~/.zshrc`, after `source $ZSH/oh-my-zsh.sh` and any theme:

   ```bash
   source ~/.jccs-prompt.zsh
   ```

3. Open a new terminal.

The segment is added in front of `PROMPT`. It does not need the `prompt_subst` option.

## Powerlevel10k

**Powerlevel10k** draws its own prompt, so **JCCS** adds a segment named `jccs` to it: green when the last check
passed, red when it failed, yellow after an error.

1. Save the snippet:

   ```bash
   jccs prompt --shell p10k > ~/.jccs-prompt.zsh
   ```

2. Add this line to `~/.zshrc`, after the line that sources `~/.p10k.zsh`:

   ```bash
   source ~/.jccs-prompt.zsh
   ```

3. In `~/.p10k.zsh`, add `jccs` to `POWERLEVEL9K_LEFT_PROMPT_ELEMENTS` or `POWERLEVEL9K_RIGHT_PROMPT_ELEMENTS`, where
   you want the segment:

   ```bash
   typeset -g POWERLEVEL9K_RIGHT_PROMPT_ELEMENTS=(
     status
     jccs
     # ...
   )
   ```

4. Open a new terminal.

The segment also shows in the instant prompt of **Powerlevel10k**.

## fish

1. Save the snippet in the configuration folder of **fish**, which loads it at start-up:

   ```bash
   jccs prompt --shell fish > ~/.config/fish/conf.d/jccs-prompt.fish
   ```

2. Open a new terminal.

The segment shows in the right prompt when you have none. With your own `fish_right_prompt`, add the segment to it
yourself: see [Use the segment in your own prompt](#use-the-segment-in-your-own-prompt). The `~` of an old result
needs **fish** 3.6 or later.

## Check the result

Run a check, then look at the prompt, or print the segment of the current directory:

```bash
jccs check
jccs prompt --status
```

```text
JCCS(✘ 2)
```

`jccs prompt --status` computes the segment the same way as the shell functions, from any folder of the project. It
prints nothing outside a project.

## Choose the symbols

`--symbols` chooses the characters of the segment when you generate the snippet:

| `--symbols`         | Passed       | Failed        | Error        | Old result     |
|---------------------|--------------|---------------|--------------|----------------|
| `unicode` (default) | `JCCS(✔)`    | `JCCS(✘ 2)`   | `JCCS(!)`    | `JCCS(✔~)`     |
| `ascii`             | `JCCS(+)`    | `JCCS(x 2)`   | `JCCS(!)`    | `JCCS(+~)`     |
| `nerd`              | check icon   | cross icon    | warning icon | clock icon     |

The [update mark](#update-mark) is ` ⬆` with `unicode`, ` ^` with `ascii` and an arrow icon with `nerd`.

`nerd` needs a [Nerd Font](https://www.nerdfonts.com/) in your terminal. Generate the snippet again to change the
symbols, for example:

```bash
jccs prompt --shell bash --symbols ascii > ~/.jccs-prompt.bash
```

## Update mark

Since 3.8.0, the segment ends with ` ⬆` while a new release of **JCCS** is available:

```text
[JCCS(✔ ⬆)] user@host:~/project/src$
```

The snippet tests whether the notice file `${XDG_STATE_HOME:-~/.local/state}/jccs/update-notice` exists, with a shell
builtin. That file is written by the daily update check of **JCCS** and removed by `jccs update`: see
[Get told about new releases](../guides/updating.md#get-told-about-new-releases). The mark shows only inside a
project, with the rest of the segment, and the exported variables carry it too.

- `jccs prompt --status` prints the segment without the mark.
- A snippet generated before 3.8.0 has no mark: generate it again (see [After an update](#after-an-update)).
- To hide the mark, turn the update check off with `[update] check = false` in `~/.JCCS-global/config.ini`, then
  delete the notice file.

## Use the segment in your own prompt

Every snippet exports the segment in environment variables before each prompt:

| Variable            | Set when                         |
|---------------------|----------------------------------|
| `JCCS_PROMPT`       | A status exists (any result)     |
| `JCCS_PROMPT_PASS`  | The last check passed            |
| `JCCS_PROMPT_FAIL`  | The last check failed            |
| `JCCS_PROMPT_ERROR` | The last check ended with error  |

Use them in your own prompt, for example in a **fish** right prompt:

```bash
function fish_right_prompt
    set -q JCCS_PROMPT_FAIL; and set_color red
    set -q JCCS_PROMPT; and echo -n $JCCS_PROMPT
    set_color normal
end
```

## After an update

The snippet does not change often, but it names the **JCCS** version that generated it on its first line:

```bash
head -1 ~/.jccs-prompt.bash
```

```text
# jccs 3.10.0 prompt segment for bash (symbols: unicode), generated by `jccs prompt`.
```

After `jccs update`, generate it again with the same command as above, then open a new terminal. A snippet of
**JCCS** 3.7.0 or earlier lacks the [update mark](#update-mark).

## Troubleshooting

| Problem                                    | Cause and fix                                                                          |
|--------------------------------------------|----------------------------------------------------------------------------------------|
| No segment at all                          | No check has run in this project: run `jccs check`. Check with `jccs prompt --status`  |
| `jccs prompt --status` works, prompt empty | The snippet is not loaded: open a new terminal, or `source` the file again             |
| Segment twice in the prompt                | Two different snippet files are loaded: keep one `source` line                         |
| Zsh segment missing with Powerlevel10k     | Use `jccs prompt --shell p10k` and add `jccs` to the prompt elements                    |
| The result does not change                 | The prompt shows the last `jccs check`; `--ci` and `--stdin` runs do not update it. Run `jccs watch` to update it after each save |
| Squares instead of symbols                 | The terminal font lacks them: use `--symbols ascii`, or a Nerd Font for `nerd`         |

## See also

- [`jccs prompt` reference](../reference/cli/prompt.md): every flag of `jccs prompt`
- [Shell completion](../guides/shell-completion.md): complete `jccs` commands and flags with Tab
- [Git hooks](git-hooks.md): check staged files before each commit
- [Set up a project](../guides/init.md): the prompt steps with the rest of the project setup
- [Watch a project](../guides/watch.md): update the status after every save
