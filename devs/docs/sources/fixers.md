# fixers

Code:    sources/fixers/
Plans:   devs/plans/07-automatic-fixing.md, devs/plans/03-rule-system.md, devs/plans/17-terminal-ui.md,
         devs/plans/ui/04-check-findings-fixes.md, devs/plans/20-language-frontends.md,
         devs/plans/21-extension-registries.md, devs/plans/28-fix-coverage.md, devs/plans/25-inline-suppression.md,
         devs/plans/30-fix-speed.md, devs/plans/34-format-and-lsp.md, devs/plans/37-hardening.md,
         devs/plans/38-memory.md
Checked: 2026-12-24

Automatic fixes: fix primitives, conflict resolution, verification, passes, interactive sessions, the fix session of
`jccs ui`, diff, atomic writes, journal and rollback.

## 1. Responsibility

`sources/fixers/` turns diagnostics into verified text edits and applies them in memory (`fix_project`). It also
provides the I/O pieces `--fix` needs: unified diff, atomic file replacement, fix journal and rollback. Deciding when
to write, diff or journal is done by `sources/subcommands/check/fixing.py:run_fixes`, and for `jccs format` by
`sources/subcommands/format/handler.py:run_format`, which runs `fix_project` on the plan reduced by `layout_set.py`
(section 6.11).

Dependency rules (plan 01): fixers MAY import `analysis`, `diagnostics`, `utils`, `errors`; they MUST NOT import
`outputs` or `cli`. See section 8 for the current exceptions.

## 2. Files

| File             | Holds                                                                                                            |
|------------------|------------------------------------------------------------------------------------------------------------------|
| `names.py`       | `VANILLA_FIXER_NAMES`, `vanilla_fixer_names`, `FIXER_NAME_REGISTRY`                                              |
| `model.py`       | `Edit`, `Fix`, `FixContext`, `IndentStyle`                                                                       |
| `project.py`     | `FixProject` (read-only project view of `FixContext.project`), `NameUse`, `USES_MEMO_KEY`                        |
| `case.py`        | Name-case converter: `split_name`, `split_words`, `convert_case`, `is_reserved_name`, `NameParts`                |
| `base.py`        | `Fixer` (abstract; proof and fallback hooks), gap and line helpers (`set_gap_before`, `delete_line`)             |
| `text.py`        | Line and file fixers (`StripTrailingWhitespace` ... `PlaceFormFeed`, `LeadingLayoutFixer`), `expand_tabs`        |
| `layout.py`      | Token and tree fixers (`FixSpacing`, `PlaceBraces`, `SplitStatements`, `ColumnOne` ...), `_gap`, `_alone`        |
| `comments.py`    | Comment fixers (`CommentTemplate` and subclasses, §5.1; `MoveBodyComment`, §5.6), `gnu_comment`                  |
| `tokens.py`      | Token-changing fixers (`VoidParameterList` ... `AddConst`, sections 5.2, 5.5), `proof_units`, `node_at`          |
| `statements.py`  | Statement mover of C (`move_lines`, C9), `StatementRewrite`, statement fixers (`MoveExport` ..., §5.5, §5.6)     |
| `rename.py`      | C rename helpers (`rename_targets`, `name_collides`, `collision_key`, C12), `RenameIdentifier`                   |
| `registry.py`    | `FIXERS`, `get_fixer`                                                                                            |
| `conflicts.py`   | `resolve_conflicts`, `conflicts`, `priority`, `apply_edits`, `Resolution`                                        |
| `verify.py`      | `whitespace_only`, `STREAM_PROOFS`, `stream_proof`, `comment_layout_only`, `comments_only`, `syntax_health`      |
| `engine.py`      | `fix_project`, `fix_file`, `collect_fixes`, `FixOptions`, `FixOutcome`, `RejectedFix`, `diagnostic_lines`        |
| `scope.py`       | `ScopedCounter`, `project_scoped`, `scoped_rule_ids`, `restricted_plan` (rules of project scope, §6.3)           |
| `layout_set.py`  | `LAYOUT_PROOFS`, `is_layout_fixer`, `layout_fixer_names`, `layout_plan`, `layout_diagnostics` (§6.11)            |
| `interactive.py` | `fix_project_interactive`, `InteractiveOutcome`, `fix_key`, `ANSWER_*` (`--fix --interactive`)                   |
| `session.py`     | `FixSession`, `FixDecisions`, `FixItem`, `FileFixes`, `compute_fixes`, `accept_all`, `fix_lines`                 |
| `diff.py`        | `unified_diff`, `project_diff`                                                                                   |
| `writer.py`      | `replace_file`, `inside`, `sha256_hex`                                                                           |
| `journal.py`     | `create_journal`, `merge_groups`, `list_journals`, `prune_journals`, `rollback`, `JournalFile`, `RollbackResult` |

`names.py` imports only `sources/registries/registry.py`: the rule loader validates `fix.kind` against
`FIXER_NAME_REGISTRY` without loading a fixer (plan 21, REG-05). The registry holds the bare names of
`VANILLA_FIXER_NAMES` under the package `jccs`, origin `builtin` (`devs/docs/sources/registries.md` §4). A bare
`fix.kind` resolves in `jccs` (in the addon first, for a rule of an addon); a qualified one (`jccs:fix_spacing`) only
in its package, and the check stores the bare name for `jccs`. The 2.x constant `sources/constants.py:FIX_KINDS` no
longer exists.

Every fixer declares the languages it can fix (`Fixer.languages`, REG-11; `*` for every language). The text fixers
work on the lines of any file (`("*",)`); `indent_directive`, the layout fixers and the comment template fixers read
the C tree (`("c",)`).
`sources/constants.py:VANILLA_FIXER_LANGUAGES` repeats them without importing a fixer, and
`sources/addons/addon_set.py:AddonSet.fixer_languages` adds the addon fixers by qualified name (an addon fixer that
declares none fixes the languages of its addon, or every language for an addon without one). The rule loader refuses a
`fix.kind` whose fixer does not accept the rule's language (`rules.md` §4.3).

## 3. Data flow

```text
CheckReport (plan, project, diagnostics)
  |
  v
fixers.engine.fix_project                                   up to MAX_PASSES passes
  (--interactive: fixers.interactive.fix_project_interactive, section 6.8)
  (jccs ui: fixers.session.FixSession -> compute_fixes -> fix_project_interactive, section 6.9)
  |  per pass:
  |    collect_fixes      diagnostic -> registry.get_fixer(fix_kind) -> Fixer.propose(FixContext) -> Fixer.proof
  |                       (no safe edit, --unsafe-fixes: Fixer.fallback -> Fixer.fallback_proof) -> Fix
  |                       (edits with Edit.path of another file -> Fix.extra_edits, proof per file; section 4.5)
  |    per file: fix_file
  |      conflicts.resolve_conflicts -> conflicts.apply_edits -> new text
  |      verify (one-file project): Verifier of the file's language (with the proofs of the fixes),
  |        fixed rule counts decrease, no rule of the plan gets an unfixable new finding
  |        (rules of project scope: scope.ScopedCounter, whole project with the file replaced)
  |      rejected batch -> suspects of the new findings set aside (_suspects), the rest tried again;
  |        otherwise retry by halves; then check the kept fixes against every rule
  |    per multi-file fix, by priority, on files no fix changed in this pass: fix_multi
  |      apply to every file, verify each file as above (project scope: ScopedCounter.compare_files)
  |    analysis.project.build_project_context + engine.runner.run_plan on the new contents
  v
FixOutcome (new contents, per-file applied/rejected, passes, converged, final RunResult)
  |
  v
subcommands.check.fixing.run_fixes
  |-- --diff: fixers.diff.project_diff -> stdout
  |-- write:  fixers.journal.create_journal (unless --no-backup) -> fixers.writer.replace_file per file
  |           then engine.api.remember_run (final pass stored in the result cache)
  v
CheckReport after fixing (fixes listed, rejected fixes and unexplained fixable findings as jccs/fix-rejected)
```

## 4. Fix model

- `Edit`: replace the character range `[start, end)` of the decoded text with `replacement`; `start == end` is an
  insertion. Offsets are character offsets in `SourceFile.text` (no BOM). `Edit.path` names the file ("" for the
  file of the diagnostic; another project path makes a multi-file fix, section 4.5).
- `Fix`: the edits that resolve one diagnostic, applied together or not at all, with its applicability (`safe` or
  `unsafe`; `unsafe` for the fallback of a safe check, plan 28 C4), rule, check, fix kind, the source diagnostic and
  the named proofs it passed (`Fix.proofs`, plan 28 C2). `Fix.extra_edits` holds the edits of its other files
  (section 4.5).
- `FixContext`: what a fixer receives: the `SourceFile`, its `CUnit` (C/H files), the diagnostic and the bound
  check parameters, the project root (`ProjectContext.root`, "." in memory) and the indentation style of the ruleset
  (`FixContext.indent`, section 4.2), and a read-only view of the project bound to the file (`FixContext.project`,
  section 4.3). `FixContext.eol` is the dominant end of line of the file, used for inserted line breaks;
  `FixContext.insert_line(number, text, level, base=, after=)` inserts a statement line `level` levels deeper than
  `base`, in that style and end of line.

A fixer (`sources/fixers/base.py:Fixer`) has a `kind` (its `fix.kind` name), a `description`, and `propose`, which
returns edits or an empty tuple when the diagnostic cannot be fixed mechanically. Fixers never write.

### 4.1 Proofs and fallbacks

Plan 28, C2 and C4. A fixer names the proofs its edits pass in `Fixer.proofs` (`proves_comments_only = True` stands
for `("comments_only",)`, `Fixer.declared_proofs`):

| Hook                             | Called by                                       | Default                                                              |
|----------------------------------|-------------------------------------------------|----------------------------------------------------------------------|
| `proof(context, after)`          | `collect_fixes`, on the fix alone               | The C stream proofs of `declared_proofs` on a C file; True otherwise |
| `fallback(context)`              | `collect_fixes`, no safe edit, `--unsafe-fixes` | No edit                                                              |
| `fallback_proof(context, after)` | `collect_fixes`, on the fallback alone          | False: a fallback without its own proof is never proposed            |

`collect_fixes` runs `proof` on every unsafe fix with a declared proof and every safe fix with a proof other than
`whitespace_only` (`engine.py:_needs_proof`), and drops the fix when it fails. A safe check whose `propose` gives
nothing (or a failing proof) gets `fallback` with `--unsafe-fixes`; the fix is then `unsafe` and records
`FALLBACK_PROOF`. The rule loader needs no change: the check stays `fix = safe` and its diagnostics too.

