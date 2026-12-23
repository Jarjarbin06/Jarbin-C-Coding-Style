# analysis

Code:    sources/analysis/
Plans:   devs/plans/04-c-source-analysis.md, devs/plans/01-core-architecture.md, devs/plans/09-performance.md,
         devs/plans/20-language-frontends.md, devs/plans/30-fix-speed.md, devs/plans/36-speed-and-review.md,
         devs/plans/37-hardening.md, devs/plans/38-memory.md
Checked: 2026-12-23

Reading, tokenising and parsing of the project files, and the in-memory project context every rule receives.

## 1. Responsibility

`sources/analysis/` turns raw file contents into immutable models: decoded files with lines, a lossless token stream,
preprocessor directives, an error-tolerant syntax tree per C/H file, per-file facts as plain data (`FileFacts`), and
a `ProjectContext` whose cross-file indexes are built from those facts only.

- It MUST depend only on `sources/enums.py`, `sources/constants.py` (shared constants such as `EOL_PATTERN`,
  `KEYWORDS`, `UTF8_BOM`), `sources/errors/control.py:ParseError`, `sources/languages/kinds.py` (file kinds) and the
  standard library. `project.py:build_project_context` also imports `sources/languages/registry.py` inside the
  function, because the frontends of `sources/languages/` import this package (`languages.md` §1).
- It MUST NOT read the disk: callers pass bytes (`sources/engine/scanner.py:load_files` reads them).
- It MUST NOT raise on bad input: invalid UTF-8, unterminated literals and unparsable regions become flags, tokens or
  `ERROR` nodes.
- It knows nothing about rules: no rule, severity or diagnostic type appears here.

Consumers: `sources/engine/` (builds the context; `sources/engine/incremental.py` caches lexical names and facts and
keys files with `dependency_digest`), `sources/rules/primitives/` (reads it), `sources/fixers/`
(re-parses fixed text), `sources/outputs/terminal/renderer.py` (source excerpts), `sources/selftest/cases.py`.

## 2. Files

| File            | Holds                                                                                             |
|-----------------|---------------------------------------------------------------------------------------------------|
| `source.py`     | `SourceFile` (eager or lazy), `Line`, `build_source_file`, `detect_file_kind`, column helpers     |
| `tokens.py`     | `Token`, `KEYWORDS`, `TRIVIA_KINDS`                                                               |
| `lexer.py`      | `Lexer`, `tokenize`: lossless C tokeniser with directive and `#define` tracking                   |
| `directives.py` | `Directive`, `MacroDefinition`, `Include` and their `collect_*` functions                         |
| `syntax.py`     | `Node`: generic syntax tree node with kind, token span, children and named fields                 |
| `parser.py`     | `Parser`, `parse_tokens`, `collect_typedef_names`, `is_type_name`                                 |
| `unit.py`       | `CUnit` and its fact records (`FunctionInfo`, `VariableInfo`, ...), `lex_unit`, `build_unit`      |
| `facts.py`      | `FileFacts` and its records, `FACTS_FORMAT`, `extract_facts`, `lexical_typedef_names`             |
| `project.py`    | `ProjectContext`, `LazyUnits`, `TokenCache`, `Located`, `build_project_context`, `DIGEST_VERSION` |

## 3. Data flow

```text
{path: bytes}, optional facts and lexical_names by path
  -> project.py:build_project_context
       -> languages/kinds.py:assign_kind       kind of each file ([files] entries, claims of the checked languages)
       -> source.py:build_source_file          SourceFile (decoded text, lines, kind, language);
                                               lazy (bytes only) for a non-target when keep_units is False
       -> facts.py:lexical_typedef_names       per C/H file without given names and with the word `typedef`:
            unit.py:lex_unit -> lexer.py:tokenize, parser.py:collect_typedef_names
          -> project.py:TokenCache.put         tokens kept within CONTEXT_TOKEN_CACHE_BYTES
       union of the names                      ProjectContext.type_names; names by file: lexical_names
       -> unit.py:build_unit                   per C/H file without given facts:
            directives.py:collect_directives / collect_macros / collect_includes
            parser.py:parse_tokens             TRANSLATION_UNIT tree + ERROR nodes
            unit.py:_index_tree                nodes by kind, function / control / condition spans
            unit.py:_extract_facts             functions, prototypes, variables, typedefs, calls, references
          -> project.py:LazyUnits.store        unit kept (keep_units, or a target within CONTEXT_UNIT_KEEP_BYTES)
          -> facts.py:extract_facts            FileFacts
  -> ProjectContext                            files, lazy units, facts, indexes built from the facts
```

