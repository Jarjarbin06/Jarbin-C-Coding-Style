# JCCS in GitHub Actions

JCCS ships a composite action (`action.yml` at the root of this repository).

> **Status:** the action installs JCCS from PyPI (`pipx install jarbin-c-coding-style`). It works once JCCS is
> published there (plan 12). Until then, install JCCS yourself in a previous step and call `jccs check --ci`
> directly (see "Without the action").

## Minimal workflow

```yaml
name: coding-style
on:
  pull_request:
  push:
    branches: [main]

permissions:
  contents: read
  security-events: write   # only needed with sarif: true

jobs:
  jccs:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v4
        with:
          fetch-depth: 0     # --changed-only needs the history of the base branch
      - uses: Jarjarbin06/Jarbin-C-Coding-Style@v2
        with:
          fail-on: minor
          sarif: true
```

## Inputs

| Input             | Default | Maps to                                                                  |
|-------------------|---------|--------------------------------------------------------------------------|
| `version`         | latest  | pinned install (`jarbin-c-coding-style==<version>`)                      |
| `path`            | —       | positional paths (space-separated)                                       |
| `root`            | `.`     | `--root`                                                                 |
| `config`          | —       | `--config`                                                               |
| `fail-on`         | —       | `--fail-on`                                                              |
| `max-errors`      | —       | `--max-errors`                                                           |
| `changed-only`    | `auto`  | `--changed-only`: the PR base SHA on `pull_request`, `none` to check all |
| `max-annotations` | —       | `--max-annotations`                                                      |
| `sarif`           | `false` | `--report sarif:jccs.sarif`, uploaded to code scanning                   |
| `exit-zero`       | `false` | `--exit-zero` (report-only stage)                                        |

Outputs: `findings`, `exit_code`.

## What you get

- Inline annotations on the pull request (`--format github`). GitHub displays at most 50 annotations per job;
  `--max-annotations` caps them and a notice points to the full report.
- A job summary: totals, findings by rule, result (written to `$GITHUB_STEP_SUMMARY` by `jccs check --ci`).
- Step outputs `findings`, `counted`, `exit_code`, `exit_reason` (written to `$GITHUB_OUTPUT`).
- `jccs.json` (and `jccs.sarif`) uploaded as the `jccs-reports` artifact.
- With `sarif: true`, results in the Security tab (code scanning).

## Without the action

```yaml
      - run: jccs info --check-env
      - run: jccs check --ci --report json:jccs.json --report sarif:jccs.sarif --changed-only "${{ github.event.pull_request.base.sha || 'HEAD~1' }}"
```

Under `--ci`, JCCS selects `--format github` by itself when `GITHUB_ACTIONS=true` and no `--format` is given.

## Constraints

- **Shallow clones:** `actions/checkout` fetches one commit by default. `--changed-only` then fails with exit 4 and
  says how to fix it: use `fetch-depth: 0`, or `git fetch origin <base>`.
- **Forks:** pull requests from forks get a read-only token; the action skips the SARIF upload and relies on
  annotations and the job summary.
- **Code scanning** needs `security-events: write` and a repository where code scanning is available (private
  repositories may need extra licensing).
- See [ci-trust.md](ci-trust.md) before gating untrusted pull requests.
