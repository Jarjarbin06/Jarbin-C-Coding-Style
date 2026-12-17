# 29: Doctor coverage

Code:    sources/setup/doctor.py, sources/setup/repairs.py, sources/setup/environment.py, sources/subcommands/doctor/,
         sources/subcommands/ui/handler.py, tests/JT/DOCTOR/
Plans:   16-project-setup.md, 12-distribution-and-maintenance.md, 13-insights.md, 18-addon-system.md,
         25-inline-suppression.md
Checked: 2026-12-17
Status:  implemented (M1 to M5 done 2026-12-16, released with JCCS 3.6.0)
Version: 3.6.0
Prefix:  DOCTOR-

What `jccs doctor` MUST detect about a JCCS installation, its environment and its settings, how each problem is
repaired (automatically, after a confirmation, or by a hint only), and the fault catalogue that tests every
detection and every repair.

## 1. Purpose and scope

`jccs doctor` (plan 16, section 4) checks 30 things and repairs 7 of them. The incidents of 2026-12-14 to 2026-12-16
showed problems it did not see, or saw without helping:

- a `pip install --user` copy of `jccs` shadowed a pipx install: `jccs ui` found no textual although it was
  injected, and its hint changed the wrong environment (fixed in 3.5.1 by `install.launchers`, `install.pipx` and
  the `jccs ui` hint, IDEAS 8.3);
- `pipx install --force` over an older pipx venv failed ("no preinstall history"), and dropped the injected addons;
- after `make uninstall` removed `.venv`, the checkout's `bin/jccs` printed "The virtual environment of JCCS is
  missing"; a launcher of `make install-bin` whose checkout or `.venv` is gone fails the same way, and nothing points
  to it;
- the git hook of `jccs init` blocked every commit of a repository whose configuration did not fit its own code;
- the history store was read-only and every run printed a warning;
- a file that is not UTF-8 stopped `jccs check` with `UnicodeEncodeError` (fixed in 3.5.1).

The plan decides:

- three repair levels and the contract of each (sections 2 and 3);
- the checks to add or change, group by group, with their level (section 4);
- the command line and JSON changes (section 5);
- the fault catalogue and the tests that prove every detection and repair (section 6), and the order of work
  (section 7).

Out of scope: platforms other than Linux (platform decision), editor integrations, the network beyond the installers
of level 2 and the existing `install.update`, and repairs of the user's code or rules (that is `jccs check --fix`).

## 2. Repair levels

Every check result that is not `ok` or `skipped` carries one level:

| Level | Name      | Who acts                                                                      | Applies to                                                                          |
|-------|-----------|-------------------------------------------------------------------------------|-------------------------------------------------------------------------------------|
| `R1`  | `auto`    | `doctor --fix`, after the existing confirmation (`-y` answers it)             | Files JCCS wrote or owns, local and reversible                                      |
| `R2`  | `confirm` | `doctor --fix`, one question per repair, on a terminal; `-y` never answers it | Installer commands and edits of committed files                                     |
| `R3`  | `hint`    | The user, from the hint                                                       | The system Python, shell rc files, the repository configuration, anything ambiguous |

- R1 covers: completion files with the JCCS header, `.JCCS/` and `.JCCS/.gitignore`, JCCS-marked git hooks (the
  `# jccs-hook:` marker), corrupt or unreadable state files of JCCS (cache, journals, history, snapshots), the mode
  of the global directory and of the history store.
- R2 covers: `pipx reinstall` / `pipx inject --force`, `uv tool install --force`, `uv sync` in a checkout,
  `<python> -m pip uninstall --user` of a shadowing copy, moving a JCCS launcher (`bin/install-launcher.sh` output)
  off `PATH`, the `rev:` of the `jccs-check` entry in `.pre-commit-config.yaml`, the upgrade of `.JCCS/jccs.ini` to
  the current schema.
- R3 covers everything else; its hint is the exact command or edit, never "reinstall JCCS" alone.

The levels supersede the "no packages, no hooks" part of `SETUP-17` (plan 16, section 4.7): R1 may rewrite a
JCCS-marked hook, R2 may run an installer and edit `.pre-commit-config.yaml` and `jccs.ini`. "No rc file edit" and
"no deletion" stay.

## 3. Repair contract

For every level:

