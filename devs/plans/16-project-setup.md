# 16: Project setup

Code:    sources/setup/, sources/configs/preset.py, sources/configs/presets/, sources/subcommands/{init,doctor}/
Plans:   02-cli-specification.md, 05-configuration-system.md, 10-integrations.md, 12-distribution-and-maintenance.md
Checked: 2026-12-08
Status:  partial
Version: 2.2.0
Prefix:  SETUP-

How a project is set up with `jccs init` (presets, hooks, completion) and how an installation is diagnosed and
repaired with `jccs doctor`. `doctor` is implemented (section 4, with the deviations of SETUP-23 to SETUP-28); presets
and `init` are not.

## 1. Purpose and scope

Today `jccs check` creates `.JCCS/` silently with a configuration that holds every default. Users then edit it by
hand, write their git hook from the documentation, and find broken shell completion files by accident (the zsh
script of 2.1.0 and earlier fails on file names). This plan decides:

- the three presets and how one is rendered into `.JCCS/.jccs.ini`;
- `jccs init`: wizard, flags, hooks, completion install, `.gitignore`, dry run and backups;
- `jccs doctor`: the check catalogue, output, JSON, repairs and network use.

Out of scope:

- the configuration keys themselves (plan 05), the prompt snippets (plan 14), the hooks shipped in
  `.pre-commit-hooks.yaml` (plan 10), the update mechanism (plan 12);
- editing shell rc files: neither `init` nor `doctor` ever does it (SETUP-12, SETUP-17).

## 2. Presets

### 2.1 Format

A preset is an overlay, not a full configuration file. It lives in `sources/configs/presets/<name>.ini`, uses the
`.jccs.ini` dialect, and MAY set only these keys:

| Section   | Keys allowed in a preset                                   |
|-----------|------------------------------------------------------------|
| `[jccs]`  | `fail_on`, `max_errors`, `strict_heuristics`               |
| `[rules]` | `enable`, `disable`                                        |

- The first comment line is `# preset: <name>`; the following comment lines, up to the first blank line, are the
  description printed by the wizard and written in the header of the rendered file.
- Comment lines directly above a key are kept and written above that key in the rendered file (section 2.3).
- Any other section or key in a preset is a packaging bug: `sources/configs/preset.py:load_preset` raises
  `RuleDefinitionError`-style internal errors (exit 1) and a JarTest loads every preset (section 7.1).

### 2.2 Content

`sources/configs/presets/epitech.ini`:

```ini
# preset: epitech
# The Epitech coding style as JCCS checks it: every stable rule; minor, major and fatal findings fail the run.

[jccs]
# Findings of severity minor and above fail the run; info findings are only shown.
fail_on = minor
# No failing finding is tolerated.
max_errors = 0
# Heuristic checks give review items that never fail the run.
strict_heuristics = false

[rules]
# Stable rules only: no preview rule is turned on.
enable =
disable =
```

`sources/configs/presets/strict.ini`:

```ini
# preset: strict
# Every rule, preview rules included; every finding and every heuristic review item fails the run.

[jccs]
# Every severity fails the run, info included.
fail_on = info
# No failing finding is tolerated.
max_errors = 0
# Heuristic review items count as findings.
strict_heuristics = true

[rules]
# Every rule, preview rules included.
enable = *
disable =
```

`sources/configs/presets/relaxed.ini`:

```ini
# preset: relaxed
# For a project that adopts the style step by step: only major and fatal findings fail, up to 10 are tolerated,
# and the rules of severity info are off.

[jccs]
# Only major and fatal findings fail the run.
fail_on = major
# Up to 10 failing findings are tolerated; lower it as the project improves.
max_errors = 10
# Heuristic review items never fail the run.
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

- `epitech` sets the built-in defaults of `sources/constants.py:JCCS_KEYS` explicitly; its effective
  configuration MUST equal the one of an empty `.jccs.ini` (INVARIANT, section 11).
- `strict` turns preview rules on with `enable = *` (`[rules] enable` turns on preview rules, plan 05). No built-in
  rule is in preview on 2026-12-04, so today `strict` differs from `epitech` by the thresholds only.
- `relaxed` lists the rules by code rather than by category: `advanced` and `extensions` may later hold rules of
  another severity. A JarTest asserts that the list equals the built-in rules whose rule severity is `info`
  (section 7.1). Checks of severity `info` inside other rules (two checks of `C-O4`) stay on; with `fail_on = major`
  they never fail the run.

### 2.3 Rendering

`sources/configs/project.py:render_config_template` gains a `preset` parameter:

```text
render_config_template(rules, preset=load_preset("epitech")) -> str
```

1. Header: the existing 5 comment lines, then `# Preset: <name> (jccs init --preset <name>).` and the preset
   description lines, then a blank line.
2. Fixed sections (`FIXED_SECTIONS`, plus the 2.2.0 sections of plan 05): for each key, the generic description
   comment and `# One of:` line as today, then the preset comment lines of that key, then `key = <value>` where the
   value is the preset value when the preset sets the key, else the default.
3. List values from a preset keep the preset layout (one item per indented line when the preset used it).
4. The commented `[rule:<id>]` blocks and the `[override:<glob>]` example follow, unchanged.

