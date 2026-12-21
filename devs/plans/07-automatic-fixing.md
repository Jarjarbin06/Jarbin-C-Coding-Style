# 07: Automatic fixing

Code:    sources/fixers/, sources/subcommands/check/fixing.py, sources/subcommands/check/interactive.py
Plans:   03-rule-system.md, 04-c-source-analysis.md, 06-diagnostic-system.md, 13-insights.md, 17-terminal-ui.md,
         18-addon-system.md, 20-language-frontends.md, 21-extension-registries.md, 25-inline-suppression.md,
         28-fix-coverage.md, 30-fix-speed.md
Checked: 2026-12-21
Status:  partial
Version: 2.0.0 (interactive fixing: 2.2.0; unsafe fixes: 3.0.0; proofs, renames, multi-file fixes: 3.4.0)
Prefix:  FIX-

Safe fixes: their model, applicability, conflicts, verification, writing, journal and rollback, and the interactive
review of fixes (`check --interactive`) shared with `jccs ui`.

## 1. Purpose and scope

`check --fix` rewrites source files to resolve findings that can be corrected mechanically; `check --fix --diff`
prints the changes without writing; `check --fix --interactive` asks before each fix. The guiding rule: a fix that
might change the behaviour of the program or surprise the author MUST NOT be applied automatically.

Non-goals: restructuring code, splitting functions, rewriting the text of comments, anything that needs semantic
understanding. Renaming identifiers, first excluded for its cross-file effects, ships in 3.4.0 as an unsafe fix proven
on its own edit, in one file or across the project (plan 28, FIXES-07, FIXES-08).

## 2. Fix model

`sources/fixers/model.py`:

```python
@dataclass(frozen=True, slots=True, order=True)
class Edit:
    start: int
    end: int
    replacement: str
    path: str = ""


@dataclass(frozen=True, slots=True)
class Fix:
    path: str
    rule_id: str
    check_id: str | None
    kind: str
    description: str
    edits: tuple[Edit, ...]
    applicability: FixApplicability
    diagnostic: Diagnostic = field(compare=False, repr=False)
    proofs: tuple[str, ...] = ()
    extra_edits: tuple[tuple[str, tuple[Edit, ...]], ...] = ()
```

- A `Fix` resolves one diagnostic. Its edits form an atomic group: applied together or not at all.
- Offsets are character offsets into the decoded text; `sources/fixers/verify.py:encode_text` maps back to bytes,
  keeping the BOM. The draft `Edit.path` moved to `Fix.path`.
- Plan 28 C6 (multi-file fixes, 3.4.0): `Edit.path` is an optional field again ("" for the file of the diagnostic) and
  `Fix.extra_edits` holds the edits of other files; such a fix is resolved, verified per file, applied, journalled,
  shown and rolled back as one unit (`devs/docs/sources/fixers.md` §4.5). `Fix.proofs` names the proofs the fix
  passed (plan 28 C2).
- A check names its fix primitive in its rule file (`fix.kind`, plan 03); `sources/fixers/registry.py:FIXERS` maps
  each vanilla name to a `Fixer`. A check without a fix costs nothing. 3.0.0: the fixer registry of plan 21 replaces
  the draft list `FIX_KINDS` (REG-05); fixers of addons register under qualified names (`python:sort_imports`), and
  each fixer declares the languages it supports (REG-11, section 6.1).
- Diagnostics carry only the applicability and the kind (plan 06, DIAG-01); `sources/fixers/engine.py:collect_fixes`
  builds the edits on demand.

## 3. Applicability (FIX-01)

| Level        | Applied by                     | Meaning                                                                                                | Examples                                                            |
|--------------|--------------------------------|--------------------------------------------------------------------------------------------------------|---------------------------------------------------------------------|
| `safe`       | `--fix`                        | The significant token stream is unchanged, or a named proof shows the same program (3.4.0, plan 28 C2) | trailing spaces, final newline, CRLF to LF, spacing, comment layout |
| `unsafe`     | `--fix --unsafe-fixes` (3.0.0) | Token stream changes but semantics are very likely kept                                                | braces around one-statement bodies, include guards, renames         |
| `suggestion` | never; shown in reports only   | Human judgement needed                                                                                 | rename a variable, shorten a function                               |

`sources/enums.py:FixApplicability` holds `none`, `safe` and `unsafe`; `suggestion` is not in the enum.
`sources/fixers/engine.py:FixOptions` applies `safe` by default, and `unsafe` too with `--unsafe-fixes` (FIX-08). A
review item (`Diagnostic.review`) is fixed only when its heuristic check declares a fix (plan 28, FIXES-11); manual
review items declare none.

