"""
    Constants of the sample addon shared by several of its modules. The module imports nothing from the addon, so the
    manifest (`jccs_sample.addon`) stays cheap to import.
"""


# ---------------------------------------------------------------------------
# Settings of `[addon:sample]`
# ---------------------------------------------------------------------------

# Key of `[addon:sample]` that holds the statement limit.
MAX_STATEMENTS_KEY: str = "max_statements"

# Default of the `max_statements` key of `[addon:sample]` (also read by the primitive when the key is absent).
DEFAULT_MAX_STATEMENTS: int = 20

# ---------------------------------------------------------------------------
# Tokens
# ---------------------------------------------------------------------------

# Token kind of a word that is a keyword (any case).
KEYWORD_KIND: str = "keyword"
