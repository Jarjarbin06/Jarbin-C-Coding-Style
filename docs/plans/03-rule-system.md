# 03 — Rule System

|                     |                                                                               |
|---------------------|-------------------------------------------------------------------------------|
| **Status**          | Draft v0.2 — proposal for review                                              |
| **Date**            | 2026-12-01                                                                    |
| **Depends on**      | 01 Core architecture, 02 CLI (selectors), 04 C analysis (facts and layers)    |
| **Feeds**           | 04 (required facts, section 9), 05, 06 (review diagnostics), 07, 09, 11       |
| **Decision prefix** | `RULE-`                                                                       |
| **Iterates with**   | 05 Configuration (rule arguments live in config)                              |
| **Reference**       | Epitech C Coding Style **v8** (`resources/epitech_c_coding_style.pdf`)        |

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

Legend. **Sev:** F fatal, Ma major, Mi minor, I info. **Banana:** ✓ full, ◐ partial, ✗ manual. **Det:** A automatic, H heuristic, M manual (one letter per check). **Layer** (plan 04): R repository, T text, K tokens, S syntax, P project.

| Code  | Rule ID (`category/name`)                              | Sev | Banana | Layer | Checks (`id`: primitive, key parameters)                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                       | Det       |
|-------|--------------------------------------------------------|-----|--------|-------|----------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------|-----------|
| C-O1  | `files_organization/contents_of_the_repository`        | Ma  | ✓     | R     | `compiled`: `path_pattern` forbid `*.o *.a *.so *.so.* *.gch *.dll *.dylib *.out a.out` + `content_sniff = elf, mach_o, pe`; `temporary`: `path_pattern` forbid `*~ #*# .#* *.swp *.swo vgcore.* *.gcno *.gcda`; `unnecessary`: `manual_review` per unknown non-source file. Source of files: `@file_source` (`git_tracked` default, `filesystem`)                                                                                                                                                                                                                                                                                                             | A A M     |
| C-O2  | `files_organization/file_extension`                    | Ma  | ✗     | R     | `c_like_extension`: `path_pattern` forbid `@forbidden_extensions` (`.cpp .cc .cxx .hpp .hh .inc .tpp .i`); `c_content`: `content_sniff = c_source` on files with other extensions                                                                                                                                                                                                                                                                                                                                                                                                                                                                              | A H       |
| C-O3  | `files_organization/file_coherence`                    | Ma  | ◐      | S     | `functions_per_file`: `node_metric` target `file`, count `function_definition`, max `@max_functions` (10); `exported_per_file`: same with `where.storage = not static`, max `@max_non_static` (5); `coherence`: `manual_review` per file                                                                                                                                                                                                                                                                                                                                                                                                                       | A A M     |
| C-O4  | `files_organization/naming_files_and_folders`          | Mi  | ◐      | R     | `case`: `naming` target `path_component` (files kind `c,h` and their directories), case `snake`, extension excluded, `@exempt_names` (`Makefile`, dot-directories); `english`: `naming` dictionary check; `vague`: `naming` denylist `@vague_names` (`string algo utils misc`); `meaning`: `manual_review`                                                                                                                                                                                                                                                                                                                                                     | A H H M   |
| C-G1  | `global_scope/file_header`                             | Mi  | ✓     | T     | `c_header`: `text_template` at `file_start`, kinds `c,h`, template `@c_header_template` (placeholders `{year}` = 4 digits, `{project}` = non-empty, `{description}` = 1+ non-empty lines); `make_header`: same for kind `make` with `@make_header_template`; `description_quality`: `manual_review`                                                                                                                                                                                                                                                                                                                                                            | A A M     |
| C-G2  | `global_scope/separation_of_functions`                 | Mi  | ✓     | S     | `between_functions`: `blank_lines` region `between:function_definition`, exact `1` (a comment block directly above a definition belongs to that definition)                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                    | A         |
| C-G3  | `global_scope/indentation_of_preprocessor`             | Mi  | ✓     | K     | `directive_indent`: `indentation` mode `preprocessor` (level = depth of `#if*` nesting; `#else/#elif` at the opening level; independent of C nesting), unit `@indent_unit` (4), tabs forbidden, `@ignore_include_guard` (true)                                                                                                                                                                                                                                                                                                                                                                                                                                 | A         |
| C-G4  | `global_scope/global_variables`                        | Ma  | ✓     | S     | `mutable_global`: `global_mutability` targets file-scope variable definitions **and** `static` locals; a variable is constant only if its own top-level declarator is `const` (`char *const p` constant, `const char *p` not)                                                                                                                                                                                                                                                                                                                                                                                                                                  | A         |
| C-G5  | `global_scope/include`                                 | Ma  | ✓     | K     | `header_only`: `directive` kind `include`, operand must match `@include_pattern` (`\.h$`, both `<...>` and `"..."`)                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                            | A         |
| C-G6  | `global_scope/line_endings`                            | Mi  | ✓     | T     | `carriage_return`: `text_regex` on raw bytes, forbid `\r` anywhere; `backslash_end`: `text_regex` per line, forbid `\\$` (also inside macros and strings)                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                      | A A       |
| C-G7  | `global_scope/trailing_spaces`                         | Mi  | ✓     | T     | `trailing`: `text_regex` per line, forbid `[ \t]+$`; fix `safe`: `strip_trailing_whitespace`                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                   | A         |
| C-G8  | `global_scope/leading_trailing_lines`                  | Mi  | ✓     | T     | `leading`: `blank_lines` region `file_start` max `0`; `trailing`: `blank_lines` region `file_end` max `1` (after the last non-blank line); fixes `safe`                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                        | A A       |
| C-G9  | `global_scope/constant_values`                         | Mi  | ✗     | S     | `magic_literal`: `literal_usage` numeric (+ optional string) literals outside `const` file-scope initialisers, `#define` bodies and enum values; allowlist `@allowed_values` (`0 1 -1 2`); exempt contexts `@exempt_contexts` (`array_size_in_declaration`); `triviality`: `manual_review`                                                                                                                                                                                                                                                                                                                                                                     | H M       |
| C-G10 | `global_scope/inline_assembly`                         | F   | ✓     | K     | `asm`: `token_forbid` identifiers/keywords `asm __asm__ __asm` (statement and declaration forms)                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                               | A         |
| C-F1  | `functions/coherence_of_functions`                     | Mi  | ✗     | S     | `single_responsibility`: `manual_review` per function definition (optional hint: calls spanning `@abstraction_levels` heuristics off by default)                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                               | M         |
| C-F2  | `functions/naming_functions`                           | Mi  | ◐      | S     | `case`: `naming` target `function_name`, case `snake`; `verb`: `naming` `require_verb` with `@verb_list` (word list, any word of the name), `@exempt_names` (`main`); `english`: dictionary; `meaning`: `manual_review`                                                                                                                                                                                                                                                                                                                                                                                                                                        | A H H M   |
| C-F3  | `functions/number_of_columns`                          | Ma  | ✓     | T     | `columns`: `line_metric` measure `visual_columns` (tab expands to next multiple of `@tab_width`), max `@max_columns` (80), kinds `c,h,make`, newline excluded                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                  | A         |
| C-F4  | `functions/number_of_lines`                            | Ma  | ✓     | S     | `body_lines`: `node_metric` target `function_definition`, measure `body_lines` (lines strictly between the opening and closing brace lines), max `@max_lines` (20), report `once_per_node`                                                                                                                                                                                                                                                                                                                                                                                                                                                                     | A         |
| C-F5  | `functions/number_of_parameters`                       | Ma  | ✓     | S     | `parameters`: `node_metric` target `function_declarator` (definitions and prototypes), measure `named_parameters`, max `@max_parameters` (4); `variadic_bypass`: `manual_review` on variadic functions                                                                                                                                                                                                                                                                                                                                                                                                                                                         | A M       |
| C-F6  | `functions/functions_without_parameters`               | Ma  | ✓     | S     | `empty_list`: `node_forbid` `function_declarator` with empty parameter list, contexts definition, prototype **and** function-pointer declarator (not calls); fix `safe`: `insert_void`                                                                                                                                                                                                                                                                                                                                                                                                                                                                         | A         |
| C-F7  | `functions/structures_as_parameters`                   | Ma  | ✓     | S+P   | `by_copy`: `node_forbid` parameter whose resolved type is `struct`/`union` with pointer depth 0; typedefs resolved through the project typedef map (unknown typedefs ignored)                                                                                                                                                                                                                                                                                                                                                                                                                                                                                  | A         |
| C-F8  | `functions/comments_inside_a_function`                 | Mi  | ✓     | K     | `comment_in_body`: `token_forbid` kind `comment`, `where.context = function_body`                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                              | A         |
| C-L1  | `layout_inside_a_function_scope/code_line_content`     | Ma  | ◐      | S     | `statements_per_line`: `line_statement_count` max `1` (`for` header = 3 slots, one statement each); `chained_assignment`: `node_forbid` assignment whose value is an assignment; `assignment_in_condition`: `node_forbid` assignment inside condition of `if/while/do/switch` and `for` condition; `condition_and_statement`: `node_forbid` control statement whose body starts on the header line; `for_comma`: `node_forbid` comma operator in `for` init/update; `side_effect_in_expression`: `node_forbid` `++/--` not at statement top level (except `for` update); `logic_as_statement`: `node_forbid` expression statement whose top operator is `&&`/` |           |`; `bypass`: `manual_review` off by default | A A A A A A A M |
| C-L2  | `layout_inside_a_function_scope/indentation`           | Mi  | ◐      | K+S   | `tabs`: `text_regex` forbid tab in leading whitespace; `unit`: `indentation` mode `multiple_of` `@indent_unit` (4); `level`: `indentation` mode `block` (expected = 4 × scope depth; continuation lines of call argument lists = +1 level or more, `@continuation` = `at_least`); block-comment bodies, string continuations and preprocessor lines exempt                                                                                                                                                                                                                                                                                                     | A A H     |
| C-L3  | `layout_inside_a_function_scope/spaces`                | Mi  | ✓     | K+S   | `spacing` table (section 6.4): single space as separator; no tab as separator; space after `,`; space after keyword with argument (`if while for switch return case`), `else` surrounded; no space between function name and `(`; no space after unary operator (`sizeof` is unary); no space before `;` and `,`; `for` `;` followed by space unless followed by `;`; binary and ternary operators surrounded (member access `.` `->` excluded)                                                                                                                                                                                                                | A         |
| C-L4  | `layout_inside_a_function_scope/curly_brackets`        | Mi  | ✓     | S     | `brace_placement`: opening brace end of line for control/struct/union/enum/initialiser, own line for function definitions; closing brace alone except followed by `else`, `while` (do-while), `;` or a declarator list of `struct/union/enum/typedef`; `@allow_braceless_single_statement` (true); applies outside functions and in headers                                                                                                                                                                                                                                                                                                                    | A         |
| C-L5  | `layout_inside_a_function_scope/variable_declarations` | Ma  | ✓     | S     | `position`: `declaration_placement` declarations only before the first statement of the function body (`@allow_nested_block_start` false), `for` init declaration allowed; `one_per_statement`: `node_forbid` declaration with more than one declarator                                                                                                                                                                                                                                                                                                                                                                                                        | A A       |
| C-L6  | `layout_inside_a_function_scope/blank_lines`           | Mi  | ✓     | S     | `after_declarations`: `blank_lines` region `after:declaration_block` exact `1` (only when declarations exist); `elsewhere`: `blank_lines` region `function_body` max `0` outside that slot                                                                                                                                                                                                                                                                                                                                                                                                                                                                     | A A       |
| C-V1  | `variables_and_types/naming_identifiers`               | Mi  | ◐      | S     | `naming` classes: `variable parameter function field struct_tag union_tag enum_tag label` → `snake`; `typedef` → `snake` + suffix `_t`; `macro`, `global_constant`, `enum_constant` → `upper_snake`; macro parameters → `snake` or `upper_snake`; `english`: dictionary (H); `abbreviation`: `manual_review`                                                                                                                                                                                                                                                                                                                                                   | A A A H M |
| C-V2  | `variables_and_types/structures`                       | Ma  | ✗     | S     | `coherence`: `manual_review` per struct definition; `size`: `node_metric` fields per struct, max `@max_fields` (disabled by default, H)                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                        | M H       |
| C-V3  | `variables_and_types/pointers`                         | Mi  | ✓     | S     | `spacing` table restricted to `*` in pointer context (declarator, dereference, cast, function-pointer declarator): attached to the right operand; preceded by a space unless after `(` or `*`; cast form `(type *)`; multiplication left to C-L3                                                                                                                                                                                                                                                                                                                                                                                                               | A         |
| C-C1  | `control_structures/conditional_branching`             | Ma  | ✓     | S     | `depth`: `nesting_depth` counted `if for while do switch`, `unfold_else_if = true` (an `else if` is an `if` inside the `else`), max `@max_depth` (2: depth 3 is a violation), report on the first node over the limit                                                                                                                                                                                                                                                                                                                                                                                                                                          | A         |
| C-C2  | `control_structures/ternary_operators`                 | Ma  | ◐      | S     | `nested`: `nesting_depth` counted `conditional_expression` in any operand, max `1`; `unused_value`: `node_forbid` conditional expression whose value is discarded (expression statement, or comma operand); `readability`: `manual_review`                                                                                                                                                                                                                                                                                                                                                                                                                     | A A M     |
| C-C3  | `control_structures/goto`                              | Ma  | ✓     | K     | `goto`: `token_forbid` keyword `goto`                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                          | A         |
| C-H1  | `header_files/content`                                 | Ma  | ◐      | S     | `header_items`: `top_level_items` in kind `h`, allowed `@header_allowed` (`prototype typedef struct union enum global_declaration macro static_inline_function include directive`); `source_items`: in kind `c`, forbidden `@source_forbidden` (`prototype typedef struct_definition union_definition enum_definition macro static_inline_function`), `@allow_static_prototypes_in_source`; `conditional_in_source`: `directive` kinds `if ifdef ifndef elif` in kind `c` (severity override `info`); `needed_include`: `manual_review`                                                                                                                        | A A A M   |
| C-H2  | `header_files/include_guard`                           | Ma  | ✓     | K     | `guard`: `include_guard` in kind `h`: first directive `#ifndef X`, next `#define X`, matching `#endif` is the last directive, nothing but comments/blank lines outside; `#pragma once` does not count                                                                                                                                                                                                                                                                                                                                                                                                                                                          | A         |
| C-H3  | `header_files/macros`                                  | Ma  | ✓     | K     | `single_line`: `directive` kind `define` with line continuation forbidden; `single_statement`: `directive` kind `define`, body must not contain `;` or a braced block (`@forbid_tokens`); `shortening`: `manual_review`                                                                                                                                                                                                                                                                                                                                                                                                                                        | A A M     |
| C-A1  | `advanced/constant_pointers`                           | I   | ✗     | S+P   | `const_candidate`: `const_correctness` pointer parameters (and locals) whose pointee is never written, never passed to a non-`const` pointer parameter of a known prototype, never returned as non-`const`                                                                                                                                                                                                                                                                                                                                                                                                                                                     | H         |
| C-A2  | `advanced/typing`                                      | I   | ✗     | S     | `accuracy`: `type_accuracy` hints (`int` used only as non-negative counter/size, `int` assigned from `size_t`-returning calls such as `strlen`/`sizeof`); `review`: `manual_review`                                                                                                                                                                                                                                                                                                                                                                                                                                                                            | H M       |
| C-A3  | `advanced/line_break_at_end_of_file`                   | I   | ✓     | T     | `final_newline`: `text_regex` on raw bytes, non-empty file must end with `\n`; fix `safe`: `ensure_final_newline`                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                              | A         |
| C-A4  | `advanced/static`                                      | I   | ✗     | P     | `should_be_static`: `symbol_linkage` non-`static` functions and file-scope variables defined in a `.c` and referenced by no other translation unit; `@exempt_names` (`main`)                                                                                                                                                                                                                                                                                                                                                                                                                                                                                   | H         |
| —     | `extensions/language_extensions`                       | I*  | —      | K+S   | `extension`: `token_forbid` / `node_forbid` from `@forbidden_constructs` (`__attribute__`, `#pragma once`, `\e` escape, `typeof`/`__typeof__`, statement expressions `({ })`, case ranges `...`, `__extension__`, zero-length arrays)                                                                                                                                                                                                                                                                                                                                                                                                                          | A         |
| —     | *Multiline statements*                                 | —   | —      | —     | No separate rule: backslash continuation is covered by C-G6 `backslash_end`, indentation of continuation lines by C-L2 `level`                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                 | —         |
| —     | *Implicit rules*                                       | I   | ✗     | —     | Not enumerable. Category `implicit` is reserved for custom `manual_review` rules teams want to add                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                             | M         |

