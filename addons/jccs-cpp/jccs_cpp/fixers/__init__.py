"""
    Fixers of the C++ addon (plan 24, section 8; plan 28, section 8). The safe ones (`layout`) change whitespace only
    and are proven by the verifier of the frontend; `reindent` and `place_braces` also give an unsafe fallback when no
    whitespace edit exists (plan 28, C4). Three "safe with proof" ones (`expressions`: `punctuation_operator`,
    `float_literal`, `digit_separators`) change tokens the verifier reads as the same (CPP2). The unsafe ones change
    tokens (`tokens`, `declarations`, `definitions`, `classes`, `includes`, `expressions`, `renames`, `scoping`) or comments only
    (`comments`, proven by `verifier.same_code`), prove each fix before it is proposed (`common.ProvenFixer`), and need
    `jccs check --fix --unsafe-fixes`. Rule files name them `fix.kind = cpp:<kind>`; the manifest `fixers` reference
    names `FIXERS`.
"""
from jccs_api.fixers import Fixer
from jccs_cpp.fixers.classes import (
    DefaultMemberInitializer, DefaultMemberInitializers, DropEnumValues, MemberInitializerList, OrderInitializers, StructToClass, VirtualDestructor,
)
from jccs_cpp.fixers.comments import CommentTemplate, ConvertCommentStyle, WrapComment
from jccs_cpp.fixers.definitions import AddDefaultCase, LeadingReturnType, MakeInline, MakeSmartPointer, ValueInitialize, VexingParse
from jccs_cpp.fixers.declarations import AddExplicit, ConstReferenceParameter, SplitDeclaration, TypedefToUsing, VirtualSpecifiersFixer
from jccs_cpp.fixers.includes import AddUndef, IncludeForm, IncludeOwnHeader, MoveInclude
from jccs_cpp.fixers.expressions import DigitSeparators, FloatLiteral, NamedCast, PunctuationOperator, ReturnParentheses, SimplifyCondition
from jccs_cpp.fixers.layout import BlankLinesFixer, FixSpacing, PlaceBraces, Reindent, SplitStatements
from jccs_cpp.fixers.renames import Rename
from jccs_cpp.fixers.scoping import AddConstinit, MarkFallthrough, RangeFor, UnnamedNamespace
from jccs_cpp.fixers.tokens import (
    AddBraces, AddIncludeGuard, MoveConst, NamespaceCommentFixer, RemoveVoidParameter, SortIncludes, UseNullptr, UsePreincrement,
)


__all__ = ["FIXERS"]


# Fixer instances of the addon, named by the manifest `fixers` reference: safe ones first.
FIXERS: tuple[Fixer, ...] = (
    Reindent(), PlaceBraces(), FixSpacing(), BlankLinesFixer(), SplitStatements(), PunctuationOperator(), FloatLiteral(), DigitSeparators(),
    UseNullptr(), RemoveVoidParameter(), MoveConst(), AddIncludeGuard(), NamespaceCommentFixer(), UsePreincrement(), AddBraces(), SortIncludes(),
    CommentTemplate(), ConvertCommentStyle(), VirtualSpecifiersFixer(), AddExplicit(), NamedCast(), TypedefToUsing(), SplitDeclaration(),
    SimplifyCondition(), ReturnParentheses(), Rename(), DropEnumValues(), OrderInitializers(), DefaultMemberInitializer(), StructToClass(),
    VexingParse(), ValueInitialize(), LeadingReturnType(), MakeSmartPointer(), MakeInline(), AddDefaultCase(), IncludeForm(),
    IncludeOwnHeader(), AddUndef(), WrapComment(), ConstReferenceParameter(), MarkFallthrough(), VirtualDestructor(), AddConstinit(),
    MemberInitializerList(), DefaultMemberInitializers(), UnnamedNamespace(), RangeFor(), MoveInclude(),
)
