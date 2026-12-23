# configs

Code:    sources/configs/, sources/configs/presets/, sources/constants.py
Plans:   devs/plans/05-configuration-system.md, devs/plans/01-core-architecture.md, devs/plans/09-performance.md,
         devs/plans/13-insights.md, devs/plans/14-watch-and-shell.md, devs/plans/15-explanations.md,
         devs/plans/16-project-setup.md, devs/plans/17-terminal-ui.md, devs/plans/ui/06-rules-and-explain.md,
         devs/plans/22-rulesets.md, devs/plans/18-addon-system.md, devs/plans/25-inline-suppression.md,
         devs/plans/32-team-adoption.md, devs/plans/35-update-notice.md, devs/plans/36-speed-and-review.md,
         devs/plans/37-hardening.md, devs/plans/38-memory.md
Checked: 2026-12-23

INI reading and editing, the project configuration (the `.JCCS` directory, `.JCCS/jccs.ini` and its schema), the
global configuration of the global directory, and the presets of `jccs init`.

## 1. Responsibility

`sources/configs/` owns these separate things:

- the strict INI dialect of rule files (`ini.py`) and the line-preserving INI editor (`editor.py`), with the
  validated write of a project config file (`editor.py:edit_config_file`);
- the project configuration (`project.py`): finding the project root, creating `.JCCS/`, reading `jccs.ini` into
  an immutable `ProjectConfig`, and reading the personal keys of `<global directory>/config.ini` into a
  `GlobalConfig`;
- the presets of `jccs init --preset` (`preset.py`, `presets/`): finding, parsing, validating and merging them, and
  rendering one into a new `jccs.ini` (`project.py:render_config_template`);
- the edits of the rule settings of `jccs.ini` (`rule_settings.py`) and the file operations on custom rules
  (`custom_rules.py`), shared by `jccs rule` and `jccs ui` (section 5.1, section 5.2);
- the file operations of `--clean`, `--restore` and the backups (`cleanup.py`, section 6.6).

The schema of both files (keys as `ArgumentSpec` tuples, sections, prefixes, defaults) is data in
`sources/constants.py`, section PROJECT AND GLOBAL CONFIGURATION, next to the other shared constants.

It does not apply the configuration: `sources/engine/plan.py:build_plan` turns a `ProjectConfig` and a `RuleCatalog`
into an active plan (rule selection, effective arguments, severities, path overrides).

| Allowed by plan 01              | Used                                                                                            |
|---------------------------------|-------------------------------------------------------------------------------------------------|
| `rules.catalog` (metadata only) | `sources/rules/arguments.py:ArgumentSpec` (key types and coercion)                              |
| `utils`                         | `sources/utils/versions.py:check_constraint`                                                    |
| `errors`                        | `sources/errors/config.py`, `environment.py`, `usage.py:ValueConversionError`                   |
| -                               | `sources/constants.py` (schema, `PROGRAM_VERSION`, `BUILTIN_RULESETS_DIRECTORY`)                |
| -                               | `sources/enums.py`                                                                              |
| -                               | `sources/insights/store.py:private_creation`, `project_id` (`cleanup.py`)                       |
| -                               | `sources/rules/catalog.py`, `definition.py`, `loader.py`, `template.py`, `payload.py:RuleState` |
| -                               | `sources/engine/examples.py:run_rule_examples` (`custom_rules.py:export_text`)                  |
| -                               | `sources/outputs/report.py:write_atomically` (`custom_rules.py`, `editor.py:edit_config_file`)  |

- MUST NOT import `cli`, `subcommands`, or rule implementations (`rules/primitives/`). `ini.py`, `project.py`,
  `preset.py` and `editor.py` (module level) import no `engine` or `outputs` module; only `custom_rules.py` and the
  function-level imports of `edit_config_file` do (section 8).
  `project.py` names `Preset` and `PresetSection` for type hints only (`TYPE_CHECKING`): `preset.py` imports
  `project.py`, not the reverse.
- Third-party: `jarbin_toolkit_config` (opens `jccs.ini`), `jarbin_toolkit_error`.

## 2. Files

| File               | Holds                                                                                                                                                                                                                                                                                                                                    |
|--------------------|------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------|
| `ini.py`           | `parse_ini` (strict reader), `IniDocument`, `IniSection`, `IniEntry`, `decode_code_line`                                                                                                                                                                                                                                                 |
| `editorconfig.py`  | `EditorconfigReader` (`properties`, `found`), `parse_editorconfig`, `glob_pattern`, `EditorconfigFile`, `EditorconfigSection`: reading of `.editorconfig` (plan 36, POLISH-04)                                                                                                                                                           |
| `editor.py`        | `IniEditor`: `set`, `get`, `remove_key`, `remove_section`, `has_section`, `sections`, `text`; `edit_config_file` (validated write of a config file), `text_digest` (SHA-256 of a config text)                                                                                                                                            |
| `project.py`       | `ProjectConfig`, `RuleSettings`, `PathOverride`, `find_project_root`, `ensure_project_directory`, `project_paths`, `load_project_config`, `load_project_config_file`, `load_config_text`, `_build_config`, `resolve_config_argument`, `render_config_template`, `default_text`, `GlobalConfig`, `load_global_config`, `history_settings` |
| `legacy.py`        | `rename_legacy_config` (renames `.JCCS/.jccs.ini` of JCCS 3.1.0 to `jccs.ini` before any load), `current_config_path`, `take_renamed_configs`. TODO: remove in 4.0.0                                                                                                                                                                     |
| `preset.py`        | `AddonPresets`, `PresetEntry`, `PresetSection`, `Preset` (`rulesets`, `addons`), `PresetListing` (`source_label`), `parse_preset_text`, `load_preset_file`, `find_preset`, `load_preset`, `available_presets`, `global_presets_directory`, `is_preset_path`, `bare_message`                                                              |
| `presets/`         | Built-in presets, one `<name>.ini` per ruleset: `epitech.ini`, `linux.ini`, `gnu.ini`                                                                                                                                                                                                                                                    |
| `cleanup.py`       | `generated_entries`, `clean_generated`, `backup_key`, `backup_project`, `remove_project_directory`, `match_backup_key`, `find_backup`, `restore_project`, `remove_backups`, `ProjectBackup`                                                                                                                                              |
| `rule_settings.py` | `rule_states`, `rule_settings_of`, `configured_values`, `section_name`, `setting_spec`, `validate_setting`, `set_setting`, `toggle_rule`, `toggle_check`, `unset_setting`, `reset_rule`, `rule_sections`, `override_selectors`, `add_override_selector`, `remove_override_selector`                                                      |
| `custom_rules.py`  | `ImportedRule`, `find_rule`, `custom_file`, `check_identifier`, `check_new_name`, `require_new`, `read_rule_file`, `rule_id_of`, `fixture_paths`, `install_rule`, `create_rule`, `duplicate_text`, `duplicate_rule`, `delete_rule`, `reset_selectors`, `reset_rule_file`, `export_text`, `export_rule`, `read_import`, `import_rule`     |

