# Select rules

[Documentation](../README.md) › Guides › Selecting rules

Run only some rules for one run, turn rules or single checks off for the project or for some paths, and choose which
severities fail the run.

## Contents

- [Before you start](#before-you-start)
- [Run a subset for one run](#run-a-subset-for-one-run)
- [Turn rules off for the project](#turn-rules-off-for-the-project)
- [Turn rules off for some paths](#turn-rules-off-for-some-paths)
- [Turn on preview rules](#turn-on-preview-rules)
- [Choose which severities fail](#choose-which-severities-fail)
- [Selectors](#selectors)
- [See also](#see-also)

## Before you start

- Find the names of the rules: `jccs rule --list` prints every rule by category, with its code, name, severity,
  status and state (`on` or `off`).
- Search by keyword in rule IDs, codes, titles, summaries and tags:

  ```bash
  jccs rule --search spaces
  ```

  The output looks like this:

  ```text
  global_scope
    C-G3  indentation_of_preprocessor  minor  stable     on   Indentation of preprocessor directives
    C-G7  trailing_spaces              minor  stable     on   Trailing spaces

  layout_inside_a_function_scope
    C-L2  indentation                  minor  stable     on   Indentation
    C-L3  spaces                       minor  stable     on   Spaces

  4 rule(s), 4 active.
  ```

The commands below take a rule as two words: its category, then its name (`global_scope trailing_spaces`).

## Run a subset for one run

`jccs check --only <category> <rule>` runs only the rules you name. Use `*` as the rule name for a whole category, and
quote it so the shell does not expand it:

```bash
jccs check --only functions '*'
```

Name several rules with several pairs after one `--only`, or repeat the flag (`-R` is the short form):

```bash
jccs check --only global_scope trailing_spaces layout_inside_a_function_scope blank_lines
```

The output looks like this:

```text
src/compute.c:12:26: minor [C-G7] trailing space(s)
src/compute.c:14:5: minor [C-L6:after_declarations] 0 blank line(s) after the declarations (expected 1)

Findings by rule:
  C-G7     1  Trailing spaces
  C-L6     1  Blank lines

Files analysed: 4  |  Findings: 2 (0 fatal, 0 major, 2 minor, 0 info)  |  To review: 0
Result: FAILED (2 finding(s) >= minor exceeded max_errors 0)
```

To run one check of a rule, add `:<check_id>` to the rule name. `jccs rule --show <category> <rule>` lists the check
IDs:

```bash
jccs check --only layout_inside_a_function_scope blank_lines:after_declarations
```

`--only` replaces the rule set of the configuration: rules turned off in `[rules]` or with `enabled = false` run when
you name them, and so do preview rules. Path overrides, per-check settings and rule arguments still apply. An unknown
rule stops the run with exit code `3` and a suggestion.

To change a rule argument for one run instead, use
[`--override`](../reference/cli/check.md#--override):

```bash
jccs check --override control_structures conditional_branching max_depth 2
```

## Turn rules off for the project

Turn a rule off with `jccs rule --disable`. It writes `enabled = false` in the `[rule:<id>]` section of
`.JCCS/.jccs.ini`:

```bash
jccs rule --disable functions comments_inside_a_function
```

The rule now shows `off` in `jccs rule --list`, and `jccs rule --enable` turns it back on. To turn off several rules
at once, or a single check, list selectors in `[rules] disable`:

```ini
[rules]
disable =
    C-F1
    C-L6:after_declarations
```

To turn off one check and keep the rest of its rule, you can also set the check key of the rule section:

```ini
[rule:layout_inside_a_function_scope/blank_lines]
check.after_declarations.enabled = false
```

## Turn rules off for some paths

An `[override:<glob>]` section enables or disables selectors for the files that match the glob. Later sections win
over earlier ones:

```ini
[override:tests/**]
disable = C-L6
```

To restrict one rule to some files, use the `include` and `exclude` keys of its section:

```ini
[rule:C-G7]
exclude = src/generated/**
```

`jccs check --exclude <path>` and `--include <glob>` select files for every rule. See
[Configure a project](configuration.md#choose-the-files-to-check).

## Turn on preview rules

Preview rules (a new custom rule, for example) are off until you enable them. Enable one rule with `jccs rule --enable
<category> <rule>`, or several with `[rules] enable`:

```ini
[rules]
enable = team
```

`enable = *` turns on every rule, preview rules included. The built-in `strict` preset of `jccs init` sets it: see
[Set up a project](init.md#use-a-preset).

## Choose which severities fail

Every finding has a severity: `info`, `minor`, `major` or `fatal`. `--fail-on` sets the lowest one that fails the
run; the other findings are still reported:

```bash
jccs check --fail-on major
```

In a project with no `major` or `fatal` finding, the result line becomes:

```text
Result: PASSED (0 finding(s) >= major within max_errors 0)
```

| To                                          | Command line            | `.JCCS/.jccs.ini`                       |
|---------------------------------------------|-------------------------|-----------------------------------------|
| Fail from a severity                        | `--fail-on <level>`     | `fail_on = <level>` in `[jccs]`         |
| Tolerate some findings                      | `--max-errors <n>`      | `max_errors = <n>` in `[jccs]`          |
| Change the severity of a rule               | -                       | `severity = <level>` in `[rule:<id>]`   |
| Change the severity of a check              | -                       | `check.<id>.severity = <level>`         |
| Count heuristic review items                | `--strict`              | `strict_heuristics = true` in `[jccs]`  |
| Show results below `minor`                  | `--min-severity info`   | -                                       |

`jccs rule --set <category> <rule> severity <level>` writes the severity of a rule for you. Since 2.1.0, results below
`minor` are hidden by default: a rule lowered to `info` no longer shows up unless you add `--min-severity info` or
count it with `--fail-on info`.

`--strict` also lowers the threshold to `info`; the configuration key does not, so pair it with `fail_on = info`.

## Selectors

`[rules]`, `[override:<glob>]` and `--only` accept the same selectors:

| Selector                | Selects                                  | Example                             |
|-------------------------|------------------------------------------|-------------------------------------|
| `*`                     | Every rule                               | `*`                                 |
| `<category>`            | Every rule of a category                 | `functions`                         |
| `<category>/*`          | Every rule of a category                 | `functions/*`                       |
| `<category>/<name>`     | One rule, by ID                          | `functions/number_of_lines`         |
| `<alias>`               | One rule, by code or alias               | `C-F4`                              |
| `<rule>:<check_id>`     | One check of one rule                    | `C-L6:after_declarations`           |

On the command line, `--only` takes the category and the name as two words; the `.ini` files take one selector per
item.

## See also

- [Configure a project](configuration.md): every setting of `.JCCS/.jccs.ini`
- [`jccs check`](../reference/cli/check.md): `--only`, `--override`, `--fail-on` and the other flags
- [Rules](../reference/rules/README.md): every built-in rule, with its checks and arguments
- [Findings and review items](../concepts/findings-and-review-items.md): what counts toward failure
