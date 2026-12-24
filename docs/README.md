# Documentation

[Documentation](README.md)

**JCCS** checks that C sources follow the **Epitech C Coding Style**, the **Linux** kernel coding style, the **GNU
Coding Standards** or your own rules, checks other languages through addons, and fixes the safe cases. This page is
the entry point: start with the section that matches what you need.

> [!NOTE]
> **JCCS** is an unofficial tool. Its results are advisory and may differ from the official Epitech checker.

## Contents

- [Start here](#start-here)
- [Guides](#guides)
- [Integrations](#integrations)
- [Addon authors](#addon-authors)
- [Reference](#reference)
- [Concepts](#concepts)
- [Help](#help)

## Start here

Tutorials, to read in order the first time you use `jccs`.

| Page                                                 | You learn to                                        |
|------------------------------------------------------|-----------------------------------------------------|
| [Installation](getting-started/installation.md)      | Install `jccs` and check that it works              |
| [First check](getting-started/first-check.md)        | Run `jccs check` on a project and read the report   |
| [First fix](getting-started/first-fix.md)            | Preview, apply and undo the safe fixes              |

## Guides

How-to guides, one task per page.

| Page                                              | Task                                                        |
|---------------------------------------------------|-------------------------------------------------------------|
| [Set up a project](guides/init.md)                | Create `.JCCS/` from a preset, with hooks and completion    |
| [Configuration](guides/configuration.md)          | Configure a project with `.JCCS/jccs.ini`                   |
| [Grader limits](guides/limits.md)                 | Tell whether the Epitech TA would accept the project        |
| [Selecting rules](guides/selecting-rules.md)      | Choose a ruleset, run only some rules, or tune them         |
| [Custom rules](guides/custom-rules.md)            | Create and manage your own rules with `jccs rule`           |
| [Reports](guides/reports.md)                      | Choose formats and layouts, see what changed, run in CI     |
| [Fixing](guides/fixing.md)                        | Fix files safely, confirm each fix, and undo a fix run      |
| [Formatting](guides/formatting.md)                | Apply the layout fixes only, and check the layout in CI     |
| [Caching](guides/caching.md)                      | Speed up checks by reusing the results of unchanged files   |
| [Reviewing](guides/reviewing.md)                  | Handle the review items that need a human decision          |
| [Suppressions](guides/suppressing-findings.md)    | Mark one finding as intended with a comment in the code     |
| [Adopting](guides/adopting.md)                    | Hide known findings and check only the changed lines        |
| [Updating](guides/updating.md)                    | Update, pin or roll back `jccs`                             |
| [Migrating to 3](guides/migrating-to-3.md)        | Update a project, its scripts and CI from **JCCS** 2.x      |
| [Shell completion](guides/shell-completion.md)    | Complete commands and flags in bash, zsh and fish           |
| [History](guides/history.md)                      | Follow the findings and the score of a project over time    |
| [Cleaning](guides/cleaning.md)                    | Reset `.JCCS/`, back it up, restore it, delete old backups  |
| [Understand a rule](guides/explaining.md)         | Learn why a rule exists, how it is set and how to fix it    |
| [Statistics](guides/statistics.md)                | See which rules, files and folders have the most findings   |
| [Score](guides/score.md)                          | Score a project, show a badge and gate a pipeline on it     |
| [Doctor](guides/doctor.md)                        | Check the installation, shell files and project, and repair |
| [Watch](guides/watch.md)                          | Check the project again after every change, until you stop  |
| [Terminal UI](guides/ui.md)                       | Run every command from one full-screen terminal application |
| [Addons](guides/addons.md)                        | Install, enable and configure addons for other languages    |

## Integrations

How-to guides for the tools around your code.

| Page                                         | Tool                                                  |
|----------------------------------------------|-------------------------------------------------------|
| [GitHub Actions](integrations/ci-github.md)  | Check every push and pull request on GitHub           |
| [GitLab CI](integrations/ci-gitlab.md)       | Check every pipeline on GitLab                        |
| [Other CI](integrations/ci-other.md)         | Any other CI service                                  |
| [CI trust model](integrations/ci-trust.md)   | What a CI run can and cannot be trusted with          |
| [Git hooks](integrations/git-hooks.md)       | Check staged files before each commit                 |
| [Editors](integrations/editors/README.md)    | See findings in VS Code, Vim, Neovim, Emacs and CLion |
| [Shell prompt](integrations/shell-prompt.md) | Show the last result in your Bash, Zsh or fish prompt |

## Addon authors

How to write, test and release an addon that teaches **JCCS** a new language, rulesets, rules and fixers. Start with
[Write addons](addons/README.md).

| Page                                                     | You learn to                                           |
|----------------------------------------------------------|--------------------------------------------------------|
| [Write an addon](addons/writing-an-addon.md)             | Build an addon from the sample, test it and release it |
| [Manifest](addons/manifest.md)                           | Fill every field of the manifest                       |
| [Frontend](addons/frontend.md)                           | Analyse the files of a language and verify the fixes   |
| [Primitives and fixers](addons/primitives-and-fixers.md) | Write the checks and fixes that rule files use         |
| [Test an addon](addons/testing.md)                       | Check the contract, run checks in memory, self-test    |

## Reference

Exact descriptions, looked up rather than read. The pages marked generated are built from the code.

| Page                                                          | Describes                                           |
|---------------------------------------------------------------|-----------------------------------------------------|
| [Flags](reference/flags.md)                                   | Every flag of every command (generated)             |
| [Global flags](reference/cli/global.md)                       | Flags accepted before any subcommand (generated)    |
| [`jccs check`](reference/cli/check.md)                        | The check command (generated)                       |
| [`jccs format`](reference/cli/format.md)                      | The format command (generated)                      |
| [`jccs watch`](reference/cli/watch.md)                        | The watch command (generated)                       |
| [`jccs rule`](reference/cli/rule.md)                          | The rule command (generated)                        |
| [`jccs info`](reference/cli/info.md)                          | The info command (generated)                        |
| [`jccs update`](reference/cli/update.md)                      | The update command (generated)                      |
| [`jccs test`](reference/cli/test.md)                          | The test command (generated)                        |
| [`jccs history`](reference/cli/history.md)                    | The history command (generated)                     |
| [`jccs prompt`](reference/cli/prompt.md)                      | The prompt command (generated)                      |
| [`jccs explain`](reference/cli/explain.md)                    | The explain command (generated)                     |
| [`jccs stats`](reference/cli/stats.md)                        | The stats command (generated)                       |
| [`jccs score`](reference/cli/score.md)                        | The score command (generated)                       |
| [`jccs doctor`](reference/cli/doctor.md)                      | The doctor command (generated)                      |
| [`jccs init`](reference/cli/init.md)                          | The init command (generated)                        |
| [`jccs ui`](reference/cli/ui.md)                              | The terminal UI command (generated)                 |
| [`jccs addons`](reference/cli/addons.md)                      | The addons command (generated)                      |
| [Rules](reference/rules/README.md)                            | Every ruleset and its rules (generated)             |
| [Configuration file](reference/configuration-file.md)         | Every key of `.JCCS/jccs.ini`                       |
| [Rule file format](reference/rule-file-format.md)             | The schema of rule files                            |
| [Preset format](reference/preset-format.md)                   | The format of the presets of `jccs init`            |
| [Report formats](reference/report-formats.md)                 | What each report format contains                    |
| [Exit codes](reference/exit-codes.md)                         | What each exit code means                           |
| [Environment variables](reference/environment-variables.md)   | The variables `jccs` reads                          |
| [API reference](reference/api/README.md)                      | The `jccs_api` package of addons (generated)        |

## Concepts

Explanations of why **JCCS** works the way it does.

| Page                                                                | Explains                                          |
|---------------------------------------------------------------------|---------------------------------------------------|
| [How JCCS works](concepts/how-jccs-works.md)                        | From the files on disk to the exit code           |
| [Findings and review items](concepts/findings-and-review-items.md)  | Severities, detection and what fails a run        |
| [Safe fixes](concepts/safe-fixes.md)                                | Why only some fixes are applied, and how          |

## Help

- [Troubleshooting](troubleshooting.md): symptoms, their cause and the fix.
- [FAQ](faq.md): short answers on the official checker, compatibility and the licence.
- [Style guide](STYLE.md): the rules these pages follow, for contributors.

## See also

- [Installation](getting-started/installation.md): the first step if `jccs` is not installed yet
- [Flags](reference/flags.md): every flag on one page
- [Troubleshooting](troubleshooting.md): when something does not work
