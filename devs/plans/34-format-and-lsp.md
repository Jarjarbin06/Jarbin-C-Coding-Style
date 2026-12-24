# 34: Formatter and language server

Code:    sources/subcommands/format/, sources/fixers/layout_set.py, sources/subcommands/lsp/, jccs_api/service.py,
         editors/jccs-lsp/, editors/vscode/, editors/zed/, editors/jetbrains/, scripts/fuzz_fixers.py,
         .pre-commit-hooks.yaml, action.yml
Plans:   07-automatic-fixing.md, 10-integrations.md, 18-addon-system.md, 19-public-api.md, 25-inline-suppression.md,
         28-fix-coverage.md, 30-fix-speed.md, 31-fix-quality.md, 32-team-adoption.md, 36-speed-and-review.md
Checked: 2026-12-24
Status:  accepted
Version: 3.10.0
Prefix:  EDIT-

JCCS 3.10.0 adds `jccs format`, which repeats the layout fixes of the active ruleset until none applies. JCCS 3.11.0
adds a language server, `jccs-lsp`, an optional package of this repository that uses only `jccs_api`, plus editor
clients for VS Code, Zed and JetBrains IDEs.

## 1. Purpose and scope

In scope, in this order:

1. `jccs format`, a formatter built on the safe layout fixes (3.10.0; sections 2 to 4, EDIT-01 to EDIT-05);
2. the service surface of `jccs_api` that the language server needs (3.11.0; section 5, EDIT-06);
3. `jccs-lsp`, the language server, an optional package in `editors/jccs-lsp/` (3.11.0; section 6, EDIT-07 to
   EDIT-12);
4. `jccs lsp` in the core, which starts the server or says how to install it (3.11.0; section 7, EDIT-13);
5. the editor clients, in `editors/<name>/`: VS Code, Zed, JetBrains, plus configuration pages for the editors that
   need no package (3.11.0; section 8, EDIT-14 to EDIT-17).

Out of scope:

- a canonical pretty-printer (clang-format, black): `jccs format` changes only what a rule reports (EDIT-01, LIMIT in
  section 13);
- the shared daemon of IDEAS 3.2: the server keeps its project in its own process (EDIT-08);
- range formatting, `textDocument/rangeFormatting` (section 14, answer 4);
- importing clang-format, Prettier or ESLint configurations (IDEAS 5.2);
- other operating systems: the server runs where JCCS runs, on Linux (`jccs-release-platform`). An editor client
  MAY run elsewhere, against a server reached by the editor's remote mode (for example VS Code Remote SSH or WSL).

This plan follows plan 36 (3.9.0). It supersedes INT-12 of plan 10 (deferred LSP) and the separate-repository
sentence of INT-04: the editor clients live in this repository (EDIT-14).

## 2. `jccs format` (EDIT-01, EDIT-02)

### 2.1 Model

JCCS fixes are diagnostic-driven: a fixer acts only where a rule reports a finding, and the language verifier proves
every fix (plan 07, plan 28). `jccs format` reuses that machinery and adds no printer:

1. Check the project as `check` does (ruleset, `[jccs]` rules, addons), with the result cache of `check`: a plan
   reduced before the check would replace the cache entry of every file (one entry per path, keyed by the plan).
2. Reduce the plan to its layout checks, check by check, since a rule may hold layout and token checks
   (`layout_set.layout_plan`), and the findings of the check to theirs (`layout_diagnostics`).
3. Run `fix_project` with safe fixes only on the reduced plan, from the check (`start`), until a pass changes no file
   (the fixpoint), up to `FORMAT_MAX_PASSES` (10) passes. The later passes reuse the in-memory result cache
   (FIXSPEED-07); the reduced results are never stored in the result cache of the disk.
4. Write the changed files with the journal of `--fix` (`create_journal`), so `jccs check --rollback latest` undoes a
   format.

The result is a file that the active ruleset finds clean for layout: no fixable layout finding remains. Two different
layouts that are both clean stay different; that is the price of having no printer (LIMIT in section 13).