## 3. Data flow

```text
start directory
  -> configs/project.py:find_project_root          nearest directory with .JCCS/ or .git, else start
  -> configs/project.py:ensure_project_directory   creates .JCCS/, jccs.ini (template), rules/, .gitignore
  -> configs/project.py:load_project_config         no jccs.ini: ProjectConfig() defaults
       configs/project.py:_open_config               jarbin_toolkit_config Config.open -> ConfigParser
       configs/project.py:_build_config              _ConfigReader: unknown keys refused, values coerced by ArgumentSpec
  -> configs/project.py:ProjectConfig                addons=None: first phase, addon parts lenient (section 6.13)
  -> addons/project.py:load_project                  loads [addons] enable, then reads the file again, bound
  -> configs/project.py:ProjectConfig                addons_bound=True
  -> engine/plan.py:build_plan

<global directory>/config.ini                       (recording step of jccs check only)
  -> configs/project.py:load_global_config          no file: GlobalConfig() defaults
       configs/project.py:_ConfigReader              GLOBAL_SECTIONS keys only
  -> configs/project.py:history_settings            (enabled, limit)

--preset <value> (jccs init)
  -> configs/preset.py:load_preset -> find_preset   path | presets/<name>.ini | <global>/presets/<name>.ini
  -> configs/preset.py:load_preset_file             parse_preset_text, [preset] keys, load_config_text, extends
  -> configs/project.py:render_config_template(rules, preset) -> text written by init

rule file text
  -> configs/ini.py:parse_ini -> IniDocument      (used by rules/loader.py and jccs rule)
rule file or jccs.ini text
  -> configs/editor.py:IniEditor.set/remove_*      (used by jccs rule to persist changes)

jccs rule --set/--enable/--disable/--reset, jccs ui (settings writes)
  -> configs/rule_settings.py:set_setting ...      validated key change on an IniEditor
  -> configs/editor.py:edit_config_file            write_atomically, load_project_config_file, restore on error

jccs rule --create/--duplicate/--delete/--reset/--export/--import, jccs ui (Rules tab)
  -> configs/custom_rules.py:<action>              rule file text, load_rule_text, write_atomically, fixtures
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
line, indented by `LIST_VALUE_INDENT`. A new key goes after the last entry of its section; a missing section is appended
at the end. It does not validate the result: callers re-load the text before writing it.

`IniEditor.get` returns the raw value of a key (continuation lines joined by newlines) and `IniEditor.sections` the
section names in document order; the UI reads override lists through them.

`sources/configs/editor.py:edit_config_file(path, change)` is the only write path of a project config file for
settings changes (plan 17 UI-08): it reads the file, applies `change` to an `IniEditor`, writes the text with
`sources/outputs/report.py:write_atomically`, then reloads it with `load_project_config_file`. When the reload raises
a `JccsError`, the original text is written back and the error is raised again. An unreadable file raises
`ProjectEnvironmentError` (exit `4`). Callers: `sources/subcommands/rule/handler.py:_edit_config` (`jccs rule`) and
the write jobs of `sources/ui/backend/check.py`, `live.py` and `project.py`.

`sources/configs/editor.py:text_digest(text)` is the SHA-256 of a config text; `sources/ui/backend/rules.py` compares
two digests to detect a file changed outside the UI.

`custom_rules.py:duplicate_text` and `export_text` edit rule files with the editor, checked with
`sources/rules/loader.py:load_rule_text`.

### 5.1 Rule settings

`sources/configs/rule_settings.py` holds the edits of the rule settings of `jccs.ini`, moved out of
`sources/subcommands/rule/handler.py` so that `jccs ui` calls them without the command (plan ui/06). Every editing
function takes an `IniEditor` and the `ProjectConfig` the text was loaded as; none writes a file (the caller wraps it
in `edit_config_file`).

| Function                                            | Effect                                                                                |
|-----------------------------------------------------|---------------------------------------------------------------------------------------|
| `rule_states(catalog, config, active, selection)`   | Every rule of every set with its `RuleState`; `not selected` outside the selection    |
| `rule_settings_of`, `configured_values`             | The `[rule:<id>]` section of a rule, written with its ID or an alias; its raw values  |
| `section_name(config, rule)`                        | The existing section of the rule, else `rule:<id>`                                    |
| `setting_spec(rule, key)`                           | `ArgumentSpec` of an argument, a `RULE_SETTING_KEYS` key or `check.<id>.<key>`        |
| `validate_setting(rule, key, value)`                | `setting_spec`, then `ArgumentSpec.coerce`; `UsageError` (exit `2`) on failure        |
| `set_setting`, `toggle_rule`, `toggle_check`        | Validated `IniEditor.set` in the section of the rule; return the section              |
| `unset_setting(editor, config, rule, key)`          | Removes one key; the section goes when no key is left (no `jccs rule` flag)           |
| `reset_rule`, `rule_sections`                       | Every `[rule:<selector>]` section of the given selectors (`--reset`, `--delete`)      |
| `override_selectors`                                | Selectors of `enable` or `disable` in `[override:<glob>]`                             |
| `add_override_selector`, `remove_override_selector` | Adds or removes one selector; an empty key and an empty section are removed (UI only) |

- An unknown key raises `UsageError` with a close match (`difflib`) or the list of arguments; a malformed
  `check.<id>.<key>` names the checks of the rule.
- `_check_override` refuses an empty glob, a glob holding `[` or `]`, and a key other than `enable` or `disable`.
- Lists are written on one line, joined by `LIST_SEPARATOR` (`, `).

### 5.2 Custom rule files

`sources/configs/custom_rules.py` holds the file operations of `jccs rule` on custom rules (`.JCCS/rules/` or
`[paths] rules_dir`), moved out of `sources/subcommands/rule/handler.py`:

| Function          | Action                                                                                                                               |
|-------------------|--------------------------------------------------------------------------------------------------------------------------------------|
| `create_rule`     | `--create`: `render_rule_skeleton(category, name, language)` written at `custom_file(...)`, refused when it exists (`require_new`)   |
| `check_language`  | `--language`: a language of `sources/languages/registry.py:VANILLA_LANGUAGES`, else `UsageError` with a suggestion                   |
| `find_rule`       | The rule of one reference, a code or a qualified ID; a 2.x ID raises `UsageError` (exit `2`)                                         |
| `duplicate_rule`  | `--duplicate`: `duplicate_text` (same `<category>/<name>`, code `PRJ-<code>`, alias the original code)                               |
| `delete_rule`     | `--delete`: removes the custom file; a rule of a set is refused; settings are removed by `reset_rule`                                |
| `reset_selectors` | `--reset`: the selectors of the rule (`RuleDefinition.selectors`: qualified ID, code, aliases)                                       |
| `reset_rule_file` | `--reset`: a custom rule file is rendered again from the template, in the rule's language (none for `c`); `None` for a rule of a set |
| `export_rule`     | `--export`: `export_text`, the definition with the effective values of the project as defaults                                       |
| `read_import`     | `--import`: reads and loads the file into an `ImportedRule`, as `project:<category>/<name>`                                          |
| `import_rule`     | `--import`: validates the file against the catalog and `custom_prefix`, installs it with its fixtures                                |

- `check_identifier` and `check_new_name` refuse a name that is not snake_case. Since 3.0.0 a custom rule may reuse
  the `<category>/<name>` of a rule of a set: its ID is `project:<category>/<name>` (plan 22, SET-06).
- `duplicate_rule` refuses a custom rule (`already a custom rule of the project`); the copy keeps the status of the
  original. Its code is `custom_prefix` plus the original code, and the original code is its only alias; a rule
  without a code gets neither (SET-14).
- `install_rule` writes the text with `write_atomically` and copies every fixture named by the file
  (`fixture_paths`) next to it.
- `export_text` drops the examples that fail with the project values (`run_rule_examples`) and lowers a stable rule
  that loses its good or bad example to preview; each change is explained in a comment of the exported file.
- `duplicate_rule` and `import_rule` take a `load_catalog` callable, so that the catalog is loaded only once the
  arguments are valid.

## 6. Project configuration

### 6.1 Root and directory

- `sources/configs/project.py:require_root_directory` checks a `-r` / `--root` value before the search (`check` in
  `subcommands/check/handler.py`, `watch` in `subcommands/watch/handler.py`): a file raises `UsageError` (exit `2`)
  `'<path>' is a file, not a directory: give its folder with -r, or the file as a path.`, a missing path
  `ProjectEnvironmentError` (exit `4`) `Root directory '<path>' does not exist.` (plan 37, HARDEN-32).
- `sources/configs/project.py:find_project_root`: the nearest ancestor (or the start) holding `.JCCS/` or `.git`;
  otherwise the start directory itself. The search stops at the git root, so a `.JCCS/` above it is never used
  (plan 05, section 5).
- `sources/configs/project.py:ensure_project_directory` creates `.JCCS/`, `.JCCS/rules/`, `.JCCS/jccs.ini` from
  `render_config_template` and `.JCCS/.gitignore` (`PROJECT_GITIGNORE`: `cache/`, `logs/`, `fix-journal/`,
  `status`, the prompt status file of `devs/docs/sources/insights.md` §4). Existing files are never overwritten,
  except a `.gitignore` that starts with the generated header: `_upgrade_gitignore` appends the entries it misses.
  `jccs check` calls it unless `CheckOptions.create_project_directory` is false.
- `sources/configs/project.py:project_paths` lists the directories and files JCCS uses for a project (root,
  `.JCCS/`, config, custom rules, built-in rulesets (`BUILTIN_RULESETS_DIRECTORY`, `sources/rules/sets`), logs, fix
  journal, cache); `jccs --paths` and `jccs info --config-path` print it. The `cache` entry is
  `ProjectConfig.cache_directory(root)`, or the text `sources/constants.py:CACHE_DISABLED` (`disabled`) when
  `[jccs] cache = false`; it ignores `--cache` and `--no-cache`.

### 6.2 jccs.ini

Read by `sources/configs/project.py:load_project_config_file` through `jarbin_toolkit_config` (Python
`configparser` syntax, not the strict reader of section 4). Sections and keys are declared in
`sources/constants.py` (section PROJECT AND GLOBAL CONFIGURATION):

| Section             | Keys                                                                                                                                                                                                                                                                                                                                                        |
|---------------------|-------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------|
| `[jccs]`            | `JCCS_KEYS`: `version`, `min_jccs_version`, `include`, `exclude`, `max_file_size`, `use_gitignore`, `fail_on`, `max_errors`, `strict_heuristics`, `cache`, `cache_dir`, `history`, `explain`, `group_by`, `languages` (section 6.13), `baseline` (section 6.15), `editorconfig` (section 6.17), `rename_public` (section 6.18), `max_memory` (section 6.19) |
| `[paths]`           | `PATHS_KEYS`: `rules_dir`                                                                                                                                                                                                                                                                                                                                   |
| `[rules]`           | `RULES_KEYS`: `enable`, `disable` (selectors), `custom_prefix` (schema 3, `DEFAULT_CUSTOM_PREFIX`, `PRJ-`)                                                                                                                                                                                                                                                  |
| `[rulesets]`        | `RULESETS_KEYS`: one key per language of `VANILLA_LANGUAGES` (`c`, `make`), plus any addon language (section 6.13), the set name, bare or qualified (schema 3)                                                                                                                                                                                              |
| `[addons]`          | `ADDONS_KEYS`: `enable` (section 6.13)                                                                                                                                                                                                                                                                                                                      |
| `[addon:<name>]`    | Keys of the manifest `config` of the addon (section 6.13)                                                                                                                                                                                                                                                                                                   |
| `[files]`           | `FILES_SECTION`: `<glob> = <language>`, `<language>:<kind>` or `FILES_NONE` (section 6.13)                                                                                                                                                                                                                                                                  |
| `[history]`         | `HISTORY_KEYS`: `limit`                                                                                                                                                                                                                                                                                                                                     |
| `[limits]`          | `LIMITS_KEYS`: `name`, `fatal`, `major`, `minor`, `info` (schema 2, section 6.9)                                                                                                                                                                                                                                                                            |
| `[watch]`           | `WATCH_KEYS`: `interval`, `debounce`, `clear`, `notify`, `notify_on` (schema 2, section 6.10)                                                                                                                                                                                                                                                               |
| `[rule:<id>]`       | `RULE_SETTING_KEYS` (`enabled`, `severity`, `include`, `exclude`), rule arguments by name, `check.<id>.enabled`, `check.<id>.severity`                                                                                                                                                                                                                      |
| `[override:<glob>]` | `OVERRIDE_KEYS`: `enable`, `disable` for matching files                                                                                                                                                                                                                                                                                                     |

- Unknown sections and keys raise `ProjectConfigError` with a suggestion (`_ConfigReader.check_keys`).
- Typed keys are coerced by their `ArgumentSpec` (`_ConfigReader.typed`); an empty value means "not set".
- Rule arguments in `[rule:<id>]` are kept as raw strings in `RuleSettings.arguments`; they are validated against the
  rule's `ArgumentSpec` later, by `sources/engine/plan.py:_effective_arguments`.
- `min_jccs_version` is compared with `PROGRAM_VERSION` (`sources/utils/versions.py:check_constraint`); an older JCCS
  raises `ProjectConfigError`. A value that is not a version raises `ProjectConfigError` that quotes it as written:
  `Invalid min_jccs_version '<value>': expected a version such as 3.9 or 3.9.1.` (plan 37, HARDEN-39); a preset gives
  the same text as a `PresetError` (`preset.py:load_preset_file`).
- A value that its `ArgumentSpec` refuses raises `ProjectConfigError` with `path:line:` before the message:
  `_ConfigReader.line_of(section, key)` scans the file again for the last definition of the key in the section
  (`configparser` keeps no positions). An unknown key carries its line too (`_ConfigReader.check_keys`); an unknown
  section carries the path only.
- `version` accepts `1` to `PROJECT_CONFIG_VERSION` (`8` since 3.9.2) and defaults to it, so every file written by
  `render_config_template` says `version = 8`. A version below `MIN_PROJECT_CONFIG_VERSION` (`3`) is a file of JCCS
  2.x: `_build_config` refuses it before any other check, `configuration schema <n> is from JCCS 2.x; JCCS 3.0.0 and
  later need schema 3.`, with the hint `MIGRATION_GUIDE` (plan 22, SET-11). JCCS never rewrites such a file.
- `CONFIG_SECTION_SCHEMAS` maps a section to the first schema that accepts it (`limits` -> `2`, `watch` -> `2`,
  `rulesets` -> `3`); with every older schema refused, the check only matters again when a later schema adds a
  section. Sections of `ignored_sections` are not checked (the `[preset]` section of a preset).
- `[rulesets]` is read into `ProjectConfig.rulesets` (language -> set as written) and `[rules] custom_prefix` into
  `ProjectConfig.custom_prefix`; both are validated against the catalog when the plan is built
  (`sources/rules/rulesets.py`, `devs/docs/sources/rules.md`). Selectors of `[rules]`, `[override:<glob>]` and the
  names of `[rule:<id>]` sections are resolved there too: a 2.x ID raises `BareRuleIdError` (exit `3`).
- Errors: invalid content exits `3` (`ProjectConfigError`). Before the toolkit opens the file, `_open_config` reads
  one byte of it: an `OSError` raises `ProjectConfigError` `Cannot read the file: <strerror>.` (exit `3`, hint `Fix its
  permissions, or remove it.`); a `UnicodeDecodeError` of the toolkit raises `ProjectConfigError` `The file is not
  UTF-8 text (byte 0x<hh> at offset <n>).` (exit `3`). `load_project_config` raises `ProjectConfigError` (exit `3`)
  when `.JCCS/jccs.ini` exists (`os.path.lexists`) but is not a regular file: a directory, a device or a broken link
  (plan 37, HARDEN-08). Other read errors of the toolkit exit `4` (`ProjectEnvironmentError`).

### 6.3 Explicit config

`jccs check --config <path>` goes through `sources/configs/project.py:resolve_config_argument`: a file, or a
directory holding `jccs.ini` or `.JCCS/jccs.ini`. Relative paths of that config (`rules_dir`) resolve from the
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

| Section     | Keys                                                                                           |
|-------------|------------------------------------------------------------------------------------------------|
| `[jccs]`    | `GLOBAL_JCCS_KEYS`: `history`, `max_memory` (the specs of `JCCS_KEYS`, filtered; section 6.19) |
| `[history]` | `HISTORY_KEYS`: `limit`                                                                        |
| `[watch]`   | `WATCH_KEYS` (section 6.10)                                                                    |
| `[ui]`      | `UI_KEYS` (section 6.12)                                                                       |
| `[addons]`  | `GLOBAL_ADDONS_KEYS`: `disable` (section 6.13)                                                 |
| `[update]`  | `GLOBAL_UPDATE_KEYS`: `check`, `notice` (section 6.16)                                         |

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

- `generated_entries(root)` lists what `--clean` removes, without removing anything: the result cache (the cache
  directory when it is inside `.JCCS`, else only `cache.sqlite` and its SQLite side files), then `GENERATED_ENTRIES`
  (`logs`, `fix-journal`, `status`); only existing entries are listed. An invalid config falls back to
  `DEFAULT_CACHE_DIRECTORY`. The Project tab of `jccs ui` shows this list before a clean.
- `clean_generated(root)` removes each entry of `generated_entries(root)` and returns the removed ones.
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
(`sources/subcommands/check/handler.py:check_report_view`, `devs/docs/sources/subcommands.md` §4.4). It never raises a
usage error: with `--summary-only` or a silent level it has nothing to decorate. The key is not in `GLOBAL_JCCS_KEYS`,
so the global config refuses it.

`sources/configs/project.py:default_text(spec)` writes the default of an `ArgumentSpec` as it would appear in an INI
file (`""` for no value, `true`/`false`, comma-separated lists, regex patterns). It is used by the config template,
by `sources/explain/build.py:explain_rule` (argument defaults) and by `JT_RULES_JCCS_Rationales`.

### 6.8 Presets

A preset (plan 16 §2, SETUP-31) is a `jccs.ini` overlay with a `[preset]` section (`PRESET_SECTION`). Its keys are
`sources/constants.py:PRESET_KEYS`: `name`, `description`, `schema` (default `PRESET_SCHEMA_VERSION`, `2`),
`extends`, `min_jccs_version`. Every other section is any section of `jccs.ini`; keys are not listed by the preset
code.

- `parse_preset_text(text, path)` splits the file into `PresetSection`s of `PresetEntry`s, keeping each value as
  written (first line, then the continuation lines) and the full-line comments directly above a header or a key. It
  refuses a key outside a section, an indented line outside a value, a duplicate section or key (`PresetError` with
  `path:line:`). It does not type values.
- `load_preset_file(path, source, global_directory, seen)` checks `[preset]` (unknown key with a close match, typed
  values through `ArgumentSpec.coerce`, `PRESET_NAME_PATTERN`, `NO_PRESET` reserved, name equal to the file stem for
  `PresetSource.BUILTIN` and `GLOBAL`, description present, schema not above `PRESET_SCHEMA_VERSION` and not below
  `MIN_PRESET_SCHEMA_VERSION` (`2`: schema 1 is a 2.x preset, refused with `MIGRATION_GUIDE`), `min_jccs_version`
  against `PROGRAM_VERSION`), then loads the whole text with
  `load_config_text(text, path, path.parent, ignored_sections=("preset",))`; a `ConfigError` becomes a `PresetError`
  with the same line (`bare_message` drops the old `<path>:<line>: ` prefix, `sources/errors/base.py:error_message`
  gives the text). `extends` is resolved by `find_preset` from the preset directory, loaded recursively with
  `seen` (a loop or more than `PRESET_EXTENDS_DEPTH` presets raises `PresetError`) and merged by `_merge`.
- `_merge(base, child)`: base sections first; per key the child entry wins, keeping the base comments when the child
  entry has none; the child header comments win when present. `Preset.chain` lists the names, deepest base first.
- `find_preset(value, global_directory, relative_to)`: `is_preset_path` (a `/` or the `.ini` suffix) means a path
  (`PresetSource.FILE`); else `BUILTIN_PRESETS_DIRECTORY/<name>.ini`, else `<global>/presets/<name>.ini`
  (`GLOBAL_PRESETS_DIRECTORY_NAME`). `load_preset` raises `UnknownPresetError` (exit `2`) when nothing matches.
- `available_presets` loads every `*.ini` of both folders into `PresetListing`s, sorted by name per source; an
  invalid file, a bad file name, or a global file named like a built-in one is listed with its error.
  `sources/setup/project_init.py` groups them for `--list-presets` and the wizard by `Preset.rulesets` (the
  `[rulesets]` section): `<language>=<set>: <title>`, then `Default rulesets`, then `Addon <name>`, then `Invalid`.
- Addon presets (plan 18 §7.5, §11.7): the setup layer (`sources/setup/addons.py:addon_presets`) gives one
  `AddonPresets` per installed addon with a `presets` directory: the addon, the directory, `enable` (the addon then
  the addons it requires) and `settings` (the `ArgumentSpec`s of each `[addon:<name>]`), from the manifests only.
  `find_preset`, `load_preset`, `load_preset_file` and `available_presets` take them as `addons`. `<addon>:<preset>`
  (`PACKAGE_SEPARATOR`) is looked up only in the presets of that addon (`PresetSource.ADDON`); `jccs:<preset>`
  (`BUILTIN_PACKAGE`) is a vanilla name. An addon preset is named with its qualified name (the `[preset] name` stays
  the file stem) and is validated with its `enable` list added to `[addons] enable` (`_with_addons`, which keeps the
  line numbers of the file); `Preset.addons` and `Preset.addon_settings` collect the addons of the whole `extends`
  chain, so a global preset that extends `python:strict` enables `python` too. `available_presets` lists the addon
  presets after the built-in and global ones, with `PresetListing.addon` and `source_label` `addon:<name>`.

`render_config_template(rules, preset)`:

| Part                 | Without preset           | With preset                                                                                                                                        |
|----------------------|--------------------------|----------------------------------------------------------------------------------------------------------------------------------------------------|
| Header               | 5 generic comment lines  | Plus `# Preset: <name> (jccs init --preset <name>).`, `# Built on: ...` for a chain, the description as comments                                   |
| Fixed section header | `[<section>]`            | Preceded by the preset section comments                                                                                                            |
| Fixed key            | Default (`default_text`) | Preset comments, then the preset value (`_value_lines`, `LIST_VALUE_INDENT`)                                                                       |
| `[rule:<id>]`        | Commented block per rule | Preset sections written active (`_preset_section_lines`); the commented block of a rule whose selectors include `<id>` is dropped                  |
| `[override:<glob>]`  | Commented example        | Preset sections appended after the example                                                                                                         |
| `[addons] enable`    | Empty                    | The preset entries, then every name of `Preset.addons` they do not name, on one line (`_enable_entry`)                                             |
| `[addon:<name>]`     | Comment line only        | Per addon of `Preset.addon_settings`: the preset section, else a commented block (`# [addon:<name>]`, description, key = default) (`_addon_lines`) |

