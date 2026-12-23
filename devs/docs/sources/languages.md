# languages

Code:    sources/languages/
Plans:   devs/plans/20-language-frontends.md, devs/plans/22-rulesets.md, devs/plans/18-addon-system.md,
         devs/plans/19-public-api.md, devs/plans/21-extension-registries.md, devs/plans/28-fix-coverage.md,
         devs/plans/25-inline-suppression.md, devs/plans/38-memory.md
Checked: 2026-12-23

The languages JCCS checks: file kinds and how a file gets one, the frontend interface that analyses the files of a
language, the vanilla C and Make frontends, and the registry of a run.

## 1. Responsibility

`sources/languages/` puts every language-specific step behind one interface (plan 20, LANG-01), without a second
engine (LANG-02). It decides the kind and the language of each file (`kinds.py`), declares what a frontend provides
(`frontend.py`), wraps the C analysis of `sources/analysis/` (`c/frontend.py`) and the text-only Make analysis
(`make/frontend.py`), and groups them for a run (`registry.py`).

- It knows nothing about rules, plans or diagnostics: the rule loader reads kinds from it, the engine and the fixer
  read frontends from it.
- `kinds.py` MUST NOT import `sources/analysis/`: `sources/analysis/source.py` imports it at module level.
- `frontend.py` and the frontends import `sources/analysis/source.py:SourceFile`; `c/frontend.py` also imports the C
  analysis (`sources/analysis/unit.py`, `facts.py`) and `sources/fixers/verify.py` (`whitespace_only`,
  `syntax_health`). `sources/analysis/project.py` imports `registry.py` inside `build_project_context` only, so there
  is no module-level cycle (`devs/docs/architecture.md` §6).
- A frontend MUST be deterministic and pure: same input, same output, no I/O outside the given sources (plan 20 §4.2).
  It MUST NOT raise on bad input.

Consumers: `sources/analysis/source.py` (`detect_file_kind`, `build_source_file`), `sources/analysis/project.py`
(`build_project_context`, `ProjectContext.frontend`, `language_unit`), `sources/rules/loader.py` (`applies_to`,
`where.file_kind`, layers, vocabulary), `sources/rules/primitives/` (generic primitives, `Vocabulary`),
`sources/engine/runner.py` (`jccs/analysis-error`), `sources/engine/incremental.py` (cache keys, hints hash),
`sources/fixers/engine.py` (`Verifier`).

## 2. Files

| File               | Holds                                                                                                                              |
|--------------------|------------------------------------------------------------------------------------------------------------------------------------|
| `kinds.py`         | `Claim`, `KindSpec`, `KindRegistry`, `VANILLA_KINDS`, `VANILLA_KIND_REGISTRY`, `assign_kind`                                       |
| `frontend.py`      | `LanguageFrontend` (abstract), `Vocabulary`, `Unit` (protocol), `TextUnit`, `Verifier`, `TokenVerifier`, `Health`, `LanguageIndex` |
| `c/frontend.py`    | `CFrontend`, `CVerifier`, `C_TRIVIA_KINDS`, `C_ALIASES`                                                                            |
| `make/frontend.py` | `MakeFrontend`, `MakeVerifier`, `logical_lines`, `make_stream`, `MAKE_STREAM_PROOFS`                                               |
| `registry.py`      | `LanguageRegistry`, `LanguageOrigin`, `vanilla_languages`, `VANILLA_LANGUAGES`                                                     |
| `model.py`         | `Position`, `Token`, `Node`, `Facts` (protocols), `ProjectHints`: the generic model of `jccs_api.analysis`                         |
| `view.py`          | `ProjectView` (protocol), `ContextView`: the read-only project of addon primitives                                                 |

Two symbols share a name: `sources/languages/registry.py:VANILLA_LANGUAGES` is the `LanguageRegistry` of C and Make;
`sources/constants.py:VANILLA_LANGUAGES` is the tuple `("c", "make")` that `ruleset.ini` `language`, `--ruleset` and
the keys of `[rulesets]` (`RULESETS_KEYS`) are checked against.

