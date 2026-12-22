# 28: Fix coverage

Code:    sources/fixers/, sources/languages/c/frontend.py, sources/languages/make/, jccs_api/fixers.py,
         addons/jccs-python/jccs_python/fixers/, addons/jccs-cpp/jccs_cpp/fixers/, addons/jccs-cpp/jccs_cpp/verifier.py,
         addons/jccs-typescript/jccs_typescript/fixers/, addons/jccs-typescript/jccs_typescript/verifier.py
Plans:   07-automatic-fixing.md, 18-addon-system.md, 19-public-api.md, 20-language-frontends.md, 22-rulesets.md,
         23-python-addon.md, 24-cpp-addon.md, 27-typescript-addon.md, 30-fix-speed.md
Checked: 2026-12-21
Status:  partial (left: the partial rows of the reports; V-27 and the `sizeof(type)` form of V-19 came with plan 36,
         POLISH-08; the callers in other files of P-45 came with plan 31, FIXQ-04)
Version: 3.4.0 (core), jccs-python 1.2.0, jccs-cpp 1.1.0, jccs-typescript 1.0.0
Prefix:  FIXES-

Which new safe and unsafe fixes vanilla JCCS and the three official addons get, the core and addon infrastructure they
need, and the defects of the existing fixers that MUST be corrected first.

## 1. Purpose and scope

The plan decides:

- the defects of existing fixers that write wrong code or are real bugs (section 2, milestone M0);
- the rules every new fix follows (section 3);
- the core infrastructure (section 4) and the addon infrastructure (section 5) the new fixes need;
- the new fixes, per scope, with their safety, proof, needs, effort and priority (sections 6 to 9);
- the checks that stay without a fix (section 10), and the order of work (section 11).

Source: four audits of 2026-12-13, one per scope, that listed every `[check:*]` section of every rule file by script and
ran `bin/jccs check --fix [--unsafe-fixes] --diff` on scratch projects. The counts are checks, not rules:

| Scope                                       | Rules | Checks | Fixable today | Proposed safe | Proposed unsafe | Not fixable |
|---------------------------------------------|-------|--------|---------------|---------------|-----------------|-------------|
| Vanilla (`epitech`, `gnu`, `linux`, `make`) | 125   | 239    | 39            | 26            | 66              | 108         |
| `jccs-python` (`pep8`, `pep257`, `google`)  | 220   | 226    | 88            | 15            | 67              | 56          |
| `jccs-cpp` (`core`, `google`)               | 144   | 186    | 27            | 2             | 77              | 80          |
| `jccs-typescript` (`core`, `google`)        | 251   | 283    | 53            | 9             | 123             | 98          |
| Total                                       | 740   | 934    | 207           | 52            | 333             | 342         |

The table copies the audits. This plan then removes two of their proposals as out of scope: C-O4 `rename_path` (vanilla,
unsafe) and `cpp:wrap_line` for CPPGOOGLE-L1 code lines (C++, safe; FIXES-17).

Each fix gets one ID (`V-`, `P-`, `C-`, `T-`). One ID can cover several checks, and a check whose parts have different
priorities gets one ID per part.

Out of scope:

- file and directory renames (C-O4, PYPEP8-P902, P903, PYGOOGLE-N1, CPPGOOGLE-N1, TSGOOGLE-N20): they are outside the
  edit model;
- line wrapping of code by choice (C-F3, PYPEP8-E501, PYGOOGLE-L1, CPPGOOGLE-L1 code lines): where to break is a human
  choice;
- anything that needs a type checker (section 10).

## 2. Defects of existing fixers (milestone M0)

The audits verified these defects on samples. Each one writes wrong code or is a real bug. M0 is implemented
(2026-12-13), with a JarTest per defect, and ships with the pending releases (JCCS 3.4.0, jccs-python 1.2.0,
jccs-cpp 1.1.0, jccs-typescript 1.0.0), because none of them is released yet.

| ID     | Scope             | Fixer                                  | Defect (verified sample)                                                | Required change                                                            |
|--------|-------------------|----------------------------------------|-------------------------------------------------------------------------|----------------------------------------------------------------------------|
| `D-01` | `jccs-cpp`        | frontend (`jccs_cpp/parser.py`)        | `if (a and b)` parsed as a declaration of `b` with type `a`             | Never take an alternative operator token for a ptr-operator in a condition |
| `D-02` | `jccs-cpp`        | `fixers/common.py:whitespace_edits`    | `cpp:fix_spacing` writes `aand b`                                       | Refuse an edit that leaves no whitespace between two word tokens           |
| `D-03` | core              | `sources/fixers/engine.py:_try`        | Safe fix of a mixed batch checked by `health` only                      | Run `same_program` on the safe fixes of a mixed batch (C1)                 |
| `D-04` | `jccs-python`     | `python:compare_singleton`             | `(a or b) == None` becomes `a or b is None`                             | Keep parentheses (PY2), singleton on the right, expected-tree proof        |
| `D-05` | `jccs-typescript` | `typescript:var_to_let`                | `var c = 1; var c = 2;` becomes two `let`; block and loop scope changes | Refuse as ESLint `no-var` does; `bindings_proof` (TS2)                     |
| `D-06` | `jccs-typescript` | `typescript:let_to_const`              | Turns the redeclared `let` of D-05 into two `const c`                   | Run `bindings_proof` (TS2)                                                 |
| `D-07` | `jccs-typescript` | `typescript:add_braces`                | `}` inserted before the trailing comment of the body                    | Insert the brace after the trailing comment                                |
| `D-08` | `jccs-python`     | `parse`, `program_dump`, `code_dump`   | `SyntaxWarning: invalid escape sequence` printed 11 times by `--fix`    | One parse helper that silences warnings (PY1)                              |
| `D-09` | `jccs-python`     | `python:docstring_template`            | Inserts `first:` next to a misspelt `frist:` entry                      | Refuse when `Args:` holds an unknown name                                  |
| `D-10` | `jccs-python`     | `python:statements` `redundant_parens` | `if not (a or b):` reported (PYGOOGLE-L4)                               | Skip a `not` operand that binds looser than `not`                          |
| `D-11` | `jccs-python`     | `python:remove_semicolon`              | Not wired to PYPEP8-E702; declared unsafe though the tree is unchanged  | Wire it to E702 as `fix = safe`; reclassify PYGOOGLE-L3 safe               |
| `D-12` | `jccs-python`     | plan 23 section 6                      | Claims `fix_comment` fixes E266 `block_hashes`; nothing is fixed        | Correct the plan; the fix itself is P-09                                   |

- D-01: the parser reads `a and b` as a declaration with the reference declarator `and`, so `cpp:declarator_layout`
  (CPPCORE-NL18, CPPGOOGLE-L7 `attach`) and CPPCORE-ES12 (false shadowing) report it. Plain `--fix` rejects the edit
  through `CppVerifier.same_program`; `--fix --unsafe-fixes` writes `if (aand b) b = 2;`, because of D-03.
- D-02: a word token is an identifier, a keyword, a number or an alternative operator.
- D-03: `devs/docs/sources/fixers.md` section 6.3 skips step 1 for a batch that holds unsafe fixes; the fix is the core
  item C1, which therefore lands in M0.
- D-04: `(a or b) == False` also gives `not a or b`, and `None != a` gives `None is not a` instead of `a is not None`.
  `not (a or b) is b` is not handled.
- D-05: `{ var k = 2; } console.log(k)` reads the outer `k` after the fix;
  `for (var i...) setTimeout(() => console.log(i))` prints 0, 1, 2 instead of 3, 3, 3. The fixer MUST refuse when the
  name is declared twice in its function scope (`ScopeModel.bindings_named`), referenced outside the declaring block,
  referenced before the declaration (TDZ), captured by a closure inside a loop, declared at script top level, or
  declared in a `switch` case; it proposes `const` directly when the name is never reassigned.
- D-06: a statement whose destructured names are only partly reassigned stays skipped; splitting it into const and let
  parts is optional.
- D-07: `if (x > 1)` then `console.log(x);  // big` becomes `console.log(x);` then `}  // big`: the closing brace MUST
  go at the end of the body's last line, after its comment.
- D-08: `check` alone prints nothing because `jccs_python/tokens.py` already suppresses the warnings; the fixers parse
  again without it.
- D-09: the fixer refuses only the diagnostic whose detail starts with "Args: names"; the sibling diagnostic still
  inserts the entry. `_section` / `_argument_entries` MUST refuse when `documented_parameters` shows an unknown name.
  The rename of the entry is P-49.
- D-10: the operand of `not` keeps its parentheses when it is a BoolOp, Compare, IfExp, Lambda or NamedExpr; P-02 MUST
  skip the same cases.
- D-11: `pep8/statements/semicolon_compound.ini` gets `fix = safe` and `fix.kind = python:remove_semicolon`. Compound
  bodies (`if a: x = 3; y = 4`) stay refused and go to P-01.

## 3. Rules for every new fix

Every fix of sections 6 to 9:

- MUST pass every automatic rule of its ruleset afterwards: no new finding of any rule in the file (C3), not only fewer
  findings of the fixed rule;
- MUST be idempotent: a second pass proposes nothing on the fixed text;
- MUST change only its span: the text outside the edited node or token range is unchanged;
- MUST NOT write `TODO`; a template sentence names what to describe (`Describe <name>.`);
- unsafe: MUST prove its own edit with the named proof of its row before it is proposed (`Fixer.proof`, C2); without a
  passing proof it proposes nothing;
- MUST refuse rather than guess: a case listed under "skips" produces no fix, never a partial one;
- on a heuristic check: MUST be a review item fix (fixers.md section 6.1) and never an automatic one;
- has one JarTest per fixer with the good case, every refused case and the idempotence case, in the group of its code
  (`FIXERS` for the core, the addon's `UNITS` group);
- leaves the examples of its rule passing: the rule example re-check (`check_fixers`) runs on every example of the rule.

A safe fix is proven by the verifier of its language (whitespace or tree proof). A fix listed as "safe with proof" is
safe once its named proof is accepted by the verifier (C2 for C, CPP2 for C++, TS3 for TypeScript); until then it is
unsafe.

## 4. Core infrastructure

Merged from the four audits. An item lands in the first milestone that holds a fix needing it (section 11).

| ID    | Change                                                        | Where                                                                                           | Needed by                                                 |
|-------|---------------------------------------------------------------|-------------------------------------------------------------------------------------------------|-----------------------------------------------------------|
| `C1`  | Mixed batch verification of safe fixes                        | `sources/fixers/engine.py:_try`, `_health`                                                      | D-03, every safe fix                                      |
| `C2`  | Per-fix proof hook `Fixer.proof` and the C proofs             | `sources/fixers/base.py`, `verify.py`, `engine.py`, `sources/languages/c/frontend.py:CVerifier` | Every unsafe fix; V-10, V-11, V-55                        |
| `C3`  | Ruleset-wide regression check                                 | `sources/fixers/engine.py:_rule_counts`                                                         | Fixes that add or lengthen lines; V-61                    |
| `C4`  | Per-fix applicability (unsafe fallback of a safe check)       | `sources/fixers/model.py:Fix`, `engine.py:collect_fixes`, rule loader                           | V-57, C-37, C-44, C-50                                    |
| `C5`  | Project view and project settings in `FixContext` (read only) | `sources/fixers/model.py:FixContext`, `engine.py`, `jccs_api/fixers.py`                         | V-16, V-20, V-21, V-35, V-43, PY5, C-13, C-19, C-32, T-41 |
| `C6`  | Multi-file fixes                                              | `sources/fixers/model.py`, `engine.py`, `conflicts.py`, `journal.py`, `diff.py`                 | V-54, P-47, C-31, C-40, T-11, T-42                        |
| `C7`  | Shared name-case converter                                    | `jccs_api` (new module)                                                                         | V-53, V-54, PY3, CPP6, TS1                                |
| `C8`  | Indentation style per ruleset                                 | `sources/fixers/base.py`, `FixContext`                                                          | V-01 to V-05, V-08, V-13, V-14, V-56                      |
| `C9`  | Statement mover for C                                         | `sources/fixers/base.py`                                                                        | V-22, V-23, V-25, V-30, V-31, V-34, V-52                  |
| `C10` | Directive body editing                                        | `sources/analysis/directives.py`, `sources/fixers/verify.py`                                    | V-10, V-43 to V-46                                        |
| `C11` | Make verifier                                                 | `sources/languages/make/`                                                                       | V-60                                                      |
| `C12` | C rename helper (scopes and collisions)                       | `sources/fixers/rename.py` (new)                                                                | V-53, V-54                                                |

### 4.1 C1: mixed batch verification

In a batch that holds unsafe fixes, the engine MUST still run `Verifier.same_program` on the safe fixes, alone or as a
sub-batch, before the `health` check of the whole batch. A safe fix that fails is dropped from the batch.
`devs/docs/sources/fixers.md` section 6.3 changes with it.

### 4.2 C2: per-fix proof hook

`Fixer.proves_comments_only` becomes a general hook `Fixer.proof(before, after) -> bool`, called by `engine.py:_health`
for unsafe fixes (today they only get `Verifier.health`). A fixer names its proof; the engine refuses the fix when it
fails. `sources/fixers/verify.py` gets the C proofs:

| Proof                       | Holds when                                                                    |
|-----------------------------|-------------------------------------------------------------------------------|
| `comment_layout_only`       | Only the leading whitespace of comment lines after the first changed          |
| `splice_only`               | The stream without `LINE_SPLICE` is unchanged; spacing inside directives kept |
| `same_literal_values`       | Decoded string and char values are identical                                  |
| `inserted_tokens_only(set)` | The only new tokens belong to the set                                         |
| `removed_tokens_only(set)`  | The only removed tokens belong to the set                                     |
| `alias_tokens(map)`         | Tokens differ only by the given keyword aliases                               |
| `added_directives_only`     | Only whole directive lines were added                                         |
| `same_declarations`         | Same names, types and initializers, in order                                  |
| `same_tree_modulo_braces`   | Same tree once compound statements of one statement are flattened             |
| `token_permutation`         | Same tokens, moved as whole statements or comments                            |
| `consistent_rename(map)`    | The stream is unchanged after mapping old names to new; no new name existed   |

`CVerifier.same_program` MUST accept the proof of a "safe with proof" fix as an alternative to `whitespace_only`, so
that V-10 and V-11 are safe. `comment_layout_only` also closes the gap V-55.

### 4.3 C3: ruleset-wide regression check

`engine.py:_rule_counts` runs the full plan of the file once per batch. The engine MUST reject a fix that raises the
count of any automatic rule of the ruleset in the file, not only the fixed rule. Line budgets (C-F4 20 lines, CLINUX-F3,
C-F3, CGNU-F1, CLINUX-F1 columns) are the first users. It closes the plan 07 LIMIT "a C-L4 fix can lengthen a function".

### 4.4 C4: per-fix applicability

A fixer of a `fix = safe` check MAY return an `unsafe` fallback fix, applied only with `--unsafe-fixes`, when the safe
edit does not exist. `Fix` carries its own applicability; `collect_fixes` and the rule loader accept a fallback whose
applicability is lower than the check's.

### 4.5 C5: project view and settings in the fix context

`FixContext` gains a read-only project view: `is_used_outside`, `callers`, `resolve_include`, macro names, the
`LanguageIndex` of the file's language (`index(language)`), and the project settings (`[addon:cpp] standard`, Python
`first_party`, `third_party`, `target_version`). Fixers then analyse with the same hints and settings as the check.
Reference positions need a new fact: `FileFacts.references` holds names only (`sources/analysis/project.py`).

### 4.6 C6: multi-file fixes

A `Fix` MAY carry edits for several paths. They are resolved for conflicts together, applied and journalled together,
shown in one diff, rolled back together, and verified per file. A failing file rejects the whole fix. Plan 07 changes
its model (`Edit`, `Fix`, `FixContext`); `jccs_api.fixers` exports the new shape.

### 4.7 C7: shared name-case converter

One converter in `jccs_api` for every language: word splitting (acronyms, digits, `$`, `_`), conversion to `snake_case`,
`upper_snake`, `upper_camel`, `lower_camel`, `k_camel`, Capitalized and `cap_words`, prefixes and suffixes (`_t`,
`Error`, trailing `_`), and the refusal of reserved forms (`_X`, `__x`). Keyword and collision checks stay per language.

### 4.8 C8: indentation style per ruleset

The indent unit, tabs or spaces, and the GNU brace levels are read from the bound parameters of the indentation rule
(C-L2 `unit`, CLINUX-L1 `tab_width`, CGNU-L2 `unit` and `brace_levels`), not from `sources/constants.py:INDENT_WIDTH`. A
helper inserts a statement line at level n. Every fixer that inserts or re-indents a line uses it.

### 4.9 C9: statement mover for C

A helper cuts a statement or declaration with its line, re-inserts it elsewhere at the right level, and keeps the
blank-line rules (C-L6, CLINUX-G2).

### 4.10 C10: directive body editing

`sources/analysis/directives.py` exposes the tokens of a `#define` body with its parameters. A re-lex proof in
`verify.py` shows that the parameters and the replacement list are kept apart from added parentheses or
`do { } while (0)`.

### 4.11 C11: Make verifier

The `make` frontend gets a `verifier()` that reads logical lines, recipes and comments, so that Make fixes go beyond
`proves_comments_only`.

### 4.12 C12: C rename helper

`sources/fixers/rename.py` resolves an identifier in its scope (locals and parameters per block, labels per function,
macro parameters per directive, fields per record; a field is renamed only when its name is unique in the project),
converts its case with C7, and checks collisions (keywords, existing names, macros, new CGNU-V5 shadowing). It refuses
names that appear in `#`, `##` or strings. It builds on `CUnit.references` (`ReferenceInfo` holds the node) and
`sources/rules/primitives/scopes.py`.

## 5. Addon infrastructure

Items each addon builds for itself. Items of the audits that moved to the core are not repeated: C++ I1 (C1), I6 and I8
(C5), I7 (C4), the multi-file half of I5 (C6); TypeScript I2 (C5, C6); the converter halves of Python C, C++ I2 and
TypeScript I1 (C7).

### 5.1 `jccs-python`

