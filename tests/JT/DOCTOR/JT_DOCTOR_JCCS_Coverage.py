import re
from pathlib import Path
from typing import Any

from jarbin_toolkit_jartest import Assertion, JarTest

from sources.constants import DOCTOR_CHECK_IDS
from tests.JT.DOCTOR.faults import FAULTS, LEVEL_AUTO, LEVEL_CONFIRM, UNBREAKABLE, check_pattern
from tests.JT.DOCTOR.sandbox import sandbox
from tests.JT.helpers import suite_exit_code


# Root of the repository (the doctor module and the test documentation are read).
REPOSITORY: Path = Path(__file__).resolve().parents[3]

# Check IDs written as literals in the doctor module (`_result("project.cache", ...)`).
LITERAL_ID: re.Pattern[str] = re.compile(r'_result\(\s*"([a-z_]+\.[a-z_.]+)"')


def _seen() -> dict[str, set[str]]:
    """
        Every check of a healthy sandbox and of each fault, as `DOCTOR_CHECK_IDS` patterns, with the repair levels
        (`auto`, `confirm`) runs gave it.

        Returns
        ----------
        dict[str, set[str]]
            Pattern -> levels seen (`hint` and None left out).
    """
    seen: dict[str, set[str]] = {}

    def add(checks: dict[str, Any]) -> None:
        for check_id, check in checks.items():
            if check.get("deprecated"):
                continue
            pattern: str = check_pattern(check_id)
            seen.setdefault(pattern, set())
            if check["level"] in (LEVEL_AUTO, LEVEL_CONFIRM):
                seen[pattern].add(check["level"])

    with sandbox() as box:
        add(box.doctor())
    for fault in FAULTS:
        with sandbox(fault.apply) as box:
            add(box.doctor("--online") if fault.check == "install.update" else box.doctor())
    return seen


def JT_coverage_ids_match_code() -> None:
    """
        `DOCTOR_CHECK_IDS` is the list of checks the code gives: every ID a run produces is in it, every entry is
        produced by a run, and every literal ID of `sources/setup/doctor.py` is in it.

        Returns
        ----------
        None
            Nothing.
    """
    seen: dict[str, bool] = _seen()
    Assertion.eq(sorted(set(seen) - set(DOCTOR_CHECK_IDS)), [], "checks missing from DOCTOR_CHECK_IDS")
    Assertion.eq(sorted(set(DOCTOR_CHECK_IDS) - set(seen)), [], "DOCTOR_CHECK_IDS entries no run produced")
    literals: set[str] = set(LITERAL_ID.findall((REPOSITORY / "sources" / "setup" / "doctor.py").read_text(encoding="utf-8")))
    Assertion.eq(sorted(literals - set(DOCTOR_CHECK_IDS)), [], "literal IDs of doctor.py missing from DOCTOR_CHECK_IDS")


def JT_coverage_every_check_has_a_fault() -> None:
    """
        Every check has a fault, or a reason in `UNBREAKABLE` (never both); every fault names a known check; every
        check a run gives an `auto` or `confirm` repair has a fault of that level with its repaired state.

        Returns
        ----------
        None
            Nothing.
    """
    faulted: set[str] = {check_pattern(fault.check) for fault in FAULTS}
    Assertion.eq(sorted(set(DOCTOR_CHECK_IDS) - faulted - set(UNBREAKABLE)), [], "checks without a fault")
    Assertion.eq(sorted(faulted & set(UNBREAKABLE)), [], "checks both faulted and unbreakable")
    Assertion.eq(sorted(faulted - set(DOCTOR_CHECK_IDS)), [], "faults of unknown checks")
    seen: dict[str, set[str]] = _seen()
    for level in (LEVEL_AUTO, LEVEL_CONFIRM):
        repaired: set[str] = {check_pattern(fault.check) for fault in FAULTS if fault.level == level and fault.repaired is not None}
        repairable: set[str] = {pattern for pattern, levels in seen.items() if level in levels}
        Assertion.eq(sorted(repairable - repaired), [], f"checks with {level} repairs and no {level} fault")


def JT_coverage_faults_documented() -> None:
    """
        Fault IDs are unique, and each one is listed in `devs/docs/tests.md`.

        Returns
        ----------
        None
            Nothing.
    """
    ids: list[str] = [fault.id for fault in FAULTS]
    Assertion.eq(sorted({item for item in ids if ids.count(item) > 1}), [], "duplicate fault IDs")
    text: str = (REPOSITORY / "devs" / "docs" / "tests.md").read_text(encoding="utf-8")
    Assertion.eq([item for item in ids if f"`{item}`" not in text], [], "faults missing from devs/docs/tests.md")


# ---------------------------------------------------------------------------
# Run
# ---------------------------------------------------------------------------

# Test group of the coverage of the doctor fault catalogue (plan 29, section 6.1).
JTT_JCCS_DOCTOR_Coverage: JarTest = JarTest()
JTT_JCCS_DOCTOR_Coverage.fetch()

if __name__ == "__main__":
    JTT_EXIT_CODE: int = JTT_JCCS_DOCTOR_Coverage.run()
    raise SystemExit(JTT_EXIT_CODE or suite_exit_code(JTT_JCCS_DOCTOR_Coverage))
