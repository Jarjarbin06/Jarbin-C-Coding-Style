import time

from jarbin_toolkit_jartest import JarTest, Assertion

from sources.analysis.project import build_project_context
from sources.configs.project import ProjectConfig
from sources.engine.plan import ActivePlan, build_plan
from sources.engine.runner import run_plan
from sources.enums import FixApplicability
from sources.fixers.engine import FixOptions, FixOutcome, _rule_counts, _single_file, collect_fixes, fix_file, fix_project
from sources.fixers.scope import Overlay
from sources.rules.catalog import RuleCatalog
from tests.JT.helpers import suite_exit_code


# Plan of the built-in `epitech` set, built once.
PLAN: ActivePlan = build_plan(RuleCatalog.load(), ProjectConfig())

# Applicability of an `--unsafe-fixes` run.
UNSAFE_RUN: FixOptions = FixOptions(applicability=frozenset({FixApplicability.SAFE, FixApplicability.UNSAFE}))

# Epitech header of every generated file (C-G1 has nothing to fix).
FILE_HEADER: str = "/*\n** EPITECH PROJECT, 2026\n** speed\n** File description:\n** {what}\n*/\n"

# Largest ratio between the fix times of a project and of its half: a time that grows with the size gives about 2, a
# time that grows with its square about 4 (plan 30, section 2: 3.5 before plan 30).
MAX_DOUBLING_RATIO: float = 3.0

# Runs of each size of the timing test; the fastest is kept (a pause of the machine only slows some runs down).
TIMING_RUNS: int = 3


def _project(count: int) -> dict[str, bytes]:
    """
        The C project of plan 30, section 2 (`scripts/bench_fix.py --generate`): one file per function, a header that
        declares every function and that every file includes; safe findings in every file, and a pointer parameter
        whose `add_const` (C-A3, unsafe) edits the file and the header.

        Parameters
        ----------
        count : int
            Number of C files.

        Returns
        ----------
        dict[str, bytes]
            Contents by path.
    """
    declarations: str = "\n".join(f"int compute_{index}(int *data, int size);" for index in range(count))
    files: dict[str, bytes] = {
        "include/common.h": (FILE_HEADER.format(what="common") + "\n#ifndef COMMON_H\n#define COMMON_H\n\n" + declarations + "\n\n#endif\n").encode(),
    }
    for index in range(count):
        files[f"src/file_{index}.c"] = (
            FILE_HEADER.format(what=f"file {index}") + "\n#include \"common.h\"\n\n"
            f"int compute_{index}(int *data, int size)\n{{\n    int total = 0;   \n\n    for(int k = 0; k < size; k++){{\n"
            "        total += data[k];\n    }\n    return total;\n}\n"
        ).encode()
    return files


def _const_count(outcome: FixOutcome) -> int:
    """
        Number of `int const *data` parameters in the fixed header.

        Parameters
        ----------
        outcome : FixOutcome
            The result of `fix_project`.

        Returns
        ----------
        int
            The count.
    """
    return outcome.contents["include/common.h"].decode().count("int const *data")


def JT_multi_file_group_one_pass() -> None:
    """
        Multi-file fixes that edit one shared header go together in one pass (plan 30, FIXSPEED-02): the run
        converges in at most 3 passes, every declaration and definition gets its `const`, and no `add_const` is left.

        Returns
        ----------
        None
            Nothing.
    """
    outcome: FixOutcome = fix_project(PLAN, _project(12), options=UNSAFE_RUN)
    Assertion(outcome.converged and outcome.passes <= 3, f"passes {outcome.passes}, converged {outcome.converged}")
    Assertion.eq(_const_count(outcome), 12, "const parameters in the header")
    Assertion(all(b"int const *data" in content for path, content in outcome.contents.items() if path.endswith(".c")), "const in every definition")
    Assertion.eq([item.fix_kind for item in outcome.result.diagnostics if item.fix_kind == "add_const"], [], "add_const left")


def JT_multi_file_group_beyond_old_limit() -> None:
    """
        A header shared by more multi-file fixes than MAX_MULTI_FILE_PASSES (20) is fixed in full: before plan 30, one
        of them went per pass and the run stopped at 20 passes with fixes left.

        Returns
        ----------
        None
            Nothing.
    """
    outcome: FixOutcome = fix_project(PLAN, _project(30), options=UNSAFE_RUN)
    Assertion(outcome.converged, f"not converged after {outcome.passes} passes")
    Assertion.eq(_const_count(outcome), 30, "const parameters in the header")


