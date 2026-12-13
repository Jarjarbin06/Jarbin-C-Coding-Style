# Add a fixer

Code:    sources/fixers/, sources/fixers/names.py, sources/rules/sets/
Plans:   devs/plans/07-automatic-fixing.md, devs/plans/03-rule-system.md, devs/plans/21-extension-registries.md,
         devs/plans/28-fix-coverage.md
Checked: 2026-12-13

Recipe for a new fix primitive: code that turns one diagnostic of a check into edits, used by `jccs check --fix`.

## 1. Steps

1. Subclass `sources/fixers/base.py:Fixer` in `sources/fixers/text.py` (line and file fixes),
   `sources/fixers/layout.py` (layout fixes on tokens and the tree), `sources/fixers/tokens.py` (unsafe fixes that
   change tokens), `sources/fixers/rename.py` (renames, on the C rename helper `rename_targets` and `name_collides`), or
   `sources/fixers/comments.py` (comment text; `CommentTemplate` for a documentation template:
   implement `template`, `propose` refuses edits that change more than comments). Set `kind` (the `fix.kind` name) and
   `description`.
2. Implement `propose(self, context: FixContext) -> tuple[Edit, ...]`:
   - `context.diagnostic` is the finding to resolve (location, `data` with `value`/`limit`);
   - `context.source` and `context.unit` are the file (text and tokens/tree), `context.parameters` the check parameters;
   - `context.eol` is the dominant end of line, for inserted line breaks;
   - `context.indent` is the indentation of the ruleset (`IndentStyle`: `step`, `indentation(level, base)`, `brace`,
     `body`, `width`), and `context.insert_line(number, text, level, base=, after=)` inserts a statement line at a
     level: never indent with a fixed width;
   - `context.project` is the read-only project view (`FixProject`, `devs/docs/sources/fixers.md` §4.3): the macros
     of the project (`tokens.py:macro_names` adds those of the file), the uses of a name in other files
     (`is_used_outside`; `tokens.py:mentioned_elsewhere` searches the other files for a word); a fix MUST refuse what
     another file can see unless it edits that file too, and what a file outside the C index mentions (a Makefile, a
     C++ file, a source file the project excludes: `rename.py:mentioned_outside`);
   - to edit another file (a multi-file fix, `devs/docs/sources/fixers.md` §4.5), return `Edit(start, end, text, path)`
     with offsets in the text of that file (`context.project.files()`, `NameUse.offset`) and at least one edit in the
     file of the diagnostic; `proof` is called once per file with a context of that file (the diagnostic stays the
     one of the first file: read its names with `context.project.unit(context.diagnostic.location.path)`), and the
     fix is verified, applied, journalled, rolled back (all its files or none) and rejected as one unit;
   - return `()` when the diagnostic cannot be fixed mechanically (a comment or a directive in the way), never a part
     of the edits the finding needs.
   Helpers: `sources/fixers/base.py:set_gap_before`, `set_gap_after`, `delete_line`, `token_at`,
   `only_layout_between`; for line breaks, `sources/fixers/layout.py:_gap` (break needed before or after a token, and
   its edit), `_join_gap`, `_all_needed` (no edit when a needed one is blocked) and `_alone` (a token alone on its
   line); for leading whitespace with a comment proof, subclass `sources/fixers/text.py:LeadingLayoutFixer`.
