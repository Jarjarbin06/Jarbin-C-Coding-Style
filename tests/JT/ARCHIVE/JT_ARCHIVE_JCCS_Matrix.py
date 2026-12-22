import json
import os
import pty
import select
import signal
import subprocess
import tempfile
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

from jarbin_toolkit_jartest import JarTest, Assertion

from sources.constants import GITHUB_REPOSITORY, INSTALL_ROOT, PROGRAM_VERSION
from tests.JT.helpers import suite_exit_code


# Command that runs jccs (plan 33 section 4, test 3): the launcher of an unpacked archive (`JCCS_TEST_COMMAND`, set by
# `scripts/build_archive.py --test`), else `bin/jccs` of this checkout.
COMMAND: str = os.environ.get("JCCS_TEST_COMMAND") or str(INSTALL_ROOT / "bin" / "jccs")

# Whether the command is the launcher of a portable archive (its `info --build` says `source: archive`).
ARCHIVE: bool = "JCCS_TEST_COMMAND" in os.environ

# Epitech header of the files of the scratch projects.
HEADER: str = "/*\n** EPITECH PROJECT, 2026\n** matrix\n** File description:\n** Sample file.\n*/\n\n"

# A clean file, and a file with a major finding (C-C3 goto) and a fixable minor one (C-G7 trailing space).
CLEAN_SOURCE: str = HEADER + "int main(void)\n{\n    return 0;\n}\n"
DIRTY_SOURCE: str = HEADER + "int helper(void)\n{\n    goto end;\nend:\n    return 0; \n}\n"

# Longest run of one command, in seconds.
TIMEOUT: float = 300.0


def _environment(home: Path) -> dict[str, str]:
    """
        Environment of a command: a private HOME and XDG folders, the system tools only on PATH, no Python variable.

        Parameters
        ----------
        home : Path
            The HOME.

        Returns
        ----------
        dict[str, str]
            The environment.
    """
    return {"HOME": str(home), "PATH": "/usr/local/bin:/usr/bin:/bin", "LANG": "C.UTF-8", "TERM": "xterm-256color",
            "XDG_CONFIG_HOME": str(home / ".config"), "XDG_STATE_HOME": str(home / ".local" / "state"), "XDG_CACHE_HOME": str(home / ".cache")}


def _project(root: Path) -> Path:
    """
        A scratch git project with a clean and a dirty C file.

        Parameters
        ----------
        root : Path
            Empty directory.

        Returns
        ----------
        Path
            The project.
    """
    (root / "src").mkdir(parents=True)
    (root / "src" / "main.c").write_text(CLEAN_SOURCE, encoding="utf-8")
    (root / "src" / "helper.c").write_text(DIRTY_SOURCE, encoding="utf-8")
    subprocess.run(["git", "init", "-q", str(root)], check=True)
    return root


def _jccs(*arguments: str, cwd: Path, home: Path, stdin: str | None = None, extra: dict[str, str] | None = None) -> tuple[int, str]:
    """
        Run jccs with the command of the matrix.

        Parameters
        ----------
        *arguments : str
            jccs arguments.
        cwd : Path
            Working directory.
        home : Path
            HOME of the run.
        stdin : str | None
            Standard input (None: none).
        extra : dict[str, str] | None
            More environment variables.

        Returns
        ----------
        tuple[int, str]
            Exit code, and stdout followed by stderr.
    """
    result: subprocess.CompletedProcess[str] = subprocess.run([COMMAND, *arguments], cwd=cwd, env={**_environment(home), **(extra or {})}, input=stdin,
                                                              capture_output=True, text=True, timeout=TIMEOUT)
    return result.returncode, result.stdout + result.stderr


def _scratch() -> tuple[tempfile.TemporaryDirectory[str], Path, Path]:
    """
        A temporary directory with a HOME and a scratch project.

        Returns
        ----------
        tuple[tempfile.TemporaryDirectory[str], Path, Path]
            The directory (to clean up), the HOME and the project.
    """
    directory: tempfile.TemporaryDirectory[str] = tempfile.TemporaryDirectory()
    home: Path = Path(directory.name) / "home"
    home.mkdir()
    return directory, home, _project(Path(directory.name) / "project")


def JT_matrix_version_and_info() -> None:
    """
        `--version` and `info --build` give the version of the code; from an archive, the build source is `archive`.

        Returns
        ----------
        None
            Nothing.
    """
    directory, home, project = _scratch()
    with directory:
        code, output = _jccs("--version", cwd=project, home=home)
        Assertion(code == 0 and f"jccs {PROGRAM_VERSION}" in output, f"--version: {code} {output!r}")
        code, output = _jccs("info", "--build", cwd=project, home=home)
        Assertion(code == 0 and f"version: {PROGRAM_VERSION}" in output, f"info --build: {code} {output!r}")
        Assertion(not ARCHIVE or "source: archive" in output, f"archive source: {output!r}")


