# Configuration file

[Documentation](../README.md) › Reference › Configuration file

Every section and key of the project configuration file `.JCCS/jccs.ini`, where **JCCS** finds it, and how
command-line flags override it. For a task-oriented introduction, read [Configure a project](../guides/configuration.md).

## Contents

- [Location](#location)
- [Syntax](#syntax)
- [`[jccs]`](#jccs)
- [`[history]`](#history)
- [`[limits]`](#limits)
- [`[watch]`](#watch)
- [`[suppressions]`](#suppressions)
- [Schema versions](#schema-versions)
- [Global configuration file](#global-configuration-file)
- [`[ui]`](#ui)
- [`[update]`](#update)
- [`[paths]`](#paths)
- [`[rules]`](#rules)
- [`[rulesets]`](#rulesets)
- [`[addons]`](#addons)
- [`[addon:<name>]`](#addonname)
- [`[files]`](#files)
- [`[rule:<id>]`](#ruleid)
- [`[override:<glob>]`](#overrideglob)
- [Selectors and globs](#selectors-and-globs)
- [Precedence with flags](#precedence-with-flags)
- [Invalid files](#invalid-files)
- [Full example](#full-example)
- [See also](#see-also)

## Location

| Item               | Path                                    | Notes                                                      |
|--------------------|-----------------------------------------|------------------------------------------------------------|
| Project root       | First directory with `.JCCS/` or `.git` | Searched upward from `--root` (default: current directory) |
| Project directory  | `<root>/.JCCS/`                         | Created by `jccs init`, or by `jccs check` when missing    |
| Configuration file | `<root>/.JCCS/jccs.ini`                 | Created with every key and its default, or from a preset   |
| Custom rules       | `<root>/.JCCS/<rules_dir>/`             | `rules_dir` of [`[paths]`](#paths)                         |
| Explicit file      | `jccs check --config <path>`            | Replaces `.JCCS/jccs.ini` for this run                     |

- The upward search stops at the first directory holding a `.JCCS` directory or a `.git` entry. Without either, the
  start directory is the root.
- A missing `jccs.ini` means every default applies; `jccs check` writes it again with the defaults.
- `jccs init --preset <name>` writes the file from a preset: the same layout, with the values and comments of the
  preset, a `# Preset: <name>` header line, and the `[rule:<id>]` and `[override:<glob>]` sections of the preset
  active. The file is then read like any other. See [Preset format](preset-format.md#rendering).
- [`--config`](cli/check.md#--config) accepts a file, or a directory holding `jccs.ini` or `.JCCS/jccs.ini`. The
  project file is then not read at all: the two files are never merged. Relative paths of that file (`rules_dir`)
  start from its own directory.

> [!NOTE]
> Before **JCCS** 3.2.0 the file was `.JCCS/.jccs.ini`. Every command renames it to `jccs.ini` before reading it (same
> content, no schema change) and prints a notice: commit the rename. If both names exist, JCCS stops with exit code 3.

Print the paths in use with `jccs --paths` or `jccs info --config-path`:

```bash
jccs --paths
```

Each line is `<name>: <absolute path>`:

```text
root: /home/user/project
jccs_directory: /home/user/project/.JCCS
config: /home/user/project/.JCCS/jccs.ini
custom_rules: /home/user/project/.JCCS/rules
builtin_rules: /home/user/Jarbin-C-Coding-Style/sources/rules/sets
logs: /home/user/project/.JCCS/logs
fix_journal: /home/user/project/.JCCS/fix-journal
cache: /home/user/project/.JCCS/cache
```

| Name             | Path                                                               |
|------------------|--------------------------------------------------------------------|
| `root`           | Project root                                                       |
| `jccs_directory` | `<root>/.JCCS`                                                     |
| `config`         | `<root>/.JCCS/jccs.ini`                                            |
| `custom_rules`   | Directory named by `rules_dir`                                     |
| `builtin_rules`  | Built-in rule files of the running **JCCS**                        |
| `logs`           | `<root>/.JCCS/logs`, run logs of `jccs check`                      |
| `fix_journal`    | `<root>/.JCCS/fix-journal`, journals of `--fix`                    |
| `cache`          | Directory named by `cache_dir`, or `disabled` when `cache = false` |

The `cache` line is printed since 2.1.0. It ignores `--cache` and `--no-cache`, which apply to one `jccs check` run.

## Syntax

The file uses Python **configparser** syntax.

| Element        | Form                                                          |
|----------------|---------------------------------------------------------------|
| Section        | `[name]`, lowercase, case-sensitive                           |
| Key            | `key = value` or `key: value`; key names are case-insensitive |
| Comment        | A whole line starting with `#` or `;`                         |
| Inline comment | Not supported: `fail_on = major # text` is read as the value  |
| Empty value    | `key =` means "not set": the default applies                  |
| List           | Comma-separated on one line, or one item per indented line    |
| Boolean        | `true` or `false`, lowercase                                  |
| Duplicate key  | Refused (exit code `3`)                                       |

Unknown sections and unknown keys are refused, with a suggestion for close spellings.

## `[jccs]`

Run settings.

| Key                 | Type                              | Default       | Effect                                                                    |
|---------------------|-----------------------------------|---------------|---------------------------------------------------------------------------|
| `version`           | integer, `3` to `8`               | `8`           | Schema version of the file; `1` and `2` are from **JCCS** 2.x and refused |
| `min_jccs_version`  | version, e.g. `2.0.0`             | not set       | An older **JCCS** refuses to check the project                            |
| `include`           | list of globs                     | empty         | Only matching files are analysed; every file stays in the project context |
| `exclude`           | list of globs                     | empty         | Matching files are removed from the project entirely                      |
| `max_file_size`     | integer, at least `1`             | `1048576`     | Files larger than this many bytes are listed but not loaded               |
| `use_gitignore`     | boolean                           | `true`        | In a git repository, only files git does not ignore are considered        |
| `fail_on`           | `info`, `minor`, `major`, `fatal` | `minor`       | Lowest severity of a finding that counts toward failure                   |
| `max_errors`        | integer, at least `0`             | `0`           | Counted findings tolerated before the run fails                           |
| `strict_heuristics` | boolean                           | `false`       | Heuristic review items count toward failure                               |
| `cache`             | boolean                           | `true`        | Reuse the results of unchanged files between runs; since 2.1.0            |
| `cache_dir`         | path                              | `.JCCS/cache` | Directory of the result cache; since 2.1.0                                |
| `history`           | boolean                           | `true`        | Record each `jccs check` run in the history; since 2.2.0                  |
| `explain`           | boolean                           | `false`       | Explain each shown diagnostic, as `jccs check --explain`; since 2.2.0     |
| `group_by`          | `file`, `rule`, `severity`        | `file`        | Blocks of the text report, as `jccs check --group-by`; since 2.2.0        |
| `languages`         | list of languages                 | empty         | Only the files of these languages are checked; since 3.0.0                |
| `baseline`          | path                              | not set       | Baseline file applied to every `jccs check`; since 3.8.0                  |
| `editorconfig`      | boolean                           | `true`        | `.editorconfig` sets the rule arguments that allow it; since 3.9.0        |
| `rename_public`     | boolean                           | `false`       | Unsafe fixes may rename public names; since 3.9.1                         |
| `max_memory`        | size (`768M`, `1G`) or `none`     | not set       | Memory budget of a check; since 3.9.2                                     |

- **`version`:** **JCCS** 3.0.0 reads schema 3 only: rule IDs changed, so a 2.x file is never read with a guessed
  meaning. See [Schema versions](#schema-versions).
- **`include`:** files outside the globs are still read, so project-wide rules see them, but they get no
  diagnostic.
- **`editorconfig`:** a rule argument that declares an `.editorconfig` property takes the value of the
  `.editorconfig` files, within the bounds of its ruleset, unless [`[rule:<id>]`](#ruleid) sets it. See
  [Use .editorconfig](../guides/configuration.md#use-editorconfig).
- **`rename_public`:** by default, `--fix --unsafe-fixes` keeps every public name of the project: a public Python
  class, function or constant of a package, an exported TypeScript name, a C or C++ name other code can use. Set it to
  `true` to rename them too, when no code outside the project uses them. See
  [Apply unsafe fixes](../guides/fixing.md#apply-unsafe-fixes).
- **`max_memory`:** a size with the unit `K`, `M` or `G` (base 1024): `768M`, `1G`, `1.5G`. Empty or `none` means no
  limit. A value below `256M` or that is not a size stops the command with exit code `3`. A check, a `--fix` run, each
  run of `jccs watch` and each check of `jccs ui` stay under it, or stop with exit code `4` and write no report.
  [`--max-memory`](cli/check.md#--max-memory) wins over it for one run, and the
  [global configuration file](#global-configuration-file) gives it to the projects that set none. See
  [Limit the memory of a check](../guides/configuration.md#limit-the-memory-of-a-check).
- **`exclude`:** excluded files are neither analysed nor read. The `.git` and `.JCCS` directories are always
  excluded.
- **`max_file_size`:** each skipped file gets one `jccs/file-skipped` diagnostic of severity `info`.
- **`use_gitignore`:** outside a git repository, or with `false`, **JCCS** walks every file under the root.
- **`fail_on`, `max_errors`:** the run fails (exit code `84`) when the number of counted findings is greater
  than `max_errors`. See [Exit codes](exit-codes.md).
- **`strict_heuristics`:** manual review items never count, whatever this value.
- **`cache`:** under [`--ci`](cli/check.md#--ci) the cache is always off, whatever this value, unless
  [`--cache`](cli/check.md#--cache) names a directory. See [Speed up checks with the cache](../guides/caching.md).
- **`cache_dir`:** a relative path starts from the project root; an absolute path is accepted. The directory is
  created when needed and never analysed. `.JCCS/.gitignore` covers the default directory only.
- **`history`:** with `false`, `jccs check` records nothing for this project. A `false` in the
  [global configuration file](#global-configuration-file) wins over `true` here. See
  [Follow your progress with the history](../guides/history.md).
- **`explain`:** with `true`, the text, `json`, `sarif` and `html` reports of `jccs check` add the reason of each
  shown diagnostic, as [`--explain`](cli/check.md#--explain) does. Where `--explain` is refused (`--summary-only`,
  `--super-silent`, `--extreme-silent`), the key is ignored. It is a project key only: in the global configuration
  file it is an unknown key. See [Understand a rule](../guides/explaining.md).
- **`baseline`:** a relative path starts from the project root. Every `jccs check` of the project hides the
  findings the file lists, as [`--baseline`](cli/check.md#--baseline) does; the flag wins over the key, and
  [`--no-baseline`](cli/check.md#--no-baseline) ignores the key for one run. A missing or invalid file stops the run
  with exit code `3`. `jccs ui` applies it too; `jccs watch` does not. See
  [Adopt JCCS on an existing project](../guides/adopting.md).
- **`group_by`:** groups the text report, on the console and in `text` report files, of `jccs check` and
  `jccs watch`, by file, rule or severity. [`--group-by`](cli/check.md#--group-by) wins over it. Other formats ignore
  it, and it is never refused. It is a project key only: in the global configuration file it is an unknown key. See
  [Group the text report](../guides/reports.md#group-the-text-report).
- **`languages`:** empty means `c`, `make` and every language of the [enabled addons](#addons). A language that no
  loaded package provides stops the command with exit code `3`, unless addons are turned off for the run: then it is
  kept, and `jccs check` warns that its files are not checked. When no listed language can be checked, the run stops
  with exit code `4`. See [Use addons](../guides/addons.md#choose-the-checked-languages).

## `[history]`

The history of `jccs check` runs, stored in `~/.JCCS-global/history.sqlite`. Since 2.2.0.

| Key     | Type                         | Default | Effect                                                   |
|---------|------------------------------|---------|----------------------------------------------------------|
| `limit` | integer, `10` to `100000`    | not set | Runs kept per project; the oldest are removed first      |

- **`limit`:** not set in the project file, the value of the global configuration file applies, else `500`.

## `[limits]`

Findings tolerated per severity by an external grader, such as the **Epitech** automated tests. Since 2.2.0.

| Key     | Type                  | Default | Effect                                                      |
|---------|-----------------------|---------|-------------------------------------------------------------|
| `name`  | text                  | not set | Name of the grader in the verdict; not set, it is `limits`  |
| `fatal` | integer, at least `0` | not set | `fatal` findings tolerated; not set, no limit               |
| `major` | integer, at least `0` | not set | `major` findings tolerated; not set, no limit               |
| `minor` | integer, at least `0` | not set | `minor` findings tolerated; not set, no limit               |
| `info`  | integer, at least `0` | not set | `info` findings tolerated; not set, no limit                |

- **Verdict:** when at least one severity has a limit, every run compares the findings of each limited severity with
  its limit. One severity over its limit makes `jccs check` exit with `84`, whatever `fail_on` and `max_errors`.
- **Count:** every severity is counted, whatever `fail_on`, with the rules of `fail_on`: manual review items never,
  heuristic review items only with `strict_heuristics = true` or `--strict`.
- **Output:** a `Limits` line after the result, a line on standard error under `--ci`, and a `limits` object in the
  JSON and SARIF reports. See [Compare with grader limits](../guides/limits.md).
- **Generated file:** `jccs check` writes the section with every key empty, so no limit applies. The built-in
  `epitech` preset of `jccs init` fills it; `linux` and `gnu` leave it empty. See
  [Preset format](preset-format.md#built-in-presets).
- **Rulesets:** the limits judge the rulesets of the file only. Since 3.9.1, a run with another `--ruleset` ignores
  them, with the warning `[limits] (<name>) ignored: they were written for <sets>, this run uses <sets>`.
- It is a project section only: the global configuration file refuses it.

```ini
[limits]
name = Epitech TA
fatal = 0
major = 0
minor = 3
info =
```

## `[watch]`

Your defaults for [`jccs watch`](../guides/watch.md). Since 2.2.0. The section is accepted in the project file and in
the [global configuration file](#global-configuration-file).

| Key         | Type                           | Default | Effect                                                     |
|-------------|--------------------------------|---------|------------------------------------------------------------|
| `interval`  | number, `0.1` to `10`          | not set | Seconds between two scans for changes; not set, `0.5`      |
| `debounce`  | number, `0` to `5`             | not set | Quiet seconds before a run after a change; not set, `0.2`  |
| `clear`     | `true` or `false`              | not set | `false` prints each run below the previous one; not set, `true` |
| `notify`    | `true` or `false`              | not set | Send a desktop notification after a run; not set, `false`  |
| `notify_on` | `change`, `new` or `always`    | not set | When to notify; not set, `change`                          |

- **Precedence:** for each key, the flag wins, then the project file, then the global file, then the default. An empty
  project value lets the global file decide.
- **Read once:** `jccs watch` reads the keys when it starts. A change of the file starts a run with the new rules,
  but the `[watch]` values stay the same until you restart it.
- **No hook:** the `--on-change` command has no key, so a configuration file never makes **JCCS** run a command.
- **Generated file:** `jccs check` and `jccs init` write the section with every key empty.

```ini
[watch]
interval = 1
debounce = 0.5
clear = false
notify = true
notify_on = new
```

## `[suppressions]`

What the inline suppression directives of the project may do. Since 3.5.0, schema 4. See
[Suppress findings in the code](../guides/suppressing-findings.md).

| Key      | Type                                | Default | Effect                                                         |
|----------|-------------------------------------|---------|----------------------------------------------------------------|
| `policy` | `allow`, `require-reason`, `forbid` | not set | Which directives are honoured; not set, `allow`                |
| `native` | list of tool names, `all` or `none` | not set | Comments of other tools honoured; not set, `all`               |
| `unused` | `off`, `info`, `minor`, `major`     | not set | Severity of `jccs/unused-suppression`, or off; not set, `info` |

- **`require-reason`:** a directive without ` -- <reason>` is not honoured and is reported as
  `jccs/invalid-suppression`; the comments of other tools carry no reason, so none is honoured.
- **`forbid`:** no directive is honoured; each is reported as `jccs/ignored-suppression`, which never counts.
- **`native`:** tool names come from the enabled addons (`noqa`, `pylint`, `clang-tidy`, `eslint`, `tslint`). An
  unknown name stops the run with exit code `3`. A tool that is not listed keeps its comments as plain comments.
- **Generated file:** `jccs check` writes the section with every key empty. The built-in presets of `jccs init` fill
  it: `epitech` forbids, `linux` and `gnu` require a reason. See [Preset format](preset-format.md#built-in-presets).
- It is a project section only: the global configuration file refuses it.

```ini
[suppressions]
policy = require-reason
native = noqa, clang-tidy
unused = minor
```

## Schema versions

`version` in `[jccs]` names the schema of the file. **JCCS** 3.9.2 reads schemas 3 to 8.

| `version` | Since | Adds                                                                                        |
|----------:|-------|---------------------------------------------------------------------------------------------|
| `1`       | 2.0.0 | Every other section                                                                         |
| `2`       | 2.2.0 | [`[limits]`](#limits), [`[watch]`](#watch)                                                  |
| `3`       | 3.0.0 | Qualified rule IDs, [`[rulesets]`](#rulesets), `custom_prefix` in [`[rules]`](#rules), `languages`, [`[addons]`](#addons), [`[addon:<name>]`](#addonname), [`[files]`](#files) |
| `4`       | 3.5.0 | [`[suppressions]`](#suppressions), `suppressible` in [`[rule:<id>]`](#ruleid)               |
| `5`       | 3.8.0 | `baseline` in [`[jccs]`](#jccs)                                                             |
| `6`       | 3.9.0 | `editorconfig` in [`[jccs]`](#jccs)                                                         |
| `7`       | 3.9.1 | `rename_public` in [`[jccs]`](#jccs)                                                        |
| `8`       | 3.9.2 | `max_memory` in [`[jccs]`](#jccs)                                                           |

- Files written by `jccs check` and `jccs init` since 3.9.2 say `version = 8` (`version = 7` since 3.9.1,
  `version = 6` since 3.9.0, `version = 5` since 3.8.0, `version = 4` since 3.5.0, `version = 3` since 3.0.0). A
  file without `version` is read as the current schema.
- A `version = 1` or `version = 2` file stops every command with exit code `3`: its rule IDs are the 2.x ones.
- A `[suppressions]` section in a `version = 3` file is refused: set `version = 4` or later. A newer schema than 8
  is refused.

To upgrade a 2.x file, set `version = 3` and replace its rule IDs, as
[Migrate to JCCS 3](../guides/migrating-to-3.md) explains:

```diff
 [jccs]
 # Schema version of this file.
-version = 2
+version = 3
```

## Global configuration file

`~/.JCCS-global/config.ini` holds your personal settings, shared by every project. It uses the same syntax as
`jccs.ini` and accepts only these keys:

| Section     | Keys         | Effect                                                                     |
|-------------|--------------|----------------------------------------------------------------------------|
| `[jccs]`    | `history`    | `false` turns the history off for every project, whatever the project says |
| `[jccs]`    | `max_memory` | Memory budget of the projects that set none; 3.9.2                         |
| `[history]` | `limit`      | Runs kept per project when the project file does not set `limit`           |
| `[watch]`   | every key    | Defaults of `jccs watch` for the keys the project file does not set        |
| `[ui]`      | every key    | Settings of `jccs ui`; global file only                                    |
| `[addons]`  | `disable`    | Addons never loaded on this machine, whatever the projects enable; 3.0.0   |
| `[update]`  | every key    | The daily update check and where its notice shows; global file only; 3.8.0 |

- The folder is `~/.JCCS-global/`, or the absolute path in the environment variable `JCCS_GLOBAL_DIR`. **JCCS**
  creates it with the first recorded run. Create `config.ini` yourself; since 3.8.0, **JCCS** also creates it, or
  adds `[update] notice` to it, when you answer the update notice question.
- Keys that change the result of a check (`fail_on`, `max_errors`, rules, `[limits]`) are project-only, so a
  project gives the same result on every machine.
- `max_memory` of a project wins over the global one, and [`--max-memory`](cli/check.md#--max-memory) wins over both.
  An invalid `max_memory` in the global file stops a check that takes its budget from it with exit code `3`, after
  the warning below.
- Any other invalid global file never stops a check: `jccs check` prints
  `jccs: warning: global config ignored: <reason>` and uses the defaults for that run, also with `--no-history` or
  `--ci`. The whole file is ignored, its `[addons] disable` included.
- `[addons]` takes `disable` only: `enable` is refused, because enabling an addon is a decision of the project. A
  disabled addon is listed as `disabled` by `jccs addons`, and the languages it provides are not checked.

```ini
[jccs]
history = true
max_memory = 1G

[history]
limit = 200

[watch]
notify = true
```

## `[ui]`

Your settings of [`jccs ui`](../guides/ui.md). Since 2.2.0; the section is accepted in the
[global configuration file](#global-configuration-file) only. Every key is optional.

| Key          | Type                          | Default | Effect                                                                 |
|--------------|-------------------------------|---------|------------------------------------------------------------------------|
| `theme`      | theme name                    | not set | Colour theme; not set, `jccs-dark`                                     |
| `mouse`      | `true` or `false`             | not set | `false` leaves the mouse to the terminal, as `--no-mouse`; not set, `true` |
| `keys`       | `action:key` pairs            | not set | Other keys for the global actions, separated by commas                 |
| `bell`       | `true` or `false`             | not set | Ring the bell when a job fails or the verdict goes from PASSED to FAILED; not set, `false` |
| `symbols`    | `auto`, `unicode` or `ascii`  | not set | Symbol set; `auto` picks ASCII on a terminal that is not UTF-8 or `TERM=linux` |
| `animations` | `true` or `false`             | not set | `false` stops the animations of drawers and scrolling; not set, `true` |

- **Theme:** `--theme` wins over `theme`. The names are `jccs-dark`, `jccs-light`, `jccs-high-contrast`, `jccs-ansi`
  and every **Textual** theme. An unknown name is a warning in the UI, and `jccs-dark` is used.
- **Keys:** the action names are those of the global keys in the help screen of `jccs ui` (`run`, `run_panel`,
  `console`, `jobs`, `explain`, `help`, `quit`...). A pair without `:`, an unknown action, a key of a screen, or a key
  already bound to another action is a warning, and that action keeps its key.
- **Invalid value:** a value of the wrong type invalidates the whole global file, as for the other sections. `jccs ui`
  starts with the defaults and says `Global configuration ignored: <reason>`; <kbd>Ctrl</kbd>+<kbd>R</kbd> reads the
  file again.

```ini
[ui]
theme = jccs-light
keys = run:f6, quit:ctrl+x
bell = true
symbols = ascii
```

## `[update]`

The update check of **JCCS** and its notice. Since 3.8.0; the section is accepted in the
[global configuration file](#global-configuration-file) only. Every key is optional. See
[Get told about new releases](../guides/updating.md#get-told-about-new-releases).

| Key      | Type                       | Default | Effect                                                                  |
|----------|----------------------------|---------|-------------------------------------------------------------------------|
| `check`  | `true` or `false`          | `true`  | `false`: no daily background check, no question and no notice line      |
| `notice` | `shell`, `output` or `off` | not set | Where a new release is announced; not set, the next terminal run asks   |

- **`shell`:** the block of your shell start-up files prints the notice in each new terminal. Set by `y` to the
  question and by `jccs init --install-update-notice`, which also write the block.
- **`output`:** one line at the end of the output of a `jccs` command run in a terminal, at most once a day. Set by
  `n` to the question and by `jccs init --remove-update-notice`, which also remove the block.
- **`off`:** neither; the daily check still runs, for the prompt mark and `jccs ui`.
- **Hand edits:** changing `notice` by hand does not add or remove the block: run the `jccs init` flag, or
  `jccs doctor --fix`, which reports a block that does not match the value.
- **Environment:** `JCCS_NO_UPDATE_CHECK=1` has the effect of `check = false` for one process.
- **Invalid value:** like any other key, it invalidates the whole global file:
  `jccs: warning: global config ignored: Invalid value 'always' for 'notice' in [update]: must be one of: shell,
  output, off.`

```ini
[update]
check = true
notice = output
```

In `.JCCS/jccs.ini`, `[update]` is an unknown section and stops the command with exit code `3`.

## `[paths]`

| Key         | Type | Default | Effect                                                                         |
|-------------|------|---------|--------------------------------------------------------------------------------|
| `rules_dir` | path | `rules` | Directory of custom rules, relative to the directory of the configuration file |

Custom rule files are stored as `<rules_dir>/<category>/<name>.ini`. Their format is in
[Rule file format](rule-file-format.md).

```ini
[paths]
rules_dir = rules
```

## `[rules]`

Rule selection for the whole project.

| Key             | Type              | Default | Effect                                                                            |
|-----------------|-------------------|---------|-----------------------------------------------------------------------------------|
| `enable`        | list of selectors | empty   | Rules turned on in addition to the stable rules (preview rules too)               |
| `disable`       | list of selectors | empty   | Rules, or single checks, turned off                                               |
| `custom_prefix` | text              | `PRJ-`  | Prefix every `code` of a custom rule starts with; since 3.0.0                     |

- Without these keys, every rule of the [selected rulesets](#rulesets) whose status is not `preview` runs, with the
  custom rules. A selector that matches nothing is refused.
- **`enable`:** may name single rules of a ruleset that is not selected, by code or qualified ID
  (`enable = CLINUX-G1`): only those rules join the run. **JCCS** does not detect two rules that contradict each other.
- **`custom_prefix`:** a custom rule whose `code` starts with another prefix is refused with exit code `3`. A custom
  rule without `code` is named by its ID.

```ini
[rules]
enable = project:team/*
disable =
    C-F1
    C-L3:unary_operator
custom_prefix = TEAM-
```

A selector that matches nothing gives:

```text
jccs: error: /home/user/project/.JCCS/jccs.ini: Unknown rule selector 'C-Q*'.
```

## `[rulesets]`

The ruleset of each language: the convention its files are checked against. Since 3.0.0.

| Key          | Type         | Default                         | Effect                                              |
|--------------|--------------|---------------------------------|-----------------------------------------------------|
| `c`          | ruleset name | `epitech`                       | Ruleset of the C files: `epitech`, `linux` or `gnu` |
| `make`       | ruleset name | `make` while `c` is `epitech`   | Ruleset of the Makefiles: `make`                    |
| `<language>` | ruleset name | default ruleset of the language | Ruleset of a language of an enabled addon           |

- **One ruleset per language:** the rules of the other rulesets stay off, unless `[rules] enable` or `--only` names
  them.
- **Names:** bare (`linux`) or qualified (`jccs:linux`). An unknown name stops the command with exit code `3` and
  lists the rulesets of the language. A ruleset of an addon is named `<set>` or `<addon>:<set>`, such as
  `python = python:google`, and needs the addon enabled.
- **Addon languages:** a key may name a language of an enabled addon. A key naming no language of the run stops the
  command with exit code `3`, unless addons are turned off for the run.
- **Precedence:** [`--ruleset`](cli/check.md#--ruleset) wins for one run; not set, the language uses its default
  ruleset. `jccs rule --list-rulesets` lists the rulesets and the one each language uses.
- **Makefiles:** not set, `make` follows `c`: the Makefiles are checked by `jccs:make` while C uses `epitech`, and
  get no rule with `linux` or `gnu`. Set `make = make` to check them whatever the ruleset of C.
- **Custom rules** run whatever the ruleset, unless their file restricts them with `rulesets =` (see
  [Rule file format](rule-file-format.md)).
- **Generated file:** `jccs check` writes the section with every key empty; the presets of `jccs init` set it.

```ini
[rulesets]
c = linux
```

The rules of each ruleset are listed in [Rules](rules/README.md).

## `[addons]`

The addons the project needs. Since 3.0.0. See [Use addons](../guides/addons.md).

| Key      | Type                 | Default | Effect                                                  |
|----------|----------------------|---------|---------------------------------------------------------|
| `enable` | list of requirements | empty   | Addons loaded for this project, with their dependencies |

- **Requirement:** an addon name, optionally followed by a [PEP 440](https://peps.python.org/pep-0440/) constraint
  with `==`, `!=`, `<=`, `>=`, `<`, `>` or `~=`: `python`, `python>=1.0`, `python==1.*`. Spaces are ignored:
  `python >= 1.0` is read as `python>=1.0`.
- **Commas:** a comma separates two entries, except before an operator: `python>=1.0,<2` is one requirement with two
  clauses. An entry that starts with an operator and follows no requirement, such as `<2`, is refused.
- **Refused:** a malformed entry, an addon listed twice, or a built-in name such as `make` (exit code `3`).
- **Not installed:** an enabled addon that is not installed, or installed outside its constraint, stops `jccs check`,
  `jccs watch`, `jccs rule` and `jccs explain` with exit code `4` and the install command.
- **Turned off:** with [`--no-addons`](cli/global.md#--no-addons), `JCCS_DISABLE_ADDONS` or `[addons] disable` in the
  [global configuration file](#global-configuration-file), the listed addons are not loaded.

```ini
[addons]
enable = python>=1.0,<2
```

An addon that is not installed gives:

```text
jccs: error: The addon 'foo' (enabled in [addons] enable) is not installed (installed addons: cpp, python, typescript).
hint: Install it with: uv pip install --python /home/user/Jarbin-C-Coding-Style/.venv/bin/python jccs-foo
```

## `[addon:<name>]`

Settings of one enabled addon. Since 3.0.0. The keys, their types and defaults are declared by the addon: print them
with `jccs addons --show <name>`.

```ini
[addon:python]
target_version = 3.10
```

- The section of an addon that is not in `[addons] enable` is refused: `Unknown section [addon:<name>]: the addon
  '<name>' is not enabled.`
- Once the addon is loaded, an unknown key or a value of the wrong type or range is refused with exit code `3`.
- An addon may refuse other values too, with its own error and code, at the line of the key: the run stops with exit
  code `3` before any file is analysed.
- With addons turned off for the run, the section is read without a check.

## `[files]`

The language of the files whose name says nothing, or says the wrong thing. Since 3.0.0. Each line is
`<glob> = <value>`:

| Value               | The matching files                                                     |
|---------------------|------------------------------------------------------------------------|
| `<language>`        | Belong to this language, with its default file kind                    |
| `<language>:<kind>` | Belong to this file kind, such as `c:header`                           |
| `none`              | Belong to no language: kept for project rules, checked by no language  |

```ini
[files]
*.inl = c:header
build/generated/*.c = none
```

- The glob keeps its case, unlike the other keys of the file, which are read in lowercase. The first entry whose glob
  matches a file decides; without a match, the name of the file decides.
- The languages and kinds are those of the run: `c` (`c:source`, `c:header`), `make` (`make:makefile`) and the
  languages of the enabled addons, listed by `jccs addons --show <name>`. An unknown one is refused with exit code
  `3`, unless addons are turned off for the run.

## `[rule:<id>]`

Settings of one rule. `<id>` is any rule selector that names one rule: its code (`C-L3`), its qualified ID
(`jccs:epitech/layout_inside_a_function_scope/spaces`) or an alias. Two sections that name the same rule are refused,
and so is a 2.x ID such as `layout_inside_a_function_scope/spaces`.

| Key                         | Type                              | Default   | Effect                                         |
|-----------------------------|-----------------------------------|-----------|------------------------------------------------|
| `enabled`                   | boolean                           | not set   | Forces the rule on or off; wins over `[rules]` |
| `severity`                  | `info`, `minor`, `major`, `fatal` | not set   | Severity of every check of the rule            |
| `include`                   | list of globs                     | empty     | The rule checks only matching files            |
| `exclude`                   | list of globs                     | empty     | The rule never checks matching files           |
| `check.<check_id>.enabled`  | boolean                           | not set   | Turns one check on or off                      |
| `check.<check_id>.severity` | `info`, `minor`, `major`, `fatal` | not set   | Severity of one check; wins over `severity`    |
| `suppressible`              | boolean                           | not set   | `false`: inline directives never suppress it   |
| `<argument>`                | type of the argument              | rule file | Value of one rule argument                     |

- The arguments of a rule, their types and defaults are printed by `jccs rule --show <rule>`, and listed as
  commented blocks in the generated `jccs.ini`.
- A section may name a rule of a ruleset that is not selected: its settings apply when the rule runs, and
  `enabled = true` makes it run alone.
- An unknown argument, an unknown check ID or a value of the wrong type is refused.
- A relative `path` argument starts from the directory of the configuration file.
- `suppressible = false` (since 3.5.0) can only tighten a rule: a rule that cannot be suppressed (a `fatal` rule, or
  `suppressible = false` in its rule file) stays so with `true`. A directive that names it is
  `jccs/invalid-suppression`.

```ini
[rule:C-F4]
max_lines = 25
exclude = tests/**

[rule:jccs:epitech/layout_inside_a_function_scope/spaces]
severity = major
check.binary_operator.severity = minor
```

`jccs rule --set`, `--enable` and `--disable` write these keys for you: see [`jccs rule`](cli/rule.md#--set).

## `[override:<glob>]`

Rule selection for the files matching `<glob>`.

| Key       | Type              | Default | Effect                                        |
|-----------|-------------------|---------|-----------------------------------------------|
| `enable`  | list of selectors | empty   | Rules or checks turned on for matching files  |
| `disable` | list of selectors | empty   | Rules or checks turned off for matching files |

Overrides apply in file order; for a file matched by several of them, the last one wins. An override can turn on, for
some paths, a rule that is off for the rest of the project.

```ini
[override:tests/**]
disable = C-F*

[override:tests/unit/**]
enable = C-F4
```

## Selectors and globs

| Selector                            | Selects                                                                |
|-------------------------------------|------------------------------------------------------------------------|
| `*`                                 | Every rule of the selected rulesets, and the custom rules              |
| `<package>:<set>/<category>/<name>` | One rule, e.g. `jccs:epitech/functions/number_of_lines`                |
| `<package>:<set>/<category>/*`      | Every rule of a category of a ruleset, e.g. `jccs:epitech/functions/*` |
| `<package>:<set>/<category>`        | Same as `<package>:<set>/<category>/*`                                 |
| `<package>:<set>/*`                 | Every rule of a ruleset, e.g. `jccs:linux/*`                           |
| `project:<category>/<name>`         | One custom rule, e.g. `project:team/no_todo`                           |
| `project:<category>/*`, `project:*` | Custom rules of a category, or every custom rule                       |
| `<code>`, `<alias>`                 | One rule by its code or an alias, e.g. `C-F4`                          |
| `<code pattern>`                    | Every rule whose code or alias matches, e.g. `C-F*`                    |
| `<rule>:<check_id>`                 | One check of one rule, e.g. `C-L3:binary_operator`                     |

- `jccs` is the package of the rulesets shipped with **JCCS**; custom rules belong to `project`.
- A 2.x selector (`functions`, `functions/*`, `functions/number_of_lines`) is refused with the qualified form to use.

Codes, IDs and check IDs are printed by `jccs rule --list` and `jccs rule --show`.

Globs match paths relative to the project root, with `/` separators:

| Pattern   | Matches                                                         |
|-----------|-----------------------------------------------------------------|
| `*`, `?`  | Any characters, or one character, never across `/`              |
| `**`      | Any number of directories                                       |
| `[abc]`   | One of the characters; `[!abc]` for none of them                |
| `name`    | A file or directory with that name at any depth (no `/` inside) |
| `dir/`    | Everything below `dir`                                          |
| `src/*.c` | A path from the root (a `/` inside anchors the pattern)         |

## Precedence with flags

A flag given on the command line wins over the configuration file for that run. Nothing is written to the file.

| Setting            | Configuration                    | Flag                                            | Combination                 |
|--------------------|----------------------------------|-------------------------------------------------|-----------------------------|
| Whole file         | `.JCCS/jccs.ini`                 | [`--config`](cli/check.md#--config)             | Flag replaces the file      |
| Failure threshold  | `fail_on`                        | [`--fail-on`](cli/check.md#--fail-on)           | Flag replaces               |
| Failure threshold  | `fail_on`, `strict_heuristics`   | [`--strict`](cli/check.md#--strict)             | `info`, heuristics count    |
| Tolerated findings | `max_errors`                     | [`--max-errors`](cli/check.md#--max-errors)     | Flag replaces               |
| Exit code          | -                                | [`--exit-zero`](cli/check.md#--exit-zero)       | `84` becomes `0`            |
| Shown severities   | -                                | [`--min-severity`](cli/check.md#--min-severity) | Lowest severity shown       |
| Analysed files     | `include`                        | [`--include`](cli/check.md#--include)           | Globs are added             |
| Project files      | `exclude`                        | [`--exclude`](cli/check.md#--exclude)           | Globs are added             |
| Ruleset            | `[rulesets]`                     | [`--ruleset`](cli/check.md#--ruleset)           | Flag replaces, per language |
| Active rules       | `[rules]`, `[rule:<id>] enabled` | [`--only`](cli/check.md#--only)                 | Flag replaces the selection |
| Rule arguments     | `[rule:<id>] <argument>`         | [`--override`](cli/check.md#--override)         | Flag wins for that argument |
| Result cache       | `cache`, `cache_dir`             | [`--cache`](cli/check.md#--cache)               | Cache on, in that directory |
| Result cache       | `cache`                          | [`--no-cache`](cli/check.md#--no-cache)         | Cache off                   |
| Result cache       | `cache`                          | [`--ci`](cli/check.md#--ci)                     | Cache off, unless `--cache` |
| History            | `history`                        | [`--no-history`](cli/check.md#--no-history)     | Run not recorded            |
| History            | `history`                        | [`--ci`](cli/check.md#--ci)                     | Run not recorded            |
| Explanations       | `explain`                        | [`--explain`](cli/check.md#--explain)           | On for that run             |
| Text layout        | `group_by`                       | [`--group-by`](cli/check.md#--group-by)         | Flag replaces               |
| Known findings     | `baseline`                       | [`--baseline`](cli/check.md#--baseline)         | Flag replaces the file      |
| Known findings     | `baseline`                       | [`--no-baseline`](cli/check.md#--no-baseline)   | Key ignored                 |
| Memory budget      | `max_memory`                     | [`--max-memory`](cli/check.md#--max-memory)     | Flag replaces; `none` lifts |
| Grader limits      | `[limits]`                       | [`--ruleset`](cli/check.md#--ruleset)           | Ignored under another set   |
| Watch settings     | `[watch]` keys                   | [`jccs watch`](cli/watch.md) flags              | Flag replaces               |

- `--fail-on` and `--max-errors` never change the `[limits]` verdict; `--strict` makes heuristic review items count
  toward it, and `--exit-zero` turns its `84` into `0` too.
- With `--only`, the other keys of `[rule:<id>]` (severity, arguments, checks) still apply.
- A file that matches both an `include` and an `exclude` glob is excluded.
- A relative `--cache` path starts from the current directory, not from the project root. `--cache` and `--no-cache`
  together stop with exit code `2`.

## Invalid files

Every problem in the configuration file stops the command with exit code `3` and a message naming the file. Since
2.1.0, an invalid value also gives its line, as `<path>:<line>:`:

```bash
jccs check
```

With `fail_on = huge`, the output looks like this:

```text
jccs: error: /home/user/project/.JCCS/jccs.ini:22: Invalid value 'huge' for 'fail_on' in [jccs]: must be one of: info, minor, major, fatal.
```

Since 3.0.0, an unknown key gives its line too:

```text
jccs: error: /home/user/project/.JCCS/jccs.ini:30: Unknown key 'max_error' in [jccs].
hint: Did you mean 'max_errors'?
```

Other problems name the file only, such as a 2.x file:

```text
jccs: error: /home/user/project/.JCCS/jccs.ini: configuration schema 2 is from JCCS 2.x; JCCS 3.0.0 and later read schema 3 or later.
hint: Rule IDs are qualified since 3.0.0. See the migration guide: https://github.com/Jarjarbin06/Jarbin-C-Coding-Style/blob/main/docs/guides/migrating-to-3.md
```

| Problem                                                     | Exit code |
|-------------------------------------------------------------|----------:|
| Unknown section or key, value of the wrong type or range    | `3`       |
| `version` other than `3` to `8`, 2.x rule ID                | `3`       |
| Unknown ruleset in `[rulesets]`, code with a wrong prefix   | `3`       |
| Invalid `[addons]`, `[addon:<name>]`, language or `[files]` | `3`       |
| Enabled addon not installed or out of range, no language    | `4`       |
| Malformed INI (line outside a section, duplicate key)       | `3`       |
| Unknown selector, rule configured twice, unknown check      | `3`       |
| `min_jccs_version` newer than the running **JCCS**, invalid | `3`       |
| Not UTF-8 text, unreadable or not a regular file (3.9.1)    | `3`       |
| `max_memory` not a size, or below `256M` (3.9.2)            | `3`       |
| No active rule left                                         | `3`       |
| `--config` path without a file                              | `4`       |

An invalid `max_memory` names the file only. With `max_memory = 100M`, the output looks like this:

```text
jccs: error: /home/user/project/.JCCS/jccs.ini: Invalid max_memory: '100M' is below the smallest budget, 256M.
```

`jccs --paths`, `jccs info --config-path` and `jccs rule` read the file too and stop the same way.

## Full example

The common keys, with a comment on what they change. It was checked with `jccs check` on a project holding the custom
rule `project:my_rules/no_todo`.

```ini
# Project configuration of JCCS.

[jccs]
# Schema version of this file.
version = 3
# Refuse to run with an older JCCS.
min_jccs_version = 2.0.0
# Analyse only the sources; other files stay in the project context.
include =
    src/**
    include/**
# Remove vendored code and build output from the project.
exclude =
    vendor/
    build/
# Files above 512 KiB are listed but not loaded.
max_file_size = 524288
# Skip the files git ignores.
use_gitignore = true
# Fail on major and fatal findings only.
fail_on = major
# Tolerate up to 5 failing findings while the project adopts the style.
max_errors = 5
# Heuristic review items never fail the run.
strict_heuristics = false
# Reuse the results of unchanged files, kept outside .JCCS/.
cache = true
cache_dir = build/jccs-cache
# Print why each shown finding matters, as check --explain does.
explain = true
# Group the text report by rule, as check --group-by rule does.
group_by = rule

[paths]
# Custom rules live in .JCCS/rules/<category>/<name>.ini.
rules_dir = rules

[rules]
# Turn on a preview rule.
enable = project:my_rules/no_todo
# Turn off a whole rule and one check of another rule.
disable = C-G9, C-L3:unary_operator
# Codes of the custom rules start with TEAM-.
custom_prefix = TEAM-

[rulesets]
# Check the C files against the Epitech C Coding Style (the default).
c = epitech

[rule:C-F4]
# Allow longer function bodies, and ignore the tests.
max_lines = 25
exclude = tests/**

[rule:jccs:epitech/layout_inside_a_function_scope/spaces]
# Raise the rule to major, but keep one check at minor.
severity = major
check.binary_operator.severity = minor

[override:tests/**]
# No function rules in the tests.
disable = C-F*

[limits]
# Warn when the automated tests would reject the project: 1 fatal, 1 major or more than 3 minor findings.
name = Epitech TA
fatal = 0
major = 0
minor = 3

[watch]
# Scan for changes every second, and notify when new findings appear.
interval = 1
notify = true
notify_on = new
```

## See also

- [Configure a project](../guides/configuration.md): the common changes, step by step
- [Rule file format](rule-file-format.md): the custom rules that `rules_dir` points to
- [Preset format](preset-format.md): presets that write this file with `jccs init`
- [`jccs check`](cli/check.md): every flag that overrides this file
- [Exit codes](exit-codes.md): what `fail_on` and `max_errors` change
