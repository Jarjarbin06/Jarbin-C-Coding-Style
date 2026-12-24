# Secure JCCS on untrusted changes

[Documentation](../README.md) › Integrations › CI trust model

What **JCCS** guarantees when it checks code you do not trust, such as pull requests from forks, and what your
pipeline must do to keep the gate meaningful.

## What JCCS guarantees

`jccs check` treats the project it checks as data:

- **No code execution:** it runs no build, no script and no plugin from the checked project. Custom rules are `.ini`
  files, read as data.
- **No network:** `jccs check` makes no network call. Only `jccs update` reaches the network.
- **No escape from the root:** it never follows symbolic links, and refuses a path outside the project root with
  exit code `4`.
- **Bounded reads:** a file larger than the `max_file_size` setting of the configuration is listed but not read.
- **Bounded memory:** since 3.9.2, `max_memory` or `--max-memory` sets a memory budget: a file too large for it, or a
  run that reaches it, stops the check with exit code `4` and no report.
- **Controlled git:** git runs with an argument list, never a shell, and with a timeout. No `GIT_*` variable of the
  job reaches it, so `GIT_DIR` cannot point it at another repository.
- **No option injection:** a ref given to `--changed-only` is never read as a git option, even when it starts with
  `-`.

For example, a path outside the project stops the check:

```bash
jccs check --ci /etc/hostname
```

```text
jccs: error: '/etc/hostname' is outside the project root '/home/user/project'.
```

A file over `max_file_size` gives one `info` line instead of findings, shown with `--min-severity info`:

```text
src/big.c:1:1: info [jccs/file-skipped] file not analysed: larger than 1048576 bytes
```

## What the pipeline must do

### Protect the configuration

A change can edit `.JCCS/jccs.ini` or add custom rules in `.JCCS/rules/` to weaken the gate. When authors must not
be able to do that, check with a configuration they cannot change, from the base branch or from a repository of your
organisation:

```bash
git show origin/main:.JCCS/jccs.ini > "$RUNNER_TEMP/jccs.ini"
jccs check --ci --config "$RUNNER_TEMP/jccs.ini"
```

The custom rules directory of a configuration is resolved next to that configuration file, so the custom rules of
the change are not loaded either. Tracked files are always checked: a change cannot hide a tracked file by adding it
to `.gitignore`.

Since 3.8.0, a [baseline](../guides/adopting.md) hides the findings it lists, and a change can add its own findings to
it. The `baseline` key of a configuration is relative to the project root, so take the file from the base branch too
and name it with `--baseline`, which wins over the key:

```bash
git show origin/main:.JCCS/baseline.json > "$RUNNER_TEMP/baseline.json"
jccs check --ci --config "$RUNNER_TEMP/jccs.ini" --baseline "$RUNNER_TEMP/baseline.json"
```

### Run the right trigger

On **GitHub Actions**, use `pull_request`, not `pull_request_target`, for a workflow that checks out the code of the
pull request. `pull_request_target` runs with the secrets and the write token of the base repository.

```yaml
on:
  pull_request:
permissions:
  contents: read
```

### Pin versions

Pin the **JCCS** release you install (a tag) and the version of every action the workflow uses. A new release then
never changes your gate without a reviewed commit.

```yaml
      - uses: actions/checkout@v4
      - run: pipx install "jarbin-c-coding-style==3.10.0"
```

### Restore the cache from trusted runs

Since 2.1.0, `jccs check --ci --cache <dir>` reuses the results stored in `<dir>`. **JCCS** trusts the content of
that directory: a cache crafted by someone else can make it report a file as clean without analysing it.

- Write the cache only from jobs on protected branches, such as the default branch.
- Never restore, in a protected job, a cache written by a pull request from a fork or by an unprotected branch.
- When in doubt, run the gate without `--cache`: under `--ci`, the cache is off by default.

### Review suggestions

Since 3.9.0, [fix suggestions](ci-github.md#post-fix-suggestions) need a token that writes to the pull request:
`pull-requests: write` on **GitHub**, a project access token with the `api` scope on **GitLab**
([Post fix suggestions](ci-gitlab.md#post-fix-suggestions)).

- A pull request from a fork runs with a read-only token: it gets no review, and the step does not fail. Do not use
  `pull_request_target` to give it one: that event runs the workflow of the base branch with write access on the code
  of the fork.
- The suggestions are text written by **JCCS** from the code of the pull request. They change nothing until a person
  commits them, and an unsafe fix says so in its comment.

### Scan everything regularly

`--changed-only` and `--changed-lines` check only what a change touches. Run a full `jccs check --ci` on the default
branch, on each push or on a schedule, so that findings outside the changed files stay visible. On **GitHub
Actions**, add a weekly run to the triggers of the workflow:

```yaml
on:
  push:
    branches: [main]
  schedule:
    - cron: "0 6 * * 1"
```

## Treat results as advisory

**JCCS** is an unofficial tool. Its results do not claim equivalence with the official **Epitech** checker: use them
as feedback, not as a grade.

## See also

- [GitHub Actions](ci-github.md): a workflow that follows these rules
- [GitLab CI](ci-gitlab.md): the same check in **GitLab** pipelines
- [Configuration](../guides/configuration.md): what `.JCCS/jccs.ini` controls
- [Custom rules](../guides/custom-rules.md): how custom rules are defined and loaded
- [Caching](../guides/caching.md): what the result cache stores and how CI uses it
