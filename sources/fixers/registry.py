from types import MappingProxyType
from typing import Mapping

from sources.fixers.base import Fixer
from sources.fixers.layout import BlankAfterDeclarations, FixSpacing, PlaceBraces, SeparateFunctions
from sources.fixers.text import (
    EnsureFinalNewline,
    IndentDirective,
    IndentWithSpaces,
    NormalizeLineEndings,
    RemoveBlankLine,
    RemoveLeadingBlankLines,
    RoundIndentation,
    StripTrailingWhitespace,
    TrimTrailingBlankLines,
)


# Every fixer, by the name used in `fix.kind` (must match sources.fixers.kinds.FIX_KINDS).
FIXERS: Mapping[str, Fixer] = MappingProxyType({
    fixer.kind: fixer
    for fixer in (
        StripTrailingWhitespace(),
        RemoveLeadingBlankLines(),
        TrimTrailingBlankLines(),
        EnsureFinalNewline(),
        NormalizeLineEndings(),
        IndentWithSpaces(),
        RoundIndentation(),
        IndentDirective(),
        FixSpacing(),
        PlaceBraces(),
        SeparateFunctions(),
        BlankAfterDeclarations(),
        RemoveBlankLine(),
    )
})


def get_fixer(kind: str | None) -> Fixer | None:
    """
        Fixer of a `fix.kind` name.

        Parameters
        ----------
        kind : str | None
            The name.

        Returns
        ----------
        Fixer | None
            The fixer, or None when there is none.
    """
    return FIXERS.get(kind) if kind else None
