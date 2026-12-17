# 05: Configuration system

Code:    sources/configs/, sources/constants.py, sources/subcommands/rule/handler.py
Plans:   02-cli-specification.md, 03-rule-system.md, 06-diagnostic-system.md, 08-output-and-reporting.md,
         13-insights.md, 14-watch-and-shell.md, 15-explanations.md, 16-project-setup.md, 18-addon-system.md,
         20-language-frontends.md, 21-extension-registries.md, 25-inline-suppression.md
Checked: 2026-12-17
Status:  partial
Version: 2.0.0 (global configuration and new keys: 2.2.0; schema 3 and addons: 3.0.0; `jccs.ini`: 3.2.0; schema 4:
         3.5.0)
Prefix:  CFG-

Configuration files of JCCS: the project file `.JCCS/jccs.ini`, the global file `~/.JCCS-global/config.ini`, their
dialect, keys, discovery, precedence and validation.

## 1. Purpose and scope

In scope: configuration files, their locations, format, keys, discovery of the project root, precedence between
layers, validation, presets and the mapping between flags and keys. Goals:

- A project MUST be configurable with one small INI file; defaults follow the Epitech style.
- A typo MUST be refused, never ignored (CFG-05).
- Every value SHOULD be traceable to the file and line that set it (CFG-06).
- The verdict of `check` MUST be the same on every machine for the same project and the same command line (CFG-14).

Out of scope: the rule file schema (plan 03, same family of dialect), flag semantics (plan 02), cache and baseline
file formats (plans 06 and 09), the history store in `~/.JCCS-global/` (plan 13; this plan owns only
`config.ini`).

## 2. Files and locations

| Artifact       | Location                                                                  | Format             | Committed | State       |
|----------------|---------------------------------------------------------------------------|--------------------|-----------|-------------|
| Project root   | Nearest directory holding `.JCCS/` or `.git`                              | -                  | -         | implemented |
| Project config | `<root>/.JCCS/jccs.ini`                                                   | INI (configparser) | yes       | implemented |
| Custom rules   | `<root>/.JCCS/<rules_dir>/<category>/<name>.ini`                          | INI (strict)       | yes       | implemented |
| Result cache   | `cache_dir`, default `<root>/.JCCS/cache/`                                | SQLite (plan 09)   | no        | implemented |
| Run logs       | `<root>/.JCCS/logs/`                                                      | JAR-LOG / JSON     | no        | implemented |
| Fix journal    | `<root>/.JCCS/fix-journal/`                                               | files, JSON        | no        | implemented |
| Global config  | `~/.JCCS-global/config.ini` (`JCCS_GLOBAL_DIR`)                           | INI (configparser) | no        | partial     |
| Presets        | `sources/configs/presets/*.ini`, `~/.JCCS-global/presets/*.ini` (plan 16) | INI                | n/a       | implemented |
| Baseline       | `baseline` key, path to a JSON file (plan 06)                             | JSON               | yes       | proposed    |

- `check` MUST create `.JCCS/` when missing (`sources/configs/project.py:ensure_project_directory`): the config file
  with every key and its default as comments, the `rules/` directory and `.JCCS/.gitignore` (covering `cache/`,
  `logs/`, `fix-journal/`, `status`). An existing directory MUST be completed, never overwritten.
- The project file was `.JCCS/.jccs.ini` before 3.2.0. Until 4.0.0, every command renames it to `jccs.ini` before it
  loads the configuration, content and schema unchanged (`sources/configs/legacy.py:rename_legacy_config`); with both
  names present the command exits 3.
- `jccs --paths` and `info --config-path` print the resolved locations
  (`sources/configs/project.py:project_paths`): `root`, `jccs_directory`, `config`, `custom_rules`,
  `builtin_rules`, `logs`, `fix_journal`, `cache`.
- The draft locations `.jccs.ini` at the project root, `.jccs/` in lower case and the XDG user config
  `$XDG_CONFIG_HOME/jccs/config.ini` are not used: the first two are replaced by `.JCCS/` (CFG-02), the third is
  superseded by the global config (CFG-11, CFG-12, section 12).

TODO: `jccs --paths` SHOULD print `global_directory` and `global_config` lines; `project_paths` has neither (CFG-12).

## 3. INI dialect

### 3.1 Project and global config (configparser)

`jccs.ini` is read with `jarbin-toolkit-config`, which wraps the standard `configparser`
(`sources/configs/project.py:_open_config`). The global `config.ini` MUST use the same reader and the same dialect.

| Aspect        | Rule                                                                  |
|---------------|-----------------------------------------------------------------------|
| Encoding      | UTF-8                                                                 |
| Sections      | `[name]`, lower case, case-sensitive; a duplicate section is refused  |
| Keys          | `key = value` or `key: value`; names are case-insensitive             |
| Duplicate key | Refused (exit 3)                                                      |
| Comments      | Whole lines starting with `#` or `;`; no inline comment               |
| Interpolation | Values are read raw; a literal `%` is written `%%` in generated files |
| Booleans      | `true`, `false`                                                       |
| Lists         | Comma-separated on one line, or one item per indented line            |
| Empty value   | `key =` means not set: the next layer or the default applies (CFG-10) |
| Append syntax | None: `key+ =` is not supported (CFG-04 deferred)                     |

LIMIT: configparser gives no line numbers; `sources/configs/project.py:_ConfigReader.line_of` re-scans the file to
cite the line of an invalid value or, since 3.0.0, of an unknown key; errors about unknown sections name the file only.

### 3.2 Rule files (strict reader)

Rule files use the in-house strict reader `sources/configs/ini.py:parse_ini` (line numbers, no interpolation,
duplicates refused, code-line escapes), specified in plan 03. Edits of `jccs.ini` by `rule --set`, `--enable`,
`--disable` and `--reset` go through `sources/configs/editor.py:IniEditor`, which changes only the lines it is asked
to change and keeps comments, blank lines and order byte for byte.

### 3.3 Implementation choice (CFG-01, spike S2)

The draft proposed one in-house strict reader and comment-preserving editor for every INI file, validated by spike
S2 (round-trip of every fixture byte for byte, one-line edits, `file:line` for every key, every dialect violation
refused). The result is split:

- the strict reader and the surgical editor exist and serve rule files and `rule` edits;
- the project config stays on `jarbin-toolkit-config` (engine decision), at the cost of weaker provenance and
  configparser's list and `%` rules.

Fall-back considered: `configparser` plus `configupdater`; not needed since `IniEditor` covers the edits.

## 4. Schema of the project config

### 4.1 `[jccs]`

Keys implemented in `sources/constants.py:JCCS_KEYS`:

| Key                 | Type                           | Default            | Since |
|---------------------|--------------------------------|--------------------|-------|
| `version`           | int, `3` to `4`                | `4`                | 2.0.0 |
| `min_jccs_version`  | version string                 | not set            | 2.0.0 |
| `include`           | list of globs                  | empty              | 2.0.0 |
| `exclude`           | list of globs                  | empty              | 2.0.0 |
| `max_file_size`     | int >= 1, bytes                | `1048576`          | 2.0.0 |
| `use_gitignore`     | bool                           | `true`             | 2.0.0 |
| `fail_on`           | `info\|minor\|major\|fatal`    | `minor`            | 2.0.0 |
| `max_errors`        | int >= 0                       | `0`                | 2.0.0 |
| `strict_heuristics` | bool                           | `false`            | 2.0.0 |
| `cache`             | bool                           | `true`             | 2.1.0 |
| `cache_dir`         | path, relative to the root     | `.JCCS/cache`      | 2.1.0 |

Keys added in 2.2.0 (CFG-15), all display or personal keys, also allowed in the global config:

| Key        | Type                   | Default | Flag           | Effect                                            |
|------------|------------------------|---------|----------------|---------------------------------------------------|
| `group_by` | `file\|rule\|severity` | `file`  | `--group-by`   | Layout of the text renderer (plan 08)             |
| `explain`  | bool                   | `false` | `--explain`    | Adds `why:` and `see:` lines (plan 15)            |
| `history`  | bool                   | `true`  | `--no-history` | `false`: `check` records no history row (plan 13) |

- `group_by` and `explain` from a config file MUST NOT cause a usage error with a non-text format: the key is
  ignored where it has no effect (K20 and K21 apply only to flags given on the command line, plan 02).
- `history = false` MUST stop the recording of the run; it never changes the output or the exit code. Recording
  needs both layers to allow it: a global `history = false` always wins, even over a project `history = true`
  (personal privacy, not a precedence override); `--no-history` disables one run (plan 13).
- Implemented: `history`, in both files (`sources/constants.py:JCCS_KEYS`, `GLOBAL_JCCS_KEYS`) and
  combined by `sources/configs/project.py:history_settings`. `explain`, in the project config only
  (`JCCS_KEYS`, `ProjectConfig.explain`, read by `sources/subcommands/check/handler.py:check_report_view`); the global
  config refuses it until its global layer is built. `group_by`, in the project config only (`JCCS_KEYS`,
  `ProjectConfig.group_by`, enum `sources/enums.py:GroupBy`, read by `check` and `watch` for the text renderer and
  `--report text:`); the global config refuses it until its global layer is built.

### 4.2 `[paths]`

| Key         | Type | Default | Effect                                                        |
|-------------|------|---------|---------------------------------------------------------------|
| `rules_dir` | path | `rules` | Custom rules directory, relative to the directory of the file |

The draft keys `cache_dir` and `log_dir` of `[paths]` are not used: `cache_dir` lives in `[jccs]`; the log directory
is fixed (`.JCCS/logs`).

### 4.3 `[rules]`

`enable` and `disable`, lists of selectors (plan 03). Without them every rule whose status is not `preview` runs. A
selector that matches nothing is refused. `custom_prefix` (3.0.0, default `PRJ-`, `DEFAULT_CUSTOM_PREFIX`) is the
prefix every code of a custom rule starts with (plan 22 §4.2).

### 4.4 `[rule:<id>]`

`<id>` is any selector naming one rule (rule id, Epitech code, alias). Keys: the universal keys `enabled`,
`suppressible` (schema 4, plan 25), `severity`, `include`, `exclude` (`RULE_SETTING_KEYS`),
`check.<check_id>.enabled` and `check.<check_id>.severity`
(`CHECK_SETTING_KEYS`), and the rule arguments, kept raw and typed against the rule
(`sources/configs/project.py:_read_rule_settings`). Two sections naming the same rule are refused.

### 4.5 `[override:<glob>]`

`enable` and `disable` selectors for the files matching `<glob>` (`OVERRIDE_KEYS`). Overrides apply in file order;
the last matching one wins. Overrides do not hold rule arguments or severities (CFG-08).

### 4.6 `[limits]` and schema 2 (2.2.0)

Findings tolerated per severity by an external grader, such as the Epitech automated tests (TA), which reject a
project past a number of findings of each severity rather than past one total (CFG-20). Project-only, like every
verdict key (CFG-14).

| Key     | Type   | Range | Default | Effect                                              |
|---------|--------|-------|---------|-----------------------------------------------------|
| `name`  | string | -     | not set | Name of the grader in the verdict (`limits` if not) |
| `fatal` | int    | >= 0  | not set | `fatal` findings tolerated; not set: no limit       |
| `major` | int    | >= 0  | not set | `major` findings tolerated; not set: no limit       |
| `minor` | int    | >= 0  | not set | `minor` findings tolerated; not set: no limit       |
| `info`  | int    | >= 0  | not set | `info` findings tolerated; not set: no limit        |

- The section needs `[jccs] version = 2` or later. `CONFIG_SECTION_SCHEMAS` maps each section to the schema that
  introduced it; a section newer than the declared `version` MUST be refused (exit `3`, hint
  `Set version = <n> in [jccs].`). In 2.2.0, `PROJECT_CONFIG_VERSION` was `2` and version-1 files without `[limits]`
  kept loading; since 3.0.0 files below schema 3 are refused (section 4.11).
- When at least one severity has a limit, every `check` run MUST compare the findings of each limited severity with
  its limit. Every severity is counted, whatever `fail_on`, with the exclusions of `fail_on` (manual review items
  never, heuristic review items only with `strict_heuristics`, internal codes never).
- A severity over its limit MUST make the run exit `84`, whatever `fail_on` and `max_errors`; a crash still exits `1`
  and `--exit-zero` still turns `84` into `0`.
- The verdict (accepted or rejected, findings and tolerated count per limited severity) MUST appear in every output
  except JUnit (plan 08) and, under `--ci`, as one machine-readable line on stderr (plan 02):
  `jccs: limits: status=rejected name="Epitech TA" fatal=0/0 major=5/0 minor=12/3`.
- The template written by `check` holds an empty `[limits]` (no limit); the `epitech` preset of `init` fills it with
  `name = Epitech TA`, `fatal = 0`, `major = 0`, `minor = 3` (plan 16, SETUP-38). The coding style document states
  only that one fatal finding rejects a project; the major and minor limits are the thresholds of the TA.

Implemented: `sources/constants.py:LIMITS_KEYS`, `CONFIG_SECTION_SCHEMAS`, `sources/configs/project.py:SeverityLimits`,
`sources/engine/outcome.py:judge_limits`, `LimitsVerdict`.

