# 02 — CLI Specification

|                     |                                  |
|---------------------|----------------------------------|
| **Status**          | Draft v0.1 — proposal for review |
| **Date**            | 2026-11-30                       |
| **Depends on**      | 01 Core architecture             |
| **Feeds**           | 03, 05, 07, 08, 10, 12           |
| **Decision prefix** | `CLI-`                           |

## 1. Purpose and scope

Roadmap definition: *define all commands, flags, argument types, defaults, combinations, conflicts and exit codes.*

`resources/flags.md` is the **inventory** (names, short/long forms, one-line descriptions). This plan adds what the inventory lacks: value types, defaults, environment variables, repeatability, combination rules, conflicts, exit codes, the stdout/stderr contract, and an audit of the inventory itself (section 9).

## 2. Grammar and conventions

```
jccs [GLOBAL FLAGS] <subcommand> [SUBCOMMAND FLAGS] [PATH ...]
jccs [-h | --help | -v | --version | ...]          # no subcommand
```

- Flags are POSIX-style: `-x`, `--long`, `--long=value`, `--long value`; `--` ends flag parsing.
- Short flags may be bundled when they take no value (`-sV` is rejected anyway because of conflict rules; bundling is for future flags).
- Value types: `path`, `dir`, `glob`, `int`, `float`, `enum`, `ref` (git ref), `selector` (rule selector), `seconds`.
- **Exit code is determined by the *source* of the fault:** CLI syntax/values -> 2; content of config or rule files -> 3; environment (filesystem, git, network, missing dependency) -> 4.
- Environment variables: every non-destructive flag may be set with `JCCS_<LONG_NAME_UPPER>`; precedence is CLI > env > config (plan 05). Standard variables `NO_COLOR`, `FORCE_COLOR` and `CI` are honoured for colour/progress behaviour only. Destructive or side-effecting flags (`--fix`, `--create`, `--delete`, `--import`, `--rollback`, `--yes`) are **never** settable by environment.

## 3. Global surface (no subcommand)

| Flag              | Type              | Behaviour                                                        |
|-------------------|-------------------|------------------------------------------------------------------|
| `-h`              | —                 | Short usage on stdout, exit 0                                    |
| `--help`          | —                 | Full help on stdout, exit 0                                      |
| `-v`, `--version` | —                 | `jccs <version>` first line, then author line, exit 0            |
| `--no-color`      | —                 | Accepted before the subcommand; inherited by all subcommands     |
| `--completion`    | `bash\|zsh\|fish` | Script on stdout, exit 0                                         |
| `--paths`         | —                 | Resolved config/rule/cache/log directories, one per line, exit 0 |

Rules:

- `jccs` with no arguments prints short usage to **stderr** and exits **2** (no implicit default subcommand; CI must be explicit).
- Per-subcommand `-h` = short usage, `--help` = full help, mirroring the global convention. `check -v` fails with the hint *"did you mean -V (--verbose)?"*.
- Unknown subcommand/flag -> exit 2 with a "did you mean" suggestion (edit distance <= 2).

## 4. `check`

Positional arguments: `[PATH ...]` — files or directories to scan (default: `--root`). *(Candidate; see section 9.)*

