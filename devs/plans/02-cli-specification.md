# 02: CLI specification

Code:    sources/constants.py, sources/cli/, sources/subcommands/
Plans:   01-core-architecture.md, 05-configuration-system.md, 08-output-and-reporting.md, 13-insights.md,
         18-addon-system.md, 21-extension-registries.md, flags.md
Checked: 2026-12-24
Status:  partial
Version: 2.0.0
Prefix:  CLI-

Every command, flag, value type, default, combination rule, conflict and exit code of `jccs`, including the 2.2.0
commands and the 3.0.0 addon surface.

## 1. Purpose and scope

`flags.md` is the inventory: names, short and long forms, one-line descriptions, release of each flag.
`flags-status.xit` tracks what is built. This plan adds what the inventory lacks: value types, defaults, config keys,
repeatability, combination and conflict rules, exit codes, the stdout and stderr contract, the interactions between
commands, and an audit of the flag names (section 21).

In scope: the command line of every command (`check`, `rule`, `info`, `update`, `test`, and the 2.2.0 commands
`watch`, `explain`, `stats`, `score`, `history`, `doctor`, `init`, `ui`, `prompt`, and the 3.0.0 command `addons`
with the addon flags of the other commands, section 24).

Out of scope: what the commands compute. Each 2.2.0 command has its own plan for its behaviour
(`13-insights.md`, `14-watch-and-shell.md`, `15-explanations.md`, `16-project-setup.md`, `17-terminal-ui.md`); this
plan fixes only their command-line surface. Configuration files are plan 05, report formats plan 08.

The flags of 2.0.0 and 2.1.0 are implemented as described here unless the row says otherwise. Sections 4.3, 4.5, 4.7 and
9 to 19 describe 2.2.0, sections 4.8 and 4.9 the `check` flags of 3.0.0 to 3.6.0, and section 24 the 3.0.0 addon
surface (plan 18); each row, rule and decision gives its own status.

## 2. Grammar and conventions

### 2.1 Grammar

```text
jccs [GLOBAL FLAGS] <command> [COMMAND FLAGS] [OPERAND ...]
jccs -h | --help | -v | --version | --completion <shell> | --paths | --restore <project> | --clean-backups <project|all>
jccs --clean | --clean-all
jccs [--clean] <command> ...
```

- Flags are POSIX style: `-x`, `--long`, `--long=value`, `--long value`. `--` ends flag parsing.
- Short switches MAY be bundled (`-sj`); a value MAY be attached to the last short flag (`-ojson.txt`).
- A variadic flag (`-e`, `-R`, `--include`) reads values until the next flag or `--`
  (sources/cli/parser.py:ArgumentParser).
- A repeatable flag accumulates its values (`RepeatPolicy.ACCUMULATE`); any other flag given twice is exit 2.
- The parser is in-house and reads the declarative spec of `sources/constants.py:ROOT_COMMAND` (CLI-01). Help,
  completion and the generated reference (`docs/reference/cli/`, `docs/reference/flags.md`) are built from the same
  spec.

### 2.2 Value types

| Type       | Converter                                                                               | Example                                          |
|------------|-----------------------------------------------------------------------------------------|--------------------------------------------------|
| `path`     | `sources/cli/converters.py:non_empty_path`                                              | `src/main.c`, `-`                                |
| `dir`      | `non_empty_path`                                                                        | `.JCCS/cache`                                    |
| `glob`     | `non_empty_str`                                                                         | `src/**/*.c`                                     |
| `int`      | `non_negative_int`, `positive_int`, `positive_int_or_auto` (`-p`)                       | `0`, `10`, `auto`                                |
| `seconds`  | `positive_float`; `watch_interval` (0.1 to 10), `watch_debounce` (0 to 5)               | `0.5`, `0` (`--debounce`)                        |
| `enum`     | the enum of `sources/enums.py`                                                          | `minor`                                          |
| `ref`      | `non_empty_str`                                                                         | `origin/main`, `:staged`                         |
| `category` | `non_empty_str` (`rule --create`, `--category`)                                         | `functions`                                      |
| `rule`     | `non_empty_str`: qualified rule ID or code (3.0.0)                                      | `jccs:epitech/functions/number_of_lines`, `C-F4` |
| `selector` | `non_empty_str`: qualified ID, group, code or code pattern, optional `:<check>` (3.0.0) | `jccs:epitech/functions/*`, `C-F*`               |
| `ruleset`  | `non_empty_str`: `[language=]set` (3.0.0)                                               | `linux`, `c=linux`                               |
| `code`     | `non_empty_str` (2.2.0)                                                                 | `C-F4`, `jccs/syntax-error`                      |
| `date`     | ISO date or duration (2.2.0)                                                            | `2026-11-01`, `7d`                               |

### 2.3 Exit code by source of fault

- A fault of the command line (syntax, value, combination) MUST exit 2.
- A fault in the content of a config file, rule file or baseline MUST exit 3.
- A fault of the environment (filesystem, git, network, missing dependency, unusable store) MUST exit 4.
- A missing terminal for a command that needs one (`--interactive`, `ui`, `history --forget`) is a usage fault: exit 2.
- The full table is section 20.

### 2.4 Environment variables

Implemented: `NO_COLOR`, `JCCS_NO_COLOR`, `FORCE_COLOR`, `TERM=dumb` (colour), `JCCS_DEBUG` (traceback on exit 1),
`GITHUB_ACTIONS` and the GitHub job files (`--ci`), and the update seams `JCCS_GITHUB_API_URL`, `JCCS_PYPI_URL`,
`JCCS_GITHUB_RAW_URL` (`docs/reference/environment-variables.md`).

Implemented in 2.2.0: `JCCS_GLOBAL_DIR` (location of `~/.JCCS-global`, plan 13), and `JCCS_EXIT`, `JCCS_COUNTED`,
`JCCS_NEW`, `JCCS_FIXED` set for the `watch --on-change` command (section 10).

Implemented in 3.0.0 (plan 18 §7.4): `JCCS_DISABLE_ADDONS=1` (same as `--no-addons` for every command) and
`JCCS_ADDON_PATH` (`:`-separated source directories of addons in development). Neither maps to a flag of the CLI-09
scheme: `--no-addons` is the only flag form, and `JCCS_ADDON_PATH` has none (CLI-35).

Proposed (CLI-09, not implemented): every non-destructive flag settable as `JCCS_<LONG_NAME_UPPER>` with precedence
CLI > environment > config. Destructive or side-effecting flags (`--fix`, `--rollback`, `--yes`, `rule --create`,
`--delete`, `--import`, `init`, `history --forget`, `doctor --fix`) MUST NOT be settable by environment. The `Env`
columns below list the proposed names; none of them is read today.

### 2.5 Stream discipline

- stdout carries only the primary payload: the report (`check`), JSON or plain values (`info`, `rule --json`, every
  `--json`), generated scripts (`--completion`, `prompt --shell`).
- stderr carries logs, progress, notices, warnings, verbose output and error messages.
- Error messages: `jccs: error: <message>` and an optional `hint: <text>` line (`sources/errors/`).
- Every machine-readable output carries `schema_version`.

## 3. Global surface

| Flag              | Type                   | Behaviour                                                                 |
|-------------------|------------------------|---------------------------------------------------------------------------|
| `-h`              | -                      | Short usage on stdout, exit 0; inherited by every command                 |
| `--help`          | -                      | Full help on stdout, exit 0; inherited by every command                   |
| `-v`, `--version` | -                      | `jccs <version>` and the author line, exit 0                              |
| `--no-color`      | -                      | No ANSI colour; inherited: accepted before or after the command           |
| `--completion`    | enum `bash\|zsh\|fish` | Completion script on stdout, exit 0                                       |
| `--paths`         | -                      | Resolved project, config, rule, cache, log directories, exit 0            |
| `--clean`         | -                      | Remove the generated files of `.JCCS`; inherited (plan 05, 10.1)          |
| `--clean-all`     | -                      | Back up then remove `.JCCS` after a question; alone, not inherited        |
| `--restore`       | `<project>`            | Copy the latest `--clean-all` backup into `.JCCS`, exit 0                 |
| `--clean-backups` | `<project\|all>`       | Delete the `--clean-all` backups of a project or of all, after a question |
| `--no-addons`     | -                      | Load no addon for this run (3.0.0, section 24.1); inherited               |

Rules:

- `-h`, `--help`, `-v`, `--completion`, `--paths` are mutually exclusive (`GLOBAL_EXCLUSIVE_GROUPS`), exit 2.
- `jccs` with no command prints `Missing subcommand.` and the usage hint on stderr and exits 2 (CLI-03).
- An unknown command or flag exits 2 with a `Did you mean` hint. `check -v` hints `-V`.
- `--paths` exits 3 when the project config is invalid.
- `--restore` and `--clean-backups` join the exclusive group; they never run with a command (exit 2). `--clean` and
  `--clean-all` conflict with each other and with every action flag. `--clean` before or after a command cleans
  first, then the command runs. `--clean-all` never runs with a command (3.0.0: exit 2 before it, unknown flag after
  it), needs a terminal (exit 2); a "no" stops the run (exit 0); file errors exit 4.

## 4. Command check

### 4.1 Synopsis

```text
jccs check [FLAGS] [PATH ...]
```

`PATH ...`: files or directories to report on (default: the whole project under `--root`). The whole project is still
loaded as context.

### 4.2 Flags in 2.0.0 and 2.1.0

