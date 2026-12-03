# 03 — Rule System

|                     |                                                                               |
|---------------------|-------------------------------------------------------------------------------|
| **Status**          | v0.4 — implemented (42 rule files, 22 primitives, 13 fix primitives)          |
| **Date**            | 2026-12-02                                                                    |
| **Depends on**      | 01 Core architecture, 02 CLI (selectors), 04 C analysis (facts and layers)    |
| **Feeds**           | 04 (required facts, section 9), 05, 06 (review diagnostics), 07, 09, 11       |
| **Decision prefix** | `RULE-`                                                                       |
| **Iterates with**   | 05 Configuration (rule arguments live in config)                              |
| **Reference**       | Epitech C Coding Style **v8** (`resources/epitech_c_coding_style.pdf`)        |

### Changes since v0.3

| Area | v0.3 | v0.4 |
|------|------|------|
| Fixes | 4 checks declared a `fix.kind` that nothing implemented | 13 fix primitives (`sources/fixers/`), 21 fixable checks across C-G2, C-G3, C-G6, C-G7, C-G8, C-L2, C-L3, C-L4, C-L6, C-V3, C-A3 (section 4.1); unknown `fix.kind` refused by the loader; examples verify their fixes |

### Changes since v0.2

| Area | v0.2 | v0.3 |
|------|------|------|
| Rules | 7 pilot rules described | All 41 numbered rules + language extensions shipped as `.ini` files, written from the letter of the v8 document |
| Catalogue | 26 primitives, some only sketched | 22 implemented primitives (section 6.3); `text_template` dropped (C-G1 uses an anchored `text_regex`), `line_statement_count` / `declaration_placement` / `brace_placement` details folded into `node_forbid` virtual fields and `brace_placement` |
| Spacing | `space.<class>.before/after` table | `classes` list of fixed classes, one per sentence of C-L3 / C-V3 (section 6.4) |
| `node_forbid` | many named predicates | `pattern.parent/not_parent/ancestor/not_ancestor` + generic `pattern.fields` conditions with virtual fields (section 6.5) |
| Naming | `classes.<class>` | `case.<class>` full-match regex per class, `require_word` / `forbid_names` word sets |
| Heuristic / manual checks | severity of the rule | always `severity = info` (RULE-18) |
| Template | — | unchanged (section 5.2): every primitive key is a primitive-specific parameter |

### Changes since v0.1

| Area              | v0.1                                                  | v0.2                                                                                                  |
|-------------------|-------------------------------------------------------|-------------------------------------------------------------------------------------------------------|
| Coverage          | No rule-by-rule analysis                              | Full coverage matrix of the 41 numbered rules + 2 unnumbered sections (section 4)                     |
| Taxonomy          | `formatting`, `naming`, ... (from `tree.md`)          | The 8 sections of the official document (already the directory names in `sources/rules/categories/`)  |
| Identifiers       | kebab-case                                            | snake_case (directory and Python module names), official code as alias and display code (RULE-01)     |
| Rule file         | One `[pattern]` per rule, `builtin` for anything else | A rule is a set of `[check:*]` sections built from a catalogue of primitives (sections 6-7)           |
| Detection         | Implicitly automatic                                  | `automatic` / `heuristic` / `manual`; heuristic and manual checks emit *review* diagnostics (RULE-13) |
| Examples          | Inline `code =`, broke on indentation and `#` lines   | `                                                                                                     |`-prefixed lines with escapes, multi-file examples, byte-exact fixtures (RULE-14)                    |
| Analysis contract | Implicit                                              | Explicit list of facts the rules need, handed to plan 04 (section 9)                                  |

## 1. Purpose and scope

Roadmap definition: *define rule identifiers, categories, severity, metadata, execution, dependencies, configuration and exceptions.*

**Hard requirement of v0.2:** the rule definition format must be able to express and run **every rule of the Epitech C Coding Style v8**, including the parts the official checker (Banana) leaves to human review. Section 4 proves it rule by rule; section 8 shows complete files for the hardest shapes.

Goals:

- Rules are **declared in `.ini` files** and executed by the engine from that declaration. Adding a rule never requires touching the engine.
- A rule is a **set of checks**. Each check uses a **primitive** from a fixed, versioned catalogue (section 6) configured by data, or a Python entry point when no primitive fits.
- Rules created by `jccs rule --create` are usable immediately, with the same expressive power as built-in ones, apart from Python code (RULE-02).

Out of scope: how source is parsed (04), how config files merge (05), the diagnostic data model (06), fix application (07).

## 2. Inputs

- **Epitech C Coding Style v8**: 4 severities, 8 sections, 41 numbered rules, 2 unnumbered sections (*Multiline statements*, *Language extensions*), plus *implicit rules* (unwritten good practice, info level). Each rule carries a Banana support tag: fully checked, partially checked, or manual only.
- Existing rule directories: `files_organization`, `global_scope`, `functions`, `layout_inside_a_function_scope`, `variables_and_types`, `control_structures`, `header_files`, `advanced`.
- CLI (plan 02): rules addressed by `<category> <rule>`, plus `--create`, `--show`, `--set`, `--enable`, `--disable`, `--delete`, `--validate`, `--reset`, `--duplicate`, `--export`, `--import`, `--search`.
- Legacy model (`RuleManager`, `level` 0-3, `VAR_<name>`): replaced, see plan 01 section 9.

Rule texts are **paraphrased** in rule files and docs, never copied verbatim from the official document.

## 3. Identity, taxonomy and severity

### 3.1 Identity

- **Rule ID = `<category>/<name>`**, both `^[a-z][a-z0-9_]*$` (snake_case), e.g. `functions/number_of_lines`. They double as directory and Python module names. IDs are **immutable** once released; a rename keeps the old ID as a deprecated alias for at least one major version.
- **Display code:** `[rule] code`, by default the Epitech reference (`C-F4`). Reports show the code, and the check ID when the rule has several checks: `C-L1:assignment_in_condition`.
- **Aliases:** the Epitech reference is always an alias. Aliases resolve in selectors (`--only C-F4`), config sections and suppression comments.

### 3.2 Taxonomy (RULE-08)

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
| `extensions` *(new)*             | —              | Unnumbered *Language extensions* section                       |

Custom rules may live in any of these categories, or in custom categories. They may not reuse a built-in rule *name* (RULE-10).

### 3.3 Severity

Severities are exactly the official ones.

| Level   | Official meaning                                                | Default effect             | Inline-suppressible                        |
|---------|-----------------------------------------------------------------|----------------------------|--------------------------------------------|
| `info`  | Trivial good-practice points; also every *implicit* rule        | Never fails by default     | yes                                        |
| `minor` | Visual presentation; repeated violations make code hard to read | Fails at default threshold | policy-dependent                           |
| `major` | Structure and practices harmful to code quality                 | Fails                      | policy-dependent                           |
| `fatal` | Contradicts the purpose of programming in C; project rejected   | Fails                      | **never** (`suppressible` forced to false) |

The default severity is per rule; a check may override it (section 5.3); config may override it per rule (plan 05). The effective severity is resolved at bind time (plan 01, phase 6).

### 3.4 Detection level (RULE-13)