| ID    | Change                                                                                                  | Where                                     | Relies on | Needed by                                                  |
|-------|---------------------------------------------------------------------------------------------------------|-------------------------------------------|-----------|------------------------------------------------------------|
| `PY1` | Proof helpers: `code_dump` (moved), `tree_equal`, `comments_only`, `expected_tree`, quiet parse         | `jccs_python/fixers/proofs.py` (new)      | C2        | D-08, every unsafe fix                                     |
| `PY2` | Precedence-aware rewriting: span with enclosing parentheses, precedence table, `parenthesize_if_needed` | `jccs_python/fixers/code.py`              | -         | D-04, P-22, P-24, P-25, P-27, P-35, P-36, P-30, P-29, P-02 |
| `PY3` | Scope-aware rename on `symtable` and `bindings()`, alpha proof                                          | `jccs_python/fixers/rename.py` (new)      | C7        | P-42, P-44 to P-47                                         |
| `PY4` | Project symbol index: which files import which names from a first-party module                          | `jccs_python/frontend.py` (`ModuleIndex`) | C5, C6    | P-47                                                       |
| `PY5` | Project hints in the fix context (`first_party`, `third_party`, `target_version`)                       | `jccs_python/fixers/`                     | C5        | P-05, P-07, P-30, P-40, P-41, P-43                         |
| `PY6` | Import block model and `ensure_import`                                                                  | `jccs_python/fixers/imports.py` (new)     | -         | P-30, P-33, P-38 to P-40, P-42, P-43                       |
| `PY7` | Statement splitter                                                                                      | `jccs_python/fixers/code.py`              | C3        | P-01, P-28, P-29, P-37, P-51                               |
| `PY8` | Docstring editor keeping the raw form, with the `code_dump` proof                                       | `jccs_python/fixers/docstrings.py`        | PY1       | P-13 to P-19, P-49, P-50                                   |

- PY1: `comments_only(before, after, normalise)` compares the trees and the comments after a given normalisation
  (collapsed `#` runs, capitalised first letter, removed cookie or shebang). `expected_tree(text, transform)` transforms
  the `ast`, then checks that the new text parses to that tree.
- PY3: it finds every binding and load of a name in a scope and its nested closures, and refuses on collisions,
  `locals`, `vars`, `eval`, `exec`, and `global` or `nonlocal` across scopes. The alpha proof dumps the new tree, maps
  the new name back and compares with the old dump.
- PY5: today the fixers call `PythonFrontend().analyse(context.source, {})` with empty hints.
- PY6: it reads the top-of-file import block with its attached comments, groups and sorts it with `Imports._classifier`
  and `import_key`, renders it, and inserts a new import at its sorted place.
- PY7: it writes a list of simple statements on their own lines at a given indentation and keeps a trailing comment on
  the last line.
- PY8: `_value_lines`, `_apply` and `PREFIX_PATTERN` exist; the editor keeps the prefix, quote style, escapes and
  indentation.

### 5.2 `jccs-cpp`

| ID     | Change                                                                                                                        | Where                                      | Relies on | Needed by                                            |
|--------|-------------------------------------------------------------------------------------------------------------------------------|--------------------------------------------|-----------|------------------------------------------------------|
| `CPP1` | Scope resolver: binds every identifier of a body to its declaration, reports clashes                                          | `jccs_cpp/scopes.py` (new)                 | -         | C-27, C-30, C-35, C-38                               |
| `CPP2` | Equivalence proofs: normalised `same_code`, `same_tree_except(kind)`; `_proven` and `_reanalysed` moved to `fixers/common.py` | `jccs_cpp/verifier.py`, `fixers/common.py` | C2        | C-03, C-07, C-10 to C-15, C-44, C-51                 |
| `CPP3` | `references` fact: identifier spellings used per file                                                                         | `jccs_cpp/facts.py`, `build_index`         | C5, C6    | C-19, C-39, C-40, C-41                               |
| `CPP4` | Declaration rewriter: attributes, decl-specifiers and declarators with token ranges                                           | `jccs_cpp/fixers/declarations.py` (new)    | -         | C-05, C-07, C-08, C-17, C-18, C-20, C-22, C-26, C-45 |
| `CPP5` | Include insertion helper (same grouping as `cpp:sort_includes`, never twice)                                                  | `jccs_cpp/fixers/tokens.py`                | C5        | C-21, C-34, C-36                                     |
| `CPP6` | Naming adapter: C7 with the word splitting of `style_matches`                                                                 | `jccs_cpp/naming.py` (new)                 | C7        | C-38 to C-42                                         |

- CPP1: the walk of `primitives/declarations.py:CppShadowing` is the base; it covers blocks, parameters, lambda captures
  and template parameters.
- CPP2: the token normaliser maps alternative operator tokens to punctuators, a number literal to its value, and a
  string literal to its decoded value. With it, `CppVerifier.same_program` accepts the normalised stream, so C-10, C-12
  and C-13 become safe.
- CPP4: it builds on `primitives/declarations.py:_declarators` and the `_east_const` scan.

### 5.3 `jccs-typescript`

| ID    | Change                                                                                             | Where                                                               | Relies on | Needed by                                                                 |
|-------|----------------------------------------------------------------------------------------------------|---------------------------------------------------------------------|-----------|---------------------------------------------------------------------------|
| `TS1` | Rename helper: collision check in every scope a reference sits in, rewrite of every reference form | `jccs_typescript/fixers/rename.py` (new)                            | C7        | T-10 to T-13, T-52                                                        |
| `TS2` | `bindings_proof(before, after, renames)`                                                           | `jccs_typescript/verifier.py`                                       | C2        | D-05, D-06, renames, T-19, T-20, T-32, T-38, T-56, T-57, T-60, T-63, T-64 |
| `TS3` | Tree-proof normalisations                                                                          | `verifier.py:_token_value`, `_TreeWriter`                           | -         | T-03, T-06, T-08, T-09, T-35, T-80                                        |
| `TS4` | `span_proof(before, after, node)` and a reorder proof                                              | `jccs_typescript/verifier.py`                                       | C2        | Every unsafe code fix of section 9.3                                      |
| `TS5` | Import editor                                                                                      | `jccs_typescript/fixers/imports.py` (new)                           | -         | T-39, T-42 to T-44, T-55                                                  |
| `TS6` | Item mover with attached comments and blank-line repair                                            | `fixers/layout.py` or `fixers/structure.py`                         | -         | T-26, T-46, T-65                                                          |
| `TS7` | Function conversion helper                                                                         | `jccs_typescript/fixers/functions.py` (new)                         | -         | T-14 to T-16, T-33                                                        |
| `TS8` | Comment template base for code comments                                                            | `fixers/comments.py`                                                | -         | T-67, T-76                                                                |
| `TS9` | Fix inputs in diagnostic `data` (expected name, target file, declaring class, constraint)          | `primitives/naming.py`, `modules.py`, `classes.py`, `type_rules.py` | -         | T-10, T-45, T-55, T-64                                                    |

- TS1: reference forms are plain identifiers, type references, `typeof` queries, shorthand properties and patterns
  (`{x}` becomes `{x: y}`), export specifiers, JSX tags, decorators, JSDoc `@param` and `{@link}`.
- TS2: the trees are equal modulo the declared renaming, every reference resolves to the same binding (by declaration
  position) before and after, and a duplicate block-scoped declaration fails. M0 shipped it without `renames` (keyword
  swaps only); M3 added `bindings_proof(before, after, renames, inserted, members)` and `align_tokens`, which keeps a
  shorthand `{x}` written `{x: y}` and inserted keywords aligned.
- TS3: an empty trailing `default:` clause is dropped; `module Name` equals `namespace Name`; quoted, computed string
  and identifier property names compare by string value; UTF-16 surrogate pairs cook to one code point;
  `typeof x == 'lit'` equals `===`.
- TS4: outside the edited node, the tree and the comments are unchanged; the reorder proof accepts reordered imports and
  type-only declarations.
- TS5: it adds, removes or changes an import declaration in the import section (S1 order), merges with an import of the
  same module, chooses `import type` for type-only names and keeps the named-import style.
- TS7: the guards are `uses_this`, `uses_arguments`, `uses_new_target`, own-name recursion, generators, `.prototype`, a
  `this` parameter and TSX `<T,>`; it adds parentheses where precedence needs them.
- TS8: placement, indentation, `// Describe ...` sentences that pass the comment rules of the set, `comments_proof`; it
  reuses `_insert_above` and `_proven`.

## 6. Vanilla fixes

New layout fixers go in `sources/fixers/layout.py`, line fixers in `text.py`, comment fixers in `comments.py`,
token-changing fixers in a new `sources/fixers/tokens.py`, renames in `sources/fixers/rename.py`. `language_extensions`
stands for `jccs:epitech/extensions/language_extensions`.

### 6.1 Safe

| ID     | Rules and checks                                                                   | Fixer                                         | Safety            | Proof                                    | Needs       | Effort | Priority |
|--------|------------------------------------------------------------------------------------|-----------------------------------------------|-------------------|------------------------------------------|-------------|--------|----------|
| `V-01` | C-L1, CLINUX-L2 `several_statements`, `condition_and_statement`                    | `split_statements`                            | safe              | `whitespace_only`, `syntax_health`       | C3, C8      | M      | 1        |
| `V-02` | C-L2, CGNU-L2, CLINUX-L1 `level`                                                   | `reindent_line` (extends `round_indentation`) | safe, review item | `whitespace_only`                        | C8          | M      | 1        |
| `V-03` | CLINUX-L1 `spaces`                                                                 | `indent_with_tabs`                            | safe              | `whitespace_only`, `comment_layout_only` | C2, C8      | S      | 1        |
| `V-04` | CLINUX-L4 `inside_open_parenthesis`, `inside_close_parenthesis`, `member_operator` | `close_token_gap`                             | safe              | `whitespace_only`                        | -           | S      | 1        |
| `V-05` | CGNU-L3, CLINUX-L3 `opening`, `closing`                                            | `place_braces` (extended)                     | safe              | `whitespace_only`                        | C8          | M      | 1        |
| `V-06` | CGNU-F2 `name_column`, `brace_column`; CGNU-V2 `braces`; CGNU-L1 `opener`          | `column_one`                                  | safe              | `whitespace_only`                        | -           | M      | 1        |
| `V-07` | CGNU-L5 `break_before_operator`                                                    | `break_before_operator`                       | safe              | `whitespace_only`                        | -           | S      | 2        |
| `V-08` | CGNU-C1 `else_if`                                                                  | `join_else_if`                                | safe              | `whitespace_only`                        | C8          | S      | 2        |
| `V-09` | CGNU-G2 `alone_on_line`, `inside_function`                                         | `place_form_feed`                             | safe              | `whitespace_only`                        | -           | S      | 3        |
| `V-10` | C-G6 `backslash_end`; C-H3 `single_line`                                           | `join_continued_lines`                        | safe with proof   | `splice_only`                            | C2, C3, C10 | M      | 2        |
| `V-11` | `language_extensions` `escape_e`                                                   | `replace_escape_e`                            | safe with proof   | `same_literal_values`                    | C2          | S      | 2        |

- V-01: puts a line break before the second statement on a line, or after the `)` of an `if`, `while`, `for` or `switch`
  header (and after `else`), at the ruleset's indentation (4 spaces per level for Epitech, one tab for Linux); skips a
  comment between the two statements, directives and unparsed regions, `case x:` labels, one-line compound bodies
  (`{ a; }`, handled by `place_braces`), and refuses when the extra line pushes the body past C-F4 `max_lines` (20) or
  CLINUX-F3.
- V-02: rewrites the leading whitespace to the expected indentation (`diagnostic.data["limit"]`, `_Layout.expected` for
  spaces, the `tabs.py` level for tabs; GNU applies `brace_levels=1`); skips a range result (`level_high`), continuation
  lines, lines inside block comments and strings, and directives.
- V-03: turns each run of `tab_width` (8) leading spaces into a tab and removes a space before a tab; fewer than 8
  alignment spaces stay; skips continuation lines aligned on a `(`; lines inside block comments need
  `comment_layout_only`.
- V-04: removes the whitespace on the side whose check parameter (`before` or `after`) is `none`; skips a gap that holds
  a line break or a comment; directives are not reported.
- V-05: reads `open_line` (`own` for GNU), `cuddle` (`false` for GNU) and the ruleset indentation: GNU puts the brace 2
  columns in and the body 2 more, Linux uses tabs; the brace indentation matches CGNU-L2 `level` (`brace_levels=1`);
  stops at a comment in the way; keeps one-line bodies, which the primitive accepts.
- V-06: `name_column` breaks the line before the function name; `brace_column` puts the function brace alone in column 1
  (shared helper with `place_braces`, identical edits merge); `braces` does the same for a record brace; `opener`
  indents a `{`, `(` or `[` in column 1 inside a body; skips K&R definitions, attribute or storage macros between the
  type and the name, and names produced by macros.
- V-07: `a +` then `b` becomes `a` then `+ b`; the token order does not change; skips a comment after the operator,
  operators inside directives and string concatenation. It also covers the `operator_break` class that `fix_spacing` has
  no entry for.
- V-08: joins `else` and `if` on two lines into `else if` and shifts the nested block one level left, matching CGNU-L2
  `level`; skips a comment between `else` and `if`.
- V-09: puts a `\f` alone on its line, or removes a `\f` from a function body; skips a `\f` inside a string or a
  comment.
- V-10: removes `\` and the line break with the indentation of the next line, keeping one space where a separator is
  needed (it matters in directives), and joins the macro into one line; refuses when the joined line exceeds C-F3
  `max_columns` (80); skips a splice inside a token, `//` comments ending with `\`, and strings.
- V-11: `\e` becomes `\x1B`, or `\033` when the next character is a hex digit (`"\eA"` would read as `\x1BA`); checks
  the prefix of wide strings (`L`, `u8`).

### 6.2 Unsafe

Declarations, statements and tokens:

| ID     | Rules and checks                                                               | Fixer                            | Safety              | Proof                                              | Needs      | Effort | Priority |
|--------|--------------------------------------------------------------------------------|----------------------------------|---------------------|----------------------------------------------------|------------|--------|----------|
| `V-12` | C-F6 `empty_list`                                                              | `void_parameter_list`            | unsafe              | `inserted_tokens_only({"void"})`, function count   | C2         | S      | 1        |
| `V-13` | C-L5 `one_per_statement`; CGNU-L7 `spanning`; CLINUX-L5 `one_per_line`         | `split_declaration`              | unsafe              | `same_declarations`                                | C2, C3, C8 | M      | 1        |
| `V-14` | CLINUX-C2 `unnecessary`, `all_branches`, `loop_body`; CGNU-C1 `nested_if_else` | `fix_braces`                     | unsafe              | `same_tree_modulo_braces`, `health`                | C2, C8     | M      | 1        |
| `V-15` | CLINUX-F5 `extern`                                                             | `prototype_form`                 | unsafe              | `removed_tokens_only({"extern"})`                  | C2         | S      | 1        |
| `V-16` | CLINUX-F5 `parameter_names`                                                    | `prototype_form`                 | unsafe              | `health`, same types                               | C5         | M      | 2        |
| `V-17` | CLINUX-A1 `cast`                                                               | `kernel_alloc`                   | unsafe              | `health`                                           | -          | S      | 1        |
| `V-18` | CLINUX-A1 `structure_name`                                                     | `kernel_alloc`                   | unsafe              | `health`                                           | -          | M      | 2        |
| `V-19` | CLINUX-A1 `array`                                                              | `kernel_alloc`                   | unsafe              | `health`                                           | -          | M      | 3        |
| `V-20` | C-A4 `should_be_static`                                                        | `add_static`                     | unsafe, review item | `inserted_tokens_only({"static"})`, function count | C2, C5     | S      | 2        |
| `V-21` | C-A1 `const_candidate`                                                         | `add_const`                      | unsafe, review item | `inserted_tokens_only({"const"})`, `health`        | C2, C5     | M      | 2        |
| `V-22` | C-L1 `assignment_in_condition`; CGNU-C2 `assignment`                           | `hoist_condition_assignment`     | unsafe              | `health`                                           | C3, C9     | M      | 2        |
| `V-23` | C-L5 `beginning_of_function`                                                   | `hoist_declaration`              | unsafe              | `health`, `same_declarations`                      | C2, C9     | M      | 2        |
| `V-24` | CLINUX-L2 `comma_statements`                                                   | `split_comma_statement`          | unsafe              | `health`                                           | -          | S      | 2        |
| `V-25` | CLINUX-G3 `export`                                                             | `move_export`                    | unsafe              | `token_permutation`, `health`                      | C2, C9     | S      | 2        |
| `V-26` | CLINUX-A2 `array_size`                                                         | `kernel_macros`                  | unsafe              | `health`                                           | -          | M      | 2        |
| `V-27` | CLINUX-A2 `sizeof_field`                                                       | `kernel_macros`                  | unsafe              | `health`                                           | -          | M      | 3        |
| `V-28` | CLINUX-V5 `integer_value`                                                      | `bool_literals`                  | unsafe              | `health`                                           | -          | S      | 2        |
| `V-29` | CLINUX-V5 `double_negation`                                                    | `bool_literals`                  | unsafe              | `health`                                           | -          | S      | 3        |
| `V-30` | C-C2 `unused_value`                                                            | `ternary_to_if`                  | unsafe              | `health`                                           | C3, C9     | M      | 3        |
| `V-31` | C-L1 `logic_statement`                                                         | `logic_to_if`                    | unsafe              | `health`                                           | C3, C9     | S      | 3        |
| `V-32` | C-L1, CLINUX-L2 `several_assignments`                                          | `split_assignments`              | unsafe              | `health`                                           | -          | M      | 3        |
| `V-33` | `language_extensions` `keyword`                                                | `standard_keyword`               | unsafe              | `alias_tokens`                                     | C2         | S      | 3        |
| `V-34` | CGNU-G8 `after_definition`; CGNU-L6 `extern`, `prototype`                      | `move_declaration_up`            | unsafe              | `token_permutation`, `health`                      | C2, C9     | M      | 3        |
| `V-35` | CGNU-H1 `define`                                                               | `define_to_enum`                 | unsafe              | `health`                                           | C5         | M      | 3        |
| `V-36` | CGNU-V3 `implicit_int`                                                         | `explicit_int`                   | unsafe              | `inserted_tokens_only({"int"})`                    | C2         | S      | 3        |
| `V-37` | CGNU-V6 `combined`                                                             | `split_record_declaration`       | unsafe              | `health`, `same_declarations`                      | C2         | M      | 3        |
| `V-38` | CGNU-A10 `final_period`; CGNU-A16 `grave_accent`                               | `gnu_message_text`               | unsafe, review item | `health`                                           | -          | S      | 3        |
| `V-39` | CGNU-A14 `own_declaration`                                                     | `include_instead_of_declaration` | unsafe              | `health`                                           | -          | M      | 3        |
| `V-40` | CLINUX-A3 `warn_on_once`                                                       | `warn_once`                      | unsafe, review item | `health`                                           | -          | S      | 3        |

