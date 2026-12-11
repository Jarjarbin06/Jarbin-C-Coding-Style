from jarbin_toolkit_jartest import JarTest

from .helpers import suite_exit_code

from .RUNS.JT_RUNS_SAMPLE_Check import JTT_SAMPLE_RUNS_Check


# ---------------------------------------------------------------------------
# Run
# ---------------------------------------------------------------------------

# In-memory `jccs check` and `jccs check --fix` runs with the addon (jccs_api.testing.run_check / run_fix).
JTT_SAMPLE_RUNS: JarTest = JarTest()
JTT_SAMPLE_RUNS.fetch()

if __name__ == "__main__":
    JTT_EXIT_CODE: int = JTT_SAMPLE_RUNS.run()
    raise SystemExit(JTT_EXIT_CODE or suite_exit_code(JTT_SAMPLE_RUNS))
