# 15: Explanations

Code:    sources/explain/, sources/subcommands/explain/, sources/outputs/ (`--explain` decoration)
Plans:   02-cli-specification.md, 03-rule-system.md, 05-configuration-system.md, 08-output-and-reporting.md
Checked: 2026-12-04
Status:  accepted
Version: 2.2.0
Prefix:  EXP-

How JCCS tells a user why a rule exists: the `jccs explain` subcommand and the `check --explain` decoration.

## 1. Purpose and scope

A diagnostic says what is wrong. A student who meets `C-F4` for the first time also needs to know why the rule
exists, how it is configured in the current project, what a correct version looks like and how to turn it off. This
plan decides:

- the `jccs explain <code>` subcommand: identifier resolution, explanation model, text and JSON outputs, `--list`;
- the `check --explain` decoration of every report format;
- the authoring rules of rule rationales and the test that enforces them before 2.2.0 ships.

Out of scope:

- new rule file keys: none. The `[rule]` section already accepts `rationale` and `docs_url`
  (`sources/rules/loader.py:RULE_KEYS`, read into `RuleDefinition.rationale` and `RuleDefinition.docs_url`); this
  plan reuses them. Plan 03 owns their definition;
- the display pipeline order: plan 08 owns it, this plan uses it (section 9);
- translations: English only in 2.2.0 (open question 1);
- explanations of configuration keys or flags (`jccs explain fail_on`): refused (section 3.4).

## 2. Command surface

```text
jccs explain [-c <path>] [-r <dir>] [--json] [--examples | --no-examples] <identifier>
jccs explain [-c <path>] [-r <dir>] [--json] --list
```

| Flag              | Value          | Default         | Effect                                                                   |
|-------------------|----------------|-----------------|--------------------------------------------------------------------------|
| `<identifier>`    | string         | -               | Epitech code, rule id, alias, check selector or internal `jccs/` code    |
| `--json`          | -              | off             | JSON on stdout (section 7)                                               |
| `--examples`      | -              | off             | Every example of the rule, untruncated                                   |
| `--no-examples`   | -              | off             | No `Example` section                                                     |
| `--list`          | -              | off             | Every known code with its title, one per line (section 8)                |
| `-c`, `--config`  | path           | discovery       | Configuration file whose values are shown as effective values            |
| `-r`, `--root`    | directory      | current dir     | Start directory of the project discovery                                 |
| `--no-color`      | -              | off             | Inherited: no styling                                                    |
| `-h`, `--help`    | -              | -               | Inherited: help                                                          |

- `explain` MUST NOT accept the other flags of the project selection set (`-e`, `--include`, `-R`, `--cache`,
  `--no-cache`, positional PATHs): they select files, and `explain` analyses none.
- The default example mode shows the first bad example then the first good example (section 6.6).
- Styling follows the text renderer rules: bold title, dim labels, severity colours; none when stdout is not a TTY,
  with `--no-color`, or when `NO_COLOR` is set.

## 3. Identifier resolution

### 3.1 Normalisation

The identifier is stripped of surrounding white space. An empty identifier is a usage error (E1). Then:

| Form                          | Recognised by                                    | Case handling                                  |
|-------------------------------|--------------------------------------------------|------------------------------------------------|
| Internal code                 | starts with `jccs/` (any case)                   | lowered before lookup                          |
| Check selector                | contains one `:`                                 | left part per its own form, check id lowered   |
| Epitech code                  | matches `^[A-Za-z]-[A-Za-z]+[0-9]+$`             | upper-cased before lookup (`c-f4` = `C-F4`)    |
| Rule id                       | contains one `/`                                 | lowered (rule ids are lowercase snake_case)    |
| Alias or custom `code`        | anything else                                    | exact first, then case-insensitive if unique   |

Rule ids, category names and check ids are lowercase by construction (`sources/rules/loader.py:IDENTIFIER_PATTERN`),
so lowering them never changes a valid identifier. Aliases and custom codes keep their spelling; a case-insensitive
match is used only when exactly one alias or code matches.

### 3.2 Resolution order

Resolution MUST stop at the first step that matches:

1. Internal code: lookup in `sources/explain/internal.py:INTERNAL_CODES` (section 10).
2. Check selector `<left>:<check>`: resolve `<left>` with steps 3 to 6, then find `<check>` among the checks of each
   matched rule. The explanation is the rule explanation with that check marked as selected (section 6.4).
