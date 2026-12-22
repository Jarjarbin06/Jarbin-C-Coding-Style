import re
from pathlib import PurePosixPath

from sources.analysis.directives import Directive, MacroDefinition
from sources.analysis.lexer import tokenize
from sources.analysis.source import Line
from sources.analysis.syntax import Node
from sources.analysis.tokens import Token
from sources.analysis.unit import CUnit, FunctionInfo, ParameterInfo
from sources.constants import (
    ASM_INSTRUCTION_END,
    BRACE_BODY_FIELDS,
    CONDITIONAL_OPENERS,
    DECLARATION_NODE_KINDS,
    DO_WHILE_CLOSING,
    DO_WHILE_OPENING,
    HEX_DIGITS,
    INDENT_WIDTH,
    LITERAL_START,
    MEMBER_OPERATORS,
    RECORD_SPECIFIERS,
    SAFE_AFTER_PARAMETER,
    SAFE_BEFORE_PARAMETER,
    SIMPLE_STATEMENT_KINDS,
    STATEMENT_BOUNDARIES,
    TAG_KEYWORDS,
)
from sources.enums import NodeKind, TokenKind
from sources.fixers.base import Fixer, delete_line, leading_whitespace, only_layout_between, token_at
from sources.fixers.model import Edit, FixContext
from sources.fixers.case import is_reserved_name
from sources.fixers.verify import (
    added_directives_only,
    alias_tokens,
    code_items,
    do_while_body,
    inserted_tokens_only,
    literal_values,
    parenthesized_parameters,
    removed_tokens_only,
    replaced_tokens_only,
    reparse,
    same_concatenated_literals,
    same_declarations,
    same_tree_modulo_braces,
    syntax_health,
    type_names_of,
    wrapped_macro_body,
)
from sources.rules.primitives.constructs import _asm_templates as asm_templates
from sources.rules.primitives.directives import IncludeGuard
from sources.rules.primitives.layout import ends_line, next_code, previous_code, starts_line


# Tokens that open the body of a control statement (`fix_braces`): the `)` of a condition, `else` and `do`.
BODY_HEADERS: frozenset[str] = frozenset({")", "else", "do"})

# A name written in upper case, taken for a macro (a call of it may expand to several statements).
MACRO_NAME: re.Pattern[str] = re.compile(r"[A-Z][A-Z0-9_]*")

# Callee of the allocators whose cast `kernel_alloc` removes (CLINUX-A1 `cast`).
KERNEL_ALLOCATOR: re.Pattern[str] = re.compile(r"(?:kv?|v)[mz]alloc\w*")

# Parents of a cast expression where the void pointer of an allocator converts by itself (initializer, right side of
# an assignment, returned value, argument), by the field that holds the cast (None: any position, the arguments).
CONVERTING_PARENTS: dict[NodeKind, str | None] = {
    NodeKind.INIT_DECLARATOR: "value",
    NodeKind.ASSIGNMENT_EXPRESSION: "right",
    NodeKind.RETURN_STATEMENT: "value",
    NodeKind.CALL_EXPRESSION: None,
}

# Keywords a parenthesised macro body may hold outside parentheses (`macro_body`): any other one is a type, a
# storage class or a statement, which parentheses would break.
EXPRESSION_KEYWORDS: frozenset[str] = frozenset({"sizeof", "_Alignof", "alignof", "__alignof__"})

# Punctuators that a macro body wrapped by `macro_body` must not hold at depth 0: statements, blocks, initializer lists
# and the comma, which parentheses would turn from an argument separator into a comma operator.
NON_EXPRESSION_PUNCTUATORS: frozenset[str] = frozenset({";", "{", "}", ",", "=", "#", "##", "[["})

# Operators that cannot start an expression (a macro body made of the end of an expression).
BINARY_ONLY_OPERATORS: frozenset[str] = frozenset({
    "/", "%", "|", "^", "<<", ">>", "<", ">", "<=", ">=", "==", "!=", "&&", "||", "?", ":", ".", "->", ",", "=",
})

# Tokens a macro body wrapped by `macro_body` may end with besides an identifier, a constant or a string.
EXPRESSION_ENDS: frozenset[str] = frozenset({")", "]", "++", "--"})

# Reason of the include guard problem that `insert_include_guard` fixes: the header has no guard at all
# (`rules/primitives/directives.py:IncludeGuard`); any other reason is a partial guard, left to the author.
MISSING_GUARD: str = "missing #ifndef"

# Normalised text of the directive an include guard replaces (`language_extensions` `pragma_once`).
PRAGMA_ONCE: str = "#pragma once"

# Operand of a `#pragma once` directive, as `language_extensions` `pragma_once` finds it.
PRAGMA_ONCE_OPERAND: re.Pattern[str] = re.compile(r"once\b")

# Characters of a file name that an include guard name replaces with `_` (`my-list.h` gives `MY_LIST_H_`).
GUARD_NAME_SEPARATORS: re.Pattern[str] = re.compile(r"[^A-Za-z0-9]")

# Guard opened by `#ifndef X` or `#if !defined X` (a partial guard when its `#define X` follows).
GUARD_OPENER: re.Pattern[str] = re.compile(r"!\s*defined\s*\(?\s*(\w+)\s*\)?\s*")

# Identifiers of attribute lists, which a parenthesised macro body cannot hold.
ATTRIBUTE_WORDS: frozenset[str] = frozenset({"__attribute__", "__attribute", "__declspec", "_Pragma", "__asm__", "asm"})

# Escape sequence `replace_escape_e` writes for `\e` (V-11).
ESCAPE_HEX: str = "\\x1B"

# Escape sequence `replace_escape_e` writes for `\e` before a hex digit, which a hex escape would swallow (`"\eA"`
# would read `\x1BA`).
ESCAPE_OCTAL: str = "\\033"

# Headers that declare `true` and `false` (`bool_literals`, V-28): the C header and the kernel one.
BOOL_HEADERS: frozenset[str] = frozenset({"stdbool.h", "linux/types.h"})

# Boolean literal written for each integer value (`bool_literals`, V-28).
BOOL_LITERALS: dict[str, str] = {"0": "false", "1": "true"}

# Aspect of CLINUX-V5 whose `!!` `bool_literals` removes (V-29).
DOUBLE_NEGATION: str = "double_negation"

# Names of the boolean type when the check binds no `type_names` (`bool_literals`, V-29).
DEFAULT_BOOL_TYPES: tuple[str, ...] = ("bool", "_Bool")

# Headers that define ARRAY_SIZE (`kernel_macros`, V-26).
ARRAY_SIZE_HEADERS: frozenset[str] = frozenset({"linux/kernel.h", "linux/array_size.h"})

# Name of the kernel macro `kernel_macros` writes for `sizeof(a) / sizeof(a[0])` (V-26).
ARRAY_SIZE_MACRO: str = "ARRAY_SIZE"

# Check of CLINUX-A2 whose `sizeof(((struct s *)0)->f)` `kernel_macros` rewrites (V-27).
SIZEOF_FIELD_CHECK: str = "sizeof_field"

# Name of the kernel macro `kernel_macros` writes for `sizeof(((struct s *)0)->f)` (V-27).
SIZEOF_FIELD_MACRO: str = "sizeof_field"

# Headers that define sizeof_field (`kernel_macros`, V-27).
SIZEOF_FIELD_HEADERS: frozenset[str] = frozenset({"linux/stddef.h"})

# Callee of the allocators whose `sizeof(struct s)` argument `kernel_alloc` rewrites (CLINUX-A1 `structure_name`).
SIZED_ALLOCATOR: re.Pattern[str] = re.compile(r"(?:kv?|v)[mz]alloc")

# Array allocator `kernel_alloc` writes for each allocator called with a product of a count and a size (CLINUX-A1
# `array`, V-19): the allocators its message names.
ARRAY_ALLOCATORS: dict[str, str] = {"kmalloc": "kmalloc_objs", "kzalloc": "kzalloc_objs"}

# Keywords that start a declaration (`macro_body` refuses a do-while block around one: it would scope the name).
DECLARATION_KEYWORDS: frozenset[str] = frozenset({
    "auto", "char", "const", "double", "enum", "extern", "float", "inline", "int", "long", "register", "restrict",
    "short", "signed", "static", "struct", "typedef", "union", "unsigned", "void", "volatile", "_Bool", "_Atomic",
    "_Thread_local", "__thread",
})

# Keywords whose meaning a do-while block changes (`macro_body`, V-46): they would act on the new loop.
LOOP_CONTROL_KEYWORDS: frozenset[str] = frozenset({"break", "continue", "case", "default"})

# Tokens a macro body wrapped in a do-while block may end with (V-46): the end of an expression or of a statement.
STATEMENT_ENDS: frozenset[str] = frozenset({";", ")", "]", "}", "++", "--"})

# Qualifiers that may follow the stars of a type (`macro_body`, V-45: `x * const)` is a type).
POINTER_QUALIFIERS: frozenset[str] = frozenset({"*", "const", "volatile", "restrict"})

# Aspect of CLINUX-H1 whose object-like macro body `macro_body` wraps in parentheses (V-44; the default).
CONSTANT_PARENTHESES: str = "constant_parentheses"

# Aspect of CLINUX-H1 whose parameter uses `macro_body` wraps in parentheses (V-45).
PARAMETER_PARENTHESES: str = "parameter_parentheses"

# Aspect of CLINUX-H1 whose statements `macro_body` wraps in a do-while block (V-46).
MULTIPLE_STATEMENTS: str = "multiple_statements"


# Standard keyword `standard_keyword` writes for each GNU spelling (`language_extensions` `keyword`, V-33).
KEYWORD_ALIASES: dict[str, str] = {
    "__inline": "inline",
    "__inline__": "inline",
    "__restrict": "restrict",
    "__restrict__": "restrict",
    "__const": "const",
    "__signed__": "signed",
    "__volatile__": "volatile",
    "__alignof__": "_Alignof",
}

# GNU alignment operator, rewritten only before a parenthesized type name (`_Alignof` takes no expression).
ALIGNOF_EXTENSION: str = "__alignof__"

# Keywords that start a type name (`standard_keyword`: the operand of `__alignof__` is a type).
TYPE_STARTS: frozenset[str] = frozenset({
    "void", "char", "short", "int", "long", "float", "double", "signed", "unsigned", "_Bool", "bool", "_Complex",
    "struct", "union", "enum", "const", "volatile",
})

# An integer literal without suffix, decimal, octal or hexadecimal (`define_to_enum`, V-35).
INTEGER_LITERAL: re.Pattern[str] = re.compile(r"0[xX][0-9A-Fa-f]+|[0-9]+")

# Largest value of an `int` on the targets JCCS checks (32 bits): a larger constant is not an `int` literal.
INT_MAX: int = 2 ** 31 - 1

# Macros that a header shared with assembly tests (`define_to_enum` leaves such a file alone: plan 28, question 2).
ASSEMBLY_MACROS: frozenset[str] = frozenset({"__ASSEMBLY__", "__ASSEMBLER__"})

# A feature test macro, which must be defined before the first system include (`include_instead_of_declaration`).
FEATURE_TEST_MACRO: re.Pattern[str] = re.compile(r"_\w*_SOURCE\b|_FILE_OFFSET_BITS\b|_TIME_BITS\b")

# End of a template piece at an instruction boundary: a `\n` escape, then tabs and spaces (`split_asm_template`).
ASM_LINE_END: re.Pattern[str] = re.compile(r"(?<!\\)(?:\\\\)*\\n(?:\\t|[ \t])*$")

# Name of the `_ONCE` variant `warn_once` writes for each warning macro (CLINUX-A3 `warn_on_once`, V-40).
WARN_ONCE_NAMES: dict[str, str] = {"WARN_ON": "WARN_ON_ONCE", "WARN": "WARN_ONCE"}

# Header that declares each system function of CGNU-A14 (`include_instead_of_declaration`, V-39), by header. The
# names follow `rules/sets/gnu/advanced/data/system_functions.txt`; a function missing here is not fixed.
HEADER_FUNCTIONS: dict[str, tuple[str, ...]] = {
    "stdlib.h": (
        "abort", "abs", "atexit", "atof", "atoi", "atol", "atoll", "bsearch", "calloc", "div", "exit", "_Exit", "free",
        "getenv", "labs", "llabs", "ldiv", "malloc", "mblen", "mbstowcs", "mbtowc", "qsort", "quick_exit", "rand",
        "realloc", "srand", "strtod", "strtof", "strtol", "strtold", "strtoll", "strtoul", "strtoull", "system",
        "wcstombs", "wctomb", "aligned_alloc", "mkstemp", "mkdtemp",
    ),
    "string.h": (
        "memchr", "memcmp", "memcpy", "memmove", "memset", "strcat", "strchr", "strcmp", "strcoll", "strcpy", "strcspn",
        "strerror", "strlen", "strncat", "strncmp", "strncpy", "strpbrk", "strrchr", "strspn", "strstr", "strtok",
        "strxfrm", "strdup", "strndup", "strnlen", "strsignal", "strtok_r", "strerror_r", "stpcpy", "stpncpy",
    ),
    "strings.h": ("strcasecmp", "strncasecmp"),
    "ctype.h": (
        "isalnum", "isalpha", "isblank", "iscntrl", "isdigit", "isgraph", "islower", "isprint", "ispunct", "isspace",
        "isupper", "isxdigit", "tolower", "toupper",
    ),
    "stdio.h": (
        "clearerr", "fclose", "feof", "ferror", "fflush", "fgetc", "fgetpos", "fgets", "fopen", "fprintf", "fputc",
        "fputs", "fread", "freopen", "fscanf", "fseek", "fsetpos", "ftell", "fwrite", "getc", "getchar", "gets",
        "perror", "printf", "putc", "putchar", "puts", "remove", "rename", "rewind", "scanf", "setbuf", "setvbuf",
        "snprintf", "sprintf", "sscanf", "tmpfile", "tmpnam", "ungetc", "vfprintf", "vfscanf", "vprintf", "vscanf",
        "vsnprintf", "vsprintf", "vsscanf", "fdopen", "fileno", "popen", "pclose", "getline", "getdelim", "dprintf",
        "fmemopen", "open_memstream",
    ),
    "time.h": (
        "asctime", "clock", "ctime", "difftime", "gmtime", "localtime", "mktime", "strftime", "time", "gmtime_r",
        "localtime_r", "nanosleep",
    ),
    "setjmp.h": ("setjmp", "longjmp"),
    "signal.h": (
        "signal", "raise", "sigaction", "sigemptyset", "sigfillset", "sigaddset", "sigdelset", "sigismember",
        "sigprocmask", "sigsuspend", "kill",
    ),
    "math.h": (
        "acos", "asin", "atan", "atan2", "ceil", "cos", "cosh", "exp", "fabs", "floor", "fmod", "frexp", "ldexp", "log",
        "log10", "modf", "pow", "sin", "sinh", "sqrt", "tan", "tanh",
    ),
    "unistd.h": (
        "access", "alarm", "chdir", "chown", "close", "dup", "dup2", "execl", "execle", "execlp", "execv", "execve",
        "execvp", "_exit", "fork", "fsync", "ftruncate", "getcwd", "getegid", "geteuid", "getgid", "getpid", "getppid",
        "getuid", "isatty", "link", "lseek", "pipe", "read", "readlink", "rmdir", "setgid", "setsid", "setuid", "sleep",
        "symlink", "sysconf", "truncate", "unlink", "write", "getopt",
    ),
    "fcntl.h": ("creat", "open", "fcntl"),
    "sys/stat.h": ("mkdir", "stat", "fstat", "lstat", "umask", "chmod", "fchmod"),
    "dirent.h": ("opendir", "closedir", "readdir"),
    "sys/wait.h": ("wait", "waitpid"),
    "sys/mman.h": ("mmap", "munmap"),
    "sys/ioctl.h": ("ioctl",),
    "getopt.h": ("getopt_long",),
    "locale.h": ("setlocale", "localeconv"),
    "libintl.h": ("gettext", "ngettext", "dgettext", "textdomain", "bindtextdomain"),
    "iconv.h": ("iconv", "iconv_open", "iconv_close"),
}

# Header of each system function (`HEADER_FUNCTIONS` inverted).
SYSTEM_HEADERS: dict[str, str] = {function: header for header, functions in HEADER_FUNCTIONS.items() for function in functions}


def proof_units(context: FixContext, after: str) -> tuple[CUnit, CUnit]:
    """
        The original and the fixed text of a C file parsed alike, with the type names of the original unit (the proofs
        that compare syntax trees).

        Parameters
        ----------
        context : FixContext
            File (text before the fix) and its unit.
        after : str
            Text with the edits of the fix applied.

        Returns
        ----------
        tuple[CUnit, CUnit]
            (before, after).
    """
    names: frozenset[str] = type_names_of(context.unit) if context.unit is not None else frozenset()
    path: str = context.source.path
    return reparse(path, context.source.text, names), reparse(path, after, names)


def node_at(unit: CUnit, line: int, column: int, *kinds: NodeKind) -> Node | None:
    """
        Outermost node of some kinds whose first token is at a position (the position of a diagnostic).

        Parameters
        ----------
        unit : CUnit
            The file.
        line : int
            1-based line.
        column : int
            1-based column.
        *kinds : NodeKind
            Kinds accepted.

        Returns
        ----------
        Node | None
            The node, or None.
    """
    for node in unit.tree.walk():
        if node.kind in kinds and node.first is not None and node.first.line == line and node.first.column == column:
            return node
    return None


