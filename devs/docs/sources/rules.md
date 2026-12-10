# rules

Code:    sources/rules/
Plans:   devs/plans/03-rule-system.md, devs/plans/01-core-architecture.md, devs/plans/15-explanations.md,
         devs/plans/17-terminal-ui.md, devs/plans/22-rulesets.md, devs/plans/ui/06-rules-and-explain.md
Checked: 2026-12-10

Rule definitions: the rulesets, the `.ini` rule format, its loader, the rule catalog, the check primitives that rules
run, and the JSON views and validation of rules shared by `jccs rule` and `jccs ui`.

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

- MUST NOT import `outputs`, `cli`, `subcommands`, `fixers`. Only `validation.py` imports `engine`
  (`sources/engine/examples.py:run_rule_examples`, section 4.8).
- Imports outside the plan 01 table: `sources/configs/ini.py:parse_ini` (rule files use the strict INI reader),
  `sources/configs/custom_rules.py:read_rule_file`, `rule_id_of` (`validation.py`).
  `fix.kind` is validated against `sources/constants.py:FIX_KINDS`, so `rules` does not import `fixers`.
- `sources/constants.py` imports `arguments.py`: `arguments.py` MUST NOT import `sources/constants.py`.

## 2. Files

| File             | Holds                                                                                           |
|------------------|-------------------------------------------------------------------------------------------------|
| `arguments.py`   | `ArgumentSpec` (typed rule arguments, coercion), `TemplateValue`, reference helpers             |
| `rulesets.py`    | `Ruleset`, `StandardInfo`, `RulesetRegistry`, `RulesetSelection`, `parse_ruleset_values`         |
| `definition.py`  | `RuleDefinition`, `CheckDefinition`, `Selection`, `ExampleDefinition`, `EpitechInfo`            |
| `loader.py`      | `RuleFileReader` (schema 2 to 4 reader), `load_rule_file`, `load_rule_text`, `bind_parameters`  |
| `catalog.py`     | `RuleCatalog` (load, ID/code lookup, selector resolution), `rule_in_scope`, `matches_keyword`   |
| `template.py`    | `RULE_SKELETON`, `render_rule_skeleton` (used by `jccs rule --create`)                          |
| `payload.py`     | `RuleState`, `rule_object`, `render_rules_json`, `render_rule_json`, `argument_text`            |
| `validation.py`  | `RuleValidation`, `validate_rule_file`, `validate_rule_text`, `run_validation_examples`         |
| `data/verbs.txt` | English verbs, word set of `jccs:epitech/functions/naming_functions` (`C-F2`)                   |
| `primitives/`    | Base class, `CheckRun`, `Finding`, registry, every primitive and `node_fields` (section 5)      |
| `sets/<set>/`    | Built-in rulesets: `ruleset.ini` and one folder per category (section 6)                        |

## 3. Data flow

```text
sources/rules/sets/<set>/ruleset.ini
  -> rules/rulesets.py:load_ruleset               Ruleset (package jccs), RulesetRegistry
sources/rules/sets/<set>/<category>/<name>.ini      (and custom rule directories, package project)
  -> rules/catalog.py:RuleCatalog.load            built-in sets loaded once per process (_builtin_rules)
  -> rules/loader.py:load_rule_file -> RuleFileReader.read     qualified ID from package and set
       configs/ini.py:parse_ini                  strict INI, code lines with "|"
       rules/arguments.py:ArgumentSpec.coerce    argument defaults
       rules/primitives/registry.py:PRIMITIVES   kind, targets, where keys, parameters checked
  -> rules/definition.py:RuleDefinition          immutable
  -> rules/catalog.py:RuleCatalog                IDs, aliases, selectors

engine/plan.py:build_plan
  -> engine/plan.py:config_rulesets              [rulesets] (+ --ruleset) -> RulesetSelection
  -> rules/catalog.py:rule_in_scope              rules of the selected sets, custom rules
  -> rules/loader.py:bind_parameters             literals + @argument references + primitive defaults
  -> engine/runner.py:run_plan
  -> rules/primitives/<file>.py:<Primitive>.run(CheckRun) -> Finding
```

## 4. Definitions, loader and catalog

### 4.1 Rule file schema

