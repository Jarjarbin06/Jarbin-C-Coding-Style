# configs

Code:    sources/configs/, sources/constants.py
Plans:   devs/plans/05-configuration-system.md, devs/plans/01-core-architecture.md, devs/plans/09-performance.md,
         devs/plans/13-insights.md, devs/plans/15-explanations.md
Checked: 2026-12-07

INI reading and editing, the project configuration (the `.JCCS` directory, `.JCCS/.jccs.ini` and its schema) and
the global configuration of the global directory.

## 1. Responsibility

`sources/configs/` owns two separate things:

- the strict INI dialect of rule files (`ini.py`) and the line-preserving INI editor (`editor.py`);
- the project configuration (`project.py`): finding the project root, creating `.JCCS/`, reading `.jccs.ini` into
  an immutable `ProjectConfig`, and reading the personal keys of `<global directory>/config.ini` into a
  `GlobalConfig`.

The schema of both files (keys as `ArgumentSpec` tuples, sections, prefixes, defaults) is data in
`sources/constants.py`, section PROJECT AND GLOBAL CONFIGURATION, next to the other shared constants.

It does not apply the configuration: `sources/engine/plan.py:build_plan` turns a `ProjectConfig` and a `RuleCatalog`
into an active plan (rule selection, effective arguments, severities, path overrides).

| Allowed by plan 01              | Used                                                                          |
|---------------------------------|-------------------------------------------------------------------------------|
| `rules.catalog` (metadata only) | `sources/rules/arguments.py:ArgumentSpec` (key types and coercion)            |
| `utils`                         | `sources/utils/versions.py:check_constraint`                                  |
| `errors`                        | `sources/errors/config.py`, `environment.py`, `usage.py:ValueConversionError` |
| -                               | `sources/constants.py` (schema, `PROGRAM_VERSION`, `BUILTIN_RULES_DIRECTORY`) |
| -                               | `sources/enums.py`                                                            |

- MUST NOT import `engine`, `outputs`, `cli`, `subcommands`, or rule implementations (`rules/primitives/`).
- Third-party: `jarbin_toolkit_config` (opens `.jccs.ini`), `jarbin_toolkit_error`.

## 2. Files

| File         | Holds                                                                                                                                                                                                                                                                                               |
|--------------|-----------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------|
| `ini.py`     | `parse_ini` (strict reader), `IniDocument`, `IniSection`, `IniEntry`, `decode_code_line`                                                                                                                                                                                                            |
| `editor.py`  | `IniEditor`: `set`, `remove_key`, `remove_section`, `has_section`, `text`                                                                                                                                                                                                                           |
| `project.py` | `ProjectConfig`, `RuleSettings`, `PathOverride`, `find_project_root`, `ensure_project_directory`, `project_paths`, `load_project_config`, `load_project_config_file`, `resolve_config_argument`, `render_config_template`, `default_text`, `GlobalConfig`, `load_global_config`, `history_settings` |
| `cleanup.py` | `clean_generated`, `backup_key`, `backup_project`, `remove_project_directory`, `match_backup_key`, `find_backup`, `restore_project`, `remove_backups`, `ProjectBackup`                                                                                                                              |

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
  `sources/constants.py:CACHE_DISABLED` (`disabled`) when `[jccs] cache = false`; it ignores `--cache` and
  `--no-cache`.

### 6.2 .jccs.ini

Read by `sources/configs/project.py:load_project_config_file` through `jarbin_toolkit_config` (Python
`configparser` syntax, not the strict reader of section 4). Sections and keys are declared in
`sources/constants.py` (section PROJECT AND GLOBAL CONFIGURATION):

