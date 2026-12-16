from collections.abc import Callable
from typing import Any

from jarbin_toolkit_jartest import Assertion, JarTest

from tests.JT.DOCTOR.faults import FAULTS, LEVEL_AUTO, LEVEL_CONFIRM, Fault
from tests.JT.DOCTOR.sandbox import Sandbox, sandbox
from tests.JT.helpers import suite_exit_code


# Path prefix of the repair log `doctor --fix` writes (relative to the sandbox root): always allowed to appear.
LOG_PREFIX: str = "home/.JCCS-global/logs"

# Suffixes a file moved aside or backed up by a repair carries (plan 29, section 3).
KEPT_COPY_MARKERS: tuple[str, ...] = (".corrupt-", ".bak-")


def _changed(before: dict[str, tuple[str, int, str]], after: dict[str, tuple[str, int, str]]) -> list[str]:
    """
        Paths created, removed or changed between two trees of a sandbox.

        Parameters
        ----------
        before : dict[str, tuple[str, int, str]]
            First tree (`Sandbox.tree`).
        after : dict[str, tuple[str, int, str]]
            Second tree.

        Returns
        ----------
        list[str]
            The paths, sorted.
    """
    return sorted(path for path in set(before) | set(after) if before.get(path) != after.get(path))


def _lost(before: dict[str, tuple[str, int, str]], after: dict[str, tuple[str, int, str]]) -> list[str]:
    """
        Files that disappeared without a copy moved aside or backed up next to them, or next to a folder that holds
        them (a journal moved aside whole).

        Parameters
        ----------
        before : dict[str, tuple[str, int, str]]
            First tree.
        after : dict[str, tuple[str, int, str]]
            Second tree.

        Returns
        ----------
        list[str]
            The lost files.
    """
    gone: list[str] = [path for path, entry in before.items() if path not in after and entry[0] == "file"]

    def kept(path: str) -> bool:
        parts: list[str] = path.split("/")
        prefixes: list[str] = ["/".join(parts[:index]) for index in range(1, len(parts) + 1)]
        return any(other.startswith(prefix + marker) for prefix in prefixes for other in after for marker in KEPT_COPY_MARKERS)

    return [path for path in gone if not kept(path)]


def _run_fault(fault: Fault) -> None:
    """
        The four steps of plan 29 section 6.1 for one fault: detection without a write, repair (or no change for a
        hint), idempotence, and a tree diff limited to the declared paths with nothing lost. A `confirm` repair is
        never run by `--fix -y`, and runs after a `y` on a terminal, with its fake installer call.

        Parameters
        ----------
        fault : Fault
            The fault.

        Returns
        ----------
        None
            Nothing.
    """
    flags: tuple[str, ...] = ("--online",) if fault.check == "install.update" else ()
    with sandbox(fault.apply) as box:
        before: dict[str, tuple[str, int, str]] = box.tree()
        check: dict[str, Any] | None = box.doctor(*flags).get(fault.check)
        Assertion(check is not None, f"{fault.id}: no {fault.check} result")
        if check is None:
            return
        Assertion.eq(check["status"], fault.status, f"{fault.id}: status ({check['message']})")
        Assertion(fault.message in check["message"], f"{fault.id}: message {check['message']!r} lacks {fault.message!r}")
        Assertion.eq((check["level"], check["fixable"]), (fault.level, fault.level == LEVEL_AUTO), f"{fault.id}: level")
        Assertion.eq(_changed(before, box.tree()), [], f"{fault.id}: doctor without --fix wrote files")
        if fault.level not in (LEVEL_AUTO, LEVEL_CONFIRM):
            code, _, err = box.fix()
            Assertion.eq(_changed(before, box.tree()), [], f"{fault.id}: --fix changed something for a hint ({err.strip()})")
            return
        if fault.level == LEVEL_CONFIRM:
            code, _, err = box.fix()
            installers: dict[str, list[list[str]]] = {name: box.recorded(name) for name in ("uv", "pipx", "make")}
            Assertion.eq((_changed(before, box.tree()), {name: calls for name, calls in installers.items() if calls}), ([], {}),
                         f"{fault.id}: --fix -y ran a confirm repair ({err.strip()})")
            Assertion("needs a terminal" in err, f"{fault.id}: the confirm repair was not listed: {err!r}")
            code, out, err = box.fix_asking("y")
            if fault.installer is not None:
                Assertion.eq(box.recorded(fault.installer[0]), [list(fault.installer[1:])], f"{fault.id}: installer call")
        else:
            code, out, err = box.fix()
        after: dict[str, tuple[str, int, str]] = box.tree()
        Assertion(fault.repaired is not None and fault.repaired(box), f"{fault.id}: not repaired ({err.strip()})")
        repaired: dict[str, Any] = box.doctor()[fault.check]
        Assertion.eq(repaired["status"], "ok", f"{fault.id}: still {repaired['status']} after --fix: {repaired['message']}")
        outside: list[str] = [path for path in _changed(before, after) if not path.startswith((*fault.changes, LOG_PREFIX))]
        Assertion.eq(outside, [], f"{fault.id}: the repair changed undeclared paths")
        Assertion.eq(_lost(before, after), [], f"{fault.id}: files removed without a copy")
        code, _, err = box.fix_asking("y")
        Assertion.eq((err.strip(), _changed(after, box.tree())), ("Nothing to repair.", []), f"{fault.id}: a second --fix repaired again")