\* The document gives the *Language extensions* section no severity. Unwritten rules default to `info`, but Banana may misbehave on extensions, so `info` is a starting value (open question 5).

**Totals:** 41 numbered rules. Banana checks 26 fully, 8 partially and 7 not at all. In JCCS, 22 are fully automatic, 13 combine automatic checks with heuristic or manual ones, and 6 are heuristic or manual only (C-G9, C-F1, C-V2, C-A1, C-A2, C-A4). Every numbered rule maps to at least one check, so every rule *runs*.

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
# Fix primitive (plan 07), e.g. strip_trailing_whitespace.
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

| Key                 | Values                                                                                                                                                                                                                      |
|---------------------|-----------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------|
| `target`            | `repository_file`, `path_component`, `file`, `line`, `token`, `directive`, `function_definition`, `function_declarator`, `parameter`, `declaration`, `statement`, `expression`, `struct_definition`, `identifier`, `symbol` |
| `where.file_kind`   | `c`, `h`, `make`, `other`                                                                                                                                                                                                   |
| `where.context`     | `file_scope`, `function_body`, `function_header`, `control_header`, `for_header`, `condition`, `preprocessor`, `macro_body`, `comment`, `string`, `block_comment_body`                                                      |
| `where.not_context` | same values (default for token/text checks: `comment, string`)                                                                                                                                                              |
| `where.node`        | node kinds from plan 04 L3/L4 (e.g. `if_statement`, `conditional_expression`)                                                                                                                                               |
| `where.name`        | regex on the target's name                                                                                                                                                                                                  |
| `where.storage`     | `static`, `extern`, `none`, `not static`                                                                                                                                                                                    |

