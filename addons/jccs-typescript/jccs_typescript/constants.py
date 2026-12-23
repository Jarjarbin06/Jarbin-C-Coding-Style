"""
    Constants of the TypeScript addon shared by several of its modules (plan 27). The module imports nothing from the
    addon, so the manifest (`jccs_typescript.addon`) stays cheap to import and every other module may import it without
    a cycle. The node kinds that several modules read and the aliases of the syntax tree live here; the other kind
    groups, the code contexts and the `Vocabulary` live in `jccs_typescript.nodes`.
"""
import re
from collections.abc import Mapping
from types import MappingProxyType
from typing import Any

from jccs_api import NativeExample, NativeScope, NativeSuppression, NextLine


# ---------------------------------------------------------------------------
# Addon and language
# ---------------------------------------------------------------------------

# Name of the addon, for the manifest and `project_view(run).settings` (the `[addon:<name>]` values).
ADDON_NAME: str = "typescript"

# Name of the language of the addon.
LANGUAGE: str = "typescript"

# Key of `FixContext.parameters` the core sets from `[jccs] rename_public` (plan 37, HARDEN-02): whether an unsafe
# rename may change an exported name.
RENAME_PUBLIC_PARAMETER: str = "rename_public"

# Languages of every primitive and fixer of the addon.
LANGUAGES: tuple[str, ...] = (LANGUAGE,)

# Kind of the TypeScript source files (the first kind: `[files] <glob> = typescript` gives it).
SOURCE_KIND: str = "source"

# Kind of the declaration files (`*.d.ts`), claimed through the multi-dot globs of JCCS 3.4.0 (plan 27, TS-04).
DECLARATION_KIND: str = "declaration"

# Kind of the TSX files: JSX syntax on, angle-bracket type assertions off.
TSX_KIND: str = "tsx"

# Globs of the TypeScript source files (claim strength 2).
SOURCE_GLOBS: tuple[str, ...] = ("*.ts", "*.mts", "*.cts")

# Globs of the declaration files; they win over `*.ts` by the specific-claim rule of JCCS 3.4.0.
DECLARATION_GLOBS: tuple[str, ...] = ("*.d.ts", "*.d.mts", "*.d.cts")

# Globs of the TSX files.
TSX_GLOBS: tuple[str, ...] = ("*.tsx",)

# Name of the package manifest, read for the public entry points (plan 27, section 5.7).
PACKAGE_FILE: str = "package.json"

# Project files the frontend reads once per run (plan 27, section 5.7): the default tsconfig, the usual parent of an
# `extends` chain (`tsconfig.base.json`, read only to follow `extends`) and the package manifest. JCCS hands the
# frontend only the files its manifest declares: a tsconfig or a parent with another name is not read.
PROJECT_FILES: tuple[str, ...] = ("tsconfig.json", "tsconfig.base.json", PACKAGE_FILE)

# ---------------------------------------------------------------------------
# Settings of `[addon:typescript]` (plan 27, section 11.2)
# ---------------------------------------------------------------------------

# Key of the tsconfig path, relative to the project root.
TSCONFIG_KEY: str = "tsconfig"

# Key of the globs of the modules whose exports are the public API.
ENTRY_POINTS_KEY: str = "entry_points"

# Key of the globs of the test files.
TEST_FILES_KEY: str = "test_files"

# Default tsconfig path.
DEFAULT_TSCONFIG: str = "tsconfig.json"

# Default entry points: none (the `main`, `types` and `exports` of `package.json` are used).
DEFAULT_ENTRY_POINTS: tuple[str, ...] = ()

# Default globs of the test files.
DEFAULT_TEST_FILES: tuple[str, ...] = ("*.test.ts", "*.spec.ts", "*_test.ts", "**/__tests__/**")

# ---------------------------------------------------------------------------
# Tokens (plan 27, section 5.2)
# ---------------------------------------------------------------------------

# Token kinds.
TOKEN_KINDS: frozenset[str] = frozenset({
    "identifier", "private_name", "keyword", "number", "bigint", "string", "template_head", "template_middle",
    "template_tail", "template_string", "regex", "punctuator", "comment", "jsdoc", "directive", "hashbang", "jsx_text",
    "whitespace", "newline", "unknown",
})

# Token kinds that carry no meaning.
TRIVIA_KINDS: frozenset[str] = frozenset({"whitespace", "newline", "comment", "jsdoc"})

# Token kinds the parser never reads: trivia, comment directives and the hashbang line. They are not code: the
# primitives skip them when looking for the code before or after a token, and between a JSDoc and what it documents.
NOT_SYNTAX_KINDS: frozenset[str] = TRIVIA_KINDS | {"directive", "hashbang"}

# Token kinds that are only layout: the kinds a whitespace-only edit may change.
LAYOUT_KINDS: frozenset[str] = frozenset({"whitespace", "newline"})

# Template token kinds.
TEMPLATE_KINDS: frozenset[str] = frozenset({"template_head", "template_middle", "template_tail", "template_string"})

# Reserved words of ECMAScript: `keyword` tokens. Every other word, contextual keywords included, is an `identifier`.
RESERVED_WORDS: frozenset[str] = frozenset({
    "break", "case", "catch", "class", "const", "continue", "debugger", "default", "delete", "do", "else", "enum",
    "export", "extends", "false", "finally", "for", "function", "if", "import", "in", "instanceof", "new", "null",
    "return", "super", "switch", "this", "throw", "true", "try", "typeof", "var", "void", "while", "with",
})

