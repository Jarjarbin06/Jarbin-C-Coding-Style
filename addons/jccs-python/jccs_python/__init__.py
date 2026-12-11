"""
    `jccs_python`: the official Python addon of JCCS (plan 23). It adds the language `python` (`*.py`, `*.pyw`,
    `*.pyi`, scripts with a `python` or `python3` shebang) on the standard `tokenize` and `ast` modules, and the
    rulesets `pep8` (default), `google` and `pep257`. It imports `jccs_api` and the standard library only, never
    `sources`.

    The manifest (`jccs_python.addon:ADDON`) is cheap to import: every heavy part is a lazy reference.
"""
