# Schema registry

Code:    sources/constants.py, sources/outputs/json/renderer.py, sources/outputs/json/report.schema.json,
         sources/rules/payload.py, sources/rules/validation.py, sources/subcommands/rule/handler.py,
         sources/insights/history_view.py, sources/setup/info.py, sources/engine/incremental.py,
         sources/subcommands/test/render.py, sources/subcommands/update/handler.py, sources/fixers/journal.py,
         sources/integrations/update/state.py, sources/analysis/project.py, sources/setup/hooks.py, sources/ui/state.py,
         sources/insights/baseline.py, sources/outputs/jsonl/renderer.py, sources/outputs/json/doctor.schema.json,
         sources/outputs/json/explain.schema.json, jccs_api/__init__.py
Plans:   devs/plans/08-output-and-reporting.md, devs/plans/12-distribution-and-maintenance.md,
         devs/plans/13-insights.md, devs/plans/22-rulesets.md, devs/plans/32-team-adoption.md,
         devs/plans/35-update-notice.md, devs/plans/36-speed-and-review.md, devs/plans/37-hardening.md,
         devs/plans/38-memory.md
Checked: 2026-12-24

Every versioned format of JCCS (JSON outputs, files it reads and writes, cache keys, the addon API), its constant, and
its version in each published release.

## 1. Rule

A schema whose format changes is bumped once per release, compared with the last published release; record it here
in the same change.

- The comparison is with the last published tag (`git show v<x.y.z>:<file>`), not with the previous commit: several
  changes made during one release cycle share one bump.
- Every change of the format bumps it, additive ones included (a new key, a new value of an enumeration): a reader
  can always tell from `schema_version` which keys to expect.
- A bump updates, in the same change: the constant, the table of the schema below, the `schema_version` shown in
  `docs/` (`grep -rn 'schema_version' docs devs/docs README.md`) and the `CHANGELOG.md` entry, marked breaking when
  older readers fail.

`-` in a table means that the release does not have the format.

## 2. Overview

