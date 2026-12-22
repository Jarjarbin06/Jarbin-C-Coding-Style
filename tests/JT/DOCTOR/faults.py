import dataclasses
import os
import re
import sqlite3
import subprocess
import sys
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

import sources.constants as constants
import sources.integrations.update.installers as installers
import sources.setup.doctor as doctor_module
from sources.cli.completion import generate_completion
from sources.constants import (
    CACHE_FILE_NAME,
    DOCTOR_LEVEL_AUTO,
    DOCTOR_LEVEL_CONFIRM,
    DOCTOR_LEVEL_HINT,
    INSTALL_ROOT,
    COMPLETION_HEADER,
    CONFIG_FILE_NAME,
    GLOBAL_CONFIG_FILE_NAME,
    HISTORY_FILE_NAME,
    JOURNAL_DIRECTORY,
    JOURNAL_MANIFEST_NAME,
    PROGRAM_VERSION,
    PROJECT_DIRECTORY_NAME,
    ROOT_COMMAND,
    SNAPSHOT_DIRECTORY_NAME,
    SQLITE_SIDECAR_SUFFIXES,
)
from sources.enums import Shell
from sources.errors.environment import ProjectEnvironmentError
from sources.setup.doctor import LAUNCHER_HEADER, PRE_COMMIT_FRAMEWORK_MARKER
from tests.JT.DOCTOR.sandbox import Sandbox


# Repair levels of plan 29 (section 2), as the `level` of the JSON results gives them.
LEVEL_AUTO: str = DOCTOR_LEVEL_AUTO
LEVEL_CONFIRM: str = DOCTOR_LEVEL_CONFIRM
LEVEL_HINT: str = DOCTOR_LEVEL_HINT

# Commands of the installer of the running JCCS: the tests run from a checkout (`uv sync` there, `uv pip install` into
# its `.venv`).
REINSTALL_CALL: tuple[str, ...] = ("uv", "sync")
ADD_PACKAGE_CALL: tuple[str, ...] = ("uv", "pip", "install", "--python", str(INSTALL_ROOT / ".venv" / "bin" / "python"))


@dataclass(frozen=True)
class Fault:
    """
        One broken state of a machine and what `jccs doctor` MUST say and do about it (plan 29, section 6.1).
        (dataclass)

        Attributes
        ----------
        id : str
            Fault ID (`project_cache_corrupt`), unique.
        check : str
            ID of the check that reports it.
        status : str
            `warning` or `error`; `ok` for an incident replay that `doctor` cannot see (a LIMIT, plan 29 section 6.2).
        level : str | None
            `auto` (repaired by `doctor --fix`), `confirm` (repaired after its own question), `hint`, or None with `ok`.
        apply : Callable[[Sandbox], None]
            Breaks a healthy sandbox.
        message : str
            Text the message of the check holds.
        repaired : Callable[[Sandbox], bool] | None
            For an `auto` fault: whether the sandbox holds the repaired state (the check is also `ok` again).
        changes : tuple[str, ...]
            Paths, relative to the sandbox root, that the repair may create, change or move aside (prefixes); the
            log of `--fix` in the global directory is always allowed.
        installer : tuple[str, ...] | None
            For a `confirm` fault: the fake installer call the repair makes (command name, then its arguments), or
            None for a repair that edits or moves files.
    """

    id: str
    check: str
    status: str
    level: str | None
    apply: Callable[[Sandbox], None]
    message: str = ""
    repaired: Callable[[Sandbox], bool] | None = None
    changes: tuple[str, ...] = ()
    installer: tuple[str, ...] | None = None


# A fix journal ID (`sources/fixers/journal.py:JOURNAL_ID_PATTERN`).
JOURNAL_ID: str = "20261216T000000Z-0123ab"

# Size above which the faults' `project.cache` warns (`CACHE_WARNING_SIZE` replaced), and the size of the free space of
# the bloated cache of `cache_too_large`: the compaction MUST bring the file under the limit.
BLOAT_LIMIT: int = 256 * 1024
BLOAT_SIZE: int = 1024 * 1024

# Body of a JCCS git hook of an older `jccs init` (format 1, without the PATH check of the current one).
OLD_HOOK: str = "#!/bin/sh\n# jccs-hook: 1 (installed by jccs init 2.1.0; checked by jccs doctor)\nexec jccs check --changed-only :staged --ci\n"

# Checks no fault can break today, with the reason; each one MUST leave this table when its plan 29 change lands.
UNBREAKABLE: dict[str, str] = {}


def _patch(target: object, name: str, value: object) -> Callable[[Sandbox], None]:
    """
        A fault that replaces an attribute during the runs of the sandbox.

        Parameters
        ----------
        target : object
            Module or object.
        name : str
            Attribute.
        value : object
            Replacement.

        Returns
        ----------
        Callable[[Sandbox], None]
            The `apply` of the fault.
    """
    return lambda box: box.patches.append((target, name, value))


def _write(relative: str, text: str, mode: int | None = None) -> Callable[[Sandbox], None]:
    """
        A fault that writes a file under the sandbox root.

        Parameters
        ----------
        relative : str
            Path relative to the root.
        text : str
            Content.
        mode : int | None
            File mode.

        Returns
        ----------
        Callable[[Sandbox], None]
            The `apply` of the fault.
    """
    def apply(box: Sandbox) -> None:
        path: Path = box.root / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
        if mode is not None:
            path.chmod(mode)

    return apply


def _no_jccs(box: Sandbox) -> None:
    """
        No `jccs` on PATH.

        Parameters
        ----------
        box : Sandbox
            The sandbox.

        Returns
        ----------
        None
            Nothing.
    """
    (box.bin / "jccs").unlink()


def _two_launchers(box: Sandbox) -> None:
    """
        A second `jccs` later on PATH, run by the system Python (`pip install --user`).

        Parameters
        ----------
        box : Sandbox
            The sandbox.

        Returns
        ----------
        None
            Nothing.
    """
    other: Path = box.root / "user-bin"
    other.mkdir()
    (other / "jccs").write_text("#!/usr/bin/python3\nraise SystemExit(0)\n", encoding="utf-8")
    (other / "jccs").chmod(0o755)
    box.env["PATH"] = box.env["PATH"] + ":" + str(other)