# Contextual keywords: `identifier` tokens whose role the parser records in the field `keyword` (plan 27, section 5.2).
CONTEXTUAL_KEYWORDS: frozenset[str] = frozenset({
    "abstract", "accessor", "any", "as", "asserts", "async", "await", "bigint", "boolean", "constructor", "declare",
    "from", "get", "global", "implements", "infer", "interface", "is", "keyof", "let", "module", "namespace", "never",
    "number", "object", "of", "out", "override", "private", "protected", "public", "readonly", "require", "satisfies",
    "set", "static", "string", "symbol", "type", "undefined", "unique", "unknown", "using", "yield",
})

# Names of the newline terminators (field `terminator` of a `newline` token), by their text.
NEWLINE_NAMES: Mapping[str, str] = MappingProxyType({"\n": "lf", "\r\n": "crlf", "\r": "cr", " ": "ls", " ": "ps"})

# Kinds of the escape sequences of a string (field `escapes`).
ESCAPE_KINDS: frozenset[str] = frozenset({"special", "hex", "unicode", "legacy_octal", "line_continuation", "identity"})

# Comment directives of the TypeScript compiler (field `directive` of a `directive` token).
TS_DIRECTIVES: frozenset[str] = frozenset({"ts-ignore", "ts-expect-error", "ts-nocheck", "ts-check"})

# Escape sequences of a string or template.
ESCAPE_PATTERN: re.Pattern[str] = re.compile(
    r"\\(?:(?P<line>\r\n|[\n\r\u2028\u2029])|u\{(?P<code>[0-9A-Fa-f]+)\}|u(?P<u4>[0-9A-Fa-f]{4})|x(?P<x2>[0-9A-Fa-f]{2})"
    r"|(?P<octal>[0-7]{1,3}|[89])|(?P<char>[\s\S]))"
)

# Keywords after which a `/` starts a regular expression (heuristic of `tokenize` and of the error-region skip).
REGEX_AFTER_KEYWORDS: frozenset[str] = frozenset({
    "return", "typeof", "case", "do", "else", "in", "of", "new", "delete", "void", "throw", "instanceof", "yield", "await",
})

# Texts of the closing brackets: the code they start is not the code a comment before them documents, and they end
# the expression a fixer reads.
CLOSING_BRACKETS: frozenset[str] = frozenset({")", "]", "}"})

# ---------------------------------------------------------------------------
# Statement terminators (plan 27, section 5.4)
# ---------------------------------------------------------------------------

# The statement ends with a `;` token.
TERMINATOR_EXPLICIT: str = "explicit"

# Automatic semicolon insertion at a line break.
TERMINATOR_ASI_NEWLINE: str = "asi_newline"

# Automatic semicolon insertion before a `}` on the same line (a line break before it gives `asi_newline`).
TERMINATOR_ASI_BRACE: str = "asi_brace"

# Automatic semicolon insertion at the end of the file.
TERMINATOR_ASI_EOF: str = "asi_eof"

# Automatic semicolon insertion after the `)` of a `do ... while (...)` on the same line (ECMAScript section 12.10.1).
TERMINATOR_ASI_DO_WHILE: str = "asi_do_while"

# A member of an interface or a type literal ends with `,`.
TERMINATOR_COMMA: str = "comma"

# The statement takes no terminator (block, `if`, function and class declarations).
TERMINATOR_NONE: str = "none"

# Every terminator value.
TERMINATORS: frozenset[str] = frozenset({
    TERMINATOR_EXPLICIT, TERMINATOR_ASI_NEWLINE, TERMINATOR_ASI_BRACE, TERMINATOR_ASI_EOF, TERMINATOR_ASI_DO_WHILE,
    TERMINATOR_COMMA, TERMINATOR_NONE,
})

# ---------------------------------------------------------------------------
# Parser
# ---------------------------------------------------------------------------

# Nesting deeper than this (statements, expressions, types, JSX elements, binding patterns) becomes one `error` node
# instead of a recursion error (plan 27, section 5.3).
MAX_DEPTH: int = 100

# Recovery mode of a statement sequence (file, block, case clause).
RECOVER_STATEMENT: int = 0

# Recovery mode of a member sequence (class body, interface body, type literal).
RECOVER_MEMBER: int = 1

# Confidence of a unit without error node.
CONFIDENCE_FULL: str = "full"

# Confidence of a unit with at least one error node.
CONFIDENCE_PARTIAL: str = "partial"

# Assignment operators.
ASSIGNMENT_OPERATORS: frozenset[str] = frozenset({
    "=", "+=", "-=", "*=", "/=", "%=", "**=", "<<=", ">>=", ">>>=", "&=", "|=", "^=", "&&=", "||=", "??=",
})

# Logical operators (node `logical`); every other binary operator gives a `binary` node.
LOGICAL_OPERATORS: frozenset[str] = frozenset({"&&", "||", "??"})

# Precedence of the binary operators, from `??` (lowest) to `**` (highest); `as` and `satisfies` bind like `<`.
BINARY_PRECEDENCE: Mapping[str, int] = MappingProxyType({
    "??": 1, "||": 2, "&&": 3, "|": 4, "^": 5, "&": 6,
    "==": 7, "!=": 7, "===": 7, "!==": 7,
    "<": 8, ">": 8, "<=": 8, ">=": 8, "instanceof": 8, "in": 8, "as": 8, "satisfies": 8,
    "<<": 9, ">>": 9, ">>>": 9,
    "+": 10, "-": 10,
    "*": 11, "/": 11, "%": 11,
    "**": 12,
})

