import hashlib
import io
import json
import os
import shutil
import subprocess
import sys
import tempfile
from collections.abc import Callable, Iterator
from contextlib import ExitStack, contextmanager
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import sources.setup.doctor as doctor_module
from sources.addons.discovery import AddonCandidate
from sources.application import main
from sources.configs.project import ensure_project_directory
from sources.services import Services
from tests.JT.ADDONS.sandbox import AddonSandbox, addon_sandbox


# Mode of the global directory of a healthy sandbox (`global.directory` wants `0700`).
PRIVATE_MODE: int = 0o700

# Script of a fake installer (`pipx`, `uv`, `make`): it appends its arguments, one JSON list per line, to
# `<calls>/<name>.log`, runs the Python script `<calls>/<name>.py` when a fault wrote one (the effect of the real installer), and exits
# with the status of `<calls>/<name>.status` (0 without the file). `{calls}`, `{name}` and `{python}` are filled in.
FAKE_COMMAND: str = """#!/bin/sh
'{python}' -c 'import json, sys; print(json.dumps(sys.argv[1:]))' "$@" >> '{calls}/{name}.log'
if [ -f '{calls}/{name}.py' ]; then '{python}' '{calls}/{name}.py' "$@"; fi
if [ -f '{calls}/{name}.status' ]; then read -r status < '{calls}/{name}.status'; exit "$status"; fi
exit 0
"""


class TerminalStream(io.StringIO):
    """
        In-memory standard input that claims to be a terminal, for the confirmations of `doctor --fix`.
        (io.StringIO -> TerminalStream)
    """

    def isatty(self) -> bool:
        """
            Always a terminal.

            Returns
            ----------
            bool
                True.
        """
        return True