| Flag(s)             | Value type                              | Default                                                    | Config key (`[jccs]`) | Env (proposed)    | Repeatable | Status      | Notes                                                                                                   |
|---------------------|-----------------------------------------|------------------------------------------------------------|-----------------------|-------------------|------------|-------------|---------------------------------------------------------------------------------------------------------|
| `-r`, `--root`      | dir                                     | `.`                                                        | -                     | `JCCS_ROOT`       | no         | implemented | Must exist, else exit 4; the project root is discovered from it                                         |
| `-e`, `--exclude`   | path or glob, variadic                  | none                                                       | `exclude`             | -                 | yes        | implemented | Removes files from the project entirely                                                                 |
| `-R`, `--only`      | selectors, variadic                     | all enabled rules                                          | -                     | -                 | yes        | implemented | Qualified IDs, groups, codes, code patterns (SET-04); replaces the enabled set; unknown selector exit 3 |
| `-S`, `--override`  | `<rule> <arg> <value>`                  | none                                                       | -                     | -                 | yes        | implemented | Highest precedence; rule is a qualified ID or code; value coerced by the argument type                  |
| `-s`, `--silent`    | -                                       | off                                                        | -                     | -                 | no         | implemented | Console level 1: rule summaries                                                                         |
| `--super-silent`    | -                                       | off                                                        | -                     | -                 | no         | implemented | Console level 2: final result only                                                                      |
| `--extreme-silent`  | -                                       | off                                                        | -                     | -                 | no         | implemented | Console level 3: nothing on the console                                                                 |
| `-V`, `--verbose`   | -                                       | off                                                        | -                     | -                 | no         | implemented | Debug trace on stderr                                                                                   |
| `--super-verbose`   | -                                       | off                                                        | -                     | -                 | no         | implemented | Full trace with timings on stderr                                                                       |
| `-j`, `--json-log`  | -                                       | off                                                        | -                     | `JCCS_JSON_LOG`   | no         | implemented | Log file in JSON instead of JAR-LOG                                                                     |
| `--no-log`          | -                                       | off                                                        | -                     | `JCCS_NO_LOG`     | no         | implemented | No log file                                                                                             |
| `--show-log`        | -                                       | off                                                        | -                     | -                 | no         | implemented | Prints the log at exit (stderr)                                                                         |
| `-c`, `--config`    | path (file or dir)                      | discovery                                                  | -                     | `JCCS_CONFIG`     | no         | implemented | Replaces discovery; built-in defaults still apply underneath                                            |
| `-f`, `--format`    | enum `text\|json\|junit\|sarif\|github` | `text` (`github` under `--ci` in GitHub Actions)           | -                     | `JCCS_FORMAT`     | no         | implemented | Format written to stdout or `--output`                                                                  |
| `-o`, `--output`    | path or `-`                             | stdout                                                     | -                     | `JCCS_OUTPUT`     | no         | implemented | Atomic write; `-` = stdout                                                                              |
| `--report`          | `[FORMAT:]PATH`                         | none                                                       | -                     | -                 | yes        | implemented | Extra artifact; without FORMAT the extension decides (`.txt .json .xml .sarif .html`)                   |
| `--no-color`        | -                                       | auto (TTY)                                                 | -                     | `NO_COLOR`        | no         | implemented | Inherited global flag                                                                                   |
| `--ci`              | -                                       | off                                                        | -                     | `JCCS_CI`         | no         | implemented | Bundle, section 4.6                                                                                     |
| `--fail-on`         | enum `info\|minor\|major\|fatal`        | `minor`                                                    | `fail_on`             | `JCCS_FAIL_ON`    | no         | implemented | Lowest severity that counts toward failure                                                              |
| `--min-severity`    | enum `info\|minor\|major\|fatal`        | `minor`                                                    | -                     | -                 | no         | implemented | 2.1.0; display filter after the outcome (CLI-15)                                                        |
| `--max-errors`      | int >= 0                                | `0`                                                        | `max_errors`          | `JCCS_MAX_ERRORS` | no         | implemented | Fails only when counted findings exceed N                                                               |
| `--changed-only`    | ref or `:staged`                        | none                                                       | -                     | -                 | no         | implemented | Reports on files changed since `<ref>`, or on the index                                                 |
| `--baseline`        | path                                    | none                                                       | -                     | `JCCS_BASELINE`   | no         | accepted    | Refused (exit 2) until baselines exist (plan 06); then missing or invalid file exit 3                   |
| `--summary-only`    | -                                       | off                                                        | -                     | -                 | no         | implemented | Report content: totals only, every format (CLI-14)                                                      |
| `--strict`          | -                                       | off                                                        | `strict_heuristics`   | `JCCS_STRICT`     | no         | implemented | `--fail-on info` plus heuristic review items counted (CLI-12)                                           |
| `--include`         | glob, variadic                          | config, else every file of a checked language              | `include`             | -                 | yes        | implemented | Only matching files are analysed; every file stays in the context                                       |
| `-p`, `--parallel`  | int >= 1 or `auto`                      | `auto` (one worker per usable CPU, serial for a small run) | -                     | `JCCS_PARALLEL`   | no         | implemented | 3.3.0: worker processes, `1` runs in one process (plan 26)                                              |
| `--timeout`         | seconds > 0                             | none                                                       | -                     | `JCCS_TIMEOUT`    | no         | implemented | 3.6.0: whole-run budget, files left reported, exit 5; not with `--fix`, `--rollback` (K39)              |
| `--cache`           | dir                                     | `cache_dir` (`.JCCS/cache`)                                | `cache`, `cache_dir`  | `JCCS_CACHE`      | no         | implemented | 2.1.0; relative to the current directory; turns the cache on under `--ci`                               |
| `--no-cache`        | -                                       | off                                                        | `cache = false`       | `JCCS_NO_CACHE`   | no         | implemented | 2.1.0; no cache read or write                                                                           |
| `--stdin-filelist`  | -                                       | off                                                        | -                     | -                 | no         | implemented | Newline-separated paths on stdin; empty list exit 2                                                     |
| `--null`            | -                                       | off                                                        | -                     | -                 | no         | implemented | With `--stdin-filelist`: NUL-separated paths                                                            |
| `--stdin`           | -                                       | off                                                        | -                     | -                 | no         | implemented | Analyses one buffer read from stdin                                                                     |
| `--stdin-filename`  | path                                    | none                                                       | -                     | -                 | no         | implemented | Name of the `--stdin` buffer (file kind, rules, reported path)                                          |
| `--max-annotations` | int >= 0                                | unlimited                                                  | -                     | -                 | no         | implemented | `github` format only: at most N annotations, most severe first                                          |
| `--exit-zero`       | -                                       | off                                                        | -                     | `JCCS_EXIT_ZERO`  | no         | implemented | Masks exit 84 only (CLI-11)                                                                             |
| `--fix`             | -                                       | off                                                        | -                     | never             | no         | implemented | Applies the safe fixes (plan 07)                                                                        |
| `--diff`            | -                                       | off                                                        | -                     | never             | no         | implemented | With `--fix`: unified diff on stdout, writes nothing                                                    |
| `--no-backup`       | -                                       | off                                                        | -                     | never             | no         | implemented | With `--fix`: no fix journal                                                                            |
| `--rollback`        | `ID` or `latest`                        | none                                                       | -                     | never             | no         | implemented | Restores a fix journal; files edited since are kept and the run exits 4                                 |

### 4.3 Flags added in 2.2.0

| Flag(s)               | Value type                  | Default | Config key (`[jccs]`)      | Repeatable | Status      | Notes                                                              |
|-----------------------|-----------------------------|---------|----------------------------|------------|-------------|--------------------------------------------------------------------|
| `--explain`           | -                           | off     | `explain` (bool)           | no         | implemented | Adds `why:` and `see:` lines under each shown diagnostic (plan 15) |
| `--since-last`        | -                           | off     | -                          | no         | implemented | Shows only diagnostics new since the last full run (plan 13)       |
| `--group-by`          | enum `file\|rule\|severity` | `file`  | `group_by`                 | no         | implemented | Text renderer layout (plan 08)                                     |
| `--top`               | int >= 1                    | all     | -                          | no         | implemented | Keeps the N largest groups of `--group-by` (text renderer)         |
| `-i`, `--interactive` | -                           | off     | -                          | no         | implemented | With `--fix`: asks before each safe fix (plan 07)                  |
| `--no-history`        | -                           | off     | `history` (bool, inverted) | no         | implemented | Does not record this run (plan 13)                                 |

Semantics, normative for every plan:

- `--explain`: the text renderer prints under each shown diagnostic one dim line `why: <lead of the rationale>` and
  one line `see: jccs explain <code>`. JSON adds `diagnostics[].explanation` (`{rationale, advice, doc}`). SARIF
  fills `rule.help.markdown` from the rationale, the advice and the `jccs explain` hint. html adds a collapsed "Why
  this matters" panel per diagnostic. junit and github ignore it silently. Built: every part, the project key
  `[jccs] explain` and K21 (plan 15, EXP-12).
- `--since-last`: display filter that keeps the diagnostics whose fingerprint is not in the last `full` run of the
  project (`~/.JCCS-global/projects-3/<id>.json`). The summary adds `New: N  Fixed: M`; fixed counts the fingerprints of
  the last run that no longer appear among the analysed files. JSON: `summary.since_last = {reference_run, new,
  fixed}`, `diagnostics` holds the new ones only, and the JSON totals count the shown diagnostics only. Without a
  previous full run, a notice goes to stderr (`no previous run: every finding is new`) and every diagnostic is new.
  Built (2.2.0): `sources/insights/since_last.py:compare_since_last`; the reference is read before the analysis;
  html adds a `New: N  Fixed: M` paragraph, the other formats hold the new diagnostics only; a reference made with
  another selection gives a second notice on stderr.
- `--group-by`: `file` is the 2.1.0 layout; `rule` prints one block per rule (header `C-F4 functions/number_of_lines
  (12)`, lines `path:line:col message`); `severity` prints the blocks fatal, major, minor, info. Applies to stdout text
  and `--report text:`. Built (2.2.0), with the `[jccs] group_by` key; review items keep their own `To review`
  part.
- `--top N`: keeps the N largest groups (counted findings, then review items, then name) and prints
  `... K more <groups> hidden (--top N)`. The summary still counts every diagnostic. Built (2.2.0).
- `-i`, `--interactive`: for each safe fix, per file in file order, shows the hunk and asks
  `Apply? [y]es [n]o [a]ll in file [A]ll [q]uit [?]help`. The fix transaction and its journal hold the accepted edits
  only. `q` keeps the edits accepted so far and skips the rest. Ctrl-C writes nothing for the current file, keeps the
  earlier files, exits 130. Built (2.2.0): the questions and the hunks go to stderr; the accepted files are written
  together when the session ends (plan 07 §12).
- `--no-history`: the run is not recorded (section 19.3).

### 4.4 Combination and conflict rules in 2.0.0 and 2.1.0

| ID  | Rule                                                                                                 | Result                                         | Status      |
|-----|------------------------------------------------------------------------------------------------------|------------------------------------------------|-------------|
| K1  | `-s`, `--super-silent`, `--extreme-silent` together                                                  | exit 2                                         | implemented |
| K2  | A silent flag with `-V` or `--super-verbose`, or `-V` with `--super-verbose`                         | exit 2 (one exclusive group of five flags)     | implemented |
| K3  | `--extreme-silent` with a non-`text` `--format` and no `--output`                                    | exit 2 (`Nothing would be printed`)            | implemented |
| K4  | `--no-log` with `--json-log` or `--show-log`                                                         | exit 2                                         | implemented |
| K5  | `--cache` with `--no-cache`                                                                          | exit 2                                         | implemented |
| K6  | `--changed-only` with `--stdin-filelist`                                                             | exit 2; positional PATHs intersect with either | implemented |
| K7  | `--diff` without `--fix`                                                                             | exit 2                                         | implemented |
| K8  | `--strict` with a `--fail-on` other than `info`                                                      | exit 2 (`--fail-on info` is accepted)          | implemented |
| K9  | `--output` and a `--report` (or two `--report`) on the same destination                              | exit 2                                         | implemented |
| K10 | `--max-errors < 0`, `--max-annotations < 0`, `--parallel < 1`, `--timeout <= 0`                      | exit 2                                         | implemented |
| K11 | `--only` selector matches no rule                                                                    | exit 3 (`Unknown rule selector`)               | implemented |
| K12 | Zero active rules after config and `--only`                                                          | exit 3 (`No active rule.`)                     | implemented |
| K13 | `--override` on a disabled rule that is not selected                                                 | allowed; warning on stderr                     | accepted    |
| K14 | `--exit-zero` with `--max-errors`                                                                    | allowed; `--exit-zero` masks exit 84 only      | implemented |
| K15 | `--root`, `--changed-only` ref or `--stdin-filelist` input unreadable                                | exit 4                                         | implemented |
| K31 | `--baseline` given (`--parallel` works since 3.3.0, `--timeout` since 3.6.0)                         | exit 2 (`not available yet`)                   | implemented |
| K32 | `--diff` with a non-`text` `--format`                                                                | exit 2; use `--report FORMAT:PATH`             | implemented |
| K33 | `--no-backup` without `--fix`, or with `--diff`                                                      | exit 2                                         | implemented |
| K34 | `--rollback` with `--fix` or `--diff`                                                                | exit 2                                         | implemented |
| K35 | `--null` without `--stdin-filelist`                                                                  | exit 2                                         | implemented |
| K36 | `--stdin` without `--stdin-filename` (and the reverse), or with `--stdin-filelist`, `--changed-only` | exit 2                                         | implemented |
| K37 | `--stdin` with positional PATHs, or with `--fix` without `--diff`                                    | exit 2                                         | implemented |
| K38 | `--stdin-filelist` reads no path                                                                     | exit 2                                         | implemented |

K11 was planned as exit 2; the code reports the selector through the config resolution (exit 3). This plan keeps
exit 3 because the same selector syntax in `[rules]` is a config error. K31 to K38 record rules the code enforced
without an ID; K16 to K30 are the 2.2.0 rules of section 4.5, K39 to K43 the 3.x rules of section 4.9.

### 4.5 Combination and conflict rules added in 2.2.0

| ID  | Rule                                                                                             | Result                                                                 | Status      |
|-----|--------------------------------------------------------------------------------------------------|------------------------------------------------------------------------|-------------|
| K16 | `--interactive` without `--fix`                                                                  | exit 2                                                                 | implemented |
| K17 | `--interactive` with `--diff`, `--ci`, `--stdin`, `--stdin-filelist`, `--rollback`               | exit 2                                                                 | implemented |
| K18 | `--interactive` with `--super-silent` or `--extreme-silent`                                      | exit 2                                                                 | implemented |
| K19 | `--interactive` without a TTY on stdin and stdout                                                | exit 2 (`--interactive needs a terminal`), checked at run time         | implemented |
| K20 | `--group-by` or `--top` on the command line with a non-`text` `-f` and no text `--report`        | exit 2 (`--group-by only changes the text format`)                     | implemented |
| K21 | `--group-by`, `--top` or `--explain` with `--summary-only`, `--super-silent`, `--extreme-silent` | exit 2 (nothing to group or explain)                                   | implemented |
| K22 | `--since-last` with `--stdin`, `--diff`, `--rollback`                                            | exit 2                                                                 | implemented |
| K23 | `--since-last` with `--no-history`                                                               | allowed: reads the last run, does not record this one                  | implemented |
| K24 | `--since-last` with `--baseline`                                                                 | allowed: baseline filters first, then since-last                       | accepted    |
| K25 | `--since-last` with `--min-severity`                                                             | allowed: min-severity first; New and Fixed count shown severities only | implemented |
| K26 | `--since-last` with `--fix`                                                                      | allowed: compares the diagnostics left after the fixes                 | implemented |
| K27 | `--top` with `--max-annotations`                                                                 | independent (different formats)                                        | implemented |
| K28 | `--explain` with `--fix --diff`                                                                  | allowed: explanations follow the remaining diagnostics                 | implemented |
| K29 | `--no-history` with `--ci`                                                                       | allowed (redundant)                                                    | implemented |
| K30 | `--top N` with N < 1                                                                             | exit 2                                                                 | implemented |

