# Ideas

Backlog of ideas for JCCS and its addons, collected on 2026-12-14 after the 3.4.0 release. This file is neither a
plan nor documentation: an idea becomes a plan in `devs/plans/` once it is chosen.

Time estimates are in working days at the pace of the recent releases: an agent-assisted implementation, including
JarTests, documentation, CHANGELOG and a review. They do not include the time spent waiting for decisions.
Size: S < 2 days, M 2 to 5 days, L > 5 days.

## Summary

| #  | Idea                                             | Theme      | Size | Estimate   |
|----|--------------------------------------------------|------------|------|------------|
| 1  | `--baseline <path>`                              | Leftover   | M    | 3 days     |
| 2  | `--timeout <seconds>`                            | Leftover   | S    | 1 day      |
| 3  | Real-world corpus gate                           | Leftover   | M    | 3 days     |
| 4  | Unsafe fixer removing unused JCCS directives     | Leftover   | S    | 1.5 days   |
| 5  | ESLint native suppressions, ESLint parity suite  | Leftover   | M    | 4 days     |
| 6  | C parser reads type names                        | Leftover   | M    | 3 days     |
| 7  | Cross-file call index for Python (N803)          | Leftover   | M    | 3 days     |
| 8  | Diff mode: `--changed`, `--since <ref>`          | Team / CI  | M    | 3 days     |
| 9  | `codeclimate` format (GitLab Code Quality)       | Team / CI  | S    | 1 day      |
| 10 | Review comments with fix suggestions             | Team / CI  | M    | 4 days     |
| 11 | Shared CI cache                                  | Team / CI  | S    | 1.5 days   |
| 12 | `checkstyle` XML format                          | Team / CI  | S    | 1 day      |
| 13 | Language server: `jccs lsp`                      | Editors    | L    | 10 days    |
| 14 | Daemon and incremental check                     | Editors    | L    | 7 days     |
| 15 | Interactive fix review in `jccs ui`              | Editors    | M    | 4 days     |
| 16 | `.editorconfig` support                          | Editors    | S    | 1.5 days   |
| 17 | `jccs-shell` addon                               | Languages  | L    | 10 days    |
| 18 | `jccs-php` addon (PSR-12, Laravel)               | Languages  | L    | 15 days    |
| 19 | `jccs-go` or `jccs-rust` addon                   | Languages  | L    | 12 days    |
| 20 | Epitech rulesets for other languages             | Languages  | M    | 5 days     |
| 21 | MISRA-C / CERT-C subset                          | Languages  | L    | 15 days    |
| 22 | `jccs format`                                    | Fixes      | L    | 8 days     |
| 23 | Import clang-format / Prettier / ESLint configs  | Fixes      | M    | 4 days     |
| 24 | Fixer fuzzing and mutation tests                 | Fixes      | M    | 4 days     |
| 25 | Moulinette mode                                  | Teaching   | M    | 3 days     |
| 26 | French messages: `--lang fr`                     | Teaching   | M    | 5 days     |
| 27 | `jccs learn`                                     | Teaching   | M    | 5 days     |
| 28 | HTML report with history                         | Teaching   | M    | 3 days     |
| 29 | Third-party addon index                          | Addons     | M    | 3 days     |
| 30 | `jccs addons new <name>`                         | Addons     | S    | 1.5 days   |
| 31 | Declarative AST pattern rules                    | Addons     | L    | 8 days     |
| 32 | Benchmark harness (PERF-01)                      | Quality    | S    | 2 days     |
| 33 | `RELEASING.md` and release skill update          | Quality    | S    | 0.5 day    |

Total: about 165 working days. Suggested order: 9, 1, 8, 33, 32, 3, 24, 14, 13, 18; the rest on demand.

## 1. Leftovers of existing plans

### 1. `--baseline <path>` (M, 3 days)

- What: `jccs check --baseline-write <path>` records the current findings; `jccs check --baseline <path>` hides
  every finding already in the file and fails only on new ones. A report line says how many were hidden and how
  many baseline entries no longer match (fixed findings), with an option to prune them.
- Why: the main adoption blocker. A first run on an existing project gives hundreds of findings and the team gives up;
  with a baseline, the CI is green on day one and only new code is held to the style.