### 6.3 Catalogue

| Primitive               | Layer | Purpose                                                  | Main parameters                                                                                                        | Used by                                                                                  |
|-------------------------|-------|----------------------------------------------------------|------------------------------------------------------------------------------------------------------------------------|------------------------------------------------------------------------------------------|
| `path_pattern`          | R     | Forbid/require paths by glob or regex                    | `mode` (forbid/require), `patterns`, `match_on` (name/path), `source` (git_tracked/filesystem)                         | C-O1, C-O2                                                                               |
| `content_sniff`         | R     | Classify file content                                    | `formats` (`elf`, `mach_o`, `pe`, `binary`, `c_source`), `mode`                                                        | C-O1, C-O2                                                                               |
| `text_regex`            | T     | Regex on raw bytes, decoded text, or per line            | `on` (bytes/text/line), `pattern`, `mode`, `anchor` (any/file_start/file_end)                                          | C-G6, C-G7, C-A3, C-L2                                                                   |
| `text_template`         | T     | Block of lines matching a template with placeholders     | `template`, `at` (file_start), `placeholders.<name>` regex                                                             | C-G1                                                                                     |
| `line_metric`           | T     | Measure each line                                        | `measure` (visual_columns/characters/bytes), `tab_width`, `max`                                                        | C-F3                                                                                     |
| `blank_lines`           | T+S   | Count blank lines in a region                            | `region` (`file_start`, `file_end`, `between:<node>`, `after:declaration_block`, `function_body`), `min`/`max`/`exact` | C-G2, C-G8, C-L6                                                                         |
| `token_forbid`          | K     | Forbid tokens by kind/value in contexts                  | `kinds`, `values`                                                                                                      | C-G10, C-C3, C-F8, extensions                                                            |
| `spacing`               | K+S   | Whitespace before/after token classes (section 6.4)      | `table`, `token_class`, `context`                                                                                      | C-L3, C-V3                                                                               |
| `indentation`           | K+S   | Leading whitespace                                       | `mode` (multiple_of/block/preprocessor), `unit`, `tabs`, `continuation`, `exempt`                                      | C-L2, C-G3                                                                               |
| `directive`             | K     | Constraints on preprocessor directives                   | `kinds`, `operand_pattern`, `forbid_continuation`, `forbid_tokens`                                                     | C-G5, C-H1, C-H3                                                                         |
| `include_guard`         | K     | Header guard structure                                   | `guard_pattern` (optional naming regex)                                                                                | C-H2                                                                                     |
| `node_forbid`           | S     | Forbid nodes that match a structural pattern             | `node`, `pattern` (section 6.5)                                                                                        | C-F6, C-F7, C-L1, C-L5, C-C2                                                             |
| `node_metric`           | S     | Measure a node and compare it to a limit                 | `measure` (body_lines, named_parameters, count:<node>, fields), `max`/`min`                                            | C-O3, C-F4, C-F5, C-V2                                                                   |
| `nesting_depth`         | S     | Depth of nested node kinds                               | `counted`, `unfold_else_if`, `max`                                                                                     | C-C1, C-C2                                                                               |
| `line_statement_count`  | S     | Statements per physical line                             | `max`, `for_header_slots`                                                                                              | C-L1                                                                                     |
| `brace_placement`       | S     | Position of `{` / `}` per construct                      | `open.<construct>`, `close.<construct>`, `allow_braceless_single_statement`                                            | C-L4                                                                                     |
| `declaration_placement` | S     | Declarations at function start                           | `allow_nested_block_start`, `allow_for_init`                                                                           | C-L5                                                                                     |
| `top_level_items`       | S     | Kinds of top-level items allowed/forbidden per file kind | `allowed`, `forbidden`, `allow_static_prototypes`                                                                      | C-H1                                                                                     |
| `naming`                | R+S   | Names of identifiers and paths                           | `classes.<class>` = case/regex/prefix/suffix, `dictionary`, `require_verb`, `verbs`, `denylist`, `exempt`              | C-O4, C-F2, C-V1                                                                         |
| `global_mutability`     | S     | Non-constant globals and static locals                   | `include_static_locals`, `const_semantics` (top_level_declarator)                                                      | C-G4                                                                                     |
| `literal_usage`         | S     | Magic literals                                           | `literal_kinds`, `allowed_values`, `exempt_contexts`                                                                   | C-G9                                                                                     |
| `const_correctness`     | S+P   | Pointers whose pointee is never modified                 | `targets` (parameters/locals), `unknown_calls` (assume_modifies/assume_reads)                                          | C-A1                                                                                     |
| `type_accuracy`         | S     | Hints that a more precise type fits                      | `hints` (enabled heuristic names)                                                                                      | C-A2                                                                                     |
| `symbol_linkage`        | P     | External symbols unused outside their translation unit   | `symbol_kinds`, `exempt`                                                                                               | C-A4                                                                                     |
| `manual_review`         | any   | Emit a review item per target                            | `target`, `question` (text shown to the reviewer)                                                                      | C-O1, C-O3, C-O4, C-G1, C-G9, C-F1, C-F2, C-F5, C-L1, C-V1, C-V2, C-C2, C-H1, C-H3, C-A2 |
| `python`                | any   | Built-in custom code                                     | `entry`                                                                                                                | none planned                                                                             |
| `plugin`                | any   | User Python code (section 7.3)                           | `entry`                                                                                                                | custom only                                                                              |

