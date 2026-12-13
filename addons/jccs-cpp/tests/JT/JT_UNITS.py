from jarbin_toolkit_jartest import JarTest

from .helpers import suite_exit_code

from .UNITS.JT_UNITS_CPP_Lexer import JTT_CPP_UNITS_Lexer
from .UNITS.JT_UNITS_CPP_Parser import JTT_CPP_UNITS_Parser
from .UNITS.JT_UNITS_CPP_Hints import JTT_CPP_UNITS_Hints
from .UNITS.JT_UNITS_CPP_Facts import JTT_CPP_UNITS_Facts
from .UNITS.JT_UNITS_CPP_Index import JTT_CPP_UNITS_Index
from .UNITS.JT_UNITS_CPP_Verifier import JTT_CPP_UNITS_Verifier
from .UNITS.JT_UNITS_CPP_Robustness import JTT_CPP_UNITS_Robustness
from .UNITS.JT_UNITS_CPP_Performance import JTT_CPP_UNITS_Performance
from .UNITS.JT_UNITS_CPP_Parts import JTT_CPP_UNITS_Parts
from .UNITS.JT_UNITS_CPP_Classes import JTT_CPP_UNITS_Classes
from .UNITS.JT_UNITS_CPP_Expressions import JTT_CPP_UNITS_Expressions
from .UNITS.JT_UNITS_CPP_Declarations import JTT_CPP_UNITS_Declarations
from .UNITS.JT_UNITS_CPP_Layout import JTT_CPP_UNITS_Layout
from .UNITS.JT_UNITS_CPP_Fixers import JTT_CPP_UNITS_Fixers
from .UNITS.JT_UNITS_CPP_CommentFixers import JTT_CPP_UNITS_CommentFixers
from .UNITS.JT_UNITS_CPP_CodeFixers import JTT_CPP_UNITS_CodeFixers
from .UNITS.JT_UNITS_CPP_RenameFixers import JTT_CPP_UNITS_RenameFixers
from .UNITS.JT_UNITS_CPP_ClassFixers import JTT_CPP_UNITS_ClassFixers
from .UNITS.JT_UNITS_CPP_IncludeFixers import JTT_CPP_UNITS_IncludeFixers
from .UNITS.JT_UNITS_CPP_ScopeFixers import JTT_CPP_UNITS_ScopeFixers


# ---------------------------------------------------------------------------
# Run
# ---------------------------------------------------------------------------

# Unit tests of the addon code: lexer, parser, hints, facts, index, verifier, robustness, performance, settings, errors.
JTT_CPP_UNITS: JarTest = JarTest()
JTT_CPP_UNITS.fetch()

if __name__ == "__main__":
    JTT_EXIT_CODE: int = JTT_CPP_UNITS.run()
    raise SystemExit(JTT_EXIT_CODE or suite_exit_code(JTT_CPP_UNITS))
