# 23: Python addon

Code:    addons/jccs-python/
Plans:   18-addon-system.md, 19-public-api.md, 20-language-frontends.md, 21-extension-registries.md, 22-rulesets.md,
         25-inline-suppression.md, 28-fix-coverage.md
Checked: 2026-12-15
Status:  implemented (1.0.0; step 7, native suppression forms of 1.3.0, done 2026-12-15, released with JCCS 3.5.0)
Version: jccs-python 1.0.0
Prefix:  PYTHON-

What the official addon `jccs-python` is: the language `python` on the standard `tokenize` and `ast` modules, three
rulesets that each hold only what their own guide states (`pep8`, default; `google`; `pep257`), shared parameterised
primitives, safe layout fixers proven by an AST verifier, presets, errors, self-test and tests.

## 1. Purpose and scope

Plan 18 (section 1, ADD-14, ADD-20) puts `jccs-python` out of the scope of JCCS 3.0.0 as an official addon of this
repository, with its own plan and its own 1.0.0 release. This plan is that plan.

In scope for `jccs-python` 1.0.0:

- the distribution `addons/jccs-python/`, its manifest, versioning and release (section 2);
- the language `python` and its file kinds `python:source` and `python:stub` (section 3);
- the frontend: lossless tokens, a syntax tree with error nodes, the vocabulary, the verifier (section 4);
- the primitives and fixers, shared by every ruleset and parameterised per guide (sections 5 and 6);
- three rulesets, every rule citing its section of its own guide (section 7):

  | Set      | Guide                                                         | Default | Prefix |
  |----------|---------------------------------------------------------------|---------|--------|
  | `pep8`   | PEP 8, Style Guide for Python Code                             | yes     | `PYPEP8-`  |
  | `google` | Google Python Style Guide (`google.github.io/styleguide/pyguide.html`) | no | `PYGOOGLE-` |
  | `pep257` | PEP 257, Docstring Conventions                                | no      | `PYPEP257-` |

- presets, the `[addon:python]` settings, errors, self-test cases, tests, performance targets and documentation
  (sections 8 to 11).

Out of scope (PYTHON-15):

| Topic                                                                                            | Reason                                                                                                     |
|--------------------------------------------------------------------------------------------------|------------------------------------------------------------------------------------------------------------|
| Type checking (PEP 484 semantics, Google 3.19.2 to 3.19.15)                                      | A type checker's job (mypy, pyright); a style checker cannot decide types                                  |
| Linting beyond the guides (unused names, undefined names, pylint checks the guides do not state) | Not a style rule of any of the three guides                                                                |
| Formatting whole files (black, ruff format)                                                      | JCCS fixes findings one by one, safe fixes only (plan 07)                                                  |
| Google 2.1 Lint (running pylint)                                                                 | The guide asks for a tool run, not a property of the code                                                  |
| Notebooks (`*.ipynb`)                                                                            | JSON container; cells are not a file of one language (LIMIT of plan 20); out of the 1.x series (PYTHON-03) |
| Cross-file rules (import cycles, public API of a package)                                        | No guide rule needs them; facts and link stay empty in 1.0.0 (PYTHON-18)                                   |
| Designing inline suppression                                                                     | JCCS core feature, 3.5.0 (plan 25); native forms declared in 1.3.0 (section 4.7, PYTHON-14)                |
| Embedded languages (SQL in strings, doctest code)                                                | One language per file (plan 20, LIMIT)                                                                     |

## 2. Distribution and layout

### 2.1 Distribution

```toml
[project]
name = "jccs-python"
version = "1.0.0"
requires-python = ">=3.12"
dependencies = ["jarbin-c-coding-style>=3.0,<4"]

[project.optional-dependencies]
dev = ["jarbin-toolkit-jartest==0.3.0.3", "pycodestyle", "pep8-naming", "pydocstyle"]

[project.entry-points."jccs.addons"]
python = "jccs_python.addon:ADDON"
```

- The distribution is `jccs-python`, the entry point and the addon name are `python`, the import package is
  `jccs_python` (ADD-02). It has its own semantic version and `CHANGELOG.md`, released independently of JCCS (ADD-20).
- It imports `jccs_api` and the standard library only, never `sources` (ADD-06); `check_manifest` enforces it.
- JCCS 3.0.0 closes the core gaps before any addon ships: `manual_review` and the generic primitives accept every
  language, and a frontend receives the `[addon:<name>]` settings of the project. The addon needs no workaround
  (PYTHON-13).
- The `dev` extra holds the test runner and the reference checkers used by the parity tests only (section 10.3); the
  addon never imports them at run time (PYTHON-01).
- Rule files and presets are package data (`importlib.resources`), as in the sample addon.

### 2.2 Layout

```text
addons/jccs-python/
  pyproject.toml               distribution jccs-python, entry point python
  README.md                    install, enable, rulesets, presets, settings, rule index
  CHANGELOG.md                 Keep a Changelog, own versions
  jccs_python/
    __init__.py
    addon.py                   manifest ADDON, cheap to import (ADD-07)
    frontend.py                PythonFrontend, PythonUnit, vocabulary, hints
    tokens.py                  lossless token stream over tokenize, fallback lexer
    tree.py                    ast -> Node mapping, chunked recovery, error nodes
    verifier.py                PythonVerifier
    settings.py                typed [addon:python] values, target version
    errors.py                  python:E0001, python:E0002
    primitives/                one module per primitive family (section 5)
    fixers/                    whitespace, blank lines, indentation, comments, commas, quotes (section 6)
    selftest.py                cases of jccs addons --test python
    rulesets/
      pep8/ruleset.ini         + <category>/<rule>.ini
      google/ruleset.ini       + <category>/<rule>.ini
      pep257/ruleset.ini       + <category>/<rule>.ini
    presets/
      pep8.ini  google.ini  pep257.ini  relaxed.ini
  docs/rules/                  pages generated by jccs_api.docs.generate_rule_pages
  tests/
    __main__.py
    JT/JT_CONTRACT.py  JT_UNITS.py  JT_RUNS.py  helpers.py
    JT/UNITS/  JT/RUNS/  corpus/
```

### 2.3 Manifest

```python
ADDON: Addon = Addon(
    name="python",
    api=1,
    title="Python",
    summary="PEP 8, Google and PEP 257 style checks for Python sources.",
    homepage="https://github.com/Jarjarbin06/Jarbin-C-Coding-Style/tree/main/addons/jccs-python",
    issues="https://github.com/Jarjarbin06/Jarbin-C-Coding-Style/issues",
    docs_url="https://github.com/Jarjarbin06/Jarbin-C-Coding-Style/blob/main/addons/jccs-python/docs/rules/{category}.md#{name}",
    languages=(
        Language(
            name="python",
            kinds={"source": ("*.py", "*.pyw"), "stub": ("*.pyi",)},
            shebangs=("python", "python3"),
            frontend=ref("jccs_python.frontend:PythonFrontend"),
            comment_syntax=("#",),
        ),
    ),
    primitives=ref("jccs_python.primitives:PRIMITIVES"),
    fixers=ref("jccs_python.fixers:FIXERS"),
    rulesets="rulesets",
    presets="presets",
    config=(
        ConfigKey("target_version", "str", default="auto", description="Oldest Python version the code supports."),
        ConfigKey("known_first_party", "list", default=(), description="Top-level modules of the project."),
        ConfigKey("known_third_party", "list", default=(), description="Top-level modules installed from outside."),
        ConfigKey("test_files", "list", default=("test_*.py", "*_test.py", "tests/**"), description="Test modules."),
    ),
    errors=ref("jccs_python.errors"),
    selftest=ref("jccs_python.selftest:cases"),
)
```

The `line_length` key of the plan 18 example and the code `PYPEP8-N1` of the plan 21 example are illustrations; this plan
replaces them (line lengths are rule arguments, PYTHON-11; codes follow PYTHON-09).

## 3. Language and file kinds

| Kind            | Claims                      | Strength | Notes                                                    |
|-----------------|-----------------------------|----------|----------------------------------------------------------|
| `python:source` | `*.py`, `*.pyw`             | 2        | Modules, scripts, `__init__.py`                          |
| `python:source` | shebang `python`, `python3` | 1        | Files without a claimed extension (`scripts/run`)        |
| `python:stub`   | `*.pyi`                     | 2        | Stubs (PEP 484); rules state per kind whether they apply |

- No vanilla language claims these patterns: no conflict (LANG-05). Another addon claiming `*.py` stops the run until
  `[files]` decides.
- A shebang `python3.12` is not claimed (exact names only, plan 20 §3.2): LIMIT, the project writes
  `[files] scripts/run = python`.
- Stubs skip the rules whose guide addresses runtime code (docstrings presence, `main` guard, function length,
  mutable defaults); each such rule writes `applies_to = python:source` (PYTHON-02).

## 4. Frontend design

### 4.1 Identity

| Attribute    | Value                                                                                                    |
|--------------|----------------------------------------------------------------------------------------------------------|
| `name`       | `python`                                                                                                 |
| `version`    | `1+py<major>.<minor>` of the running interpreter (`1+py3.12`): tokens and trees depend on it (PYTHON-17) |
| `layers`     | `REPOSITORY`, `TEXT`, `TOKENS`, `SYNTAX` (no `PROJECT`, PYTHON-18)                                       |
| `vocabulary` | section 4.4                                                                                              |
| `verifier`   | `PythonVerifier` (section 4.6)                                                                           |
| settings     | The typed `[addon:python]` values, handed to the frontend by JCCS 3.0.0 (section 8.2)                    |

### 4.2 Tokens

`analyse` reads `source.text` (decoded by JCCS; a non UTF-8 file already gets `jccs/encoding`) and runs
`tokenize.generate_tokens` on it (PYTHON-04). The standard tokenizer is not lossless, so the frontend rebuilds a lossless
stream (PYTHON-05):

