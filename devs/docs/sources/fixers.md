# fixers

Code:    sources/fixers/
Plans:   devs/plans/07-automatic-fixing.md, devs/plans/03-rule-system.md, devs/plans/17-terminal-ui.md,
         devs/plans/ui/04-check-findings-fixes.md, devs/plans/20-language-frontends.md,
         devs/plans/21-extension-registries.md
Checked: 2026-12-12

Automatic fixes: fix primitives, conflict resolution, verification, passes, interactive sessions, the fix session of
`jccs ui`, diff, atomic writes, journal and rollback.

## 1. Responsibility

`sources/fixers/` turns diagnostics into verified text edits and applies them in memory (`fix_project`). It also
provides the I/O pieces `--fix` needs: unified diff, atomic file replacement, fix journal and rollback. Deciding when
to write, diff or journal is done by `sources/subcommands/check/fixing.py:run_fixes`.

Dependency rules (plan 01): fixers MAY import `analysis`, `diagnostics`, `utils`, `errors`; they MUST NOT import
`outputs` or `cli`. See section 8 for the current exceptions.

## 2. Files

| File             | Holds                                                                                                  |
|------------------|--------------------------------------------------------------------------------------------------------|
| `names.py`       | `VANILLA_FIXER_NAMES`, `vanilla_fixer_names`, `FIXER_NAME_REGISTRY`                                    |
| `model.py`       | `Edit`, `Fix`, `FixContext`                                                                            |
| `base.py`        | `Fixer` (abstract), `INDENT_WIDTH`, gap and line helpers (`set_gap_before`, `delete_line`)             |
| `text.py`        | Line and file fixers (`StripTrailingWhitespace` ... `RemoveBlankLine`), `expand_tabs`                  |
| `layout.py`      | Token and tree fixers (`FixSpacing`, `PlaceBraces`, `SeparateFunctions`, `BlankAfterDeclarations`)     |
| `registry.py`    | `FIXERS`, `get_fixer`                                                                                  |
| `conflicts.py`   | `resolve_conflicts`, `conflicts`, `priority`, `apply_edits`, `Resolution`                              |
| `verify.py`      | `whitespace_only`, `significant_stream`, `syntax_health`, `fixable_file`, `encode_text`                |
| `engine.py`      | `fix_project`, `fix_file`, `collect_fixes`, `FixOptions`, `FixOutcome`, `FileFixResult`, `RejectedFix` |
| `interactive.py` | `fix_project_interactive`, `InteractiveOutcome`, `fix_key`, `ANSWER_*` (`--fix --interactive`)         |
| `session.py`     | `FixSession`, `FixDecisions`, `FixItem`, `FileFixes`, `compute_fixes`, `accept_all`, `fix_lines`       |
| `diff.py`        | `unified_diff`, `project_diff`                                                                         |
| `writer.py`      | `replace_file`, `inside`, `sha256_hex`                                                                 |
| `journal.py`     | `create_journal`, `list_journals`, `prune_journals`, `rollback`, `JournalFile`, `RollbackResult`       |

`names.py` imports only `sources/registries/registry.py`: the rule loader validates `fix.kind` against
`FIXER_NAME_REGISTRY` without loading a fixer (plan 21, REG-05). The registry holds the bare names of
`VANILLA_FIXER_NAMES` under the package `jccs`, origin `builtin` (`devs/docs/sources/registries.md` §4). A bare
`fix.kind` resolves in `jccs` (in the addon first, for a rule of an addon); a qualified one (`jccs:fix_spacing`) only
in its package, and the check stores the bare name for `jccs`. The 2.x constant `sources/constants.py:FIX_KINDS` no
longer exists.

