from jarbin_toolkit_jartest import JarTest

from .helpers import suite_exit_code

from .RUNS.JT_RUNS_PYTHON_Fuzz import JTT_PYTHON_RUNS_Fuzz
from .RUNS.JT_RUNS_PYTHON_Check import JTT_PYTHON_RUNS_Check
from .RUNS.JT_RUNS_PYTHON_Guides import JTT_PYTHON_RUNS_Guides
from .RUNS.JT_RUNS_PYTHON_Presets import JTT_PYTHON_RUNS_Presets
from .RUNS.JT_RUNS_PYTHON_Mixed import JTT_PYTHON_RUNS_Mixed
from .RUNS.JT_RUNS_PYTHON_Fix import JTT_PYTHON_RUNS_Fix
from .RUNS.JT_RUNS_PYTHON_Parity import JTT_PYTHON_RUNS_Parity
from .RUNS.JT_RUNS_PYTHON_Performance import JTT_PYTHON_RUNS_Performance
from .RUNS.JT_RUNS_PYTHON_Suppression import JTT_PYTHON_RUNS_Suppression


# ---------------------------------------------------------------------------
# Run
# ---------------------------------------------------------------------------

# Runs of the frontend on seeded broken copies of the corpus, in-memory `jccs check` and `--fix` runs with the addon
# (per ruleset, combined, presets, mixed C and Python), parity with the style tools, the performance bound, and inline
# suppression (JCCS and native forms).
JTT_PYTHON_RUNS: JarTest = JarTest()
JTT_PYTHON_RUNS.fetch()

if __name__ == "__main__":
    JTT_EXIT_CODE: int = JTT_PYTHON_RUNS.run()
    raise SystemExit(JTT_EXIT_CODE or suite_exit_code(JTT_PYTHON_RUNS))