Every file is lexed before any file is parsed, so a file can use a typedef declared in another file
(`project.py:build_project_context`). Files whose facts are given are not parsed; their unit is built on the first
`ProjectContext.unit(path)` (section 9.2). `extra_type_names` adds names from outside the given contents; the fix engine
uses it to re-analyse one file of a larger project (`sources/fixers/engine.py:_single_file`). `progress` is called
with `PROGRESS_READING` after each file lexed, then `PROGRESS_PARSING` after each file parsed, with the files done and
the files of the step (the progress of `jccs check`, `devs/docs/sources/engine.md` §3.1.2). `stop` (the time budget of
`check --timeout`, engine.md §3.5.2) is asked before each file to lex or parse: once it answers True, the files left are
neither lexed nor parsed and get no facts.

## 4. Source files

`source.py:SourceFile` is the decoded view of one file; `source.py:build_source_file` never fails.

| Situation              | Result                                                 |
|------------------------|--------------------------------------------------------|
| UTF-8 BOM              | Removed from `text`, `has_bom` set; offsets exclude it |
| Invalid UTF-8          | Decoded with `surrogateescape`, `decode_error` set     |
| NUL byte               | `binary` set, `text` empty                             |
| `skipped` reason given | Content not decoded (oversize files from the scanner)  |
| `lazy=True`            | Bytes only; text and lines decoded on use              |

- File kind and language: `build_project_context` passes the kind from `sources/languages/kinds.py:assign_kind` and
  its language (`KindRegistry.language_of`) to `build_source_file`. Called without them, `build_source_file` uses
  `source.py:detect_file_kind`, which is `assign_kind` over the vanilla kinds: `c`, `h`, `make` or `other`
  (`languages.md` §3). `SourceFile.kind` is a `str`; `SourceFile.language` is `c`, `make` or `""` for `other`.
- Only files of language `c` are lexed and parsed (`SourceFile.is_c_like`, which tests `language == "c"`).
- Lines (`source.py:split_lines`): one `Line` per physical line with its start offset, its text without end of line,
  and the end of line itself (`\n`, `\r\n`, `\r`, or `""` for a last line without one). A file ending with a line
  break has no extra empty line.
- Offsets are character offsets in `text`. `SourceFile.position` maps an offset to (line, column);
  `SourceFile.char_offset_of_byte` maps raw byte offsets to characters (byte-level regex checks).
- Lazy files (3.9.2, plan 38 MEM-03, `build_source_file(lazy=True)`): the file keeps `raw` and the flags
  (`has_bom`, `decode_error`, `binary`); `text`, `lines` and the line starts are properties that decode the bytes on
  use. The derived values go to the module cache `source.py:_DERIVED`, keyed by `id(raw)` with the bytes kept for an
  identity check, bounded by `DERIVED_SOURCE_BYTES` (32 MiB) at `DERIVED_BYTES_PER_SOURCE_BYTE` (12) per byte, oldest
  dropped first; a file above the bound is decoded on each use. `SourceFile.lazy` tells them apart (`jccs_api`
  revision 4). `SourceFile` stays frozen: the eager values are the private fields `_text`, `_lines`, `_line_starts`.
- `source.py:visual_width` and `source.py:visual_overflow_index` count columns with tab stops (rule `C-F3`).

## 5. Tokens and lexer

- `lexer.py:tokenize` returns every character of the text as tokens: whitespace, newlines, comments and line splices
  included. Concatenating the token texts rebuilds the text.
- Each `tokens.py:Token` has kind, text, index in the stream, offset, start and end positions, and flags:
  `in_directive` (part of a `#...` line), `in_macro_body` (after the name and parameters of a `#define`),
  `terminated` (false for an unterminated string, char or block comment).
