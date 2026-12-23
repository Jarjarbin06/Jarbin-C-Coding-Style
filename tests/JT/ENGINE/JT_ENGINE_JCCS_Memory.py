import io
import tempfile
from pathlib import Path

from jarbin_toolkit_jartest import Assertion, JarTest

from sources.application import main
from sources.utils.sizes import MAX_MEMORY_FLOOR, MEMORY_UNITS, parse_memory_size
from sources.configs.project import GlobalConfig, ProjectConfig, memory_budget
from sources.constants import FILE_PEAK_BYTES_PER_SOURCE_BYTE, MEMORY_BASE_BYTES, PROJECT_CONFIG_VERSION, WORKER_BASE_BYTES
from sources.engine.memory import MemoryGuard, admit_workers, checkpoint, memory_guard, read_pss, refuse_large_files, run_memory
from sources.enums import ExitCode
from sources.errors.environment import MemoryLimitError
from sources.services import Services
from tests.JT.helpers import suite_exit_code


# A file of the test projects (a clean C file is not needed: the budget is what is checked).
SOURCE: str = "int main(void)\n{\n    return 0;\n}\n"


def _expect_memory_error(action: object) -> str:
    """
        Run an action that must raise MemoryLimitError.

        Parameters
        ----------
        action : object
            A callable without arguments.

        Returns
        ----------
        str
            The message of the error ("" when nothing was raised: the assertion fails).
    """
    try:
        action()  # type: ignore[operator]
    except MemoryLimitError as error:
        return str(error)
    Assertion(False, "MemoryLimitError not raised")
    return ""


def JT_memory_size_parsing() -> None:
    """
        Plan 38 MEM-07: sizes in K, M and G (base 1024, any case, fractions), empty and `none` mean no limit; a text
        that is not a size or a size below the floor is refused with its reason.

        Returns
        ----------
        None
            Nothing.
    """
    Assertion.eq([parse_memory_size(text) for text in ("768M", "1G", "1.5g", "262144K", "", " none ", "NONE")],
                 [768 * MEMORY_UNITS["M"], MEMORY_UNITS["G"], int(1.5 * MEMORY_UNITS["G"]), MAX_MEMORY_FLOOR, None, None, None], "sizes")
    for text, reason in (("abc", "is not a memory size"), ("1024", "is not a memory size"), ("100M", "below the smallest budget"), ("-1G", "is not a memory size")):
        try:
            parse_memory_size(text)
            Assertion(False, f"{text} accepted")
        except ValueError as error:
            Assertion(reason in str(error), f"{text}: {error}")


def JT_memory_budget_sources() -> None:
    """
        Plan 38 MEM-07: `--max-memory` wins over both files (`none` lifts them), the project wins over the global
        config, and nothing set means no limit.

        Returns
        ----------
        None
            Nothing.
    """
    project: ProjectConfig = ProjectConfig(max_memory=MEMORY_UNITS["G"])
    global_config: GlobalConfig = GlobalConfig(max_memory=2 * MEMORY_UNITS["G"])
    Assertion.eq(memory_budget(project, global_config), MEMORY_UNITS["G"], "project")
    Assertion.eq(memory_budget(ProjectConfig(), global_config), 2 * MEMORY_UNITS["G"], "global")
    Assertion.eq(memory_budget(project, global_config, "512M"), 512 * MEMORY_UNITS["M"], "flag")
    Assertion.eq(memory_budget(project, global_config, "none"), None, "flag none")
    Assertion.eq(memory_budget(ProjectConfig(), GlobalConfig()), None, "no limit")