A run that has not reached the fixpoint after `FORMAT_MAX_PASSES` passes writes what it has, names the files that
still changed in the last pass on stderr, and exits `1`: an oscillation between two fixers is a bug of JCCS, which the
fuzzer must find before users do (section 4).

### 2.2 Layout fixers

A fixer is a layout fixer when its proofs change nothing but whitespace and line breaks:

- C and Make (vanilla fixers): `Fixer.proofs` is empty (the `whitespace_only` invariant of `verify.whitespace_only`)
  or holds only `comment_layout_only`;
- addon fixers: `Fixer.proofs` is empty (the default verifier of the language: for Python, the same `ast.dump`
  and the same comment text once whitespace is removed) or holds only proof names that the addon marks as layout
  proofs (section 5.3).
- As built in 3.10.0: no addon fixer is a layout fixer. An empty `proofs` in the official addons covers token changes
  the default verifiers accept (quotes, `;`, `let` to `const`, inserted braces), so it does not mean layout. Files of
  addon languages get the vanilla fixers declared for every language (`*`: trailing whitespace, final newline, line
  endings, blank lines, indentation), checked by the verifier of their language. The addons name their layout
  fixers with section 5.3, in 3.11.0.

`sources/fixers/layout_set.py:layout_fixer_names(addons)` computes the set once per run from the registry;
`layout_rule_ids(plan)` keeps the rules whose `fix.kind` is in it. A fix that changes a token (`void` in an empty
parameter list, inserted braces, `const`, renames), a comment's text (`comments_only`) or a literal
(`same_literal_values`) is never a layout fix, safe or not. Unsafe fallbacks (`Fixer.fallback`) are never used.

### 2.3 Command line

```text
jccs format [PATH ...] [--check] [--diff] [--stdin --stdin-filename NAME] [--ruleset NAME] [--select ...] [--ignore ...]
            [--exclude ...] [-p N] [--quiet] [--no-color]
```

| Flag                       | Effect                                                                                          |
|----------------------------|-------------------------------------------------------------------------------------------------|
| (none)                     | Format the files in place (the project when no `PATH`), with a journal                          |
| `--check`                  | Write nothing; list the files that would change; exit `84` when one would                       |
| `--diff`                   | Write nothing; print the unified diff of every change (`diff.project_diff`); exit as `--check`   |
| `--stdin`                  | Format the buffer read on stdin as the file `--stdin-filename`; print the result on stdout      |
| `--ruleset`, `--select`, `--ignore`, `--exclude` | Same meaning as for `check`; `--select` of a non-layout rule is refused (exit `2`) |
| `-p`, `--parallel`         | Same as for `check` (the fix pool of FIXSPEED-06)                                              |

`--stdin` with `--check` exits `84` when the buffer would change and prints nothing on stdout. `--stdin` conflicts
with `PATH`, `--diff` and `-p`. `-q`, `--quiet` prints no line per file and no summary (errors only). `format` also
takes the `check` flags `-r`, `-c`, `--include`, `--cache`, `--no-cache` and `--max-memory`
(`FORMAT_SHARED_FLAGS`); `--select` is resolved as `check --only`. The flag specs live in `sources/constants.py`,
with `since="3.10.0"`.

Output: one line per changed file in place mode (`formatted src/main.c`), then a summary on stderr
(`jccs: format: 12 files formatted, 88 unchanged, 3 layout findings left (run jccs check)`), then
`jccs: format: undo with jccs check --rollback <id>`. "Left" counts the layout findings that no safe fix can remove;
`format` never lists them (that is the job of `check`). A file that cannot be written does not stop the others and
makes the run exit `4`.

Exit codes: `0` (done, or nothing to change), `84` (`--check` or `--diff` and a file would change), `1` (crash,
fixpoint not reached), `2`, `3`, `4`, `130` as for `check`. `docs/reference/exit-codes.md` gets a row.

### 2.4 Configuration and integrations