## 3. File kinds

### 3.1 Kinds and names

`kinds.py:KindSpec` is one kind of one language: `id`, `language`, `name`, `claims`, `package`; `qualified` is
`<language>:<name>`. The vanilla kinds keep their 2.2.0 identifiers, the values of `sources/enums.py:FileKind`
(LANG-14):

| `id`    | Qualified       | Language | Claims (strength)                                      |
|---------|-----------------|----------|--------------------------------------------------------|
| `c`     | `c:source`      | `c`      | `*.c` (2)                                              |
| `h`     | `c:header`      | `c`      | `*.h` (2)                                              |
| `make`  | `make:makefile` | `make`   | `Makefile`, `makefile`, `GNUmakefile` (3), `*.mk` (2)  |
| `other` | -               | `""`     | none: a file no checked language claims (`OTHER_KIND`) |

`KindRegistry.resolve(name)` turns a name of `applies_to`, `where.file_kind` or `[files]` into kind identifiers:

| Name                           | Kinds                                           |
|--------------------------------|-------------------------------------------------|
| `any` (`ANY_KIND`)             | every kind, `other` included                    |
| `other`                        | `other`                                         |
| an `id` (`c`, `h`, `make`)     | that kind                                       |
| a qualified kind (`c:header`)  | that kind                                       |
| `<language>` or `<language>:*` | every kind of the language (`c:*` gives `c, h`) |
| anything else                  | None (unknown)                                  |

An `id` wins over a language name: `c` stays the C sources, as in 2.2.0. `KindRegistry.names` lists every accepted
name for error hints; `language_of`, `of_language` and `first_kind` answer the other lookups.

### 3.2 Assignment

`kinds.py:assign_kind(path, head, registry=, languages=, files=)` gives one kind per file (plan 20 §3.3):

1. `files`: the first `(glob, value)` whose glob matches; `none` gives `other`, a language gives its first kind, a
   kind gives itself, and a kind of an unchecked language gives `other`.
2. The strongest `Claim` among the kinds of the checked `languages` (None: every language of the registry). A claim
   of the package `jccs` wins a tie with an addon claim. Between the kinds of one language, a tie goes to the most
   specific claim (`Claim.specificity`, the number of literal characters of the pattern), so `*.d.ts` beats `*.ts`
   whatever the order of the kinds; between two addon languages, the first registered keeps the file. Shebang claims
   (strength 1) apply only to files without a dot in their name.
3. Nothing matches: `other`.

`Claim.matches` tests a glob of the form `*.<ext>` without wildcards against the last suffix of the file name, in any
case. A multi-dot extension (`*.d.ts`) is tested against the end of the file name instead, in any case, and never
matches a file whose whole name is the extension (`.d.ts`). Other globs go through `sources/utils/globs.py`.

`sources/analysis/project.py:build_project_context` calls it with the first 256 bytes of each file and stores the
kind and `KindRegistry.language_of(kind)` in `SourceFile.kind` and `SourceFile.language`.
`sources/analysis/source.py:detect_file_kind(path)` is `assign_kind(path)` over `VANILLA_KIND_REGISTRY`.

## 4. Frontends

### 4.1 Interface

`frontend.py:LanguageFrontend` has four class attributes and seven hooks; only `analyse` is abstract:

| Member               | Default               | Role                                                            |
|----------------------|-----------------------|-----------------------------------------------------------------|
| `name`               | required              | Language name                                                   |
| `version`            | `"1"`                 | Analysis version, part of every cache key (`engine.md` §3.8)    |
| `layers`             | `{REPOSITORY, TEXT}`  | Layers the frontend can produce                                 |
| `vocabulary`         | empty `Vocabulary`    | Token kinds, trivia kinds, node kinds, contexts, common aliases |
| `hints`              | empty mapping         | Lexical pre-pass over every file of the language                |
| `analyse`            | abstract              | One file to a `Unit`; never raises                              |
| `facts`              | None                  | JSON-serialisable summary of a unit                             |
| `link`               | empty `LanguageIndex` | Cross-file index from the facts of every file                   |
| `dependency_digest`  | `""`                  | What else the results of a file depend on                       |
| `verifier`           | None                  | Safe-fix verification; None: no fix of the language is applied  |
| `syntax_errors`      | see below             | Regions of a unit that could not be parsed (`engine.md` §3.5)   |
| `settings`           | empty mapping         | `[addon:<name>]` values of the project (§4.6)                   |
| `with_settings`      | shallow copy          | The frontend configured for one project (§4.6)                  |
| `project_files`      | empty mapping         | Text of the declared project files, by path (§4.6)              |
| `with_project_files` | shallow copy          | The frontend given the project files of one project (§4.6)      |

`Vocabulary.node_kinds_of(name)` and `token_kinds_of(name)` resolve a kind or a common kind to the kinds of the
language (the name itself when it is a kind, plus `aliases[name]`, filtered by `node_kinds` or `token_kinds`), so one
`aliases` mapping serves nodes (`loop`) and tokens (`identifier`). `node_names` and `token_names` list every name a
rule may use: the kinds and the common kinds aliased to some of them. The rule loader and the generic primitives
read them (`rules.md` §5.4).

`LanguageFrontend.dependency_digest(path, project)` declares what else the findings of a file depend on: the result
cache adds it to the file key of every file of an addon language whose frontend overrides it, so a change of a file
it depends on re-checks it; a digest that raises leaves the file uncached (`engine.md`, result cache,
`incremental.py:_addon_digest`). C keeps `ProjectContext.dependency_digest`.

`LanguageFrontend.syntax_errors(unit)` returns `unit.errors` when the unit has a sequence attribute `errors` (C units,
the units of `jccs-python`), else the nodes of the tree whose kind is in `vocabulary.node_kinds_of("error")`, sorted by
(line, column); `()` without tree or without an error kind. Each region has `line`, `column`, `end_line`,
`end_column`.

`frontend.py:Unit` is a runtime-checkable protocol: `source`, `tokens`, `tree`. `sources/analysis/unit.py:CUnit`
implements it; `frontend.py:TextUnit` is the unit of a text-only language (no token, `tree = None`).

`frontend.py:Verifier` has `same_program(before, after)` (abstract: None when the fix changed only layout, else the
reason), `health(unit)` (abstract: a `Health` of error count and item count) and `structure(before, after)` (default:
from `health`, refuses more errors or another item count).

`frontend.py:TokenVerifier(vocabulary)` is the generic verifier of LANG-09, exported by `jccs_api.frontend` for addons:

| Member         | Rule                                                                                                                                                                                                               |
|----------------|--------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------|
| `same_program` | Same significant tokens (kinds outside `trivia_kinds`, with their texts, in order); same text of the other trivia that are not `whitespace` or `newline` kinds (comments), up to whitespace runs; then `structure` |
| `health`       | Errors: nodes of the kinds `node_kinds_of("error")`; items: children of the root. `Health(0, 0)` without a tree                                                                                                    |

### 4.2 C

`c/frontend.py:CFrontend` wraps `sources/analysis/` without behaviour change (LANG-10):

| Member              | Implementation                                                                                |
|---------------------|-----------------------------------------------------------------------------------------------|
| `layers`            | every `Layer`                                                                                 |
| `vocabulary`        | `TokenKind`, `NodeKind`, `CodeContext` values; trivia `C_TRIVIA_KINDS`; `loop` in `C_ALIASES` |
| `hints`             | `{"type_names": ...}`: `lexical_typedef_names` of every file, or the cached value by path     |
| `analyse`           | `sources/analysis/unit.py:build_unit` with the type names                                     |
| `facts`             | `sources/analysis/facts.py:extract_facts`                                                     |
| `link`              | default (the C indexes stay fields of `ProjectContext`, `analysis.md` §9)                     |
| `dependency_digest` | `ProjectContext.dependency_digest(path)`                                                      |
| `verifier`          | `CVerifier`                                                                                   |

