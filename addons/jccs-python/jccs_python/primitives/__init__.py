"""
    Primitives of the Python addon (plan 23, section 5). One module per primitive family: layout and lexical
    (`layout`), statements, imports, comparisons, constructs, naming and metrics (`code`), docstrings (`docstrings`).
    Their kinds are bare, and JCCS qualifies them with the addon name (`kind = python:line_length`).
"""
from typing import Any

from jccs_python.primitives import code, docstrings, layout


__all__ = ["PRIMITIVES"]


# Every primitive of the addon (the manifest `primitives` reference), in family order.
PRIMITIVES: tuple[Any, ...] = (*layout.PRIMITIVES, *code.PRIMITIVES, *docstrings.PRIMITIVES)
