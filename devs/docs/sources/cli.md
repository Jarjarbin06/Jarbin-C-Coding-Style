# cli

Code:    sources/cli/
Plans:   devs/plans/01-core-architecture.md, devs/plans/02-cli-specification.md, devs/plans/15-explanations.md,
         devs/plans/16-project-setup.md, devs/plans/14-watch-and-shell.md, devs/plans/22-rulesets.md,
         devs/plans/18-addon-system.md, devs/plans/32-team-adoption.md, devs/plans/34-format-and-lsp.md,
         devs/plans/38-memory.md
Checked: 2026-12-24

The declarative command-line layer: flag and command specifications, value converters, the parser, the parse
result, help and usage text, and the shell completion generator.

## 1. Responsibility

`sources/cli/` turns `argv` into a `ParsedArguments` and describes the command tree to humans and shells. It knows
nothing about what a command does.

- The command tree itself (every command and flag of JCCS) is data in `sources/constants.py:ROOT_COMMAND`, not in
  this package.
- `sources/cli/` MUST NOT import `engine`, `rules`, `analysis` or any subcommand (plan 01 module table). Today it
  imports only `sources/constants.py` (`BUILTIN_RULESETS_DIRECTORY` for completion), `sources/enums.py`,
  `sources/errors/internal.py`, `sources/errors/usage.py` and `jarbin_toolkit_error`, plus
  `sources/explain/internal.py:INTERNAL_CODES`, imported inside `completion.py:builtin_explain_codes` (section 8).
- `sources/constants.py` imports `arguments.py` and `converters.py` to build the command tree: those two modules
  MUST NOT import `sources/constants.py`.
- Dispatching a parse result to a command is `sources/subcommands/runner.py:dispatch`, not this package.

## 2. Files

| File            | Holds                                                                                                                                                                                                                                                                                 |
|-----------------|---------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------|
| `arguments.py`  | `ValueSpec`, `FlagSpec`, `CommandSpec`, `resolve_flag_name`, `validate_command_tree`                                                                                                                                                                                                  |
| `converters.py` | Value converters: `non_empty_path`, `non_empty_str`, `non_negative_int`, `positive_int`, `positive_int_or_auto`, `positive_float`, `watch_interval` (0.1 to 10), `watch_debounce` (0 to 5), `memory_size` (through `sources/utils/sizes.py:parse_memory_size`)                        |
| `parser.py`     | `ArgumentParser` (public), `_ParseSession` (one parse), `is_flag_token`                                                                                                                                                                                                               |
| `context.py`    | Parse result: `FlagValue`, `CommandArguments`, `ParsedArguments`                                                                                                                                                                                                                      |
| `help.py`       | `render_usage`, `render_help`, `command_chain`                                                                                                                                                                                                                                        |
| `completion.py` | `generate_completion` and the bash, zsh and fish generators                                                                                                                                                                                                                           |

## 3. Data flow

```text
sources/constants.py:ROOT_COMMAND (CommandSpec tree)
        |
        v
cli.parser.ArgumentParser(root)          validate_command_tree once
        |  parse(argv)
        v
cli.parser._ParseSession.run             tokens -> per-command _CommandState
        |                                 conversion via ValueSpec.convert
        |                                 _check_relations: conflicts, requires, exclusive groups
        v
cli.context.ParsedArguments              one CommandArguments per selected command + operands
        |
        v
subcommands.runner.dispatch              help / usage / global action / Command.run
```

`sources/application.py:main` is the only caller of `ArgumentParser.parse` in production; it maps every
`UsageError` raised during parsing to exit code `2`.

## 4. Specifications

### 4.1 ValueSpec, FlagSpec, CommandSpec

- `ValueSpec` names one value (`metavar`) and the callable that converts its raw text. An `Enum` class is accepted as
  converter: `ValueSpec.choices` then lists its values, used by help and completion.