### 4.7 `[watch]` (2.2.0)

Settings of `jccs watch` (plan 14), also allowed in the global config (CFG-16):

| Key         | Type                  | Range     | Default  | Flag                    |
|-------------|-----------------------|-----------|----------|-------------------------|
| `interval`  | float, seconds        | 0.1 to 10 | `0.5`    | `--interval`            |
| `debounce`  | float, seconds        | 0 to 5    | `0.2`    | `--debounce`            |
| `notify`    | bool                  | -         | `false`  | `--notify`              |
| `notify_on` | `change\|new\|always` | -         | `change` | `--notify-on`           |
| `clear`     | bool                  | -         | `true`   | `--no-clear` (inverted) |

`--on-change <command>` has no key: configuration values are never executed (section 11).

- The section needs schema 2, like `[limits]`: `CONFIG_SECTION_SCHEMAS` maps `watch` to `2`.
- Every key has no default in the file (`default=None`), so an unset project value lets the global config decide;
  `sources/subcommands/watch/handler.py:watch_settings` applies flag > project > global > default.
- `jccs watch` reads the section once at start.
- An invalid project `[watch]` exits 3 for every command; an invalid global `[watch]` makes the global file ignored
  for the run (section 7).

Implemented: `sources/constants.py:WATCH_KEYS`, `sources/configs/project.py:WatchConfig`, `read_watch_section`,
`ProjectConfig.watch`, `GlobalConfig.watch`; the generated `jccs.ini` has the section with every key empty.

### 4.8 `[history]` (2.2.0)

| Key     | Type | Range        | Default | Effect                                                     |
|---------|------|--------------|---------|------------------------------------------------------------|
| `limit` | int  | 10 to 100000 | `500`   | History rows kept per project; older rows pruned on insert |

`[history] limit` is the retention of the store (plan 13). It is unrelated to `history --limit`, which only sets how
many rows the `history` command prints.

Implemented (`sources/constants.py:HISTORY_KEYS`). The spec has no default (`default=None`): `500`
(`DEFAULT_HISTORY_LIMIT`) applies only when neither the project nor the global file sets the key, so an unset project
value lets the global value decide (`sources/configs/project.py:history_settings`). The commented template of a new
project writes `limit =` (not set) with the fallback in its comment.

### 4.9 Draft keys not implemented

| Key                                  | Section     | Purpose                                  | State                                                   |
|--------------------------------------|-------------|------------------------------------------|---------------------------------------------------------|
| `extends`                            | `[jccs]`    | Presets or files layered underneath      | superseded                                              |
| `inherit`                            | `[jccs]`    | Stop the upward search of parent configs | rejected                                                |
| `languages`                          | `[jccs]`    | Shorthand for the default include globs  | superseded by CFG-21 (languages checked, section 4.11)  |
| `format`                             | `[jccs]`    | Default `--format`                       | proposed                                                |
| `parallel`, `timeout`                | `[jccs]`    | Defaults of `--parallel`, `--timeout`    | deferred                                                |
| `baseline`                           | `[jccs]`    | Baseline file (plan 06)                  | proposed                                                |
| `allow_inline_suppression`           | `[jccs]`    | Inline suppression switch (plan 06)      | superseded by `[suppressions] policy` (SUP-19)          |
| `require_suppression_reason`         | `[jccs]`    | Reason after `--` mandatory (plan 06)    | superseded by `policy = require-reason` (SUP-19)        |
| `report_unused_suppressions`         | `[jccs]`    | `jccs/unused-suppression` (plan 06)      | superseded by `[suppressions] unused` (SUP-19)          |
| `max_diagnostics_per_file`, `_total` | `[jccs]`    | Diagnostic caps (plan 06, DIAG-06)       | proposed                                                |
| `allow`, module paths                | `[plugins]` | Code-loading plugins, user config only   | superseded by ADD-01, ADD-04 (`[addons]`, section 4.11) |

- `extends` is superseded by presets rendered into the project file by `init --preset` (CFG-07, plan 16).
- `inherit` has no use without a chain of parent configs (CFG-08, section 5).
- The three suppression keys are superseded by the project-only `[suppressions]` section (`policy`, `native`,
  `unused`) and the key `[rule:<id>] suppressible` of 25-inline-suppression.md, in 3.5.0 (`jccs.ini` schema 4,
  section 4.12).
- `languages = c, h` was the only key where commas separated items; configparser lists now accept commas everywhere.
  3.0.0 reuses the name with another meaning: the languages checked (section 4.11).
- `[plugins]` is not built: addons replace it (18-addon-system.md). The project enables them; the global config can
  only disable them (section 4.11, ADD-04).

### 4.10 Example

```ini
[jccs]
fail_on = major
max_errors = 5
exclude =
    vendor/
    build/
group_by = rule

[rules]
disable = C-G9, C-L3:unary_operator

[rule:C-F4]
max_lines = 25
exclude = tests/**

[override:tests/**]
disable = functions

[watch]
interval = 1.0
notify = true

[history]
limit = 1000

[limits]
name = Epitech TA
fatal = 0
major = 0
minor = 3
```

The example sets `[limits]`, so `[jccs]` needs `version = 2` or later; a file that does not set it is at
`PROJECT_CONFIG_VERSION` (`4`).

### 4.11 Schema 3: languages and addons (3.0.0)

18-addon-system.md §7 decides the content; this section fixes the schema (CFG-21):

| Key or section      | Default          | Type                                          | Effect                                                                         |
|---------------------|------------------|-----------------------------------------------|--------------------------------------------------------------------------------|
| `[jccs] languages`  | empty (auto)     | list of language names                        | Languages checked; empty: `c`, `make` and every language of the enabled addons |
| `[addons] enable`   | empty            | list of `name` or `name<op>version` (PEP 440) | Addons loaded for this project                                                 |
| `[addon:<name>]`    | -                | keys declared by the addon manifest           | Settings of one enabled addon (`ConfigKey` specs)                              |
| `[rulesets] <lang>` | language default | set name                                      | Ruleset of the language (plan 22, SET-13)                                      |
| `[files] <glob>`    | -                | `<language>`, `<language>:<kind>` or `none`   | Language (and kind) of matching files, before detection (LANG-04, LANG-12)     |