A preset that sets `[jccs] languages` (`_preset_languages`: the names split on commas and spaces) gets the commented
`[rule:<id>]` blocks of the rules of those languages only (plan 37, HARDEN-40); a preset without it gets every block.

Built-in presets, in `sources/configs/presets/` (`BUILTIN_PRESETS_DIRECTORY`):

| Preset    | `[rulesets]`  | Sets                                                                                                      | Test                       |
|-----------|---------------|-----------------------------------------------------------------------------------------------------------|----------------------------|
| `epitech` | `c = epitech` | `fail_on = minor`, `max_errors = 0`, `strict_heuristics = true`, empty `enable` and `disable`, `[limits]` | `JT_epitech_preset`        |
| `linux`   | `c = linux`   | `fail_on = minor`, `max_errors = 0`, empty `enable` and `disable`, no `[limits]`                          | `JT_linux_and_gnu_presets` |
| `gnu`     | `c = gnu`     | `fail_on = minor`, `max_errors = 0`, empty `enable` and `disable`, no `[limits]`                          | `JT_linux_and_gnu_presets` |

- `epitech` is the default of `init` (`sources/constants.py:DEFAULT_PRESET`, plan 16 SETUP-38). Its `[limits]` are
  `name = Epitech TA`, `fatal = 0`, `major = 0`, `minor = 3`, `info =`.
