"""
    Real-world corpus gate (plan 36, POLISH-09): check pinned open-source projects with the current code and compare
    the result with `tests/corpus/baseline.json`. A crash, a new parse error, a run 1.5 times slower or a peak memory
    1.25 times higher than the baseline (each project runs in its own process, plan 38 MEM-09) fails; a changed digest
    is listed rule by rule for review, and so is a changed digest of `jccs format --diff` (plan 34, EDIT-04). Only
    digests, counts, timings and peaks are stored.

    Run by hand before each release (network needed for the first clone): `make corpus`, `make corpus-update`.
"""
import argparse
import hashlib
import json
import multiprocessing
import resource
import shutil
import subprocess
import sys
import tempfile
import time
import tomllib
from collections import Counter
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from bench_check import diagnostics_digest  # noqa: E402
from sources.constants import ANALYSIS_ERROR_CODE, INTERNAL_ERROR_CODE, SYNTAX_ERROR_CODE  # noqa: E402
from sources.engine.api import CheckOptions, CheckReport, check_project  # noqa: E402
from sources.fixers.diff import project_diff  # noqa: E402
from sources.subcommands.format.handler import FormatRun, format_report  # noqa: E402


# Repository root.
ROOT: Path = Path(__file__).resolve().parents[1]

# Pinned projects of the corpus.
PROJECTS_PATH: Path = ROOT / "tests" / "corpus" / "projects.toml"

# Committed results of the corpus.
BASELINE_PATH: Path = ROOT / "tests" / "corpus" / "baseline.json"

# Version of the baseline file; another version is refused until `--update`.
BASELINE_VERSION: int = 1

# Factor above the baseline time that fails a project.
DEFAULT_TOLERANCE: float = 1.5

# Factor above the baseline peak memory that fails a project (plan 38, MEM-09).
MEMORY_TOLERANCE: float = 1.25

# Shortest format time compared with the tolerance, in seconds: a format of a fraction of a second varies more than the
# tolerance from one run to the next (plan 34, EDIT-04).
FORMAT_MIN_SECONDS: float = 1.0

# Folder of the clones, under the temporary directory, kept between runs.
CLONE_FOLDER: str = "jccs-corpus"

# Codes of the diagnostics that say a file could not be read as its language.
PARSE_ERROR_CODES: frozenset[str] = frozenset({SYNTAX_ERROR_CODE, ANALYSIS_ERROR_CODE})


@dataclass(frozen=True, slots=True)
class Project:
    """
        One pinned project of the corpus.
        (dataclass)

        Attributes
        ----------
        name : str
            Name in the baseline and on the command line.
        repository : str
            Git URL.
        commit : str
            Pinned commit (40 hexadecimal digits).
        reference : str
            Tag or branch the commit belongs to, for people.
        language : str
            Language checked.
        licence : str
            SPDX licence of the project.
        paths : tuple[str, ...]
            Folders checked out (sparse); empty for the whole project.
        config : str
            Content of its `.JCCS/jccs.ini`.
    """

    name: str
    repository: str
    commit: str
    reference: str
    language: str
    licence: str
    paths: tuple[str, ...]
    config: str


def read_projects(path: Path) -> list[Project]:
    """
        Read the pinned projects.

        Parameters
        ----------
        path : Path
            `projects.toml`.

        Returns
        ----------
        list[Project]
            The projects, in file order.
    """
    data: dict[str, Any] = tomllib.loads(path.read_text(encoding="utf-8"))
    return [Project(item["name"], item["repository"], item["commit"], item["reference"], item["language"], item["licence"],
                    tuple(item.get("paths", ())), item["config"]) for item in data["project"]]


def _git(arguments: Sequence[str], cwd: Path) -> None:
    """
        Run git quietly in a folder.

        Parameters
        ----------
        arguments : Sequence[str]
            Arguments after `git`.
        cwd : Path
            Working folder.

        Returns
        ----------
        None
            Nothing.

        Raises
        ----------
        subprocess.CalledProcessError
            Git failed.
    """
    subprocess.run(["git", *arguments], cwd=cwd, check=True, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)


