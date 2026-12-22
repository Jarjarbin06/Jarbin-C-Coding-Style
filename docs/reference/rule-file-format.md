# Rule file format

[Documentation](../README.md) › Reference › Rule file format

The schema of rule files and ruleset files: every section and key, the value types, the check primitives, and what
**JCCS** verifies when it loads a rule. Built-in rules and custom rules use the same format. For a walkthrough, read
[Write a custom rule](../guides/custom-rules.md).

## Contents

- [Files and names](#files-and-names)
- [Syntax](#syntax)
- [`[rule]`](#rule)
- [`[standard]`](#standard)
- [`[epitech]`](#epitech)
- [`[argument:<name>]`](#argumentname)
- [`[check:<id>]`](#checkid)
- [Primitives](#primitives)
- [Value lists](#value-lists)
- [`[example:<id>]`](#exampleid)
- [Load-time checks](#load-time-checks)
- [Complete example](#complete-example)
- [Ruleset files](#ruleset-files)
- [See also](#see-also)

## Files and names

| Item                   | Rule                                                                                                            |
|------------------------|-----------------------------------------------------------------------------------------------------------------|
| Location               | `<directory>/<category>/<name>.ini`, exactly one level of category folders                                      |
| Custom rules           | `<directory>` is `rules_dir` of the [configuration file](configuration-file.md#paths), `.JCCS/rules` by default |
| Built-in rules         | `sources/rules/sets/<set>/` of the **JCCS** checkout, one folder per [ruleset](#ruleset-files)                  |
| `<category>`, `<name>` | snake_case: a lowercase letter, then lowercase letters, digits, `_`                                             |
| `id` key               | `<category>/<name>`, as the location                                                                            |
| Rule ID                | `jccs:<set>/<category>/<name>` for a built-in rule, `project:<category>/<name>` for a custom rule               |
| Encoding               | UTF-8                                                                                                           |

- The package and the ruleset of the ID come from the folder the file is loaded from, so moving a rule between
  rulesets never edits its file.
- No two rules of a language share a code, and no two rules share an alias, except one case: a custom rule may take
  the code of a built-in rule as its alias (what `jccs rule --duplicate` writes).
- The code of a built-in rule starts with the prefix of its ruleset (`C-`, `CLINUX-`, `CGNU-`). The `code` of a custom
  rule starts with `[rules] custom_prefix` of the configuration (`PRJ-` by default).
- `jccs rule --create <category> <name>` writes a valid skeleton with every key present. Add
  `--language <language>` for a rule of another language than C.

## Syntax

Rule files use a strict INI dialect, different from the configuration file.

| Element          | Form                                                                         |
|------------------|------------------------------------------------------------------------------|
| Section          | `[name]`; a section name appears once                                        |
| Key              | `key = value`; lowercase, dotted parts allowed (`fix.kind`, `where.node`)    |
| Comment          | A whole line starting with `#` or `;`                                        |
| Empty value      | `key =` means "not set": the default applies                                 |
| List             | Comma-separated on one line, or one item per indented line                   |
| Boolean          | `true` or `false`                                                            |
| Multi-line value | Following lines indented with spaces or a tab                                |
| Code line        | Indented line starting with `\|`: the rest of the line is kept byte for byte |
| Code escapes     | `\t` tab, `\r` carriage return, `\s` space, `\\` backslash                   |

- A value is either all code lines or all plain lines; mixing them is refused.
- Duplicate sections, duplicate keys, keys outside a section and indented lines outside a value are refused.
- In code lines, braces are literal: write `{` and `}` as is.

## `[rule]`

Required. Metadata of the rule.

| Key              | Type                               | Default                    | Effect                                                     |
|------------------|------------------------------------|----------------------------|------------------------------------------------------------|
| `schema`         | `2` to `6`                         | required                   | Schema version; any other value is refused                 |
| `id`             | `<category>/<name>`                | required                   | Must match the file location                               |
| `code`           | text                               | `[epitech] ref`, else `id` | Code shown in reports                                      |
| `title`          | text                               | `<name>`, capitalised      | Short title in lists and reports                           |
| `summary`        | text                               | empty                      | One-paragraph description                                  |
| `rationale`      | text                               | empty                      | Why the rule exists; SARIF `help`, `jccs explain`          |
| `advice`         | text                               | empty                      | How to fix a finding by hand; schema 3, since 2.2.0        |
| `applies_to`     | list of [file kinds](#value-lists) | every kind of the language | Files the checks run on                                    |
| `severity`       | `info`, `minor`, `major`, `fatal`  | required                   | Severity of every check that does not set its own          |
| `detection`      | `automatic`, `heuristic`, `manual` | `automatic`                | Default detection of the checks                            |
| `status`         | `preview`, `stable`, `deprecated`  | `preview`                  | `preview` rules are off until enabled                      |
| `since`          | text                               | empty                      | Version that added the rule                                |
| `deprecated_by`  | text                               | empty                      | Rule that replaces this one                                |
| `aliases`        | list                               | empty                      | Extra selectors, e.g. an older code                        |
| `tags`           | list                               | empty                      | Keywords for `jccs rule --search` and SARIF                |
| `docs_url`       | text                               | empty                      | SARIF `helpUri`; `--explain` falls back to the reference   |
| `suppressible`   | boolean                            | `true`                     | Recorded; forced to `false` for `fatal` rules              |
| `requires_jccs`  | version constraint, e.g. `>=2.1`   | empty                      | With an older **JCCS**, the rule is skipped with a warning |
| `supersedes`     | list of rule IDs                   | empty                      | Rules turned off while this one is active                  |
| `conflicts_with` | list of rule IDs                   | empty                      | Rules that cannot be active together with this one         |
| `rulesets`       | list of ruleset names              | empty                      | Custom rules only: the rulesets it runs with; schema 4     |
| `language`       | `c`, `make` or an addon language   | see below                  | Language of the files the rule checks; schema 4, 3.0.0     |
| `requires`       | list of requirements               | empty                      | Packages the rule needs; schema 4, 3.0.0                   |

- A rule with `status = stable` needs at least one `good` and one `bad` example.
- **`schema`:** write `5`, the schema of `jccs rule --create` since 3.4.0. Schema `2`, `3` and `4` files still load:
  a schema 2 file refuses `advice`, a schema 2 or 3 file refuses `rulesets`, `language`, `requires` and
  [`[standard]`](#standard), and a file older than schema 5 refuses the check keys `where.field.<name>` and
  `where.min_lines`.
- **`code`:** not set, the rule is named by its ID in reports.
- **`applies_to`:** since 3.0.0, names kinds of the language of the rule, or `other`: a C rule takes `c`, `h`, `c:*`
  or `other`, not `make`. Another language's kind is refused when the rule loads. Not set, the rule checks every kind
  of its language (`c, h` for C, `make` for Make). `any` still means every file, whatever its language.
- **`language`:** the language of the rule. In a built-in rule it can only repeat the language of its ruleset. In a
  custom rule, not set, the language is the one that `applies_to` names (`applies_to = make` makes a Make rule),
  else C; `applies_to` naming kinds of two languages is refused. The language also limits the
  [primitives](#primitives) the checks can use. A language of an addon works only while the project enables that
  addon (see [Use addons](../guides/addons.md)).
- **`requires`:** each item is a package name, optionally followed by a version constraint (`jccs>=3.0`). The
  packages are `jccs`, the running **JCCS**, and the addons loaded for the project. The rule is refused when a
  package is not loaded or its version does not match. A comma inside a constraint stays in its item:
  `requires = jccs>=1.0,<4, python>=1.0` holds two items, `jccs>=1.0,<4` and `python>=1.0`.
- **`supersedes`, `conflicts_with`:** a `<category>/<name>` names a rule of the same ruleset (or of the project, for
  a custom rule); a qualified ID names any rule.
- **`rulesets`:** a custom rule runs whatever the ruleset of its language, unless `rulesets` lists the ones it runs
  with (`rulesets = linux, gnu`). A built-in rule refuses the key.
- **`rationale`:** 1 to 4 sentences on why the rule exists, not what it checks (that is `summary`). Keep the first
  sentence under 100 characters: `jccs check --explain` shows it alone. **JCCS** does not enforce the length. Without
  a rationale, `jccs explain` shows the `summary` under **Why**.
- **`advice`:** what to change in the code by hand, in one or two sentences. `jccs explain` prints it in its **Fix**
  section, after the safe fix if there is one. With `jccs check --explain`, the `json`, `sarif` and `html` reports
  show it too.
- `deprecated` rules stay active by default.
- `suppressible = false` keeps inline directives from suppressing the rule (since 3.5.0); it is forced to `false` for
  a `fatal` rule. See [Suppress findings in the code](../guides/suppressing-findings.md).

## `[standard]`

Optional, schema 4. The section of the published style guide the rule follows.

| Key   | Type | Default | Effect                                                                       |
|-------|------|---------|------------------------------------------------------------------------------|
| `ref` | text | empty   | Section of the guide, e.g. `2) Breaking long lines and strings`; shown by `jccs rule --show` and the rule pages |

The rules of the `linux` and `gnu` rulesets cite their guide here; the rules of `epitech` use [`[epitech]`](#epitech).

## `[epitech]`

Optional. Link to the **Epitech C Coding Style**.

| Key           | Type                      | Default | Effect                                                |
|---------------|---------------------------|---------|-------------------------------------------------------|
| `ref`         | text, e.g. `C-F4`         | empty   | Official code; also a selector and the default `code` |
| `version`     | integer                   | empty   | Version of the coding-style document                  |
| `banana`      | `full`, `partial`, `none` | empty   | Support level stated by the document                  |
| `manual_part` | text                      | empty   | What a human still has to check                       |

## `[argument:<name>]`

Optional, repeatable. A typed value that users can change in `[rule:<id>]` of the
[configuration file](configuration-file.md#ruleid) or with [`--override`](cli/check.md#--override). `<name>` is
snake_case.

| Key                | Type                            | Default  | Effect                                                                   |
|--------------------|---------------------------------|----------|--------------------------------------------------------------------------|
| `type`             | one of the argument types below | required | Type of the value                                                        |
| `default`          | value of that type              | required | Value when nobody changes it; may be empty for `str`, `list`, `word_set` |
| `min`              | number                          | empty    | Smallest accepted number (`int`, `float`, their lists)                   |
| `max`              | number                          | empty    | Largest accepted number                                                  |
| `choices`          | list                            | empty    | Accepted values; required for `enum`, also applied to list items         |
| `item_type`        | argument type                   | `str`    | Type of each item of a `list`                                            |
| `description`      | text                            | empty    | Shown by `jccs rule --show`                                              |
| `editorconfig`     | `.editorconfig` property        | empty    | Property that may set the value (schema 6, since 3.9.0)                  |
| `editorconfig.min` | number                          | empty    | Smallest value taken from `.editorconfig` (`int` arguments)              |
| `editorconfig.max` | number                          | empty    | Largest value taken from `.editorconfig` (`int` arguments)               |

| Type       | Value                                                                                           |
|------------|-------------------------------------------------------------------------------------------------|
| `int`      | Integer, optional sign                                                                          |
| `float`    | Finite number                                                                                   |
| `bool`     | `true` or `false`                                                                               |
| `str`      | Text, surrounding spaces removed                                                                |
| `enum`     | One of `choices`                                                                                |
| `regex`    | Python regular expression, at most 1000 characters                                              |
| `list`     | Items of `item_type`                                                                            |
| `glob`     | Non-empty path glob                                                                             |
| `path`     | Non-empty path, relative to the directory of the defining file                                  |
| `template` | Multi-line text with `{name}` placeholders; `{{` and `}}` are literal braces                    |
| `word_set` | Words, lowercased; or `file:<path>`, one word per line, `#` comments, relative to the rule file |

An argument with `editorconfig` takes the value the project's `.editorconfig` files give to the files of the rule's
language, when `[rule:<id>]` and `--override` leave it alone and the value lies within `editorconfig.min` and
`editorconfig.max`; otherwise it keeps its value and the run prints a warning (see
[Use .editorconfig](../guides/configuration.md#use-editorconfig)). Give the bounds the standard of the rule allows:

| Property                   | Argument type |
|----------------------------|---------------|
| `max_line_length`          | `int`         |
| `indent_size`              | `int`         |
| `tab_width`                | `int`         |
| `insert_final_newline`     | `bool`        |
| `trim_trailing_whitespace` | `bool`        |
| `indent_style`             | `enum`        |
| `end_of_line`              | `enum`        |

```ini
[argument:max_line_length]
type = int
default = 79
min = 1
description = Longest code line, in characters.
editorconfig = max_line_length
editorconfig.min = 79
editorconfig.max = 99
```

## `[check:<id>]`

Required, at least one, repeatable. One check run by a primitive. `<id>` is snake_case and unique in the rule.

| Key           | Type                                                      | Default           | Effect                                          |
|---------------|-----------------------------------------------------------|-------------------|-------------------------------------------------|
| `kind`        | [primitive](#primitives)                                  | required          | What the check runs; `<package>:<name>` too     |
| `entry`       | -                                                         | empty             | Reserved; must stay empty                       |
| `description` | text                                                      | empty             | Shown by `jccs rule --show`                     |
| `severity`    | `info`, `minor`, `major`, `fatal`                         | rule `severity`   | Severity of this check                          |
| `detection`   | `automatic`, `heuristic`, `manual`                        | rule `detection`  | `manual` requires `kind = manual_review`        |
| `applies_to`  | list of [file kinds](#value-lists)                        | rule `applies_to` | Files this check runs on                        |
| `target`      | target of the primitive                                   | primitive default | What the primitive looks at                     |
| `where.<key>` | see below                                                 | empty             | Narrows the selection                           |
| `report`      | `each`, `once_per_line`, `once_per_node`, `once_per_file` | `each`            | How many diagnostics one place can get          |
| `message`     | text with placeholders                                    | primitive message | Text of the diagnostic                          |
| `fix`         | `none`, `safe`, `unsafe`                                  | `none`            | Whether the check can be fixed by `--fix`       |
| `fix.kind`    | fix kind, or `<package>:<fix kind>`                       | empty             | Fixer to run; required when `fix` is not `none` |
| `<parameter>` | type of the primitive parameter                           | primitive default | Primitive-specific setting                      |

**Parameters.** A parameter value is a literal of the parameter type, or `@<argument>` to use the effective value of
an argument of the rule. The types must be compatible; this is checked when the rule loads.

**`where.*` keys.** Each primitive accepts the subset listed in [Primitives](#primitives); `where.file_kind` is
accepted by every primitive.

| Key                  | Value                                                           |
|----------------------|-----------------------------------------------------------------|
| `where.file_kind`    | List of [file kinds](#value-lists)                              |
| `where.context`      | List of [contexts](#value-lists): only inside them              |
| `where.not_context`  | List of contexts: never inside them                             |
| `where.node`         | List of [node kinds](#value-lists)                              |
| `where.name`         | Regular expression on the name of the item                      |
| `where.storage`      | `static`, `extern`, `none`, `not static`                        |
| `where.field.<name>` | List of values: the field `<name>` of the node is one of them   |
| `where.min_lines`    | Positive integer: the node spans at least this number of lines  |

Since 3.4.0, `where.field.<name>` and `where.min_lines` select the nodes of `manual_review`, `node_forbid` and
`node_metric` (the counted nodes of a `count:<node kind>` measure). They need `schema = 5`:

- `<name>` is a field of the nodes of the language, a lowercase identifier: **JCCS** does not check that the field
  exists, since every language has its own.
- A value is compared with the field written as text: `true` or `false` for a boolean, `none` for a missing field, the
  text as written for a string or a token. Several values accept any of them; several `where.field.<name>` keys must
  all match.
- `where.min_lines = 40` keeps the nodes from their first to their last line that span 40 lines or more.

```ini
[check:long_int_functions]
kind = manual_review
target = function_definition
where.field.return_type = int
where.min_lines = 5
question = Can {name} be split into shorter functions?
```

In a rule of severity `minor`, with `code = PRJ-L1`, `jccs check --only PRJ-L1` reports:

```text
src/main.c:8:1: minor [PRJ-L1] Can long_one be split into shorter functions? (to review)
```

The 6-line `int long_one(int a)` is selected. The 4-line `int short_one(void)` and the 6-line `char other(int a)` of
the same file are not.

On an addon language, a context that only the position of a node gives, such as `condition`, comes from its frontend
(see [Positional contexts](../addons/frontend.md#positional-contexts)).

**Message placeholders.** `{code}`, `{check}`, `{path}`, `{line}`, `{column}`, `{name}`, `{value}`, `{limit}`, the data
keys of the primitive, and the argument names of the rule. Write a literal brace as `{{` or `}}`. An unknown
placeholder is refused.

**Fix kinds.** An unknown `fix.kind` is refused, and the message lists every fix kind of the running **JCCS**. These
fix every language: `ensure_final_newline`, `indent_with_spaces`, `normalize_line_endings`, `remove_blank_line`,
`remove_leading_blank_lines`, `remove_unused_suppression`, `round_indentation`, `strip_trailing_whitespace`,
`trim_trailing_blank_lines`. `insert_epitech_header` fixes C and Make, because it changes the opening comment only.
Every other fix kind fixes C only: `add_const`, `add_static`, `blank_after_declarations`, `bool_literals`,
`break_before_operator`, `close_token_gap`, `column_one`, `comment_conditional`, `comment_sentences`,
`define_to_enum`, `explicit_int`, `fix_braces`, `fix_spacing`, `gnu_message_text`, `header_file_name`,
`hoist_condition_assignment`, `hoist_declaration`, `include_instead_of_declaration`, `indent_directive`,
`indent_with_tabs`, `insert_file_header`, `insert_function_comment`, `insert_include_guard`, `insert_kernel_doc`,
`insert_variable_comment`, `join_continued_lines`, `join_else_if`, `join_string`, `kernel_alloc`, `kernel_macros`,
`logic_to_if`, `macro_body`, `move_body_comment`, `move_declaration_up`, `move_export`, `place_braces`,
`place_form_feed`, `prototype_form`, `reflow_block_comment`, `reindent_line`, `remove_modeline`, `rename_identifier`,
`replace_escape_e`, `separate_functions`, `split_asm_template`, `split_assignments`, `split_comma_statement`,
`split_declaration`, `split_record_declaration`, `split_statements`, `standard_keyword`, `ternary_to_if`,
`void_parameter_list`, `warn_once`. Since 3.0.0, `fix = safe` is refused in the rules of a language whose frontend
has no fix verifier; Make has one since 3.5.0. Since 3.4.0, unsafe documentation templates (`fix = unsafe`; see
[Fixing](../guides/fixing.md#apply-unsafe-fixes)) include `comment_conditional`, `insert_epitech_header`,
`insert_file_header`, `insert_function_comment`, `insert_kernel_doc` and `insert_variable_comment`. A fixer of an
enabled addon is named `<addon>:<fix kind>`, such as `fix.kind = sample:lowercase_keyword`; `jccs check --fix` runs it
like a built-in fixer. See [Primitives and fixers](../addons/primitives-and-fixers.md#write-a-fixer).

## Primitives

The values of `kind`, also accepted as `jccs:<kind>`. Parameters marked *required* must be set in the check.
`kind = python` and `kind = plugin` are reserved and refused. A primitive of an enabled addon is named
`<addon>:<kind>`, such as `kind = sample:statement_count`; `jccs addons --check <addon>` loads them all.

Since 3.0.0, a primitive accepts the rules of some languages only. `path_pattern`, `content_sniff`, `text_regex` and
`line_metric`, which read paths or lines, accept every language. `manual_review`, `token_forbid`, `node_forbid`,
`node_metric` and `naming` accept every language whose frontend provides what the check needs: `manual_review` on
`file` and `naming` on `path_component` need lines only, so they work on Make too; the other targets need tokens or a
syntax tree (for an addon language, see [Primitives and fixers](../addons/primitives-and-fixers.md#built-in-primitives-on-an-addon-language)).
On an addon language, the targets, `where.node`, `where.context` and the kinds of these primitives are names of the
vocabulary of the language. Every other primitive reads C tokens or the C syntax tree and accepts C rules only: a Make
rule that uses one is refused when it loads.

| `kind`              | Layer      | `target`                                                                  | `where.*` (besides `file_kind`)                                                  | Parameters                                                                                                                                                                                                          |
|---------------------|------------|---------------------------------------------------------------------------|----------------------------------------------------------------------------------|---------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------|
| `path_pattern`      | repository | -                                                                         | `name`                                                                           | `patterns` (list of globs, *required*)                                                                                                                                                                              |
| `content_sniff`     | repository | -                                                                         | `name`                                                                           | `formats` (list of `elf`, `mach_o`, `pe`, `archive`, `c_source`, *required*)                                                                                                                                        |
| `text_regex`        | text       | -                                                                         | -                                                                                | `pattern` (regex, *required*), `on` (`bytes`, `text`, `line`), `mode` (`forbid`, `require`), `anchor` (`any`, `file_start`, `file_end`), `skip_empty_files` (bool)                                                  |
| `line_metric`       | text       | -                                                                         | -                                                                                | `max` (int, *required*), `measure` (`visual_columns`, `characters`, `bytes`), `tab_width` (int)                                                                                                                     |
| `blank_lines`       | syntax     | -                                                                         | -                                                                                | `region` (`file_start`, `file_end`, `between:function_definition`, `after:declarations`, `function_body`, *required*), `exact`, `min`, `max` (int)                                                                  |
| `token_forbid`      | tokens     | -                                                                         | `context`, `not_context`, `name`                                                 | `kinds` (list of token kinds), `values` (list)                                                                                                                                                                      |
| `directive`         | tokens     | -                                                                         | -                                                                                | `names` (list, *required*), `operand_pattern`, `operand_forbid` (regex), `forbid_continuation`, `require_literal_body`, `any_directive` (bool), `body_forbid` (list)                                                |
| `include_guard`     | tokens     | -                                                                         | -                                                                                | -                                                                                                                                                                                                                   |
| `node_metric`       | syntax     | `function_definition`, `function_declarator`, `struct_definition`, `file` | `name`, `storage`, `node`, `context`, `not_context`, `field.<name>`, `min_lines` | `measure` (`lines`, `body_lines`, `named_parameters`, `fields` or `count:<node kind>`, *required*), `min`, `max` (int)                                                                                              |
| `manual_review`     | syntax     | `file`, `function_definition`, `function_declarator`, `struct_definition` | `name`, `storage`, `context`, `not_context`, `field.<name>`, `min_lines`         | `question` (text), `variadic_only` (bool)                                                                                                                                                                           |
| `nesting_depth`     | syntax     | -                                                                         | -                                                                                | `counted` (list of node kinds, *required*), `max` (int, *required*)                                                                                                                                                 |
| `top_level_items`   | syntax     | -                                                                         | -                                                                                | `forbidden` (list of `function_definition`, `static_inline_function`, `prototype`, `typedef`, `record_declaration`, `extern_variable`, `variable_definition`, `macro`, `conditional_directive`, *required*)         |
| `global_mutability` | syntax     | -                                                                         | `name`                                                                           | `include_static_locals` (bool)                                                                                                                                                                                      |
| `spacing`           | syntax     | -                                                                         | -                                                                                | `classes` (list of `comma`, `semicolon`, `for_semicolon`, `keyword`, `else`, `call_paren`, `unary_operator`, `binary_operator`, `ternary_operator`, `separator`, `tab_separator`, `pointer_star`, `space_before_paren`, `operator_break`, *required*) |
| `brace_placement`   | syntax     | -                                                                         | -                                                                                | `check_open`, `check_close` (bool), `open_line` (`end`, `own`), `cuddle` (bool)                                                                                                                                     |
| `indentation`       | syntax     | -                                                                         | -                                                                                | `mode` (`tabs`, `multiple_of`, `block`, `preprocessor`, *required*), `unit` (int), `brace_levels` (int), `split_heads` (bool)                                                                                       |
| `naming`            | syntax     | `identifier`, `path_component`                                            | `name`                                                                           | `case.<class>` (regex), `require_word`, `forbid_names` (word set), `require_word_in`, `forbid_names_in` (list of classes), `exempt` (list)                                                                          |
| `literal_usage`     | syntax     | -                                                                         | -                                                                                | `allowed` (list)                                                                                                                                                                                                    |
| `type_accuracy`     | syntax     | -                                                                         | `name`                                                                           | -                                                                                                                                                                                                                   |
| `node_forbid`       | project    | -                                                                         | `name`, `storage`, `context`, `not_context`, `field.<name>`, `min_lines`         | `node` (list of node kinds, *required*), `pattern.parent`, `pattern.not_parent`, `pattern.ancestor`, `pattern.not_ancestor` (lists of node kinds), `pattern.fields` (list), `location` (`node`, `operator`, `name`) |
| `symbol_linkage`    | project    | -                                                                         | `name`                                                                           | `symbol_kinds` (list of `function`, `variable`), `exempt` (list)                                                                                                                                                    |
| `const_correctness` | project    | -                                                                         | `name`                                                                           | -                                                                                                                                                                                                                   |
| `column_one` | syntax | - | `name` | `items` (list of `function_name`, `function_brace`, `record_braces`, `function_body_openers`, *required*) |
| `token_regex` | syntax | - | `context`, `not_context` | `kinds` (list of `comment`, `string`, `char`, `whitespace`, *required*), `pattern` (regex, *required*) |
| `preceding_comment` | syntax | - | `name` | `items` (list of `function_definition`, `exported_function`, `file_scope_variable`, `static_local_variable`, *required*), `opener` (str), `export_macros` (regex) |
| `header_comment` | syntax | - | - | `mode` (`present`, `file_name`) |
| `conditional_comments` | tokens | - | - | `mode` (`endif`, `else`, `sense`, *required*), `short_lines` (int) |
| `result_checked` | syntax | - | - | `functions` (regex, *required*) |
| `freed_block_use` | syntax | - | - | `functions` (regex) |
| `shadowing` | project | - | `name` | - |
| `static_written` | syntax | - | `name` | - |
| `sentence_start` | tokens | - | - | - |
| `pointer_integer_cast` | syntax | - | - | `allowed` (list) |
| `tab_indentation` | syntax | - | - | `mode` (`spaces`, `levels`, `depth`, *required*), `tab_width` (int), `max` (int) |
| `token_gap` | syntax | - | - | `values` (list), `node` (list of node kinds), `before` (`none`, `any`), `after` (`none`, `any`) |
| `brace_usage` | syntax | - | - | `aspect` (`unnecessary`, `all_arms`, `loop_body`, *required*) |
| `block_comment` | tokens | - | - | `parts` (list of `opening`, `leading_star`, `closing`) |
| `prototype_form` | syntax | - | `name` | `aspect` (`extern`, `parameter_names`, *required*) |
| `typedef_kind` | syntax | - | `name` | `kinds` (list of `struct`, `union`, `enum`, `pointer`, `function_pointer`, `other`, *required*) |
| `bool_value` | syntax | - | - | `aspect` (`integer_value`, `double_negation`, `field`, *required*), `type_names` (list) |
| `asm_template` | tokens | - | - | `aspect` (`one_instruction_per_string`, `size`, *required*), `max` (int) |
| `split_string` | syntax | - | - | - |
| `export_placement` | syntax | - | - | `macros` (regex, *required*) |
| `specifier_body` | syntax | - | `name` | `specifier` (str, *required*), `max` (int, *required*) |
| `macro_shape` | tokens | - | - | `aspect` (`multiple_statements`, `control_flow`, `unused_parameters`, `void_cast`, `constant_parentheses`, `parameter_parentheses`, *required*) |
| `conditional_block` | syntax | - | - | `aspect` (`in_function`, `endif_comment`, *required*), `max_lines` (int) |

- Naming classes (`case.<class>`, `require_word_in`, `forbid_names_in`): `function`, `variable`, `constant`,
  `parameter`, `field`, `tag`, `typedef`, `enumerator`, `macro`, `macro_parameter`, `label`, `file`, `directory`.
- Data keys usable as placeholders: `question` (`manual_review`), `class` and `expected` (`naming`), `type`
  (`type_accuracy`).
- To see how a built-in rule combines these keys, open its file under the `builtin_rules` path of `jccs --paths`.

## Value lists

| Value       | Accepted values                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                  |
|-------------|--------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------|
| File kinds  | `c` or `c:source` (C sources), `h` or `c:header` (C headers), `make` or `make:makefile` (Makefiles), `other` (files of no language), `<language>:*` for every kind of a language (`c:*`), `any` for every kind, `other` included                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                 |
| Contexts    | `file_scope`, `function_body`, `function_header`, `control_header`, `for_header`, `condition`, `preprocessor`, `macro_body`, `comment`, `string`                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                 |
| Token kinds | `identifier`, `keyword`, `number`, `string`, `char`, `punctuator`, `whitespace`, `newline`, `comment`, `directive`, `header_name`, `line_splice`, `unknown`                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                      |
| Node kinds  | `translation_unit`, `function_definition`, `declaration`, `type_definition`, `declarator`, `function_declarator`, `init_declarator`, `parameter_list`, `parameter`, `struct_specifier`, `union_specifier`, `enum_specifier`, `field_declaration`, `enumerator`, `type_name`, `compound_statement`, `if_statement`, `for_statement`, `while_statement`, `do_statement`, `switch_statement`, `case_statement`, `labeled_statement`, `return_statement`, `break_statement`, `continue_statement`, `goto_statement`, `expression_statement`, `condition`, `for_init`, `for_update`, `assignment_expression`, `conditional_expression`, `logical_expression`, `binary_expression`, `unary_expression`, `update_expression`, `cast_expression`, `sizeof_expression`, `call_expression`, `subscript_expression`, `member_expression`, `comma_expression`, `parenthesized_expression`, `compound_literal`, `initializer_list`, `identifier`, `number_literal`, `string_literal`, `char_literal`, `error` |
| Storage     | `static`, `extern`, `none`, `not static`                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                         |

## `[example:<id>]`

Examples are small projects that the rule must pass (`good`) or fail (`bad`). `jccs rule --validate` runs the examples
of a file; `jccs test` runs those of the built-in rules. `<id>` is snake_case.

| Key           | Type                     | Default  | Effect                                                           |
|---------------|--------------------------|----------|------------------------------------------------------------------|
| `kind`        | `good`, `bad`            | required | Whether the example must produce no finding or the expected ones |
| `description` | text                     | empty    | Free text for readers of the file                                |
| `expect`      | list, one entry per line | empty    | Expected findings; required for `bad`                            |

An `expect` entry is `<path>:<line>:<column>:<check_id>`. With a single file in the example, `<path>:` may be left
out.

Each example has one or more file sections `[example:<id>:file:<path>]`, where `<path>` is relative and stays inside
the example:

| Key             | Type       | Default | Effect                                               |
|-----------------|------------|---------|------------------------------------------------------|
| `code`          | code lines | -       | File content, one `\|` line per source line          |
| `fixture`       | path       | -       | File copied byte for byte, relative to the rule file |
| `final_newline` | boolean    | `true`  | Whether a line break is appended to `code`           |

Exactly one of `code` and `fixture` is set.

## Load-time checks

**JCCS** refuses a rule file, with its path and line, in these cases. The command stops with exit code `3`.
`jccs rule --validate` reports the first load problem; once the file loads, it reports every other problem of the
table below the first one.

| Problem                                                                         | Example message                                                                                                            |
|---------------------------------------------------------------------------------|----------------------------------------------------------------------------------------------------------------------------|
| Wrong `schema`                                                                  | `Unsupported schema '1'. (This JCCS reads schemas 2, 3, 4, 5, 6.)`                                                         |
| `advice` in a schema 2 file                                                     | `The key 'advice' needs schema 3. (Set 'schema = 6'.)`                                                                     |
| `rulesets`, `language`, `requires` or `[standard]` in a schema 2 or 3 file      | `The key 'language' needs schema 4. (Set 'schema = 6'.)`                                                                   |
| `where.field.<name>` or `where.min_lines` in a file older than schema 5         | `The key 'where.min_lines' needs schema 5. (Set 'schema = 6'.)`                                                            |
| `editorconfig` keys in a file older than schema 6                               | `The key 'editorconfig' needs schema 6. (Set 'schema = 6'.)`                                                               |
| Unknown `.editorconfig` property                                                | `Unknown .editorconfig property 'line_width' for argument 'width'.`                                                        |
| Property of another type than the argument                                      | `The .editorconfig property 'insert_final_newline' needs an argument of type bool, not int.`                               |
| `editorconfig.min` or `.max` outside `min` and `max`                            | `The editorconfig bounds of argument 'width' lie outside its own bounds.`                                                  |
| Unknown `language`                                                              | `Unknown language 'rust'. (Languages: c, make.)`                                                                           |
| `applies_to` naming a kind of another language                                  | `File kind 'make' in applies_to belongs to language make, not c.`                                                          |
| `requires` naming a package that is not loaded, or a version it does not match  | `The rule requires python>=2.0, but python 1.4.0 is loaded.`                                                               |
| `code` of a custom rule without the custom prefix                               | `Code 'C-X1' of custom rule 'project:my_rules/no_todo' does not start with 'PRJ-'.`                                        |
| `id` different from the location                                                | `the file must be named other.ini to match id my_rules/other`                                                              |
| Unknown section or key, with a suggestion                                       | `Unknown key 'mde' for text_regex in [check:forbidden_word]. (Did you mean 'mode'?)`                                       |
| Invalid enumerated value                                                        | `Invalid severity 'high'. (Expected one of: info, minor, major, fatal.)`                                                   |
| Unknown or reserved `kind`, with a suggestion                                   | `Unknown primitive 'text_regx'. (Did you mean 'jccs:text_regex' or 'jccs:token_regex'?)`                                   |
| Primitive that does not accept the language of the rule                         | `Primitive jccs:spacing does not support language make. (Languages it supports: c.)`                                       |
| Check that needs a layer the language does not provide                          | `Language make provides TEXT only; jccs:node_metric needs SYNTAX.`                                                         |
| Kind or context unknown to the vocabulary of an addon language                  | `Invalid value for 'where.context': 'macro_body' is not a context of language sample. (Known: comment, string.)`           |
| `target` or `where.*` not supported by the primitive                            | `Invalid target 'file' for check 'forbidden_word'. (text_regex takes no target.)`                                          |
| Unknown `where.*` key, with a suggestion                                        | `Unknown key 'where.min_line' in [check:long_int_functions]. (Did you mean 'min_lines'?)`                                  |
| `where.field.<name>` whose name is not an identifier                            | `Invalid key 'where.field.1st': the field name must be an identifier. (Write where.field.<name> = <value>[, <value>...].)` |
| `where.min_lines` that is not a positive integer                                | `Invalid value for 'where.min_lines': expected a positive integer, not '0'.`                                               |
| Required parameter missing, invalid literal, unknown `@argument`                | `text_regex requires 'pattern' in [check:forbidden_word].`                                                                 |
| Unknown message placeholder                                                     | `Unknown placeholder '{nope}' in message.`                                                                                 |
| `fix` without `fix.kind`, unknown `fix.kind`                                    | `Check 'forbidden_word' has fix = safe but no fix.kind.`                                                                   |
| Fixer that does not fix the language of the rule                                | `Fixer sample:lowercase_keyword does not support language c. (Languages it supports: sample.)`                             |
| `fix = safe` in a rule of a language without fix verifier                       | `Check 'forbidden_word' has fix = safe, but language <language> has no fix verifier.`                                      |
| Manual check whose `kind` is not `manual_review`                                | `Check '<id>' is manual but its kind is '<kind>'.`                                                                         |
| Argument without type or default, enum without choices                          | `Argument '<name>' has no default value.`                                                                                  |
| Example without file, `bad` example without `expect`, unknown check in `expect` | `Expect entry '1:4:nope' names an unknown check.`                                                                          |
| `stable` rule without a good and a bad example                                  | `A stable rule needs at least one good and one bad example.`                                                               |
| Example whose result differs from `expect` (`--validate` only)                  | `example '<id>': ...`                                                                                                      |

Once the rule loads, `jccs rule --validate` also checks the rule in its project, as `jccs check` will use it:

| Problem                                                                  | Example message                                                                   |
|--------------------------------------------------------------------------|-----------------------------------------------------------------------------------|
| File not in the folder of its category, inside the rules directory       | `the file must be in a folder named team to match id team/lone (it is in misc/)`  |
| ID already defined by another file of the project                        | `the rule id project:team/no_todo is already used by <file>`                      |
| Code or alias already used by another rule                               | `Code 'PRJ-1' of 'project:team/other' is already used by 'project:team/no_todo'.` |
| `supersedes`, `conflicts_with` or `deprecated_by` naming an unknown rule | `'supersedes' names an unknown rule: team/nope`                                   |
| `rulesets` naming an unknown ruleset                                     | `'rulesets' names an unknown ruleset: bsd`                                        |
| Invalid `requires_jccs`                                                  | `invalid requires_jccs '>=abc': ...`                                              |
| A check that cannot run with the default argument values                 | `the rule cannot run: ...`                                                        |
| Invalid value for the rule in `[rule:<id>]` of the project configuration | `the project configuration sets an invalid value for this rule: ...`              |
| Configuration of the project that does not load                          | `the configuration of the project <root> does not load: ...`                      |

It also prints notes, which keep the file valid: the rule does not run in the project (preview, turned off, or
`rulesets` that the project does not use), an argument no check uses, no example, no summary, no rationale,
`deprecated_by` without `status = deprecated`, `requires_jccs` that the running **JCCS** does not meet, a file outside
the custom rules directory (`jccs check` does not load it), or a file outside any project. When a problem is found,
the examples do not run and a note says so.

Check a file before using it:

```bash
jccs rule --validate .JCCS/rules/my_rules/no_todo.ini
```

For the skeleton of `jccs rule --create my_rules no_todo` with `[check:forbidden_word]` set to `mde = forbid`, the
output is:

```text
/home/user/project/.JCCS/rules/my_rules/no_todo.ini:90: Unknown key 'mde' for text_regex in [check:forbidden_word]. (Did you mean 'mode'?)
```

## Complete example

The built-in rule `jccs:epitech/functions/number_of_lines` (`C-F4`), as shipped in
`sources/rules/sets/epitech/functions/`:

```ini
[rule]
schema = 6
id = functions/number_of_lines
title = Number of lines
summary = The body of a function is as short as possible and does not exceed 20 lines.
rationale =
    A short function fits on one screen and can be understood in a single read.
    Long bodies usually mix several tasks, which makes them harder to test, review and reuse.
advice =
    Move coherent groups of statements into helper functions with descriptive names.
applies_to = c, h
severity = major
detection = automatic
status = stable

[epitech]
ref = C-F4
version = 8
banana = full

[argument:max_lines]
type = int
default = 20
min = 1
description = Maximum number of lines of a function body (lines between its braces).

[check:body_lines]
kind = node_metric
target = function_definition
measure = body_lines
max = @max_lines
report = once_per_node
message = {code}: the body of '{name}' is {value} lines long (max {limit})

[example:good_1]
kind = good

[example:good_1:file:short.c]
code =
    |int main(void)
    |{
    |    printf("hello, world\\n");
    |    return 0;
    |}

[example:bad_1]
kind = bad
expect = 1:1:body_lines

[example:bad_1:file:long.c]
code =
    |void count_up(void)
    |{
    |    my_put_nbr(1);
    |    my_put_nbr(2);
    |    my_put_nbr(3);
    |    my_put_nbr(4);
    |    my_put_nbr(5);
    |    my_put_nbr(6);
    |    my_put_nbr(7);
    |    my_put_nbr(8);
    |    my_put_nbr(9);
    |    my_put_nbr(10);
    |    my_put_nbr(11);
    |    my_put_nbr(12);
    |    my_put_nbr(13);
    |    my_put_nbr(14);
    |    my_put_nbr(15);
    |    my_put_nbr(16);
    |    my_put_nbr(17);
    |    my_put_nbr(18);
    |    my_put_nbr(19);
    |    my_put_nbr(20);
    |    my_put_nbr(21);
    |}
```

- `max = @max_lines` feeds the argument to the `node_metric` primitive, so `max_lines = 25` in
  `[rule:C-F4]` of `jccs.ini` changes the limit.
- `{code}`, `{name}`, `{value}` and `{limit}` are filled for each finding.
- `rationale` and `advice` are multi-line values: their lines are joined with a space.
- `\\n` in a code line is the two characters `\n` of the C string.

## Ruleset files

A ruleset is a folder of rule files with a `ruleset.ini` at its root. The built-in rulesets live in
`sources/rules/sets/<set>/`; custom rules belong to no ruleset. The file uses the [syntax](#syntax) of rule files.

`[ruleset]`, required:

| Key           | Type                 | Default  | Effect                                                                   |
|---------------|----------------------|----------|--------------------------------------------------------------------------|
| `name`        | snake_case           | required | Name of the ruleset; must match its folder                               |
| `language`    | `c` or `make`        | required | Language its rules check                                                 |
| `title`       | text                 | `name`   | Display name                                                             |
| `summary`     | text                 | empty    | One line, shown by `jccs rule --list-rulesets` and the rule pages        |
| `code_prefix` | text, e.g. `CLINUX-` | required | Every rule code of the ruleset starts with it                            |
| `default`     | boolean              | `false`  | Whether it is the default ruleset of its language; one per language      |
| `silent`      | list of categories   | empty    | Categories the guide says nothing about, shown as not covered            |
| `follows`     | `<language>=<set>`   | empty    | A default ruleset selected only while that language uses that set; 3.0.0 |

`[standard]`, optional: `name`, `version` and `url` of the published guide the ruleset follows.

The file of the `linux` ruleset:

```ini
[ruleset]
name = linux
language = c
title = Linux kernel coding style
summary = The coding style of the Linux kernel: tabs of 8, 80 columns, K&R braces, short functions, plain naming.
code_prefix = CLINUX-
default = false
silent =

[standard]
name = Linux kernel coding style
version = Documentation/process/coding-style.rst
url = https://www.kernel.org/doc/html/latest/process/coding-style.html
```

The `make` ruleset holds the rules of the **Epitech C Coding Style** that apply to Makefiles. It is the default of its
language, but `follows` makes it run only while C uses `epitech`:

```ini
[ruleset]
name = make
language = make
title = Makefile rules of the Epitech C Coding Style
summary = The rules of the Epitech C Coding Style that apply to Makefiles: the standard header, Unix line endings and the 80-column limit.
code_prefix = C-
default = true
follows = c=epitech
silent =

[standard]
name = Epitech C Coding Style
version = 8
url =
```

- **`follows`:** with another ruleset of the followed language, the language of the ruleset has no ruleset and none of
  its rules runs, unless `--ruleset` or [`[rulesets]`](configuration-file.md#rulesets) selects it by name.
- **Codes:** two rulesets of different languages may share a prefix and codes. `jccs:make` uses `C-G1`, `C-G6` and
  `C-F3`, like `jccs:epitech`.

**JCCS** refuses, with exit code `3`, a `ruleset.ini` with an unknown section or key, a `name` that differs from its
folder, an unknown language, no `code_prefix`, a `follows` that is not `<language>=<set>`, two rulesets of one
language with the same prefix or both marked `default`, and a rule whose code does not start with the prefix.

## See also

- [Write a custom rule](../guides/custom-rules.md): create, validate and enable a rule step by step
- [`jccs rule`](cli/rule.md): `--create`, `--validate`, `--show` and the other rule commands
- [Configuration file](configuration-file.md): set rule arguments and severities per project
- [Rules](rules/README.md): every ruleset, and every built-in rule with its checks and arguments
- [Understand a rule](../guides/explaining.md): how `jccs explain` shows `rationale` and `advice`