- `PROJECT_CONFIG_VERSION` becomes `3` (`4` since 3.5.0, section 4.12). `CONFIG_SECTION_SCHEMAS` gains
  `rulesets: 3`, `addons: 3` and `files: 3`. JCCS 3.0.0 refuses version 1 and 2 files with exit 3 and the migration
  message of plan 22 (SET-11, `MIN_PROJECT_CONFIG_VERSION`): rule IDs changed, so a 2.x file is never read with a
  guessed meaning. Every accepted file is therefore at schema 3 or later, so `[jccs] languages` and `[addon:<name>]`
  need no schema entry of their own. The same applies to preset files (`MIN_PRESET_SCHEMA_VERSION`).
- `[addon:<name>]` for an addon not in `enable` is an unknown section (exit 3, hint to enable it). A language of
  `languages` that no loaded package provides exits 3 with the name of the addon that provides it, or the install
  hint. An enabled addon that is missing or out of range exits 4 (ADD-18).
- `[files]` keys are globs relative to the root; the first matching glob wins. `<language>` alone gives the first
  kind the language declares (`c` gives `c:source`); `<language>:<kind>` names the kind (`*.inl = c:header`);
  `none` keeps the file in the project as `other` (LANG-12).
- `[rulesets]` keys are language names; values are set names of that language (bare or qualified); an unknown set
  exits 3 with the sets of the language. Every rule selector of the file is qualified (`[rule:jccs:epitech/...]`,
  `[rules] enable = jccs:linux/...`) or a code (SET-04, SET-08).
- Every key of this section is a verdict key (section 12.4).
- The commented template of a new project writes `languages =`, an empty `[addons]` and, per enabled addon, a
  commented `[addon:<name>]` block (plan 18 §7.3).

Loading is two-phase (CFG-22, plan 18 §10.1): phase 1 reads `[jccs]` and `[addons]` and builds the `AddonSet`
(`sources/addons/loader.py:load_addons`); phase 2 validates the whole file (section 7) with the sections, keys,
rule settings and selectors the addons declare. `--config`, presets and the global config follow the same order.
`--no-addons` or `JCCS_DISABLE_ADDONS=1` skip the loading: `[addon:*]` sections are then accepted without validation
and the languages of the addons are skipped with a warning (ADD-16).

### 4.12 Schema 4: suppressions (3.5.0)

25-inline-suppression.md §10.1 decides the content; this section fixes the schema (CFG-25):

| Key or section                | Default | Type                                     | Effect                                               |
|-------------------------------|---------|------------------------------------------|------------------------------------------------------|
| `[suppressions] policy`       | not set | `allow\|require-reason\|forbid`          | Which inline directives are honoured (unset: allow)  |
| `[suppressions] native`       | not set | list of native tool names, `all`, `none` | Native suppression comments honoured (unset: all)    |
| `[suppressions] unused`       | not set | `off\|info\|minor\|major`                | Severity of `jccs/unused-suppression` (unset: info)  |
| `[rule:<id>] suppressible`    | not set | bool                                     | `false`: no directive suppresses the rule            |

- `PROJECT_CONFIG_VERSION` is `4`; `CONFIG_SECTION_SCHEMAS` maps `suppressions` to `4`, so a file that declares
  `version = 3` and has the section exits 3. Preset files are at `PRESET_SCHEMA_VERSION` `3` for the same section.
- Every key of the section and `suppressible` are verdict keys (section 12.4): they are refused in the global config.
- `suppressible = true` cannot make a rule that is not suppressible suppressible.

Implemented: `sources/constants.py:SUPPRESSIONS_KEYS`, `RULE_SETTING_KEYS`, `CONFIG_SECTION_SCHEMAS`.

## 5. Discovery

1. The start directory is `--root`, or the current directory.
2. The project root is the first directory, walking up from the start, that holds a `.JCCS` directory or a `.git`
   entry; without either, the start directory (`sources/configs/project.py:find_project_root`).
3. The project config is `<root>/.JCCS/jccs.ini`; a missing file means every default applies
   (`sources/configs/project.py:load_project_config`).
4. `--config <file|dir>` replaces step 3: a directory means `<dir>/jccs.ini` or `<dir>/.JCCS/jccs.ini`
   (`sources/configs/project.py:resolve_config_argument`). The project file is then not read; the two files are never
   merged. Relative paths of that file (`rules_dir`) start from its own directory. The global config and the
   built-in defaults still apply underneath (CFG-13).
5. The global config is `$JCCS_GLOBAL_DIR/config.ini` when the variable is set and not empty (an absolute path,
   plan 13 section 2.1), else `$HOME/.JCCS-global/config.ini` (section 12). A missing file means no global layer.

Monorepos use `[override:<glob>]`; nested per-directory config files and parent config chains are not supported
(they complicate caching and provenance).

The draft chain (walk up looking for `.jccs.ini` files, stop at `inherit = false`, `.git`, the home directory or the
filesystem root, nearest file wins) is not built: one project file per root.

## 6. Precedence, merging and provenance

### 6.1 Layers

From lowest to highest (CFG-13):

1. Built-in defaults (`sources/constants.py`).
2. Global config `~/.JCCS-global/config.ini` (2.2.0, display and personal keys only, section 12).
3. Project config `.JCCS/jccs.ini`, or the file named by `--config`.
4. Flags of the command line.
5. `--override` (rule arguments).

The five layers exist. Layer 2 holds only the global keys built so far (`sources/constants.py:GLOBAL_SECTIONS`,
section 12.2): `group_by` and `explain` have no global layer (CFG-12). Environment variables `JCCS_<FLAG>` between
layers 3 and 4 are proposed (CFG-18); presets via `extends` are superseded (CFG-07).

### 6.2 Merge rules

| Value kind          | Rule                                                                               |
|---------------------|------------------------------------------------------------------------------------|
| Scalar              | Highest layer that sets it wins; an empty value does not set it                    |
| List                | `--include` and `--exclude` add globs to the keys; `--only` replaces the selection |
| `[rule:<id>]`       | Read per key; `--override` wins for one argument                                   |
| `[override:<glob>]` | Applied in file order; the last match wins for a file                              |
| Global sections     | Merged per key under the project file; never merged as a whole section             |

With `--only`, the other keys of `[rule:<id>]` (severity, arguments, checks) still apply.

### 6.3 Provenance (CFG-06)

The draft: an immutable `ResolvedConfig` recording `(layer, file, line)` for every value, used by `-V`, `rule --show`,
error messages and a `config explain` command. Built: `sources/configs/project.py:ProjectConfig` (frozen) records
the source file only; invalid values cite `<path>:<line>` since 2.1.0. With the global layer, every error MUST name
the file it comes from, so the user can tell the global file from the project file.

### 6.4 Configuration identity

