# 21: Extension registries

Code:    sources/registries/, sources/rules/, sources/fixers/registry.py, sources/configs/preset.py,
         sources/cli/completion.py, sources/explain/
Plans:   03-rule-system.md, 05-configuration-system.md, 07-automatic-fixing.md, 15-explanations.md,
         16-project-setup.md, 18-addon-system.md, 19-public-api.md, 20-language-frontends.md, 22-rulesets.md
Checked: 2026-12-17
Status:  partial (shipped in 3.0.0; left: the registries of rules, presets and error codes of REG-01, TODO lines of
         section 11)
Version: 3.0.0
Prefix:  REG-

How primitives, rules, fixers and presets from vanilla JCCS and from addons share one set of registries, how rule
files and configuration name them across packages, and the rule schema 4 that makes it possible.

## 1. Purpose and scope

Today `PRIMITIVES` and `FIXERS` are frozen dictionaries filled by imports, `FIX_KINDS` duplicates the fixer names in
`constants.py`, `RuleCatalog.load` knows two sources (built-in and custom), `RuleDefinition.builtin` is a boolean,
presets come from two folders, and completion reads the built-in rule files directly. This plan replaces all of
that with registries keyed by qualified names, filled by vanilla and by the enabled addons (REG-01).

In scope: qualified names, the five registries (primitives, fixers, rules, presets, error codes), rule schema 4,
selection across packages, origins, collisions, and the consumers (`explain`, `rule`, completion, docs, `init`).

## 2. Qualified names

### 2.1 Form

`<package>:<name>`, where `<package>` is `jccs` (vanilla) or an addon name (plan 18, ADD-02):

| Item       | Qualified form                                                                    | Example                            | Bare form allowed for                    |
|------------|-----------------------------------------------------------------------------------|------------------------------------|------------------------------------------|
| Primitive  | `<package>:<kind>`                                                                | `python:docstring`                 | vanilla primitives                       |
| Fixer      | `<package>:<kind>`                                                                | `python:sort_imports`              | vanilla fixers                           |
| Rule ID    | `<package>:<set>/<category>/<name>`, custom `project:<category>/<name>` (plan 22) | `python:pep8/naming/class_names`   | never (SET-04)                           |
| Ruleset    | `<package>:<set>`                                                                 | `jccs:linux`                       | where unambiguous (plan 22, section 5.2) |
| Rule code  | starts with its set prefix, unique per language                                   | `PYPEP8-N801`, `C-F4`, `CLINUX-L1` | always bare                              |
| Preset     | `<package>:<name>`                                                                | `python:relaxed`                   | vanilla and global presets               |
| Error code | `<package>:<id>`                                                                  | `python:E0001`                     | vanilla internal codes (`jccs/...`)      |
| File kind  | `<language>:<kind>`                                                               | `python:source`                    | `c`, `h`, `make`, `other` (plan 20)      |

`:` is the separator everywhere (REG-02): it never appears in a category, rule, primitive, fixer or preset name
(`IDENTIFIER_PATTERN`, `PRESET_NAME_PATTERN`), so parsing is unambiguous. The `/` of rule IDs and the `:check`
suffix of selectors keep their 2.2.0 meaning: `python:naming/class_name:pascal_case` selects one check.

### 2.2 Resolution of a bare name

| Where the bare name is written                      | Resolved in                                                      |
|-----------------------------------------------------|------------------------------------------------------------------|
| `kind =` / `fix.kind =` of a vanilla or custom rule | vanilla (`jccs`)                                                 |
| `kind =` / `fix.kind =` of an addon rule            | the rule's own addon, then vanilla (REG-03)                      |
| selectors in `.jccs.ini`, `--only`, `--disable`     | rule IDs are always qualified (plan 22, SET-04); codes stay bare |
| `--preset`, `extends`                               | vanilla, then the global folder (2.2.0 order)                    |

A bare name that resolves nowhere gives the 2.2.0 error with suggestions taken from every package, qualified
(`Did you mean 'python:docstring'?`).