### 6.4 Spacing table (C-L3, C-V3)

`spacing` takes rows `space.<token_class>.before` and `space.<token_class>.after` with values `none`, `one`, `any`, `one_or_newline`. Token classes come from plan 04 tokens plus syntax context:

| Token class             | Before                            | After                                 | Notes                                                   |
|-------------------------|-----------------------------------|---------------------------------------|---------------------------------------------------------|
| `comma`                 | `none`                            | `one_or_newline`                      |                                                         |
| `semicolon`             | `none`                            | `any`                                 |                                                         |
| `for_semicolon`         | `none`                            | `one`, or `none` when followed by `;` | Inside a `for` header                                   |
| `keyword_with_argument` | `any`                             | `one`                                 | `if while for switch return case`; `return;` exempt     |
| `else`                  | `one`                             | `one_or_newline`                      |                                                         |
| `call_paren`            | `none`                            | `any`                                 | `(` after a function name in calls and declarators      |
| `unary_operator`        | `any`                             | `none`                                | `! ~ - + & * ++ -- sizeof` in unary position            |
| `binary_operator`       | `one`                             | `one_or_newline`                      | Arithmetic, comparison, logical, bitwise, assignment    |
| `ternary_operator`      | `one`                             | `one_or_newline`                      | `?` and `:`                                             |
| `member_access`         | `none`                            | `none`                                | `.` `->` (not binary operators for this rule)           |
| `pointer_star`          | `one`, or `none` after `(` or `*` | `none`                                | C-V3: declarators, dereference, function pointers       |
| `cast_star`             | `one`                             | `none`                                | C-V3: `(int *)ptr`                                      |
| `separator`             | —                                 | exactly one space; never a tab        | Between any two tokens outside indentation and comments |

