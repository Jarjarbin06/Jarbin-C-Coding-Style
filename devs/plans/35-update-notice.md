# 35: Update notice

Code:    sources/integrations/update/state.py, sources/integrations/update/notice.py, sources/application.py,
         sources/setup/shells.py, sources/setup/project_init.py, sources/setup/doctor.py,
         sources/integrations/shell/snippets.py, sources/ui/tabs/system/, sources/configs/project.py,
         sources/constants.py, Makefile, bin/install-launcher.sh
Plans:   12-distribution-and-maintenance.md, 14-watch-and-shell.md, 16-project-setup.md, 29-doctor-coverage.md,
         33-portable-archive.md
Checked: 2026-12-22
Status:  implemented
Version: 3.8.0
Prefix:  NOTICE-

Users learn that a new JCCS release exists without running `jccs update --check`: a check at most once a day in a
background process, and a one-line notice in new terminals, at the end of `jccs` output, in the shell prompt and in
`jccs ui`, each one opt-in or quiet by default.

## 1. Purpose and scope

In scope:

- the background check of the latest release and where its result is kept (section 2);
- the notice file and its text (section 3);
- the block that prints the notice in new terminals, added to the start-up file of each shell present only with the
  consent of the user, and removed on request (sections 4 and 5);
- the other surfaces: a line at the end of `jccs` output, a symbol in the prompt segment, a banner in `jccs ui`, and
  `jccs doctor` checks (section 6);
- the settings that turn each part off (section 7), the tests and the documentation (sections 8 and 9).

Out of scope: installing an update without the user (`jccs update` stays explicit), desktop notifications (OSC 9 or
`notify-send`), Windows and macOS shells beyond bash, zsh and fish, notices for addons (`jccs addons` keeps its own
listing).

The old JCCS 1.x printed a message from a script sourced by `~/.zshrc`; this plan keeps the idea and fixes its cost:
the start-up file never runs Python nor the network.

## 2. Background check (NOTICE-01)

- Any `jccs` command run from a terminal (stdin or stderr is a terminal) reads `last_check` in the update state file
  (`sources/integrations/update/state.py`, `~/.local/state/jccs/update.json`). When it is older than
  `NOTICE_CHECK_INTERVAL` (24 hours), or absent, the command starts one detached process
  (`subprocess.Popen(..., start_new_session=True)`, stdio to `/dev/null`) and goes on at once: no command ever waits
  for the check.
- The detached process runs `record_main` of `sources/integrations/update/notice.py` with the interpreter of the running
  JCCS (`check_command`; none for a compiled binary): the same source as
  `jccs update --check` for the install method (`available_releases`, PyPI, GitHub releases for the archive, git
  tags for a checkout), the remembered channel (`stable` or `beta`), a timeout of `NOTICE_HTTP_TIMEOUT` (5 s). It
  writes `last_check`, `latest` and `checked_version` (the running version) in the state file, then writes or removes
  the notice file (section 3). A failure (offline, timeout, HTTP error) only updates `last_check`, so a machine without
  network tries once a day, silently.
- A lock file (`update.lock`, `O_CREAT | O_EXCL`, removed at the end, ignored when older than 10 minutes) keeps two
  terminals from starting two checks.
- No check is started:
  - under `--ci`, when `CI` is set, or when neither stdin nor stderr is a terminal;
  - when `JCCS_NO_UPDATE_CHECK=1`, or `[update] check = false` in the global config (section 7);
  - when the version is pinned (`jccs update --pin`): a pinned user chose their version;
  - by `jccs update` itself, which already checks.
- The update state file gets the keys `last_check` (UTC ISO time), `latest` (version text or null) and
  `checked_version`; `STATE_VERSION` goes from 1 to 2, a version 1 file is read with those keys absent.

## 3. Notice file (NOTICE-02)

- File: `${XDG_STATE_HOME:-~/.local/state}/jccs/update-notice`, one line of plain text and a newline, no colour code:
  `jccs 3.9.0 is available (you have 3.8.0): run jccs update`.
- It exists only while a newer release is known: the background check removes it when the running version caught up,
  and `jccs update` removes it after a successful update or rollback.
- Every reader treats it as a hint only: a stale file (the running version is already the one it names) is never
  shown by JCCS itself (section 6) and is reported by `jccs doctor` (section 6.4).
