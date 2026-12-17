# 03: Rule system

Code:    sources/rules/, sources/constants.py, sources/engine/plan.py
Plans:   01-core-architecture.md, 02-cli-specification.md, 04-c-source-analysis.md, 05-configuration-system.md,
         06-diagnostic-system.md, 07-automatic-fixing.md, 09-performance.md, 11-testing-and-quality-assurance.md,
         15-explanations.md, 18-addon-system.md, 20-language-frontends.md, 21-extension-registries.md,
         25-inline-suppression.md
Checked: 2026-12-17
Status:  partial
Version: 2.0.0
Prefix:  RULE-

How rules are identified, declared in `.ini` files, built from a catalogue of primitives, executed, configured and
explained, and how they cover every rule of the Epitech C Coding Style v8.

## 1. Purpose and scope

Roadmap definition: define rule identifiers, categories, severity, metadata, execution, dependencies, configuration
and exceptions.

Hard requirement: the rule definition format MUST be able to express and run every rule of the Epitech C Coding
Style v8 (`resources/epitech_c_coding_style.pdf`), including the parts the official checker (Banana) leaves to human
review. Section 4 shows it rule by rule; section 9 shows complete files for the hardest shapes.

Goals:

- Rules are declared in `.ini` files and executed by the engine from that declaration. Adding a rule MUST NOT require
  a change to the engine.
- A rule is a set of checks. Each check uses a primitive from a fixed, versioned catalogue (section 7) configured by
  data.
- Rules created by `jccs rule --create` are usable immediately, with the same expressive power as built-in ones
  (`RULE-02`).
- A rule carries the text `jccs explain` and `check --explain` show: its summary, its rationale, its manual fix
  advice and an optional documentation link (section 6.6, 15-explanations.md).

Out of scope: how source is parsed (04-c-source-analysis.md), how config files merge (05-configuration-system.md),
the diagnostic data model (06-diagnostic-system.md), fix application (07-automatic-fixing.md), how explanations are
rendered (15-explanations.md).

## 2. Revisions

| Version | Area                     | Change                                                                                                                                                                                                  |
|---------|--------------------------|---------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------|
| v0.2    | Coverage                 | Full coverage matrix of the 41 numbered rules and 2 unnumbered sections (section 4)                                                                                                                     |
| v0.2    | Taxonomy                 | The 8 sections of the official document, already the directory names in `sources/rules/categories/` (kebab-case categories of `tree.md` dropped)                                                        |
| v0.2    | Identifiers              | snake_case directory and module names; official code as alias and display code (`RULE-01`)                                                                                                              |
| v0.2    | Rule file                | A rule is a set of `[check:*]` sections built from a catalogue of primitives, instead of one `[pattern]` per rule                                                                                       |
| v0.2    | Detection                | `automatic` / `heuristic` / `manual`; heuristic and manual checks emit review diagnostics (`RULE-13`)                                                                                                   |
| v0.2    | Examples                 | `\|`-prefixed lines with escapes, multi-file examples, byte-exact fixtures (`RULE-14`), instead of inline `code =` broken by indentation and `#`                                                        |
| v0.2    | Analysis contract        | Explicit list of facts the rules need, handed to 04-c-source-analysis.md (section 10)                                                                                                                   |
| v0.3    | Rules                    | All 41 numbered rules and language extensions shipped as `.ini` files, written from the letter of the v8 document                                                                                       |
| v0.3    | Catalogue                | 22 implemented primitives; `text_template` dropped (C-G1 uses an anchored `text_regex`); `line_statement_count`, `declaration_placement` folded into `node_forbid` virtual fields and `brace_placement` |
| v0.3    | Spacing                  | `classes` list of fixed classes, one per sentence of C-L3 and C-V3 (section 7.4), instead of a `space.<class>.before/after` table                                                                       |
| v0.3    | `node_forbid`            | `pattern.parent/not_parent/ancestor/not_ancestor` and generic `pattern.fields` conditions with virtual fields (section 7.5)                                                                             |
| v0.3    | Naming                   | `case.<class>` full-match regex per class, `require_word` / `forbid_names` word sets                                                                                                                    |
| v0.3    | Heuristic, manual checks | Always `severity = info` (`RULE-18`)                                                                                                                                                                    |
| v0.4    | Fixes                    | 13 fix primitives (`sources/fixers/`), 21 fixable checks (section 4.11); unknown `fix.kind` refused by the loader; examples verify their fixes                                                          |
| v0.5    | Explanations (2.2.0)     | `jccs explain` and `check --explain` reuse `[rule] rationale` and `[rule] docs_url`; every built-in rule MUST have a rationale (section 6.6)                                                            |
| v0.6    | Rule schema 3 (2.2.0)    | New `[rule] advice` key (manual fix advice); the loader reads schemas 2 and 3; every built-in rule is schema 3 with a rationale and an advice                                                           |
| v0.7    | Rule schema 4 (3.0.0)    | `[rule] language`, `[rule] requires`, `[standard]`, qualified `kind` and `fix.kind`; rule origins; addon rules; the reserved `plugin` kind gives way to addons (section 6.7, plans 18 and 21)           |
| v0.8    | Catalogue (3.0.0)        | 46 primitives: 24 new and new parameters of `spacing`, `brace_placement`, `indentation`, `node_forbid` for the complete `linux` and `gnu` sets (sections 7.3-7.5)                                       |
| v0.9    | Rule schema 5 (3.4.0)    | `where.field.<name>` and `where.min_lines` need schema 5; the loader reads 2 to 5; `rule --create` and every built-in rule use schema 5 (section 6.8)                                                   |

## 3. Inputs

- Epitech C Coding Style v8: 4 severities, 8 sections, 41 numbered rules, 2 unnumbered sections (Multiline
  statements, Language extensions), plus implicit rules (unwritten good practice, info level). Each rule carries a
  Banana support tag: fully checked, partially checked, or manual only.
- Rule directories: `files_organization`, `global_scope`, `functions`, `layout_inside_a_function_scope`,
  `variables_and_types`, `control_structures`, `header_files`, `advanced`, `extensions`.
- CLI (02-cli-specification.md): rules addressed by `<category> <rule>`, plus `--list`, `--create`, `--show`,
  `--set`, `--enable`, `--disable`, `--delete`, `--validate`, `--reset`, `--duplicate`, `--export`, `--import`,
  `--search`; 2.2.0 adds `jccs explain <code>` and `check --explain` (15-explanations.md).
- Legacy model (`RuleManager`, `level` 0-3, `VAR_<name>`): replaced, see 01-core-architecture.md §11.

Rule texts are paraphrased in rule files and docs, never copied verbatim from the official document.

## 4. Epitech v8 coverage matrix

### 4.1 Legend and totals

The shipped rule files (`sources/rules/sets/epitech/<category>/<name>.ini`, and `sources/rules/sets/make/` for
Makefiles) are the source of truth; these tables are derived from them, and `docs/reference/rules/` is generated from
them by `make docs`.

Legend. Sev: F fatal, Ma major, Mi minor, I info. Banana: support level stated by the document. Det: A automatic,
H heuristic, M manual (one letter per check). Checks without a severity in brackets use the rule severity; heuristic
and manual checks always report at `info` (`RULE-18`).

Totals: 42 rule files of the `epitech` set (41 numbered rules and language extensions), 84 checks. The Makefile
checks of C-G1 and C-F3, and since 3.4.0 C-G6 `carriage_return`, are the 3 rules of the `make` set, listed here
under their codes. Every numbered rule runs; manual parts produce review items. All 42 rules have `status = stable`
and `[epitech] version = 8`.

### 4.2 files_organization

| Code   | Rule ID                                         | Sev | Banana  | Files | Checks (`id`: primitive, parameters [selection])                                                                                                                                                                                                                                                                                                                                                       | Det     |
|--------|-------------------------------------------------|-----|---------|-------|--------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------|---------|
| `C-O1` | `files_organization/contents_of_the_repository` | Ma  | full    | any   | `compiled`: `path_pattern`: `patterns`=@compiled_patterns; `compiled_content`: `content_sniff`: `formats`=elf, mach_o, pe, archive; `temporary`: `path_pattern`: `patterns`=@temporary_patterns; `unnecessary`: `manual_review` (info): `question`=Is '{name}' necessary in the repository? [target `file`; kind other]                                                                                | A A A M |
| `C-O2` | `files_organization/file_extension`             | Ma  | none    | any   | `c_like_extension`: `path_pattern` (info): `patterns`=@source_patterns; `c_content`: `content_sniff` (info): `formats`=c_source [kind other]                                                                                                                                                                                                                                                           | H H     |
| `C-O3` | `files_organization/file_coherence`             | Ma  | partial | c, h  | `functions_per_file`: `node_metric`: `measure`=count:function_definition, `max`=@max_functions [target `file`]; `non_static_per_file`: `node_metric`: `measure`=count:function_definition, `max`=@max_non_static [target `file`; storage not static]; `logical_entity`: `manual_review` (info): `question`=Does {name} match a single logical entity, grouping only related functions? [target `file`] | A A M   |
| `C-O4` | `files_organization/naming_files_and_folders`   | Mi  | partial | c, h  | `snake_case`: `naming`: `case.file`=[a-z0-9_]+, `case.directory`=[a-z0-9_]+ [target `path_component`]; `vague_name`: `naming` (info): `forbid_names`=@vague_names, `forbid_names_in`=file [target `path_component`]; `meaning`: `manual_review` (info): `question`=Is the name of {name} (and of its folders) English, clear, precise, explicit and unambiguous? [target `file`]                       | A H M   |

### 4.3 global_scope

| Code    | Rule ID                                    | Sev | Banana | Files      | Checks (`id`: primitive, parameters [selection])                                                                                                                                                                                                                                                                                                                                                           | Det |
|---------|--------------------------------------------|-----|--------|------------|------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------|-----|
| `C-G1`  | `global_scope/file_header`                 | Mi  | full   | c, h, make | `c_header`: `text_regex`: `on`=text, `mode`=require, `anchor`=file_start, `pattern`=\A/\*\n\*\* EPITECH PROJECT, \d{4}\n\*\* \S.*\n\*\* File description:\n(?:\*\* .*\S.*\n)+\*/(?:\n\|\Z) [kind c/h]; `makefile_header`: `text_regex`: `on`=text, `mode`=require, `anchor`=file_start, `pattern`=\A##\n## EPITECH PROJECT, \d{4}\n## \S.*\n## File description:\n(?:## .*\S.*\n)+##(?:\n\|\Z) [kind make] | A A |
| `C-G2`  | `global_scope/separation_of_functions`     | Mi  | full   | c, h       | `between_functions`: `blank_lines`: `region`=between:function_definition, `exact`=1                                                                                                                                                                                                                                                                                                                        | A   |
| `C-G3`  | `global_scope/indentation_of_preprocessor` | Mi  | full   | c, h       | `directive_indent`: `indentation`: `mode`=preprocessor, `unit`=@indent_unit                                                                                                                                                                                                                                                                                                                                | A   |
| `C-G4`  | `global_scope/global_variables`            | Ma  | full   | c, h       | `mutable_global`: `global_mutability`: `include_static_locals`=true                                                                                                                                                                                                                                                                                                                                        | A   |
| `C-G5`  | `global_scope/include`                     | Ma  | full   | c, h       | `header_only`: `directive`: `names`=include, `operand_pattern`=^(?:<[^>]*\.h>\|"[^"]*\.h")$                                                                                                                                                                                                                                                                                                                | A   |
| `C-G6`  | `global_scope/line_endings`                | Mi  | full   | c, h       | `carriage_return`: `text_regex`: `on`=bytes, `pattern`=\r; `backslash_end`: `text_regex`: `on`=line, `pattern`=\\$                                                                                                                                                                                                                                                                                         | A A |
| `C-G7`  | `global_scope/trailing_spaces`             | Mi  | full   | c, h       | `trailing`: `text_regex`: `on`=line, `pattern`=[ \t]+$                                                                                                                                                                                                                                                                                                                                                     | A   |
| `C-G8`  | `global_scope/leading_trailing_lines`      | Mi  | full   | c, h       | `leading`: `blank_lines`: `region`=file_start, `max`=0; `trailing`: `blank_lines`: `region`=file_end, `max`=1                                                                                                                                                                                                                                                                                              | A A |
| `C-G9`  | `global_scope/constant_values`             | Mi  | none   | c, h       | `magic_number`: `literal_usage` (info): `allowed`=@trivial_values                                                                                                                                                                                                                                                                                                                                          | H   |
| `C-G10` | `global_scope/inline_assembly`             | F   | full   | c, h       | `asm`: `token_forbid`: `values`=asm, __asm__, __asm                                                                                                                                                                                                                                                                                                                                                        | A   |

