# Add a primitive

Code:    sources/rules/primitives/, sources/rules/primitives/registry.py, sources/rules/primitives/base.py
Plans:   devs/plans/03-rule-system.md, devs/plans/09-performance.md, devs/plans/21-extension-registries.md
Checked: 2026-12-12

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
   | `languages`       | Languages of the rules that may use it (`*`: all); empty: layer default     |
   | `parameters`      | `ArgumentSpec` tuple: name, type, default, `required`, choices, description |
   | `targets`         | Accepted `target` values (empty: none)                                      |
   | `where_keys`      | Accepted `where.*` selection keys                                           |
   | `data_keys`       | Keys the primitive puts in `Finding.data` (message placeholders)            |
   | `default_message` | Message template when the check has none                                    |

   Leave `languages` empty unless the default of the layer is wrong: up to `Layer.TEXT` the primitive accepts every
   language, above it only `c` (`Primitive.supported_languages`). A primitive that reads tokens or the tree of
   another language names that language, and its layer MUST be one the frontend of the language provides; the
   loader refuses a rule that breaks either (`devs/docs/sources/rules.md` §5).

   A generic primitive (every language with the layer it needs, `languages = ("*",)`) reads the other languages
   through `run.language_units()` and `sources/rules/primitives/generic.py`, names kinds through the vocabulary
   (`Vocabulary.node_kinds_of`, `token_kinds_of`), lists its kind parameters in `vocabulary_parameters`, and
   overrides `required_layer` (a target that needs less), `accepted_targets` (targets on another language) and
   `check_vocabulary` (kinds given in parameters) when needed (`devs/docs/sources/rules.md` §5.4).

3. Implement `run(self, run: CheckRun) -> Iterator[Finding]`. Read files through `run.files`, parsed units through
   `run.units()`, parameters through `run.parameters`, selection through `run.selection` and `run.node_selected`.
   Build findings with `sources/rules/primitives/base.py:node_finding` or `token_finding`, or `Finding(...)`. Yield
   them sorted by position; a primitive is stateless (one shared instance).
4. A `Layer.PROJECT` primitive that reads files other than `run.files` MUST read them only through the facts
   indexes of `run.project` (`function_definitions`, `function_prototypes`, `calls`, `references`, `variables`,
   `typedefs`, `macros`, `includes`, `is_used_outside`, `callers`), never through `run.project.unit(<other path>)`.
   The result cache keys a file with `sources/analysis/project.py:ProjectContext.dependency_digest`; a read outside
   what the digest covers gives stale cached results. When the needed data is not a fact yet, add it to
   `sources/analysis/facts.py:FileFacts` and to the digest (`devs/docs/sources/analysis.md` §10).
   A primitive of an addon language that reads other files is covered by the cache only through the frontend's
   `dependency_digest(path, project)`, which `sources/engine/incremental.py:_addon_digest` adds to the file key:
   extend that digest with what the primitive reads.
5. When the findings of the primitive for one file depend on which other files are analysed in the same run, add
   its `(kind, target)` to `sources/engine/incremental.py:FILE_SET_CHECKS` so it is never cached.
6. When some parameter combinations are invalid, override `validate(self, parameters, check)` and raise
   `ValueError` with a message for the rule author; the loader turns it into a `RuleDefinitionError` with the line.
7. Register an instance in `sources/rules/primitives/registry.py:PRIMITIVES` (import it at the top of the module).
   `vanilla_primitive_registry` adds it to `PRIMITIVE_REGISTRY` under `jccs`, so rules name it `<kind>` or
   `jccs:<kind>`.
8. Write or update the rule that uses it (`add-rule.md`), and add the primitive to the catalogue of
   `devs/plans/03-rule-system.md` (section 6.3).

A new error class goes in the `sources/errors/` file of its kind (`devs/docs/sources/errors.md` §2). A module-level
constant used by more than one file goes in `sources/constants.py`, in the section of its domain; a constant used by
one file stays in that file.

## 2. Files touched

| File                                                       | Change                                                                |
|------------------------------------------------------------|-----------------------------------------------------------------------|
| `sources/rules/primitives/<module>.py`                     | The `Primitive` subclass                                              |
| `sources/rules/primitives/registry.py`                     | Import and entry in `PRIMITIVES` (feeds `PRIMITIVE_REGISTRY`)         |
| `sources/rules/sets/<set>/<category>/<name>.ini`           | A rule using it, with examples                                        |
| `devs/plans/03-rule-system.md`                             | Catalogue row                                                         |
| `sources/analysis/facts.py`, `sources/analysis/project.py` | New fact and digest entry, only for a cross-file read not covered yet |
| `sources/engine/incremental.py`                            | `FILE_SET_CHECKS` entry, only for a check that spans files            |

## 3. Tests

- `tests/JT/RULES/JT_RULES_JCCS_Primitives.py` (text, token and layout primitives) or
  `tests/JT/RULES/JT_RULES_JCCS_Primitives_Extended.py` (structural ones): positive and negative cases, parameter
  validation.
- The examples of the rules using it run in `tests/JT/ENGINE/JT_ENGINE_JCCS_Examples.py`.
- `tests/JT/RULES/JT_RULES_JCCS_Registry.py:JT_registry_vanilla_primitives` checks the registry against `PRIMITIVES`;
  a primitive with its own `languages` gets a case in `tests/JT/RULES/JT_RULES_JCCS_PrimitiveLanguages.py`.
- A cross-file primitive: a case in `tests/JT/ENGINE/JT_ENGINE_JCCS_Incremental.py` where another file changes the
  finding (as `JT_incremental_new_caller`), so that a cached run and an uncached run are compared.

```bash
uv run python -m tests.JT.RULES.JT_RULES_JCCS_Primitives
uv run python -m tests.JT.ENGINE.JT_ENGINE_JCCS_Examples
```

## 4. Done when

- `make tests` passes.
- A warm `bin/jccs check` (second run, result cache on) gives the same report as `bin/jccs check --no-cache`.
- `bin/jccs rule --validate` accepts a rule using the new `kind` and rejects an invalid parameter with its line.