- The text is built by one function (`notice_text(current, latest)` in `sources/integrations/update/notice.py`), used by
  every surface, so that the shell, the prompt, the output line and the UI say the same thing.

## 4. Shell block (NOTICE-03)

The block prints the notice file with shell builtins only, delimited by markers so that writing it twice changes
nothing and removing it removes exactly what JCCS wrote.

```bash
# >>> jccs update notice >>>
# jccs update notice 1
case $- in *i*)
    _jccs_notice="${XDG_STATE_HOME:-$HOME/.local/state}/jccs/update-notice"
    if [ -r "$_jccs_notice" ]; then while IFS= read -r _jccs_line || [ -n "$_jccs_line" ]; do printf '%s\n' "$_jccs_line"; done < "$_jccs_notice"; fi
    unset _jccs_notice _jccs_line ;;
esac
# <<< jccs update notice <<<
```

fish:

```fish
# >>> jccs update notice >>>
# jccs update notice 1
if status is-interactive
    set -l _jccs_state $HOME/.local/state
    set -q XDG_STATE_HOME; and set _jccs_state $XDG_STATE_HOME
    test -r $_jccs_state/jccs/update-notice; and while read -l _jccs_line; echo $_jccs_line; end < $_jccs_state/jccs/update-notice
end
# <<< jccs update notice <<<
```

- Written at the end of the start-up file of each shell present: `rc_file` of `sources/setup/shells.py` (`~/.bashrc`,
  `${ZDOTDIR:-~}/.zshrc`, `${XDG_CONFIG_HOME:-~/.config}/fish/config.fish`), for every shell installed on the machine
  (found on the `PATH`), not only the login shell. A start-up file that does not exist is created only for the login
  shell.
- Before writing, a copy `<file>.bak-<UTC time>` is kept (`sources/setup/repairs.py`, as the repairs of plan 29 do);
  the file is replaced atomically and keeps its mode.
- The notice is printed in every new interactive shell while the notice file exists (no daily limit, unlike the
  output line of section 6.1): bash and zsh read the block from their interactive start-up files, fish wraps it in
  `status is-interactive`.
- The rendered block carries a version comment (`# jccs update notice 1`); a block of another version is rewritten in
  place by the next install or repair.
- Removal deletes the lines from the start marker to the end marker included, and nothing else; a start marker
  without its end marker is never removed automatically (`jccs doctor` reports it).

## 5. Consent (NOTICE-04)

Writing to the start-up files of a user without asking is intrusive, and `init --install-prompt` never edits them
today. The block is therefore written only after a yes.

- **First call:** the first `jccs` command that creates `~/.JCCS-global` (or that finds `[update] notice` unset), in a
  terminal and not in CI, asks once on stderr, after its own output:
  `Show a line in new terminals when a JCCS update is available? [Y/n]`, yes by default (Enter), like every other
  yes/no question of JCCS. The answer is stored in the global config
  (`[update] notice = shell` or `notice = output`, section 7) and never asked again. Without a terminal, or with
  `--yes`, nothing is asked and `notice` stays unset (the next terminal run asks).
- **On request:** `jccs init --install-update-notice` writes the block (alone, or with the other `init` flags);
  `jccs init --remove-update-notice` removes it and sets `notice = output`. Both accept `--dry-run`.
- **Wizard:** `jccs init` in a terminal, without `-y` and without the two flags below, shows one more question,
  `Show update notices in new terminals?`, with the current choice as default.
- **Repair:** `jccs doctor --fix` offers to write a missing block when `notice = shell` (level `confirm`), to rewrite an
  outdated one, and to remove a block when `notice` is not `shell`.
- **Uninstall:** `make uninstall` (not `make reinstall`) runs `jccs init --remove-update-notice` before removing the
  launcher, when the checkout still has its environment; the guides tell pipx and archive users to run it before
  uninstalling.

## 6. Other surfaces

### 6.1 Line at the end of the output (NOTICE-05)

- For users who refuse the block (`notice = output`) or never answered: after the output of a command run in a
  terminal, one line on stderr, dimmed: `jccs: notice: jccs 3.9.0 is available (you have 3.8.0): run jccs update`.
- At most once a day (`last_notice` in the state file), never under `--ci`, `-s` and quieter levels, `--stdin`,
  `-f` other than text, `jccs ui`, `jccs watch` (it redraws), `jccs prompt` and `jccs --completion` (their output is
  read by a shell).
