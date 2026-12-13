import json
import subprocess
import tempfile
from pathlib import Path
from typing import Any

from jarbin_toolkit_jartest import JarTest, Assertion

from jccs_api import ExitCode
from jccs_api.testing import run_check
from jccs_typescript.addon import ADDON

from ..helpers import (JCCS_LAUNCHER, TIMED_RUNS, TYPICAL_RUN_BUDGET, best_time, internal_errors, jccs_command, preset_config, suite_exit_code,
                       typical_project, write_project)


# Worker counts compared by JT_serial_and_parallel_same_report: one process, then a pool of workers (an explicit
# count is kept even for a small run).
WORKER_COUNTS: tuple[str, ...] = ("1", "3")

# Members of the `run` object of the JSON report that depend on the run itself, not on its result.
RUN_TIMING_KEYS: frozenset[str] = frozenset({"timing"})


def _cold_run(preset: str) -> None:
    """
        A whole cold `jccs check` of the typical project with a preset of the addon (rules, index and reports
        included) stays under the budget of plan 27 section 13.3 (best of TIMED_RUNS runs: a loaded machine retries,
        a real slowdown fails every run), without an analysis, syntax or internal error.

        Parameters
        ----------
        preset : str
            Preset name without the addon (`google`, `core`).

        Returns
        ----------
        None
            Nothing.
    """
    files: dict[str, bytes] = typical_project()
    config: str = preset_config(preset)
    elapsed, result = best_time(lambda: run_check(files, config, addons=(ADDON,)), TYPICAL_RUN_BUDGET)
    lines: int = sum(content.count(b"\n") for content in files.values())
    print(f"typescript:{preset}: {len(files)} files, {lines} lines, cold run in {elapsed:.2f} s")
    Assertion.eq(internal_errors(result), [], f"{preset}: no analysis, syntax or internal error")
    Assertion(elapsed < TYPICAL_RUN_BUDGET, f"{preset}: run of {len(files)} files in {elapsed:.2f} s, best of {TIMED_RUNS} runs (budget {TYPICAL_RUN_BUDGET} s)")


def _report(root: Path, global_dir: Path, workers: str) -> tuple[int, dict[str, Any]]:
    """
        Exit code and JSON report of a cold `bin/jccs check` of a scratch project, without the timings.

        Parameters
        ----------
        root : Path
            The project.
        global_dir : Path
            JCCS_GLOBAL_DIR of the run.
        workers : str
            Value of `--parallel`.

        Returns
        ----------
        tuple[int, dict[str, Any]]
            The exit code and the report.
    """
    completed: subprocess.CompletedProcess[str] = jccs_command(root, global_dir, "check", "--no-cache", "--format", "json", "--parallel", workers)
    report: dict[str, Any] = json.loads(completed.stdout) if completed.stdout.startswith("{") else {"stderr": completed.stderr}
    if isinstance(report.get("run"), dict):
        report["run"] = {key: value for key, value in report["run"].items() if key not in RUN_TIMING_KEYS}
    return completed.returncode, report


def JT_google_typical_project_cold() -> None:
    """
        Cold run of the typical project (about 50 files, about 10k LOC) with `typescript:google` under 3 s.

        Returns
        ----------
        None
            Nothing.
    """
    _cold_run("google")


def JT_core_typical_project_cold() -> None:
    """
        Cold run of the typical project (about 50 files, about 10k LOC) with `typescript:core` under 3 s.

        Returns
        ----------
        None
            Nothing.
    """
    _cold_run("core")


def JT_serial_and_parallel_same_report() -> None:
    """
        `bin/jccs check --format json` of the typical project gives the same report (diagnostics in order, summary,
        errors, run outcome) and the same exit code serial (`--parallel 1`) and with a pool of workers
        (`--parallel 3`, the module index linked once before the fork), with each preset. Skipped when the JCCS launcher
        of a source checkout is not reachable (the addon installed alone).

        Returns
        ----------
        None
            Nothing.
    """
    files: dict[str, bytes] = typical_project()
    with tempfile.TemporaryDirectory(prefix="jccs-typescript-") as directory:
        for preset in ("google", "core"):
            root: Path = Path(directory) / preset
            write_project(root, {**files, ".JCCS/jccs.ini": f"[addons]\nenable = typescript\n\n{preset_config(preset)}"})
            reports: list[tuple[int, dict[str, Any]]] = [_report(root, Path(directory) / "global", workers) for workers in WORKER_COUNTS]
            serial_code, serial = reports[0]
            Assertion.eq(serial_code, int(ExitCode.FINDINGS), f"{preset}: exit code {serial.get('stderr', '')}")
            Assertion(len(serial.get("diagnostics", ())) > 0, f"{preset}: findings reported")
            Assertion.eq([item["path"] for item in serial.get("diagnostics", ()) if item["rule"].startswith("jccs/")], [], f"{preset}: no JCCS error")
            for workers, (code, report) in zip(WORKER_COUNTS[1:], reports[1:]):
                Assertion.eq(code, serial_code, f"{preset}: exit code with --parallel {workers}")
                for key in ("diagnostics", "summary", "errors", "fixes", "run"):
                    Assertion(report.get(key) == serial.get(key), f"{preset}: same {key} serial and with --parallel {workers}")


# ---------------------------------------------------------------------------
# Run
# ---------------------------------------------------------------------------

# Performance of plan 27 section 13.3 and the INVARIANT of section 5.10: cold runs of the typical project under their
# budget, the same report serial and with --parallel.
JTT_TYPESCRIPT_RUNS_Performance: JarTest = JarTest()
JTT_TYPESCRIPT_RUNS_Performance.fetch()
if not JCCS_LAUNCHER.is_file():
    print(f"JT_serial_and_parallel_same_report skipped: {JCCS_LAUNCHER} not found (the addon is not inside a JCCS checkout).")
    JTT_TYPESCRIPT_RUNS_Performance.get_tests()["JT_serial_and_parallel_same_report"].skip()

if __name__ == "__main__":
    JTT_EXIT_CODE: int = JTT_TYPESCRIPT_RUNS_Performance.run()
    raise SystemExit(JTT_EXIT_CODE or suite_exit_code(JTT_TYPESCRIPT_RUNS_Performance))