- No new key: `format` reads the `[jccs]` keys that `check` reads (ruleset, rules, exclude, addons, baseline is
  ignored: a baseline hides findings, it does not protect layout).
- `.pre-commit-hooks.yaml`: a new hook `jccs-format` (`jccs format --check`), beside `jccs`.
- `action.yml`: input `format-check: true` adds a step `jccs format --check` before the check, with the `root`,
  `config` and `path` inputs; each file to format gets an error annotation, and the job fails with its exit code when
  the check passed.
- `jccs ui`: Project > Maintenance, a row with `Format (f)`: a `format --diff` job, its diff in a `DiffPreviewModal`,
  then `format` with a journal and the report checked again (UI group `Format`, `visual-tests-targeted`). The flags
  that narrow one run, and `--stdin`, stay in the console (UIC-07).
- `jccs doctor`: nothing new.

## 3. Performance budget of `format` (EDIT-03)

- A format of an already formatted project costs one check (warm cache, shared with `check`: the cached files are
  not parsed) plus nothing else: no pass runs when the first check finds no fixable layout finding.
- `make bench` gets two workloads: `c-format-400` (a generated project with layout findings everywhere) and
  `c-format-400-clean` (the same project, already formatted). Their baselines are recorded once and never relaxed.
  As built: 3.7 s for the cold `format --diff` of 400 files, 0.21 s for the warm `format --check` of the formatted
  project.

## 4. Idempotence and safety tests (EDIT-04, EDIT-05)

- `scripts/fuzz_fixers.py` gets a `--format` mode: for each variant, `format(format(x)) == format(x)` (idempotence),
  the language verifier accepts `x -> format(x)`, and `format(x)` has no fixable layout finding. `make fuzz` runs it.
- JarTest:
  - `FIXERS`: `JT_FIXERS_JCCS_LayoutSet` (which fixers are layout fixers, per language, addons included);
  - `APPLICATION`: `JT_APPLICATION_JCCS_Format` (in place, `--check`, `--diff`, `--stdin`, refusals and exit codes,
    journal and rollback, fixpoint not reached with a fake oscillating fixer);
  - `UI`: `JT_UI_JCCS_Format` (backend preview and write, the Maintenance action);
  - `ADDONS`: format of Python, C++ and TypeScript files through each official addon, in 3.11.0 with section 5.3.
- The corpus gate of plan 36 (POLISH-09) measures the format of each project in its own process: the digest of
  `format --diff`, the files changed, its time and peak memory, the fixpoint, and idempotence (a second format of the
  result, read through `CheckOptions.contents`, changes nothing).

## 5. Service surface of `jccs_api` (EDIT-06)

The server imports only `jccs_api` (plan 19), like an addon. 3.11.0 adds `jccs_api/service.py`, with
`API_REVISION` +1 (`tests/JT/API/surface.json` updated on purpose, J6 of the release skill):

### 5.1 Objects

| Name                  | Kind      | Role                                                                                              |
|-----------------------|-----------|---------------------------------------------------------------------------------------------------|
| `open_workspace(root)`| function  | Load the project of `root` (configuration, plan, addons, project index); raises `WorkspaceError`  |
| `Workspace`           | class     | One project in memory; holds the open buffers and an in-memory result cache                       |
| `Workspace.set_buffer(path, text)` / `drop_buffer(path)` | methods | Overlay an unsaved buffer on the file, or remove the overlay        |
| `Workspace.check_file(path)` | method | Findings of the file-scope rules for the buffer (or the file)                                   |
| `Workspace.check_project()` | method | Findings of every rule on the project with the buffers; returns them per file                   |
| `Workspace.fixes(path, finding_id, *, unsafe)` | method | Text edits of the fix of one finding, proved                            |
| `Workspace.fix_all(path)` | method | Text edits of every safe fix of the file, to the fixpoint                                         |
| `Workspace.format(path)` | method | Text edits of `jccs format` for the file (section 2)                                              |
| `Workspace.explain(rule_id)` | method | Explanation of a rule (title, rationale, advice, link), as `jccs explain` gives it               |
| `Workspace.suppression_edit(path, finding_id)` | method | Edit that adds a `jccs: ignore-next[...]` directive (section 6.5)    |
| `Workspace.reload()` | method | Read the configuration and the addons again (after a change of `.JCCS/`)                         |
| `ServiceFinding`      | dataclass | Path, 0-based range, qualified rule ID, severity, message, fingerprint, fix kinds (safe, unsafe) |
| `TextEdit`            | dataclass | Path, 0-based range, new text                                                                     |
| `WorkspaceError`      | exception | Configuration or environment error, with the exit code `check` would give                        |