def _fault_test(fault: Fault) -> Callable[[], None]:
    """
        The JarTest function of one fault.

        Parameters
        ----------
        fault : Fault
            The fault.

        Returns
        ----------
        Callable[[], None]
            The test.
    """
    def test() -> None:
        _run_fault(fault)

    test.__name__ = f"JT_fault_{fault.id}"
    test.__doc__ = f"Fault `{fault.id}`: `{fault.check}` is {fault.status} ({fault.level or 'no level'}); detected, then repaired or left alone."
    return test


def JT_baseline_healthy() -> None:
    """
        The sandbox before any fault: every check is `ok` or `skipped`, and `--fix` has nothing to repair and writes
        nothing.

        Returns
        ----------
        None
            Nothing.
    """
    with sandbox() as box:
        before: dict[str, tuple[str, int, str]] = box.tree()
        problems: dict[str, str] = {check_id: check["message"] for check_id, check in box.doctor().items() if check["status"] not in ("ok", "skipped")}
        Assertion.eq(problems, {}, "a healthy sandbox has problems")
        code, _, err = box.fix()
        Assertion.eq((code, err.strip(), _changed(before, box.tree())), (0, "Nothing to repair.", []), "--fix on a healthy sandbox")


def JT_faults_combined() -> None:
    """
        Two faults at once give both results, and the repair of one never hides the other; no `.JCCS/` skips the other
        project checks.

        Returns
        ----------
        None
            Nothing.
    """
    by_id: dict[str, Fault] = {fault.id: fault for fault in FAULTS}

    def both(box: Sandbox) -> None:
        by_id["cache_corrupt"].apply(box)
        by_id["custom_rule_invalid"].apply(box)

    with sandbox(both) as box:
        checks: dict[str, Any] = box.doctor()
        Assertion.eq((checks["project.cache"]["status"], checks["project.rules"]["status"]), ("warning", "error"), "both faults reported")
        box.fix()
        checks = box.doctor()
        Assertion.eq((checks["project.cache"]["status"], checks["project.rules"]["status"]), ("ok", "error"), "the hint survives the repair")
    with sandbox(by_id["no_project_directory"].apply) as box:
        project: dict[str, str] = {check_id: check["status"] for check_id, check in box.doctor().items() if check_id.startswith("project.")}
        Assertion.eq({status for check_id, status in project.items() if check_id != "project.directory"}, {"skipped"}, f"project checks: {project}")


for _fault in FAULTS:
    globals()[f"JT_fault_{_fault.id}"] = _fault_test(_fault)


# ---------------------------------------------------------------------------
# Run
# ---------------------------------------------------------------------------

# Test group of the doctor fault catalogue (plan 29, section 6.1).
JTT_JCCS_DOCTOR_Faults: JarTest = JarTest()
JTT_JCCS_DOCTOR_Faults.fetch()

if __name__ == "__main__":
    JTT_EXIT_CODE: int = JTT_JCCS_DOCTOR_Faults.run()
    raise SystemExit(JTT_EXIT_CODE or suite_exit_code(JTT_JCCS_DOCTOR_Faults))