def has_trivia_between(unit: CUnit, first: Token, last: Token) -> bool:
    """
        Whether a comment, a line splice or a directive lies between two tokens, both included.

        Parameters
        ----------
        unit : CUnit
            The file.
        first : Token
            First token.
        last : Token
            Last token.

        Returns
        ----------
        bool
            True when the range holds one.
    """
    return any(token.kind in (TokenKind.COMMENT, TokenKind.LINE_SPLICE, TokenKind.DIRECTIVE) or token.in_directive for token in unit.tokens[first.index:last.index + 1])


def starts_inside_token(unit: CUnit, line: Line) -> bool:
    """
        Whether a line starts inside a token that spans lines (a block comment or a string continuation).

        Parameters
        ----------
        unit : CUnit
            The file.
        line : Line
            The line.

        Returns
        ----------
        bool
            True when no token starts at the start of the line.
    """
    tokens: list[Token] = unit.tokens_on_line(line.number)
    return not tokens or tokens[0].offset != line.start


def macro_names(context: FixContext) -> frozenset[str]:
    """
        Names of the macros a fix must take into account: those of the file, and those of every other file of the
        project (`FixContext.project.macro_names`, plan 28 C5; empty without a project).

        Parameters
        ----------
        context : FixContext
            The fix context.

        Returns
        ----------
        frozenset[str]
            The names.
    """
    own: frozenset[str] = frozenset(macro.name for macro in context.unit.macros) if context.unit is not None else frozenset()
    return own | context.project.macro_names()


def mentioned_elsewhere(context: FixContext, name: str) -> bool:
    """
        Whether another C file of the project than the file being fixed holds a name as a word, in code, directives,
        comments or strings (`FixContext.project.files`): what another file can see or define is never renamed or
        reused by an in-file fix (plan 28, FIXES-08). The texts are searched, so that no unit is built.

        Parameters
        ----------
        context : FixContext
            The fix context.
        name : str
            The name.

        Returns
        ----------
        bool
            True when another file mentions it (False without a project).
    """
    word: re.Pattern[str] = re.compile(rf"(?<![A-Za-z0-9_$]){re.escape(name)}(?![A-Za-z0-9_$])")
    own: str = context.project.path or context.source.path
    return any(source.path != own and word.search(source.text) is not None for source in context.project.files("c"))



def nodes_at(unit: CUnit, line: int, column: int, *kinds: NodeKind) -> list[Node]:
    """
        Every node of some kinds whose first token is at a position, outermost first (`node_at` gives the first one).

        Parameters
        ----------
        unit : CUnit
            The file.
        line : int
            1-based line.
        column : int
            1-based column.
        *kinds : NodeKind
            Kinds accepted.

        Returns
        ----------
        list[Node]
            The nodes.
    """
    return [node for node in unit.tree.walk() if node.kind in kinds and node.first is not None and node.first.line == line and node.first.column == column]


def healthy(context: FixContext, after: str) -> bool:
    """
        The `health` proof of a fix alone (plan 28, C2): the fixed text, parsed like the original, has no new parse
        error region and as many functions (`syntax_health`).

        Parameters
        ----------
        context : FixContext
            File (text before the fix) and its unit.
        after : str
            Text with the edits of the fix applied.

        Returns
        ----------
        bool
            True when the proof holds (False without a unit).
    """
    if context.unit is None:
        return False
    old, new = proof_units(context, after)
    return syntax_health(old, new) is None


def reaches_header(context: FixContext, headers: frozenset[str]) -> bool:
    """
        Whether the file includes one of some headers, directly or through the project headers it includes
        (`FixProject.resolve_include`, plan 28 C5; only the direct includes without a project view).

        Parameters
        ----------
        context : FixContext
            The fix context.
        headers : frozenset[str]
            Include targets looked for, as written between the delimiters (`linux/types.h`).

        Returns
        ----------
        bool
            True when one of them is included.
    """
    if context.unit is None:
        return False
    own: str = context.project.path or context.source.path
    seen: set[str] = {own}
    pending: list[tuple[str, CUnit]] = [(own, context.unit)]
    while pending:
        path, unit = pending.pop()
        for include in unit.includes:
            if include.target in headers:
                return True
            resolved: str | None = None if include.system else context.project.resolve_include(include.target, path)
            if resolved is None or resolved in seen:
                continue
            seen.add(resolved)
            other: object = context.project.unit(resolved)
            if isinstance(other, CUnit):
                pending.append((resolved, other))
    return False


def plain_declarator(item: Node) -> Node:
    """
        The declarator of a declarator list item (the declarator of an INIT_DECLARATOR).

        Parameters
        ----------
        item : Node
            The item.

        Returns
        ----------
        Node
            The declarator.
    """
    return item.fields["declarator"] if item.kind is NodeKind.INIT_DECLARATOR else item


def unparenthesized(node: Node | None) -> Node | None:
    """
        A node without the parentheses around it.

        Parameters
        ----------
        node : Node | None
            The node.

        Returns
        ----------
        Node | None
            The innermost expression.
    """
    while node is not None and node.kind is NodeKind.PARENTHESIZED_EXPRESSION:
        node = node.fields.get("expression")
    return node


def visible_declarators(unit: CUnit, node: Node, name: str) -> list[tuple[Node, Node]]:
    """
        Every declaration of a name that a use inside a function may see: the parameters of the function, every
        declaration of its body (any block: a shadowing name counts) and the file-scope declarations. A fixer that
        needs the type of a name refuses unless there is exactly one.

        Parameters
        ----------
        unit : CUnit
            The file.
        node : Node
            A node inside the function (or at file scope).
        name : str
            The name.

        Returns
        ----------
        list[tuple[Node, Node]]
            (PARAMETER or DECLARATION, its declarator) for each one.
    """
    found: list[tuple[Node, Node]] = []
    function: Node | None = node if node.kind is NodeKind.FUNCTION_DEFINITION else node.nearest(NodeKind.FUNCTION_DEFINITION)
    declarations: list[Node] = [child for child in unit.tree.children if child.kind is NodeKind.DECLARATION]
    if function is not None:
        parameters: Node | None = function.fields["declarator"].fields.get("parameters")
        for parameter in getattr(parameters, "fields", {}).get("parameters") or ():
            if parameter.name == name and parameter.fields.get("declarator") is not None:
                found.append((parameter, parameter.fields["declarator"]))
        body: Node | None = function.fields.get("body")
        if body is not None:
            declarations.extend(body.descendants(NodeKind.DECLARATION))
    for declaration in declarations:
        for item in declaration.fields.get("declarators") or ():
            declarator: Node = plain_declarator(item)
            if declarator.name == name:
                found.append((declaration, declarator))
    return found

class VoidParameterList(Fixer):
    """
        C-F6 `empty_list` (plan 28, V-12): write `void` between the empty parentheses of a function or function
        pointer declarator, `f()` becoming `f(void)` (valid C++ too). Left alone: parentheses with a comment or a
        splice between them, a declarator in a directive or an unparsed region, and a declarator named by a macro of the
        file or of another file of the project (generated by the macro, `macro_names`). Proof: the only new token is `void` (`inserted_tokens_only`), and the file has
        as many functions.
        (Fixer)
    """

    kind = "void_parameter_list"
    languages = ("c",)
    description = "write void in an empty parameter list"
    proofs = ("inserted_tokens_only",)

    def proof(self, context: FixContext, after: str) -> bool:
        """
            The only token added is `void`, and the number of functions is the same.

            Parameters
            ----------
            context : FixContext
                File (text before the fix), diagnostic and check parameters.
            after : str
                Text of the file with the edits of the fix applied.

            Returns
            ----------
            bool
                True when the proof holds.
        """
        if context.unit is None or not inserted_tokens_only(context.source.text, after, ("void",)):
            return False
        old, new = proof_units(context, after)
        return len(new.functions) == len(old.functions) and len(new.errors) <= len(old.errors)

    def propose(self, context: FixContext) -> tuple[Edit, ...]:
        """
            Compute the edits (see class description).

            Parameters
            ----------
            context : FixContext
                File, diagnostic and check parameters.

            Returns
            ----------
            tuple[Edit, ...]
                The edits.
        """
        unit: CUnit | None = context.unit
        location = context.diagnostic.location
        if unit is None:
            return ()
        parameters: Node | None = node_at(unit, location.line, location.column, NodeKind.PARAMETER_LIST)
        if parameters is None or not parameters.fields.get("empty") or parameters.first is None or parameters.last is None:
            return ()
        opening, closing = parameters.first, parameters.last
        if opening.text != "(" or closing.text != ")" or has_trivia_between(unit, opening, closing) or unit.in_error(opening.offset):
            return ()
        declarator: Node | None = parameters.parent
        if declarator is not None and declarator.fields.get("name") in macro_names(context):
            return ()
        return (Edit(opening.end_offset, closing.offset, "void"),)


class SplitDeclaration(Fixer):
    """
        C-L5 `one_per_statement`, CGNU-L7 `spanning`, CLINUX-L5 `one_per_line` (plan 28, V-13): split a declaration of
        several variables or fields into one declaration per line, `int *a, b = 2;` becoming `int *a;` and
        `int b = 2;`: the specifiers are repeated with the gap that followed them, each declarator keeps its stars and
        its initializer, every new line takes the indentation of the declaration. Left alone: specifiers that define a
        body (`struct { ... } a, b;`), a typedef, `register` arrays (a VLA size would be evaluated again), the
        declaration of a `for` header, a comment, a splice or a directive inside, a declaration that does not start
        its line or whose specifiers span lines, an unparsed region. A split that makes a function too long (C-F4,
        CLINUX-F3) is rejected by the regression check (plan 28, C3). Proof: `same_declarations`.
        (Fixer)
    """

    kind = "split_declaration"
    languages = ("c",)
    description = "declare one variable per declaration"
    proofs = ("same_declarations",)

    def proof(self, context: FixContext, after: str) -> bool:
        """
            Same declarators, specifiers and initializers in order, and nothing else changed (`same_declarations`).

            Parameters
            ----------
            context : FixContext
                File (text before the fix), diagnostic and check parameters.
            after : str
                Text of the file with the edits of the fix applied.

            Returns
            ----------
            bool
                True when the proof holds.
        """
        if context.unit is None:
            return False
        old, new = proof_units(context, after)
        return same_declarations(old, new) and len(new.errors) <= len(old.errors) and len(new.functions) == len(old.functions)

    @staticmethod
    def _splittable(unit: CUnit, declaration: Node) -> bool:
        """
            Whether a declaration may be split (see class description).

            Parameters
            ----------
            unit : CUnit
                The file.
            declaration : Node
                A DECLARATION or FIELD_DECLARATION.

            Returns
            ----------
            bool
                True when it may.
        """
        declarators: tuple[Node, ...] = tuple(declaration.fields.get("declarators") or ())
        first: Token | None = declaration.first
        last: Token | None = declaration.last
        if len(declarators) < 2 or first is None or last is None or last.text != ";" or any(item.first is None or item.last is None for item in declarators):
            return False
        specifiers: object = declaration.fields.get("specifiers")
        storage: set[str] = set(getattr(specifiers, "storage", ())) | set(declaration.fields.get("storage") or ())
        type_node: Node | None = getattr(specifiers, "type_node", None)
        if "typedef" in storage or (type_node is not None and type_node.fields.get("has_body")) or any(token.text == "{" for token in getattr(specifiers, "tokens", ())):
            return False
        if "register" in storage and any("array" in (item.fields.get("suffixes") or ()) or item.kind is NodeKind.INIT_DECLARATOR for item in declarators):
            return False
        parent: Node | None = declaration.parent
        if parent is not None and parent.kind is NodeKind.FOR_STATEMENT:
            return False
        return not has_trivia_between(unit, first, last) and not unit.in_error(first.offset) and starts_line(unit, first)

    def propose(self, context: FixContext) -> tuple[Edit, ...]:
        """
            Compute the edits (see class description).

            Parameters
            ----------
            context : FixContext
                File, diagnostic and check parameters.

            Returns
            ----------
            tuple[Edit, ...]
                The edits.
        """
        unit: CUnit | None = context.unit
        location = context.diagnostic.location
        if unit is None:
            return ()
        declaration: Node | None = node_at(unit, location.line, location.column, *DECLARATION_NODE_KINDS)
        if declaration is None or not self._splittable(unit, declaration):
            return ()
        declarators: tuple[Node, ...] = tuple(declaration.fields["declarators"])
        first: Token = declaration.first  # type: ignore[assignment]
        start: Token = declarators[0].first  # type: ignore[assignment]
        before: Token | None = previous_code(unit, start)
        text: str = context.source.text
        if before is None or before.index < first.index:
            return ()
        specifiers: str = text[first.offset:before.end_offset]
        gap: str = text[before.end_offset:start.offset]
        if "\n" in specifiers or "\r" in specifiers or gap.strip(" \t"):
            return ()
        separator: str = context.eol + leading_whitespace(context.source.line(first.line)) + specifiers + (gap or " ")
        edits: list[Edit] = []
        for previous, current in zip(declarators, declarators[1:]):
            end: Token = previous.last  # type: ignore[assignment]
            between: list[Token] = [token for token in unit.tokens[end.index + 1:current.first.index] if token.kind not in (TokenKind.WHITESPACE, TokenKind.NEWLINE)]  # type: ignore[union-attr]
            if [token.text for token in between] != [","]:
                return ()
            edits.append(Edit(end.end_offset, current.first.offset, ";" + separator))  # type: ignore[union-attr]
        return tuple(edits)


