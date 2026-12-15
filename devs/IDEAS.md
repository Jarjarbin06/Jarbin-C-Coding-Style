# Ideas

Backlog of ideas for JCCS and its addons, collected on 2026-12-14 after the 3.4.0 release. This file is neither a
plan nor documentation: an idea becomes a plan in `devs/plans/` once it is chosen.

Time estimates are in working days at the pace of the recent releases: an agent-assisted implementation, including
JarTests, documentation, CHANGELOG and a review. They do not include the time spent waiting for decisions.
Size: S < 2 days, M 2 to 5 days, L > 5 days.

## Summary

| #    | Idea                                             | Theme      | Size | Estimate   |
|------|--------------------------------------------------|------------|------|------------|
| 1.1  | `--baseline <path>`                              | Leftover   | M    | 3 days     |
| 1.2  | `--timeout <seconds>`                            | Leftover   | S    | 1 day      |
| 1.3  | Real-world corpus gate                           | Leftover   | M    | 3 days     |
| 1.5  | ESLint parity suite (forms done in plan 25)      | Leftover   | M    | 2 days     |
| 1.6  | C parser reads type names                        | Leftover   | M    | 3 days     |
| 1.7  | Cross-file call index for Python (N803)          | Leftover   | M    | 3 days     |
| 1.8  | Cache the parsed directives                      | Leftover   | S    | 1 day      |
| 2.1  | Diff mode: `--changed`, `--since <ref>`          | Team / CI  | M    | 3 days     |
| 2.2  | `codeclimate` format (GitLab Code Quality)       | Team / CI  | S    | 1 day      |
| 2.3  | Review comments with fix suggestions             | Team / CI  | M    | 4 days     |
| 2.4  | Shared CI cache                                  | Team / CI  | S    | 1.5 days   |
| 2.5  | `checkstyle` XML format                          | Team / CI  | S    | 1 day      |
| 3.1  | Language server: `jccs lsp`                      | Editors    | L    | 10 days    |
| 3.2  | Daemon and incremental check                     | Editors    | L    | 7 days     |
| 3.3  | Interactive fix review in `jccs ui`              | Editors    | M    | 4 days     |
| 3.4  | `.editorconfig` support                          | Editors    | S    | 1.5 days   |
| 4.1  | `jccs-shell` addon                               | Languages  | L    | 10 days    |
| 4.2  | `jccs-php` addon (PSR-12, Laravel)               | Languages  | L    | 15 days    |
| 4.3  | `jccs-rust` addon                                | Languages  | L    | 12 days    |
| 4.4  | `epitech` rulesets for the existing addons       | Languages  | M    | 5 days     |
| 4.5  | MISRA-C / CERT-C subset                          | Languages  | L    | 15 days    |
| 4.6  | `jccs-haskell` addon                             | Languages  | L    | 14 days    |
| 4.7  | `jccs-asm` addon (x86_64 NASM)                   | Languages  | L    | 6 days     |
| 4.8  | `jccs-web` addon (HTML, CSS)                     | Languages  | L    | 8 days     |
| 4.9  | JavaScript files in `jccs-typescript`            | Languages  | M    | 3 days     |
| 5.1  | `jccs format`                                    | Fixes      | L    | 8 days     |
| 5.2  | Import clang-format / Prettier / ESLint configs  | Fixes      | M    | 4 days     |
| 5.3  | Fixer fuzzing and mutation tests                 | Fixes      | M    | 4 days     |
| 6.1  | Moulinette mode                                  | Teaching   | M    | 3 days     |
| 6.2  | French messages: `--lang fr`                     | Teaching   | M    | 5 days     |
| 6.3  | `jccs learn`                                     | Teaching   | M    | 5 days     |
| 6.4  | HTML report with history                         | Teaching   | M    | 3 days     |
| 7.1  | Third-party addon index                          | Addons     | M    | 3 days     |
| 7.2  | `jccs addons new <name>`                         | Addons     | S    | 1.5 days   |
| 7.3  | Declarative AST pattern rules                    | Addons     | L    | 8 days     |
| 8.1  | Benchmark harness (PERF-01)                      | Quality    | S    | 2 days     |
| 8.3  | Install diagnostics (shadowed `jccs`, ui hint)   | Quality    | S    | 1 day      |

