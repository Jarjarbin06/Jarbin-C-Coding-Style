# Adopt JCCS on an existing project

[Documentation](../README.md) › Guides › Adopting

Start using **JCCS** on a project that already has findings, without fixing them all first: hide the known findings
with a baseline, report only the lines a change touches, and gate your CI on new findings only. Since 3.8.0.

## Contents

- [Before you start](#before-you-start)
- [Hide the known findings](#hide-the-known-findings)
- [Apply the baseline to every run](#apply-the-baseline-to-every-run)
- [Prune the fixed findings](#prune-the-fixed-findings)
- [Report only the changed lines](#report-only-the-changed-lines)
- [Combine both filters](#combine-both-filters)
- [Gate the CI on new findings](#gate-the-ci-on-new-findings)
- [Limits](#limits)
- [See also](#see-also)

## Before you start

- **JCCS** 3.8.0 or later runs in your project: `jccs --version` prints the version.
- For changed lines, the project is a git work tree and the reference you compare with exists locally.

| Tool                                        | Hides                                        | Use it when                                    |
|---------------------------------------------|----------------------------------------------|------------------------------------------------|
| Baseline                                    | Every finding listed in a committed file     | The project has findings nobody will fix soon  |
| `--changed-lines <ref>`                     | Findings outside the lines changed since ref | Reviews and hooks should judge the change only |
| [Inline directive](suppressing-findings.md) | One finding, with a reason, in the code      | A finding is accepted for good                 |

## Hide the known findings

1. Write a baseline: `jccs check --baseline-write <path>` runs the check and records every finding of the run in
   `<path>`. Store it in the repository, such as in `.JCCS/baseline.json`:

   ```bash
   jccs check --baseline-write .JCCS/baseline.json
   ```

   The check output is printed as usual, the exit code is `0`, and standard error says:

   ```text
   jccs: baseline written to .JCCS/baseline.json: 4 finding(s); 6 fatal, review or unsuppressible item(s) not written
   ```

   The line gives the findings written, then the results left out of the file (see **Not listed** below). With
   `--min-severity`, it also counts the findings written although hidden: `4 finding(s) (4 below --min-severity major)`.

2. Commit the file. It lists one finding per line, sorted by path then rule, so its diff stays readable:

   ```json
   {
     "schema_version": 1,
     "jccs_version": "3.10.0",
     "created": "2026-12-22T08:41:26Z",
     "findings": [
       {"fingerprint": "72e5a96d833aecf59317325816281214", "rule": "jccs:epitech/layout_inside_a_function_scope/blank_lines", "path": "src/main.c"},
       {"fingerprint": "839041cfa3dc6110bbebed6e6a0ed465", "rule": "jccs:epitech/layout_inside_a_function_scope/blank_lines", "path": "src/main.c"},
       {"fingerprint": "80dda44186e25524ac94f55428167937", "rule": "jccs:epitech/layout_inside_a_function_scope/spaces", "path": "src/main.c"},
       {"fingerprint": "e6de59896a69865a7c1f47e25c420f45", "rule": "jccs:epitech/layout_inside_a_function_scope/spaces", "path": "src/main.c"}
     ]
   }
   ```

3. Check with the baseline: [`--baseline <path>`](../reference/cli/check.md#--baseline) hides every finding the
   file lists. The path is relative to the working directory:

   ```bash
   jccs check --baseline .JCCS/baseline.json
   ```

   After you fix one known finding and add a function with two new ones, the output looks like this:

   ```text
   src/main.c:21:14: minor [C-L3:comma] no space before a comma and one space after it
   src/main.c:23:13: minor [C-L3:binary_operator] operator '-' must have one space on both sides

   Findings by rule:
     C-L3     2  Spaces

   Files analysed: 1  |  Findings: 2 (0 fatal, 0 major, 2 minor, 0 info)  |  To review: 0  |  Hidden: 11 below minor
   Baseline: 3 known finding(s) hidden, 1 fixed (run --baseline-write to prune them)
   Result: FAILED (2 finding(s) >= minor exceeded max_errors 0)
   ```

- **Hidden:** a known finding is not shown, not counted by `fail_on`, `max_errors` or the limits, and not in the
  reports. The exit code judges the new findings only.
- **Matching:** each finding has a fingerprint built from its rule, its path and the text of its line, so it survives
  line shifts. A file-level finding (line 1, column 1, about the whole file, such as a missing header) uses its rule
  and its path only, so a comment added at the top of the file keeps it known (since 3.9.1). An entry hides one
  finding: when the file lists a finding twice, a third identical one is new.
- **Fixed:** the entries that match no finding. In a partial run (paths, `--changed-only`, `--only`, `--include`),
  only the entries of the analysed files and of the rules that ran count.
- **Not listed:** review items, suppressed findings, `fatal` findings, internal `jccs/*` diagnostics and the rules that
  cannot be suppressed are never written to the file.

> [!NOTE]
> A baseline file elsewhere in the project, such as at its root, is itself one of the analysed files. Keep it in
> `.JCCS/`, which is never analysed.

## Apply the baseline to every run

Set `baseline` in the `[jccs]` section of `.JCCS/jccs.ini`, relative to the project root:

```ini
[jccs]
baseline = .JCCS/baseline.json
```

Every `jccs check` of the project then applies it, and so do the runs of `jccs ui`. `jccs watch` does not.

- **`--baseline <path>`:** uses another file for one run; the flag wins over the key.
- **`--no-baseline`:** ignores the key for one run, to see every finding. In the example above, the run then ends
  with `Result: FAILED (5 finding(s) >= minor exceeded max_errors 0)`.
- **Errors:** a missing file, a file that is not valid JSON, or a file written by a newer **JCCS** stops the run with
  exit code `3`. See [Baseline file cannot be read](../troubleshooting.md#baseline-file-cannot-be-read).

`--baseline` cannot be combined with `--baseline-write`, `--since-last` or `--no-baseline` (exit code `2`).

## Prune the fixed findings

The fixed entries stay in the file until you write it again. Write it again from a full run, then review its diff:

```bash
jccs check --baseline-write .JCCS/baseline.json
git diff --stat .JCCS/baseline.json
```

Writing again also records the new findings of the run as known: check the diff before you commit it.

`jccs check --fix` with a baseline fixes the known findings too. They then count as fixed in the `Baseline` line, and
the next `--baseline-write` removes them.

A run that crashed (exit code `1`) or reached its [`--timeout`](../reference/cli/check.md#--timeout) budget (exit
code `5`) writes no file:

```text
jccs: baseline not written: time budget of 0.001 s exceeded: 1 file(s) not analysed; 0 finding(s) >= minor in the files analysed
```

`--baseline-write` cannot be combined with `--stdin`, `--diff`, `--rollback` or `--changed-lines` (exit code `2`).

## Report only the changed lines

[`--changed-lines <git-ref>`](../reference/cli/check.md#--changed-lines) reports only the findings whose lines overlap
a line added or changed since `<git-ref>`, and every finding of a new file:

```bash
jccs check --changed-lines origin/main
```

With the change above, compared with the last commit (`--changed-lines HEAD`), the output ends with:

```text
Files analysed: 1  |  Findings: 2 (0 fatal, 0 major, 2 minor, 0 info)  |  To review: 0  |  Hidden: 5 below minor
Changed lines: 1 file(s), 6 line(s) since HEAD  (8 finding(s) outside them)
Result: FAILED (2 finding(s) >= minor exceeded max_errors 0)
```

- **Changes:** the work tree is compared with the merge base of `<git-ref>` and `HEAD`: committed, staged and unstaged
  changes count, and renamed files are followed. Untracked files count as new. A deleted line marks no line.
- **Spans:** a finding counts when any line from its start to its end changed. A function that grows too long by one
  new line is reported.
- **Files:** only the changed files are analysed, as with `--changed-only <git-ref>`, which it implies.
- **`:staged`:** `--changed-lines :staged` compares the index with `HEAD`, for a pre-commit hook, and checks the
  content of the index, not the work tree (since 3.9.1): unstaged edits do not change the result. The line then says
  `staged` instead of `since <ref>`.
- **Fixes:** with [`--fix`](fixing.md), only the fixes inside the changed lines are applied (since 3.9.1).

After `git add src/main.c`, `jccs check --changed-lines :staged` gives:

```text
Changed lines: 1 file(s), 6 line(s) staged  (8 finding(s) outside them)
```

`--changed-lines` cannot be combined with `--changed-only`, `--stdin-filelist`, `--stdin` or `--baseline-write`
(exit code `2`). An unknown ref, or a project outside a git work tree, stops with exit code `4`: see
[Unknown git ref](../troubleshooting.md#unknown-git-ref).

## Combine both filters

The two filters apply together: the baseline hides the known findings, then `--changed-lines` leaves out the findings
off the changed lines. With `baseline` set in `.JCCS/jccs.ini`, `jccs check --changed-lines HEAD` gives:

```text
src/main.c:21:14: minor [C-L3:comma] no space before a comma and one space after it
src/main.c:23:13: minor [C-L3:binary_operator] operator '-' must have one space on both sides

Findings by rule:
  C-L3     2  Spaces

Files analysed: 1  |  Findings: 2 (0 fatal, 0 major, 2 minor, 0 info)  |  To review: 0  |  Hidden: 5 below minor
Baseline: 3 known finding(s) hidden, 1 fixed (run --baseline-write to prune them)
Changed lines: 1 file(s), 6 line(s) since HEAD  (5 finding(s) outside them)
Result: FAILED (2 finding(s) >= minor exceeded max_errors 0)
```

The JSON report gives the same counts in `summary.baseline` and `summary.changed_lines`, and SARIF marks each result
`new` or `unchanged`: see [Report formats](../reference/report-formats.md#baseline-and-changed-lines-in-reports).

## Gate the CI on new findings

Commit `.JCCS/baseline.json` and set `baseline` in `.JCCS/jccs.ini`: every `jccs check --ci` of the pipeline then
fails on new findings only. To also judge a pull request on its own lines, add `--changed-lines` with the base commit.

- **GitHub Actions:** the action has a `changed-lines` input since 3.8.0; `auto` uses the pull request base:

  ```yaml
        - uses: actions/checkout@v4
          with:
            fetch-depth: 0
        - uses: Jarjarbin06/Jarbin-C-Coding-Style@v3.10.0
          with:
            changed-lines: auto
  ```

  In a workflow of your own, see
  [Report only the changed lines](../integrations/ci-github.md#report-only-the-changed-lines).
- **GitLab CI:** use `--changed-lines "$CI_MERGE_REQUEST_DIFF_BASE_SHA"` in place of `--changed-only` in the job of
  [GitLab CI](../integrations/ci-gitlab.md#add-the-job), and keep `GIT_DEPTH: "0"`.
- **Pre-commit hook:** `--changed-lines :staged` blocks a commit only for the lines it changes: see
  [Check only the changed lines](../integrations/git-hooks.md#check-only-the-changed-lines).

> [!WARNING]
> A pull request can edit `.JCCS/baseline.json` and hide its own findings. Protect the file as the rest of the
> configuration: see [CI trust model](../integrations/ci-trust.md).

## Limits

- **Edited lines:** a finding whose line text changed is new for the baseline, even when only the words around it
  changed. A renamed file makes its findings new too.
- **Effects at a distance:** `--changed-lines` does not report a finding whose own lines did not change, even when the
  change caused it, such as a prototype edited in a header that makes a call wrong elsewhere.
- **Watch:** `jccs watch` applies no baseline. `jccs ui` has fields for the four flags since 3.9.0: see
  [Known findings of a baseline](ui.md#known-findings-of-a-baseline).

## See also

- [Suppress findings in the code](suppressing-findings.md): accept one finding for good, with a reason
- [Write reports](reports.md): the baseline and changed lines in every report format
- [Run JCCS in GitHub Actions](../integrations/ci-github.md): the workflow and the action inputs
- [Configuration file](../reference/configuration-file.md#jccs): the `baseline` key
- [Exit codes](../reference/exit-codes.md): what each exit code of `jccs check` means
