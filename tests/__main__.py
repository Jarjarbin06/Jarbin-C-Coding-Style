from jarbin_toolkit_jartest import JarTest, Context

from .JT.helpers import suite_exit_code

from .JT.JT_CLI import JTT_JCCS_CLI
from .JT.JT_JCCS_Constants import JTT_JCCS_Constants
from .JT.JT_JCCS_Enums import JTT_JCCS_Enums


# ---------------------------------------------------------------------------
# Run
# ---------------------------------------------------------------------------

# Main test group: collects every JT_JCCS_* group imported above.
JTT_JCCS: JarTest = JarTest(
    context=Context(
        output={
            "show_context": False,
            "show_test": True,
        }
    )
)
JTT_JCCS.fetch()
JTT_JCCS.update_context()

if __name__ == "__main__":
    JTT_EXIT_CODE: int = JTT_JCCS.run()
    raise SystemExit(JTT_EXIT_CODE or suite_exit_code(JTT_JCCS))