def JT_matrix_check_fix_rollback() -> None:
    """
        `check` reports the dirty file (exit 84), `--fix --diff` prints a diff, `--fix` writes a journal that
        `--rollback latest` restores.

        Returns
        ----------
        None
            Nothing.
    """
    directory, home, project = _scratch()
    with directory:
        code, output = _jccs("check", "--no-cache", cwd=project, home=home)
        Assertion(code == 84 and "src/helper.c" in output, f"check: {code} {output[-400:]!r}")
        code, output = _jccs("check", "--fix", "--diff", cwd=project, home=home)
        Assertion("@@" in output, f"--fix --diff: {code} {output[-400:]!r}")
        code, _ = _jccs("check", "--fix", cwd=project, home=home)
        Assertion(DIRTY_SOURCE != (project / "src" / "helper.c").read_text(encoding="utf-8"), f"--fix wrote nothing ({code})")
        code, output = _jccs("check", "--rollback", "latest", cwd=project, home=home)
        Assertion(code == 0 and (project / "src" / "helper.c").read_text(encoding="utf-8") == DIRTY_SOURCE, f"--rollback: {code} {output[-400:]!r}")


def JT_matrix_parallel_and_cache() -> None:
    """
        A check with `-p 2` gives the report of `-p 1`, and a second run is served by the result cache.

        Returns
        ----------
        None
            Nothing.
    """
    directory, home, project = _scratch()
    with directory:
        serial: tuple[int, str] = _jccs("check", "-f", "json", "--no-cache", "--no-history", "-p", "1", cwd=project, home=home)
        pooled: tuple[int, str] = _jccs("check", "-f", "json", "--no-cache", "--no-history", "-p", "2", cwd=project, home=home)
        Assertion.eq(json.loads(pooled[1])["diagnostics"], json.loads(serial[1])["diagnostics"], "parallel report")
        _jccs("check", "--no-history", cwd=project, home=home)
        code, output = _jccs("check", "-V", "--no-history", cwd=project, home=home)
        Assertion("from cache" in output and code == 84, f"cache: {code} {output[-400:]!r}")


def JT_matrix_watch_once() -> None:
    """
        `watch` checks the project, then stops on Ctrl-C (SIGINT) after its first report.

        Returns
        ----------
        None
            Nothing.
    """
    directory, home, project = _scratch()
    with directory:
        process: subprocess.Popen[str] = subprocess.Popen([COMMAND, "watch", "--no-clear"], cwd=project, env=_environment(home), stdin=subprocess.DEVNULL,
                                                          stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
        output: str = ""
        end: float = time.time() + TIMEOUT
        assert process.stdout is not None
        while time.time() < end and "helper.c" not in output:
            line: str = process.stdout.readline()
            if not line:
                break
            output += line
        process.send_signal(signal.SIGINT)
        try:
            rest, _ = process.communicate(timeout=30)
        except subprocess.TimeoutExpired:
            process.kill()
            rest, _ = process.communicate()
        Assertion("helper.c" in output and "Traceback" not in output + rest, f"watch: {process.returncode} {(output + rest)[-400:]!r}")


def JT_matrix_rules_and_explain() -> None:
    """
        `rule --list` lists the rules, `explain C-G1` explains a rule.

        Returns
        ----------
        None
            Nothing.
    """
    directory, home, project = _scratch()
    with directory:
        code, output = _jccs("rule", "--list", cwd=project, home=home)
        Assertion(code == 0 and "C-G1" in output, f"rule --list: {code} {output[-300:]!r}")
        code, output = _jccs("explain", "C-G1", cwd=project, home=home)
        Assertion(code == 0 and "C-G1" in output, f"explain: {code} {output[-300:]!r}")


def JT_matrix_history_stats_score() -> None:
    """
        After two recorded checks, `history`, `stats` and `score` answer.

        Returns
        ----------
        None
            Nothing.
    """
    directory, home, project = _scratch()
    with directory:
        _jccs("check", cwd=project, home=home)
        _jccs("check", cwd=project, home=home)
        for command in (("history",), ("stats",), ("score",)):
            code, output = _jccs(*command, cwd=project, home=home)
            Assertion(code == 0 and output.strip(), f"{command[0]}: {code} {output[-300:]!r}")


def JT_matrix_self_test_and_doctor() -> None:
    """
        The self-test (`test --filter 'selftest/*'`) passes whole, and `doctor --offline` finds no error.

        Returns
        ----------
        None
            Nothing.
    """
    directory, home, project = _scratch()
    with directory:
        code, output = _jccs("test", "--filter", "selftest/*", cwd=project, home=home)
        Assertion(code == 0 and " 0 failed" in output, f"test: {code} {output[-400:]!r}")
        code, output = _jccs("doctor", "--offline", cwd=project, home=home)
        Assertion(code == 0, f"doctor: {code} {output[-600:]!r}")


def JT_matrix_init_prompt_completion() -> None:
    """
        `init --yes` sets a project up, `prompt --shell bash` prints its snippet, `--completion bash` its script.

        Returns
        ----------
        None
            Nothing.
    """
    directory, home, project = _scratch()
    with directory:
        code, output = _jccs("init", "--yes", cwd=project, home=home)
        Assertion(code == 0 and (project / ".JCCS" / "jccs.ini").is_file(), f"init: {code} {output[-300:]!r}")
        code, output = _jccs("prompt", "--shell", "bash", cwd=project, home=home)
        Assertion(code == 0 and "jccs" in output, f"prompt: {code} {output[-300:]!r}")
        code, output = _jccs("--completion", "bash", cwd=project, home=home)
        Assertion(code == 0 and "complete" in output, f"completion: {code} {output[-300:]!r}")


class _Releases(BaseHTTPRequestHandler):
    """
        A fake GitHub API: one release one minor version above the running one.
        (BaseHTTPRequestHandler)
    """

    def do_GET(self) -> None:  # noqa: N802 - name required by BaseHTTPRequestHandler
        """
            Answer the releases list.

            Returns
            ----------
            None
                Nothing.
        """
        major, minor, _ = (int(part) for part in PROGRAM_VERSION.split(".")[:3])
        body: bytes = json.dumps([{"tag_name": f"v{major}.{minor + 1}.0", "prerelease": False, "draft": False, "assets": []}]).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, format: str, *args: Any) -> None:  # noqa: A002 - signature of BaseHTTPRequestHandler
        """
            Stay quiet.

            Parameters
            ----------
            format : str
                Message format.
            *args : Any
                Its values.

            Returns
            ----------
            None
                Nothing.
        """