- Every ruleset ships a preset of its name (plan 22, SET-10). The 2.2.0 presets `strict` and `relaxed` are removed:
  `--preset strict` raises `UnknownPresetError` (exit `2`).
- The tests are in `JT_SETUP_JCCS_Presets` (`JT_linux_and_gnu_presets` also checks that `strict` and `relaxed` are
  gone); `JT_APPLICATION_JCCS_Migration:JT_migration_presets` covers the refusal of schema 1.

`load_config_text(text, path, directory, ignored_sections)` reads a text with `configparser.ConfigParser` and goes
through `_build_config`, the same validation as `load_project_config_file`; `path` names the source in messages and
gives line numbers when it is a file holding the text.

### 6.9 Limits

`[limits]` (plan 05 §4.6, CFG-20) holds the findings an external grader tolerates per severity. `_build_config` reads
it into `ProjectConfig.limits`, a `SeverityLimits`:

| Field    | Source                                 | Value                                                       |
|----------|----------------------------------------|-------------------------------------------------------------|
| `name`   | `[limits] name` (`LIMITS_KEYS[0]`)     | Text, `""` when not set                                     |
| `maxima` | `fatal`, `major`, `minor`, `info` keys | `SeverityLevel` -> tolerated count; a key not set is absent |

- `SeverityLimits.active` is true when `maxima` is not empty; the engine compares a run only then
  (`sources/engine/outcome.py:judge_limits`, engine.md §3.6).
