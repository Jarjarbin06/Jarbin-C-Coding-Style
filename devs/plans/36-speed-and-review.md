# 36: Speed, review and precision

Code:    sources/engine/incremental.py, sources/cache/, sources/engine/runner.py, sources/diagnostics/,
         sources/ui/tabs/findings/, sources/ui/overlays/run_panel.py, sources/configs/editorconfig.py,
         sources/watch/poller.py, sources/cli/completion.py, sources/outputs/html/, sources/insights/,
         sources/analysis/parser.py, sources/integrations/review/, action.yml, scripts/corpus.py
Plans:   09-performance.md, 25-inline-suppression.md, 26-check-speed.md, 28-fix-coverage.md, 30-fix-speed.md,
         32-team-adoption.md, 35-update-notice.md
Checked: 2026-12-22
Status:  accepted
Version: 3.9.0
Prefix:  POLISH-

JCCS 3.9.0 makes a warm check of a large project fast again, finishes what 3.8.0 left console-only, and adds four
features without a new language: fix suggestions in pull request reviews, a history in the HTML report, type names in
the C parser, and a corpus gate before each release.

## 1. Purpose and scope

In scope, in this order of priority:

1. the result cache misses unchanged files on a warm run (section 2, POLISH-01);
2. the end of a cold run is slow: suppression directives and fingerprints (section 3, POLISH-02);
3. the baseline and `--changed-lines` in `jccs ui` (section 4, POLISH-03);
4. `.editorconfig`, TEAM-05 of plan 32 (section 5, POLISH-04);
5. small leftovers of 3.8.0 (section 6, POLISH-05);
6. review comments with fix suggestions, IDEAS 2.3 (section 7, POLISH-06);
7. the HTML report with history, IDEAS 6.4 (section 8, POLISH-07);
8. the C parser reads type names, IDEAS 1.6 (section 9, POLISH-08);
9. the real-world corpus gate, IDEAS 1.3 (section 10, POLISH-09).

Out of scope: new languages (they wait for user feedback), `jccs format` and `jccs lsp` (plan 34), `jccs addons new`
(IDEAS 7.2), French messages (IDEAS 6.2), the moulinette format (IDEAS 6.1).

## 2. Cache misses on a warm run (POLISH-01)

Measured on 2026-12-22 on the JCCS repository (2 166 files, 899 counted): two runs in a row without any change served
only 854 to 1 562 files from the result cache; the others were checked again, about 6 s of the 13 s of a run.

- First, explain it. Instrument `run_with_cache` (`sources/engine/incremental.py`) with a debug trace of the reason of
  each miss (`JCCS_DEBUG_CACHE=1`, stderr): no entry for the path, entry with another file key, entry unreadable. Then
  compare the parts of the file key (`_file_keys`, `PlanSigner`) of the same file between two runs: run fingerprint,
  analysis settings, dependency digest, addon hints, directives signature.
- Hypotheses to check, in this order: the keys of the files of an addon language depend on something that changes
  between runs (project files such as `pyproject.toml` read with a time, an unordered set rendered as text, the
  environment of the run: `JCCS_GLOBAL_DIR`, `[addons] disable`); a file is stored under a key computed after a change
  of the project context (a file whose dependencies are resolved in another order); the pool stores the results of a
  batch under the keys of another one; entries evicted by a size or count limit.
- The fix is whatever the trace shows; the plan only fixes the outcome. Runs with another environment (global
  directory, disabled addons) keep their own entries (answered question 1): only a key that changes between two runs
  of the same environment is a bug.
- Done when: two runs in a row on an unchanged repository give `cache_hits == scanned` (the JSON report), for the JCCS
  repository and for a generated project of 400 C files with the python addon enabled, serial and with `-p 4`. A
  JarTest of the `ENGINE` group runs twice on a mixed C and Python project and asserts it; `make bench` gets a warm
  workload whose baseline records the hits.

## 3. End of a cold run (POLISH-02)

Measured on 2026-12-22 on the same repository without cache: `Finishing` reads the suppression directives of every
analysed file for about 9 s, then `assign_fingerprints` takes 0.8 s for 133 000 findings.

- Directives: `apply_suppressions` reads the directives of every analysed file. It MUST read only the files that hold a
  directive marker (`may_hold_directives`, already used by the cached run) and the files with findings; a file whose
  content has no `jccs:` and no native form gives no directive and is skipped without a parse. When the files to read
  are many, they are read by the worker processes of the run (the pool of plan 26 already has the contents).
- Fingerprints: `assign_fingerprints` builds every final diagnostic again, which re-runs `Diagnostic.__post_init__`
  (escaping of the message). It MUST build the diagnostic with the fingerprint in one step (a private constructor
  that skips the escaping of text already escaped), and normalise each line once (already done).
- Done when: the cold run of the JCCS repository spends less than 2 s in `Finishing`; the fingerprints and the report
  digest are identical before and after (`make bench` digests unchanged).

## 4. Baseline and changed lines in `jccs ui` (POLISH-03)

