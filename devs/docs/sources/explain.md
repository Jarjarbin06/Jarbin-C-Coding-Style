# explain

Code:    sources/explain/
Plans:   devs/plans/15-explanations.md, devs/plans/03-rule-system.md, devs/plans/08-output-and-reporting.md,
         devs/plans/ui/06-rules-and-explain.md, devs/plans/22-rulesets.md, devs/plans/18-addon-system.md,
         devs/plans/25-inline-suppression.md
Checked: 2026-12-22

Explanations of rules and internal codes: what `jccs explain` prints and what `check --explain` adds under each
shown diagnostic.

## 1. Responsibility

`sources/explain/` resolves an identifier typed by a user to rules or an internal code, builds a frozen explanation
model from the rule definitions and the effective project configuration, and renders it as text, JSON or a code
list. It also holds the documentation links shared with `scripts/generate_docs.py`.

- It imports `sources/constants.py`, `sources/enums.py`, `sources/errors/`, `sources/rules/` (definitions and
  catalog), `sources/configs/project.py`, `sources/engine/plan.py` (`build_plan`, `rule_settings`) and
  `sources/outputs/terminal/style.py:Style` (`render.py` only); nothing else of `sources/`.
- It MUST NOT import `sources/engine/api.py` or `sources/subcommands/`: it never runs the engine and never reads a
  project source file.
- It MUST NOT write a file or create a directory. Project discovery (`find_project_root`, `resolve_config_argument`)
  is done by the caller (`sources/subcommands/explain/handler.py:_context`); `build.py:explain_context` loads the
  configuration and the custom rules of the root it is given, read-only.
- Callers: `sources/subcommands/explain/handler.py` (`jccs explain`), `sources/ui/backend/rules.py` (the Explain
  viewer of `jccs ui`, through `explain_context` and `build_explanations`),
  `sources/subcommands/check/handler.py:check_report_view` (`short_explanations`), `sources/outputs/report.py` and
  `sources/outputs/sarif/renderer.py` (`ShortExplanation` only), `sources/cli/completion.py`
  (`INTERNAL_CODES`, imported inside `builtin_explain_codes`) and `scripts/generate_docs.py` (`links.py`).

## 2. Files

| File              | Holds                                                                                                    |
|-------------------|----------------------------------------------------------------------------------------------------------|
| `__init__.py`     | Empty                                                                                                    |
| `model.py`        | `Explanation`, `ArgumentValue`, `CheckExplanation`, `ExampleExcerpt`, `ExampleFileExcerpt`, `TurnOff`    |
| `model.py`        | `ShortExplanation` (`check --explain`), `InternalCode` (entry of `INTERNAL_CODES`)                       |
| `resolve.py`      | `EPITECH_CODE_PATTERN`, `LIST_HINT`, `Resolution`, `resolve_identifier`, `explain_candidates`, `ordered` |
| `build.py`        | `ExplainContext`, `explain_context`, `ProjectView`, `project_view`                                       |
| `build.py`        | `explain_rule`, `explain_internal`, `build_explanations`                                                 |
| `build.py`        | `short_explanations`, `one_line`, `lead_sentence`, `TROUBLESHOOTING_PAGE`                                |
| `internal.py`     | `INTERNAL_CODES`: title, rationale and advice of each `jccs/` code                                       |
| `addon_errors.py` | `explain_addon_error`: error codes of addons (`sample:E0001`), used when no rule matches                 |
| `links.py`        | `heading_anchor`, `category_page`, `rule_heading`, `rule_order`, `repository_link`, `reference_link`     |
| `render.py`       | `render_text`, `render_json`, `explanation_payload`, `list_entries`, `render_list`, `truncate`           |

Every model class is a frozen, slotted dataclass; the model never depends on an output format.

## 3. Data flow

