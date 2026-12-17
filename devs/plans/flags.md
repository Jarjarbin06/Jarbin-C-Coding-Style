# Flag inventory

Code:    sources/constants.py
Plans:   02-cli-specification.md, 18-addon-system.md, flags-status.xit
Checked: 2026-12-17
Status:  partial
Version: 2.0.0
Prefix:  -

Every command and flag of `jccs`, one table per command, with the release that ships it.

## 1. Purpose

This page is the inventory: short and long names, arguments, name, one-line description, release. Types, defaults,
config keys, conflicts and exit codes are in `02-cli-specification.md`; the build status of each flag is in
`flags-status.xit`.

- Rows match `sources/constants.py:ROOT_COMMAND`. Descriptions summarise the `FlagSpec` descriptions, which
  `jccs <command> --help` and `docs/reference/flags.md` print in full.
- The `Since` column is `FlagSpec.since`, `2.0.0` when unset. In `watch`, it is the release that added the flag to
  `watch` (the `FlagSpec.since` of `--min-severity`, `--cache` and `--no-cache` there still says 2.1.0).
- Every flag listed is built, except `check --baseline`: declared, refused with exit 2 (`UNAVAILABLE_FLAGS`).
- Every flag that names one rule takes a qualified rule ID or a code instead of `<category> <rule>` since 3.0.0
  (plan 22, SET-04): `rule --show jccs:epitech/functions/number_of_lines`, `rule --set C-F4 max_lines 25`.

## 2. Global (no command)

| Short | Long              | Arguments           | Name             | Description                                                               | Since |
|-------|-------------------|---------------------|------------------|---------------------------------------------------------------------------|-------|
| `-h`  |                   |                     | Usage            | Print short usage line and exit                                           | 2.0.0 |
|       | `--help`          |                     | Help             | Print full help documentation and exit                                    | 2.0.0 |
| `-v`  | `--version`       |                     | Version          | Print program name, version, author and exit                              | 2.0.0 |
|       | `--no-color`      |                     | No Color         | Disable ANSI colors globally, inherited by every subcommand               | 2.0.0 |
|       | `--no-addons`     |                     | No Addons        | Load no addon for this run (like `JCCS_DISABLE_ADDONS=1`); inherited      | 3.0.0 |
|       | `--completion`    | `<bash\|zsh\|fish>` | Shell Completion | Print a shell completion script to stdout                                 | 2.0.0 |
|       | `--paths`         |                     | Show Paths       | Print the resolved config, rule and log directories in use                | 2.0.0 |
|       | `--clean`         |                     | Clean            | Remove cache, logs, fix journals and status of `.JCCS`; inherited         | 2.2.0 |
|       | `--clean-all`     |                     | Clean All        | Back up `.JCCS` to the global folder, then remove it (asks); alone        | 2.2.0 |
|       | `--restore`       | `<project>`         | Restore          | Copy the latest `--clean-all` backup of a project into `.JCCS`            | 2.2.0 |
|       | `--clean-backups` | `<project\|all>`    | Clean Backups    | Delete the `--clean-all` backups of a project, or of every project (asks) | 2.2.0 |

`--clean-all` is not inherited since 3.0.0: it runs alone, never with a command.

## 3. Command check

Operands: `[PATH ...]`, files or directories to check (2.0.0).

