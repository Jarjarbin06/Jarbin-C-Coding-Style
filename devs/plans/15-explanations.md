# 15: Explanations

Code:    sources/explain/, sources/subcommands/explain/, sources/outputs/ (`--explain` decoration)
Plans:   02-cli-specification.md, 03-rule-system.md, 05-configuration-system.md, 08-output-and-reporting.md,
         18-addon-system.md, 21-extension-registries.md
Checked: 2026-12-17
Status:  partial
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

- rule file keys other than `[rule] advice`: the `[rule]` section already accepts `rationale` and `docs_url`
  (`sources/rules/loader.py:RULE_KEYS`, read into `RuleDefinition.rationale` and `RuleDefinition.docs_url`); this
  plan reuses them and adds `advice` with rule schema 3 (EXP-16). Plan 03 owns their definition;
- the display pipeline order: plan 08 owns it, this plan uses it (section 9);
- translations: English only in 2.2.0 (open question 1);
- explanations of configuration keys or flags (`jccs explain fail_on`): refused (section 3.4).

## 2. Command surface

```text
jccs explain [-c <path>] [-r <dir>] [--json] [--examples | --no-examples] <identifier>
jccs explain [-c <path>] [-r <dir>] [--json] --list
```

| Flag             | Value            | Default      | Effect                                                                        |
|------------------|------------------|--------------|-------------------------------------------------------------------------------|
| `<identifier>`   | string           | -            | Epitech code, rule id, alias, check selector or internal `jccs/` code         |
| `--json`         | -                | off          | JSON on stdout (section 7)                                                    |
| `--examples`     | -                | off          | Every example of the rule, untruncated                                        |
| `--no-examples`  | -                | off          | No `Example` section                                                          |
| `--list`         | -                | off          | Every known code with its title, one per line (section 8)                     |
| `-c`, `--config` | path             | discovery    | Configuration file whose values are shown as effective values                 |
| `-r`, `--root`   | directory        | current dir  | Start directory of the project discovery                                      |
| `--ruleset`      | `[language=]set` | `[rulesets]` | Ruleset of a language for effective values and `--list`, repeatable (plan 22) |
| `--no-addons`    | -                | off          | Inherited: load no addon                                                      |
| `--no-color`     | -                | off          | Inherited: no styling                                                         |
| `-h`, `--help`   | -                | -            | Inherited: help                                                               |

- `explain` MUST NOT accept the other flags of the project selection set (`-e`, `--include`, `-R`, `--cache`,
  `--no-cache`, positional PATHs): they select files, and `explain` analyses none.
- The default example mode shows the first bad example then the first good example (section 6.6).
- Styling follows the text renderer rules: bold title, dim labels, severity colours; none when stdout is not a TTY,
  with `--no-color`, or when `NO_COLOR` is set.

## 3. Identifier resolution

### 3.1 Normalisation

The identifier is stripped of surrounding white space. An empty identifier is a usage error (E1). Then:

| Form                   | Recognised by                        | Case handling                                |
|------------------------|--------------------------------------|----------------------------------------------|
| Internal code          | starts with `jccs/` (any case)       | lowered before lookup                        |
| Check selector         | contains one `:`                     | left part per its own form, check id lowered |
| Epitech code           | matches `^[A-Za-z]-[A-Za-z]+[0-9]+$` | upper-cased before lookup (`c-f4` = `C-F4`)  |
| Rule id                | contains one `/`                     | lowered (rule ids are lowercase snake_case)  |
| Alias or custom `code` | anything else                        | exact first, then case-insensitive if unique |

