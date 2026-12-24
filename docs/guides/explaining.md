# Understand a rule

[Documentation](../README.md) › Guides › Understand a rule

Learn why a rule exists, how your project sets it, how to fix its findings and how to turn it off, with
`jccs explain` (since 2.2.0). Read this when a finding surprises you or before you change a rule.

## Contents

- [Explain a code](#explain-a-code)
- [Read the explanation](#read-the-explanation)
- [Codes you can explain](#codes-you-can-explain)
- [See the values of a project](#see-the-values-of-a-project)
- [Show more or fewer examples](#show-more-or-fewer-examples)
- [List the codes and use JSON](#list-the-codes-and-use-json)
- [Explain every finding of a check](#explain-every-finding-of-a-check)
- [Troubleshooting](#troubleshooting)
- [See also](#see-also)

## Explain a code

Give the code printed in a finding, in any case:

```bash
jccs explain C-F4
```

The output looks like this:

```text
C-F4  Number of lines  (jccs:epitech/functions/number_of_lines)
Severity: major   Detection: automatic   Status: stable, enabled in this project

Why
  A short function fits on one screen and can be understood in a single read. Long bodies usually
  mix several tasks, which makes them harder to test, review and reuse.

Rule
  The body of a function is as short as possible and does not exceed 20 lines.

Checks
  body_lines  major  automatic  max_lines = 20 (default)

Fix
  No safe fix. Move coherent groups of statements into helper functions with descriptive names.

Example
  bad   long.c  (1 finding, lines 6 to 20 cut)
   1 > void count_up(void)
       ^ body_lines
   2   {
   3       my_put_nbr(1);
   4       my_put_nbr(2);
   5       my_put_nbr(3);
      ...
  21       my_put_nbr(19);
  22       my_put_nbr(20);
  23       my_put_nbr(21);
  24   }
  good  short.c
   1   int main(void)
   2   {
   3       printf("hello, world\n");
   4       return 0;
   5   }

Turn off
  For the whole project, in .JCCS/jccs.ini:
    [rules]
    disable = C-F4
  For some files only:
    [override:<glob>]
    disable = C-F4

Suppressible: yes
  // jccs: ignore[C-F4] -- <reason>

See https://github.com/Jarjarbin06/Jarbin-C-Coding-Style/blob/v3.10.0/docs/reference/rules/epitech/functions.md#c-f4-number-of-lines
```

`jccs explain` takes exactly one code, of any ruleset. It only reads: it never creates `.JCCS/` and never changes a
file. A code that names a rule of C and a rule of Make, such as `C-F3`, explains both, separated by a line of dashes.

## Read the explanation

| Section      | Content                                                                                    |
|--------------|--------------------------------------------------------------------------------------------|
| Title        | Code, title and qualified rule ID                                                          |
| Status       | Severity, detection, status, and whether the rule is enabled in the project                |
| Why          | Why the rule exists                                                                        |
| Rule         | What the rule requires                                                                     |
| Arguments    | Arguments not shown under Checks, with their value and where it comes from                 |
| Checks       | One line per check: severity, detection, effective arguments; `>` marks the selected check |
| Fix          | Whether `jccs check --fix` fixes it safely, then how to fix it by hand                     |
| Example      | The first bad example, with a mark under each finding, then the first good example         |
| Turn off     | The configuration that turns the rule off, and the project entries that already do         |
| Suppressible | Whether an inline directive may suppress one finding, and that directive (since 3.5.0)     |
| See          | Link to the reference page of the rule, for the version of **JCCS** you run                |

- Sections without content are left out: a rule without arguments has no **Arguments** section.
- Long example files are cut in the middle; the header says which lines, for example `lines 6 to 20 cut`.
- A heuristic or manual rule adds a line under the status, such as
  `Manual: JCCS cannot check this rule; it is listed for review.`

### Suppressible

Since 3.5.0, **Suppressible** says whether a finding of the rule can be hidden with an
[inline directive](suppressing-findings.md). When it can, the next line is a directive in the language of the rule:
replace `<reason>` with why the code is right as it is. When it cannot, the reason follows `no`:

| Value             | Why                                                                       |
|-------------------|---------------------------------------------------------------------------|
| `yes`             | A directive suppresses the finding                                        |
| `no (fatal)`      | The rule is `fatal`: a `fatal` finding is never suppressed                |
| `no (rule file)`  | The rule file sets `suppressible = false`                                 |
| `no (project)`    | `[rule:<id>] suppressible = false` in the project configuration           |

```bash
jccs explain C-G10 --no-examples
```

The section looks like this:

```text
Suppressible: no (fatal)
```

The value takes the project into account, as the severity does: see
[See the values of a project](#see-the-values-of-a-project). `jccs rule --show <rule>` prints the same value on one
line:

```text
suppressible: yes   // jccs: ignore[C-F2] -- <reason>
```

The JSON of `jccs rule --show --json` and `jccs rule --list --json` holds it as the `suppressible` object described
in [List the codes and use JSON](#list-the-codes-and-use-json); their `schema_version` is `3` since 3.5.0.

## Codes you can explain

| Form              | Example                                  | Explains                                          |
|-------------------|------------------------------------------|---------------------------------------------------|
| Rule code         | `C-F4`, `c-f4`, `CLINUX-G1`              | The rule with that code, in any ruleset           |
| Qualified rule ID | `jccs:epitech/functions/number_of_lines` | That rule, built-in or custom (`project:` prefix) |
| Check selector    | `C-L3:comma`                             | The rule, with that check marked by `>`           |
| Alias             | a value of `aliases`                     | The rule that declares the alias                  |
| Custom code       | the `code` of a custom rule              | That custom rule of the project                   |
| Internal code     | `jccs/syntax-error`                      | A diagnostic of **JCCS** itself                   |
| Addon error code  | `python:E0001`                           | An error of an installed [addon](addons.md)       |

A rule of a ruleset that the project does not select is explained too. A 2.x rule ID such as
`functions/number_of_lines` is refused with exit code `2` and the qualified ID to use.

The internal codes are `jccs/syntax-error`, `jccs/encoding`, `jccs/file-skipped`, `jccs/fix-rejected`,
`jccs/internal-error`, `jccs/analysis-error`, since 3.6.0 `jccs/timeout`, and since 3.5.0 the three codes of the
inline directives: `jccs/invalid-suppression`, `jccs/unused-suppression` and `jccs/ignored-suppression` (see
[Read the directive diagnostics](suppressing-findings.md#read-the-directive-diagnostics)). Their explanation gives
the reason and the fix:

```bash
jccs explain jccs/syntax-error
```

```text
jccs/syntax-error  Syntax error
Detection: internal

Why
  JCCS could not parse part of the file, so the rules that need its structure skip that region. The
  other rules still run on the whole file.

Fix
  Fix the syntax error and compile the file; the region is checked again on the next run.

See https://github.com/Jarjarbin06/Jarbin-C-Coding-Style/blob/v3.10.0/docs/troubleshooting.md
```

## See the values of a project

Inside a project, `jccs explain` shows the effective values of `.JCCS/jccs.ini`: severity, arguments and whether
the rule is enabled. The project is found the same way as for `jccs check`, starting from the current directory.

With `severity = minor` and `max_columns = 100` in `[rule:C-F3]`:

```bash
jccs explain C-F3 --no-examples
```

```text
C-F3  Number of columns  (jccs:epitech/functions/number_of_columns)
Severity: minor (rule file: major)   Detection: automatic   Status: stable, enabled in this project
...
Checks
  columns  minor  automatic  tab_width = 4 (default), max_columns = 100 (project; default 80)
...
```

When the project turns the rule off, the status says `disabled in this project` and **Turn off** names the entry:

```text
  Already disabled by: [rules] disable = C-F4
```

| Flag              | Effect                                                                     |
|-------------------|----------------------------------------------------------------------------|
| `-r <dir>`        | Find the project from `<dir>` instead of the current directory             |
| `-c <path>`       | Read this configuration file, or the `jccs.ini` of this directory          |
| `--ruleset <set>` | Use this ruleset for the values shown; `--list` then shows only that set   |

Outside a project, the status line ends with `(built-in values)`. Your global configuration
(`~/.JCCS-global/config.ini`) is never read.

Outside a project, the example of [Explain a code](#explain-a-code) starts with:

```text
C-F4  Number of lines  (jccs:epitech/functions/number_of_lines)
Severity: major   Detection: automatic   Status: stable (built-in values)
```

## Show more or fewer examples

| Command                           | Examples shown                                        |
|-----------------------------------|-------------------------------------------------------|
| `jccs explain C-L3`               | The first bad and the first good one, long files cut  |
| `jccs explain C-L3 --examples`    | Every example, in full                                |
| `jccs explain C-L3 --no-examples` | None                                                  |

`--examples` and `--no-examples` cannot be used together, nor with `--list` (exit code `2`):

```text
jccs: error: Flags '--examples', '--no-examples' cannot be used together.
```

## List the codes and use JSON

`--list` prints every code with its title, separated by a tab, grouped by language and ruleset: the selected ruleset
is marked `(selected)`. Codes come in natural order; a rule without a code is listed by its qualified ID, and a code
that names a rule of C and a rule of Make gets its qualified ID in a third column. The custom rules of the project
come after the rulesets, and the internal codes come last.

```bash
jccs explain --list
```

```text
c: jccs:epitech, Epitech C Coding Style (selected)
C-A1	Constant pointers
C-A2	Typing
C-A3	Line break at the end of file
...
C-F3	Number of columns	jccs:epitech/functions/number_of_columns
...
jccs:epitech/extensions/language_extensions	Language extensions

c: jccs:gnu, GNU Coding Standards
CGNU-A1	No arbitrary limits
CGNU-A2	System call errors
CGNU-A3	Memory allocation
...
CGNU-V9	Command-line option variables

c: jccs:linux, Linux kernel coding style
CLINUX-A1	Allocating memory
CLINUX-A2	Kernel macros
CLINUX-A3	Crashing the kernel
...
CLINUX-V5	Using bool

make: jccs:make, Makefile rules of the Epitech C Coding Style (selected)
C-F3	Number of columns	jccs:make/functions/number_of_columns
C-G1	File header	jccs:make/global_scope/file_header
C-G6	Line endings	jccs:make/global_scope/line_endings

Internal codes
jccs/syntax-error	Syntax error
jccs/encoding	Encoding
jccs/file-skipped	File skipped
jccs/timeout	Time budget reached
jccs/fix-rejected	Fix rejected
jccs/internal-error	Internal error
jccs/analysis-error	Analysis error
jccs/invalid-suppression	Invalid suppression
jccs/unused-suppression	Unused suppression
jccs/ignored-suppression	Ignored suppression
```

`--json` prints one JSON object instead of the text, for scripts and editors:

```bash
jccs explain jccs:epitech/functions/number_of_lines --json
```

```json
{
  "schema_version": 3,
  "jccs_version": "3.10.0",
  "query": "jccs:epitech/functions/number_of_lines",
  "matched_by": "rule_id",
  "project": {
    "root": "/home/user/demo",
    "config": "/home/user/demo/.JCCS/jccs.ini",
    "valid": true
  },
  "explanations": [
...
```

| Field            | Content                                                                                      |
|------------------|----------------------------------------------------------------------------------------------|
| `schema_version` | `3` since 3.5.0 (`2` from 3.0.0 to 3.4.x)                                                    |
| `jccs_version`   | Version of **JCCS**                                                                          |
| `query`          | The code as you typed it                                                                     |
| `matched_by`     | `epitech_code`, `rule_code`, `rule_id`, `check_selector`, `alias`, `custom_code`, `internal` |
| `project`        | `root`, `config` and `valid`; `null` outside a project                                       |
| `explanations`   | One object per explained rule or code                                                        |

Each explanation holds `kind` (`rule` or `internal`), `code`, `rule_id`, `title`, `severity`, `default_severity`,
`detection`, `status`, `builtin`, `source`, `enabled`, `rationale`, `rationale_origin` (`rationale`; `summary` when the
rule has no rationale; `none` when it has neither), `summary`, `advice`, `doc`, `selected_check`, `arguments`, `checks`,
`examples`, `suppressible` and `turn_off`. JSON examples are never cut. `jccs explain --list --json` prints the list as
`codes`, each with `code`, `title`, `rule_id`, `kind`, `builtin`, and since 3.0.0 `language`, `ruleset`, `ruleset_title`
and `selected`. Since 3.9.0, a JSON Schema of both outputs ships with **JCCS**:
`sources/outputs/json/explain.schema.json`, next to the schema of the `check` report.

Since 3.0.0, `rule_id` is a qualified ID, and the `--list` entries gain the fields above. Since 3.5.0,
`schema_version` is `3`: each explanation has `suppressible`, with `suppressible` (`true` or `false`), `source`
(`rule`, `fatal`, `project`, or `internal` for an internal code) and `directive` (`null` when not suppressible):

```json
"suppressible": {
  "suppressible": true,
  "source": "rule",
  "directive": "// jccs: ignore[C-F4] -- <reason>"
},
```

## Explain every finding of a check

`jccs check --explain` adds two lines under each finding and review item shown: the first sentence of why the rule
exists, and the command that tells more.

```bash
jccs check --explain
```

```text
main.c:8:15: minor [C-L3:comma] no space before a comma and one space after it
    why: Uniform spacing lets the eye separate names, operators and punctuation without effort.
    see: jccs explain C-L3:comma
main.c:10:13: minor [C-L3:binary_operator] operator '+' must have one space on both sides
    why: Uniform spacing lets the eye separate names, operators and punctuation without effort.
    see: jccs explain C-L3:binary_operator

Findings by rule:
  C-L3     2  Spaces

Files analysed: 1  |  Findings: 2 (0 fatal, 0 major, 2 minor, 0 info)  |  To review: 0  |  Hidden: 5 below minor
Result: FAILED (2 finding(s) >= minor exceeded max_errors 0)
```

- The `json` format adds an `explanation` object (`rationale`, `advice`, `doc`) to each diagnostic.
- The `sarif` format adds `help.markdown` to each rule: the rationale, **How to fix**, and the `jccs explain`
  command with a link to the reference page.
- The `html` report adds a **Why this matters** dropdown under each item, with a **Copy** button for the
  `jccs explain` command.
- The `junit` and `github` formats are unchanged. See [Report formats](../reference/report-formats.md#diagnostics).
- The exit code, the counts and the order of the results do not change.
- `--explain` is refused with `--summary-only`, `--super-silent` and `--extreme-silent` (exit code `2`).

To turn it on for every check of a project, set `explain` in `[jccs]` of `.JCCS/jccs.ini`:

```ini
[jccs]
explain = true
```

The key belongs to the project configuration only. With `--summary-only` or a silent level, it is ignored instead of
refused.

## Troubleshooting

| Message or problem                                    | Cause and fix                                                                     |
|-------------------------------------------------------|-----------------------------------------------------------------------------------|
| `Unknown rule or code 'C-F44'.`                       | No such code: take one from the `Did you mean` hint, or run `jccs explain --list` |
| `'functions' is a category, not a rule.`              | Give a rule of the category: `jccs rule --list --category functions`              |
| `'functions/number_of_lines' is not a rule ID in ...` | A 2.x rule ID: use the code or the qualified ID the message suggests              |
| `Rule 'C-L3' has no check 'comas'.`                   | Wrong check name: the hint lists the closest checks                               |
| `explain needs a code or --list.`                     | Add a code: `jccs explain C-F4`                                                   |
| `explain takes one code.`                             | Run one `jccs explain` per code                                                   |
| `No config file at '<path>'.`                         | `-c` names no configuration file: give a `jccs.ini` or its directory              |
| `warning: <message>; showing built-in values.`        | The configuration or a custom rule is invalid: fix it, the exit code stays `0`    |
| A custom rule is unknown                              | Custom rules are found inside their project only: run from it, or add `-r <dir>`  |
| `Flags '--explain', '--summary-only' cannot be ...`   | `check --explain` needs the diagnostics: drop one of the two flags                |

## See also

- [`jccs explain` reference](../reference/cli/explain.md): every flag of `jccs explain`
- [Rules](../reference/rules/README.md): every ruleset and its rules, with their rationale and examples
- [Rule file format](../reference/rule-file-format.md#rule): write `rationale` and `advice` for your own rules
- [Select rules](selecting-rules.md): turn a rule off for the project or for some files
- [Report formats](../reference/report-formats.md): the `explanation` field of JSON reports