- A repair MUST be reversible by hand: a replaced file is kept as `<name>.bak-<UTC stamp>` or moved aside as
  `<name>.corrupt-<UTC stamp>` (`sources/setup/repairs.py:move_aside`); no file is deleted.
- A repair MUST touch only what its result names, and MUST NOT touch a file JCCS did not write (no marker, no known
  layout): such a result is R3.
- A repair that fails (permission, missing tool, installer exit status) MUST be reported with its error and MUST NOT
  stop the other repairs; the exit code follows the checks run after the repairs.
- After the repairs, every selected check runs again; a repair whose check is still not `ok` is reported as
  `not repaired`.
- A repair MUST be idempotent: `doctor --fix` twice in a row repairs nothing the second time.
- Every repair, its command and its output (R2) go to the log of `SETUP-18` (`<global>/logs/doctor-<stamp>.log`).
- Without `--fix`, `doctor` writes nothing (`SETUP-18`).

For R2 only:

- The question names the command or the edit in full (`Run pipx reinstall jarbin-c-coding-style? [y/N]`).
- Without a terminal on stdin, R2 repairs are not run and are listed as `needs a terminal`; `-y` never answers them.
- An installer is run with a timeout (`DOCTOR_INSTALL_TIMEOUT`, 300 s), its output streamed to stderr and the log.
- An installer is chosen from `detect_install` and the launchers found (section 4.1); an install that no installer
  owns gets R3.

## 4. Checks

State: what 3.6.0 did to the check: `new` (added), `changed` (gained detection or a repair), `kept` (gained fault
tests only).

### 4.1 `install`

| ID                     | Detects                                               | Status    | Level | Repair or hint                                                       | State   |
|------------------------|-------------------------------------------------------|-----------|-------|----------------------------------------------------------------------|---------|
| `install.python`       | Python under `MINIMUM_PYTHON`                         | `error`   | R3    | install a newer Python, then reinstall with the installer            | kept    |
| `install.dependencies` | A pin missing or at another version                   | `error`   | R2    | reinstall with the installer of `detect_install`                     | changed |
| `install.rules`        | Built-in rules fail to load                           | `error`   | R2    | same as `install.dependencies`                                       | changed |
| `install.method`       | Install method `unknown`                              | `warning` | R3    | reinstall with pipx or from a checkout                               | kept    |
| `install.path`         | No `jccs` on `PATH`, or another first                 | `warning` | R3    | the `PATH` order to set                                              | kept    |
| `install.launchers`    | Several `jccs`, or a foreign `#!` Python              | `warning` | R2    | move a JCCS launcher aside, or `pip uninstall --user`; else R3       | changed |
| `install.interpreters` | A `jccs` whose `#!` interpreter is missing            | `error`   | R2    | `pipx reinstall` ("bad interpreter" after a Python upgrade)          | new     |
| `install.checkout`     | A checkout launcher whose checkout or `.venv` is gone | `error`   | R2    | `make install` in the checkout, or move the launcher aside           | new     |
| `install.pipx`         | pipx link of JCCS missing or taken                    | `warning` | R2    | move the other file aside, then `pipx reinstall`                     | changed |
| `install.pipx_path`    | The pipx command directory not on `PATH`              | `warning` | R3    | `pipx ensurepath` (it edits rc files)                                | new     |
| `install.update`       | A newer stable release                                | `warning` | R3    | `jccs update`                                                        | kept    |
| `install.ui`           | textual at another version than the pin               | `warning` | R2    | `pipx inject --force ... textual==<pin>` or its installer equivalent | changed |

- `install.ui` stays `ok` without textual (optional extra); the version warning closes `SETUP-27`.
- A JCCS launcher is recognised by its header line (`# jccs - launcher of Jarbin-C-Coding-Style`) and its
  `JCCS_HOME=` line; `install.checkout` reads `JCCS_HOME` without running the launcher.

### 4.2 `environment` (new group)

| ID                       | Detects                                               | Status    | Level | Repair or hint                                                 | State |
|--------------------------|-------------------------------------------------------|-----------|-------|----------------------------------------------------------------|-------|
| `environment.home`       | `HOME` unset or not a writable directory              | `error`   | R3    | set `HOME`                                                     | new   |
| `environment.global_dir` | `JCCS_GLOBAL_DIR` set to a file or an unwritable path | `error`   | R3    | unset it or point it to a directory                            | new   |
| `environment.encoding`   | Standard output or locale not UTF-8                   | `warning` | R3    | `export LANG=C.UTF-8` (outputs escape what they cannot encode) | new   |
| `environment.addons`     | `JCCS_DISABLE_ADDONS` or `JCCS_ADDON_PATH` set        | `warning` | R3    | unset it (development settings)                                | new   |
| `environment.terminal`   | `TERM` empty or `dumb`                                | `warning` | R3    | set `TERM` for `jccs ui`                                       | new   |

