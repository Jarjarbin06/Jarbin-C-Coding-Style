# 36: Speed, review and precision

Code:    sources/engine/incremental.py, sources/cache/, sources/engine/runner.py, sources/diagnostics/,
         sources/ui/tabs/findings/, sources/ui/overlays/run_panel.py, sources/configs/editorconfig.py,
         sources/watch/poller.py, sources/watch/loop.py, sources/cli/completion.py, sources/outputs/html/,
         sources/outputs/sarif/, sources/outputs/jsonl/, sources/outputs/markdown/, sources/outputs/json/,
         sources/insights/, sources/analysis/parser.py, sources/integrations/review/,
         sources/ui/tabs/project/configuration.py, action.yml, scripts/corpus.py, scripts/release.py
Plans:   09-performance.md, 25-inline-suppression.md, 26-check-speed.md, 28-fix-coverage.md, 30-fix-speed.md,
         32-team-adoption.md, 35-update-notice.md
Checked: 2026-12-22
Status:  implemented
Version: 3.9.0
Prefix:  POLISH-

JCCS 3.9.0 makes a warm check of a large project fast again, finishes what 3.8.0 left console-only, and adds four
features without a new language: fix suggestions in pull request reviews, a history in the HTML report, type names in
the C parser, and a corpus gate before each release. Seven smaller additions close open `TODO:` lines (section 11).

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

Result (2026-12-22): implemented. The trace showed `no entry` for the missed files: the files table held about 60 MB
for 134 000 findings, above `CACHE_MAX_FILE_BYTES` (32 MiB), and the pruning of `CacheStore.close()` deleted the
least recently used rows, among them those the run had just written. The pruning now skips every row the run read or
wrote (`CacheStore.opened`); `JCCS_DEBUG_CACHE=1` gives the trace. The same profile showed `write_snapshot` (history)
spending about 4 s in the streaming `json.dump`: it now writes one `json.dumps`. A warm run of the repository serves
2 174 of 2 174 files and takes 11 s (was 14 to 16 s); the rest is decoding the cached findings, `Finishing`
(POLISH-02) and the report. Tests: `JT_store_pruning_keeps_the_run`, `JT_incremental_warm_run_serves_every_file`
(serial and `-p 4`, mixed C and Python), `JT_incremental_debug_cache_trace`; bench workloads `mixed-check-400-warm`
and `mixed-check-400-warm-p4`.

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

Result (2026-12-22): implemented. `Finishing` of a cold run of the repository went from 10.5 s to under 1 s (pool of
12 workers). The directives are read while each file's analysis is in memory (`FileLoop.directives`,
`remember_directives`, `BatchResult.directives` from the workers) and `apply_suppressions` reads them from
`ProjectContext._memo`; `assign_fingerprints` copies each diagnostic with `Diagnostic.with_fingerprint`, without
`__post_init__`. The report of the repository is identical (diagnostics, fingerprints, suppressions) and every bench
digest is unchanged. Tests: `JT_suppression_directives_read_with_the_checks` (serial and pool), the identity check
of `JT_formats_fingerprint_single_pass`.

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

Result (2026-12-22): implemented. The known-findings key is `K`, not `k`: `k` moves the cursor up in every list.
Maintenance writes the baseline with `B` (`b` restores a backup, `w` toggles the live mode); the write is a full `check_project` without baseline
and `insights/baseline.py:write_baseline`. Known rows never count (`counted` false). Tests: `JT_UI_JCCS_Baseline`,
`JT_UI_JCCS_Coverage` (the four flags left `CONSOLE_ONLY_FLAGS`), 22 visual snapshots regenerated (schema 6 in the
Project header, the Maintenance button and key, the Help rows).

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

Result (2026-12-22): implemented in the scope the user chose on 2026-12-22, "rule-declared ranges", because every
built-in ruleset imposes the values the plan listed: a rule argument declares the property and the bounds its
standard allows (`[argument:<name>] editorconfig`, `editorconfig.min`, `editorconfig.max`, rule schema 6), and only
those arguments read `.editorconfig`. CLINUX-F1 `max_columns` takes `max_line_length` from 80 to 100, PYPEP8-E501 from
79 to 99 (jccs-python, which then requires API 1.3). `[rule:<id>]` and `--override` win; an out-of-bounds value or
files of one language that disagree keep the ruleset value with one warning; `[jccs] editorconfig = false` turns it
off. One value per argument and run (the plan is per run). Schemas: `jccs.ini` 6, rule files 6 (every built-in rule
file moved to 6), API revision 3 (no new name). Tests: `JT_RULES_JCCS_Editorconfig`, `JT_APPLICATION_JCCS_Editorconfig`.

## 6. Leftovers of 3.8.0 (POLISH-05)

- `jccs watch` and the live mode poll the files an addon language recognises by their shebang only (a `bin/tool`
  Python script): the poller reads the first line of a file without an extension when a checked language has a
  shebang claim (`assign_kind` with `head`).
- The zsh completion of `--ruleset` without a language prefix lists the shared ruleset names once per language
  (`c=google`, `python=google`) instead of merging them (`sources/cli/completion.py`).
