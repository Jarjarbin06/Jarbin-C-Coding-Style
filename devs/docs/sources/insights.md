# insights

Code:    sources/insights/
Plans:   devs/plans/13-insights.md, devs/plans/14-watch-and-shell.md
Checked: 2026-12-04

Measures of a finished run: the coding-style score and the status file read by the shell prompt.

## 1. Responsibility

`sources/insights/` turns the result of a check run into small, stable values: a score from 0 to 100 with a letter
grade, and the one-line status file `.JCCS/status`.

- It imports `sources/diagnostics/model.py:Diagnostic`, `sources/engine/outcome.py:counts_toward_failure` and
  `sources/enums.py`; nothing else of `sources/`.
- It MUST NOT change a run: the score and the status are computed after the outcome and never feed the exit code.
- It MUST NOT create the JCCS directory; `write_status` writes into an existing `.JCCS/` only.
- Only `sources/subcommands/check/handler.py` calls it today.

## 2. Files

| File          | Holds                                                                                                        |
|---------------|--------------------------------------------------------------------------------------------------------------|
| `__init__.py` | Empty                                                                                                        |
| `score.py`    | `SEVERITY_WEIGHTS`, `REVIEW_WEIGHT`, `GRADE_THRESHOLDS`, `ScoreCounts`, `Score`, `grade_of`, `compute_score` |
| `score.py`    | `count_diagnostics`, `count_code_lines`, `score_files`                                                       |
| `recorder.py` | `STATUS_FILE_NAME`, `RunStatus`, `state_of`, `format_status`, `write_status`                                 |

## 3. Score

### 3.1 Formula

`score.py:compute_score(counts, lines)` implements plan 13 §7.1 with `fractions.Fraction`, so every platform gives
the same value:

```text
weighted = 10 * fatal + 3 * major + 1 * minor + 0 * info + 1/2 * review
units    = max(1, lines / 1000)
density  = weighted / units
score    = floor(100 / (1 + density / 10) + 1/2)        rounded half up, 0 to 100
```

| Constant           | Value                                     | Meaning                                         |
|--------------------|-------------------------------------------|-------------------------------------------------|
| `SEVERITY_WEIGHTS` | fatal 10, major 3, minor 1, info 0        | Weight of one counted finding                   |
| `REVIEW_WEIGHT`    | `1/2`                                     | Weight of one counted review item               |
| `LINES_PER_UNIT`   | `1000`                                    | Density is per thousand lines of code           |
| `DENSITY_SCALE`    | `10`                                      | Density that halves the score                   |
| `GRADE_THRESHOLDS` | A 90, B 80, C 70, D 60, E 50, else F      | Lowest score of each grade (`grade_of`)         |

The weights are fixed (not configurable) so that scores compare across projects (plan 13, `INS-11`).

### 3.2 Inputs

- `count_diagnostics(diagnostics, fail_on, strict_heuristics)` keeps the diagnostics for which
  `counts_toward_failure` is true, and counts review items apart from findings. Review items are counted only with
  strict heuristics, so `REVIEW_WEIGHT` applies only then.
- `count_code_lines(text)` counts lines with a character other than space, tab, form feed, vertical tab or carriage
  return; comment and preprocessor lines count (plan 13 §6.2).
- `score_files(diagnostics, texts, fail_on, strict_heuristics)` sums the lines of the given texts and calls
  `compute_score`. `sources/subcommands/check/handler.py:report_score` passes the text of every analysed file of the
  report.

## 4. Status file

### 4.1 Format

One ASCII line in `<root>/.JCCS/status` (`STATUS_FILE_NAME`), fields separated by one space, ended by a line feed:

```text
<state> <counted> <review> <score> <epoch> <scope>
pass 0 2 100 1796371200 full
fail 7 0 83 1796371200 partial
error - - - 1796371200 full
```