### 5.2 Rules

- Every object is plain data: no internal type of `sources` crosses the API (the `no_internal_type_exported` test of
  the `API` group covers the new module).
- Ranges are 0-based lines and columns in UTF-16 code units, the LSP encoding, so the server converts nothing; a
  helper `utf16_column(line_text, column)` is part of the surface for addons that need it.
- `check_file` and `check_project` give, for a saved file, the same findings as `jccs check` of the same file and
  configuration (INVARIANT in section 13). The inline suppressions and the `[jccs] baseline` apply as in `check`.
- `Workspace` is not thread-safe; the server calls it from one worker thread (section 6.3).

### 5.3 Layout proofs of addons

An addon declares the proofs of its verifier that only change layout: a new optional manifest field
`layout_proofs: tuple[str, ...]` (default empty) in `jccs_api.addon.Addon`. It is part of the same API revision.
Without it, only the addon fixers with empty proofs are layout fixers (section 2.2).

## 6. `jccs-lsp`, the language server (EDIT-07 to EDIT-12)

### 6.1 Package (EDIT-07)

```text
editors/jccs-lsp/
  pyproject.toml           distribution jccs-lsp, module jccs_lsp, dependency jarbin-c-coding-style>=3.11.0
  CHANGELOG.md             own versions (1.0.0 with JCCS 3.11.0)
  README.md
  jccs_lsp/
    __init__.py            __version__, API requirement (jccs_api.require((1, N)))
    __main__.py            python -m jccs_lsp
    protocol.py            JSON-RPC 2.0 over stdio: Content-Length framing, requests, notifications, errors
    server.py              lifecycle, capabilities, dispatch
    workspace.py           workspace folders -> jccs_api.service.Workspace
    scheduler.py           debounce, worker thread, cancellation
    convert.py             ServiceFinding -> Diagnostic, TextEdit -> WorkspaceEdit
    actions.py             code actions
  tests/                   JarTest group LSP (a scripted JSON-RPC client)
```

- It is installed with `pip install jccs-lsp`, `pipx inject jarbin-c-coding-style jccs-lsp`, or the extra
  `jarbin-c-coding-style[lsp]` of the core distribution, which pulls `jccs-lsp`.
- It imports only `jccs_api` and the standard library: no `pygls`, no new third-party dependency (the hand-written
  JSON-RPC loop of IDEAS 3.1, like the hand-written parser decision).
- It is released like an official addon: own version, own tag `jccs-lsp-v<version>`, own `CHANGELOG.md`, own rows in
  the release skill (section 10).

### 6.2 Protocol (EDIT-08)

LSP 3.17 over stdio. Capabilities of 1.0.0:

| Feature                       | LSP method                                   | Behaviour                                                    |
|-------------------------------|----------------------------------------------|--------------------------------------------------------------|
| Buffer sync                   | `textDocument/didOpen`, `didChange` (incremental), `didSave`, `didClose` | Buffers overlaid on the workspace (section 5.1) |
| Diagnostics                   | `textDocument/publishDiagnostics` (push)     | Section 6.3                                                  |
| Code actions                  | `textDocument/codeAction`                    | Section 6.5                                                  |
| Hover                         | `textDocument/hover`                         | On a finding: rule title, message, rationale, advice, link   |
| Formatting                    | `textDocument/formatting`                    | `Workspace.format` (section 2), whole document                |
| Configuration                 | `workspace/didChangeConfiguration`, `workspace/configuration` | Client settings (section 6.6)               |
| Project changes               | `workspace/didChangeWatchedFiles` on `.JCCS/**`, `.jccs.ini` | `Workspace.reload()` then a project run      |
| Workspace folders             | `workspace/didChangeWorkspaceFolders`        | One `Workspace` per folder that holds a JCCS project         |
| Progress                      | `$/progress` (work done)                     | Project runs longer than 1 s                                 |
| Cancellation                  | `$/cancelRequest`                            | Section 6.3                                                  |

A folder without a JCCS project (no `.JCCS/` up the tree) gets the default configuration, as `jccs check` does
outside a project. Diagnostic fields: `source` = `jccs`, `code` = the qualified rule ID, `codeDescription.href` = the
documentation page of the rule (`explain.links`), `data` = the finding ID. Severities: the error severities map to
`Error`, warnings to `Warning`, information to `Information`; review items to `Hint`.

### 6.3 When it checks (EDIT-09)

- On `didOpen` and on `didChange`: after a pause of `debounceMs` (default 300 ms), `check_file` on the buffer; the
  file's diagnostics are published.
- On `didSave`, and after `reload()`: `check_project` with every open buffer; the diagnostics of every open file are
  published again (a header changed in one file can change the findings of another).
- Project-scope findings of a file are those of the last project run until the next save; a file-scope run never
  removes them (LIMIT in section 13).
- One worker thread runs the checks; the reader thread only parses messages and queues work. A newer version of a
  buffer supersedes the queued run of the older one; a running project run stops between two files when a newer
  save arrives or the client cancels.

### 6.4 Memory and speed (EDIT-10)

- Each `Workspace` keeps the in-memory result cache of FIXSPEED-07, so a file whose cache key did not change is not
  parsed again; the server MAY also read (never write) the on-disk result cache of the project for its first run.
- Budgets, measured by a new `make bench` workload that drives the server through a scripted client: a `didChange`
  on a 2 000-line C file publishes in under 300 ms after the debounce; a save on the JCCS repository publishes in under
  the time of a warm `jccs check` of it.

### 6.5 Code actions (EDIT-11)

| Action                              | Kind                    | When                                       |
|-------------------------------------|-------------------------|--------------------------------------------|
| `Fix: <fixer description>`          | `quickfix`, preferred   | The finding has a safe fix                 |
| `Fix: <fixer description> (unsafe)` | `quickfix`              | The finding has only an unsafe fix         |
| `Fix all safe findings in the file` | `source.fixAll.jccs`    | The file has at least one safe fix         |
| `Ignore <rule> on this line`        | `quickfix`              | Every suppressible finding (plan 25)       |

- Unsafe fixes are never part of `source.fixAll.jccs`, so an editor that runs fix-all on save never applies one.
- The ignore action inserts a `jccs: ignore-next[<rule>]` directive on the line before the finding, in the comment
  syntax of the file's language, at the indentation of that line. When the project policy requires a reason (plan
  25), the directive carries a `reason` placeholder for the user to replace. The directive text is built by the core
  (`Workspace.suppression_edit`), never by the server.
- The server never writes a file: every action is a `WorkspaceEdit` the editor applies.

### 6.6 Client settings (EDIT-12)

| Setting                   | Default | Effect                                                                  |
|---------------------------|---------|-------------------------------------------------------------------------|
| `jccs.path`               | `jccs`  | Executable the client starts (`<path> lsp`)                             |
| `jccs.lsp.debounceMs`     | `300`   | Pause after a change before a file run                                  |
| `jccs.lsp.projectRules`   | `save`  | `save` or `off` (no project run; only file-scope findings)              |
| `jccs.lsp.trace`          | `off`   | `off`, `messages`, `verbose`: protocol trace in the client's output    |

