"""
    Benchmark harness of `jccs check` and `jccs check --fix` (IDEAS 8.1, PERF-01; plan 31): fixed workloads generated
    here (C, and Python, C++ and TypeScript when their addon is installed), each run a few times, compared with the
    baseline committed in `tests/bench/baseline.json`.

        python scripts/bench.py [--only NAME ...] [--repeat 3] [--tolerance 1.3] [--update] [--json]
        make bench          # compare
        make bench-update   # write the baseline

    A workload fails when its digest differs from the baseline (the report or the fixes changed: `bench_check.py`
    and `bench_fix.py` digests), when its median time is above the baseline times the tolerance, or when its peak
    memory is above its budget (`Workload.memory_mb`) or the baseline peak times `MEMORY_TOLERANCE` (plan 38, MEM-09).
    Each run is a child process, so that its peak is its own. A workload of an
    addon that is not installed is skipped. Times depend on the machine: write the baseline on the machine that
    compares (`--update`), and compare on a quiet machine.
"""

import argparse
import dataclasses
import hashlib
import io
import json
import multiprocessing
import os
import resource
import shutil
import statistics
import subprocess
import sys
import tempfile
import time
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from bench_check import diagnostics_digest  # noqa: E402
from bench_fix import GENERATED_HEADER, generate_project, run_fix  # noqa: E402
from sources.application import main as jccs_main  # noqa: E402
from sources.constants import PROGRAM_VERSION  # noqa: E402
from sources.engine.api import CheckOptions, CheckReport, check_project  # noqa: E402
from sources.services import Services  # noqa: E402


# Version of the layout of the baseline file; a baseline of another version is refused.
BASELINE_VERSION: int = 1

# Baseline of the workloads, committed (forced into git: `.gitignore` ignores `*.json`).
BASELINE_PATH: Path = Path(__file__).resolve().parents[1] / "tests" / "bench" / "baseline.json"

# Default factor above the baseline median that fails a workload (machine noise stays below it on a quiet machine).
DEFAULT_TOLERANCE: float = 1.3

# Default number of runs of each workload; the median is compared.
DEFAULT_REPEAT: int = 3

# Factor above the baseline peak memory that fails a workload (plan 38, MEM-09).
MEMORY_TOLERANCE: float = 1.25

# Size of each file of the large C project (`generate_large`), in functions of about 300 bytes.
LARGE_FILE_FUNCTIONS: int = 80

# Header of every generated Python file.
PYTHON_TEMPLATE: str = (
    '"""Module {index} of the benchmark."""\n'
    "import os\n"
    "from pkg.mod_{other} import compute_{other}\n"
    "\n"
    "\n"
    "def compute_{index}(Value, count=0):   \n"
    "    total = Value+count\n"
    "    if total == None:\n"
    "        return 0\n"
    "    return compute_{other}(Value=total)\n"
)

# Generated C++ header (`{index}`) and source.
CPP_HEADER_TEMPLATE: str = (
    "#ifndef WIDGET_{index}_HPP\n#define WIDGET_{index}_HPP\n\n"
    "class Widget{index} {{\npublic:\n  int compute(int *data,int size);\n  int value_ = 0;\n}};\n\n#endif\n"
)
CPP_SOURCE_TEMPLATE: str = (
    '#include "widget_{index}.hpp"\n\n'
    "int Widget{index}::compute(int *data,int size)\n{{\n  int total=0;   \n"
    "  for(int k=0;k<size;k++){{ total+=data[k]; }}\n  return total;\n}}\n"
)

# Generated TypeScript file.
TYPESCRIPT_TEMPLATE: str = (
    "var total_{index} = 0;   \n"
    "export function compute_{index}(Value: number): number {{\n"
    "  if (Value == null) {{ return 0 }}\n"
    "  return Value*2;\n"
    "}}\n"
)