# Keyword types (node `keyword_type`, field `keyword`).
KEYWORD_TYPES: frozenset[str] = frozenset({
    "any", "unknown", "never", "object", "string", "number", "boolean", "symbol", "bigint", "void", "undefined", "null",
})

# Modifiers of class members (plan 27, section 5.3).
MEMBER_MODIFIERS: frozenset[str] = frozenset({
    "public", "private", "protected", "static", "readonly", "override", "declare", "accessor", "abstract",
})

# Modifiers of constructor parameters (parameter properties).
PARAMETER_MODIFIERS: frozenset[str] = frozenset({"public", "private", "protected", "readonly", "override"})

# Visibility modifiers.
VISIBILITIES: frozenset[str] = frozenset({"public", "private", "protected"})

# Keywords after which a line break ends an error region (plan 27, TR4): they start a statement.
STATEMENT_KEYWORDS: frozenset[str] = frozenset({
    "break", "class", "const", "continue", "debugger", "do", "enum", "export", "for", "function", "if", "import",
    "return", "switch", "throw", "try", "var", "while", "with", "let", "interface", "type", "namespace", "module",
    "declare", "abstract", "async", "using",
})

# ---------------------------------------------------------------------------
# Syntax tree (plan 27, section 5.5)
# ---------------------------------------------------------------------------

# Shared empty fields of the nodes that have none (never mutated: `TsNode.set` replaces it by a dict).
EMPTY_FIELDS: Mapping[str, Any] = MappingProxyType({})

# Node kinds of expressions (`instantiation_expression` is `f<T>` without a call, TypeScript 4.7).
EXPRESSION_KINDS: frozenset[str] = frozenset({
    "call", "new_expression", "member_access", "element_access", "identifier", "this", "super", "arrow_function",
    "function_expression", "object_literal", "property_assignment", "spread", "array_literal", "template_literal",
    "tagged_template", "string", "number", "bigint", "regex", "null", "boolean", "binary", "logical", "assignment",
    "unary", "update", "conditional", "parenthesized", "as_expression", "type_assertion", "satisfies_expression",
    "non_null", "await", "yield", "delete", "typeof", "void", "comma", "instantiation_expression",
})

# Node kinds of types.
TYPE_KINDS: frozenset[str] = frozenset({
    "type_reference", "array_type", "tuple_type", "union_type", "intersection_type", "function_type",
    "constructor_type", "type_literal", "property_signature", "method_signature", "call_signature",
    "construct_signature", "mapped_type", "conditional_type", "infer_type", "indexed_access_type", "type_operator",
    "type_query", "import_type", "literal_type", "template_literal_type", "type_predicate", "parenthesized_type",
    "keyword_type", "this_type",
})

# Node kinds of JSX (kind `typescript:tsx` only).
JSX_KINDS: frozenset[str] = frozenset({
    "jsx_element", "jsx_self_closing", "jsx_fragment", "jsx_attribute", "jsx_spread_attribute", "jsx_expression",
    "jsx_text",
})

# Node kinds of the JSX elements that have a tag name (a fragment has none): a rename rewrites the tag of a renamed
# binding, and a lower-case tag is an intrinsic element, not a reference.
JSX_ELEMENT_KINDS: frozenset[str] = frozenset({"jsx_element", "jsx_self_closing"})

# Kinds of the functions that may have a body (`function_definition` alias and `function_body` context). A
# `function_declaration` or `method_declaration` without body (an overload) keeps its kind: its field `body` is None.
FUNCTION_LIKE_KINDS: frozenset[str] = frozenset({
    "function_declaration", "method_declaration", "constructor", "accessor", "function_expression", "arrow_function",
})

# Node kinds of the function expressions (arrow functions included): as the initializer of a variable, the variable
# is function-like (its JSDoc template, its exported form) and the signature of the function is its type.
FUNCTION_VALUE_KINDS: frozenset[str] = frozenset({"arrow_function", "function_expression"})

# Node kinds with an argument list (field `arguments`): calls and `new` expressions.
CALL_KINDS: frozenset[str] = frozenset({"call", "new_expression"})

# Expression kinds that wrap an operand without changing its value: parentheses and the type-only wrappers (`(x)`,
# `x!`, `x as T`, `x satisfies T`, `<T>x`). Seen through them, the operand is still the value, the callee or the
# assignment target (`(a) = 1`, `a! = 1`).
VALUE_WRAPPERS: frozenset[str] = frozenset({"parenthesized", "non_null", "as_expression", "satisfies_expression", "type_assertion"})

# Node kinds of classes: a declaration or an expression (their members have kinds of their own).
CLASS_KINDS: tuple[str, ...] = ("class_declaration", "class_expression")

# Class member kinds that have a name: the members `typescript:object_keys` checks (class_member_names), the members
# a member rename handles, and the members whose computed name `['constructor']` is not the constructor (verifier).
NAMED_MEMBER_KINDS: frozenset[str] = frozenset({"property_declaration", "method_declaration", "accessor"})

# Node kinds of comments and directives placed in the tree: never statements, members or parts of a declaration,
# no binding and no reference; the verifier compares them as a sequence, not by their place in the tree.
COMMENT_KINDS: frozenset[str] = frozenset({"comment", "jsdoc", "directive", "triple_slash_directive"})

