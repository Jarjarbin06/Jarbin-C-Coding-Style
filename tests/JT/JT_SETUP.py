from jarbin_toolkit_jartest import JarTest

from .helpers import suite_exit_code

from .SETUP.JT_SETUP_JCCS_Presets import JTT_JCCS_SETUP_Presets
from .SETUP.JT_SETUP_JCCS_Hooks import JTT_JCCS_SETUP_Hooks
from .SETUP.JT_SETUP_JCCS_PreCommit import JTT_JCCS_SETUP_PreCommit
from .SETUP.JT_SETUP_JCCS_NoticeBlock import JTT_JCCS_SETUP_NoticeBlock


# ---------------------------------------------------------------------------
# Run
# ---------------------------------------------------------------------------

# Test group of the project setup internals: presets, git hook, pre-commit merge, root .gitignore, wizard.
JTT_JCCS_SETUP: JarTest = JarTest()
JTT_JCCS_SETUP.fetch()

if __name__ == "__main__":
    JTT_EXIT_CODE: int = JTT_JCCS_SETUP.run()
    raise SystemExit(JTT_EXIT_CODE or suite_exit_code(JTT_JCCS_SETUP))
