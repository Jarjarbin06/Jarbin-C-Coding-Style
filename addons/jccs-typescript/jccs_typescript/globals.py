"""
    Built-in global names of TypeScript programs (plan 27, section 5.6): whether a name is a known built-in or a
    built-in error class. A name that no declaration of the file binds is a global (`scopes.py`); the tables of the
    ECMAScript globals, the common host globals of browsers and Node.js and the built-in objects whose prototypes may
    not be modified (Google `#modifying-built-in-objects`) live in `jccs_typescript.constants`, since several modules
    read them. No unit, tree or token is held here (plan 27, section 5.10).
"""
from jccs_typescript.constants import BUILTIN_GLOBALS, ERROR_CLASSES


__all__ = ["is_builtin", "is_error_class"]


def is_builtin(name: str) -> bool:
    """
        Whether a global name is a known built-in (BUILTIN_GLOBALS). Whether the name is bound in a file is answered by
        `scopes.py` (`ScopeModel.is_global`).

        Parameters
        ----------
        name : str
            The name.

        Returns
        ----------
        bool
            True for a built-in.
    """
    return name in BUILTIN_GLOBALS


def is_error_class(name: str) -> bool:
    """
        Whether a name is a built-in error class (ERROR_CLASSES).

        Parameters
        ----------
        name : str
            The name.

        Returns
        ----------
        bool
            True for `Error` and its built-in subclasses.
    """
    return name in ERROR_CLASSES