## 4. Pipeline

`sources/fixers/engine.py:fix_project`, called by `sources/subcommands/check/fixing.py:run_fixes`:

1. Analyse files as in a normal `check` run.
2. Collect fixes from the diagnostics (`collect_fixes`); suppressed diagnostics (plan 25, 3.5.0) are excluded, and
   baselined ones (plan 06) once baselines are built. A fix with a named proof is checked alone here (plan 28 C2).
3. Select by applicability (`safe`, plus `unsafe` with `--unsafe-fixes`) and by the active rules (`--only`).
4. Resolve conflicts per file (section 5).
5. Apply the edits to an in-memory copy (`sources/fixers/conflicts.py:apply_edits`).
6. Verify the result (section 6). A rejected fix leaves its edits out and yields a `jccs/fix-rejected` diagnostic.
7. Iterate: re-analyse the touched files and repeat, up to `MAX_PASSES` (5) passes, until a fixpoint (FIX-03); a run
   that hits the cap is traced as "pass limit reached".
8. Write atomically (section 8), after the journal (section 9).
9. Report the diagnostics that remain after fixing; the summary counts the applied fixes.

`--diff` runs steps 1 to 7 for every file, prints a unified diff (`a/<path>`, `b/<path>`, 3 lines of context, files
in sorted order, `sources/fixers/diff.py:project_diff`) and writes nothing, not even a journal.

`--interactive` inserts a question between steps 7 and 8 (section 12).

## 5. Conflicting edits (FIX-04)

`sources/fixers/conflicts.py:resolve_conflicts`. Within one file, two edits conflict when their ranges overlap, or
when an insertion falls inside or at the edge of a replaced range (`conflicts`).

| Situation                                      | Resolution                                                                                                                                                              |
|------------------------------------------------|-------------------------------------------------------------------------------------------------------------------------------------------------------------------------|
| Identical edits (same range, same replacement) | Merged into one                                                                                                                                                         |
| Overlapping edits from different fixes         | Fix of higher priority kept: `safe` before `unsafe`, then `rule_id`, then start offset, then `check_id` and `kind`; the other fix dropped whole, in every file it edits |
| Two different insertions at the same offset    | Conflict (ambiguous order), resolved by priority as an overlap; insertions of one fix keep their order                                                                  |
| Groups whose union is invalid                  | Treated as overlap                                                                                                                                                      |

A dropped fix is not lost: the next pass re-analyses the file and the finding comes back if still relevant. The
policy is deterministic: repeated runs give identical output.

## 6. Verification (FIX-02)

After applying the edits in memory and before writing (`sources/fixers/engine.py:_try`):

| Check               | Applies to   | Pass condition                                                                                                                      | State       |
|---------------------|--------------|-------------------------------------------------------------------------------------------------------------------------------------|-------------|
| Whitespace only     | `safe` fixes | Token stream without layout tokens is identical, or the named proofs of the fixes hold (`sources/fixers/verify.py:whitespace_only`) | implemented |
| Syntax health       | all          | Parse error regions do not increase; function count unchanged (`verify.py:syntax_health`)                                           | implemented |
| Targeted effect     | all          | Findings of each fixed rule in the file strictly decrease                                                                           | implemented |
| No regressions      | all          | No rule gains a finding that no fix of the run clears (3.4.0, plan 28 C3, `engine.py:_regression`)                                  | implemented |
| Encoding round-trip | all          | Re-encoded with the original BOM; non-UTF-8 files are never fixed                                                                   | implemented |
| Idempotence         | test time    | Running the fixer on its own output changes nothing (plan 11)                                                                       | implemented |

- "Syntax health" uses the JCCS parser (plan 04), not tree-sitter.
- `sources/fixers/engine.py:fix_file` verifies all the fixes of a file together first; when the result is rejected,
  it retries fix by fix and keeps each fix that passes alone and with the ones already kept. In a batch that holds
  `unsafe` fixes, the `safe` fixes still pass the whitespace-only check, applied alone as one sub-batch, before the
  checks of the whole batch (plan 28, C1).
- A fix that cannot be verified MUST be rejected, never applied anyway.

### 6.1 Verification per language (3.0.0)

The checks above become per language (LANG-09, FIX-13):

