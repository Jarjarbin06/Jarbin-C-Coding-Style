# 16: Project setup

Code:    sources/setup/, sources/configs/preset.py, sources/configs/presets/, sources/subcommands/{init,doctor}/
Plans:   02-cli-specification.md, 05-configuration-system.md, 10-integrations.md, 12-distribution-and-maintenance.md,
         18-addon-system.md, 21-extension-registries.md, 29-doctor-coverage.md
Checked: 2026-12-17
Status:  implemented
Version: 2.2.0
Prefix:  SETUP-

How a project is set up with `jccs init` (presets, hooks, completion) and how an installation is diagnosed and
repaired with `jccs doctor`. `doctor` is implemented (section 4, with the deviations of SETUP-23 to SETUP-28; plan 29
extends its checks and repairs in 3.6.0); `init` and the preset format are implemented (sections 2 and 3, SETUP-29 to
SETUP-37); the built-in presets are `epitech` (the default of `init`, SETUP-38), `linux` and `gnu` since 3.0.0
(SETUP-42); `strict` and `relaxed` shipped in 2.2.0 and were removed in 3.0.0.

## 1. Purpose and scope

Today `jccs check` creates `.JCCS/` silently with a configuration that holds every default. Users then edit it by
hand, write their git hook from the documentation, and find broken shell completion files by accident (the zsh
script of 2.1.0 and earlier fails on file names). This plan decides:

- the preset format, where presets are found and how one is rendered into `.JCCS/jccs.ini` (`.JCCS/.jccs.ini` before
  3.2.0);
- `jccs init`: wizard, flags, hooks, completion install, `.gitignore`, dry run and backups;
- `jccs doctor`: the check catalogue, output, JSON, repairs and network use.

Out of scope:

- the configuration keys themselves (plan 05), the prompt snippets (plan 14), the hooks shipped in
  `.pre-commit-hooks.yaml` (plan 10), the update mechanism (plan 12);
- editing shell rc files: neither `init` nor `doctor` ever does it (SETUP-12, SETUP-17, SETUP-35).

## 2. Presets

### 2.1 Format

A preset is an overlay of `.JCCS/jccs.ini`, not a full configuration file: a `[preset]` section that describes it,
then any section and key of `jccs.ini` (SETUP-31; preset format `1` in 2.2.0, `2` since 3.0.0, `3` since 3.5.0). It
uses the `jccs.ini` dialect: `key = value` or `key: value`, values continued on indented lines, full-line comments
starting with `#` or `;`.

```ini
[preset]
name = team
description = Rules of the team: school settings, shorter functions, no rule on the tests.
schema = 3
extends = school
min_jccs_version = 2.2.0

[jccs]
# Comments directly above a section or a key are copied with it.
fail_on = major

[rule:C-F4]
max_lines = 25

[override:tests/**]
disable = functions
```

| `[preset]` key     | Type                  | Required | Effect                                                                                                                  |
|--------------------|-----------------------|----------|-------------------------------------------------------------------------------------------------------------------------|
| `name`             | `PRESET_NAME_PATTERN` | yes      | Name of `--preset <name>`; equals the file name for built-in and global presets; `none` reserved                        |
| `description`      | text, several lines   | yes      | First line shown by `--list-presets` and the wizard; every line written in the rendered header                          |
| `schema`           | integer               | no       | Preset format version (`PRESET_SCHEMA_VERSION`, 3); a newer one or one below `MIN_PRESET_SCHEMA_VERSION` (2) is refused |
| `extends`          | name or path          | no       | Base preset applied first (section 2.5)                                                                                 |
| `min_jccs_version` | version               | no       | An older JCCS refuses the preset                                                                                        |

| Other section                                                                       | Content                                                                     |
|-------------------------------------------------------------------------------------|-----------------------------------------------------------------------------|
| `[jccs]`, `[paths]`, `[rules]`, `[history]`                                         | Any key of the section (plan 05)                                            |
| `[rulesets]`, `[limits]`, `[suppressions]`, `[files]`, `[addons]`, `[addon:<name>]` | Any key of the section (plan 05)                                            |
| `[rule:<id>]`                                                                       | Universal keys, `check.<id>.enabled`, `check.<id>.severity`, rule arguments |
| `[override:<glob>]`                                                                 | `enable`, `disable`                                                         |

- Keys are not whitelisted: any present or future `jccs.ini` key works in a preset, because the preset text goes
  through the same loader (`sources/configs/project.py:load_config_text`, `ignored_sections=("preset",)`).
- `sources/configs/preset.py:parse_preset_text` keeps each value as written and the comment lines directly above a
  section header or a key; a line outside a section, a stray indented line, a duplicate section or key is refused.
- Validation, in order: the `[preset]` keys (`PRESET_KEYS`, unknown key with a close match, typed values, name rules,
  schema, `min_jccs_version`); the `jccs.ini` loader on the whole text (unknown section or key, typed values,
  `path:line:` messages); each base of `extends`; then `init` binds the rendered configuration with
  `sources/engine/plan.py:build_plan` (unknown rule, selector, argument or check) before anything is written
  (SETUP-36). Every refusal is a `PresetError`, exit `3`.

### 2.2 Content

`sources/configs/presets/` holds `epitech.ini` (the default of `--preset`, SETUP-38), `linux.ini` and `gnu.ini`, one
preset per C ruleset since 3.0.0 (SETUP-42, plan 22 §6). `strict.ini` and `relaxed.ini` shipped in 2.2.0 (SETUP-03,
SETUP-04, SETUP-39) and were removed in 3.0.0; their 2.2.0 content is kept below as the record of those decisions.
A preset MAY set any key of `jccs.ini`.

`sources/configs/presets/epitech.ini` (shipped):

```ini
[preset]
name = epitech
description = The Epitech C coding style, strict, with the rejection limits of the Epitech automated tests (TA).
    Every stable rule and heuristic check; any minor, major or fatal finding fails the run, info findings never
    do. [limits] says when the TA would reject the project: 1 fatal, 1 major or more than 3 minor findings.
schema = 3

# Ruleset of the C files: the Epitech C Coding Style.
[rulesets]
c = epitech

[jccs]
# Findings of severity minor and above fail the run; info findings are shown with --min-severity info, never counted.
fail_on = minor
# No failing finding is tolerated.
max_errors = 0
# Heuristic checks count as findings too: the project is checked as strictly as JCCS can.
strict_heuristics = true

[rules]
# Every stable rule: none is added, none is removed.
enable =
disable =

# Findings tolerated by the Epitech automated tests (TA) before the project is rejected. The coding style document
# only says that one fatal finding rejects the project; the major and minor limits are the thresholds of the TA.
[limits]
name = Epitech TA
# One fatal finding rejects the project.
fatal = 0
# One major finding rejects the project.
major = 0
# Up to 3 minor findings are accepted; a fourth rejects the project.
minor = 3
# Info findings are never limited.
info =

# Inline suppression directives (plan 25): the Epitech graders ignore comments, so JCCS honours none and reports each
# one as jccs/ignored-suppression (never counted), to show what the grader sees.
[suppressions]
policy = forbid
native = none
unused = off
```

`linux.ini` and `gnu.ini` (shipped) select their ruleset (`[rulesets] c = linux`, `c = gnu`), set `fail_on = minor`
and `max_errors = 0`, have no `[limits]` (the guides publish no rejection threshold) and set `[suppressions] policy =
require-reason`.

`strict.ini` (2.2.0, removed in 3.0.0):

```ini
[preset]
name = strict
description = Stricter than epitech: every rule, preview ones included, and every finding fails the run.
    Info findings fail too. Built on epitech, so the limits of the Epitech automated tests (TA) still apply.
schema = 1
extends = epitech

[jccs]
# Every severity fails the run, info included.
fail_on = info

[rules]
# Every rule, preview rules included.
enable = *
```

`relaxed.ini` (2.2.0, removed in 3.0.0):

```ini
[preset]
name = relaxed
description = For a project that adopts the style step by step: only major and fatal findings fail, 10 tolerated.
    Heuristic checks never fail, and the rules of severity info are off. No [limits]: the run never fails because
    of the thresholds of the Epitech automated tests (TA).
schema = 1

[jccs]
# Only major and fatal findings fail the run.
fail_on = major
# Up to 10 failing findings are tolerated; lower it as the project improves.
max_errors = 10
# Heuristic checks give review items that never fail the run.
strict_heuristics = false

[rules]
enable =
# The rules whose severity is info.
disable =
    C-A1
    C-A2
    C-A3
    C-A4
    extensions/language_extensions
```

- `epitech` is strict: `fail_on = minor` and `max_errors = 0` are the built-in defaults, written explicitly;
  `strict_heuristics = true` lets heuristic checks count; `[limits]` (plan 05 §4.6, CFG-20) says when the Epitech
  automated tests (TA) would reject the project. The coding style document states only that one fatal finding
  rejects a project; `major = 0` and `minor = 3` (rejected from 1 major or 4 minor findings) are the thresholds of
  the TA, given by the maintainer. `info` is never limited and never fails the run. `[rulesets] c = epitech` (3.0.0)
  selects the ruleset, and `[suppressions] policy = forbid` (3.5.0) honours no inline directive, since the graders
  ignore comments.
- 2.2.0: `strict` extended `epitech` (SETUP-39), inheriting `max_errors = 0`, `strict_heuristics = true` and the TA
  `[limits]`; it added `fail_on = info` and `enable = *` (preview rules, plan 05). With no built-in rule in preview,
  it differed from `epitech` by `fail_on = info` only.
- 2.2.0: `relaxed` listed the info-severity rules by code (`JT_relaxed_preset` compared the list with the built-in
  rules of severity `info`) and had no `[limits]` (SETUP-39): with `major = 0` the TA thresholds would have failed
  the run on the first major finding, whatever `fail_on` and `max_errors`.