| Flag(s)            | Value type                              | Default                                    | Env var                     | Repeatable | Notes                                                                                             |
|--------------------|-----------------------------------------|--------------------------------------------|-----------------------------|------------|---------------------------------------------------------------------------------------------------|
| `-r`, `--root`     | dir                                     | `.`                                        | `JCCS_ROOT`                 | no         | Must exist, else exit 4                                                                           |
| `-e`, `--exclude`  | glob                                    | from config                                | —                           | yes        | Applied after include; gitignore-style globs                                                      |
| `-R`, `--only`     | selector                                | all enabled rules                          | —                           | yes        | Replaces the enabled set for this run; explicit selection beats `enabled = false`                 |
| `-S`, `--override` | `cat rule arg value`                    | —                                          | —                           | yes        | Highest precedence; value coerced by the rule's argument type                                     |
| `-s`, `--silent`   | flag                                    | off                                        | —                           | no         | Console level 1: rule summaries                                                                   |
| `--super-silent`   | flag                                    | off                                        | —                           | no         | Level 2: final result only                                                                        |
| `--extreme-silent` | flag                                    | off                                        | —                           | no         | Level 3: no console output                                                                        |
| `-V`, `--verbose`  | flag                                    | off                                        | —                           | no         | Debug output on stderr                                                                            |
| `--super-verbose`  | flag                                    | off                                        | —                           | no         | Full trace incl. rule timings on stderr                                                           |
| `-j`, `--json-log` | flag                                    | off                                        | `JCCS_JSON_LOG`             | no         | Log file format JSON instead of JAR-LOG                                                           |
| `--no-log`         | flag                                    | off                                        | `JCCS_NO_LOG`               | no         | No log file                                                                                       |
| `--show-log`       | flag                                    | off                                        | —                           | no         | Print log at exit (stderr)                                                                        |
| `-c`, `--config`   | path (file or dir)                      | discovery                                  | `JCCS_CONFIG`               | no         | Replaces discovery; built-in defaults still apply underneath                                      |
| `-f`, `--format`   | enum `text\|json\|junit\|sarif\|github` | `text`                                     | `JCCS_FORMAT`               | no         | What goes to stdout or `--output`                                                                 |
| `-o`, `--output`   | path or `-`                             | stdout                                     | `JCCS_OUTPUT`               | no         | Atomic write; `-` = stdout                                                                        |
| `--report`         | `[FORMAT:]PATH`                         | none                                       | —                           | yes        | Extra artifacts; format inferred from extension (`.json`, `.sarif`, `.xml`, `.html`) when omitted |
| `--no-color`       | flag                                    | auto (tty)                                 | `NO_COLOR`, `JCCS_NO_COLOR` | no         |                                                                                                   |
| `--ci`             | flag                                    | off                                        | `JCCS_CI`                   | no         | Bundle, see below                                                                                 |
| `--fail-on`        | enum `info\|minor\|major\|fatal`        | `minor`                                    | `JCCS_FAIL_ON`              | no         | Minimum severity that counts as a failure                                                         |
| `--min-severity`   | enum `info\|minor\|major\|fatal`        | `minor`                                    | —                           | no         | Lowest severity shown in the output and reports; never hides a counted diagnostic (CLI-15)        |
| `--max-errors`     | int >= 0                                | `0`                                        | `JCCS_MAX_ERRORS`           | no         | Failure only if counted diagnostics **exceed** N                                                  |
| `--changed-only`   | ref                                     | —                                          | —                           | no         | Files changed vs `<ref>...HEAD` plus working-tree changes                                         |
| `--baseline`       | path                                    | none                                       | `JCCS_BASELINE`             | no         | Missing/invalid file -> exit 3                                                                    |
| `--summary-only`   | flag                                    | off                                        | —                           | no         | Report contains totals only (all formats)                                                         |
| `--strict`         | flag                                    | off                                        | `JCCS_STRICT`               | no         | Alias of `--fail-on info`                                                                         |
| `--include`        | glob                                    | languages from config (`**/*.c`, `**/*.h`) | —                           | yes        |                                                                                                   |
| `-p`, `--parallel` | int >= 1 or `auto`                      | `auto`                                     | `JCCS_PARALLEL`             | no         | `1` = in-process, no workers                                                                      |
| `--timeout`        | seconds > 0                             | none                                       | `JCCS_TIMEOUT`              | no         | Whole-run deadline; exit 5 with partial report                                                    |
| `--cache`          | path                                    | `.jccs/cache/` when caching is on          | `JCCS_CACHE`                | no         |                                                                                                   |
| `--no-cache`       | flag                                    | off                                        | `JCCS_NO_CACHE`             | no         |                                                                                                   |
| `--stdin-filelist` | flag                                    | off                                        | —                           | no         | Newline-separated paths on stdin                                                                  |
| `--exit-zero`      | flag                                    | off                                        | `JCCS_EXIT_ZERO`            | no         | Masks **only** exit 84                                                                            |
| `--fix`            | flag                                    | off                                        | never                       | no         | Apply safe fixes (plan 07)                                                                        |
| `--diff`           | flag                                    | off                                        | never                       | no         | Requires `--fix`; print unified diff, write nothing                                               |
| `--no-backup`      | flag                                    | off                                        | never                       | no         | Requires `--fix`, conflicts with `--diff`; no fix journal (plan 07, section 9)                    |
| `--rollback`       | `ID\|latest`                            | none                                       | never                       | no         | Restore a fix journal; conflicts with `--fix`/`--diff`; exit 4 when a file edited since is kept   |