### 4.4 functions

| Code   | Rule ID                                  | Sev | Banana  | Files      | Checks (`id`: primitive, parameters [selection])                                                                                                                                                                                                                                                                                                           | Det   |
|--------|------------------------------------------|-----|---------|------------|------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------|-------|
| `C-F1` | `functions/coherence_of_functions`       | Mi  | none    | c, h       | `single_responsibility`: `manual_review` (info): `question`=Does '{name}' do only one thing, at one level of abstraction, with a single reason to change? [target `function_definition`]                                                                                                                                                                   | M     |
| `C-F2` | `functions/naming_functions`             | Mi  | partial | c, h       | `snake_case`: `naming`: `case.function`=[a-z0-9_]+ [target `identifier`]; `verb`: `naming` (info): `require_word`=@verbs, `require_word_in`=function, `exempt`=@exempt_names [target `identifier`]; `meaning`: `manual_review` (info): `question`=Does the name '{name}' define the task the function executes, in English? [target `function_definition`] | A H M |
| `C-F3` | `functions/number_of_columns`            | Ma  | full    | c, h, make | `columns`: `line_metric`: `measure`=visual_columns, `tab_width`=@tab_width, `max`=@max_columns                                                                                                                                                                                                                                                             | A     |
| `C-F4` | `functions/number_of_lines`              | Ma  | full    | c, h       | `body_lines`: `node_metric`: `measure`=body_lines, `max`=@max_lines [target `function_definition`]                                                                                                                                                                                                                                                         | A     |
| `C-F5` | `functions/number_of_parameters`         | Ma  | full    | c, h       | `parameters`: `node_metric`: `measure`=named_parameters, `max`=@max_parameters [target `function_declarator`]; `variadic_bypass`: `manual_review` (info): `variadic_only`=true, `question`=Is the variadic function '{name}' used to circumvent the limit of parameters? [target `function_declarator`]                                                    | A M   |
| `C-F6` | `functions/functions_without_parameters` | Ma  | full    | c, h       | `empty_list`: `node_forbid`: `node`=parameter_list, `pattern.fields`=empty=true                                                                                                                                                                                                                                                                            | A     |
| `C-F7` | `functions/structures_as_parameters`     | Ma  | full    | c, h       | `by_copy`: `node_forbid`: `node`=parameter, `pattern.fields`=record_by_copy=true                                                                                                                                                                                                                                                                           | A     |
| `C-F8` | `functions/comments_inside_a_function`   | Mi  | full    | c, h       | `comment_in_body`: `token_forbid`: `kinds`=comment [context function_body]                                                                                                                                                                                                                                                                                 | A     |

### 4.5 layout_inside_a_function_scope

| Code   | Rule ID                                                | Sev | Banana  | Files | Checks (`id`: primitive, parameters [selection])                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                           | Det             |
|--------|--------------------------------------------------------|-----|---------|-------|----------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------|-----------------|
| `C-L1` | `layout_inside_a_function_scope/code_line_content`     | Ma  | partial | c, h  | `several_statements`: `node_forbid`: `node`=expression_statement, return_statement, break_statement, continue_statement, goto_statement, declaration, type_definition, if_statement, for_statement, while_statement, do_statement, switch_statement, compound_statement, `pattern.fields`=shares_line_with_previous=true; `several_assignments`: `node_forbid`: `node`=assignment_expression, `pattern.parent`=assignment_expression, init_declarator; `assignment_in_condition`: `node_forbid`: `node`=assignment_expression, `pattern.ancestor`=condition; `assignment_in_expression`: `node_forbid`: `node`=assignment_expression, `pattern.not_parent`=assignment_expression, init_declarator, `pattern.not_ancestor`=condition, `pattern.fields`=value_used=true; `condition_and_statement`: `node_forbid`: `node`=if_statement, while_statement, for_statement, switch_statement, `pattern.fields`=body_on_header_line=true; `for_part`: `node_forbid`: `node`=comma_expression, `pattern.parent`=for_init, for_update; `side_effect`: `node_forbid`: `node`=update_expression, `pattern.fields`=value_used=true; `logic_statement`: `node_forbid`: `node`=logical_expression, `pattern.parent`=expression_statement | A A A A A A A A |
| `C-L2` | `layout_inside_a_function_scope/indentation`           | Mi  | partial | c, h  | `tabulation`: `indentation`: `mode`=tabs; `unit`: `indentation`: `mode`=multiple_of, `unit`=@indent_unit; `level`: `indentation` (info): `mode`=block, `unit`=@indent_unit                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                 | A A H           |
| `C-L3` | `layout_inside_a_function_scope/spaces`                | Mi  | full    | c, h  | `separator`: `spacing`: `classes`=separator, tab_separator; `comma`: `spacing`: `classes`=comma; `semicolon`: `spacing`: `classes`=semicolon, for_semicolon; `keyword`: `spacing`: `classes`=keyword, else; `function_bracket`: `spacing`: `classes`=call_paren; `unary_operator`: `spacing`: `classes`=unary_operator; `binary_operator`: `spacing`: `classes`=binary_operator, ternary_operator                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                          | A A A A A A A   |
| `C-L4` | `layout_inside_a_function_scope/curly_brackets`        | Mi  | full    | c, h  | `opening`: `brace_placement`: `check_close`=false; `closing`: `brace_placement`: `check_open`=false                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                        | A A             |
| `C-L5` | `layout_inside_a_function_scope/variable_declarations` | Ma  | full    | c, h  | `beginning_of_function`: `node_forbid`: `node`=declaration, type_definition, `pattern.fields`=misplaced_declaration=true; `one_per_statement`: `node_forbid`: `node`=declaration, `pattern.fields`=declarator_count>1, in_function=true                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                    | A A             |
| `C-L6` | `layout_inside_a_function_scope/blank_lines`           | Mi  | full    | c, h  | `after_declarations`: `blank_lines`: `region`=after:declarations, `exact`=1; `other_blank_line`: `blank_lines`: `region`=function_body                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                     | A A             |

### 4.6 variables_and_types

| Code   | Rule ID                                  | Sev | Banana  | Files | Checks (`id`: primitive, parameters [selection])                                                                                                                                                                                                                                                                                                                                                                                 | Det   |
|--------|------------------------------------------|-----|---------|-------|----------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------|-------|
| `C-V1` | `variables_and_types/naming_identifiers` | Mi  | partial | c, h  | `snake_case`: `naming`: `case.variable`=[a-z0-9_]+, `case.parameter`=[a-z0-9_]+, `case.field`=[a-z0-9_]+, `case.tag`=[a-z0-9_]+, `case.label`=[a-z0-9_]+, `case.macro_parameter`=[a-z0-9_]+ [target `identifier`]; `typedef`: `naming`: `case.typedef`=[a-z0-9_]*_t [target `identifier`]; `upper_snake_case`: `naming`: `case.macro`=[A-Z0-9_]+, `case.constant`=[A-Z0-9_]+, `case.enumerator`=[A-Z0-9_]+ [target `identifier`] | A A A |
| `C-V2` | `variables_and_types/structures`         | Ma  | none    | c, h  | `coherent_entity`: `manual_review` (info): `question`=Do the fields of '{name}' form a coherent entity, kept as small as possible? [target `struct_definition`]                                                                                                                                                                                                                                                                  | M     |
| `C-V3` | `variables_and_types/pointers`           | Mi  | full    | c, h  | `asterisk`: `spacing`: `classes`=pointer_star                                                                                                                                                                                                                                                                                                                                                                                    | A     |

### 4.7 control_structures

| Code   | Rule ID                                    | Sev | Banana  | Files | Checks (`id`: primitive, parameters [selection])                                                                                                                                                   | Det |
|--------|--------------------------------------------|-----|---------|-------|----------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------|-----|
| `C-C1` | `control_structures/conditional_branching` | Ma  | full    | c, h  | `depth`: `nesting_depth`: `counted`=if_statement, for_statement, while_statement, do_statement, switch_statement, `max`=@max_depth                                                                 | A   |
| `C-C2` | `control_structures/ternary_operators`     | Ma  | partial | c, h  | `nested`: `node_forbid`: `node`=conditional_expression, `pattern.ancestor`=conditional_expression; `unused_value`: `node_forbid`: `node`=conditional_expression, `pattern.fields`=value_used=false | A A |
| `C-C3` | `control_structures/goto`                  | Ma  | full    | c, h  | `goto`: `token_forbid`: `kinds`=keyword, `values`=goto                                                                                                                                             | A   |

### 4.8 header_files

| Code   | Rule ID                      | Sev | Banana  | Files | Checks (`id`: primitive, parameters [selection])                                                                                                                                                                                                                                                                                                                                                                                                               | Det     |
|--------|------------------------------|-----|---------|-------|----------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------|---------|
| `C-H1` | `header_files/content`       | Ma  | partial | c, h  | `header_items`: `top_level_items`: `forbidden`=function_definition [kind h]; `source_items`: `top_level_items`: `forbidden`=prototype, typedef, record_declaration, extern_variable, macro, static_inline_function [kind c]; `conditional_in_source`: `top_level_items` (info): `forbidden`=conditional_directive [kind c]; `needed_include`: `manual_review` (info): `question`=Does {name} only include the headers it needs itself? [target `file`; kind h] | A A A M |
| `C-H2` | `header_files/include_guard` | Ma  | full    | h     | `guard`: `include_guard`                                                                                                                                                                                                                                                                                                                                                                                                                                       | A       |
| `C-H3` | `header_files/macros`        | Ma  | full    | c, h  | `single_line`: `directive`: `names`=define, `forbid_continuation`=true; `single_statement`: `directive`: `names`=define, `body_forbid`=;; `shortening`: `directive` (info): `names`=define, `require_literal_body`=true                                                                                                                                                                                                                                        | A A H   |

### 4.9 advanced

| Code   | Rule ID                              | Sev | Banana | Files | Checks (`id`: primitive, parameters [selection])                                                       | Det |
|--------|--------------------------------------|-----|--------|-------|--------------------------------------------------------------------------------------------------------|-----|
| `C-A1` | `advanced/constant_pointers`         | I   | none   | c, h  | `const_candidate`: `const_correctness` (info)                                                          | H   |
| `C-A2` | `advanced/typing`                    | I   | none   | c, h  | `size_type`: `type_accuracy` (info)                                                                    | H   |
| `C-A3` | `advanced/line_break_at_end_of_file` | I   | full   | c, h  | `final_newline`: `text_regex`: `on`=bytes, `pattern`=\n\Z, `mode`=require, `anchor`=file_end           | A   |
| `C-A4` | `advanced/static`                    | I   | none   | c     | `should_be_static`: `symbol_linkage` (info): `symbol_kinds`=function, variable, `exempt`=@exempt_names | H   |

### 4.10 extensions and unnumbered sections

| Code | Rule ID                          | Sev | Banana | Files | Checks (`id`: primitive, parameters [selection])                                                                                                                                                                                                                                                                                 | Det     |
|------|----------------------------------|-----|--------|-------|----------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------|---------|
| -    | `extensions/language_extensions` | I   | -      | c, h  | `keyword`: `token_forbid`: `values`=@extension_keywords; `pragma_once`: `directive`: `names`=pragma, `operand_forbid`=^once\b; `escape_e`: `token_forbid`: `kinds`=string, char [name `(?<!\\)(?:\\\\)*\\e`]; `statement_expression`: `node_forbid`: `node`=parenthesized_expression, `pattern.fields`=statement_expression=true | A A A A |

| Code | Rule ID              | Sev | Banana | Files | Checks (`id`: primitive, parameters [selection])                                                           | Det |
|------|----------------------|-----|--------|-------|------------------------------------------------------------------------------------------------------------|-----|
| -    | Multiline statements | -   | -      | -     | No separate rule: backslash continuation is C-G6 `backslash_end`, continuation indentation is C-L2 `level` | -   |
| -    | Implicit rules       | I   | none   | -     | Not enumerable; the `implicit` category is reserved for custom `manual_review` rules                       | M   |

### 4.11 Fixable checks