3. Epitech code: every rule whose `epitech.ref` or `code` equals the upper-cased identifier.
4. Rule id: `RuleCatalog.rules[<id>]`.
5. Alias: the alias index of the catalog (`sources/rules/catalog.py:RuleCatalog.get` resolves aliases today).
6. Custom code: every rule whose `code` key equals the identifier (custom rules may set `code = MY-1`).

The catalog is loaded with the built-in rules and, when a project is found (section 5), its custom rules. A custom
rule may set `code = C-F4` without an Epitech reference: the catalog refuses two rules with the same selector, but
`code` is not a selector (`RuleDefinition.selectors` holds the id, the Epitech reference and the aliases), so
several rules MAY share one code.

### 3.3 Several matches

- Steps 3 and 6 MAY match several rules. All of them are explained, built-in rules first, then custom rules, each
  group sorted by rule id. Text output separates them with a line of 40 `-` characters; JSON lists them in
  `explanations[]` in the same order.
- Step 2 with a check id that exists in only some of the matched rules keeps only those rules.
- Steps never mix: when step 3 matches, an alias spelled the same in step 5 is not looked up. The catalog already
  forbids an alias equal to a rule id or an Epitech reference (`RuleCatalog.__init__`), so the only overlap left is
  a custom `code` equal to an alias, which step order settles: the alias (step 5) wins over the custom code (step 6).

### 3.4 Unknown identifiers and suggestions

No match is a usage error (exit 2):

```text
jccs: error: Unknown rule or code 'C-F44'.
hint: Did you mean 'C-F4', 'C-F1' or 'C-F2'?
```

- Candidates: every Epitech code and custom code, rule id, alias, check selector `<code>:<check>` and internal code.
- Matching: `difflib.get_close_matches(<normalised identifier>, <candidates>, n=3, cutoff=0.6)`, candidates compared
  in the same normalised form as the identifier (upper-case for code-like input, lower-case otherwise).
- The hint uses the existing format of `sources/errors/exceptions.py:_suggestion_hint`. No hint when nothing passes
  the cutoff; the hint is then `Run 'jccs explain --list' to see every code.`
- A category name (`functions`) is not an identifier. It is refused with a dedicated hint:
  `'functions' is a category; run 'jccs rule --list functions' or 'jccs explain --list'.`
- A check selector whose rule exists but whose check does not is refused with up to 3 check selectors of that rule as
  suggestions (same behaviour as `RuleCatalog.resolve`).

## 4. Explanation model

`sources/explain/model.py` holds frozen, slotted dataclasses. They are built by `sources/explain/build.py` and
rendered by `sources/explain/render.py`; nothing in the model depends on the output format.

| Class                | Field              | Type                              | Source                                                 |
|----------------------|--------------------|-----------------------------------|--------------------------------------------------------|
| `Explanation`        | `kind`             | `"rule"` or `"internal"`          | resolution step                                        |
|                      | `code`             | `str`                             | `RuleDefinition.code` or the internal code             |
|                      | `rule_id`          | `str \| None`                     | `RuleDefinition.id`                                    |
|                      | `title`            | `str`                             | `RuleDefinition.title`                                 |
|                      | `severity`         | `SeverityLevel`                   | rule severity, then project `[rule:<id>] severity`     |
|                      | `default_severity` | `SeverityLevel`                   | rule file                                              |
|                      | `detection`        | `Detection`                       | rule file                                              |
|                      | `status`           | `RuleStatus \| None`              | rule file                                              |
|                      | `builtin`          | `bool`                            | `RuleDefinition.builtin`                               |
|                      | `source`           | `str`                             | `RuleDefinition.source` (rule file path)               |
|                      | `enabled`          | `bool \| None`                    | active plan of the project; `None` outside a project   |
|                      | `rationale`        | `str`                             | `RuleDefinition.rationale`, else the summary           |
|                      | `rationale_origin` | `"rationale"` or `"summary"`      | which one was used                                     |
|                      | `summary`          | `str`                             | `RuleDefinition.summary`                               |
|                      | `doc`              | `str \| None`                     | section 4.2                                            |
|                      | `arguments`        | `tuple[ArgumentValue, ...]`       | section 5                                              |
|                      | `checks`           | `tuple[CheckExplanation, ...]`    | `RuleDefinition.checks`                                |
|                      | `examples`         | `tuple[ExampleExcerpt, ...]`      | `RuleDefinition.examples`, section 6.6                 |
|                      | `selected_check`   | `str \| None`                     | check id of a check selector                           |
| `ArgumentValue`      | `name`             | `str`                             | `[argument:<name>]`                                    |
|                      | `type`             | `str`                             | `ArgumentSpec` type name                               |
|                      | `default`          | `str`                             | `sources/configs/project.py:_default_text`             |
|                      | `value`            | `str`                             | effective value as written in an INI file              |
|                      | `origin`           | `"default"` or `"project"`        | where `value` comes from                               |
|                      | `description`      | `str`                             | `ArgumentSpec.description`                             |
| `CheckExplanation`   | `id`               | `str`                             | `CheckDefinition.id`                                   |
|                      | `description`      | `str`                             | `CheckDefinition.description`                          |
|                      | `severity`         | `SeverityLevel`                   | check, rule, then project `check.<id>.severity`        |
|                      | `detection`        | `Detection`                       | check or rule                                          |
|                      | `enabled`          | `bool \| None`                    | active plan; `None` outside a project                  |
|                      | `safe_fix`         | `bool`                            | `CheckDefinition.fix` is safe                          |
|                      | `arguments`        | `tuple[str, ...]`                 | argument names referenced as `@name` by its parameters |
| `ExampleExcerpt`     | `id`, `kind`       | `str`, `"good"` or `"bad"`        | `ExampleDefinition`                                    |
|                      | `description`      | `str`                             | `ExampleDefinition.description`                        |
|                      | `files`            | `tuple[ExampleFileExcerpt, ...]`  | `ExampleDefinition.files`                              |
| `ExampleFileExcerpt` | `path`             | `str`                             | `ExampleFile.path`                                     |
|                      | `lines`            | `tuple[tuple[int, str], ...]`     | numbered lines kept after truncation                   |
|                      | `marks`            | `tuple[ExpectedFinding, ...]`     | `ExampleDefinition.expect` entries of that file        |
|                      | `elided`           | `bool`                            | lines were cut (section 6.6)                           |

