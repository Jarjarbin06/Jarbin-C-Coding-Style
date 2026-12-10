# Preset format

[Documentation](../README.md) › Reference › Preset format

The exact format of a preset of `jccs init --preset` (format version `1`, since 2.2.0): where **JCCS** looks for
it, its `[preset]` section, the sections it copies into `.JCCS/.jccs.ini`, `extends`, validation and rendering. For a
task-oriented introduction, read [Set up a project](../guides/init.md#use-a-preset).

## Contents

- [Lookup](#lookup)
- [Built-in presets](#built-in-presets)
- [Structure](#structure)
- [The preset section](#the-preset-section)
- [Configuration sections](#configuration-sections)
- [Extends](#extends)
- [Validation](#validation)
- [Rendering](#rendering)
- [Listing](#listing)
- [Error messages](#error-messages)
- [Full example](#full-example)
- [See also](#see-also)

## Lookup

`--preset <value>` and the answer to the wizard question are resolved in this order:

| Value                            | Read as       | File                                                       |
|----------------------------------|---------------|------------------------------------------------------------|
| `none`                           | No preset     | None: the built-in defaults                                |
| Holds a `/`, or ends with `.ini` | Path          | `<value>`, relative to the current directory; `~` expanded |
| Any other name                   | Built-in name | `<install>/sources/configs/presets/<name>.ini`             |
| Same name, no built-in file      | Global name   | `<global>/presets/<name>.ini`                              |

- `<global>` is `JCCS_GLOBAL_DIR` when it is set, else `~/.JCCS-global`. See
  [Environment variables](environment-variables.md#init).
- A built-in preset wins over a global preset of the same name; the global one is listed as invalid and never used.
- A name that matches no file stops with exit code `2` and close names, or the hint
  `List the presets with: jccs init --list-presets`. A path that matches no file stops with exit code `2`:
  `No preset file at '<value>'.`
- Without `--preset`, `jccs init` uses the built-in `epitech` preset. `jccs check` never uses a preset.

## Built-in presets

The built-in presets live in `<install>/sources/configs/presets/`:

| Name      | `init` default | Extends   | `fail_on` | `max_errors` | `strict_heuristics` | Rules                        | `[limits]` |
|-----------|----------------|-----------|-----------|-------------:|---------------------|------------------------------|------------|
| `epitech` | Yes            | -         | `minor`   | `0`          | `true`              | Stable rules                 | Epitech TA |
| `strict`  | No             | `epitech` | `info`    | `0`          | `true`              | Every rule, preview ones too | Epitech TA |
| `relaxed` | No             | -         | `major`   | `10`         | `false`             | Stable rules, no `info` rule | None       |

- **`epitech`:** the strict **Epitech C Coding Style** gate, with the limits of the Epitech automated tests (TA).
- **`strict`:** built on `epitech`, so it keeps its `max_errors`, `strict_heuristics` and Epitech TA limits. Every
  finding fails the run, `info` included, and every rule runs, preview rules included (`enable = *`).
- **`relaxed`:** for a project that adopts the style step by step. Only `major` and `fatal` findings fail, 10 are
  tolerated, heuristic checks give review items only, and the rules of severity `info` are disabled. It has no
  `[limits]`: the run never fails on the thresholds of the TA.

### The epitech preset

The `epitech` preset sets these keys, with their comments; every other key keeps its default:

```ini
[jccs]
# Findings of severity minor and above fail the run; info findings are shown with --min-severity info, never counted.
fail_on = minor
# No failing finding is tolerated.
max_errors = 0
# Heuristic checks count as findings too: the project is checked as strictly as JCCS can.
strict_heuristics = true

[rules]
# Every stable rule: none is added, none is removed.
enable =
disable =

# Findings tolerated by the Epitech automated tests (TA) before the project is rejected. The coding style document
# only says that one fatal finding rejects the project; the major and minor limits are the thresholds of the TA.
[limits]
name = Epitech TA
# One fatal finding rejects the project.
fatal = 0
# One major finding rejects the project.
major = 0
# Up to 3 minor findings are accepted; a fourth rejects the project.
minor = 3
# Info findings are never limited.
info =
```

The `major` and `minor` limits come from the usual practice of the **Epitech** automated tests, not from the coding
style document. See [Compare with grader limits](../guides/limits.md).

### The strict preset

The `strict` preset extends `epitech` and sets these keys over it:

```ini
[preset]
name = strict
extends = epitech

[jccs]
# Every severity fails the run, info included.
fail_on = info

[rules]
# Every rule, preview rules included.
enable = *
```

Its rendered file says `# Built on: epitech.` and holds the `[limits]` of `epitech` unchanged.

### The relaxed preset

The `relaxed` preset sets these keys, with their comments:

```ini
[jccs]
# Only major and fatal findings fail the run.
fail_on = major
# Up to 10 failing findings are tolerated; lower it as the project improves.
max_errors = 10
# Heuristic checks give review items that never fail the run.
strict_heuristics = false

[rules]
enable =
disable =
    C-A1
    C-A2
    C-A3
    C-A4
    extensions/language_extensions
```

The `disable` list holds the built-in rules of severity `info`. Its `[limits]` keys stay empty: no limit.

## Structure

A preset uses the syntax of `.JCCS/.jccs.ini` (see [Syntax](configuration-file.md#syntax)): sections, `key = value`
or `key: value`, values continued on indented lines, full-line comments starting with `#` or `;`.

| Section             | Required | Content                                                              |
|---------------------|----------|----------------------------------------------------------------------|
| `[preset]`          | Yes      | What the preset is: [the preset section](#the-preset-section)        |
| `[jccs]`            | No       | Any key of [`[jccs]`](configuration-file.md#jccs)                    |
| `[paths]`           | No       | Any key of [`[paths]`](configuration-file.md#paths)                  |
| `[rules]`           | No       | Any key of [`[rules]`](configuration-file.md#rules)                  |
| `[history]`         | No       | Any key of [`[history]`](configuration-file.md#history)              |
| `[limits]`          | No       | Any key of [`[limits]`](configuration-file.md#limits)                |
| `[rule:<id>]`       | No       | Any key of [`[rule:<id>]`](configuration-file.md#ruleid)             |
| `[override:<glob>]` | No       | Any key of [`[override:<glob>]`](configuration-file.md#overrideglob) |

- Keys are not listed by the preset format: every section and key that `.JCCS/.jccs.ini` accepts is accepted, now
  and in later versions.
- A line outside any section, an indented line that continues no key, a repeated section or a repeated key is
  refused.
- The comment lines written right above a section header or a key, with no blank line between, belong to it and are
  copied with it. Other comments are dropped.

## The preset section

| Key                | Type                  | Default | Effect                                                               |
|--------------------|-----------------------|---------|----------------------------------------------------------------------|
| `name`             | name                  | -       | Required; the name of `--preset <name>`                              |
| `description`      | text, several lines   | -       | Required; the first line is shown by `--list-presets` and the wizard |
| `schema`           | integer, at least `1` | `1`     | Version of the preset format; a version above `1` is refused         |
| `extends`          | name or path          | not set | Base preset applied first: see [Extends](#extends)                   |
| `min_jccs_version` | version, e.g. `2.2.0` | not set | An older **JCCS** refuses the preset                                 |

- **`name`:** lower-case letters, digits, `-` and `_`, starting with a letter or a digit. `none` is reserved. For a
  built-in or global preset it equals the file name without `.ini`; a preset given by path may have any valid name.
- **`description`:** continuation lines are kept and written in the header of the rendered file.
- **`min_jccs_version`:** guards the preset itself. To make an older **JCCS** refuse the project, set
  `[jccs] min_jccs_version` in the preset: it is copied into `.JCCS/.jccs.ini`.
- Any other key of `[preset]` is refused, with a close spelling when there is one.

## Configuration sections

Every section other than `[preset]` is written into `.JCCS/.jccs.ini`:

| Section                                                 | Written as                                                      |
|---------------------------------------------------------|-----------------------------------------------------------------|
| `[jccs]`, `[paths]`, `[rules]`, `[history]`, `[limits]` | Each key set by the preset replaces its default, in place       |
| `[rule:<id>]`                                           | An active section, in place of the commented block of that rule |
| `[override:<glob>]`                                     | An active section at the end of the file, in the preset order   |

Keys that the preset leaves out keep their documented default in the rendered file. The rendered file says
`version = 2`, so a preset can set `[limits]`; a preset that sets `version = 1` together with `[limits]` is refused.

## Extends

`extends` names a base preset, by name ([lookup](#lookup) order) or by path. A relative path starts from the
directory of the preset that names it.

1. The base preset is loaded first, with its own `extends`.
2. The sections of the preset are merged over it, key by key: a key of the preset replaces the same key of the base.
3. The comments of a key of the preset replace the comments of the base key. When the preset key has no comment, the
   base comments stay.
4. The comments of a section header of the preset replace the base ones when the preset has some.
5. Sections only in the base come first, in the base order; new sections of the preset follow.

| Rule               | Value                                                   |
|--------------------|---------------------------------------------------------|
| Longest chain      | 8 presets, the first one included                       |
| Loop               | Refused: `The extends chain loops back to this preset.` |
| `description`      | Of the preset only; the base description is not written |
| `min_jccs_version` | Of the preset, else the one of its base                 |
| Rendered header    | `# Built on: <base>, ...`, deepest base first           |

## Validation

A preset is checked when it is loaded, and again once rendered, before `jccs init` writes anything:

1. The `[preset]` section: required keys, types, name, format version, `min_jccs_version`.
2. The other sections, with the loader of `.JCCS/.jccs.ini`: unknown sections and keys, value types and ranges,
   duplicate keys. Problems name the preset file, and its line when the loader knows it.
3. Each preset of the `extends` chain, the same way.
4. The rendered file, against the rules **JCCS** knows, built-in and custom: unknown rule selectors, unknown rule
   arguments, unknown checks, a rule configured twice, no active rule left.

Every problem stops `jccs init` with exit code `3`. Nothing is written.

## Rendering

The rendered `.JCCS/.jccs.ini` is the file that `jccs check` generates, with these changes:

| Part                 | Change                                                                                              |
|----------------------|-----------------------------------------------------------------------------------------------------|
| Header               | After the 5 generic lines: `# Preset: <name> (jccs init --preset <name>).`                          |
| Header               | `# Built on: <bases>.` when the preset extends another one                                          |
| Header               | The description, one comment line per line                                                          |
| Fixed section header | The comments of the preset section, above `[jccs]`, `[paths]`, `[rules]`, `[history]` or `[limits]` |
| Fixed key            | Generic description, then the preset comments, then the preset value                                |
| List value           | The layout of the preset: one item per line, indented with 4 spaces                                 |
| `[rule:<id>]`        | Active, after the per-rule introduction; the commented block of that rule is dropped                |
| `[override:<glob>]`  | Active, after the commented `[override:<glob>]` example                                             |

Without a preset (`--preset none`), the file is the same, byte for byte, as the one `jccs check` creates. `jccs init`
uses this to tell a file that was never edited from an edited one.

## Listing

`jccs init --list-presets` prints the built-in presets, then the global ones, sorted by name in each group:

```text
Presets (jccs init --preset <name>):
  epitech  built-in  The Epitech C coding style, strict, with the rejection limits of the Epitech automated tests (TA).
  relaxed  built-in  For a project that adopts the style step by step: only major and fatal findings fail, 10 tolerated.
  strict   built-in  Stricter than epitech: every rule, preview ones included, and every finding fails the run.
                     built on: epitech
  broken   global    invalid: /home/user/.JCCS-global/presets/broken.ini:6: Invalid value 'huge' for 'fail_on' in [jccs]: must be one of: info, minor, major, fatal.
  school   global    Settings shared by every project of the school.
  team     global    Rules of the team: school settings, shorter functions, no rule on the tests.
                     built on: school
none: the built-in defaults.
Write your own presets in /home/user/.JCCS-global/presets/<name>.ini.
```

| Column or line | Content                                                                    |
|----------------|----------------------------------------------------------------------------|
| Name           | File name without `.ini`                                                   |
| Source         | `built-in` or `global`                                                     |
| Summary        | First line of `description`, or `invalid:` and the first line of the error |
| `built on:`    | The bases of an `extends` chain, deepest first                             |

A file name that is not a valid preset name is listed as `invalid: invalid file name (lower-case letters, digits, '-'
and '_')`. Without any global preset, the list holds the built-in presets only.

## Error messages

Each message is printed after `jccs: error: `, with a `hint:` line when there is one. A message about a preset file
starts with its path, and its line when it is known (`<file>:<line>: `):

| Message                                                                             | Exit code |
|-------------------------------------------------------------------------------------|----------:|
| `Unknown preset '<name>'.`                                                          | `2`       |
| `No preset file at '<path>'.`                                                       | `2`       |
| `No [preset] section.`                                                              | `3`       |
| `[preset] has no name.`, `[preset] has no description.`                             | `3`       |
| `Invalid preset name '<name>'.`                                                     | `3`       |
| `The preset is named '<name>' but its file is '<file>'.`                            | `3`       |
| `Unknown key '<key>' in [preset].`                                                  | `3`       |
| `This preset uses the preset format <n>; JCCS <version> reads up to 1.`             | `3`       |
| `This preset needs JCCS <version> or newer (running <version>).`                    | `3`       |
| `Unknown preset '<name>' in extends.`                                               | `3`       |
| `The extends chain loops back to this preset.`                                      | `3`       |
| `The extends chain is longer than 8 presets.`                                       | `3`       |
| `Key line '<line>' outside of any section.`, `Duplicate key ...`                    | `3`       |
| Any message of an invalid `.jccs.ini`, such as `Unknown key 'max_error' in [jccs].` | `3`       |
| `Unknown rule selector '<selector>'.`, `Unknown argument ...` (rendered file)       | `3`       |

For example, a preset file `bad.ini` with `fail_on = huge` on line 6:

```text
jccs: error: /home/user/project/bad.ini:6: Invalid value 'huge' for 'fail_on' in [jccs]: must be one of: info, minor, major, fatal.
```

A problem found in the rendered file, such as `disable = C-Z9` in `[rules]`, names the preset file without a line:

```text
jccs: error: /home/user/project/bad.ini: Unknown rule selector 'C-Z9'.
hint: Did you mean 'C-G9'?
```

## Full example

A preset that sets keys of every kind of section, built on another preset named `school`:

```ini
[preset]
name = team
description = Rules of the team: school settings, shorter functions, no rule on the tests.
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
disable = functions
```

`jccs init --preset team` writes, among the generated lines:

```ini
# Preset: team (jccs init --preset team).
# Built on: school.
# Rules of the team: school settings, shorter functions, no rule on the tests.
...
# Files removed from the project entirely (vendored code, build output...).
# Leave the build output out of the project.
exclude =
    build/
    vendor/
...
[rule:C-F4]
# Function bodies of at most 25 lines.
max_lines = 25
...
[override:tests/**]
# No function rules in the tests.
disable = functions
```

## See also

- [Set up a project](../guides/init.md): use and write presets with `jccs init`
- [Configuration file](configuration-file.md): every section and key a preset can set
- [`jccs init`](cli/init.md): every flag of the command
- [Exit codes](exit-codes.md): what each exit code means