Rule ids, category names and check ids are lowercase by construction (`sources/constants.py:IDENTIFIER_PATTERN`),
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
hint: Did you mean 'C-F4' or 'C-O4' or 'C-L4'?
```

- Candidates: every Epitech code and custom code, rule id, alias, check selector `<code>:<check>` and internal code.
- Matching: `difflib.get_close_matches(<normalised identifier>, <candidates>, n=3, cutoff=0.6)`, candidates compared
  in the same normalised form as the identifier (upper-case for code-like input, lower-case otherwise).
- The hint uses the existing format of `sources/errors/base.py:suggestion_hint`. No hint when nothing passes
  the cutoff; the hint is then `Run 'jccs explain --list' to see every code.`
- A category name (`functions`) is not an identifier. It is refused as `'functions' is a category, not a rule.` with
  the hint `Run 'jccs rule --list --category functions' or 'jccs explain --list'.`
- A check selector whose rule exists but whose check does not is refused with up to 3 check selectors of that rule as
  suggestions (same behaviour as `RuleCatalog.resolve`).

### 3.5 Addon rules and addon error codes (3.0.0)

Plan 18 §11.3 and plan 21 §8. `explain` loads the addons the project enables; `explain <package>:<...>` also loads
that installed addon when the project does not enable it (plan 18 §5.2), manifest and rule files only.

- Package prefix (EXP-19): a `:` whose left part is `jccs` or the name of an installed addon is a package prefix, not
  a check selector. `python:pep8/blank_lines/top_level` is a qualified rule ID (package, ruleset, category, name,
  plan 22) and `python:pep8/blank_lines/top_level:before` a check selector of an addon rule. Addon names never
  collide with a rule id, a category or a code, since they contain no `/` and are reserved against vanilla names
  (ADD-03). Any other `<left>:<check>` keeps the meaning of section 3.1.
- Addon error codes (EXP-20): `<addon>:<id>` that names an error class registered by `Addon.errors`
  (`python:E0001`, plan 18 §9.1) is explained from the class docstring (title and `Why`) and its `advice` attribute
  (`Fix`), with `Detection: internal` and `See` from the `issues` URL of the manifest, else its homepage
  (`sources/explain/addon_errors.py:explain_addon_error`). It is looked up when no rule matches the identifier, for
  an installed addon whether the project enables it or not, and never with `--no-addons`; the registries forbid an
  error code equal to a rule code of the same addon (REG-01).
- Rule codes stay bare and unique among loaded rules (plan 21 §5.4), so `explain PYPEP8-E302` works without a
  prefix and `python:PYPEP8-E302` is an unknown identifier.
- Several matches list built-in rules first, then the other rules (addon and custom) by rule ID
  (`sources/explain/resolve.py:ordered`, section 3.3).
- Suggestions take candidates from every loaded package: codes, qualified rule IDs, aliases and check selectors
  (`sources/explain/resolve.py:explain_candidates`).
- `--list` groups lines by language and ruleset, each group under a `<language>: <ruleset>, <title>` line, then the
  internal codes (plan 22); `--list --json` gains `language`, `ruleset`, `ruleset_title` and `selected` per code,
  and keeps `builtin`, which is `false` for addon rules.

## 4. Explanation model

`sources/explain/model.py` holds frozen, slotted dataclasses. They are built by `sources/explain/build.py` and
rendered by `sources/explain/render.py`; nothing in the model depends on the output format.

| Class                | Field              | Type                                 | Source                                                 |
|----------------------|--------------------|--------------------------------------|--------------------------------------------------------|
| `Explanation`        | `kind`             | `"rule"` or `"internal"`             | resolution step                                        |
|                      | `code`             | `str`                                | `RuleDefinition.code` or the internal code             |
|                      | `rule_id`          | `str \| None`                        | `RuleDefinition.id`                                    |
|                      | `title`            | `str`                                | `RuleDefinition.title`                                 |
|                      | `severity`         | `SeverityLevel`                      | rule severity, then project `[rule:<id>] severity`     |
|                      | `default_severity` | `SeverityLevel`                      | rule file                                              |
|                      | `detection`        | `Detection`                          | rule file                                              |
|                      | `status`           | `RuleStatus \| None`                 | rule file                                              |
|                      | `builtin`          | `bool`                               | `RuleDefinition.builtin`                               |
|                      | `source`           | `str`                                | `RuleDefinition.source` (rule file path)               |
|                      | `enabled`          | `bool \| None`                       | active plan of the project; `None` outside a project   |
|                      | `rationale`        | `str`                                | `RuleDefinition.rationale`, else the summary           |
|                      | `rationale_origin` | `"rationale"`, `"summary"`, `"none"` | which one was used (`none`: `NO_RATIONALE` text)       |
|                      | `summary`          | `str`                                | `RuleDefinition.summary`                               |
|                      | `advice`           | `str`                                | `RuleDefinition.advice` (section 6.5)                  |
|                      | `doc`              | `str \| None`                        | section 4.2                                            |
|                      | `arguments`        | `tuple[ArgumentValue, ...]`          | section 5                                              |
|                      | `checks`           | `tuple[CheckExplanation, ...]`       | `RuleDefinition.checks`                                |
|                      | `examples`         | `tuple[ExampleExcerpt, ...]`         | `RuleDefinition.examples`, section 6.6                 |
|                      | `selected_check`   | `str \| None`                        | check id of a check selector                           |
|                      | `turn_off`         | `TurnOff \| None`                    | section 6.7; `None` for an internal code               |
|                      | `suppressibility`  | `Suppressibility \| None`            | `sources/rules/suppressible.py`, plan 25 §9.3 (3.5.0)  |
| `ArgumentValue`      | `name`             | `str`                                | `[argument:<name>]`                                    |
|                      | `type`             | `str`                                | `ArgumentSpec` type name                               |
|                      | `default`          | `str`                                | `sources/configs/project.py:default_text`              |
|                      | `value`            | `str`                                | effective value as written in an INI file              |
|                      | `origin`           | `"default"` or `"project"`           | where `value` comes from                               |
|                      | `description`      | `str`                                | `ArgumentSpec.description`                             |
| `CheckExplanation`   | `id`               | `str`                                | `CheckDefinition.id`                                   |
|                      | `description`      | `str`                                | `CheckDefinition.description`                          |
|                      | `severity`         | `SeverityLevel`                      | check, rule, then project `check.<id>.severity`        |
|                      | `detection`        | `Detection`                          | check or rule                                          |
|                      | `enabled`          | `bool \| None`                       | active plan; `None` outside a project                  |
|                      | `safe_fix`         | `bool`                               | `CheckDefinition.fix` is safe                          |
|                      | `arguments`        | `tuple[str, ...]`                    | argument names referenced as `@name` by its parameters |
| `ExampleExcerpt`     | `id`, `kind`       | `str`, `"good"` or `"bad"`           | `ExampleDefinition`                                    |
|                      | `description`      | `str`                                | `ExampleDefinition.description`                        |
|                      | `files`            | `tuple[ExampleFileExcerpt, ...]`     | `ExampleDefinition.files`                              |
| `ExampleFileExcerpt` | `path`             | `str`                                | `ExampleFile.path`                                     |
|                      | `lines`            | `tuple[tuple[int, str], ...]`        | numbered lines kept after truncation                   |
|                      | `marks`            | `tuple[ExpectedFinding, ...]`        | `ExampleDefinition.expect` entries of that file        |
|                      | `elided`           | `bool`                               | lines were cut (section 6.6)                           |

### 4.1 Rationale and summary

- The rationale is the existing `[rule] rationale` key of the rule file, read by the loader into
  `RuleDefinition.rationale` (multi-line text, plain sentences). Every built-in rule sets it since 2026-12-07.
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
3. 3.0.0, for an addon rule: the `docs_url` template of the addon manifest, with `{category}`, `{name}`, `{code}`
   and `{id}` filled in (plan 18 §4.1, EXP-21); a template with an unknown placeholder is refused when the manifest
   is validated.
4. `None` for a custom rule without a URL, and for an addon rule when the manifest has no template.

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

`jccs explain c-f4` inside a project whose `.JCCS/jccs.ini` sets `[rule:C-F4] max_lines = 25` and
`[override:tests/] disable = functions`. The rationale shown is the one this plan proposes for C-F4.

```text
C-F4  Number of lines  (jccs:epitech/functions/number_of_lines)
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
  For the whole project, in .JCCS/jccs.ini:
    [rules]
    disable = C-F4
  For some files only:
    [override:<glob>]
    disable = C-F4
  Already disabled by: [override:tests/] disable = functions

