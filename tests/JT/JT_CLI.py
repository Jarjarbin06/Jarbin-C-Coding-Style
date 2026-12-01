from jarbin_toolkit_jartest import JarTest

from .CLI.JT_CLI_JCCS_Arguments import JTT_JCCS_CLI_Arguments
from .CLI.JT_CLI_JCCS_Context import JTT_JCCS_CLI_Context
from .CLI.JT_CLI_JCCS_Converters import JTT_JCCS_CLI_Converters
from .CLI.JT_CLI_JCCS_Errors import JTT_JCCS_CLI_Errors
from .CLI.JT_CLI_JCCS_Parser import JTT_JCCS_CLI_Parser


# ---------------------------------------------------------------------------
# Run
# ---------------------------------------------------------------------------

# Test group of sources/cli/parser.py.
JTT_JCCS_CLI: JarTest = JarTest()
JTT_JCCS_CLI.fetch()
