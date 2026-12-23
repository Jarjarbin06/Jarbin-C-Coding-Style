# 37: Hardening after the 3.9.0 field tests

Code:    sources/fixers/rename.py, sources/fixers/session.py, sources/fixers/engine.py, sources/engine/incremental.py,
         sources/analysis/project.py, sources/analysis/parser.py, sources/integrations/git/, sources/insights/,
         sources/integrations/review/, sources/outputs/, sources/subcommands/check/handler.py, sources/configs/,
         sources/application.py, sources/services.py, sources/engine/runner.py, sources/engine/pool.py,
         sources/rules/sets/, addons/jccs-python/, addons/jccs-cpp/, addons/jccs-typescript/
Plans:   36-speed-and-review.md, 26-check-speed.md, 30-fix-speed.md, 31-fix-quality.md, 28-fix-coverage.md,
         32-team-adoption.md, 25-inline-suppression.md, 20-language-model.md, 38-memory.md, 39-incremental-fix.md
Checked: 2026-12-23
Status:  accepted
Version: 3.9.1 (HARDEN-48: 3.9.2)
Prefix:  HARDEN-

JCCS 3.9.1 fixes every problem found by the manual field tests of 2026-12-23 on real repositories: two semantic breaks
of unsafe fixes, five crashes, wrong results of `--changed-lines`, silent passes, slow and memory-hungry runs, false
positives and unclear messages.

## 1. Purpose and scope

On 2026-12-23, five test campaigns ran `jccs check` 3.9.0 (the PyPI release, pipx install) on shallow clones of
kilo, cJSON, lua, redis, curl, jq (C), fmt (C++), requests (Python) and ky (TypeScript), each copied under
`/tmp/jccs-manual/<campaign>/`: normal use, `--fix`, git and CI flows, misuse, addons and mixed projects. The
reproductions stay in those folders until the plan is implemented. Each finding of the campaigns is one decision
of section 13; none is left out.

In scope: every finding, its regression test, its documentation; releases of the three official addons whose
findings live in their code (jccs-python 1.5.1, jccs-cpp 1.2.3, jccs-typescript 1.1.2).

Every fix ships in 3.9.1. The memory optimisation (section 10, HARDEN-48) ships in 3.9.2: its goal and setting are
decided here, its design comes from the memory study of 2026-12-23 and is plan 38. The bounded reads (HARDEN-47) are a
fix and ship in 3.9.1.

Out of scope: new features, new rules, new languages.

## 2. Fix safety (P0)

- HARDEN-01, rename collisions: a batch of renames MUST NOT map two different names to one target. Every renaming
  fixer (core `sources/fixers/rename.py:RenameIdentifier` for C-V1, CLINUX-V2, CGNU-V8; the enum conversion of
  CGNU-H1; the renamers of `jccs_cpp.fixers.renames`, `jccs_python.fixers.symbols`, `jccs_typescript.fixers.rename`)
  computes the targets of the whole pass first, and refuses (with `jccs/fix-rejected`, reason `name collision with
  <other name>`) every rename whose target is shared with another rename of the same pass or of a later pass in the
  same scope. Field cases: `has_e`/`has_E` in lua `lua.c` (both became `HAS_E`, `-e` then acted as `-E`), the
  parameters `fooBar`/`FooBar` (no longer compile), `CGNU-H1` producing two `HAS_E` enumerators. Test: the minimal
  reproductions of `/tmp/jccs-manual/fix/repro1` and `repro2`, in every ruleset, plus an assembly comparison of the
  fixed `lua.c` in the FIXERS group.
