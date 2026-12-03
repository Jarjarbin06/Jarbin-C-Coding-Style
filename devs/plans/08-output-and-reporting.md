# 08 — Output and Reporting

|                     |                                  |
|---------------------|----------------------------------|
| **Status**          | Draft v0.1 — proposal for review |
| **Date**            | 2026-11-30                       |
| **Depends on**      | 02 CLI, 06 Diagnostic system     |
| **Feeds**           | 09, 10, 11, 12                   |
| **Decision prefix** | `OUT-`                           |

## 1. Purpose and scope

Roadmap definition: *define terminal output, JSON, SARIF, summaries, statistics and machine-readable interfaces.*

Two audiences, one data model: **developers** want readable, colourful, fast feedback; **CI/CD** wants stable, parseable, reproducible artifacts. Both are produced from the same `RunResult` (plan 06) by interchangeable renderers.

**Three distinct channels — never mixed**

| Channel             | Purpose                                         | Where                              | Stability                      |
|---------------------|-------------------------------------------------|------------------------------------|--------------------------------|
| **Report**          | The findings and summary                        | stdout (or `--output`, `--report`) | Public contract, versioned     |
| **Console chatter** | Progress, warnings, verbose trace, errors       | stderr                             | Human-oriented, not parsed     |
| **Log file**        | Execution trace (JAR-LOG or JSON, `--json-log`) | `.jccs/logs/`                      | Diagnostic aid, not a contract |

## 2. Console verbosity (maps the legacy semantics)

| Flag               | Console level | What is printed                                     |
|--------------------|---------------|-----------------------------------------------------|
| (default)          | normal        | Per-file findings, per-rule summaries, final result |
| `-s`               | silent 1      | Rule summaries and final result                     |
| `--super-silent`   | silent 2      | Final result line only                              |
| `--extreme-silent` | silent 3      | Nothing (exit code only)                            |
| `-V`               | verbose 1     | Adds category/rule execution debug on stderr        |
| `--super-verbose`  | verbose 2     | Full trace including per-rule timings on stderr     |

- Silent levels govern the **console view only**; `--summary-only` governs **report content** (plan 02, CLI-14).
- Non-text formats written to stdout are **never** suppressed by silent levels 1-2 (they are the payload). Level 3 requires `--output` (plan 02, K3).

## 3. Terminal output (`--format text`)

**Line format (stable, regex-friendly for editors and problem matchers):**

```
<path>:<line>:<column>: <severity> [<rule-id>] <message>
```

- With a tty and no `--ci`: grouped by file with a header line, coloured severity, optional source excerpt with a caret under the span, and a summary footer.
- Without a tty, or with `--ci`/`--no-color`: **flat lines only**, no decoration, sorted deterministically.
- Footer: counts by severity, files scanned, suppressed/baselined counts, and the outcome reason (`3 findings >= minor exceeded max_errors 0`).
- **Progress** (spinner/counter) goes to stderr, only on a tty, never in `--ci`.

**Colour and glyphs (OUT-04)**

- Colour is on only when stdout/stderr is a tty and `NO_COLOR` is unset; `--no-color` / `--color never` force off; `FORCE_COLOR` or `--color always` force on (CI logs that render ANSI).
- Reuse the legacy palette (rgb accents for name/headers/flags) through a `outputs/terminal/theme.py` so it is configurable in one place.
- Legacy help uses box-drawing and bullet glyphs (`━ ─ ═ •`). Add an **ASCII fallback** (`- = *`) when the stream encoding is not UTF-8 or `TERM=dumb`, so CI logs and `LANG=C` terminals stay readable.
- Styling library (`jarbin_toolkit_console`) is used only behind the terminal adapter (plan 01).

## 4. JSON report (`--format json`) — contract v1

One document per run, UTF-8, keys in a fixed order, arrays sorted deterministically.

```json
{
  "schema_version": 1,
  "tool": { "name": "jccs", "version": "1.0.0" },
  "run": {
    "root": ".",
    "preset": "epitech",
    "config_hash": "ab12...",
    "ruleset_hash": "cd34...",
    "status": "findings",
    "exit_code": 84,
    "exit_reason": "3 findings >= minor exceeded max_errors 0",
    "timing": { "total_ms": 812, "phases_ms": { "discover": 12, "analyze": 701 } }
  },
  "summary": {
    "files": { "scanned": 41, "skipped": 2, "failed": 0, "cache_hits": 30 },
    "diagnostics": { "total": 7, "info": 1, "minor": 3, "major": 3, "fatal": 0 },
    "suppressed": { "inline": 2, "baseline": 5 },
    "fixed": 0,
    "truncated": false,
    "by_rule": { "functions/max-lines": 2 },
    "score": null
  },
  "diagnostics": [
    {
      "rule": "functions/max-lines",
      "severity": "major",
      "message": "function is 27 lines long (maximum 20)",
      "path": "src/main.c",
      "line": 42, "column": 1, "end_line": 70, "end_column": 2,
      "fingerprint": "9f2c...",
      "data": { "actual": 27, "limit": 20 },
      "suppressed": null,
      "fix": null
    }
  ],
  "errors": []
}
```

