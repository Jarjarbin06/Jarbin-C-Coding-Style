import io
import tempfile
from pathlib import Path

from jarbin_toolkit_jartest import JarTest, Assertion

from sources.application import main
from sources.cli.help import command_chain, render_help, render_usage
from sources.cli.parser import ArgumentParser
from sources.constants import CHECK_COMMAND, PROGRAM_VERSION, ROOT_COMMAND
from sources.errors.usage import InvalidOperandError
from sources.services import Services
from tests.JT.helpers import expect_error, suite_exit_code


def run_main(argv: list[str], cwd: Path | None = None) -> tuple[int, str, str]:
    """
        Run the entry point with in-memory streams.

        Parameters
        ----------
        argv : list[str]
            Command-line arguments.
        cwd : Path | None
            Working directory (default: a fresh temporary directory is not created; the current one is used).

        Returns
        ----------
        tuple[int, str, str]
            Exit code, stdout and stderr.
    """
    stdout: io.StringIO = io.StringIO()
    stderr: io.StringIO = io.StringIO()
    services: Services = Services(io.StringIO(), stdout, stderr, {}, cwd or Path.cwd(), addon_candidates=())
    code: int = main(argv, services)
    return code, stdout.getvalue(), stderr.getvalue()


def JT_entry_no_arguments() -> None:
    """
        Without arguments, the short usage goes to stderr and the exit code is 2.

        Returns
        ----------
        None
            Nothing.
    """
    code, out, err = run_main([])
    Assertion.eq(code, 2, "invalid exit code")
    Assertion.eq(out, "", "stdout not empty")
    Assertion(err.startswith("jccs: error: Missing subcommand.") and "Usage: jccs" in err, "usage not on stderr")


def JT_entry_version_and_help() -> None:
    """
        --version, -h and --help print on stdout and exit 0; help is generated per command.

        Returns
        ----------
        None
            Nothing.
    """
    code, out, _ = run_main(["--version"])
    Assertion((code, out.splitlines()[0]) == (0, f"jccs {PROGRAM_VERSION}"), "invalid --version")
    code, out, _ = run_main(["-h"])
    Assertion((code, out.strip()) == (0, render_usage((ROOT_COMMAND,))), "invalid -h")
    code, out, _ = run_main(["--help"])
    Assertion(code == 0 and "Commands:" in out and "check" in out, "invalid --help")
    code, out, _ = run_main(["check", "--help"])
    Assertion(code == 0 and "--fail-on" in out and "Global flags:" in out and "--no-color" in out, "invalid check --help")


def JT_entry_errors() -> None:
    """
        Usage errors exit 2 with a hint; unavailable features say so.

        Returns
        ----------
        None
            Nothing.
    """
    code, _, err = run_main(["chek"])
    Assertion(code == 2 and "hint: Did you mean 'check'?" in err, "missing suggestion")
    code, _, err = run_main(["check", "-v"])
    Assertion(code == 2 and "'-V'" in err, "missing -V hint")
    from sources.constants import ROOT_COMMAND
    from sources.subcommands.registry import load_command

    missing: list[str] = [command.name for command in ROOT_COMMAND.subcommands if load_command(command.name) is None]
    Assertion(not missing, f"subcommands without implementation: {missing}")
    code, out, _ = run_main(["--completion", "bash"])
    Assertion(code == 0 and "complete -F _jccs jccs" in out, "bash completion not printed")


def JT_entry_missing_module() -> None:
    """
        A missing module of a dependency is a broken installation (exit 4, hint to reinstall, no traceback hint); a
        missing module of JCCS itself stays an internal error (exit 1), found by the install matrix of plan 29.

        Returns
        ----------
        None
            Nothing.
    """
    import sources.subcommands.runner as runner_module

    original = runner_module.dispatch
    for name in ("jarbin_toolkit_time", "sources.rules.gone"):
        def dispatch(*_: object, missing: str = name) -> int:
            raise ModuleNotFoundError(f"No module named '{missing}'", name=missing)

        runner_module.dispatch = dispatch
        try:
            code, _, err = run_main(["--version"])
        finally:
            runner_module.dispatch = original
        if name.startswith("sources"):
            Assertion(code == 1 and "internal error: ModuleNotFoundError" in err, f"own module: {err}")
        else:
            Assertion.eq((code, err.splitlines()), (4, ["jccs: error: the Python module 'jarbin_toolkit_time' is missing: this installation of JCCS is incomplete.",
                                                         "hint: Reinstall JCCS with its installer (pipx reinstall jarbin-c-coding-style, or uv sync in a checkout), then run jccs doctor."]),
                         "dependency module")


