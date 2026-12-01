from jarbin_toolkit_jartest import JarTest

from .helpers import suite_exit_code

from .ENGINE.JT_ENGINE_JCCS_Plan import JTT_JCCS_ENGINE_Plan
from .ENGINE.JT_ENGINE_JCCS_Runner import JTT_JCCS_ENGINE_Runner
from .ENGINE.JT_ENGINE_JCCS_Examples import JTT_JCCS_ENGINE_Examples
from .ENGINE.JT_ENGINE_JCCS_Project import JTT_JCCS_ENGINE_Project


# ---------------------------------------------------------------------------
# Run
# ---------------------------------------------------------------------------

# Test group of sources/engine/ and sources/configs/project.py.
JTT_JCCS_ENGINE: JarTest = JarTest()
JTT_JCCS_ENGINE.fetch()

if __name__ == "__main__":
    JTT_EXIT_CODE: int = JTT_JCCS_ENGINE.run()
    raise SystemExit(JTT_EXIT_CODE or suite_exit_code(JTT_JCCS_ENGINE))
