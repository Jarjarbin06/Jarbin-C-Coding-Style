"""
    Constants of the C++ addon shared by several of its modules. The module imports nothing from the addon, so the
    manifest (`jccs_cpp.addon`) stays cheap to import and every other module may import it without a cycle.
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

# Directive names that open a conditional block (`#if`, `#ifdef`, `#ifndef`).
CONDITIONAL_OPEN_DIRECTIVES: frozenset[str] = frozenset({"if", "ifdef", "ifndef"})

# Directive names that test a macro: the conditional openers and the branches that test again (`#elif`, C++23
# `#elifdef`, `#elifndef`); a macro named in one is a configuration switch, not a constant (plan 37, HARDEN-23).
CONDITIONAL_TEST_DIRECTIVES: frozenset[str] = CONDITIONAL_OPEN_DIRECTIVES | frozenset({"elif", "elifdef", "elifndef"})

# Assignment operators.
ASSIGNMENT_OPERATORS: frozenset[str] = frozenset({"=", "+=", "-=", "*=", "/=", "%=", "<<=", ">>=", "&=", "^=", "|="})

# cv-qualifiers.
CV_QUALIFIERS: frozenset[str] = frozenset({"const", "volatile"})

# Pointer and reference operators of a declarator (`int* p`, `int& r`, `int&& r`).
POINTER_OPERATORS: frozenset[str] = frozenset({"*", "&", "&&"})

# Opening brackets and the closing bracket of each.
BRACKET_PAIRS: Mapping[str, str] = MappingProxyType({"(": ")", "[": "]", "{": "}"})

# Alternative tokens ([lex.digraph]): keyword tokens whose `operator` field is the operator they spell.
ALTERNATIVE_TOKENS: Mapping[str, str] = MappingProxyType({
    "and": "&&", "and_eq": "&=", "bitand": "&", "bitor": "|", "compl": "~", "not": "!", "not_eq": "!=", "or": "||",
    "or_eq": "|=", "xor": "^", "xor_eq": "^=",
})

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

# Statements that open a scope of their own (their init-statement or declaration lives in it).
SCOPED_STATEMENTS: frozenset[str] = frozenset({
    "block", "for_statement", "range_for_statement", "if", "while_statement", "switch", "catch", "do_statement",
})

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
# Names of the standard library (plan 24, section 5.4)
# ---------------------------------------------------------------------------

# Class templates, alias templates and variable templates of the standard library. The parser has no access to the
# headers, so this list and STD_TYPES decide the declaration or expression ambiguity for the names every project uses.
# Names are unqualified: `std::vector` and `vector` (after a using-directive) are both found through `vector`.
STD_TEMPLATES: frozenset[str] = frozenset({
    "allocator", "array", "atomic", "atomic_ref", "basic_ostream", "basic_istream", "basic_string",
    "basic_string_view", "bitset", "complex", "conditional_t", "decay_t", "deque", "duration",
    "enable_if", "enable_if_t", "expected", "flat_map", "flat_set", "forward_list", "function", "future", "hash",
    "initializer_list", "integral_constant", "is_base_of_v", "is_convertible_v", "is_integral_v", "is_same",
    "is_same_v", "list", "lock_guard", "make_shared", "make_unique", "map", "mdspan", "multimap", "multiset",
    "numeric_limits", "optional", "pair", "priority_queue", "promise", "queue", "remove_cv_t", "remove_reference_t",
    "scoped_lock", "set", "shared_future", "shared_lock", "shared_ptr", "span", "stack", "time_point", "tuple",
    "underlying_type_t", "unique_lock", "unique_ptr", "unordered_map", "unordered_multimap", "unordered_multiset",
    "unordered_set", "valarray", "variant", "vector", "weak_ptr", "static_pointer_cast", "dynamic_pointer_cast",
    "declval", "basic_regex", "char_traits", "coroutine_handle", "generator", "ratio",
    "reference_wrapper", "iterator_traits", "conditional", "decay", "remove_cv", "remove_reference", "type_identity",
    "type_identity_t", "invoke_result_t", "result_of", "common_type_t", "unexpected", "move_only_function",
    "basic_format_string", "format_string", "bit_cast",
})

# Types of the standard library and of the C library: classes, aliases and the fixed-width integer types.
STD_TYPES: frozenset[str] = frozenset({
    "string", "wstring", "u8string", "u16string", "u32string", "string_view", "wstring_view", "u8string_view",
    "ostream", "istream", "iostream", "ostringstream", "istringstream", "stringstream", "ofstream", "ifstream",
    "fstream", "streambuf", "ios", "ios_base", "exception", "runtime_error", "logic_error", "invalid_argument",
    "out_of_range", "length_error", "domain_error", "range_error", "overflow_error", "underflow_error", "bad_alloc",
    "bad_cast", "bad_function_call", "system_error", "error_code", "error_category", "thread", "jthread", "mutex",
    "recursive_mutex", "shared_mutex", "timed_mutex", "condition_variable", "once_flag", "nullptr_t", "byte",
    "size_t", "ssize_t", "ptrdiff_t", "intptr_t", "uintptr_t", "intmax_t", "uintmax_t", "max_align_t", "int8_t",
    "int16_t", "int32_t", "int64_t", "uint8_t", "uint16_t", "uint32_t", "uint64_t", "int_least8_t", "int_least16_t",
    "int_least32_t", "int_least64_t", "uint_least8_t", "uint_least16_t", "uint_least32_t", "uint_least64_t",
    "int_fast8_t", "int_fast16_t", "int_fast32_t", "int_fast64_t", "uint_fast8_t", "uint_fast16_t", "uint_fast32_t",
    "uint_fast64_t", "FILE", "time_t", "clock_t", "va_list", "fpos_t", "div_t", "ldiv_t", "wint_t", "mbstate_t",
    "regex", "smatch", "cmatch", "random_device", "mt19937", "mt19937_64",
    "default_random_engine", "nanoseconds", "microseconds", "milliseconds", "seconds", "minutes", "hours",
    "steady_clock", "system_clock", "high_resolution_clock", "type_info", "type_index", "nothrow_t", "align_val_t",
    "source_location", "stop_token", "stop_source", "strong_ordering", "weak_ordering", "partial_ordering",
    "monostate", "nullopt_t", "in_place_t", "any", "locale", "memory_order", "atomic_flag", "latch", "barrier",
    "counting_semaphore", "binary_semaphore", "stacktrace", "suspend_always", "suspend_never", "true_type",
    "false_type", "error_condition", "errc", "float_t", "double_t", "sig_atomic_t", "wctype_t", "tm", "lconv",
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

# Default of the `constinit_macros` argument (CPPGOOGLE-S8): macros accepted in place of `constinit` on a
# `thread_local` variable (Google's own annotation).
DEFAULT_CONSTINIT_MACROS: tuple[str, ...] = ("ABSL_CONST_INIT",)

# Targets of `cpp:preceding_comment`.
COMMENT_TARGETS: tuple[str, ...] = ("function_declaration", "class_definition", "variable_declaration")

# Descriptions of the targets of `cpp:preceding_comment`, for messages.
TARGET_LABELS: Mapping[str, str] = MappingProxyType({
    "function_declaration": "function", "class_definition": "class", "variable_declaration": "global variable",
})

# Kinds of entities that name a scope a qualified name can use (`A::x`).
SCOPE_TARGETS: frozenset[str] = frozenset({"type", "namespace"})

# ---------------------------------------------------------------------------
# Proofs of the safe-fix verifier (plan 28, CPP2)
# ---------------------------------------------------------------------------

# Proof of a fix that writes an alternative token (`and`) as the punctuator it spells (`&&`).
ALTERNATIVE_TOKENS_PROOF: str = "alternative_tokens"

# Proof of a fix that rewrites a number literal without changing its value or its type (`1.` to `1.0`).
SAME_LITERAL_VALUES_PROOF: str = "same_literal_values"

# ---------------------------------------------------------------------------
# Inline suppression (plan 25, section 6.3; plan 24, section 11.3)
# ---------------------------------------------------------------------------

# Tool name of the clang-tidy suppression comments, for `[suppressions] native`.
CLANG_TIDY_TOOL: str = "clang-tidy"

# End of a NOLINT word: no letter, digit or `_` follows it, so that `NOLINT` never reads `NOLINTNEXTLINE`, `NOLINTBEGIN`
# or `NOLINTEND`, and no form reads a longer word.
NOLINT_WORD_END: str = r"(?![A-Za-z0-9_])"

# Check list of a NOLINT form: `(<check>, <check>)` right after the word. Without it (bare form) the group `names` is
# empty and the comment is reported as never honoured; an unclosed list is read as a bare form.
NOLINT_CHECKS: str = r"(?:\((?P<names>[^()]*)\))?"

# Pattern of `NOLINT(<checks>)`: the line of the comment.
NOLINT_PATTERN: str = r"\bNOLINT" + NOLINT_WORD_END + NOLINT_CHECKS

# Pattern of `NOLINTNEXTLINE(<checks>)`: the next physical line.
NOLINTNEXTLINE_PATTERN: str = r"\bNOLINTNEXTLINE" + NOLINT_WORD_END + NOLINT_CHECKS

# Pattern of `NOLINTBEGIN(<checks>)`: start of a block closed by a NOLINTEND with the same checks.
NOLINTBEGIN_PATTERN: str = r"\bNOLINTBEGIN" + NOLINT_WORD_END + NOLINT_CHECKS

# Pattern of `NOLINTEND(<checks>)`: end of the block of the NOLINTBEGIN with the same checks.
NOLINTEND_PATTERN: str = r"\bNOLINTEND" + NOLINT_WORD_END + NOLINT_CHECKS

# A directive comment: a JCCS directive (`// jccs: ignore[...]`, `/* jccs ignore[...] */`, as the core claims one) or a
# clang-tidy NOLINT form anywhere in the comment. Such a comment is not prose: the comment rules leave it alone (plan
# 37, HARDEN-16).
DIRECTIVE_COMMENT_PATTERN: str = r"\A(?://+|/\*+)[ \t]*(?i:jccs)(?=[ \t]*:|[ \t]+[A-Za-z][A-Za-z-]*\[)|\bNOLINT(?:NEXTLINE|BEGIN|END)?" + NOLINT_WORD_END

# clang-tidy check -> code of the addon, only where the check tests the statement of the rule (plan 24, CPP-09: this
# is not an alias table). A check not listed here, a glob (`google-*`) and a check of another statement are foreign
# names, skipped silently; codes (`CPPCORE-ES47`) and aliases (`ES.76`) are resolved without this table. A check that
# both sets state maps to the rule of each set (`modernize-use-nullptr`: CPPCORE-ES47 and CPPGOOGLE-X8); the active
# set decides which one runs.
CLANG_TIDY_NAMES: Mapping[str, str | tuple[str, ...]] = MappingProxyType({
    "cppcoreguidelines-avoid-const-or-ref-data-members": "CPPCORE-C12",
    "cppcoreguidelines-avoid-do-while": "CPPCORE-ES75",
    "cppcoreguidelines-avoid-goto": "CPPCORE-ES76",
    "cppcoreguidelines-avoid-magic-numbers": "CPPCORE-ES45",
    "cppcoreguidelines-avoid-non-const-global-variables": "CPPCORE-I2",
    "cppcoreguidelines-explicit-virtual-functions": "CPPCORE-C128",
    "cppcoreguidelines-init-variables": "CPPCORE-ES20",
    "cppcoreguidelines-no-malloc": "CPPCORE-R10",
    "cppcoreguidelines-prefer-member-initializer": "CPPCORE-C49",
    "cppcoreguidelines-pro-type-const-cast": "CPPCORE-ES50",
    "cppcoreguidelines-pro-type-reinterpret-cast": "CPPCORE-TYPE1",
    "cppcoreguidelines-special-member-functions": "CPPCORE-C21",
    "cppcoreguidelines-virtual-class-destructor": "CPPCORE-C35",
    "cert-dcl50-cpp": "CPPCORE-ES34",
    "misc-definitions-in-headers": "CPPCORE-SF2",
    "misc-header-include-cycle": "CPPCORE-SF9",
    "modernize-loop-convert": "CPPCORE-ES71",
    "modernize-make-shared": "CPPCORE-R22",
    "modernize-make-unique": "CPPCORE-R23",
    "modernize-redundant-void-arg": "CPPCORE-NL25",
    "modernize-use-nullptr": ("CPPCORE-ES47", "CPPGOOGLE-X8"),
    "readability-isolate-declaration": "CPPCORE-NL21",
    "google-build-namespaces": "CPPCORE-SF21",
    "google-build-using-namespace": "CPPGOOGLE-S1",
    "google-default-arguments": "CPPGOOGLE-F2",
    "google-explicit-constructor": "CPPGOOGLE-C1",
    "google-readability-braces-around-statements": "CPPGOOGLE-L6",
    "google-readability-casting": "CPPGOOGLE-X3",
    "google-readability-namespace-comments": "CPPGOOGLE-S6",
    "google-readability-todo": "CPPGOOGLE-D2",
    "modernize-use-override": "CPPGOOGLE-C4",
    "modernize-use-using": "CPPGOOGLE-X16",
})