- `ValueSpec.requirement_text` says what a valid value looks like, for the completion messages: the `requirement`
  field of the spec (`"number >= 0, 0 for all"`), else the text of its converter in
  `converters.py:CONVERTER_REQUIREMENTS` (`positive_int` -> `number >= 1`), else the metavar. The bounds of a converter
  and its requirement text live in the same module, so they change together.
- `FlagSpec` is pure data. The shape of its parsed value depends on `values`, `variadic` and `repeat`; the table is
  in the `FlagSpec` docstring.
- `FlagSpec.since` is the version that added the flag, empty for the flags of the first release (`2.0.0`). The
  parser, help and completion ignore it; only `scripts/generate_docs.py` reads it (the "Since" column of
  `docs/reference/flags.md` and `docs/reference/cli/`).
- `CommandSpec` owns flags, subcommands, `exclusive_groups` and `operands`. A command has operands or subcommands,
  never both.
- Every spec validates itself in `__post_init__` and raises `FlagDefinitionError` (names, duplicate flags, tokens and
  subcommands within one command, groups). `validate_command_tree` checks what crosses commands: every name used in
  `conflicts`, `requires` and `exclusive_groups` resolves from its command (`resolve_flag_name`).

### 4.2 Converters

Each converter takes the raw string and returns the value, or raises `ValueConversionError` with a reason. The
parser turns that into `InvalidFlagValueError` (flags) or `InvalidOperandError` (operands). A new converter goes in
`converters.py` and is referenced from `sources/constants.py` through a `ValueSpec`.

Memory sizes (3.9.2, plan 38 MEM-07): `parse_memory_size(text)` reads `<number>[.<fraction>]<unit>` (pattern
`MEMORY_SIZE_PATTERN`, unit `K`, `M` or `G` in any case, `MEMORY_UNITS` base 1024) and returns bytes; empty or
`MAX_MEMORY_NONE` (`none`, any case) returns None. It raises `ValueError` for a text that is not a size or a size
below `MAX_MEMORY_FLOOR` (256 MiB). Both the converter and the configuration readers use it:

- `memory_size` is the converter of `VALUE_MEMORY` (`<size>`, flag `--max-memory` of `check`, `watch`, `format` and
  `ui`): it turns the `ValueError` into `ValueConversionError` (exit `2`) and returns the text as written, `none`
  included, so `CheckOptions.max_memory` and `RunSettings.to_argv(max_memory=)` carry it unchanged. An empty value gives
  `must be a memory size such as 768M or 1G, or none`.
- `sources/configs/project.py:_memory_budget` turns it into `ProjectConfigError` (exit `3`, `configs.md` §6.19).

## 5. Parser

`ArgumentParser` validates the tree once and is stateless; each `parse` call runs a `_ParseSession`.

| Token form            | Handling                                                                           |
|-----------------------|------------------------------------------------------------------------------------|
| `--`                  | Ends options: later tokens are operands or subcommand names are no longer matched  |
| `--name` / `--name=v` | `_handle_long`; `=v` only for single-value flags                                   |
| `-abc` / `-ovalue`    | `_handle_short_cluster`: switches chain, the first flag with values takes the rest |
| other                 | `_handle_positional`: operand of the current command, else a subcommand name       |

- Flag lookup (`_ParseSession._resolve_token`) searches the deepest selected command first, then flags marked
  `inherited` of the parents (how `--no-color` works after a subcommand). The global flags marked `inherited` are
  `--no-color` and `--no-addons` (`no_addons`, plan 18 §6.1); handlers read the latter with
  `arguments.value("no_addons")` and pass it to `sources/addons/project.py:load_project` (`check`, `watch`, `rule`,
  `explain`) or to `sources/addons/loader.py:run_disabled` (`addons`).
- A token that looks like a negative number (`-1`) is a value, not a flag (`is_flag_token`).
- Variadic flags read values until the next flag, `--`, or a subcommand name.
- Unknown flags and commands raise errors with up to 2 suggestions (`difflib.get_close_matches`, cutoff 0.6), plus
  same-letter case suggestions for flags (`-v` suggests `-V`).