### 4.1 Combination and conflict rules

| ID  | Rule                                                                  | Result                                           |
|-----|-----------------------------------------------------------------------|--------------------------------------------------|
| K1  | `-s`, `--super-silent`, `--extreme-silent` are mutually exclusive     | exit 2                                           |
| K2  | Any silent flag together with `-V`/`--super-verbose`                  | exit 2                                           |
| K3  | `--extreme-silent` with a non-`text` `--format` and no `--output`     | exit 2 ("nothing would be printed")              |
| K4  | `--no-log` with `--json-log` or `--show-log`                          | exit 2                                           |
| K5  | `--cache` with `--no-cache`                                           | exit 2                                           |
| K6  | `--changed-only` with `--stdin-filelist`                              | exit 2; positional `PATH`s intersect with either |
| K7  | `--diff` without `--fix`                                              | exit 2                                           |
| K8  | `--strict` together with a different `--fail-on`                      | exit 2 (same value is accepted)                  |
| K9  | `--output` path equals a `--report` path                              | exit 2                                           |
| K10 | `--timeout <= 0`, `--max-errors < 0`, `--parallel < 1`                | exit 2                                           |
| K11 | `--only` selector matches no rule                                     | exit 2                                           |
| K12 | Zero active rules after config + `--only`                             | exit 3 ("no active rules")                       |
| K13 | `--override` on a disabled rule that is not selected                  | allowed; warning on stderr                       |
| K14 | `--exit-zero` with `--max-errors`                                     | allowed; `--exit-zero` wins for exit 84 only     |
| K15 | `--root` / `--changed-only` ref / `--stdin-filelist` input unreadable | exit 4                                           |

### 4.2 `--ci` bundle

`--ci` is shorthand for: no colour, no progress/spinner, no prompts, sorted deterministic output, and no wall-clock data in reports (plan 08). When `GITHUB_ACTIONS=true` and no `--format` is given, `--ci` selects `github`. Explicit flags override bundle members. `--ci` is **never inferred** from `CI=true` alone.

### 4.3 Outcome evaluation (normative)

After suppression and baseline filtering:

1. `counted` = number of diagnostics with severity >= threshold (`--fail-on`, or `info` for `--strict`).
2. Fail if `counted > max_errors`.
3. A failure maps to exit **84** unless `--exit-zero` (then 0).
4. Internal/IO/timeout/config errors always win over 84 and are never masked.
5. Display filter (after the outcome): diagnostics below `--min-severity` (default `minor`) are removed from the output
   and every report, unless they count toward failure or are internal `jccs/` diagnostics. The effective minimum is
   lowered to the threshold when the threshold is lower. The number removed is reported (`Hidden: N`, JSON
   `summary.hidden`); the exit code never changes.

## 5. `rule`

Exactly one **action** per invocation; with none, the default action is `--list` (read-only).

| Group     | Flags                                                                                                                                                                                                                                                                                                               | Constraints                                                                                         |
|-----------|---------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------|-----------------------------------------------------------------------------------------------------|
| Actions   | `-l/--list`, `-c/--create <category> <name>`, `--show <category> <rule>`, `-s/--set <category> <rule> <arg> <value>`, `--enable`, `--disable`, `--delete`, `--validate <path>`, `--reset`, `--duplicate <category> <rule> <new-name>`, `--export <category> <rule> <path>`, `--import <path>`, `--search <keyword>` | Mutually exclusive (exit 2)                                                                         |
| Modifiers | `--category <name>`, `--json`                                                                                                                                                                                                                                                                                       | `--category`: with `--list`/`--search`. `--json`: with `--list`, `--show`, `--search`, `--validate` |

