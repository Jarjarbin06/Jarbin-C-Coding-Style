from jarbin_toolkit_jartest import JarTest

from .helpers import suite_exit_code

from .DOCS.JT_DOCS_CPP_Pages import JTT_CPP_DOCS_Pages


# ---------------------------------------------------------------------------
# Run
# ---------------------------------------------------------------------------

# Documentation of the addon: generated rule pages and links.
JTT_CPP_DOCS: JarTest = JarTest()
JTT_CPP_DOCS.fetch()

if __name__ == "__main__":
    JTT_EXIT_CODE: int = JTT_CPP_DOCS.run()
    raise SystemExit(JTT_EXIT_CODE or suite_exit_code(JTT_CPP_DOCS))