| Schema                        | Constant                                         | 2.0.0 | 2.1.0 | 2.2.0 | 3.0.0 | 3.1.0 | 3.2.0 | 3.3.0 | 3.4.0 | 3.5.0 | 3.6.0 | 3.7.0 | 3.8.0 | 3.9.0 | 3.9.1 | 3.9.2 | 3.10.0 |
|-------------------------------|--------------------------------------------------|-------|-------|-------|-------|-------|-------|-------|-------|-------|-------|-------|-------|-------|-------|-------|--------|
| JSON report                   | `JSON_SCHEMA_VERSION`                            | `1`   | `1`   | `1`   | `2`   | `2`   | `2`   | `2`   | `2`   | `3`   | `3`   | `3`   | `4`   | `4`   | `4`   | `4`   | `4`    |
| `rule --list/--show --json`   | `RULE_JSON_SCHEMA_VERSION`                       | `1`   | `1`   | `1`   | `2`   | `2`   | `2`   | `2`   | `2`   | `3`   | `3`   | `3`   | `3`   | `3`   | `3`   | `3`   | `3`    |
| `rule --validate --json`      | `RULE_VALIDATE_SCHEMA_VERSION`                   | `1`   | `1`   | `1`   | `2`   | `2`   | `2`   | `2`   | `2`   | `2`   | `2`   | `2`   | `2`   | `2`   | `2`   | `2`   | `2`    |
| `rule --list-rulesets --json` | `RULESETS_JSON_SCHEMA_VERSION`                   | -     | -     | -     | `1`   | `1`   | `1`   | `1`   | `1`   | `1`   | `1`   | `1`   | `1`   | `1`   | `1`   | `1`   | `1`    |
| `info --json` / `--plain`     | `INFO_SCHEMA_VERSION`                            | `1`   | `1`   | `1`   | `2`   | `2`   | `2`   | `2`   | `2`   | `2`   | `2`   | `2`   | `3`   | `3`   | `3`   | `3`   | `3`    |
| `explain --json`              | `EXPLAIN_SCHEMA_VERSION`                         | -     | -     | `1`   | `2`   | `2`   | `2`   | `2`   | `2`   | `3`   | `3`   | `3`   | `3`   | `3`   | `3`   | `3`   | `3`    |
| `doctor --json`               | `DOCTOR_SCHEMA_VERSION`                          | -     | -     | `1`   | `2`   | `2`   | `2`   | `2`   | `2`   | `2`   | `3`   | `3`   | `3`   | `3`   | `3`   | `3`   | `3`    |
| `score --json`                | `SCORE_SCHEMA_VERSION`                           | -     | -     | `1`   | `2`   | `2`   | `2`   | `2`   | `2`   | `2`   | `2`   | `2`   | `2`   | `2`   | `2`   | `2`   | `2`    |
| `stats --json`                | `STATS_SCHEMA_VERSION`                           | -     | -     | `1`   | `2`   | `2`   | `2`   | `2`   | `2`   | `3`   | `3`   | `3`   | `3`   | `3`   | `3`   | `3`   | `3`    |
| `history --json`              | `HISTORY_SCHEMA_VERSION`                         | -     | -     | `1`   | `2`   | `2`   | `2`   | `2`   | `2`   | `3`   | `3`   | `3`   | `3`   | `4`   | `4`   | `4`   | `4`    |
| `watch -f json`               | `WATCH_JSON_SCHEMA_VERSION`                      | -     | -     | `1`   | `2`   | `2`   | `2`   | `2`   | `2`   | `3`   | `3`   | `3`   | `4`   | `4`   | `4`   | `4`   | `4`    |
| `addons --json`               | `ADDONS_SCHEMA_VERSION`                          | -     | -     | -     | `1`   | `1`   | `1`   | `1`   | `1`   | `1`   | `1`   | `1`   | `1`   | `1`   | `1`   | `1`   | `1`    |
| `test --format json`          | `TEST_REPORT_VERSION`                            | `1`   | `1`   | `1`   | `1`   | `2`   | `2`   | `2`   | `2`   | `2`   | `2`   | `2`   | `2`   | `2`   | `2`   | `2`   | `2`    |
| `update --json`               | `UPDATE_REPORT_VERSION`                          | `1`   | `1`   | `1`   | `1`   | `1`   | `1`   | `1`   | `1`   | `1`   | `1`   | `1`   | `1`   | `1`   | `1`   | `1`   | `1`    |
| `jccs.ini`                    | `PROJECT_CONFIG_VERSION`                         | `1`   | `1`   | `2`   | `3`   | `3`   | `3`   | `3`   | `3`   | `4`   | `4`   | `4`   | `5`   | `6`   | `7`   | `8`   | `8`    |
| Rule files                    | `RULE_SCHEMA_VERSION`                            | `2`   | `2`   | `3`   | `4`   | `4`   | `4`   | `4`   | `5`   | `5`   | `5`   | `5`   | `5`   | `6`   | `6`   | `6`   | `6`    |
| Presets                       | `PRESET_SCHEMA_VERSION`                          | -     | -     | `1`   | `2`   | `2`   | `2`   | `2`   | `2`   | `3`   | `3`   | `3`   | `3`   | `3`   | `3`   | `3`   | `3`    |
| Result cache                  | `CACHE_SCHEMA_VERSION`                           | -     | `1`   | `1`   | `2`   | `2`   | `2`   | `2`   | `2`   | `2`   | `2`   | `2`   | `2`   | `2`   | `2`   | `2`   | `2`    |
| Cache file keys               | `FILE_KEY_VERSION`                               | -     | `1`   | `1`   | `2`   | `2`   | `2`   | `2`   | `2`   | `2`   | `2`   | `2`   | `2`   | `2`   | `2`   | `2`   | `2`    |
| Dependency digest             | `DIGEST_VERSION`                                 | -     | `1`   | `1`   | `1`   | `1`   | `1`   | `1`   | `1`   | `1`   | `1`   | `1`   | `1`   | `1`   | `1`   | `1`   | `1`    |
| History store                 | `SCHEMA_VERSION`                                 | -     | -     | `1`   | `3`   | `3`   | `3`   | `3`   | `3`   | `4`   | `4`   | `4`   | `4`   | `5`   | `5`   | `5`   | `5`    |
| History snapshots             | `SNAPSHOT_SCHEMA_VERSION`                        | -     | -     | `1`   | `2`   | `2`   | `2`   | `2`   | `2`   | `3`   | `3`   | `3`   | `3`   | `3`   | `3`   | `3`   | `3`    |
| Baseline file                 | `BASELINE_SCHEMA_VERSION`                        | -     | -     | -     | -     | -     | -     | -     | -     | -     | -     | -     | `1`   | `1`   | `1`   | `1`   | `1`    |
| Fix journal manifest          | `MANIFEST_VERSION`                               | `1`   | `1`   | `1`   | `1`   | `1`   | `1`   | `1`   | `2`   | `2`   | `2`   | `2`   | `2`   | `2`   | `2`   | `2`   | `2`    |
| Update state file             | `STATE_VERSION`                                  | `1`   | `1`   | `1`   | `1`   | `1`   | `1`   | `1`   | `1`   | `1`   | `1`   | `1`   | `2`   | `2`   | `2`   | `2`   | `2`    |
| Update notice block           | `BLOCK_VERSION`                                  | -     | -     | -     | -     | -     | -     | -     | -     | -     | -     | -     | `1`   | `1`   | `1`   | `1`   | `1`    |
| Git hook script               | `HOOK_VERSION`                                   | -     | -     | `1`   | `1`   | `1`   | `1`   | `1`   | `1`   | `1`   | `1`   | `1`   | `1`   | `1`   | `1`   | `1`   | `1`    |
| `jccs ui` state file          | `STATE_SCHEMA`                                   | -     | -     | `1`   | `1`   | `1`   | `1`   | `1`   | `1`   | `1`   | `1`   | `1`   | `1`   | `1`   | `1`   | `1`   | `1`    |
| Review report                 | `REVIEW_SCHEMA_VERSION`                          | -     | -     | -     | -     | -     | -     | -     | -     | -     | -     | -     | -     | `1`   | `1`   | `1`   | `1`    |
| `jsonl` report                | `JSONL_SCHEMA_VERSION`                           | -     | -     | -     | -     | -     | -     | -     | -     | -     | -     | -     | -     | `1`   | `1`   | `1`   | `1`    |
| Addon API                     | `API_VERSION`                                    | -     | -     | -     | `1`   | `1`   | `1`   | `1`   | `1`   | `1`   | `1`   | `1`   | `1`   | `1`   | `1`   | `1`   | `1`    |