```text
subcommands.explain.handler._context        root, -c file
  -> explain.build.explain_context          ExplainContext(catalog, view, project) (explain.build.project_view)
  |
  v
explain.resolve.resolve_identifier          Resolution(matched_by, rules, check, internal) or UsageError
  |
  v
explain.build.build_explanations            tuple[Explanation, ...]  (explain_rule / explain_internal)
  |
  +-- --json --> explain.render.render_json           (explanation_payload per explanation)
  +-- text   --> explain.render.render_text           (Style, width = min(columns, EXPLAIN_WRAP_WIDTH))

--list:  explain.render.list_entries -> explain.render.render_list

check --explain:
subcommands.check.handler.check_report_view -> explain.build.short_explanations -> outputs.report.ReportView.explanations
  rule IDs: shown diagnostics and active plan; read by the text, json, sarif and html renderers
```

### 3.1 Resolution

`resolve_identifier(catalog, raw, selection)` strips the identifier (empty: `UsageError`, exit `2`), refuses a 2.x
rule ID (`_refuse_bare`: a `/` without a package before it, `BareRuleIdError` turned into `UsageError`, exit `2`,
with the qualified suggestion ranked by `selection`), then stops at the first step that matches (plan 15 §3.2,
plan 22 §4, `MatchKind`):

| Step | `MatchKind`                   | Matches                                                                                |
|------|-------------------------------|----------------------------------------------------------------------------------------|
| 1    | `INTERNAL`                    | Starts with `INTERNAL_CODE_PREFIX` (`jccs/`), lowered, key of `INTERNAL_CODES`         |
| 2    | `EPITECH_CODE`, `RULE_CODE`   | `EPITECH_CODE_PATTERN` (any set prefix), upper-cased, `epitech.ref` or a set rule code |
| 3    | `RULE_ID`                     | Holds `:` (`PACKAGE_SEPARATOR`), lowered, key of `RuleCatalog.rules`                   |
| 4    | `ALIAS`                       | An alias, exact first, then case-insensitive when only one matches                     |
| 5    | `CUSTOM_CODE`                 | A custom rule `code`, same case handling as aliases                                    |
| 6    | `CHECK_SELECTOR`              | Last `:`: left part by steps 2 to 5, check ID lowered; rules without it dropped        |

- `EPITECH_CODE` is returned when a matched rule has the code as `epitech.ref`, else `RULE_CODE` (`CLINUX-G1`).

- Several rules (steps 2, 4, 5, 6) come back in `ordered` order: built-in first, then custom, each by rule ID.
- No match: `_unknown` raises `UsageError` with up to `EXPLAIN_SUGGESTION_COUNT` (3) close identifiers from
  `explain_candidates` (`difflib`, cutoff `EXPLAIN_SUGGESTION_CUTOFF`, 0.6), compared upper-case for code-like input
  and lower-case otherwise; without a close one, the hint is `LIST_HINT`.
- A category name raises `'<name>' is a category, not a rule.` with the hint
  `Run 'jccs rule --list --category <name>' or 'jccs explain --list'.`
- A check selector whose rule has no such check raises `Rule '<left>' has no check '<check>'.` with the closest check
  selectors of that rule.

### 3.2 Building

`explain_context(root, config_file, warn, rulesets)` returns an `ExplainContext` (`catalog`, `view`, `project`,
`selection`, `chosen`). `rulesets` are the `--ruleset` values, merged with `sources/engine/plan.py:with_ruleset_flags`
over `[rulesets]` (an unknown set raises `UsageError`, exit `2`); `selection` is the set of each language and
`chosen` tells that `--ruleset` chose it:

- no `config_file` and no `.JCCS/` under `root`: the built-in catalog, no view, `project` None;
- otherwise `project` holds `root`, `config` and `valid`; the config is loaded with `load_project_config_file` (the
  `-c` file) or `load_project_config`, the custom rules directory with `RuleCatalog.load` (every built-in set and the
  `[rules] custom_prefix` of the project), then `project_view`;
- a `JccsError` while loading the config, or a `ConfigError` from the custom rules or `project_view`, calls `warn`
  with the error and returns the built-in catalog, no view and `valid` false (plan 15, E9). It never raises.

