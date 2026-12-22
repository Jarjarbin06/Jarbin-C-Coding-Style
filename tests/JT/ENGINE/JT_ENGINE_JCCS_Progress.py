import tempfile
from dataclasses import replace
from pathlib import Path

from jarbin_toolkit_jartest import Assertion, JarTest

from sources.configs.project import ProjectConfig
from sources.constants import (
    PROGRESS_CACHE_READ,
    PROGRESS_CACHE_WRITE,
    PROGRESS_CHECKING,
    PROGRESS_CHECK_UNIT,
    PROGRESS_COLLECTING,
    PROGRESS_CONFIGURING,
    PROGRESS_CONTEXT,
    PROGRESS_FINDING_UNIT,
    PROGRESS_FINISHING,
    PROGRESS_FIXING,
    PROGRESS_FIX_GROUP,
    PROGRESS_INDEXING,
    PROGRESS_LOADING,
    PROGRESS_PARSING,
    PROGRESS_PROJECT_RULES,
    PROGRESS_READING,
    PROGRESS_STEP_UNIT,
)
from sources.engine.api import CheckOptions, CheckReport, check_project
from sources.engine.forecast import RunForecast
from sources.engine.plan import build_plan
from sources.engine.progress import CheckProgress
from sources.enums import FixApplicability
from sources.fixers.engine import FixOptions, FixOutcome, fix_project
from sources.rules.catalog import RuleCatalog
from tests.JT.helpers import suite_exit_code


# Sample C file of the progress project, with findings.
SOURCE: str = "int f(int a,int b){return a+b ;}\n"


def _project(directory: str, count: int) -> Path:
    """
        Create a project with C files under `src/`, one header and one Markdown file (checked by no rule of C).

        Parameters
        ----------
        directory : str
            Temporary directory.
        count : int
            C files under `src/`.

        Returns
        ----------
        Path
            The project root.
    """
    root: Path = Path(directory).resolve()
    (root / ".git").mkdir()
    (root / "src").mkdir()
    for index in range(count):
        (root / "src" / f"file_{index}.c").write_text(SOURCE, encoding="utf-8")
    (root / "src" / "file.h").write_text("int f(int a, int b);\n", encoding="utf-8")
    (root / "README.md").write_text("# Notes\n", encoding="utf-8")
    return root


def _steps(seen: list[CheckProgress]) -> dict[str, list[tuple[int, int]]]:
    """
        Progress reports grouped by step, in order.

        Parameters
        ----------
        seen : list[CheckProgress]
            Every report.

        Returns
        ----------
        dict[str, list[tuple[int, int]]]
            (done, total) of each report, by step.
    """
    steps: dict[str, list[tuple[int, int]]] = {}
    for progress in seen:
        steps.setdefault(progress.step, []).append((progress.done, progress.total))
    return steps


def JT_progress_text() -> None:
    """
        `CheckProgress` gives a percentage rounded down (100 for an empty step) and the text shown by `jccs check` and
        `jccs ui`.

        Returns
        ----------
        None
            Nothing.
    """
    Assertion.eq(CheckProgress(PROGRESS_CHECKING, 80, 150).text(), "Checking 80/150 files (53%)", "text")
    Assertion.eq(CheckProgress(PROGRESS_READING, 1, 1).text(), "Reading 1/1 file (100%)", "one file")
    Assertion.eq([CheckProgress(PROGRESS_PARSING, done, total).percent for done, total in ((0, 3), (2, 3), (3, 3), (0, 0))], [0, 66, 100, 100], "percent")
    Assertion.eq(CheckProgress("Fixing (pass 2)", 3, 4, PROGRESS_FIX_GROUP).text(), "Fixing (pass 2) 3/4 fix groups (75%)", "unit")