## 3. Registries

`sources/registries/registry.py` holds one generic class:

```python
class Registry(Generic[T]):
    def register(self, package: str, name: str, item: T, *, origin: str) -> None
    def get(self, qualified: str) -> T
    def resolve(self, name: str, *, packages: Sequence[str]) -> tuple[str, T]
    def items(self, package: str | None = None) -> Iterator[tuple[str, T]]
    def freeze(self) -> None
```

- Registries are built once per run from vanilla then from each enabled addon in `requires` order, then frozen
  (REG-04). Registration after `freeze()` is a programming error.
- A second registration of the same qualified name is `AddonConflictError` (plan 18, section 9.2) naming both
  origins.
- The build is lazy per registry: `rule --list` never imports primitives' code beyond what loading rule files needs.
- `PRIMITIVES` and `FIXERS` stay as names in `sources/rules/primitives/registry.py` and `sources/fixers/registry.py`
  for vanilla only (tests and internal code); the engine uses the registries.
- `FIX_KINDS` in `constants.py` is removed: the loader validates `fix.kind` against the fixer registry, which only
  needs fixer names, read from a light `NAMES` tuple per package (REG-05).

## 4. Primitives

### 4.1 Declaration

`jccs_api.primitives.Primitive` (plan 19) gains, with defaults so that vanilla primitives need no change:

| Attribute               | Default                                                                     | Meaning                                                                                            |
|-------------------------|-----------------------------------------------------------------------------|----------------------------------------------------------------------------------------------------|
| `kind`                  | -                                                                           | Bare name; the registry adds the package                                                           |
| `languages`             | `("c",)` for vanilla code primitives, `("*",)` for text and repository ones | Languages the primitive accepts (`*`: every language)                                              |
| `layer`                 | -                                                                           | Highest layer it needs (plan 20, section 6.2)                                                      |
| `vocabulary_parameters` | empty                                                                       | Parameters whose values are node or token kinds, checked with the rule's language vocabulary       |
| `spans_files`           | `False`                                                                     | Whether its result depends on the set of files (replaces `FILE_SET_CHECKS`; not built, section 11) |
| `where_keys`            | unchanged                                                                   | `where.*` keys; values are validated with the language vocabulary                                  |

### 4.2 Three tiers

| Tier                | Vanilla primitives                                                                                                                                                                         | Languages                                                                      |
|---------------------|--------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------|--------------------------------------------------------------------------------|
| Text and repository | `text_regex`, `line_metric`, `path_pattern`, `content_sniff` (formats other than `c_source`), `manual_review` (target `file`), `naming` (target `path_component`)                          | `*`                                                                            |
| Generic code        | `token_forbid`, `node_metric`, `node_forbid` (without C virtual fields), `nesting_depth`, `naming` (target `identifier`), `blank_lines`                                                    | any language whose frontend provides the layer and the kinds named by the rule |
| C-specific          | `directive`, `include_guard`, `spacing`, `brace_placement`, `indentation`, `top_level_items`, `global_mutability`, `literal_usage`, `type_accuracy`, `const_correctness`, `symbol_linkage` | `c`                                                                            |

Generic-code primitives read kinds from the rule (`target`, `where.node`, `choices` of node and token kinds)
instead of hard-coded C kinds; their C defaults (for example `node_metric` target `function_definition`) are common
kinds (plan 20, section 5.3), so they work unchanged on any frontend using the common vocabulary (REG-06). The split
of mixed primitives (`naming`, `manual_review`, `content_sniff`) keeps one kind and checks the language per target.

### 4.3 Validation at rule load

For each `[check:*]`, after the 2.2.0 checks, the loader:

1. resolves `kind` (section 2.2);
2. refuses a primitive whose `languages` does not include the rule's `language` (`primitive python:docstring does
   not support language c`);
3. refuses a layer the language's frontend cannot produce (`language make provides TEXT only; node_metric needs
   SYNTAX`);
4. validates `where.node`, `where.context`, node and token `choices` against the language vocabulary, with
   suggestions.

## 5. Rules

### 5.1 Sources and origins

`RuleCatalog.load(sources)` takes an ordered list of `RuleSource(package, directory, origin)`:

| Origin         | Directory                                   | Package   | IDs                          |
|----------------|---------------------------------------------|-----------|------------------------------|
| `builtin`      | `sources/rules/sets/<set>/`                 | `jccs`    | `jccs:<set>/category/name`   |
| `addon:<name>` | package data `rulesets/<set>/` of the addon | `<name>`  | `<name>:<set>/category/name` |
| `custom`       | `.JCCS/<rules_dir>/`                        | `project` | `project:category/name`      |

`RuleDefinition.builtin: bool` becomes `origin: str` with properties `builtin`, `from_addon`, `custom` (REG-07).
Every consumer of `builtin` switches:

| Consumer                                     | Behaviour with addon rules                                                    |
|----------------------------------------------|-------------------------------------------------------------------------------|
| `catalog.py` name collision                  | a custom rule may not reuse the name of any built-in or addon rule            |
| `rule --delete`, `--reset`, `--set`, toggles | refused for addon rules, like built-in ones (`--duplicate` to customise)      |
| `explain/links.py:reference_link`            | `docs_url` of the rule, else the manifest template, else none                 |
| `explain` lists                              | grouped by package                                                            |
| `incremental.py:_source_hash`                | empty for built-in and addon rules (covered by the fingerprint, ADD-11)       |
| `jccs addons --test`                         | examples of addon rules under `addons/<name>/rules/<set>/...` (plan 18 §12.3) |

### 5.2 Rule schema 4

| Key                | Section     | Meaning                                                                                 |
|--------------------|-------------|-----------------------------------------------------------------------------------------|
| `language`         | `[rule]`    | Language of the rule; default `c` (all schema 2 and 3 files are C rules)                |
| `requires`         | `[rule]`    | Packages and versions the rule needs (`python>=1.2`); refused at load when absent       |
| `kind`, `fix.kind` | `[check:*]` | Qualified names accepted (section 2)                                                    |
| `[standard]`       | section     | Generic reference to the style guide the rule enforces: `name`, `ref`, `version`, `url` |

- `[epitech]` stays valid for C rules (`ref`, `version`, `banana`, `manual_part`); it is the vanilla spelling of
  `[standard]` with `name = Epitech C Coding Style` (REG-08). An addon rule uses `[standard]` (`name = PEP 8`,
  `ref = E501`); its `ref` becomes the rule code when `code` is not set, like `[epitech] ref` today.
- `applies_to` accepts the file kinds of the rule's language, `<language>:*` and `<language>` alone (plan 20 §3.1;
  the aliases `c` and `make` keep their 2.2.0 meaning); default: every kind of the rule's language (for `c`: `c, h`,
  as in 2.2.0).
- `RULE_SCHEMA_VERSION = "4"`, `SUPPORTED_RULE_SCHEMAS = ("2", "3", "4")`, `RULE_KEY_SCHEMAS` gains `language`,
  `requires` and the `[standard]` section (REG-09). Built-in rules are rewritten to schema 4 only when they change.
  Schema 5 (3.4.0: `where.field.<name>`, `where.min_lines`) is the current `RULE_SCHEMA_VERSION`; schemas 2 to 4
  still load.

### 5.3 Selection across packages

| Selector                           | Selects                                                                         |
|------------------------------------|---------------------------------------------------------------------------------|
| `*`                                | every rule of the selected sets of the checked languages, and the custom rules  |
| `jccs:*`                           | every rule of the selected vanilla sets                                         |
| `jccs:linux/*`                     | every rule of the set `linux` (when not selected: adds them, plan 22 SET-09)    |
| `jccs:epitech/functions/*`         | a category of a set                                                             |
| `python:*`                         | every rule of the selected sets of the addon `python`                           |
| `project:*`, `project:naming/*`    | custom rules of the project                                                     |
| `language:python`                  | every selected rule whose `language` is `python`, whatever its package (REG-10) |
| `C-F4`, `PYPEP8-N801`, `CLINUX-L1` | a rule by code (codes are unique per language, section 5.4)                     |

`[rule:jccs:epitech/functions/number_of_lines]` and `[override:<glob>]` accept these selectors. A rule of a language
that is not checked is dormant (plan 18, section 10.2).

### 5.4 Codes and aliases

Every ruleset declares a code prefix and every code of the set MUST start with it (plan 22, SET-07): `C-` for
`epitech`, `CLINUX-` for `linux`, `CGNU-` for `gnu`, `PYPEP8-` for `python:pep8`. Codes and aliases are unique per
language; a collision is `AddonConflictError` (REG-13).

## 6. Fixers

- `jccs_api.fixers.Fixer` keeps `kind`, `description`, `propose(context)`; it gains `languages` (default `("c",)`
  for vanilla layout fixers, `("*",)` for text fixers) (REG-11).
- `FixContext.unit` becomes `Unit | None` (plan 20).
- `fix = safe` on a check of a language without a verifier is refused at load (plan 20, LANG-09).
- The fixer registry is validated against the checks: a `fix.kind` of a language the fixer does not support is a
  load error.
- The JarTest rule "every fixer is used by a rule" applies per package (vanilla in JCCS, each addon in its suite
  through `check_fixers`).

## 7. Presets

### 7.1 Sources and names

| Source   | Folder                                        | Name written                | Origin shown by `--list-presets` |
|----------|-----------------------------------------------|-----------------------------|----------------------------------|
| built-in | `sources/configs/presets/`                    | `epitech` or `jccs:epitech` | `built-in`                       |
| addon    | package data `presets/` of an installed addon | `<addon>:<name>`            | `addon:<name>`                   |
| global   | `~/.JCCS-global/presets/`                     | `<name>`                    | `global`                         |
| file     | a path                                        | -                           | `file`                           |

- `PresetSource.ADDON` is new; `find_preset` resolves `<addon>:<name>` in the addon folder only, so a global preset
  can never shadow an addon preset (REG-12).
- A preset of an addon has `[preset] name = <name>` (bare) and is presented qualified.
- `extends` accepts qualified names: `extends = python:pep8`, `extends = epitech`. A preset extending an addon
  preset needs that addon installed.
- Writing a preset (`init`) adds `[addons] enable` for every addon of its chain (plan 18, section 7.5) and keeps
  `[jccs] version = 3` when it sets addon sections.

### 7.2 Presets that drop C

An addon preset MAY set `[jccs] languages = python`: the written `.jccs.ini` checks only Python, every vanilla C
and Make rule is dormant, and the `epitech` `[limits]` are not inherited unless the preset extends `epitech`. The
presets of `jccs-python` and `jccs-cpp` do so (`python:pep8`, `cpp:core`); those of `jccs-typescript` set no
`languages` (TS-14). The sample addon ships `sample:relaxed` and `sample:strict`, which set no `languages`; no
official preset extends `epitech`.

## 8. Consumers

| Consumer                      | Change                                                                                                                                |
|-------------------------------|---------------------------------------------------------------------------------------------------------------------------------------|
| `explain`                     | Resolves qualified rule IDs, codes and error codes; groups `--list` by package                                                        |
| `rule --list/--show/--search` | Columns `package`, `language`; `--category python:naming`                                                                             |
| `rule --create`               | `--language <name>` writes `language =` and a schema 4 skeleton (`render_rule_skeleton`)                                              |
| completion                    | Rule names, categories, codes and presets of installed addons embedded at generation (plan 18, section 11.9); qualified forms offered |
| `scripts/generate_docs.py`    | Vanilla pages unchanged; `jccs_api.docs.generate_rule_pages` for addons                                                               |
| `info --rules-count`          | `by_package` and `by_language`                                                                                                        |
| self-test                     | Vanilla only; `jccs addons --test` runs the rule examples of installed addons (plan 18 §12.3)                                         |

## 9. Tests

| Test                               | Checks                                                                                           |
|------------------------------------|--------------------------------------------------------------------------------------------------|
| `JT_RULES_JCCS_Registry`           | Registration, freeze, collisions, resolution order, suggestions across packages                  |
| `JT_RULES_JCCS_Schema4`            | `language`, `requires`, `[standard]`, qualified `kind` and `fix.kind`, schemas 2 and 3 unchanged |
| `JT_RULES_JCCS_Selectors`          | `jccs:*`, `<addon>:*`, `language:<name>`, codes, dormant rules                                   |
| `JT_RULES_JCCS_PrimitiveLanguages` | Language and layer refusals, vocabulary validation of `where.*`                                  |
| `JT_FIXERS_JCCS_Registry`          | Fixer registry, no `FIX_KINDS`, safe refused without a verifier                                  |
| `JT_SETUP_JCCS_Presets` (extended) | Addon presets, qualified `extends`, `init` enabling the addon, presets dropping C                |
| Existing rule and fixer tests      | Unchanged with vanilla only                                                                      |

## 10. Decisions

| ID       | Topic              | Decision                                                                                                                         | Status      |
|----------|--------------------|----------------------------------------------------------------------------------------------------------------------------------|-------------|
| `REG-01` | Registries         | One registry each for primitives, fixers, rules, presets, error codes, keyed by qualified names                                  | partial     |
| `REG-02` | Separator          | `<package>:<name>` everywhere; `jccs` is the vanilla package                                                                     | implemented |
| `REG-03` | Bare names         | Vanilla first; inside an addon rule, the addon first then vanilla                                                                | implemented |
| `REG-04` | Lifecycle          | Built once per run, vanilla then addons in `requires` order, then frozen                                                         | implemented |
| `REG-05` | `FIX_KINDS`        | Removed; fixer names come from the registry                                                                                      | implemented |
| `REG-06` | Generic primitives | Kinds come from the rule; defaults use the common vocabulary                                                                     | implemented |
| `REG-07` | Rule origin        | `origin` (`builtin`, `addon:<name>`, `custom`) replaces `builtin: bool`                                                          | implemented |
| `REG-08` | `[standard]`       | Generic style-guide reference; `[epitech]` stays as its vanilla spelling                                                         | implemented |
| `REG-09` | Rule schema 4      | `language`, `requires`, `[standard]`, qualified names; schemas 2 and 3 still read                                                | implemented |
| `REG-10` | Language selector  | `language:<name>` selects rules by language, across packages                                                                     | implemented |
| `REG-11` | Fixer languages    | Fixers declare languages; safe fixes need a verifier for the language                                                            | implemented |
| `REG-12` | Addon presets      | `<addon>:<name>`, resolved only in the addon; `extends` accepts qualified names; no language alias (`c:epitech` is not accepted) | implemented |
| `REG-13` | Code prefixes      | Enforced per ruleset (plan 22, SET-07); codes unique per language                                                                | implemented |

## 11. Invariants and limits

INVARIANT: every rule, primitive, fixer, preset and error code of a run has exactly one qualified name and one
           origin (`JT_RULES_JCCS_Registry`).
INVARIANT: rule files of schemas 2 and 3 load and behave exactly as in 2.2.0.
INVARIANT: a bare name in a vanilla or custom rule never resolves to addon code.
LIMIT:     custom rules (`.JCCS/rules/`) can use addon primitives only when the addon is enabled; such a rule fails to
           load on a machine without the addon.
TODO:      per-package rule documentation index in `docs/reference/rules/README.md` (links to addon sites).
TODO:      registries of rules, presets and error codes (REG-01): `sources/registries/registry.py:Registry` serves the
           primitives and the fixer names only (`devs/docs/sources/registries.md`).
TODO:      `Primitive.spans_files` (section 4.1): the checks that span the file set are still listed in
           `sources/engine/runner.py:FILE_SET_CHECKS`.

## 12. Open questions

None: decided on 2026-12-10 (no `c:epitech` alias, enforced code prefixes per ruleset, REG-12 and REG-13).