class FixBraces(Fixer):
    """
        CLINUX-C2 `unnecessary`, `all_branches`, `loop_body`, CGNU-C1 `nested_if_else` (plan 28, V-14): remove the braces
        around the single simple statement of every branch of an if chain or of a loop body, or add braces to every
        bare branch of a chain where one needs them, to a loop body that is not a simple statement, or to an if-else
        nested in another if, in the brace layout of the ruleset (`FixContext.indent`: `{` at the end of the header and
        `} else` with tabs or spaces without brace levels; brackets alone on their lines and the body one more level
        deeper with GNU brace levels). Left alone: a body on the line of its header, a comment, a splice or a directive
        in the way, a body that is not a lone simple statement on its own line (removal), a call of a macro of the
        project or of an upper-case name (it may expand to several statements: why the fix is unsafe), a body that does not start at the expected level (GNU),
        a line inside a multi-line token. Proof: `same_tree_modulo_braces` (an `else` that would change its `if`
        fails), and no new parse error.
        (Fixer)
    """

    kind = "fix_braces"
    languages = ("c",)
    description = "add or remove the braces of a control statement body"
    proofs = ("same_tree_modulo_braces",)

    def proof(self, context: FixContext, after: str) -> bool:
        """
            Same tree and tokens once the blocks of one statement are flattened (`same_tree_modulo_braces`).

            Parameters
            ----------
            context : FixContext
                File (text before the fix), diagnostic and check parameters.
            after : str
                Text of the file with the edits of the fix applied.

            Returns
            ----------
            bool
                True when the proof holds.
        """
        if context.unit is None:
            return False
        old, new = proof_units(context, after)
        return same_tree_modulo_braces(old, new) and len(new.errors) <= len(old.errors)

    @staticmethod
    def _head(statement: Node) -> Node:
        """
            First `if` of the chain of an `if` statement (an `else if` belongs to the chain of the outer `if`).

            Parameters
            ----------
            statement : Node
                An IF_STATEMENT.

            Returns
            ----------
            Node
                The head of the chain.
        """
        while statement.parent is not None and statement.parent.kind is NodeKind.IF_STATEMENT and statement.parent.fields.get("alternative") is statement:
            statement = statement.parent
        return statement

    @staticmethod
    def _arms(head: Node) -> list[tuple[Node, Node, Token | None]]:
        """
            Branches of an if chain: (body, its if statement, the `else` that follows the body or None).

            Parameters
            ----------
            head : Node
                First IF_STATEMENT of the chain.

            Returns
            ----------
            list[tuple[Node, Node, Token | None]]
                The branches, in order.
        """
        arms: list[tuple[Node, Node, Token | None]] = []
        current: Node | None = head
        while current is not None and current.kind is NodeKind.IF_STATEMENT:
            consequence: Node | None = current.fields.get("consequence")
            alternative: Node | None = current.fields.get("alternative")
            if consequence is not None:
                arms.append((consequence, current, current.fields.get("else_token") if alternative is not None else None))
            if alternative is not None and alternative.kind is not NodeKind.IF_STATEMENT:
                arms.append((alternative, current, None))
            current = alternative
        return arms

    @staticmethod
    def _base(context: FixContext, owner: Node, header: Token) -> str:
        """
            Indentation of the statement that owns a body: the line of its `else`, or of its first token.

            Parameters
            ----------
            context : FixContext
                The fix context.
            owner : Node
                The control statement.
            header : Token
                Token that opens the body.

            Returns
            ----------
            str
                The whitespace.
        """
        line: int = header.line if header.text == "else" else owner.line
        return leading_whitespace(context.source.line(line))

    @staticmethod
    def _macro_call(context: FixContext, statement: Node) -> bool:
        """
            Whether a statement calls (or names) a macro: a name defined by `#define` in the file or in another file of
            the project (`FixContext.project`, plan 28 C5), or written in upper case (a macro of a system header).

            Parameters
            ----------
            context : FixContext
                The fix context.
            statement : Node
                A simple statement.

            Returns
            ----------
            bool
                True when it may expand to several statements.
        """
        macros: frozenset[str] = macro_names(context)
        for node in statement.walk():
            name: object = node.fields.get("name") if node.kind in (NodeKind.CALL_EXPRESSION, NodeKind.IDENTIFIER) else None
            if isinstance(name, str) and (name in macros or MACRO_NAME.fullmatch(name)):
                return True
        return False

    def _add(self, unit: CUnit, context: FixContext, body: Node, base: str, follower: Token | None) -> list[Edit] | None:
        """
            Edits adding braces around a body.

            Parameters
            ----------
            unit : CUnit
                The file.
            context : FixContext
                The fix context.
            body : Node
                The body (not a block).
            base : str
                Indentation of the statement that owns it.
            follower : Token | None
                `else` or `while` that follows the body, or None.

            Returns
            ----------
            list[Edit] | None
                The edits, or None when refused.
        """
        first: Token | None = body.first
        last: Token | None = body.last
        header: Token | None = previous_code(unit, first) if first is not None else None
        if first is None or last is None or header is None or header.text not in BODY_HEADERS or header.line == first.line or header.in_directive:
            return None
        if not only_layout_between(unit, header, first) or has_trivia_between(unit, first, last) or unit.in_error(first.offset):
            return None
        end_line: Line = context.source.line(last.line)
        if any(token.kind not in (TokenKind.WHITESPACE, TokenKind.NEWLINE, TokenKind.COMMENT) for token in unit.tokens[last.index + 1:] if token.offset < end_line.end):
            return None
        if any(token.kind is TokenKind.COMMENT and token.end_line != token.line for token in unit.tokens_on_line(last.line)):
            return None
        if follower is not None and (follower.line == last.line or not only_layout_between(unit, previous_code(unit, follower) or follower, follower)):
            return None
        indent = context.indent
        edits: list[Edit] = []
        if indent.brace_levels > 0:
            header_line: Line = context.source.line(header.line)
            if leading_whitespace(context.source.line(first.line)) != indent.indentation(1, base):
                return None
            edits.append(Edit(header_line.end, header_line.end, context.eol + indent.brace(base) + "{"))
            shift: str = indent.step * indent.brace_levels
            for number in range(first.line, last.line + 1):
                line: Line = context.source.line(number)
                if starts_inside_token(unit, line):
                    return None
                if line.text.strip(" \t"):
                    edits.append(Edit(line.start, line.start, shift))
            edits.append(Edit(end_line.end, end_line.end, context.eol + indent.brace(base) + "}"))
            return edits
        edits.append(Edit(header.end_offset, header.end_offset, " {"))
        if follower is not None:
            edits.append(Edit(end_line.end, follower.offset, context.eol + base + "} "))
        else:
            edits.append(Edit(end_line.end, end_line.end, context.eol + base + "}"))
        return edits

    def _remove(self, unit: CUnit, context: FixContext, block: Node, base: str) -> list[Edit] | None:
        """
            Edits removing the braces around the single simple statement of a block.

            Parameters
            ----------
            unit : CUnit
                The file.
            context : FixContext
                The fix context.
            block : Node
                The COMPOUND_STATEMENT.
            base : str
                Indentation of the statement that owns it.

            Returns
            ----------
            list[Edit] | None
                The edits, or None when refused.
        """
        opening: Token | None = block.first
        closing: Token | None = block.last
        if opening is None or closing is None or len(block.children) != 1:
            return None
        statement: Node = block.children[0]
        if statement.kind not in SIMPLE_STATEMENT_KINDS or statement.line != statement.end_line or self._macro_call(context, statement):
            return None
        if has_trivia_between(unit, opening, closing) or unit.in_error(opening.offset) or statement.line in (opening.line, closing.line):
            return None
        edits: list[Edit] = []
        before: Token | None = previous_code(unit, opening)
        if not ends_line(unit, opening) or any(token.kind is TokenKind.COMMENT for token in unit.tokens_on_line(opening.line) if token.offset > opening.offset):
            return None
        if starts_line(unit, opening):
            edits.append(delete_line(context.source.line(opening.line)))
        elif before is not None and before.line == opening.line and only_layout_between(unit, before, opening):
            edits.append(Edit(before.end_offset, opening.end_offset, ""))
        else:
            return None
        line: Line = context.source.line(statement.line)
        current: str = leading_whitespace(line)
        wanted: str = context.indent.indentation(1, base)
        if context.indent.brace_levels > 0 and current != wanted:
            edits.append(Edit(line.start, line.start + len(current), wanted))
        if not starts_line(unit, closing):
            return None
        following: Token | None = next_code(unit, closing)
        if following is not None and following.line == closing.line:
            if following.text != "else" or not only_layout_between(unit, closing, following):
                return None
            edits.append(Edit(closing.offset, following.offset, ""))
        else:
            if any(token.kind is TokenKind.COMMENT for token in unit.tokens_on_line(closing.line)):
                return None
            edits.append(delete_line(context.source.line(closing.line)))
        return edits

    def _target(self, unit: CUnit, context: FixContext) -> list[Edit] | None:
        """
            Edits of the diagnostic (see class description).

            Parameters
            ----------
            unit : CUnit
                The file.
            context : FixContext
                The fix context.

            Returns
            ----------
            list[Edit] | None
                The edits, or None when refused.
        """
        location = context.diagnostic.location
        aspect: object = context.parameters.get("aspect")
        if aspect == "unnecessary":
            brace: Token | None = token_at(unit, location.line, location.column)
            block: Node | None = next((node for node in unit.nodes(NodeKind.COMPOUND_STATEMENT) if brace is not None and node.first is brace), None)
            owner: Node | None = block.parent if block is not None else None
            if block is None or owner is None:
                return None
            head: Node = self._head(owner) if owner.kind is NodeKind.IF_STATEMENT else owner
            blocks: list[Node] = [arm for arm, _, _ in self._arms(head) if arm.kind is NodeKind.COMPOUND_STATEMENT] if owner.kind is NodeKind.IF_STATEMENT else [block]
            edits: list[Edit] = []
            for arm in blocks:
                header: Token | None = previous_code(unit, arm.first) if arm.first is not None else None
                removed: list[Edit] | None = self._remove(unit, context, arm, self._base(context, head, header)) if header is not None else None
                if removed is None:
                    return None
                edits.extend(removed)
            return edits
        body: Node | None = None
        for node in unit.tree.walk():
            parent: Node | None = node.parent
            if node.first is not None and node.first.line == location.line and node.first.column == location.column and parent is not None \
                    and any(parent.fields.get(name) is node for name in BRACE_BODY_FIELDS.get(parent.kind, ())):
                body = node
                break
        if body is None or body.parent is None or body.kind is NodeKind.COMPOUND_STATEMENT:
            return None
        owner = body.parent
        if aspect == "all_arms" and owner.kind is NodeKind.IF_STATEMENT:
            head = self._head(owner)
            edits = []
            for arm, _, following in self._arms(head):
                if arm.kind is NodeKind.COMPOUND_STATEMENT:
                    continue
                header = previous_code(unit, arm.first) if arm.first is not None else None
                if header is None:
                    return None
                added: list[Edit] | None = self._add(unit, context, arm, self._base(context, head, header), following)
                if added is None:
                    return None
                edits.extend(added)
            return edits
        if aspect == "loop_body" or (aspect is None and owner.kind is NodeKind.IF_STATEMENT and owner.fields.get("consequence") is body):
            follower: Token | None = owner.fields.get("while_token") if owner.kind is NodeKind.DO_STATEMENT else None
            if owner.kind is NodeKind.IF_STATEMENT and owner.fields.get("alternative") is not None:
                follower = owner.fields.get("else_token")
            header = previous_code(unit, body.first) if body.first is not None else None
            if header is None:
                return None
            return self._add(unit, context, body, self._base(context, owner, header), follower)
        return None

    def propose(self, context: FixContext) -> tuple[Edit, ...]:
        """
            Compute the edits (see class description).

            Parameters
            ----------
            context : FixContext
                File, diagnostic and check parameters.

            Returns
            ----------
            tuple[Edit, ...]
                The edits.
        """
        if context.unit is None:
            return ()
        edits: list[Edit] | None = self._target(context.unit, context)
        return tuple(sorted(edits)) if edits else ()


class PrototypeForm(Fixer):
    """
        CLINUX-F5 `extern` (plan 28, V-15): remove `extern` and the whitespace after it from a function prototype.
        Left alone: `extern "C"`, a declaration that also declares a variable (it would become a definition), a
        keyword followed by a comment or a line break, a directive or an unparsed region. Proof: the only token
        removed is `extern` (`removed_tokens_only`).
        CLINUX-F5 `parameter_names` (V-16): write the name the definition gives to an unnamed parameter of a prototype.
        The definition is looked for in the file and in the project (`FixProject.definitions`, plan 28 C5); its
        parameters must match the prototype in number, types and stars. Left alone: no single definition known, a
        parameter that is not words and stars (an array, a function pointer), a name that is a macro of the file or of
        the project, a name already written in the prototype, a type name of the project, a comment, a splice or a
        directive inside, an unparsed region. Proof: the only token added is the name (`inserted_tokens_only`), and
        the parameter keeps its type (`health`, same types).
        (Fixer)
    """

    kind = "prototype_form"
    languages = ("c",)
    description = "remove extern from a function prototype, or name its parameters"
    proofs = ("removed_tokens_only",)

    @staticmethod
    def _parameter(unit: CUnit, line: int, column: int) -> tuple[FunctionInfo, int] | None:
        """
            Prototype and position of the unnamed parameter at a position.

            Parameters
            ----------
            unit : CUnit
                The file.
            line : int
                1-based line.
            column : int
                1-based column.

            Returns
            ----------
            tuple[FunctionInfo, int] | None
                (prototype, 0-based position), or None.
        """
        for prototype in unit.prototypes:
            for position, parameter in enumerate(prototype.parameters):
                node: Node = parameter.node
                if parameter.name is None and node.first is not None and node.first.line == line and node.first.column == column:
                    return prototype, position
        return None

    @staticmethod
    def _definition(context: FixContext, name: str) -> FunctionInfo | None:
        """
            The single definition of a function in the file and the project.

            Parameters
            ----------
            context : FixContext
                The fix context.
            name : str
                Function name.

            Returns
            ----------
            FunctionInfo | None
                The definition, or None when there is none or several.
        """
        found: dict[tuple[str, int], FunctionInfo] = {}
        own: str = context.project.path or context.source.path
        if context.unit is not None:
            for function in context.unit.functions:
                if function.name == name:
                    found[(own, function.node.start_offset)] = function
        for use in context.project.definitions(name):
            other: object = context.project.unit(use.path)
            if use.path == own or not isinstance(other, CUnit):
                continue
            for function in other.functions:
                if function.name == name:
                    found[(use.path, function.node.start_offset)] = function
        return next(iter(found.values())) if len(found) == 1 else None

    @staticmethod
    def _same_type(first: ParameterInfo, second: ParameterInfo) -> bool:
        """
            Whether two parameters have the same type words and stars (`type_text` leaves the name out).

            Parameters
            ----------
            first : ParameterInfo
                A parameter.
            second : ParameterInfo
                Another parameter.

            Returns
            ----------
            bool
                True when they match.
        """
        return first.type_text.split() == second.type_text.split() and first.pointer_depth == second.pointer_depth

    def _name_edit(self, context: FixContext) -> tuple[Edit, str] | None:
        """
            Insertion of the parameter name (see class description).

            Parameters
            ----------
            context : FixContext
                The fix context.

            Returns
            ----------
            tuple[Edit, str] | None
                (the edit, the name), or None when refused.
        """
        unit: CUnit | None = context.unit
        location = context.diagnostic.location
        found: tuple[FunctionInfo, int] | None = self._parameter(unit, location.line, location.column) if unit is not None else None
        if unit is None or found is None:
            return None
        prototype, position = found
        definition: FunctionInfo | None = self._definition(context, prototype.name)
        if definition is None or len(definition.parameters) != len(prototype.parameters) or definition.variadic != prototype.variadic:
            return None
        if not all(self._same_type(mine, theirs) for mine, theirs in zip(prototype.parameters, definition.parameters)):
            return None
        name: str | None = definition.parameters[position].name
        parameter: Node = prototype.parameters[position].node
        if not name or parameter.first is None or parameter.last is None or unit.in_error(parameter.first.offset):
            return None
        if has_trivia_between(unit, parameter.first, parameter.last) or name in macro_names(context):
            return None
        if name in context.project.hints("c").get("type_names", ()) or name in type_names_of(unit):
            return None
        declaration: Node = prototype.node
        if declaration.first is None or declaration.last is None or any(token.text == name for token in unit.tokens[declaration.first.index:declaration.last.index + 1]):
            return None
        tokens: list[Token] = [token for token in unit.tokens[parameter.first.index:parameter.last.index + 1] if not token.is_trivia]
        if any(token.kind not in (TokenKind.IDENTIFIER, TokenKind.KEYWORD) and token.text != "*" for token in tokens):
            return None
        last: Token = tokens[-1]
        return Edit(last.end_offset, last.end_offset, name if last.text == "*" else " " + name), name

    def proof(self, context: FixContext, after: str) -> bool:
        """
            `extern`: the only token removed is `extern`. `parameter_names`: the only token added is the name, and the
            prototype keeps its parameter types.

            Parameters
            ----------
            context : FixContext
                File (text before the fix), diagnostic and check parameters.
            after : str
                Text of the file with the edits of the fix applied.

            Returns
            ----------
            bool
                True when the proof holds.
        """
        named: tuple[Edit, str] | None = self._name_edit(context)
        if named is None:
            return removed_tokens_only(context.source.text, after, ("extern",))
        if not inserted_tokens_only(context.source.text, after, (named[1],)) or not healthy(context, after) or context.unit is None:
            return False
        old, new = proof_units(context, after)
        before: list[list[tuple[str, int]]] = [[(" ".join(parameter.type_text.split()), parameter.pointer_depth) for parameter in item.parameters] for item in old.prototypes]
        fixed: list[list[tuple[str, int]]] = [[(" ".join(parameter.type_text.split()), parameter.pointer_depth) for parameter in item.parameters] for item in new.prototypes]
        return before == fixed

    def propose(self, context: FixContext) -> tuple[Edit, ...]:
        """
            Compute the edits (see class description).

            Parameters
            ----------
            context : FixContext
                File, diagnostic and check parameters.

            Returns
            ----------
            tuple[Edit, ...]
                The edits.
        """
        unit: CUnit | None = context.unit
        location = context.diagnostic.location
        if unit is None:
            return ()
        keyword: Token | None = token_at(unit, location.line, location.column)
        if keyword is None or keyword.text != "extern":
            named: tuple[Edit, str] | None = self._name_edit(context)
            return (named[0],) if named is not None else ()
        if keyword.in_directive or unit.in_error(keyword.offset):
            return ()
        following: Token | None = next_code(unit, keyword)
        if following is None or following.line != keyword.line or following.kind is TokenKind.STRING or not only_layout_between(unit, keyword, following):
            return ()
        declaration: Node | None = next((node for node in unit.nodes(NodeKind.DECLARATION) if node.first is not None and node.last is not None
                                        and node.first.index <= keyword.index <= node.last.index), None)
        declarators: tuple[Node, ...] = tuple(declaration.fields.get("declarators") or ()) if declaration is not None else ()
        if not declarators or not all(item.fields.get("declares_function") for item in declarators):
            return ()
        return (Edit(keyword.offset, following.offset, ""),)


