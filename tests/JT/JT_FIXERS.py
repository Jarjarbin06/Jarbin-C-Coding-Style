from jarbin_toolkit_jartest import JarTest

from .helpers import suite_exit_code

from .FIXERS.JT_FIXERS_JCCS_Fixers import JTT_JCCS_FIXERS_Fixers
from .FIXERS.JT_FIXERS_JCCS_Comments import JTT_JCCS_FIXERS_Comments
from .FIXERS.JT_FIXERS_JCCS_Registry import JTT_JCCS_FIXERS_Registry
from .FIXERS.JT_FIXERS_JCCS_Tokens import JTT_JCCS_FIXERS_Tokens
from .FIXERS.JT_FIXERS_JCCS_Statements import JTT_JCCS_FIXERS_Statements
from .FIXERS.JT_FIXERS_JCCS_Project import JTT_JCCS_FIXERS_Project
from .FIXERS.JT_FIXERS_JCCS_Case import JTT_JCCS_FIXERS_Case
from .FIXERS.JT_FIXERS_JCCS_Rename import JTT_JCCS_FIXERS_Rename
from .FIXERS.JT_FIXERS_JCCS_Coverage import JTT_JCCS_FIXERS_Coverage
from .FIXERS.JT_FIXERS_JCCS_Scope import JTT_JCCS_FIXERS_Scope
from .FIXERS.JT_FIXERS_JCCS_MultiFile import JTT_JCCS_FIXERS_MultiFile
from .FIXERS.JT_FIXERS_JCCS_Movers import JTT_JCCS_FIXERS_Movers
from .FIXERS.JT_FIXERS_JCCS_Rewrites import JTT_JCCS_FIXERS_Rewrites
from .FIXERS.JT_FIXERS_JCCS_Suppressions import JTT_JCCS_FIXERS_Suppressions
from .FIXERS.JT_FIXERS_JCCS_Speed import JTT_JCCS_FIXERS_Speed
from .FIXERS.JT_FIXERS_JCCS_Fuzz import JTT_JCCS_FIXERS_Fuzz
from .FIXERS.JT_FIXERS_JCCS_LayoutSet import JTT_JCCS_FIXERS_LayoutSet


# ---------------------------------------------------------------------------
# Run
# ---------------------------------------------------------------------------

# Test group of the fixers.
JTT_JCCS_FIXERS: JarTest = JarTest()
JTT_JCCS_FIXERS.fetch()

if __name__ == "__main__":
    JTT_EXIT_CODE: int = JTT_JCCS_FIXERS.run()
    raise SystemExit(JTT_EXIT_CODE or suite_exit_code(JTT_JCCS_FIXERS))
