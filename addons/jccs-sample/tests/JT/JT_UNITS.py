from jarbin_toolkit_jartest import JarTest

from .helpers import suite_exit_code

from .UNITS.JT_UNITS_SAMPLE_Frontend import JTT_SAMPLE_UNITS_Frontend
from .UNITS.JT_UNITS_SAMPLE_Parts import JTT_SAMPLE_UNITS_Parts


# ---------------------------------------------------------------------------
# Run
# ---------------------------------------------------------------------------

# Unit tests of the addon code: tokenizer and verifier, primitives helpers, fixer, error, self-test cases.
JTT_SAMPLE_UNITS: JarTest = JarTest()
JTT_SAMPLE_UNITS.fetch()

if __name__ == "__main__":
    JTT_EXIT_CODE: int = JTT_SAMPLE_UNITS.run()
    raise SystemExit(JTT_EXIT_CODE or suite_exit_code(JTT_SAMPLE_UNITS))
