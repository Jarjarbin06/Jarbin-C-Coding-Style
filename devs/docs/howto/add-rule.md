# Add a rule

Code:    sources/rules/categories/, sources/rules/loader.py, sources/rules/catalog.py, sources/rules/template.py
Plans:   devs/plans/03-rule-system.md
Checked: 2026-12-03

Recipe for a built-in rule. A rule is data: one `.ini` file using existing primitives. When no primitive fits, add one
first (`add-primitive.md`).

## 1. Steps

1. Pick the category folder under `sources/rules/categories/` (one per Epitech section, plus `extensions`) and a
   snake_case name. The rule ID is `<category>/<name>` and never changes once released.
2. Start from the skeleton, which lists every field with its documentation:

   ```bash
   .venv/bin/python -c "from sources.rules.template import render_rule_skeleton; print(render_rule_skeleton('global_scope', 'my_rule'), end='')" > sources/rules/categories/global_scope/my_rule.ini
   ```

3. Fill `[rule]` (`schema = 2`, `id`, `title`, `summary`, `applies_to`, `severity`, `detection`, `status`) and
   `[epitech]` (`ref`, the official code such as `C-G7`, used as display code and alias).
4. Write one `[check:<id>]` per sentence of the official rule: `kind` names a primitive of
   `sources/rules/primitives/registry.py:PRIMITIVES`, the other keys are its parameters. User-tunable values are
   `[argument:<name>]` sections referenced as `@name`. Heuristic and manual checks report at `info` (RULE-18).
5. Declare a fix only when a fixer exists: `fix = safe` and `fix.kind = <name>` from
   `sources/fixers/kinds.py:FIX_KINDS`.
6. Add examples: at least one `kind = good` and one `kind = bad` with `expect = <line>:<column>:<check>` lines. Code
   lines start with `|` (plan 03 §5.1); byte-exact files use `fixture = <file>` next to the `.ini`.
7. Validate the file:

   ```bash
   bin/jccs rule --validate sources/rules/categories/global_scope/my_rule.ini
   ```

8. Add the rule to the coverage matrix of `devs/plans/03-rule-system.md` (section 4, and 4.1 when it is fixable).

The catalog picks up every `<category>/<name>.ini` of the folder (`sources/rules/catalog.py:RuleCatalog.load`); there
is no list to edit. Shell completion lists rule names from the same folder
(`sources/cli/completion.py:builtin_rule_names`).

## 2. Files touched

| File                                                  | Change                           |
|-------------------------------------------------------|----------------------------------|
| `sources/rules/categories/<category>/<name>.ini`      | The rule                         |
| `sources/rules/categories/<category>/fixtures/<file>` | Byte-exact example files, if any |
| `devs/plans/03-rule-system.md`                        | Coverage matrix row              |

## 3. Tests

The examples are the tests: `tests/JT/ENGINE/JT_ENGINE_JCCS_Examples.py:JT_builtin_rule_examples` runs every example
of every built-in rule, and fixes them when the rule declares a fix (`sources/engine/examples.py:run_example`).

```bash
uv run python -m tests.JT.ENGINE.JT_ENGINE_JCCS_Examples
bin/jccs test --filter 'selftest/rules/<category>/<name>'
```

A regression on a real project belongs in the sample project used for manual checks, not in `tests/`.

## 4. Done when

- `bin/jccs rule --validate <file>` reports the file as valid.
- `make tests` passes.
- `bin/jccs rule --show <category> <name>` shows the rule, and `bin/jccs check` reports it on a bad example.
