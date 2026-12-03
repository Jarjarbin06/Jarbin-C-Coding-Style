# 05 — Configuration System

|                     |                                                                           |
|---------------------|---------------------------------------------------------------------------|
| **Status**          | Draft v0.1 — proposal for review; **contains a prototype spike (S2)**     |
| **Date**            | 2026-11-30                                                                |
| **Depends on**      | 01 Core architecture, 02 CLI (flag <-> key mapping), 03 Rules (arguments) |
| **Feeds**           | 03, 06, 09, 10, 12                                                        |
| **Decision prefix** | `CFG-`                                                                    |
| **Iterates with**   | 03 Rule system                                                            |

> **Implementation note (2026-12-03).** `.jccs.ini` is read through `jarbin-toolkit-config` (configparser), as
> decided for the engine, not the strict in-house reader of CFG-01 (that reader, `sources/configs/ini.py`, is used for
> rule files): `%` must be written `%%` and errors carry no line number. Project root discovery follows section 5:
> the nearest directory holding `.JCCS` or `.git` (`sources/configs/project.py:find_project_root`).

## 1. Purpose and scope

Roadmap definition: *define configuration files, formats, inheritance, precedence, validation, presets and project discovery.*

Goals: a project can be configured with one small `.ini` file; defaults are sensible (Epitech preset); every value can be traced back to the file and line that set it; typos are caught, never silently ignored.

Out of scope: rule definition schema (03, though both use the same INI dialect), CLI flag semantics (02), cache/baseline file formats (06, 09).

## 2. Files and locations

| Artifact       | Default location                                                 | Format                  | Committed?       |
|----------------|------------------------------------------------------------------|-------------------------|------------------|
| Project config | `.jccs.ini` in the project root (found by discovery)             | INI                     | yes              |
| User config    | `$XDG_CONFIG_HOME/jccs/config.ini` (`~/.config/jccs/config.ini`) | INI                     | no               |
| Presets        | shipped in the package (`configs/presets/*.ini`)                 | INI                     | n/a              |
| Custom rules   | `.jccs/rules/<category>/<name>.ini`                              | INI                     | yes              |
| Baseline       | `.jccs/baseline.json` (path configurable)                        | JSON (plan 06)          | yes              |
| Cache          | `.jccs/cache/`                                                   | binary/SQLite (plan 09) | no (git-ignored) |
| Logs           | `.jccs/logs/`                                                    | JAR-LOG / JSON          | no (git-ignored) |

`jccs --paths` and `info --config-path` print the resolved locations. The `.jccs/` project state directory is created lazily and never before a command needs it.

## 3. INI dialect (CFG-01)

A **strict, documented subset**, shared by config files and rule definitions:

| Aspect          | Rule                                                                                                                                  |
|-----------------|---------------------------------------------------------------------------------------------------------------------------------------|
| Encoding        | UTF-8, no BOM required (BOM tolerated)                                                                                                |
| Comments        | Lines starting with `#` or `;`; **no inline comments** (values may legitimately contain `#` and `;`, e.g. regexes)                    |
| Keys            | lower-case `snake_case`; case-sensitive; duplicates in a section are an **error**                                                     |
| Sections        | Duplicated sections are an **error**; names may contain `:` and glob characters (`[rule:functions/max-lines]`, `[override:tests/**]`) |
| Interpolation   | **Disabled** (`%` is literal)                                                                                                         |
| Booleans        | `true` / `false` only                                                                                                                 |
| Lists           | One item per line (continuation lines, indented); blank lines ignored; commas are *not* separators (globs contain commas)             |
| Empty value     | `key =` means **not set** -> the next layer / default applies                                                                         |
| Append syntax   | `key+ =` appends to a list inherited from a lower layer; `key =` replaces it                                                          |
| Multi-line text | Indented continuation lines; common indent stripped                                                                                   |

