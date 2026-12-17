# 04: C source analysis

Code:    sources/analysis/, sources/engine/scanner.py, sources/languages/c/frontend.py
Plans:   01-core-architecture.md, 03-rule-system.md, 06-diagnostic-system.md, 07-automatic-fixing.md, 09-performance.md,
         11-testing-and-quality-assurance.md, 20-language-frontends.md
Checked: 2026-12-17
Status:  implemented
Version: 2.0.0
Prefix:  SRC-

How C source files are read, tokenised, parsed and modelled: a hand-written lossless lexer and a hand-written
error-tolerant parser, without preprocessing and without a third-party parser.

## 1. Purpose and scope

Roadmap definition: decide how source files are read, tokenised, parsed and analysed; determine whether to use a C
parser, compiler frontend or custom analysis.

JCCS is a style checker, not a compiler or a bug finder. The analysis layer MUST therefore preserve everything a
compiler discards: whitespace, comments, line structure, preprocessor directives, exact positions.

Non-goals: type checking, macro expansion, build-system integration, analysis that needs include paths or compile
flags. Cross-file facts are limited to what the rules of 03-rule-system.md §10 need (typedefs, symbols, calls,
includes).

The code is described in `devs/docs/sources/analysis.md`; this plan keeps the requirements, the options and the
decisions.

Since 3.0.0 (20-language-frontends.md, LANG-10), this analysis is the C frontend,
`sources/languages/c/frontend.py:CFrontend`, behind `LanguageFrontend`, with byte-identical results. Its hooks wrap
the existing functions (`hints`: `lexical_typedef_names`; `analyse`: `build_unit`; `facts`: `extract_facts`; `link`:
the indexes of `ProjectContext`; `dependency_digest`; `verifier`: `whitespace_only`, `syntax_health`).
`sources/analysis/` keeps the lexer, parser, directives, unit and facts as the internals of the C frontend. The
generic model is `sources/languages/model.py` (`Position` and the `Token`, `Node`, `Facts` protocols) and
`sources/languages/frontend.py:Unit` (plan 20 §5.1, §9.1); the concrete `SourceFile` and `Line` stay in
`sources/analysis/source.py`, which every frontend imports. Token and node kinds are strings, the C enums `TokenKind`
and `NodeKind` stay as `StrEnum`s with the same values (API-05). Makefiles get `MakeFrontend` with the `TEXT` layer
only (SRC-09 unchanged). Nothing in sections 2 to 12 changes in substance (SRC-10).

## 2. Requirements

| ID   | Requirement                                                                                         | Why                                                                       |
|------|-----------------------------------------------------------------------------------------------------|---------------------------------------------------------------------------|
| `R1` | Lossless: whitespace, comments, newlines and directives are visible                                 | Layout rules (indentation, spacing, trailing blanks, line length, braces) |
| `R2` | Works on incomplete, non-compiling code and code with unknown macros                                | Students and CI run on work in progress                                   |
| `R3` | No dependency on headers, `-I` flags or a compilation database                                      | Zero-config checking                                                      |
| `R4` | Exact source positions (line, column, offset, end)                                                  | Diagnostics, SARIF, fixes                                                 |
| `R5` | Deterministic and side-effect free                                                                  | Caching (09-performance.md)                                               |
| `R6` | Easy to install on Epitech machines, CI images and laptops                                          | Adoption                                                                  |
| `R7` | Fast enough for 100k LOC in seconds, in Python                                                      | 09-performance.md budgets                                                 |
| `R8` | Structural facts: functions, parameters, bodies, declarations, control statements, includes, macros | Rules of 03-rule-system.md                                                |

## 3. Analysis layers

Layers are computed lazily, only up to the layer needed by the selected rules (`sources/enums.py:Layer`,
`sources/engine/plan.py:ActivePlan`).