- `JT_SETUP_JCCS_Presets:JT_builtin_presets_load` loads and renders every shipped preset; `JT_epitech_preset` and
  `JT_linux_and_gnu_presets` check the settings and limits of each one.

### 2.3 Rendering

`sources/configs/project.py:render_config_template(rules, preset=None)`:

1. Without a preset, the output is byte-identical to the file `check` creates (`ensure_project_directory`).
2. Header: the 5 generic comment lines, then `# Preset: <name> (jccs init --preset <name>).`, then
   `# Built on: <bases>.` for an `extends` chain, then the description lines as comments, then a blank line.
3. Fixed sections (`FIXED_SECTIONS`): the preset comments of the section above its header; for each key, the generic
   description comment and `# One of:` line, then, when the preset sets the key, its comment lines and its value
   with the preset layout (continuation lines indented with `VALUE_INDENT`, 4 spaces), else the default.
4. Per-rule part: the generic introduction, then the `[rule:<id>]` sections of the preset written active; the
   commented example block of a rule is dropped when one of its selectors is the `<id>` of a preset section.
5. The commented `[override:<glob>]` example, then the `[override:<glob>]` sections of the preset, active.

The rendered file MUST load with `load_project_config` and give the preset values
(`JT_SETUP_JCCS_Presets:JT_preset_sets_any_key`).

### 2.4 Lookup and sources

`--preset <value>` and the wizard answer go through `sources/configs/preset.py:find_preset` (SETUP-32):

| Value                         | Source (`PresetSource`) | File                                                              |
|-------------------------------|-------------------------|-------------------------------------------------------------------|
| `none` (`NO_PRESET`)          | -                       | none: the built-in defaults                                       |
| holds `/` or ends with `.ini` | `file`                  | the path, relative to the current directory                       |
| name, built-in file exists    | `built-in`              | `BUILTIN_PRESETS_DIRECTORY/<name>.ini`                            |
| name, global file exists      | `global`                | `<global>/presets/<name>.ini` (`GLOBAL_PRESETS_DIRECTORY_NAME`)   |
| `<addon>:<name>` (3.0.0)      | `addon`                 | package data `presets/<name>.ini` of the installed addon (REG-12) |
| `jccs:<name>` (3.0.0)         | `built-in`              | same as the bare built-in name                                    |

- `<global>` is `JCCS_GLOBAL_DIR`, else `~/.JCCS-global` (plan 13 section 2).
- A global preset with the name of a built-in one is listed as invalid by `available_presets` and never used.
- Without `--preset`, `init` uses `DEFAULT_PRESET` (`epitech`) when its built-in file exists (SETUP-38).
- An unknown name is `UnknownPresetError` (exit `2`) with close matches, or the hint `jccs init --list-presets`; a
  missing path is `No preset file at '<path>'.` (exit `2`).
- 3.0.0: `<addon>:<name>` is looked up in that addon only, so a global preset never shadows an addon preset
  (REG-12). An addon that is not installed exits 4 with the install command (plan 18 §3.2), like a missing enabled
  addon (ADD-18).

### 2.5 Extends

`extends` names a base preset, by name (lookup of section 2.4) or by path relative to the preset that names it
(SETUP-33).

- The base is loaded first, recursively; a loop, or a chain longer than `PRESET_EXTENDS_DEPTH` (8) presets, is
  refused.
- Merge per section and key (`preset.py:_merge`): the child value wins; the base comments of a key are kept when the
  child key has none; the child comments of a section header win when present; base sections come first.
- `Preset.chain` records the names, deepest base first; the description is the child's; `min_jccs_version` is the
  child's, else the base's.
- 3.0.0: `extends` accepts qualified names (`extends = python:pep8`, `extends = epitech`); `Preset.chain` keeps them
  qualified, and every addon of the chain is enabled when the preset is written (section 3.12).

### 2.6 Listing

`jccs init --list-presets` (SETUP-34) prints `Presets (jccs init --preset <name>):`, then one line per preset
(`  <name>  <source>  <summary>` or `invalid: <error>`), a `built on: <bases>` line for a chain,
`none: the built-in defaults.` and `Write your own presets in <global>/presets/<name>.ini.`. With no preset at all
(no built-in file, no global one): `No preset is available yet.`, where to write one, and the `none` line; since
`epitech` ships, this text is not reached by an intact installation. In 3.0.0 the presets of every installed addon
follow the vanilla and global ones, named `<addon>:<name>` with the source `addon:<name>` (plan 18 §11.7). Since 3.0.0
the lines are grouped under one header per ruleset selection (`c=epitech: Epitech C Coding Style`), then `Default
rulesets`, `Addon <name>` and `Invalid` (`sources/setup/project_init.py:group_presets`, plan 22 §6).

### 2.7 Relation to the silent creation of `check`

- `ensure_project_directory` keeps its behaviour and its callers. It renders the built-in defaults
  (`render_config_template(rules)`, no preset), so a project created by `check` and one created by `jccs init
  --preset none` hold the same bytes (SETUP-02).
- `check` never writes hooks, completion files or the root `.gitignore`; only `init` and `doctor --fix` do.
- `init` reuses `ensure_project_directory` for `.JCCS/rules/` and `.JCCS/.gitignore` and writes the configuration
  itself (preset, backup).

## 3. `jccs init`

### 3.1 Synopsis and flags

```text
jccs init [-r <dir>] [--preset <preset>] [--force] [--hooks <none|git|pre-commit>] [--install-completion]
          [--install-prompt] [--gitignore | --no-gitignore] [-y] [--dry-run]
jccs init --list-presets
```

| Flag                   | Value                          | Default     | Effect                                                                        |
|------------------------|--------------------------------|-------------|-------------------------------------------------------------------------------|
| `-r`, `--root`         | directory                      | current dir | Directory where `.JCCS/` is created (no upward discovery)                     |
| `--preset`             | name, path to a preset, `none` | `epitech`   | Preset rendered into `.JCCS/jccs.ini` (section 2.4)                           |
| `--list-presets`       | -                              | off         | List the presets and exit; conflicts with every other flag                    |
| `--force`              | -                              | off         | Replace an edited `jccs.ini`, a foreign hook or completion file, after backup |
| `--hooks`              | `none`, `git`, `pre-commit`    | `none`      | Git hook to install (section 3.5, 3.6)                                        |
| `--install-completion` | -                              | off         | Install the completion script of the current shell (3.7)                      |
| `--install-prompt`     | -                              | off         | Print the prompt snippet instructions (3.8)                                   |
| `--gitignore`          | -                              | on          | Add `.JCCS/cache/`, `.JCCS/logs/`, `.JCCS/status` to the root `.gitignore`    |
| `--no-gitignore`       | -                              | off         | Leave the root `.gitignore` alone                                             |
| `-y`, `--yes`          | -                              | off         | No wizard: flags and defaults only                                            |
| `--dry-run`            | -                              | off         | Print the actions, write nothing                                              |

- `-r` names the root itself: `init` does not search upward, because its job is to create the marker that the
  upward search looks for. When a parent directory already holds `.JCCS/` and the root does not, `init` prints a
  warning (`jccs: warning: a parent directory is already a JCCS project: <path>; this creates a nested project`) and
  continues.
- `-r` that does not exist or is not a directory is a usage error (exit 2).
- The default of `--preset` is `epitech` (SETUP-38, superseding the default `none` of SETUP-32); `--preset none`
  writes the built-in defaults.
- `--install-completion` and `--install-prompt` are the 3.0.0 names of the 2.2.0 `--completion` and `--prompt`, so
  that they share no name with the global `jccs --completion <shell>` and with `jccs prompt`.

### 3.2 Wizard

The wizard runs when stdin and stdout are TTYs and `-y` is not given. Without a TTY and without `-y`, `init` behaves
as with `-y` (no prompt, defaults and flags). A question whose flag is on the command line is not asked.

```text
jccs init: set up /home/user/project
Presets:
c=epitech: Epitech C Coding Style
  epitech: The Epitech C coding style, strict, with the rejection limits of the Epitech automated tests (TA).
c=gnu: GNU Coding Standards
  gnu: The C style of the GNU Coding Standards as published: any minor, major or fatal finding fails.
c=linux: Linux kernel coding style
  linux: The Linux kernel coding style as published: any minor, major or fatal finding fails the run.
Default rulesets
  school: Settings shared by every project of the school.
  team: Rules of the team: school settings, shorter functions, no rule on the tests.
Preset (none, epitech, gnu, linux, school, team) [epitech]: t
Git hook (none, git, pre-commit) [none]: git
Install the zsh completion in ~/.zfunc/_jccs? [y/N]: y
Show how to add JCCS to the zsh prompt? [y/N]:
```

| Order | Question   | Answers                           | Default | Asked when                                                                                                          |
|-------|------------|-----------------------------------|---------|---------------------------------------------------------------------------------------------------------------------|
| 1     | Preset     | `none` and the valid preset names | epitech | the configuration is (re)written, `--preset` absent, at least one valid preset exists                               |
| 2     | Git hook   | `none`, `git`, `pre-commit`       | none    | `--hooks` absent; `git` offered in a work tree only                                                                 |
| 3     | Completion | `y`, `n`                          | n       | `--install-completion` absent, `$SHELL` is bash/zsh/fish, `HOME` set, the rc file does not load `jccs --completion` |
| 4     | Prompt     | `y`, `n`                          | n       | `--install-prompt` absent, `$SHELL` is bash/zsh/fish, the segment is not loaded already (`prompt_loaded`)           |

- Answers are case-insensitive; an empty answer takes the default; a unique prefix is accepted (`t` = `team`); a
  prefix that matches several answers is asked again.
- An invalid answer prints `Please answer one of: <answers>.` and asks again, at most 3 times; the third invalid
  answer stops with exit 2.
- Questions go to stderr, so `--dry-run` output on stdout stays clean.
- Ctrl-C or end of input at any question stops with exit 130. Nothing is written: every write happens after the last
  question (SETUP-06).

### 3.3 Actions, dry run and output