Every fixer declares the languages it can fix (`Fixer.languages`, REG-11; `*` for every language). The text fixers
work on the lines of any file (`("*",)`); `indent_directive` and the layout fixers read the C tree (`("c",)`).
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
  |    collect_fixes      diagnostic -> registry.get_fixer(fix_kind) -> Fixer.propose(FixContext) -> Fix
  |    per file: fix_file
  |      conflicts.resolve_conflicts -> conflicts.apply_edits -> new text
  |      verify (one-file project): Verifier of the file's language, rule counts decrease
  |      rejected batch -> retry fix by fix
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
CheckReport after fixing (fixes listed, rejected fixes as jccs/fix-rejected)
```

## 4. Fix model

- `Edit`: replace the character range `[start, end)` of the decoded text with `replacement`; `start == end` is an
  insertion. Offsets are character offsets in `SourceFile.text` (no BOM).
- `Fix`: the edits that resolve one diagnostic, applied together or not at all, with its applicability (`safe`
  only today), rule, check, fix kind and the source diagnostic.
- `FixContext`: what a fixer receives: the `SourceFile`, its `CUnit` (C/H files), the diagnostic and the bound
  check parameters. `FixContext.eol` is the dominant end of line of the file, used for inserted line breaks.

A fixer (`sources/fixers/base.py:Fixer`) has a `kind` (its `fix.kind` name), a `description`, and `propose`, which
returns edits or an empty tuple when the diagnostic cannot be fixed mechanically. Fixers never write.

## 5. Fixers

| `fix.kind`                   | Class                     | Rule checks                                                                | File   |
|------------------------------|---------------------------|----------------------------------------------------------------------------|--------|
| `strip_trailing_whitespace`  | `StripTrailingWhitespace` | C-G7 `trailing`, CLINUX-G1 `trailing`                                      | text   |
| `remove_leading_blank_lines` | `RemoveLeadingBlankLines` | C-G8 `leading`                                                             | text   |
| `trim_trailing_blank_lines`  | `TrimTrailingBlankLines`  | C-G8 `trailing`                                                            | text   |
| `ensure_final_newline`       | `EnsureFinalNewline`      | C-A3 `final_newline`                                                       | text   |
| `normalize_line_endings`     | `NormalizeLineEndings`    | C-G6 `carriage_return`                                                     | text   |
| `indent_with_spaces`         | `IndentWithSpaces`        | C-L2 `tabulation`                                                          | text   |
| `round_indentation`          | `RoundIndentation`        | C-L2 `unit`                                                                | text   |
| `indent_directive`           | `IndentDirective`         | C-G3 `directive_indent`                                                    | text   |
| `remove_blank_line`          | `RemoveBlankLine`         | C-L6 `other_blank_line`                                                    | text   |
| `fix_spacing`                | `FixSpacing`              | C-L3 (7 checks), C-V3, CLINUX-L4 (4 checks), CLINUX-V1, CGNU-L4 (3 checks) | layout |
| `place_braces`               | `PlaceBraces`             | C-L4 `opening`, `closing`                                                  | layout |
| `separate_functions`         | `SeparateFunctions`       | C-G2 `between_functions`, CLINUX-G2 `between_functions`                    | layout |
| `blank_after_declarations`   | `BlankAfterDeclarations`  | C-L6 `after_declarations`                                                  | layout |

Fixers locate their target from the diagnostic: the line (`FixContext.line`), the token at the diagnostic column
(`base.py:token_at`), or the syntax node starting there. `FixSpacing` reads the spacing class from
`diagnostic.data["value"]` and the whitespace to write from `layout.py:SPACING_RULES` (before and after the token;
None leaves a side alone). `space_before_paren` (CGNU-L4 `parenthesis`) writes one space before the opening bracket of
a call or a function declarator, the opposite of `call_paren`; `operator_break` has no entry and is not fixed.
Blank-line and indentation fixers read the limit from `data["limit"]` or the check parameters.

## 6. Pipeline details

### 6.1 Collection

`sources/fixers/engine.py:collect_fixes` skips review diagnostics, diagnostics whose applicability is not in
`FixOptions.applicability` (`safe` by default), kinds without a fixer, and files that `verify.py:fixable_file`
refuses (skipped, binary, invalid UTF-8).

### 6.2 Conflicts

`sources/fixers/conflicts.py:resolve_conflicts` sorts fixes by `priority` (applicability, rule ID, first offset,
check, kind) and keeps a fix when none of its edits conflicts with an edit already kept:

- identical edits do not conflict (merged);
- two insertions at the same offset do not conflict (kept in priority order);
- an insertion inside or at the edge of a replaced range conflicts;
- overlapping ranges conflict.

A dropped fix is dropped whole and comes back in the next pass if its diagnostic remains. `apply_edits` applies the
kept edits in order.

### 6.3 Verification

`sources/fixers/engine.py:fix_file` verifies the result of a file against a one-file project parsed with the
typedef names and the `LanguageRegistry` of the whole project (`_single_file`,
`build_project_context(extra_type_names=..., languages=..., addon_settings=...)`). `engine.py:_health` asks the
frontend of the file's language, configured with its `[addon:<name>]` values (`ProjectContext.frontend`), for its
`Verifier` (`LanguageFrontend.verifier`, `languages.md` §4.1) and compares the units of
`ProjectContext.language_unit(path)` before and after:

| Language       | Verifier                                                                 | Result                                                                                                                                        |
|----------------|--------------------------------------------------------------------------|-----------------------------------------------------------------------------------------------------------------------------------------------|
| `c`            | `CVerifier`                                                              | Steps 1 and 2 below                                                                                                                           |
| `make`         | None                                                                     | Every fix rejected: `the make language has no fix verifier`                                                                                   |
| `""` (`other`) | -                                                                        | No structural check; step 3 only                                                                                                              |
| addon language | the frontend's `verifier()`, often `TokenVerifier` (`languages.md` §4.1) | Steps 1 and 2 with its rules; a frontend that raises on the fixed file rejects the batch (`the <language> frontend raised on the fixed file`) |

1. Safe fixes: `Verifier.same_program`. For C, the significant token stream is unchanged
   (`verify.py:whitespace_only`). Whitespace and newlines are ignored, comments are compared without trailing spaces
   and line-ending style, and inside directives the presence of a space before a token is kept (`#define F(x)`
   differs from `#define F (x)`); then step 2.
