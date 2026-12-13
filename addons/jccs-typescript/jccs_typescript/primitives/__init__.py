"""
    Every primitive of the TypeScript addon (plan 27, section 7), one module per family. The manifest `primitives`
    reference names `PRIMITIVES`.
"""
from typing import Any

from jccs_typescript.primitives import classes, comments, control, declarations, expressions, functions, layout, modules, naming, type_rules


# Every primitive instance of the addon, in family order.
PRIMITIVES: tuple[Any, ...] = (
    *layout.PRIMITIVES, *comments.PRIMITIVES, *naming.PRIMITIVES, *declarations.PRIMITIVES, *classes.PRIMITIVES,
    *modules.PRIMITIVES, *functions.PRIMITIVES, *expressions.PRIMITIVES, *control.PRIMITIVES, *type_rules.PRIMITIVES,
)
