# Install shell completion

[Documentation](../README.md) › Guides › Shell completion

Complete `jccs` commands, flags and values with <kbd>Tab</kbd> in **Bash**, **Zsh** or **fish**.

## Contents

- [Before you start](#before-you-start)
- [Bash](#bash)
- [Zsh](#zsh)
- [fish](#fish)
- [Check the result](#check-the-result)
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

1. Save the script as `_jccs` in a folder of your own:

   ```bash
   mkdir -p ~/.zfunc
   jccs --completion zsh > ~/.zfunc/_jccs
   ```

2. Add the folder to `fpath` in `~/.zshrc`, before `compinit`:

   ```bash
   fpath=(~/.zfunc $fpath)
   autoload -Uz compinit && compinit
   ```

3. Open a new terminal. If `jccs` does not complete, delete the cache with `rm -f ~/.zcompdump*` and open a new
   terminal again.

> [!WARNING]
> The script header suggests `source <(jccs --completion zsh)` in `~/.zshrc`. Sourced this way, it resets the shell
> options set before that line to the **Zsh** defaults. Use the `fpath` method above.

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
categories and built-in rule names.

If nothing happens, check that the script loads without a syntax error:

```bash
jccs --completion bash | bash -n && echo ok
jccs --completion zsh | zsh -n && echo ok
jccs --completion fish | fish --no-execute && echo ok
```

## After an update

The script lists the flags and rules of the version that generated it. After `jccs update`, generate it again with
the same command as above. The **Bash** method that loads at start-up needs nothing: it runs `jccs` in each new
shell.

> [!NOTE]
> Completion offers built-in rule names only: custom rules of a project, fix journal IDs and release versions are
> not completed.

## See also

- [Installation](../getting-started/installation.md): put `jccs` on your `PATH`
- [Global flags](../reference/cli/global.md#--completion): exact syntax of `--completion`
- [Flags](../reference/flags.md): every flag that completion offers
