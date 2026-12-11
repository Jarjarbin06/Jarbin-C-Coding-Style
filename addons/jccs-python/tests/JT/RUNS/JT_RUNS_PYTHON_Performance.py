from jarbin_toolkit_jartest import JarTest, Assertion

from ..helpers import TIMED_RUNS, analyse, best_time, corpus, suite_exit_code


# Lines the frontend analyses per second at least: a tenth of the 50 000 lines/s target of plan 23 section 10.4, so
# that a loaded machine does not fail it while a quadratic slowdown does.
MIN_LINES_PER_SECOND: int = 5_000

# Copies of the corpus analysed as one file.
CORPUS_COPIES: int = 40


def JT_performance_frontend_bound() -> None:
    """
        The frontend (tokens, tree, mapping) analyses the corpus, repeated into one large file, faster than the bound
        (best of TIMED_RUNS runs: a loaded machine retries, a real slowdown fails every run).

        Returns
        ----------
        None
            Nothing.
    """
    text: str = "\n".join(content.decode("utf-8") for name, content in corpus().items() if name.endswith(".py") and b"\t" not in content) * CORPUS_COPIES
    lines: int = text.count("\n") + 1
    budget: float = lines / MIN_LINES_PER_SECOND
    elapsed, _ = best_time(lambda: analyse(text), budget)
    Assertion(elapsed < budget, f"{lines} lines in {elapsed:.3f} s, best of {TIMED_RUNS} runs (budget {budget:.3f} s)")


# ---------------------------------------------------------------------------
# Run
# ---------------------------------------------------------------------------

# Performance bound of the frontend (the manifest import bound is in UNITS/JT_UNITS_PYTHON_Manifest).
JTT_PYTHON_RUNS_Performance: JarTest = JarTest()
JTT_PYTHON_RUNS_Performance.fetch()

if __name__ == "__main__":
    JTT_EXIT_CODE: int = JTT_PYTHON_RUNS_Performance.run()
    raise SystemExit(JTT_EXIT_CODE or suite_exit_code(JTT_PYTHON_RUNS_Performance))