| Short | Long                | Arguments                            | Name                  | Description                                                                                            | Since |
|-------|---------------------|--------------------------------------|-----------------------|--------------------------------------------------------------------------------------------------------|-------|
| `-r`  | `--root`            | `<path>`                             | Root                  | Root directory to analyze                                                                              | 2.0.0 |
| `-e`  | `--exclude`         | `<path> ...`                         | Exclude               | Exclude one or more paths from scanning                                                                | 2.0.0 |
| `-R`  | `--only`            | `<selector> ...`                     | Select Rules          | Restrict this run to rules: qualified IDs, groups (`jccs:epitech/functions/*`), codes, code patterns   | 2.0.0 |
| `-S`  | `--override`        | `<rule> <arg> <value>`               | Override Argument     | Override a rule argument for this run only, not persisted (rule: qualified ID or code)                 | 2.0.0 |
|       | `--ruleset`         | `<[language=]set>`                   | Ruleset               | Ruleset of a language for this run (repeatable); wins over `[rulesets]`                                | 3.0.0 |
| `-s`  | `--silent`          |                                      | Silent                | Minimal output (summaries only)                                                                        | 2.0.0 |
|       | `--super-silent`    |                                      | Super Silent          | Only the final result                                                                                  | 2.0.0 |
|       | `--extreme-silent`  |                                      | Extreme Silent        | No output at all                                                                                       | 2.0.0 |
| `-V`  | `--verbose`         |                                      | Verbose               | Debug-level execution output                                                                           | 2.0.0 |
|       | `--super-verbose`   |                                      | Super Verbose         | Full execution trace with timings                                                                      | 2.0.0 |
| `-j`  | `--json-log`        |                                      | JSON Log              | Write the run log in JSON instead of JAR-LOG                                                           | 2.0.0 |
|       | `--no-log`          |                                      | No Log                | Disable log file creation                                                                              | 2.0.0 |
|       | `--show-log`        |                                      | Show Log              | Print the generated log at termination                                                                 | 2.0.0 |
| `-c`  | `--config`          | `<path>`                             | Config File           | Use a specific .ini rule config file/dir instead of defaults                                           | 2.0.0 |
| `-f`  | `--format`          | `<text\|json\|junit\|sarif\|github>` | Output Format         | Report format written to stdout or to --output                                                         | 2.0.0 |
| `-o`  | `--output`          | `<path>`                             | Output File           | Write the report to a file instead of stdout                                                           | 2.0.0 |
|       | `--report`          | `[<format>:]<path>`                  | Extra Report          | Write an extra report file; without FORMAT the extension decides; repeatable                           | 2.0.0 |
|       | `--ci`              |                                      | CI Mode               | Bundle: no-color, non-interactive, deterministic exit codes                                            | 2.0.0 |
|       | `--fail-on`         | `<info\|minor\|major\|fatal>`        | Fail Threshold        | Fail only on findings at or above this severity                                                        | 2.0.0 |
|       | `--min-severity`    | `<info\|minor\|major\|fatal>`        | Minimum Severity      | Hide diagnostics below this severity from the output and the reports (verdict and exit code unchanged) | 2.1.0 |
|       | `--max-errors`      | `<n>`                                | Error Budget          | Allow up to N counted findings before failing (progressive adoption)                                   | 2.0.0 |
|       | `--changed-only`    | `<git-ref\|:staged>`                 | Changed Files Only    | Report only on files changed since a git ref, or `:staged` for the index                               | 2.0.0 |
|       | `--baseline`        | `<path>`                             | Baseline File         | Ignore known findings listed in a baseline file (declared, refused: exit 2)                            | 2.0.0 |
|       | `--summary-only`    |                                      | Summary Only          | Print just the pass/fail summary line                                                                  | 2.0.0 |
|       | `--strict`          |                                      | Strict Mode           | Count heuristic review items toward failure                                                            | 2.0.0 |
|       | `--include`         | `<glob> ...`                         | Include               | Only scan files matching the given glob(s)                                                             | 2.0.0 |
| `-p`  | `--parallel`        | `<n\|auto>`                          | Parallel Jobs         | Worker processes that check the files (default auto, serial for a small run); 1 runs in one process    | 3.3.0 |
|       | `--timeout`         | `<seconds>`                          | Timeout               | Stop checking files after this many seconds; the files left are reported and the run exits 5           | 3.6.0 |
|       | `--cache`           | `<dir>`                              | Cache Directory       | Reuse the results of unchanged files from this cache directory (turns the cache on under --ci)         | 2.1.0 |
|       | `--no-cache`        |                                      | No Cache              | Analyse every file again, without reading or writing the result cache                                  | 2.1.0 |
|       | `--show-suppressed` |                                      | Show Suppressed       | Also list the findings an inline directive suppresses, with its reason; they never count               | 3.5.0 |
|       | `--no-suppressions` |                                      | No Suppressions       | Honour no inline suppression directive (audits); the run is not recorded in the history                | 3.5.0 |
|       | `--explain`         |                                      | Explain               | Print why each shown diagnostic matters and the jccs explain command (text, json, sarif and html)      | 2.2.0 |
|       | `--since-last`      |                                      | Since Last Run        | Show only the diagnostics that are new since the last full run, with New and Fixed counts              | 2.2.0 |
|       | `--group-by`        | `<file\|rule\|severity>`             | Group By              | Group the text report by file, rule or severity                                                        | 2.2.0 |
|       | `--top`             | `<n>`                                | Top Groups            | Show only the N largest groups of the text report                                                      | 2.2.0 |
| `-i`  | `--interactive`     |                                      | Interactive Fix       | With --fix, ask before applying each safe fix                                                          | 2.2.0 |
|       | `--no-history`      |                                      | No History            | Do not record this run in the history of ~/.JCCS-global                                                | 2.2.0 |
|       | `--stdin-filelist`  |                                      | Read Files From Stdin | Read the list of files to scan from stdin (one per line)                                               | 2.0.0 |
|       | `--null`            |                                      | NUL Separated         | With --stdin-filelist, paths are separated by NUL characters                                           | 2.0.0 |
|       | `--stdin`           |                                      | Stdin Buffer          | Analyse the content read from stdin as the file named by --stdin-filename                              | 2.0.0 |
|       | `--stdin-filename`  | `<path>`                             | Stdin File Name       | Path the --stdin content belongs to                                                                    | 2.0.0 |
|       | `--max-annotations` | `<n>`                                | Annotation Cap        | With the github format, emit at most N annotations (most severe first)                                 | 2.0.0 |
|       | `--exit-zero`       |                                      | Force Exit Zero       | Always exit 0, whatever the findings                                                                   | 2.0.0 |
|       | `--fix`             |                                      | Auto-fix              | Apply the safe fixes (whitespace and layout only) and rewrite the files                                | 2.0.0 |
|       | `--diff`            |                                      | Show Fix Diff         | With --fix, print a unified diff instead of writing changes                                            | 2.0.0 |
|       | `--no-backup`       |                                      | No Fix Journal        | With --fix, do not save the original files in a fix journal (.JCCS/fix-journal/)                       | 2.0.0 |
|       | `--unsafe-fixes`    |                                      | Unsafe Fixes          | With --fix, also apply the unsafe fixes (checks with fix = unsafe: they may change tokens)             | 3.0.0 |
|       | `--rollback`        | `<id\|latest>`                       | Rollback Fixes        | Restore the files of a fix journal; files edited since the fix are kept                                | 2.0.0 |