Total: about 185 working days (open ideas only; done ideas are listed at the end).

- Quick wins (short and useful, about 6 days together): 2.2, 1.2, 3.4, 2.4, 8.3.
- Suggested order: 2.2, 1.1, 2.1, 8.3, 8.1, 1.3, 5.3, 3.2, 3.1, 4.2; the rest on demand.
- 3.5.1: 1.8 (directive cache) and 8.3 (install diagnostics), decided on 2026-12-15.
- For Epitech students, the language order is 4.6 (Haskell), 4.7 (ASM), 4.9 (JavaScript), 4.3 (Rust), 4.1 (shell),
  4.8 (web), with 4.4 (`epitech` rulesets) when the official guides are at hand.

Languages already covered for Epitech students: C (PGE), C++ (PGE), Python (PGE and Bachelor), TypeScript
(Bachelor). The Epitech languages below were found on 2026-12-15 in the public course catalogues; the course codes
come from them and may change per intake year.

## 1. Leftovers of existing plans

### 1.1 `--baseline <path>` (M, 3 days)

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
- Reuse: the line hash must ignore directive comments, as the history fingerprint already does since plan 25
  (`strip_directive_comments` in `sources/diagnostics/fingerprint.py`), so adding a `jccs:` directive does not turn
  a baselined finding into a new one. Suppressed findings are never written to the baseline.
- Status: refused in `flags-status.xit` ("needs baselines (plan 06)").

### 1.2 `--timeout <seconds>` (S, 1 day)

- What: abort the scan after a time budget, with its own exit code and a partial report that says which files were
  not analysed.
- Why: a pathological file (huge generated code, deep macros) must not hang a CI job until the runner's own timeout,
  which gives no report at all.
- How: a deadline checked between files in serial mode, and in the pool loop in `--parallel` mode (cancel the pending
  futures). Per-file timeouts are out of scope: the parser is not interruptible.
- Open points: the new exit code needs a row in `docs/reference/exit-codes.md`.

### 1.3 Real-world corpus gate (M, 3 days)

- What: `scripts/corpus.py` clones a pinned list of open-source projects (pinned commit), runs each addon on them and
  compares the result digest, the parse errors and the timings with the previous run.
- Why: the rule examples test what we thought of; real code finds parser gaps (CPP-23, TS-28 are still open). It
  also catches crashes and performance regressions before a release.
- How: a TOML list of repositories per language (a few C projects, CPython stdlib subset, a TS library, a C++
  library), shallow clones cached under `$TMPDIR`, a JSON baseline committed in `tests/corpus/`. A Makefile target
  `make corpus`, run by hand before `/release` (network needed, so not in `make tests`).
- Open points: licences (we only store digests and counts, never the code); runtime budget (aim for < 5 minutes).

### 1.5 ESLint parity suite (M, 2 days)

- What: the parity suite of plan 27 section 13.1: run ESLint (with the `@typescript-eslint` rules the `names` table
  maps) on the rule examples of jccs-typescript and compare its findings with the JCCS ones, rule by rule.
- Why: the ESLint suppression forms of jccs-typescript 1.1.0 only make sense if a mapped ESLint rule and its JCCS
  rule report the same lines; a divergence means a `// eslint-disable-next-line` suppresses the wrong thing or nothing.
- Status: the forms themselves (`eslint-disable-line`, `eslint-disable-next-line`, blocks, header `eslint-disable`
  covering the file, `tslint:disable-next-line`) were implemented on 2026-12-15 in plan 25 (§6.3, plan 27 §11.3),
  for jccs-typescript 1.1.0 with JCCS 3.5.0. What is left is the parity suite only.
- How: a script under `addons/jccs-typescript/scripts/` that needs `node` and ESLint (so not in `make tests`), a
  committed JSON of known divergences, and a fix to the `names` table for each real one.
- Open points: ESLint rules with no JCCS equivalent stay out of the table (a foreign name is skipped silently).

### 1.6 C parser reads type names (M, 3 days)

- What: the C frontend parses a type name where the grammar allows one (`sizeof(type)`, casts, `_Alignof`,
  compound literals) instead of treating it as an expression.
