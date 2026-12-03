from types import MappingProxyType

from sources.rules.primitives.base import Primitive
from sources.rules.primitives.braces import BracePlacement
from sources.rules.primitives.directives import DirectiveCheck, IncludeGuard
from sources.rules.primitives.indentation import Indentation
from sources.rules.primitives.naming import Naming
from sources.rules.primitives.project import SymbolLinkage
from sources.rules.primitives.repository import ContentSniff, PathPattern
from sources.rules.primitives.review import ManualReview
from sources.rules.primitives.semantic import ConstCorrectness, LiteralUsage, TypeAccuracy
from sources.rules.primitives.spacing import Spacing
from sources.rules.primitives.structure import GlobalMutability, NestingDepth, NodeForbid, TopLevelItems
from sources.rules.primitives.syntax import NodeMetric
from sources.rules.primitives.text import BlankLines, LineMetric, TextRegex
from sources.rules.primitives.tokens import TokenForbid


# Check kinds reserved for Python code (plan 03, section 7.3); not supported yet.
RESERVED_KINDS: frozenset[str] = frozenset({"python", "plugin"})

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
    )
})
