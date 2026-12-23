"""
    Field gate (plan 37, HARDEN-49): run `jccs check --fix` on the pinned real-world projects of `make corpus` and check
    what the corpus does not: the fixed code still compiles (`gcc -fsyntax-only`, `g++ -fsyntax-only`, `py_compile`),
    safe fixes leave the assembly of the C files unchanged, `--fix --changed-lines` edits only the changed lines, and
    the peak memory of a check stays under a limit (`systemd-run -p MemoryMax=` when available, else the measured peak).

    Run by hand before each release, next to `make corpus` (same clones): `make field`.
"""
import argparse
import difflib
import resource
import shutil
import subprocess
import sys
import tempfile
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from corpus import CLONE_FOLDER, PROJECTS_PATH, Project, checkout, read_projects  # noqa: E402


# Repository root.
ROOT: Path = Path(__file__).resolve().parents[1]

# Launcher of the current code.
JCCS: Path = ROOT / "bin" / "jccs"

# Flags of every `jccs` run of the gate: no state is written outside the scratch copy.
QUIET: tuple[str, ...] = ("--no-history", "--no-log", "--no-cache", "--no-color", "--super-silent")

# Seconds after which one `jccs` run of the gate fails.
RUN_TIMEOUT: int = 1800

# GNU time, which gives the peak resident memory of the run (`%M`, in KiB) on stderr after `PEAK_MARKER`.
TIME_COMMAND: str = "/usr/bin/time"

# Marker of the peak memory line of TIME_COMMAND.
PEAK_MARKER: str = "JCCS_FIELD_PEAK_KIB="

# Default peak memory of one check, in MiB (`--max-memory`; plan 38 lowers it to 1024 in 3.9.2).
DEFAULT_MEMORY_MIB: int = 2048

# Compilers of each language: the command that checks one file, given its include folders.
COMPILERS: dict[str, Callable[[Path, Sequence[Path]], list[str]]] = {
    "c": lambda path, includes: ["gcc", "-fsyntax-only", "-w", *(f"-I{folder}" for folder in includes), str(path)],
    "cpp": lambda path, includes: ["g++", "-std=c++20", "-fsyntax-only", "-w", *(f"-I{folder}" for folder in includes), str(path)],
    "python": lambda path, includes: [sys.executable, "-m", "py_compile", str(path)],
}

# Suffixes of the files each compiler checks.
SOURCE_SUFFIXES: dict[str, tuple[str, ...]] = {"c": (".c",), "cpp": (".cc", ".cpp"), "python": (".py",)}

# Lines around the changed line that `--fix --changed-lines` may edit (the finding of a blank line spans its block).
CHANGED_LINES_MARGIN: int = 3

# Projects whose C files must keep the same assembly after the safe fixes (whitespace and layout only).
ASSEMBLY_PROJECTS: frozenset[str] = frozenset({"kilo", "lua"})


@dataclass(frozen=True, slots=True)
class Verdict:
    """
        Result of one check of the gate.
        (dataclass)

        Attributes
        ----------
        project : str
            Project name.
        check : str
            What was checked (`compile`, `assembly`, `changed-lines`, `memory`).
        passed : bool
            Whether it passed.
        detail : str
            What was measured or what went wrong.
    """

    project: str
    check: str
    passed: bool
    detail: str


def run_jccs(arguments: Sequence[str], cwd: Path, memory_mib: int | None = None) -> subprocess.CompletedProcess[str]:
    """
        Run the current `jccs`, under `systemd-run --user --scope -p MemoryMax=` when a limit is given and the command
        exists (the run is then killed past the limit instead of slowing the machine).

        Parameters
        ----------
        arguments : Sequence[str]
            Arguments after `jccs`.
        cwd : Path
            Working folder.
        memory_mib : int | None
            Memory limit in MiB, or None.

        Returns
        ----------
        subprocess.CompletedProcess[str]
            The finished process.
    """
    command: list[str] = [str(JCCS), *arguments]
    if memory_mib is not None and Path(TIME_COMMAND).exists():
        command = [TIME_COMMAND, "-f", f"{PEAK_MARKER}%M", *command]
    if memory_mib is not None and shutil.which("systemd-run") is not None:
        command = ["systemd-run", "--user", "--scope", "-q", "-p", f"MemoryMax={memory_mib}M", "-p", "MemorySwapMax=0", *command]
    return subprocess.run(command, cwd=cwd, capture_output=True, text=True, timeout=RUN_TIMEOUT, check=False)


def sources_of(root: Path, language: str) -> list[Path]:
    """
        Source files of a language in a project, sorted (generated and test folders included).

        Parameters
        ----------
        root : Path
            Project root.
        language : str
            Language of the project.

        Returns
        ----------
        list[Path]
            The files.
    """
    return sorted(path for path in root.rglob("*") if path.suffix in SOURCE_SUFFIXES.get(language, ()) and ".git" not in path.parts and ".JCCS" not in path.parts)


