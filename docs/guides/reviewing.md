# Handle review items

[Documentation](../README.md) › Guides › Reviewing

Find the review items of a run, check them by hand, and decide whether some of them may fail the run. For anyone who
reads `(to review)` lines in a report.

## Contents

- [Know the two kinds](#know-the-two-kinds)
- [Find review items in a report](#find-review-items-in-a-report)
- [Review an item by hand](#review-an-item-by-hand)
- [Make heuristic items fail the run](#make-heuristic-items-fail-the-run)
- [Stop a check you have reviewed](#stop-a-check-you-have-reviewed)
- [See also](#see-also)

## Know the two kinds

Some rules of the **Epitech C Coding Style** need a human judgement. **JCCS** reports them as review items, not as
findings:

| Detection   | What it is                                                | Example                                     |
|-------------|-----------------------------------------------------------|---------------------------------------------|
| `manual`    | A question **JCCS** cannot answer, per file or function   | `C-F2:meaning`: is the function name clear? |
| `heuristic` | A likely finding that can be wrong                        | `C-A4`: function could be `static`          |

By default, review items never change the exit code. Manual items never do, whatever the flags.

## Find review items in a report

Most review items have the severity `info`. Since 2.1.0, `jccs check` hides diagnostics below `minor` by default,
so a plain `jccs check` only counts them as hidden:

```text
Files analysed: 2  |  Findings: 0 (0 fatal, 0 major, 0 minor, 0 info)  |  To review: 0  |  Hidden: 10 below minor
Result: PASSED (0 finding(s) >= minor within max_errors 0)
```

Show them with `--min-severity info`:

```bash
jccs check --min-severity info
```

Review items come after the findings and end with `(to review)`. The totals line counts them separately:

```text
...
src/main.c:10:1: info [C-F2:meaning] Does the name 'add' define the task the function executes, in English? (to review)
src/main.c:10:5: info [C-A4] 'add' is not used outside src/main.c; mark it static (to review)
src/main.c:15:1: info [C-F1] Does 'main' do only one thing, at one level of abstraction, with a single reason to change? (to review)
src/main.c:15:1: info [C-F2:meaning] Does the name 'main' define the task the function executes, in English? (to review)

Files analysed: 2  |  Findings: 0 (0 fatal, 0 major, 0 minor, 0 info)  |  To review: 10
Result: PASSED (0 finding(s) >= minor within max_errors 0)
```

Since 3.3.0, `--fail-on info` and `--strict` do not show them: `--min-severity` hides what counts toward failure
too, and the totals line names it (`Hidden: 10 below minor (1 counted)`). `--silent` hides the list and keeps the
count; `jccs check --min-severity info --silent` gives:

```text
Files analysed: 2  |  Findings: 0 (0 fatal, 0 major, 0 minor, 0 info)  |  To review: 10
Result: PASSED (0 finding(s) >= minor within max_errors 0)
```

`--min-severity` applies to every report as well; in the other formats:

| Format   | A review item is                                                                    |
|----------|-------------------------------------------------------------------------------------|
| `json`   | A diagnostic with `"review": true` and its `detection`, counted in `summary.review` |
| `junit`  | A passing test case, with the line in `system-out`                                  |
| `sarif`  | A result with `"kind": "review"` and `"level": "none"`                              |
| `github` | A `::notice` annotation whose title ends with `(to review)`                         |
| `html`   | A row of the findings table, marked `(to review)`                                   |

To get a review list from a JSON report, filter it with **jq**:

```bash
jccs check --min-severity info --report json:jccs.json
jq -r '.diagnostics[] | select(.review) | "\(.path):\(.line): \(.code) (\(.detection)) \(.message)"' jccs.json
```

The output looks like this:

```text
include/demo.h:1: C-O3:logical_entity (manual) Does include/demo.h match a single logical entity, grouping only related functions?
include/demo.h:1: C-O4:meaning (manual) Is the name of include/demo.h (and of its folders) English, clear, precise, explicit and unambiguous?
...
```

## Review an item by hand

1. Read the rule behind the code: `jccs rule --show <code>`, or its section in the
   [rules reference](../reference/rules/epitech/README.md#all-rules).

   ```bash
   jccs rule --show C-A4
   ```

   The output starts like this:

   ```text
   C-A4 - static
   id: jccs:epitech/advanced/static
   ...
   severity: info   detection: heuristic   status: stable   active: yes
   ...
   ```

2. Open the file at the line given and answer the question of the item (`manual`), or confirm the guess (`heuristic`).
3. If the code breaks the rule, change it and run `jccs check --min-severity info` again. A fixed heuristic item
   disappears; a manual item stays, because the question is asked every run.
4. If the code follows the rule, leave it as it is. Nothing records the answer: the item shows up again next run.

> [!NOTE]
> To mark a review item as reviewed and accepted next to the code, suppress it with a `jccs:` directive and a reason:
> see [Suppress findings in the code](suppressing-findings.md). A [baseline](adopting.md) lists findings only, never
> review items.

## Make heuristic items fail the run

For one run, add `--strict`. Heuristic items then count like findings, and the threshold drops to `info`, the
severity of most of them. The items stay hidden below `--min-severity`; the totals line counts the hidden ones that
count:

```bash
jccs check --strict
```

The output ends like this:

```text
Files analysed: 2  |  Findings: 0 (0 fatal, 0 major, 0 minor, 0 info)  |  To review: 0  |  Hidden: 10 below minor (1 counted)
Result: FAILED (1 finding(s) >= info (including 1 heuristic review item(s)) exceeded max_errors 0)
```

Add `--min-severity info` to list the items, the `C-A4` item that fails the run among them.

To make it the project default, set `strict_heuristics` in `.JCCS/jccs.ini`, with a threshold low enough for the
items you want to count:

```ini
[jccs]
strict_heuristics = true
fail_on = info
```

`--fail-on info` alone counts `info` findings, but no review item. `--strict` cannot be combined with another
`--fail-on`.

## Stop a check you have reviewed

When a question no longer helps (a reviewed project, a check that does not apply), disable the check or the rule in
`.JCCS/jccs.ini`. A selector names a rule (`C-F1`) or one of its checks (`C-O4:meaning`):

```ini
[rules]
disable = C-F1, C-O4:meaning
```

In the project above, `jccs check --min-severity info` then ends with:

```text
Files analysed: 2  |  Findings: 0 (0 fatal, 0 major, 0 minor, 0 info)  |  To review: 6
Result: PASSED (0 finding(s) >= minor within max_errors 0)
```

To narrow one run instead, see [Select rules](selecting-rules.md).

## See also

- [Findings and review items](../concepts/findings-and-review-items.md): why some rules give questions, not findings
- [Select rules](selecting-rules.md): enable, disable and restrict rules and checks
- [Configuration guide](configuration.md): `fail_on`, `max_errors`, `strict_heuristics` and the other project keys
- [Choose a report](reports.md): formats where review items show up
