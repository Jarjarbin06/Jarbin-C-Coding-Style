# 32: Team adoption

Code:    sources/subcommands/check/, sources/engine/api.py, sources/diagnostics/, sources/outputs/codeclimate/,
         sources/outputs/checkstyle/, sources/outputs/registry.py, sources/setup/info.py, sources/configs/,
         sources/ui/controls.py
Plans:   02-cli-specification.md, 05-configuration-system.md, 06-diagnostic-system.md, 08-output-and-reporting.md,
         09-performance.md, 10-integrations.md
Checked: 2026-12-22
Status:  accepted
Version: 3.8.0
Prefix:  TEAM-

TEAM-01 to TEAM-04 are implemented in 3.8.0 (section 8); TEAM-05 is accepted and not built.

What makes JCCS usable on an existing project and in a team's CI from the first day: a baseline of the known findings,
findings limited to the changed lines, the GitLab and Checkstyle report formats, a CI cache key, and the
`.editorconfig` of the project. It ships in 3.8.0, planned for three working days (until Thursday 2026-12-24).

## 1. Purpose and scope

In scope: IDEAS 1.1 (`--baseline`), 2.1 (findings of the changed lines), 2.2 (`codeclimate`), 2.5 (`checkstyle`), 2.4
(CI cache key) and 3.4 (`.editorconfig`), in that order of priority. Every step is a release on its own: what the
three days do not reach moves to plan 34 (section 9) unchanged.

Out of scope: new languages (they wait for user feedback), French messages (IDEAS 6.2: an upkeep cost per rule), the
moulinette format (IDEAS 6.1: the official output is not available, only the internal website), `jccs lsp` and
`jccs format` (plan 34).

Reused, not rebuilt:

- Fingerprints: `sources/diagnostics/fingerprint.py:assign_fingerprints` (rule, path, line text normalised without
  its directive comments, occurrence index): they survive line shifts, as `--since-last` already relies on.
- File selection: `--changed-only <git-ref|:staged>` (`sources/utils/git.py:changed_files`), and the git runner
  `sources/utils/git.py:git_run`.
- Report formats: `sources/outputs/registry.py` (`ReportFormat`, `FORMAT_BY_EXTENSION`, `--report FORMAT:PATH`).
- Result cache: `sources/cache/fingerprint.py:run_fingerprint`.

## 2. Baseline (TEAM-01, IDEAS 1.1)

- `jccs check --baseline-write <path>` runs the check and writes every finding of the run (not the review items, not
  the suppressed findings) to `<path>`; the exit code is `0` when the file is written.
- `jccs check --baseline <path>` hides every finding whose fingerprint is in the file: they are not shown, not counted
  by `--max-errors`, `--fail-on` or the exit code, and not in the reports. A summary line says
  `Baseline: 120 known finding(s) hidden, 4 fixed (run --baseline-write to prune them)`.
- `[jccs] baseline = <path>` in `jccs.ini` sets the file for every run of the project (relative to the project root);
  `--no-baseline` turns it off for one run. The flag wins over the key.
- File: JSON, `{"schema_version": 1, "jccs_version", "created", "findings": [{"fingerprint", "rule", "path"}]}`,
  sorted by path then rule, one finding per line so that a diff of the file is readable. `BASELINE_SCHEMA_VERSION` = 1,
  recorded in `devs/docs/schemas.md`.
- A fingerprint matches once per entry: two identical findings in the file hide two in the run, a third is new
  (the occurrence index of the fingerprint already says so).
- `--fix` with `--baseline`: fixes apply to every finding (a fix of a known finding is welcome); the summary counts
  the fixed known findings, and `--baseline-write` after the fix prunes them.
- JSON report: `summary.baseline` (`path`, `hidden`, `fixed`); SARIF: hidden findings get `baselineState:
  "unchanged"` only when `--baseline` is given, never written as new. `JSON_SCHEMA_VERSION` bumped once for 3.8.0.