Banana only partly covers the document, so JCCS states how reliable each check is:

| `detection` | Meaning                                                                                      | Output                                                                                                 |
|-------------|----------------------------------------------------------------------------------------------|--------------------------------------------------------------------------------------------------------|
| `automatic` | Decidable from the source; no false positives expected on valid C                            | Normal diagnostic                                                                                      |
| `heuristic` | Approximation of a semantic rule (verbs in names, magic numbers, const-correctness, linkage) | Diagnostic flagged `review`; counts toward failure only with `check --strict-heuristics` (plan 02 gap) |
| `manual`    | Not decidable (coherence, levels of abstraction, "meaningful" names)                         | **Review item** at the relevant location (function, struct, file); never counts toward failure         |

Review items let `jccs` produce the checklist a human grader goes through, so "manual" rules still *run* (plan 06 adds a `review` flag to `Diagnostic`; plan 08 renders a "To review" section).

## 4. Epitech v8 coverage matrix

Generated from the shipped rule files (`sources/rules/categories/`), which are the source of truth.

Legend. **Sev:** F fatal, Ma major, Mi minor, I info. **Banana:** ✓ full, ◐ partial, ✗ manual. **Det:** A automatic, H heuristic, M manual (one letter per check). Checks without a severity in brackets use the rule severity; heuristic and manual checks always report at `info` (decision RULE-18).