The rendered file MUST load with `load_project_config` and give the preset values (test per preset).

### 2.4 Relation to the silent creation of `check`

- `ensure_project_directory` keeps its behaviour and its callers. It renders the `epitech` preset, so a project
  created by `check` and a project created by `jccs init` (default preset) have the same effective configuration;
  the file of `check` differs only by the preset header and comments.
- `check` never writes hooks, completion files or the root `.gitignore`; only `init` and `doctor --fix` do.
- `init` reuses `ensure_project_directory` for the parts it creates (`.JCCS/`, `.JCCS/rules/`, `.JCCS/.gitignore`)
  and writes the configuration itself (preset choice, backup).

## 3. `jccs init`

### 3.1 Synopsis and flags

```text
jccs init [-r <dir>] [--preset <name>] [--force] [--hooks <git|pre-commit|none>] [--completion] [--prompt]
          [--gitignore | --no-gitignore] [-y] [--dry-run]
```

| Flag             | Value                           | Default      | Effect                                                         |
|------------------|---------------------------------|--------------|----------------------------------------------------------------|
| `-r`, `--root`   | directory                       | current dir  | Directory where `.JCCS/` is created (no upward discovery)      |
| `--preset`       | `epitech`, `strict`, `relaxed`  | `epitech`    | Preset rendered into `.JCCS/.jccs.ini`                         |
| `--force`        | -                               | off          | Replace an existing `.jccs.ini` or foreign hook, after backup  |
| `--hooks`        | `git`, `pre-commit`, `none`     | `none`       | Git hook to install (section 3.5, 3.6)                         |
| `--completion`   | -                               | off          | Install the completion script of the current shell (3.7)       |
| `--prompt`       | -                               | off          | Print the prompt snippet instructions (3.8)                    |
| `--gitignore`    | -                               | on           | Add `.JCCS/cache/`, `.JCCS/logs/`, `.JCCS/status` to the root `.gitignore` |
| `--no-gitignore` | -                               | off          | Leave the root `.gitignore` alone                              |
| `-y`, `--yes`    | -                               | off          | No wizard: flags and defaults only                             |
| `--dry-run`      | -                               | off          | Print the actions, write nothing                               |

- `-r` names the root itself: `init` does not search upward, because its job is to create the marker that the
  upward search looks for. When a parent directory already holds `.JCCS/`, `init` prints a warning
  (`a parent directory is already a JCCS project: <path>; this creates a nested project`) and continues.
- `-r` that does not exist or is not a directory is a usage error (exit 2).

### 3.2 Wizard

The wizard runs when stdin and stdout are TTYs and `-y` is not given. Without a TTY and without `-y`, `init` behaves
as with `-y` (no prompt, defaults and flags). A question whose flag is on the command line is not asked.

```text
jccs init: set up /home/user/project
Preset - epitech: every stable rule, minor and above fail; strict: every rule, everything fails;
relaxed: major and above fail, 10 tolerated.
Preset (epitech, strict, relaxed) [epitech]:
Git hook (none, git, pre-commit) [none]: git
Install the zsh completion in ~/.zfunc/_jccs? [y/N]: y
Show how to add JCCS to the zsh prompt? [y/N]:
```

| Order | Question       | Answers                         | Default | Asked when                                         |
|-------|----------------|---------------------------------|---------|----------------------------------------------------|
| 1     | Preset         | `epitech`, `strict`, `relaxed`  | epitech | `--preset` absent                                  |
| 2     | Git hook       | `none`, `git`, `pre-commit`     | none    | `--hooks` absent; `git` offered in a work tree only |
| 3     | Completion     | `y`, `n`                        | n       | `--completion` absent and `$SHELL` is bash/zsh/fish |
| 4     | Prompt         | `y`, `n`                        | n       | `--prompt` absent and `$SHELL` is bash/zsh/fish     |

- Answers are case-insensitive; an empty answer takes the default; a unique prefix is accepted (`s` = `strict`).
- An invalid answer prints `Please answer one of: <answers>.` and asks again, at most 3 times; the third invalid
  answer stops with exit 2.
- Questions go to stderr, so `--dry-run` output on stdout stays clean.
- Ctrl-C or end of input at any question stops with exit 130. Nothing is written: every write happens after the last
  question (SETUP-06).

### 3.3 Actions, dry run and output

`sources/setup/actions.py:plan_init` turns the answers into an ordered list of actions; `apply_actions` executes
them. Both `--dry-run` and the real run print the same list.

| Kind      | Meaning                                   |
|-----------|-------------------------------------------|
| `create`  | new file or directory                     |
| `backup`  | copy an existing file before replacing it |
| `replace` | write over an existing file               |
| `append`  | add lines to an existing file             |
| `insert`  | add a block inside an existing file       |
| `keep`    | already as wanted, nothing to do          |
| `print`   | instructions only                         |

Order: backups, `.JCCS/` and its content, root `.gitignore`, hook, completion file, then printed instructions.

`jccs init --hooks git --completion --dry-run` in a fresh git repository, `SHELL=/bin/zsh`:

```text
jccs init: dry run, nothing is written.
create   .JCCS/
create   .JCCS/.jccs.ini                 preset epitech
create   .JCCS/rules/
create   .JCCS/.gitignore
append   .gitignore                      .JCCS/cache/, .JCCS/logs/, .JCCS/status
create   .git/hooks/pre-commit           jccs check --changed-only :staged --ci --cache .JCCS/cache (executable)
create   ~/.zfunc/_jccs                  jccs --completion zsh
print    ~/.zshrc                        fpath=(~/.zfunc $fpath) before compinit
```

The real run prints the same lines with `created`, `appended`, ... and ends with the next steps:

```text
Next steps:
  Add this line to ~/.zshrc, before compinit:  fpath=(~/.zfunc $fpath)
  Open a new terminal (run rm -f ~/.zcompdump* if completion does not load).
  Check the project:  jccs check
```

- Project paths are relative to the root; paths in the home directory start with `~`.
- A failed action stops the run with exit 4 and the message of the error; the lines printed before it tell what was
  done. Earlier actions are not undone (they are each complete and valid on their own).

### 3.4 Existing configuration and backups

- `.JCCS/.jccs.ini` exists and `--force` is absent: exit 2, `jccs: error: <root> is already initialised
  (.JCCS/.jccs.ini exists).` with `hint: Use --force to replace it (a backup is kept).` The check happens before the
  wizard, so no question is asked in vain.
- With `--force`: `backup .JCCS/.jccs.ini -> .JCCS/.jccs.ini.bak`, then `replace`. When `.jccs.ini.bak` exists, the
  backup is `.jccs.ini.bak.1`, then `.bak.2`, and so on: a backup is never overwritten (SETUP-07).
- `.JCCS/` without `.jccs.ini` (deleted by the user) is not "initialised": the configuration is created, the other
  parts are completed by `ensure_project_directory`.
- Custom rules, logs, cache and fix journals are never touched by `init`, with or without `--force`.

### 3.5 `--hooks git`

- The root MUST be inside a git work tree (`git rev-parse --is-inside-work-tree` prints `true`), else exit 4
  (`--hooks git needs a git work tree`). Git missing from `PATH` is the same error.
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

- `--ci` turns the result cache off unless `--cache` names a directory (plan 09); the hook passes the default
  cache directory so that a commit reuses the results of the local runs and stays fast (SETUP-20). When the preset
  or the existing configuration sets another `cache_dir`, that path is used instead of `.JCCS/cache`.

With a JCCS root in `firmware/` of the work tree, the line `cd -- 'firmware' || exit 1` is inserted before `exec`.
The path is single-quoted with the shell quoting of `sources/cli/completion.py:_sh_quote`.

- File mode: `0755`. The file is written atomically (temporary file in the hooks directory, `chmod`, rename).
- Existing hook, handled in this order:

| Existing `pre-commit`                         | Without `--force`                     | With `--force`                     |
|-----------------------------------------------|---------------------------------------|------------------------------------|
| none                                          | `create`                              | `create`                           |
| identical bytes                               | `keep`                                | `keep`                             |
| has the `# jccs-hook:` marker, other content  | `replace` (JCCS-owned file, upgrade)  | `replace`                          |
| anything else (user hook, husky, pre-commit)  | exit 4, nothing written               | `backup` to `pre-commit.bak`, `replace` |

- The exit 4 message names the file and suggests `--hooks pre-commit` or `--force`. The `.bak` naming follows
  section 3.4 (never overwritten).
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
- `init` does not run `pre-commit install`: it prints `Run: pre-commit install` when the git hook of pre-commit is
  not installed yet (the hook file does not mention `pre-commit`). SETUP-11.
- `--hooks pre-commit` outside a git work tree is allowed with a warning (the file is still valid configuration).

### 3.7 `--completion`

- Shell: basename of `$SHELL`. Not `bash`, `zsh` or `fish` (or unset): exit 4, `cannot detect a supported shell
  (SHELL=<value>); use jccs --completion <shell> by hand`.
- Content: `sources/cli/completion.py:generate_completion(<root spec>, <shell>)`, the same bytes as
  `jccs --completion <shell>`.

| Shell | File written                                                            | Line printed for the rc file                         |
|-------|-------------------------------------------------------------------------|------------------------------------------------------|
| bash  | `${XDG_DATA_HOME:-~/.local/share}/bash-completion/completions/jccs`     | none; note: needs the `bash-completion` package      |
| zsh   | `${ZDOTDIR:-~}/.zfunc/_jccs`                                             | `fpath=(~/.zfunc $fpath)` in `~/.zshrc`, before `compinit` |
| fish  | `${XDG_CONFIG_HOME:-~/.config}/fish/completions/jccs.fish`             | none                                                 |

These are the paths of `docs/guides/shell-completion.md`. Parent directories are created (mode `0755`).

- Existing file: identical bytes -> `keep`; first 3 lines contain `generated by \`jccs --completion` (a JCCS file of
  any version) -> `replace`; any other content -> exit 4 unless `--force` (then `backup` and `replace`).
