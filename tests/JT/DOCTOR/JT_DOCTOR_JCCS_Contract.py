from collections.abc import Callable
from pathlib import Path

from jarbin_toolkit_jartest import Assertion, JarTest

from sources.constants import CACHE_FILE_NAME, PROJECT_DIRECTORY_NAME
from sources.enums import ExitCode
from tests.JT.DOCTOR.faults import FAULTS, Fault
from tests.JT.DOCTOR.JT_DOCTOR_JCCS_Faults import _changed
from tests.JT.DOCTOR.sandbox import Sandbox, sandbox
from tests.JT.helpers import suite_exit_code


# Faults by ID, to combine them.
BY_ID: dict[str, Fault] = {fault.id: fault for fault in FAULTS}


def _faults(*ids: str) -> Callable[[Sandbox], None]:
    """
        A setup that applies several faults in order.

        Parameters
        ----------
        *ids : str
            Fault IDs.

        Returns
        ----------
        Callable[[Sandbox], None]
            The setup.
    """
    def apply(box: Sandbox) -> None:
        for fault_id in ids:
            BY_ID[fault_id].apply(box)

    return apply


def JT_contract_fix_needs_terminal_or_yes() -> None:
    """
        `--fix` without a terminal and without `-y` stops with exit code 2 and changes nothing; a declined answer
        prints `Nothing repaired.` and changes nothing (plan 16, section 4.7; plan 29, section 3).

        Returns
        ----------
        None
            Nothing.
    """
    with sandbox(_faults("cache_corrupt")) as box:
        before = box.tree()
        code, _, err = box.run(["--no-color", "doctor", "--offline", "--fix"])
        Assertion.eq((code, "needs a terminal" in err, _changed(before, box.tree())), (int(ExitCode.USAGE), True, []), f"no terminal: {err}")
        code, _, err = box.run(["--no-color", "doctor", "--offline", "--fix"], answer="n")
        Assertion.eq(("Nothing repaired." in err, _changed(before, box.tree())), (True, []), f"declined: {err}")
        code, _, err = box.run(["--no-color", "doctor", "--offline", "--fix"], answer="y")
        Assertion("move" in err and box.doctor()["project.cache"]["status"] == "ok", f"accepted: {err}")


def JT_contract_failing_repair_reported() -> None:
    """
        A repair that fails (the cache folder is read-only, so the corrupt cache cannot be moved) is reported, keeps its
        file, and does not stop the other repair; the log names both results.

        Returns
        ----------
        None
            Nothing.
    """
    with sandbox(_faults("cache_corrupt", "global_mode_open")) as box:
        folder: Path = box.project / PROJECT_DIRECTORY_NAME / "cache"
        folder.chmod(0o555)
        try:
            code, _, err = box.fix()
        finally:
            folder.chmod(0o755)
        Assertion("repair failed: move" in err, f"failure not reported: {err}")
        Assertion((folder / CACHE_FILE_NAME).is_file(), "the corrupt cache disappeared")
        Assertion.eq(box.global_dir.stat().st_mode & 0o777, 0o700, "the other repair did not run")
        logs: list[Path] = sorted((box.global_dir / "logs").glob("doctor-*.log"))
        Assertion.eq(len(logs), 1, "one log")
        if logs:
            lines: list[str] = logs[0].read_text(encoding="utf-8").splitlines()
            Assertion.eq(sorted(line.split()[0] for line in lines), ["done", "failed"], f"log: {lines}")


def JT_contract_foreign_files_untouched() -> None:
    """
        A git hook JCCS did not write is reported as such, never fixable, and `--fix` leaves it as it is.

        Returns
        ----------
        None
            Nothing.
    """
    def foreign(box: Sandbox) -> None:
        hook: Path = box.project / ".git" / "hooks" / "pre-commit"
        hook.parent.mkdir(parents=True, exist_ok=True)
        hook.write_text("#!/bin/sh\nmake lint\n", encoding="utf-8")
        hook.chmod(0o755)

    with sandbox(foreign) as box:
        check = box.doctor()["project.hooks"]
        Assertion.eq((check["status"], check["fixable"], check["message"]), ("ok", False, "git hook not written by jccs (not checked)"), "foreign hook")
        before = box.tree()
        box.fix()
        Assertion.eq(_changed(before, box.tree()), [], "--fix touched a foreign hook")


def JT_contract_doctor_writes_nothing_with_stores() -> None:
    """
        With a result cache and a history store written by `jccs check`, `doctor` writes nothing: SQLite files are
        opened immutable, so no `-wal` or `-shm` file appears next to them (found by plan 29 M2).

        Returns
        ----------
        None
            Nothing.
    """
    with sandbox() as box:
        box.run(["--no-color", "check"])
        before = box.tree()
        checks = box.doctor()
        Assertion.eq((checks["project.cache"]["status"], checks["global.history"]["status"]), ("ok", "ok"), "stores healthy")
        Assertion.eq(_changed(before, box.tree()), [], "doctor wrote next to the stores")