- The config keys `group_by` and `explain` MUST NOT raise K20 or K21: a config value that has no effect on the chosen
  format is ignored.
- With a partial run (PATHs, `--changed-only`), `--since-last` counts as fixed only the fingerprints whose path is
  among the analysed files.
- K24 waits for `--baseline` (CLI-17). K16, K17, K18, K21, K22 and K30 are enforced by the parser from the `FlagSpec`
  (`requires`, `conflicts`, `positive_int`); K19 by `run_check`, K20 by `check_text_layout`.

### 4.6 CI bundle

`--ci` means: no colour, no progress or grouping, no prompt, sorted deterministic output, no wall-clock data in the
reports, and no result cache unless `--cache <dir>` is given. Under GitHub Actions (`GITHUB_ACTIONS=true`) without
`--format`, the format is `github`, and the job summary and step outputs are written (plan 10). Explicit flags win over
bundle members. `--ci` is never inferred from `CI=true`. From 2.2.0, a `--ci` run is not recorded in the history and
refuses `--interactive` (K17).

### 4.7 Outcome evaluation and display pipeline

After suppression and baseline filtering:

1. `counted` is the number of diagnostics at or above the threshold (`--fail-on`, `info` under `--strict`); heuristic
   review items count only under `--strict` or `strict_heuristics`.
2. The run fails when `counted > max_errors`, or when a severity has more findings than its `[limits]` value
   (2.2.0, plan 05 §4.6, CFG-20): every severity counted with the exclusions of step 1, whatever `--fail-on` and
   `--max-errors`.
3. A failure exits 84, or 0 under `--exit-zero`. Under `--ci`, a project with limits also gets one line on stderr,
   `jccs: limits: status=<accepted|rejected> name="<name>" <severity>=<findings>/<tolerated> ...` (plan 08 §9.1).
4. Exit 1, 3 and 4 win over 84 and are never masked.

The exit code is decided before the display pipeline and never depends on it. The pipeline order is:

```text
outcome -> --min-severity -> --since-last -> --group-by -> --top -> --explain decoration -> render
```

- `--min-severity` removes diagnostics below the minimum (default `minor`) from the output and every report, unless
  they are counted or are internal `jccs/` diagnostics; the effective minimum is lowered to the threshold when the
  threshold is lower. The number removed is shown (`Hidden: N`, JSON `summary.hidden`).
- `--since-last`, `--group-by`, `--top` and `--explain` follow section 4.3.

### 4.8 Flags added in 3.0.0 to 3.6.0

`-p` (3.3.0) and `--timeout` (3.6.0) were declared in 2.0.0 and are rows of section 4.2.

| Flag(s)             | Value type       | Default              | Config key           | Repeatable | Status      | Notes                                                                                   |
|---------------------|------------------|----------------------|----------------------|------------|-------------|-----------------------------------------------------------------------------------------|
| `--ruleset`         | `[language=]set` | the language default | `[rulesets]` section | yes        | implemented | 3.0.0: ruleset of a language for the run, wins over `[rulesets]` (plan 22, SET-13)      |
| `--unsafe-fixes`    | -                | off                  | -                    | no         | implemented | 3.0.0: with `--fix`, also the fixes of checks with `fix = unsafe` (plan 07)             |
| `--show-suppressed` | -                | off                  | -                    | no         | implemented | 3.5.0: also lists the suppressed findings with their reason; they never count (plan 25) |
| `--no-suppressions` | -                | off                  | -                    | no         | implemented | 3.5.0: honours no inline directive; the run is not recorded (plan 25, section 19.3)     |

### 4.9 Combination and conflict rules added in 3.0.0 to 3.6.0

| ID  | Rule                                                     | Result                                        | Status      |
|-----|----------------------------------------------------------|-----------------------------------------------|-------------|
| K39 | `--timeout` with `--fix` or `--rollback`                 | exit 2                                        | implemented |
| K40 | `--unsafe-fixes` without `--fix`                         | exit 2                                        | implemented |
| K41 | `--show-suppressed` with `--no-suppressions`             | exit 2                                        | implemented |
| K42 | `--ruleset` names an unknown language or set             | exit 2 with the sets of the language          | implemented |
| K43 | `--only` or `--override` names a rule by its bare 2.x ID | exit 2 with the qualified suggestion (SET-04) | implemented |

K39, K40 and K41 are enforced by the parser from the `FlagSpec` (`requires`, `conflicts`); K42 and K43 by
`sources/engine/plan.py`.

## 5. Command rule

Exactly one action per invocation (`RULE_EXCLUSIVE_GROUPS`, exit 2); with none, the action is `--list`.

| Group     | Flags                                                                                                                                                                                                                                                                                                       | Constraints                                                                                                                                                      |
|-----------|-------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------|------------------------------------------------------------------------------------------------------------------------------------------------------------------|
| Actions   | `-l/--list`, `-c/--create <category> <name>`, `--show <rule>`, `-s/--set <rule> <arg> <value>`, `--enable <rule>`, `--disable <rule>`, `--delete <rule>`, `--validate <path>`, `--reset <rule>`, `--duplicate <rule>`, `--export <rule> <path>`, `--import <path>`, `--search <keyword>`, `--list-rulesets` | Mutually exclusive, exit 2                                                                                                                                       |
| Modifiers | `--category <name>`, `--json`, `--language <language>`, `--ruleset <[language=]set>`                                                                                                                                                                                                                        | `--category` with `--list`, `--search`; `--json` with `--list`, `--show`, `--search`, `--validate`, `--list-rulesets`; `--language` with `--create`; else exit 2 |

- `<rule>` is a qualified rule ID or a code (`jccs:epitech/functions/number_of_lines`, `C-F4`); a bare 2.x ID exits 2
  with the qualified suggestion (SET-04).
- Mutating actions (`--create`, `--set`, `--enable`, `--disable`, `--delete`, `--reset`, `--duplicate`, `--import`)
  write to the project (`.JCCS/`).
- Ruleset rules (built-in or addon) are immutable: `--delete` on one exits 2 with the hint to use `--disable`.
  `--reset` on any rule removes its values from the project config and re-renders a custom rule file. Custom rules
  live in the `project:` package (`--duplicate` gives `project:<category>/<name>` with a `PRJ-` code), so they never
  clash with a ruleset rule.
- `--create` refuses to overwrite an existing file (exit 4) and prints the created path on stdout.
- `--validate`: exit 0 valid, 3 invalid (each problem as `file:line: message`).
- An unknown rule exits 2 with suggestions (`UnknownRuleError`).
- 3.0.0 (section 24.3): `--create <category> <name> --language <language>`, `--list-rulesets`, `--ruleset`.

## 6. Command info

- Query flags, mutually exclusive: `--version`, `--author`, `--contact`, `--build`, `--rules-count`, `--schema`,
  `--config-path`, `--check-env`, `--license`. Output styles, mutually exclusive: `--json`, `--plain`.
- No flag: short summary (version, author, contact, build, rule count).
- `info --version` prints the bare version; global `-v` prints name, version and author.
- `--json` alone: full object; `--json` with a query flag: an object with that key only.
- `--plain`: one `key=value` record per line, nested keys joined with dots.
- `--build` reads git when JCCS runs from its repository, else `sources/build_info.json` (written by
  `scripts/write_build_info.py`), else `unknown`; never the network.
- `--rules-count` counts the project catalog (built-in and custom rules). `--config-path` prints the entries of
  `jccs --paths` and exits 3 on an invalid config.
- `--check-env`: exit 0 healthy, 4 on a failing check (Python version, pinned dependency, built-in catalog); a missing
  git or an invalid project config only warns. `doctor` (section 15) is the human-facing superset; `--check-env` stays.
- 3.0.0 (section 24.3): query flag `--addons` joins the exclusive group.

## 7. Command update

- Actions, mutually exclusive: `--check`, `--rollback`, `--notes` (exit 2). `--rollback` also conflicts with `--pin`
  and `--channel`.
- `--check`: read-only; exit 0 up to date, 10 update available.
- `--channel <stable|beta>` (default `stable`), `--pin <version>` installs exactly that version (plan 12).
- `-y`, `--yes`: no confirmation. Without it and without a TTY on stdin: exit 2 (`Cannot prompt`).
- Unknown release: exit 2. Network failure, unsupported install method, no write permission, nothing to roll back:
  exit 4. No implicit `sudo`.

## 8. Command test

- `--filter <pattern>`: glob on test ids; no match exits 2.
- `-f`, `--format <text|json|junit>` (default `text`); `-o`, `--output <path>` works with every format.
- `--list` conflicts with `--seed` and `--timeout`; `--list --format junit` exits 2.
- `--seed <n>`: int, reproducible order.
- `--timeout <seconds>`: per-test budget through POSIX interval timers; exit 2 where unsupported. Implemented.
- A failing test exits 84; the JarTest suite missing when targeted exits 4.

## 9. Project selection flag set

The 2.2.0 commands that analyse a project accept the same project selection flags as `check`, with the same types,
defaults, config keys and rules (K5, K10, K11, K12, K15):

| Flag               | Value                        | Used by                                  |
|--------------------|------------------------------|------------------------------------------|
| `[PATH ...]`       | paths                        | `watch`                                  |
| `-r`, `--root`     | dir                          | `watch`, `stats`, `score`                |
| `-c`, `--config`   | path                         | `watch`                                  |
| `-e`, `--exclude`  | path or glob, repeatable     | `watch`                                  |
| `--include`        | glob, repeatable             | `watch`                                  |
| `-R`, `--only`     | selectors, repeatable        | `watch`                                  |
| `--ruleset`        | `[language=]set`, repeatable | `watch`, `explain`, `ui`, `rule` (3.0.0) |
| `-p`, `--parallel` | int >= 1 or `auto`           | `watch` (3.3.0)                          |
| `--cache`          | dir                          | `watch`                                  |
| `--no-cache`       | -                            | `watch`                                  |

`explain` takes only `-r`, `-c` and `--ruleset` (to read the effective arguments), `stats`, `score`, `history`,
`doctor` and `init` take only `-r`, `ui` takes `[PATH]`, `-c`, `--ruleset` and `--no-suppressions`. `stats` and
`score` do not analyse: they read the last recorded full `check` (plan 13 INS-22, INS-24).

Every 2.2.0 command accepts `-h`, `--help` and the inherited `--no-color`, writes its payload on stdout and its
messages on stderr, and carries `schema_version` in JSON. The conflict rules of each command use their own prefix:
`W` (watch), `E` (explain), `ST` (stats), `SC` (score), `H` (history), `D` (doctor), `I` (init), `U` (ui), `P`
(prompt), and `A` (addons, section 24.2).

## 10. Command watch

Plan 14. Runs a check at start, then again after each file change, until Ctrl-C, SIGTERM or `q` and Enter.
Implemented in 2.2.0 (`sources/subcommands/watch/`, `sources/watch/`), with the deviations CLI-36 to CLI-38.

```text
jccs watch [FLAGS] [PATH ...]
```

### 10.1 Own flags

| Flag          | Value                      | Default  | Repeatable | Config key                 |
|---------------|----------------------------|----------|------------|----------------------------|
| `--interval`  | seconds, 0.1 to 10         | `0.5`    | no         | `[watch] interval`         |
| `--debounce`  | seconds, 0 to 5            | `0.2`    | no         | `[watch] debounce`         |
| `--no-clear`  | -                          | off      | no         | `[watch] clear` (inverted) |
| `--notify`    | -                          | off      | no         | `[watch] notify`           |
| `--notify-on` | enum `change\|new\|always` | `change` | no         | `[watch] notify_on`        |
| `--on-change` | command (string)           | none     | no         | -                          |

### 10.2 Flags shared with check