## 3. Command outputs

### 3.1 JSON report

Constant: `sources/outputs/json/renderer.py:JSON_SCHEMA_VERSION`, with the `const` of `schema_version` in
`sources/outputs/json/report.schema.json`. Versions: the object of `check -f json` and `--report json:<path>`. The
versions written are listed by `jccs info` as `report_schema_versions` (`sources/setup/info.py:REPORT_SCHEMA_VERSIONS`).

| Release | Version | Change                                                                                        |
|---------|---------|-----------------------------------------------------------------------------------------------|
| 2.0.0   | `1`     | First version                                                                                 |
| 2.1.0   | `1`     | Added `run.cache` and `summary.files.cache_hits`                                              |
| 2.2.0   | `1`     | Added `run.limits`, `summary.since_last` and `diagnostics[].explanation`                      |
| 3.0.0   | `2`     | Qualified rule IDs in `diagnostics[].rule`, `summary.by_rule`, `fixes[].rule`; `run.rulesets` |
| 3.5.0   | `3`     | `run.suppressions`, `summary.suppressed`, `diagnostics[].suppressed`                          |
| 3.8.0   | `4`     | Optional `summary.baseline` and `summary.changed_lines` (plan 32)                             |

### 3.2 Rule JSON

Constant: `sources/constants.py:RULE_JSON_SCHEMA_VERSION` (`sources/rules/payload.py` up to 3.0.0,
`sources/subcommands/rule/render.py` before 2.2.0). Versions: `rule --list --json` and `rule --show --json`, and the
rule export of `jccs ui`.

| Release | Version | Change                                                                   |
|---------|---------|--------------------------------------------------------------------------|
| 2.0.0   | `1`     | First version                                                            |
| 3.0.0   | `2`     | Qualified IDs; `package`, `ruleset`, `language`, `selected` and `origin` |
| 3.5.0   | `3`     | `suppressible`: `{suppressible, source, directive}` on every rule        |

### 3.3 Rule validation and rulesets JSON

