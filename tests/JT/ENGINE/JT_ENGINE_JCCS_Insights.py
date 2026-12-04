import os
import tempfile
from fractions import Fraction
from pathlib import Path

from jarbin_toolkit_jartest import JarTest, Assertion

from sources.configs.project import PROJECT_GITIGNORE
from sources.diagnostics.model import Diagnostic, Location
from sources.enums import Detection, ExitCode, RunScope, RunState, SeverityLevel
from sources.insights.recorder import STATUS_FILE_NAME, RunStatus, format_status, state_of, write_status
from sources.insights.score import ScoreCounts, compute_score, count_code_lines, count_diagnostics, grade_of, score_files
from tests.JT.helpers import suite_exit_code


# Worked examples of plan 13 section 7.2: fatal, major, minor, review, lines, expected score and grade. The review
# column only counts with strict heuristics, which is how count_diagnostics fills it.
SCORE_VECTORS: tuple[tuple[int, int, int, int, int, int, str], ...] = (
    (0, 0, 0, 0, 2400, 100, "A"),
    (0, 0, 3, 0, 4000, 93, "A"),
    (0, 1, 2, 0, 2400, 83, "B"),
    (0, 2, 4, 0, 5000, 83, "B"),
    (0, 1, 2, 4, 2400, 77, "C"),
    (0, 2, 6, 0, 2000, 63, "D"),
    (0, 3, 5, 0, 2000, 59, "E"),
    (0, 6, 31, 0, 6214, 56, "E"),
    (0, 0, 12, 0, 600, 45, "F"),
    (1, 4, 10, 0, 1500, 32, "F"),
)


def _diagnostic(severity: SeverityLevel, *, review: bool = False, detection: Detection = Detection.AUTOMATIC) -> Diagnostic:
    """
        A minimal diagnostic.

        Parameters
        ----------
        severity : SeverityLevel
            Its severity.
        review : bool
            Whether it is a heuristic review item.
        detection : Detection
            Its detection level.

        Returns
        ----------
        Diagnostic
            The diagnostic.
    """
    return Diagnostic("c/r", None, "C-X1", severity, "m", Location("a.c", 1, 1), detection, review)


def JT_score_formula_vectors() -> None:
    """
        The score follows the worked examples of plan 13 (rounding half up: 62.5 gives 63).

        Returns
        ----------
        None
            Nothing.
    """
    for fatal, major, minor, review, lines, expected, grade in SCORE_VECTORS:
        score = compute_score(ScoreCounts(fatal, major, minor, 0, review), lines)
        Assertion.eq((score.value, score.grade), (expected, grade), f"score of {(fatal, major, minor, review, lines)}")
    Assertion.eq(compute_score(ScoreCounts(0, 2, 6, 0, 0), 2000).density, Fraction(6), "density")
    Assertion.eq(compute_score(ScoreCounts(), 0).value, 100, "empty project")
    Assertion.eq(compute_score(ScoreCounts(info=50), 100).value, 100, "info weighs 0")
    Assertion.eq(compute_score(ScoreCounts(minor=3), 10).lines, 10, "lines kept")
    Assertion.eq(compute_score(ScoreCounts(minor=3), 10).density, compute_score(ScoreCounts(minor=3), 1000).density, "kloc at least 1")


def JT_score_grades() -> None:
    """
        Grade thresholds: A from 90, B from 80, C from 70, D from 60, E from 50, F below.

        Returns
        ----------
        None
            Nothing.
    """
    cases: dict[int, str] = {100: "A", 90: "A", 89: "B", 80: "B", 79: "C", 70: "C", 69: "D", 60: "D", 59: "E", 50: "E", 49: "F", 0: "F"}
    for value, grade in cases.items():
        Assertion.eq(grade_of(value), grade, f"grade of {value}")


