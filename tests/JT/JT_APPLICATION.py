from jarbin_toolkit_jartest import JarTest

from .helpers import suite_exit_code

from .APPLICATION.JT_APPLICATION_JCCS_Entry import JTT_JCCS_APPLICATION_Entry
from .APPLICATION.JT_APPLICATION_JCCS_Check import JTT_JCCS_APPLICATION_Check
from .APPLICATION.JT_APPLICATION_JCCS_Rule import JTT_JCCS_APPLICATION_Rule
from .APPLICATION.JT_APPLICATION_JCCS_Completion import JTT_JCCS_APPLICATION_Completion
from .APPLICATION.JT_APPLICATION_JCCS_Prompt import JTT_JCCS_APPLICATION_Prompt
from .APPLICATION.JT_APPLICATION_JCCS_History import JTT_JCCS_APPLICATION_History
from .APPLICATION.JT_APPLICATION_JCCS_Explain import JTT_JCCS_APPLICATION_Explain
from .APPLICATION.JT_APPLICATION_JCCS_Stats import JTT_JCCS_APPLICATION_Stats
from .APPLICATION.JT_APPLICATION_JCCS_Score import JTT_JCCS_APPLICATION_Score
from .APPLICATION.JT_APPLICATION_JCCS_Doctor import JTT_JCCS_APPLICATION_Doctor
from .APPLICATION.JT_APPLICATION_JCCS_Init import JTT_JCCS_APPLICATION_Init
from .APPLICATION.JT_APPLICATION_JCCS_Clean import JTT_JCCS_APPLICATION_Clean
from .APPLICATION.JT_APPLICATION_JCCS_Formats import JTT_JCCS_APPLICATION_Formats
from .APPLICATION.JT_APPLICATION_JCCS_Fix import JTT_JCCS_APPLICATION_Fix
from .APPLICATION.JT_APPLICATION_JCCS_Info import JTT_JCCS_APPLICATION_Info
from .APPLICATION.JT_APPLICATION_JCCS_Test import JTT_JCCS_APPLICATION_Test
from .APPLICATION.JT_APPLICATION_JCCS_Integrations import JTT_JCCS_APPLICATION_Integrations
from .APPLICATION.JT_APPLICATION_JCCS_Update import JTT_JCCS_APPLICATION_Update
from .APPLICATION.JT_APPLICATION_JCCS_Docs import JTT_JCCS_APPLICATION_Docs


# ---------------------------------------------------------------------------
# Run
# ---------------------------------------------------------------------------

# Test group of the application entry point and the subcommands.
JTT_JCCS_APPLICATION: JarTest = JarTest()
JTT_JCCS_APPLICATION.fetch()

if __name__ == "__main__":
    JTT_EXIT_CODE: int = JTT_JCCS_APPLICATION.run()
    raise SystemExit(JTT_EXIT_CODE or suite_exit_code(JTT_JCCS_APPLICATION))
