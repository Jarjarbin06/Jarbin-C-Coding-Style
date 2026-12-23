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
  jccs:epitech / global_scope (c)
    C-G3    indentation_of_preprocessor  minor  stable     on   Indentation of preprocessor directives
    C-G7    trailing_spaces              minor  stable     on   Trailing spaces

  jccs:epitech / layout_inside_a_function_scope (c)
    C-L2    indentation                  minor  stable     on   Indentation
    C-L3    spaces                       minor  stable     on   Spaces

  jccs:gnu / global_scope (c)
    CGNU-G5  comment_sentences            minor  stable     not selected  Comment sentences

  jccs:gnu / layout_inside_a_function_scope (c)
    CGNU-L2  indentation                  minor  stable     not selected  Indentation
    CGNU-L4  spaces                       minor  stable     not selected  Spaces

  jccs:linux / layout_inside_a_function_scope (c)
    CLINUX-L1  indentation                  major  stable     not selected  Indentation
    CLINUX-L4  spaces                       major  stable     not selected  Spaces

  9 rule(s), 4 active, 5 not selected.
  ```

  Each heading names the ruleset, the category and, in brackets, the language of its rules.

The commands below take one rule per word: its code (`C-G7`) or its qualified ID
(`jccs:epitech/global_scope/trailing_spaces`). Since 3.0.0, the 2.x form (`global_scope trailing_spaces`) is refused:
see [Migrate to JCCS 3](migrating-to-3.md).

## Choose a ruleset

A ruleset is the convention your files are checked against. Each language uses one ruleset per run. C has three:

| Ruleset   | Convention                    | Codes     |
|-----------|-------------------------------|-----------|
| `epitech` | **Epitech C Coding Style**    | `C-`      |
| `linux`   | **Linux** kernel coding style | `CLINUX-` |
| `gnu`     | **GNU Coding Standards**      | `CGNU-`   |

`epitech` is the default. The `linux` and `gnu` rulesets cover their whole guide: every category of the **Epitech C
Coding Style**, plus syntax and naming. Each of their rules names the section of its guide on the `guide:` line of
`jccs rule --show`. List the rulesets, their number of rules and the one in use:

```bash
jccs rule --list-rulesets
```

The output looks like this:

```text
RULESET       LANGUAGE  PREFIX   RULES  STATE
jccs:epitech  c         C-          42  selected, default
              Epitech C Coding Style: The coding style of Epitech for C projects: files, functions, layout, naming, headers and control structures.
jccs:gnu      c         CGNU-       49  -
              GNU Coding Standards: The C style of the GNU Coding Standards: function and structure layout in column one, 2-space indentation with braces on their own lines, space before parentheses, 79 columns, comments, naming and robust code.
jccs:linux    c         CLINUX-     32  -
              Linux kernel coding style: The coding style of the Linux kernel: tabs of 8, 80 columns, K&R braces, short functions, plain naming.
jccs:make     make      C-           3  selected, default
              Makefile rules of the Epitech C Coding Style: The rules of the Epitech C Coding Style that apply to Makefiles: the standard header, Unix line endings and the 80-column limit.
```

Choose the ruleset of the project in the `[rulesets]` section of `.JCCS/jccs.ini`:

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

src/compute.c:13:12: major [CLINUX-L4:binary_operator] operator '+' must have one space on each side
src/compute.c:13:15: major [CLINUX-G1] trailing whitespace
src/compute.c:15:1: major [CLINUX-L1:spaces] spaces used for indentation, use tabs
...
src/main.c:12:26: major [CLINUX-G1] trailing whitespace

Findings by rule:
  CLINUX-L1     7  Indentation
  CLINUX-G1     2  Trailing whitespace
  CLINUX-C1     1  Indentation depth
  CLINUX-C2     1  Braces
  CLINUX-L4     1  Spaces

Files analysed: 3  |  Findings: 12 (0 fatal, 11 major, 1 minor, 0 info)  |  To review: 0  |  Hidden: 25 below minor
Result: FAILED (12 finding(s) >= minor exceeded max_errors 0)
```

The `linux` and `gnu` rulesets also ask questions a checker cannot answer, such as whether a function does one
thing: these are `info` review items. They are hidden by default (`Hidden: 25 below minor` above), do not fail the
run by default, and `jccs check --ruleset linux --min-severity info` shows them.

The text report starts with `Rulesets:` when a language does not use its default ruleset. `--ruleset` also works with
`jccs watch`, `jccs rule`, `jccs explain` and `jccs ui`. An unknown ruleset stops the command with exit code `2` on
the command line and `3` in `jccs.ini`.

