import io
import tempfile
from datetime import datetime, timedelta, timezone
from pathlib import Path

from jarbin_toolkit_jartest import JarTest, Assertion

from sources.application import main
from sources.configs.cleanup import backup_key, backup_project
from sources.constants import PROJECT_BACKUP_RETENTION, PROJECT_BACKUPS_DIRECTORY_NAME
from sources.enums import ExitCode
from sources.services import Services
from tests.JT.helpers import suite_exit_code


# A source file with one minor finding (C-G1: no header).
SOURCE: str = "int main(void)\n{\n    return 0;\n}\n"

# Custom project config written before --clean-all, to check that it comes back.
CUSTOM_CONFIG: str = "[jccs]\nversion = 1\nfail_on = major\n"

# Custom rule file written before --clean-all, to check that it comes back.
CUSTOM_RULE: str = "; custom rule kept by the backup\n"


class TerminalStream(io.StringIO):
    """
        In-memory stream that claims to be a terminal (confirmation prompts).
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


def _run(argv: list[str], cwd: Path, env: dict[str, str], answer: str | None = None) -> tuple[int, str, str]:
    """
        Run the entry point with an environment and in-memory streams.

        Parameters
        ----------
        argv : list[str]
            Command-line arguments.
        cwd : Path
            Working directory.
        env : dict[str, str]
            Environment variables.
        answer : str | None
            Line typed on a terminal (stdin and stderr are then terminals); None for no terminal.

        Returns
        ----------
        tuple[int, str, str]
            Exit code, stdout and stderr.
    """
    stdin: io.StringIO = io.StringIO() if answer is None else TerminalStream(answer + "\n")
    out: io.StringIO = io.StringIO()
    err: io.StringIO = io.StringIO() if answer is None else TerminalStream()
    code: int = main(argv, Services(stdin, out, err, env, cwd, addon_candidates=()))
    return code, out.getvalue(), err.getvalue()


def _project(directory: Path) -> Path:
    """
        Create a project (git root marker plus one source file).

        Parameters
        ----------
        directory : Path
            Project root to create.

        Returns
        ----------
        Path
            The resolved root.
    """
    (directory / ".git").mkdir(parents=True)
    (directory / "src").mkdir()
    (directory / "src" / "main.c").write_text(SOURCE, encoding="utf-8")
    return directory.resolve()


def _customise(root: Path) -> None:
    """
        Replace the project config and add a custom rule file.

        Parameters
        ----------
        root : Path
            Project root (its .JCCS exists).

        Returns
        ----------
        None
            Nothing.
    """
    (root / ".JCCS" / ".jccs.ini").write_text(CUSTOM_CONFIG, encoding="utf-8")
    (root / ".JCCS" / "rules" / "mine.ini").write_text(CUSTOM_RULE, encoding="utf-8")


def JT_clean_generated() -> None:
    """
        `jccs --clean` removes the cache, logs, fix journals and status, keeps the config, the custom rules and the
        .gitignore, and says so; a second run has nothing to clean.

        Returns
        ----------
        None
            Nothing.
    """
    with tempfile.TemporaryDirectory() as directory:
        root: Path = _project(Path(directory) / "demo")
        env: dict[str, str] = {"JCCS_GLOBAL_DIR": str(Path(directory) / "global")}
        _run(["check", "-s"], root, env)
        (root / ".JCCS" / "fix-journal").mkdir()
        _customise(root)
        Assertion((root / ".JCCS" / "cache").is_dir() and (root / ".JCCS" / "status").is_file(), "check created no state")
        code, out, _ = _run(["--clean"], root, env)
        Assertion.eq(code, int(ExitCode.OK), "clean exit code")
        names: set[str] = {path.name for path in (root / ".JCCS").iterdir()}
        Assertion.eq(names, {".gitignore", ".jccs.ini", "rules"}, "entries left by --clean")
        Assertion.eq((root / ".JCCS" / ".jccs.ini").read_text(encoding="utf-8"), CUSTOM_CONFIG, "config kept")
        Assertion("cleaned" in out and ".JCCS/cache" in out and ".JCCS/fix-journal" in out, f"clean message: {out!r}")
        code, out, _ = _run(["--clean"], root, env)
        Assertion(code == int(ExitCode.OK) and out.startswith("nothing to clean"), f"second clean: {out!r}")
        code, out, _ = _run(["--clean"], Path(directory), env)
        Assertion(code == int(ExitCode.OK) and "nothing to clean" in out, f"clean without .JCCS: {out!r}")


def JT_clean_before_subcommand() -> None:
    """
        `--clean` after a subcommand cleans first, writes its message on stderr, then runs the subcommand, which
        recreates the state; `-r` of the subcommand chooses the project.

        Returns
        ----------
        None
            Nothing.
    """
    with tempfile.TemporaryDirectory() as directory:
        root: Path = _project(Path(directory) / "demo")
        env: dict[str, str] = {"JCCS_GLOBAL_DIR": str(Path(directory) / "global")}
        _run(["check", "-s"], root, env)
        code, out, err = _run(["check", "--clean", "--summary-only"], root, env)
        Assertion.eq(code, int(ExitCode.FINDINGS), "check exit code after --clean")
        Assertion("cleaned" in err and "cleaned" not in out, f"message stream: out={out!r} err={err!r}")
        Assertion((root / ".JCCS" / "status").is_file(), "status not recreated by the run")
        code, out, err = _run(["check", "-r", "demo", "--clean", "-s"], Path(directory), env)
        Assertion(code == int(ExitCode.FINDINGS) and str(root) in err, f"--clean with -r: {err!r}")


def JT_clean_cache_outside() -> None:
    """
        A cache directory set outside .JCCS keeps its folder and other files: only the database files go.

        Returns
        ----------
        None
            Nothing.
    """
    with tempfile.TemporaryDirectory() as directory:
        root: Path = _project(Path(directory) / "demo")
        env: dict[str, str] = {"JCCS_GLOBAL_DIR": str(Path(directory) / "global")}
        _run(["check", "-s"], root, env)
        config: Path = root / ".JCCS" / ".jccs.ini"
        config.write_text("[jccs]\nversion = 3\ncache_dir = build/cache\n", encoding="utf-8")
        _run(["check", "-s"], root, env)
        cache: Path = root / "build" / "cache"
        (cache / "keep.txt").write_text("mine\n", encoding="utf-8")
        Assertion((cache / "cache.sqlite").is_file(), "cache not written outside .JCCS")
        _run(["--clean"], root, env)
        Assertion(not (cache / "cache.sqlite").exists(), "cache database kept")
        Assertion((cache / "keep.txt").is_file(), "other file of the cache folder removed")


def JT_clean_all_and_restore() -> None:
    """
        `--clean-all` asks, backs up the config and the custom rules to the global directory, removes .JCCS;
        `--restore <name>` copies them back; a second `--clean-all` makes a second backup.

        Returns
        ----------
        None
            Nothing.
    """
    with tempfile.TemporaryDirectory() as directory:
        root: Path = _project(Path(directory) / "demo")
        global_directory: Path = Path(directory) / "global"
        env: dict[str, str] = {"JCCS_GLOBAL_DIR": str(global_directory)}
        _run(["check", "-s"], root, env)
        _customise(root)
        code, out, err = _run(["--clean-all"], root, env, answer="y")
        Assertion.eq(code, int(ExitCode.OK), "clean-all exit code")
        Assertion("[y/N]" in err, f"no question: {err!r}")
        Assertion(not (root / ".JCCS").exists(), ".JCCS not removed")
        backups: Path = global_directory / PROJECT_BACKUPS_DIRECTORY_NAME / backup_key(root)
        saved: list[Path] = list(backups.iterdir())
        Assertion.eq(len(saved), 1, "one backup")
        Assertion.eq({path.name for path in saved[0].iterdir()}, {".gitignore", ".jccs.ini", "rules", "origin"}, "backup content")
        Assertion("jccs --restore demo" in out, f"restore hint: {out!r}")
        code, out, _ = _run(["--restore", "demo"], root, env)
        Assertion.eq(code, int(ExitCode.OK), "restore exit code")
        Assertion.eq((root / ".JCCS" / ".jccs.ini").read_text(encoding="utf-8"), CUSTOM_CONFIG, "config restored")
        Assertion.eq((root / ".JCCS" / "rules" / "mine.ini").read_text(encoding="utf-8"), CUSTOM_RULE, "rule restored")
        Assertion("restored" in out, f"restore message: {out!r}")
        code, _, err = _run(["--clean-all"], root, env, answer="yes")
        Assertion.eq(code, int(ExitCode.OK), "second clean-all")
        Assertion(not (root / ".JCCS").exists(), ".JCCS not removed again")
        Assertion.eq(len(list(backups.iterdir())), 2, "second backup")


def JT_clean_all_refusals() -> None:
    """
        `--clean-all` refuses without a terminal (exit 2), with a subcommand, before or after it (exit 2, nothing
        asked), stops on a "no", and refuses without a global directory (exit 4); .JCCS stays every time.

        Returns
        ----------
        None
            Nothing.
    """
    with tempfile.TemporaryDirectory() as directory:
        root: Path = _project(Path(directory) / "demo")
        env: dict[str, str] = {"JCCS_GLOBAL_DIR": str(Path(directory) / "global")}
        _run(["check", "-s"], root, env)
        code, _, err = _run(["--clean-all"], root, env)
        Assertion(code == int(ExitCode.USAGE) and "needs a terminal" in err, f"no terminal: {err!r}")
        for argv, expected in ((["check", "--clean-all"], "Unknown flag '--clean-all' for 'check'."), (["--clean-all", "check"], "--clean-all cannot be combined with a subcommand.")):
            code, out, err = _run(argv, root, env, answer="y")
            Assertion(code == int(ExitCode.USAGE) and expected in err and "[y/N]" not in err, f"{argv}: {err!r}")
        code, out, err = _run(["--clean-all"], root, env, answer="n")
        Assertion(code == int(ExitCode.OK) and out == "nothing removed\n" and (root / ".JCCS").is_dir(), f"declined: out={out!r} err={err!r}")
        code, _, err = _run(["--clean-all"], root, {}, answer="y")
        Assertion(code == int(ExitCode.ENVIRONMENT) and "JCCS_GLOBAL_DIR" in err, f"no global directory: {err!r}")
        Assertion((root / ".JCCS" / ".jccs.ini").is_file(), ".JCCS removed by a refused --clean-all")
        for argv in (["--clean", "--clean-all"], ["--clean", "--paths"], ["--clean-all", "--version"], ["--clean", "--restore", "demo"]):
            code, _, _ = _run(argv, root, env)
            Assertion.eq(code, int(ExitCode.USAGE), f"conflict {argv}")


def JT_restore_refusals() -> None:
    """
        `--restore` refuses an unknown name (with a suggestion), a name shared by two projects (the full key
        works), and a subcommand.

        Returns
        ----------
        None
            Nothing.
    """
    with tempfile.TemporaryDirectory() as directory:
        global_directory: Path = Path(directory) / "global"
        env: dict[str, str] = {"JCCS_GLOBAL_DIR": str(global_directory)}
        first: Path = _project(Path(directory) / "a" / "demo")
        second: Path = _project(Path(directory) / "b" / "demo")
        for root in (first, second):
            _run(["check", "-s"], root, env)
            _run(["--clean-all"], root, env, answer="y")
        code, _, err = _run(["--restore", "dem"], first, env)
        Assertion(code == int(ExitCode.USAGE) and "Did you mean 'demo'" in err, f"unknown name: {err!r}")
        code, _, err = _run(["--restore", "demo"], first, env)
        Assertion(code == int(ExitCode.USAGE) and "Several projects" in err and backup_key(first) in err, f"ambiguous: {err!r}")
        code, _, _ = _run(["--restore", backup_key(first)], first, env)
        Assertion(code == int(ExitCode.OK) and (first / ".JCCS" / ".jccs.ini").is_file(), "restore by key")
        code, _, err = _run(["--restore", backup_key(first), "check"], first, env)
        Assertion(code == int(ExitCode.USAGE) and "subcommand" in err, f"restore with a subcommand: {err!r}")


def JT_clean_backups() -> None:
    """
        `--clean-backups <project>` removes the backups of one project after a confirmation, `all` the backups of
        every project; the history and the global config stay; refusals: no terminal, unknown name, a subcommand,
        a "no" answer.

        Returns
        ----------
        None
            Nothing.
    """
    with tempfile.TemporaryDirectory() as directory:
        global_directory: Path = Path(directory) / "global"
        env: dict[str, str] = {"JCCS_GLOBAL_DIR": str(global_directory)}
        first: Path = _project(Path(directory) / "one")
        second: Path = _project(Path(directory) / "two")
        for root in (first, second):
            _run(["check", "-s"], root, env)
            _run(["--clean-all"], root, env, answer="y")
        (global_directory / "config.ini").write_text("[jccs]\nhistory = true\n", encoding="utf-8")
        backups: Path = global_directory / PROJECT_BACKUPS_DIRECTORY_NAME
        code, _, err = _run(["--clean-backups", "one"], first, env)
        Assertion(code == int(ExitCode.USAGE) and "needs a terminal" in err, f"no terminal: {err!r}")
        code, out, _ = _run(["--clean-backups", "one"], first, env, answer="n")
        Assertion(code == int(ExitCode.OK) and "nothing removed" in out and (backups / backup_key(first)).is_dir(), f"declined: {out!r}")
        code, out, err = _run(["--clean-backups", "one"], first, env, answer="y")
        Assertion.eq(code, int(ExitCode.OK), "clean-backups exit code")
        Assertion("[y/N]" in err and f"removed 1 backup of {backup_key(first)}" in out, f"messages: out={out!r} err={err!r}")
        Assertion(not (backups / backup_key(first)).exists() and (backups / backup_key(second)).is_dir(), "wrong backups removed")
        code, _, err = _run(["--clean-backups", "one"], first, env, answer="y")
        Assertion(code == int(ExitCode.USAGE) and "No backup" in err, f"unknown name: {err!r}")
        code, _, err = _run(["--clean-backups", "two", "check"], second, env)
        Assertion(code == int(ExitCode.USAGE) and "subcommand" in err, f"with a subcommand: {err!r}")
        code, out, _ = _run(["--clean-backups", "all"], first, env, answer="yes")
        Assertion(code == int(ExitCode.OK) and "removed 1 backup of 1 project" in out, f"all: {out!r}")
        Assertion(not backups.exists() and (global_directory / "config.ini").is_file(), "global folder not kept")
        code, out, _ = _run(["--clean-backups", "all"], first, env)
        Assertion(code == int(ExitCode.OK) and "no backup to remove" in out, f"nothing left: {out!r}")
        for argv in (["--clean-backups", "all", "--restore", "one"], ["--clean", "--clean-backups", "all"]):
            code, _, _ = _run(argv, first, env)
            Assertion.eq(code, int(ExitCode.USAGE), f"conflict {argv}")


def JT_backup_retention() -> None:
    """
        A project keeps its last PROJECT_BACKUP_RETENTION backups; two backups in the same second get two folders.

        Returns
        ----------
        None
            Nothing.
    """
    with tempfile.TemporaryDirectory() as directory:
        root: Path = _project(Path(directory) / "demo")
        global_directory: Path = Path(directory) / "global"
        (root / ".JCCS").mkdir()
        (root / ".JCCS" / ".jccs.ini").write_text(CUSTOM_CONFIG, encoding="utf-8")
        start: datetime = datetime(2026, 1, 1, tzinfo=timezone.utc)
        for index in range(PROJECT_BACKUP_RETENTION + 2):
            backup_project(root, global_directory, start + timedelta(minutes=index))
        folder: Path = global_directory / PROJECT_BACKUPS_DIRECTORY_NAME / backup_key(root)
        kept: list[str] = sorted(path.name for path in folder.iterdir())
        Assertion.eq(len(kept), PROJECT_BACKUP_RETENTION, "backups kept")
        Assertion.eq(kept[0], "20260101T000200Z", "oldest kept backup")
        last = backup_project(root, global_directory, start + timedelta(minutes=PROJECT_BACKUP_RETENTION + 1))
        Assertion(last is not None and last.path.name.endswith("-2"), "same-second backup folder")
        (root / ".JCCS" / ".jccs.ini").unlink()
        Assertion(backup_project(root, global_directory) is None, "backup of an empty .JCCS")


# ---------------------------------------------------------------------------
# Run
# ---------------------------------------------------------------------------

# Test group of --clean, --clean-all and --restore (sources/configs/cleanup.py, sources/subcommands/clean.py).
JTT_JCCS_APPLICATION_Clean: JarTest = JarTest()
JTT_JCCS_APPLICATION_Clean.fetch()

if __name__ == "__main__":
    JTT_EXIT_CODE: int = JTT_JCCS_APPLICATION_Clean.run()
    raise SystemExit(JTT_EXIT_CODE or suite_exit_code(JTT_JCCS_APPLICATION_Clean))
