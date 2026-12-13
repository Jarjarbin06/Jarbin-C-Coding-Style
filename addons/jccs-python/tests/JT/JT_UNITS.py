from jarbin_toolkit_jartest import JarTest

from .helpers import suite_exit_code

from .UNITS.JT_UNITS_PYTHON_Tokens import JTT_PYTHON_UNITS_Tokens
from .UNITS.JT_UNITS_PYTHON_Tree import JTT_PYTHON_UNITS_Tree
from .UNITS.JT_UNITS_PYTHON_Recovery import JTT_PYTHON_UNITS_Recovery
from .UNITS.JT_UNITS_PYTHON_Verifier import JTT_PYTHON_UNITS_Verifier
from .UNITS.JT_UNITS_PYTHON_Settings import JTT_PYTHON_UNITS_Settings
from .UNITS.JT_UNITS_PYTHON_Manifest import JTT_PYTHON_UNITS_Manifest
from .UNITS.JT_UNITS_PYTHON_Code import JTT_PYTHON_UNITS_Code
from .UNITS.JT_UNITS_PYTHON_Docstrings import JTT_PYTHON_UNITS_Docstrings
from .UNITS.JT_UNITS_PYTHON_Layout import JTT_PYTHON_UNITS_Layout
from .UNITS.JT_UNITS_PYTHON_Fixers import JTT_PYTHON_UNITS_Fixers
from .UNITS.JT_UNITS_PYTHON_DocstringTemplate import JTT_PYTHON_UNITS_DocstringTemplate
from .UNITS.JT_UNITS_PYTHON_ProvenFixers import JTT_PYTHON_UNITS_ProvenFixers
from .UNITS.JT_UNITS_PYTHON_ProjectFixers import JTT_PYTHON_UNITS_ProjectFixers
from .UNITS.JT_UNITS_PYTHON_ProjectRename import JTT_PYTHON_UNITS_ProjectRename
from .UNITS.JT_UNITS_PYTHON_LayoutDocFixers import JTT_PYTHON_UNITS_LayoutDocFixers
from .UNITS.JT_UNITS_PYTHON_CodeFixers import JTT_PYTHON_UNITS_CodeFixers
from .UNITS.JT_UNITS_PYTHON_ModuleFixers import JTT_PYTHON_UNITS_ModuleFixers
from .UNITS.JT_UNITS_PYTHON_Package import JTT_PYTHON_UNITS_Package
from .UNITS.JT_UNITS_PYTHON_Rulesets import JTT_PYTHON_UNITS_Rulesets


# ---------------------------------------------------------------------------
# Run
# ---------------------------------------------------------------------------

# Unit tests of the addon code: tokens, tree, recovery, verifier, settings and errors, manifest and self-test.
JTT_PYTHON_UNITS: JarTest = JarTest()
JTT_PYTHON_UNITS.fetch()

if __name__ == "__main__":
    JTT_EXIT_CODE: int = JTT_PYTHON_UNITS.run()
    raise SystemExit(JTT_EXIT_CODE or suite_exit_code(JTT_PYTHON_UNITS))