`CVerifier.same_program` is `whitespace_only` then `syntax_health`; `CVerifier.structure` is `syntax_health`;
`health` counts `CUnit.errors` and `CUnit.functions` (`fixers.md` §6.3).

### 4.3 Make

`make/frontend.py:MakeFrontend` is text only in 3.0.0 (LANG-13): default `layers`, `analyse` returns a `TextUnit`,
no hints, facts or index. Its rules (`jccs:make`, `rules.md` §4.4) are text rules.

Its `verifier` is `MakeVerifier` (plan 28, C11), so Make rules may have safe fixes (C-G6 `carriage_return` of the
`make` set, V-60). `make_stream(text)` reads the logical lines of a Makefile (`logical_lines`: `\r\n` read as `\n`, as
GNU make drops the carriage return of a CRLF line end; a final odd number of backslashes joins the next line) into
items: `recipe` (starts with a tab, compared as written), `comment` (`#` first, trailing whitespace dropped), `define`
(every line of a `define` ... `endef` block, blank lines included) and `line` (any other line, compared as written,
trailing whitespace included, since make keeps it in variable values); blank lines outside a `define` block are left
out. `same_program(before, after, proofs=())` compares the two streams, normalised by the named proofs it knows
(`MAKE_STREAM_PROOFS`: `comments_only` drops the comments); `health` is `Health(0, <logical lines that are not
comments>)`.

### 4.4 Generic model

`model.py` describes what every frontend produces, without naming the C classes (plan 19 §5.1, plan 20 §5.1). It is
the model `jccs_api.analysis` exposes (`devs/docs/jccs_api.md` §3.2); token and node kinds are plain strings (API-05).

| Symbol         | Shape                                                                                                                                 |
|----------------|---------------------------------------------------------------------------------------------------------------------------------------|
| `Position`     | Frozen, ordered: `line`, `column` (1-based, code points), `offset` (0-based, `-1` when unknown)                                       |
| `Token`        | Protocol: `kind`, `text`, `index`, `offset`, `line`, `column`, `end_line`, `end_column`                                               |
| `Node`         | Protocol: `kind`, `first`, `last`, `children`, `fields`; `line`, `column`, `end_line`, `end_column`; `walk`, `descendants`, `nearest` |
| `Facts`        | Protocol: `to_dict`, `from_dict`, `names_defined`, `names_used`                                                                       |
| `ProjectHints` | `Mapping[str, Any]`: what `LanguageFrontend.hints` returns and `analyse` receives                                                     |

`Token`, `Node` and `Facts` are `runtime_checkable`. `sources/analysis/tokens.py:Token` and
`sources/analysis/syntax.py:Node` implement the first two; their `StrEnum` kinds compare equal to strings.

A unit MAY have a `node_contexts(node) -> frozenset[str]` method (since 3.4.0): the positional contexts of a node,
those no ancestor kind names (`condition`, `type_annotation`...). It is duck-typed, not part of a protocol, so the
API surface does not change; `sources/rules/primitives/generic.py:node_contexts` adds its result to the ancestor
contexts when a generic primitive filters on `where.context` / `where.not_context` (`devs/docs/sources/rules.md`
§5.4). Every context it returns belongs in `Vocabulary.contexts`, which the loader checks the rules against. The
`demo` test addon gives `in_loop` this way (`tests/JT/LANG/demo_addon/frontend.py:DemoUnit.node_contexts`).

### 4.5 Project view

`view.py:ProjectView` is the read-only project an addon primitive receives (plan 19 §5.3), instead of
`ProjectContext` and its C indexes:

| Member                           | Returns                                                                                |
|----------------------------------|----------------------------------------------------------------------------------------|
| `root`                           | Project root                                                                           |
| `files(language=None, kinds=())` | `SourceFile`s, optionally of one language or of some kind identifiers                  |
| `unit(path)`                     | Unit of a file (`ProjectContext.language_unit`), None for `other` files                |
| `index(language)`                | `link` of the language's frontend over the facts of its files; None without a frontend |
| `settings(addon)`                | Typed values of `[addon:<name>]`, empty when absent                                    |

`ContextView(context, settings=None)` implements it over a `ProjectContext`; it builds each index once and keeps it
in `ProjectContext._memo` (key `view:indexes`), so every view of one context shares the indexes (plan 26, SPEED-06).
`ContextView.frontend(language)` gives the frontend configured for the project, and `link_index(language, known)`
links an index and stores it in that memo: from `known` facts by path when given (the process pool computes them in
its workers before the checks fork, `engine.md` §3.5.1), else from the units of the files, as `index` does. When it
builds the units (3.9.2, plan 38 MEM-06), it sums their estimated size (`UNIT_BYTES_PER_SOURCE_BYTE` times the size of
each file); past `CONTEXT_UNIT_KEEP_BYTES` (256 MiB), each unit it built for the index (not one that existed before,
in `_memo["language_units"]`) is released with `ProjectContext.release` right after its facts are taken, and a check
builds it again. A project under the cap keeps them, as before.
`jccs_api.primitives.project_view(run)` wraps the project of a `CheckRun` in it: it tests the concrete types first
(a `ContextView` is returned as is, a `ProjectContext` is wrapped) and uses the slower `isinstance` check against the
`runtime_checkable` protocol only for another object (3.4.0, `JT_API_JCCS_Surface:JT_project_view_fast_path`).

### 4.6 Settings and origins

`registry.py:LanguageOrigin(addon, version, issues, project_files)` names the addon that provides a language and the
project files its `Language` declares;
`LanguageRegistry(frontends, kinds, origins)` keeps one per addon language (`origin(language)`, None for C and Make).
`sources/addons/addon_set.py:AddonSet.languages` fills it from the loaded manifests.

`LanguageFrontend.with_settings(settings)` returns a shallow copy whose `settings` property gives the values (the
frontend itself when both are empty); the instance of the registry is never changed, so an `AddonSet` shared by
several runs stays clean. `sources/analysis/project.py:ProjectContext.frontend(language)` builds the configured
frontend once per context, with `addon_settings[origin.addon]`, and `language_hints`, `language_unit`,
`ContextView.index`, the cache keys and the fixer verification use it. The values enter the hints hash of the files
of the language (`engine.md` §3.8).

`LanguageFrontend.with_project_files(files)` works the same way for the project files
(`jccs_api.Language.project_files`, plan 23 §8.3): `ProjectContext.frontend` calls it after `with_settings`, with the
texts of `ProjectContext.project_files` the origin declares. `LanguageRegistry.project_files(languages)` lists the files
the given languages declare (sorted, distinct); `sources/engine/api.py:check_project` reads them once with
`sources/engine/scanner.py:read_project_files` for the checked languages only (`engine.md` §3.3). Their text enters the
hints hash (`engine.md` §3.8). A frontend reads them instead of the disk, which keeps it pure (plan 20 §4.2).

### 4.7 Analysis failures

`ProjectContext.language_unit(path)` never raises, except for a `ConfigError` of `hints` (a setting or a project file
the frontend refuses), which `language_hints` lets through so that the run stops with exit 3: any other exception of the
frontend's `hints` (kept by language, `hints_failure`) or `analyse` (kept by path) gives None, and
`analysis_failure(path)` returns the exception once the unit was asked. The runner analyses up front the files a check
needing `TOKENS` or more receives, reports `jccs/analysis-error` on each failed file, and runs no check on it
(`engine.md` §3.3). `CUnit`s of C files come from `LazyUnits` and are not guarded: the C analysis does not raise by
design (plan 04).

### 4.8 Comments for inline suppression (plan 25)