- Values are `ArgumentType.INT` with `minimum=0`; a negative value raises `ProjectConfigError` with `path:line:`.
- `DEFAULT_LIMITS_NAME` (`limits`) replaces an empty name in the verdict.
- The section is project-only: `GLOBAL_SECTIONS` does not list it, so the global config refuses it as an unknown
  section (the check warns and goes on, section 6.5).

### 6.10 Watch

`[watch]` (plan 05 §4.7, plan 14 §4.1) holds the defaults of `jccs watch`. `read_watch_section(reader)` reads it, for
the project (`ProjectConfig.watch`) and the global config (`GlobalConfig.watch`), into a `WatchConfig`:

| Key         | Spec                        | Field                          | Used when not set      |
|-------------|-----------------------------|--------------------------------|------------------------|
| `interval`  | `FLOAT`, `0.1` to `10`      | `WatchConfig.interval`         | global, then `0.5`     |
| `debounce`  | `FLOAT`, `0` to `5`         | `WatchConfig.debounce`         | global, then `0.2`     |
| `clear`     | `BOOL`                      | `WatchConfig.clear`            | global, then `true`    |
| `notify`    | `BOOL`                      | `WatchConfig.notify`           | global, then `false`   |
| `notify_on` | `ENUM` of `NotifyOn` values | `WatchConfig.notify_on` (text) | global, then `change`  |