### 4.1 Rationale and summary

- The rationale is the existing `[rule] rationale` key of the rule file, read by the loader into
  `RuleDefinition.rationale` (multi-line text, plain sentences). No built-in rule sets it on 2026-12-04.
- An empty rationale falls back to the summary, and `rationale_origin` is `"summary"`. The text output then prints the
  summary once, under `Why`, and omits the `Rule` section, so the same sentence never appears twice.
- The lead of a rationale is its first sentence (text up to the first `. ` or the end). The lead feeds the one-line
  `why:` of `check --explain` (section 9.2) and the hover tooltips of `jccs ui` (plan 17).

### 4.2 Documentation link

`doc` is chosen in this order:

1. The existing `[rule] docs_url` key of the rule file (`RuleDefinition.docs_url`).
2. For a built-in rule: the generated reference page of its category at the tag of the running version,
   `https://github.com/Jarjarbin06/Jarbin-C-Coding-Style/blob/v<version>/docs/reference/rules/<page>.md#<anchor>`,
   where `<page>` and `<anchor>` come from the same function that `scripts/generate_docs.py` uses to write the page
   (moved to `sources/explain/links.py:reference_link` so that both share it).
3. `None` for a custom rule without a URL.

## 5. Effective values from the project

- The project is found with `sources/configs/project.py:find_project_root` from `-r` (default: current directory).
  `-c` names the configuration file, with the same resolution as `check --config`
  (`sources/configs/project.py:resolve_config_argument`).
- The project is used only when the root holds a `.JCCS` directory or `-c` is given. Otherwise every value is the
  built-in one, `enabled` is `None`, and the header line says `(built-in values)`.
- The configuration is read with `load_project_config` / `load_project_config_file`; the active plan is built with
  the same planner as `check` (`sources/engine/` plan building), without `--only` and without file discovery.
- `ArgumentValue.value` is the value of `[rule:<id>] <argument>` when the project sets it (`origin = "project"`),
  else the default. `[override:<glob>]` sections only enable or disable rules; when one names the rule, the `Turn
  off` section lists it (`disabled for tests/`).
- An invalid configuration MUST NOT fail `explain`: the error is printed once on stderr as a warning
  (`jccs: warning: <message>; showing built-in values.`), and the built-in values are shown, exit 0 (E9).
- Invalid custom rule files are handled the same way: warning, built-in rules only.
- Read-only: nothing is created or written. In particular `CheckOptions.create_project_directory` is never involved
  (no engine run), `ensure_project_directory` is never called, and the global directory `~/.JCCS-global/` is never
  read nor created.

## 6. Text output

### 6.1 Full example