@dataclass
class Sandbox:
    """
        A machine for `jccs doctor` (plan 29, section 6.1): its own HOME, global directory, PATH of fake commands, and
        a healthy git project with `.JCCS/`. `doctor` runs in this process (`run`), so a fault may also replace a
        function for the length of a run (`patches`).
        (dataclass)

        Attributes
        ----------
        root : Path
            Temporary directory holding everything.
        home : Path
            HOME.
        global_dir : Path
            JCCS_GLOBAL_DIR (created, mode `0700`).
        project : Path
            Git work tree with `main.c` and `.JCCS/`.
        bin : Path
            First PATH directory: fake commands and a healthy `jccs` launcher.
        calls : Path
            Where the fake commands record their arguments.
        env : dict[str, str]
            Environment of the runs (no variable of the real process leaks in, except PATH entries for git).
        stack : ExitStack
            Contexts that live as long as the sandbox (an addon sandbox).
        patches : list[tuple[Any, str, Any]]
            (object, attribute, value) replaced during every run.
        addons : tuple[AddonCandidate, ...]
            Addons JCCS can see (none by default: the addons of the machine never reach a result).
        terminal : bool
            Whether the standard output of the runs claims to be a terminal (`environment.terminal`).
        addon_provider : Callable[[Sandbox], tuple[AddonCandidate, ...]] | None
            Gives the addons of each run instead of `addons` (an addon a fake installer "installs").
    """

    root: Path
    home: Path
    global_dir: Path
    project: Path
    bin: Path
    calls: Path
    env: dict[str, str]
    stack: ExitStack
    patches: list[tuple[Any, str, Any]] = field(default_factory=list)
    addons: tuple[AddonCandidate, ...] = ()
    terminal: bool = False
    addon_provider: Callable[["Sandbox"], tuple[AddonCandidate, ...]] | None = None
    _addon_box: AddonSandbox | None = None

    def addon_box(self) -> AddonSandbox:
        """
            The addon sandbox of this sandbox, created on first use.

            Returns
            ----------
            AddonSandbox
                Builder of addon packages.
        """
        if self._addon_box is None:
            self._addon_box = self.stack.enter_context(addon_sandbox())
        return self._addon_box

    def run(self, argv: list[str], answer: str | None = None, cwd: Path | None = None) -> tuple[int, str, str]:
        """
            Run `jccs <argv>` in this process with the sandbox environment and the patches.

            Parameters
            ----------
            argv : list[str]
                Arguments.
            answer : str | None
                Line(s) typed on a terminal, or None for no terminal on stdin.
            cwd : Path | None
                Working directory (default: the project).

            Returns
            ----------
            tuple[int, str, str]
                Exit code, stdout and stderr.
        """
        stdin: io.StringIO = io.StringIO() if answer is None else TerminalStream(answer + "\n")
        out: io.StringIO = TerminalStream() if self.terminal else io.StringIO()
        err: io.StringIO = io.StringIO()
        with patched(self.patches):
            addons: tuple[AddonCandidate, ...] = self.addon_provider(self) if self.addon_provider is not None else self.addons
            code: int = main(argv, Services(stdin, out, err, dict(self.env), cwd or self.project, addon_candidates=addons))
        return code, out.getvalue(), err.getvalue()

    def doctor(self, *flags: str) -> dict[str, dict[str, Any]]:
        """
            `jccs doctor --offline --json` results by check ID (plus `flags`).

            Parameters
            ----------
            *flags : str
                More flags (`--only project`).

            Returns
            ----------
            dict[str, dict[str, Any]]
                The checks of the JSON output.

            Raises
            ----------
            AssertionError
                The output is not the JSON of doctor.
        """
        offline: tuple[str, ...] = () if "--online" in flags else ("--offline",)
        code, out, err = self.run(["--no-color", "doctor", *offline, "--json", *(flag for flag in flags if flag != "--online")])
        try:
            document: dict[str, Any] = json.loads(out)
        except json.JSONDecodeError as error:
            raise AssertionError(f"doctor printed no JSON (exit {code}): {out!r} {err!r}") from error
        return {check["id"]: check for check in document["checks"]}

    def fix(self) -> tuple[int, str, str]:
        """
            `jccs doctor --offline --fix -y`.

            Returns
            ----------
            tuple[int, str, str]
                Exit code, stdout and stderr.
        """
        return self.run(["--no-color", "doctor", "--offline", "--fix", "-y"])

    def fix_asking(self, answers: str) -> tuple[int, str, str]:
        """
            `jccs doctor --offline --fix` on a terminal, answering each question with a line of `answers`.

            Parameters
            ----------
            answers : str
                Lines typed, separated by newlines (`y`, `n`).

            Returns
            ----------
            tuple[int, str, str]
                Exit code, stdout and stderr.
        """
        return self.run(["--no-color", "doctor", "--offline", "--fix"], answer=answers)

    def command(self, name: str, text: str | None = None, mode: int = 0o755) -> Path:
        """
            Write an executable file in the first PATH directory.

            Parameters
            ----------
            name : str
                File name.
            text : str | None
                Content (default: a fake command that records its arguments, `FAKE_COMMAND`).
            mode : int
                File mode.

            Returns
            ----------
            Path
                The file.
        """
        path: Path = self.bin / name
        path.write_text(text if text is not None else FAKE_COMMAND.format(calls=self.calls, name=name, python=sys.executable), encoding="utf-8")
        path.chmod(mode)
        return path

    def recorded(self, name: str) -> list[list[str]]:
        """
            Arguments of every call of a fake command, in order.

            Parameters
            ----------
            name : str
                Command name.

            Returns
            ----------
            list[list[str]]
                One list per call.
        """
        log: Path = self.calls / f"{name}.log"
        return [json.loads(line) for line in log.read_text(encoding="utf-8").splitlines()] if log.is_file() else []

    def tree(self) -> dict[str, tuple[str, int, str]]:
        """
            Every file and directory under the sandbox, but the call logs and the git internals other than the hooks.

            Returns
            ----------
            dict[str, tuple[str, int, str]]
                Relative path -> (kind, mode, SHA-256 of a file or link target).
        """
        found: dict[str, tuple[str, int, str]] = {}
        for path in sorted(self.root.rglob("*")):
            relative: str = path.relative_to(self.root).as_posix()
            inside_git: bool = "/.git/" in f"/{relative}/" and not relative.endswith(".git")
            if inside_git and not relative.startswith("project/.git/hooks") or relative.startswith("calls"):
                continue
            if path.is_symlink():
                found[relative] = ("link", 0, os.readlink(path))
                continue
            mode: int = path.stat().st_mode & 0o777
            if path.is_dir():
                found[relative] = ("dir", mode, "")
            else:
                try:
                    digest: str = hashlib.sha256(path.read_bytes()).hexdigest()
                except OSError:
                    digest = "unreadable"
                found[relative] = ("file", mode, digest)
        return found