- `lexer.py:Lexer._emit` builds each `Token` with positional arguments in the field order of `Token` (plan 37,
  HARDEN-44: one construction per token), and walks `EOL_PATTERN` only over a token text holding `\n` or `\r`. A new
  field of `Token` MUST be added to that call in the same order.
- `Token.is_trivia` (whitespace, newline, comment, splice) and `Token.is_significant` (what the parser sees) split
  the stream.
- The lexer tracks directives: after `#`, the directive name becomes a `DIRECTIVE` token, `<...>` after an include
  becomes `HEADER_NAME`, and a state machine (`DEFINE_NONE` to `DEFINE_BODY`) marks macro bodies.

## 6. Directives

`directives.py:collect_directives` groups the tokens of each `#` line (splices included) into a `Directive`: name,
operand text, conditional nesting `depth`, and a `continued` flag (line splice). `collect_macros` and
`collect_includes` derive `MacroDefinition` (name, parameters or `None`, body tokens) and `Include` (target, `system`
for `<...>`).
`MacroDefinition` also gives the parts of a body a fix edits (plan 28, C10): `code`, the significant tokens of the
replacement list (no trivia, no splice), `parameter_tokens`, the tokens of the parameter names, and
`parameter_uses(name)`, the identifier tokens of the body that name a parameter.

Directives are never expanded or evaluated: both branches of an `#if` are parsed as written.

## 7. Syntax tree and parser

- `syntax.py:Node` is one generic class for every construct: `kind` (`sources/enums.py:NodeKind`), first and last
  token, children, and construct-specific `fields` (for example `declarator`, `body`, `operator_token`,
  `star_tokens`, `body_open`). Navigation: `walk`, `ancestors`, `nearest`, `descendants`.
- `parser.py:Parser` is a hand-written recursive-descent parser over the significant tokens outside directive lines.
  It parses C as written, without preprocessing; unknown macro-like constructs become opaque calls
  (`Parser._parse_opaque_call`).
- Typedef names decide declarations versus expressions (`parser.py:is_type_name`): project typedefs, standard names
  (`STANDARD_TYPE_NAMES`) and the `_t` suffix (`TYPE_SUFFIX_PATTERN`).
- A call argument that is only a type is a `TYPE_NAME` node (`Parser._parse_argument`, plan 36 POLISH-08): macros such
  as `offsetof(struct s, f)`, `va_arg(ap, int)`, `sizeof_field(struct s, f)`. The argument must start with a type
  keyword (`_starts_type_name`) or a known typedef or standard name (not the `_t` suffix alone, which a variable may
  carry), and the type must end at `,` or `)`; otherwise the parser goes back to the start of the argument, drops the
  errors of the attempt and reads an expression (`point_t * 2` with a typedef `point_t` stays a product).
- Macros of real projects: §7.1.
- Nesting depth (plan 37, HARDEN-07; `JT_hardening_deep_nesting`): `_parse_expression`, `_parse_compound` and
  `_parse_initializer` run their `_level` method through `Parser._nested`, which counts the depth. Past
  `PARSE_DEPTH_LIMIT` (`sources/constants.py`, 100) it raises `ParseError("nesting deeper than 100 levels")`, so the
  item becomes an `ERROR` region (`jccs/syntax-error`) and parsing resumes. A `RecursionError` that still escapes
  `Parser.parse` is caught by `parse_tokens`: the tree is one `ERROR` node over the whole file.
- Error recovery (`Parser._recover`): a region it cannot parse becomes an `ERROR` node that ends after a balanced
  `{...}` block or a top-level `;`, and parsing resumes. Errors created inside a region that is retried are discarded
  through `_error_marks`, so only the final `ERROR` nodes remain.
- `parser.py:parse_tokens` returns the `TRANSLATION_UNIT` node and the `ERROR` nodes. `ParseError`
  (`sources/errors/control.py`) is internal and never leaves the parser.

### 7.1 Macros of real projects

The parser never expands macros; it recognises their usual shapes (plan 37, HARDEN-25; `JT_parser_project_macros`).