2. Safe fixes after step 1: covered by `same_program` (for C, `verify.py:syntax_health`: parse error regions do not
   increase and the function count is unchanged). A batch with an `unsafe` fix (`--unsafe-fixes`, plan 07 FIX-08)
   skips step 1 and checks `Verifier.health` only: the error count does not increase. The item count may change,
   since an unsafe fix may split or add items (`python:split_imports` turns one import into two).
3. For each rule with an applied fix, its non-review diagnostic count in the file decreases (`_rule_counts`, run
   with a plan reduced to those rules).

If the whole batch fails, each fix is tried alone, then accumulated; fixes failing alone become `RejectedFix`
entries with the reason.

### 6.4 Passes

`fix_project` re-analyses the whole project after each pass (`build_project_context`, `run_plan`) and stops when no
fix is collected, when a pass changes nothing (`converged = True`), or after `MAX_PASSES` (5).

`fix_project(..., analysis=)` and `fix_project_interactive(..., analysis=)` pass `analysis` to every
`build_project_context`, so that the files are analysed as in the check run: `analysis_of(report)` gives the languages
of its addons, the checked languages, `[files]` and the `[addon:*]` values. Without it, files of addon languages are
`other` and addon fixers never run. `sources/subcommands/check/fixing.py:run_fixes`, `jccs_api.testing.run_fix` and
`sources/addons/examples.py` pass it; `_single_file` keeps the languages and settings of the whole project.

The fix engine never reads the result cache: every pass and every verification parses the new contents. After
writing, `sources/subcommands/check/fixing.py:run_fixes` stores `FixOutcome.project` and `FixOutcome.result` of the
final pass with `sources/engine/api.py:remember_run` (`devs/docs/sources/engine.md` §3.8).

### 6.5 Writing

`sources/fixers/writer.py:replace_file` writes a temporary file in the same directory, `fsync`s it, keeps the file
mode and replaces the target with `os.replace`. It refuses symbolic links and files whose current content differs
from the content that was analysed (concurrent change). `inside` refuses paths outside the project root.

### 6.6 Journal and rollback

`sources/fixers/journal.py:create_journal` runs before any write: it prunes to `JOURNAL_RETENTION - 1` journals,
then writes `.JCCS/fix-journal/<YYYYMMDDTHHMMSSZ>-<6 hex>/originals/<path>` and `manifest.json` (SHA-256 before and
after, rules applied). `rollback` restores a file only when its current SHA-256 equals the recorded "after" hash;
files already original are counted as unchanged, others are reported and kept. Manifest paths outside the project
are refused.