Checks that declare `fix = safe` and the fix primitive (`fix.kind`) that resolves their findings
(07-automatic-fixing.md). Every fix only changes whitespace, line breaks and line splices; the fix engine verifies it
(the non-whitespace token stream MUST be identical, parse errors MUST NOT increase) and rejects it otherwise. A
heuristic check carries a fix only as a review item fix (plan 28, FIXES-11); manual checks never do. The GNU and Linux
sets reuse these fix kinds and add `indent_with_tabs`, `close_token_gap` and `column_one` (plan 28, section 6.1).

| Code   | Check                                                                                                 | `fix.kind`                   | What the fix does                                                                                                                                                                                                   |
|--------|-------------------------------------------------------------------------------------------------------|------------------------------|---------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------|
| `C-G2` | `between_functions`                                                                                   | `separate_functions`         | Exactly one empty line right after the previous function; other empty lines of the gap removed (comments kept)                                                                                                      |
| `C-G3` | `directive_indent`                                                                                    | `indent_directive`           | Leading whitespace of the directive set to its nesting depth times `indent_unit` spaces                                                                                                                             |
| `C-G6` | `carriage_return`                                                                                     | `normalize_line_endings`     | `\r\n` or `\r` line ending replaced by `\n` (a `\r` that is not a line ending is left alone); also on Makefiles                                                                                                     |
| `C-G6` | `backslash_end`                                                                                       | `join_continued_lines`       | Line splice removed and the continued line joined, one space kept where the tokens need it (proof `splice_only`)                                                                                                    |
| `C-G7` | `trailing`                                                                                            | `strip_trailing_whitespace`  | Trailing spaces and tabs removed                                                                                                                                                                                    |
| `C-G8` | `leading`                                                                                             | `remove_leading_blank_lines` | Empty lines at the start of the file removed                                                                                                                                                                        |
| `C-G8` | `trailing`                                                                                            | `trim_trailing_blank_lines`  | Empty lines at the end of the file beyond `max` removed                                                                                                                                                             |
| `C-H3` | `single_line`                                                                                         | `join_continued_lines`       | Macro written on one line, as for `C-G6` `backslash_end`                                                                                                                                                            |
| `C-L1` | `several_statements`, `condition_and_statement`                                                       | `split_statements`           | Line break before the second statement, or after the header of `if` / `while` / `for` / `switch` / `else`, at the ruleset indentation                                                                               |
| `C-L2` | `tabulation`                                                                                          | `indent_with_spaces`         | Tabulations of the indentation replaced by spaces (tab stops every 4 columns)                                                                                                                                       |
| `C-L2` | `unit`                                                                                                | `round_indentation`          | Indentation set to the nearest whole level the syntax tree accepts for the line (deeper level on a tie); `level` (heuristic) is not fixed                                                                           |
| `C-L2` | `level` (heuristic, review item)                                                                      | `reindent_line`              | Indentation set to the level the syntax tree expects; a line whose level is a range is left alone                                                                                                                   |
| `C-L3` | `separator`, `comma`, `semicolon`, `keyword`, `function_bracket`, `unary_operator`, `binary_operator` | `fix_spacing`                | Whitespace around the token set as its spacing class requires (section 7.4); a gap that spans lines is left alone                                                                                                   |
| `C-L4` | `opening`, `closing`                                                                                  | `place_braces`               | Bracket moved: alone on its line for a function body, at the end of the statement line otherwise, closing bracket alone or followed by `else` / `while`; all or nothing: never across a `//` comment or a directive |
| `C-L6` | `after_declarations`                                                                                  | `blank_after_declarations`   | Exactly one blank line right after the last declaration                                                                                                                                                             |
| `C-L6` | `other_blank_line`                                                                                    | `remove_blank_line`          | The blank line removed                                                                                                                                                                                              |
| `C-V3` | `asterisk`                                                                                            | `fix_spacing`                | Asterisk attached to its right, preceded by a space unless after `(` or `*`                                                                                                                                         |
| `C-A3` | `final_newline`                                                                                       | `ensure_final_newline`       | Line break (the file's dominant end of line) added at the end                                                                                                                                                       |
| -      | `escape_e` (`language_extensions`)                                                                    | `replace_escape_e`           | `\e` written `\x1B`, or `\033` before a hex digit (proof `same_literal_values`)                                                                                                                                     |

The loader MUST refuse a `fix.kind` that is not in the fixer registry (`sources/fixers/names.py:FIXER_NAME_REGISTRY`,
REG-05). Rule examples that produce fixable findings are also fixed when the examples run: the fixes MUST reach a
fixpoint without any rejected fix, and fixing the result again MUST change nothing.

## 5. Identity, taxonomy and severity

### 5.1 Identity

- Rule ID is `<category>/<name>`, both matching `^[a-z][a-z0-9_]*$` (snake_case), for example
  `functions/number_of_lines`. They double as directory and file names. IDs are immutable once released; a rename
  MUST keep the old ID as a deprecated alias for at least one major version.
- Display code: `[rule] code`, by default the Epitech reference (`C-F4`). Reports show the code, and the check ID
  when the rule has several checks: `C-L1:assignment_in_condition`.
- Aliases: the Epitech reference is always an alias. Aliases resolve in selectors (`--only C-F4`), config sections,
  suppression comments and `jccs explain`.

### 5.2 Taxonomy (RULE-08)

| Category directory               | Epitech prefix | Content                                                        |
|----------------------------------|----------------|----------------------------------------------------------------|
| `files_organization`             | `C-O`          | Repository contents, extensions, file coherence, file names    |
| `global_scope`                   | `C-G`          | File-level layout, globals, preprocessor, line hygiene         |
| `functions`                      | `C-F`          | Function shape, naming, parameters, comments                   |
| `layout_inside_a_function_scope` | `C-L`          | Statements, indentation, spacing, braces, declarations, blanks |
| `variables_and_types`            | `C-V`          | Identifier naming, structures, pointer syntax                  |
| `control_structures`             | `C-C`          | Branch nesting, ternaries, `goto`                              |
| `header_files`                   | `C-H`          | Header content, include guards, macros                         |
| `advanced`                       | `C-A`          | Const-correctness, typing, final newline, `static`             |
| `extensions`                     | -              | Unnumbered Language extensions section                         |

Custom rules MAY live in any of these categories, or in custom categories. Since 3.0.0 a custom rule is
`project:<category>/<name>` and MAY reuse the name of a built-in rule (SET-06, which supersedes `RULE-10`); it MUST NOT
take the code or a selector of another rule of its language, except the code of the rule it duplicates, kept as an
alias (SET-14, `sources/rules/catalog.py:RuleCatalog`).

### 5.3 Severity

Severities are exactly the official ones.

| Level   | Official meaning                                                | Default effect             | Inline-suppressible                    |
|---------|-----------------------------------------------------------------|----------------------------|----------------------------------------|
| `info`  | Trivial good-practice points; also every implicit rule          | Never fails by default     | yes                                    |
| `minor` | Visual presentation; repeated violations make code hard to read | Fails at default threshold | policy-dependent                       |
| `major` | Structure and practices harmful to code quality                 | Fails                      | policy-dependent                       |
| `fatal` | Contradicts the purpose of programming in C; project rejected   | Fails                      | never (`suppressible` forced to false) |

The default severity is per rule; a check MAY override it (section 6.3); config MAY override it per rule and per
check (05-configuration-system.md). The effective severity is resolved at bind time (01-core-architecture.md §8.2,
phase 5).

### 5.4 Detection level (RULE-13)

Banana only partly covers the document, so JCCS states how reliable each check is:

| `detection` | Meaning                                                                                      | Output                                                                                                             |
|-------------|----------------------------------------------------------------------------------------------|--------------------------------------------------------------------------------------------------------------------|
| `automatic` | Decidable from the source; no false positives expected on valid C                            | Normal diagnostic                                                                                                  |
| `heuristic` | Approximation of a semantic rule (verbs in names, magic numbers, const-correctness, linkage) | Diagnostic flagged `review`; counts toward failure only with `check --strict` or config `strict_heuristics = true` |
| `manual`    | Not decidable (coherence, levels of abstraction, meaningful names)                           | Review item at the relevant location (function, struct, file); never counts toward failure                         |

Review items let `jccs` produce the checklist a human grader goes through, so manual rules still run: `Diagnostic`
carries a `review` flag (`sources/diagnostics/model.py:Diagnostic`) and the text renderer prints a "To review"
section (`sources/outputs/terminal/renderer.py`).

## 6. Rule definition file, schemas 2 and 3

### 6.1 Dialect

05-configuration-system.md applies (strict INI, `sources/configs/ini.py:parse_ini`). This plan adds four
constraints, all needed because rule files embed C code:

| Constraint                                     | Why                                                                                                                                                                                                   |
|------------------------------------------------|-------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------|
| Interpolation off                              | `%` is common in C (`printf("%d")`) and in regexes                                                                                                                                                    |
| Inline comments off (`;` or `#` mid-line)      | C code is full of `;` and `#`                                                                                                                                                                         |
| Code lines are prefixed with `\|`              | INI strips leading and trailing whitespace of continuation lines and treats lines starting with `#` as comments, which would destroy indentation (C-L2), trailing spaces (C-G7) and directives (C-G3) |
| Escapes inside `\|` lines: `\t` `\r` `\s` `\\` | Express tabs, carriage returns and trailing spaces exactly                                                                                                                                            |

A code line is `|` followed by the content. Everything after the first `|` is kept byte for byte, then escapes are
decoded. An empty line in the snippet is a bare `|`. Byte-exact cases (missing final newline, binary files) use
`fixture =` instead (section 6.5).

Argument references: inside a `[check:*]` section, a value of the form `@name` reads the effective value of argument
`name`. Check parameters are fixed implementation details; arguments are what users tune (`RULE-15`).

### 6.2 Template

`jccs rule --create <category> <name>` writes a file with every field present
(`sources/rules/template.py:RULE_SKELETON`); its values make a valid `preview` rule whose example check forbids
`TODO`. An empty value means "not set" and the documented default applies. The skeleton is written at
`sources/constants.py:RULE_SCHEMA_VERSION` (3 in 2.2.0, 4 in 3.0.0, 5 since 3.4.0). Schema 3 is schema 2 plus the
`[rule] advice` key; the loader reads every schema of `SUPPORTED_RULE_SCHEMAS` (2 to 5) and refuses a key in a file
whose schema is older than the key (`RULE_KEY_SCHEMAS`: `advice` needs 3; `WHERE_KEY_SCHEMAS` for the `where.*` keys
of schema 5). The schema 3 skeleton (schemas 4 and 5 add the keys of sections 6.7 and 6.8):

```ini
# JCCS rule definition (schema 3)
# Generated by `jccs rule --create <category> <name>`.
# An empty value means "not set": the documented default applies.
# Code lines start with "|"; escapes: \t \r \s (space) \\ .

[rule]
# Schema version of this file; required.
schema = 3
# Must equal <category>/<name> and the file location.
id = <category>/<name>
# Code shown in reports; default: [epitech] ref, else id.
code =
title =
# One-paragraph paraphrase of the rule (never a verbatim copy of the official text).
summary =
# Why the rule exists, in 1 to 4 sentences; the first one (at most 100 characters) is shown by `check --explain`.
rationale =
# How to fix a finding by hand, shown by `jccs explain` (schema 3).
advice =
# Comma-separated file kinds: c, h, make, other | any.
applies_to = c, h
# info | minor | major | fatal
severity =
# automatic | heuristic | manual   (default for checks that do not override it)
detection = automatic
# preview | stable | deprecated
status = preview
since =
deprecated_by =
aliases =
tags =
# Absolute http(s) URL of a page about the rule (SARIF helpUri, jccs explain).
docs_url =
# Can inline suppression and baselines hide this rule? Forced to false for fatal rules.
suppressible = true
# JCCS version constraint, e.g. >=2.1
requires_jccs =
supersedes =
conflicts_with =

[epitech]
# Official reference, e.g. C-L3; empty for non-Epitech rules.
ref =
# Coding-style document version this rule implements.
version = 8
# full | partial | none   (Banana support level as stated by the document)
banana =
# Short description of what remains to be checked by a human.
manual_part =

[argument:<name>]
# int | float | bool | str | enum | regex | list | glob | path | template | word_set
type =
default =
min =
max =
choices =
# For list: type of each item.
item_type =
description =

[check:<check_id>]
# Primitive from the catalogue (section 7).
kind =
# Python entry point "module:Class"; only for kind = python (reserved, refused at load). Code comes from addons.
entry =
description =
# Overrides of [rule] values for this check only.
severity =
detection =
applies_to =
# Selection (section 7.2).
target =
where.file_kind =
where.context =
where.not_context =
where.node =
where.name =
where.storage =
# Primitive-specific parameters follow, one key each (see the primitive's schema).
# A value "@<argument>" reads the effective value of that argument.
# each | once_per_line | once_per_node | once_per_file
report = each
# Placeholders: {code} {check} {path} {line} {column} {name} {value} {limit} + any argument.
message =
# none | safe | unsafe
fix = none
# Fix primitive (07-automatic-fixing.md, catalogue in section 4.11), e.g. strip_trailing_whitespace.
fix.kind =

[example:<example_id>]
# good | bad
kind =
description =
# For bad examples: one "<path>:<line>:<column>:<check_id>" per line.
# <path> may be omitted when the example has a single file.
expect =

[example:<example_id>:file:<path>]
# Inline content, one "|" line per source line.
code =
# Or: path of a byte-exact fixture, relative to this .ini file.
fixture =
# Whether a final "\n" is appended to inline code (set false to test C-A3).
final_newline = true
```

### 6.3 Field rules

- `[rule]` and at least one `[check:*]` are mandatory; a rule with `status = stable` MUST have at least one good and
  one bad `[example:*]` (`sources/rules/loader.py`, section 14).
- Unknown sections and keys are errors (`rule --validate`, exit 3), except keys a primitive's schema declares.
- `check_id` and `example_id` follow `^[a-z][a-z0-9_]*$`.
- A check inherits `severity`, `detection` and `applies_to` from `[rule]` unless it overrides them. C-H1
  `conditional_in_source` uses this to report at `info` inside a `major` rule.
- A `detection = manual` check MUST use `kind = manual_review` (validated at load).
- Every `@reference` MUST name a declared argument with a compatible type (validated at load).

### 6.4 Argument types

| Type           | Config syntax                           | Notes                                                                       |
|----------------|-----------------------------------------|-----------------------------------------------------------------------------|
| `int`, `float` | `80`, `0.5`                             | `min` and `max` enforced                                                    |
| `bool`         | `true` / `false`                        | Nothing else accepted                                                       |
| `str`          | text                                    |                                                                             |
| `enum`         | one of `choices`                        |                                                                             |
| `regex`        | pattern                                 | Compiled at load, length-capped (section 8.4)                               |
| `list`         | comma-separated, or one item per line   | Items typed by `item_type`                                                  |
| `glob`, `path` | pattern / relative path                 | Paths resolved against the defining file                                    |
| `template`     | `\|` lines with `{placeholder}` markers | Compiled to an anchored pattern                                             |
| `word_set`     | inline list, or `file:<relative path>`  | Word lists (C-O4, C-F2, C-V1); shipped under `sources/rules/data/`          |

CLI overrides, config values and defaults go through the same coercion (`sources/rules/arguments.py`). Errors from
the CLI exit with 2, errors from files with 3.

### 6.5 Examples (RULE-14)

- An example is a group of `[example:<id>:file:<path>]` sections. `<path>` is the file's name inside a temporary
  project. It is significant for repository rules (C-O1, C-O2, C-O4) and project rules (C-A4, C-F7 typedefs from
  another file).
- `bad` examples MUST produce exactly the `expect` list. `good` examples MUST produce no diagnostic from this rule,
  and their `expect` MAY list only review items. Review items are always compared, so manual checks are tested too.
- `fixture =` points to a file next to the `.ini`, copied byte for byte. It serves missing final newlines,
  binary/ELF files and `\r\n` files.
- The self-test runner (`jccs test`, 11-testing-and-quality-assurance.md) runs every example of every rule
  (`sources/engine/examples.py:run_rule_examples`).
- `jccs explain` shows the first bad and the first good example, or all of them with `--examples`
  (15-explanations.md).

### 6.6 Explanation keys

Three optional keys of `[rule]` (`sources/rules/loader.py:RULE_KEYS`, stored in
`sources/rules/definition.py:RuleDefinition`) explain a rule. `rationale` and `docs_url` exist since schema 2;
`advice` needs schema 3 (`RULE-22`). `jccs explain <code>` and `check --explain` use them (15-explanations.md).

| Key                | Type                 | Default | Used by                                                                                                                                                                                                                               |
|--------------------|----------------------|---------|---------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------|
| `[rule] rationale` | text, MAY span lines | empty   | SARIF `rule.help` (`sources/outputs/sarif/renderer.py`), html "Why" row (`sources/outputs/html/renderer.py`); 2.2.0: `explain` section `Why`, `check --explain` line `why:`, JSON `explanation.rationale`, SARIF `rule.help.markdown` |
| `[rule] advice`    | text, MAY span lines | empty   | Schema 3. 2.2.0: `explain` section `Fix`, after the safe-fix line; JSON `explanations[].advice` of `explain --json`                                                                                                                   |
| `[rule] docs_url`  | text (URL)           | empty   | SARIF `helpUri`; 2.2.0: `explain` output, JSON `explanation.doc`                                                                                                                                                                      |

Rules:

- `rationale` is plain sentences, never a verbatim copy of the official text. A multi-line value is read with its
  continuation lines joined by line breaks (`sources/configs/ini.py:IniEntry`); renderers wrap it.
- `docs_url` SHOULD be an absolute `http` or `https` URL; the loader does not validate it today.
- `advice` is one paragraph: the strict INI reader drops blank lines, so a value cannot hold a second paragraph
  (the reason `advice` is a key, 15-explanations.md EXP-16).
- Since 2.2.0, every built-in rule MUST have a non-empty `rationale` and `advice` and be at the current schema
  (`RULE_SCHEMA_VERSION`); `tests/JT/RULES/JT_RULES_JCCS_Rationales.py` checks every built-in rule file (126 in
  3.6.0; authoring rules of 15-explanations.md §11). Custom rules MAY omit both.

Fallback when a key is missing:

- No `rationale`: `explain` and `check --explain` use `[rule] summary`; SARIF and html omit the help text.
- No `advice`: the `Fix` section of `explain` prints the safe-fix line only.
- No `docs_url`: no link is shown; JSON `explanation.doc` is `null`; SARIF has no `helpUri`.
- Internal codes (`jccs/syntax-error`, `jccs/encoding`, ...) have no rule file; their text comes from a table in
  code (15-explanations.md).

### 6.7 Rule schema 4 (3.0.0)

Plan 21 §5.2 decides schema 4 (REG-09); this section lists what it changes in the file format:

| Key or section     | Section     | Meaning                                                                                        |
|--------------------|-------------|------------------------------------------------------------------------------------------------|
| `language`         | `[rule]`    | Language of the rule; default `c`, so every schema 2 and 3 file is a C rule                    |
| `requires`         | `[rule]`    | Packages and versions the rule needs (`python>=1.2`); refused at load when absent              |
| `kind`, `fix.kind` | `[check:*]` | Qualified names (`python:docstring`); bare names resolve as plan 21 §2.2 says (REG-03)         |
| `[standard]`       | section     | Generic style-guide reference (`name`, `ref`, `version`, `url`); `[epitech]` is its C spelling |

- `applies_to` accepts the file kinds of the rule's language (plan 20 §3.1); its default is every kind of that
  language (`c, h` for C, as in 2.2.0).
- `RULE_SCHEMA_VERSION` is `"4"` in 3.0.0 (`"5"` since 3.4.0, section 6.8); the loader reads 2, 3 and 4; a schema 4
  key in an older file is refused. Every built-in rule and the skeleton of `rule --create` moved to schema 4 in 3.0.0.
- Each rule has an origin (`builtin`, `addon:<name>`, `custom`) instead of the `builtin` flag (REG-07, RULE-25).
- Rules belong to rulesets (plan 22): built-in files live in `sources/rules/sets/<set>/` (moved from
  `sources/rules/categories/` in 3.0.0); the `id` key stays `<category>/<name>`, the qualified ID
  `<package>:<set>/<category>/<name>` comes from the folder; custom rules are `project:<category>/<name>` and MAY
  restrict themselves with `rulesets =` (SET-06). Codes start with the set prefix (SET-07).
- `FIX_KINDS` is removed: `fix.kind` is validated against the fixer registry (REG-05).

### 6.8 Rule schema 5 (3.4.0)

Schema 5 adds two `where.*` key families to `[check:*]` sections (`sources/constants.py:WHERE_KEY_SCHEMAS`), written
for the rules of the TypeScript addon (27-typescript-addon.md) and open to every language (`RULE-27`):

| Key                  | Meaning                                                                 |
|----------------------|-------------------------------------------------------------------------|
| `where.field.<name>` | List of values: the field `<name>` of the node, written as text, is one |
| `where.min_lines`    | Positive integer: the node spans at least this number of lines          |

- `manual_review`, `node_forbid` and `node_metric` (the counted nodes of a `count:<node>` measure) accept them.
- A file older than schema 5 that uses them is refused (`The key 'where.min_lines' needs schema 5.`); files in
  schemas 2 to 4 load unchanged. `rule --create` writes schema 5 and every built-in rule uses it.

## 7. Check primitives catalogue (RULE-02)

### 7.1 Principles

- A primitive is engine code (Python, shipped with JCCS) that is generic and parameterised by data. Rules never
  contain code; custom rules get the same power as built-in ones.
- Each primitive declares the analysis layer it needs (04-c-source-analysis.md), its parameter schema (validated at
  load), the targets it accepts, its `where.*` keys and its default message
  (`sources/rules/primitives/base.py:Primitive`).
- The catalogue is versioned with `[rule] schema`. New primitives are added in minor versions. Removing a parameter
  or changing its meaning requires a new schema version.
- `kind = python` with `entry = module:Class` and `kind = plugin` are reserved: the loader refuses them
  (`sources/constants.py:RESERVED_KINDS`, decision of 2026-12-01). The matrix of section 4 uses only
  catalogue primitives.
- 3.0.0: primitives also come from enabled addons, as qualified names (`kind = python:docstring`, plan 21). This
  replaces the `plugin` kind (ADD-01, RULE-23); `kind = python` and `kind = plugin` stay refused, with a hint naming
  addons. Rules still never contain code.

### 7.2 Selection (target and where keys)

| Key                                   | Values                                                                                                                                                                                                    |
|---------------------------------------|-----------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------|
| `target`                              | Primitive-specific (column Targets below); the first one is the default                                                                                                                                   |
| `where.file_kind`                     | `c`, `h`, `make`, `other`; accepted by every primitive (intersected with `applies_to`)                                                                                                                    |
| `where.context` / `where.not_context` | `file_scope`, `function_body`, `function_header`, `control_header`, `for_header`, `condition`, `preprocessor`, `macro_body`, `comment`, `string` (token checks exclude `comment` and `string` by default) |
| `where.node`                          | Node kinds (`sources/enums.py:NodeKind` values, for example `if_statement`)                                                                                                                               |
| `where.name`                          | Regular expression searched in the item name                                                                                                                                                              |
| `where.storage`                       | `static`, `extern`, `none`, `not static`                                                                                                                                                                  |
| `where.field.<name>` (schema 5)       | Values of a node field written as text; several keys MUST all match (section 6.8)                                                                                                                         |
| `where.min_lines` (schema 5)          | Smallest number of lines the node spans (section 6.8)                                                                                                                                                     |

A `where.*` key a primitive does not list is a load error. For `node_metric` with a `count:<node>` measure,
`where.*` filters the counted nodes.

### 7.3 Catalogue

Derived from `sources/rules/primitives/registry.py:PRIMITIVES` (46 primitives). Used by lists the `epitech` codes
for the primitives of 2.2.0, and every code for the primitives added with the `linux` and `gnu` sets (plan 22 §10).

| Primitive              | Layer      | Purpose                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                | Parameters                                                                                                                                                                                                                                                                                          | Targets                                                                   | `where.*`                                           | Used by                                                                   | Status      |
|------------------------|------------|--------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------|-----------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------|---------------------------------------------------------------------------|-----------------------------------------------------|---------------------------------------------------------------------------|-------------|
| `asm_template`         | tokens     | Template of inline assembly statements: `one_instruction_per_string` (each instruction is a string of its own on its own line, every string but the last ends with a newline and a tab escape), `size` (more than `max` instruction strings)                                                                                                                                                                                                                                                                                                           | `aspect`, `max`                                                                                                                                                                                                                                                                                     | -                                                                         | -                                                   | CLINUX-G5, CLINUX-O1                                                      | implemented |
| `blank_lines`          | syntax     | Count blank lines in a region (start of file, end of file, between two function definitions) and compare the count with `exact`, `min` and `max`                                                                                                                                                                                                                                                                                                                                                                                                       | `region`, `exact`, `min`, `max`                                                                                                                                                                                                                                                                     | -                                                                         | -                                                   | C-G2, C-G8, C-L6                                                          | implemented |
| `block_comment`        | tokens     | Layout of block comments that span several lines: the opening line holds only `/*` (or `/**`), every inner line starts with `*`, the closing line holds only `*/`                                                                                                                                                                                                                                                                                                                                                                                      | `parts`                                                                                                                                                                                                                                                                                             | -                                                                         | -                                                   | CLINUX-F6                                                                 | implemented |
| `bool_value`           | syntax     | Values given to boolean objects (`type_names`): `integer_value` (0 or 1 by initializer, assignment or return), `double_negation` (`!!x`), `field` (every boolean structure member, for review)                                                                                                                                                                                                                                                                                                                                                         | `aspect`, `type_names`                                                                                                                                                                                                                                                                              | -                                                                         | -                                                   | CLINUX-V5                                                                 | implemented |
| `brace_placement`      | syntax     | Position of curly brackets: an opening bracket is at the end of the line of the content it follows, except for function definitions where it is alone on its line; a closing bracket is alone on its line, except before `else` / `while` (do-while) and at the end of struct, union and enum declarations; `open_line = own` puts opening brackets of blocks and records alone on their line, `cuddle = false` keeps a closing bracket alone before `else` / `while`                                                                                  | `check_open`, `check_close`, `open_line`, `cuddle`                                                                                                                                                                                                                                                  | -                                                                         | -                                                   | C-L4                                                                      | implemented |
| `brace_usage`          | syntax     | Braces around control statement bodies: `unnecessary` (an if chain where no branch needs braces but some have them, a loop whose braced body is one simple statement), `all_arms` (one branch needs braces, another has none), `loop_body` (a loop body neither braced nor a simple statement)                                                                                                                                                                                                                                                         | `aspect`                                                                                                                                                                                                                                                                                            | -                                                                         | -                                                   | CLINUX-C2                                                                 | implemented |
| `column_one`           | syntax     | Tokens that MUST start in column one (`function_name`, `function_brace`, `record_braces` of file-scope bodies on several lines) or MUST NOT (`function_body_openers`: `{`, `(`, `[` inside a function body)                                                                                                                                                                                                                                                                                                                                            | `items`                                                                                                                                                                                                                                                                                             | -                                                                         | `name`                                              | CGNU-F2, CGNU-L1, CGNU-V2                                                 | implemented |
| `conditional_block`    | syntax     | Conditional preprocessor blocks: `in_function` (a conditional directive inside a function body), `endif_comment` (an `#endif` closing a block of more than `max_lines` lines without a comment)                                                                                                                                                                                                                                                                                                                                                        | `aspect`, `max_lines`                                                                                                                                                                                                                                                                               | -                                                                         | -                                                   | CLINUX-H2                                                                 | implemented |
| `conditional_comments` | tokens     | Comments of conditional directives: `endif` (every `#endif` has one, except a short non-nested conditional of at most `short_lines` lines), `else` (every `#else` has one), `sense` (the comment states the condition with its sense, `not X`)                                                                                                                                                                                                                                                                                                         | `mode`, `short_lines`                                                                                                                                                                                                                                                                               | -                                                                         | -                                                   | CGNU-G7                                                                   | implemented |
| `const_correctness`    | project    | Pointer parameters of function definitions whose pointed data is never modified by the function (nor handed to code that may modify it) but is not declared `const`                                                                                                                                                                                                                                                                                                                                                                                    | -                                                                                                                                                                                                                                                                                                   | -                                                                         | `name`                                              | C-A1                                                                      | implemented |
| `content_sniff`        | repository | Forbid files whose content has one of the given formats (compiled binaries, or C code in a file that does not have a C extension)                                                                                                                                                                                                                                                                                                                                                                                                                      | `formats`                                                                                                                                                                                                                                                                                           | -                                                                         | `name`                                              | C-O1, C-O2                                                                | implemented |
| `directive`            | tokens     | Constraints on preprocessor directives: required or forbidden operand, no line continuation, forbidden tokens in macro bodies, literal-only bodies for object-like macros                                                                                                                                                                                                                                                                                                                                                                              | `names`, `operand_pattern`, `operand_forbid`, `forbid_continuation`, `body_forbid`, `require_literal_body`, `any_directive`                                                                                                                                                                         | -                                                                         | -                                                   | C-G5, C-H3, ext                                                           | implemented |
| `export_placement`     | syntax     | File-scope calls of export macros (`macros`) whose argument is a function of the same file start on the line right after its closing bracket                                                                                                                                                                                                                                                                                                                                                                                                           | `macros`                                                                                                                                                                                                                                                                                            | -                                                                         | -                                                   | CLINUX-G3                                                                 | implemented |
| `freed_block_use`      | syntax     | Reads of a freed block: after a call to a releasing function (`free (p)`), a later `p->x`, `p[i]` or `*p` in the same function before `p` is assigned again (source order)                                                                                                                                                                                                                                                                                                                                                                             | `functions`                                                                                                                                                                                                                                                                                         | -                                                                         | -                                                   | CGNU-A3                                                                   | implemented |
| `global_mutability`    | syntax     | Report global variables that are not constant: file-scope variables and (optionally) `static` local variables whose own top-level declarator is not `const` (`char *const p` is constant, `const char *p` is not)                                                                                                                                                                                                                                                                                                                                      | `include_static_locals`                                                                                                                                                                                                                                                                             | -                                                                         | `name`                                              | C-G4                                                                      | implemented |
| `header_comment`       | syntax     | The first token of a file is a comment (`present`), and that comment names the file (`file_name`); empty files are not checked                                                                                                                                                                                                                                                                                                                                                                                                                         | `mode`                                                                                                                                                                                                                                                                                              | -                                                                         | -                                                   | CGNU-G3                                                                   | implemented |
| `include_guard`        | tokens     | Headers are wrapped in `#ifndef X` / `#define X` / ... / `#endif`: the guard is the first directive, its `#endif` is the last one, and only comments and blank lines are outside it (`#pragma once` does not count)                                                                                                                                                                                                                                                                                                                                    | -                                                                                                                                                                                                                                                                                                   | -                                                                         | -                                                   | C-H2                                                                      | implemented |
| `indentation`          | syntax     | Leading whitespace of lines. Modes: `tabs` (no tab in the indentation), `multiple_of` (whole number of `unit` spaces), `block` (level of each line from the syntax tree; continuation lines one level deeper at least), `preprocessor` (directives indented by their conditional nesting depth). Block comment bodies and string continuations are never checked; in `block` mode `brace_levels` indents the brackets of control statement bodies and `split_heads` accepts a function name or record bracket on its own line at the declaration level | `mode`, `unit`, `brace_levels`, `split_heads`                                                                                                                                                                                                                                                       | -                                                                         | -                                                   | C-G3, C-L2                                                                | implemented |
| `line_metric`          | text       | Measure every line of a file and compare the measure with a maximum                                                                                                                                                                                                                                                                                                                                                                                                                                                                                    | `measure`, `tab_width`, `max`                                                                                                                                                                                                                                                                       | -                                                                         | -                                                   | C-F3                                                                      | implemented |
| `literal_usage`        | syntax     | Number literals written inside function bodies that are not in an allowlist of trivial values (they should be named constants or macros)                                                                                                                                                                                                                                                                                                                                                                                                               | `allowed`                                                                                                                                                                                                                                                                                           | -                                                                         | -                                                   | C-G9                                                                      | implemented |
| `macro_shape`          | tokens     | Shape of `#define` bodies: `multiple_statements` (not wrapped in do-while or a statement expression), `control_flow` (`return`, `goto`), `unused_parameters`, `void_cast`, `constant_parentheses` (object-like expression body without parentheses), `parameter_parentheses` (a parameter next to a tighter-binding token outside parentheses)                                                                                                                                                                                                         | `aspect`                                                                                                                                                                                                                                                                                            | -                                                                         | -                                                   | CLINUX-H1                                                                 | implemented |
| `manual_review`        | syntax     | Emit one review item per target, carrying a question for the human reviewer; review items never count toward failure (`RULE-13`)                                                                                                                                                                                                                                                                                                                                                                                                                       | `question`, `variadic_only`                                                                                                                                                                                                                                                                         | `file`, `function_definition`, `function_declarator`, `struct_definition` | `context`, `name`, `not_context`, `storage`         | C-F1, C-F2, C-F5, C-H1, C-O1, C-O3, C-O4, C-V2                            | implemented |
| `naming`               | syntax     | Names of identifiers or paths. Each class can be given a full-match regular expression (`case.<class>`); a word list can be required in the names of some classes (any word of the name, split on `_` and case changes, must be in `require_word`, for example a verb in function names) and a list of names can be forbidden (`forbid_names`, for example vague file names)                                                                                                                                                                           | `case.function`, `case.variable`, `case.constant`, `case.parameter`, `case.field`, `case.tag`, `case.typedef`, `case.enumerator`, `case.macro`, `case.macro_parameter`, `case.label`, `case.file`, `case.directory`, `require_word`, `require_word_in`, `forbid_names`, `forbid_names_in`, `exempt` | `identifier`, `path_component`                                            | `name`                                              | C-F2, C-O4, C-V1                                                          | implemented |
| `nesting_depth`        | syntax     | Depth of nested node kinds: a node of a counted kind is at depth 1 + the number of its ancestors of a counted kind (inside the same function). The first node deeper than `max` on each branch is reported. An `else if` is an `if` inside the `else`, so it is one level deeper than its `if`                                                                                                                                                                                                                                                         | `counted`, `max`                                                                                                                                                                                                                                                                                    | -                                                                         | -                                                   | C-C1                                                                      | implemented |
| `node_forbid`          | project    | Forbid syntax nodes that match a structural pattern: node kind, parent and ancestor constraints, and conditions on node fields (real ones such as `operator` or `empty`, or virtual ones such as `value_used`, `declarator_count`, `body_on_header_line`, `misplaced_declaration`, `record_by_copy`, `if_branch`, `has_else`, `line_count`, section 7.5)                                                                                                                                                                                               | `node`, `pattern.parent`, `pattern.not_parent`, `pattern.ancestor`, `pattern.not_ancestor`, `pattern.fields`, `location`                                                                                                                                                                            | -                                                                         | `context`, `name`, `not_context`, `storage`         | C-C2, C-F6, C-F7, C-L1, C-L5, ext                                         | implemented |
| `node_metric`          | syntax     | Measure syntax items (function body lines, parameter count, struct fields, number of descendant nodes of a kind) and compare the measure with `max` / `min`. For `count:<node>` measures, `where.*` filters the counted nodes; otherwise it filters the measured items                                                                                                                                                                                                                                                                                 | `measure`, `max`, `min`                                                                                                                                                                                                                                                                             | `function_definition`, `function_declarator`, `struct_definition`, `file` | `context`, `name`, `node`, `not_context`, `storage` | C-F4, C-F5, C-O3                                                          | implemented |
| `path_pattern`         | repository | Forbid repository files whose path matches one of a list of globs (a glob without `/` matches the file name anywhere in the tree)                                                                                                                                                                                                                                                                                                                                                                                                                      | `patterns`                                                                                                                                                                                                                                                                                          | -                                                                         | `name`                                              | C-O1, C-O2                                                                | implemented |
| `pointer_integer_cast` | syntax     | Casts of a pointer (`&x`, or a name declared as a pointer or an array) to a type made of integer type words only; types in `allowed` are accepted                                                                                                                                                                                                                                                                                                                                                                                                      | `allowed`                                                                                                                                                                                                                                                                                           | -                                                                         | -                                                   | CGNU-A13                                                                  | implemented |
| `preceding_comment`    | syntax     | Items preceded by a comment of their own that starts its line (blank lines allowed, not in a directive): `function_definition`, `file_scope_variable`, `static_local_variable`                                                                                                                                                                                                                                                                                                                                                                         | `items`                                                                                                                                                                                                                                                                                             | -                                                                         | `name`                                              | CGNU-F3, CGNU-G6                                                          | implemented |
| `prototype_form`       | syntax     | Form of function declarations: `extern` (a prototype with the `extern` storage class), `parameter_names` (a parameter without a name); file-scope macro calls are ignored                                                                                                                                                                                                                                                                                                                                                                              | `aspect`                                                                                                                                                                                                                                                                                            | -                                                                         | `name`                                              | CLINUX-F5                                                                 | implemented |
| `result_checked`       | syntax     | Calls to the functions matching `functions` whose result is not checked: tested where produced, returned, or stored in a variable tested later in the function                                                                                                                                                                                                                                                                                                                                                                                         | `functions`                                                                                                                                                                                                                                                                                         | -                                                                         | -                                                   | CGNU-A2, CGNU-A3, CGNU-A17                                                | implemented |
| `sentence_start`       | tokens     | Sentences of comments that start with a lower-case word that is not an identifier or keyword of the file, a file name, a path or a call; directive lines are not checked                                                                                                                                                                                                                                                                                                                                                                               | -                                                                                                                                                                                                                                                                                                   | -                                                                         | -                                                   | CGNU-G5                                                                   | implemented |
| `shadowing`            | project    | Parameters and local variables named like a global identifier: a file-scope variable or function of the file, or a non-static function or variable of the project                                                                                                                                                                                                                                                                                                                                                                                      | -                                                                                                                                                                                                                                                                                                   | -                                                                         | `name`                                              | CGNU-V5                                                                   | implemented |
| `spacing`              | syntax     | Whitespace around tokens, by token class: commas, semicolons (and the `for` header rule), keywords with arguments, `else`, function call and declaration parentheses, unary, binary and ternary operators, separators (one space, never a tab), and pointer asterisks (attached to their right, preceded by a space unless after `(` or `*`); `space_before_paren` (one space before the bracket of calls and declarators) and `operator_break` (no operator at the end of a line)                                                                     | `classes`                                                                                                                                                                                                                                                                                           | -                                                                         | -                                                   | C-L3, C-V3                                                                | implemented |
| `specifier_body`       | syntax     | Functions defined with `specifier` (such as `inline`) whose body holds more than `max` lines of code (blank and comment-only lines not counted)                                                                                                                                                                                                                                                                                                                                                                                                        | `specifier`, `max`                                                                                                                                                                                                                                                                                  | -                                                                         | `name`                                              | CLINUX-F7                                                                 | implemented |
| `split_string`         | syntax     | String literals made of several pieces on different lines                                                                                                                                                                                                                                                                                                                                                                                                                                                                                              | -                                                                                                                                                                                                                                                                                                   | -                                                                         | -                                                   | CLINUX-F1                                                                 | implemented |
| `static_written`       | syntax     | File-scope and `static` local variables with an initialiser that are written in the same file (assignment, `++`, `--` on the variable, an element or a member)                                                                                                                                                                                                                                                                                                                                                                                         | -                                                                                                                                                                                                                                                                                                   | -                                                                         | `name`                                              | CGNU-G1                                                                   | implemented |
| `symbol_linkage`       | project    | Report non-`static` functions and file-scope variables defined in a `.c` file and used by no other file of the project (they could be `static`); uses the project context (cross-file references)                                                                                                                                                                                                                                                                                                                                                      | `symbol_kinds`, `exempt`                                                                                                                                                                                                                                                                            | -                                                                         | `name`                                              | C-A4                                                                      | implemented |
| `tab_indentation`      | syntax     | Indentation made of tabs, one per level: `spaces` (no space before a tab, never a whole tab width of spaces), `levels` (lines start at the column of their level, `case` at its `switch`), `depth` (first item of each block deeper than `max` levels)                                                                                                                                                                                                                                                                                                 | `mode`, `tab_width`, `max`                                                                                                                                                                                                                                                                          | -                                                                         | -                                                   | CLINUX-C1, CLINUX-L1                                                      | implemented |
| `text_regex`           | text       | Search a regular expression in the raw bytes, the decoded text or each line of a file, and forbid or require it                                                                                                                                                                                                                                                                                                                                                                                                                                        | `on`, `pattern`, `mode`, `anchor`, `skip_empty_files`                                                                                                                                                                                                                                               | -                                                                         | -                                                   | C-A3, C-G1, C-G6, C-G7                                                    | implemented |
| `token_forbid`         | tokens     | Forbid tokens by kind and/or exact text, in the selected contexts. Comments and strings are skipped by default, unless the forbidden kinds are comments or strings themselves                                                                                                                                                                                                                                                                                                                                                                          | `kinds`, `values`                                                                                                                                                                                                                                                                                   | -                                                                         | `context`, `name`, `not_context`                    | C-C3, C-F8, C-G10, ext                                                    | implemented |
| `token_gap`            | syntax     | Whitespace on each side of tokens given by text (`values`) or of the operator of syntax nodes (`node`): `none` forbids whitespace on that side (a line break is accepted), `any` does not check it                                                                                                                                                                                                                                                                                                                                                     | `values`, `node`, `before`, `after`                                                                                                                                                                                                                                                                 | -                                                                         | -                                                   | CLINUX-L4                                                                 | implemented |
| `token_regex`          | syntax     | Regular expression `pattern` searched inside comment, string, character or whitespace tokens (`kinds`), one finding per match on the matched text                                                                                                                                                                                                                                                                                                                                                                                                      | `kinds`, `pattern`                                                                                                                                                                                                                                                                                  | -                                                                         | `context`, `not_context`                            | CGNU-A5, CGNU-A8, CGNU-A10, CGNU-A15, CGNU-A16, CGNU-G2, CGNU-G5, CGNU-G9 | implemented |
| `top_level_items`      | syntax     | Kinds of top-level items allowed or forbidden in a file: function_definition, static_inline_function, prototype, typedef, record_declaration, extern_variable, variable_definition, macro, conditional_directive                                                                                                                                                                                                                                                                                                                                       | `forbidden`                                                                                                                                                                                                                                                                                         | -                                                                         | -                                                   | C-H1                                                                      | implemented |
| `type_accuracy`        | syntax     | Hints that a more accurate type fits: plain integer types used for names that hold a size or a length, or initialised from a size (strlen, sizeof)                                                                                                                                                                                                                                                                                                                                                                                                     | -                                                                                                                                                                                                                                                                                                   | -                                                                         | `name`                                              | C-A2                                                                      | implemented |
| `typedef_kind`         | syntax     | Typedefs of the given `kinds` (`struct`, `union`, `enum`, `pointer`, `function_pointer`, `other`), reported on the new type name                                                                                                                                                                                                                                                                                                                                                                                                                       | `kinds`                                                                                                                                                                                                                                                                                             | -                                                                         | `name`                                              | CLINUX-V3                                                                 | implemented |
| `python`, `plugin`     | -          | Reserved; rejected at load (decision of 2026-12-01); code comes from addons in 3.0.0 (ADD-01)                                                                                                                                                                                                                                                                                                                                                                                                                                                          | `entry`                                                                                                                                                                                                                                                                                             | -                                                                         | -                                                   | -                                                                         | rejected    |

### 7.4 Spacing classes (C-L3, C-V3, CGNU-L4, CGNU-L5)

`spacing` takes `classes`, a list of the token classes to check. Each class encodes one sentence of the coding
style; positions come from the token stream, operator roles from the syntax tree.

| Class                | Rule                                                                                                                                                                               |
|----------------------|------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------|
| `separator`          | Whitespace between two code tokens on a line is exactly one space; several spaces are accepted before a comment and inside directives (the coding style's own examples align them) |
| `tab_separator`      | A tabulation is never a separator (directives and comments included)                                                                                                               |
| `comma`              | No space before a comma; one space (or end of line) after it                                                                                                                       |
| `semicolon`          | No space before a semicolon                                                                                                                                                        |
| `for_semicolon`      | Inside a `for` header, a semicolon not immediately followed by another semicolon is followed by one space (`for (;;)` is therefore reported: the second `;` is followed by `)`)    |
| `keyword`            | `if while for switch case return goto` are followed by a space when they have an argument (`return;` is fine)                                                                      |
| `else`               | `else` is surrounded by spaces (or a line break)                                                                                                                                   |
| `call_paren`         | No space between a function name and its bracket (calls and function declarators)                                                                                                  |
| `unary_operator`     | No space after `! ~ - + &`, prefix `++ --`, `sizeof` before `(`; no space before postfix `++ --`                                                                                   |
| `binary_operator`    | Binary and assignment operators have one space (or a line break) on both sides; `*` multiplication included                                                                        |
| `ternary_operator`   | `?` and `:` have one space (or a line break) on both sides                                                                                                                         |
| `pointer_star`       | Pointer `*` (declarators, casts, dereference) is attached to its right, and preceded by one space unless it follows `(` or `*`                                                     |
| `space_before_paren` | One space between a function name and its bracket (calls and function declarators), the opposite of `call_paren` (CGNU-L4)                                                         |
| `operator_break`     | A binary, logical, assignment or ternary operator does not end a line: the line breaks before it (CGNU-L5)                                                                         |

### 7.5 Structural patterns (node_forbid)

```ini
node = assignment_expression
pattern.ancestor = condition
pattern.not_parent = for_init
pattern.fields = value_used=true, operator!==
```

- `node`: forbidden node kinds (list).
- `pattern.parent` / `pattern.not_parent`: kinds the direct parent MUST / MUST NOT have.
- `pattern.ancestor` / `pattern.not_ancestor`: some ancestor MUST have / no ancestor MAY have one of these kinds.
- `pattern.fields`: comma-separated `<field><op><value>` conditions (`=`, `!=`, `>`, `<`, `>=`, `<=`). Fields are the
  node fields of the parser (`operator`, `empty`, `void`, `variadic`, `statement_expression`...) or virtual fields:
  `value_used`, `declarator_count`, `shares_line_with_previous`, `body_on_header_line`, `misplaced_declaration`,
  `record_by_copy` (resolves typedefs through the project context), `in_function`, and for the `linux` and `gnu`
  sets `has_else`, `if_branch` (`then`, `else` or empty), `split_else_if`, `condition_of` (kind of the statement whose
  condition holds the node), `line_count`, `defines_struct_tag`, `declares_function`, `after_function_definition`,
  `has_type` (`sources/rules/primitives/node_fields.py`).
- `location`: `node` (default), `operator` or `name`.

## 8. Execution model

### 8.1 Scopes and layers

The layers a rule needs are the union over its checks' primitives: repository < text < tokens < syntax < project
(`sources/enums.py:Layer`). The engine builds only the layers needed by the selected rules
(`sources/engine/plan.py:ActivePlan`, 09-performance.md).

A primitive is a stateless subclass of `sources/rules/primitives/base.py:Primitive` with class attributes `kind`,
`layer`, `parameters`, `targets`, `where_keys`, `data_keys`, `default_message`, and the methods `validate`
(parameters, at load) and `run(run) -> Iterator[Finding]`. The project context and units it reads are described in
04-c-source-analysis.md.

### 8.2 Contract (RULE-04)

- A check MUST be a pure, deterministic function of its inputs and parameters: no I/O, no global state, no clock,
  no randomness, no mutation of the models.
- Single pass: checks SHOULD declare triggers (token kinds, node kinds) so that the engine dispatches one traversal
  per layer to every interested check (09-performance.md).
- Ordering: checks run independently; output is sorted afterwards (06-diagnostic-system.md).
- Failure isolation: an exception in a check is caught per (file, rule, check), reported as `jccs/internal-error`
  (severity `fatal`), and makes the run exit 1 (`sources/engine/outcome.py`).
- Syntax errors: unparsable regions are `ERROR` nodes without structure, so syntax checks find nothing inside them;
  one `jccs/syntax-error` (`info`) is reported per file when syntax checks are selected
  (04-c-source-analysis.md).
- Report granularity: `report` deduplicates findings, for example C-F4 reports once per function rather than once per
  extra line (`RULE-17`).

### 8.3 Trust model

| Kind                                | Executes code         | Allowed from                                                                                                             |
|-------------------------------------|-----------------------|--------------------------------------------------------------------------------------------------------------------------|
| Catalogue primitives (`.ini` only)  | no                    | Anywhere, including repository config                                                                                    |
| `python` (built-in)                 | yes (shipped)         | Built-in rules only; reserved, refused at load today                                                                     |
| `plugin`                            | yes (user)            | Superseded by ADD-01: no plugin kind; refused at load                                                                    |
| Addon primitives and fixers (3.0.0) | yes (installed addon) | Rules of any origin, once the project enables the addon in `[addons] enable` and the user installed it (ADD-04, RULE-26) |

### 8.4 Regex safety

User regexes and templates are compiled at load and length-capped (`sources/rules/arguments.py`,
`MAX_REGEX_LENGTH`). They SHOULD also run with a per-file time budget: a runaway pattern becomes
`jccs/rule-timeout`, and `rule --validate` flags it (09-performance.md).

## 9. Worked rule files

The shipped files under `sources/rules/sets/epitech/<category>/<name>.ini` are the reference examples (one per rule
of section 4, each with good and bad examples run by the self-tests). Two of them show the hardest shapes, as first
written in schema 2; the shipped files are at schema 5 and also set `rationale` and `advice`.

### 9.1 C-L1, several structural checks under one rule

```ini
[rule]
schema = 2
id = layout_inside_a_function_scope/code_line_content
title = Code line content
summary = A line corresponds to only one statement; the for loop allows one statement in each of its three parts.
applies_to = c, h
severity = major
detection = automatic
status = stable

[epitech]
ref = C-L1
version = 8
banana = partial
manual_part = Other ways to blend several statements into one.

[check:several_statements]
kind = node_forbid
node = expression_statement, return_statement, break_statement, continue_statement, goto_statement, declaration, type_definition, if_statement, for_statement, while_statement, do_statement, switch_statement, compound_statement
pattern.fields = shares_line_with_previous=true
message = {code}: several statements on the same line

[check:several_assignments]
kind = node_forbid
node = assignment_expression
pattern.parent = assignment_expression, init_declarator
report = once_per_line
message = {code}: several assignments on the same line

[check:assignment_in_condition]
kind = node_forbid
node = assignment_expression
pattern.ancestor = condition
message = {code}: assignment in a control structure expression

[check:assignment_in_expression]
kind = node_forbid
node = assignment_expression
pattern.not_parent = assignment_expression, init_declarator
pattern.not_ancestor = condition
pattern.fields = value_used=true
message = {code}: assignment inside another statement

[check:condition_and_statement]
kind = node_forbid
node = if_statement, while_statement, for_statement, switch_statement
pattern.fields = body_on_header_line=true
message = {code}: a condition and a statement on the same line

[check:for_part]
kind = node_forbid
node = comma_expression
pattern.parent = for_init, for_update
message = {code}: more than one statement in a part of a for loop

[check:side_effect]
kind = node_forbid
node = update_expression
pattern.fields = value_used=true
message = {code}: increment or decrement inside another statement

[check:logic_statement]
kind = node_forbid
node = logical_expression
pattern.parent = expression_statement
message = {code}: logical operator used to blend several statements

[example:good_1]
kind = good

[example:good_1:file:ok.c]
code =
    |int fill(char *str, int *ptr)
    |{
    |    int a = 0;
    |
    |    a++;
    |    if (ptr != NULL)
    |        a = 1;
    |    for (int i = 0; i < 42; i++)
    |        str[i] = 'A';
    |    return my_strlen(str);
    |}

[example:bad_1]
kind = bad
expect =
    5:9:several_assignments
    6:10:several_statements
    7:10:assignment_in_condition
    8:5:condition_and_statement
    9:9:side_effect
    10:25:for_part
    11:5:logic_statement
    12:18:several_assignments

[example:bad_1:file:bad.c]
code =
    |void fill(char *str, int *ptr)
    |{
    |    int a;
    |
    |    a = b = c = 0;
    |    a++; b++;
    |    if ((ptr = malloc(42)) != NULL)
    |    if (cond) return (ptr);
    |    str[i++] = 'A';
    |    for (i = 0; i < 42; i++, j--)
    |    ((a != c) || (b != c)) && printf("Hello, world!\\n");
    |    for (int i = j = 0; i < 42; i++)
    |        a--;
    |}
```

### 9.2 C-O4, path naming, heuristic word list and manual review

```ini
[rule]
schema = 2
id = files_organization/naming_files_and_folders
title = Naming files and folders
summary = File and folder names are clear, precise, explicit and unambiguous, in English, according to the snake_case convention.
applies_to = c, h
severity = minor
detection = automatic
status = stable

[epitech]
ref = C-O4
version = 8
banana = partial
manual_part = Whether names are English, clear, precise, explicit and unambiguous; tolerated abbreviations.

[argument:vague_names]
type = word_set
default = string, algo, utils, util, misc, tools, helpers, functions, stuff
description = File names that probably do not define their logical entity.

[check:snake_case]
kind = naming
target = path_component
case.file = [a-z0-9_]+
case.directory = [a-z0-9_]+
message = {code}: {class} name '{name}' is not in snake_case

[check:vague_name]
kind = naming
target = path_component
forbid_names = @vague_names
forbid_names_in = file
detection = heuristic
severity = info
message = {code}: file name '{name}' does not define the logical entity it represents

[check:meaning]
kind = manual_review
target = file
detection = manual
severity = info
question = Is the name of {name} (and of its folders) English, clear, precise, explicit and unambiguous?

[example:good_1]
kind = good
expect =
    src/string_toolbox.c:1:1:meaning

[example:good_1:file:src/string_toolbox.c]
code =
    |int get_length(char const *text);

[example:bad_1]
kind = bad
expect =
    src/MyFile.c:1:1:snake_case
    src/MyFile.c:1:1:meaning
    Lib-Dir/pathfinding.c:1:1:snake_case
    Lib-Dir/pathfinding.c:1:1:meaning
    src/algo.c:1:1:vague_name
    src/algo.c:1:1:meaning

[example:bad_1:file:src/MyFile.c]
code =
    |int get_one(void);

[example:bad_1:file:Lib-Dir/pathfinding.c]
code =
    |int get_one(void);

[example:bad_1:file:src/algo.c]
code =
    |int get_one(void);
```

## 10. Analysis facts required (contract with 04-c-source-analysis.md)

Derived from the matrix. 04-c-source-analysis.md MUST provide each fact, or the listed rules cannot run.

| Fact                                                                                                                                       | Layer          | Needed by                                      |
|--------------------------------------------------------------------------------------------------------------------------------------------|----------------|------------------------------------------------|
| Repository file list (git-tracked and filesystem), file kind (`c`, `h`, `make`, other), content sniffing (ELF, Mach-O, PE, binary, C-like) | repository     | C-O1, C-O2, C-O4                               |
| Raw bytes (`\r`, final `\n`), physical lines with end-of-line info, visual columns with `tab_width`                                        | text           | C-G6, C-G7, C-G8, C-A3, C-F3                   |
| Makefile minimal model: comment lines, header block                                                                                        | text           | C-G1, C-F3                                     |
| Tokens with context flags (comment, string, preprocessor, macro body), lossless whitespace                                                 | tokens         | C-G10, C-C3, C-F8, C-L3, C-V3                  |
| Directives: kind, operand, conditional nesting depth, continuation lines, macro name, parameters and body tokens                           | tokens         | C-G3, C-G5, C-H1, C-H2, C-H3                   |
| Comments with containment (inside function body, block comment body lines)                                                                 | tokens, syntax | C-F8, C-L2, C-G2                               |
| Function definitions: name, storage, parameters (count, variadic, declared types, pointer depth), body span, brace positions               | syntax         | C-O3, C-F2, C-F4, C-F5, C-F6, C-F7, C-L4, C-G2 |
| Function declarators in prototypes and function-pointer declarations (empty versus `void` list)                                            | syntax         | C-F5, C-F6                                     |
| Declarations: storage, qualifiers per declarator level (`const` on pointer versus pointee), declarator count, scope, position in block     | syntax         | C-G4, C-L5, C-V1, C-H1                         |
| Statements with line spans and parent; `for` header parts                                                                                  | syntax         | C-L1, C-L2, C-L6                               |
| Expressions: unary and binary operator classification, assignments, update expressions, conditional expressions, value-used flag           | syntax         | C-L1, C-L3, C-V3, C-C2, C-G9                   |
| Control structure tree with `else if` chains                                                                                               | syntax         | C-C1, C-L4                                     |
| Struct, union and enum definitions with fields and members; typedefs                                                                       | syntax         | C-V1, C-V2, C-L4, C-H1                         |
| Identifier classes (variable, parameter, function, field, tag, typedef, macro, macro parameter, global constant, enum constant)            | syntax         | C-V1, C-F2                                     |
| Project typedef map (name to resolved type) across headers                                                                                 | project        | C-F7, C-A2                                     |
| Project symbol table: external definitions and cross-translation-unit references                                                           | project        | C-A4                                           |
| Known prototypes, with parameter const-ness, for calls                                                                                     | project        | C-A1                                           |
| Writes through pointers (`*p =`, `p[i] =`, `p->f =`, passing to non-const parameters)                                                      | syntax         | C-A1                                           |

## 11. Dependencies

Rules have no rule-to-rule dependencies (`RULE-05`); rules share analysis facts.

| Kind                 | Field                         | Meaning                                                   |
|----------------------|-------------------------------|-----------------------------------------------------------|
| Analysis requirement | derived from primitives       | The engine guarantees the layers exist                    |
| Tool version         | `requires_jccs = >=2.1`       | Rule skipped with a warning on older versions             |
| Overlap              | `supersedes = other/rule`     | Superseded rule disabled, with a log note                 |
| Conflict             | `conflicts_with = other/rule` | Selecting both is a config error (exit 3)                 |

Known overlaps in the Epitech set, kept as separate rules because the document reports them separately:

- C-L1 and C-L4 on `if (c) {return p;}`.
- C-G6 and C-H3 on multi-line macros.
- C-G8 and C-A3 at end of file.
- C-L3 (multiplication) and C-V3 (pointer `*`) share token classes but never the same token.

## 12. Configuration of a rule

Every rule accepts these universal keys in config (`[rule:<id>]`, 05-configuration-system.md,
`sources/constants.py:RULE_SETTING_KEYS`): `enabled`, `suppressible` (since 3.5.0; `false` only, it never makes a
rule suppressible), `severity`, `include`, `exclude`, `check.<check_id>.enabled`, `check.<check_id>.severity`, plus
its declared arguments.

Where changes are written (`RULE-07`): rule definition files hold defaults and are never modified by `--set`,
`--enable`, `--disable` or `--reset`. Those actions write to the project config `.JCCS/jccs.ini` through
`sources/configs/editor.py:IniEditor`. For a custom rule created by `--create`, the generated `.ini` is both
definition and default: `--reset` re-renders it from the template and removes the rule's project settings
(`sources/configs/custom_rules.py:reset_rule_file`); `jccs ui` shows both diffs and asks for confirmation first
(`sources/ui/tabs/rules/actions.py:RulesActions.action_reset_rule`).

## 13. Exceptions, exemptions and selection

From coarse to fine:

1. Per-rule and per-check `include` / `exclude` globs (config).
2. Path-scoped overrides: `[override:<glob>]` (05-configuration-system.md).
3. Allowlist arguments (`exempt_names`, `allowed_values`, ...).
4. Inline suppression comments (25-inline-suppression.md, since 3.5.0); impossible for `fatal` rules and for
   `suppressible = false`.
5. Baseline of known violations (06-diagnostic-system.md).
6. Policy: the `epitech` preset forbids inline suppression (`[suppressions] policy = forbid`, plan 25 SUP-21) and
   exemptions for `major` and `fatal`, because the official grader has none. Its heuristic and manual checks never
   fail the run.

Selection:

- Active set: stable rules, plus `[rules] enable`, minus `[rules] disable` and path exclusions; `--only` replaces it.
- Explicit selection overrides `enabled = false`.
- An unknown selector on the CLI exits with 2; an unknown rule ID inside config exits with 3, with a suggestion.
- Selectors: `category`, `category/rule`, `category/*`, `C-L1` (alias), `C-L1:check_id`.

## 14. Lifecycle and governance

`proposed -> preview -> stable -> deprecated -> removed`

- `preview` rules are never active by default (`RULE-09`): the default set is the stable rules, and `[rules]
  enable` adds others.
- Definition of done for a rule:
  - complete metadata, including a `rationale` and an `advice` (section 6.6);
  - at least one good and one bad example per check;
  - `docs/reference/rules/` regenerated (`make docs`);
  - performance budget measured;
  - false-positive review on the regression corpus (11-testing-and-quality-assurance.md);
  - for rules Banana checks fully: differential parity with Banana on the corpus, with every difference either
    fixed or recorded as a known deviation.
- Style version pinning (`RULE-16`): each rule states `[epitech] version`. When Epitech publishes a new document
  version, a diff review updates the matrix (section 4) and ships a new `epitech-v<N>` preset, while the previous
  preset stays available for one major release.
- The coverage matrix (section 4) is derived from the `.ini` files and MUST stay at 41/41.

## 15. Readings of the document

Ambiguities found while mapping the document. Each one is an argument with a documented default, or a reading fixed
by `RULE-19`. Provisional readings are listed again in section 19 until confirmed with Epitech or measured against
Banana.

| ID   | Question                                                                                                                           | Reading                                                                                          | State       |
|------|------------------------------------------------------------------------------------------------------------------------------------|--------------------------------------------------------------------------------------------------|-------------|
| `1`  | C-F3: a tab counts as one character but several columns; how many?                                                                 | 4 (argument `tab_width`)                                                                         | decided     |
| `2`  | C-G3: is the content of an include guard indented like any other conditional block?                                                | Yes, the text has no exception                                                                   | decided     |
| `3`  | C-L2: indentation of `case` labels, and of continuation lines (the document shows two extra levels after an open call parenthesis) | `case` one level deeper than `switch`; continuations at least one extra level                    | provisional |
| `4`  | Makefiles: besides C-G1 and C-F3, do C-G6, C-G7, C-G8, C-A3 apply to them?                                                         | C-G6 `carriage_return` only, since 3.4.0 (plan 28, C11)                                          | decided     |
| `5`  | Language extensions: severity and exact list                                                                                       | `info`, the list of section 4.10                                                                 | provisional |
| `6`  | C-H1: are `static` prototypes allowed in `.c` files? `const` definitions with initialisers in headers?                             | By the letter: no prototype in `.c` files; variable and constant declarations allowed in headers | decided     |
| `7`  | C-L5: are declarations at the start of a nested block violations?                                                                  | Yes ("at the beginning of the function")                                                         | decided     |
| `8`  | C-O3: do `static inline` functions in headers count toward the 10/5 limits?                                                        | Yes, the limits are per file                                                                     | decided     |
| `9`  | C-O4: which files and folders? The text says all, which would include `Makefile` and `README.md`                                   | `.c` and `.h` files and the folders that contain them, with exemptions                           | provisional |
| `10` | C-C1: does a `switch` count as a branching level?                                                                                  | Yes                                                                                              | provisional |
| `11` | C-G8 versus C-A3: "at most 1 trailing empty line" together with "ends with a line break"                                           | After the last non-empty line's `\n`, at most one more `\n`                                      | provisional |

## 16. Risks

| Risk                                                                      | Mitigation                                                                                                                             |
|---------------------------------------------------------------------------|----------------------------------------------------------------------------------------------------------------------------------------|
| Primitives become rule-specific (one primitive per rule)                  | Shared target, `where` and pattern model; review every new primitive against two or more rules; catalogue: 46 primitives for 126 rules |
| Unary, binary and pointer-context classification wrong on unparsable code | Syntax-first; hostile corpus (04-c-source-analysis.md §12)                                                                             |
| Heuristic checks annoy users (C-A1, C-A4, C-G9, word lists)               | `detection = heuristic` never fails by default; `--strict` opt-in                                                                      |
| Divergence from Banana on fully checked rules                             | Differential test suite; known deviations documented per rule                                                                          |
| Ambiguities in the official text (section 15)                             | Arguments with documented defaults instead of hard-coded guesses; confirm with Epitech's pedagogical team                              |
| INI too weak for nested data                                              | Flat dotted keys (`case.typedef`, `pattern.ancestor`), `\|` code blocks; revisit only if a rule cannot be expressed                    |
| User regexes cause denial of service                                      | Length cap today; time budget and validation (section 8.4)                                                                             |
| Document version churn                                                    | `RULE-16` version pinning and per-version presets                                                                                      |
| Explanations drift from the rules                                         | Rationale lives in the rule file next to the checks; a JarTest test requires it for built-in rules (section 6.6)                       |

## 17. Decisions

| ID        | Topic                            | Decision                                                                                                                                                                                                           | Status               |
|-----------|----------------------------------|--------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------|----------------------|
| `RULE-01` | Rule identity                    | `category/name` in snake_case, immutable; Epitech code as alias and display code                                                                                                                                   | implemented          |
| `RULE-02` | Rule implementation              | Catalogue of data-driven primitives; `python` and `plugin` reserved and refused at load (2026-12-01)                                                                                                               | superseded (RULE-23) |
| `RULE-03` | Scopes                           | Derived from the primitives used by the checks                                                                                                                                                                     | implemented          |
| `RULE-04` | Purity                           | Checks are pure and deterministic                                                                                                                                                                                  | implemented          |
| `RULE-05` | Rule dependencies                | Shared facts only; `requires_jccs`, `supersedes`, `conflicts_with` as metadata                                                                                                                                     | implemented          |
| `RULE-06` | Arguments                        | Typed schema with `template` and `word_set`; shared coercion                                                                                                                                                       | implemented          |
| `RULE-07` | Where `--set` and others write   | Project config layer, never the rule definition                                                                                                                                                                    | implemented          |
| `RULE-08` | Taxonomy                         | The 8 official sections, `extensions`, and a reserved `implicit` category                                                                                                                                          | implemented          |
| `RULE-09` | Introducing new rules            | `preview` first; only stable rules are active by default                                                                                                                                                           | implemented          |
| `RULE-10` | Name collisions                  | A custom rule MUST NOT reuse a built-in rule name                                                                                                                                                                  | superseded (SET-06)  |
| `RULE-11` | Examples                         | Executable, per check, multi-file                                                                                                                                                                                  | implemented          |
| `RULE-12` | Granularity                      | Several `[check:*]` per rule, each with its own ID, severity override and examples                                                                                                                                 | implemented          |
| `RULE-13` | Non-decidable rules              | `detection` level; heuristic and manual checks produce review items that do not fail by default                                                                                                                    | implemented          |
| `RULE-14` | Code inside INI                  | `\|` prefix and escapes inline, `fixture =` for byte-exact files                                                                                                                                                   | implemented          |
| `RULE-15` | Linking checks to arguments      | `@argument` references, type-checked at load                                                                                                                                                                       | implemented          |
| `RULE-16` | Coding-style versions            | `[epitech] version` per rule and one preset per document version                                                                                                                                                   | partial              |
| `RULE-17` | Report granularity               | `report = each \| once_per_line \| once_per_node \| once_per_file`                                                                                                                                                 | implemented          |
| `RULE-18` | Severity of non-decidable checks | Heuristic and manual checks report at `info`, whatever the rule severity (2026-12-01)                                                                                                                              | implemented          |
| `RULE-19` | Reading of the document          | Letter of the v8 text: `for (;;)` reported by C-L3, `while (i--)` by C-L1, prototypes and macros in `.c` files by C-H1, declarations in nested blocks by C-L5, include-guard content indented by C-G3 (2026-12-01) | implemented          |
| `RULE-20` | Explanation keys                 | `[rule] rationale` and `[rule] docs_url`, shown by SARIF and html; reused by `explain` and `check --explain` (section 6.6)                                                                                         | implemented          |
| `RULE-21` | Rationale of built-in rules      | 2.2.0: every built-in rule MUST have a `rationale` (JarTest-checked); explanations fall back to `summary` otherwise                                                                                                | implemented          |
| `RULE-22` | Rule schema 3                    | `[rule] advice` (manual fix advice) needs schema 3; the loader reads 2 and 3; the skeleton and built-in rules are schema 3                                                                                         | implemented          |
| `RULE-23` | Rule implementation (3.0.0)      | Catalogue of data-driven primitives from vanilla and from enabled addons, under qualified names (REG-01); `python` stays reserved and refused; `plugin` is replaced by addons (ADD-01) and refused                 | implemented          |
| `RULE-24` | Rule schema 4                    | `language`, `requires`, `[standard]`, qualified `kind` and `fix.kind`; the loader reads 2, 3 and 4; `rule --create` wrote 4 until 3.4.0 (REG-09, RULE-27)                                                          | implemented          |
| `RULE-25` | Rule origins                     | `origin` (`builtin`, `addon:<name>`, `custom`) replaces `builtin`; addon rules are immutable like built-in ones (REG-07)                                                                                           | implemented          |
| `RULE-26` | Trust model of code              | Code runs only from installed and project-enabled addons; repository content alone never brings code (ADD-04)                                                                                                      | implemented          |
| `RULE-27` | Rule schema 5 (3.4.0)            | `where.field.<name>` and `where.min_lines` need schema 5; the loader reads 2 to 5; `rule --create` and every built-in rule use schema 5 (section 6.8)                                                              | implemented          |

## 18. Invariants and limits

INVARIANT: the loader refuses unknown sections and keys, a `fix.kind` the fixer registry does not hold (REG-05), and
the reserved kinds `python` and `plugin` (`sources/rules/loader.py`, `JT_RULES_JCCS_Loader`).
INVARIANT: a stable rule has at least one good and one bad example (`sources/rules/loader.py`).
INVARIANT: every example of every built-in rule passes, and its fixes reach a fixpoint (`jccs test`,
`sources/engine/examples.py:run_rule_examples`).
INVARIANT: `suppressible` is false for every `fatal` rule (`sources/rules/loader.py`).
INVARIANT: a manual check uses `kind = manual_review` (`sources/rules/loader.py`).
INVARIANT: a custom rule never takes the code or a selector of another rule of its language, except the code of the
rule it duplicates, kept as an alias (`sources/rules/catalog.py:RuleCatalog`).
INVARIANT: an active rule disables the active rules it `supersedes`, and an active rule whose `conflicts_with` names
another active rule stops the run with exit 3 (`sources/engine/plan.py:build_plan`, `JT_plan_relations`).
LIMIT:     baselines do not exist (06-diagnostic-system.md); `suppressible` governs inline suppression only, since 3.5.0
(25-inline-suppression.md).
LIMIT:     checks declare no triggers; each check walks its own view of the file, over the node indexes memoised per
unit (26-check-speed.md).
LIMIT:     regexes are length-capped but have no time budget; `jccs/rule-timeout` does not exist.
LIMIT:     there is no `skip_on_syntax_error` key; syntax checks skip `ERROR` regions because those nodes carry no
structure.
LIMIT:     no built-in rule sets `docs_url`; `explain` links the generated reference page instead (15-explanations.md
§4.2).
INVARIANT: every built-in rule is at the current schema (`RULE_SCHEMA_VERSION`, 5) and sets `rationale` and `advice`
(`JT_RULES_JCCS_Rationales`).
INVARIANT: a key newer than the schema of its file is refused (`sources/rules/loader.py`, `JT_loader_rule_schemas`).
LIMIT:     `docs_url` is not validated as a URL (`sources/rules/loader.py`).
LIMIT:     only `verbs.txt` is shipped under `sources/rules/data/`; there is no English dictionary.
TODO:      per-version presets (`epitech-v<N>`); only the `epitech` preset exists (RULE-16, 16-project-setup.md).
TODO:      a machine-readable rule schema used by `rule --validate`; today the loader constants and
`docs/reference/rule-file-format.md` describe it.
TODO:      per-primitive triggers and single-pass dispatch (09-performance.md).
TODO:      regex time budget and `jccs/rule-timeout` (09-performance.md).
TODO:      differential testing against Banana for the fully checked rules (11-testing-and-quality-assurance.md).

## 19. Open questions

1. C-L2: indentation of `case` labels and of continuation lines (section 15, item 3).
2. Language extensions: severity and exact list (section 15, item 5).
3. C-O4: which files and folders the rule covers (section 15, item 9).
4. C-C1: whether a `switch` counts as a branching level (section 15, item 10).
5. C-G8 versus C-A3 at end of file (section 15, item 11).
6. Plugins: are `plugin` rules wanted at all, given the CI security trade-off? Answered by 18-addon-system.md: no
   `plugin` kind; code comes from addons installed by the user and enabled per project (ADD-01, ADD-04, RULE-26).
7. Should `check --explain` print the whole rationale or only its first sentence when it is long
   (15-explanations.md)?
