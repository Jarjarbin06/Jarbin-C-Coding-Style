from jarbin_toolkit_jartest import JarTest

from .helpers import suite_exit_code

from .LANG.JT_LANG_JCCS_Kinds import JTT_JCCS_LANG_Kinds
from .LANG.JT_LANG_JCCS_Assign import JTT_JCCS_LANG_Assign
from .LANG.JT_LANG_JCCS_Frontend import JTT_JCCS_LANG_Frontend
from .LANG.JT_LANG_JCCS_Verifier import JTT_JCCS_LANG_Verifier
from .LANG.JT_LANG_JCCS_Make import JTT_JCCS_LANG_Make
from .LANG.JT_LANG_JCCS_Mixed import JTT_JCCS_LANG_Mixed


# ---------------------------------------------------------------------------
# Run
# ---------------------------------------------------------------------------

# Test group of sources/languages/ (plan 20): file kinds, assignment, frontends, fix verification, the make set, mixed
# projects with an addon language.
JTT_JCCS_LANG: JarTest = JarTest()
JTT_JCCS_LANG.fetch()

if __name__ == "__main__":
    JTT_EXIT_CODE: int = JTT_JCCS_LANG.run()
    raise SystemExit(JTT_EXIT_CODE or suite_exit_code(JTT_JCCS_LANG))
