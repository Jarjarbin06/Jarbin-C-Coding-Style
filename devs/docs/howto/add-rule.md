# Add a rule

Code:    sources/rules/categories/, sources/rules/loader.py, sources/rules/catalog.py, sources/rules/template.py
Plans:   devs/plans/03-rule-system.md, devs/plans/15-explanations.md
Checked: 2026-12-07

Recipe for a built-in rule. A rule is data: one `.ini` file using existing primitives. When no primitive fits, add one
first (`add-primitive.md`).

## 1. Steps

1. Pick the category folder under `sources/rules/categories/` (one per Epitech section, plus `extensions`) and a
   snake_case name. The rule ID is `<category>/<name>` and never changes once released.
2. Start from the skeleton, which lists every field with its documentation:

   ```bash
   .venv/bin/python -c "from sources.rules.template import render_rule_skeleton; print(render_rule_skeleton('global_scope', 'my_rule'), end='')" > sources/rules/categories/global_scope/my_rule.ini
   ```

3. Fill `[rule]` (`schema = 3`, `id`, `title`, `summary`, `applies_to`, `severity`, `detection`, `status`) and
   `[epitech]` (`ref`, the official code such as `C-G7`, used as display code and alias).
4. Write `[rule] rationale` (why the rule exists) and `[rule] advice` (how to fix a finding by hand). `jccs explain`
   prints them under `Why` and `Fix`, and the first sentence of the rationale is the `why:` line of
   `check --explain`. A built-in rule MUST follow these rules (plan 15 §11, checked by `JT_RULES_JCCS_Rationales`):
   - rationale: 1 to 4 sentences, at most 600 characters; first sentence (the lead) at most 100 characters;
   - advice: 1 or 2 sentences, at most 250 characters;
   - plain text: no backtick, no `**` or `__`, no URL, no line starting with `-` or `#`;
   - explains why, does not restate the `summary`;
   - no "you", "your", "simply", "just", no `!`;
   - no number equal to the default of an argument ("the limit", not "20 lines"), so the text stays true when a
     project changes it;
   - the reason in JCCS's own words, never a quotation of the Epitech document.

   Both values MAY span continuation lines but stay one paragraph: the strict INI reader drops blank lines.
5. Write one `[check:<id>]` per sentence of the official rule: `kind` names a primitive of
   `sources/rules/primitives/registry.py:PRIMITIVES`, the other keys are its parameters. User-tunable values are
   `[argument:<name>]` sections referenced as `@name`. Heuristic and manual checks report at `info` (RULE-18).
6. Declare a fix only when a fixer exists: `fix = safe` and `fix.kind = <name>` from
   `sources/constants.py:FIX_KINDS`.
7. Add examples: at least one `kind = good` and one `kind = bad` with `expect = <line>:<column>:<check>` lines. Code
   lines start with `|` (plan 03 §5.1); byte-exact files use `fixture = <file>` next to the `.ini`.
8. Validate the file:

   ```bash
   bin/jccs rule --validate sources/rules/categories/global_scope/my_rule.ini
   ```

9. Add the rule to the coverage matrix of `devs/plans/03-rule-system.md` (section 4, and 4.1 when it is fixable).

The catalog picks up every `<category>/<name>.ini` of the folder (`sources/rules/catalog.py:RuleCatalog.load`); there
is no list to edit. Shell completion lists rule names and `explain` codes from the same folder
(`sources/cli/completion.py:builtin_rule_names`, `builtin_explain_codes`).

## 2. Files touched

| File                                                  | Change                           |
|-------------------------------------------------------|----------------------------------|
| `sources/rules/categories/<category>/<name>.ini`      | The rule                         |
| `sources/rules/categories/<category>/fixtures/<file>` | Byte-exact example files, if any |
| `devs/plans/03-rule-system.md`                        | Coverage matrix row              |

## 3. Tests

The examples are the tests: `tests/JT/ENGINE/JT_ENGINE_JCCS_Examples.py:JT_builtin_rule_examples` runs every example
of every built-in rule, and fixes them when the rule declares a fix (`sources/engine/examples.py:run_example`).

`tests/JT/RULES/JT_RULES_JCCS_Rationales.py` checks the rationale, the advice and the schema of every built-in rule.

```bash
uv run python -m tests.JT.ENGINE.JT_ENGINE_JCCS_Examples
uv run python -m tests.JT.RULES.JT_RULES_JCCS_Rationales
bin/jccs test --filter 'selftest/rules/<category>/<name>'
```

A regression on a real project belongs in the sample project used for manual checks, not in `tests/`.

## 4. Done when

- `bin/jccs rule --validate <file>` reports the file as valid.
- `make tests` passes.
- `bin/jccs rule --show <category> <name>` shows the rule, and `bin/jccs check` reports it on a bad example.
- `bin/jccs explain <code>` shows the rationale under `Why` and the advice under `Fix`.
