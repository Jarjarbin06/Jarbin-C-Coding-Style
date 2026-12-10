from jarbin_toolkit_jartest import JarTest

from .helpers import suite_exit_code

from .API.JT_API_JCCS_Surface import JTT_JCCS_API_Surface
from .API.JT_API_JCCS_Addon import JTT_JCCS_API_Addon
from .API.JT_API_JCCS_Testing import JTT_JCCS_API_Testing


# ---------------------------------------------------------------------------
# Run
# ---------------------------------------------------------------------------

# Test group of jccs_api/ (plan 19): public surface, manifest objects and addon errors, test kit and rule pages.
JTT_JCCS_API: JarTest = JarTest()
JTT_JCCS_API.fetch()

if __name__ == "__main__":
    JTT_EXIT_CODE: int = JTT_JCCS_API.run()
    raise SystemExit(JTT_EXIT_CODE or suite_exit_code(JTT_JCCS_API))