| Code | Rule ID | Sev | Banana | Files | Checks (`id`: primitive — parameters [selection]) | Det |
|------|---------|-----|--------|-------|----------------------------------------------------|-----|
| C-O1 | `files_organization/contents_of_the_repository` | Ma | ✓ | any | `compiled`: `path_pattern` — `patterns`=@compiled_patterns<br>`compiled_content`: `content_sniff` — `formats`=elf, mach_o, pe, archive<br>`temporary`: `path_pattern` — `patterns`=@temporary_patterns<br>`unnecessary`: `manual_review` (info) — `question`=Is '{name}' necessary in the repository? [target `file`; kind other] | A A A M |
| C-O2 | `files_organization/file_extension` | Ma | ✗ | any | `c_like_extension`: `path_pattern` (info) — `patterns`=@source_patterns<br>`c_content`: `content_sniff` (info) — `formats`=c_source [kind other] | H H |
| C-O3 | `files_organization/file_coherence` | Ma | ◐ | c, h | `functions_per_file`: `node_metric` — `measure`=count:function_definition, `max`=@max_functions [target `file`]<br>`non_static_per_file`: `node_metric` — `measure`=count:function_definition, `max`=@max_non_static [target `file`; storage not static]<br>`logical_entity`: `manual_review` (info) — `question`=Does {name} match a single logical entity, grouping only related functions? [target `file`] | A A M |
| C-O4 | `files_organization/naming_files_and_folders` | Mi | ◐ | c, h | `snake_case`: `naming` — `case.file`=[a-z0-9_]+, `case.directory`=[a-z0-9_]+ [target `path_component`]<br>`vague_name`: `naming` (info) — `forbid_names`=@vague_names, `forbid_names_in`=file [target `path_component`]<br>`meaning`: `manual_review` (info) — `question`=Is the name of {name} (and of its folders) English, clear, precise, explicit and unambiguous? [target `file`] | A H M |
| C-G1 | `global_scope/file_header` | Mi | ✓ | c, h, make | `c_header`: `text_regex` — `on`=text, `mode`=require, `anchor`=file_start, `pattern`=\A/\*\n\*\* EPITECH PROJECT, \d{4}\n\*\* \S.*\n\*\* File description:\n(?:\*\* .*\S.*\n)+\*/(?:\n\|\Z) [kind c/h]<br>`makefile_header`: `text_regex` — `on`=text, `mode`=require, `anchor`=file_start, `pattern`=\A##\n## EPITECH PROJECT, \d{4}\n## \S.*\n## File description:\n(?:## .*\S.*\n)+##(?:\n\|\Z) [kind make] | A A |
| C-G2 | `global_scope/separation_of_functions` | Mi | ✓ | c, h | `between_functions`: `blank_lines` — `region`=between:function_definition, `exact`=1 | A |
| C-G3 | `global_scope/indentation_of_preprocessor` | Mi | ✓ | c, h | `directive_indent`: `indentation` — `mode`=preprocessor, `unit`=@indent_unit | A |
| C-G4 | `global_scope/global_variables` | Ma | ✓ | c, h | `mutable_global`: `global_mutability` — `include_static_locals`=true | A |
| C-G5 | `global_scope/include` | Ma | ✓ | c, h | `header_only`: `directive` — `names`=include, `operand_pattern`=^(?:<[^>]*\.h>\|"[^"]*\.h")$ | A |
| C-G6 | `global_scope/line_endings` | Mi | ✓ | c, h | `carriage_return`: `text_regex` — `on`=bytes, `pattern`=\r<br>`backslash_end`: `text_regex` — `on`=line, `pattern`=\\$ | A A |
| C-G7 | `global_scope/trailing_spaces` | Mi | ✓ | c, h | `trailing`: `text_regex` — `on`=line, `pattern`=[ \t]+$ | A |
| C-G8 | `global_scope/leading_trailing_lines` | Mi | ✓ | c, h | `leading`: `blank_lines` — `region`=file_start, `max`=0<br>`trailing`: `blank_lines` — `region`=file_end, `max`=1 | A A |
| C-G9 | `global_scope/constant_values` | Mi | ✗ | c, h | `magic_number`: `literal_usage` (info) — `allowed`=@trivial_values | H |
| C-G10 | `global_scope/inline_assembly` | F | ✓ | c, h | `asm`: `token_forbid` — `values`=asm, __asm__, __asm | A |
| C-F1 | `functions/coherence_of_functions` | Mi | ✗ | c, h | `single_responsibility`: `manual_review` (info) — `question`=Does '{name}' do only one thing, at one level of abstraction, with a single reason to change? [target `function_definition`] | M |
| C-F2 | `functions/naming_functions` | Mi | ◐ | c, h | `snake_case`: `naming` — `case.function`=[a-z0-9_]+ [target `identifier`]<br>`verb`: `naming` (info) — `require_word`=@verbs, `require_word_in`=function, `exempt`=@exempt_names [target `identifier`]<br>`meaning`: `manual_review` (info) — `question`=Does the name '{name}' define the task the function executes, in English? [target `function_definition`] | A H M |
| C-F3 | `functions/number_of_columns` | Ma | ✓ | c, h, make | `columns`: `line_metric` — `measure`=visual_columns, `tab_width`=@tab_width, `max`=@max_columns | A |
| C-F4 | `functions/number_of_lines` | Ma | ✓ | c, h | `body_lines`: `node_metric` — `measure`=body_lines, `max`=@max_lines [target `function_definition`] | A |
| C-F5 | `functions/number_of_parameters` | Ma | ✓ | c, h | `parameters`: `node_metric` — `measure`=named_parameters, `max`=@max_parameters [target `function_declarator`]<br>`variadic_bypass`: `manual_review` (info) — `variadic_only`=true, `question`=Is the variadic function '{name}' used to circumvent the limit of parameters? [target `function_declarator`] | A M |
| C-F6 | `functions/functions_without_parameters` | Ma | ✓ | c, h | `empty_list`: `node_forbid` — `node`=parameter_list, `pattern.fields`=empty=true | A |
| C-F7 | `functions/structures_as_parameters` | Ma | ✓ | c, h | `by_copy`: `node_forbid` — `node`=parameter, `pattern.fields`=record_by_copy=true | A |
| C-F8 | `functions/comments_inside_a_function` | Mi | ✓ | c, h | `comment_in_body`: `token_forbid` — `kinds`=comment [context function_body] | A |
| C-L1 | `layout_inside_a_function_scope/code_line_content` | Ma | ◐ | c, h | `several_statements`: `node_forbid` — `node`=expression_statement, return_statement, break_statement, continue_statement, goto_statement, declaration, type_definition, if_statement, for_statement, while_statement, do_statement, switch_statement, compound_statement, `pattern.fields`=shares_line_with_previous=true<br>`several_assignments`: `node_forbid` — `node`=assignment_expression, `pattern.parent`=assignment_expression, init_declarator<br>`assignment_in_condition`: `node_forbid` — `node`=assignment_expression, `pattern.ancestor`=condition<br>`assignment_in_expression`: `node_forbid` — `node`=assignment_expression, `pattern.not_parent`=assignment_expression, init_declarator, `pattern.not_ancestor`=condition, `pattern.fields`=value_used=true<br>`condition_and_statement`: `node_forbid` — `node`=if_statement, while_statement, for_statement, switch_statement, `pattern.fields`=body_on_header_line=true<br>`for_part`: `node_forbid` — `node`=comma_expression, `pattern.parent`=for_init, for_update<br>`side_effect`: `node_forbid` — `node`=update_expression, `pattern.fields`=value_used=true<br>`logic_statement`: `node_forbid` — `node`=logical_expression, `pattern.parent`=expression_statement | A A A A A A A A |
| C-L2 | `layout_inside_a_function_scope/indentation` | Mi | ◐ | c, h | `tabulation`: `indentation` — `mode`=tabs<br>`unit`: `indentation` — `mode`=multiple_of, `unit`=@indent_unit<br>`level`: `indentation` (info) — `mode`=block, `unit`=@indent_unit | A A H |
| C-L3 | `layout_inside_a_function_scope/spaces` | Mi | ✓ | c, h | `separator`: `spacing` — `classes`=separator, tab_separator<br>`comma`: `spacing` — `classes`=comma<br>`semicolon`: `spacing` — `classes`=semicolon, for_semicolon<br>`keyword`: `spacing` — `classes`=keyword, else<br>`function_bracket`: `spacing` — `classes`=call_paren<br>`unary_operator`: `spacing` — `classes`=unary_operator<br>`binary_operator`: `spacing` — `classes`=binary_operator, ternary_operator | A A A A A A A |
| C-L4 | `layout_inside_a_function_scope/curly_brackets` | Mi | ✓ | c, h | `opening`: `brace_placement` — `check_close`=false<br>`closing`: `brace_placement` — `check_open`=false | A A |
| C-L5 | `layout_inside_a_function_scope/variable_declarations` | Ma | ✓ | c, h | `beginning_of_function`: `node_forbid` — `node`=declaration, type_definition, `pattern.fields`=misplaced_declaration=true<br>`one_per_statement`: `node_forbid` — `node`=declaration, `pattern.fields`=declarator_count>1, in_function=true | A A |
| C-L6 | `layout_inside_a_function_scope/blank_lines` | Mi | ✓ | c, h | `after_declarations`: `blank_lines` — `region`=after:declarations, `exact`=1<br>`other_blank_line`: `blank_lines` — `region`=function_body | A A |
| C-V1 | `variables_and_types/naming_identifiers` | Mi | ◐ | c, h | `snake_case`: `naming` — `case.variable`=[a-z0-9_]+, `case.parameter`=[a-z0-9_]+, `case.field`=[a-z0-9_]+, `case.tag`=[a-z0-9_]+, `case.label`=[a-z0-9_]+, `case.macro_parameter`=[a-z0-9_]+ [target `identifier`]<br>`typedef`: `naming` — `case.typedef`=[a-z0-9_]*_t [target `identifier`]<br>`upper_snake_case`: `naming` — `case.macro`=[A-Z0-9_]+, `case.constant`=[A-Z0-9_]+, `case.enumerator`=[A-Z0-9_]+ [target `identifier`] | A A A |
| C-V2 | `variables_and_types/structures` | Ma | ✗ | c, h | `coherent_entity`: `manual_review` (info) — `question`=Do the fields of '{name}' form a coherent entity, kept as small as possible? [target `struct_definition`] | M |
| C-V3 | `variables_and_types/pointers` | Mi | ✓ | c, h | `asterisk`: `spacing` — `classes`=pointer_star | A |
| C-C1 | `control_structures/conditional_branching` | Ma | ✓ | c, h | `depth`: `nesting_depth` — `counted`=if_statement, for_statement, while_statement, do_statement, switch_statement, `max`=@max_depth | A |
| C-C2 | `control_structures/ternary_operators` | Ma | ◐ | c, h | `nested`: `node_forbid` — `node`=conditional_expression, `pattern.ancestor`=conditional_expression<br>`unused_value`: `node_forbid` — `node`=conditional_expression, `pattern.fields`=value_used=false | A A |
| C-C3 | `control_structures/goto` | Ma | ✓ | c, h | `goto`: `token_forbid` — `kinds`=keyword, `values`=goto | A |
| C-H1 | `header_files/content` | Ma | ◐ | c, h | `header_items`: `top_level_items` — `forbidden`=function_definition [kind h]<br>`source_items`: `top_level_items` — `forbidden`=prototype, typedef, record_declaration, extern_variable, macro, static_inline_function [kind c]<br>`conditional_in_source`: `top_level_items` (info) — `forbidden`=conditional_directive [kind c]<br>`needed_include`: `manual_review` (info) — `question`=Does {name} only include the headers it needs itself? [target `file`; kind h] | A A A M |
| C-H2 | `header_files/include_guard` | Ma | ✓ | h | `guard`: `include_guard` | A |
| C-H3 | `header_files/macros` | Ma | ✓ | c, h | `single_line`: `directive` — `names`=define, `forbid_continuation`=true<br>`single_statement`: `directive` — `names`=define, `body_forbid`=;<br>`shortening`: `directive` (info) — `names`=define, `require_literal_body`=true | A A H |
| C-A1 | `advanced/constant_pointers` | I | ✗ | c, h | `const_candidate`: `const_correctness` (info) | H |
| C-A2 | `advanced/typing` | I | ✗ | c, h | `size_type`: `type_accuracy` (info) | H |
| C-A3 | `advanced/line_break_at_end_of_file` | I | ✓ | c, h | `final_newline`: `text_regex` — `on`=bytes, `pattern`=\n\Z, `mode`=require, `anchor`=file_end | A |
| C-A4 | `advanced/static` | I | ✗ | c | `should_be_static`: `symbol_linkage` (info) — `symbol_kinds`=function, variable, `exempt`=@exempt_names | H |
| — | `extensions/language_extensions` | I | — | c, h | `keyword`: `token_forbid` — `values`=@extension_keywords<br>`pragma_once`: `directive` — `names`=pragma, `operand_forbid`=^once\b<br>`escape_e`: `token_forbid` — `kinds`=string, char [name `(?<!\\)(?:\\\\)*\\e`]<br>`statement_expression`: `node_forbid` — `node`=parenthesized_expression, `pattern.fields`=statement_expression=true | A A A A |
| — | *Multiline statements* | — | — | — | No separate rule: backslash continuation is C-G6 `backslash_end`, continuation indentation is C-L2 `level` | — |
| — | *Implicit rules* | I | ✗ | — | Not enumerable; the `implicit` category is reserved for custom `manual_review` rules | M |