`jccs explain c-f4` inside a project whose `.jccs.ini` sets `[rule:C-F4] max_lines = 25` and
`[override:tests/] disable = functions`. The rationale shown is the one this plan proposes for C-F4.

```text
C-F4  Number of lines  (functions/number_of_lines)
Severity: major   Detection: automatic   Status: stable, enabled in this project

Why
  A short function does one thing and can be read without scrolling. Long bodies hide several steps that
  deserve their own name, and they are harder to test and to review.

Rule
  The body of a function is as short as possible and does not exceed 20 lines.

Checks
  body_lines  major  automatic  max_lines = 25 (project; default 20)

Fix
  No safe fix. Move steps of the body into helper functions.

Example
  bad   long.c  (1 finding, lines 6 to 19 cut)
     1 > void count_up(void)
         ^ body_lines
     2   {
     3       my_put_nbr(1);
     4       my_put_nbr(2);
     5       my_put_nbr(3);
       ...
    20       my_put_nbr(19);
    21       my_put_nbr(20);
    22       my_put_nbr(21);
    23   }
  good  short.c
     1   int main(void)
     2   {
     3       printf("hello, world\n");
     4       return 0;
     5   }

Turn off
  For the whole project, in .JCCS/.jccs.ini:
    [rules]
    disable = C-F4
  For some files only:
    [override:<glob>]
    disable = C-F4
  Already disabled for: tests/ (by 'functions')

See https://github.com/Jarjarbin06/Jarbin-C-Coding-Style/blob/v2.2.0/docs/reference/rules/functions.md#c-f4-number-of-lines
```

### 6.2 Title and status lines

- Title: `<code>  <title>  (<rule id>)`. When `code` equals the rule id (rule without Epitech reference), the
  parenthesis is omitted.
- Status line: `Severity: <effective>` and, when it differs from the rule file, `(rule file: <default>)`;
  `Detection: automatic | heuristic | manual`; `Status: <status>` followed by `, enabled in this project`,
  `, disabled in this project`, or `(built-in values)` outside a project. A custom rule adds `Source: <path>`.
- Heuristic and manual detection add one line: `Heuristic: findings are review items unless strict_heuristics is
  true.` or `Manual: JCCS cannot check this rule; it is listed for review.`

### 6.3 Sections

| Section    | Content                                                                    | Omitted when                         |
|------------|----------------------------------------------------------------------------|--------------------------------------|
| `Why`      | rationale, wrapped at min(terminal width, 100) with a 2-space indent       | never                                |
| `Rule`     | summary, same wrapping                                                     | rationale fell back to the summary   |
| `Arguments`| one line per argument not referenced by any check: name, value, origin     | every argument is shown in `Checks`  |
| `Checks`   | one line per check (section 6.4)                                           | never (a rule has at least one)      |
| `Fix`      | safe fix available or not (section 6.5)                                    | never                                |
| `Example`  | section 6.6                                                                | `--no-examples`, or no example       |
| `Turn off` | config snippets (section 6.7)                                              | internal codes (section 10)          |
| `See`      | documentation link (one line, never wrapped)                               | `doc` is `None`                      |

### 6.4 Checks

One line per check: `<check id>  <severity>  <detection>  <argument> = <value> (<origin>; default <default>)`, the
argument part repeated, separated by `, `, for every `@argument` the check references. A check disabled in the
project ends with `  [disabled]`. With a check selector (`C-L3:binary_operator`), the selected check line starts with
`>` and the other checks are printed dim.

### 6.5 Fix

- `Safe fix: jccs check --fix rewrites <check ids>.` when at least one check has a safe fix; checks without one
  are listed after `No safe fix for:`.
- `No safe fix. <advice>` otherwise. `<advice>` is the second paragraph of the rationale when the rule file gives
  one, else nothing (authoring rule R7, section 11).

### 6.6 Examples

- Default mode: the first `bad` example, then the first `good` example, in rule file order. `--examples`: every
  example in rule file order. `--no-examples`: none.
- Each example file is printed as `<kind>  <path>  (<n> finding(s))` then numbered lines. Lines named by an `expect`
  entry of the example carry `>` after the number, and a caret line under the column with the check id.
- Truncation (default mode only): a file longer than 12 lines keeps the first 5 lines, every marked line with 2 lines
  of context, and the last 4 lines; each cut run of lines becomes one `...` line, and the header adds `lines a to b
  cut`. `--examples` never truncates.
- Example content is rule file text, never project source (section 12, INVARIANT).

### 6.7 Turn off