def JT_matrix_update_check() -> None:
    """
        From an archive, `update --check` reads the GitHub releases (a local fake API) and sees the newer version.
        A checkout reads its git tags instead (network): the case is checked from an archive only.

        Returns
        ----------
        None
            Nothing.
    """
    if not ARCHIVE:
        Assertion(True, "update --check is checked from an archive only")
        return
    server: ThreadingHTTPServer = ThreadingHTTPServer(("127.0.0.1", 0), _Releases)
    thread: threading.Thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    directory, home, project = _scratch()
    try:
        with directory:
            code, output = _jccs("update", "--check", cwd=project, home=home, extra={"JCCS_GITHUB_API_URL": f"http://127.0.0.1:{server.server_address[1]}"})
            major, minor, _ = (int(part) for part in PROGRAM_VERSION.split(".")[:3])
            Assertion(f"{major}.{minor + 1}.0" in output, f"update --check ({GITHUB_REPOSITORY}): {code} {output[-400:]!r}")
    finally:
        server.shutdown()


def JT_matrix_ui_starts() -> None:
    """
        `jccs ui` starts in a pseudo-terminal and draws its tabs.

        Returns
        ----------
        None
            Nothing.
    """
    directory, home, project = _scratch()
    with directory:
        pid, descriptor = pty.fork()
        if pid == 0:
            os.chdir(project)
            os.execve(COMMAND, [COMMAND, "ui"], _environment(home))
        output: bytes = b""
        end: float = time.time() + 20
        while time.time() < end and b"Overview" not in output and b"Over" not in output:
            ready, _, _ = select.select([descriptor], [], [], 0.5)
            if ready:
                try:
                    output += os.read(descriptor, 65536)
                except OSError:
                    break
        try:
            os.kill(pid, signal.SIGKILL)
        except ProcessLookupError:
            pass
        os.waitpid(pid, 0)
        Assertion(b"Over" in output and b"Traceback" not in output, f"ui: {output[-400:]!r}")


# ---------------------------------------------------------------------------
# Run
# ---------------------------------------------------------------------------

# Test group of the feature matrix of plan 33 (ARCH-08): every subcommand through one command, the launcher of an
# archive or `bin/jccs` of this checkout.
JTT_JCCS_ARCHIVE_Matrix: JarTest = JarTest()
JTT_JCCS_ARCHIVE_Matrix.fetch()

if __name__ == "__main__":
    JTT_EXIT_CODE: int = JTT_JCCS_ARCHIVE_Matrix.run()
    raise SystemExit(JTT_EXIT_CODE or suite_exit_code(JTT_JCCS_ARCHIVE_Matrix))
