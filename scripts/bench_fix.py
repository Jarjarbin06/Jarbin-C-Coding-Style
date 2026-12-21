"""
    Benchmark of `jccs check --fix` (plan 30, FIXSPEED-01): time `fix_project` on a project, and print the passes, the
    applied, rejected and left fixes, and a digest of the result, so that an optimisation can prove that the fixed
    contents and the report did not change.

        python scripts/bench_fix.py <project> [--unsafe] [--parallel N] [--json] [--dump <file.json>]
        python scripts/bench_fix.py --generate <files> <directory>

    The digest covers the fixed content of every file, the applied fixes (rule, kind, location of the diagnostic) and
    the rejected ones (rule, kind, reason) of every file, in path order, and the diagnostics of the final run: two runs
    with the same digest give the same fixes and the same report. The offsets of the edits are left out: a fix applied
    in another pass has the same effect with other offsets. `--dump` writes the same data in full, to compare two
    runs file by file. `--generate` writes the C project of plan 30, section 2: one file
    per function, a header that declares every function and that every file includes, safe findings and the multi-file
    unsafe fix `add_const`.
"""

import argparse
import dataclasses
import hashlib
import inspect
import json
import shutil
import subprocess
import sys
import time
from collections.abc import Sequence
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from sources.engine.api import CheckOptions, CheckReport, check_project  # noqa: E402
from sources.enums import FixApplicability  # noqa: E402
from sources.fixers.engine import FixOptions, FixOutcome, analysis_of, fix_project  # noqa: E402


# File header of every generated file (the Epitech header, so that C-G1 has nothing to fix).
GENERATED_HEADER: str = "/*\n** EPITECH PROJECT, 2026\n** bench\n** File description:\n** {what}\n*/\n"


def generate_project(root: Path, count: int) -> None:
    """
        Write the generated C project of plan 30, section 2 (the directory is replaced, then made a git repository).

        Parameters
        ----------
        root : Path
            Project directory.
        count : int
            Number of C files.

        Returns
        ----------
        None
            Nothing.
    """
    shutil.rmtree(root, ignore_errors=True)
    (root / "include").mkdir(parents=True)
    (root / "src").mkdir()
    declarations: str = "\n".join(f"int computeValue{index}(int *data, int size);" for index in range(count))
    header: str = GENERATED_HEADER.format(what="common") + "\n#ifndef COMMON_H\n#define COMMON_H\n\n" + declarations + "\n\n#endif\n"
    (root / "include" / "common.h").write_text(header, encoding="utf-8")
    for index in range(count):
        other: int = (index + 1) % count
        body: str = (
            GENERATED_HEADER.format(what=f"file {index}") + "\n#include \"common.h\"\n\n"
            f"int computeValue{index}(int *data, int size)\n"
            "{\n"
            "    int total = 0;   \n"
            "\n"
            "    for(int k = 0; k < size; k++){\n"
            "        total += data[k];\n"
            "    }\n"
            "    return total;\n"
            "}\n\n"
            f"static int twice_{index}(int x)\n"
            "{\n"
            "  return x * 2;\n"
            "}\n\n"
            f"int helper_{index}(int x)\n"
            "{\n"
            f"    return twice_{index}(x) + computeValue{other}(&x, 1);  \n"
            "}\n"
        )
        (root / "src" / f"file_{index}.c").write_text(body, encoding="utf-8")
    subprocess.run(["git", "init", "-q"], cwd=root, check=True)


def outcome_data(outcome: FixOutcome) -> dict[str, Any]:
    """
        What a fix run produced, comparable between two runs: per file, the digest of the fixed content, the applied
        fixes (rule, kind, location of the diagnostic) and the rejected ones (rule, kind, reason); the final diagnostics.

        Parameters
        ----------
        outcome : FixOutcome
            The result of `fix_project`.

        Returns
        ----------
        dict[str, Any]
            The data, in path order.
    """
    files: list[dict[str, Any]] = []
    for file in sorted(outcome.files, key=lambda item: item.path):
        applied: list[list[Any]] = sorted([fix.rule_id, fix.kind, fix.diagnostic.location.line, fix.diagnostic.location.column] for fix in file.applied)
        rejected: list[list[Any]] = sorted([item.fix.rule_id, item.fix.kind, item.reason] for item in file.rejected)
        files.append({"path": file.path, "fixed": hashlib.sha256(file.fixed).hexdigest()[:16], "applied": applied, "rejected": rejected})
    diagnostics: list[list[Any]] = [[item.rule_id, item.location.path, item.location.line, item.location.column, item.message, item.fingerprint]
                                    for item in outcome.result.diagnostics]
    return {"files": files, "diagnostics": diagnostics}