def JT_memory_admission_and_refusal() -> None:
    """
        Plan 38 MEM-08: the worker count fits the budget (each worker costs its base and the estimate of the largest
        file, at least one worker, never more than asked); a file whose estimate alone exceeds the budget left after
        the base of the process is refused with its path and the budget.

        Returns
        ----------
        None
            Nothing.
    """
    each: int = WORKER_BASE_BYTES + 100_000 * FILE_PEAK_BYTES_PER_SOURCE_BYTE
    Assertion.eq(admit_workers(8, 4 * each + 100, 100, 100_000), 4, "four fit")
    Assertion.eq(admit_workers(8, 100 * each, 0, 100_000), 8, "never more than asked")
    Assertion.eq(admit_workers(8, each // 2, 0, 100_000), 1, "at least one")
    Assertion.eq(admit_workers(1, each // 2, 0, 100_000), 1, "one asked")
    budget: int = MEMORY_BASE_BYTES + 10 * MEMORY_UNITS["M"]
    refuse_large_files([("small.c", 1000)], budget)
    message: str = _expect_memory_error(lambda: refuse_large_files([("small.c", 1000), ("big.c", MEMORY_UNITS["M"])], budget))
    Assertion("big.c needs about" in message and "more than [jccs] max_memory" in message, message)


def JT_memory_guard_stop() -> None:
    """
        Plan 38 MEM-08: the guard samples the measure, keeps the peak, stops past 95 % of the budget, and `checkpoint`
        raises inside `memory_guard` only; without a budget there is no guard. On Linux, `read_pss` of this process and
        `run_memory` give a positive size.

        Returns
        ----------
        None
            Nothing.
    """
    values: list[int] = [100, 960]
    guard: MemoryGuard = MemoryGuard(1000, measure=lambda: values[0])
    guard.sample()
    Assertion(not guard.stopped and guard.peak == 100, "under the budget")
    values[0] = 960
    guard.sample()
    Assertion(guard.stopped and guard.peak == 960, "past 95 %")
    measure: list[int] = [10]
    with memory_guard(1000, measure=lambda: measure[0]) as active:
        checkpoint()
        measure[0] = 999
        Assertion(active is not None, "guard")
        active.sample()  # type: ignore[union-attr]
        message: str = _expect_memory_error(checkpoint)
        Assertion("near its budget" in message, message)
    checkpoint()
    with memory_guard(None) as none:
        Assertion(none is None, "no guard without budget")
    if Path("/proc/self/smaps_rollup").exists():
        import os

        Assertion((read_pss(os.getpid()) or 0) > 0 and run_memory() > 0, "measures")


def JT_memory_command_line() -> None:
    """
        Plan 38 MEM-07 and MEM-08 through `jccs check`: an invalid `--max-memory` is exit 2, an invalid
        `[jccs] max_memory` exit 3, a project within its budget runs as usual, a budget smaller than one file is exit 4
        with the reason (a file of a checked language, analysed for its checks or its facts; never a file of no
        language), an invalid global budget is ignored, and the schema of `jccs.ini` is 8.

        Returns
        ----------
        None
            Nothing.
    """
    Assertion.eq(PROJECT_CONFIG_VERSION, 8, "schema")
    with tempfile.TemporaryDirectory() as directory:
        root: Path = Path(directory).resolve()
        (root / ".git").mkdir()
        (root / "a.c").write_text(SOURCE, encoding="utf-8")

        def run(argv: list[str]) -> tuple[int, str]:
            """
                Run `jccs check` quietly in the project.

                Parameters
                ----------
                argv : list[str]
                    Extra arguments.

                Returns
                ----------
                tuple[int, str]
                    Exit code and standard error.
            """
            err: io.StringIO = io.StringIO()
            code: int = main(["check", "--no-color", "--no-log", "--no-history", "-s", *argv], Services(io.StringIO(), io.StringIO(), err, {}, root, addon_candidates=()))
            return code, err.getvalue()

        code, err = run(["--max-memory", "12"])
        Assertion(code == int(ExitCode.USAGE) and "is not a memory size" in err, f"flag: {code} {err}")
        code, err = run(["--max-memory", "100M"])
        Assertion(code == int(ExitCode.USAGE) and "below the smallest budget" in err, f"floor: {code} {err}")
        code, err = run(["--max-memory", "2G"])
        Assertion.eq(code, int(ExitCode.FINDINGS), f"within the budget: {err}")
        (root / ".JCCS").mkdir(exist_ok=True)
        (root / ".JCCS" / "jccs.ini").write_text("[jccs]\nmax_memory = lots\n", encoding="utf-8")
        code, err = run([])
        Assertion(code == int(ExitCode.CONFIG) and "Invalid max_memory" in err, f"file: {code} {err}")
        code, err = run(["--max-memory", "none"])
        Assertion(code == int(ExitCode.CONFIG), "the file is read even when the flag lifts it")
        (root / ".JCCS" / "jccs.ini").write_text("[jccs]\nmax_memory = 256M\n", encoding="utf-8")
        (root / "big.c").write_text("int x;\n" * 300_000, encoding="utf-8")
        (root / ".JCCS" / "jccs.ini").write_text("[jccs]\nmax_memory = 256M\nmax_file_size = 4194304\n", encoding="utf-8")
        code, err = run([])
        Assertion(code == int(ExitCode.ENVIRONMENT) and "big.c needs about" in err and "max_memory = 256 MB" in err, f"refusal: {code} {err}")
        code, err = run(["a.c"])
        Assertion(code == int(ExitCode.ENVIRONMENT) and "big.c needs about" in err, f"a file analysed for its facts is refused too: {code} {err}")
        (root / "notes.txt").write_text("x" * 3_000_000, encoding="utf-8")
        (root / "big.c").unlink()
        code, err = run([])
        Assertion.eq(code, int(ExitCode.FINDINGS), f"a file of no language is never refused: {err}")
        global_dir: Path = root / "global"
        global_dir.mkdir()
        (global_dir / "config.ini").write_text("[jccs]\nmax_memory = lots\n", encoding="utf-8")
        (root / ".JCCS" / "jccs.ini").write_text("[jccs]\n", encoding="utf-8")
        err_stream: io.StringIO = io.StringIO()
        code = main(["check", "--no-color", "--no-log", "--no-history", "-s"], Services(io.StringIO(), io.StringIO(), err_stream, {"JCCS_GLOBAL_DIR": str(global_dir)}, root,
                                                                                  addon_candidates=()))
        Assertion.eq(code, int(ExitCode.FINDINGS), f"an invalid global budget never stops a check: {err_stream.getvalue()}")


# ---------------------------------------------------------------------------
# Run
# ---------------------------------------------------------------------------

# Test group of sources/engine/memory.py and the memory budget (plan 38).
JTT_JCCS_ENGINE_Memory: JarTest = JarTest()
JTT_JCCS_ENGINE_Memory.fetch()

if __name__ == "__main__":
    JTT_EXIT_CODE: int = JTT_JCCS_ENGINE_Memory.run()
    raise SystemExit(JTT_EXIT_CODE or suite_exit_code(JTT_JCCS_ENGINE_Memory))