Suppressible: yes
  // jccs: ignore[C-F4] -- <reason>

See https://github.com/Jarjarbin06/Jarbin-C-Coding-Style/blob/v3.6.0/docs/reference/rules/epitech/functions.md#c-f4-number-of-lines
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

| Section        | Content                                                                | Omitted when                        |
|----------------|------------------------------------------------------------------------|-------------------------------------|
| `Why`          | rationale, wrapped at min(terminal width, 100) with a 2-space indent   | never                               |
| `Rule`         | summary, same wrapping                                                 | rationale fell back to the summary  |
| `Arguments`    | one line per argument not referenced by any check: name, value, origin | every argument is shown in `Checks` |
| `Checks`       | one line per check (section 6.4)                                       | never (a rule has at least one)     |
| `Fix`          | safe fix available or not (section 6.5)                                | never                               |
| `Example`      | section 6.6                                                            | `--no-examples`, or no example      |
| `Turn off`     | config snippets (section 6.7)                                          | internal codes (section 10)         |
| `Suppressible` | `yes` and the inline directive, or `no (<source>)` (plan 25 §9.3)      | internal codes (section 10)         |
| `See`          | documentation link (one line, never wrapped)                           | `doc` is `None`                     |

### 6.4 Checks

One line per check: `<check id>  <severity>  <detection>  <argument> = <value> (<origin>; default <default>)`, the
argument part repeated, separated by `, `, for every `@argument` the check references. A check disabled in the
project ends with `  [disabled]`. With a check selector (`C-L3:binary_operator`), the selected check line starts with
`>` and the other checks are printed dim.

### 6.5 Fix

- `Safe fix: jccs check --fix rewrites <check ids>.` when at least one check has a safe fix; checks without one
  are listed after `No safe fix for:`.
- `No safe fix.` otherwise.
- The advice follows on the same paragraph: the `[rule] advice` key of the rule file (rule schema 3, EXP-16), else
  nothing. Internal codes print their advice alone.

