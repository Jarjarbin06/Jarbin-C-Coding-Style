"""
    Performance check of the Python addon (plan 23, section 10.4): frontend analysis speed in lines per second, and the
    import time of the manifest. The `jccs check` targets (100 000 lines, cold and warm cache) need the rules and are
    measured from phase 3 on.

    Usage, from the folder of the addon, in the environment of JCCS:

        PYTHONPATH=. uv run --project ../.. python scripts/bench.py [FILE_OR_FOLDER ...]

    Without arguments it reads the corpus of the tests (`tests/corpus/`).
"""
import subprocess
import sys
import time
from pathlib import Path


# Target of the frontend analysis (tokens, tree, mapping), lines per second on one core (SHOULD).
FRONTEND_TARGET: int = 50_000

# Bound of the manifest import (ADD-07), in seconds (MUST).
MANIFEST_BOUND: float = 0.050

# Number of runs; the best one is reported (the machine noise only slows runs down).
RUNS: int = 5

# Folder of the addon.
ADDON_DIRECTORY: Path = Path(__file__).resolve().parent.parent

# Default corpus.
CORPUS_DIRECTORY: Path = ADDON_DIRECTORY / "tests" / "corpus"

# Code run in a fresh interpreter to time the manifest import (jccs_api is imported first: it is not part of the bound).
MANIFEST_PROBE: str = "import time, jccs_api; start = time.perf_counter(); import jccs_python.addon; print(time.perf_counter() - start)"


def python_files(arguments: list[str]) -> list[Path]:
    """
        Python files given on the command line (files, or folders searched for `*.py`), else the corpus.

        Parameters
        ----------
        arguments : list[str]
            Command-line arguments.

        Returns
        ----------
        list[Path]
            The files, sorted.
    """
    paths: list[Path] = [Path(argument) for argument in arguments] or [CORPUS_DIRECTORY]
    files: list[Path] = []
    for path in paths:
        files.extend(sorted(path.rglob("*.py")) if path.is_dir() else [path])
    return files


def frontend_speed(files: list[Path]) -> tuple[int, float]:
    """
        Lines and best time of `PythonFrontend.analyse` over files.

        Parameters
        ----------
        files : list[Path]
            The files.

        Returns
        ----------
        tuple[int, float]
            Number of lines, and the best time of RUNS runs in seconds.
    """
    from jccs_api.analysis import build_source_file
    from jccs_python.frontend import PythonFrontend

    frontend: PythonFrontend = PythonFrontend()
    sources = [build_source_file(str(path), path.read_bytes(), kind="python:source", language="python") for path in files]
    hints = frontend.hints(sources, {})
    lines: int = sum(len(source.lines) for source in sources)
    best: float = float("inf")
    for _ in range(RUNS):
        start: float = time.perf_counter()
        for source in sources:
            frontend.analyse(source, hints)
        best = min(best, time.perf_counter() - start)
    return lines, best


def standard_library_speed(files: list[Path]) -> float:
    """
        Best time of `tokenize.generate_tokens` and `ast.parse` alone over files: the floor of the frontend on this
        machine, to read the frontend time against.

        Parameters
        ----------
        files : list[Path]
            The files.

        Returns
        ----------
        float
            Seconds.
    """
    import ast
    import io
    import tokenize
    import warnings

    texts: list[str] = [path.read_text(encoding="utf-8", errors="surrogateescape") for path in files]
    best: float = float("inf")
    for _ in range(RUNS):
        start: float = time.perf_counter()
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            for text in texts:
                try:
                    for _token in tokenize.generate_tokens(io.StringIO(text, newline="").readline):
                        pass
                    ast.parse(text)
                except (SyntaxError, tokenize.TokenError, ValueError, UnicodeError):
                    pass
        best = min(best, time.perf_counter() - start)
    return best


def manifest_import() -> float:
    """
        Best import time of the manifest in a fresh interpreter.

        Returns
        ----------
        float
            Seconds.
    """
    times: list[float] = []
    for _ in range(RUNS):
        output: str = subprocess.run([sys.executable, "-c", MANIFEST_PROBE], capture_output=True, text=True, check=True, cwd=ADDON_DIRECTORY).stdout
        times.append(float(output.strip()))
    return min(times)


def main(arguments: list[str]) -> int:
    """
        Print the measures and their targets.

        Parameters
        ----------
        arguments : list[str]
            Files or folders to analyse.

        Returns
        ----------
        int
            0 when the MUST bound holds, 1 otherwise.
    """
    files: list[Path] = python_files(arguments)
    lines, seconds = frontend_speed(files)
    speed: float = lines / seconds if seconds else float("inf")
    print(f"frontend: {len(files)} files, {lines} lines in {seconds:.3f} s: {speed:,.0f} lines/s (target {FRONTEND_TARGET:,}, SHOULD)")
    baseline: float = standard_library_speed(files)
    print(f"baseline: tokenize and ast.parse alone, {lines / baseline:,.0f} lines/s (the frontend takes {seconds / baseline:.1f} times as long)")
    imported: float = manifest_import()
    print(f"manifest import: {imported * 1000:.1f} ms (bound {MANIFEST_BOUND * 1000:.0f} ms, MUST)")
    return 0 if imported < MANIFEST_BOUND else 1


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