| `tokenize` output                                  | Python token kind (`kind`)                              | Trivia | Common kind  |
|----------------------------------------------------|---------------------------------------------------------|--------|--------------|
| `NAME` in `keyword.kwlist`                         | `keyword`                                               | no     | `keyword`    |
| `NAME` in `keyword.softkwlist`                     | `identifier`, flag `soft_keyword`                       | no     | `identifier` |
| other `NAME`                                       | `identifier`                                            | no     | `identifier` |
| `NUMBER`                                           | `number`                                                | no     | `number`     |
| `STRING`                                           | `string`                                                | no     | `string`     |
| `FSTRING_START`, `_MIDDLE`, `_END`                 | `fstring_start`, `fstring_middle`, `fstring_end`        | no     | -            |
| `TSTRING_START`, `_MIDDLE`, `_END` (3.14+)         | `tstring_start`, `tstring_middle`, `tstring_end`        | no     | -            |
| `OP` brackets, `,`, `;`, `:`, `.`, `@` (decorator) | `punctuator`                                            | no     | `punctuator` |
| other `OP`                                         | `operator`                                              | no     | `operator`   |
| `COMMENT`                                          | `comment`                                               | yes    | `comment`    |
| `NEWLINE` (end of a logical line)                  | `newline`                                               | no     | `newline`    |
| `NL` (non-logical line break)                      | `nl`                                                    | yes    | -            |
| `INDENT`, `DEDENT`                                 | `indent` (spans the indentation), `dedent` (zero width) | no     | -            |
| gap between two tokens: spaces, tabs, form feeds   | `whitespace`                                            | yes    | `whitespace` |
| gap holding `\` and a line break                   | `continuation`                                          | yes    | -            |
| text after a `TokenError` (section 4.3)            | `unknown`, flag `error`                                 | no     | `unknown`    |
| `ENDMARKER`, `ENCODING`                            | dropped                                                 | -      | -            |

- The text of every token MUST be the slice of `source.text` between its start and end positions, never
  `TokenInfo.string`: an `FSTRING_MIDDLE` holding `{{` reports `a{` for the three characters `a{{` (checked on
  Python 3.15.2), so `string` loses characters.
- `tokenize` positions are (line, column) in characters of the decoded text; the frontend converts them to offsets
  with the line starts of `SourceFile` once per file. CRLF, lone CR and form feeds keep their exact text.
- `INDENT` is not a gap token: it owns the indentation of its line, so the indentation primitives read it directly.
- Flags: `docstring` on the string token that is the first statement of a module, class or function (from the tree);
  `bracket_depth:<n>` is not a flag, the primitives compute depth from punctuators (purity, no per-token state).

### 4.3 Error tolerance

Since Python 3.12 `tokenize` uses the C tokenizer: it no longer yields `ERRORTOKEN` for most errors and raises
`tokenize.TokenError` instead (unterminated string, EOF in a multi-line statement); `ast.parse` raises `SyntaxError`
at the first error and has no recovery. `analyse` MUST never raise (plan 20 §4.1), so (PYTHON-06):

1. Tokens: the generator is consumed until it raises; the tokens already produced are kept; the rest of the text,
   from the start of the line of the error position, goes through the fallback lexer of `tokens.py` (a regex lexer
   giving `whitespace`, `nl`, `comment`, `string`, `identifier`, `number`, `operator`, `unknown`), whose first token
   carries the flag `error`. The stream stays lossless.
2. Tree, step 1: `ast.parse(text, feature_version=target)`, with the target version resolved once per run
   (section 8.3). Success gives the whole tree.
3. Tree, step 2, on `SyntaxError`: the file is cut into top-level chunks at each `newline` or `nl` token followed by
   a line that starts at column 0 with a token other than a comment, a closing bracket, `else`, `elif`, `except`,
   `finally` or `case`; decorators stay with the definition below them. Each chunk is parsed alone (line numbers
   moved with `ast.increment_lineno`); a chunk that fails becomes one `error` node spanning its tokens, with the
   `SyntaxError` message in its fields.
4. `unit.errors` lists every `TokenError` and `SyntaxError` with its position; the engine turns them into
   `jccs/syntax-error` when a rule of the language needs `SYNTAX` (plan 20 §6.3).

- Primitives at `TOKENS` run on every file, broken or not; primitives at `SYNTAX` skip `error` nodes and run on the
  healthy chunks.
- An `IndentationError` (E112, E113 of pycodestyle) is a syntax error: no rule reports it twice (PYTHON-15).

### 4.4 Syntax tree

`tree.py` maps the `ast` tree to `jccs_api.analysis.Node`s: kind, first and last token, children, fields.

| `ast` class                                                                        | Node kind                                                                                            | Common kind it uses or aliases                                                                                      |
|------------------------------------------------------------------------------------|------------------------------------------------------------------------------------------------------|---------------------------------------------------------------------------------------------------------------------|
| `Module`                                                                           | `file`                                                                                               | `file`                                                                                                              |
| `FunctionDef`, `AsyncFunctionDef`, `Lambda`                                        | `function_definition` (field `async`), `lambda`                                                      | `function_definition`                                                                                               |
| `ClassDef`                                                                         | `class_definition`                                                                                   | `class_definition`                                                                                                  |
| `arg`                                                                              | `parameter`                                                                                          | `parameter`                                                                                                         |
| `If`, `For`, `AsyncFor`, `While`, `Return`, `Call`, `Name`, `Import`, `ImportFrom` | `if`, `for`, `for` (field `async`), `while`, `return`, `call`, `identifier`, `import`, `import_from` | `if`, `loop` (alias of `for`, `while`), `return`, `call`, `identifier`, `import` (alias of `import`, `import_from`) |
| `Constant` of `str` / numbers                                                      | `string`, `number`                                                                                   | `string`, `number`                                                                                                  |
| `Expr` holding the first `Constant` str of a body                                  | `docstring`                                                                                          | -                                                                                                                   |
| every other class                                                                  | snake_case of the class name (`ann_assign`, `except_handler`, `match_case`)                          | -                                                                                                                   |
| failed chunk (section 4.3)                                                         | `error`                                                                                              | `error`                                                                                                             |

- Positions: `ast` columns are UTF-8 byte offsets (`col_offset` of `x` in `é = 1; x = 2` is 8, not 7, on Python
  3.15.2); `tree.py` converts them to character offsets per line before finding the first and last tokens (PYTHON-05).
- Fields: the `ast` fields useful to primitives, as plain values (`name`, `decorators`, `is_method`, `is_public`,
  `scope`: `module`, `class`, `function`); never the `ast` objects themselves, so units stay serialisable for tests.
- Contexts (`Vocabulary.contexts`): `comment`, `string`, `docstring`, `fstring`, `bracket`, `annotation`,
  `decorator`, `module`, `class_body`, `function_body`.

### 4.5 Hints, facts and link

| Hook                | Behaviour                                                                                                                                                 |
|---------------------|-----------------------------------------------------------------------------------------------------------------------------------------------------------|
| `hints`             | Target version and first-party names (top-level names of the module index and `known_first_party`), third-party names; no module names (plan 26 SPEED-05) |
| `facts`, `link`     | Defaults (empty): no rule of the three guides needs a cross-file fact (PYTHON-18)                                                                         |
| `dependency_digest` | SHA-256 of the module names under the top-level packages a file imports names from (`from x import y`, light text scan); "" when there are none           |

The module index is a pure function of the paths, so it needs no I/O (plan 20 §4.2). It is built by one function
(`frontend.py:project_index` of `indexed_paths`: the Python files that are neither binary nor skipped, the files of
the `hints` pre-pass) for the first-party names of the hints, for the module names that `PYGOOGLE-I1`
(`modules_only`) reads, and for the dependency digests. Until plan 26 the module names were a hint (`modules`), so
adding any module changed the cache key of every Python file; now it changes the key of the files that import from
its package only (a new top-level package still changes the first-party hint, so every key). The target version of
`target_version = auto` is resolved in `hints` too (section 8.3), so the content of `pyproject.toml` is part of the
hints hash and of every cache key. `known_first_party` and
`known_third_party` of `[addon:python]` complete it; `sys.stdlib_module_names` of the running interpreter gives the
standard library.

### 4.6 Verifier

`PythonVerifier.same_program(before, after)` returns None only when every condition holds (PYTHON-07):

1. neither unit has an error (no fix is accepted on a file with a syntax error);
2. `ast.dump(tree, include_attributes=False)` is equal before and after (same program: names, literals, docstring
   values, structure);
3. the comment texts, with all whitespace removed, are equal and in the same order (comments are not in the tree).

`health(unit)` gives `Health(errors=len(unit.errors), items=number of top-level statements)`.

- Whitespace inside a string, a docstring or an f-string literal part is a value: a fix that changes it is refused
  by condition 2, so trailing whitespace inside a multi-line string is reported and never removed (LIMIT).
- A fix that changes non-whitespace tokens but not the tree (`'''` to `"""`, a redundant trailing comma) passes the
  verifier; whether such a fix is declared `safe` is decided per rule (section 6).

### 4.7 Inline suppression

Inline suppression is a JCCS core feature for every language, decided by plan 25 and shipping in JCCS 3.5.0
(re-targeted from 3.1.0 on 2026-12-15); this plan does not design it (PYTHON-14). `jccs-python` 1.0.0 depends on
`jarbin-c-coding-style>=3.0,<4` and works with JCCS 3.0.0 without inline suppression: it declares
`comment_syntax = ("#",)` and no native form. In 3.5.0 the JCCS form (`# jccs: ignore[PYPEP8-E501] -- <reason>`)
works in Python files through the comment tokens of section 4.2, with no addon change.

`jccs-python` 1.3.0 depends on `jarbin-c-coding-style>=3.5,<4`, calls `jccs_api.require(2)` and declares the native
forms of plan 25 §6.3 with `NativeSuppression`:

| Tool     | Form                                                       | Scope              | Names resolved through                                                                                                           |
|----------|------------------------------------------------------------|--------------------|----------------------------------------------------------------------------------------------------------------------------------|
| `noqa`   | `# noqa: <codes>`                                          | line               | Rule codes and aliases (`E501`, `PYPEP8-E501`, `D100`)                                                                           |
| `noqa`   | `# ruff: noqa: <codes>`, own line in the module header     | file               | Same                                                                                                                             |
| `pylint` | `# pylint: disable=<names>` at the end of a line           | line               | The `names` table of the form: pylint names whose message checks the same statement as a rule (`line-too-long` -> `PYPEP8-E501`) |
| `pylint` | `# pylint: disable-next=<names>`                           | next physical line | Same                                                                                                                             |
| `pylint` | `# pylint: disable=<names>`, own line in the module header | file               | Same                                                                                                                             |

- The `names` table is not an alias table: PYTHON-09 (exact-match aliases only) is unchanged, and pylint names never
  become selectors elsewhere (`--only line-too-long` stays an error).
- Bare `# noqa`, `# flake8: noqa`, `# pylint: disable=all` and a scoped own-line `disable` inside a block are
  recognised and never honoured (plan 25 §6.4); `# type: ignore` is never read.
- Each project chooses the honoured tools with `[suppressions] native` (plan 25 §10.1); the presets of section 8.1
  set `policy = allow` and `native = all` from 1.3.0.
- The `pylint_comment` exemption of `PYGOOGLE-L1` is a statement of Google 3.2 (such comments may exceed 80 columns),
  not a suppression: it holds in every version.

## 5. Primitives

### 5.1 Vanilla primitives reused

| Primitive       | Layer        | Used for                                                                                                                              |
|-----------------|--------------|---------------------------------------------------------------------------------------------------------------------------------------|
| `text_regex`    | `TEXT`       | Trailing whitespace (`PYPEP8-W291`, `PYPEP8-W293`, `PYGOOGLE-W8`), encoding declaration (`PYPEP8-P101`), shebang form (`PYGOOGLE-M2`) |
| `path_pattern`  | `REPOSITORY` | Module and package names (`PYPEP8-P902`, `PYPEP8-P903`, `PYGOOGLE-N1`)                                                                |
| `manual_review` | `SYNTAX`     | Every manual review item (`detection = manual`), targets `file`, `function_definition`, `class_definition`                            |
| `node_metric`   | `SYNTAX`     | Function length (`PYGOOGLE-F10`), target `function_definition`, measure lines                                                         |

`line_metric` is not reused for line length: the guides exempt lines (pycodestyle's long URL in a comment, Google's
imports, URLs and pylint comments) and count docstring lines apart, which needs tokens (`python:line_length`).

### 5.2 Python primitives

Every primitive is shared by the rulesets: the guides differ by arguments (79 or 80 columns, `pep257` or `google`
docstrings), never by code (PYTHON-10). Each takes an `aspect` (enum) choosing one check of its family, so that one rule
file maps to one guide statement.

| Primitive                | Layer    | Main parameters                                                                                                                                                                                                                                           | Aspects                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                     |
|--------------------------|----------|-----------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------|---------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------|
| `python:indentation`     | `TOKENS` | `indent_size` (int, 4)                                                                                                                                                                                                                                    | `multiple`, `comment_multiple`, `comment_expected`, `comment_unexpected`, `over_indented`, `tabs`, `mixed`                                                                                                                                                                                                                                                                                                                                                                                                                                  |
| `python:continuation`    | `TOKENS` | `indent_size` (4), `with_backslash_min` (int, Google: 3 context managers)                                                                                                                                                                                 | `missing`, `closing_bracket`, `same_as_next`, `over_visual`, `under_visual`, `unaligned_hanging`, `aligned_or_hanging`, `backslash`, `redundant_backslash`, `break_after_operator`                                                                                                                                                                                                                                                                                                                                                          |
| `python:line_length`     | `TOKENS` | `max` (int), `scope` (`code`, `doc`), `exempt` (list: `url_comment`, `import`, `url_or_path_comment`, `long_string`, `pylint_comment`)                                                                                                                    | -                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                           |
| `python:spacing`         | `TOKENS` | `operators` (list), `allow_alignment` (bool)                                                                                                                                                                                                              | `inside_brackets`, `before_punctuation`, `after_punctuation`, `before_call_paren`, `around_operator`, `multiple_around_operator`, `tab_around_operator`, `operator_symmetry`, `operator_keywords`, `keyword_equals`, `annotated_equals`, `annotation_colon`, `return_arrow`, `slice_colon`                                                                                                                                                                                                                                                  |
| `python:blank_lines`     | `SYNTAX` | `count` (int), `max` (int)                                                                                                                                                                                                                                | `top_level`, `after_top_level`, `method`, `consecutive`, `after_def_line`                                                                                                                                                                                                                                                                                                                                                                                                                                                                   |
| `python:comments`        | `TOKENS` | `min_gap` (int, 2), `todo_pattern` (regex)                                                                                                                                                                                                                | `inline_gap`, `inline_start`, `block_start`, `block_hashes`, `sentence_case`, `todo_format`                                                                                                                                                                                                                                                                                                                                                                                                                                                 |
| `python:statements`      | `SYNTAX` | -                                                                                                                                                                                                                                                         | `colon_compound`, `multi_clause_one_line`, `semicolon_compound`, `semicolon`, `redundant_parens`                                                                                                                                                                                                                                                                                                                                                                                                                                            |
| `python:imports`         | `SYNTAX` | `groups` (list), `blank_between_groups` (bool), `exempt_modules` (list: `typing`, `collections.abc`, `typing_extensions`)                                                                                                                                 | `one_per_line`, `top_of_file`, `groups`, `sorted`, `wildcard`, `relative`, `modules_only`, `alias`, `dunder_order`                                                                                                                                                                                                                                                                                                                                                                                                                          |
| `python:comparisons`     | `SYNTAX` | -                                                                                                                                                                                                                                                         | `none_equality`, `bool_equality`, `bool_identity`, `not_is`, `type_equality`, `len_truth`, `slice_prefix`                                                                                                                                                                                                                                                                                                                                                                                                                                   |
| `python:constructs`      | `SYNTAX` | `names` (list, per pattern), `max` (int)                                                                                                                                                                                                                  | `bare_except`, `broad_except`, `lambda_assignment`, `mutable_default`, `call_default`, `base_exception`, `exception_class`, `finally_exit`, `inconsistent_return`, `string_concat_loop`, `string_plus_format`, `logging_format`, `staticmethod`, `power_feature`, `dict_keys_iteration`, `readlines_iteration`, `open_without_with`, `assert_statement`, `total_ordering`, `public_without_all`, `mutable_global`, `nested_function`, `map_filter_lambda`, `main_guard`, `shebang_without_main`, `implicit_optional`, `missing_annotations` |
| `python:naming`          | `SYNTAX` | `target` (enum), `style` (`snake_case`, `cap_words`, `upper_snake`, `lower`), `ignore_names` (word_set), `forbidden` (list), `allowed_single` (list), `suffix` (str), `type_suffixes` (list), `classmethod_decorators`, `staticmethod_decorators` (lists) | targets: `class`, `exception`, `function`, `method`, `argument`, `function_variable`, `class_variable`, `global_variable`, `constant`, `type_var`, `first_argument`, `dunder`, `single_char`, `mangled`, `type_in_name`                                                                                                                                                                                                                                                                                                                     |
| `python:docstrings`      | `SYNTAX` | `style` (`pep8`, `pep257`, `google`), `scope` (list: `module`, `package`, `class`, `function`, `method`, `init`, `magic`), `public_only` (bool), `min_lines` (int), `skip_overrides` (bool), `max_summary` (int), `section_indent` (list: 2, 4)           | `present`, `comment_after_def`, `closing_quotes`, `one_line`, `blank_before`, `blank_after`, `summary_blank`, `indentation`, `triple_double`, `raw_backslash`, `summary_period`, `summary_mood`, `mood_consistency`, `not_signature`, `summary_line`, `args_section`, `returns_section`, `yields_section`, `raises_section`, `attributes_section`, `section_format`                                                                                                                                                                         |
| `python:metrics`         | `SYNTAX` | `max` (int)                                                                                                                                                                                                                                               | `comprehension_clauses`, `lambda_length`, `conditional_lines`, `try_statements`                                                                                                                                                                                                                                                                                                                                                                                                                                                             |
| `python:quotes`          | `TOKENS` | `prefer` (`consistent`, `single`, `double`)                                                                                                                                                                                                               | `consistent`, `avoid_escape`, `triple_double`                                                                                                                                                                                                                                                                                                                                                                                                                                                                                               |
| `python:trailing_commas` | `TOKENS` | -                                                                                                                                                                                                                                                         | `singleton_parens`, `multiline_missing`, `same_line_redundant`                                                                                                                                                                                                                                                                                                                                                                                                                                                                              |

- Every primitive declares `languages = ("python",)`; parameters are validated at rule load (plan 21 §4.3).
- `python:docstrings` with `style = google` parses `Args:`, `Returns:`, `Yields:`, `Raises:`, `Attributes:` sections
  (header with a colon, items indented 2 or 4 spaces consistently in the file, `name: text` or `name (type): text`);
  with `pep257` it reads only summary, blank lines, quotes and indentation; `pep8` reads only presence and closing
  quotes.
- Heuristic aspects (constants by naming and single assignment, imperative mood by a word list, `len_truth`,
  `string_concat_loop`, `modules_only` outside the module index) report with `detection = heuristic`, severity
  `info` unless a guide uses MUST-level words ("never", "always", "do not").
- `modules_only` decides exactly for first-party modules (module index) and for `sys.stdlib_module_names` top-level
  packages whose attribute is known to be a module (`os.path`); otherwise it reports only names that cannot be modules
  (`CapWords`, `UPPER_CASE`); no import is executed (purity).

## 6. Fixers

| Fixer                                 | Kind   | Fixes                                                                                           | Verifier result                                        |
|---------------------------------------|--------|-------------------------------------------------------------------------------------------------|--------------------------------------------------------|
| `strip_trailing_whitespace` (vanilla) | safe   | W291, W293, `PYGOOGLE-W8`; refused inside strings by the verifier                               | tokens and tree unchanged                              |
| `python:fix_spacing`                  | safe   | Every `python:spacing` aspect                                                                   | whitespace only                                        |
| `python:fix_blank_lines`              | safe   | Every `python:blank_lines` aspect                                                               | `nl` tokens only                                       |
| `python:reindent`                     | safe   | `multiple`, `over_indented`, `tabs`, `mixed` (whole block, tab stops of 8 as Python reads them) | tree unchanged or refused                              |
| `python:fix_continuation`             | safe   | Continuation aspects except `backslash`                                                         | whitespace inside brackets only                        |
| `python:fix_comment`                  | safe   | `inline_gap`, `inline_start`, `block_start` (not `block_hashes`: E266 has no fixer, PYTHON-25)  | comment text modulo whitespace unchanged               |
| `python:triple_double_quotes`         | safe   | `'''` to `"""` when the string holds no `"""` and does not end with `"`                         | tree unchanged                                         |
| `python:remove_trailing_comma`        | safe   | `same_line_redundant`                                                                           | tree unchanged                                         |
| `python:split_imports`                | unsafe | `one_per_line`                                                                                  | tree changes (one `Import` per name)                   |
| `python:compare_singleton`            | unsafe | `none_equality`, `bool_equality`, `not_is`                                                      | tree changes; proven by its expected tree              |
| `python:remove_semicolon`             | safe   | `semicolon`, `semicolon_compound`; compound statement bodies refused                            | tree unchanged                                         |

- Safe means: listed `fix = safe` in the rule and proven by the verifier on every application (PYTHON-19). Fixes that
  change names, operators or statements are `unsafe` and never applied by `--fix` (plan 07).
- No fixer for naming, docstring content, imports order, lambdas or line length: they need human choices.
- `PYPEP8-E266` (`block_hashes`) has no fixer: `python:fix_comment` does not collapse a run of `#` (PYTHON-25). Its fix
  is P-09 of plan 28.
- `python:compare_singleton` keeps the parentheses an operand needs (`(a or b) == None` to `(a or b) is None`), puts the
  singleton on the right (`None != a` to `a is not None`), and proposes an edit only when the new text parses to the
  tree of the file with the comparison replaced (plan 28, D-04). `==` and `is` still differ for a custom `__eq__`, so
  it stays unsafe.
- Every fixer is idempotent and checked by `check_fixers` on the rule examples (plan 21 §6).

## 7. Rulesets

### 7.1 Principles

- A ruleset holds only rules stated by its official guide, and each rule cites the exact section of that guide in
  `[standard] ref` (PYTHON-08). A pycodestyle, pep8-naming or pydocstyle check that the guide does not state is not
  shipped, even when the tools enable it by default (table 7.6).
- Conventions are never mixed in a ruleset. Users combine them in their configuration: `[rulesets] python = pep8`
  plus `[rules] enable = python:pep257/*` adds the PEP 257 rules to the PEP 8 run (SET-09).
- Where a guide only refers to another document (PEP 8 Documentation Strings: "Conventions for writing good
  documentation strings ... are immortalized in PEP 257"), the set holds at most one manual review item citing the
  guide's own wording, never the rules of the other document.
- Statements a checker cannot decide are `detection = manual` review items (vanilla practice, plan 22 §10).
- Categories are the sections of each guide; `silent` stays empty because no category is borrowed from another guide.

### 7.2 Codes and aliases

| Set      | Code form                                                                                                                                | Aliases                                                                  |
|----------|------------------------------------------------------------------------------------------------------------------------------------------|--------------------------------------------------------------------------|
| `pep8`   | `PYPEP8-<tool code>` when pycodestyle or pep8-naming checks the same statement (`PYPEP8-E501`, `PYPEP8-N801`); `PYPEP8-P<nnn>` otherwise | The bare tool code (`E501`, `N801`), only for `PYPEP8-<tool code>` rules |
| `google` | `PYGOOGLE-<letter><n>`, letter per category (section 7.4)                                                                                | None (no pylint message names)                                           |
| `pep257` | `PYPEP257-D<nnn>` when pydocstyle checks the same statement; `PYPEP257-P<n>` otherwise                                                   | The bare pydocstyle code (`D100`), only for `PYPEP257-D<nnn>` rules      |

- Prefixes are enforced (SET-07) and distinct per language: `PYPEP8-`, `PYGOOGLE-`, `PYPEP257-`.
- Codes users already type (`--disable E501`, `[rule:E501]`) keep working through aliases, which are unique per
  language (plan 21 §5.4): each bare tool code belongs to the one set whose guide states it (PYTHON-09).
- A tool code is an alias only when the rule checks exactly what the tool checks (PYTHON-09). The parity test
  (section 10.3) enforces it: a difference is either a bug of the rule or removes the alias, and the rule then takes
  a `P` code. `PYPEP8-E203` keeps its alias only if the parity test shows that pycodestyle exempts slice colons as PEP 8
  does; otherwise it becomes `PYPEP8-P306`.
- No pylint message name is an alias of any rule.

Legend of the tables below: Sev is the severity (`info`, `minor`, `major`); Det is the detection (A automatic,
H heuristic, M manual); Fix is the fixer kind (S safe, U unsafe, `-` none). "manual, target X" is the vanilla
`manual_review` with that target; manual items have severity `info`.

### 7.3 Ruleset `pep8`

`ruleset.ini`: `name = pep8`, `language = python`, `title = PEP 8`, `code_prefix = PYPEP8-`, `default = true`;
`[standard] name = PEP 8 -- Style Guide for Python Code`, `url = https://peps.python.org/pep-0008/`. Refs below
name the section and sub-section of PEP 8.

indentation

| Code          | Alias | ID                                      | Ref                            | Sev   | Det | Primitive, aspect                  | Fix |
|---------------|-------|-----------------------------------------|--------------------------------|-------|-----|------------------------------------|-----|
| `PYPEP8-E101` | E101  | `indentation/mixed_tabs_and_spaces`     | Code Lay-out > Tabs or Spaces? | major | A   | `indentation` `mixed`              | S   |
| `PYPEP8-W191` | W191  | `indentation/tabs`                      | Code Lay-out > Tabs or Spaces? | minor | A   | `indentation` `tabs`               | S   |
| `PYPEP8-E111` | E111  | `indentation/four_spaces`               | Code Lay-out > Indentation     | minor | A   | `indentation` `multiple`, size 4   | S   |
| `PYPEP8-E114` | E114  | `indentation/comment_four_spaces`       | Code Lay-out > Indentation     | minor | A   | `indentation` `comment_multiple`   | S   |
| `PYPEP8-E115` | E115  | `indentation/comment_expected_indent`   | Comments > Block Comments      | minor | A   | `indentation` `comment_expected`   | S   |
| `PYPEP8-E116` | E116  | `indentation/comment_unexpected_indent` | Comments > Block Comments      | minor | A   | `indentation` `comment_unexpected` | S   |
| `PYPEP8-E117` | E117  | `indentation/over_indented`             | Code Lay-out > Indentation     | minor | A   | `indentation` `over_indented`      | S   |
| `PYPEP8-E122` | E122  | `indentation/continuation_missing`      | Code Lay-out > Indentation     | minor | A   | `continuation` `missing`           | S   |
| `PYPEP8-E124` | E124  | `indentation/closing_bracket`           | Code Lay-out > Indentation     | minor | A   | `continuation` `closing_bracket`   | S   |
| `PYPEP8-E125` | E125  | `indentation/continuation_distinct`     | Code Lay-out > Indentation     | minor | A   | `continuation` `same_as_next`      | S   |
| `PYPEP8-E127` | E127  | `indentation/visual_over_indented`      | Code Lay-out > Indentation     | minor | A   | `continuation` `over_visual`       | S   |
| `PYPEP8-E128` | E128  | `indentation/visual_under_indented`     | Code Lay-out > Indentation     | minor | A   | `continuation` `under_visual`      | S   |
| `PYPEP8-E131` | E131  | `indentation/hanging_unaligned`         | Code Lay-out > Indentation     | minor | A   | `continuation` `unaligned_hanging` | S   |

line_length

| Code          | Alias | ID                                  | Ref                                                                   | Sev   | Det | Primitive, aspect                                                 | Fix |
|---------------|-------|-------------------------------------|-----------------------------------------------------------------------|-------|-----|-------------------------------------------------------------------|-----|
| `PYPEP8-E501` | E501  | `line_length/code_lines`            | Code Lay-out > Maximum Line Length                                    | minor | A   | `line_length` `code`, `@max_line_length` 79, exempt `url_comment` | -   |
| `PYPEP8-W505` | W505  | `line_length/doc_lines`             | Code Lay-out > Maximum Line Length                                    | minor | A   | `line_length` `doc`, `@max_doc_length` 72, active (PYTHON-21)     | -   |
| `PYPEP8-E502` | E502  | `line_length/backslash_in_brackets` | Code Lay-out > Maximum Line Length                                    | minor | A   | `continuation` `redundant_backslash`                              | S   |
| `PYPEP8-W504` | W504  | `line_length/break_before_operator` | Code Lay-out > Should a Line Break Before or After a Binary Operator? | info  | H   | `continuation` `break_after_operator`                             | -   |

blank_lines

| Code          | Alias | ID                            | Ref                        | Sev   | Det | Primitive, aspect                            | Fix |
|---------------|-------|-------------------------------|----------------------------|-------|-----|----------------------------------------------|-----|
| `PYPEP8-E302` | E302  | `blank_lines/top_level`       | Code Lay-out > Blank Lines | minor | A   | `blank_lines` `top_level`, count 2           | S   |
| `PYPEP8-E305` | E305  | `blank_lines/after_top_level` | Code Lay-out > Blank Lines | minor | A   | `blank_lines` `after_top_level`, 2           | S   |
| `PYPEP8-E301` | E301  | `blank_lines/methods`         | Code Lay-out > Blank Lines | minor | A   | `blank_lines` `method`, count 1              | S   |
| `PYPEP8-E303` | E303  | `blank_lines/sparingly`       | Code Lay-out > Blank Lines | info  | H   | `blank_lines` `consecutive`, max 2, 1 nested | S   |

encoding and imports

| Code          | Alias | ID                         | Ref                                      | Sev   | Det | Primitive, aspect                                                   | Fix |
|---------------|-------|----------------------------|------------------------------------------|-------|-----|---------------------------------------------------------------------|-----|
| `PYPEP8-P101` | -     | `encoding/no_declaration`  | Code Lay-out > Source File Encoding      | info  | A   | `text_regex` (coding cookie, lines 1-2)                             | -   |
| `PYPEP8-E401` | E401  | `imports/one_per_line`     | Code Lay-out > Imports                   | minor | A   | `imports` `one_per_line`                                            | U   |
| `PYPEP8-E402` | E402  | `imports/top_of_file`      | Code Lay-out > Imports                   | minor | A   | `imports` `top_of_file`                                             | -   |
| `PYPEP8-P201` | -     | `imports/groups`           | Code Lay-out > Imports                   | minor | H   | `imports` `groups` (stdlib, third party, local; blank line between) | -   |
| `PYPEP8-P202` | -     | `imports/no_wildcard`      | Code Lay-out > Imports                   | minor | A   | `imports` `wildcard`                                                | -   |
| `PYPEP8-P203` | -     | `imports/dunder_placement` | Code Lay-out > Module Level Dunder Names | minor | A   | `imports` `dunder_order`                                            | -   |

whitespace

| Code          | Alias | ID                                    | Ref                                                                  | Sev   | Det | Primitive, aspect                                | Fix |
|---------------|-------|---------------------------------------|----------------------------------------------------------------------|-------|-----|--------------------------------------------------|-----|
| `PYPEP8-E201` | E201  | `whitespace/after_open_bracket`       | Whitespace in Expressions and Statements > Pet Peeves                | minor | A   | `spacing` `inside_brackets`                      | S   |
| `PYPEP8-E202` | E202  | `whitespace/before_close_bracket`     | Pet Peeves                                                           | minor | A   | `spacing` `inside_brackets`                      | S   |
| `PYPEP8-E203` | E203  | `whitespace/before_punctuation`       | Pet Peeves                                                           | minor | A   | `spacing` `before_punctuation` (slice exception) | S   |
| `PYPEP8-P301` | -     | `whitespace/slice_colon`              | Pet Peeves                                                           | minor | A   | `spacing` `slice_colon`                          | S   |
| `PYPEP8-E211` | E211  | `whitespace/before_call_paren`        | Pet Peeves                                                           | minor | A   | `spacing` `before_call_paren`                    | S   |
| `PYPEP8-E221` | E221  | `whitespace/multiple_before_operator` | Pet Peeves                                                           | minor | A   | `spacing` `multiple_around_operator`             | S   |
| `PYPEP8-E222` | E222  | `whitespace/multiple_after_operator`  | Pet Peeves                                                           | minor | A   | `spacing` `multiple_around_operator`             | S   |
| `PYPEP8-E223` | E223  | `whitespace/tab_before_operator`      | Other Recommendations                                                | minor | A   | `spacing` `tab_around_operator`                  | S   |
| `PYPEP8-E224` | E224  | `whitespace/tab_after_operator`       | Other Recommendations                                                | minor | A   | `spacing` `tab_around_operator`                  | S   |
| `PYPEP8-E225` | E225  | `whitespace/around_operator`          | Other Recommendations (assignment, augmented, comparisons, Booleans) | minor | A   | `spacing` `around_operator`                      | S   |
| `PYPEP8-P302` | -     | `whitespace/operator_symmetry`        | Other Recommendations                                                | minor | A   | `spacing` `operator_symmetry`                    | S   |
| `PYPEP8-P303` | -     | `whitespace/operator_keywords`        | Other Recommendations (`in`, `is`, `and`, `or`, `not`)               | minor | A   | `spacing` `operator_keywords`                    | S   |
| `PYPEP8-P304` | -     | `whitespace/annotation_colon`         | Other Recommendations; Variable Annotations                          | minor | A   | `spacing` `annotation_colon`                     | S   |
| `PYPEP8-P305` | -     | `whitespace/return_arrow`             | Other Recommendations                                                | minor | A   | `spacing` `return_arrow`                         | S   |
| `PYPEP8-E251` | E251  | `whitespace/keyword_equals`           | Other Recommendations                                                | minor | A   | `spacing` `keyword_equals`                       | S   |
| `PYPEP8-E252` | E252  | `whitespace/annotated_default`        | Other Recommendations                                                | minor | A   | `spacing` `annotated_equals`                     | S   |
| `PYPEP8-W291` | W291  | `whitespace/trailing`                 | Other Recommendations                                                | minor | A   | `text_regex` `(?<=\S)[ \t]+$`                    | S   |
| `PYPEP8-W293` | W293  | `whitespace/blank_line`               | Other Recommendations                                                | minor | A   | `text_regex` `^[ \t]+$`                          | S   |

statements, trailing commas, strings

| Code          | Alias | ID                                    | Ref                                             | Sev   | Det | Primitive, aspect                       | Fix |
|---------------|-------|---------------------------------------|-------------------------------------------------|-------|-----|-----------------------------------------|-----|
| `PYPEP8-E701` | E701  | `statements/colon_compound`           | Other Recommendations ("generally discouraged") | info  | A   | `statements` `colon_compound`           | -   |
| `PYPEP8-P401` | -     | `statements/multi_clause_one_line`    | Other Recommendations ("never")                 | minor | A   | `statements` `multi_clause_one_line`    | -   |
| `PYPEP8-E702` | E702  | `statements/semicolon_compound`       | Other Recommendations                           | minor | A   | `statements` `semicolon_compound`       | S   |
| `PYPEP8-P501` | -     | `trailing_commas/singleton_parens`    | When to Use Trailing Commas                     | info  | A   | `trailing_commas` `singleton_parens`    | -   |
| `PYPEP8-P502` | -     | `trailing_commas/one_item_per_line`   | When to Use Trailing Commas                     | info  | H   | `trailing_commas` `multiline_missing`   | -   |
| `PYPEP8-P503` | -     | `trailing_commas/not_on_closing_line` | When to Use Trailing Commas                     | minor | A   | `trailing_commas` `same_line_redundant` | S   |
| `PYPEP8-P601` | -     | `strings/consistent_quotes`           | String Quotes                                   | info  | H   | `quotes` `consistent`                   | -   |
| `PYPEP8-P602` | -     | `strings/avoid_backslash_quotes`      | String Quotes                                   | minor | A   | `quotes` `avoid_escape`                 | -   |
| `PYPEP8-P603` | -     | `strings/triple_double_quotes`        | String Quotes                                   | minor | A   | `quotes` `triple_double`                | S   |

comments and docstrings

| Code          | Alias | ID                              | Ref                                                  | Sev   | Det | Primitive, aspect                                 | Fix |
|---------------|-------|---------------------------------|------------------------------------------------------|-------|-----|---------------------------------------------------|-----|
| `PYPEP8-E261` | E261  | `comments/inline_gap`           | Comments > Inline Comments                           | minor | A   | `comments` `inline_gap`, min 2                    | S   |
| `PYPEP8-E262` | E262  | `comments/inline_start`         | Comments > Inline Comments                           | minor | A   | `comments` `inline_start`                         | S   |
| `PYPEP8-E265` | E265  | `comments/block_start`          | Comments > Block Comments                            | minor | A   | `comments` `block_start`                          | S   |
| `PYPEP8-E266` | E266  | `comments/block_hashes`         | Comments > Block Comments                            | minor | A   | `comments` `block_hashes`                         | -   |
| `PYPEP8-P701` | -     | `comments/sentences`            | Comments                                             | info  | H   | `comments` `sentence_case`                        | -   |
| `PYPEP8-P702` | -     | `comments/up_to_date`           | Comments                                             | info  | M   | manual, target `file`                             | -   |
| `PYPEP8-P703` | -     | `comments/english`              | Comments                                             | info  | M   | manual, target `file`                             | -   |
| `PYPEP8-P704` | -     | `comments/inline_sparingly`     | Comments > Inline Comments                           | info  | M   | manual, target `file`                             | -   |
| `PYPEP8-P801` | -     | `docstrings/public`             | Comments > Documentation Strings                     | minor | A   | `docstrings` `present`, style `pep8`, public only | -   |
| `PYPEP8-P802` | -     | `docstrings/non_public_comment` | Comments > Documentation Strings                     | info  | H   | `docstrings` `comment_after_def`                  | -   |
| `PYPEP8-P803` | -     | `docstrings/multiline_closing`  | Comments > Documentation Strings                     | minor | A   | `docstrings` `closing_quotes`                     | -   |
| `PYPEP8-P804` | -     | `docstrings/one_line_closing`   | Comments > Documentation Strings                     | minor | A   | `docstrings` `one_line`                           | -   |
| `PYPEP8-P805` | -     | `docstrings/conventions`        | Comments > Documentation Strings (refers to PEP 257) | info  | M   | manual, target `function`                         | -   |

naming

| Code          | Alias | ID                              | Ref                                                                       | Sev   | Det | Primitive, aspect                         | Fix |
|---------------|-------|---------------------------------|---------------------------------------------------------------------------|-------|-----|-------------------------------------------|-----|
| `PYPEP8-E741` | E741  | `naming/ambiguous_names`        | Naming Conventions > Names to Avoid                                       | minor | A   | `naming` `single_char`, forbidden `l O I` | -   |
| `PYPEP8-N801` | N801  | `naming/class_names`            | Naming Conventions > Class Names                                          | minor | A   | `naming` `class`, `cap_words`             | -   |
| `PYPEP8-N818` | N818  | `naming/exception_suffix`       | Naming Conventions > Exception Names                                      | info  | H   | `naming` `exception`, suffix `Error`      | -   |
| `PYPEP8-N808` | N808  | `naming/type_variable_names`    | Naming Conventions > Type Variable Names                                  | minor | A   | `naming` `type_var`                       | -   |
| `PYPEP8-N802` | N802  | `naming/function_names`         | Naming Conventions > Function and Variable Names                          | minor | A   | `naming` `function`, `snake_case`         | -   |
| `PYPEP8-N806` | N806  | `naming/function_variables`     | Naming Conventions > Function and Variable Names                          | minor | A   | `naming` `function_variable`              | -   |
| `PYPEP8-N803` | N803  | `naming/argument_names`         | Naming Conventions > Function and Variable Names                          | minor | A   | `naming` `argument`                       | -   |
| `PYPEP8-N815` | N815  | `naming/class_scope_mixed_case` | Naming Conventions > Function and Variable Names                          | info  | H   | `naming` `class_variable`                 | -   |
| `PYPEP8-N816` | N816  | `naming/global_mixed_case`      | Naming Conventions > Global Variable Names                                | info  | H   | `naming` `global_variable`                | -   |
| `PYPEP8-N804` | N804  | `naming/classmethod_cls`        | Naming Conventions > Function and Method Arguments                        | minor | A   | `naming` `first_argument` `cls`           | -   |
| `PYPEP8-N805` | N805  | `naming/method_self`            | Naming Conventions > Function and Method Arguments                        | minor | A   | `naming` `first_argument` `self`          | -   |
| `PYPEP8-N807` | N807  | `naming/no_invented_dunder`     | Descriptive: Naming Styles (`__double_leading_and_trailing_underscore__`) | minor | A   | `naming` `dunder`                         | -   |
| `PYPEP8-P901` | -     | `naming/constants`              | Naming Conventions > Constants                                            | info  | H   | `naming` `constant`, `upper_snake`        | -   |
| `PYPEP8-P902` | -     | `naming/module_names`           | Naming Conventions > Package and Module Names                             | minor | A   | `path_pattern`                            | -   |
| `PYPEP8-P903` | -     | `naming/package_names`          | Naming Conventions > Package and Module Names                             | info  | A   | `path_pattern` (underscores discouraged)  | -   |
| `PYPEP8-P904` | -     | `naming/reflect_usage`          | Naming Conventions > Overriding Principle                                 | info  | M   | manual, target `file`                     | -   |

programming and design

| Code           | Alias | ID                               | Ref                            | Sev   | Det | Primitive, aspect                  | Fix |
|----------------|-------|----------------------------------|--------------------------------|-------|-----|------------------------------------|-----|
| `PYPEP8-E711`  | E711  | `programming/none_comparison`    | Programming Recommendations    | minor | A   | `comparisons` `none_equality`      | U   |
| `PYPEP8-E712`  | E712  | `programming/bool_comparison`    | Programming Recommendations    | minor | A   | `comparisons` `bool_equality`      | U   |
| `PYPEP8-P1001` | -     | `programming/bool_identity`      | Programming Recommendations    | minor | A   | `comparisons` `bool_identity`      | -   |
| `PYPEP8-E714`  | E714  | `programming/is_not`             | Programming Recommendations    | minor | A   | `comparisons` `not_is`             | U   |
| `PYPEP8-E721`  | E721  | `programming/isinstance`         | Programming Recommendations    | minor | A   | `comparisons` `type_equality`      | -   |
| `PYPEP8-P1002` | -     | `programming/startswith`         | Programming Recommendations    | minor | H   | `comparisons` `slice_prefix`       | -   |
| `PYPEP8-P1003` | -     | `programming/sequence_truth`     | Programming Recommendations    | info  | H   | `comparisons` `len_truth`          | -   |
| `PYPEP8-E722`  | E722  | `programming/bare_except`        | Programming Recommendations    | major | A   | `constructs` `bare_except`         | -   |
| `PYPEP8-E731`  | E731  | `programming/lambda_assignment`  | Programming Recommendations    | minor | A   | `constructs` `lambda_assignment`   | -   |
| `PYPEP8-P1004` | -     | `programming/exception_base`     | Programming Recommendations    | minor | A   | `constructs` `base_exception`      | -   |
| `PYPEP8-P1005` | -     | `programming/consistent_returns` | Programming Recommendations    | minor | A   | `constructs` `inconsistent_return` | -   |
| `PYPEP8-P1006` | -     | `programming/finally_exit`       | Programming Recommendations    | major | A   | `constructs` `finally_exit`        | -   |
| `PYPEP8-P1007` | -     | `programming/rich_comparisons`   | Programming Recommendations    | info  | H   | `constructs` `total_ordering`      | -   |
| `PYPEP8-P1008` | -     | `programming/try_minimal`        | Programming Recommendations    | info  | H   | `metrics` `try_statements`         | -   |
| `PYPEP8-P1009` | -     | `programming/string_join`        | Programming Recommendations    | info  | H   | `constructs` `string_concat_loop`  | -   |
| `PYPEP8-P1010` | -     | `programming/exception_chaining` | Programming Recommendations    | info  | M   | manual, target `function`          | -   |
| `PYPEP8-P1011` | -     | `programming/none_default_test`  | Programming Recommendations    | info  | M   | manual, target `function`          | -   |
| `PYPEP8-P1012` | -     | `programming/context_managers`   | Programming Recommendations    | info  | M   | manual, target `function`          | -   |
| `PYPEP8-P1101` | -     | `design/public_interface`        | Public and Internal Interfaces | info  | H   | `constructs` `public_without_all`  | -   |
| `PYPEP8-P1102` | -     | `design/inheritance`             | Designing for Inheritance      | info  | M   | manual, target `class`             | -   |

Totals: 103 rules (77 automatic, 17 heuristic, 9 manual); 60 carry a tool alias.

### 7.4 Ruleset `google`

`ruleset.ini`: `name = google`, `title = Google Python Style Guide`, `code_prefix = PYGOOGLE-`, `default = false`;
`[standard] url = https://google.github.io/styleguide/pyguide.html`. Refs are the section numbers and titles of the
guide. Code letters: I imports, E exceptions, G global state, F functions, X expressions, L layout, W whitespace,
Q strings, C comments, D docstrings, N naming, M main and resources, T type annotations.

imports, exceptions, global state, functions

| Code           | ID                                 | Ref                                          | Sev   | Det | Primitive, aspect                                                                 | Fix |
|----------------|------------------------------------|----------------------------------------------|-------|-----|-----------------------------------------------------------------------------------|-----|
| `PYGOOGLE-I1`  | `imports/modules_only`             | 2.2 Imports                                  | minor | H   | `imports` `modules_only`, exempt `typing`, `collections.abc`, `typing_extensions` | -   |
| `PYGOOGLE-I2`  | `imports/alias_use`                | 2.2 Imports                                  | info  | M   | manual, target `file`                                                             | -   |
| `PYGOOGLE-I3`  | `imports/full_package_path`        | 2.3 Packages                                 | minor | A   | `imports` `relative`                                                              | -   |
| `PYGOOGLE-I4`  | `imports/one_per_line`             | 3.13 Imports formatting                      | minor | A   | `imports` `one_per_line` (typing exemption)                                       | U   |
| `PYGOOGLE-I5`  | `imports/groups`                   | 3.13 Imports formatting                      | minor | H   | `imports` `groups` (`__future__`, stdlib, third party, project)                   | -   |
| `PYGOOGLE-I6`  | `imports/sorted`                   | 3.13 Imports formatting                      | minor | A   | `imports` `sorted` (full path, case-insensitive)                                  | -   |
| `PYGOOGLE-I7`  | `imports/top_of_file`              | 3.13 Imports formatting                      | minor | A   | `imports` `top_of_file`                                                           | -   |
| `PYGOOGLE-E1`  | `exceptions/catch_all`             | 2.4 Exceptions                               | minor | H   | `constructs` `broad_except` (bare, `Exception`, `BaseException` without re-raise) | -   |
| `PYGOOGLE-E2`  | `exceptions/assert_validation`     | 2.4 Exceptions                               | info  | H   | `constructs` `assert_statement` (non-test files)                                  | -   |
| `PYGOOGLE-E3`  | `exceptions/try_minimal`           | 2.4 Exceptions                               | info  | H   | `metrics` `try_statements`                                                        | -   |
| `PYGOOGLE-E4`  | `exceptions/class_definition`      | 2.4 Exceptions                               | minor | A   | `constructs` `exception_class` (base, `Error` suffix, no stutter)                 | -   |
| `PYGOOGLE-G1`  | `global_state/mutable_globals`     | 2.5 Mutable Global State                     | info  | H   | `constructs` `mutable_global`                                                     | -   |
| `PYGOOGLE-F1`  | `functions/nested_closure`         | 2.6 Nested/Local/Inner Classes and Functions | info  | H   | `constructs` `nested_function`                                                    | -   |
| `PYGOOGLE-F2`  | `functions/comprehension_clauses`  | 2.7 Comprehensions & Generator Expressions   | minor | A   | `metrics` `comprehension_clauses`, max 1 `for`, 1 `if`                            | -   |
| `PYGOOGLE-F3`  | `functions/lambda_one_liner`       | 2.10 Lambda Functions                        | minor | A   | `metrics` `lambda_length`, max 80                                                 | -   |
| `PYGOOGLE-F4`  | `functions/conditional_expression` | 2.11 Conditional Expressions                 | info  | H   | `metrics` `conditional_lines`                                                     | -   |
| `PYGOOGLE-F5`  | `functions/mutable_default`        | 2.12 Default Argument Values                 | major | A   | `constructs` `mutable_default`                                                    | -   |
| `PYGOOGLE-F6`  | `functions/call_default`           | 2.12 Default Argument Values                 | minor | H   | `constructs` `call_default`                                                       | -   |
| `PYGOOGLE-F7`  | `functions/properties`             | 2.13 Properties                              | info  | M   | manual, target `function`                                                         | -   |
| `PYGOOGLE-F8`  | `functions/no_staticmethod`        | 2.17 Function and Method Decorators          | info  | A   | `constructs` `staticmethod`                                                       | -   |
| `PYGOOGLE-F9`  | `functions/decorators`             | 2.17 Function and Method Decorators          | info  | M   | manual, target `function`                                                         | -   |
| `PYGOOGLE-F10` | `functions/length`                 | 3.18 Function length                         | info  | H   | `node_metric` lines of `function_definition`, max 40                              | -   |
| `PYGOOGLE-F11` | `functions/getters_setters`        | 3.15 Getters and Setters                     | info  | M   | manual, target `class`                                                            | -   |

expressions, layout, whitespace

| Code           | ID                              | Ref                                         | Sev   | Det | Primitive, aspect                                                                                                    | Fix |
|----------------|---------------------------------|---------------------------------------------|-------|-----|----------------------------------------------------------------------------------------------------------------------|-----|
| `PYGOOGLE-X1`  | `expressions/default_iterators` | 2.8 Default Iterators and Operators         | minor | A   | `constructs` `dict_keys_iteration`, `readlines_iteration`                                                            | -   |
| `PYGOOGLE-X2`  | `expressions/map_filter_lambda` | 2.10 Lambda Functions                       | info  | H   | `constructs` `map_filter_lambda`                                                                                     | -   |
| `PYGOOGLE-X3`  | `expressions/none_comparison`   | 2.14 True/False Evaluations                 | minor | A   | `comparisons` `none_equality`                                                                                        | U   |
| `PYGOOGLE-X4`  | `expressions/bool_comparison`   | 2.14 True/False Evaluations                 | minor | A   | `comparisons` `bool_equality`                                                                                        | U   |
| `PYGOOGLE-X5`  | `expressions/implicit_false`    | 2.14 True/False Evaluations                 | info  | H   | `comparisons` `len_truth`                                                                                            | -   |
| `PYGOOGLE-X6`  | `expressions/power_features`    | 2.19 Power Features                         | info  | H   | `constructs` `power_feature` (metaclass, `__del__`, `__import__`, `sys._getframe`)                                   | -   |
| `PYGOOGLE-X7`  | `expressions/threading`         | 2.18 Threading                              | info  | M   | manual, target `file`                                                                                                | -   |
| `PYGOOGLE-L1`  | `layout/line_length`            | 3.2 Line length                             | minor | A   | `line_length` `code`, `@max_line_length` 80, exempt `import`, `url_or_path_comment`, `long_string`, `pylint_comment` | -   |
| `PYGOOGLE-L2`  | `layout/no_backslash`           | 3.2 Line length                             | minor | A   | `continuation` `backslash`, `with_backslash_min` 3                                                                   | -   |
| `PYGOOGLE-L3`  | `layout/semicolons`             | 3.1 Semicolons                              | minor | A   | `statements` `semicolon`                                                                                             | S   |
| `PYGOOGLE-L4`  | `layout/parentheses`            | 3.3 Parentheses                             | minor | A   | `statements` `redundant_parens`                                                                                      | -   |
| `PYGOOGLE-L5`  | `layout/four_spaces`            | 3.4 Indentation                             | minor | A   | `indentation` `multiple`, size 4                                                                                     | S   |
| `PYGOOGLE-L6`  | `layout/no_tabs`                | 3.4 Indentation                             | minor | A   | `indentation` `tabs`                                                                                                 | S   |
| `PYGOOGLE-L7`  | `layout/continuation`           | 3.4 Indentation                             | minor | A   | `continuation` `aligned_or_hanging`                                                                                  | S   |
| `PYGOOGLE-L8`  | `layout/trailing_comma`         | 3.4.1 Trailing commas in sequences of items | minor | A   | `trailing_commas` `multiline_missing`                                                                                | -   |
| `PYGOOGLE-L9`  | `layout/blank_top_level`        | 3.5 Blank Lines                             | minor | A   | `blank_lines` `top_level`, count 2                                                                                   | S   |
| `PYGOOGLE-L10` | `layout/blank_methods`          | 3.5 Blank Lines                             | minor | A   | `blank_lines` `method`, count 1                                                                                      | S   |
| `PYGOOGLE-L11` | `layout/no_blank_after_def`     | 3.5 Blank Lines                             | minor | A   | `blank_lines` `after_def_line`                                                                                       | S   |
| `PYGOOGLE-L12` | `layout/one_statement_per_line` | 3.14 Statements                             | minor | A   | `statements` `colon_compound`                                                                                        | -   |
| `PYGOOGLE-L13` | `layout/one_line_clauses`       | 3.14 Statements                             | minor | A   | `statements` `multi_clause_one_line`                                                                                 | -   |
| `PYGOOGLE-W1`  | `whitespace/brackets`           | 3.6 Whitespace                              | minor | A   | `spacing` `inside_brackets`                                                                                          | S   |
| `PYGOOGLE-W2`  | `whitespace/before_punctuation` | 3.6 Whitespace                              | minor | A   | `spacing` `before_punctuation`                                                                                       | S   |
| `PYGOOGLE-W3`  | `whitespace/after_punctuation`  | 3.6 Whitespace                              | minor | A   | `spacing` `after_punctuation`                                                                                        | S   |
| `PYGOOGLE-W4`  | `whitespace/call_paren`         | 3.6 Whitespace                              | minor | A   | `spacing` `before_call_paren`                                                                                        | S   |
| `PYGOOGLE-W5`  | `whitespace/binary_operators`   | 3.6 Whitespace                              | minor | A   | `spacing` `around_operator`                                                                                          | S   |
| `PYGOOGLE-W6`  | `whitespace/keyword_equals`     | 3.6 Whitespace                              | minor | A   | `spacing` `keyword_equals`, `annotated_equals`                                                                       | S   |
| `PYGOOGLE-W7`  | `whitespace/no_alignment`       | 3.6 Whitespace                              | minor | A   | `spacing` `multiple_around_operator`, no alignment                                                                   | S   |
| `PYGOOGLE-W8`  | `whitespace/trailing`           | 3.6 Whitespace                              | minor | A   | `text_regex` `[ \t]+$`                                                                                               | S   |

strings, comments, docstrings

| Code           | ID                                | Ref                                                     | Sev   | Det | Primitive, aspect                                                   | Fix |
|----------------|-----------------------------------|---------------------------------------------------------|-------|-----|---------------------------------------------------------------------|-----|
| `PYGOOGLE-Q1`  | `strings/no_plus_formatting`      | 3.10 Strings                                            | minor | H   | `constructs` `string_plus_format`                                   | -   |
| `PYGOOGLE-Q2`  | `strings/join_in_loops`           | 3.10 Strings                                            | info  | H   | `constructs` `string_concat_loop`                                   | -   |
| `PYGOOGLE-Q3`  | `strings/consistent_quotes`       | 3.10 Strings                                            | info  | H   | `quotes` `consistent`                                               | -   |
| `PYGOOGLE-Q4`  | `strings/multiline_triple_double` | 3.10 Strings                                            | minor | A   | `quotes` `triple_double`                                            | S   |
| `PYGOOGLE-Q5`  | `strings/logging_format`          | 3.10.1 Logging                                          | minor | A   | `constructs` `logging_format`                                       | -   |
| `PYGOOGLE-Q6`  | `strings/error_messages`          | 3.10.2 Error Messages                                   | info  | M   | manual, target `function`                                           | -   |
| `PYGOOGLE-C1`  | `comments/inline_spacing`         | 3.8.5 Block and Inline Comments                         | minor | A   | `comments` `inline_gap`, `inline_start`                             | S   |
| `PYGOOGLE-C2`  | `comments/todo_format`            | 3.12 TODO Comments                                      | minor | A   | `comments` `todo_format`, `TODO\([^)]+\): `                         | -   |
| `PYGOOGLE-C3`  | `comments/explain_why`            | 3.8.5 Block and Inline Comments                         | info  | M   | manual, target `file`                                               | -   |
| `PYGOOGLE-C4`  | `comments/grammar`                | 3.8.6 Punctuation, Spelling, and Grammar                | info  | M   | manual, target `file`                                               | -   |
| `PYGOOGLE-D1`  | `docstrings/triple_double`        | 3.8.1 Docstrings                                        | minor | A   | `docstrings` `triple_double`                                        | S   |
| `PYGOOGLE-D2`  | `docstrings/summary_line`         | 3.8.1 Docstrings                                        | minor | A   | `docstrings` `summary_line`, max 80, ends `.?!`                     | -   |
| `PYGOOGLE-D3`  | `docstrings/summary_blank`        | 3.8.1 Docstrings                                        | minor | A   | `docstrings` `summary_blank`                                        | -   |
| `PYGOOGLE-D4`  | `docstrings/module`               | 3.8.2 Modules; 3.8.2.1 Test modules                     | minor | A   | `docstrings` `present`, scope `module`, test files exempt           | -   |
| `PYGOOGLE-D5`  | `docstrings/license`              | 3.8.2 Modules                                           | info  | M   | manual, target `file`                                               | -   |
| `PYGOOGLE-D6`  | `docstrings/functions`            | 3.8.3 Functions and Methods; 3.8.3.1 Overridden Methods | minor | H   | `docstrings` `present`, public or `min_lines` 6, `@override` exempt | -   |
| `PYGOOGLE-D7`  | `docstrings/args_section`         | 3.8.3 Functions and Methods                             | minor | A   | `docstrings` `args_section`                                         | -   |
| `PYGOOGLE-D8`  | `docstrings/returns_section`      | 3.8.3 Functions and Methods                             | minor | H   | `docstrings` `returns_section`                                      | -   |
| `PYGOOGLE-D9`  | `docstrings/yields_section`       | 3.8.3 Functions and Methods; 2.9 Generators             | minor | A   | `docstrings` `yields_section`                                       | -   |
| `PYGOOGLE-D10` | `docstrings/raises_section`       | 3.8.3 Functions and Methods                             | info  | H   | `docstrings` `raises_section`                                       | -   |
| `PYGOOGLE-D11` | `docstrings/section_format`       | 3.8.3 Functions and Methods                             | minor | A   | `docstrings` `section_format`, indent 2 or 4                        | -   |
| `PYGOOGLE-D12` | `docstrings/mood_consistency`     | 3.8.3 Functions and Methods                             | info  | H   | `docstrings` `mood_consistency`                                     | -   |
| `PYGOOGLE-D13` | `docstrings/classes`              | 3.8.4 Classes                                           | minor | A   | `docstrings` `present`, scope `class`                               | -   |
| `PYGOOGLE-D14` | `docstrings/attributes_section`   | 3.8.4 Classes                                           | info  | H   | `docstrings` `attributes_section`                                   | -   |

naming, main, type annotations

| Code           | ID                                | Ref                                                    | Sev   | Det | Primitive, aspect                                                             | Fix |
|----------------|-----------------------------------|--------------------------------------------------------|-------|-----|-------------------------------------------------------------------------------|-----|
| `PYGOOGLE-N1`  | `naming/file_names`               | 3.16.3 File Naming; 3.16.4 Guidelines                  | minor | A   | `path_pattern` (`lower_with_under.py`, no dash)                               | -   |
| `PYGOOGLE-N2`  | `naming/class_names`              | 3.16.4 Guidelines derived from Guido's Recommendations | minor | A   | `naming` `class`, `exception`, `cap_words`                                    | -   |
| `PYGOOGLE-N3`  | `naming/function_names`           | 3.16.4 Guidelines                                      | minor | A   | `naming` `function`, `method`, `snake_case`                                   | -   |
| `PYGOOGLE-N4`  | `naming/variable_names`           | 3.16.4 Guidelines                                      | minor | A   | `naming` `argument`, `function_variable`, `global_variable`, `class_variable` | -   |
| `PYGOOGLE-N5`  | `naming/constants`                | 3.16.4 Guidelines                                      | info  | H   | `naming` `constant`, `upper_snake`                                            | -   |
| `PYGOOGLE-N6`  | `naming/single_character`         | 3.16.1 Names to Avoid                                  | minor | A   | `naming` `single_char`, allowed `i j k e f _` and private TypeVars            | -   |
| `PYGOOGLE-N7`  | `naming/no_dunder`                | 3.16.1 Names to Avoid                                  | minor | A   | `naming` `dunder`                                                             | -   |
| `PYGOOGLE-N8`  | `naming/prefer_single_underscore` | 3.16.2 Naming Conventions                              | info  | H   | `naming` `mangled`                                                            | -   |
| `PYGOOGLE-N9`  | `naming/type_in_name`             | 3.16.1 Names to Avoid                                  | info  | H   | `naming` `type_in_name` (`_dict`, `_list`, `_str`)                            | -   |
| `PYGOOGLE-N10` | `naming/descriptive`              | 3.16 Naming                                            | info  | M   | manual, target `file`                                                         | -   |
| `PYGOOGLE-M1`  | `main/main_guard`                 | 3.17 Main                                              | minor | H   | `constructs` `main_guard`                                                     | -   |
| `PYGOOGLE-M2`  | `main/shebang`                    | 3.7 Shebang Line                                       | info  | H   | `constructs` `shebang_without_main`; `text_regex` form                        | -   |
| `PYGOOGLE-M3`  | `main/close_resources`            | 3.11 Files, Sockets, and similar Stateful Resources    | minor | H   | `constructs` `open_without_with`                                              | -   |
| `PYGOOGLE-T1`  | `types/annotate_public`           | 2.21 Type Annotated Code; 3.19.1 General Rules         | info  | H   | `constructs` `missing_annotations`                                            | -   |
| `PYGOOGLE-T2`  | `types/explicit_optional`         | 3.19.5 NoneType                                        | minor | A   | `constructs` `implicit_optional`                                              | -   |
| `PYGOOGLE-T3`  | `types/annotated_default`         | 3.19.4 Default Values                                  | minor | A   | `spacing` `annotated_equals`                                                  | S   |

Totals: 91 rules (54 automatic, 27 heuristic, 10 manual). Google 2.1, 2.16, 2.20 and 3.19.2 to 3.19.15 are out of
scope (section 1); their categories have no rule, which `rule --list-rulesets` shows by the absence of codes.

### 7.5 Ruleset `pep257`

`ruleset.ini`: `name = pep257`, `title = PEP 257 Docstring Conventions`, `code_prefix = PYPEP257-`, `default = false`;
`[standard] url = https://peps.python.org/pep-0257/`. Every rule uses `python:docstrings` with `style = pep257`.

| Code            | Alias | ID                          | Ref                            | Sev   | Det | Aspect, scope                              | Fix |
|-----------------|-------|-----------------------------|--------------------------------|-------|-----|--------------------------------------------|-----|
| `PYPEP257-D100` | D100  | `presence/public_module`    | What is a Docstring?           | minor | A   | `present`, `module`                        | -   |
| `PYPEP257-D101` | D101  | `presence/public_class`     | What is a Docstring?           | minor | A   | `present`, `class`                         | -   |
| `PYPEP257-D102` | D102  | `presence/public_method`    | What is a Docstring?           | minor | A   | `present`, `method`                        | -   |
| `PYPEP257-D103` | D103  | `presence/public_function`  | What is a Docstring?           | minor | A   | `present`, `function`                      | -   |
| `PYPEP257-D104` | D104  | `presence/package`          | What is a Docstring?           | minor | A   | `present`, `package`                       | -   |
| `PYPEP257-D107` | D107  | `presence/init`             | What is a Docstring?           | minor | A   | `present`, `init`                          | -   |
| `PYPEP257-D300` | D300  | `quotes/triple_double`      | What is a Docstring?           | minor | A   | `triple_double`                            | S   |
| `PYPEP257-D301` | D301  | `quotes/raw_backslashes`    | What is a Docstring?           | minor | A   | `raw_backslash`                            | -   |
| `PYPEP257-D200` | D200  | `layout/one_line_fits`      | One-line Docstrings            | minor | A   | `one_line`                                 | -   |
| `PYPEP257-D201` | D201  | `layout/no_blank_before`    | One-line Docstrings            | minor | A   | `blank_before`                             | S   |
| `PYPEP257-D202` | D202  | `layout/no_blank_after`     | One-line Docstrings            | minor | A   | `blank_after`                              | S   |
| `PYPEP257-D204` | D204  | `layout/blank_after_class`  | Multi-line Docstrings          | minor | A   | `blank_after`, `class`                     | S   |
| `PYPEP257-D205` | D205  | `layout/summary_blank`      | Multi-line Docstrings          | minor | A   | `summary_blank`                            | -   |
| `PYPEP257-D209` | D209  | `layout/closing_quotes`     | Multi-line Docstrings          | minor | A   | `closing_quotes`                           | -   |
| `PYPEP257-D207` | D207  | `layout/under_indented`     | Handling Docstring Indentation | minor | A   | `indentation`                              | -   |
| `PYPEP257-D208` | D208  | `layout/over_indented`      | Handling Docstring Indentation | minor | A   | `indentation`                              | -   |
| `PYPEP257-D400` | D400  | `content/summary_period`    | One-line Docstrings            | minor | A   | `summary_period`                           | -   |
| `PYPEP257-D401` | D401  | `content/imperative_mood`   | One-line Docstrings            | info  | H   | `summary_mood`                             | -   |
| `PYPEP257-D402` | D402  | `content/not_signature`     | One-line Docstrings            | minor | A   | `not_signature`                            | -   |
| `PYPEP257-P1`   | -     | `content/function_contents` | Multi-line Docstrings          | info  | M   | manual, target `function`                  | -   |
| `PYPEP257-P2`   | -     | `content/class_contents`    | Multi-line Docstrings          | info  | M   | manual, target `class`                     | -   |
| `PYPEP257-P3`   | -     | `content/module_contents`   | Multi-line Docstrings          | info  | M   | manual, target `file`                      | -   |
| `PYPEP257-P4`   | -     | `content/script_usage`      | Multi-line Docstrings          | info  | M   | manual, target `file` (`__main__` scripts) | -   |

Totals: 23 rules. The pydocstyle checks that PEP 257 does not state (D105 magic methods, D106 nested classes, D206,
D210, D211, D212, D213, D403 and later, every section check) are not shipped.

### 7.6 Tool checks not shipped

| Tool codes                           | Reason                                                                                                                            |
|--------------------------------------|-----------------------------------------------------------------------------------------------------------------------------------|
| E112, E113, E901, E902               | Syntax and I/O errors: `jccs/syntax-error` and the JCCS file errors report them                                                   |
| E121, E126, E129                     | PEP 8 says the 4-space rule is optional for continuation lines and accepts no extra indentation after `if (`                      |
| E123, E133                           | PEP 8 accepts both closing bracket placements                                                                                     |
| E204, E231, E241, E242, E271 to E275 | Not stated by PEP 8 as written (spacing after commas, after decorators, around keywords); the operator keywords are `PYPEP8-P303` |
| E226, E227, E228                     | PEP 8 shows `x*2 - 1` and `hypot2 = x*x + y*y` as correct                                                                         |
| E304, E306                           | PEP 8 states no blank line rule after decorators or before nested functions                                                       |
| E703, E704, E713, E742, E743         | Not stated (trailing semicolon, one-line `def` which PEP 8 shows as correct, `not x in y`, `l O I` for classes and functions)     |
| W292, W391, W503, W605               | Not stated (final newline, end blank lines, break before operator is the PEP 8 suggestion, escape sequences)                      |
| N809, N811 to N814, N817             | Import aliasing case: not stated                                                                                                  |

## 8. Presets and settings

### 8.1 Presets

| Preset           | Content                                                                               | Notes                                                                           |
|------------------|---------------------------------------------------------------------------------------|---------------------------------------------------------------------------------|
| `python:pep8`    | `[rulesets] python = pep8`; `[jccs] fail_on = minor`, `max_errors = 0`                | Default preset of `pep8` (SET-10)                                               |
| `python:google`  | `[rulesets] python = google`; same outcome keys                                       | Default preset of `google`                                                      |
| `python:pep257`  | `[rulesets] python = pep257`; same outcome keys                                       | Default preset of `pep257`: docstrings only                                     |
| `python:relaxed` | `extends = python:pep8`; `[rule:PYPEP8-E501] max_line_length = 99`; `fail_on = major` | PEP 8 Maximum Line Length allows 99 for a team that agrees; comments stay at 72 |

- No preset combines two guides (PYTHON-08): the README of the addon shows the two-line configuration that adds
  `python:pep257/*` to `pep8`.
- No `python:strict` preset: the guide presets already fail on `minor` with `max_errors = 0` (PYTHON-12).
- Presets set `[jccs] languages = python` (decision of 2026-12-11, PYTHON-12): a mixed C and Python project starts from
  a C preset and enables `python` itself.

### 8.2 `[addon:python]`

| Key                 | Type | Default                              | Read by                                  | Effect                                                                                                    |
|---------------------|------|--------------------------------------|------------------------------------------|-----------------------------------------------------------------------------------------------------------|
| `target_version`    | str  | `auto`                               | frontend                                 | Oldest Python version the code supports, for `ast.parse(feature_version=)`; `auto` or `3.N` (section 8.3) |
| `known_first_party` | list | empty                                | `python:imports`                         | Top-level modules added to the module index (section 4.5)                                                 |
| `known_third_party` | list | empty                                | `python:imports`                         | Top-level modules forced into the third-party group                                                       |
| `test_files`        | list | `test_*.py`, `*_test.py`, `tests/**` | `python:docstrings`, `python:constructs` | Google 3.8.2.1 exemptions, assert in tests (`PYGOOGLE-E2`)                                                |

- Line lengths, indent sizes and thresholds are rule arguments (`[argument:max_line_length]`), tuned with
  `[rule:PYPEP8-E501] max_line_length = 99` like every JCCS rule (PYTHON-11): each guide has its own default (79, 80), and
  `[addon:python]` holds only what the frontend and several sets share.
- A target version newer than the interpreter is refused (`python:E0001`): the standard parser cannot read syntax
  newer than itself.

### 8.3 Target version

`target_version` resolves once per run, in the frontend `hints` (PYTHON-20):

| Value                                         | Resolved to                                                                                                                                         |
|-----------------------------------------------|-----------------------------------------------------------------------------------------------------------------------------------------------------|
| `3.N`                                         | `(3, N)`, with 7 <= N <= the running minor                                                                                                          |
| `auto`                                        | The lowest lower bound of `[project] requires-python` of `pyproject.toml` at the project root (`>=3.10`, `~=3.11`, `==3.12.*`), read with `tomllib` |
| `auto` without a file, a key or a lower bound | The running interpreter (`sys.version_info[:2]`)                                                                                                    |

- An unreadable `pyproject.toml` or an invalid specifier is a configuration error (`python:E0001`, path and line
  when known), never a silent fallback.
- A lower bound newer than the interpreter is `python:E0001`: install JCCS on a newer Python, or set
  `target_version`.
- Reading `pyproject.toml` is the only read outside the Python sources; its digest is part of the hints, so the
  cache follows it (plan 20 §4.2 and §7).

## 9. Errors and self-test

| Code           | Class                | Base          | When                                                                                                                                      | Advice                                                          |
|----------------|----------------------|---------------|-------------------------------------------------------------------------------------------------------------------------------------------|-----------------------------------------------------------------|
| `python:E0001` | `TargetVersionError` | `ConfigError` | `target_version` or the `requires-python` lower bound is not a version within 3.7 and the running one, or `pyproject.toml` cannot be read | Set target_version to 3.7 to <running>, or fix requires-python. |
| `python:E0002` | `ModuleNameError`    | `ConfigError` | An item of `known_first_party` or `known_third_party` is not a dotted module name                                                         | Write top-level module names (`mypkg`).                         |

Self-test cases (`jccs addons --test python`, PYTHON-16):

| Case              | Checks                                                                                                                      |
|-------------------|-----------------------------------------------------------------------------------------------------------------------------|
| `tokens-lossless` | f-string with `{{`, t-string (3.14+), CRLF, form feed, tabs, non-ASCII: joined tokens give the text                         |
| `positions-utf8`  | `ast` byte columns map to the right tokens on a non-ASCII line                                                              |
| `broken-file`     | Unterminated string and unclosed bracket: no raise, error nodes, healthy chunks parsed                                      |
| `verifier`        | A whitespace edit is accepted; a docstring or name edit is refused                                                          |
| `target-version`  | `python:E0001` for `2.7` and for a version newer than the interpreter; `requires-python` forms resolve to their lower bound |
| `stdlib-names`    | `sys.stdlib_module_names` is present and classifies `os` and `json`                                                         |

## 10. Tests, performance and documentation

### 10.1 Suites

The layout of the sample addon (ADD-12), run by `make tests-addons` (the Makefile finds `addons/jccs-*/`):

| Group      | Files                                 | Content                                                                                                                                            |
|------------|---------------------------------------|----------------------------------------------------------------------------------------------------------------------------------------------------|
| `CONTRACT` | `JT_CONTRACT.py`                      | `addon_contract_suite(ADDON, samples)`: manifest, every rule example, primitives, fixers, frontend contract                                        |
| `UNITS`    | `UNITS/JT_UNITS_PYTHON_Tokens.py`     | Kinds, flags, losslessness, positions, every `tokenize` quirk of section 4.2                                                                       |
| `UNITS`    | `UNITS/JT_UNITS_PYTHON_Tree.py`       | Node mapping, UTF-8 columns, docstring nodes, contexts                                                                                             |
| `UNITS`    | `UNITS/JT_UNITS_PYTHON_Recovery.py`   | `TokenError` fallback, chunked parse, error nodes, `unit.errors`                                                                                   |
| `UNITS`    | `UNITS/JT_UNITS_PYTHON_Verifier.py`   | Accepted and refused edits, comments modulo whitespace, broken files refused                                                                       |
| `UNITS`    | `UNITS/JT_UNITS_PYTHON_Primitives.py` | Each aspect: normal case, defaults, edge cases (f-strings, stubs, decorators, nested defs)                                                         |
| `UNITS`    | `UNITS/JT_UNITS_PYTHON_Fixers.py`     | Each fixer: edits, idempotence, verifier refusal inside strings                                                                                    |
| `UNITS`    | `UNITS/JT_UNITS_PYTHON_Rulesets.py`   | Every rule cites a section of its own guide; prefixes, aliases unique, no rule outside its guide's sections                                        |
| `UNITS`    | `UNITS/JT_UNITS_PYTHON_Settings.py`   | `[addon:python]` keys, `auto` with and without `pyproject.toml`, specifier forms, `python:E0001`, `python:E0002`                                   |
| `RUNS`     | `RUNS/JT_RUNS_PYTHON_Guides.py`       | `run_check` of each set on a clean and a faulty project: no finding, then the exact codes, lines and exit codes; a set reports only its own prefix |
| `RUNS`     | `RUNS/JT_RUNS_PYTHON_Guides.py`       | `pep8` plus `[rules] enable = python:pep257/*`; aliases (`[rules] disable = D100, E302`)                                                           |
| `RUNS`     | `RUNS/JT_RUNS_PYTHON_Presets.py`      | Each preset rendered as a project configuration: its set only, Python only; `relaxed` gives 99 columns and fails on major only                     |
| `RUNS`     | `RUNS/JT_RUNS_PYTHON_Mixed.py`        | C and Python in one project: one report, each file to its language, rules per language; `languages = python` drops C                               |
| `RUNS`     | `RUNS/JT_RUNS_PYTHON_Fix.py`          | `run_fix` per set: converged, same programs, idempotent; safe fixers only, unsafe and fixer-less findings left                                     |
| `RUNS`     | `RUNS/JT_RUNS_PYTHON_Fuzz.py`         | Seeded broken copies of the corpus (truncated at each token, deleted and doubled characters): no raise, lossless, no `jccs/analysis-error`         |
| `RUNS`     | `RUNS/JT_RUNS_PYTHON_Parity.py`       | Section 10.3; skipped when none of the tools is installed                                                                                          |
| `RUNS`     | `RUNS/JT_RUNS_PYTHON_Performance.py`  | Frontend on the corpus repeated: at least 5 000 lines/s (a tenth of section 10.4)                                                                  |

- Every stable rule has at least one good and one bad example in its rule file (rule-file-format); manual rules have
  an example whose expectation is the review item.
- Test functions are `JT_<what_is_checked>`, typed, with numpy-style docstrings (project conventions).

### 10.2 Corpus

`tests/corpus/` holds Python files written for these tests (no third-party code is copied): one file per guide
section with the cases of the guide, plus broken files. The fuzz test derives its inputs from it with a fixed seed.

### 10.3 Parity

`JT_RUNS_PYTHON_Parity` runs pycodestyle, pep8-naming and pydocstyle (the `dev` extra) on the corpus and compares,
for every aliased rule, the lines reported. It is skipped with a message when the tools are absent; documented
differences are listed in the test, so a difference fails it (PYTHON-09).

### 10.4 Performance

| Target                                                     | Requirement                             |
|------------------------------------------------------------|-----------------------------------------|
| Frontend analysis (tokens, tree, mapping) on the corpus    | SHOULD reach 50 000 lines/s on one core |
| `jccs check` with `python:pep8`, 100 000 lines, cold cache | SHOULD finish within 5 s                |
| Same, warm cache, nothing changed                          | SHOULD finish within 0.5 s              |
| Manifest import (`ADD-07`)                                 | MUST stay under 50 ms                   |

`scripts/bench.py` of the addon measures them; the suite asserts the manifest bound and a frontend bound at a tenth of
the target (`JT_RUNS_PYTHON_Performance`), loose enough to avoid timing flakiness.

### 10.5 Documentation

| Page                                      | Content                                                                                                 |
|-------------------------------------------|---------------------------------------------------------------------------------------------------------|
| `addons/jccs-python/README.md`            | Install command per method, `[addons] enable = python`, sets, presets, settings, combining sets, LIMITs |
| `addons/jccs-python/CHANGELOG.md`         | Keep a Changelog, `## [1.0.0] - <date>`                                                                 |
| `addons/jccs-python/docs/rules/`          | `jccs_api.docs.generate_rule_pages(ADDON, ...)`, one page per set and category; target of `docs_url`    |
| `docs/addons/README.md`, root `README.md` | Official addons list gains `jccs-python`                                                                |
| `devs/plans/README.md`                    | Line for this plan                                                                                      |

## 11. Delivery

| Step | Content                                                                                                                                                                 | Gate                                          |
|------|-------------------------------------------------------------------------------------------------------------------------------------------------------------------------|-----------------------------------------------|
| 1    | Package, manifest, settings, errors; frontend tokens, tree, recovery, verifier; `CONTRACT` and `UNITS` of the frontend                                                  | `check_frontend` green on the corpus and fuzz |
| 2    | TOKENS primitives (`indentation`, `continuation`, `line_length`, `spacing`, `comments`, `quotes`, `trailing_commas`) and their fixers; `pep8` rules of those categories | parity of aliased rules                       |
| 3    | SYNTAX primitives (`blank_lines`, `statements`, `imports`, `comparisons`, `constructs`, `naming`, `docstrings`, `metrics`); the rest of `pep8`; preset `python:pep8`    | `make tests-addons`                           |
| 4    | `google` set and preset                                                                                                                                                 | `JT_RUNS_PYTHON_Guides`                       |
| 5    | `pep257` set and preset; `relaxed`                                                                                                                                      | `JT_RUNS_PYTHON_Guides`                       |
| 6    | Self-test, rule pages, README, CHANGELOG, performance check; release `jccs-python` 1.0.0 (`jarbin-c-coding-style>=3.0,<4`)                                              | `make tests`, `jccs addons --test python`     |
| 7    | Native forms of section 4.7 (`noqa`, `pylint`), `jccs_api.require(2)`; presets with `[suppressions]`; release 1.3.0 (`>=3.5,<4`)                                        | `JT_RUNS_PYTHON_Suppression`                  |

## 12. Decisions

| ID          | Topic                | Decision                                                                                                                                                                                                                                                                           | Status      |
|-------------|----------------------|------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------|-------------|
| `PYTHON-01` | Distribution         | `addons/jccs-python/`, package `jccs_python`, entry point `python`, `jarbin-c-coding-style>=3.0,<4`; standard library and `jccs_api` only at run time                                                                                                                              | implemented |
| `PYTHON-02` | File kinds           | `python:source` (`*.py`, `*.pyw`, shebangs `python`, `python3`), `python:stub` (`*.pyi`); runtime rules apply to sources only                                                                                                                                                      | implemented |
| `PYTHON-03` | Notebooks            | `*.ipynb` out of scope for the 1.x series                                                                                                                                                                                                                                          | implemented |
| `PYTHON-04` | Parser               | Standard `tokenize` and `ast` of the running interpreter; no third-party parser                                                                                                                                                                                                    | implemented |
| `PYTHON-05` | Losslessness         | Token text sliced from the source; gaps become `whitespace` and `continuation`; `ast` byte columns converted                                                                                                                                                                       | implemented |
| `PYTHON-06` | Error tolerance      | Fallback lexer after `TokenError`; top-level chunked parse after `SyntaxError`; failed chunks are `error` nodes                                                                                                                                                                    | implemented |
| `PYTHON-07` | Verifier             | Same `ast.dump` without attributes, same comments modulo whitespace, no syntax error                                                                                                                                                                                               | implemented |
| `PYTHON-08` | Rulesets             | `pep8` (default), `google`, `pep257`, all in 1.0.0; each holds only rules its guide states, with `[standard] ref`; no preset mixes guides                                                                                                                                          | implemented |
| `PYTHON-09` | Codes                | `PYPEP8-`, `PYGOOGLE-`, `PYPEP257-`; a tool code is an alias only when the rule checks exactly the same thing; no pylint names                                                                                                                                                     | implemented |
| `PYTHON-10` | Primitives           | Shared, parameterised by `aspect` and arguments; vanilla `manual_review`, `node_metric`, `text_regex`, `path_pattern` reused                                                                                                                                                       | implemented |
| `PYTHON-11` | Settings             | Limits are rule arguments; `[addon:python]` holds `target_version`, `known_first_party`, `known_third_party`, `test_files`                                                                                                                                                         | implemented |
| `PYTHON-12` | Presets              | `python:pep8`, `python:google`, `python:pep257`, `python:relaxed`; no `python:strict`; `[jccs] languages = python` (changed 2026-12-11)                                                                                                                                            | implemented |
| `PYTHON-13` | Manual items         | Vanilla `manual_review`, which accepts every language in JCCS 3.0.0; no addon workaround                                                                                                                                                                                           | implemented |
| `PYTHON-14` | Suppression          | JCCS core (plan 25, 3.5.0); 1.0.0 (`>=3.0`) has no native form; 1.3.0 (`>=3.5,<4`) declares `# noqa`, `# pylint: disable=`, enabled per project                                                                                                                                    | accepted    |
| `PYTHON-15` | Not shipped          | Tool checks a guide does not state are not shipped (section 7.6); syntax errors stay `jccs/syntax-error`                                                                                                                                                                           | implemented |
| `PYTHON-16` | Self-test            | Six cases shipped with the distribution (section 9)                                                                                                                                                                                                                                | implemented |
| `PYTHON-17` | Interpreter          | Frontend `version` carries the interpreter minor; results depend on it                                                                                                                                                                                                             | implemented |
| `PYTHON-18` | Cross-file           | No facts, no link, no `PROJECT` layer in 1.0.0; first-party detection from paths in `hints`                                                                                                                                                                                        | implemented |
| `PYTHON-19` | Fix safety           | Safe only for layout fixers and tree-preserving quote, comma and semicolon fixes; every application verified; others unsafe                                                                                                                                                        | implemented |
| `PYTHON-20` | Target version       | `auto`: lowest lower bound of `requires-python` in `pyproject.toml`, else the running interpreter; newer than the interpreter refused                                                                                                                                              | implemented |
| `PYTHON-21` | Doc line length      | `PYPEP8-W505` active by default at 72 columns, as PEP 8 states                                                                                                                                                                                                                     | implemented |
| `PYTHON-22` | Line length defaults | 79 for `pep8`, 80 for `google`; 99 only in `python:relaxed`                                                                                                                                                                                                                        | implemented |
| `PYTHON-23` | E203                 | Slice colons are not checked: `PYPEP8-E203` became `PYPEP8-P306` without alias (pycodestyle flags slice colons, PEP 8 allows them)                                                                                                                                                 | implemented |
| `PYTHON-24` | E303                 | `PYPEP8-E303` (too many blank lines) is `detection = automatic`                                                                                                                                                                                                                    | implemented |
| `PYTHON-25` | E266                 | `PYPEP8-E266` (block comment start) has no fixer                                                                                                                                                                                                                                   | implemented |
| `PYTHON-26` | Blank lines layer    | The `blank_lines` aspects read the TOKENS layer, not the SYNTAX layer                                                                                                                                                                                                              | implemented |
| `PYTHON-27` | Added parameters     | `side`, `nested_max`, `shebang` exemption, `from_imports`, `no_mixed_case`, `method_kind`, `first_name`, `dunder_scope`, `include_def`, `allow_simple_if`, docstrings `nested_*` scopes, `skip_test_files`, `direction`                                                            | implemented |
| `PYTHON-28` | Google readings      | `PYGOOGLE-C2` accepts the current Google TODO form; `PYGOOGLE-L12`, `PYGOOGLE-N2`, `PYGOOGLE-N6` follow the readings recorded in their rule files                                                                                                                                  | implemented |
| `PYTHON-29` | PEP 257 aliases      | `PYPEP257-D401` (imperative mood) has no alias: the heuristic differs from pydocstyle; `D201`, `D202`, `D204` are fixed by `fix_docstring_blank_lines`                                                                                                                             | implemented |
| `PYTHON-30` | Docs URL             | `docs_url` is `docs/rules/{set}/README.md#{code}` (changed 2026-12-11): the generator adds an `id` anchor named after the code to each row of a set page; `{category}` names the rule folder (`blank_lines`), not the page (`blank-lines.md`), and heading anchors carry the title | implemented |
| `PYTHON-31` | Code names           | Rule codes are `<LANGUAGE><RULESET>-<rule>` (changed 2026-12-11): the short prefixes of the three sets became `PYPEP8-`, `PYGOOGLE-`, `PYPEP257-`; tool aliases unchanged; plan IDs became `PYTHON-`                                                                                                | implemented |

## 13. Invariants and limits

INVARIANT: a ruleset holds only rules stated by its official guide; every rule cites its section in `[standard] ref`
           (rule loading test in `JT_UNITS_PYTHON_Rulesets`, ref present and set-local).
INVARIANT: joining the token texts of a unit gives `source.text` back, on every corpus and fuzz input
           (`check_frontend`, `JT_RUNS_PYTHON_Fuzz`).
INVARIANT: `analyse` never raises; broken input gives error nodes and `unit.errors` (`JT_UNITS_PYTHON_Recovery`).
INVARIANT: a safe fix is written only when `ast.dump` without attributes and the comments are unchanged
           (`JT_UNITS_PYTHON_Verifier`).
INVARIANT: an aliased rule reports exactly the lines its tool reports on the corpus (`JT_RUNS_PYTHON_Parity`).
INVARIANT: the addon imports nothing from `sources` (`check_manifest`).
LIMIT:     results depend on the interpreter running JCCS: syntax newer than it is a syntax error, and the tokenizer
           of 3.12 differs from 3.14 (t-strings).
LIMIT:     after a syntax error, recovery is per top-level statement: a broken method hides the rest of its class.
LIMIT:     trailing whitespace inside a multi-line string is reported but never removed (it is a value).
LIMIT:     `modules_only`, constants, imperative mood and string concatenation are heuristics without imports or
           type information.
LIMIT:     shebangs with a version (`python3.12`) are not claimed; `[files]` assigns such scripts.
LIMIT:     notebooks are not checked in the 1.x series (PYTHON-03).
LIMIT:     `pyproject.toml` at the project root is the only file read outside the Python sources (section 8.3).
LIMIT:     the frontend analyses 26 000 to 36 000 lines/s on one core (`scripts/bench.py`), below the 50 000 lines/s
           target of section 10.4.
LIMIT:     `docs_url` reaches the row of the rule in the page of its set, not its section: no placeholder gives the page
           name or the heading anchor (PYTHON-30).
LIMIT:     `primitives/code.py` keeps a module-level `lru_cache` of parsed code per text; it lives as long as the
           process (bounded by `CACHE_SIZE`).
TODO:      native suppression forms in `jccs-python` 1.3.0, with JCCS 3.5.0 (section 4.7, plan 25).

## 14. Open questions

None. Plan 25 maps tool names to rule codes; the native forms ship in 1.3.0 (section 4.7).

Decided on 2026-12-11: JCCS 3.0.0 core gaps closed before the addons (PYTHON-01, PYTHON-13), `pep257` in 1.0.0 (PYTHON-08),
exact-match aliases only (PYTHON-09), suppression in plan 25 (JCCS 3.5.0) with the tool forms `# noqa` and
`# pylint: disable` declared in 1.3.0 and switched on or off by each project's `.JCCS/.jccs.ini` (PYTHON-14), W505
active (PYTHON-21), line length defaults (PYTHON-22), no notebooks in 1.x (PYTHON-03), `target_version` from `requires-python`
(PYTHON-20), Google test-file patterns (section 8.2), no `python:strict` preset (PYTHON-12).