Same meaning, applied to every run: the project selection set (section 9, with `--ruleset` and `-p`), `--fail-on`,
`--strict`, `--min-severity`, `--max-errors`, `--explain`, `-s`, `--summary-only`, `-f text|json`,
`--report [FORMAT:]PATH` (every report format, rewritten after each run), `--changed-only <ref>`, `--group-by` and
`--top`, `--show-suppressed` and `--no-suppressions` (`sources/constants.py:WATCH_SHARED_FLAGS`). `--group-by` and
`--top` give every run the same layout (CLI-39). `-f` takes `text` or `json` only (`watch_format` converter).

- `-f json` prints one compact JSON object per run, newline-delimited.
- The screen shows a header `jccs watch  <root>  run #N  HH:MM:SS  <duration>`, the text report, then
  `New: N  Fixed: M` against the previous iteration.
- On a TTY with clearing on and the text format, the frames redraw the alternate screen; at stop the normal screen
  comes back with the last frame, without the footer (CLI-36). With `--no-clear`, `[watch] clear = false`, a
  non-TTY stdout or `-f json`, frames are appended. On a non-TTY stdout there is no colour and no footer.

### 10.3 Rules

| ID  | Rule                                                                                                                                                                                                                                             | Result                                                    | Status      |
|-----|--------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------|-----------------------------------------------------------|-------------|
| W1  | `--interval` outside 0.1 to 10, or not a number                                                                                                                                                                                                  | exit 2                                                    | implemented |
| W2  | `--debounce` outside 0 to 5, or not a number                                                                                                                                                                                                     | exit 2                                                    | implemented |
| W3  | A refused flag: `--fix`, `--diff`, `--rollback`, `--unsafe-fixes`, `-i/--interactive`, `--stdin`, `--stdin-filelist`, `--ci`, `--exit-zero`, `-o/--output`, `--baseline`, `--timeout`, `--no-history`, `--since-last`; `-f junit\|sarif\|github` | exit 2 (unknown flag, CLI-37; `-f` through its converter) | implemented |
| W4  | `--notify-on` given while notifications are off (no `--notify`, `[watch] notify` false)                                                                                                                                                          | exit 2 ("--notify-on needs --notify")                     | implemented |
| W5  | `--on-change` with an empty command                                                                                                                                                                                                              | exit 2                                                    | implemented |
| W6  | `--group-by` or `--top` with `-f json` and no text `--report`                                                                                                                                                                                    | exit 2 (same as K20)                                      | implemented |
| W7  | `--group-by`, `--top` or `--explain` with `--summary-only`                                                                                                                                                                                       | exit 2 (K21)                                              | implemented |
| W8  | `--cache` with `--no-cache`                                                                                                                                                                                                                      | exit 2 (K5)                                               | implemented |
| W9  | Two `--report` with the same path                                                                                                                                                                                                                | exit 2 (K9)                                               | implemented |
| W10 | `--top` < 1                                                                                                                                                                                                                                      | exit 2 (converter)                                        | implemented |
| W11 | `--changed-only` with positional PATHs                                                                                                                                                                                                           | allowed: intersection (K6)                                | implemented |
| W12 | `--no-clear` with `-f json` or a non-TTY stdout                                                                                                                                                                                                  | allowed: redundant                                        | implemented |
| W13 | `--notify` with no backend or no session bus                                                                                                                                                                                                     | warning, watch continues                                  | implemented |
| W14 | Config or rule file invalid at start                                                                                                                                                                                                             | exit 3                                                    | implemented |
| W15 | Config or rule file invalid after start                                                                                                                                                                                                          | error run, watch keeps polling                            | implemented |
| W16 | Root missing or unreadable at start                                                                                                                                                                                                              | exit 4                                                    | implemented |
| W17 | Root missing or unreadable after start                                                                                                                                                                                                           | error run, watch keeps polling                            | implemented |
| W18 | `--strict` with a different `--fail-on`                                                                                                                                                                                                          | exit 2 (K8)                                               | implemented |
| W19 | `--on-change` command fails                                                                                                                                                                                                                      | reported on stderr, watch continues                       | implemented |
| W20 | `--on-change` after a run that ended with exit 1 to 4                                                                                                                                                                                            | the command is not run                                    | implemented |
| W21 | `-f json` on a TTY                                                                                                                                                                                                                               | no clearing and no header (JSON lines only)               | implemented |
| W22 | `--show-suppressed` with `--no-suppressions`                                                                                                                                                                                                     | exit 2 (K41)                                              | implemented |

- `--on-change` runs after each run, the first one included, through `/bin/sh -c` with `JCCS_EXIT` (exit code the
  check would have), `JCCS_COUNTED`, `JCCS_NEW`, `JCCS_FIXED`; its output is captured, then written when it exits
  (stdout to stderr with `-f json`).
- `--notify-on change` notifies when the counted set changes, `new` when new findings appear, `always` on every run;
  urgency `critical` on PASSED to FAILED, at most one notification per 2 s (one inside the window is dropped).

### 10.4 Exit codes

0 stopped by the user (Ctrl-C, SIGTERM or `q`), 1 internal, 2 usage, 3 config invalid at start, 4 root or environment
at start.
Never 84 and never 130.

## 11. Command explain

Plan 15. Shows why a rule exists, what it checks, how to fix or turn it off.

```text
jccs explain [FLAGS] <code>
jccs explain --list [--json]
```

`<code>`: one rule code (`C-F4`, case-insensitive), qualified rule ID (`jccs:epitech/functions/number_of_lines`),
alias, check selector (`C-L3:binary_operator`), custom rule code or internal code (`jccs/syntax-error`); a bare 2.x
rule ID exits 2 (E10). Built:
`sources/constants.py:EXPLAIN_FLAGS`, `EXPLAIN_COMMAND`, `sources/subcommands/explain/`.

| Flag             | Value            | Default              | Repeatable | Config key   |
|------------------|------------------|----------------------|------------|--------------|
| `--json`         | -                | off                  | no         | -            |
| `--examples`     | -                | off                  | no         | -            |
| `--no-examples`  | -                | off                  | no         | -            |
| `--list`         | -                | off                  | no         | -            |
| `-c`, `--config` | path             | discovery            | no         | -            |
| `-r`, `--root`   | dir              | `.`                  | no         | -            |
| `--ruleset`      | `[language=]set` | the language default | yes        | `[rulesets]` |

- Default output: first bad and first good example; `--examples` shows them all; `--no-examples` none.
- Inside a project, `Checks` shows the effective argument values of the project config; outside, the built-in values.
- Several rules sharing a code are all shown.

| ID  | Rule                                                              | Result                                               | Status      |
|-----|-------------------------------------------------------------------|------------------------------------------------------|-------------|
| E1  | no identifier and no `--list`                                     | exit 2 ("explain needs a code or --list")            | implemented |
| E2  | more than one identifier                                          | exit 2                                               | implemented |
| E3  | `--list` with an identifier                                       | exit 2                                               | implemented |
| E4  | `--list` with `--examples` or `--no-examples`                     | exit 2                                               | implemented |
| E5  | `--examples` with `--no-examples`                                 | exit 2                                               | implemented |
| E6  | `--json` with `--list`                                            | allowed: list JSON (plan 15 section 8)               | implemented |
| E7  | `-c` with `-r`                                                    | allowed: same meaning as in `check`                  | implemented |
| E8  | `-c` names no file and no directory holding a configuration       | exit 2                                               | implemented |
| E9  | discovered or `-c` configuration invalid, or invalid custom rules | warning, built-in values, exit 0                     | implemented |
| E10 | unknown identifier, category name, unknown check of a known rule  | exit 2 with suggestions (plan 15 section 3.4)        | implemented |
| E11 | `--examples` or `--no-examples` with an internal code             | allowed, no effect                                   | implemented |
| E12 | stdout not a TTY, `--no-color` or `NO_COLOR`                      | no styling, same text                                | implemented |
| E13 | Any invocation                                                    | read-only: never creates `.JCCS` or `~/.JCCS-global` | implemented |

Exit codes: 0 shown (also with a config warning, E9), 1 internal, 2 usage or unknown code, 130; never 3, 4 or 84.

## 12. Command stats

Plan 13. Totals, density, fixable share, top rules, top files, per category, per directory, of the last full `check`
of the project.

```text
jccs stats [FLAGS]
```

| Flag             | Value                                                               | Default       | Repeatable | Config key |
|------------------|---------------------------------------------------------------------|---------------|------------|------------|
| `-r`, `--root`   | dir                                                                 | discovery     | no         | -          |
| `--by`           | enum `rule\|file\|category\|ruleset\|language\|directory\|severity` | every section | yes        | -          |
| `--top`          | int >= 1                                                            | `10`          | no         | -          |
| `--all-rows`     | -                                                                   | off           | no         | -          |
| `--graph`        | -                                                                   | off           | no         | -          |
| `--json`         | -                                                                   | off           | no         | -          |
| `--fail-on`      | enum `info\|minor\|major\|fatal`                                    | recorded run  | no         | -          |
| `--min-severity` | enum `info\|minor\|major\|fatal`                                    | `info`        | no         | -          |

- `stats` never analyses (plan 13 INS-22): it reads the snapshot `~/.JCCS-global/projects-3/<id>.json` that every
  recorded full `check` writes (plan 13 §4.4), loads no configuration and writes nothing. Analysis belongs to
  `check`.
- It takes no operand and none of the project selection set (section 9) except `-r`; `--last` does not exist, since
  every `stats` reads the last recorded check.
- `--fail-on` defaults to the `fail_on` of the recorded run; another level recomputes what counts from the snapshot
  (plan 13 §6.3).
- `--graph` draws each section as horizontal bars, failing part then the rest of the diagnostics (plan 13 §8.5).
- The text leaves out the rows without failing findings of the rule, file, category and directory sections, with a
  line that counts them; `--all-rows` lists them. JSON always keeps every row (plan 13 §8.1, INS-23).
- `--top` here limits the rows of each section; in `check` it limits groups (F14).
- `--by language` (3.0.0, plan 13) and `--by ruleset` (3.0.0, plan 22): findings per language and per ruleset of the
  recorded run; read from the snapshot, no addon loaded.

| ID   | Rule                                                                                      | Result                                                   | Status      |
|------|-------------------------------------------------------------------------------------------|----------------------------------------------------------|-------------|
| ST1  | `[PATH ...]`, `-c`, `-e`, `--include`, `-R/--only`, `--cache`, `--no-cache`, `--last`     | exit 2 (unknown to `stats`)                              | implemented |
| ST2  | No snapshot for the project                                                               | exit 4 ("No recorded check for '<root>'.", run `check`)  | implemented |
| ST3  | Snapshot unreadable, malformed or with a newer `schema_version`                           | exit 4                                                   | implemented |
| ST4  | `--top` < 1                                                                               | exit 2                                                   | implemented |
| ST5  | `--by` unknown value                                                                      | exit 2                                                   | implemented |
| ST6  | `--by` repeated value                                                                     | allowed: kept once                                       | implemented |
| ST7  | `--fail-on` other than the recorded `fail_on`                                             | allowed: counted recomputed (plan 13 §6.3)               | implemented |
| ST8  | `--min-severity` above `--fail-on`                                                        | allowed: hides counted ones too; exit unchanged (3.3.0)  | implemented |
| ST9  | Removed: `stats` has no cache flags (ST1)                                                 | -                                                        | superseded  |
| ST10 | Removed: `stats` loads no configuration, so never exit 3                                  | -                                                        | superseded  |
| ST11 | `--graph` with `--json`                                                                   | exit 2                                                   | implemented |
| ST12 | `--graph` with `--by`, `--top`, `--min-severity`                                          | allowed: same rows, drawn as bars                        | implemented |
| ST13 | No global directory (no `JCCS_GLOBAL_DIR`, no `HOME`), or a relative `JCCS_GLOBAL_DIR`    | exit 4                                                   | implemented |
| ST14 | `--all-rows` with `--json`                                                                | allowed: no effect, JSON always keeps every row          | implemented |
| ST15 | `--all-rows` with `--top`, `--graph`                                                      | allowed: rows without failing findings, then `--top` cut | implemented |

Exit codes: 0 shown (never fails on findings), 1, 2, 4, 130; never 3 nor 84. `stats` never records history.

## 13. Command score

Plan 13 §7. One number from 0 to 100 and a grade for the last full `check` of the project, with the trend since an
earlier recorded run, an optional SVG badge and an optional shields.io endpoint object.

```text
jccs score [FLAGS]
```

