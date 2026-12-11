"""
    The generic analysis model (plan 19, section 5.1; plan 20, section 5): files and lines, the shapes of tokens,
    nodes, units and facts that every frontend produces, positions, and the common vocabulary. Token and node kinds are
    plain strings (API-05).
"""
from sources.analysis.source import Line, SourceFile, build_source_file
from sources.enums import CommonNodeKind, CommonTokenKind
from sources.languages.frontend import Unit
from sources.languages.model import Facts, Node, Position, Token


__all__ = [
    "CommonNodeKind",
    "CommonTokenKind",
    "Facts",
    "Line",
    "Node",
    "Position",
    "SourceFile",
    "Token",
    "Unit",
    "build_source_file",
]
