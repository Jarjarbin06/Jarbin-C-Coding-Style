from jarbin_toolkit_jartest import JarTest, Context

from .JT.helpers import suite_exit_code

from .JT.JT_CONTRACT import JTT_PYTHON_CONTRACT
from .JT.JT_UNITS import JTT_PYTHON_UNITS
from .JT.JT_RUNS import JTT_PYTHON_RUNS


# ---------------------------------------------------------------------------
# Run
# ---------------------------------------------------------------------------

# Main test group of the Python addon: collects every JTT_PYTHON_* group imported above.
JTT_PYTHON: JarTest = JarTest(
    context=Context(
        output={
            "show_context": False,
        }
    )
)
JTT_PYTHON.fetch()
JTT_PYTHON.update_context()

if __name__ == "__main__":
    JTT_EXIT_CODE: int = JTT_PYTHON.run()
    raise SystemExit(JTT_EXIT_CODE or suite_exit_code(JTT_PYTHON))