- HARDEN-02, public names: an unsafe rename MUST NOT change the public interface of a package. Python: a module-level
  class, function or constant without a leading underscore, or listed in `__all__`, of a module inside a package
  (`__init__.py` beside it), is not renamed; the finding stays, with the generic `jccs/fix-rejected` reason of
  HARDEN-04 (`no safe edit could be proved here`: the addon renamers decline the edit, the core does not see why).
  TypeScript: an `export`ed name is not renamed. C and C++: a non-`static` function or global of a header-declared
  interface is not renamed unless every reference is inside the project (already the rule; checked by a test). Field
  case: requests `InvalidHeader` -> `InvalidHeaderError`, `MissingSchema` -> `MissingSchemaError`. A project opts in
  with `[jccs] rename_public = true` (boolean, default `false`, `PROJECT_CONFIG_VERSION` 7): the public names are
  then renamed like the others, still under HARDEN-01 (in C too: the library refusals of the C renamer are lifted,
  the rename stays inside the project); `jccs init` writes the key commented with its default.
- HARDEN-03, `--fix --changed-lines`: it MUST apply only the fixes of the shown findings whose edits all lie inside
  the changed lines (the rule of the review suggestions, plan 36 POLISH-06). Field case: one changed line of kilo
  gave 766 changed lines.
- HARDEN-04, skipped safe fixes: every safe fix not applied MUST give a `jccs/fix-rejected` item with its reason.
  Field case: `kilo.c:297 C-L4:closing` (a comment between `}` and `else`) skipped silently.
- HARDEN-05, counts after `--fix`: `jccs/fix-rejected` items follow `--min-severity` like other info items, so the
  `Findings:` line of a `--fix` run equals that of a plain check of the result (kilo: 312 against 303).

## 3. Crashes (P0)

- HARDEN-06, included files without facts: `#include` of an existing file that is not a source of a checked
  language (`commands.def` in redis, `x.def`) MUST NOT crash the cache keys (`KeyError` in
  `engine/incremental.py:_file_keys` -> `analysis/project.py:_facts_digest`). Such a file enters the digest by its
  content hash. Test: the reproduction `/tmp/jccs-manual/break/def`, with the cache on and off.
- HARDEN-07, deep nesting: the parsers MUST NOT recurse without bound. A construct nested deeper than
  `PARSE_DEPTH_LIMIT` (a constant, 100: the Python stack of the recursive parser allows no more under the default
  recursion limit) becomes one unparsed region of that file (a `RecursionError` too); the rest of the file and of the project is checked. 200 parentheses and 500 braces
  (`RecursionError` today) and `--stdin` with 300 parentheses are tests. A crash of one file's analysis, whatever the
  cause, MUST stay a `jccs/internal-error` diagnostic of that file (exit 1 at the end) with every report still
  written, as `docs/reference/exit-codes.md` already says.
- HARDEN-08, configuration bytes: a `jccs.ini` (project, global, `-c`) that is not UTF-8 MUST give the configuration
  error (exit 3) with the path and the offending byte offset.
- HARDEN-09, file lists: `--stdin-filelist` input holding NUL bytes without `--null` MUST give a usage error (exit 2)
  with the hint `add --null`; with `--null`, paths that are not valid UTF-8 are read with `surrogateescape` and
  reported as missing files (exit 4) instead of `UnicodeEncodeError`.
- HARDEN-10, standard streams: a closed stdout, stdin or stderr, or a write error (`/dev/full`, `ENOSPC`, `EPIPE`)
  MUST end with a clean `jccs: error:` on whatever stream remains (exit 4) or, for a broken pipe, quietly with the
  exit code of the run, in every format (`--explain` and `-f github` print `BrokenPipeError` today; text to
  `/dev/full` exits 120). A closed stderr MUST NOT change the exit code (1 instead of 84 today). A broken pipe
  (`| head`) keeps the exit code of the run and prints nothing.

## 4. Wrong results (P0, P2)

- HARDEN-11, `--changed-lines :staged`: the checked content MUST be the index version of each staged file
  (`git show :<path>`), not the working tree, so that the staged line numbers match; new staged files likewise.
  `--changed-only :staged` follows the same rule. Field case: a staged line at 30 moved to 31 by an unstaged edit.
