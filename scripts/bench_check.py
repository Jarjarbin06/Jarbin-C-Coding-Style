"""
    Benchmark of `jccs check` (plan 26, step 1): time a run of `check_project` on a project, phase by phase, and print
    a digest of its diagnostics so that an optimisation can prove that the report did not change.

        python scripts/bench_check.py <project> [--target <path> ...] [--repeat 3] [--parallel N] [--json]

    The digest covers every diagnostic (rule, check, location, message, severity, detection, fingerprint) in report
    order: two runs with the same digest give the same report.
"""
import argparse
import dataclasses
import hashlib
import json
import sys
import time
from collections.abc import Sequence
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from sources.engine.api import CheckOptions, CheckReport, check_project  # noqa: E402


def diagnostics_digest(report: CheckReport) -> str:
    """
        SHA-256 of the diagnostics of a report, in report order.

        Parameters
        ----------
        report : CheckReport
            The report.

        Returns
        ----------
        str
            The first 16 hexadecimal digits of the digest.
    """
    digest: Any = hashlib.sha256()
    for item in report.result.diagnostics:
        location: Any = item.location
        parts: tuple[Any, ...] = (item.rule_id, item.check_id, location.path, location.line, location.column, location.end_line, location.end_column,
                                  item.message, item.severity.value, item.detection.value, item.fingerprint)
        digest.update(repr(parts).encode("utf-8"))
        digest.update(b"\n")
    return digest.hexdigest()[:16]


def run_once(root: Path, targets: Sequence[Path], parallel: int | None) -> tuple[float, CheckReport]:
    """
        One cold run of `check_project` (no result cache, no `.JCCS` created).

        Parameters
        ----------
        root : Path
            Project directory.
        targets : Sequence[Path]
            Files or directories to analyse (empty: the whole project).
        parallel : int | None
            Worker count, when the engine supports it (None: the engine default).

        Returns
        ----------
        tuple[float, CheckReport]
            Wall time in seconds, and the report.
    """
    options: CheckOptions = CheckOptions(use_cache=False, create_project_directory=False, targets=tuple(targets))
    if parallel is not None and "parallel" in CheckOptions.__dataclass_fields__:
        options = dataclasses.replace(options, parallel=parallel)
    started: float = time.perf_counter()
    report: CheckReport = check_project(root, options)
    return time.perf_counter() - started, report


def main(argv: Sequence[str] | None = None) -> int:
    """
        Parse the arguments, run the benchmark and print the result.

        Parameters
        ----------
        argv : Sequence[str] | None
            Arguments (default: the command line).

        Returns
        ----------
        int
            Exit code.
    """
    parser: argparse.ArgumentParser = argparse.ArgumentParser(description="Time jccs check and digest its diagnostics.")
    parser.add_argument("root", type=Path)
    parser.add_argument("--target", type=Path, action="append", default=[])
    parser.add_argument("--repeat", type=int, default=1)
    parser.add_argument("--parallel", type=int, default=None)
    parser.add_argument("--json", action="store_true")
    arguments: argparse.Namespace = parser.parse_args(argv)
    root: Path = arguments.root.resolve()
    targets: list[Path] = [root / target for target in arguments.target]
    times: list[float] = []
    report: CheckReport | None = None
    for _ in range(max(1, arguments.repeat)):
        elapsed, report = run_once(root, targets, arguments.parallel)
        times.append(elapsed)
    assert report is not None
    result: dict[str, Any] = {
        "python": sys.version.split()[0],
        "best_s": round(min(times), 3),
        "runs_s": [round(value, 3) for value in times],
        "phases_s": {name: round(value / 1000, 3) for name, value in report.timing.items()},
        "files_analysed": len(report.result.files_analyzed),
        "diagnostics": len(report.result.diagnostics),
        "digest": diagnostics_digest(report),
    }
    if arguments.json:
        print(json.dumps(result, sort_keys=True))
    else:
        for key, value in result.items():
            print(f"{key}: {value}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
