# JCCS in other CI systems

Every CI uses the same contract: install a pinned JCCS, run `jccs check --ci`, publish the reports, read the exit
code.

| Exit code | Meaning                                       |
|-----------|-----------------------------------------------|
| 0         | No failing finding                            |
| 84        | Findings at or above the threshold            |
| 1         | A check crashed (never masked)                |
| 2         | Bad command line                              |
| 3         | Invalid configuration                         |
| 4         | Environment problem (git, unreadable files)   |

`--exit-zero` turns 84 into 0 for report-only stages. `--ci` reports are byte-identical for identical input.

## GitLab CI

```yaml
coding-style:
  image: python:3.12
  variables:
    GIT_DEPTH: "0"            # --changed-only needs the base branch history
  script:
    - pip install jarbin-c-coding-style
    - jccs info --check-env
    - jccs check --ci --report junit:jccs-junit.xml --report json:jccs.json
        --changed-only "${CI_MERGE_REQUEST_DIFF_BASE_SHA:-HEAD~1}"
  artifacts:
    when: always
    reports:
      junit: jccs-junit.xml
    paths:
      - jccs.json
```

The JUnit report has one test suite per file and one test case per finding, so merge requests show the findings in
the test report widget.

## Jenkins

```groovy
stage('Coding style') {
    steps {
        sh 'jccs check --ci --exit-zero --report junit:jccs-junit.xml --report sarif:jccs.sarif'
    }
    post {
        always {
            junit 'jccs-junit.xml'
            // Optional, with the Warnings Next Generation plugin:
            // recordIssues tool: sarif(pattern: 'jccs.sarif')
        }
    }
}
```

## Azure DevOps, CircleCI, Bitbucket Pipelines

Run the same command and publish `jccs-junit.xml` with the provider's JUnit task:

```bash
jccs check --ci --report junit:jccs-junit.xml --report json:jccs.json
```

## Preflight

```bash
jccs info --check-env    # exit 4 when Python or a dependency is wrong
jccs info --json         # version, build, rule counts, for the logs
```
