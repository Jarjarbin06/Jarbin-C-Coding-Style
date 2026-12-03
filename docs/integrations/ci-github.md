# Run JCCS in GitHub Actions

[Documentation](../README.md) › Integrations › GitHub Actions

Check the C sources of a repository on every push and pull request with **GitHub Actions**, with inline annotations,
a job summary and downloadable reports.

> [!WARNING]
> The **JCCS** action installs `jarbin-c-coding-style` from **PyPI**, where it is not published yet, so the action
> fails at its install step. Use [Run from a checkout](#run-from-a-checkout) until then.

## Contents

- [Before you start](#before-you-start)
- [Run from a checkout](#run-from-a-checkout)
- [What the job produces](#what-the-job-produces)
- [Upload SARIF to code scanning](#upload-sarif-to-code-scanning)
- [Use the JCCS action](#use-the-jccs-action)
- [Limits](#limits)
- [See also](#see-also)

## Before you start

- The repository holds the C sources to check, and its `.JCCS/.jccs.ini` if you tuned the rules.
- You know the **JCCS** release to install: a tag of the
  [JCCS repository](https://github.com/Jarjarbin06/Jarbin-C-Coding-Style). Read [CI trust model](ci-trust.md) before
  you gate pull requests from forks.

## Run from a checkout

This workflow clones a pinned **JCCS** release, installs it with `make install`, and checks the repository. Save it
as `.github/workflows/coding-style.yml`:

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
    env:
      JCCS_REF: v2.0.0
    steps:
      - uses: actions/checkout@v4
        with:
          fetch-depth: 0
      - uses: actions/setup-python@v5
        with:
          python-version: "3.12"
      - name: Install jccs
        run: |
          python -m pip install uv
          git clone --depth 1 --branch "$JCCS_REF" \
              https://github.com/Jarjarbin06/Jarbin-C-Coding-Style.git "$RUNNER_TEMP/jccs"
          make -C "$RUNNER_TEMP/jccs" install
          echo "$HOME/.local/bin" >> "$GITHUB_PATH"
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
- **`JCCS_REF`:** the tag to install. Pin it so that a new release never changes your gate without a commit.
- **`make install`:** creates the virtual environment in the clone and puts the `jccs` launcher in `~/.local/bin`,
  which `$GITHUB_PATH` adds to the `PATH` of the next steps.
- **`BASE_SHA`:** set on `pull_request` events only. The pull request job reports on the changed files; the push job
  checks the whole project. The value reaches the script through `env:`, never through `${{ }}` inside `run:`.
- **`if: always()`:** uploads the report even when `jccs check` fails the step with exit code `84`.

> [!NOTE]
> Under `--ci`, **JCCS** detects **GitHub Actions** (`GITHUB_ACTIONS=true`) and selects `--format github` when you do
> not pass `--format`. You do not need to add it.

## What the job produces

`jccs check --ci` in a **GitHub Actions** job gives four results:

| Result           | Where                                    | Content                                               |
|------------------|------------------------------------------|-------------------------------------------------------|
| Annotations      | Pull request files, job log              | One annotation per finding and per review item        |
| Job summary      | Run page, `$GITHUB_STEP_SUMMARY`         | Result, totals, findings by rule                      |
| Step outputs     | `$GITHUB_OUTPUT` of the step             | `findings`, `counted`, `exit_code`, `exit_reason`     |
| Report artifacts | Files given to `--report`                | Any report format, uploaded by your workflow          |

The annotations map severities to **GitHub** levels: `fatal` and `major` give `error`, `minor` gives `warning`,
`info` and review items give `notice`. The log looks like this:

```text
::warning file=src/add.c,line=12,col=18,endLine=12,endColumn=21,title=C-G7::trailing space(s)
::warning file=src/main.c,line=12,col=20,endLine=12,endColumn=21,title=C-L3%3Acomma::no space before a comma and one space after it
::notice file=include/demo.h,line=1,col=1,title=C-O3%3Alogical_entity (to review)::Does include/demo.h match a single logical entity, grouping only related functions?
...
jccs: 2 finding(s) (0 fatal, 0 major, 2 minor, 0 info), 11 to review; 2 finding(s) >= minor exceeded max_errors 0
```

**GitHub** displays a limited number of annotations per job. Past that limit, **JCCS** adds a notice that points to
the log. To emit fewer annotations, most severe first, add
[`--max-annotations <n>`](../reference/cli/check.md#--max-annotations), where `<n>` is the largest number to emit.

The job summary is Markdown appended to `$GITHUB_STEP_SUMMARY`:

```text
## jccs: failed

2 finding(s) >= minor exceeded max_errors 0

| Files analysed | Findings | Fatal | Major | Minor | Info | To review | Fixed |
|---:|---:|---:|---:|---:|---:|---:|---:|
| 3 | 2 | 0 | 0 | 2 | 0 | 11 | 0 |

| Rule | Findings |
|---|---:|
| `C-G7` global_scope/trailing_spaces | 1 |
| `C-L3` layout_inside_a_function_scope/spaces | 1 |
```

The step outputs are `key=value` lines appended to `$GITHUB_OUTPUT`:

```text
findings=2
counted=2
exit_code=84
exit_reason=2 finding(s) >= minor exceeded max_errors 0
```

Read them in a later step as `${{ steps.jccs.outputs.findings }}`, where `jccs` is the `id` of the check step.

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

## Use the JCCS action

The repository ships a composite action, [action.yml](../../action.yml). It sets up **Python** 3.12, installs
**JCCS**, runs `jccs check --ci --format github --report json:jccs.json`, uploads the reports as the `jccs-reports`
artifact, and fails the job with the exit code of `jccs check` at the end.

> [!WARNING]
> The install step runs `pipx install jarbin-c-coding-style`, which fails until the package is on **PyPI**. Use
> [Run from a checkout](#run-from-a-checkout) until then.

```yaml
jobs:
  jccs:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v4
        with:
          fetch-depth: 0
      - uses: Jarjarbin06/Jarbin-C-Coding-Style@v2.0.0
        with:
          fail-on: minor
          sarif: true
```

| Input             | Default | Effect                                                                         |
|-------------------|---------|--------------------------------------------------------------------------------|
| `version`         | empty   | Version installed with **pipx**; empty installs the latest release             |
| `path`            | empty   | Space-separated files or directories to check; empty checks the whole project  |
| `root`            | `.`     | `--root`                                                                       |
| `config`          | empty   | `--config`; empty uses the project `.JCCS/.jccs.ini`                           |
| `fail-on`         | empty   | `--fail-on`; empty uses the configuration                                      |
| `max-errors`      | empty   | `--max-errors`; empty uses the configuration                                   |
| `changed-only`    | `auto`  | `--changed-only`; `auto` uses the pull request base, `none` checks everything  |
| `max-annotations` | empty   | `--max-annotations`; empty emits every annotation                              |
| `sarif`           | `false` | `true` writes `jccs.sarif` and uploads it to code scanning, except from forks  |
| `exit-zero`       | `false` | `true` adds `--exit-zero`: findings never fail the job                         |

The action has two outputs: `findings` (the number of findings) and `exit_code` (the exit code of `jccs check`).
With `changed-only: auto`, a `push` event checks the whole project.

## Limits

- **Shallow clones:** `actions/checkout` fetches one commit by default. `--changed-only` then stops with exit code
  `4` and the hint `This is a shallow clone: fetch the history (actions/checkout with fetch-depth: 0)`.
- **Forks:** pull requests from forks run with a read-only token. Annotations and the job summary still work; the
  SARIF upload does not.
- **Code scanning:** it needs a repository where code scanning is available. Private repositories may need
  **GitHub Advanced Security**.
- **Gate strength:** a pull request can edit `.JCCS/.jccs.ini` in the same change. See
  [CI trust model](ci-trust.md) to protect the configuration.

## See also

- [CI trust model](ci-trust.md): what to protect before you gate untrusted pull requests
- [Reports](../guides/reports.md): choose the report formats to upload
- [`jccs check` reference](../reference/cli/check.md): every flag used in these workflows
- [Exit codes](../reference/exit-codes.md): what each exit code of `jccs check` means
- [Installation](../getting-started/installation.md): the same checkout install on your machine
