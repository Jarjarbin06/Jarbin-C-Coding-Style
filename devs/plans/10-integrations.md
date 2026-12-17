# 10: Integrations

Code:    sources/integrations/, action.yml, .pre-commit-hooks.yaml, docs/integrations/
Plans:   02-cli-specification.md, 05-configuration-system.md, 06-diagnostic-system.md, 08-output-and-reporting.md,
         09-performance.md, 11-testing-and-quality-assurance.md, 12-distribution-and-maintenance.md,
         14-watch-and-shell.md, 16-project-setup.md, 18-addon-system.md
Checked: 2026-12-17
Status:  partial
Version: 2.2.0
Prefix:  INT-

Decides how JCCS connects to git, CI providers, GitHub Actions, pre-commit, editors, the desktop, the shell prompt and
the Epitech infrastructure, and the safety rules every integration follows.

## 1. Purpose and scope

Roadmap definition: define Git integration, CI/CD, GitHub Actions, editor integrations and potential Epitech
infrastructure integration. 2.2.0 adds desktop notifications, the shell prompt segment and the hooks installed by
`jccs init`.

Integrations are thin adapters around the CLI contract (flags, exit codes, report schemas) of plans 02 and 08.
Anything an integration needs that the CLI cannot do is a CLI gap, listed in section 14 and fed back to plan 02.

Rules for every integration:

- The CLI is the integration surface; external integrations (action, hooks, editors, prompt snippets) never import
  JCCS Python modules.
- JCCS never executes repository code and makes no network call during `check` (plan 05).
- Provider-specific behaviour lives in `sources/integrations/`; serialisation stays in `sources/outputs/` (plan 01).
- Every external program runs through `subprocess` with an argument list, never `shell=True`, with a timeout, and its
  absence is a handled case, not a crash.
- JCCS MUST NOT edit shell rc files (`.bashrc`, `.zshrc`, `config.fish`, `starship.toml`, `.p10k.zsh`): it prints the
  line or snippet to add.

The update mechanism (`sources/integrations/update/`) belongs to plan 12.

## 2. Capability matrix

| Integration                                  | Needs from the CLI                         | Release        | Status      |
|----------------------------------------------|--------------------------------------------|----------------|-------------|
| Git helpers (`--changed-only`, file listing) | git ref handling, `--stdin-filelist`       | 2.0.0          | implemented |
| Generic CI contract                          | `--ci`, `--format`, `--report`, exit codes | 2.0.0          | implemented |
| GitHub Actions (composite action and docs)   | `--format github`, SARIF, step summary     | 2.0.0          | implemented |
| pre-commit hook definitions                  | positional `PATH ...`                      | 2.0.0          | implemented |
| GitLab CI, Jenkins, others                   | JUnit, optional `gitlab` format            | 2.0.0 (docs)   | implemented |
| Editors through output formats               | stable text line, `--stdin`                | 2.0.0 (docs)   | implemented |
| Desktop notifications                        | `watch --notify`                           | 2.2.0          | implemented |
| Shell prompt segment                         | status file, `jccs prompt`                 | 2.2.0          | implemented |
| Hooks installed by `init`                    | `init --hooks git\|pre-commit`             | 2.2.0          | implemented |
| Docker image                                 | entrypoint `jccs`                          | -              | rejected    |
| LSP server                                   | `--stdin`, JSON diagnostics                | later          | deferred    |
| Epitech parity and compatible output         | parity tests, optional compat format       | after spike S4 | proposed    |

## 3. Git integration (INT-01)

`sources/integrations/git/repository.py` calls the `git` executable (no libgit2, no GitPython).

