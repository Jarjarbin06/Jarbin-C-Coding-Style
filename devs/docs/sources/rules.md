# rules

Code:    sources/rules/
Plans:   devs/plans/03-rule-system.md, devs/plans/01-core-architecture.md, devs/plans/15-explanations.md,
         devs/plans/17-terminal-ui.md, devs/plans/20-language-frontends.md, devs/plans/21-extension-registries.md,
         devs/plans/22-rulesets.md, devs/plans/ui/06-rules-and-explain.md, devs/plans/18-addon-system.md,
         devs/plans/25-inline-suppression.md, devs/plans/37-hardening.md
Checked: 2026-12-23

Rule definitions: the rulesets, the `.ini` rule format, its loader, the rule catalog, the check primitives that rules
run, and the JSON views and validation of rules shared by `jccs rule` and `jccs ui`.

## 1. Responsibility

`sources/rules/` turns rule files into immutable `RuleDefinition` objects, gathers them in a `RuleCatalog`, and
provides the primitives (check implementations) that a check names in `kind =`. It does not decide which rules run
nor bind them to a project config: that is `sources/engine/plan.py`.

Dependencies today:

| Allowed by plan 01         | Used                                                                                          |
|----------------------------|-----------------------------------------------------------------------------------------------|
| `analysis` (types)         | primitives read `ProjectContext`, `CUnit`, `Token`, `Node`                                    |
| `diagnostics`              | `directives.py:is_directive_comment` only (§5.1); primitives return `Finding`, no diagnostic  |
| `enums`, `errors`, `utils` | `sources/enums.py`, `sources/errors/config.py`, `usage.py`, `sources/utils/globs.py`          |
| `constants`                | `sources/constants.py` (`BUILTIN_RULES_DIRECTORY`, `RESERVED_KINDS`, `RULE_KEY_SCHEMAS`, ...) |
| -                          | `sources/registries/registry.py` (`Registry`), `BUILTIN_PACKAGE`, `sources/languages/`        |

- MUST NOT import `outputs`, `cli`, `subcommands`, nor the fixer code of `fixers`. Only `validation.py` imports
  `engine` (`sources/engine/examples.py:run_rule_examples`, section 4.8).
- Imports outside the plan 01 table: `sources/configs/ini.py:parse_ini` (rule files use the strict INI reader),
  `sources/configs/custom_rules.py:read_rule_file`, `rule_id_of` (`validation.py`).
  `fix.kind` is validated against `sources/fixers/names.py:FIXER_NAME_REGISTRY`, a module that imports only
  `sources/registries/`, so the loader never loads a fixer (`devs/docs/sources/fixers.md` §2).
- `sources/constants.py` imports `arguments.py`: `arguments.py` MUST NOT import `sources/constants.py`.

## 2. Files

| File              | Holds                                                                                                   |
|-------------------|---------------------------------------------------------------------------------------------------------|
| `arguments.py`    | `ArgumentSpec` (typed rule arguments, coercion), `TemplateValue`, reference helpers                     |
| `rulesets.py`     | `Ruleset`, `StandardInfo`, `RulesetRegistry`, `RulesetSelection`, `parse_ruleset_values`                |
| `definition.py`   | `RuleDefinition`, `CheckDefinition`, `Selection`, `ExampleDefinition`, `EpitechInfo`                    |
| `loader.py`       | `RuleFileReader` (schema 2 to 6 reader), `load_rule_file`, `load_rule_text`, `bind_parameters`          |
| `catalog.py`      | `RuleCatalog` (load, ID/code lookup, selector resolution), `rule_in_scope`, `matches_keyword`           |
| `template.py`     | `render_rule_skeleton` (skeleton: `sources/constants.py:RULE_SKELETON`) (used by `jccs rule --create`)  |
| `payload.py`      | `RuleState`, `rule_object`, `render_rules_json`, `render_rule_json`, `argument_text`                    |
| `suppressible.py` | `Suppressibility`, `rule_suppressibility`, `tightened_rules`, `directive_for`, `comment_markers` (§4.7) |
| `validation.py`   | `RuleValidation`, `validate_rule_file`, `validate_rule_text`, `run_validation_examples`                 |
| `data/verbs.txt`  | English verbs, word set of `jccs:epitech/functions/naming_functions` (`C-F2`)                           |
| `primitives/`     | Base class, `CheckRun`, `Finding`, `PRIMITIVE_REGISTRY`, every primitive, `node_fields`, `generic` (§5) |
| `sets/<set>/`     | Built-in rulesets: `ruleset.ini` and one folder per category (section 6)                                |

## 3. Data flow