def JT_entry_paths() -> None:
    """
        --paths prints the directories JCCS uses for the project of the working directory.

        Returns
        ----------
        None
            Nothing.
    """
    with tempfile.TemporaryDirectory() as directory:
        root = Path(directory).resolve()
        (root / ".git").mkdir()
        (root / "src").mkdir()
        code, out, _ = run_main(["--paths"], root / "src")
        Assertion.eq(code, 0, "invalid exit code")
        Assertion(f"root: {root}" in out and f"config: {root / '.JCCS' / 'jccs.ini'}" in out, "invalid paths")


def JT_cli_operands() -> None:
    """
        Commands with operands accept positional arguments anywhere among their flags.

        Returns
        ----------
        None
            Nothing.
    """
    parsed = ArgumentParser(ROOT_COMMAND).parse(["check", "src", "--ci", "main.c", "--", "-weird.c"])
    Assertion.eq(parsed.operands, (Path("src"), Path("main.c"), Path("-weird.c")), "invalid operands")
    Assertion.eq(ArgumentParser(ROOT_COMMAND).parse(["check"]).operands, (), "operands not empty by default")
    expect_error(InvalidOperandError, ArgumentParser(ROOT_COMMAND).parse, ["check", ""])


def JT_help_rendering() -> None:
    """
        Help lists arguments, flags with defaults and inherited flags; command_chain follows the path.

        Returns
        ----------
        None
            Nothing.
    """
    chain = command_chain(ROOT_COMMAND, ("check",))
    Assertion(chain[-1] is CHECK_COMMAND, "invalid chain")
    text: str = render_help(chain)
    Assertion("Usage: jccs check [FLAGS] [<path> ...]" in text, "invalid usage")
    Assertion("(default: minor)" in text, "default not shown")
    Assertion(render_usage(chain) == "Usage: jccs check [FLAGS] [<path> ...]", "invalid usage line")


class ClosedPipe(io.StringIO):
    """
        Standard output whose reader went away (`jccs ... | head`): every write raises BrokenPipeError.
        (io.StringIO -> ClosedPipe)
    """

    def write(self, text: str) -> int:
        """
            Refuse the write.

            Parameters
            ----------
            text : str
                The text.

            Returns
            ----------
            int
                Never returns.

            Raises
            ----------
            BrokenPipeError
                Always.
        """
        raise BrokenPipeError(32, "Broken pipe")


def JT_entry_broken_pipe() -> None:
    """
        A closed standard output (`jccs init --list-presets | head -1`) ends the run quietly with exit 0: no error
        message, no internal error.

        Returns
        ----------
        None
            Nothing.
    """
    stderr: io.StringIO = io.StringIO()
    with tempfile.TemporaryDirectory() as directory:
        code: int = main(["init", "--list-presets"], Services(io.StringIO(), ClosedPipe(), stderr, {}, Path(directory), addon_candidates=()))
    Assertion.eq((code, stderr.getvalue()), (0, ""), "broken pipe")


# ---------------------------------------------------------------------------
# Run
# ---------------------------------------------------------------------------

# Test group of sources/application.py, sources/subcommands/runner.py and sources/cli/help.py.
JTT_JCCS_APPLICATION_Entry: JarTest = JarTest()
JTT_JCCS_APPLICATION_Entry.fetch()

if __name__ == "__main__":
    JTT_EXIT_CODE: int = JTT_JCCS_APPLICATION_Entry.run()
    raise SystemExit(JTT_EXIT_CODE or suite_exit_code(JTT_JCCS_APPLICATION_Entry))
