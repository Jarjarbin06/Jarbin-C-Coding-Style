# Run JCCS in other CI services

[Documentation](../README.md) › Integrations › Other CI

Run **JCCS** in **Jenkins**, **Azure DevOps**, **CircleCI**, **Bitbucket Pipelines** or any CI service that runs
shell commands and reads JUnit reports.

## Contents

- [The CI contract](#the-ci-contract)
- [Install JCCS in the job](#install-jccs-in-the-job)
- [Run the check](#run-the-check)
- [Cache results between jobs](#cache-results-between-jobs)
- [Use several cores](#use-several-cores)
- [Bound the time of the check](#bound-the-time-of-the-check)
- [Gate on the score](#gate-on-the-score)
- [Jenkins](#jenkins)
- [Other services](#other-services)
- [See also](#see-also)

## The CI contract

Every CI service uses the same four steps:

1. Install a pinned **JCCS** release.
2. Run `jccs check --ci`.
3. Publish the reports.
4. Read the exit code.

`--ci` turns colours, interactive output and the result cache off, and gives one line per diagnostic. For the same
files and configuration, the reports of two `--ci` runs are byte-identical.

| Exit code | Meaning                                    |
|----------:|--------------------------------------------|
|       `0` | No failing finding                         |
|      `84` | Findings at or above the threshold         |
|       `1` | A check or **JCCS** crashed                |
|       `2` | Bad command line                           |
|       `3` | Invalid configuration or rule file         |
|       `4` | Environment problem (git, network, files)  |
|       `5` | Time budget of `--timeout` exceeded        |
|     `130` | Interrupted (<kbd>Ctrl</kbd>+<kbd>C</kbd>) |

[`--exit-zero`](../reference/cli/check.md#--exit-zero) turns exit code `84` into `0` for report-only stages. It never
hides the other exit codes.

Since 2.2.0, `84` also means that the project is over its [`[limits]`](../reference/configuration-file.md#limits),
the findings tolerated per severity by a grader such as the **Epitech** automated tests. Under `--ci`, the verdict is
one line on standard error, whatever the format:

```text
jccs: limits: status=rejected name="Epitech TA" fatal=0/0 major=5/0 minor=12/3
```

`status` is `accepted` or `rejected`; the line is absent without limits. A script can search it, or read
`run.limits` of the JSON report: see [Compare with grader limits](../guides/limits.md#detect-the-verdict-in-ci).

## Install JCCS in the job

The job needs **Python** 3.12, **pipx**, `git`, and access to **PyPI**.

```bash
pipx install "jarbin-c-coding-style==3.8.0"
export PATH="$HOME/.local/bin:$PATH"
jccs info --check-env
```

Replace `3.8.0` with the version you want, and keep it pinned. In a throwaway container with **Python** 3.12, such as
the `python:3.12` image, `pip install "jarbin-c-coding-style==3.8.0"` works too. `jccs info --check-env` exits with
exit code `4` when **Python**, a dependency or `git` is wrong, so a broken install fails the job before the check.

## Run the check

```bash
jccs check --ci --report junit:jccs-junit.xml --report json:jccs.json
```

To check only the files a change touches, add [`--changed-only <ref>`](../reference/cli/check.md#--changed-only),
where `<ref>` is the base commit of the change. It needs the history of that commit: disable shallow clones.
`BASE_SHA` here is a variable your job sets to that commit:

```bash
jccs check --ci --report junit:jccs-junit.xml --report json:jccs.json --changed-only "$BASE_SHA"
```

Since 3.8.0, [`--changed-lines <ref>`](../reference/cli/check.md#--changed-lines) also leaves out the findings outside
the changed lines, and a baseline hides the known findings: see
[Adopt JCCS on an existing project](../guides/adopting.md).

The JUnit report has one test suite per file and one test case per finding and per review item. Counted findings are
failures (`fatal` ones are errors); review items and findings below `--fail-on` pass, with their text in
`system-out`. Since 2.1.0, diagnostics below `minor`, most review items included, are left out of both reports
unless you add [`--min-severity info`](../reference/cli/check.md#--min-severity). Keep `jccs.json` as an artifact: it
holds every diagnostic shown, for later analysis.

To log the version and build of **JCCS** that ran the check, add:

```bash
jccs info --json
```

The output starts like this:

```text
{
  "schema_version": 3,
  "name": "jccs",
  "url": "https://github.com/Jarjarbin06/Jarbin-C-Coding-Style",
  "version": "3.8.0",
...
```

## Cache results between jobs

Since 2.1.0, `jccs check` can reuse the results of unchanged files. Under `--ci` the cache is off; name a directory
with [`--cache <dir>`](../reference/cli/check.md#--cache) to turn it on:

```bash
jccs check --ci --cache .JCCS/cache --report junit:jccs-junit.xml --report json:jccs.json
```

Then keep that directory between jobs with the cache feature of the service (the **CircleCI** `save_cache` and
`restore_cache` steps, the **Azure DevOps** `Cache@2` task, the **Bitbucket Pipelines** custom caches, a **Jenkins**
workspace that is not wiped). Follow these rules:

- **Save from trusted jobs only:** write the cache from the default branch or another protected branch, never from a
  job that runs a pull request from a fork. See [CI trust model](ci-trust.md#restore-the-cache-from-trusted-runs).
- **Expect one varying field:** the JSON and HTML reports carry `summary.files.cache_hits`, which differs between a
  run with an empty cache and a run with a full one. The other reports and the exit code do not change.
- **Key the cache:** since 3.8.0, `jccs info --cache-key` prints a key that changes with the **JCCS** version, the
  enabled addons and the project configuration. Use it in the cache key of the service, such as
  `jccs-$(jccs info --cache-key)`. See [Key the CI cache](../guides/caching.md#key-the-ci-cache). Before 3.8.0, a
  cache from another **JCCS** version is cleared on the first run, so the key needs no version.

## Use several cores

Since 3.3.0, `jccs check` checks a large project in several worker processes, one per CPU the job may use
(`--parallel auto`, the default). The report and the exit code do not depend on the number of workers.

- **CPU quota:** **JCCS** counts the CPUs in the affinity mask of the process. A container limited by a CPU time
  quota only (`docker run --cpus`) still sees every CPU of the host: set `-p` to the quota, such as `-p 2`.
- **Memory limit:** since 3.9.2, give **JCCS** a budget well below the memory of the runner or container, such as
  `--max-memory 1G`. It starts fewer workers to fit, and stops with exit code `4` when the run reaches the budget.
  See [Limit the memory of a check](../guides/configuration.md#limit-the-memory-of-a-check).
- **Reproducible timings:** to compare the duration of the check between jobs, run it in one process:

  ```bash
  jccs check --ci -p 1 --report json:jccs.json
  ```

## Bound the time of the check

Since 3.6.0, `--timeout <seconds>` stops the check once it has taken that long, so that a slow file (huge generated
code, deep macros) cannot hold the job until the runner kills it without a report:

```bash
jccs check --ci --timeout 300 --report junit:jccs-junit.xml --report json:jccs.json
```

The files left get one `jccs/timeout` line each:

```text
include/demo.h:1:1: info [jccs/timeout] file not analysed: the run reached its time budget of 300 s (--timeout)
```

The findings of the files checked are kept in every report, and the
exit code is `5`, which `--exit-zero` keeps. The JSON report says `"status": "timeout"`. A file in progress is never
interrupted: the check can end a little after its budget. `--timeout` cannot be combined with `--fix`. See
[Time budget exceeded](../troubleshooting.md#time-budget-exceeded).

## Gate on the score

Since 2.2.0, a job can fail under a minimum score instead of on every finding. `jccs score` reads the last recorded
check, and `--ci` runs are never recorded, so record the check with `--exit-zero` first:

```bash
jccs check --exit-zero --no-color --report json:jccs.json
jccs score --fail-under 80 --badge coding-style.svg
```

The job fails with exit code `84` when the score is below `80`; a crash or a broken configuration still fails it at
the first command. Keep `coding-style.svg` as an artifact to show the badge. See
[Gate a pipeline on the score](../guides/score.md#gate-a-pipeline-on-the-score).

## Jenkins

Publish the JUnit report with the **JUnit** plugin. This stage never fails on findings and lets the plugin mark the
build:

```text
stage('Coding style') {
    steps {
        sh 'jccs check --ci --exit-zero --report junit:jccs-junit.xml --report sarif:jccs.sarif'
    }
    post {
        always {
            junit 'jccs-junit.xml'
        }
    }
}
```

The **Warnings Next Generation** plugin can also read `jccs.sarif` with `recordIssues tool: sarif(pattern:
'jccs.sarif')`. Since 3.8.0, it can read the Checkstyle report instead, which most **Jenkins** plugins understand:

```text
stage('Coding style') {
    steps {
        sh 'jccs check --ci --exit-zero --report checkstyle:jccs-checkstyle.xml'
    }
    post {
        always {
            recordIssues tool: checkStyle(pattern: 'jccs-checkstyle.xml')
        }
    }
}
```

Write `checkstyle:` before the path: a `.xml` path alone gives the JUnit format. Fatal and major findings are
errors, minor findings warnings. A file of the report looks like this:

```text
<file name="src/add.c">
  <error line="12" column="18" severity="warning" message="C-G7: trailing space(s)" source="jccs:epitech/global_scope/trailing_spaces" />
</file>
```

See [Report formats](../reference/report-formats.md#checkstyle).

## Other services

**Azure DevOps**, **CircleCI** and **Bitbucket Pipelines** run the same commands. Install **JCCS** as in
[Install JCCS in the job](#install-jccs-in-the-job), run the check, then publish `jccs-junit.xml` with the JUnit
task or setting of the service.

| Service                 | Publishes the JUnit report with                           |
|-------------------------|-----------------------------------------------------------|
| **Azure DevOps**        | The `PublishTestResults@2` task                           |
| **CircleCI**            | The `store_test_results` step                             |
| **Bitbucket Pipelines** | Automatic detection of `test-results/` or `test-reports/` |

On **Bitbucket Pipelines**, write the report into one of those directories:
`--report junit:test-results/jccs-junit.xml`.

## See also

- [GitHub Actions](ci-github.md): annotations and a job summary on **GitHub**
- [GitLab CI](ci-gitlab.md): the JUnit report in **GitLab** merge requests
- [CI trust model](ci-trust.md): what to protect before you gate untrusted changes
- [Reports](../guides/reports.md): every report format and when to use it
- [Exit codes](../reference/exit-codes.md): the full meaning of each exit code