The draft `ResolvedConfig.hash()` in the cache key is replaced by the plan signature of the result cache
(`sources/engine/incremental.py`, plan 09): the effective settings of the checks, not the config text. Global keys
MUST NOT enter that signature, since none of them changes the analysis. In 3.0.0 the signature MUST also hold the
values of the `[addon:<name>]` sections, `[files]` and the checked languages, since they change the analysis
(CFG-24); the global `[addons] disable` acts only through the set of loaded addons (ADD-11).

## 7. Validation

Phases, in order; the first failing phase stops the command with exit code 3:

| Phase       | Checks                                                                                                                         | State       |
|-------------|--------------------------------------------------------------------------------------------------------------------------------|-------------|
| 1 Syntax    | configparser errors (line outside a section, duplicate key or section)                                                         | implemented |
| 2 Structure | Unknown section or key, with a "Did you mean" hint (CFG-05, `_ConfigReader.check_keys`); section newer than `version` (CFG-20) | implemented |
| 3 Types     | Booleans, ints with ranges, enums, globs; `<path>:<line>:` in the message                                                      | implemented |
| 4 Semantics | Selectors resolve, rule configured twice, unknown check or argument, `min_jccs_version`, no active rule left                   | implemented |
| 5 Graph     | Preset `extends` cycles and depth (`load_preset_file`); two active rules in `conflicts_with` (`build_plan`)                    | implemented |

- A file that cannot be read, or a `--config` path without a file, exits with code 4.
- The draft "report all problems of a phase" is not built: the first problem stops the command.
- Warnings (deprecated keys, unused sections) go to stderr and never change the exit code (proposed: none exists).
- The machine-readable schema is in `sources/constants.py` (`ArgumentSpec` tuples); it generates the
  commented template (`sources/configs/project.py:render_config_template`) and the reference documentation.
- The global config MUST pass the same phases 1 to 3 against its own allowed sections and keys (section 12.2); a
  verdict key in it is an unknown key. An invalid or unreadable global file never fails a command: a warning naming
  the file goes to stderr and the global layer is ignored for that run; `doctor` reports it as an error (plan 16).
  Implemented: the recording step of `check` and `watch` warn `jccs: warning: global config ignored: <reason>` and
  use the defaults; addon loading ignores an invalid file without a warning (`sources/addons/project.py`); `doctor`
  reports `global.config` as an error. The warning does not name the file.

## 8. Flag, key and environment mapping

### 8.1 `check`

| Flag                                            | Config key                     | Layer           | Env var                                    | State         |
|-------------------------------------------------|--------------------------------|-----------------|--------------------------------------------|---------------|
| `-r`, `--root`                                  | -                              | CLI only        | `JCCS_ROOT`                                | proposed env  |
| `-c`, `--config`                                | -                              | CLI only        | -                                          | implemented   |
| `-e`, `--exclude` / `--include`                 | `exclude` / `include`          | project         | -                                          | implemented   |
| `-R`, `--only`, `--override`                    | -                              | CLI only        | -                                          | implemented   |
| `--fail-on`, `--max-errors`                     | `fail_on`, `max_errors`        | project         | `JCCS_FAIL_ON`, `JCCS_MAX_ERRORS`          | proposed env  |
| `--strict`                                      | `fail_on`, `strict_heuristics` | project         | `JCCS_STRICT`                              | proposed env  |
| `-f`, `--format`                                | `format` (proposed)            | -               | `JCCS_FORMAT`                              | proposed      |
| `-p`, `--parallel`, `--timeout`                 | `parallel`, `timeout`          | CLI only        | `JCCS_PARALLEL`, `JCCS_TIMEOUT`            | keys deferred |
| `--cache` / `--no-cache`                        | `cache`, `cache_dir`           | project         | `JCCS_CACHE`, `JCCS_NO_CACHE`              | proposed env  |
| `--baseline`                                    | `baseline` (proposed)          | -               | `JCCS_BASELINE`                            | proposed      |
| `--no-color`                                    | -                              | CLI, env        | `NO_COLOR`, `JCCS_NO_COLOR`, `FORCE_COLOR` | implemented   |
| `--ci`                                          | -                              | CLI only        | `JCCS_CI`                                  | proposed env  |
| `--explain`                                     | `explain`                      | project         | -                                          | partial       |
| `--group-by`                                    | `group_by`                     | project         | -                                          | implemented   |
| `--no-history`                                  | `history` (inverted)           | project, global | -                                          | implemented   |
| `--top`, `--since-last`                         | -                              | CLI only        | -                                          | implemented   |
| `--fix`, `--diff`, `-i`, `--interactive`        | -                              | never           | never                                      | -             |
| `--rollback`, `--no-backup`                     | -                              | never           | never                                      | -             |
| `--changed-only`, `--stdin`, `--stdin-filelist` | -                              | never           | never                                      | -             |

Flags with side effects or tied to one run (`--fix`, `--interactive`, `--rollback`, `--changed-only`, `--stdin*`)
MUST NOT have a config key or an environment variable.

### 8.2 Other commands (2.2.0)

| Flag                | Config key          | Layer           |
|---------------------|---------------------|-----------------|
| `watch --interval`  | `[watch] interval`  | project, global |
| `watch --debounce`  | `[watch] debounce`  | project, global |
| `watch --no-clear`  | `[watch] clear`     | project, global |
| `watch --notify`    | `[watch] notify`    | project, global |
| `watch --notify-on` | `[watch] notify_on` | project, global |
| `watch --on-change` | -                   | CLI only        |
| `ui --theme`        | `[ui] theme`        | global          |
| `ui --no-mouse`     | `[ui] mouse`        | global          |
| `prompt --symbols`  | `[prompt] symbols`  | global          |
| `history --limit`   | -                   | CLI only        |
| -                   | `[history] limit`   | project, global |

The `[ui]` keys are built (`sources/constants.py:UI_KEYS`); `[prompt] symbols` is not (CFG-17).

### 8.3 Environment variables

| Variable                                                      | Read by                                                   | Effect                    |
|---------------------------------------------------------------|-----------------------------------------------------------|---------------------------|
| `NO_COLOR`, `JCCS_NO_COLOR`, `FORCE_COLOR`                    | `sources/services.py:Services.color_enabled`              | Colour off or forced      |
| `JCCS_DEBUG`                                                  | `sources/application.py`                                  | Debug output              |
| `JCCS_PYPI_URL`, `JCCS_GITHUB_API_URL`, `JCCS_GITHUB_RAW_URL` | `sources/integrations/update/releases.py`                 | Update sources (tests)    |
| `JCCS_GLOBAL_DIR`                                             | `sources/insights/store.py:global_directory` (2.2.0)      | Global directory location |
| `JCCS_DISABLE_ADDONS`, `JCCS_ADDON_PATH`                      | `sources/addons/discovery.py` (3.0.0)                     | Addons loaded (plan 18)   |