- Each language frontend MAY provide a `Verifier` (`LanguageFrontend.verifier()`, plan 20 §8) with
  `same_program(before, after)` (the "whitespace only" check) and `health(unit)` (the "syntax health" check). The C
  verifier (`sources/languages/c/frontend.py:CVerifier`) wraps `whitespace_only` and `syntax_health`; since 3.4.0 its
  `same_program` also accepts the named proofs of the fixes of a batch (plan 28 C2). Make has
  `sources/languages/make/frontend.py:MakeVerifier` (plan 28 C11).
- A generic verifier is available to addons (`sources/languages/frontend.py:TokenVerifier`): equal sequences of
  significant tokens (non-trivia kinds and texts).
- Re-analysis of a fixed file passes the hints of the whole project (for C, the typedef names).
- A language without a verifier has no safe fix: a check with `fix = safe` on such a language is refused at rule
  load (REG-11); its fixers are accepted only with `fix = unsafe`, which `--fix` never applies (FIX-08).
- A fixer applies only to files of the languages it declares (`Fixer.languages`); a `fix.kind` whose fixer does not
  support the rule's language is a load error (plan 21 §6).
- Text fixers (`*` languages) on a language without a verifier are verified by the encoding round-trip, the targeted
  effect and the no-regression checks only, and stay `unsafe`.
- Addon fixers use the same engine, conflicts, journal and rollback; a fixer that raises becomes
  `jccs/internal-error` naming the addon (DIAG-15).

## 7. Safety invariants

1. Never write when parse error regions increase.
2. `safe` fixes never change non-whitespace tokens, except under a named proof checked on the fix (checked, not
   trusted).
3. Never touch files outside the project root (`sources/fixers/writer.py:inside`); never write through a symbolic
   link (`replace_file`).
4. Fix only files that are loaded, text and valid UTF-8 (`sources/fixers/verify.py:fixable_file`). Generated files
   (plan 04) are not detected yet.
5. Keep the file mode, the BOM and the end-of-line convention unless the purpose of the rule is to change it.
6. A write failure on one file does not stop the others; it prints `jccs: error: cannot rewrite <path>: <reason>` and
   the run exits 4 at the end. The draft `jccs/unreadable-file` diagnostic is not used for this.
7. A dirty git work tree is not refused: the files with uncommitted changes are traced as warnings
   (`sources/subcommands/check/fixing.py:dirty_files`); the journal is the safety net.

## 8. Writing

`sources/fixers/writer.py:replace_file`:

- Write to a temporary file in the same directory, `fsync`, then `os.replace` (atomic on POSIX; JCCS supports Linux
  only).
- Keep the file mode. Ownership is not restored.
- Write only files whose bytes changed.
- Concurrent modification guard: the file MUST still have the content read at analysis time (SHA-256 compared);
  otherwise it is skipped and reported as "modified since it was read". The draft `(mtime, size, sha256)` triple is
  reduced to the hash.

## 9. Journal and rollback (FIX-05)

- Before the first write of a run, `sources/fixers/journal.py:create_journal` writes
  `.JCCS/fix-journal/<YYYYMMDDTHHMMSSZ>-<6 hex>/` with `originals/` (a copy of each original file) and
  `manifest.json` (`schema_version`, `generated_by`, `created`, and per file `path`, `sha256_before`,
  `sha256_after`, `rules`).
- A journal that cannot be written stops the run before any file is rewritten (exit 4, hint `--no-backup`).
- Retention: the 5 newest journals are kept (`JOURNAL_RETENTION`, not configurable); older ones are pruned when a
  journal is created.
- `--no-backup` skips the journal (CI sandboxes, git-managed trees).
- `check --rollback <ID|latest>` (`sources/fixers/journal.py:rollback`) restores a file only when its SHA-256 equals
  the recorded "after" hash; a file edited since is kept and reported, and the run exits 4. The value is required:
  an optional value would be ambiguous with positional paths.
- `.JCCS/.gitignore` covers `fix-journal/`.
- Git stays the recommended primary safety net; the journal serves trees without git and partial workflows.

## 10. Fix primitives

`sources/fixers/registry.py:FIXERS` maps each vanilla `fix.kind` to its fixer (`text.py`, `layout.py`, `tokens.py`,
`statements.py`, `comments.py`, `rename.py` and the other modules of `sources/fixers/`); `devs/docs/sources/fixers.md`
§5 lists them with their rule checks and applicability. Addon fixers register under qualified names (plan 21, REG-05).