`project_view(catalog, config)` builds the `ActivePlan` with `sources/engine/plan.py:build_plan` and the
`[rule:<id>]` settings with `sources/engine/plan.py:rule_settings`, as `check` does, without `--only` and without file
discovery. It raises `ConfigError` for an unknown rule or an invalid value; `explain_context` turns that into a
warning.

`explain_rule(catalog, rule, view, check=, examples=)` fills `Explanation`:

| Field             | Source                                                                                           |
|-------------------|--------------------------------------------------------------------------------------------------|
| `severity`        | `[rule:<id>] severity`, else the rule file                                                       |
| `enabled`         | Whether the rule is in `view.plan.rules`; `None` without a view                                  |
| `rationale`       | `one_line(rule.rationale)`, else the summary, else `NO_RATIONALE`; `rationale_origin` says which |
| `advice`          | `one_line(rule.advice)` (rule schema 3, `devs/docs/sources/rules.md` §4.1)                       |
| `doc`             | `links.py:reference_link` (rule `docs_url`, else the `docs_url` template of its addon manifest)  |
| `arguments`       | One `ArgumentValue` per `[argument:<name>]` (below)                                              |
| `checks`          | One `CheckExplanation` per check (below)                                                         |
| `examples`        | `_examples`: `ExampleMode.FIRST` = first bad then first good, `ALL`, or `NONE`; never truncated  |
| `turn_off`        | `_turn_off`: snippets for `<code>` or `<code>:<check>`, and the project entries that disable it  |
| `suppressibility` | `sources/rules/suppressible.py:rule_suppressibility` with the project tightening (below)         |

- `ArgumentValue.value` is the `[rule:<id>] <name>` value with `origin = "project"`, else the default written by
  `sources/configs/project.py:default_text` with `origin = "default"`.
- `CheckExplanation.severity` is the severity of the bound check when it runs, else `check.<id>.severity`, else the
  check or rule severity; `enabled` says whether the check is bound in the plan; `arguments` are the `@name`
  references of its parameters (`_check_arguments`).

`_turn_off` lists `[rules] disable` and `[override:<glob>] disable` selectors that cover the rule (or the selected
check), resolved with `RuleCatalog.resolve`, plus `[rule:<id>] enabled = false` and
`[rule:<id>] check.<check>.enabled = false`.

`suppressibility` is `rule_suppressibility(rule, tightened, catalog.addons)` (plan 25 §9.3), where `tightened` is
`tightened_rules(catalog, view.config.rules.values())`, the rules a `[rule:<id>] suppressible = false` section
covers (empty without a view). The rules of `rule_suppressibility` and the directive it writes are in
`devs/docs/sources/rules.md`.

`explain_internal(code)` takes the title, rationale and advice of `INTERNAL_CODES`; severity, detection, status and
`turn_off` are `None`, `suppressibility` is `INTERNAL_SUPPRESSIBILITY` (never suppressible, source `internal`), and
`doc` is `repository_link(TROUBLESHOOTING_PAGE)`.

`INTERNAL_CODES` has one entry per `jccs/` code: `jccs/syntax-error`, `jccs/encoding`, `jccs/file-skipped`,
`jccs/timeout` (a file the `--timeout` budget left), `jccs/fix-rejected`, `jccs/internal-error` (a check crashed),
`jccs/analysis-error` (a frontend raised on a file, plan 20 §6.3; these two name the addon to report to), and the
directive codes of plan 25 §9: `jccs/invalid-suppression`, `jccs/unused-suppression` and `jccs/ignored-suppression`. The
advice of each directive code holds a valid directive and the `[suppressions]` key that applies (`policy`, `unused`,
`native`).

`short_explanations(catalog, rule_ids)` returns, for each distinct rule ID,
`ShortExplanation(lead, rationale, advice, doc)`: the rationale (else the summary) on one line, its lead
(`lead_sentence`: text up to the first `. `, period included), the `[rule] advice` on one line (`""` when the rule
has none) and `reference_link`. Internal codes use the rationale and advice of `INTERNAL_CODES` and the
troubleshooting link. Unknown IDs and rules without any text are left out.

