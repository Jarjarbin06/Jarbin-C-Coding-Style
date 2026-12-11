import json
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Any

from jarbin_toolkit_jartest import JarTest, Assertion

from sources.addons.testing import OFFICIAL_ADDONS_DIRECTORY
from sources.constants import INSTALL_ROOT
from tests.JT.helpers import suite_exit_code


# Opt-in group (not imported by tests/JT/JT_ADDONS.py): it needs `uv` and the build backend (hatchling) in the uv cache.
# Run it with: uv run python -m tests.JT.ADDONS.JT_ADDONS_JCCS_Install

# Seconds allowed to each `uv` or `jccs` subprocess.
COMMAND_TIMEOUT: float = 120.0


def _command(argv: list[str], *, env: dict[str, str] | None = None, cwd: Path | None = None) -> subprocess.CompletedProcess[str]:
    """
        Run a command with a timeout and capture its output (the caller asserts its exit code).

        Parameters
        ----------
        argv : list[str]
            The command.
        env : dict[str, str] | None
            Environment (default: the process one).
        cwd : Path | None
            Working directory.

        Returns
        ----------
        subprocess.CompletedProcess[str]
            The finished process.
    """
    return subprocess.run(argv, env=env, cwd=cwd, capture_output=True, text=True, timeout=COMMAND_TIMEOUT, check=False)


def JT_install_sample_wheel() -> None:
    """
        The sample addon builds into a wheel (package data included) that, installed next to JCCS without its
        dependencies, is found through its `jccs.addons` entry point (`source: installed`), passes
        `jccs addons --test sample` and checks a project.

        Returns
        ----------
        None
            Nothing.
    """
    uv: str | None = shutil.which("uv")
    Assertion(uv is not None, "uv is not installed")
    assert uv is not None
    with tempfile.TemporaryDirectory(prefix="jt-addons-install-") as directory:
        root: Path = Path(directory)
        built: subprocess.CompletedProcess[str] = _command([uv, "build", "--offline", "--wheel", "--out-dir", str(root / "wheels"),
                                                            str(OFFICIAL_ADDONS_DIRECTORY / "jccs-sample")])
        Assertion.eq(built.returncode, 0, f"uv build: {built.stderr}")
        wheels: list[Path] = sorted((root / "wheels").glob("jccs_sample-*.whl"))
        Assertion.eq(len(wheels), 1, "one wheel")
        installed: subprocess.CompletedProcess[str] = _command([uv, "pip", "install", "--offline", "--no-deps", "--target", str(root / "site"), str(wheels[0])])
        Assertion.eq(installed.returncode, 0, f"uv pip install: {installed.stderr}")
        project: Path = root / "project"
        (project / ".JCCS").mkdir(parents=True)
        (project / ".git").mkdir()
        (project / ".JCCS" / ".jccs.ini").write_text("[jccs]\nversion = 3\n\n[addons]\nenable = sample\n", encoding="utf-8")
        (project / "hello.smp").write_text("LET x = 1\n", encoding="utf-8")
        env: dict[str, str] = {key: value for key, value in os.environ.items() if not key.startswith("JCCS_")}
        env.update({"PYTHONPATH": f"{root / 'site'}{os.pathsep}{INSTALL_ROOT}", "JCCS_GLOBAL_DIR": str(root / "global"), "JARBIN_CONSOLE_NO_BANNER": "1"})
        jccs: list[str] = [sys.executable, "-c", "from sources.application import run; run()"]
        listing: subprocess.CompletedProcess[str] = _command([*jccs, "addons", "--json"], env=env, cwd=project)
        Assertion.eq(listing.returncode, 0, f"addons --json: {listing.stderr}")
        entries: list[Any] = [item for item in json.loads(listing.stdout)["addons"] if item["name"] == "sample"]
        Assertion.eq([(entry["version"], entry["source"], entry["state"]) for entry in entries], [("0.1.0", "installed", "enabled")], "listing")
        tested: subprocess.CompletedProcess[str] = _command([*jccs, "addons", "--test", "sample", "--json"], env=env, cwd=project)
        report: Any = json.loads(tested.stdout)
        Assertion.eq((tested.returncode, report["summary"]["total"], report["summary"]["passed"]), (0, 13, 13), "addons --test")
        checked: subprocess.CompletedProcess[str] = _command([*jccs, "check", "--no-cache", "--no-color"], env=env, cwd=project)
        Assertion(checked.returncode == 84 and "hello.smp:1:1: minor [SMP-S1] keyword 'LET' must be written 'let'" in checked.stdout, f"check: {checked.stdout}")


# ---------------------------------------------------------------------------
# Run
# ---------------------------------------------------------------------------

# Opt-in test group of the install path of an addon (plan 18, section 12.1): the sample wheel built locally.
JTT_JCCS_ADDONS_Install: JarTest = JarTest()
JTT_JCCS_ADDONS_Install.fetch()

if __name__ == "__main__":
    JTT_EXIT_CODE: int = JTT_JCCS_ADDONS_Install.run()
    raise SystemExit(JTT_EXIT_CODE or suite_exit_code(JTT_JCCS_ADDONS_Install))
