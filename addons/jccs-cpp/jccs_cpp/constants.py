"""
    Constants of the C++ addon shared by several of its modules. The module imports nothing from the addon, so the
    manifest (`jccs_cpp.addon`) stays cheap to import and every other module may import it without a cycle. The names
    of the standard library stay in `jccs_cpp.std_names`.
"""
import re
from collections.abc import Mapping
from types import MappingProxyType


# ---------------------------------------------------------------------------
# Addon and language
# ---------------------------------------------------------------------------

# Name of the addon, for the manifest and `project_view(run).settings` (the `[addon:<name>]` values).
ADDON_NAME: str = "cpp"

# Name of the language of the addon.
LANGUAGE: str = "cpp"

# Languages of every primitive and fixer of the addon.
LANGUAGES: tuple[str, ...] = (LANGUAGE,)

# ---------------------------------------------------------------------------
# Settings of `[addon:cpp]`
# ---------------------------------------------------------------------------

# Key of the C++ standard in `[addon:cpp]`.
STANDARD_KEY: str = "standard"

# Key of the project name in `[addon:cpp]`.
PROJECT_NAME_KEY: str = "project_name"

# C++ standards the addon knows, as the two-digit year of each (`[addon:cpp] standard`).
STANDARDS: tuple[int, ...] = (11, 14, 17, 20, 23)

# Standard used when none is given (plan 24, CPP-19).
DEFAULT_STANDARD: int = 20

# Characters that cannot be part of an identifier; each run becomes one `_` (`{PROJECT}`, guard and macro names).
NON_IDENTIFIER: re.Pattern[str] = re.compile(r"[^A-Za-z0-9_]+")

# ---------------------------------------------------------------------------
# Tokens
# ---------------------------------------------------------------------------

# Token kinds (plan 24, section 5.3).
TOKEN_KINDS: frozenset[str] = frozenset({
    "identifier", "keyword", "number", "string", "char", "punctuator", "comment", "whitespace", "newline", "directive",
    "header_name", "line_splice", "unknown",
})

# Token kinds that carry no meaning (plan 24, section 5.3).
TRIVIA_KINDS: frozenset[str] = frozenset({"whitespace", "newline", "comment"})

# Token kinds that are not C++ syntax (trivia and line splices): the parser never reads them, and the primitives skip
# them to find the previous or next token of the syntax. Directive lines are skipped too.
NOT_SYNTAX_KINDS: frozenset[str] = TRIVIA_KINDS | {"line_splice"}

# Token kinds a safe fix (a whitespace-only edit) may change.
LAYOUT_KINDS: frozenset[str] = frozenset({"whitespace", "newline"})

# Directive names that include a file (their operand may be a `<...>` header name).
INCLUDE_DIRECTIVES: frozenset[str] = frozenset({"include", "include_next", "import"})

# Assignment operators.
ASSIGNMENT_OPERATORS: frozenset[str] = frozenset({"=", "+=", "-=", "*=", "/=", "%=", "<<=", ">>=", "&=", "^=", "|="})

# cv-qualifiers.
CV_QUALIFIERS: frozenset[str] = frozenset({"const", "volatile"})

# ---------------------------------------------------------------------------
# Node kinds and contexts (plan 24, section 5.5)
# ---------------------------------------------------------------------------

# Node kinds of files, scopes and top-level declarations.
SCOPE_KINDS: frozenset[str] = frozenset({
    "file", "namespace_definition", "linkage_specification", "using_directive", "using_declaration",
    "alias_declaration", "typedef", "static_assert", "module_declaration", "import_declaration",
})

# Node kinds of templates.
TEMPLATE_KINDS: frozenset[str] = frozenset({
    "template_declaration", "template_parameter", "requires_clause", "concept_definition", "explicit_instantiation",
})

# Node kinds of classes and enumerations.
CLASS_KINDS: frozenset[str] = frozenset({
    "class_definition", "class_declaration", "base_specifier", "access_specifier", "field_declaration",
    "friend_declaration", "enum_definition", "enumerator",
})

# Node kinds of functions.
FUNCTION_KINDS: frozenset[str] = frozenset({
    "function_definition", "function_declaration", "parameter", "member_initializer", "lambda",
})

# Node kinds of declarations.
DECLARATION_KINDS: frozenset[str] = frozenset({
    "variable_declaration", "declarator", "initializer", "attribute", "macro_invocation", "macro_specifier",
})

# Node kinds of statements.
STATEMENT_KINDS: frozenset[str] = frozenset({
    "block", "if", "else", "for_statement", "range_for_statement", "while_statement", "do_statement", "switch", "case",
    "default", "break", "continue", "return", "goto", "label", "try", "catch", "throw", "co_return",
    "expression_statement",
})

# Node kinds of expressions.
EXPRESSION_KINDS: frozenset[str] = frozenset({
    "call", "new_expression", "delete_expression", "cast", "identifier", "qualified_name", "template_id", "number",
    "string", "char", "binary", "unary", "conditional", "braced_init",
})

# Other node kinds: comments, directives and unparseable regions.
OTHER_KINDS: frozenset[str] = frozenset({"comment", "directive", "include", "macro_definition", "error"})

# Every node kind of the C++ frontend (plan 24, section 5.5).
NODE_KINDS: frozenset[str] = (SCOPE_KINDS | TEMPLATE_KINDS | CLASS_KINDS | FUNCTION_KINDS | DECLARATION_KINDS
                              | STATEMENT_KINDS | EXPRESSION_KINDS | OTHER_KINDS)

# Node kinds of a function definition or declaration.
FUNCTION_DECLARATION_KINDS: frozenset[str] = frozenset({"function_definition", "function_declaration"})

# Statements that may be the body of a control statement without braces (brace usage, add_braces).
LOOP_AND_IF_KINDS: frozenset[str] = frozenset({"if", "for_statement", "range_for_statement", "while_statement", "do_statement"})

# Code contexts a token or a node can be in (plan 24, section 5.5).
CONTEXTS: frozenset[str] = frozenset({
    "file_scope", "namespace_scope", "class_body", "template_header", "function_header", "function_body",
    "lambda_body", "control_header", "for_header", "condition", "initializer", "attribute", "preprocessor",
    "macro_body", "comment", "string",
})

# Common kinds of plan 20 that stand for several C++ kinds (the others are used as they are), and the structural
# contexts that the generic primitives of JCCS derive from the kinds of the ancestors of a node.
ALIASES: Mapping[str, frozenset[str]] = MappingProxyType({
    "loop": frozenset({"for_statement", "range_for_statement", "while_statement", "do_statement"}),
    "import": frozenset({"include", "import_declaration"}),
    "string": frozenset({"char", "header_name"}),
    "operator": frozenset({"punctuator"}),
    "function_body": frozenset({"function_definition"}),
    "lambda_body": frozenset({"lambda"}),
    "class_body": frozenset({"class_definition"}),
    "namespace_scope": frozenset({"namespace_definition"}),
})

# ---------------------------------------------------------------------------
# Primitives and fixers
# ---------------------------------------------------------------------------

# Data key holding the rendered detail of a finding (message `{code}: {detail}`).
DETAIL: str = "detail"

# Message of the primitives that render their own detail.
DETAIL_MESSAGE: str = "{code}: {detail}"

# Kinds of include groups of the Google order, in their order (the default groups of `cpp:include_order`).
INCLUDE_GROUPS: tuple[str, ...] = ("related", "c_system", "cpp_std", "other", "project")
