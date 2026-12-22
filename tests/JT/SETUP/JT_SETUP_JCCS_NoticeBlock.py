import os
import subprocess
import tempfile
from pathlib import Path

from jarbin_toolkit_jartest import JarTest, Assertion

from sources.constants import NOTICE_FILE_NAME
from sources.enums import Shell
from sources.setup.notice_block import BLOCK_END, BLOCK_START, BlockState, block_state, block_states, install_block, remove_block, render_block
from tests.JT.helpers import program_command, require, suite_exit_code


# Line of the notice file of the tests.
NOTICE: str = "jccs 9.9.9 is available (you have 3.8.0): run jccs update"

# Start-up file content of the user, kept around the block.
USER_LINES: str = "alias ll='ls -l'\nexport EDITOR=vim\n"


def _home(directory: str, login: str = "/bin/zsh") -> tuple[Path, dict[str, str]]:
    """
        A scratch home with a notice file and the environment that points at it.

        Parameters
        ----------
        directory : str
            Scratch folder.
        login : str
            `$SHELL`.

        Returns
        ----------
        tuple[Path, dict[str, str]]
            The home and the environment.
    """
    home: Path = Path(directory) / "home"
    (home / ".local" / "state" / "jccs").mkdir(parents=True)
    (home / ".local" / "state" / "jccs" / NOTICE_FILE_NAME).write_text(NOTICE + "\n", encoding="utf-8")
    return home, {"HOME": str(home), "SHELL": login, "PATH": os.environ.get("PATH", "/usr/bin:/bin")}


def JT_notice_block_write_and_remove() -> None:
    """
        The block goes at the end of the start-up file of each present shell, after a backup, keeping the mode; a
        second write changes nothing; an older block is rewritten in place; removal restores the file exactly; a start
        marker without its end marker is never touched.

        Returns
        ----------
        None
            Nothing.
    """
    with tempfile.TemporaryDirectory() as directory:
        home, env = _home(directory)
        bashrc: Path = home / ".bashrc"
        bashrc.write_text(USER_LINES, encoding="utf-8")
        bashrc.chmod(0o600)
        changes = {change.shell: change for change in install_block(env)}
        Assertion.eq(changes[Shell.ZSH].action, "written", "login shell file created")
        if Shell.BASH in changes:
            Assertion(changes[Shell.BASH].backup is not None and changes[Shell.BASH].backup.read_text(encoding="utf-8") == USER_LINES, "backup")
            text: str = bashrc.read_text(encoding="utf-8")
            Assertion(text.startswith(USER_LINES) and text.endswith(render_block(Shell.BASH)) and bashrc.stat().st_mode & 0o777 == 0o600, f"bashrc: {text!r}")
        zshrc: Path = home / ".zshrc"
        Assertion.eq(zshrc.read_text(encoding="utf-8"), render_block(Shell.ZSH), "zshrc content")
        Assertion({change.action for change in install_block(env)} == {"kept"}, "second write changed something")
        zshrc.write_text(USER_LINES + render_block(Shell.ZSH).replace("# jccs update notice 1", "# jccs update notice 0") + "tail\n", encoding="utf-8")
        Assertion.eq(block_state(zshrc.read_text(encoding="utf-8")), BlockState.OUTDATED, "older block")
        Assertion.eq({change.shell: change.action for change in install_block(env)}[Shell.ZSH], "rewritten", "older block rewritten")
        Assertion.eq(zshrc.read_text(encoding="utf-8"), USER_LINES + render_block(Shell.ZSH) + "tail\n", "rewritten in place")
        remove_block(env)
        Assertion.eq(zshrc.read_text(encoding="utf-8"), USER_LINES + "tail\n", "removal of a block in the middle")
        if Shell.BASH in changes:
            Assertion.eq(bashrc.read_text(encoding="utf-8"), USER_LINES, "removal restores the file")
        broken: str = USER_LINES + BLOCK_START + "\necho kept\n"
        zshrc.write_text(broken, encoding="utf-8")
        Assertion.eq(block_states(env)[Shell.ZSH][1], BlockState.BROKEN, "broken block")
        Assertion.eq({change.shell: change.action for change in install_block(env)}[Shell.ZSH], "skipped", "broken block written over")
        Assertion.eq({change.shell: change.action for change in remove_block(env)}[Shell.ZSH], "skipped", "broken block removed")
        Assertion.eq(zshrc.read_text(encoding="utf-8"), broken, "broken block changed")
        Assertion(BLOCK_END in render_block(Shell.FISH) and "status is-interactive" in render_block(Shell.FISH), "fish block")


