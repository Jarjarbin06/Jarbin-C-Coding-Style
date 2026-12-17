# 20: Language frontends

Code:    sources/languages/, sources/analysis/, sources/engine/, sources/fixers/engine.py, jccs_api/frontend.py
Plans:   01-core-architecture.md, 04-c-source-analysis.md, 07-automatic-fixing.md, 09-performance.md,
         18-addon-system.md, 19-public-api.md, 21-extension-registries.md, 27-typescript-addon.md
Checked: 2026-12-17
Status:  partial (shipped in 3.0.0; left: the per-language contexts of LANG-06 and the C engine path of LANG-10,
         TODO lines of section 12)
Version: 3.0.0
Prefix:  LANG-

How one engine checks several languages: each language is a frontend that turns its files into tokens, a syntax
tree and cross-file facts behind a common interface; C and Make become the two vanilla frontends.

## 1. Purpose and scope

Today the engine is language-neutral in its pipeline (discovery, plan, runner, outcome, reports, cache) but its
analysis is C only: `SourceFile.is_c_like`, `build_project_context`, `CUnit`, the C enums and the typedef
pre-pass are called directly by the engine, the cache, the fixer and the self-test. This plan puts every
language-specific step behind `LanguageFrontend` (LANG-01), without a second engine (LANG-02).

In scope: the frontend interface, file kinds and file assignment, the generic analysis model, the multi-language
project context, the engine dispatch, layers, syntax-error diagnostics, cache keys, fix verification, and the
move of C and Make behind the interface.

Out of scope: primitives and rule selection per language (plan 21), addon packaging (plan 18).

## 2. Why one engine

| Option                                      | Verdict  | Reason                                                                                                                                                                    |
|---------------------------------------------|----------|---------------------------------------------------------------------------------------------------------------------------------------------------------------------------|
| A second engine per language                | rejected | Duplicates plan, outcome, limits, reports, cache, history, fix journal; no single report for a mixed project                                                              |
| One engine, frontends per language (chosen) | accepted | The pipeline is already per file and per check; only analysis and primitives depend on the language                                                                       |
| Tree-sitter for every language              | rejected | A native dependency and grammar packages; the C parser is hand-written and error-tolerant by design (plan 04); an addon MAY still use tree-sitter inside its own frontend |

## 3. Languages and file kinds

### 3.1 Identity

A language has a name (`c`, `make`, `python`), a set of file kinds, and one frontend. A file kind is written
`<language>:<kind>`:

| Kind              | Files (vanilla)                                   | Short alias (kept from 2.2.0) |
|-------------------|---------------------------------------------------|-------------------------------|
| `c:source`        | `*.c`                                             | `c`                           |
| `c:header`        | `*.h`                                             | `h`                           |
| `make:makefile`   | `Makefile`, `makefile`, `GNUmakefile`, `*.mk`     | `make`                        |
| `other`           | every file no language claims                     | `other`                       |

- `FileKind` stops being a closed enum: `sources/languages/kinds.py:KindRegistry` holds every kind of every
  loaded language (LANG-03). The enum values `c`, `h`, `make`, `other` stay valid aliases in rule files and
  configuration forever (rule schemas 2 to 4).
- `<language>` alone in `applies_to` means every kind of that language (`applies_to = python`); `<language>:*` is the
  explicit form. The aliases win over a language name: `c` stays `c:source` (every C kind is `c, h` or `c:*`) and
  `make` stays `make:makefile`, so 2.2.0 files keep their meaning. `any` keeps meaning every kind including `other`.

### 3.2 Claims

A language claims files with:

| Claim           | Example                        | Strength                                       |
|-----------------|--------------------------------|------------------------------------------------|
| exact file name | `Makefile`                     | 3                                              |
| glob            | `*.c`, `*.pyi`, `src/**/*.inl` | 2                                              |
| shebang         | `#!/usr/bin/env python3`       | 1 (only for files without a claimed extension) |

### 3.3 Assignment

`sources/languages/kinds.py:assign_kind(path, head, registry=, languages=, files=) -> str` (the kind), in order:

1. `[files]` of `.jccs.ini` (plan 18, section 7.2): first matching glob wins (LANG-04). The value is `<language>`
   (the first kind the language declares), `<language>:<kind>` (`*.inl = c:header`), or `none`: the file is `other`
   for every language but stays in the project, so repository rules still see it (unlike `exclude`) (LANG-12).
2. The strongest claim among the loaded languages; between equal claims of the kinds of one language, the most
   specific pattern (most literal characters: `*.d.ts` over `*.ts`, plan 27 §6, JCCS 3.4.0).
3. Equal strongest claims from two languages: the vanilla language wins over an addon; between two addons, the
   run stops with `AddonConflictError` naming the file pattern and both addons, and the hint to add a `[files]`
   entry (LANG-05). The conflict is detected once per pattern at registry build time, not per file.
4. Nothing claims the file: `other`.

Example: `jccs-cpp` claims `*.h` with strength 2, vanilla C too. Vanilla wins; a C++ project writes
`[files] *.h = cpp`, or sets `[jccs] languages = cpp`, which drops C and leaves `cpp` as the only claimant.

Only languages in `[jccs] languages` (plan 18) take part in the assignment; files of other languages are `other`
for the run, so `other`-based rules (repository contents, file extensions) see them.

## 4. The frontend interface

### 4.1 `LanguageFrontend`

```python
class LanguageFrontend(ABC):
    name: ClassVar[str]                       # language name
    version: ClassVar[str]                    # analysis version, part of every cache key
    layers: ClassVar[frozenset[Layer]]        # layers it can produce (TEXT always)
    vocabulary: ClassVar[Vocabulary]          # token kinds, node kinds, code contexts it produces

    def hints(self, sources: Sequence[SourceFile], cached: Mapping[str, Any]) -> Mapping[str, Any]: ...
    def analyse(self, source: SourceFile, hints: Mapping[str, Any]) -> Unit: ...
    def facts(self, unit: Unit) -> Any: ...
    def link(self, facts: Mapping[str, Any], sources: Mapping[str, SourceFile]) -> LanguageIndex: ...
    def dependency_digest(self, path: str, project: Any) -> str: ...
    def syntax_errors(self, unit: Unit) -> Sequence[Any]: ...
    def verifier(self) -> Verifier | None: ...
```

`ProjectHints` is `Mapping[str, Any]` (`sources/languages/model.py`). The frontend also carries the `[addon:<name>]`
values (`settings`, `with_settings`) and the project files its `Language` declares (`project_files`,
`with_project_files`), `devs/docs/sources/languages.md` §4.

| Hook                | Required | Default                               | Role                                                                                            |
|---------------------|----------|---------------------------------------|-------------------------------------------------------------------------------------------------|
| `hints`             | no       | empty `ProjectHints`                  | Lexical pre-pass over every file of the language (C: typedef names)                             |
| `analyse`           | yes      | -                                     | One file: tokens, tree, errors, comments, contexts. MUST never raise on bad input (error nodes) |
| `facts`             | no       | empty `Facts`                         | JSON-serialisable summary of a unit, cached by content and hints                                |
| `link`              | no       | empty `LanguageIndex`                 | Cross-file index built from facts (C: functions, calls, includes)                               |
| `dependency_digest` | no       | digest of the file only               | What else a file's results depend on (C: include graph, names)                                  |
| `syntax_errors`     | no       | `unit.errors`, else the `error` nodes | Regions reported as `jccs/syntax-error` (section 6.3)                                           |
| `verifier`          | no       | None                                  | Safe-fix verification (section 8)                                                               |

A frontend that only has a tokenizer declares `layers = {TEXT, TOKENS}` and returns a `Unit` with `tree = None`;
rules needing `SYNTAX` or `PROJECT` on that language are refused at load (plan 21, REG decisions).

### 4.2 Purity and determinism

Frontends MUST be deterministic and pure (same input, same output, no I/O outside the given sources), so that
results are cacheable and parallelisable (plan 09). They are instantiated once per run.

## 5. Generic analysis model

### 5.1 Types