**Totals:** 42 rule files (41 numbered rules + language extensions), 85 checks. Every numbered rule runs; manual parts produce review items.

### 4.1 Fixable checks (plan 07)

Checks that declare `fix = safe` and the fix primitive (`fix.kind`) that resolves their findings. Every fix only changes whitespace and line breaks; the fix engine verifies it (the non-whitespace token stream must be identical, parse errors must not increase) and rejects it otherwise. Heuristic and manual checks never carry a fix.

| Code | Check | `fix.kind` | What the fix does |
|------|-------|------------|-------------------|
| C-G2 | `between_functions` | `separate_functions` | Exactly one empty line right after the previous function; other empty lines of the gap removed (comments kept) |
| C-G3 | `directive_indent` | `indent_directive` | Leading whitespace of the directive set to its nesting depth × `indent_unit` spaces |
| C-G6 | `carriage_return` | `normalize_line_endings` | `\r\n` / `\r` line ending replaced by `\n` (a `\r` that is not a line ending is left alone; `backslash_end` is not fixable) |
| C-G7 | `trailing` | `strip_trailing_whitespace` | Trailing spaces and tabs removed |
| C-G8 | `leading` | `remove_leading_blank_lines` | Empty lines at the start of the file removed |
| C-G8 | `trailing` | `trim_trailing_blank_lines` | Empty lines at the end of the file beyond `max` removed |
| C-L2 | `tabulation` | `indent_with_spaces` | Tabulations of the indentation replaced by spaces (tab stops every 4 columns) |
| C-L2 | `unit` | `round_indentation` | Indentation set to the nearest whole level the syntax tree accepts for the line (deeper level on a tie); `level` (heuristic) is not fixed |
| C-L3 | `separator`, `comma`, `semicolon`, `keyword`, `function_bracket`, `unary_operator`, `binary_operator` | `fix_spacing` | Whitespace around the token set as its spacing class requires (section 6.4); a gap that spans lines is left alone |
| C-L4 | `opening`, `closing` | `place_braces` | Bracket moved: alone on its line for a function body, at the end of the statement line otherwise, closing bracket alone or followed by `else` / `while`; never across a `//` comment or a directive |
| C-L6 | `after_declarations` | `blank_after_declarations` | Exactly one blank line right after the last declaration |
| C-L6 | `other_blank_line` | `remove_blank_line` | The blank line removed |
| C-V3 | `asterisk` | `fix_spacing` | Asterisk attached to its right, preceded by a space unless after `(` or `*` |
| C-A3 | `final_newline` | `ensure_final_newline` | Line break (the file's dominant end of line) added at the end |

The loader refuses a `fix.kind` that is not in this catalogue (`sources/fixers/kinds.py`). Rule examples that produce fixable findings are also fixed when the examples run: the fixes must reach a fixpoint without any rejected fix, and fixing the result again must change nothing.

## 5. Rule definition file (`.ini`) — schema 2

### 5.1 Dialect

Plan 05 section 3 applies (strict INI). This plan adds four constraints, all needed because rule files embed C code:

| Constraint                                     | Why                                                                                                                                                                                               |
|------------------------------------------------|---------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------|
| Interpolation **off**                          | `%` is common in C (`printf("%d")`) and in regexes                                                                                                                                                |
| Inline comments **off** (`;`/`#` mid-line)     | C code is full of `;` and `#`                                                                                                                                                                     |
| Code lines are **prefixed with `\|`**          | INI strips leading/trailing whitespace of continuation lines and treats lines starting with `#` as comments, which would destroy indentation (C-L2), trailing spaces (C-G7) and directives (C-G3) |
| Escapes inside `\|` lines: `\t` `\r` `\s` `\\` | Express tabs, carriage returns and trailing spaces exactly                                                                                                                                        |

A code line is `|` followed by the content. Everything after the first `|` is kept byte-for-byte, then escapes are decoded. An empty line in the snippet is a bare `|`. Byte-exact cases (missing final newline, binary files) use `fixture =` instead (section 5.5).

**Argument references:** inside a `[check:*]` section, a value of the form `@name` reads the effective value of argument `name`. Check parameters are fixed implementation details; arguments are what users tune (RULE-15).

### 5.2 Template

`jccs rule --create <category> <name>` writes this file with every field present. An empty value means "not set" and the documented default applies.

```ini
# JCCS rule definition (schema 2)
# Generated by `jccs rule --create <category> <name>`.
# An empty value means "not set": the documented default applies.
# Code lines start with "|"; escapes: \t \r \s (space) \\ .

[rule]
# Schema version of this file; required.
schema = 2
# Must equal <category>/<name> and the file location.
id = <category>/<name>
# Code shown in reports; default: [epitech] ref, else id.
code =
title =
# One-paragraph paraphrase of the rule (never a verbatim copy of the official text).
summary =
rationale =
# Comma-separated file kinds: c, h, make | any.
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
# Primitive from the catalogue (section 6), or `python` for a built-in implementation.
kind =
# Python entry point "module:Class"; only for kind = python (built-in) or plugin.
entry =
description =
# Overrides of [rule] values for this check only.
severity =
detection =
applies_to =
# Selection (section 6.2).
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
# Fix primitive (plan 07, catalogue in section 4.1), e.g. strip_trailing_whitespace.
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

### 5.3 Field rules

- `[rule]`, at least one `[check:*]`, and at least one good and one bad `[example:*]` are mandatory for `status = stable` (section 13).
- Unknown sections and keys are errors (`rule --validate`, exit 3), except keys a primitive's schema declares.
- `check_id` and `example_id` follow `^[a-z][a-z0-9_]*$`.
- A check inherits `severity`, `detection` and `applies_to` from `[rule]` unless it overrides them. C-H1 `conditional_in_source` uses this to report at `info` inside a `major` rule.
- `detection = manual` checks must use `kind = manual_review` or produce only review items (validated).
- Every `@reference` must name a declared argument with a compatible type (validated at load).

### 5.4 Argument types

| Type           | Config syntax                           | Notes                                                                       |
|----------------|-----------------------------------------|-----------------------------------------------------------------------------|
| `int`, `float` | `80`, `0.5`                             | `min`/`max` enforced                                                        |
| `bool`         | `true` / `false`                        | Nothing else accepted                                                       |
| `str`          | text                                    |                                                                             |
| `enum`         | one of `choices`                        |                                                                             |
| `regex`        | pattern                                 | Compiled at load, length-capped (section 7.4)                               |
| `list`         | comma-separated, or one item per line   | Items typed by `item_type`                                                  |
| `glob`, `path` | pattern / relative path                 | Paths resolved against the defining file                                    |
| `template`     | `\|` lines with `{placeholder}` markers | Compiled to an anchored pattern; used by C-G1                               |
| `word_set`     | inline list, or `file:<relative path>`  | Dictionaries and verb lists (C-O4, C-F2, C-V1); shipped under `rules/data/` |

CLI overrides (`check --override`), config values and defaults go through the **same** coercion. Errors from the CLI exit with 2, errors from files with 3.

### 5.5 Examples (RULE-14)

- An example is a group of `[example:<id>:file:<path>]` sections. `<path>` is the file's name inside a temporary project. It is significant for repository rules (C-O1, C-O2, C-O4) and project rules (C-A4, C-F7 typedefs from another file).
- `bad` examples must produce **exactly** the `expect` list. `good` examples must produce no diagnostic from this rule, and their `expect` may list only review items. Review items are always compared, so manual checks are tested too.
- `fixture =` points to a file next to the `.ini`, copied byte-for-byte. Use it for missing final newline, binary/ELF files and `\r\n` files.
- The self-test runner (`jccs test`, plan 11) runs every example of every enabled rule.

## 6. Check primitives catalogue (RULE-02)

### 6.1 Principles

- A primitive is engine code (Python, shipped with JCCS) that is **generic and parameterised by data**. Rules never contain code; custom rules get the same power as built-in ones.
- Each primitive declares: the analysis layer it needs (plan 04), its parameter schema (validated at load), the targets it accepts and its dispatch triggers (plan 09).
- The catalogue is versioned with `[rule] schema`. New primitives are added in minor versions. Removing or changing a parameter's meaning requires a new schema version.
- `kind = python` with `entry = module:Class` is the escape hatch for built-in rules no primitive fits. **Goal for v1: zero Epitech rules need it.** The matrix in section 4 uses only catalogue primitives.

### 6.2 Selection (`target` and `where.*`)

| Key | Values |
|-----|--------|
| `target` | Primitive-specific (column *Targets* below); the first one is the default |
| `where.file_kind` | `c`, `h`, `make`, `other` — accepted by every primitive (intersected with `applies_to`) |
| `where.context` / `where.not_context` | `file_scope`, `function_body`, `function_header`, `control_header`, `for_header`, `condition`, `preprocessor`, `macro_body`, `comment`, `string` (token checks exclude `comment` and `string` by default) |
| `where.node` | Node kinds (`NodeKind` values, e.g. `if_statement`) |
| `where.name` | Regular expression searched in the item name |
| `where.storage` | `static`, `extern`, `none`, `not static` |

A `where.*` key a primitive does not list is a load error. For `node_metric` with a `count:<node>` measure, `where.*` filters the counted nodes.

### 6.3 Catalogue

Generated from `sources/rules/primitives/registry.py` (22 primitives).

| Primitive | Layer | Purpose | Parameters | Targets | `where.*` | Used by |
|-----------|-------|---------|------------|---------|-----------|---------|
| `blank_lines` | syntax | Count blank lines in a region (start of file, end of file, between two function definitions) and compare the count with `exact`, `min` and `max`. | `region`, `exact`, `min`, `max` | — | — | C-G2, C-G8, C-L6 |
| `brace_placement` | syntax | Position of curly brackets: an opening bracket is at the end of the line of the content it follows, except for function definitions where it is alone on its line; a closing bracket is alone on its line, except before `else` / `while` (do-while) and at the end of struct, union and enum declarations. | `check_open`, `check_close` | — | — | C-L4 |
| `const_correctness` | project | Pointer parameters of function definitions whose pointed data is never modified by the function (nor handed to code that may modify it) but is not declared `const`. | — | — | `name` | C-A1 |
| `content_sniff` | repository | Forbid files whose content has one of the given formats (compiled binaries, or C code in a file that does not have a C extension). | `formats` | — | `name` | C-O1, C-O2 |
| `directive` | tokens | Constraints on preprocessor directives: required or forbidden operand, no line continuation, forbidden tokens in macro bodies, literal-only bodies for object-like macros. | `names`, `operand_pattern`, `operand_forbid`, `forbid_continuation`, `body_forbid`, `require_literal_body`, `any_directive` | — | — | C-G5, C-H3, ext |
| `global_mutability` | syntax | Report global variables that are not constant: file-scope variables and (optionally) `static` local variables whose own top-level declarator is not `const` (`char *const p` is constant, `const char *p` is not). | `include_static_locals` | — | `name` | C-G4 |
| `include_guard` | tokens | Headers are wrapped in `#ifndef X` / `#define X` / ... / `#endif`: the guard is the first directive, its `#endif` is the last one, and only comments and blank lines are outside it (`#pragma once` does not count). | — | — | — | C-H2 |
| `indentation` | syntax | Leading whitespace of lines. Modes: `tabs` (no tab in the indentation), `multiple_of` (whole number of `unit` spaces), `block` (level of each line from the syntax tree; continuation lines one level deeper at least), `preprocessor` (directives indented by their conditional nesting depth, independently of the code). Block comment bodies and string continuations are never checked. | `mode`, `unit` | — | — | C-G3, C-L2 |
| `line_metric` | text | Measure every line of a file and compare the measure with a maximum. | `measure`, `tab_width`, `max` | — | — | C-F3 |
| `literal_usage` | syntax | Number literals written inside function bodies that are not in an allowlist of trivial values (they should be named constants or macros). | `allowed` | — | — | C-G9 |
| `manual_review` | syntax | Emit one review item per target, carrying a question for the human reviewer. Review items never count toward failure (plan 03, RULE-13). | `question`, `variadic_only` | `file`, `function_definition`, `function_declarator`, `struct_definition` | `context`, `name`, `not_context`, `storage` | C-F1, C-F2, C-F5, C-H1, C-O1, C-O3, C-O4, C-V2 |
| `naming` | syntax | Names of identifiers or paths. Each class can be given a full-match regular expression (`case.<class>`); a word list can be required in the names of some classes (any word of the name, split on `_` and case changes, must be in `require_word`, e.g. a verb in function names) and a list of names can be forbidden (`forbid_names`, e.g. vague file names). | `case.function`, `case.variable`, `case.constant`, `case.parameter`, `case.field`, `case.tag`, `case.typedef`, `case.enumerator`, `case.macro`, `case.macro_parameter`, `case.label`, `case.file`, `case.directory`, `require_word`, `require_word_in`, `forbid_names`, `forbid_names_in`, `exempt` | `identifier`, `path_component` | `name` | C-F2, C-O4, C-V1 |
| `nesting_depth` | syntax | Depth of nested node kinds: a node of a counted kind is at depth 1 + the number of its ancestors of a counted kind (inside the same function). The first node deeper than `max` on each branch is reported. An `else if` is an `if` inside the `else`, so it is one level deeper than its `if`. | `counted`, `max` | — | — | C-C1 |
| `node_forbid` | project | Forbid syntax nodes that match a structural pattern: node kind, parent / ancestor constraints, and conditions on node fields (real ones such as `operator` or `empty`, or virtual ones such as `value_used`, `declarator_count`, `body_on_header_line`, `misplaced_declaration`, `record_by_copy`). | `node`, `pattern.parent`, `pattern.not_parent`, `pattern.ancestor`, `pattern.not_ancestor`, `pattern.fields`, `location` | — | `context`, `name`, `not_context`, `storage` | C-C2, C-F6, C-F7, C-L1, C-L5, ext |
| `node_metric` | syntax | Measure syntax items (function body lines, parameter count, struct fields, number of descendant nodes of a kind) and compare the measure with `max` / `min`. For `count:<node>` measures, `where.*` filters the counted nodes; otherwise it filters the measured items. | `measure`, `max`, `min` | `function_definition`, `function_declarator`, `struct_definition`, `file` | `context`, `name`, `node`, `not_context`, `storage` | C-F4, C-F5, C-O3 |
| `path_pattern` | repository | Forbid repository files whose path matches one of a list of globs (a glob without `/` matches the file name anywhere in the tree). | `patterns` | — | `name` | C-O1, C-O2 |
| `spacing` | syntax | Whitespace around tokens, by token class: commas, semicolons (and the `for` header rule), keywords with arguments, `else`, function call/declaration parentheses, unary, binary and ternary operators, separators (one space, never a tab), and pointer asterisks (attached to their right, preceded by a space unless after `(` or `*`). | `classes` | — | — | C-L3, C-V3 |
| `symbol_linkage` | project | Report non-`static` functions and file-scope variables defined in a `.c` file and used by no other file of the project (they could be `static`). Uses the project context (cross-file references). | `symbol_kinds`, `exempt` | — | `name` | C-A4 |
| `text_regex` | text | Search a regular expression in the raw bytes, the decoded text or each line of a file, and forbid or require it. | `on`, `pattern`, `mode`, `anchor`, `skip_empty_files` | — | — | C-A3, C-G1, C-G6, C-G7 |
| `token_forbid` | tokens | Forbid tokens by kind and/or exact text, in the selected contexts. Comments and strings are skipped by default, unless the forbidden kinds are comments or strings themselves. | `kinds`, `values` | — | `context`, `name`, `not_context` | C-C3, C-F8, C-G10, ext |
| `top_level_items` | syntax | Kinds of top-level items allowed or forbidden in a file: function_definition, static_inline_function, prototype, typedef, record_declaration, extern_variable, variable_definition, macro, conditional_directive. | `forbidden` | — | — | C-H1 |
| `type_accuracy` | syntax | Hints that a more accurate type fits: plain integer types used for names that hold a size or a length, or initialised from a size (strlen, sizeof). | — | — | `name` | C-A2 |
| `python` / `plugin` | — | Reserved; rejected at load (decision of 2026-12-01) | `entry` | — | — | — |

### 6.4 Spacing classes (C-L3, C-V3)

`spacing` takes `classes`, a list of the token classes to check. Each class encodes one sentence of the coding style; positions come from the token stream, operator roles from the syntax tree.

| Class | Rule |
|-------|------|
| `separator` | Whitespace between two code tokens on a line is exactly one space; several spaces are accepted before a comment and inside directives (the coding style's own examples align them) |
| `tab_separator` | A tabulation is never a separator (directives and comments included) |
| `comma` | No space before a comma; one space (or end of line) after it |
| `semicolon` | No space before a semicolon |
| `for_semicolon` | Inside a `for` header, a semicolon not immediately followed by another semicolon is followed by one space (`for (;;)` is therefore reported: the second `;` is followed by `)`) |
| `keyword` | `if while for switch case return goto` are followed by a space when they have an argument (`return;` is fine) |
| `else` | `else` is surrounded by spaces (or a line break) |
| `call_paren` | No space between a function name and its bracket (calls and function declarators) |
| `unary_operator` | No space after `! ~ - + &`, prefix `++ --`, `sizeof` before `(`; no space before postfix `++ --` |
| `binary_operator` | Binary and assignment operators have one space (or a line break) on both sides; `*` multiplication included |
| `ternary_operator` | `?` and `:` have one space (or a line break) on both sides |
| `pointer_star` | Pointer `*` (declarators, casts, dereference) is attached to its right, and preceded by one space unless it follows `(` or `*` |

### 6.5 Structural patterns (`node_forbid`)

```ini
node = assignment_expression
pattern.ancestor = condition
pattern.not_parent = for_init
pattern.fields = value_used=true, operator!==
```

- `node`: forbidden node kinds (list).
- `pattern.parent` / `pattern.not_parent`: kinds the direct parent must / must not have.
- `pattern.ancestor` / `pattern.not_ancestor`: some ancestor must have / no ancestor may have one of these kinds.
- `pattern.fields`: comma-separated `<field><op><value>` conditions (`=`, `!=`, `>`, `<`, `>=`, `<=`). Fields are the node fields of the parser (`operator`, `empty`, `void`, `variadic`, `statement_expression`...) or virtual fields: `value_used`, `declarator_count`, `shares_line_with_previous`, `body_on_header_line`, `misplaced_declaration`, `record_by_copy` (resolves typedefs through the project context), `in_function`.
- `location`: `node` (default), `operator` or `name`.
## 7. Execution model

### 7.1 Scopes and layers

The layers a rule needs are the union over its checks' primitives: R (repository) < T (text) < K (tokens) < S (syntax) < P (project). The engine builds only the layers needed by the **selected** rules (plan 09).

```python
class Primitive(Protocol):
    kind: str
    layer: Layer
    schema: ParamSchema
    def check(self, view: View, params: BoundParams, rule: RuleContext) -> Iterable[Diagnostic]: ...
```

`View` is `RepositoryView`, `TextView`, `TokenView`, `SyntaxView` or `ProjectView` (plan 04 section 11).

### 7.2 Contract (RULE-04)

- A check is a **pure, deterministic function** of its view and parameters: no I/O, no global state, no clock, no randomness, no mutation of the view.
- **Single pass:** checks declare triggers (token kinds, node kinds), and the engine dispatches one traversal per layer to every interested check (plan 09).
- **Ordering:** checks run independently; output is sorted afterwards (plan 06).
- **Failure isolation:** an exception in a check is caught per (file, rule, check), reported as `jccs/internal-error`, and makes the run exit 1.
- **Syntax errors:** S-layer checks skip error regions by default (`skip_on_syntax_error = true`) and report one `jccs/syntax-error` per file (plan 04). K-layer fallbacks report with the `review` flag.
- **Report granularity:** `report` deduplicates findings, e.g. C-F4 reports once per function rather than once per extra line.

### 7.3 Trust model

| Kind                               | Executes code | Allowed from                                                                                                        |
|------------------------------------|---------------|---------------------------------------------------------------------------------------------------------------------|
| Catalogue primitives (`.ini` only) | no            | Anywhere, including repository config                                                                               |
| `python` (built-in)                | yes (shipped) | Built-in rules only                                                                                                 |
| `plugin`                           | yes (user)    | Off by default; enabled only from **user-level** config or an explicit flag, never from repository config (RULE-02) |

### 7.4 Regex safety

User regexes and templates are compiled at load, length-capped, and run with a per-file time budget. A runaway pattern becomes `jccs/rule-timeout`, and `rule --validate` then flags it (plan 09).

## 8. Worked rule files

The shipped files under `sources/rules/categories/<category>/<name>.ini` are the reference examples (one per rule of section 4, each with good and bad examples run by the self-tests). Two of them show the hardest shapes:

### 8.1 C-L1 — several structural checks under one rule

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

### 8.2 C-O4 — path naming, heuristic word list and manual review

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

## 9. Analysis facts required (contract with plan 04)

Derived from the matrix. Plan 04 must provide each fact, or the listed rules cannot run.

| Fact                                                                                                                                       | Layer | Needed by                                      |
|--------------------------------------------------------------------------------------------------------------------------------------------|-------|------------------------------------------------|
| Repository file list (git-tracked and filesystem), file kind (`c`, `h`, `make`, other), content sniffing (ELF, Mach-O, PE, binary, C-like) | R     | C-O1, C-O2, C-O4                               |
| Raw bytes (`\r`, final `\n`), physical lines with EOL info, visual columns with `tab_width`                                                | T     | C-G6, C-G7, C-G8, C-A3, C-F3                   |
| Makefile minimal model: comment lines, header block                                                                                        | T     | C-G1, C-F3                                     |
| Tokens with context flags (comment, string, preprocessor, macro body), lossless whitespace                                                 | K     | C-G10, C-C3, C-F8, C-L3, C-V3                  |
| Directives: kind, operand, conditional nesting depth, continuation lines, macro name/parameters/body tokens                                | K     | C-G3, C-G5, C-H1, C-H2, C-H3                   |
| Comments with containment (inside function body, block comment body lines)                                                                 | K+S   | C-F8, C-L2, C-G2                               |
| Function definitions: name, storage, parameters (count, variadic, declared types, pointer depth), body span, brace positions               | S     | C-O3, C-F2, C-F4, C-F5, C-F6, C-F7, C-L4, C-G2 |
| Function declarators in prototypes and function-pointer declarations (empty vs `void` list)                                                | S     | C-F5, C-F6                                     |
| Declarations: storage, qualifiers per declarator level (`const` on pointer vs pointee), declarator count, scope, position in block         | S     | C-G4, C-L5, C-V1, C-H1                         |
| Statements with line spans and parent; `for` header parts                                                                                  | S     | C-L1, C-L2, C-L6                               |
| Expressions: unary/binary operator classification, assignments, update expressions, conditional expressions, "value used" flag             | S     | C-L1, C-L3, C-V3, C-C2, C-G9                   |
| Control structure tree with `else if` chains                                                                                               | S     | C-C1, C-L4                                     |
| Struct/union/enum definitions with fields and members; typedefs                                                                            | S     | C-V1, C-V2, C-L4, C-H1                         |
| Identifier classes (variable, parameter, function, field, tag, typedef, macro, macro parameter, global constant, enum constant)            | S     | C-V1, C-F2                                     |
| Project typedef map (name to resolved type) across headers                                                                                 | P     | C-F7, C-A2                                     |
| Project symbol table: external definitions and cross-translation-unit references                                                           | P     | C-A4                                           |
| Known prototypes, with parameter const-ness, for calls                                                                                     | P     | C-A1                                           |
| Writes through pointers (`*p =`, `p[i] =`, `p->f =`, passing to non-const parameters)                                                      | S     | C-A1                                           |

## 10. Dependencies

v1 has **no rule-to-rule dependencies** (RULE-05); rules share *analysis facts*.

| Kind                 | Field                            | Meaning                                                              |
|----------------------|----------------------------------|----------------------------------------------------------------------|
| Analysis requirement | derived from primitives          | The engine guarantees the layers exist                               |
| Tool version         | `requires_jccs = >=2.1`          | Rule skipped with a warning on older versions                        |
| Overlap              | `supersedes = other/rule`        | Superseded rule auto-disabled, with a log note                       |
| Conflict             | `conflicts_with = other/rule`    | Selecting both is a config error (exit 3)                            |

Known overlaps in the Epitech set, kept as separate rules because the document reports them separately:

- C-L1 and C-L4 on `if (c) {return p;}`.
- C-G6 and C-H3 on multi-line macros.
- C-G8 and C-A3 at end of file.
- C-L3 (multiplication) and C-V3 (pointer `*`) share token classes but never the same token.

## 11. Configuration of a rule

Every rule accepts these **universal keys** in config (`[rule:<id>]`, plan 05): `enabled`, `severity`, `include`, `exclude`, `check.<check_id>.enabled`, `check.<check_id>.severity`, plus its declared arguments.

**Where changes are written (RULE-07):** rule definition files hold defaults and are never modified by `--set/--enable/--disable/--reset`. Those actions write to the **config layer** (project scope by default). For a custom rule created by `--create`, the generated `.ini` is both definition and default, and `--reset` re-renders the template only with `--force`.

## 12. Exceptions, exemptions and selection

From coarse to fine:

1. Per-rule and per-check `include` / `exclude` globs (config).
2. Path-scoped overrides: `[override:tests/**]` (plan 05).
3. Allowlist arguments (`exempt_names`, `allowed_values`, ...).
4. Inline suppression comments (plan 06); impossible for `fatal` rules and for `suppressible = false`.
5. Baseline of known violations (plan 06).
6. Policy: the `epitech` preset forbids inline suppression and exemptions for `major`/`fatal`, because the official grader has none. Its heuristic and manual checks never fail the run.

Selection:

- Active set = rules enabled by preset/config, minus path exclusions; `--only` **replaces** it.
- Explicit selection overrides `enabled = false`.
- Unknown selector on the CLI exits with 2; an unknown rule ID inside config exits with 3 and a "did you mean" suggestion.
- Selectors: `category`, `category/rule`, `category/*`, `C-L1` (alias), `C-L1:check_id`.

## 13. Lifecycle and governance

`proposed -> preview -> stable -> deprecated -> removed`

- `preview` rules are never part of a shipped preset by default (RULE-09).
- **Definition of done for a rule:**
  - complete metadata;
  - at least one good and one bad example per check;
  - `resources/rules.md` regenerated;
  - performance budget measured;
  - false-positive review on the regression corpus (plan 11);
  - for rules Banana checks fully: **differential parity** with Banana on the corpus, with every difference either fixed or recorded as a known deviation.
- **Style version pinning (RULE-16):** each rule states `[epitech] version`. When Epitech publishes a new document version, a diff review updates the matrix (section 4) and ships a new `epitech-v<N>` preset, while the previous preset stays available for one major release.
- The coverage matrix (section 4) is a tracked artifact, regenerated from the `.ini` files, and must stay at 41/41.

## 14. Decisions register

| ID      | Decision                    | Options                                                         | Recommendation                                                                                      | Status         |
|---------|-----------------------------|-----------------------------------------------------------------|-----------------------------------------------------------------------------------------------------|----------------|
| RULE-01 | Rule identity               | Numeric codes / `category/name` kebab / snake                   | `category/name` in snake_case, immutable; Epitech code as alias and display code                    | Revised (v0.2) |
| RULE-02 | Rule implementation         | Python only / single pattern / catalogue of primitives          | Catalogue of data-driven primitives; `python` escape hatch for built-ins; `plugin` user-config only | Revised (v0.2) |
| RULE-03 | Scopes                      | Implicit / declared                                             | Derived from the primitives used by the checks                                                      | Revised (v0.2) |
| RULE-04 | Purity                      | Free-form / pure functions                                      | Pure and deterministic                                                                              | Proposed       |
| RULE-05 | Rule dependencies           | Rule graph / shared facts                                       | Shared facts only in v1                                                                             | Proposed       |
| RULE-06 | Arguments                   | `VAR_` tuples / typed schema                                    | Typed schema + `template`, `word_set`; shared coercion                                              | Revised (v0.2) |
| RULE-07 | Where `--set` & co. write   | Rule `.ini` / config layer                                      | Config layer                                                                                        | Proposed       |
| RULE-08 | Taxonomy                    | `tree.md` categories / official sections                        | The 8 official sections + `extensions` (+ reserved `implicit`)                                      | Revised (v0.2) |
| RULE-09 | Introducing new rules       | Enable immediately / `preview` first                            | `preview` first                                                                                     | Proposed       |
| RULE-10 | Name collisions             | Custom may override built-in / forbidden                        | Forbidden                                                                                           | Proposed       |
| RULE-11 | Examples                    | Docs only / executable tests                                    | Executable, per check, multi-file                                                                   | Revised (v0.2) |
| RULE-12 | Granularity                 | One check per rule / several                                    | Several `[check:*]` per rule, each with its own ID, severity override and examples                  | New            |
| RULE-13 | Non-decidable rules         | Skip / emit review items                                        | `detection` level; heuristic and manual produce `review` items that do not fail by default          | New            |
| RULE-14 | Code inside INI             | Raw continuation lines / `\|` prefix + escapes / external files | `\|` prefix + escapes inline, `fixture =` for byte-exact files                                      | New            |
| RULE-15 | Linking checks to arguments | Duplicate values / `@argument` references                       | `@argument` references, type-checked at load                                                        | New            |
| RULE-16 | Coding-style versions       | Track latest only / pin per rule                                | `[epitech] version` per rule + one preset per document version                                      | New            |
| RULE-17 | Report granularity          | Every occurrence / configurable                                 | `report = each \| once_per_line \| once_per_node \| once_per_file`                                  | New            |
| RULE-18 | Severity of non-decidable checks | Rule severity / info | Heuristic and manual checks report at `info`, whatever the rule severity | Decided (2026-12-01) |
| RULE-19 | Reading of the document | Banana-compatible / letter of the text | Letter of the v8 text; documented consequences: `for (;;)` reported by C-L3, `while (i--)` by C-L1, prototypes and macros in `.c` files by C-H1, declarations in nested blocks by C-L5, include-guard content indented by C-G3 | Decided (2026-12-01) |

## 15. Risks

| Risk                                                                     | Mitigation                                                                                                                                        |
|--------------------------------------------------------------------------|---------------------------------------------------------------------------------------------------------------------------------------------------|
| Primitives become rule-specific (one primitive per rule)                 | Shared target/`where`/pattern model; review every new primitive against two or more existing rules; current catalogue: 26 primitives for 42 rules |
| Unary/binary and pointer-context classification wrong on unparsable code | Syntax-first, token fallback flagged `review`; hostile corpus (plan 04 section 12)                                                                |
| Heuristic checks annoy users (C-A1, C-A4, C-G9, English dictionary)      | `detection = heuristic` never fails by default; `--strict-heuristics` opt-in                                                                      |
| Divergence from Banana on fully-checked rules                            | Differential test suite; known deviations documented per rule                                                                                     |
| Ambiguities in the official text (section 17)                            | Arguments with documented defaults instead of hard-coded guesses; confirm with Epitech's pedagogical team                                         |
| INI too weak for nested data                                             | Flat dotted keys (`classes.typedef`, `pattern.ancestor`), `\|` code blocks; revisit only if a rule cannot be expressed                            |
| User regexes cause denial of service                                     | Time budget, length cap, validation (section 7.4)                                                                                                 |
| Document version churn                                                   | RULE-16 version pinning and per-version presets                                                                                                   |

## 16. Planning tasks and exit criteria

- [ ] Freeze schema 2 (section 5) and publish it as `configs/schema/rule.schema` (machine-readable, used by `rule --validate`).
- [ ] Specify each primitive's parameter schema and triggers (section 6.3) with plan 09.
- [ ] Write the 41 + 1 rule files following the matrix; the 7 in section 8 are the pilot set (file, metric, nesting, multi-check, naming, project, manual).
- [ ] Hand the fact list (section 9) to plan 04 and update its interfaces (`TokenView`, `SyntaxView`, `ProjectView`).
- [ ] Add the `review` flag to `Diagnostic` (plan 06) and the "To review" section to outputs (plan 08).
- [ ] Add `--strict-heuristics` to `check` (plan 02).
- [ ] Build the shipped word lists (`english_words.txt`, `verbs.txt`) with licences checked.
- [ ] Set up differential testing against Banana for the 26 fully-checked rules (plan 11).

**Exit criteria:**

- Schema frozen.
- 41/41 rules expressed with catalogue primitives only (no `python` entries).
- Every rule file passes `rule --validate` and its own examples.
- Plans 04, 06 and 08 updated with the facts and the review output they must provide.

## 17. Open questions

Ambiguities found while mapping the document. Each one is an argument with a provisional default until confirmed with Epitech or measured against Banana.

1. **C-F3 tab width:** a tab counts as one character but several columns; how many? **Decided: 4** (argument `tab_width`).
2. **C-G3 include guards:** must the content of an include guard be indented like any other conditional block? **Decided: yes**, the text has no exception.
3. **C-L2 details:** indentation of `case` labels inside `switch`, and the exact rule for continuation lines (the document shows *two* extra levels after an open call parenthesis). Provisional: `case` one level deeper than `switch`, continuations at least one extra level.
4. **Makefiles:** besides C-G1 and C-F3, which file-hygiene rules (C-G6, C-G7, C-G8, C-A3) apply to Makefiles? **Decided: none.**
5. **Language extensions:** severity and exact list. Provisional: `info`, the list in section 4.
6. **C-H1 in source files:** are `static` prototypes (forward declarations) allowed in `.c` files? Are `const` definitions with initialisers allowed in headers? **Decided by the letter:** no prototype in `.c` files; variable/constant declarations allowed in headers.
7. **C-L5 nested blocks:** are declarations at the start of a nested block (e.g. inside an `if`) violations? **Decided: yes** ("at the beginning of the function").
8. **C-O3 and headers:** do `static inline` functions in headers count toward the 10/5 limits? **Decided: yes**, the limits are "per file".
9. **C-O4 scope:** which files and folders? The text says all of them, which would include `Makefile` and `README.md`. Provisional: `.c`/`.h` files and the folders that contain them, with exemptions.
10. **C-C1 `switch`:** does a `switch` count as a branching level? Provisional: yes.
11. **C-G8 vs C-A3:** "at most 1 trailing empty line" together with "must end with a line break". Provisional: after the last non-empty line's `\n`, at most one more `\n`.
12. **Plugins:** are `plugin` rules wanted at all in v1, given the CI security trade-off?
