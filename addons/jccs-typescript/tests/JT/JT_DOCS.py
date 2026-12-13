from jarbin_toolkit_jartest import JarTest

from .helpers import suite_exit_code

from .DOCS.JT_DOCS_TYPESCRIPT_Pages import JTT_TYPESCRIPT_DOCS_Pages


# ---------------------------------------------------------------------------
# Run
# ---------------------------------------------------------------------------

# Documentation of the addon: hand-written pages, links, ruleset sources and generated rule pages.
JTT_TYPESCRIPT_DOCS: JarTest = JarTest()
JTT_TYPESCRIPT_DOCS.fetch()

if __name__ == "__main__":
    JTT_EXIT_CODE: int = JTT_TYPESCRIPT_DOCS.run()
    raise SystemExit(JTT_EXIT_CODE or suite_exit_code(JTT_TYPESCRIPT_DOCS))
