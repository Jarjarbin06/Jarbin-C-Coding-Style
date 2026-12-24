# Set up a project

[Documentation](../README.md) › Guides › Set up a project

Prepare a C project for **JCCS** in one command with `jccs init` (since 2.2.0): the `.JCCS/` directory and its
configuration from a preset (the built-in `epitech` one by default), a git hook, the shell completion, the
`.gitignore` lines and, since 3.8.0, the update notice of your shell.

## Contents

- [When to run it](#when-to-run-it)
- [Set up a project](#set-up-a-project)
- [Answer the questions](#answer-the-questions)
- [Use a preset](#use-a-preset)
- [Use a preset of an addon](#use-a-preset-of-an-addon)
- [Write your own preset](#write-your-own-preset)
- [What each step writes](#what-each-step-writes)
- [Preview with a dry run](#preview-with-a-dry-run)
- [Existing configuration and backups](#existing-configuration-and-backups)
- [Git hooks](#git-hooks)
- [Shell completion](#shell-completion)
- [Shell prompt](#shell-prompt)
- [Update notice](#update-notice)
- [Exit codes](#exit-codes)
- [Troubleshooting](#troubleshooting)
- [See also](#see-also)

## When to run it

- **On a new project:** before the first `jccs check`, to start from your preset and install a hook at once.
- **On a project created by `jccs check`:** to add a hook, the completion or a preset later. A configuration that
  nobody edited is replaced without a backup.
- **On a new machine:** to install the completion script, or to get the prompt steps, for a project you already use.

`jccs check` still creates `.JCCS/` with the built-in defaults when it is missing, without a preset and without
limits: `jccs init` is never required.

## Set up a project

Run it at the root of the project. `jccs init` does not search upward: it sets up the current directory, or the one
named with `-r <dir>`.

```bash
jccs init --hooks git --install-completion
```

In a new git repository, with `SHELL=/bin/zsh`, the output looks like this:

```text
jccs init: /home/user/project
created   .JCCS/
created   .JCCS/jccs.ini                   preset epitech
created   .JCCS/rules/
created   .JCCS/.gitignore                 cache/, logs/, fix-journal/, status
created   .gitignore                       .JCCS/cache/, .JCCS/logs/, .JCCS/status
created   .git/hooks/pre-commit            jccs check --changed-only :staged --ci --cache .JCCS/cache (executable)
created   ~/.zfunc/_jccs                   jccs --completion zsh

Next steps:
  ~/.zshrc: add fpath=(~/.zfunc $fpath) before compinit
  Run rm -f ~/.zcompdump*, then open a new terminal.
  Check the project: jccs check
```

Each line names what was done (`created`, `backed up`, `replaced`, `appended`, `inserted` or `kept`), the path, and
a detail. Paths inside the project are relative to it; paths in your home directory start with `~`. The next steps
are the things **JCCS** does not do for you, such as editing your shell start-up file.

Run the same command again and every step is `kept`:

```text
jccs init: /home/user/project
kept      .JCCS/jccs.ini                   preset epitech
kept      .gitignore                       local state already ignored
kept      .git/hooks/pre-commit            JCCS hook up to date
kept      ~/.zfunc/_jccs                   up to date

Next steps:
  ~/.zshrc: add fpath=(~/.zfunc $fpath) before compinit
  Check the project: jccs check
```

> [!NOTE]
> When a parent directory already holds `.JCCS/`, `jccs init` prints `jccs: warning: a parent directory is already a
> JCCS project: <path>; this creates a nested project` and goes on.

## Answer the questions

In a terminal, without `-y`, `jccs init` asks for what the flags did not give, on standard error:

```text
jccs init: set up /home/user/project
Presets:
c=epitech: Epitech C Coding Style
  epitech: The Epitech C coding style, strict, with the rejection limits of the Epitech automated tests (TA).
c=gnu: GNU Coding Standards
  gnu: The C style of the GNU Coding Standards as published: any minor, major or fatal finding fails.
c=linux: Linux kernel coding style
  linux: The Linux kernel coding style as published: any minor, major or fatal finding fails the run.
Default rulesets
  school: Settings shared by every project of the school.
  team: Rules of the team: school settings, shorter functions, no rule on the tests.
Preset (none, epitech, gnu, linux, school, team) [epitech]: t
Git hook (none, git, pre-commit) [none]: git
Install the zsh completion in ~/.zfunc/_jccs? [y/N]: y
Show how to add JCCS to the zsh prompt? [y/N]:
Show update notices in new terminals? [Y/n]:
```

| Question      | Answers                     | Default     | Asked when                                                                  |
|---------------|-----------------------------|-------------|-----------------------------------------------------------------------------|
| Preset        | `none` and each preset name | `epitech`   | The configuration is written and `--preset` is absent                       |
| Git hook      | `none`, `git`, `pre-commit` | `none`      | `--hooks` is absent; `git` is offered inside a git work tree only           |
| Completion    | `y`, `n`                    | `n`         | `--install-completion` is absent, `$SHELL` is supported, not loaded already |
| Prompt        | `y`, `n`                    | `n`         | `--install-prompt` is absent, `$SHELL` is supported, not loaded already     |
| Update notice | `y`, `n`                    | Your choice | No update notice flag (since 3.8.0)                                         |

- **Answers:** an empty answer takes the default, and a unique prefix is enough (`t` for `team`, `g` for `gnu`). A
  prefix that matches several answers is asked again.
- **Groups:** presets are grouped by the ruleset they select (`c=linux`); a preset without `[rulesets]` is listed
  under **Default rulesets**.
- **Mistakes:** an invalid answer is asked again. After three, the command stops with exit code `2`.
- **Update notice:** the default is `y` when `[update] notice` is `shell` or not set yet, else `n`. See
  [Update notice](#update-notice).
- **Stop:** <kbd>Ctrl</kbd>+<kbd>C</kbd> or the end of input stops with exit code `130`. Nothing is written: every
  write happens after the last answer.

With `-y`, or when standard input or output is not a terminal (a script, a CI job), no question is asked: the flags
apply, and the defaults fill the rest.

## Use a preset

A preset is a set of values and comments for `.JCCS/jccs.ini`, written once and reused for every project. List the
presets you can use:

```bash
jccs init --list-presets
```

With the two presets of [Write your own preset](#write-your-own-preset) and no addon installed, the output looks
like this:

```text
Presets (jccs init --preset <name>):
c=epitech: Epitech C Coding Style
  epitech  built-in  The Epitech C coding style, strict, with the rejection limits of the Epitech automated tests (TA).
c=gnu: GNU Coding Standards
  gnu      built-in  The C style of the GNU Coding Standards as published: any minor, major or fatal finding fails.
c=linux: Linux kernel coding style
  linux    built-in  The Linux kernel coding style as published: any minor, major or fatal finding fails the run.
Default rulesets
  school   global    Settings shared by every project of the school.
  team     global    Rules of the team: school settings, shorter functions, no rule on the tests.
                     built on: school
none: the built-in defaults.
Write your own presets in /home/user/.JCCS-global/presets/<name>.ini.
```

The presets are grouped by the ruleset they select. Each line gives the name, where the preset comes from
(`built-in` or `global`) and the first line of its description, or `invalid:` and the reason. Invalid presets are
listed last, under **Invalid**. Then set up the project with one of them:

```bash
jccs init --preset team
```

`--preset` also takes the path of a preset file (any value with a `/` or ending in `.ini`, relative to the current
directory), or `none` for the built-in defaults. Without `--preset`, the default is `epitech`.

**JCCS** ships one built-in preset per ruleset. Choose the one of the convention the project follows:

| Preset    | Choose it when                                    | Sets                                                                       |
|-----------|---------------------------------------------------|----------------------------------------------------------------------------|
| `epitech` | The project is graded by the **Epitech** TA       | `c = epitech`, `fail_on = minor`, `strict_heuristics = true`, TA limits    |
| `linux`   | The project follows the **Linux** kernel style    | `c = linux`, `fail_on = minor`, `max_errors = 0`, no limit                 |
| `gnu`     | The project follows the **GNU Coding Standards**  | `c = gnu`, `fail_on = minor`, `max_errors = 0`, no limit                   |

- **`epitech`:** selects the `epitech` ruleset, fails the run on any `minor`, `major` or `fatal` finding, counts the
  heuristic checks, and adds a `[limits]` section that says when the **Epitech** automated tests would reject the
  project: one `fatal`, one `major` or four `minor` findings. See
  [Compare with grader limits](limits.md#use-the-epitech-ta-limits).
- **`linux`** and **`gnu`:** select their ruleset and fail the run on any `minor`, `major` or `fatal` finding. Their
  guides publish no rejection threshold, so they set no limit. Their `info` review items, the questions a checker
  cannot answer, never fail the run; `jccs check --min-severity info` shows them.

Since 3.0.0, the `strict` and `relaxed` presets of 2.x are gone. To keep their settings, write them as your own
preset (see [Write your own preset](#write-your-own-preset)): `relaxed` was `fail_on = major` and `max_errors = 10`.

Every value is in the [built-in presets](../reference/preset-format.md#built-in-presets) reference.

The new `.JCCS/jccs.ini` keeps the layout of the generated file. Its header names the preset, every key the preset
sets carries the preset value and comments, and the `[rule:<id>]` and `[override:<glob>]` sections of the preset are
written active:

```ini
...
# Write a literal % as %% (configparser syntax).
# Preset: team (jccs init --preset team).
# Built on: school.
# Rules of the team: school settings, shorter functions, no rule on the tests.

[jccs]
...
# Files removed from the project entirely (vendored code, build output...).
# Leave the build output out of the project.
exclude =
    build/
    vendor/
...
# Lowest severity that makes the run fail.
# One of: info, minor, major, fatal.
# Only major and fatal findings fail the run.
fail_on = major
...
[rule:C-F4]
# Function bodies of at most 25 lines.
max_lines = 25
...
[override:tests/**]
# No function rules in the tests.
disable = C-F*
```

The file is then yours: edit it like any configuration. It does not follow later changes of the preset.

## Use a preset of an addon

Since 3.0.0, an installed [addon](addons.md) can ship presets. Their names start with the addon name,
`<addon>:<preset>`, and they are listed after the presets of **JCCS**, with the source `addon:<name>`:

```text
...
Addon cpp
  cpp:core           addon:cpp         A C++-only project checked against the C++ Core Guidelines: major and fatal findings fail the run.
  cpp:google         addon:cpp         A C++-only project checked against the Google C++ Style Guide: any minor, major or fatal finding fails.
Addon python
  python:google      addon:python      A Python project checked against the Google Python Style Guide: any minor, major or fatal finding fails.
  python:pep257      addon:python      A Python project checked against PEP 257, Docstring Conventions: any minor, major or fatal finding fails.
  python:pep8        addon:python      A Python project checked against PEP 8: any minor, major or fatal finding fails the run.
  python:relaxed     addon:python      PEP 8 with the 99-column code lines the guide allows a team that agrees: major and fatal findings fail.
                                       built on: python:pep8
...
none: the built-in defaults.
```

The wizard offers them after the others, for example `Preset (none, epitech, gnu, linux, cpp:core, cpp:google, ...)
[epitech]`. Writing one enables its addon, and the addons it requires, in `[addons] enable`, and adds one
`[addon:<name>]` block per enabled addon at the end of the file: the values of the preset, or the keys of the addon
with their default values, commented:

```bash
jccs init --preset cpp:core
```

The `cpp:core` preset of the **cpp** addon sets `standard = 20`, so its block is active:

```ini
[addons]
# Addons this project needs, as name or name with PEP 440 constraints (python>=1.0). A missing addon stops the run.
enable = cpp
...
# Settings of an enabled addon: [addon:<name>] with the keys its manifest declares (jccs addons --show <name>).

# The C++ standard the project targets: the frontend lexes it and rules gated on a standard use it.
[addon:cpp]
standard = 20
```

With `--no-addons` or `JCCS_DISABLE_ADDONS=1`, the presets of the addons are not listed and `--preset cpp:core`
stops with exit code `2`:

```text
jccs: error: Unknown preset 'cpp:core'.
hint: List the presets with: jccs init --list-presets
```

The vanilla presets also answer to `jccs:<name>`, for example `jccs init --preset jccs:epitech`.

## Write your own preset

Your presets live in `~/.JCCS-global/presets/<name>.ini`, or in the `presets/` folder of `JCCS_GLOBAL_DIR` when it is
set. A preset is a `[preset]` section followed by any section and key of `.JCCS/jccs.ini`.

1. Create the folder:

   ```bash
   mkdir -p ~/.JCCS-global/presets
   ```

2. Write a base preset, `~/.JCCS-global/presets/school.ini`:

   ```ini
   [preset]
   name = school
   description = Settings shared by every project of the school.
       Fails on major and fatal findings only.
   schema = 2

   [jccs]
   # Only major and fatal findings fail the run.
   fail_on = major
   ```

3. Write a preset built on it, `~/.JCCS-global/presets/team.ini`:

   ```ini
   [preset]
   name = team
   description = Rules of the team: school settings, shorter functions, no rule on the tests.
   schema = 2
   extends = school

   [jccs]
   # Leave the build output out of the project.
   exclude =
       build/
       vendor/

   [rules]
   # Turn off one check of the spacing rule.
   disable = C-L3:unary_operator

   [rule:C-F4]
   # Function bodies of at most 25 lines.
   max_lines = 25

   [override:tests/**]
   # No function rules in the tests.
   disable = C-F*
   ```

4. Check that both load: `jccs init --list-presets` shows them without `invalid:`.

- **`name`:** equals the file name without `.ini`; lower-case letters, digits, `-` and `_`. `none` is reserved.
- **`description`:** required; it may continue on indented lines. The first line is the one listed.
- **`schema`:** `2` since 3.0.0, or `3` since 3.5.0, which is needed for a `[suppressions]` section. A 2.x preset
  (schema 1) is refused with exit code `3`: see
  [Migrate to JCCS 3](migrating-to-3.md#update-custom-rules-and-presets).
- **`[rulesets]`:** the ruleset of each language, such as `c = linux`; it decides the group the preset is listed in.
- **`extends`:** the base preset, applied first; the keys of this preset win. Chains hold up to 8 presets.
- **Comments:** the comment lines written right above a section or a key are copied into `.JCCS/jccs.ini`.

A preset is checked like `.JCCS/jccs.ini` itself, before anything is written: an unknown key, a wrong value or an
unknown rule stops `jccs init` with exit code `3`, and the line of the problem when there is one:

```text
jccs: error: /home/user/presets/bad.ini:7: Unknown key 'fail_onn' in [jccs].
hint: Did you mean 'fail_on'?
```

Every rule is in the [preset format](../reference/preset-format.md) reference.

> [!TIP]
> Share a preset with your team as a file in a repository, and use it by path:
> `jccs init --preset ../team-presets/team.ini`.

## What each step writes

The steps always run in this order. `--dry-run` lists them without writing.

| Step               | Path                                 | Written when                                          |
|--------------------|--------------------------------------|-------------------------------------------------------|
| Project directory  | `.JCCS/`                             | It does not exist                                     |
| Configuration      | `.JCCS/jccs.ini`                     | Absent, never edited, or with `--force`               |
| Custom rules       | `.JCCS/rules/`                       | It does not exist                                     |
| Local state ignore | `.JCCS/.gitignore`                   | Absent, or a generated file missing a line            |
| Root ignore        | `.gitignore`                         | Lines missing, inside a git work tree or file present |
| Git hook           | `pre-commit` of the git hooks folder | `--hooks git`                                         |
| pre-commit entry   | `.pre-commit-config.yaml`            | `--hooks pre-commit`                                  |
| Completion script  | Path of your shell, in your home     | `--install-completion`                                |
| Prompt             | Nothing: steps are printed           | `--install-prompt`                                    |
| Update notice      | The start-up files of your shells    | `--install-update-notice`, or `y` to its question     |

The root `.gitignore` gets these lines under the comment `# JCCS local state (jccs init)`:

```text
# JCCS local state (jccs init)
.JCCS/cache/
.JCCS/logs/
.JCCS/status
```

- A line already in the file, or a path that another ignore file already ignores, is skipped. The rules of
  `.JCCS/.gitignore` do not count, so a project created by `jccs check` gets the lines too.
- When `cache_dir` points outside `.JCCS/`, its directory is added too.
- Outside a git work tree and without a `.gitignore`, the step reads `kept .gitignore not a git work tree`.
- `--no-gitignore` leaves the root `.gitignore` alone; `--gitignore`, the default, cannot be combined with it.

`jccs init` never touches your custom rules, logs, cache or fix journals. It writes a shell start-up file for the
[update notice](#update-notice) only, after a backup.

## Preview with a dry run

Add `--dry-run` to print the steps with their planned action (`create`, `backup`, `replace`, `append`, `insert`,
`keep`, `print`) and write nothing:

```bash
jccs init --hooks git --install-completion --dry-run
```

The output looks like this:

```text
jccs init: dry run, nothing is written.
create    .JCCS/
create    .JCCS/jccs.ini                   preset epitech
create    .JCCS/rules/
create    .JCCS/.gitignore                 cache/, logs/, fix-journal/, status
create    .gitignore                       .JCCS/cache/, .JCCS/logs/, .JCCS/status
create    .git/hooks/pre-commit            jccs check --changed-only :staged --ci --cache .JCCS/cache (executable)
create    ~/.zfunc/_jccs                   jccs --completion zsh
print     ~/.zshrc                         add fpath=(~/.zfunc $fpath) before compinit
print                                      run rm -f ~/.zcompdump*, then open a new terminal
```

Every refusal is found while the steps are planned, so a dry run that succeeds means the real run has no refusal
left. In a terminal, the questions are still asked first.

## Existing configuration and backups

`jccs init` compares `.JCCS/jccs.ini` with the file this version of **JCCS** generates:

| Configuration                                          | No `--preset`                                  | `--preset <name>`      | `--preset <name> --force` |
|--------------------------------------------------------|------------------------------------------------|------------------------|---------------------------|
| Absent                                                 | Created                                        | Created                | Created                   |
| Never edited (as `jccs check` or `jccs init` wrote it) | Replaced by `epitech`, or kept with its preset | Replaced, no backup    | Replaced, no backup       |
| Edited                                                 | Kept; the other steps still run                | Refused, exit code `2` | Backed up, then replaced  |

- **Replaced by `epitech`, or kept with its preset:** a file `jccs check` wrote gets the `epitech` preset; a file
  `jccs init --preset <name>` wrote (its `# Preset: <name>` header line) keeps that preset. In a terminal, the
  preset question is asked first; `none` writes the built-in defaults again.
- **Kept; the other steps still run:** the hook, the completion and the `.gitignore` lines are set up, and the preset
  question is not asked.
- **`--force` without `--preset`:** an edited file is backed up and replaced by the `epitech` preset;
  `--preset none --force` resets it to the built-in defaults.

A project created by `jccs check` and never edited takes a preset without `--force`:

```text
jccs init: /home/user/project
replaced  .JCCS/jccs.ini                   preset team (the generated file was never edited)
created   .gitignore                       .JCCS/cache/, .JCCS/logs/, .JCCS/status
```

An edited file is refused when `--preset` would replace it:

```text
jccs: error: /home/user/project is already set up (.JCCS/jccs.ini was edited).
hint: Use --force to replace it (a backup is kept).
```

With `--force`, the file is copied first:

```text
jccs init: /home/user/project
backed up .JCCS/jccs.ini                   -> .JCCS/jccs.ini.bak
replaced  .JCCS/jccs.ini                   preset school
kept      .gitignore                       local state already ignored
```

The first backup is `jccs.ini.bak`, then `jccs.ini.bak.1`, `jccs.ini.bak.2`: a backup is never overwritten. The
same rule applies to a hook or a completion file replaced with `--force`.

## Git hooks

`--hooks` installs one of the two hooks of [Git hooks](../integrations/git-hooks.md).

### Plain git hook

`jccs init --hooks git` needs a git work tree. It asks git where the `pre-commit` hook goes (linked worktrees and
`core.hooksPath` included) and writes this executable script:

```bash
#!/bin/sh
# jccs-hook: 1 (installed by jccs init 3.10.0; checked by jccs doctor)
# Checks the staged C files with JCCS. Skip it once with: git commit --no-verify
if ! command -v jccs >/dev/null 2>&1; then
    echo "jccs pre-commit hook: jccs is not on PATH; install it or commit with --no-verify" >&2
    exit 1
fi
exec jccs check --changed-only :staged --ci --cache .JCCS/cache
```

- **Without `jccs`:** the hook fails, so a missing installation never lets a commit pass unchecked.
- **Subdirectory:** when the project is `firmware/` of the repository (`jccs init -r firmware --hooks git`), the line
  `cd -- 'firmware' || exit 1` comes before `exec`.
- **Cache:** the hook reuses the result cache of your local runs, at the `cache_dir` of the configuration.
- **Existing hook:** the same script is `kept`, a hook written by `jccs init` (the `# jccs-hook:` line) is `replaced`,
  and any other hook stops the command with exit code `4`, unless you add `--force`.

### pre-commit framework

`jccs init --hooks pre-commit` adds this entry to `.pre-commit-config.yaml`, with `rev` set to the running version:

```yaml
# pre-commit configuration (created by jccs init).
repos:
  - repo: https://github.com/Jarjarbin06/Jarbin-C-Coding-Style
    rev: v3.10.0
    hooks:
      - id: jccs-check
        args: [--cache, .JCCS/cache]
```

- **No file:** it is created as above. **A `repos:` list:** the entry is `inserted` at its end, with the same
  indentation. **An entry `id: jccs-check`:** the file is `kept`, with a note when its `rev` differs.
- **Refused layouts:** no top-level `repos:` key, a flow-style list (`repos: [...]`), tabs, YAML anchors or aliases,
  several documents. The command stops with exit code `4` and prints the entry to paste by hand.
- **Next step:** while the git hook of **pre-commit** is not installed, it prints
  `Run pre-commit install, so that git runs the pre-commit framework.` **JCCS** never runs it.
- **Outside a git work tree:** the file is written after a warning, because it only runs in a repository.

## Shell completion

`jccs init --install-completion` saves the script of `jccs --completion <shell>` for the shell named by `$SHELL`:

| Shell    | File                                                                | Next step printed                              |
|----------|---------------------------------------------------------------------|------------------------------------------------|
| **Bash** | `${XDG_DATA_HOME:-~/.local/share}/bash-completion/completions/jccs` | Loaded by the **bash-completion** package      |
| **Zsh**  | `${ZDOTDIR:-~}/.zfunc/_jccs`                                        | Add `fpath=(~/.zfunc $fpath)`, clear the cache |
| **fish** | `${XDG_CONFIG_HOME:-~/.config}/fish/completions/jccs.fish`          | Open a new terminal                            |

With `SHELL=/bin/bash`, in a project already set up, `jccs init --install-completion` prints:

```text
jccs init: /home/user/project
kept      .JCCS/jccs.ini                   preset epitech
kept      .gitignore                       local state already ignored
created   ~/.local/share/bash-completion/completions/jccs jccs --completion bash

Next steps:
  Bash loads it through the bash-completion package; open a new terminal.
  Check the project: jccs check
```

- When your start-up file already loads `jccs --completion`, nothing is saved: `kept ~/.zshrc loads jccs --completion
  zsh at start-up`. When `~/.zshrc` already mentions `.zfunc`, the `fpath` step is left out.
- A script generated by any version of **JCCS** is replaced; any other file stops the command with exit code `4`,
  unless you add `--force`.
- Another shell, or no `HOME`, stops the command with exit code `4`:
  `Cannot install the completion: no supported shell (SHELL=/bin/sh).`

See [Shell completion](shell-completion.md) for the manual methods.

## Shell prompt

`jccs init --install-prompt` writes nothing. It prints the steps of [Shell prompt](../integrations/shell-prompt.md) for your
shell:

```text
Next steps:
  Run jccs prompt --shell bash > ~/.jccs-prompt.bash.
  ~/.bashrc: add source ~/.jccs-prompt.bash after any prompt theme
  Check the project: jccs check
```

For **fish**, the step prints the command that saves the snippet in `~/.config/fish/conf.d/jccs-prompt.fish`, which
**fish** loads by itself.
When your start-up file already loads the segment, the step is `kept`. Without a supported `$SHELL`, it prints the
command with `--shell <bash|zsh|fish|p10k>` to adapt.

## Update notice

Since 3.8.0, **JCCS** can print a line in each new terminal when a new release exists (see
[Get told about new releases](updating.md#get-told-about-new-releases)). Two flags add or remove the block that prints
it, at the end of `~/.bashrc`, `${ZDOTDIR:-~}/.zshrc` and `${XDG_CONFIG_HOME:-~/.config}/fish/config.fish`:

| Flag                      | Effect                                                                             |
|---------------------------|------------------------------------------------------------------------------------|
| `--install-update-notice` | Adds the block for each shell found, after a backup; sets `[update] notice = shell` |
| `--remove-update-notice`  | Removes exactly the block, after a backup; sets `[update] notice = output`          |

Alone, or with `--dry-run`, they do only this step: no `.JCCS/` is created and the current folder does not need to be
a project. The choice is stored in `~/.JCCS-global/config.ini`.

```bash
jccs init --install-update-notice
```

The output looks like this:

```text
jccs init: update notice
  update notice added to /home/user/.bashrc (backup .bashrc.bak-20261222T104315Z)
  update notice added to /home/user/.zshrc
```

- **Files:** the start-up file of each shell found on your `PATH` that exists, and the one of `$SHELL`, created when
  missing. A new file has no backup.
- **Again:** a second run prints `update notice already in place`; a block of an older **JCCS** is rewritten, and the
  line reads `update notice updated in <file>`.
- **Removal:** `jccs init --remove-update-notice` prints `update notice removed from <file> (backup ...)` for each
  file, or `no update notice to remove`. It removes the lines from `# >>> jccs update notice >>>` to
  `# <<< jccs update notice <<<` and nothing else.
- **Dry run:** `--dry-run` prints `would change <file>` for each file and writes nothing.
- **Broken block:** a start marker without its end marker is left as it is:
  `update notice left as is (no end marker) in <file>`. See
  [Troubleshooting](../troubleshooting.md#update-notice-block-without-end-marker).

The two flags cannot be used together (exit code `2`). With other flags, such as `--preset`, the step runs after the
project steps. Without them, in a terminal and without `-y`, the wizard asks `Show update notices in new terminals?`,
with your current choice as the default.

## Exit codes

| Exit code | Meaning                                                                                                     |
|----------:|-------------------------------------------------------------------------------------------------------------|
| `0`       | Set up, also when every step was `kept`, or the dry run or the preset list printed                          |
| `1`       | Internal error in **JCCS**                                                                                  |
| `2`       | Bad flags, unknown preset, `-r` not a directory, `--preset` on an edited configuration, 3 invalid answers   |
| `3`       | The preset is invalid                                                                                       |
| `4`       | No git work tree for `--hooks git`, a foreign hook or completion file, an unsupported layout, a write error |
| `130`     | Interrupted (<kbd>Ctrl</kbd>+<kbd>C</kbd>, or the end of input in the questions)                            |

A write error stops the run with exit code `4`. The steps printed before it are done, each complete on its own; the
others are not.

## Troubleshooting

| Message or problem                                              | Cause and fix                                                  |
|-----------------------------------------------------------------|----------------------------------------------------------------|
| `... is already set up (.JCCS/jccs.ini was edited).`            | Drop `--preset`, or add `--force` to replace it after a backup |
| `Unknown preset 'tem'.`                                         | Use a name of `jccs init --list-presets`                       |
| `No preset file at './nope.ini'.`                               | A value with `/` or `.ini` is a path: check it                 |
| `<file>:<line>: ...` with exit code `3`                         | Correct the preset at that line: see the preset format         |
| `... preset schema 1 is from JCCS 2.x; ...`                     | Set `schema = 2` and update its rule IDs                       |
| `--hooks git needs a git work tree, ...`                        | Run `git init` first, or use `--hooks pre-commit`              |
| `... is a pre-commit hook that jccs did not write.`             | Use `--hooks pre-commit`, or `--force` to replace it           |
| `Cannot edit .pre-commit-config.yaml: ...`                      | Paste the entry of the hint under `repos:` yourself            |
| `Cannot install the completion: no supported shell (SHELL=...)` | Use `jccs --completion <shell>` by hand                        |
| `No valid answer after 3 attempts.`                             | Give the choices as flags, or run `jccs init -y`               |
| The preset question is not asked                                | `--preset` or `-y` is given, or the configuration is kept      |

The messages are explained in [Troubleshooting](../troubleshooting.md#project-is-already-set-up).

## See also

- [`jccs init` reference](../reference/cli/init.md): every flag of `jccs init`
- [Preset format](../reference/preset-format.md): every rule of a preset file
- [Configuration file](../reference/configuration-file.md): the keys a preset can set
- [Git hooks](../integrations/git-hooks.md): how the hooks check the staged files
- [Doctor](doctor.md): check the hook, the completion and the project afterwards