| Shape                                    | Example                                           | Where                            |
|------------------------------------------|---------------------------------------------------|----------------------------------|
| Linkage specification                    | `extern "C" { ... }`, `extern "C" int f(void);`   | `Parser.parse`                   |
| Macro giving the return type             | `CJSON_PUBLIC(const char *) cJSON_Version(void)`  | `Parser._macro_type_call`        |
| Export macro before the type             | `LUA_API int f(void)`, `l_sinline OpCode f(void)` | `Parser._export_macro`           |
| Calling-convention macro in a declarator | `void * CJSON_CDECL f(...)`, `(CJSON_CDECL *a)`   | `Parser._skip_convention_macros` |
| Cast to an unknown type name             | `(lua_Number)k`, `~(Instruction)0`                | `Parser._starts_type_name`       |
| Pointer type argument                    | `cast(GCObject *, p)`                             | `Parser._pointer_type_argument`  |
| Macro next to a string                   | `"%" PRId64 "\n"`, `LUA_GNAME "."`                | `Parser._string_literal`         |
| Statement macro with a body              | `cJSON_ArrayForEach(item, array) { ... }`         | `Parser._parse_statement`        |

- `parse` reads `extern "<string>"` and an optional `{`, then the declarations inside as top-level items, and the
  matching `}`; the linkage specification leaves no node.
- `_macro_type_call` is tried in `declaration` context only, before any type: `NAME (...)` followed by optional `*`,
  a name and `(`. The macro name becomes the type word and its argument is skipped.
- `_export_macro` skips a name that is not a known type when a declaration keyword other than a qualifier follows it;
  for an all-caps name (`CONVENTION_MACRO_PATTERN`, `[A-Z][A-Z0-9_]+`) when qualifiers then a type keyword follow, or
  a name then `*` or a name; for another name when a name, optional `*` and another name follow (the first name is
  then extra).
- `_skip_convention_macros` runs before and after each `*` of a declarator: an all-caps name that is not a known
  type, followed by `*`, another name or `(*`, cannot be the declared name and is skipped.
- `(name)` with one unknown name is a cast when the next token is an identifier, number, char or string
  (`CAST_OPERAND_KINDS`), `~` or `!`: no expression puts an operand there. `(name *)` and `(name **)` are casts too.
- A call argument made of a name and `*` only, up to `,` or `)`, is a `TYPE_NAME` argument.
- An identifier next to a string literal (before or after it) is part of the `STRING_LITERAL` node, whose `value`
  joins the texts of all its tokens with a space.
- A call statement whose callee is a name, followed by `{` or one of `MACRO_LOOP_BODY_KEYWORDS` (`if`, `for`,
  `while`, `do`, `switch`, `return`, `break`, `continue`, `goto`) instead of `;`, is an `EXPRESSION_STATEMENT` with
  the fields `expression`, `body` (the statement after the call) and `macro_loop=True`; its children are the call and
  the body.

## 8. Units

`unit.py:CUnit` is everything known about one C/H file, built once by `unit.py:build_unit` and shared by every rule.

| Group     | Members                                                                                |
|-----------|----------------------------------------------------------------------------------------|
| Raw       | `source`, `tokens`, `comments`, `directives`, `macros`, `includes`                     |
| Tree      | `tree`, `errors`, `nodes(*kinds)`, `in_error(offset)`, `confidence` (`full`/`partial`) |
| Facts     | `functions`, `prototypes`, `variables`, `typedefs`, `calls`, `references`              |
| Positions | `tokens_on_line(line)`, `function_at(offset)`                                          |
| Contexts  | `token_contexts`, `offset_contexts`, `node_contexts` -> `sources/enums.py:CodeContext` |

`CUnit._inside` answers "is this offset in one of these spans" in O(log n): on the first question for a span list it
merges the spans into sorted disjoint intervals, kept in `_merged_spans` by name (`body`, `header`, `control`, `for`,
`condition`, `errors`), then bisects (plan 37, HARDEN-46). `offset_contexts` and `in_error` use it; the linear walk per
token made the rules quadratic on large files. The span lists are complete once `build_unit` returns, so the merged
intervals never go stale (`JT_hardening_context_lookup` compares both answers on every offset).