### 6.6 Examples

- Default mode: the first `bad` example, then the first `good` example, in rule file order. `--examples`: every
  example in rule file order. `--no-examples`: none.
- Each example file is printed as `<kind>  <path>  (<n> finding(s))` then numbered lines. Lines named by an `expect`
  entry of the example carry `>` after the number, and a caret line under the column with the check id.
- Truncation (default mode only): a file longer than 12 lines keeps the first 5 lines, every marked line with 2 lines
  of context, and the last 4 lines; each cut run of lines becomes one `...` line, and the header adds `lines a to b
  cut` (`line a cut` for one line, comma-separated for several runs). `--examples` never truncates; the section is
  then titled `Examples`.
- Example content is rule file text, never project source (section 12, INVARIANT).

### 6.7 Turn off

The snippets are fixed text with the rule code (the Epitech code when there is one, else the rule id). With a check
selector, the snippets disable that check only (`disable = C-L3:binary_operator`). Inside a project, the section
adds one `Already disabled by: <entry>` line per `[rules] disable` or `[override:<glob>]` entry that already
disables the rule (or the selected check), one per `[rule:<id>] enabled = false`, and with a check selector one per
`[rule:<id>] check.<check>.enabled = false`.

## 7. JSON output

`--json` prints one object, schema file `sources/outputs/json/explain.schema.json` (listed in plan 08):

```json
{
  "schema_version": 3,
  "jccs_version": "3.6.0",
  "query": "c-f4",
  "matched_by": "epitech_code",
  "project": {"root": "/home/user/project", "config": "/home/user/project/.JCCS/jccs.ini", "valid": true},
  "explanations": [
    {
      "kind": "rule",
      "code": "C-F4",
      "rule_id": "jccs:epitech/functions/number_of_lines",
      "title": "Number of lines",
      "severity": "major",
      "default_severity": "major",
      "detection": "automatic",
      "status": "stable",
      "builtin": true,
      "source": "sources/rules/sets/epitech/functions/number_of_lines.ini",
      "enabled": true,
      "rationale": "A short function does one thing and can be read without scrolling. ...",
      "rationale_origin": "rationale",
      "summary": "The body of a function is as short as possible and does not exceed 20 lines.",
      "advice": "Move steps of the body into helper functions.",
      "doc": "https://github.com/Jarjarbin06/Jarbin-C-Coding-Style/blob/v3.6.0/docs/reference/rules/epitech/functions.md#c-f4-number-of-lines",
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
      "suppressible": {"suppressible": true, "source": "rule", "directive": "// jccs: ignore[C-F4] -- <reason>"},
      "turn_off": {"project": "[rules]\ndisable = C-F4\n", "per_file": "[override:<glob>]\ndisable = C-F4\n",
                   "disabled_by": ["[override:tests/] disable = functions"]}
    }
  ]
}
```

- `schema_version` is `sources/constants.py:EXPLAIN_SCHEMA_VERSION`: 1 in 2.2.0, 2 since 3.0.0 (qualified rule IDs,
  rulesets and addons), 3 since 3.5.0 (`suppressible`, plan 25).
- `matched_by`: `internal`, `check_selector`, `epitech_code`, `rule_code`, `rule_id`, `alias`, `custom_code`,
  `addon_error` (`sources/enums.py:MatchKind`).
- `project` is `null` outside a project; `valid` is `false` when the configuration was invalid (section 5).
- JSON never truncates examples (`elided` is always `false`); `--no-examples` gives `"examples": []`.
- Internal codes have `kind = "internal"`, `detection = "internal"`, `rule_id`, `severity`, `status`, `enabled`,
  `default_severity`, `source` set to `null`, empty `arguments`, `checks`, `examples`, and `turn_off` set to `null`.
- The schema file `sources/outputs/json/explain.schema.json` is not written; `explain --json` output is not validated
  against a schema (TODO in section 16).

## 8. List mode

`jccs explain --list` prints every code, one per line, `<code><TAB><title>`, for scripts and shell completion:

- Built-in rules first, by Epitech code in natural order (`C-G9` before `C-G10`), then built-in rules without an
  Epitech code by rule id, then custom rules of the project by code, then internal codes. Since 3.0.0 the rules are
  grouped by language and ruleset, each group under a `<language>: <ruleset>, <title>` line, and the internal codes
  under `Internal codes` (section 3.5, plan 22).
- Rules that share a code give one line per rule, with the rule id in a third column (`<code><TAB><title><TAB><id>`);
  other lines have two columns.
- `--json` prints `{"schema_version": 3, "codes": [{"code", "title", "rule_id", "kind", "builtin", "language",
  "ruleset", "ruleset_title", "selected"}]}` (schema 1 in 2.2.0, without the last four keys).