def _pipx_taken(box: Sandbox) -> None:
    """
        A pipx environment of JCCS whose `jccs` link is another file.

        Parameters
        ----------
        box : Sandbox
            The sandbox.

        Returns
        ----------
        None
            Nothing.
    """
    target: Path = box.home / ".local/share/pipx/venvs/jarbin-c-coding-style/bin/jccs"
    target.parent.mkdir(parents=True)
    target.write_text("#!/bin/sh\n", encoding="utf-8")
    link: Path = box.home / ".local/bin/jccs"
    link.parent.mkdir(parents=True)
    link.write_text("#!/usr/bin/python3\n", encoding="utf-8")
    box.command("pipx")
    (box.calls / "pipx.py").write_text(f"import os\nos.symlink({str(target)!r}, {str(link)!r})\n", encoding="utf-8")


def _pipx_linked(box: Sandbox) -> bool:
    """
        Whether the `jccs` link of pipx points into its environment again, the other file moved aside.

        Parameters
        ----------
        box : Sandbox
            The sandbox.

        Returns
        ----------
        bool
            True when repaired.
    """
    link: Path = box.home / ".local/bin/jccs"
    return link.is_symlink() and any(link.parent.glob("jccs.corrupt-*")) and len(box.recorded("pipx")) == 1


def _pipx_bad_interpreter(box: Sandbox) -> None:
    """
        The `jccs` of the pipx environment of JCCS, on PATH, names a Python that is gone; `pipx reinstall` (fake)
        writes it again.

        Parameters
        ----------
        box : Sandbox
            The sandbox.

        Returns
        ----------
        None
            Nothing.
    """
    target: Path = box.home / ".local/share/pipx/venvs/jarbin-c-coding-style/bin/jccs"
    target.parent.mkdir(parents=True)
    target.write_text("#!/nonexistent/python3\n", encoding="utf-8")
    target.chmod(0o755)
    link: Path = box.home / ".local/bin/jccs"
    link.parent.mkdir(parents=True)
    link.symlink_to(target)
    box.env["PATH"] = box.env["PATH"] + ":" + str(link.parent)
    box.command("pipx")
    (box.calls / "pipx.py").write_text(f"open({str(target)!r}, 'w').write({'#!' + sys.executable + chr(10)!r})\n", encoding="utf-8")


def _pipx_interpreter_back(box: Sandbox) -> bool:
    """
        Whether the `jccs` of the pipx environment names an existing Python again.

        Parameters
        ----------
        box : Sandbox
            The sandbox.

        Returns
        ----------
        bool
            True when repaired.
    """
    target: Path = box.home / ".local/share/pipx/venvs/jarbin-c-coding-style/bin/jccs"
    return target.read_text(encoding="utf-8").startswith(f"#!{sys.executable}") and len(box.recorded("pipx")) == 1


def _checkout_shadow(box: Sandbox) -> None:
    """
        A second `jccs`, later on PATH: the launcher of another checkout (an old clone that still works).

        Parameters
        ----------
        box : Sandbox
            The sandbox.

        Returns
        ----------
        None
            Nothing.
    """
    checkout: Path = box.root / "old-checkout"
    (checkout / "sources").mkdir(parents=True)
    (checkout / "sources" / "application.py").write_text("", encoding="utf-8")
    (checkout / ".venv" / "bin").mkdir(parents=True)
    (checkout / ".venv" / "bin" / "python").write_text("", encoding="utf-8")
    folder: Path = box.root / "old-bin"
    folder.mkdir()
    (folder / "jccs").write_text(f"#!/bin/sh\n{LAUNCHER_HEADER}\nJCCS_HOME='{checkout}'\n", encoding="utf-8")
    (folder / "jccs").chmod(0o755)
    box.env["PATH"] = box.env["PATH"] + ":" + str(folder)


def _lost_addon(box: Sandbox) -> None:
    """
        The project enables `python`, which `pipx install --force` removed; the fake installer brings it back.

        Parameters
        ----------
        box : Sandbox
            The sandbox.

        Returns
        ----------
        None
            Nothing.
    """
    _enable_addons("python")(box)
    builder = box.addon_box()
    candidate = builder.candidates(builder.minimal("python", "1.3.0"))
    box.command("uv")
    box.addon_provider = lambda sandbox: candidate if sandbox.recorded("uv") else ()


def _offline_update(*arguments: object, **keywords: object) -> object:
    """
        `available_releases` that cannot reach the network.

        Parameters
        ----------
        *arguments : object
            Ignored.
        **keywords : object
            Ignored.

        Returns
        ----------
        object
            Never returns.

        Raises
        ----------
        ProjectEnvironmentError
            Always (a `JccsError`, as the update code raises).
    """
    raise ProjectEnvironmentError("network unreachable (doctor fault)", "retry later")


def _stale_completion(shell: Shell, relative: str, text: str | None = None) -> Callable[[Sandbox], None]:
    """
        A completion file of a shell under the sandbox HOME, with the JCCS header and a stale content (or `text`).

        Parameters
        ----------
        shell : Shell
            The shell.
        relative : str
            Path relative to HOME.
        text : str | None
            Content (default: the current script with a line removed).

        Returns
        ----------
        Callable[[Sandbox], None]
            The `apply` of the fault.
    """
    def apply(box: Sandbox) -> None:
        path: Path = box.home / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        current: str = generate_completion(ROOT_COMMAND, shell)
        path.write_text(text if text is not None else current.rsplit("\n", 3)[0] + "\n", encoding="utf-8")
        box.env["SHELL"] = f"/bin/{shell.value}"

    return apply


def _completion_current(shell: Shell, relative: str) -> Callable[[Sandbox], bool]:
    """
        Whether the completion file of a shell holds the current script.

        Parameters
        ----------
        shell : Shell
            The shell.
        relative : str
            Path relative to HOME.

        Returns
        ----------
        Callable[[Sandbox], bool]
            The `repaired` of the fault.
    """
    return lambda box: (box.home / relative).read_text(encoding="utf-8") == generate_completion(ROOT_COMMAND, shell)