- It reads the state file only (section 2), so it costs a file read.

### 6.2 Prompt symbol (NOTICE-06)

- The prompt snippets of `jccs prompt` (`sources/integrations/shell/snippets.py`) test the notice file with a builtin
  (`[ -r ... ]`, `test -r`) and add `⬆` (ascii `^`, nerd font ``) after the status segment. The snippet header names
  the JCCS version that generated it; a snippet older than 3.8.0 has no symbol until it is generated again
  (`jccs prompt --shell <shell>`), which `jccs doctor` suggests (`shell.prompt`).
- `prompt --symbols` gets the new symbol in its three sets.

### 6.3 `jccs ui` banner (NOTICE-07)

- The System tab shows an `information` banner with the notice text when the state file knows a newer release, with
  the key of the Update sub-tab, and the header shows `⬆` next to the version. The UI never starts the background
  check itself: it runs in its own process, which already started it when needed.

### 6.4 `jccs doctor` (NOTICE-08)

- `shell.update_notice`: the block is missing while `notice = shell`, is of an older version, or is present while
  `notice` is not `shell`; repaired by writing, rewriting or removing it (level `confirm`). A start marker without its
  end marker is reported with a hint only.
- `install.update_notice`: the notice file exists while no newer release is known (stale); repaired by moving it aside
  (`.corrupt-<time>`, level `auto`).

`install.update` (the network check of plan 29) records its result in the state file too, so that a `doctor` run
refreshes the notice.

## 7. Settings, variables and schemas (NOTICE-09)

| Setting                         | Values                                  | Default        | Effect                                        |
|---------------------------------|-----------------------------------------|----------------|-----------------------------------------------|
| `[update] check` (global)       | `true`, `false`                         | `true`         | `false`: no background check, no notice       |
| `[update] notice` (global)      | `shell`, `output`, `off`, not set       | not set (ask)  | Where the notice shows (sections 5 and 6.1)   |
| `JCCS_NO_UPDATE_CHECK`          | `1`                                     | unset          | No background check for this process          |

- `[update]` is a new section of the global config (`~/.JCCS-global/config.ini`); `jccs ui` edits it in Project >
  Configuration > Global.
- The background process is started with the interpreter and `-c` (`check_command`), not through a hidden flag, so the
  CLI, its help and its completion are unchanged. `jccs update --check` and the `install.update` check of `jccs doctor`
  record their result in the state file too (`remember_latest`).
- Only the services of the real process (`Services.user_session`, set by `Services.from_process`) start checks, ask
  and print the notice: every test helper builds services without it and never touches the real state.
- `STATE_VERSION` 1 -> 2 (section 2), recorded in `devs/docs/schemas.md` once for 3.8.0; the global config gets a
  section, without a schema version of its own.

## 8. Tests

- `tests/JT/APPLICATION/JT_APPLICATION_JCCS_UpdateNotice.py` (new group), with a fake release lister, a fake clock and a
  scratch `HOME` and `XDG_STATE_HOME`:
  - the check starts only when the last one is older than a day, never under `--ci`, `CI`, a pin, the variable or the
    setting, never twice with the lock; the command never waits for it (the detached process is replaced by a fake
    starter that records its argv);
  - `record_check` writes the state keys and the notice file for a newer release, removes it when up to
    date, keeps it on a network failure;
  - the output line: shown once a day in a terminal, never with the excluded flags and commands;
  - the first-call question: asked once, answer stored, not asked without a terminal.
- `tests/JT/SETUP/JT_SETUP_JCCS_Shells.py`: writing the block for bash, zsh and fish (content, markers, backup, mode,
  idempotence, rewrite of an older version), removal (exactly the block, a lone start marker kept), and the rendered
  block run by `bash -ic`, `zsh -ic` and `fish -c` in a scratch `HOME` when the shell is installed.
- `jccs init` (flags, `--dry-run`, wizard question) in the `Init` group; the prompt symbol in the `Prompt` group; the
  doctor checks in `tests/JT/DOCTOR/faults.py` (one fault per row of section 6.4, table of `devs/docs/tests.md`
  regenerated); the UI banner in one UI group; the console-only rows of `JT_UI_JCCS_Coverage`.