def outcome_digest(outcome: FixOutcome) -> str:
    """
        SHA-256 of the result of a fix run (`outcome_data`).

        Parameters
        ----------
        outcome : FixOutcome
            The result of `fix_project`.

        Returns
        ----------
        str
            The first 16 hexadecimal digits of the digest.
    """
    return hashlib.sha256(json.dumps(outcome_data(outcome), sort_keys=True).encode("utf-8")).hexdigest()[:16]


def run_fix(root: Path, unsafe: bool, parallel: int | None, dump: Path | None = None) -> dict[str, Any]:
    """
        One cold check of a project (no result cache, no `.JCCS` created), then `fix_project` on its files, timed.

        Parameters
        ----------
        root : Path
            Project directory.
        unsafe : bool
            Whether the unsafe fixes are applied too (`--unsafe-fixes`).
        parallel : int | None
            Worker count, when the fix engine supports it (None: the engine default).
        dump : Path | None
            File that receives `outcome_data` as JSON, or None.

        Returns
        ----------
        dict[str, Any]
            Timings, passes, fix counts and the digest.
    """
    started: float = time.perf_counter()
    report: CheckReport = check_project(root, CheckOptions(use_cache=False, create_project_directory=False))
    check_seconds: float = time.perf_counter() - started
    files: Any = report.project.files
    contents: dict[str, bytes] = {path: source.raw for path, source in files.items() if source.skipped is None}
    skipped: dict[str, str] = {path: source.skipped for path, source in files.items() if source.skipped is not None}
    levels: frozenset[FixApplicability] = frozenset({FixApplicability.SAFE, FixApplicability.UNSAFE}) if unsafe else frozenset({FixApplicability.SAFE})
    options: FixOptions = FixOptions(applicability=levels)
    if parallel is not None and "parallel" in FixOptions.__dataclass_fields__:
        options = dataclasses.replace(options, parallel=parallel)
    started = time.perf_counter()
    start: Any = (report.project, report.result) if "start" in inspect.signature(fix_project).parameters else None
    outcome: FixOutcome = fix_project(report.plan, contents, targets=report.result.files_analyzed, skipped=skipped, root=report.project.root,
                                      options=options, analysis=analysis_of(report), **({"start": start} if start is not None else {}))
    fix_seconds: float = time.perf_counter() - started
    if dump is not None:
        dump.write_text(json.dumps(outcome_data(outcome), indent=1, sort_keys=True), encoding="utf-8")
    return {
        "check_seconds": round(check_seconds, 2),
        "fix_seconds": round(fix_seconds, 2),
        "passes": outcome.passes,
        "converged": outcome.converged,
        "applied": sum(len(file.applied) for file in outcome.files),
        "rejected": sum(len(file.rejected) for file in outcome.files),
        "left": sum(1 for item in outcome.result.diagnostics if item.fix in levels),
        "digest": outcome_digest(outcome),
    }


def main(argv: Sequence[str] | None = None) -> int:
    """
        Command line of the benchmark.

        Parameters
        ----------
        argv : Sequence[str] | None
            Arguments (None: `sys.argv`).

        Returns
        ----------
        int
            Exit code.
    """
    parser: argparse.ArgumentParser = argparse.ArgumentParser(description="Time jccs check --fix on a project.")
    parser.add_argument("project", nargs="?", type=Path, help="project directory")
    parser.add_argument("--generate", nargs=2, metavar=("FILES", "DIRECTORY"), help="write the generated C project of plan 30")
    parser.add_argument("--unsafe", action="store_true", help="apply the unsafe fixes too")
    parser.add_argument("--parallel", type=int, default=None, help="worker count of the fix engine")
    parser.add_argument("--json", action="store_true", help="print the result as JSON")
    parser.add_argument("--dump", type=Path, default=None, help="write the fixed contents digests and the fixes to a JSON file")
    arguments: argparse.Namespace = parser.parse_args(argv)
    if arguments.generate:
        generate_project(Path(arguments.generate[1]), int(arguments.generate[0]))
        return 0
    if arguments.project is None:
        parser.error("a project directory is required")
    result: dict[str, Any] = run_fix(arguments.project, arguments.unsafe, arguments.parallel, arguments.dump)
    if arguments.json:
        print(json.dumps(result))
    else:
        print("  ".join(f"{key}={value}" for key, value in result.items()))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
