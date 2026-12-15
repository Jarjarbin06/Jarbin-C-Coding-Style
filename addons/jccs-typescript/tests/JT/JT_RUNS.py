from jarbin_toolkit_jartest import JarTest

from .helpers import suite_exit_code

from .RUNS.JT_RUNS_TYPESCRIPT_Kinds import JTT_TYPESCRIPT_RUNS_Kinds
from .RUNS.JT_RUNS_TYPESCRIPT_Project import JTT_TYPESCRIPT_RUNS_Project
from .RUNS.JT_RUNS_TYPESCRIPT_ExportGraph import JTT_TYPESCRIPT_RUNS_ExportGraph
from .RUNS.JT_RUNS_TYPESCRIPT_Google import JTT_TYPESCRIPT_RUNS_Google
from .RUNS.JT_RUNS_TYPESCRIPT_Core import JTT_TYPESCRIPT_RUNS_Core
from .RUNS.JT_RUNS_TYPESCRIPT_DocumentationFixes import JTT_TYPESCRIPT_RUNS_DocumentationFixes
from .RUNS.JT_RUNS_TYPESCRIPT_CodeFixes import JTT_TYPESCRIPT_RUNS_CodeFixes
from .RUNS.JT_RUNS_TYPESCRIPT_RenameFixes import JTT_TYPESCRIPT_RUNS_RenameFixes
from .RUNS.JT_RUNS_TYPESCRIPT_ProjectFixes import JTT_TYPESCRIPT_RUNS_ProjectFixes
from .RUNS.JT_RUNS_TYPESCRIPT_ModuleFixes import JTT_TYPESCRIPT_RUNS_ModuleFixes
from .RUNS.JT_RUNS_TYPESCRIPT_Performance import JTT_TYPESCRIPT_RUNS_Performance
from .RUNS.JT_RUNS_TYPESCRIPT_Suppression import JTT_TYPESCRIPT_RUNS_Suppression


# ---------------------------------------------------------------------------
# Run
# ---------------------------------------------------------------------------

# In-memory `jccs check` runs with the addon (jccs_api.testing.run_check).
JTT_TYPESCRIPT_RUNS: JarTest = JarTest()
JTT_TYPESCRIPT_RUNS.fetch()

if __name__ == "__main__":
    JTT_EXIT_CODE: int = JTT_TYPESCRIPT_RUNS.run()
    raise SystemExit(JTT_EXIT_CODE or suite_exit_code(JTT_TYPESCRIPT_RUNS))