| Capability     | Behaviour                                                                                                                                                                                                                    |
|----------------|------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------|
| Repo detection | `git rev-parse --show-toplevel` (`repository.py:repository_root`); no git or no work tree is not an error unless a git-dependent flag is used (then exit 4)                                                                  |
| File listing   | `git ls-files -z --cached --others --exclude-standard` when `use_gitignore = true` (`engine/scanner.py:_git_files`, plan 09)                                                                                                 |
| Changed files  | `--changed-only <ref>`: merge base `<ref>...HEAD`, plus staged, unstaged and untracked files; `--diff-filter=ACMR`; renames under the new path (`repository.py:changed_files`)                                               |
| Staged files   | `--changed-only :staged` (`repository.py:STAGED_REF`): `git diff --cached`                                                                                                                                                   |
| Shallow clones | Missing base ref: exit 4 with remediation (`fetch-depth: 0` in GitHub Actions, or `git fetch origin <ref>`)                                                                                                                  |
| Submodules     | Ignored                                                                                                                                                                                                                      |
| Safety         | Argument list, `rev-parse --verify --end-of-options` for refs so a ref starting with `-` cannot inject options, timeout `GIT_TIMEOUT` (30 s), `GIT_*` variables removed from the environment, output parsed as NUL-separated |
| Cost           | One or two git calls per run, never one per file                                                                                                                                                                             |

With `--changed-only` the whole project stays loaded; findings are reported for the changed files only, the same
mechanism as positional paths.

## 4. Generic CI contract

A provider-independent recipe: install a pinned version, run `jccs check --ci ...`, publish artifacts, interpret the
exit code.

| Concern       | Contract                                                                                                                              |
|---------------|---------------------------------------------------------------------------------------------------------------------------------------|
| Invocation    | `jccs check --ci --format <fmt> --report json:jccs.json --report sarif:jccs.sarif`                                                    |
| Exit codes    | Table in plan 02; `--exit-zero` only for report-only stages                                                                           |
| Determinism   | `--ci` reports are byte-reproducible (plan 08)                                                                                        |
| History       | `--ci` runs never record history and never write the global directory (plan 13)                                                       |
| Pull requests | `--changed-only <base-sha>` for speed; periodic full scans on the default branch                                                      |
| Trust         | A protected config (`--config` from the base branch or an organisation repository) when PR authors must not weaken the gate (plan 05) |
| Cache         | Off under `--ci` unless `--cache`; restore only from protected branches (plan 09, PERF-08)                                            |
| Preflight     | `jccs info --check-env`, then `jccs info --json`                                                                                      |

## 5. GitHub Actions (INT-02)

`action.yml` at the repository root is a composite action. Inputs reach the script through environment variables,
never interpolated into it (no script injection).

| Input             | Maps to                                                                                          |
|-------------------|--------------------------------------------------------------------------------------------------|
| `version`         | `pipx install jarbin-c-coding-style==<version>`; empty installs the latest                       |
| `path`            | Positional paths                                                                                 |
| `root`            | `--root` (default `.`)                                                                           |
| `config`          | `--config`                                                                                       |
| `fail-on`         | `--fail-on`                                                                                      |
| `max-errors`      | `--max-errors`                                                                                   |
| `changed-only`    | `--changed-only`; `auto` uses the PR base SHA on `pull_request` events, `none` checks everything |
| `max-annotations` | `--max-annotations`                                                                              |
| `sarif`           | Adds `--report sarif:jccs.sarif` and uploads it to code scanning                                 |
| `exit-zero`       | `--exit-zero`                                                                                    |

Steps:

1. Set up Python 3.12, install JCCS with pipx, run `jccs info --check-env`.
2. Run `jccs check --ci --format github --report json:jccs.json [--report sarif:jccs.sarif]`; keep the exit code.
3. Annotations appear on the PR (`github` format, capped, plan 08).
4. Under `--ci` with `GITHUB_ACTIONS=true`, `sources/integrations/ci/github.py:write_github_files` appends the markdown
   job summary to `$GITHUB_STEP_SUMMARY` and `findings`, `counted`, `exit_code`, `exit_reason`, `limits` to
   `$GITHUB_OUTPUT`; the action exposes `findings`, `exit_code` and `limits`. With `[limits]` (plan 05 §4.6), the
   summary gets a `**<name> limits: <status>**` line and `limits` is `accepted` or `rejected`, else `none` (INT-13).