# Kinds of the comments themselves, as tokens and as nodes placed in the tree: `//`, `/* */` and JSDoc, without the
# compiler and triple-slash directives of COMMENT_KINDS. A fixer refuses an edit that would drop, move or rewrite one
# (a JSDoc per overload, a comment inside a rewritten expression), and a rename rewrites the names they mention.
PLAIN_COMMENT_KINDS: frozenset[str] = frozenset({"comment", "jsdoc"})

# Token kinds of comments, the compiler directives (`// @ts-ignore`) included.
COMMENT_TOKEN_KINDS: frozenset[str] = PLAIN_COMMENT_KINDS | {"directive"}

# Common kinds of plan 20 that stand for several TypeScript kinds (the others are used as they are), and the
# structural contexts that the generic primitives of JCCS derive from the kinds of the ancestors of a node.
ALIASES: Mapping[str, frozenset[str]] = MappingProxyType({
    "loop": frozenset({"for_statement", "for_in_statement", "for_of_statement", "while_statement", "do_statement"}),
    "import": frozenset({"import_declaration", "import_equals"}),
    "class_definition": frozenset({"class_declaration", "class_expression"}),
    "function_definition": FUNCTION_LIKE_KINDS,
    "type_assertion": frozenset({"as_expression"}),
    "operator": frozenset({"punctuator"}),
    "function_body": FUNCTION_LIKE_KINDS - {"arrow_function"},
    "arrow_body": frozenset({"arrow_function"}),
    "class_body": frozenset({"class_declaration", "class_expression"}),
    "interface_body": frozenset({"interface_declaration"}),
    "namespace_body": frozenset({"namespace_declaration"}),
    "jsx": JSX_KINDS,
    "template": frozenset({"template_literal", "tagged_template", "template_literal_type"}),
})

# Memo key of every node of the tree, in walk order.
NODES_KEY: str = "nodes:"

# ---------------------------------------------------------------------------
# Scopes and built-in globals (plan 27, section 5.6)
# ---------------------------------------------------------------------------

# Meaning of a binding or a reference: the value space (variables, functions, classes, enums, namespaces).
VALUE: int = 1

# Meaning: the type space (interfaces, type aliases, classes, enums, type parameters).
TYPE: int = 2

# Meaning: the namespace space (namespaces, enums, the head of a qualified type name).
NAMESPACE: int = 4

# Every meaning (imports, whose target is unknown without the other file; export specifiers).
ANY: int = VALUE | TYPE | NAMESPACE

# Built-in error classes of ECMAScript (`Error` and every standard subclass, `SuppressedError` of explicit resource
# management included).
ECMASCRIPT_ERRORS: frozenset[str] = frozenset({
    "Error", "AggregateError", "EvalError", "RangeError", "ReferenceError", "SyntaxError", "TypeError", "URIError",
    "SuppressedError",
})

# Error classes of the hosts (browsers and Node.js) that extend `Error`.
HOST_ERRORS: frozenset[str] = frozenset({"DOMException"})

# Every built-in error class: the classes `new` must be used with and that `throw` expects (Google
# `#instantiate-errors-using-new`, `#only-throw-errors`).
ERROR_CLASSES: frozenset[str] = ECMASCRIPT_ERRORS | HOST_ERRORS

# Wrapper constructors of the primitive types (Google `#wrapper-objects-for-primitive-types`, `#wrapper-types`).
WRAPPER_CONSTRUCTORS: frozenset[str] = frozenset({"String", "Number", "Boolean", "Symbol", "BigInt", "Object"})

# ECMAScript constructors and classes (the errors are in ECMASCRIPT_ERRORS).
ECMASCRIPT_CONSTRUCTORS: frozenset[str] = frozenset({
    "Array", "ArrayBuffer", "AsyncDisposableStack", "BigInt", "BigInt64Array", "BigUint64Array", "Boolean", "DataView",
    "Date", "DisposableStack", "FinalizationRegistry", "Float16Array", "Float32Array", "Float64Array", "Function",
    "Int8Array", "Int16Array", "Int32Array", "Iterator", "Map", "Number", "Object", "Promise", "Proxy", "RegExp", "Set",
    "SharedArrayBuffer", "String", "Symbol", "Uint8Array", "Uint8ClampedArray", "Uint16Array", "Uint32Array", "WeakMap",
    "WeakRef", "WeakSet",
}) | ECMASCRIPT_ERRORS

# ECMAScript namespace objects (no constructor).
ECMASCRIPT_NAMESPACES: frozenset[str] = frozenset({"Atomics", "Intl", "JSON", "Math", "Reflect"})

# ECMAScript global functions (`escape` and `unescape` are Annex B, non-standard for Google `#non-standard-features`).
ECMASCRIPT_FUNCTIONS: frozenset[str] = frozenset({
    "decodeURI", "decodeURIComponent", "encodeURI", "encodeURIComponent", "escape", "eval", "isFinite", "isNaN",
    "parseFloat", "parseInt", "unescape",
})

# ECMAScript global values.
ECMASCRIPT_VALUES: frozenset[str] = frozenset({"globalThis", "Infinity", "NaN", "undefined"})

# Every ECMAScript global name.
ECMASCRIPT_GLOBALS: frozenset[str] = ECMASCRIPT_CONSTRUCTORS | ECMASCRIPT_NAMESPACES | ECMASCRIPT_FUNCTIONS | ECMASCRIPT_VALUES