The snippets are fixed text with the rule code (the Epitech code when there is one, else the rule id). With a check
selector, the snippets disable that check only (`disable = C-L3:binary_operator`). Inside a project, the section
adds one line per `[rules] disable` or `[override:<glob>]` entry that already disables the rule, and one line per
`[rule:<id>] enabled = false`.

## 7. JSON output

`--json` prints one object, schema file `sources/outputs/json/explain.schema.json` (listed in plan 08):

```json
{
  "schema_version": 1,
  "jccs_version": "2.2.0",
  "query": "c-f4",
  "matched_by": "epitech_code",
  "project": {"root": "/home/user/project", "config": "/home/user/project/.JCCS/.jccs.ini", "valid": true},
  "explanations": [
    {
      "kind": "rule",
      "code": "C-F4",
      "rule_id": "functions/number_of_lines",
      "title": "Number of lines",
      "severity": "major",
      "default_severity": "major",
      "detection": "automatic",
      "status": "stable",
      "builtin": true,
      "source": "sources/rules/categories/functions/number_of_lines.ini",
      "enabled": true,
      "rationale": "A short function does one thing and can be read without scrolling. ...",
      "rationale_origin": "rationale",
      "summary": "The body of a function is as short as possible and does not exceed 20 lines.",
      "doc": "https://github.com/Jarjarbin06/Jarbin-C-Coding-Style/blob/v2.2.0/docs/reference/rules/functions.md#c-f4-number-of-lines",
      "selected_check": null,
      "arguments": [
        {"name": "max_lines", "type": "int", "default": "20", "value": "25", "origin": "project",
         "description": "Maximum number of lines of a function body (lines between its braces)."}
      ],
      "checks": [
        {"id": "body_lines", "description": "", "severity": "major", "detection": "automatic", "enabled": true,
         "safe_fix": false, "arguments": ["max_lines"]}
      ],
      "examples": [
        {"id": "bad_1", "kind": "bad", "description": "", "files": [
          {"path": "long.c", "elided": false, "lines": [[1, "void count_up(void)"], [2, "{"]],
           "marks": [{"line": 1, "column": 1, "check": "body_lines"}]}
        ]}
      ],
      "turn_off": {"project": "[rules]\ndisable = C-F4\n", "per_file": "[override:<glob>]\ndisable = C-F4\n",
                   "disabled_by": ["[override:tests/] disable = functions"]}
    }
  ]
}
```

- `matched_by`: `internal`, `check_selector`, `epitech_code`, `rule_id`, `alias`, `custom_code`.
- `project` is `null` outside a project; `valid` is `false` when the configuration was invalid (section 5).
- JSON never truncates examples (`elided` is always `false`); `--no-examples` gives `"examples": []`.
- Internal codes have `kind = "internal"`, `rule_id`, `status`, `enabled`, `default_severity`, `source` set to
  `null`, empty `arguments`, `checks`, `examples`, and `turn_off` set to `null`.

## 8. List mode

`jccs explain --list` prints every code, one per line, `<code><TAB><title>`, for scripts and shell completion:

- Built-in rules first, by Epitech code in natural order (`C-G9` before `C-G10`), then built-in rules without an
  Epitech code by rule id, then custom rules of the project by code, then internal codes.
- Rules that share a code give one line per rule, with the rule id in a third column (`<code><TAB><title><TAB><id>`);
  other lines have two columns.
- `--json` prints `{"schema_version": 1, "codes": [{"code", "title", "rule_id", "kind", "builtin"}]}`.
- The completion scripts MAY call `jccs explain --list` for the positional of `explain`; the 2.2.0 scripts embed the
  built-in codes at generation time, like `rule` (`sources/cli/completion.py:builtin_rule_details`), and add the
  internal codes.

## 9. `check --explain`

### 9.1 Pipeline position

The display pipeline of plan 08 is normative: outcome -> `--min-severity` -> `--since-last` -> `--group-by` -> `--top`
-> `--explain` decoration -> render. The decoration therefore applies only to diagnostics that are shown, and it
never changes the exit code, the summary counts or the order of diagnostics.

- The flag sets `explain = true` for the run; the `[jccs] explain` key (project or global config) sets the default.
- `sources/explain/build.py:short_explanations(catalog, codes)` builds, once per run, a mapping
  `rule code -> ShortExplanation(lead, rationale, doc)` for the codes of the shown diagnostics. The report view
  (`sources/outputs/report.py`) carries it; renderers read it, they never load rule files themselves.