class KernelAlloc(Fixer):
    """
        CLINUX-A1 `cast` (plan 28, V-17; heuristic: a review item fix): remove the cast before a call of a kernel
        allocator (`(struct foo *)kmalloc(...)`), whose void pointer converts by itself. Only where it converts: an
        initializer, the right side of an assignment, a returned value or a call argument; a cast whose result is
        dereferenced or used as a member access keeps it. Left alone: a comment, a splice or a directive in the cast,
        an unparsed region. Proof: the only tokens removed are those of the cast (`removed_tokens_only`).
        CLINUX-A1 `structure_name` (V-18, a review item fix too): `p = kmalloc(sizeof(struct s), g)` becomes
        `kmalloc(sizeof(*p), g)`, only when the result goes straight to a plain pointer to that struct or union: the
        initializer of its declarator, or the right side of an assignment to a name declared once where the call can
        see it. Left alone: a cast or anything else around the call, a pointer of another type or level, an array, a
        comment, a splice or a directive inside, an unparsed region. Proof: no new parse error (`health`).
        CLINUX-A1 `array` (V-19, a review item fix too): `kzalloc(n * sizeof(*p), g)` becomes
        `kzalloc_objs(*p, n, g)` (and `kmalloc` becomes `kmalloc_objs`), the allocators the message names. Only for a
        size that is a product of exactly two factors, one of them a `sizeof` of a plain object expression (a name, a
        dereference, a member or an element) or of a type name (`kzalloc(n * sizeof(struct s), g)` becomes
        `kzalloc_objs(struct s, n, g)`: the C parser reads a type as a macro argument since 3.9.0, plan 36 POLISH-08).
        Left alone: the other allocators, a call without exactly two arguments, a comment, a splice or a directive
        inside, an unparsed region. Proof: no new parse error (`health`).
        (Fixer)
    """

    kind = "kernel_alloc"
    languages = ("c",)
    description = "remove the cast of an allocated pointer, or size it through the pointer"
    proofs = ("removed_tokens_only", "health")

    def _cast(self, unit: CUnit, context: FixContext) -> Node | None:
        """
            The cast of the diagnostic, when it may be removed.

            Parameters
            ----------
            unit : CUnit
                The file.
            context : FixContext
                The fix context.

            Returns
            ----------
            Node | None
                The CAST_EXPRESSION, or None.
        """
        location = context.diagnostic.location
        cast: Node | None = node_at(unit, location.line, location.column, NodeKind.CAST_EXPRESSION)
        value: Node | None = cast.fields.get("value") if cast is not None else None
        if cast is None or value is None or value.kind is not NodeKind.CALL_EXPRESSION or cast.first is None or value.first is None:
            return None
        if not KERNEL_ALLOCATOR.fullmatch(str(value.fields.get("name") or "")) or has_trivia_between(unit, cast.first, value.first):
            return None
        parent: Node | None = cast.parent
        if parent is None or parent.kind not in CONVERTING_PARENTS or unit.in_error(cast.first.offset):
            return None
        field: str | None = CONVERTING_PARENTS[parent.kind]
        if field is None:
            return cast if any(argument is cast for argument in parent.fields.get("arguments") or ()) else None
        return cast if parent.fields.get(field) is cast else None

    @staticmethod
    def _target(unit: CUnit, call: Node) -> Node | None:
        """
            Declarator of the pointer that receives the result of an allocator call directly.

            Parameters
            ----------
            unit : CUnit
                The file.
            call : Node
                The CALL_EXPRESSION.

            Returns
            ----------
            Node | None
                The declarator with the DECLARATION or PARAMETER that holds it as its parent chain, or None.
        """
        parent: Node | None = call.parent
        if parent is not None and parent.kind is NodeKind.INIT_DECLARATOR and parent.fields.get("value") is call:
            return parent.fields["declarator"]
        if parent is None or parent.kind is not NodeKind.ASSIGNMENT_EXPRESSION or parent.fields.get("operator") != "=" or parent.fields.get("right") is not call:
            return None
        left: Node | None = parent.fields.get("left")
        if left is None or left.kind is not NodeKind.IDENTIFIER or not left.name:
            return None
        declared: list[tuple[Node, Node]] = visible_declarators(unit, call, left.name)
        return declared[0][1] if len(declared) == 1 else None

    def _structure(self, unit: CUnit, context: FixContext) -> tuple[Node, str] | None:
        """
            The `sizeof` type of the diagnostic and the pointer name that replaces it (see class description).

            Parameters
            ----------
            unit : CUnit
                The file.
            context : FixContext
                The fix context.

            Returns
            ----------
            tuple[Node, str] | None
                (the TYPE_NAME inside `sizeof`, the pointer name), or None.
        """
        location = context.diagnostic.location
        call: Node | None = node_at(unit, location.line, location.column, NodeKind.CALL_EXPRESSION)
        arguments: tuple[Node, ...] = tuple(call.fields.get("arguments") or ()) if call is not None else ()
        if call is None or not arguments or arguments[0].kind is not NodeKind.SIZEOF_EXPRESSION or not SIZED_ALLOCATOR.fullmatch(str(call.fields.get("name") or "")):
            return None
        size: Node = arguments[0]
        written: Node | None = size.fields.get("type")
        record: Node | None = written.children[0] if written is not None and len(written.children) == 1 else None
        if written is None or record is None or written.fields.get("declarator") is not None or written.fields.get("pointer_depth") or record.kind not in RECORD_SPECIFIERS or record.fields.get("has_body"):
            return None
        if size.first is None or size.last is None or has_trivia_between(unit, size.first, size.last) or unit.in_error(size.first.offset):
            return None
        declarator: Node | None = self._target(unit, call)
        if declarator is None or declarator.kind is not NodeKind.DECLARATOR or declarator.fields.get("pointer_depth") != 1 or declarator.fields.get("suffixes") or declarator.fields.get("nested") or not declarator.name:
            return None
        owner: Node | None = declarator.parent
        while owner is not None and owner.kind not in (NodeKind.DECLARATION, NodeKind.PARAMETER):
            owner = owner.parent
        specifiers: object = owner.fields.get("specifiers") if owner is not None else None
        pointed: Node | None = getattr(specifiers, "type_node", None)
        if pointed is None or pointed.kind is not record.kind or pointed.fields.get("name") != record.fields.get("name") or not record.fields.get("name"):
            return None
        return written, declarator.name

    def proof(self, context: FixContext, after: str) -> bool:
        """
            `cast`: the only tokens removed are those of the cast. `structure_name`: the fixed file is healthy.

            Parameters
            ----------
            context : FixContext
                File (text before the fix), diagnostic and check parameters.
            after : str
                Text of the file with the edits of the fix applied.

            Returns
            ----------
            bool
                True when the proof holds.
        """
        unit: CUnit | None = context.unit
        if unit is None:
            return False
        cast: Node | None = self._cast(unit, context)
        if cast is None:
            return (self._structure(unit, context) is not None or self._array(unit, context) is not None) and healthy(context, after)
        value: Node = cast.fields["value"]
        removed: set[str] = {token.text for token in unit.tokens[cast.first.index:value.first.index] if token.kind not in (TokenKind.WHITESPACE, TokenKind.NEWLINE)}  # type: ignore[union-attr]
        return removed_tokens_only(context.source.text, after, removed)

    def propose(self, context: FixContext) -> tuple[Edit, ...]:
        """
            Compute the edits (see class description).

            Parameters
            ----------
            context : FixContext
                File, diagnostic and check parameters.

            Returns
            ----------
            tuple[Edit, ...]
                The edits.
        """
        unit: CUnit | None = context.unit
        if unit is None:
            return ()
        cast: Node | None = self._cast(unit, context)
        if cast is not None and cast.first is not None:
            return (Edit(cast.first.offset, cast.fields["value"].first.offset, ""),)
        structure: tuple[Node, str] | None = self._structure(unit, context)
        if structure is not None:
            written, name = structure
            return (Edit(written.start_offset, written.end_offset, "*" + name),)
        array: tuple[Node, str] | None = self._array(unit, context)
        if array is None:
            return ()
        call, text = array
        return (Edit(call.start_offset, call.end_offset, text),)

    @staticmethod
    def _object(node: Node | None) -> bool:
        """
            Whether an expression is a plain object designator that an `_objs` allocator takes as its first argument: a
            name, or a dereference, a member access or an element of one.

            Parameters
            ----------
            node : Node | None
                The expression.

            Returns
            ----------
            bool
                True when it is.
        """
        while node is not None and node.kind is not NodeKind.IDENTIFIER:
            if node.kind is NodeKind.UNARY_EXPRESSION and node.fields.get("operator") == "*":
                node = unparenthesized(node.fields.get("operand"))
            elif node.kind is NodeKind.MEMBER_EXPRESSION:
                node = unparenthesized(node.fields.get("value"))
            elif node.kind is NodeKind.SUBSCRIPT_EXPRESSION:
                index: Node | None = node.fields.get("index")
                if index is None or index.kind not in (NodeKind.IDENTIFIER, NodeKind.NUMBER_LITERAL):
                    return False
                node = unparenthesized(node.fields.get("value"))
            else:
                return False
        return node is not None

    def _array(self, unit: CUnit, context: FixContext) -> tuple[Node, str] | None:
        """
            The allocator call of the diagnostic and its array form (see class description, `array`).

            Parameters
            ----------
            unit : CUnit
                The file.
            context : FixContext
                The fix context.

            Returns
            ----------
            tuple[Node, str] | None
                (the CALL_EXPRESSION, the text that replaces it), or None.
        """
        location = context.diagnostic.location
        call: Node | None = node_at(unit, location.line, location.column, NodeKind.CALL_EXPRESSION)
        arguments: tuple[Node, ...] = tuple(call.fields.get("arguments") or ()) if call is not None else ()
        allocator: str | None = ARRAY_ALLOCATORS.get(str(call.fields.get("name") or "")) if call is not None else None
        if call is None or allocator is None or len(arguments) != 2 or call.first is None or call.last is None:
            return None
        if has_trivia_between(unit, call.first, call.last) or unit.in_error(call.first.offset):
            return None
        product: Node = arguments[0]
        left: Node | None = product.fields.get("left")
        right: Node | None = product.fields.get("right")
        if product.kind is not NodeKind.BINARY_EXPRESSION or product.fields.get("operator") != "*" or left is None or right is None:
            return None
        if (left.kind is NodeKind.SIZEOF_EXPRESSION) == (right.kind is NodeKind.SIZEOF_EXPRESSION):
            return None
        size, count = (left, right) if left.kind is NodeKind.SIZEOF_EXPRESSION else (right, left)
        if count.kind is NodeKind.BINARY_EXPRESSION and count.fields.get("operator") in ("*", "/", "%"):
            return None
        written: Node | None = size.fields.get("type") or unparenthesized(size.fields.get("value"))
        if written is None or size.fields.get("operator") != "sizeof" or not (written.kind is NodeKind.TYPE_NAME or self._object(written)):
            return None
        text: str = context.source.text
        parts: list[str] = [text[node.start_offset:node.end_offset] for node in (written, count, arguments[1])]
        return call, f"{allocator}({parts[0]}, {parts[1]}, {parts[2]})"


class MacroBody(Fixer):
    """
        CLINUX-H1, one fix per aspect of the check (its `aspect` parameter; plan 28 C10 re-lexes the directives).
        `constant_parentheses` (V-44): wrap the body of an object-like macro in parentheses, `#define SIZE 4 | 3`
        becoming `#define SIZE (4 | 3)`; the space after the name stays, so the macro stays object-like. Left alone: a
        body with `#` or `##`, a string (concatenation), an attribute list, a keyword other than `sizeof` or a `;`,
        `{`, `}`, `,` or `=` outside parentheses (a type, a statement or a list), a body that starts with a binary
        operator or ends with an operator, unbalanced brackets. Proof: the only new tokens are `(` and `)`
        (`inserted_tokens_only`), and the same object-like macro with its body wrapped (`wrapped_macro_body`).
        `parameter_parentheses` (V-45; heuristic: a review item fix): wrap the uses of the parameter of the diagnostic
        that the check reports in `(x)`. Left alone: a parameter used as a type or a declaration anywhere in the body
        (after `struct`, `union` or `enum`, before a name, before stars that end a cast or start a declaration), a use
        next to `#` or `##`, a use called as a function. Proof: the only new tokens are `(` and `)`, and the
        same macro with uses of that parameter wrapped (`parenthesized_parameters`).
        `multiple_statements` (V-46): wrap the statements of the body in `do { ... } while (0)`, with a `;` after the
        last one when it has none. Left alone: a body that declares a name (the block would scope it), with `break`,
        `continue`, `case` or `default` (they would act on the new loop), unbalanced brackets, a body that ends with an
        operator, and a macro used anywhere in the project otherwise than as a whole statement `NAME(...);` inside a
        function (at file scope, in an expression, in another directive, or in an unparsed region). Proof: the only new
        tokens are those of the block, and the same macro with its body wrapped (`do_while_body`).
        (Fixer)
    """

    kind = "macro_body"
    languages = ("c",)
    description = "wrap the macro body or its parameters"
    proofs = ("inserted_tokens_only", "wrapped_macro_body", "parenthesized_parameters", "do_while_body")

    @staticmethod
    def _macro(unit: CUnit, line: int, function_like: bool | None = False) -> MacroDefinition | None:
        """
            The macro defined on a line.

            Parameters
            ----------
            unit : CUnit
                The file.
            line : int
                Line of the `#define`.
            function_like : bool | None
                Whether the macro takes parameters (None: either form).

            Returns
            ----------
            MacroDefinition | None
                The macro, or None.
        """
        return next((macro for macro in unit.macros if macro.directive.line == line and (function_like is None or (macro.parameters is not None) == function_like)), None)

    @staticmethod
    def _expression(tokens: list[Token]) -> bool:
        """
            Whether the significant tokens of a body read as one expression that parentheses may wrap.

            Parameters
            ----------
            tokens : list[Token]
                The tokens.

            Returns
            ----------
            bool
                True when they may be wrapped.
        """
        if not tokens or tokens[0].text in BINARY_ONLY_OPERATORS:
            return False
        end: Token = tokens[-1]
        if end.kind is TokenKind.PUNCTUATOR and end.text not in EXPRESSION_ENDS:
            return False
        depth: int = 0
        for token in tokens:
            if token.kind is TokenKind.STRING or token.text in ATTRIBUTE_WORDS or token.text in ("#", "##"):
                return False
            if token.text in ("(", "["):
                depth += 1
            elif token.text in (")", "]"):
                depth -= 1
                if depth < 0:
                    return False
            elif depth == 0 and (token.text in NON_EXPRESSION_PUNCTUATORS or (token.kind is TokenKind.KEYWORD and token.text not in EXPRESSION_KEYWORDS)):
                return False
        return depth == 0

    @staticmethod
    def _type_use(tokens: list[Token], position: int) -> bool:
        """
            Whether the use of a parameter at a position of a body reads as a type or a declared name: after `struct`,
            `union` or `enum`, before or after a name or a type keyword, after the stars of a type that starts a
            statement, before stars that end a cast or start a declaration.

            Parameters
            ----------
            tokens : list[Token]
                Significant tokens of the body.
            position : int
                Position of the use.

            Returns
            ----------
            bool
                True when it may be a type.
        """
        previous: Token | None = tokens[position - 1] if position > 0 else None
        before: str | None = previous.text if previous is not None else None
        after: Token | None = tokens[position + 1] if position + 1 < len(tokens) else None
        if before in TAG_KEYWORDS or (after is not None and after.kind in (TokenKind.IDENTIFIER, TokenKind.KEYWORD)):
            return True
        if previous is not None and (previous.kind is TokenKind.IDENTIFIER or previous.text in DECLARATION_KEYWORDS):
            return True
        back: int = position - 1
        while back >= 0 and tokens[back].text in POINTER_QUALIFIERS:
            back -= 1
        if back < position - 1 and back >= 0:
            owner: Token = tokens[back]
            start: str | None = tokens[back - 1].text if back > 0 else None
            if owner.text in DECLARATION_KEYWORDS or (owner.kind is TokenKind.IDENTIFIER and (start is None or start in STATEMENT_BOUNDARIES)):
                return True
        index: int = position + 1
        while index < len(tokens) and tokens[index].text in POINTER_QUALIFIERS:
            index += 1
        if index == position + 1:
            return False
        following: Token | None = tokens[index] if index < len(tokens) else None
        if following is None or following.text in (")", ","):
            return True
        return (before is None or before in STATEMENT_BOUNDARIES) and following.kind is TokenKind.IDENTIFIER

    def _parameter_edits(self, unit: CUnit, context: FixContext) -> tuple[MacroDefinition, str, tuple[Edit, ...]] | None:
        """
            Parentheses around the reported uses of a parameter (V-45, see class description).

            Parameters
            ----------
            unit : CUnit
                The file.
            context : FixContext
                The fix context.

            Returns
            ----------
            tuple[MacroDefinition, str, tuple[Edit, ...]] | None
                (the macro, the parameter, the edits), or None when refused.
        """
        macro: MacroDefinition | None = self._macro(unit, context.diagnostic.location.line, True)
        parameter: object = context.diagnostic.data.get("value")
        if macro is None or not isinstance(parameter, str) or parameter not in (macro.parameters or ()):
            return None
        tokens: list[Token] = list(macro.code)
        edits: list[Edit] = []
        for position, token in enumerate(tokens):
            if token.kind is not TokenKind.IDENTIFIER or token.text != parameter:
                continue
            before: str = tokens[position - 1].text if position > 0 else "("
            after: str = tokens[position + 1].text if position + 1 < len(tokens) else ")"
            if before in MEMBER_OPERATORS:
                continue
            if self._type_use(tokens, position):
                return None
            if before in SAFE_BEFORE_PARAMETER and after in SAFE_AFTER_PARAMETER:
                continue
            if before in ("#", "##") or after in ("##", "("):
                return None
            edits.extend((Edit(token.offset, token.offset, "("), Edit(token.end_offset, token.end_offset, ")")))
        return (macro, parameter, tuple(edits)) if edits else None

    @staticmethod
    def _statements(tokens: list[Token]) -> bool:
        """
            Whether the significant tokens of a body are statements that a do-while block may wrap (V-46).

            Parameters
            ----------
            tokens : list[Token]
                The tokens.

            Returns
            ----------
            bool
                True when they may be wrapped.
        """
        if not tokens or (tokens[-1].text not in STATEMENT_ENDS and tokens[-1].kind not in (TokenKind.IDENTIFIER, TokenKind.NUMBER)):
            return False
        depth: int = 0
        start: bool = True
        for position, token in enumerate(tokens):
            if token.text in LOOP_CONTROL_KEYWORDS or token.text in ATTRIBUTE_WORDS:
                return False
            if start:
                following: Token | None = tokens[position + 1] if position + 1 < len(tokens) else None
                if token.text in DECLARATION_KEYWORDS or (token.kind is TokenKind.IDENTIFIER and following is not None and (following.kind is TokenKind.IDENTIFIER or following.text == ":")):
                    return False
            if token.text in ("(", "[", "{"):
                depth += 1
            elif token.text in (")", "]", "}"):
                depth -= 1
                if depth < 0:
                    return False
            start = token.text in (";", "{", "}")
        return depth == 0

    @staticmethod
    def _statement_use(unit: CUnit, token: Token, macro: MacroDefinition) -> bool:
        """
            Whether a use of a macro name is a whole statement `NAME(...);` (or `NAME;`) inside a function.

            Parameters
            ----------
            unit : CUnit
                The file of the use.
            token : Token
                The identifier token.
            macro : MacroDefinition
                The macro.

            Returns
            ----------
            bool
                True when it is.
        """
        if token.in_directive or unit.in_error(token.offset) or unit.function_at(token.offset) is None:
            return False
        node: Node | None = None
        if macro.parameters is not None:
            node = next((call.node for call in unit.calls if call.node.first is token), None)
        else:
            node = next((reference.node for reference in unit.references if reference.node.first is token), None)
        statement: Node | None = node.parent if node is not None else None
        if node is None or statement is None or statement.kind is not NodeKind.EXPRESSION_STATEMENT or statement.fields.get("expression") is not node:
            return False
        return statement.last is not None and statement.last.text == ";" and node.last is not None and next_code(unit, node.last) is statement.last

    def _used_as_statements(self, context: FixContext, macro: MacroDefinition) -> bool:
        """
            Whether every use of a macro in the project (the file alone without a project view) is a whole statement.

            Parameters
            ----------
            context : FixContext
                The fix context.
            macro : MacroDefinition
                The macro.

            Returns
            ----------
            bool
                True when it is.
        """
        unit: CUnit | None = context.unit
        if unit is None:
            return False
        own: str = context.project.path or context.source.path
        units: list[CUnit] = [unit]
        for source in context.project.files("c"):
            if source.path == own or macro.name not in source.text:
                continue
            other: object = context.project.unit(source.path)
            if not isinstance(other, CUnit):
                return False
            units.append(other)
        for item in units:
            for token in item.tokens:
                if token.kind is not TokenKind.IDENTIFIER or token.text != macro.name or token is macro.name_token:
                    continue
                if not self._statement_use(item, token, macro):
                    return False
        return True

    def _do_while_edits(self, unit: CUnit, context: FixContext) -> tuple[MacroDefinition, tuple[Edit, ...]] | None:
        """
            The do-while block around the body (V-46, see class description).

            Parameters
            ----------
            unit : CUnit
                The file.
            context : FixContext
                The fix context.

            Returns
            ----------
            tuple[MacroDefinition, tuple[Edit, ...]] | None
                (the macro, the edits), or None when refused.
        """
        macro: MacroDefinition | None = self._macro(unit, context.diagnostic.location.line, None)
        if macro is None:
            return None
        tokens: list[Token] = list(macro.code)
        if not self._statements(tokens) or not self._used_as_statements(context, macro):
            return None
        last: Token = tokens[-1]
        closing: str = ("" if last.text == ";" else ";") + " } while (0)"
        return macro, (Edit(tokens[0].offset, tokens[0].offset, "do { "), Edit(last.end_offset, last.end_offset, closing))

    def proof(self, context: FixContext, after: str) -> bool:
        """
            Only the tokens of the aspect added, and the macro of the diagnostic rewritten as the aspect expects
            (`wrapped_macro_body`, `parenthesized_parameters` or `do_while_body`).

            Parameters
            ----------
            context : FixContext
                File (text before the fix), diagnostic and check parameters.
            after : str
                Text of the file with the edits of the fix applied.

            Returns
            ----------
            bool
                True when the proof holds.
        """
        unit: CUnit | None = context.unit
        if unit is None:
            return False
        before: str = context.source.text
        aspect: object = context.parameters.get("aspect", CONSTANT_PARENTHESES)
        if aspect == PARAMETER_PARENTHESES:
            planned: tuple[MacroDefinition, str, tuple[Edit, ...]] | None = self._parameter_edits(unit, context)
            return planned is not None and inserted_tokens_only(before, after, ("(", ")")) and parenthesized_parameters(before, after, planned[0].name, planned[1])
        if aspect == MULTIPLE_STATEMENTS:
            wrapped: tuple[MacroDefinition, tuple[Edit, ...]] | None = self._do_while_edits(unit, context)
            return wrapped is not None and inserted_tokens_only(before, after, (*DO_WHILE_OPENING, *DO_WHILE_CLOSING, ";")) and do_while_body(before, after, wrapped[0].name)
        macro: MacroDefinition | None = self._macro(unit, context.diagnostic.location.line)
        if macro is None or not inserted_tokens_only(before, after, ("(", ")")):
            return False
        return wrapped_macro_body(before, after, macro.name)

    def propose(self, context: FixContext) -> tuple[Edit, ...]:
        """
            Compute the edits (see class description).

            Parameters
            ----------
            context : FixContext
                File, diagnostic and check parameters.

            Returns
            ----------
            tuple[Edit, ...]
                The edits.
        """
        unit: CUnit | None = context.unit
        if unit is None:
            return ()
        aspect: object = context.parameters.get("aspect", CONSTANT_PARENTHESES)
        if aspect == PARAMETER_PARENTHESES:
            planned: tuple[MacroDefinition, str, tuple[Edit, ...]] | None = self._parameter_edits(unit, context)
            return planned[2] if planned is not None else ()
        if aspect == MULTIPLE_STATEMENTS:
            wrapped: tuple[MacroDefinition, tuple[Edit, ...]] | None = self._do_while_edits(unit, context)
            return wrapped[1] if wrapped is not None else ()
        macro: MacroDefinition | None = self._macro(unit, context.diagnostic.location.line)
        if macro is None:
            return ()
        tokens: list[Token] = list(macro.code)
        if not self._expression(tokens) or tokens[0].offset == macro.name_token.end_offset:
            return ()
        return Edit(tokens[0].offset, tokens[0].offset, "("), Edit(tokens[-1].end_offset, tokens[-1].end_offset, ")")