The table lists the main ones; every variable JCCS reads is in `docs/reference/environment-variables.md`.

## 9. Presets (CFG-07)

The draft: presets as `.ini` files shipped in the package, layered under the project file with
`extends = preset:<name>`, versioned and pinnable (`preset:epitech@1`), changing what a preset enforces being a
breaking change (plan 12, DIST-04):

| Draft preset        | Intent                                                                                |
|---------------------|---------------------------------------------------------------------------------------|
| `epitech` (default) | Closest to the official style; inline suppression off; `fail_on = minor`              |
| `strict`            | `epitech` plus preview extras; `fail_on = info`                                       |
| `relaxed`           | Layout rules as `minor` or `info`; suppression allowed; for adoption in existing code |
| `minimal`           | Only mechanical whitespace and end-of-line rules (pairs with `--fix`)                 |

2.2.0 replaces the layering by templates: `jccs init --preset <name>` renders a preset into `.JCCS/jccs.ini`
(plan 16, SETUP-31). A preset is a `[preset]` section plus any section and key of `jccs.ini`, validated by the
same loader; it comes from a path, from `sources/configs/presets/<name>.ini` (built-in) or from
`<global directory>/presets/<name>.ini` (written by the user), and MAY build on another preset with `extends`
(plan 16 §2.5; this `extends` exists only inside presets, never in `jccs.ini`). The rendered file is then plain
project configuration; upgrading JCCS or editing the preset never changes it. `check` keeps creating `.JCCS` with
the built-in defaults when it is missing (SETUP-02).

| Preset    | Content                                                                                                          | State           |
|-----------|------------------------------------------------------------------------------------------------------------------|-----------------|
| `epitech` | `c = epitech`, `fail_on = minor`, `max_errors = 0`, `strict_heuristics = true`, TA `[limits]`, `policy = forbid` | implemented     |
| `linux`   | `c = linux`, `fail_on = minor`, `max_errors = 0`, no `[limits]`, `policy = require-reason`                       | implemented     |
| `gnu`     | `c = gnu`, `fail_on = minor`, `max_errors = 0`, no `[limits]`, `policy = require-reason`                         | implemented     |
| `strict`  | `extends = epitech`, adds preview rules (`enable = *`) and `fail_on = info`; TA `[limits]` kept                  | removed (3.0.0) |
| `relaxed` | `fail_on = major`, `max_errors = 10`, `strict_heuristics = false`, info rules disabled, no `[limits]`            | removed (3.0.0) |

`epitech`, `linux` and `gnu` are shipped (`sources/configs/presets/`); `epitech` is the default of `--preset` (plan
16, SETUP-38). Addons ship presets named `<addon>:<preset>` (plan 18). `strict` and `relaxed` shipped in 2.2.0
(SETUP-03, SETUP-04, SETUP-39) and are removed in 3.0.0: users write their own in `<global directory>/presets/`.
`minimal` is not planned.

## 10. Creating and inspecting configuration

The draft proposed a `config` subcommand (CFG-09): `init [--preset]`, `show` (resolved, with provenance), `validate`,
`explain <key|rule>`. Its parts are covered by other commands:

| Need                             | Command                                                            | State                 |
|----------------------------------|--------------------------------------------------------------------|-----------------------|
| Create the project file          | `check` (implicit, every key commented), `init --preset` (plan 16) | implemented           |
| Change rule settings             | `rule --set`, `--enable`, `--disable`, `--reset`                   | implemented           |
| Show where files are             | `jccs --paths`, `info --config-path`                               | implemented           |
| Validate                         | any command reading the file; `doctor` (plan 16)                   | implemented           |
| Explain a rule and its values    | `explain <code>` (plan 15), `rule --show`                          | implemented           |
| Show resolved values with origin | none                                                               | deferred              |
| Reset the JCCS directory         | `--clean`, `--clean-all`, `--restore`, `--clean-backups` (10.1)    | implemented           |

### 10.1 Cleaning and restoring `.JCCS` (2.2.0)

Code: `sources/configs/cleanup.py` (file operations), `sources/subcommands/clean.py` (flags, messages, confirmation),
`sources/subcommands/runner.py:dispatch`.

| Flag                             | Scope                                      | Removes                                                    | Combines with a subcommand |
|----------------------------------|--------------------------------------------|------------------------------------------------------------|----------------------------|
| `--clean`                        | Project of the cwd, or of the command's -r | `GENERATED_ENTRIES` and the result cache                   | yes, runs first            |
| `--clean-all`                    | Project of the cwd                         | The whole `.JCCS`, after a backup and a confirmation       | no (usage error, 3.0.0)    |
| `--restore <project>`            | Project of the cwd                         | Nothing: copies the latest backup into `.JCCS`             | no (usage error)           |
| `--clean-backups <project\|all>` | Global directory                           | The backups of one project, or of every project with `all` | no (usage error)           |

- `--clean` keeps `jccs.ini`, `rules/`, `.gitignore` and every unknown file. A `cache_dir` inside `.JCCS` is removed
  whole; outside it, only `cache.sqlite` and its `-wal`, `-shm`, `-journal` files go (a `cache_dir` of `.` must never
  delete the project).
- `--clean-all` copies every entry of `.JCCS` except the generated ones to
  `<global>/backups/<folder name>-<first 8 characters of the project id>/<UTC time>/`, with an `origin` file holding
  the project root, then removes `.JCCS`. It keeps `PROJECT_BACKUP_RETENTION` (5) backups per project. The question
  goes to stderr; stdin and stderr must be terminals, else exit 2. A "no" removes nothing and the subcommand does not
  run (exit 0). No global directory: exit 4, nothing removed.
- `--restore` matches a backup key exactly, else by folder name; several projects with that folder name is a usage
  error listing the keys. Saved files replace the files of the same name; other files stay. It never asks.
- `--clean-backups` selects keys like `--restore` (`all`: every key, `ALL_BACKUPS`), asks like `--clean-all` (no
  terminal: exit 2), removes `<global>/backups/<key>/` and then `backups/` when it is empty. History and global config
  are never touched.
- Before a subcommand, messages go to stderr so that stdout stays the payload (`--format json`); alone, to stdout.

INVARIANT: no flag removes anything outside `.JCCS` except the cache database files of an outside `cache_dir`.
INVARIANT: `--clean-all` never removes `.JCCS` without a written backup when there is something to save.
LIMIT:     `--clean-all` cannot run without a terminal (no `-y`: a global `-y` would clash with `-y` of `update` and
           `history`); scripts use `--clean` or remove `.JCCS` themselves.
LIMIT:     a backup is restored into the project of the cwd, not into its recorded origin; `--restore` prints a note
           when they differ.