- Why: unblocks V-27 (`sizeof_field`) and the `sizeof(type)` form of V-19 (plan 28 TODO lines), and makes several
  existing rules more precise on casts.
- How: a typedef-aware decision at `(`, using the typedef names already collected per unit and the project index;
  a new node kind for type names, exposed through `jccs_api` (addon API revision bump).
- Open points: ambiguous `(a)*b` without a known typedef stays an expression, as compilers do.

### 1.7 Cross-file call index for Python (M, 3 days)

- What: a project-layer index of calls to public functions across modules, so PYPEP8-N803 (rename a keyword
  argument) can also rewrite callers in other files.
- Why: closes the P-45 TODO of plan 28; the same index serves future rules (unused public functions, signature
  checks).
- How: extend the jccs-python project facts (already built for imports) with call sites resolved through the import
  graph; only static, unambiguous calls (no `**kwargs`, no `getattr`).
- Open points: memory cost on large projects; reuse the facts cache.

### 1.8 Cache the parsed directives (S, 1 day)

- What: keep the directives of each file in the per-file cache entry, next to the cached findings.
- Why: plan 25 parses directives again on every run, even on a fully cached run; the pre-scan (`has_candidate`)
  keeps the cost low, but a warm run of a large project still reads every file with a `jccs` or native marker.
- How: store the parsed directives (verb, selectors, span, reason, native tool) in the cache entry; key them by the
  file hash already used; `apply_suppressions` takes them from the cache. Cache schema bump (record it in
  `devs/docs/schemas.md`). Plan 25 TODO.
- Open points: the policy and the `native` key change what is honoured, not what is parsed, so they stay out of the
  key; the language's native forms (addon version) must be in it.

## 2. Team and CI

### 2.1 Diff mode: `--changed`, `--since <ref>` (M, 3 days)

- What: report only the findings on lines changed since a git ref (`--since origin/main`) or in the working tree
  (`--changed`), and analyse only the touched files when no project-scoped rule needs the rest.
- Why: fast pre-commit hooks and fair PR checks on legacy code; complements the baseline (1.1) without a file to keep.
- How: `git diff --unified=0` parsed into line ranges per file; a filter on findings; project-scoped rules still see
  the whole project but report only on changed files. Without git, a clear refusal with an exit code.
- Open points: renamed files; findings whose line is unchanged but caused by a change elsewhere (a function grown
  too long): report them if their span overlaps a changed line.

### 2.2 `codeclimate` format, GitLab Code Quality (S, 1 day)

- What: `--format codeclimate` writes the JSON array GitLab expects (`description`, `check_name`, `fingerprint`,
  `severity`, `location.path`, `location.lines.begin`).
- Why: findings appear in GitLab merge request widgets and diffs; Snapp' runs GitLab. The existing formats (terminal,
  json, junit, sarif, github, html) do not cover it.
- How: a new package in `sources/outputs/`, the severity mapping (fatal → blocker, major → major, minor → minor,
  info → info), the fingerprint shared with the baseline (1.1). A snippet in `docs/integrations/ci-gitlab.md`.

### 2.3 Review comments with fix suggestions (M, 4 days)