Constants: `sources/constants.py:RULE_VALIDATE_SCHEMA_VERSION` for `rule --validate --json` (a literal `1` in
`sources/rules/validation.py` until 2.2.0, in `sources/subcommands/rule/handler.py` before), and
`sources/constants.py:RULESETS_JSON_SCHEMA_VERSION` for `rule --list-rulesets --json`.

| Release | Output                        | Version | Change        |
|---------|-------------------------------|---------|---------------|
| 2.0.0   | `rule --validate --json`      | `1`     | First version |
| 3.0.0   | `rule --validate --json`      | `2`     | Added `notes` |
| 3.0.0   | `rule --list-rulesets --json` | `1`     | First version |

### 3.4 Info

Constant: `sources/constants.py:INFO_SCHEMA_VERSION` (`sources/setup/info.py` up to 3.0.0,
`sources/subcommands/info/handler.py` before 2.2.0). Versions: `info --json`, the `--plain` records
(`schema_version=<n>`) and the one-key `--json` queries.

| Release | Version | Change                                                                                          |
|---------|---------|-------------------------------------------------------------------------------------------------|
| 2.0.0   | `1`     | First version                                                                                   |
| 3.0.0   | `2`     | Rule counts `by_ruleset`, `by_package`, `by_language`; `addons`; `report_schema_versions` `[2]` |
| 3.8.0   | `3`     | Query `cache_key` (`info --cache-key`, plan 32); `report_schema_versions` `[4]`                 |

### 3.5 Explain

Constant: `sources/constants.py:EXPLAIN_SCHEMA_VERSION`. Versions: `explain --json` and `explain --list --json`.

| Release | Version | Change                                                                                    |
|---------|---------|-------------------------------------------------------------------------------------------|
| 2.2.0   | `1`     | First version                                                                             |
| 3.0.0   | `2`     | Qualified `rule_id`; list entries gain `language`, `ruleset`, `ruleset_title`, `selected` |
| 3.5.0   | `3`     | `explanations[].suppressible` (`source` `rule`, `fatal`, `project` or `internal`)         |

Since 3.9.0 the contract is also written as a JSON Schema, `sources/outputs/json/explain.schema.json` (a `oneOf` of
the explanation document and the list document), checked by `JT_APPLICATION_JCCS_Explain:JT_explain_json_schema`; a
bump changes its two `schema_version` constants in the same change.

### 3.6 Doctor

Constant: `sources/constants.py:DOCTOR_SCHEMA_VERSION`. Versions: `doctor --json`.

| Release | Version | Change                                                                                                                          |
|---------|---------|---------------------------------------------------------------------------------------------------------------------------------|
| 2.2.0   | `1`     | First version                                                                                                                   |
| 3.0.0   | `2`     | Group `addons`; checks of the selectors and rulesets; messages with qualified IDs                                               |
| 3.6.0   | `3`     | `level` per check, `summary.confirm`, group `environment`, new checks (plan 29); `addons.path` kept as a copy with `deprecated` |

Since 3.9.0 the contract is also written as a JSON Schema, `sources/outputs/json/doctor.schema.json`, checked by
`JT_APPLICATION_JCCS_Doctor:JT_doctor_json_schema`; a bump changes its `schema_version` constant in the same change.

### 3.7 Score

Constant: `sources/constants.py:SCORE_SCHEMA_VERSION`. Versions: `score --json`.

| Release | Version | Change                                                            |
|---------|---------|-------------------------------------------------------------------|
| 2.2.0   | `1`     | First version                                                     |
| 3.0.0   | `2`     | `run.rulesets`; `trend` compares only runs with the same rulesets |

### 3.8 Stats

Constant: `sources/constants.py:STATS_SCHEMA_VERSION`. Versions: `stats --json`.

| Release | Version | Change                                                              |
|---------|---------|---------------------------------------------------------------------|
| 2.2.0   | `1`     | First version                                                       |
| 3.0.0   | `2`     | Qualified `rule_id` in rule rows; `run.rulesets`; section `ruleset` |
| 3.5.0   | `3`     | `totals.suppressed`; `suppressed` in the rows of section `rule`     |

### 3.9 History

Constant: `sources/constants.py:HISTORY_SCHEMA_VERSION`. Versions: `history --json`, with `--projects`
and with `--forget`.