The renderers decide what to show (`devs/docs/sources/outputs.md` §4.1): text prints the lead and the command, JSON
the rationale, advice and link, SARIF a Markdown help per rule descriptor, html a collapsed "Why this matters"
panel.

### 3.3 Text

`render_text(explanations, mode, style, columns)` joins one block per explanation with `EXPLAIN_SEPARATOR` (40 `-`).
Paragraphs are wrapped by `textwrap` at `min(columns, EXPLAIN_WRAP_WIDTH)` (100) with a 2-space indent (`TEXT_INDENT`).

| Part            | Printed by           | Content                                                                                  |
|-----------------|----------------------|------------------------------------------------------------------------------------------|
| Title           | `_one`               | `<code>  <title>  (<rule id>)`, the parenthesis omitted when the code is the rule ID     |
| Status line     | `_status_line`       | Severity, detection, status and project state (below)                                    |
| Note            | `DETECTION_NOTES`    | One line for heuristic and manual rules                                                  |
| `Why`           | `_one`               | Rationale                                                                                |
| `Rule`          | `_one`               | Summary, only when the rationale did not fall back to it                                 |
| `Arguments`     | `_one`               | Arguments no check references                                                            |
| `Checks`        | `_check_line`        | ID, severity, detection, referenced arguments, `[disabled]`; `>` and dim with a selector |
| `Fix`           | `_fix_lines`         | `Safe fix: jccs check --fix rewrites <ids>.` or `No safe fix.`, then the advice          |
| `Example`       | `_example_lines`     | `<kind>  <path>  (<n> findings, lines a to b cut)`, numbered lines, `>` and caret marks  |
| `Turn off`      | `_turn_off_lines`    | Both snippets, then `Already disabled by: <entry>` lines                                 |
| `Suppressible:` | `suppressible_lines` | `Suppressible: <Suppressibility.text()>`, then the directive indented; rules only        |
| `See`           | `_one`               | `doc`, never wrapped                                                                     |

The status line is `Severity: <s>` (plus `(rule file: <s>)` when the project changes it), `Detection:`, `Status:`
and `, enabled in this project`, `, disabled in this project` or ` (built-in values)`; a custom rule adds `Source:`.
An internal code prints `Detection: internal` alone, and no `Suppressible:` line.

`truncate` applies only to `ExampleMode.FIRST`: a file longer than `EXAMPLE_LINE_BUDGET` (12) keeps its first
`EXAMPLE_HEAD_LINES` (5), every marked line with `EXAMPLE_CONTEXT_LINES` (2) around it, and its last
`EXAMPLE_TAIL_LINES` (4). Each cut run becomes one line numbered `0`, printed as `...`, and `_cut_ranges` writes the
cut ranges in the header. The section is titled `Examples` with `--examples`.

### 3.4 JSON and list

- `render_json(query, matched_by, project, explanations)`: `schema_version` (`EXPLAIN_SCHEMA_VERSION`, 3; 3 adds
  `suppressible`, plan 25), `jccs_version`, `query`, `matched_by`, `project` (`root`, `config`, `valid`, or `null`)
  and `explanations`, each from `explanation_payload` (every `Explanation` field, `advice` included; `detection` is
  `"internal"` for an internal code; examples untruncated with `elided` always `false`; `suppressible` is
  `Suppressibility.to_dict()`, `{suppressible, source, directive}`, for internal codes too).
- `list_entries(catalog, internal, selection, selected_only)`: per language, the selected set first, then the other
  sets by qualified name; in each set the rules with a code (natural order, `links.py:rule_order`), then the rules
  without one by ID; then the custom rules, then the internal codes. Each entry has `code`, `title`, `rule_id`,
  `kind`, `builtin`, `language`, `ruleset` (qualified set, `project` for a custom rule, `None` for an internal code),
  `ruleset_title` and `selected`. With `selected_only` (`--ruleset` given), the sets that are not selected are left
  out.