- Internal codes take their text from `INTERNAL_CODES` (section 10).

### 9.2 Per format

| Format          | With `--explain`                                                                          | Without        |
|-----------------|-------------------------------------------------------------------------------------------|----------------|
| text (stdout)   | two dim lines under each shown diagnostic: `why: <lead>`, `see: jccs explain <code>`      | unchanged      |
| text `--report` | same lines, no styling                                                                    | unchanged      |
| `json`          | `diagnostics[].explanation = {"rationale": <full text>, "doc": <url or null>}`            | key absent     |
| `sarif`         | adds `rule.help.markdown`: rationale, blank line, `` See `jccs explain <code>` ``, link   | `help.text` = rationale, `helpUri` (2.1.0) |
| `html`          | expanded row gains the `see:` command and the link                                        | rule description shows `Why` (2.1.0) |
| `junit`         | ignored silently (no field for it)                                                        | -              |
| `github`        | ignored silently (annotation length budget)                                               | -              |

Text example (`--explain`, default `--group-by file` layout):

```text
src/add.c:3:14: minor [C-L3:semicolon] no space before a semicolon (and one space after it in a for)
    why: Uniform spacing makes the structure of an expression visible at a glance.
    see: jccs explain C-L3:semicolon
src/add.c:12:1: major [C-F4] the body of 'add' is 27 lines long (max 20)
    why: A short function does one thing and can be read without scrolling.
    see: jccs explain C-F4
```

- The `see:` line uses the code as printed in the diagnostic, so a check-level diagnostic points to its check
  selector.
- The indent is 4 spaces; the `why:` line is not wrapped (the lead is at most 100 characters, rule R2).
- With `--group-by rule`, the lines are printed once under each rule header instead of under each diagnostic,
  because every line of the block would repeat them.
- `--explain` also applies to `jccs watch` (plan 14 §4.2), with the same text lines.
- SARIF and html already show the rationale whenever a rule has one (`sources/outputs/sarif/renderer.py` writes
  `help.text` and `helpUri`; `sources/outputs/html/renderer.py` adds a `Why` entry). They gain content as soon as the
  built-in rationales are written, with or without `--explain`. The 2.2.0 work of `--explain` is the text and JSON
  decoration; SARIF and html only gain the small additions of the table, and their output without `--explain`
  stays as in 2.1.0.

## 10. Internal codes

`sources/explain/internal.py:INTERNAL_CODES` maps each internal code of `sources/diagnostics/model.py` to a title, a
rationale and an advice line. A JarTest asserts that the table covers every `*_CODE` constant of that module.

| Code                 | Title                 | Rationale (lead)                                                        | Advice                                   |
|----------------------|-----------------------|-------------------------------------------------------------------------|------------------------------------------|
| `jccs/syntax-error`  | Syntax error          | JCCS could not parse part of the file, so rules that need it are skipped | Fix the syntax; compile the file         |
| `jccs/encoding`      | Encoding              | The file is not valid UTF-8, so its lines cannot be measured reliably   | Convert the file to UTF-8                |
| `jccs/file-skipped`  | File skipped          | The file is larger than `max_file_size` and was listed but not loaded   | Raise `max_file_size` or exclude it      |
| `jccs/fix-rejected`  | Fix rejected          | A safe fix failed its verification and was not written                  | Fix the line by hand; report the case    |
| `jccs/internal-error`| Internal error        | A rule crashed on this file; its findings for the file are missing      | Report it with `jccs info --build`       |

Internal explanations print the title line, the status line with `Detection: internal`, `Why`, `Fix` (the advice)
and `See` (the troubleshooting page `docs/troubleshooting.md` at the version tag). They have no `Checks`, `Example`
or `Turn off` section.

## 11. Rationale authoring rules

Every built-in rule MUST have a rationale before 2.2.0 ships. The rules below apply to built-in rules and are
recommended for custom rules.

| ID  | Rule                                                                                                  |
|-----|-------------------------------------------------------------------------------------------------------|
| R1  | 1 to 4 sentences, at most 600 characters, plain text: no Markdown, no code block, no URL               |
| R2  | The first sentence (the lead) is at most 100 characters and stands alone                              |
| R3  | Explains why (readability, review, error risk, portability, consistency), never restates the summary   |
| R4  | Present tense, neutral tone, no "you", no "simply", no "just", no exclamation mark                     |
| R5  | No quotation of the Epitech coding style document; the reason is written in JCCS's own words          |
| R6  | No numeric limit that an argument can change (write "the limit", not "20 lines")                      |
| R7  | An optional second paragraph (after a blank line) gives the manual fix advice used by `Fix`           |