- What: post safe and unsafe fixes as GitHub ```` ```suggestion ```` review comments, or GitLab MR suggestions, so a
  reviewer applies a fix in one click.
- Why: turns findings into actions without running JCCS locally; unsafe fixes become reviewable instead of hidden.
- How: the fix engine already produces one diff per fix; group hunks per finding, emit a JSON for the GitHub Action
  and a GitLab CI script that calls the API with the job token. Only fixes whose diff stays within the PR's changed
  lines (platform limit).
- Open points: token permissions documented in `docs/integrations/ci-trust.md`; rate limits on large PRs (cap the
  number of comments, summary comment for the rest).

### 2.4 Shared CI cache (S, 1.5 days)

- What: a documented, stable cache key and directory so `actions/cache` and GitLab `cache:` reuse `.JCCS/cache`
  between jobs.
- Why: repeated jobs re-parse everything; the local cache already gives large speedups (plan 26).
- How: `jccs info --cache-key` prints a key derived from the JCCS version, the addon versions and the config hash;
  check that the cache is path-independent (runners clone to different directories). Snippets in the CI pages.

### 2.5 `checkstyle` XML format (S, 1 day)

- What: `--format checkstyle`, the XML read by Jenkins (Warnings NG), SonarQube imports and many IDE plugins.
- Why: cheap reach into tools we do not integrate with directly.
- How: a new output package; one `<file>` per path, one `<error>` per finding with `line`, `column`, `severity`,
  `message`, `source` = rule code.

## 3. Editors

### 3.1 Language server: `jccs lsp` (L, 10 days)

- What: an LSP server over stdio: diagnostics on open and change, code actions for safe and unsafe fixes, hover
  with `jccs explain`, "fix all in file", workspace configuration from `.jccs.ini`.
- Why: the largest daily-use gain. It replaces four ad-hoc editor integrations (vim, emacs, VS Code, CLion) that
  parse CLI output, and works in any LSP editor.
- How: a hand-written JSON-RPC loop (no new dependency, like the parser decision), documents kept in memory,
  analysis of unsaved buffers through the existing unit API, debounce on changes, the daemon (3.2) as backend.
  A small VS Code extension that only starts the server.
- Open points: project-scoped rules on unsaved buffers; cancellation of stale requests; tests through a scripted
  JSON-RPC client in JarTest.

### 3.2 Daemon and incremental check (L, 7 days)

- What: a long-running process that keeps parsed units, rule sets and the project index in memory and re-checks
  only the changed files and their dependants.
- Why: `watch`, `ui`, the LSP and repeated CLI calls all pay the start-up and full re-parse cost today.
- How: a dependency graph from the existing project facts (includes, imports); invalidation per file hash; a Unix
  socket for the CLI (`jccs check --daemon`); the same result digest as a cold run (tested).
- Open points: memory budget; daemon lifecycle (idle shutdown); Linux-only is fine (platform decision).

### 3.3 Interactive fix review in `jccs ui` (M, 4 days)

- What: a fix review screen: list of proposed fixes with their diff, accept or reject one by one, unsafe fixes
  marked, apply with the fix journal, rollback from the UI.
- Why: `--fix -i` works in a plain terminal; the UI already shows findings and can do better (side-by-side diff,
  filtering by rule).
- How: a new overlay reusing the session and journal APIs of `sources/fixers/`; visual snapshots per state (targeted
  UI tests only).

### 3.4 `.editorconfig` support (S, 1.5 days)

- What: read `indent_style`, `indent_size`, `insert_final_newline`, `trim_trailing_whitespace`, `end_of_line`,
  `max_line_length` from `.editorconfig` when `.jccs.ini` does not set the matching key.
- Why: one source of truth for editors and JCCS; fixes then match what the editor does on save.
- How: a small INI-like reader with editorconfig glob sections; precedence documented (`.jccs.ini` wins); conflicts
  with a ruleset that imposes a value (Epitech tab 4) are reported once.

## 4. Languages and rulesets

### 4.1 `jccs-shell` addon (L, 10 days)

- What: Bash and POSIX sh: Google Shell Style Guide plus the most useful ShellCheck-like checks (unquoted
  variables, `[ ]` vs `[[ ]]`, `set -euo pipefail`, function naming, line length).
- Why: shell scripts sit in almost every C and Epitech repository (test scripts, build helpers, CI steps), with no
  checker in the JCCS family. Epitech has no shell module of its own, so the default ruleset is Google; an `epitech`
  ruleset would only add the Epitech header and the shared layout rules.
- How: follow `.claude/language-addons-playbook.md`; a shell lexer and parser (words, expansions, here-docs are the
  hard part); safe fixes for quoting and layout.
- Open points: overlap with ShellCheck; claim `*.sh` and shebang-detected files without an extension.

### 4.2 `jccs-php` addon: PSR-12, Laravel (L, 15 days)

- What: PHP with a PSR-12 ruleset and a Laravel ruleset (naming of controllers, models, migrations, facades usage).
- Why: matches the agency's main backend stack; one tool for C coursework and PHP client code.
- How: the playbook; PHP lexer and parser (mixed HTML and PHP, heredoc and nowdoc, attributes); project layer for
  namespaces and PSR-4 autoloading (file name = class name).
- Open points: overlap with PHP-CS-Fixer and Pint (already used in Laravel projects): the value is in the rules
  they do not have and in the shared reports.

### 4.3 `jccs-rust` addon (L, 12 days)

- What: Rust with two rulesets: `core` (the Rust API guidelines naming rules, doc comments on public items, the
  layout `rustfmt` enforces) and `epitech` (Epitech header, function and file size limits, no `unwrap()` / `expect()`
  outside tests, no `unsafe` without a `// SAFETY:` comment, no `panic!` in library code).