class InsertIncludeGuard(Fixer):
    """
        C-H2 `guard`, `language_extensions` `pragma_once` (plan 28, V-43): protect a header that has no include guard
        with `#ifndef A_H_` and `#define A_H_` (indented one preprocessor level) before its first line of code, after
        the leading comments (the C-G1 header), and `#endif /* !A_H_ */` at its end; a leading `#pragma once` is
        replaced by the guard, and every other directive is indented one level deeper (C-G3 counts the guard as a
        level). The name comes from the file name (`my-list.h` gives `MY_LIST_H_`). Left alone: a file that is not a
        header, CRLF line endings, a header with a partial guard (an `#ifndef X` or `#if !defined X` followed by
        `#define X`, or any other include guard problem than a missing `#ifndef`), a `#pragma once` that is not the
        first line of code or appears twice, a context without a project view, a name that is reserved or not an
        identifier, a name the file, a macro of the project or another project file already holds, a first line of
        code that starts with a comment, and a directive that does not start its line. Proof: only the three guard directives are added and `#pragma once`
        removed (`added_directives_only`), and the fixed header has a correct guard and no new parse error.
        (Fixer)
    """

    kind = "insert_include_guard"
    languages = ("c",)
    description = "protect the header with an include guard"
    proofs = ("added_directives_only",)

    @staticmethod
    def guard_name(path: str) -> str | None:
        """
            Include guard name of a header: its file name in upper case, every other character than a letter or a
            digit replaced by `_`, and a final `_`.

            Parameters
            ----------
            path : str
                Path of the header.

            Returns
            ----------
            str | None
                The name, or None when it is reserved or not an identifier.
        """
        name: str = GUARD_NAME_SEPARATORS.sub("_", PurePosixPath(path).name).upper() + "_"
        if not name.isidentifier() or name[0].isdigit() or is_reserved_name(name):
            return None
        return name

    @staticmethod
    def _partial_guard(directives: tuple[Directive, ...]) -> bool:
        """
            Whether a header already holds a guard pair: `#ifndef X` or `#if !defined X` directly followed by
            `#define X`.

            Parameters
            ----------
            directives : tuple[Directive, ...]
                Directives of the header.

            Returns
            ----------
            bool
                True when one exists.
        """
        for opener, follower in zip(directives, directives[1:]):
            name: str | None = None
            if opener.name == "ifndef":
                name = (opener.operand.split() or [""])[0]
            elif opener.name == "if":
                match: re.Match[str] | None = GUARD_OPENER.fullmatch(opener.operand)
                name = match.group(1) if match is not None else None
            if name and follower.name == "define" and (follower.operand.split() or [""])[0] == name:
                return True
        return False

    def _plan(self, context: FixContext) -> tuple[str, bool, tuple[Edit, ...]] | None:
        """
            Guard name, whether a `#pragma once` is replaced, and the edits (see class description).

            Parameters
            ----------
            context : FixContext
                File, diagnostic and check parameters.

            Returns
            ----------
            tuple[str, bool, tuple[Edit, ...]] | None
                (name, pragma replaced, edits), or None when refused.
        """
        unit: CUnit | None = context.unit
        source = context.source
        text: str = source.text
        if unit is None or not context.project.available or source.kind != "h" or "\r" in text or IncludeGuard()._problem(unit) != (1, 1, MISSING_GUARD):
            return None
        directives: tuple[Directive, ...] = unit.directives
        if self._partial_guard(directives):
            return None
        guard: str | None = self.guard_name(source.path)
        if guard is None or guard in macro_names(context) or any(token.text == guard for token in unit.tokens) or mentioned_elsewhere(context, guard):
            return None
        pragmas: list[Directive] = [directive for directive in directives if directive.name == "pragma" and PRAGMA_ONCE_OPERAND.match(directive.operand)]
        first: Token | None = next((token for token in unit.tokens if not token.is_trivia), None)
        replaced: Directive | None = None
        if pragmas:
            if len(pragmas) > 1 or first is None or first is not pragmas[0].tokens[0] or any(token.kind is TokenKind.COMMENT for token in pragmas[0].tokens):
                return None
            replaced = pragmas[0]
        eol: str = context.eol
        step: str = " " * (INDENT_WIDTH if context.indent.tabs else context.indent.unit)
        opening: str = f"#ifndef {guard}{eol}{step}#define {guard}"
        insertions: dict[int, list[str]] = {}
        edits: list[Edit] = []
        if first is None:
            insertions.setdefault(len(text), []).append(opening + eol)
        else:
            line: Line = source.line(first.line)
            if unit.tokens_on_line(first.line)[0].kind is TokenKind.COMMENT or (first.offset != line.start + len(leading_whitespace(line))):
                return None
            if replaced is not None:
                last: Token = replaced.tokens[-1]
                if text[first.offset:last.end_offset].strip() != text[line.start:line.end].strip() or first.line != last.end_line:
                    return None
                edits.append(Edit(line.start, line.end, opening))
            else:
                insertions.setdefault(line.start, []).append(opening + eol)
        for directive in directives:
            if directive is replaced:
                continue
            line = source.line(directive.line)
            if directive.tokens[0].offset != line.start + len(leading_whitespace(line)):
                return None
            insertions.setdefault(line.start, []).append(step)
        ending: str = "" if not text or text.endswith("\n") else eol
        insertions.setdefault(len(text), []).append(f"{ending}#endif /* !{guard} */{eol}")
        edits.extend(Edit(offset, offset, "".join(parts)) for offset, parts in insertions.items())
        return guard, replaced is not None, tuple(sorted(edits))

    def proof(self, context: FixContext, after: str) -> bool:
        """
            Only the guard directives were added (and `#pragma once` removed), and the fixed header has a correct
            guard and no new parse error.

            Parameters
            ----------
            context : FixContext
                File (text before the fix), diagnostic and check parameters.
            after : str
                Text of the file with the edits of the fix applied.

            Returns
            ----------
            bool
                True when the proof holds.
        """
        planned: tuple[str, bool, tuple[Edit, ...]] | None = self._plan(context)
        if planned is None:
            return False
        guard, replaced, _ = planned
        added: tuple[str, ...] = (f"#ifndef {guard}", f"#define {guard}", "#endif")
        if not added_directives_only(context.source.text, after, added, (PRAGMA_ONCE,) if replaced else ()):
            return False
        old, new = proof_units(context, after)
        return IncludeGuard()._problem(new) is None and len(new.errors) <= len(old.errors)

    def propose(self, context: FixContext) -> tuple[Edit, ...]:
        """
            Compute the edits (see class description).

            Parameters
            ----------
            context : FixContext
                File, diagnostic and check parameters.

            Returns
            ----------
            tuple[Edit, ...]
                The edits.
        """
        planned: tuple[str, bool, tuple[Edit, ...]] | None = self._plan(context)
        return planned[2] if planned is not None else ()


class ReplaceEscapeE(Fixer):
    """
        `language_extensions` `escape_e` (plan 28, V-11; safe with proof): write the GNU escape `\\e` of a string literal
        or a character constant as `\\x1B`, or as `\\033` when a hex digit follows (`"\\eA"` would read `\\x1BA`); the
        encoding prefix (`L`, `u8`) is kept. Left alone: a literal continued by a line splice. Proof:
        `same_literal_values`, a stream proof that the verifier of C also accepts for a batch of safe fixes: every
        literal decodes to the same values.
        (Fixer)
    """

    kind = "replace_escape_e"
    languages = ("c",)
    description = "write the escape character as \\x1B"
    proofs = ("same_literal_values",)

    @staticmethod
    def rewrite(text: str) -> str | None:
        """
            Text of a literal with every `\\e` escape written in standard C.

            Parameters
            ----------
            text : str
                Text of the literal token.

            Returns
            ----------
            str | None
                The new text, or None when there is no `\\e` or the literal is continued.
        """
        start: re.Match[str] | None = LITERAL_START.match(text)
        if start is None or "\\\n" in text or "\\\r" in text or len(text) < start.end() + 1:
            return None
        body: str = text[start.end():-1]
        parts: list[str] = [text[:start.end()]]
        changed: bool = False
        index: int = 0
        while index < len(body):
            if body[index] != "\\":
                parts.append(body[index])
                index += 1
            elif body[index + 1:index + 2] == "e":
                following: str = body[index + 2:index + 3]
                parts.append(ESCAPE_OCTAL if following and following in HEX_DIGITS else ESCAPE_HEX)
                changed = True
                index += 2
            else:
                parts.append(body[index:index + 2])
                index += 2
        parts.append(text[-1])
        return "".join(parts) if changed else None

    def propose(self, context: FixContext) -> tuple[Edit, ...]:
        """
            Compute the edits (see class description).

            Parameters
            ----------
            context : FixContext
                File, diagnostic and check parameters.

            Returns
            ----------
            tuple[Edit, ...]
                The edits.
        """
        unit: CUnit | None = context.unit
        location = context.diagnostic.location
        literal: Token | None = token_at(unit, location.line, location.column) if unit is not None else None
        if literal is None or literal.kind not in (TokenKind.STRING, TokenKind.CHAR):
            return ()
        text: str | None = self.rewrite(literal.text)
        return (Edit(literal.offset, literal.end_offset, text),) if text is not None else ()


class BoolLiterals(Fixer):
    """
        CLINUX-V5 `integer_value` (plan 28, V-28): write `false` for the `0` and `true` for the `1` given to a boolean
        variable, parameter or return value. Left alone: a literal in a directive or an unparsed region, a file where
        `true` and `false` are not known (neither used in the file, nor a macro of the project, nor declared by
        `<stdbool.h>` or `<linux/types.h>` included directly or through project headers). Proof: the only tokens
        replaced are `0` by `false` and `1` by `true` (`replaced_tokens_only`), and no new parse error (`health`).
        CLINUX-V5 `double_negation` (V-29): remove the `!!` of a value given to a boolean (its conversion to bool gives
        the same value): the initializer of a boolean variable, the right side of an assignment to a name declared once
        as a boolean where the assignment can see it, or the value returned by a boolean function (the type names are
        the `type_names` of the check). Left alone: a boolean pointer or array, any other target, a comment, a splice
        or a directive between the operators and the operand, an unparsed region. Proof: the only tokens removed are
        `!` (`removed_tokens_only`), and no new parse error (`health`).
        (Fixer)
    """

    kind = "bool_literals"
    languages = ("c",)
    description = "write true or false for a boolean value"
    proofs = ("replaced_tokens_only", "removed_tokens_only", "health")

    def proof(self, context: FixContext, after: str) -> bool:
        """
            `integer_value`: only `0` and `1` replaced by `false` and `true`. `double_negation`: only `!` removed. In
            both cases the fixed file is healthy.

            Parameters
            ----------
            context : FixContext
                File (text before the fix), diagnostic and check parameters.
            after : str
                Text of the file with the edits of the fix applied.

            Returns
            ----------
            bool
                True when the proof holds.
        """
        if context.parameters.get("aspect") == DOUBLE_NEGATION:
            return removed_tokens_only(context.source.text, after, {"!"}) and healthy(context, after)
        pairs: dict[str, tuple[str, ...]] = {number: (literal,) for number, literal in BOOL_LITERALS.items()}
        return replaced_tokens_only(context.source.text, after, pairs) and healthy(context, after)

    @staticmethod
    def _boolean_target(unit: CUnit, value: Node, types: frozenset[str]) -> bool:
        """
            Whether an expression is given to a boolean object: the initializer of a boolean variable, the right side
            of an assignment to a name declared once as a boolean, or the value returned by a boolean function.

            Parameters
            ----------
            unit : CUnit
                The file.
            value : Node
                The expression.
            types : frozenset[str]
                Names of the boolean type.

            Returns
            ----------
            bool
                True when it is.
        """
        parent: Node | None = value.parent
        if parent is None:
            return False
        owner: Node | None = None
        declarator: Node | None = None
        if parent.kind is NodeKind.INIT_DECLARATOR and parent.fields.get("value") is value:
            owner, declarator = parent.parent, parent.fields["declarator"]
        elif parent.kind is NodeKind.ASSIGNMENT_EXPRESSION and parent.fields.get("operator") == "=" and parent.fields.get("right") is value:
            left: Node | None = parent.fields.get("left")
            declared: list[tuple[Node, Node]] = visible_declarators(unit, parent, left.name) if left is not None and left.kind is NodeKind.IDENTIFIER and left.name else []
            if len(declared) != 1:
                return False
            owner, declarator = declared[0]
            if owner.kind is NodeKind.PARAMETER:
                return owner.fields.get("type_text") in types and not declarator.fields.get("pointer_depth") and not declarator.fields.get("suffixes")
        elif parent.kind is NodeKind.RETURN_STATEMENT and parent.fields.get("value") is value:
            function: Node | None = parent.nearest(NodeKind.FUNCTION_DEFINITION)
            owner = function
            declarator = function.fields.get("declarator") if function is not None else None
            if declarator is not None and declarator.fields.get("pointer_depth"):
                return False
            words: set[str] = set(getattr(function.fields.get("specifiers"), "type_words", ()) if function is not None else ())
            return bool(words & types) and declarator is not None
        if owner is None or declarator is None or owner.kind is not NodeKind.DECLARATION:
            return False
        if declarator.fields.get("pointer_depth") or declarator.fields.get("suffixes"):
            return False
        return bool(set(getattr(owner.fields.get("specifiers"), "type_words", ())) & types)

    def _double_negation(self, unit: CUnit, context: FixContext) -> tuple[Edit, ...]:
        """
            Edit removing the `!!` of the diagnostic (see class description, `double_negation`).

            Parameters
            ----------
            unit : CUnit
                The file.
            context : FixContext
                The fix context.

            Returns
            ----------
            tuple[Edit, ...]
                The edits (none when refused).
        """
        location = context.diagnostic.location
        outer: Node | None = node_at(unit, location.line, location.column, NodeKind.UNARY_EXPRESSION)
        inner: Node | None = outer.fields.get("operand") if outer is not None else None
        operand: Node | None = inner.fields.get("operand") if inner is not None else None
        if outer is None or inner is None or operand is None or outer.fields.get("operator") != "!" or inner.kind is not NodeKind.UNARY_EXPRESSION or inner.fields.get("operator") != "!":
            return ()
        if outer.first is None or operand.first is None or has_trivia_between(unit, outer.first, operand.first) or unit.in_error(outer.first.offset):
            return ()
        types: frozenset[str] = frozenset(context.parameters.get("type_names") or DEFAULT_BOOL_TYPES)
        if not self._boolean_target(unit, outer, types):
            return ()
        return (Edit(outer.first.offset, operand.first.offset, ""),)

    @staticmethod
    def available(context: FixContext) -> bool:
        """
            Whether `true` and `false` are known in the file (see class description).

            Parameters
            ----------
            context : FixContext
                The fix context.

            Returns
            ----------
            bool
                True when they are.
        """
        unit: CUnit | None = context.unit
        if unit is None:
            return False
        if any(token.text in ("true", "false") and token.kind in (TokenKind.IDENTIFIER, TokenKind.KEYWORD) for token in unit.tokens):
            return True
        return {"true", "false"} <= macro_names(context) or reaches_header(context, BOOL_HEADERS)

    def propose(self, context: FixContext) -> tuple[Edit, ...]:
        """
            Compute the edits (see class description).

            Parameters
            ----------
            context : FixContext
                File, diagnostic and check parameters.

            Returns
            ----------
            tuple[Edit, ...]
                The edits.
        """
        unit: CUnit | None = context.unit
        location = context.diagnostic.location
        if unit is None:
            return ()
        if context.parameters.get("aspect") == DOUBLE_NEGATION:
            return self._double_negation(unit, context)
        literal: Node | None = node_at(unit, location.line, location.column, NodeKind.NUMBER_LITERAL)
        token: Token | None = literal.first if literal is not None else None
        if literal is None or token is None or token is not literal.last or token.text not in BOOL_LITERALS:
            return ()
        if token.in_directive or unit.in_error(token.offset) or not self.available(context):
            return ()
        return (Edit(token.offset, token.end_offset, BOOL_LITERALS[token.text]),)


