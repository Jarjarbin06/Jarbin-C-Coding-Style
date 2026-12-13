"""
    `jccs_typescript`: the official TypeScript addon of JCCS (plan 27). It adds the language `typescript`
    (`typescript:source`, `typescript:declaration` and `typescript:tsx` files) with a hand-written lossless lexer and
    error-tolerant parser, and the rulesets `google` (Google TypeScript Style Guide, default) and `core` (the written
    guidance of the TypeScript team). It imports `jccs_api` only, never `sources`.

    The manifest (`jccs_typescript.addon:ADDON`) is cheap to import: every heavy part is a lazy reference.
"""
