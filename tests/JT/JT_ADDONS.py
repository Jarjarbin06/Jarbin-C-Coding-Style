from jarbin_toolkit_jartest import JarTest

from .helpers import suite_exit_code

from .ADDONS.JT_ADDONS_JCCS_Versions import JTT_JCCS_ADDONS_Versions
from .ADDONS.JT_ADDONS_JCCS_Discovery import JTT_JCCS_ADDONS_Discovery
from .ADDONS.JT_ADDONS_JCCS_Loader import JTT_JCCS_ADDONS_Loader
from .ADDONS.JT_ADDONS_JCCS_AddonSet import JTT_JCCS_ADDONS_AddonSet
from .ADDONS.JT_ADDONS_JCCS_Config import JTT_JCCS_ADDONS_Config
from .ADDONS.JT_ADDONS_JCCS_Fixtures import JTT_JCCS_ADDONS_Fixtures
from .ADDONS.JT_ADDONS_JCCS_NativeSuppressions import JTT_JCCS_ADDONS_NativeSuppressions


# ---------------------------------------------------------------------------
# Run
# ---------------------------------------------------------------------------

# Test group of sources/addons/ (plan 18): versions, discovery, loader, addon set, and the schema 3 configuration.
JTT_JCCS_ADDONS: JarTest = JarTest()
JTT_JCCS_ADDONS.fetch()

if __name__ == "__main__":
    JTT_EXIT_CODE: int = JTT_JCCS_ADDONS.run()
    raise SystemExit(JTT_EXIT_CODE or suite_exit_code(JTT_JCCS_ADDONS))