@dataclass(frozen=True, slots=True)
class Workload:
    """
        One benchmark workload.
        (dataclass)

        Attributes
        ----------
        name : str
            Name in the baseline and on the command line.
        language : str
            Language of the generated project ("c", "python", "cpp", "typescript").
        files : int
            Size of the generated project (its generator decides what one unit is).
        fix : bool
            Whether the run is `--fix` (else a check).
        unsafe : bool
            Whether the unsafe fixes are applied too.
        parallel : int
            Worker count (1: one process, 0: `-p auto`).
        warm : bool
            Whether the timed check is the second of two with the result cache (plan 36, POLISH-01): the first run
            fills the cache, untimed; the timed one must serve every file from it.
        report : str | None
            Format of a report the run writes to a file through the command line (`--report <format>:<file>`), or
            None for a run of `check_project` without report.
        memory_mb : int | None
            Peak memory budget of one run in MiB, the largest process (plan 38, MEM-09), or None for the baseline peak
            times `MEMORY_TOLERANCE` only.
        format : str | None
            `jccs format` workload (plan 34, EDIT-03): "dirty" times a cold `format --diff` of the generated project,
            "clean" formats it first, warms the result cache, then times `format --check`; None for a check or a fix.
    """

    name: str
    language: str
    files: int
    fix: bool = False
    unsafe: bool = False
    parallel: int = 1
    warm: bool = False
    report: str | None = None
    memory_mb: int | None = None
    format: str | None = None


# The workloads, in run order.
WORKLOADS: tuple[Workload, ...] = (
    Workload("c-check-20", "c", 20),
    Workload("c-check-400", "c", 400),
    Workload("c-check-400-p4", "c", 400, parallel=4),
    Workload("mixed-check-400-warm", "mixed", 400, warm=True),
    Workload("mixed-check-400-warm-p4", "mixed", 400, parallel=4, warm=True),
    Workload("c-fix-200", "c", 200, fix=True),
    Workload("c-fix-100-unsafe", "c", 100, fix=True, unsafe=True),
    Workload("python-check-100", "python", 100),
    Workload("python-fix-50-unsafe", "python", 50, fix=True, unsafe=True),
    Workload("cpp-check-60", "cpp", 60),
    Workload("cpp-fix-30-unsafe", "cpp", 30, fix=True, unsafe=True),
    Workload("typescript-check-60", "typescript", 60),
    Workload("typescript-fix-30-unsafe", "typescript", 30, fix=True, unsafe=True),
    # Plan 38 (MEM-09): a large project (redis-like), its JSON report, its parallel run, the fix of one large file and
    # one file of 1 MB, with their memory budgets (MiB: the 256 MiB of units a check keeps plus the base; 1 GB for
    # `-p auto`).
    Workload("c-large-check-120", "large", 120, memory_mb=640),
    Workload("c-large-check-120-json", "large", 120, report="json", memory_mb=640),
    Workload("c-large-check-120-pauto", "large", 120, parallel=0, memory_mb=1024),
    Workload("c-large-fix-1", "large", 1, fix=True, memory_mb=500),
    Workload("c-huge-check-1", "huge", 1, memory_mb=256),
    # `jccs format` (plan 34, EDIT-03): a project with layout findings everywhere, and the same project once formatted,
    # which must cost one warm check of the layout rules.
    Workload("c-format-400", "c", 400, format="dirty"),
    Workload("c-format-400-clean", "c", 400, format="clean"),
)

# Addon that checks each language besides C (a workload whose addon is missing is skipped).
ADDON_MODULES: dict[str, str] = {"python": "jccs_python", "cpp": "jccs_cpp", "typescript": "jccs_typescript", "mixed": "jccs_python"}


# Project configuration of a generated project of an addon language (the addon is enabled and its language checked).
ADDON_CONFIG: str = "[jccs]\nversion = 3\nlanguages = {language}\n\n[addons]\nenable = {language}\n"


def _git_init(root: Path, language: str) -> None:
    """
        Make a directory a git repository (the project root of a check) whose `.JCCS/jccs.ini` enables the addon of a
        language and checks that language only.

        Parameters
        ----------
        root : Path
            The directory.
        language : str
            The addon language.

        Returns
        ----------
        None
            Nothing.
    """
    (root / ".JCCS").mkdir()
    (root / ".JCCS" / "jccs.ini").write_text(ADDON_CONFIG.format(language=language), encoding="utf-8")
    subprocess.run(["git", "init", "-q", str(root)], check=True)


