# Run JCCS in GitLab CI

[Documentation](../README.md) › Integrations › GitLab CI

Check the C sources of a project in every **GitLab CI** pipeline, and show the findings in the test report of merge
requests.

**JCCS** does not detect **GitLab CI**: under `--ci` it keeps the text format. It works through its generic CI
contract: `jccs check --ci`, a JUnit report, since 3.8.0 a **Code Quality** report, and the exit code.

## Contents

- [Before you start](#before-you-start)
- [Add the job](#add-the-job)
- [Read the test report](#read-the-test-report)
- [Show findings in merge requests](#show-findings-in-merge-requests)
- [Gate or report only](#gate-or-report-only)
- [Detect a rejected project](#detect-a-rejected-project)
- [Cache results between pipelines](#cache-results-between-pipelines)
- [Use several cores](#use-several-cores)
- [Post fix suggestions](#post-fix-suggestions)
- [Check the result](#check-the-result)
- [See also](#see-also)

## Before you start

- The project holds the C sources to check, and its `.JCCS/jccs.ini` if you tuned the rules.
- The runner can reach **PyPI** to install **JCCS**.
- You know the **JCCS** version to install: a release of
  [jarbin-c-coding-style](https://pypi.org/project/jarbin-c-coding-style/).

## Add the job

Add this job to `.gitlab-ci.yml`:

```yaml
jccs:
  image: python:3.12
  variables:
    GIT_DEPTH: "0"
    JCCS_VERSION: "3.10.0"
  rules:
    - if: $CI_PIPELINE_SOURCE == "merge_request_event"
    - if: $CI_COMMIT_BRANCH == $CI_DEFAULT_BRANCH
  before_script:
    - pip install "jarbin-c-coding-style==$JCCS_VERSION"
    - jccs info --check-env
  script:
    - |
      if [ -n "${CI_MERGE_REQUEST_DIFF_BASE_SHA:-}" ]; then
        jccs check --ci --report junit:jccs-junit.xml --report json:jccs.json \
            --changed-only "$CI_MERGE_REQUEST_DIFF_BASE_SHA"
      else
        jccs check --ci --report junit:jccs-junit.xml --report json:jccs.json
      fi
  artifacts:
    when: always
    reports:
      junit: jccs-junit.xml
    paths:
      - jccs.json
```

How the job works:

- **`image: python:3.12`:** provides **Python** 3.12 and `git`. The container is thrown away after the job, so
  `pip install` needs no **pipx**.
- **`GIT_DEPTH: "0"`:** clones the full history. `--changed-only` needs the merge request base commit.
- **`JCCS_VERSION`:** the version to install. Pin it so that a new release never changes your gate without a commit.
- **`CI_MERGE_REQUEST_DIFF_BASE_SHA`:** set in merge request pipelines only. The merge request job reports on the
  changed files; the default branch job checks the whole project.
- **`when: always`:** keeps the reports when `jccs check` fails the job with exit code `84`.

## Read the test report

The JUnit report has one test suite per file and one test case per finding and per review item shown. Since 2.1.0,
diagnostics below `minor`, most review items included, are left out unless you add
[`--min-severity info`](../reference/cli/check.md#--min-severity):

| Diagnostic                                          | JUnit result                  |
|-----------------------------------------------------|-------------------------------|
| Finding at or above `--fail-on`, severity `fatal`   | `<error>`                     |
| Finding at or above `--fail-on`, other severities   | `<failure>`                   |
| Finding below `--fail-on`, review item              | Passed, text in `system-out`  |
| File without diagnostic                             | One passed case named `clean` |

A failing test case looks like this:

```text
<testcase name="C-G7 12:18" classname="src/add.c">
  <failure type="C-G7" message="trailing space(s)">src/add.c:12:18: minor [C-G7] trailing space(s)</failure>
</testcase>
```

Since 3.0.0, each test suite also starts with a `<properties>` block that names the ruleset of each language, such as
`<property name="ruleset.c" value="jccs:epitech" />`.

**GitLab** shows the failed cases in the test summary of the merge request and in the **Tests** tab of the
pipeline. With [`--summary-only`](../reference/cli/check.md#--summary-only), the report holds one test case per file
instead, which keeps the test report short on large projects:

```bash
jccs check --ci --summary-only --report junit:jccs-junit.xml
```

Each file then gives one case named `summary`:

```text
<testcase name="summary" classname="include/demo.h" />
```

## Show findings in merge requests

Since 3.8.0, the `codeclimate` format writes the report that **GitLab** Code Quality reads. The merge request widget
then lists the findings the branch adds or fixes, and the diff marks their lines. Add a report to the `script`
commands and declare it as a `codequality` artifact:

```yaml
jccs:
  script:
    - jccs check --ci --report codeclimate:gl-code-quality.json --report junit:jccs-junit.xml
  artifacts:
    when: always
    reports:
      codequality: gl-code-quality.json
      junit: jccs-junit.xml
```

- **Format name:** write `codeclimate:` before the path. A `.json` path alone gives the `json` format.
- **Paths:** the paths of the report are relative to the project root. Run `jccs check` from the repository root, or
  with `--root` at the repository root, so that **GitLab** finds the files.
- **Fingerprints:** each issue carries the **JCCS** fingerprint, so **GitLab** matches a finding between the source
  and target branches even when its line moved.

An issue of `gl-code-quality.json` looks like this:

```json
{
  "type": "issue",
  "check_name": "jccs:epitech/global_scope/trailing_spaces",
  "description": "C-G7: trailing space(s)",
  "categories": [
    "Style"
  ],
  "severity": "minor",
  "fingerprint": "eef02cfefc184d830c2dcaeb838bca73",
  "location": {
    "path": "src/add.c",
    "lines": {
      "begin": 12
    }
  }
}
```

The fields are described in [Report formats](../reference/report-formats.md#code-climate).

## Gate or report only

The job fails when `jccs check` exits with a non-zero code. Choose how strict it is:

| Goal                                  | Add to `jccs check`                                                  |
|---------------------------------------|----------------------------------------------------------------------|
| Fail only on serious findings         | [`--fail-on major`](../reference/cli/check.md#--fail-on)             |
| Tolerate existing findings for a time | [`--max-errors <n>`](../reference/cli/check.md#--max-errors)         |
| Fail only on new findings             | [`--baseline <path>`](../reference/cli/check.md#--baseline)          |
| Fail only on the changed lines        | [`--changed-lines <ref>`](../reference/cli/check.md#--changed-lines) |
| Never fail on findings                | [`--exit-zero`](../reference/cli/check.md#--exit-zero)               |

For example, this `script` line fails the job only on `major` and `fatal` findings:

```bash
jccs check --ci --fail-on major --report junit:jccs-junit.xml --report json:jccs.json
```

`<n>` is the number of counted findings the job tolerates. A baseline lists the known findings one by one, so a new
finding fails the job even when an old one was fixed: see [Adopt JCCS on an existing project](../guides/adopting.md).
`--exit-zero` turns exit code `84` into `0` only: a crash (`1`), a bad command line (`2`), a bad configuration (`3`) or
an environment problem (`4`) still fails the job.

## Detect a rejected project

Since 2.2.0, when `.JCCS/jccs.ini` sets [`[limits]`](../reference/configuration-file.md#limits), as the `epitech`
preset of `jccs init` does, a severity over its limit fails the job with exit code `84`. The log then holds the
`Limits (Epitech TA): REJECTED` line after the result, and `--ci` adds a line for scripts on standard error:

```text
jccs: limits: status=rejected name="Epitech TA" fatal=0/0 major=5/0 minor=12/3
```

To report the verdict without failing the job, add `--exit-zero` and read `run.limits.status` of the JSON report in
a later line of the `script`, with `jq` installed in the image:

```bash
jq -r '.run.limits.status // "none"' jccs.json
```

The output is `accepted`, `rejected`, or `none` without limits. See
[Compare with grader limits](../guides/limits.md#detect-the-verdict-in-ci).

## Cache results between pipelines

Since 2.1.0, `jccs check` can reuse the results of unchanged files. Under `--ci` the cache is off; turn it on with
[`--cache <dir>`](../reference/cli/check.md#--cache) and keep the directory with the **GitLab** `cache` keyword.

1. Add a cache to the `jccs` job, one per branch:

   ```yaml
   jccs:
     cache:
       key: jccs-$CI_COMMIT_REF_SLUG
       paths:
         - .JCCS/cache
       when: always
   ```

2. Add `--cache .JCCS/cache` to both `jccs check` commands of the `script`:

   ```bash
   jccs check --ci --cache .JCCS/cache --report junit:jccs-junit.xml --report json:jccs.json
   ```

- **`key`:** each branch reads and writes its own cache, so a merge request pipeline never writes the cache of the
  default branch.
- **Other files:** to start from an empty cache when the configuration changes, add the files of the configuration
  to the key with `key: files:`, as in the next example.
- **`when: always`:** uploads the cache even when `jccs check` fails the job with exit code `84`.
- **Protected branches:** by default, **GitLab** also keeps the caches of protected branches apart from the others.
  Keep that project setting on: a job on an unprotected branch then cannot write a cache that a protected branch
  reads.

Since 3.8.0, `jccs info --cache-key` prints a key computed from the **JCCS** version, the enabled addons and the
project configuration (see [Key the CI cache](../guides/caching.md#key-the-ci-cache)). **GitLab** reads the `cache`
key before the script runs, so name the files it depends on instead:

```yaml
jccs:
  cache:
    key:
      files:
        - .JCCS/jccs.ini
      prefix: jccs-$CI_COMMIT_REF_SLUG
    paths:
      - .JCCS/cache
    when: always
```

`key: files:` takes at most two files; the custom rules folder is not among them. Add `jccs info --cache-key` to the
`before_script` to print the full key in the job log and compare two pipelines.

The first pipeline of a branch starts with an empty cache. See
[CI trust model](ci-trust.md#restore-the-cache-from-trusted-runs) for why the cache must not cross from untrusted
branches to protected ones.

## Use several cores

Since 3.3.0, `jccs check` checks a large project in several worker processes, one per CPU the job may use
(`--parallel auto`, the default). The report and the exit code do not depend on the number of workers.

- **CPU quota:** **JCCS** counts the CPUs in the affinity mask of the process. A container limited by a CPU time
  quota only (`docker run --cpus`) still sees every CPU of the host: set `-p` to the quota, such as `-p 2`.
- **Memory limit:** since 3.9.2, give **JCCS** a budget well below the memory of the runner or container, such as
  `--max-memory 1G`. It starts fewer workers to fit, and stops with exit code `4` when the run reaches the budget.
  See [Limit the memory of a check](../guides/configuration.md#limit-the-memory-of-a-check).
- **Reproducible timings:** to compare the duration of the check between pipelines, run it in one process:

  ```bash
  jccs check --ci -p 1 --report json:jccs.json
  ```

On a **Docker** executor, the `cpus` setting of the runner is such a quota.

## Post fix suggestions

Since 3.9.0, a merge request job can post the fixes of the findings on its changed lines as discussions with
suggestions, which the author applies with **Apply suggestion**. `jccs check` writes the
[review report](../reference/report-formats.md#review), then the poster that ships with **JCCS** sends it to the
merge request:

```yaml
jccs-review:
  image: python:3.12
  variables:
    GIT_DEPTH: "0"
    JCCS_VERSION: "3.10.0"
  rules:
    - if: $CI_PIPELINE_SOURCE == "merge_request_event"
  before_script:
    - pip install "jarbin-c-coding-style==$JCCS_VERSION"
  script:
    - jccs check --ci --exit-zero --changed-lines "$CI_MERGE_REQUEST_DIFF_BASE_SHA" --report review:jccs-review.json
    - python -m sources.integrations.review.post gitlab jccs-review.json
```

- **Token:** the job token cannot always write discussions. Create a project access token with the `api` scope and
  the `Developer` role, store it as a masked CI/CD variable named `JCCS_REVIEW_TOKEN`; the poster uses it before
  `CI_JOB_TOKEN`.
- **One discussion per fix,** on the first line it replaces, with a `suggestion:-0+N` block that covers its lines.
- **Next pipelines:** the notes of the findings still there are updated, those of the findings that are gone are
  deleted, new ones are added. Notes without the hidden JCCS marker are never touched.
- **Limit:** at most 30 discussions per pipeline; one note counts the others.
- A refused request prints why on standard error and does not fail the job.

## Check the result

1. Open a merge request that changes a C file.
2. Open the pipeline and the `jccs` job: the log ends with the `Result:` line of `jccs check`.
3. Open the merge request: the test summary lists the failing findings, and the `jccs.json` artifact is attached to
   the job.

If `--changed-only` stops with exit code `4` and this hint, `GIT_DEPTH` is not `"0"`:

```text
hint: This is a shallow clone: fetch the history (actions/checkout with fetch-depth: 0) or run git fetch origin main.
```

## See also

- [CI trust model](ci-trust.md): protect the configuration before you gate untrusted merge requests
- [Other CI](ci-other.md): the generic CI contract, for **Jenkins** and other services
- [Reports](../guides/reports.md): the other report formats you can keep as artifacts
- [Exit codes](../reference/exit-codes.md): what each exit code of `jccs check` means