- Refused (exit `2`): `--baseline` with `--baseline-write`, `--baseline` with `--since-last`, `--stdin` with
  `--baseline-write`. A missing or invalid baseline file is exit `3` with the path and the reason.
- UI: console only (UIC-07 list) in 3.8.0; the Findings tab gets it in plan 34.

## 3. Findings of the changed lines (TEAM-02, IDEAS 2.1)

- `jccs check --changed-lines <git-ref|:staged>` reports only the findings on the lines that `git diff --unified=0`
  shows as added or changed since the ref (`:staged`: the index). It implies `--changed-only` with the same value
  (only touched files are analysed), except for the rules of project scope, which still see the whole project and
  report only on the touched files.
- A finding counts as changed when its span (`line` to `end_line`) overlaps a changed line: a function grown too long
  by a new line is reported. A file-level finding (line `0` or `1` with no span) counts when the file is new.
- Renamed files: `git diff -M`; the lines of the new path count. Outside a git work tree: exit `4` with a hint, like
  `--changed-only`.
- It composes with `--baseline` (both filters apply) and with every report format; the summary says
  `Changed lines: 3 file(s), 42 line(s) since origin/main`.
- Pre-commit hook and GitHub Action: a documented `--changed-lines :staged` (hook) and `--changed-lines
  origin/${{ github.base_ref }}` (Action input `changed-lines`).

## 4. Report formats (TEAM-03, IDEAS 2.2 and 2.5)

- `--format codeclimate` (`-f codeclimate`, `--report codeclimate:<path>`): the JSON array GitLab Code Quality reads,
  one object per finding: `description` (code and message), `check_name` (rule code), `fingerprint` (the JCCS
  fingerprint), `severity` (fatal `blocker`, major `major`, minor `minor`, info `info`), `location.path` and
  `location.lines.begin`. Review items are left out unless `--min-severity info` shows them.
- `--format checkstyle` (`--report checkstyle:<path>`): Checkstyle XML, one `<file name>` per path, one `<error line
  column severity message source>` per finding (severity: fatal and major `error`, minor `warning`, info `info`;
  `source` the qualified rule ID).
- `FORMAT_BY_EXTENSION` is unchanged (`.json` and `.xml` stay json and junit): these formats need their name.
- Each format is a package under `sources/outputs/` with its renderer and an XML or JSON well-formedness test;
  `docs/reference/report-formats.md`, `docs/integrations/ci-gitlab.md` (Code Quality artifact) and
  `ci-other.md` (Jenkins Warnings NG) get the snippet.

## 5. CI cache key (TEAM-04, IDEAS 2.4)

- `jccs info --cache-key` prints one line: a hash of the JCCS version, the versions of the enabled addons, the
  project configuration (`jccs.ini`, rule files, presets) and `run_fingerprint`; the same inputs give the same key on
  every machine.
- The result cache MUST NOT depend on the absolute path of the project: a test copies a warm project to another
  directory and checks that the second run is served from the cache.
- `docs/integrations/ci-github.md` (`actions/cache` with `key: jccs-${{ steps.jccs.outputs.key }}`) and
  `ci-gitlab.md` (`cache: key: files:` or the printed key) get the snippet.

## 6. `.editorconfig` (TEAM-05, IDEAS 3.4)

- When `jccs.ini` does not set the matching setting, JCCS reads the `.editorconfig` files from the file's folder up to
  the project root (`root = true` stops), with their glob sections: `indent_style`, `indent_size`, `tab_width`,
  `max_line_length`, `trim_trailing_whitespace`, `insert_final_newline`, `end_of_line`.
- They map to the settings that already exist: the indentation of the fixes (`IndentStyle`), the line length
  arguments of the line-length rules, and the final newline and trailing whitespace checks.
- The ruleset wins over `.editorconfig` where it imposes a value (Epitech: spaces, tab width 4, 80 columns): the
  conflict is reported once per run as a notice (`.editorconfig sets indent_size = 2; the epitech ruleset uses 4`).