| Field     | Source                                                                             |
|-----------|------------------------------------------------------------------------------------|
| `state`   | `state_of(exit_code)`: `OK` is `pass`, `FINDINGS` is `fail`, any other is `error`  |
| `counted` | `Outcome.counted` of the report                                                    |
| `review`  | Review items among all diagnostics of the run                                      |
| `score`   | `report_score(report).value`                                                       |
| `epoch`   | End of the run, Unix seconds                                                       |
| `scope`   | `sources/enums.py:RunScope`, from `sources/subcommands/check/handler.py:run_scope` |

An error writes `-` (`MISSING_FIELD`) for `counted`, `review` and `score` (`format_status`). Readers ignore fields
after the sixth, so later versions MAY append fields (`sources/integrations/shell/status.py:parse_status`).

`run_scope` is `partial` when the run has path operands, `--changed-only` or `--stdin-filelist` files
(`CheckOptions.restrict_to`), `--only` or `--include`; `full` otherwise.

### 4.2 Writers

`recorder.py:write_status(directory, status)`:

1. Returns `False` when `directory` (`<root>/.JCCS`) does not exist.
2. Writes the line to a temporary file `.status.*.tmp` in the same directory (`tempfile.mkstemp`).
3. Replaces `status` with `os.replace`, so a reader sees the old or the new line, never a partial one.
4. On `OSError`, removes the temporary file and returns `False`; the caller ignores the result.

The only caller is `sources/subcommands/check/handler.py:_write_run_status`, described in
`devs/docs/sources/subcommands.md` §4.1. The status file is listed in `.JCCS/.gitignore`
(`sources/configs/project.py:PROJECT_GITIGNORE`).

## 5. Data flow

```text
subcommands.check.handler.run_check
  -> engine.api.check_project                                CheckReport
  -> (subcommands.check.fixing.run_fixes)                    post-fix CheckReport
  -> subcommands.check.handler._write_run_status             skipped with --ci, --diff, --stdin
       -> subcommands.check.handler.run_scope                RunScope
       -> subcommands.check.handler.report_score
            -> insights.score.score_files
                 -> insights.score.count_diagnostics         ScoreCounts
                 -> insights.score.count_code_lines
                 -> insights.score.compute_score             Score
       -> insights.recorder.state_of                         RunState
       -> insights.recorder.write_status                     <root>/.JCCS/status
  -> engine.api.hide_below                                   --min-severity (after the status)

integrations.shell.status.read_segment  <- .JCCS/status  (jccs prompt --status, shell snippets)
```

## 6. Extension points

| Change                   | Where                                                                                 |
|--------------------------|---------------------------------------------------------------------------------------|
| Another status field     | Append it in `RunStatus` and `format_status`, after the six fields; readers ignore it |
| Another writer of status | Build a `RunStatus` and call `write_status`, as `_write_run_status` does              |
| Score weights or grades  | `SEVERITY_WEIGHTS`, `REVIEW_WEIGHT`, `GRADE_THRESHOLDS`; a change of plan 13 §7.1     |

## 7. Invariants and limits

INVARIANT: the status line holds only a state, numbers, an epoch and a scope, never a path or source text
(`recorder.py:format_status`; tested by `JT_ENGINE_JCCS_Insights:JT_status_line`).
INVARIANT: `write_status` never creates `.JCCS/` and replaces the file atomically
(`JT_ENGINE_JCCS_Insights:JT_status_write`).
INVARIANT: the exit code of `check` never depends on the score or the status: both are computed from a finished
report (`sources/subcommands/check/handler.py:_write_run_status`).
INVARIANT: the score is exact and platform-independent: fractions, rounding half up
(`JT_ENGINE_JCCS_Insights:JT_score_formula_vectors`).
LIMIT:     a `partial` run scores only the analysed files; its score is not the score of the project.
LIMIT:     `--min-severity` does not change the status: it is written before `hide_below`.
LIMIT:     no status is written for a usage error (exit `2`), an error raised before `check_project` or by `--fix`,
or `--rollback` (`sources/subcommands/check/handler.py:run_check`).
TODO:      `jccs watch` and the terminal UI also write the status file (plan 14 §5.1, plan 17 `UI-06`).
TODO:      run history, `--since-last`, `jccs score`, `stats` and `history` (plan 13).