**Reader/writer (CFG-01).** Python's `configparser` cannot give line numbers, preserve comments on write, or tell "empty" from "absent" cleanly. Both **provenance** (section 6) and the mutating rule actions (`--set`, `--enable`, `--disable`, `--reset`) need those. Proposal: a small in-house `configs/ini.py` (reader with line numbers + a surgical, comment-preserving line editor), validated with round-trip property tests.

**Spike S2 (1-2 days):** prototype the reader/writer; acceptance = round-trips every fixture byte-for-byte when unchanged, edits a single value touching exactly one line, reports `file:line` for every key, and rejects each dialect violation above with a clear message. Fall-back: `configparser` + `configupdater`, accepting weaker provenance.

## 4. Schema

```ini
# .jccs.ini
[jccs]
# config schema version (required once schema v2 exists)
version = 1
min_jccs_version =
# presets and/or files; later entries override earlier ones
extends = preset:epitech
# false = stop looking for parent configs above this directory
inherit = true
exclude =
    build/**
    third_party/**
include =
languages = c, h
tab_width = 4
max_file_size = 1048576
use_gitignore = true
fail_on = minor
max_errors = 0
format = text
parallel = auto
timeout =
allow_inline_suppression = false
require_suppression_reason = true
report_unused_suppressions = true
baseline =

[paths]
rules_dir = .jccs/rules
cache_dir = .jccs/cache
log_dir = .jccs/logs

[rules]
# selectors (plan 03); later layers can enable/disable more
enable =
    functions/*
disable =
    naming/some-rule

[rule:functions/max-lines]
enabled = true
severity = major
max_lines = 20
exclude = tests/**

[override:tests/**]
# applies only to files matching the glob
disable =
    functions/max-lines
```

- `[jccs]` keys correspond to `check` flags (table in section 8). `languages = c, h` is shorthand for the default include globs; the only place where commas separate items, as these are fixed identifiers (CFG-04 note).
- `[rule:<id>]` sections hold the universal rule keys (`enabled`, `severity`, `include`, `exclude`) plus that rule's arguments (plan 03).
- `[override:<glob>]` sections give path-scoped adjustments without nested config files (CFG-08).
- `[plugins]` (user config only): `allow = true`, plus module paths (plan 03).

## 5. Discovery

1. Start directory = the analysis root (`--root`, or the common parent of positional paths).
2. Walk **upwards** looking for `.jccs.ini`, stopping at the first of: a config with `inherit = false`, the repository root (`.git`), the user home directory, the filesystem root.
3. Found configs form a chain (nearest = highest precedence among project configs).
4. `--config <file|dir>` **replaces** steps 1-3 (a directory means `<dir>/.jccs.ini`); built-in defaults and the user config still apply underneath.
5. No project config found -> the implicit chain is `preset:epitech` (CFG-07), and `check` says so once on stderr in verbose mode.

Monorepos: use `[override:<glob>]`; nested per-directory config files are **not** supported in v1 (they complicate caching and provenance).

## 6. Precedence, merging and provenance

**Precedence (lowest to highest)**

1. Built-in defaults
2. Preset(s) via `extends`
3. User config
4. Project config chain (outermost to innermost)
5. Environment variables (`JCCS_*`)
6. CLI flags
7. `--override` (rule arguments, highest)

**Merge semantics (CFG-04)**

| Value kind          | Rule                                                           |
|---------------------|----------------------------------------------------------------|
| Scalar              | Highest layer wins; an empty value does not override           |
| List                | Replaced by default; `key+` appends                            |
| `[rule:<id>]`       | Merged per key (deep merge by key, not by section)             |
| `[override:<glob>]` | Concatenated; later sections win on conflicts for a given file |
| `extends`           | Resolved depth-first; cycle detection; maximum depth 10        |

**Provenance (CFG-06).** `ResolvedConfig` is immutable and records, for every value, `(layer, file, line)`. Consumers: `-V` prints non-default values with origin; `rule --show` shows where each argument value came from; error messages cite `file:line`; the `config explain` candidate (section 10) exposes it directly.