- Mutating actions (`--create --set --enable --disable --delete --reset --duplicate --import`) write to a **scope** (project by default); see section 9 for the proposed `--scope`, `--force`, `--dry-run`.
- Built-in rules are immutable: `--delete`/`--reset` on one is exit 2 with the hint to use `--disable`.
- `--create` refuses to overwrite an existing file (exit 4) and prints the created path on stdout.
- `--validate` exit codes: 0 valid, 3 invalid (each problem as `file:line: message`).

## 6. `info`

- **Query flags** (mutually exclusive): `--version`, `--author`, `--contact`, `--build`, `--rules-count`, `--schema`, `--config-path`, `--check-env`, `--license`. **Modifiers:** `--json`, `--plain`.
- No flag: prints a short summary (version, author, contact, build, rule count).
- `info --version` prints the **bare version** only (script-friendly); global `-v` prints name + version + author.
- `--json` alone: full object. `--json` with a query flag: object with just that key.
- `--check-env`: exit 0 healthy, 4 on a missing/incompatible dependency (each check listed).
- Output carries `schema_version`; `--plain` forces uncoloured single-line records.
- **Implemented (2026-12-02).** `--plain` prints one `key=value` record per line (nested keys joined with dots). `--build` reads git when JCCS runs from its repository (commit, commit date, dirty), otherwise `sources/build_info.json` written by the release pipeline (`scripts/write_build_info.py`, source `pypi` or `github-release`), otherwise `unknown`; never the network. `--rules-count` counts the project catalog (built-in and custom rules). `--config-path` prints the same entries as `jccs --paths`. `--check-env` fails (exit 4) on the Python version, a pinned dependency or the built-in rule catalog; a missing git or an invalid project config only warns. The summary and `--json` never fail on an invalid project config (those keys are `null`).

## 7. `update` and `test`

**`update`**

- `--check`: read-only; exit 0 when up to date, **10** when an update is available (reserved range 10-19 for command-specific informational statuses).
- `--rollback` is exclusive with `--pin`, `--channel`, `--check`, `--notes`.
- `--pin <version>` installs exactly that version (persistence semantics: plan 12).
- Without `--yes` on a non-tty stdin: exit 2 ("cannot prompt") instead of hanging.
- Network failure, unsupported install method, or missing write permission: exit 4. No implicit `sudo`.

**`test`**

- `--list` is exclusive with any run option.
- `--filter <pattern>` uses glob matching on test ids; `--seed <n>` int; `--timeout <seconds>` is per test.
- Failing tests: exit 84. `--output` works with every `--format`.

## 8. Exit codes and output contract

| Code | Name             | Meaning                                                             |
|------|------------------|---------------------------------------------------------------------|
| 0    | OK               | Success; no counted findings                                        |
| 1    | INTERNAL         | Unexpected error (bug); never masked                                |
| 2    | USAGE            | Invalid CLI syntax/values/combination                               |
| 3    | CONFIG           | Invalid config, rule file, baseline, or unknown rule from config    |
| 4    | ENVIRONMENT      | Filesystem, git, network, or dependency problem                     |
| 5    | TIMEOUT          | `--timeout` exceeded (partial report written)                       |
| 10   | UPDATE_AVAILABLE | `update --check` only                                               |
| 84   | FINDINGS         | Style findings at/above threshold (`check`); failing tests (`test`) |
| 130  | INTERRUPTED      | SIGINT; partial results flushed                                     |

**stdout/stderr discipline (public contract)**

- **stdout** carries only the primary payload: the report (`check`), JSON/plain values (`info`, `rule --json`), generated scripts (`--completion`).
- **stderr** carries logs, progress, warnings, verbose output and error messages.
- Error messages: `jccs: error: <message>` plus an optional `hint:` line; machine code is available in JSON mode.
- Every machine-readable output includes `schema_version`.

## 9. Audit of `flags.md`: findings and candidate additions

### 9.1 Findings in the current inventory