`sources/setup/project_init.py:plan_init` turns the answers into an ordered list of
`sources/setup/actions.py:Action`; `apply_actions` executes them. Every refusal is raised while planning, before the
first write.

| Kind      | Meaning                                   | Real run     |
|-----------|-------------------------------------------|--------------|
| `create`  | new file or directory                     | created      |
| `backup`  | copy an existing file before replacing it | backed up    |
| `replace` | write over an existing file               | replaced     |
| `append`  | add lines to an existing file             | appended     |
| `insert`  | add a block inside an existing file       | inserted     |
| `keep`    | already as wanted, nothing to do          | kept         |
| `print`   | instructions only                         | (next steps) |

Order: `.JCCS/` and its content (each backup right before its replacement), root `.gitignore`, hook, completion file,
then the printed instructions.

`jccs init --hooks git --install-completion --dry-run` in a fresh git repository, `SHELL=/bin/zsh`:

```text
jccs init: dry run, nothing is written.
create    .JCCS/
create    .JCCS/jccs.ini                   preset epitech
create    .JCCS/rules/
create    .JCCS/.gitignore                 cache/, logs/, fix-journal/, status
create    .gitignore                       .JCCS/cache/, .JCCS/logs/, .JCCS/status
create    .git/hooks/pre-commit            jccs check --changed-only :staged --ci --cache .JCCS/cache (executable)
create    ~/.zfunc/_jccs                   jccs --completion zsh
print     ~/.zshrc                         add fpath=(~/.zfunc $fpath) before compinit
print                                      run rm -f ~/.zcompdump*, then open a new terminal
```

The target column is as wide as the longest target (at least 32 characters, `actions.py:target_width`). The real run
prints `jccs init: <root>`, the same lines without the `print` ones in the past form (`created`, `appended`, ...),
then the next steps:

```text
Next steps:
  ~/.zshrc: add fpath=(~/.zfunc $fpath) before compinit
  Run rm -f ~/.zcompdump*, then open a new terminal.
  Check the project: jccs check
```

- Project paths are relative to the root; paths in the home directory start with `~`; a path elsewhere in the work
  tree is relative (`../.git/hooks/pre-commit`).
- A failed action stops the run with exit 4 (`Cannot write: <reason> (<file>).`); the lines printed before it tell
  what was done. Earlier actions are not undone (they are each complete and valid on their own).

### 3.4 Existing configuration and backups

`init` compares `.JCCS/jccs.ini` with `render_config_template(<built-in rules>)` of the running version:

| State     | Without `--preset`                                 | `--preset`, no `--force` | `--force`                            |
|-----------|----------------------------------------------------|--------------------------|--------------------------------------|
| absent    | `create`                                           | `create`                 | `create`                             |
| untouched | `replace` with `epitech` (the wizard MAY choose)   | `replace`, no backup     | `replace` when it differs, no backup |
| edited    | `keep`; hooks, completion, `.gitignore` still run  | exit 2                   | `backup`, then `replace`             |

- Untouched means bytes equal to what this version generates, with the built-in defaults or with the preset named by
  its `# Preset:` header line (that preset is kept when `--preset` is absent); an unreadable file counts as edited
  (SETUP-29).
- The exit 2 message is `<root> is already set up (.JCCS/jccs.ini was edited).` with
  `hint: Use --force to replace it (a backup is kept).` The check happens after the `--preset` lookup (an unknown
  preset is reported first) and before the wizard, so no question is asked in vain (SETUP-30).
- `--force` alone on an edited file replaces it with the default preset `epitech`, after a backup;
  `--preset none --force` resets it to the built-in defaults (SETUP-38).
- A file rendered from a preset differs from the built-in rendering, so it counts as edited: a second `init` keeps
  it (`already set up (--force replaces it, after a backup)`).
- Backup: `jccs.ini.bak`; when it exists, `jccs.ini.bak.1`, then `.bak.2`, and so on: a backup is never
  overwritten (SETUP-07).
- `.JCCS/` without `jccs.ini` (deleted by the user) gets the configuration created; the other parts are completed
  by `ensure_project_directory`.
- Custom rules, logs, cache and fix journals are never touched by `init`, with or without `--force`.

### 3.5 `--hooks git`

- The root MUST be inside a git work tree: `git rev-parse --show-toplevel` (`hooks.py:git_top_level`, 5 s timeout)
  gives the top, else exit 4 with `--hooks git needs a git work tree, and <root> is not inside one (or git is
  missing).` and the hint `Run git init first, or use --hooks pre-commit.` Git missing from `PATH` is the same error.
- Hook path: the output of `git rev-parse --git-path hooks/pre-commit`, run from the root. Git resolves it for
  linked worktrees and for `core.hooksPath`; JCCS never hard-codes `.git/hooks/pre-commit` (the paths printed in
  this plan are the result in a plain repository). A relative result starts from the directory where the command
  ran.
- Git runs hooks from the top level of the work tree. When the JCCS root is a subdirectory of it, the script changes
  to that directory first.

Script written by `sources/setup/hooks.py:render_git_hook`:

```bash
#!/bin/sh
# jccs-hook: 1 (installed by jccs init 2.2.0; checked by jccs doctor)
# Checks the staged C files with JCCS. Skip it once with: git commit --no-verify
if ! command -v jccs >/dev/null 2>&1; then
    echo "jccs pre-commit hook: jccs is not on PATH; install it or commit with --no-verify" >&2
    exit 1
fi
exec jccs check --changed-only :staged --ci --cache .JCCS/cache
```

- `--ci` turns the result cache off unless `--cache` names a directory (plan 09); the hook passes the cache
  directory so that a commit reuses the results of the local runs and stays fast (SETUP-20). It is the `cache_dir`
  of the configuration being written, or of the kept one (`.JCCS/cache` by default).

With a JCCS root in `firmware/` of the work tree, the line `cd -- 'firmware' || exit 1` is inserted before `exec`.
The path is single-quoted by `sources/setup/hooks.py:shell_quote`; the cache directory is a plain word or quoted
(`shell_word`).

- File mode: `0755`. The file is written atomically (temporary file in the hooks directory, `chmod`, rename).
- Existing hook, handled in this order:

| Existing `pre-commit`                        | Without `--force`                    | With `--force`                          |
|----------------------------------------------|--------------------------------------|-----------------------------------------|
| none                                         | `create`                             | `create`                                |
| identical bytes                              | `keep`                               | `keep`                                  |
| has the `# jccs-hook:` marker, other content | `replace` (JCCS-owned file, upgrade) | `replace`                               |
| anything else (user hook, husky, pre-commit) | exit 4, nothing written              | `backup` to `pre-commit.bak`, `replace` |

- The exit 4 message is `<hook> is a pre-commit hook that jccs did not write.`, with the hint
  `Use --hooks pre-commit to run JCCS from the pre-commit framework, or --force to replace it (a backup is kept).`
  The `.bak` naming follows section 3.4 (never overwritten).
- The hook fails closed when `jccs` is missing (SETUP-08): a hook that passes silently would hide the check.

### 3.6 `--hooks pre-commit`

The block added for the `jccs-check` hook of `.pre-commit-hooks.yaml` (plan 10), with `rev` set to the running
version:

```yaml
  - repo: https://github.com/Jarjarbin06/Jarbin-C-Coding-Style
    rev: v2.2.0
    hooks:
      - id: jccs-check
        args: [--cache, .JCCS/cache]
```

`args` keeps the cache on under the `--ci` of the hook entry (SETUP-20), as `docs/integrations/git-hooks.md`
recommends.

`sources/setup/precommit.py:merge_pre_commit` edits `<root>/.pre-commit-config.yaml` line by line; JCCS does not
depend on a YAML library (SETUP-10). Rules, in order:

1. No file: `create` it with `# pre-commit configuration (created by jccs init).`, `repos:` and the block.
2. A line matches `^\s*(-\s*)?id:\s*jccs-check\s*(#.*)?$`: `keep`. When its `rev` differs from the running version,
   a note is printed (`jccs doctor` reports it too); the file is not changed.
3. A top-level `repos:` line (column 0, nothing after the colon but spaces or a comment), block style: `insert` the
   block at the end of the `repos` block. The block ends before the first later line that is at column 0, not blank,
   not a comment and does not start with `-`, or at the end of the file. The indentation of the first `- repo:`
   item of the block is reused (2 spaces when the block is empty); the block above is re-indented to it.
4. Anything else is refused with exit 4 and the block printed for a manual paste: no `repos:` key, flow style
   (`repos: [...]`), tab indentation, YAML anchors or aliases (`&`, `*`) in the `repos` block, several documents
   (`---` after content). `--force` does not change this: JCCS never rewrites YAML it cannot read.

- The file is written atomically; no backup (the change is an insertion and the file is usually tracked by git).
- `init` does not run `pre-commit install`: it prints `Run pre-commit install, so that git runs the pre-commit
  framework.` as a next step when the git hook of pre-commit is not installed yet (the hook file does not hold
  `generated by pre-commit`). SETUP-11.
- A refusal prints `Cannot edit .pre-commit-config.yaml: <reason>.` with the entry in the hint.
- `--hooks pre-commit` outside a git work tree is allowed with a warning (`jccs: warning: <root> is not inside a git
  work tree; ...`); the file is still valid configuration.

### 3.7 `--install-completion`

- Shell: basename of `$SHELL` (`sources/setup/shells.py:login_shell`). Not `bash`, `zsh` or `fish` (or unset), or
  no `HOME`: exit 4, `Cannot install the completion: no supported shell (SHELL=<value>).` with the hint
  `Write it by hand: jccs --completion <bash|zsh|fish> > <file>`.
- Content: `sources/cli/completion.py:generate_completion(<root spec>, <shell>)`, the same bytes as
  `jccs --completion <shell>`.