Contexts say where a token or node is: `file_scope`, `function_header`, `function_body`, `control_header`,
`for_header`, `condition`, `preprocessor`, `macro_body`, `comment`, `string`. Rules select on them through
`where.context` (`sources/rules/primitives/base.py`).

`unit.py:analysis_cache` is a context manager that keeps the last `ANALYSIS_CACHE_ENTRIES` (8) results of `lex_unit`
and `build_unit` in an `OrderedDict` (least recently used out first), keyed by (`"lex"`, path, raw bytes) and
(`"unit"`, path, raw bytes, type names) (plan 37, HARDEN-44). The fix engine turns it on (`sources/fixers/engine.py:
fix_file`, `sources/fixers/interactive.py`), so a fix proof and the scoped comparison of the same text share one
analysis. Nested blocks share the outer cache; outside a block (checks) nothing is kept.

Fact records (`ParameterInfo`, `FunctionInfo`, `VariableInfo`, `TypedefInfo`, `CallInfo`, `ReferenceInfo`) hold names,
nodes and the derived data rules need (storage, parameters, variadic, empty parameter list, constness...).

## 9. Project context

`project.py:ProjectContext` is the whole project: `files` by relative POSIX path, `units` (`LazyUnits`),
`type_names`, `facts` (`FileFacts` of every C/H file), indexes by name built from the facts only, and `languages`
(the `sources/languages/registry.py:LanguageRegistry` of the run).

| Index                  | Value by name                                                     |
|------------------------|-------------------------------------------------------------------|
| `function_definitions` | `Located[FunctionFact]` tuple                                     |
| `function_prototypes`  | `Located[FunctionFact]` tuple                                     |
| `calls`                | `Located[CallFact]` tuple                                         |
| `references`           | Paths of the files that use the name in an expression, path order |
| `variables`            | `Located[VariableFact]` tuple                                     |
| `typedefs`             | `Located[TypedefFact]` tuple                                      |
| `macros`               | `Located[MacroFact]` tuple                                        |
| `includes`             | By path, not by name: `IncludeFact` tuple of the file             |

`project.py:Located` pairs a fact with the path of its file (`path`, `item`). Facts carry no path and no line, so a
primitive that needs a node or a position reads the unit of its own file.

Queries for cross-file rules: `file`, `unit`, `language_unit`, `files_of_kind`, `files_of_language`, `function_exists`,
`is_called`, `callers`, `is_used_outside`, `resolve_include` (accepts `Include` and `IncludeFact`), `included_files`
(project files included directly or through other included files, sorted, the file itself excluded),
`dependency_digest`. The context is immutable (mapping proxies); a fixed project is a new context. `_memo` keeps derived
indexes (files by name, resolved includes, name digests) built on first use. `language_unit(path)` returns the unit of
any file from the frontend of its language: the `CUnit` of a C file, otherwise `LanguageFrontend.analyse` with the hints
of that language (`language_hints`), kept in `_memo`; None for `other`, binary and skipped files, and for a file whose
frontend raised (`analysis_failure`, `hints_failure`); a `ConfigError` of `hints` propagates. `frontend(language)` is
the frontend configured with the `[addon:<name>]` values of its addon (`addon_settings`) and the texts of the project
files its language declares (`project_files`, given by `build_project_context(project_files=)`); `languages.md` §4.6
and §4.7.

`ProjectContext.lexical_names` (3.9.2) maps each C/H file to its `lexical_typedef_names`, from the lex pass or the
given `lexical_names`, so that `engine/incremental.py:remember_project` stores them without a unit.

### 9.1 Facts

`facts.py:FileFacts` is what the cross-file indexes and the `Layer.PROJECT` primitives need from one C/H file:
`functions`, `prototypes` (`FunctionFact` with `ParameterFact`), `variables` (`VariableFact`), `typedefs`
(`TypedefFact`), `calls` (`CallFact`: name and caller), `references` (sorted names used in expressions, calls
included), `macros` (`MacroFact`, body as written), `includes` (`IncludeFact`), `identifiers` (sorted text of every
identifier token, directives and macro bodies included).