def JT_progress_check_project_steps() -> None:
    """
        Without cache, `check_project` reports `Configuring` over its 3 steps (unit `step`), `Loading` over the files
        read, `Building context` over every file of the project (plan 36, POLISH-05), `Reading` then `Parsing` for every C/H
        file, then `Checking` for the files to analyse of a checked language (the files of the run forecast: Markdown
        and the `.JCCS` files are checked but not counted) from 0, the project rules (unit `check`), and `Finishing`
        over the files then over the findings (unit `finding`); the report is the same as without the callback.

        Returns
        ----------
        None
            Nothing.
    """
    with tempfile.TemporaryDirectory() as directory:
        root: Path = _project(directory, 4)
        seen: list[CheckProgress] = []
        options: CheckOptions = CheckOptions(use_cache=False)
        forecasts: list[RunForecast] = []
        report: CheckReport = check_project(root, replace(options, on_progress=seen.append, on_forecast=forecasts.append))
        steps: dict[str, list[tuple[int, int]]] = _steps(seen)
        Assertion.eq(list(steps), [PROGRESS_CONFIGURING, PROGRESS_LOADING, PROGRESS_CONTEXT, PROGRESS_READING, PROGRESS_PARSING, PROGRESS_CHECKING,
                                   PROGRESS_PROJECT_RULES, PROGRESS_FINISHING], "step order")
        Assertion.eq(steps[PROGRESS_CONFIGURING], [(0, 3), (1, 3), (2, 3), (3, 3)], "configuring")
        Assertion.eq({item.unit for item in seen if item.step == PROGRESS_CONFIGURING}, {PROGRESS_STEP_UNIT}, "configuring counts steps")
        Assertion.eq(steps[PROGRESS_CONTEXT], [(0, 6), (6, 6)], "building context: every file of the project")
        Assertion.eq(steps[PROGRESS_LOADING], [(0, 6), (6, 6)], "loading")
        Assertion.eq(steps[PROGRESS_READING], [(done, 5) for done in range(1, 6)], "reading")
        Assertion.eq(steps[PROGRESS_PARSING], [(done, 5) for done in range(1, 6)], "parsing")
        Assertion.eq(steps[PROGRESS_CHECKING], [(done, 5) for done in range(6)], "checking: the C and header files, from 0")
        Assertion.eq(steps[PROGRESS_PROJECT_RULES][-1][0], steps[PROGRESS_PROJECT_RULES][-1][1], "project rules done")
        Assertion.eq({item.unit for item in seen if item.step == PROGRESS_PROJECT_RULES}, {PROGRESS_CHECK_UNIT}, "project rules count checks")
        finishing: list[CheckProgress] = [item for item in seen if item.step == PROGRESS_FINISHING]
        Assertion.eq((finishing[-1].unit, finishing[-1].done, finishing[-1].total), (PROGRESS_FINDING_UNIT, len(report.result.diagnostics) + len(report.result.suppressed),
                     len(report.result.diagnostics) + len(report.result.suppressed)), "findings fingerprinted")
        Assertion.eq((forecasts[0].files, len(report.result.files_analyzed) > 5), (5, True), "same count as the forecast, other files still checked")
        plain: CheckReport = check_project(root, options)
        Assertion.eq(report.result.diagnostics, plain.result.diagnostics, "same diagnostics")
        targeted: list[CheckProgress] = []
        check_project(root, replace(options, targets=(root / "src" / "file_0.c",), on_progress=targeted.append))
        Assertion.eq(_steps(targeted)[PROGRESS_CHECKING], [(0, 1), (1, 1)], "a target: one file to check")


def JT_progress_check_project_cache() -> None:
    """
        With a warm result cache nothing is read, parsed nor saved: the files are loaded, indexed, their results read
        from the cache, and the cached files (3 C files and a header) count at once in `Checking`; a changed file is
        read, parsed, checked after them and saved.

        Returns
        ----------
        None
            Nothing.
    """
    with tempfile.TemporaryDirectory() as directory:
        root: Path = _project(directory, 3)
        options: CheckOptions = CheckOptions(use_cache=True)
        check_project(root, options)
        seen: list[CheckProgress] = []
        check_project(root, replace(options, on_progress=seen.append))
        files: int = 4
        warm: dict[str, list[tuple[int, int]]] = _steps(seen)
        Assertion.eq([name for name in warm if name in (PROGRESS_INDEXING, PROGRESS_CACHE_READ, PROGRESS_CHECKING, PROGRESS_READING, PROGRESS_CACHE_WRITE)],
                     [PROGRESS_INDEXING, PROGRESS_CACHE_READ, PROGRESS_CHECKING], "warm cache steps")
        Assertion.eq((warm[PROGRESS_CACHE_READ], warm[PROGRESS_CHECKING]), ([(0, 5), (5, 5)], [(files, files)]), "warm cache")
        (root / "src" / "file_0.c").write_text(SOURCE + "int g(void);\n", encoding="utf-8")
        seen.clear()
        check_project(root, replace(options, on_progress=seen.append))
        steps: dict[str, list[tuple[int, int]]] = _steps(seen)
        Assertion.eq(steps[PROGRESS_CHECKING], [(files - 1, files), (files - 1, files), (files, files)], "one changed file")
        Assertion.eq((steps[PROGRESS_READING][-1], steps[PROGRESS_CACHE_WRITE]), ((1, 1), [(1, 1)]), "changed file read and saved")


