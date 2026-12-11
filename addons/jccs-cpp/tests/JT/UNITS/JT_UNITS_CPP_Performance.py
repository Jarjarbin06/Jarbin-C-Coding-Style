from types import MappingProxyType
from typing import Any

from jarbin_toolkit_jartest import JarTest, Assertion

from jccs_api.analysis import SourceFile
from jccs_cpp.frontend import CppFrontend

from ..helpers import TIMED_RUNS, best_time, corpus, source, suite_exit_code


# Lines of code of the typical project of plan 24 section 13.3 (about 50 files, about 10k LOC, cold).
TYPICAL_LINES: int = 10000

# Budget of the frontend alone on the typical project, in seconds: the plan gives 3 s to the whole cold run, rules
# included; the frontend keeps under half of it so that the rules of phase 2 fit.
TYPICAL_BUDGET: float = 1.5


def _project(lines: int) -> list[SourceFile]:
    """
        A project of copies of the corpus files, in folders of 50 files, of at least some lines.

        Parameters
        ----------
        lines : int
            Lines wanted.

        Returns
        ----------
        list[SourceFile]
            The files.
    """
    contents: list[tuple[str, bytes]] = list(corpus().items())
    files: list[SourceFile] = []
    total: int = 0
    while total < lines:
        name, content = contents[len(files) % len(contents)]
        files.append(source(content, f"module{len(files) // 50}/{len(files)}_{name}"))
        total += content.count(b"\n")
    return files


def JT_typical_project() -> None:
    """
        hints, analyse, facts and link over a typical project (about 10k LOC, cold) stay under the frontend budget
        (best of TIMED_RUNS cold runs: a loaded machine retries, a real slowdown fails every run).

        Returns
        ----------
        None
            Nothing.
    """
    files: list[SourceFile] = _project(TYPICAL_LINES)

    def cold_run() -> None:
        """
            hints, analyse, facts and link with a new frontend (cold).

            Returns
            ----------
            None
                Nothing.
        """
        frontend: CppFrontend = CppFrontend()
        hints = frontend.hints(files, {})
        facts: dict[str, Any] = {file.path: frontend.facts(frontend.analyse(file, hints)) for file in files}
        frontend.link(MappingProxyType(facts), MappingProxyType({file.path: file for file in files}))

    elapsed, _ = best_time(cold_run, TYPICAL_BUDGET)
    print(f"cpp frontend: {len(files)} files, {sum(file.text.count(chr(10)) for file in files)} lines, {elapsed:.2f} s")
    Assertion(elapsed < TYPICAL_BUDGET, f"typical project analysed in {elapsed:.2f} s, best of {TIMED_RUNS} runs (budget {TYPICAL_BUDGET} s)")


# ---------------------------------------------------------------------------
# Run
# ---------------------------------------------------------------------------

# Performance target of plan 24 section 13.3, frontend part (the medium case is measured by hand, see the README).
JTT_CPP_UNITS_Performance: JarTest = JarTest()
JTT_CPP_UNITS_Performance.fetch()

if __name__ == "__main__":
    JTT_EXIT_CODE: int = JTT_CPP_UNITS_Performance.run()
    raise SystemExit(JTT_EXIT_CODE or suite_exit_code(JTT_CPP_UNITS_Performance))