The project configuration stays in `.JCCS/jccs.ini`: the editor never overrides the ruleset or the rules, so the
editor shows what CI reports.

## 7. `jccs lsp` in the core (EDIT-13)

- A new subcommand `jccs lsp` (`sources/subcommands/lsp/`), `since="3.11.0"`. It looks for the module `jccs_lsp`
  (`importlib.util.find_spec`), checks its API requirement, and runs it in the same process on stdin and stdout.
- Without `jccs-lsp`: exit `4` with the install command of the running installation (the helper `install_command` of
  `sources/subcommands/ui/handler.py`, moved to a shared module), as `jccs ui` does without textual. The message goes
  to stderr: stdout belongs to the protocol.
- With a `jccs-lsp` that needs a newer API revision: exit `4`, "jccs-lsp <version> needs JCCS <x.y.z> or later".
- Flags: `--stdio` (the default and only transport of 1.0.0, accepted for clients that always pass it), `--version`
  (prints the versions of JCCS and `jccs-lsp`).
- `jccs doctor` gets a check `lsp`: `jccs-lsp` installed or not (information, not a fault), and compatible with the
  running JCCS (a fault when not, repaired by the same install command).
- `jccs info --build` lists `jccs-lsp` and its version when installed.

## 8. Editor clients (EDIT-14 to EDIT-17)

Every client lives in this repository, under `editors/<name>/`, with its own version, tag and `CHANGELOG.md`, and
only starts `jccs lsp` (the setting `jccs.path`). No client bundles JCCS or Python.

### 8.1 VS Code (EDIT-14)

- `editors/vscode/`: a TypeScript extension on `vscode-languageclient`; languages C, Makefile, Python, C++, TypeScript
  (the official addons), started only in folders that hold `.JCCS/` or when the user runs the command
  `JCCS: Start server`.
- Commands: restart the server, fix all safe findings in the file, show the server output.
- Packaged with `vsce` as a `.vsix`; published on the Visual Studio Marketplace and Open VSX under the publisher
  `Jarjarbin06` (section 14, answer 1); the `.vsix` is also attached to the GitHub release of its tag.
- Tests: the extension's own `npm test` (a smoke test that starts a fake server); not part of `make tests` (Node is
  not a dependency of JCCS), run by its own workflow.

### 8.2 Zed (EDIT-15)

- `editors/zed/`: a Zed extension (`extension.toml`, Rust compiled to WebAssembly with `zed_extension_api`) that
  registers the `jccs` language server for C, Python, C++ and TypeScript, beside the servers Zed already runs.
- Published by a pull request to the Zed extension registry (section 14, answer 1).
- Tests: `cargo test` of the extension, in its own workflow.

### 8.3 JetBrains IDEs (EDIT-16)

- `editors/jetbrains/`: a Kotlin plugin built with Gradle for CLion and PyCharm, on the LSP API of the IntelliJ
  Platform (`com.intellij.platform.lsp`).
- Where that API is not available (IDE editions without it, section 14, answer 2), the documentation gives the
  LSP4IJ configuration instead.
- Published on the JetBrains Marketplace; tests run with the Gradle IntelliJ plugin in its own workflow.

### 8.4 Editors configured by hand (EDIT-17)

`docs/integrations/editors/` gets an LSP section, with a tested snippet, for Neovim (`vim.lsp.config`), Emacs
(`eglot`), Helix (`languages.toml`), Vim (`vim-lsp`) and Kate. The pages of the task-based setups (VS Code tasks,
CLion file watchers, Vim `errorformat`, Emacs compilation) stay, as the way without `jccs-lsp`.

## 9. Documentation

- 3.10.0: `docs/guides/formatting.md` (new guide), `make docs` for the `format` reference,
  `docs/reference/exit-codes.md`, `docs/integrations/git-hooks.md` and `ci-github.md` (format check),
  `docs/concepts/safe-fixes.md` (layout fixes), root `README.md` (common commands); developer side
  `devs/docs/sources/subcommands.md`, `fixers.md`.