- HARDEN-12, silent passes: a file holding a NUL byte or another binary signature gives `jccs/file-skipped`
  (reason `binary`, severity minor so it shows by default); a UTF-16 or UTF-32 file (BOM or detected) gives
  `jccs/encoding`; a file named on the command line that cannot be read (mode 000, FIFO, device) gives exit 4 as
  documented; a project `jccs.ini` that exists but cannot be read (mode 000, directory, device) gives exit 3 instead
  of the defaults.
- HARDEN-13, report formats: in `--report <prefix>:<path>`, a prefix made of letters, digits and `-` that is not a
  format MUST give a usage error (exit 2, `Unknown report format 'bogus'`, hint: `./bogus:<path>` for such a file
  name). Field case: `--report bogus:../out/y.txt` wrote a file inside the project, counted by the next run. A file
  name with a colon whose prefix looks like a format (`a:b.json`) is refused too: write `./a:b.json`.
- HARDEN-14, TypeScript presets: `typescript:google` and `typescript:core` write `languages = typescript`, as the
  Python and C++ presets do (jccs-typescript 1.1.2). Field case: 18 C items on ky.
- HARDEN-15, disabled addons: with `--no-addons` or `JCCS_DISABLE_ADDONS=1`, `run.languages.skipped` lists the
  languages of the disabled addons that have files in the project, and the text report prints `Not checked: <names>
  (addons disabled)`; the example of `docs/reference/report-formats.md` is corrected.
- HARDEN-16, directives are not comments: a `jccs:` directive comment, and the native suppression forms an addon
  declares, are exempt from the comment rules (C-F8 and its Linux and GNU counterparts, PYPEP8-P701, the Google
  comment rules). Field case: an in-function `/* jccs: ignore[C-L3] -- ... */` gives C-F8.
- HARDEN-17, review suggestions: only the shown findings get one (`--min-severity` applies: C-A4 info today); the
  fixes of one line range are combined into one suggestion (every edit when the edits of the overlapping fixes do
  not overlap each other, else the fix of the most severe finding), never several overlapping suggestions for the
  same lines.
- HARDEN-18, baseline counts: the count of `--write-baseline` did not match `Findings:` (jq: 31 899 shown, 33 209
  written). What is written does not change (every suppressible finding, the ones below `--min-severity` too, so
  that lowering it later finds them known); the message breaks the count down instead: `<n> finding(s) (<m> below
  --min-severity <level>); <k> fatal, review or unsuppressible item(s) not written`.
- HARDEN-19, file-level findings: a finding without a meaningful line (`C-O3`, `C-G1` and every rule whose
  `location` is the file) is matched by rule and file in the baseline and in `--since-last`, not by the text of
  line 1. Field case: three comment lines added at the top of `util.c` made three of them new.

## 5. Language detection and addon results (P2, P3)

- HARDEN-20, `language` of other files: a file that no checked language claims (`.md`, `.png`, `.js` without the
  TypeScript addon, a `#!/bin/sh` script, `[files] x = none`) has `language: ""` in JSON, never `c`.
- HARDEN-21, `.editorconfig`: the line length of a language is taken from the sections that match its files by
  extension; a file without extension recognised by its shebang uses the section of its language's extension when
  one exists (`[*.py]`); `max_line_length = off` means "no value" (ruleset default, no warning).
- HARDEN-22, `--ruleset` of a disabled addon: `Unknown language 'cpp'` adds the hint of `[jccs] languages`
  (`an addon language needs its addon in [addons] enable`).
- HARDEN-23, duplicate C++ finding: one macro gets one `CPPCORE-ES31` finding, not one per check
  (`integer_values`, `object_like_values`); a macro tested by `#if` is not reported (jccs-cpp 1.2.3).

## 6. False positives and parser coverage (P3)

- HARDEN-24, Python (jccs-python 1.5.1): consecutive `@overload` stubs with `...` bodies need no blank line
  between them (PYPEP8-E301/E302, PYGOOGLE-L9/L10); PYPEP8-P1002 only reports a slice compared with a constant
  string (`x[-3:] == "abc"`), never two slices; PYPEP8-P701 ignores directive comments (HARDEN-16).