| Shell | File written                                                        | Line printed for the rc file                               |
|-------|---------------------------------------------------------------------|------------------------------------------------------------|
| bash  | `${XDG_DATA_HOME:-~/.local/share}/bash-completion/completions/jccs` | none; note: loaded by the `bash-completion` package        |
| zsh   | `${ZDOTDIR:-~}/.zfunc/_jccs`                                        | `fpath=(~/.zfunc $fpath)` in `~/.zshrc`, before `compinit` |
| fish  | `${XDG_CONFIG_HOME:-~/.config}/fish/completions/jccs.fish`          | none                                                       |

These are the first candidates of section 4.4 (`shells.py:completion_candidates`) and the paths of
`docs/guides/shell-completion.md`. Parent directories are created.

- Existing file: identical bytes -> `keep`; first 3 lines contain `generated by \`jccs --completion` (a JCCS file of
  any version) -> `replace`; any other content -> exit 4 unless `--force` (then `backup` and `replace`).
- When the rc file already loads `jccs --completion` (`COMPLETION_LOADER`), nothing is written: `keep <rc>`.
- For zsh, the `fpath` line is printed unless the rc file already mentions `.zfunc`, and `rm -f ~/.zcompdump*` is
  printed when the file was written, because zsh caches completion functions.
- `init` reads rc files (`~/.bashrc`, `${ZDOTDIR:-~}/.zshrc`, `config.fish`, `shells.py:rc_mentions`) and MUST NOT
  write them; it prints the line (SETUP-12, SETUP-35).

### 3.8 `--install-prompt`

Prints, for the shell of `$SHELL`, the instructions of plan 14: `jccs prompt --shell <shell> > ~/.jccs-prompt.<shell>`
and the rc line `source ~/.jccs-prompt.<shell>` (zsh adds the `--shell p10k` note; fish saves the snippet in
`~/.config/fish/conf.d/jccs-prompt.fish`, loaded by fish itself). Nothing is written. When the rc file already runs
`jccs prompt`, the step is `keep` (always current). When it sources a `jccs-prompt` file (or, for fish, the `conf.d`
file exists), the step is `keep` and a next step tells how to refresh the snippet after an update
(`jccs prompt --shell <shell> > ~/.jccs-prompt.<shell>`); the wizard does not ask the question then. An unsupported
shell prints the command with `--shell <bash|zsh|fish|p10k>` instead.

### 3.9 `.gitignore`

- `.JCCS/.gitignore` (created by `ensure_project_directory`) ignores `cache/`, `logs/` and `fix-journal/` in
  2.1.0. In 2.2.0, `sources/constants.py:PROJECT_GITIGNORE` gains `status` (the prompt status file written by
  every `check`, plan 14), and `_upgrade_gitignore` adds it to the generated files of older versions on the next
  run. The root lines are added for tools that read only the root `.gitignore` (archives, editors, packagers).
- Added only when the root is inside a git work tree or a root `.gitignore` already exists; otherwise `keep` with
  the note `not a git work tree`.
- Lines: `.JCCS/cache/`, `.JCCS/logs/` and `.JCCS/status`, under the comment `# JCCS local state (jccs init)`.
  A line is skipped when the file already holds it (exact match after stripping) or when `git check-ignore -v`
  reports the path as ignored by a rule outside `.JCCS/.gitignore` (`hooks.py:git_ignores`, `skipped_source`), so a
  project created by `check` gets the lines too. When `cache_dir` of the configuration is relative and not under
  `.JCCS/`, its path is added too.
- `--gitignore` and `--no-gitignore` together are a usage error (exit 2).

### 3.10 Exit codes of `init`

| Code  | When                                                                                                                                                                                  |
|-------|---------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------|
| `0`   | created (also when every action is `keep`), or dry run printed                                                                                                                        |
| `1`   | internal error                                                                                                                                                                        |
| `2`   | usage; unknown preset; edited configuration with `--preset` and without `--force`; 3 invalid wizard answers                                                                           |
| `3`   | invalid preset (section 2.1)                                                                                                                                                          |
| `4`   | `--hooks git` outside a work tree; foreign hook or completion file without `--force`; unreadable `.pre-commit-config.yaml`; unsupported shell for `--install-completion`; write error |
| `130` | interrupted (wizard or writes)                                                                                                                                                        |

### 3.11 Flag interactions of `init`

| ID  | Rule                                                          | Result                                     |
|-----|---------------------------------------------------------------|--------------------------------------------|
| I1  | edited `.JCCS/jccs.ini`, `--preset`, no `--force` (SETUP-30)  | exit 2, checked before the wizard          |
| I2  | `--hooks git` outside a git work tree, or git missing         | exit 4                                     |
| I3  | `--hooks git`, foreign `pre-commit` hook, no `--force`        | exit 4, nothing written                    |
| I4  | `--gitignore` with `--no-gitignore`                           | exit 2                                     |
| I5  | `--dry-run` with `--force`                                    | allowed: backup actions listed             |
| I6  | `--dry-run` with a TTY and without `-y`                       | wizard runs, then the actions are printed  |
| I7  | no TTY and no `-y`                                            | same as `-y`                               |
| I8  | unknown `--preset` name or file, or unknown `--hooks` value   | exit 2; an invalid preset file is exit 3   |
| I9  | `--install-completion` with an unsupported `$SHELL`           | exit 4                                     |
| I10 | `--install-prompt` with an unsupported `$SHELL`               | allowed: prints the list of shells         |
| I11 | `--force` without an existing file to replace                 | allowed, no effect                         |
| I12 | `-y` with explicit flags                                      | allowed: flags win, defaults fill the rest |
| I13 | Ctrl-C or end of input in the wizard                          | exit 130, nothing written                  |
| I14 | `--hooks pre-commit` outside a git work tree                  | allowed with a warning                     |
| I15 | parent directory already a JCCS project                       | warning, nested project created            |
| I18 | `--list-presets` with another flag of `init`                  | exit 2                                     |

### 3.12 Addon presets and rulesets (3.0.0)

Plan 18 §7.5 and §11.7, plan 21 §7 (REG-12), plan 22 §6 (SET-10):

- Every ruleset ships a default preset of its name: the vanilla presets are `epitech`, `linux` and `gnu` (SETUP-42);
  each writes `[rulesets]` for its language. The wizard groups presets by language and ruleset (section 2.6).

- The wizard lists the presets of every installed addon after the vanilla ones, qualified
  (`Preset (none, epitech, gnu, linux, python:google, python:pep257, python:pep8, python:relaxed) [epitech]`). It
  reads the manifests and the preset directories only; the addon of the chosen preset is then loaded fully to
  validate the rendering.
- Writing an addon preset writes the current `[jccs] version` (3 in 3.0.0, 4 since 3.5.0), the preset content, and
  `[addons] enable` with every addon of its `extends` chain (SETUP-40). The rendering also holds the commented
  `[addon:<name>]` block of each of them (plan 05 §4.11).
- A preset that sets `[jccs] languages = python` checks only Python: the written file turns C and Make off, and the
  `epitech` `[limits]` are not inherited unless the chain holds `epitech` (plan 21 §7.2).
- `--preset <addon>:<name>` completion offers the presets of the addons installed when the script was generated
  (plan 18 §11.9).
- `--preset` of an addon that is not installed exits 4 with the install command; an addon preset that fails to
  validate exits 3, like an invalid preset.

## 4. `jccs doctor`

### 4.1 Synopsis and flags

```text
jccs doctor [-r <dir>] [--only <group>]... [--offline] [--json] [--fix [-y] [--no-install]]
```

| Flag           | Value                                                                            | Default     | Effect                                                                                 |
|----------------|----------------------------------------------------------------------------------|-------------|----------------------------------------------------------------------------------------|
| `-r`, `--root` | directory                                                                        | current dir | Start of the project discovery                                                         |
| `--only`       | `install`, `environment`, `shell`, `project`, `global`, `integrations`, `addons` | all groups  | Run these groups only (repeatable, union)                                              |
| `--offline`    | -                                                                                | off         | Skip `install.update`, the only network check                                          |
| `--json`       | -                                                                                | off         | JSON on stdout (section 4.5)                                                           |
| `--fix`        | -                                                                                | off         | Apply the safe local repairs, ask each repair that runs an installer, then re-check    |
| `-y`, `--yes`  | -                                                                                | off         | No confirmation for the local repairs of `--fix` (never answers an installer question) |
| `--no-install` | -                                                                                | off         | With `--fix`, offer no repair that runs an installer or edits a committed file (3.6.0) |

`info --check-env` stays as it is (narrow, script-friendly, plan 08). `doctor` reuses its building blocks:
`sources/setup/environment.py` (`python_status`, `dependency_status`, `builtin_rules_status`) is called by both
`sources/setup/info.py:environment_checks` and `install.python`, `install.dependencies` and
`install.rules` (SETUP-26).

### 4.2 Statuses

Each check gives one result: `ok`, `warning`, `error` or `skipped`, a one-line message, an optional fix hint (a
command or a sentence), `fixable` (whether `--fix` repairs it without a question of its own) and, since 3.6.0, a
repair level (`auto`, `confirm`, `hint`; plan 29 §2). `skipped` is used for checks that do not apply
(outside a project, `--offline`, a group not selected through a dependency) and never changes the exit code.

### 4.3 Check catalogue

Groups run in the order `install`, `environment`, `shell`, `project`, `global`, `integrations`, `addons`; within a
group, a failed check MAY mark the checks that depend on it `skipped` (`project.directory` missing skips the other
project checks).

