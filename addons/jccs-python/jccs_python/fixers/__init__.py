"""
    Fixers of the Python addon (plan 23, section 6). Safe fixers (`layout`) change layout only and are proven by the
    verifier of the frontend on every application (its two comment fixes that change a comment's text, plan 28 P-09
    and P-11, are unsafe and proven by `comments_only`); unsafe fixers (`code`) change statements or operators and are never
    applied by `--fix`; the docstring template fixer (`docstrings`) inserts missing docstrings and Google sections and
    is unsafe too; `imports` reorders the import block and `rename` renames a name in its file, or a public name across
    the project with `symbols`, all unsafe and proven (plan 28, P-40, P-44 to P-47). Their kinds are bare, and JCCS
    qualifies them with the addon name (`fix.kind = python:fix_spacing`).
"""
from typing import Any

from jccs_python.fixers.code import CODE_FIXERS
from jccs_python.fixers.docstrings import DOCSTRING_FIXERS
from jccs_python.fixers.imports import IMPORT_FIXERS
from jccs_python.fixers.layout import LAYOUT_FIXERS
from jccs_python.fixers.module import MODULE_FIXERS
from jccs_python.fixers.rename import RENAME_FIXERS


__all__ = ["FIXERS"]


# Every fixer of the addon (the manifest `fixers` reference).
FIXERS: tuple[Any, ...] = (*LAYOUT_FIXERS, *CODE_FIXERS, *DOCSTRING_FIXERS, *IMPORT_FIXERS, *RENAME_FIXERS, *MODULE_FIXERS)