def JT_score_counts() -> None:
    """
        Only counted diagnostics weigh; review items count apart and only with strict heuristics; manual items never.

        Returns
        ----------
        None
            Nothing.
    """
    diagnostics: list[Diagnostic] = [
        _diagnostic(SeverityLevel.FATAL),
        _diagnostic(SeverityLevel.MAJOR),
        _diagnostic(SeverityLevel.MINOR),
        _diagnostic(SeverityLevel.INFO),
        _diagnostic(SeverityLevel.MAJOR, review=True, detection=Detection.HEURISTIC),
        _diagnostic(SeverityLevel.MAJOR, detection=Detection.MANUAL),
    ]
    Assertion.eq(count_diagnostics(diagnostics, SeverityLevel.MINOR, False), ScoreCounts(1, 1, 1, 0, 0), "default counts")
    Assertion.eq(count_diagnostics(diagnostics, SeverityLevel.MAJOR, False), ScoreCounts(1, 1, 0, 0, 0), "fail_on major")
    Assertion.eq(count_diagnostics(diagnostics, SeverityLevel.INFO, True), ScoreCounts(1, 1, 1, 1, 1), "strict counts")
    Assertion.eq(count_code_lines("int a;\n\n  \t\r\n// c\n#define X 1\n\f\n"), 3, "non-blank lines")
    Assertion.eq(count_code_lines(""), 0, "empty text")
    score = score_files(diagnostics, {"a.c": "x\n" * 2000}, fail_on=SeverityLevel.MINOR, strict_heuristics=False)
    Assertion.eq((score.lines, score.weighted), (2000, Fraction(14)), "score of files")


def JT_status_line() -> None:
    """
        The status line has six fields; an error writes "-" for the counts and the score.

        Returns
        ----------
        None
            Nothing.
    """
    Assertion.eq(format_status(RunStatus(RunState.FAIL, 37, 5, 56, 1764853392, RunScope.FULL)), "fail 37 5 56 1764853392 full\n", "fail line")
    Assertion.eq(format_status(RunStatus(RunState.PASS, 0, 0, 100, 1, RunScope.PARTIAL)), "pass 0 0 100 1 partial\n", "pass line")
    Assertion.eq(format_status(RunStatus(RunState.ERROR, 3, 1, 90, 2, RunScope.FULL)), "error - - - 2 full\n", "error line")
    Assertion.eq((state_of(ExitCode.OK), state_of(ExitCode.FINDINGS)), (RunState.PASS, RunState.FAIL), "states")
    for code in (ExitCode.INTERNAL, ExitCode.CONFIG, ExitCode.ENVIRONMENT):
        Assertion.eq(state_of(code), RunState.ERROR, f"state of {code}")
    Assertion("status" in PROJECT_GITIGNORE.splitlines(), "status file not git-ignored")


def JT_status_write() -> None:
    """
        The status file is replaced atomically, only in an existing JCCS directory, without temporary leftovers.

        Returns
        ----------
        None
            Nothing.
    """
    with tempfile.TemporaryDirectory() as temporary:
        directory: Path = Path(temporary) / ".JCCS"
        status: RunStatus = RunStatus(RunState.PASS, 0, 0, 100, 10, RunScope.FULL)
        Assertion(not write_status(directory, status), "JCCS directory created")
        Assertion(not directory.exists(), "JCCS directory created")
        directory.mkdir()
        Assertion(write_status(directory, status), "status not written")
        Assertion(write_status(directory, RunStatus(RunState.FAIL, 2, 0, 80, 11, RunScope.FULL)), "status not replaced")
        Assertion.eq((directory / STATUS_FILE_NAME).read_text(encoding="ascii"), "fail 2 0 80 11 full\n", "content")
        Assertion.eq(sorted(os.listdir(directory)), [STATUS_FILE_NAME], "temporary file left")


# ---------------------------------------------------------------------------
# Run
# ---------------------------------------------------------------------------

# Test group of sources/insights/.
JTT_JCCS_ENGINE_Insights: JarTest = JarTest()
JTT_JCCS_ENGINE_Insights.fetch()

if __name__ == "__main__":
    JTT_EXIT_CODE: int = JTT_JCCS_ENGINE_Insights.run()
    raise SystemExit(JTT_EXIT_CODE or suite_exit_code(JTT_JCCS_ENGINE_Insights))