- `_check_relations` runs after all tokens: `conflicts` and `requires` are checked against the flags called in the
  same command or its parents.

## 6. Parse result

- `ParsedArguments.commands` holds one `CommandArguments` per selected command, root first; `path` is the chain of
  subcommand names.
- `ParsedArguments.flag(name)` searches from the deepest command to the root and returns the first called flag, else
  the deepest definition (its default). `value` and `is_called` are shortcuts.
- Handlers read their own flags with `arguments.command[<name>]` (a `FlagValue` with `value`, `is_called`, `token`)
  and inherited global flags with `arguments.value(<name>)`.
- Unknown names raise `JErrorKey`: a typo in a handler fails loudly instead of reading a default.

## 7. Help and usage

`help.py` renders text from the specs only: `render_usage` (one line, `-h`) and `render_help` (`--help`: operands,
commands, flags with their defaults, then the inherited global flags). `command_chain` maps `ParsedArguments.path`
back to specs. Both are called by `sources/subcommands/runner.py:dispatch`.

## 8. Completion

`generate_completion(root, shell, addons=NO_ADDONS)` builds scripts from the same specs:

1. `collect_commands(root, addons)` flattens the tree into `CommandCompletion` records (flags, inherited flags, value
   kinds).
2. `builtin_rule_details` reads the rules of every built-in ruleset from the files of
   `sources/constants.py:BUILTIN_RULESETS_DIRECTORY` (`_set_folders`: each `sources/rules/sets/<set>/` holding a
   `ruleset.ini`), so the rule system is not loaded.
3. `generate_bash` and `generate_zsh` embed `SHARED_PARSER`, a POSIX-ish shell function that replays the command
   line to find the current command and the kind of value expected; `generate_fish` uses fish conditions.

Descriptions:

- `FlagCompletion.hint` holds the values shown next to a flag (`_value_hint`: `<a|b|c>` for choices, else
  `<metavar>`, `...` when variadic). `CommandCompletion.subcommand_descriptions` holds the subcommand descriptions.
- `builtin_rule_details` (`set_rules(BUILTIN_PACKAGE, _set_folders())`) gives one `RuleCompletion` per rule of every
  set: the qualified ID `jccs:<set>/<category>/<name>`, the code (`[rule] code`, else `[epitech] ref`, else the
  qualified ID) and the title, read with `configparser` (no rule system load); a file that cannot be read is
  skipped. Rules are sorted by set, then by code in natural order (`C-G9` before `C-G10`), rules without a code
  last. `RuleCompletion.words` is the code and the qualified ID.
- `builtin_rule_groups` gives the group selectors `<package>:<set>/<category>` with their number of rules;
  `builtin_categories` the bare category names of every set, for `rule --create` (`KIND_CATEGORY`). Both are
  `rule_groups` / `rule_categories` of the built-in rules; the generators call these on `completion_rules(addons)`.
- `builtin_explain_codes` gives the codes of the `jccs explain` operand (metavar `code`, `KIND_CODE`): the code of
  every rule of `builtin_rule_details` with its title, then the internal codes of `INTERNAL_CODES`.
- `builtin_ruleset_rows` reads `[ruleset] language` and `title` of each `ruleset.ini`; `RULESET_FLAG_KINDS` gives
  `--ruleset` the kind `ruleset` (`KIND_RULESET`), completed with `<set>` and `<language>=<set>`.
  `ruleset_candidates` builds the words of each set for every shell: a name that several languages share (`google`
  of the python, cpp and typescript addons) is offered only as `<language>=<set>`, once per language, since
  `--ruleset google` is refused as ambiguous; zsh used to merge the rows under the bare name (plan 36, POLISH-05).
- Value kinds of rules come from the metavar (`_value_kind`): `rule` for the flags that take one rule (`rule --show`,
  `--set`... and `check -S`; `KIND_RULE`, the code and the qualified ID of every rule of every set), `selector` for
  `check -R` (`KIND_SELECTOR`, the rules plus the groups), `code` for `explain`.