def generate_python(root: Path, count: int) -> None:
    """
        Python project: `count` modules of a package, each calling the next one with a keyword argument that PEP 8
        names wrongly (N803), with layout findings and an unused import.

        Parameters
        ----------
        root : Path
            Empty directory.
        count : int
            Number of modules.

        Returns
        ----------
        None
            Nothing.
    """
    package: Path = root / "pkg"
    package.mkdir(parents=True)
    (package / "__init__.py").write_text('"""Package of the benchmark."""\n', encoding="utf-8")
    for index in range(count):
        (package / f"mod_{index}.py").write_text(PYTHON_TEMPLATE.format(index=index, other=(index + 1) % count), encoding="utf-8")
    _git_init(root, "python")


def generate_cpp(root: Path, count: int) -> None:
    """
        C++ project: `count` classes, a header and a source each, with layout findings.

        Parameters
        ----------
        root : Path
            Empty directory.
        count : int
            Number of classes.

        Returns
        ----------
        None
            Nothing.
    """
    (root / "src").mkdir(parents=True)
    for index in range(count):
        (root / "src" / f"widget_{index}.hpp").write_text(CPP_HEADER_TEMPLATE.format(index=index), encoding="utf-8")
        (root / "src" / f"widget_{index}.cpp").write_text(CPP_SOURCE_TEMPLATE.format(index=index), encoding="utf-8")
    _git_init(root, "cpp")


def generate_typescript(root: Path, count: int) -> None:
    """
        TypeScript project: `count` modules with layout and equality findings.

        Parameters
        ----------
        root : Path
            Empty directory.
        count : int
            Number of modules.

        Returns
        ----------
        None
            Nothing.
    """
    (root / "src").mkdir(parents=True)
    for index in range(count):
        (root / "src" / f"module_{index}.ts").write_text(TYPESCRIPT_TEMPLATE.format(index=index), encoding="utf-8")
    _git_init(root, "typescript")


