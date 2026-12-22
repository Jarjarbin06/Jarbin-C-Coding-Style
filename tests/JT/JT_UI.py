import importlib
import importlib.util
import os
import pkgutil
from pathlib import Path

from jarbin_toolkit_jartest import Assertion, JarTest

from .helpers import suite_exit_code


# Groups that never need Textual (ui/11 UIQ-02): they run in every environment with the development suite.
TEXTUAL_FREE_GROUPS: frozenset[str] = frozenset({"JT_UI_JCCS_Keymap", "JT_UI_JCCS_JobsModel", "JT_UI_JCCS_ConsoleRunner", "JT_UI_JCCS_Coverage"})

# Groups left out by the archive test of plan 33 (`JCCS_TESTS_SKIP_UI_GROUPS`, comma-separated module names).
SKIPPED_GROUPS: frozenset[str] = frozenset(name.strip() for name in os.environ.get("JCCS_TESTS_SKIP_UI_GROUPS", "").split(",") if name.strip())

# Whether Textual is installed (the `[ui]` extra, in the dev dependency group).
TEXTUAL_PRESENT: bool = importlib.util.find_spec("textual") is not None


def _load_groups() -> None:
    """
        Import every `tests/JT/UI/JT_UI_JCCS_<Name>.py` group (ui/11 section 3.2): Textual groups only when Textual
        is installed. Their JarTest objects become names of this module, so `fetch` collects them.

        Returns
        ----------
        None
            Nothing.
    """
    folder: Path = Path(__file__).parent / "UI"
    for module in sorted(pkgutil.iter_modules([str(folder)]), key=lambda item: item.name):
        if not module.name.startswith("JT_UI_JCCS_"):
            continue
        if (not TEXTUAL_PRESENT and module.name not in TEXTUAL_FREE_GROUPS) or module.name in SKIPPED_GROUPS:
            continue
        loaded = importlib.import_module(f"{__package__}.UI.{module.name}")
        group: str = "JTT_JCCS_UI_" + module.name.removeprefix("JT_UI_JCCS_")
        globals()[group] = getattr(loaded, group)


_load_groups()

if not TEXTUAL_PRESENT:
    def JT_ui_group_skipped() -> None:
        """
            Without Textual, only the groups that do not need it run.

            Returns
            ----------
            None
                Nothing.
        """
        Assertion(True, "UI group skipped: textual not installed")


# ---------------------------------------------------------------------------
# Run
# ---------------------------------------------------------------------------

# Test group of `jccs ui` (sources/ui/, ui/11).
JTT_JCCS_UI: JarTest = JarTest()
JTT_JCCS_UI.fetch()

if __name__ == "__main__":
    JTT_EXIT_CODE: int = JTT_JCCS_UI.run()
    raise SystemExit(JTT_EXIT_CODE or suite_exit_code(JTT_JCCS_UI))
