# Changelog

All notable changes to `jccs-cpp` are documented in this file. The format follows
[Keep a Changelog](https://keepachangelog.com/en/1.1.0/), and the addon uses [semantic versioning](https://semver.org/),
independently of JCCS.

## [Unreleased]

## [1.2.3] - 2026-12-23

### Fixed

- `CPPCORE-ES31` reports a macro once: an integer value under `integer_values` only (it was reported by
  `object_like_values` too), and no longer reports a macro that a conditional directive of its file tests
  (`#define FMT_SAFE_DURATION_CAST 1` then `#if FMT_SAFE_DURATION_CAST`). `cpp:macro_usage` takes `skip_integers`.
- `rename` is refused when another name of the file, a macro of the project or, for a project rename, a name another
  project file uses differs from the new name only by case and underscores: `fooBar` and `FooBar` no longer both
  become `foo_bar`.
- `CPPGOOGLE-D1` and `CPPGOOGLE-D2` skip directive comments (`// jccs: ignore[...]`, `// NOLINT(...)`): they are
  neither counted for the style of the file nor reported.
- The parser reads declarations prefixed by export macros: `FMT_EXPORT template <...> class`, `FMT_EXPORT namespace`,
  `FMT_EXPORT using`, a run of macros before a function (`FMT_NORETURN FMT_API void f();`) and, in a block, a macro
  before a declaration (`FMT_INDETERMINATE auto buf = ...;`). On fmt, the unparsed regions go from 418 in 28 files to
  353 in 26 files.

## [1.2.2] - 2026-12-21

### Changed

- The fixers reuse the analysis of the check for a file whose text did not change, instead of analysing it again:
  `--fix` is faster on C++ projects (with JCCS 3.7.0). No change of the fixes.

## [1.2.1] - 2026-12-17

### Changed

- Internal: every constant that several modules of the addon use is defined once, in `jccs_cpp/constants.py`,
  including the standard library type and template names, so `jccs_cpp/std_names.py` is gone; six constants that
  several modules defined with the same value are merged. No change of behaviour, rules or settings.

## [1.2.0] - 2026-12-15

### Changed

- The manifest needs `jccs_api` 1.2 (`api = (1, 2)`, JCCS 3.5.0) for its native suppression forms.
- The presets `cpp:core` and `cpp:google` are schema 3 and add `[suppressions]` with `policy = allow`, `native = all`
  and `unused = info`.

### Added

- Inline suppression in C++ files (JCCS 3.5.0, plan 25): the clang-tidy forms `// NOLINT(<checks>)`,
  `// NOLINTNEXTLINE(<checks>)` and `// NOLINTBEGIN(<checks>)` / `// NOLINTEND(<checks>)` are honoured as the native
  tool `clang-tidy` (`[suppressions] native`). A check counts only when it tests the statement of a rule of the addon
  (32 checks, such as `cppcoreguidelines-avoid-goto` for `CPPCORE-ES76` and `google-readability-casting` for
  `CPPGOOGLE-X3`); codes and aliases work in the list too. Other checks and globs (`google-*`) are skipped silently;
  bare forms are reported as `jccs/ignored-suppression`. A check list wrapped over several lines of a `/* */`
  comment is read whole. Every form ships example comments, run by `jccs addons --test`. The JCCS form `// jccs: ignore[<code>] -- <reason>` works in
  C++ files with no addon change.

## [1.1.0] - 2026-12-13

### Changed

- `cpp:move_const` moves `volatile` too, and every cv-qualifier of the run in one fix (`int const volatile x` becomes
  `const volatile int x`); `cpp:remove_void_parameter` accepts a parameter list across lines and, beside a comment,
  removes `void` only (`g(void /* x */)` becomes `g(/* x */)`); `cpp:use_preincrement` fixes both increments of a
  comma expression (`i++, j++`); each now proves its fix (the same tokens in another order, `void` removed only).
- `cpp:add_include_guard` finds the guard as `cpp:include_guard` does: a header that starts with a configuration default
  (`#ifndef SIZE` / `#define SIZE 64` / `#endif`) gets a guard instead of a renamed default, a `#if !defined(X)` guard
  is renamed, and an `expected` value of `#pragma once` replaces the guard by `#pragma once` or adds it; the fix changes
  directive lines only.
- `cpp:sort_includes` uses the groups of `cpp:include_order` (the test suffixes of the related header, an angled `.h`
  header as a C system header, unresolved quoted headers as other libraries), keeps a `//` comment line with the
  include below it, refuses a block with a comment of its own, and proves the same directives and comments.
- `cpp:namespace_comment` proves its fix (`same_code`).
- Requires JCCS 3.4 or later (`jarbin-c-coding-style>=3.4,<4`): its documentation templates fix heuristic review
  items, which JCCS fixes from 3.4.0, and its code fixers need the per-fix proof hook (`Fixer.proof`) and the named
  proofs of safe fixes that `same_program` receives.
- The fixers analyse a file as the check did: at the project's `[addon:cpp] standard` and with the type and template
  names of the project (they used C++20 and the file's own names), so lexing that depends on the standard (digit
  separators, `char8_t`, `co_*`) is the same for the check and the fix.
- The facts of a file hold its identifier spellings (`CppFacts.references`, left out of the dependency digest); the
  analysis version of the frontend is 2, so cached results of older versions are recomputed.

### Added

- Unsafe fixes of plan 28 M6, each proving its own fix by the exact code tokens it removes and inserts:
  `cpp:mark_fallthrough` (`CPPCORE-ES78`, `CPPGOOGLE-X14` `fallthrough`, from C++17: `[[fallthrough]];` at the end of
  the case), `cpp:virtual_destructor` (`CPPCORE-C35`: `virtual` on the public destructor of a class with virtual
  functions), `cpp:add_constinit` (`CPPGOOGLE-S8`, from C++20; left alone when the project spells one of the
  `constinit_macros`), `cpp:member_initializer_list` (`CPPCORE-C49`: a leading `member = expression;` of a constructor
  body from parameters and literals moves into the member initialiser list, in declaration order),
  `cpp:default_member_initializers` (`CPPCORE-C45`: the constants move to the member declarations and the constructor
  becomes `= default`), `cpp:unnamed_namespace` (`CPPCORE-SF22`: a run of `static` declarations of a source file goes
  into `namespace { ... }`), `cpp:range_for` (`CPPCORE-ES71`: `for (const auto& value : values)`, the element named
  after the container) and `cpp:move_include` (`CPPCORE-SF4`: a late include moves into the first include block).
- `cpp:sort_includes` sorts the includes on both sides of a conditional block as one sequence, as `cpp:include_order`
  checks them, when the block tests only macros the compiler predefines (`_WIN32`, `__linux__`, `__has_include`) and
  holds only includes; the block stays in place.
- `jccs_cpp.fixers.common.token_delta` (proof by the multiset of code tokens an edit removes and inserts);
  `include_edits` takes the includes to ignore and the line to write; `jccs_cpp.primitives.expressions` exports
  `switch_sections`, `ends_case`, `loop_container` and `modified_names`, and `jccs_cpp.primitives.classes`
  `is_literal_constant`.
- Safe fix "with proof" `cpp:digit_separators` for `CPPCORE-NL11`, from C++14: `100000000` becomes `100'000'000`,
  `0xFFFFFFFF` becomes `0xFFFF'FFFF` (groups of 3 decimal, 4 hexadecimal or binary digits; the fraction of a float
  without an exponent too); octal literals, user-defined suffixes and literals in a directive of a header are left
  alone.
- Unsafe fallbacks of safe checks, applied with `--fix --unsafe-fixes` when no whitespace edit exists:
  `cpp:reindent` writes a tab inside a comment as a space and inside a string or character literal (not raw) as `\t`
  (`CPPGOOGLE-L3`); `cpp:place_braces` moves an opening brace before the `//` comment that ends its header line
  (`CPPGOOGLE-L5`, `CPPCORE-NL17`).
- Unsafe fixes, each proving its own fix: `cpp:drop_enum_values` (`CPPCORE-ENUM8`), `cpp:order_initializers`
  (`CPPCORE-C47`), `cpp:default_member_initializer` (`CPPCORE-C48`), `cpp:struct_to_class` (`CPPCORE-C8`,
  `CPPGOOGLE-C2`), `cpp:vexing_parse` (`CPPCORE-ES23`), `cpp:value_initialize` (`CPPCORE-ES20`, `CPPGOOGLE-S9`),
  `cpp:leading_return_type` (`CPPGOOGLE-F3`), `cpp:make_smart_pointer` (`CPPCORE-R22`, `CPPCORE-R23`, with
  `<memory>` added in its include group), `cpp:make_inline` (`CPPCORE-SF2`), `cpp:add_default_case` (`CPPGOOGLE-X14`
  `default`; a switch on a known enumeration is left alone), `cpp:include_form` (`CPPCORE-SF12` `form`,
  `CPPGOOGLE-H5`), `cpp:include_own_header` (`CPPCORE-SF5`), `cpp:add_undef` (`CPPGOOGLE-X7` `undef`) and
  `cpp:wrap_comment` (`CPPGOOGLE-L1`, `//` comment lines only).
- `jccs_cpp.verifier`: `same_literal_values` also reads string and character literals as their decoded values
  (`string_value`), and `same_tree_except` compares two trees outside the nodes of some kinds.
  `jccs_cpp.fixers.tokens.include_edits` adds an include at the place `cpp:sort_includes` gives it, never twice;
  `jccs_cpp.fixers.common` resolves includes as the checks do (`project_paths`, `resolved_include`).
- Unsafe fix `cpp:rename` for the naming rules `CPPCORE-NL10`, `NL17B`, `NL9`, `ENUM5`, `NL5` (the type prefix is
  dropped) and `CPPGOOGLE-N2` to `N7`: the name is written in the first style of the check with its required prefix
  or suffix, at its declaration and every reference in the file. A local, a parameter or a template parameter is
  renamed in its scope; a namespace-scope name or a member in the whole file, in a source file only, when no other file
  of the project names the old or the new name; a macro from its `#define` when nothing names it before, nothing uses
  it after an `#undef` and no `#include` follows. Refused: a keyword, reserved, library or already used new name, a
  name used in a directive or declared again in a nested scope, a qualified use by a scope the file does not declare,
  overrides and members used in templates. The backticked mentions of the old name in the comments of its scope
  (`` `maxSize` ``) are renamed too, and a `comment_template` fix of the same declaration waits for the next pass, so
  the template names the new name. Each rename proves that the same tokens are bound to the renamed declaration.
- Unsafe fix `cpp:const_reference_parameter` for the review item `CPPCORE-F16` `by_value`: `std::string s` becomes
  `const std::string& s` in the definition and in every declaration of the function, in the other files of the
  project too (one multi-file fix). Refused: a body that may write to the parameter (assignment, increment, `>>`,
  `&s`, a write through `[]`, a mutating container member, `swap`, `getline`), a function that may be virtual, a
  template, an overload, a use of the function other than a call, `A::f` without its declaration, a file the index
  cannot list, and a parameter written with a macro, a directive, a comment or an attribute. The proof: only `const`
  and `&` are inserted in each file.
- `cpp:rename` renames a name of a header, or a name other files use, in every file of the project that names it, as
  one multi-file fix: types, functions, methods, data members, enumerators, namespaces, constants, and macros defined
  in a header. Refused when the index does not hold the identifiers of every file, when any file names the new name,
  a C file uses the name, a file names it without including its header, or a token of the spelling may name something
  else in one of the files; for a function or a method, an override or a method of a class with bases, a call inside a
  template, and `using namespace` of a namespace outside the project; for a macro, a use before its `#define` (a
  build flag default), another definition, an `#undef`, or a use before the include of its header. Each edited file
  proves the rename (`references_bound`). `jccs_cpp.scopes.spelling_references` lists the tokens of a spelling in a
  file.
- `jccs_cpp.scopes` (the tokens bound to a declaration: `binding_of`, `local_binding`, `file_binding`,
  `macro_binding`, `clashes`), `jccs_cpp.naming.conforming_name` (the name-case converter of `jccs_api.naming` driven
  by the parameters of a naming check) and the proof `jccs_cpp.verifier.renamed_only`.
- Safe fixes "with proof" (they change a token into one the verifier reads as the same, so `--fix` applies them):
  `cpp:punctuation_operator` for `CPPGOOGLE-L8` (`and` becomes `&&`, `not b` becomes `!b`; a word in `#if`, next to
  `#` or `##`, or in the argument of a macro that may stringify it is left alone) and `cpp:float_literal` for
  `CPPGOOGLE-L15` (`1.` becomes `1.0`, `.5f` becomes `0.5f`; hexadecimal floats and user-defined literals are left
  alone).
- Unsafe code fixes, applied with `--fix --unsafe-fixes`, each proving its own fix before it is proposed:
  `cpp:virtual_specifiers` for `CPPCORE-C128` and `CPPGOOGLE-C4` (exactly one of `virtual`, `override`, `final`;
  ` override` after the declarator of an override), `cpp:add_explicit` for `CPPCORE-C46` and `CPPGOOGLE-C1`,
  `cpp:named_cast` for `CPPCORE-ES49` and `CPPGOOGLE-X3` (`static_cast<T>(x)`), `cpp:typedef_to_using` for
  `CPPGOOGLE-X16`, `cpp:split_declaration` for `CPPCORE-NL21` and `CPPGOOGLE-L7` `pointer_in_multi`,
  `cpp:simplify_condition` for `CPPCORE-ES87` (`x == true` becomes `x`, `p == nullptr` becomes `!p`) and
  `cpp:return_parentheses` for `CPPGOOGLE-L9`. A construct split by a macro, a directive or a comment gets no fix.
- `cpp:use_nullptr` also fixes the `zero` checks of `CPPCORE-ES47` and `CPPGOOGLE-X8`: the `0` reported as a null
  pointer becomes `nullptr`.
- `jccs_cpp.verifier`: `CppVerifier.same_program` accepts the named proofs `alternative_tokens` and
  `same_literal_values` of "safe with proof" fixes, `literal_value` gives the exact value and type of a number literal,
  and `token_changes` the code tokens an edit removed and inserted. `jccs_cpp.fixers.common` holds `proven`,
  `reanalysed` and `ProvenFixer` (a fixer whose per-fix proof runs before JCCS proposes a fix);
  `jccs_cpp.fixers.declarations` reads the parts of a declaration (specifiers, declarators, parameter list, end of a
  function declarator, virt-specifiers).
- Safe fix `cpp:split_statements` for `CPPCORE-NL20`: each extra statement of a line moves to a line of its own, at
  the indentation of the first statement of the line (tabs and line endings kept). A statement of a one-line block
  (`{ a(); b(); }`), a line that starts with a label and macro bodies are left alone.
  `jccs_cpp.primitives.layout.statements_by_line` gives the statements the rule counts, by line.
- Unsafe fix `cpp:comment_template` for `CPPGOOGLE-D4`, `CPPGOOGLE-D5` and `CPPGOOGLE-D6`: a comment template above
  the uncommented function, class or global variable (above its `template<...>` lines and a brace-less `extern "C"`,
  at its indentation), with the name, the named parameters and whether a value is returned filled in, and
  `Describe ...` sentences to rewrite. It uses the comment style of the file, fits in 80 columns, writes no `TODO`,
  skips the overrides and accessors the rule skips, and proposes nothing unless the code tokens stay the same.
  These rules are heuristic: their review items are fixed like findings from JCCS 3.4.0.
- Unsafe fix `cpp:convert_comment_style` for `CPPGOOGLE-D1`: `// text` becomes `/* text */`, a `/* */` comment
  becomes `//` lines without its ` * ` decorations; a comment that cannot be converted without touching the code is
  left alone.
- `jccs_cpp.verifier.same_code` and `code_tokens`: the proof of a comment-only edit. `jccs_cpp.primitives.layout`
  exports `comment_candidates`, `comment_anchor`, `has_preceding_comment`, `declaration_start`, `counted_comments`
  and `comment_style_of`, shared by `cpp:preceding_comment`, `cpp:comment_style` and the comment fixers.

### Fixed

- `strip_trailing_whitespace` (`CPPGOOGLE-L13`) now removes the trailing spaces and tabs of `//` comments and of the
  lines of `/* */` comments: the safe-fix verifier compares comments without the trailing whitespace of their lines
  and without their line ending style, as JCCS does for C. A strip that would turn a final backslash into a line
  splice is still refused.
- The parser no longer reads `if (a and b)` as a declaration of `b` with the type `a`: an alternative token (`and`,
  `bitand`, `or`, `not_eq`, `xor`...) after a name is an operator, never a pointer operator, and a condition
  declaration that starts with a name needs one `=` or `{}` initialiser (`if (a * b)`, `if (a & b)` are expressions).
  `CPPCORE-NL18`, `CPPGOOGLE-L7` and `CPPCORE-ES12` no longer report these conditions.
- The safe whitespace fixers (`cpp:fix_spacing` and the other layout fixers) refuse an edit that leaves no whitespace
  between two words (identifier, keyword, number, alternative token): `a and b` never becomes `aand b`, `int bitand r`
  never `intbitand r`.
- `cpp:preceding_comment` (`CPPGOOGLE-D4`, `CPPGOOGLE-D6`) accepts the comment above a brace-less `extern "C"`
  declaration (it looked for it between `extern "C"` and the declaration).

## [1.0.2] - 2026-12-12

### Changed

- Faster checks: the naming entities and the node lists the declaration checks read are built once per file and
  shared by every check, and the tree walk no longer copies and reverses every child list. Findings are unchanged.
- Faster and parallel-friendly project checks: the class table, the enumerations, the project paths and the node
  lists by kind are built once per run or per unit instead of once per file, and with `--parallel` the C++ index is
  linked once before the workers start (they no longer each analyse every C++ file). Findings are unchanged.

## [1.0.1] - 2026-12-12

### Changed

- Internal: the constants shared by several modules moved to the new module `jccs_cpp.constants`. `STANDARDS`,
  `DEFAULT_STANDARD`, `TOKEN_KINDS` and `TRIVIA_KINDS` are no longer exported by `jccs_cpp.lexer`, `NODE_KINDS`,
  `CONTEXTS` and `ALIASES` by `jccs_cpp.nodes`, `STANDARD_KEY` and `PROJECT_NAME_KEY` by `jccs_cpp.settings`, and
  `LANGUAGE` by `jccs_cpp.frontend`: import them from `jccs_cpp.constants`.

## [1.0.0] - 2026-12-11

### Added

- Language `cpp` with the kinds `cpp:source` (`*.cpp`, `*.cc`, `*.cxx`, `*.c++`) and `cpp:header` (`*.hpp`, `*.hh`,
  `*.hxx`, `*.h++`, `*.ipp`, `*.tpp`, `*.h`); vanilla C keeps `*.h` unless the project maps it to `cpp:header`.
- Pure-Python C++ frontend: lossless lexer (raw strings, digit separators, user-defined literals, `>>` closing
  templates, `<::`, attributes, `<=>`, alternative tokens, digraphs, contextual keywords, directives and line splices),
  error-tolerant recursive-descent parser (namespaces, classes, enumerations, functions, templates, concepts,
  declarations, statements, lambdas; error nodes with recovery at `;` and `}`), comment and directive nodes, code
  contexts, project hints, per-file facts, cross-file index, dependency digests and a whitespace-only fix verifier.
- Configuration keys `standard` (11, 14, 17, 20 or 23; default 20, read by the frontend and by the rules gated on a
  standard) and `project_name` (`{PROJECT}` of guard and macro patterns; default: the project folder name) of
  `[addon:cpp]`, validated when the configuration loads: a value the addon cannot use stops the run with exit code 3
  at the line of the key (`cpp:E0001`); a rule argument combination a primitive cannot use is `cpp:E0002`.
- Rule codes are `<LANGUAGE><RULESET>-<ID>`, so codes of two sets never clash.
- Ruleset `core` (C++ Core Guidelines, default, prefix `CPPCORE-`): 74 rules in naming and layout (19), source files
  (10), expressions (16), classes (15), enumerations (4), resources (3), functions (2), interfaces (1), templates (2)
  and the type and bounds profiles (2), with guideline IDs as exact aliases.
- Ruleset `google` (Google C++ Style Guide, prefix `CPPGOOGLE-`): 70 rules in header files (6), scoping (9), classes (9),
  functions (3), other features (13), naming (7), comments (8) and formatting (15).
- `cpp:` primitives shared by both rulesets and parameterised per rule (naming, layout, declarations, classes,
  expressions, includes and project-wide checks).
- Fixers: safe whitespace fixers `reindent`, `place_braces`, `fix_spacing`, `blank_lines`, verified before writing;
  unsafe token fixers `use_nullptr`, `remove_void_parameter`, `move_const`, `add_include_guard`, `namespace_comment`,
  `use_preincrement`, `add_braces`, `sort_includes`.
- Presets `cpp:core` and `cpp:google` for C++-only projects: their ruleset, `languages = cpp`,
  `[files] *.h = cpp:header`, `standard = 20`, and `fail_on = major` (`core`) or `minor` (`google`).
- Rule reference pages in `docs/rules/core/` and `docs/rules/google/`, generated by `scripts/generate_docs.py`
  (`--check` lists stale pages).
- Self-test cases `tokens-lossless`, `parser-recovery`, `template-closing`, `verifier-refuses` and `settings-error`,
  run by `jccs addons --test cpp`.
- Its own JarTest suite (`tests/`): frontend contract, lexer, parser, hints, facts, index, verifier, robustness corpus,
  performance, primitives, fixers, mixed C and C++ runs, settings validation, presets, and the rule pages up to date;
  one run group per set (`JT_RUNS_CPP_Core`, `JT_RUNS_CPP_Google`): a realistic project with its expected findings,
  safe fixes checked by the verifier and for idempotence, the corpus, and a cold run of about 10k lines under 3 s. The
  real-world corpus test (CPP-23) is skipped: it needs the network.
- Manifest `docs_url`: `jccs explain` links a rule of the addon to its row in the rule table of its set (`{set}` and `{code}` placeholders; `scripts/generate_docs.py` writes an `id` anchor on each row).