def generate_mixed(root: Path, count: int) -> None:
    """
        Mixed project: the C project of `generate_project` with `count` C files, and a Python package of `count / 8`
        modules, the python addon enabled and both languages checked (the warm workloads, plan 36 POLISH-01).

        Parameters
        ----------
        root : Path
            Empty directory.
        count : int
            Number of C files.

        Returns
        ----------
        None
            Nothing.
    """
    generate_project(root, count)
    package: Path = root / "pkg"
    package.mkdir()
    (package / "__init__.py").write_text('"""Package of the benchmark."""\n', encoding="utf-8")
    modules: int = max(1, count // 8)
    for index in range(modules):
        (package / f"mod_{index}.py").write_text(PYTHON_TEMPLATE.format(index=index, other=(index + 1) % modules), encoding="utf-8")
    (root / ".JCCS").mkdir(exist_ok=True)
    (root / ".JCCS" / "jccs.ini").write_text(MIXED_CONFIG, encoding="utf-8")


# Project configuration of the mixed project: C and Python checked, the python addon enabled.
MIXED_CONFIG: str = "[jccs]\nversion = 3\nlanguages = c, python\n\n[addons]\nenable = python\n"

def _large_file(index: int, functions: int) -> str:
    """
        One file of the large C project: `functions` functions with layout findings that call each other.

        Parameters
        ----------
        index : int
            Number of the file.
        functions : int
            Number of functions.

        Returns
        ----------
        str
            The content.
    """
    parts: list[str] = [GENERATED_HEADER.format(what=f"large {index}"), "\n#include \"large.h\"\n"]
    for number in range(functions):
        parts.append(
            f"\nstatic int step_{index}_{number}(int *data, int size)\n{{\n    int total = 0;   \n\n"
            f"    for(int k = 0; k < size; k++){{\n        total += data[k] * {number};\n    }}\n"
            f"    if (total > {number}) return total - {number};\n    return total;\n}}\n"
        )
    parts.append(f"\nint large_{index}(int *data, int size)\n{{\n    return step_{index}_0(data, size);\n}}\n")
    return "".join(parts)


def generate_large(root: Path, count: int) -> None:
    """
        Large C project (plan 38, MEM-09): `count` files of `LARGE_FILE_FUNCTIONS` functions each (about 30 KB) and a
        header that declares their entry points.

        Parameters
        ----------
        root : Path
            Empty directory.
        count : int
            Number of C files.

        Returns
        ----------
        None
            Nothing.
    """
    (root / "include").mkdir(parents=True)
    (root / "src").mkdir()
    declarations: str = "\n".join(f"int large_{index}(int *data, int size);" for index in range(count))
    (root / "include" / "large.h").write_text(GENERATED_HEADER.format(what="large") + "\n#ifndef LARGE_H\n#define LARGE_H\n\n" + declarations
                                              + "\n\n#endif\n", encoding="utf-8")
    for index in range(count):
        (root / "src" / f"large_{index}.c").write_text(_large_file(index, LARGE_FILE_FUNCTIONS), encoding="utf-8")
    subprocess.run(["git", "init", "-q", str(root)], check=True)


def generate_huge(root: Path, count: int) -> None:
    """
        One C file of about 1 MB per `count` (plan 38, MEM-09: a single large target).

        Parameters
        ----------
        root : Path
            Empty directory.
        count : int
            Number of files.

        Returns
        ----------
        None
            Nothing.
    """
    (root / "include").mkdir(parents=True)
    (root / "src").mkdir()
    (root / "include" / "large.h").write_text(GENERATED_HEADER.format(what="large") + "\n#ifndef LARGE_H\n#define LARGE_H\n\n#endif\n", encoding="utf-8")
    for index in range(count):
        (root / "src" / f"huge_{index}.c").write_text(_large_file(index, LARGE_FILE_FUNCTIONS * 35), encoding="utf-8")
    (root / ".JCCS").mkdir()
    (root / ".JCCS" / "jccs.ini").write_text(HUGE_CONFIG, encoding="utf-8")
    subprocess.run(["git", "init", "-q", str(root)], check=True)


# Project configuration of the huge file: `max_file_size` lets a file of 1 MB be checked.
HUGE_CONFIG: str = "[jccs]\nversion = 7\nmax_file_size = 4194304\n"

# Generator of each language.
GENERATORS: dict[str, Callable[[Path, int], None]] = {
    "c": generate_project,
    "python": generate_python,
    "cpp": generate_cpp,
    "typescript": generate_typescript,
    "mixed": generate_mixed,
    "large": generate_large,
    "huge": generate_huge,
}


def available(workload: Workload) -> bool:
    """
        Whether the addon of the language of a workload is installed (C always is).

        Parameters
        ----------
        workload : Workload
            The workload.

        Returns
        ----------
        bool
            True when it can run.
    """
    module: str | None = ADDON_MODULES.get(workload.language)
    if module is None:
        return True
    try:
        __import__(module)
    except ImportError:
        return False
    return True


def run_once(workload: Workload, root: Path) -> tuple[float, str, dict[str, Any]]:
    """
        One run of a workload on its generated project: cold, or the second of two with the cache (`warm`); a
        report workload runs the command line and digests its report.

        Parameters
        ----------
        workload : Workload
            The workload.
        root : Path
            The generated project.

        Returns
        ----------
        tuple[float, str, dict[str, Any]]
            Seconds (the fix engine only for a fix workload), the digest and the counts.
    """
    parallel: int | None = workload.parallel or None
    if workload.format is not None:
        return run_format(workload, root)
    if workload.fix:
        result: dict[str, Any] = run_fix(root, workload.unsafe, parallel)
        counts: dict[str, Any] = {key: result[key] for key in ("passes", "converged", "applied", "rejected", "left")}
        return float(result["fix_seconds"]), str(result["digest"]), counts
    if workload.report is not None:
        target: Path = root.parent / f"report.{workload.report}"
        argv: list[str] = ["check", "--ci", "--no-cache", "--no-log", "-s", "-p", str(workload.parallel or "auto"), "--report", f"{workload.report}:{target}"]
        with open(os.devnull, "w", encoding="utf-8") as sink:
            started: float = time.perf_counter()
            jccs_main(argv, Services(io.StringIO(), sink, sink, {}, root))
            elapsed: float = time.perf_counter() - started
        # The report names the generated project, whose temporary path changes from one bench run to the next, and the
        # version of JCCS, which changes at each release (3.10.0: the 3.9.1 baseline failed on 3.9.2).
        content: bytes = target.read_bytes().replace(str(root).encode("utf-8"), b"<root>")
        content = content.replace(f'"version": "{PROGRAM_VERSION}"'.encode("utf-8"), b'"version": "<version>"')
        return elapsed, hashlib.sha256(content).hexdigest()[:16], {"report_bytes": len(content)}
    options: CheckOptions = CheckOptions(use_cache=workload.warm, create_project_directory=False, parallel=parallel)
    if workload.warm:
        check_project(root, options)
    started = time.perf_counter()
    report: CheckReport = check_project(root, options)
    elapsed = time.perf_counter() - started
    counts = {"files": len(report.result.files_analyzed), "diagnostics": len(report.result.diagnostics)}
    if workload.warm:
        counts["cache_hits"] = report.cache.hits
    return elapsed, diagnostics_digest(report), counts


def run_format(workload: Workload, root: Path) -> tuple[float, str, dict[str, Any]]:
    """
        One run of a `format` workload through the command line (plan 34, EDIT-03): a cold `format --diff`, or, for a
        clean project, `format` in place, a `format --check` that fills the result cache, then the timed
        `format --check`.

        Parameters
        ----------
        workload : Workload
            The workload.
        root : Path
            The generated project.

        Returns
        ----------
        tuple[float, str, dict[str, Any]]
            Seconds of the timed run, the digest of its output and its exit code.
    """
    parallel: str = str(workload.parallel or "auto")

    def run(argv: list[str]) -> tuple[int, str]:
        output: io.StringIO = io.StringIO()
        with open(os.devnull, "w", encoding="utf-8") as sink:
            code: int = jccs_main(["format", "-p", parallel, *argv], Services(io.StringIO(), output, sink, {}, root))
        return code, output.getvalue()
    if workload.format == "clean":
        run([])
        run(["--check"])
        started: float = time.perf_counter()
        code, text = run(["--check"])
    else:
        started = time.perf_counter()
        code, text = run(["--diff", "--no-cache"])
    elapsed: float = time.perf_counter() - started
    content: bytes = text.replace(str(root), "<root>").encode("utf-8", "surrogateescape")
    return elapsed, hashlib.sha256(content).hexdigest()[:16], {"exit_code": code, "diff_lines": text.count("\n")}


def peak_mb() -> int:
    """
        Peak resident memory of this process or of its largest child, in MiB (`ru_maxrss` is in KiB on Linux).

        Returns
        ----------
        int
            The peak.
    """
    return max(resource.getrusage(resource.RUSAGE_SELF).ru_maxrss, resource.getrusage(resource.RUSAGE_CHILDREN).ru_maxrss) // 1024


def _child(workload: Workload, root: Path, results: Any) -> None:
    """
        Body of the child process of one run: run the workload, then send its result and peak memory.

        Parameters
        ----------
        workload : Workload
            The workload.
        root : Path
            The generated project.
        results : Any
            Queue the result is put on.

        Returns
        ----------
        None
            Nothing.
    """
    try:
        elapsed, digest, counts = run_once(workload, root)
        results.put((elapsed, digest, counts, peak_mb(), None))
    except BaseException as error:  # noqa: BLE001 - reported by the parent
        results.put((0.0, "", {}, peak_mb(), f"{type(error).__name__}: {error}"))


def run_isolated(workload: Workload, root: Path) -> tuple[float, str, dict[str, Any], int]:
    """
        One run of a workload in a fresh child process (`spawn`), so that its peak memory is its own and not the one of
        the harness or of the previous workloads (plan 38, MEM-09).

        Parameters
        ----------
        workload : Workload
            The workload.
        root : Path
            The generated project.

        Returns
        ----------
        tuple[float, str, dict[str, Any], int]
            Seconds, digest, counts and peak memory in MiB.

        Raises
        ----------
        SystemExit
            The run failed in the child.
    """
    context: Any = multiprocessing.get_context("spawn")
    results: Any = context.Queue()
    process: Any = context.Process(target=_child, args=(workload, root, results))
    process.start()
    elapsed, digest, counts, peak, error = results.get()
    process.join()
    if error is not None:
        raise SystemExit(f"bench: {workload.name} failed: {error}")
    return elapsed, digest, counts, peak


def measure(workload: Workload, repeat: int) -> dict[str, Any]:
    """
        Generate the project of a workload in a temporary directory and run it `repeat` times, each in its own child
        process.

        Parameters
        ----------
        workload : Workload
            The workload.
        repeat : int
            Number of runs.

        Returns
        ----------
        dict[str, Any]
            `median_s`, `runs_s`, `digest`, `peak_mb` (the largest of the runs) and the counts of the last run.
    """
    directory: Path = Path(tempfile.mkdtemp(prefix=f"jccs-bench-{workload.name}-"))
    try:
        times: list[float] = []
        digests: set[str] = set()
        peaks: list[int] = []
        counts: dict[str, Any] = {}
        for _ in range(max(1, repeat)):
            root: Path = directory / "project"
            if root.exists():
                shutil.rmtree(root)
            root.mkdir()
            GENERATORS[workload.language](root, workload.files)
            elapsed, digest, counts, peak = run_isolated(workload, root)
            times.append(elapsed)
            digests.add(digest)
            peaks.append(peak)
        return {"median_s": round(statistics.median(times), 3), "runs_s": [round(value, 3) for value in times], "peak_mb": max(peaks),
                "digest": digests.pop() if len(digests) == 1 else "unstable:" + ",".join(sorted(digests)), **counts}
    finally:
        shutil.rmtree(directory, ignore_errors=True)


def compare(name: str, result: dict[str, Any], baseline: dict[str, Any] | None, tolerance: float) -> tuple[str, str]:
    """
        Verdict of one workload against its baseline.

        Parameters
        ----------
        name : str
            Workload name.
        result : dict[str, Any]
            Its measure.
        baseline : dict[str, Any] | None
            Its baseline entry, or None.
        tolerance : float
            Factor above the baseline median that fails.

        Returns
        ----------
        tuple[str, str]
            ("PASS" | "FAIL" | "NEW", explanation).
    """
    if str(result["digest"]).startswith("unstable:"):
        return "FAIL", f"{name}: two runs gave different results ({result['digest']})"
    if "cache_hits" in result and result["cache_hits"] != result["files"]:
        return "FAIL", f"{name}: the warm run served {result['cache_hits']} of {result['files']} files from the cache"
    if baseline is None:
        return "NEW", f"{name}: no baseline (run with --update)"
    if result["digest"] != baseline.get("digest"):
        return "FAIL", f"{name}: result changed (digest {baseline.get('digest')} -> {result['digest']})"
    limit: float = float(baseline["median_s"]) * tolerance
    ratio: float = result["median_s"] / float(baseline["median_s"]) if float(baseline["median_s"]) > 0 else 1.0
    if result["median_s"] > limit:
        return "FAIL", f"{name}: slower, {result['median_s']:.3f} s against {baseline['median_s']:.3f} s (x{ratio:.2f}, limit x{tolerance:.2f})"
    memory: str | None = memory_problem(name, result, baseline)
    if memory is not None:
        return "FAIL", memory
    return "PASS", f"{name}: {result['median_s']:.3f} s against {baseline['median_s']:.3f} s (x{ratio:.2f}), {result.get('peak_mb', '?')} MiB"


def memory_problem(name: str, result: dict[str, Any], baseline: dict[str, Any] | None) -> str | None:
    """
        Why the peak memory of a workload fails (plan 38, MEM-09): above its budget (`Workload.memory_mb`), or above
        its baseline peak times `MEMORY_TOLERANCE`.

        Parameters
        ----------
        name : str
            Workload name.
        result : dict[str, Any]
            Its measure (`peak_mb`).
        baseline : dict[str, Any] | None
            Its baseline entry, or None.

        Returns
        ----------
        str | None
            The reason, or None when the peak is within its limits.
    """
    peak: int | None = result.get("peak_mb")
    if peak is None:
        return None
    budget: int | None = next((workload.memory_mb for workload in WORKLOADS if workload.name == name), None)
    if budget is not None and peak > budget:
        return f"{name}: {peak} MiB, above its budget of {budget} MiB"
    reference: int | None = baseline.get("peak_mb") if baseline is not None else None
    if reference is not None and peak > reference * MEMORY_TOLERANCE:
        return f"{name}: {peak} MiB against {reference} MiB (limit x{MEMORY_TOLERANCE:.2f})"
    return None


def read_baseline(path: Path) -> dict[str, Any]:
    """
        Read the baseline file (empty when it does not exist).

        Parameters
        ----------
        path : Path
            The file.

        Returns
        ----------
        dict[str, Any]
            The baseline.

        Raises
        ----------
        SystemExit
            The file has another layout version.
    """
    if not path.is_file():
        return {"version": BASELINE_VERSION, "workloads": {}}
    data: dict[str, Any] = json.loads(path.read_text(encoding="utf-8"))
    if data.get("version") != BASELINE_VERSION:
        raise SystemExit(f"bench: {path} has version {data.get('version')}, expected {BASELINE_VERSION}: run with --update")
    return data


def main(argv: Sequence[str] | None = None) -> int:
    """
        Parse the arguments, run the workloads, compare them with the baseline or write it.

        Parameters
        ----------
        argv : Sequence[str] | None
            Arguments (default: the command line).

        Returns
        ----------
        int
            0 when every workload passes (or after --update), 1 when one fails.
    """
    parser: argparse.ArgumentParser = argparse.ArgumentParser(description="Run the JCCS benchmark workloads and compare them with the baseline.")
    parser.add_argument("--only", nargs="+", default=None, metavar="NAME", help="run these workloads only")
    parser.add_argument("--repeat", type=int, default=DEFAULT_REPEAT, help="runs of each workload (the median is compared)")
    parser.add_argument("--tolerance", type=float, default=DEFAULT_TOLERANCE, help="factor above the baseline median that fails")
    parser.add_argument("--update", action="store_true", help="write the results as the new baseline")
    parser.add_argument("--baseline", type=Path, default=BASELINE_PATH, help="baseline file")
    parser.add_argument("--json", action="store_true", help="print the results as JSON")
    parser.add_argument("--list", action="store_true", help="list the workloads and exit")
    arguments: argparse.Namespace = parser.parse_args(argv)
    if arguments.list:
        for workload in WORKLOADS:
            print(f"{workload.name}: {workload.language}, {workload.files} unit(s), {('format ' + workload.format) if workload.format else 'fix' if workload.fix else 'check'}"
                  f"{' --unsafe-fixes' if workload.unsafe else ''}, -p {workload.parallel}{', warm cache' if workload.warm else ''}")
        return 0
    known: dict[str, Workload] = {workload.name: workload for workload in WORKLOADS}
    unknown: list[str] = [name for name in arguments.only or () if name not in known]
    if unknown:
        parser.error(f"unknown workload(s): {', '.join(unknown)} (see --list)")
    chosen: list[Workload] = [known[name] for name in arguments.only] if arguments.only else list(WORKLOADS)
    baseline: dict[str, Any] = read_baseline(arguments.baseline)
    results: dict[str, dict[str, Any]] = {}
    failed: bool = False
    for workload in chosen:
        if not available(workload):
            print(f"SKIP {workload.name}: the {workload.language} addon is not installed", flush=True)
            continue
        results[workload.name] = measure(workload, arguments.repeat)
        if not arguments.update:
            verdict, text = compare(workload.name, results[workload.name], baseline["workloads"].get(workload.name), arguments.tolerance)
            failed = failed or verdict == "FAIL"
            print(f"{verdict} {text}", flush=True)
        else:
            print(f"DONE {workload.name}: {results[workload.name]['median_s']:.3f} s, {results[workload.name]['peak_mb']} MiB, digest "
                  f"{results[workload.name]['digest']}", flush=True)
    if arguments.json:
        print(json.dumps(results, sort_keys=True, indent=1))
    if arguments.update:
        workloads: dict[str, Any] = dict(baseline["workloads"])
        workloads.update({name: {key: value for key, value in result.items() if key != "runs_s"} for name, result in results.items()})
        document: dict[str, Any] = {"version": BASELINE_VERSION, "python": sys.version.split()[0], "repeat": arguments.repeat, "workloads": workloads}
        arguments.baseline.parent.mkdir(parents=True, exist_ok=True)
        arguments.baseline.write_text(json.dumps(document, sort_keys=True, indent=1) + "\n", encoding="utf-8")
        print(f"bench: baseline written to {arguments.baseline}")
        return 0
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