- Why: Epitech teaches Rust in the Paradigms bootcamp (with C++ and Haskell) and students reuse it in later
  projects. `rustfmt` and Clippy exist, but not with the school's rules, and not in the same report as the C and C++
  parts of a project.
- How: the playbook; the lexer is the hard part (raw strings `r#"..."#`, nested block comments, lifetimes vs char
  literals, macros `name!(...)` kept as token trees); project layer from `Cargo.toml` (crate root, modules from
  `mod` declarations and file paths). Safe fixes for layout only; renames reuse the C++ rename approach (unsafe).
- Open points: macro bodies are not parsed (rules skip them, as for C macros); interaction with `rustfmt.toml`
  (read `max_width`, `tab_spaces`, `hard_tabs` like the `.editorconfig` idea 3.4). Go stays out: `gofmt` is enough
  and Epitech does not teach it.

### 4.4 `epitech` rulesets for the existing addons (M, 5 days)

- What: an `epitech` ruleset in the addons that have none today: jccs-cpp (rulesets `core`, `google`), jccs-python
  (`pep8`, `pep257`, `google`), jccs-typescript (`core`, `google`). Each one maps the official Epitech guide of the
  language to existing primitives first, and adds primitives only for the rules left.
- Why: the C ruleset is the reason students use JCCS; the same students write C++ and Python in the PGE and Python
  and TypeScript in the Bachelor, and are graded on the school's rules, not Google's or PEP 8.
- How: one ruleset folder per addon, rule codes with the addon's Epitech prefix, rule examples and rule pages as
  for the other rulesets; the Epitech header rules reuse the C header placeholders of 3.4.0. The Haskell ruleset
  belongs to 4.6.
- Open points: needs the official PDFs (intranet) for each language and year; rulesets stay per addon, never mixed
  (addon decision); estimate is for one addon, about 2 more days per extra addon.

### 4.5 MISRA-C / CERT-C subset (L, 15 days)

- What: a ruleset with the decidable subset of MISRA-C:2012 or CERT-C (implicit conversions, `goto`, recursion,
  switch fall-through, unchecked returns).
- Why: opens JCCS to embedded and safety-related projects.
- How: many rules need semantics (types, value ranges): depends on (1.6) and on a type layer for C expressions.
- Open points: licensing of rule texts (MISRA texts are not free: refer to rule numbers only).

### 4.6 `jccs-haskell` addon (L, 14 days)

- What: Haskell with three rulesets: `epitech` (the rules Epitech graders apply in the functional programming
  modules), `google` (Google Haskell Style Guide) and `core` (HLint-like suggestions with a safe or unsafe fix).
- Why: the most used Epitech language with no JCCS addon: the whole functional programming track (B-FUN-400 Wolfram
  and imageCompressor, B-FUN-500 EvalExpr, B-FUN-501 HAL) and the Tek 3 GLaDOS project. Students get no style
  feedback before the grading; HLint does not know the school's rules.
- Rules (first draft): Epitech header; type signature on every top-level binding; no partial functions (`head`,
  `tail`, `fromJust`, `!!`, `read`); no `if` nested in `if` when guards fit; no mutable state (`IORef`, `MVar`)
  outside `main`; no imports without an explicit list or `qualified` (except Prelude); function length and line
  length; camelCase names, PascalCase types and constructors; no tabs; no trailing `where` with unused bindings.
- Fixes: safe: indentation, spaces around operators, trailing spaces, redundant parentheses, redundant `$`,
  `if c then True else False` to `c`; unsafe: `concat (map f xs)` to `concatMap f xs`, `\x -> f x` to `f` (eta
  reduction changes sharing and error messages). `f (g x)` to `f $ g x` is not offered (precedence with other
  operators).
