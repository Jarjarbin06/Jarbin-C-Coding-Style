from jarbin_toolkit_jartest import JarTest, Assertion

from jccs_api.analysis import SourceFile
from jccs_typescript.frontend import TypeScriptFrontend

from ..helpers import TIMED_RUNS, TYPICAL_LINES, best_time, corpus, source, suite_exit_code


# Budget of the frontend alone on the typical project, in seconds: the plan gives 3 s to the whole cold run, rules
# included; the frontend keeps under half of it so that the rules fit.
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
        hints and analyse over a typical project (about 10k LOC, cold) stay under the frontend budget (best of
        TIMED_RUNS cold runs: a loaded machine retries, a real slowdown fails every run).

        Returns
        ----------
        None
            Nothing.
    """
    files: list[SourceFile] = _project(TYPICAL_LINES)

    def cold_run() -> int:
        """
            hints and analyse with a new frontend (cold).

            Returns
            ----------
            int
                Number of error nodes (0 on the valid corpus).
        """
        frontend: TypeScriptFrontend = TypeScriptFrontend()
        hints = frontend.hints(files, {})
        return sum(len(frontend.analyse(file, hints).errors) for file in files)

    elapsed, errors = best_time(cold_run, TYPICAL_BUDGET)
    print(f"typescript frontend: {len(files)} files, {sum(file.text.count(chr(10)) for file in files)} lines, {elapsed:.2f} s")
    Assertion.eq(errors, 0, "no error node in the typical project")
    Assertion(elapsed < TYPICAL_BUDGET, f"typical project analysed in {elapsed:.2f} s, best of {TIMED_RUNS} runs (budget {TYPICAL_BUDGET} s)")


def JT_generated_long_file() -> None:
    """
        One generated file of about 10 000 lines (every corpus file concatenated, then repeated) is analysed under the
        budget, linearly: twice the text takes less than three times as long.

        Returns
        ----------
        None
            Nothing.
    """
    unit_text: bytes = b"\n".join(content for name, content in corpus().items() if name.endswith(".ts") and not name.endswith(".d.ts")
                                  and not content.startswith(b"#!") and b"export =" not in content)
    repeats: int = max(1, TYPICAL_LINES // unit_text.count(b"\n"))
    half: SourceFile = source(unit_text * (repeats // 2), "generated_half.ts")
    whole: SourceFile = source(unit_text * repeats, "generated.ts")
    frontend: TypeScriptFrontend = TypeScriptFrontend()
    half_time, _ = best_time(lambda: frontend.analyse(half, {}), TYPICAL_BUDGET / 2)
    whole_time, unit = best_time(lambda: frontend.analyse(whole, {}), TYPICAL_BUDGET)
    print(f"typescript frontend: one file of {whole.text.count(chr(10))} lines, {whole_time:.2f} s (half: {half_time:.2f} s)")
    Assertion(whole_time < TYPICAL_BUDGET, f"generated file analysed in {whole_time:.2f} s (budget {TYPICAL_BUDGET} s)")
    Assertion(whole_time < 3 * half_time + 0.05, f"linear: {whole_time:.2f} s for the whole, {half_time:.2f} s for half")
    Assertion.eq("".join(token.text for token in unit.tokens), whole.text, "lossless")


# ---------------------------------------------------------------------------
# Run
# ---------------------------------------------------------------------------

# Performance target of plan 27 section 13.3, frontend part (the cold run of a whole project with rules comes with the
# rules, in RUNS).
JTT_TYPESCRIPT_UNITS_Performance: JarTest = JarTest()
JTT_TYPESCRIPT_UNITS_Performance.fetch()

if __name__ == "__main__":
    JTT_EXIT_CODE: int = JTT_TYPESCRIPT_UNITS_Performance.run()
    raise SystemExit(JTT_EXIT_CODE or suite_exit_code(JTT_TYPESCRIPT_UNITS_Performance))
