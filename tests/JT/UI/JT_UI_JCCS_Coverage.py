from jarbin_toolkit_jartest import Assertion, JarTest

from sources.constants import CONSOLE_ONLY, ROOT_COMMAND
from sources.ui.controls import Control, all_controls, missing_controls
from tests.JT.helpers import suite_exit_code


# Flags only the console offers (ui/00 UIC-07, plan 32 for the cache key; the baseline and changed lines got controls
# in plan 36, POLISH-03; plan 34, EDIT-05: the Maintenance action formats the whole project, the flags that narrow or
# tune one run and the editor buffer stay in the console), by command path.
CONSOLE_ONLY_FLAGS: dict[str, frozenset[str]] = {
    "check": frozenset({"silent", "super_silent", "extreme_silent", "ci", "exit_zero", "stdin", "stdin_filename", "timeout"}),
    "watch": frozenset({"no_clear"}),
    "format": frozenset({"exclude", "include", "ruleset", "parallel", "cache", "no_cache", "max_memory", "select", "ignore", "quiet", "stdin", "stdin_filename"}),
    "info": frozenset({"cache_key"}),
    "init": frozenset({"install_update_notice", "remove_update_notice"}),
}


def JT_coverage_every_flag_has_a_control() -> None:
    """
        Every command and flag of `ROOT_COMMAND` has a row in the control registry (ui/00 UIC-05).

        Returns
        ----------
        None
            Nothing.
    """
    missing: list[str] = missing_controls(ROOT_COMMAND)
    Assertion(not missing, f"{len(missing)} without a control: " + ", ".join(missing))


def JT_coverage_rows_exist() -> None:
    """
        Every row names a command and a flag that exist (no stale row after a flag is removed).

        Returns
        ----------
        None
            Nothing.
    """
    stale: list[str] = []
    for control in all_controls():
        command = ROOT_COMMAND
        for name in control.command.split():
            found = command.find_subcommand(name)
            if found is None:
                stale.append(f"{control.command} (unknown command)")
                break
            command = found
        else:
            if control.flag is not None and control.flag not in {flag.name for flag in command.flags}:
                stale.append(f"{control.command} {control.flag}")
    Assertion(not stale, "stale rows: " + ", ".join(stale))


def JT_coverage_console_only_rows() -> None:
    """
        Only the flags of UIC-07 are console only.

        Returns
        ----------
        None
            Nothing.
    """
    console: list[Control] = [control for control in all_controls() if control.control == CONSOLE_ONLY]
    unexpected: list[str] = [f"{control.command} {control.flag}" for control in console
                             if control.flag not in CONSOLE_ONLY_FLAGS.get(control.command, frozenset())]
    Assertion(not unexpected, "console-only rows outside UIC-07: " + ", ".join(unexpected))


def JT_coverage_gate_detects_gaps() -> None:
    """
        The gate reports a flag without a row.

        Returns
        ----------
        None
            Nothing.
    """
    missing: list[str] = missing_controls(ROOT_COMMAND, ())
    Assertion(any(entry.startswith("check --fail-on") for entry in missing), "check --fail-on not reported")
    Assertion("check" in missing, "check command not reported")
    Assertion(not any(entry.startswith("ui") for entry in missing), "jccs ui itself reported")


# ---------------------------------------------------------------------------
# Run
# ---------------------------------------------------------------------------

# Coverage gate of ui/00 section 4 (ui/11 section 7.1).
JTT_JCCS_UI_Coverage: JarTest = JarTest()
JTT_JCCS_UI_Coverage.fetch()

if __name__ == "__main__":
    JTT_EXIT_CODE: int = JTT_JCCS_UI_Coverage.run()
    raise SystemExit(JTT_EXIT_CODE or suite_exit_code(JTT_JCCS_UI_Coverage))