| Section             | Keys                                                                                                                                                                                         |
|---------------------|----------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------|
| `[jccs]`            | `JCCS_KEYS`: `version`, `min_jccs_version`, `include`, `exclude`, `max_file_size`, `use_gitignore`, `fail_on`, `max_errors`, `strict_heuristics`, `cache`, `cache_dir`, `history`, `explain` |
| `[paths]`           | `PATHS_KEYS`: `rules_dir`                                                                                                                                                                    |
| `[rules]`           | `RULES_KEYS`: `enable`, `disable` (selectors)                                                                                                                                                |
| `[history]`         | `HISTORY_KEYS`: `limit`                                                                                                                                                                      |
| `[rule:<id>]`       | `RULE_SETTING_KEYS` (`enabled`, `severity`, `include`, `exclude`), rule arguments by name, `check.<id>.enabled`, `check.<id>.severity`                                                       |
| `[override:<glob>]` | `OVERRIDE_KEYS`: `enable`, `disable` for matching files                                                                                                                                      |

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

The global config is `<global directory>/config.ini` (`sources/constants.py:GLOBAL_CONFIG_FILE_NAME`; the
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

### 6.6 Cleaning and backups

`cleanup.py` holds the file operations of `--clean`, `--clean-all`, `--restore` and `--clean-backups` (plan 05,
section 10.1); the flags, the confirmation and the messages are in `sources/subcommands/clean.py`.

- `clean_generated(root)` removes `GENERATED_ENTRIES` (`logs`, `fix-journal`, `status`) and the result cache: the
  cache directory when it is inside `.JCCS`, else only `cache.sqlite` and its SQLite side files. An invalid config
  falls back to `DEFAULT_CACHE_DIRECTORY`.
- `backup_project(root, global_directory)` copies every other entry of `.JCCS` to
  `<global>/backups/<backup_key(root)>/<UTC time>/` plus an `origin` file, under `private_creation` (0700/0600), and
  prunes to `PROJECT_BACKUP_RETENTION`. It returns None when there is nothing to save.
- `match_backup_key(global_directory, name)` matches a key, else a folder name (several: usage error); `find_backup`
  returns its latest backup and `restore_project` copies it into `.JCCS` without removing other files.
- `backup_keys_to_remove`, `count_backups` and `remove_backups` serve `--clean-backups`; `remove_backups` deletes the
  `backups` folder once it is empty, never the rest of the global directory.

### 6.7 Explain key

| Key              | Spec   | Field                   | Default |
|------------------|--------|-------------------------|---------|
| `[jccs] explain` | `BOOL` | `ProjectConfig.explain` | `false` |

`true` turns on the `check --explain` decoration for every `check` run of the project
(`sources/subcommands/check/handler.py:_view`, `devs/docs/sources/subcommands.md` §4.4). It never raises a usage
error: with `--summary-only` or a silent level it has nothing to decorate. The key is not in `GLOBAL_JCCS_KEYS`, so
the global config refuses it.

`sources/configs/project.py:default_text(spec)` writes the default of an `ArgumentSpec` as it would appear in an INI
file (`""` for no value, `true`/`false`, comma-separated lists, regex patterns). It is used by the config template,
by `sources/explain/build.py:explain_rule` (argument defaults) and by `JT_RULES_JCCS_Rationales`.

## 7. Extension points

| To add                   | Where                                                                                                                             |
|--------------------------|-----------------------------------------------------------------------------------------------------------------------------------|
| A key of a fixed section | `ArgumentSpec` in `sources/constants.py`, field in `ProjectConfig`, read in `load_project_config_file`, used in `sources/engine/` |
| A global config key      | The spec in `sources/constants.py:GLOBAL_SECTIONS`, a field in `GlobalConfig`, read in `load_global_config`                       |
| A fixed section          | `FIXED_SECTIONS` in `sources/constants.py`                                                                                        |
| A per-check setting      | `CHECK_SETTING_KEYS` and `RuleSettings`                                                                                           |
| A new schema version     | `PROJECT_CONFIG_VERSION` and the `version` key bounds                                                                             |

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
LIMIT:     `[jccs] explain` is read from the project config only; the global config has no `explain` key (plan 05,
CFG-15).
LIMIT:     outside a git repository, a stray `.JCCS/` in a parent directory captures nested projects that have none.
INVARIANT: `clean_generated` never removes a directory outside `.JCCS`; an outside `cache_dir` loses only its database
           files.