`addons.path` moves to `environment.addons`; its ID is kept as an alias in the JSON for one minor version
(`DOCTOR-07`).

### 4.3 `shell`

| ID                         | Detects                                                     | Status            | Level | Repair or hint                               | State   |
|----------------------------|-------------------------------------------------------------|-------------------|-------|----------------------------------------------|---------|
| `shell.completion.<shell>` | Stale, foreign, missing, old zsh, other addon list          | `warning`/`error` | R1    | regenerate the JCCS file; foreign files R3   | kept    |
| `shell.prompt`             | The rc file loads `jccs prompt` but `jccs` is not on `PATH` | `warning`         | R3    | the rc line to remove, or the install to fix | changed |

### 4.4 `project`

| ID                       | Detects                                                                                       | Status            | Level    | Repair or hint                                            | State   |
|--------------------------|-----------------------------------------------------------------------------------------------|-------------------|----------|-----------------------------------------------------------|---------|
| `project.directory`      | No `.JCCS/`                                                                                   | `warning`         | R1       | create it                                                 | kept    |
| `project.writable`       | `.JCCS/` or its files not writable                                                            | `error`           | R3       | `chmod u+w` on the paths named                            | new     |
| `project.config`         | Config does not load                                                                          | `error`           | R3       | the loader hint                                           | kept    |
| `project.schema`         | Config at an older schema / newer than JCCS                                                   | `warning`/`error` | R2/R3    | upgrade `jccs.ini` (backup); newer: `jccs update`         | new     |
| `project.rules`          | Custom rules fail                                                                             | `error`           | R3       | `jccs rule --validate <file>`                             | kept    |
| `project.cache`          | Corrupt; over `CACHE_WARNING_SIZE`; inside an analysed path                                   | `warning`         | R1/R3    | move aside; prune; the `cache_dir` to set                 | changed |
| `project.journal`        | Unreadable `manifest.json`                                                                    | `warning`         | R1       | move the journal aside                                    | changed |
| `project.hooks`          | Old JCCS hook marker; old pre-commit `rev:`; pre-commit hook not installed                    | `warning`         | R1/R2/R3 | rewrite the JCCS hook; bump `rev:`; `pre-commit install`  | changed |
| `project.hook_languages` | Config languages without tracked files, or tracked files of an installed language not checked | `warning`         | R3       | the `[jccs] languages` / `[addons] enable` line to change | new     |
| `project.gitignore`      | Local state not ignored                                                                       | `warning`         | R1       | update `.JCCS/.gitignore`                                 | kept    |

- `project.hooks` closes `SETUP-25`: a hook with an older `# jccs-hook:` version is rewritten (R1, old file kept as
  `.bak-<stamp>`); a foreign hook stays `ok` and untouched.
- `project.hook_languages` runs only with a JCCS git hook or a `jccs-check` pre-commit entry. It compares the
  languages the configuration checks with the languages of the files git tracks (`git ls-files`, classified by the
  kind registry, no analysis): `ok` lists the languages the hook checks and their file counts
  (`the hook checks c (40 files), python (512 files)`); `warning` when a checked language has no tracked file, or
  tracked files of an installed language are not checked. It never runs a check, so it cannot tell that a language's
  rules do not fit the code (`DOCTOR-12`, LIMIT of section 9).
- `project.schema` upgrades an older `jccs.ini` in R2 (`DOCTOR-13`): the file is kept as `jccs.ini.bak-<stamp>`, and
  the upgrade is the one of `jccs ui` (Project > Configuration, `U upgrade`), moved to `sources/configs/` for both. A
  file newer than the running JCCS is R3 (`jccs update`).

### 4.5 `global`

