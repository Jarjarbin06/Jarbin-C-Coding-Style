# Add a primitive

Code:    sources/rules/primitives/, sources/rules/primitives/registry.py, sources/rules/primitives/base.py
Plans:   devs/plans/03-rule-system.md
Checked: 2026-12-03

Recipe for a new check primitive: Python code that rules configure by data (`kind = <name>` in a `[check:*]`).
Add one only when no existing primitive can express the check with parameters.

## 1. Steps

1. Choose the module of `sources/rules/primitives/` by what the primitive reads: `text.py` (lines, bytes), `tokens.py`,
   `syntax.py`, `structure.py` (tree patterns), `layout.py` helpers, `spacing.py`, `braces.py`, `indentation.py`,
   `naming.py`, `directives.py`, `project.py` (cross-file), `repository.py` (paths, content), `review.py`,
   `semantic.py`. Create a module only for a new family.
2. Subclass `sources/rules/primitives/base.py:Primitive` and set its class attributes:

   | Attribute         | Meaning                                                                     |
   |-------------------|-----------------------------------------------------------------------------|
   | `kind`            | Name used in `.ini` files (`snake_case`, unique)                            |
   | `layer`           | Deepest analysis needed (`sources/enums.py:Layer`)                          |
   | `parameters`      | `ArgumentSpec` tuple: name, type, default, `required`, choices, description |
   | `targets`         | Accepted `target` values (empty: none)                                      |
   | `where_keys`      | Accepted `where.*` selection keys                                           |
   | `data_keys`       | Keys the primitive puts in `Finding.data` (message placeholders)            |
   | `default_message` | Message template when the check has none                                    |

3. Implement `run(self, run: CheckRun) -> Iterator[Finding]`. Read files through `run.files`, parsed units through
   `run.units()`, parameters through `run.parameters`, selection through `run.selection` and `run.node_selected`.
   Build findings with `sources/rules/primitives/base.py:node_finding` or `token_finding`, or `Finding(...)`. Yield
   them sorted by position; a primitive is stateless (one shared instance).
4. When some parameter combinations are invalid, override `validate(self, parameters, check)` and raise
   `ValueError` with a message for the rule author; the loader turns it into a `RuleDefinitionError` with the line.
5. Register an instance in `sources/rules/primitives/registry.py:PRIMITIVES` (import it at the top of the module).
6. Write or update the rule that uses it (`add-rule.md`), and add the primitive to the catalogue of
   `devs/plans/03-rule-system.md` (section 6.3).

## 2. Files touched

| File                                             | Change                           |
|--------------------------------------------------|----------------------------------|
| `sources/rules/primitives/<module>.py`           | The `Primitive` subclass         |
| `sources/rules/primitives/registry.py`           | Import and entry in `PRIMITIVES` |
| `sources/rules/categories/<category>/<name>.ini` | A rule using it, with examples   |
| `devs/plans/03-rule-system.md`                   | Catalogue row                    |

## 3. Tests

- `tests/JT/RULES/JT_RULES_JCCS_Primitives.py` (text, token and layout primitives) or
  `tests/JT/RULES/JT_RULES_JCCS_Primitives_Extended.py` (structural ones): positive and negative cases, parameter
  validation.
- The examples of the rules using it run in `tests/JT/ENGINE/JT_ENGINE_JCCS_Examples.py`.

```bash
uv run python -m tests.JT.RULES.JT_RULES_JCCS_Primitives
uv run python -m tests.JT.ENGINE.JT_ENGINE_JCCS_Examples
```

## 4. Done when

- `make tests` passes.
- `bin/jccs rule --validate` accepts a rule using the new `kind` and rejects an invalid parameter with its line.