- The completion scripts MAY call `jccs explain --list` for the positional of `explain`; the 2.2.0 scripts embed the
  built-in codes at generation time, like `rule` (`sources/cli/completion.py:builtin_rule_details`), and add the
  internal codes.

## 9. `check --explain`

### 9.1 Pipeline position

The display pipeline of plan 08 is normative: outcome -> `--min-severity` -> `--since-last` -> `--group-by` -> `--top`
-> `--explain` decoration -> render. The decoration therefore applies only to diagnostics that are shown, and it
never changes the exit code, the summary counts or the order of diagnostics.

- The flag sets `explain = true` for the run; the `[jccs] explain` key sets the default. Built: the key is read from
  the project config only (`ProjectConfig.explain`); the global config has no `explain` key yet (plan 05, CFG-15).
- `sources/explain/build.py:short_explanations(catalog, rule_ids)` builds, once per run, a mapping
  `rule id -> ShortExplanation(lead, rationale, advice, doc)` for the rules of the shown diagnostics and of the active
  plan (internal codes are their own rule id); the plan rules let every SARIF rule descriptor carry its help, with or
  without a finding. `sources/subcommands/check/handler.py:check_report_view` passes it to `ReportView.build`; the
  report view (`sources/outputs/report.py:ReportView.explanations`) carries it; renderers read it, they never load rule
  files themselves.
- Internal codes take their text from `INTERNAL_CODES` (section 10).

### 9.2 Per format

| Format          | With `--explain`                                                                                       | Without                                    |
|-----------------|--------------------------------------------------------------------------------------------------------|--------------------------------------------|
| text (stdout)   | two dim lines under each shown diagnostic: `why: <lead>`, `see: jccs explain <code>`                   | unchanged                                  |
| text `--report` | same lines, no styling                                                                                 | unchanged                                  |
| `json`          | `diagnostics[].explanation = {"rationale": <full text>, "advice": <text or "">, "doc": <url or null>}` | key absent                                 |
| `sarif`         | rule descriptor `help` = `{text: rationale, markdown}`; `helpUri` falls back to the reference link     | `help.text` = rationale, `helpUri` (2.1.0) |
| `html`          | collapsed `Why this matters: <lead>` panel per diagnostic: rationale, advice, command, link            | rule description shows `Why` (2.1.0)       |
| `junit`         | ignored silently (no field for it)                                                                     | -                                          |
| `github`        | ignored silently (annotation length budget)                                                            | -                                          |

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
  because every line of the block would repeat them. Not built: `--group-by rule` (2.2.0) still prints them under
  each diagnostic (`sources/outputs/terminal/renderer.py:_blocks`, EXP-11).
- `--explain` also applies to `jccs watch` (plan 14 §4.2), with the same text lines.
- SARIF and html already show the rationale whenever a rule has one (`sources/outputs/sarif/renderer.py` writes
  `help.text` and `helpUri`; `sources/outputs/html/renderer.py` adds a `Why` entry). They gain content as soon as the
  built-in rationales are written, with or without `--explain`. Their output without `--explain` stays as before
  (EXP-12).
- SARIF `help.markdown` (`sources/outputs/sarif/renderer.py:_help_markdown`): the rationale, `**How to fix:**` and the
  advice when the rule has one, then `` See `jccs explain <code>` `` and `[the reference](<link>)`, separated by blank
  lines. `helpUri` keeps the rule's `docs_url`; without one it takes the reference link (the troubleshooting page for
  an internal code). Internal codes gain `help` and `helpUri` the same way.
- html (`sources/outputs/html/renderer.py:_explanation`): a `<details class="more explain">` after the "Source and
  rule" dropdown, collapsed by default, whose summary is `Why this matters: <lead>` and whose body gives the whole
  rationale, `How to fix:` with the advice, `jccs explain <code>` with a copy button, and the reference link. The
  rule description of the dropdown then drops its `Why` entry, so the rationale is shown once.
- Built: text (stdout, `--output`, `--report text`), `json`, `sarif` and `html`; junit and github ignore it as
  planned.

## 10. Internal codes

`sources/explain/internal.py:INTERNAL_CODES` maps each internal code (the `*_CODE` constants of
`sources/constants.py` that start with `jccs/`) to an `InternalCode` (title, rationale, advice). A JarTest asserts
that the table covers every such constant. The texts in `INTERNAL_CODES` are authoritative; the table below gives
their intent.