| ID                   | Detects                                                     | Status            | Level     | Repair or hint                                 | State   |
|----------------------|-------------------------------------------------------------|-------------------|-----------|------------------------------------------------|---------|
| `global.directory`   | Not writable; mode not `0700`                               | `error`/`warning` | R1 (mode) | `chmod 700`                                    | kept    |
| `global.config`      | Global config does not load                                 | `error`           | R3        | the loader hint                                | kept    |
| `global.history`     | Corrupt, newer schema, or read-only                         | `error`/`warning` | R1        | move aside; `chmod u+w` when owned by the user | changed |
| `global.history_old` | Stores of older schemas left next to the current one        | `warning`         | R3        | the files and sizes; delete them by hand       | new     |
| `global.projects`    | A snapshot not valid JSON                                   | `warning`         | R1        | move aside                                     | kept    |
| `global.backups`     | `--clean-all` backups over `BACKUPS_WARNING_SIZE` (256 MiB) | `warning`         | R3        | `jccs --clean-backups <project|all>`           | new     |

### 4.6 `integrations`

| ID                        | Detects                                                               | Status    | Level | Repair or hint                             | State            |
|---------------------------|-----------------------------------------------------------------------|-----------|-------|--------------------------------------------|------------------|
| `integrations.git`        | No `git` on `PATH`                                                    | `warning` | R3    | install git                                | kept             |
| `integrations.notify`     | No `notify-send` nor `gdbus`                                          | `warning` | R3    | install libnotify                          | new (`SETUP-28`) |
| `integrations.pre_commit` | `.pre-commit-config.yaml` has `jccs-check`, no `pre-commit` on `PATH` | `warning` | R3    | install pre-commit                         | new              |
| `integrations.action`     | A workflow uses the JCCS action at an older `@v`                      | `warning` | R3    | the line to change in `.github/workflows/` | new              |

### 4.7 `addons`

| ID                       | Detects                                                             | Status    | Level | Repair or hint                                                   | State   |
|--------------------------|---------------------------------------------------------------------|-----------|-------|------------------------------------------------------------------|---------|
| `addons.<name>.manifest` | Manifest refused or fails                                           | `error`   | R2    | reinstall the addon with the installer of JCCS                   | changed |
| `addons.<name>.api`      | API revision not supported                                          | `error`   | R2    | upgrade the addon or JCCS (the side that is older)               | changed |
| `addons.<name>.startup`  | Import over 50 ms                                                   | `warning` | R3    | report it to the addon                                           | kept    |
| `addons.<name>.requires` | The addon's `jarbin-c-coding-style` range excludes the running JCCS | `error`   | R2    | install the addon version that fits                              | new     |
| `addons.<name>.copies`   | The addon installed twice (editable and wheel, two venvs)           | `warning` | R3    | the copy to remove                                               | new     |
| `addons.project`         | An enabled addon missing or out of range                            | `error`   | R2    | `install_command` of plan 18 (lost after `pipx install --force`) | changed |

## 5. Command line and output

- `--fix` runs R1 repairs as today (one confirmation for all of them, `-y` answers it), then asks each R2 repair on
  its own; `-y` never answers an R2 question. Without a terminal, R2 repairs are listed as `needs a terminal`.
- New flag `--no-install` (with `--fix`): offer no R2 repair (CI, scripts).
- Text output: the level is shown after the hint (`fix: ... (jccs doctor --fix)` for R1, `(jccs doctor --fix, asks
  first)` for R2, nothing for R3).
- JSON: every check gets `"level": "auto" | "confirm" | "hint" | null` (`null` for `ok` and `skipped`), `fixable`
  stays and means R1; `summary` gets `"confirm"`. The new group `environment` and the new IDs change the documented
  enums: `DOCTOR_SCHEMA_VERSION` 2 -> 3 (`devs/docs/schemas.md`).
- Exit codes are unchanged (plan 16, section 4.8).

## 6. Tests

### 6.1 Fault catalogue

A new group `tests/JT/DOCTOR/` (supersedes the "no SETUP group" part of `SETUP-24`) holds:

- `sandbox.py`: a sandbox with its own `HOME`, `XDG_*` variables, `PATH` (fake commands only, plus `/usr/bin` for git),
  `PIPX_HOME`, `PIPX_BIN_DIR`, `JCCS_GLOBAL_DIR`, a git project with `.JCCS/`, and recorded fake installers (`pipx`,
  `uv`, `pip` scripts that write their argv to a file and exit with a chosen status);