- For zsh, the next steps always include `rm -f ~/.zcompdump*`, because zsh caches completion functions.
- `init` MUST NOT read nor write rc files (`~/.bashrc`, `~/.zshrc`, `config.fish`); it prints the line (SETUP-12).

### 3.8 `--prompt`

Prints, for the shell of `$SHELL`, the instructions of plan 14: the command `jccs prompt --shell <shell>` and the
rc line that loads its output. Nothing is written. An unsupported shell prints the list of `--shell` values instead.

### 3.9 `.gitignore`

- `.JCCS/.gitignore` (created by `ensure_project_directory`) ignores `cache/`, `logs/` and `fix-journal/` in
  2.1.0. In 2.2.0, `sources/constants.py:PROJECT_GITIGNORE` gains `status` (the prompt status file written by
  every `check`, plan 14), and `_upgrade_gitignore` adds it to the generated files of older versions on the next
  run. The root lines are added for tools that read only the root `.gitignore` (archives, editors, packagers).
- Added only when the root is inside a git work tree or a root `.gitignore` already exists; otherwise `keep` with
  the note `not a git work tree`.
- Lines: `.JCCS/cache/`, `.JCCS/logs/` and `.JCCS/status`, under the comment `# JCCS local state (jccs init)`.
  A line is skipped when the file already holds it (exact match after stripping) or when `git check-ignore -q`
  reports the path as ignored. When `cache_dir` of the preset is not under `.JCCS/`, its path is added too.
- `--gitignore` and `--no-gitignore` together are a usage error (exit 2).

### 3.10 Exit codes of `init`

| Code  | When                                                                                     |
|-------|------------------------------------------------------------------------------------------|
| `0`   | created (also when every action is `keep`), or dry run printed                           |
| `1`   | internal error                                                                           |
| `2`   | usage; already initialised without `--force`; 3 invalid wizard answers                  |
| `4`   | `--hooks git` outside a work tree; foreign hook or completion file without `--force`; unreadable `.pre-commit-config.yaml`; unsupported shell for `--completion`; write error |
| `130` | interrupted (wizard or writes)                                                           |

### 3.11 Flag interactions of `init`

| ID  | Rule                                                                       | Result                                       |
|-----|----------------------------------------------------------------------------|----------------------------------------------|
| I1  | `.JCCS/.jccs.ini` exists, no `--force`                                     | exit 2, checked before the wizard            |
| I2  | `--hooks git` outside a git work tree, or git missing                      | exit 4                                       |
| I3  | `--hooks git`, foreign `pre-commit` hook, no `--force`                     | exit 4, nothing written                      |
| I4  | `--gitignore` with `--no-gitignore`                                        | exit 2                                       |
| I5  | `--dry-run` with `--force`                                                 | allowed: backup actions listed               |
| I6  | `--dry-run` with a TTY and without `-y`                                    | wizard runs, then the actions are printed    |
| I7  | no TTY and no `-y`                                                         | same as `-y`                                 |
| I8  | `--preset` or `--hooks` with an unknown value                              | exit 2                                       |
| I9  | `--completion` with an unsupported `$SHELL`                                | exit 4                                       |
| I10 | `--prompt` with an unsupported `$SHELL`                                    | allowed: prints the list of shells           |
| I11 | `--force` without an existing file to replace                              | allowed, no effect                           |
| I12 | `-y` with explicit flags                                                   | allowed: flags win, defaults fill the rest   |
| I13 | Ctrl-C or end of input in the wizard                                       | exit 130, nothing written                    |
| I14 | `--hooks pre-commit` outside a git work tree                               | allowed with a warning                       |
| I15 | parent directory already a JCCS project                                    | warning, nested project created              |

## 4. `jccs doctor`

### 4.1 Synopsis and flags

```text
jccs doctor [-r <dir>] [--only <group>]... [--offline] [--json] [--fix [-y]]
```

| Flag           | Value                                                 | Default     | Effect                                         |
|----------------|-------------------------------------------------------|-------------|------------------------------------------------|
| `-r`, `--root` | directory                                             | current dir | Start of the project discovery                 |
| `--only`       | `install`, `shell`, `project`, `global`, `integrations` | all groups | Run these groups only (repeatable, union)     |
| `--offline`    | -                                                     | off         | Skip `install.update`, the only network check  |
| `--json`       | -                                                     | off         | JSON on stdout (section 4.5)                   |
| `--fix`        | -                                                     | off         | Apply the safe local repairs, then re-check    |
| `-y`, `--yes`  | -                                                     | off         | No confirmation for `--fix`                    |

`info --check-env` stays as it is (narrow, script-friendly, plan 08). `doctor` reuses its building blocks:
`sources/setup/environment.py` (`python_status`, `dependency_status`, `builtin_rules_status`) is called by both
`sources/subcommands/info/handler.py:environment_checks` and `install.python`, `install.dependencies` and
`install.rules` (SETUP-26).

### 4.2 Statuses

Each check gives one result: `ok`, `warning`, `error` or `skipped`, a one-line message, an optional fix hint (a
command or a sentence) and `fixable` (whether `--fix` repairs it). `skipped` is used for checks that do not apply
(outside a project, `--offline`, a group not selected through a dependency) and never changes the exit code.