## 11. Security

- Configuration values MUST NOT be executed. No key holds a command; `watch --on-change` is a flag only.
- `[plugins]` is superseded by addons (ADD-01). The project file MAY enable installed addons; it can never bring code:
  an addon runs only when the user installed its distribution (ADD-04). The global config can only disable addons.
- The project file of a scanned repository is untrusted in CI: it MAY select rules, thresholds and exclusions; it
  MUST NOT read outside the project or spawn processes.
- `exclude` and rule selection can weaken a gate; CI users who care pass a protected `--config` outside the
  reviewed change (plan 10).
- The global config MUST NOT weaken a gate: verdict keys are refused there (CFG-14).

## 12. Global configuration (2.2.0)

### 12.1 Location and lifecycle

- File: `config.ini` in the global directory, which is `$HOME/.JCCS-global/` or `$JCCS_GLOBAL_DIR` when that
  variable is set (tests, CI, read-only home). Plan 13 owns the directory and its other files.
- Reading the global config MUST NOT create the directory or the file. The directory is created with mode `0700` by
  the first command that writes to it (plan 13).
- The command line MUST NOT write `config.ini`; the user writes it. `doctor` validates it (plan 16). Exception:
  `jccs ui` writes it on an explicit save of the user in its global configuration editor, with a diff preview and
  a reload check (plan `ui/08-project-and-setup.md`, UIP-11); nothing else writes it.
- Reader: `sources/configs/project.py:load_global_config`, implemented with the `_open_config` and `_ConfigReader`
  of the project config (same dialect as section 3.1, same typing and unknown-key errors), into a `GlobalConfig`.
  Its callers: the recording step of `check` (`sources/subcommands/check/handler.py:_record_history`), `watch` at
  start, addon loading (global `[addons] disable`, `sources/addons/project.py`), `doctor` and `jccs ui`.

### 12.2 Allowed sections and keys

| Section     | Keys                                                              | Notes                                        |
|-------------|-------------------------------------------------------------------|----------------------------------------------|
| `[jccs]`    | `group_by`, `explain`, `history`                                  | Display and personal keys only               |
| `[watch]`   | `interval`, `debounce`, `notify`, `notify_on`, `clear`            | Same types and ranges as section 4.7         |
| `[history]` | `limit`                                                           | Same type and range as section 4.8           |
| `[ui]`      | `theme`, `mouse`, `keys`, `bell`, `symbols`, `animations`         | Global only (plan 17, `ui/01`, `ui/03`)      |
| `[prompt]`  | `symbols` (`ascii\|unicode\|nerd`, `unicode`)                     | Global only (plan 14)                        |
| `[addons]`  | `disable` (list of addon names) (3.0.0)                           | Only `disable`; `enable` is refused (CFG-23) |

Implemented: `[jccs] history`, `[history] limit`, `[watch]`, `[ui]` and `[addons] disable`
(`sources/constants.py:GLOBAL_SECTIONS`). `[jccs] group_by`, `[jccs] explain` and `[prompt]` are not built; until
they are, they make the global file invalid like any unknown key.

Every other section or key makes the global file invalid (section 7: warning, file ignored for the run): `[paths]`,
`[rules]`, `[rule:<id>]`, `[override:<glob>]`, and every other `[jccs]` key (`fail_on`, `max_errors`,
`strict_heuristics`, `include`, `exclude`, `cache`, ...). `[ui]` and `[prompt]` are global-only: in the project file
they are unknown sections (exit 3).

### 12.3 Precedence

CLI flag > project `jccs.ini` > global `config.ini` > built-in default, per key. A key the project file sets wins
over the global file even when the project sets the default value. One exception, not a precedence rule: history
recording needs both files to allow it, so a global `history = false` always disables it (section 4.1).

### 12.4 Verdict keys are project-only (CFG-14)

Keys that change the verdict (`fail_on`, `max_errors`, `strict_heuristics`, rule selection and settings, `include`,
`exclude`, `use_gitignore`, `max_file_size`, in 3.0.0 `languages`, `[addons] enable`, `[addon:<name>]`, `[files]`,
`[rulesets]`, and in 3.5.0 `[suppressions]` and `suppressible`) MUST be read from the project file or the command line
only, so that a project gives the same verdict on every machine. Plan 13 states the general rule: the exit code of
`check` never depends on the global directory, history or display flags. The global `[addons] disable` is the one
exception allowed: it can only remove addons, and a run that skips the languages of a disabled addon warns about it
and is reported with the addon `disabled` (ADD-04).

## 13. Risks

| Risk                                                      | Mitigation                                                                 |
|-----------------------------------------------------------|----------------------------------------------------------------------------|
| INI too weak for growing needs (nested data, typed lists) | Keep the dialect small; bump `[jccs] version` before adding another format |
| Two INI readers (configparser, strict) diverge            | Same `ArgumentSpec` types for both; tests on each dialect rule             |
| Unknown-key errors break users after a downgrade          | `min_jccs_version`; "Update JCCS" hint                                     |
| Preset content changes break CI                           | Presets are rendered once by `init`, never re-read                         |
| An invalid global config stops every project of the user  | Warning naming the file, global layer ignored; `doctor` reports an error   |
| A user expects `fail_on` in the global file to apply      | Warning naming the project file as the place; the global file is ignored   |

## 14. Decisions