`-p` and `--timeout` were declared, and refused, from 2.0.0 until the release in `Since`.

## 4. Command rule

| Short | Long              | Arguments              | Name               | Description                                                                                  | Since |
|-------|-------------------|------------------------|--------------------|----------------------------------------------------------------------------------------------|-------|
| `-l`  | `--list`          |                        | List Rules         | Show all categories, rules and configurable arguments                                        | 2.0.0 |
| `-c`  | `--create`        | `<category> <name>`    | Create Rule        | Generate a new custom rule .ini with every available customization field present             | 2.0.0 |
|       | `--show`          | `<rule>`               | Show Rule          | Display one rule's full config and metadata                                                  | 2.0.0 |
| `-s`  | `--set`           | `<rule> <arg> <value>` | Set Default        | Persist an argument value into the project config                                            | 2.0.0 |
|       | `--enable`        | `<rule>`               | Enable Rule        | Turn a rule on by default (a rule of another ruleset joins the run alone)                    | 2.0.0 |
|       | `--disable`       | `<rule>`               | Disable Rule       | Turn a rule off by default                                                                   | 2.0.0 |
|       | `--delete`        | `<rule>`               | Delete Rule        | Remove a custom rule definition                                                              | 2.0.0 |
|       | `--validate`      | `<path>`               | Validate Rule File | Check a rule file: syntax, schema, location, code prefix, clashes, references, examples      | 2.0.0 |
|       | `--language`      | `<language>`           | Rule Language      | With --create: language of the new rule (schema 4 `language =`)                              | 3.0.0 |
|       | `--category`      | `<name>`               | Filter by Category | Scope --list/--search to one category                                                        | 2.0.0 |
|       | `--json`          |                        | JSON Output        | Emit rule listing/details as JSON                                                            | 2.0.0 |
|       | `--reset`         | `<rule>`               | Reset Rule         | Remove the project settings of a rule; re-render a custom rule file from its template        | 2.0.0 |
|       | `--duplicate`     | `<rule>`               | Duplicate Rule     | Copy a rule of any ruleset into the project as `project:<category>/<name>`, code `PRJ-...`   | 2.0.0 |
|       | `--export`        | `<rule> <path>`        | Export Rule        | Write a rule's current config out to a given path                                            | 2.0.0 |
|       | `--import`        | `<path>`               | Import Rule        | Add a rule from an external .ini file                                                        | 2.0.0 |
|       | `--search`        | `<keyword>`            | Search Rules       | Find rules by keyword in their name or description                                           | 2.0.0 |
|       | `--list-rulesets` |                        | List Rulesets      | Every ruleset of every loaded language (package, language, title, prefix, default, selected) | 3.0.0 |
|       | `--ruleset`       | `<[language=]set>`     | Ruleset            | Ruleset of a language for the states shown (repeatable)                                      | 3.0.0 |

