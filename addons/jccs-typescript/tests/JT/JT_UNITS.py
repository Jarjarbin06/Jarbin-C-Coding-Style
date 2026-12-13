from jarbin_toolkit_jartest import JarTest

from .helpers import suite_exit_code

from .UNITS.JT_UNITS_TYPESCRIPT_Lexer import JTT_TYPESCRIPT_UNITS_Lexer
from .UNITS.JT_UNITS_TYPESCRIPT_Parser import JTT_TYPESCRIPT_UNITS_Parser
from .UNITS.JT_UNITS_TYPESCRIPT_Types import JTT_TYPESCRIPT_UNITS_Types
from .UNITS.JT_UNITS_TYPESCRIPT_Jsx import JTT_TYPESCRIPT_UNITS_Jsx
from .UNITS.JT_UNITS_TYPESCRIPT_Asi import JTT_TYPESCRIPT_UNITS_Asi
from .UNITS.JT_UNITS_TYPESCRIPT_Robustness import JTT_TYPESCRIPT_UNITS_Robustness
from .UNITS.JT_UNITS_TYPESCRIPT_Memo import JTT_TYPESCRIPT_UNITS_Memo
from .UNITS.JT_UNITS_TYPESCRIPT_Settings import JTT_TYPESCRIPT_UNITS_Settings
from .UNITS.JT_UNITS_TYPESCRIPT_Performance import JTT_TYPESCRIPT_UNITS_Performance
from .UNITS.JT_UNITS_TYPESCRIPT_Jsonc import JTT_TYPESCRIPT_UNITS_Jsonc
from .UNITS.JT_UNITS_TYPESCRIPT_Project import JTT_TYPESCRIPT_UNITS_Project
from .UNITS.JT_UNITS_TYPESCRIPT_Facts import JTT_TYPESCRIPT_UNITS_Facts
from .UNITS.JT_UNITS_TYPESCRIPT_Index import JTT_TYPESCRIPT_UNITS_Index
from .UNITS.JT_UNITS_TYPESCRIPT_Verifier import JTT_TYPESCRIPT_UNITS_Verifier
from .UNITS.JT_UNITS_TYPESCRIPT_Scopes import JTT_TYPESCRIPT_UNITS_Scopes
from .UNITS.JT_UNITS_TYPESCRIPT_Jsdoc import JTT_TYPESCRIPT_UNITS_Jsdoc
from .UNITS.JT_UNITS_TYPESCRIPT_Primitives_Layout import JTT_TYPESCRIPT_UNITS_Primitives_Layout
from .UNITS.JT_UNITS_TYPESCRIPT_Fixers_Layout import JTT_TYPESCRIPT_UNITS_Fixers_Layout
from .UNITS.JT_UNITS_TYPESCRIPT_Primitives_Types import JTT_TYPESCRIPT_UNITS_Primitives_Types
from .UNITS.JT_UNITS_TYPESCRIPT_Fixers_Types import JTT_TYPESCRIPT_UNITS_Fixers_Types
from .UNITS.JT_UNITS_TYPESCRIPT_Primitives_Comments import JTT_TYPESCRIPT_UNITS_Primitives_Comments
from .UNITS.JT_UNITS_TYPESCRIPT_Primitives_Naming import JTT_TYPESCRIPT_UNITS_Primitives_Naming
from .UNITS.JT_UNITS_TYPESCRIPT_Fixers_Comments import JTT_TYPESCRIPT_UNITS_Fixers_Comments
from .UNITS.JT_UNITS_TYPESCRIPT_Fixers_Exports import JTT_TYPESCRIPT_UNITS_Fixers_Exports
from .UNITS.JT_UNITS_TYPESCRIPT_Fixers_Documentation import JTT_TYPESCRIPT_UNITS_Fixers_Documentation
from .UNITS.JT_UNITS_TYPESCRIPT_Primitives_Functions import JTT_TYPESCRIPT_UNITS_Primitives_Functions
from .UNITS.JT_UNITS_TYPESCRIPT_Primitives_Expressions import JTT_TYPESCRIPT_UNITS_Primitives_Expressions
from .UNITS.JT_UNITS_TYPESCRIPT_Primitives_Control import JTT_TYPESCRIPT_UNITS_Primitives_Control
from .UNITS.JT_UNITS_TYPESCRIPT_Fixers_Code import JTT_TYPESCRIPT_UNITS_Fixers_Code
from .UNITS.JT_UNITS_TYPESCRIPT_Primitives_Declarations import JTT_TYPESCRIPT_UNITS_Primitives_Declarations
from .UNITS.JT_UNITS_TYPESCRIPT_Primitives_Classes import JTT_TYPESCRIPT_UNITS_Primitives_Classes
from .UNITS.JT_UNITS_TYPESCRIPT_Primitives_Modules import JTT_TYPESCRIPT_UNITS_Primitives_Modules
from .UNITS.JT_UNITS_TYPESCRIPT_Fixers_Declarations import JTT_TYPESCRIPT_UNITS_Fixers_Declarations
from .UNITS.JT_UNITS_TYPESCRIPT_Fixers_Functions import JTT_TYPESCRIPT_UNITS_Fixers_Functions
from .UNITS.JT_UNITS_TYPESCRIPT_Fixers_Imports import JTT_TYPESCRIPT_UNITS_Fixers_Imports
from .UNITS.JT_UNITS_TYPESCRIPT_Fixers_Names import JTT_TYPESCRIPT_UNITS_Fixers_Names
from .UNITS.JT_UNITS_TYPESCRIPT_Fixers_Statements import JTT_TYPESCRIPT_UNITS_Fixers_Statements
from .UNITS.JT_UNITS_TYPESCRIPT_Fixers_Expressions import JTT_TYPESCRIPT_UNITS_Fixers_Expressions
from .UNITS.JT_UNITS_TYPESCRIPT_Fixers_Modules import JTT_TYPESCRIPT_UNITS_Fixers_Modules
from .UNITS.JT_UNITS_TYPESCRIPT_Fixers_Classes import JTT_TYPESCRIPT_UNITS_Fixers_Classes
from .UNITS.JT_UNITS_TYPESCRIPT_Fixers_Rewrites import JTT_TYPESCRIPT_UNITS_Fixers_Rewrites


# ---------------------------------------------------------------------------
# Run
# ---------------------------------------------------------------------------

# Unit tests of the addon code: lexer, parser, types, JSX, ASI, robustness, memo, settings and errors, performance.
JTT_TYPESCRIPT_UNITS: JarTest = JarTest()
JTT_TYPESCRIPT_UNITS.fetch()

if __name__ == "__main__":
    JTT_EXIT_CODE: int = JTT_TYPESCRIPT_UNITS.run()
    raise SystemExit(JTT_EXIT_CODE or suite_exit_code(JTT_TYPESCRIPT_UNITS))