| Release | Version | Change                                                                         |
|---------|---------|--------------------------------------------------------------------------------|
| 2.2.0   | `1`     | First version                                                                  |
| 3.0.0   | `2`     | `runs[].rulesets` and `runs[].addons`; `delta` is `null` across other rulesets |
| 3.5.0   | `3`     | `runs[].suppressed` (`0` for a run recorded before 3.5.0)                      |
| 3.9.0   | `4`     | `runs[].rules` (`null` for a run recorded before 3.9.0)                        |

### 3.10 Watch

Constant: `sources/constants.py:WATCH_JSON_SCHEMA_VERSION`. Versions: the JSON lines of `watch -f json`.

| Release | Version | Change                                                            |
|---------|---------|-------------------------------------------------------------------|
| 2.2.0   | `1`     | First version                                                     |
| 3.0.0   | `2`     | The `report` of each `run` line is the JSON report `2`            |
| 3.5.0   | `3`     | `suppressed` of a `run` line; its `report` is the JSON report `3` |
| 3.8.0   | `4`     | The `report` of each `run` line is the JSON report `4`            |

### 3.11 Addons

Constant: `sources/constants.py:ADDONS_SCHEMA_VERSION`. Versions: `addons --json`.

| Release | Version | Change        |
|---------|---------|---------------|
| 3.0.0   | `1`     | First version |

### 3.12 Test and update

Constants: `sources/subcommands/test/render.py:TEST_REPORT_VERSION` (`test --format json`, also with `--list`) and
`sources/subcommands/update/handler.py:UPDATE_REPORT_VERSION` (`update --json`).

| Release    | Output               | Version | Change                                                                        |
|------------|----------------------|---------|-------------------------------------------------------------------------------|
| 2.0.0      | `test --format json` | `1`     | First version                                                                 |
| 2.0.0      | `update --json`      | `1`     | First version                                                                 |
| 3.1.0      | `test --format json` | `2`     | Status `skipped` and `summary.skipped` (also the version of `--list -f json`) |

### 3.13 Review report

Constant: `sources/constants.py:REVIEW_SCHEMA_VERSION`. Versions: the `review:` report of `check --report` (plan 36,
POLISH-06), read by `sources/integrations/review/post.py`.

| Release | Version | Change        |
|---------|---------|---------------|
| 3.9.0   | `1`     | First version |

### 3.14 JSON Lines report

Constant: `sources/constants.py:JSONL_SCHEMA_VERSION`. Versions: the `schema_version` of the `run` line of the
`jsonl` report (plan 36, POLISH-16). Its `diagnostic` and `summary` lines follow the JSON report (section 3.1): a
change there that is not additive also bumps this version.

| Release | Version | Change        |
|---------|---------|---------------|
| 3.9.0   | `1`     | First version |

## 4. Files

### 4.1 Project configuration

Constant: `sources/constants.py:PROJECT_CONFIG_VERSION`, with `MIN_PROJECT_CONFIG_VERSION` (3.0.0) and
`CONFIG_SECTION_SCHEMAS` (`sources/configs/schema/project.py` before 2.2.0). Versions: `[jccs] version` of
`.JCCS/jccs.ini`.

| Release | Version | Change                                                                                    |
|---------|---------|-------------------------------------------------------------------------------------------|
| 2.0.0   | `1`     | First version                                                                             |
| 2.2.0   | `2`     | Sections `[limits]` and `[watch]`                                                         |
| 3.0.0   | `3`     | Qualified rule IDs; `[rulesets]`, `[addons]`, `[files]`; versions `1` and `2` are refused |
| 3.5.0   | `4`     | `[suppressions]` and `[rule:<id>] suppressible`; version `3` still loads                  |
| 3.8.0   | `5`     | `[jccs] baseline` (plan 32); versions `3` and `4` still load                              |
| 3.9.0   | `6`     | `[jccs] editorconfig` (plan 36); versions `3` to `5` still load                           |
| 3.9.1   | `7`     | `[jccs] rename_public` (plan 37, HARDEN-02); versions `3` to `6` still load               |
| 3.9.2   | `8`     | `[jccs] max_memory` (plan 38, MEM-07); versions `3` to `7` still load                     |

### 4.2 Rule files