def _no_project_directory(box: Sandbox) -> None:
    """
        A git project without `.JCCS/`.

        Parameters
        ----------
        box : Sandbox
            The sandbox.

        Returns
        ----------
        None
            Nothing.
    """
    import shutil

    shutil.rmtree(box.project / PROJECT_DIRECTORY_NAME)


def _gitignore_incomplete(box: Sandbox) -> None:
    """
        `.JCCS/.gitignore` without the `cache/` line.

        Parameters
        ----------
        box : Sandbox
            The sandbox.

        Returns
        ----------
        None
            Nothing.
    """
    path: Path = box.project / PROJECT_DIRECTORY_NAME / ".gitignore"
    path.write_text(path.read_text(encoding="utf-8").replace("cache/\n", ""), encoding="utf-8")


def _gitignore_complete(box: Sandbox) -> bool:
    """
        Whether `.JCCS/.gitignore` ignores the cache again.

        Parameters
        ----------
        box : Sandbox
            The sandbox.

        Returns
        ----------
        bool
            True when repaired.
    """
    return "cache/" in (box.project / PROJECT_DIRECTORY_NAME / ".gitignore").read_text(encoding="utf-8").splitlines()


def _enable_addons(value: str) -> Callable[[Sandbox], None]:
    """
        A project that enables addons in `[addons] enable`.

        Parameters
        ----------
        value : str
            The value of the key.

        Returns
        ----------
        Callable[[Sandbox], None]
            The `apply` of the fault.
    """
    def apply(box: Sandbox) -> None:
        path: Path = box.project / PROJECT_DIRECTORY_NAME / CONFIG_FILE_NAME
        text: str = path.read_text(encoding="utf-8")
        start: int = text.index("[addons]")
        end: int = text.find("\n[", start + 1)
        section: str = text[start:end] if end >= 0 else text[start:]
        path.write_text(text.replace(section, f"[addons]\nenable = {value}\n"), encoding="utf-8")

    return apply


def _addon(kind: str) -> Callable[[Sandbox], None]:
    """
        An installed addon that is broken in one way.

        Parameters
        ----------
        kind : str
            `manifest` (the manifest refuses its own fields) or `api` (a newer API than JCCS).

        Returns
        ----------
        Callable[[Sandbox], None]
            The `apply` of the fault.
    """
    def apply(box: Sandbox) -> None:
        builder = box.addon_box()
        if kind == "api":
            source: Path = builder.minimal("future", "1.0.0", api="2")
        else:
            source = builder.minimal("broken", "1.0.0", extra="languages=(1,)")
        box.addons = builder.candidates(source)

    return apply


def _slow_import(box: Sandbox) -> None:
    """
        An installed addon whose manifest import is over the startup limit.

        Parameters
        ----------
        box : Sandbox
            The sandbox.

        Returns
        ----------
        None
            Nothing.
    """
    builder = box.addon_box()
    box.addons = builder.candidates(builder.minimal("slow", "1.0.0"))
    box.patches.append((doctor_module, "ADDON_STARTUP_LIMIT", -1.0))


def _stale_hook(box: Sandbox) -> None:
    """
        A JCCS git hook written by an older `jccs init`.

        Parameters
        ----------
        box : Sandbox
            The sandbox.

        Returns
        ----------
        None
            Nothing.
    """
    hook: Path = box.project / ".git" / "hooks" / "pre-commit"
    hook.parent.mkdir(parents=True, exist_ok=True)
    hook.write_text(OLD_HOOK, encoding="utf-8")
    hook.chmod(0o755)


def _hook_current(box: Sandbox) -> bool:
    """
        Whether the git hook is the one `jccs init --hooks git` writes now, executable, with the old one kept.

        Parameters
        ----------
        box : Sandbox
            The sandbox.

        Returns
        ----------
        bool
            True when repaired.
    """
    from sources.setup.hooks import render_git_hook

    hook: Path = box.project / ".git" / "hooks" / "pre-commit"
    kept: list[Path] = list(hook.parent.glob("pre-commit.bak-*"))
    return (hook.read_text(encoding="utf-8") == render_git_hook(None, ".JCCS/cache") and os.access(hook, os.X_OK)
            and len(kept) == 1 and kept[0].read_text(encoding="utf-8") == OLD_HOOK)