| Code                       | Title               | Rationale (lead)                                                           | Advice                                         |
|----------------------------|---------------------|----------------------------------------------------------------------------|------------------------------------------------|
| `jccs/syntax-error`        | Syntax error        | JCCS could not parse part of the file, so rules that need it are skipped   | Fix the syntax; compile the file               |
| `jccs/encoding`            | Encoding            | The file is not valid UTF-8, so its lines cannot be measured reliably      | Convert the file to UTF-8                      |
| `jccs/file-skipped`        | File skipped        | The file is larger than `max_file_size` and was listed but not loaded      | Raise `max_file_size` or exclude it            |
| `jccs/fix-rejected`        | Fix rejected        | A safe fix failed its verification and was not written                     | Fix the line by hand; report the case          |
| `jccs/internal-error`      | Internal error      | A rule crashed on this file; its findings for the file are missing         | Report it with `jccs info --build`             |
| `jccs/analysis-error`      | Analysis error      | A language frontend crashed on this file; its checks were skipped (3.0.0)  | Report it to the addon named in the message    |
| `jccs/timeout`             | Time budget reached | The run reached the `--timeout` budget before it checked this file (3.6.0) | Raise `--timeout` or check fewer files         |
| `jccs/invalid-suppression` | Invalid suppression | An inline `jccs` directive cannot apply, so it suppresses nothing (3.5.0)  | Correct the directive                          |
| `jccs/unused-suppression`  | Unused suppression  | A directive selector matched no finding of its active rule (3.5.0)         | Remove or move the directive                   |
| `jccs/ignored-suppression` | Ignored suppression | A suppression comment is recognised but not honoured (3.5.0)               | Fix the finding, or write an allowed directive |

Since 3.0.0, the message of a `jccs/internal-error` or `jccs/analysis-error` raised by addon code names the addon
and its version and ends with `report it at <issues URL of its manifest>` (`sources/engine/runner.py:_internal_error`,
`_analysis_error`, plan 18 §9.3); the advice of `INTERNAL_CODES` sends the report to the addon the message names,
else to JCCS.

Internal explanations print the title line, the status line with `Detection: internal`, `Why`, `Fix` (the advice)
and `See` (the troubleshooting page `docs/troubleshooting.md` at the version tag). They have no `Checks`, `Example`
or `Turn off` section.

## 11. Rationale authoring rules

Every built-in rule MUST have a rationale and an advice before 2.2.0 ships. The rules below apply to built-in rules
and are recommended for custom rules.

| ID | Rule                                                                                                                                      |
|----|-------------------------------------------------------------------------------------------------------------------------------------------|
| R1 | 1 to 4 sentences, at most 600 characters, plain text: no Markdown, no code block, no URL                                                  |
| R2 | The first sentence (the lead) is at most 100 characters and stands alone                                                                  |
| R3 | Explains why (readability, review, error risk, portability, consistency), never restates the summary                                      |
| R4 | Present tense, neutral tone, no "you", no "simply", no "just", no exclamation mark                                                        |
| R5 | No quotation of the Epitech coding style document; the reason is written in JCCS's own words                                              |
| R6 | No numeric limit that an argument can change (write "the limit", not "20 lines")                                                          |
| R7 | Superseded: the manual fix advice is the `[rule] advice` key (EXP-16), 1 or 2 sentences, at most 250 characters, same R1, R4 and R6 rules |

R6 keeps the rationale true when a project changes an argument (`max_lines = 25`).

R7 was replaced by a key because the strict INI reader of rule files (`sources/configs/ini.py:parse_ini`) drops blank
lines: a value cannot hold a second paragraph. The `[rule] advice` key needs rule schema 3
(`sources/constants.py:RULE_KEY_SCHEMAS`); the loader refuses it in a schema 2 file and still reads schema 2 files
(`SUPPORTED_RULE_SCHEMAS`), so existing custom rules keep working.

The JarTest group `RULES` gains `tests/JT/RULES/JT_RULES_JCCS_Rationales.py`:

| Test                                    | Asserts                                                                     |
|-----------------------------------------|-----------------------------------------------------------------------------|
| `JT_every_builtin_rule_has_a_rationale` | rationale and advice not empty, file at the current schema                  |
| `JT_rationale_lead_fits_one_line`       | R2: lead length <= 100                                                      |
| `JT_rationale_length_is_bounded`        | R1: <= 600 characters, 1 to 4 sentences; advice <= 250, 1 or 2              |
| `JT_rationale_is_not_the_summary`       | R3: rationale differs from summary after normalising spaces                 |
| `JT_rationale_has_no_markup`            | R1: no backtick, emphasis, `http`, leading `-` or `#`; no URL in the advice |
| `JT_rationale_has_no_tone_words`        | R4: none of "you", "your", "simply", "just", "!" in either text             |
| `JT_rationale_has_no_digit_limit`       | R6: no digit sequence equal to a default argument value, in either text     |
| `JT_internal_codes_are_explained`       | `INTERNAL_CODES` covers every `jccs/` `*_CODE` of constants.py              |

