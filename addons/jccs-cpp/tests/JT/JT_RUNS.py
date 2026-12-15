from jarbin_toolkit_jartest import JarTest

from .helpers import suite_exit_code

from .RUNS.JT_RUNS_CPP_Core import JTT_CPP_RUNS_Core
from .RUNS.JT_RUNS_CPP_Google import JTT_CPP_RUNS_Google
from .RUNS.JT_RUNS_CPP_Mixed import JTT_CPP_RUNS_Mixed
from .RUNS.JT_RUNS_CPP_Settings import JTT_CPP_RUNS_Settings
from .RUNS.JT_RUNS_CPP_Suppressions import JTT_CPP_RUNS_Suppressions


# ---------------------------------------------------------------------------
# Run
# ---------------------------------------------------------------------------

# In-memory `jccs check` runs with the addon (jccs_api.testing.run_check).
JTT_CPP_RUNS: JarTest = JarTest()
JTT_CPP_RUNS.fetch()

if __name__ == "__main__":
    JTT_EXIT_CODE: int = JTT_CPP_RUNS.run()
    raise SystemExit(JTT_EXIT_CODE or suite_exit_code(JTT_CPP_RUNS))