**Canonical hash.** `ResolvedConfig.hash()` (sorted, normalised) is part of the cache key (plan 09) and of the report metadata (plan 08).

## 7. Validation

Phases, in order; stop at the first failing phase and report **all** problems found within it:

| Phase        | Checks                                                                                                                                                                                |
|--------------|---------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------|
| 1. Syntax    | Dialect violations (section 3) with `file:line`                                                                                                                                       |
| 2. Structure | Unknown sections/keys -> **error by default** (CFG-05). A typo such as `max-line` silently disabling a limit is worse than a failed run; message includes a "did you mean" suggestion |
| 3. Types     | Booleans, integers, enums, globs, regexes; ranges from the rule schema                                                                                                                |
| 4. Semantics | Rule IDs exist (via `RuleCatalog`), arguments belong to the rule, paths exist where required, `min_jccs_version` satisfied, selectors resolve                                         |
| 5. Graph     | `extends` cycles/depth, conflicting rules (plan 03 `conflicts_with`)                                                                                                                  |

Exit 3 on any failure. Warnings (deprecated keys, unused sections) go to stderr and never change the exit code. Machine-readable schema lives in `configs/schema/` and is the source for generated documentation and `info --schema`-style output.

## 8. Flag <-> config <-> environment mapping

| `check` flag                                            | Config key              | Env var                                          | Notes                                  |
|---------------------------------------------------------|-------------------------|--------------------------------------------------|----------------------------------------|
| `--root`                                                | —                       | `JCCS_ROOT`                                      | CLI/env only                           |
| `--exclude` / `--include`                               | `exclude` / `include`   | —                                                | lists                                  |
| `--only`, `--override`                                  | —                       | —                                                | CLI only (ephemeral)                   |
| `--fail-on`, `--max-errors`, `--strict`                 | `fail_on`, `max_errors` | `JCCS_FAIL_ON`, `JCCS_MAX_ERRORS`, `JCCS_STRICT` |                                        |
| `--format`                                              | `format`                | `JCCS_FORMAT`                                    |                                        |
| `--parallel`, `--timeout`                               | `parallel`, `timeout`   | `JCCS_PARALLEL`, `JCCS_TIMEOUT`                  |                                        |
| `--cache` / `--no-cache`                                | `[paths] cache_dir`     | `JCCS_CACHE`, `JCCS_NO_CACHE`                    |                                        |
| `--baseline`                                            | `baseline`              | `JCCS_BASELINE`                                  |                                        |
| `--no-color`, `--ci`                                    | —                       | `NO_COLOR`, `JCCS_NO_COLOR`, `JCCS_CI`           |                                        |
| `--fix`, `--diff`, `--changed-only`, `--stdin-filelist` | —                       | never                                            | CLI only (side effects / run-specific) |

## 9. Presets (CFG-07)

| Preset                | Intent                                                                                                                   |
|-----------------------|--------------------------------------------------------------------------------------------------------------------------|
| `epitech` *(default)* | Closest to the official style; inline suppression **off**; no per-rule exemptions for `major`/`fatal`; `fail_on = minor` |
| `strict`              | `epitech` plus preview-stable extras; `fail_on = info`                                                                   |
| `relaxed`             | Layout rules as `minor`/`info`; suppression allowed; for adoption in existing code bases                                 |
| `minimal`             | Only mechanical whitespace/EOL rules (pairs well with `--fix`)                                                           |

Presets are plain `.ini` files shipped in the wheel and **versioned with the program**; semantics follow plan 12 (DIST-04): changing what a preset enforces is a breaking change. Presets can be pinned (`preset:epitech@1`) so upgrading JCCS does not change results unexpectedly.

## 10. Creating and inspecting config (gap)

No flag in `flags.md` creates `.jccs.ini`. Candidate **`config` subcommand** (CFG-09): `init [--preset <name>]`, `show` (resolved, with provenance), `validate`, `explain <key|rule>`. Alternative with no new subcommand: `info --config-path` + `rule --validate` + docs templates. Recommendation: add `config`; keep `rule` focused on rules.