# Common globals of browsers (window, workers) that rules treat as known: the global objects, the console, timers,
# storage, networking and the DOM classes most code names.
BROWSER_GLOBALS: frozenset[str] = frozenset({
    "AbortController", "AbortSignal", "Blob", "BroadcastChannel", "CustomEvent", "DOMException", "Document", "Element",
    "Event", "EventSource", "EventTarget", "File", "FileReader", "FormData", "HTMLElement", "Headers", "Image",
    "IntersectionObserver", "MessageChannel", "MutationObserver", "Node", "Request", "ResizeObserver", "Response",
    "TextDecoder", "TextEncoder", "URL", "URLSearchParams", "WebSocket", "Window", "Worker", "XMLHttpRequest", "alert",
    "atob", "btoa", "cancelAnimationFrame", "clearInterval", "clearTimeout", "confirm", "console", "crypto",
    "customElements", "document", "fetch", "frames", "history", "indexedDB", "localStorage", "location", "navigator",
    "opener", "parent", "performance", "postMessage", "prompt", "queueMicrotask", "requestAnimationFrame",
    "requestIdleCallback", "screen", "self", "sessionStorage", "setInterval", "setTimeout", "structuredClone", "top",
    "window",
})

# Globals of Node.js (CommonJS module variables included).
NODE_GLOBALS: frozenset[str] = frozenset({
    "Buffer", "__dirname", "__filename", "clearImmediate", "exports", "global", "module", "process", "require",
    "setImmediate",
})

# Every global name the rules treat as a known built-in (plan 27, section 5.6).
BUILTIN_GLOBALS: frozenset[str] = ECMASCRIPT_GLOBALS | BROWSER_GLOBALS | NODE_GLOBALS | HOST_ERRORS

# Built-in objects whose properties and prototypes may not be modified (Google `#modifying-built-in-objects`): the
# ECMAScript constructors and namespaces, and the DOM classes and global objects of the browsers.
BUILTIN_OBJECTS: frozenset[str] = ECMASCRIPT_CONSTRUCTORS | ECMASCRIPT_NAMESPACES | HOST_ERRORS | frozenset({
    "Document", "Element", "Event", "EventTarget", "HTMLElement", "Node", "Window", "document", "globalThis", "window",
})

# Names of the global object: their properties are the global scope (assigning one is TSGOOGLE-X15, not a change of a
# built-in object).
GLOBAL_OBJECT_NAMES: frozenset[str] = frozenset({"globalThis", "window", "self", "global"})

# Global names of `parseInt` (Google `#coercing-to-numbers`): `number_parse` replaces them by `Number(s)` when the
# radix is the literal 10.
PARSE_INT_NAMES: frozenset[str] = frozenset({"parseInt", "Number.parseInt"})

# ---------------------------------------------------------------------------
# Module resolution and the module index (plan 27, section 5.8)
# ---------------------------------------------------------------------------

# Extensions tried, in order, after a relative or aliased specifier without a TypeScript extension.
RESOLVE_EXTENSIONS: tuple[str, ...] = (".ts", ".tsx", ".d.ts", ".mts", ".d.mts", ".cts", ".d.cts")

# JavaScript extension of an ESM specifier -> TypeScript sources it stands for (`./x.js` imports `./x.ts`).
JS_TO_TS_EXTENSIONS: Mapping[str, tuple[str, ...]] = MappingProxyType({
    ".js": (".ts", ".tsx", ".d.ts"), ".jsx": (".tsx",), ".mjs": (".mts", ".d.mts"), ".cjs": (".cts", ".d.cts"),
})

# Name of the index file of a folder, tried with RESOLVE_EXTENSIONS after the other candidates.
INDEX_NAME: str = "index"

# Imported name that stands for every export of a module (namespace import, `require`, `import()`, `import("x").T`).
ALL_NAMES: str = "*"

# Exported name of a default export.
DEFAULT_NAME: str = "default"

# Exported name of an `export =` assignment.
ASSIGNMENT_NAME: str = "="

# Prefixes of a relative module specifier.
RELATIVE_PREFIXES: tuple[str, ...] = ("./", "../")

# Keywords of the variable statements whose bindings can be reassigned (mutable exports).
MUTABLE_KEYWORDS: frozenset[str] = frozenset({"let", "var"})

# ---------------------------------------------------------------------------
# Verifier (plan 27, section 5.9)
# ---------------------------------------------------------------------------

# Proof of a fixer that changes whitespace and newlines only.
PROOF_WHITESPACE: str = "whitespace"

# Proof of a fixer that changes tokens the normalised syntax tree proves equal.
PROOF_TREE: str = "tree"

# Proofs a fixer may declare (its `proof` attribute).
PROOFS: frozenset[str] = frozenset({PROOF_WHITESPACE, PROOF_TREE})

# Strict forms of the loose equality operators: what the `strict_equality` fixer writes, and what the tree proof
# accepts for a comparison of one primitive type.
STRICT_OPERATORS: Mapping[str, str] = MappingProxyType({"==": "===", "!=": "!=="})

# ---------------------------------------------------------------------------
# JSDoc and comments (plan 27, sections 5.5 and 7.2)
# ---------------------------------------------------------------------------

# Position of a JSDoc between the decorators of a declaration and the declaration.
AFTER_DECORATORS: str = "after_decorators"

# Characters a comment box or a separator line is drawn with (Google `#multi-line-comments`).
BOX_CHARACTERS: frozenset[str] = frozenset("*-=#_~+/\\|")

# Fewest drawing characters on one comment line for it to be a box line (`---` stays a Markdown rule).
BOX_MIN_LENGTH: int = 4

