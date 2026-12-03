# Run JCCS in other CI services

[Documentation](../README.md) › Integrations › Other CI

Run **JCCS** in **Jenkins**, **Azure DevOps**, **CircleCI**, **Bitbucket Pipelines** or any CI service that runs
shell commands and reads JUnit reports.

## Contents

- [The CI contract](#the-ci-contract)
- [Install JCCS in the job](#install-jccs-in-the-job)
- [Run the check](#run-the-check)
- [Jenkins](#jenkins)
- [Other services](#other-services)
- [See also](#see-also)

## The CI contract

Every CI service uses the same four steps:

1. Install a pinned **JCCS** release.
2. Run `jccs check --ci`.
3. Publish the reports.
4. Read the exit code.

`--ci` turns colours and interactive output off and gives one line per diagnostic. For the same files and
configuration, the reports of two `--ci` runs are byte-identical.

| Exit code | Meaning                                    |
|----------:|--------------------------------------------|
| `0`       | No failing finding                         |
| `84`      | Findings at or above the threshold         |
| `1`       | A check or **JCCS** crashed                |
| `2`       | Bad command line                           |
| `3`       | Invalid configuration or rule file         |
| `4`       | Environment problem (git, network, files)  |
| `130`     | Interrupted (<kbd>Ctrl</kbd>+<kbd>C</kbd>) |

[`--exit-zero`](../reference/cli/check.md#--exit-zero) turns exit code `84` into `0` for report-only stages. It never
hides the other exit codes.

## Install JCCS in the job

**JCCS** installs from a clone of its repository. The job needs **Python** 3.12, `git`, `make`, and access to
**GitHub** and **PyPI**.

```bash
python3 -m pip install uv
git clone --depth 1 --branch v2.0.0 https://github.com/Jarjarbin06/Jarbin-C-Coding-Style.git "$HOME/jccs"
make -C "$HOME/jccs" install
export PATH="$HOME/.local/bin:$PATH"
jccs info --check-env
```

Replace `v2.0.0` with the release tag you want, and keep it pinned. `make install` puts the `jccs` launcher in
`~/.local/bin`, or in `/usr/local/bin` when the job runs as `root`. `jccs info --check-env` exits with exit code `4`
when **Python**, a dependency or `git` is wrong, so a broken install fails the job before the check.

> [!WARNING]
> `pipx install jarbin-c-coding-style` does not work yet: the package is not on **PyPI**. Install from a clone, as
> above.

## Run the check

```bash
jccs check --ci --report junit:jccs-junit.xml --report json:jccs.json
```

To check only the files a change touches, add [`--changed-only <ref>`](../reference/cli/check.md#--changed-only),
where `<ref>` is the base commit of the change. It needs the history of that commit: disable shallow clones.

The JUnit report has one test suite per file and one test case per finding and per review item. Counted findings are
failures (`fatal` ones are errors); review items and findings below `--fail-on` pass, with their text in
`system-out`. Keep `jccs.json` as an artifact: it holds every diagnostic, for later analysis.

To log the version and build of **JCCS** that ran the check, add:

```bash
jccs info --json
```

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
'jccs.sarif')`.

## Other services

**Azure DevOps**, **CircleCI** and **Bitbucket Pipelines** run the same commands. Install **JCCS** as in
[Install JCCS in the job](#install-jccs-in-the-job), run the check, then publish `jccs-junit.xml` with the JUnit
task or setting of the service.

| Service                 | Publishes the JUnit report with                          |
|-------------------------|----------------------------------------------------------|
| **Azure DevOps**        | The `PublishTestResults@2` task                          |
| **CircleCI**            | The `store_test_results` step                            |
| **Bitbucket Pipelines** | Automatic detection of `test-results/` or `test-reports/` |

On **Bitbucket Pipelines**, write the report into one of those directories:
`--report junit:test-results/jccs-junit.xml`.

## See also

- [GitHub Actions](ci-github.md): annotations and a job summary on **GitHub**
- [GitLab CI](ci-gitlab.md): the JUnit report in **GitLab** merge requests
- [CI trust model](ci-trust.md): what to protect before you gate untrusted changes
- [Reports](../guides/reports.md): every report format and when to use it
- [Exit codes](../reference/exit-codes.md): the full meaning of each exit code