- Every spec has `default=None`, so an unset project value lets the global config decide;
  `sources/subcommands/watch/handler.py:merge_watch_settings` merges flag, project, global and default (called by
  `watch_settings` for `jccs watch` and by the live mode of `jccs ui`).
- `--on-change` has no key: a config file never names a command to run.
- `render_config_template` writes the section with every key empty and its comment, like `[limits]`.
- An invalid `[watch]` in the project config stops `watch` and every other command with exit `3`; in the global
  config it is a warning and the defaults apply.

### 6.11 Group-by key

| Key               | Spec                                  | Field                    | Default |
|-------------------|---------------------------------------|--------------------------|---------|
| `[jccs] group_by` | `ENUM`, choices of `enums.py:GroupBy` | `ProjectConfig.group_by` | `file`  |

The value is the default layout of the text report of `check` and `watch`, console and `--report text:`
(`sources/subcommands/check/handler.py:render_check_report`, `sources/outputs/registry.py:RENDERERS`;
`devs/docs/sources/subcommands.md` §4.5). `--group-by` wins over it. It never raises a usage error (K20 is for the
flag only): other formats ignore it. An invalid value is a `ProjectConfigError` (exit `3`). The key is not in
`GLOBAL_JCCS_KEYS`, so the global config refuses it. Presets can set it like any `[jccs]` key.

### 6.12 UI keys

`[ui]` (plan 05 §12.2) holds the settings of `jccs ui`, in the global config only. `load_global_config` reads every
key of `sources/constants.py:UI_KEYS` into `GlobalConfig.ui`, a `UiConfig`:

| Key          | Spec                              | Field                 | Used when not set                |
|--------------|-----------------------------------|-----------------------|----------------------------------|
| `theme`      | `STR`                             | `UiConfig.theme`      | `UI_DEFAULT_THEME` (`jccs-dark`) |
| `mouse`      | `BOOL`                            | `UiConfig.mouse`      | `true`                           |
| `keys`       | `STR`, `action:key` pairs, commas | `UiConfig.keys`       | built-in key bindings            |
| `bell`       | `BOOL`                            | `UiConfig.bell`       | `false`                          |
| `symbols`    | `ENUM` of `UI_SYMBOL_SETS`        | `UiConfig.symbols`    | `auto`                           |
| `animations` | `BOOL`                            | `UiConfig.animations` | `true`                           |

- Every spec has `default=None`: an unset key is `None` in `UiConfig`, and the UI keeps its built-in behaviour.
- `ProjectConfig` has no `[ui]` section: `_build_config` refuses it in `jccs.ini` as an unknown section.
- `sources/ui/backend/core.py` loads the global config with `load_global_config`; `sources/ui/app.py` applies the
  values (`devs/docs/sources/ui.md`).

### 6.13 Addon keys and two-phase loading

Schema 3 holds the project side of the addon system (plan 18 §7.2, `devs/docs/sources/addons.md`):

| Key or section            | Field                          | Read by                                                       |
|---------------------------|--------------------------------|---------------------------------------------------------------|
| `[jccs] languages`        | `ProjectConfig.languages`      | `_read_languages`: known languages, duplicates removed        |
| `[addons] enable`         | `ProjectConfig.addons`         | `_read_addon_requirements`: `parse_requirements`, normalised  |
| `[addon:<name>]`          | `ProjectConfig.addon_settings` | `_read_addon_settings`: typed by `AddonSet.config_keys(name)` |
| `[files]`                 | `ProjectConfig.files`          | `_read_files`: `(glob, value)` pairs, file order, case kept   |
| `[rulesets] <language>`   | `ProjectConfig.rulesets`       | `_check_ruleset_keys`, then `_read_rulesets`                  |
| global `[addons] disable` | `GlobalConfig.disabled_addons` | `load_global_config`                                          |

`load_project_config`, `load_project_config_file` and `load_config_text` take `addons`, the `AddonSet` of the run.
With `addons=None` (first phase) the addon parts are not validated against any addon: `[addon:<name>]` values stay
raw strings, and `ProjectConfig.addons_bound` is false. `sources/addons/project.py:load_project` reads the file
once, loads the addons of `[addons] enable` (`project_addons`), then reads it again with the `AddonSet` (second
phase, CFG-22): `[addon:<name>]` keys are typed by the manifest `config` specs, unknown keys refused, and languages,
kinds and rulesets are checked against the loaded packages.

At the end of the section loop of the second phase, `_validate_addon_settings` runs the settings validator of every
loaded addon (`jccs_api.Addon.validate_settings`, resolved by `AddonSet.settings_validator`, plan 18 §7.3) on its typed
values, the spec defaults when the file has no `[addon:<name>]` section; a section in `ignored_sections` is skipped.

| The validator raises           | Result                                                                                                                                            |
|--------------------------------|---------------------------------------------------------------------------------------------------------------------------------------------------|
| A `ConfigError` with `path`    | Re-raised as is                                                                                                                                   |
| A `ConfigError` without `path` | `ConfigError.locate(reader.path, line)`: the line of `error.key` in the section, else of the section header, else none; re-raised                 |
| Another `JccsError`            | Re-raised as is                                                                                                                                   |
| Any other exception (a bug)    | `InternalError` (exit 1) `internal error in addon <distribution> <version>: validate_settings raised <type>: <message>`, the `issues` URL as hint |

Leniency (`_lenient`): before the addons are bound, and when the `AddonSet` is `disabled` or has `skipped` addons
(`--no-addons`, `JCCS_DISABLE_ADDONS`, global `[addons] disable`), a language or `[rulesets]` key that matches
`IDENTIFIER_PATTERN` but no known language is kept instead of refused, and so is a `[files]` value naming an unknown
language. Otherwise `_known_languages` (`VANILLA_LANGUAGES` plus `AddonSet.addon_languages`) is the closed list, and
the message lists it.

- `[addon:<name>]` for a name that is not in `[addons] enable` raises `ProjectConfigError` with the section line,
  in both phases.
- `[addons] enable` entries are split like every `LIST` value, at commas and line breaks: a requirement with a comma
  inside (`cpp>=1.0,<2`) is split in two and its second part refused.
- The global config refuses `[addons] enable` (unknown key): enabling stays a decision of the project (ADD-04).
- `render_config_template` writes `[jccs] languages`, an empty `[addons] enable`, and commented examples of
  `[files]` and `[addon:<name>]`.

### 6.14 `[suppressions]` (plan 25)

