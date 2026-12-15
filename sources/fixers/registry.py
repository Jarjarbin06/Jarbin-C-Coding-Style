from types import MappingProxyType
from typing import Mapping

from sources.fixers.base import Fixer
from sources.fixers.comments import CommentConditional, CommentSentences, HeaderFileName, InsertEpitechHeader, InsertFileHeader, InsertFunctionComment, InsertKernelDoc, InsertVariableComment, MoveBodyComment, ReflowBlockComment, RemoveModeline
from sources.fixers.layout import BlankAfterDeclarations, BreakBeforeOperator, CloseTokenGap, ColumnOne, FixSpacing, JoinElseIf, PlaceBraces, SeparateFunctions, SplitStatements
from sources.fixers.text import (
    EnsureFinalNewline,
    IndentDirective,
    IndentWithSpaces,
    IndentWithTabs,
    JoinContinuedLines,
    NormalizeLineEndings,
    PlaceFormFeed,
    RemoveBlankLine,
    ReindentLine,
    RemoveLeadingBlankLines,
    RoundIndentation,
    StripTrailingWhitespace,
    TrimTrailingBlankLines,
)
from sources.fixers.rename import RenameIdentifier
from sources.fixers.suppression import RemoveUnusedSuppression
from sources.fixers.statements import HoistConditionAssignment, HoistDeclaration, LogicToIf, MoveDeclarationUp, MoveExport, SplitAssignments, SplitRecordDeclaration, TernaryToIf
from sources.fixers.tokens import (
    DefineToEnum,
    ExplicitInt,
    GnuMessageText,
    IncludeInsteadOfDeclaration,
    JoinString,
    SplitAsmTemplate,
    StandardKeyword,
    WarnOnce,
    AddConst,
    AddStatic,
    BoolLiterals,
    FixBraces,
    InsertIncludeGuard,
    KernelAlloc,
    KernelMacros,
    MacroBody,
    PrototypeForm,
    ReplaceEscapeE,
    SplitCommaStatement,
    SplitDeclaration,
    VoidParameterList,
)


# Every fixer, by the name used in `fix.kind` (must match sources/fixers/names.py:VANILLA_FIXER_NAMES).
FIXERS: Mapping[str, Fixer] = MappingProxyType({
    fixer.kind: fixer
    for fixer in (
        RemoveUnusedSuppression(),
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
        InsertFunctionComment(),
        InsertVariableComment(),
        InsertFileHeader(),
        CommentConditional(),
        InsertKernelDoc(),
        InsertEpitechHeader(),
        SplitStatements(),
        ReindentLine(),
        IndentWithTabs(),
        CloseTokenGap(),
        ColumnOne(),
        VoidParameterList(),
        SplitDeclaration(),
        FixBraces(),
        PrototypeForm(),
        KernelAlloc(),
        MacroBody(),
        CommentSentences(),
        InsertIncludeGuard(),
        RenameIdentifier(),
        BreakBeforeOperator(),
        JoinElseIf(),
        JoinContinuedLines(),
        ReflowBlockComment(),
        RemoveModeline(),
        HeaderFileName(),
        ReplaceEscapeE(),
        BoolLiterals(),
        SplitCommaStatement(),
        KernelMacros(),
        AddStatic(),
        AddConst(),
        MoveExport(),
        HoistConditionAssignment(),
        HoistDeclaration(),
        StandardKeyword(),
        DefineToEnum(),
        ExplicitInt(),
        GnuMessageText(),
        IncludeInsteadOfDeclaration(),
        WarnOnce(),
        JoinString(),
        SplitAsmTemplate(),
        PlaceFormFeed(),
        TernaryToIf(),
        LogicToIf(),
        SplitAssignments(),
        MoveDeclarationUp(),
        SplitRecordDeclaration(),
        MoveBodyComment(),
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