The rules of the other rulesets stay off. To add one of them, name it in `[rules] enable` or `--only`: only that rule
joins the run. **JCCS** does not detect two rules that contradict each other.

### Makefiles

Since 3.0.0, Makefiles (`Makefile`, `makefile`, `GNUmakefile`, `*.mk`) are a language of their own, `make`, with one
ruleset, `make`. It holds the three rules of the **Epitech C Coding Style** that apply to Makefiles: the file header
(`C-G1`), Unix line endings (`C-G6`, fixed by `--fix`) and the 80-column limit (`C-F3`). It follows the ruleset of C:

| Ruleset of C         | Makefiles checked                   |
|----------------------|-------------------------------------|
| `epitech` (default)  | Yes, by `jccs:make`                 |
| `linux` or `gnu`     | No: neither guide covers Makefiles  |

With the default `epitech` ruleset, a project with a C file and a Makefile gives findings for both:

```bash
jccs check
```

The output looks like this:

```text
Makefile:1:1: minor [C-G1:makefile_header] missing or invalid standard header
Makefile:3:78: major [C-F3] line is 99 columns long (max 80)
src/main.c:1:1: minor [C-G1:c_header] missing or invalid standard header

Findings by rule:
  C-G1     2  File header
  C-F3     1  Number of columns

Files analysed: 2  |  Findings: 3 (0 fatal, 1 major, 2 minor, 0 info)  |  To review: 0  |  Hidden: 4 below minor
Result: FAILED (3 finding(s) >= minor exceeded max_errors 0)
```

With `--ruleset linux`, the Makefile gets no finding. To keep checking Makefiles with another ruleset of C, select
the `make` ruleset too, with `make = make` in `[rulesets]` or for one run:

```bash
jccs check --ruleset linux --ruleset make=make
```

The output looks like this:

```text
Rulesets: c=linux

Makefile:1:1: minor [C-G1:makefile_header] missing or invalid standard header
Makefile:3:78: major [C-F3] line is 99 columns long (max 80)

Findings by rule:
  C-F3     1  Number of columns
  C-G1     1  File header

Files analysed: 2  |  Findings: 2 (0 fatal, 1 major, 1 minor, 0 info)  |  To review: 0  |  Hidden: 6 below minor
Result: FAILED (2 finding(s) >= minor exceeded max_errors 0)
```