The C proofs that are normalisations of the significant token stream are `verify.py:STREAM_PROOFS` (one function each):
`whitespace_only` (identity), `same_literal_values` (a string or character literal compared by its prefix and decoded
values, `literal_values`: `\e`, `\x1B` and `\033` all give 27), `comment_layout_only` (the whitespace at the start of
the lines of a comment after its first line is dropped), `comments_only` (comments dropped) and `splice_only` (line
splices dropped; with it, `significant_stream` reads the space before a directive token through the splices before it,
`_spaced`, so that `#define F\` then `(x)` and `#define F(x)` agree while `#define F (x)` differs).
`stream_proof(before, after, names)` compares the streams of both texts normalised by every named proof; an unknown name
fails. It compares only the changed window when it can (plan 37, HARDEN-44): `_changed_window` finds the common prefix
and suffix of the texts (`_common_prefix`, `_common_suffix`, by halves over slice comparisons) and widens the change to
whole lines of the original, from after a `NEWLINE` token to after another; the original tokens of that window are
compared with the tokens of the same window of the fixed text, re-lexed alone. When the fixed window does not end with a
`NEWLINE` token after terminated tokens, or no clean cut exists, the whole texts are compared. The tokens of the
original text are memoised by text (`_memo_tokens`, the last `PROOF_TOKENS_KEPT` = 2 texts), since a pass proves each of
its fixes against the same original. `CVerifier.same_program(before, after, proofs=...)` accepts a batch of safe fixes
under the union of the proofs of its fixes ("safe with proof"); `engine.py:_same_program` passes `proofs` only to a
verifier whose `same_program` has that parameter (addon verifiers get the two units). A proof that is not a
normalisation is written as a function in `verify.py` and called from the fixer's `proof`:

| Proof                                        | Holds when                                                                                      |
|----------------------------------------------|-------------------------------------------------------------------------------------------------|
| `inserted_tokens_only(before, after, texts)` | The significant tokens of `before` stay in order, every added one has its text in `texts`       |
| `removed_tokens_only(before, after, texts)`  | The same, the other way: every removed token has its text in `texts`                            |
| `same_declarations(before, after)`           | Same declarators with the same specifiers in order, same tokens outside the declarations        |
| `same_tree_modulo_braces(before, after)`     | Same tree shape and tokens once a block of one statement that is a control body is flattened    |
| `wrapped_macro_body(before, after, name)`    | The object-like macros `name` stay object-like, at least one body wrapped in `(` `)` (re-lex)   |
| `added_directives_only(before, after, ...)`  | With each directive re-lexed as one item, only the named directives are added (and removed)     |
| `consistent_rename(before, after, names)`    | The stream with the old identifiers mapped to the new ones is the fixed stream; no new existed  |
| `replaced_tokens_only(before, after, pairs)` | Same length; each token that differs is replaced by one of the texts `pairs` allows for it      |
| `token_permutation(before, after, proofs)`   | One run of tokens, comments included, moved: from the first difference, a rotation; `proofs`    |
|                                              | (stream proofs, none by default) normalise both streams first (`comment_layout_only`: V-52)     |
| `parenthesized_parameters(..., name, x)`     | Same macro and parameters (re-lex), the body with some uses of `x` wrapped in `(` `)` only      |
| `do_while_body(before, after, name)`         | Same macro and parameters (re-lex), the body wrapped in `do {` `}` `while (0)`, `;` added once  |
| `alias_tokens(before, after, aliases)`       | `replaced_tokens_only` with one standard spelling per GNU keyword (V-33)                        |
| `same_concatenated_literals(before, after)`  | Each run of adjacent literals merged (prefixes, concatenated decoded values), same stream; with |
|                                              | `asm_layout`, the tabs and spaces after a newline dropped (V-41, V-42)                          |

`inserted_tokens_only` compares `(kind, text)` pairs (`code_items`), not the spacing inside directives: `macro_body`
pairs it with `wrapped_macro_body`, which re-lexes the directives. The tree proofs parse both texts with
`reparse(path, text, type_names_of(unit))`, the type names of the original unit, so that both sides are parsed alike
(`tokens.py:proof_units`).

### 4.2 Indentation style

Plan 28, C8. `engine.py:indent_styles(plan)` reads the style of each language from the bound parameters of its
indentation rule: a `tab_indentation` check gives tabs of `tab_width` (CLINUX-L1, 8), an `indentation` check in
`block` or `multiple_of` mode gives `unit` spaces and `brace_levels` (C-L2 `indent_unit`, 4; CGNU-L2, 2 and 1). A
language without such a check, or a plan where the rule is off, gets `IndentStyle()` (4 spaces,
`sources/constants.py:INDENT_WIDTH`). `IndentStyle.step` is one level, `indentation(level, base)`, `brace(base)` and
`body(base)` the whitespace of a line, a body bracket and a body statement, `width(whitespace)` the visual width with
tab stops every `tab_width` columns.

### 4.3 Project view

Plan 28, C5. `collect_fixes` gives each `FixContext` a `project.py:FixProject(project, path)` bound to the file of the
diagnostic. Building one costs nothing: every answer is read from the `ProjectContext` of the pass and cached in its
memo (`ContextView` indexes under `INDEXES_MEMO_KEY`, name uses under `USES_MEMO_KEY`), so the fixes of a pass share
them. A `FixContext` built without it (unit tests) gets an empty view (`available` False) that answers empty.

| Member                               | Gives                                                                                              |
|--------------------------------------|----------------------------------------------------------------------------------------------------|
| `path`, `available`                  | The bound file; whether a project backs the view                                                   |
| `files(language, kinds)`             | Files of the project (`ContextView.files`)                                                         |
| `unit(path=None)`                    | Unit of a file as the check analysed it (`ProjectContext.language_unit`)                           |
| `index(language=None)`               | Cross-file index of a language, linked once per run (`ContextView.index`)                          |
| `settings(addon=None)`               | Typed `[addon:<name>]` values; None: the addon that provides the file's language (`origin`)        |
| `hints(language=None)`               | Hints of the language's pre-pass (`ProjectContext.language_hints`; C: `type_names` of the project) |
| `analyse(source)`                    | Unit of a text, by the configured frontend of its language with those hints (shared, see below)    |
| `is_used_outside(name)`              | `ProjectContext.is_used_outside(name, path)`                                                       |
| `uses(name)`, `callers(name)`        | `NameUse(path, line, column, offset, function)` of each C use or call, from the units of the users |
| `definitions(name)`                  | `NameUse` of each C function definition and file-scope variable definition, at the declared name   |
| `resolve_include(target, from_path)` | `ProjectContext.resolve_include` of a quoted target, from the bound file by default                |
| `macro_names()`                      | Names of the macros of the project (`ProjectContext.macros`)                                       |

`analyse` of the text of a project file gives the unit of the project (`ProjectContext.language_unit`), and the units
of the last `ANALYSED_KEPT` (32) other texts stay in the project memo (`ANALYSED_MEMO_KEY`, plan 30): the proofs and the
verification of one fix analyse the same candidate text more than once. A fixer never changes a unit.

`FileFacts.references` keeps names only, so the facts and the result cache are unchanged: `uses`, `callers` and
`definitions` find the files in the facts indexes (`references`, `calls`, `function_definitions`, `variables`) and read
the positions from the units of those files only (`CUnit.references`, `calls`, `functions`, `variables`), built on
demand by `LazyUnits`.

### 4.4 Name case

Plan 28, C7. `case.py` is the one name-case converter of every language, re-exported as `jccs_api.naming`
(`devs/docs/jccs_api.md` §3.2). `split_name(name, acronyms)` cuts an ASCII identifier (`$` included) into
`NameParts(prefix, words, suffix, acronyms)`: leading and trailing `_` and `$` are affixes, `_` and `$` separate words,
`WORD_PATTERN` cuts a chunk at case changes, a capital run before a capitalised word is a word (`HTTPServer`), a run
made of `KNOWN_ACRONYMS` is cut (`HTTPURL`), digits stay with the word before them (`utf8`, `Vec2`). In a name without
lower-case letters, capital runs are words and nothing is an acronym.

`convert_case(name, style, prefix=, suffix=, keep_affixes=, allow_reserved=, acronyms=)` writes the words in one of
`CASE_STYLES`:

| Style         | `loadHTTPURL` gives | Rule                                                                |
|---------------|---------------------|---------------------------------------------------------------------|
| `snake_case`  | `load_http_url`     | Lower-case words joined by `_`                                      |
| `upper_snake` | `LOAD_HTTP_URL`     | Upper-case words joined by `_`                                      |
| `upper_camel` | `LoadHttpUrl`       | Each word capitalised, acronyms as words                            |
| `lower_camel` | `loadHttpUrl`       | The same, first word in lower case                                  |
| `k_camel`     | `kLoadHttpUrl`      | `k` and `upper_camel` (the `k` of a kCamelCase name is not doubled) |
| `capitalized` | `LoadHTTPURL`       | First letter upper, the rest as written (`my_map` -> `My_map`)      |
| `cap_words`   | `LoadHTTPURL`       | Each word capitalised, acronyms kept upper (PEP 8)                  |

The leading `k` word of a kCamelCase name is dropped before any conversion. `prefix` and `suffix` are added to the
words when the result does not have them yet (`_t`, `Error`, `_`). The converter returns None instead of guessing:
a name that is not an ASCII identifier or has no word, a result that does not split back into the same words (except
`capitalized`), and a reserved result (`_X`, `__x`, `is_reserved_name`) unless `allow_reserved`. An unknown style
raises `ValueError`. Keywords and collisions are checked by the caller, per language.

### 4.5 Multi-file fixes

Plan 28, C6. A fixer returns the edits of other files from `propose` with `Edit(start, end, replacement, path)`, where
`path` is a project path (`FixProject.files`, `NameUse.path`). `model.py:split_edits` splits the result: the edits of
the file of the diagnostic stay in `Fix.edits` (order kept); the others are grouped by path in path order, sorted by
offset and stored with their path reset to "" in `Fix.extra_edits` (`tuple[tuple[str, tuple[Edit, ...]], ...]`, so a
`Fix` stays hashable). `Fix.multi_file`, `Fix.paths` (file of the diagnostic first), `Fix.files` and
`Fix.edits_for(path)` read them.

| Stage        | A multi-file fix                                                                                                                                                                                         |
|--------------|----------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------|
| Collection   | Needs one edit in the file of the diagnostic; dropped when another file is missing, skipped, not fixable text, or an offset is out of its text (`_editable`)                                             |
| Proof        | `Fixer.proof` (or `fallback_proof`) runs once per file, with a `FixContext` of that file and the same diagnostic (`_proven`); one failing file drops the fix; `BATCH_PROOF_KINDS`: section 6.4          |
| Conflicts    | `resolve_conflicts` checks the edits of every file; a fix that conflicts in one file is dropped whole; `Resolution.files` holds the kept edits by path                                                   |
| Verification | `engine.py:_verify_multi`: each file verified like a fixed file (`_health`, `_rule_counts`, `_regression`); a failing file rejects the set, `in <path>: <reason>`                                        |
| Passes       | `fix_project` applies them after the fixes of one file, on files no fix of one file changed in the pass, in groups that share files (`fix_multi_group`, section 6.4); a conflicting one waits            |
| Results      | Recorded once, in `FileFixResult.applied` of the file of the diagnostic; every file it changed gets a `FileFixResult`                                                                                    |
| Diff         | `project_diff` of the run shows every file; `check -i` and the fix session show one hunk per file, headed by `--- a/<path>` and `+++ b/<path>`                                                           |
| Journal      | `fixing.py:journal_files` gives each changed file the rules of the fixes that edited it, multi-file fixes of other files included; `journal_groups` records its files as one group, restored all or none |

The rules of project scope are counted once per group of multi-file fixes on the project with every edited file
replaced (`ScopedCounter.compare_files`: `substituted_files` analyses it again in full), in the edited files and the
other files of those languages whose dependency digest changed. Each fixed rule must go down in the files of its
diagnostics; no file (edited or affected) may get a finding that no fix of the run clears. A refused multi-file fix is
not tried again in the run. `fix_multi(plan, project, fix)` verifies one fix the same way (`check -i`, the fix
session).

## 5. Fixers

| `fix.kind`                       | Class                         | Rule checks                                                                | File     |
|----------------------------------|-------------------------------|----------------------------------------------------------------------------|----------|
| `strip_trailing_whitespace`      | `StripTrailingWhitespace`     | C-G7 `trailing`, CLINUX-G1 `trailing`                                      | text     |
| `remove_leading_blank_lines`     | `RemoveLeadingBlankLines`     | C-G8 `leading`                                                             | text     |
| `trim_trailing_blank_lines`      | `TrimTrailingBlankLines`      | C-G8 `trailing`                                                            | text     |
| `ensure_final_newline`           | `EnsureFinalNewline`          | C-A3 `final_newline`                                                       | text     |
| `normalize_line_endings`         | `NormalizeLineEndings`        | C-G6 `carriage_return`                                                     | text     |
| `indent_with_spaces`             | `IndentWithSpaces`            | C-L2 `tabulation` (comment lines too: `comment_layout_only`)               | text     |
| `indent_with_tabs`               | `IndentWithTabs`              | CLINUX-L1 `spaces` (comment lines too: `comment_layout_only`)              | text     |
| `round_indentation`              | `RoundIndentation`            | C-L2 `unit`                                                                | text     |
| `reindent_line`                  | `ReindentLine`                | C-L2, CGNU-L2, CLINUX-L1 `level` (heuristic: review item fix)              | text     |
| `indent_directive`               | `IndentDirective`             | C-G3 `directive_indent`                                                    | text     |
| `remove_blank_line`              | `RemoveBlankLine`             | C-L6 `other_blank_line`                                                    | text     |
| `fix_spacing`                    | `FixSpacing`                  | C-L3 (7 checks), C-V3, CLINUX-L4 (4 checks), CLINUX-V1, CGNU-L4 (3 checks) | layout   |
| `place_braces`                   | `PlaceBraces`                 | C-L4, CLINUX-L3, CGNU-L3 `opening`, `closing`                              | layout   |
| `split_statements`               | `SplitStatements`             | C-L1, CLINUX-L2 `several_statements`, `condition_and_statement`            | layout   |
| `close_token_gap`                | `CloseTokenGap`               | CLINUX-L4 (3 `token_gap` checks)                                           | layout   |
| `column_one`                     | `ColumnOne`                   | CGNU-F2 `name_column`, `brace_column`, CGNU-V2 `braces`, CGNU-L1 `opener`  | layout   |
| `separate_functions`             | `SeparateFunctions`           | C-G2 `between_functions`, CLINUX-G2 `between_functions`                    | layout   |
| `blank_after_declarations`       | `BlankAfterDeclarations`      | C-L6 `after_declarations`                                                  | layout   |
| `insert_function_comment`        | `InsertFunctionComment`       | CGNU-F3 `missing` (unsafe)                                                 | comments |
| `insert_variable_comment`        | `InsertVariableComment`       | CGNU-G6 `missing` (unsafe)                                                 | comments |
| `insert_file_header`             | `InsertFileHeader`            | CGNU-G3 `missing` (unsafe)                                                 | comments |
| `comment_conditional`            | `CommentConditional`          | CGNU-G7 `endif`, `else` (unsafe)                                           | comments |
| `insert_kernel_doc`              | `InsertKernelDoc`             | CLINUX-F6 `exported` (unsafe)                                              | comments |
| `insert_epitech_header`          | `InsertEpitechHeader`         | C-G1 `c_header`, `makefile_header` (unsafe; C and Make)                    | comments |
| `comment_conditional`            | `CommentConditional`          | CLINUX-H2 `endif_comment`, CGNU-G7 `sense` (unsafe, review item fixes)     | comments |
| `comment_sentences`              | `CommentSentences`            | CGNU-G5 `two_spaces`, `capital_letter` (unsafe, review item fixes)         | comments |
| `void_parameter_list`            | `VoidParameterList`           | C-F6 `empty_list` (unsafe)                                                 | tokens   |
| `split_declaration`              | `SplitDeclaration`            | C-L5 `one_per_statement`, CGNU-L7 `spanning`, CLINUX-L5 (unsafe)           | tokens   |
| `fix_braces`                     | `FixBraces`                   | CLINUX-C2 (3 checks), CGNU-C1 `nested_if_else` (unsafe)                    | tokens   |
| `prototype_form`                 | `PrototypeForm`               | CLINUX-F5 `extern`, `parameter_names` (unsafe)                             | tokens   |
| `kernel_alloc`                   | `KernelAlloc`                 | CLINUX-A1 `cast`, `structure_name`, `array` (unsafe, review item; §5.7)    | tokens   |
| `macro_body`                     | `MacroBody`                   | CLINUX-H1 `constant_parentheses`, `parameter_parentheses`, `multiple_...`  | tokens   |
| `insert_include_guard`           | `InsertIncludeGuard`          | C-H2 `guard`, `language_extensions` `pragma_once` (unsafe)                 | tokens   |
| `rename_identifier`              | `RenameIdentifier`            | C-F2, C-V1, CGNU-V8, CLINUX-V2 naming checks (unsafe; section 5.3)         | rename   |
| `join_continued_lines`           | `JoinContinuedLines`          | C-G6 `backslash_end`, C-H3 `single_line` (safe with `splice_only`; §5.4)   | text     |
| `break_before_operator`          | `BreakBeforeOperator`         | CGNU-L5 `break_before_operator` (section 5.4)                              | layout   |
| `join_else_if`                   | `JoinElseIf`                  | CGNU-C1 `else_if` (section 5.4)                                            | layout   |
| `reflow_block_comment`           | `ReflowBlockComment`          | CLINUX-F6 `multi_line` (unsafe; section 5.4)                               | comments |
| `remove_modeline`                | `RemoveModeline`              | CLINUX-G4 `emacs_mode`, `emacs_variables`, `vim_modeline` (unsafe; §5.4)   | comments |
| `header_file_name`               | `HeaderFileName`              | CGNU-G3 `file_name` (unsafe; section 5.4)                                  | comments |
| `replace_escape_e`               | `ReplaceEscapeE`              | `language_extensions` `escape_e` (safe with `same_literal_values`; §5.5)   | tokens   |
| `bool_literals`                  | `BoolLiterals`                | CLINUX-V5 `integer_value`, `double_negation` (unsafe; sections 5.5, 5.7)   | tokens   |
| `split_comma_statement`          | `SplitCommaStatement`         | CLINUX-L2 `comma_statements` (unsafe; section 5.5)                         | tokens   |
| `kernel_macros`                  | `KernelMacros`                | CLINUX-A2 `array_size` (unsafe, review item fix; section 5.5)              | tokens   |
| `add_static`                     | `AddStatic`                   | C-A4 `should_be_static` (unsafe, review item fix; section 5.5)             | tokens   |
| `add_const`                      | `AddConst`                    | C-A1 `const_candidate` (unsafe, review item fix; section 5.5)              | tokens   |
| `move_export`                    | `MoveExport`                  | CLINUX-G3 `export` (unsafe; section 5.5)                                   | stmts    |
| `hoist_condition_assignment`     | `HoistConditionAssignment`    | C-L1 `assignment_in_condition`, CGNU-C2 `assignment` (unsafe; §5.5)        | stmts    |
| `hoist_declaration`              | `HoistDeclaration`            | C-L5 `beginning_of_function` (unsafe; section 5.5)                         | stmts    |
| `place_form_feed`                | `PlaceFormFeed`               | CGNU-G2 `alone_on_line`, `inside_function` (section 5.6)                   | text     |
| `ternary_to_if`                  | `TernaryToIf`                 | C-C2 `unused_value` (unsafe; section 5.6)                                  | stmts    |
| `logic_to_if`                    | `LogicToIf`                   | C-L1 `logic_statement` (unsafe; section 5.6)                               | stmts    |
| `split_assignments`              | `SplitAssignments`            | C-L1, CLINUX-L2 `several_assignments` (unsafe; section 5.6)                | stmts    |
| `move_declaration_up`            | `MoveDeclarationUp`           | CGNU-G8 `after_definition`, CGNU-L6 `extern`, `prototype` (unsafe; §5.6)   | stmts    |
| `split_record_declaration`       | `SplitRecordDeclaration`      | CGNU-V6 `combined` (unsafe; section 5.6)                                   | stmts    |
| `move_body_comment`              | `MoveBodyComment`             | C-F8 `comment_in_body` (unsafe; section 5.6)                               | comments |
| `standard_keyword`               | `StandardKeyword`             | `language_extensions` `keyword` (unsafe; section 5.7)                      | tokens   |
| `define_to_enum`                 | `DefineToEnum`                | CGNU-H1 `define` (unsafe, review item fix; section 5.7)                    | tokens   |
| `explicit_int`                   | `ExplicitInt`                 | CGNU-V3 `implicit_int` (unsafe; section 5.7)                               | tokens   |
| `gnu_message_text`               | `GnuMessageText`              | CGNU-A10 `final_period`, CGNU-A16 `grave_accent` (unsafe, review; §5.7)    | tokens   |
| `include_instead_of_declaration` | `IncludeInsteadOfDeclaration` | CGNU-A14 `own_declaration` (unsafe; section 5.7)                           | tokens   |
| `warn_once`                      | `WarnOnce`                    | CLINUX-A3 `warn_on_once` (unsafe, review item fix; section 5.7)            | tokens   |
| `join_string`                    | `JoinString`                  | CLINUX-F1 `split_string` (unsafe, review item fix; section 5.7)            | tokens   |
| `split_asm_template`             | `SplitAsmTemplate`            | CLINUX-G5 `one_instruction_per_string` (unsafe; section 5.7)               | tokens   |

Fixers locate their target from the diagnostic: the line (`FixContext.line`), the token at the diagnostic column
(`base.py:token_at`), or the syntax node starting there. `FixSpacing` reads the spacing class from
`diagnostic.data["value"]` and the whitespace to write from `layout.py:SPACING_RULES` (before and after the token;
None leaves a side alone). `space_before_paren` (CGNU-L4 `parenthesis`) writes one space before the opening bracket of
a call or a function declarator, the opposite of `call_paren`; `operator_break` has no entry and is not fixed.
Blank-line and indentation fixers read the limit from `data["limit"]` or the check parameters, and the width of a
level from `FixContext.indent`: `indent_with_spaces` expands a tab to the next stop of `IndentStyle.tab_width`
(`indent_unit` for Epitech), `place_braces` indents a moved body one `IndentStyle.step` deeper than its owner, and
`round_indentation` falls back on `IndentStyle.unit`. `indent_with_spaces` and `indent_with_tabs` share
`text.py:LeadingLayoutFixer`, which fixes a line inside a block comment too: its `proof` runs `comment_layout_only`
when the line starts inside a multi-line token, which refuses a string continuation line.

Plan 28 fixes (V-01 to V-06), all `fix = safe` and proven by `whitespace_only`:

- `split_statements`: a line break before the second statement of a line, at the indentation of the first statement
  of the line, or before the statement of a header or of `else`, one `IndentStyle.step` deeper than the header; an
  `else` after `;` goes to its own line too. Refused: a comment or a splice between, a directive, an unparsed region, a
  statement after a `case` or goto label, a compound body, a statement on the line of the `{` of its block.
- `reindent_line`: the leading whitespace of a statement line set to its level, from `_Layout` with the bound `unit`,
  `brace_levels` and `split_heads`, or from `_TabLayout` with `tab_width`. Refused: a range result (`switch` labels),
  a continuation line, a goto label (tabs), a tab in a space indentation.
- `indent_with_tabs`: the leading whitespace rewritten as tabs then fewer than `tab_width` spaces of the same visual
  width. Refused: a continuation line aligned right after an open `(` of its statement (`_aligned_on_parenthesis`).
- `close_token_gap`: the whitespace removed on each side whose `before` or `after` parameter is `none`
  (`set_gap_before`, `set_gap_after`). A gap at a line start or end, or before a comment, is not reported.
- `place_braces`: with `open_line = own`, the bracket of a block alone at `IndentStyle.brace(base)` and its body at
  `body(base)`; with `cuddle = false`, the keyword after `}` on the next line at `base`; with tabs, a `case` label
  after `{` at the level of the `switch`. Refused: a needed break or join blocked by a comment, a splice or a
  directive (the whole fix); an owner indented with a tab when the ruleset indents with spaces (the new lines would
  copy it and get indentation findings no fix clears: a fuzz case of plan 31).
- `column_one`: a line break before the function name; the function bracket and the record brackets alone in column
  one (`_alone`, the edits of `place_braces`, which merge); an opener indented to `_Layout.expected` (or
  `_TabLayout`). Refused: a K&R or nested declarator, something else than specifiers and stars before the name, a
  comment in the way.

`layout.py:_gap` tells whether a break is needed before or after a token (`starts_line`, `ends_line`) and builds it
(`_break_edit`); `_all_needed` returns no edit when a needed break or join (`_join_gap`) cannot be made, so a layout
fix is never partial. `split_statements` tells its two checks apart by `pattern.fields` (`body_on_header_line`), and
leaves a split that makes a function too long to the regression check (section 6.3).

### 5.1 Documentation templates

`sources/fixers/comments.py:CommentTemplate` is the base of the fixers that insert a documentation template for a rule
that finds a comment missing (all `fix = unsafe`). The parts the code decides are filled in, and short "Describe ..."
sentences stand for the prose; they start with a capital letter and end with a period so that the sentence checks of
the ruleset (CGNU-G5) pass. `CommentTemplate.propose` applies the edits of `template` in memory and returns nothing
unless `verify.py:comments_only` holds: the significant token stream without comments is unchanged. The engine only
checks parse errors for unsafe fixes (section 6.3), so this is the proof that a template changes comments only.

| Fixer                   | Placement                                     | Filled from the code                                   |
|-------------------------|-----------------------------------------------|--------------------------------------------------------|
| `InsertFunctionComment` | Above the definition, at its indentation      | Name, parameters in upper case, `...`, non-void return |
| `InsertVariableComment` | Above the declaration, at its indentation     | Every variable of the declaration                      |
| `InsertFileHeader`      | Offset 0, then an empty line                  | File name, whether the file defines `main`             |
| `CommentConditional`    | After the last token of the `#else`/`#endif`  | Condition of the opener and its sense                  |
| `InsertKernelDoc`       | Above the exported definition                 | Name, parameters, `...`, non-void return               |
| `InsertEpitechHeader`   | Offset 0, replacing leading empty lines       | Year (clock), project root name, file name             |

Templates written for `tool.c` (CGNU-G3, CGNU-G6, CGNU-F3, CGNU-G7) and an exported kernel function (CLINUX-F6):

```text
/* tool.c -- describe what the program is for.  */
/* Describe what names and labels hold.  */
/* Describe what count_names does.
   PREFIX: describe its meaning and any unusual value.
   Return: describe the meaning of the return value.  */
#endif /* not FOO */
/**
 * set_users() - Describe what set_users does.
 * @count: Describe this argument.
 * @...: Describe the variable arguments.
 *
 * Return: Describe the return value.
 */
```

GNU comments are built by `gnu_comment`: one sentence per line, wrapped under the text of the first line within
`GNU_MAX_COLUMNS` (79, CGNU-F1), tabs counted as 8 columns. The kernel-doc template must fit in `LINUX_MAX_COLUMNS`
(80). `CommentConditional` repeats the walk of `rules/primitives/comments.py:ConditionalComments` (`#else` flips the
sense; `#endif` states the sense of the code it ends) so that the comment satisfies its `sense` check.

`InsertEpitechHeader` (C-G1 for C and H files, the Makefile header of the `make` set) writes the form of
`EPITECH_HEADER_FORMS` (`/*` `**` `*/` for C, `##` for Make) with the year of its clock (`current_year`, given to the
constructor: tests pass a fixed one), the name of the project root (`project_name(FixContext.root)`, the directory
holding `.JCCS/`; `PLACEHOLDER_PROJECT_NAME` = `project_name` for root ".") and `PLACEHOLDER_DESCRIPTION`. A new header
is followed by an empty line (as in the examples of the rules), and an empty file gets the header alone. A leading
comment holding `EPITECH_MARK` is rewritten in place by `header_fields`: a four-digit year, the line after the mark
(the project name unless it is `File description:`) and every other line are kept. Any other leading comment stays
under a new header. It overrides `propose`: it runs on Make files (no `CUnit`), its proof is `comments_only` for C and
`verify.py:make_comments_only` for Make (everything after the leading comment and empty lines, `make_leading_layout`,
is identical, comment continuation by a final backslash included), and the fixed text must match the `pattern` of the
check, so a CRLF header is not proposed until C-G6 has converted the line endings (next pass; for a Makefile the
C-G6 rule of the `make` set, plan 28 V-60).

`CommentTemplate` declares `proofs = ("comments_only",)` (and `proves_comments_only`), and `propose` refuses edits
that fail `Fixer.proof`; `InsertEpitechHeader.proof` is `make_comments_only` for a Makefile. Every fix it proposes
carries the proof (`Fix.proofs`), so `_health` accepts a batch on a language without `Verifier` when every kept fix has
one (section 6.3); a Makefile goes to `MakeVerifier` (plan 28 C11), whose `health` the unsafe header keeps.

LIMIT:     a template is refused when other code shares the line of the item, when the line would pass the column
           limit, for a directive continued over several lines, and for a kernel-doc when a `//` comment, or a
           block comment that is not alone on the lines right above the function, stands before it.
LIMIT:     `InsertFunctionComment` and `InsertVariableComment` refuse an item that starts the file: two insertions at
           offset 0 conflict and the rule ID decides (section 6.2), so the item comment would win and take the place
           of the CGNU-G3 header. The header is inserted instead, and `preceding_comment` then counts it as the
           comment of that item.
INVARIANT: `verify.py:significant_stream` reads positions in the tuple it is given, never `Token.index`, so the proofs
           of `StatementRewrite` work on slices of the tokens (`JT_FIXERS_JCCS_Movers:JT_movers_split_assignments`; 3.9.0).
INVARIANT: a template fix changes comments and layout only (`comments_only`), and is never proposed where a comment
           already precedes the item, so a second `--fix --unsafe-fixes` changes nothing.

### 5.2 Token and comment fixes (plan 28, M2)

Unsafe fixes of the vanilla rulesets that change tokens (`tokens.py`) or the text of comments (`comments.py`). Each
names its proof (`Fixer.proofs`) and overrides `Fixer.proof`, which `collect_fixes` runs on the fix alone (section
4.1); a fix whose proof fails is never proposed. The checks of CLINUX-A1, CLINUX-H2, CGNU-G5 and CGNU-G7 `sense` are
heuristic: their fixes are review item fixes.

| Fixer                | Edit                                                                                                                         | Proof                                                | Refused                                                                                                                                                      |
|----------------------|------------------------------------------------------------------------------------------------------------------------------|------------------------------------------------------|--------------------------------------------------------------------------------------------------------------------------------------------------------------|
| `VoidParameterList`  | `void` between the empty `()` of the `parameter_list` at the diagnostic                                                      | `inserted_tokens_only({void})`, same functions       | Comment or splice inside, directive, name defined as a macro of the file                                                                                     |
| `SplitDeclaration`   | Each `,` between declarators becomes `;`, end of line, indentation, specifiers and their gap                                 | `same_declarations`, same functions                  | Body in the specifiers, `typedef`, `register` with arrays or initializers, `for` header, trivia inside, not first on its line, specifiers over several lines |
| `FixBraces`          | `unnecessary`: braces of every block of the chain (or loop) removed; `all_arms`, `loop_body`, `nested_if_else`: braces added | `same_tree_modulo_braces`, no new error              | Body on its header line, trivia in the way, a statement that is not one line, a macro call, a GNU body not at its level, a line inside a multi-line token    |
| `PrototypeForm`      | `extern` and the whitespace after it removed                                                                                 | `removed_tokens_only({extern})`                      | `extern "C"`, a line break or comment after it, a declarator that is not a function                                                                          |
| `KernelAlloc`        | The cast tokens before the allocator call removed                                                                            | `removed_tokens_only` of the cast tokens             | A cast that is not an initializer, an assignment right side, a returned value or an argument; trivia                                                         |
| `MacroBody`          | `(` before the first and `)` after the last significant body token                                                           | `inserted_tokens_only({(, )})`, `wrapped_macro_body` | `#`, `##`, a string, an attribute word, a keyword but `sizeof`, `;` `{` `}` `,` `=` at depth 0, a binary operator first, an operator last                    |
| `InsertIncludeGuard` | `#ifndef A_H_`, `#define A_H_` before the first code line, `#endif /* !A_H_ */` at the end, directives one level deeper      | `added_directives_only`, correct guard, no new error | Not a header, CRLF, a partial guard, a name held by the file, a macro or another file, a late or repeated `#pragma once`, a comment before the first code    |
| `CommentConditional` | CLINUX-H2: ` /* <operand as written> */` after `#endif`; CGNU-G7 `sense`: the comment replaced by the right sense            | `comments_only`                                      | `sense` in `#elif` chains, continued directives, past 80 (Linux) or 79 (GNU) columns, a comment holding more than the condition                              |
| `CommentSentences`   | A space after the `.`, `?` or `!` of the diagnostic, or the first letter in upper case                                       | `comments_only`                                      | `SENTENCE_ABBREVIATIONS`, a single letter, a word with a period, a version number, `CODE_MARKS` in the comment                                               |

`FixBraces` reads the brace layout from `FixContext.indent`: with `brace_levels` (GNU) the brackets go alone on their
lines at `IndentStyle.brace(base)` and the body is shifted by `brace_levels` levels (a body that does not start at
`indentation(1, base)` is refused); otherwise `{` goes at the end of the header and `}` before the `else` or `while`
that follows (`} else {`). Removing braces re-indents the statement only with brace levels. `base` is the indentation
of the line of the chain head (or loop), or of the `else` of an `else` branch.

`CommentConditional` states the condition of the last `#elif` branch of a chain (`OpenConditional.branch`, plan 28
V-58): `#elif B` ... `#else /* not B */` ... `#endif /* not B */`, `#elifndef` negated, the Linux form as the branch
writes it; `sense` is not checked in a chain, so its fix is refused there. It tells its checks apart by the parameters:
`aspect = endif_comment` (Linux form: the operand of the opener as written, no sense, `LINUX_MAX_COLUMNS`),
`mode = sense` (`_sense`: the comment, without delimiters, must be the condition alone after an optional `not` or `!`,
`STATED_CONDITION`), otherwise the GNU templates.

`VoidParameterList` and `FixBraces` read the macros of the file and of the project (`tokens.py:macro_names`, the
project view of C5). `InsertIncludeGuard` (V-43) names the guard after the file (`guard_name`: `my-list.h` gives
`MY_LIST_H_`) and fixes only a header whose include guard problem is a missing `#ifndef`
(`rules/primitives/directives.py:IncludeGuard`), so its C-H2 and `pragma_once` fixes of one header are identical and
merge (section 6.2). The `#define` and the existing directives are indented by `IndentStyle.unit` spaces (C-G3); a name
another project file holds is refused through `mentioned_elsewhere` (a word search in the texts of the other C files),
and a context without a project view (`FixProject.available` False) gets no guard.

LIMIT:     `VoidParameterList` and `FixBraces` know the macros of the project files only: a lower-case macro of a
           system header is not seen (`FixBraces` still takes any upper-case name for a macro).
LIMIT:     a line pushed past the column limit by `SplitDeclaration` or `CommentSentences`, or a function made too long,
           is rejected by the regression check (section 6.3), not by the fixer.
INVARIANT: every fix of this section is unsafe and proposed only when its own proof holds on the fix alone.

### 5.3 Renames (plan 28, V-53, V-54 and C12)

`rename.py:RenameIdentifier` (`fix = unsafe`) renames a name to the case its naming check requires, at its
declaration and at every use, in its file (V-53) or in every file of the project that uses it (V-54). The new name is
the first of `snake_case`, then `upper_snake`, each without then with the suffix `_t`, that the converter of section 4.4
gives and that matches the `case.<class>` pattern of the check (`naming` diagnostics carry the class in
`data["class"]`); CLINUX-V2 `constant_macros` (a `directive` check) takes `upper_snake`. `_plan` tries the rename in the
file first (`rename_targets`); a file-scope name or a field that it refuses there is tried across the project
(`project_rename_targets`), and its edits of other files carry their path (a multi-file fix, section 4.5).

The C rename helper (C12) places every declaration of the name in the file (`declarations`, from
`rules/primitives/naming.py:declared_names`) in a scope group, and renames every identifier token of the name in the
file only when all of them resolve to declarations of one group:

| Group             | Classes                                                              | Region of a declaration                                                             | Also refused                                                                                                                          |
|-------------------|----------------------------------------------------------------------|-------------------------------------------------------------------------------------|---------------------------------------------------------------------------------------------------------------------------------------|
| `local`           | parameters, variables and constants of a function (not `extern`)     | the function (or the parameter list of a prototype), the block from the declaration | a use after `.` or `->`                                                                                                               |
| `label`           | labels                                                               | the function                                                                        | a use that does not follow `goto` or `&&`                                                                                             |
| `macro_parameter` | macro parameters                                                     | the directive                                                                       | -                                                                                                                                     |
| `field`           | fields                                                               | the file                                                                            | a header, two declarations, a use not after `.` or `->`                                                                               |
| `file`            | functions, variables, constants, typedefs, tags, enumerators, macros | the file                                                                            | a header, a use after `.` or `->`, a tag without its keyword, external linkage outside a program (`main` defined in the file), `main` |

A `file` or `field` name without a project view, a use outside every region of its declarations, a name another
project file mentions (`mentioned_elsewhere`) or uses
(`FixProject.is_used_outside`), a name in a string or a character literal of the file, next to `#` or `##` in a
directive, given to a macro that stringifies its argument, or that an identifier pasted by `##` as written starts or
ends (any name, when a `##` joins two parameters) refuses the rename; macros of the other project files are read through
`FixProject.unit`. `name_collides` refuses a new name that is a keyword, a reserved form, an identifier of the file, a
macro or typedef name of the project, mentioned by another file (file-scope names), or defined by the project (local
names, which would shadow it, CGNU-V5). It also refuses a new name whose `collision_key` (lower case, underscores
removed) is the key of another identifier of the file, or of a macro or typedef name of the project, the renamed name
excepted (plan 37, HARDEN-01): two names that differ only by case or underscores (`has_e` and `has_E`) would get the
same new name in the same pass (`JT_FIXERS_JCCS_Rename:JT_rename_case_collisions`). The addon rename fixers apply the
same rule in their own code.

V-54: `project_rename_targets` reads the unit of every C file of the project whose text holds the name as a word
(`FixProject.unit`) and checks each one as `rename_targets` checks one file: every declaration of the name in it has
the group and the class of the renamed one (a local of the same name in another file refuses), every use refers to it
(`_file_scope_uses`), and no use is a hazard (`_hazard_free`). When another file uses the name or a header declares
it, the first three rows below also apply; a name that the other files only mention in comments keeps the linkage rule
of one file (`_linkage_allowed`). It refuses:

| Refused                                                         | Why                                                         |
|-----------------------------------------------------------------|-------------------------------------------------------------|
| No `main` definition in the project (`FixProject.definitions`)  | A library: code outside the project uses its names          |
| A function or variable without exactly one definition           | A library symbol the project only declares, or two entities |
| A function or variable declared `static` in any file            | Two internal names of one spelling are two entities         |
| A field declared more than once in the project                  | `.` and `->` cannot tell the records apart                  |
| A file whose unit cannot be read, or a skipped C file           | Its uses cannot be listed                                   |
| A mention by a file outside the C index (`mentioned_outside`)   | Its uses cannot be listed                                   |

`mentioned_outside(context, names)` looks for the names as words in the project files of another language than C
(C++ through a shared header, a Makefile, after `-D` or `-U` too) and in the source files under an absolute
`FixContext.root` (`SOURCE_SUFFIXES`: C, C++, assembly) that the project view does not hold or skipped (excluded,
ignored by git, larger than `UNSEEN_MAX_SIZE` or unreadable: a mention). `name_collides` applies it to the new name of a
file-scope name or a field, and `rename_targets` to the old one. Files without a language (documents) never count.

Proof: `consistent_rename` on the fix alone, and no new parse error (the renamed typedef name mapped in the type names),
in each edited file. In the file of the diagnostic the rename is planned again (`_plan`); in another file, the old and
new names are read in the unit of the file of the diagnostic (`FixProject.unit`, `_names`). A longer name that passes a
column or line limit is rejected by the regression check (section 6.3).

LIMIT:     a name declared by a system header is not known: a static function renamed to the name of a library
           function (`Puts` to `puts`) is not refused when the file does not use that name.
LIMIT:     a name built by a `##` whose operands are both parameters refuses every rename but macro parameters.
LIMIT:     a field of a system record with the same name as a project field is not seen: `s.posX` on a record of a
           system header would be renamed with the project field.
LIMIT:     `mentioned_outside` walks the project root at each call (no cache): a few calls per proposed rename of a
           file-scope name, cheap on a project, slower under a root that holds large trees of sources.
LIMIT:     renames whose edits overlap in one file are applied one per pass (section 6.4; those that do not overlap go
           together since plan 30); `fix_project_interactive` stops at `MAX_PASSES` and asks about one fix at a time.
INVARIANT: a rename changes identifier tokens only, every use of the old name in each file it edits
           (`consistent_rename`).

### 5.4 Layout, line and comment fixes (plan 28, M4)

| Fixer                  | Edit                                                                                                         | Proof                                | Refused                                                                                                    |
|------------------------|--------------------------------------------------------------------------------------------------------------|--------------------------------------|------------------------------------------------------------------------------------------------------------|
| `JoinContinuedLines`   | The run of spaces, tabs and splices around a splice: one space when it holds whitespace, else nothing        | `splice_only` (safe with proof)      | A backslash that is not a `LINE_SPLICE` token (string, comment), a splice inside a token                   |
| `BreakBeforeOperator`  | The gap before the operator and its trailing whitespace removed, `<operator> ` inserted before the next code | `whitespace_only`                    | A comment or splice around the break, a directive, a string or char operand, no code before it on its line |
| `JoinElseIf`           | `else` and `if` joined by one space; the later lines of the nested `if` shifted left by the columns it moved | `whitespace_only`                    | A comment between, a nested `if` left of the `else`, a tab, a directive, a splice, a multi-line token      |
| `PlaceBraces.fallback` | `}` joined to its `else` or `while` across a `//` comment, the comment appended to the keyword's line        | `comments_only`, `token_permutation` | Another token or comment between, a comment, splice or directive on the keyword's line                     |
| `ReflowBlockComment`   | The comment rewritten: `/*` (or `/**`), ` * <text>` per line, ` */`, at its indentation                      | `comments_only`                      | Code on its lines, a banner (`/***`), `ASCII_ART`, a line past 80 columns                                  |
| `RemoveModeline`       | The comment and its lines, or the modeline lines inside it, or the text after `/*` / before `*/`             | `comments_only`                      | A modeline outside a comment, sharing its line with other text, an emacs block without `End:`              |
| `HeaderFileName`       | `name.c -- ` written after the opener of the first comment, or the leading `other.c` replaced                | `comments_only`                      | An empty comment, a header of several lines whose first line would pass 79 columns                         |
| `InsertKernelDoc`      | A `/* */` comment right above the exported function becomes `/** name() - <text> */` or the multi-line form  | `comments_only`                      | A `//` comment, a comment not alone on its lines or not on the line above, ASCII art, past 80 columns      |

`JoinContinuedLines` joins the splice of the diagnostic line (C-G6, located on the backslash) or every splice of the
directive the diagnostic starts (C-H3, located on the `#`); identical edits of the two checks merge (section 6.2). A
splice with no whitespace around it is joined only when the tokens on its two sides stay two tokens once glued
(`tokenize(before + after)`), so `in\` then `t` is refused. A joined line past C-F3 is rejected by the regression
check. `block_comment_lines` (shared by `ReflowBlockComment` and `InsertKernelDoc`) gives the opener and the text lines
of a comment: the indentation and the leading `*` of the lines after the first are dropped, empty first and last lines
too. `RemoveModeline` finds the modeline line with the `pattern` of its check (`text_regex`), and an emacs block from
`Local Variables:` to `End:` (`EMACS_VARIABLES_START`, `EMACS_VARIABLES_END`). `PlaceBraces.fallback` is the C4
fallback of C-L4 and CLINUX-L3 `closing` (V-57): plain `--fix` still refuses the whole brace fix.

LIMIT:     `JoinElseIf` refuses a tab in the indentation it shifts, since `IndentStyle.tab_width` of GNU is its unit;
           lines inside a block comment of the nested statement are refused rather than re-indented.
LIMIT:     `RemoveModeline` handles a block comment and one `//` comment; an emacs block written as several `//`
           comments is refused.
INVARIANT: `JoinContinuedLines`, `BreakBeforeOperator` and `JoinElseIf` are safe: the verifier proves them
           (`splice_only` is accepted by `CVerifier.same_program` as a stream proof).

### 5.5 Token and statement fixes (plan 28, M4)

The fixes of M4 that change tokens (`tokens.py`) or move statements (`statements.py`). All but `ReplaceEscapeE` are
unsafe; each proves its own edit (section 4.1). The `health` proof is `tokens.py:healthy`: both texts parsed alike
(`proof_units`) and `syntax_health` on them.

| Fixer                      | Edit                                                                                                                                                    | Proof                                              | Refused                                                                                                                           |
|----------------------------|---------------------------------------------------------------------------------------------------------------------------------------------------------|----------------------------------------------------|-----------------------------------------------------------------------------------------------------------------------------------|
| `ReplaceEscapeE`           | Every `\e` of the literal at the diagnostic written `\x1B`, or `\033` before a hex digit                                                                | `same_literal_values` (safe with proof)            | A literal continued by a splice                                                                                                   |
| `BoolLiterals`             | The `0` or `1` at the diagnostic replaced by `false` or `true`                                                                                          | `replaced_tokens_only`, `health`                   | A directive, `true` and `false` unknown (not used, not project macros, `BOOL_HEADERS` not reached)                                |
| `SplitCommaStatement`      | Each `,` between the operands (nested comma expressions flattened) becomes `;`, a line break, indent                                                    | `replaced_tokens_only({, ;})`, `health`            | A statement outside a block or not first on its line, trivia inside                                                               |
| `KernelMacros`             | `sizeof(a) / sizeof(a[0])` (or `/ sizeof(*a)`) replaced by `ARRAY_SIZE(a)`                                                                              | `health`                                           | Not one array declaration visible (`visible_declarators`), a parameter, ARRAY_SIZE unknown (`ARRAY_SIZE_HEADERS`), trivia         |
| `KernelAlloc` (structure)  | The type of `sizeof(struct s)` in the first argument replaced by `*p`                                                                                   | `health`                                           | A call that is not the initializer of `p` or the right side of `p =`, `p` not a `struct s *` declared once, a body in the type    |
| `PrototypeForm` (names)    | The name of the single definition (file or `FixProject.definitions`) inserted after the type                                                            | `inserted_tokens_only({name})`, same types         | Several or no definitions, other types, an array or function pointer, a macro or type name, a name already in the prototype       |
| `AddStatic`                | `static ` before every file-scope declaration of the name in its file                                                                                   | `inserted_tokens_only({static})`, `health`         | No project view, `main`, `exempt`, a use or mention in another file, a name in a literal, `extern`, an attribute, two declarators |
| `AddConst`                 | ` const` after the type words of the parameter, in the definition and every prototype of the project (other files: a multi-file fix, C6)                | `inserted_tokens_only({const})`, `health`          | Two stars or none, a `static` function another file declares, another file's definition, a use that is not a call, another type   |
| `MacroBody` (parameters)   | `(` `)` around each use of the parameter that the check reports                                                                                         | `inserted_tokens_only`, `parenthesized_parameters` | A type or declared-name use (`_type_use`), a reported use next to `#` or `##` or before `(`                                       |
| `MacroBody` (statements)   | `do { ` before the body, `; } while (0)` after it (`;` only when missing)                                                                               | `inserted_tokens_only`, `do_while_body`            | A declaration, `break`, `continue`, `case`, an attribute, a use that is not a whole statement in a function, in any C file        |
| `MoveExport`               | The export line moved after the line of the function's `}` (`move_lines`)                                                                               | `token_permutation` (or layout only), `health`     | `#if` around the export or the function, a comment on its line, two definitions, a function already followed by its export        |
| `HoistConditionAssignment` | `x = value;` inserted before the `if` line; the assignment and its parentheses replaced by `x`                                                          | `health`                                           | Not `=`, not a name, after `&&` `\|\|` or as a right operand, an `else if`, an `if` outside a block, a multi-line assignment      |
| `HoistDeclaration`         | `type declarator;` inserted after the last opening declaration (or after `{` with a blank line); the declaration replaced by `name = value;` or removed | `hoisted_declaration`, `health`                    | `const`, `static`, `extern`, a list initializer, a VLA, a shadowed name, `goto` or a label, a `switch` around it, trivia          |

`move_lines(context, first, last, destination, drop, *, indent, suffix)` is the statement mover (C9): it moves whole
lines before a destination line and removes the lines of `drop` next to them (a blank line that would be left double,
so that C-L6 and CLINUX-G2 keep holding). With `indent`, the leading whitespace of the first moved line is replaced by
it on every moved line (refused when a line is less indented than the first); `suffix` is written after the moved
lines (an end of line for a blank line). A move over other lines is an insertion and a removal, so that it does not
overlap the fixes between them; a move next to the removed lines is one edit. `MoveExport` drops the blank line on the
side the export leaves when it had one on each side. `HoistDeclaration.proof` (`hoisted_declaration`) rebuilds the
expected stream from the tokens of the original (the specifiers and declarator after the anchor, `name = value ;` in
place) and compares it with the fixed text.

C10: `analysis/directives.py:MacroDefinition` gives the significant tokens of a body (`code`), the parameter tokens
(`parameter_tokens`) and the uses of the parameters in the body (`parameter_uses`); `verify.py:macros_named` re-lexes a
text and `_rewritten_macro` compares the macros of one name before and after: same parameters, each body unchanged or
rewritten as the proof expects, at least one rewritten. `MacroBody` reads the aspect of its check (`aspect`; none:
`constant_parentheses`).

LIMIT:     `BoolLiterals` and `KernelMacros` follow includes through project headers only: a system header that
           includes `<stdbool.h>` is not seen, and such a file is left alone.
LIMIT:     `MacroBody` reads the uses of a macro in the project files only, not in files outside the project.
INVARIANT: `ReplaceEscapeE` is safe: `CVerifier.same_program` accepts `same_literal_values` as a stream proof.

### 5.6 Statement and comment movers (plan 28, M6)

The fixes of M6 that rewrite or move statements, declarations and comments with the statement mover (C9). All but
`PlaceFormFeed` are unsafe and prove their own edit (section 4.1); `health` is `tokens.py:healthy`.

| Fixer                    | Edit                                                                                                                                                                              | Proof                                                     | Refused                                                                                                                                            |
|--------------------------|-----------------------------------------------------------------------------------------------------------------------------------------------------------------------------------|-----------------------------------------------------------|----------------------------------------------------------------------------------------------------------------------------------------------------|
| `PlaceFormFeed`          | `alone_on_line`: the line split around the `\f`, spaces and tabs around it removed; `inside_function`: the `\f` removed, a line of layout emptied or deleted                      | `whitespace_only` (safe)                                  | A `\f` in a literal, a comment or a directive, two on a line, a splice, a line starting inside a token, `alone_on_line` in a function              |
| `TernaryToIf`            | `c ? a() : b();` replaced by `if (c)`, `a();`, `else`, `b();`; a literal arm left out (`if (!(c))` for the first)                                                                 | `rewritten_statement`, `health`                           | A nested ternary, a comma expression, two literal arms, a statement that is not alone on one line of a block                                       |
| `LogicToIf`              | `a && b();` replaced by `if (a)`, `b();`; `\|\|` by `if (!(a))`                                                                                                                   | `rewritten_statement`, `health`                           | A chain of logical operators, a statement that is not alone on one line of a block                                                                 |
| `SplitAssignments`       | `a = b = v;` replaced by `b = v;` then `a = b;`, from the right                                                                                                                   | `rewritten_statement`, `health`                           | Not `=`, not plain names, a repeated name, a value that assigns or increments, types that differ (`object_type`), `volatile`, `_Atomic`            |
| `MoveDeclarationUp`      | The declaration lines moved before the comment of the first function definition (`leading_comment_line`), unindented, after a declaration ending there or with a blank line after | `token_permutation`, `health`                             | An initializer, `typedef`, `static` in a function, a comment above or on its lines, a directive or a type of its own declared between, a collision |
| `SplitRecordDeclaration` | The words before the tag removed; `;`, a line break and `<words> struct tag <declarators>;` written after the `}`                                                                 | `split_record`, `health`                                  | An anonymous record, a token between `struct` and the tag, trivia outside the body, declarators off the line of the `;`                            |
| `MoveBodyComment`        | The comment lines moved right above the first line of the function, unindented                                                                                                    | `comments_only`, `token_permutation(comment_layout_only)` | Code before or after it on its lines, a directive, `CODE_MARKS` in its text, a line less indented than its first                                   |

`StatementRewrite` (`statements.py`) is the base of `TernaryToIf`, `LogicToIf` and `SplitAssignments`: its subclass
gives the statement and the pieces of its replacement (nodes, written as their source text, and fixed text), `propose`
writes them over the statement, and `proof` (`rewritten_statement`) compares the fixed stream with the original one
whose statement tokens are replaced by the tokens of the pieces, so that every operand keeps its tokens.
`lone_statement` is the shared condition: a statement of a block, ending with `;`, alone on one line without comment,
splice or directive (`whole_lines`). `SplitAssignments.object_type` reads the single declaration in sight of a name
(`visible_declarators`) and returns its type words without storage classes and its declarator without the name.
`MoveDeclarationUp` and `MoveBodyComment` choose the blank line removed with the moved lines by `removal_drop`: one of
two blank lines around them, or the blank line left right after the `{` or right before the `}` of the body.
`SplitRecordDeclaration.proof` (`split_record`) rebuilds the expected stream (the record, `;`, the words, the tag, the
declarators and `;`) like `HoistDeclaration.proof`.

LIMIT:     `MoveDeclarationUp` refuses a declaration that uses a type, tag or enumeration constant declared between the
           first function and the declaration, and any directive there, rather than moving those first.
LIMIT:     `MoveBodyComment` takes a comment holding `;`, brackets, `==`, `->`, `&&` or a call for commented-out code
           (`comments.py:CODE_MARKS`), so prose with such marks stays.
INVARIANT: `PlaceFormFeed` is safe: a form feed is a whitespace token, so the verifier proves it (`whitespace_only`).

### 5.7 Token rewrites (plan 28, M6)

The token rewrites of M6 in `tokens.py`. All are unsafe and prove their own edit (section 4.1); `health` is
`tokens.py:healthy`. The checks of a heuristic rule or with `detection = heuristic` get review item fixes.

| Fixer                              | Edit                                                                                                              | Proof                                              | Refused                                                                                                                                                                                                                 |
|------------------------------------|-------------------------------------------------------------------------------------------------------------------|----------------------------------------------------|-------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------|
| `KernelAlloc` (`array`)            | `kzalloc(n * sizeof(*p), g)` written `kzalloc_objs(*p, n, g)`; `kmalloc` gives `kmalloc_objs`                     | `health`                                           | Not two factors, a `sizeof` of a type name or of anything but a name, `*`, member or element chain, another allocator, not two arguments, trivia inside                                                                 |
| `BoolLiterals` (`double_negation`) | `!!` removed before a value given to a bool (initializer, assignment, bool return)                                | `removed_tokens_only({"!"})`, `health`             | A target that is not a plain bool (`type_names` of the check), a pointer or array, a name declared more than once, trivia between `!!` and the operand                                                                  |
| `StandardKeyword`                  | `__inline__` to `inline`, `__restrict` to `restrict`, `__const` to `const`... (`KEYWORD_ALIASES`)                 | `alias_tokens`                                     | `__alignof__` before anything but a type keyword, a token in a directive, a standard keyword that is a macro of the project                                                                                             |
| `DefineToEnum`                     | `#define N v` written `enum { N = v };`, sign kept, parentheses dropped, comment kept                             | `health`                                           | A suffix, a value beyond `INT_MAX`, the name in another directive or defined twice in the project, a conditional block other than the guard, a header without guard or `#pragma once`, `__ASSEMBLY__`, braces, a splice |
| `ExplicitInt`                      | ` int` after the last specifier, `int` and a line break before a GNU function name, or `int `                     | `inserted_tokens_only({"int"})`, `health`          | A specifier that is not a keyword, a macro name, a declaration without specifier of a function (`FOO (x);`), an unparsed region (K&R)                                                                                   |
| `GnuMessageText`                   | The `.` at the diagnostic removed, or the `` ` `` written `'`                                                     | `one_literal_changed`, `health`                    | Another character, a string with a splice or in a directive                                                                                                                                                             |
| `IncludeInsteadOfDeclaration`      | The declaration lines replaced by `#include <h>` (`SYSTEM_HEADERS`), or deleted when an earlier include names `h` | `health`                                           | A name not in the table, `()`, several declarators, a conditional block other than the guard, other code or a comment on its lines, a definition in the project, a later feature test macro                             |
| `WarnOnce`                         | `WARN_ON` to `WARN_ON_ONCE`, `WARN` to `WARN_ONCE`                                                                | `replaced_tokens_only`, `health`                   | Not followed by `(`, a project macro whose `_ONCE` form is not one                                                                                                                                                      |
| `JoinString`                       | The pieces of a string literal on several lines written as one literal                                            | `same_concatenated_literals`, `health`             | Trivia or a macro between the pieces, different prefixes, a trigraph, an escape the next piece extends (the joined value must decode to the same values)                                                                |
| `SplitAsmTemplate`                 | The template written one instruction per string, `\n\t` after each but the last, aligned under the first string   | `same_concatenated_literals(asm_layout)`, `health` | `;`, a prefix, trivia or a macro between pieces, a piece that does not end with `\n` but the last, a trailing `\n`, an empty instruction, a tab before the first string                                                 |

`guard_depth` and `conditional_depth` tell the include guard from the conditional blocks a definition or a
declaration lies in; `project_units` gives the units of every C file of the project (the file first). `SplitAsmTemplate`
reads the templates with `rules/primitives/constructs.py:_asm_templates` and proposes its fix on the first string the
check reports only, so that the diagnostics of one template give one fix.

Since 3.9.0 the C parser reads a type name as a macro argument (plan 36, POLISH-08), so `KernelMacros` fixes CLINUX-A2
`sizeof_field` (V-27: `sizeof(((struct s *)0)->f)` becomes `sizeof_field(struct s, f)` when `<linux/stddef.h>` or a
use makes the macro known) and `KernelAlloc` takes a `sizeof` of a type name (`kzalloc(n * sizeof(struct s), g)`
becomes `kzalloc_objs(struct s, n, g)`); both stay proved by `health`.
LIMIT:     `DefineToEnum` detects a header shared with assembly by `__ASSEMBLY__` or `__ASSEMBLER__` in the file only;
           an assembly file that includes the header is not a C file of the project and is not seen.
LIMIT:     `JoinString` is rejected by the regression check (plan 28, C3) when the joined line passes the CLINUX-F1
           column limit, which is the usual case for a user-visible message.

## 6. Pipeline details

### 6.1 Collection

`sources/fixers/engine.py:collect_fixes` skips diagnostics whose applicability is not in `FixOptions.applicability`
(`safe` by default), kinds without a fixer, and files that `verify.py:fixable_file` refuses (skipped, binary, invalid
UTF-8). A review item whose check declares a fix (a heuristic check with `fix = safe` or `unsafe`) is collected like a
finding, with the same applicability; manual review items never declare one. The applied fix counts in
`FileFixResult.applied`, so it appears in the `Fixed: N fix(es)` line like any other fix. Each `FixContext` gets the
style of `indent_styles(plan)` for the file's language; the proof and fallback hooks run here (section 4.1).
`FixContext.parameters` holds the bound check parameters plus `RENAME_PUBLIC_PARAMETER` (`rename_public`), the value
of `ActivePlan.rename_public` (`[jccs] rename_public`, plan 37 HARDEN-02): every fixer receives it, and the renaming
fixers rename a public name only when it is true. In the C `RenameIdentifier`, `renames_public(context)` lifts the
"library" refusals of section 5.3: `_linkage_allowed` accepts a non-`static` function or global of a file without
`main`, and `project_rename_targets` accepts a name that a header declares or other files use in a project without
`main`; the other conditions stay (one definition, no `static` twin, no mention outside the C index, no hazard).

`FixOptions.changed_lines` (`--fix --changed-lines`, plan 37 HARDEN-03) maps each file to the lines a fix may edit
(None: every line of a new file); a file left out gets no fix. `_collect` keeps a fix only when its diagnostic has a
line in that set (`diagnostic_lines`) and every edit stays in it, in the file of the diagnostic (`edit_lines`; a fix
with edits in other files is dropped). `run_fixes` and `session.py:compute_fixes` then make one pass
(`max_passes = max_multi_file_passes = 1`), as the line numbers belong to the text before the fixes.

### 6.2 Conflicts

`sources/fixers/conflicts.py:resolve_conflicts` sorts fixes by `priority` (applicability, rule ID, first offset,
check, kind) and keeps a fix when none of its edits conflicts with an edit already kept:

- identical edits do not conflict (merged);
- two different insertions at the same offset conflict (the second would glue its text to the first; it waits for
  the next pass);
- an insertion inside or at the edge of a replaced range conflicts;
- overlapping ranges conflict.

A dropped fix is dropped whole and comes back in the next pass if its diagnostic remains. `apply_edits` applies the
kept edits in order. A multi-file fix conflicts when one of its edits conflicts in any of its files (section 4.5);
`resolve_conflicts(fixes, path)` returns the edits of `path` in `Resolution.edits` (default: the file of the first
fix) and those of every file in `Resolution.files`.

### 6.3 Verification

`sources/fixers/engine.py:fix_file` verifies the result of a file against a one-file project parsed with the
typedef names, the `LanguageRegistry`, the `[files]` entries and the checked languages of the whole project
(`_single_file`, `build_project_context(extra_type_names=..., languages=..., addon_settings=..., file_kinds=...,
checked=...)`, read from `ProjectContext.file_kinds` and `ProjectContext.checked`): a `.h` file that the project maps
to another language (`[files] *.h = cpp:header`, `[jccs] languages = cpp`) keeps that language when it is verified.
`engine.py:_health` asks the frontend of the file's language, configured with its `[addon:<name>]` values
(`ProjectContext.frontend`), for its `Verifier` (`LanguageFrontend.verifier`, `languages.md` §4.1) and compares the
units of `ProjectContext.language_unit(path)` before and after:

| Language       | Verifier                                                                 | Result                                                                                                                                        |
|----------------|--------------------------------------------------------------------------|-----------------------------------------------------------------------------------------------------------------------------------------------|
| `c`            | `CVerifier`                                                              | Steps 1 and 2 below                                                                                                                           |
| `make`         | `MakeVerifier` (plan 28 C11, `languages.md`)                             | Safe fixes: `make_stream` unchanged (CRLF, blank lines, comment trailing spaces may change); unsafe: no new error                             |
| `""` (`other`) | -                                                                        | No structural check; step 3 only                                                                                                              |
| addon language | the frontend's `verifier()`, often `TokenVerifier` (`languages.md` §4.1) | Steps 1 and 2 with its rules; a frontend that raises on the fixed file rejects the batch (`the <language> frontend raised on the fixed file`) |

1. Safe fixes: `Verifier.same_program`. For C, the significant token stream is unchanged
   (`verify.py:whitespace_only`). Whitespace and newlines are ignored, comments are compared without trailing spaces
   and line-ending style, and inside directives the presence of a space before a token is kept (`#define F(x)`
   differs from `#define F (x)`); the stream proofs of the fixes of the batch normalise it further (section 4.1);
   then step 2.
2. Safe fixes after step 1: covered by `same_program` (for C, `verify.py:syntax_health`: parse error regions do not
   increase and the function count is unchanged). A batch with an `unsafe` fix (`--unsafe-fixes`, plan 07 FIX-08)
   first runs step 1 on its safe fixes alone, applied as one sub-batch to the original content
   (`engine.py:_safe_part`, plan 28 C1); when they fail, the batch is rejected and the retry below rejects the safe
   fix that fails alone while the rest of the batch goes on. The whole batch then checks `Verifier.health` only: the
   error count does not increase. The item count may change, since an unsafe fix may split or add items
   (`python:split_imports` turns one import into two).
3. The whole plan runs once on the fixed file (`_rule_counts`, plan 28 C3; `_regression`). For each rule with an
   applied fix, its count of findings and of review items with a fix decreases. No other rule may get more findings
   that no fix of the run clears: for each rule whose findings grew, `_unfixable` asks `collect_fixes` (at the
   applicability of the run) for the fixes of its findings before and after, and the batch is rejected when the
   unfixable ones grew (`rule <id> gets a new finding: n finding(s) before, m after`). A C-L6 blank line that pushes a
   body past C-F4 (no fix) is rejected; a JSDoc made multi-line whose new continuation lines another safe fix
   re-indents is accepted, and the next pass fixes them.

Rules of project scope are not counted on the one-file project, where a check that reads other files or the index
finds nothing (CPPCORE-SF12 `form`, CPPCORE-SF5, CPPGOOGLE-H5, TSGOOGLE-S7, TSGOOGLE-K10 on a namespace import):
every fix of them was rejected with `0 finding(s) before, 0 after`. A rule is of project scope when one of its checks
needs `Layer.PROJECT` (`Primitive.required_layer`, the layer that makes `check` link the index of a language) or spans
the file set (`runner.spans_files`); `scope.py:project_scoped` decides, `scoped_rule_ids` lists them. `fix_file` builds
one `ScopedCounter` per call; `_local_plan` removes these rules from the one-file count and `_with_scope` adds them
back, counted by `ScopedCounter.compare`:

1. `substituted(content)`: the project with the fixed file replaced. When its kind and, for a C file, its lexical
   typedef names did not change (`_patched`), the project is copied with that file, its unit and its facts replaced;
   the cross-file indexes are kept when its facts did not change, else the entries of the names it declares or uses
   are rebuilt in path order (`_regrouped`). Otherwise the other `SourceFile`s are reused
   (`build_project_context(known_files=...)`) and every C file is parsed again. For each addon language of such a
   rule, when the hints of the fixed file alone did not change, the hints of the project and the facts of the other
   files (`LanguageFrontend.facts`, computed once per pass in the memo of the project, `FACTS_MEMO_KEY`) are reused
   and the index is linked from them (`ContextView.link_index(language, known)`); else the language is analysed in
   full.
2. `affected(new)`: the other files whose findings may change, the dependency digests of the result cache
   (`ProjectContext.dependency_digest` for C, `LanguageFrontend.dependency_digest` for an addon): none when the
   cross-file facts of the fixed file did not change, else the files of the languages of these rules whose digest
   changed (or raised). For C, only the candidates are hashed (`_c_candidates`, from reverse indexes built once per
   pass): the files that write a name whose declarations in the fixed file changed, the files that define a name whose
   uses changed, and the files that include it.
3. The rules run (`execute_plan`, without the internal file diagnostics) on the fixed file and the affected files of
   the new project; the counts before are those of the same files in the original project, each file run once per
   call. The merged counts are compared by `_regression` as above, so a fix whose finding moves to another file is
   rejected (`rule <id>: 1 finding(s) before, 1 after`), and `_unfixable` collects the fixes on the whole project.

The last substituted project is kept, so a batch and its retry at the same content share it. A plan without a rule of
project scope (`ScopedCounter.active` false) keeps the one-file verification only, at no cost.

Cost (generated C project, 1000 files with 13 to 18 fixes each, the whole `epitech` set, whose C-A3 and C-A4 are of
project scope; engine time of `fix_project`): safe fixes 10.0 s with the one-file count only, 11.3 s with the rules of
project scope counted on the project (+13 %); with `--unsafe-fixes` (C-A4 `add_static` and C-A3 `add_const` change the
facts of the file) 44.6 s and 44.5 s.

When the batch fails because rules got new findings, `fix_file` first looks for their cause (plan 37, HARDEN-44;
`JT_FIXERS_JCCS_Speed:JT_suspect_fix_rejected_at_once`). `_try` returns the counts of the result, and `_suspects`
groups the kept fixes by new finding of a grown rule (a finding of the batch is new unless the original had one of the
same rule on a line of the same text, so moved lines keep their findings): for a one-line finding (a line past the
column limit), the fixes whose edits touch that line; for a longer finding (a function past its line budget), the
fixes whose edits fall inside its lines; in both cases only edits whose original lines had no finding of that rule.
A fix may be in several groups. Then:

1. The fixes outside every group are tried alone (`_try`). When they fail, the suspects alone in their group become
   `RejectedFix`es with the group reason (`rule <id> gets a new finding on line <n>`), and the other fixes go to the
   retry by halves below.
2. When they pass, each group in file order, without the fixes an earlier group decided: a lone fix is rejected at
   once (the others passed without its finding, so it is the cause); a group on one line goes through `_one_each`
   (the whole group, then each fix in turn); a group inside a span goes through `_split(..., alone=False)` (halves, and
   a single fix that fails is rejected without a second try alone). These tries count only the fixed and grown rules.
3. The fixes kept (the rest and the fixes the groups accepted) are checked once with every rule (`_try` with the
   whole plan); no fix kept returns the original content with the rejected suspects. When that check fails, the run
   goes on as in step 1 when the rest fails.

If the whole batch fails otherwise, `_one_by_one` looks for the fixes that pass by halves (`_split`): a group that
passes with the fixes kept before it is kept, a group that fails is split, down to single fixes; a single fix that fails
is tried alone and becomes a `RejectedFix` with the reason when it fails alone too (otherwise it waits for the next
pass). This step counts only the fixed rules and the rules that grew (`_restricted`); the kept fixes are then checked
against the whole plan once more, and the step is repeated with the rules that grew until that check passes.

Cost (scratch projects of generated C files, `epitech` set, engine time of `fix_project`): 1000 files with 10 safe
fixes each, all accepted, 11.1 s with the rules of the fixes only, 13.2 s with the whole plan (+19 %); 300 files with
23 fixes each, one of them rejected by C-F4, 2.8 s before (the fix was applied and created the C-F4 finding), 10.5 s
now (40 s with the former one-by-one retry and the whole plan).

### 6.4 Passes

`fix_project` runs `_fix_project` inside `analysis.unit.analysis_cache` (`fix_project_interactive` too), so that a
proof and the scoped comparison of the same text share their tokens and unit (`analysis.md` §8). A single-file fix
rejected in a pass is not tried again in the later passes: `_refusal_key` (path, rule, check, kind, and for each edit
the text of its lines, the text it replaces and its replacement, offsets left out) goes into `refusals_seen`, and the
fixes of a later pass with a key already there are dropped before `fix_file` (plan 37, HARDEN-44); the fix is already
in the rejected fixes of its file. A change of an edited line gives another key.

`fix_project` analyses the contents again after each pass (`_Passes.analyse`, below) and stops when no fix is collected,
when a pass changes nothing (`converged = True`), or after `MAX_PASSES` (5), raised to `MAX_MULTI_FILE_PASSES` (20,
`FixOptions.max_multi_file_passes`) while the previous pass applied a multi-file fix. A run that stops at the limit
collects the fixes of its last analysis once more: with none left it is `converged` too (a chain of 5 passes reached its
fixpoint; a fuzz case of plan 31). `fix_project(..., progress=)` reports each step of each pass (`CheckProgress`,
`engine.md` §3.1.2: `Collecting fixes` over the files with fixable diagnostics, `Fixing` over the files and the fix
groups, `Checking` after the pass). `fix_project(..., start=(project, result))` takes the project and the run of the
check instead of analysing the contents again (`run_fixes` gives those of its report, plan 30). A pass (plan 30,
FIXSPEED-02, 03 and 06):

1. Collection (`_collect`). A multi-file fix of a fixer of `BATCH_PROOF_KINDS` (`add_const`, whose proof reads only
   the text and the unit) is proved in the file of its diagnostic only; the proofs of its other files are left for
   its group (`_Deferred`), so a fix that the pass does not apply is not proved.
2. Fixes of one file (`_fix_files`): `fix_file` per file, in path order. With `FixOptions.parallel` other than 1
   (`run_fixes` gives the `--parallel` of the check, None for auto), `pool.resolve_workers` with
   `FIX_SECONDS_PER_FILE` per file decides on the process pool; it starts by `fork` from the main thread only (so the
   fix session of `jccs ui`, which uses `forkserver` from a job thread, fixes serially). The workers inherit the plan,
   the project and the fixes (`_FIX_STATE`) and return positions in the fix list of each file, so no diagnostic is
   pickled; a dead worker makes the pass run serially.
3. Multi-file fixes on the files that no fix of one file changed, by priority: `resolve_conflicts` keeps those whose
   edits do not conflict, `_distinct` drops the copies (the same edits from two diagnostics of one name),
   `_multi_groups` groups them by the files they share (union-find over `Fix.paths`). `_prove_group` proves the
   deferred files once per (file, fixer): on the text with the edits of every fix of the group; when that fails, each
   fix alone, and a fix that fails alone is left out and proved in full from the next pass on (`eager`, which keeps
   the run going for its fallback). `fix_multi_group` verifies the group at once (`_verify_multi`), then by halves
   when it fails, as `_one_by_one` does for one file.

A fix that conflicts with one of higher priority (two renames of one name) waits for the next pass with fresh offsets.
`verify.py:reparse` and the token items of `inserted_tokens_only` keep the last texts (`lru_cache`): the proofs of the
fixes of one file share the text before. Every project of the engine keeps the units of its most recent files after
their checks ran, up to `FIX_UNIT_CACHE_BYTES` (128 MiB) estimated at `UNIT_BYTES_PER_SOURCE_BYTE` per byte of source
(`_kept`, `KEPT_UNITS_MEMO_KEY`, `analysis.md` §9.2; a count of 512 units before plan 38, MEM-05), so the proofs,
renames and counters of a pass read them without a new analysis; `scope.py` keeps the dependency digests of the original
project (`DIGESTS_MEMO_KEY`) and the hints of each of its files alone (`FILE_HINTS_MEMO_KEY`) in its memo, shared by the
counters of every file of a pass. The C++ fixers take the unit of the project view when it holds the text of the fix
(`jccs_cpp/fixers/common.py:analysed`). `rename.py` keeps, once per project memo, the C files that mention each word
(`_mentioning`) and the declared names and identifier tokens of each file by name (`_declared_in`, `_uses_in`).

Cost (plan 30, section 2: C files with 5 safe findings each and an `add_const` that also edits a header that every
file includes; engine time, one process, best of runs on a loaded machine):

| Files | Before plan 30, `--unsafe-fixes`   | Plan 30, `--unsafe-fixes` | Before, safe | Plan 30, safe, 8 workers |
|------:|-----------------------------------:|--------------------------:|-------------:|-------------------------:|
|   100 | 106.7 s, 20 passes, fixes left     |               5.1 s, 2    |       1.56 s |                        - |
|   400 | about 25 min (not measured)        |              27.4 s, 2    |       7.35 s |                        - |
|   800 | -                                  |                         - |      14.86 s |                   9.17 s |

`fix_project(..., analysis=)` and `fix_project_interactive(..., analysis=)` pass `analysis` to every
`build_project_context`, so that the files are analysed as in the check run: `analysis_of(report)` gives the languages
of its addons, the checked languages, `[files]` and the `[addon:*]` values. Without it, files of addon languages are
`other` and addon fixers never run. `sources/subcommands/check/fixing.py:run_fixes`, `jccs_api.testing.run_fix` and
`sources/addons/examples.py` pass it; `_single_file` keeps the languages, `[files]` entries, checked languages and
settings of the whole project.

`_Passes` keeps the result cache of the check (`sources/engine/incremental.py`) in memory for the run (FIXSPEED-07):
`remember` stores the facts and diagnostics of the first pass (`remember_project`, `store_results`), and each later
pass calls `load_project` and `run_with_cache` with that store, so a file whose key did not change (content, typedef
names, hints, dependency digests, `engine.md` §3.8) keeps its facts and diagnostics and is not parsed; the checks that
are never cached run on every file. The plan settings text is the constant `FIX_CACHE_SETTINGS`. The fix engine never
reads the result cache of the disk: the verifications parse the new contents. `_single_file` keeps the last one-file
projects by path, content, typedef names and settings while their estimated size (the bytes of their contents times
`UNIT_BYTES_PER_SOURCE_BYTE`) stays within `FIX_CONTEXT_CACHE_BYTES` (128 MiB; 64 projects by count before plan 38,
MEM-05), at least the newest one, and `_rule_counts` keeps
its counts in the memo of the one-file project (`COUNTS_MEMO_KEY`) by the rules and settings of the plan
(FIXSPEED-04): the content after the fixes of a file in one pass is its content before in the next pass. After
writing, `sources/subcommands/check/fixing.py:run_fixes` stores `FixOutcome.project` and `FixOutcome.result` of the
final pass with `sources/engine/api.py:remember_run` (`devs/docs/sources/engine.md` §3.8).

Memory budget (3.9.2, plan 38 MEM-08): `_try` calls `sources/engine/memory.py:checkpoint` before each fix proof, so a
`--fix` run under `[jccs] max_memory` stops with `MemoryLimitError` (exit `4`) before it writes any file
(`engine.md` §3.5.3).

### 6.5 Writing

`verify.py:encode_text` encodes a fixed text like the original file (UTF-8, BOM kept).
`sources/fixers/writer.py:replace_file` writes a temporary file in the same directory, `fsync`s it, keeps the file
mode and replaces the target with `os.replace`. It refuses symbolic links and files whose current content differs
from the content that was analysed (concurrent change). `inside` refuses paths outside the project root.

### 6.6 Journal and rollback

`sources/fixers/journal.py:create_journal` runs before any write: it prunes to `JOURNAL_RETENTION - 1` journals,
then writes `.JCCS/fix-journal/<YYYYMMDDTHHMMSSZ>-<6 hex>/originals/<path>` and `manifest.json` (SHA-256 before and
after, rules applied). `rollback` restores a file only when its current SHA-256 equals the recorded "after" hash;
files already original are counted as unchanged, others are reported and kept. Manifest paths outside the project
are refused. The files of a multi-file fix are entries of the same journal, each with the rule of the fix
(`fixing.py:journal_files`), and `fixing.py:journal_groups` gives their paths to `create_journal(groups=)`, which
stores them in the manifest key `groups` (`MANIFEST_VERSION` 2, `devs/docs/schemas.md`; `merge_groups` joins the groups
that share a file and drops the paths not journalled). `rollback` restores a group all or none: it first sorts every
entry (restorable, already original, kept), keeps every restorable file of a group that holds a kept file
(`GROUP_KEPT_REASON`: `kept with <path>, edited by the same fix`), then writes group by group; a failed write puts back
the fixed content of the files of its group already restored. A manifest of version 1 has no `groups`: each file is
restored alone, as before.

### 6.7 Diff

`sources/fixers/diff.py:project_diff` concatenates `unified_diff` per file in path order: `a/<path>`, `b/<path>`,
`FIX_CONTEXT_LINES` (3) lines of context, git's `\ No newline at end of file` marker.

### 6.8 Interactive session

`sources/fixers/interactive.py:fix_project_interactive` replaces `fix_project` under `check --fix --interactive`
(plan 07 §12). It takes an `ask(fix, source) -> answer` callback (`ask(fix, source, others)` for a multi-file fix,
`others` mapping its other paths to their `SourceFile`, `other_sources`); the question itself (diff hunk, prompt, help)
lives in `sources/subcommands/check/interactive.py` (subcommands.md).

```text
first analysis -> files with fixes, in path order
  per file, up to FixOptions.max_passes passes:
    build_project_context + run_plan on [path] -> collect_fixes of this file, minus declined keys, by first edit offset
    multi-file fixes first; per candidate: fix_file([fix], options) alone (fix_multi for a multi-file fix);
                   rejected or empty -> declined, never asked
                   accept_all / accept_file -> chosen; else ask(fix, project.files[path])
                   y -> chosen   n -> declined   a -> chosen + rest of file   A -> chosen + rest of run   q -> stop
    accepted multi-file fix -> applied at once to every file (fix_multi), the pass starts again
    no chosen fix -> next file
    fix_file(chosen, options) -> new content; fixes not applied -> declined
  KeyboardInterrupt -> current file (and the files its multi-file fixes changed) restored, its applied fixes
                       dropped, session ends
final build_project_context + run_plan -> FixOutcome (converged = not interrupted and not stopped)
```

- A declined fix is identified by `fix_key`: path, rule ID, check ID, message and the text of its line without
  blanks (positions move when earlier fixes change the file), so `n` is never asked again in a later pass.
- `q` applies the fixes chosen so far in the current pass, then ends the session.
- `InteractiveOutcome.interrupted` becomes `FixRun.interrupted`; `run_fixes` still writes the changed files (finished
  files only) with one journal, and the check handler returns `ExitCode.INTERRUPTED` (130).

### 6.9 Fix session

`sources/fixers/session.py` is the fix session of the Fixes tab of `jccs ui` (plan 07 §12.6, FIX-11; ui/04 §7): the
safe fixes of the analysed files (and the unsafe ones with `unsafe`, plan 31 FIXQ-03), a decision per fix that can
change at any time, and the content each file gets with the accepted fixes. It writes nothing.

`compute_fixes(plan, contents, decisions, targets=, skipped=, root=, progress=, unsafe=)` runs `fix_project_interactive`
with an `ask` callback answered by a `FixDecisions` instead of the terminal, and records every question. The result is
one `FileFixes` per file with items (`original`, `fixed`, `items`; `changed` when they differ); each `FixItem` has its
`fix_key`, pass number, location, code, message, hunk (`fix_lines`) and a `FixItemState`:

| Decision (`FixDecision`) | Item state (`FixItemState`)                                                                |
|--------------------------|--------------------------------------------------------------------------------------------|
| `PENDING`                | `PENDING`: answered `n`, so not written                                                    |
| `ACCEPTED`               | `ACCEPTED` when applied; else `REJECTED` with the verification reason or `LEFT_OUT_REASON` |
| `SKIPPED`                | `SKIPPED`                                                                                  |
| -                        | `REJECTED`: refused by the verification alone, never asked (`_rejected_key`)               |

`FixDecisions` is frozen so that a worker computes with a stable copy. `decision(key)` looks up the explicit decision
of the key, then the decision of its file (`a`, `z`), then the default (`A`, `Z`), else `PENDING`.
`decision_for(fix, key)` gives an unsafe fix without an explicit decision `SKIPPED`: `a` and `A` never accept one,
only `y` on the item does. `compute_fixes`, its item states and `answer` use it.
`FixDecisions.answer` is the `ask` callback of `sources/subcommands/check/fixing.py:run_fixes`: `y` for an accepted
fix, else `n`.
`accept_all()` accepts every fix; `accept_everything` is then true and the UI calls `run_fixes` without `ask`, which
writes what `check --fix` writes. With `FixDecisions.unsafe` (a session that lists the unsafe fixes),
`accept_everything` is always false and `apply_body` runs `run_fixes(..., ask=, unsafe=True)`, so an unsafe fix is
written only when it was accepted on its own, and the written files equal the review.

`FixSession` keeps the plan, the original contents and the analysed files of a report (`from_report`), the items by
file and the decisions:

| Member                                | Role                                                                                 |
|---------------------------------------|--------------------------------------------------------------------------------------|
| `build(report, decisions=, unsafe=)`  | Pass-1 candidates of every analysed file, plus later passes enabled by the decisions |
| `decide`, `decide_file`, `decide_all` | Record a decision (`y`/`n`/`u`, `a`/`z`, `A`/`Z`); nothing is recomputed             |
| `decisions()`                         | Frozen copy for a worker and for `run_fixes(..., ask=)`                              |
| `compute(paths, decisions)`           | Pure: items of some files, from the original contents; `update` stores them          |
| `keep_skipped()`                      | After a write: every decision is dropped except the skipped ones                     |
| `diff()`                              | `project_diff` of the files the accepted fixes change (`d`)                          |
| `linked(paths)`                       | The files plus those a multi-file fix of the session links to them (plan 28 C6)      |

- A decision change recomputes its file from the original content, so a later pass follows the accepted set. `compute`
  and the Fixes tab (`session_view.py:_recompute`) recompute the files of `linked(paths)` together, so a multi-file
  fix is decided, shown (one hunk per file, `fix_lines`) and applied as one unit; a file it edits without fixes of
  its own gets a `FileFixes` without items.
- A rebuild keeps the decisions by `FixKey` (ui/04 UIK-23).
- Writing goes through `run_fixes`, the same path as `check --fix --interactive`: journal first, then atomic writes.

### 6.10 Inline suppression (plan 25)

- No fix runs on a suppressed diagnostic: `run_plan` leaves them out of `RunResult.diagnostics`, which
  `collect_fixes` reads.
- `engine.py:_directives_kept` runs beside `_health` in `_try` and `fix_multi`: a safe fix must keep every directive
  (verb, form, selectors, reason and the code it covers, whitespace aside); an unsafe fix may change a reason and the
  covered code, not the number of covered lines; a batch that mixes the unused-directive fixer with other fixes is
  refused, so `_split` verifies it apart.
- `suppression.py:RemoveUnusedSuppression` (`remove_unused_suppression`, unsafe, `comments_only` proof, every
  language) applies the edits planned in `data["edits"]` by `sources/diagnostics/suppression.py:_removal_edits`. It is
  in `INTERNAL_FIXER_KINDS`: no rule names it (`jccs_api.testing.check_fixers` skips it).
- `_regression` leaves `SUPPRESSION_HYGIENE_CODES` out of the counts: the directives are verified by
  `_directives_kept`, so a fix that leaves a directive unused is not refused.

### 6.11 Layout set (plan 34)

`layout_set.py` decides which fixes `jccs format` applies (EDIT-02):

- A layout fixer (`is_layout_fixer(fixer, vanilla)`) is a vanilla fixer (`registry.FIXERS`) whose
  `declared_proofs()` is a subset of `LAYOUT_PROOFS` (`comment_layout_only`): no proof means the `whitespace_only`
  invariant of the C verifier (section 6.3). Every other proof (`splice_only`, `inserted_tokens_only`,
  `comments_only`, `same_literal_values`, ...) changes a token, a comment text or a literal, so its fixer is never a
  layout fixer, safe or not.
- `layout_fixer_names(addon_fixers)` returns the bare names of the vanilla layout fixers, plus the qualified names of
  the addon fixers that pass `is_layout_fixer(fixer, False)`: none in 3.10.0. List the set with:

  ```bash
  .venv/bin/python -c "from sources.fixers.layout_set import layout_fixer_names; print(sorted(layout_fixer_names()))"
  ```

- The vanilla layout fixers declared for every language (`Fixer.languages` `("*",)`: `strip_trailing_whitespace`,
  `ensure_final_newline`, `normalize_line_endings`, `remove_blank_line`, `remove_leading_blank_lines`,
  `trim_trailing_blank_lines`, `round_indentation`, `indent_with_spaces`) also fix the files of addon languages when
  a rule of the addon names them.
- `is_layout_check(bound, names)`: the check has `fix = safe` and its `fix_kind` is a layout fixer.
- `layout_plan(plan, names, ignored)` reduces the plan check by check (a rule may hold layout and token checks), in
  `rules` and `dormant`, drops the `--ignore` pairs (rule ID, check ID or None) and the rules left without a check.
  `layout_rule_ids` gives the IDs of the reduced plan, `layout_diagnostics` the diagnostics of its checks.
- `fix_project` runs on the reduced plan with the default `FixOptions.applicability` (safe), so no `Fixer.fallback`
  runs, and with `max_passes = FORMAT_MAX_PASSES` (10). The verification of section 6.3 still runs every rule of the
  reduced plan on the fixed file.

## 7. Extension points

| Change                  | Where                                                                                                                                                                                                                                                                           |
|-------------------------|---------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------|
| New fixer               | Class in `text.py`, `layout.py` or `comments.py` with its `languages`, entry in `registry.py:FIXERS`, name in `names.py:VANILLA_FIXER_NAMES` and `VANILLA_FIXER_LANGUAGES`, `fix = safe` (`unsafe` for a template) and `fix.kind` in the rule `.ini` (see `howto/add-fixer.md`) |
| New applicability level | `sources/enums.py:FixApplicability`, `conflicts.py:APPLICABILITY_RANK`, `FixOptions`                                                                                                                                                                                            |
| New verification        | `verify.py`, called from `CVerifier` (`sources/languages/c/frontend.py`) or from `engine.py:_try`                                                                                                                                                                               |
| Project data for fixers | A member of `project.py:FixProject` reading the `ProjectContext` (cached in its memo); export it through `jccs_api.fixers` and the API snapshot                                                                                                                                 |
| New naming style        | `case.py:CASE_STYLES` and `_render`; `jccs_api.naming` and the API snapshot                                                                                                                                                                                                     |
| New C proof             | A normalisation in `verify.py:STREAM_PROOFS` (one function), or a function called from a fixer's `proof`; the fixer names it in `Fixer.proofs`                                                                                                                                  |

`JT_FIXERS_JCCS_Fixers:JT_fixers_registry` checks that `VANILLA_FIXER_NAMES`, `FIXERS` and the `fix.kind` values of
the built-in rules are the same set; `JT_FIXERS_JCCS_Registry` checks the registry, qualified `fix.kind` values and
that `fix = safe` is refused for a language without verifier. `JT_fixers_stream_proofs`, `JT_fixers_proof_hook`,
`JT_fixers_fallback`, `JT_fixers_indent_style`, `JT_fixers_comment_indentation` and `JT_fixers_regression_check` cover
plan 28 C2, C4, C8, V-55, V-56, C3 and V-61; `JT_fixers_split_statements`, `JT_fixers_reindent_line`,
`JT_fixers_indent_with_tabs`, `JT_fixers_close_token_gap`, `JT_fixers_place_braces_rulesets` and
`JT_fixers_column_one` cover V-01 to V-06 (good case, refused cases, idempotence), `JT_fixers_interactive_options`
the options of `fix_file` in an interactive session. `JT_FIXERS_JCCS_Comments` checks the template fixers: the
templates, their refusals, the re-check of the whole `gnu`, `linux`, `epitech` and `make` sets, idempotence and
`check --fix --unsafe-fixes`. `JT_FIXERS_JCCS_Project` checks the project view (C5: uses, callers, definitions,
cache, includes, macros, settings, hints, `analyse`, the empty view, the wiring in `collect_fixes`);
`JT_FIXERS_JCCS_Scope` the verification of the rules of project scope (section 6.3); `JT_FIXERS_JCCS_MultiFile` the
multi-file fixes (C6, section 4.5: shape, accepted, refused by one file, project scope, conflicts, journal and
rollback, the groups of the manifest and the atomic rollback, `check -i` and the fix session);
`JT_FIXERS_JCCS_Case` the converter (C7: splitting, every style, affixes, refusals, round trips, acronyms);
`JT_FIXERS_JCCS_Rename` the renames (V-53, V-54, C12: scopes, refusals in one file and across files, the project
rename of each class, its refusals, unseen files, the proof in another file),
`JT_tokens_include_guard` the include guard (V-43), and `JT_FIXERS_JCCS_Coverage` the fixes of section 5.4 (V-07,
V-08, V-10 with `splice_only`, V-49 to V-51, V-57 to V-59). `JT_LANG_JCCS_Verifier` checks `MakeVerifier` and the
Make line-ending fix (C11, V-60).

## 8. Invariants and limits

INVARIANT: a fix never changes or moves a directive, except the unused-directive fixer, which only removes selectors
or whole directives (`engine.py:_directives_kept`, `JT_FIXERS_JCCS_Suppressions`).

INVARIANT: a safe fix never changes the significant token stream, also next to unsafe fixes; the batch or the fix is
rejected otherwise (`CVerifier.same_program`, `verify.py:whitespace_only`, `engine.py:_health`, `_safe_part`).
INVARIANT: a file of a language without a `Verifier` is never changed by a fix (`engine.py:_health`, LANG-09) other than
           a fixer that proves its edits change comments only (`Fixer.proves_comments_only`), and the
rule loader refuses `fix = safe` in a rule of such a language (`sources/rules/loader.py:RuleFileReader._read_checks`).
INVARIANT: `FIXER_NAME_REGISTRY` holds exactly the keys of `FIXERS`, under `jccs`
(`JT_FIXERS_JCCS_Registry:JT_fixer_names_registry`).
INVARIANT: `rollback` restores the files of one multi-file fix all or none (`groups` of the manifest): a file edited
           since the fix keeps the other files of its group (`JT_FIXERS_JCCS_MultiFile:JT_multi_file_atomic_rollback`).
LIMIT:     a multi-file fix waits for a pass where no fix of one file changes its files; a run whose fixes of one file
           keep changing them up to `MAX_PASSES` leaves it for the next `--fix`. `FixRecord.paths` holds every file a
           fix changed: `fixed_line` counts them all (`Fixed: N fix(es) in M file(s)`).
INVARIANT: multi-file fixes that do not conflict go together in one pass: N `add_const` fixes that edit one header
           converge in at most 3 passes (`JT_FIXERS_JCCS_Speed:JT_multi_file_group_one_pass`,
           `JT_multi_file_group_beyond_old_limit`).
INVARIANT: the output of `fix_project` does not depend on `FixOptions.parallel`
           (`JT_FIXERS_JCCS_Speed:JT_fix_pool_same_output`); a project twice as large takes at most 3 times as long
           (`JT_fix_time_grows_with_size`).
LIMIT:     the process pool of a fix pass starts by `fork` from the main thread only: `jccs ui` fixes serially.
LIMIT:     only the fixers of `BATCH_PROOF_KINDS` (`add_const`) prove the other files of their multi-file fixes once
           per group; the other multi-file fixers (renames, addon fixers) prove every file of every fix at collection.
INVARIANT: a kept one-file project (`_single_file`, FIX_CONTEXT_CACHE_BYTES) or count (`_rule_counts`,
           COUNTS_MEMO_KEY) is reused only for the same path, content, typedef names and settings, and the same rules
           of the same plan (`JT_FIXERS_JCCS_Speed:JT_one_file_counts_kept`).
INVARIANT: the run after a pass equals a full analysis of the new contents (`_Passes`, the result cache contract;
           `JT_FIXERS_JCCS_Speed:JT_later_pass_analyses_changed_files`).
LIMIT:     a fix that changes the hints of an addon language over its file (a renamed C++ type) makes its counter
           analyse every file of that language again (`ScopedCounter._seed`); a C++ project of 80 files with
           `--unsafe-fixes` takes 11.3 s (37.3 s before plan 30), most of it in those analyses and in the proofs.
LIMIT:     the fix session of `jccs ui` (`session.py:compute_fixes`) calls `fix_project_interactive` without `analysis`:
addon languages are not fixed there.
INVARIANT: `VANILLA_FIXER_LANGUAGES` equals the `languages` of `FIXERS`, and a `fix.kind` whose fixer does not accept
the rule's language is refused at load (`JT_FIXERS_JCCS_Registry:JT_fixer_languages_declared`,
`JT_fixer_languages_refused`).
LIMIT:     `FixContext.unit` is the `CUnit` of a C file and None for the other languages: an addon fixer reads
`FixContext.source`, or its unit through `FixContext.project.unit()` (plan 21 §6 wants `Unit | None`).
INVARIANT: `FixContext.project` is read only and built once per pass: its answers live in the memo of the
           `ProjectContext` (`JT_FIXERS_JCCS_Project:JT_fix_project_is_cached`).