| Layer        | Content                                                                                                           | Code                                                      | Typical rules                                  |
|--------------|-------------------------------------------------------------------------------------------------------------------|-----------------------------------------------------------|------------------------------------------------|
| `REPOSITORY` | Path, size, file kind, raw bytes, binary flag                                                                     | `sources/engine/scanner.py`, `sources/analysis/source.py` | file naming, forbidden files                   |
| `TEXT`       | Decoded text, BOM, physical lines with their end of line, visual columns                                          | `sources/analysis/source.py:SourceFile`                   | line length, trailing spaces, final newline    |
| `TOKENS`     | Lossless token stream, directives, macros, includes                                                               | `sources/analysis/lexer.py`, `directives.py`              | spacing, keywords, directives, include guards  |
| `SYNTAX`     | Syntax tree with `ERROR` nodes, contexts, per-file facts (functions, prototypes, variables, typedefs, calls)      | `sources/analysis/parser.py`, `unit.py:CUnit`             | function length, nesting, braces, declarations |
| `PROJECT`    | Cross-file indexes built from `FileFacts`: definitions, prototypes, calls, references, typedefs, macros, includes | `sources/analysis/project.py:ProjectContext`              | linkage, const-correctness, typedef resolution |

The model layer of the first draft (symbol facts) is part of `SYNTAX`: `sources/analysis/unit.py:build_unit` extracts
the facts during the same walk that indexes the tree.

## 4. Options considered

| Option                                           | Layout fidelity      | Comments | Tolerates macros and errors | Needs headers or flags   | Install friction           | Semantic power | Verdict                                                                                                   |
|--------------------------------------------------|----------------------|----------|-----------------------------|--------------------------|----------------------------|----------------|-----------------------------------------------------------------------------------------------------------|
| A. Regex or line-based only                      | poor structure       | partial  | yes                         | no                       | none                       | none           | Too fragile beyond line rules                                                                             |
| B. Custom lossless lexer and hand-written parser | excellent            | yes      | yes (error regions)         | no                       | none                       | medium         | Chosen (`SRC-01`)                                                                                         |
| C. tree-sitter-c (Python bindings)               | good (needs mapping) | yes      | yes (error nodes)           | no                       | native wheels per platform | medium         | Rejected (`SRC-02`): native dependency, byte offsets, grammar drift                                       |
| D. `pycparser`                                   | loses layout         | dropped  | rejects non-standard code   | needs preprocessed input | pure Python                | medium         | Unsuitable (`R1`, `R2`, `R3`)                                                                             |
| E. libclang or clang frontend                    | loses layout         | partial  | needs flags                 | yes                      | heavy native dependency    | high           | Unsuitable (`R3`, `R6`)                                                                                   |
| F. External token-based tool (Vera++ style)      | good                 | yes      | yes                         | no                       | external binary            | low            | Reference point only; the official Epitech checker is understood to be token-based (verify before citing) |

The first draft recommended a hybrid (custom lexer plus tree-sitter-c behind a `SyntaxProvider` interface) behind a
go/no-go spike S1 (wheels on every target, 200k LOC/min, local error nodes, macros, byte-to-code-point mapping,
memory, packaging). The hand-written parser met the needs of every rule of 03-rule-system.md without a native
dependency, so tree-sitter, the `SyntaxProvider` interface and spike S1 were dropped.

## 5. Chosen design (SRC-01)

1. A hand-written, lossless lexer (`sources/analysis/lexer.py:tokenize`) for the `TOKENS` layer. Lossless
   invariant: concatenating the token texts rebuilds the decoded text exactly.
2. A hand-written, error-tolerant recursive-descent parser (`sources/analysis/parser.py:Parser`) over the
   significant tokens outside directive lines, for the `SYNTAX` layer. A region it cannot parse becomes an `ERROR`
   node that ends after a balanced `{...}` block or a top-level `;`, and parsing resumes.
3. A unit builder (`sources/analysis/unit.py:build_unit`) that indexes the tree once and extracts the facts, and a
   project context (`sources/analysis/project.py:build_project_context`) whose cross-file indexes come from the
   per-file facts only.
