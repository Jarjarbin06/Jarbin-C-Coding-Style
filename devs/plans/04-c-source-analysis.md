# 04 — C Source Analysis

|                     |                                                                      |
|---------------------|----------------------------------------------------------------------|
| **Status**          | Draft v0.1 — proposal for review; **contains a go/no-go spike (S1)** |
| **Date**            | 2026-11-30                                                           |
| **Depends on**      | 01 Core architecture                                                 |
| **Feeds**           | 03, 06, 07, 09, 11                                                   |
| **Decision prefix** | `SRC-`                                                               |

> **Implementation note (2026-12-03).** SRC-01 was implemented as a hand-written, error-tolerant recursive-descent
> parser (`sources/analysis/parser.py`); tree-sitter is not used and is not a dependency, so SRC-02, the
> `SyntaxProvider` interface and the tree-sitter risks below do not apply. See `devs/docs/sources/analysis.md`.

## 1. Purpose and scope

Roadmap definition: *decide how source files are read, tokenized, parsed and analyzed; determine whether to use a C parser, compiler frontend or custom analysis.*

JCCS is a **style** checker, not a compiler or a bug finder. The analysis layer must therefore preserve everything a compiler discards: whitespace, comments, line structure, preprocessor directives, exact positions.

**Non-goals:** type checking, macro expansion, build-system integration, cross-translation-unit semantics, analysis that needs include paths or compile flags.

## 2. Requirements

| #  | Requirement                                                                                         | Why                                                                       |
|----|-----------------------------------------------------------------------------------------------------|---------------------------------------------------------------------------|
| R1 | **Lossless**: whitespace, comments, newlines and directives are visible                             | Layout rules (indentation, spacing, trailing blanks, line length, braces) |
| R2 | Works on **incomplete, non-compiling code** and code with unknown macros                            | Students and CI run on work in progress                                   |
| R3 | No dependency on headers, `-I` flags or a compilation database                                      | Zero-config checking                                                      |
| R4 | Exact source positions (line, column, offset, end)                                                  | Diagnostics, SARIF, fixes                                                 |
| R5 | Deterministic and side-effect free                                                                  | Caching, parallelism (plan 09)                                            |
| R6 | Easy to install on Epitech machines, CI images and laptops                                          | Adoption                                                                  |
| R7 | Fast enough for 100k LOC in seconds, in Python                                                      | Plan 09 budgets                                                           |
| R8 | Structural facts: functions, parameters, bodies, declarations, control statements, includes, macros | Rules in `functions`, `variables`, `naming`, `headers`, `pointers`        |

## 3. Analysis layers

Layers are computed **lazily**, and only up to the layer needed by the selected rules (plan 03 scopes).

| Layer | Name    | Content                                                                                        | Typical rules                                  |
|-------|---------|------------------------------------------------------------------------------------------------|------------------------------------------------|
| L0    | File    | path, size, encoding, BOM, EOL style, extension, basename                                      | file naming, forbidden files                   |
| L1    | Text    | physical lines, line index, visual-column map                                                  | line length, trailing spaces, final newline    |
| L2    | Tokens  | lossless token stream                                                                          | spacing, keywords, operators, indentation      |
| L3    | Syntax  | concrete syntax tree with error nodes                                                          | function length, nesting, braces, declarations |
| L4    | Model   | symbol facts: functions, params, globals, typedefs, structs, enums, macros, includes, comments | naming, argument counts, header contents       |
| P     | Project | file list and small cross-file facts (include graph, header/source pairing)                    | repository contents, file coherence            |

## 4. Options considered

