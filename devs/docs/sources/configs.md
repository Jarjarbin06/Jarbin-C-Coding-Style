# configs

Code:    sources/configs/
Plans:   devs/plans/05-configuration-system.md, devs/plans/01-core-architecture.md, devs/plans/09-performance.md,
         devs/plans/13-insights.md
Checked: 2026-12-07

INI reading and editing, the project configuration (the `.JCCS` directory, `.JCCS/.jccs.ini` and its schema) and
the global configuration of the global directory.

## 1. Responsibility

`sources/configs/` owns two separate things:

- the strict INI dialect of rule files (`ini.py`) and the line-preserving INI editor (`editor.py`);
- the project configuration (`project.py`, `schema/project.py`): finding the project root, creating `.JCCS/`,
  reading `.jccs.ini` into an immutable `ProjectConfig`, and reading the personal keys of
  `<global directory>/config.ini` into a `GlobalConfig`.

It does not apply the configuration: `sources/engine/plan.py:build_plan` turns a `ProjectConfig` and a `RuleCatalog`
into an active plan (rule selection, effective arguments, severities, path overrides).

| Allowed by plan 01              | Used                                                                         |
|---------------------------------|------------------------------------------------------------------------------|
| `rules.catalog` (metadata only) | `sources/rules/arguments.py:ArgumentSpec` (key types and coercion)           |
| `rules.catalog` (metadata only) | `sources/rules/paths.py:BUILTIN_RULES_DIRECTORY` (`project_paths`)           |
| `utils`, `errors`               | `sources/utils/versions.py:check_constraint`, `sources/errors/exceptions.py` |
| -                               | `sources/constants.py:PROGRAM_VERSION`, `sources/enums.py`                   |

- MUST NOT import `engine`, `outputs`, `cli`, `subcommands`, or rule implementations (`rules/primitives/`).
- Third-party: `jarbin_toolkit_config` (opens `.jccs.ini`), `jarbin_toolkit_error`.

## 2. Files

| File                | Holds                                                                                                                                                                                                                                                                                                 |
|---------------------|-------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------|
| `ini.py`            | `parse_ini` (strict reader), `IniDocument`, `IniSection`, `IniEntry`, `decode_code_line`                                                                                                                                                                                                              |
| `editor.py`         | `IniEditor`: `set`, `remove_key`, `remove_section`, `has_section`, `text`                                                                                                                                                                                                                             |
| `project.py`        | `ProjectConfig`, `RuleSettings`, `PathOverride`, `find_project_root`, `ensure_project_directory`, `project_paths`, `load_project_config`, `load_project_config_file`, `resolve_config_argument`, `render_config_template`, `CACHE_DISABLED`, `GlobalConfig`, `load_global_config`, `history_settings` |
| `schema/project.py` | Keys of every `.jccs.ini` section as `ArgumentSpec` tuples, section prefixes, `DEFAULT_CACHE_DIRECTORY`, `DEFAULT_HISTORY_LIMIT`, `GLOBAL_SECTIONS`                                                                                                                                                   |

## 3. Data flow

```text
start directory
  -> configs/project.py:find_project_root          nearest directory with .JCCS/ or .git, else start
  -> configs/project.py:ensure_project_directory   creates .JCCS/, .jccs.ini (template), rules/, .gitignore
  -> configs/project.py:load_project_config         no .jccs.ini: ProjectConfig() defaults
       configs/project.py:_open_config               jarbin_toolkit_config Config.open -> ConfigParser
       configs/project.py:_ConfigReader              unknown keys refused, values coerced by ArgumentSpec
  -> configs/project.py:ProjectConfig
  -> engine/plan.py:build_plan

<global directory>/config.ini                       (recording step of jccs check only)
  -> configs/project.py:load_global_config          no file: GlobalConfig() defaults
       configs/project.py:_ConfigReader              GLOBAL_SECTIONS keys only
  -> configs/project.py:history_settings            (enabled, limit)

rule file text
  -> configs/ini.py:parse_ini -> IniDocument      (used by rules/loader.py and jccs rule)
rule file or .jccs.ini text
  -> configs/editor.py:IniEditor.set/remove_*      (used by jccs rule to persist changes)
```

## 4. Strict INI reader

`sources/configs/ini.py:parse_ini` reads the dialect of plan 05 §3 with the code-line extension of plan 03 §5.1:

- `[section]` headers, `key = value` entries, `#` and `;` comment lines; keys match
  `sources/configs/ini.py:KEY_PATTERN` (lowercase, dotted, optional trailing `+`).
- A value continues on the following indented lines (list values, one item per line).
- An indented line starting with `|` is a code line: kept byte for byte after the `|`, then unescaped by
  `decode_code_line` (`\t`, `\r`, `\s` for a space, `\\`). A value is either all code lines or all plain lines.
- Errors raise `IniSyntaxError` with file and line: duplicate section, duplicate key, key outside a section,
  indented line outside a value, invalid line, mixed code and plain lines.