def includes_of(root: Path) -> list[Path]:
    """
        Folders of the headers of a project and their parents inside it, for `-I`.

        Parameters
        ----------
        root : Path
            Project root.

        Returns
        ----------
        list[Path]
            The folders.
    """
    folders: set[Path] = {path.parent for suffix in ("*.h", "*.hpp", "*.hh") for path in root.rglob(suffix) if ".git" not in path.parts}
    # Their parents too, up to the root: `#include "fmt/core.h"` needs `include/`, not `include/fmt/`.
    return sorted({parent for folder in folders for parent in (folder, *folder.parents) if parent == root or root in parent.parents})


def compiling(root: Path, language: str) -> set[str]:
    """
        Files of a project that compile (the files that do not compile before the fixes are left out of the gate).

        Parameters
        ----------
        root : Path
            Project root.
        language : str
            Language of the project.

        Returns
        ----------
        set[str]
            Relative paths of the files that compile.
    """
    compiler: Callable[[Path, Sequence[Path]], list[str]] | None = COMPILERS.get(language)
    if compiler is None or shutil.which(compiler(Path("x"), ())[0]) is None:
        return set()
    includes: list[Path] = includes_of(root)
    return {str(path.relative_to(root)) for path in sources_of(root, language)
            if subprocess.run(compiler(path, includes), cwd=root, capture_output=True, check=False).returncode == 0}


def assembly(root: Path, relative: str) -> str | None:
    """
        Assembly of one C file without debug information (None when it does not build).

        Parameters
        ----------
        root : Path
            Project root.
        relative : str
            The file.

        Returns
        ----------
        str | None
            The assembly text.
    """
    process = subprocess.run(["gcc", "-S", "-O1", "-g0", "-w", *(f"-I{folder}" for folder in includes_of(root)), "-o", "-", relative],
                             cwd=root, capture_output=True, text=True, check=False)
    return process.stdout if process.returncode == 0 else None


def fix_safety(project: Project, source: Path, scratch: Path) -> list[Verdict]:
    """
        Fix a copy of a project with the safe fixes and check that every file that compiled still compiles, and for
        `ASSEMBLY_PROJECTS` that each C file keeps its assembly.

        Parameters
        ----------
        project : Project
            The project.
        source : Path
            Its checkout.
        scratch : Path
            Scratch folder.

        Returns
        ----------
        list[Verdict]
            The verdicts.
    """
    root: Path = scratch / f"{project.name}-fix"
    shutil.copytree(source, root, ignore=shutil.ignore_patterns(".git"))
    before: set[str] = compiling(root, project.language)
    assemblies: dict[str, str | None] = {path: assembly(root, path) for path in sorted(before)} if project.name in ASSEMBLY_PROJECTS else {}
    process = run_jccs(["check", "--fix", *QUIET], root)
    if process.returncode not in (0, 84):
        return [Verdict(project.name, "compile", False, f"jccs check --fix exited {process.returncode}: {process.stderr.strip()[-300:]}")]
    after: set[str] = compiling(root, project.language)
    broken: list[str] = sorted(before - after)
    verdicts: list[Verdict] = [Verdict(project.name, "compile", not broken,
                                       f"{len(before)} file(s) compile before and after" if not broken else f"no longer compile: {', '.join(broken[:10])}")]
    if assemblies:
        changed: list[str] = sorted(path for path, text in assemblies.items() if text is not None and assembly(root, path) != text)
        verdicts.append(Verdict(project.name, "assembly", not changed,
                                f"{len(assemblies)} file(s) keep their assembly" if not changed else f"assembly changed: {', '.join(changed[:10])}"))
    return verdicts