- `_row_functions` writes `_jccs_flag_rows`, `_jccs_subcommand_rows`, `_jccs_category_rows`, `_jccs_rule_rows`,
  `_jccs_selector_rows`, `_jccs_code_rows` and `_jccs_ruleset_rows` for bash and zsh. Each prints rows
  `words<TAB>hint<TAB>description` (`ROW_SEPARATOR`), quoted by `_sh_quote`.
- `BASH_FRONTEND:_jccs_offer` returns the bare word when one row matches, else one line per row padded to
  `$COLUMNS - 1`, so readline lists one per line; the line starts with the matching token, so the common prefix
  never shortens the typed word.
- `ZSH_FRONTEND:_jccs_offer` adds only the first matching token, with `compadd -l -d` (one display line per flag);
  `compadd -O` applies the user's matchers. The other aliases are not added: menu selection would list hidden
  (`-n`) matches on an extra uncoloured line. Tags: `options`, `check-options`, `global-options`, `commands`,
  `categories`, `arguments`, `rules` (rules and selectors), `codes`, `rulesets`, `backups`, `presets`, `values`.
  `_jccs_default_styles` sets `format`, `group-name` (empty) and `list-colors` for the `:completion:*:*:jccs:*` context
  only when the user has none (`zstyle -s` for `format`, `zstyle -L` on the exact pattern for `list-colors`).
- fish uses `__jccs_rules`, `__jccs_selectors`, `__jccs_categories`, `__jccs_codes` and `__jccs_rulesets`, which
  print `name<TAB>description`; the operand of a command whose metavar is `code` completes with `__jccs_codes`.
- Backup names: `BACKUP_FLAG_KINDS` gives `--restore` the kind `backup` and `--clean-backups` the kind
  `backup-or-all` (their metavar, `<project>`, is generic). `BACKUP_ROWS_FUNCTION` (`_jccs_backup_rows`, bash and
  zsh) and fish `__jccs_backups` read `${JCCS_GLOBAL_DIR:-$HOME/.JCCS-global}/backups/` at completion time: one row per
  project with at least one backup, its folder name (the full key when two projects share it), described by the
  `origin` of its latest backup and its number of backups; `all` is added for `backup-or-all`. Zsh tag: `backups`.
- Theme names: `THEME_FLAG_KINDS` gives `ui --theme` the enumerated kind of `sources/constants.py:UI_THEME_NAMES`, the
  JCCS themes and the built-in themes of the pinned Textual, written into the script at generation time; the list is a
  constant so that `--completion` never imports Textual (`JT_ui_theme_names_constant` keeps it equal to
  `sources/ui/themes.py:theme_names`). `--theme` itself stays free text: the handler validates it.
- Custom rules: `_jccs_rule_rows` (and through it the selector and code rows) prints the built-in rules written at
  generation time, then calls `_jccs_custom_rule_rows` (`CUSTOM_RULE_ROWS_FUNCTION`, bash and zsh; fish
  `__jccs_custom_rules`, `FISH_CUSTOM_RULES_FUNCTION`). It reads the project only when the word being completed
  (`$current` of the front-end, `commandline -ct` in fish) starts with `project:` or with an upper-case letter that
  starts no built-in code prefix (`builtin_code_prefixes`): it finds the nearest `.JCCS/` upwards, reads
  `[paths] rules_dir` of its `jccs.ini` with a line reader, then the `[rule]` `id`, `code` and `title` of each
  `<category>/<name>.ini` whose `id` matches its place. Nothing else is read and Python never runs at `Tab` time.
- Preset names: `PRESET_FLAG_KINDS` gives `init --preset` the kind `preset` (`KIND_PRESET`). `PRESET_ROWS_FUNCTION`
  (`_jccs_preset_rows`, bash and zsh) and fish `__jccs_presets` print the built-in presets, written into the script
  at generation time by `builtin_preset_rows` (name and first description line, read with `configparser` so that
  `--completion` does not load `sources/configs/`), then the `*.ini` files of
  `${JCCS_GLOBAL_DIR:-$HOME/.JCCS-global}/presets/` read at completion time (names outside `[a-z0-9_-]` and names
  of built-in presets skipped), then `none`. Zsh tag: `presets`.
