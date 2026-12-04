## Global (no subcommand)

| Short | Long           | Arguments           | Name             | Description                                                                   |
|-------|----------------|---------------------|------------------|-------------------------------------------------------------------------------|
| `-h`  |                |                     | Usage            | Print short usage line and exit                                               |
|       | `--help`       |                     | Help             | Print full help documentation and exit                                        |
| `-v`  | `--version`    |                     | Version          | Print program name, version, author and exit                                  |
|       | `--no-color`   |                     | No Color         | Disable ANSI colors globally, inherited by every subcommand unless overridden |
|       | `--completion` | `<bash\|zsh\|fish>` | Shell Completion | Print a shell completion script to stdout                                     |
|       | `--paths`      |                     | Show Paths       | Print resolved config, rule, and log directories JCCS will use                |

---

## `check` — scan the project against rules

| Short | Long               | Arguments                            | Name                  | Description                                                                  |
|-------|--------------------|--------------------------------------|-----------------------|------------------------------------------------------------------------------|
| `-r`  | `--root`           | `<path>`                             | Root                  | Root directory to analyze (default: `.`)                                     |
| `-e`  | `--exclude`        | `<path> ...`                         | Exclude               | Exclude one or more paths from scanning                                      |
| `-R`  | `--only`           | `<category> <rule> ...`              | Select Rules          | Restrict this run to specific rule(s)                                        |
| `-S`  | `--override`       | `<category> <rule> <arg> <value>`    | Override Argument     | Override a rule argument for this run only, not persisted                    |
| `-s`  | `--silent`         |                                      | Silent                | Minimal output (summaries only)                                              |
|       | `--super-silent`   |                                      | Super Silent          | Only the final result                                                        |
|       | `--extreme-silent` |                                      | Extreme Silent        | No output at all                                                             |
| `-V`  | `--verbose`        |                                      | Verbose               | Debug-level execution output                                                 |
|       | `--super-verbose`  |                                      | Super Verbose         | Full execution trace with timings                                            |
| `-j`  | `--json-log`       |                                      | JSON Log              | Write the run log in JSON instead of JAR-LOG                                 |
|       | `--no-log`         |                                      | No Log                | Disable log file creation                                                    |
|       | `--show-log`       |                                      | Show Log              | Print the generated log at termination                                       |
| `-c`  | `--config`         | `<path>`                             | Config File           | Use a specific `.ini` rule config file/dir instead of defaults               |
| `-f`  | `--format`         | `<text\|json\|junit\|sarif\|github>` | Output Format         | Machine-readable output format for CI parsing/annotations                    |
| `-o`  | `--output`         | `<path>`                             | Output File           | Write the report to a file instead of stdout                                 |
|       | `--report`         | `<path>`                             | Generate Report       | Produce a full report artifact (html/json) regardless of console mode        |
|       | `--no-color`       |                                      | No Color              | Disable ANSI colors (auto-detected for non-tty)                              |
|       | `--ci`             |                                      | CI Mode               | Bundle: no-color, non-interactive, deterministic exit codes                  |
|       | `--fail-on`        | `<info\|minor\|major\|fatal>`        | Fail Threshold        | Only return non-zero exit for violations at/above this level                 |
|       | `--min-severity`   | `<info\|minor\|major\|fatal>`        | Minimum Severity      | Hide diagnostics below this level from output and reports (default minor)    |
|       | `--max-errors`     | `<n>`                                | Error Budget          | Allow up to N errors before failing (progressive adoption)                   |
|       | `--changed-only`   | `<git-ref>`                          | Changed Files Only    | Scan only files changed vs a git ref (fast PR checks)                        |
|       | `--baseline`       | `<path>`                             | Baseline File         | Ignore pre-existing violations listed in a baseline snapshot                 |
|       | `--summary-only`   |                                      | Summary Only          | Print just the pass/fail summary line                                        |
|       | `--strict`         |                                      | Strict Mode           | Treat warnings as errors                                                     |
|       | `--include`        | `<glob> ...`                         | Include               | Only scan files matching the given glob(s) (complement to `--exclude`)       |
| `-p`  | `--parallel`       | `<n>`                                | Parallel Jobs         | Number of worker threads/processes for scanning large projects               |
|       | `--timeout`        | `<seconds>`                          | Timeout               | Abort the scan if it exceeds this time budget (CI pipeline safety)           |
|       | `--cache`          | `<path>`                             | Cache File            | Store/reuse scan results between runs for incremental checking               |
|       | `--no-cache`       |                                      | No Cache              | Force a full rescan, ignoring any cache                                      |
|       | `--stdin-filelist` |                                      | Read Files From Stdin | Read the list of files to scan from stdin (pipe from `git diff --name-only`) |
|       | `--exit-zero`      |                                      | Force Exit Zero       | Always exit `0` regardless of violations found (for report-only CI stages)   |
|       | `--fix`            |                                      | Auto-fix              | Automatically fix violations that are mechanically fixable                   |
|       | `--diff`           |                                      | Show Fix Diff         | With `--fix`, print a unified diff instead of writing changes                |