def changed_lines(project: Project, source: Path, scratch: Path) -> Verdict:
    """
        `--fix --changed-lines` in a scratch git history: one line of the first source file is changed after a commit,
        and the fix must leave every other line of the project as it was.

        Parameters
        ----------
        project : Project
            The project.
        source : Path
            Its checkout.
        scratch : Path
            Scratch folder.

        Returns
        ----------
        Verdict
            The verdict.
    """
    root: Path = scratch / f"{project.name}-lines"
    shutil.copytree(source, root, ignore=shutil.ignore_patterns(".git"))
    files: list[Path] = sources_of(root, project.language)
    if not files:
        return Verdict(project.name, "changed-lines", True, "no source file")
    for arguments in (["init", "-q"], ["add", "-A"], ["-c", "user.name=field", "-c", "user.email=field@localhost", "commit", "-q", "-m", "base"]):
        subprocess.run(["git", *arguments], cwd=root, check=True, capture_output=True)
    target: Path = files[0]
    lines: list[str] = target.read_text(encoding="utf-8", errors="surrogateescape").splitlines(keepends=True)
    middle: int = len(lines) // 2
    lines.insert(middle, "\n")
    target.write_text("".join(lines), encoding="utf-8", errors="surrogateescape")
    edited: str = target.read_text(encoding="utf-8", errors="surrogateescape")
    process = run_jccs(["check", "--fix", "--changed-lines", "HEAD", *QUIET], root)
    if process.returncode not in (0, 84):
        return Verdict(project.name, "changed-lines", False, f"jccs exited {process.returncode}: {process.stderr.strip()[-300:]}")
    others: str = subprocess.run(["git", "diff", "--name-only", "--", ".", f":!{target.relative_to(root)}"], cwd=root, capture_output=True, text=True, check=True).stdout
    fixed: list[str] = target.read_text(encoding="utf-8", errors="surrogateescape").splitlines()
    original: list[str] = edited.splitlines()
    # Lines of the edited file that the fix changed, by a line diff (a removed line moves the ones below it).
    far: list[int] = [number + 1 for tag, first, last, _, _ in difflib.SequenceMatcher(None, original, fixed, autojunk=False).get_opcodes() if tag != "equal"
                      for number in range(first, max(last, first + 1)) if abs(number - middle) > CHANGED_LINES_MARGIN]
    passed: bool = not others.strip() and not far
    return Verdict(project.name, "changed-lines", passed,
                   "only the changed lines were fixed" if passed else f"other files: {others.split()[:5]}, other lines of {target.name}: {far[:10]}")


def memory(project: Project, source: Path, limit_mib: int) -> Verdict:
    """
        Peak memory of a cold check of a project: the run is limited to `limit_mib` MiB with `systemd-run` when it
        exists, and its peak measured by GNU time (else the largest child of this process) must stay under the limit.

        Parameters
        ----------
        project : Project
            The project.
        source : Path
            A copy of its checkout (the check writes `.JCCS/status`).
        limit_mib : int
            Limit in MiB.

        Returns
        ----------
        Verdict
            The verdict.
    """
    process = run_jccs(["check", *QUIET, "-p", "1"], source, limit_mib)
    peaks: list[int] = [int(line[len(PEAK_MARKER):]) for line in process.stderr.splitlines() if line.startswith(PEAK_MARKER) and line[len(PEAK_MARKER):].isdigit()]
    if not peaks:
        peaks = [resource.getrusage(resource.RUSAGE_CHILDREN).ru_maxrss]
    measured: str = f"peak {peaks[-1] // 1024} MiB"
    passed: bool = process.returncode in (0, 84) and peaks[-1] // 1024 <= limit_mib
    return Verdict(project.name, "memory", passed, f"{measured} (limit {limit_mib} MiB, exit {process.returncode})")


def main(argv: Sequence[str] | None = None) -> int:
    """
        Run the field gate on the corpus projects.

        Parameters
        ----------
        argv : Sequence[str] | None
            Arguments (None: the process arguments).

        Returns
        ----------
        int
            0 when every check passes, 1 otherwise.
    """
    parser: argparse.ArgumentParser = argparse.ArgumentParser(description="Fix the pinned real-world projects and check that they still compile.")
    parser.add_argument("--only", nargs="+", default=None, metavar="NAME", help="check these projects only")
    parser.add_argument("--clones", type=Path, default=Path(tempfile.gettempdir()) / CLONE_FOLDER, help="folder of the clones (shared with make corpus)")
    parser.add_argument("--max-memory", type=int, default=DEFAULT_MEMORY_MIB, metavar="MIB", help="peak memory of one check, in MiB")
    arguments: argparse.Namespace = parser.parse_args(argv)
    projects: list[Project] = read_projects(PROJECTS_PATH)
    known: dict[str, Project] = {project.name: project for project in projects}
    unknown: list[str] = [name for name in arguments.only or () if name not in known]
    if unknown:
        raise SystemExit(f"field: unknown project(s): {', '.join(unknown)}")
    chosen: list[Project] = [known[name] for name in arguments.only] if arguments.only else projects
    arguments.clones.mkdir(parents=True, exist_ok=True)
    failed: bool = False
    with tempfile.TemporaryDirectory(prefix="jccs-field-") as directory:
        scratch: Path = Path(directory)
        for project in chosen:
            try:
                source: Path = checkout(project, arguments.clones)
            except subprocess.CalledProcessError as error:
                print(f"FAIL {project.name}: cannot fetch {project.repository} {project.commit}: {error.stderr.decode(errors='replace').strip()}", flush=True)
                failed = True
                continue
            measured: Path = scratch / f"{project.name}-memory"
            shutil.copytree(source, measured, ignore=shutil.ignore_patterns(".git"))
            verdicts: list[Verdict] = [memory(project, measured, arguments.max_memory), *fix_safety(project, source, scratch), changed_lines(project, source, scratch)]
            for verdict in verdicts:
                failed = failed or not verdict.passed
                print(f"{'PASS' if verdict.passed else 'FAIL'} {verdict.project} {verdict.check}: {verdict.detail}", flush=True)
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