Telling unary from binary operators, and a pointer `*` from multiplication, needs syntax (plan 04 L3). On syntax-error regions the check falls back to token heuristics, and its findings there are flagged `review`.

### 6.5 Structural patterns (`node_forbid`)

A small declarative pattern over syntax nodes, using flat keys:

```ini
node = assignment_expression
pattern.ancestor = condition
pattern.ancestor_of = if_statement, while_statement, do_statement, switch_statement
pattern.not_ancestor = for_update
```

Supported predicates: `ancestor`, `ancestor_of`, `not_ancestor`, `parent`, `child`, `has_child`, `same_line_as`, `value_used` (true/false), `resolved_type` (struct/union/...), `pointer_depth`, `parameter_count`, `declarator_count`. If tree-sitter is adopted (plan 04, SRC-01), `pattern.query =` may also hold a tree-sitter query; the flat predicates stay the portable form.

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

These files are complete, valid schema-2 files; together they cover the hardest shapes of section 4. The remaining 34 rules follow the matrix row by row (section 16 task).

### 8.1 C-G8 — file-level, two checks, safe fixes

```ini
[rule]
schema = 2
id = global_scope/leading_trailing_lines
title = Leading/trailing lines
summary = A file starts with no empty line and ends with at most one empty line.
applies_to = c, h
severity = minor
detection = automatic
status = stable
suppressible = true

[epitech]
ref = C-G8
version = 8
banana = full

[argument:max_trailing]
type = int
default = 1
min = 0
description = Maximum number of empty lines allowed at the end of the file.

[check:leading]
kind = blank_lines
region = file_start
max = 0
message = {code}: the file starts with {value} empty line(s).
fix = safe
fix.kind = remove_leading_blank_lines

[check:trailing]
kind = blank_lines
region = file_end
max = @max_trailing
report = once_per_file
message = {code}: {value} empty lines at the end of the file (max {limit}).
fix = safe
fix.kind = trim_trailing_blank_lines

[example:good_1]
kind = good

[example:good_1:file:ok.c]
code =
    |int main(void)
    |{
    |    return 0;
    |}

[example:bad_1]
kind = bad
expect =
    1:1:leading
    7:1:trailing

[example:bad_1:file:bad.c]
code =
    |
    |int main(void)
    |{
    |    return 0;
    |}
    |
    |
```