---

## `rule` — manage and inspect rules

| Short | Long          | Arguments                         | Name               | Description                                                                                       |
|-------|---------------|-----------------------------------|--------------------|---------------------------------------------------------------------------------------------------|
| `-l`  | `--list`      |                                   | List Rules         | Show all categories, rules and configurable arguments                                             |
| `-c`  | `--create`    | `<category> <name>`               | Create Rule        | Generate a new custom rule `.ini` with every available customization field present, even if unset |
|       | `--show`      | `<category> <rule>`               | Show Rule          | Display one rule's full config and metadata                                                       |
| `-s`  | `--set`       | `<category> <rule> <arg> <value>` | Set Default        | Persist an argument value into the rule's `.ini`                                                  |
|       | `--enable`    | `<category> <rule>`               | Enable Rule        | Turn a rule on by default                                                                         |
|       | `--disable`   | `<category> <rule>`               | Disable Rule       | Turn a rule off by default                                                                        |
|       | `--delete`    | `<category> <rule>`               | Delete Rule        | Remove a custom rule definition                                                                   |
|       | `--validate`  | `<path>`                          | Validate Rule File | Check a `.ini` rule file for schema/syntax errors                                                 |
|       | `--category`  | `<name>`                          | Filter by Category | Scope `--list`/`--show` to one category                                                           |
|       | `--json`      |                                   | JSON Output        | Emit rule listing/details as JSON (CI introspection of available rules)                           |
|       | `--reset`     | `<category> <rule>`               | Reset Rule         | Restore a rule's `.ini` to its default template values                                            |
|       | `--duplicate` | `<category> <rule> <new-name>`    | Duplicate Rule     | Clone an existing rule under a new name as a starting point                                       |
|       | `--export`    | `<category> <rule> <path>`        | Export Rule        | Write a rule's current config out to a given path                                                 |
|       | `--import`    | `<path>`                          | Import Rule        | Add a rule from an external `.ini` file                                                           |
|       | `--search`    | `<keyword>`                       | Search Rules       | Find rules by keyword in their name or description                                                |

---

## `info` — program and environment info (CI-friendly)

| Short | Long            | Arguments | Name                  | Description                                                                                   |
|-------|-----------------|-----------|-----------------------|-----------------------------------------------------------------------------------------------|
|       | `--version`     |           | Version               | Print program version                                                                         |
|       | `--json`        |           | JSON Output           | Emit version, author, contact, build date, commit hash, rule-category count as JSON           |
|       | `--author`      |           | Author                | Print author name only                                                                        |
|       | `--contact`     |           | Contact               | Print contact email only                                                                      |
|       | `--build`       |           | Build Info            | Print build date, commit hash, compiler/runtime info                                          |
|       | `--rules-count` |           | Rules Count           | Print number of available categories/rules (quick sanity check)                               |
|       | `--plain`       |           | Plain Text            | Force uncolored single-line output for log scraping                                           |
|       | `--schema`      |           | Report Schema         | Print the JSON schema used by `check --format json`, for CI tooling to validate/parse against |
|       | `--config-path` |           | Config Path           | Print the resolved config/rule path(s) currently in effect                                    |
|       | `--check-env`   |           | Environment Preflight | Verify runtime dependencies and environment are correctly set up (CI preflight step)          |
|       | `--license`     |           | License               | Print license information                                                                     |

---

## `update` — update JCCS itself

| Short | Long         | Arguments        | Name          | Description                                                                     |
|-------|--------------|------------------|---------------|---------------------------------------------------------------------------------|
|       | `--check`    |                  | Check Only    | Check for an available update without installing (good for scheduled CI checks) |
|       | `--channel`  | `<stable\|beta>` | Channel       | Choose the update channel                                                       |
| `-y`  | `--yes`      |                  | Assume Yes    | Skip the confirmation prompt (required for non-interactive CI)                  |
|       | `--json`     |                  | JSON Output   | Report update availability/result as JSON                                       |
|       | `--pin`      | `<version>`      | Pin Version   | Lock the installation to a specific version                                     |
|       | `--rollback` |                  | Rollback      | Revert to the previously installed version                                      |
|       | `--notes`    |                  | Release Notes | Print the changelog for the latest (or `--pin`'d) version                       |

---

## `test` — run JCCS's own internal test suite

| Short | Long        | Arguments             | Name             | Description                                              |
|-------|-------------|-----------------------|------------------|----------------------------------------------------------|
|       | `--filter`  | `<pattern>`           | Filter Tests     | Run only tests matching a name pattern                   |
| `-f`  | `--format`  | `<text\|json\|junit>` | Report Format    | Choose test report format for CI dashboards              |
| `-o`  | `--output`  | `<path>`              | Output File      | Write the test report to a file                          |
|       | `--list`    |                       | List Tests       | List available internal test suites without running them |
|       | `--seed`    | `<n>`                 | Seed             | Seed for reproducible randomized test ordering           |
|       | `--timeout` | `<seconds>`           | Per-test Timeout | Fail a test if it exceeds this duration                  |