- 3.11.0: `docs/integrations/editors/` (README rewritten around the language server; one page per client, the
  hand-configured editors of section 8.4), `docs/getting-started/installation.md` (the `[lsp]` extra),
  `docs/troubleshooting.md` (server not installed, API too old, no diagnostics); developer side a new
  `devs/docs/sources/lsp.md` (the package), `devs/docs/jccs_api.md` (service surface), `devs/docs/schemas.md`
  (API revision), `devs/docs/tests.md` (group `LSP`), `devs/docs/repository.md` (the `editors/` tree).

## 10. Releases and repository

- `devs/plans/tree.md` and `devs/docs/repository.md` describe `editors/`.
- The release skill and `devs/RELEASING.md` get rows for the editor packages, on the model of the addon rows: E rows
  for `jccs-lsp` (PyPI) and for each client (its marketplace), each with its tag `<package>-v<version>`. A client
  release does not need a JCCS release, and the reverse.
- `make tests` runs the `LSP` group (Python only). The Node, Rust and Gradle builds of the clients run in their own
  workflows, only when their folder changes.

## 11. Order of work

| Step | Release | Work                                                                         | Done when                                                        |
|------|---------|------------------------------------------------------------------------------|------------------------------------------------------------------|
| 1    | 3.10.0  | Layout fixer set (EDIT-02)                                                   | `LayoutSet` tests for every language                             |
| 2    | 3.10.0  | `jccs format` and its flags (EDIT-01)                                        | `Format` tests, exit codes, journal and rollback                 |
| 3    | 3.10.0  | Fuzzer `--format`, bench workloads (EDIT-03, EDIT-04)                        | `make fuzz` and `make bench` green, baselines recorded           |
| 4    | 3.10.0  | Hook, Action input, UI action, docs (section 2.4, section 9)                 | Docs group green; release 3.10.0                                 |
| 5    | 3.11.0  | Service surface and `layout_proofs` (EDIT-06)                                | `API` group, surface snapshot, `API_REVISION` +1                 |
| 6    | 3.11.0  | `jccs-lsp` protocol, workspace, scheduler (EDIT-07 to EDIT-10)               | `LSP` group with the scripted client; server bench workload      |
| 7    | 3.11.0  | Code actions, hover, formatting, settings (EDIT-11, EDIT-12)                 | `LSP` tests per action; fix-all never applies an unsafe fix      |
| 8    | 3.11.0  | `jccs lsp`, doctor check, `info --build` (EDIT-13)                           | `APPLICATION` and `DOCTOR` tests, with and without `jccs-lsp`    |
| 9    | 3.11.0  | VS Code, Zed, JetBrains clients; hand-configured editors (EDIT-14 to EDIT-17)| Each client opens a C file and shows a finding, by hand and in its workflow |
| 10   | 3.11.0  | Release rows, docs, gate: `make tests`, `make bench`, `make fuzz`, `make corpus` | `/release 3.11.0` with `jccs-lsp` 1.0.0 and the clients 1.0.0 |

Each step follows the project rule: code, JarTests, documentation, `CHANGELOG.md`, `flags-status.xit`, the schema
registry when a format or the API changes.

## 12. Decisions