- `facts.py:extract_facts` builds them from a `CUnit`; they hold no path, no line number, no node and no token.
- They depend only on (content of the file, `ProjectContext.type_names`): the same pair always gives the same facts.
- `FileFacts.to_dict` gives plain JSON data with `"format": FACTS_FORMAT`; `FileFacts.from_dict` rebuilds an equal
  object and raises `ValueError` for malformed data or another format.
- `facts.py:lexical_typedef_names` gives the typedef names a file declares, from its tokens only; it depends on the
  content only.

### 9.2 Lazy units

`project.py:LazyUnits` is the `units` mapping. Listing, `len` and `in` parse nothing; `units[path]` (and
`ProjectContext.unit(path)`) lexes and parses that file with the project typedef names on first access and keeps
the unit. `build_project_context` stores the units it builds for files without given facts (`LazyUnits.store`), so
they are never parsed twice. `LazyUnits.built` lists the paths whose unit exists.

`ProjectContext.release(path)` drops the analysis of one file once the engine is done with it (plan 26, SPEED-04;
`engine.md` §3.5): `LazyUnits.release` for a C file, else its entry in `_memo["language_units"]`, whose `memo` dict
(models derived from the unit, plan 26 SPEED-01) is emptied too, so that a model still referenced elsewhere does not
keep the others alive. A later `unit(path)` or `language_unit(path)` builds the unit again from the same content and
typedef names, so callers never see the drop; a unit built again stays until the next `release` of its path.

A project whose memo holds `KEPT_UNITS_MEMO_KEY` (`sources/constants.py`, value `(cap, OrderedDict)`) keeps the units
of the most recent released paths while their estimated size (`UNIT_BYTES_PER_SOURCE_BYTE` times the size of each
file) stays within `cap` bytes, and drops the oldest ones (at least one is kept) through `ProjectContext._drop` (plan
30; in bytes since plan 38, MEM-05). The fix engine sets it on every project it builds (`engine.py:_kept`,
`FIX_UNIT_CACHE_BYTES` = 128 MiB): its proofs, renames and counters of project scope read the units of a pass again
after their checks ran, and a C++ unit was analysed about 15 times per file without it.

Memory of a check (3.9.2, plan 38 MEM-01 to MEM-03). The engine calls `build_project_context(keep_units=False,
targets=..., parse_context=...)` (`engine.md` §3.8); the fix engine and the tests keep the default `keep_units=True`.

| Item                          | `keep_units=True`           | `keep_units=False`                                                                                  |
|-------------------------------|-----------------------------|-----------------------------------------------------------------------------------------------------|
| `SourceFile` of a non-target  | Eager                       | Lazy (bytes only)                                                                                   |
| Tokens of the lex pass        | All kept for the parse pass | `TokenCache` within `CONTEXT_TOKEN_CACHE_BYTES` (64 MiB)                                            |
| Unit parsed for its facts     | Stored                      | Stored for the targets, in path order, up to `CONTEXT_UNIT_KEEP_BYTES` (256 MiB); dropped otherwise |
| Unit built later by `units[]` | Kept until `release`        | Kept, but only the `CONTEXT_UNITS_KEPT` (4) most recent ones                                        |
| Non-target C/H file           | Parsed for its facts        | Parsed only with `parse_context`; else lexed for names, no facts                                    |

- `TokenCache` estimates the tokens of a file at `TOKEN_BYTES_PER_SOURCE_BYTE` (46) per byte; `put` drops the oldest
  entries past its `limit`, never keeps a file larger than the limit, and `take` removes the entry it returns, so
  tokens are used once: by the parse pass, or by `LazyUnits.__getitem__` for a unit the parse pass did not keep.
- A C/H file whose bytes do not hold `typedef` (`TYPEDEF_KEYWORD`) declares no typedef name: it is not lexed in the
  name pass, and the parse pass lexes it once.
- A project that fits in `CONTEXT_UNIT_KEEP_BYTES` is parsed once; on a larger one, the units of the later targets are
  parsed again when their checks run (redis `src -p 1`: about 41 s to 60 s, 1.7 GB to about 640 MB).