### 6.7 Diff

`sources/fixers/diff.py:project_diff` concatenates `unified_diff` per file in path order: `a/<path>`, `b/<path>`,
`FIX_CONTEXT_LINES` (3) lines of context, git's `\ No newline at end of file` marker.

### 6.8 Interactive session

`sources/fixers/interactive.py:fix_project_interactive` replaces `fix_project` under `check --fix --interactive`
(plan 07 §12). It takes an `ask(fix, source) -> answer` callback; the question itself (diff hunk, prompt, help) lives
in `sources/subcommands/check/interactive.py` (subcommands.md).

```text
first analysis -> files with fixes, in path order
  per file, up to FixOptions.max_passes passes:
    build_project_context + run_plan on [path] -> collect_fixes of this file, minus declined keys, by first edit offset
    per candidate: fix_file([fix]) alone; rejected or empty -> declined, never asked
                   accept_all / accept_file -> chosen; else ask(fix, project.files[path])
                   y -> chosen   n -> declined   a -> chosen + rest of file   A -> chosen + rest of run   q -> stop
    no chosen fix -> next file
    fix_file(chosen) -> new content; fixes not applied -> declined
  KeyboardInterrupt -> current file restored, its applied fixes dropped, session ends
final build_project_context + run_plan -> FixOutcome (converged = not interrupted and not stopped)
```

- A declined fix is identified by `fix_key`: path, rule ID, check ID, message and the text of its line without
  blanks (positions move when earlier fixes change the file), so `n` is never asked again in a later pass.
- `q` applies the fixes chosen so far in the current pass, then ends the session.
- `InteractiveOutcome.interrupted` becomes `FixRun.interrupted`; `run_fixes` still writes the changed files (finished
  files only) with one journal, and the check handler returns `ExitCode.INTERRUPTED` (130).

### 6.9 Fix session

`sources/fixers/session.py` is the fix session of the Fixes tab of `jccs ui` (plan 07 §12.6, FIX-11; ui/04 §7): the
safe fixes of the analysed files, a decision per fix that can change at any time, and the content each file gets
with the accepted fixes. It writes nothing.

`compute_fixes(plan, contents, decisions, targets=, skipped=, root=, progress=)` runs `fix_project_interactive` with
an `ask` callback answered by a `FixDecisions` instead of the terminal, and records every question. The result is one
`FileFixes` per file with items (`original`, `fixed`, `items`; `changed` when they differ); each `FixItem` has its
`fix_key`, pass number, location, code, message, hunk (`fix_lines`) and a `FixItemState`:

| Decision (`FixDecision`) | Item state (`FixItemState`)                                                                |
|--------------------------|--------------------------------------------------------------------------------------------|
| `PENDING`                | `PENDING`: answered `n`, so not written                                                    |
| `ACCEPTED`               | `ACCEPTED` when applied; else `REJECTED` with the verification reason or `LEFT_OUT_REASON` |
| `SKIPPED`                | `SKIPPED`                                                                                  |
| -                        | `REJECTED`: refused by the verification alone, never asked (`_rejected_key`)               |

`FixDecisions` is frozen so that a worker computes with a stable copy. `decision(key)` looks up the explicit decision
of the key, then the decision of its file (`a`, `z`), then the default (`A`, `Z`), else `PENDING`.
`FixDecisions.answer` is the `ask` callback of `sources/subcommands/check/fixing.py:run_fixes`: `y` for an accepted
fix, else `n`.
`accept_all()` accepts every fix; `accept_everything` is then true and the UI calls `run_fixes` without `ask`, which
writes what `check --fix` writes.

`FixSession` keeps the plan, the original contents and the analysed files of a report (`from_report`), the items by
file and the decisions:

| Member                                | Role                                                                                 |
|---------------------------------------|--------------------------------------------------------------------------------------|
| `build(report, decisions=)`           | Pass-1 candidates of every analysed file, plus later passes enabled by the decisions |
| `decide`, `decide_file`, `decide_all` | Record a decision (`y`/`n`/`u`, `a`/`z`, `A`/`Z`); nothing is recomputed             |
| `decisions()`                         | Frozen copy for a worker and for `run_fixes(..., ask=)`                              |
| `compute(paths, decisions)`           | Pure: items of some files, from the original contents; `update` stores them          |
| `keep_skipped()`                      | After a write: every decision is dropped except the skipped ones                     |
| `diff()`                              | `project_diff` of the files the accepted fixes change (`d`)                          |

