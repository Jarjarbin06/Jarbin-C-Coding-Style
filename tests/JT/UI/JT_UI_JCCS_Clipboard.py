import subprocess
from typing import Any

from jarbin_toolkit_jartest import Assertion, JarTest

from sources.ui.clipboard import clipboard_commands, native_copy
from tests.JT.helpers import suite_exit_code


def _which(*present: str) -> Any:
    """
        A fake `shutil.which` that finds only some executables.

        Parameters
        ----------
        *present : str
            Names of the executables that exist.

        Returns
        ----------
        Any
            The fake.
    """
    return lambda name: f"/usr/bin/{name}" if name in present else None


def JT_clipboard_commands_by_session() -> None:
    """
        The native tools follow the session: Wayland first, then X11 (xclip, xsel), WSL `clip.exe`, Termux, tmux;
        a tool that is not installed or whose session is absent is never offered.

        Returns
        ----------
        None
            Nothing.
    """
    every: Any = _which("wl-copy", "xclip", "xsel", "clip.exe", "pbcopy", "termux-clipboard-set", "tmux")
    names = lambda env, wsl=False: [name for name, _ in clipboard_commands(env, every, wsl)]
    Assertion.eq(names({"WAYLAND_DISPLAY": "wayland-0", "DISPLAY": ":0"}), ["wl-copy", "xclip", "xsel", "pbcopy"], "wayland then x11")
    Assertion.eq(names({"DISPLAY": ":0"}), ["xclip", "xsel", "pbcopy"], "x11")
    Assertion.eq(names({}, True), ["clip.exe", "pbcopy"], "wsl")
    Assertion.eq(names({"TERMUX_VERSION": "0.118", "TMUX": "/tmp/tmux-1/default,1,0"}), ["pbcopy", "termux-clipboard-set", "tmux"], "termux and tmux")
    Assertion.eq([name for name, _ in clipboard_commands({"DISPLAY": ":0"}, _which("xsel"), False)], ["xsel"], "only installed tools")
    Assertion.eq(clipboard_commands({}, _which(), False), [], "nothing available")


def JT_clipboard_native_copy() -> None:
    """
        `native_copy` sends the text to the first tool that succeeds (UTF-16 for `clip.exe`), skips a tool that fails or
        times out, and returns None when no tool works.

        Returns
        ----------
        None
            Nothing.
    """
    calls: list[tuple[str, bytes]] = []

    def run(command: list[str], input: bytes, **_: Any) -> subprocess.CompletedProcess[bytes]:
        calls.append((command[0], input))
        if command[0] == "xclip":
            raise subprocess.TimeoutExpired(command, 2.0)
        return subprocess.CompletedProcess(command, 1 if command[0] == "wl-copy" else 0)

    tool: str | None = native_copy("é bug", {"WAYLAND_DISPLAY": "w", "DISPLAY": ":0"}, run, _which("wl-copy", "xclip", "xsel"), False)
    Assertion.eq((tool, [name for name, _ in calls]), ("xsel", ["wl-copy", "xclip", "xsel"]), "first working tool")
    Assertion.eq(calls[-1][1], "é bug".encode("utf-8"), "utf-8 text")
    calls.clear()
    Assertion.eq(native_copy("é", {}, run, _which("clip.exe"), True), "clip.exe", "wsl tool")
    Assertion.eq(calls[-1][1], "é".encode("utf-16-le"), "utf-16 for clip.exe")
    Assertion.eq(native_copy("x", {"DISPLAY": ":0"}, lambda *a, **k: (_ for _ in ()).throw(OSError("gone")), _which("xclip"), False), None, "every tool failed")


def JT_clipboard_app_copy_uses_native_and_osc52() -> None:
    """
        Every copy of the UI goes through `JccsApp.copy_to_clipboard`: the native clipboard first, then OSC 52; a
        clipboard tool that raises never crashes the app.

        Returns
        ----------
        None
            Nothing.
    """
    from textual.app import App

    from sources.ui.app import JccsApp

    copied: list[str] = []
    osc: list[str] = []
    original: Any = App.copy_to_clipboard
    App.copy_to_clipboard = lambda self, text: osc.append(text)  # type: ignore[method-assign]
    try:
        app: Any = JccsApp.__new__(JccsApp)
        app.native_clipboard = lambda text: copied.append(text) or "fake"
        JccsApp.copy_to_clipboard(app, "report")
        Assertion.eq((copied, osc), (["report"], ["report"]), "native then osc 52")
        app.native_clipboard = lambda text: (_ for _ in ()).throw(RuntimeError("tool crashed"))
        JccsApp.copy_to_clipboard(app, "again")
        Assertion.eq(osc, ["report", "again"], "osc 52 still runs when the tool raises")
    finally:
        App.copy_to_clipboard = original  # type: ignore[method-assign]


# Test group of sources/ui/clipboard.py and JccsApp.copy_to_clipboard.
JTT_JCCS_UI_Clipboard: JarTest = JarTest()
JTT_JCCS_UI_Clipboard.fetch()

if __name__ == "__main__":
    JTT_EXIT_CODE: int = JTT_JCCS_UI_Clipboard.run()
    raise SystemExit(JTT_EXIT_CODE or suite_exit_code(JTT_JCCS_UI_Clipboard))