The 42 built-in rules of 2.2.0 set `rationale` and `advice` since 2026-12-07; the batch was reviewed with the
`jccs explain <code>` output of each rule. Since 3.0.0 the built-in rule files live in `sources/rules/sets/<set>/`;
every rule of every built-in set sets both keys and is at the current rule schema
(`sources/constants.py:RULE_SCHEMA_VERSION`), which `JT_every_builtin_rule_has_a_rationale` checks.

## 12. Module layout

| Path                                       | Holds                                                                  |
|--------------------------------------------|------------------------------------------------------------------------|
| `sources/explain/__init__.py`              | package marker                                                         |
| `sources/explain/model.py`                 | dataclasses of section 4, `ShortExplanation`                           |
| `sources/explain/resolve.py`               | `resolve_identifier`, `Resolution(matched_by, rules, check, internal)` |
| `sources/explain/build.py`                 | `build_explanations`, `short_explanations`, example truncation         |
| `sources/explain/internal.py`              | `INTERNAL_CODES`                                                       |
| `sources/explain/addon_errors.py`          | `explain_addon_error`: error codes defined by an addon (EXP-20)        |
| `sources/explain/links.py`                 | `reference_link`, headings, anchors (shared with `generate_docs.py`)   |
| `sources/explain/render.py`                | `render_text`, `render_json`, `render_list`                            |
| `sources/subcommands/explain/command.py`   | flag specification                                                     |
| `sources/subcommands/explain/handler.py`   | `run_explain`: project discovery, warnings, exit codes                 |
| `sources/outputs/json/explain.schema.json` | JSON schema of section 7 and 8 (not written yet, TODO)                 |

Dependency rule: `sources/explain/` MAY import `rules`, `configs`, `engine.plan`, `errors`, `constants` and `enums`,
and `render.py` MAY import `outputs/terminal/style.py:Style` (EXP-17); it MUST NOT import `engine.api` or
`subcommands`. `outputs` imports `explain.model` only (`outputs/report.py`, `outputs/sarif/renderer.py`).

## 13. Flag interactions

| ID  | Rule                                                              | Result                                    |
|-----|-------------------------------------------------------------------|-------------------------------------------|
| E1  | no identifier and no `--list`                                     | exit 2 ("explain needs a code or --list") |
| E2  | more than one identifier                                          | exit 2                                    |
| E3  | `--list` with an identifier                                       | exit 2                                    |
| E4  | `--list` with `--examples` or `--no-examples`                     | exit 2                                    |
| E5  | `--examples` with `--no-examples`                                 | exit 2                                    |
| E6  | `--json` with `--list`                                            | allowed: list JSON (section 8)            |
| E7  | `-c` with `-r`                                                    | allowed: same meaning as in `check`       |
| E8  | `-c` names no file and no directory holding a configuration       | exit 2                                    |
| E9  | discovered or `-c` configuration invalid, or invalid custom rules | warning, built-in values, exit 0          |
| E10 | unknown identifier, category name, unknown check of a known rule  | exit 2 with suggestions (section 3.4)     |
| E11 | `--examples` or `--no-examples` with an internal code             | allowed, no effect                        |
| E12 | stdout not a TTY, `--no-color` or `NO_COLOR`                      | no styling, same text                     |

`check --explain` interactions are K21 and K28 of plan 02 (section 4.5): refused with `--summary-only`,
`--super-silent`, `--extreme-silent` (exit 2); allowed with `--fix --diff`. The `[jccs] explain = true` key never
errors: it has no effect where nothing is shown.

## 14. Exit codes

| Code  | When                                                     |
|-------|----------------------------------------------------------|
| `0`   | explanation or list printed (also with a config warning) |
| `1`   | internal error                                           |
| `2`   | usage error, unknown identifier                          |
| `130` | interrupted                                              |

`explain` never exits with 3, 4 or 84.

## 15. Decisions