| #   | Finding                                                                                                                             | Recommendation                                                                                     |
|-----|-------------------------------------------------------------------------------------------------------------------------------------|----------------------------------------------------------------------------------------------------|
| F1  | `-j` means `--json-log` here but `-j` conventionally means *jobs* (`make -j`, familiar to Epitech users)                            | Give `-j` to `--parallel` (or free it); keep `--json-log` long-only                                |
| F2  | Same letters mean different things across subcommands: `-s` (silent vs set), `-c` (config vs create)                                | Reserve one meaning per letter project-wide; make `rule --create` and `rule --set` long-only       |
| F3  | `-e <path> ...` and `--only <category> <rule> ...` are variadic; variadic flags swallow following positionals and pairs are fragile | `-e` = one value, repeatable; accept `category/rule` selectors (CLI-05)                            |
| F4  | `--summary-only` overlaps silent levels                                                                                             | Define: silent levels affect the **console**; `--summary-only` affects **report content** (CLI-14) |
| F5  | `--strict` says "treat warnings as errors" but no *warning* severity exists                                                         | Redefine as alias of `--fail-on info` (CLI-12)                                                     |
| F6  | Three "JSON" notions: `--json-log`, `--format json`, `--json`                                                                       | Keep, but document the distinction; optional rename `--json-log` -> `--log-format <jar\|json>`     |
| F7  | `--report <path>` is single-valued; CI often wants several artifacts at once                                                        | Repeatable `[FORMAT:]PATH` (CLI-07)                                                                |
| F8  | `--no-color` appears in global and `check`                                                                                          | Define as one inherited flag (CLI-02)                                                              |
| F9  | `rule --category` "scopes `--show`", but `--show` already takes `<category> <rule>`                                                 | Limit `--category` to `--list`/`--search`                                                          |
| F10 | `update --check` and `info --check-env` read like the `check` subcommand                                                            | Consider `--dry-run` (alias `--check`) and `--doctor`                                              |
| F11 | `--changed-only <ref>` cannot express "staged files" (needed by git hooks)                                                          | Allow the special value `:staged`                                                                  |
| F12 | `--version` exists in both global and `info`                                                                                        | Keep; semantics differ (section 6)                                                                 |

### 9.2 Candidate additions discovered while planning

| Candidate                                                       | Subcommand       | Needed by                                                                   | Priority                               |
|-----------------------------------------------------------------|------------------|-----------------------------------------------------------------------------|----------------------------------------|
| Positional `PATH ...`                                           | `check`          | pre-commit, editors, ergonomics (10)                                        | Must                                   |
| `--stdin` + `--stdin-filename <name>`                           | `check`          | unsaved-buffer linting (10)                                                 | Should                                 |
| `--write-baseline <path>`                                       | `check`          | creating baselines (06)                                                     | Must (baseline is unusable without it) |
| `--color auto\|always\|never`                                   | global           | CI logs that render ANSI without a tty (08); `--no-color` = `--color never` | Should                                 |
| `--unsafe-fixes`                                                | `check`          | fixing safety (07); `--no-backup` and `--rollback <ID\|latest>` shipped     | Should                                 |
| `--scope project\|user`                                         | `rule`           | where mutations are written (03, 05)                                        | Must                                   |
| `--force`                                                       | `rule`           | overwrite on `--create`/`--import`                                          | Should                                 |
| `--dry-run`                                                     | `rule`, `update` | safe previews                                                               | Should                                 |
| `--allow-plugins`                                               | `check`          | plugin rules (03); user-config-only alternative                             | Could                                  |
| `--log-dir` / `--log-file`                                      | `check`          | CI artifact collection (08)                                                 | Could                                  |
| `--max-annotations <n>`                                         | `check`          | GitHub annotation limits (08)                                               | Could                                  |
| New `config` subcommand (`init`, `show`, `validate`, `explain`) | —                | no way to create or inspect `.jccs.ini` today (05)                          | Should                                 |

## 10. Help, usage and completion

- One declarative spec per command (`subcommands/*/arguments.py`) feeds: argparse construction, `-h`/`--help`, shell completion (`bash`, `zsh`, `fish`), `resources/flags.md`, and a man page.
- A CI check regenerates `flags.md` and fails on diff (plan 11).
- Help is grouped (Project, Rules, Output, Logging, CI, Fixing) and shows environment variable names.
- Colour in help follows the same rules as output (plan 08), with an ASCII fallback when the stream encoding is not UTF-8.