### 4.3 Check catalogue

Checks run in this order; within a group, a failed check MAY mark the checks that depend on it `skipped`
(`project.directory` missing skips the other project checks).

| ID                        | Group        | Checks                                        | How                                                                  | On failure                              | Fix hint                                         | `--fix` |
|---------------------------|--------------|-----------------------------------------------|----------------------------------------------------------------------|-----------------------------------------|--------------------------------------------------|---------|
| `install.python`          | install      | Python >= 3.12                                | `sys.version_info` vs `MINIMUM_PYTHON`                               | error                                   | install Python 3.12 or newer                     | no      |
| `install.dependencies`    | install      | pinned runtime dependencies                   | `importlib.metadata.version` vs `RUNTIME_DEPENDENCIES`               | error                                   | reinstall JCCS with its installer                | no      |
| `install.rules`           | install      | built-in rules load                           | `RuleCatalog.load()`                                                 | error                                   | reinstall JCCS                                   | no      |
| `install.method`          | install      | install method known                          | `sources/integrations/update/installers.py:detect_install`           | warning when `unknown`                  | reinstall with pipx or from a git checkout       | no      |
| `install.path`            | install      | `jccs` on `PATH` is the running one           | `shutil.which("jccs")`, `os.path.realpath` of it vs the running entry | warning (absent or another one first)   | the directory to put first in `PATH`             | no      |
| `install.update`          | install      | newer release                                 | `available_releases` + `select_latest`, one request, 3 s timeout     | warning (newer, or unreachable)         | `jccs update`                                    | no      |
| `install.ui`              | install      | optional `[ui]` extra                         | `importlib.metadata.version("textual")` vs the pin of plan 17        | ok when absent; warning on another version (SETUP-27) | `pipx inject jarbin-c-coding-style textual==<pin>` | no |
| `shell.completion.bash`   | shell        | bash completion current                       | section 4.4                                                          | warning (stale)                         | `jccs --completion bash > <path>`                | yes     |
| `shell.completion.zsh`    | shell        | zsh completion current                        | section 4.4                                                          | warning (stale), error (old `emulate` script) | `jccs --completion zsh > <path> && rm -f ~/.zcompdump*` | yes |
| `shell.completion.fish`   | shell        | fish completion current                       | section 4.4                                                          | warning (stale)                         | `jccs --completion fish > <path>`                | yes     |
| `shell.prompt`            | shell        | prompt snippet installed                      | rc file of `$SHELL` read for the plan 14 marker                      | ok when absent (optional)               | `jccs prompt --shell <shell>`                    | no      |
| `project.directory`       | project      | `.JCCS/` exists                               | `stat`                                                               | warning                                 | `jccs init` (`jccs check creates it` until then) | yes     |
| `project.config`          | project      | configuration valid                           | `load_project_config` (plus the 2.2.0 global merge of plan 05)       | error (loader message and line)         | the loader hint                                  | no      |
| `project.rules`           | project      | custom rules valid                            | `RuleCatalog.load([<rules_dir>])`                                    | error                                   | `jccs rule --validate <file>`                    | no      |
| `project.cache`           | project      | result cache healthy                          | SQLite `mode=ro` URI, `PRAGMA quick_check`, file size                | warning (corrupt, or over 512 MiB)      | `jccs doctor --fix`; over 512 MiB `jccs --clean` | yes (corrupt: moved aside) |
| `project.journal`         | project      | fix journals readable                         | `list_journals`, `manifest.json` parsed                              | warning (unreadable manifest)           | delete the journal directory named               | no      |
| `project.hooks`           | project      | hook or pre-commit entry                      | hook marker `# jccs-hook:`, `id: jccs-check` in `.pre-commit-config.yaml`, its `rev` | ok when none; warning (old marker, old `rev`, pre-commit hook not installed; SETUP-25) | `jccs init --hooks <kind> --force`, `pre-commit install` | no |
| `project.gitignore`       | project      | cache, logs, journals and status ignored      | `git check-ignore -q` on `.JCCS/status` and a path inside `cache/`, `logs/`, `fix-journal/` | warning              | add them to `.JCCS/.gitignore` (SETUP-23)        | yes     |
| `global.directory`        | global       | `~/.JCCS-global` writable, mode `0700`        | `JCCS_GLOBAL_DIR` or home path, `os.access`, `stat`                  | ok when absent; error (not writable); warning (mode) | `chmod 700 <dir>`                     | yes (mode) |
| `global.config`           | global       | `config.ini` valid                            | global configuration reader of plan 05                               | error                                   | the loader hint                                  | no      |
| `global.history`          | global       | `history.sqlite` healthy                      | SQLite `mode=ro`, `quick_check`, schema version (plan 13)            | error                                   | `jccs doctor --fix`                              | yes (moved aside) |
| `global.projects`         | global       | `projects/*.json` readable                    | `json.loads` of each file                                            | warning (names the files)               | `jccs doctor --fix`                              | yes (moved aside) |
| `integrations.git`        | integrations | git available                                 | `shutil.which("git")`                                                | warning                                 | install git                                      | no      |
| `integrations.notify`     | integrations | `notify-send` or `gdbus` available            | `shutil.which`                                                       | warning (`watch --notify` unavailable)  | install libnotify (`notify-send`); SETUP-28      | no      |