- `render_list(entries, as_json)`: one group per language and set, under a `_group_header` line
  (`c: jccs:epitech, Epitech C Coding Style (selected)`, `Internal codes`) and separated by a blank line;
  `<code><TAB><title>` per entry, with `<TAB><rule id>` when several entries share a code; or
  `{"schema_version": 3, "codes": [...]}`.

### 3.5 Links

`links.py` is the only place that computes reference page names and anchors. `scripts/generate_docs.py` imports
`category_page`, `heading_anchor`, `rule_heading` and `rule_order` to write `docs/reference/rules/<set>/`, so the
links of `explain` always point to a heading that exists.

| Function          | Gives                                                                                 |
|-------------------|---------------------------------------------------------------------------------------|
| `category_page`   | Page name from `sources/constants.py:CATEGORY_PAGES`, else the category in kebab-case |
| `rule_heading`    | `<code> <title>`, or the title alone when the code is the rule ID                     |
| `heading_anchor`  | GitHub anchor of a heading                                                            |
| `rule_order`      | Natural sort key: code letters, code number, rule ID                                  |
| `repository_link` | `REPOSITORY_FILE_URL` at `v<PROGRAM_VERSION>`                                         |
| `reference_link`  | `docs_url`, else `docs/reference/rules/<set>/<page>.md#<anchor>`, else `None`         |

## 4. Extension points

| Change                   | Where                                                                                       |
|--------------------------|---------------------------------------------------------------------------------------------|
| New internal code        | A `*_CODE` constant in `sources/constants.py` and its entry in `internal.py:INTERNAL_CODES` |
| New explanation field    | `model.py:Explanation`, `build.py:explain_rule`, `render.py:explanation_payload` and `_one` |
| Rationale or advice text | The rule file (`[rule] rationale`, `[rule] advice`), see `devs/docs/howto/add-rule.md`      |
| New resolution step      | `resolve.py:resolve_identifier`, a `MatchKind` member, `explain_candidates`                 |

## 5. Invariants and limits

INVARIANT: `explain` never writes a file nor creates a directory
(`JT_APPLICATION_JCCS_Explain:JT_explain_project_values`).
INVARIANT: explanations contain rule file text only, never project source text (`build.py` reads no project file).
INVARIANT: every built-in rule has a rationale and an advice that follow plan 15 §11 (`JT_RULES_JCCS_Rationales`).
INVARIANT: every `jccs/` code of `sources/constants.py` has an entry in `INTERNAL_CODES`
(`JT_RULES_JCCS_Rationales:JT_internal_codes_are_explained`).
INVARIANT: the reference links and the generated reference pages share `links.py`, so anchors match.
INVARIANT: `explain`, `rule --show` and both `--json` outputs answer whether a rule is suppressible with the same
`rule_suppressibility` call (`JT_APPLICATION_JCCS_SuppressionInsights:JT_explain_rule_suppressible`,
`JT_rule_suppressible`).
LIMIT:     `render.py` imports `sources/outputs/terminal/style.py:Style`, and `outputs/report.py` and
`outputs/sarif/renderer.py` import `model.py`:
the two packages depend on each other at module level, without a cycle between modules.
LIMIT:     effective values ignore `check --override` flags, which exist for one `check` run only.
INVARIANT: `explain_context` never raises for an invalid project config or invalid custom rules: it warns and uses
the built-in values (`JT_APPLICATION_JCCS_Explain:JT_explain_project_values`).
LIMIT:     the versioned links of an unreleased commit point to a tag that may not exist yet.
INVARIANT: `sources/outputs/json/explain.schema.json` (`EXPLAIN_SCHEMA_FILE`) accepts every `--json` and `--list --json`
           document (`JT_APPLICATION_JCCS_Explain:JT_explain_json_schema`; plan 36 POLISH-14).