Constant: `sources/constants.py:RULE_SCHEMA_VERSION`, with `SUPPORTED_RULE_SCHEMAS`, `RULE_KEY_SCHEMAS`,
`RULE_SECTION_SCHEMAS`, `WHERE_KEY_SCHEMAS` and `ARGUMENT_KEY_SCHEMAS` (`sources/rules/loader.py` before 2.2.0). Versions: `[rule] schema` of
a rule `.ini` file.

| Release | Version | Change                                                                                  |
|---------|---------|-----------------------------------------------------------------------------------------|
| 2.0.0   | `2`     | First published version                                                                 |
| 2.2.0   | `3`     | `[rule] advice`; schema `2` still loads                                                 |
| 3.0.0   | `4`     | `[rule] rulesets`, `language`, `requires`; section `[standard]`; `2` and `3` still load |
| 3.4.0   | `5`     | Check keys `where.field.<name>` and `where.min_lines`; `2` to `4` still load            |
| 3.9.0   | `6`     | `[argument:*]` keys `editorconfig`, `editorconfig.min`, `.max`; `2` to `5` still load   |

### 4.3 Presets

Constant: `sources/constants.py:PRESET_SCHEMA_VERSION`, with `MIN_PRESET_SCHEMA_VERSION` (3.0.0). Versions:
`[preset] schema` of a preset file of `jccs init`.

| Release | Version | Change                                                              |
|---------|---------|---------------------------------------------------------------------|
| 2.2.0   | `1`     | First version                                                       |
| 3.0.0   | `2`     | Qualified rule IDs and `[rulesets]`; schema `1` is refused          |
| 3.5.0   | `3`     | `[suppressions]` (`PRESET_SECTION_SCHEMAS`); schema `2` still loads |

### 4.4 Result cache

Constants: `sources/constants.py:CACHE_SCHEMA_VERSION` (`sources/cache/store.py` in 2.1.0), the table layout and
entry encoding of `.JCCS/cache/cache.sqlite`; `sources/engine/incremental.py:FILE_KEY_VERSION`, the recipe of the
per-file keys; `sources/analysis/project.py:DIGEST_VERSION`, the recipe of the dependency digest.

| Release | Schema | File keys | Digest | Change                                                                                       |
|---------|--------|-----------|--------|----------------------------------------------------------------------------------------------|
| 2.1.0   | `1`    | `1`       | `1`    | First version                                                                                |
| 3.0.0   | `2`    | `2`       | `1`    | Keys hold the language, the frontend version and the hints hash of the language (plan 20 §7) |
| 3.5.1   | `2`    | `2`       | `1`    | `facts` also holds the directives of a file (`directives:<hash>`): no layout change, no bump |

### 4.5 History store and snapshots

Constants: `sources/constants.py:SCHEMA_VERSION` (`meta.schema_version` of the history database) and
`sources/constants.py:SNAPSHOT_SCHEMA_VERSION` (the snapshot files of the last full run of each project).

| Release | Store | Snapshot | Change                                                                                   |
|---------|-------|----------|------------------------------------------------------------------------------------------|
| 2.2.0   | `1`   | `1`      | First version: `history.sqlite`, `projects/`                                             |
| 3.0.0   | `3`   | `2`      | New files `history-3.sqlite`, `projects-3/`; `runs.rulesets`; qualified IDs, `language`  |
| 3.5.0   | `4`   | `3`      | `runs.suppressed` (migration 3 to 4); suppressed diagnostics with `suppressed: "inline"` |
| 3.9.0   | `5`   | `3`      | `runs.rules`, findings per rule of each run (migration 4 to 5, `''` for older runs)      |

The store went from `1` to `3`: no release has schema `2`, and no 2.x file is migrated (`devs/docs/sources/insights.md`
§5.2).

### 4.6 Fix journal manifest

Constant: `sources/fixers/journal.py:MANIFEST_VERSION`. Versions: `.JCCS/fix-journal/<id>/manifest.json`, written by
`check --fix` and read by `check --rollback` and the journals of `jccs ui` (`devs/docs/sources/fixers.md` §6.6).

| Release | Version | Change                                                                                        |
|---------|---------|-----------------------------------------------------------------------------------------------|
| 2.0.0   | `1`     | First version                                                                                 |
| 3.4.0   | `2`     | Added `groups`: the paths of each multi-file fix, restored all or none (version 1 still read) |

### 4.7 Other files