`<rule>` is a qualified rule ID or a code. `--category` scopes `--list` and `--search` only (plan 02 section 5).

## 5. Command info

| Short | Long            | Arguments | Name                  | Description                                                    | Since |
|-------|-----------------|-----------|-----------------------|----------------------------------------------------------------|-------|
|       | `--version`     |           | Version               | Print program version                                          | 2.0.0 |
|       | `--json`        |           | JSON Output           | Emit version, author, contact, build, rule counts as JSON      | 2.0.0 |
|       | `--author`      |           | Author                | Print author name only                                         | 2.0.0 |
|       | `--contact`     |           | Contact               | Print contact email only                                       | 2.0.0 |
|       | `--build`       |           | Build Info            | Print build date, commit hash, compiler/runtime info           | 2.0.0 |
|       | `--rules-count` |           | Rules Count           | Print number of available categories/rules                     | 2.0.0 |
|       | `--plain`       |           | Plain Text            | Force uncolored single-line output for log scraping            | 2.0.0 |
|       | `--schema`      |           | Report Schema         | Print the JSON schema used by `check --format json`            | 2.0.0 |
|       | `--config-path` |           | Config Path           | Print the resolved config/rule path(s) in effect               | 2.0.0 |
|       | `--check-env`   |           | Environment Preflight | Verify runtime dependencies and environment setup              | 2.0.0 |
|       | `--license`     |           | License               | Print license information                                      | 2.0.0 |
|       | `--addons`      |           | Addons                | Print one line per installed addon (name, version, state, API) | 3.0.0 |

## 6. Command update