### 8.2 C-F4 — metric with a tunable argument

```ini
[rule]
schema = 2
id = functions/number_of_lines
title = Number of lines
summary = The body of a function must stay short and never exceed a fixed number of lines.
applies_to = c, h
severity = major
status = stable

[epitech]
ref = C-F4
version = 8
banana = full

[argument:max_lines]
type = int
default = 20
min = 1
description = Maximum number of lines between the opening and closing braces.

[check:body_lines]
kind = node_metric
target = function_definition
measure = body_lines
max = @max_lines
report = once_per_node
message = {code}: function '{name}' has {value} lines (max {limit}).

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

### 8.3 C-C1 — nesting with `else if` unfolding

```ini
[rule]
schema = 2
id = control_structures/conditional_branching
title = Conditional branching
summary = Nested branches must not reach a depth of three; an else-if counts as an if nested in an else.
applies_to = c, h
severity = major
status = stable

[epitech]
ref = C-C1
version = 8
banana = full

[argument:max_depth]
type = int
default = 2
min = 1
description = Deepest allowed nesting level of counted control structures.

[check:depth]
kind = nesting_depth
target = function_definition
counted = if_statement, for_statement, while_statement, do_statement, switch_statement
unfold_else_if = true
max = @max_depth
report = once_per_node
message = {code}: branching depth {value} (max {limit}).