| Flag           | Value      | Default   | Repeatable | Config key |
|----------------|------------|-----------|------------|------------|
| `-r`, `--root` | dir        | discovery | no         | -          |
| `--json`       | -          | off       | no         | -          |
| `--badge`      | path       | none      | no         | -          |
| `--shields`    | -          | off       | no         | -          |
| `--fail-under` | int 0..100 | none      | no         | -          |
| `--strict`     | -          | off       | no         | -          |

- `score` never analyses (plan 13 INS-24, user decision 2026-12-08): like `stats`, it reads the snapshot
  `~/.JCCS-global/projects-3/<id>.json` of the last recorded full `check`, loads no configuration and writes only the
  `--badge` file. Without `--strict` it prints the score the check recorded.
- It takes no operand and none of the project selection set (section 9) except `-r`; `--last` does not exist, since
  every `score` reads the last recorded check.
- Formula (normative, plan 13 §7.1): weighted = 10 x fatal + 3 x major + 1 x minor (counted findings); under
  `--strict` review items weigh 0.5; kloc = max(1, non-blank lines / 1000); score = floor(100 / (1 + weighted / kloc
  / 10) + 0.5) with exact fractions (round half up, never Python `round`); grades A >= 90, B >= 80, C >= 70,
  D >= 60, E >= 50, F < 50. Weights are not configurable in 2.2.0.
- Output: a header (root, recorded run), then `Score`, `Density`, `Counted`, `Lines` and, with a reference, `Trend`
  lines, each with a note that says what it means (plan 13 §7.3).

| ID   | Rule                                                                                      | Result                                                     | Status      |
|------|-------------------------------------------------------------------------------------------|------------------------------------------------------------|-------------|
| SC1  | `--json` with `--shields`                                                                 | exit 2                                                     | implemented |
| SC2  | `--fail-under` not an integer in 0..100                                                   | exit 2                                                     | implemented |
| SC3  | `[PATH ...]`, `-c`, `-e`, `--include`, `-R/--only`, `--cache`, `--no-cache`, `--last`     | exit 2 (unknown to `score`)                                | implemented |
| SC4  | No snapshot for the project                                                               | exit 4 ("No recorded check for '<root>'.", run `check`)    | implemented |
| SC5  | No global directory, relative `JCCS_GLOBAL_DIR`, unreadable or newer snapshot             | exit 4                                                     | implemented |
| SC6  | `--badge` with `--shields`                                                                | allowed: both outputs                                      | implemented |
| SC7  | `--badge` with `--json`                                                                   | allowed                                                    | implemented |
| SC8  | `--badge` path not writable                                                               | exit 4 (output printed first); missing folders are created | implemented |
| SC9  | `--strict`                                                                                | allowed: recomputed from the snapshot (plan 13 §6.3)       | implemented |
| SC10 | `--fail-under` with `--shields` or `--json`                                               | allowed: exit 84 when not met                              | implemented |
| SC11 | Unusable history store                                                                    | allowed: no trend, no message                              | implemented |
| SC12 | `-r` inside the project                                                                   | allowed: the project root is discovered from that folder   | implemented |

Exit codes: 0 shown, 84 under `--fail-under` not met, 1, 2, 4, 130; never 3. `score` never records history.

## 14. Command history

Plan 13. Recorded runs of the current project, newest first.

```text
jccs history [FLAGS]
```

| Flag           | Value                                               | Default                             | Repeatable | Config key |
|----------------|-----------------------------------------------------|-------------------------------------|------------|------------|
| `-r`, `--root` | dir                                                 | discovery                           | no         | -          |
| `--limit`      | int >= 0 (`0` = all)                                | `20`; terminal width with `--graph` | no         | -          |
| `--since`      | date `YYYY-MM-DD` or duration `7d`                  | none                                | no         | -          |
| `--all-scopes` | -                                                   | off (full runs only)                | no         | -          |
| `--graph`      | -                                                   | off                                 | no         | -          |
| `--metric`     | enum `counted\|score\|severity`; requires `--graph` | `counted`                           | no         | -          |
| `--projects`   | -                                                   | off                                 | no         | -          |
| `--forget`     | -                                                   | off                                 | no         | -          |
| `--all`        | -                                                   | off                                 | no         | -          |
| `-y`, `--yes`  | -                                                   | off                                 | no         | -          |
| `--json`       | -                                                   | off                                 | no         | -          |

| ID  | Rule                                                                          | Result                                 | Status      |
|-----|-------------------------------------------------------------------------------|----------------------------------------|-------------|
| H1  | `--graph` with `--json`                                                       | exit 2                                 | implemented |
| H2  | `--forget` with `--graph`, `--projects`, `--limit`, `--since`, `--all-scopes` | exit 2                                 | implemented |
| H3  | `--forget` without a TTY on stdin and stdout and without `-y`                 | exit 2                                 | implemented |
| H4  | `--all` without `--forget`                                                    | exit 2                                 | implemented |
| H5  | `-y` without `--forget`                                                       | exit 2                                 | implemented |
| H6  | `--forget --all` with `-r`                                                    | exit 2 ("--all forgets every project") | implemented |
| H7  | `--projects` with `--graph`, `--since`, `--all-scopes`                        | exit 2                                 | implemented |
| H8  | `--limit` < 0, `--since` unparsable, `--metric` unknown value                 | exit 2                                 | implemented |
| H9  | Store unreadable or newer schema                                              | exit 4                                 | implemented |
| H10 | No store, or no row for the project                                           | "no history yet", exit 0               | implemented |
| H11 | `--forget` with `--json`                                                      | allowed: JSON result                   | implemented |
| H12 | `--metric` without `--graph`                                                  | exit 2                                 | implemented |

- No store yet: prints `no history yet`, exit 0, creates nothing.
- The graph uses block characters, with an ASCII fallback when the encoding of stdout is not UTF-8. `--graph` takes
  no value; `--metric` chooses the series (CLI-31, plan 13 INS-18).
- Spec: `sources/constants.py:HISTORY_FLAGS`; handler: `sources/subcommands/history/handler.py:run_history`.

Exit codes: 0 shown or forgotten, 1, 2, 4 store unreadable, 130.

## 15. Command doctor

Plan 16. Checks the install, the shell integration, the project, the global directory and the integrations.

```text
jccs doctor [FLAGS]
```

| Flag           | Value                                                                     | Default     | Repeatable | Config key |
|----------------|---------------------------------------------------------------------------|-------------|------------|------------|
| `-r`, `--root` | dir                                                                       | discovery   | no         | -          |
| `--only`       | enum `install\|environment\|shell\|project\|global\|integrations\|addons` | every group | yes        | -          |
| `--offline`    | -                                                                         | off         | no         | -          |
| `--json`       | -                                                                         | off         | no         | -          |
| `--fix`        | -                                                                         | off         | no         | -          |
| `-y`, `--yes`  | -                                                                         | off         | no         | -          |
| `--no-install` | -                                                                         | off         | no         | -          |

- `--fix` applies the safe local repairs after one confirmation (regenerate stale completion files of JCCS at their
  path, create `.JCCS`, move corrupt stores aside, add the local state lines to `.JCCS/.gitignore`, set the global
  directory to `0700`), re-runs the checks and exits on the result. It never edits a shell rc file.
- 3.6.0 (plan 29): a repair that runs an installer or edits a committed file is asked on its own, even with `-y`;
  without a terminal, or with `--no-install` (requires `--fix`), it is only listed.
- `doctor --only` selects check groups; `check --only` selects rules (F15). `doctor --only` has no short form.
- Spec: `sources/constants.py:DOCTOR_FLAGS`; handler: `sources/subcommands/doctor/handler.py:run_doctor` (2.2.0).

| ID  | Rule                                            | Result                                           | Status      |
|-----|-------------------------------------------------|--------------------------------------------------|-------------|
| D1  | `-y` without `--fix`                            | exit 2                                           | implemented |
| D2  | `--fix` without a TTY on stdin and without `-y` | exit 2                                           | implemented |
| D3  | `--only` with an unknown group                  | exit 2                                           | implemented |
| D4  | `--only` repeated                               | union of the groups, each once                   | implemented |
| D5  | `--offline` with `--only` not holding `install` | allowed, no effect                               | implemented |
| D6  | `--json` with `--fix`                           | allowed: prompt on stderr, final results in JSON | implemented |
| D7  | `-r` not an existing directory                  | exit 2                                           | implemented |
| D8  | `--only project` outside a project              | project checks skipped, exit 0                   | implemented |
| D9  | `--fix` with nothing to repair                  | no prompt, exit on the results                   | implemented |
| D10 | Ctrl-C at the confirmation                      | exit 130, nothing repaired                       | implemented |
| D11 | Without `--fix`                                 | read-only: writes nothing                        | implemented |
| D12 | `--no-install` without `--fix`                  | exit 2                                           | implemented |

Exit codes: 0 no error (warnings allowed), 1, 2, 4 at least one error, 130.

## 16. Command init

Plan 16. Sets up a project: `.JCCS/` and `.JCCS/jccs.ini` rendered from a preset, the root `.gitignore`, a git hook
or a pre-commit entry, the completion script and the prompt instructions.

```text
jccs init [FLAGS]
```

| Flag                   | Value                          | Default   | Repeatable | Config key |
|------------------------|--------------------------------|-----------|------------|------------|
| `-r`, `--root`         | path (a directory)             | `.`       | no         | -          |
| `--preset`             | preset name, file path, `none` | `epitech` | no         | -          |
| `--list-presets`       | -                              | off       | no         | -          |
| `--force`              | -                              | off       | no         | -          |
| `--hooks`              | enum `none\|git\|pre-commit`   | `none`    | no         | -          |
| `--install-completion` | -                              | off       | no         | -          |
| `--install-prompt`     | -                              | off       | no         | -          |
| `--gitignore`          | -                              | on        | no         | -          |
| `--no-gitignore`       | -                              | off       | no         | -          |
| `-y`, `--yes`          | -                              | off       | no         | -          |
| `--dry-run`            | -                              | off       | no         | -          |

- `-r` names the directory set up; there is no upward search.
- `--preset` takes a name of `--list-presets` (built-in, then `<global>/presets/<name>.ini`), the path of a preset
  file (a value with `/` or ending in `.ini`), or `none` for the built-in defaults (plan 16 §2.4). Without it,
  `init` uses the built-in `epitech` preset (SETUP-38). The value is completed from the built-in presets, the global
  presets and `none` (SETUP-37).
- `--list-presets` prints the presets and exits; it conflicts with every other flag of `init` (SETUP-34).
- With a TTY on stdin and stdout and without `-y`, a wizard asks what the flags left open: preset, hook, completion,
  prompt (plan 16 §3.2). Without a TTY and without `-y`, `init` behaves as `-y`.
- `--gitignore` (default) adds `.JCCS/cache/`, `.JCCS/logs/` and `.JCCS/status` to the root `.gitignore`.
- An untouched generated `jccs.ini` is replaced without `--force` (SETUP-29). An edited one is kept without
  `--preset` and refused with it; `--force` copies it to `jccs.ini.bak` (then `.bak.1`...) and replaces it (SETUP-30).
- `--hooks git` writes the hook at `git rev-parse --git-path hooks/pre-commit`, running
  `jccs check --changed-only :staged --ci --cache <cache_dir>` (the cache stays on under `--ci`); `--hooks pre-commit`
  adds the jccs hook to `.pre-commit-config.yaml`.
- `--install-completion` (`--completion` before 3.0.0) installs the completion script for the shell of `$SHELL` at
  the standard user path and prints the rc line; it reads rc files and never edits them (SETUP-35). The global
  `--completion <shell>` prints the script (F13).
- `check` keeps creating `.JCCS` with the built-in defaults when it is absent (SETUP-02).
- Spec: `sources/constants.py:INIT_FLAGS`; handler: `sources/subcommands/init/handler.py:run_init` (2.2.0).

