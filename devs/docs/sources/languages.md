# languages

Code:    sources/languages/
Plans:   devs/plans/20-language-frontends.md, devs/plans/22-rulesets.md, devs/plans/18-addon-system.md,
         devs/plans/19-public-api.md, devs/plans/21-extension-registries.md
Checked: 2026-12-10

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
(`build_project_context`, `ProjectContext.language_unit`), `sources/rules/loader.py` (`applies_to`,
`where.file_kind`), `sources/engine/incremental.py` (cache keys), `sources/fixers/engine.py` (`Verifier`).

## 2. Files

| File               | Holds                                                                                                             |
|--------------------|-------------------------------------------------------------------------------------------------------------------|
| `kinds.py`         | `Claim`, `KindSpec`, `KindRegistry`, `VANILLA_KINDS`, `VANILLA_KIND_REGISTRY`, `assign_kind`                      |
| `frontend.py`      | `LanguageFrontend` (abstract), `Vocabulary`, `Unit` (protocol), `TextUnit`, `Verifier`, `Health`, `LanguageIndex` |
| `c/frontend.py`    | `CFrontend`, `CVerifier`, `C_TRIVIA_KINDS`, `C_ALIASES`                                                           |
| `make/frontend.py` | `MakeFrontend`                                                                                                    |
| `registry.py`      | `LanguageRegistry`, `vanilla_languages`, `VANILLA_LANGUAGES`                                                      |
| `model.py`         | `Position`, `Token`, `Node`, `Facts` (protocols), `ProjectHints`: the generic model of `jccs_api.analysis`        |
| `view.py`          | `ProjectView` (protocol), `ContextView`: the read-only project of addon primitives                                |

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
   of the package `jccs` wins a tie with an addon claim. Shebang claims (strength 1) apply only to files without a
   dot in their name.
3. Nothing matches: `other`.

`sources/analysis/project.py:build_project_context` calls it with the first 256 bytes of each file and stores the
kind and `KindRegistry.language_of(kind)` in `SourceFile.kind` and `SourceFile.language`.
`sources/analysis/source.py:detect_file_kind(path)` is `assign_kind(path)` over `VANILLA_KIND_REGISTRY`.

## 4. Frontends

### 4.1 Interface

`frontend.py:LanguageFrontend` has four class attributes and six hooks; only `analyse` is abstract:

| Member              | Default               | Role                                                            |
|---------------------|-----------------------|-----------------------------------------------------------------|
| `name`              | required              | Language name                                                   |
| `version`           | `"1"`                 | Analysis version, part of every cache key (`engine.md` §3.8)    |
| `layers`            | `{REPOSITORY, TEXT}`  | Layers the frontend can produce                                 |
| `vocabulary`        | empty `Vocabulary`    | Token kinds, trivia kinds, node kinds, contexts, common aliases |
| `hints`             | empty mapping         | Lexical pre-pass over every file of the language                |
| `analyse`           | abstract              | One file to a `Unit`; never raises                              |
| `facts`             | None                  | JSON-serialisable summary of a unit                             |
| `link`              | empty `LanguageIndex` | Cross-file index from the facts of every file                   |
| `dependency_digest` | `""`                  | What else the results of a file depend on                       |
| `verifier`          | None                  | Safe-fix verification; None: no fix of the language is applied  |

`frontend.py:Unit` is a runtime-checkable protocol: `source`, `tokens`, `tree`. `sources/analysis/unit.py:CUnit`
implements it; `frontend.py:TextUnit` is the unit of a text-only language (no token, `tree = None`).

`frontend.py:Verifier` has `same_program(before, after)` (abstract: None when the fix changed only layout, else the
reason), `health(unit)` (abstract: a `Health` of error count and item count) and `structure(before, after)` (default:
from `health`, refuses more errors or another item count).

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
no hints, facts, index or verifier. Its rules (`jccs:make`, `rules.md` §4.4) are text rules.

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