- How: the playbook; the lexer and the layout algorithm (implicit `{ ; }` from indentation, `where`, `let`, `do`,
  `of`) are the hard part; operator sections and user-defined fixity need a fixity table per module (default
  `infixl 9`); project layer from the `.cabal` file or `package.yaml` (Stack), modules from file paths.
- Open points: get the official Epitech Haskell coding style (not public: intranet); GHC extensions (`LambdaCase`,
  `RecordWildCards`) parsed only when enabled by a pragma or the cabal file; Template Haskell and CPP skipped.

### 4.7 `jccs-asm` addon, x86_64 NASM (L, 6 days)

- What: x86_64 assembly in NASM syntax (the Epitech minilibc project, B-ASM-400), with an `epitech` ruleset and a
  `core` ruleset.
- Why: cheap (one instruction per line, small grammar) for a project every PGE student does, with no style checker
  at all today. Students mostly copy layouts from tutorials and lose points on readability.
- Rules: Epitech header in `;` comments; column alignment (label, mnemonic, operands, comment), consistent width per
  file; labels and symbols in snake_case, local labels with a `.` prefix; a comment block before each `global`
  function (name, arguments in registers, return value); every `global` symbol defined in the file; `section`
  declared before code and data; one instruction per line; lowercase mnemonics and registers; callee-saved registers
  (`rbx`, `rbp`, `r12` to `r15`) written only between a `push` and a matching `pop` (heuristic, info severity); no
  `ret` left unreachable after `jmp`.
- Fixes: safe: column alignment, mnemonic and register case, trailing spaces, final newline; unsafe: rename labels
  to snake_case (file-local labels only).
- How: the playbook; a line-based parser (label, instruction, operands, comment) with NASM directives and macros
  (`%macro`, `%define`) kept as opaque lines; file kinds `.asm` and `.s` with a content check, since GAS (AT&T
  syntax) also uses `.s` and is out of scope at first.
- Open points: GAS / AT&T syntax as a second frontend later; the register-pairing check needs basic control flow
  (labels and jumps) to avoid false positives.

### 4.8 `jccs-web` addon, HTML and CSS (L, 8 days)

- What: HTML and CSS (and SCSS later) with a `core` ruleset (Google HTML/CSS Style Guide) and an `epitech` ruleset
  for the web projects of the Bachelor and the PGE web modules. JavaScript goes to `jccs-typescript` (4.9).
- Why: web projects (JobBoard and the Bachelor web modules) mix HTML, CSS and JS; students only have Prettier,
  which formats but never explains. Accessibility basics are also graded.
- Rules: HTML: lowercase tags and attributes, double quotes, `lang` on `<html>`, `alt` on `<img>`, `<label>` for
  form inputs, no inline `style` attributes, no deprecated tags (`<center>`, `<font>`), unique `id`s per file,
  indentation of nested blocks. CSS: one declaration per line, a space after `:`, lowercase hex colours, shorthand
  when every side is set, no `!important` (info), no ID selectors (Google), no empty rules, units omitted after `0`.
- Fixes: safe: indentation, quotes, case of tags and colours, spacing, `0px` to `0`, final semicolon; unsafe:
  shorthand merges (they change the cascade when a later rule sets one side).
- How: two frontends in one addon (rulesets per language, never mixed); a tolerant HTML tokenizer (unclosed `<p>`,
  void elements, `<script>` and `<style>` bodies handed to the TS and CSS frontends with line offsets); a CSS
  tokenizer and rule-block parser. Template languages (Blade, JSX already in TS, Vue, Twig) out of scope.
- Open points: embedded `<style>` / `<script>` findings mapped back to the HTML file; `.vue` single-file components
  later; `<script>` bodies need 4.9 first.

### 4.9 JavaScript files in `jccs-typescript` (M, 3 days)

- What: `jccs-typescript` also claims `*.js`, `*.mjs`, `*.cjs` and `*.jsx` as their own file kinds, parsed by the
  same frontend without type syntax, with the rules that make sense without types (layout, naming, `var`, equality,
  braces, JSDoc). Today it claims only `*.ts`, `*.mts`, `*.cts`, `*.d.ts` (and variants) and `*.tsx`; `.js` names
  appear only in module resolution (`constants.py`, `facts.py`).