| ID                      | Group        | Checks                                   | How                                                                                         | On failure                                                                             | Fix hint                                                        | `--fix`                                             |
|-------------------------|--------------|------------------------------------------|---------------------------------------------------------------------------------------------|----------------------------------------------------------------------------------------|-----------------------------------------------------------------|-----------------------------------------------------|
| `install.python`        | install      | Python >= 3.12                           | `sys.version_info` vs `MINIMUM_PYTHON`                                                      | error                                                                                  | install Python 3.12 or newer                                    | no                                                  |
| `install.dependencies`  | install      | pinned runtime dependencies              | `importlib.metadata.version` vs `RUNTIME_DEPENDENCIES`                                      | error                                                                                  | reinstall JCCS with its installer                               | asks first                                          |
| `install.rules`         | install      | built-in rules load                      | `RuleCatalog.load()`                                                                        | error                                                                                  | reinstall JCCS                                                  | asks first                                          |
| `install.method`        | install      | install method known                     | `sources/integrations/update/installers.py:detect_install`                                  | warning when `unknown`                                                                 | reinstall with pipx or from a git checkout                      | no                                                  |
| `install.path`          | install      | `jccs` on `PATH` is the running one      | `shutil.which("jccs")`, `os.path.realpath` of it vs the running entry                       | warning (absent or another one first)                                                  | the directory to put first in `PATH`                            | no                                                  |
| `install.update`        | install      | newer release                            | `available_releases` + `select_latest`, one request, 3 s timeout                            | warning (newer, or unreachable)                                                        | `jccs update`                                                   | no                                                  |
| `install.ui`            | install      | optional `[ui]` extra                    | `importlib.metadata.version("textual")` vs the pin of plan 17                               | ok when absent; warning on another version (SETUP-27)                                  | `pipx inject jarbin-c-coding-style textual==<pin>`              | asks first                                          |
| `shell.completion.bash` | shell        | bash completion current                  | section 4.4                                                                                 | warning (stale)                                                                        | `jccs --completion bash > <path>`                               | yes                                                 |
| `shell.completion.zsh`  | shell        | zsh completion current                   | section 4.4                                                                                 | warning (stale), error (old `emulate` script)                                          | `jccs --completion zsh > <path> && rm -f ~/.zcompdump*`         | yes                                                 |
| `shell.completion.fish` | shell        | fish completion current                  | section 4.4                                                                                 | warning (stale)                                                                        | `jccs --completion fish > <path>`                               | yes                                                 |
| `shell.prompt`          | shell        | prompt snippet installed                 | rc file of `$SHELL` read for the plan 14 marker                                             | ok when absent (optional)                                                              | `jccs prompt --shell <shell>`                                   | no                                                  |
| `project.directory`     | project      | `.JCCS/` exists                          | `stat`                                                                                      | warning                                                                                | `jccs init (or jccs check, which creates it with the defaults)` | yes                                                 |
| `project.config`        | project      | configuration valid                      | `load_project_config` (plus the 2.2.0 global merge of plan 05)                              | error (loader message and line)                                                        | the loader hint                                                 | no                                                  |
| `project.rules`         | project      | custom rules valid                       | `RuleCatalog.load([<rules_dir>])`                                                           | error                                                                                  | `jccs rule --validate <file>`                                   | no                                                  |
| `project.cache`         | project      | result cache healthy                     | SQLite `mode=ro&immutable=1` URI, `PRAGMA quick_check`, file size                           | warning (corrupt, or over 512 MiB)                                                     | `jccs doctor --fix`                                             | yes (corrupt: moved aside; over 512 MiB: compacted) |
| `project.journal`       | project      | fix journals readable                    | `list_journals`, `manifest.json` parsed                                                     | warning (unreadable manifest)                                                          | `jccs doctor --fix`                                             | yes (moved aside)                                   |
| `project.hooks`         | project      | hook or pre-commit entry                 | hook marker `# jccs-hook:`, `id: jccs-check` in `.pre-commit-config.yaml`, its `rev`        | ok when none; warning (old marker, old `rev`, pre-commit hook not installed; SETUP-25) | `jccs init --hooks <kind> --force`, `pre-commit install`        | yes (old JCCS hook rewritten); asks first (`rev:`)  |
| `project.gitignore`     | project      | cache, logs, journals and status ignored | `git check-ignore -q` on `.JCCS/status` and a path inside `cache/`, `logs/`, `fix-journal/` | warning                                                                                | add them to `.JCCS/.gitignore` (SETUP-23)                       | yes                                                 |
| `global.directory`      | global       | `~/.JCCS-global` writable, mode `0700`   | `JCCS_GLOBAL_DIR` or home path, `os.access`, `stat`                                         | ok when absent; error (not writable); warning (mode)                                   | `chmod 700 <dir>`                                               | yes (mode)                                          |
| `global.config`         | global       | `config.ini` valid                       | global configuration reader of plan 05                                                      | error                                                                                  | the loader hint                                                 | no                                                  |
| `global.history`        | global       | `history-3.sqlite` healthy               | SQLite `mode=ro&immutable=1`, `quick_check`, schema version (plan 13), write access         | error                                                                                  | `jccs doctor --fix`                                             | yes (moved aside; read-only: `chmod u+w`)           |
| `global.projects`       | global       | `projects-3/*.json` readable             | `json.loads` of each file                                                                   | warning (names the files)                                                              | `jccs doctor --fix`                                             | yes (moved aside)                                   |
| `integrations.git`      | integrations | git available                            | `shutil.which("git")`                                                                       | warning                                                                                | install git                                                     | no                                                  |
| `integrations.notify`   | integrations | `notify-send` or `gdbus` available       | `shutil.which`                                                                              | warning when the project sets `[watch] notify = true` (`watch --notify` unavailable)   | install libnotify (`notify-send`); SETUP-28                     | no                                                  |

- `--fix`: `yes` is a local repair (R1, level `auto`); `asks first` runs an installer or edits a committed file after
  a question of its own (R2, level `confirm`, 3.6.0); `no` leaves the hint to the user (R3, level `hint`).
- Since 3.6.0 the catalogue also holds the checks of plan 29 §4 (`install.launchers`, `install.interpreters`,
  `install.checkout`, `install.pipx`, `install.pipx_path`, the `environment` group, `project.writable`,
  `project.schema`, `project.hook_languages`, `global.history_old`, `global.backups`, `integrations.pre_commit`,
  `integrations.action`); `sources/constants.py:DOCTOR_CHECK_IDS` lists every ID.
- Project checks run when the discovered root holds `.JCCS/` or `.git`, or when `-r` is given; otherwise they are
  `skipped` with `not inside a project`. `project.gitignore` and the hook part of `project.hooks` are `skipped`
  outside a git work tree.
- `global.*` checks never create the global directory: an absent directory is `ok` (`not created yet`).
- The corrupt-file repair moves `<name>` to `<name>.corrupt-<UTC YYYYMMDDTHHMMSSZ>` in the same directory, as
  required by the spec (section 1), so the data can still be inspected.

### 4.4 Completion files

For each shell, candidate files are looked up in this order; the first existing file is checked:

| Shell | Candidates                                                                                                                                                |
|-------|-----------------------------------------------------------------------------------------------------------------------------------------------------------|
| bash  | `${XDG_DATA_HOME:-~/.local/share}/bash-completion/completions/jccs`, `/usr/share/bash-completion/completions/jccs`, `/etc/bash_completion.d/jccs`         |
| zsh   | `${ZDOTDIR:-~}/.zfunc/_jccs`, `~/.oh-my-zsh/custom/completions/_jccs`, `/usr/local/share/zsh/site-functions/_jccs`, `/usr/share/zsh/site-functions/_jccs` |
| fish  | `${XDG_CONFIG_HOME:-~/.config}/fish/completions/jccs.fish`, `/usr/share/fish/vendor_completions.d/jccs.fish`                                              |

Decision table for the file found:

| Situation                                                                          | Status    | Message                                             |
|------------------------------------------------------------------------------------|-----------|-----------------------------------------------------|
| no file, rc file loads `jccs --completion <shell>` at start-up                     | `ok`      | loaded at start-up (always current)                 |
| no file, shell is `$SHELL`                                                         | `warning` | not installed                                       |
| no file, other shell                                                               | `skipped` | not installed                                       |
| bytes equal to `generate_completion(<root spec>, <shell>)`                         | `ok`      | current                                             |
| zsh file holding the line `emulate -L zsh` (scripts of 2.1.0 and earlier)          | `error`   | old script: file name completion fails              |
| JCCS header (`generated by \`jccs --completion`) and other bytes                   | `warning` | stale: generated by another version                 |
| no JCCS header                                                                     | `warning` | not generated by jccs (not repaired)                |

- The old zsh script is an error because it breaks completion of every file name (`(eval):1: no matches found:
  *:globbed-files`, documented in `docs/guides/shell-completion.md`).
- Reading rc files (`~/.bashrc`, `${ZDOTDIR:-~}/.zshrc`, `~/.config/fish/config.fish`) is read-only and only looks
  for the literal text `jccs --completion`.
- `--fix` rewrites only files with the JCCS header, at the path where they were found, when that path is writable
  (system paths under `/usr` are reported with the command, not repaired). For zsh, the repair prints
  `rm -f ~/.zcompdump*` as a step for the user; it does not delete the cache file.

### 4.5 Output

Text, `jccs doctor` in a project, zsh user, one stale file:

```text
jccs doctor  JCCS 2.2.0  /home/user/project

install
  ok       python                3.12.7 (>= 3.12 required)
  ok       dependencies          5 pinned packages
  ok       rules                 42 built-in rules load
  ok       method                pipx
  warning  path                  another jccs is first on PATH: /usr/local/bin/jccs
           fix: put /home/user/.local/bin before /usr/local/bin in PATH
  ok       update                2.2.0 is the latest release
  ok       ui                    not installed (optional, needed by jccs ui)
shell
  skipped  completion.bash       not installed
  error    completion.zsh        /home/user/.zfunc/_jccs: old script, file name completion fails
           fix: jccs --completion zsh > ~/.zfunc/_jccs && rm -f ~/.zcompdump*   (jccs doctor --fix)
  skipped  completion.fish       not installed
  ok       prompt                not installed (optional)
project
  ok       directory             /home/user/project/.JCCS
  ok       config                .JCCS/jccs.ini valid
  ok       rules                 2 custom rules valid
  ok       cache                 12.4 MiB, healthy
  ok       journal               3 fix journals
  ok       hooks                 git hook installed
  ok       gitignore             .JCCS/cache/, .JCCS/logs/ and .JCCS/status are ignored
global
  ok       directory             /home/user/.JCCS-global
  ok       config                no config.ini (built-in defaults)
  ok       history               412 runs, healthy
  ok       projects              3 project files
integrations
  ok       git                   /usr/bin/git
  ok       notify                /usr/bin/notify-send

Summary: 20 ok, 1 warning, 1 error, 2 skipped. 1 problem can be repaired with jccs doctor --fix.
```

