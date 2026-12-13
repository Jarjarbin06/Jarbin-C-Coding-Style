"""
    Quiet parse of Python text (plan 28, D-08): every `ast.parse` of the addon (frontend, primitives, fixers, verifier)
    goes through `quiet_parse`, so a checked file with an invalid escape sequence or another `SyntaxWarning` never
    prints the warning on the terminal of JCCS, however many times the text is parsed.
"""
import ast
import warnings


__all__ = ["quiet_parse"]


def quiet_parse(text: str, feature_version: tuple[int, int] | None = None, mode: str = "exec") -> ast.AST:
    """
        `ast.parse` of a text with its warnings (`SyntaxWarning`, `DeprecationWarning`) silenced. Errors are raised as
        `ast.parse` raises them.

        Parameters
        ----------
        text : str
            Python text.
        feature_version : tuple[int, int] | None
            `feature_version` of the parser, None for the running Python.
        mode : str
            `exec` (a module), `eval` (an expression) or `single`.

        Returns
        ----------
        ast.AST
            The tree (`ast.Module` for `exec`, `ast.Expression` for `eval`).

        Raises
        ----------
        SyntaxError
            The text does not parse.
        ValueError
            The text holds a null character.
        RecursionError
            The text is nested too deeply.
        MemoryError
            The parser ran out of memory.
    """
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        return ast.parse(text, mode=mode, feature_version=feature_version)
