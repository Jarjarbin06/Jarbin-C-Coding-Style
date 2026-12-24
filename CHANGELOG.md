# Changelog

Every notable change to **JCCS** (Jarbin C Coding Style). Versions follow [Semantic Versioning](https://semver.org).
`jccs update --notes` prints the section of a version from this file.

## [Unreleased]

## [3.10.0] - 2026-12-24

Addon API: 1.4

### Added

- `jccs format [PATH ...]`: applies the safe layout fixes of the active rules (whitespace, indentation, blank lines,
  braces, one statement per line) until none applies, and writes the files with a fix journal
  (`jccs check --rollback latest` undoes it). Token, comment-text and unsafe fixes are left to `check --fix`.
  `--check` lists the files that would change and `--diff` prints the changes, both exit `84` when a file would
  change; `--stdin` with `--stdin-filename` prints a formatted editor buffer; `--select` and `--ignore` choose the
  layout rules; `-q` prints nothing but errors. A run that does not settle after 10 passes exits `1`.
  Files of addon languages get the generic layout fixes only (trailing whitespace, blank lines, line endings,
  indentation) until the addons name their own layout fixers.
- pre-commit hook `jccs-format` (`jccs format --check`), and the GitHub Action input `format-check` (an error
  annotation per file to format).
- `jccs ui`: Project > Maintenance > Format (`f`), the diff first, then the files written with a journal.

### Changed

- `make fuzz` also fuzzes `jccs format` (idempotence, fixpoint, same program), the bench has two format workloads,
  and the corpus gate records and checks the format of each project.

## [3.9.2] - 2026-12-23

Addon API: 1.4

### Added

- `[jccs] max_memory` (project and global configuration) and `--max-memory <size>` (`check`, `watch`, `ui`): a memory
  budget such as `768M` or `1G`. A file that alone needs more stops the check at start, and a check that comes near
  the budget stops with exit code `4`, without writing a report. `--max-memory none` lifts the budget of the files.
  The worker count of `-p` is lowered so that the workers fit the budget.
- `jccs_api` revision 4: `SourceFile.lazy` and `build_source_file(lazy=)`.

### Changed

- `.JCCS/jccs.ini` schema `8` (`[jccs] max_memory`); files of schema `3` to `7` still load.
- A check keeps much less memory: the files it does not check keep only their facts, their text is decoded when a rule
  reads it, the JSON, SARIF, JSON Lines and HTML reports are written piece by piece, and the caches of `--fix` are
  bounded in bytes (redis `src/ziplist.c`: 1.7 GB to 260 MB; `check src -f json`: 2.0 GB to 630 MB). On a large
  project, the checked files beyond 256 MiB of analysis are parsed again for their checks: such a check takes longer
  (redis `src`, one process: 41 s to about 60 s). `-p auto` without a budget picks its workers for a 1 GB goal.

## [3.9.1] - 2026-12-23

Addon API: 1.3

### Changed

- File-level findings (line 1, column 1, no span) match by rule and file in baselines, `--since` and the history, not
  by the text of line 1: a comment added at the top of a file no longer makes them new. Their fingerprints change
  once: refresh a baseline with `--write-baseline`.
- Reports give an empty `language` to findings on files no language checks (`kind` `other`), instead of the language
  of the rule.
- `.JCCS/jccs.ini` schema `7` (`[jccs] rename_public`); files of schema `3` to `6` still load.
- `jccs/fix-rejected` items follow `--min-severity` like other `info` items: the `Findings:` line of `check --fix` is
  the one of a plain check of the result. Add `--min-severity info` to see them.
- `[limits]` judge only the rulesets of the config file: under another `--ruleset` (`c=gnu` with the Epitech TA
  limits) they are ignored, with one warning, and no longer change the exit code.
- `-j` / `--json-log` writes `jccs_<time>.jsonl` (JSON Lines), not `.json`.
- Report and `-o` files get the mode of a normal new file (`0666 & ~umask`), not `0600`; a replaced file keeps its
  mode.
- `Files analysed:` counts the files a language checks; the other project files are given apart
  (`Files analysed: 237 (480 other files in the context)`).
- A bad `-S` / `--override` value or argument is a usage error (exit 2) that names `--override`, not the config file.
- `-r <file>` is a usage error (exit 2): `'<path>' is a file, not a directory: give its folder with -r, or the file
  as a path.`
- `jccs history` without `HOME` nor `JCCS_GLOBAL_DIR` exits 4 and says why, instead of `no history yet`.
- `jccs rule --list`, `--show`, `--search`, `--export` and `--list-rulesets` outside a project create no `.JCCS`.
- A preset with `[jccs] languages` writes only the commented rule blocks of those languages.

### Added

- `[jccs] rename_public`: let `--unsafe-fixes` rename the public names of the project (off by default).
- GitHub Action input `addons`: addon packages injected next to **JCCS** with `pipx inject`
  (`addons: jccs-python==1.5.1 jccs-cpp`), so that a project that enables addons can use the action.

### Fixed

- `--fix --unsafe-fixes` could give two names the same new name when they differed only by case or underscores
  (`has_e` and `has_E` of lua became `HAS_E` twice, changing what `lua -e` does; `fooBar` and `FooBar` parameters no
  longer compiled). Such renames are now refused, in every ruleset.
- `--fix --changed-lines` rewrote whole files: it now applies only the fixes inside the changed lines.
- A safe finding left after `--fix` without explanation now gets a `jccs/fix-rejected` item saying why.
- `:staged` checked the working tree: it now checks the content of the index.
- A C file that includes a file no language checks (`commands.def` of redis) crashed the result cache with
  `KeyError`; a change of the included file now invalidates the files that include it.
- Deeply nested code no longer crashes the parser (`RecursionError`): past 100 levels the rest of the item is an
  unparsed region, and the other files and the reports are unaffected.
- A `jccs.ini` that is not UTF-8, not readable or not a regular file is a configuration error (exit 3) with the byte
  offset, instead of a traceback.
- `--stdin-filelist`: NUL bytes without `--null` are a usage error (exit 2); stdin, file lists and baselines are read
  within size limits (`/dev/zero` is refused instead of filling the memory).
- A closed standard output or a full device (`/dev/full`) ends with `jccs: error: cannot write the output: ...`
  (exit 4); a closed standard error never changes the exit code; `| head` stays quiet.
- Binary sources are reported (`jccs/file-skipped`), UTF-16 and UTF-32 sources get `jccs/encoding`, and an unreadable
  file, FIFO or other non-regular target is an error, instead of passing silently.
- An unknown `<prefix>:` in `--report` (`jsno:out.json`) is a usage error (exit 2); write `json:jsno:out.json` for a file
  whose name has a colon.
- `--no-addons` and `JCCS_DISABLE_ADDONS` list the languages of the disabled official addons as skipped, in the text
  and JSON reports.
- Suppression directives (`jccs: ignore[...]`, and the native forms the Python and C++ addons honour) are exempt from
  the comment rules (C-F8 and the sentence and comment-style rules).
- Review suggestions (`--review`, SARIF fixes) are computed for the shown findings only (after `--min-severity`), with
  one combined suggestion per line range; the run is about 60 times faster on a large project.
- `--write-baseline` says how many findings it wrote and why the others were not
  (`N finding(s) (M below --min-severity X); K fatal, review or unsuppressible item(s) not written`).
- `.editorconfig`: a value `off` means "not set", and files with a shebang use the section of their language.
- An unknown language in `--ruleset` or `[rulesets]` hints that an addon language needs its addon in
  `[addons] enable`.
- The C parser reads the macros of real projects: a macro giving the return type (`CJSON_PUBLIC(char *) f(void)`),
  `extern "C"` blocks, export and calling-convention macros (`LUA_API`, `CJSON_CDECL`, `l_sinline`), casts to an
  unknown type name (`(lua_Number)k`), pointer type arguments (`cast(GCObject *, p)`), macros between strings
  (`"%" PRId64`) and statement macros with a body (`cJSON_ArrayForEach(item, array) { ... }`). cJSON goes from 84
  unparsed regions to none.
- `--timeout` bounds the workers and the project-wide checks, not only the scan.
- Large files no longer cost a quadratic time in the context lookup of the rules.
- `--fix` is faster: it re-uses the lexing and parsing of a content already analysed in the same run, sets aside the
  fixes that put a new finding on their own line instead of splitting the whole batch in halves, does not retry such a
  fix in the next passes, and compares only the changed lines in its token proofs (kilo: 28 s to 10 s; redis
  `ziplist.c`: 235 s to 50 s). The start estimate of `--fix` includes the cost of the fix passes.
- Messages: an invalid `min_jccs_version` is quoted as written; a log that cannot be created suggests `--no-log`;
  write errors give their real cause (`No space left on device`); a run without `HOME` nor `JCCS_GLOBAL_DIR` warns
  that it is not recorded; a corrupt history store says `move it aside, or run jccs doctor --fix`; the columns of
  `rule --list-rulesets` stay aligned.

## [3.9.0] - 2026-12-22

Addon API: 1.3

### Changed

- `.JCCS/jccs.ini` schema `6` (`[jccs] editorconfig`); files of schema `3` to `5` still load, and `jccs doctor`
  offers to update them. Rule files of schema `6` (the `editorconfig` keys of `[argument:*]`); every built-in rule
  file is schema `6`, and schemas `2` to `5` still load.
- History store schema `5` (`runs.rules`, migrated from `4` by the next run; JCCS 3.8.0 and older refuse a store of
  schema `5`). `jccs history --json` schema `4`: each run has `rules`, the findings of each rule (`null` for a run
  recorded before 3.9.0).
- The `jccs watch` footer reads `r + Enter to run, q + Enter to quit, Ctrl-C to stop`.

### API

- Revision `3` (addon API 1.3): rule files of schema 6. No new name; an addon whose rule files use the new keys
  requires `(1, 3)`.

### Added

- `.editorconfig` support: a rule argument may declare an `.editorconfig` property and the bounds its standard allows
  (`[argument:<name>] editorconfig`, `editorconfig.min`, `editorconfig.max`). `CLINUX-F1` takes `max_line_length`
  from 80 to 100; `[rule:<id>]` and `--override` still win, a value out of bounds or different between files of
  one language keeps the ruleset value with one warning, and `[jccs] editorconfig = false` turns it off.

- `JCCS_DEBUG_CACHE=1` explains on standard error each file the result cache missed, with the reason (`no entry`,
  `entry of another key`...), then how many files were served and how many entries were pruned.
- Benchmark workloads `mixed-check-400-warm` and `mixed-check-400-warm-p4`: a second check of an unchanged C and
  Python project must serve every file from the cache.
- `make corpus` and `make corpus-update` (maintainers): a real-world corpus gate that checks pinned open-source
  projects (lua, cJSON, kilo, a CPython stdlib subset, fmt, ky) and compares crashes, parse errors, findings and time
  with `tests/corpus/baseline.json`. It runs by hand before each release.
- Workflow `Quality gates` (`.github/workflows/quality.yml`) on pull requests to `main`: the benchmark workloads, the
  fixer fuzzer and the corpus, results compared exactly, timings with a wide tolerance for the runner.
- Linux ruleset: CLINUX-A2 `sizeof_field` gets an unsafe fix, `sizeof(((struct s *)0)->f)` becoming
  `sizeof_field(struct s, f)` when the macro is known; the CLINUX-A1 `array` fix also takes a `sizeof` of a type,
  `kzalloc(n * sizeof(struct s), g)` becoming `kzalloc_objs(struct s, n, g)`.

- `jccs ui`: the Run panel takes a baseline file, `No baseline` and `Changed lines` since a ref; **Findings** lists
  the known findings of the baseline with `K` (dimmed, `known`), the Overview gets a `KNOWN` tile, and Project >
  Maintenance writes the baseline (`B`).

- Fix suggestions in pull request reviews: `jccs check --changed-lines <ref> --report review:<file>` writes the
  fixes of the findings on the changed lines (new report format, schema `1`), and
  `sources/integrations/review/post.py` posts them as **GitHub** review suggestions or **GitLab** merge request
  discussions, updating its own comments on the next run (at most 30 per run). The GitHub Action gets the inputs
  `review` and `token`.

- The HTML report has a History section once the project has two recorded full runs: the findings per severity and
  the score of the last 50 runs, and a line per top rule over the runs recorded by JCCS 3.9.0 or later (the top
  rules of this run before that), as inline SVG charts (no script).
- With `--changed-lines`, the SARIF report gives the fix of each finding whose fix lies inside the changed lines
  (`fixes` of the result), which GitHub code scanning shows as a suggested change.
- `jccs watch`: `r` + Enter runs the check again at once, without a file change.
- Report formats `jsonl` (JSON Lines: the run, one line per diagnostic with the keys of the JSON report, the summary;
  `.jsonl`) and `markdown` (the result, the totals and a table of findings, for a pull request comment or a wiki;
  `.md`), for `--format` and `--report`.
- `jccs ui`: Project > Configuration lists `[files]`; `l` adds a glob and its language or file kind, chosen from the
  values the run knows, and each entry is checked as you edit it.
- JSON Schemas of `jccs doctor --json` and `jccs explain --json`, next to the report schema
  (`sources/outputs/json/doctor.schema.json`, `explain.schema.json`).
- `make release-prepare RELEASE=x.y.z` and `make release-check` (maintainers): write the version in its three places
  and the CHANGELOG heading, or check that the three places agree.

### Fixed

- `jccs watch` and the live mode of `jccs ui` now notice a change to a file without extension that an addon language
  recognises by its shebang (`bin/tool` starting with `#!/usr/bin/env python3`).
- The zsh, bash and fish completion of `--ruleset` offers a ruleset name that several languages share (`google`) as
  `<language>=<set>`, once per language, instead of one bare name that `--ruleset` refuses as ambiguous.
- The progress line also covers the two waits before the files are checked: `Configuring` (configuration, addons,
  rules, plan) and `Building context` (decoding the files of the project).
- A warm check of a project with many findings served only part of the files from the result cache (853 then 1 563
  of 2 174 on the JCCS repository): the size limits of the cache deleted the entries the run had just written. The
  entries a run reads or writes are now kept; a second run of an unchanged project serves every file.
- Recording a run in the history wrote its snapshot with the slow streaming JSON encoder: about 4 s on 134 000
  findings, now a fraction of a second. A warm check of the JCCS repository went from 14-16 s to 11 s.
- The C parser reads a call argument that is only a type (`offsetof(struct s, f)`, `va_arg(ap, int)`, a macro given
  a known typedef) instead of giving up on the region: fewer `jccs/syntax-error` regions on real code (5 fewer in
  lua), and the rules now check the code of those regions.
- The end of a check (`Finishing` in the progress line) analysed again every file that may hold a `jccs:` directive
  to read its comments, and built every finding twice: about 10 s on the JCCS repository, now under 1 s. The
  directives are read while the file is analysed for its checks, in the worker processes too.
- `jccs check --fix --unsafe-fixes` stopped with `internal error: IndexError` when a split chain of assignments
  (`a = b = 0;`) was followed by a preprocessor directive in the same file.

## [3.8.0] - 2026-12-22

Addon API: 1.2

### Changed

- **Breaking for JSON readers:** the JSON report `schema_version` is `4` (adds `summary.baseline` and
  `summary.changed_lines`), `watch -f json` lines are `4` (they embed that report), `jccs info --json` is `3` (adds the
  `cache_key` query), new `.JCCS/jccs.ini` files say `version = 5` (adds `baseline`), and the update state file
  (`~/.local/state/jccs/update.json`) is `2` (adds the update notice keys). Older files are still read;
  `jccs doctor` offers the upgrade.
- Internal: JCCS knows when it runs as a binary compiled by Nuitka (`compiled_binary`): `jccs ui` then runs its
  child commands with the binary and its checks on one core, instead of failing on Python options the binary does not
  take. No change for an install from PyPI or a checkout.

### Added

- JCCS tells you when a new release exists, without slowing anything down: once a day at most, a command run in a
  terminal starts a check in the background, and the next terminals show
  `jccs 3.9.0 is available (you have 3.8.0): run jccs update`. The first command run in a terminal asks once whether
  to show it in new terminals (`[Y/n]`): yes adds a marked block to `~/.bashrc`, `~/.zshrc` or `config.fish`, after
  a backup, that only reads a file; no prints the line at the end of `jccs` output once a day instead. Also: a `⬆`
  mark in the prompt segment and in the `jccs ui` header, a banner on the System tab, `jccs init
  --install-update-notice` and `--remove-update-notice`, the `[update] check` and `notice` keys of the global
  config, `JCCS_NO_UPDATE_CHECK=1`, and two `jccs doctor` checks (`shell.update_notice`, `install.update_notice`).
  CI runs and pinned versions never check.
- The progress line of `jccs check` and `--fix` is a coloured bar as wide as the terminal: the done part goes from
  red to green, and the percentage sits in its middle in the opposite colour of the bar. Without colours it stays the
  text line. The line is erased as soon as its step is done, and before anything else is printed, such as the
  long-check warning.
- The progress line follows every step of a check that can take more than a second, not only `Reading`, `Parsing`
  and `Checking`: `Loading`, `Indexing`, `Reading cache`, `Collecting results`, `Saving cache`, `Checking project
  rules`, `Finishing`, `Writing report` and `Recording history`. `Checking` shows from 0%, while the workers start.
- A baseline of the known findings, to adopt **JCCS** on an existing project: `jccs check --baseline-write <file>`
  writes every finding of the run to a JSON file, and `jccs check --baseline <file>` (or `[jccs] baseline` in
  `.JCCS/jccs.ini`) hides them, so only new findings are shown, counted and fail the run. The summary says how many
  were hidden and how many are fixed; write the file again to prune them. `--no-baseline` ignores the key for one run.
  SARIF reports mark each result `new` or `unchanged`.
- `jccs check --changed-lines <ref>` (or `:staged`) reports only the findings on the lines added or changed since a
  git ref, for pull requests and pre-commit hooks; the GitHub Action has a `changed-lines` input.
- Two report formats: `codeclimate` for GitLab Code Quality and `checkstyle` for Jenkins Warnings NG and other CI
  tools (`-f codeclimate`, `--report checkstyle:<path>`).
- `jccs info --cache-key` prints a key for the CI cache of the result cache; a project copied to another folder is
  served from the cache it carries.
- A portable archive on each GitHub release, `jccs-<version>-linux-x86_64.tar.gz` with its `.sha256`: a folder with
  **JCCS**, the terminal UI and their own **Python** (CPython 3.15), so nothing else is needed on the machine. Unpack
  it and run `install.sh`; `jccs info --build` says `source: archive`, and `jccs update` and `--rollback` replace the
  folder with the archive of another release, checked against its checksum. Every command works from it; addons are
  not available in it.
- For maintainers: `make archive` builds and tests the archive (`scripts/build_archive.py`), and the release attaches
  it after its tests: the JarTest suite run by the embedded Python, the self-test, `jccs doctor`, a feature matrix of
  every subcommand (`tests/JT/ARCHIVE`), and the same results as the wheel.

### Fixed

- `jccs check -V` no longer spends time counting the findings of every rule one rule at a time (0.7 s on 900 files
  and 130 000 findings).
- `C-L3` (and the binary operator spacing of the other rulesets) checks the `=` of a declaration with an initialiser,
  as in `int x=a;`, like an assignment; `--fix` spaces it.
- `jccs watch` and the live mode of `jccs ui` run again when a file of an addon language changes, such as `*.py`; only
  C sources, headers and Makefiles started a run.
- A broken global config (`~/.JCCS-global/config.ini`) is reported on every `jccs check`, also with `--no-history`
  or `--ci`; it was ignored silently, its `[addons] disable` included.
- `jccs rule --delete` removes a custom rule file even when that file is the invalid one that stopped every command.
- `jccs rule --import` of a rule exported from a ruleset says to change its code or to use `rule --duplicate`.
- `jccs doctor` reports a relative `JCCS_GLOBAL_DIR` as an error, as the other commands refuse it.
- A closed pipe (`jccs ... | head`) ends the command quietly with exit code `0`, instead of an error or an internal
  error.
- `jccs rule --show` marks an unsafe fixer with `(unsafe)`; the `jccs ui` banners keep text in brackets such as
  `[jccs]`; both crash diagnostics name an addon the same way (`sample 0.1.0`); an unknown rule selector is never
  suggested as its own correction; the limits verdict no longer says `limits limits exceeded`; the help of
  `--summary-only` and of `stats --min-severity` matches what they do.
- For maintainers: the API surface test reads the annotated attributes of classes on **Python** 3.14 and later,
  where class annotations are evaluated lazily.

## [3.7.0] - 2026-12-21

Addon API: 1.2

### Added

- `jccs check --fix` shows its progress on the progress line of the check: `Collecting fixes` while the fixes are
  prepared and proved, `Fixing` over the files and the groups of fixes of each pass, then `Checking` over the files
  checked again, with the pass number from the second pass on (`Fixing (pass 2) 12/40 files (30%)`).
- `jccs ui`: **Fixes** > **Session** has an **Include unsafe fixes** check box. The unsafe fixes are then listed,
  marked `unsafe`, each one skipped until you accept it with `y` (`a` and `A` never accept one); the written files
  are those of the review.
- For maintainers: `make bench` runs fixed benchmark workloads of `check` and `--fix` against a committed baseline
  (`make bench-update` writes it), and `make fuzz` fuzzes every fixer on mutated rule examples, saving each failing
  case as a test.

### Changed

- `jccs check --fix` is faster on large projects (plan 30). With `--unsafe-fixes`, a fix of several files that edits a
  header shared by many files (the `const` of a parameter, a rename) cost time that grew with the square of the
  project: 107 s for 100 files, about 25 min for 400; it is now 5 s and 27 s.
- Fixes of several files whose edits do not overlap are applied together in one pass. Before, the fixes that edited
  one file went one per pass, and a run stopped after 20 passes with fixes left (about 20 renames of the names of one
  header); now one run applies them all.
- `--fix` fixes the files of each pass in the worker processes of `--parallel` (default `auto`, as for the check;
  `-p 1` fixes in one process). `jccs ui` fixes in one process.
- `--fix` starts from the analysis of the check instead of analysing the project a second time.
- `--fix` keeps the analysis of each file for the whole pass instead of analysing it again for each fix: a C++
  project of 80 files fixed with `--unsafe-fixes` takes 11 s instead of 37 s.
- After each pass, `--fix` analyses again only the files that changed and the files that depend on them, as a cached
  check does, instead of the whole project: on the test corpora, 2 to 3 times faster (61 s to 21 s for a Python
  project fixed in 5 passes). The result is the same as before.

### Fixed

- `--fix` reported "pass limit reached" for a run whose last allowed pass reached a fixpoint: it now checks once more
  for fixes left.
- The `C-L4` brace fix copied the tab of a line indented with a tab into the lines it adds, under a ruleset that
  indents with spaces, which created indentation findings no fix could clear; that case is now left to you.

## [3.6.1] - 2026-12-17

Addon API: 1.2

### Fixed

- The API reference of `addon_contract_suite` (`jccs_api.testing`) told addon authors to install an `addon-dev`
  extra, which does not exist: it now says to install `jarbin-toolkit-jartest` next to **JCCS**.
- `jccs rule --help` said `--category` scopes `--list` and `--show`: it scopes `--list` and `--search`, as the
  refusal says.
- `jccs rule --json` with an action that has no JSON output named every JSON action but `--list-rulesets`.
- The flag reference gave `watch --min-severity`, `--cache` and `--no-cache` the release 2.1.0, before `watch`
  existed: they date from 2.2.0.

## [3.6.0] - 2026-12-16

Addon API: 1.2

### Changed

- `jccs doctor --json` is at schema `3`: each check has a `level` (`auto`, `confirm`, `hint`, or `null` for `ok` and
  `skipped`), `summary` has `confirm`, and the new group `environment` and the new checks below appear. `addons.path`
  becomes `environment.addons`; the JSON keeps a copy under the old ID, with `"deprecated": "environment.addons"`,
  until 3.7.0. `doctor --only addons` no longer gives it: use `--only environment`.

### Added

- `jccs doctor` checks more of the installation and its settings (plan 29):
  - `environment` group: `HOME`, `JCCS_GLOBAL_DIR`, a non-UTF-8 output or locale, the addon development variables,
    `TERM` for `jccs ui`;
  - `install.interpreters` (a `jccs` whose Python is gone), `install.checkout` (a `make install-bin` launcher whose
    checkout or `.venv` is gone), `install.pipx_path`, and `install.ui` warns about another **Textual** version;
  - `project.writable`, `project.schema` (an older or newer `jccs.ini`), `project.hook_languages`, and
    `project.hooks` warns about an old pre-commit `rev:` or a pre-commit hook that is not installed;
  - `global.history_old`, `global.backups`, `integrations.notify`, `integrations.pre_commit`,
    `integrations.action`, `addons.<name>.requires` and `addons.<name>.copies`;
  - `shell.prompt` warns when the start-up file loads `jccs prompt` but `jccs` is not on `PATH`.

- `jccs doctor --fix` repairs four more problems: it moves aside a fix journal whose manifest is unreadable, rewrites a
  **JCCS** git hook that differs from the one `jccs init` writes now (the old hook kept as `pre-commit.bak-<time>`),
  makes a read-only history store of yours writable again (`chmod u+w`), and compacts a result cache over 512 MiB
  (old entries pruned, free space returned). A git hook **JCCS** did not write is reported and never touched.

- `jccs doctor --fix` repairs, after a question of its own for each, the problems that need an installer or an edit
  of a file you commit: it reinstalls **JCCS** with its own installer (missing dependencies, broken built-in rules,
  a `jccs` whose Python is gone, a missing pipx link), installs **Textual** at its pin, moves aside the launchers of
  another or a removed checkout, installs a missing addon or one whose manifest or API fails, sets the `rev:` of the
  `jccs-check` pre-commit entry, and upgrades an older `.JCCS/jccs.ini` schema (with a `.bak-<time>` copy). `-y`
  never answers these questions; without a terminal they are listed as `needs a terminal`. An installer runs at most
  5 minutes. The text output marks them `(jccs doctor --fix, asks first)`, and `jccs ui` names them in the detail of
  System > Doctor (its Repair never runs them).
- `jccs doctor --fix --no-install` offers none of these repairs, for CI and scripts.
- `jccs check --timeout <seconds>`: a time budget for CI runs. Once the run has taken that long, it checks no more
  files: each file left gets one `jccs/timeout` line, the findings of the files checked are kept, the run exits `5`
  (`TIMEOUT` in the result line, `"status": "timeout"` in JSON) whatever its findings, and it is not recorded in the
  history. A file in progress is never interrupted. `--timeout` cannot be combined with `--fix`.
- `jccs ui`: each row of the jobs panel starts with a stop button (`✕`); one click stops the job, as `c` does.
  Stopping a running check now ends it at the next file, instead of letting it run to its end in the background.
- `make tests-doctor-install` (developers): a test that installs the checkout by each install method (checkout, pipx,
  uv tool, pip in a virtual environment, pip `--user`), offline once it has filled the uv cache, and checks what
  `jccs doctor` says about each. It is not part of `make tests`; a workflow of its own runs it on pull requests.

### Fixed

- A missing module of a dependency of **JCCS** (a package removed from its environment) stopped every command with an
  internal error, `jccs doctor` included. It is now `jccs: error: the Python module '<name>' is missing: this
  installation of JCCS is incomplete.`, exit code `4`, with a hint to reinstall.
- **JCCS** installed with **pipx** or `uv tool` in a moved folder (`PIPX_HOME`, `UV_TOOL_DIR`) was taken for a **pip**
  install: `jccs update`, `jccs addons` and `jccs doctor` gave **pip** commands. The metadata file of **pipx** and the
  receipt of **uv** are now read.
- `jccs doctor` said the history store was healthy while every run printed `history not recorded`: the `-wal` and
  `-shm` files next to it were read-only. It now reports them, and `--fix` makes them writable too.
- `jccs doctor` wrote `-wal` and `-shm` files next to the history store although it promises to write nothing without
  `--fix`: it now opens the SQLite files immutable.
- `jccs ui`: a line entered in the console within a tenth of a second after a command ended was sent to the input of
  that ended command and lost, and `Ctrl+C` then said `a write cannot be cancelled once started`. The line now runs
  as a new command, and `Ctrl+C` clears the field.

## [3.5.1] - 2026-12-16

Addon API: 1.2

### Added

- `jccs doctor` checks `install.launchers` (a second `jccs` on `PATH`, or one that runs another **Python** than
  **JCCS**) and `install.pipx` (the `jccs` link of a **pipx** install taken by another file, "symlink missing").

### Changed

- `jccs ui` without **Textual** names the **Python** that looked for it. When the installer of **JCCS** is unknown
  (a system **Python**, `pip install --user`), the hint says so, points to `jccs doctor`, and installs **Textual** for
  that **Python**, instead of a `pipx inject` command that changed another environment.

### Fixed

- A warm `jccs check` analysed again every file whose text held `jccs` or a native marker (`noqa`, `NOLINT`), only to
  read its suppression directives: the directives of a file are now kept in the result cache, and a file that names
  `jccs` without a directive (`jccs_api`, `.JCCS`) is no longer read for them. A warm run of the JCCS repository
  goes from 40 s to 12 s.

## [3.5.0] - 2026-12-15

Addon API: 1.2

### Changed

- **Breaking for older readers:** the JSON report is at `schema_version` 3 (`run.suppressions`,
  `summary.suppressed`, `diagnostics[].suppressed`); `.JCCS/jccs.ini` is at schema 4 (a file that uses
  `[suppressions]` is refused by JCCS 3.4.0 and older); presets are at schema 3. Older files are read unchanged.
- Other JSON outputs gain suppression fields: `stats --json`, `history --json`, `explain --json`,
  `rule --list/--show --json` and `watch -f json` are at schema 3; the history store is at schema 4 (older stores are
  migrated, their runs count 0 suppressed findings) and history snapshots at schema 3.
- The fingerprint of a finding ignores a comment that holds a `jccs:` directive on its line, so adding a trailing
  directive keeps `--since-last` and the history stable.

### Added

- Inline suppression (plan 25): `jccs: ignore[<rules>] -- <reason>` in a comment of any checked language, with the
  verbs `ignore` (the line), `ignore-next` (the next line of code), `ignore-begin` / `ignore-end` (a block) and
  `ignore-file`. Selectors name rule codes, aliases or qualified rule IDs, optionally with a check; wildcards are
  refused. A suppressed finding stays in the results, never counts, is never fixed, and is counted on a
  `Suppressed:` line.
- `[suppressions]` section (`policy = allow | require-reason | forbid`, `native`, `unused`) and
  `[rule:<id>] suppressible = false`. The built-in presets set it: `epitech` forbids directives (the graders ignore
  comments), `linux` and `gnu` require a reason.
- Hygiene diagnostics `jccs/invalid-suppression` (`minor`), `jccs/unused-suppression` (`info` by default) and
  `jccs/ignored-suppression` (`info`, never counted).
- `jccs check --show-suppressed` lists the suppressed findings with their directive; `--no-suppressions` honours
  none, for audits, and is not recorded in the history. Both flags exist on `jccs watch` too.
- An unsafe fixer removes unused directives and unused selectors (`jccs check --fix --unsafe-fixes`). No fix runs on
  a suppressed finding, and a fix that would change or move a directive is refused.
- Suppressions in the other commands: `--since-last` and `jccs watch` show `Suppressed: <n>` for findings of the
  previous run now suppressed (never counted as fixed); `jccs stats` and `jccs history` count suppressed findings;
  `jccs explain` explains the three hygiene codes and prints `Suppressible:` with the directive of each rule (also
  `jccs rule --show`); `jccs ui` has a `suppressed` toggle (`u`) in the findings view, the directive in the detail
  pane, and `--no-suppressions`.
- Reports: SARIF results carry `suppressions` (`inSource`, `accepted`, the reason as `justification`); JUnit lists
  suppressed findings as skipped under `--show-suppressed`; the HTML report has a `Suppressed` section; GitHub
  output prints the `Suppressed:` line.

### API

- `jccs_api` 1.2: `NativeSuppression`, `NativeScope`, `NextLine`, `NativePosition` and
  `Language.native_suppressions` let an addon declare the suppression comments of other tools (`# noqa: E501`,
  `// NOLINT(...)`) that JCCS honours in its language. The `separator` of a form is a regular expression (names
  separated by commas or spaces), and a name list wrapped over several lines of one block comment is read whole.
- `jccs_api.NativeExample`: `NativeSuppression.examples` holds example comments with the codes they suppress;
  `jccs addons --test` runs each one as a test (`addons/<name>/native/<language>/<tool>/<n>`).

### Fixed

- A file that is not UTF-8 no longer stops `jccs check` with an internal error (`UnicodeEncodeError` when the cache,
  the history or the output was written) when a finding quotes its text: the bytes that are not UTF-8 show as
  `\xe9` in messages and reports. The standard output and error escape a character they cannot encode instead of
  failing.

## [3.4.0] - 2026-12-13

Addon API: 1.1

### Added

- Addon file kinds can claim multi-dot extensions such as `*.d.ts`: the glob matches the end of the file name, in
  any case (before, only the last suffix was compared, so such a claim never matched). Between two kinds of one
  language, the most specific pattern wins a tie (`*.d.ts` beats `*.ts`), whatever the order of the kinds; the
  rules between languages are unchanged. Groundwork for the official TypeScript addon (plan 27).
- `where.field.<name> = <value>[, <value>...]` selects the nodes of `manual_review`, `node_forbid` and `node_metric`
  by a field of the node: `true` / `false` for a boolean, `none` for a missing field, strings as written; several
  values accept any of them. `where.min_lines = <n>` keeps the nodes that span at least `n` lines. Both work on C and
  on addon languages; a malformed key or value is refused when the rule loads.
- Positional contexts for addon languages: a unit may give the contexts of a node through an optional
  `node_contexts(node)` method (such as `condition` or `type_annotation`, which no node kind names), and
  `where.context` / `where.not_context` of the generic primitives use them. Before, such a context selected nothing.
  The addon API surface is unchanged.
- Documentation templates for the C rulesets, as unsafe fixes (`jccs check --fix --unsafe-fixes`, preview with
  `--diff`): `CGNU-F3` inserts a function comment (what it does, each argument in upper case, the return value),
  `CGNU-G3` a file header (file name and purpose), `CGNU-G6` a comment on each static or global variable, `CGNU-G7`
  the condition of `#else` and `#endif` with its sense (`#endif /* not FOO */`), and `CLINUX-F6` a kernel-doc comment
  (`name() -`, `@argument:`, `Return:`). The parts the code decides are filled in, "Describe ..." placeholders stand
  for the prose; a template is refused when it would change anything but comments, and the fixed file gets no new
  finding from the ruleset.
- `C-G1` header template, an unsafe fix of the `epitech` (C) and `make` (Makefile) rulesets: inserts the standard
  Epitech header (current year, name of the project root holding `.JCCS/`, "Describe the purpose of <file>.") or
  repairs an `EPITECH PROJECT` comment, keeping its year, name and description. `jccs_api`: `FixContext.root` and
  `Fixer.proves_comments_only` (a fixer proving comment-only edits may fix a language without a verifier).
- `CLINUX-F6` check `exported`: an exported function (`EXPORT_SYMBOL*`) needs a kernel-doc comment (`/**`) before it;
  `preceding_comment` gains the items `exported_function` and the parameters `opener` and `export_macros`.
- The official addons (Python, C++, TypeScript) insert a documentation template for their rules that require
  documentation, as unsafe fixes in the form of each ruleset's guide (see the CHANGELOG of each addon).
- `jccs_api.testing.run_fix(..., unsafe=True)` applies the unsafe fixes too, like `--unsafe-fixes` (`API_REVISION`
  1: addons that use it declare `api=(1, 1)`).
- `--fix` checks every rule of the ruleset on a fixed file: a fix that gives another rule a new finding that no fix of
  the run clears is rejected (`jccs/fix-rejected`, `rule <id> gets a new finding`). A `C-L6` blank line after the
  declarations of a 20-line function no longer creates a `C-F4` finding; a new finding that another fix clears (a
  JSDoc made multi-line, then re-indented) is fixed in the next pass. A rejected batch is retried by halves, which
  keeps the cost low (about 20 % more time on 1000 files with only accepted fixes).
- Fix proofs (`jccs_api` revision 1): a fixer names the proofs of its edits (`Fixer.proofs`, `Fixer.proof`), checked on
  each fix alone before it is proposed; the C verifier accepts a safe fix under its named proof (`comment_layout_only`).
  `Fixer.proves_comments_only` keeps working and stands for the `comments_only` proof.
- Unsafe fallback of a safe check (`Fixer.fallback`, `Fixer.fallback_proof`): applied only with `--unsafe-fixes`,
  reported as an unsafe fix.
- Indentation of the ruleset for fixers: `FixContext.indent` (`jccs_api.fixers.IndentStyle`, from the indentation
  rule: unit, tabs, GNU brace levels) and `FixContext.insert_line`.
- Project view for fixers (`jccs_api` revision 1): `FixContext.project` (`jccs_api.fixers.FixProject`) gives a fixer
  the files, units and cross-file indexes of the project, the `[addon:<name>]` settings and the frontend hints the
  check used, `analyse` to analyse a text like the check did, and for C `is_used_outside`, `uses`, `callers`,
  `definitions` (positions as `NameUse`), `resolve_include` and `macro_names`. It is built once per pass and shared.
- Name-case converter for every language (`jccs_api.naming`, revision 1): `split_name` and `split_words` cut a name
  into words (separators, case changes, known acronyms, digits), `convert_case` writes it in `snake_case`,
  `upper_snake`, `upper_camel`, `lower_camel`, `k_camel`, `capitalized` or `cap_words` (`loadHTTPURL` gives
  `loadHttpUrl`), adds a required prefix or suffix (`_t`, `Error`) and returns `None` rather than guess or write a
  reserved name (`_X`, `__x`).
- Safe fixes for more layout checks, at the indentation of each ruleset (4 spaces for `epitech`, a tab for `linux`, 2
  spaces with braces one level in for `gnu`): `C-L1` and `CLINUX-L2` put a second statement, or the statement of an
  `if`, `while`, `for`, `switch` or `else`, on its own line (`split_statements`); the `level` review items of `C-L2`,
  `CGNU-L2` and `CLINUX-L1` re-indent a statement line to its expected level (`reindent_line`); `CLINUX-L1` `spaces`
  indents with tabs (`indent_with_tabs`); `CLINUX-L4` removes the spaces inside parentheses and around `.` and `->`
  (`close_token_gap`); `CGNU-L3` and `CLINUX-L3` move braces (`place_braces`, now with GNU braces on their own line);
  `CGNU-F2`, `CGNU-V2` and `CGNU-L1` put function names and braces in column one and indent a `{`, `(` or `[` found
  there (`column_one`). A case the fix cannot handle (a comment in the way, a `case` label, a continuation line) is
  left alone, and a split that makes a function too long is rejected.
- Unsafe fixes that change C tokens (`jccs check --fix --unsafe-fixes`), each proven on its own edit before it is
  proposed: `C-F6` writes `void` in an empty parameter list (`void_parameter_list`); `C-L5`, `CGNU-L7` and
  `CLINUX-L5` split `int *a, b = 2;` into one declaration per line (`split_declaration`); `CLINUX-C2` removes the
  braces around a single simple statement and adds them to every branch or loop body that needs them, and `CGNU-C1`
  braces an if-else nested in another if (`fix_braces`); `CLINUX-F5` removes `extern` from a prototype
  (`prototype_form`); `CLINUX-A1` `cast` removes the cast of a kernel allocator (`kernel_alloc`); `CLINUX-H1`
  `constant_parentheses` wraps a macro body in parentheses (`macro_body`). Comment fixes: `CLINUX-H2` `endif_comment`
  notes the condition after a long `#endif`, `CGNU-G7` `sense` rewrites a comment that states the condition in the
  wrong sense (`comment_conditional`), and `CGNU-G5` puts two spaces after a sentence and a capital letter at its
  start (`comment_sentences`). A case the fix cannot prove (a comment in the way, a macro call, a type in a macro
  body, an abbreviation) is left alone. New C proofs in `sources/fixers/verify.py`: `inserted_tokens_only`,
  `removed_tokens_only`, `same_declarations`, `same_tree_modulo_braces`, `wrapped_macro_body`.
- Include guard, an unsafe fix of `C-H2` and of `#pragma once` (`language_extensions`): a header without a guard gets
  `#ifndef MY_LIST_H_`, `#define MY_LIST_H_` after its leading comments and `#endif /* !MY_LIST_H_ */` at its end,
  its directives indented one more level (`C-G3`); `#pragma once` is replaced by the guard
  (`insert_include_guard`). Refused: a partial guard, CRLF line endings, a guard name the file, a macro or another
  file of the project already holds. Proof: `added_directives_only`.
- Renames within one file, an unsafe fix of `C-F2`, `C-V1`, `CGNU-V8` and `CLINUX-V2` (`rename_identifier`): a name
  in the wrong case is renamed at its declaration and at every use in its file (`countItems` to `count_items`, a
  typedef `age` to `age_t`, a constant macro to upper case), for parameters, locals, labels, macro parameters, fields
  and the names of a `.c` file that no other file can see (`static`, or in the file of `main`). A name another file
  uses or declares, a name in a string, given to a stringifying macro or built by `##`, and a new name that already
  exists are refused. Proof: `consistent_rename`.
- Renames across files (`rename_identifier`, a multi-file fix): a function, global variable, typedef, tag, field,
  macro or enumerator that a header or another file uses is renamed in every file of the project at once
  (`getValue` to `get_value` in the header, its definition and its callers). Only in a program (a file defines
  `main`); refused for a library symbol the project only declares, a function or variable defined twice or `static`
  somewhere, a field declared twice, a local of the same name in another file, a new name another file holds, and a
  name that a Makefile, a C++ file or a source file the check does not read (excluded, ignored by git) mentions.
  Proof: `consistent_rename` in each file.
- `C-A1` `add_const` also writes `const` in the prototypes of the function in other files (a header), as one
  multi-file fix; a prototype of another type, a definition in another file and a `static` function declared
  elsewhere are refused.
- `C-F6` (`void_parameter_list`) and `CLINUX-C2` (`fix_braces`) now see the macros of every file of the project
  (`FixContext.project`): a declarator named by a macro of a header, or a call of a lower-case macro of a header, is
  left alone.
- Safe fixes for more line and layout checks: `C-G6` `backslash_end` and `C-H3` `single_line` join a line ended by a
  backslash to the next one (`#define ADD(a, b) a + b`; `join_continued_lines`, proven by the new `splice_only`
  proof, which keeps a joined `#define F\` then `(x)` function-like); `CGNU-L5` breaks an expression before an
  operator instead of after it (`break_before_operator`); `CGNU-C1` `else_if` joins `else` and `if` on one line and
  moves the nested statement one level left (`join_else_if`). A backslash inside a string or a comment, a splice
  inside a token, a comment in the way and a joined line past the column limit are left alone.
- Make fix verifier (`MakeVerifier`): Makefiles are compared by their logical lines, recipes and comments, so Make
  rules may have safe fixes. New rule `C-G6` of the `make` ruleset (`carriage_return`, safe fix
  `normalize_line_endings`): a Makefile with CRLF line endings is converted, and with `--unsafe-fixes` gets its `C-G1`
  header in the next pass (before, it never got one).
- Unsafe comment fixes: `CLINUX-F6` `multi_line` rewrites a long comment in the kernel layout (`/*`, ` * text`, ` */`;
  `reflow_block_comment`); `CLINUX-G4` deletes an editor modeline, its line or its whole comment
  (`remove_modeline`); `CGNU-G3` `file_name` writes `name.c -- ` at the start of the header comment or replaces a
  wrong file name (`header_file_name`); `CLINUX-F6` `exported` turns a `/* */` comment before an exported function
  into its kernel-doc comment (`/** name() - <its text> */`); `CGNU-G7` and `CLINUX-H2` comment the `#else` and
  `#endif` of an `#elif` chain with the condition of its last branch. ASCII art, a modeline sharing its line with
  other text and a line past the column limit are left alone.
- `C-L4`, `CLINUX-L3` `closing`: with `--unsafe-fixes`, a `}` followed by a `//` comment and its `else` on the next line
  is joined to the `else`, the comment moved after the keyword (`} else { // c`), as the unsafe fallback of
  `place_braces`.
- Safe fix of `language_extensions` `escape_e`: `\e` in a string or a character constant becomes `\x1B`, or `\033`
  before a hex digit (`replace_escape_e`), proven by the new `same_literal_values` proof (every literal keeps its
  decoded values).
- Unsafe fixes that change or move C code, each proven on its own edit: `C-A4` writes `static` before a symbol no
  other file uses (`add_static`); `C-A1` writes `const` in a read-only pointer parameter, `char const *text`, in the
  definition and the prototypes of the file (`add_const`); `C-L1` `assignment_in_condition` and `CGNU-C2` move
  `x = f()` out of an `if` condition, before the `if` (`hoist_condition_assignment`); `C-L5` `beginning_of_function`
  moves a declaration to the top of the body, its initializer left as an assignment (`hoist_declaration`);
  `CLINUX-L2` `comma_statements` splits `a = 1, b = 2;` into statements (`split_comma_statement`); `CLINUX-F5`
  `parameter_names` names the parameters of a prototype as its definition does (`prototype_form`); `CLINUX-A1`
  `structure_name` writes `sizeof(*p)` (`kernel_alloc`); `CLINUX-A2` `array_size` writes `ARRAY_SIZE(a)`
  (`kernel_macros`); `CLINUX-V5` `integer_value` writes `true` and `false` (`bool_literals`); `CLINUX-G3` moves
  `EXPORT_SYMBOL(name);` under its function (`move_export`); `CLINUX-H1` `parameter_parentheses` wraps the uses of a
  macro parameter and `multiple_statements` wraps the statements of a macro in `do { ... } while (0)` (`macro_body`).
  A case the fix cannot prove is left alone: a symbol another file sees, a function used as a pointer, an assignment
  after `&&`, a `const` or shadowed declaration, a pointer instead of an array, a macro used in an expression. New C
  proofs in `sources/fixers/verify.py`: `replaced_tokens_only`, `token_permutation`, `parenthesized_parameters`,
  `do_while_body`; statement mover `sources/fixers/statements.py:move_lines`.
- Multi-file fixes (`jccs_api` revision 1): a fixer edits another file of the project by giving the edit its
  `path` (`Edit(start, end, text, path)`). The fix is checked file by file (each file passes its proof, its
  verifier and the check of the whole ruleset, rules of project scope counted with every edited file replaced) and
  applied whole or not at all; `--diff` shows every file, `--fix -i` and the fix session of `jccs ui` ask it once as
  one unit, and the fix journal restores all its files. A file that fails rejects the fix
  (`jccs/fix-rejected`, `in <file>: ...`).
- `jccs check --rollback` restores the files of a multi-file fix all or none: when one of them was edited since the
  fix, the others are kept too (`kept with <file>, edited by the same fix`), and a failed write puts back the files
  of the fix already restored. The fix journal manifest records the files of each such fix (`groups`, schema version
  2); journals of version 1 are still read, each file restored alone.
- After `--fix`, the summary `Fixed: N fix(es) in M file(s)` counts every file a fix changed, the other files of a
  multi-file fix included (before, only the file of its finding). A run goes on past 5 passes, up to 20, while each
  pass applies a multi-file fix, so that the renames of many names of one header finish in one run.
- Safe fix of `CGNU-G2`: a form feed that shares its line goes alone on its line, and a form feed inside a function
  body is removed (`place_form_feed`).
- Unsafe fixes that rewrite or move C statements, declarations and comments, each proven on its own edit: `C-C2`
  `unused_value` writes a ternary statement as an `if` / `else`, leaving out a literal arm (`ternary_to_if`); `C-L1`
  `logic_statement` writes `ok && run();` as `if (ok)` then `run();` (`logic_to_if`); `C-L1` and `CLINUX-L2`
  `several_assignments` split `a = b = 0;` into `b = 0;` then `a = b;` for names of one type (`split_assignments`);
  `CGNU-G8` and `CGNU-L6` move a function or extern declaration before the first function definition
  (`move_declaration_up`); `CGNU-V6` declares a structure tag apart from its variables or typedef
  (`split_record_declaration`); `C-F8` moves a comment of a function body above the function
  (`move_body_comment`). Nested ternaries, chains of operators, names of different types, a comment on a moved
  declaration, a type declared between, anonymous structures and commented-out code are left alone. The statement
  mover `move_lines` gains `indent` and `suffix`, and `token_permutation` accepts stream proofs (`comment_layout_only`).
- Unsafe fixes that rewrite C tokens, each proven on its own edit: `CLINUX-A1` `array` writes
  `kzalloc_objs(*p, n, g)` for `kzalloc(n * sizeof(*p), g)` (`kernel_alloc`); `CLINUX-V5` `double_negation` removes
  the `!!` of a value given to a `bool` (`bool_literals`); `language_extensions` `keyword` writes the standard keyword
  for `__inline__`, `__restrict`, `__const`, `__signed__`, `__volatile__` and `__alignof__` of a type
  (`standard_keyword`); `CGNU-H1` writes an integer constant macro as an enum constant (`define_to_enum`); `CGNU-V3`
  writes the implicit `int` (`explicit_int`); `CGNU-A10` and `CGNU-A16` remove the final period of a message and
  replace its grave accent (`gnu_message_text`); `CGNU-A14` replaces the own declaration of a system function with
  the include of its header (`include_instead_of_declaration`); `CLINUX-A3` `warn_on_once` writes `WARN_ON_ONCE` and
  `WARN_ONCE` (`warn_once`); `CLINUX-F1` `split_string` joins a string broken across lines (`join_string`);
  `CLINUX-G5` writes an assembly template one instruction per string (`split_asm_template`). New proofs
  `alias_tokens` and `same_concatenated_literals` (the concatenated value of adjacent literals, optionally with the
  assembly line layout). `CLINUX-A2` `sizeof_field` stays without a fix: the C parser does not read a type name as a
  macro argument.

### Changed

- `make install` and `make update` also install the official addons of the checkout (`jccs-cpp`, `jccs-python`,
  `jccs-typescript`) into `.venv/`, in editable mode; new target `make install-addons`. The sample addon is not
  installed.

- Rule file schema 5: `jccs rule --create` writes `schema = 5`, and the built-in rules use it. The check keys
  `where.field.<name>` and `where.min_lines` need schema 5 (`The key 'where.min_lines' needs schema 5.`); files in
  schemas 2 to 4 load unchanged. A rule file in schema 5 does not load on **JCCS** 3.3 or older.
- `manual_review` on an addon language names an unnamed node by its source text, on one line and cut at 40
  characters (`{a, b}` for `const {a, b} = x`), instead of `<anonymous>`.
- Faster checks of addon languages: `node_forbid`, `node_metric` and `naming` share the walk of each syntax tree with
  `manual_review`, and `project_view` no longer runs a slow protocol check on every call (about 20 % less time on a
  1000-file TypeScript project).
- A heuristic review item whose check declares a fix is fixed like a finding, with its applicability (`--fix` for a
  safe fix, `--unsafe-fixes` for an unsafe one), and counted in the `Fixed:` line; before, review items were never
  fixed. Manual review items have no fix.
- Two fixes inserting different text at the same place conflict: the second one waits for the next pass instead of
  being glued to the first.
- `C-L4`: a brace fix that a comment blocks is no longer applied in part (a `}` moved to its own line while a `//`
  comment kept its `else` on the next line); the brace stays as it is.

### Fixed

- `jccs ui`: the run panel no longer fails with "No nodes match '#run-title'" when a check of a git ref or a field
  event finishes while the panel opens or closes.
- `--diff`, `check --interactive` and the fix session of `jccs ui` split lines at ends of line only: a form feed no
  longer breaks a hunk.
- `C-L2` `tabulation`: a tab in the body of a block comment is now replaced by spaces (the fix was always rejected);
  a tab in the continuation line of a string is still left alone.
- `C-L2` and `C-L4` fixes indent with the `indent_unit` of the rule (a tab goes to the next stop of the unit, a moved
  body is one unit deeper) instead of a fixed 4 columns, so `C-L2` `unit` no longer reports their result.
- `--fix --unsafe-fixes` verified the safe fixes of a file only as strictly as the unsafe ones (no new parse error)
  when the file also had an unsafe fix, so a wrong safe fix could change the tokens of the program. The safe fixes of
  such a file now still have to keep the same program; one that does not is rejected (`jccs/fix-rejected`) and the
  other fixes of the file are applied.
- Fixes in a `.h` file that the project maps to another language (`[files] *.h = cpp:header`, `[jccs] languages`)
  were always rejected (`0 finding(s) before, 0 after`): the verification now analyses the file with the `[files]`
  entries and checked languages of the project.
- `--fix --interactive --unsafe-fixes` checked new findings as if only safe fixes ran: a fix whose new finding an
  unsafe fix of the run clears was rejected.
- Fixes of checks that read other files of the project (C++ `CPPCORE-SF12` include form, `CPPCORE-SF5` own header,
  `CPPGOOGLE-H5`, TypeScript `TSGOOGLE-S7` path aliases and `TSGOOGLE-K10` through a namespace import) were always
  rejected (`0 finding(s) before, 0 after`), because the verification saw the fixed file alone. These checks are
  now counted on the whole project with only the fixed file replaced, in that file and in the files that depend on
  it, so a fix that moves a finding to another file is rejected too.

## [3.3.0] - 2026-12-12

Addon API: 1.0

### Added

- `--parallel` (`-p`) of `jccs check` and `jccs watch`: the files are checked in several worker processes, `auto` by
  default (one per usable CPU, one process for small runs); `-p 1` checks in one process. The report does not depend
  on the number of workers; the run log records it.
- `jccs ui`: the **Parallel workers** field of the Run panel (Advanced section) is now available: `auto` by default or
  a number of workers, saved with the run settings and presets; it does not mark the result stale.
- `jccs ui` checks use the worker processes too: the UI starts their server before it draws, so a check never forks
  the running UI. When the server cannot start, the checks run in one process and the UI says so at start.
- Shell completion completes or describes every flag value: `auto` and 1 to the CPU count for `--parallel`, the fix
  journals for `--rollback`, `:staged`, branches and tags for `--changed-only`, the rule arguments and their enum
  values for `check -S` and `rule --set`, the categories for `rule --category`, the test groups for `--filter`,
  durations and today's date for `history --since`, the released versions for `update --pin` (fetched in 2 s at most,
  cached 10 minutes); Zsh shows the requirement of the other values (`-- number >= 0 --`), fish adds it to the flag
  description.

### Changed

- `--min-severity` of `check` and `watch` (and the minimum severity of `jccs ui` and `jccs stats`) now hides every
  result below it, including the results that count toward failure: before, the minimum dropped to `--fail-on`. The
  verdict and the exit code do not change, and the summary line names the hidden results that count:
  `Hidden: 26 below major (19 counted)`.
- `jccs check` is several times faster on large projects, with the same report: on the JCCS repository (1642 files,
  `python:pep8`) a cold check takes 23 s in one process and 7 s with `--parallel auto` on 12 CPUs, against 129 s in
  3.2.0; on 480 C++ files, 5 s and 3 s against 12 min.
- `jccs check` uses about half the memory on large projects: the analysis of a file is freed once its checks ran.
- `jccs watch` and `jccs ui` start each check faster: addon rule files that did not change are read once per session.

### Fixed

- The result cache now follows the cross-file dependencies declared by addons (a C++ header change re-checks the files
  that include it).
- The `Checking` progress of `jccs check` and `jccs ui` counts the files of the checked languages only, the same files
  as the long-check warning (`Checking 50/692 files` instead of `Checking 50/1641 files`); other files, such as
  Markdown, are still checked, without counting.

## [3.2.0] - 2026-12-12

Addon API: 1.0

### Added

- `jccs check` shows its progress on one line of stderr when stderr is a terminal: `Reading`, `Parsing` (C files),
  then `Checking <done>/<total> files (<percent>%)`. The line is rewritten in place and erased before the report; it
  is not shown with `-s` and quieter levels, `--ci`, `--stdin`, or when stderr is not a terminal. `jccs ui` shows the
  same progress in its header while a check runs, and the jobs panel adds the percentage to a running job.

### Changed

- Checks now run file by file (the checks that span the file set still run once, at the end): the findings are the
  same. A check that crashes gives one `jccs/internal-error` located on the file it crashed on, whose `data.files`
  also names the files it had left; the findings it produced on the files before are kept.
- The project configuration file is now `.JCCS/jccs.ini` (it was `.JCCS/.jccs.ini`; the `.JCCS` directory is
  already hidden). Every command renames an existing `.jccs.ini` before it loads the configuration: only the name
  changes, never the content or the schema version, and a notice asks you to commit the rename. `--config
  .JCCS/.jccs.ini` reads the renamed file. With both names present, JCCS stops with exit code 3. The rename is
  done until 4.0.0.

## [3.1.0] - 2026-12-12

Addon API: 1.0

### Added

- `jccs check` warns on stderr before a run estimated to last 10 seconds or more:
  `<n> files to analyse: this check may take about <duration> (estimated from the file sizes)`. The estimate uses the
  size of the files not in the result cache, and the last recorded run when it was slower. `-s` hides it; `jccs ui`
  shows it as a notification.
- `jccs test` reports `SKIP` for a test that cannot run on this machine (a missing tool): it is counted as
  `<n> skipped` in the summary, never fails the run, and appears as `skipped` in `--format json` (schema version 2)
  and JUnit.

### Changed

- `jccs ui` starts about three times faster: the Findings, Rules, Insights, Fixes, Project and System tabs are built
  the first time they are needed, or in the background once the UI is idle.
- `jccs ui` switches tabs faster: the key footer is updated in place instead of rebuilt, and the Rules catalogue is
  drawn once when the tab is shown again.
- Internal: every constant used by several modules is defined in `sources/constants.py`, and every exception class
  in `sources/errors/` (new module `sources/errors/ui.py`); no behaviour change.

### Fixed

- `jccs ui` copies to the clipboard with the tool of the session (`wl-copy`, `xclip`, `xsel`, `clip.exe`,
  `termux-clipboard-set`, tmux), then OSC 52: copying (such as `Copy for a bug report`) works in terminals that ignore
  OSC 52.
- `jccs ui` no longer crashes when a popup is closed twice in a row (a fast double click outside it).
- `jccs ui` Insights > Stats no longer fails to draw the Languages section (its row noun was missing).

## [3.0.0] - 2026-12-11

Addon API: 1.0

### Removed

- **Breaking:** the built-in presets `strict` and `relaxed`. The built-in presets are `epitech` (default), `linux`
  and `gnu`; write your own in `~/.JCCS-global/presets/`.

### Changed

- **Breaking:** rule IDs are qualified: `jccs:<set>/<category>/<name>` for the built-in rules
  (`jccs:epitech/functions/number_of_lines`) and `project:<category>/<name>` for custom rules. The 2.x form
  (`functions/number_of_lines`, `functions`, `functions/*`) is refused everywhere with the qualified suggestion: exit 3
  in a configuration file, exit 2 on the command line. Rule codes (`C-F4`) do not change. See
  `docs/guides/migrating-to-3.md`.
- **Breaking:** `.jccs.ini` schema 3 (`version = 3`). Files of schema 1 and 2 are refused with exit 3 and the
  migration guide; JCCS never rewrites them.
- **Breaking:** `--clean-all` runs alone: it is no longer inherited by the subcommands nor offered by their
  completion, and `jccs --clean-all <command>` stops with exit code 2 before asking anything. `--clean` still runs
  before a command.
- **Breaking:** `jccs init --completion` and `--prompt` are renamed `--install-completion` and `--install-prompt`, so
  that they no longer share a name with the global `jccs --completion <shell>` (which prints the script) and with
  `jccs prompt` (which prints the segment).
- **Breaking:** rule flags take one rule, by code or qualified ID, instead of `<category> <rule>`: `check -R/--only`
  takes selectors (`C-F4`, `jccs:epitech/functions/*`, `C-F*`), `check -S/--override <rule> <arg> <value>`, and
  `rule --show`, `--set`, `--enable`, `--disable`, `--delete`, `--reset`, `--export` take `<rule>`.
- **Breaking:** `rule --duplicate <rule>` copies a rule of any ruleset into the project under the same name, as
  `project:<category>/<name>` with the code `PRJ-<code>` and the original code as alias; custom rules may reuse the
  name of a built-in rule.
- **Breaking:** `schema_version` 2 for the JSON of `explain`, `doctor`, `score`, `stats`, `history`, `info` (and its
  `--plain` records), `watch -f json` the history snapshots and `rule --validate --json` (which gains `notes`): they hold qualified rule IDs, rulesets and addons.
- Built-in rule files moved from `sources/rules/categories/` to `sources/rules/sets/<set>/`.
- Rule file schema 4, written by `rule --create` and used by every built-in rule: `[rule] rulesets` (the rulesets a
  custom rule runs with) and the `[standard]` section. Schemas 2 and 3 still load.
- **Breaking:** preset files use `[preset] schema = 2`; 2.x presets (schema 1) are refused with exit 3 and the
  migration guide. `jccs init --list-presets` and the wizard group the presets by ruleset, and the presets write
  `[rulesets]`.
- `explain` accepts the qualified IDs and codes of every ruleset; `explain --list` groups the codes by language and
  ruleset (`--json` entries gain `language`, `ruleset`, `ruleset_title`, `selected`).
- Zsh completion lists the global flags of a subcommand (`--help`, `--no-color`, `--clean`...) in their own group,
  `-- global options --`, after the flags of the subcommand; the group headers are plural (`-- options --`,
  `-- check options --`). New default style tag `global-options`.
- Shell completion offers the custom rules of the project (bash, zsh and fish), read at completion time only when the
  typed word names one: `project:...` gives their qualified IDs, a code prefix no ruleset uses (`PRJ-`, or the
  project's `custom_prefix`) gives their codes. The rules of the rulesets stay written into the script.
- Shell completion offers ruleset names after `--ruleset`, and the codes and qualified IDs of every ruleset for the
  rule flags, `-R`, `-S` and `explain`.
- `doctor` checks the selectors and rulesets of the project configuration; `--paths` shows `builtin_rules` as
  `sources/rules/sets`.
- `rule --list` and `--search` show the rules of every ruleset, grouped by ruleset and category, with the state
  `not selected`; `rule --list --json` and `--show --json` have `schema_version` 2 (`package`, `ruleset`,
  `language`, `selected`).
- The generated rule pages moved to `docs/reference/rules/<set>/`.
- **Breaking:** JSON report `schema_version` 2: `run.rulesets` (`{language: set}`), and qualified IDs in
  `diagnostics[].rule`, `summary.by_rule` and `fixes[].rule`. SARIF `rules[].id` is qualified, with
  `properties.ruleset`; JUnit test suites gain the property `ruleset.<language>`; the HTML report shows the rulesets
  and filters by ruleset. The text report starts with `Rulesets: c=linux` when a language uses a non-default set.
- The result cache keys include the language and its analysis version (cache schema 2): the first run after the
  update analyses every file again.
- **Breaking:** the history starts again in `~/.JCCS-global/history-3.sqlite` and `projects-3/`; the 2.x files are
  kept and no longer read, and `jccs history` says so once. Runs record their rulesets: deltas, `score` trends and
  `history --graph` compare only runs with the same rulesets.

### Added

- `make docs` also regenerates the rule pages of the official addons of `addons/`.
- `jccs check --fix --unsafe-fixes` also applies the unsafe fixes (checks with `fix = unsafe`, such as
  `python:split_imports` and `cpp:use_nullptr` of the official addons); `--fix` alone never does. They go through the
  journal and rollback, are verified by the parse-error and effect checks, and are counted apart: `, K unsafe` on the
  `Fixed:` line, `summary.fixed_unsafe` and `fixes[].applicability` in the JSON report.
- `jccs addons --show <name>` prints the `project_files` of the languages and whether the manifest names
  `validate_settings` (text `project_files` and `validation` lines; JSON `languages[].project_files` and
  `validate_settings`).
- The sample addon checks `max_statements` of `[addon:sample]` in its `validate_settings` function, still with
  `sample:E0001`.
- Addon manifests: the `docs_url` template accepts the `{set}` placeholder, filled with the ruleset name of the rule.
- Rulesets: each language is checked against one ruleset per run. C has `epitech` (the Epitech C Coding Style,
  default), `linux` (Linux kernel coding style, codes `CLINUX-`, 32 rules) and `gnu` (GNU Coding Standards, codes
  `CGNU-`, 49 rules); a non-Epitech ruleset prefixes its codes with `<LANGUAGE><RULESET>-` (`CLINUX-F1`). Both
  cover every category of the Epitech style, syntax and naming; each rule cites the section of its guide
  (`[standard] ref`), and what a checker cannot decide is a manual review item.
- Languages behind frontends (plan 20): C (`c` sources, `h` headers) and Make (`make` Makefiles, text only) are the two
  vanilla languages. Rule files accept `c:source`, `c:header`, `make:makefile`, a language name, `c:*` and `any` in
  `applies_to` and `where.file_kind`; a rule names kinds of its own language only. A custom rule takes the language its
  `applies_to` names (`applies_to = make` makes it a Make rule).
- The implicit ruleset `jccs:make` holds the Makefile checks of `C-G1` and `C-F3`; it follows `c=epitech`
  (`follows` key of `ruleset.ini`), so `--ruleset linux` or `gnu` checks no Makefile unless `--ruleset make=make`.
  `[rulesets]` gains the key `make`. Codes are unique per language: `C-G1` selects the C and the Make rule.
- New check primitives for those guides: `tab_indentation`, `token_gap`, `brace_usage`, `block_comment`,
  `prototype_form`, `typedef_kind`, `bool_value`, `asm_template`, `split_string`, `export_placement`,
  `specifier_body`, `macro_shape`, `conditional_block`, `token_regex`, `preceding_comment`, `header_comment`,
  `conditional_comments`, `sentence_start`, `column_one`, `result_checked`, `freed_block_use`, `shadowing`,
  `static_written`, `pointer_integer_cast`; new parameters of `spacing` (`space_before_paren`, `operator_break`
  classes), `brace_placement` (`open_line`, `cuddle`) and `indentation` (`brace_levels`, `split_heads`); the safe fix
  `space_before_paren`. Custom rules can use them.
- `--ruleset <[language=]set>` on `check`, `watch`, `rule`, `explain` and `ui`, and the `[rulesets]` section of
  `.jccs.ini` (`c = linux`). `[rules] enable` and `--only` may add single rules of a ruleset that is not selected.
- Built-in presets `linux` and `gnu` for `jccs init` (and its completion), each selecting its ruleset.
- `jccs ui`: `--ruleset`; a Ruleset field per language in the Run panel; the Rules tab tree groups rules by package,
  ruleset and category, shows `not selected` rules and turns one of them on with Space; Duplicate copies a rule
  without asking for a name; Insights > Stats gains the Rulesets section; a 2.x configuration opens the configuration
  editor with a link to the migration guide (E139), and the file is never rewritten.
- `rule --validate` checks everything `jccs check` would refuse about a rule, not only its syntax: the file name and
  folder, the code prefix, clashes of ID, code and selectors with the other rules of the project, `supersedes`,
  `conflicts_with`, `deprecated_by`, `rulesets`, `requires_jccs`, the binding of every check, and the `[rule:<id>]`
  settings of the project. It also prints notes that keep the file valid: the rule does not run in the project (and
  why), an unused argument, no example, no summary, no rationale, a file outside the custom rules directory. `--json`
  gains `notes`; the UI shows them too.
- `[rules] custom_prefix` (default `PRJ-`): the prefix of the codes of custom rules.
- `rule --list-rulesets` (with `--json`): every ruleset, its language, code prefix, number of rules and state.
- `stats --by ruleset`, shown by default when the findings come from more than one ruleset; `info --rules-count`
  gains `by_ruleset`.
- `docs/guides/migrating-to-3.md`: what changed and how to update a 2.x project, with the old and new ID of every rule.
- Rule file schema 4 keys `[rule] language` (the language of the rule; otherwise taken from `applies_to`) and
  `requires` (addons the rule needs, with version constraints). `rule --create <category> <name> --language <lang>`
  writes a rule of that language (`make` writes a Makefile skeleton); `rule --reset` keeps the language of the rule.
- Selectors `language:<name>` (every selected rule of a language) and `<package>:*` (every rule of the selected sets
  of a package).
- `rule --show` prints the package and the origin of the rule (built-in, addon, custom); `rule --list` and `--search`
  show the language of each group; `rule --json` gains `origin`; `info --rules-count` gains `by_package` and
  `by_language`. The UI dialog New custom rule gains a Language field.
- Python package `jccs_api`, shipped in the same distribution: the stable API of addons (API version 1), with the
  addon manifest (`Addon`, `Language`, `ConfigKey`), the analysis, frontend, primitive and fixer interfaces, the error
  classes addons inherit from, a test kit (`jccs_api.testing`) and the rule page generator (`jccs_api.docs`).
- Addons (plan 18): Python distributions `jccs-<name>` registered under the entry point group `jccs.addons` add
  languages, file kinds, primitives, fixers, rulesets and presets. JCCS never installs one: a project enables the
  addons it needs in `.jccs.ini` (`[addons] enable = python>=1.0`), with their settings in `[addon:<name>]`; an
  enabled addon that is not installed, or not in the required version range, stops the run with exit code 4 and the
  install command for the install method of JCCS. Addons an enabled addon `requires` are loaded too. Installing an
  addon never changes the result of a project that does not enable it.
- `.jccs.ini` keys `[jccs] languages` (the languages whose files are checked; empty: every loaded language) and
  `[files]` (`<glob> = <language>`, `<language>:<kind>` or `none`: the language of files whose kind is ambiguous or
  unknown). A run with no language left to check stops with exit code 4.
- Global flag `--no-addons` and environment variable `JCCS_DISABLE_ADDONS=1`: load no addon; the languages of the
  disabled addons are skipped with a warning, their selectors are ignored with a warning, and custom rules that
  need them are left out. `[addons] disable` of the
  global config disables addons on one machine. `JCCS_ADDON_PATH` (`:`-separated source directories with a
  `pyproject.toml`) loads addons in development without installing them.
- `jccs addons`: lists the installed addons with their version, source, API version and state for the project
  (`enabled`, `required`, `available`, `missing`, `invalid`, `disabled`); `--show <name>` prints one manifest,
  `--check [<name>]` loads addons fully and exits 3 on a broken one, `--json` prints the same as JSON (schema 1).
- `jccs ui`: Project > Addons lists the installed addons with their state for the project, shows one and checks
  them; the header shows `addons off` when addons are disabled (`--no-addons`); the Run panel shows the checked
  languages; Findings gains a language filter when the run loaded addons; the Rules tree shows the rules of enabled
  addons; Insights > Stats gains the Languages section; the completion script installed from System > Shell
  includes the installed addons.
- `jccs ui --no-addons`: every job of the session runs without addons.
- Addon rules use the settings of `[addon:<name>]`, the fixers of their addon (`fix.kind = <addon>:<name>`) with
  `--fix`, and `rule --validate` loads the addons of the project of the rule.
- Reports name the addons of a run when a project enables any: text header `Addons: python 1.0.0`, JSON
  `tool.addons`, `run.languages` and `diagnostics[].language`, SARIF `tool.extensions`, JUnit `addon.<name>`
  properties, the GitHub job summary and the HTML header (with a language filter). A run with `--no-addons` says
  `addons: disabled` and is not written to the history. Without addons, every report is unchanged.
- The result cache key includes the enabled addons (name, version and files), the checked languages, `[files]` and
  `[addon:<name>]`: enabling or updating an addon rebuilds the cache once.
- History runs record the addon versions; `history` and `check --since-last` say when the compared runs used other
  addons; `stats` shows the addons of the run and gains `--by language`.
- `jccs doctor`: group `addons` (manifest, API version and import time of each installed addon, addons the project
  enables but are missing, `JCCS_ADDON_PATH` set); `--fix` never installs an addon and prints the install command.
- `jccs info --addons` (one line per installed addon); `info --json` gains `addons` and `info --check-env` gains
  `check_env.addon.<name>` when an addon is installed or enabled.
- `jccs update` keeps the installed addons: pipx re-injects them, uv tool reinstalls with `--with`, a git checkout
  syncs without removing them; it warns before updating when an addon does not accept the new JCCS version.
- `jccs init` lists the presets of installed addons (`<addon>:<preset>`); writing one enables its addon (and the
  addons it requires) and writes the `[addon:<name>]` section. Vanilla presets also accept `jccs:<preset>`.
- Shell completion scripts complete the installed addons' names, languages and presets; `doctor` reports a script
  generated with other addons as stale.
- `jccs addons --test [<name>]`: runs the checks an addon ships (manifest, rule examples, self-test cases) with the
  runner and flags of `jccs test` (`--filter`, `-f`, `-o`, `--seed`, `--timeout`, `--list`); exit 84 on a failure.
- `addons/jccs-sample/`: the sample addon (language `sample`, primitives, a fixer, rulesets, presets, a setting, an
  error and self-test cases) with its own test suite, the template of new addons; `make tests` also runs the suites
  of the addons of `addons/`, and `make tests-addons` runs them alone.
- `jccs_api.testing.run_check` and `run_fix` run addons and choose the checked languages.
- The generic primitives `manual_review`, `token_forbid`, `node_forbid`, `node_metric` (new measure `lines`) and
  `naming` work on every language whose frontend provides the layer they need, through the common kinds of its
  vocabulary; rules of addon languages can use them and declare manual review items.
- A frontend that raises on a file gives the fatal diagnostic `jccs/analysis-error` on that file (naming the addon,
  its version and where to report it); the other files are still checked and the run exits with `1`.
- Addon frontends receive the `[addon:<name>]` settings (`LanguageFrontend.with_settings`); `jccs_api.frontend`
  gains the generic `TokenVerifier` for whitespace-only safe fixes; fixers declare their languages
  (`Fixer.languages`) and a rule whose `fix.kind` does not support its language is refused.
- Addons can declare the project files their language reads (`Language.project_files`, such as `pyproject.toml`):
  JCCS reads them once per run, gives their text to the frontend and puts it in the cache keys; an unreadable file
  stops the run with exit code 3. Addons can validate their `[addon:<name>]` settings when the configuration loads
  (`Addon.validate_settings`): a refused value is a configuration error (exit 3, with the line of the key).
- `jccs/syntax-error` is reported for every language whose frontend finds syntax errors, when a rule of that
  language needs the syntax tree; a configuration error raised by a frontend stops the run with exit code 3.
- `jccs ui`: Project > Addons enables or disables an addon for the project (with every key that belongs to it), edits
  its `[addon:<name>]` settings in a form generated from its manifest, and disables it on the machine; every write
  shows the diff first. Rules > Catalogue sets the ruleset of a language (`L`). Findings filters by language with a
  select in the filter bar. The internal-error banner names the addon of a crashing check and where to report it.
- `jccs ui`: Project > Addons Test shows the test tree of `jccs addons --test --list`, a progress bar with counters,
  and reruns the failed tests (`F`), as System > Self-test does. The System > Update confirmation lists the installed
  addons that the target version would make invalid.
- Shell completion scripts complete the rules, categories and rulesets of the installed addons (scripts without
  addons are unchanged).
- `jccs update` reads the addon API version of the target release (`Addon API:` line of its release notes, else its
  major version) and warns before updating about each installed addon that would stop loading.
- `jccs explain <addon>:<code>` explains an error code defined by an addon (`sample:E0001`), installed or enabled.
- `jccs explain` links the rules of an addon to the `docs_url` of its manifest; a check of an addon that crashes
  names the addon, its version and where to report it.
- Addon author guide (`docs/addons/`: writing an addon from the sample, the manifest, frontends, primitives and
  fixers, testing) and the reference of the `jccs_api` package (`docs/reference/api/`, generated by `make docs`).

### Fixed

- `jccs init` writes the `[files]` section of a preset.
- `jccs ui`: Project > Configuration offers `U upgrade to schema 3` only for a file below schema 3.
- `Unknown key '<key>' in [<section>]` configuration errors give the line of the key.
- Shell completion of `jccs watch -f` offers `text` and `json` (it offered nothing), and `jccs watch --help` shows
  `<text|json>`.

## [2.2.0] - 2026-12-10

### Added

- `jccs ui [PATH]`: a full-screen terminal interface (keyboard and mouse) from which every jccs command can be used,
  `test` and `update` included. Nine tabs: Projects, Overview, Findings (with the File screen and report exports),
  Rules (catalogue, editor, custom rules, explanations), Insights (history, stats, score), Fixes (fix session with
  per-fix choices, journals and rollback), Live (re-check on change, notifications, hook, exports), Project
  (configuration editor, init wizard, presets, maintenance, paths) and System (doctor, update, self-test, info, shell
  completion and prompt, logs). A command console (`:`) runs any jccs command line; a jobs panel (`J`) shows every
  running and finished action. Flags: `--screen`, `--watch`, `--theme`, `--no-mouse`, `-c`. Exit codes 0, 1, 2 and 4;
  an invalid project configuration opens the configuration editor instead of stopping. Runs made in the UI are not
  recorded in the history unless asked. See `docs/guides/ui.md`.
- Optional extra `[ui]` (`textual==8.2.8`): `pipx install "jarbin-c-coding-style[ui]"`, `pipx inject
  jarbin-c-coding-style textual==8.2.8`, or `uv sync --extra ui` in a checkout. Without it, `jccs ui` exits 4 with the
  install command and every other command works.
- Shell completion (bash, zsh, fish) offers the theme names after `jccs ui --theme`.
- Global configuration section `[ui]`: `theme`, `mouse`, `keys` (custom key bindings), `bell`, `symbols` and
  `animations`. The UI keeps its own state (last project, tab, run settings, console history) in
  `~/.JCCS-global/ui/`.

- Zsh completion of `jccs watch` lists the flags it shares with `jccs check` in their own group, `-- check option --`,
  after its own flags (default `group-name` style for `jccs`).

- Global flag `--clean`: remove the cache, logs, fix journals and status of the project's `.JCCS/`, alone or before a
  command (`jccs check --clean`). The configuration and the custom rules stay.
- Global flag `--clean-all`: after a confirmation on a terminal, back up `.JCCS/` (configuration, custom rules) to
  `~/.JCCS-global/backups/`, then remove it; the last 5 backups of each project are kept.
- Global flag `--restore <project>`: copy the latest `--clean-all` backup of a project back into `.JCCS/`.
- Global flag `--clean-backups <project|all>`: after a confirmation, delete the `--clean-all` backups of a project, or
  of every project; the history and the global configuration stay.
- Shell completion (bash, zsh, fish) offers the saved projects after `--restore` and `--clean-backups` (plus `all`).
- `jccs history`: list the recorded `jccs check` runs of a project (counts, score, delta, git commit), draw a chart
  with `--graph` and `--metric counted|score|severity`, filter with `--limit`, `--since` and `--all-scopes`, list every
  project with `--projects`, remove runs with `--forget` (`--all`, `-y`), print JSON with `--json`.
- `jccs check` records a summary of each run in `~/.JCCS-global/history.sqlite` (no source text, no message). Turn it
  off for one run with `--no-history`, for a project or for every project with `history = false` in `[jccs]`; keep
  fewer runs with `[history] limit`. `--ci`, `--stdin` and `--fix --diff` runs are not recorded.
- Global configuration file `~/.JCCS-global/config.ini` (personal keys `[jccs] history` and `[history] limit`), and
  the environment variable `JCCS_GLOBAL_DIR` to move the global folder.
- `jccs prompt`: show the result of the last `jccs check` in the shell prompt (`JCCS(✔)`, `JCCS(✘ 12)`, `JCCS(!)`).
  `--shell bash|zsh|fish|p10k` prints a snippet that reads the result with shell builtins only, `--status` prints the
  segment of the current directory, `--symbols ascii|unicode|nerd` chooses the characters.
- `jccs check` writes the result of each run to `.JCCS/status` (state, counted findings, review items, score, time,
  scope), except with `--ci`, `--stdin` and `--fix --diff`. The file is added to `.JCCS/.gitignore`.
- Coding-style score from 0 to 100 with a grade from A to F, computed from the counted findings per thousand lines of
  code and written to `.JCCS/status`.
- Shell completion shows descriptions. Zsh lists one aligned line per flag (`-v, --version <values>  description`)
  with group headers and default colors that your own `zstyle` settings override. Bash lists each candidate with its
  description when several match. Fish and zsh describe rules (Epitech code and title) and categories.
- Shell completion offers directory names for `--cache <dir>`.
- `jccs explain <code>`: explain an Epitech code (`C-F4`, any case), a rule ID, a check selector (`C-L3:comma`), an
  alias, a custom code or an internal `jccs/*` code. It prints why the rule exists, its summary, its checks with the
  effective arguments of the project, the safe fix and the manual advice, the first bad and good examples, how to turn
  it off (and the entries that already do), and a link to its reference page. `--examples` shows every example,
  `--no-examples` none, `--list` every code with its title, `--json` a JSON object; `-c` and `-r` choose the project.
  Read-only; an invalid configuration or custom rule prints a warning and shows the built-in values.
- `jccs check --explain`: under each shown diagnostic, text output adds `why:` (first sentence of the rule rationale)
  and `see: jccs explain <code>`; JSON adds `diagnostics[].explanation` (`rationale`, `doc`). Exit code, counts and
  order are unchanged. Refused with `--summary-only`, `--super-silent` and `--extreme-silent`.
- Project configuration key `[jccs] explain = true|false` (default `false`): turn `--explain` on for every check of
  the project.
- Rule file schema 3, with the optional `[rule] advice` key: how to fix a finding by hand, shown by `jccs explain`.
  Schema 2 files still load; `advice` in a schema 2 file is refused.
- Every built-in rule has a rationale and a manual fix advice, shown by `jccs explain`, `check --explain` and the
  generated rule reference.
- Shell completion (bash, zsh, fish) offers the built-in codes, with their titles, and the internal codes after
  `jccs explain`; zsh shows them in the `codes` group, in bold magenta by default.
- `jccs check --explain` in SARIF: every rule descriptor, internal `jccs/*` codes included, gets `help.markdown`
  (rationale, `**How to fix:**` advice, the `jccs explain <code>` command and a link to the reference page);
  `helpUri` falls back to the reference page.
- `jccs check --explain` in HTML: each item gets a closed "Why this matters" dropdown with the rationale, how to fix,
  the `jccs explain <code>` command with a Copy button, and a link to the reference page; the "Why" entry of the
  "Source and rule" dropdown is then left out.
- JSON `diagnostics[].explanation.advice`: how to fix the finding by hand. The report schema requires `rationale`,
  `advice` and `doc` in every `explanation`. `junit` and `github` ignore `--explain`.
- `jccs stats`: print the statistics of the last full `jccs check` of the project, without analysing any file.
  Totals say what each number means: files, lines of code, diagnostics per severity, failing findings (the ones that
  make `jccs check` fail), findings to review (never fail) and the score of the recorded check; then the density of
  failing findings per 1000 lines and the diagnostics with a safe fix. The top rules (code and title), files,
  categories, directories and severities follow, as `failing` and `all` columns, with `per kLOC` for files and
  directories; rows without any failing finding are summarised in one line, and `--all-rows` lists them. A `Next`
  block ends the output with the commands to run: `jccs explain` of the top rule, `jccs check` of the top file,
  `jccs check --fix` and `jccs history --graph`. `--by` chooses the sections, `--top <n>` the rows per section,
  `--graph` draws them as horizontal bars, `--json` prints a JSON object (`"source": "last"`, the recorded `run`,
  every row, rule titles); `--fail-on` recomputes what fails from the recorded check and `--min-severity` chooses
  what is listed; `-r` chooses the project. It takes no path, exits with `0` whatever the findings, writes nothing,
  and exits with `4` when the project has no recorded full check.
- `jccs check` writes a snapshot of each recorded full run to `~/.JCCS-global/projects/<id>.json` (private, written
  atomically), read by `jccs stats`: rule, severity, path, line and status of each diagnostic, the lines of code of
  each file and the title of each rule found; no source text, no message. Partial runs and unrecorded runs keep the
  previous snapshot. A failed write prints `jccs: warning: history snapshot not written: <reason>`.
- `jccs history --forget` also deletes the snapshot of the project, and `--forget --all` every snapshot.
- `jccs score`: print the score (0 to 100) and grade (A to F) of the last full `jccs check` of the project, without
  analysing any file, with what each line means: the score, the weighted density of failing findings per 1000 lines
  (fatal 10, major 3, minor 1), the counted findings, the lines of code and the trend since an earlier recorded
  check. `--badge <path>` also writes a flat SVG badge (`coding style | 59 E`, colour of the grade, byte-identical for
  the same score), `--shields` prints the shields.io endpoint JSON instead, `--json` a JSON object (`"source":
  "last"`, the recorded `run`, counts, trend, `passed`), `--fail-under <n>` exits with `84` under a minimum score,
  `--strict` scores as `jccs check --strict` (review items weigh 0.5), and `-r` chooses the project. It takes no path
  and exits with `4` when the project has no recorded full check.
- `jccs doctor`: check the installation (Python, pinned dependencies, built-in rules, install method, `PATH`, a newer
  release, the optional UI), the completion files of bash, zsh and fish (stale scripts, the old zsh script), the
  prompt snippet, the project (`.JCCS/`, configuration, custom rules, cache, fix journals, hooks, ignored local
  state), the global folder (mode, configuration, history, snapshots) and git. Each line gives a status (`ok`,
  `warning`, `error`, `skipped`) and a `fix:` hint; only an `error` exits with `4`. `--fix` lists the safe local
  repairs, asks for a confirmation (`-y` skips it), applies them, checks again and writes
  `~/.JCCS-global/logs/doctor-<time>.log`: it regenerates stale completion scripts of **JCCS**, creates `.JCCS/`,
  adds the missing lines to `.JCCS/.gitignore`, sets the global folder to mode `700`, and moves a corrupt cache,
  history or snapshot aside as `<name>.corrupt-<time>`. It never installs packages, edits shell start-up files,
  writes hooks or deletes files. `--only <group>` runs some groups, `--offline` skips the update check (3 second
  timeout otherwise), `--json` prints a JSON object, and `-r` chooses the project. Without `--fix` it writes nothing.
- `jccs init`: set up a project in one command. It creates `.JCCS/` (configuration, `rules/`, `.gitignore`), adds
  `.JCCS/cache/`, `.JCCS/logs/` and `.JCCS/status` to the root `.gitignore` (`--no-gitignore` to skip), installs a
  git pre-commit hook or a `jccs-check` entry in `.pre-commit-config.yaml` (`--hooks git|pre-commit`), the completion
  script of your shell (`--completion`), and prints the prompt steps (`--prompt`). In a terminal, a wizard asks what
  the flags leave open (`-y` skips it); `--dry-run` prints the steps and writes nothing; `-r` names the directory. A
  configuration never edited is replaced, an edited one is kept, and `--force` replaces an edited configuration, a
  foreign hook or a foreign completion file after a numbered backup (`.bak`, `.bak.1`...). Rc files are read, never
  written.
- Presets for `jccs init --preset <name|path|none>`: a `[preset]` section (`name`, `description`, `schema`,
  `extends`, `min_jccs_version`) followed by any section and key of `.jccs.ini`, validated like `.jccs.ini` itself
  and rendered with their comments. Write your own in `~/.JCCS-global/presets/<name>.ini` (or under
  `JCCS_GLOBAL_DIR`); build one on another with `extends`.
- `jccs init --list-presets`: list the presets, where they come from, and the invalid ones with their error.
- Shell completion (bash, zsh, fish) offers the presets after `jccs init --preset` (`epitech` included), with `none`.
- Built-in preset `epitech`: `fail_on = minor`, `max_errors = 0`, `strict_heuristics = true`, every stable rule, and
  the limits of the Epitech automated tests (TA) in `[limits]`: a project is rejected from 1 `fatal`, 1 `major` or
  4 `minor` findings. The coding style document only states the `fatal` rule; the `major` and `minor` limits are
  the thresholds of the TA.
- Built-in preset `strict`: built on `epitech` (same `max_errors = 0`, `strict_heuristics = true` and Epitech TA
  limits), plus `fail_on = info` and `[rules] enable = *`: every rule runs, preview rules included, and every finding
  fails the run.
- Built-in preset `relaxed`, for a project that adopts the style step by step: `fail_on = major`, `max_errors = 10`,
  `strict_heuristics = false`, the rules of severity `info` disabled, and no `[limits]`.
- `jccs init --list-presets`, the preset question of the wizard and the completion of `--preset` offer `epitech`,
  `relaxed` and `strict`; `epitech` stays the default.
- Project configuration section `[limits]` (`name`, `fatal`, `major`, `minor`, `info`): findings tolerated per
  severity by an external grader. Every run compares the findings of each limited severity, whatever `fail_on`, and
  exits with `84` when one is over its limit, whatever `fail_on` and `max_errors`; `--exit-zero` still gives `0`.
  An empty value means no limit.
- Limits verdict in every report: a `Limits (<name>): ACCEPTED|REJECTED - fatal 0/0, major 5/0, ...` line after the
  result of the text output, `run.limits` in JSON (`name`, `status`, `exceeded`, `severities`; optional in the
  schema, `schema_version` unchanged), `runs[0].properties.limits` in SARIF, an `::error` or `::notice` annotation
  titled `<name> limits` in the `github` format, and a paragraph in HTML. JUnit is unchanged.
- `jccs check --ci` prints one machine-readable line on stderr when the project sets limits:
  `jccs: limits: status=accepted|rejected name="<name>" <severity>=<findings>/<tolerated> ...`.
- In GitHub Actions, `jccs check --ci` adds a `**<name> limits: accepted|rejected**` line to the job summary and the
  step output `limits` (`accepted`, `rejected` or `none`).
- `jccs watch`: check the project, then check it again after every change of a C source, header, `Makefile`, the
  project or global configuration, a custom rule or the root `.gitignore`, until `q` + Enter, Ctrl-C or `SIGTERM`
  (exit code `0`). On a terminal the result is redrawn on the alternate screen and the last one stays on screen at
  stop; each run shows `New: N  Fixed: M` against the previous run and writes `.JCCS/status`. It takes the selection,
  threshold and display flags of `jccs check` (`-r`, `-c`, `-e`, `--include`, `-R`, `--cache`, `--no-cache`,
  `--fail-on`, `--strict`, `--min-severity`, `--max-errors`, `--explain`, `-s`, `--summary-only`, `--changed-only`),
  `-f text|json` (one JSON object per run with `-f json`) and `--report`, rewritten after each run. Runs are never
  recorded in the history, and an error after the start is shown as a run while watching goes on.
- `jccs watch` flags `--interval` (0.1 to 10 s, default 0.5), `--debounce` (0 to 5 s, default 0.2), `--no-clear`,
  and `--on-change <command>`: a shell command run after each run with `JCCS_EXIT`, `JCCS_COUNTED`, `JCCS_NEW` and
  `JCCS_FIXED` set. `--group-by` and `--top` give every run the same text layout; with `-f json` and no text
  `--report`, they exit with `2` (`<flag> only changes the text format.`).
- `jccs check --group-by file|rule|severity`: group the text report by file (the 2.1.0 layout, default), by rule
  (`<code> <rule id> (<count>)` blocks, most results first) or by severity (`fatal` to `info` blocks); review items
  keep their own `To review` part. The project key `[jccs] group_by` sets the default. Text report files
  (`--report text:`) follow the same layout. With another format and no text `--report`, the flag exits with `2`
  (`--group-by only changes the text format.`); the key is never refused.
- `jccs check --top <n>`: keep the `<n>` groups of the text report with the most counted findings, then review items,
  and end with `... <k> more <files|rules|severities> hidden (--top <n>)`. The rule totals, the summary and the exit
  code still count everything. `--top 0` exits with `2`. `--group-by` and `--top` refuse `--summary-only`,
  `--super-silent` and `--extreme-silent`.
- `jccs check --since-last`: show only the findings that are new since the last recorded full run of the project
  (its snapshot), with a `New: N  Fixed: M` line before the result. JSON gets `summary.since_last`
  (`reference_run`, `new`, `fixed`; optional in the schema, `schema_version` unchanged), HTML a `New: N  Fixed: M`
  paragraph, and every format lists the new findings only. Without a previous run, a note says every finding is new;
  a reference run with another rule selection gives a second note. The exit code does not change. Refused with
  `--stdin`, `--diff` and `--rollback`.
- `jccs check --fix -i` (`--interactive`): show each safe fix as a diff and ask
  `Apply? [y]es [n]o [a]ll in file [A]ll [q]uit [?]help`, file by file. Only the accepted fixes are written and
  saved in the fix journal. Ctrl-C keeps the files finished before and exits with `130`. It needs a terminal
  (`--interactive needs a terminal.`, exit `2`) and refuses `--diff`, `--ci`, `--stdin`, `--stdin-filelist`,
  `--rollback`, `--super-silent` and `--extreme-silent`.
- Shell completion (bash, zsh, fish) offers the command names of the shell after `jccs watch --on-change`.
- Desktop notifications: `jccs watch --notify` sends one through `notify-send`, else `gdbus`, and
  `--notify-on change|new|always` chooses when. At most one every 2 seconds; turned off after 3 failures in a row.
- Configuration section `[watch]` (`interval`, `debounce`, `clear`, `notify`, `notify_on`) in `.JCCS/.jccs.ini`
  (schema 2) and in `~/.JCCS-global/config.ini`; the flag wins, then the project, then the global file. Generated
  configuration files hold an empty `[watch]` section.

### Changed

- `jccs update` keeps the `[ui]` extra when Textual is installed (pipx, uv, pip and checkout installs).
- Code that `jccs ui` shares with the command line moved out of the command handlers into reusable modules, without
  any change of behaviour: rule settings and custom rules (`sources/configs/`), rule validation and payloads
  (`sources/rules/`), explanations, history, stats and score payloads (`sources/insights/`), init and info
  (`sources/setup/`), watch steps, and the fix session used for per-fix choices (`sources/fixers/session.py`).

- Configuration schema 2: `.JCCS/.jccs.ini` files written by `jccs check` and `jccs init` say `version = 2` and hold
  empty `[limits]` and `[watch]` sections. Files that say `version = 1` keep working; a `[limits]` or `[watch]`
  section needs `version = 2` (`[limits] needs the configuration schema 2`, exit code `3`). A **JCCS** older than 2.2.0 refuses a schema 2 file.
- `jccs init` uses the built-in `epitech` preset when `--preset` is not given (the wizard default too); `--preset
  none` gives the built-in defaults. `jccs check` still creates `.JCCS/` with the built-in defaults.
- `jccs doctor`: the fix hint of a missing `.JCCS/` reads `jccs init (or jccs check, which creates it with the
  defaults)`.

- `jccs test` prints each test as soon as it has run, with its position (`[122/499] PASS  <id>  (1.2 ms)`), instead
  of printing nothing until the end; a text report file numbers its lines the same way. With `--format json` or
  `junit` on stdout, the progress goes to stderr when it is a terminal.
- SARIF `help.text` and the "Why" entry of the HTML report are now filled for every built-in rule, from its new
  rationale.
- `jccs rule --create` writes a schema 3 skeleton, with commented `rationale` and `advice` keys.
- Built-in rule files use schema 3.

### Fixed

- An invalid value of a flag with fixed choices now says `not one of the accepted values` instead of naming an
  internal Python type (`'loud' is not a valid SeverityLevel`); the hint still lists the accepted values.
- Zsh completion of file names (`jccs check <Tab>`) printed `(eval):1: no matches found: *:globbed-files`. Generate
  the script again with `jccs --completion zsh`.
- The zsh completion script no longer resets the shell options when it is loaded with `source`.
- Zsh menu selection no longer lists the long or short alias of a flag (`--root  --yes`) on an extra uncoloured line.

## [2.1.0] - 2026-12-04

### Changed

- `jccs check` now hides diagnostics below `minor` by default: `info` review items no longer fill the output. Run with
  `--min-severity info` to see them again.
- Errors about an invalid value in `.JCCS/.jccs.ini` now give the line: `<path>:<line>: Invalid value ...`.

### Added

- `jccs check --min-severity <info|minor|major|fatal>` (default `minor`): hides lower diagnostics from the output and
  from every report (`--output`, `--report`, GitHub files). Diagnostics that count toward failure and internal `jccs/`
  diagnostics are never hidden, and the exit code does not change. The text summary ends with `Hidden: N below
  <level>`; JSON reports gain `run.min_severity` and `summary.hidden`.
- Result cache for `jccs check`, on by default, in `.JCCS/cache/cache.sqlite`: unchanged files are served from the cache
  without being parsed again, including the cross-file checks, with results identical to a run without cache. Config
  keys `[jccs] cache` and `cache_dir`; flags `--cache <dir>` and `--no-cache` (no longer refused); off under `--ci`
  unless `--cache` is given. JSON reports gain `summary.files.cache_hits` and `run.cache`; `--paths` and
  `jccs info --config-path` print the cache directory; `-V` traces the cache use.

## [2.0.0] - 2026-12-03

Complete rewrite. **JCCS** 2 shares no code with 1.x: the command line, the rule format, the configuration and the
reports are new. Read "Breaking changes" before upgrading from 1.x.

### Breaking changes

- The command is `jccs` with subcommands: `check`, `rule`, `info`, `update`, `test`. `jccs` alone prints an error and
  the list of commands (exit code `2`). The old `JCCS` script is gone.
- `-R, --rule <rule...>` becomes `-R, --only <category> <rule>`, and accepts `*` for every rule of a category.
- `-S, --set <category> <rule> <arg> <value>` becomes `-S, --override` with the same values.
- `-a, --show-arguments` is removed: use `jccs rule --show <category> <rule>`.
- `--update` is removed: use `jccs update`.
- Rules are `.ini` files instead of Python classes. Rules written for 1.x do not load.
- Exit codes: `0` passed, `84` findings at or above the threshold, `1` internal error, `2` bad command line, `3`
  invalid configuration, `4` environment problem, `10` update available (`jccs update --check`), `130` interrupted.
  The 1.x code `-1` no longer exists, and a bad command line no longer returns `84`.
- The `MY1` and `MY2` rules of 1.x (banned functions and includes) are not part of 2.0.0.
- Only **Linux** is supported. macOS is not tested yet and native Windows is not supported.

### Analysis

- The whole project is loaded at once: rules see every file together (headers, prototypes, file organisation,
  functions used in one file only).
- Lossless lexer, preprocessor directive reader and C parser, with a project context shared by every rule.
- Files are discovered with `git ls-files` inside a git work tree, so the project `.gitignore` decides what is checked;
  `--exclude` and `--include` add globs.
- Positional paths restrict the report to some files while the whole project stays loaded.

### Rules

- Built-in rules for every category of the **Epitech C Coding Style**: files organisation (`C-O`), global scope
  (`C-G`), functions (`C-F`), layout inside a function scope (`C-L`), variables and types (`C-V`), control structures
  (`C-C`), header files (`C-H`), advanced (`C-A`), and language extensions.
- Each rule has checks, arguments, a severity (`info`, `minor`, `major`, `fatal`), a detection kind (`automatic`,
  `heuristic`, `manual`) and examples that the test suite runs.
- Heuristic and manual checks produce review items: they ask a person to confirm and never fail a run by default.
- Custom rules: `jccs rule --create`, `--set`, `--enable`, `--disable`, `--delete`, `--duplicate`, `--export`,
  `--import`, `--reset`, `--validate`, `--list`, `--show`, `--search`, `--category`, `--json`.

### Checking

- `jccs check` with a summary by rule and a result line that states the count, the threshold and the tolerance.
- `--fail-on <level>` and `--max-errors <n>` set what fails a run; `--exit-zero` always exits `0`.
- `--strict` lowers the threshold to `info` and counts heuristic review items; the result line says how many were
  counted.
- `--changed-only <ref>` or `--changed-only :staged` reports only on changed files.
- `--stdin-filelist` (with `--null`) reads the paths to check; `--stdin` with `--stdin-filename` checks an unsaved
  editor buffer.
- Output levels: `-s, --silent`, `--super-silent`, `--extreme-silent`, `-V, --verbose`, `--super-verbose`,
  `--summary-only`.
- Run logs in `.JCCS/logs/` (`-j, --json-log`, `--no-log`, `--show-log`).

### Fixing

- `--fix` applies safe fixes only (whitespace and layout), verifies each change by analysing the result again, and
  writes files atomically.
- `--fix --diff` prints the changes as a unified diff without writing anything.
- Every fix run writes a journal in `.JCCS/fix-journal/`; `--rollback <id>` or `--rollback latest` restores the files,
  and keeps any file edited since the fix.
- `--no-backup` skips the journal.

### Reports

- Formats: `text`, `json` (with a published JSON schema), `junit`, `sarif` (2.1.0), `github` (workflow annotations)
  and `html`.
- `--format` and `--output` for the main report; `--report [FORMAT:]PATH`, repeatable, for extra files, with the format
  inferred from the extension.
- The HTML report is one self-contained page: summary cards, sortable rule table, findings and review items in
  collapsible groups by file or rule, filters by text, severity and kind, source excerpts with the rule description,
  light and dark themes, and the embedded JSON report.
- `--ci` gives deterministic output for pipelines and, under **GitHub Actions**, writes annotations, a job summary and
  step outputs. `--max-annotations` limits the annotations.

### Configuration

- Project configuration in `.JCCS/.jccs.ini`, created on the first run with every key commented.
- Thresholds, include and exclude globs, enabled and disabled rules, rule arguments and severities, per-check settings,
  and overrides for some paths (`[override:<glob>]`).
- `-c, --config` uses another configuration file.
- Invalid configuration stops the run with exit code `3` and the file, line and key at fault.

### Integrations

- Composite **GitHub Action** (`action.yml`) with SARIF upload to code scanning.
- **pre-commit** hooks: `jccs-check` on commit, `jccs-fix` on the manual stage.
- Guides for **GitLab CI**, other CI services, git hooks and editors.

### Commands

- `jccs info`: version, author, contact, licence, build information, rule count, configuration path, JSON report
  schema, and an environment check (`--check-env`).
- `jccs update`: check, install, pin or roll back a version from git tags or **PyPI**, with release channels and release
  notes (`--notes`).
- `jccs test`: runs the self-test shipped with **JCCS** (`--filter`, `--list`, `--seed`, `--timeout`, JUnit output).
- Global flags: `-h, --help`, `-v, --version`, `--no-color`, `--paths`, and `--completion bash|zsh|fish` for shell
  completion scripts.
- `NO_COLOR` and `FORCE_COLOR` are respected.

### Installation

- Package `jarbin-c-coding-style` on **PyPI**, installable with `pipx install jarbin-c-coding-style`.
- From a checkout: `make install` creates the virtual environment with **uv** and installs the `jccs` launcher in
  `~/.local/bin`.

### Documentation

- User documentation in `docs/`: tutorials, how-to guides, integrations, concepts, troubleshooting and FAQ.
- Reference pages for every command, flag and rule, generated from the code (`make docs`).
- Developer documentation in `devs/docs/`.

### Known limits

- `--baseline`, `-p, --parallel`, `--timeout`, `--cache` and `--no-cache` of `jccs check` are not available yet:
  they stop with exit code `2`.
- Some rules of the **Epitech C Coding Style** need a human decision; they are review items, never automatic findings.

## [1.1] - 2026-06-05

### Added

- Unit tests with **JarTest**.
- CI workflow running the tests.
- Badges and status in the README.

## [1.0] - 2026-04-16

### Added

- `-R, --rule` to run selected rules, and rule, category and rule manager classes.
- More rules and tests.

### Fixed

- zsh completion; bash completion updated.

## [0.9] - 2026-02-25

### Added

- First public version: the `JCCS` script with global scope rules (`C-G1` to `C-G10`), banned functions and includes
  (`MY1`, `MY2`).
- `-r, --root`, `-e, --exclude`, `-S, --set`, `-a, --show-arguments`, `--update`.
- Output modes `-s, --silent`, `--super-silent`, `--extreme-silent`; verbosity `-V, --verbose`, `--super-verbose`.
- Logging with `-j, --json-log`, `--no-log`, `--show-log`.
- bash and zsh completion.