R6 keeps the rationale true when a project changes an argument (`max_lines = 25`).

The JarTest group `RULES` gains `tests/JT/RULES/JT_RULES_JCCS_Rationales.py`:

| Test                                        | Asserts                                                       |
|---------------------------------------------|---------------------------------------------------------------|
| `JT_every_builtin_rule_has_a_rationale`     | `RuleDefinition.rationale` is not empty for each built-in rule |
| `JT_rationale_lead_fits_one_line`           | R2: lead length <= 100                                        |
| `JT_rationale_length_is_bounded`            | R1: <= 600 characters, 1 to 4 sentences per paragraph         |
| `JT_rationale_is_not_the_summary`           | R3: rationale differs from summary after normalising spaces   |
| `JT_rationale_has_no_markup`                | R1: no backtick, emphasis marker, `http`, leading `-` or `#`             |
| `JT_rationale_has_no_tone_words`            | R4: none of "you", "simply", "just", "!" as words             |
| `JT_rationale_has_no_digit_limit`           | R6: no digit sequence equal to a default argument value       |
| `JT_internal_codes_are_explained`           | `INTERNAL_CODES` covers every `*_CODE` of diagnostics/model.py |

TODO: write the rationale of the 42 built-in rules (none has one on 2026-12-04), grouped by rule file:

```text
advanced:                        C-A1 C-A2 C-A3 C-A4
control_structures:              C-C1 C-C2 C-C3
extensions:                      extensions/language_extensions
files_organization:              C-O1 C-O2 C-O3 C-O4
functions:                       C-F1 C-F2 C-F3 C-F4 C-F5 C-F6 C-F7 C-F8
global_scope:                    C-G1 C-G2 C-G3 C-G4 C-G5 C-G6 C-G7 C-G8 C-G9 C-G10
header_files:                    C-H1 C-H2 C-H3
layout_inside_a_function_scope:  C-L1 C-L2 C-L3 C-L4 C-L5 C-L6
variables_and_types:             C-V1 C-V2 C-V3
```

The rationales are reviewed as a batch in one change, with `jccs explain <code>` output checked for each.

## 12. Module layout

| Path                                       | Holds                                                                  |
|--------------------------------------------|------------------------------------------------------------------------|
| `sources/explain/__init__.py`              | package marker                                                         |
| `sources/explain/model.py`                 | dataclasses of section 4, `ShortExplanation`                           |
| `sources/explain/resolve.py`               | `resolve_identifier`, `Resolution(matched_by, rules, check, internal)` |
| `sources/explain/build.py`                 | `build_explanations`, `short_explanations`, example truncation         |
| `sources/explain/internal.py`              | `INTERNAL_CODES`                                                       |
| `sources/explain/links.py`                 | `reference_link` (shared with `scripts/generate_docs.py`)              |
| `sources/explain/render.py`                | `render_text`, `render_json`, `render_list`                            |
| `sources/subcommands/explain/command.py`   | flag specification                                                     |
| `sources/subcommands/explain/handler.py`   | `run_explain`: project discovery, warnings, exit codes                 |
| `sources/outputs/json/explain.schema.json` | JSON schema of section 7 and 8                                         |

Dependency rule: `sources/explain/` MAY import `rules`, `configs`, `diagnostics` and `enums`; it MUST NOT import
`engine.api`, `outputs` or `subcommands`. `outputs` imports `explain.model` only.

## 13. Flag interactions

| ID  | Rule                                                                              | Result                                  |
|-----|-----------------------------------------------------------------------------------|-----------------------------------------|
| E1  | no identifier and no `--list`                                                     | exit 2 ("explain needs a code or --list") |
| E2  | more than one identifier                                                          | exit 2                                  |
| E3  | `--list` with an identifier                                                       | exit 2                                  |
| E4  | `--list` with `--examples` or `--no-examples`                                     | exit 2                                  |
| E5  | `--examples` with `--no-examples`                                                 | exit 2                                  |
| E6  | `--json` with `--list`                                                            | allowed: list JSON (section 8)          |
| E7  | `-c` with `-r`                                                                    | allowed: same meaning as in `check`     |
| E8  | `-c` names no file and no directory holding a configuration                       | exit 2                                  |
| E9  | discovered or `-c` configuration invalid, or invalid custom rules                 | warning, built-in values, exit 0        |
| E10 | unknown identifier, category name, unknown check of a known rule                  | exit 2 with suggestions (section 3.4)   |
| E11 | `--examples` or `--no-examples` with an internal code                             | allowed, no effect                      |
| E12 | stdout not a TTY, `--no-color` or `NO_COLOR`                                      | no styling, same text                   |