def checkout(project: Project, folder: Path) -> Path:
    """
        The checkout of a project at its pinned commit: reused when it exists, else a shallow fetch of the commit
        (sparse when the project names paths). Its `.JCCS/jccs.ini` is written every time.

        Parameters
        ----------
        project : Project
            The project.
        folder : Path
            Folder of the clones.

        Returns
        ----------
        Path
            The project root.
    """
    root: Path = folder / f"{project.name}-{project.commit[:12]}"
    if not (root / ".git").is_dir():
        shutil.rmtree(root, ignore_errors=True)
        root.mkdir(parents=True)
        _git(["init", "-q"], root)
        _git(["remote", "add", "origin", project.repository], root)
        if project.paths:
            _git(["sparse-checkout", "set", "--no-cone", *project.paths], root)
        _git(["fetch", "-q", "--depth", "1", "origin", project.commit], root)
        _git(["checkout", "-q", "FETCH_HEAD"], root)
    (root / ".JCCS").mkdir(exist_ok=True)
    (root / ".JCCS" / "jccs.ini").write_text(project.config, encoding="utf-8")
    return root


def measure(project: Project, root: Path) -> dict[str, Any]:
    """
        One cold check of a project (no result cache).

        Parameters
        ----------
        project : Project
            The project.
        root : Path
            Its checkout.

        Returns
        ----------
        dict[str, Any]
            `seconds`, `digest`, `files`, `diagnostics`, `by_rule`, `parse_errors` and `crashes`.
    """
    started: float = time.perf_counter()
    report: CheckReport = check_project(root, CheckOptions(use_cache=False))
    elapsed: float = time.perf_counter() - started
    rules: Counter[str] = Counter(item.rule_id for item in report.result.diagnostics)
    return {
        "seconds": round(elapsed, 3),
        "digest": diagnostics_digest(report),
        "files": len(report.result.files_analyzed),
        "diagnostics": len(report.result.diagnostics),
        "by_rule": dict(sorted(rules.items())),
        "parse_errors": sum(count for rule, count in rules.items() if rule in PARSE_ERROR_CODES),
        "crashes": report.result.internal_errors + rules.get(INTERNAL_ERROR_CODE, 0),
    }


def measure_format(project: Project, root: Path) -> dict[str, Any]:
    """
        One `jccs format --diff` of a project (plan 34, EDIT-04): a cold check, then the layout fixes in memory,
        nothing written.

        Parameters
        ----------
        project : Project
            The project.
        root : Path
            Its checkout.

        Returns
        ----------
        dict[str, Any]
            `format_seconds` (the fixes, after the check), `format_digest` (of the diff), `format_files` (files it
            changes), `format_settled` (fixpoint reached) and `format_again` (files a second format of the result
            would change: none, the format is idempotent).
    """
    report: CheckReport = check_project(root, CheckOptions(use_cache=False))
    started: float = time.perf_counter()
    formatted: FormatRun = format_report(report, False)
    diff: str = project_diff((file.path, file.original, file.fixed) for file in formatted.changed)
    seconds: float = time.perf_counter() - started
    again: FormatRun = format_report(check_project(root, CheckOptions(use_cache=False, contents={root / file.path: file.fixed for file in formatted.changed})), False)
    return {
        "format_seconds": round(seconds, 3),
        "format_again": sorted(file.path for file in again.changed),
        "format_digest": hashlib.sha256(diff.encode("utf-8", "surrogateescape")).hexdigest()[:16],
        "format_files": len(formatted.changed),
        "format_settled": formatted.outcome.converged,
    }


def _child(project: Project, root: Path, results: Any, formatting: bool) -> None:
    """
        Body of the child process of one project: measure it (its check, or its format), then send the result with
        the peak memory of the child.

        Parameters
        ----------
        project : Project
            The project.
        root : Path
            Its checkout.
        results : Any
            Queue the result is put on.
        formatting : bool
            Whether the format is measured (`measure_format`) instead of the check (`measure`).

        Returns
        ----------
        None
            Nothing.
    """
    result: dict[str, Any] = measure_format(project, root) if formatting else measure(project, root)
    peak: int = max(resource.getrusage(resource.RUSAGE_SELF).ru_maxrss, resource.getrusage(resource.RUSAGE_CHILDREN).ru_maxrss) // 1024
    result["format_peak_mb" if formatting else "peak_mb"] = peak
    results.put(result)