def JT_progress_fix_project_steps() -> None:
    """
        `fix_project(progress=)` reports each pass: `Collecting fixes` over the files with fixable diagnostics, `Fixing`
        over the files with fixes of one file (both from 0), the groups of multi-file fixes (unit `fix group`), then
        `Checking` over the files checked again; from the second pass on the steps name their pass. The outcome is the
        same as without the callback.

        Returns
        ----------
        None
            Nothing.
    """
    header: str = "/*\n** EPITECH PROJECT, 2026\n** p\n** File description:\n** f\n*/\n"
    files: dict[str, bytes] = {"include/common.h": (header + "\nint f0(int *data);\nint f1(int *data);\n").encode()}
    for index in range(2):
        files[f"src/f{index}.c"] = (header + f"\n#include \"common.h\"\n\nint f{index}(int *data)\n{{\n    return data[0];   \n}}\n").encode()
    plan = build_plan(RuleCatalog.load(), ProjectConfig())
    options: FixOptions = FixOptions(applicability=frozenset({FixApplicability.SAFE, FixApplicability.UNSAFE}))
    seen: list[CheckProgress] = []
    outcome: FixOutcome = fix_project(plan, files, options=options, progress=seen.append)
    steps: list[tuple[str, int, int, str]] = [(item.step, item.done, item.total, item.unit) for item in seen]
    Assertion.eq(steps[:4], [(PROGRESS_COLLECTING, done, 3, "file") for done in range(4)], "collection of the first pass, from 0")
    Assertion.eq(steps[4:8], [(PROGRESS_FIXING, done, 3, "file") for done in range(4)], "files of the first pass, from 0")
    Assertion.eq([item for item in steps[8:] if item[0] == PROGRESS_CHECKING][:4], [(PROGRESS_CHECKING, done, 3, "file") for done in range(4)], "checked again, from 0")
    steps = [item for item in steps if item[0] not in (PROGRESS_CHECKING, PROGRESS_PROJECT_RULES, PROGRESS_FINISHING, PROGRESS_CACHE_READ, PROGRESS_CACHE_WRITE,
                                                       PROGRESS_LOADING, PROGRESS_INDEXING)]
    Assertion.eq(steps[8:11], [("Collecting fixes (pass 2)", done, 2, "file") for done in range(3)], "collection of the second pass: files left with fixes")
    Assertion.eq([item for item in steps if item[3] == PROGRESS_FIX_GROUP], [("Fixing (pass 2)", 0, 1, PROGRESS_FIX_GROUP), ("Fixing (pass 2)", 1, 1, PROGRESS_FIX_GROUP)],
                 "groups of the second pass")
    Assertion("Checking (pass 2)" in [item[0] for item in steps], "second pass checked again")
    Assertion.eq(dict(fix_project(plan, files, options=options).contents), dict(outcome.contents), "same outcome")


# ---------------------------------------------------------------------------
# Run
# ---------------------------------------------------------------------------

# Test group of sources/engine/progress.py and CheckOptions.on_progress.
JTT_JCCS_ENGINE_Progress: JarTest = JarTest()
JTT_JCCS_ENGINE_Progress.fetch()

if __name__ == "__main__":
    JTT_EXIT_CODE: int = JTT_JCCS_ENGINE_Progress.run()
    raise SystemExit(JTT_EXIT_CODE or suite_exit_code(JTT_JCCS_ENGINE_Progress))