| Constant                                             | Versions                                | 2.0.0 | 2.1.0 | 2.2.0 | 3.0.0 | 3.1.0 | 3.2.0 | 3.3.0 | 3.4.0 | 3.5.0 | 3.6.0 |
|------------------------------------------------------|-----------------------------------------|-------|-------|-------|-------|-------|-------|-------|-------|-------|-------|
| `sources/constants.py:HOOK_VERSION`                  | `# jccs-hook: <n>` line of the git hook | -     | -     | `1`   | `1`   | `1`   | `1`   | `1`   | `1`   | `1`   | `1`   |
| `sources/ui/state.py:STATE_SCHEMA`                   | `<global>/ui/state.json` of `jccs ui`   | -     | -     | `1`   | `1`   | `1`   | `1`   | `1`   | `1`   | `1`   | `1`   |

The update state file has its own section (4.9). `sources/setup/notice_block.py:BLOCK_VERSION` (3.8.0, `1`) is the
`# jccs update notice <n>` line of the update notice block of the shell start-up files; a block of another version is
rewritten in place by `install_block` and reported by `jccs doctor` (`shell.update_notice`).

### 4.8 Baseline file

Constant: `sources/constants.py:BASELINE_SCHEMA_VERSION`. Versions: `schema_version` of the file written by
`check --baseline-write` and read by `check --baseline` and `[jccs] baseline` (`devs/docs/sources/insights.md` §6.8).
`read_baseline` reads `1` to the constant and refuses any other value (exit `3`).

| Release | Version | Change        |
|---------|---------|---------------|
| 3.8.0   | `1`     | First version |

### 4.9 Update state file

Constant: `sources/integrations/update/state.py:STATE_VERSION`. Versions: `schema_version` of
`$XDG_STATE_HOME/jccs/update.json` (default `~/.local/state/jccs/update.json`), written by `save_state`
(`devs/docs/sources/integrations.md` §5.3). `load_state` reads any version: a missing or invalid key takes its
default, and a version 1 file loads with the keys of version 2 absent (None).

| Release | Version | Change                                                                                     |
|---------|---------|--------------------------------------------------------------------------------------------|
| 2.0.0   | `1`     | First version: `channel`, `pinned`, `previous`                                             |
| 3.8.0   | `2`     | Added `last_check`, `latest`, `checked_version` and `last_notice` (update notice, plan 35) |

The global config `~/.JCCS-global/config.ini` has no schema version: its `[update]` section (3.8.0) and its
`[jccs] max_memory` key (3.9.2, `sources/constants.py:GLOBAL_JCCS_KEYS`) are checked by the keys of
`sources/constants.py:GLOBAL_SECTIONS` only.

## 5. Addon API

Constant: `jccs_api/__init__.py:API_VERSION`, with `API_REVISION`. Versions: the public API of addons; its own
stability rule is in `devs/docs/jccs_api.md`.

| Release | Version | Change                                                                                                                                                                                                                                                  |
|---------|---------|---------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------|
| 3.0.0   | `1`     | First version                                                                                                                                                                                                                                           |
| 3.4.0   | `1`     | Revision `1`: keyword parameter `unsafe` of `testing.run_fix`; `FixContext.root`, `FixContext.indent`, `FixContext.insert_line`, `fixers.IndentStyle`; `Fixer.proves_comments_only`, `proofs`, `proof`, `declared_proofs`, `fallback`, `fallback_proof` |
| 3.5.0   | `1`     | Revision `2`: `NativeSuppression`, `NativeScope`, `NextLine`, `NativePosition`, `NativeExample`; `Language.native_suppressions`                                                                                                                         |
| 3.9.0   | `1`     | Revision `3`: rule files of schema 6 (`editorconfig` keys of `[argument:*]`); no new name; addons using them require `(1, 3)`                                                                                                                           |
| 3.9.2   | `1`     | Revision `4`: `analysis.SourceFile.lazy`, keyword parameter `lazy` of `analysis.build_source_file` (plan 38, MEM-03)                                                                                                                                    |

## 6. Invariants and limits

INVARIANT: real JSON reports validate against `report.schema.json`, so both carry the same version
(`JT_APPLICATION_JCCS_Info:JT_info_schema_contract`).
LIMIT:     no test compares this page with the constants; it is kept by the rule of §1.