The 2.x fixers (trailing spaces, blank lines, final newline, line endings, indentation, directive indentation,
spacing, braces, blank lines between functions and after declarations) are all `safe`. Since 3.4.0 (plan 28) safe
fixers may change tokens under a named proof, and unsafe fixers add documentation templates, include guards and
renames. The draft classes "re-indentation by nesting depth" and "header include guards" ship in 3.4.0 as
`reindent_line` (a review item fix of the heuristic `level` checks) and `insert_include_guard` (unsafe).

## 11. Interactions with other features

| Feature                            | Behaviour                                                                                                     |
|------------------------------------|---------------------------------------------------------------------------------------------------------------|
| `--changed-only`, positional paths | Only the analysed files are fixed                                                                             |
| Result cache                       | Verification re-analyses with fresh units, never the cache; the final analysis is stored in the cache         |
| `--baseline`                       | Baselined findings are never fixed (flag refused today)                                                       |
| `--ci`                             | `--fix` allowed with a notice on stderr; the exit code reflects the remaining findings                        |
| `--diff`                           | The exit code and `--report` artifacts reflect the findings before fixing; `--diff` needs a text `--format`   |
| `--exit-zero`                      | Same rules as `check`                                                                                         |
| Reports after `--fix`              | Describe the state after fixing: `Fixed: N fix(es) in M file(s)` in text, `summary.fixed` and `fixes` in JSON |
| Inline suppression                 | Suppressed findings are never fixed; a safe fix that changes a directive is rejected (plan 25, SUP-17, 3.5.0) |
| `--since-last` (K26)               | Compares the diagnostics left after the fixes with the last full run                                          |
| History (plan 13)                  | A `--fix` run records the state after fixing; `--diff` and `--rollback` runs are not recorded                 |
| Editors (plan 10)                  | `--stdin` with `--diff` gives code-action material; an editor never applies a fix without a user action       |
| `watch` (plan 14)                  | `--fix`, `--diff`, `--rollback`, `--interactive` refused (exit 2)                                             |

## 12. Interactive fixing (2.2.0)

### 12.1 Command

`jccs check --fix --interactive` (short `-i`) asks before each safe fix. It MUST give the same final files as
`--fix` when every answer is `y`.

Built in 2.2.0: `sources/fixers/interactive.py:fix_project_interactive` (the session),
`sources/subcommands/check/interactive.py:make_asker` and `fix_hunk` (the question), `run_fixes(..., ask=)` and
`FixRun.interrupted` in `sources/subcommands/check/fixing.py`. The deviations from this section are FIX-16 (writing at
the end of the session) and FIX-17 (questions on stderr). The shared session of section 12.6 is
`sources/fixers/session.py` (FIX-11).

### 12.2 Granularity and order

- The unit of a question is one `Fix` (one diagnostic, its atomic group of edits), shown as a unified diff hunk of
  that fix alone against the current in-memory text, with 3 lines of context and the location, code and message of
  its diagnostic.
- Files come in sorted path order; fixes within a file by start offset.
- Only fixes that pass verification alone (section 6) are offered; a fix that would be rejected is reported as
  `jccs/fix-rejected` and never asked.
- Fixes found by a later pass (enabled by accepted fixes) are asked in that pass. A fix answered `n` MUST NOT be
  asked again in later passes of the same run; it is identified by rule, check and location in the original file.

### 12.3 Answers

Prompt: `Apply? [y]es [n]o [a]ll in file [A]ll [q]uit [?]help`.

| Answer | Effect                                                                                      |
|--------|---------------------------------------------------------------------------------------------|
| `y`    | Accept this fix                                                                             |
| `n`    | Skip this fix; its diagnostic stays                                                         |
| `a`    | Accept this fix and every remaining fix of this file, later passes included, without asking |
| `A`    | Accept this fix and every remaining fix of every file, without asking                       |
| `q`    | Stop asking: the fixes accepted so far are written and journaled; the rest is skipped       |
| `?`    | Print the meaning of each answer, then ask again                                            |

Any other input, an empty line included, asks again. End of input on stdin behaves as `q`.

### 12.4 Writing, journal and interruption

- The accepted fixes of a file are verified together; when the set fails, it is reduced fix by fix as in
  `fix_file`, and the accepted fixes left out are reported as `jccs/fix-rejected`.
- Each file is written when its questions end, before the next file is asked; the journal MUST hold only the
  accepted edits: the journal is created with the first written file and its manifest is extended, atomically,
  before each later file is written. Built differently (FIX-16): the session keeps every accepted file in memory,
  then `run_fixes` creates one journal and writes the changed files when the session ends, as `--fix` does.
