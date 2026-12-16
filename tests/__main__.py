from jarbin_toolkit_jartest import JarTest, Context

from .JT.helpers import suite_exit_code

from .JT.JT_JCCS_Constants import JTT_JCCS_Constants
from .JT.JT_JCCS_Enums import JTT_JCCS_Enums
from .JT.JT_JCCS_Errors import JTT_JCCS_Errors

from .JT.JT_CLI import JTT_JCCS_CLI
from .JT.JT_ANALYSIS import JTT_JCCS_ANALYSIS
from .JT.JT_RULES import JTT_JCCS_RULES
from .JT.JT_ENGINE import JTT_JCCS_ENGINE
from .JT.JT_FIXERS import JTT_JCCS_FIXERS
from .JT.JT_LANG import JTT_JCCS_LANG
from .JT.JT_API import JTT_JCCS_API
from .JT.JT_ADDONS import JTT_JCCS_ADDONS
from .JT.JT_SETUP import JTT_JCCS_SETUP
from .JT.JT_DOCTOR import JTT_JCCS_DOCTOR
from .JT.JT_APPLICATION import JTT_JCCS_APPLICATION
from .JT.JT_UI import JTT_JCCS_UI


# ---------------------------------------------------------------------------
# Run
# ---------------------------------------------------------------------------

# Main test group: collects every JT_JCCS_* group imported above.
JTT_JCCS: JarTest = JarTest(
    context=Context(
        output={
            "show_context": False,
        }
    )
)
JTT_JCCS.fetch()
JTT_JCCS.update_context()

if __name__ == "__main__":
    JTT_EXIT_CODE: int = JTT_JCCS.run()
    raise SystemExit(JTT_EXIT_CODE or suite_exit_code(JTT_JCCS))