- HARDEN-25, C parser: a function whose return type is a macro call (`CJSON_PUBLIC(const char *) f(...)`, the
  `LUA_API`/`LUALIB_API` forms of lua) and `extern "C" {` blocks under `#ifdef __cplusplus` are parsed; cJSON.c
  loses its 84 unparsed regions. The corpus baseline (`make corpus-update`) records fewer parse errors.
- HARDEN-26, C++ parser (jccs-cpp 1.2.3): declarations prefixed by an export macro (`FMT_EXPORT template <...>
  class`) are parsed; the 28 fmt files with unparsed regions are the test.

## 7. Messages and small behaviours (P3)

- HARDEN-27, `-S` errors name `--override`, never `jccs.ini` (`Invalid value 'abc' for 'max_lines' in --override`).
- HARDEN-28, `[limits]` verdicts apply to the ruleset they were written for: the Epitech TA verdict is not printed
  under `--ruleset c=gnu` or `c=linux` (a `[limits]` without a matching ruleset is ignored with one note).
- HARDEN-29, `-j` writes `jccs_<time>.jsonl` (JSON Lines), and the docs say so.
- HARDEN-30, report files and `-o` are written with the mode of a normal new file (`0666 & ~umask`), not `0600`.
- HARDEN-31, `Files analysed` counts the files checked by a language; other project files are counted apart
  (`Files analysed: 237 (480 other files in the context)`), and the start estimate counts the same files.
- HARDEN-32, `-r <file>`: `'<path>' is a file, not a directory: give its folder with -r, or the file as a path`.
- HARDEN-33, the log: when it cannot be created, the message adds `use --no-log, or fix the permissions of <dir>`.
- HARDEN-34, write errors name their cause (`No space left on device`, not `Permission denied` for `/dev/full`).
- HARDEN-35, `min_jccs_version = banana`: the message quotes the value as written.
- HARDEN-36, history without a home: when neither `JCCS_GLOBAL_DIR` nor `HOME` is set, `check` says once that the
  run is not recorded, and `jccs history` says why it has none (exit 4).
- HARDEN-37, corrupt history: the warning tells how to recover (`move <file> aside, or jccs doctor --fix`).
- HARDEN-38, `--super-silent` prints nothing but the result line, including the timeout result; the documented
  output of each silent level is checked by a test.
- HARDEN-39, `jccs rule --list-rulesets` (and every read-only `rule` action) outside a project does not create
  `.JCCS/`; the RULES column of the table is aligned for long prefixes.
- HARDEN-40, presets: a preset with `languages = <addon language>` leaves out the commented blocks of the C rules.

## 8. Speed (P1)

- HARDEN-41, review and SARIF suggestions: `fix_suggestions` proves only the fixes of the shown findings (by
  fingerprint), not every fix of their files. Target: the lua `lapi.c` case under 3 s (170 s today).
- HARDEN-42, `--timeout` bounds the whole run: the rules phase and the finishing steps check the deadline between
  files and rules; `--timeout 1` on redis/src ends within 2 s (20 s today).
- HARDEN-43, parallel rules: the rules phase runs in the worker processes with the analysis of each file; the
  per-project rules (cross-file facts) stay in the parent, in one pass over the merged facts, with no second parallel
  phase (their cost is measured by the bench; a later plan parallelises them only if they exceed 20 % of a run).
  `-p auto` on redis/src takes at most 60 % of `-p 1` (95 % today).