| ID  | Rule                                                     | Result                                                              | Status      |
|-----|----------------------------------------------------------|---------------------------------------------------------------------|-------------|
| I1  | edited `.JCCS/jccs.ini`, `--preset`, no `--force`        | exit 2, checked before the wizard (SETUP-30)                        | implemented |
| I2  | `--hooks git` outside a git work tree, or git missing    | exit 4                                                              | implemented |
| I3  | `--hooks git`, foreign `pre-commit` hook, no `--force`   | exit 4, nothing written                                             | implemented |
| I4  | `--gitignore` with `--no-gitignore`                      | exit 2                                                              | implemented |
| I5  | `--dry-run` with `--force`                               | allowed: backup actions listed                                      | implemented |
| I6  | `--dry-run` with a TTY and without `-y`                  | wizard runs, then the actions are printed                           | implemented |
| I7  | no TTY and no `-y`                                       | same as `-y`                                                        | implemented |
| I8  | unknown `--preset` name or file, unknown `--hooks` value | exit 2; an invalid preset file is exit 3                            | implemented |
| I9  | `--install-completion` with an unsupported `$SHELL`      | exit 4                                                              | implemented |
| I10 | `--install-prompt` with an unsupported `$SHELL`          | allowed: prints the list of shells                                  | implemented |
| I11 | `--force` without an existing file to replace            | allowed, no effect                                                  | implemented |
| I12 | `-y` with explicit flags                                 | allowed: flags win, defaults fill the rest                          | implemented |
| I13 | Ctrl-C or end of input in the wizard                     | exit 130, nothing written                                           | implemented |
| I14 | `--hooks pre-commit` outside a git work tree             | allowed with a warning                                              | implemented |
| I15 | parent directory already a JCCS project                  | warning, nested project created                                     | implemented |
| I16 | Write error                                              | exit 4                                                              | implemented |
| I17 | `--dry-run`                                              | writes nothing, prints each planned write; combines with every flag | implemented |
| I18 | `--list-presets` with another flag of `init`             | exit 2                                                              | implemented |

Exit codes: 0 set up (also when every step is kept), 1, 2 usage (unknown preset, edited configuration with
`--preset` and no `--force`, three invalid wizard answers), 3 invalid preset, 4 environment (no git tree for hooks,
foreign hook or completion file without `--force`, unreadable `.pre-commit-config.yaml`, unsupported shell, write
error; plan 16 section 3.10), 130.

## 17. Command ui

Plan 17. Textual terminal application (optional extra `[ui]`), mouse and keyboard, live mode.

```text
jccs ui [FLAGS] [PATH]
```

| Flag                | Value                                                                                                                             | Default                                                             | Repeatable | Config key              |
|---------------------|-----------------------------------------------------------------------------------------------------------------------------------|---------------------------------------------------------------------|------------|-------------------------|
| `[PATH]`            | dir, at most one                                                                                                                  | discovery                                                           | -          | -                       |
| `--screen`          | enum `projects\|overview\|findings\|rules\|insights\|history\|fixes\|live\|project\|system` (`history` is an alias of `insights`) | `overview` in a project; outside, the last project, else `projects` | no         | -                       |
| `--watch`           | -                                                                                                                                 | off                                                                 | no         | -                       |
| `--theme`           | JCCS or Textual theme name                                                                                                        | `jccs-dark`                                                         | no         | `[ui] theme`            |
| `--no-mouse`        | -                                                                                                                                 | off                                                                 | no         | `[ui] mouse` (inverted) |
| `-c`, `--config`    | path                                                                                                                              | discovery                                                           | no         | -                       |
| `--ruleset`         | `[language=]set` (3.0.0)                                                                                                          | the language default                                                | yes        | `[rulesets]`            |
| `--no-suppressions` | - (3.5.0)                                                                                                                         | off                                                                 | no         | -                       |

| ID  | Rule                                                      | Result                                                                | Status              |
|-----|-----------------------------------------------------------|-----------------------------------------------------------------------|---------------------|
| U1  | stdin or stdout not a TTY, or `TERM` unset or `dumb`      | exit 2 ("jccs ui needs a terminal")                                   | implemented         |
| U2  | `--ci` or any other `check` flag `ui` does not declare    | exit 2 (unknown flag)                                                 | implemented         |
| U3  | `PATH` not an existing directory, or more than one `PATH` | exit 2                                                                | implemented         |
| U4  | no `PATH`, no project found, no `-c`                      | the last opened project, else the Projects tab                        | implemented         |
| U5  | `--screen projects` with a project                        | Projects, with that project selected                                  | implemented         |
| U6  | `--screen` other than `projects` and no project           | exit 2 ("--screen <name> needs a project")                            | implemented         |
| U7  | `--watch` with no project                                 | allowed: live mode starts when a project opens                        | implemented         |
| U8  | `--theme` unknown                                         | exit 2 with the list of themes                                        | implemented         |
| U9  | `-c` without `PATH` and outside a project                 | allowed: root is the current directory, as `check`                    | implemented         |
| U10 | `--no-mouse` with `[ui] mouse = true`                     | flag wins                                                             | implemented         |
| U11 | `--no-color` or `NO_COLOR`                                | monochrome, same layout                                               | implemented         |
| U12 | configuration invalid at start                            | exit 3; replaced: the UI opens on Project > Configuration (ui/10 E19) | superseded (UIE-04) |
| U13 | configuration becomes invalid while running               | `ErrorModal`, last report kept, exit unchanged                        | implemented         |
| U14 | Textual missing or not importable                         | exit 4 with the install command                                       | implemented         |
| U15 | Ctrl+C                                                    | quit, exit 0                                                          | implemented         |
| U16 | `-c` names no existing file                               | exit 4                                                                | implemented         |
| U17 | `--ruleset` names an unknown language or set              | exit 2 (K42)                                                          | implemented         |

- `ui` writes only through the code paths of the CLI commands (rule operations, fix engine and journal, config
  writer).
- `--no-suppressions` applies to every check of the session; its runs are not recorded (section 19.3).

Exit codes: 0 quit (also Ctrl-C), 1, 2, 4; never 3, 84 or 130.

## 18. Command prompt

Plan 14. Shell prompt segment from `<root>/.JCCS/status`, without running Python on each prompt.

```text
jccs prompt --shell <bash|zsh|fish|p10k> [--symbols <ascii|unicode|nerd>]
jccs prompt --status [--symbols <ascii|unicode|nerd>]
```

| Flag        | Value                                  | Default   | Repeatable | Config key         |
|-------------|----------------------------------------|-----------|------------|--------------------|
| `--shell`   | enum `bash\|zsh\|fish\|p10k`           | none      | no         | -                  |
| `--status`  | -                                      | off       | no         | -                  |
| `--symbols` | enum `ascii\|unicode\|nerd`            | `unicode` | no         | `[prompt] symbols` |

| ID  | Rule                                     | Result                                      | Status      |
|-----|------------------------------------------|---------------------------------------------|-------------|
| P1  | `--shell` with `--status`                | exit 2                                      | implemented |
| P2  | Neither `--shell` nor `--status`         | exit 2 ("prompt needs --shell or --status") | implemented |
| P3  | `--shell` unknown value                  | exit 2                                      | implemented |
| P4  | `--symbols` unknown value                | exit 2                                      | implemented |
| P5  | `--symbols` with `--status` or `--shell` | allowed                                     | implemented |
| P6  | A positional argument                    | exit 2                                      | implemented |
| P7  | Malformed status file with `--status`    | nothing printed, exit 0                     | implemented |
| P8  | `--status` outside a project             | empty segment, exit 0                       | implemented |
| P9  | Any invocation                           | read-only: never writes                     | implemented |

- Segment: `JCCS(✔)` (pass), `JCCS(✘ 12)` (fail, counted findings), `JCCS(!)` (error), with `~` after the mark when
  the status is older than 1 hour.
- `--shell` values are their own enum; the global `--completion` keeps `bash|zsh|fish`.

Exit codes: 0 printed, 1, 2, 130.

## 19. Cross-command interactions

### 19.1 Global flags

- `--no-color` is accepted before or after every command, the 2.2.0 ones included. `watch` applies it to every run;
  `prompt --status` prints an uncoloured segment; `ui` sets `NO_COLOR` for Textual (monochrome theme). `NO_COLOR`,
  `JCCS_NO_COLOR` and `FORCE_COLOR` apply to every command.
- `-h` and `--help` are inherited by every command.

### 19.2 CI mode

- `--ci` is a `check` flag only. `watch` does not declare it (W3, unknown flag, exit 2) and `ui` does not declare it
  (U2, exit 2). The other 2.2.0 commands do not declare it; scripts use their `--json`.
- `init --hooks git` writes a hook that runs `check --ci`, so hook runs are never recorded in the history.

### 19.3 History recording

A `jccs check` run that completes an analysis (exit 0 or 84, also under `--exit-zero`) records one row in
`~/.JCCS-global/history-3.sqlite`, except when one of these holds:

- `--no-history`, or `history = false` in the project or global config;
- `--ci`, `--stdin`, `--diff`, `--rollback`, `--no-suppressions` (plan 25);
- addons the project enables are skipped by `--no-addons` or `JCCS_DISABLE_ADDONS` (plan 18 §6.1, ADD-16);
- the global store is unusable (warning on stderr, exit code unchanged);
- there is no global directory (no `JCCS_GLOBAL_DIR`, no `HOME`): no row and no warning.

`--extreme-silent` runs are recorded. A run is `full` when it has no PATH, no `--changed-only`, no `--stdin-filelist`,
no `--only` and no `--include`; any other run is `partial`. Only `full` runs rewrite `projects-3/<id>.json`
(plan 13 §4.4).
`stats`, `score`, `--since-last`, `history` and the prompt read the last `full` run.
`.JCCS/status` is independent of the history: every `check` of files on disk writes it, whatever its scope,
`--no-history` included, except under `--ci`, `--stdin`, `--diff` and `--rollback`; every `watch` iteration and every
`ui` run write it too (plans 13, 14, 17); `init` adds it to `.gitignore`. `watch` never records; `ui` runs its checks
with `--no-history` unless the user asks to record (ui/00 UIC-08); `stats`, `score`, `explain`, `doctor`, `init` and
`prompt` never record.

### 19.4 What each command reads and writes

| Command            | `.JCCS/` config, rules              | `.JCCS/cache` | `.JCCS/status` | `.JCCS/fix-journal` | `~/.JCCS-global/` history, projects     | `~/.JCCS-global/config.ini` |
|--------------------|-------------------------------------|---------------|----------------|---------------------|-----------------------------------------|-----------------------------|
| `check`            | reads; creates `.JCCS` when absent  | reads, writes | writes         | writes with `--fix` | writes (section 19.3)                   | reads                       |
| `check --rollback` | reads                               | -             | -              | reads, removes      | -                                       | reads                       |
| `watch`            | reads                               | reads, writes | writes         | -                   | -                                       | reads                       |
| `explain`          | reads (`-c`, `-r`)                  | -             | -              | -                   | -                                       | -                           |
| `stats`            | -                                   | -             | -              | -                   | reads the snapshot                      | -                           |
| `score`            | -                                   | -             | -              | -                   | reads the snapshot and the trend        | -                           |
| `history`          | -                                   | -             | -              | -                   | reads; `--forget` removes               | -                           |
| `doctor`           | reads; `--fix` creates `.JCCS`      | reads         | -              | reads               | reads; `--fix` moves corrupt files      | reads                       |
| `init`             | writes                              | -             | -              | -                   | -                                       | -                           |
| `ui`               | reads, writes (rule, config writer) | reads, writes | writes         | writes, reads       | reads; records only on request (UIC-08) | reads                       |
| `prompt`           | -                                   | -             | reads          | -                   | -                                       | reads                       |
| `addons` (3.0.0)   | reads `[addons]`                    | -             | -              | -                   | -                                       | reads `[addons] disable`    |
| `rule`             | reads, writes                       | -             | -              | -                   | -                                       | -                           |

- The project config wins over the global config; flags win over both. Keys that change the verdict (`fail_on`,
  `max_errors`, rules) are project-only (plan 05).
- `~/.JCCS-global/` is created on first need with mode `0700`, never by a read-only command.

### 19.5 Short flags per command

| Command   | Short flags                                      |
|-----------|--------------------------------------------------|
| global    | `-h`, `-v`                                       |
| `check`   | `-r -e -R -S -s -V -j -c -f -o -p`, `-i` (2.2.0) |
| `rule`    | `-l -c -s`                                       |
| `info`    | none                                             |
| `update`  | `-y`                                             |
| `test`    | `-f -o`                                          |
| `watch`   | `-r -c -e -R -s -f -p`                           |
| `explain` | `-r -c`                                          |
| `stats`   | `-r`                                             |
| `score`   | `-r`                                             |
| `history` | `-r -y`                                          |
| `doctor`  | `-r -y`                                          |
| `init`    | `-r -y`                                          |
| `ui`      | `-c`                                             |
| `prompt`  | none                                             |
| `addons`  | `-f -o` (with `--test`, as in `test`)            |

