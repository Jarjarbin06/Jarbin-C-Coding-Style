from jarbin_toolkit_jartest import JarTest

from .helpers import suite_exit_code

from .FIXERS.JT_FIXERS_JCCS_Fixers import JTT_JCCS_FIXERS_Fixers
from .FIXERS.JT_FIXERS_JCCS_Registry import JTT_JCCS_FIXERS_Registry


# ---------------------------------------------------------------------------
# Run
# ---------------------------------------------------------------------------

# Test group of the fixers.
JTT_JCCS_FIXERS: JarTest = JarTest()
JTT_JCCS_FIXERS.fetch()

if __name__ == "__main__":
    JTT_EXIT_CODE: int = JTT_JCCS_FIXERS.run()
    raise SystemExit(JTT_EXIT_CODE or suite_exit_code(JTT_JCCS_FIXERS))
