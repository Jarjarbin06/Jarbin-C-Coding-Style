from jarbin_toolkit_jartest import JarTest, Context

from .JT.helpers import suite_exit_code

from .JT.JT_CONTRACT import JTT_TYPESCRIPT_CONTRACT
from .JT.JT_UNITS import JTT_TYPESCRIPT_UNITS
from .JT.JT_RUNS import JTT_TYPESCRIPT_RUNS
from .JT.JT_DOCS import JTT_TYPESCRIPT_DOCS


# ---------------------------------------------------------------------------
# Run
# ---------------------------------------------------------------------------

# Main test group of the TypeScript addon: collects every JTT_TYPESCRIPT_* group imported above.
JTT_TYPESCRIPT: JarTest = JarTest(
    context=Context(
        output={
            "show_context": False,
        }
    )
)
JTT_TYPESCRIPT.fetch()
JTT_TYPESCRIPT.update_context()

if __name__ == "__main__":
    JTT_EXIT_CODE: int = JTT_TYPESCRIPT.run()
    raise SystemExit(JTT_EXIT_CODE or suite_exit_code(JTT_TYPESCRIPT))
