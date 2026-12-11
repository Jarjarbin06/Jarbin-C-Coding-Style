import json
import threading
from collections.abc import Callable, Iterator, Mapping, Sequence
from pathlib import Path
from typing import Any

from sources.constants import DEFAULT_GITHUB_RAW_URL, DEFAULT_PYPI_URL, DISTRIBUTION_NAME, GITHUB_REPOSITORY
from sources.errors.environment import ProjectEnvironmentError
from sources.integrations.update.installers import InstallTarget
from sources.subcommands.test.runner import TestCase, matches
from sources.ui.children import ChildProcess
from sources.utils.build_info import BuildInfo
from tests.JT.UI.helpers import FakeChild, FakeChildLauncher


# CHANGELOG.md published with the fake releases.
CHANGELOG: str = "# Changelog\n\n## [2.1.0] - 2026-12-20\n\n- New rules.\n\n## [2.0.0] - 2026-12-01\n\n- First release.\n"


def fake_build(version: str = "2.0.0") -> BuildInfo:
    """
        Build information of a fake PyPI installation.

        Parameters
        ----------
        version : str
            Installed version.

        Returns
        ----------
        BuildInfo
            The information.
    """
    return BuildInfo("pypi", version, "2026-12-01", "abc", None, "CPython", "3.12", "Linux x86_64")


def fake_target(directory: Path, problem: str | None = None, method: str = "pypi") -> InstallTarget:
    """
        Install target of a fake pip installation.

        Parameters
        ----------
        directory : Path
            Its location.
        problem : str | None
            Why it cannot be updated.
        method : str
            Install method.

        Returns
        ----------
        InstallTarget
            The target.
    """
    return InstallTarget(method, "pip" if method == "pypi" else None, directory, problem)


class FakeNetwork:
    """
        Fake HTTP fetcher (no network, UIS-03): PyPI has 2.0.0, 2.1.0 and 2.2.0b1; the changelog of v2.1.0 and v2.0.0
        is published. Every call is counted.

        Attributes
        ----------
        calls : list[str]
            URLs fetched.
        down : bool
            Whether every fetch fails (network down).
    """

    def __init__(self) -> None:
        """
            Create the fetcher.

            Returns
            ----------
            None
                Nothing.
        """
        self.calls: list[str] = []
        self.down: bool = False
        self.files: dict[str, bytes] = {
            f"{DEFAULT_PYPI_URL}/{DISTRIBUTION_NAME}/json": json.dumps({"releases": {
                "2.0.0": [{"yanked": False}], "2.1.0": [{"yanked": False}], "2.2.0b1": [{"yanked": False}],
            }}).encode(),
            f"{DEFAULT_GITHUB_RAW_URL}/{GITHUB_REPOSITORY}/v2.1.0/CHANGELOG.md": CHANGELOG.encode(),
            f"{DEFAULT_GITHUB_RAW_URL}/{GITHUB_REPOSITORY}/v2.0.0/CHANGELOG.md": CHANGELOG.encode(),
        }

    def __call__(self, url: str) -> bytes:
        """
            Fetch a URL.

            Parameters
            ----------
            url : str
                The URL.

            Returns
            ----------
            bytes
                The content.

            Raises
            ----------
            ProjectEnvironmentError
                Unknown URL, or the network is down.
        """
        self.calls.append(url)
        if self.down:
            raise ProjectEnvironmentError(f"Cannot download {url}: network is unreachable.")
        if url not in self.files:
            raise ProjectEnvironmentError(f"Cannot download {url}: HTTP 404.")
        return self.files[url]


