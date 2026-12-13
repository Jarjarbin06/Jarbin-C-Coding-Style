"""
    Constants of the TypeScript addon shared by several of its modules (plan 27). The module imports nothing from the
    addon, so the manifest (`jccs_typescript.addon`) stays cheap to import and every other module may import it without
    a cycle. The node kinds, contexts and aliases of the syntax tree live in `jccs_typescript.nodes`.
"""
from collections.abc import Mapping
from types import MappingProxyType


# ---------------------------------------------------------------------------
# Addon and language
# ---------------------------------------------------------------------------

# Name of the addon, for the manifest and `project_view(run).settings` (the `[addon:<name>]` values).
ADDON_NAME: str = "typescript"

# Name of the language of the addon.
LANGUAGE: str = "typescript"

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

# Token kinds the parser never reads: trivia, comment directives and the hashbang line.
NOT_SYNTAX_KINDS: frozenset[str] = TRIVIA_KINDS | {"directive", "hashbang"}

# Token kinds a whitespace-only edit may change.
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

# ---------------------------------------------------------------------------
# Verifier (plan 27, section 5.9)
# ---------------------------------------------------------------------------

# Proof of a fixer that changes whitespace and newlines only.
PROOF_WHITESPACE: str = "whitespace"

# Proof of a fixer that changes tokens the normalised syntax tree proves equal.
PROOF_TREE: str = "tree"

# Proofs a fixer may declare (its `proof` attribute).
PROOFS: frozenset[str] = frozenset({PROOF_WHITESPACE, PROOF_TREE})