The Makefile rules keep the codes `C-G1`, `C-G6` and `C-F3`, so a code selects the rule of C and the rule of Make: see
[Selectors](#selectors).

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
src/main.c:12:26: minor [C-G7] trailing space(s)

Findings by rule:
  C-G7     2  Trailing spaces
  C-L6     1  Blank lines

Files analysed: 3  |  Findings: 3 (0 fatal, 0 major, 3 minor, 0 info)  |  To review: 0
Result: FAILED (3 finding(s) >= minor exceeded max_errors 0)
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

Only that check reports:

```text
src/compute.c:13:5: minor [C-L6:after_declarations] 0 blank line(s) after the declarations (expected 1)
...
```

`--only` replaces the rule set of the configuration: rules turned off in `[rules]` or with `enabled = false` run when
you name them, and so do preview rules and the rules of a ruleset that is not selected. Path overrides, per-check
settings and rule arguments still apply. An unknown rule stops the run with exit code `3` and a suggestion; a 2.x rule
ID stops it with exit code `2` and the qualified ID to use:

```text
jccs: error: --only: 'functions/number_of_lines' is not a rule ID in JCCS 3.0.0; did you mean jccs:epitech/functions/number_of_lines (C-F4)?
hint: Rule IDs are qualified since 3.0.0. See the migration guide: https://github.com/Jarjarbin06/Jarbin-C-Coding-Style/blob/main/docs/guides/migrating-to-3.md
```

To change a rule argument for one run instead, use
[`--override`](../reference/cli/check.md#--override) with the rule, the argument and the value:

```bash
jccs check --override C-C1 max_depth 3
```

With the default `max_depth = 2`, the rule reports the third level of nesting; with `3`, it reports the fourth:

```text
src/compute.c:17:17: major [C-C1] nested conditional branches with a depth of 4
...
```

## Turn rules off for the project

Turn a rule off with `jccs rule --disable`. It writes `enabled = false` in the `[rule:<id>]` section of
`.JCCS/jccs.ini`:

```bash
jccs rule --disable C-F8
```

The output looks like this:

```text
[rule:jccs:epitech/functions/comments_inside_a_function] enabled = false  (/home/user/demo/.JCCS/jccs.ini)
```

The rule now shows `off` in `jccs rule --list --category functions`:

```text
  C-F8    comments_inside_a_function    minor  stable     off  Comments inside a function
```

`jccs rule --enable C-F8` turns it back on. To turn off several rules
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

To accept one finding rather than a rule, write a directive next to the code:

| Need                                     | Use                                                                    |
|------------------------------------------|------------------------------------------------------------------------|
| A rule off for the project               | `[rules] disable` or `[rule:<id>] enabled = false`                     |
| A rule off for a folder or some files    | `[override:<glob>]`, or `exclude` in `[rule:<id>]`                     |
| One finding accepted, with a reason      | `// jccs: ignore[<code>] -- <reason>`: see [Suppress findings](suppressing-findings.md) |

## Turn on preview rules

Preview rules (a new custom rule, for example) are off until you enable them. Enable one rule with
`jccs rule --enable <rule>`, or several with `[rules] enable`:

```ini
[rules]
enable = project:team/*
```

`enable = *` turns on every rule of the selected rulesets and every custom rule, preview rules included. `[rules]
enable` also adds single rules of a ruleset that is not selected, such as `enable = CLINUX-G1`.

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

| To                                          | Command line            | `.JCCS/jccs.ini`                        |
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

| Selector                            | Selects                                      | Example                                  |
|-------------------------------------|----------------------------------------------|------------------------------------------|
| `*`                                 | Rules of the selected rulesets, custom rules | `*`                                      |
| `<package>:*`                       | Rules of a package in the selected rulesets  | `jccs:*`, `project:*`                    |
| `language:<language>`               | Rules of a language in the selected rulesets | `language:make`                          |
| `<package>:<set>/<category>/<name>` | One rule, by qualified ID                    | `jccs:epitech/functions/number_of_lines` |
| `<package>:<set>/<category>/*`      | Every rule of a category of a ruleset        | `jccs:epitech/functions/*`               |
| `<package>:<set>/*`                 | Every rule of a ruleset                      | `jccs:linux/*`                           |
| `project:<category>/<name>`         | One custom rule                              | `project:team/no_todo`                   |
| `<code>`, `<alias>`                 | One rule, by code or alias                   | `C-F4`                                   |
| `<code pattern>`                    | Every rule whose code or alias matches       | `C-F*`                                   |
| `<rule>:<check_id>`                 | One check of one rule                        | `C-L6:after_declarations`                |

A code is unique within a language, not across languages: `C-G1` and `C-F3` each name one rule of C and one rule of
Make, and select both. To name only one of them, use its qualified ID (`jccs:make/global_scope/file_header`) or one of
its checks (`C-G1:makefile_header`). A check ID that both rules have selects both: `C-F3:columns` is the check of C
and the check of Make; `jccs:make/functions/number_of_columns:columns` names the Make one alone.

The package is `jccs` for the rulesets shipped with **JCCS** and `project` for custom rules. On the command line and
in the `.ini` files, each selector is one word. A 2.x selector (`functions`, `functions/*`,
`functions/number_of_lines`) is refused with the qualified form to use.

Since 3.0.0, `<package>:*` and `language:<language>` select only rules that run by default in their language: rules
of the selected rulesets, and custom rules. `jccs:*` with `--ruleset linux` gives the rules of `jccs:linux`, not those
of `jccs:epitech`. `language:make` gives the Makefile rules: `jccs:make` while C uses `epitech`, plus the custom
rules written for Makefiles. With `--ruleset linux`, `jccs:make` is not selected, so `language:make` keeps only the
custom ones. To name the rules of a ruleset that is not selected, use `<package>:<set>/*`.

A `language:` selector that selects no rule, such as `language:make` with `--ruleset linux` and no custom rule for
Makefiles, or a language that does not exist, stops the run with exit code `3` and a suggestion:

```bash
jccs check --only language:mak
```

The output looks like this:

```text
jccs: error: Unknown rule selector 'language:mak'.
hint: Did you mean 'language:make'?
```

## See also

- [Configure a project](configuration.md): every setting of `.JCCS/jccs.ini`
- [`jccs check`](../reference/cli/check.md): `--only`, `--override`, `--ruleset`, `--fail-on` and the other flags
- [Rules](../reference/rules/README.md): every ruleset and its rules, with their checks and arguments
- [Migrate to JCCS 3](migrating-to-3.md): the 2.x rule IDs and their 3.0.0 form
- [Findings and review items](../concepts/findings-and-review-items.md): what counts toward failure
- [Suppress findings in the code](suppressing-findings.md): accept one finding with a comment