def JT_fix_pool_same_output() -> None:
    """
        The files of a pass fixed in the process pool give the same contents, applied and rejected fixes as a serial run
        (plan 30, FIXSPEED-06; serial when the pool may not fork here).

        Returns
        ----------
        None
            Nothing.
    """
    files: dict[str, bytes] = _project(8)
    serial: FixOutcome = fix_project(PLAN, files, options=UNSAFE_RUN)
    pooled: FixOutcome = fix_project(PLAN, files, options=FixOptions(applicability=UNSAFE_RUN.applicability, parallel=2))
    Assertion.eq(dict(pooled.contents), dict(serial.contents), "fixed contents")
    Assertion.eq([(file.path, len(file.applied), len(file.rejected)) for file in pooled.files],
                 [(file.path, len(file.applied), len(file.rejected)) for file in serial.files], "fixes by file")


def JT_fix_time_grows_with_size() -> None:
    """
        `--fix --unsafe-fixes` on a project twice as large takes at most MAX_DOUBLING_RATIO times as long (plan 30,
        FIXSPEED-01): a ratio, not an absolute time, so that the load of the machine does not decide it. Each size keeps
        the fastest of TIMING_RUNS runs, so that one pause of a busy machine (a CI runner) does not decide it either.

        Returns
        ----------
        None
            Nothing.
    """
    timings: list[float] = []
    for count in (20, 40):
        files: dict[str, bytes] = _project(count)
        runs: list[float] = []
        for _ in range(TIMING_RUNS):
            started: float = time.perf_counter()
            fix_project(PLAN, files, options=UNSAFE_RUN)
            runs.append(time.perf_counter() - started)
        timings.append(min(runs))
    Assertion(timings[1] <= MAX_DOUBLING_RATIO * timings[0], f"20 files: {timings[0]:.2f} s, 40 files: {timings[1]:.2f} s")


def JT_later_pass_analyses_changed_files() -> None:
    """
        After a pass, only the files it changed are analysed again (plan 30, FIXSPEED-07): the other files keep their
        facts and diagnostics, and the result equals a cold run on the fixed contents.

        Returns
        ----------
        None
            Nothing.
    """
    files: dict[str, bytes] = {f"src/f{index}.c": (FILE_HEADER.format(what=f"f{index}") + f"\nint f{index}(void)\n{{\n    return {index};\n}}\n").encode()
                               for index in range(3)}
    files["src/f0.c"] = files["src/f0.c"].replace(b"return 0;", b"return 0;   ")
    outcome: FixOutcome = fix_project(PLAN, files)
    Assertion.eq((outcome.passes, outcome.converged), (1, True), "passes")
    Assertion.eq(sorted(outcome.project.units.parsed), ["src/f0.c"], "files parsed after the pass")
    cold = run_plan(PLAN, build_project_context(dict(outcome.contents)))
    Assertion.eq(outcome.result.diagnostics, cold.diagnostics, "diagnostics of a cold run")


def JT_one_file_counts_kept() -> None:
    """
        The one-file project of a content and its counts are built once (plan 30, FIXSPEED-04): the same path, content
        and project give the same project, the same plan gives the same counts, and another content or plan builds
        anew.

        Returns
        ----------
        None
            Nothing.
    """
    files: dict[str, bytes] = _project(2)
    project = build_project_context(files)
    first = _single_file(project, "src/file_0.c", files["src/file_0.c"])
    Assertion(_single_file(build_project_context(files), "src/file_0.c", files["src/file_0.c"]) is first, "one-file project built again")
    Assertion(_single_file(project, "src/file_0.c", files["src/file_0.c"] + b"\n") is not first, "another content shares the project")
    counts = _rule_counts(PLAN, first, "src/file_0.c")
    Assertion(_rule_counts(PLAN, first, "src/file_0.c") is counts, "counts computed again")
    other: ActivePlan = build_plan(RuleCatalog.load(), ProjectConfig())
    again = _rule_counts(other, first, "src/file_0.c")
    Assertion(again is not counts and again.findings == counts.findings, "another plan shares the counts")


