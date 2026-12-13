"""
    Fixers of the TypeScript addon (plan 27, section 8): safe ones proven by the verifier of the frontend, unsafe ones
    only listed by `jccs check --fix`. Rule files name them `fix.kind = typescript:<kind>`; the manifest `fixers`
    reference names `FIXERS`. One module per family.
"""
from jccs_api.fixers import Fixer

from jccs_typescript.fixers import classes, code, comments, declarations, exports, functions, imports, layout, names, structure, type_fixes


__all__ = ["FIXERS"]


# Fixer instances of the addon, named by the manifest `fixers` reference, in family order.
FIXERS: tuple[Fixer, ...] = (*layout.FIXERS, *comments.FIXERS, *declarations.FIXERS, *code.FIXERS, *type_fixes.FIXERS, *functions.FIXERS,
                             *imports.FIXERS, *exports.FIXERS, *names.FIXERS, *classes.FIXERS, *structure.FIXERS)