- Flag groups: `SHARED_FLAG_GROUPS` maps a command to the flags it reuses from another one (`watch` ->
  `("check", WATCH_SHARED_FLAGS)`), and the flags a subcommand inherits from the program get the group
  `GLOBAL_FLAG_GROUP` (`global`); `collect_commands` sets `FlagCompletion.group` for them, and `_ordered_groups` puts
  `global` last. The program's own flags have no group. The scripts get
  `_jccs_flag_groups <command>` (the groups of a command) and `_jccs_flag_rows <command> [<group>]` (`<command>:` for
  the ungrouped flags, `<command>:<group>` for a group, every flag without a second argument). The zsh front-end offers
  the ungrouped flags under the tag `options` (`-- options --`), then each group under `<group>-options`
  (`-- check options --`, then `-- global options --`); bash and fish keep one list.
- Addons (plan 18 §11.9): `CompletionAddons` (`addons`: name, version, summary; `languages`; `presets`: qualified
  name and summary) is built by `sources/setup/addons.py:completion_addons(services)` from the manifests and the
  preset files only, and passed by `--completion` (`sources/subcommands/runner.py`), `doctor` (`shell.completion.*`
  and its repair `sources/setup/repairs.py:regenerate_completion`) and `init --install-completion`. With addons,
  `_addon_kinds` gives `addons --show` (`ADDON_NAME_FLAGS`) and the `addons` operand the enumerated kind of the addon
  names, and `--language` the vanilla then the addon languages; the addon presets follow the built-in ones in
  `_jccs_preset_rows` and `__jccs_presets`; the fish script completes an enumerated operand; every script gets the
  line `# Addons: <name> <version>, ...` (`ADDONS_HEADER`, `CompletionAddons.header`) after its header comments.
  `CompletionAddons.rules` (`set_rules(<addon>, ruleset_folders(manifest))`), `rulesets` (`ruleset_rows`) and
  `code_prefixes` (`code_prefixes`) come from the `rulesets` data directory of each manifest
  (`sources/setup/addons.py:ruleset_folders`), read with `configparser`: no frontend, primitive or fixer is
  imported. `completion_rules(addons)` appends the addon rules after the built-in ones; an addon code already
  offered becomes its qualified ID. The rule, selector and code rows, the categories, the groups and the rulesets of
  the three scripts use these lists; the addon code prefixes join `__BUILTIN_PREFIXES__` of the custom-rule
  function. `NO_ADDONS` writes none of this, so a vanilla script is byte-identical to the script before the addon
  system (`JT_completion_addon_rules`).
- Shell commands: a `ValueSpec` whose metavar is `command` (`watch --on-change`) gets the kind `command`
  (`KIND_COMMAND`, `_value_kind`). The shell completes its own command names: bash `compgen -c` (sorted, unique),
  zsh `_cmdstring`, fish `__fish_complete_command`. Nothing is written into the script at generation time.