class SplitCommaStatement(Fixer):
    """
        CLINUX-L2 `comma_statements` (plan 28, V-24): turn the comma operators of an expression statement into
        statements, `a = 1, b = 2;` becoming `a = 1;` and `b = 2;` on their own lines, at the indentation of the
        statement. Only a statement of a block (an unbraced body would need braces) that starts its line. Left alone: a
        comment, a splice or a directive inside, an unparsed region. A split that makes a function too long is rejected
        by the regression check (plan 28, C3). Proof: the only tokens replaced are `,` by `;`
        (`replaced_tokens_only`), and no new parse error (`health`).
        (Fixer)
    """

    kind = "split_comma_statement"
    languages = ("c",)
    description = "write each part of a comma expression as a statement"
    proofs = ("replaced_tokens_only", "health")

    def proof(self, context: FixContext, after: str) -> bool:
        """
            Only `,` replaced by `;`, and the fixed file is healthy.

            Parameters
            ----------
            context : FixContext
                File (text before the fix), diagnostic and check parameters.
            after : str
                Text of the file with the edits of the fix applied.

            Returns
            ----------
            bool
                True when the proof holds.
        """
        return replaced_tokens_only(context.source.text, after, {",": (";",)}) and healthy(context, after)

    @staticmethod
    def operands(expression: Node) -> list[Node]:
        """
            Operands of a comma expression, nested comma expressions flattened.

            Parameters
            ----------
            expression : Node
                The COMMA_EXPRESSION.

            Returns
            ----------
            list[Node]
                The operands, in order.
        """
        found: list[Node] = []
        for operand in expression.fields.get("operands") or expression.children:
            found.extend(SplitCommaStatement.operands(operand) if operand.kind is NodeKind.COMMA_EXPRESSION else [operand])
        return found

    def propose(self, context: FixContext) -> tuple[Edit, ...]:
        """
            Compute the edits (see class description).

            Parameters
            ----------
            context : FixContext
                File, diagnostic and check parameters.

            Returns
            ----------
            tuple[Edit, ...]
                The edits.
        """
        unit: CUnit | None = context.unit
        location = context.diagnostic.location
        if unit is None:
            return ()
        expression: Node | None = node_at(unit, location.line, location.column, NodeKind.COMMA_EXPRESSION)
        statement: Node | None = expression.parent if expression is not None else None
        if expression is None or statement is None or statement.kind is not NodeKind.EXPRESSION_STATEMENT or statement.parent is None:
            return ()
        first: Token | None = statement.first
        last: Token | None = statement.last
        if statement.parent.kind is not NodeKind.COMPOUND_STATEMENT or first is None or last is None or last.text != ";":
            return ()
        if has_trivia_between(unit, first, last) or unit.in_error(first.offset) or not starts_line(unit, first):
            return ()
        operands: list[Node] = self.operands(expression)
        separator: str = ";" + context.eol + leading_whitespace(context.source.line(first.line))
        edits: list[Edit] = []
        for previous, current in zip(operands, operands[1:]):
            end: Token | None = previous.last
            start: Token | None = current.first
            if end is None or start is None:
                return ()
            between: list[Token] = [token for token in unit.tokens[end.index + 1:start.index] if token.kind not in (TokenKind.WHITESPACE, TokenKind.NEWLINE)]
            if [token.text for token in between] != [","]:
                return ()
            edits.append(Edit(between[0].offset, start.offset, separator))
        return tuple(edits)


class KernelMacros(Fixer):
    """
        CLINUX-A2 `array_size` (plan 28, V-26; heuristic: a review item fix): write `ARRAY_SIZE(a)` for
        `sizeof(a) / sizeof(a[0])` or `sizeof(a) / sizeof(*a)`. Only for a name declared once where the expression can
        see it (a parameter, a local of any block of the function or a file-scope name), as an array that is not a
        parameter (a parameter array is a pointer). Left alone: a file where ARRAY_SIZE is not known (neither used, nor
        a macro of the project, nor defined by `<linux/kernel.h>` or `<linux/array_size.h>` included directly or
        through project headers), a comment, a splice or a directive inside, an unparsed region.
        CLINUX-A2 `sizeof_field` (V-27, plan 36 POLISH-08): write `sizeof_field(struct s, f)` for
        `sizeof(((struct s *)0)->f)`, a `struct` or `union` named without a body, cast from the literal `0`. Left alone:
        a file where sizeof_field is not known (neither used, nor a macro of the project, nor defined by
        `<linux/stddef.h>`), a comment, a splice or a directive inside, an unparsed region. Proof: no new parse error
        (`health`).
        (Fixer)
    """

    kind = "kernel_macros"
    languages = ("c",)
    description = "use the kernel macro"
    proofs = ("health",)

    def proof(self, context: FixContext, after: str) -> bool:
        """
            The fixed file is healthy.

            Parameters
            ----------
            context : FixContext
                File (text before the fix), diagnostic and check parameters.
            after : str
                Text of the file with the edits of the fix applied.

            Returns
            ----------
            bool
                True when the proof holds.
        """
        return healthy(context, after)

    @staticmethod
    def _array_name(division: Node) -> str | None:
        """
            Name of the array of `sizeof(a) / sizeof(a[0])` (or `/ sizeof(*a)`).

            Parameters
            ----------
            division : Node
                A BINARY_EXPRESSION.

            Returns
            ----------
            str | None
                The name, or None when the expression has another shape.
        """
        left: Node | None = division.fields.get("left")
        right: Node | None = division.fields.get("right")
        if division.fields.get("operator") != "/" or left is None or right is None or NodeKind.SIZEOF_EXPRESSION not in (left.kind, right.kind) or left.kind is not right.kind:
            return None
        array: Node | None = unparenthesized(left.fields.get("value"))
        element: Node | None = unparenthesized(right.fields.get("value"))
        if array is None or element is None or array.kind is not NodeKind.IDENTIFIER:
            return None
        if element.kind is NodeKind.SUBSCRIPT_EXPRESSION:
            index: Node | None = element.fields.get("index")
            if index is None or index.kind is not NodeKind.NUMBER_LITERAL or index.fields.get("value") != "0":
                return None
            base: Node | None = unparenthesized(element.fields.get("value"))
        elif element.kind is NodeKind.UNARY_EXPRESSION and element.fields.get("operator") == "*":
            base = unparenthesized(element.fields.get("operand"))
        else:
            return None
        return array.name if base is not None and base.kind is NodeKind.IDENTIFIER and base.name == array.name else None

    def propose(self, context: FixContext) -> tuple[Edit, ...]:
        """
            Compute the edits (see class description).

            Parameters
            ----------
            context : FixContext
                File, diagnostic and check parameters.

            Returns
            ----------
            tuple[Edit, ...]
                The edits.
        """
        unit: CUnit | None = context.unit
        location = context.diagnostic.location
        if unit is None:
            return ()
        if context.diagnostic.check_id == SIZEOF_FIELD_CHECK:
            return self._field_size(unit, context)
        for division in nodes_at(unit, location.line, location.column, NodeKind.BINARY_EXPRESSION):
            name: str | None = self._array_name(division)
            if name is None or division.first is None or division.last is None:
                continue
            if has_trivia_between(unit, division.first, division.last) or unit.in_error(division.first.offset):
                return ()
            declared: list[tuple[Node, Node]] = visible_declarators(unit, division, name)
            if len(declared) != 1 or declared[0][0].kind is not NodeKind.DECLARATION or "array" not in (declared[0][1].fields.get("suffixes") or ()):
                return ()
            known: bool = ARRAY_SIZE_MACRO in macro_names(context) or any(token.text == ARRAY_SIZE_MACRO for token in unit.tokens)
            if not known and not reaches_header(context, ARRAY_SIZE_HEADERS):
                return ()
            return (Edit(division.first.offset, division.last.end_offset, f"{ARRAY_SIZE_MACRO}({name})"),)
        return ()

    @staticmethod
    def _field_size(unit: CUnit, context: FixContext) -> tuple[Edit, ...]:
        """
            The edit of `sizeof_field` (V-27, see class description).

            Parameters
            ----------
            unit : CUnit
                The file.
            context : FixContext
                File, diagnostic and check parameters.

            Returns
            ----------
            tuple[Edit, ...]
                The edit, or nothing.
        """
        location = context.diagnostic.location
        size: Node | None = node_at(unit, location.line, location.column, NodeKind.SIZEOF_EXPRESSION)
        member: Node | None = unparenthesized(size.fields.get("value")) if size is not None and size.fields.get("operator") == "sizeof" else None
        if size is None or member is None or member.kind is not NodeKind.MEMBER_EXPRESSION or member.fields.get("operator") != "->" or not member.fields.get("field"):
            return ()
        cast: Node | None = unparenthesized(member.fields.get("value"))
        if cast is None or cast.kind is not NodeKind.CAST_EXPRESSION:
            return ()
        written: Node | None = cast.fields.get("type")
        zero: Node | None = unparenthesized(cast.fields.get("value"))
        record: Node | None = written.children[0] if written is not None and written.children else None
        if written is None or record is None or written.fields.get("pointer_depth") != 1 or record.kind not in RECORD_SPECIFIERS or record.fields.get("has_body"):
            return ()
        if zero is None or zero.kind is not NodeKind.NUMBER_LITERAL or zero.fields.get("value") != "0" or not record.fields.get("name"):
            return ()
        if size.first is None or size.last is None or has_trivia_between(unit, size.first, size.last) or unit.in_error(size.first.offset):
            return ()
        known: bool = SIZEOF_FIELD_MACRO in macro_names(context) or any(token.text == SIZEOF_FIELD_MACRO for token in unit.tokens)
        if not known and not reaches_header(context, SIZEOF_FIELD_HEADERS):
            return ()
        text: str = context.source.text[record.start_offset:record.end_offset]
        return (Edit(size.first.offset, size.last.end_offset, f"{SIZEOF_FIELD_MACRO}({text}, {member.fields['field']})"),)


class AddStatic(Fixer):
    """
        C-A4 `should_be_static` (plan 28, V-20; heuristic: a review item fix): write `static ` before each declaration
        of the function or file-scope variable in its file (definition and prototypes alike). Left alone: a context
        without a project view, `main` and the names of the `exempt` parameter, a name another project file uses or
        mentions (a declaration in a header), a name in a string or character literal of the file (an assembly or a
        symbol lookup may use it), a declaration with `extern`, `typedef`, an attribute or assembly label, several
        declarators, a declaration in a directive or an unparsed region. Proof: the only token added is `static`
        (`inserted_tokens_only`), and the file has as many functions (`health`).
        (Fixer)
    """

    kind = "add_static"
    languages = ("c",)
    description = "give the symbol internal linkage"
    proofs = ("inserted_tokens_only", "health")

    def proof(self, context: FixContext, after: str) -> bool:
        """
            Only `static` added, and the fixed file is healthy.

            Parameters
            ----------
            context : FixContext
                File (text before the fix), diagnostic and check parameters.
            after : str
                Text of the file with the edits of the fix applied.

            Returns
            ----------
            bool
                True when the proof holds.
        """
        return inserted_tokens_only(context.source.text, after, ("static",)) and healthy(context, after)

    @staticmethod
    def _declarations(unit: CUnit, name: str) -> list[Node] | None:
        """
            Every file-scope declaration of a name in its file (function definitions included).

            Parameters
            ----------
            unit : CUnit
                The file.
            name : str
                The name.

            Returns
            ----------
            list[Node] | None
                The FUNCTION_DEFINITION and DECLARATION nodes, or None when one of them cannot take `static`.
        """
        found: list[Node] = []
        for node in unit.tree.children:
            if node.kind is NodeKind.FUNCTION_DEFINITION:
                if node.fields.get("name") == name:
                    found.append(node)
                continue
            if node.kind is not NodeKind.DECLARATION:
                continue
            declarators: tuple[Node, ...] = tuple(node.fields.get("declarators") or ())
            if not any(plain_declarator(item).name == name for item in declarators):
                continue
            if len(declarators) != 1:
                return None
            found.append(node)
        for node in found:
            storage: set[str] = set(node.fields.get("storage") or ())
            if storage & {"extern", "static", "typedef", "register", "auto"} or node.first is None or node.last is None:
                return None
            if has_trivia_between(unit, node.first, node.first) or unit.in_error(node.first.offset):
                return None
            if any(token.text in ATTRIBUTE_WORDS or token.text == "asm" for token in unit.tokens[node.first.index:node.last.index + 1]):
                return None
        return found or None

    def propose(self, context: FixContext) -> tuple[Edit, ...]:
        """
            Compute the edits (see class description).

            Parameters
            ----------
            context : FixContext
                File, diagnostic and check parameters.

            Returns
            ----------
            tuple[Edit, ...]
                The edits.
        """
        unit: CUnit | None = context.unit
        location = context.diagnostic.location
        if unit is None or not context.project.available or context.source.kind != "c":
            return ()
        token: Token | None = token_at(unit, location.line, location.column)
        if token is None or token.kind is not TokenKind.IDENTIFIER:
            return ()
        name: str = token.text
        if name == "main" or name in tuple(context.parameters.get("exempt") or ()) or context.project.is_used_outside(name) or mentioned_elsewhere(context, name):
            return ()
        word: re.Pattern[str] = re.compile(rf"(?<![A-Za-z0-9_$]){re.escape(name)}(?![A-Za-z0-9_$])")
        if any(item.kind in (TokenKind.STRING, TokenKind.CHAR) and word.search(item.text) for item in unit.tokens):
            return ()
        declarations: list[Node] | None = self._declarations(unit, name)
        if declarations is None:
            return ()
        return tuple(sorted({Edit(node.first.offset, node.first.offset, "static ") for node in declarations if node.first is not None}))