- The portable archive feature matrix (`tests/JT/ARCHIVE`) checks that the archive starts the check against GitHub.

## 9. Documentation

- User: `docs/guides/updating.md` (the notice, its settings, how to turn it off), `docs/guides/init.md` (the flags and
  the wizard question), `docs/integrations/shell-prompt.md` (the symbol), `docs/guides/doctor.md` (the checks),
  `docs/guides/ui.md` (the banner), `docs/reference/configuration-file.md` (`[update]` of the global file),
  `docs/reference/environment-variables.md` (`JCCS_NO_UPDATE_CHECK`), `docs/troubleshooting.md` (a notice that does not
  go away, a terminal that prints it twice), the FAQ (what JCCS writes in start-up files and how to remove it).
- Developer: `devs/docs/sources/integrations.md` (state and notice), `setup.md` (shell block, doctor), `ui.md`,
  `devs/docs/schemas.md`, `devs/docs/tests.md`, `CHANGELOG.md`.

## 10. Order of work

| Step | Work                                                                    | Done when                                        |
|------|-------------------------------------------------------------------------|--------------------------------------------------|
| 1    | State keys, `record_check`, notice file, `notice_text` (NOTICE-01, 02)  | State and notice tests                           |
| 2    | Background start from `application.py`, lock, exclusions (NOTICE-01)    | Start tests with the fake starter                |
| 3    | Shell block write and remove, `init` flags and wizard (NOTICE-03, 04)   | Shell tests, real shells in a scratch `HOME`     |
| 4    | First-call question and `[update]` settings (NOTICE-04, 09)             | Question tests                                   |
| 5    | Output line, prompt symbol, UI banner (NOTICE-05, 06, 07)               | Their tests; one UI group                        |
| 6    | Doctor checks and repairs, uninstall (NOTICE-08)                        | Fault catalogue tests                            |
| 7    | Documentation, `make docs`, CHANGELOG, `flags-status.xit`               | `make tests`, Docs group                         |

## 11. Decisions

| ID          | Topic          | Decision                                                                                     | Status      |
|-------------|----------------|----------------------------------------------------------------------------------------------|-------------|
| `NOTICE-01` | Check          | Detached process at most once a day, from any terminal command; never waits, never in CI     | implemented |
| `NOTICE-02` | Notice file    | One plain line in the state directory, present only while a newer release is known           | implemented |
| `NOTICE-03` | Shell block    | Marked block per shell, builtins only, every new interactive shell, backup, idempotent       | implemented |
| `NOTICE-04` | Consent        | Asked once (`[Y/n]`) at the first terminal call; `init` flags, wizard, `doctor`, uninstall   | implemented |
| `NOTICE-05` | Output line    | One stderr line a day for users without the block, text output in a terminal only           | implemented |
| `NOTICE-06` | Prompt         | `⬆` after the status segment when the notice file exists, read with builtins                  | implemented |
| `NOTICE-07` | UI             | Information banner in System and a header mark; the UI never starts a check                  | implemented |
| `NOTICE-08` | Doctor         | `shell.update_notice` and `install.update_notice` checks with their repairs                  | implemented |
| `NOTICE-09` | Settings       | `[update] check` and `notice` in the global config, `JCCS_NO_UPDATE_CHECK`, `record_main`     | implemented |

## 12. Invariants and limits

INVARIANT: opening a terminal never runs Python nor the network: the shell block and the prompt read one file with
           builtins.
INVARIANT: no command waits for the update check; a failed check is silent and retried the next day.
INVARIANT: JCCS writes in a start-up file only after a yes of the user, keeps a backup, and removes exactly the lines it
           wrote.
INVARIANT: CI runs and pinned versions never check and never print a notice.
LIMIT:     the notice can be up to one day late after a release (`NOTICE_CHECK_INTERVAL`).
LIMIT:     a shell started before the check finished shows the notice only in the next terminal.
LIMIT:     a start-up file managed by another tool (home-manager, a dotfile manager) may be overwritten by it; the block
           then comes back only with `jccs doctor --fix`.

## 13. Open questions

None. Answered on 2026-12-22: the shell block shows the notice in every new terminal while an update is available
(NOTICE-03); the first-call question is `[Y/n]`, yes by default, like every other yes/no question of JCCS (NOTICE-04).