def JT_one_file_projects_bounded() -> None:
    """
        The one-file projects kept by `_single_file` stay within FIX_CONTEXT_CACHE_BYTES estimated from the size of their
        contents, never from their paths (plan 38, MEM-05: the bound once summed the path lengths, so lua fixed past
        3.4 GB); the most recent project is kept.

        Returns
        ----------
        None
            Nothing.
    """
    import sources.fixers.engine as engine

    files: dict[str, bytes] = _project(6)
    project = build_project_context(files)
    budget: int = engine.FIX_CONTEXT_CACHE_BYTES
    each: int = max(len(content) for content in files.values()) * engine.UNIT_BYTES_PER_SOURCE_BYTE
    engine.FIX_CONTEXT_CACHE_BYTES = 2 * each
    try:
        engine._SINGLE_FILES.clear()
        for path in sorted(files):
            last = _single_file(project, path, files[path])
        kept: int = sum(len(key[1]) for key in engine._SINGLE_FILES) * engine.UNIT_BYTES_PER_SOURCE_BYTE
        Assertion(1 <= len(engine._SINGLE_FILES) <= 2 and kept <= 2 * each, f"{len(engine._SINGLE_FILES)} projects, {kept} bytes")
        Assertion(next(reversed(engine._SINGLE_FILES.values()))[1] is last, "most recent kept")
    finally:
        engine.FIX_CONTEXT_CACHE_BYTES = budget
        engine._SINGLE_FILES.clear()


def JT_suspect_fix_rejected_at_once() -> None:
    """
        Plan 37 HARDEN-44: a fix that puts a new finding of another rule on its own line (`if(` made `if (` on a line
        of 80 columns) is rejected with the rule and the line, and the other fixes of the batch are applied, in three
        tries (the batch, the batch without the suspect, the final check with every rule) instead of a bisection.

        Returns
        ----------
        None
            Nothing.
    """
    import sources.fixers.engine as engine

    line: str = "    if(x == 1234567 && x != 7654321 && x != 1111111 && x != 2222222 && x != 333)\n"
    source: str = FILE_HEADER.format(what="blame") + "\nint f(int x)\n{\n" + line + "        return 1;\n    if(x)\n        return 2;\n    return 0;\n}\n"
    Assertion.eq(len(line) - 1, 80, "the line is at the column limit")
    project = build_project_context({"a.c": source.encode()})
    fixes = collect_fixes(PLAN, project, run_plan(PLAN, project, ["a.c"]).diagnostics)
    tries: list[int] = []
    original = engine._try

    def counted(*arguments, **keywords):
        """
            `_try`, counted.

            Parameters
            ----------
            *arguments : Any
                Its arguments.
            **keywords : Any
                Its keyword arguments.

            Returns
            ----------
            Any
                What `_try` returns.
        """
        tries.append(1)
        return original(*arguments, **keywords)

    engine._try = counted
    try:
        content, applied, rejected = fix_file(PLAN, project, "a.c", fixes)
    finally:
        engine._try = original
    Assertion(b"    if(x == 1234567" in content and b"    if (x)\n" in content, f"content: {content!r}")
    Assertion.eq([fix.diagnostic.location.line for fix in applied], [12], "applied fixes")
    Assertion.eq([(item.fix.diagnostic.location.line, item.reason) for item in rejected],
                 [(10, "rule jccs:epitech/functions/number_of_columns gets a new finding on line 10")], "blamed fix")
    Assertion(len(tries) <= 3, f"tries: {len(tries)}")


def JT_overlay_mapping() -> None:
    """
        `Overlay` reads through to its base, keeps the order of the base, puts new keys last and hides removed keys
        (plan 30, FIXSPEED-05).

        Returns
        ----------
        None
            Nothing.
    """
    base: dict[str, int] = {"a": 1, "b": 2, "c": 3}
    view: Overlay = Overlay(base, {"b": 20, "d": 4}, {"c"})
    Assertion.eq(list(view.items()), [("a", 1), ("b", 20), ("d", 4)], "items")
    Assertion.eq((len(view), "c" in view, "d" in view, view.get("c")), (3, False, True, None), "length and membership")
    Assertion.eq(base, {"a": 1, "b": 2, "c": 3}, "base untouched")


# ---------------------------------------------------------------------------
# Run
# ---------------------------------------------------------------------------

# Test group of the speed of the fix engine (plan 30).
JTT_JCCS_FIXERS_Speed: JarTest = JarTest()
JTT_JCCS_FIXERS_Speed.fetch()

if __name__ == "__main__":
    JTT_EXIT_CODE: int = JTT_JCCS_FIXERS_Speed.run()
    raise SystemExit(JTT_EXIT_CODE or suite_exit_code(JTT_JCCS_FIXERS_Speed))