## 11. Decisions register

| ID     | Decision                   | Options                                        | Recommendation                                                                        | Status   |
|--------|----------------------------|------------------------------------------------|---------------------------------------------------------------------------------------|----------|
| CLI-01 | Parser                     | `argparse` + spec layer / `click` / `typer`    | `argparse` + in-house spec layer (zero dependencies, full control of completion/help) | Proposed |
| CLI-02 | Global flag placement      | Before subcommand only / also after            | Before; `--no-color` and `--color` also accepted after                                | Proposed |
| CLI-03 | Default subcommand         | Implicit `check` / none                        | None; no-args prints usage, exit 2                                                    | Proposed |
| CLI-04 | Exit-code table            | Reuse 0/84/1 / extended table                  | Extended table (section 8), keeping 84 for findings                                   | Proposed |
| CLI-05 | Rule selector syntax       | Pair `cat rule` / qualified `cat/rule`         | Accept `cat/rule`, `cat/*`, and the two-token form                                    | Proposed |
| CLI-06 | Positional paths           | None / `PATH ...`                              | Add `PATH ...` to `check`                                                             | Proposed |
| CLI-07 | `--report` form            | Single path / repeatable `[FORMAT:]PATH`       | Repeatable                                                                            | Proposed |
| CLI-08 | Stream discipline          | Mixed / stdout payload, stderr everything else | The latter                                                                            | Proposed |
| CLI-09 | Environment mapping        | None / `JCCS_<LONG>`                           | `JCCS_<LONG>` for non-destructive flags only                                          | Proposed |
| CLI-10 | `rule` structure           | Action flags / nested verbs (`rule create`)    | Keep action flags (mutually exclusive); revisit if flags grow                         | Proposed |
| CLI-11 | `--exit-zero` scope        | Masks everything / only 84                     | Only 84                                                                               | Proposed |
| CLI-12 | `--strict` meaning         | Distinct concept / alias                       | Alias of `--fail-on info`                                                             | Proposed |
| CLI-13 | `-j` assignment            | `--json-log` / `--parallel`                    | `--parallel` (see F1)                                                                 | Proposed |
| CLI-14 | `--summary-only` vs silent | Merge / separate concerns                      | Separate: console vs report content                                                   | Proposed |
| CLI-15 | `--min-severity` (2.1.0)   | Before / after the outcome                     | Display filter after the outcome; counted ones always shown                           | Decided  |

## 12. Risks

| Risk                                                              | Mitigation                                                            |
|-------------------------------------------------------------------|-----------------------------------------------------------------------|
| Flag count (~60) overwhelms users                                 | Grouped help; `--ci` bundle; `check` works with zero flags            |
| Inventory and implementation drift                                | Spec-generated docs and golden `--help` tests                         |
| Exit-code semantics misread by CI authors                         | Single table in docs; `--exit-zero` limited to 84                     |
| argparse limitations (pairs, variadics, grouped mutual exclusion) | Validation layer after parsing; table-driven conflict tests (plan 11) |

## 13. Planning tasks and exit criteria

- [ ] Resolve F1-F12 and decide which candidates (9.2) enter v1; update `flags.md`.
- [ ] Freeze the `check` conflict matrix (K1-K15) and write one end-to-end test per row.
- [ ] Write the machine-readable spec format used by `arguments.py`.
- [ ] Define help layout and completion generation.
- [ ] Define environment-variable table as generated documentation.

**Exit criteria:** `flags.md` v2 approved; every flag has type, default, env var, conflicts; exit-code table approved by plans 08 and 10.

## 14. Open questions

1. Default `--fail-on`: `minor` (proposed) or `info` (any finding fails, as the legacy tool did)?
2. Should `--stdin-filelist` accept NUL-separated input (`-z`) for paths with newlines?
3. Should `--changed-only` also include untracked files by default?
4. Do we want a `jccs help <subcommand>` alias in addition to `--help`?