- The example is the 2.2.0 output. Since 3.0.0 the `addons` group follows `integrations`; since 3.6.0 the
  `environment` group follows `install`, the groups hold the checks of plan 29, and a fix hint ends with
  `(jccs doctor --fix)` for an R1 repair or `(jccs doctor --fix, asks first)` for an R2 repair.
- Status words are coloured (green, yellow, red, dim) and always written, so colour is never the only signal.
- The exit code is printed by nothing; it follows section 4.8.

JSON (`--json`), schema file `sources/outputs/json/doctor.schema.json`:

```json
{
  "schema_version": 3,
  "jccs_version": "3.6.0",
  "root": "/home/user/project",
  "offline": false,
  "groups": ["install", "environment", "shell", "project", "global", "integrations", "addons"],
  "checks": [
    {"id": "shell.completion.zsh", "group": "shell", "status": "error",
     "message": "/home/user/.zfunc/_jccs: old script, file name completion fails",
     "hint": "jccs --completion zsh > ~/.zfunc/_jccs && rm -f ~/.zcompdump*",
     "fixable": true, "level": "auto", "details": {"path": "/home/user/.zfunc/_jccs", "shell": "zsh"}}
  ],
  "summary": {"ok": 20, "warning": 1, "error": 1, "skipped": 2, "fixable": 1, "confirm": 0},
  "repairs": []
}
```

- `schema_version` is `sources/constants.py:DOCTOR_SCHEMA_VERSION`: 1 in 2.2.0, 2 since 3.0.0 (addons), 3 since
  3.6.0 (`level`, `summary.confirm`, group `environment`; the `environment.addons` result is also written under its
  old ID `addons.path`, with `"deprecated": "environment.addons"`, until 3.7.0).
- `root` is `null` outside a project. `details` is a free object per check, documented in the schema.
- With `--fix`, `checks` and `summary` hold the results after repair and `repairs` lists
  `{"id", "action", "result": "done" | "failed", "message"}`.

### 4.6 Network

- Only `install.update` uses the network. It makes one request through the existing fetchers of
  `sources/integrations/update/releases.py` with a 3 s timeout (`DOCTOR_HTTP_TIMEOUT`, instead of `HTTP_TIMEOUT`
  15 s), or `git ls-remote --tags` with the same timeout for a git checkout.
- The URL overrides read by `service_url` apply, so tests and mirrors work offline.
- Failure or timeout gives `warning` (`could not check for updates: <reason>`), never `error`: a laptop without
  network is not a broken installation.
- `--offline`, or `--only` without `install`, makes no network access at all (`skipped`).

### 4.7 `--fix`

1. Run the selected checks.
2. Collect the results with `fixable = true` and a status `warning` or `error`. None: print `Nothing to repair.` and
   exit on the results.
3. Print the R1 repairs, one line each (`regenerate ~/.zfunc/_jccs`, `move ~/.JCCS-global/history-3.sqlite aside`),
   then ask `Apply 2 repairs? [y/N]` on stderr. `-y` skips the question. Without a TTY on stdin and without `-y`:
   exit 2 (`--fix needs a terminal to confirm.`, hint `Add -y to repair without a question.`). A declined answer
   prints `Nothing repaired.`.
4. Apply each R1 repair; a failed repair is reported and does not stop the others.
5. Since 3.6.0, ask each R2 repair on its own (`<Action>? [y/N]`); `-y` never answers it, without a terminal it is
   listed as `needs a terminal`, and `--no-install` lists it as `not offered (--no-install)` (plan 29 §5).
6. Run the selected checks again and print them; the exit code follows the second run.

R1 repairs, all local and reversible by hand (plan 29 §4 lists each repair with its level):

| Check                   | Repair                                                                   |
|-------------------------|--------------------------------------------------------------------------|
| `shell.completion.*`    | rewrite the JCCS-generated file at its path with `generate_completion`   |
| `project.directory`     | `ensure_project_directory` (built-in defaults, as `check`)               |
| `project.cache`         | move the corrupt `cache.sqlite` aside (the next `check` rebuilds it)     |
| `project.journal`       | move a journal whose manifest is unreadable aside (3.6.0)                |
| `project.hooks`         | rewrite a JCCS git hook that differs, old file kept as a backup (3.6.0)  |
| `project.gitignore`     | add the missing `PROJECT_GITIGNORE` lines to `.JCCS/.gitignore`          |
| `global.directory`      | `chmod 0700`                                                             |
| `global.history`        | move `history-3.sqlite` aside; `chmod u+w` a read-only store (3.6.0)     |
| `global.projects`       | move each unreadable `projects-3/<id>.json` aside                        |

`doctor --fix` MUST NOT edit shell rc files and MUST NOT delete a file (corrupt files are moved). It MAY rewrite a
git hook that holds the `# jccs-hook:` marker (R1), and it runs an installer or edits `.pre-commit-config.yaml` or
`jccs.ini` only as an R2 repair, after a question of its own (plan 29 §2, DOCTOR-02, DOCTOR-03; since 3.6.0). With
`--fix`, a log of the repairs is written to `<global dir>/logs/doctor-<UTC timestamp>.log`; without `--fix`, `doctor`
writes nothing.

### 4.8 Exit codes of `doctor`

| Code  | When                                                         |
|-------|--------------------------------------------------------------|
| `0`   | no `error` result (warnings and skipped allowed)             |
| `1`   | internal error                                               |
| `2`   | usage error; `--fix` without TTY and without `-y`            |
| `4`   | at least one `error` result (after repair with `--fix`)      |
| `130` | interrupted (also at the confirmation)                       |

### 4.9 Flag interactions of `doctor`

| ID  | Rule                                                          | Result                                              |
|-----|---------------------------------------------------------------|-----------------------------------------------------|
| D1  | `-y` without `--fix`                                          | exit 2                                              |
| D2  | `--fix` without a TTY on stdin and without `-y`               | exit 2                                              |
| D3  | `--only` with an unknown group                                | exit 2                                              |
| D4  | `--only` repeated                                             | union of the groups, each once                      |
| D5  | `--offline` with `--only` not holding `install`               | allowed, no effect                                  |
| D6  | `--json` with `--fix`                                         | allowed: prompt on stderr, final results in JSON    |
| D7  | `-r` not an existing directory                                | exit 2                                              |
| D8  | `--only project` outside a project                            | project checks skipped, exit 0                      |
| D9  | `--fix` with nothing to repair                                | no prompt, exit on the results                      |
| D10 | Ctrl-C at the confirmation                                    | exit 130, nothing repaired                          |
| D11 | `--no-install` without `--fix` (3.6.0)                        | exit 2                                              |

### 4.10 Addon checks (3.0.0)

New group `addons` (`DoctorGroup.ADDONS`, SETUP-41), run last, after `integrations`, for every installed addon (plan 18
§11.4):

| ID                       | Checks                                                                   | On failure | Fix hint                           | `--fix`                      |
|--------------------------|--------------------------------------------------------------------------|------------|------------------------------------|------------------------------|
| `addons.<name>.manifest` | Manifest loads and validates                                             | error      | update or reinstall the addon      | asks first (installed addon) |
| `addons.<name>.api`      | API version supported by the running `jccs_api`                          | error      | update the addon or JCCS           | asks first (installed addon) |
| `addons.<name>.startup`  | Manifest import time under 50 ms                                         | warning    | report it to the addon             | no                           |
| `addons.<name>.requires` | The addon's `jarbin-c-coding-style` range holds the running JCCS (3.6.0) | error      | install the version that fits      | asks first                   |
| `addons.<name>.copies`   | The addon is installed once (3.6.0)                                      | warning    | the copy to remove                 | no                           |
| `addons.project`         | Every addon enabled by the project is installed and in range             | error      | the install command (plan 18 §3.2) | asks first                   |
| `addons.path`            | `JCCS_ADDON_PATH` unset; `environment.addons` since 3.6.0                | warning    | unset `JCCS_ADDON_PATH`            | no                           |

- With no addon installed and none enabled, the group prints one `ok` line (`no addon installed`), and `--json`
  keeps its 2.2.0 shape otherwise.
- `addons.project` is `skipped` outside a project, like the `project.*` checks; `--no-addons` marks the whole group
  `skipped`.
- `doctor --fix` never removes an addon. Since 3.6.0 it installs a missing addon of the project, or reinstalls one
  whose manifest, API or `requires` check fails, as an R2 repair after its own question (DOCTOR-03, `--no-install`
  offers none); `--only addons` selects the group.
- `shell.completion.*` also report a completion script as stale when the installed addons differ from the list in
  its header (plan 18 §11.9).

## 5. Module layout