| Short | Long         | Arguments        | Name          | Description                                             | Since |
|-------|--------------|------------------|---------------|---------------------------------------------------------|-------|
|       | `--check`    |                  | Check Only    | Check for an available update without installing        | 2.0.0 |
|       | `--channel`  | `<stable\|beta>` | Channel       | Choose the update channel                               | 2.0.0 |
| `-y`  | `--yes`      |                  | Assume Yes    | Skip the confirmation prompt                            | 2.0.0 |
|       | `--json`     |                  | JSON Output   | Report update availability/result as JSON               | 2.0.0 |
|       | `--pin`      | `<version>`      | Pin Version   | Lock the installation to a specific version             | 2.0.0 |
|       | `--rollback` |                  | Rollback      | Revert to the previously installed version              | 2.0.0 |
|       | `--notes`    |                  | Release Notes | Print the changelog for the latest (or --pin'd) version | 2.0.0 |

## 7. Command test

| Short | Long        | Arguments             | Name             | Description                                              | Since |
|-------|-------------|-----------------------|------------------|----------------------------------------------------------|-------|
|       | `--filter`  | `<pattern>`           | Filter Tests     | Run only tests matching a name pattern                   | 2.0.0 |
| `-f`  | `--format`  | `<text\|json\|junit>` | Report Format    | Choose test report format for CI dashboards              | 2.0.0 |
| `-o`  | `--output`  | `<path>`              | Output File      | Write the test report to a file                          | 2.0.0 |
|       | `--list`    |                       | List Tests       | List available internal test suites without running them | 2.0.0 |
|       | `--seed`    | `<n>`                 | Seed             | Seed for reproducible randomized test ordering           | 2.0.0 |
|       | `--timeout` | `<seconds>`           | Per-test Timeout | Fail a test if it exceeds this duration                  | 2.0.0 |

## 8. Command watch

Operands: `[PATH ...]` (2.2.0). Implemented in `sources/constants.py:WATCH_FLAGS`: the `check` flags named by
`WATCH_SHARED_FLAGS`, then the own flags, with these differences:

- `-f` takes `text` or `json` only (`sources/cli/converters.py:watch_format`); another value exits 2 with the hint
  to write other formats with `--report FORMAT:PATH`.
- `--group-by <key>` and `--top <n>` behave as in `check`, at every run (plan 14, WATCH-21; plan 02, CLI-39).
- `--on-change` also sets `JCCS_COUNTED`.
- `--help` lists the shared `check` flags first, in their `check` order, then the own flags.

| Short | Long                | Arguments                     | Name               | Description                                                                              | Since |
|-------|---------------------|-------------------------------|--------------------|------------------------------------------------------------------------------------------|-------|
| `-r`  | `--root`            | `<path>`                      | Root               | Root directory to analyze                                                                | 2.2.0 |
| `-e`  | `--exclude`         | `<path> ...`                  | Exclude            | Exclude one or more paths from scanning                                                  | 2.2.0 |
| `-R`  | `--only`            | `<selector> ...`              | Select Rules       | Restrict the runs to rules: qualified IDs, groups, codes, code patterns                  | 2.2.0 |
|       | `--ruleset`         | `<[language=]set>`            | Ruleset            | Ruleset of a language for every run (repeatable)                                         | 3.0.0 |
| `-s`  | `--silent`          |                               | Silent             | Minimal output (summaries only)                                                          | 2.2.0 |
| `-c`  | `--config`          | `<path>`                      | Config File        | Use a specific .ini config file/dir instead of defaults                                  | 2.2.0 |
| `-f`  | `--format`          | `<text\|json>`                | Output Format      | Text screen, or one JSON object per run (newline-delimited)                              | 2.2.0 |
|       | `--report`          | `[<format>:]<path>`           | Extra Report       | Write a report file, rewritten after each run                                            | 2.2.0 |
|       | `--fail-on`         | `<info\|minor\|major\|fatal>` | Fail Threshold     | Severity that makes a run FAILED                                                         | 2.2.0 |
|       | `--min-severity`    | `<info\|minor\|major\|fatal>` | Minimum Severity   | Hide diagnostics below this severity                                                     | 2.2.0 |
|       | `--max-errors`      | `<n>`                         | Error Budget       | Allow up to N counted findings before a run is FAILED                                    | 2.2.0 |
|       | `--changed-only`    | `<git-ref\|:staged>`          | Changed Files Only | Report only on files changed since a git ref                                             | 2.2.0 |
|       | `--summary-only`    |                               | Summary Only       | Print just the summary of each run                                                       | 2.2.0 |
|       | `--strict`          |                               | Strict Mode        | Count heuristic review items toward failure                                              | 2.2.0 |
|       | `--include`         | `<glob> ...`                  | Include            | Only scan files matching the given glob(s)                                               | 2.2.0 |
| `-p`  | `--parallel`        | `<n\|auto>`                   | Parallel Jobs      | Worker processes that check the files of each run                                        | 3.3.0 |
|       | `--cache`           | `<dir>`                       | Cache Directory    | Reuse the results of unchanged files from this cache directory                           | 2.2.0 |
|       | `--no-cache`        |                               | No Cache           | Analyse every file again on each run                                                     | 2.2.0 |
|       | `--show-suppressed` |                               | Show Suppressed    | List the suppressed findings of each run, with their directive                           | 3.5.0 |
|       | `--no-suppressions` |                               | No Suppressions    | Every run honours no inline suppression directive                                        | 3.5.0 |
|       | `--explain`         |                               | Explain            | Print why each shown diagnostic matters                                                  | 2.2.0 |
|       | `--group-by`        | `<file\|rule\|severity>`      | Group By           | Group the text report by file, rule or severity                                          | 2.2.0 |
|       | `--top`             | `<n>`                         | Top Groups         | Show only the N largest groups                                                           | 2.2.0 |
|       | `--interval`        | `<seconds>`                   | Poll Interval      | Seconds between two scans for changes (0.1 to 10, default 0.5)                           | 2.2.0 |
|       | `--debounce`        | `<seconds>`                   | Debounce           | Seconds of quiet before a re-run (0 to 5, default 0.2)                                   | 2.2.0 |
|       | `--no-clear`        |                               | No Clear           | Do not clear the screen before each run                                                  | 2.2.0 |
|       | `--notify`          |                               | Notify             | Send a desktop notification after a run                                                  | 2.2.0 |
|       | `--notify-on`       | `<change\|new\|always>`       | Notify On          | When to notify: counted set changed, new findings, or every run                          | 2.2.0 |
|       | `--on-change`       | `<command>`                   | On Change          | Run a shell command after each check, with JCCS_EXIT, JCCS_COUNTED, JCCS_NEW, JCCS_FIXED | 2.2.0 |

## 9. Command explain

Operands: `<code>`, one rule code, qualified rule ID, alias, check selector, custom rule code or internal code (2.2.0;
qualified IDs since 3.0.0).

| Short | Long            | Arguments          | Name         | Description                                                                         | Since |
|-------|-----------------|--------------------|--------------|-------------------------------------------------------------------------------------|-------|
|       | `--list`        |                    | List Codes   | Print every code with its title, one per line                                       | 2.2.0 |
|       | `--json`        |                    | JSON Output  | Print the explanation (or the list) as JSON                                         | 2.2.0 |
|       | `--examples`    |                    | All Examples | Show every example of the rule, untruncated, instead of the first bad and good ones | 2.2.0 |
|       | `--no-examples` |                    | No Examples  | Show no example                                                                     | 2.2.0 |
| `-c`  | `--config`      | `<path>`           | Config File  | Configuration file (or directory) whose values are shown as the effective ones      | 2.2.0 |
| `-r`  | `--root`        | `<path>`           | Root         | Directory where the project discovery starts (default: the current directory)       | 2.2.0 |
|       | `--ruleset`     | `<[language=]set>` | Ruleset      | Ruleset of a language for the effective values shown and for --list (repeatable)    | 3.0.0 |

## 10. Command stats

No operands: `stats` shows the last full `check` of the project, read from its snapshot; it never analyses
(plan 13 INS-22).

| Short | Long             | Arguments                                                        | Name             | Description                                                                                      | Since |
|-------|------------------|------------------------------------------------------------------|------------------|--------------------------------------------------------------------------------------------------|-------|
| `-r`  | `--root`         | `<path>`                                                         | Root             | Project whose last recorded check is shown                                                       | 2.2.0 |
|       | `--by`           | `<rule\|file\|category\|ruleset\|language\|directory\|severity>` | Section          | Show only this section (repeatable); the totals are always shown                                 | 2.2.0 |
|       | `--top`          | `<n>`                                                            | Rows             | Rows per section (the severities section is never cut)                                           | 2.2.0 |
|       | `--all-rows`     |                                                                  | All Rows         | Also list the rules, files, categories and folders that have no failing finding (always in JSON) | 2.2.0 |
|       | `--graph`        |                                                                  | Graph            | Draw each section as horizontal bars (failing findings, then the others) instead of a table      | 2.2.0 |
|       | `--json`         |                                                                  | JSON Output      | Print the statistics as JSON                                                                     | 2.2.0 |
|       | `--fail-on`      | `<info\|minor\|major\|fatal>`                                    | Fail Threshold   | Lowest severity of a counted finding (default: the one of the recorded check)                    | 2.2.0 |
|       | `--min-severity` | `<info\|minor\|major\|fatal>`                                    | Minimum Severity | Lowest severity entering the section tables (raised no higher than --fail-on)                    | 2.2.0 |

The `--by` values `ruleset` and `language` exist since 3.0.0 (findings per ruleset and per language of the recorded
check, plan 22, plan 13 INS-26).

## 11. Command score

No operands: `score` scores the last full `check` of the project, read from its snapshot; it never analyses
(plan 13 INS-24).

| Short | Long           | Arguments | Name         | Description                                                                 | Since |
|-------|----------------|-----------|--------------|-----------------------------------------------------------------------------|-------|
| `-r`  | `--root`       | `<path>`  | Root         | Project whose last recorded full check is scored                            | 2.2.0 |
|       | `--json`       |           | JSON Output  | Print the score as JSON (conflicts with --shields)                          | 2.2.0 |
|       | `--badge`      | `<path>`  | Badge        | Also write an SVG badge of the score to this file                           | 2.2.0 |
|       | `--shields`    |           | Shields JSON | Print the shields.io endpoint JSON instead of the text                      | 2.2.0 |
|       | `--fail-under` | `<n>`     | Fail Under   | Exit 84 when the score is below N (0 to 100)                                | 2.2.0 |
|       | `--strict`     |           | Strict Mode  | Score as with check --strict: every severity counts, review items weigh 0.5 | 2.2.0 |

Removed before release (plan 13 INS-24): the project selection set (`[PATH ...]`, `-c`, `-e`, `--include`, `-R`,
`--cache`, `--no-cache`) and `--last`.

## 12. Command history

| Short | Long           | Arguments                    | Name         | Description                                                                                  | Since |
|-------|----------------|------------------------------|--------------|----------------------------------------------------------------------------------------------|-------|
| `-r`  | `--root`       | `<path>`                     | Root         | Project whose history is shown                                                               | 2.2.0 |
|       | `--limit`      | `<n>`                        | Limit        | Number of runs (or projects) shown, 0 for all (default 20; with --graph, the terminal width) | 2.2.0 |
|       | `--since`      | `<when>`                     | Since        | Show the runs started since a date (2026-11-01) or a duration (30m, 12h, 7d, 2w)             | 2.2.0 |
|       | `--all-scopes` |                              | All Scopes   | Include partial runs (paths, --changed-only, --only, --include) besides full runs            | 2.2.0 |
|       | `--graph`      |                              | Graph        | Draw a terminal chart of the runs instead of the table                                       | 2.2.0 |
|       | `--metric`     | `<counted\|score\|severity>` | Graph Metric | Value drawn by --graph (default counted; requires --graph)                                   | 2.2.0 |
|       | `--projects`   |                              | Projects     | List every recorded project with its last result                                             | 2.2.0 |
|       | `--forget`     |                              | Forget       | Remove the history of the project (asks for confirmation)                                    | 2.2.0 |
|       | `--all`        |                              | All Projects | With --forget, remove the history of every project                                           | 2.2.0 |
| `-y`  | `--yes`        |                              | Assume Yes   | Do not ask for confirmation before --forget                                                  | 2.2.0 |
|       | `--json`       |                              | JSON Output  | Print the runs, the projects or the forgotten projects as JSON                               | 2.2.0 |

## 13. Command doctor

No operands (plan 16 §4).

| Short | Long           | Arguments                                                              | Name        | Description                                                                                | Since |
|-------|----------------|------------------------------------------------------------------------|-------------|--------------------------------------------------------------------------------------------|-------|
| `-r`  | `--root`       | `<path>`                                                               | Root        | Directory where the project discovery starts (default: the current directory)              | 2.2.0 |
|       | `--only`       | `<install\|environment\|shell\|project\|global\|integrations\|addons>` | Only Group  | Run only this group of checks (repeatable)                                                 | 2.2.0 |
|       | `--offline`    |                                                                        | Offline     | Skip the update check, the only check that uses the network                                | 2.2.0 |
|       | `--json`       |                                                                        | JSON Output | Print the results as JSON                                                                  | 2.2.0 |
|       | `--fix`        |                                                                        | Repair      | Apply the safe local repairs (after a confirmation), ask about each installer, check again | 2.2.0 |
| `-y`  | `--yes`        |                                                                        | Assume Yes  | Do not ask for confirmation before --fix (a repair that runs an installer still asks)      | 2.2.0 |
|       | `--no-install` |                                                                        | No Install  | With --fix, offer no repair that runs an installer or edits a committed file (CI, scripts) | 3.6.0 |

The `--only` group `addons` exists since 3.0.0, `environment` since 3.6.0.

## 14. Command init

| Short | Long                   | Arguments                 | Name               | Description                                                                        | Since |
|-------|------------------------|---------------------------|--------------------|------------------------------------------------------------------------------------|-------|
| `-r`  | `--root`               | `<path>`                  | Root               | Directory to set up (default: current directory; no upward search)                 | 2.2.0 |
|       | `--preset`             | `<preset>`                | Preset             | Preset name, preset file path, or none for the built-in defaults (default epitech) | 2.2.0 |
|       | `--list-presets`       |                           | List Presets       | List the available presets and their source, then exit                             | 2.2.0 |
|       | `--force`              |                           | Force              | Replace an edited jccs.ini, a foreign hook or completion file, after a backup      | 2.2.0 |
|       | `--hooks`              | `<none\|git\|pre-commit>` | Hooks              | Install a git hook or a pre-commit entry (default none)                            | 2.2.0 |
|       | `--install-completion` |                           | Install Completion | Install the completion script of the shell of $SHELL (`--completion` before 3.0.0) | 3.0.0 |
|       | `--install-prompt`     |                           | Install Prompt     | Print how to add the JCCS segment to the prompt (`--prompt` before 3.0.0)          | 3.0.0 |
|       | `--gitignore`          |                           | Gitignore          | Add .JCCS/cache/, .JCCS/logs/, .JCCS/status to .gitignore (default)                | 2.2.0 |
|       | `--no-gitignore`       |                           | No Gitignore       | Leave .gitignore unchanged                                                         | 2.2.0 |
| `-y`  | `--yes`                |                           | Assume Yes         | No wizard: use the flags and the defaults                                          | 2.2.0 |
|       | `--dry-run`            |                           | Dry Run            | Print what would be created, write nothing                                         | 2.2.0 |

## 15. Command ui

Operands: `[PATH]`, the project root (2.2.0).

| Short | Long                | Arguments                                                                                | Name            | Description                                                                 | Since |
|-------|---------------------|------------------------------------------------------------------------------------------|-----------------|-----------------------------------------------------------------------------|-------|
|       | `--screen`          | `<projects\|overview\|findings\|rules\|insights\|history\|fixes\|live\|project\|system>` | Screen          | Tab shown at start (history is an alias of insights)                        | 2.2.0 |
|       | `--watch`           |                                                                                          | Live Mode       | Start in live mode: check again after every file change                     | 2.2.0 |
|       | `--theme`           | `<name>`                                                                                 | Theme           | Color theme (default `[ui] theme`, else `jccs-dark`)                        | 2.2.0 |
|       | `--no-mouse`        |                                                                                          | No Mouse        | Disable mouse support                                                       | 2.2.0 |
| `-c`  | `--config`          | `<path>`                                                                                 | Config File     | Use a specific .ini config file/dir instead of the project one              | 2.2.0 |
|       | `--ruleset`         | `<[language=]set>`                                                                       | Ruleset         | Ruleset of a language for the runs of the session (repeatable)              | 3.0.0 |
|       | `--no-suppressions` |                                                                                          | No Suppressions | Every check of the session honours no inline suppression directive (audits) | 3.5.0 |

## 16. Command prompt

| Short | Long        | Arguments                 | Name    | Description                                 | Since |
|-------|-------------|---------------------------|---------|---------------------------------------------|-------|
|       | `--shell`   | `<bash\|zsh\|fish\|p10k>` | Shell   | Print the prompt snippet for this shell     | 2.2.0 |
|       | `--status`  |                           | Status  | Print the segment of the current directory  | 2.2.0 |
|       | `--symbols` | `<ascii\|unicode\|nerd>`  | Symbols | Symbol set of the segment (default unicode) | 2.2.0 |

## 17. Command addons

`jccs addons` (3.0.0, plan 18 §6.2, plan 02 §24.2): installed addons and their state for the project; read-only.
Operand: `[<name>]`, the addon `--check` or `--test` works on (default: every installed addon).

| Short | Long        | Arguments             | Name        | Description                                                                                     | Since |
|-------|-------------|-----------------------|-------------|-------------------------------------------------------------------------------------------------|-------|
|       | `--list`    |                       | List Addons | List every installed addon: name, version, source, API, state (default); with --test, the tests | 3.0.0 |
|       | `--show`    | `<name>`              | Show Addon  | Show one addon: languages, config keys, rulesets, presets, rules count, install command         | 3.0.0 |
|       | `--check`   |                       | Check Addon | Load every installed addon (or the operand) fully and report broken ones (exit 3)               | 3.0.0 |
|       | `--test`    |                       | Test Addon  | Run the shipped checks of every installed addon (or the operand); exit 84 when one fails        | 3.0.0 |
|       | `--json`    |                       | JSON Output | Emit the listing, the addon, the check results or the test report as JSON                       | 3.0.0 |
|       | `--filter`  | `<pattern>`           | Filter      | With --test: run only the tests whose ID matches a glob, or a group                             | 3.0.0 |
| `-f`  | `--format`  | `<text\|json\|junit>` | Format      | With --test: report format                                                                      | 3.0.0 |
| `-o`  | `--output`  | `<path>`              | Output File | With --test: write the test report to a file                                                    | 3.0.0 |
|       | `--seed`    | `<n>`                 | Seed        | With --test: seed for a reproducible random order of the tests                                  | 3.0.0 |
|       | `--timeout` | `<seconds>`           | Timeout     | With --test: fail a test that runs longer than this duration                                    | 3.0.0 |