# Tags whose continuation lines are code or free text, never checked for their wrap indentation.
FREE_LAYOUT_TAGS: frozenset[str] = frozenset({"example"})

# Tags that name a parameter.
PARAMETER_TAG_NAMES: frozenset[str] = frozenset({"param", "arg", "argument"})

# Block tags recognised in the middle of a line (`@param left @param right` combines two tags).
KNOWN_BLOCK_TAGS: frozenset[str] = frozenset({
    "param", "arg", "argument", "return", "returns", "throws", "exception", "deprecated", "see", "template", "example",
    "fileoverview", "license", "override", "implements", "enum", "private", "protected", "public", "const", "define",
    "export", "extends", "nocollapse", "suppress", "type", "typedef", "desc", "author", "since", "todo", "abstract",
    "readonly", "internal", "remarks", "defaultValue", "default", "yields", "property", "prop",
})

# A block tag written after other text on its line.
INNER_TAG_PATTERN: re.Pattern[str] = re.compile(r"(?<=\s)@([A-Za-z][\w-]*)\b")

# Inline code spans, removed before looking for tags in a line.
CODE_SPAN_PATTERN: re.Pattern[str] = re.compile(r"`[^`]*`")

# Base forms of verbs that a description in the imperative starts with ("Return the sum" instead of "Returns the sum").
IMPERATIVE_VERBS: frozenset[str] = frozenset({
    "add", "append", "apply", "build", "calculate", "call", "check", "clear", "close", "compare", "compute", "convert",
    "copy", "create", "delete", "determine", "dispatch", "emit", "ensure", "fetch", "filter", "find", "format",
    "generate", "get", "handle", "hide", "initialize", "initialise", "insert", "load", "log", "make", "merge", "move",
    "open", "parse", "print", "process", "push", "read", "register", "remove", "render", "reset", "resolve", "retrieve",
    "return", "run", "save", "select", "send", "set", "show", "sort", "start", "stop", "store", "toggle", "update",
    "validate", "write",
})

# Words of a comment that hold license or copyright information.
LICENSE_PATTERN: re.Pattern[str] = re.compile(r"\b(?:copyright|licen[cs]ed?|spdx-license-identifier)\b|\(c\)|©", re.IGNORECASE)

# Comments read by tools, never documentation nor prose (`// eslint-disable-next-line`, `// prettier-ignore`, a JCCS
# directive `// jccs: ignore[...]`, also in the form the core reports malformed, `// jccs ignore[...]`): the comment rules
# leave them alone (plan 37, HARDEN-16).
PRAGMA_PATTERN: re.Pattern[str] = re.compile(r"^(?://|/\*)\s*(?:eslint|tslint:|prettier-ignore|istanbul|c8\b|jccs(?:[ \t]*:|[ \t]+[A-Za-z][A-Za-z-]*\[)|@ts-|global\b|jshint)",
                                             re.IGNORECASE)

# A parameter-name comment (`/* name= */` or the legacy `/* name */`).
CALL_COMMENT_PATTERN: re.Pattern[str] = re.compile(r"^/\*\s*([A-Za-z_$][\w$]*)\s*(=?)\s*\*/$")

# ---------------------------------------------------------------------------
# Layout and file structure (plan 27, section 7.2)
# ---------------------------------------------------------------------------

# Whitespace characters other than the space and the line terminators (ECMAScript WhiteSpace and Unicode spaces).
OTHER_WHITESPACE: re.Pattern[str] = re.compile("[\t\v\f\xa0﻿\x85  -   　]")

# A license or copyright JSDoc tag.
LICENSE_TAG: re.Pattern[str] = re.compile(r"@(?:license|preserve)\b")

# The @fileoverview tag.
FILEOVERVIEW_TAG: re.Pattern[str] = re.compile(r"@fileoverview\b")

# ---------------------------------------------------------------------------
# Findings, arguments and node kinds of the primitives (plan 27, sections 7.4 to 7.6)
# ---------------------------------------------------------------------------

# Data key of the rendered detail of a finding (`{detail}` in messages).
DETAIL: str = "detail"

# Default message of the primitives that render a `{detail}` (functions, expressions, control flow, types).
DETAIL_MESSAGE: str = "{code}: {detail}"

# Choices of `exported` and of the other three-valued filters.
TRISTATE: tuple[str, ...] = ("any", "true", "false")

# Kinds of the statements whose blocks are control-statement blocks (Google `#control-flow-statements-and-blocks`).
CONTROL_BLOCK_PARENTS: frozenset[str] = frozenset({
    "if", "else", "for_statement", "for_in_statement", "for_of_statement", "while_statement", "do_statement", "try", "catch", "finally",
})

# Statements with a `condition` field: it is implicitly coerced to a boolean (Google `#implicit-coercion`), and an
# assignment may be written in it.
CONDITION_STATEMENTS: frozenset[str] = frozenset({"if", "while_statement", "do_statement", "for_statement"})

# Member kinds of an object literal whose key is checked.
OBJECT_MEMBER_KINDS: frozenset[str] = frozenset({"property_assignment", "accessor"})

# Literal kinds that read nothing: a field initializer of one does not depend on the constructor, and
# `move_field_initializer` moves it to the field declaration (plan 28, T-50).
CONSTANT_KINDS: frozenset[str] = frozenset({"string", "number", "bigint", "boolean", "null", "regex"})

# Position of the `options` argument of the built-in error constructors (1 when absent).
OPTIONS_INDEX: Mapping[str, int] = {"AggregateError": 2}