- HARDEN-44, `--fix` speed: a fix pass re-analyses only the changed regions it needs to prove (plan 30 FIXSPEED levers,
  extended). Measured cause (memory study, 2026-12-23): each proof analyses the whole file twice, once in
  `fixers/session.py:_single_file` and again in `fixers/scope.py:ScopedCounter._patched` on the same text (kilo: 108
  proofs, 92 project contexts, 216 units, 239 tokenisations); `_patched` reuses the unit of `_single_file` (same
  content, same typedefs), an estimated 40 % of the fix time. Targets: kilo `--fix` under 10 s (41 s), redis `ziplist.c`
  under 15 s (over 150 s), lua and jq/src whole-project `--fix` within the bench budget; `--unsafe-fixes` at most 2
  times the safe run.
- HARDEN-45, forecast: the start estimate of `--fix` and of large runs comes from the measured cost per line of the
  same phase, not from the check estimate (fmt: 14 s announced, over 3 minutes).
- HARDEN-46, big files: the quadratic time on one large file (1 MB 10 s, 3 MB 105 s) is in the rules phase, the
  parse is linear. Measured cause: `analysis/unit.py:CUnit.offset_contexts` walks every control and condition span
  for each token (45 million generator steps for 1 MB). `_index_tree` computes the context of every token once
  (an array, or `bisect` over sorted spans), so the lookup is O(1) or O(log n); a 3 MB file is checked in under
  15 s when `max_file_size` allows it.

## 9. Bounded reads (P1)

- HARDEN-47, every input JCCS reads from a stream or a user path is bounded: `--baseline` (`BASELINE_MAX_BYTES`),
  `--stdin` (`max_file_size`, the same limit as files), `--stdin-filelist` (`FILELIST_MAX_BYTES` and
  `FILELIST_MAX_PATHS`); a larger input is a usage or environment error naming the limit, read in chunks so that
  memory never exceeds the limit. Field cases: `/dev/zero` on each, `yes kilo.c | jccs check --stdin-filelist`
  (over 1.1 GB in under 1 s today).

## 10. Memory (P1, 3.9.2)

Field measures: redis `src` with `-p 1` peaks at 1.6 GB; five redis files (346 KB) exceed 1.2 GB with the project
around them; `--fix` on jq/src and lua peaks above 600 MB; a 1 MB C file costs about 160 MB.

- HARDEN-48, memory budget, released in 3.9.2:
  - every `jccs check`, with or without `--fix`, on any of the field projects (redis `src` included) and with any
    `-p`, MUST stay under 1 GB of resident memory, the parent and its workers together;
  - `[jccs] max_memory` (size, `512M`, `2G`; empty or absent means no limit; `PROJECT_CONFIG_VERSION` 8, since 3.9.1
    publishes 7 with HARDEN-02) sets the budget of a project: JCCS keeps its peak under it (fewer workers, files
    streamed in smaller batches) and, when the budget cannot hold the analysis of one file, stops with a clear
    environment error (exit 4) naming the file and the budget, never with an out-of-memory kill;
  - checking a few files of a large project costs memory in proportion to those files and to the facts they need,
    not to the whole project;
  - a bench workload records the peak RSS (`maxrss`, parent and workers) and fails above its budget, like the time
    budgets; `make field` (HARDEN-49) checks the 1 GB goal on redis.
- The design (data structures, lazy project context, streaming) comes from the memory study of 2026-12-23 and is
  written in plan 38 (`38-memory.md`).

## 11. Tests and gates

- Each decision gets its JarTests in the group of the changed code, built from the reproduction of the campaign
  (`/tmp/jccs-manual/<campaign>/`), copied into the test as text (the clones are never needed by the tests).
- HARDEN-49, field gate: the campaign checks that need real projects become `scripts/field.py` (`make field`,
  run by hand before a release next to `make corpus`, with the corpus clones): fix safety (compile before and after
  with `gcc -fsyntax-only` and `g++`, `py_compile`, identical assembly of kilo and the lua subset), `--changed-lines`
  flows in a scratch git history, peak memory under `systemd-run -p MemoryMax=` when available. Release row J7d.
- The bench gets the memory workload of HARDEN-48 and the timing workloads of HARDEN-41, 43, 44.

## 12. Order of work

