"""
    Fixers of the Python addon (plan 23, section 6). Safe fixers (`layout`) change layout only and are proven by the
    verifier of the frontend on every application; unsafe fixers (`code`) change statements or operators and are never
    applied by `--fix`. Their kinds are bare, and JCCS qualifies them with the addon name
    (`fix.kind = python:fix_spacing`).
"""
from typing import Any

from jccs_python.fixers.code import CODE_FIXERS
from jccs_python.fixers.layout import LAYOUT_FIXERS


__all__ = ["FIXERS"]


# Every fixer of the addon (the manifest `fixers` reference).
FIXERS: tuple[Any, ...] = (*LAYOUT_FIXERS, *CODE_FIXERS)