- `q`: files accepted so far, the current one included, are written and journaled; the run then reports and exits
  as `--fix` does (0 or 84 on the remaining findings).
- Ctrl-C: nothing is written for the current file; files written before stay written and journaled; exit 130. Built
  (FIX-16): the files finished before Ctrl-C are written and journaled after the interruption, the handler prints
  `jccs: interrupted: N file(s) fixed before Ctrl-C were kept` and exits 130 without report, status or history.
- `--no-backup`: no journal, as with `--fix`.
- `check --rollback latest` after an interactive run restores exactly the accepted edits.

### 12.5 Refusals and interactions

| ID    | Rule                                                                               | Result                                        |
|-------|------------------------------------------------------------------------------------|-----------------------------------------------|
| `K16` | `--interactive` without `--fix`                                                    | exit 2                                        |
| `K17` | `--interactive` with `--diff`, `--ci`, `--stdin`, `--stdin-filelist`, `--rollback` | exit 2                                        |
| `K18` | `--interactive` with `--super-silent` or `--extreme-silent`                        | exit 2                                        |
| `K19` | `--interactive` without a TTY on stdin and stdout                                  | exit 2, "--interactive needs a terminal"      |
| `K26` | `--since-last` with `--fix` or `--interactive`                                     | compares the diagnostics left after the fixes |

- `--diff` writes nothing, so a question has no effect: refused. `--stdin` and `--stdin-filelist` use stdin, which
  holds the answers.
- K19 is checked at run time, after the flag checks of plan 02.
- Questions and hunks go to stdout (the terminal); the report follows the last question. Colours follow
  `--no-color`. Built (FIX-17): questions and hunks go to stderr, so the report alone is on stdout; tabs of the hunk
  are shown as 4 spaces.
- `--interactive` has no config key and no environment variable (plan 05, section 8.1).

### 12.6 Shared fix session for `check -i` and `ui`

`jccs ui` (plan 17) offers the same review in its Fixes tab: a safe-fix preview diff with Apply and Skip, and a Fix
journal screen with rollback. Both front ends MUST use one fix session API in `sources/fixers/` that:

- runs the pipeline of section 4 and yields the verified fixes one by one;
- takes a decision per fix (accept, skip) and applies the accepted set with the verification of section 6;
- writes through `sources/fixers/writer.py:replace_file` and records through `sources/fixers/journal.py`.

`check -i` maps the answers of section 12.3 onto that API; `ui` maps clicks and keys. Neither writes a file nor a
journal by another path, so the invariants of sections 6 to 9 hold for both. `ui --watch` never applies a fix
without a user action.

Built: both front ends run `sources/fixers/interactive.py:fix_project_interactive`; `check -i` answers its `ask`
callback from the terminal (`make_asker`), `jccs ui` from the decisions of `sources/fixers/session.py:FixSession`
(`compute_fixes`, `FixDecisions.answer`). Both write through `sources/subcommands/check/fixing.py:run_fixes`
(`devs/docs/sources/fixers.md` §6.9).

## 13. Risks

| Risk                                                    | Impact            | Mitigation                                                               |
|---------------------------------------------------------|-------------------|--------------------------------------------------------------------------|
| A fix corrupts code                                     | Loss of trust     | Mandatory verification, token-stream invariant, journal, golden tests    |
| Fixes of different rules fight (indentation and braces) | Oscillation       | Pass cap, deterministic priority, conflict tests on a corpus             |
| Mixed line endings and encodings                        | Wrong rewrites    | Non-UTF-8 files never fixed; BOM kept; end-of-line rule owns conversions |
| Journal grows or leaks sources                          | Disk use, privacy | Retention of 5, `.JCCS/.gitignore`, `--no-backup`                        |
| Rule authors mark risky fixes `safe`                    | Bad edits         | Whitespace-only invariant checked on every fix, every fixture            |
| Interactive run interrupted between files               | Half-fixed tree   | Finished files written with one journal (FIX-16), `--rollback latest`    |
| Skipped fix reappears in a later pass                   | Repeated question | Skipped fixes remembered for the run (section 12.2)                      |

## 14. Decisions