4. Every file is lexed before any file is parsed, so a file MAY use a typedef declared in another file. Typedef
   names decide declarations versus expressions (`sources/analysis/parser.py:is_type_name`): project typedefs,
   standard names and the `_t` suffix.

No silent degraded mode: the parser is pure Python and always available, so the same commit gives the same result on
every machine.

## 6. Reading sources

| Concern         | Decision                                                                                                                                                                  | State                                                                     |
|-----------------|---------------------------------------------------------------------------------------------------------------------------------------------------------------------------|---------------------------------------------------------------------------|
| Read mode       | Read bytes (`sources/engine/scanner.py:load_files`), remove a UTF-8 BOM (`has_bom` set), decode UTF-8                                                                     | implemented                                                               |
| Invalid UTF-8   | Decode with `surrogateescape`; emit a `jccs/encoding` diagnostic; never crash (`SRC-05`)                                                                                  | implemented, severity fixed at `minor`                                    |
| End of line     | Detect `\n`, `\r\n`, `\r` per line; line splitting uses them, never `str.splitlines` (which also splits on form feed)                                                     | implemented (`source.py:split_lines`)                                     |
| Tabs            | Tabs are kept in tokens; the visual column is computed with a `tab_width` argument of the rule                                                                            | implemented (`source.py:visual_width`)                                    |
| Size            | Files above `max_file_size` (default 1 MiB, `[jccs]` config key) are listed but not loaded; `jccs/file-skipped` (`info`) (`SRC-07`)                                       | implemented                                                               |
| Binary          | Files with a NUL byte get `binary` set and empty text                                                                                                                     | implemented, no diagnostic                                                |
| Generated files | Skip files whose first lines match configurable "generated / do not edit" markers                                                                                         | not built                                                                 |
| Symlinks        | Not followed; links are not files of the project (`SRC-08`)                                                                                                               | implemented (`scanner.py`)                                                |
| File kinds      | `.c`, `.h`, `.mk` by extension, `Makefile`, `makefile`, `GNUmakefile` by name, `other` for the rest (`source.py:detect_file_kind`); only `c` and `h` are lexed and parsed | implemented; since 3.0.0 `[files]` maps other globs to a C kind (LANG-04) |

## 7. Positions

- Public location model: `(line, column, end_line, end_column)`, 1-based lines, 1-based columns counted in Unicode
  code points. This matches SARIF and GitHub annotations.
- Internally: character offsets into the decoded text (`SourceFile.position`); the original bytes are kept so fixers
  write back exactly (07-automatic-fixing.md). `SourceFile.char_offset_of_byte` maps byte offsets of byte-level regex
  checks to characters.
- Second metric, the visual column (tab stops at `tab_width`), used only by width and indentation rules. Rules MUST
  say which metric they use.

## 8. Lexer

Token kinds (`sources/enums.py:TokenKind`): `identifier`, `keyword`, `number` (preprocessing number), `string`,
`char`, `punctuator`, `whitespace` (spaces and tabs), `newline`, `comment` (line and block), `directive` (`#` and
name), `header_name` (`<...>` after `#include`), `line_splice` (backslash-newline), `unknown`.

- The lexer never raises. Unterminated strings, chars and comments are tokens with `terminated` false; stray bytes
  become `unknown`.
- Line splices are explicit tokens, so a token MAY span physical lines while rules still see physical lines.
- Trigraphs are not interpreted; digraphs are ordinary punctuators.
- Implementation: one compiled master regular expression with named groups
  (`sources/analysis/lexer.py:TOKEN_PATTERN`) and a state machine for directives and `#define` bodies (flags
  `in_directive`, `in_macro_body`).
- Tokens are frozen dataclasses with slots (`sources/analysis/tokens.py:Token`).

## 9. Preprocessor and macros (SRC-03)

- No preprocessing and no macro expansion: code is analysed as written.
- Directives are first-class: `sources/analysis/directives.py` groups each `#` line into a `Directive` (name,
  operand, conditional nesting depth, continuation) and derives `MacroDefinition` and `Include`.
