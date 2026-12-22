# Clean the project directory

[Documentation](../README.md) › Guides › Cleaning

**JCCS** keeps its local state in the `.JCCS/` directory of your project. Four global flags manage it: `--clean`
removes what **JCCS** recreates on its own, `--clean-all` removes the whole directory after a backup, `--restore`
brings a backup back, and `--clean-backups` deletes backups you no longer need.

```text
cleaned /home/user/demo: .JCCS/cache, .JCCS/logs, .JCCS/status
```

## Contents

- [What each flag removes](#what-each-flag-removes)
- [Remove the generated files](#remove-the-generated-files)
- [Clean before a command](#clean-before-a-command)
- [Remove the whole directory](#remove-the-whole-directory)
- [Restore a backup](#restore-a-backup)
- [Delete backups](#delete-backups)
- [Troubleshooting](#troubleshooting)
- [See also](#see-also)

## What each flag removes

| Entry of `.JCCS/`  | Holds                                   | `--clean` | `--clean-all`   |
|--------------------|-----------------------------------------|-----------|-----------------|
| `cache/`           | Result cache                            | Removed   | Removed         |
| `logs/`            | Run logs                                | Removed   | Removed         |
| `fix-journal/`     | Backups of `jccs check --fix`           | Removed   | Removed         |
| `status`           | Last result, read by the shell prompt   | Removed   | Removed         |
| `jccs.ini`         | Project configuration                   | Kept      | Saved, removed  |
| `rules/`           | Custom rules                            | Kept      | Saved, removed  |
| `.gitignore`       | Local state ignored by git              | Kept      | Saved, removed  |

Both flags act on the project of the current directory, or on the project of `-r` when a command that has `-r` follows.

> [!WARNING]
> Removing `fix-journal/` removes the backups of your fixes: `jccs check --rollback` cannot undo them any more.

## Remove the generated files

```bash
jccs --clean
```

The configuration, the custom rules and the `.gitignore` stay. The next `jccs check` recreates the rest. When
`cache_dir` puts the cache outside `.JCCS/`, only its database files are removed, never the folder.

## Clean before a command

Add `--clean` to a command: **JCCS** cleans first, then runs the command, which recreates the directory.

```bash
jccs check --clean
```

```text
nothing to clean in /home/user/demo
main.c:1:1: minor [C-G1:c_header] missing or invalid standard header

Findings by rule:
  C-G1     1  File header

Files analysed: 1  |  Findings: 1 (0 fatal, 0 major, 1 minor, 0 info)  |  To review: 0  |  Hidden: 4 below minor
Result: FAILED (1 finding(s) >= minor exceeded max_errors 0)
```

The cleaning message goes to stderr, so a report on stdout (`--format json`) stays valid.

## Remove the whole directory

```bash
jccs --clean-all
```

```text
Remove /home/user/demo/.JCCS (config and custom rules saved in /home/user/.JCCS-global first)? [y/N] y
saved /home/user/demo/.JCCS to /home/user/.JCCS-global/backups/demo-8c51b738/20261207T132618Z
removed /home/user/demo/.JCCS
restore it with: jccs --restore demo
```

- **JCCS** asks for a confirmation; answer `y` or `yes`. Any other answer removes nothing.
- Before removing, **JCCS** copies `jccs.ini`, `rules/` and every other file except the generated ones to
  `~/.JCCS-global/backups/<folder name>-<id>/<date>/`. Each project keeps its last 5 backups.
- `--clean-all` runs alone: with a command (`jccs --clean-all check`, `jccs check --clean-all`), it stops with exit
  code `2` and asks nothing. Run `jccs check` afterwards to start again from a default configuration.

> [!NOTE]
> `--clean-all` needs a terminal to ask its question. In a script, use `--clean`, or remove `.JCCS/` yourself.

## Restore a backup

From any folder of the project, give the folder name of the project whose backup you want:

```bash
jccs --restore demo
```

```text
restored .JCCS/.gitignore, .JCCS/jccs.ini, .JCCS/rules from /home/user/.JCCS-global/backups/demo-8c51b738/20261207T132618Z
```

- The latest backup of that project is copied into the `.JCCS/` of the current project. Its files replace the files
  of the same name; the other files stay.
- A name without a backup stops with exit code `2`; the hint suggests the closest saved project:

  ```text
  jccs: error: No backup of a project named 'dmo'.
  hint: Did you mean 'demo'?
  ```

- When two projects share a folder name, **JCCS** lists both: give the full name, for example
  `jccs --restore demo-8c51b738`.
- `--restore` runs alone, never with a command.
- Press <kbd>Tab</kbd> after `--restore` or `--clean-backups`: the shell lists the saved projects.

## Delete backups

Remove the backups of one project, by its folder name or its full name:

```bash
jccs --clean-backups demo
```

```text
Remove 1 backup of demo-8c51b738? [y/N] y
removed 1 backup of demo-8c51b738
```

Use `all` to remove the backups of every project:

```bash
jccs --clean-backups all
```

```text
Remove 5 backups of 1 project? [y/N] y
removed 5 backups of 1 project
```

Any other answer prints `nothing removed`. With no backup at all, **JCCS** prints `no backup to remove` and asks
nothing.

- **JCCS** asks for a confirmation on a terminal, like `--clean-all`. Without a terminal, it refuses.
- Only `~/.JCCS-global/backups/` is touched: the history and the global configuration stay.
- `--clean-backups` runs alone, never with a command.

## Troubleshooting

| Message or problem                                         | Cause and fix                                                          |
|------------------------------------------------------------|------------------------------------------------------------------------|
| `--clean-all asks for a confirmation and needs a terminal` | No terminal to ask: run it in a terminal, or use `--clean`             |
| `--clean-all needs the global directory, ...`              | Neither `HOME` nor `JCCS_GLOBAL_DIR` is set: set `JCCS_GLOBAL_DIR`     |
| `No backup of a project named 'dmo'`                       | Wrong name: the hint suggests the closest saved project                |
| `Several projects named 'demo' have a backup`              | Two projects share the name: give the full name the message lists     |
| `--restore cannot be combined with a subcommand`           | Run `jccs --restore <project>` alone, then the command                 |
| `--clean-backups asks for a confirmation and needs ...`    | No terminal to ask: run it in a terminal                               |

## See also

- [Global flags](../reference/cli/global.md#--clean): `--clean`, `--clean-all`, `--restore` and `--clean-backups`
- [Configuration](configuration.md): the project configuration file
- [Result cache](caching.md): what the cache holds
- [Environment variables](../reference/environment-variables.md): `JCCS_GLOBAL_DIR`
