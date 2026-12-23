# Frequently asked questions

[Documentation](README.md) › FAQ

Short answers about what **JCCS** is, what it covers, where it runs and how to get help. For an error message, see
[Troubleshooting](troubleshooting.md) instead.

## Contents

- [Relation with the official checker](#relation-with-the-official-checker)
- [Covered version of the coding style](#covered-version-of-the-coding-style)
- [Other coding styles](#other-coding-styles)
- [Supported platforms and Python](#supported-platforms-and-python)
- [Licence](#licence)
- [Files written without fix](#files-written-without-fix)
- [What to commit from .JCCS](#what-to-commit-from-jccs)
- [Changes to shell start-up files](#changes-to-shell-start-up-files)
- [Offline use](#offline-use)
- [Reporting a bug](#reporting-a-bug)
- [See also](#see-also)

## Relation with the official checker

**JCCS** is an unofficial tool: it is not the official **Epitech** checker and does not claim to give the same
results. Its results are advisory: a project that passes `jccs check` can still get remarks from the official
checker or from a reviewer, and the reverse.

Use **JCCS** to find and fix style problems early. Treat its review items as questions for you, not as verdicts.
The same holds for the `Limits (Epitech TA)` line of the `epitech` preset: it compares the findings of
**JCCS** with the usual thresholds of the automated tests, and the official count can differ. See
[Compare with grader limits](guides/limits.md).

## Covered version of the coding style

Each rule of the `epitech` ruleset records the item of the **Epitech C Coding Style** it implements and the version
of the document it follows. `jccs rule --show <rule>` prints them on its `epitech:` line:

```bash
jccs rule --show C-L3
```

The output starts like this; `v8` is the version of the document:

```text
C-L3 - Spaces
id: jccs:epitech/layout_inside_a_function_scope/spaces
...
epitech: C-L3 (v8, banana: full)
```

The [rule reference](reference/rules/README.md) lists every rule of the current version. `jccs info` prints the
number of rules and checks your installation has, and `jccs info --rules-count` details them:

```bash
jccs info --rules-count
```

The output starts like this:

```text
categories: 9
rules: 126 (126 built-in, 0 custom)
checks: 240 (130 fixable)
...
```

## Other coding styles

Since 3.0.0, **JCCS** checks C against one ruleset per run: the **Epitech C Coding Style** (`epitech`, the default),
the **Linux** kernel coding style (`linux`) or the **GNU Coding Standards** (`gnu`). The `linux` and `gnu` rulesets
cover their whole guide: the same categories as the **Epitech C Coding Style**, plus syntax and naming. Each rule
prints the section of its guide on a `guide:` line of `jccs rule --show`, such as
`guide: 2) Breaking long lines and strings` for `CLINUX-F1`, and `jccs rule --list-rulesets` prints how many rules
each ruleset has:

```bash
jccs rule --list-rulesets
```

The output starts like this:

```text
RULESET       LANGUAGE  PREFIX   RULES  STATE
jccs:epitech  c         C-          42  selected, default
...
```

What a checker cannot decide, such as whether a name is meaningful, becomes an `info` review item: a question for you
to answer. Review items are hidden by default; `jccs check --min-severity info` shows them. See
[Select rules](guides/selecting-rules.md#choose-a-ruleset).

Makefiles are checked by their own ruleset, `make`, only while C uses `epitech`: the `linux` and `gnu` guides say
nothing about Makefiles. See [Makefiles](guides/selecting-rules.md#makefiles) to check them with another ruleset.

Other languages than C and Makefiles come from addons, packages named `jccs-<name>` that a project enables in
`[addons] enable`. The official addons (`jccs-cpp`, `jccs-python`, `jccs-typescript`) live in the repository of
**JCCS** but are separate packages: the `jarbin-c-coding-style` package itself contains none. See
[Use addons](guides/addons.md). To add a language or a style yourself, write an addon from the sample addon of the
repository: see [Write addons](addons/README.md).

## Supported platforms and Python

| Requirement        | Why                                                                     |
|--------------------|-------------------------------------------------------------------------|
| **Python**         | Version set by `requires-python` in `pyproject.toml`, see `--check-env` |
| **pipx**           | Installs **JCCS** from **PyPI** in its own environment                  |
| **git** (optional) | `.gitignore` support and `--changed-only`                               |
| `make` and `bash`  | Only for a checkout install: `make install` creates the environment     |
| **uv**             | Only for a checkout install; `make install` installs it if missing      |

**JCCS** supports **Linux** only. macOS is not tested yet, and the launcher does not run on native **Windows**. Since
3.8.0, each release also has a portable archive for **Linux** x86_64 with its own **Python**: see
[Install from the archive](getting-started/installation.md#install-from-the-archive).

## Licence

**JCCS** is free software under the **GNU General Public License**, version 3 or later (`GPL-3.0-or-later`). The full
text is in [LICENSE](../LICENSE). To print the licence and the path of that file:

```bash
jccs info --license
```

The output starts like this; the last line gives the path of the file in your installation:

```text
GPL-3.0-or-later
This program is free software: you can redistribute it and/or modify it under the terms of the GNU General Public License as published by the Free Software Foundation, either version 3 of the License, or (at your option) any later version. It comes with ABSOLUTELY NO WARRANTY.
Full text: https://www.gnu.org/licenses/gpl-3.0.html
...
```

## Files written without fix

`jccs check` never changes your sources without `--fix` or `--rollback`. It does write these files:

| File                                        | When                                                 |
|---------------------------------------------|------------------------------------------------------|
| `.JCCS/`, `.JCCS/jccs.ini`, `.JCCS/rules/`  | First run in a project, when `.JCCS/` does not exist |
| `.JCCS/.gitignore`                          | First run in a project                               |
| `.JCCS/logs/`                               | Every run, unless `--no-log`                         |
| `.JCCS/status`                              | Every run, except `--ci`, `--stdin`, `--fix --diff`  |
| History in `~/.JCCS-global/`                | Every full run, without `--no-history` or `--ci`     |
| `.JCCS/cache/`                              | Every run, unless the cache is off (since 2.1.0)     |
| Report files                                | `--output` and `--report`                            |
| The baseline file                           | `--baseline-write <path>` (since 3.8.0)              |
| GitHub job summary and outputs              | `--ci` inside **GitHub Actions**                     |

`jccs rule` changes `.JCCS/jccs.ini` or the rule files of `.JCCS/rules/` when you ask it to (`--set`, `--enable`,
`--create`...). `jccs init` writes `.JCCS/`, the root `.gitignore`, a hook and a completion script, only when you run
it; `--dry-run` lists them first. `jccs check --fix --diff` prints the changes and writes nothing, and
`jccs check --fix -i` writes only the fixes you accept.

`jccs explain` only reads: it never creates `.JCCS/`. `jccs watch` writes what `jccs check` writes at each run, except
the history, and never changes your sources: it has no `--fix`. Since 3.8.0, any command run in a terminal may also
write the update state in `~/.local/state/jccs/` (see [Offline use](#offline-use)).

## What to commit from .JCCS

Commit `.JCCS/jccs.ini` and `.JCCS/rules/`: they hold the settings and custom rules every member of the project
shares. Since 3.8.0, commit the [baseline](guides/adopting.md) file too, such as `.JCCS/baseline.json`, when the
project uses one. The `.JCCS/.gitignore` that **JCCS** creates keeps the local state out of git: run logs, fix
journals and cache.

## Changes to shell start-up files

**JCCS** writes in a shell start-up file for one thing only: the update notice block, since 3.8.0. It does so after
you answer yes to `Show a line in new terminals when a JCCS update is available? [Y/n]`, or when you run
`jccs init --install-update-notice` or accept the repair of `jccs doctor --fix`.

- **Files:** `~/.bashrc`, `${ZDOTDIR:-~}/.zshrc` and `${XDG_CONFIG_HOME:-~/.config}/fish/config.fish`, for each of
  those shells found on your `PATH`, plus the shell of `$SHELL`.
- **Content:** a block between `# >>> jccs update notice >>>` and `# <<< jccs update notice <<<`, which prints the
  file `~/.local/state/jccs/update-notice` when it exists. It runs no program: see
  [The line in new terminals](guides/updating.md#the-line-in-new-terminals).
- **Backup:** each change keeps a copy, `<file>.bak-<time>`, next to the file.

Remove the block from every file with:

```bash
jccs init --remove-update-notice
```

The completion and the prompt segment are never added to a start-up file: `jccs init` prints the line to add, and
you add it yourself. See [Remove the update notice by hand](troubleshooting.md#remove-the-update-notice-by-hand) when
**JCCS** is already uninstalled.

## Offline use

`jccs check`, `jccs watch`, `jccs rule`, `jccs explain`, `jccs info` and `jccs test` never use the network themselves.
`jccs update` and the update check of `jccs doctor` contact the release server (`jccs doctor --offline` skips it), so
**JCCS** works on a machine without network access once it is installed. In [`jccs ui`](guides/ui.md), only
**System** > **Update** and the update check of **System** > **Doctor** (without **Offline**) use the network.

Since 3.8.0, a command run in a terminal also starts a background update check once a day; offline, it fails silently
and is tried again the next day. Turn it off with `[update] check = false` in `~/.JCCS-global/config.ini`, or with
`JCCS_NO_UPDATE_CHECK=1`.

## Reporting a bug

`jccs info` prints the project home page and the contact address of the author:

```bash
jccs info
jccs info --contact
```

Report the bug on the project home page, or by mail to the contact address. Include:

- the output of `jccs info --json`, which gives the version, the build and the runtime;
- the command you ran and its full output, with `NO_COLOR=1` set;
- a small C file that shows the problem, or the line of the finding.

When `jccs` prints `jccs: internal error`, run the command again with `JCCS_DEBUG=1` set to get the Python traceback,
and add it to the report.

## See also

- [Troubleshooting](troubleshooting.md): error messages, their cause and their fix
- [Findings and review items](concepts/findings-and-review-items.md): what the results mean and what fails a run
- [Installation](getting-started/installation.md): install **JCCS** with **pipx**, from the archive or from a checkout
- [Rules](reference/rules/README.md): every ruleset, its rules and the item of the guide each rule covers