| Option                                                     | Layout fidelity      | Comments    | Tolerates macros/errors   | Needs headers/flags      | Install friction                    | Semantic power | Verdict                                                                                                                  |
|------------------------------------------------------------|----------------------|-------------|---------------------------|--------------------------|-------------------------------------|----------------|--------------------------------------------------------------------------------------------------------------------------|
| A. Regex / line-based only                                 | poor structure       | partial     | yes                       | no                       | none                                | none           | Too fragile beyond line rules                                                                                            |
| B. **Custom lossless lexer** + heuristic structure scanner | excellent            | yes         | yes                       | no                       | none                                | low-medium     | Needed regardless (L1-L2)                                                                                                |
| C. **tree-sitter-c** (Python bindings)                     | good (needs mapping) | yes         | **yes** (error nodes)     | no                       | native wheels (verify per platform) | medium         | Strong candidate for L3                                                                                                  |
| D. `pycparser`                                             | loses layout         | **dropped** | rejects non-standard code | needs preprocessed input | pure Python                         | medium         | Unsuitable (R1, R2, R3)                                                                                                  |
| E. libclang / clang frontend                               | loses layout         | partial     | needs flags               | **yes**                  | heavy native dependency             | high           | Unsuitable (R3, R6)                                                                                                      |
| F. External token-based tool (Vera++-style)                | good                 | yes         | yes                       | no                       | external binary                     | low            | Reference point only; the official Epitech checker is understood to be token-based on such a tool (verify before citing) |

## 5. Recommendation (pending spike S1)

**Hybrid (SRC-01):**

1. A **hand-written, lossless lexer** in `analysis/lexer.py` for L1-L2, owned by JCCS. Lossless invariant: concatenating token texts reproduces the file exactly (property-tested, plan 11).
2. **tree-sitter-c** behind a small `SyntaxProvider` interface for L3, because function boundaries, nesting and declarations are error-prone to infer heuristically.
3. A `SourceModel` builder (L4) that walks the tree once and produces symbol facts.

**No silent degraded mode (SRC-02):** if tree-sitter cannot be imported, `check` exits 4 with an actionable message rather than quietly running fewer rules — otherwise the same commit could pass on one machine and fail on another. If the spike rejects tree-sitter, fall back to option B only (custom structure scanner), accepting a smaller rule set, and revisit.

### Spike S1 (timebox: 2-3 days) — acceptance criteria

| Check           | Pass condition                                                                                                                                                     |
|-----------------|--------------------------------------------------------------------------------------------------------------------------------------------------------------------|
| Installation    | Prebuilt wheels install with pip on: Linux x86_64 and arm64, macOS arm64, and the Epitech target environment (confirm which OS/Python is used); no compiler needed |
| Speed           | Parse >= 200k LOC/min single core on the benchmark corpus (plan 09)                                                                                                |
| Error tolerance | On the "hostile" corpus (section 9), error nodes stay local; function boundaries remain correct for >= 95% of functions                                            |
| Macros          | Statement-like macros and `FOR_EACH(x) { ... }` do not corrupt neighbouring functions                                                                              |
| Positions       | Byte-to-code-point column mapping verified on non-ASCII identifiers/strings                                                                                        |
| Memory          | Peak RSS growth per file is bounded (tree released after rules run)                                                                                                |
| Packaging       | Works in the Docker image and zipapp/standalone options (plan 12)                                                                                                  |

Decision gate: all "must" rows pass -> adopt; otherwise fall back as described.

## 6. Reading sources

| Concern         | Decision                                                                                                                                                 |
|-----------------|----------------------------------------------------------------------------------------------------------------------------------------------------------|
| Read mode       | Read bytes, detect BOM, decode (UTF-8 expected)                                                                                                          |
| Invalid UTF-8   | Decode with `surrogateescape`; emit `jccs/encoding` diagnostic (severity configurable); never crash (SRC-05)                                             |
| EOL             | Detect LF / CRLF / CR / mixed; expose per-line EOL; line splitting uses the detected style, never `str.splitlines` (which also splits on form feed etc.) |
| Tabs            | Tabs are preserved in tokens; **visual column** is computed with a configurable `tab_width`                                                              |
| Size / binary   | Skip files above a size cap (default 1 MiB, configurable) and files containing NUL bytes; emit an `info` diagnostic (SRC-07)                             |
| Generated files | Skip files whose first lines match configurable "generated / do not edit" markers                                                                        |
| Symlinks        | Not followed by default; cycles impossible; links pointing outside root ignored (SRC-08)                                                                 |
| File kinds      | `.c`, `.h` by default; additional extensions via config; `Makefile` handled only by project-scope rules                                                  |