@contextmanager
def patched(patches: list[tuple[Any, str, Any]]) -> Iterator[None]:
    """
        Replace attributes for the length of a block, and restore them after.

        Parameters
        ----------
        patches : list[tuple[Any, str, Any]]
            (object, attribute, value).

        Returns
        ----------
        Iterator[None]
            The block.
    """
    saved: list[tuple[Any, str, Any]] = [(target, name, getattr(target, name)) for target, name, _ in patches]
    try:
        for target, name, value in patches:
            setattr(target, name, value)
        yield
    finally:
        for target, name, value in reversed(saved):
            setattr(target, name, value)


def _tools(directory: Path) -> str:
    """
        A directory holding only a link to the real `git`, put on the sandbox PATH after the fake commands: the other
        programs of the machine (`pre-commit`, `notify-send`, another `jccs`) never reach a result.

        Parameters
        ----------
        directory : Path
            The directory to create.

        Returns
        ----------
        str
            The directory.

        Raises
        ----------
        RuntimeError
            git is not installed.
    """
    git: str | None = shutil.which("git")
    if git is None:
        raise RuntimeError("git is needed by the doctor tests")
    directory.mkdir()
    (directory / "git").symlink_to(git)
    return str(directory)


@contextmanager
def sandbox(setup: Callable[[Sandbox], None] | None = None) -> Iterator[Sandbox]:
    """
        A healthy sandbox: every doctor check is `ok` or `skipped` (`JT_DOCTOR_JCCS_Faults`, baseline test). The
        completion files of the system (`/etc/bash_completion.d`, ...) are left out, so that the machine running the
        tests never changes a result.

        Parameters
        ----------
        setup : Callable[[Sandbox], None] | None
            Called once the sandbox is healthy (a fault).

        Returns
        ----------
        Iterator[Sandbox]
            The sandbox, removed after the block.
    """
    with tempfile.TemporaryDirectory(prefix="jt-doctor-") as directory, ExitStack() as stack:
        root: Path = Path(directory).resolve()
        home: Path = root / "home"
        global_dir: Path = home / ".JCCS-global"
        project: Path = root / "project"
        bin_dir: Path = root / "bin"
        calls: Path = root / "calls"
        for folder in (home, project, bin_dir, calls):
            folder.mkdir(parents=True)
        global_dir.mkdir(mode=PRIVATE_MODE)
        global_dir.chmod(PRIVATE_MODE)
        subprocess.run(["git", "init", "-q", str(project)], check=True, capture_output=True)
        (project / "main.c").write_text("int main(void)\n{\n    return 0;\n}\n", encoding="utf-8")
        ensure_project_directory(project)
        env: dict[str, str] = {
            "HOME": str(home),
            "JCCS_GLOBAL_DIR": str(global_dir),
            "PATH": os.pathsep.join((str(bin_dir), _tools(root / "tools"))),
            "XDG_DATA_HOME": str(home / ".local" / "share"),
            "XDG_CONFIG_HOME": str(home / ".config"),
            "XDG_STATE_HOME": str(home / ".local" / "state"),
            "PIPX_HOME": str(home / ".local" / "share" / "pipx"),
            "PIPX_BIN_DIR": str(home / ".local" / "bin"),
            "LANG": "C.UTF-8",
        }
        box: Sandbox = Sandbox(root, home, global_dir, project, bin_dir, calls, env, stack)
        candidates: Callable[..., list[Path]] = doctor_module.completion_candidates
        box.patches.append((doctor_module, "completion_candidates",
                            lambda shell, environment: [path for path in candidates(shell, environment) if path.is_relative_to(root)]))
        box.command("jccs", f"#!{sys.executable}\nraise SystemExit(0)\n")
        if setup is not None:
            setup(box)
        yield box