- V-12: `f()` becomes `f(void)` in function and function-pointer declarators; skips macro-generated declarators; the
  same tokens in a header shared with C++ stay valid.
- V-13: `int *a, b = 2;` becomes `int *a;` and `int b = 2;` on two lines: the specifiers are repeated, each declarator
  keeps its `*` and initializer, the indentation stays; skips specifiers that define a body (`struct {..} a, b;`),
  typedefs, `register` arrays with VLA sizes, and refuses when C-F4 or CLINUX-F3 would exceed its limit (C3); it covers
  CLINUX-L5 `field_declaration`.
- V-14: adds braces to every arm or loop body that needs them, or removes braces around a single simple statement, in
  the ruleset's brace layout; skips removing braces around an inner `if` followed by an `else` (dangling else), a macro
  call that expands to several statements (why it is unsafe), declarations in the block, and comments (the primitive
  requires braces then).
- V-15: removes `extern ` from a function prototype.
- V-16: copies the parameter names of the definition (same file, or the project through C5) into an unnamed prototype;
  skips when no single definition is known, or when a name is a macro in the header.
- V-17: removes the cast before `k*alloc`.
- V-18: `p = kmalloc(sizeof(struct s), g)` becomes `sizeof(*p)`, only when the result goes straight to a plain pointer
  of that struct.
- V-19: `kmalloc(n * sizeof(x), g)` becomes the array allocator the message names, only for `n * sizeof` with exactly
  two factors.
- V-20: writes `static ` before the definition; skips when a declaration of the name exists in any header or other file
  (C5), `main`, and symbols referenced from asm.
- V-21: `char *text` becomes `char const *text` in the definition and in every prototype; skips a function stored in a
  function pointer of a fixed type and `T **` parameters; prototypes in other files wait for C6.
- V-22: `if ((x = f()) == NULL)` becomes `x = f();` then `if (x == NULL)`; only `if` (not `while`, `for`, `else if`),
  only an assignment evaluated unconditionally (not after `&&`, `||`, `?:`), only a plain identifier as the target,
  within the C-F4 line budget (C3).
- V-23: moves the declaration to the top of the body; with an initializer it becomes a declaration at the top plus an
  assignment in place; skips `const` objects, array or struct initializer lists, names that shadow an outer name, VLAs,
  `for (int i...)`, jumps over the declaration (`goto`, `switch`), and keeps the C-L6 blank line.
- V-24: `a = 1, b = 2;` becomes two statements, only when the parent is a compound statement (an unbraced arm would need
  braces).
- V-25: moves `EXPORT_SYMBOL(name);` to the line right after the function's `}`; skips exports inside `#ifdef`; keeps
  the CLINUX-G2 blank line before the next function.
- V-26: `sizeof(a) / sizeof(a[0])` becomes `ARRAY_SIZE(a)`; skips when `a` is a pointer, not an array, or when the
  macro's header is not included.
- V-27: `sizeof(((struct s *)0)->f)` becomes `sizeof_field(struct s, f)`; skips when the macro's header is not included.
- V-28: `= 1` and `= 0` become `true` and `false` for a bool target; skips when `true` and `false` are not available (no
  `<linux/types.h>` or `stdbool.h`).
- V-29: `!!x` becomes `x`; skips `!!x` given to a non-bool object.
- V-30: `c ? a() : b();` becomes an `if` / `else` with one call per arm; skips nested ternaries, comma operands, macro
  bodies, and the C-F4 line budget (C3).
- V-31: `ok && run();` becomes `if (ok)` then `run();`, and `a || b();` becomes `if (!(a))`; skips chains of several
  operators and the C-F4 line budget.
- V-32: `a = b = 0;` becomes `b = 0;` then `a = b;`; only plain non-volatile identifiers; skips compound operators, the
  `init_declarator` parent, and implicit conversions between the two types.
- V-33: `__inline` and `__inline__` become `inline`, `__restrict` and `__restrict__` become `restrict`, `__const`
  becomes `const`, `__signed__` becomes `signed`, `__volatile__` becomes `volatile`, `__alignof__` becomes `_Alignof`;
  `__attribute__`, `__typeof__`, `__builtin_*`, `__extension__`, `__label__` and `__auto_type` have no standard twin and
  stay.
- V-34: moves the function or extern declaration before the first function definition, at file scope; skips types
  declared later than the target spot, a name collision at file scope, and comments attached to the declaration.
- V-35: `#define N 10` becomes `enum { N = 10 };`; skips when `N` is used in `#if`, `#ifdef` or `#undef` anywhere in the
  project (C5), `L` and `U` suffixes and values outside `int`, and headers used by assembly (FIXES-15).
- V-36: writes `int ` before the declarator; skips K&R definitions with parameter declarations.
- V-37: `struct s {..} x;` becomes `struct s {..};` then `struct s x;`, and the typedef form becomes
  `typedef struct s s_t;`; skips anonymous records (no tag to reuse).
- V-38: removes the final period of a message and replaces the grave accent with `'`; it changes program output (tests,
  translations).
- V-39: deletes the own declaration and adds `#include <h>` from a function-to-header table; skips functions not in the
  table, K&R declarations, and include order problems.
- V-40: `WARN_ON(` becomes `WARN_ON_ONCE(` and `WARN(` becomes `WARN_ONCE(`; it changes runtime behaviour, so a review
  is needed.

Literals, directives, comments and renames:

| ID     | Rules and checks                                            | Fixer                            | Safety              | Proof                                      | Needs           | Effort | Priority |
|--------|-------------------------------------------------------------|----------------------------------|---------------------|--------------------------------------------|-----------------|--------|----------|
| `V-41` | CLINUX-F1 `split_string`                                    | `join_string`                    | unsafe, review item | `same_literal_values`                      | C2, C3          | M      | 3        |
| `V-42` | CLINUX-G5 `one_instruction_per_string`                      | `split_asm_template`             | unsafe              | `same_literal_values` on the concatenation | C2              | M      | 3        |
| `V-43` | C-H2 `guard`; `language_extensions` `pragma_once`           | `insert_include_guard`           | unsafe              | `added_directives_only`, `health`          | C2, C5, C10     | M      | 1        |
| `V-44` | CLINUX-H1 `constant_parentheses`                            | `macro_body`                     | unsafe              | re-lex, `health`                           | C10             | S      | 1        |
| `V-45` | CLINUX-H1 `parameter_parentheses`                           | `macro_body`                     | unsafe              | re-lex, `health`                           | C10             | S      | 2        |
| `V-46` | CLINUX-H1 `multiple_statements`                             | `macro_body`                     | unsafe              | re-lex, `health`                           | C10             | M      | 2        |
| `V-47` | CLINUX-H2 `endif_comment`; CGNU-G7 `sense`                  | `comment_conditional` (extended) | unsafe              | `comments_only`                            | -               | S      | 1        |
| `V-48` | CGNU-G5 `two_spaces`, `capital_letter`                      | `comment_sentences`              | unsafe, review item | `comments_only`                            | C3              | S      | 1        |
| `V-49` | CLINUX-F6 `multi_line`                                      | `reflow_block_comment`           | unsafe              | `comments_only`                            | C3              | M      | 2        |
| `V-50` | CLINUX-G4 `emacs_mode`, `emacs_variables`, `vim_modeline`   | `remove_modeline`                | unsafe              | `comments_only`                            | -               | S      | 2        |
| `V-51` | CGNU-G3 `file_name`                                         | `header_file_name`               | unsafe              | `comments_only`                            | C3              | S      | 2        |
| `V-52` | C-F8 `comment_in_body`                                      | `move_body_comment`              | unsafe              | `comments_only`, `token_permutation`       | C2, C9          | M      | 3        |
| `V-53` | C-F2, C-V1, CGNU-V8, CLINUX-V2 naming checks, in-file names | `rename_identifier`              | unsafe              | `consistent_rename`                        | C2, C7, C12     | L      | 2        |
| `V-54` | Same checks, names used by another file                     | `rename_identifier`              | unsafe              | `consistent_rename` per file               | C5, C6, C7, C12 | L      | 2        |

- V-41: joins literal pieces split over several lines into one literal; skips a hex escape followed by a hex digit in
  the next piece (`"\x1" "F"`) and macros between pieces (`PRIu64`); the longer line may create a CLINUX-F1 columns
  finding (C3).
- V-42: one instruction per string, each but the last ending with `\n\t`; skips operands with `;` inside and comments in
  the template.
- V-43: adds `#ifndef A_H_` and `    #define A_H_` after the leading comments (C-G1 header) and `#endif /* !A_H_ */` at
  the end, replaces `#pragma once` with the guard, and adds 4 spaces to the existing directives inside (without them the
  guard creates C-G3 findings on `#define` and `#include`); skips a macro name that collides in the project (C5), a
  header that already has a partial guard, and CRLF files.
- V-44: wraps an object-like body in `( )`; skips bodies with `#` or `##`, string concatenation and attribute lists.
- V-45: wraps parameter uses in `(x)`; skips parameters used as types or member names.
- V-46: wraps several statements in `do { ... } while (0)`; skips macros used at file scope or as expressions.
- V-47: Linux appends `/* CONFIG_FOO */` (the condition, in the Linux form) to a long `#endif`; GNU `sense` rewrites a
  wrong `not X` or `X` comment; `#elif` chains and continued directives stay refused (V-58), and a comment that holds
  more than the condition is skipped.
- V-48: adds a second space after a sentence end, or capitalises the first word of a sentence (the primitive excludes
  identifiers, file names and paths); the checks are heuristic: abbreviations other than e.g. and i.e., version numbers
  and commented-out code are skipped; the CGNU-F1 column limit (79) holds (C3).
- V-49: rewrites the comment in the preferred layout: `/*` alone, ` * text`, ` */` alone (`/**` kept); skips past the
  column limit (80), ASCII art and tables inside the comment.
- V-50: deletes the modeline line, or the whole comment when it holds nothing else; a modeline that shares its comment
  with real text loses only its line.
- V-51: writes `name.c -- ` at the start of the existing header comment, or replaces a wrong file name; rewraps with
  `gnu_comment` to stay within 79 columns.
- V-52: moves the full-line comments of a body above the function, in order, after the function comment; skips
  end-of-line comments, comments in directives and commented-out code; removing the line MUST NOT leave a blank line
  (C-L6 `other_blank_line`).
- V-53: renames to the required case (`fooBar` to `foo_bar`, to UPPER, `_t` appended to a typedef) at the declaration
  and every use, for locals, parameters, labels, macro parameters and file-internal names (C-F2 `snake_case`; C-V1
  `snake_case`, `typedef`, `upper_snake_case`; CGNU-V8 `lower_case`, `upper_case`; CLINUX-V2 `mixed_case`,
  `enum_labels`, `constant_macros`); skips names built with `##` or used through `#x`, names fixed by an external API
  (callbacks, `main`, library symbols), two names that collide after conversion, and longer names past C-F3 (C3).
- V-54: the same rename for functions, globals, fields, tags, typedefs, macros and enumerators that a header or another
  file uses, as one multi-file fix (C6); same skips as V-53.

### 6.3 Gaps in existing fixers

Gaps are priority 1 when they leave a finding of a safe check unfixed or let a fix create a finding, 2 otherwise.

| ID     | Fixer                                                                          | Safety           | Needs  | Priority |
|--------|--------------------------------------------------------------------------------|------------------|--------|----------|
| `V-55` | `indent_with_spaces` (comment lines)                                           | safe             | C2     | 1        |
| `V-56` | `indent_with_spaces`, `place_braces` (indent unit)                             | safe             | C8     | 1        |
| `V-57` | `place_braces` (line comment before `else`)                                    | unsafe           | C2, C4 | 2        |
| `V-58` | `comment_conditional` (`#elif` chains, wrong comment)                          | unsafe           | -      | 2        |
| `V-59` | `insert_kernel_doc` (other comment form)                                       | unsafe           | -      | 2        |
| `V-60` | `insert_epitech_header` (Make, CRLF)                                           | unsafe until C11 | C11    | 2        |
| `V-61` | `blank_after_declarations`, `separate_functions`, `place_braces` (line budget) | safe             | C3     | 1        |

- V-55: a tab in the indentation of a block-comment continuation line gets a C-L2 `tabulation` finding, but the fix is
  rejected (`significant_stream` compares comment text; only trailing spaces are normalised); normalise the leading
  whitespace of comment lines after the first (`verify.py:COMMENT_LAYOUT` or `comment_layout_only`).
- V-56: `IndentWithSpaces` expands tab stops with `INDENT_WIDTH` (4) and `PlaceBraces` indents with `INDENT_WIDTH`
  spaces, ignoring `unit`, `@indent_unit` and `@tab_width`, so C-L2 `unit` reports the result again; read the ruleset
  indentation (C8).
- V-57: `}` followed by a `//` comment with `else` on the next line is left as is (`_join` refuses a line comment); move
  the comment after the joined keyword (`} else { // c`) as an unsafe fallback proven by `comments_only` and
  `token_permutation`.
- V-58: for `#elif` chains, comment `#else` and `#endif` with the condition of the last branch, which
  `ConditionalComments` already walks; add a mode that replaces an existing condition comment.
- V-59: refused when a `/* ... */` comment stands before the exported function; turn that comment into
  `/** name() - <its text> */` and keep the text.
- V-60: a Makefile with CRLF line endings never gets a header (the pattern needs LF and the `make` set has no
  line-ending fix); add a Make line-ending check with `normalize_line_endings` once C11 exists, or build the header with
  the file's EOL.
- V-61: these fixes can create a C-F4 finding (the body gets longer); the regression check C3 rejects them.

`fix_spacing` keeps refusing `- -x` (C-L3 `unary_operator`): removing the space would make `--`. The refusal is correct.

## 7. Python fixes

Fixer kinds are qualified as `python:<kind>`. New fixers go in `jccs_python/fixers/code.py` (statements and
expressions), `layout.py` (tokens and layout) or `docstrings.py` (docstring text). Proof words: "AST" is
`PythonVerifier.same_program`; "code_dump" is the tree without docstrings; "expected tree" transforms the `ast` and
checks that the new text parses to it; "alpha" compares the trees once the renamed identifier is mapped back. Every safe
proposal was checked with `ast.dump` on a sample.

### 7.1 Safe

| ID     | Rules and checks                                                          | Fixer                     | Safety                       | Proof | Needs     | Effort | Priority |
|--------|---------------------------------------------------------------------------|---------------------------|------------------------------|-------|-----------|--------|----------|
| `P-01` | PYPEP8-E701 `colon`, P401 `clause`; PYGOOGLE-L12 `compound`, L13 `clause` | `split_compound`          | safe                         | AST   | C3, PY7   | M      | 1        |
| `P-02` | PYGOOGLE-L4 `redundant`                                                   | `remove_redundant_parens` | safe                         | AST   | D-10, PY2 | S      | 1        |
| `P-03` | PYPEP8-P502 `missing`; PYGOOGLE-L8 `missing`                              | `add_trailing_comma`      | safe, review item (P502)     | AST   | -         | S      | 1        |
| `P-04` | PYPEP8-P501 `parens`                                                      | `parenthesize_tuple`      | safe                         | AST   | -         | S      | 2        |
| `P-05` | PYPEP8-P601 `quotes`, P602 `escape`; PYGOOGLE-Q3 `quotes`                 | `fix_quotes`              | safe, review item (P601, Q3) | AST   | PY5       | M      | 1        |
| `P-06` | PYPEP8-W504 `break`                                                       | `break_before_operator`   | safe, review item            | AST   | -         | S      | 2        |
| `P-07` | PYGOOGLE-L2 `backslash`                                                   | `backslash_to_parens`     | safe                         | AST   | PY5       | L      | 2        |
| `P-08` | PYPEP257-D301 `raw`                                                       | `raw_docstring`           | safe                         | AST   | -         | S      | 3        |

PYPEP8-E702 `semicolon` is D-11 (M0).

- P-01: moves the body after the header colon onto the next lines, one level deeper (`indent_size`); a body with `;`
  becomes one statement per line (`if a: x = 3; y = 4` becomes a block); a body comment stays on the last body line;
  skips a string continued across lines; `class A: pass` is reported only with `include_def` (Google); refuses when a
  moved line becomes too long (E501, L1) and MUST NOT create E301 or E303 findings.
- P-02: removes the reported `(` `)` pair around a condition, a `return` value, a loop target or iterable, or the
  operand of `not`; skips the operand of `not` that binds looser than `not` (BoolOp, Compare, IfExp, Lambda, NamedExpr),
  `return (x := 1)`, a yield expression and parentheses that hold a comment.
- P-03: inserts `,` after the last code token before a closing bracket that sits on its own line, before a trailing
  comment; the detection skips comprehensions, subscripts, parentheses without a comma, and `*`, `**`, `/` as the last
  token; `fix = safe` is declared only after `check_fixers` passes on every example. Implemented as a `DetectionFixer`
  (edits in `trailing_commas_issues`).
- P-04: `x = 1,` becomes `x = (1,)`, the parentheses wrapping the expression from the token after the boundary (`=`,
  `return`, `yield`, `in`...) to the comma; skips a statement continued with a backslash and spans that hold a comment.
- P-05: P601 and Q3 rewrite the delimiters of a one-quote string to the preferred quote; P602 switches to the other
  quote and removes the `\'` or `\"` escapes; skips f-strings whose fields use the new quote before 3.12 (all such
  f-strings until PY5 gives `target_version`), raw strings for P602, implicit concatenation across lines with comments;
  unescapes only `\q` preceded by an even number of backslashes; idempotent because the file majority only grows.
- P-06: `(a +` then `b)` becomes `(a` then `+ b)` inside brackets; only whitespace moves; skips a comment after the
  operator; re-indents the continuation (E127, E128, E131) in the same edit or leaves it to the next `fix_continuation`
  pass.
- P-07: removes the `\` continuations of a logical line and wraps the continued expression in `(...)` after `=`,
  `return`, `if`, `while`, `elif`, `assert` (the condition only) or a call argument; skips `with` with several context
  managers below 3.9, plain `import`, `del`, `global`, decorators, `assert x, msg` across the backslash, and lines with
  comments.
- P-08: adds the `r` prefix when every backslash escape of the docstring is invalid (`\d`, `\s`), so the value is
  unchanged, and `\\` becomes `\` at the same time; skips a docstring with a meaningful escape (`\n`, `\t`, `\x..`,
  `\N{}`, `\u`, `\'`) and a `u` or `b` prefix. It also removes the `SyntaxWarning`.

