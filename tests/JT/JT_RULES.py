from jarbin_toolkit_jartest import JarTest

from .helpers import suite_exit_code

from .RULES.JT_RULES_JCCS_Ini import JTT_JCCS_RULES_Ini
from .RULES.JT_RULES_JCCS_Arguments import JTT_JCCS_RULES_Arguments
from .RULES.JT_RULES_JCCS_Loader import JTT_JCCS_RULES_Loader
from .RULES.JT_RULES_JCCS_Catalog import JTT_JCCS_RULES_Catalog
from .RULES.JT_RULES_JCCS_Primitives import JTT_JCCS_RULES_Primitives
from .RULES.JT_RULES_JCCS_Primitives_Extended import JTT_JCCS_RULES_Primitives_Extended
from .RULES.JT_RULES_JCCS_Primitives_Kernel import JTT_JCCS_RULES_Primitives_Kernel
from .RULES.JT_RULES_JCCS_Rationales import JTT_JCCS_RULES_Rationales
from .RULES.JT_RULES_JCCS_Rulesets import JTT_JCCS_RULES_Rulesets
from .RULES.JT_RULES_JCCS_Selection import JTT_JCCS_RULES_Selection
from .RULES.JT_RULES_JCCS_Linux import JTT_JCCS_RULES_Linux
from .RULES.JT_RULES_JCCS_Gnu import JTT_JCCS_RULES_Gnu
from .RULES.JT_RULES_JCCS_Registry import JTT_JCCS_RULES_Registry
from .RULES.JT_RULES_JCCS_Schema4 import JTT_JCCS_RULES_Schema4
from .RULES.JT_RULES_JCCS_Selectors import JTT_JCCS_RULES_Selectors
from .RULES.JT_RULES_JCCS_PrimitiveLanguages import JTT_JCCS_RULES_PrimitiveLanguages
from .RULES.JT_RULES_JCCS_Editorconfig import JTT_JCCS_RULES_Editorconfig


# ---------------------------------------------------------------------------
# Run
# ---------------------------------------------------------------------------

# Test group of sources/rules/ (and the strict INI reader they use).
JTT_JCCS_RULES: JarTest = JarTest()
JTT_JCCS_RULES.fetch()

if __name__ == "__main__":
    JTT_EXIT_CODE: int = JTT_JCCS_RULES.run()
    raise SystemExit(JTT_EXIT_CODE or suite_exit_code(JTT_JCCS_RULES))
