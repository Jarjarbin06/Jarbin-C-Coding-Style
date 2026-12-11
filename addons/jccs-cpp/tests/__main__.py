from jarbin_toolkit_jartest import JarTest, Context

from .JT.helpers import suite_exit_code

from .JT.JT_CONTRACT import JTT_CPP_CONTRACT
from .JT.JT_UNITS import JTT_CPP_UNITS
from .JT.JT_RUNS import JTT_CPP_RUNS
from .JT.JT_DOCS import JTT_CPP_DOCS


# ---------------------------------------------------------------------------
# Run
# ---------------------------------------------------------------------------

# Main test group of the C++ addon: collects every JTT_CPP_* group imported above.
JTT_CPP: JarTest = JarTest(
    context=Context(
        output={
            "show_context": False,
        }
    )
)
JTT_CPP.fetch()
JTT_CPP.update_context()

if __name__ == "__main__":
    JTT_EXIT_CODE: int = JTT_CPP.run()
    raise SystemExit(JTT_EXIT_CODE or suite_exit_code(JTT_CPP))