### 7.2 Unsafe

Comments and docstrings:

| ID     | Rules and checks                                | Fixer                           | Safety              | Proof           | Needs   | Effort | Priority |
|--------|-------------------------------------------------|---------------------------------|---------------------|-----------------|---------|--------|----------|
| `P-09` | PYPEP8-E266 `hashes`                            | `fix_comment` (extended)        | unsafe              | `comments_only` | PY1     | S      | 2        |
| `P-10` | PYPEP8-P701 `capital`                           | `capitalize_comment`            | unsafe, review item | `comments_only` | PY1     | S      | 3        |
| `P-11` | PYPEP8-P101 `cookie`                            | `remove_coding_cookie`          | unsafe              | `comments_only` | PY1     | S      | 2        |
| `P-12` | PYGOOGLE-M2 `form`, `module`                    | `fix_shebang`                   | unsafe              | `comments_only` | PY1     | S      | 3        |
| `P-13` | PYPEP257-D400 `period`; PYGOOGLE-D2 `summary`   | `docstring_summary_period`      | unsafe              | code_dump       | PY8     | S      | 1        |
| `P-14` | PYPEP257-D401 `mood`; PYGOOGLE-D12 `mood`       | `docstring_summary_mood`        | unsafe, review item | code_dump       | PY8     | S      | 1        |
| `P-15` | PYPEP257-D205 `blank`; PYGOOGLE-D3 `blank`      | `docstring_summary_blank`       | unsafe              | code_dump       | PY8     | S      | 1        |
| `P-16` | PYPEP257-D200 `one_line`; PYPEP8-P804 `closing` | `docstring_one_line`            | unsafe              | code_dump       | C3, PY8 | S      | 1        |
| `P-17` | PYPEP257-D209 `closing`; PYPEP8-P803 `closing`  | `docstring_closing_quotes`      | unsafe              | code_dump       | PY8     | S      | 1        |
| `P-18` | PYPEP257-D207, D208 `indent`                    | `docstring_reindent`            | unsafe              | code_dump       | PY8     | M      | 2        |
| `P-19` | PYGOOGLE-D11 `format`                           | `docstring_section_indent`      | unsafe              | code_dump       | PY8     | M      | 2        |
| `P-20` | PYPEP8-P802 `comment`                           | `docstring_template` (extended) | unsafe              | code_dump       | -       | S      | 2        |

- P-09: `## text` becomes `# text`, and inline `##` is accepted by `_comment_start_edit`; skips banner lines of only
  `#`, `#!` on line 1, and `#:`.
- P-10: upper-cases the first letter of the comment's first word; skips a code name of another module, a path, a URL, a
  unit (`ms`, `px`), and words with digits or `_`.
- P-11: deletes the `# -*- coding: utf-8 -*-` or `# coding=utf8` line, only for a declared `utf-8` or `utf8` (any case,
  `-` or `_`) on a line holding nothing else; skips latin-1 and other cookies (the decoding would change) and keeps a
  modeline that carries other settings.
- P-12: `form` rewrites the shebang to `#!/usr/bin/env python3`; `module` deletes the shebang of a module with no main
  guard or entry code; it changes the interpreter or the executable status, so it is always to review; `module` skips
  files with the executable bit set.
- P-13: appends `.` to the summary line; skips a summary that continues on the next non-blank line (D205, D3 first), one
  ending with `:`, `,` or a code block, and the Google endings `?` and `!`; the "too long" part of D2 is not fixable.
- P-14: replaces the first word with the `expected` value of the diagnostic (`Returns` becomes `Return`); for D12 in a
  descriptive file it conjugates the verb (`y` becomes `ies`; `s`, `sh`, `ch`, `x`, `z` take `es`); uses only the verb
  list of `mood_of`, keeps the capital, skips properties and tests.
- P-15: inserts one blank line after the summary line, or removes the extra lines for pep257; skips a summary that wraps
  over 2 lines; fixes only when the first line ends with `.`, `?` or `!`.
- P-16: joins a three-line docstring into `"""Text."""`; refuses when the joined line exceeds E501, L1 or W505 (72 for
  pep8); skips a docstring ending with `"` or an escaped newline.