LIMIT:     `FixProject.uses`, `callers`, `definitions`, `is_used_outside`, `resolve_include` and `macro_names` read
           the C indexes: they are empty for the other languages, whose fixers read `index(language)`.
LIMIT:     `FixProject.analyse` of a file of an addon language needs the configured frontend of the run: the default
           view of a hand-built `FixContext` returns None, and the fixer falls back on a frontend of its own.
INVARIANT: `convert_case` returns a name that splits back into the same words, or None
           (`JT_FIXERS_JCCS_Case:JT_case_refusals`, `JT_case_round_trips`).
LIMIT:     acronyms are cut from `KNOWN_ACRONYMS` (or the caller's set) only; an unknown capital run is one word, and a
           name such as `kHz` reads as kCamelCase (its `k` is dropped).
INVARIANT: the edits of one fix are applied together or not at all (`conflicts.py:resolve_conflicts`).
INVARIANT: nothing is written by `fix_project`; writes happen only through `writer.py:replace_file`.
INVARIANT: the journal is written before the first file is replaced (`subcommands/check/fixing.py:run_fixes`).
INVARIANT: rollback never overwrites a file edited after the fix (`journal.py:rollback`).
LIMIT:     unsafe fixes are verified by the parse-error count, the effect check and their own proof when the fixer
           declares one (`Fixer.proof`, section 4.1); existing unsafe fixers without a proof are not blocked.
INVARIANT: a fix whose fixer declares a proof is proposed only when the proof holds on that fix alone
           (`engine.py:collect_fixes`, `JT_FIXERS_JCCS_Fixers:JT_fixers_proof_hook`).
INVARIANT: no fix raises the findings of a rule of the plan in the file beyond what a fix of the run clears
           (`engine.py:_regression`, `JT_fixers_regression_check`).
LIMIT:     a new finding counted as fixable is fixed in a later pass only if that fix passes its own verification;
           otherwise the finding stays (the pass cap bounds the chain).
INVARIANT: `--fix --interactive` and the fix session of `jccs ui` call `fix_file` with the options of the run, so
           the regression check counts the unsafe fixes of an `--unsafe-fixes` run (`interactive.py`,
           `JT_FIXERS_JCCS_Fixers:JT_fixers_interactive_options`).
INVARIANT: a layout fix (`place_braces`, `split_statements`, `column_one`) is all or nothing: a needed line break that a
           comment, a splice or a directive blocks refuses the whole fix (`layout.py:_all_needed`).
LIMIT:     `reindent_line` leaves the lines the layout accepts at several levels or only at a minimum (`switch` labels,
           continuation lines): their `level` review items stay; a diagnostic of a check with `fix = safe` is counted
           as a safe fix by the UI even when its fixer then proposes nothing.
LIMIT:     the indentation style comes from the active indentation rule: with C-L2 off, fixers indent with 4 spaces.
INVARIANT: the safe fixes of a batch that holds unsafe fixes still pass `same_program` (`engine.py:_safe_part`,
           `JT_FIXERS_JCCS_Fixers:JT_fixers_mixed_batch`).
LIMIT:     verification re-runs the rules of the file for every tried group of fixes, so a file with many rejected
           fixes is slow (section 6.3).
INVARIANT: a fix of a rule of project scope is counted on the whole project with only its file replaced, in that file
           and in the files whose dependency digest changed (`scope.py:ScopedCounter`,
           `JT_FIXERS_JCCS_Scope:JT_scope_fix_accepted`, `JT_scope_regression_in_another_file`).
LIMIT:     the other files counted for a rule of project scope are those whose dependency digest changed: a check that
           reads something of another file that its language's digest does not cover (a frontend without
           `dependency_digest`) is counted in the fixed file only, as the result cache would reuse its findings.
