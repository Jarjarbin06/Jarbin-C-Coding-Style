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

The [rule reference](reference/rules/README.md) lists every rule of the current version. `jccs info` prints the
number of rules and checks your installation has.

## Other coding styles

Since 3.0.0, **JCCS** checks C against one ruleset per run: the **Epitech C Coding Style** (`epitech`, the default),
the **Linux** kernel coding style (`linux`) or the **GNU Coding Standards** (`gnu`). The `linux` and `gnu` rulesets
cover their whole guide: the same categories as the **Epitech C Coding Style**, plus syntax and naming. Each rule
prints the section of its guide on a `guide:` line of `jccs rule --show`, and `jccs rule --list-rulesets` prints how
many rules each ruleset has.

What a checker cannot decide, such as whether a name is meaningful, becomes an `info` review item: a question for you
to answer. Review items are hidden by default; `jccs check --min-severity info` shows them. See
[Select rules](guides/selecting-rules.md#choose-a-ruleset).

Makefiles are checked by their own ruleset, `make`, only while C uses `epitech`: the `linux` and `gnu` guides say
nothing about Makefiles. See [Makefiles](guides/selecting-rules.md#makefiles) to check them with another ruleset.

Other languages than C and Makefiles come from addons, packages named `jccs-<name>` that a project enables in
`[addons] enable`. **JCCS** itself ships none. See [Use addons](guides/addons.md). To add a language or a style
yourself, write an addon from the sample addon of the repository: see [Write addons](addons/README.md).

## Supported platforms and Python

| Requirement        | Why                                                                     |
|--------------------|-------------------------------------------------------------------------|
| **Python**         | Version set by `requires-python` in `pyproject.toml`, see `--check-env` |
| **pipx**           | Installs **JCCS** from **PyPI** in its own environment                  |
| **git** (optional) | `.gitignore` support and `--changed-only`                               |
| `make` and `bash`  | Only for a checkout install: `make install` creates the environment     |
| **uv**             | Only for a checkout install; `make install` installs it if missing      |

**JCCS** supports **Linux** only. macOS is not tested yet, the launcher does not run on native **Windows**, and no
binary release exists yet.

## Licence

**JCCS** is free software under the **GNU General Public License**, version 3 or later (`GPL-3.0-or-later`). The full
text is in [LICENSE](../LICENSE). To print the licence and the path of that file:

```bash
jccs info --license
```

## Files written without fix

`jccs check` never changes your sources without `--fix` or `--rollback`. It does write these files:

| File                                        | When                                                 |
|---------------------------------------------|------------------------------------------------------|
| `.JCCS/`, `.JCCS/.jccs.ini`, `.JCCS/rules/` | First run in a project, when `.JCCS/` does not exist |
| `.JCCS/logs/`                               | Every run, unless `--no-log`                         |
| `.JCCS/cache/`                              | Every run, unless the cache is off (since 2.1.0)     |
| Report files                                | `--output` and `--report`                            |
| GitHub job summary and outputs              | `--ci` inside **GitHub Actions**                     |

`jccs rule` changes `.JCCS/.jccs.ini` or the rule files of `.JCCS/rules/` when you ask it to (`--set`, `--enable`,
`--create`...). `jccs init` writes `.JCCS/`, the root `.gitignore`, a hook and a completion script, only when you run
it; `--dry-run` lists them first. `jccs check --fix --diff` prints the changes and writes nothing, and
`jccs check --fix -i` writes only the fixes you accept. `jccs explain` only reads: it never creates `.JCCS/`.
`jccs watch` writes what `jccs check` writes at each run, except the history, and never changes your sources: it has
no `--fix`.

## What to commit from .JCCS

Commit `.JCCS/.jccs.ini` and `.JCCS/rules/`: they hold the settings and custom rules every member of the project
shares. The `.JCCS/.gitignore` that **JCCS** creates keeps the local state out of git: run logs, fix journals and
cache.

## Offline use

`jccs check`, `jccs watch`, `jccs rule`, `jccs explain`, `jccs info` and `jccs test` never use the network. Only
`jccs update` contacts the release server, so **JCCS** works on a machine without network access once it is
installed. In [`jccs ui`](guides/ui.md), only **System** > **Update** and the update check of **System** > **Doctor**
(without **Offline**) use the network.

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
- [Installation](getting-started/installation.md): install **JCCS** from the checkout
- [Rules](reference/rules/README.md): every ruleset, its rules and the item of the guide each rule covers