- How: a finding fingerprint that survives line shifts: rule code, path, a hash of the normalised line text and of
  its neighbours (the approach of SARIF `partialFingerprints`), plus an occurrence index for identical lines. A JSON
  file with a schema version (record it in `devs/docs/schemas.md`). Engine side: a filter after the run, before the
  exit code, so `--max-errors` counts only new findings.
- Open points: path normalisation when the project moves; fingerprint stability across JCCS versions when a rule
  message changes (hash the rule code, never the message); interaction with `--fix` (fixed findings are pruned).
- Status: refused in `flags-status.xit` ("needs baselines (plan 06)").

### 2. `--timeout <seconds>` (S, 1 day)

- What: abort the scan after a time budget, with its own exit code and a partial report that says which files were
  not analysed.
- Why: a pathological file (huge generated code, deep macros) must not hang a CI job until the runner's own timeout,
  which gives no report at all.
- How: a deadline checked between files in serial mode, and in the pool loop in `--parallel` mode (cancel the pending
  futures). Per-file timeouts are out of scope: the parser is not interruptible.
- Open points: the new exit code needs a row in `docs/reference/exit-codes.md`.

### 3. Real-world corpus gate (M, 3 days)

- What: `scripts/corpus.py` clones a pinned list of open-source projects (pinned commit), runs each addon on them and
  compares the result digest, the parse errors and the timings with the previous run.
- Why: the rule examples test what we thought of; real code finds parser gaps (CPP-23, TS-28 are still open). It
  also catches crashes and performance regressions before a release.
- How: a TOML list of repositories per language (a few C projects, CPython stdlib subset, a TS library, a C++
  library), shallow clones cached under `$TMPDIR`, a JSON baseline committed in `tests/corpus/`. A Makefile target
  `make corpus`, run by hand before `/release` (network needed, so not in `make tests`).
- Open points: licences (we only store digests and counts, never the code); runtime budget (aim for < 5 minutes).

### 4. Unsafe fixer removing unused JCCS directives (S, 1.5 days)

- What: an unsafe fix that deletes a `jccs: ignore[...]` directive (or one of its codes) that suppressed nothing in
  this run, like `ruff --fix` with RUF100.
- Why: unused directives pile up after refactors and hide future findings.
- How: the suppression layer already knows which directives matched; report the unused ones as findings of a new
  core rule, and add a fixer that removes the code, the whole directive, or the whole comment line when it becomes
  empty. Unsafe because the directive may be meant for another JCCS configuration.
- Open points: only when the run checked every rule the directive names (with `--select`, a directive may look
  unused).

### 5. ESLint native suppressions and ESLint parity suite (M, 4 days)

- What: jccs-typescript 1.1.0 reads `// eslint-disable-next-line rule`, `/* eslint-disable */` blocks and
  `// eslint-disable-line`, mapped to JCCS codes through a table; plus the parity suite of plan 27 section 13.1.
- Why: TS projects already carry ESLint directives; without them, migrating to JCCS reports what the team already
  decided to accept.
- How: reuse the native-form mechanism of jccs-python (`# noqa`) from plan 25; the mapping table lives with the
  rule definitions (one `eslint:` field). The parity suite runs ESLint on the rule examples and compares.
- Open points: ESLint rules with no JCCS equivalent are ignored with an info diagnostic, never an error.

### 6. C parser reads type names (M, 3 days)

- What: the C frontend parses a type name where the grammar allows one (`sizeof(type)`, casts, `_Alignof`,
  compound literals) instead of treating it as an expression.
- Why: unblocks V-27 (`sizeof_field`) and the `sizeof(type)` form of V-19 (plan 28 TODO lines), and makes several
  existing rules more precise on casts.
- How: a typedef-aware decision at `(`, using the typedef names already collected per unit and the project index;
  a new node kind for type names, exposed through `jccs_api` (addon API revision bump).
- Open points: ambiguous `(a)*b` without a known typedef stays an expression, as compilers do.

### 7. Cross-file call index for Python (M, 3 days)

- What: a project-layer index of calls to public functions across modules, so PYPEP8-N803 (rename a keyword
  argument) can also rewrite callers in other files.
