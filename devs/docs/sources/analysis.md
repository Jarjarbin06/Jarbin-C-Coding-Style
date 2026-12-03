# analysis

Code:    sources/analysis/
Plans:   devs/plans/04-c-source-analysis.md, devs/plans/01-core-architecture.md
Checked: 2026-12-03

Reading, tokenising and parsing of the project files, and the in-memory project context every rule receives.

## 1. Responsibility

`sources/analysis/` turns raw file contents into immutable models: decoded files with lines, a lossless token stream,
preprocessor directives, an error-tolerant syntax tree per C/H file, extracted facts (functions, variables, calls...)
and a `ProjectContext` with cross-file indexes.

- It MUST depend only on `sources/enums.py` and the standard library. It imports no other JCCS package.
- It MUST NOT read the disk: callers pass bytes (`sources/engine/scanner.py:load_files` reads them).
- It MUST NOT raise on bad input: invalid UTF-8, unterminated literals and unparsable regions become flags, tokens or
  `ERROR` nodes.
- It knows nothing about rules: no rule, severity or diagnostic type appears here.

Consumers: `sources/engine/` (builds the context), `sources/rules/primitives/` (reads it), `sources/fixers/`
(re-parses fixed text), `sources/outputs/terminal/renderer.py` (source excerpts), `sources/selftest/cases.py`.

## 2. Files

| File            | Holds                                                                                        |
|-----------------|----------------------------------------------------------------------------------------------|
| `source.py`     | `SourceFile`, `Line`, `build_source_file`, `detect_file_kind`, visual column helpers         |
| `tokens.py`     | `Token`, `KEYWORDS`, `TRIVIA_KINDS`                                                          |
| `lexer.py`      | `Lexer`, `tokenize`: lossless C tokeniser with directive and `#define` tracking              |
| `directives.py` | `Directive`, `MacroDefinition`, `Include` and their `collect_*` functions                    |
| `syntax.py`     | `Node`: generic syntax tree node with kind, token span, children and named fields            |
| `parser.py`     | `Parser`, `parse_tokens`, `collect_typedef_names`, `is_type_name`                            |
| `unit.py`       | `CUnit` and its fact records (`FunctionInfo`, `VariableInfo`, ...), `lex_unit`, `build_unit` |
| `project.py`    | `ProjectContext`, `build_project_context`                                                    |

## 3. Data flow

```text
{path: bytes}
  -> project.py:build_project_context
       -> source.py:build_source_file          SourceFile (decoded text, lines, kind)
       -> unit.py:lex_unit -> lexer.py:tokenize every C/H file, lossless tokens
       -> parser.py:collect_typedef_names      typedef names of the whole project
       -> unit.py:build_unit                   per file:
            directives.py:collect_directives / collect_macros / collect_includes
            parser.py:parse_tokens             TRANSLATION_UNIT tree + ERROR nodes
            unit.py:_index_tree                nodes by kind, function / control / condition spans
            unit.py:_extract_facts             functions, prototypes, variables, typedefs, calls, references
  -> ProjectContext                            files, units, cross-file indexes by name
```

Every file is lexed before any file is parsed, so a file can use a typedef declared in another file
(`project.py:build_project_context`). `extra_type_names` adds names from outside the given contents; the fix engine
uses it to re-analyse one file of a larger project (`sources/fixers/engine.py:_single_file`).

## 4. Source files

`source.py:SourceFile` is the decoded view of one file; `source.py:build_source_file` never fails.

| Situation              | Result                                                 |
|------------------------|--------------------------------------------------------|
| UTF-8 BOM              | Removed from `text`, `has_bom` set; offsets exclude it |
| Invalid UTF-8          | Decoded with `surrogateescape`, `decode_error` set     |
| NUL byte               | `binary` set, `text` empty                             |
| `skipped` reason given | Content not decoded (oversize files from the scanner)  |

- File kind (`source.py:detect_file_kind`): `.c`, `.h`, `.mk` by extension, `Makefile`/`makefile`/`GNUmakefile` by
  name, `other` for the rest. Only `c` and `h` files are lexed and parsed (`SourceFile.is_c_like`).
- Lines (`source.py:split_lines`): one `Line` per physical line with its start offset, its text without end of line,
  and the end of line itself (`\n`, `\r\n`, `\r`, or `""` for a last line without one). A file ending with a line
  break has no extra empty line.
- Offsets are character offsets in `text`. `SourceFile.position` maps an offset to (line, column);
  `SourceFile.char_offset_of_byte` maps raw byte offsets to characters (byte-level regex checks).
- `source.py:visual_width` and `source.py:visual_overflow_index` count columns with tab stops (rule `C-F3`).

## 5. Tokens and lexer

- `lexer.py:tokenize` returns every character of the text as tokens: whitespace, newlines, comments and line splices
  included. Concatenating the token texts rebuilds the text.