[example:bad_1]
kind = bad
expect = 7:12:depth

[example:bad_1:file:depth.c]
code =
    |void pick(int a)
    |{
    |    if (a == 1) {
    |        do_one();
    |    } else if (a == 2) {
    |        do_two();
    |    } else if (a == 3) {
    |        do_three();
    |    }
    |}
```

### 8.4 C-L1 — several checks under one rule

```ini
[rule]
schema = 2
id = layout_inside_a_function_scope/code_line_content
title = Code line content
summary = One statement per line; the for header may hold one statement in each of its three parts.
applies_to = c, h
severity = major
status = stable

[epitech]
ref = C-L1
version = 8
banana = partial
manual_part = Constructs that merge two statements in another way than the listed patterns.

[check:statements_per_line]
kind = line_statement_count
max = 1
for_header_slots = 3
message = {code}: {value} statements on one line.

[check:chained_assignment]
kind = node_forbid
node = assignment_expression
pattern.parent = assignment_expression
message = {code}: chained assignment.

[check:assignment_in_condition]
kind = node_forbid
node = assignment_expression
pattern.ancestor = condition
pattern.not_ancestor = for_update, for_init
message = {code}: assignment inside a control structure condition.

[check:condition_and_statement]
kind = node_forbid
node = control_statement
pattern.same_line_as = body_first_statement
message = {code}: condition and statement on the same line.

[check:for_comma]
kind = node_forbid
node = comma_expression
pattern.ancestor = for_init, for_update
message = {code}: several statements in one part of a for header.

[check:side_effect_in_expression]
kind = node_forbid
node = update_expression
pattern.value_used = true
pattern.not_ancestor = for_update
message = {code}: increment/decrement inside another expression.

[check:logic_as_statement]
kind = node_forbid
node = logical_expression
pattern.parent = expression_statement
message = {code}: logical operator used as a statement.

[example:bad_1]
kind = bad
expect =
    5:5:chained_assignment
    6:10:statements_per_line
    7:10:assignment_in_condition
    8:5:condition_and_statement
    9:9:side_effect_in_expression

[example:bad_1:file:lines.c]
code =
    |void fill(char *str, int *ptr)
    |{
    |    int a;
    |
    |    a = *ptr = 0;
    |    a++; a--;
    |    if ((ptr = get_ptr()) != NULL)
    |    if (a) return;
    |    str[a++] = 'A';
    |}
```

### 8.5 C-V1 — naming classes and a word list

```ini
[rule]
schema = 2
id = variables_and_types/naming_identifiers
title = Naming identifiers
summary = Identifiers use English snake_case; typedef names end with _t; macros, global constants and enum members use UPPER_SNAKE_CASE.
applies_to = c, h
severity = minor
status = stable