5. Upload `jccs.json` and `jccs.sarif` as artifacts; upload SARIF to code scanning except for fork pull requests.
6. Exit with the exit code of step 2.

Constraints documented in `docs/integrations/ci-github.md`: SARIF upload needs `security-events: write` and a
repository where code scanning is available; fork pull requests get read-only tokens, so SARIF upload is skipped and
annotations and the job summary are the fallback; `actions/checkout` clones shallow, so `--changed-only` needs
`fetch-depth: 0` or an explicit fetch. The action is versioned with release tags following plan 12, and installs
from PyPI.

Addons in CI (3.0.0, INT-14): a project that enables addons (`[addons] enable`, plan 18 §7.2) needs them installed in
the environment of `jccs`, with the install command of plan 18 §3.2 (`pipx inject jarbin-c-coding-style
jccs-<name>` after the pipx install, or `uv tool install --with jccs-<name> jarbin-c-coding-style`); a missing
enabled addon stops the run with exit 4 and that command (ADD-18). A job that checks only the vanilla languages
passes `--no-addons` (or sets `JCCS_DISABLE_ADDONS=1`): the addon languages are skipped with a warning and the run is
never recorded. The action gains an `addons` input (space-separated distributions, injected after the install)
(INT-15, proposed); until then a workflow runs the inject command in its own step.

## 6. Other CI systems (INT-07)

| System                            | Mechanism                                                                                                                            |
|-----------------------------------|--------------------------------------------------------------------------------------------------------------------------------------|
| GitLab CI                         | `--report junit:jccs.xml` as `artifacts:reports:junit`; the Code Quality widget needs the `gitlab` format (deferred, plan 08 OUT-06) |
| Jenkins                           | JUnit publisher; SARIF through the warnings plugin                                                                                   |
| Azure DevOps, CircleCI, Bitbucket | JUnit and the generic contract; one-liners in `docs/integrations/ci-other.md`                                                        |

## 7. pre-commit and git hooks (INT-03)

### 7.1 Shipped hook definitions

`.pre-commit-hooks.yaml` defines two hooks with `language: system` (`jccs` MUST be on the PATH):

- `jccs-check`: `jccs check --ci --no-log`, `types_or: [c, header]`, `pass_filenames: true`, `require_serial: true`.
- `jccs-fix`: `jccs check --fix --no-backup --no-log -s` on the manual stage only.

A commit hook MUST NOT fix files by default: a hook that modifies files surprises users. `jccs-fix` is an opt-in
stage. Plain git hook example (documented in `docs/integrations/git-hooks.md`):
`jccs check --changed-only :staged --ci -s`.

The hooks are unchanged in 3.0.0: `language: system` runs the `jccs` of the PATH, with the addons installed in its
environment. `types_or: [c, header]` passes C files only; a project with an addon language overrides `types_or` or
`files` in its own `.pre-commit-config.yaml`, since pre-commit cannot read `[addons] enable`.

### 7.2 Hooks installed by init (2.2.0)

`jccs init --hooks <git|pre-commit|none>` (default `none`, plan 16) installs a hook in the project.

`--hooks git`:

- Not in a git work tree: exit 4.
- The hook path comes from `git rev-parse --git-path hooks/pre-commit`, so worktrees and `core.hooksPath` are honoured;
  in a plain clone it is `.git/hooks/pre-commit`.
- The hook is a POSIX `sh` script, mode `0755`, with a marker comment `# jccs-hook: 1`, running
  `exec jccs check --changed-only :staged --ci --cache .JCCS/cache` (the cache stays on under `--ci`).
- An existing identical hook: nothing to do. A hook with the marker: replaced. Any other hook: exit 4 unless
  `--force`, which first copies it to `pre-commit.bak` next to it (plan 16 section 3.5).