# Built-in error classes whose constructor takes no `ErrorOptions`.
NO_OPTIONS: frozenset[str] = frozenset({"DOMException", "SuppressedError"})

# Wrapper object types and the primitive type each one stands for (`Object` has no primitive: `object` is not the
# same type, it refuses primitives).
WRAPPER_PRIMITIVES: MappingProxyType = MappingProxyType({
    "Number": "number", "String": "string", "Boolean": "boolean", "Symbol": "symbol", "Object": "object",
})

# Choices of `object_type` of `typescript:types` (plan 28, T-79): `none` leaves `Object` alone (`object` refuses the
# primitives that `Object` accepts), `object` writes the non-primitive type.
OBJECT_TYPE_CHOICES: tuple[str, ...] = ("none", "object")

# ---------------------------------------------------------------------------
# Renames of the fixers (plan 28, TS1)
# ---------------------------------------------------------------------------

# Binding kinds a file-local rename handles (T-10): variables, parameters, functions, type parameters and namespace
# imports. Classes, interfaces, type aliases and enums are types other files name (T-11).
BINDING_KINDS: frozenset[str] = frozenset({"var", "let", "const", "using", "parameter", "catch", "function", "type_parameter", "import"})

# Binding kinds a project rename handles (T-11): those of T-10 and the types other files name (classes, interfaces,
# type aliases, enums). Namespaces merge with other declarations and are not renamed.
PROJECT_KINDS: frozenset[str] = BINDING_KINDS | {"class", "interface", "type", "enum"}

# ---------------------------------------------------------------------------
# Native inline suppression forms (plan 27, section 11.3; plan 25, section 6)
# ---------------------------------------------------------------------------

# Tool name of the ESLint forms in `[suppressions] native`.
ESLINT_TOOL: str = "eslint"

# Tool name of the TSLint forms in `[suppressions] native`.
TSLINT_TOOL: str = "tslint"

# ESLint and typescript-eslint rules -> codes of the rules of this addon that check the same statement (plan 27, TS-09:
# not an alias table), one per ruleset at most (`one-var` is TSGOOGLE-V4 in `google` and TSCORE-S7 in `core`). Left out
# on purpose: TSCORE-D3 for `@typescript-eslint/no-explicit-any` (the core guidance accepts no suppressed `any`:
# `any_allow_with_suppression = false`), and rules whose default options check another statement: `curly` (all
# bodies), `no-array-constructor` (allows `Array(n)`), `quotes`, `radix`, `no-eval` (eval only), `no-cond-assign`,
# `@typescript-eslint/ban-ts-comment`, `@typescript-eslint/consistent-type-assertions`, `@typescript-eslint/
# triple-slash-reference`, `@typescript-eslint/unified-signatures` (two rules of one set), and rules of other plugins.
ESLINT_NAMES: Mapping[str, str | tuple[str, ...]] = MappingProxyType({
    "eqeqeq": "TSGOOGLE-K20",
    "no-var": "TSGOOGLE-V1",
    "prefer-const": "TSGOOGLE-V2",
    "one-var": ("TSGOOGLE-V4", "TSCORE-S7"),
    "no-object-constructor": "TSGOOGLE-V10",
    "no-new-object": "TSGOOGLE-V10",
    "guard-for-in": "TSGOOGLE-V11",
    "no-throw-literal": "TSGOOGLE-K11",
    "default-case": "TSGOOGLE-K17",
    "default-case-last": "TSGOOGLE-K18",
    "no-fallthrough": "TSGOOGLE-K19",
    "no-new-wrappers": "TSGOOGLE-X7",
    "no-debugger": "TSGOOGLE-X10",
    "no-with": "TSGOOGLE-X11",
    "no-extend-native": "TSGOOGLE-X14",
    "no-octal-escape": "TSGOOGLE-B4",
    "no-multi-str": "TSGOOGLE-P2",
    "no-useless-constructor": "TSGOOGLE-C11",
    "prefer-rest-params": "TSGOOGLE-F13",
    "prefer-spread": "TSGOOGLE-F15",
    "semi": "TSGOOGLE-X8",
    "@typescript-eslint/array-type": "TSGOOGLE-T11",
    "@typescript-eslint/consistent-type-definitions": "TSGOOGLE-T10",
    "@typescript-eslint/no-explicit-any": "TSGOOGLE-T15",
    "@typescript-eslint/no-for-in-array": "TSGOOGLE-K6",
    "@typescript-eslint/no-inferrable-types": "TSGOOGLE-T1",
    "@typescript-eslint/no-namespace": "TSGOOGLE-S20",
    "@typescript-eslint/no-require-imports": "TSGOOGLE-S24",
    "@typescript-eslint/no-this-alias": "TSGOOGLE-F5",
    "@typescript-eslint/no-useless-constructor": "TSGOOGLE-C11",
    "@typescript-eslint/no-wrapper-object-types": ("TSGOOGLE-T19", "TSCORE-D1"),
    "@typescript-eslint/only-throw-error": "TSGOOGLE-K11",
    "@typescript-eslint/prefer-namespace-keyword": "TSGOOGLE-S22",
    "@typescript-eslint/no-unnecessary-type-parameters": "TSCORE-H1",
})

