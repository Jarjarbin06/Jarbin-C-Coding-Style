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


# Every fixer, by the name used in `fix.kind` (must match sources/fixers/names.py:VANILLA_FIXER_NAMES).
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


def get_fixer(kind: str | None, addon_fixers: Mapping[str, Fixer] | None = None) -> Fixer | None:
    """
        Fixer of a `fix.kind` name: a vanilla fixer by its bare name, or a fixer of an addon by its qualified name.

        Parameters
        ----------
        kind : str | None
            The name.
        addon_fixers : Mapping[str, Fixer] | None
            Fixers of the loaded addons by qualified name (`AddonSet.fixers`), or None.

        Returns
        ----------
        Fixer | None
            The fixer, or None when there is none.
    """
    if not kind:
        return None
    return FIXERS.get(kind) or (addon_fixers or {}).get(kind)