class AddConst(Fixer):
    """
        C-A1 `const_candidate` (plan 28, V-21; heuristic: a review item fix): write `const` after the type of a pointer
        parameter whose data the function only reads, `char *text` becoming `char const *text`, in the definition and
        in every prototype of the function, in its file and in the other project files (a prototype in a header: one
        multi-file fix, plan 28 C6). Left alone: a parameter that is not a plain pointer of one level, a type written
        with something else than words before the star, a `static` function another file declares or a function
        another file defines (two functions of one name), a function name used otherwise than called (stored in a
        function pointer of a fixed type) or in a directive, in any project file, a prototype whose parameter has
        another type, a directive or an unparsed region. Proof, in each edited file: the only tokens added are `const`
        (`inserted_tokens_only`), and no new parse error (`health`).
        (Fixer)
    """

    kind = "add_const"
    languages = ("c",)
    description = "mark the pointed data const"
    proofs = ("inserted_tokens_only", "health")

    def proof(self, context: FixContext, after: str) -> bool:
        """
            Only `const` added, and the fixed file is healthy.

            Parameters
            ----------
            context : FixContext
                File (text before the fix), diagnostic and check parameters.
            after : str
                Text of the file with the edits of the fix applied.

            Returns
            ----------
            bool
                True when the proof holds.
        """
        return inserted_tokens_only(context.source.text, after, ("const",)) and healthy(context, after)

    @staticmethod
    def _only_called(unit: CUnit, name: str, declared: frozenset[int]) -> bool:
        """
            Whether every identifier token of a name in a file is a call of it or one of its declared names.

            Parameters
            ----------
            unit : CUnit
                A file of the project.
            name : str
                Function name.
            declared : frozenset[int]
                Token indexes of the declared names (definition and prototypes of the fixed file).

            Returns
            ----------
            bool
                True when the function is only called.
        """
        callees: set[int] = set()
        for call in unit.calls:
            function: Node | None = call.node.fields.get("function")
            if call.name == name and function is not None and function.first is not None:
                callees.add(function.first.index)
        return all(token.index in callees or token.index in declared for token in unit.tokens if token.kind is TokenKind.IDENTIFIER and token.text == name and not token.in_directive) \
            and not any(token.text == name and token.in_directive for token in unit.tokens)

    @staticmethod
    def _insertion(unit: CUnit, parameter: Node) -> Edit | None:
        """
            Insertion of ` const` after the type words of a pointer parameter (before its star).

            Parameters
            ----------
            unit : CUnit
                The file.
            parameter : Node
                The PARAMETER node.

            Returns
            ----------
            Edit | None
                The edit, or None when the type is not words followed by one star.
        """
        if parameter.first is None or parameter.last is None or has_trivia_between(unit, parameter.first, parameter.last):
            return None
        tokens: list[Token] = [token for token in unit.tokens[parameter.first.index:parameter.last.index + 1] if not token.is_trivia]
        stars: list[int] = [position for position, token in enumerate(tokens) if token.text == "*"]
        if len(stars) != 1 or stars[0] == 0 or any(token.kind not in (TokenKind.IDENTIFIER, TokenKind.KEYWORD) for token in tokens[:stars[0]]):
            return None
        if any(token.text in ("const", "[", "(") for token in tokens):
            return None
        end: Token = tokens[stars[0] - 1]
        return Edit(end.end_offset, end.end_offset, " const")

    def propose(self, context: FixContext) -> tuple[Edit, ...]:
        """
            Compute the edits (see class description).

            Parameters
            ----------
            context : FixContext
                File, diagnostic and check parameters.

            Returns
            ----------
            tuple[Edit, ...]
                The edits.
        """
        unit: CUnit | None = context.unit
        location = context.diagnostic.location
        if unit is None:
            return ()
        token: Token | None = token_at(unit, location.line, location.column)
        target: tuple[int, FunctionInfo] | None = None
        for function in unit.functions:
            for position, parameter in enumerate(function.parameters):
                if token is not None and parameter.node.fields.get("name_token") is token:
                    target = (position, function)
        if target is None:
            return ()
        position, function = target
        name: str = function.name
        reference: ParameterInfo = function.parameters[position]
        if reference.pointer_depth != 1 or unit.in_error(reference.node.start_offset):
            return ()
        declarations: list[FunctionInfo] = [item for item in (*unit.functions, *unit.prototypes) if item.name == name]
        declared: frozenset[int] = frozenset(item.declarator.fields["name_token"].index for item in declarations if item.declarator.fields.get("name_token") is not None)
        if not self._only_called(unit, name, declared):
            return ()
        own: str = context.project.path or context.source.path
        word: re.Pattern[str] = re.compile(rf"(?<![A-Za-z0-9_$]){re.escape(name)}(?![A-Za-z0-9_$])")
        others: list[tuple[str, CUnit, list[FunctionInfo]]] = []
        for source in context.project.files("c"):
            if source.path == own or word.search(source.text) is None:
                continue
            other: object = context.project.unit(source.path)
            if not isinstance(other, CUnit):
                return ()
            prototypes: list[FunctionInfo] = [item for item in (*other.functions, *other.prototypes) if item.name == name]
            if prototypes and (function.is_static or any(item.is_definition for item in prototypes)):
                return ()
            prototype_names: frozenset[int] = frozenset(item.declarator.fields["name_token"].index for item in prototypes if item.declarator.fields.get("name_token") is not None)
            if not self._only_called(other, name, prototype_names):
                return ()
            if prototypes:
                others.append((source.path, other, prototypes))
        edits: list[Edit] = []
        for path, file_unit, items in ((own, unit, declarations), *others):
            for item in items:
                parameters: tuple[ParameterInfo, ...] = item.parameters
                if len(parameters) != len(function.parameters) or parameters[position].type_text != reference.type_text or parameters[position].pointer_depth != 1:
                    return ()
                if file_unit.in_error(parameters[position].node.start_offset):
                    return ()
                edit: Edit | None = self._insertion(file_unit, parameters[position].node)
                if edit is None:
                    return ()
                edits.append(edit if path == own else Edit(edit.start, edit.end, edit.replacement, path))
        return tuple(sorted(set(edits), key=lambda edit: (edit.path, edit.start, edit.end)))


def guard_depth(unit: CUnit) -> int | None:
    """
        Conditional depth of the code of a file inside its include guard: 1 for a file wrapped in
        `#ifndef X` / `#define X` / `#endif`, 0 for a file without such a guard (`#pragma once` counts as no
        conditional).

        Parameters
        ----------
        unit : CUnit
            The file.

        Returns
        ----------
        int | None
            1 with a guard, 0 with `#pragma once`, None with neither.
    """
    directives: tuple[Directive, ...] = unit.directives
    if any(directive.name == "pragma" and PRAGMA_ONCE_OPERAND.match(directive.operand) for directive in directives):
        return 0
    if len(directives) < 3 or directives[0].name != "ifndef" or directives[1].name != "define" or directives[-1].name != "endif":
        return None
    name: str = directives[0].operand.split()[0] if directives[0].operand.split() else ""
    defined: list[str] = directives[1].operand.split()
    closing: list[Directive] = [directive for directive in directives[1:] if directive.depth == 0 and directive.name in ("endif", "else", "elif")]
    if not name or not defined or defined[0] != name or closing != [directives[-1]]:
        return None
    return 1


def conditional_depth(unit: CUnit, line: int) -> int:
    """
        Number of conditional blocks (`#if`, `#ifdef`, `#ifndef`) open at a line of a file.

        Parameters
        ----------
        unit : CUnit
            The file.
        line : int
            1-based line.

        Returns
        ----------
        int
            The depth.
    """
    depth: int = 0
    for directive in unit.directives:
        if directive.line >= line:
            break
        if directive.name in CONDITIONAL_OPENERS:
            depth += 1
        elif directive.name == "endif":
            depth -= 1
    return depth


def inside_braces(unit: CUnit, offset: int) -> bool:
    """
        Whether an offset lies inside a file-scope construct (a function body, a record, an initializer list).

        Parameters
        ----------
        unit : CUnit
            The file.
        offset : int
            The offset.

        Returns
        ----------
        bool
            True when it does.
    """
    return any(child.start_offset < offset < child.end_offset for child in unit.tree.children)


def project_units(context: FixContext) -> list[CUnit]:
    """
        Units of every C file of the project, the file being fixed first (only it without a project view).

        Parameters
        ----------
        context : FixContext
            The fix context.

        Returns
        ----------
        list[CUnit]
            The units.
    """
    units: list[CUnit] = [context.unit] if context.unit is not None else []
    own: str = context.project.path or context.source.path
    for source in context.project.files("c"):
        if source.path != own:
            other: object = context.project.unit(source.path)
            if isinstance(other, CUnit):
                units.append(other)
    return units


def one_literal_changed(before: str, after: str) -> bool:
    """
        Whether a fix changed exactly one string literal and nothing else (`gnu_message_text`, V-38).

        Parameters
        ----------
        before : str
            Original text.
        after : str
            Fixed text.

        Returns
        ----------
        bool
            True when the proof holds.
    """
    old: tuple[tuple[str, str], ...] = code_items(tokenize(before))
    new: tuple[tuple[str, str], ...] = code_items(tokenize(after))
    if len(old) != len(new):
        return False
    changed: list[tuple[tuple[str, str], tuple[str, str]]] = [(first, second) for first, second in zip(old, new) if first != second]
    return len(changed) == 1 and changed[0][0][0] == changed[0][1][0] == TokenKind.STRING.value


class StandardKeyword(Fixer):
    """
        `language_extensions` `keyword` (plan 28, V-33): write the standard keyword for a GNU spelling of it:
        `__inline` and `__inline__` become `inline`, `__restrict` and `__restrict__` become `restrict`, `__const`
        becomes `const`, `__signed__` becomes `signed`, `__volatile__` becomes `volatile`, and `__alignof__` becomes
        `_Alignof` when its operand is a parenthesized type name (`_Alignof` takes no expression). The other
        extension keywords (`__attribute__`, `__typeof__`, `__builtin_*`, `__extension__`, `__label__`,
        `__auto_type`) have no standard twin and stay. Left alone: a keyword inside a directive, a standard keyword that
        is a macro of the project (`#define inline __inline__`). Unsafe: `__alignof__` gives the preferred alignment on
        some targets, `_Alignof` the required one. Proof: the tokens differ only by these aliases (`alias_tokens`).
        (Fixer)
    """

    kind = "standard_keyword"
    languages = ("c",)
    description = "write the standard keyword"
    proofs = ("alias_tokens",)

    def _token(self, context: FixContext) -> Token | None:
        """
            The keyword of the diagnostic, when it may be rewritten.

            Parameters
            ----------
            context : FixContext
                The fix context.

            Returns
            ----------
            Token | None
                The token, or None.
        """
        unit: CUnit | None = context.unit
        location = context.diagnostic.location
        token: Token | None = token_at(unit, location.line, location.column) if unit is not None else None
        if unit is None or token is None or token.text not in KEYWORD_ALIASES or token.in_directive:
            return None
        if KEYWORD_ALIASES[token.text] in macro_names(context):
            return None
        if token.text == ALIGNOF_EXTENSION:
            opening: Token | None = next_code(unit, token)
            operand: Token | None = next_code(unit, opening) if opening is not None and opening.text == "(" else None
            if operand is None or operand.text not in TYPE_STARTS:
                return None
        return token

    def proof(self, context: FixContext, after: str) -> bool:
        """
            Only extension keywords replaced by their standard spelling.

            Parameters
            ----------
            context : FixContext
                File (text before the fix), diagnostic and check parameters.
            after : str
                Text of the file with the edits of the fix applied.

            Returns
            ----------
            bool
                True when the proof holds.
        """
        return alias_tokens(context.source.text, after, KEYWORD_ALIASES)

    def propose(self, context: FixContext) -> tuple[Edit, ...]:
        """
            Compute the edits (see class description).

            Parameters
            ----------
            context : FixContext
                File, diagnostic and check parameters.

            Returns
            ----------
            tuple[Edit, ...]
                The edits.
        """
        token: Token | None = self._token(context)
        return (Edit(token.offset, token.end_offset, KEYWORD_ALIASES[token.text]),) if token is not None else ()


class DefineToEnum(Fixer):
    """
        CGNU-H1 `define` (plan 28, V-35; heuristic: a review item fix): `#define N 10` becomes `enum { N = 10 };`, the
        sign kept and the parentheses around the value dropped; a trailing comment stays. Left alone: a value with a
        suffix (`10L`, `10U`) or outside the range of `int`, a name used in another directive anywhere in the project
        (`#if`, `#ifdef`, `#undef`, another macro body) or defined twice, a definition inside a conditional block (the
        include guard aside), inside a function or a record, or continued by a splice, a header without an include
        guard or `#pragma once` (a second inclusion would define the constant twice), a file that tests
        `__ASSEMBLY__` or `__ASSEMBLER__` (a header shared with assembly), an unparsed region. Proof: no new parse
        error (`health`).
        (Fixer)
    """

    kind = "define_to_enum"
    languages = ("c",)
    description = "define the integer constant with enum"
    proofs = ("health",)

    def proof(self, context: FixContext, after: str) -> bool:
        """
            The fixed file is healthy.

            Parameters
            ----------
            context : FixContext
                File (text before the fix), diagnostic and check parameters.
            after : str
                Text of the file with the edits of the fix applied.

            Returns
            ----------
            bool
                True when the proof holds.
        """
        return healthy(context, after)

    @staticmethod
    def value_text(tokens: list[Token]) -> str | None:
        """
            Value of an integer constant macro body, without its parentheses, when it fits an `int`.

            Parameters
            ----------
            tokens : list[Token]
                Significant tokens of the body (no comment).

            Returns
            ----------
            str | None
                The sign and the number as written (`-0x20`), or None.
        """
        texts: list[str] = [token.text for token in tokens]
        if len(texts) >= 2 and texts[0] == "(" and texts[-1] == ")":
            texts = texts[1:-1]
        sign: str = texts[0] if texts and texts[0] in ("-", "+") else ""
        number: list[str] = texts[1:] if sign else texts
        if len(number) != 1 or INTEGER_LITERAL.fullmatch(number[0]) is None:
            return None
        text: str = number[0]
        if text[:2] in ("0x", "0X"):
            value: int = int(text, 16)
        elif len(text) > 1 and text[0] == "0":
            if any(digit not in "01234567" for digit in text):
                return None
            value = int(text, 8)
        else:
            value = int(text, 10)
        if value > INT_MAX:
            return None
        return ("-" if sign == "-" else "") + text

    @staticmethod
    def _used_elsewhere(context: FixContext, macro: MacroDefinition) -> bool:
        """
            Whether the name of a macro appears in a directive other than its definition, in any file of the project.

            Parameters
            ----------
            context : FixContext
                The fix context.
            macro : MacroDefinition
                The definition.

            Returns
            ----------
            bool
                True when it does.
        """
        for unit in project_units(context):
            for directive in unit.directives:
                if directive is macro.directive:
                    continue
                if any(token.kind is TokenKind.IDENTIFIER and token.text == macro.name for token in directive.tokens):
                    return True
        return False

    def propose(self, context: FixContext) -> tuple[Edit, ...]:
        """
            Compute the edits (see class description).

            Parameters
            ----------
            context : FixContext
                File, diagnostic and check parameters.

            Returns
            ----------
            tuple[Edit, ...]
                The edits.
        """
        unit: CUnit | None = context.unit
        if unit is None:
            return ()
        location = context.diagnostic.location
        macro: MacroDefinition | None = next((macro for macro in unit.macros if macro.directive.line == location.line and macro.parameters is None), None)
        if macro is None or macro.directive.continued or unit.in_error(macro.directive.tokens[0].offset):
            return ()
        body: list[Token] = [token for token in macro.body if token.kind not in (TokenKind.WHITESPACE, TokenKind.NEWLINE, TokenKind.COMMENT)]
        value: str | None = self.value_text(body)
        if value is None or not body:
            return ()
        depth: int | None = guard_depth(unit)
        header: bool = PurePosixPath(context.source.path).suffix == ".h"
        if (header and depth is None) or conditional_depth(unit, macro.directive.line) != (depth or 0):
            return ()
        if inside_braces(unit, macro.directive.tokens[0].offset) or any(token.text in ASSEMBLY_MACROS for token in unit.tokens):
            return ()
        if sum(1 for other in project_units(context) for definition in other.macros if definition.name == macro.name) != 1 or self._used_elsewhere(context, macro):
            return ()
        start: int = macro.directive.tokens[0].offset
        return (Edit(start, body[-1].end_offset, f"enum {{ {macro.name} = {value} }};"),)


class ExplicitInt(Fixer):
    """
        CGNU-V3 `implicit_int` (plan 28, V-36): write the `int` that a declaration or a function definition omits.
        After the last specifier (`static counter` becomes `static int counter`); before a function name that starts
        its line with no specifier, on a line of its own (the GNU layout: `int` then `zero (void)`); otherwise before
        the declarator. Left alone: a K&R definition (unparsed), a declaration without any specifier whose declarator
        is a function (`FOO (x);` is a macro call), a name that is a macro of the project, a specifier that is not a
        keyword (an attribute or a macro), an unparsed region. Proof: the only token added is `int`
        (`inserted_tokens_only`), and no new parse error (`health`).
        (Fixer)
    """

    kind = "explicit_int"
    languages = ("c",)
    description = "write the implicit int"
    proofs = ("inserted_tokens_only", "health")

    def proof(self, context: FixContext, after: str) -> bool:
        """
            Only `int` added, and the fixed file is healthy.

            Parameters
            ----------
            context : FixContext
                File (text before the fix), diagnostic and check parameters.
            after : str
                Text of the file with the edits of the fix applied.

            Returns
            ----------
            bool
                True when the proof holds.
        """
        return inserted_tokens_only(context.source.text, after, {"int"}) and healthy(context, after)

    def propose(self, context: FixContext) -> tuple[Edit, ...]:
        """
            Compute the edits (see class description).

            Parameters
            ----------
            context : FixContext
                File, diagnostic and check parameters.

            Returns
            ----------
            tuple[Edit, ...]
                The edits.
        """
        unit: CUnit | None = context.unit
        if unit is None:
            return ()
        location = context.diagnostic.location
        node: Node | None = node_at(unit, location.line, location.column, NodeKind.FUNCTION_DEFINITION, NodeKind.DECLARATION)
        specifiers: object = node.fields.get("specifiers") if node is not None else None
        if node is None or node.first is None or getattr(specifiers, "has_type", True) or unit.in_error(node.first.offset):
            return ()
        tokens: list[Token] = list(getattr(specifiers, "tokens", ()))
        if any(token.kind is not TokenKind.KEYWORD for token in tokens if token.kind not in (TokenKind.WHITESPACE, TokenKind.NEWLINE)):
            return ()
        definition: bool = node.kind is NodeKind.FUNCTION_DEFINITION
        items: list[Node] = [node.fields["declarator"]] if definition else list(node.fields.get("declarators") or ())
        if not items:
            return ()
        declarator: Node = plain_declarator(items[0])
        names: frozenset[str] = macro_names(context)
        if any(plain_declarator(item).name in names for item in items) or declarator.first is None:
            return ()
        if not definition and not tokens and declarator.fields.get("declares_function"):
            return ()
        significant: list[Token] = [token for token in tokens if token.kind is TokenKind.KEYWORD]
        if significant:
            return (Edit(significant[-1].end_offset, significant[-1].end_offset, " int"),)
        if definition and starts_line(unit, declarator.first):
            return (Edit(declarator.first.offset, declarator.first.offset, "int" + context.eol),)
        return (Edit(declarator.first.offset, declarator.first.offset, "int "),)