| Step | Work                                                             | Done when                                      |
|------|------------------------------------------------------------------|------------------------------------------------|
| 1    | Fix safety (HARDEN-01 to 05)                                     | FIXERS tests; lua `-e` behaves the same        |
| 2    | Crashes (HARDEN-06 to 10)                                        | No `internal error` in the misuse campaign     |
| 3    | Wrong results (HARDEN-11 to 19), detection (20 to 23)            | APPLICATION and ENGINE tests                   |
| 4    | Bounded reads (HARDEN-47), speed (HARDEN-41, 42)                 | Field cases bounded; review under 3 s          |
| 6    | Speed (HARDEN-43 to 46)                                          | Bench targets                                  |
| 7    | False positives and parsers (HARDEN-24 to 26), messages (27-40)  | Corpus baseline updated and reviewed           |
| 8    | Field gate (HARDEN-49), addon releases, `make tests`, bench, fuzz, corpus, field, `/release 3.9.1` | Every campaign re-run clean |
| 9    | 3.9.2: memory (HARDEN-48, plan 38), then `/release 3.9.2`        | Under 1 GB on redis; `max_memory` tests        |

## 13. Decisions

| ID           | Topic              | Decision                                                                          | Status   |
|--------------|--------------------|-----------------------------------------------------------------------------------|----------|
| `HARDEN-01`  | Rename collisions  | A rename batch never maps two names to one target, in every renaming fixer        | accepted |
| `HARDEN-02`  | Public names       | Public names kept unless `[jccs] rename_public = true`                            | accepted |
| `HARDEN-03`  | Fix changed lines  | `--fix --changed-lines` applies only fixes inside the changed lines               | accepted |
| `HARDEN-04`  | Skipped fixes      | Every skipped safe fix gives `jccs/fix-rejected` with its reason                  | accepted |
| `HARDEN-05`  | Counts after fix   | `jccs/fix-rejected` follows `--min-severity`                                      | accepted |
| `HARDEN-06`  | Include digest     | Included files without facts enter the cache digest by content hash               | accepted |
| `HARDEN-07`  | Deep nesting       | Bounded parser depth; a file's crash never stops the project or the reports       | accepted |
| `HARDEN-08`  | Config bytes       | A non-UTF-8 `jccs.ini` is a configuration error (exit 3)                          | accepted |
| `HARDEN-09`  | File lists         | NUL without `--null` is exit 2; invalid UTF-8 paths are missing files             | accepted |
| `HARDEN-10`  | Standard streams   | Closed or failing streams end cleanly; stderr never changes the exit code         | accepted |
| `HARDEN-11`  | Staged content     | `:staged` checks the index content                                                | accepted |
| `HARDEN-12`  | Silent passes      | Binary, UTF-16, unreadable files and configs are reported                         | accepted |
| `HARDEN-13`  | Report prefix      | An unknown `<prefix>:` of `--report` is exit 2                                    | accepted |
| `HARDEN-14`  | TS presets         | TypeScript presets write `languages = typescript`                                 | accepted |
| `HARDEN-15`  | Skipped languages  | Disabled-addon languages listed in JSON and text                                  | accepted |
| `HARDEN-16`  | Directive comments | Directives are exempt from comment rules                                          | accepted |
| `HARDEN-17`  | Review fixes       | Shown findings only; one combined suggestion per line range                       | accepted |
| `HARDEN-18`  | Baseline count     | The written count matches `Findings:` plus review items; no `jccs/*`              | accepted |
| `HARDEN-19`  | File-level match   | File-level findings match by rule and file, not line 1                            | accepted |
| `HARDEN-20`  | Other files        | Files of no language have an empty `language`                                     | accepted |
| `HARDEN-21`  | Editorconfig       | Shebang files use their language section; `off` is no value                       | accepted |
| `HARDEN-22`  | Ruleset hint       | Unknown addon language hints `[addons] enable`                                    | accepted |
| `HARDEN-23`  | C++ duplicate      | One CPPCORE-ES31 finding per macro; `#if` macros left out                         | accepted |
| `HARDEN-24`  | Python FPs         | `@overload` stubs, slice comparisons, directive comments                          | accepted |
| `HARDEN-25`  | C parser           | Macro-call return types and `extern "C"` blocks parse                             | accepted |
| `HARDEN-26`  | C++ parser         | Export-macro prefixed declarations parse                                          | accepted |
| `HARDEN-27`  | `-S` errors        | Name `--override`, not `jccs.ini`                                                 | accepted |
| `HARDEN-28`  | Limits ruleset     | `[limits]` verdicts only under their ruleset                                      | accepted |
| `HARDEN-29`  | JSON log name      | `-j` writes `.jsonl`                                                              | accepted |
| `HARDEN-30`  | Report mode        | Reports use `0666 & ~umask`                                                       | accepted |
| `HARDEN-31`  | Files analysed     | Count checked files; other context files apart; estimate agrees                   | accepted |
| `HARDEN-32`  | `-r` file          | Clear message for a file given to `-r`                                            | accepted |
| `HARDEN-33`  | Log message        | Hint `--no-log` when the log cannot be created                                    | accepted |
| `HARDEN-34`  | Write errors       | Messages name the real cause                                                      | accepted |
| `HARDEN-35`  | Version message    | `min_jccs_version` quoted as written                                              | accepted |
| `HARDEN-36`  | No home            | Unrecorded runs and empty history say why                                         | accepted |
| `HARDEN-37`  | Corrupt history    | The warning says how to recover                                                   | accepted |
| `HARDEN-38`  | Silent levels      | `--super-silent` prints only the result line, timeout included                    | accepted |
| `HARDEN-39`  | Rule listing       | Read-only `rule` actions create nothing; table aligned                            | accepted |
| `HARDEN-40`  | Addon presets      | No commented C blocks in presets of other languages                               | accepted |
| `HARDEN-41`  | Review speed       | Suggestions prove only the shown findings' fixes                                  | accepted |
| `HARDEN-42`  | Timeout            | `--timeout` bounds every phase                                                    | accepted |
| `HARDEN-43`  | Parallel rules     | Per-file rules in the workers; per-project rules stay in the parent               | accepted |
| `HARDEN-44`  | Fix speed          | Fix proofs re-analyse only what they need; bench targets                          | accepted |
| `HARDEN-45`  | Forecast           | Estimates per phase from measured costs                                           | accepted |
| `HARDEN-46`  | Big files          | Remove the quadratic cost on one large file                                       | accepted |
| `HARDEN-47`  | Bounded reads      | Baseline, stdin and file lists read within limits                                 | accepted |
| `HARDEN-48`  | Memory (3.9.2)     | Under 1 GB; `[jccs] max_memory` (empty: no limit); RSS bench; design in plan 38   | accepted |
| `HARDEN-49`  | Field gate         | `make field`: compile, flows and memory checks on real projects before release    | accepted |

## 14. Invariants and limits

INVARIANT: an unsafe fix never changes the meaning of the code nor the public interface of a package.
INVARIANT: no input, however large, nested or malformed, ends in `internal error`, a Python traceback or an
unbounded memory use.
INVARIANT: a file JCCS cannot check is always reported; no run passes silently on it.
LIMIT:     until 3.9.2 (HARDEN-48), a large project can still need more than 1 GB of memory.

## 15. Open questions

None. Answered on 2026-12-23:

1. HARDEN-02: a project may opt in to renaming public names, with a `jccs.ini` setting (`[jccs] rename_public`).
2. HARDEN-43: per-project rules stay in the parent; no second parallel phase in 3.9.1.
3. HARDEN-48: under 1 GB of RAM, with a `jccs.ini` setting for the maximum (`[jccs] max_memory`; empty means no
   limit).
4. Every fix ships in 3.9.1; the memory optimisation ships in 3.9.2.
