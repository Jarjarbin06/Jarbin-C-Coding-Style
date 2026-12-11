"""
    Safe-fix verifier of C++ (plan 24, section 5.8, CPP-07). A safe fix changes whitespace and newlines only: the
    sequence of the other tokens (comments, line splices and directives included) keeps its kinds and texts, each
    token stays inside or outside directive lines and macro bodies as before (so `#define F(x)` never becomes
    `#define F (x)`), every `//` comment and every directive still ends at a newline, and the fix adds no error node.
    Text inside a raw string is part of one token: an edit there changes the token and is refused.
"""
from typing import Any

from jccs_api.frontend import Health, Verifier


__all__ = ["CppVerifier", "layout_tokens"]


# Token kinds a safe fix may change.
LAYOUT_KINDS: frozenset[str] = frozenset({"whitespace", "newline"})

# Node kinds that are not top-level items (they come and go with layout-free edits of comments and directives).
NOT_ITEMS: frozenset[str] = frozenset({"comment", "directive", "include", "macro_definition"})


def layout_tokens(unit: Any) -> tuple[tuple[str, str, bool, bool], ...]:
    """
        What a safe fix must keep: (kind, text, in directive, in macro body) of every token that is not whitespace or a
        newline.

        Parameters
        ----------
        unit : Any
            A CppUnit.

        Returns
        ----------
        tuple[tuple[str, str, bool, bool], ...]
            The tokens.
    """
    return tuple((token.kind, token.text, token.in_directive, token.in_macro_body) for token in unit.tokens if token.kind not in LAYOUT_KINDS)


def _line_ends(unit: Any) -> str | None:
    """
        Whether every `//` comment and every directive line ends at a newline (or at the end of the file).

        Parameters
        ----------
        unit : Any
            A CppUnit.

        Returns
        ----------
        str | None
            None when they do, else the reason.
    """
    tokens: Any = unit.tokens
    for index, token in enumerate(tokens):
        if token.kind == "comment" and token.text.startswith("//"):
            following: Any = tokens[index + 1] if index + 1 < len(tokens) else None
            if following is not None and following.kind != "newline":
                return f"the // comment at line {token.line} no longer ends its line"
        if token.in_directive and index + 1 < len(tokens):
            following = tokens[index + 1]
            if not following.in_directive and following.kind != "newline":
                return f"the directive at line {token.line} no longer ends its line"
    return None


class CppVerifier(Verifier):
    """
        Safe-fix verification of C++ (plan 24, section 5.8).
        (Verifier)
    """

    def same_program(self, before: Any, after: Any) -> str | None:
        """
            Whether a fix changed nothing but whitespace and newlines.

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
        old: tuple[tuple[str, str, bool, bool], ...] = layout_tokens(before)
        new: tuple[tuple[str, str, bool, bool], ...] = layout_tokens(after)
        if old != new:
            for position, (first, second) in enumerate(zip(old, new)):
                if first != second:
                    if first[:2] != second[:2]:
                        return f"token {position + 1} changed from {first[1]!r} to {second[1]!r}"
                    return f"token {position + 1} ({first[1]!r}) moved into or out of a directive line or a macro body"
            return f"the number of tokens changed from {len(old)} to {len(new)}"
        reason: str | None = _line_ends(after)
        if reason is not None:
            return reason
        old_health: Health = self.health(before)
        new_health: Health = self.health(after)
        if new_health.errors > old_health.errors:
            return f"parse errors went from {old_health.errors} to {new_health.errors}"
        return None

    def health(self, unit: Any) -> Health:
        """
            Health of a unit: its error nodes, and its top-level items (comments and directives excluded).

            Parameters
            ----------
            unit : Any
                A CppUnit.

            Returns
            ----------
            Health
                Its health.
        """
        tree: Any = unit.tree
        if tree is None:
            return Health(0, 0)
        errors: int = sum(1 for node in tree.walk() if node.kind == "error")
        items: int = sum(1 for node in tree.children if node.kind not in NOT_ITEMS)
        return Health(errors, items)