- `project.py:_read_suppressions` reads `SUPPRESSIONS_KEYS` into `SuppressionSettings` (`policy`, `native`,
  `unused`, None when not set; an empty `native` value is not set). `native` mixing `all` or `none` with names is
  refused; tool names are checked against the loaded addons by `build_context` (exit `3`).
- The section needs schema 4 (`CONFIG_SECTION_SCHEMAS`); the template writes `PROJECT_CONFIG_VERSION`.
- `RuleSettings.suppressible` comes from `[rule:<id>] suppressible` (`RULE_SETTING_KEYS`).
- Presets: `PRESET_SCHEMA_VERSION` is 3; `PRESET_SECTION_SCHEMAS` refuses `[suppressions]` in a preset of schema 2.
  The built-in presets set it (`epitech`: `forbid`, `native = none`, `unused = off`; `linux`, `gnu`:
  `require-reason`).

### 6.15 Baseline key (plan 32)

| Key               | Type  | Field                     | Default |
|-------------------|-------|---------------------------|---------|
| `[jccs] baseline` | `STR` | `ProjectConfig.baseline`  | `""`    |

- The value is a baseline file relative to the project root; `""` means no baseline. `check` reads it in
  `sources/subcommands/check/handler.py:baseline_report` when `--baseline` is not given and `--no-baseline` is not
  set (`devs/docs/sources/subcommands.md` §4.8); a missing or invalid file is exit `3` there, not at config load.
- `PROJECT_CONFIG_VERSION` is `5` for this key; the key is not gated by a schema (it is in `[jccs]`, and
  `CONFIG_SECTION_SCHEMAS` gates sections only), so a schema `3` or `4` file may set it.
- `render_config_template` writes `baseline =` with the description of its `ArgumentSpec`.

### 6.16 Update keys (plan 35)

The `[update]` section of the global config only (`GLOBAL_SECTIONS["update"]`; `jccs.ini` refuses it as an unknown
section). No schema version: the global config has none.

| Key      | Spec                               | Field                        | Default                             |
|----------|------------------------------------|------------------------------|-------------------------------------|
| `check`  | `BOOL`                             | `GlobalConfig.update_check`  | `true`                              |
| `notice` | `ENUM` of `shell`, `output`, `off` | `GlobalConfig.update_notice` | None: the question is not asked yet |

`sources/setup/update_notice.py:save_notice_choice` writes `notice` with `editor.py:IniEditor` and loads the result
before keeping it (`devs/docs/sources/setup.md` §6.8). An invalid value invalidates the whole global file, as for the
other sections.

### 6.17 Editorconfig key and reader (plan 36)

| Key                   | Type   | Field                        | Default |
|-----------------------|--------|------------------------------|---------|
| `[jccs] editorconfig` | `BOOL` | `ProjectConfig.editorconfig` | `true`  |

- `PROJECT_CONFIG_VERSION` is `6` for this key; like `baseline`, it is not gated by a schema.
- `editorconfig.py:EditorconfigReader(root).properties(path)` walks from the folder of the file up to the project root,
  reading each `.editorconfig` once (`EDITORCONFIG_FILE_NAME`); a file with `root = true` before its first section
  stops the walk. Values are applied from the farthest file to the nearest, each file in section order, so nearer
  files and later sections win. Names and values are lower case.
- `glob_pattern` compiles the editorconfig globs: `*` (not `/`), `**`, `?`, `[...]`, `[!...]`, `{a,b}`, `{n1..n2}`
  (an alternation, or any integer for a range wider than 1000). A glob without `/` matches a file name at any depth;
  with `/`, it is relative to the folder of its file (a leading `/` is dropped).
- Lines that are neither a section nor `key = value` and comments (`#`, `;`) are ignored, as editors do; JCCS never
  writes an `.editorconfig`.

LIMIT:     the properties are read per run, not per file: an argument takes one value for every file of the rule's
           language (`devs/docs/sources/engine.md`, editorconfig arguments).

### 6.18 Rename public key (plan 37)

| Key                    | Type   | Field                         | Default |
|------------------------|--------|-------------------------------|---------|
| `[jccs] rename_public` | `BOOL` | `ProjectConfig.rename_public` | `false` |

- `PROJECT_CONFIG_VERSION` is `7` for this key (3.9.1, HARDEN-02); like `baseline`, it is not gated by a schema, so
  files of schema `3` to `6` still load.
- `sources/engine/plan.py:build_plan` copies it to `ActivePlan.rename_public`; the fix engine gives it to every fixer
  as the parameter `RENAME_PUBLIC_PARAMETER` (`rename_public`), and the rename fixers (C `RenameIdentifier` and those
  of the addons) let `--unsafe-fixes` rename public names only when it is true (`devs/docs/sources/fixers.md`).
- `render_config_template` writes `rename_public =` with the description of its `ArgumentSpec`.

### 6.19 Memory budget key (plan 38)

| Key                 | Type  | Field                                                 | Default        |
|---------------------|-------|-------------------------------------------------------|----------------|
| `[jccs] max_memory` | `STR` | `ProjectConfig.max_memory`, `GlobalConfig.max_memory` | `""`: no limit |

- `PROJECT_CONFIG_VERSION` is `8` for this key (3.9.2, MEM-07); like `rename_public`, it is not gated by a schema, so
  files of schema `3` to `7` still load. It is one of `GLOBAL_JCCS_KEYS`, so the global `config.ini` accepts it.
- `_build_config` and `load_global_config` turn the text into bytes with `project.py:_memory_budget`, which calls
  `sources/utils/sizes.py:parse_memory_size` (imported inside the function, so that `jccs info` loads no engine module):
  a size `<number>[.<fraction>]<K|M|G>` in any case, base 1024; empty or `none` gives None. A text that is not a size,
  or a size below `MAX_MEMORY_FLOOR` (256 MiB), raises `ProjectConfigError` (exit `3`) with the path only, no line:
  `Invalid max_memory: '<v>' is not a memory size (write it as 768M, 1G or 1.5G, or none).` or
  `Invalid max_memory: '<v>' is below the smallest budget, 256M.`
- `project.py:memory_budget(project, global_config, flag)` gives the budget of a run: `flag` (`--max-memory`, parsed;
  `none` gives None) when not None, else `project.max_memory`, else `global_config.max_memory`. Its caller is
  `sources/engine/api.py:run_memory_budget` (`devs/docs/sources/engine.md` §3.5.3), which loads the global config
  only when neither the flag nor the project sets a value.
- `render_config_template` writes `max_memory =` with the description of its `ArgumentSpec`.

LIMIT:     an invalid global `max_memory` stops a check with exit `3` from `run_memory_budget`, although
           `_record_history` and `jccs ui` only warn about an invalid global file (`global config ignored`).

## 7. Extension points

