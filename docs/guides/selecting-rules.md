# Select rules

[Documentation](../README.md) › Guides › Selecting rules

Choose the ruleset your files are checked against, run only some rules for one run, turn rules or single checks off
for the project or for some paths, and choose which severities fail the run.

## Contents

- [Before you start](#before-you-start)
- [Choose a ruleset](#choose-a-ruleset)
- [Run a subset for one run](#run-a-subset-for-one-run)
- [Turn rules off for the project](#turn-rules-off-for-the-project)
- [Turn rules off for some paths](#turn-rules-off-for-some-paths)
- [Turn on preview rules](#turn-on-preview-rules)
- [Choose which severities fail](#choose-which-severities-fail)
- [Selectors](#selectors)
- [See also](#see-also)

## Before you start

- Find the names of the rules: `jccs rule --list` prints every rule by ruleset and category, with its code, name,
  severity, status and state (`on`, `off`, or `not selected` for a rule of another ruleset).
- Search by keyword in rule IDs, codes, titles, summaries and tags:

  ```bash
  jccs rule --search spaces
  ```

  The output looks like this:

  ```text
  jccs:epitech / global_scope
    C-G3  indentation_of_preprocessor  minor  stable     on   Indentation of preprocessor directives
    C-G7  trailing_spaces              minor  stable     on   Trailing spaces

  jccs:epitech / layout_inside_a_function_scope
    C-L2  indentation                  minor  stable     on   Indentation
    C-L3  spaces                       minor  stable     on   Spaces

  4 rule(s), 4 active, 0 not selected.
  ```

The commands below take one rule per word: its code (`C-G7`) or its qualified ID
(`jccs:epitech/global_scope/trailing_spaces`). Since 3.0.0, the 2.x form (`global_scope trailing_spaces`) is refused:
see [Migrate to JCCS 3](migrating-to-3.md).

## Choose a ruleset

A ruleset is the convention your files are checked against. Each language uses one ruleset per run. C has three:

| Ruleset   | Convention                       | Codes  |
|-----------|----------------------------------|--------|
| `epitech` | **Epitech C Coding Style**       | `C-`   |
| `linux`   | **Linux** kernel coding style    | `LNX-` |
| `gnu`     | **GNU Coding Standards**         | `GNU-` |

`epitech` is the default. The `linux` and `gnu` rulesets cover their whole guide: every category of the **Epitech C
Coding Style**, plus syntax and naming. Each of their rules names the section of its guide on the `guide:` line of
`jccs rule --show`. List the rulesets, their number of rules and the one in use:

```bash
jccs rule --list-rulesets
```

The output looks like this:

```text
RULESET       LANGUAGE  PREFIX  RULES  STATE
jccs:epitech  c         C-         42  selected, default
              Epitech C Coding Style: The coding style of Epitech for C projects: files, functions, layout, naming, headers and control structures.
jccs:gnu      c         GNU-       49  -
              GNU Coding Standards: The C style of the GNU Coding Standards: function and structure layout in column one, 2-space indentation with braces on their own lines, space before parentheses, 79 columns, comments, naming and robust code.
jccs:linux    c         LNX-       32  -
              Linux kernel coding style: The coding style of the Linux kernel: tabs of 8, 80 columns, K&R braces, short functions, plain naming.
```

Choose the ruleset of the project in the `[rulesets]` section of `.JCCS/.jccs.ini`:

```ini
[rulesets]
c = linux
```

Or choose it for one run with `--ruleset`, which wins over `[rulesets]`. `--ruleset linux` and `--ruleset c=linux`
are the same here, since only C has a `linux` ruleset:

```bash
jccs check --ruleset linux
```

The same files give other findings: the kernel style indents with tabs, where the **Epitech C Coding Style** uses
4 spaces. The output looks like this:

```text
Rulesets: c=linux

src/compute.c:13:12: major [LNX-L4:binary_operator] operator '+' must have one space on each side
src/compute.c:13:15: major [LNX-G1] trailing whitespace
src/compute.c:15:1: major [LNX-L1:spaces] spaces used for indentation, use tabs
...
src/main.c:14:16: major [LNX-G1] trailing whitespace

Findings by rule:
  LNX-L1     5  Indentation
  LNX-G1     2  Trailing whitespace
  LNX-L4     2  Spaces
  LNX-C1     1  Indentation depth
  LNX-C2     1  Braces

Files analysed: 4  |  Findings: 11 (0 fatal, 10 major, 1 minor, 0 info)  |  To review: 0  |  Hidden: 33 below minor
Result: FAILED (11 finding(s) >= minor exceeded max_errors 0)
```

The `linux` and `gnu` rulesets also ask questions a checker cannot answer, such as whether a function does one
thing: these are `info` review items. They are hidden by default (`Hidden: 33 below minor` above), do not fail the
run by default, and `jccs check --ruleset linux --min-severity info` shows them.

The text report starts with `Rulesets:` when a language does not use its default ruleset. `--ruleset` also works with
`jccs watch`, `jccs rule`, `jccs explain` and `jccs ui`. An unknown ruleset stops the command with exit code `2` on
the command line and `3` in `.jccs.ini`.

The rules of the other rulesets stay off. To add one of them, name it in `[rules] enable` or `--only`: only that rule
joins the run. **JCCS** does not detect two rules that contradict each other.

## Run a subset for one run

`jccs check --only <selector>` runs only the rules you name. Name several rules after one `--only`, or repeat the flag
(`-R` is the short form):

```bash
jccs check --only C-G7 C-L6
```

The output looks like this:

```text
src/compute.c:13:5: minor [C-L6:after_declarations] 0 blank line(s) after the declarations (expected 1)
src/compute.c:13:15: minor [C-G7] trailing space(s)

Findings by rule:
  C-G7     1  Trailing spaces
  C-L6     1  Blank lines

Files analysed: 4  |  Findings: 2 (0 fatal, 0 major, 2 minor, 0 info)  |  To review: 0
Result: FAILED (2 finding(s) >= minor exceeded max_errors 0)
```

To run a whole category, use a group (`jccs:epitech/functions/*`) or a code pattern (`C-F*`). Quote it so the shell
does not expand it:

```bash
jccs check --only 'C-F*'
```

To run one check of a rule, add `:<check_id>` to the rule. `jccs rule --show <rule>` lists the check IDs:

```bash
jccs check --only C-L6:after_declarations
```

`--only` replaces the rule set of the configuration: rules turned off in `[rules]` or with `enabled = false` run when
you name them, and so do preview rules and the rules of a ruleset that is not selected. Path overrides, per-check
settings and rule arguments still apply. An unknown rule stops the run with exit code `3` and a suggestion; a 2.x rule
ID stops it with exit code `2` and the qualified ID to use.

To change a rule argument for one run instead, use
[`--override`](../reference/cli/check.md#--override) with the rule, the argument and the value:

```bash
jccs check --override C-C1 max_depth 2
```

## Turn rules off for the project

Turn a rule off with `jccs rule --disable`. It writes `enabled = false` in the `[rule:<id>]` section of
`.JCCS/.jccs.ini`:

```bash
jccs rule --disable C-F8
```

The output looks like this:

```text
[rule:jccs:epitech/functions/comments_inside_a_function] enabled = false  (/home/user/demo/.JCCS/.jccs.ini)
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
[rule:C-L6]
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

Preview rules (a new custom rule, for example) are off until you enable them. Enable one rule with
`jccs rule --enable <rule>`, or several with `[rules] enable`:

```ini
[rules]
enable = project:team/*
```

`enable = *` turns on every rule of the selected rulesets and every custom rule, preview rules included. `[rules]
enable` also adds single rules of a ruleset that is not selected, such as `enable = LNX-G1`.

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

`jccs rule --set <rule> severity <level>` writes the severity of a rule for you. Since 2.1.0, results below
`minor` are hidden by default: a rule lowered to `info` no longer shows up unless you add `--min-severity info` or
count it with `--fail-on info`.

`--strict` also lowers the threshold to `info`; the configuration key does not, so pair it with `fail_on = info`.

## Selectors

`[rules]`, `[override:<glob>]` and `--only` accept the same selectors:

| Selector                            | Selects                                       | Example                                  |
|-------------------------------------|-----------------------------------------------|------------------------------------------|
| `*`                                 | Rules of the selected rulesets, custom rules  | `*`                                      |
| `<package>:<set>/<category>/<name>` | One rule, by qualified ID                     | `jccs:epitech/functions/number_of_lines` |
| `<package>:<set>/<category>/*`      | Every rule of a category of a ruleset         | `jccs:epitech/functions/*`               |
| `<package>:<set>/*`                 | Every rule of a ruleset                       | `jccs:linux/*`                           |
| `project:<category>/<name>`         | One custom rule                               | `project:team/no_todo`                   |
| `<code>`, `<alias>`                 | One rule, by code or alias                    | `C-F4`                                   |
| `<code pattern>`                    | Every rule whose code or alias matches        | `C-F*`                                   |
| `<rule>:<check_id>`                 | One check of one rule                         | `C-L6:after_declarations`                |

The package is `jccs` for the rulesets shipped with **JCCS** and `project` for custom rules. On the command line and
in the `.ini` files, each selector is one word. A 2.x selector (`functions`, `functions/*`,
`functions/number_of_lines`) is refused with the qualified form to use.

## See also

- [Configure a project](configuration.md): every setting of `.JCCS/.jccs.ini`
- [`jccs check`](../reference/cli/check.md): `--only`, `--override`, `--ruleset`, `--fail-on` and the other flags
- [Rules](../reference/rules/README.md): every ruleset and its rules, with their checks and arguments
- [Migrate to JCCS 3](migrating-to-3.md): the 2.x rule IDs and their 3.0.0 form
- [Findings and review items](../concepts/findings-and-review-items.md): what counts toward failure