class GnuMessageText(Fixer):
    """
        CGNU-A10 `final_period` and CGNU-A16 `grave_accent` (plan 28, V-38; heuristic: review item fixes): remove the
        period that ends a message (`"cannot read the file.\\n"`), or write `'` for the grave accent that opens a
        quotation (`` `%s' `` becomes `'%s'`), at the character the diagnostic points to. Left alone: a character that
        is not the expected one, a string continued by a splice or inside a directive, an unparsed region. Unsafe: the
        program prints another text (tests and translations that expect the old one). Proof: only one string literal
        changed (`one_literal_changed`), and no new parse error (`health`).
        (Fixer)
    """

    kind = "gnu_message_text"
    languages = ("c",)
    description = "write the message in the GNU form"
    proofs = ("health",)

    def proof(self, context: FixContext, after: str) -> bool:
        """
            Only one string literal changed, and the fixed file is healthy.

            Parameters
            ----------
            context : FixContext
                File (text before the fix), diagnostic and check parameters.
            after : str
                Text of the file with the edits of the fix applied.

            Returns
            ----------
            bool
                True when the proof holds.
        """
        return one_literal_changed(context.source.text, after) and healthy(context, after)

    def propose(self, context: FixContext) -> tuple[Edit, ...]:
        """
            Compute the edits (see class description).

            Parameters
            ----------
            context : FixContext
                File, diagnostic and check parameters.

            Returns
            ----------
            tuple[Edit, ...]
                The edits.
        """
        unit: CUnit | None = context.unit
        line: Line | None = context.line(context.diagnostic.location.line)
        if unit is None or line is None:
            return ()
        offset: int = line.start + context.diagnostic.location.column - 1
        literal: Token | None = next((token for token in unit.tokens_on_line(line.number) if token.offset < offset < token.end_offset - 1), None)
        if literal is None or literal.kind is not TokenKind.STRING or "\n" in literal.text or "\r" in literal.text or literal.in_directive or unit.in_error(literal.offset):
            return ()
        character: str = context.source.text[offset]
        if character == ".":
            return (Edit(offset, offset + 1, ""),)
        if character == "`":
            return (Edit(offset, offset + 1, "'"),)
        return ()


class IncludeInsteadOfDeclaration(Fixer):
    """
        CGNU-A14 `own_declaration` (plan 28, V-39): delete the program's own declaration of a system function and
        include the header that declares it (`SYSTEM_HEADERS`) at its place, so that every use after it stays
        declared; the include is not added when an earlier `#include` of the file already names the header. Only a
        file-scope declaration of that one function, alone on its lines. Left alone: a function not in the table, a
        K&R declaration (an empty parameter list), a declaration of several names, inside a conditional block (the
        include guard aside) or sharing its lines with other code or a comment, a function the project defines, a file
        that defines a feature test macro after the declaration (it must precede the system includes), an unparsed
        region. Proof: no new parse error (`health`).
        (Fixer)
    """

    kind = "include_instead_of_declaration"
    languages = ("c",)
    description = "include the system header instead of declaring the function"
    proofs = ("health",)

    def proof(self, context: FixContext, after: str) -> bool:
        """
            The fixed file is healthy.

            Parameters
            ----------
            context : FixContext
                File (text before the fix), diagnostic and check parameters.
            after : str
                Text of the file with the edits of the fix applied.

            Returns
            ----------
            bool
                True when the proof holds.
        """
        return healthy(context, after)

    def propose(self, context: FixContext) -> tuple[Edit, ...]:
        """
            Compute the edits (see class description).

            Parameters
            ----------
            context : FixContext
                File, diagnostic and check parameters.

            Returns
            ----------
            tuple[Edit, ...]
                The edits.
        """
        unit: CUnit | None = context.unit
        if unit is None:
            return ()
        location = context.diagnostic.location
        name_token: Token | None = token_at(unit, location.line, location.column)
        header: str | None = SYSTEM_HEADERS.get(name_token.text) if name_token is not None else None
        if name_token is None or header is None:
            return ()
        declaration: Node | None = next((child for child in unit.tree.children if child.kind is NodeKind.DECLARATION and child.start_offset <= name_token.offset < child.end_offset), None)
        items: list[Node] = list(declaration.fields.get("declarators") or ()) if declaration is not None else []
        if declaration is None or declaration.first is None or declaration.last is None or len(items) != 1 or unit.in_error(declaration.first.offset):
            return ()
        declarator: Node = items[0]
        parameters: Node | None = declarator.fields.get("parameters")
        if declarator.kind is not NodeKind.FUNCTION_DECLARATOR or declarator.name != name_token.text or parameters is None or parameters.fields.get("empty"):
            return ()
        if has_trivia_between(unit, declaration.first, declaration.last) or not starts_line(unit, declaration.first) or not ends_line(unit, declaration.last):
            return ()
        if conditional_depth(unit, declaration.line) != (guard_depth(unit) or 0):
            return ()
        if any(function.name == name_token.text for function in unit.functions) or context.project.definitions(name_token.text):
            return ()
        if any(directive.line > declaration.end_line and directive.name == "define" and FEATURE_TEST_MACRO.match(directive.operand) for directive in unit.directives):
            return ()
        first: Line = context.source.line(declaration.line)
        last: Line = context.source.line(declaration.end_line)
        included: bool = any(include.target == header and include.system and include.directive.line < declaration.line for include in unit.includes)
        replacement: str = "" if included else f"#include <{header}>{last.eol or context.eol}"
        return (Edit(first.start, last.end + len(last.eol), replacement),)


class WarnOnce(Fixer):
    """
        CLINUX-A3 `warn_on_once` (plan 28, V-40; heuristic: a review item fix): `WARN_ON(` becomes `WARN_ON_ONCE(` and
        `WARN(` becomes `WARN_ONCE(`. Left alone: a name not followed by `(`, a name that is a macro of the project
        while its `_ONCE` form is not. Unsafe: the warning is then printed once, not at every occurrence. Proof: the
        only tokens replaced are these names (`replaced_tokens_only`), and no new parse error (`health`).
        (Fixer)
    """

    kind = "warn_once"
    languages = ("c",)
    description = "warn once"
    proofs = ("replaced_tokens_only", "health")

    def proof(self, context: FixContext, after: str) -> bool:
        """
            Only the warning names replaced by their `_ONCE` form, and the fixed file is healthy.

            Parameters
            ----------
            context : FixContext
                File (text before the fix), diagnostic and check parameters.
            after : str
                Text of the file with the edits of the fix applied.

            Returns
            ----------
            bool
                True when the proof holds.
        """
        pairs: dict[str, tuple[str, ...]] = {old: (new,) for old, new in WARN_ONCE_NAMES.items()}
        return replaced_tokens_only(context.source.text, after, pairs) and healthy(context, after)

    def propose(self, context: FixContext) -> tuple[Edit, ...]:
        """
            Compute the edits (see class description).

            Parameters
            ----------
            context : FixContext
                File, diagnostic and check parameters.

            Returns
            ----------
            tuple[Edit, ...]
                The edits.
        """
        unit: CUnit | None = context.unit
        location = context.diagnostic.location
        token: Token | None = token_at(unit, location.line, location.column) if unit is not None else None
        if unit is None or token is None or token.text not in WARN_ONCE_NAMES:
            return ()
        following: Token | None = next_code(unit, token)
        names: frozenset[str] = macro_names(context)
        if following is None or following.text != "(" or (token.text in names and WARN_ONCE_NAMES[token.text] not in names):
            return ()
        return (Edit(token.offset, token.end_offset, WARN_ONCE_NAMES[token.text]),)


def literal_pieces(unit: CUnit, first: Token, last: Token) -> list[Token] | None:
    """
        The string pieces between two tokens, when nothing else lies between them (no comment, splice, directive or
        macro such as `PRIu64`), every piece being on one line with the same encoding prefix and no trigraph.

        Parameters
        ----------
        unit : CUnit
            The file.
        first : Token
            First piece.
        last : Token
            Last piece.

        Returns
        ----------
        list[Token] | None
            The pieces, or None.
    """
    if has_trivia_between(unit, first, last):
        return None
    pieces: list[Token] = [token for token in unit.tokens[first.index:last.index + 1] if token.kind not in (TokenKind.WHITESPACE, TokenKind.NEWLINE)]
    starts: set[str] = set()
    for piece in pieces:
        start: re.Match[str] | None = LITERAL_START.match(piece.text)
        if piece.kind is not TokenKind.STRING or start is None or "\n" in piece.text or "\r" in piece.text or "??" in piece.text:
            return None
        starts.add(start.group(0))
    return pieces if len(starts) == 1 and len(pieces) > 1 else None


def joined_literal(pieces: list[Token]) -> str:
    """
        One literal made of the content of several pieces of the same prefix.

        Parameters
        ----------
        pieces : list[Token]
            The pieces.

        Returns
        ----------
        str
            The literal.
    """
    start: str = LITERAL_START.match(pieces[0].text).group(0)  # type: ignore[union-attr]
    return start + "".join(piece.text[len(start):-1] for piece in pieces) + start[-1]


class JoinString(Fixer):
    """
        CLINUX-F1 `split_string` (plan 28, V-41; heuristic: a review item fix): join the pieces of a string broken
        across lines into one literal on the line of the first piece. Left alone: an escape that the next piece would
        extend (`"\\x1" "F"`, `"\\1" "2"`), a macro between the pieces (`PRIu64`), a comment, a splice or a directive
        between them, pieces of different prefixes, a trigraph, an unparsed region. A joined line longer than the
        column limit is rejected by the regression check (plan 28, C3). Proof: the concatenated value is unchanged
        (`same_concatenated_literals`), and no new parse error (`health`).
        (Fixer)
    """

    kind = "join_string"
    languages = ("c",)
    description = "join the pieces of the string"
    proofs = ("same_literal_values", "health")

    def proof(self, context: FixContext, after: str) -> bool:
        """
            Same concatenated literal values, and the fixed file is healthy.

            Parameters
            ----------
            context : FixContext
                File (text before the fix), diagnostic and check parameters.
            after : str
                Text of the file with the edits of the fix applied.

            Returns
            ----------
            bool
                True when the proof holds.
        """
        return same_concatenated_literals(context.source.text, after) and healthy(context, after)

    def propose(self, context: FixContext) -> tuple[Edit, ...]:
        """
            Compute the edits (see class description).

            Parameters
            ----------
            context : FixContext
                File, diagnostic and check parameters.

            Returns
            ----------
            tuple[Edit, ...]
                The edits.
        """
        unit: CUnit | None = context.unit
        location = context.diagnostic.location
        literal: Node | None = node_at(unit, location.line, location.column, NodeKind.STRING_LITERAL) if unit is not None else None
        if unit is None or literal is None or literal.first is None or literal.last is None or literal.first.in_directive or unit.in_error(literal.first.offset):
            return ()
        pieces: list[Token] | None = literal_pieces(unit, literal.first, literal.last)
        if pieces is None:
            return ()
        joined: str = joined_literal(pieces)
        values: list[int | str] = [value for piece in pieces for value in (literal_values(piece.text) or ("", ()))[1]]
        decoded: tuple[str, tuple[int | str, ...]] | None = literal_values(joined)
        if decoded is None or list(decoded[1]) != values:
            return ()
        return (Edit(pieces[0].offset, pieces[-1].end_offset, joined),)


class SplitAsmTemplate(Fixer):
    """
        CLINUX-G5 `one_instruction_per_string` (plan 28, V-42): write the template of an inline assembly statement with
        one instruction per string and line, every string but the last ending with `\\n\\t`, the strings after the
        first aligned under it. The instructions are the parts of the concatenated template between `\\n` escapes
        (the blanks after a `\\n` dropped). Left alone: a template with `;` (an instruction separator or a comment
        on some targets), a comment, a splice, a directive or a macro between its pieces, a prefix, an escape that the
        next piece would extend, a piece other than the last that does not end with `\\n` (`"nop" "nop"` glues two
        instructions: which one was meant is a human choice), a template that ends with `\\n` or holds an empty
        instruction, a tab between the indentation and the first string of its line (no column to align on), an
        unparsed region. Only the first offending string of a template proposes the fix. Proof: the concatenated value
        is unchanged once the blanks after each newline are ignored (`same_concatenated_literals` with the assembly
        layout), and no new parse error (`health`).
        (Fixer)
    """

    kind = "split_asm_template"
    languages = ("c",)
    description = "write one instruction per string"
    proofs = ("same_literal_values", "health")

    def proof(self, context: FixContext, after: str) -> bool:
        """
            Same concatenated template once the blanks after its newlines are ignored, and the fixed file is healthy.

            Parameters
            ----------
            context : FixContext
                File (text before the fix), diagnostic and check parameters.
            after : str
                Text of the file with the edits of the fix applied.

            Returns
            ----------
            bool
                True when the proof holds.
        """
        return same_concatenated_literals(context.source.text, after, asm_layout=True) and healthy(context, after)

    @staticmethod
    def offending(strings: list[Token]) -> list[Token]:
        """
            Strings of a template that CLINUX-G5 `one_instruction_per_string` reports (`AsmTemplate`).

            Parameters
            ----------
            strings : list[Token]
                Strings of the template.

            Returns
            ----------
            list[Token]
                The reported ones, in order.
        """
        found: list[Token] = []
        for position, string in enumerate(strings):
            body: str = string.text[string.text.find('"') + 1:-1]
            last: bool = position == len(strings) - 1
            inner: str = body if last else body.removesuffix(ASM_INSTRUCTION_END)
            shares_line: bool = position > 0 and strings[position - 1].end_line == string.line
            if (not last and not body.endswith(ASM_INSTRUCTION_END)) or "\\n" in inner or shares_line:
                found.append(string)
        return found

    @staticmethod
    def instructions(body: str) -> list[str] | None:
        """
            Instructions of a template body as written (escapes kept), split at its `\\n` escapes, the tabs and spaces
            after each one dropped.

            Parameters
            ----------
            body : str
                Concatenated content of the strings, without quotes.

            Returns
            ----------
            list[str] | None
                The instructions, or None when one is empty or the body ends with `\\n`.
        """
        parts: list[str] = []
        current: list[str] = []
        index: int = 0
        while index < len(body):
            if body[index] != "\\":
                current.append(body[index])
                index += 1
                continue
            escape: str = body[index:index + 2]
            index += 2
            if escape != "\\n":
                current.append(escape)
                continue
            parts.append("".join(current))
            current = []
            while index < len(body) and (body[index] in " \t" or body[index:index + 2] == "\\t"):
                index += 1 if body[index] in " \t" else 2
        parts.append("".join(current))
        if any(not part.strip() for part in parts):
            return None
        return parts

    def propose(self, context: FixContext) -> tuple[Edit, ...]:
        """
            Compute the edits (see class description).

            Parameters
            ----------
            context : FixContext
                File, diagnostic and check parameters.

            Returns
            ----------
            tuple[Edit, ...]
                The edits.
        """
        unit: CUnit | None = context.unit
        location = context.diagnostic.location
        token: Token | None = token_at(unit, location.line, location.column) if unit is not None else None
        if unit is None or token is None:
            return ()
        strings: list[Token] | None = next((strings for strings in asm_templates(unit) if token in strings), None)
        if strings is None or self.offending(strings)[:1] != [token] or unit.in_error(token.offset):
            return ()
        pieces: list[Token] | None = literal_pieces(unit, strings[0], strings[-1]) if len(strings) > 1 else ([strings[0]] if LITERAL_START.match(strings[0].text) and "\n" not in strings[0].text else None)
        if pieces is None or pieces != strings or LITERAL_START.match(pieces[0].text).group(0) != '"':  # type: ignore[union-attr]
            return ()
        joined: str = joined_literal(pieces) if len(pieces) > 1 else pieces[0].text
        values: list[int | str] = [value for piece in pieces for value in (literal_values(piece.text) or ("", ()))[1]]
        decoded: tuple[str, tuple[int | str, ...]] | None = literal_values(joined)
        parts: list[str] | None = self.instructions(joined[1:-1])
        if decoded is None or list(decoded[1]) != values or parts is None or ";" in joined:
            return ()
        if any(ASM_LINE_END.search(piece.text[1:-1]) is None for piece in pieces[:-1]):
            return ()
        line: Line = context.source.line(pieces[0].line)
        before: str = line.text[:pieces[0].column - 1]
        indent: str = leading_whitespace(line)
        if "\t" in before[len(indent):]:
            return ()
        align: str = indent + " " * (len(before) - len(indent))
        separator: str = ASM_INSTRUCTION_END + '"' + context.eol + align + '"'
        return (Edit(pieces[0].offset, pieces[-1].end_offset, '"' + separator.join(parts) + '"'),)
