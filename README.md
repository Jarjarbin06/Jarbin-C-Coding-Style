# Jarbin C Coding Style

![Version](https://img.shields.io/badge/version-3.10.0-1f6feb)
![Python](https://img.shields.io/badge/python-3.12%2B-1f6feb)
![Platform](https://img.shields.io/badge/platform-Linux-1a7f37)
![License](https://img.shields.io/badge/license-GPL--3.0--or--later-9a6700)

**JCCS** checks that C sources follow the **Epitech C Coding Style**, and since 3.0.0 the **Linux** kernel coding
style or the **GNU Coding Standards**, or your own rules, explains every finding, and fixes the safe cases for you.

```bash
jccs check
```

```text
src/main.c
  10:18    minor  C-L3:binary_operator  operator '+' must have one space on both sides
            int total = 2+3;
                         ^
  13:5     minor  C-L6:after_declarations  2 blank line(s) after the declarations (expected 1)
            return total;
            ^

Findings by rule:
  C-L3     1  Spaces
  C-L6     1  Blank lines

Files analysed: 1  |  Findings: 2 (0 fatal, 0 major, 2 minor, 0 info)  |  To review: 0  |  Hidden: 5 below minor
Result: FAILED (2 finding(s) >= minor exceeded max_errors 0)
```

> [!NOTE]
> **JCCS** is an unofficial tool. Its results are advisory and may differ from the official Epitech checker.

## Why JCCS

- **One ruleset per convention.** Check C against the `epitech` ruleset (the default), `linux` or `gnu`, chosen
  per project in `[rulesets]` or per run with `--ruleset`. The `linux` and `gnu` rulesets cover their whole guide, each
  rule citing the section it checks. Makefiles have their own `make` ruleset, which follows `epitech`. Rules keep
  their short codes (`C-F4`, `CLINUX-G1`) and have qualified IDs such as `jccs:epitech/functions/number_of_lines`.
- **The whole project at once.** Rules see every file together: headers, prototypes, file organisation, unused
  functions that should be `static`.
- **Findings and review items.** Exact checks fail the run; heuristic and manual checks become review items that a
  person confirms, so a guess never blocks a merge. `info` results stay out of the way until you ask for them with
  `--min-severity info`.
- **Suppress one finding.** Accept an intended finding with a comment next to the code,
  `// jccs: ignore[C-L3] -- <reason>`, or with the comments your other tools already read (`# noqa`, `// NOLINT`).
  The project decides what is honoured; the `epitech` preset honours nothing, like the graders.
- **Every rule explained.** `jccs explain C-F4` tells why a rule exists, how the project sets it, how to fix a
  finding and how to turn the rule off; `jccs check --explain` adds the reason under each finding.
- **Safe fixes.** `--fix` rewrites whitespace and layout only, verifies every change before writing, keeps a journal,
  and `--rollback` undoes a run. Add `-i` to review and accept each fix one by one.
- **A formatter.** `jccs format` applies the safe layout fixes of the active rules until none applies, with the same
  journal and rollback; `jccs format --check` fails a commit or a pipeline when a file is not formatted.
- **Addons for other languages.** Install a `jccs-<name>` package and enable it per project in `[addons] enable`: it
  brings its own languages, rulesets, rules and fixers. `jccs addons` lists, shows and checks the installed addons,
  and `--no-addons` turns them off for one run.
- **C++ addon.** The official addon `jccs-cpp` checks C++ against the **C++ Core Guidelines** or the **Google C++
  Style Guide**: see [its README](addons/jccs-cpp/README.md).
- **Python addon.** The official addon `jccs-python` checks **Python** against **PEP 8**, the **Google Python
  Style Guide** or **PEP 257**: see [its README](addons/jccs-python/README.md).
- **TypeScript addon.** The official addon `jccs-typescript` checks **TypeScript** against the **Google TypeScript
  Style Guide** or the written guidance of the **TypeScript** team: see [its README](addons/jccs-typescript/README.md).
- **Your own rules.** Every rule is an `.ini` file. Tune arguments and severities per project, or write new rules with
  `jccs rule`.
- **Adopt it on an existing project.** Write a baseline of the known findings and fail only on new ones, or report
  only the lines a change touches with `--changed-lines`.
- **Reports for every tool.** Text, JSON, JUnit, SARIF, GitHub annotations, GitLab Code Quality, Checkstyle, and an
  interactive HTML page. Group the text report by file, rule or severity, keep the largest groups with `--top`, or
  show only what changed since the last run with `--since-last`.
- **Fast reruns.** A result cache reuses the analysis of unchanged files, with the same findings as a full run.
- **Live results.** `jccs watch` checks the project again after every save, shows the new and fixed findings, and can
  run a command, rewrite report files or send a desktop notification after each run.
- **Progress over time.** Each check is recorded in a local history: `jccs history` lists or charts the findings
  and the score of every run.
- **Where the findings are.** `jccs stats` counts the findings of the last full check by rule, file, category,
  directory and severity, with their density per 1000 lines, as tables or bars, without analysing again, and names
  the commands to run next.
- **A score and a badge.** `jccs score` turns the last full check into a score from 0 to 100 and a grade from A to
  F, writes an SVG badge for your README or a shields.io endpoint, and fails a pipeline under a minimum score.
- **One command to set up.** `jccs init` creates `.JCCS/` from a built-in preset (`epitech`, `linux` or `gnu`) or a
  preset of your team, installs a git or pre-commit hook and the shell completion, and completes the
  `.gitignore`, with a dry run and backups.
- **Grader limits.** Set the findings a grader tolerates per severity, such as the **Epitech** automated tests, and
  every run says whether the project would be accepted or rejected, in the terminal, every report and CI.
- **A health check.** `jccs doctor` checks the installation, the completion scripts, the project and the global
  folder, says how to fix each problem, and repairs the safe cases with `--fix`.
- **A terminal UI.** `jccs ui` runs every command from one full-screen application, with the keyboard or the mouse:
  browse and filter the findings, accept fixes one by one, edit rules and the configuration with a diff before each
  write, and follow the project live. It needs the optional `[ui]` extra.
- **In your prompt.** `jccs prompt` shows the last result (`JCCS(✔)`, `JCCS(✘ 12)`) in Bash, Zsh, Powerlevel10k or
  fish.
- **Ready for CI.** Deterministic output with `--ci`, `--changed-only` and `--changed-lines` for pull requests, a cache
  key for CI caches, a GitHub Action and pre-commit hooks.

## Quick start

**JCCS** runs on **Linux** with **Python** 3.12 or later. Install it from **PyPI** with **pipx**:

```bash
pipx install jarbin-c-coding-style
jccs info --check-env
```

Without **Python** on the machine, download the portable archive `jccs-<version>-linux-x86_64.tar.gz` of a
[release](https://github.com/Jarjarbin06/Jarbin-C-Coding-Style/releases), unpack it and run its `install.sh`. To run it
from a checkout instead (`git clone`, then `make install`), follow the
[installation tutorial](docs/getting-started/installation.md).

Then, at the root of a C project:

```bash
jccs check --fix --diff
```

```diff
--- a/src/main.c
+++ b/src/main.c
@@ -7,8 +7,7 @@

 int main(void)
 {
-    int total = 2+3;
-
+    int total = 2 + 3;

     return total;
 }
jccs: 1 file(s) would change; 2 finding(s) >= minor exceeded max_errors 0
```

`jccs check --fix` applies the same changes, and `jccs check --rollback latest` undoes them.

## Common commands

| Command                                           | Does                                                    |
|---------------------------------------------------|---------------------------------------------------------|
| `jccs init --hooks git`                           | Sets up the project and installs a git pre-commit hook  |
| `jccs check`                                      | Checks the project in the current directory             |
| `jccs check src/ include/`                        | Reports only on these paths                             |
| `jccs check --min-severity info`                  | Also shows `info` results, most review items included   |
| `jccs check --fix`                                | Applies the safe fixes                                  |
| `jccs check --fix -i`                             | Shows each safe fix and asks before applying it         |
| `jccs format`                                     | Applies the safe layout fixes until none applies        |
| `jccs format --check`                             | Lists the files `jccs format` would change              |
| `jccs check --group-by rule --top 5`              | Shows the five rules with the most findings             |
| `jccs check --since-last`                         | Shows only the findings new since the last full check   |
| `jccs check --ruleset linux`                      | Checks against the Linux kernel ruleset for this run    |
| `jccs check --only 'C-F*'`                        | Runs only the rules whose code starts with `C-F`        |
| `jccs check --report html:../jccs.html`           | Also writes an interactive HTML report                  |
| `jccs check --ci --report sarif:jccs.sarif`       | Runs for a pipeline and writes a SARIF report           |
| `jccs check --changed-only main`                  | Reports only on files changed since `main`              |
| `jccs check --changed-lines main`                 | Reports only on lines changed since `main`              |
| `jccs check --baseline-write .JCCS/baseline.json` | Records the current findings as known                   |
| `jccs check --no-cache`                           | Analyses every file again, without the result cache     |
| `jccs watch`                                      | Checks again after every save, until `q` + Enter        |
| `jccs ui`                                         | Opens the terminal UI on the project                    |
| `jccs explain C-F4`                               | Explains a rule: why, settings, fix, examples, opt-out  |
| `jccs rule --list`                                | Lists the rules, built-in and custom                    |
| `jccs rule --list-rulesets`                       | Lists the rulesets and the one each language uses       |
| `jccs rule --show C-L3`                           | Shows one rule: checks, arguments, examples             |
| `jccs info`                                       | Prints the version, paths and environment               |
| `jccs addons`                                     | Lists the installed addons and their state              |
| `jccs stats --graph`                              | Draws the findings of the last full check as bars       |
| `jccs score --badge docs/coding-style.svg`        | Prints the score and writes it as a badge for a README  |
| `jccs history --graph`                            | Charts the findings of the recorded runs of the project |
| `jccs prompt --shell zsh`                         | Prints the snippet showing the last result in a prompt  |
| `jccs doctor`                                     | Checks the installation, shell files and project        |
| `jccs check --clean`                              | Removes the cache, logs and status, then checks again   |
| `jccs --help`                                     | Lists every command; `jccs <command> --help` every flag |

Every flag of every command is in the [flag reference](docs/reference/flags.md).

## Documentation

- **[User documentation](docs/README.md):** tutorials, how-to guides, integrations (GitHub Actions, GitLab CI, git
  hooks, editors), the complete reference of commands, rules and formats, and troubleshooting. Coming from **JCCS**
  2.x: [Migrate to JCCS 3](docs/guides/migrating-to-3.md).
- **[Developer documentation](devs/docs/README.md):** architecture, code conventions, every source package, the test
  suite, and step-by-step guides to add a flag, a rule, a fixer, a report format or a subcommand.

## Contributing

Contributions go through your own fork and a pull request; nobody pushes to this repository directly.

1. On **GitHub**, fork `Jarjarbin06/Jarbin-C-Coding-Style` to your account, then clone **your fork** (replace
   `<you>` with your GitHub user name):

   ```bash
   git clone https://github.com/<you>/Jarbin-C-Coding-Style.git
   ```

2. Install it for development. `make install` creates `.venv/` with the dependencies, the **JarTest** suite and
   **Textual** (for `jccs ui`), and puts a `jccs` launcher in `~/.local/bin`:

   ```bash
   cd Jarbin-C-Coding-Style
   ```

   ```bash
   make install
   ```

3. Link your clone to this repository (`upstream`); a fork made with the default options copies `main` only, and
   every change starts from the `develop` branch of `upstream`:

   ```bash
   git remote add upstream https://github.com/Jarjarbin06/Jarbin-C-Coding-Style.git
   ```

   ```bash
   git fetch upstream
   ```

   Then create a branch named after the change (`fix-zsh-completion`, `rule-c-v3`):

   ```bash
   git switch -c <branch> upstream/develop
   ```

4. Make the change with its tests and its documentation, in that order
   ([developer documentation](devs/docs/README.md)):
   - **Tests:** **JarTest** only (`tests/JT/<GROUP>/JT_<GROUP>_JCCS_<Name>.py`, see
     [devs/docs/tests.md](devs/docs/tests.md)); never pytest or unittest.
   - **Documentation:** user pages follow [docs/STYLE.md](docs/STYLE.md), developer pages follow
     [devs/docs/STYLE.md](devs/docs/STYLE.md); never edit the generated pages of `docs/reference/` by hand.
   - **Changelog:** one line in the `## [Unreleased]` section at the top of [CHANGELOG.md](CHANGELOG.md) (create it
     if it is missing), under Added, Changed, Removed or Fixed.
   - Code, comments, documentation and commit messages are in English.

5. Check that everything passes before you push. `make docs` regenerates the reference pages built from the code (a
   test fails when they are out of date), `make tests` runs the whole **JarTest** suite, and
   `bin/jccs test --filter "selftest"` runs the self-test of the program:

   ```bash
   make docs
   ```

   ```bash
   make tests
   ```

   ```bash
   bin/jccs test --filter "selftest"
   ```

   When you change `jccs doctor`, an install method or a launcher, also run the install matrix of `jccs doctor`
   (it fills the uv cache online, then installs offline; the pull request runs it too):

   ```bash
   make tests-doctor-install
   ```

   When you change a fixer or the fix engine, also fuzz the fixers (a failing variant is saved as a test) and compare
   the benchmark workloads with the committed baseline:

   ```bash
   make fuzz
   ```

   ```bash
   make bench
   ```

6. Push the branch to your fork (`git push -u origin <branch>`), then open a pull request from `<you>:<branch>` to
   `Jarjarbin06/Jarbin-C-Coding-Style:develop` (never to `main`: `main` only receives releases). Describe what changes
   for users and how you tested it.

7. For the next change, fetch `upstream` again and start a new branch from `upstream/develop` (step 3). If
   `develop` moved while your pull request was open, update your branch with `git fetch upstream` and
   `git rebase upstream/develop`, then push it again with `git push --force-with-lease`.

Bug reports and ideas go to the [issues](https://github.com/Jarjarbin06/Jarbin-C-Coding-Style/issues).

## License

**JCCS** is free software under the **GNU General Public License**, version 3 or later. See [LICENSE](LICENSE).