- Each `tokens.py:Token` has kind, text, index in the stream, offset, start and end positions, and flags:
  `in_directive` (part of a `#...` line), `in_macro_body` (after the name and parameters of a `#define`),
  `terminated` (false for an unterminated string, char or block comment).
- `Token.is_trivia` (whitespace, newline, comment, splice) and `Token.is_significant` (what the parser sees) split
  the stream.
- The lexer tracks directives: after `#`, the directive name becomes a `DIRECTIVE` token, `<...>` after an include
  becomes `HEADER_NAME`, and a state machine (`DEFINE_NONE` to `DEFINE_BODY`) marks macro bodies.

## 6. Directives

`directives.py:collect_directives` groups the tokens of each `#` line (splices included) into a `Directive`: name,
operand text, conditional nesting `depth`, and a `continued` flag (line splice). `collect_macros` and
`collect_includes` derive `MacroDefinition` (name, parameters or `None`, body tokens) and `Include` (target, `system`
for `<...>`).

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
- Error recovery (`Parser._recover`): a region it cannot parse becomes an `ERROR` node that ends after a balanced
  `{...}` block or a top-level `;`, and parsing resumes. Errors created inside a region that is retried are discarded
  through `_error_marks`, so only the final `ERROR` nodes remain.
- `parser.py:parse_tokens` returns the `TRANSLATION_UNIT` node and the `ERROR` nodes. `parser.py:ParseError` is
  internal and never leaves the parser.

## 8. Units

`unit.py:CUnit` is everything known about one C/H file, built once by `unit.py:build_unit` and shared by every rule.

| Group     | Members                                                                                |
|-----------|----------------------------------------------------------------------------------------|
| Raw       | `source`, `tokens`, `comments`, `directives`, `macros`, `includes`                     |
| Tree      | `tree`, `errors`, `nodes(*kinds)`, `in_error(offset)`, `confidence` (`full`/`partial`) |
| Facts     | `functions`, `prototypes`, `variables`, `typedefs`, `calls`, `references`              |
| Positions | `tokens_on_line(line)`, `function_at(offset)`                                          |
| Contexts  | `token_contexts`, `offset_contexts`, `node_contexts` -> `sources/enums.py:CodeContext` |

Contexts say where a token or node is: `file_scope`, `function_header`, `function_body`, `control_header`,
`for_header`, `condition`, `preprocessor`, `macro_body`, `comment`, `string`. Rules select on them through
`where.context` (`sources/rules/primitives/base.py`).

Fact records (`ParameterInfo`, `FunctionInfo`, `VariableInfo`, `TypedefInfo`, `CallInfo`, `ReferenceInfo`) hold names,
nodes and the derived data rules need (storage, parameters, variadic, empty parameter list, constness...).

## 9. Project context

`project.py:ProjectContext` is the whole project in memory: `files` and `units` by relative POSIX path, `type_names`,
and indexes by name built from every unit (`function_definitions`, `function_prototypes`, `calls`, `references`,
`variables`, `typedefs`, `macros`), plus `includes` by path.

Queries for cross-file rules: `file`, `unit`, `files_of_kind`, `function_exists`, `is_called`, `callers`,
`is_used_outside`, `resolve_include`. The context is immutable (mapping proxies); a fixed project is a new context.

## 10. Extension points

- New syntax construct: a `NodeKind` member in `sources/enums.py`, a `_parse_*` method in `parser.py:Parser`, its
  fields documented in the docstring of that method.
- New fact: a record class and its extraction in `unit.py:_extract_facts`, then an index in
  `project.py:build_project_context` when rules need it by name across files.
- New context: a `CodeContext` member and its span in `unit.py:_index_tree` and `CUnit.offset_contexts`.

## 11. Invariants and limits

INVARIANT: tokenising is lossless; token texts rebuild the decoded text (`JT_ANALYSIS_JCCS_Lexer`,
`sources/selftest/cases.py:lexer_lossless`).
INVARIANT: no function of the package raises on file content; bad input becomes flags, tokens or `ERROR` nodes.
INVARIANT: offsets and columns count characters of the decoded text (code points), not bytes.
INVARIANT: models are immutable after `build_project_context`; a rule cannot change what another rule sees.
LIMIT:     no preprocessing: macros are not expanded, conditionals are not evaluated, includes are not read.
LIMIT:     a typedef from an unseen header is unknown unless it ends in `_t` or is in `STANDARD_TYPE_NAMES`;
declarations using it may parse as expressions.
LIMIT:     `CUnit.offset_contexts` scans span lists linearly; cost grows with the number of functions per file.
LIMIT:     only `.c` and `.h` files get a `CUnit`; Makefiles and other files are text only.
TODO:      plan 04 still names tree-sitter (SRC-01) while the code is the hand-written parser; update the plan.
