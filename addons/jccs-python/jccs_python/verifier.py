"""
    Safe-fix verifier of the Python frontend (plan 23, section 4.6, PYTHON-07). A safe fix keeps the program: no syntax
    error before or after, the same `ast.dump` without positions (names, literals, docstrings, structure), and the same
    comments once every whitespace character is removed.
"""
import ast
import re
from typing import Any

from jccs_api.frontend import Health, Verifier
from jccs_python.parsing import quiet_parse


__all__ = ["PythonVerifier", "comment_texts", "program_dump"]


# Any whitespace character, removed from comments before they are compared.
WHITESPACE_PATTERN: re.Pattern[str] = re.compile(r"\s+")


def program_dump(unit: Any) -> str:
    """
        What a unit means: `ast.dump` of its text without positions.

        Parameters
        ----------
        unit : Any
            A PythonUnit (its `source.text` and `target`).

        Returns
        ----------
        str
            The dump.

        Raises
        ----------
        SyntaxError
            The text does not parse.
        RecursionError
            The tree is too deep to dump.
    """
    tree: ast.AST = quiet_parse(unit.source.text, feature_version=unit.target)
    return ast.dump(tree, annotate_fields=True, include_attributes=False)


def comment_texts(unit: Any) -> tuple[str, ...]:
    """
        Comments of a unit, in order, with every whitespace character removed.

        Parameters
        ----------
        unit : Any
            A PythonUnit.

        Returns
        ----------
        tuple[str, ...]
            The comments.
    """
    return tuple(WHITESPACE_PATTERN.sub("", token.text) for token in unit.tokens if token.kind == "comment")


class PythonVerifier(Verifier):
    """
        Safe-fix verification of Python (plan 23, section 4.6): only layout may change.
        (Verifier)
    """

    def same_program(self, before: Any, after: Any) -> str | None:
        """
            Whether a fix changed nothing but layout. An unchanged text is always the same program.

            Parameters
            ----------
            before : Any
                Unit before the fix.
            after : Any
                Unit after the fix.

            Returns
            ----------
            str | None
                None when equivalent, else the reason.
        """
        if before.source.text == after.source.text:
            return None
        if before.errors:
            return "the file has a syntax error: no fix is verified on it"
        if after.errors:
            return "the fix introduces a syntax error"
        try:
            if program_dump(before) != program_dump(after):
                return "the syntax tree changed (names, literals, docstrings or structure)"
        except (SyntaxError, RecursionError, MemoryError, ValueError, UnicodeError) as error:
            return f"the syntax tree cannot be compared: {type(error).__name__}"
        if comment_texts(before) != comment_texts(after):
            return "a comment changed beyond its whitespace"
        return None

    def health(self, unit: Any) -> Health:
        """
            Health of a unit: its syntax and tokenizer errors, and its top-level statements (error nodes included).

            Parameters
            ----------
            unit : Any
                The unit.

            Returns
            ----------
            Health
                Its health.
        """
        return Health(len(unit.errors), len(unit.tree.children) if unit.tree is not None else 0)