- Since 3.6.0, `jccs doctor --fix` rewrites a hook with the marker that differs from the one `init` writes now, and
  keeps the old one as `pre-commit.bak-<time>`; a hook without the marker is reported, never touched (plan 29).

`--hooks pre-commit`:

- Adds a repository entry with the `jccs-check` hook of `.pre-commit-hooks.yaml`, `rev` set to the running version
  and `args: [--cache, .JCCS/cache]`, to `.pre-commit-config.yaml`, creating the file when absent.
- An entry with id `jccs-check` already present: nothing to do.
- The file is edited line by line, never by re-serialising YAML, so comments and layout are kept; no backup is
  written; a layout JCCS cannot read is refused with exit 4 (plan 16 section 3.6).
- JCCS does not run `pre-commit install`; it prints that command.

Safety rules for both:

- `--dry-run` prints the path and the content that would be written, and writes nothing.
- Writes are atomic (temporary file, then rename) and stay inside the project root or its git directory.
- `git rev-parse` runs with an argument list, the git timeout and the sanitised environment of section 3.
- The hook calls `jccs` from the PATH; it never embeds the path of the running interpreter.

## 8. Desktop notifications (INT-08, 2.2.0)

`jccs watch --notify` (plan 14) sends a desktop notification after a run. Backend code: `sources/integrations/notify/`.

| Backend                                 | Command                                                                                                                                                                                                         |
|-----------------------------------------|-----------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------|
| `notify-send` (libnotify), first choice | `notify-send --app-name=jccs --urgency=<normal\|critical> --expire-time=5000 -- <title> <body>`                                                                                                                 |
| `gdbus`, fallback                       | `gdbus call --session --dest=org.freedesktop.Notifications --object-path=/org/freedesktop/Notifications --method=org.freedesktop.Notifications.Notify 'jccs' 0 '' <title> <body> [] {'urgency': <byte N>} 5000` |
| None                                    | One warning on stderr when `watch` starts; `watch` continues without notifications                                                                                                                              |

- Backend detection: `shutil.which`, once per `watch` session (`integrations/notify/notifier.py:select_backend`);
  without a D-Bus session bus (`DBUS_SESSION_BUS_ADDRESS` unset and no `$XDG_RUNTIME_DIR/bus`) there is no backend.
- A notification that fails or times out prints one warning; after 3 consecutive failures notifications are turned
  off for the session (`notifier.py:Notifier.send`, plan 14 §3.4).
- Title: `JCCS: <project>` (project directory name). Body: `3 new, 1 fixed - 12 findings (FAILED)` or
  `Clean - PASSED`.
- `--notify-on change` (default): notify when the counted set changes; `new`: only when new findings appear;
  `always`: after every run.
- Urgency `critical` when the result goes from PASSED to FAILED; `normal` otherwise.
- Rate limit: at most one notification per 2 s; a notification due earlier is dropped (the next one carries the
  current state).
- Title and body are passed as separate arguments; markup characters (`&`, `<`, `>`) are escaped because notification
  servers MAY interpret body markup.
- Each call has a 2 s timeout and runs without a shell; its output is discarded.
- `doctor` reports whether `notify-send` or `gdbus` is available (plan 16).

## 9. Shell prompt segment (INT-09, 2.2.0)

The prompt shows the last result of the project of the current directory without running Python at each prompt
(plan 14 owns `jccs prompt`). Snippet code: `sources/integrations/shell/`.

### 9.1 Status file

- `<root>/.JCCS/status`, one line, written atomically (temporary file, then rename) by every `check` of files on disk
  (any scope; not under `--ci`, `--stdin`, `--diff`, `--rollback`), every `watch` iteration and every `ui` run:
  `<state> <counted> <review> <score> <epoch> <scope>`, `state` in `pass|fail|error`, `scope` in `full|partial`
  (plan 14 §5.1). A project without a `.JCCS/` directory gets no status (`insights/recorder.py:write_status`).