3.8.0 applies `[jccs] baseline` to the runs of `jccs ui` but offers nothing else (plan 32, UIC-07 rows).

- Run panel, Advanced: a `Baseline` field (file picker, relative to the project root, empty for none) giving
  `--baseline`, a `No baseline` check box (`--no-baseline`), and a `Changed lines since` field with the ref picker of
  `Changed since` (`--changed-lines`); the two changed fields exclude each other, as the flags do.
- Findings tab: a `Known` toggle (`k`) shows the findings the baseline hid, dimmed, with `known` in a column; the
  Overview gets a `KNOWN` tile next to `NEW`.
- Project > Maintenance: `Write baseline (b)` runs `--baseline-write` to the configured file (or asks for a path), with
  a confirmation that names how many findings it will hold.
- The console-only rows of these flags leave `CONSOLE_ONLY_FLAGS` (UIC-07) for controls; `JT_UI_JCCS_Coverage` keeps
  the registry honest.

## 5. `.editorconfig` (POLISH-04, TEAM-05)

As decided in plan 32 section 6:

- When `jccs.ini` does not set the matching setting, JCCS reads the `.editorconfig` files from the folder of each file
  up to the project root (`root = true` stops), with their glob sections: `indent_style`, `indent_size`, `tab_width`,
  `max_line_length`, `trim_trailing_whitespace`, `insert_final_newline`, `end_of_line`.
- They map to the existing settings: the indentation of the fixes (`IndentStyle`), the line length arguments of the
  line-length rules, and the final newline and trailing whitespace checks.
- A ruleset that imposes a value wins (Epitech: spaces, tab width 4, 80 columns); the conflict is reported once per
  run as a notice (`.editorconfig sets indent_size = 2; the epitech ruleset uses 4`).
- `[jccs] editorconfig = false` turns the reading off; `jccs.ini` wins over both.
- Reader: `sources/configs/editorconfig.py`, an INI-like parser with the editorconfig globs (`*`, `**`, `?`, `[...]`,
  `{a,b}`, `{1..9}`); no new dependency. The values read are part of the analysis settings of the cache key.

## 6. Leftovers of 3.8.0 (POLISH-05)

- `jccs watch` and the live mode poll the files an addon language recognises by their shebang only (a `bin/tool`
  Python script): the poller reads the first line of a file without an extension when a checked language has a
  shebang claim (`assign_kind` with `head`).
- The zsh completion of `--ruleset` without a language prefix lists the shared ruleset names once per language
  (`c=google`, `python=google`) instead of merging them (`sources/cli/completion.py`).
- The progress line covers the two last waits that can pass a second on a large project: the loading of the
  configuration, rules and addons (`Loading` starts at 0 before `prepare_run` reads the config), and the assembly of the
  project context after `Indexing` (counted per file in `build_project_context`).

## 7. Review comments with fix suggestions (POLISH-06, IDEAS 2.3)

- `jccs check --report review:<path>` writes a JSON file of review comments: one per fix whose edited lines lie inside
  the changed lines of the run (`--changed-lines`, required), with the path, the line range, the finding (code and
  message) and the replacement text; safe and unsafe fixes, the unsafe ones marked as such in the comment body.