## 7. Positions

- Public location model: `(line, column, end_line, end_column)`, **1-based lines, 1-based columns counted in Unicode code points**. This matches SARIF and GitHub annotations.
- Internally: character offsets into the decoded text; the original bytes are retained so fixers can write back exactly (plan 07).
- Second metric, **visual column** (tab stops at `tab_width`), used only by width and indentation rules. Rules must say which metric they use.
- tree-sitter reports byte offsets; `analysis/` owns the conversion and tests it with multibyte input.

## 8. Lexer specification

Token kinds: `identifier`, `keyword`, `number` (preprocessing-number), `string`, `char`, `punctuator`, `whitespace` (spaces/tabs), `newline`, `comment` (line/block), `directive` (`#` + name), `header_name` (`<...>` after `#include`), `line_splice` (backslash-newline), `unknown`.

- **Never raises.** Unterminated strings/comments and stray bytes become `unknown`/partial tokens with a flag.
- Line splices are modelled explicitly so a token can span physical lines while rules still see physical lines.
- Trigraphs are not interpreted; digraphs are ordinary punctuators.
- Implementation: a single compiled master regular expression with named groups (fast in CPython); revisit with C extension/mypyc only if plan 09 budgets are missed (PERF-05).
- Token objects use `__slots__` (memory).

## 9. Preprocessor and macros (SRC-03)

- **No preprocessing and no macro expansion.** Code is analysed *as written*.
- Directives are first-class tokens/nodes: `#include`, `#define` (name, parameters, body), conditional blocks, include guards, `#pragma`.
- All branches of conditional blocks are analysed as written.
- Unknown macro invocations that look like calls parse as calls; constructs the grammar cannot parse become **error regions**. Each `AnalysisUnit` lists its error regions; rules can skip them (plan 03).
- `AnalysisUnit.confidence` records `full | partial`; when `partial`, an `info` diagnostic `jccs/syntax-error` is emitted once per file (plan 06).

## 10. Model facts (L4)

Functions (name, parameters, return type text, body span, line count, nesting depth), global variables, typedefs, structs/unions/enums, macros, includes, comments (kind, position, attached node when determinable), identifiers classified by declaration kind, control statements (`if`, `for`, `while`, `switch`, `goto`, ternary).

Project facts (P): file list, per-file function counts, include graph (direct includes only), header/source pairing, include-guard presence.

## 11. Interfaces (sketch)

```python
def read_source(file: SourceFile, opts: ReadOptions) -> SourceText: ...
def tokenize(text: SourceText) -> TokenStream: ...
def parse(text: SourceText, tokens: TokenStream) -> SyntaxTree: ...
def build_model(unit: AnalysisUnit) -> SourceModel: ...

@dataclass(slots=True)
class AnalysisUnit:
    file: SourceFile
    text: SourceText                 # always (L0/L1)
    lines: LineIndex                 # L1
    tokens: TokenStream | None       # L2, lazy
    syntax: SyntaxTree | None        # L3, lazy
    model: SourceModel | None        # L4, lazy
    issues: tuple[AnalysisIssue, ...]
    confidence: Literal["full", "partial"]
```

Units are **not cached or pickled** (tree-sitter objects are not picklable); workers build them locally and return diagnostics only (plan 09).

## 12. Test corpus