`check --explain` interactions are K21 and K28 of plan 02 (section 4.5): refused with `--summary-only`,
`--super-silent`, `--extreme-silent` (exit 2); allowed with `--fix --diff`. The `[jccs] explain = true` key never
errors: it has no effect where nothing is shown.

## 14. Exit codes

| Code  | When                                                        |
|-------|-------------------------------------------------------------|
| `0`   | explanation or list printed (also with a config warning)    |
| `1`   | internal error                                              |
| `2`   | usage error, unknown identifier                             |
| `130` | interrupted                                                 |

`explain` never exits with 3, 4 or 84.

## 15. Decisions

| ID       | Topic                  | Decision                                                                                      | Status   |
|----------|------------------------|-----------------------------------------------------------------------------------------------|----------|
| `EXP-01` | Resolution order       | Internal, check selector, Epitech code, rule id, alias, custom code; first step that matches  | accepted |
| `EXP-02` | Case                   | Epitech codes, rule ids, check ids and internal codes case-insensitive; aliases exact first   | accepted |
| `EXP-03` | Suggestions            | `difflib`, 3 suggestions, cutoff 0.6, existing hint format                                    | accepted |
| `EXP-04` | Shared codes           | Every matching rule shown, built-in first, separated                                          | accepted |
| `EXP-05` | Read-only              | No `.JCCS`, no global directory, no engine run                                                | accepted |
| `EXP-06` | Invalid config         | Warning and built-in values, never exit 3                                                     | accepted |
| `EXP-07` | Rationale fallback     | Summary under `Why`, `Rule` section omitted                                                   | accepted |
| `EXP-08` | Documentation link     | Rule URL, else versioned reference page, else none                                            | accepted |
| `EXP-09` | Example truncation     | 12-line budget with marked lines kept; `--examples` untruncated; JSON never truncated         | accepted |
| `EXP-10` | Internal codes         | Table in code, covered by a JarTest                                                           | accepted |
| `EXP-11` | `--explain` text       | `why:` lead and `see:` lines per diagnostic; once per block with `--group-by rule`            | accepted |
| `EXP-12` | `--explain` SARIF/html | Additions only with the flag; SARIF without the flag byte-identical to 2.1.0                  | accepted |
| `EXP-13` | Rationale rules        | R1 to R7, enforced by `JT_RULES_JCCS_Rationales`; all built-in rules before 2.2.0             | accepted |
| `EXP-14` | Language               | English only in 2.2.0                                                                          | accepted |
| `EXP-15` | Rule file keys         | Reuse the existing `[rule] rationale` and `[rule] docs_url`; no new key, no `[docs]` section   | accepted |

## 16. Invariants and limits

INVARIANT: `explain` never writes a file nor creates a directory (`JT_APPLICATION_JCCS_Explain`, temp project).
INVARIANT: `--explain` never changes the exit code, the counts or the order of diagnostics (display pipeline, plan 08).
INVARIANT: every built-in rule has a rationale that passes R1 to R7 (`JT_RULES_JCCS_Rationales`).
INVARIANT: explanations contain rule file text only, never project source text (`explain.build` reads no project file
           except the configuration).
INVARIANT: every internal code has an entry in `INTERNAL_CODES` (`JT_internal_codes_are_explained`).
LIMIT:     effective values ignore `check --override` flags, which exist only for one `check` run.
LIMIT:     `explain` cannot show per-file argument values: `[override:<glob>]` only enables or disables rules.
LIMIT:     the versioned documentation link of a git checkout points to the tag of its version, which may not exist
           for an unreleased commit.
TODO:      write the 42 built-in rationales (section 11).

## 17. Open questions

1. Translations: a `--lang fr` flag (or `[ui] lang`) with rationales in `rationale.fr` keys, given that most users
   are French-speaking students. Out of 2.2.0.
2. Should `check --explain` print the `why:` line only once per rule in the default layout, to reduce noise on
   reports with many findings of the same rule?
3. Should `explain` accept a diagnostic location (`jccs explain src/add.c:12`) and explain the findings of that
   line, which needs an analysis run and breaks the read-only property?
4. Should custom rules be required to have a rationale (`jccs rule validate` warning) once the built-in set is done?