LIMIT:     the hints of an addon language are reused when the hints of the fixed file alone did not change: this
           takes the hints of a language as the union of what each file contributes, as the `cached` argument of
           `LanguageFrontend.hints` does.
LIMIT:     the suspects of `_suspects` are found by line: a new finding caused by a fix on another line (a function
           made too long by a fix outside it) falls back to the retry by halves.
INVARIANT: a refused rename never gives two names of one file the same new name, whatever their case or underscores
           (`rename.py:collision_key`, `JT_FIXERS_JCCS_Rename:JT_rename_case_collisions`).
INVARIANT: with `FixOptions.changed_lines`, no edit falls outside the given lines of its file
           (`engine.py:_collect`, `JT_APPLICATION_JCCS_ChangedLines:JT_changed_lines_fix`).
INVARIANT: `stream_proof` on the changed window gives the answer of the comparison of the whole texts; the window is
           used only when both ends are clean line breaks (`verify.py:_changed_window`).
LIMIT:     a fix rejected in one pass is not retried in a later pass while its lines are unchanged, even when other
           fixes of the file would let it pass then (`engine.py:_refusal_key`).
LIMIT:     a `jccs/fix-rejected` diagnostic carries the location of the diagnostic in the pass where it was rejected,
which may be shifted by later passes.
HACK:      `engine.py` imports `sources/engine/plan.py` and `sources/engine/runner.py` to re-run checks, outside the
allowed dependencies of plan 01.
HACK:      `text.py` and `layout.py` import helpers from `sources/rules/primitives/` (`indentation._Layout`,
`tabs._TabLayout`, `tabs._label_lines`, `braces._required_follower`, `layout.next_code`), including private names, to
compute the same layout as the checks.
LIMIT:     an interactive session writes every accepted file at its end (one journal), not after each file; after
Ctrl-C only the files finished before are written.
LIMIT:     an interactive session only visits the files that had a fix in the first analysis; `max_passes` applies per
file.
INVARIANT: `FixSession` and `compute_fixes` write nothing; the UI writes accepted fixes only through
`sources/subcommands/check/fixing.py:run_fixes` (`sources/ui/backend/fixes.py`).
INVARIANT: with every fix accepted, the UI writes the same bytes as `check --fix`
(`JT_UI_JCCS_Writes:JT_writes_fix_all_is_check_fix`).
LIMIT:     `compute_fixes` runs the whole interactive pipeline of a file for each recompute; a decision on a large
file costs one fix run.
INVARIANT: `--fix` alone never applies an `unsafe` fix: `run_fixes(unsafe=False)` keeps the default
`FixOptions.applicability` (`safe`); `FixRecord.applicability` counts the unsafe ones apart (`fixed_line`, JSON
`summary.fixed_unsafe`).
LIMIT:     the fix session of `jccs ui` applies safe fixes only (`--unsafe-fixes` is console only, ui/00 UIC-07).
INVARIANT: a layout fixer is a vanilla fixer with no proof or `comment_layout_only` only
           (`layout_set.py:is_layout_fixer`; `JT_FIXERS_JCCS_LayoutSet`).
INVARIANT: `layout_plan` keeps only checks with `fix = safe` and a layout fixer, so `jccs format` never changes a
           significant token (`JT_FIXERS_JCCS_LayoutSet`, `scripts/fuzz_fixers.py --format`).
LIMIT:     in 3.10.0 no addon fixer is a layout fixer: an empty `proofs` in an addon means the default verifier of its
           language, which accepts token changes (quotes, semicolons, `let` to `const`); addons name their layout
           fixers through the service API of 3.11.0 (plan 34 §5.3).
