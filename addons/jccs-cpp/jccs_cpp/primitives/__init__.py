"""
    Every primitive of the C++ addon (plan 24, section 7), one module per family: layout and lexical (`layout`),
    declarations and naming (`declarations`), classes (`classes`), expressions and project (`expressions`). The manifest
    `primitives` reference names `PRIMITIVES`.
"""
from typing import Any

from jccs_cpp.primitives import classes, declarations, expressions, layout


# Every primitive instance of the addon, in family order.
PRIMITIVES: tuple[Any, ...] = (*layout.PRIMITIVES, *declarations.PRIMITIVES, *classes.PRIMITIVES, *expressions.PRIMITIVES)