- `jccs.ini` wins over both: `[jccs] editorconfig = false` turns the reading off.
- Reader: a small INI-like parser with the editorconfig globs (`*`, `**`, `?`, `[...]`, `{a,b}`), in
  `sources/configs/editorconfig.py`; no new dependency.

## 7. Order of work and days

| Day        | Work                                                              | Done when                                   |
|------------|-------------------------------------------------------------------|---------------------------------------------|
| 1          | TEAM-01 baseline: flags, key, file, filter, reports, tests, docs  | `JT_APPLICATION` baseline tests, docs pages |
| 1-2        | TEAM-02 changed lines: diff parser, filter, hook and Action docs  | Tests on a scratch git repository           |
| 2          | TEAM-03 two formats; TEAM-04 cache key and path independence      | Format tests, a copied project served warm  |
| 3          | TEAM-05 `.editorconfig` if time allows; else moved to plan 34     | Reader tests, conflict notice               |
| 3          | Gate: `make tests`, `make tests-addons`, `make fuzz`, `make bench` | Everything green, both ✘ and ☢ checked      |
| 3          | Release 3.8.0 (`/release 3.8.0`), addons unchanged                | Published before Thursday                   |

Each step follows the project rule: code, JarTests, documentation, `CHANGELOG.md`, `flags-status.xit`, the UI
control registry (a new flag needs a control or a console-only row: `JT_UI_JCCS_Coverage`).

## 8. Decisions

| ID        | Topic         | Decision                                                                                          | Status      |
|-----------|---------------|---------------------------------------------------------------------------------------------------|-------------|
| `TEAM-01` | Baseline      | Fingerprints of the findings in a JSON file; flags, `[jccs] baseline` key, prune by writing again | implemented |
| `TEAM-02` | Changed lines | `--changed-lines <ref|:staged>`: span overlap with `git diff -U0`; implies `--changed-only`       | implemented |
| `TEAM-03` | Formats       | `codeclimate` and `checkstyle` renderers; named formats only, no extension inference              | implemented |
| `TEAM-04` | CI cache      | `jccs info --cache-key`; result cache independent of the project path (tested)                    | implemented |
| `TEAM-05` | Editorconfig  | Read when `jccs.ini` is silent; the ruleset wins and the conflict is a notice                     | accepted    |

## 9. Plan 34 (after 3.8.0, without the time limit)

Not planned in detail here; the order and the starting points for whoever continues:

1. `jccs format` (IDEAS 5.1): every safe layout fixer to a fixpoint, `--check` for CI; the fuzzer of plan 31 already
   checks idempotence and `same_program`, so it is the test bed.
2. `jccs lsp` (IDEAS 3.1): stdio JSON-RPC, diagnostics on open and change (one in-memory project per workspace, the
   incremental passes of plan 30 FIXSPEED-07 as the model), code actions from `collect_fixes`, hover from `explain`,
   formatting from item 1. A small VS Code extension that only starts the server.
3. The baseline in the Findings tab of `jccs ui`; `.editorconfig` if TEAM-05 slipped.
4. IDEAS 6.1 (moulinette) only if the official output format becomes available.

## 10. Invariants and limits

INVARIANT: a run with `--baseline` hides exactly the findings whose fingerprint is in the file, once per entry; the
           other findings, the review items and the exit code are those of a run without it on the same new findings.
INVARIANT: `--changed-lines` never hides a finding whose span overlaps a changed line.
INVARIANT: the result cache gives the same hits for a project copied to another directory.
LIMIT:     a finding whose line text changed is new for the baseline, even when only its indentation changed (the
           normalised text ignores whitespace runs, not the words).
LIMIT:     `--changed-lines` does not see a finding caused by a change elsewhere when its own span is unchanged (a
           prototype edited in a header that makes a call in an unchanged file wrong).

## 11. Open questions

1. Should `--baseline-write` keep the entries of findings that a `--changed-lines` run did not analyse? Answered in
   3.8.0: the two flags are refused together (`--changed-lines` conflicts with `--baseline-write`, exit `2`).