- `registry.py:LanguageRegistry.comment_markers(language)`: the line comment markers of a language,
  `VANILLA_COMMENT_MARKERS` for C and Make, `LanguageOrigin.comment_syntax` (from `jccs_api.Language`) for an addon.
- `registry.py:LanguageRegistry.native_forms(language)`: `LanguageOrigin.native_suppressions`, the
  `jccs_api.NativeSuppression` forms an addon declares.
- Directives are read from the tokens of the kinds `vocabulary.token_kinds_of("comment")`; a language without tokens
  (Make) is read line by line with its markers (`sources/diagnostics/directives.py:_text_segments`).

## 5. Data flow

```text
{path: bytes}
  -> analysis/project.py:build_project_context(languages=None, checked=None, file_kinds=())
       registry = languages or registry.py:VANILLA_LANGUAGES
       -> kinds.py:assign_kind(path, head, registry.kinds, checked, file_kinds)  kind per file
       -> analysis/source.py:build_source_file(kind=, language=)                SourceFile.language
       C files: lexical names, units and facts as before (analysis.md §3)
  -> ProjectContext(languages=registry)
       unit(path)            CUnit of a C file (LazyUnits)
       frontend(language)    registry.frontend(language).with_settings([addon:<owner>] values)
                               .with_project_files(declared project files), once
       language_hints(lang)  frontend.hints(files of the language), once; an exception is kept (hints_failure)
       language_unit(path)   CUnit of a C file, else frontend.analyse(source, hints); an exception gives None
       analysis_failure(path)
       files_of_language(language)

engine/runner.py:execute_plan        -> language_unit + analysis_failure before the checks -> jccs/analysis-error
engine/incremental.py:_file_keys     -> language, LanguageFrontend.version, hints_hash(language) in the file key
fixers/engine.py:_health             -> ProjectContext.frontend(language).verifier() -> same_program / structure
rules/loader.py:RuleFileReader       -> VANILLA_KIND_REGISTRY.resolve for applies_to, where.file_kind
                                     -> VANILLA_LANGUAGES.languages for [rule] language
                                     -> frontend(language).layers against Primitive.required_layer(check)
                                     -> frontend(language).vocabulary for targets, where.*, kind parameters
                                     -> frontend(language).verifier() for fix = safe
rules/primitives/base.py:CheckRun    -> language_units(): (unit, vocabulary) of the files that are not C
jccs_api/primitives.py:project_view  -> view.py:ContextView(run.project)
```

## 6. Extension points

| To add                | Where                                                                                                                                                                                                                 |
|-----------------------|-----------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------|
| A file kind           | A `KindSpec` with its claims, in `VANILLA_KINDS` or in the `KindRegistry` given to the run                                                                                                                            |
| A language            | A `LanguageFrontend` subclass in `sources/languages/<language>/frontend.py`, its kinds, an entry in `registry.py:vanilla_languages`, its name in `sources/constants.py:VANILLA_LANGUAGES` (adds its `[rulesets]` key) |
| A ruleset of it       | `sources/rules/sets/<set>/ruleset.ini` with `language = <language>` (`howto/add-rule.md` §5)                                                                                                                          |
| Safe fixes for it     | A `Verifier` returned by `LanguageFrontend.verifier` (`TokenVerifier(vocabulary)` for whitespace-only fixes)                                                                                                          |
| A new analysis output | Increase `LanguageFrontend.version` of that frontend, so the cache drops its files                                                                                                                                    |

`LanguageRegistry` refuses two frontends of one language and a language of the kind registry without a frontend;
`KindRegistry` refuses two kinds with one `id` or one qualified form (`ValueError`).

## 7. Invariants and limits

INVARIANT: every file of a run has exactly one kind and one language, `""` for `other`
(`analysis/project.py:build_project_context`).
INVARIANT: the vanilla kind identifiers are `c`, `h`, `make` and `other`, the values of `FileKind`, kept by rule
files of schema 2 to 4 (`kinds.py:VANILLA_KINDS`, LANG-14).
INVARIANT: a rule's `applies_to` and `where.file_kind` name kinds of its own language, `other` or `any`
(`sources/rules/loader.py:RuleFileReader._file_kinds`).
INVARIANT: a file of a language without a `Verifier` is never changed by a fix (`sources/fixers/engine.py:_health`),
           except by a fixer that proves its edits change comments only (`Fixer.proves_comments_only`).