The loader reads the schemas of `sources/constants.py:SUPPORTED_RULE_SCHEMAS` (`2`, `3` and `4`); new files are
written with `RULE_SCHEMA_VERSION` (`4`). Schema 3 adds `[rule] advice`; schema 4 adds `[rule] rulesets` and the
`[standard]` section. `RULE_KEY_SCHEMAS` and `RULE_SECTION_SCHEMAS` map them to the first schema that accepts them, and
the loader refuses them in an older file (`The key 'advice' needs schema 3.`, hint `Set 'schema = 4'.`). Any other
schema value is refused with the list of readable schemas. Every built-in rule file is schema 4
(`JT_RULES_JCCS_Rationales` requires the current schema). Sections:

| Section                      | Content                                                                                       |
|------------------------------|-----------------------------------------------------------------------------------------------|
| `[rule]`                     | `schema`, `id` (= `<category>/<name>` of the path), metadata, severity, `rulesets` (custom)   |
| `[standard]`                 | `ref`: section of the guide of the set (schema 4, `rulesets.py:read_standard`)                |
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
- `rulesets` in a rule that is not a custom rule (`package` other than `project`);
- an unknown `kind` (or a reserved one: `sources/constants.py:RESERVED_KINDS`);
- a `target` or `where.*` key the primitive does not accept, an unknown message placeholder
  (`sources/constants.py:STANDARD_PLACEHOLDERS` plus the primitive's `data_keys` and the arguments);
- a manual check whose kind is not `manual_review`;
- `fix` without `fix.kind`, or a `fix.kind` not in `sources/constants.py:FIX_KINDS` (with a suggestion);
- a `stable` rule without at least one good and one bad example.

### 4.4 Rulesets and identity

Plan 22. A ruleset (`sources/rules/rulesets.py:Ruleset`) is a folder `sources/rules/sets/<set>/` with a
`ruleset.ini`: `[ruleset]` `name` (= folder), `language` (a key of `sources/constants.py:LANGUAGE_FILE_KINDS`),
`title`, `summary`, `code_prefix`, `default`, `silent`, and `[standard]` `name`, `version`, `url`.
`load_ruleset` refuses an unknown section or key, a name that differs from the folder, an unknown language and a
missing prefix. `RulesetRegistry` refuses two sets with one qualified name, two sets of a language with one prefix and
two default sets of a language.

| Set       | Prefix | Default | Rules | Guide                     |
|-----------|--------|---------|-------|---------------------------|
| `epitech` | `C-`   | yes     | 42    | Epitech C Coding Style v8 |
| `linux`   | `LNX-` | no      | 32    | Linux kernel coding style |
| `gnu`     | `GNU-` | no      | 49    | GNU Coding Standards      |

The three sets are complete (plan 22 §10); their `silent` lists are empty.

A rule's identity comes from where it is loaded (`RuleFileReader.read(category, name, builtin, package, ruleset,
language)`):

| Field / property | Rule of a set                          | Custom rule                  |
|------------------|----------------------------------------|------------------------------|
| `id`             | `jccs:<set>/<category>/<name>`         | `project:<category>/<name>`  |
| `package`        | `jccs` (`BUILTIN_PACKAGE`)             | `project` (`PROJECT_PACKAGE`) |
| `ruleset`        | `<set>`                                | None                         |
| `qualified_set`  | `jccs:<set>`                           | None                         |
| `local_id`       | `<category>/<name>` (the `id` key)     | `<category>/<name>`          |
| `custom`         | False                                  | True                         |
| `code`           | `code`, else `[epitech] ref`, else `id` | same                        |

`RulesetSelection` (`sets`: qualified set per language; `non_default`: the entries that are not the language default)
is the set of each language for one run, built by `RulesetRegistry.selection(chosen)` from the defaults and the
chosen sets. `parse_ruleset_values` reads `<set>`, `<language>=<set>` and qualified names (`--ruleset`, `[rulesets]`)
and returns the problems as (message, hint).

### 4.5 Catalog

`sources/rules/catalog.py:RuleCatalog.load` loads the rules of every built-in set (once per process,
`_builtin_rules`, `lru_cache`) and the custom rule directories given to it. The constructor refuses:

- a rule ID defined twice;
- a code of a set rule that does not start with the prefix of its set, an explicit code of a custom rule that does not
  start with `custom_prefix` (`[rules] custom_prefix`, `PRJ-` by default) (`_check_code`);
- a code used by two rules of one language;
- a selector (code, Epitech reference, alias) used by two rules, except a custom rule whose alias is the code of a set
  rule (`_shared_alias`, the copy of `rule --duplicate`, SET-14): that selector then resolves to both, set rule first.

`rule_in_scope(rule, selection)` is the default activity: a rule of a selected set, or a custom rule whose `rulesets`
restriction is empty or names a selected set. `in_scope(selection)` lists them.

Selectors accepted by `RuleCatalog.resolve(selector, source=, selection=)` (plan 22 §4):

| Selector                                | Resolves to                                           |
|-----------------------------------------|-------------------------------------------------------|
| `*`                                     | `in_scope(selection)`                                 |
| `<package>:*`, `<package>:<set>/*`      | every rule of the package, of the set                 |
| `<package>:<set>/<category>[/*]`        | the rules of a category of a set                      |
| `project:<category>[/*]`                | the custom rules of a category                        |
| `<package>:<set>/<category>/<name>`     | one rule                                              |
| code or alias (`C-F4`)                  | its owners (`owners`)                                 |
| code pattern (`C-F*`, fnmatch)          | every rule with a matching code or alias              |
| any one-rule form + `:<check>`          | one check                                             |

A 2.x form (`<category>`, `<category>/*`, `<category>/<name>[:check]`) raises
`sources/errors/config.py:BareRuleIdError` with the qualified suggestion, ranked by `rule_in_scope` (`_refuse_bare`);
anything else unknown raises `UnknownSelectorError` with close matches. `get(ref, selection=)` returns one rule by
qualified ID, code or alias (the set rule for a shared code). `categories` stays the sorted bare category names of
every set.

`sources/rules/catalog.py:matches_keyword(rule, keyword)` is the filter of `rule --search` and of the search of the
Rules tab of `jccs ui`: a case-insensitive substring of the selectors (qualified ID, code, Epitech reference,
aliases), the title, the summary or a tag.

### 4.6 Rule skeleton

`sources/rules/template.py:render_rule_skeleton` returns a complete, valid rule file with every field present and
`status = preview` (no examples required), at schema `RULE_SCHEMA_VERSION` (4) with empty `rationale`, `advice`,
`rulesets` and `[standard] ref` keys. `jccs rule --create` writes it.

### 4.7 JSON views

`sources/rules/payload.py` holds the JSON documents of `rule --list --json`, `--search --json` and `--show --json`,
moved out of `sources/subcommands/rule/render.py` so that the UI copies the same bytes (plan ui/06 UIR-18).
`RuleState` pairs a `RuleDefinition` with its activity in the project and its configured raw values; it is built by
`sources/configs/rule_settings.py:rule_states`. `rule_object(state, detailed)` gives the object of one rule (checks,
examples and texts only when `detailed`); `render_rules_json` and `render_rule_json` wrap it with
`RULE_JSON_SCHEMA_VERSION` (`2`: `package`, `ruleset`, `language`, `selected`, and with `detailed` `rulesets` and
`standard`). `RuleState.selected` is False for a rule outside the selected sets (`rule --list` shows `not selected`). `argument_text` writes an argument value as an INI file would.
`sources/subcommands/rule/render.py` re-exports these names (`__all__`).

### 4.8 Validation

`sources/rules/validation.py` holds `rule --validate` (plan ui/06 §8.5). A `RuleValidation` keeps the path, the loaded
rule (or None), the problems (`line`, `message`, `hint`, in the order the command prints them), the notes (remarks
that never make the rule invalid) and the example counts; `payload()` is the object of `rule --validate --json`
(`schema_version` 1, `problems` and `notes`).

| Function                                    | Input                                   | Steps                                          |
|---------------------------------------------|-----------------------------------------|------------------------------------------------|
| `validate_rule_file(path)`                  | A rule file                             | `_validate` with `read_rule_file`, examples    |
| `validate_rule_text(text, path, examples=)` | An unsaved text to be written at `path` | `_validate` with `rule_id_of`, examples if set |
| `run_validation_examples(result)`           | A result whose rule loaded              | Runs the examples once                         |

`_validate` runs, in order:

| Step                | Function            | Problems (invalid)                                               | Notes (valid)                                       |
|---------------------|---------------------|------------------------------------------------------------------|-----------------------------------------------------|
| Origin              | `_origin`           | the configuration of the project does not load                   | -                                                   |
| Location            | `_check_location`   | file name, extension; folder when the file is where jccs loads it | outside the rules directory; no project around it   |
| Load                | `_load`             | every load error (section 4.3); stops here                       | -                                                   |
| Catalog             | `_catalog`          | code prefix (set or `custom_prefix`), ID used by another file, code or selector clash | another project rule file does not load |
| References          | `_check_references` | unknown or self `supersedes`, `conflicts_with`, `deprecated_by`; unknown `rulesets`; invalid `requires_jccs` | `deprecated_by` without `deprecated` status; `requires_jccs` not met |
| Binding             | `_check_binding`    | a check that `build_plan` cannot bind with the default arguments | -                                                   |
| Project             | `_check_project`    | invalid `[rule:<id>]` value; the project plan fails with the rule | the rule does not run: rulesets, preview, turned off |
| Contents            | `_check_contents`   | -                                                                | unused argument, no example, no summary, no rationale |
| Examples            | `_run_examples`     | one per failing expectation; an exception of the runner          | skipped when a problem was found before             |

- The origin decides the identity: a file under `sources/rules/sets/<set>/<category>/` loads as a rule of that set;
  any other file as a custom rule of the project found by `find_project_root` from its folder.
- Binding, project and examples run only when no problem was found before, so that one mistake gives one message.
- The rule editor of `jccs ui` validates its buffer with `validate_rule_text` in a job (`sources/ui/backend/rules.py`);
  a save checks only that the text loads (`examples=False`) before writing it. The UI shows the notes too
  (`Validation.notes`, `note_lines`).
- `run_validation_examples` has no caller in `sources/`.
- An unreadable file raises `ProjectEnvironmentError` from `validate_rule_file`; nothing is written.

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

Primitives added with the `linux` and `gnu` sets (plan 22 §10):

| `kind`                 | Layer   | Checks                                                      | Main parameters                 | File              |
|------------------------|---------|-------------------------------------------------------------|---------------------------------|-------------------|
| `asm_template`         | tokens  | Inline assembly templates: one instruction per string, size | `aspect`, `max`                 | `constructs.py`   |
| `block_comment`        | tokens  | Layout of multi-line block comments                         | `parts`                         | `constructs.py`   |
| `bool_value`           | syntax  | Values given to boolean objects, boolean fields             | `aspect`, `type_names`          | `constructs.py`   |
| `brace_usage`          | syntax  | Braces around control statement bodies (needed, unneeded)   | `aspect`                        | `constructs.py`   |
| `column_one`           | syntax  | Tokens in column one, or not, around definitions            | `items`                         | `columns.py`      |
| `conditional_block`    | syntax  | Conditional directives in functions, `#endif` comments      | `aspect`, `max_lines`           | `preprocessor.py` |
| `conditional_comments` | tokens  | Comments of `#else` and `#endif`, their sense               | `mode`, `short_lines`           | `comments.py`     |
| `export_placement`     | syntax  | Export macro calls right after their function               | `macros`                        | `constructs.py`   |
| `freed_block_use`      | syntax  | Reads of a block after it is freed (heuristic)              | `functions`                     | `results.py`      |
| `header_comment`       | syntax  | Header comment first, naming the file                       | `mode`                          | `comments.py`     |
| `macro_shape`          | tokens  | Shape of macro bodies                                       | `aspect`                        | `preprocessor.py` |
| `pointer_integer_cast` | syntax  | Casts of a pointer to an integer type                       | `allowed`                       | `casts.py`        |
| `preceding_comment`    | syntax  | Items that need a comment of their own before them          | `items`                         | `comments.py`     |
| `prototype_form`       | syntax  | Form of prototypes: `extern`, parameter names               | `aspect`                        | `constructs.py`   |
| `result_checked`       | syntax  | Results of named functions that are never checked           | `functions`                     | `results.py`      |
| `sentence_start`       | tokens  | Comment sentences starting with a lower-case word           | -                               | `comments.py`     |
| `shadowing`            | project | Locals and parameters that shadow a global                  | -                               | `scopes.py`       |
| `specifier_body`       | syntax  | Body size of functions with a specifier                     | `specifier`, `max`              | `constructs.py`   |
| `split_string`         | syntax  | String literals broken across lines                         | -                               | `constructs.py`   |
| `static_written`       | syntax  | Initialised static variables written later                  | -                               | `scopes.py`       |
| `tab_indentation`      | syntax  | Tab indentation: spaces, levels, depth                      | `mode`, `tab_width`, `max`      | `tabs.py`         |
| `token_gap`            | syntax  | Whitespace on each side of chosen tokens or operators       | `values`, `node`, `before`, ... | `constructs.py`   |
| `token_regex`          | syntax  | Regex inside comment, string, char or whitespace tokens     | `kinds`, `pattern`              | `comments.py`     |
| `typedef_kind`         | syntax  | Typedefs of the given kinds                                 | `kinds`                         | `constructs.py`   |

The complete parameter list of a primitive is its `parameters` class variable; `jccs rule --show <rule>` prints
the parameters a rule uses. `node_forbid` patterns and spacing classes are specified in plan 03 §7.4-7.5.

### 5.2 Parameters added for the linux and gnu sets

The defaults keep the behaviour of the `epitech` rules:

| Primitive         | Parameter or value              | Effect                                                                 | Used by |
|-------------------|---------------------------------|------------------------------------------------------------------------|---------|
| `spacing`         | `classes`: `space_before_paren` | One space between a function name and its bracket (calls, declarators) | GNU-L4  |
| `spacing`         | `classes`: `operator_break`     | A binary, logical, assignment or ternary operator does not end a line  | GNU-L5  |
| `brace_placement` | `open_line` (`end`, `own`)      | `own`: opening brackets of blocks and records alone on their line      | GNU-L3  |
| `brace_placement` | `cuddle` (bool, true)           | false: a closing bracket stays alone before `else` / `while`           | GNU-L3  |
| `indentation`     | `brace_levels` (int, 0)         | `block` mode: extra levels of the brackets of a control statement body | GNU-L2  |
| `indentation`     | `split_heads` (bool, false)     | `block` mode: a function name or record bracket starting its line      | GNU-L2  |

Virtual fields of `node_forbid` `pattern.fields` (`sources/rules/primitives/structure.py:VIRTUAL_FIELDS`), computed
by `sources/rules/primitives/node_fields.py`:

| Virtual field               | Value                                                | Function                                   |
|-----------------------------|------------------------------------------------------|--------------------------------------------|
| `has_else`                  | the `if` statement has an `else` branch              | `structure.py:VIRTUAL_FIELDS`              |
| `if_branch`                 | `then`, `else` or empty: branch of the parent `if`   | `node_fields.py:if_branch`                 |
| `split_else_if`             | an `else if` whose `if` is not on the line of `else` | `node_fields.py:split_else_if`             |
| `condition_of`              | kind of the statement whose condition holds the node | `node_fields.py:condition_of`              |
| `line_count`                | number of lines the node spans                       | `node_fields.py:line_count`                |
| `defines_struct_tag`        | the type defines a named structure with a body       | `node_fields.py:defines_struct_tag`        |
| `declares_function`         | a declarator of the declaration is a function        | `node_fields.py:declares_function`         |
| `after_function_definition` | a file-scope item after a function definition        | `node_fields.py:after_function_definition` |
| `has_type`                  | the specifiers name a type (no implicit `int`)       | `node_fields.py:has_type`                  |

### 5.3 Cross-file reads

`Layer.PROJECT` primitives read the other files of the project through the facts indexes of `ProjectContext`
(`devs/docs/sources/analysis.md` §9), never through the unit of another file:

| Primitive           | Reads                                                                                                |
|---------------------|------------------------------------------------------------------------------------------------------|
| `symbol_linkage`    | `ProjectContext.is_used_outside` (`references` index)                                                |
| `const_correctness` | `semantic.py:_escapes`: `function_prototypes` and `function_definitions`, `ParameterFact.qualifiers` |
| `node_forbid`       | `structure.py:_record_by_copy`: `typedefs`, `TypedefFact.record_kind`                                |
| `shadowing`         | `scopes.py:_global_names`: `function_definitions`, `function_prototypes`, `variables`                |

The result cache keys each file with `ProjectContext.dependency_digest` (`devs/docs/sources/engine.md` §3.8). A
primitive that reads another file outside the facts, or a fact the digest does not cover, gets stale cached results.

## 6. Built-in rule files

`sources/rules/sets/<set>/<category>/<name>.ini`, one file per rule, `<category>` and `<name>` in snake_case
(`sources/constants.py:IDENTIFIER_PATTERN`), next to the `ruleset.ini` of the set (section 4.4). The nine category
folders of `epitech` are the sections of the Epitech C Coding Style plus `extensions/`; `linux` and `gnu` use the
same category names (plan 22, SET-15). The rule-by-rule matrix of `epitech` (codes, checks, detection, fixes) is
maintained in devs/plans/03-rule-system.md §4 and §4.1; it is not copied here.

- Byte-exact example contents (binaries, files without a final line break) are files next to the rule, referenced
  by `fixture = <relative path>`; today `epitech/files_organization/fixtures/program` (an ELF file for `C-O1`).
- Word lists are shared through `sources/rules/data/` and referenced with `file:../../../data/<file>`.
- Word lists of one category live in its `data/` folder and are referenced with `file:data/<file>`; today
  `gnu/advanced/data/` (`gnu_extensions.txt`, `system_functions.txt`).
- Every built-in rule file is schema 4 and sets `rationale` and `advice` (`JT_RULES_JCCS_Rationales`).
- Every example of every built-in rule runs in `JT_ENGINE_JCCS_Examples` and in `jccs test`
  (`selftest/rules/...`), including the fix verification of `sources/engine/examples.py:_fix_problems`.

## 7. Extension points

| To add           | Where                                                                  | Recipe                             |
|------------------|------------------------------------------------------------------------|------------------------------------|
| A rule           | `sources/rules/sets/<set>/<category>/<name>.ini`                       | `devs/docs/howto/add-rule.md`      |
| A ruleset        | `sources/rules/sets/<set>/ruleset.ini`, a preset `<set>.ini`           | `devs/docs/howto/add-rule.md` §5   |
| A primitive      | `sources/rules/primitives/<file>.py` and `PRIMITIVES` in `registry.py` | `devs/docs/howto/add-primitive.md` |
| An argument type | `sources/enums.py:ArgumentType` and `ArgumentSpec._coerce_scalar`      | -                                  |
| A fix on a check | `fix = safe` and `fix.kind` in the check, fixer in `sources/fixers/`   | `devs/docs/howto/add-fixer.md`     |

## 8. Invariants and limits

INVARIANT: the `id` key of a rule always equals `<category>/<name>` of its file path, and its ID is
`<package>:<set>/<category>/<name>` or `project:<category>/<name>` (`sources/rules/loader.py:RuleFileReader.read`).
INVARIANT: every code of a set rule starts with the prefix of its set, and codes are unique per language
(`RuleCatalog._check_code`, `JT_RULES_JCCS_Rulesets`).
INVARIANT: `rule --validate` reports every problem `jccs check` would raise for a rule, and every built-in rule file
           validates with no problem and no note (`JT_APPLICATION_JCCS_Rule:JT_rule_validate_context`).
INVARIANT: a 2.x selector is never resolved: it raises `BareRuleIdError` (`JT_APPLICATION_JCCS_Migration`).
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
LIMIT:     `extensions/language_extensions` has no code: its code is its ID.
TODO:      the implicit `jccs:make` set of plan 22 §3.3 (Makefiles are C files of `LANGUAGE_FILE_KINDS` until the
           language frontends of plan 20).
LIMIT:     the `layer` of a primitive is declared, not enforced: a primitive can read any part of the project context.
INVARIANT: a primitive reads files other than those of its `CheckRun` only through `ProjectContext` facts covered by
`dependency_digest` (`JT_facts_only_context_diagnostics`, `JT_ENGINE_JCCS_Incremental`).
LIMIT:     `rules/loader.py` imports `configs/ini.py`, which plan 01 forbids (`rules` MUST NOT depend on `configs`).
LIMIT:     `rules/validation.py` imports `engine` and `configs` (`run_rule_examples`, `read_rule_file`), which plan 01
forbids; no other module of `rules` imports `engine`.
INVARIANT: `Validate a file` of `jccs ui` gives the result of `rule --validate`, both through `validate_rule_file`
(`JT_UI_JCCS_Rules:JT_rules_import_export_validate`).
INVARIANT: the JSON copies of the Rules tab equal the output of `rule --list --json` and `--show --json`
(`JT_UI_JCCS_Rules:JT_rules_json_copies_equal_cli`).