- Why: closes the P-45 TODO of plan 28; the same index serves future rules (unused public functions, signature
  checks).
- How: extend the jccs-python project facts (already built for imports) with call sites resolved through the import
  graph; only static, unambiguous calls (no `**kwargs`, no `getattr`).
- Open points: memory cost on large projects; reuse the facts cache.

## 2. Team and CI

### 8. Diff mode: `--changed`, `--since <ref>` (M, 3 days)

- What: report only the findings on lines changed since a git ref (`--since origin/main`) or in the working tree
  (`--changed`), and analyse only the touched files when no project-scoped rule needs the rest.
- Why: fast pre-commit hooks and fair PR checks on legacy code; complements the baseline (1) without a file to keep.
- How: `git diff --unified=0` parsed into line ranges per file; a filter on findings; project-scoped rules still see
  the whole project but report only on changed files. Without git, a clear refusal with an exit code.
- Open points: renamed files; findings whose line is unchanged but caused by a change elsewhere (a function grown
  too long): report them if their span overlaps a changed line.

### 9. `codeclimate` format, GitLab Code Quality (S, 1 day)

- What: `--format codeclimate` writes the JSON array GitLab expects (`description`, `check_name`, `fingerprint`,
  `severity`, `location.path`, `location.lines.begin`).
- Why: findings appear in GitLab merge request widgets and diffs; Snapp' runs GitLab. The existing formats (terminal,
  json, junit, sarif, github, html) do not cover it.
- How: a new package in `sources/outputs/`, the severity mapping (fatal → blocker, major → major, minor → minor,
  info → info), the fingerprint shared with the baseline (1). A snippet in `docs/integrations/ci-gitlab.md`.

### 10. Review comments with fix suggestions (M, 4 days)