- **Flat `diagnostics` array** (no per-file nesting) to avoid duplicating data; per-file stats stay under `summary`.
- `run.status` ∈ `ok | findings | error | timeout | interrupted`.
- **Reproducibility (OUT-03):** everything non-deterministic (`timing`, timestamps) lives under `run.timing`; `--ci` **omits** that block so two runs on identical input are byte-identical (a tested property; plan 11).
- `info --schema` prints the JSON Schema; the schema file is shipped and used by tests.
- **Versioning (OUT-08):** additive changes keep `schema_version`; renames/removals/semantic changes bump it. Consumers should ignore unknown keys.

## 5. SARIF (`--format sarif`)

Target: SARIF **2.1.0** (the version GitHub code scanning accepts).

| SARIF element         | Source                                                                                                                                                                                                                              |
|-----------------------|-------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------|
| `runs[0].tool.driver` | name, version, `informationUri`, `rules[]` built from rule metadata (id, short/full description, help URI, default level, tags)                                                                                                     |
| `results[]`           | one per diagnostic: `ruleId`, `level` (plan 06 mapping), `message.text`, `locations[0].physicalLocation` with `artifactLocation.uri` (relative, `uriBaseId: "%SRCROOT%"`) and `region` (startLine, startColumn, endLine, endColumn) |
| `partialFingerprints` | `{"jccs/v1": "<fingerprint>"}` so GitHub tracks results across commits                                                                                                                                                              |
| `suppressions[]`      | `kind: inSource` (inline) or `external` (baseline) when suppressed items are requested                                                                                                                                              |
| `invocations[0]`      | `executionSuccessful`, `exitCode`, tool notifications for `jccs/*` runtime issues                                                                                                                                                   |
| `originalUriBaseIds`  | `%SRCROOT%`                                                                                                                                                                                                                         |

Notes: GitHub imposes limits on results per upload and on annotations per step/job — **verify current limits** before fixing defaults, and truncate deterministically with a visible notice (candidate `--max-annotations`, plan 02). `fixes[]` (SARIF) is a later extension once plan 07 stabilises.

## 6. Other formats

| Format                                                                                                                             | v1?              | Design                                                                                                                                                                                                                                                                |
|------------------------------------------------------------------------------------------------------------------------------------|------------------|-----------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------|
| `junit` (OUT-07)                                                                                                                   | yes              | `<testsuites>`; one `<testsuite>` per **file**; one `<testcase>` per diagnostic with `<failure type="<rule-id>" message="...">` and location in the body; clean files get one passing `<testcase name="clean">` so counts reflect files; severity mapping per plan 06 |
| `github`                                                                                                                           | yes              | Workflow commands `::error                                                                                                                                                                                                                                            |warning|notice file=...,line=...,col=...,endLine=...,endColumn=...,title=<rule-id>::<message>` with proper escaping (`%`, CR, LF in data; additionally `:` and `,` in properties); respects annotation caps; the **step summary** (markdown table) is written by `integrations/ci` when `GITHUB_STEP_SUMMARY` exists |
| `html` (via `--report x.html`)                                                                                                     | yes, minimal     | Single self-contained file (inline CSS/JS, no network): summary, filters by severity/rule/file, source excerpts, embedded JSON data; accessible and printable                                                                                                         |
| `gitlab` (Code Quality JSON), `checkstyle`, `jsonl` (streaming), `markdown` (PR comment body), an Epitech-compatible log (plan 10) | backlog (OUT-06) | Not in the `--format` enum today; add when a concrete CI need appears. A renderer registry makes each one a small addition                                                                                                                                            |

## 7. Summaries and statistics

Always available in JSON (and a subset in text): totals by severity/rule/category, top files by findings, files scanned/skipped/failed, suppressed and baselined counts, fixed count, outcome reason. With `--super-verbose` (or JSON `timing`): per-phase and per-rule time, files per second, cache hit rate. `--summary-only` reduces any report to this block (no per-finding entries).

## 8. Machine-readable interfaces for CI