## 11. Security notes

- Config values are **never executed**. The only code-loading feature is `[plugins]`, honoured only from the user-level config (plan 03).
- `extends` paths are resolved relative to the declaring file; absolute paths allowed only for the user config.
- Config from the scanned repository is untrusted in CI: it may select rules, thresholds, and exclusions, but cannot read outside the project or spawn processes.
- `exclude`/`allow_inline_suppression` can weaken a gate; CI users who care enforce them with a protected `--config` outside the PR's control (documented in plan 10).

## 12. Decisions register

| ID     | Decision            | Options                                                                                | Recommendation                                                       | Status   |
|--------|---------------------|----------------------------------------------------------------------------------------|----------------------------------------------------------------------|----------|
| CFG-01 | INI implementation  | stdlib `configparser` / `configparser`+`configupdater` / in-house strict reader+editor | In-house strict reader + comment-preserving editor, pending spike S2 | Proposed |
| CFG-02 | Names and locations | —                                                                                      | `.jccs.ini`, `.jccs/`, XDG user config (section 2)                   | Proposed |
| CFG-03 | Precedence chain    | —                                                                                      | Section 6 order                                                      | Proposed |
| CFG-04 | List merging        | Always replace / always append / explicit                                              | Replace by default, `key+` appends                                   | Proposed |
| CFG-05 | Unknown keys        | Warn / error                                                                           | Error                                                                | Proposed |
| CFG-06 | Provenance          | None / per-value (layer, file, line)                                                   | Per value                                                            | Proposed |
| CFG-07 | Presets             | One default / several, versioned                                                       | `epitech` (default), `strict`, `relaxed`, `minimal`; pinnable        | Proposed |
| CFG-08 | Monorepo support    | Nested config files / `[override:<glob>]`                                              | `[override:<glob>]` only in v1                                       | Proposed |
| CFG-09 | Config creation     | None / `config` subcommand                                                             | Add `config` subcommand                                              | Proposed |
| CFG-10 | Empty value meaning | Empty string / unset                                                                   | Unset                                                                | Proposed |

## 13. Risks

| Risk                                                         | Mitigation                                                                                                        |
|--------------------------------------------------------------|-------------------------------------------------------------------------------------------------------------------|
| INI is too weak for growing needs (nested data, typed lists) | Keep the dialect small; if needed, bump `[jccs] version` and add a second format later without changing semantics |
| In-house parser bugs                                         | Round-trip and fuzz tests; strict dialect keeps it tiny                                                           |
| Strict unknown-key errors break users on downgrade           | `min_jccs_version`, clear "update JCCS" hint in the message                                                       |
| Preset changes break CI                                      | Versioned, pinnable presets; new rules start as `preview` (plan 03)                                               |

## 14. Planning tasks and exit criteria

- [ ] Run spike S2; record the outcome as an ADR.
- [ ] Freeze the `[jccs]` key list and generate its reference docs from the schema.
- [ ] Define each preset precisely (list of rules, severities, arguments).
- [ ] Decide on the `config` subcommand and its flags.
- [ ] Specify error message formats and "did you mean" behaviour.
- [ ] Write the golden test set: valid, invalid-per-phase, extends cycles, precedence matrix.

**Exit criteria:** schema and dialect frozen; precedence matrix covered by a table-driven test plan; presets listed; plan 03 and plan 02 consistent with section 8.

## 15. Open questions

1. Should `.jccs.ini` also be accepted inside `pyproject.toml` or `setup.cfg`? (Assumed no; Epitech C projects rarely have them.)
2. Is `use_gitignore = true` the right default for a project-scope rule that checks repository contents? (See plan 09, PERF-06.)
3. Should user-level config be honoured at all in CI, or ignored when `--ci` is set? (Leaning: ignored under `--ci` for reproducibility.)