| ID       | Topic                  | Decision                                                                                                    | Status                 |
|----------|------------------------|-------------------------------------------------------------------------------------------------------------|------------------------|
| `EXP-01` | Resolution order       | Internal, check selector, Epitech code, rule id, alias, custom code; first step that matches                | implemented            |
| `EXP-02` | Case                   | Epitech codes, rule ids, check ids and internal codes case-insensitive; aliases exact first                 | implemented            |
| `EXP-03` | Suggestions            | `difflib`, 3 suggestions, cutoff 0.6, existing hint format                                                  | implemented            |
| `EXP-04` | Shared codes           | Every matching rule shown, built-in first, separated                                                        | implemented            |
| `EXP-05` | Read-only              | No `.JCCS`, no global directory, no engine run                                                              | implemented            |
| `EXP-06` | Invalid config         | Warning and built-in values, never exit 3                                                                   | implemented            |
| `EXP-07` | Rationale fallback     | Summary under `Why`, `Rule` section omitted                                                                 | implemented            |
| `EXP-08` | Documentation link     | Rule URL, else versioned reference page, else none                                                          | implemented            |
| `EXP-09` | Example truncation     | 12-line budget with marked lines kept; `--examples` untruncated; JSON never truncated                       | implemented            |
| `EXP-10` | Internal codes         | Table in code, covered by a JarTest                                                                         | implemented            |
| `EXP-11` | `--explain` text       | `why:` lead and `see:` lines per diagnostic; once per block with `--group-by rule`                          | partial                |
| `EXP-12` | `--explain` SARIF/html | Additions only with the flag; SARIF and html without the flag stay as before                                | implemented            |
| `EXP-13` | Rationale rules        | R1 to R6 and the advice rules, enforced by `JT_RULES_JCCS_Rationales`; all built-in rules                   | implemented            |
| `EXP-14` | Language               | English only in 2.2.0                                                                                       | implemented            |
| `EXP-15` | Rule file keys         | Reuse the existing `[rule] rationale` and `[rule] docs_url`; no new key, no `[docs]` section                | superseded (EXP-16)    |
| `EXP-16` | Manual fix advice      | New `[rule] advice` key, rule schema 3 (loader still reads 2); `Fix` prints safe-fix line then advice       | implemented            |
| `EXP-17` | Text styling           | `explain/render.py` uses `outputs/terminal/style.py:Style`, the only styling adapter                        | implemented            |
| `EXP-18` | `[jccs] explain` scope | Project config only in 2.2.0; global layer with the other display keys (plan 05, CFG-15)                    | implemented            |
| `EXP-19` | Qualified identifiers  | `<package>:` prefix for addon rule ids and check selectors; resolution across packages (section 3.5)        | partial                |
| `EXP-20` | Addon error codes      | `<addon>:<id>` explained from the error class docstring and `advice` (ADD-10)                               | implemented            |
| `EXP-21` | Addon documentation    | Rule `docs_url`, else the manifest template, else none; internal errors of addons link the `issues` URL     | implemented            |

## 16. Invariants and limits

INVARIANT: `explain` writes no file and creates no directory, apart from the rename below
           (`JT_APPLICATION_JCCS_Explain`, temp project).
LIMIT:     like every command, `explain` renames a `.JCCS/.jccs.ini` to `.JCCS/jccs.ini` before it reads it (3.2.0,
           `sources/configs/legacy.py`); it writes nothing else.
INVARIANT: `--explain` never changes the exit code, the counts or the order of diagnostics (display pipeline, plan 08).
INVARIANT: without `--explain`, SARIF has no `help.markdown` and html no "Why this matters" panel
           (`JT_APPLICATION_JCCS_Explain:JT_check_explain_sarif_html`).
INVARIANT: every built-in rule has a rationale that passes R1 to R7 (`JT_RULES_JCCS_Rationales`).
INVARIANT: explanations contain rule file text only, never project source text (`explain.build` reads no project file
           except the configuration).
INVARIANT: every internal code has an entry in `INTERNAL_CODES` (`JT_internal_codes_are_explained`), including
           `jccs/analysis-error` (3.0.0).
LIMIT:     effective values ignore `check --override` flags, which exist only for one `check` run.
LIMIT:     `explain` cannot show per-file argument values: `[override:<glob>]` only enables or disables rules.
LIMIT:     the versioned documentation link of a git checkout points to the tag of its version, which may not exist
           for an unreleased commit.
LIMIT:     `[jccs] explain` is read from the project config only (EXP-18).
TODO:      `sources/outputs/json/explain.schema.json` and its validation test (section 7).
TODO:      one block of `why:` and `see:` lines per rule with `--group-by rule`, not one per diagnostic (EXP-11).
TODO:      `explain <addon>:<rule>` loads an installed addon the project does not enable; today only its error
           codes resolve, its rules are unknown identifiers (EXP-19, section 3.5).

## 17. Open questions

1. Translations: a `--lang fr` flag (or `[ui] lang`) with rationales in `rationale.fr` keys, given that most users
   are French-speaking students. Out of 2.2.0.
2. Should `check --explain` print the `why:` line only once per rule in the default layout, to reduce noise on
   reports with many findings of the same rule?
3. Should `explain` accept a diagnostic location (`jccs explain src/add.c:12`) and explain the findings of that
   line, which needs an analysis run and breaks the read-only property?
4. Should custom rules be required to have a rationale (`jccs rule validate` warning) once the built-in set is done?