| ID        | Topic              | Decision                                                                                     | Status   |
|-----------|--------------------|----------------------------------------------------------------------------------------------|----------|
| `EDIT-01` | Format model       | Layout fixes of the active ruleset to a fixpoint; no printer; journal; `--check`, `--diff`, `--stdin` | accepted |
| `EDIT-02` | Format scope       | Layout fixers only: proofs empty or layout proofs; never token, comment text or unsafe fixes  | accepted |
| `EDIT-03` | Format speed       | A clean project costs one warm check; two bench workloads                                    | accepted |
| `EDIT-04` | Format tests       | Fuzzer checks idempotence, verifier and no fixable layout finding left; corpus format gate    | accepted |
| `EDIT-05` | Format integrations| Pre-commit hook `jccs-format`, Action input `format-check`, UI Maintenance action            | accepted |
| `EDIT-06` | Service API        | `jccs_api.service` (workspace, buffers, check, fixes, format, explain, ignore); revision +1   | accepted |
| `EDIT-07` | LSP package        | `editors/jccs-lsp/`, distribution `jccs-lsp`, imports only `jccs_api`; extra `[lsp]`; own releases | accepted |
| `EDIT-08` | LSP backend        | Hand-written JSON-RPC over stdio, LSP 3.17; one in-process workspace per folder, no daemon    | accepted |
| `EDIT-09` | When it checks     | File rules on change (debounced), whole project on save                                      | accepted |
| `EDIT-10` | LSP speed          | In-memory result cache per workspace; budgets measured by a bench workload                   | proposed |
| `EDIT-11` | Code actions       | Safe fixes and fix-all; unsafe fixes titled `(unsafe)`, never in fix-all; ignore directive   | accepted |
| `EDIT-12` | Client settings    | `jccs.path`, `debounceMs`, `projectRules`, `trace`; rules stay in `jccs.ini`                 | proposed |
| `EDIT-13` | Core entry         | `jccs lsp` starts `jccs_lsp` or exits `4` with the install command; doctor check `lsp`       | accepted |
| `EDIT-14` | VS Code            | `editors/vscode/`, `vscode-languageclient`, Marketplace and Open VSX                         | accepted |
| `EDIT-15` | Zed                | `editors/zed/`, WebAssembly extension, Zed extension registry                                | accepted |
| `EDIT-16` | JetBrains          | `editors/jetbrains/`, IntelliJ Platform LSP API; LSP4IJ documented where it is missing        | accepted |
| `EDIT-17` | Other editors      | Documented snippets: Neovim, Emacs eglot, Helix, Vim, Kate                                   | accepted |

## 13. Invariants and limits

INVARIANT: `jccs format` never changes the significant token stream of a file: every change passes the language
           verifier with layout proofs only.
INVARIANT: `jccs format` is idempotent: a second run changes nothing (fuzzer and corpus).
INVARIANT: for a saved file, the server publishes the findings `jccs check` reports for that file with the same
           configuration (same rules, suppressions and baseline).
INVARIANT: the server never writes a file; fix-all never applies an unsafe fix.
INVARIANT: `jccs-lsp` imports only `jccs_api` and the standard library.
LIMIT:     `jccs format` changes only what a rule of the ruleset reports: layout that no rule constrains stays as the
           author wrote it, and two clean layouts of the same code can differ.
LIMIT:     a layout finding whose fixer has no safe fix stays after `format` (counted, not listed).
LIMIT:     in 3.10.0, files of addon languages get the vanilla `*` layout fixers only; the layout fixers of the addons
           come with section 5.3 (3.11.0).
LIMIT:     between two saves, the project-scope findings of an edited file are those of the last save.
LIMIT:     the server runs on Linux only, like JCCS; other systems reach it through a remote editor mode.
TODO:      range formatting, deferred until a user asks (section 14, answer 4).

## 14. Open questions

None. Answered on 2026-12-22:

1. Publishing: the publisher is `Jarjarbin06` (the GitHub account) on the Visual Studio Marketplace, Open VSX, the
   Zed registry and the JetBrains Marketplace. The tokens live in envchain, one namespace per service: `vscode`,
   `openvsx`, `jetbrains` (the Zed registry takes a pull request, so `github`).
2. JetBrains: the plugin uses the IntelliJ Platform LSP API; the editions without it get the LSP4IJ configuration in
   the documentation (EDIT-16).
3. Versions of the clients: 1.0.0 for all with JCCS 3.11.0, then independent. Each client reads `jccs lsp --version`
   on start and warns when the JCCS it starts is older than the lowest one it supports.
4. Range formatting: deferred until a user asks; a later `jccs-lsp` would apply only the fixes whose edits stay
   inside the range.
5. Format on save: opt-in; the editor's own format-on-save setting decides, no client turns it on.