- `faults.py`: one `Fault` per broken state: an ID, the check it breaks, the expected status and level,
  `apply(sandbox)`, and `repaired(sandbox)` (the state after the repair, or None for R3);
- `JT_DOCTOR_JCCS_Faults.py`: one test per fault, in four steps:
  1. `doctor --json` gives the expected check ID, status and level, and writes nothing;
  2. `doctor --fix -y` applies an R1 repair; an R2 repair runs only with a terminal and a `y` answer, and runs the
     expected fake installer argv;
  3. a second `doctor` gives `ok` for that check, and a second `--fix` repairs nothing (idempotence);
  4. the tree diff holds only the expected changes; no file disappeared without its `.bak-` or `.corrupt-` copy.
- `JT_DOCTOR_JCCS_Coverage.py`: every check ID that `run_checks` can produce (`DOCTOR_CHECK_IDS`, a constant checked
  against the code) has at least one fault; every R1 and R2 check has a fault whose `repaired` is set; every fault ID
  is documented in `devs/docs/tests.md`.
- `JT_DOCTOR_JCCS_Contract.py`: `-y` never answers R2; `--no-install`; no terminal; a failing repair (read-only
  directory, installer exit 1, installer timeout) is reported and the others still run; a foreign file is never
  touched; the log holds every repair; the JSON keys and enums match `docs/guides/doctor.md` (plan 16 names a
  `doctor.schema.json` that was never written; it stays out of scope).
- Combined faults: two faults at once give both results; `project.directory` missing skips the other project checks;
  a repair of one fault never hides the other.

### 6.2 Incident replays

Each incident of section 1 is a fault with its real message in `docs/troubleshooting.md`:

| Fault                    | Incident                                       | Expected                                                                        |
|--------------------------|------------------------------------------------|---------------------------------------------------------------------------------|
| `pip_user_shadow`        | pip `--user` copy before pipx (2026-12-14)     | `install.launchers`, `install.pipx` warning; R2 uninstall + reinstall           |
| `pipx_no_preinstall`     | pipx venv of an older pipx                     | `install.pipx` or `install.interpreters`; R2 `pipx uninstall` then `install`    |
| `pipx_force_lost_addons` | `pipx install --force` dropped injected addons | `addons.project` error; R2 `pipx inject`                                        |
| `checkout_venv_gone`     | `make uninstall` left the launcher             | `install.checkout` error; R2 `make install` or move aside                       |
| `hook_blocks_commits`    | release 3.5.0 hook on Python code              | `project.hook_languages` `ok` that lists python (512 files): no warning (LIMIT) |
| `history_read_only`      | history store not writable                     | `global.history` warning; R1 `chmod u+w`                                        |
| `bad_interpreter`        | Python upgraded under pipx                     | `install.interpreters` error; R2 `pipx reinstall`                               |
| `stdout_latin1`          | non-UTF-8 locale                               | `environment.encoding` warning                                                  |

### 6.3 Install-method matrix

`tests/JT/DOCTOR/JT_DOCTOR_JCCS_Install.py`, opt-in like `JT_ADDONS_JCCS_Install` (not in `make tests`; a target
`make tests-doctor-install`): the wheel of the checkout installed in temporary roots by each method, `doctor
--offline --json` run by that install, and `install.method`, `install.path`, `install.launchers`, `install.pipx`,
`install.ui` and `addons.*` checked:

| Method        | Root                                         | Expected                                      |
|---------------|----------------------------------------------|-----------------------------------------------|
| Checkout      | `make install` in a copy, `PREFIX` temporary | `git`, one launcher, R2 = `uv sync`           |
| pipx          | `PIPX_HOME`, `PIPX_BIN_DIR` temporary        | `pypi (pipx)`, link ok                        |
| uv tool       | `UV_TOOL_DIR`, `UV_TOOL_BIN_DIR` temporary   | `pypi (uv)`                                   |
| pip in a venv | `uv venv`                                    | `pypi (pip)`                                  |
| pip `--user`  | `PYTHONUSERBASE` temporary, system Python    | installer unknown: R3 hints, no `pipx inject` |

## 7. Milestones

1. M1, harness: `tests/JT/DOCTOR/` with the sandbox, the fake installers and faults for every `kept` check; the
   coverage test lists what is missing. Bugs found here are fixed first. Done on 2026-12-16: 29 faults over the 30
   check IDs of `DOCTOR_CHECK_IDS` (`install.ui`, `shell.prompt` and `project.hooks` are in `UNBREAKABLE` until M2
   and M3); every existing check and repair behaved as documented, no bug found. The R2 contract tests
   (`JT_DOCTOR_JCCS_Contract.py`) come with M4.
