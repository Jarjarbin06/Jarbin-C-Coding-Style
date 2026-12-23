# Configure a project

[Documentation](../README.md) › Guides › Configuration

Set the files, thresholds, rule arguments and active rules of a project in `.JCCS/jccs.ini`, so that every run and
every team member uses the same settings.

## Contents

- [Before you start](#before-you-start)
- [Create the configuration file](#create-the-configuration-file)
- [Choose the files to check](#choose-the-files-to-check)
- [Set the failure threshold](#set-the-failure-threshold)
- [Set grader limits](#set-grader-limits)
- [Choose the ruleset](#choose-the-ruleset)
- [Enable addons and languages](#enable-addons-and-languages)
- [Change rule arguments](#change-rule-arguments)
- [Use .editorconfig](#use-editorconfig)
- [Turn rules on and off](#turn-rules-on-and-off)
- [Set up the result cache](#set-up-the-result-cache)
- [Hide the known findings](#hide-the-known-findings)
- [Limit the memory of a check](#limit-the-memory-of-a-check)
- [Choose the report layout](#choose-the-report-layout)
- [Set watch defaults](#set-watch-defaults)
- [Set your UI preferences](#set-your-ui-preferences)
- [Check the resolved configuration](#check-the-resolved-configuration)
- [Combine with command-line flags](#combine-with-command-line-flags)
- [See also](#see-also)

## Before you start

- **JCCS** runs in your project: see [Installation](../getting-started/installation.md).
- You know the rule IDs you want to change: `jccs rule --list` prints them, with their arguments and current values.

## Create the configuration file

**JCCS** creates the `.JCCS/` directory the first time `jccs check` or `jccs rule` runs in a project. It never
overwrites a file that already exists there.

```bash
jccs rule --list
```

The directory then holds:

```text
.JCCS/
├── .gitignore      Local state never committed: cache/, logs/, fix-journal/, status
├── jccs.ini        Project configuration
└── rules/          Custom rules, <category>/<name>.ini
```

The generated `jccs.ini` lists every key of `[jccs]`, `[paths]`, `[rules]`, `[rulesets]`, `[addons]`, `[history]`,
`[limits]`, `[watch]` and `[suppressions]` with its default value. Then come one commented `[rule:<id>]` block per
built-in rule of every ruleset with its arguments and defaults, and commented `[override:<glob>]`, `[files]` and
`[addon:<name>]` examples. Uncomment and edit what you need.
Commit `.JCCS/jccs.ini` and `.JCCS/rules/` with your code.

Since 2.2.0, `jccs init` creates the same directory on purpose, from the built-in `epitech` preset unless you name
another one with `--preset <name>`: the built-in `linux` or `gnu` (each selects its ruleset), or one of your own. A
preset is a set of values and comments, built-in or written by your team, for any key of the file. The file is then
edited like any other. See [Set up a project](init.md#use-a-preset).

Files written since 3.9.1 say `version = 7` in `[jccs]` (`6` since 3.9.0, `5` since 3.8.0, `4` since 3.5.0, `3`
since 3.0.0). A file of **JCCS** 2.x (`version = 1` or `2`) stops every command with exit code `3`: update it as
[Migrate to JCCS 3](migrating-to-3.md) shows.

**JCCS** looks for the project root from the working directory upwards: the first directory that holds `.JCCS/` or
`.git` is the root. The search stops at the root of the git repository, so a `.JCCS/` above it is never used.

> [!NOTE]
> The file is read with **Python** `configparser` syntax: write a literal `%` as `%%`. A list is either one item per
> indented line or comma-separated on one line. An empty value means "not set": the default applies.

The [configuration file reference](../reference/configuration-file.md) lists every section and key.

## Choose the files to check

Use the `[jccs]` keys `exclude` and `include`, with globs relative to the project root:

```ini
[jccs]
exclude =
    lib/vendor/**
include =
```

| Key             | Effect                                                                         |
|-----------------|--------------------------------------------------------------------------------|
| `exclude`       | Files removed from the project entirely (vendored code, build output)          |
| `include`       | Only files matching these globs are analysed; the others stay in the context   |
| `use_gitignore` | In a git repository, skip the files git ignores                                |
| `max_file_size` | Files larger than this number of bytes are listed but not loaded               |

Files outside `include` are still read, so rules that look across files (such as unused functions) see the whole
project. Excluded files are not read at all.

## Set the failure threshold

The `[jccs]` keys `fail_on` and `max_errors` decide when `jccs check` returns exit code `84`:

```ini
[jccs]
fail_on = major
max_errors = 10
```

- **`fail_on`:** the lowest severity that counts: `info`, `minor`, `major` or `fatal`.
- **`max_errors`:** the number of counted findings tolerated before the run fails. Raise it while you adopt
  **JCCS** on an existing project, then lower it.
- **`strict_heuristics`:** `true` lets heuristic findings count. Manual review items never count.

## Set grader limits

Since 2.2.0, the `[limits]` section tells whether a grader that tolerates some findings per severity would accept the
project. The built-in `epitech` preset sets the limits of the **Epitech** automated tests:

```ini
[limits]
name = Epitech TA
fatal = 0
major = 0
minor = 3
info =
```

Each value is the number of findings of that severity tolerated; an empty value means no limit. A severity over its
limit makes `jccs check` exit with `84`, whatever `fail_on` and `max_errors`, and the output ends with a
`Limits (Epitech TA): ACCEPTED` or `REJECTED` line:

```text
Result: FAILED (1 finding(s) >= minor exceeded max_errors 0; Epitech TA limits respected (fatal 0/0, major 0/0, minor 1/3))
Limits (Epitech TA): ACCEPTED - fatal 0/0, major 0/0, minor 1/3 (findings/tolerated). Epitech TA would accept this project.
```

[Compare with grader limits](limits.md) covers the verdict, the reports and CI.

## Choose the ruleset

Since 3.0.0, the `[rulesets]` section names the ruleset each language is checked against. C uses `epitech` by
default; `linux` and `gnu` are the other choices:

```ini
[rulesets]
c = linux
```

Only the rules of the selected ruleset run, with your custom rules. The `linux` and `gnu` rulesets cover their whole
guide; what a checker cannot decide becomes an `info` review item, shown with `--min-severity info` and not counted
by default. `jccs rule --list-rulesets` lists the rulesets and the one in use, and `--ruleset` chooses another one
for a single run. See [Select rules](selecting-rules.md#choose-a-ruleset).

## Enable addons and languages

Since 3.0.0, addons bring other languages. A project enables the addons it needs in `[addons]`, sets their options in
`[addon:<name>]`, and can restrict the checked languages in `[jccs] languages`:

```ini
[jccs]
languages = c, make, python

[addons]
enable = python>=1.0

[addon:python]
target_version = 3.10
```

`jccs addons --show <name>` lists the `[addon:<name>]` keys of an addon. The run then names the addons it loaded:

```text
Addons: python 1.4.0

a.py:1:1: minor [PYPEP8-P801] missing docstring in public module 'a.py'
a.py:1:2: minor [PYPEP8-E225] missing whitespace around operator '='
main.c:1:1: minor [C-G1:c_header] missing or invalid standard header
...
```

`[files]` gives a language to files whose name does not tell it, or `none` to keep them out of every language:

```ini
[files]
*.inl = c:header
build/generated/*.c = none
```

Since 3.9.0, [`jccs ui`](ui.md) lists `[files]` in **Project** > **Configuration**: press `l` to add a glob, then pick
its value among `none`, the languages and the `<language>:<kind>` forms of the installed addons. An entry whose value
the run does not know is shown as invalid.

An addon is enabled by the project only. To keep one off on your machine, list it in `[addons] disable` of
`~/.JCCS-global/config.ini`. [Use addons](addons.md) covers installing, versions and turning addons off.

## Change rule arguments

Rules with arguments (a line limit, a nesting depth) read them from a `[rule:<id>]` section. The section name is the
rule code (`C-C1`), its qualified ID (`jccs:epitech/control_structures/conditional_branching`) or an alias:

```ini
[rule:C-C1]
max_depth = 4
```

You can also write the value from the command line. `jccs rule --set` validates it, adds the key to the right section
and keeps the rest of the file as it is:

```bash
jccs rule --set C-C1 max_depth 4
```

It prints the section it wrote, under the qualified rule ID, and the file:

```text
[rule:jccs:epitech/control_structures/conditional_branching] max_depth = 4  (/home/user/project/.JCCS/jccs.ini)
```

A `[rule:<id>]` section also accepts universal keys:

| Key                          | Effect                                                  |
|------------------------------|---------------------------------------------------------|
| `enabled`                    | `true` or `false`: force the rule on or off             |
| `severity`                   | `info`, `minor`, `major` or `fatal` for the whole rule  |
| `include`                    | The rule only checks files matching these globs         |
| `exclude`                    | The rule never checks files matching these globs        |
| `check.<check_id>.enabled`   | Turn one check of the rule on or off                    |
| `check.<check_id>.severity`  | Severity of one check                                   |

`jccs rule --show <rule>` prints the arguments of a rule, their types, defaults and check IDs.

## Use .editorconfig

Since 3.9.0, **JCCS** reads the `.editorconfig` files of the project, so that your editor and the checks agree. A rule
argument takes a value from `.editorconfig` only where its standard leaves room, within the bounds the ruleset
allows:

| Rule                      | Argument          | `.editorconfig` property | Accepted values |
|---------------------------|-------------------|--------------------------|-----------------|
| `CLINUX-F1` (`linux`)     | `max_columns`     | `max_line_length`        | `80` to `100`   |
| `PYPEP8-E501` (`pep8`)    | `max_line_length` | `max_line_length`        | `79` to `99`    |

The other rulesets impose their values: the Epitech coding style, for example, always uses 80 columns and spaces.

With this `.editorconfig` at the root of a project that uses the `linux` ruleset, a line of 97 columns passes:

```ini
[*.{c,h}]
max_line_length = 100
```

```text
Files analysed: 2 (1 other file in the context)  |  Findings: 0 (0 fatal, 0 major, 0 minor, 0 info)  |  To review: 0
Result: PASSED (0 finding(s) >= minor within max_errors 0)
```

Without it, the same line fails at the ruleset value:

```text
src/a.c:3:74: minor [CLINUX-F1:columns] line is 97 columns long (max 80)
```

- **Precedence:** a value in [`[rule:<id>]`](#change-rule-arguments) or `--override` wins over `.editorconfig`.
- **Out of bounds:** a value the ruleset does not allow keeps the ruleset value, with one warning per run:

  ```text
  jccs: warning: .editorconfig sets max_line_length = 120 (outside 80..100); the linux ruleset keeps max_columns = 80 for jccs:linux/functions/line_length
  ```

- **One value per language:** the argument applies to every file of the rule's language. When the `.editorconfig`
  files give different values to files of one language, the ruleset value stays, with a warning.
- **Search:** each file reads the `.editorconfig` files from its folder up to the project root; `root = true` stops
  the search, and nearer files win.
- **`off`:** a property set to `off` counts as not set, so the ruleset value applies (since 3.9.1).
- **Scripts:** a file without extension that a language claims by its shebang reads the sections of that language,
  such as `[*.py]` for a Python script (since 3.9.1).
- **Turn it off:** set `editorconfig = false` in `[jccs]`.

```ini
[jccs]
editorconfig = false
```

Custom rules can accept a property too: see [Rule file format](../reference/rule-file-format.md#argumentname).

## Turn rules on and off

Every stable rule runs by default. Change the set with selectors in `[rules]`, and per path with `[override:<glob>]`
sections:

```ini
[rules]
enable =
disable = C-F1

[override:tests/**]
disable = C-L6
```

- **`[rules] enable`:** adds rules, preview rules included.
- **`[rules] disable`:** removes rules, or one check with `<rule>:<check_id>`.
- **`[override:<glob>]`:** `enable` and `disable` for the matching files only. Later sections win.

A selector is a code (`C-F1`), a qualified rule ID (`jccs:epitech/functions/coherence_of_functions`), a group
(`jccs:epitech/functions/*`), a code pattern (`C-F*`) or `*`.
[Select rules](selecting-rules.md) covers selectors and the matching command-line flags.

## Set up the result cache

Since 2.1.0, `jccs check` reuses the results of unchanged files from `.JCCS/cache/`. Two `[jccs]` keys control it:

```ini
[jccs]
cache = true
cache_dir = .JCCS/cache
```

- **`cache`:** `false` turns the cache off for every run of the project. Under `--ci`, the cache is off anyway.
- **`cache_dir`:** the directory of the cache, relative to the project root. Ignore it in git when it is outside
  `.JCCS/`.

[Speed up checks with the cache](caching.md) explains what invalidates the cache and how to use it in CI.

## Hide the known findings

Since 3.8.0, `baseline` in `[jccs]` names a baseline file, relative to the project root. Every `jccs check` of the
project then hides the findings the file lists, so only new findings count:

```ini
[jccs]
baseline = .JCCS/baseline.json
```

Write the file with `jccs check --baseline-write .JCCS/baseline.json` and commit it. `--baseline <path>` replaces the
key for one run, and `--no-baseline` ignores it. [Adopt JCCS on an existing project](adopting.md) explains the whole
workflow.

## Limit the memory of a check

Since 3.9.2, `max_memory` in `[jccs]` sets a memory budget for every check of the project: `jccs check`, `--fix`,
each run of `jccs watch` and each check of `jccs ui`. Use it on a shared machine, a small CI runner, or a large
project:

```ini
[jccs]
max_memory = 1G
```

- **Values:** a size with the unit `K`, `M` or `G`, base 1024: `768M`, `1G`, `1.5G`. The smallest budget is `256M`.
  Empty or `none` means no limit, the default.
- **One run:** `--max-memory <size>` of `jccs check`, `jccs watch` and `jccs ui` wins over the key for that run, and
  `--max-memory none` lifts it.
- **Every project:** put the key in `~/.JCCS-global/config.ini` to give a budget to the projects that set none. The
  project key wins over it.
- **What is measured:** the memory of the `jccs` process and of its workers together (their proportional set size on
  Linux).

**JCCS** keeps a check under its budget in three ways:

1. **Before the run,** a file whose estimated need alone is above the budget stops the check with exit code `4`.
   This applies to every file of a checked language, checked or only read for its facts. The estimate grows with
   the size of the file: about 220 bytes of memory per byte of source.
2. **Workers:** `-p` and `-p auto` start fewer workers when the budget cannot hold them all. Without a budget,
   `-p auto` still keeps the workers under about 1 GB in total, and `-p <n>` starts the workers you ask for.
3. **During the run,** at 95 % of the budget the check stops with exit code `4`. **JCCS** checks the memory between
   two files, so the peak can go above the budget while one large file is analysed.

A stopped check writes no report and no fix, whatever its findings, so a partial report is never read as a complete
one. With `--max-memory 256M` on a project holding a 1.6 MB C file, the output looks like this:

```text
jccs: error: The check stopped at 440 MB, near its budget [jccs] max_memory = 256 MB.
hint: Raise max_memory (or --max-memory), check fewer files at once, or use fewer workers (-p).
```

[Troubleshooting](../troubleshooting.md#check-stopped-near-its-memory-budget) lists each message and its fix.

## Choose the report layout

Since 2.2.0, `group_by` in `[jccs]` sets the blocks of the text report of `jccs check` and `jccs watch`: one per
`file` (the default), `rule` or `severity`:

```ini
[jccs]
group_by = rule
```

`--group-by` replaces it for one run. The `json`, `junit`, `sarif`, `github` and `html` formats ignore it.
[Group the text report](reports.md#group-the-text-report) shows each layout.

## Set watch defaults

Since 2.2.0, the `[watch]` section sets the defaults of [`jccs watch`](watch.md) for the project:

```ini
[watch]
interval = 1
notify = true
```

- **Keys:** `interval`, `debounce`, `clear`, `notify` and `notify_on`. An empty key keeps the default.
- **Personal defaults:** put the same section in `~/.JCCS-global/config.ini` to use it in every project. A key set in
  the project file wins over the global file, and a flag wins over both.
- **Restart:** `jccs watch` reads the section when it starts.

The keys are described in [Configuration file](../reference/configuration-file.md#watch).

## Set your UI preferences

Since 2.2.0, the `[ui]` section of `~/.JCCS-global/config.ini` holds your settings of [`jccs ui`](ui.md): theme,
mouse, keys, bell, symbols and animations. It belongs to the global file only: in `.JCCS/jccs.ini`, `[ui]` is an
unknown section and stops the command with exit code `3`.

```ini
[ui]
theme = jccs-light
bell = true
```

The UI reads the file when it starts, and again on <kbd>Ctrl</kbd>+<kbd>R</kbd>. You can also edit it from
`jccs ui`, in **Project** > **Configuration** (`f` switches to the global file). The keys are described in
[Configuration file](../reference/configuration-file.md#ui).

## Check the resolved configuration

`jccs --paths` prints the locations **JCCS** uses for the project of the working directory. `jccs info --config-path`
prints the same list, and `jccs info --config-path --plain` prints it as `config_path.<key>=<path>` lines for
scripts:

```bash
jccs info --config-path --plain
```

The output looks like this:

```text
config_path.root=/home/user/project
config_path.jccs_directory=/home/user/project/.JCCS
config_path.config=/home/user/project/.JCCS/jccs.ini
config_path.custom_rules=/home/user/project/.JCCS/rules
config_path.builtin_rules=/home/user/Jarbin-C-Coding-Style/sources/rules/sets
config_path.logs=/home/user/project/.JCCS/logs
config_path.fix_journal=/home/user/project/.JCCS/fix-journal
config_path.cache=/home/user/project/.JCCS/cache
```

| Key              | Location                                  |
|------------------|-------------------------------------------|
| `root`           | Project root                              |
| `jccs_directory` | The `.JCCS/` directory                    |
| `config`         | The `jccs.ini` file                       |
| `custom_rules`   | Directory of custom rules (`rules_dir`)   |
| `builtin_rules`  | Built-in rulesets, `sources/rules/sets`   |
| `logs`           | Run logs                                  |
| `fix_journal`    | Backups written by `jccs check --fix`     |
| `cache`          | Result cache, or `disabled`               |

To see the values in effect for a rule, list its category. A `(configured)` mark shows a value set in `jccs.ini`,
and the `on` / `off` column shows whether the rule runs:

```bash
jccs rule --list --category control_structures
```

The output looks like this:

```text
jccs:epitech / control_structures (c)
  C-C1    conditional_branching    major  stable     on   Conditional branching
            - max_depth = 4 [int] (configured)
  C-C3    goto                     major  stable     on   goto
  C-C2    ternary_operators        major  stable     on   Ternary operators

jccs:gnu / control_structures (c)
  CGNU-C2  assignment_in_condition  minor  stable     not selected  No assignment in an if condition
  CGNU-C1  nested_if_statements     major  stable     not selected  Nested if statements
...

8 rule(s), 3 active, 5 not selected.
```

`jccs check --verbose` prints on stderr the configuration file a run reads (`config:` line), the number of active
rules and the reason for the result.

An invalid file stops every command that reads it, with exit code `3`. The message names the file, the section and
the key, with a suggestion for a typo: `Unknown key 'max_error' in [jccs].` comes with `Did you mean 'max_errors'?`.
Since 2.1.0, an invalid value also gives its line number after the path, and since 3.0.0 an unknown key does too:

```text
jccs: error: /home/user/project/.JCCS/jccs.ini:28: Invalid value 'maybe' for 'cache' in [jccs]: must be 'true' or 'false'.
```

## Combine with command-line flags

Command-line flags apply to one run and never change the file. The configuration stays the base:

| Flag                                | Effect on the configuration                                    |
|-------------------------------------|----------------------------------------------------------------|
| `--config <path>`                   | Reads this file instead of `.JCCS/jccs.ini` (no merge)         |
| `--exclude <path> ...`              | Added to `exclude`                                             |
| `--include <glob> ...`              | Added to `include`                                             |
| `--fail-on <level>`                 | Replaces `fail_on`                                             |
| `--max-errors <n>`                  | Replaces `max_errors`                                          |
| `--ruleset <[language=]set>`        | Replaces the ruleset of a language in `[rulesets]`             |
| `--override <rule> <arg> <value>`   | Replaces one rule argument, after `[rule:<id>]`                |
| `--only <selector> ...`             | Replaces the rule selection of `[rules]` and `enabled`         |
| `--cache <dir>`                     | Turns the cache on in `<dir>`, even under `--ci`               |
| `--no-cache`                        | Turns the cache off: no read, no write                         |
| `--group-by <key>`                  | Replaces `group_by`                                            |
| `--baseline <path>`                 | Replaces `baseline`                                            |
| `--no-baseline`                     | Ignores `baseline` for this run                                |
| `--max-memory <size>`               | Replaces `max_memory`; `none` lifts the budget                 |
| `--no-addons`                       | Loads none of the addons of `[addons] enable`                  |

For example, this run keeps the project settings but ignores the `tests` directory and fails only on `major`
findings:

```bash
jccs check --fail-on major --exclude tests
```

The `minor` finding is still shown, but no longer fails the run:

```text
main.c:1:1: minor [C-G1:c_header] missing or invalid standard header

Findings by rule:
  C-G1     1  File header

Files analysed: 1  |  Findings: 1 (0 fatal, 0 major, 1 minor, 0 info)  |  To review: 0  |  Hidden: 4 below minor
Result: PASSED (0 finding(s) >= major within max_errors 0)
```

`--config` accepts a file, or a directory holding `jccs.ini` or `.JCCS/jccs.ini`. A relative `rules_dir` in that
file is resolved from the directory of the file. See [`--config`](../reference/cli/check.md#--config) for the details.

## See also

- [Configuration file](../reference/configuration-file.md): every section and key, with types and defaults
- [Select rules](selecting-rules.md): run a subset of the rules, per run or per path
- [Custom rules](custom-rules.md): add your own rules in `.JCCS/rules/`
- [Caching](caching.md): what the result cache keeps and when it is used
- [Set up a project](init.md): create the file from a preset with `jccs init`
- [Use addons](addons.md): check other languages than C and Makefiles
- [`jccs check`](../reference/cli/check.md): every flag that overrides a key for one run