The reader keeps every entry with its line numbers (`IniEntry.line`, `IniSection.line`), which the rule loader uses
in its own error messages.

## 5. INI editor

`sources/configs/editor.py:IniEditor` edits INI text by lines: only the lines of the key or section being changed are
rewritten; comments, blank lines and order of everything else stay byte for byte. Lists are written one item per
line, indented by `LIST_INDENT`. A new key goes after the last entry of its section; a missing section is appended
at the end. It does not validate the result: callers re-load the text before writing it.

Users in `sources/subcommands/rule/handler.py`:

- `_edit_config` edits `.jccs.ini` for `jccs rule --set`, `--enable`, `--disable` (key changes) and `--delete`,
  `--reset` (section removals), reloads it and restores the file when the result is invalid;
- `RuleActions.duplicate` and `RuleActions.export` edit rule files, checked with
  `sources/rules/loader.py:load_rule_text`.

## 6. Project configuration

### 6.1 Root and directory

- `sources/configs/project.py:find_project_root`: the nearest ancestor (or the start) holding `.JCCS/` or `.git`;
  otherwise the start directory itself. The search stops at the git root, so a `.JCCS/` above it is never used
  (plan 05, section 5).
- `sources/configs/project.py:ensure_project_directory` creates `.JCCS/`, `.JCCS/rules/`, `.JCCS/.jccs.ini` from
  `render_config_template` and `.JCCS/.gitignore` (`PROJECT_GITIGNORE`: `cache/`, `logs/`, `fix-journal/`,
  `status`, the prompt status file of `devs/docs/sources/insights.md` §4). Existing files are never overwritten,
  except a `.gitignore` that starts with the generated header: `_upgrade_gitignore` appends the entries it misses.
  `jccs check` calls it unless `CheckOptions.create_project_directory` is false.
- `sources/configs/project.py:project_paths` lists the directories and files JCCS uses for a project (root,
  `.JCCS/`, config, custom rules, built-in rules, logs, fix journal, cache); `jccs --paths` and
  `jccs info --config-path` print it. The `cache` entry is `ProjectConfig.cache_directory(root)`, or the text
  `CACHE_DISABLED` (`disabled`) when `[jccs] cache = false`; it ignores `--cache` and `--no-cache`.

### 6.2 .jccs.ini

Read by `sources/configs/project.py:load_project_config_file` through `jarbin_toolkit_config` (Python
`configparser` syntax, not the strict reader of section 4). Sections and keys are declared in
`sources/configs/schema/project.py`:

| Section             | Keys                                                                                                                                                                              |
|---------------------|-----------------------------------------------------------------------------------------------------------------------------------------------------------------------------------|
| `[jccs]`            | `JCCS_KEYS`: `version`, `min_jccs_version`, `include`, `exclude`, `max_file_size`, `use_gitignore`, `fail_on`, `max_errors`, `strict_heuristics`, `cache`, `cache_dir`, `history` |
| `[paths]`           | `PATHS_KEYS`: `rules_dir`                                                                                                                                                         |
| `[rules]`           | `RULES_KEYS`: `enable`, `disable` (selectors)                                                                                                                                     |
| `[history]`         | `HISTORY_KEYS`: `limit`                                                                                                                                                           |
| `[rule:<id>]`       | `RULE_SETTING_KEYS` (`enabled`, `severity`, `include`, `exclude`), rule arguments by name, `check.<id>.enabled`, `check.<id>.severity`                                            |
| `[override:<glob>]` | `OVERRIDE_KEYS`: `enable`, `disable` for matching files                                                                                                                           |

- Unknown sections and keys raise `ProjectConfigError` with a suggestion (`_ConfigReader.check_keys`).
- Typed keys are coerced by their `ArgumentSpec` (`_ConfigReader.typed`); an empty value means "not set".
- Rule arguments in `[rule:<id>]` are kept as raw strings in `RuleSettings.arguments`; they are validated against the
  rule's `ArgumentSpec` later, by `sources/engine/plan.py:_effective_arguments`.
- `min_jccs_version` is compared with `PROGRAM_VERSION` (`sources/utils/versions.py:check_constraint`); an older JCCS
  raises `ProjectConfigError`.
- A value that its `ArgumentSpec` refuses raises `ProjectConfigError` with `path:line:` before the message:
  `_ConfigReader.line_of(section, key)` scans the file again for the last definition of the key in the section
  (`configparser` keeps no positions). Other errors (unknown section or key) carry the path only.
- Errors: invalid content exits `3` (`ProjectConfigError`); an unreadable file exits `4` (`ProjectEnvironmentError`).

### 6.3 Explicit config

`jccs check --config <path>` goes through `sources/configs/project.py:resolve_config_argument`: a file, or a
directory holding `.jccs.ini` or `.JCCS/.jccs.ini`. Relative paths of that config (`rules_dir`) resolve from the
directory of the file (`ProjectConfig.custom_rules_directory`).

### 6.4 Result cache keys