- GitHub: the Action gets an input `review` (default `false`); when `true` on a `pull_request` event it runs the check
  with `--changed-lines` and `--report review:jccs-review.json`, then posts one review with one comment per suggestion
  (```` ```suggestion ```` blocks) through the GitHub API with the job token (`pull-requests: write`).
- GitLab: `docs/integrations/ci-gitlab.md` gets a job that posts the same file as merge request discussions with
  suggestions, through the API and `CI_JOB_TOKEN` or a project token.
- Limits: at most `REVIEW_COMMENT_LIMIT` (30) comments per run, the rest summed up in one comment; a fix that edits
  lines outside the changed lines is never suggested (platform limit); a second run replaces its own review (marker in
  the body): its comments are updated, or removed when their finding is gone.
- `docs/integrations/ci-trust.md` documents the token permissions and why a fork pull request gets no review.

## 8. HTML report with history (POLISH-07, IDEAS 6.4)

- The HTML report (`-f html`, `--report html:<path>`) gains a `History` section when the history of the project holds
  at least two full runs: findings per severity, the score, and the five rules with the most findings, over the last
  `HTML_HISTORY_RUNS` (50) runs, as inline SVG charts drawn by Python (no script, no external file), readable in light
  and dark mode.
- Hover titles give the run, its date and the values; the section links each run to its `jccs history` line.
- `--no-history` and a project without history omit the section; `--ci` keeps it only when the history directory is
  given by `JCCS_GLOBAL_DIR` (a CI cache).

## 9. Type names in the C parser (POLISH-08, IDEAS 1.6)

- The C frontend parses a type name where the grammar allows one: `sizeof(type)`, `_Alignof(type)`, casts, compound
  literals, instead of an expression. The decision at `(` uses the typedef names already collected per unit and the
  project index; `(a)*b` without a known typedef stays an expression, as compilers do.
- A new node kind `TYPE_NAME` is exposed through `jccs_api` (addon API revision +1, recorded in `devs/docs/schemas.md`).
- It unblocks V-27 (`sizeof_field`) and the `sizeof(type)` form of V-19 (plan 28 TODO lines), and makes the cast and
  spacing rules exact on casts; each rule that changes gets examples, and `make fuzz` runs on the C fixers.

## 10. Real-world corpus gate (POLISH-09, IDEAS 1.3)

- `scripts/corpus.py` with `make corpus`: shallow clones of a pinned list of open-source projects (`tests/corpus/
  projects.toml`: repository, commit, language, licence): a few C projects, a CPython stdlib subset, one C++ library
  and one TypeScript library, each under 50 000 lines; cached under `$TMPDIR`, checked with each official addon;
  compared with `tests/corpus/baseline.json`: the digest of the findings, the parse errors, the crashes and the time
  per project.
- A crash or a new parse error fails; a changed digest is listed rule by rule for review; a time over 1.5 times the
  baseline fails. `make corpus-update` writes the baseline.
- Only digests and counts are stored, never code. Network needed: run by hand before `/release` (a new row of the
  release skill and of `devs/RELEASING.md`), never in `make tests`. Budget: under 5 minutes.

## 11. Order of work

| Step | Work                                                              | Done when                                              |
|------|-------------------------------------------------------------------|--------------------------------------------------------|
| 1    | Cache miss trace, cause, fix (POLISH-01)                          | Warm runs fully served; ENGINE test; bench workload    |
| 2    | Cold finishing: directives and fingerprints (POLISH-02)           | Under 2 s on the repository; digests unchanged         |
| 3    | Corpus gate (POLISH-09)                                           | `make corpus` green; used as a guard by steps 4 to 8   |
| 4    | Type names in the C parser (POLISH-08)                            | Parser tests, rule examples, fuzz, corpus digests reviewed |
| 5    | `.editorconfig` and the leftovers (POLISH-04, POLISH-05)          | Reader and mapping tests; watch, completion, progress  |
| 6    | Baseline and changed lines in `jccs ui` (POLISH-03)               | UI tests, one group at a time; coverage registry       |
| 7    | Review suggestions (POLISH-06)                                    | Report tests; Action step run locally with a fake API  |
| 8    | HTML history (POLISH-07)                                          | HTML tests (well-formed, no script, SVG per chart)     |
| 9    | Gate and release: `make tests`, `make bench`, `make fuzz`, `make corpus`, `/release 3.9.0` | Everything green, ✘ and ☢ checked |

Each step follows the project rule: code, JarTests, documentation, `CHANGELOG.md`, `flags-status.xit`, the schema
registry when a format changes (JSON report: `summary` of the review report is a new format, not a bump).

## 12. Decisions

| ID          | Topic            | Decision                                                                                | Status   |
|-------------|------------------|-----------------------------------------------------------------------------------------|----------|
| `POLISH-01` | Cache misses     | Trace the reason of each miss, fix the cause; a warm run serves every unchanged file    | accepted |
| `POLISH-02` | Cold finishing   | Read directives only where a marker can be; build fingerprinted diagnostics once        | accepted |
| `POLISH-03` | UI               | Baseline and changed lines in the Run panel, Findings `Known`, Maintenance write        | accepted |
| `POLISH-04` | Editorconfig     | TEAM-05 as planned: read when `jccs.ini` is silent, ruleset wins with a notice          | accepted |
| `POLISH-05` | Leftovers        | Shebang files in watch, zsh ruleset completion, progress of config and context          | accepted |
| `POLISH-06` | Review           | `review:` report of fixes inside the changed lines; Action input; GitLab job            | accepted |
| `POLISH-07` | HTML history     | Inline SVG charts of the last 50 runs in the HTML report                                | accepted |
| `POLISH-08` | C type names     | `TYPE_NAME` nodes at `(` with known typedefs; API revision +1                           | accepted |
| `POLISH-09` | Corpus           | Pinned open-source projects, digests and timings, by hand before each release          | accepted |

## 13. Invariants and limits

INVARIANT: two checks in a row of an unchanged project serve every file from the result cache.
INVARIANT: the report and the fixes are the same before and after POLISH-02 (bench and fuzz digests).
INVARIANT: a review never suggests a fix that edits a line outside the changed lines.
INVARIANT: the corpus stores no source code.
LIMIT:     a parenthesised name that no typedef declares stays an expression (`(a)*b`).
LIMIT:     review suggestions need a token that can write to the pull request; fork pull requests get none.
LIMIT:     the HTML history shows the runs of the machine that wrote the report.

## 14. Open questions

None. Answered on 2026-12-22:

1. POLISH-01: when a miss comes from the environment of the run (global directory, disabled addons), such runs keep
   their own cache entries: the key keeps what describes the environment; only keys that change between two runs of
   the same environment are a bug to fix.
2. POLISH-06: one review per run; the next run replaces it (its comments are updated or removed).
3. POLISH-09: the corpus holds a few C projects, a CPython stdlib subset, one C++ library and one TypeScript library,
   each under 50 000 lines.