- Every branch of a conditional block is analysed as written.
- Unknown macro invocations that look like calls parse as opaque calls (`Parser._parse_opaque_call`); constructs the
  grammar cannot parse become `ERROR` nodes. A unit lists its error regions and its `confidence` (`full` or
  `partial`); when syntax checks are selected, one `jccs/syntax-error` (`info`) is emitted per file with errors
  (06-diagnostic-system.md).

## 10. Model facts

Per file (`sources/analysis/unit.py:CUnit`): functions (name, storage, parameters, body span), prototypes,
variables, typedefs, calls, references, comments, directives, macros, includes, and the context of every token and
node (`file_scope`, `function_header`, `function_body`, `control_header`, `for_header`, `condition`,
`preprocessor`, `macro_body`, `comment`, `string`).

Per project (`sources/analysis/project.py:ProjectContext`): files by path, lazy units, typedef names, and indexes by
name of definitions, prototypes, calls, references, variables, typedefs, macros, plus includes by path and the
transitive included files. The facts (`sources/analysis/facts.py:FileFacts`) are plain JSON data without paths,
lines or nodes, so the result cache stores them (09-performance.md).

## 11. Interfaces

| Symbol                                                         | Role                                                                  |
|----------------------------------------------------------------|-----------------------------------------------------------------------|
| `sources/analysis/source.py:build_source_file`                 | Bytes to `SourceFile` (decoded text, lines, kind, flags); never fails |
| `sources/analysis/lexer.py:tokenize`                           | Text to the lossless token stream                                     |
| `sources/analysis/parser.py:parse_tokens`                      | Tokens to the `TRANSLATION_UNIT` node and the `ERROR` nodes           |
| `sources/analysis/unit.py:build_unit`                          | One `CUnit`: tree, indexes, facts, contexts                           |
| `sources/analysis/facts.py:extract_facts`                      | `CUnit` to `FileFacts`                                                |
| `sources/analysis/project.py:build_project_context`            | Contents (and cached facts) to `ProjectContext`                       |
| `sources/analysis/project.py:ProjectContext.dependency_digest` | Hash of the cross-file facts a check on one file may read             |

Units are not cached or pickled; the cache keeps `FileFacts` and lexical typedef names, and a unit is built on first
access (`sources/analysis/project.py:LazyUnits`).

## 12. Test corpus

| Corpus        | Content                                                                                                                                                                                                                              | Purpose                                                |
|---------------|--------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------|--------------------------------------------------------|
| Clean         | Style-compliant projects                                                                                                                                                                                                             | No false positives                                     |
| Violations    | One violation per rule, annotated                                                                                                                                                                                                    | True positives (rule examples, 03-rule-system.md §6.5) |
| Hostile       | K&R definitions, GNU extensions, statement-like macros, `#include` inside functions, unterminated comments and strings, huge lines, deeply nested blocks, CRLF/CR/mixed end of line, BOM, UTF-8 identifiers, form feeds, empty files | Robustness                                             |
| Real-world    | Pinned open-source C projects (downloaded by script, not committed)                                                                                                                                                                  | Regression and performance                             |
| Student-style | Typical Epitech-style projects (`my_*` functions, `libmy`, Makefiles)                                                                                                                                                                | Target audience                                        |

Differential testing against the official Epitech checker is described in 10-integrations.md and
11-testing-and-quality-assurance.md.

## 13. Risks

| Risk                                             | Impact                             | Mitigation                                                                     |
|--------------------------------------------------|------------------------------------|--------------------------------------------------------------------------------|
| Hand-written parser misreads unusual but valid C | False positives                    | Error recovery per region; hostile corpus; prefer dropping a check to guessing |
| Unknown typedefs from unseen headers             | Declarations parsed as expressions | Project-wide typedef names, standard names, `_t` suffix                        |
| Column mapping bugs on multibyte text            | Wrong locations, wrong fixes       | Offsets in code points; tests with multibyte input                             |
| Pure-Python lexer and parser too slow            | Misses 09-performance.md budgets   | Master-regex lexer; result cache since 2.1.0; measure before optimising        |

