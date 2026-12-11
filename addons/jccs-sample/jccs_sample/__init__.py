"""
    `jccs_sample`: the sample addon of JCCS (plan 18, section 3.4). It adds the language `sample` (`*.smp` files), and
    is the template of every addon: copy it, rename `sample` everywhere, and replace the frontend, primitives, fixers
    and rules. It imports `jccs_api` only, never `sources`.

    The manifest (`jccs_sample.addon:ADDON`) is cheap to import: every heavy part is a lazy reference.
"""