def measure_isolated(project: Project, root: Path) -> dict[str, Any]:
    """
        `measure`, then `measure_format`, each in a fresh child process (`spawn`), so that each peak memory recorded is
        the one of that run (plan 38, MEM-09).

        Parameters
        ----------
        project : Project
            The project.
        root : Path
            Its checkout.

        Returns
        ----------
        dict[str, Any]
            The results of `measure` and `measure_format`, plus `peak_mb` and `format_peak_mb`.
    """
    context: Any = multiprocessing.get_context("spawn")
    result: dict[str, Any] = {}
    for formatting in (False, True):
        results: Any = context.Queue()
        process: Any = context.Process(target=_child, args=(project, root, results, formatting))
        process.start()
        result.update(results.get())
        process.join()
    return result


def compare(name: str, result: dict[str, Any], baseline: dict[str, Any] | None, tolerance: float) -> tuple[str, list[str]]:
    """
        Verdict of one project against its baseline.

        Parameters
        ----------
        name : str
            Project name.
        result : dict[str, Any]
            Its measure.
        baseline : dict[str, Any] | None
            Its baseline entry, or None.
        tolerance : float
            Factor above the baseline time that fails.

        Returns
        ----------
        tuple[str, list[str]]
            ("PASS" | "REVIEW" | "FAIL" | "NEW", lines to print).
    """
    if result["crashes"]:
        return "FAIL", [f"{name}: {result['crashes']} crash(es)"]
    if not result.get("format_settled", True):
        return "FAIL", [f"{name}: format did not reach its fixpoint"]
    if result.get("format_again"):
        return "FAIL", [f"{name}: format is not idempotent: a second format changes {', '.join(result['format_again'])}"]
    if baseline is None:
        return "NEW", [f"{name}: no baseline (run with --update)"]
    lines: list[str] = []
    verdict: str = "PASS"
    if result["parse_errors"] > baseline["parse_errors"]:
        verdict = "FAIL"
        lines.append(f"{name}: parse errors {baseline['parse_errors']} -> {result['parse_errors']}")
    if result["seconds"] > baseline["seconds"] * tolerance:
        verdict = "FAIL"
        lines.append(f"{name}: slower, {result['seconds']:.3f} s against {baseline['seconds']:.3f} s (limit x{tolerance:.2f})")
    if baseline.get("peak_mb") is not None and result.get("peak_mb", 0) > baseline["peak_mb"] * MEMORY_TOLERANCE:
        verdict = "FAIL"
        lines.append(f"{name}: more memory, {result['peak_mb']} MiB against {baseline['peak_mb']} MiB (limit x{MEMORY_TOLERANCE:.2f})")
    if baseline.get("format_seconds") is not None and result.get("format_seconds", 0) > max(baseline["format_seconds"], FORMAT_MIN_SECONDS) * tolerance:
        verdict = "FAIL"
        lines.append(f"{name}: format slower, {result['format_seconds']:.3f} s against {baseline['format_seconds']:.3f} s (limit x{tolerance:.2f})")
    if baseline.get("format_peak_mb") is not None and result.get("format_peak_mb", 0) > baseline["format_peak_mb"] * MEMORY_TOLERANCE:
        verdict = "FAIL"
        lines.append(f"{name}: format uses more memory, {result['format_peak_mb']} MiB against {baseline['format_peak_mb']} MiB (limit x{MEMORY_TOLERANCE:.2f})")
    if result["digest"] != baseline["digest"]:
        if verdict == "PASS":
            verdict = "REVIEW"
        lines.append(f"{name}: findings changed (digest {baseline['digest']} -> {result['digest']})")
        before: dict[str, int] = baseline["by_rule"]
        after: dict[str, int] = result["by_rule"]
        for rule in sorted(set(before) | set(after)):
            if before.get(rule, 0) != after.get(rule, 0):
                lines.append(f"    {rule}: {before.get(rule, 0)} -> {after.get(rule, 0)}")
    if baseline.get("format_digest") is not None and result.get("format_digest") != baseline["format_digest"]:
        if verdict == "PASS":
            verdict = "REVIEW"
        lines.append(f"{name}: format changed (digest {baseline['format_digest']} -> {result.get('format_digest')}, "
                     f"{baseline.get('format_files')} -> {result.get('format_files')} files)")
    if not lines:
        lines.append(f"{name}: {result['seconds']:.3f} s against {baseline['seconds']:.3f} s, {result['diagnostics']} findings")
    return verdict, lines