class ReportingLauncher(FakeChildLauncher):
    """
        Fake launcher whose `test` children write a JSON report to their `-o` file, like `jccs test -o` (UIS-09).

        Attributes
        ----------
        report : dict[str, Any] | None
            Report written by the next run children.
    """

    def __init__(self) -> None:
        """
            Create the launcher.

            Returns
            ----------
            None
                Nothing.
        """
        super().__init__()
        self.report: dict[str, Any] | None = None
        self.blocking: bool = False

    def launch(self, command: Sequence[str], env: Mapping[str, str], cwd: Path) -> ChildProcess:
        """
            Record a launch, write the report of a run child, return the fake child.

            Parameters
            ----------
            command : Sequence[str]
                Full command.
            env : Mapping[str, str]
                Environment.
            cwd : Path
                Working directory.

            Returns
            ----------
            ChildProcess
                The child.
        """
        argv: list[str] = list(command)[4:]
        if self.blocking and argv[:1] == ["test"] and "--list" not in argv:
            self.launched.append((list(command), dict(env), cwd))
            lines, _ = self.scripts.get("test", ([], 0))
            child: BlockingChild = BlockingChild(lines)
            self.children.append(child)  # type: ignore[arg-type]
            return child
        if argv[:1] == ["test"] and "-o" in argv and self.report is not None:
            pattern: str | None = argv[argv.index("--filter") + 1] if "--filter" in argv else None
            # The selection of `jccs test --filter` itself (a glob, or an ID and the groups above it).
            tests: list[dict[str, Any]] = [test for test in self.report["tests"] if pattern is None
                                           or matches(TestCase(test["id"], test["id"].split("/", 1)[0], lambda: ("", "")), pattern)]
            Path(argv[argv.index("-o") + 1]).write_text(json.dumps({**self.report, "tests": tests}), encoding="utf-8")
        return super().launch(command, env, cwd)


class BlockingChild(FakeChild):
    """
        Child that prints its lines, then waits until a signal arrives (a running self-test); exits 130.
    """

    def __init__(self, lines: Sequence[tuple[str, str]]) -> None:
        """
            Create the child.

            Parameters
            ----------
            lines : Sequence[tuple[str, str]]
                Lines printed before it blocks.

            Returns
            ----------
            None
                Nothing.
        """
        super().__init__(lines, 130)
        self.signalled: threading.Event = threading.Event()

    def lines(self) -> Iterator[tuple[str, str]]:
        """
            The lines, then a wait for a signal.

            Returns
            ----------
            Iterator[tuple[str, str]]
                The lines.
        """
        yield from super().lines()
        self.signalled.wait(30)

    def send_signal(self, number: int) -> None:
        """
            Record a signal and stop blocking.

            Parameters
            ----------
            number : int
                The signal.

            Returns
            ----------
            None
                Nothing.
        """
        super().send_signal(number)
        self.signalled.set()


def progress_lines(results: Sequence[tuple[str, str]]) -> list[tuple[str, str]]:
    """
        stderr lines of a run, as `render.result_line` prints them (with ANSI dim on the position).

        Parameters
        ----------
        results : Sequence[tuple[str, str]]
            (id, status label) pairs.

        Returns
        ----------
        list[tuple[str, str]]
            (stream, line) pairs.
    """
    total: int = len(results)
    return [("stderr", f"\x1b[2m[{index}/{total}]\x1b[0m {label:<5} {test_id}  (1.5 ms)") for index, (test_id, label) in enumerate(results, start=1)]


def report_of(results: Sequence[tuple[str, str]], seed: int | None = None) -> dict[str, Any]:
    """
        JSON report of a run (`jccs test -f json`).

        Parameters
        ----------
        results : Sequence[tuple[str, str]]
            (id, status) pairs.
        seed : int | None
            Seed.

        Returns
        ----------
        dict[str, Any]
            The report.
    """
    tests: list[dict[str, Any]] = [
        {"id": test_id, "suite": test_id.split("/")[0], "status": status, "duration_ms": 1.5,
         "message": "" if status == "passed" else "assertion failed: 1 != 2", "output": "" if status == "passed" else "printed\n"}
        for test_id, status in results
    ]
    counts: dict[str, int] = {"total": len(tests), "passed": sum(1 for test in tests if test["status"] == "passed"),
                              "failed": sum(1 for test in tests if test["status"] == "failed"), "errors": sum(1 for test in tests if test["status"] == "error")}
    return {"schema_version": 1, "seed": seed, "summary": {**counts, "duration_ms": 1.5 * len(tests)}, "tests": tests}


def recorder() -> tuple[list[str], Callable[..., None]]:
    """
        A replacement of `app.copy` that records the texts.

        Returns
        ----------
        tuple[list[str], Callable[..., None]]
            The list of copied texts and the function.
    """
    copied: list[str] = []

    def copy(text: str, what: str = "") -> None:
        copied.append(text)
    return copied, copy