- Project checks run when the discovered root holds `.JCCS/` or `.git`, or when `-r` is given; otherwise they are
  `skipped` with `not inside a project`. `project.gitignore` and the hook part of `project.hooks` are `skipped`
  outside a git work tree.
- `global.*` checks never create the global directory: an absent directory is `ok` (`not created yet`).
- The corrupt-file repair moves `<name>` to `<name>.corrupt-<UTC YYYYMMDDTHHMMSSZ>` in the same directory, as
  required by the spec (section 1), so the data can still be inspected.

### 4.4 Completion files

For each shell, candidate files are looked up in this order; the first existing file is checked:

| Shell | Candidates                                                                                                    |
|-------|---------------------------------------------------------------------------------------------------------------|
| bash  | `${XDG_DATA_HOME:-~/.local/share}/bash-completion/completions/jccs`, `/usr/share/bash-completion/completions/jccs`, `/etc/bash_completion.d/jccs` |
| zsh   | `${ZDOTDIR:-~}/.zfunc/_jccs`, `~/.oh-my-zsh/custom/completions/_jccs`, `/usr/local/share/zsh/site-functions/_jccs`, `/usr/share/zsh/site-functions/_jccs` |
| fish  | `${XDG_CONFIG_HOME:-~/.config}/fish/completions/jccs.fish`, `/usr/share/fish/vendor_completions.d/jccs.fish` |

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
  ok       config                .JCCS/.jccs.ini valid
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

- Status words are coloured (green, yellow, red, dim) and always written, so colour is never the only signal.
- The exit code is printed by nothing; it follows section 4.8.

JSON (`--json`), schema file `sources/outputs/json/doctor.schema.json`:

```json
{
  "schema_version": 1,
  "jccs_version": "2.2.0",
  "root": "/home/user/project",
  "offline": false,
  "groups": ["install", "shell", "project", "global", "integrations"],
  "checks": [
    {"id": "shell.completion.zsh", "group": "shell", "status": "error",
     "message": "/home/user/.zfunc/_jccs: old script, file name completion fails",
     "hint": "jccs --completion zsh > ~/.zfunc/_jccs && rm -f ~/.zcompdump*",
     "fixable": true, "details": {"path": "/home/user/.zfunc/_jccs", "shell": "zsh"}}
  ],
  "summary": {"ok": 20, "warning": 1, "error": 1, "skipped": 2, "fixable": 1},
  "repairs": []
}
```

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
3. Print the repairs, one line each (`regenerate ~/.zfunc/_jccs`, `move ~/.JCCS-global/history.sqlite aside`), then
   ask `Apply 2 repairs? [y/N]` on stderr. `-y` skips the question. Without a TTY on stdin and without `-y`: exit 2
   (`--fix needs a terminal to confirm.`, hint `Add -y to repair without a question.`). A declined answer prints
   `Nothing repaired.` and exits on the first results.
4. Apply each repair; a failed repair is reported and does not stop the others.
5. Run the selected checks again and print them; the exit code follows the second run.

Repairs, all local and reversible by hand:

| Check                   | Repair                                                                   |
|-------------------------|--------------------------------------------------------------------------|
| `shell.completion.*`    | rewrite the JCCS-generated file at its path with `generate_completion`   |
| `project.directory`     | `ensure_project_directory` (preset `epitech` once presets exist)         |
| `project.cache`         | move the corrupt `cache.sqlite` aside (the next `check` rebuilds it)     |
| `project.gitignore`     | add the missing `PROJECT_GITIGNORE` lines to `.JCCS/.gitignore`          |
| `global.directory`      | `chmod 0700`                                                             |
| `global.history`        | move `history.sqlite` aside                                              |
| `global.projects`       | move each unreadable `projects/<id>.json` aside                          |

`doctor --fix` MUST NOT install, upgrade or remove packages, MUST NOT edit shell rc files, MUST NOT write git hooks
or `.pre-commit-config.yaml`, and MUST NOT delete a file (corrupt files are moved). With `--fix`, a log of the
repairs is written to `<global dir>/logs/doctor-<UTC timestamp>.log`; without `--fix`, `doctor` writes nothing.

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

## 5. Module layout