- P-17: moves the closing `"""` onto its own line at the docstring indentation and drops the trailing spaces of the last
  line; skips a raw docstring ending with `\`; the value gains a final newline and is equal under `inspect.cleandoc`.
- P-18: sets each value line to the indentation of the opening quotes, keeping relative indentation inside lists and
  code blocks; skips lines after a `\` continuation and doctest blocks whose relative indentation would change.
- P-19: re-indents the content of a section to the item indentation of the file (`section_indent`), continuation lines
  with their item; fixes only "indented N spaces under its header"; "must be alone on its line", "has no content" and
  "not written name: desc" stay unfixed.
- P-20: inserts `"""Describe <name>."""` in a non-public method with neither docstring nor comment (aspect
  `comment_after_def`, pep8 one-line template); same refusals as the template (body on the header line, `@overload`).

Code:

| ID     | Rules and checks                            | Fixer                          | Safety              | Proof                       | Needs         | Effort | Priority |
|--------|---------------------------------------------|--------------------------------|---------------------|-----------------------------|---------------|--------|----------|
| `P-21` | PYPEP8-E722 `bare`                          | `explicit_except`              | unsafe              | expected tree               | PY1           | S      | 1        |
| `P-22` | PYPEP8-P1001 `identity`                     | `compare_singleton` (extended) | unsafe              | expected tree               | D-04, PY2     | S      | 2        |
| `P-23` | PYPEP8-E721 `type`                          | `type_identity`                | unsafe              | expected tree               | PY1           | S      | 2        |
| `P-24` | PYPEP8-P1003 `length`; PYGOOGLE-X5 `length` | `len_truth`                    | unsafe              | expected tree               | PY2           | S      | 2        |
| `P-25` | PYPEP8-P1002 `slicing`                      | `startswith`                   | unsafe, review item | expected tree               | PY2           | S      | 2        |
| `P-26` | PYGOOGLE-X1 `keys`, `readlines`             | `drop_iteration_call`          | unsafe              | expected tree               | PY1           | S      | 1        |
| `P-27` | PYGOOGLE-X2 `lambda`                        | `map_to_comprehension`         | unsafe              | expected tree               | PY2           | M      | 2        |
| `P-28` | PYPEP8-E731 `lambda`                        | `lambda_to_def`                | unsafe              | parse, `FunctionDef` shape  | PY7           | M      | 2        |
| `P-29` | PYGOOGLE-F5 `mutable`                       | `none_default`                 | unsafe              | parse, expected signature   | PY2, PY7      | M      | 2        |
| `P-30` | PYGOOGLE-T2 `optional`                      | `explicit_optional`            | unsafe              | expected tree               | PY2, PY5, PY6 | S      | 1        |
| `P-31` | PYGOOGLE-T1 `annotations` (return part)     | `annotate_none_return`         | unsafe              | expected tree               | PY1           | S      | 2        |
| `P-32` | PYPEP8-P1005 `returns`                      | `explicit_return_none`         | unsafe              | expected tree               | PY1           | M      | 2        |
| `P-33` | PYPEP8-P1007 `ordering`                     | `add_total_ordering`           | unsafe              | expected tree               | PY6           | S      | 3        |
| `P-34` | PYPEP8-P1004 `base`                         | `exception_base`               | unsafe              | expected tree               | PY1           | S      | 3        |
| `P-35` | PYGOOGLE-Q1 `plus`                          | `plus_to_fstring`              | unsafe, review item | expected tree               | PY2           | M      | 2        |
| `P-36` | PYGOOGLE-Q5 `pattern`                       | `logging_args`                 | unsafe              | expected tree               | PY2           | M      | 2        |
| `P-37` | PYGOOGLE-M1 `guard`                         | `wrap_main_guard`              | unsafe              | tree equal but the new `If` | PY7           | M      | 3        |

- P-21: `except:` becomes `except BaseException:`, same semantics; pep8 only (in google, E1 `broad` would report the new
  handler); authors usually want `Exception`, so it stays to review (FIXES-14).
- P-22: `x is True` becomes `x`; `x is False` and `x is not True` become `not x`; it changes meaning for truthy non-bool
  values, as the E712 fix does.
- P-23: `type(a) == type(b)` becomes `type(a) is type(b)` and `!=` becomes `is not`; never `isinstance` (subclass
  semantics); skips chained comparisons.
- P-24: `if len(x):` becomes `if x:`; `not len(x)` and `len(x) == 0` become `not x`; `len(x) > 0` and `!= 0` become `x`;
  wrong for numpy arrays and pandas objects; skips an argument that is a call; parenthesises low-precedence operands.
- P-25: `x[:3] == "abc"` becomes `x.startswith("abc")` and `x[-3:] == "abc"` becomes `x.endswith(...)` (`!=` gives
  `not`); only when the bound equals `len(literal)` and the literal is a str or bytes; it breaks lists and tuples.
- P-26: `for k in d.keys():` becomes `for k in d:` and `for line in f.readlines():` becomes `for line in f:`,
  comprehensions too; mutating `d` in the loop now raises; a non-dict `.keys()` or a lazy file changes behaviour.
- P-27: `list(map(lambda x: e, xs))` becomes `[e for x in xs]`, a bare `map` becomes a generator, `filter` gets an `if`;
  skips lambdas with several or default parameters, several iterables, and a `map` result consumed twice; laziness
  changes for `list(...)`.
- P-28: `f = lambda x: e` becomes `def f(x):` with `return e`, keeping the indentation; skips annotated, multiple,
  attribute or subscript targets, and class bodies whose name is used as a default; a public module-level `def` would
  get P801, so it chains `docstring_template` or fixes only private or nested names; `f.__name__` changes.
- P-29: `def f(a=[])` becomes `a=None` plus `if a is None:` then `a = []` after the docstring, and the annotation
  becomes `T | None` as T2 wants; code relying on the shared default changes; skips lambdas.
- P-30: `x: int = None` becomes `x: int | None = None` (3.10 or later, or `from __future__ import annotations`), else
  `Optional[int]` with `from typing import Optional`; string annotations are edited inside the string.
- P-31: adds `-> None` to a function with no `return <value>`, not a generator, not abstract; only when the return is
  the only missing annotation; skips `@abstractmethod` and bodies that are `...` or `raise NotImplementedError`.
- P-32: `return` becomes `return None`, and `return None` is appended when the end of the function is reachable
  (`_terminates` in `primitives/code.py`); skips `try` / `finally` with returns and generators.
- P-33: adds `@functools.total_ordering` and `import functools`; only when `__eq__` and exactly one of `__lt__`,
  `__le__`, `__gt__`, `__ge__` are defined; the import MUST NOT create P201 or E402 findings.
- P-34: `class E(BaseException)` becomes `class E(Exception)`; it changes which handlers catch it.
- P-35: `"a" + x + "b"` becomes `f"a{x}b"` and `"a" + str(x)` becomes `f"a{x}"`; a non-str `x` used to raise `TypeError`
  and now formats; escapes `{` and `}`; skips bytes, mixed quotes that need nested quotes before 3.12, and a `%` already
  in the literals.
- P-36: `log.info("x %s" % y)` and `log.info(f"x {y}")` become `log.info("x %s", y)`; skips `%` with a mapping, a tuple
  built elsewhere, format specs with no `%` form (`{x!r:>10}`), and `{{`; a literal `%` of an f-string becomes `%%`.
- P-37: wraps the trailing top-level executable statements (after the last def or class) in
  `if __name__ == "__main__":`; only trailing calls and expressions; skips modules with executable code between
  definitions and module-level assignments used by other modules.

Imports:

| ID     | Rules and checks                                     | Fixer                 | Safety | Proof                     | Needs    | Effort | Priority |
|--------|------------------------------------------------------|-----------------------|--------|---------------------------|----------|--------|----------|
| `P-38` | PYPEP8-P1101 `all`                                   | `insert_dunder_all`   | unsafe | parse, one new `Assign`   | PY6      | S      | 3        |
| `P-39` | PYPEP8-P203 `placement`                              | `move_module_dunders` | unsafe | statement multiset, order | PY6      | S      | 3        |
| `P-40` | PYPEP8-P201 `order`; PYGOOGLE-I5 `order`, I6 `order` | `sort_imports`        | unsafe | import multiset           | PY5, PY6 | L      | 1        |
| `P-41` | PYGOOGLE-I3 `relative`                               | `absolute_import`     | unsafe | expected tree             | PY5      | M      | 2        |
| `P-42` | PYGOOGLE-I1 `module`                                 | `import_module`       | unsafe | alpha-style               | PY3, PY6 | L      | 3        |
| `P-43` | PYPEP8-E402 `late`; PYGOOGLE-I7 `late`               | `hoist_import`        | unsafe | statement multiset        | PY5, PY6 | M      | 3        |

- P-38: inserts `__all__ = ["a", "b"]` (the public names the module defines, sorted) after the module docstring and
  before the imports; it changes `from m import *` for names absent from the list; respects P203 placement and line
  length (one name per line plus a trailing comma when long).
- P-39: moves `__all__`, `__version__`... above the imports, below the docstring and `from __future__`; skips a dunder
  whose value uses an imported name; keeps the comments attached above each moved line.
- P-40: reorders the top-of-file import block into groups (future, stdlib, third party, first party), sorted inside each
  group as the check sorts (`import_key`), one blank line between groups; stops the block at any non-import statement;
  keeps comments attached to the import below them; skips `try` and `if` imports.
- P-41: `from . import x` and `from ..a import b` become `from pkg.sub import x`, the package path coming from the file
  path and the `__init__.py` chain under `context.root`; skips namespace packages, files outside a package and an
  in-memory project (`root == "."`).
- P-42: `from a.b import f` becomes `from a import b`, and each use of `f` becomes `b.f`; skips collisions with an
  existing `b`, a shadowed `f`, uses inside strings (`__all__`) and re-exports; exempt modules are already skipped.
- P-43: moves a late module-level import into the import block, only when every statement before it is a docstring, a
  dunder, a `__future__` import, an import or a literal constant; never after `sys.path` changes, `if`, `try`, or code
  with side effects.

Renames:

| ID     | Rules and checks                                                                               | Fixer                          | Safety | Proof          | Needs        | Effort | Priority |
|--------|------------------------------------------------------------------------------------------------|--------------------------------|--------|----------------|--------------|--------|----------|
| `P-44` | PYPEP8-N806 `lowercase`, N804 `cls`, N805 `self`; PYGOOGLE-N4 `local`                          | `rename_local`                 | unsafe | alpha          | PY3          | M      | 1        |
| `P-45` | PYPEP8-N803 `lowercase`, N816 `mixed_case`; PYGOOGLE-N4 `argument`, `global`, N8 `mangled`     | `rename_local` (in-file tiers) | unsafe | alpha          | PY3          | M      | 2        |
| `P-46` | PYPEP8-N801, N802, N808, N815, N818, P901; PYGOOGLE-N2, N3, N5, E4, N4 `class` (private names) | `rename_symbol` (in-file)      | unsafe | alpha          | PY3          | L      | 3        |
| `P-47` | Same checks as P-46, public names                                                              | `rename_symbol` (project)      | unsafe | alpha per file | PY3, PY4, C6 | L      | 3        |

- P-44: renames a function-scope binding and every use in that scope and its nested closures (`localVar` becomes
  `local_var`; the first argument becomes `self` or `cls`); refuses on collision with a visible name (including used
  builtins), when the scope uses `locals()`, `vars()`, `eval`, `exec`, or `nonlocal` / `global` of the name; f-string
  fields are in the AST; positional or keyword use of `self` and `cls` is never external.
- P-45: arguments are renamed in the function and in every keyword call of the file; mangled `__x` becomes `_x` in the
  class body and in `self.__x` and `cls.__x`; globals are renamed module-wide; only when the name cannot be seen
  elsewhere (private or nested function, positional-only argument, private global or one excluded by `__all__`); mangled
  names can collide in subclasses. Since 3.7.0 (plan 31, FIXQ-04), a parameter of a public module-level function is
  renamed with the keyword arguments of its calls in every file (`symbols.plan_argument_rename`).
- P-46: case conversion to the target style (`foo_bar` becomes `FooBar`, `myFunc` becomes `my_func`, `max_size` becomes
  `MAX_SIZE`, `Bad` becomes `BadError`), and for N808 the `TypeVar("name")` argument too; in-file for private names
  only; class-scope names cover only `self.`, `cls.` and `ClassName.` uses in the file (attribute access cannot be
  resolved without types).
- P-47: the same rename in every project file that imports the name (C6); public API names (re-exports, `__all__`,
  string references, `getattr`, external users) stay unknowable (FIXES-16).

### 7.3 Gaps in existing fixers

| ID     | Fixer                                                | Safety | Needs     | Priority |
|--------|------------------------------------------------------|--------|-----------|----------|
| `P-48` | `triple_double_quotes` (content ending with `"`)     | safe   | -         | 2        |
| `P-49` | `docstring_template` (misspelt `Args:` entry)        | unsafe | D-09, PY8 | 3        |
| `P-50` | `docstring_template` (generator with `Returns:`)     | unsafe | PY8       | 2        |
| `P-51` | `docstring_template` (body on the header line)       | unsafe | P-01, PY7 | 2        |
| `P-52` | `docstring_template` (docstring holding a backslash) | unsafe | -         | 2        |

- P-48: `'''say "hi"'''` is left; escape the final quote (`"""say "hi\""""` gives the same tree); one-quote content
  ending with `\` stays refused.
- P-49: with exactly one unknown name, one missing parameter and a small edit distance, rename the entry instead of
  refusing.
- P-50: a generator that documents `Returns:` is refused for PYGOOGLE-D9; rename the header to `Yields:` (code_dump).
- P-51: `def one(value: int) -> int: return value` leaves D6 and D103; once P-01 exists the next pass inserts the
  template, or the template splits the body itself.
- P-52: `"\\" in raw` refuses every docstring holding a backslash; allow it when the insertion holds no backslash and
  the docstring is not raw-sensitive (code_dump guards the result).

## 8. C++ fixes

Fixer kinds are qualified as `cpp:<kind>`. Every unsafe fixer proves its edit with `_proven` (CPP2) and its check count
MUST decrease.

### 8.1 Safe

| ID     | Rules and checks          | Fixer              | Safety | Proof          | Needs | Effort | Priority |
|--------|---------------------------|--------------------|--------|----------------|-------|--------|----------|
| `C-01` | CPPCORE-NL20 `statements` | `split_statements` | safe   | `same_program` | C3    | S      | 1        |

- C-01: inserts a line break and the indentation of the first statement before each extra statement on the line; skips a
  statement inside a one-line block `{ a; b; }` (it would add NL17 brace findings, unless the `code_after_open` and
  `close_not_first` edits of `brace_placement_issues` come with it) and lines in macro bodies.

### 8.2 Unsafe

Code and declarations:

| ID     | Rules and checks                                                 | Fixer                         | Safety          | Proof                               | Needs      | Effort | Priority |
|--------|------------------------------------------------------------------|-------------------------------|-----------------|-------------------------------------|------------|--------|----------|
| `C-02` | CPPCORE-ES47 `zero`; CPPGOOGLE-X8 `zero`                         | `use_nullptr` (extended)      | unsafe          | `health`, token is `0`              | -          | S      | 1        |
| `C-03` | CPPCORE-C128 `specifiers`; CPPGOOGLE-C4 `specifiers`             | `virtual_specifiers`          | unsafe          | tokens minus the removed ones       | CPP2       | S      | 1        |
| `C-04` | CPPCORE-C128 `missing_override`; CPPGOOGLE-C4 `missing_override` | `virtual_specifiers`          | unsafe          | `health`, both counts               | -          | M      | 1        |
| `C-05` | CPPCORE-C46 `implicit`; CPPGOOGLE-C1 `implicit`                  | `add_explicit`                | unsafe          | `health`                            | CPP4       | S      | 1        |
| `C-06` | CPPCORE-ES49 `cast`; CPPGOOGLE-X3 `cast`                         | `named_cast`                  | unsafe          | `health`, same tree but the cast    | -          | M      | 1        |
| `C-07` | CPPGOOGLE-X16 `typedef`                                          | `typedef_to_using`            | unsafe          | token multiset, `alias_declaration` | CPP2, CPP4 | M      | 1        |
| `C-08` | CPPCORE-NL21 `names`; CPPGOOGLE-L7 `pointer_in_multi`            | `split_declaration`           | unsafe          | N declarations, same parts          | C3, CPP4   | M      | 1        |
| `C-09` | CPPCORE-ES87 `comparison`                                        | `simplify_condition`          | unsafe          | `health`                            | -          | S      | 1        |
| `C-10` | CPPGOOGLE-L8 `word`                                              | `punctuation_operator`        | safe with proof | alternative tokens                  | CPP2       | S      | 1        |
| `C-11` | CPPGOOGLE-L9 `parentheses`                                       | `return_parentheses`          | unsafe          | same subtree                        | CPP2       | S      | 1        |
| `C-12` | CPPGOOGLE-L15 `radix`                                            | `float_literal`               | safe with proof | same literal value                  | CPP2       | S      | 1        |
| `C-13` | CPPCORE-NL11 `digits`                                            | `digit_separators`            | safe with proof | same literal value                  | C5, CPP2   | S      | 2        |
| `C-14` | CPPCORE-ENUM8 `consecutive`                                      | `drop_enum_values`            | unsafe          | enumerator values equal             | CPP2       | S      | 2        |
| `C-15` | CPPCORE-C47 `order`                                              | `order_initializers`          | unsafe          | permutation of initialisers         | CPP2       | M      | 2        |
| `C-16` | CPPCORE-ES23 `empty_parens`                                      | `vexing_parse`                | unsafe          | `health`                            | -          | S      | 2        |
| `C-17` | CPPCORE-ES20 `uninitialized`; CPPGOOGLE-S9 `initialized`         | `value_initialize`            | unsafe          | `health`                            | CPP4       | S      | 2        |
| `C-18` | CPPCORE-C48 `uninitialized`                                      | `default_member_initializer`  | unsafe          | `health`                            | CPP4       | S      | 2        |
| `C-19` | CPPCORE-C8, CPPGOOGLE-C2 `non_public_member`                     | `struct_to_class`             | unsafe          | same members and access             | C5, CPP3   | M      | 2        |
| `C-20` | CPPGOOGLE-F3 `trailing`                                          | `leading_return_type`         | unsafe          | `health`                            | CPP4       | S      | 2        |
| `C-21` | CPPCORE-R22 `shared_from_new`, R23 `unique_from_new`             | `make_smart_pointer`          | unsafe          | `health`                            | C5, CPP5   | M      | 2        |
| `C-22` | CPPCORE-SF2 `definitions`                                        | `make_inline`                 | unsafe          | `health`                            | C5, CPP4   | S      | 2        |
| `C-23` | CPPGOOGLE-X14 `default`                                          | `add_default_case`            | unsafe          | `health`                            | -          | S      | 2        |
| `C-24` | CPPCORE-ES78 `fallthrough`; CPPGOOGLE-X14 `fallthrough`          | `mark_fallthrough`            | unsafe          | `health`                            | C5         | S      | 3        |
| `C-25` | CPPCORE-C35 `destructor`                                         | `virtual_destructor`          | unsafe          | `health`                            | -          | S      | 3        |
| `C-26` | CPPGOOGLE-S8 `constinit`                                         | `add_constinit`               | unsafe          | `health`                            | C5, CPP4   | S      | 3        |
| `C-27` | CPPCORE-C49 `assignment`                                         | `member_initializer_list`     | unsafe          | `health`, no C47 finding            | CPP1       | M      | 3        |
| `C-28` | CPPCORE-C45 `constants_only`                                     | `default_member_initializers` | unsafe          | `health`                            | -          | M      | 3        |
| `C-29` | CPPCORE-SF22 `static`                                            | `unnamed_namespace`           | unsafe          | same names, internal linkage        | -          | M      | 3        |
| `C-30` | CPPCORE-ES71 `index_loop`                                        | `range_for`                   | unsafe          | every use of `i` was `v[i]`         | CPP1       | L      | 3        |
| `C-31` | CPPCORE-F16 `by_value`                                           | `const_reference_parameter`   | unsafe          | `health`                            | C6         | M      | 3        |

- C-02: `int* p = 0;` becomes `int* p = nullptr;` for the `0` node that `NullPointer._zeros` reports (pointer
  initialiser, `=`, `==`, `!=` with a known pointer, `return 0` of a pointer function); the token is exactly `0` (not
  `0L`, `'\0'`, `0x0`); the heuristic `pointers` set can match a non-pointer of the same name in another scope (compile
  error, not silent); skips `0` in a directive or a macro body.
- C-03: `virtual ... override` drops `virtual`, `override final` drops `override`, `virtual override final` keeps
  `final`, and the space after the dropped keyword goes too (L12); skips `virtual ... final` with no `override` and
  specifiers from a macro.
- C-04: inserts ` override` after the declarator (after cv and ref qualifiers, `noexcept(...)`, a trailing return type,
  attributes), before `= 0`, `= default`, `{`, `;`, `try`, and drops a leading `virtual`; the base match is heuristic (a
  wrong match is a compile error); skips constructors and declarations split by a macro or a directive; `~D() override`
  is allowed.
- C-05: inserts `explicit ` before the first decl-specifier of the in-class constructor declaration (after `[[...]]` and
  `template<...>`), and before `operator T()` for CPPGOOGLE-C1; callers relying on the implicit conversion stop
  compiling (never silent); skips out-of-class definitions, copy and move constructors and `initializer_list`
  constructors.
- C-06: `(T)expr` and `int(x)` become `static_cast<T>(expr)`, the operand wrapped in parentheses; a cast that needed
  `const_cast`, `reinterpret_cast` or a private base fails to compile (never silent); skips `(void)x` with
  `allow_void_cast`, casts in macro bodies and directives, and a `T` that is a function type or holds `(`.
- C-07: `typedef A B;` becomes `using B = A;`, a function pointer typedef becomes `using F = void (*)(int);`; skips
  several declarators, `typedef struct {...} X;`, typedefs inside `extern "C"`, and a typedef split by a directive.
- C-08: `int a, *b = f();` becomes `int a;` and `int* b = f();` on two lines, specifiers repeated, layout of
  `cpp:declarator_layout` (no new NL18 finding); skips a `for` init-statement, a specifier that defines a class or an
  enum, structured bindings, `auto`, declarations in a macro or split by a directive; initialisers keep their order.
- C-09: `x == true`, `x != false`, `p != nullptr` become `x`; `x == false`, `p == nullptr` become `!x` (`!(expr)` for a
  non-primary operand); for an `int`, `x == true` means `x == 1` while `x` means `x != 0`, which the documentation MUST
  say; skips `x` from a macro and an operand with side effects written twice.
- C-10: `and` becomes `&&`, `or` becomes `||`, `not` becomes `!`, `bitand`, `bitor`, `xor`, `compl`, `and_eq`, `or_eq`,
  `xor_eq`, `not_eq` their punctuators; removes the space after `not ` and `compl ` (L12); skips a word in a stringified
  macro argument (`#x`) or in `#if` of a header shared with C.
- C-11: `return (x);` becomes `return x;` for the node kinds of the check; skips a `decltype(auto)` function (the
  parentheses return a reference); keeps one space after `return`.
- C-12: `1.` becomes `1.0`, `.5f` becomes `0.5f`, `1.e3` becomes `1.0e3`; skips hex floats, user-defined literal
  suffixes (`1._km`) and literals made by token pasting.
- C-13: `1000000` becomes `1'000'000`, groups of 3 for decimal and 4 for hex and binary, octal skipped; needs the
  project standard >= 14 (C5); skips literals in `#if` of headers shared with C, user-defined suffixes, and groups only
  the integer part of floats with an exponent.
- C-14: `{ kA = 0, kB = 1, kC = 2 }` becomes `{ kA = 0, kB, kC }` (values compared with `classes.py:integer_value`);
  skips non-literal values, values using another enumerator, values from a macro.
- C-15: reorders the mem-initialisers to the declaration order (bases first, in base order); members are always
  initialised in declaration order, so the meaning is kept; skips comments or directives between items, delegating
  constructors, pack expansions, initialisers from a macro; keeps the separator layout.
- C-16: `Widget w();` becomes `Widget w{};`; skips when `w` is called later in the block (a real function use stops
  compiling).
- C-17: `int a;` becomes `int a{};`; indeterminate values become zero; skips arrays, `auto`, structured bindings,
  `range_for`; for Google S9 it meets only the letter of the rule (declare at first use), which the documentation says.
- C-18: adds `{}` to the uninitialised member declaration; skips references, const members, bit-fields before C++20,
  union members, and members whose type may have no default constructor.
- C-19: `struct` becomes `class`, ` public:` (Google: 1-space offset) is inserted after `{` when members precede the
  first access specifier, and `public ` is added to bases without access; forward declarations in other files would
  mismatch: renamed in the same file, skipped when the index shows others (CPP3); skips structs in `extern "C"`,
  anonymous structs and structs in a macro.
- C-20: `auto Add(int x, int y) -> int {` becomes `int Add(int x, int y) {`; skips return types holding `(` or `[`, a
  parameter name, or a member type of the enclosing class out of class; skips lambdas; keeps the attributes.
- C-21: `std::unique_ptr<T> p(new T(a));` becomes `auto p = std::make_unique<T>(a);` (or keeps the declared type),
  `std::shared_ptr<T>(new T)` becomes `std::make_shared<T>()`, with `<memory>` added when missing (CPP5); skips custom
  deleters, `new T[n]`, `new T{...}`, private constructors and `make_unique` below C++14 (C5); `make_shared` changes the
  allocation.
- C-22: adds `inline ` before a non-inline function or namespace-scope object definition in a header; inline variables
  need C++17 (C5); skips `extern "C"` blocks of headers shared with C; the documentation says it chooses the `inline`
  reading of the rule.
- C-23: inserts `default:` and `break;` at the case label indentation (Google `case_indent`) before the closing brace;
  skips a switch on a known project enum (a `default` silences `-Wswitch`) and a switch whose last case falls through.
- C-24: inserts `[[fallthrough]];` at the end of the case that falls into the next label; the finding may be a missing
  `break`, so the documentation says to review each one; needs C++17 (C5).
- C-25: adds `virtual ` to an existing public non-virtual destructor of a class with virtual functions; it adds a vtable
  if the class had none (ABI); never declares a missing destructor.
- C-26: adds `constinit ` before a namespace or class-scope `thread_local` variable; dynamic initialisers stop
  compiling; needs C++20 (C5); skips when a `constinit_macros` macro is in use in the project.
- C-27: moves leading `member = expr;` statements of a constructor body into the mem-initialiser list, in declaration
  order; only leading unconditional assignments whose right side uses parameters and literals; skips members already in
  the list, `this->` aliasing and assignments after a call.
- C-28: moves the constant initialisers of a default constructor to the member declarations and makes the constructor
  `= default` (or removes it when not user-visible); removal changes triviality and `noexcept`; skips `explicit`,
  `constexpr` and out-of-class constructors.
- C-29: moves `static` namespace-scope functions and variables of a `.cpp` into an unnamed namespace and drops `static`;
  skips headers and items between directives; keeps the declaration order.
- C-30: `for (size_t i = 0; i < v.size(); ++i)` with only `v[i]` uses becomes `for (auto& item : v)`; skips `i` used
  otherwise, `v` changed in the body, proxy element types (`vector<bool>`), and names that clash.
- C-31: `std::string s` becomes `const std::string& s` in the definition and every declaration; the body may modify `s`
  (compile error) or alias it with a global (silent change); declarations in other files need C6; skips virtual
  functions.

Includes, comments and renames:

| ID     | Rules and checks                                                 | Fixer                     | Safety | Proof                         | Needs          | Effort | Priority |
|--------|------------------------------------------------------------------|---------------------------|--------|-------------------------------|----------------|--------|----------|
| `C-32` | CPPCORE-SF12 `form`; CPPGOOGLE-H5 `angled_project_header`        | `include_form`            | unsafe | same `resolve_include` target | C5             | S      | 2        |
| `C-33` | CPPGOOGLE-H5 `relative_path`                                     | `include_form`            | unsafe | same `resolve_include` target | C5             | M      | 2        |
| `C-34` | CPPCORE-SF5 `own_header`                                         | `include_own_header`      | unsafe | `health`, H4 order            | C5, CPP5       | S      | 2        |
| `C-35` | CPPGOOGLE-X7 `undef`                                             | `add_undef`               | unsafe | no use after the line         | CPP1           | S      | 2        |
| `C-36` | CPPCORE-SF4 `late_include`                                       | `move_include`            | unsafe | `health`                      | CPP5           | M      | 3        |
| `C-37` | CPPGOOGLE-L1 `length` (comment lines)                            | `wrap_comment`            | unsafe | `same_code`                   | C4             | M      | 2        |
| `C-38` | CPPCORE-NL10, CPPGOOGLE-N3 block-scope checks                    | `rename` (local)          | unsafe | references bound as before    | CPP1, CPP6     | M      | 1        |
| `C-39` | CPPCORE-NL10, NL17B, NL9 `non_macros`, ENUM5; CPPGOOGLE-N2 to N6 | `rename` (file)           | unsafe | references bound as before    | C5, CPP3, CPP6 | L      | 2        |
| `C-40` | Same checks as C-39, names used by other files                   | `rename` (project)        | unsafe | references per file           | C6, CPP3, CPP6 | L      | 2        |
| `C-41` | CPPCORE-NL9 `macros`; CPPGOOGLE-N7 `macros`                      | `rename` (macro)          | unsafe | every token after `#define`   | CPP3, CPP6     | M      | 2        |
| `C-42` | CPPCORE-NL5 `hungarian`                                          | `rename` (prefix removal) | unsafe | references bound as before    | CPP1, CPP6     | M      | 3        |

- C-32: `<dir/x.h>` becomes `"dir/x.h"` for a project header and `"x.h"` becomes `<x.h>` when the target is not relative
  to the including file; search-path order differs between the forms (heuristic); skips unresolved targets and includes
  built by macros.
- C-33: `#include "../util/x.h"` becomes `#include "util/x.h"` (path from the project source directory) only when the
  new path resolves to the same file; skips when several project files match.
- C-34: inserts `#include "<own header>"` as the first include; the header may declare conflicting names; skips files
  whose first lines are directives other than includes.
- C-35: inserts `#undef NAME` after the last use of the macro in the `.cc` file (end of file when the last use is in a
  function); skips macros expanded by macros defined later, macros used in a later included file, and a last use inside
  a conditional block.
- C-36: moves a late `#include` into the first include block; skips when a `#define` or a conditional block lies between
  the two positions.
- C-37: rewraps a `//` comment past the limit into several `//` lines at the same indentation, as the unsafe fallback
  (C4) of a safe check; skips comments holding a URL, code examples and trailing comments after code.
- C-38: renames a block-scope entity (CPPCORE-NL10 `variables`, `parameters`, `constants`, `template_parameters`;
  CPPGOOGLE-N3 `variables`, `local_constants`, `parameters`, `template_parameters`) at its declaration and every use in
  its scope (body, lambda captures, template parameter list); skips a new name that exists in the scope or an enclosing
  scope, a name used in a macro body or a `#` stringification; designated initialisers and same-spelled members are not
  references; parameter names of other declarations need no update.
- C-39: renames a type, function, member, enumerator, namespace or global constant (N3 `class_members` adds the `_`
  suffix) only when it has internal linkage, or is in a `.cc` and the index proves no other file names it; member names
  need member-access resolution (`obj.name`, `this->name`, out-of-class definitions); skips overloads (all or none),
  virtual overrides of bases outside the project, names the language or libraries need (`main`, `begin`, `end`, `size`,
  `operator`, `swap`), template-dependent calls, Google `allow_names` and `allow_accessors`.
- C-40: the C-39 rename across files as one multi-file fix (C6), never when the index cannot list every reference.
- C-41: renames a macro to `UPPER_SNAKE` or adds the project `prefix` (N7) on every token after its `#define` up to its
  `#undef`; file mode only for macros defined in a `.cc`; macros of a header wait for C6 (M5); skips macros tested but
  never defined (`-DNAME` build flags).
- C-42: drops the type prefix matched by `hungarian_pattern` (`iCount` becomes `count`) and applies the style of the
  set; skips a stripped name that clashes or becomes a keyword (`strNew` to `new`); same scope limits as C-38 to C-40.

### 8.3 Gaps in existing fixers

| ID     | Fixer                                                                   | Safety | Needs    | Priority |
|--------|-------------------------------------------------------------------------|--------|----------|----------|
| `C-43` | `strip_trailing_whitespace` on CPPGOOGLE-L13 (comments)                 | safe   | -        | 1        |
| `C-44` | `cpp:reindent` (tab in a comment or a string)                           | unsafe | C4, CPP2 | 2        |
| `C-45` | `cpp:move_const` (`volatile`)                                           | unsafe | CPP4     | 2        |
| `C-46` | `cpp:remove_void_parameter` (newline, comment)                          | unsafe | -        | 2        |
| `C-47` | `cpp:use_preincrement` (comma operator)                                 | unsafe | -        | 2        |
| `C-48` | `cpp:add_include_guard` (config default, `#if !defined`, `pragma_once`) | unsafe | -        | 2        |
| `C-49` | `cpp:sort_includes` (groups differ from the primitive)                  | unsafe | C5       | 2        |
| `C-50` | `cpp:place_braces` (comment before the brace)                           | unsafe | C4       | 2        |
| `C-51` | `cpp:namespace_comment` (no own proof)                                  | unsafe | CPP2     | 2        |
| `C-52` | All fixers (`fixers/common.py:analysed` at the default standard)        | -      | C5       | 1        |

- C-43: trailing spaces or tabs at the end of a `//` comment or a `/* */` line are rejected (`CppVerifier.layout_tokens`
  compares comment text exactly); compare comments with the trailing whitespace of each line stripped, as
  `verify.py:whitespace_only` does for C.
- C-44: tabs inside a comment become spaces (`same_code`), and a tab inside a non-raw string becomes `\t` (same literal
  value), both as unsafe fallbacks of the safe CPPGOOGLE-L3 check.
- C-45: `int volatile b;` (reported by NL26 through `_east_const`) is not changed; look for the token the diagnostic
  points at and move both cv-qualifiers in one fix (`int const volatile x`).
- C-46: `int f(` newline `void);` and `int g(void /* nothing */);` are refused; accept `newline` tokens, and for
  comments remove `void` only (`g(/* nothing */)`).
- C-47: `for (...; ...; i++, j++)` keeps both findings; use `primitives/expressions.py:_value_unused` (made public) in
  the fixer.
- C-48: a header starting with a configuration default (`#ifndef BUFFER_SIZE` / `#define BUFFER_SIZE 64` / `#endif`) is
  taken as a guard, `#if !defined(OLD_H)` guards are not renamed, and `style = pragma_once` never gets a `#pragma once`;
  decide the guard with `facts.py:guard_of`, rename the operand of `#if !defined(X)`, add a `#pragma once` mode.
- C-49: on `foo_test.cc` with `"foo.h"`, `<GL/gl.h>` and an unresolved quoted header all 4 fixes are rejected, because
  `fixers/tokens.py:_include_group` differs from `primitives/expressions.py:_include_group` (test suffixes, angled `.h`,
  unresolved quoted headers); call the primitive's function with the project resolution, keep a comment attached to the
  include below it, and sort the includes around conditional blocks as one sequence.
- C-50: `void f()  // note` newline `{` gets no edit; move the comment after the brace (`void f() {  // note`), proven
  by `same_code`, as an unsafe fallback (C4).
- C-51: applies the primitive edit without its own proof; run it through the shared `_proven` (CPP2).
- C-52: standard-dependent lexing (digit separators, `char8_t`, `co_*`) can differ between the check and the fix;
  analyse with the project's `[addon:cpp] standard` (C5).

`cpp:fix_spacing` is D-02.

## 9. TypeScript fixes

Fixer kinds are qualified as `typescript:<kind>`. Safe means applied by `--fix` and proven by `TypeScriptVerifier`
(whitespace or tree proof). Every unsafe fix runs its proof inside the fixer (`comments_proof` for comments,
`bindings_proof` or `span_proof` for code) and proposes nothing when it fails.

### 9.1 Safe

| ID     | Rules and checks           | Fixer                          | Safety          | Proof                      | Needs | Effort | Priority |
|--------|----------------------------|--------------------------------|-----------------|----------------------------|-------|--------|----------|
| `T-01` | TSGOOGLE-B2 `whitespace`   | `normalize_whitespace`         | safe            | whitespace, tree (strings) | -     | S      | 1        |
| `T-02` | TSGOOGLE-J2 `indent`       | `reindent_comment`             | safe            | whitespace, tree (JSDoc)   | -     | S      | 1        |
| `T-03` | TSGOOGLE-K17 `default`     | `add_switch_default`           | safe with proof | tree                       | TS3   | S      | 1        |
| `T-04` | TSGOOGLE-P5 `leading_zero` | `number_prefix` (extended)     | safe            | tree                       | -     | S      | 2        |
| `T-05` | TSGOOGLE-B4 `legacy_octal` | `normalize_escapes` (extended) | safe            | tree                       | -     | S      | 2        |
| `T-06` | TSGOOGLE-B5 `printable`    | `normalize_escapes` (extended) | safe            | tree                       | TS3   | S      | 2        |
| `T-07` | TSGOOGLE-P2 `continuation` | `join_continuations`           | safe            | tree                       | -     | S      | 2        |
| `T-08` | TSGOOGLE-S22 `module`      | `namespace_keyword`            | safe with proof | tree                       | TS3   | S      | 2        |
| `T-09` | TSGOOGLE-C23 `name`        | `property_keys`                | safe with proof | tree                       | TS3   | S      | 3        |

- T-01: tab, NBSP, U+2000 to U+200A, U+3000 and other non-ASCII whitespace become ASCII spaces in code (a leading tab
  becomes 2 spaces, or the `[addon:typescript] indent` width), and their escape (`\t`, `\u00a0`) inside a string or
  untagged template; fixes every character of the line, not only the first one reported; skips comments (offered as an
  unsafe `comments_proof` variant), JSX text, tagged templates and regex literals.
- T-02: sets the leading whitespace of an own-line comment to the indentation of the next code line (the previous one at
  a block end), shifting JSDoc continuation lines by the same delta; skips multi-line plain `/* */` comments, comments
  inside JSX and trailing comments.
- T-03: appends an empty `default:` group before the closing `}` at case indentation; never when a `default` exists
  anywhere (that is K18); an empty last group cannot fall through (K19 stays quiet); skips comments inside the empty `}`
  line.
- T-04: `010` becomes `0o10`; `08`, `09`, `08.5` lose their leading zeros; `00` becomes `0`; keeps numeric separators;
  skips BigInt and tokens in error regions.
- T-05: octal escapes `\0` to `\377` become the special escape when one exists (`\012` to `\n`), else `\xHH`; `\8` and
  `\9` become `8` and `9`; `\0` not followed by a digit stays; skips tagged templates.
- T-06: `\xe9`, `\u{1F600}` and similar become the character itself; refuses combining marks (Mn, Me), format characters
  (Cf, bidi controls), variation selectors and what TSGOOGLE-B6 treats as non-printable, files with a B1 encoding
  finding, and surrogate pairs until TS3 cooks UTF-16 pairs.
- T-07: removes the backslash and the line break of a line continuation inside a string or untagged template; skips
  tagged templates; no column rule exists, so no new finding.
- T-08: `module Foo {` becomes `namespace Foo {` (also `declare module Foo`); never for a string name
  (`declare module 'x'`) or `declare global`; TSGOOGLE-S20 already reports both spellings.
- T-09: `'foo'() {}`, `'foo' = 1` and `['foo']()` become `foo` when the key is a valid IdentifierName; skips invalid
  identifiers (`'a-b'`, `'1'`), non-string computed keys, `'constructor'` and private names.

### 9.2 Renames

All renames use TS1 and prove their edit with `bindings_proof` (TS2). File-local renames come first; exported names wait
for C6.

| ID     | Rules and checks                                                                    | Fixer                  | Safety | Proof                               | Needs            | Effort | Priority |
|--------|-------------------------------------------------------------------------------------|------------------------|--------|-------------------------------------|------------------|--------|----------|
| `T-10` | TSCORE-N6, N4; TSGOOGLE-N12, N14, N4, N18, N17, N15, N19, N9, N10, F14 (file-local) | `rename`               | unsafe | `bindings_proof`                    | TS1, TS2, TS9    | M      | 1        |
| `T-11` | TSCORE-N1, N2; TSGOOGLE-N11, N5; exported names of T-10                             | `rename` (project)     | unsafe | `bindings_proof` per file           | C5, C6, TS1, TS2 | L      | 2        |
| `T-12` | TSGOOGLE-N13 `member`; TSCORE-N3 `member`                                           | `rename` (enum member) | unsafe | `bindings_proof` on member accesses | TS1, TS2         | M      | 2        |
| `T-13` | TSCORE-N7, N5; TSGOOGLE-N3, N12 (members), N14 `nested_static_fields`               | `rename` (member)      | unsafe | class-body rewrite                  | TS1              | M      | 2        |

- T-10: renames the binding and every reference of the file to the expected case (`lower_camel`, `upper_camel`,
  `constant_case` from the check `style`), for TSCORE-N6 `locals`, `parameters`, N4 `function`; TSGOOGLE-N12 `locals`,
  `parameters`, `functions`, `constants`, `module_variables`, N14 `locals`, `parameters`, N4 `parameter` (drops `opt_`),
  N18 `suffix`, N17 `parameters`, `locals`, `module_variables` (adds or drops the leading `_`), N15 `type_parameter`,
  N19 `alias`, N9 `capitals` (`loadHTTPURL` becomes `loadHttpUrl`), N10 `dollar` (drops `$` unless it is the observable
  suffix), F14 (`arguments` becomes `args`); skips exported and `export {x}` names, collisions in any scope a reference
  sits in, reserved words, a target that trips another naming check (N8, N10), overload sets and overriding methods,
  `declare` and ambient names, files with `eval` or `with`; shorthand `{x}` becomes `{x: newX}`; JSDoc `@param x` and
  `{@link x}` follow; N17 adds an underscore only to a binding with no read.
- T-11: the same rename plus every importer: named import specifiers, `export {x} from` chains, `ns.X` accesses,
  re-checked with `ModuleIndex.importers_of` and `chain`; TSCORE-N1 and TSGOOGLE-N11 `classes`, `interfaces`,
  `type_aliases`, `enums`, `decorators`, `components`, TSGOOGLE-N5 and TSCORE-N2 `interface` (strip the `I` prefix or
  the `Interface` suffix); skips public package entry points (`is_entry_point`), merged declarations (interface merging,
  class plus namespace), `declare global`, lower-case components used as tags, and decorators read by framework
  metadata.
- T-12: renames an enum member and every `Enum.member` and `Enum['member']` access in the file; it changes the reverse
  mapping string and serialised names; exported enums need C6; skips `declare enum`, const enums used across files, and
  renames only the key of a string member whose value equals the name.
- T-13: renames a `private` member or a member of a non-exported local class, and every `this.x`, `Class.x` or `obj.x`
  access in the class body (TypeScript forbids private access outside the class); public and protected members of
  exported classes, object-literal properties and interface members are structural and stay unfixed; skips classes with
  bracket accesses (`this['x']`), a `.x` access whose receiver is not provably the same class, overrides and decorated
  members.

### 9.3 Unsafe

Expressions, statements and functions:

| ID     | Rules and checks                            | Fixer                        | Safety              | Proof                  | Needs    | Effort | Priority |
|--------|---------------------------------------------|------------------------------|---------------------|------------------------|----------|--------|----------|
| `T-14` | TSGOOGLE-F3 `expression`; TSCORE-S1 `arrow` | `function_to_arrow`          | unsafe              | `span_proof`           | TS4, TS7 | M      | 1        |
| `T-15` | TSGOOGLE-F6 `bind`                          | `function_to_arrow` (bind)   | unsafe              | `span_proof`           | TS4, TS7 | S      | 2        |
| `T-16` | TSGOOGLE-F1 `declaration`                   | `arrow_to_declaration`       | unsafe              | `span_proof`           | TS4, TS7 | M      | 2        |
| `T-17` | TSGOOGLE-F4 `body`                          | `block_body`                 | unsafe, review item | `span_proof`           | TS4      | S      | 2        |
| `T-18` | TSGOOGLE-F15 `apply`                        | `spread_call`                | unsafe              | `span_proof`           | TS4      | S      | 2        |
| `T-19` | TSGOOGLE-F13 `arguments`                    | `rest_parameter`             | unsafe              | `bindings_proof`       | TS2      | M      | 3        |
| `T-20` | TSGOOGLE-N16 `parameter`                    | `remove_trailing_parameters` | unsafe              | `bindings_proof`       | TS2      | S      | 2        |
| `T-21` | TSGOOGLE-P7 `cast`, P9 `plus`               | `explicit_coercion`          | unsafe              | `span_proof`           | TS4      | S      | 2        |
| `T-22` | TSGOOGLE-P3 `template`                      | `concat_to_template`         | unsafe              | `span_proof`           | TS4      | M      | 2        |
| `T-23` | TSGOOGLE-P10 `parse`, P11 `radix`           | `number_parse`               | unsafe              | `span_proof`           | TS4      | S      | 3        |
| `T-24` | TSGOOGLE-K11 `throw`, K12 `reject`          | `wrap_error`                 | unsafe              | `span_proof`           | TS4      | S      | 1        |
| `T-25` | TSGOOGLE-K16 `options`                      | `error_cause`                | unsafe, review item | `span_proof`           | TS4      | S      | 3        |
| `T-26` | TSGOOGLE-K18 `default`                      | `move_default_last`          | unsafe              | `span_proof`           | TS4, TS6 | M      | 3        |
| `T-27` | TSGOOGLE-X9 `const`                         | `plain_enum`                 | unsafe              | `span_proof`           | TS4      | S      | 2        |
| `T-28` | TSGOOGLE-X10 `debugger`                     | `remove_statement`           | unsafe              | `span_proof`           | TS4      | S      | 1        |
| `T-29` | TSGOOGLE-X4 `literal`                       | `assertion_to_annotation`    | unsafe              | `span_proof`           | TS4      | S      | 2        |
| `T-30` | TSGOOGLE-X7 `wrapper`                       | `drop_new`                   | unsafe              | `span_proof`           | TS4      | S      | 2        |
| `T-31` | TSGOOGLE-V5, V10 `constructor`              | `constructor_to_literal`     | unsafe              | `span_proof`           | TS4      | S      | 2        |
| `T-32` | TSGOOGLE-V6 `hole`                          | `omit_destructured`          | unsafe              | `bindings_proof`       | TS2      | S      | 2        |
| `T-33` | TSGOOGLE-V8, V17 `default`                  | `pattern_default`            | unsafe              | `span_proof`, `health` | TS4, TS7 | M      | 3        |
| `T-34` | TSGOOGLE-V16 `shorthand`                    | `property_keys`              | unsafe              | `span_proof`           | TS4      | S      | 3        |
| `T-35` | TSGOOGLE-V13 `mixed`                        | `property_keys`              | unsafe              | tree                   | TS3      | S      | 3        |
| `T-36` | TSGOOGLE-V11 `filter`; TSCORE-G1 `for_in`   | `for_in_to_keys`             | unsafe              | `span_proof`           | TS4      | S      | 3        |

- T-14: `function (a: T): R { ... }` becomes `(a: T): R => { ... }`, keeping `async`, type parameters (`<T,>` in `.tsx`)
  and the return type; skips generators, functions using `this`, `arguments`, `new.target` or `super`, named expressions
  referenced inside (recursion), a `this` parameter, functions called with `new` or whose `.prototype` is read; adds
  parentheses where an arrow needs them (callee, operand of `||`).
- T-15: `function () { ... }.bind(this)` becomes an arrow function; same skips as T-14, plus `.bind(this, extra)` and
  `this.method.bind(this)`.
- T-16: `const f = (a: T): R => expr;` at statement level becomes `function f(a: T): R { return expr; }`; skips `this`
  or `arguments` uses, a typed variable (Google allows it), `let` and `var`, exported default, overload-style
  annotations, and a use of `f` before the statement (hoisting change accepted only with no TDZ access).
- T-17: `x => doIt(x)` whose value is unused becomes `x => { doIt(x); }`; skips callbacks passed to `then`, `map`,
  `filter`, `reduce`, `find`, `some`, `every`, and object-literal bodies.
- T-18: `f.apply(null, args)` and `f.apply(undefined, args)` become `f(...args)`; `obj.m.apply(obj, args)` becomes
  `obj.m(...args)` when `obj` is the same side-effect-free identifier or `this`; skips other `thisArg` values, `args`
  not known to be iterable (only an array literal or `arguments`), and a shadowed `apply`.
- T-19: adds `...args: unknown[]` and replaces every `arguments` by `args`; only for functions with no declared
  parameters; skips an `args` collision, an escaping `arguments` (`return arguments`), and arrow functions.
- T-20: removes unused trailing parameters and their `@param` tags; skips functions passed as arguments (middleware
  arity, `Function.length`), methods, overloads, and exported functions until C6 shows the callers.
- T-21: `'' + x` and `x + ''` become `String(x)`, `+x` becomes `Number(x)`; skips shadowed `String` and `Number`; the
  ToPrimitive hint differs for objects with `valueOf` and `Date`, `''+symbol` throws where `String(symbol)` does not,
  `+1n` throws where `Number(1n)` does not.
- T-22: `'a' + x + 'b'` becomes a template literal (ESLint `prefer-template`); escapes backticks, `${` and backslashes;
  skips chains with comments, a non-string first operand (`1 + 2 + 'a'`), and multi-line chains.
- T-23: `parseFloat(s)` and `parseInt(s, 10)` become `Number(s)`; semantics change by design (`'12px'`, `''`); skips
  `parseInt` with another radix and without a radix when the argument may be hex.
- T-24: `throw 'msg'` and a thrown template become `throw new Error(...)`, and `Promise.reject('x')` and `reject('x')`
  likewise; only string literal and template operands; `catch` handlers comparing with a string break; skips a shadowed
  `Error`.
- T-25: `new Error('m', e)` becomes `new Error('m', {cause: e})`; only when the second argument is an identifier or
  member expression found to be an error; skips non-built-in callees.
- T-26: moves the `default` clause with its comments to the end of the switch; skips when the default group falls
  through into the next group or the previous group falls into it.
- T-27: `const enum E` becomes `enum E`; skips `declare const enum` (ambient); without `preserveConstEnums` an object is
  now emitted.
- T-28: removes the `debugger;` statement and its line; as the whole body of an unbraced `if` or loop it becomes `{}`.
- T-29: `const x = {...} as Foo;` and `<Foo>{...}` become `const x: Foo = {...};`; only one declarator initializer with
  no annotation; skips return values and arguments; excess-property checks may now fail (compile error only); `as const`
  is allowed.
- T-30: `new String(x)`, `new Number(x)`, `new Boolean(x)` lose `new`; `typeof` changes from `object` to the primitive,
  identity comparisons and properties set on the wrapper change; skips shadowed names.
- T-31: `new Array()` and `Array()` become `[]`, `Array(a, b)` becomes `[a, b]`, `const x = new Array<T>()` becomes
  `const x: T[] = []` (not when annotated or not an initializer), `new Object()` and `Object()` become `{}`; skips
  `Array(n)` with one argument, `Object(x)` with an argument and shadowed names; a statement-start `{}` needs
  parentheses.
- T-32: `const [a, b] = x` with `a` never referenced becomes `const [, b] = x`, an unused last element is dropped;
  refuses a written binding (`a++`), defaults with side effects, and rest elements.
- T-33: an optional destructured parameter without default gets `= []` or `= {}` and loses its `?`; defaults written on
  the right move into the pattern; skips computed keys, nested patterns and defaults referring to other parameters.
- T-34: `{'a': a}` and `{a: a}` in a parameter pattern become `{a}`; real renames (`{a: b}`) are left to
  `typescript:rename`.
- T-35: unquotes every key when all are valid identifiers, else quotes every key; stays unsafe because Closure-style
  renaming differs and the form is a choice; `__proto__` and numeric keys keep their form.
- T-36: `for (const k in obj)` becomes `for (const k of Object.keys(obj))`; inherited properties are no longer visited
  (intended); keeps `hasOwnProperty` guards unless the guard is the first statement; skips arrays (TSGOOGLE-K6) and
  `var` or `let` loop heads.

Modules, classes and types:

| ID     | Rules and checks                                         | Fixer                           | Safety              | Proof                           | Needs         | Effort | Priority |
|--------|----------------------------------------------------------|---------------------------------|---------------------|---------------------------------|---------------|--------|----------|
| `T-37` | TSGOOGLE-V7 `export`                                     | `export_after_destructuring`    | unsafe              | `span_proof`, exports unchanged | TS4           | S      | 3        |
| `T-38` | TSGOOGLE-S15 `mutable`                                   | `let_to_const` (extended)       | unsafe              | `bindings_proof`                | D-05, TS2     | S      | 1        |
| `T-39` | TSGOOGLE-S17 `value`                                     | `value_import`                  | unsafe              | `health`, S17 and S18 re-run    | TS5           | S      | 1        |
| `T-40` | TSGOOGLE-S14 `type`                                      | `export_declaration`            | unsafe              | `health`, no second export      | -             | S      | 2        |
| `T-41` | TSGOOGLE-S13 `unused`; TSCORE-T3 `unused`                | `remove_export`                 | unsafe, review item | importers re-checked            | C5            | S      | 3        |
| `T-42` | TSGOOGLE-S12 `default`, `specifier`                      | `named_export`                  | unsafe              | `ModuleIndex` re-run            | C5, C6, TS5   | L      | 2        |
| `T-43` | TSGOOGLE-S23 `require`, S24 `require`                    | `require_to_import`             | unsafe              | `health`, same resolved file    | TS5           | M      | 2        |
| `T-44` | TSGOOGLE-S19 `import`                                    | `hoist_import_type`             | unsafe              | `health`, collision check       | TS5           | M      | 2        |
| `T-45` | TSGOOGLE-S7 `relative`                                   | `relative_specifier`            | unsafe              | same resolved file              | TS9           | S      | 2        |
| `T-46` | TSGOOGLE-S1 `order`; TSCORE-T2 `order`                   | `move_items`                    | unsafe              | `comments_proof`, reorder proof | TS4, TS6      | M      | 2        |
| `T-47` | TSGOOGLE-C13 `readonly`                                  | `add_readonly`                  | unsafe              | `health`                        | -             | S      | 1        |
| `T-48` | TSGOOGLE-C11 `useless`                                   | `remove_constructor`            | unsafe              | `span_proof`                    | TS4           | S      | 1        |
| `T-49` | TSGOOGLE-C14 `parameter`                                 | `parameter_property`            | unsafe              | `span_proof`, `health`          | TS4           | M      | 2        |
| `T-50` | TSGOOGLE-C16 `field`                                     | `move_field_initializer`        | unsafe              | `span_proof`                    | TS4           | M      | 2        |
| `T-51` | TSGOOGLE-C17 `initializer`                               | `move_field_initializer`        | unsafe              | `span_proof`                    | TS4           | M      | 3        |
| `T-52` | TSGOOGLE-C12 `private`                                   | `private_modifier`              | unsafe              | `bindings_proof` (class body)   | TS1, TS2      | M      | 2        |
| `T-53` | TSGOOGLE-C15 `optional`                                  | `optional_undefined`            | unsafe              | `health`                        | -             | S      | 2        |
| `T-54` | TSGOOGLE-C9 `static`                                     | `static_receiver`               | unsafe              | `span_proof`                    | TS4           | S      | 2        |
| `T-55` | TSGOOGLE-C8 `static`                                     | `static_receiver`               | unsafe              | `span_proof`                    | TS4, TS5, TS9 | S      | 3        |
| `T-56` | TSGOOGLE-C21 `trivial`                                   | `inline_accessors`              | unsafe              | `bindings_proof` (class body)   | TS2           | L      | 3        |
| `T-57` | TSGOOGLE-C3 `constructor`                                | `member_to_local`               | unsafe, review item | `bindings_proof`                | TS2           | M      | 3        |
| `T-58` | TSGOOGLE-T5 `return_type`                                | `add_annotation`                | unsafe              | `health`                        | -             | S      | 2        |
| `T-59` | TSGOOGLE-T4 `annotation`                                 | `add_annotation`                | unsafe              | `health`                        | -             | S      | 3        |
| `T-60` | TSGOOGLE-T6 `nullable`                                   | `inline_nullable`               | unsafe              | `bindings_proof`                | TS2           | M      | 3        |
| `T-61` | TSCORE-D4 `return`                                       | `callback_types`                | unsafe              | `health`                        | -             | S      | 2        |
| `T-62` | TSCORE-D5 `optional`                                     | `callback_types`                | unsafe, review item | `health`                        | -             | S      | 3        |
| `T-63` | TSCORE-D2 `unused`                                       | `inline_type_parameter`         | unsafe              | `bindings_proof`                | TS2           | M      | 2        |
| `T-64` | TSCORE-H1 `once`                                         | `inline_type_parameter`         | unsafe              | `bindings_proof`                | TS2, TS9      | M      | 3        |
| `T-65` | TSCORE-D8 `trailing`, D6 `arity`, D9 `union`, D7 `order` | `merge_overloads`, `move_items` | unsafe              | `health`                        | TS6           | L      | 3        |
| `T-66` | TSCORE-H5 `function`                                     | `function_type`                 | unsafe              | `health`                        | -             | S      | 3        |

- T-37: `export const {a, b} = o;` becomes `const {a, b} = o;` plus `export {a, b};`; a JSDoc above the statement stays
  above the declaration; the export list needs no JSDoc (J11 reports declarations).
- T-38: `export let x = 1` becomes `export const x = 1` when the file never writes `x` (importers cannot assign an
  imported binding); skips reassigned bindings, no initializer, and destructuring statements where some names are
  written.
- T-39: drops `type` from `import type {X}` or the inline `type X` specifier, splitting into two imports when other
  specifiers stay type-only; with `importsNotUsedAsValues` or `verbatimModuleSyntax` side effects of the import now run.
- T-40: adds `export` to the local type the exported API uses; the new export triggers J11 and S13 (combine with
  `jsdoc_template` or accept the second pass); skips `declare` types.
- T-41: drops `export` from a declaration no project file imports, re-checking `importers_of` (C5); entry points, files
  consumed outside the project, dynamic `import()` and test files make the heuristic often wrong.
- T-42: `export default function foo` becomes `export function foo`, `export {x as default}` becomes `export {x}`, and
  every `import foo from './m'` becomes `import {foo} from './m'`; skips anonymous defaults, importers outside the
  project, and frameworks that need a default export (routes, lazy loaders).
- T-43: `import x = require('m')` and top-level `const x = require('m')` become `import * as x from 'm'`,
  `const {a, b} = require('m')` becomes `import {a, b} from 'm'`, placed in the import section (S1 order); skips modules
  called or constructed (`x()`, `new x()`), nested, conditional or dynamic `require`, and
  `export import x = require(...)`.
- T-44: `let x: import('./a').Foo` gets `import type {Foo} from './a';` and the annotation `Foo`; skips name collisions
  (no renamed import), `import('./a')` without a member, and `typeof import(...)`.
- T-45: rewrites a path-alias or absolute specifier to the relative path of the same file, the resolved file coming from
  the diagnostic `data` (TS9); skips package specifiers and other projects of a monorepo; keeps the extension style of
  the original.
- T-46: moves import declarations above the implementation (imports are hoisted), the `@fileoverview` JSDoc and the
  licence above the imports, and in core interfaces and type aliases above the first code statement; never moves classes
  or enums; side-effect imports keep their relative order; attached comments move with their item; the S2 blank-line
  rule holds after the move.
- T-47: adds `readonly` to a private or local-class property never written outside its initialisation; skips writes
  through `Object.assign(this, ...)` or a `this` alias, and decorated properties.
- T-48: removes an empty constructor or one that only forwards its parameters to `super`; keeps constructors with an
  accessibility modifier, parameter properties, parameter decorators, overload signatures, or a narrower parameter type
  than the base; repairs the C5 blank lines.
- T-49: `x: T;` plus `constructor(x: T) { this.x = x; }` becomes `constructor(private readonly x: T) {}`, keeping
  visibility and `readonly`; skips a field with an initializer, decorators or a JSDoc (or writes an `@param` with
  `parameter_property_doc`), an assignment that is not a plain statement right after `super(...)`, and a parameter used
  under another meaning.
- T-50: `this.x = 5;` in the constructor becomes `x = 5;` at the field; skips a value that reads `this`, a parameter or
  something the constructor computed earlier; keeps the order of moved fields.
- T-51: moves a field initializer that reads a parameter property into the constructor after `super()`, with the T-50
  skips.
- T-52: `#x` becomes `private x` and `this.#x` becomes `this.x` in the class body; runtime privacy is lost (intended);
  skips `#x in obj` brand checks, a collision with an existing `x`, static private members, and subclass members named
  `x`.
- T-53: `private x?: T` becomes `private x?: T|undefined`; skips a union already holding `undefined`; parenthesises
  function types.
- T-54: `this` in a static context becomes the class name; a subclass that shadows the static member now reaches the
  base one; skips anonymous class expressions.
- T-55: `Sub.method()` becomes `Base.method()`, the declaring class coming from `ModuleIndex.base_chain` through the
  diagnostic `data` (TS9); skips a base class not imported in the file unless TS5 adds the import.
- T-56: a private field with a trivial get and set pair becomes one field and `this._x` uses become `this.x`; skips
  decorated accessors, a getter alone (becomes `readonly x` only if never written), overriding subclasses and interfaces
  declaring the pair.
- T-57: removes the field and turns `this.x` in the constructor into a local `const x`; the heuristic misses uses
  through `this['x']`, subclasses, decorators and serialisation.
- T-58: adds `: void` (`: Promise<void>` for `async`) to an exported function with no `return expr`; the walk stops at
  nested functions; skips generators, overloads and returns only in nested callbacks.
- T-59: adds `: Foo` to an exported variable initialised with `new Foo(...)`, with its type arguments.
- T-60: removes `|null` or `|undefined` from the alias and adds it at every use in the file; exported aliases need C6;
  where `undefined` is already optional (`x?: Alias`) only `|null` is added.
- T-61: `(x: T) => any` in a callback parameter type becomes `(x: T) => void`; callers that use the callback result
  break (heuristic).
- T-62: `(x?: T) => void` becomes `(x: T) => void`; the check says "unless you really mean it".
- T-63: removes the unused type parameter and updates explicit type arguments at call sites of the file; skips exported
  functions (C6) and declaration merging (`respect_merging`).
- T-64: replaces the single use by the constraint (`unknown` when none) and removes the parameter, with the T-63 skips.
- T-65: D8 merges overloads differing in trailing parameters into one signature with optional parameters, D6 keeps the
  overload with the maximum callback arity, D9 makes one signature with a union, D7 reorders general overloads after
  specific ones (with `move_items`); skips different return types or JSDoc per overload; reordering changes which
  overload a call picks (intended).
- T-66: `Function` becomes `(...args: unknown[]) => unknown`; calls using the result as a specific type stop compiling;
  never writes `any` (TSCORE-D3).

Comments:

| ID     | Rules and checks        | Fixer                      | Safety              | Proof            | Needs | Effort | Priority |
|--------|-------------------------|----------------------------|---------------------|------------------|-------|--------|----------|
| `T-67` | TSGOOGLE-K14 `empty`    | `explain_empty_catch`      | unsafe              | `comments_proof` | TS8   | S      | 1        |
| `T-68` | TSGOOGLE-J17 `tag`      | `remove_jsdoc_tags`        | unsafe              | `comments_proof` | -     | S      | 1        |
| `T-69` | TSGOOGLE-J9 `tag`       | `split_jsdoc_tags`         | unsafe              | `comments_proof` | -     | S      | 2        |
| `T-70` | TSGOOGLE-J14 `verb`     | `third_person`             | unsafe, review item | `comments_proof` | -     | S      | 2        |
| `T-71` | TSGOOGLE-J19 `form`     | `parameter_name_comment`   | unsafe              | `comments_proof` | -     | S      | 2        |
| `T-72` | TSGOOGLE-J4 `box`       | `unbox_comment`            | unsafe              | `comments_proof` | -     | M      | 2        |
| `T-73` | TSGOOGLE-J1 `attached`  | `line_comments` (extended) | unsafe              | `comments_proof` | -     | S      | 2        |
| `T-74` | TSGOOGLE-J6 `malformed` | `fix_param_names`          | unsafe              | `comments_proof` | -     | S      | 3        |
| `T-75` | TSGOOGLE-J7 `list`      | `markdown_list`            | unsafe              | `comments_proof` | -     | M      | 3        |
| `T-76` | TSGOOGLE-B6 `comment`   | `explain_escape`           | unsafe              | `comments_proof` | TS8   | S      | 3        |

- T-67: inserts `// Describe why the error is ignored.` in the empty catch block at block indentation; never `TODO`; the
  sentence passes the J rules; skips blocks that already hold a comment.
- T-68: removes the redundant tag line (`@private`, `@override`, `@implements`...) and a JSDoc left empty; a tag with
  text after it keeps the text as description or is skipped; handles the last line of a single-line JSDoc.
- T-69: puts every block tag at the start of its own line; inline tags (`{@link}`) and `@` inside code spans are not
  block tags; a single-line JSDoc becomes multi-line (J5 form).
- T-70: conjugates the first word (`Return` to `Returns`, `Apply` to `Applies`, `Push` to `Pushes`) only for a base-form
  verb of a fixed list; never touches `@param` descriptions.
- T-71: `/* name */ v` becomes `/* name= */ v` and the legacy `v /* name */` becomes `/* name= */ v`, only when the file
  does not consistently use the legacy form; skips comments that are not a single identifier.
- T-72: removes the rows of `*`, `=`, `-` and the border characters, keeping the text as `//` lines; skips licence
  headers (S3), ASCII diagrams and Markdown rules in JSDoc.
- T-73: a `/** */` that documents nothing becomes `//` lines; skips `/** @type */` casts, licence blocks and JSDoc read
  by tools (`/** @ts-... */`).
- T-74: renames a `@param` naming a non-parameter when exactly one parameter is undocumented and one tag is wrong; skips
  several mismatches and destructured parameters; a missing type brace or `*/` is not fixed.
- T-75: inserts the blank JSDoc line before a list and writes `- ` markers; skips numbered lists and lists inside tag
  descriptions.
- T-76: adds `// U+200B: describe why this character is needed.` after the statement; skips multi-line strings; several
  escapes on one line share one comment.

### 9.4 Gaps in existing fixers

| ID     | Fixer                                        | Safety              | Needs | Priority |
|--------|----------------------------------------------|---------------------|-------|----------|
| `T-77` | `line_comments` (trailing block comment)     | unsafe              | -     | 2        |
| `T-78` | `requote` (JSX attribute strings)            | safe                | -     | 1        |
| `T-79` | `primitive_types` (`Object`)                 | unsafe              | -     | 2        |
| `T-80` | `strict_equality` (provable subset)          | safe for the subset | TS3   | 1        |
| `T-81` | `error_new` (member callees)                 | unsafe              | -     | 2        |
| `T-82` | `reindent` (own-line comments)               | safe                | -     | 1        |
| `T-83` | `remove_annotation` (class fields)           | unsafe              | -     | 2        |
| `T-84` | `remove_public` (next token on another line) | unsafe              | -     | 2        |
| `T-85` | `split_declarations` (comments)              | unsafe              | -     | 2        |
| `T-86` | `jsdoc_template` (several declarators)       | -                   | -     | 3        |

- T-77: `console.log(id); /* trailing */` is neither reported by TSGOOGLE-J3 nor fixed; report and convert a trailing
  block comment followed only by the line end to `// note`; leave `/* name= */` comments (J19) and comments followed by
  code.
- T-78: with `skip_jsx_attributes = false` a JSX attribute string gets an issue but no edit (`quote_issues`); swap the
  quotes when the value does not hold the wanted quote (same value).
- T-79: `Object` is never rewritten though TSCORE-D1 lists it in `wrapper_names`; add a fixer parameter `object_type`
  (`object` in `core/dos_and_donts/boxed_types.ini`, empty in Google T19).
- T-80: `typeof x == 'string'` and literal-versus-literal comparisons are provably identical (ESLint `eqeqeq` "smart");
  declare those safe with the TS3 normalisation, the rest stays unsafe.
- T-81: `errors.MyError('m')` is not reported (TSGOOGLE-K10) and member callees are refused; accept member callees whose
  class resolves to `Error` through `ModuleIndex.class_info` and `base_chain`.
- T-82: a `//` line indented 6 in a 4-space body is not reported or fixed (TSCORE-S9); add own-line `//` comments, and
  the first line of JSDoc with the tree proof, to `_indent_pairs`, indented like the next statement.
- T-83: an inferrable class field `x: number = 5` is neither reported nor fixed (TSGOOGLE-T1); extend `_inferrable` and
  the fixer to `property_declaration` without `declare` or `abstract`.
- T-84: `public` followed by a line break is refused; remove `public` and the whitespace up to the line break.
- T-85: any comment inside the statement is refused; keep each comment with the declarator it follows.
- T-86: the template for the second declarator comes one pass later; nothing changes if `max_passes` allows it, else the
  README documents the two-pass behaviour.

### 9.5 ESLint autofix parity

Plan 27 defers only the native ESLint suppression forms (M7), not autofixes. The ESLint and typescript-eslint autofixes
that match rules of this addon:

| ESLint or typescript-eslint rule                                   | Addon rule                 | Status                            |
|--------------------------------------------------------------------|----------------------------|-----------------------------------|
| `no-var` (autofix with skips)                                      | TSGOOGLE-V1                | Exists; skips missing (D-05)      |
| `prefer-const`                                                     | TSGOOGLE-V2, S15           | Exists; S15 is T-38               |
| `eqeqeq` (`smart`)                                                 | TSGOOGLE-K20               | Exists (unsafe); safe subset T-80 |
| `prefer-arrow-callback`, `func-style`                              | TSGOOGLE-F3, F1, TSCORE-S1 | T-14, T-16                        |
| `prefer-template`                                                  | TSGOOGLE-P3                | T-22                              |
| `no-implicit-coercion`                                             | TSGOOGLE-P9, P7            | T-21                              |
| `no-extra-boolean-cast`                                            | TSGOOGLE-P12               | Exists                            |
| `no-useless-constructor` (suggestion)                              | TSGOOGLE-C11               | T-48                              |
| `@typescript-eslint/prefer-readonly`                               | TSGOOGLE-C13               | T-47                              |
| `@typescript-eslint/explicit-member-accessibility`                 | TSGOOGLE-C26               | Exists                            |
| `@typescript-eslint/no-inferrable-types`                           | TSGOOGLE-T1                | Exists; class fields T-83         |
| `@typescript-eslint/array-type`                                    | TSGOOGLE-T11               | Exists                            |
| `@typescript-eslint/consistent-type-definitions`                   | TSGOOGLE-T10               | Exists                            |
| `@typescript-eslint/consistent-type-assertions`                    | TSGOOGLE-X2, X4            | X2 exists; X4 is T-29             |
| `@typescript-eslint/no-wrapper-object-types`                       | TSGOOGLE-T19, TSCORE-D1    | Exists; `Object` T-79             |
| `@typescript-eslint/consistent-type-imports`, `-exports`           | TSGOOGLE-S17, S18          | S18 exists; S17 is T-39           |
| `@typescript-eslint/prefer-namespace-keyword`                      | TSGOOGLE-S22               | T-08                              |
| `@typescript-eslint/no-array-constructor`, `no-object-constructor` | TSGOOGLE-V5, V10           | T-31                              |
| `quote-props` (consistent)                                         | TSGOOGLE-V13, C23          | T-35, T-09                        |
| `default-case`, `default-case-last` (no fix)                       | TSGOOGLE-K17, K18          | T-03, T-26                        |
| `no-debugger` (no fix)                                             | TSGOOGLE-X10               | T-28                              |
| `@typescript-eslint/no-unnecessary-type-arguments`                 | TSGOOGLE-T2                | Exists                            |
| `@typescript-eslint/unified-signatures` (no fix)                   | TSCORE-D8, D9              | T-65                              |
| `jsdoc/no-types`, `require-jsdoc`, `multiline-blocks`              | TSGOOGLE-J16, J11, J5      | Exist                             |
| `jsdoc/check-param-names`, `check-tag-names`, `tag-lines`          | TSGOOGLE-J6, J17, J9       | T-74, T-68, T-69                  |
| `@typescript-eslint/naming-convention` (no fix)                    | Naming rows                | T-10 to T-13                      |

## 10. Not fixable

These checks keep no fix: they need a human choice, a type checker, a design change, or an operation outside the edit
model.

Vanilla (108 checks):

| Category                                                                                                     | Count | Example                        |
|--------------------------------------------------------------------------------------------------------------|-------|--------------------------------|
| Manual review questions (`manual_review`)                                                                    | 39    | C-F1 `single_responsibility`   |
| Size and metrics (length, columns, parameters, nesting, file counts, locals, inline and asm size)            | 14    | C-F4 `body_lines`              |
| Constructs that need a redesign (goto, asm, nested ternary, globals, magic numbers, macro misuse, shadowing) | 37    | C-C3 `goto`                    |
| Repository and file content (compiled or temporary files, extensions)                                        | 5     | C-O1 `compiled`                |
| Name meaning and word choice                                                                                 | 5     | C-F2 `verb`                    |
| Robustness and API usage that needs new code                                                                 | 8     | CGNU-A3 `unchecked_allocation` |

Python (56 checks):

| Category                                 | Count | Example                   |
|------------------------------------------|-------|---------------------------|
| Design or restructuring                  | 17    | PYGOOGLE-F10 `lines`      |
| Line length (wrapping is a human choice) | 3     | PYPEP8-E501               |
| Name meaning                             | 5     | PYPEP8-E741 `l`           |
| Prose or author data                     | 2     | PYGOOGLE-C2 (TODO author) |
| File or package renames                  | 5     | PYPEP8-P902 `module`      |
| Wildcard import resolution               | 1     | PYPEP8-P202               |
| `manual_review` questions                | 23    | PYPEP8-P703               |

C++ (80 checks):

| Category                                        | Count | Example                           |
|-------------------------------------------------|-------|-----------------------------------|
| Manual review                                   | 8     | CPPCORE-C2 `review`               |
| Class layout and interfaces                     | 12    | CPPGOOGLE-C5 `non_private_data`   |
| Forbidden language features that need a rewrite | 18    | CPPGOOGLE-X1 `throw`              |
| Macros to C++ constants or functions            | 4     | CPPCORE-ES31 `object_like_values` |
| Scoping and linkage                             | 13    | CPPGOOGLE-S1 `directive`          |
| Resource management                             | 3     | CPPCORE-R10 `c_allocation`        |
| File names and suffixes                         | 4     | CPPGOOGLE-N1 `characters`         |
| Include structure                               | 3     | CPPCORE-SF9 `cycle`               |
| Naming that needs a new meaning                 | 2     | CPPCORE-NL19 `misread`            |
| Comment content (licence, TODO owner)           | 2     | CPPGOOGLE-D3 `notice`             |
| Types and values                                | 7     | CPPGOOGLE-X5 `types`              |
| Metrics and dynamic behaviour                   | 4     | CPPGOOGLE-F1 `length`             |

TypeScript (98 checks):

| Category                             | Count | Example               |
|--------------------------------------|-------|-----------------------|
| Manual review (`manual_review`)      | 42    | TSGOOGLE-F19 `review` |
| Naming that needs meaning            | 6     | TSGOOGLE-N8 `locals`  |
| Type choices without a type checker  | 8     | TSGOOGLE-T15 `any`    |
| Design and refactoring               | 26    | TSGOOGLE-S16 `static` |
| Semantics only the author can decide | 14    | TSCORE-U1 `literal`   |
| File level (rename, re-encoding)     | 2     | TSGOOGLE-N20 `file`   |

Public and structural member names (interface members, public properties of exported classes, object literal keys) stay
unfixable inside the TypeScript rename rows, which cover private and local-class members only.

## 11. Milestones

An infrastructure item lands in the first milestone that holds a fix needing it. Gaps follow the milestone of their
priority and safety, like the fixes.

| Milestone | Content                                                               | Release                                                              |
|-----------|-----------------------------------------------------------------------|----------------------------------------------------------------------|
| M0        | Defects D-01 to D-12, with C1 (D-03)                                  | JCCS 3.4.0, jccs-python 1.2.0, jccs-cpp 1.1.0, jccs-typescript 1.0.0 |
| M1        | C2 to C4 (C1 shipped in M0), every priority-1 safe fix                | JCCS 3.5.0, next minor of each addon                                 |
| M2        | Priority-1 unsafe fixes that need no project view and are not renames | Next minors                                                          |
| M3        | C5, priority-1 unsafe fixes that need it, in-file renames             | Next minors                                                          |
| M4        | Priority-2 fixes that need no multi-file edit                         | Next minors                                                          |
| M5        | C6, multi-file fixes and project renames                              | Next minors                                                          |
| M6        | Priority-3 fixes                                                      | Next minors                                                          |

State on 2026-12-13: M0 is implemented. M1 is implemented: C2 (the hook, `whitespace_only`, `comment_layout_only`
and `comments_only`; the other proofs of section 4.2 land with the fixes that name them), C3, C4, C8 and every M1
fix ID, except two partial ones: P-05 skips every f-string whose fields hold the new quote (the target-version part
waits for PY5 and C5, M3); T-01 got its comment variant (a C4 fallback) in M2. M2 is implemented, with PY1, PY8,
part of CPP2 (`alternative_tokens`, `same_literal_values`), CPP4, TS4 (`span_proof`), TS7, part of TS5 and TS8;
C-10 and C-12 ship safe with their proofs. Two M2 fixes are partial until C5: V-12 and V-14 recognise a macro only
when the file defines it (V-14 also an upper-case name). M3 is implemented: C5 (`FixContext.project`), C7
(`jccs_api.naming`), C12, PY3, PY5, PY6, CPP1, CPP3, CPP6, TS1, TS2 with `renames`, TS9, every M3 fix ID, and the
completion of P-05, V-12 and V-14; T-13 renames only `private` members and the static members of a class that is not
exported. `cpp:rename` also rewrites the backticked mentions of the old name in comments. M4 is implemented, with
C9 (`sources/fixers/statements.py`), C10, C11 (`MakeVerifier`; the `make` set gains C-G6 `carriage_return`), the
engine counting project-scoped rules on the real project (`sources/fixers/scope.py`), and every M4 fix ID except:
C-49 refuses includes split by conditional blocks; T-84 is dropped (`public` before a line break is a property name,
so the case cannot occur); P-28, P-29 and P-35 refuse more cases than their rows. V-10, V-11 and C-13 ship safe with
their proofs. M5 is implemented: C6 (`Edit.path`, multi-file fixes verified per file, journalled in groups and rolled
back whole with fix journal manifest version 2), up to 20 passes while multi-file fixes apply, the summary counting
every changed file, PY4, and V-54, V-21 (prototypes in other files), P-47, C-40, C-31 (taken from M6), T-11, T-42;
renames rewrite the backticked mentions of the old name in comments. Left: the keyword arguments of public functions
in other files (P-45, N803); T-42 got its two left forms in M6. M6 is implemented: every M6 fix
ID, C-49 across conditional blocks of predefined macros, and PYGOOGLE-I1 declared of project scope (P-42), except
V-27 and the `sizeof(type)` form of V-19 (the C parser reads no type name as a call argument) and the partial rows
listed in the reports (C-25, C-28, T-25, T-33, T-36, T-55, T-59, T-60, T-64, T-65): they refuse more cases than
their rows. T-84 is dropped: `public` before a line break is a property name, so the case cannot occur.

Fix IDs per milestone:

| Milestone | Vanilla                                                                                        | Python                                                                                                                   | C++                                            | TypeScript                                                                                                                                                               |
|-----------|------------------------------------------------------------------------------------------------|--------------------------------------------------------------------------------------------------------------------------|------------------------------------------------|--------------------------------------------------------------------------------------------------------------------------------------------------------------------------|
| M1        | V-01 to V-06, V-55, V-56, V-61                                                                 | P-01 to P-03, P-05                                                                                                       | C-01, C-43                                     | T-01 to T-03, T-78, T-80, T-82                                                                                                                                           |
| M2        | V-12 to V-15, V-17, V-44, V-47, V-48                                                           | P-13 to P-17, P-21, P-26                                                                                                 | C-02 to C-12                                   | T-14, T-24, T-28, T-38, T-39, T-47, T-48, T-67, T-68                                                                                                                     |
| M3        | V-43, V-53                                                                                     | P-30, P-40, P-44 to P-46                                                                                                 | C-38, C-39, C-41, C-42, C-52                   | T-10, T-12, T-13, T-52                                                                                                                                                   |
| M4        | V-07, V-08, V-10, V-11, V-16, V-18, V-20 to V-26, V-28, V-45, V-46, V-49 to V-51, V-57 to V-60 | P-04, P-06, P-07, P-09, P-11, P-18 to P-20, P-22 to P-25, P-27 to P-29, P-31, P-32, P-35, P-36, P-41, P-48, P-50 to P-52 | C-13 to C-23, C-32 to C-35, C-37, C-44 to C-51 | T-04 to T-08, T-15 to T-18, T-20 to T-22, T-27, T-29 to T-32, T-40, T-43 to T-46, T-49, T-50, T-53, T-54, T-58, T-61, T-63, T-69 to T-73, T-77, T-79, T-81, T-83 to T-85 |
| M5        | V-54                                                                                           | P-47                                                                                                                     | C-40                                           | T-11, T-42                                                                                                                                                               |
| M6        | V-09, V-19, V-27, V-29 to V-42, V-52                                                           | P-08, P-10, P-12, P-33, P-34, P-37 to P-39, P-42, P-43, P-49                                                             | C-24 to C-31, C-36                             | T-09, T-19, T-23, T-25, T-26, T-33 to T-37, T-41, T-51, T-55 to T-57, T-59, T-60, T-62, T-64 to T-66, T-74 to T-76, T-86                                                 |

Each milestone ships with its tests and documentation (project rule: code, tests, documentation), and the rule examples
of every touched rule pass `check_fixers`.

## 12. Decisions

| ID         | Topic              | Decision                                                                                                                                                                        | Status      |
|------------|--------------------|---------------------------------------------------------------------------------------------------------------------------------------------------------------------------------|-------------|
| `FIXES-01` | Defects first      | M0 (D-01 to D-12) ships with the pending releases, before any new fix                                                                                                           | implemented |
| `FIXES-02` | Unsafe proofs      | An unsafe fix proves its own edit with a named proof before it is proposed                                                                                                      | implemented |
| `FIXES-03` | Mixed batches      | The safe fixes of a mixed batch are verified with `same_program` (C1)                                                                                                           | implemented |
| `FIXES-04` | Regression check   | A fix MUST NOT raise the count of any automatic rule of its ruleset in the file (C3)                                                                                            | implemented |
| `FIXES-05` | Applicability      | A fixer of a safe check MAY return an unsafe fallback fix (C4)                                                                                                                  | implemented |
| `FIXES-06` | Project view       | `FixContext` gives fixers a read-only project view and the project settings (C5)                                                                                                | implemented |
| `FIXES-07` | Multi-file fixes   | A fix MAY edit several files, applied, journalled and rolled back together (C6)                                                                                                 | implemented |
| `FIXES-08` | Renames            | Renames ship in-file first (M3), across files only after C6 (M5)                                                                                                                | implemented |
| `FIXES-09` | Case converter     | One name-case converter in `jccs_api`, shared by every language (C7)                                                                                                            | implemented |
| `FIXES-10` | File renames       | File and directory renames stay out of scope                                                                                                                                    | implemented |
| `FIXES-11` | Heuristic checks   | A heuristic check gets a fix only as a review item fix                                                                                                                          | implemented |
| `FIXES-12` | Safe promotion     | Fixes the audits prove become safe: `remove_semicolon`, the `strict_equality` subset, `cpp:punctuation_operator`, `cpp:float_literal`, `cpp:digit_separators` with their proofs | implemented |
| `FIXES-13` | No `TODO`          | No fix writes `TODO`                                                                                                                                                            | implemented |
| `FIXES-14` | E722 replacement   | PYPEP8-E722 writes `except BaseException:` (same semantics), pep8 only                                                                                                          | implemented |
| `FIXES-15` | `define_to_enum`   | V-35 exists, with every skip of its row                                                                                                                                         | implemented |
| `FIXES-16` | Public API renames | A public name is renamed across files only when the project index lists every reference                                                                                         | implemented |
| `FIXES-17` | Code line wrapping | `cpp:wrap_line` stays out of scope: where to break a code line is a human choice                                                                                                | rejected    |
| `FIXES-18` | Scope resolvers    | The scope resolvers stay per language; only the case converter is shared (C7)                                                                                                   | implemented |

## 13. Invariants and limits

INVARIANT: a safe fix keeps what the verifier of its language compares, inside a mixed batch too (C1, `engine.py:_try`).
INVARIANT: an unsafe fix is proposed only when its named proof passes (FIXES-02, `Fixer.proof`).
INVARIANT: no fix raises the count of an automatic rule of its ruleset in the file (C3, `engine.py:_rule_counts`).
INVARIANT: no fix writes `TODO` (FIXES-13, the JarTest of each template fixer).
LIMIT:     a proof shows what the edit changes in the tree or the tokens, not what the program does at run time; fixes
           whose meaning depends on types (`len_truth`, `cpp:simplify_condition`, `explicit_coercion`) stay unsafe.
LIMIT:     no fix needs a type checker; the checks that would need one are in section 10.
TODO:      done in plan 36 (POLISH-08): V-27 (`sizeof_field`) and the `sizeof(type)` form of V-19, once the C parser
           reads a type name as a call argument (`sources/analysis/parser.py:_parse_argument`).
TODO:      done in plan 31 (FIXQ-04): P-45 keyword arguments of public functions in callers of other files
           (PYPEP8-N803), resolved through the imports (`symbols.plan_argument_rename`).
LIMIT:     a project-scoped rule is counted on the project with the fixed file replaced: +13 % engine time on 1000 C
           files with project-scoped rules (`devs/docs/sources/fixers.md` §6.3).
LIMIT:     the ruleset-wide check (C3) runs the whole plan once per batch: +19 % engine time on 1000 C files whose
           fixes are all accepted; a rejected batch is retried by halves (`devs/docs/sources/fixers.md` §6.3).
LIMIT:     PYPEP8-E714 reports `not x is y` only when `x` is one word, as pycodestyle does, so `not (a or b) is b` is
           not reported nor fixed, though `compare_singleton` rewrites it (`primitives/code.py:Comparisons._not_is`).
LIMIT:     `python:sort_imports` (P-40) keeps the comments above the first import at the head of the block: a licence
           header and a comment about that import cannot be told apart.
LIMIT:     `bindings_proof` aligns tokens kept, renamed or inserted (`align_tokens`); other token changes fail it (TS2).
LIMIT:     a rename of a public API name cannot see users outside the project (FIXES-16).
LIMIT:     file and directory renames stay outside the fix model (FIXES-10).
LIMIT:     the counts of section 1 are the audits' of 2026-12-13; rule changes after that date are not counted.

## 14. Open questions

None: the questions of the draft are answered by FIXES-14 to FIXES-18.