2. M2, R1: the new R1 repairs (`project.journal`, `project.hooks` rewrite, `global.history` mode, `project.cache`
   pruning) and the R1 contract tests. Done on 2026-12-16: the four repairs, faults `journal_unreadable` (now
   `auto`), `hook_stale`, `history_read_only` and `cache_too_large`, and `JT_DOCTOR_JCCS_Contract.py` (no terminal,
   declined answer, failing repair and its log, foreign hook untouched). It found a bug: `doctor` wrote `-wal` and
   `-shm` files next to the history store (a read-only SQLite connection to a WAL database); its SQLite probes now
   open the files immutable. `project.hooks` leaves `UNBREAKABLE`; its `rev:` and pre-commit parts stay for M3/M4.
3. M3, detection: the `new` checks of section 4, the `environment` group, JSON schema 3. Done on 2026-12-16: 17
   new check IDs (47 in `DOCTOR_CHECK_IDS`), the `environment` group, `level` and `summary.confirm` in the JSON
   (schema 3), the `addons.path` alias, and 24 more faults (55 in all, `UNBREAKABLE` empty). Deviations:
   `project.cache` does not report a cache inside an analysed path (the engine never analyses the cache directory);
   `integrations.notify` warns only when the project sets `[watch] notify = true` (a machine without a desktop
   session would warn on every run); `environment.terminal` is `skipped` when the output is not a terminal (CI);
   `level` is `auto` or `hint` until M4 adds `confirm`; `doctor --only addons` no longer gives `addons.path`
   (`--only environment` does). Run on a real machine, `addons.<name>.copies` counted a venv's `lib64` link to `lib` as
   a second copy; places are now compared resolved (`contract_addon_copies_through_links`).
4. M4, R2: the confirmation flow, `--no-install`, installer selection and the R2 repairs, with the fake installers. Done
   on 2026-12-16: `Repair.level`, the `confirm` flow of `handler.py:_repair` (one question each, never `-y`,
   `needs a terminal` without one, `not offered` with `--no-install`), `run_command` (`DOCTOR_INSTALL_TIMEOUT`, 300 s),
   the R2 repairs of sections 4.1, 4.4 and 4.7 (`repairs.set_config_schema`, `repairs.set_precommit_rev`), 13 faults at
   `confirm` (four new: `pipx_bad_interpreter`, `checkout_launcher_shadow`, `installed_addon_manifest_invalid`,
   `installed_addon_api_newer`; 59 in all), the coverage of `confirm` repairs, two contract tests
   (`contract_confirm_needs_an_answer`, `contract_installer_failure_reported`), and the System tab of `jccs ui` names a
   `confirm` repair in the detail (its Repair runs `--fix -y --no-install`). Deviations: the `pip uninstall --user` of a
   shadowing copy stays R3 (the fix line names it; removing a package of another installer is not reversible by
   `doctor`); `pipx inject` gets no JCCS pin, and `uv tool install` adds a package with `--force --with`; the output of
   an installer goes to standard error, the log keeps the action and the reason of a failure; an installer that finds
   the package already installed may change nothing (LIMIT in `devs/docs/sources/setup.md`).
5. M5, matrix and docs: the opt-in install matrix, `docs/guides/doctor.md`, `docs/troubleshooting.md` (one entry per
   incident), `devs/docs/sources/setup.md`, CHANGELOG. Done on 2026-12-16: `JT_DOCTOR_JCCS_Install.py` and
   `make tests-doctor-install` (checkout, pipx, uv tool, pip venv, pip `--user`, all offline; the pipx case runs the
   real `pipx reinstall` through `doctor --fix` on a pseudo-terminal), the replays `hook_blocks_commits` (status `ok`, a
   LIMIT) and `history_sidecars_read_only`, and seven troubleshooting entries. The matrix and the replays found four
   bugs, fixed: `detect_install` read a moved `PIPX_HOME` or `UV_TOOL_DIR` as `pip` (it now reads the metadata file of
   pipx and the receipt of uv); `global.history` and its repair ignored the `-wal` and `-shm` files SQLite had created
   read-only, so `doctor` said `ok` while every run failed to record; a missing dependency module stopped every command
   with an internal error, `doctor` included (now `the Python module '<name>' is missing`, exit `4`, with the reinstall
   hint); the reason of a failed installer was a wrapped path (now its last line naming an error). Deviation:
   `pipx_no_preinstall` has no fault (it needs the metadata of an older pipx); its troubleshooting entry gives the real
   fix.