```text
sources/rules/sets/<set>/ruleset.ini
  -> rules/rulesets.py:load_ruleset               Ruleset (package jccs), RulesetRegistry
sources/rules/sets/<set>/<category>/<name>.ini      (and custom rule directories, package project)
  -> rules/catalog.py:RuleCatalog.load            built-in sets loaded once per process (_builtin_rules),
                                                  unchanged addon rule files once per process (_addon_rule)
  -> rules/loader.py:load_rule_file -> RuleFileReader.read     qualified ID from package and set
       configs/ini.py:parse_ini                  strict INI, code lines with "|"
       rules/arguments.py:ArgumentSpec.coerce    argument defaults
       [rule] language, requires                 languages of the run, loaded packages (reader_registries)
       primitives registry .resolve              kind, language, required layer, targets, where keys, parameters
       frontend vocabulary                       kinds and contexts of a rule of another language than C (§5.4)
       fixer-name registry .resolve              fix.kind, fixer languages (REG-11); fix = safe needs a verifier
addons/addon_set.py:AddonSet.ruleset_folders     <rulesets>/<set>/ of each loaded addon
  -> rules/rulesets.py:load_ruleset              package <addon>, addon languages allowed
  -> rules/loader.py:load_rule_file              package <addon>, origin addon:<addon>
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

The loader reads the schemas of `sources/constants.py:SUPPORTED_RULE_SCHEMAS` (`2` to `6`); new files are written
with `RULE_SCHEMA_VERSION` (`6`). Schema 3 adds `[rule] advice`; schema 4 adds `[rule] rulesets`, `language` and
`requires` and the `[standard]` section (REG-09); schema 5 (3.4.0) adds the check keys `where.field.<name>` and
`where.min_lines`; schema 6 (3.9.0, plan 36 POLISH-04) adds the `[argument:*]` keys `editorconfig`,
`editorconfig.min` and `editorconfig.max` (`ARGUMENT_KEY_SCHEMAS`, checked by `_read_editorconfig`). `RULE_KEY_SCHEMAS` (`advice` 3, `rulesets`, `language`, `requires` 4), `RULE_SECTION_SCHEMAS` and
`WHERE_KEY_SCHEMAS` (`field` and `min_lines` 5, checked by `_read_selection` against `RuleFileReader.schema`) map them
to the first schema that accepts them, and the loader refuses them in an older file (`The key 'advice' needs schema
3.`, hint `Set 'schema = 6'.`). Any other schema value is refused with the list of readable schemas. Every built-in
rule file is schema 6 (`JT_RULES_JCCS_Rationales` requires the current schema); addon rules may stay at an older
schema.

`_read_editorconfig` turns each `[argument:<name>] editorconfig = <property>` into
`RuleDefinition.editorconfig[<name>]` (`definition.py:EditorconfigBinding`: property, bounds). The property must be a
key of `EDITORCONFIG_PROPERTY_TYPES` whose type is the argument type; `editorconfig.min` and `.max` apply to `int`
arguments only and must lie within `min` and `max`. The binding is not part of `ArgumentSpec`, so the addon API
surface does not change; the schema 6 contract is revision 3 of the API (`devs/docs/schemas.md` §5).
`engine/editorconfig.py:editorconfig_arguments` reads the values (`devs/docs/sources/engine.md`, `configs.md`).

Sections:

| Section                      | Content                                                                                                             |
|------------------------------|---------------------------------------------------------------------------------------------------------------------|
| `[rule]`                     | `schema`, `id` (= `<category>/<name>` of the path), metadata, severity, `language`, `requires`, `rulesets` (custom) |
| `[standard]`                 | `ref`: section of the guide of the set (schema 4, `rulesets.py:read_standard`)                                      |
| `[epitech]`                  | `ref` (display code, e.g. `C-F4`), `version`, `banana`, `manual_part`                                               |
| `[argument:<name>]`          | Typed, user-tunable values (`type`, `default`, `min`, `max`, ...)                                                   |
| `[check:<id>]`               | `kind` (primitive), selection (`target`, `where.*`), parameters, `message`, `fix`, `fix.kind`                       |
| `[example:<id>]`             | `kind` (good or bad), `expect` (path:line:column:check)                                                             |
| `[example:<id>:file:<path>]` | `code` (code lines prefixed with `\|`) or `fixture` (byte-exact file)                                               |

Allowed keys are listed in `sources/constants.py:RULE_KEYS`, `EPITECH_KEYS`, `ARGUMENT_KEYS`,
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

Schema 4 keys of `[rule]` added by plan 21 §5.2:

| Key        | Field      | Read by                    | Value                                                                                              |
|------------|------------|----------------------------|----------------------------------------------------------------------------------------------------|
| `language` | `language` | `RuleFileReader.read`      | A language of the run (`self.languages.languages`); a set rule MUST repeat the language of its set |
| `requires` | `requires` | `RuleFileReader._requires` | Packages and version constraints, each matching `REQUIREMENT_PATTERN`, kept as written             |

- Without `language`, a rule of a set takes the language of its set, and a custom rule the one language its
  `applies_to` names (`_custom_language`), else `c`.
- `requires` is read with `_list`, then `_join_specifiers` joins an item that starts with an operator (`<`, `>`,
  `=`, `!`, `~`) to the previous one: `jccs>=1.0,<4, fake>=1.0` gives `jccs>=1.0,<4` and `fake>=1.0`.
- Each requirement names a loaded package (`packages=` of `RuleFileReader`: `jccs` with `PROGRAM_VERSION`, plus every
  loaded addon with its version, from `reader_registries`) whose version meets the constraint
  (`sources/utils/versions.py:check_constraint`).

`sources/rules/loader.py:reader_registries(addons)` gives the registries a `RuleFileReader` uses for a run: without
addons the frozen vanilla ones; with an `AddonSet`, its `kinds`, `primitives`, `fixer_names`, `languages` and the
packages `{jccs: PROGRAM_VERSION, <addon>: <version>}`. `load_rule_file` and `load_rule_text` take `addons` and pass
them through, so `kind = <addon>:<name>`, `fix.kind = <addon>:<fixer>`, an addon `language` and an addon file kind in
`applies_to` resolve once the addon is enabled.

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
- a `language` that is not a language of the run, or, in a rule of a set, another language than the set's;
- a malformed `requires` entry, a package that is not loaded, or a loaded version outside the constraint;
- an unknown `kind` (or a reserved one: `sources/constants.py:RESERVED_KINDS`), with the close qualified names of
  the registry as hint;
- a primitive that does not accept the rule's language (`Primitive.accepts_language`, section 5), or whose
  `required_layer(check)` the frontend of the language does not provide (`Language make provides TEXT only;
  jccs:<kind> needs SYNTAX.`);
- a `target` the primitive does not accept on the language (`accepted_targets`), an unknown `where.*` key
  (`sources/constants.py:WHERE_KEYS`, where `field` stands for every `where.field.<name>`) or one the primitive does
  not accept (`where_keys`), a `where.field.<name>` whose name is not an identifier (`WHERE_FIELD_NAME_PATTERN`), a
  `where.min_lines` that is not a positive integer, an unknown message placeholder
  (`sources/constants.py:STANDARD_PLACEHOLDERS` plus the primitive's `data_keys` and the arguments);
- on a language other than C, a node kind, token kind or context its frontend vocabulary does not know, in a target,
  `where.node`, `where.context`, `where.not_context` or a parameter of `vocabulary_parameters`, and for every language
  with tokens what `check_vocabulary` refuses (§5.4);
- a manual check whose kind is not `manual_review`;
- `fix` without `fix.kind`, or a `fix.kind` the fixer-name registry does not resolve (with a suggestion), or whose
  fixer does not accept the rule's language (`Fixer jccs:fix_spacing does not support language make.`, REG-11:
  `RuleFileReader.fixer_languages`, from `sources/constants.py:VANILLA_FIXER_LANGUAGES` or
  `AddonSet.fixer_languages`);
- `fix = safe` in a rule of a language whose frontend has no `Verifier` (plan 20 LANG-09; Make has `MakeVerifier`
  since plan 28 C11);
- a `stable` rule without at least one good and one bad example.

### 4.4 Rulesets and identity

Plan 22. A ruleset (`sources/rules/rulesets.py:Ruleset`) is a folder `sources/rules/sets/<set>/` with a `ruleset.ini`:
`[ruleset]` `name` (= folder), `language` (one of the `languages` given to `load_ruleset`: `VANILLA_LANGUAGES`, plus
the languages of the loaded addons for an addon set), `title`,
`summary`, `code_prefix`, `default`, `silent`, `follows`, and `[standard]` `name`, `version`, `url`. `load_ruleset`
refuses an unknown section or key, a name that differs from the folder, an unknown language, a missing prefix and a
`follows` that is not `<language>=<set>` with a vanilla language (`Ruleset.follows`). `RulesetRegistry` refuses two sets
with one qualified name, two sets of a language with one prefix and two default sets of a language.

| Set       | Language | Prefix    | Default                    | Rules | Guide                                 |
|-----------|----------|-----------|----------------------------|-------|---------------------------------------|
| `epitech` | `c`      | `C-`      | yes                        | 42    | Epitech C Coding Style v8             |
| `linux`   | `c`      | `CLINUX-` | no                         | 32    | Linux kernel coding style             |
| `gnu`     | `c`      | `CGNU-`   | no                         | 49    | GNU Coding Standards                  |
| `make`    | `make`   | `C-`      | yes, `follows = c=epitech` | 2     | Epitech C Coding Style v8 (G1 and F3) |

The four sets are complete (plan 22 §10); their `silent` lists are empty. `jccs:make` holds
`global_scope/file_header` (`C-G1`, check `makefile_header`) and `functions/number_of_columns` (`C-F3`, check
`columns`), both `applies_to = make`; the `epitech` rules with these codes apply to `c, h` only (plan 22 §3.3,
SET-16).

`RulesetRegistry.selection(chosen)` gives each language its chosen set, else its default set. A default set with
`follows = <language>=<set>` is selected only when that language ends up with that set: with `c=linux` or `c=gnu`
the `make` language has no set and none of its rules is in scope, unless `chosen` names it (`--ruleset make=make`,
`[rulesets] make = make`).

A rule's identity comes from where it is loaded (`RuleFileReader.read(category, name, builtin, package, ruleset,
language)`), and its `origin` from its package (REG-07): `builtin` for `jccs`, `custom` for `project`, else
`addon:<package>`. `RuleDefinition.origin` replaces the 2.x field `builtin`; `builtin` (`origin == "builtin"`),
`from_addon` (`origin` starts with `addon:`) and `custom` (no ruleset) are properties:

| Field / property | Rule of a set                           | Custom rule                   |
|------------------|-----------------------------------------|-------------------------------|
| `id`             | `jccs:<set>/<category>/<name>`          | `project:<category>/<name>`   |
| `package`        | `jccs` (`BUILTIN_PACKAGE`)              | `project` (`PROJECT_PACKAGE`) |
| `ruleset`        | `<set>`                                 | None                          |
| `qualified_set`  | `jccs:<set>`                            | None                          |
| `local_id`       | `<category>/<name>` (the `id` key)      | `<category>/<name>`           |
| `origin`         | `builtin`                               | `custom`                      |
| `custom`         | False                                   | True                          |
| `code`           | `code`, else `[epitech] ref`, else `id` | same                          |

`RulesetSelection` (`sets`: qualified set per language; `non_default`: the entries that are not the language default)
is the set of each language for one run, built by `RulesetRegistry.selection(chosen)` from the defaults and the
chosen sets. `parse_ruleset_values` reads `<set>`, `<language>=<set>` and qualified names (`--ruleset`, `[rulesets]`)
and returns the problems as (message, hint). The hint of an unknown language lists the known languages and adds
`An addon language needs its addon in [addons] enable.` (plan 37, HARDEN-23).

### 4.5 Catalog

`sources/rules/catalog.py:RuleCatalog.load` loads the rules of every built-in set (once per process,
`_builtin_rules`, `lru_cache`) and the custom rule directories given to it. With `addons=` (an `AddonSet`), it also
loads the rulesets of every addon (`AddonSet.ruleset_folders`, package `<addon>`) and keeps the set as
`RuleCatalog.addons`. An addon rule file is read once per process while it stays the same (`_addon_rule`, plan 26
SPEED-05): `_ADDON_RULES` keeps its rule by path with the key (mtime_ns, size, inode, folder, addon, ruleset, language,
names and versions of the loaded addons); a file that fails is never kept. `jccs watch` and `jccs ui` load the catalog
on every check: measured on `.bench/corpus-s1`, a warm one-file run went from about 120 ms (80 ms of configuration, 60
ms of it for the 217 addon rule files) to about 40 ms. Custom rule files are read on every load: they may name word
files or fixtures edited between two checks. When the set is disabled or has skipped addons, a custom rule refused only
because it needs a missing language, file kind or qualified primitive or fixer (`_needs_missing_addon`) is left out and
listed in `RuleCatalog.left_out` (its selectors are then ignored by `build_plan`); `check` warns
`custom rule <id> needs an addon that is not loaded; left out`. The constructor refuses:

- a rule ID defined twice;
- a code of a set rule that does not start with the prefix of its set, an explicit code of a custom rule that does not
  start with `custom_prefix` (`[rules] custom_prefix`, `PRJ-` by default) (`_check_code`);
- a code used by two rules of one language;
- a selector (code, Epitech reference, alias) used by two rules of one language, except a custom rule whose alias is
  the code of a set rule (`_shared_alias`, the copy of `rule --duplicate`, SET-14): that selector then resolves to
  both, set rule first. Two languages MAY share a selector: `C-G1` resolves to `jccs:epitech/global_scope/file_header`
  and `jccs:make/global_scope/file_header`.

`rule_in_scope(rule, selection)` is the default activity: a rule of a selected set, or a custom rule whose `rulesets`
restriction is empty or names a selected set. `in_scope(selection)` lists them.

Selectors accepted by `RuleCatalog.resolve(selector, source=, selection=)` (plan 22 §4):

| Selector                            | Resolves to                                              |
|-------------------------------------|----------------------------------------------------------|
| `*`                                 | `in_scope(selection)`                                    |
| `<package>:*`                       | the rules of the package in the selected sets            |
| `<package>:<set>/*`                 | every rule of the set, selected or not                   |
| `language:<name>`                   | the rules of the language in scope (`LANGUAGE_SELECTOR`) |
| `<package>:<set>/<category>[/*]`    | the rules of a category of a set                         |
| `project:<category>[/*]`            | the custom rules of a category                           |
| `<package>:<set>/<category>/<name>` | one rule                                                 |
| code or alias (`C-F4`)              | its owners (`owners`)                                    |
| code pattern (`C-F*`, fnmatch)      | every rule with a matching code or alias                 |
| any one-rule form + `:<check>`      | one check: of the first owner that has that check ID     |

`<package>:*` and `language:<name>` filter with `rule_in_scope` and the `selection` given (the default sets when
None): `project:*` keeps every custom rule in scope, and `language:make` with `c=linux` gives only the custom Make
rules (REG-10, plan 21 §5.3). An unknown language raises `UnknownSelectorError` with `language:<close name>`
suggestions. A code shared by two languages with `:<check>` selects the check in every owner that has it.

A 2.x form (`<category>`, `<category>/*`, `<category>/<name>[:check]`) raises
`sources/errors/config.py:BareRuleIdError` with the qualified suggestion, ranked by `rule_in_scope` (`_refuse_bare`);
anything else unknown raises `UnknownSelectorError` with close matches. `get(ref, selection=)` returns one rule by
qualified ID, code or alias (the set rule for a shared code). `categories` stays the sorted bare category names of
every set.

`sources/rules/catalog.py:matches_keyword(rule, keyword)` is the filter of `rule --search` and of the search of the
Rules tab of `jccs ui`: a case-insensitive substring of the selectors (qualified ID, code, Epitech reference,
aliases), the title, the summary or a tag.

### 4.6 Rule skeleton

`sources/rules/template.py:render_rule_skeleton(category, name, language=None, kinds=)` returns a complete, valid
rule file with every field present and `status = preview` (no examples required), at schema `RULE_SCHEMA_VERSION`
(4) with empty `rationale`, `advice`, `requires`, `rulesets` and `[standard] ref` keys. `jccs rule --create` writes it.

- Without `language`: `language =` empty, `applies_to = c, h`, examples `good.c` and `bad.c` (a C rule).
- With a language: `language = <language>`, `applies_to` the sorted kinds of the language (`any` when it has none),
  and the example files of `EXAMPLE_FILES` (`Makefile` for `make`). A language without an entry gets
  `skeleton_examples`: file names from its first claim (exact name, else `good<ext>` / `bad<ext>`, else
  `good.txt`), and one line of text each.
- The header comment repeats the command, with `--language <language>` when given.

### 4.7 JSON views

`sources/rules/payload.py` holds the JSON documents of `rule --list --json`, `--search --json` and `--show --json`,
moved out of `sources/subcommands/rule/render.py` so that the UI copies the same bytes (plan ui/06 UIR-18).
`RuleState` pairs a `RuleDefinition` with its activity in the project and its configured raw values; it is built by
`sources/configs/rule_settings.py:rule_states`. `rule_object(state, detailed)` gives the object of one rule (checks,
examples and texts only when `detailed`); `render_rules_json` and `render_rule_json` wrap it with
`RULE_JSON_SCHEMA_VERSION` (`2`: `package`, `ruleset`, `language`, `selected`, `origin`, and with `detailed`
`rulesets` and `standard`; `3`: `suppressible`, plan 25). `origin` was added without a schema change; `builtin`
stays. `RuleState.selected` is False for a rule outside the selected sets (`rule --list` shows `not selected`).
`argument_text` writes an argument value as an INI file would.

`RuleState.suppressibility` is the project answer set by `sources/subcommands/rule/handler.py:_states`;
`RuleState.suppression()` returns it, else `rule_suppressibility(rule)` (no project tightening). Every rule object,
detailed or not, holds `suppressible`: `Suppressibility.to_dict()`, `{suppressible, source, directive}`.
`sources/subcommands/rule/render.py:render_rule_text` prints it as `suppressible: <text>   <directive>` after
`applies to:`.

`sources/rules/suppressible.py:rule_suppressibility(rule, tightened, addons)` (plan 25 §9.3) applies the order of
the engine context: a `fatal` rule is never suppressible (source `fatal`), then `RuleDefinition.suppressible` of the
rule file (source `rule`), then the project tightening (source `project`); else it is suppressible (source `rule`)
with `directive_for(rule, addons)`:

| Source     | `Suppressibility.text()` | Cause                                                                      |
|------------|--------------------------|----------------------------------------------------------------------------|
| `rule`     | `yes`                    | Suppressible; the directive is `<marker> jccs: ignore[<code>] -- <reason>` |
| `fatal`    | `no (fatal)`             | `RuleDefinition.severity` is `fatal`                                       |
| `rule`     | `no (rule file)`         | `[rule] suppressible = false` in the rule file                             |
| `project`  | `no (project)`           | The rule is in `tightened_rules(catalog, config.rules.values())`           |
| `internal` | `no (internal code)`     | `INTERNAL_SUPPRESSIBILITY`, for a `jccs/*` code (`explain` only)           |

- `tightened_rules` resolves the `RuleSettings.rule_id` of every `[rule:<id>]` section with `suppressible = false`
  through `RuleCatalog.resolve`; an unknown ID is skipped (the plan reports it).
- `comment_markers(language, addons)` gives `VANILLA_COMMENT_MARKERS` (`//` for `c`, `#` for `make`), else the
  `comment_syntax` of the addon manifest that declares the language, without loading its frontend.
  `directive_for` writes the first marker, `<comment>` (`UNKNOWN_COMMENT_MARKER`) when none is known, and the rule
  code (else its ID).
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

| Step       | Function            | Problems (invalid)                                                                                           | Notes (valid)                                                        |
|------------|---------------------|--------------------------------------------------------------------------------------------------------------|----------------------------------------------------------------------|
| Origin     | `_origin`           | the configuration of the project does not load                                                               | -                                                                    |
| Location   | `_check_location`   | file name, extension; folder when the file is where jccs loads it                                            | outside the rules directory; no project around it                    |
| Load       | `_load`             | every load error (section 4.3); stops here                                                                   | -                                                                    |
| Catalog    | `_catalog`          | code prefix (set or `custom_prefix`), ID used by another file, code or selector clash                        | another project rule file does not load                              |
| References | `_check_references` | unknown or self `supersedes`, `conflicts_with`, `deprecated_by`; unknown `rulesets`; invalid `requires_jccs` | `deprecated_by` without `deprecated` status; `requires_jccs` not met |
| Binding    | `_check_binding`    | a check that `build_plan` cannot bind with the default arguments                                             | -                                                                    |
| Project    | `_check_project`    | invalid `[rule:<id>]` value; the project plan fails with the rule                                            | the rule does not run: rulesets, preview, turned off                 |
| Contents   | `_check_contents`   | -                                                                                                            | unused argument, no example, no summary, no rationale                |
| Examples   | `_run_examples`     | one per failing expectation; an exception of the runner                                                      | skipped when a problem was found before                              |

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
`layer` (`sources/enums.py:Layer`, the deepest analysis it needs), `languages`, `parameters` (`ArgumentSpec` tuple),
`targets`, `where_keys`, `data_keys`, `default_message`, `vocabulary_parameters`; it implements
`run(CheckRun) -> Iterator[Finding]` and MAY override `validate`, `required_layer`, `accepted_targets` and
`check_vocabulary` (§5.4). Instances are stateless; one instance per kind lives in `PRIMITIVES`, and
`PRIMITIVE_REGISTRY` holds them under the package `jccs` (`devs/docs/sources/registries.md` §4).

`languages` (plan 21 §4.1) names the languages a primitive accepts, `*` for every language. Empty,
`supported_languages()` gives the default of its layer: `("*",)` up to `Layer.TEXT`, `("c",)` above.
`accepts_language(language)` is what the loader checks: the text and repository primitives and the generic
primitives of §5.4 (`manual_review`, `token_forbid`, `node_forbid`, `node_metric`, `naming`, which declare `("*",)`)
accept every language whose frontend provides the layer they need; every other vanilla primitive only C rules.

Helpers shared by primitives: `sources/rules/primitives/base.py:node_finding`, `token_finding`,
`CheckRun.units`, `CheckRun.language_units`, `CheckRun.node_selected`, `CheckRun.token_selected`, the generic
helpers of `sources/rules/primitives/generic.py` (§5.4), and the gap and line helpers of
`sources/rules/primitives/layout.py` (`gap_before`, `gap_after`, `starts_line`, `ends_line`, `next_code`,
`previous_code`).

### 5.1 Catalogue

A comment that holds a JCCS directive (`sources/diagnostics/directives.py:is_directive_comment`, `diagnostics.md` §5)
is not prose: `token_regex`, `sentence_start`, `block_comment` and `token_forbid` (C tokens and tokens of another
language whose kind is a comment kind of its vocabulary) skip it (plan 37, HARDEN-16;
`JT_hardening_directive_comments`). This keeps C-F8 and the comment and character rules of `linux` and `gnu` off the
directive lines.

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
| `node_metric`       | syntax     | Measures of syntax items (lines, body lines, parameters...) | `measure`, `min`, `max`             | `syntax.py`      |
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

| `kind`                 | Layer   | Checks                                                      | Main parameters                    | File              |
|------------------------|---------|-------------------------------------------------------------|------------------------------------|-------------------|
| `asm_template`         | tokens  | Inline assembly templates: one instruction per string, size | `aspect`, `max`                    | `constructs.py`   |
| `block_comment`        | tokens  | Layout of multi-line block comments                         | `parts`                            | `constructs.py`   |
| `bool_value`           | syntax  | Values given to boolean objects, boolean fields             | `aspect`, `type_names`             | `constructs.py`   |
| `brace_usage`          | syntax  | Braces around control statement bodies (needed, unneeded)   | `aspect`                           | `constructs.py`   |
| `column_one`           | syntax  | Tokens in column one, or not, around definitions            | `items`                            | `columns.py`      |
| `conditional_block`    | syntax  | Conditional directives in functions, `#endif` comments      | `aspect`, `max_lines`              | `preprocessor.py` |
| `conditional_comments` | tokens  | Comments of `#else` and `#endif`, their sense               | `mode`, `short_lines`              | `comments.py`     |
| `export_placement`     | syntax  | Export macro calls right after their function               | `macros`                           | `constructs.py`   |
| `freed_block_use`      | syntax  | Reads of a block after it is freed (heuristic)              | `functions`                        | `results.py`      |
| `header_comment`       | syntax  | Header comment first, naming the file                       | `mode`                             | `comments.py`     |
| `macro_shape`          | tokens  | Shape of macro bodies                                       | `aspect`                           | `preprocessor.py` |
| `pointer_integer_cast` | syntax  | Casts of a pointer to an integer type                       | `allowed`                          | `casts.py`        |
| `preceding_comment`    | syntax  | Items that need a comment of their own before them          | `items`, `opener`, `export_macros` | `comments.py`     |
| `prototype_form`       | syntax  | Form of prototypes: `extern`, parameter names               | `aspect`                           | `constructs.py`   |
| `result_checked`       | syntax  | Results of named functions that are never checked           | `functions`                        | `results.py`      |
| `sentence_start`       | tokens  | Comment sentences starting with a lower-case word           | -                                  | `comments.py`     |
| `shadowing`            | project | Locals and parameters that shadow a global                  | -                                  | `scopes.py`       |
| `specifier_body`       | syntax  | Body size of functions with a specifier                     | `specifier`, `max`                 | `constructs.py`   |
| `split_string`         | syntax  | String literals broken across lines                         | -                                  | `constructs.py`   |
| `static_written`       | syntax  | Initialised static variables written later                  | -                                  | `scopes.py`       |
| `tab_indentation`      | syntax  | Tab indentation: spaces, levels, depth                      | `mode`, `tab_width`, `max`         | `tabs.py`         |
| `token_gap`            | syntax  | Whitespace on each side of chosen tokens or operators       | `values`, `node`, `before`, ...    | `constructs.py`   |
| `token_regex`          | syntax  | Regex inside comment, string, char or whitespace tokens     | `kinds`, `pattern`                 | `comments.py`     |
| `typedef_kind`         | syntax  | Typedefs of the given kinds                                 | `kinds`                            | `constructs.py`   |

`preceding_comment` with the `exported_function` items checks the function definitions named by a file-scope call of
a macro matching `export_macros` (`constructs.py:export_calls`, shared with `export_placement`); with `opener`, the
preceding comment must start with it (`/**` for the kernel-doc of CLINUX-F6 `exported`).

The complete parameter list of a primitive is its `parameters` class variable; `jccs rule --show <rule>` prints
the parameters a rule uses. `node_forbid` patterns and spacing classes are specified in plan 03 §7.4-7.5.

### 5.2 Parameters added for the linux and gnu sets

The defaults keep the behaviour of the `epitech` rules:

| Primitive         | Parameter or value              | Effect                                                                 | Used by |
|-------------------|---------------------------------|------------------------------------------------------------------------|---------|
| `spacing`         | `classes`: `space_before_paren` | One space between a function name and its bracket (calls, declarators) | CGNU-L4 |
| `spacing`         | `classes`: `operator_break`     | A binary, logical, assignment or ternary operator does not end a line  | CGNU-L5 |
| `brace_placement` | `open_line` (`end`, `own`)      | `own`: opening brackets of blocks and records alone on their line      | CGNU-L3 |
| `brace_placement` | `cuddle` (bool, true)           | false: a closing bracket stays alone before `else` / `while`           | CGNU-L3 |
| `indentation`     | `brace_levels` (int, 0)         | `block` mode: extra levels of the brackets of a control statement body | CGNU-L2 |
| `indentation`     | `split_heads` (bool, false)     | `block` mode: a function name or record bracket starting its line      | CGNU-L2 |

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

### 5.4 Generic primitives on any language

Plan 21 §4.2 (second tier): five vanilla primitives read any frontend through the generic `Unit`, `Token` and `Node`
protocols. A run of one of them handles the C units as before (`CheckRun.units`, C enums, `CUnit` extras), then the
units of the other languages (`CheckRun.language_units()`: `(unit, vocabulary)` of each file that is not C).

| `kind`          | Layer by check                                              | On a language other than C                                                                                                  |
|-----------------|-------------------------------------------------------------|-----------------------------------------------------------------------------------------------------------------------------|
| `manual_review` | TEXT on `file` (its default target), else SYNTAX            | Targets: `file` and every node name of the vocabulary; one item per node of the target kinds                                |
| `token_forbid`  | TOKENS                                                      | `kinds`: token names of the vocabulary; contexts `comment`, `string` from the token kind                                    |
| `node_forbid`   | SYNTAX, PROJECT when `pattern.fields` names a virtual field | `node`, `pattern.*`: node names; `pattern.fields` on the node `fields`; virtual fields refused                              |
| `node_metric`   | SYNTAX                                                      | Targets: node names and `file`; measures `lines`, `body_lines` (`body` field), `named_parameters`, `fields`, `count:<kind>` |
| `naming`        | REPOSITORY on `path_component`, else SYNTAX                 | Classes `function` (`function_definition`, `function_declaration`) and `parameter` from the common kinds                    |

The hooks of `Primitive` that make it work, read by `sources/rules/loader.py:RuleFileReader._read_checks`:

| Hook                                                        | Default                                     | Role                                                                                                                                                 |
|-------------------------------------------------------------|---------------------------------------------|------------------------------------------------------------------------------------------------------------------------------------------------------|
| `required_layer(check)`                                     | `layer`                                     | Layer this check needs; compared with the frontend's `layers`, and the runner analyses a file up front when it is `TOKENS` or more                   |
| `accepted_targets(vocabulary)`                              | `targets`                                   | Targets on a language (`vocabulary` None for C)                                                                                                      |
| `vocabulary_parameters`                                     | empty                                       | Parameters whose ENUM choices become the `token` or `node` names of the vocabulary on another language than C (`RuleFileReader._language_spec`)      |
| `check_vocabulary(check, parameters, language, vocabulary)` | `where.node` and contexts in the vocabulary | Validation run after `bind_parameters` for every language with tokens, C included (`count:<kind>` of `node_metric`, virtual fields of `node_forbid`) |

`generic.py` holds what they share: `expand_nodes` and `expand_tokens` (a name to the kinds of the language through
`Vocabulary.node_kinds_of` / `token_kinds_of`), `walk_nodes` (source order, with ancestors), `nodes_of_kinds` (the
nodes of some kinds of a unit's tree, from one walk per unit grouped by kind), `node_name` (`name` attribute, `name`
or `name_token` field), `name_token`, `node_text` (source text from the offset of the first token to the end of the
last), `node_label` (the name, else the text of the `binding` / `pattern` / `target` field node or of the node, on one
line and cut at `LABEL_MAX_LENGTH`, else `<anonymous>`: the `{name}` of `manual_review`), `token_contexts`,
`node_contexts` (ancestor kinds that the vocabulary lists as contexts, plus the positional contexts of
`unit.node_contexts(node)` when the unit has that method), `node_selected` (`where.*` on a generic node) and
`node_finding`.

`nodes_of_kinds` keeps its walk in the unit's `memo` dict when the unit has one (it dies with the unit), else in one
slot of `ProjectContext._memo` that holds the last tree walked (plan 26, SPEED-01). `manual_review`, `node_forbid`,
`node_metric` (its items) and `naming` (`_generic_identifiers`) read it; `node_metric` walks the subtree of an item
for its `count:<kind>` and `named_parameters` measures.

`node_selected(run, unit, vocabulary, node, ancestors)` applies, in order: `where.node`, `where.name`,
`where.storage`, `where.field.<name>` (`Selection.fields_match`: `definition.py:field_text` writes the field as
`none`, `true` / `false`, an enum value, a token text or `str`), `where.min_lines` (`Selection.lines_match`), then the
contexts, computed only when `where.context` or `where.not_context` is set (`Selection.filters_contexts`).
`CheckRun.node_selected` applies the same field and line filters to C nodes. The three generic node primitives
(`manual_review`, `node_forbid`, `node_metric`) accept `field` and `min_lines` in `where_keys`.

LIMIT: `where.field.<name>` names are not checked against the language (fields are free per language); a misspelt
field matches `none` only.
LIMIT: rule file keys are lowercase (`sources/configs/ini.py:KEY_PATTERN`), so a field whose name has a capital
letter cannot be selected.

LIMIT: the project slot keeps one tree; a run that interleaves files check by check walks each tree again (same
result, no gain).

On a language other than C the loader keeps the names as written (strings): `where.node = loop` stays `loop` and the
primitive expands it per unit. For C nothing changes: the C enums are read and validated as before, and
`check_vocabulary` runs with the C vocabulary (same messages).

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
- Every built-in rule file is schema 6 and sets `rationale` and `advice` (`JT_RULES_JCCS_Rationales`).
- Every example of every built-in rule runs in `JT_ENGINE_JCCS_Examples` and in `jccs test`
  (`selftest/rules/...`), including the fix verification of `sources/engine/examples.py:_fix_problems`.

## 7. Extension points

| To add           | Where                                                                                               | Recipe                             |
|------------------|-----------------------------------------------------------------------------------------------------|------------------------------------|
| A rule           | `sources/rules/sets/<set>/<category>/<name>.ini`                                                    | `devs/docs/howto/add-rule.md`      |
| A ruleset        | `sources/rules/sets/<set>/ruleset.ini`, a preset `<set>.ini`                                        | `devs/docs/howto/add-rule.md` §5   |
| A primitive      | `sources/rules/primitives/<file>.py` and `PRIMITIVES` in `registry.py` (feeds `PRIMITIVE_REGISTRY`) | `devs/docs/howto/add-primitive.md` |
| An argument type | `sources/enums.py:ArgumentType` and `ArgumentSpec._coerce_scalar`                                   | -                                  |
| A fix on a check | `fix = safe` and `fix.kind` in the check, fixer in `sources/fixers/`                                | `devs/docs/howto/add-fixer.md`     |

## 8. Invariants and limits

INVARIANT: the `id` key of a rule always equals `<category>/<name>` of its file path, and its ID is
`<package>:<set>/<category>/<name>` or `project:<category>/<name>` (`sources/rules/loader.py:RuleFileReader.read`).
INVARIANT: every code of a set rule starts with the prefix of its set, and codes are unique per language
(`RuleCatalog._check_code`, `JT_RULES_JCCS_Rulesets`).
INVARIANT: `rule --validate` reports every problem `jccs check` would raise for a rule, and every built-in rule file
           validates with no problem and no note (`JT_APPLICATION_JCCS_Rule:JT_rule_validate_context`).
INVARIANT: a 2.x selector is never resolved: it raises `BareRuleIdError` (`JT_APPLICATION_JCCS_Migration`).
INVARIANT: every `kind` of a loaded check resolves in the primitive registry of the run, and its primitive accepts the
rule's language (`RuleFileReader._read_checks`, `JT_RULES_JCCS_PrimitiveLanguages`).
INVARIANT: every `fix.kind` resolves in the fixer-name registry, whose vanilla names equal `FIXERS`
(`JT_FIXERS_JCCS_Fixers:JT_fixers_registry`, `JT_FIXERS_JCCS_Registry`).
INVARIANT: a rule of a language without a `Verifier` has no `fix = safe` check
(`JT_RULES_JCCS_PrimitiveLanguages:JT_primitive_languages_safe_fix`,
`JT_FIXERS_JCCS_Registry:JT_fixer_safe_needs_verifier`).
INVARIANT: `language` and `requires` are refused in a schema 2 or 3 file
(`JT_RULES_JCCS_Schema4:JT_schema4_older_schemas`).
INVARIANT: `<package>:*` and `language:<name>` select rules of the selected sets and custom rules only
(`JT_RULES_JCCS_Selectors`).
INVARIANT: a comma inside a `requires` constraint stays in its requirement (`loader.py:_join_specifiers`).
LIMIT:     `jccs rule --validate <path>` passes no `AddonSet`: an addon language or qualified primitive is unknown
there.
LIMIT:     the hint of an unknown qualified primitive (`fake:nope`) lists the vanilla primitives only.
INVARIANT: primitives never build diagnostics; they yield `Finding` objects
(`sources/rules/primitives/base.py:Finding`).
INVARIANT: every built-in rule example passes, findings and fixes (`JT_ENGINE_JCCS_Examples`).
INVARIANT: every built-in rule has a rationale and an advice that pass the authoring rules of plan 15 §11
(`JT_RULES_JCCS_Rationales`).
INVARIANT: `advice` is refused in a schema 2 file, `where.field.<name>` and `where.min_lines` in a file older than
schema 5 (`JT_RULES_JCCS_Loader:JT_loader_rule_schemas`).
LIMIT:     `kind = python` and `kind = plugin` are reserved and refused (`RESERVED_KINDS`); no Python entry points.
LIMIT:     `extensions/language_extensions` has no code: its code is its ID.
INVARIANT: `applies_to` and `where.file_kind` name kinds of the rule's language, `other` or `any`
(`RuleFileReader._file_kinds` refuses the others); a custom rule takes the one language its `applies_to` names
(`_custom_language`, default `c`), and naming two languages is refused.
INVARIANT: `<code>:<check>` selects the check in every rule of the code that has it: `C-F3:columns` selects the C and
the Make check (`RuleCatalog.resolve`).
LIMIT:     the `layer` of a primitive is declared, not enforced: a primitive can read any part of the project context.
INVARIANT: on a language other than C, targets, `where.node`, `where.context` and the `vocabulary_parameters` name
the vocabulary of its frontend, and the C virtual fields of `node_forbid` are refused
(`JT_RULES_JCCS_PrimitiveLanguages:JT_primitive_languages_vocabulary_refused`).
INVARIANT: a `fix.kind` whose fixer does not accept the rule's language is refused at load
(`JT_FIXERS_JCCS_Registry:JT_fixer_languages_refused`).
INVARIANT: an unknown `where.*` key, a malformed `where.field.<name>` or `where.min_lines`, and a context the
vocabulary does not list are refused at load
(`JT_RULES_JCCS_PrimitiveLanguages:JT_primitive_languages_where_filters_refused`).
INVARIANT: the generic primitives run on an addon language with a tree through the generic protocols only
(`JT_LANG_JCCS_Mixed:JT_mixed_demo_contracts`, the examples of `tests/JT/LANG/demo_addon/`).
LIMIT:     a `measure` of `node_metric` given by an `@argument` is checked against the vocabulary at load with the
argument default only; another value set in `[rule:<id>]` is checked at bind time for its form, not its kind.
LIMIT:     on a language other than C, `manual_review` ignores `variadic_only`, and `naming` knows the classes
`function` and `parameter` only.
INVARIANT: a primitive reads files other than those of its `CheckRun` only through `ProjectContext` facts covered by
`dependency_digest` (`JT_facts_only_context_diagnostics`, `JT_ENGINE_JCCS_Incremental`).
LIMIT:     `rules/loader.py` imports `configs/ini.py`, which plan 01 forbids (`rules` MUST NOT depend on `configs`).
LIMIT:     `rules/validation.py` imports `engine` and `configs` (`run_rule_examples`, `read_rule_file`), which plan 01
forbids; no other module of `rules` imports `engine`.
INVARIANT: a catalog loaded again in the same process equals a fresh one: an edited addon rule file or another set of
addons loads its rules again, custom rules are always read (`JT_RULES_JCCS_Catalog:JT_catalog_addon_rules_kept`).
LIMIT:     an addon rule file rewritten with the same size within the timestamp granularity of its file system keeps
its old rule until the process ends; a word file or fixture of an addon rule is not part of the key (addon files are
treated as fixed for the life of the process, like its Python modules).
INVARIANT: `Validate a file` of `jccs ui` gives the result of `rule --validate`, both through `validate_rule_file`
(`JT_UI_JCCS_Rules:JT_rules_import_export_validate`).
INVARIANT: `rule_suppressibility` decides in the order of the engine context, so `explain` and `rule` never call a
rule suppressible when `check` would refuse its directive
(`JT_ENGINE_JCCS_SuppressionInsights:JT_rule_suppressibility`).
LIMIT:     `rule --show` of a rule of a language without known comment markers writes `<comment>` before `jccs:`.
INVARIANT: the JSON copies of the Rules tab equal the output of `rule --list --json` and `--show --json`
(`JT_UI_JCCS_Rules:JT_rules_json_copies_equal_cli`).