No letter is used twice inside one command. Across commands, `-r`, `-c`, `-e`, `-R`, `-f`, `-o`, `-p`, `-y` keep the
meaning of `check`, `test` and `update`, except `rule -c` (create) and `rule -s` (set), kept for compatibility (F2).
`-i` exists in `check` only; `watch` refuses `--interactive`, so it gets no `-i`.

## 20. Exit codes

### 20.1 Codes

| Code | Name             | Meaning                                                                                                                          |
|------|------------------|----------------------------------------------------------------------------------------------------------------------------------|
| 0    | OK               | Success; no counted findings                                                                                                     |
| 1    | INTERNAL         | Unexpected error (bug); never masked                                                                                             |
| 2    | USAGE            | Invalid command line: syntax, value, combination, missing terminal                                                               |
| 3    | CONFIG           | Invalid config, rule file, baseline, or unknown rule selector                                                                    |
| 4    | ENVIRONMENT      | Filesystem, git, network, dependency, store problem                                                                              |
| 5    | TIMEOUT          | `check --timeout` budget reached before every file was checked (3.6.0)                                                           |
| 10   | UPDATE_AVAILABLE | `update --check` only                                                                                                            |
| 84   | FINDINGS         | Counted findings over the budget or a `[limits]` exceeded (`check`), failing test (`test`), score below `--fail-under` (`score`) |
| 130  | INTERRUPTED      | SIGINT; partial results flushed                                                                                                  |

### 20.2 Codes by command

| Command   | 0                   | 2                                     | 3                                                | 4                                            | 84                      | 130 on Ctrl-C |
|-----------|---------------------|---------------------------------------|--------------------------------------------------|----------------------------------------------|-------------------------|---------------|
| `check`   | passed              | usage                                 | config, rule, selector                           | root, git, write, rollback kept edited files | findings                | yes           |
| `rule`    | done                | usage, unknown rule                   | invalid rule file                                | file exists, read or write error             | never                   | yes           |
| `info`    | shown               | usage                                 | `--config-path` config                           | `--check-env` failed                         | never                   | yes           |
| `update`  | up to date, updated | usage, no TTY, unknown release        | -                                                | network, install method, permission          | never (10 available)    | yes           |
| `test`    | passed              | usage, no match                       | -                                                | suite unavailable                            | failing test            | yes           |
| `watch`   | stopped by user     | usage                                 | config at start                                  | root or environment at start                 | never                   | no (0)        |
| `explain` | shown               | usage, unknown code                   | never (config warning)                           | -                                            | never                   | yes           |
| `stats`   | shown               | usage                                 | never                                            | no recorded check, store, no global dir      | never                   | yes           |
| `score`   | shown               | usage                                 | never                                            | no recorded check, snapshot, badge write     | `--fail-under` not met  | yes           |
| `history` | shown               | usage                                 | -                                                | store unreadable                             | never                   | yes           |
| `doctor`  | no error            | usage                                 | -                                                | at least one error                           | never                   | yes           |
| `init`    | set up              | usage, edited config, preset          | invalid preset                                   | not a git tree for hooks, write error        | never                   | yes           |
| `ui`      | quit                | usage, no TTY, `TERM` dumb            | never (U12 superseded)                           | Textual missing, `-c` file missing           | never                   | no (0)        |
| `prompt`  | printed             | usage                                 | -                                                | -                                            | never                   | yes           |
| `addons`  | shown               | usage, unknown addon, addons disabled | broken addon (`--check`), invalid project config | project config unreadable                    | failing test (`--test`) | yes           |

Every command exits 1 on an internal error. `check` also exits 5 when its `--timeout` budget is reached (3.6.0). In
3.0.0, every command that loads the addons of the project (plan 18 §5.2) exits 4 when an enabled addon is missing or
outside its version range (ADD-18) and 3 when it is invalid.

## 21. Audit of the flag names

| ID  | Finding                                                                            | Resolution                                                                                                 | State    |
|-----|------------------------------------------------------------------------------------|------------------------------------------------------------------------------------------------------------|----------|
| F1  | `-j` means `--json-log`, while `-j` conventionally means jobs (`make -j`)          | Kept: `-j` stays `--json-log`, `--parallel` uses `-p` (CLI-13 rejected)                                    | resolved |
| F2  | `-s` (silent or set) and `-c` (config or create) differ between `check` and `rule` | Kept for compatibility; 2.2.0 commands use `-c` for config only and no `-s` except `watch`                 | resolved |
| F3  | `-e` and `--only` are variadic and swallow following operands                      | Kept variadic; `--` ends them; each selector is one token (qualified ID, group, code, SET-04)              | resolved |
| F4  | `--summary-only` overlaps the silent levels                                        | Silent levels drive the console, `--summary-only` the report content (CLI-14)                              | resolved |
| F5  | `--strict` said "treat warnings as errors" but no warning severity exists          | `--fail-on info` plus heuristic review items (CLI-12)                                                      | resolved |
| F6  | Three JSON notions: `--json-log`, `--format json`, `--json`                        | Documented: `-f` for `check`, `watch`, `test` and `addons --test` reports, `--json` for the other commands | resolved |
| F7  | `--report` was single-valued                                                       | Repeatable `[FORMAT:]PATH` (CLI-07)                                                                        | resolved |
| F8  | `--no-color` in global and `check`                                                 | One inherited global flag (CLI-02)                                                                         | resolved |
| F9  | `rule --category` scoped `--show`, which already names a category                  | `--category` applies to `--list` and `--search` only                                                       | resolved |
| F10 | `update --check` and `info --check-env` read like the `check` command              | Kept; `doctor` (2.2.0) is the human-facing environment check                                               | resolved |
| F11 | `--changed-only <ref>` could not express staged files                              | Special value `:staged`                                                                                    | resolved |
| F12 | `--version` in global and `info`                                                   | Kept; global prints name and author, `info --version` the bare version                                     | resolved |
| F13 | `init --completion` is a switch; global `--completion` takes a shell               | 3.0.0: renamed `init --install-completion` and `init --install-prompt`                                     | resolved |
| F14 | `--top` limits groups in `check`/`watch` and rows per section in `stats`           | Accepted: both limit what is listed; each help line names its unit                                         | resolved |
| F15 | `--only` selects rules in `check` and check groups in `doctor`                     | Accepted; `doctor --only` has no short form so `-R` stays rule-only                                        | resolved |
| F16 | `--strict` in `score` changes weights; in `check` it changes the threshold         | Accepted: both mean "count review items"; documented in `score --help`                                     | resolved |
| F17 | `--fix` repairs sources in `check` and the environment in `doctor`                 | Accepted: `doctor --fix` never touches C sources                                                           | resolved |

## 22. Candidate additions

| Candidate                                | Command | Needed by                                      | State                                                   |
|------------------------------------------|---------|------------------------------------------------|---------------------------------------------------------|
| Positional `PATH ...`                    | `check` | pre-commit, editors                            | implemented                                             |
| `--stdin` and `--stdin-filename`         | `check` | unsaved-buffer linting (plan 10)               | implemented                                             |
| `--null`                                 | `check` | paths with newlines (`git -z`, `find -print0`) | implemented                                             |
| `--max-annotations <n>`                  | `check` | GitHub annotation limits (plan 08)             | implemented                                             |
| `--no-backup`, `--rollback <ID\|latest>` | `check` | fixing safety (plan 07)                        | implemented                                             |
| `--write-baseline <path>`                | `check` | creating baselines (plan 06)                   | proposed                                                |
| `--color auto\|always\|never`            | global  | CI logs rendering ANSI without a TTY           | proposed                                                |
| `--unsafe-fixes`                         | `check` | non-whitespace fixes (plan 07)                 | implemented (3.0.0)                                     |
| `--scope project\|user`                  | `rule`  | where mutations are written (plans 03, 05)     | proposed                                                |
| `--force`, `--dry-run`                   | `rule`  | overwrite on `--create`/`--import`, previews   | proposed                                                |
| `--allow-plugins`                        | `check` | plugin rules (plan 03)                         | superseded by ADD-01 (`[addons] enable`, `--no-addons`) |
| `--log-dir`, `--log-file`                | `check` | CI artifact collection (plan 08)               | proposed                                                |
| `config` command (`show`, `validate`)    | -       | inspecting `jccs.ini`; `init` covers creation  | proposed                                                |
| `info --schema <name>`                   | `info`  | schemas of the 2.2.0 JSON outputs (plan 08)    | proposed                                                |
| `format` command                         | -       | layout formatting, editors, hooks (plan 34)    | implemented (3.10.0; flags in plan 34, section 2.3)     |

## 23. Help, usage and completion

- One declarative spec per command (`sources/constants.py`) feeds the parser, `-h` and `--help`, the completion
  scripts (`bash`, `zsh`, `fish`) and the generated reference (`make docs`, `scripts/generate_docs.py`).
- The `Docs` JarTest group fails when the generated reference is out of date (plan 11).
- `FlagSpec.since` gives the release of each flag; 2.2.0 flags MUST set `since="2.2.0"`, 3.0.0 flags
  `since="3.0.0"`.
- Completion scripts embed the rule names, categories, codes and presets of the installed addons at generation
  (plan 18 §11.9).
- Colour in help follows the output rules (plan 08), with an ASCII fallback when the stream encoding is not UTF-8.

## 24. Addon surface (3.0.0)

Plan 18 decides the behaviour; this section fixes the command line.

### 24.1 Global flag `--no-addons`

- Inherited by every command, before or after it (like `--no-color`). Same effect as `JCCS_DISABLE_ADDONS=1`.
- No addon is loaded or imported; a project that enables addons is checked for its vanilla languages only, with one
  warning per skipped language on stderr. The run is not recorded in the history (plan 18 §6.1, ADD-16).
- Accepted with `--help`, `--version`, `--completion` and `--paths` (no effect on the first two; the last two list no
  addon).

### 24.2 Command addons

```text
jccs addons [--list | --show <name> | --check [<name>] | --test [<name>] [--list]] [--json]
jccs addons --test [<name>] [--filter <pattern>] [-f <format>] [-o <path>] [--seed <n>] [--timeout <seconds>]
```

| Flag             | Value                    | Default         | Effect                                                                                                   |
|------------------|--------------------------|-----------------|----------------------------------------------------------------------------------------------------------|
| `--list`         | -                        | action          | Every installed addon: name, version, source, API, state for this project; with `--test`, the test cases |
| `--show`         | `<name>`                 | -               | One addon: manifest, languages, config keys, rulesets, presets, rules count, install command             |
| `--check`        | `[<name>]` (operand)     | every installed | Full load (references, rulesets, presets); exit 3 on a broken addon                                      |
| `--test`         | `[<name>]` (operand)     | every installed | Shipped checks: manifest, rule examples, native suppression examples, `selftest` cases (ADD-21)          |
| `--json`         | -                        | off             | JSON on stdout (`ADDONS_SCHEMA_VERSION = 1`); with `--test`, the JSON test report                        |
| `--filter`       | `<pattern>`              | none            | With `--test`: test IDs matching a glob, or a group (`addons/sample/rules`)                              |
| `-f`, `--format` | enum `text\|json\|junit` | `text`          | With `--test`: report format, as `jccs test`                                                             |
| `-o`, `--output` | path                     | stdout          | With `--test`: report file                                                                               |
| `--seed`         | int                      | none            | With `--test`: reproducible order                                                                        |
| `--timeout`      | seconds > 0              | none            | With `--test`: per-test budget                                                                           |

| ID  | Rule                                                                                                                      | Result                                                                                             | Status      |
|-----|---------------------------------------------------------------------------------------------------------------------------|----------------------------------------------------------------------------------------------------|-------------|
| A1  | two of `--list`, `--show`, `--check`, or two of `--show`, `--check`, `--test`                                             | exit 2 (`ADDONS_EXCLUSIVE_GROUPS`); `--list` with `--test` lists the test cases                    | implemented |
| A2  | `--show`, `--check` or `--test` with a name that is not installed                                                         | exit 2 with the installed addons and the install command                                           | implemented |
| A3  | `--check` finds an invalid or broken addon, or `--show` names an invalid one                                              | exit 3; every addon is still checked                                                               | implemented |
| A4  | `--no-addons` or `JCCS_DISABLE_ADDONS=1`                                                                                  | `--list` shows the state `disabled`; `--show`, `--check`, `--test` exit 2 (they import addon code) | implemented |
| A5  | No project (outside a project)                                                                                            | allowed: states `enabled` and `missing` are not shown                                              | implemented |
| A6  | Invalid project config                                                                                                    | exit 3; unreadable, exit 4                                                                         | implemented |
| A7  | `--test` with a failing case                                                                                              | exit 84 (like `jccs test`); every case still runs                                                  | implemented |
| A8  | an addon name without `--check` or `--test`, or more than one name                                                        | exit 2                                                                                             | implemented |
| A9  | `--filter`, `-f`, `-o`, `--seed`, `--timeout` without `--test`; `--seed` or `--timeout` with `--list`; `-f` with `--json` | exit 2                                                                                             | implemented |

