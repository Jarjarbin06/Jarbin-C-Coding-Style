import importlib.util
import io
import subprocess
import sys
import tempfile
from pathlib import Path
from types import MappingProxyType

from jarbin_toolkit_jartest import Assertion, JarTest

from sources.application import main
from sources.services import Services
from sources.subcommands.ui import handler
from tests.JT.APPLICATION.JT_APPLICATION_JCCS_Entry import run_main
from tests.JT.helpers import module_command, require, suite_exit_code


class _Terminal(io.StringIO):
    """
        In-memory stream that says it is a terminal.
        (StringIO -> _Terminal)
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


def _run_tty(argv: list[str], cwd: Path, term: str = "xterm-256color") -> tuple[int, str]:
    """
        Run the entry point with terminal streams (the start-up checks pass the TTY test).

        Parameters
        ----------
        argv : list[str]
            Arguments.
        cwd : Path
            Working directory.
        term : str
            TERM value.

        Returns
        ----------
        tuple[int, str]
            Exit code and stderr.
    """
    stderr: _Terminal = _Terminal()
    services: Services = Services(_Terminal(), _Terminal(), stderr, MappingProxyType({"TERM": term}), cwd)
    return main(argv, services), stderr.getvalue()


def JT_ui_needs_a_terminal() -> None:
    """
        Without terminals, `jccs ui` exits 2 with the documented message (plan 17 U1, ui/10 E1).

        Returns
        ----------
        None
            Nothing.
    """
    with tempfile.TemporaryDirectory() as directory:
        code, _, stderr = run_main(["ui"], Path(directory))
    Assertion.eq(code, 2, "exit code")
    Assertion.contain(stderr, "jccs ui needs a terminal: stdin or stdout is not a TTY.", "message")


def JT_ui_dumb_terminal() -> None:
    """
        TERM=dumb is refused with exit 2 (ui/10 E2, UIE-05).

        Returns
        ----------
        None
            Nothing.
    """
    with tempfile.TemporaryDirectory() as directory:
        code, stderr = _run_tty(["ui"], Path(directory), term="dumb")
    Assertion.eq(code, 2, "exit code")
    Assertion.contain(stderr, "TERM=dumb", "message")


def JT_ui_bad_path() -> None:
    """
        A PATH that is not a directory exits 2 (plan 17 U3, ui/10 E13).

        Returns
        ----------
        None
            Nothing.
    """
    with tempfile.TemporaryDirectory() as directory:
        code, _, stderr = run_main(["ui", "missing"], Path(directory))
    Assertion.eq(code, 2, "exit code")
    Assertion.contain(stderr, "does not exist", "message")


def JT_ui_screen_needs_project() -> None:
    """
        `--screen findings` without a project exits 2 (plan 17 U6, ui/10 E14); `--screen projects` does not.

        Returns
        ----------
        None
            Nothing.
    """
    with tempfile.TemporaryDirectory() as directory:
        code, _, stderr = run_main(["ui", "--screen", "findings"], Path(directory))
    Assertion.eq(code, 2, "exit code")
    Assertion.contain(stderr, "--screen findings needs a project.", "message")


def JT_ui_unknown_flag() -> None:
    """
        A `check` flag is an unknown flag of `ui` (plan 17 U2).

        Returns
        ----------
        None
            Nothing.
    """
    code, _, _ = run_main(["ui", "--ci"])
    Assertion.eq(code, 2, "exit code")


def JT_ui_unknown_theme() -> None:
    """
        An unknown `--theme` exits 2 and lists the themes (plan 17 U8, ui/10 E25).

        Returns
        ----------
        None
            Nothing.
    """
    with tempfile.TemporaryDirectory() as directory:
        code, stderr = _run_tty(["ui", "--theme", "no-such-theme"], Path(directory))
    Assertion.eq(code, 2, "exit code")
    Assertion.contain(stderr, "jccs-dark", "theme list")


def JT_ui_textual_missing() -> None:
    """
        Without Textual, `jccs ui` exits 4 with an install command (plan 17 U14, ui/10 E3).

        Returns
        ----------
        None
            Nothing.
    """
    original = importlib.util.find_spec
    importlib.util.find_spec = lambda name, *args: None if name == "textual" else original(name, *args)  # type: ignore[assignment]
    try:
        with tempfile.TemporaryDirectory() as directory:
            code, stderr = _run_tty(["ui"], Path(directory))
    finally:
        importlib.util.find_spec = original  # type: ignore[assignment]
    Assertion.eq(code, 4, "exit code")
    Assertion.contain(stderr, f"jccs ui needs the optional package textual, which {sys.executable} cannot import.", "message")
    Assertion.contain(stderr, "hint", "install hint")


def JT_ui_textual_missing_unknown_installer() -> None:
    """
        Without Textual, in a JCCS whose installer is unknown (a system Python, `pip install --user`), the hint says
        so, points to `jccs doctor` for another `jccs` on PATH, and installs textual for the running Python; a known
        installer keeps its own command (IDEAS 8.3).

        Returns
        ----------
        None
            Nothing.
    """
    from sources.integrations.update import installers

    original_spec = importlib.util.find_spec
    original_detect = installers.detect_install
    importlib.util.find_spec = lambda name, *args: None if name == "textual" else original_spec(name, *args)  # type: ignore[assignment]
    try:
        installers.detect_install = lambda *args, **kwargs: installers.InstallTarget("pypi", None, Path(sys.prefix), "system Python")  # type: ignore[assignment]
        with tempfile.TemporaryDirectory() as directory:
            code, stderr = _run_tty(["ui"], Path(directory))
        installers.detect_install = lambda *args, **kwargs: installers.InstallTarget("pypi", "pipx", Path(sys.prefix))  # type: ignore[assignment]
        pipx_hint: str = handler.install_hint()
    finally:
        importlib.util.find_spec = original_spec  # type: ignore[assignment]
        installers.detect_install = original_detect  # type: ignore[assignment]
    Assertion.eq(code, 4, "exit code")
    Assertion.contain(stderr, "the installer of this JCCS is unknown", "unknown installer")
    Assertion.contain(stderr, "run jccs doctor", "doctor pointer")
    Assertion.contain(stderr, f"{sys.executable} -m pip install textual==", "command for the running Python")
    Assertion(pipx_hint.startswith("pipx inject jarbin-c-coding-style textual=="), f"pipx hint: {pipx_hint}")


def JT_ui_lazy_import() -> None:
    """
        `jccs --version` and `jccs check` never import Textual (plan 17 INVARIANT, PERF-07).

        Returns
        ----------
        None
            Nothing.
    """
    code: str = ("import io, sys, tempfile; from pathlib import Path; from sources.application import main; "
                 "from sources.services import Services; main(['--version']); "
                 "directory = tempfile.mkdtemp(); root = Path(directory); (root / '.git').mkdir(); "
                 "(root / 'main.c').write_text('int main(void)\\n{\\n    return 0;\\n}\\n', encoding='utf-8'); "
                 "status = main(['check', '--no-log', '-s'], Services(io.StringIO(), io.StringIO(), io.StringIO(), {}, root)); "
                 "print(status, 'textual' in sys.modules, 'sources.ui' in sys.modules)")
    with tempfile.TemporaryDirectory() as directory:
        result = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, check=False,
                                cwd=Path(__file__).resolve().parents[3], env={"JARBIN_CONSOLE_NO_BANNER": "1", "PATH": "", "TMPDIR": directory})
    Assertion.contain(result.stdout, "84 False False", f"textual imported: {result.stdout} {result.stderr}")


def JT_ui_textual_pin_matches_pyproject() -> None:
    """
        The pin of `UI_DEPENDENCIES` equals the `[ui]` extra and the dev group of pyproject.toml (plan 12 section 3.4).

        Returns
        ----------
        None
            Nothing.
    """
    import tomllib

    from sources.constants import UI_DEPENDENCIES

    data = tomllib.loads((Path(__file__).resolve().parents[3] / "pyproject.toml").read_text(encoding="utf-8"))
    expected: str = f"textual=={UI_DEPENDENCIES['textual']}"
    Assertion.eq(data["project"]["optional-dependencies"]["ui"], [expected], "[ui] extra")
    Assertion(expected in data["dependency-groups"]["dev"], "dev group")


def JT_ui_theme_names_constant() -> None:
    """
        UI_THEME_NAMES (shell completion) lists exactly the themes the UI registers, in the same order.

        Returns
        ----------
        None
            Nothing.
    """
    from sources.constants import UI_THEME_NAMES
    from sources.ui.themes import theme_names

    Assertion.eq(UI_THEME_NAMES, theme_names(), "UI_THEME_NAMES differs from the registered themes")


def JT_ui_install_command() -> None:
    """
        The install command names the [ui] extra or textual with its pin.

        Returns
        ----------
        None
            Nothing.
    """
    command: str = handler.install_command()
    Assertion("[ui]" in command or "--extra ui" in command or "textual==" in command, command)


# ---------------------------------------------------------------------------
# Run
# ---------------------------------------------------------------------------

# Test group of sources/subcommands/ui/ (start-up checks of plan 17 section 10 and ui/10 section 3).
JTT_JCCS_APPLICATION_Ui: JarTest = JarTest()
JTT_JCCS_APPLICATION_Ui.fetch()
require(JTT_JCCS_APPLICATION_Ui, "JT_ui_theme_names_constant", module_command("textual"))

if __name__ == "__main__":
    JTT_EXIT_CODE: int = JTT_JCCS_APPLICATION_Ui.run()
    raise SystemExit(JTT_EXIT_CODE or suite_exit_code(JTT_JCCS_APPLICATION_Ui))