| ID       | Topic                | Decision                                                                                                                                                    | Status                          |
|----------|----------------------|-------------------------------------------------------------------------------------------------------------------------------------------------------------|---------------------------------|
| `CFG-01` | INI implementation   | configparser (toolkit) for configs; strict reader and `IniEditor` for rule files and edits                                                                  | implemented                     |
| `CFG-02` | Names and locations  | `.JCCS/jccs.ini` (`.JCCS/.jccs.ini` before 3.2.0, renamed on load until 4.0.0), state in `.JCCS/`, root = nearest `.JCCS` or `.git`                         | implemented                     |
| `CFG-03` | Precedence chain     | Draft seven-layer chain (defaults, presets, user, project chain, env, CLI, `--override`); superseded by `CFG-13`                                            | superseded (CFG-13)             |
| `CFG-04` | List merging         | Replace by default, `key+` appends; no file layer holds lists twice today                                                                                   | deferred                        |
| `CFG-05` | Unknown keys         | Error (exit 3) with a "Did you mean" hint                                                                                                                   | implemented                     |
| `CFG-06` | Provenance           | Per value `(layer, file, line)`; built: source file, line of invalid values                                                                                 | partial                         |
| `CFG-07` | Presets              | Draft `extends = preset:<name>`, pinnable; superseded by `init --preset` templates (plan 16)                                                                | superseded (SETUP-31)           |
| `CFG-08` | Monorepo support     | `[override:<glob>]` with `enable` and `disable`; no nested config files                                                                                     | implemented                     |
| `CFG-09` | Config creation      | `config` subcommand; superseded by implicit creation, `init`, `doctor`, `explain`, `rule`                                                                   | superseded (SETUP-02, SETUP-31) |
| `CFG-10` | Empty value          | `key =` means not set                                                                                                                                       | implemented                     |
| `CFG-11` | User config          | XDG `$XDG_CONFIG_HOME/jccs/config.ini`; superseded by `CFG-12`                                                                                              | superseded (CFG-12)             |
| `CFG-12` | Global config        | `~/.JCCS-global/config.ini`, location overridden by `JCCS_GLOBAL_DIR`                                                                                       | partial                         |
| `CFG-13` | Precedence           | CLI > project > global > built-in; `--override` above CLI for rule arguments                                                                                | partial                         |
| `CFG-14` | Verdict keys         | Project-only; refused in the global config                                                                                                                  | implemented                     |
| `CFG-15` | New `[jccs]` keys    | `group_by`, `explain`, `history`; the global layer of `group_by` and `explain` is CFG-12                                                                    | implemented                     |
| `CFG-16` | New sections         | `[watch]` and `[history]` in project and global configs                                                                                                     | implemented                     |
| `CFG-17` | Global-only sections | `[ui]` (`theme`, `mouse`) and `[prompt]` (`symbols`)                                                                                                        | partial                         |
| `CFG-18` | Env vars for flags   | `JCCS_<FLAG>` between project config and CLI                                                                                                                | proposed                        |
| `CFG-19` | Clean and restore    | Global `--clean`, `--clean-all` (backup, confirmation), `--restore`, `--clean-backups` (section 10.1)                                                       | implemented                     |
| `CFG-20` | Grader limits        | `[limits]` per-severity tolerances, schema 2, verdict fails the run with `84` (section 4.6)                                                                 | implemented                     |
| `CFG-21` | Schema 3             | `PROJECT_CONFIG_VERSION = 3`: `[jccs] languages`, `[addons] enable`, `[addon:<name>]`, `[files]`, `[rulesets]`; files below schema 3 refused (section 4.11) | implemented                     |
| `CFG-22` | Two-phase loading    | Phase 1 `[jccs]` and `[addons]`, then the addon set, then phase 2 validates everything with addon declarations                                              | implemented                     |
| `CFG-23` | Global addons        | Global `[addons] disable` only; the global config never enables an addon (ADD-04); supersedes `[plugins]`                                                   | implemented                     |
| `CFG-24` | Addon keys           | Schema 3 keys are project-only verdict keys; addon settings, `[files]` and languages enter the plan signature                                               | implemented                     |
| `CFG-25` | Schema 4             | `PROJECT_CONFIG_VERSION = 4`: `[suppressions]` and `[rule:<id>] suppressible`, project-only (section 4.12, SUP-19)                                          | implemented                     |

## 15. Invariants and limits

INVARIANT: an unknown section or key exits 3 (`sources/configs/project.py:_ConfigReader.check_keys`).
INVARIANT: `key =` never overrides a default (`sources/configs/project.py:_ConfigReader.raw`).
INVARIANT: `--config` replaces the project file, never merged (`sources/configs/project.py:resolve_config_argument`).
INVARIANT: no configuration value is executed; commands come only from flags (section 11).
INVARIANT: the verdict of `check` never depends on the global config, except through `[addons] disable` (CFG-14,
           section 12.4; `GLOBAL_SECTIONS`, `JT_APPLICATION_JCCS_History:JT_history_settings` ignores a global
           `fail_on`).
INVARIANT: `rule` edits change only the lines they target (`sources/configs/editor.py:IniEditor`).
LIMIT:     errors about unknown sections name the file but not the line (configparser keeps no positions).
LIMIT:     the first configuration problem stops the command; later problems show on the next run.
LIMIT:     a literal `%` in a generated `jccs.ini` is written `%%` (configparser syntax).
LIMIT:     an invalid global config is ignored as a whole for the run (warning), not key by key.
INVARIANT: the global config is read by the reader of the project config and accepts only `GLOBAL_SECTIONS`
           (`sources/configs/project.py:load_global_config`, `JT_APPLICATION_JCCS_History:JT_history_settings`).
LIMIT:     `--paths` does not list the global directory or the global config.
LIMIT:     the `global config ignored` warning gives the reason without the path of the file.
LIMIT:     `[jccs] explain` is a project key only; the global config refuses it (plan 15, EXP-18).
LIMIT:     `[jccs] group_by` is a project key only; the global config refuses it (`Unknown key 'group_by' in [jccs].`).
INVARIANT: a section newer than the declared `version` exits 3 (`sources/configs/project.py:_build_config`,
           `JT_ENGINE_JCCS_Project:JT_project_config_errors`).
INVARIANT: the `[limits]` verdict ignores `fail_on` and `max_errors` (`sources/engine/outcome.py:judge_limits`,
           `JT_ENGINE_JCCS_Project:JT_check_project_limits`).
LIMIT:     the limits are compared with the analysed files only; a run on some paths or with `--changed-only` judges
           part of the project.
LIMIT:     a file at schema 2 is refused by a JCCS older than 2.2.0, even without `[limits]` and `[watch]`.
LIMIT:     a file at schema 3 is refused by a JCCS older than 3.0.0, even without addons.
LIMIT:     a file at schema 4 is refused by a JCCS older than 3.5.0, even without `[suppressions]`.
TODO:      global layer for `[jccs] group_by` and `explain`: `GLOBAL_JCCS_KEYS` holds `history` only (CFG-12, CFG-13).
TODO:      global `[prompt] symbols` section for `jccs prompt`; `GLOBAL_SECTIONS` has no `prompt` (CFG-17).
TODO:      per-value provenance `(layer, file, line)` for `-V` and `rule --show`; `ProjectConfig` records the source
           file only (CFG-06).
TODO:      precedence matrix tests (built-in, global, project, `--config`, CLI) in the `ENGINE` JarTest group (plan 11).
TODO:      `JCCS_<FLAG>` environment variables (CFG-18).

## 16. Open questions

1. Should `jccs.ini` content also be accepted from `pyproject.toml` or `setup.cfg`? Assumed no: Epitech C projects
   rarely have them.
2. Is `use_gitignore = true` the right default for project-scope rules that check repository contents (plan 09)?
3. Should the global config be ignored under `--ci` for reproducible logs? It never changes the verdict, but
   `group_by` and `explain` change the text output.