- A decision change recomputes its file from the original content, so a later pass follows the accepted set.
- A rebuild keeps the decisions by `FixKey` (ui/04 UIK-23).
- Writing goes through `run_fixes`, the same path as `check --fix --interactive`: journal first, then atomic writes.

## 7. Extension points

| Change                  | Where                                                                                                                                                                               |
|-------------------------|-------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------|
| New fixer               | Class in `text.py` or `layout.py` with its `languages`, entry in `registry.py:FIXERS`, name in `names.py:VANILLA_FIXER_NAMES` and `VANILLA_FIXER_LANGUAGES`, `fix = safe` and `fix.kind` in the rule `.ini` (see `howto/add-fixer.md`) |
| New applicability level | `sources/enums.py:FixApplicability`, `conflicts.py:APPLICABILITY_RANK`, `FixOptions`                                                                                                |
| New verification        | `verify.py`, called from `CVerifier` (`sources/languages/c/frontend.py`) or from `engine.py:_try`                                                                                   |

`JT_FIXERS_JCCS_Fixers:JT_fixers_registry` checks that `VANILLA_FIXER_NAMES`, `FIXERS` and the `fix.kind` values of
the built-in rules are the same set; `JT_FIXERS_JCCS_Registry` checks the registry, qualified `fix.kind` values and
that `fix = safe` is refused for a language without verifier.

## 8. Invariants and limits

INVARIANT: a safe fix never changes the significant token stream; the batch or the fix is rejected otherwise
(`CVerifier.same_program`, `verify.py:whitespace_only`, `engine.py:_health`).
INVARIANT: a file of a language without a `Verifier` is never changed by a fix (`engine.py:_health`, LANG-09), and the
rule loader refuses `fix = safe` in a rule of such a language (`sources/rules/loader.py:RuleFileReader._read_checks`).
INVARIANT: `FIXER_NAME_REGISTRY` holds exactly the keys of `FIXERS`, under `jccs`
(`JT_FIXERS_JCCS_Registry:JT_fixer_names_registry`).
LIMIT:     the fix session of `jccs ui` (`session.py:compute_fixes`) calls `fix_project_interactive` without `analysis`:
addon languages are not fixed there.
INVARIANT: `VANILLA_FIXER_LANGUAGES` equals the `languages` of `FIXERS`, and a `fix.kind` whose fixer does not accept
the rule's language is refused at load (`JT_FIXERS_JCCS_Registry:JT_fixer_languages_declared`,
`JT_fixer_languages_refused`).
LIMIT:     `FixContext.unit` is the `CUnit` of a C file and None for the other languages: an addon fixer reads
`FixContext.source` (plan 21 §6 wants `Unit | None`).
INVARIANT: the edits of one fix are applied together or not at all (`conflicts.py:resolve_conflicts`).
INVARIANT: nothing is written by `fix_project`; writes happen only through `writer.py:replace_file`.
INVARIANT: the journal is written before the first file is replaced (`subcommands/check/fixing.py:run_fixes`).
INVARIANT: rollback never overwrites a file edited after the fix (`journal.py:rollback`).
LIMIT:     unsafe fixes are verified by the parse-error count and the effect check only, not `same_program`.
LIMIT:     verification re-runs the rules of the file for every tried fix, so a file with many rejected fixes is slow.
LIMIT:     a `jccs/fix-rejected` diagnostic carries the location of the diagnostic in the pass where it was rejected,
which may be shifted by later passes.
LIMIT:     a C-L4 fix can lengthen a function and create a C-F4 finding; only the fixed rule is checked for regressions.
HACK:      `engine.py` imports `sources/engine/plan.py` and `sources/engine/runner.py` to re-run checks, outside the
allowed dependencies of plan 01.
HACK:      `text.py` and `layout.py` import helpers from `sources/rules/primitives/` (`indentation._Layout`,
`braces._required_follower`, `layout.next_code`), including private names, to compute the same layout as the checks.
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
