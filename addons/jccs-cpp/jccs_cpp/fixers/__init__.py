"""
    Fixers of the C++ addon (plan 24, section 8). The safe ones (`layout`) change whitespace only and are proven by the
    verifier of the frontend; the unsafe ones (`tokens`) change tokens and are only listed by `jccs check --fix`.
    Rule files name them `fix.kind = cpp:<kind>`; the manifest `fixers` reference names `FIXERS`.
"""
from jccs_api.fixers import Fixer
from jccs_cpp.fixers.layout import BlankLinesFixer, FixSpacing, PlaceBraces, Reindent
from jccs_cpp.fixers.tokens import (
    AddBraces, AddIncludeGuard, MoveConst, NamespaceCommentFixer, RemoveVoidParameter, SortIncludes, UseNullptr, UsePreincrement,
)


__all__ = ["FIXERS"]


# Fixer instances of the addon, named by the manifest `fixers` reference: safe ones first.
FIXERS: tuple[Fixer, ...] = (
    Reindent(), PlaceBraces(), FixSpacing(), BlankLinesFixer(),
    UseNullptr(), RemoveVoidParameter(), MoveConst(), AddIncludeGuard(), NamespaceCommentFixer(), UsePreincrement(), AddBraces(), SortIncludes(),
)
