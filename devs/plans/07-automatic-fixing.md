# 07 — Automatic Fixing

|                     |                                                            |
|---------------------|------------------------------------------------------------|
| **Status**          | v0.2 — implemented (safe fixes, `--fix`, `--diff`, journal) |
| **Date**            | 2026-11-30                                                 |
| **Depends on**      | 03 Rule system, 04 C source analysis, 06 Diagnostic system |
| **Feeds**           | 08, 09, 10, 11                                             |
| **Decision prefix** | `FIX-`                                                     |

> **Implementation note (2026-12-03).** "Syntax health" uses the JCCS parser (`sources/fixers/verify.py:syntax_health`:
> parse error regions must not increase, function count unchanged), not tree-sitter.

## 1. Purpose and scope

Roadmap definition: *define safe fixes, fix applicability, conflicting edits, previews, backups and rollback.*

`check --fix` and `check --fix --diff` (from `flags.md`) rewrite source files to resolve findings that can be corrected **mechanically**. The guiding rule: **a fix that might change program behaviour or surprise the author is not applied automatically.**

**Non-goals (v1):** renaming identifiers (cross-file effects), restructuring code, splitting functions, rewriting comments, anything requiring semantic understanding.

## 2. Fix model

```python
@dataclass(frozen=True, slots=True)
class Edit:
    path: str
    start: int            # character offset in the decoded text
    end: int
    replacement: str

@dataclass(frozen=True, slots=True)
class Fix:
    description: str
    edits: tuple[Edit, ...]          # all-or-nothing group
    applicability: Literal["safe", "unsafe", "suggestion"]
    rule_id: str
```

- A `Fix` is attached to a `Diagnostic` (plan 06). Its edits form an **atomic group**: applied together or not at all.
- Offsets are character offsets into the decoded text; the writer maps back to bytes using the original encoding, BOM and EOL style (plan 04).
- Rules declare `fixable = none | safe | unsafe` in metadata (plan 03); a rule that never emits fixes costs nothing.

## 3. Applicability (FIX-01)

| Level        | Applied by                                | Meaning                                                                       | Examples                                                                                                          |
|--------------|-------------------------------------------|-------------------------------------------------------------------------------|-------------------------------------------------------------------------------------------------------------------|
| `safe`       | `--fix`                                   | Whitespace/layout only; the non-whitespace token stream is provably unchanged | trailing spaces, final newline, CRLF -> LF, tabs -> spaces in leading indentation, spacing after `,` and keywords |
| `unsafe`     | `--fix --unsafe-fixes` *(candidate flag)* | Token stream changes but semantics are very likely preserved                  | adding braces around single-statement bodies, adding an include guard                                             |
| `suggestion` | never; shown in `--diff`/reports only     | Human judgement needed                                                        | rename a variable, shorten a function                                                                             |

v1 ships **only `safe` fixes** (FIX-07). `unsafe` and `suggestion` exist in the model so rules can start emitting them later without schema changes.

## 4. Pipeline

1. **Analyze** files as in a normal `check` run (plan 01 phases 7-9).
2. **Collect** fixes from active diagnostics (not baseline/suppressed ones).
3. **Select** by applicability (`safe` by default) and by `--only` rule selection.
4. **Resolve conflicts** per file (section 5).
5. **Apply** edits in reverse offset order to an in-memory copy.
6. **Verify** the result (section 6). If verification fails, the file is left untouched and a `jccs/fix-rejected` info diagnostic explains why.
7. **Iterate**: re-analyze touched files and repeat up to 5 passes until a fixpoint, because one fix can expose or enable another (FIX-03). Passes beyond the cap are reported.
8. **Write** atomically (section 8).
9. **Report**: the final diagnostics are those that **remain** after fixing; fixed counts go in the summary.

`--diff` runs steps 1-6 for every file, prints a unified diff (`a/<path>`, `b/<path>`, 3 context lines, deterministic file order) to stdout, **writes nothing and creates no journal**.

## 5. Conflicting edits (FIX-04)

Within one file, edits conflict when their ranges overlap or touch ambiguously (same insertion point).

| Situation                                                                   | Resolution                                                                                                                                                                  |
|-----------------------------------------------------------------------------|-----------------------------------------------------------------------------------------------------------------------------------------------------------------------------|
| Identical edits (same range, same replacement)                              | Merge into one                                                                                                                                                              |
| Overlapping edits from different fixes                                      | Keep the fix with the higher priority: `safe` before `unsafe`; then rule order by `rule_id`; then earlier start offset. Drop the other **whole group** (never half a group) |
| Two insertions at the same offset                                           | Allowed; order by `rule_id`, then fix order                                                                                                                                 |
| Fix groups whose union is invalid (e.g. one deletes the line another edits) | Treated as overlap                                                                                                                                                          |

