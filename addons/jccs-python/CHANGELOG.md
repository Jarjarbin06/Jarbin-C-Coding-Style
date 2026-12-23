# Changelog

All notable changes to `jccs-python` are documented in this file. The format follows
[Keep a Changelog](https://keepachangelog.com/en/1.1.0/), and the addon uses [semantic versioning](https://semver.org/),
independently of JCCS.

## [Unreleased]

## [1.5.1] - 2026-12-23

### Changed

- `python:rename_local` and `python:rename_symbol` no longer rename a public name of a package (a module-level class,
  function, constant or global without a leading underscore, or listed in `__all__`, in a module with an
  `__init__.py` beside it), nor a parameter callers may pass by keyword to a public function or to a public method
  of a public class of such a module: the finding stays. Set `rename_public = true` in `[jccs]` (JCCS 3.9.1) to
  rename them, across the project as before.

### Fixed

- A rename is refused when another name of a file it edits differs from the new name only by case and underscores:
  `fooBar` and `FooBar` no longer both become `foo_bar`.
- `PYPEP8-E301`, `PYPEP8-E302`, `PYGOOGLE-L9` and `PYGOOGLE-L10` accept consecutive `@overload` stubs with a `...`
  body without blank lines between them.
- `PYPEP8-P1002` no longer reports two slices compared with each other (`if item[:1] == item[-1:] == '"':`).
- `PYPEP8-P701` skips `jccs:` directive comments, like the pragmas of the other tools.

## [1.5.0] - 2026-12-22

### Changed

- Needs JCCS 3.9.0 or later (addon API 1.3): PYPEP8-E501 is a schema 6 rule file.

### Added

- PYPEP8-E501 takes `max_line_length` from `.editorconfig`, from 79 to 99 characters as PEP 8 allows a team; a value
  in `[rule:PYPEP8-E501]` still wins.

## [1.4.0] - 2026-12-21

### Added

- `python:rename_local` renames a parameter of a public module-level function (`PYPEP8-N803`, `PYGOOGLE-N4`
  `argument`) together with the keyword arguments of its calls in every file of the project, resolved through the
  imports (`from m import f`, aliases, `import m`, re-exports). It is refused when a call may pass the keyword where
  JCCS cannot see it: `**` unpacking, the function used as a value, a string holding the parameter or the function
  name, a decorated function (with JCCS 3.7.0).

### Fixed

- `PYPEP8-E127` on a comment line also moves the next lines aligned on that comment, so the fix no longer leaves
  them over-indented.
- `PYGOOGLE-D11` re-indents every misindented section of a docstring in one fix, instead of one section per pass.
- A project rename (`python:rename_symbol`) no longer loops when a module of a package imports a module of the same
  package with `import pkg.m`.

## [1.3.1] - 2026-12-17

### Changed

- Internal: every constant that several modules of the addon use is defined once, in `jccs_python/constants.py`
  (proof names, hint keys, docstring scopes and patterns, layout kinds); six constants that two modules defined
  with the same value are merged. No change of behaviour, rules or settings.

## [1.3.0] - 2026-12-15

### Changed

- Requires JCCS 3.5.0 or later (`jccs_api` 1.2): the manifest declares `api = (1, 2)` and calls
  `jccs_api.require(2)`, so an older JCCS refuses the addon with a clear error instead of failing on an import.
- The presets use the preset schema 3 and set `[suppressions] policy = allow`, `native = all` and `unused = info`
  (`python:relaxed` inherits them from `python:pep8`).

### Added

- Native inline suppression forms honoured in Python files (plan 25), chosen per project with
  `[suppressions] native`:
  - `noqa`: `# noqa: E501,W291` for its line, and `# ruff: noqa: E501` on its own line in the module header for the
    file; codes are separated by commas or spaces (`# noqa: E501 W291`, as ruff reads it); names resolve through
    the rule codes and their aliases.
  - `pylint`: `# pylint: disable=<names>` after code for its line, `# pylint: disable-next=<names>` for the next
    physical line, and an own-line `# pylint: disable=<names>` in the module header for the file; 51 pylint names and
    message IDs map to the rules of each ruleset that check the same statement (`line-too-long` and `C0301` to
    `PYPEP8-E501` and `PYGOOGLE-L1`).
  - Bare `# noqa`, `# flake8: noqa`, bare `# ruff: noqa`, `# pylint: disable=all`, a category letter and
    `# pylint: skip-file` are recognised and never honoured (`jccs/ignored-suppression`); an own-line pylint
    `disable=` after the first line of code is reported the same way. `# type: ignore` is never read.

## [1.2.0] - 2026-12-13

### Changed

- Requires JCCS 3.4 or later (`jarbin-c-coding-style>=3.4,<4`): its documentation templates fix heuristic review items
  (`PYGOOGLE-D6`, `D8`, `D10`, `D14`), which JCCS fixes from 3.4.0.
- `python:remove_semicolon` is a safe fix: `jccs check --fix` applies it, proven by the verifier (the syntax tree is
  unchanged). `PYPEP8-E702` gets it (it had no fix) and `PYGOOGLE-L3` declares it `safe` instead of `unsafe`. A
  compound statement on one line (`if x: a = 1; b = 2`) is still left alone.
- `python:triple_double_quotes` escapes a final `"` of the text instead of refusing (`'''say "hi"'''` becomes
  `"""say "hi\""""`, the same value); a raw string or a docstring with an unescaped final quote is still left alone
  (in a docstring the backslash would be a `PYPEP257-D301` finding).
- `python:docstring_template` moves a body written on the header line (`def f(): return 1`) under the new docstring,
  one statement per line; renames the `Returns:` header of a generator to `Yields:` (`PYGOOGLE-D9`), unless it also
  returns a value; and inserts a section into a docstring that holds a backslash, as long as the inserted text holds
  none. `PYPEP8-P802` (non-public method without docstring nor comment) gets it, with the one-line `pep8` template.
- `python:docstring_template` renames a misspelt `Args:` entry (`PYGOOGLE-D7`): when the section documents exactly one
  name that is not a parameter, exactly one parameter is missing, and the two names are at most two edits apart
  (`frist` for `first`), the finding of the unknown name renames the entry instead of being refused.
- `PYGOOGLE-I1` (`python:imports` `modules_only`) declares the project layer: the frontend offers `Layer.PROJECT`
  and the check is of project scope, so the fix verification counts its findings on the whole project (before, a
  first-party function import such as `from app.util import helper` was never fixed: the finding does not exist in
  the file alone). Findings, the result cache and `--parallel` are unchanged; a check takes the same time.

### Added

- Safe fix `python:raw_docstring` for `PYPEP257-D301`: a docstring whose backslash escapes are all invalid (`\d`) gets
  the `r` prefix, each `\\` written `\`, so the value is unchanged; a meaningful escape (`\n`, `\x41`, `\N{}`, `\u`,
  `\'`), a `u` or `b` prefix and a raw form ending with a backslash are left alone.
- Unsafe fixes of comments and module structure (`--fix --unsafe-fixes`), each proven before it is proposed:
  - `python:capitalize_comment` for `PYPEP8-P701` (review items, `comments_only`): capitalises the first word of a
    comment, except a unit or abbreviation (`ms`, `etc`) and a name of the file or of another module of the project;
  - `python:fix_shebang` for `PYGOOGLE-M2` (review items, `comments_only`): `form` writes `#!/usr/bin/env python3`;
    `module` removes the `#!` line of a module without a `__main__` guard nor entry code, never from a file with an
    execute bit or held in memory;
  - `python:exception_base` for `PYPEP8-P1004`: `class E(BaseException)` becomes `class E(Exception)`;
  - `python:add_total_ordering` for `PYPEP8-P1007` (review items): `@functools.total_ordering` and `import functools`
    at its sorted place, for a class with `__eq__` and exactly one ordering method;
  - `python:wrap_main_guard` for `PYGOOGLE-M1` (review items): the trailing top-level calls after the last
    definition go under `if __name__ == '__main__':`; refused for code between definitions or a trailing assignment;
  - `python:insert_dunder_all` for `PYPEP8-P1101` (review items): `__all__` with the sorted public names, after the
    docstring and the `__future__` imports;
  - `python:move_module_dunders` for `PYPEP8-P203`: a dunder with a literal value moves above the imports;
  - `python:hoist_import` for `PYPEP8-E402` and `PYGOOGLE-I7`: a late import after literal constants only moves into
    the import block, at its sorted place in its group;
  - `python:import_module` for `PYGOOGLE-I1` (review items): `from a.b import f` becomes `from a import b` and each
    use `b.f`; refused for a shadowed or re-exported name, a name in a string, a taken module name, and a name other
    modules of the project import from the file.
- Internal: `jccs_python.fixers.module` holds the module structure fixers and their helpers (`file_quote`,
  `public_names`, `dunder_all_text`, `deletion`, `attached_top`).

- Project renames (`--fix --unsafe-fixes`): `python:rename_symbol` (`PYPEP8-N801`, `N802`, `N808`, `N818`, `P901`;
  `PYGOOGLE-N2`, `N3`, `N4` `class`, `N5`, `E4`) and `python:rename_local` (`PYPEP8-N816`, `PYGOOGLE-N4` `global`) also
  rename a public module-level name, in its module and in every module of the project that reaches it, as one fix
  over several files: `from m import name` and the modules that re-export it (with their `__all__` entries),
  `from m import name as other`, imports inside functions, `m.name` through any import of the module, relative
  imports and the stub. They refuse star imports of the module, a module used as a value or rebound, a string holding
  the name or the module, an attribute of the name in its own module, a Python file that does not parse, an entry
  point of `pyproject.toml` or `setup.cfg`, a module declared third party and any collision; each file is proven by
  the alpha proof. Users outside the project are not seen.
- Internal: the frontend gives the imports of each file as its facts (`jccs_python.frontend.ImportFacts`,
  `import_facts`) and links them into the project symbol index (`SymbolIndex`, read through
  `FixContext.project.index()`); `jccs_python.fixers.symbols` plans and proves the project renames
  (`plan_project_rename`, `project_alpha_proof`).

- Unsafe fixes proven by their expected tree (`--fix --unsafe-fixes`), each one refusing a comment inside the rewritten
  expression and a module that may rebind the builtin it relies on:
  - `python:compare_singleton` also serves `PYPEP8-P1001`: `x is True` becomes `x`, `x is False` and `x is not True`
    become `not x`.
  - `python:type_identity` for `PYPEP8-E721`: `type(a) == type(b)` becomes `type(a) is type(b)` (`!=`: `is not`);
    chained comparisons are kept.
  - `python:len_truth` for `PYPEP8-P1003` and `PYGOOGLE-X5` (review items): `if len(x):` becomes `if x:`,
    `len(x) == 0` becomes `not x`, `len(x) > 0` becomes `x` in a condition; a call argument and a kept non-empty value
    (`ok = len(x) > 0`) are refused.
  - `python:startswith` for `PYPEP8-P1002` (review items): `x[:3] == 'abc'` becomes `x.startswith('abc')`,
    `x[-3:] != 'abc'` becomes `not x.endswith('abc')`, only when the literal is as long as the slice.
  - `python:map_to_comprehension` for `PYGOOGLE-X2` (review items): `list(map(lambda x: e, xs))` becomes
    `[e for x in xs]`, a bare `map` or `filter` a generator expression.
  - `python:lambda_to_def` for `PYPEP8-E731`: `f = lambda x: e` becomes a `def` in a function body, or for a private
    module-level name with its blank lines.
  - `python:none_default` for `PYGOOGLE-F5`: a mutable default becomes None, built by `if a is None:` after the
    docstring; an annotation becomes `T | None` from Python 3.10 (else the fix is refused).
  - `python:annotate_none_return` for `PYGOOGLE-T1` (review items): adds `-> None` when it is the only missing
    annotation of a function that returns nothing; generators, abstract methods and stubs are kept.
  - `python:explicit_return_none` for `PYPEP8-P1005`: a bare `return` becomes `return None`, and `return None` ends a
    function whose end is reachable; a `finally` that returns is kept.
  - `python:plus_to_fstring` for `PYGOOGLE-Q1` (review items): `'a' + x + 'b'` becomes `f'a{x}b'` when the first
    operand is a string literal or `str()`.
  - `python:logging_args` for `PYGOOGLE-Q5`: `log.info('x %s' % (y,))` and `log.info(f'x {y}')` become
    `log.info('x %s', y)`; a name after `%`, a mapping and a format spec are kept.
  - `python:absolute_import` for `PYGOOGLE-I3`: `from . import x` becomes `from pkg.sub import x`, the package read
    from the `__init__.py` chain under the project root.
- Internal: `jccs_python.fixers.code.PlannedFixer` and `FixPlan` (edits and expected tree of a fix),
  `replacement_plan`, `first_passing`, `parent_map`, `string_literal`; `jccs_python.fixers.imports.package_path`.

- Safe fix `python:parenthesize_tuple` for `PYPEP8-P501`: `x = 1,` becomes `x = (1,)`; it keeps a statement continued
  with a backslash and a tuple holding a comment.
- Safe fix `python:break_before_operator` for `PYPEP8-W504` (review items): an operator that ends a line inside
  brackets moves to the start of the next line; a backslash continuation and a comment after the operator are kept.
- Safe fix `python:backslash_to_parens` for `PYGOOGLE-L2`: the value of an assignment, a `return` value and the
  condition of `if`, `elif`, `while` and `assert` are wrapped in parentheses and their backslashes removed; a backslash
  inside brackets is removed. A `with` statement gets its single context expression wrapped, or all its managers
  when `target_version` is 3.9 or later. Other statements (`import`, `del`) and lines with a comment are kept.
- Unsafe fix `python:fix_comment` for `PYPEP8-E266`: `## text` becomes `# text`; with `--unsafe-fixes` it is also the
  fallback of the safe `PYPEP8-E262` fix for an inline `## text`. Banners of `#` only, a shebang and `#:` are kept.
- Unsafe fix `python:remove_coding_cookie` for `PYPEP8-P101`: removes a UTF-8 coding declaration alone on its line;
  another encoding and a modeline with other settings are kept.
- Unsafe fixes `python:docstring_reindent` for `PYPEP257-D207` and `D208` (every line moves by the same number of
  spaces, the closing quotes go to the indentation of the opening ones) and `python:docstring_section_indent` for
  `PYGOOGLE-D11` (the content of a section moves to the item indent of the file), proven by `code_dump`.
- Internal: the `comments_only` proof (`jccs_python.fixers.proofs`), `FixComment.fallback`,
  `jccs_python.primitives.layout.collapse_hashes_edit`, and the edits of the `singleton_parens` and
  `break_after_operator` issues.

- Safe fix `python:split_compound` for `PYPEP8-E701`, `PYPEP8-P401`, `PYGOOGLE-L12` and `PYGOOGLE-L13`: the body
  after the colon of a header goes to its own lines, one level deeper (`if a: x = 3; y = 4  # c` becomes a block of two
  statements, the comment on the last one). It refuses a body that spans several lines, an indentation with tabs, a
  line longer than 79 columns (72 for a docstring) and a new blank-line finding (`PYPEP8-E301`, `E303`).
- Safe fix `python:remove_redundant_parens` for `PYGOOGLE-L4`: removes the parentheses around a condition, a `return`
  value, a loop target or iterable, or the operand of `not` (`if not(x):` becomes `if not x:`); it keeps
  `return (x := 1)`, `return (yield)` and parentheses that span lines.
- Safe fix `python:add_trailing_comma` for `PYPEP8-P502` (review items) and `PYGOOGLE-L8`: adds a comma after the
  last item before a closing bracket on its own line, before a trailing comment.
- Safe fix `python:fix_quotes` for `PYPEP8-P601`, `PYGOOGLE-Q3` (review items) and `PYPEP8-P602`: writes a string with
  the quote of the file, or with the other quote and its `\'` escapes removed. A string inside a replacement field of
  an f-string delimited by the new quote (valid from Python 3.12 only) is rewritten only when `target_version` is 3.12
  or later; an implicit concatenation with a comment between its strings is skipped.
- Internal: `jccs_python.fixers.code` precedence helpers (`precedence`, `parenthesize_if_needed`,
  `enclosing_parens`), the statement splitter `split_statements` and the tree proof `same_tree`;
  `jccs_python.primitives.layout.unescape_quote` and `requote_edits`; `Literal.enclosing` (the delimiters of the
  f-strings around a string).
- Unsafe fix `python:docstring_template` (`jccs check --fix --unsafe-fixes`, preview with `--diff`): inserts the
  docstring a rule finds missing, filled from the code, with short placeholders for the prose, in the form of the
  rule's own guide. `PYPEP257-D100`, `D101`, `D102`, `D103`, `D104`, `D107` and `PYPEP8-P801` get a one-line
  imperative summary (`"""Describe area."""`); `PYGOOGLE-D4`, `D6` and `D13` get a Google docstring with the `Args:`,
  `Returns:` or `Yields:`, `Raises:` and `Attributes:` sections the code calls for; `PYGOOGLE-D7`, `D8`, `D9`, `D10`
  and `D14` insert the missing section or `Args:` entries into the existing docstring, the rest kept byte for byte.
  Templates fit the line width of their guide (72 columns for `pep8`, 80 for `google`) and follow the mood of the
  file for `google`; the fixer refuses any edit that changes the syntax tree without docstrings.
- Internal: `jccs_python.fixers.docstrings` (`DocstringTemplate`, `code_dump`) and
  `jccs_python.primitives.docstrings.documented_parameters` (parameter names with whether each one is annotated).
- Unsafe docstring fixes, each proven by `code_dump` (the syntax tree without docstrings is unchanged) and by the new
  value of the docstring: `python:docstring_summary_period` (`PYPEP257-D400`, the ending part of `PYGOOGLE-D2`) ends
  the summary with a period; `python:docstring_summary_mood` (`PYPEP257-D401`, `PYGOOGLE-D12`, review items) rewrites
  the first verb in the expected mood; `python:docstring_summary_blank` (`PYPEP257-D205`, `PYGOOGLE-D3`) leaves one
  blank line after the summary; `python:docstring_one_line` (`PYPEP257-D200`, `PYPEP8-P804`) joins a one-line
  docstring and its quotes; `python:docstring_closing_quotes` (`PYPEP257-D209`, `PYPEP8-P803`) moves the closing
  quotes of a multi-line docstring to their own line. They skip a summary that continues, ends with `:`, `,`, `;`,
  `?` or `!`, a property or a test (mood), a line wider than 72 columns (80 for `google`), and a docstring made of
  several strings or whose escapes would change.
- Unsafe fix `python:explicit_except` for `PYPEP8-E722` (not wired in `python:google`): `except:` becomes
  `except BaseException:`, proven by its expected tree; refused when the module may rebind `BaseException`.
- Unsafe fix `python:drop_iteration_call` for `PYGOOGLE-X1`: `for k in d.keys():` becomes `for k in d:`,
  `k in d.keys()` becomes `k in d`, and `for line in f.readlines():` becomes `for line in f:`, in loops and
  comprehensions, proven by its expected tree; it skips `async` comprehensions and a comment inside the call.
- Internal: `jccs_python.fixers.proofs` (`parse`, `same_tree`, `expected_tree`, `code_dump` moved there, and
  `same_code`), the docstring editor `jccs_python.fixers.docstrings.docstring_literal` and `rewrite_docstring`,
  and `jccs_python.primitives.docstrings.third_person`.
- Unsafe fix `python:sort_imports` for `PYPEP8-P201`, `PYGOOGLE-I5` and `PYGOOGLE-I6`: reorders the top-of-file
  imports into the groups of the rule (`__future__` first), sorted by full package path ignoring case, one blank line
  between groups, comment lines moving with the import below them; the groups use `known_first_party`,
  `known_third_party` and the project's modules. It refuses code, a detached comment or a shared line between the
  imports, and is proven by the import multiset (same imports, comments and other statements).
- Unsafe fix `python:explicit_optional` for `PYGOOGLE-T2`: `a: str = None` becomes `a: str | None = None` from a 3.10
  `target_version` or with `from __future__ import annotations`, else `Optional[str]` with `from typing import
  Optional` inserted at its sorted place (or `typing.Optional`); string annotations are edited inside the string;
  proven by its expected tree.
- Unsafe fixes `python:rename_local` (`PYPEP8-N803`, `N804`, `N805`, `N806`, `N816`; `PYGOOGLE-N4` `argument`, `local`,
  `global`, `PYGOOGLE-N8`) and `python:rename_symbol` (`PYPEP8-N801`, `N802`, `N808`, `N815`, `N818`, `P901`;
  `PYGOOGLE-N2`, `N3`, `N4` `class`, `N5`, `E4`): rename a name in its file only (`localVar` to `local_var`, `this` to
  `self`, `__x` to `_x`, `Bad` to `BadError`), with its closures, `global` declarations, keyword arguments and
  `self.`, `cls.` and class-name accesses. Names another module can import (public module-level names, `__all__`
  members, parameters of public functions, public class attributes) are refused, and so are collisions, keywords,
  builtins, `locals()`, `vars()`, `globals()`, `eval`, `exec`, `nonlocal` and names held in strings. Each rename is
  proven by the alpha proof.
- Internal: the fixers read the project hints of the run (`jccs_python.fixers.project`: `fix_hints`, `fix_unit`;
  `file_layout` analyses with them), the scope resolver `jccs_python.fixers.rename` (`scopes_of`, `resolve`,
  `plan_rename`, `alpha_proof`), the import block model `jccs_python.fixers.imports` (`import_block`, `render_block`,
  `ensure_import`, `same_imports`) and the proof `jccs_python.fixers.proofs.transformed_tree`.

### Fixed

- The `PYGOOGLE-D12` message suggests the right descriptive verb: `write 'Applies'` (was `Applys`), `Fixes`, `Does`.
- `python:compare_singleton` no longer drops the parentheses of an operand: `(a or b) == None` becomes
  `(a or b) is None` (was `a or b is None`), `(a or b) == False` becomes `not (a or b)`, and `None != a` becomes
  `a is not None` (was `None is not a`). Each edit is proven by its expected tree (the tree of the file with the
  comparison replaced must be the tree of the new text), or nothing is proposed; `not (a or b) is b` is fixed too.
- `jccs check --fix` no longer prints `SyntaxWarning: invalid escape sequence` once per parse of a file that holds
  one: every parse of the addon (frontend, checks, fixers, verifier) goes through `jccs_python.parsing.quiet_parse`.
- `python:docstring_template` adds no `Args:` entry to a section that documents a name the function does not take:
  `frist:` next to a missing `first` was doubled with a new `first:` entry.
- `PYGOOGLE-L4` no longer reports the parentheses around an operand of `not` that binds looser than `not` or needs
  them: a boolean operation, a comparison, a conditional expression, a lambda or an assignment expression
  (`if not (a or b):`).

## [1.1.0] - 2026-12-12

### Changed

- Requires JCCS 3.3 or later (`jarbin-c-coding-style>=3.3,<4`): the result cache keys each Python file with
  `PythonFrontend.dependency_digest`, which JCCS calls from 3.3.0 only.
- Checks are about 4 times faster: the models derived from a file (layout, logical lines, continuation errors,
  bracket depths, AST view, sorted nodes, bindings, docstring definitions) are built once per file and shared by
  every check, and each file is parsed by `ast` once. The findings do not change.
- Internal: `PythonUnit` has a `memo` field and `jccs_python.frontend.unit_memo` builds a model once per unit.
- Adding, removing or renaming a Python module no longer invalidates the result cache of every Python file: the
  module names left the frontend hints (`modules`), and `PythonFrontend.dependency_digest` keys each file with the
  module names of the packages it imports from (read by `PYGOOGLE-I1`). The first-party names of the hints and the
  module names of `PYGOOGLE-I1` now come from one module index over the same files (the Python files that are neither
  binary nor skipped); before, `PYGOOGLE-I1` also counted binary and skipped files.
- Lower memory use and faster serial runs: a released unit cuts the parent links of its tree (`UnitMemo.clear`), so
  it is freed without the cyclic garbage collector, and the parsed `ast` views are no longer kept in a 256-entry LRU
  cache (each unit keeps its own view in its memo).
- Internal: `jccs_python.frontend` adds `ModuleIndex`, `UnitMemo`, `indexed_paths`, `project_index`,
  `first_party_names`, `relative_package` and `imported_packages`; the hint key `MODULES_HINT` is removed.

## [1.0.1] - 2026-12-12

### Changed

- Internal: the constants shared by several modules moved to the new module `jccs_python.constants`.
  `DEFAULT_TARGET_VERSION`, `DEFAULT_TEST_FILES` and `PYPROJECT_FILE` are no longer defined in `jccs_python.addon`,
  and `FLAG_DOCSTRING`, `TOKEN_KINDS` and `TRIVIA_KINDS` are no longer exported by `jccs_python.tokens`: import them
  from `jccs_python.constants`.

## [1.0.0] - 2026-12-11

### Added

- Language `python` with the file kinds `python:source` (`*.py`, `*.pyw`, shebangs `python` and `python3`) and
  `python:stub` (`*.pyi`).
- Frontend on the standard `tokenize` and `ast` modules: a lossless token stream (token text sliced from the source,
  f-string and t-string parts, a fallback lexer after a tokenizer error), a syntax tree with error nodes (one per
  top-level statement that fails to parse), UTF-8 byte columns of `ast` converted to characters, and a verifier of
  safe fixes (same `ast.dump` without positions, same comments up to whitespace, no syntax error).
- Vocabulary aliases of the common kinds (`loop`, `import`, `switch`, `case`, f-string and t-string parts as `string`,
  `nl` as `newline`), so that the generic primitives of JCCS read Python units.
- Settings of `[addon:python]`: `target_version`, `known_first_party`, `known_third_party`, `test_files`; errors
  `python:E0001` (target version) and `python:E0002` (module name).
- Rulesets `pep8` (default, PEP 8, 103 rules, codes `PYPEP8-`), `google` (Google Python Style Guide, 91 rules,
  codes `PYGOOGLE-`) and `pep257` (PEP 257, 23 rules, codes `PYPEP257-`), codes named `<language><ruleset>-<rule>`:
  each holds only what its own guide states and cites its section in `[standard] ref`; `pep8` and `pep257` rules that
  check exactly what a pycodestyle, pep8-naming or pydocstyle code checks carry that code as an alias.
- Shared primitives parameterised per guide (layout, code, docstrings) and safe fixers (whitespace, blank lines,
  indentation, comments, trailing commas, quotes, docstring blank lines), each application checked by the verifier.
- Presets `python:pep8`, `python:google` and `python:pep257` (one ruleset each, `languages = python`, fail on `minor`
  with `max_errors = 0`) and `python:relaxed` (built on `python:pep8`, code lines of 99 characters, fail on `major`).
- `target_version = auto` reads the lowest lower bound of `requires-python` in the `pyproject.toml` of the project.
- Rule reference in `docs/rules/`, generated by `scripts/generate_docs.py` with `jccs_api.docs.generate_rule_pages`;
  the suite fails when it is out of date. The manifest `docs_url` links each rule to its row,
  `docs/rules/<set>/README.md#<code>`.
- Self-test cases `tokens-lossless`, `positions-utf8`, `broken-file`, `verifier`, `target-version` and
  `stdlib-names`.
- Its own JarTest suite (`tests/`), built on `jccs_api.testing`: units, end-to-end runs per ruleset, presets,
  combined rulesets, mixed C and Python projects, fix runs with idempotence, parity with pycodestyle, pep8-naming and
  pydocstyle (skipped when they are not installed), fuzzing of the corpus; and `scripts/bench.py` for the performance targets.
- README: install per method, enabling, rulesets, presets, combining rulesets, settings and limits.