- What: post safe and unsafe fixes as GitHub ```` ```suggestion ```` review comments, or GitLab MR suggestions, so a
  reviewer applies a fix in one click.
- Why: turns findings into actions without running JCCS locally; unsafe fixes become reviewable instead of hidden.
- How: the fix engine already produces one diff per fix; group hunks per finding, emit a JSON for the GitHub Action
  and a GitLab CI script that calls the API with the job token. Only fixes whose diff stays within the PR's changed
  lines (platform limit).
- Open points: token permissions documented in `docs/integrations/ci-trust.md`; rate limits on large PRs (cap the
  number of comments, summary comment for the rest).

### 11. Shared CI cache (S, 1.5 days)

- What: a documented, stable cache key and directory so `actions/cache` and GitLab `cache:` reuse `.JCCS/cache`
  between jobs.
- Why: repeated jobs re-parse everything; the local cache already gives large speedups (plan 26).
- How: `jccs info --cache-key` prints a key derived from the JCCS version, the addon versions and the config hash;
  check that the cache is path-independent (runners clone to different directories). Snippets in the CI pages.

### 12. `checkstyle` XML format (S, 1 day)

- What: `--format checkstyle`, the XML read by Jenkins (Warnings NG), SonarQube imports and many IDE plugins.
- Why: cheap reach into tools we do not integrate with directly.
- How: a new output package; one `<file>` per path, one `<error>` per finding with `line`, `column`, `severity`,
  `message`, `source` = rule code.

## 3. Editors

### 13. Language server: `jccs lsp` (L, 10 days)

- What: an LSP server over stdio: diagnostics on open and change, code actions for safe and unsafe fixes, hover
  with `jccs explain`, "fix all in file", workspace configuration from `.jccs.ini`.
- Why: the largest daily-use gain. It replaces four ad-hoc editor integrations (vim, emacs, VS Code, CLion) that
  parse CLI output, and works in any LSP editor.
- How: a hand-written JSON-RPC loop (no new dependency, like the parser decision), documents kept in memory,
  analysis of unsaved buffers through the existing unit API, debounce on changes, the daemon (14) as backend.
  A small VS Code extension that only starts the server.
- Open points: project-scoped rules on unsaved buffers; cancellation of stale requests; tests through a scripted
  JSON-RPC client in JarTest.

### 14. Daemon and incremental check (L, 7 days)

- What: a long-running process that keeps parsed units, rule sets and the project index in memory and re-checks
  only the changed files and their dependants.
- Why: `watch`, `ui`, the LSP and repeated CLI calls all pay the start-up and full re-parse cost today.
- How: a dependency graph from the existing project facts (includes, imports); invalidation per file hash; a Unix
  socket for the CLI (`jccs check --daemon`); the same result digest as a cold run (tested).
- Open points: memory budget; daemon lifecycle (idle shutdown); Linux-only is fine (platform decision).

### 15. Interactive fix review in `jccs ui` (M, 4 days)

- What: a fix review screen: list of proposed fixes with their diff, accept or reject one by one, unsafe fixes
  marked, apply with the fix journal, rollback from the UI.
- Why: `--fix -i` works in a plain terminal; the UI already shows findings and can do better (side-by-side diff,
  filtering by rule).
- How: a new overlay reusing the session and journal APIs of `sources/fixers/`; visual snapshots per state (targeted
  UI tests only).

### 16. `.editorconfig` support (S, 1.5 days)

- What: read `indent_style`, `indent_size`, `insert_final_newline`, `trim_trailing_whitespace`, `end_of_line`,
  `max_line_length` from `.editorconfig` when `.jccs.ini` does not set the matching key.
- Why: one source of truth for editors and JCCS; fixes then match what the editor does on save.
- How: a small INI-like reader with editorconfig glob sections; precedence documented (`.jccs.ini` wins); conflicts
  with a ruleset that imposes a value (Epitech tab 4) are reported once.

## 4. Languages and rulesets

### 17. `jccs-shell` addon (L, 10 days)

- What: Bash and POSIX sh: Google Shell Style Guide plus the most useful ShellCheck-like checks (unquoted
  variables, `[ ]` vs `[[ ]]`, `set -euo pipefail`, function naming, line length).
- Why: shell scripts sit in almost every C and Epitech repository, with no checker in the JCCS family.
- How: follow `.claude/language-addons-playbook.md`; a shell lexer and parser (words, expansions, here-docs are the
  hard part); safe fixes for quoting and layout.
- Open points: overlap with ShellCheck; claim `*.sh` and shebang-detected files without an extension.

### 18. `jccs-php` addon: PSR-12, Laravel (L, 15 days)

- What: PHP with a PSR-12 ruleset and a Laravel ruleset (naming of controllers, models, migrations, facades usage).
- Why: matches the agency's main backend stack; one tool for C coursework and PHP client code.
- How: the playbook; PHP lexer and parser (mixed HTML and PHP, heredoc and nowdoc, attributes); project layer for
  namespaces and PSR-4 autoloading (file name = class name).
- Open points: overlap with PHP-CS-Fixer and Pint (already used in Laravel projects): the value is in the rules
  they do not have and in the shared reports.

### 19. `jccs-go` or `jccs-rust` addon (L, 12 days)

- What: one of the two, with the official style guide minus what the standard formatter already enforces.
- Why: completeness of the addon family; lower priority because `gofmt` and `rustfmt` are standard.
- Open points: choose by demand; most value would be naming and doc-comment rules.

### 20. Epitech rulesets for other languages (M, 5 days)

- What: Epitech coding-style rulesets for the languages that have an official Epitech guide (check which exist:
  Haskell, C++).
- Why: the C ruleset is the reason students use JCCS; the same audience writes other languages in later years.
- Open points: needs the official PDFs; rulesets stay per addon, never mixed (addon decision).

### 21. MISRA-C / CERT-C subset (L, 15 days)

- What: a ruleset with the decidable subset of MISRA-C:2012 or CERT-C (implicit conversions, `goto`, recursion,
  switch fall-through, unchecked returns).
- Why: opens JCCS to embedded and safety-related projects.
- How: many rules need semantics (types, value ranges): depends on (6) and on a type layer for C expressions.
- Open points: licensing of rule texts (MISRA texts are not free: refer to rule numbers only).

## 5. Fixes and formatting

### 22. `jccs format` (L, 8 days)

- What: a full, idempotent formatter per ruleset (like clang-format or black) that rewrites the whole layout, not
  only the lines with findings.
- Why: users expect format-on-save; the safe fixes and their verifiers already cover most of the layout.
- How: run every safe layout fixer until a fixed point, then a final verifier pass; `--check` mode for CI; the same
  journal and rollback. Decide whether it is a subcommand or `check --fix --all-layout`.
- Open points: idempotence guaranteed by tests on the corpus (3) and fuzzing (24).

### 23. Import clang-format, Prettier, ESLint configs (M, 4 days)

- What: `jccs init --from clang-format` (or prettier, eslint) translates an existing config into `.jccs.ini` keys,
  with a report of what could not be mapped.
- Why: migration path for projects that already have formatter settings.
- How: one mapping table per tool; YAML for clang-format, JSON for the others; never a silent approximation.

### 24. Fixer fuzzing and mutation tests (M, 4 days)

- What: a script that mutates rule examples and corpus files (whitespace, brace styles, comments in odd places),
  applies every fix and checks: verifier accepts, second run gives no fix (idempotence), no new finding, code proof
  unchanged.
- Why: hardens the fix engine after plan 28 (multi-file fixes, renames) where bugs cost user code.
- How: a seeded mutator in `scripts/`, run by hand and before releases; failures saved as new JarTest cases.

## 6. Teaching and Epitech

### 25. Moulinette mode (M, 3 days)

- What: an output format and score that mimic the Epitech correction tool: same line format, same penalties per
  severity, same totals.
- Why: students compare their result directly with the official grading.
- Open points: needs the exact public format; must not claim to be the official tool.

### 26. French messages: `--lang fr` (M, 5 days)

- What: rule messages, `explain` pages and report labels in French, chosen by flag, config key or `LANG`.
- Why: the Epitech audience is French-speaking.
- How: message catalogues per language next to the rule files; English stays the source and the fallback; tests
  check that every message has a translation or falls back. Code and docs stay in English.
- Open points: addon messages (each addon ships its own catalogue); translation upkeep cost for every new rule.

### 27. `jccs learn` (M, 5 days)

- What: short exercises built from the rule examples: show a bad snippet, the user edits it in `$EDITOR`, JCCS checks
  it and scores the session.
- Why: turns the 500+ rule examples into a learning tool, at almost no content cost.
- How: pick examples by ruleset and severity, a temp file per exercise, the existing check API; progress stored in
  the user data directory.

### 28. HTML report with history (M, 3 days)

- What: the HTML report gains charts over time (findings per rule, per severity, score) from `jccs history`.
- Why: shows progress to a team or a teacher; the data is already recorded.
- How: inline SVG charts, no external script; one self-contained file as today.

## 7. Addon ecosystem

### 29. Third-party addon index (M, 3 days)

- What: `jccs addons search <word>` reads a JSON index (a file in a public repository, no server) listing community
  addons, their PyPI names and the addon API versions they support.
- Why: discoverability of addons beyond the official four.
- How: index schema with version; install still goes through pip; a clear warning that third-party code is not
  reviewed.

### 30. `jccs addons new <name>` (S, 1.5 days)

- What: scaffold a new addon from `jccs-sample`: package layout, pyproject, JarTest groups, docs pages, CHANGELOG,
  CI workflow.
- Why: lowers the cost of writing an addon to minutes.
- How: copy and rename with a template map; the generated addon passes its own tests out of the box (tested).

### 31. Declarative AST pattern rules (L, 8 days)

- What: extend the rule file schema with structural patterns (match a node kind with child constraints and
  captures) so many rules need no Python primitive.
- Why: users write project rules without creating an addon.
- How: a small pattern language over the language-neutral node API, compiled once per rule; rule schema bump
  (record in `devs/docs/schemas.md`).
- Open points: performance of naive matching (index by node kind first).

## 8. Internal quality

### 32. Benchmark harness, PERF-01 (S, 2 days)

- What: `make bench` runs fixed workloads (small project, 1000 files serial and parallel, each addon) and compares
  with committed baselines and a tolerance.
- Why: plan 26 TODO; speed regressions are found by chance today.
- How: reuse the plan 26 measurement scripts; median of several runs; JSON results.

### 33. `RELEASING.md` and release skill update (S, 0.5 day)

- What: document the J8 hook bypass (`--no-verify` when the pre-commit hook blocks the release commit) and use
  absolute paths instead of `$TMPDIR` for rows that leave the sandbox (`gh` release notes).
- Why: both hit during the 3.4.0 release.