- The file is git-ignored: `init --gitignore` adds it (plan 16).
- Content: counts, score and a timestamp only; never paths or source text.
- A write failure is ignored with a verbose trace; it never changes the exit code.

### 9.2 Snippets

`jccs prompt --shell <bash|zsh|fish|p10k>` prints the snippet; the user adds it to their configuration. The starship
row is not built: `--shell starship` is refused (WATCH-13, plan 14).

| Shell      | Snippet (plan 14 §5.4 to §5.9)                                                                                           |
|------------|--------------------------------------------------------------------------------------------------------------------------|
| `bash`     | Function `_jccs_prompt` prepended to `PROMPT_COMMAND`, exports `JCCS_PROMPT` and `JCCS_PROMPT_<STATE>`; adds it to `PS1` |
| `zsh`      | Function `_jccs_prompt` registered by `add-zsh-hook precmd`, same variables; `PROMPT` reads `psvar[9]`                   |
| `fish`     | Function `_jccs_prompt` on the `fish_prompt` event, same variables, shown in `fish_right_prompt`                         |
| `starship` | Not built (WATCH-13): `[env_var.JCCS_PROMPT_PASS]`, `_FAIL`, `_ERROR` modules, fed by the shell hook                     |
| `p10k`     | Function `prompt_jccs` calling `p10k segment`, plus the line to add `jccs` to `POWERLEVEL9K_LEFT_PROMPT_ELEMENTS`        |

Every snippet:

- Walks up from `$PWD` to `/` with parameter expansion to find `.JCCS/status`, and reads its first line with the
  `read` builtin.
- Uses builtins only: no subprocess, no command substitution of an external program; target time under 1 ms.
- Computes staleness with builtins: `EPOCHSECONDS` (bash 5, zsh `zsh/datetime`), `printf '%(%s)T' -1` (bash 4.2+),
  `path mtime --relative` (fish 3.6+).
- Prints `JCCS(✔)` (pass), `JCCS(✘ <counted>)` (fail), `JCCS(!)` (error), with `~` before the closing parenthesis
  when the status is older than 1 hour (`JCCS(✘ 3~)`); nothing outside a project or when the file is unreadable or
  malformed.
- Uses the symbols of `--symbols <ascii|unicode|nerd>` (default `unicode`; config `[prompt] symbols`, not built,
  CFG-17); `ascii` gives `JCCS(+)`, `JCCS(x <counted>)`, `JCCS(!)`.
- Never writes and never calls `jccs`.

`jccs prompt --status` prints the segment computed in Python for the current directory (debug, scripts).
`jccs init --install-prompt` prints the instructions; it never edits rc files.

## 10. Editors (INT-04)

| Stage           | Approach                                                                                                                                                                                                      |
|-----------------|---------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------|
| Output formats  | The stable text line is regex-friendly: VS Code `problemMatcher`, Vim `errorformat`, Emacs `compilation-error-regexp-alist`, CLion file watchers (`docs/integrations/editors/`); JSON for richer integrations |
| Unsaved buffers | `check --stdin --stdin-filename <name>` analyses a buffer with the rest of the project from disk; `--fix` needs `--diff` there                                                                                |
| Language server | `jccs lsp` subcommand with diagnostics and quick fixes; thin VS Code extension and Neovim config in separate repositories                                                                                     |

Editors never apply fixes without an explicit user action.

## 11. Epitech infrastructure (INT-05)

JCCS is an unofficial tool inspired by the official Epitech coding style; documentation and output MUST NOT claim
equivalence with the official grader.