- The progress line covers the two last waits that can pass a second on a large project: the loading of the
  configuration, rules and addons (`Loading` starts at 0 before `prepare_run` reads the config), and the assembly of the
  project context after `Indexing` (counted per file in `build_project_context`).

Result (2026-12-22): implemented. The poller reads the first 256 bytes of a file without extension when a kind has a
shebang claim. `ruleset_candidates` offers a shared set name only as `<language>=<set>`, in every shell. The progress
uses a new `Configuring` step (unit `step`, 3 steps) rather than starting `Loading` at 0, so that each step keeps one
unit, and `Building context` counts the files decoded by `build_project_context`. Tests:
`JT_watch_poller_shebang_files`, the completion test, `JT_progress_check_project_steps`.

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

Result (2026-12-22): implemented. `--report review:<path>` (a `ReportFormat`, not a `--format`) needs
`--changed-lines` and refuses `--fix`; the suggestions are the pass-1 fixes of the shown findings, each proved alone
by a `FixSession` whose decisions are all `skipped`, kept when every edited line is changed. The poster
`sources/integrations/review/post.py` uses the standard library only, so the Action runs it by path and GitLab with
`python -m`; a refused post (fork) exits `0` with a message. The limit lives in the report (`comment_limit`). Tests:
`JT_APPLICATION_JCCS_Review` (fake GitHub and GitLab APIs), the Action simulation.

## 8. HTML report with history (POLISH-07, IDEAS 6.4)

- The HTML report (`-f html`, `--report html:<path>`) gains a `History` section when the history of the project holds
  at least two full runs: findings per severity, the score, and the five rules with the most findings, over the last
  `HTML_HISTORY_RUNS` (50) runs, as inline SVG charts drawn by Python (no script, no external file), readable in light
  and dark mode.
- Hover titles give the run, its date and the values; the section links each run to its `jccs history` line.
- `--no-history` and a project without history omit the section; `--ci` keeps it only when the history directory is
  given by `JCCS_GLOBAL_DIR` (a CI cache).

Result (2026-12-22): implemented, with one change: the third chart shows the five rules with the most findings of
the current run, not over the 50 runs, because the history store keeps totals per run, not per rule (a per-rule
history would be a new store schema). The run being written is not in the charts: it is recorded after the report.
Test: `JT_formats_html_history`. POLISH-10 (section 11) then added that store schema and the rule trend.

## 9. Type names in the C parser (POLISH-08, IDEAS 1.6)

- The C frontend parses a type name where the grammar allows one: `sizeof(type)`, `_Alignof(type)`, casts, compound
  literals, instead of an expression. The decision at `(` uses the typedef names already collected per unit and the
  project index; `(a)*b` without a known typedef stays an expression, as compilers do.
- A new node kind `TYPE_NAME` is exposed through `jccs_api` (addon API revision +1, recorded in `devs/docs/schemas.md`).
- It unblocks V-27 (`sizeof_field`) and the `sizeof(type)` form of V-19 (plan 28 TODO lines), and makes the cast and
  spacing rules exact on casts; each rule that changes gets examples, and `make fuzz` runs on the C fixers.

Result (2026-12-22): implemented, narrower than planned. The parser already read type names in `sizeof`, `_Alignof`,
casts and compound literals (`_starts_type_name` with the typedef names of the project); what was missing was a type
as a call argument, which only macros take. `Parser._parse_argument` reads such an argument as a `TYPE_NAME` when it
starts with a type keyword or a known typedef and ends at `,` or `)`, else it goes back and reads an expression. No
new node kind, so no addon API change: `TYPE_NAME` already existed and C nodes are not part of `jccs_api`. V-27
(`sizeof_field`) and the `sizeof(type)` form of V-19 are implemented. Corpus: lua 59 to 54 parse errors, new findings
in the regions now parsed (C-V3 on `cast(int*, x)`, as on a cast); the other parse errors of the corpus come from
`extern "C"` blocks under `#ifdef __cplusplus` and from macros that expand to a return type
(`CJSON_PUBLIC(char *) name(...)`), left for a later plan.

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

Result (2026-12-22): implemented. Six projects (lua 5.5.1, cJSON 1.7.19, kilo, CPython 3.15.3 `Lib/json`,
`Lib/email`, `Lib/collections`, fmt 12.2.1, ky 2.3.0), about 95 000 lines, 33 s with the clones. The changed digest is
`REVIEW`, not a failure. Release row J7c (skill and `devs/RELEASING.md`). The first baseline records 110 parse errors
of the C and C++ parsers on valid code (lua 59, cJSON 36, fmt 14, CPython 1): input for POLISH-08.

## 11. Additions (POLISH-10 to POLISH-16)

Added on 2026-12-22, after the gate of POLISH-01 to POLISH-09, from the `TODO:` lines of the developer pages and the
change of POLISH-07.

- POLISH-10, rule history: the history store keeps the findings of each rule of a run (`runs.rules`, store schema 5,
  migration 4 to 5; `history --json` schema 4 adds `runs[].rules`, null for older runs). The third chart of the HTML
  History section becomes a line per top rule over the runs that recorded their rules; with fewer than two such runs
  it stays the bar chart of the current run.