## 14. Decisions

| ID       | Topic              | Decision                                                                                                                                                | Status      |
|----------|--------------------|---------------------------------------------------------------------------------------------------------------------------------------------------------|-------------|
| `SRC-01` | Parsing strategy   | Hand-written lossless lexer and hand-written error-tolerant recursive-descent parser                                                                    | implemented |
| `SRC-02` | tree-sitter        | Not used and not a dependency; the hybrid design and spike S1 are dropped                                                                               | rejected    |
| `SRC-03` | Preprocessor       | Analyse as written; no expansion, every conditional branch parsed                                                                                       | implemented |
| `SRC-04` | Column semantics   | Code points publicly; visual column as a separate metric with `tab_width`                                                                               | implemented |
| `SRC-05` | Encoding policy    | Tolerant decoding with `surrogateescape` and a `jccs/encoding` diagnostic                                                                               | implemented |
| `SRC-06` | Layer computation  | Lazy, up to the highest layer of the selected rules; units built on first access                                                                        | implemented |
| `SRC-07` | File size cap      | 1 MiB default, `max_file_size` config key; skipped files reported as `jccs/file-skipped`                                                                | implemented |
| `SRC-08` | Symlinks           | Not followed                                                                                                                                            | implemented |
| `SRC-09` | Makefiles          | Text only: Makefiles are never lexed or parsed; rules C-G1, C-F3 and (3.4.0) C-G6 read their text                                                       | implemented |
| `SRC-10` | C frontend (3.0.0) | This analysis is the C frontend behind `LanguageFrontend`; the generic model (protocols) is `sources/languages/model.py`; behaviour unchanged (LANG-10) | implemented |

## 15. Invariants and limits

INVARIANT: tokenising is lossless; token texts rebuild the decoded text (`JT_ANALYSIS_JCCS_Lexer`,
`sources/selftest/cases.py:lexer_lossless`).
INVARIANT: no function of `sources/analysis/` raises on file content; bad input becomes flags, tokens or `ERROR`
nodes (`devs/docs/sources/analysis.md`).
INVARIANT: offsets and columns count code points of the decoded text, not bytes.
LIMIT:     `sources/analysis/` reads no file, but imports more than `sources/enums.py` and the standard library:
           `sources/constants.py`, `sources/errors/config.py`, `sources/errors/control.py`,
           `sources/languages/kinds.py`, and `sources/languages/registry.py` inside `build_project_context`.
INVARIANT: a context built from cached facts gives the same diagnostics as one built by parsing every file
(`JT_facts_only_context_diagnostics`).
LIMIT:     no preprocessing: macros are not expanded, conditionals are not evaluated, includes are not read.
LIMIT:     a typedef from an unseen header is unknown unless it ends in `_t` or is a standard name; declarations
using it MAY parse as expressions.
LIMIT:     `jccs/encoding` has the fixed severity `minor`; it is not configurable (`sources/engine/runner.py`).
LIMIT:     a binary file (NUL byte) gets empty text and no diagnostic of its own.
LIMIT:     only files of the C kinds `c` and `h` get a `CUnit`; another extension becomes a C file only through
           `[files]` (`*.inl = c:header`, since 3.0.0, LANG-04).
TODO:      skip generated files by configurable markers (05-configuration-system.md).
TODO:      assemble the hostile, clean, real-world and student-style corpora (11-testing-and-quality-assurance.md).
TODO:      property tests of column mapping on random Unicode input (11-testing-and-quality-assurance.md).

## 16. Open questions

1. Should macro-heavy code be analysed in a lenient mode with fewer syntax checks, or always the same way?
2. Should `jccs/encoding` and binary files get configurable severities (06-diagnostic-system.md)?
