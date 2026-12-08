# Install shell completion

[Documentation](../README.md) › Guides › Shell completion

Complete `jccs` commands, flags and values with <kbd>Tab</kbd> in **Bash**, **Zsh** or **fish**.

## Contents

- [Before you start](#before-you-start)
- [Bash](#bash)
- [Zsh](#zsh)
- [fish](#fish)
- [Check the result](#check-the-result)
- [What each shell shows](#what-each-shell-shows)
- [Change the Zsh colors](#change-the-zsh-colors)
- [After an update](#after-an-update)
- [See also](#see-also)

## Before you start

- `jccs` is on your `PATH` (see [Installation](../getting-started/installation.md)). Completion is registered for the
  command name `jccs`: it does not apply to `bin/jccs` or another path typed in full.
- `jccs --completion <shell>` prints the script for `bash`, `zsh` or `fish`. The script is static: it calls nothing
  when you press <kbd>Tab</kbd>.

## Bash

Choose one of the two methods.

- **Load at start-up:** add this line to `~/.bashrc`:

  ```bash
  source <(jccs --completion bash)
  ```

- **Load on demand** (needs the **bash-completion** package): save the script where **bash-completion** finds it:

  ```bash
  mkdir -p ~/.local/share/bash-completion/completions
  jccs --completion bash > ~/.local/share/bash-completion/completions/jccs
  ```

Open a new terminal.

## Zsh

Choose one of the two methods.

- **Load on demand:** save the script as `_jccs` in a folder of your own, and add the folder to `fpath` in
  `~/.zshrc`, before `compinit`:

  ```bash
  mkdir -p ~/.zfunc
  jccs --completion zsh > ~/.zfunc/_jccs
  ```

  ```bash
  fpath=(~/.zfunc $fpath)
  autoload -Uz compinit && compinit
  ```

- **Load at start-up:** add this line to `~/.zshrc`, after `compinit`:

  ```bash
  source <(jccs --completion zsh)
  ```

Open a new terminal. If `jccs` does not complete, delete the cache with `rm -f ~/.zcompdump*` and open a new terminal
again.

## fish

Save the script in the completions folder of **fish**:

```bash
mkdir -p ~/.config/fish/completions
jccs --completion fish > ~/.config/fish/completions/jccs.fish
```

**fish** loads it the next time you type `jccs`.

## Check the result

Type `jccs check --fail-on ` and press <kbd>Tab</kbd> twice. The shell offers the four severities: `info`, `minor`,
`major` and `fatal`.

Completion offers commands, flags, fixed values (formats, severities, shells, channels), file paths, rule
categories, built-in rule names, the codes of `jccs explain` (since 2.2.0: every built-in code with its title, then
the internal `jccs/*` codes), and the projects saved by `--clean-all` after `--restore` and `--clean-backups` (plus
`all`), each with its root and its number of backups.

> [!NOTE]
> Completion offers built-in rule names and codes only: custom rules of a project, fix journal IDs and release
> versions are not completed.

If nothing happens, check that the script loads without a syntax error:

```bash
jccs --completion bash | bash -n && echo ok
jccs --completion zsh | zsh -n && echo ok
jccs --completion fish | fish --no-execute && echo ok
```

## What each shell shows

Each candidate comes with its description. A flag also shows its aliases and the values it takes.

| Shell    | Display                                                                                                     |
|----------|-------------------------------------------------------------------------------------------------------------|
| **Zsh**  | One line per flag, aliases together, values and description aligned; groups with a header; default colors  |
| **Bash** | One line per candidate with its description when several match; the word alone when only one matches       |
| **fish** | The native pager: description of each flag, command, rule (Epitech code and title) and category            |

`jccs -` then <kbd>Tab</kbd> in **Zsh**:

```text
-- option --
-h                            Print short usage line and exit
--help                        Print full help documentation and exit
-v, --version                 Print program name, version, author and exit
--no-color                    Disable ANSI colors globally, inherited by every subcommand
--completion <bash|zsh|fish>  Print a shell completion script to stdout
--paths                       Print the resolved config, rule and log directories in use
```

`jccs rule --show functions ` then <kbd>Tab</kbd> in **Zsh**:

```text
-- rule --
coherence_of_functions        C-F1 Coherence of functions
comments_inside_a_function    C-F8 Comments inside a function
functions_without_parameters  C-F6 Functions without parameters
naming_functions              C-F2 Naming functions
number_of_columns             C-F3 Number of columns
number_of_lines               C-F4 Number of lines
number_of_parameters          C-F5 Number of parameters
structures_as_parameters      C-F7 Structures as parameters
```

## Change the Zsh colors

The **Zsh** script sets default styles for `jccs` only, and only those you have not set yourself:

| Style                                          | Default                                       |
|------------------------------------------------|-----------------------------------------------|
| `:completion:*:*:jccs:*:descriptions` `format` | Bold yellow header `-- option --`             |
| `:completion:*:*:jccs:*:options` `list-colors` | Flags in bold cyan, values in yellow          |
| `:completion:*:*:jccs:*:commands`              | Commands in bold green                        |
| `:completion:*:*:jccs:*:categories`            | Categories in bold blue                       |
| `:completion:*:*:jccs:*:backups`               | Saved projects in bold blue                   |
| `:completion:*:*:jccs:*:rules`                 | Rules in bold green, Epitech codes in magenta |
| `:completion:*:*:jccs:*:codes`                 | Codes of `jccs explain` in bold magenta       |
| `:completion:*:*:jccs:*:values`                | Fixed values in bold yellow                   |

A `format` you set for every command (`zstyle ':completion:*:descriptions' format ...`) is kept. To change a color,
set the style in `~/.zshrc` with the same pattern (before the `source` line if you load the script that way). For
example, flags in bold magenta:

```bash
zstyle ':completion:*:*:jccs:*:options' list-colors '=(#b)(-[^ ,]#)(, -[^ ]#|)*=0=1;35=1;35'
```

To remove every default color of the `jccs` menus, set `list-colors` for the whole `jccs` context:

```bash
zstyle ':completion:*:*:jccs:*' list-colors ''
```

## After an update

The script lists the flags and rules of the version that generated it. After `jccs update`, generate it again with
the same command as above. The methods that load at start-up need nothing: they run `jccs` in each new shell.

> [!WARNING]
> A **Zsh** script saved by a version up to `2.1.0` prints `(eval):1: no matches found: *:globbed-files` when it
> completes a file name (`jccs check <Tab>`). Generate it again with `jccs --completion zsh > ~/.zfunc/_jccs`, then
> open a new terminal.

`jccs doctor` finds a saved script that another version generated (`warning`) and the old **Zsh** script (`error`),
in the usual places of each shell. `jccs doctor --fix` regenerates them when they are writable; it never rewrites a
file that **JCCS** did not generate. See [Doctor](doctor.md#shell-checks).

## See also

- [Installation](../getting-started/installation.md): put `jccs` on your `PATH`
- [Global flags](../reference/cli/global.md#--completion): exact syntax of `--completion`
- [Flags](../reference/flags.md): every flag that completion offers
- [Doctor](doctor.md): find and regenerate stale completion scripts