Effort: about 8 working days (M1 2, M2 1, M3 2, M4 2, M5 1).

## 8. Decisions

| ID          | Topic               | Decision                                                                                                                         | Status      |
|-------------|---------------------|----------------------------------------------------------------------------------------------------------------------------------|-------------|
| `DOCTOR-01` | Repair levels       | R1 auto, R2 confirmed one by one, R3 hint (section 2)                                                                            | implemented |
| `DOCTOR-02` | Scope of R1         | Only files JCCS wrote or owns; supersedes the hook part of `SETUP-17`                                                            | implemented |
| `DOCTOR-03` | Scope of R2         | Installers of `detect_install`, JCCS launchers, `rev:`, `jccs.ini` upgrade; supersedes the package part of `SETUP-17`            | implemented |
| `DOCTOR-04` | `-y` and R2         | `-y` never answers an R2 question; no terminal: not run                                                                          | implemented |
| `DOCTOR-05` | `--no-install`      | New flag: `--fix` without R2                                                                                                     | implemented |
| `DOCTOR-06` | Reversibility       | Backups `.bak-<stamp>`, `.corrupt-<stamp>`; never delete; rc files never edited                                                  | implemented |
| `DOCTOR-07` | `environment` group | New group; `addons.path` becomes `environment.addons`, alias kept one minor version                                              | implemented |
| `DOCTOR-08` | JSON                | `level` per check, `summary.confirm`; `DOCTOR_SCHEMA_VERSION` 3                                                                  | implemented |
| `DOCTOR-09` | Fault catalogue     | `tests/JT/DOCTOR/`, one fault per broken state, four-step test, coverage test                                                    | implemented |
| `DOCTOR-10` | Install matrix      | Opt-in group, five install methods, out of `make tests`, run by the `Doctor install tests` workflow (`tests-doctor-install.yml`) | implemented |
| `DOCTOR-11` | pre-commit `rev:`   | R2, not R1: `.pre-commit-config.yaml` is a committed file (answer of 2026-12-16)                                                 | implemented |
| `DOCTOR-12` | Hook languages      | `project.hook_languages` compares the config languages with the tracked files, never runs a check (answer of 2026-12-16)         | implemented |
| `DOCTOR-13` | Config schema       | `project.schema` upgrades an older `jccs.ini` in R2, with a backup; a newer one is R3 (answer of 2026-12-16)                     | implemented |
| `DOCTOR-14` | Old history stores  | `global.history_old` stays R3: the files and their sizes, deleted by hand (answer of 2026-12-16)                                 | implemented |

## 9. Invariants and limits

INVARIANT: without `--fix`, `doctor` writes nothing (`JT_DOCTOR_JCCS_Faults`, step 1).
INVARIANT: `-y` never runs an installer (`JT_DOCTOR_JCCS_Contract`).
INVARIANT: every check ID has a fault, every R1 and R2 check a repaired fault (`JT_DOCTOR_JCCS_Coverage`).
INVARIANT: `doctor --fix` twice repairs nothing the second time.
LIMIT:     doctor runs in the Python of the `jccs` that starts it: when that install is broken beyond starting
           (missing `.venv`, bad interpreter, a missing dependency module), only another install, the launcher's own
           message or the missing-module error of `main` (M5) can report it.
LIMIT:     R2 installers need the network; the fault tests use fake installers, the install matrix (out of
           `make tests`, run by the `Doctor install tests` workflow, `.github/workflows/tests-doctor-install.yml`)
           installs offline from the uv cache.
LIMIT:     `project.hook_languages` compares languages only: a hook whose rules do not fit the code of a checked
           language (the 3.5.0 release case) shows `ok`; `jccs check` on the repository tells it.
TODO:      a `jccs doctor` entry point that does not need the JCCS Python (a shell script in `bin/`), for the first
           limit.

## 10. Open questions

None: the four questions of 2026-12-16 are answered by `DOCTOR-11` to `DOCTOR-14`.
