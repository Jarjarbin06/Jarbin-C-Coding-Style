# rules

Code:    sources/rules/
Plans:   devs/plans/03-rule-system.md, devs/plans/01-core-architecture.md, devs/plans/15-explanations.md
Checked: 2026-12-07

Rule definitions: the `.ini` rule format, its loader, the rule catalog and the check primitives that rules run.

## 1. Responsibility

`sources/rules/` turns rule files into immutable `RuleDefinition` objects, gathers them in a `RuleCatalog`, and
provides the primitives (check implementations) that a check names in `kind =`. It does not decide which rules run
nor bind them to a project config: that is `sources/engine/plan.py`.

Dependencies today:

| Allowed by plan 01         | Used                                                                                   |
|----------------------------|----------------------------------------------------------------------------------------|
| `analysis` (types)         | primitives read `ProjectContext`, `CUnit`, `Token`, `Node`                             |
| `diagnostics`              | not imported: primitives return `Finding`, the engine builds diagnostics               |
| `enums`, `errors`, `utils` | `sources/enums.py`, `sources/errors/config.py`, `usage.py`, `sources/utils/globs.py`   |
| `constants`                | `sources/constants.py` (`BUILTIN_RULES_DIRECTORY`, `FIX_KINDS`, `RESERVED_KINDS`, ...) |

- MUST NOT import `engine`, `outputs`, `cli`, `subcommands`, `fixers`.
- Imports outside the plan 01 table: `sources/configs/ini.py:parse_ini` (rule files use the strict INI reader).
  `fix.kind` is validated against `sources/constants.py:FIX_KINDS`, so `rules` does not import `fixers`.
- `sources/constants.py` imports `arguments.py`: `arguments.py` MUST NOT import `sources/constants.py`.

## 2. Files

| File             | Holds                                                                                           |
|------------------|-------------------------------------------------------------------------------------------------|
| `arguments.py`   | `ArgumentSpec` (typed rule arguments, coercion), `TemplateValue`, reference helpers             |
| `definition.py`  | `RuleDefinition`, `CheckDefinition`, `Selection`, `ExampleDefinition`, `EpitechInfo`            |
| `loader.py`      | `RuleFileReader` (schema 2 and 3 reader), `load_rule_file`, `load_rule_text`, `bind_parameters` |
| `catalog.py`     | `RuleCatalog` (load, ID/alias lookup, selector resolution)                                      |
| `template.py`    | `RULE_SKELETON`, `render_rule_skeleton` (used by `jccs rule --create`)                          |
| `data/verbs.txt` | English verbs, word set of `functions/naming_functions` (`C-F2`)                                |
| `primitives/`    | `Primitive` base class, `CheckRun`, `Finding`, registry and every primitive (section 5)         |
| `categories/`    | Built-in rule files, one folder per category (section 6)                                        |

## 3. Data flow

```text
sources/rules/categories/<category>/<name>.ini      (and custom rule directories)
  -> rules/catalog.py:RuleCatalog.load
  -> rules/loader.py:load_rule_file -> RuleFileReader.read
       configs/ini.py:parse_ini                  strict INI, code lines with "|"
       rules/arguments.py:ArgumentSpec.coerce    argument defaults
       rules/primitives/registry.py:PRIMITIVES   kind, targets, where keys, parameters checked
  -> rules/definition.py:RuleDefinition          immutable
  -> rules/catalog.py:RuleCatalog                IDs, aliases, selectors

engine/plan.py:build_plan
  -> rules/loader.py:bind_parameters             literals + @argument references + primitive defaults
  -> engine/runner.py:run_plan
  -> rules/primitives/<file>.py:<Primitive>.run(CheckRun) -> Finding
```

## 4. Definitions, loader and catalog

### 4.1 Rule file schema

The loader reads the schemas of `sources/constants.py:SUPPORTED_RULE_SCHEMAS` (`2` and `3`); new files are written
with `RULE_SCHEMA_VERSION` (`3`). Schema 3 adds one key, `[rule] advice`: `RULE_KEY_SCHEMAS` maps it to the first
schema that accepts it, and the loader refuses it in a schema 2 file (`The key 'advice' needs schema 3.`, hint
`Set 'schema = 3'.`). Any other schema value is refused with the list of readable schemas. Sections:

| Section                      | Content                                                                                       |
|------------------------------|-----------------------------------------------------------------------------------------------|
| `[rule]`                     | `schema`, `id` (= `<category>/<name>` of the path), metadata, severity                        |
| `[epitech]`                  | `ref` (display code, e.g. `C-F4`), `version`, `banana`, `manual_part`                         |
| `[argument:<name>]`          | Typed, user-tunable values (`type`, `default`, `min`, `max`, ...)                             |
| `[check:<id>]`               | `kind` (primitive), selection (`target`, `where.*`), parameters, `message`, `fix`, `fix.kind` |
| `[example:<id>]`             | `kind` (good or bad), `expect` (path:line:column:check)                                       |
| `[example:<id>:file:<path>]` | `code` (code lines prefixed with `\|`) or `fixture` (byte-exact file)                         |

Allowed keys are listed in `sources/rules/loader.py:RULE_KEYS`, `EPITECH_KEYS`, `ARGUMENT_KEYS`,
`CHECK_GENERIC_KEYS`, `WHERE_KEYS`, `EXAMPLE_KEYS`, `EXAMPLE_FILE_KEYS`. Every other key is an error with a
suggestion (`sources/rules/loader.py:_suggest`). The full field reference is plan 03 §5.

Explanation keys of `[rule]`, read into `RuleDefinition` and shown by `jccs explain` (`devs/docs/sources/explain.md`):

| Key         | Field       | Use                                                                                    |
|-------------|-------------|----------------------------------------------------------------------------------------|
| `rationale` | `rationale` | Why the rule exists; `Why` of `explain`, `why:` lead of `check --explain`, SARIF, html |
| `advice`    | `advice`    | Manual fix advice (schema 3); printed after the safe-fix line in the `Fix` section     |
| `docs_url`  | `docs_url`  | Documentation link; else `explain` links the generated reference page                  |

Both texts MAY span continuation lines; the strict INI reader drops blank lines, so a value is one paragraph.
Authoring rules for built-in rules are in `devs/docs/howto/add-rule.md` §1 and plan 15 §11.

### 4.2 Arguments and parameters

- Argument types: `sources/enums.py:ArgumentType` (`int`, `float`, `bool`, `str`, `enum`, `regex`, `list`, `glob`,
  `path`, `template`, `word_set`). Coercion and range checks: `sources/rules/arguments.py:ArgumentSpec.coerce`.
- A `word_set` value `file:<relative path>` reads one word per line from a file next to the rule
  (`sources/rules/arguments.py:WORD_SET_FILE_PREFIX`).
- A check parameter `@name` references argument `name`; type compatibility is checked at load time
  (`sources/rules/arguments.py:types_compatible`) and the value is adapted at bind time
  (`sources/rules/arguments.py:adapt_reference_value`).
- `sources/rules/loader.py:bind_parameters` builds the final parameter mapping and calls `Primitive.validate`.

### 4.3 Checks performed when loading

`sources/rules/loader.py:RuleFileReader` refuses, with file and line:

- an `id` that does not match the file location, an unknown section or key, a wrong schema;
- an unknown `kind` (or a reserved one: `sources/constants.py:RESERVED_KINDS`);
- a `target` or `where.*` key the primitive does not accept, an unknown message placeholder
  (`sources/constants.py:STANDARD_PLACEHOLDERS` plus the primitive's `data_keys` and the arguments);
- a manual check whose kind is not `manual_review`;
- `fix` without `fix.kind`, or a `fix.kind` not in `sources/constants.py:FIX_KINDS` (with a suggestion);
- a `stable` rule without at least one good and one bad example.

### 4.4 Catalog

`sources/rules/catalog.py:RuleCatalog.load` loads the built-in rules (`BUILTIN_RULES_DIRECTORY`) and the custom rule
directories given to it. The constructor refuses a rule ID defined twice, a custom rule that reuses a built-in rule
name (plan 03, RULE-10), and a selector (alias or code) used by two rules.

Selectors accepted by `RuleCatalog.resolve`: `*`, `<category>`, `<category>/*`, `<category>/<name>`, an alias such as
`C-L1`, and `<rule>:<check>` for one check. Unknown selectors raise `UnknownSelectorError` with suggestions.

### 4.5 Rule skeleton

`sources/rules/template.py:render_rule_skeleton` returns a complete, valid rule file with every field present and
`status = preview` (no examples required), at schema `RULE_SCHEMA_VERSION` (3) with empty `rationale` and
`advice` keys. `jccs rule --create` writes it.

## 5. Primitives

`sources/rules/primitives/base.py:Primitive` is the base class. A primitive declares, as class variables: `kind`,
`layer` (`sources/enums.py:Layer`, the deepest analysis it needs), `parameters` (`ArgumentSpec` tuple), `targets`,
`where_keys`, `data_keys`, `default_message`; it implements `run(CheckRun) -> Iterator[Finding]` and MAY override
`validate`. Instances are stateless; one instance per kind lives in `PRIMITIVES`.

Helpers shared by primitives: `sources/rules/primitives/base.py:node_finding`, `token_finding`,
`CheckRun.units`, `CheckRun.node_selected`, `CheckRun.token_selected`, and the gap and line helpers of
`sources/rules/primitives/layout.py` (`gap_before`, `gap_after`, `starts_line`, `ends_line`, `next_code`,
`previous_code`).

### 5.1 Catalogue

| `kind`              | Layer      | Checks                                                      | Main parameters                     | File             |
|---------------------|------------|-------------------------------------------------------------|-------------------------------------|------------------|
| `path_pattern`      | repository | Forbidden file paths (globs)                                | `patterns`                          | `repository.py`  |
| `content_sniff`     | repository | Compiled binaries, C code in a non-C file                   | `formats`                           | `repository.py`  |
| `text_regex`        | text       | Regex on bytes, text or lines, forbidden or required        | `on`, `pattern`, `mode`, `anchor`   | `text.py`        |
| `line_metric`       | text       | Line length (visual columns)                                | `measure`, `tab_width`, `max`       | `text.py`        |
| `blank_lines`       | syntax     | Blank lines at file start/end, between functions, in bodies | `region`, `exact`, `min`, `max`     | `text.py`        |
| `token_forbid`      | tokens     | Forbidden token kinds or texts                              | `kinds`, `values`                   | `tokens.py`      |
| `directive`         | tokens     | Preprocessor directive operands, continuations, bodies      | `names`, `operand_pattern`, ...     | `directives.py`  |
| `include_guard`     | tokens     | `#ifndef`/`#define`/`#endif` guard of headers               | -                                   | `directives.py`  |
| `node_metric`       | syntax     | Measures of syntax items (body lines, parameters, fields)   | `measure`, `min`, `max`             | `syntax.py`      |
| `manual_review`     | syntax     | One review item per target, with a question                 | `question`, `variadic_only`         | `review.py`      |
| `nesting_depth`     | syntax     | Depth of nested control structures                          | `counted`, `max`                    | `structure.py`   |
| `top_level_items`   | syntax     | Allowed or forbidden top-level items per file kind          | `forbidden`                         | `structure.py`   |
| `global_mutability` | syntax     | Non-constant globals (and static locals)                    | `include_static_locals`             | `structure.py`   |
| `spacing`           | syntax     | Whitespace around tokens, per spacing class (C-L3, C-V3)    | `classes`                           | `spacing.py`     |
| `brace_placement`   | syntax     | Position of curly brackets                                  | `check_open`, `check_close`         | `braces.py`      |
| `indentation`       | syntax     | Tabs, whole levels, block levels, directive depth           | `mode`, `unit`                      | `indentation.py` |
| `naming`            | syntax     | Case of identifiers and paths, required or forbidden words  | `case.<class>`, `require_word`, ... | `naming.py`      |
| `literal_usage`     | syntax     | Number literals outside an allowlist (heuristic)            | `allowed`                           | `semantic.py`    |
| `type_accuracy`     | syntax     | Sizes held in plain integer types (heuristic)               | -                                   | `semantic.py`    |
| `node_forbid`       | project    | Syntax nodes matching a structural pattern                  | `node`, `pattern.*`, `location`     | `structure.py`   |
| `symbol_linkage`    | project    | Non-static symbols used by no other file (heuristic)        | `symbol_kinds`, `exempt`            | `project.py`     |
| `const_correctness` | project    | Pointer parameters whose data is never modified (heuristic) | -                                   | `semantic.py`    |

The complete parameter list of a primitive is its `parameters` class variable; `jccs rule --show <category> <rule>`
prints the parameters a rule uses. `node_forbid` patterns and spacing classes are specified in plan 03 §6.4-6.5.

### 5.2 Cross-file reads

`Layer.PROJECT` primitives read the other files of the project through the facts indexes of `ProjectContext`
(`devs/docs/sources/analysis.md` §9), never through the unit of another file:

| Primitive           | Reads                                                                                                |
|---------------------|------------------------------------------------------------------------------------------------------|
| `symbol_linkage`    | `ProjectContext.is_used_outside` (`references` index)                                                |
| `const_correctness` | `semantic.py:_escapes`: `function_prototypes` and `function_definitions`, `ParameterFact.qualifiers` |
| `node_forbid`       | `structure.py:_record_by_copy`: `typedefs`, `TypedefFact.record_kind`                                |

The result cache keys each file with `ProjectContext.dependency_digest` (`devs/docs/sources/engine.md` §3.8). A
primitive that reads another file outside the facts, or a fact the digest does not cover, gets stale cached results.

## 6. Built-in rule files

`sources/rules/categories/<category>/<name>.ini`, one file per rule, `<category>` and `<name>` in snake_case
(`sources/constants.py:IDENTIFIER_PATTERN`). The nine category folders are the sections of the
Epitech C Coding Style plus `extensions/`. The rule-by-rule matrix (codes, checks, detection, fixes) is maintained
in devs/plans/03-rule-system.md §4 and §4.1; it is not copied here.

- Byte-exact example contents (binaries, files without a final line break) are files next to the rule, referenced
  by `fixture = <relative path>`; today `files_organization/fixtures/program` (an ELF file for `C-O1`).
- Word lists are shared through `sources/rules/data/` and referenced with `file:../../data/<file>`.
- Every built-in rule file is schema 3 and sets `rationale` and `advice` (`JT_RULES_JCCS_Rationales`).
- Every example of every built-in rule runs in `JT_ENGINE_JCCS_Examples` and in `jccs test`
  (`selftest/rules/...`), including the fix verification of `sources/engine/examples.py:_fix_problems`.

## 7. Extension points

| To add           | Where                                                                  | Recipe                             |
|------------------|------------------------------------------------------------------------|------------------------------------|
| A rule           | `sources/rules/categories/<category>/<name>.ini`                       | `devs/docs/howto/add-rule.md`      |
| A primitive      | `sources/rules/primitives/<file>.py` and `PRIMITIVES` in `registry.py` | `devs/docs/howto/add-primitive.md` |
| An argument type | `sources/enums.py:ArgumentType` and `ArgumentSpec._coerce_scalar`      | -                                  |
| A fix on a check | `fix = safe` and `fix.kind` in the check, fixer in `sources/fixers/`   | `devs/docs/howto/add-fixer.md`     |

## 8. Invariants and limits

INVARIANT: a rule ID always equals `<category>/<name>` of its file path (`sources/rules/loader.py:RuleFileReader.read`).
INVARIANT: every `kind` of a loaded check is a key of `PRIMITIVES`
(`sources/rules/loader.py:RuleFileReader._read_checks`).
INVARIANT: every `fix.kind` is in `FIX_KINDS`, and `FIX_KINDS` equals the fixer registry (`JT_FIXERS_JCCS_Fixers`).
INVARIANT: primitives never build diagnostics; they yield `Finding` objects
(`sources/rules/primitives/base.py:Finding`).
INVARIANT: every built-in rule example passes, findings and fixes (`JT_ENGINE_JCCS_Examples`).
INVARIANT: every built-in rule has a rationale and an advice that pass the authoring rules of plan 15 §11
(`JT_RULES_JCCS_Rationales`).
INVARIANT: `advice` is refused in a schema 2 file (`JT_RULES_JCCS_Loader:JT_loader_rule_schemas`).
LIMIT:     `kind = python` and `kind = plugin` are reserved and refused (`RESERVED_KINDS`); no Python entry points.
LIMIT:     the `layer` of a primitive is declared, not enforced: a primitive can read any part of the project context.
INVARIANT: a primitive reads files other than those of its `CheckRun` only through `ProjectContext` facts covered by
`dependency_digest` (`JT_facts_only_context_diagnostics`, `JT_ENGINE_JCCS_Incremental`).
LIMIT:     `rules/loader.py` imports `configs/ini.py`, which plan 01 forbids (`rules` MUST NOT depend on `configs`).