| Path                                       | Holds                                                                   |
|--------------------------------------------|-------------------------------------------------------------------------|
| `sources/configs/preset.py`                | `Preset`, `load_preset`, `PRESET_NAMES`, allowed keys                   |
| `sources/configs/presets/*.ini`            | the three presets of section 2.2                                        |
| `sources/setup/actions.py`                 | `Action`, `plan_init`, `apply_actions`, backup naming                   |
| `sources/setup/wizard.py`                  | questions, answer parsing, retry limit                                  |
| `sources/setup/hooks.py`                   | `render_git_hook`, hook path lookup (`--git-path`), marker parsing               |
| `sources/setup/precommit.py`               | `merge_pre_commit` (line-based, section 3.6)                            |
| `sources/setup/shells.py`                  | shell detection, completion paths, rc lookup (read-only)                |
| `sources/setup/gitignore.py`               | root `.gitignore` lines of `init` (not used by `doctor`, SETUP-23)      |
| `sources/setup/doctor.py`                  | `CheckResult`, `Repair`, `DoctorContext`, `GROUP_CHECKS`, `run_checks`  |
| `sources/setup/environment.py`             | checks shared with `info --check-env` (SETUP-26)                        |
| `sources/setup/repairs.py`                 | repairs of section 4.7                                                  |
| `sources/subcommands/init/`                | `command.py`, `handler.py`: `run_init`                                  |
| `sources/subcommands/doctor/`              | `command.py`, `handler.py`: `run_doctor`, text and JSON rendering       |
| `sources/outputs/json/doctor.schema.json`  | schema of section 4.5                                                   |

`sources/setup/` MAY import `configs`, `rules`, `cli.completion`, `integrations` and `fixers.journal`; it MUST NOT
import `engine` (no analysis runs in `init` or `doctor`).

## 6. Environment

| Variable          | Used for                                                           |
|-------------------|--------------------------------------------------------------------|
| `HOME`            | completion paths, rc files, global directory                       |
| `SHELL`           | shell detection                                                    |
| `XDG_DATA_HOME`   | bash completion path                                               |
| `XDG_CONFIG_HOME` | fish completion path                                               |
| `ZDOTDIR`         | zsh rc file and `.zfunc` path                                      |
| `JCCS_GLOBAL_DIR` | global directory (plan 13 section 2)                               |
| `PATH`            | `install.path`, `integrations.*`, git                              |

No new `JCCS_*` variable is introduced by this plan.

## 7. Tests

### 7.1 Presets and internals

New JarTest group `SETUP` (`tests/JT/SETUP/`, aggregator `tests/JT/JT_SETUP.py`, listed in `devs/docs/tests.md`).
The doctor checks are tested through the command line instead (section 7.2, SETUP-24):

| File                              | Tests                                                                                   |
|-----------------------------------|-----------------------------------------------------------------------------------------|
| `JT_SETUP_JCCS_Presets.py`        | every preset loads; only allowed keys; rendered file loads with the preset values; `epitech` equals an empty file; `relaxed` disables exactly the info-severity built-in rules |
| `JT_SETUP_JCCS_Hooks.py`          | script content, subdirectory `cd`, marker parsing, existing-hook table of section 3.5    |
| `JT_SETUP_JCCS_PreCommit.py`      | each rule of section 3.6 on fixture files (absent, present, block, flow, anchors, tabs)  |
| `JT_SETUP_JCCS_Doctor.py`         | not created (SETUP-24); a fake fetcher test of `install.update` is still missing         |

### 7.2 Command line

`tests/JT/APPLICATION/JT_APPLICATION_JCCS_Init.py` and `JT_APPLICATION_JCCS_Doctor.py` through `run_main`, in
temporary directories with a temporary `HOME`: every row of I1..I15 and D1..D10, `--dry-run` writes nothing (tree
listing before and after), backups are numbered, `doctor` without `--fix` leaves the file tree unchanged (including
`HOME`), the old zsh script fixture gives `error` and exit 4, `--fix -y` repairs it and exits 0.

`JT_APPLICATION_JCCS_Doctor.py` exists (`JT_doctor_report`, `JT_doctor_completion`, `JT_doctor_fix`,
`JT_doctor_project_and_refusals`) and covers D1 to D4, D6 to D9 and the tree snapshot; D5 and D10 have no test.

## 8. Decisions

