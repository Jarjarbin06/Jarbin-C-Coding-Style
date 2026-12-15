from jarbin_toolkit_jartest import JarTest

from .helpers import suite_exit_code

from .ANALYSIS.JT_ANALYSIS_JCCS_Source import JTT_JCCS_ANALYSIS_Source
from .ANALYSIS.JT_ANALYSIS_JCCS_Lexer import JTT_JCCS_ANALYSIS_Lexer
from .ANALYSIS.JT_ANALYSIS_JCCS_Parser import JTT_JCCS_ANALYSIS_Parser
from .ANALYSIS.JT_ANALYSIS_JCCS_Project import JTT_JCCS_ANALYSIS_Project
from .ANALYSIS.JT_ANALYSIS_JCCS_Facts import JTT_JCCS_ANALYSIS_Facts
from .ANALYSIS.JT_ANALYSIS_JCCS_Directives import JTT_JCCS_ANALYSIS_Directives


# ---------------------------------------------------------------------------
# Run
# ---------------------------------------------------------------------------

# Test group of sources/analysis/.
JTT_JCCS_ANALYSIS: JarTest = JarTest()
JTT_JCCS_ANALYSIS.fetch()

if __name__ == "__main__":
    JTT_EXIT_CODE: int = JTT_JCCS_ANALYSIS.run()
    raise SystemExit(JTT_EXIT_CODE or suite_exit_code(JTT_JCCS_ANALYSIS))
