import os
import shutil
import subprocess
from collections.abc import Callable, Mapping, Sequence
from pathlib import Path


# Seconds a clipboard tool may take before JCCS gives up on it (they fork to serve the selection, so they return fast).
CLIPBOARD_TIMEOUT: float = 2.0

# File whose content names the kernel of WSL (`microsoft`), to reach the Windows clipboard.
PROC_VERSION: Path = Path("/proc/version")


def clipboard_commands(env: Mapping[str, str], which: Callable[[str], str | None] = shutil.which,
                       wsl: bool | None = None) -> list[tuple[str, Sequence[str]]]:
    """
        Native clipboard tools usable in this session, in order of preference: Wayland (`wl-copy`), X11 (`xclip`,
        `xsel`), WSL (`clip.exe`), macOS (`pbcopy`), Termux (`termux-clipboard-set`), then the tmux buffer
        (`tmux load-buffer -w`, which also sets the system clipboard when tmux has `set-clipboard on`).

        Parameters
        ----------
        env : Mapping[str, str]
            Environment of the session (display variables decide which tools apply).
        which : Callable[[str], str | None]
            Finds an executable on the PATH (replaced by tests).
        wsl : bool | None
            Whether JCCS runs under WSL (None: read `/proc/version`).

        Returns
        ----------
        list[tuple[str, Sequence[str]]]
            (tool name, command) pairs whose executable exists.
    """
    candidates: list[tuple[str, Sequence[str], bool]] = []
    if wsl is None:
        try:
            wsl = "microsoft" in PROC_VERSION.read_text(encoding="utf-8", errors="replace").lower()
        except OSError:
            wsl = False
    if env.get("WAYLAND_DISPLAY"):
        candidates.append(("wl-copy", ("wl-copy",), True))
    if env.get("DISPLAY"):
        candidates.append(("xclip", ("xclip", "-selection", "clipboard", "-in"), True))
        candidates.append(("xsel", ("xsel", "--clipboard", "--input"), True))
    candidates.append(("clip.exe", ("clip.exe",), bool(wsl)))
    candidates.append(("pbcopy", ("pbcopy",), True))
    candidates.append(("termux-clipboard-set", ("termux-clipboard-set",), bool(env.get("TERMUX_VERSION"))))
    candidates.append(("tmux", ("tmux", "load-buffer", "-w", "-"), bool(env.get("TMUX"))))
    return [(name, command) for name, command, usable in candidates if usable and which(command[0]) is not None]


def native_copy(text: str, env: Mapping[str, str],
                run: Callable[..., subprocess.CompletedProcess[bytes]] = subprocess.run,
                which: Callable[[str], str | None] = shutil.which, wsl: bool | None = None) -> str | None:
    """
        Copy a text with the first native clipboard tool that works.

        Parameters
        ----------
        text : str
            The text.
        env : Mapping[str, str]
            Environment of the session.
        run : Callable[..., subprocess.CompletedProcess[bytes]]
            Runs a command (replaced by tests).
        which : Callable[[str], str | None]
            Finds an executable on the PATH (replaced by tests).
        wsl : bool | None
            Whether JCCS runs under WSL (None: detect).

        Returns
        ----------
        str | None
            The name of the tool that copied the text, or None when no tool is available or every tool failed.
    """
    for name, command in clipboard_commands(env, which, wsl):
        data: bytes = text.encode("utf-16-le") if name == "clip.exe" else text.encode("utf-8")
        try:
            done: subprocess.CompletedProcess[bytes] = run(
                list(command), input=data, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                timeout=CLIPBOARD_TIMEOUT, check=False, env={**os.environ, **dict(env)}, start_new_session=True,
            )
        except (OSError, subprocess.SubprocessError):
            continue
        if done.returncode == 0:
            return name
    return None