| `LazyUnits` member | Content                                                                         |
|--------------------|---------------------------------------------------------------------------------|
| `built`            | Paths whose unit exists now, sorted                                             |
| `released`         | Paths dropped by `release` and not built again since                            |
| `parsed`           | Paths parsed at least once (`built` or `released`): what the cache tests assert |

A `None` entry of `language_units` (no frontend, `hints` or `analyse` raised) and the `unit_failures` entries are
never dropped, so `analysis_failure` gives the same answer before and after `release`.

`build_project_context` parameters:

| Parameter          | Role                                                                                          |
|--------------------|-----------------------------------------------------------------------------------------------|
| `contents`         | Content of every loaded file, by path                                                         |
| `root`             | Display name of the project root                                                              |
| `skipped`          | Files listed without content, with the reason                                                 |
| `facts`            | Known `FileFacts` by path; MUST come from the same content and the same project type names    |
| `lexical_names`    | Known `lexical_typedef_names` by path (same content); other files are lexed                   |
| `extra_type_names` | Typedef names declared outside `contents` (re-analysis of one file by the fix engine)         |
| `languages`        | `LanguageRegistry` of the run; None: `sources/languages/registry.py:VANILLA_LANGUAGES`        |
| `checked`          | Languages checked; files of the others are `other` (None: every language of the registry)     |
| `file_kinds`       | `[files]` entries as (glob, value), applied before the claims of the languages                |
| `known_files`      | Loaded `SourceFile`s by path, reused as they are (same content and detection; fix engine)     |
| `stop`             | Asked before each C/H file to lex or parse (time budget, memory checkpoint)                   |
| `keep_units`       | True: keep every unit parsed for facts; False: the memory rules above (3.9.2)                 |
| `targets`          | Files the run checks: eager sources, units kept within the byte cap                           |
| `parse_context`    | False: non-target C/H files are lexed for names only, without facts (ignored without targets) |

### 9.3 Dependency digest

`project.py:ProjectContext.dependency_digest(path)` hashes every cross-file fact a check on `path` may read. It
starts with `jccs-dependencies`, `DIGEST_VERSION` and the path, then adds:

1. for every name in `facts.identifiers` of the file: the hash of every declaration of that name in the project
   (function definitions and prototypes with their parameters, variables, typedefs, macros, each with its file);
2. for every function and variable the file defines: the hash of every use of that name in the project (each file
   that references it, and each call with its caller);
3. for every file of `included_files(path)`: its path and the hash of all its facts (`_facts_digest`). An included
   file without facts (a `.def` or `.inc` no language checks, `commands.def` of redis) is hashed by its raw content
   instead (plan 37, HARDEN-06; it raised `KeyError` before), so a change of that file changes the digest of the
   files that include it (`JT_hardening_include_without_facts`).

The per-name hashes are computed once for the whole project (`_name_digests`). A change in another file changes the
digest only when it changes a fact about one of these names or an included file. Lines are not facts, so moving code
in another file changes no digest. A file without facts (not C/H) has a digest of its path only.

## 10. Extension points

- New syntax construct: a `NodeKind` member in `sources/enums.py`, a `_parse_*` method in `parser.py:Parser`, its
  fields documented in the docstring of that method.
- New fact: a record class and its extraction in `unit.py:_extract_facts`. When rules need it across files, a fact
  class and a field in `facts.py:FileFacts` (with `to_dict`, `from_dict`, `extract_facts`), an increase of
  `FACTS_FORMAT`, an index in `project.py:build_project_context`, and its names in `_name_digests` so that
  `dependency_digest` covers it.
- New dependency rule: `project.py:dependency_digest` and an increase of `DIGEST_VERSION`.
- New context: a `CodeContext` member and its span in `unit.py:_index_tree` and `CUnit.offset_contexts`.

## 11. Invariants and limits