| Topic             | Plan                                                                                                                                                                                                                            |
|-------------------|---------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------|
| Official checker  | Understood to be a Docker image producing a line report (`path:line: SEVERITY:CODE` style) used by Epitech CI templates. Spike S4 confirms the image name, invocation, output file name and format before anything relies on it |
| Parity testing    | Nightly job runs the official checker and JCCS on one corpus and produces a parity report per rule (agree, false positive, false negative), tracked over time (plan 11)                                                         |
| Compatible output | Optional `epitech`-style report (same line format and file name) so student CI templates could swap the checker; deferred (plan 08, OUT-06) until S4                                                                            |
| Preset            | The `epitech` preset aims at parity; deviations documented rule by rule in the coverage matrix (plan 03)                                                                                                                        |
| Grading context   | Inline suppression disabled in the `epitech` preset (`[suppressions] policy = forbid`, plan 25, 3.5.0); documentation says results are advisory                                                                                 |
| Licensing         | Check the licence of the official specification text before reproducing any wording; refer to rule codes only                                                                                                                   |
| Coordination      | Consider contacting the Epitech pedagogical team about listing JCCS as a community tool; track specification updates (plan 12)                                                                                                  |

## 12. Docker image

Decided on 2026-12-02: no Docker image. The deferred design, kept for reference: multi-architecture image on GHCR
(tags: exact version, major, `latest`), non-root user, read-only root filesystem, entrypoint `jccs`, pinned base image
digest, SBOM and provenance (plan 12).

## 13. Security model for integrations

- CI often analyses untrusted pull requests. JCCS executes no repository code, loads rules only from the project and
  user config, never follows symlinks, enforces file-size limits, and makes no network call in `check`.
- 3.0.0: a pull request can add an addon to `[addons] enable`, but code runs only when the CI job installed that
  distribution itself (ADD-04); an enabled addon that is not installed stops the run (exit 4). CI workflows SHOULD
  pin the addons they install, like JCCS itself.
- JCCS does not print environment variables; tokens that appear in paths or messages are masked.
- CI documentation recommends pinned, hash-verified installs and `pull_request` over `pull_request_target`
  (`docs/integrations/ci-trust.md`).
- External programs (git, notify-send, gdbus) run with argument lists and timeouts; user commands (`watch
  --on-change`, plan 14) run through `/bin/sh -c` only because the user wrote them as shell text.
- Hooks, prompt snippets and completion files are written only inside the project, its git directory or the
  standard user completion path, never into rc files.
- Supply chain: signed releases, provenance and SBOM (plan 12).

## 14. CLI gaps found

| Gap                               | Needed by                | State              |
|-----------------------------------|--------------------------|--------------------|
| Positional `PATH ...` for `check` | pre-commit, editors      | implemented        |
| `--changed-only :staged`          | git hooks                | implemented        |
| `--stdin` and `--stdin-filename`  | editors, LSP             | implemented        |
| `--max-annotations <n>`           | GitHub caps              | implemented        |
| `--color always\|never\|auto`     | CI logs that render ANSI | proposed (plan 02) |
| `--log-dir`, `--log-file`         | CI artifact collection   | proposed (plan 02) |
| `--write-baseline`                | onboarding in CI         | proposed (plan 06) |

## 15. Decisions

| ID       | Topic                 | Decision                                                                                                               | Status      |
|----------|-----------------------|------------------------------------------------------------------------------------------------------------------------|-------------|
| `INT-01` | Git access            | `git` subprocess with strict argument handling                                                                         | implemented |
| `INT-02` | GitHub Actions        | Composite action in this repository and docs; no Docker image                                                          | implemented |
| `INT-03` | pre-commit            | Ship `.pre-commit-hooks.yaml`, fix hook on the manual stage                                                            | implemented |
| `INT-04` | Editors               | Output formats and `--stdin` first; LSP later                                                                          | partial     |
| `INT-05` | Epitech               | Parity tests; compatible output after spike S4                                                                         | proposed    |
| `INT-06` | CI trust model        | Explicit documented model (section 13, `docs/integrations/ci-trust.md`)                                                | implemented |
| `INT-07` | Other CI systems      | Generic formats and docs; formats added on demand                                                                      | implemented |
| `INT-08` | Desktop notifications | `notify-send`, `gdbus` fallback, 2 s rate limit, urgency from the result change                                        | implemented |
| `INT-09` | Shell prompt          | Status file `.JCCS/status` read by builtin-only snippets; no rc edits                                                  | implemented |
| `INT-10` | Hooks from init       | `init --hooks git\|pre-commit`, backup and `--force` for a different hook, text append for YAML                        | implemented |
| `INT-11` | Docker image          | No image                                                                                                               | rejected    |
| `INT-12` | LSP server            | `jccs lsp` subcommand                                                                                                  | deferred    |
| `INT-13` | Limits in CI          | `jccs: limits:` stderr line under `--ci`, job summary line, step output `limits`                                       | implemented |
| `INT-14` | Addons in CI          | Installed by the job with the plan 18 install command; `--no-addons` for vanilla-only jobs; pre-commit hooks unchanged | partial     |
| `INT-15` | Action input `addons` | Space-separated addon distributions injected after installing JCCS                                                     | proposed    |