- Free values: `_free_values` (in `collect_commands`) gives every value still `text` the kind
  `values:<command>.<flag>` (`KIND_VALUES_PREFIX`; `.<index>` after the first value, `rule.create.1`), and
  `FlagCompletion.requirements` holds `ValueSpec.requirement_text` of each value. `value_groups` groups the IDs that
  share requirement, source and suggestions; `_jccs_values <id> message|rows` (bash and zsh) calls
  `_jccs_value_rows` (`VALUE_ROWS_FUNCTION`) and fish `__jccs_values <id>` prints the rows. The rows are the fixed
  suggestions written at generation time (`value_suggestions`: `VALUE_SUGGESTIONS`, the test groups of
  `test --filter`, the addon test groups of `addons --filter`), then the candidates of the source of the ID
  (`VALUE_SOURCES`), read at completion time with shell commands only (never python or jccs):

  | Source    | Flags                                                   | Candidates                                                            |
  |-----------|---------------------------------------------------------|-----------------------------------------------------------------------|
  | `cpus`    | `check`/`watch --parallel`                              | `auto`, then 1 to `nproc` (else `getconf _NPROCESSORS_ONLN`, else 1)  |
  | `journal` | `check --rollback`                                      | Fix journals of the nearest `.JCCS/` upwards, newest first            |
  | `git-ref` | `check`/`watch --changed-only`, `check --changed-lines` | `git for-each-ref` branches, then tags                                |
  | `today`   | `history --since`                                       | `date +%F`                                                            |
  | `release` | `update --pin`                                          | Stable versions of the release source, newest first (network, cached) |

  Zsh shows the requirement as the header of the candidates (`_jccs_offer values "<requirement>"`), or with
  `_message` when no candidate matches (`--max-errors`: `-- number >= 0 --`); the `cpus` requirement adds the CPU
  count. Bash offers the candidates and nothing for a message-only value. Fish appends ` [<requirement>]` to the
  description of the flag.
- `test --filter` offers `selftest`, `selftest/<group>` (`SELFTEST_FILTER_GROUPS`) and, when the installation has
  `tests/__main__.py` and `jarbin_toolkit_jartest`, `jartest` and `jartest/<GROUP>` (`jartest_groups`, from the file
  names of `tests/JT/`, nothing imported). The group prefixes are offered without glob characters: `matches`
  selects every test below a prefix, and a `*` would need quoting on the command line.
- Rule arguments: `RULE_ARGUMENT_FLAG_KINDS` gives `check -S` and `rule --set` the kinds `rule`, `rule-argument`,
  `rule-value`. `set_rules` reads the `[argument:<name>]` sections of each rule file (`rule_arguments`) into
  `RuleCompletion.arguments` (`ArgumentCompletion`: name, offered values, requirement from
  `argument_requirement`: type, `min`/`max`, choices; not compared, so `RuleCompletion` equality is unchanged).
  `rule_argument_groups` writes `_jccs_rule_arguments <rule>` (bash, zsh) and fish `__jccs_rule_argument_data`: one
  `case` branch per distinct argument list, rows `name<TAB><choices><TAB>requirement`. The parser keeps the two words
  before the cursor (`_jccs_before2`, `_jccs_before`); `_jccs_rule_value` offers the choices of an enum or bool
  argument, else returns its requirement (`max_lines: integer >= 1`). Fish matches the second and third values with
  `__jccs_after <distance> <tokens>`, and the path operand of `check` is not offered there. Custom rules have no
  embedded arguments. `CATEGORY_FLAG_KINDS` gives `rule --category` the kind `category`.

Every word written into a script passes `_safe` (`SAFE_WORD_PATTERN`, `[A-Za-z0-9_.+/:=-]+`: `/` and `:` for the
qualified rule IDs and `jccs/` codes, `=` for `<language>=<set>`) or a shell quoting function; anything else is
dropped. Value kinds:

| Kind                      | Completed with                                            | Set by                                |
|---------------------------|-----------------------------------------------------------|---------------------------------------|
| `path`, `dir`             | Files, directories                                        | Metavar (`_value_kind`)               |
| `category`                | Rule categories                                           | Metavar, `CATEGORY_FLAG_KINDS`        |
| `rule`, `selector`        | Rule codes and IDs (and groups), custom rules at Tab time | Metavar                               |
| `code`                    | Rules and internal codes (`explain`)                      | Metavar                               |
| `ruleset`                 | `<set>`, `<language>=<set>`                               | `RULESET_FLAG_KINDS`                  |
| `command`                 | Shell command names                                       | Metavar                               |
| `backup`, `backup-or-all` | Projects saved by `--clean-all` (and `all`)               | `BACKUP_FLAG_KINDS`                   |
| `preset`                  | Built-in, addon and global presets, `none`                | `PRESET_FLAG_KINDS`                   |
| `enum:a\|b`               | Fixed choices                                             | Choices, theme, language, addon names |
| `rule-argument`           | Argument names of the rule typed before                   | `RULE_ARGUMENT_FLAG_KINDS`            |
| `rule-value`              | Choices of an enum or bool argument, else its requirement | `RULE_ARGUMENT_FLAG_KINDS`            |
| `values:<id>`             | Suggestions and source candidates, with the requirement   | `_free_values` (every other value)    |
| `text`                    | Nothing (zsh: `-- value --`); no flag uses it any more    | `_value_kind` fallback                |