| Interface                                | Output                                                               | Notes                                                        |
|------------------------------------------|----------------------------------------------------------------------|--------------------------------------------------------------|
| `check --format json/sarif/junit/github` | report                                                               | Plus `--report` for several artifacts at once                |
| `check` exit code                        | 0 / 84 / 1-5                                                         | Table in plan 02                                             |
| `info --json`                            | version, build, rule counts, `schema_version`s supported             | Preflight and diagnostics                                    |
| `info --schema`                          | JSON Schema of the report                                            | Validate/parse reports                                       |
| `rule --list --json`                     | full rule catalog                                                    | Introspect available rules/arguments                         |
| `info --check-env`                       | exit 0/4 + per-check lines                                           | Pipeline preflight                                           |
| CI environment extras                    | `$GITHUB_OUTPUT` (`findings`, `exit_reason`), `$GITHUB_STEP_SUMMARY` | Written by `integrations/ci` only when those variables exist |

## 9. Output writing rules

- `--output <path>` and each `--report` target are written **atomically** (temp + replace); parent directories are created.
- `-` means stdout. Two writers must not target the same path (plan 02, K9).
- A failed report write exits **4**, after still printing the findings summary to stderr, so work is never silently lost.
- Partial runs (timeout, interrupt) write a valid report with `run.status` set accordingly.

## 10. Renderer architecture

```python
class Renderer(Protocol):
    format: str                      # "text", "json", ...
    binary: bool                     # default False
    def render(self, result: RunResult, opts: RenderOptions) -> Iterator[str | bytes]: ...
```

- Registry in `outputs/__init__.py`; each format in `outputs/<format>/`.
- Renderers are **pure** (no I/O, no clock); the writer in `outputs/` handles sinks.
- Streaming is optional: the text renderer may stream when ordering allows (single worker), others buffer because sorted output needs the full set.

## 11. Testing

- Golden files per format for fixed fixtures; JSON validated against the shipped schema; SARIF validated against the official schema (copy kept for tests only); JUnit validated against an XSD; GitHub command escaping unit-tested with hostile messages.
- Determinism test: `--ci` run twice, and with different `--parallel`, must be byte-identical.
- Contract test: `info --schema` output equals the shipped schema file.

## 12. Decisions register

| ID     | Decision            | Options                                                 | Recommendation                                                                 | Status   |
|--------|---------------------|---------------------------------------------------------|--------------------------------------------------------------------------------|----------|
| OUT-01 | v1 formats          | text only / full set                                    | `text`, `json`, `junit`, `sarif`, `github`, plus minimal `html` via `--report` | Proposed |
| OUT-02 | JSON structure      | Nested by file / flat diagnostics                       | Flat diagnostics + summary, `schema_version`                                   | Proposed |
| OUT-03 | CI reproducibility  | Timestamps included / isolated and omitted under `--ci` | Isolated in `run.timing`, omitted under `--ci`                                 | Proposed |
| OUT-04 | Colour and glyphs   | Always rich / adaptive                                  | Adaptive (tty, `NO_COLOR`, `FORCE_COLOR`) with ASCII fallback                  | Proposed |
| OUT-05 | SARIF version       | 2.1.0 / other                                           | 2.1.0                                                                          | Proposed |
| OUT-06 | Extra formats       | Now / backlog                                           | Backlog behind the renderer registry                                           | Proposed |
| OUT-07 | JUnit mapping       | Per rule / per file                                     | Suite per file, case per diagnostic                                            | Proposed |
| OUT-08 | Contract versioning | Implicit / explicit `schema_version`                    | Explicit, additive-compatible                                                  | Proposed |

## 13. Risks

| Risk                                           | Mitigation                                                                              |
|------------------------------------------------|-----------------------------------------------------------------------------------------|
| Report schema churn breaks CI consumers        | Versioned schema, additive rule, contract tests                                         |
| Huge reports (SARIF size, annotation caps)     | Deterministic truncation with notice; `--summary-only`; compressed artifacts in CI docs |
| Colour/Unicode garbage in logs                 | Adaptive colour, ASCII fallback                                                         |
| Non-determinism creeping in (timing, ordering) | Determinism test in CI                                                                  |
| Renderer duplication                           | Shared `RunResult`, golden tests, small interface                                       |

## 14. Planning tasks and exit criteria

- [x] Freeze JSON schema v1 and publish it in `configs/schema/` (or `outputs/json/`). Done: `sources/outputs/json/report.schema.json` (draft 2020-12), printed by `info --schema`, real reports validated against it by a contract test.
- [ ] Define the exact text layouts (tty vs flat) with examples.
- [ ] Define the SARIF mapping table including rule metadata fields.
- [ ] Verify GitHub annotation/SARIF limits and decide the cap defaults.
- [ ] Specify the minimal HTML report content.
- [ ] Decide which backlog formats (OUT-06) earn a v1 slot.

**Exit criteria:** schemas and layouts approved; golden fixtures defined; `--ci` determinism property agreed.

## 15. Open questions

1. Should the text format offer an official-checker-compatible line format for students (plan 10)?
2. Should `--format` accept multiple values (`--format text,sarif`) in addition to repeatable `--report`?
3. Do we need an NDJSON streaming format for very large projects?