def _run_shell(command: list[str], home: Path) -> str:
    """
        Run a shell in a scratch home and return what it printed.

        Parameters
        ----------
        command : list[str]
            The shell command.
        home : Path
            The home.

        Returns
        ----------
        str
            Its standard output.
    """
    env: dict[str, str] = {"HOME": str(home), "PATH": os.environ.get("PATH", "/usr/bin:/bin"), "TERM": "dumb", "XDG_CONFIG_HOME": str(home / ".config")}
    return subprocess.run(command, env=env, capture_output=True, text=True, timeout=30, stdin=subprocess.DEVNULL, check=False).stdout


def JT_notice_block_bash() -> None:
    """
        bash prints the notice in an interactive shell, and nothing in a script; nothing once the file is gone.

        Returns
        ----------
        None
            Nothing.
    """
    with tempfile.TemporaryDirectory() as directory:
        home, env = _home(directory, "/bin/bash")
        install_block(env)
        Assertion(NOTICE in _run_shell(["bash", "-ic", "true"], home), "interactive bash")
        Assertion(NOTICE not in _run_shell(["bash", "-c", "source ~/.bashrc"], home), "script printed the notice")
        (home / ".local" / "state" / "jccs" / NOTICE_FILE_NAME).unlink()
        Assertion(NOTICE not in _run_shell(["bash", "-ic", "true"], home), "notice without the file")


def JT_notice_block_zsh() -> None:
    """
        zsh prints the notice in an interactive shell.

        Returns
        ----------
        None
            Nothing.
    """
    with tempfile.TemporaryDirectory() as directory:
        home, env = _home(directory, "/bin/zsh")
        install_block(env)
        Assertion(NOTICE in _run_shell(["zsh", "-ic", "true"], home), "interactive zsh")


def JT_notice_block_fish() -> None:
    """
        fish prints the notice in an interactive shell, and nothing with `-c` alone.

        Returns
        ----------
        None
            Nothing.
    """
    with tempfile.TemporaryDirectory() as directory:
        home, env = _home(directory, "/usr/bin/fish")
        install_block({**env, "XDG_CONFIG_HOME": str(home / ".config")})
        Assertion(NOTICE in _run_shell(["fish", "-i", "-c", "true"], home), "interactive fish")
        Assertion(NOTICE not in _run_shell(["fish", "-c", "true"], home), "non-interactive fish printed the notice")


# ---------------------------------------------------------------------------
# Run
# ---------------------------------------------------------------------------

# Test group of the update notice block of the shell start-up files (plan 35, NOTICE-03).
JTT_JCCS_SETUP_NoticeBlock: JarTest = JarTest()
JTT_JCCS_SETUP_NoticeBlock.fetch()
require(JTT_JCCS_SETUP_NoticeBlock, "JT_notice_block_bash", program_command("bash"))
require(JTT_JCCS_SETUP_NoticeBlock, "JT_notice_block_zsh", program_command("zsh"))
require(JTT_JCCS_SETUP_NoticeBlock, "JT_notice_block_fish", program_command("fish"))

if __name__ == "__main__":
    JTT_EXIT_CODE: int = JTT_JCCS_SETUP_NoticeBlock.run()
    raise SystemExit(JTT_EXIT_CODE or suite_exit_code(JTT_JCCS_SETUP_NoticeBlock))
