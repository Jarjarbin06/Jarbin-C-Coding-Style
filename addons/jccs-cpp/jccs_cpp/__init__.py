"""
    `jccs_cpp`: the official C++ addon of JCCS (plan 24). It adds the language `cpp` (`cpp:source` and `cpp:header`
    files) with a hand-written lossless lexer and error-tolerant parser, and the rulesets `core` (C++ Core Guidelines,
    default) and `google` (Google C++ Style Guide). It imports `jccs_api` only, never `sources`.

    The manifest (`jccs_cpp.addon:ADDON`) is cheap to import: every heavy part is a lazy reference.
"""