# TSLint rules -> code of the rule of this addon that checks the same statement (same criterion as ESLINT_NAMES); the
# Google guide shows `// tslint:disable-next-line:no-any` in `#overridden-and-implemented-members`.
TSLINT_NAMES: Mapping[str, str | tuple[str, ...]] = MappingProxyType({
    "triple-equals": "TSGOOGLE-K20",
    "no-var-keyword": "TSGOOGLE-V1",
    "prefer-const": "TSGOOGLE-V2",
    "one-variable-per-declaration": ("TSGOOGLE-V4", "TSCORE-S7"),
    "forin": "TSGOOGLE-V11",
    "switch-default": "TSGOOGLE-K17",
    "no-switch-case-fall-through": "TSGOOGLE-K19",
    "no-construct": "TSGOOGLE-X7",
    "no-debugger": "TSGOOGLE-X10",
    "semicolon": "TSGOOGLE-X8",
    "array-type": "TSGOOGLE-T11",
    "interface-over-type-literal": "TSGOOGLE-T10",
    "no-any": "TSGOOGLE-T15",
    "no-for-in-array": "TSGOOGLE-K6",
    "no-inferrable-types": "TSGOOGLE-T1",
    "no-namespace": "TSGOOGLE-S20",
    "no-internal-module": "TSGOOGLE-S22",
    "no-require-imports": "TSGOOGLE-S24",
    "no-var-requires": "TSGOOGLE-S24",
    "no-this-assignment": "TSGOOGLE-F5",
})

# One ESLint rule name: plain (`eqeqeq`) or of a plugin (`@typescript-eslint/array-type`); a glob (`*`) is no name.
ESLINT_NAME: str = r"[@\w][\w@/-]*"

# The rule list of an ESLint comment, then its optional description after ` -- `; anything else after the keyword
# (nothing, a description only, a glob, a list without commas) leaves `names` empty: a bare form, never honoured.
ESLINT_TAIL: str = rf"(?:\s+(?P<names>{ESLINT_NAME}(?:\s*,\s*{ESLINT_NAME})*)(?:\s+-{{2,}}(?:\s.*)?)?\s*$|(?:\s.*)?$)"

# One TSLint rule name, and the space-separated rule list after `:`.
TSLINT_NAME: str = r"[\w@/-]+"

# Native forms of the TypeScript files, tried in this order (the first that matches wins). The comment segment of a
# line comment starts with `//`; the segment of a `/* */` comment is one of its lines without the markers. ESLint
# reads `eslint-disable` and `eslint-enable` in block comments only, so their patterns refuse `//`. A block always
# needs its `eslint-enable` (same list): an `eslint-disable` left open is reported never honoured, also in the header
# (the core cannot tell a file-wide form from an open block). `@ts-ignore`, `@ts-expect-error` and `@ts-nocheck` are
# `directive` tokens, never read: compiler directives, not suppressions (TSGOOGLE-R1).
NATIVE_SUPPRESSIONS: tuple[NativeSuppression, ...] = (
    NativeSuppression(ESLINT_TOOL, "eslint-disable-next-line", r"^(?://)?\s*eslint-disable-next-line" + ESLINT_TAIL, scope=NativeScope.NEXT_LINE,
                      next_line=NextLine.PHYSICAL, names=ESLINT_NAMES, case_sensitive=True,
                      examples=(NativeExample("// eslint-disable-next-line eqeqeq -- legacy comparison", ("TSGOOGLE-K20",)),)),
    NativeSuppression(ESLINT_TOOL, "eslint-disable-line", r"^(?://)?\s*eslint-disable-line" + ESLINT_TAIL, names=ESLINT_NAMES, case_sensitive=True,
                      examples=(NativeExample("// eslint-disable-line eqeqeq, one-var", ("TSGOOGLE-K20", "TSGOOGLE-V4", "TSCORE-S7")),
                                NativeExample("/* eslint-disable-line no-var */", ("TSGOOGLE-V1",)), NativeExample("// eslint-disable-line"))),
    NativeSuppression(ESLINT_TOOL, "eslint-disable", r"^\s*eslint-disable" + ESLINT_TAIL, scope=NativeScope.BEGIN, names=ESLINT_NAMES,
                      case_sensitive=True, header_file=True,
                      examples=(NativeExample("/* eslint-disable eqeqeq */", ("TSGOOGLE-K20",)),
                                NativeExample("/* eslint-disable\n   eqeqeq,\n   no-var\n */", ("TSGOOGLE-K20", "TSGOOGLE-V1")))),
    NativeSuppression(ESLINT_TOOL, "eslint-enable", r"^\s*eslint-enable" + ESLINT_TAIL, scope=NativeScope.END, names=ESLINT_NAMES, case_sensitive=True,
                      examples=(NativeExample("/* eslint-enable eqeqeq */", ("TSGOOGLE-K20",)),)),
    NativeSuppression(TSLINT_TOOL, "tslint:disable-next-line",
                      rf"^(?://)?\s*tslint:disable-next-line(?::(?P<names>{TSLINT_NAME}(?: +{TSLINT_NAME})*)\s*$|(?:[\s:].*)?$)",
                      scope=NativeScope.NEXT_LINE, next_line=NextLine.PHYSICAL, separator=" ", names=TSLINT_NAMES, case_sensitive=True,
                      examples=(NativeExample("// tslint:disable-next-line:triple-equals no-var-keyword", ("TSGOOGLE-K20", "TSGOOGLE-V1")),)),
    # `tslint:disable` and `tslint:disable-line` without a rule: recognised, never honoured (blanket forms).
    NativeSuppression(TSLINT_TOOL, "tslint:disable", r"^(?://)?\s*tslint:disable(?:-line)?(?P<names>)\s*$", case_sensitive=True,
                      examples=(NativeExample("// tslint:disable-line"),)),
)
