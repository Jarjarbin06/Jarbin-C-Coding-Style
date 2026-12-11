from types import MappingProxyType

from sources.constants import BUILTIN_PACKAGE
from sources.registries.registry import Registry

from sources.rules.primitives.base import Primitive
from sources.rules.primitives.braces import BracePlacement
from sources.rules.primitives.columns import ColumnOne
from sources.rules.primitives.casts import PointerIntegerCast
from sources.rules.primitives.comments import ConditionalComments, HeaderComment, PrecedingComment, SentenceStart, TokenRegex
from sources.rules.primitives.constructs import (
    AsmTemplate, BlockComment, BoolValue, BraceUsage, ExportPlacement, PrototypeForm, SpecifierBody, SplitString, TokenGap, TypedefKind,
)
from sources.rules.primitives.directives import DirectiveCheck, IncludeGuard
from sources.rules.primitives.indentation import Indentation
from sources.rules.primitives.naming import Naming
from sources.rules.primitives.preprocessor import ConditionalBlock, MacroShape
from sources.rules.primitives.project import SymbolLinkage
from sources.rules.primitives.repository import ContentSniff, PathPattern
from sources.rules.primitives.review import ManualReview
from sources.rules.primitives.results import FreedBlockUse, ResultChecked
from sources.rules.primitives.scopes import Shadowing, StaticWritten
from sources.rules.primitives.semantic import ConstCorrectness, LiteralUsage, TypeAccuracy
from sources.rules.primitives.spacing import Spacing
from sources.rules.primitives.structure import GlobalMutability, NestingDepth, NodeForbid, TopLevelItems
from sources.rules.primitives.syntax import NodeMetric
from sources.rules.primitives.tabs import TabIndentation
from sources.rules.primitives.text import BlankLines, LineMetric, TextRegex
from sources.rules.primitives.tokens import TokenForbid


# Every available primitive, by `kind` (one stateless instance each).
PRIMITIVES: MappingProxyType[str, Primitive] = MappingProxyType({
    primitive.kind: primitive
    for primitive in (
        TextRegex(),
        LineMetric(),
        BlankLines(),
        TokenForbid(),
        NodeMetric(),
        ManualReview(),
        SymbolLinkage(),
        PathPattern(),
        ContentSniff(),
        DirectiveCheck(),
        IncludeGuard(),
        NodeForbid(),
        NestingDepth(),
        TopLevelItems(),
        GlobalMutability(),
        Spacing(),
        BracePlacement(),
        Indentation(),
        Naming(),
        LiteralUsage(),
        ConstCorrectness(),
        TypeAccuracy(),
        ColumnOne(),
        TokenRegex(),
        PrecedingComment(),
        HeaderComment(),
        ConditionalComments(),
        ResultChecked(),
        FreedBlockUse(),
        Shadowing(),
        StaticWritten(),
        SentenceStart(),
        PointerIntegerCast(),
        TabIndentation(),
        TokenGap(),
        BraceUsage(),
        BlockComment(),
        PrototypeForm(),
        TypedefKind(),
        BoolValue(),
        AsmTemplate(),
        SplitString(),
        ExportPlacement(),
        SpecifierBody(),
        MacroShape(),
        ConditionalBlock(),
    )
})


def vanilla_primitive_registry() -> Registry[Primitive]:
    """
        Registry of the vanilla primitives under the package `jccs` (plan 21, REG-01); addons add theirs to a copy
        built per run.

        Returns
        ----------
        Registry[Primitive]
            A new, open registry.
    """
    registry: Registry[Primitive] = Registry("primitive")
    for kind, primitive in PRIMITIVES.items():
        registry.register(BUILTIN_PACKAGE, kind, primitive, origin="builtin")
    return registry


# The vanilla primitives, frozen: what every run uses until addons are loaded (plan 18).
PRIMITIVE_REGISTRY: Registry[Primitive] = vanilla_primitive_registry().freeze()