`ContextView(context, settings=None)` implements it over a `ProjectContext`; it builds each index once and keeps it.
`jccs_api.primitives.project_view(run)` wraps the project of a `CheckRun` in it.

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
       language_unit(path)   CUnit of a C file, else registry.frontend(language).analyse(source, hints)
       files_of_language(language)

engine/incremental.py:_file_keys     -> language, LanguageFrontend.version in the file key
fixers/engine.py:_health             -> frontend.verifier() -> same_program / structure on language_unit
rules/loader.py:RuleFileReader       -> VANILLA_KIND_REGISTRY.resolve for applies_to, where.file_kind
                                     -> VANILLA_LANGUAGES.languages for [rule] language
                                     -> frontend(language).layers, .verifier() for kind and fix = safe
jccs_api/primitives.py:project_view  -> view.py:ContextView(run.project)
```

## 6. Extension points

| To add                | Where                                                                                                                                                                                                                 |
|-----------------------|-----------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------|
| A file kind           | A `KindSpec` with its claims, in `VANILLA_KINDS` or in the `KindRegistry` given to the run                                                                                                                            |
| A language            | A `LanguageFrontend` subclass in `sources/languages/<language>/frontend.py`, its kinds, an entry in `registry.py:vanilla_languages`, its name in `sources/constants.py:VANILLA_LANGUAGES` (adds its `[rulesets]` key) |
| A ruleset of it       | `sources/rules/sets/<set>/ruleset.ini` with `language = <language>` (`howto/add-rule.md` §5)                                                                                                                          |
| Safe fixes for it     | A `Verifier` returned by `LanguageFrontend.verifier`                                                                                                                                                                  |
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
INVARIANT: a file of a language without a `Verifier` is never changed by a fix (`sources/fixers/engine.py:_health`).
INVARIANT: the cache key of a file holds its language and the version of its frontend
(`sources/engine/incremental.py:_file_keys`).
LIMIT:     a file belongs to one language: embedded languages are not analysed.
LIMIT:     Make has no tokenizer: `MakeFrontend` gives `TextUnit`s and its rules are text rules.
INVARIANT: a check whose primitive needs a layer the frontend of the rule's language does not provide is refused at
load time (`sources/rules/loader.py:RuleFileReader._read_checks`, `devs/docs/sources/rules.md` §4.3).
LIMIT:     `vocabulary` is declared, not read: the loader does not check `where.node` or `target` against the
vocabulary of the rule's language yet (plan 21).
LIMIT:     no code of `sources` uses `ContextView` or `ProjectView` yet: vanilla primitives read `ProjectContext`; only
`jccs_api.primitives.project_view` builds the view, and no `[addon:<name>]` settings are passed to it.
LIMIT:     `sources/explain/build.py` has an unrelated `ProjectView` dataclass and `project_view` function (the plan and
settings of `jccs explain`); the two names are not the same symbols.
LIMIT:     `CFrontend.hints`, `analyse` and `facts` are not called by the engine: `build_project_context` and
`engine/incremental.py:load_project` still call `sources/analysis/` directly, and `language_unit` returns the
`CUnit` of `LazyUnits` for C files.
LIMIT:     the lexical-name and fact cache keys exist for C only (`LEXICAL_KEY_PREFIX`, `FACTS_KEY_PREFIX`); the hints
of another language are recomputed on each run.
TODO:      the engine runs checks on `ProjectContext.unit(path)`, C units only, until the first addon language; it moves
to `language_unit(path)` then (plan 20, LANG-15).
LIMIT:     `check_project` passes `checked` (`[jccs] languages`), `file_kinds` (`[files]`) and the `LanguageRegistry` of
the `AddonSet` to `build_project_context`; addon claim conflicts raise `AddonConflictError` from `AddonSet.kinds`
(`devs/docs/sources/addons.md` §3.3).
TODO:      the generic token verifier for addons (LANG-09).
TODO:      `jccs/analysis-error` for a frontend that raises (plan 20 §6.3) and the `JT_LANG_*` test groups of plan 20
§10.
