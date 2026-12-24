# Run JCCS in GitHub Actions

[Documentation](../README.md) › Integrations › GitHub Actions

Check the C sources of a repository on every push and pull request with **GitHub Actions**, with inline annotations,
a job summary and downloadable reports.

## Contents

- [Before you start](#before-you-start)
- [Run jccs in a workflow](#run-jccs-in-a-workflow)
- [What the job produces](#what-the-job-produces)
- [Flag a rejected project](#flag-a-rejected-project)
- [Upload SARIF to code scanning](#upload-sarif-to-code-scanning)
- [Report only the changed lines](#report-only-the-changed-lines)
- [Cache results between runs](#cache-results-between-runs)
- [Use several cores](#use-several-cores)
- [Use the JCCS action](#use-the-jccs-action)
- [Post fix suggestions](#post-fix-suggestions)
- [Check the formatting](#check-the-formatting)
- [Limits](#limits)
- [See also](#see-also)

## Before you start

- The repository holds the C sources to check, and its `.JCCS/jccs.ini` if you tuned the rules.
- You know the **JCCS** version to install: a release of
  [jarbin-c-coding-style](https://pypi.org/project/jarbin-c-coding-style/) on **PyPI**. Read [CI trust model](ci-trust.md) before
  you gate pull requests from forks.

## Run jccs in a workflow

This workflow installs a pinned **JCCS** release with **pipx**, and checks the repository. Save it as
`.github/workflows/coding-style.yml`:

```yaml
name: coding-style
on:
  pull_request:
  push:
    branches: [main]

permissions:
  contents: read

jobs:
  jccs:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v4
        with:
          fetch-depth: 0
      - uses: actions/setup-python@v5
        with:
          python-version: "3.12"
      - name: Install jccs
        run: pipx install --python python3.12 "jarbin-c-coding-style==3.10.0"
      - run: jccs info --check-env
      - name: Run jccs
        id: jccs
        env:
          BASE_SHA: ${{ github.event.pull_request.base.sha }}
        run: |
          if [ -n "$BASE_SHA" ]; then
            jccs check --ci --report json:jccs.json --changed-only "$BASE_SHA"
          else
            jccs check --ci --report json:jccs.json
          fi
      - uses: actions/upload-artifact@v4
        if: always()
        with:
          name: jccs-reports
          path: jccs.json
```

How the steps work:

- **`fetch-depth: 0`:** fetches the full history. `--changed-only` needs the pull request base commit.
- **`pipx install`:** **pipx** is installed on the **GitHub** runners. It puts `jccs` on the `PATH` of the next steps.
  Pin the version so that a new release never changes your gate without a commit.
- **`BASE_SHA`:** set on `pull_request` events only. The pull request job reports on the changed files; the push job
  checks the whole project. The value reaches the script through `env:`, never through `${{ }}` inside `run:`.
- **`if: always()`:** uploads the report even when `jccs check` fails the step with exit code `84`.

> [!NOTE]
> Under `--ci`, **JCCS** detects **GitHub Actions** (`GITHUB_ACTIONS=true`) and selects `--format github` when you do
> not pass `--format`. You do not need to add it.

## What the job produces

`jccs check --ci` in a **GitHub Actions** job gives four results:

| Result           | Where                            | Content                                                     |
|------------------|----------------------------------|-------------------------------------------------------------|
| Annotations      | Pull request files, job log      | One annotation per finding and review item shown            |
| Job summary      | Run page, `$GITHUB_STEP_SUMMARY` | Result, totals, findings by rule                            |
| Step outputs     | `$GITHUB_OUTPUT` of the step     | `findings`, `counted`, `exit_code`, `exit_reason`, `limits` |
| Report artifacts | Files given to `--report`        | Any report format, uploaded by your workflow                |

The annotations map severities to **GitHub** levels: `fatal` and `major` give `error`, `minor` gives `warning`,
`info` and review items give `notice`. The log looks like this:

```text
::warning file=src/add.c,line=12,col=18,endLine=12,endColumn=21,title=C-G7::trailing space(s)
::warning file=src/main.c,line=12,col=17,endLine=12,endColumn=18,title=C-L3%3Acomma::no space before a comma and one space after it
jccs: 2 finding(s) (0 fatal, 0 major, 2 minor, 0 info), 0 to review; 2 finding(s) >= minor exceeded max_errors 0
```

Since 2.1.0, diagnostics below `minor` are hidden by default, so `info` findings and most review items give no
annotation. Add [`--min-severity info`](../reference/cli/check.md#--min-severity) to annotate them; the same project
then gives 12 review notices. The exit code does not change.

**GitHub** displays a limited number of annotations per job. Past that limit, **JCCS** adds a notice that points to
the log. To emit fewer annotations, most severe first, add
[`--max-annotations <n>`](../reference/cli/check.md#--max-annotations), where `<n>` is the largest number to emit:

```bash
jccs check --ci --max-annotations 1
```

The findings left out are counted in a notice:

```text
::warning file=src/add.c,line=12,col=18,endLine=12,endColumn=21,title=C-G7::trailing space(s)
::notice title=jccs::1 more finding(s) not annotated (--max-annotations 1); see the full report (--report)
jccs: 2 finding(s) (0 fatal, 0 major, 2 minor, 0 info), 0 to review; 2 finding(s) >= minor exceeded max_errors 0
```

The job summary is Markdown appended to `$GITHUB_STEP_SUMMARY`:

```text
## jccs: failed

2 finding(s) >= minor exceeded max_errors 0

| Files analysed | Findings | Fatal | Major | Minor | Info | To review | Fixed |
|---:|---:|---:|---:|---:|---:|---:|---:|
| 3 | 2 | 0 | 0 | 2 | 0 | 0 | 0 |

| Rule | Findings |
|---|---:|
| `C-G7` jccs:epitech/global_scope/trailing_spaces | 1 |
| `C-L3` jccs:epitech/layout_inside_a_function_scope/spaces | 1 |
```

Since 3.0.0, the rule table names each rule by its qualified ID, with its ruleset (`jccs:epitech`).

The step outputs are `key=value` lines appended to `$GITHUB_OUTPUT`:

```text
findings=2
counted=2
exit_code=84
exit_reason=2 finding(s) >= minor exceeded max_errors 0
limits=none
```

Read them in a later step as `${{ steps.jccs.outputs.findings }}`, where `jccs` is the `id` of the check step.

## Flag a rejected project

Since 2.2.0, a project whose `.JCCS/jccs.ini` sets [`[limits]`](../reference/configuration-file.md#limits), such as
one created by `jccs init` with the `epitech` preset, gets a verdict in every channel of the job:

- **Annotation:** after the summary line, `::error` when a severity is over its limit, `::notice` otherwise:

  ```text
  ::error title=Epitech TA limits::Epitech TA would reject this project: major 5/0, minor 12/3. Findings/tolerated: fatal 0/0, major 5/0, minor 12/3.
  ```

- **Job summary:** a line under the totals table:
  `**Epitech TA limits: rejected** (fatal 0/0, major 5/0, minor 12/3, findings/tolerated)`.
- **Step output:** `limits` is `accepted`, `rejected`, or `none` without limits.
- **Log:** the line `jccs: limits: status=rejected name="Epitech TA" fatal=0/0 major=5/0 minor=12/3` on standard
  error.

A rejected verdict makes `jccs check` exit with `84`. To report it without failing the job, add `--exit-zero` and
react to the step output:

```yaml
      - name: Check the coding style
        id: jccs
        run: jccs check --ci --exit-zero
      - name: Warn when the TA would reject the project
        if: steps.jccs.outputs.limits == 'rejected'
        run: echo "::warning::The Epitech TA would reject this project."
```

See [Compare with grader limits](../guides/limits.md) for what the limits count.

## Upload SARIF to code scanning

**Code scanning** shows the findings in the **Security** tab. It needs the `security-events: write` permission.

1. Add the permission to the workflow:

   ```yaml
   permissions:
     contents: read
     security-events: write
   ```

2. Add a SARIF report to the `jccs check` commands of the `Run jccs` step:

   ```bash
   jccs check --ci --report json:jccs.json --report sarif:jccs.sarif
   ```

3. Add an upload step after it:

   ```yaml
         - uses: github/codeql-action/upload-sarif@v3
           if: always() && hashFiles('jccs.sarif') != ''
           with:
             sarif_file: jccs.sarif
             category: jccs
   ```

Pull requests from forks get a read-only token, so this upload fails for them. Skip it with the condition the
**JCCS** action uses: `github.event.pull_request.head.repo.full_name == github.repository`.

Since 3.0.0, the SARIF rule IDs are qualified, such as `jccs:epitech/global_scope/trailing_spaces`, and each rule
names its ruleset in `properties.ruleset`. Uploads made by **JCCS** 2.x used other rule IDs
(`global_scope/trailing_spaces`). See [Report formats](../reference/report-formats.md#sarif).

## Report only the changed lines

Since 3.8.0, [`--changed-lines <git-ref>`](../reference/cli/check.md#--changed-lines) reports only the findings on the
lines a pull request adds or changes, and every finding of a new file. Replace `--changed-only` in the `Run jccs` step:

```bash
jccs check --ci --report json:jccs.json --changed-lines "$BASE_SHA"
```

- **Scope:** only the changed files are analysed, as with `--changed-only`, and the annotations land on the changed
  lines only. `summary.changed_lines` of `jccs.json` gives the counts.
- **History:** keep `fetch-depth: 0`. The lines are compared with the merge base of the ref and `HEAD`.
- **Known findings:** add a baseline to also hide the findings that the changed lines already had. See
  [Adopt JCCS on an existing project](../guides/adopting.md).
- **Suggested fixes:** since 3.9.0, with a SARIF report (see [Upload SARIF to code scanning](#upload-sarif-to-code-scanning)),
  each finding whose fix lies inside the changed lines carries that fix, and code scanning offers it as a suggested
  change. To post the fixes as review comments instead, see [Post fix suggestions](#post-fix-suggestions).

## Cache results between runs

Since 2.1.0, `jccs check` can reuse the results of unchanged files. Under `--ci` the cache is off; turn it on with
[`--cache <dir>`](../reference/cli/check.md#--cache) and keep the directory with the **GitHub** cache actions. Save it
from pushes to the default branch only, so pull requests read a cache they could not write.

1. Compute the cache key, then restore the cache, before the `Run jccs` step:

   ```yaml
         - name: Compute the jccs cache key
           id: cachekey
           run: echo "key=$(jccs info --cache-key)" >> "$GITHUB_OUTPUT"
         - name: Restore the jccs cache
           uses: actions/cache/restore@v4
           with:
             path: .JCCS/cache
             key: jccs-${{ steps.cachekey.outputs.key }}-${{ github.sha }}
             restore-keys: jccs-${{ steps.cachekey.outputs.key }}-
   ```

2. Add `--cache .JCCS/cache` to the `jccs check` commands of the `Run jccs` step:

   ```bash
   jccs check --ci --cache .JCCS/cache --report json:jccs.json
   ```

3. Save the cache after it, on the default branch only:

   ```yaml
         - name: Save the jccs cache
           if: always() && github.event_name == 'push' && github.ref == 'refs/heads/main'
           uses: actions/cache/save@v4
           with:
             path: .JCCS/cache
             key: jccs-${{ steps.cachekey.outputs.key }}-${{ github.sha }}
   ```

- **`jccs info --cache-key`:** since 3.8.0, prints a hash of the **JCCS** version, the enabled addons and the project
  configuration. A pipeline restores only a cache written with the same inputs. See
  [Key the CI cache](../guides/caching.md#key-the-ci-cache).
- **`key`:** a **GitHub** cache entry cannot be overwritten, so the key also carries the commit. `restore-keys` picks
  the most recent entry written with the same cache key.
- **`if: always()`:** saves the cache even when `jccs check` fails the step with exit code `84`.
- **Reports:** with a cache, `summary.files.cache_hits` of the JSON report changes between runs; the findings and the
  exit code do not.

Before 3.8.0, use `jccs-${{ github.sha }}` and `restore-keys: jccs-`: a cache from another **JCCS** version is cleared
on the first run. Read [CI trust model](ci-trust.md#restore-the-cache-from-trusted-runs) before you change where the cache is saved from.

## Use several cores

Since 3.3.0, `jccs check` checks a large project in several worker processes, one per CPU the job may use
(`--parallel auto`, the default). The report and the exit code do not depend on the number of workers.

- **CPU quota:** **JCCS** counts the CPUs in the affinity mask of the process. A container limited by a CPU time
  quota only (`docker run --cpus`) still sees every CPU of the host: set `-p` to the quota, such as `-p 2`.
- **Memory limit:** since 3.9.2, give **JCCS** a budget well below the memory of the runner or container, such as
  `--max-memory 1G`. It starts fewer workers to fit, and stops with exit code `4` when the run reaches the budget.
  See [Limit the memory of a check](../guides/configuration.md#limit-the-memory-of-a-check).
- **Reproducible timings:** to compare the duration of the check between runs, run it in one process:

  ```bash
  jccs check --ci -p 1 --report json:jccs.json
  ```

**GitHub**-hosted runners are virtual machines: every CPU of the machine is usable.

## Use the JCCS action

The repository ships a composite action, [action.yml](../../action.yml). It sets up **Python** 3.12, installs
**JCCS**, runs `jccs check --ci --format github --report json:jccs.json`, uploads the reports as the `jccs-reports`
artifact, and fails the job with the exit code of `jccs check` at the end.

```yaml
jobs:
  jccs:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v4
        with:
          fetch-depth: 0
      - uses: Jarjarbin06/Jarbin-C-Coding-Style@v3.10.0
        with:
          fail-on: minor
          sarif: true
```

| Input             | Default | Effect                                                                         |
|-------------------|---------|--------------------------------------------------------------------------------|
| `version`         | empty   | Version installed with **pipx**; empty installs the latest release             |
| `addons`          | empty   | Addon packages injected with **pipx**, space-separated; since 3.9.1            |
| `path`            | empty   | Space-separated files or directories to check; empty checks the whole project  |
| `root`            | `.`     | `--root`                                                                       |
| `config`          | empty   | `--config`; empty uses the project `.JCCS/jccs.ini`                            |
| `fail-on`         | empty   | `--fail-on`; empty uses the configuration                                      |
| `max-errors`      | empty   | `--max-errors`; empty uses the configuration                                   |
| `changed-only`    | `auto`  | `--changed-only`; `auto` uses the pull request base, `none` checks everything  |
| `changed-lines`   | `none`  | `--changed-lines`, same values; when set, replaces `changed-only`; since 3.8.0 |
| `max-annotations` | empty   | `--max-annotations`; empty emits every annotation                              |
| `sarif`           | `false` | `true` writes `jccs.sarif` and uploads it to code scanning, except from forks  |
| `exit-zero`       | `false` | `true` adds `--exit-zero`: findings never fail the job                         |
| `review`          | `false` | `true` posts fix suggestions on a pull request; since 3.9.0                    |
| `format-check`    | `false` | `true` also runs `jccs format --check`; since 3.10.0                           |
| `token`           | job token | Token that posts the suggestions                                             |

The action has three outputs: `findings` (the number of findings), `exit_code` (the exit code of `jccs check`) and
`limits` (`accepted`, `rejected`, or `none` without `[limits]`). Give the action step an `id` to read them. These
steps never fail on findings, and warn on a rejected project:

```yaml
      - uses: Jarjarbin06/Jarbin-C-Coding-Style@v3.10.0
        id: jccs
        with:
          exit-zero: true
      - name: Warn when the TA would reject the project
        if: steps.jccs.outputs.limits == 'rejected'
        run: echo "::warning::The Epitech TA would reject this project."
```

A project that enables addons in `[addons] enable` names their packages in `addons`, with a version when it pins
one. The action injects them next to **JCCS** with `pipx inject` and lists them with `jccs addons` in the log:

```yaml
      - uses: Jarjarbin06/Jarbin-C-Coding-Style@v3.9.1
        with:
          addons: jccs-python==1.5.1 jccs-cpp
```

Without `addons`, an addon that the project enables is not installed and the check stops with exit code `4`
(see [Addon is not installed](../troubleshooting.md#addon-is-not-installed)). The `addons` input exists in the action
of 3.9.1 and later.

With `changed-only: auto` or `changed-lines: auto`, a `push` event checks the whole project. The `changed-lines`
input exists in the action of 3.8.0 and later: write `changed-lines: auto` under `with:` to report only the changed
lines of a pull request. The action has no cache input: it runs every check without the cache.

## Post fix suggestions

Since 3.9.0, `review: true` turns the fixes of the findings on the changed lines of a pull request into review
comments that the author applies with **Commit suggestion**. The action adds `--changed-lines` (the pull request base,
unless `changed-lines` names a ref) and `--report review:jccs-review.json`, then posts one review:

```yaml
on:
  pull_request:

permissions:
  contents: read
  pull-requests: write

jobs:
  jccs:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v4
        with:
          fetch-depth: 0
      - uses: Jarjarbin06/Jarbin-C-Coding-Style@v3.10.0
        with:
          review: true
```

- **One comment per fix:** the finding, a `suggestion` block with the fixed lines, and for an
  [unsafe fix](../concepts/safe-fixes.md) a note to check it before committing.
- **Only changed lines:** a fix that edits a line outside the change is never suggested, because GitHub cannot
  suggest there.
- **One review per run:** the next push updates the comments of the findings still there, removes those whose finding
  is gone, and adds the new ones. Comments without the hidden JCCS marker are never touched.
- **Limit:** at most 30 comments per run; the review body counts the others.
- **Forks:** a pull request from a fork gets a read-only token: the step prints why and posts nothing, without failing
  the job. See [CI trust model](ci-trust.md#review-suggestions).
- **On other events:** `review` adds nothing; a `push` run checks as before.

The [review report](../reference/report-formats.md#review) is uploaded with the other reports.

## Check the formatting

Since 3.10.0, `format-check: true` fails the job when [`jccs format`](../guides/formatting.md) would change a file.
The action runs `jccs format --check` before the check, with the `root`, `config` and `path` inputs, and writes
nothing:

```yaml
      - uses: Jarjarbin06/Jarbin-C-Coding-Style@v3.10.0
        with:
          format-check: true
```

- **Annotations:** each file that would change gets an error annotation,
  `jccs format would change this file: run jccs format`.
- **Exit code:** the check still runs. When it passes, the job fails with the exit code of `jccs format --check`
  (`84` when a file would change); when it fails, the job fails with its own code.
- **Outputs:** `exit_code` and `findings` stay those of `jccs check`.

Without the action, add a step before the check:

```yaml
      - run: jccs format --check
```

## Limits

- **Shallow clones:** `actions/checkout` fetches one commit by default. `--changed-only` and `--changed-lines` then
  stop with exit code `4`:

  ```text
  jccs: error: Unknown git ref '60a5f86189db173905bedcc34a2bdec5a839be8a'.
  hint: This is a shallow clone: fetch the history (actions/checkout with fetch-depth: 0) or run git fetch origin 60a5f86189db173905bedcc34a2bdec5a839be8a.
  ```

- **Forks:** pull requests from forks run with a read-only token. Annotations and the job summary still work; the
  SARIF upload does not.
- **Code scanning:** it needs a repository where code scanning is available. Private repositories may need
  **GitHub Advanced Security**.
- **Gate strength:** a pull request can edit `.JCCS/jccs.ini` in the same change. See
  [CI trust model](ci-trust.md) to protect the configuration.

## See also

- [CI trust model](ci-trust.md): what to protect before you gate untrusted pull requests
- [Reports](../guides/reports.md): choose the report formats to upload
- [`jccs check` reference](../reference/cli/check.md): every flag used in these workflows
- [Exit codes](../reference/exit-codes.md): what each exit code of `jccs check` means
- [Installation](../getting-started/installation.md): the same **pipx** install on your machine