- Why: the Bachelor web projects and many Epitech side projects are plain JavaScript; checked today by nothing in
  JCCS. The parser already handles a superset of JavaScript.
- How: new kinds and globs in `constants.py` and `addon.py`; the parser refuses type annotations in a JS kind (a
  syntax error, as `tsc --checkJs` would say); each rule declares which kinds it checks (type rules skip JS);
  `allowJs` / `checkJs` of `tsconfig.json` decide whether JS files of a TS project are checked; rule examples in JS.
- Open points: CommonJS `require` / `module.exports` in the module index; a JS-only project without `tsconfig.json`
  (`jsconfig.json` read the same way); ESLint `env` globals (`browser`, `node`) for the undefined-name rules.

## 5. Fixes and formatting

### 5.1 `jccs format` (L, 8 days)

- What: a full, idempotent formatter per ruleset (like clang-format or black) that rewrites the whole layout, not
  only the lines with findings.
- Why: users expect format-on-save; the safe fixes and their verifiers already cover most of the layout.
- How: run every safe layout fixer until a fixed point, then a final verifier pass; `--check` mode for CI; the same
  journal and rollback. Decide whether it is a subcommand or `check --fix --all-layout`.
- Open points: idempotence guaranteed by tests on the corpus (1.3) and fuzzing (5.3).

### 5.2 Import clang-format, Prettier, ESLint configs (M, 4 days)

- What: `jccs init --from clang-format` (or prettier, eslint) translates an existing config into `.jccs.ini` keys,
  with a report of what could not be mapped.
- Why: migration path for projects that already have formatter settings.
- How: one mapping table per tool; YAML for clang-format, JSON for the others; never a silent approximation.

### 5.3 Fixer fuzzing and mutation tests (M, 4 days)

- What: a script that mutates rule examples and corpus files (whitespace, brace styles, comments in odd places),
  applies every fix and checks: verifier accepts, second run gives no fix (idempotence), no new finding, code proof
  unchanged.
- Why: hardens the fix engine after plan 28 (multi-file fixes, renames) where bugs cost user code.
- How: a seeded mutator in `scripts/`, run by hand and before releases; failures saved as new JarTest cases.

## 6. Teaching and Epitech

### 6.1 Moulinette mode (M, 3 days)

- What: an output format and score that mimic the Epitech correction tool: same line format, same penalties per
  severity, same totals.
- Why: students compare their result directly with the official grading.
- Open points: needs the exact public format; must not claim to be the official tool.

### 6.2 French messages: `--lang fr` (M, 5 days)

- What: rule messages, `explain` pages and report labels in French, chosen by flag, config key or `LANG`.
- Why: the Epitech audience is French-speaking.
- How: message catalogues per language next to the rule files; English stays the source and the fallback; tests
  check that every message has a translation or falls back. Code and docs stay in English.
- Open points: addon messages (each addon ships its own catalogue); translation upkeep cost for every new rule.

### 6.3 `jccs learn` (M, 5 days)

- What: short exercises built from the rule examples: show a bad snippet, the user edits it in `$EDITOR`, JCCS checks
  it and scores the session.
- Why: turns the 500+ rule examples into a learning tool, at almost no content cost.
- How: pick examples by ruleset and severity, a temp file per exercise, the existing check API; progress stored in
  the user data directory.

### 6.4 HTML report with history (M, 3 days)

- What: the HTML report gains charts over time (findings per rule, per severity, score) from `jccs history`.
- Why: shows progress to a team or a teacher; the data is already recorded.
- How: inline SVG charts, no external script; one self-contained file as today.

## 7. Addon ecosystem

### 7.1 Third-party addon index (M, 3 days)

- What: `jccs addons search <word>` reads a JSON index (a file in a public repository, no server) listing community
  addons, their PyPI names and the addon API versions they support.
- Why: discoverability of addons beyond the three official ones (python, cpp, typescript).
- How: index schema with version; install still goes through pip; a clear warning that third-party code is not
  reviewed.

### 7.2 `jccs addons new <name>` (S, 1.5 days)