def JT_contract_addon_copies_through_links() -> None:
    """
        One addon seen twice through a link (`lib64` -> `lib` in a virtual environment) is one copy, not two (found by
        plan 29 M3 on a Fedora virtual environment).

        Returns
        ----------
        None
            Nothing.
    """
    import sources.setup.doctor as doctor_module
    from tests.JT.DOCTOR.faults import _FakeDistribution, _installed_addon

    def linked(box: Sandbox) -> None:
        _installed_addon("linked")(box)
        lib: Path = box.root / "venv" / "lib"
        lib.mkdir(parents=True)
        (box.root / "venv" / "lib64").symlink_to(lib)
        distribution: str = box.addons[0].distribution
        box.patches.append((doctor_module, "_distributions", lambda: [_FakeDistribution(distribution, f"{box.root}/venv/lib/"),
                                                                      _FakeDistribution(distribution, f"{box.root}/venv/lib64/")]))

    with sandbox(linked) as box:
        check = box.doctor()["addons.linked.copies"]
        Assertion.eq((check["status"], check["message"]), ("ok", "one copy"), "a link counted as a second copy")


def JT_contract_confirm_needs_an_answer() -> None:
    """
        A `confirm` repair (an installer) runs only after its own `y` on a terminal: `n` skips it, `--no-install`
        does not offer it, and `--no-install` without `--fix` is a usage error (plan 29, section 5).

        Returns
        ----------
        None
            Nothing.
    """
    with sandbox(_faults("dependency_missing")) as box:
        code, _, err = box.fix_asking("n")
        Assertion.eq((box.recorded("uv"), "skipped: run uv sync" in err), ([], True), f"declined: {err}")
        code, _, err = box.run(["--no-color", "doctor", "--offline", "--fix", "--no-install"], answer="y")
        Assertion.eq((box.recorded("uv"), "not offered (--no-install): run uv sync" in err), ([], True), f"--no-install: {err}")
        code, _, err = box.run(["--no-color", "doctor", "--offline", "--no-install"])
        Assertion.eq(code, int(ExitCode.USAGE), f"--no-install without --fix: {err}")


def JT_contract_installer_failure_reported() -> None:
    """
        An installer that exits with an error, or runs longer than `DOCTOR_INSTALL_TIMEOUT`, is reported as a failed
        repair with its reason (its last line naming an error, not a wrapped path after it), logged, and the check
        stays as it was.

        Returns
        ----------
        None
            Nothing.
    """
    import sources.setup.doctor as doctor_module

    with sandbox(_faults("dependency_missing")) as box:
        (box.calls / "uv.status").write_text("3\n", encoding="utf-8")
        (box.calls / "uv.py").write_text("print('error: resolution failed')\nprint('  /a/wrapped/path')\n", encoding="utf-8")
        code, _, err = box.fix_asking("y")
        Assertion("repair failed: run uv sync" in err and "exited with 3: error: resolution failed" in err, f"failure: {err}")
        logs: list[Path] = sorted((box.global_dir / "logs").glob("doctor-*.log"))
        Assertion(len(logs) == 1 and logs[0].read_text(encoding="utf-8").startswith("failed  install.dependencies"), "failure not logged")
    with sandbox(_faults("dependency_missing")) as box:
        (box.calls / "uv.py").write_text("import time\ntime.sleep(5)\n", encoding="utf-8")
        box.patches.append((doctor_module, "DOCTOR_INSTALL_TIMEOUT", 0.5))
        code, _, err = box.fix_asking("y")
        Assertion("timed out after 0.5 s" in err, f"timeout: {err}")


def JT_contract_history_records_after_repair() -> None:
    """
        After `--fix` on a history store whose `-wal` and `-shm` files were left read-only, `jccs check` records its run
        again, without the `history not recorded` warning (incident of 2026-12-16, plan 29 section 6.2).

        Returns
        ----------
        None
            Nothing.
    """
    with sandbox(_faults("history_sidecars_read_only")) as box:
        _, _, err = box.run(["--no-color", "check", "--no-cache"])
        Assertion("history not recorded" in err, f"the fault does not break the history: {err}")
        box.fix()
        _, _, err = box.run(["--no-color", "check", "--no-cache"])
        Assertion("history not recorded" not in err, f"still not recorded after --fix: {err}")


# ---------------------------------------------------------------------------
# Run
# ---------------------------------------------------------------------------

# Test group of the repair contract of `jccs doctor --fix` (plan 29, section 3; R2 cases come with milestone M4).
JTT_JCCS_DOCTOR_Contract: JarTest = JarTest()
JTT_JCCS_DOCTOR_Contract.fetch()

if __name__ == "__main__":
    JTT_EXIT_CODE: int = JTT_JCCS_DOCTOR_Contract.run()
    raise SystemExit(JTT_EXIT_CODE or suite_exit_code(JTT_JCCS_DOCTOR_Contract))