| To add                   | Where                                                                                                                             |
|--------------------------|-----------------------------------------------------------------------------------------------------------------------------------|
| A key of a fixed section | `ArgumentSpec` in `sources/constants.py`, field in `ProjectConfig`, read in `load_project_config_file`, used in `sources/engine/` |
| A global config key      | The spec in `sources/constants.py:GLOBAL_SECTIONS`, a field in `GlobalConfig`, read in `load_global_config`                       |
| A fixed section          | `FIXED_SECTIONS` in `sources/constants.py`                                                                                        |
| A per-check setting      | `CHECK_SETTING_KEYS` and `RuleSettings`                                                                                           |
| A rule settings edit     | A function of `sources/configs/rule_settings.py` taking an `IniEditor`, written through `editor.py:edit_config_file`              |
| A custom rule action     | A function of `sources/configs/custom_rules.py`, called by `sources/subcommands/rule/handler.py:RuleActions` and the UI backend   |
| A new schema version     | `PROJECT_CONFIG_VERSION` (the `version` bounds follow), `CONFIG_SECTION_SCHEMAS` for each section it adds                         |
| A built-in preset        | `sources/configs/presets/<name>.ini` (schema 3, with `[rulesets]` and `[suppressions]`); `JT_builtin_presets_load` loads it       |
| A ruleset key            | Comes with a language: `RULESETS_KEYS` lists the languages with built-in rulesets (`devs/docs/howto/add-rule.md` §5)              |
| An addon section key     | Declared by the addon manifest (`jccs_api.ConfigKey`); nothing to change in `configs`                                             |
| A `[preset]` key         | `PRESET_KEYS` in `sources/constants.py`, read in `load_preset_file`; bump `PRESET_SCHEMA_VERSION` when older JCCS must refuse it  |

The template of new projects follows the schema automatically (`render_config_template` iterates the specs).

## 8. Invariants and limits

INVARIANT: a `ProjectConfig` used by a run with addons is bound (`addons_bound`), read by
`addons/project.py:load_project` (`JT_ADDONS_JCCS_Config`).
INVARIANT: a bound configuration has passed the settings validator of every loaded addon, with the defaults for an
absent section (`_validate_addon_settings`, `JT_ADDONS_JCCS_Config:JT_config_addon_validation`).
LIMIT:     `[addons] enable` cannot hold a constraint with a comma (`fake>=1.0,<2`): the list reader splits it, unlike
`[rule] requires` of rule files (`devs/docs/sources/rules.md`).

INVARIANT: `ProjectConfig` and `RuleSettings` are immutable; the engine never changes a loaded config.
INVARIANT: every key written by `render_config_template` is accepted by `load_project_config_file`
(`selftest/golden/config_template`).
INVARIANT: `ensure_project_directory` never overwrites an existing file in `.JCCS/`; a generated `.gitignore` only gets
missing entries appended (`JT_project_directory_creation`).
LIMIT:     `jccs.ini` uses `configparser` syntax through `jarbin_toolkit_config`, not the strict reader planned by
plan 05 (CFG-01): `%` must be written `%%`, and only value errors carry a line (`_ConfigReader.line_of`).
HACK:      `_open_config` reads the private `_config` attribute of the toolkit `Config` object, the only way to list
sections and keys for unknown-key detection.
INVARIANT: the global config accepts only `GLOBAL_SECTIONS` keys, read by the same `_ConfigReader` as `jccs.ini`
(`JT_APPLICATION_JCCS_History:JT_history_settings`).
LIMIT:     the global config is read only by the recording step of `check`, by `run_memory_budget` of `check` (a
project without `max_memory` and no `--max-memory`), by `watch` at start and by `ui`;
`jccs --paths` and `info --config-path` do not list it.
LIMIT:     `[jccs] explain` is read from the project config only; the global config has no `explain` key (plan 05,
CFG-15).
LIMIT:     `[jccs] group_by` is read from the project config only; the global config refuses it.
LIMIT:     outside a git repository, a stray `.JCCS/` in a parent directory captures nested projects that have none.
INVARIANT: `render_config_template(rules)` without a preset gives the bytes `check` has always written
(`JT_SETUP_JCCS_Presets:JT_preset_default_rendering_unchanged`); `init` relies on it to tell an untouched file.
INVARIANT: a preset is validated by the `jccs.ini` loader, so any key `jccs.ini` accepts is accepted in a preset
(`JT_SETUP_JCCS_Presets:JT_preset_sets_any_key`).
INVARIANT: a global preset never shadows a built-in preset (`JT_SETUP_JCCS_Presets:JT_preset_listing_and_lookup`).
LIMIT:     `load_config_text` reads with a plain `configparser.ConfigParser`, not through `jarbin_toolkit_config`.
LIMIT:     after `extends`, an error found in the rendered file (`build_plan`) points to no line; line numbers point to
the base file only when the error is found while that base file is loaded.
INVARIANT: a `jccs.ini` of schema 1 or 2 is refused with exit `3` and never rewritten
(`JT_APPLICATION_JCCS_Migration:JT_migration_config_schemas`).
INVARIANT: a preset of schema 1 is refused with exit `3` (`JT_APPLICATION_JCCS_Migration:JT_migration_presets`).
INVARIANT: a section of `CONFIG_SECTION_SCHEMAS` is refused in a file whose `version` is lower than its schema
(`JT_ENGINE_JCCS_Project:JT_project_config_errors`).
LIMIT:     a file written by this version says `version = 7`; a JCCS 2.x refuses it (`version` above its maximum).
LIMIT:     a preset without a `schema` key reads as schema `2` (the default of `PRESET_KEYS`), so a 2.x preset that
never set `schema` is not refused by its schema; its 2.x rule IDs are refused instead.
INVARIANT: `clean_generated` never removes a directory outside `.JCCS`; an outside `cache_dir` loses only its database
           files.
INVARIANT: a settings write of `jccs rule` or `jccs ui` that makes `jccs.ini` invalid leaves the file as it was:
`edit_config_file` restores the original text before raising
(`JT_UI_JCCS_Rules:JT_rules_edit_config_file_restores`).
INVARIANT: `generated_entries` writes nothing; `clean_generated` removes exactly the entries it lists.
LIMIT:     a preset validated with an `[addons]` section that has no `enable` key reports errors below it one line
           too low (`_with_addons` inserts the key under the header).
LIMIT:     `edit_config_file` writes the edited text before reloading it, so another reader can see the invalid text
for the time of the reload.
LIMIT:     `configs` imports `engine` (`custom_rules.py` uses `sources/engine/examples.py:run_rule_examples`) and
`outputs` (`write_atomically`); plan 01 forbids both.
LIMIT:     `[jccs] baseline` is read from the project config only; the global config has no `baseline` key.
LIMIT:     a `jccs ui` check goes through `run_check`, so `[jccs] baseline` applies to it, and the UI has no control to
           turn it off (`--no-baseline` is a console-only row of `sources/ui/overlays/run_panel_controls.py`).