| Corpus        | Content                                                                                                                                                                                                                  | Purpose                          |
|---------------|--------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------|----------------------------------|
| Clean         | Style-compliant projects                                                                                                                                                                                                 | No false positives               |
| Violations    | One violation per rule, annotated                                                                                                                                                                                        | True positives (plan 11 markers) |
| Hostile       | K&R definitions, GNU extensions, statement-like macros, `#include` inside functions, unterminated comments/strings, huge lines, deeply nested blocks, CRLF/CR/mixed EOL, BOM, UTF-8 identifiers, form feeds, empty files | Robustness                       |
| Real-world    | Pinned open-source C projects (downloaded by script, not committed)                                                                                                                                                      | Regression and performance       |
| Student-style | Typical Epitech-style projects (`my_*` functions, `libmy`, Makefiles)                                                                                                                                                    | Target audience                  |

Differential testing against the official Epitech checker is described in plans 10 and 11.

## 13. Decisions register

| ID     | Decision                 | Options                                                   | Recommendation                                                            | Status   |
|--------|--------------------------|-----------------------------------------------------------|---------------------------------------------------------------------------|----------|
| SRC-01 | Parsing strategy         | Custom only / tree-sitter / pycparser / libclang / hybrid | Hybrid: custom lossless lexer + tree-sitter-c, pending S1                 | Proposed |
| SRC-02 | tree-sitter availability | Optional with fallback / hard dependency                  | Hard dependency, no silent degraded mode                                  | Proposed |
| SRC-03 | Preprocessor             | Expand macros / analyse as written                        | As written                                                                | Proposed |
| SRC-04 | Column semantics         | Bytes / code points / visual                              | Code points publicly; visual column as a separate metric with `tab_width` | Proposed |
| SRC-05 | Encoding policy          | Strict failure / tolerant + diagnostic                    | Tolerant, `jccs/encoding` diagnostic                                      | Proposed |
| SRC-06 | Layer computation        | Eager / lazy by required layer                            | Lazy                                                                      | Proposed |
| SRC-07 | File size cap            | None / 1 MiB default                                      | 1 MiB default, configurable                                               | Proposed |
| SRC-08 | Symlinks                 | Follow / ignore                                           | Ignore by default                                                         | Proposed |

## 14. Risks

| Risk                                                | Impact                       | Mitigation                                                               |
|-----------------------------------------------------|------------------------------|--------------------------------------------------------------------------|
| tree-sitter wheels unavailable on a target platform | Blocks adoption there        | Spike S1; document supported platforms; standalone build bundling wheels |
| Grammar updates change trees between versions       | Behaviour drift              | Pin exact versions; upgrade only with corpus regression run              |
| Heuristic structure scanner (fallback) rots         | False positives              | Keep it minimal; prefer dropping a rule to guessing                      |
| Column mapping bugs on multibyte text               | Wrong locations, wrong fixes | Property tests on random Unicode                                         |
| Pure-Python lexer too slow                          | Misses plan 09 budgets       | Master-regex design first; measure before optimising                     |

## 15. Planning tasks and exit criteria

- [ ] Run spike S1 and record the result as an ADR.
- [ ] Define `LineView`, `TokenView`, `SyntaxView`, `FileInfo`, `ProjectIndex` with plan 03.
- [ ] Write the lexer specification as a table of token regexes plus the losslessness property.
- [ ] Assemble the hostile and clean corpora (licences checked).
- [ ] Confirm the Epitech target environment (OS, Python, pip permissions).
- [ ] Decide `tab_width` default and how it is configured (plan 05).

**Exit criteria:** ADR for SRC-01/02 accepted; layer interfaces frozen; corpora available in `tests/fixtures/`.

## 16. Open questions

1. Is analysing `Makefile` content in scope (some official rules concern it), or only its presence and name?
2. Should macro-heavy code be analysed under a "lenient" mode with fewer syntax rules, or always the same?
3. What is the policy for files in `third_party/` or `lib/` directories — config exclusion only?