| Path                                      | Holds                                                                                                                                                 |
|-------------------------------------------|-------------------------------------------------------------------------------------------------------------------------------------------------------|
| `sources/configs/preset.py`               | `Preset`, `PresetSection`, `PresetEntry`, `PresetListing`, `parse_preset_text`, `load_preset_file`, `find_preset`, `load_preset`, `available_presets` |
| `sources/configs/presets/`                | built-in presets, one `<name>.ini` each: `epitech.ini`, `linux.ini`, `gnu.ini` (section 2.2)                                                          |
| `sources/configs/project.py`              | `render_config_template(rules, preset)`, `load_config_text`, `_build_config`                                                                          |
| `sources/setup/actions.py`                | `Action`, `next_backup`, `write_atomic`, `copy_file`, `apply_actions`                                                                                 |
| `sources/setup/wizard.py`                 | `ask_choice`, `ask_yes_no`, `match_answer`, retry limit                                                                                               |
| `sources/setup/hooks.py`                  | `render_git_hook`, `hook_state`, `git_top_level`, `git_hook_path` (`--git-path`), `git_ignores`                                                       |
| `sources/setup/precommit.py`              | `merge_pre_commit` (line-based, section 3.6), `entry_block`                                                                                           |
| `sources/setup/shells.py`                 | shell detection, completion paths, rc lookup (read-only)                                                                                              |
| `sources/setup/gitignore.py`              | root `.gitignore` lines of `init` (not used by `doctor`, SETUP-23)                                                                                    |
| `sources/setup/project_init.py`           | `InitContext`, `plan_init`, `config_state`, `initial_preset`, `validated_config`, `render_presets`, `group_presets` (shared with `jccs ui`)           |
| `sources/setup/addons.py`                 | addon presets and statuses of `init` and `doctor` (`addon_presets`, `installed_statuses`, `required_chain`)                                           |
| `sources/setup/info.py`                   | `jccs info` values and `environment_checks` of `info --check-env`                                                                                     |
| `sources/setup/doctor.py`                 | `CheckResult`, `Repair`, `DoctorContext`, `GROUP_CHECKS`, `run_checks`                                                                                |
| `sources/setup/environment.py`            | checks shared with `info --check-env` (SETUP-26)                                                                                                      |
| `sources/setup/repairs.py`                | repairs of section 4.7                                                                                                                                |
| `sources/subcommands/init/`               | `command.py`, `handler.py`: `run_init`, `_choose` (wizard)                                                                                            |
| `sources/subcommands/doctor/`             | `command.py`, `handler.py`: `run_doctor`, text and JSON rendering                                                                                     |
| `sources/outputs/json/doctor.schema.json` | schema of section 4.5 (not written yet)                                                                                                               |

`plan_init` lives in `sources/setup/project_init.py`, with the other steps of `init`, so that the handler and the
init wizard of `jccs ui` (`sources/ui/backend/project.py`) build the same actions. The texts shared by `doctor` and
`init` (`COMPLETION_HEADER`, `COMPLETION_LOADER`, `PROMPT_LOADER`, `PRE_COMMIT_ENTRY`, `PRE_COMMIT_FILE`) are in
`sources/constants.py`, with the preset constants (`BUILTIN_PRESETS_DIRECTORY`, `GLOBAL_PRESETS_DIRECTORY_NAME`,
`PRESET_SECTION`, `PRESET_SCHEMA_VERSION`, `MIN_PRESET_SCHEMA_VERSION`, `PRESET_NAME_PATTERN`, `NO_PRESET`,
`PRESET_EXTENDS_DEPTH`, `PRESET_KEYS`) and `INIT_FLAGS`.
Enums: `PresetSource`, `HookKind`, `InitAction`. Errors: `PresetError` (`ConfigError`, exit 3) and
`UnknownPresetError` (`UsageError`, exit 2).

`sources/setup/` MAY import `configs`, `rules`, `cli.completion`, `integrations` and `fixers.journal`; from `engine`
it imports only `sources/engine/plan.py:build_plan`, for selection and binding, never an analysis:
`project_init.py:validated_config` binds the rendered configuration (SETUP-36) and `doctor.py:_custom_rules_check`
resolves the selectors and rulesets of the configuration (plan 22, SET-11).

## 6. Environment

| Variable          | Used for                                                           |
|-------------------|--------------------------------------------------------------------|
| `HOME`            | completion paths, rc files, global directory, `~` in printed paths |
| `SHELL`           | shell detection                                                    |
| `XDG_DATA_HOME`   | bash completion path                                               |
| `XDG_CONFIG_HOME` | fish completion path                                               |
| `ZDOTDIR`         | zsh rc file and `.zfunc` path                                      |
| `JCCS_GLOBAL_DIR` | global directory (plan 13 section 2), its `presets/` folder        |
| `PATH`            | `install.path`, `integrations.*`, git                              |

No new `JCCS_*` variable is introduced by this plan.

## 7. Tests

### 7.1 Presets and internals

JarTest group `SETUP` (`tests/JT/SETUP/`, aggregator `tests/JT/JT_SETUP.py`, imported by `tests/__main__.py`, listed
in `devs/docs/tests.md`). The doctor checks are tested through the command line instead (section 7.2, SETUP-24):

| File                         | Tests                                                                                                                                                                                                                                                                                                                                                                                 |
|------------------------------|---------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------|
| `JT_SETUP_JCCS_Presets.py`   | `JT_preset_parse_keeps_layout`, `JT_preset_sets_any_key` (every key of every section renders and loads with the preset values), `JT_preset_default_rendering_unchanged`, `JT_preset_extends`, `JT_preset_refusals`, `JT_preset_listing_and_lookup`, `JT_builtin_presets_load`, `JT_epitech_preset`, `JT_linux_and_gnu_presets`, `JT_preset_addon_lookup`, `JT_preset_addon_rendering` |
| `JT_SETUP_JCCS_Hooks.py`     | `JT_git_hook_script`, `JT_hook_state_table`, `JT_backups_and_atomic_writes`, `JT_action_lines`, `JT_root_gitignore_lines`, `JT_wizard_answers`                                                                                                                                                                                                                                        |
| `JT_SETUP_JCCS_PreCommit.py` | `JT_pre_commit_create_and_keep`, `JT_pre_commit_insert`, `JT_pre_commit_refusals`                                                                                                                                                                                                                                                                                                     |
| `JT_SETUP_JCCS_Doctor.py`    | not created (SETUP-24): doctor is tested through the command line and by the `DOCTOR` group of plan 29 (`tests/JT/DOCTOR/`)                                                                                                                                                                                                                                                           |

`JT_epitech_preset` checks the strict settings and the TA limits of `epitech`; `JT_linux_and_gnu_presets` checks the
ruleset, the settings and the absence of limits of `linux` and `gnu`. `JT_strict_preset` and `JT_relaxed_preset`
were removed with their presets in 3.0.0.

### 7.2 Command line

`tests/JT/APPLICATION/JT_APPLICATION_JCCS_Init.py` exists (`JT_init_creates_and_is_idempotent`,
`JT_init_presets_and_existing_config`, `JT_init_git_hook`, `JT_init_pre_commit`, `JT_init_completion_and_prompt`,
`JT_init_wizard`, and since 3.0.0 `JT_init_addon_presets`, `JT_init_addon_presets_wizard`), through `run_main` in
temporary directories with a temporary `HOME` and a global `team` preset. It
covers I1 to I10, I12 to I15, I17 (`--dry-run` writes nothing: tree snapshot before and after) and I18, numbered
backups and `--list-presets`; I11 and I16 have no assertion of their own. `JT_completion_presets`
(`JT_APPLICATION_JCCS_Completion.py`) checks the completion of `init --preset` in bash, zsh and fish.

`JT_APPLICATION_JCCS_Doctor.py` exists (`JT_doctor_report`, `JT_doctor_launchers`, `JT_doctor_pipx_link`,
`JT_doctor_completion`, `JT_doctor_fix`, `JT_doctor_project_and_refusals`, `JT_doctor_addons_vanilla`,
`JT_doctor_addons`, `JT_doctor_addons_completion`) and covers D1 to D4, D6 to D9 and the tree snapshot; D5 and D10
have no test. `JT_DOCTOR_JCCS_Contract:JT_contract_confirm_needs_an_answer` covers D11. The `DOCTOR` group of plan 29
(`tests/JT/DOCTOR/`) breaks each state of `DOCTOR_CHECK_IDS` and checks its detection and repair.

## 8. Decisions