Dropped groups are not lost: the next pass re-analyzes the file and the finding reappears if still relevant. The conflict policy is deterministic so repeated runs produce identical output.

## 6. Verification (FIX-02 — mandatory, not optional)

After applying edits to the in-memory copy and before writing:

| Check                     | Applies to   | Pass condition                                                                        |
|---------------------------|--------------|---------------------------------------------------------------------------------------|
| Whitespace-only invariant | `safe` fixes | Token stream with whitespace/newline tokens removed is **identical** before and after |
| Syntax health             | all          | tree-sitter error-node count does not increase; function count unchanged              |
| Targeted effect           | all          | The diagnostic that produced the fix no longer fires at that location                 |
| No regressions            | all          | No **new** diagnostics of the same rule appear                                        |
| Encoding round-trip       | all          | File re-encodes to bytes with the original encoding/BOM/EOL conventions               |
| Idempotence (test-time)   | all          | Running the fixer on its own output changes nothing (plan 11)                         |

A fix that cannot be verified is rejected, never "applied anyway".

## 7. Safety invariants

1. Never write when parse-error regions increase.
2. `safe` fixes cannot change non-whitespace tokens (checked, not trusted).
3. Never touch files outside the analysis root; never write through symlinks.
4. Skip generated files (plan 04) and files above the size cap.
5. Preserve file mode, trailing-newline convention (unless a rule's purpose is to change it), BOM, and dominant EOL style.
6. Permission or I/O failures on one file do not abort the others; they become `jccs/unreadable-file` diagnostics and the run exits 4 at the end if anything could not be written.
7. Working tree dirty? Warn on stderr (verbose) but proceed; the journal provides the safety net (section 9).

## 8. Writing

- Write to a temporary file in the same directory, `fsync`, then `os.replace` — atomic on POSIX; best-effort on Windows.
- Preserve ownership/mode where possible.
- Files are written only if their bytes actually changed.
- Concurrent modification guard: record `(mtime, size, sha256)` when reading; if it changed before writing, skip the file and report it.

## 9. Backups and rollback (FIX-05)

> **Implemented (2026-12-02).** Journal at `.JCCS/fix-journal/<YYYYMMDDTHHMMSSZ>-<6 hex>/` (originals under `originals/`, `manifest.json` with the SHA-256 before/after and the rules applied); the 5 most recent are kept. `--no-backup` skips it. `check --rollback <ID|latest>` takes a required value (an optional one would be ambiguous with positional paths); it restores a file only when its SHA-256 equals the recorded "after" hash, reports files edited since as kept, and exits 4 in that case. `--fix --diff` replaces the report on stdout (or `--output`) with the diff; `--report` artifacts describe the state before fixing, like the exit code; `--diff` cannot be combined with a non-text `--format`. After `--fix`, reports describe the state after fixing: `Fixed: N fix(es) in M file(s)` in text, `summary.fixed` and a `fixes` array in JSON; rejected fixes become `jccs/fix-rejected` info diagnostics that never count.

- Before the first write of a run, create a **fix journal**: `.jccs/fix-journal/<UTC-timestamp>-<short-id>/` holding a copy of each original file and `manifest.json` (path, sha256 before, sha256 after, rules applied, JCCS version).
- **Rollback** restores originals from a journal after verifying each current file's sha256 equals the recorded "after" hash; a file edited since is **not** overwritten (reported instead). Candidate command surface: `check --rollback [journal-id]` (plan 02, section 9.2).
- Retention: keep the last 5 journals (configurable); delete older ones at the start of the next fixing run.
- `--no-backup` (candidate) skips the journal, for CI sandboxes and git-managed trees.
- The journal directory is git-ignored by the default `.gitignore` snippet shipped in docs.
- Git remains the recommended primary safety net; the journal exists for non-git trees and for `git add -p`-style partial workflows.

## 10. Catalog of fix classes for v1

| Fix class                                    | Mechanism                                     | Applicability                                | Verification emphasis                |
|----------------------------------------------|-----------------------------------------------|----------------------------------------------|--------------------------------------|
| Trailing whitespace                          | Strip at end of line                          | safe                                         | token stream, targeted effect        |
| Trailing blank lines / missing final newline | Normalize file ending                         | safe                                         | encoding round-trip                  |
| Line endings                                 | Convert to LF (or configured)                 | safe                                         | encoding round-trip, mixed-EOL files |
| Indentation characters                       | Tabs <-> spaces in leading whitespace         | safe                                         | token stream unchanged               |
| Operator/keyword/comma spacing               | Insert/remove single spaces                   | safe                                         | token stream unchanged               |
| Brace placement                              | Move `{` to configured line                   | safe if whitespace-only                      | syntax health                        |
| Re-indentation by nesting depth              | Recompute leading whitespace from syntax tree | safe once proven on corpus; otherwise unsafe | needs L3; corpus regression          |
| Header include guard                         | Insert/rename guard                           | unsafe                                       | syntax health                        |
| Everything else                              | —                                             | not fixable in v1                            | —                                    |

The exact rule-to-fix mapping is finalized together with the rule list (plan 03).

## 11. Interactions with other features

| Feature                            | Behaviour                                                                                                                       |
|------------------------------------|---------------------------------------------------------------------------------------------------------------------------------|
| `--changed-only`, positional paths | Only those files are fixed                                                                                                      |
| `--cache`                          | Entries for rewritten files are invalidated naturally (content hash changes)                                                    |
| `--baseline`                       | Baselined findings are never fixed                                                                                              |
| `--ci`                             | `--fix` is allowed but emits a notice; the exit code reflects **remaining** findings                                            |
| `--diff`                           | Exit code reflects the findings **before** fixing (so CI can fail on "would change")                                            |
| `--exit-zero`                      | Same rules as `check`                                                                                                           |
| `--format`                         | Reports describe the post-fix state; `data.fixed` lists applied fixes (plan 08)                                                 |
| Inline suppression                 | Suppressed findings are not fixed                                                                                               |
| Editors (plan 10)                  | `--stdin` + `--diff` provides code-action material; fixes are never applied by the editor integration without the user's action |

## 12. Decisions register

| ID     | Decision             | Options                                 | Recommendation                                 | Status   |
|--------|----------------------|-----------------------------------------|------------------------------------------------|----------|
| FIX-01 | Applicability levels | Single level / safe, unsafe, suggestion | Three levels; v1 emits `safe` only             | Proposed |
| FIX-02 | Verification         | Trust rules / mandatory pipeline        | Mandatory; reject unverifiable fixes           | Proposed |
| FIX-03 | Passes               | Single pass / bounded fixpoint          | Up to 5 passes                                 | Proposed |
| FIX-04 | Overlaps             | First wins / deterministic priority     | Deterministic priority; drop whole groups      | Proposed |
| FIX-05 | Safety net           | Git only / journal                      | Journal by default (opt-out) plus git guidance | Accepted: journal in `.JCCS/fix-journal/`, retention 5, `--no-backup`, `--rollback <ID\|latest>` |
| FIX-06 | Writing              | In-place / atomic replace               | Atomic replace, preserve mode/encoding/EOL     | Proposed |
| FIX-07 | v1 fix scope         | Broad / whitespace class                | Whitespace/layout/EOL class only               | Accepted (plan 03, section 4.1) |

## 13. Risks

| Risk                                                         | Impact            | Mitigation                                                                      |
|--------------------------------------------------------------|-------------------|---------------------------------------------------------------------------------|
| A fix corrupts code                                          | Loss of trust     | Mandatory verification, token-stream invariant, journal, extensive golden tests |
| Fixes of different rules fight each other (indent vs braces) | Oscillation       | Pass cap, deterministic priority, conflict tests on corpus                      |
| Mixed line endings and encodings                             | Wrong rewrites    | Dominant-EOL policy, encoding round-trip check                                  |
| Journal grows or leaks sources                               | Disk use, privacy | Retention limit, git-ignore guidance, `--no-backup`                             |
| Rule authors mark risky fixes `safe`                         | Bad edits         | `safe` requires the whitespace-only invariant to hold in CI for every fixture   |

## 14. Planning tasks and exit criteria

- [ ] Finalize the `Edit`/`Fix` schema and offset conventions with plan 04.
- [ ] Specify the conflict-resolution algorithm with worked examples.
- [ ] Define the whitespace-only invariant check precisely (which tokens count as whitespace).
- [ ] Specify the journal manifest and rollback command semantics.
- [ ] Decide which candidate flags enter v1 (`--unsafe-fixes`, `--no-backup`, `--rollback`).
- [ ] Build golden before/after fixtures and idempotence tests (plan 11).

**Exit criteria:** fix model and verification list frozen; list of v1 fixable rules agreed; rollback semantics approved.

## 15. Open questions

1. Is a journal worth its complexity for a tool used mostly inside git repositories?
2. Should `--fix` refuse to run on files with uncommitted changes unless forced?
3. Should unsafe fixes exist at all in v1 of the *model*, or be introduced when the first one appears?