3. Add the name to `sources/fixers/names.py:VANILLA_FIXER_NAMES` (with a comment naming the rule) and its languages to
   `sources/constants.py:VANILLA_FIXER_LANGUAGES` (`("*",)` for a fix on lines, `("c",)` when it reads the C tree), set
   the same `languages` on the class, and register an instance in `sources/fixers/registry.py:FIXERS`.
   `FIXER_NAME_REGISTRY` is built from `VANILLA_FIXER_NAMES` under the package `jccs`; keep `names.py` free of other
   imports, since the rule loader reads it (and refuses a `fix.kind` whose fixer does not accept the rule's language).
4. Declare it on the checks it fixes, in their `.ini`: `fix = safe` and `fix.kind = <name>` (or the qualified
   `jccs:<name>`). The loader refuses an unknown `fix.kind` with a suggestion, and `fix = safe` in a rule of a
   language whose frontend has no `Verifier` (`sources/rules/loader.py:RuleFileReader._read_checks`).
5. Make sure the bad examples of those rules contain the fixable case: running the examples also fixes them.
6. Add the row to the fixable checks table of `devs/plans/03-rule-system.md` (section 4.1).

A `safe` fixer MUST change only whitespace and line breaks: `sources/fixers/verify.py:whitespace_only` rejects any other
change, and the fix is reported as `jccs/fix-rejected`. A "safe with proof" fixer names the stream proof that allows
more in `proofs` (`("comment_layout_only",)` on `IndentWithSpaces`); `CVerifier.same_program` then accepts that
normalisation too. A new stream proof is one function in `verify.py:STREAM_PROOFS`. An `unsafe` fix is applied only
with `--fix --unsafe-fixes`; the engine checks that it adds no parse error and lowers the count of its rule, and runs
the fixer's own proof first: set `proofs` (and override `proof(context, after)` for a proof that is not a stream
normalisation, as `InsertEpitechHeader` does for Make, or the token fixers of `tokens.py` with
`inserted_tokens_only`, `removed_tokens_only`, `replaced_tokens_only`, `same_declarations`, `same_tree_modulo_braces`,
`token_permutation`, `wrapped_macro_body`, `parenthesized_parameters`, `do_while_body`, `added_directives_only`,
`consistent_rename`, `alias_tokens` and `same_concatenated_literals`, or `tokens.py:healthy` for the `health` proof;
a tree proof parses both texts alike with `tokens.py:proof_units`). A proof that is not a normalisation is one function
in `verify.py`, named in `devs/docs/sources/fixers.md` section 4.1. A fix that fails its proof is never proposed. A fixer of a
`fix = safe` check may override `fallback` and `fallback_proof` to give an unsafe fix where no safe edit exists; it is
applied only with `--unsafe-fixes`. Every fix also passes the regression check: no rule of the ruleset may get a new
finding that no fix of the run clears, so a fix that makes a line or a function too long needs no check of its own
(`split_statements` and C-F4). A fix on a heuristic check is applied like a fix on a finding (a review item fix, such
as `reindent_line` on the `level` checks). A fixer that moves a statement uses the statement mover `statements.py:move_lines` (C9),
with `indent` when the lines change level and `removal_drop` for the blank line that goes with them; one that rewrites
an expression statement as other statements subclasses `statements.py:StatementRewrite` and returns the pieces of the
new text, which its proof checks token by token; one that edits a `#define` body reads its parts from
`MacroDefinition.code` and `parameter_uses` (C10).

A new error class goes in the `sources/errors/` file of its kind (`devs/docs/sources/errors.md` §2). A module-level
constant used by more than one file goes in `sources/constants.py`, in the section of its domain; a constant used by
one file stays in that file.

## 2. Files touched

| File                                                                           | Change                                     |
|--------------------------------------------------------------------------------|--------------------------------------------|
| `sources/fixers/text.py`, `layout.py`, `tokens.py`, `rename.py`, `comments.py` | The `Fixer` subclass, with its `languages` |
| `sources/fixers/names.py`                                                      | Name in `VANILLA_FIXER_NAMES`              |
| `sources/constants.py`                                                         | Languages in `VANILLA_FIXER_LANGUAGES`     |
| `sources/fixers/registry.py`                                                   | Import and entry in `FIXERS`               |
| `sources/rules/sets/<set>/<category>/<name>.ini`                               | `fix` and `fix.kind` on the checks         |
| `devs/plans/03-rule-system.md`                                                 | Row of section 4.1                         |

## 3. Tests

- `tests/JT/FIXERS/JT_FIXERS_JCCS_Fixers.py` (`JT_FIXERS_JCCS_Tokens.py` for a fixer of `tokens.py`,
  `JT_FIXERS_JCCS_Rename.py` for a rename, `JT_FIXERS_JCCS_Comments.py` for a comment fixer; `fixed_files` of the
  Tokens module fixes a project of several files, for a refusal that depends on another file): before/after text for the new fixer, the cases it must leave
  alone, idempotence (a second pass changes nothing), and its proof when it declares one.
  `JT_fixers_registry` fails until `VANILLA_FIXER_NAMES`, `FIXERS` and the rules agree.
- `tests/JT/FIXERS/JT_FIXERS_JCCS_Registry.py`: `JT_fixer_names_registry` fails until the registry holds the new
  name, and `JT_fixer_languages_declared` until `VANILLA_FIXER_LANGUAGES` holds its languages.
- `tests/JT/ENGINE/JT_ENGINE_JCCS_Examples.py`: the rule examples reach a fixpoint with no rejected fix and fixing
  twice changes nothing.

```bash
uv run python -m tests.JT.FIXERS.JT_FIXERS_JCCS_Fixers
uv run python -m tests.JT.ENGINE.JT_ENGINE_JCCS_Examples
```

## 4. Done when

- `make tests` passes.
- `bin/jccs check --fix --diff` on a bad example shows only whitespace changes for the rule.