- `--check` takes an optional value; since `FlagSpec` has no optional value (section 27), `--check` alone checks
  every addon and the name is an operand: `jccs addons --check python` (the handler checks the count). `--test` works
  the same way.
- Read-only: writes nothing, records nothing (except the report file of `--test -o`). Exit codes: 0 shown, 1, 2, 3,
  4 (project config unreadable), 130, and 84 for `--test` only. Addons turned off on this machine (`[addons] disable`
  of the global config) are skipped by `--test` with a notice.

### 24.3 Changes to existing commands

| Command                                   | Flag or value                | Rule                                                                                                                                                                            |
|-------------------------------------------|------------------------------|---------------------------------------------------------------------------------------------------------------------------------------------------------------------------------|
| `rule`                                    | `--language <language>`      | Only with `--create` (else exit 2); a language no loaded package provides exits 2 with the install hint; writes a schema 4 rule with `language =` (plan 21)                     |
| `rule`                                    | `--delete` on an addon rule  | exit 2, like a built-in rule; hint `--disable`; `--set` and `--reset` write the project config of any rule                                                                      |
| `rule`                                    | `--category`                 | Planned: accepts qualified categories (`python:naming`); built: a bare category name, matched in every set                                                                      |
| `info`                                    | `--addons`                   | Query flag, exclusive with the other query flags; one line per installed addon (`name version state api`); `--json` gains `addons`                                              |
| `stats`                                   | `--by language`              | New section value (section 12)                                                                                                                                                  |
| `check`, `watch`                          | selectors                    | `-R/--only` and `-S` take qualified names (`jccs:epitech/functions/*`, `python:*`, `language:python`) or codes; bare 2.x IDs exit 2 with the qualified suggestion (SET-04, K43) |
| `check`, `watch`, `ui`, `rule`, `explain` | `--ruleset <[language=]set>` | Repeatable; selects the ruleset of a language for the run (plan 22, SET-13); unknown set exit 2 with the sets of the language (K42)                                             |
| `rule`                                    | `--list-rulesets`            | Query flag: every ruleset of every loaded language (package, language, title, prefix, default, selected)                                                                        |
| `stats`                                   | `--by ruleset`               | New section value                                                                                                                                                               |
| `test`                                    | -                            | Unchanged: vanilla self-test only; addons are tested with `jccs addons --test` (ADD-21)                                                                                         |
| `init`                                    | `--preset <addon>:<name>`    | Writes the preset and enables its addon (plan 16, REG-12)                                                                                                                       |
| `--paths`                                 | -                            | Planned: lists the location of each enabled addon; built: no addon entry                                                                                                        |

## 25. Risks

| Risk                                                   | Mitigation                                                       |
|--------------------------------------------------------|------------------------------------------------------------------|
| Flag count (about 120 with 2.2.0) overwhelms users     | Grouped help; `--ci` bundle; every command works with zero flags |
| Inventory and implementation drift                     | Generated reference, `Docs` JarTest group, `flags-status.xit`    |
| Exit-code semantics misread by CI authors              | One table (section 20); `--exit-zero` limited to 84              |
| Same long name with different meanings across commands | Audit F13 to F17; help line names the unit                       |
| Conflict rules spread over handlers                    | One test per K, W, E, ST, SC, H, D, I, U, P row (plan 11)        |

## 26. Decisions

| ID       | Topic                       | Decision                                                                                                                                                  | Status              |
|----------|-----------------------------|-----------------------------------------------------------------------------------------------------------------------------------------------------------|---------------------|
| `CLI-01` | Parser                      | In-house parser over a declarative spec (`sources/cli/`); argparse, click, typer rejected                                                                 | implemented         |
| `CLI-02` | Global flag placement       | Before the command; `-h`, `--help`, `--no-color` also after it                                                                                            | implemented         |
| `CLI-03` | Default command             | None; no command prints usage on stderr, exit 2                                                                                                           | implemented         |
| `CLI-04` | Exit-code table             | Extended table (section 20), keeping 84 for findings                                                                                                      | implemented         |
| `CLI-05` | Rule selector syntax        | CLI: `<category> <rule>` pairs with `*`; config: `cat/rule`, codes, aliases, check selectors                                                              | superseded (SET-04) |
| `CLI-06` | Positional paths            | `check [PATH ...]`                                                                                                                                        | implemented         |
| `CLI-07` | `--report` form             | Repeatable `[FORMAT:]PATH`                                                                                                                                | implemented         |
| `CLI-08` | Stream discipline           | Payload on stdout, everything else on stderr                                                                                                              | implemented         |
| `CLI-09` | Environment mapping         | `JCCS_<LONG>` for non-destructive flags                                                                                                                   | proposed            |
| `CLI-10` | `rule` structure            | Mutually exclusive action flags                                                                                                                           | implemented         |
| `CLI-11` | `--exit-zero` scope         | Masks exit 84 only                                                                                                                                        | implemented         |
| `CLI-12` | `--strict` meaning          | `--fail-on info` plus heuristic review items counted                                                                                                      | implemented         |
| `CLI-13` | `-j` assignment             | Give `-j` to `--parallel`: rejected, `-j` stays `--json-log`                                                                                              | rejected            |
| `CLI-14` | `--summary-only` vs silent  | Separate: report content vs console                                                                                                                       | implemented         |
| `CLI-15` | `--min-severity` (2.1.0)    | Display filter after the outcome; counted diagnostics always shown                                                                                        | implemented         |
| `CLI-16` | `--parallel`, `--timeout`   | `--parallel` built in 3.3.0, `--timeout` in 3.6.0 (whole-run budget, exit 5)                                                                              | implemented         |
| `CLI-17` | `--baseline`                | Declared, refused with exit 2 until plan 06 baselines exist                                                                                               | accepted            |
| `CLI-18` | Unlisted check rules        | K31 to K38 record the rules the code enforces                                                                                                             | implemented         |
| `CLI-19` | 2.2.0 display flags         | `--explain`, `--since-last`, `--group-by`, `--top` with K20 to K30                                                                                        | implemented         |
| `CLI-20` | Display pipeline            | Outcome, min-severity, since-last, group-by, top, explain, render; exit code first                                                                        | implemented         |
| `CLI-21` | Interactive fixing          | `-i`, `--interactive`, requires `--fix` and a TTY (K16 to K19)                                                                                            | implemented         |
| `CLI-22` | History opt-out             | `--no-history` and config `history`; exclusions of section 19.3                                                                                           | implemented         |
| `CLI-23` | New commands                | `watch`, `explain`, `stats`, `score`, `history`, `doctor`, `init`, `ui`, `prompt` as commands                                                             | implemented         |
| `CLI-24` | Shared selection            | Project selection set of section 9 with the `check` rules                                                                                                 | implemented         |
| `CLI-25` | Rule IDs per command        | Prefixes W, E, ST, SC, H, D, I, U, P, and A for `addons`                                                                                                  | implemented         |
| `CLI-26` | JSON flag                   | `--json` for every 2.2.0 command except `watch`, which shares `-f text\|json`; `init`, `prompt` and `ui` have none                                        | partial             |
| `CLI-27` | `--ci` scope                | `check` only; unknown to `watch` and `ui`                                                                                                                 | implemented         |
| `CLI-28` | Short flags of new commands | Only `-i` is new; `-r -c -e -R -s -f -o -p -y` reused with their existing meaning                                                                         | implemented         |
| `CLI-29` | `test --timeout`            | Per-test budget through POSIX interval timers                                                                                                             | implemented         |
| `CLI-30` | `--changed-only :staged`    | Index of git as the changed set (hooks)                                                                                                                   | implemented         |
| `CLI-31` | `history` graph series      | `--graph` without value; `--metric <counted\|score\|severity>` requires `--graph`                                                                         | implemented         |
| `CLI-32` | Addon kill switch           | Global inherited `--no-addons` (ADD-16); same effect as `JCCS_DISABLE_ADDONS=1`                                                                           | implemented         |
| `CLI-33` | `addons` command            | Read-only `jccs addons` with `--list`, `--show`, `--check`, `--test`, `--json`; rules A1 to A9; exits 0, 1, 2, 3, 4, and 84 for `--test` (ADD-09, ADD-21) | implemented         |
| `CLI-34` | Addon flags                 | `rule --create --language`, `info --addons`, `stats --by language`, qualified selectors (section 24.3)                                                    | implemented         |
| `CLI-35` | Addon environment and exits | `JCCS_DISABLE_ADDONS`, `JCCS_ADDON_PATH` have no `JCCS_<LONG>` flag form; a missing enabled addon exits 4 (ADD-18)                                        | implemented         |
| `CLI-36` | `watch` screen              | Alternate screen redrawn after each run, last frame reprinted on the normal screen at stop (WATCH-17)                                                     | implemented         |
| `CLI-37` | `watch` refused flags       | `check` flags watch refuses are not declared: unknown flag, exit 2; `-f` keeps its own message (WATCH-18)                                                 | implemented         |
| `CLI-38` | `watch --group-by`, `--top` | Declared, refused as not available yet until `check` has them (WATCH-20)                                                                                  | superseded (CLI-39) |
| `CLI-39` | `watch --group-by`, `--top` | Shared with `check` once it has them: same layout each run, W6 as K20 (WATCH-21)                                                                          | implemented         |

## 27. Invariants and limits

INVARIANT: the exit code of `check` never depends on the global directory, the history or a display flag (plan 13).
INVARIANT: `explain`, `prompt`, `history`, `stats`, `score`, `doctor` write nothing without a write flag (`score
           --badge`).
INVARIANT: `watch` and `ui` never apply a fix without an explicit user action; every fix goes through the journal.
INVARIANT: `--interactive` writes exactly the accepted edits, and `--rollback` restores them.
INVARIANT: no letter is used twice as a short flag inside one command (sources/cli/arguments.py:CommandSpec).
INVARIANT: `jccs addons` and `--no-addons` never write and never import code of an addon that is not checked
           (plan 18 §5.2).
LIMIT:     `FlagSpec` has no optional value; `history --graph` takes none and `--metric` carries the series (CLI-31).
LIMIT:     `score --fail-under` uses `non_negative_int` and its handler refuses values above 100 (exit 2).
LIMIT:     `CommandSpec.operands` has no count (`single_operand` only shapes the help); `explain` (exactly one), `ui`
           and `addons` (at most one) check it in the handler.
LIMIT:     `rule -c` and `rule -s` keep meanings that differ from `check -c` and `check -s` (F2).
LIMIT:     `addons --check [<name>]` and `--test [<name>]` take the name as an operand, since `FlagSpec` has no
           optional value.
LIMIT:     the `FlagSpec.since` of the `watch` flags taken from `check` keeps the `check` release when it is set
           (`--min-severity`, `--cache`, `--no-cache` say 2.1.0, before `watch` existed).
TODO:      one end-to-end test per row of sections 4.4, 4.5 and 10 to 18 (plan 11).
TODO:      `JCCS_<LONG>` environment table as generated documentation once CLI-09 is accepted.
TODO:      `--baseline` (CLI-17), and K24 with it; `--baseline` stays in `UNAVAILABLE_FLAGS` (exit 2).
TODO:      warning on stderr for `check -S` on a rule that is not active (K13); only the `ui` Run panel warns today.
TODO:      `--json` for `init`, `prompt` and `ui`, or a narrower CLI-26.
TODO:      `rule --category` with a qualified category (`python:naming`) and the addon entries of `--paths`
           (section 24.3).

## 28. Open questions

1. `--interactive` with a non-`text` `-f` on stdout: the prompts share the terminal with the report. Refuse (exit 2)
   or require `--output`? The 2.2.0 code allows it: the questions go to stderr and the report follows the session.
2. `stats --fail-on` and `--min-severity` decide what counts in the statistics, while `check --min-severity` only
   hides. Keep the same names with a different role?
3. Should `--stdin-filelist` paths and `--changed-only` include untracked files by default?
4. Do we want `jccs help <command>` in addition to `--help`?