| Key                | Field                     | Default                                   |
|--------------------|---------------------------|-------------------------------------------|
| `[jccs] cache`     | `ProjectConfig.cache`     | `true`                                    |
| `[jccs] cache_dir` | `ProjectConfig.cache_dir` | `DEFAULT_CACHE_DIRECTORY` (`.JCCS/cache`) |

`ProjectConfig.cache_directory(root)` returns `root / cache_dir` (an absolute `cache_dir` stays as is), whether the
cache is enabled or not. The run's directory is chosen by `sources/engine/api.py:resolve_cache_directory`, where
`--cache` and `--no-cache` win over these keys (`devs/docs/sources/engine.md` §3.8). `PROJECT_GITIGNORE` already
lists `cache/`.

### 6.5 Global config and history keys

The global config is `<global directory>/config.ini` (`sources/insights/store.py:GLOBAL_CONFIG_FILE_NAME`; the
directory is resolved by `sources/insights/store.py:global_directory`, `devs/docs/sources/insights.md` §5.1). It
holds personal settings shared by every project:

| Section     | Keys                                                                    |
|-------------|-------------------------------------------------------------------------|
| `[jccs]`    | `GLOBAL_JCCS_KEYS`: `history` (the spec of `JCCS_KEYS`, filtered)       |
| `[history]` | `HISTORY_KEYS`: `limit`                                                 |

`sources/configs/project.py:load_global_config(config_file)` returns `GlobalConfig()` (no `source`, `history` true,
no limit) when the path is `None` or the file does not exist. Otherwise it opens the file with `_open_config` and
`_ConfigReader`, the reader of the project config: a section outside `GLOBAL_SECTIONS` raises `ProjectConfigError`
naming the allowed sections, unknown keys are refused by `check_keys`, values are typed by their `ArgumentSpec`.
Verdict keys (`fail_on`, `include`...) are project-only and refused there.

History keys:

| Key               | Spec                    | Field                                                       | Default                        |
|-------------------|-------------------------|-------------------------------------------------------------|--------------------------------|
| `[jccs] history`  | `BOOL`                  | `ProjectConfig.history`, `GlobalConfig.history`             | `true`                         |
| `[history] limit` | `INT`, `10` to `100000` | `ProjectConfig.history_limit`, `GlobalConfig.history_limit` | none in the file; `500` in use |

`sources/configs/project.py:history_settings(project, global_config)` returns `(enabled, limit)`:

- `enabled` is `project.history and global_config.history`: `false` in either config stops recording, and a global
  `false` always wins.
- `limit` is the project value, else the global value, else `DEFAULT_HISTORY_LIMIT` (`500`). `[history] limit` has
  no default in the spec (`default=None`), so an unset project value lets the global config decide.

The only caller is `sources/subcommands/check/handler.py:_record_history`. An invalid global config there is a
warning (`global config ignored: <message>`) and the defaults apply; `jccs history` does not read the global config.

## 7. Extension points

| To add                   | Where                                                                                                                                          |
|--------------------------|------------------------------------------------------------------------------------------------------------------------------------------------|
| A key of a fixed section | `ArgumentSpec` in `sources/configs/schema/project.py`, field in `ProjectConfig`, read in `load_project_config_file`, used in `sources/engine/` |
| A global config key      | The spec in `GLOBAL_SECTIONS`, a field in `GlobalConfig`, read in `load_global_config`                                                         |
| A fixed section          | `FIXED_SECTIONS` in `sources/configs/schema/project.py`                                                                                        |
| A per-check setting      | `CHECK_SETTING_KEYS` and `RuleSettings`                                                                                                        |
| A new schema version     | `PROJECT_CONFIG_VERSION` and the `version` key bounds                                                                                          |

The template of new projects follows the schema automatically (`render_config_template` iterates the specs).

## 8. Invariants and limits

INVARIANT: `ProjectConfig` and `RuleSettings` are immutable; the engine never changes a loaded config.
INVARIANT: every key written by `render_config_template` is accepted by `load_project_config_file`
(`selftest/golden/config_template`).
INVARIANT: `ensure_project_directory` never overwrites an existing file in `.JCCS/`; a generated `.gitignore` only gets
missing entries appended (`JT_project_directory_creation`).
LIMIT:     `.jccs.ini` uses `configparser` syntax through `jarbin_toolkit_config`, not the strict reader planned by
plan 05 (CFG-01): `%` must be written `%%`, and only value errors carry a line (`_ConfigReader.line_of`).
HACK:      `_open_config` reads the private `_config` attribute of the toolkit `Config` object, the only way to list
sections and keys for unknown-key detection.
INVARIANT: the global config accepts only `GLOBAL_SECTIONS` keys, read by the same `_ConfigReader` as `.jccs.ini`
(`JT_APPLICATION_JCCS_History:JT_history_settings`).
LIMIT:     the global config is read only by the recording step of `check`; `jccs --paths` and `info --config-path`
do not list it.
LIMIT:     outside a git repository, a stray `.JCCS/` in a parent directory captures nested projects that have none.