| ID         | Topic                  | Decision                                                                                                                                                                                                                            | Status                            |
|------------|------------------------|-------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------|-----------------------------------|
| `SETUP-01` | Preset format          | Overlay `.ini` with allowed keys and kept comments, rendered through `render_config_template`                                                                                                                                       | superseded (SETUP-31)             |
| `SETUP-02` | Silent creation        | `check` renders the built-in defaults (no preset); `init --preset none` gives the same bytes                                                                                                                                        | implemented                       |
| `SETUP-03` | `relaxed` rule list    | Explicit codes of the info-severity rules, guarded by `JT_relaxed_preset`; preset shipped                                                                                                                                           | superseded (SETUP-42)             |
| `SETUP-04` | `strict` preview rules | `[rules] enable = *`; preset shipped, built on `epitech` (SETUP-39)                                                                                                                                                                 | superseded (SETUP-42)             |
| `SETUP-05` | Wizard                 | 4 questions on stderr, defaults shown, prefix answers, 3 retries; no TTY = `-y`                                                                                                                                                     | implemented                       |
| `SETUP-06` | Write order            | Every question first, then an ordered action list; dry run prints the same list                                                                                                                                                     | implemented                       |
| `SETUP-07` | Backups                | `.bak`, then `.bak.1`, `.bak.2`; never overwritten                                                                                                                                                                                  | implemented                       |
| `SETUP-08` | Git hook               | `#!/bin/sh` script with `# jccs-hook: 1` marker, fails closed without `jccs`, `cd` to the root                                                                                                                                      | implemented                       |
| `SETUP-09` | JCCS-owned files       | A hook with the marker or a completion file with the JCCS header is replaced without `--force`                                                                                                                                      | implemented                       |
| `SETUP-10` | pre-commit merge       | Line-based insertion, no YAML dependency; unreadable layouts refused with the block printed                                                                                                                                         | implemented                       |
| `SETUP-11` | `pre-commit install`   | Never run by JCCS; printed as a next step                                                                                                                                                                                           | implemented                       |
| `SETUP-12` | Completion install     | Standard user paths of the guide; rc files never written by anyone (reading: SETUP-35)                                                                                                                                              | implemented                       |
| `SETUP-13` | Root `.gitignore`      | Only in a git work tree or when the file exists; lines skipped when already ignored                                                                                                                                                 | implemented                       |
| `SETUP-14` | Doctor statuses        | `ok`, `warning`, `error`, `skipped`; only `error` gives exit 4                                                                                                                                                                      | implemented                       |
| `SETUP-15` | Doctor network         | Only `install.update`, one request, 3 s, warning on failure, none with `--offline`                                                                                                                                                  | implemented                       |
| `SETUP-16` | Stale completion       | Byte comparison with `generate_completion`; zsh `emulate -L zsh` script is an error                                                                                                                                                 | implemented                       |
| `SETUP-17` | Doctor repairs         | Local, reversible, confirmed; no packages, no rc files, no hooks, no deletion                                                                                                                                                       | superseded (DOCTOR-02, DOCTOR-03) |
| `SETUP-18` | Doctor writes          | Nothing without `--fix`; with `--fix`, a log in the global `logs/` directory                                                                                                                                                        | implemented                       |
| `SETUP-19` | `info --check-env`     | Unchanged; doctor shares its check functions                                                                                                                                                                                        | implemented                       |
| `SETUP-20` | Hook cache             | Hooks keep `--ci` and add `--cache .JCCS/cache` (git hook and pre-commit `args`)                                                                                                                                                    | implemented                       |
| `SETUP-21` | Hook path              | `git rev-parse --git-path hooks/pre-commit`, never a hard-coded `.git/hooks/pre-commit`                                                                                                                                             | implemented                       |
| `SETUP-22` | Ignored local state    | `.JCCS/status` ignored by `PROJECT_GITIGNORE`, its upgrade, and the root lines of `init`                                                                                                                                            | implemented                       |
| `SETUP-23` | Doctor ignore repair   | Missing `PROJECT_GITIGNORE` lines go to `.JCCS/.gitignore`, never the root `.gitignore`                                                                                                                                             | implemented                       |
| `SETUP-24` | Doctor tests           | `JT_APPLICATION_JCCS_Doctor` through the command line; no `SETUP` group for doctor                                                                                                                                                  | implemented                       |
| `SETUP-25` | `project.hooks`        | Detection of the JCCS hook and the `jccs-check` entry; since 3.6.0 warnings for an old hook marker, an old `rev:` and a missing pre-commit hook, the hook rewritten by `--fix` (plan 29 §4.4)                                       | implemented                       |
| `SETUP-26` | Shared environment     | `sources/setup/environment.py`, used by `info --check-env` and three `install.*` checks                                                                                                                                             | implemented                       |
| `SETUP-27` | `install.ui`           | `ok` without `textual`; since 3.6.0 a warning for another version than the pin of plan 17, installed at the pin by `--fix` after a question (plan 29 §4.1)                                                                          | implemented                       |
| `SETUP-28` | `integrations.notify`  | `integrations.notify` since 3.6.0: a warning without `notify-send` nor `gdbus` when the project sets `[watch] notify = true` (plan 29 §4.6)                                                                                         | implemented                       |
| `SETUP-29` | Untouched config       | A `jccs.ini` equal to the built-in rendering of the running version is replaced without `--force` and without backup (open question 1)                                                                                              | implemented                       |
| `SETUP-30` | Edited config          | Kept without `--preset`, while hooks, completion and `.gitignore` still run; `--preset` without `--force` is exit 2; `--force` alone resets it after a backup (open question 2; changes I1)                                         | implemented                       |
| `SETUP-31` | Preset format          | `[preset]` metadata plus any `jccs.ini` section and key, validated by the `jccs.ini` loader and `build_plan`; supersedes the allowed keys of SETUP-01; format 1 in 2.2.0, 2 in 3.0.0, 3 since 3.5.0                                 | implemented                       |
| `SETUP-32` | Preset sources         | A path, a built-in preset, or `<global>/presets/<name>.ini`; built-in names win; `none` reserved; default `none` superseded by SETUP-38                                                                                             | implemented                       |
| `SETUP-33` | `extends`              | Base applied first, per-key merge (child wins), depth 8, loops refused                                                                                                                                                              | implemented                       |
| `SETUP-34` | `--list-presets`       | Lists built-in then global presets with source and summary, invalid ones with their error; alone on the command line                                                                                                                | implemented                       |
| `SETUP-35` | rc files               | `init` reads rc files (never writes) to skip a completion or prompt already loaded and the zsh `fpath` line; relaxes the "never read" part of SETUP-12                                                                              | implemented                       |
| `SETUP-36` | Preset binding         | `init` binds the rendered preset with `sources.engine.plan.build_plan` (selection and binding only, no analysis), from `sources/setup/project_init.py:validated_config`; `build_plan` is the only engine import of `sources/setup/` | implemented                       |
| `SETUP-37` | Preset completion      | `init --preset <TAB>` offers the built-in presets, the `*.ini` presets of the global `presets/` folder and `none`                                                                                                                   | implemented                       |
| `SETUP-38` | Default preset         | `epitech` ships (strict settings, TA `[limits]`) and is the default of `init` without `--preset`; `--preset none` gives the built-in defaults; `check` keeps no preset (SETUP-02)                                                   | implemented                       |
| `SETUP-39` | Built-in presets       | strict extends epitech (inherits strictness and TA limits); relaxed has no limits (it would otherwise always fail on the TA thresholds)                                                                                             | superseded (SETUP-42)             |
| `SETUP-40` | Addon presets          | `init` lists `<addon>:<name>` presets of installed addons; writing one enables every addon of its chain in `[addons] enable` with the current `[jccs] version` (REG-12)                                                             | implemented                       |
| `SETUP-41` | Doctor addons group    | Group `addons` of section 4.10; never removes an addon; installs one only as an R2 repair after its own question (DOCTOR-03)                                                                                                        | implemented                       |
| `SETUP-42` | Built-in presets 3.0.0 | One preset per C ruleset: `epitech` (default, TA `[limits]`), `linux`, `gnu`; `strict` and `relaxed` removed, users write their own in `<global>/presets/`                                                                          | implemented                       |

## 9. Invariants and limits

INVARIANT: `init` never overwrites a file it does not own without `--force`, and never without a backup that is
           itself never overwritten (`JT_APPLICATION_JCCS_Init`, `JT_SETUP_JCCS_Hooks:JT_backups_and_atomic_writes`).
INVARIANT: `init --dry-run` writes nothing, inside or outside the project (`JT_APPLICATION_JCCS_Init`, tree snapshot).
INVARIANT: `init` writes nothing before the last wizard answer and the last refusal: `plan_init` raises every refusal
           before `apply_actions` (`JT_APPLICATION_JCCS_Init:JT_init_wizard`, `JT_init_git_hook`).
INVARIANT: without a preset, `render_config_template` gives the bytes `check` writes
           (`JT_SETUP_JCCS_Presets:JT_preset_default_rendering_unchanged`).
INVARIANT: a preset can set any key `jccs.ini` accepts, and its rendering loads with the preset values
           (`JT_SETUP_JCCS_Presets:JT_preset_sets_any_key`).
INVARIANT: an invalid preset is refused with exit 3 before anything is written (`JT_init_presets_and_existing_config`).
INVARIANT: `doctor` without `--fix` writes nothing and creates no directory, `.JCCS` and the global directory
           included (`JT_APPLICATION_JCCS_Doctor`, tree snapshot of the project and `HOME`).
INVARIANT: `doctor --fix` never edits shell rc files and never deletes a file (`sources/setup/repairs.py` has no such
           operation; `JT_APPLICATION_JCCS_Doctor:JT_doctor_fix`).
INVARIANT: `doctor --fix` runs an installer or edits a committed file only after a question of its own, never with
           `-y` alone, never with `--no-install` (`JT_DOCTOR_JCCS_Faults`,
           `JT_DOCTOR_JCCS_Contract:JT_contract_confirm_needs_an_answer`).
LIMIT:     the `major` and `minor` limits of `epitech` are the thresholds of the TA, not a rule of the coding style
           document; the verdict is advisory.
INVARIANT: `init` without `--preset` renders `epitech` (`JT_APPLICATION_JCCS_Init:JT_init_creates_and_is_idempotent`,
           `JT_init_wizard`).
LIMIT:     `--preset` completion offers names only, not paths.
LIMIT:     line numbers of merged base keys point to the base file only when the error comes from loading it; an
           error found by `build_plan` in the rendered file names no line.
LIMIT:     `doctor` finds completion files only at the paths of section 4.4; a file in another `fpath` directory is
           not seen.
LIMIT:     `shell.prompt`, the rc part of `shell.completion.*` and the rc reading of `init` look for literal text and
           miss rc files that source other files.
LIMIT:     the pre-commit merge refuses valid YAML layouts it cannot edit safely; the user pastes the printed block.
LIMIT:     `doctor` prints no line for an applied repair; the second run and the log under `<global dir>/logs/` show it.
TODO:      `sources/outputs/json/doctor.schema.json` and a schema test of `doctor --json` (section 4.5).
TODO:      a fake fetcher test of `install.update` that serves a newer and the latest release;
           `tests/JT/DOCTOR/faults.py` covers only an unreachable server (`update_unreachable`).

## 10. Open questions

1. Answered by SETUP-29: an untouched generated file is replaced without `--force` and without backup.
2. Answered by SETUP-30: on an edited configuration, `init` without `--preset` installs the extras and keeps the file.
3. Should `--dry-run` also print the rendered `jccs.ini` (long: every rule block), or a `--show-config` flag?
4. Answered by plan 29 (DOCTOR-02, 3.6.0): `doctor --fix` rewrites a JCCS git hook that differs from the one `init`
   writes now (R1), the old file kept as `pre-commit.bak-<time>`.
5. Answered: a preset can set `[jccs] min_jccs_version` itself, which is copied into `jccs.ini`; `[preset]
   min_jccs_version` guards the preset.