| Type             | Change from 2.2.0                                                                                                                                                                      |
|------------------|----------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------|
| `SourceFile`     | `kind: FileKind` becomes `kind: str` (`c:source`); new `language: str`; `is_c_like` removed (callers use the language)                                                                 |
| `Token`          | `kind` becomes `str` (C values unchanged); `in_directive`, `in_macro_body` become `flags` (`{"directive", "macro_body"}`); `is_significant` asks the vocabulary which kinds are trivia |
| `Node`           | `kind` becomes `str`; unchanged otherwise                                                                                                                                              |
| `Unit`           | Protocol (`jccs_api.analysis.Unit`); `CUnit` implements it and keeps its C extras (functions, typedefs...)                                                                             |
| `Facts`          | Protocol; `FileFacts` (C) implements it                                                                                                                                                |
| `ProjectContext` | Holds `languages: Mapping[str, LanguageContext]`; C indexes move into `CIndex`, reached through `project.index("c")`                                                                   |

`LanguageContext(frontend, sources, hints, units: LazyUnits, facts, index)` is built per checked language.
`ProjectContext.unit(path)` dispatches to the language of the file (LANG-06).

### 5.2 Vocabulary

Each frontend declares `Vocabulary(token_kinds, trivia_kinds, node_kinds, contexts)`, used by:

- the rule loader, to validate `where.node`, `where.context`, `target` and node or token `choices` of a check
  against the language of its rule (plan 21);
- `explain` and `rule --show`, to list what a language provides;
- the generic primitives (section 5.3).

### 5.3 Common vocabulary

`jccs_api.analysis.CommonNodeKind` and `CommonTokenKind` name the kinds that most languages have; a frontend SHOULD
use them when they apply, so that generic primitives work across languages without per-language rules:

| Common node kinds                                                                                                                                                                                                         |
|---------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------|
| `file`, `function_definition`, `function_declaration`, `parameter`, `block`, `if`, `else`, `loop`, `switch`, `case`, `return`, `call`, `identifier`, `comment`, `string`, `number`, `class_definition`, `import`, `error` |

| Common token kinds                                                                                                   |
|----------------------------------------------------------------------------------------------------------------------|
| `identifier`, `keyword`, `number`, `string`, `comment`, `punctuator`, `operator`, `whitespace`, `newline`, `unknown` |

The C vocabulary keeps its 50 node kinds; it maps `loop` onto `while_statement`, `for_statement` and
`do_statement` through `Vocabulary.aliases` (a common kind MAY stand for several language kinds).

## 6. Engine changes

### 6.1 Pipeline

```text
discover files --> assign language and kind (section 3.3) --> per language: hints --> lazy units --> facts --> index
          \--> files of `other` and of unchecked languages: SourceFile only (TEXT and REPOSITORY layers)
plan (rules of checked languages only) --> runner: per check, files of its language and kinds --> diagnostics
```

- `sources/engine/api.py:check_project` calls `build_project_context(contents, languages=...)`, which builds one
  `LanguageContext` per checked language (LANG-07).
- `sources/engine/runner.py`: `_file_diagnostics(source, unit, layer)` takes a `Unit`; the syntax-error gate uses
  the highest layer of the rules applied to that file's language, not the plan's global layer.
- `CheckRun.units()` yields the units of the files the check receives (all of one language, since a rule has one
  language, plan 21).
- `examples.py`, the fixer and the self-test build contexts through the same function.

### 6.2 Layers

