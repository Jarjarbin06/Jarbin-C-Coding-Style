from jarbin_toolkit_jartest import JarTest, Context

from .JT.helpers import suite_exit_code

from .JT.JT_CONTRACT import JTT_SAMPLE_CONTRACT
from .JT.JT_UNITS import JTT_SAMPLE_UNITS
from .JT.JT_RUNS import JTT_SAMPLE_RUNS


# ---------------------------------------------------------------------------
# Run
# ---------------------------------------------------------------------------

# Main test group of the sample addon: collects every JTT_SAMPLE_* group imported above.
JTT_SAMPLE: JarTest = JarTest(
    context=Context(
        output={
            "show_context": False,
        }
    )
)
JTT_SAMPLE.fetch()
JTT_SAMPLE.update_context()

if __name__ == "__main__":
    JTT_EXIT_CODE: int = JTT_SAMPLE.run()
    raise SystemExit(JTT_EXIT_CODE or suite_exit_code(JTT_SAMPLE))