| ID       | Topic                     | Decision                                                                                                     | Status                          |
|----------|---------------------------|--------------------------------------------------------------------------------------------------------------|---------------------------------|
| `FIX-01` | Applicability levels      | `safe`, `unsafe` in the enum; `suggestion` in the model only; `safe` applied, `unsafe` with `--unsafe-fixes` | partial                         |
| `FIX-02` | Verification              | Mandatory; unverifiable fixes rejected as `jccs/fix-rejected`                                                | implemented                     |
| `FIX-03` | Passes                    | Bounded fixpoint, up to 5 passes                                                                             | implemented                     |
| `FIX-04` | Overlaps                  | Deterministic priority; whole groups dropped                                                                 | implemented                     |
| `FIX-05` | Safety net                | Journal in `.JCCS/fix-journal/`, retention 5, `--no-backup`, `--rollback <ID\|latest>`                       | implemented                     |
| `FIX-06` | Writing                   | Atomic replace, keep mode, BOM and end of line; hash guard                                                   | implemented                     |
| `FIX-07` | Fix scope                 | Whitespace, layout and end-of-line class only (plan 03, section 4.1)                                         | superseded (FIXES-02, FIXES-12) |
| `FIX-08` | `--unsafe-fixes`          | With `--fix`, also apply `unsafe` fixes (no new parse error, effect check; counted apart)                    | implemented                     |
| `FIX-09` | Interactive fixing        | `check --fix -i`: one question per fix, answers `y n a A q ?`, TTY required                                  | implemented                     |
| `FIX-10` | Interactive journal       | Journal holds the accepted edits only; files written per file; Ctrl-C exits 130                              | superseded (FIX-16)             |
| `FIX-11` | Fix session API           | One API in `sources/fixers/` for `check -i` and `ui`                                                         | implemented                     |
| `FIX-12` | Interactive details       | Empty line asks again; end of input is `q`; skipped fixes not asked again                                    | implemented                     |
| `FIX-13` | Verification per language | `Verifier` per frontend; C verifier unchanged; generic token verifier for addons (LANG-09)                   | implemented                     |
| `FIX-14` | Fixer languages           | Fixers declare languages; a fix kind on an unsupported language is a load error (REG-11)                     | implemented                     |
| `FIX-15` | Safe needs a verifier     | No verifier for a language: `fix = safe` refused at load; only `unsafe` fixers (REG-11)                      | implemented                     |
| `FIX-16` | Interactive writing       | Files written and journaled once, when the session ends; Ctrl-C keeps the finished files                     | implemented                     |
| `FIX-17` | Interactive streams       | Questions, hunks and help on stderr; the report alone on stdout                                              | implemented                     |

## 15. Invariants and limits

INVARIANT: `safe` fixes never change the non-whitespace token stream unless a named proof of the fix holds
           (`sources/fixers/verify.py:whitespace_only`, `stream_proof`; plan 28 C2); the verifier of the file's
           language decides (FIX-13).
INVARIANT: a language without a verifier never gets a safe fix (FIX-15, `JT_LANG_JCCS_Verifier`).
INVARIANT: a fix group is applied whole or not at all (`sources/fixers/conflicts.py:resolve_conflicts`).
INVARIANT: no file is rewritten when its journal cannot be written (`sources/subcommands/check/fixing.py:run_fixes`).
INVARIANT: `--diff` writes no file and no journal (`sources/subcommands/check/fixing.py:run_fixes`).
INVARIANT: a file changed since it was read is never overwritten (`sources/fixers/writer.py:replace_file`).
INVARIANT: rollback never overwrites a file edited after the fix (`sources/fixers/journal.py:rollback`).
INVARIANT: `--interactive` writes exactly the accepted edits, and the journal restores them (FIX-16).
INVARIANT: `watch` and `ui` never apply a fix without a user action; every fix goes through the journal (FIX-11).
LIMIT:     generated files are not detected and may be fixed.
LIMIT:     file ownership is not restored after a rewrite.
LIMIT:     journal retention is fixed at 5.
LIMIT:     an interactive question shows one fix alone; its final text may differ when later fixes touch nearby lines.
LIMIT:     an interactive session writes nothing before it ends: a crash during the questions loses every answer.
LIMIT:     a fix answered `n` is identified by its location in the current pass, not in the original file; a later
           pass of the same file can ask it again when accepted fixes moved it.
TODO:      `suggestion` applicability, shown in reports and never applied; `FixApplicability` has no such value
           (FIX-01).
TODO:      worked examples of the conflict policy and the list of whitespace tokens in `devs/docs/sources/fixers.md`.

## 16. Open questions

1. Should `--fix` refuse files with uncommitted changes unless forced? Today it warns in the trace only.
2. Should `--interactive` offer `e` (edit the hunk in `$EDITOR`)? It would break the whitespace-only invariant.
3. Should the journal retention become a config key (plan 05)?