`Layer` (`REPOSITORY`, `TEXT`, `TOKENS`, `SYNTAX`, `PROJECT`) keeps its meaning, per language: a file is lexed only
when a rule of its language needs `TOKENS` or more, parsed only for `SYNTAX`, linked only for `PROJECT`. Lazy units
(today's `LazyUnits`) already give this for C; it becomes the rule for every language.

### 6.3 Diagnostics of analysis

| Code                  | When                                                                   | Severity | Counted                                                                |
|-----------------------|------------------------------------------------------------------------|----------|------------------------------------------------------------------------|
| `jccs/syntax-error`   | A unit has error nodes and a rule of its language needs `SYNTAX`       | info     | by threshold (plan 06, unchanged)                                      |
| `jccs/analysis-error` | A frontend raised on a file (bug); the file's other checks are skipped | fatal    | no: the run exits 1 (`INTERNAL`), like `jccs/internal-error` (DIAG-14) |
| `jccs/file-skipped`   | Unchanged                                                              | info     | never                                                                  |
| `jccs/encoding`       | Unchanged                                                              | minor    | by threshold (plan 06, unchanged)                                      |

`jccs/analysis-error` names the language, the addon and its version (plan 18, section 9.3).

### 6.4 Mixed projects

One run checks every language of `[jccs] languages`; there is one outcome, one report, one history entry. Reports
carry the language of each diagnostic (plan 18, section 10.6).

## 7. Cache

| Key                | 2.2.0                                                                   | 3.0.0                                                        |
|--------------------|-------------------------------------------------------------------------|--------------------------------------------------------------|
| Engine fingerprint | hash of `sources/`                                                      | + `jccs_api/` + each enabled addon (plan 18, ADD-11)         |
| Lexical pre-pass   | `lex:<content>`                                                         | `lex:<language>:<frontend version>:<content>`                |
| Facts              | `facts:<content>:<type hash>`                                           | `facts:<language>:<frontend version>:<content>:<hints hash>` |
| File results       | `jccs-file`, version, path, content, type hash, plan, dependency digest | + language, frontend version; hints hash replaces type hash  |

`FILE_KEY_VERSION` and `CACHE_SCHEMA_VERSION` become `2` (LANG-08): the first 3.0.0 run rebuilds the cache once.

## 8. Fix verification

The fix engine (plan 07) re-analyses a fixed file and accepts a safe fix only when it changed nothing but layout.
Today this is C code (`fixers/verify.py:whitespace_only`, `syntax_health`).

- `Verifier` (from `LanguageFrontend.verifier()`) has `same_program(before: Unit, after: Unit) -> str | None`
  (None when equivalent, else the reason) and `health(unit) -> Health` (error count, item count).
- The C verifier is today's code, moved behind the interface (LANG-09).
- A generic verifier is available to addons: equal sequences of significant tokens (non-trivia kinds and texts).
- A language without a verifier: its fixers are accepted only with `fix = unsafe` (plan 21), never applied by
  `--fix` (unsafe fixes are not applied, plan 07).
- Re-analysis of one file passes the hints of the whole project (today `extra_type_names` for C).

## 9. Vanilla frontends

### 9.1 C

`sources/languages/c/frontend.py:CFrontend` wraps the existing code without behaviour change (LANG-10):

| Hook                | Implementation                                                                                                        |
|---------------------|-----------------------------------------------------------------------------------------------------------------------|
| `hints`             | `lexical_typedef_names` of every C file, as today                                                                     |
| `analyse`           | `build_unit(source, type_names)`                                                                                      |
| `facts`             | `extract_facts(unit)`                                                                                                 |
| `link`              | today's indexes of `ProjectContext` (functions, prototypes, calls, references, variables, typedefs, macros, includes) |
| `dependency_digest` | today's `ProjectContext.dependency_digest`                                                                            |
| `verifier`          | `whitespace_only` and `syntax_health`                                                                                 |

`sources/analysis/` keeps the C lexer, parser, directives, unit and facts (they are the C frontend's internals);
the generic types move to `sources/languages/model.py`. Plan 04 is unchanged in substance.

### 9.2 Make

`sources/languages/make/frontend.py:MakeFrontend`: layers `{TEXT}` only in 3.0.0 (the G1 and F3 rules are text
rules). A Makefile tokenizer is a later improvement (open question 2). It proves that a language with no tree works
end to end before any addon exists.

## 10. Tests

| Test                                             | Checks                                                                           |
|--------------------------------------------------|----------------------------------------------------------------------------------|
| `JT_LANG_JCCS_Kinds`                             | Registry, aliases `c`/`h`/`make`/`other`, `<language>` and `any` in `applies_to` |
| `JT_LANG_JCCS_Assign`                            | Claims, strengths, `[files]`, vanilla wins, addon conflict error, shebangs       |
| `JT_LANG_JCCS_Frontend`                          | `check_frontend` of `jccs_api.testing` on the C and Make frontends               |
| `JT_LANG_JCCS_Mixed`                             | A project with C and the sample addon: one report, per-language layers and cache |
| `JT_LANG_JCCS_Verifier`                          | C verifier unchanged; generic verifier; unsafe-only fixers without verifier      |
| Existing `ANALYSIS`, `ENGINE`, `FIXERS`, `RULES` | Unchanged expectations (LANG-10)                                                 |

## 11. Decisions

| ID        | Topic                  | Decision                                                                                                                                                    | Status      |
|-----------|------------------------|-------------------------------------------------------------------------------------------------------------------------------------------------------------|-------------|
| `LANG-01` | Frontend interface     | `LanguageFrontend` with `analyse` required and `hints`, `facts`, `link`, `dependency_digest`, `verifier` optional                                           | implemented |
| `LANG-02` | One engine             | No second engine; languages plug into analysis and primitives only                                                                                          | implemented |
| `LANG-03` | File kinds             | Open registry of `<language>:<kind>`; `c`, `h`, `make`, `other` stay aliases forever                                                                        | implemented |
| `LANG-04` | `[files]`              | Project globs map files to a language or a `<language>:<kind>`, before detection                                                                            | implemented |
| `LANG-05` | Claim conflicts        | Vanilla wins over addons; two addons with equal claims stop the run until `[files]` decides                                                                 | implemented |
| `LANG-06` | Project context        | One `LanguageContext` per checked language; C indexes behind `project.index("c")`                                                                           | partial     |
| `LANG-07` | Pipeline               | `build_project_context` builds the contexts of `[jccs] languages`; other files are `other`                                                                  | implemented |
| `LANG-08` | Cache keys             | Language and frontend version in every analysis and file key; cache schema 2                                                                                | implemented |
| `LANG-09` | Fix verification       | `Verifier` per frontend; generic token verifier; no verifier means no safe fix                                                                              | implemented |
| `LANG-10` | C behind the interface | C and Make move behind frontends with byte-identical outputs and unchanged tests                                                                            | partial     |
| `LANG-11` | Common vocabulary      | `CommonNodeKind`/`CommonTokenKind`, with per-language aliases, for cross-language primitives; versioned with `API_REVISION`                                 | implemented |
| `LANG-12` | `[files] none`         | `none` makes matching files `other` without excluding them from the project                                                                                 | implemented |
| `LANG-13` | Make                   | Make stays text-only in 3.0.0, with its implicit ruleset `jccs:make` (plan 22)                                                                              | implemented |
| `LANG-14` | Vanilla kind IDs       | Vanilla kinds keep `c`, `h`, `make`, `other` as their identifiers; `c:source` and the other qualified forms are synonyms                                    | implemented |
| `LANG-15` | Unit access            | `ProjectContext.unit(path)` keeps returning C units; `language_unit(path)` dispatches to any frontend; the engine moves to it with the first addon language | implemented |

## 12. Invariants and limits

INVARIANT: every file of a run has exactly one language and one kind (`JT_LANG_JCCS_Assign`).
INVARIANT: a frontend never raises on bad input: broken code gives error nodes; a raise is a bug reported as
           `jccs/analysis-error` and never stops the other files.
INVARIANT: with only C and Make, 3.0.0 gives the same diagnostics, fingerprints and outputs as 2.2.0.
LIMIT:     a file belongs to one language: embedded languages (SQL in strings, C in Markdown) are not analysed.
LIMIT:     Make has no tokenizer in 3.0.0; Makefile rules are text rules only.
LIMIT:     files are analysed in parallel by the process pool of plan 26 (`sources/engine/pool.py`, SPEED-03); the
           `hints` pre-pass of a language stays serial.
TODO:      `LanguageContext` and `CIndex` (LANG-06): `ProjectContext` keeps the C indexes and dispatches other languages
           through `language_unit` (`sources/analysis/project.py`).
TODO:      the engine still builds C through `sources/analysis/` instead of `CFrontend.hints`, `analyse` and `facts`,
           and `SourceFile.is_c_like` stays (`sources/fixers/scope.py`, `sources/analysis/project.py`) (LANG-10).

## 13. Open questions

None: decided on 2026-12-10 (common vocabulary versioned with `API_REVISION`, Make text-only, `[files] = none`).
