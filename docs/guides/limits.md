# Compare with grader limits

[Documentation](../README.md) › Guides › Grader limits

Tell, after each `jccs check`, whether a grader that tolerates a number of findings per severity, such as the
**Epitech** automated tests, would accept or reject the project (since 2.2.0). Use it locally before you push, and in
CI to flag a rejected project.

## Contents

- [Before you start](#before-you-start)
- [How limits work](#how-limits-work)
- [Use the Epitech TA limits](#use-the-epitech-ta-limits)
- [Set your own limits](#set-your-own-limits)
- [Read the verdict](#read-the-verdict)
- [Detect the verdict in CI](#detect-the-verdict-in-ci)
- [Run another ruleset](#run-another-ruleset)
- [Turn the limits off](#turn-the-limits-off)
- [See also](#see-also)

## Before you start

- The project has a `.JCCS/jccs.ini` with `version = 3` or later in `[jccs]`. `jccs init` and `jccs check` write
  the current version in every new file; a file of **JCCS** 2.x must be updated first (see
  [Migrate to JCCS 3](migrating-to-3.md)).
- You know the difference between a finding and a review item: see
  [Findings and review items](../concepts/findings-and-review-items.md).

## How limits work

The `[limits]` section of `.JCCS/jccs.ini` gives, for each severity, the number of findings the grader tolerates.
After the analysis, **JCCS** counts the findings of each limited severity and compares them with the limits:

- **Accepted:** every limited severity is within its limit.
- **Rejected:** at least one severity has more findings than its limit. The run then exits with exit code `84`,
  whatever `fail_on` and `max_errors` say.

The count follows the rules of [What counts toward failure](../concepts/findings-and-review-items.md#what-counts-toward-failure),
with every severity counted, whatever `fail_on`:

- manual review items never count;
- heuristic review items count only with `strict_heuristics = true` or `--strict`;
- `jccs/file-skipped`, `jccs/fix-rejected` and `jccs/timeout` never count.

`--min-severity` only hides results: hidden findings are still counted. `--exit-zero` still turns `84` into `0`, and a
crashed check still gives exit code `1`.

> [!WARNING]
> The limits are compared with the files the run reports on. `jccs check src/` or `--changed-only` counts the findings
> of those files only, so a partial run can be accepted while the whole project would be rejected.

## Use the Epitech TA limits

`jccs init` writes `.JCCS/jccs.ini` from the built-in `epitech` preset when you give no `--preset`:

```bash
jccs init
```

The preset fails the run on any `minor`, `major` or `fatal` finding, counts the heuristic checks, keeps every stable
rule, and adds these limits:

```ini
[limits]
name = Epitech TA
fatal = 0
major = 0
minor = 3
info =
```

The project is accepted with no `fatal` or `major` finding and up to 3 `minor` ones: it is rejected from the first
`fatal` or `major` finding, or from the fourth `minor` one. `info` findings are never limited and never fail the run.

> [!NOTE]
> The **Epitech C Coding Style** document only states that one `fatal` finding rejects a project. The `major` and
> `minor` limits are the thresholds applied by the **Epitech** automated tests, not a rule of the document.
> **JCCS** is unofficial: the verdict is advisory, and the official checker can count differently.

On a project created by `jccs check`, which uses the built-in defaults, run `jccs init`: a file nobody edited is
replaced by the preset. An edited file is kept; use `jccs init --preset epitech --force` to replace it after a backup,
or add the section by hand as below.

The other built-in presets, `linux` and `gnu`, set no limit: their guides publish no rejection threshold. The output
then has no `Limits` line.

## Set your own limits

1. Open `.JCCS/jccs.ini` and check that the `version` key of `[jccs]` says `3` or more (new files say `7`):

   ```ini
   [jccs]
   version = 7
   ```

2. Fill the `[limits]` section, or add it at the end of the file:

   ```ini
   [limits]
   name = Team gate
   major = 0
   minor = 10
   ```

3. Run `jccs check` and read the `Limits` line.

| Key     | Value                 | Empty value                          |
|---------|-----------------------|--------------------------------------|
| `name`  | Name of the grader    | `limits`                             |
| `fatal` | Integer, at least `0` | No limit for `fatal`                 |
| `major` | Integer, at least `0` | No limit for `major`                 |
| `minor` | Integer, at least `0` | No limit for `minor`                 |
| `info`  | Integer, at least `0` | No limit for `info`                  |

A limit is the number of findings tolerated: `minor = 3` accepts 3 `minor` findings and rejects 4. A file of **JCCS**
2.x (`version = 1` or `2`) stops the command with exit code `3`: see
[Troubleshooting](../troubleshooting.md#configuration-from-jccs-2x).

## Read the verdict

Run the check as usual:

```bash
jccs check
```

On a project with 1 `major` and 4 `minor` findings, the output ends like this:

```text
Files analysed: 2  |  Findings: 5 (0 fatal, 1 major, 4 minor, 0 info)  |  To review: 0  |  Hidden: 8 below minor
Result: FAILED (5 finding(s) >= minor exceeded max_errors 0; Epitech TA limits exceeded (fatal 0/0, major 1/0, minor 4/3))
Limits (Epitech TA): REJECTED - fatal 0/0, major 1/0, minor 4/3 (findings/tolerated). Epitech TA would reject this project: major 1/0, minor 4/3.
```

- **`Result:` line:** ends with `<name> limits exceeded (...)` or `<name> limits respected (...)`.
- **`Limits` line:** `ACCEPTED` or `REJECTED`, then each limited severity as `<findings>/<tolerated>`, most severe
  first, then the severities over their limit.

When the run is within the limits, the line reads:

```text
Limits (Epitech TA): ACCEPTED - fatal 0/0, major 0/0, minor 1/3 (findings/tolerated). Epitech TA would accept this project.
```

The verdict can fail a run that `fail_on` alone would pass. With `--fail-on fatal`, the same project gives:

```text
Result: FAILED (0 finding(s) >= fatal within max_errors 0; Epitech TA limits exceeded (fatal 0/0, major 1/0, minor 4/3))
```

Every report carries the verdict: `run.limits` in JSON, `runs[0].properties.limits` in SARIF, an annotation in the
`github` format and a paragraph in HTML. See [Report formats](../reference/report-formats.md).

## Detect the verdict in CI

Under `--ci`, `jccs check` prints one line on standard error, whatever the format:

```text
jccs: limits: status=rejected name="Epitech TA" fatal=0/0 major=1/0 minor=4/3
```

- **`status`:** `accepted` or `rejected`.
- **`name`:** the `name` key, in double quotes; `"` and `\` inside it are escaped with `\`.
- **`<severity>=<findings>/<tolerated>`:** one field per limited severity, most severe first.

The line is printed only when at least one severity has a limit. Keep standard error in a file and search it:

```bash
jccs check --ci --report json:jccs.json 2> jccs-stderr.txt
grep -q '^jccs: limits: status=rejected' jccs-stderr.txt && echo "The TA would reject this project."
```

Or read the JSON report, where `run.limits` is `null` without limits:

```bash
jq -r '.run.limits.status // "none"' jccs.json
```

The output is `accepted`, `rejected` or `none`. `run.limits.exceeded` lists the severities over their limit, and
`run.limits.severities` gives the counts. `jq -c '.run.limits' jccs.json` prints:

```json
{"name":"Epitech TA","status":"rejected","exceeded":["major","minor"],"severities":{"fatal":{"findings":0,"tolerated":0},"major":{"findings":1,"tolerated":0},"minor":{"findings":4,"tolerated":3}}}
```

In **GitHub Actions**, `jccs check --ci` also writes:

- an `::error` annotation titled `<name> limits` when the project is rejected, `::notice` when it is accepted;
- a `**<name> limits: rejected**` line in the job summary;
- the step output `limits`: `accepted`, `rejected` or `none`.

```yaml
      - id: jccs
        run: jccs check --ci --exit-zero
      - if: steps.jccs.outputs.limits == 'rejected'
        run: echo "::warning::The Epitech TA would reject this project."
```

See [Run JCCS in GitHub Actions](../integrations/ci-github.md#flag-a-rejected-project).

## Run another ruleset

The limits judge the rulesets of `.JCCS/jccs.ini` only: the **Epitech** TA limits mean nothing for the `gnu` ruleset.
Since 3.9.1, a run with another [`--ruleset`](../reference/cli/check.md#--ruleset) ignores them, with one warning
on standard error:

```bash
jccs check --ruleset c=gnu
```

```text
jccs: warning: [limits] (Epitech TA) ignored: they were written for c=epitech, make=make, this run uses c=gnu
```

The run then has no `Limits` line, no verdict in the reports and no `--ci` limits line, and only `fail_on` and
`max_errors` decide the exit code. To judge another ruleset with limits, set it in `[rulesets]` of `.JCCS/jccs.ini`.

## Turn the limits off

Leave every severity key of `[limits]` empty, or remove the section. The `Limits` line, the `--ci` line and the
report fields then disappear, and only `fail_on` and `max_errors` decide the exit code. The same project as above
then ends with:

```text
Result: FAILED (5 finding(s) >= minor exceeded max_errors 0)
```

## See also

- [Configuration file](../reference/configuration-file.md#limits): every key of `[limits]` and the schema versions
- [Set up a project](init.md#use-a-preset): the `epitech` preset and other presets
- [Findings and review items](../concepts/findings-and-review-items.md): what is counted
- [Exit codes](../reference/exit-codes.md#when-jccs-check-fails): when `jccs check` returns `84`
- [Report formats](../reference/report-formats.md): where each report puts the verdict