The zsh script never calls `emulate`: compsys runs `_jccs` with its own options (`_comp_options`, `nullglob`
among them), and `_files` breaks without them (`no matches found: *:globbed-files`). When the script is autoloaded
from `$fpath`, its top level is the body of `_jccs`, so a top-level `emulate` would reset them too.

## 9. Extension points

| Change                     | Where                                                                         |
|----------------------------|-------------------------------------------------------------------------------|
| New flag or command        | `sources/constants.py` only; parser, help and completion follow               |
| New value type             | A converter in `converters.py`, or an `Enum` in `sources/enums.py`            |
| New relation between flags | `conflicts`, `requires` on `FlagSpec`, or `exclusive_groups` on `CommandSpec` |

See `devs/docs/howto/add-flag.md`.

## 10. Invariants and limits

INVARIANT: an invalid command tree fails at `ArgumentParser.__init__`, before any argument is read
(`validate_command_tree`; tested by `JT_JCCS_Constants`).
INVARIANT: help, usage and completion are generated from the same specs as the parser; they cannot disagree.
INVARIANT: completion scripts contain only words matching `SAFE_WORD_PATTERN` or quoted by `_sh_quote` /
`_fish_quote`.
LIMIT:     a variadic flag swallows following operands (`check -e lib/** src/` reads `src/` as an exclude glob); put
operands before it or use `--`.
INVARIANT: the zsh front-end never declares a local named `words`, `PREFIX` or another compsys special parameter.
INVARIANT: the zsh script keeps the caller's options: no `emulate`, only `setopt localoptions` inside functions
(`JT_completion_zsh_compsys` runs it in a real compsys through `zsh/zpty`).
LIMIT:     the codes and qualified IDs embedded are those of the built-in rulesets and of the installed addons; the
           custom rules of a project are read when Tab is pressed (`CUSTOM_RULE_ROWS_FUNCTION`).
LIMIT:     `builtin_explain_codes` imports `sources/explain/internal.py`, which loads `sources/rules/definition.py`
through `sources/explain/model.py`, when a completion script is generated (plan 01 forbids `cli` -> `rules`).
LIMIT:     backup folder names with blanks are not offered (rows are split on blanks); `--restore` still accepts
           them typed in quotes.
LIMIT:     `update --pin` is the only completion that uses the network. `release_method` picks the release source
           of `jccs update` at generation time (git checkout: `timeout 2 git ls-remote` of its root, embedded in
           the script; `build_info.json` source `github-release` or `archive`: GitHub releases; else PyPI); `RELEASE_ROWS_FUNCTION`
           and `FISH_RELEASE_FUNCTIONS` download with curl or wget (2 s), extract `x.y.z` with grep and sed (a
           GitHub release flagged pre-release with a plain `x.y.z` tag is offered; `GITHUB_TOKEN` is not sent),
           cache the list 10 minutes and a failure 1 minute in `${XDG_CACHE_HOME:-~/.cache}/jccs/releases-<source>`.
LIMIT:     the arguments of `-S <rule>` are embedded for the built-in and addon rules only; a custom rule offers none.
INVARIANT: completion at Tab time runs shell builtins and small commands only (`nproc`, `getconf`, `git`, `date`,
           `find`, `curl` or `wget`), never python or jccs (`JT_completion_values`, `JT_completion_release_versions`).
INVARIANT: a script generated without addon is byte-identical to the vanilla script, and completion data of an addon
           is read without importing its frontend, primitives or fixers (`JT_completion_addon_rules`).