def read_baseline(path: Path) -> dict[str, Any]:
    """
        Read the baseline file, or an empty one.

        Parameters
        ----------
        path : Path
            The baseline file.

        Returns
        ----------
        dict[str, Any]
            `version`, `python` and `projects`.
    """
    if not path.exists():
        return {"version": BASELINE_VERSION, "python": "", "projects": {}}
    data: dict[str, Any] = json.loads(path.read_text(encoding="utf-8"))
    if data.get("version") != BASELINE_VERSION:
        raise SystemExit(f"corpus: {path} has version {data.get('version')}, expected {BASELINE_VERSION}: run with --update")
    return data


def main(argv: Sequence[str] | None = None) -> int:
    """
        Check the corpus and compare it with the baseline, or write the baseline.

        Parameters
        ----------
        argv : Sequence[str] | None
            Arguments (None: the process arguments).

        Returns
        ----------
        int
            0 when no project fails (REVIEW lines do not fail), 1 otherwise.
    """
    parser: argparse.ArgumentParser = argparse.ArgumentParser(description="Check the pinned real-world corpus and compare it with the baseline.")
    parser.add_argument("--only", nargs="+", default=None, metavar="NAME", help="check these projects only")
    parser.add_argument("--tolerance", type=float, default=DEFAULT_TOLERANCE, help="factor above the baseline time that fails")
    parser.add_argument("--update", action="store_true", help="write the results as the new baseline")
    parser.add_argument("--clones", type=Path, default=Path(tempfile.gettempdir()) / CLONE_FOLDER, help="folder of the clones")
    parser.add_argument("--list", action="store_true", help="list the projects and exit")
    arguments: argparse.Namespace = parser.parse_args(argv)
    projects: list[Project] = read_projects(PROJECTS_PATH)
    if arguments.list:
        for project in projects:
            print(f"{project.name}: {project.language}, {project.repository} {project.reference} ({project.licence})")
        return 0
    known: dict[str, Project] = {project.name: project for project in projects}
    unknown: list[str] = [name for name in arguments.only or () if name not in known]
    if unknown:
        raise SystemExit(f"corpus: unknown project(s): {', '.join(unknown)}")
    chosen: list[Project] = [known[name] for name in arguments.only] if arguments.only else projects
    baseline: dict[str, Any] = read_baseline(BASELINE_PATH)
    results: dict[str, dict[str, Any]] = {}
    failed: bool = False
    arguments.clones.mkdir(parents=True, exist_ok=True)
    for project in chosen:
        try:
            root: Path = checkout(project, arguments.clones)
        except subprocess.CalledProcessError as error:
            print(f"FAIL {project.name}: cannot fetch {project.repository} {project.commit}: {error.stderr.decode(errors='replace').strip()}", flush=True)
            failed = True
            continue
        results[project.name] = measure_isolated(project, root)
        if arguments.update:
            print(f"DONE {project.name}: {results[project.name]['seconds']:.3f} s, {results[project.name]['peak_mb']} MiB, {results[project.name]['diagnostics']} findings, digest "
                  f"{results[project.name]['digest']}; format {results[project.name]['format_seconds']:.3f} s, {results[project.name]['format_peak_mb']} MiB, "
                  f"{results[project.name]['format_files']} file(s), digest {results[project.name]['format_digest']}", flush=True)
            continue
        verdict, lines = compare(project.name, results[project.name], baseline["projects"].get(project.name), arguments.tolerance)
        failed = failed or verdict == "FAIL"
        print(f"{verdict} {lines[0]}", flush=True)
        for line in lines[1:]:
            print(line, flush=True)
    if arguments.update:
        entries: dict[str, Any] = dict(baseline["projects"])
        entries.update(results)
        BASELINE_PATH.write_text(json.dumps({"version": BASELINE_VERSION, "python": sys.version.split()[0], "projects": entries}, indent=1, sort_keys=True)
                                 + "\n", encoding="utf-8")
        print(f"corpus: baseline written to {BASELINE_PATH}")
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