| ID         | Topic                  | Decision                                                                                       | Status      |
|------------|------------------------|------------------------------------------------------------------------------------------------|-------------|
| `SETUP-01` | Preset format          | Overlay `.ini` with allowed keys and kept comments, rendered through `render_config_template`  | accepted    |
| `SETUP-02` | Silent creation        | `check` renders the `epitech` preset; same effective configuration as an empty file            | accepted    |
| `SETUP-03` | `relaxed` rule list    | Explicit codes of the info-severity rules, guarded by a JarTest                                | accepted    |
| `SETUP-04` | `strict` preview rules | `[rules] enable = *`                                                                           | accepted    |
| `SETUP-05` | Wizard                 | 4 questions on stderr, defaults shown, prefix answers, 3 retries; no TTY = `-y`                | accepted    |
| `SETUP-06` | Write order            | Every question first, then an ordered action list; dry run prints the same list                | accepted    |
| `SETUP-07` | Backups                | `.bak`, then `.bak.1`, `.bak.2`; never overwritten                                             | accepted    |
| `SETUP-08` | Git hook               | `#!/bin/sh` script with `# jccs-hook: 1` marker, fails closed without `jccs`, `cd` to the root | accepted    |
| `SETUP-09` | JCCS-owned files       | A hook with the marker or a completion file with the JCCS header is replaced without `--force` | accepted    |
| `SETUP-10` | pre-commit merge       | Line-based insertion, no YAML dependency; unreadable layouts refused with the block printed    | accepted    |
| `SETUP-11` | `pre-commit install`   | Never run by JCCS; printed as a next step                                                      | accepted    |
| `SETUP-12` | Completion install     | Standard user paths of the guide; rc files never read by `init`, never written by anyone       | accepted    |
| `SETUP-13` | Root `.gitignore`      | Only in a git work tree or when the file exists; lines skipped when already ignored            | accepted    |
| `SETUP-14` | Doctor statuses        | `ok`, `warning`, `error`, `skipped`; only `error` gives exit 4                                 | implemented |
| `SETUP-15` | Doctor network         | Only `install.update`, one request, 3 s, warning on failure, none with `--offline`             | implemented |
| `SETUP-16` | Stale completion       | Byte comparison with `generate_completion`; zsh `emulate -L zsh` script is an error            | implemented |
| `SETUP-17` | Doctor repairs         | Local, reversible, confirmed; no packages, no rc files, no hooks, no deletion                  | implemented |
| `SETUP-18` | Doctor writes          | Nothing without `--fix`; with `--fix`, a log in the global `logs/` directory                   | implemented |
| `SETUP-19` | `info --check-env`     | Unchanged; doctor shares its check functions                                                   | implemented |
| `SETUP-20` | Hook cache             | Hooks keep `--ci` and add `--cache .JCCS/cache` (git hook and pre-commit `args`)               | accepted    |
| `SETUP-21` | Hook path              | `git rev-parse --git-path hooks/pre-commit`, never a hard-coded `.git/hooks/pre-commit`        | accepted    |
| `SETUP-22` | Ignored local state    | `.JCCS/status` ignored by `PROJECT_GITIGNORE`, its upgrade, and the root lines of `init`       | accepted    |
| `SETUP-23` | Doctor ignore repair   | Missing `PROJECT_GITIGNORE` lines go to `.JCCS/.gitignore`, never the root `.gitignore`        | implemented |
| `SETUP-24` | Doctor tests           | `JT_APPLICATION_JCCS_Doctor` through the command line; no `SETUP` group for doctor             | implemented |
| `SETUP-25` | `project.hooks`        | Detection only, always `ok`; the hook version warnings wait for `init --hooks`                 | partial     |
| `SETUP-26` | Shared environment     | `sources/setup/environment.py`, used by `info --check-env` and three `install.*` checks        | implemented |
| `SETUP-27` | `install.ui`           | `ok` with or without `textual`; the version check waits for the pin of plan 17                 | partial     |
| `SETUP-28` | `integrations.notify`  | Not built until `watch --notify` exists (plan 14)                                              | deferred    |

## 9. Invariants and limits

INVARIANT: `init` never overwrites a file it does not own without `--force`, and never without a backup that is
           itself never overwritten (`JT_APPLICATION_JCCS_Init`).
INVARIANT: `init --dry-run` writes nothing, inside or outside the project (`JT_APPLICATION_JCCS_Init`, tree snapshot).
INVARIANT: `doctor` without `--fix` writes nothing and creates no directory, `.JCCS` and the global directory
           included (`JT_APPLICATION_JCCS_Doctor`, tree snapshot of the project and `HOME`).
INVARIANT: `doctor --fix` never installs packages, never edits shell rc files, never deletes a file
           (`sources/setup/repairs.py` has no such operation; `JT_APPLICATION_JCCS_Doctor:JT_doctor_fix`).
INVARIANT: every preset renders into a configuration that loads and gives the preset values (`JT_SETUP_JCCS_Presets`).
INVARIANT: the `epitech` preset gives the same effective configuration as an empty `.jccs.ini`
           (`JT_SETUP_JCCS_Presets`).
LIMIT:     `doctor` finds completion files only at the paths of section 4.4; a file in another `fpath` directory is
           not seen.
LIMIT:     `shell.prompt` and the rc part of `shell.completion.*` look for literal text and miss rc files that source
           other files.
LIMIT:     the pre-commit merge refuses valid YAML layouts it cannot edit safely; the user pastes the printed block.
LIMIT:     `doctor` prints no line for an applied repair; the second run and the log under `<global dir>/logs/` show it.
TODO:      `sources/outputs/json/doctor.schema.json` and a schema test of `doctor --json` (section 4.5).
TODO:      `integrations.notify` with `watch --notify` (SETUP-28, plan 14).
TODO:      a fake fetcher test of `install.update`, and a test of the `project.gitignore` repair (section 7).

## 10. Open questions

1. A project created silently by `check` and never edited is refused by `init` without `--force` (I1). Should
   an untouched generated file (bytes equal to the rendering of the running version) count as not initialised, so
   that `jccs check` then `jccs init --hooks git` works without a backup?
2. Should `init` offer `--hooks` and `--completion` on an initialised project without `--force` (setup steps that do
   not touch the configuration), for example as `jccs init --only-extras`?
3. Should `--dry-run` also print the rendered `.jccs.ini` (long: every rule block), or a `--show-config` flag?
4. Should `doctor --fix` regenerate a JCCS-owned git hook whose marker version is older, since the file is generated
   like a completion script?
5. Should `min_jccs_version = 2.2.0` be written by the presets, so that an older JCCS refuses the file with a clear
   message instead of an unknown-key error on the 2.2.0 keys?