INVARIANT: the cache key of a file holds its language, the version of its frontend and the hints hash of its language
(`sources/engine/incremental.py:_file_keys`, `JT_ENGINE_JCCS_Incremental:JT_incremental_hints_hash`).
INVARIANT: `ProjectContext.language_unit` never raises; a frontend exception becomes `jccs/analysis-error` on the file
(`JT_LANG_JCCS_Frontend:JT_project_analysis_failure`, `JT_LANG_JCCS_Mixed:JT_mixed_analysis_error`).
INVARIANT: `with_settings` never changes the frontend of the registry
(`JT_LANG_JCCS_Frontend:JT_frontend_with_settings`).
INVARIANT: `with_project_files` never changes the frontend of the registry, and a frontend receives the project files of
its own language only (`JT_LANG_JCCS_Frontend:JT_frontend_with_project_files`,
`JT_LANG_JCCS_Mixed:JT_mixed_project_files`).
INVARIANT: `jccs/syntax-error` is reported for every language whose frontend reports regions, when a rule of that
language needs SYNTAX (`JT_LANG_JCCS_Mixed:JT_mixed_syntax_errors`).
LIMIT:     a file belongs to one language: embedded languages are not analysed.
LIMIT:     Make has no tokenizer: `MakeFrontend` gives `TextUnit`s and its rules are text rules.
LIMIT:     `MakeVerifier` does not tell a recipe line from a tab-indented line outside a rule: both are compared as
           written, which only refuses more fixes. A lone `\r` is not a line end for it, so converting one is refused.
INVARIANT: a check whose primitive needs a layer the frontend of the rule's language does not provide is refused at
load time (`sources/rules/loader.py:RuleFileReader._read_checks`, `devs/docs/sources/rules.md` §4.3).
INVARIANT: on a language other than C, the loader reads targets, `where.node`, `where.context` and kind parameters
with the vocabulary of its frontend (`JT_RULES_JCCS_PrimitiveLanguages:JT_primitive_languages_vocabulary_refused`).
INVARIANT: the contexts of a generic node are its ancestor kinds listed as contexts plus the positional contexts of
`unit.node_contexts(node)` when the unit has it (`JT_RULES_JCCS_Primitives:JT_where_positional_contexts`).
LIMIT:     no code of `sources` uses `ContextView` or `ProjectView` yet: vanilla primitives read `ProjectContext`
(`CheckRun.language_units` for the other languages); only `jccs_api.primitives.project_view` builds the view.
LIMIT:     `sources/explain/build.py` has an unrelated `ProjectView` dataclass and `project_view` function (the plan and
settings of `jccs explain`); the two names are not the same symbols.
LIMIT:     `CFrontend.hints`, `analyse` and `facts` are not called by the engine: `build_project_context` and
`engine/incremental.py:load_project` still call `sources/analysis/` directly, and `language_unit` returns the
`CUnit` of `LazyUnits` for C files.
LIMIT:     the lexical names and the facts are stored in the cache for C only (`LEXICAL_KEY_PREFIX`, `facts_key`); the
hints of another language are recomputed on each run, and only their hash enters the file keys.
LIMIT:     `CheckRun.units()` gives C units only (the C primitives read `CUnit`); the generic primitives read the other
languages through `CheckRun.language_units()` (plan 20, LANG-15).
LIMIT:     `check_project` passes `checked` (`[jccs] languages`), `file_kinds` (`[files]`) and the `LanguageRegistry` of
the `AddonSet` to `build_project_context`; addon claim conflicts raise `AddonConflictError` from `AddonSet.kinds`
(`devs/docs/sources/addons.md` §3.3).