[epitech]
ref = C-V1
version = 8
banana = partial
manual_part = English wording and acceptable abbreviations.

[argument:dictionary]
type = word_set
default = file:../data/english_words.txt
description = Words accepted as English (snake_case parts are checked one by one).

[check:case]
kind = naming
target = identifier
classes.variable = snake
classes.parameter = snake
classes.function = snake
classes.field = snake
classes.struct_tag = snake
classes.union_tag = snake
classes.enum_tag = snake
classes.typedef = snake, suffix:_t
classes.macro = upper_snake
classes.macro_parameter = snake | upper_snake
classes.global_constant = upper_snake
classes.enum_constant = upper_snake
message = {code}: '{name}' should be {expected}.

[check:english]
kind = naming
target = identifier
detection = heuristic
dictionary = @dictionary
message = {code}: '{name}' contains words that are not recognised as English.

[check:abbreviation]
kind = manual_review
target = identifier
where.name = ^.{1,2}$
question = Is this short name a meaningful, well-known abbreviation?
```

### 8.6 C-A4 — project scope, heuristic

```ini
[rule]
schema = 2
id = advanced/static
title = static
summary = Functions and globals not used outside their translation unit should be static.
applies_to = c
severity = info
detection = heuristic
status = stable

[epitech]
ref = C-A4
version = 8
banana = none

[argument:exempt_names]
type = list
item_type = str
default = main
description = Symbols that never need to be static.

[check:should_be_static]
kind = symbol_linkage
symbol_kinds = function, variable
exempt = @exempt_names
message = {code}: '{name}' is not used outside {path}; mark it static.

[example:bad_1]
kind = bad
expect = src/tools.c:1:5:should_be_static

[example:bad_1:file:src/tools.c]
code =
    |int add_numbers(int a, int b)
    |{
    |    return a + b;
    |}

[example:bad_1:file:src/main.c]
code =
    |int main(void)
    |{
    |    return 0;
    |}
```

### 8.7 C-F1 — manual rule that still runs

```ini
[rule]
schema = 2
id = functions/coherence_of_functions
title = Coherence of functions
summary = A function does one thing at one level of abstraction.
applies_to = c, h
severity = minor
detection = manual
status = stable

[epitech]
ref = C-F1
version = 8
banana = none
manual_part = Entire rule.

[check:single_responsibility]
kind = manual_review
target = function_definition
question = Does '{name}' do a single thing, at a single level of abstraction?

[example:good_1]
kind = good
description = Manual checks produce review items, never diagnostics.
expect =
    1:1:single_responsibility

[example:good_1:file:one.c]
code =
    |int get_answer(void)
    |{
    |    return 42;
    |}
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

1. **C-F3 tab width:** a tab counts as one character but several columns; how many? Provisional `tab_width = 8`.
2. **C-G3 include guards:** must the content of an include guard be indented like any other conditional block? Provisional: no (`ignore_include_guard = true`), which matches common practice; the document's example only shows a non-guard `#ifndef`.
3. **C-L2 details:** indentation of `case` labels inside `switch`, and the exact rule for continuation lines (the document shows *two* extra levels after an open call parenthesis). Provisional: `case` one level deeper than `switch`, continuations at least one extra level.
4. **Makefiles:** besides C-G1 and C-F3, which file-hygiene rules (C-G6, C-G7, C-G8, C-A3) apply to Makefiles? Provisional: none; `applies_to` lets a preset add them.
5. **Language extensions:** severity and exact list. Provisional: `info`, the list in section 4.
6. **C-H1 in source files:** are `static` prototypes (forward declarations) allowed in `.c` files? Are `const` definitions with initialisers allowed in headers? Provisional: yes and yes (`allow_static_prototypes_in_source = true`).
7. **C-L5 nested blocks:** are declarations at the start of a nested block (e.g. inside an `if`) violations? Provisional: yes (`allow_nested_block_start = false`).
8. **C-O3 and headers:** do `static inline` functions in headers count toward the 10/5 limits? Provisional: limits apply to `.c` files only.
9. **C-O4 scope:** which files and folders? The text says all of them, which would include `Makefile` and `README.md`. Provisional: `.c`/`.h` files and the folders that contain them, with exemptions.
10. **C-C1 `switch`:** does a `switch` count as a branching level? Provisional: yes.
11. **C-G8 vs C-A3:** "at most 1 trailing empty line" together with "must end with a line break". Provisional: after the last non-empty line's `\n`, at most one more `\n`.
12. **Plugins:** are `plugin` rules wanted at all in v1, given the CI security trade-off?