- POLISH-11, SARIF fixes: with `--changed-lines`, a SARIF result whose fix lies inside the changed lines gets
  `fixes` (one replacement of the whole lines, from the suggestions of POLISH-06). Without `--changed-lines` there is
  none: each fix is proved alone, and a whole project takes minutes (kilo, 650 fixes: 419 s against 0.5 s).
- POLISH-12, `jccs watch`: `r` + Enter runs again at once (WATCH-16 of plan 14), with the paths changed so far.
- POLISH-13, `[files]` in the Configuration editor of `jccs ui`: listed for the project file; `l` adds a glob and
  its value; each entry is a choice of `none`, the languages and `<language>:<kind>` of the run.
- POLISH-14, JSON Schemas of `doctor --json` and `explain --json` (`sources/outputs/json/`), tested on real output;
  `schema_errors` reads `oneOf`.
- POLISH-15, `make release-prepare RELEASE=x.y.z` and `make release-check` (`scripts/release.py`): rows J1 and J3 of
  the release procedure, nothing committed nor tagged.
- POLISH-16, two report formats of OUT-06 (plan 08): `jsonl` (the run, one line per diagnostic, the summary) and
  `markdown` (result, totals, a table of findings, at most `MARKDOWN_MAX_ROWS` rows).

Result (2026-12-22): implemented. POLISH-11 found a crash of the fix proofs on a slice of tokens
(`sources/fixers/verify.py:significant_stream` read `Token.index` in the slice), fixed with a FIXERS test.

## 12. Order of work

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

## 13. Decisions

| ID          | Topic          | Decision                                                                             | Status      |
|-------------|----------------|--------------------------------------------------------------------------------------|-------------|
| `POLISH-01` | Cache misses   | Trace the reason of each miss, fix the cause; a warm run serves every unchanged file | implemented |
| `POLISH-02` | Cold finishing | Read directives only where a marker can be; build fingerprinted diagnostics once     | implemented |
| `POLISH-03` | UI             | Baseline and changed lines in the Run panel, Findings `Known`, Maintenance write     | implemented |
| `POLISH-04` | Editorconfig   | Rule-declared bounds: an argument names its property; CLINUX-F1 and PYPEP8-E501      | implemented |
| `POLISH-05` | Leftovers      | Shebang files in watch, zsh ruleset completion, progress of config and context       | implemented |
| `POLISH-06` | Review         | `review:` report of fixes inside the changed lines; Action input; GitLab job         | implemented |
| `POLISH-07` | HTML history   | Inline SVG charts of the last 50 runs in the HTML report                             | implemented |
| `POLISH-08` | C type names   | `TYPE_NAME` call arguments with known typedefs; no API change (section 9)            | implemented |
| `POLISH-09` | Corpus         | Pinned open-source projects, digests and timings, by hand before each release        | implemented |
| `POLISH-10` | Rule history   | `runs.rules` (store schema 5); HTML rule trend over the runs that recorded rules     | implemented |
| `POLISH-11` | SARIF fixes    | `fixes` of the results whose fix lies in the changed lines; none without them        | implemented |
| `POLISH-12` | Watch rerun    | `r` + Enter runs again (WATCH-16)                                                    | implemented |
| `POLISH-13` | Files editor   | `[files]` in the Configuration editor, `l` adds a glob, values as a choice           | implemented |
| `POLISH-14` | JSON Schemas   | `doctor.schema.json`, `explain.schema.json`, tested on real output                   | implemented |
| `POLISH-15` | Release target | `make release-prepare`, `make release-check` (`scripts/release.py`)                  | implemented |
| `POLISH-16` | Formats        | `jsonl` and `markdown` report formats (OUT-06)                                       | implemented |

## 14. Invariants and limits

INVARIANT: two checks in a row of an unchanged project serve every file from the result cache.
INVARIANT: the report and the fixes are the same before and after POLISH-02 (bench and fuzz digests).
INVARIANT: a review never suggests a fix that edits a line outside the changed lines.
INVARIANT: the corpus stores no source code.
LIMIT:     a parenthesised name that no typedef declares stays an expression (`(a)*b`).
LIMIT:     review suggestions need a token that can write to the pull request; fork pull requests get none.
LIMIT:     the HTML history shows the runs of the machine that wrote the report.
LIMIT:     SARIF `fixes` exist only with `--changed-lines` (each fix is proved alone).
INVARIANT: the three version places agree (`JT_APPLICATION_JCCS_Release:JT_release_refusals`).

## 15. Open questions

None. Answered on 2026-12-22:

1. POLISH-01: when a miss comes from the environment of the run (global directory, disabled addons), such runs keep
   their own cache entries: the key keeps what describes the environment; only keys that change between two runs of
   the same environment are a bug to fix.
2. POLISH-06: one review per run; the next run replaces it (its comments are updated or removed).
3. POLISH-09: the corpus holds a few C projects, a CPython stdlib subset, one C++ library and one TypeScript library,
   each under 50 000 lines.