INVARIANT: tokenising is lossless; token texts rebuild the decoded text (`JT_ANALYSIS_JCCS_Lexer`,
`sources/selftest/cases.py:lexer_lossless`).
INVARIANT: no function of the package raises on file content; bad input becomes flags, tokens or `ERROR` nodes.
INVARIANT: offsets and columns count characters of the decoded text (code points), not bytes.
INVARIANT: models are immutable after `build_project_context`; a rule cannot change what another rule sees.
INVARIANT: `FileFacts` survive a JSON round trip unchanged (`JT_facts_round_trip`).
INVARIANT: a context built from given facts gives the same diagnostics as one built by parsing every file
(`JT_facts_only_context_diagnostics`).
INVARIANT: with every fact given, `build_project_context` parses nothing, and `unit(path)` parses that file once
(`JT_facts_lazy_units`).
INVARIANT: the dependency digest changes when another file changes a fact about a name the file uses, and not when
it only moves code (`JT_facts_dependency_digest`).
INVARIANT: `release(path)` never changes what a later query returns: the unit is built again, equal, on the next
`unit(path)` or `language_unit(path)`, and `analysis_failure(path)` is kept (`JT_project_release_c_unit`,
`JT_project_release_language_unit`, `JT_project_release_keeps_failure`).
INVARIANT: with `KEPT_UNITS_MEMO_KEY`, the released units that stay built are the most recent ones within `cap`
estimated bytes (`JT_project_release_kept_units`).
INVARIANT: a lazy `SourceFile` gives the same `text`, `lines` and positions as an eager one of the same bytes
(`source.py:SourceFile._derived` decodes with `_decode`, the code of `build_source_file`).
INVARIANT: `keep_units`, `targets` and `parse_context` change no diagnostic, cache key or report: the JSON and SARIF
digests of the bench and the corpus are unchanged (`scripts/bench.py`, `scripts/corpus.py`).
LIMIT:     with `parse_context` False, the non-target C/H files have no `FileFacts`: only correct because no rule of
the project layer runs then.
LIMIT:     the byte estimates (`TOKEN_BYTES_PER_SOURCE_BYTE`, `UNIT_BYTES_PER_SOURCE_BYTE`,
`DERIVED_BYTES_PER_SOURCE_BYTE`) were measured on C (redis `ziplist.c`); other content can cost more.
LIMIT:     a unit read after its `release` costs a second parse; the cross-file index of a language
(`ContextView.index`) builds the units of every file of the language at once, and keeps them until their own file is
done up to `CONTEXT_UNIT_KEEP_BYTES` estimated bytes; past it, each unit built for the index is released at once
(`languages.md` §4.5).
LIMIT:     a model derived from a unit and kept outside its `memo` keeps that unit alive after `release`: the
`lru_cache` of `jccs_python/primitives/code.py:_parsed` (256 entries) and the `generic:nodes_by_kind` slot of
`_memo` (one C tree).
LIMIT:     no preprocessing: macros are not expanded, conditionals are not evaluated, includes are not read.
LIMIT:     a typedef from an unseen header is unknown unless it ends in `_t` or is in `STANDARD_TYPE_NAMES`;
declarations using it may parse as expressions.
INVARIANT: `CUnit._inside` gives the same answer as a linear walk over the spans (`JT_hardening_context_lookup`).
INVARIANT: the parser never raises `RecursionError`: nesting past `PARSE_DEPTH_LIMIT` is an `ERROR` region, and a
stack exhausted anyway makes the whole file one `ERROR` region (`parser.py:parse_tokens`, `JT_hardening_deep_nesting`).
LIMIT:     the macro shapes of §7 are heuristics on names and following tokens: an all-caps name followed by another
name in a declarator is taken for a convention macro, and a lowercase export macro is recognised only before a type
then a declarator (`Parser._export_macro`).
LIMIT:     a statement macro is recognised only when its body starts with `{` or a statement keyword; `FOREACH(x) f(x);`
still needs a `;` after the call.
LIMIT:     `analysis_cache` holds 8 entries by count, not by size (plan 38 bounds the fix caches, not this one).
LIMIT:     only files of language `c` get a `CUnit`; `unit(path)` returns None for the others, and
`language_unit(path)` gives a Makefile its `TextUnit` (`languages.md` §4).
LIMIT:     the C indexes (`function_definitions` and the others) stay fields of `ProjectContext`; `project.index("c")`
of plan 20 (LANG-06) does not exist.
LIMIT:     the dependency digest is conservative: any change of a declaration of a name the file writes changes it,
even when no check reads that declaration (`project.py:dependency_digest`).