## 16. Risks

| Risk                                             | Mitigation                                                   |
|--------------------------------------------------|--------------------------------------------------------------|
| Official checker details differ from assumptions | Spike S4 before any compatible output                        |
| Provider limits (annotations, SARIF size)        | Caps, summaries, artifacts as fallback                       |
| Hook slowness annoys users                       | `--changed-only :staged`; cache (see limits)                 |
| Untrusted PR weakens the gate through config     | Protected config guidance, `epitech` preset policy           |
| Many integrations to maintain                    | Keep them thin; contract tests; formats through the registry |
| Notification spam during a burst of saves        | Debounce (plan 14), `--notify-on change`, 2 s rate limit     |
| Prompt slows the shell                           | Builtins only, one file read, no subprocess                  |
| Installed hook overwrites a user hook            | Exit 4 without `--force`; backup with `--force`; `--dry-run` |

## 17. Invariants and limits

INVARIANT: external programs run with an argument list and a timeout, never `shell=True` (`git/repository.py:run_git`).
INVARIANT: refs pass through `rev-parse --verify --end-of-options` (`integrations/git/repository.py:verify_ref`).
INVARIANT: action inputs are passed through environment variables, never interpolated into scripts (`action.yml`).
INVARIANT: JCCS never edits shell rc files; it prints the line or snippet to add.
INVARIANT: prompt snippets use shell builtins only and never write.
INVARIANT: the status file holds counts, score, state, time and scope only; never paths or source text.
INVARIANT: a missing notification backend or a failed status write never changes the verdict of `check`.
INVARIANT: CI runs no addon code that the job did not install itself (ADD-04).
LIMIT:     `--changed-only :staged` analyses the working-tree content of the staged files, not the staged blobs.
LIMIT:     hooks run `jccs check --ci`, which turns the cache off unless `--cache` is given (plan 09, PERF-10);
           the hooks installed by `init` pass `--cache .JCCS/cache`.
LIMIT:     the action installs from PyPI; it works only for published versions.
LIMIT:     the prompt marks a status older than 1 hour with `~`; it does not compare with source modification times.
LIMIT:     notifications need a D-Bus session; over SSH without one, `watch` warns once and continues.
TODO:      notification title and body are passed without escaping `&`, `<`, `>` (section 8,
           `integrations/notify/notifier.py:notification_command`).
TODO:      no CI page shows a job that installs an addon; only `docs/guides/addons.md` says CI needs it (INT-14).
TODO:      the starship snippet and the `[prompt] symbols` key (section 9.2, WATCH-13, CFG-17).
TODO:      spike S4: official checker invocation, output and licence (INT-05).
TODO:      the language server half of INT-04 waits for `jccs lsp`, deferred (INT-12).
TODO:      git behaviours as test cases: shallow clone, renames, submodules, detached HEAD (plan 11).

## 18. Open questions

1. Is there interest from Epitech staff in an official integration, or is this a community tool only?
2. Which editors do target users use most (VS Code, Vim or Neovim, Emacs, CLion)? This orders the LSP work.