- What: scaffold a new addon from `jccs-sample`: package layout, pyproject, JarTest groups, docs pages, CHANGELOG,
  CI workflow.
- Why: lowers the cost of writing an addon to minutes.
- How: copy and rename with a template map; the generated addon passes its own tests out of the box (tested).

### 7.3 Declarative AST pattern rules (L, 8 days)

- What: extend the rule file schema with structural patterns (match a node kind with child constraints and
  captures) so many rules need no Python primitive.
- Why: users write project rules without creating an addon.
- How: a small pattern language over the language-neutral node API, compiled once per rule; rule schema bump
  (record in `devs/docs/schemas.md`).
- Open points: performance of naive matching (index by node kind first).

## 8. Internal quality

### 8.1 Benchmark harness, PERF-01 (S, 2 days)

- What: `make bench` runs fixed workloads (small project, 1000 files serial and parallel, each addon) and compares
  with committed baselines and a tolerance.
- Why: plan 26 TODO; speed regressions are found by chance today.
- How: reuse the plan 26 measurement scripts; median of several runs; JSON results.

### 8.3 Install diagnostics (S, 1 day)

- What: three changes seen on a user machine (2026-12-14, `jccs ui` said textual was missing although it was
  injected): the `jccs ui` error names the interpreter that looked for textual (`sys.executable`); the install hint
  says when the installer is unknown instead of always printing `pipx inject` (`install_command()` in
  `sources/subcommands/ui/handler.py`); `jccs doctor` reports several `jccs` on the `PATH`, a launcher whose
  interpreter is not the running one, and a pipx venv whose `jccs` link is missing.
- Why: a second install (`pip install --user`) shadowed the pipx one; the hint sent the user to the wrong venv twice.
- How: `shutil.which` over each `PATH` entry, shebang read of each hit, compared with `sys.executable`; JarTests in
  APPLICATION (`run_main` with a fake `PATH`); docs in `docs/troubleshooting.md` (real message) and the doctor page.

## Done

| #    | Idea                                    | Done       | Where                                                       |
|------|-----------------------------------------|------------|-------------------------------------------------------------|
| 1.4  | Unsafe fixer removing unused directives | 2026-12-15 | Plan 25 (SUP-23, section 9.4), JCCS 3.5.0                   |
| 1.9  | `addons --test` cases for native forms  | 2026-12-15 | `NativeExample`, `sources/addons/selftest.py`, JCCS 3.5.0   |
| 1.10 | Native forms: separators, wrapped lists | 2026-12-15 | `sources/diagnostics/directives.py`, JCCS 3.5.0             |
| 8.2  | `RELEASING.md` and release skill update | 2026-12-15 | `devs/RELEASING.md`, `.claude/skills/release/SKILL.md`      |

- 1.4: `remove_unused_suppression` (`sources/fixers/suppression.py`), applied by `--fix --unsafe-fixes`: it removes
  the unused selectors, the directive when none is left, and the comment when it holds nothing else. It is never
  offered for a block comment with other text nor for the comments of other tools. Implemented with plan 25, not
  released yet (JCCS 3.5.0).
- 1.9: `NativeSuppression.examples` holds `NativeExample(comment, codes)`; `jccs addons --test` runs each one as
  `addons/<name>/native/<language>/<tool>/<n>`: the form must read the comment first and its names must resolve to
  the codes. The three official addons ship 25 examples. The warning of plan 25 section 5.2 stays out.
- 1.10: `separator` is a regular expression (`# noqa: E501 W291` reads both codes in jccs-python); a name list
  wrapped over several lines of one block comment is read whole (ESLint, NOLINT). A list wrapped over several line
  comments stays out of scope.

- 8.2: every problem of the 3.4.0 release is now a check: stale staged entries (P1, J8); tests that hard-code the
  version, the API revision or a rule count (new row J2b); the rule for a blocking pre-commit hook (`--no-verify`
  only for a check J7 already passed); `/tmp` instead of `$TMPDIR` for files shared between steps and for the
  skill's state file; the single-launcher check after J18; A7 pinned to the JCCS of the same run with `--refresh`;
  A9 with `pipx inject --force` and the exact version; new troubleshooting rows.