def _bloated_cache(box: Sandbox) -> None:
    """
        A result cache with about `BLOAT_SIZE` of free pages (written without incremental vacuum, its rows deleted),
        over a lowered warning size.

        Parameters
        ----------
        box : Sandbox
            The sandbox.

        Returns
        ----------
        None
            Nothing.
    """
    from sources.cache.store import CACHE_SCHEMA

    path: Path = box.project / PROJECT_DIRECTORY_NAME / "cache" / CACHE_FILE_NAME
    path.parent.mkdir(parents=True, exist_ok=True)
    connection: sqlite3.Connection = sqlite3.connect(path)
    for statement in CACHE_SCHEMA:
        connection.execute(statement)
    connection.executemany("INSERT INTO facts (key, data, last_used) VALUES (?, ?, 0)", [(f"k{index}", "x" * 4096) for index in range(BLOAT_SIZE // 4096)])
    connection.commit()
    connection.execute("DELETE FROM facts")
    connection.commit()
    connection.close()
    box.patches.append((doctor_module, "CACHE_WARNING_SIZE", BLOAT_LIMIT))


def _read_only_history(box: Sandbox) -> None:
    """
        A history store that holds a run, made read-only.

        Parameters
        ----------
        box : Sandbox
            The sandbox.

        Returns
        ----------
        None
            Nothing.
    """
    box.run(["--no-color", "check", "--no-cache"])
    store: Path = _history_store(box)
    if not store.is_file():
        raise RuntimeError(f"jccs check recorded no history in {store}")
    store.chmod(0o444)


def _read_only_sidecars(box: Sandbox) -> None:
    """
        A history store made writable again by hand (or by `doctor` before 3.6.0) whose `-wal` and `-shm` files were
        created read-only by a run on the read-only store: every run still fails to record (incident of 2026-12-16).

        Parameters
        ----------
        box : Sandbox
            The sandbox.

        Returns
        ----------
        None
            Nothing.
    """
    _read_only_history(box)
    box.run(["--no-color", "check", "--no-cache"])
    store: Path = _history_store(box)
    sidecars: list[Path] = [store.with_name(store.name + suffix) for suffix in SQLITE_SIDECAR_SUFFIXES]
    if not all(path.is_file() and not os.access(path, os.W_OK) for path in sidecars):
        raise RuntimeError("the run on a read-only store left no read-only -wal and -shm files")
    store.chmod(0o644)


def _history_writable(box: Sandbox) -> bool:
    """
        Whether the history store and its `-wal` and `-shm` files are writable (that a run records again is
        `JT_DOCTOR_JCCS_Contract:JT_contract_history_records_after_repair`).

        Parameters
        ----------
        box : Sandbox
            The sandbox.

        Returns
        ----------
        bool
            The repaired state.
    """
    store: Path = _history_store(box)
    files: list[Path] = [store, *(store.with_name(store.name + suffix) for suffix in SQLITE_SIDECAR_SUFFIXES)]
    return all(os.access(path, os.W_OK) for path in files if path.exists())


def _checkout_launcher(box: Sandbox) -> None:
    """
        A checkout launcher (`make install-bin`) whose checkout was removed.

        Parameters
        ----------
        box : Sandbox
            The sandbox.

        Returns
        ----------
        None
            Nothing.
    """
    box.command("jccs", f"#!/bin/sh\n{LAUNCHER_HEADER}\nJCCS_HOME='{box.root / 'gone-checkout'}'\nexit 4\n")


def _pipx_off_path(box: Sandbox) -> None:
    """
        A pipx environment of JCCS with its link, in a command directory that is not on PATH.

        Parameters
        ----------
        box : Sandbox
            The sandbox.

        Returns
        ----------
        None
            Nothing.
    """
    target: Path = box.home / ".local/share/pipx/venvs/jarbin-c-coding-style/bin/jccs"
    target.parent.mkdir(parents=True)
    target.write_text("#!/bin/sh\n", encoding="utf-8")
    link: Path = box.home / ".local/bin/jccs"
    link.parent.mkdir(parents=True)
    link.symlink_to(target)


def _global_dir_file(box: Sandbox) -> None:
    """
        JCCS_GLOBAL_DIR names a file.

        Parameters
        ----------
        box : Sandbox
            The sandbox.

        Returns
        ----------
        None
            Nothing.
    """
    path: Path = box.root / "global-file"
    path.write_text("not a directory\n", encoding="utf-8")
    box.env["JCCS_GLOBAL_DIR"] = str(path)


def _notice_wanted(box: Sandbox) -> None:
    """
        `[update] notice = shell` in the global config, with bash as the login shell and no block yet (plan 35).

        Parameters
        ----------
        box : Sandbox
            The sandbox.

        Returns
        ----------
        None
            Nothing.
    """
    box.env["SHELL"] = "/bin/bash"
    box.global_dir.mkdir(parents=True, exist_ok=True)
    (box.global_dir / "config.ini").write_text("[update]\nnotice = shell\n", encoding="utf-8")


def _notice_stray(box: Sandbox) -> None:
    """
        An update notice block in `~/.bashrc` while `[update] notice` is not set (plan 35).

        Parameters
        ----------
        box : Sandbox
            The sandbox.

        Returns
        ----------
        None
            Nothing.
    """
    from sources.enums import Shell
    from sources.setup.notice_block import render_block

    (box.home / ".bashrc").write_text("alias ll='ls -l'\n\n" + render_block(Shell.BASH), encoding="utf-8")


def _has_block(box: Sandbox) -> bool:
    """
        Whether `~/.bashrc` holds the update notice block.

        Parameters
        ----------
        box : Sandbox
            The sandbox.

        Returns
        ----------
        bool
            True when it does.
    """
    path: Path = box.home / ".bashrc"
    return path.exists() and "# >>> jccs update notice >>>" in path.read_text(encoding="utf-8")


def _dumb_terminal(box: Sandbox) -> None:
    """
        A terminal of type `dumb`.

        Parameters
        ----------
        box : Sandbox
            The sandbox.

        Returns
        ----------
        None
            Nothing.
    """
    box.terminal = True
    box.env["TERM"] = "dumb"


def _prompt_without_jccs(box: Sandbox) -> None:
    """
        A bash start-up file that loads `jccs prompt`, and no `jccs` on PATH.

        Parameters
        ----------
        box : Sandbox
            The sandbox.

        Returns
        ----------
        None
            Nothing.
    """
    box.env["SHELL"] = "/bin/bash"
    (box.home / ".bashrc").write_text('eval "$(jccs prompt --shell bash)"\n', encoding="utf-8")
    (box.bin / "jccs").unlink()


def _config_version(version: int) -> Callable[[Sandbox], None]:
    """
        A `jccs.ini` whose `[jccs] version` is another schema.

        Parameters
        ----------
        version : int
            The schema written.

        Returns
        ----------
        Callable[[Sandbox], None]
            The `apply` of the fault.
    """
    def apply(box: Sandbox) -> None:
        path: Path = box.project / PROJECT_DIRECTORY_NAME / CONFIG_FILE_NAME
        text: str = path.read_text(encoding="utf-8")
        path.write_text(re.sub(r"^version = \d+$", f"version = {version}", text, count=1, flags=re.MULTILINE), encoding="utf-8")

    return apply


def _precommit(rev: str, installed: bool = False) -> Callable[[Sandbox], None]:
    """
        A `.pre-commit-config.yaml` with the `jccs-check` entry at a revision, with or without the git hook of
        pre-commit.

        Parameters
        ----------
        rev : str
            The `rev:` value.
        installed : bool
            Whether `pre-commit install` ran (its git hook is there).

        Returns
        ----------
        Callable[[Sandbox], None]
            The `apply` of the fault.
    """
    text: str = ("repos:\n  - repo: https://github.com/Jarjarbin06/Jarbin-C-Coding-Style\n"
                 f"    rev: {rev}  # pinned\n    hooks:\n      - id: jccs-check\n")

    def apply(box: Sandbox) -> None:
        _write("project/.pre-commit-config.yaml", text)(box)
        if installed:
            hook: Path = box.project / ".git" / "hooks" / "pre-commit"
            hook.parent.mkdir(parents=True, exist_ok=True)
            hook.write_text(f"#!/bin/sh\n# {PRE_COMMIT_FRAMEWORK_MARKER}: https://pre-commit.com\n", encoding="utf-8")
            hook.chmod(0o755)

    return apply


def _rev_current(box: Sandbox) -> bool:
    """
        Whether the `rev:` of the entry is the running version, its comment kept, with a backup of the old file.

        Parameters
        ----------
        box : Sandbox
            The sandbox.

        Returns
        ----------
        bool
            True when repaired.
    """
    path: Path = box.project / ".pre-commit-config.yaml"
    return f"    rev: v{PROGRAM_VERSION}  # pinned\n" in path.read_text(encoding="utf-8") and len(list(box.project.glob(".pre-commit-config.yaml.bak-*"))) == 1


def _config_upgraded(box: Sandbox) -> bool:
    """
        Whether `jccs.ini` is at the current schema, with a backup of the old file.

        Parameters
        ----------
        box : Sandbox
            The sandbox.

        Returns
        ----------
        bool
            True when repaired.
    """
    folder: Path = box.project / PROJECT_DIRECTORY_NAME
    text: str = (folder / CONFIG_FILE_NAME).read_text(encoding="utf-8")
    return f"\nversion = {constants.PROJECT_CONFIG_VERSION}\n" in text and len(list(folder.glob(f"{CONFIG_FILE_NAME}.bak-*"))) == 1


def _until_installed(command: str, name: str, before: Callable[..., object], after: Callable[..., object]) -> Callable[[Sandbox], None]:
    """
        A fault that a fake installer repairs: a function of the doctor module gives `before` until the sandbox recorded
        a call of `command`, then `after`; the fake command is put on PATH.

        Parameters
        ----------
        command : str
            Fake installer name (`uv`, `pipx`).
        name : str
            Function of `sources/setup/doctor.py` replaced.
        before : Callable[..., object]
            Its result while the fault holds.
        after : Callable[..., object]
            Its result once the installer ran.

        Returns
        ----------
        Callable[[Sandbox], None]
            The `apply` of the fault.
    """
    def apply(box: Sandbox) -> None:
        box.command(command)
        box.patches.append((doctor_module, name, lambda *arguments: (after if box.recorded(command) else before)(*arguments)))

    return apply


def _installed_with(command: str) -> Callable[[Sandbox], bool]:
    """
        Whether the fake installer was called once.

        Parameters
        ----------
        command : str
            Fake installer name.

        Returns
        ----------
        Callable[[Sandbox], bool]
            The `repaired` of the fault.
    """
    return lambda box: len(box.recorded(command)) == 1


def _hook_with_languages(languages: str) -> Callable[[Sandbox], None]:
    """
        The JCCS git hook of `jccs init`, `main.c` tracked by git, and `[jccs] languages` set.

        Parameters
        ----------
        languages : str
            Value of `[jccs] languages`.

        Returns
        ----------
        Callable[[Sandbox], None]
            The `apply` of the fault.
    """
    def apply(box: Sandbox) -> None:
        from sources.setup.hooks import render_git_hook

        hook: Path = box.project / ".git" / "hooks" / "pre-commit"
        hook.parent.mkdir(parents=True, exist_ok=True)
        hook.write_text(render_git_hook(None, ".JCCS/cache"), encoding="utf-8")
        hook.chmod(0o755)
        subprocess.run(["git", "-C", str(box.project), "add", "main.c"], check=True, capture_output=True)
        path: Path = box.project / PROJECT_DIRECTORY_NAME / CONFIG_FILE_NAME
        text: str = path.read_text(encoding="utf-8")
        path.write_text(re.sub(r"^#? ?languages =.*$", f"languages = {languages}", text, count=1, flags=re.MULTILINE), encoding="utf-8")

    return apply


def _large_backups(box: Sandbox) -> None:
    """
        A `--clean-all` backup over a lowered warning size.

        Parameters
        ----------
        box : Sandbox
            The sandbox.

        Returns
        ----------
        None
            Nothing.
    """
    folder: Path = box.global_dir / "backups" / "project"
    folder.mkdir(parents=True)
    (folder / "jccs.ini").write_text("x" * 4096, encoding="utf-8")
    box.patches.append((doctor_module, "BACKUPS_WARNING_SIZE", 1024))


def _notify_wanted(box: Sandbox) -> None:
    """
        `[watch] notify = true` in the project, on a machine without a notification backend.

        Parameters
        ----------
        box : Sandbox
            The sandbox.

        Returns
        ----------
        None
            Nothing.
    """
    path: Path = box.project / PROJECT_DIRECTORY_NAME / CONFIG_FILE_NAME
    text: str = path.read_text(encoding="utf-8")
    path.write_text(re.sub(r"^#? ?notify =.*$", "notify = true", text, count=1, flags=re.MULTILINE), encoding="utf-8")


class _FakeDistribution:
    """
        A distribution of `importlib.metadata`, for the addon copies fault.
        (object -> _FakeDistribution)
    """

    def __init__(self, name: str, place: str) -> None:
        """
            Build it.

            Parameters
            ----------
            name : str
                Distribution name.
            place : str
                Where it is installed.

            Returns
            ----------
            None
                Nothing.
        """
        self.metadata: dict[str, str] = {"Name": name}
        self._place: str = place

    def locate_file(self, path: str) -> str:
        """
            Where a file of the distribution is.

            Parameters
            ----------
            path : str
                Relative path ("" for its root).

            Returns
            ----------
            str
                The location.
        """
        return self._place + path


def _installed_addon(name: str, requires: list[str] | None = None, copies: int = 1, *, api: str = "1", extra: str = "") -> Callable[[Sandbox], None]:
    """
        An addon seen as installed (not a path addon), with its declared requirements, installed several times, or
        with a broken manifest (`api`, `extra`) that the fake `uv` replaces by a valid one (a new package, so that the
        old module cached in `sys.modules` is not reused).

        Parameters
        ----------
        name : str
            Addon name.
        requires : list[str] | None
            `Requires-Dist` of its distribution.
        copies : int
            Number of distributions of it in the running Python.
        api : str
            `api` field of the manifest before the repair, as Python source.
        extra : str
            More manifest fields before the repair, as Python source.

        Returns
        ----------
        Callable[[Sandbox], None]
            The `apply` of the fault.
    """
    def apply(box: Sandbox) -> None:
        from importlib import metadata

        from sources.enums import AddonSource

        builder = box.addon_box()
        candidate = dataclasses.replace(builder.candidates(builder.minimal(name, "1.0.0", api=api, extra=extra))[0], source=AddonSource.INSTALLED)
        box.addons = (candidate,)
        locations: list[str] = [str(candidate.location)]
        if api != "1" or extra:
            fixed = dataclasses.replace(builder.candidates(builder.minimal(name, "1.1.0"))[0], source=AddonSource.INSTALLED)
            locations.append(str(fixed.location))
            box.addon_provider = lambda sandbox: (fixed,) if sandbox.recorded("uv") else (candidate,)
        box.patches.append((sys, "path", [*locations, *sys.path]))
        original = metadata.requires
        box.command("uv")
        box.patches.append((metadata, "requires", lambda distribution: (list(requires or []) if not box.recorded("uv") else [])
                            if distribution == candidate.distribution else original(distribution)))
        box.patches.append((doctor_module, "_distributions", lambda: [_FakeDistribution(candidate.distribution, f"/site-{index}/") for index in range(copies)]))

    return apply


def _history_store(box: Sandbox) -> Path:
    """
        Path of the history store of the sandbox.

        Parameters
        ----------
        box : Sandbox
            The sandbox.

        Returns
        ----------
        Path
            The file.
    """
    return box.global_dir / HISTORY_FILE_NAME


def _moved_aside(relative: str) -> Callable[[Sandbox], bool]:
    """
        Whether a file was moved aside (`<name>.corrupt-<stamp>`) and is gone from its place.

        Parameters
        ----------
        relative : str
            Path relative to the sandbox root.

        Returns
        ----------
        Callable[[Sandbox], bool]
            The `repaired` of the fault.
    """
    def repaired(box: Sandbox) -> bool:
        path: Path = box.root / relative
        return not path.exists() and any(path.parent.glob(path.name + ".corrupt-*"))

    return repaired


# Every fault of milestone M1: the checks that exist today (plan 29, section 4, state `kept` or `changed`).
FAULTS: tuple[Fault, ...] = (
    Fault("old_python", "install.python", "error", LEVEL_HINT, _patch(doctor_module, "python_status", lambda: (False, "3.11.9 (>= 3.12 required)")),
          "3.11.9"),
    Fault("dependency_missing", "install.dependencies", "error", LEVEL_CONFIRM, _until_installed("uv", "dependency_status",
          lambda: [("jarbin-toolkit-console", False, "not installed")], lambda: [("jarbin-toolkit-console", True, "0.3")]), "jarbin-toolkit-console",
          _installed_with("uv"), installer=REINSTALL_CALL),
    Fault("rules_broken", "install.rules", "error", LEVEL_CONFIRM, _until_installed("uv", "builtin_rules_status", lambda: (False, "rule file unreadable", 0),
          lambda: (True, "rules load", 1)), "rule file unreadable", _installed_with("uv"), installer=REINSTALL_CALL),
    Fault("unknown_method", "install.method", "warning", LEVEL_HINT,
          _patch(installers, "detect_install", lambda *arguments, **keywords: installers.InstallTarget("unknown", None, Path(sys.prefix), "unknown")),
          "unknown"),
    Fault("no_jccs_on_path", "install.path", "warning", LEVEL_HINT, _no_jccs, "not on PATH"),
    Fault("pip_user_shadow", "install.launchers", "warning", LEVEL_HINT, _two_launchers, "2 jccs on PATH"),
    Fault("foreign_interpreter", "install.launchers", "warning", LEVEL_HINT, _write("bin/jccs", "#!/usr/bin/python3\nraise SystemExit(0)\n", 0o755),
          "runs /usr/bin/python3"),
    Fault("pipx_link_taken", "install.pipx", "warning", LEVEL_CONFIRM, _pipx_taken, "symlink missing", _pipx_linked, ("home/.local/bin",),
          ("pipx", "reinstall", "jarbin-c-coding-style")),
    Fault("pipx_bad_interpreter", "install.interpreters", "error", LEVEL_CONFIRM, _pipx_bad_interpreter, "bad interpreter", _pipx_interpreter_back,
          ("home/.local/share/pipx",), ("pipx", "reinstall", "jarbin-c-coding-style")),
    Fault("checkout_launcher_shadow", "install.launchers", "warning", LEVEL_CONFIRM, _checkout_shadow, "2 jccs on PATH", _moved_aside("old-bin/jccs"),
          ("old-bin",)),
    Fault("update_unreachable", "install.update", "warning", LEVEL_HINT, _patch(installers, "available_releases", _offline_update),
          "could not check for updates"),
    Fault("bash_completion_stale", "shell.completion.bash", "warning", LEVEL_AUTO,
          _stale_completion(Shell.BASH, ".local/share/bash-completion/completions/jccs"), "stale",
          _completion_current(Shell.BASH, ".local/share/bash-completion/completions/jccs"), ("home/.local/share/bash-completion",)),
    Fault("zsh_completion_old", "shell.completion.zsh", "error", LEVEL_AUTO,
          _stale_completion(Shell.ZSH, ".zfunc/_jccs", f"#compdef jccs\n# zsh completion for jccs {COMPLETION_HEADER} zsh`; do not edit).\nemulate -L zsh\n"),
          "old script", _completion_current(Shell.ZSH, ".zfunc/_jccs"), ("home/.zfunc",)),
    Fault("fish_completion_foreign", "shell.completion.fish", "warning", LEVEL_HINT,
          _stale_completion(Shell.FISH, ".config/fish/completions/jccs.fish", "complete -c jccs -l mine\n"), "not generated by jccs"),
    Fault("no_project_directory", "project.directory", "warning", LEVEL_AUTO, _no_project_directory, "",
          lambda box: (box.project / PROJECT_DIRECTORY_NAME / CONFIG_FILE_NAME).is_file(), ("project/.JCCS",)),
    Fault("config_invalid", "project.config", "error", LEVEL_HINT, _write(f"project/{PROJECT_DIRECTORY_NAME}/{CONFIG_FILE_NAME}", "[jccs]\nfail_on = never\n"),
          "fail_on"),
    Fault("custom_rule_invalid", "project.rules", "error", LEVEL_HINT, _write(f"project/{PROJECT_DIRECTORY_NAME}/rules/team/broken.ini", "[rule]\nid = \n"), ""),
    Fault("cache_too_large", "project.cache", "warning", LEVEL_AUTO, _bloated_cache, "larger than",
          lambda box: (box.project / PROJECT_DIRECTORY_NAME / "cache" / CACHE_FILE_NAME).stat().st_size <= BLOAT_LIMIT, ("project/.JCCS/cache",)),
    Fault("cache_corrupt", "project.cache", "warning", LEVEL_AUTO, _write(f"project/{PROJECT_DIRECTORY_NAME}/cache/{CACHE_FILE_NAME}", "not a database\n"),
          "", _moved_aside(f"project/{PROJECT_DIRECTORY_NAME}/cache/{CACHE_FILE_NAME}"), ("project/.JCCS/cache",)),
    Fault("journal_unreadable", "project.journal", "warning", LEVEL_AUTO,
          _write(f"project/{PROJECT_DIRECTORY_NAME}/{JOURNAL_DIRECTORY}/{JOURNAL_ID}/{JOURNAL_MANIFEST_NAME}", "{broken"), "unreadable manifest",
          _moved_aside(f"project/{PROJECT_DIRECTORY_NAME}/{JOURNAL_DIRECTORY}/{JOURNAL_ID}"), (f"project/{PROJECT_DIRECTORY_NAME}/{JOURNAL_DIRECTORY}",)),
    Fault("hook_stale", "project.hooks", "warning", LEVEL_AUTO, _stale_hook, "differs from the hook jccs init writes now", _hook_current, ("project/.git/hooks",)),
    Fault("gitignore_incomplete", "project.gitignore", "warning", LEVEL_AUTO, _gitignore_incomplete, "", _gitignore_complete, ("project/.JCCS/.gitignore",)),
    Fault("global_mode_open", "global.directory", "warning", LEVEL_AUTO, lambda box: box.global_dir.chmod(0o755), "",
          lambda box: box.global_dir.stat().st_mode & 0o777 == 0o700, ("home/.JCCS-global",)),
    Fault("global_read_only", "global.directory", "error", LEVEL_HINT, lambda box: box.global_dir.chmod(0o500), "not writable"),
    Fault("global_config_invalid", "global.config", "error", LEVEL_HINT, _write(f"home/.JCCS-global/{GLOBAL_CONFIG_FILE_NAME}", "[jccs]\nfail_on = never\n"),
          "fail_on"),
    Fault("history_corrupt", "global.history", "error", LEVEL_AUTO, _write(f"home/.JCCS-global/{HISTORY_FILE_NAME}", "not a database\n"), "",
          _moved_aside(f"home/.JCCS-global/{HISTORY_FILE_NAME}"), ("home/.JCCS-global",)),
    Fault("history_read_only", "global.history", "warning", LEVEL_AUTO, _read_only_history, "read-only", _history_writable, ("home/.JCCS-global",)),
    Fault("history_sidecars_read_only", "global.history", "warning", LEVEL_AUTO, _read_only_sidecars, "(history-3.sqlite-wal, history-3.sqlite-shm): read-only",
          _history_writable, ("home/.JCCS-global",)),
    Fault("snapshot_invalid", "global.projects", "warning", LEVEL_AUTO, _write(f"home/.JCCS-global/{SNAPSHOT_DIRECTORY_NAME}/0123abcd.json", "{broken"), "",
          _moved_aside(f"home/.JCCS-global/{SNAPSHOT_DIRECTORY_NAME}/0123abcd.json"), ("home/.JCCS-global",)),
    Fault("no_git", "integrations.git", "warning", LEVEL_HINT, lambda box: box.env.__setitem__("PATH", str(box.bin)), "git"),
    Fault("addon_manifest_invalid", "addons.broken.manifest", "error", LEVEL_HINT, _addon("manifest"), ""),
    Fault("addon_api_newer", "addons.future.api", "error", LEVEL_HINT, _addon("api"), "API 2"),
    Fault("addon_slow_import", "addons.slow.startup", "warning", LEVEL_HINT, _slow_import, "manifest imported in"),
    Fault("pipx_force_lost_addons", "addons.project", "error", LEVEL_CONFIRM, _lost_addon, "python: not installed", _installed_with("uv"),
          installer=(*ADD_PACKAGE_CALL, "jccs-python")),
    Fault("addon_path_set", "environment.addons", "warning", LEVEL_HINT, lambda box: box.env.__setitem__("JCCS_ADDON_PATH", str(box.root / "src")),
          "JCCS_ADDON_PATH"),
    Fault("addons_disabled_set", "environment.addons", "warning", LEVEL_HINT, lambda box: box.env.__setitem__("JCCS_DISABLE_ADDONS", "1"),
          "JCCS_DISABLE_ADDONS=1"),
    Fault("bad_interpreter", "install.interpreters", "error", LEVEL_HINT, _write("bin/jccs", "#!/nonexistent/python3\n", 0o755), "bad interpreter"),
    Fault("checkout_venv_gone", "install.checkout", "error", LEVEL_CONFIRM, _checkout_launcher, "is gone", _moved_aside("bin/jccs"), ("bin",)),
    Fault("pipx_not_on_path", "install.pipx_path", "warning", LEVEL_HINT, _pipx_off_path, "not on PATH"),
    Fault("textual_other_version", "install.ui", "warning", LEVEL_CONFIRM, _until_installed("uv", "_installed_version", lambda name: "0.0.1",
          lambda name: constants.UI_DEPENDENCIES["textual"]), "textual 0.0.1 installed", _installed_with("uv"),
          installer=(*ADD_PACKAGE_CALL, f"textual=={constants.UI_DEPENDENCIES['textual']}")),
    Fault("no_home", "environment.home", "error", LEVEL_HINT, lambda box: box.env.pop("HOME"), "HOME is not set"),
    Fault("global_dir_file", "environment.global_dir", "error", LEVEL_HINT, _global_dir_file, "is a file"),
    Fault("update_notice_missing", "shell.update_notice", "warning", LEVEL_CONFIRM, _notice_wanted, "missing from the start-up file", _has_block, ("home/.bashrc",)),
    Fault("update_notice_stray", "shell.update_notice", "warning", LEVEL_CONFIRM, _notice_stray, "while [update] notice = not set",
          lambda box: not _has_block(box), ("home/.bashrc",)),
    Fault("update_notice_stale", "install.update_notice", "warning", LEVEL_AUTO, _write("home/.local/state/jccs/update-notice", "jccs 0.1.0 is available\n"),
          "stale update notice", lambda box: not (box.home / ".local/state/jccs/update-notice").exists(), ("home/.local/state/jccs",)),
    Fault("global_dir_relative", "environment.global_dir", "error", LEVEL_HINT, lambda box: box.env.__setitem__("JCCS_GLOBAL_DIR", "relative/global"),
          "is not an absolute path"),
    Fault("stdout_latin1", "environment.encoding", "warning", LEVEL_HINT, lambda box: box.env.__setitem__("LANG", "fr_FR.ISO-8859-1"), "not UTF-8"),
    Fault("dumb_terminal", "environment.terminal", "warning", LEVEL_HINT, _dumb_terminal, "TERM=dumb"),
    Fault("prompt_without_jccs", "shell.prompt", "warning", LEVEL_HINT, _prompt_without_jccs, "jccs is not on PATH"),
    Fault("project_read_only", "project.writable", "error", LEVEL_HINT, lambda box: (box.project / PROJECT_DIRECTORY_NAME).chmod(0o555), "not writable"),
    Fault("config_old_schema", "project.schema", "warning", LEVEL_CONFIRM, _config_version(3), "schema 3", _config_upgraded, ("project/.JCCS",)),
    Fault("config_newer_schema", "project.schema", "error", LEVEL_HINT, _config_version(99), "newer than this JCCS"),
    Fault("precommit_rev_old", "project.hooks", "warning", LEVEL_CONFIRM, _precommit("v3.0.0", installed=True), "at v3.0.0", _rev_current,
          ("project/.pre-commit-config.yaml",)),
    Fault("precommit_not_installed", "project.hooks", "warning", LEVEL_HINT, _precommit(f"v{PROGRAM_VERSION}"), "not installed"),
    Fault("hook_languages_unchecked", "project.hook_languages", "warning", LEVEL_HINT, _hook_with_languages("make"), "not checked: c"),
    Fault("hook_blocks_commits", "project.hook_languages", "ok", None, _hook_with_languages("c"), "the hook checks c (1 file)"),
    Fault("history_old_store", "global.history_old", "warning", LEVEL_HINT, _write("home/.JCCS-global/history.sqlite", "old store\n"), "history.sqlite"),
    Fault("backups_large", "global.backups", "warning", LEVEL_HINT, _large_backups, "of --clean-all backups, over"),
    Fault("notify_wanted_missing", "integrations.notify", "warning", LEVEL_HINT, _notify_wanted, "[watch] notify = true"),
    Fault("precommit_missing_tool", "integrations.pre_commit", "warning", LEVEL_HINT, _precommit(f"v{PROGRAM_VERSION}"), "pre-commit is not on PATH"),
    Fault("action_old", "integrations.action", "warning", LEVEL_HINT,
          _write("project/.github/workflows/style.yml", "jobs:\n  style:\n    steps:\n      - uses: Jarjarbin06/Jarbin-C-Coding-Style@v3.0.0\n"), "v3.0.0"),
    Fault("addon_requires_other", "addons.needy.requires", "error", LEVEL_CONFIRM, _installed_addon("needy", requires=["jarbin-c-coding-style>=9,<10"]),
          "needs jarbin-c-coding-style>=9,<10", _installed_with("uv"), installer=(*ADD_PACKAGE_CALL, "jccs-needy")),
    Fault("addon_installed_twice", "addons.twice.copies", "warning", LEVEL_HINT, _installed_addon("twice", copies=2), "installed 2 times"),
    Fault("installed_addon_manifest_invalid", "addons.cracked.manifest", "error", LEVEL_CONFIRM, _installed_addon("cracked", extra="languages=(1,)"), "",
          _installed_with("uv"), installer=(*ADD_PACKAGE_CALL, "jccs-cracked")),
    Fault("installed_addon_api_newer", "addons.ahead.api", "error", LEVEL_CONFIRM, _installed_addon("ahead", api="2"), "API 2", _installed_with("uv"),
          installer=(*ADD_PACKAGE_CALL, "jccs-ahead")),
)


def check_pattern(check: str) -> str:
    """
        Catalogue form of a check ID: the addon name of an `addons.<name>.<check>` ID becomes `<name>`.

        Parameters
        ----------
        check : str
            A check ID of a result.

        Returns
        ----------
        str
            The ID as `DOCTOR_CHECK_IDS` lists it.
    """
    parts: list[str] = check.split(".")
    if parts[0] == "addons" and len(parts) == 3:
        return f"addons.<name>.{parts[2]}"
    return check

