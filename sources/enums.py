from enum import Enum, IntEnum, StrEnum, auto


class ExitCode(IntEnum):
    """
        Process exit codes returned by JCCS (see devs/plans/02-cli-specification.md, section 8).
        (IntEnum)

        Attributes
        ----------
        OK : int
            Run completed and nothing blocking was found.
        INTERNAL : int
            Unexpected internal failure (bug in JCCS or in a flag/rule definition).
        USAGE : int
            Invalid command line (unknown flag, bad value, conflicting flags...).
        CONFIG : int
            Invalid configuration or rule file content.
        ENVIRONMENT : int
            Environment problem (filesystem, git, network, missing dependency).
        TIMEOUT : int
            The run exceeded its time budget.
        UPDATE_AVAILABLE : int
            `update --check` found a newer version.
        FINDINGS : int
            Coding style violations were found (Epitech convention).
        INTERRUPTED : int
            The run was interrupted by the user (SIGINT).
    """

    # Run completed and nothing blocking was found.
    OK = 0
    # Unexpected internal failure.
    INTERNAL = 1
    # Invalid command line.
    USAGE = 2
    # Invalid configuration or rule file content.
    CONFIG = 3
    # Environment problem (filesystem, git, network, dependency).
    ENVIRONMENT = 4
    # Time budget exceeded.
    TIMEOUT = 5
    # `update --check`: a newer version is available (range 10-19: command-specific informational statuses).
    UPDATE_AVAILABLE = 10
    # Coding style violations found (Epitech convention).
    FINDINGS = 84
    # Interrupted by the user (128 + SIGINT).
    INTERRUPTED = 130


class RepeatPolicy(Enum):
    """
        Behaviour of a flag when it appears more than once on the command line.
        (Enum)

        Attributes
        ----------
        FORBID : RepeatPolicy
            A second occurrence is a usage error.
        LAST_WINS : RepeatPolicy
            Each occurrence replaces the previous value.
        ACCUMULATE : RepeatPolicy
            Values of every occurrence are collected into one tuple (not allowed for switches).
    """

    # A second occurrence is a usage error.
    FORBID = auto()
    # Each occurrence replaces the previous value.
    LAST_WINS = auto()
    # Values of every occurrence are collected into one tuple.
    ACCUMULATE = auto()


class OutputFormat(StrEnum):
    """
        Report formats available for `check --format`.
        (StrEnum)

        Attributes
        ----------
        TEXT : str
            Human-readable terminal output.
        JSON : str
            JSON report (contract v1, plan 08).
        JUNIT : str
            JUnit XML report.
        SARIF : str
            SARIF 2.1.0 report.
        GITHUB : str
            GitHub Actions workflow annotations.
        CODECLIMATE : str
            Code Climate JSON read by GitLab Code Quality (plan 32, TEAM-03).
        CHECKSTYLE : str
            Checkstyle XML read by Jenkins Warnings NG and other CI tools (plan 32, TEAM-03).
        JSONL : str
            JSON Lines: the run, one line per diagnostic, the summary (plan 36, POLISH-16).
        MARKDOWN : str
            Markdown summary and table of findings, for a pull request comment or a job summary (plan 36, POLISH-16).
    """

    # Human-readable terminal output.
    TEXT = "text"
    # JSON report.
    JSON = "json"
    # JUnit XML report.
    JUNIT = "junit"
    # SARIF 2.1.0 report.
    SARIF = "sarif"
    # GitHub Actions workflow annotations.
    GITHUB = "github"
    # Code Climate JSON of GitLab Code Quality.
    CODECLIMATE = "codeclimate"
    # Checkstyle XML.
    CHECKSTYLE = "checkstyle"
    # JSON Lines.
    JSONL = "jsonl"
    # Markdown summary and table.
    MARKDOWN = "markdown"


class ReportFormat(StrEnum):
    """
        Formats of the report artifacts written by `check --report [FORMAT:]PATH` (every `--format` value, plus
        the HTML page, plan 08 section 6).
        (StrEnum)

        Attributes
        ----------
        TEXT : str
            Flat text lines.
        JSON : str
            JSON report (contract v1).
        JUNIT : str
            JUnit XML report.
        SARIF : str
            SARIF 2.1.0 report.
        GITHUB : str
            GitHub Actions workflow annotations.
        HTML : str
            Self-contained HTML page.
        CODECLIMATE : str
            Code Climate JSON read by GitLab Code Quality.
        CHECKSTYLE : str
            Checkstyle XML.
        JSONL : str
            JSON Lines.
        MARKDOWN : str
            Markdown summary and table of findings.
        REVIEW : str
            Fix suggestions inside the changed lines, for a pull request review (`--report` only, plan 36).
    """

    # Flat text lines.
    TEXT = "text"
    # JSON report.
    JSON = "json"
    # JUnit XML report.
    JUNIT = "junit"
    # SARIF 2.1.0 report.
    SARIF = "sarif"
    # GitHub Actions workflow annotations.
    GITHUB = "github"
    # Self-contained HTML page.
    HTML = "html"
    # Code Climate JSON of GitLab Code Quality.
    CODECLIMATE = "codeclimate"
    # Checkstyle XML.
    CHECKSTYLE = "checkstyle"
    # JSON Lines.
    JSONL = "jsonl"
    # Markdown summary and table.
    MARKDOWN = "markdown"
    # Fix suggestions of a pull request review (needs --changed-lines).
    REVIEW = "review"


class SelfTestFormat(StrEnum):
    """
        Report formats available for `test --format`.
        (StrEnum)

        Attributes
        ----------
        TEXT : str
            Human-readable terminal output.
        JSON : str
            JSON report.
        JUNIT : str
            JUnit XML report.
    """

    # Human-readable terminal output.
    TEXT = "text"
    # JSON report.
    JSON = "json"
    # JUnit XML report.
    JUNIT = "junit"


class Shell(StrEnum):
    """
        Shells supported by `--completion`.
        (StrEnum)

        Attributes
        ----------
        BASH : str
            GNU Bash.
        ZSH : str
            Z shell.
        FISH : str
            Fish shell.
    """

    # GNU Bash.
    BASH = "bash"
    # Z shell.
    ZSH = "zsh"
    # Fish shell.
    FISH = "fish"


class SeverityLevel(StrEnum):
    """
        Diagnostic severity levels, from least to most severe (plan 03, section 4).
        (StrEnum)

        Attributes
        ----------
        INFO : str
            Advisory, never fails by default.
        MINOR : str
            Style deviation.
        MAJOR : str
            Clear violation of a mandatory rule.
        FATAL : str
            Hard constraint, or the code cannot be meaningfully checked.
    """

    # Advisory, never fails by default.
    INFO = "info"
    # Style deviation.
    MINOR = "minor"
    # Clear violation of a mandatory rule.
    MAJOR = "major"
    # Hard constraint, or the code cannot be meaningfully checked.
    FATAL = "fatal"


class UpdateChannel(StrEnum):
    """
        Release channels available for `update --channel`.
        (StrEnum)

        Attributes
        ----------
        STABLE : str
            Stable releases only.
        BETA : str
            Pre-releases included.
    """

    # Stable releases only.
    STABLE = "stable"
    # Pre-releases included.
    BETA = "beta"


class FileKind(StrEnum):
    """
        Kind of a project file, used by `applies_to` and `where.file_kind` (plan 03, section 6.2).
        (StrEnum)

        Attributes
        ----------
        C : str
            C source file (`.c`).
        H : str
            C header file (`.h`).
        MAKE : str
            Makefile (`Makefile`, `makefile`, `GNUmakefile`, `*.mk`).
        OTHER : str
            Any other file of the repository.
    """

    # C source file.
    C = "c"
    # C header file.
    H = "h"
    # Makefile.
    MAKE = "make"
    # Any other file of the repository.
    OTHER = "other"


class Layer(IntEnum):
    """
        Analysis layers, ordered from the cheapest to the most expensive (plan 03, section 7.1).
        (IntEnum)

        Attributes
        ----------
        REPOSITORY : int
            File list, names and raw content.
        TEXT : int
            Decoded text and physical lines.
        TOKENS : int
            Lossless token stream and preprocessor directives.
        SYNTAX : int
            Syntax tree of each C/H file.
        PROJECT : int
            Cross-file facts (symbols, calls, typedefs, include graph).
    """

    # File list, names and raw content.
    REPOSITORY = 0
    # Decoded text and physical lines.
    TEXT = 1
    # Lossless token stream and preprocessor directives.
    TOKENS = 2
    # Syntax tree of each C/H file.
    SYNTAX = 3
    # Cross-file facts.
    PROJECT = 4


class TokenKind(StrEnum):
    """
        Kinds of the tokens produced by the lexer (plan 04, section 8).
        (StrEnum)

        Attributes
        ----------
        IDENTIFIER : str
            Identifier (including names that are not C keywords, such as `asm`).
        KEYWORD : str
            C keyword.
        NUMBER : str
            Preprocessing number.
        STRING : str
            String literal, with its optional encoding prefix.
        CHAR : str
            Character constant, with its optional encoding prefix.
        PUNCTUATOR : str
            Operator or punctuator.
        WHITESPACE : str
            Spaces, tabs, form feeds and vertical tabs.
        NEWLINE : str
            End of a physical line (`\\n`, `\\r\\n` or `\\r`).
        COMMENT : str
            Line or block comment.
        DIRECTIVE : str
            `#` followed by the directive name, e.g. `#include`.
        HEADER_NAME : str
            `<...>` operand of an `#include` directive.
        LINE_SPLICE : str
            Backslash immediately followed by a newline.
        UNKNOWN : str
            Character that starts no valid token.
    """

    # Identifier.
    IDENTIFIER = "identifier"
    # C keyword.
    KEYWORD = "keyword"
    # Preprocessing number.
    NUMBER = "number"
    # String literal.
    STRING = "string"
    # Character constant.
    CHAR = "char"
    # Operator or punctuator.
    PUNCTUATOR = "punctuator"
    # Spaces, tabs, form feeds and vertical tabs.
    WHITESPACE = "whitespace"
    # End of a physical line.
    NEWLINE = "newline"
    # Line or block comment.
    COMMENT = "comment"
    # `#` followed by the directive name.
    DIRECTIVE = "directive"
    # `<...>` operand of an `#include` directive.
    HEADER_NAME = "header_name"
    # Backslash immediately followed by a newline.
    LINE_SPLICE = "line_splice"
    # Character that starts no valid token.
    UNKNOWN = "unknown"


class NodeKind(StrEnum):
    """
        Kinds of the syntax tree nodes built by the parser. Their values are the names used in rule files
        (`target`, `where.node`, `count:<node>`).
        (StrEnum)

        Attributes
        ----------
        TRANSLATION_UNIT : str
            Root node of a file.
        FUNCTION_DEFINITION : str
            Function with a body.
        DECLARATION : str
            Declaration of variables or function prototypes.
        TYPE_DEFINITION : str
            `typedef` declaration.
        DECLARATOR : str
            Declarator of a variable, a field or a type name.
        FUNCTION_DECLARATOR : str
            Declarator with a parameter list.
        INIT_DECLARATOR : str
            Declarator followed by `=` and an initialiser.
        PARAMETER_LIST : str
            Parenthesised parameters of a function declarator.
        PARAMETER : str
            One parameter of a function declarator.
        STRUCT_SPECIFIER : str
            `struct` type, with or without a body.
        UNION_SPECIFIER : str
            `union` type, with or without a body.
        ENUM_SPECIFIER : str
            `enum` type, with or without a body.
        FIELD_DECLARATION : str
            Declaration inside a struct or union body.
        ENUMERATOR : str
            Member of an enum body.
        TYPE_NAME : str
            Abstract type in a cast, `sizeof` or compound literal.
        COMPOUND_STATEMENT : str
            Block between braces.
        IF_STATEMENT : str
            `if` statement (an `else if` is an `if_statement` nested in the `else` branch).
        FOR_STATEMENT : str
            `for` loop.
        WHILE_STATEMENT : str
            `while` loop.
        DO_STATEMENT : str
            `do ... while` loop.
        SWITCH_STATEMENT : str
            `switch` statement.
        CASE_STATEMENT : str
            `case` or `default` label with its statement.
        LABELED_STATEMENT : str
            `label:` with its statement.
        RETURN_STATEMENT : str
            `return` statement.
        BREAK_STATEMENT : str
            `break` statement.
        CONTINUE_STATEMENT : str
            `continue` statement.
        GOTO_STATEMENT : str
            `goto` statement.
        EXPRESSION_STATEMENT : str
            Expression followed by `;` (or a lone `;`).
        CONDITION : str
            Wrapper of the controlling expression of `if`, `while`, `do`, `switch` and of the `for` condition.
        FOR_INIT : str
            Wrapper of the first part of a `for` header.
        FOR_UPDATE : str
            Wrapper of the third part of a `for` header.
        ASSIGNMENT_EXPRESSION : str
            `=` or compound assignment.
        CONDITIONAL_EXPRESSION : str
            Ternary `a ? b : c`.
        LOGICAL_EXPRESSION : str
            `&&` or `||`.
        BINARY_EXPRESSION : str
            Any other binary operator.
        UNARY_EXPRESSION : str
            Prefix `! ~ - + & *`.
        UPDATE_EXPRESSION : str
            Prefix or postfix `++` / `--`.
        CAST_EXPRESSION : str
            `(type) value`.
        SIZEOF_EXPRESSION : str
            `sizeof` or `_Alignof` expression.
        CALL_EXPRESSION : str
            Function call.
        SUBSCRIPT_EXPRESSION : str
            `a[i]`.
        MEMBER_EXPRESSION : str
            `a.b` or `a->b`.
        COMMA_EXPRESSION : str
            Comma operator.
        PARENTHESIZED_EXPRESSION : str
            Expression between parentheses.
        COMPOUND_LITERAL : str
            `(type){...}`.
        INITIALIZER_LIST : str
            Braced initialiser.
        IDENTIFIER : str
            Name used in an expression.
        NUMBER_LITERAL : str
            Number constant.
        STRING_LITERAL : str
            One or several adjacent string literals.
        CHAR_LITERAL : str
            Character constant.
        ERROR : str
            Region the parser could not understand (skipped by syntax checks).
    """

    # Root node of a file.
    TRANSLATION_UNIT = "translation_unit"
    # Function with a body.
    FUNCTION_DEFINITION = "function_definition"
    # Declaration of variables or function prototypes.
    DECLARATION = "declaration"
    # `typedef` declaration.
    TYPE_DEFINITION = "type_definition"
    # Declarator of a variable, a field or a type name.
    DECLARATOR = "declarator"
    # Declarator with a parameter list.
    FUNCTION_DECLARATOR = "function_declarator"
    # Declarator followed by an initialiser.
    INIT_DECLARATOR = "init_declarator"
    # Parenthesised parameters of a function declarator.
    PARAMETER_LIST = "parameter_list"
    # One parameter of a function declarator.
    PARAMETER = "parameter"
    # `struct` type.
    STRUCT_SPECIFIER = "struct_specifier"
    # `union` type.
    UNION_SPECIFIER = "union_specifier"
    # `enum` type.
    ENUM_SPECIFIER = "enum_specifier"
    # Declaration inside a struct or union body.
    FIELD_DECLARATION = "field_declaration"
    # Member of an enum body.
    ENUMERATOR = "enumerator"
    # Abstract type in a cast, `sizeof` or compound literal.
    TYPE_NAME = "type_name"
    # Block between braces.
    COMPOUND_STATEMENT = "compound_statement"
    # `if` statement.
    IF_STATEMENT = "if_statement"
    # `for` loop.
    FOR_STATEMENT = "for_statement"
    # `while` loop.
    WHILE_STATEMENT = "while_statement"
    # `do ... while` loop.
    DO_STATEMENT = "do_statement"
    # `switch` statement.
    SWITCH_STATEMENT = "switch_statement"
    # `case` or `default` label with its statement.
    CASE_STATEMENT = "case_statement"
    # `label:` with its statement.
    LABELED_STATEMENT = "labeled_statement"
    # `return` statement.
    RETURN_STATEMENT = "return_statement"
    # `break` statement.
    BREAK_STATEMENT = "break_statement"
    # `continue` statement.
    CONTINUE_STATEMENT = "continue_statement"
    # `goto` statement.
    GOTO_STATEMENT = "goto_statement"
    # Expression followed by `;`.
    EXPRESSION_STATEMENT = "expression_statement"
    # Controlling expression of a control statement.
    CONDITION = "condition"
    # First part of a `for` header.
    FOR_INIT = "for_init"
    # Third part of a `for` header.
    FOR_UPDATE = "for_update"
    # Assignment.
    ASSIGNMENT_EXPRESSION = "assignment_expression"
    # Ternary operator.
    CONDITIONAL_EXPRESSION = "conditional_expression"
    # `&&` or `||`.
    LOGICAL_EXPRESSION = "logical_expression"
    # Any other binary operator.
    BINARY_EXPRESSION = "binary_expression"
    # Prefix unary operator.
    UNARY_EXPRESSION = "unary_expression"
    # `++` / `--`.
    UPDATE_EXPRESSION = "update_expression"
    # Cast.
    CAST_EXPRESSION = "cast_expression"
    # `sizeof` or `_Alignof`.
    SIZEOF_EXPRESSION = "sizeof_expression"
    # Function call.
    CALL_EXPRESSION = "call_expression"
    # `a[i]`.
    SUBSCRIPT_EXPRESSION = "subscript_expression"
    # `a.b` or `a->b`.
    MEMBER_EXPRESSION = "member_expression"
    # Comma operator.
    COMMA_EXPRESSION = "comma_expression"
    # Expression between parentheses.
    PARENTHESIZED_EXPRESSION = "parenthesized_expression"
    # `(type){...}`.
    COMPOUND_LITERAL = "compound_literal"
    # Braced initialiser.
    INITIALIZER_LIST = "initializer_list"
    # Name used in an expression.
    IDENTIFIER = "identifier"
    # Number constant.
    NUMBER_LITERAL = "number_literal"
    # String literal(s).
    STRING_LITERAL = "string_literal"
    # Character constant.
    CHAR_LITERAL = "char_literal"
    # Region the parser could not understand.
    ERROR = "error"


class CodeContext(StrEnum):
    """
        Contexts a token or a node can be in, used by `where.context` / `where.not_context` (plan 03, section 6.2).
        (StrEnum)

        Attributes
        ----------
        FILE_SCOPE : str
            Outside any function body.
        FUNCTION_BODY : str
            Inside the braces of a function definition.
        FUNCTION_HEADER : str
            Return type, name and parameters of a function definition.
        CONTROL_HEADER : str
            Parenthesised header of `if`, `while`, `do`, `switch` or `for`.
        FOR_HEADER : str
            Parenthesised header of a `for` loop.
        CONDITION : str
            Controlling expression of a control statement.
        PREPROCESSOR : str
            Line of a preprocessor directive (including continuation lines).
        MACRO_BODY : str
            Replacement list of a `#define`.
        COMMENT : str
            Inside a comment.
        STRING : str
            Inside a string or character literal.
    """

    # Outside any function body.
    FILE_SCOPE = "file_scope"
    # Inside the braces of a function definition.
    FUNCTION_BODY = "function_body"
    # Return type, name and parameters of a function definition.
    FUNCTION_HEADER = "function_header"
    # Parenthesised header of a control statement.
    CONTROL_HEADER = "control_header"
    # Parenthesised header of a `for` loop.
    FOR_HEADER = "for_header"
    # Controlling expression of a control statement.
    CONDITION = "condition"
    # Line of a preprocessor directive.
    PREPROCESSOR = "preprocessor"
    # Replacement list of a `#define`.
    MACRO_BODY = "macro_body"
    # Inside a comment.
    COMMENT = "comment"
    # Inside a string or character literal.
    STRING = "string"


class StorageFilter(StrEnum):
    """
        Values accepted by `where.storage` (plan 03, section 6.2).
        (StrEnum)

        Attributes
        ----------
        STATIC : str
            Declared `static`.
        EXTERN : str
            Declared `extern`.
        NONE : str
            No storage class specifier.
        NOT_STATIC : str
            Anything but `static`.
    """

    # Declared `static`.
    STATIC = "static"
    # Declared `extern`.
    EXTERN = "extern"
    # No storage class specifier.
    NONE = "none"
    # Anything but `static`.
    NOT_STATIC = "not static"


class Detection(StrEnum):
    """
        How reliable a check is (plan 03, section 3.4, RULE-13).
        (StrEnum)

        Attributes
        ----------
        AUTOMATIC : str
            Decidable from the source; normal diagnostic.
        HEURISTIC : str
            Approximation; diagnostic flagged `review`, counts only with strict heuristics.
        MANUAL : str
            Not decidable; review item that never counts toward failure.
    """

    # Decidable from the source.
    AUTOMATIC = "automatic"
    # Approximation of a semantic rule.
    HEURISTIC = "heuristic"
    # Not decidable.
    MANUAL = "manual"


class RuleStatus(StrEnum):
    """
        Lifecycle status of a rule (plan 03, section 13).
        (StrEnum)

        Attributes
        ----------
        PREVIEW : str
            New rule, active only when explicitly selected.
        STABLE : str
            Rule active by default.
        DEPRECATED : str
            Rule kept for compatibility, active by default.
    """

    # New rule, active only when explicitly selected.
    PREVIEW = "preview"
    # Rule active by default.
    STABLE = "stable"
    # Rule kept for compatibility.
    DEPRECATED = "deprecated"


class ReportMode(StrEnum):
    """
        Granularity of the findings of a check (plan 03, RULE-17).
        (StrEnum)

        Attributes
        ----------
        EACH : str
            Every finding is reported.
        ONCE_PER_LINE : str
            At most one finding per line.
        ONCE_PER_NODE : str
            At most one finding per syntax node.
        ONCE_PER_FILE : str
            At most one finding per file.
    """

    # Every finding is reported.
    EACH = "each"
    # At most one finding per line.
    ONCE_PER_LINE = "once_per_line"
    # At most one finding per syntax node.
    ONCE_PER_NODE = "once_per_node"
    # At most one finding per file.
    ONCE_PER_FILE = "once_per_file"


class FixApplicability(StrEnum):
    """
        Whether a check offers an automatic fix (plan 07).
        (StrEnum)

        Attributes
        ----------
        NONE : str
            No fix.
        SAFE : str
            Fix that never changes the behaviour of the program.
        UNSAFE : str
            Fix that needs a human review.
    """

    # No fix.
    NONE = "none"
    # Fix that never changes the behaviour of the program.
    SAFE = "safe"
    # Fix that needs a human review.
    UNSAFE = "unsafe"


class BananaSupport(StrEnum):
    """
        How much of an Epitech rule the official checker (Banana) verifies.
        (StrEnum)

        Attributes
        ----------
        FULL : str
            Fully checked.
        PARTIAL : str
            Partially checked.
        NONE : str
            Left to human review.
    """

    # Fully checked.
    FULL = "full"
    # Partially checked.
    PARTIAL = "partial"
    # Left to human review.
    NONE = "none"


class ArgumentType(StrEnum):
    """
        Types of rule arguments, check parameters and project config values (plan 03, section 5.4).
        (StrEnum)

        Attributes
        ----------
        INT : str
            Integer, with optional `min` / `max`.
        FLOAT : str
            Real number, with optional `min` / `max`.
        BOOL : str
            `true` or `false`.
        STR : str
            Free text.
        ENUM : str
            One of `choices`.
        REGEX : str
            Regular expression, compiled at load.
        LIST : str
            Comma-separated or one item per line; items typed by `item_type`.
        GLOB : str
            Path pattern.
        PATH : str
            Path relative to the defining file.
        TEMPLATE : str
            `|` lines with `{placeholder}` markers.
        WORD_SET : str
            Inline word list, or `file:<relative path>`.
    """

    # Integer.
    INT = "int"
    # Real number.
    FLOAT = "float"
    # `true` or `false`.
    BOOL = "bool"
    # Free text.
    STR = "str"
    # One of `choices`.
    ENUM = "enum"
    # Regular expression.
    REGEX = "regex"
    # List of typed items.
    LIST = "list"
    # Path pattern.
    GLOB = "glob"
    # Path relative to the defining file.
    PATH = "path"
    # Text template with placeholders.
    TEMPLATE = "template"
    # Set of words.
    WORD_SET = "word_set"


class ExampleKind(StrEnum):
    """
        Kinds of rule examples (plan 03, section 5.5).
        (StrEnum)

        Attributes
        ----------
        GOOD : str
            Must produce no diagnostic (review items only).
        BAD : str
            Must produce exactly the `expect` list.
    """

    # Must produce no diagnostic.
    GOOD = "good"
    # Must produce exactly the `expect` list.
    BAD = "bad"


class PromptShell(StrEnum):
    """
        Shells and prompt frameworks `jccs prompt --shell` writes a snippet for (plan 14, section 5).
        (StrEnum)

        Attributes
        ----------
        BASH : str
            GNU Bash (`PROMPT_COMMAND` hook).
        ZSH : str
            Z shell (`precmd_functions` hook).
        FISH : str
            Fish shell (`fish_prompt` event handler).
        P10K : str
            Powerlevel10k theme of zsh (custom segment).
    """

    # GNU Bash.
    BASH = "bash"
    # Z shell.
    ZSH = "zsh"
    # Fish shell.
    FISH = "fish"
    # Powerlevel10k.
    P10K = "p10k"


class PromptSymbols(StrEnum):
    """
        Symbol sets of the prompt segment (plan 14, section 5.2).
        (StrEnum)

        Attributes
        ----------
        ASCII : str
            Plain ASCII characters.
        UNICODE : str
            Unicode check and cross marks.
        NERD : str
            Nerd Font icons.
    """

    # Plain ASCII.
    ASCII = "ascii"
    # Unicode marks.
    UNICODE = "unicode"
    # Nerd Font icons.
    NERD = "nerd"


class RunState(StrEnum):
    """
        Result of the last `jccs check` of a project, as written in `.JCCS/status` (plan 14, section 5.1).
        (StrEnum)

        Attributes
        ----------
        PASS : str
            Outcome 0.
        FAIL : str
            Outcome 84 (findings over the limit).
        ERROR : str
            The run ended with exit 1, 3 or 4.
    """

    # Passed.
    PASS = "pass"
    # Failed on findings.
    FAIL = "fail"
    # Ended with an error.
    ERROR = "error"


class WatchKey(StrEnum):
    """
        What a line typed on the terminal of `jccs watch` asks for (plan 14, section 2.8; WATCH-16).
        (StrEnum)

        Attributes
        ----------
        NONE : str
            Nothing (no line, or an unknown one).
        QUIT : str
            Stop watching (`q`, `quit`).
        RERUN : str
            Run again now, without a change (`r`, `run`).
    """

    # No request.
    NONE = "none"
    # Stop watching.
    QUIT = "quit"
    # Run again now.
    RERUN = "rerun"


class RunScope(StrEnum):
    """
        Part of the project a run analysed (plan 13, section 4.2).
        (StrEnum)

        Attributes
        ----------
        FULL : str
            Every file of the project, every active rule.
        PARTIAL : str
            A selection: paths, --changed-only, --stdin-filelist, --only or --include.
    """

    # Whole project.
    FULL = "full"
    # A selection.
    PARTIAL = "partial"


class HistoryMetric(StrEnum):
    """
        Value drawn by `jccs history --graph` (plan 13, section 9.2).
        (StrEnum)

        Attributes
        ----------
        COUNTED : str
            Findings that count toward failure.
        SCORE : str
            Score from 0 to 100.
        SEVERITY : str
            Diagnostics of each severity, one row per severity.
    """

    # Counted findings.
    COUNTED = "counted"
    # Score.
    SCORE = "score"
    # One row per severity.
    SEVERITY = "severity"


class ExplanationKind(StrEnum):
    """
        What `jccs explain` explains (plan 15, section 4).
        (StrEnum)

        Attributes
        ----------
        RULE : str
            A rule of the catalog.
        INTERNAL : str
            An internal `jccs/` diagnostic code.
    """

    # A rule of the catalog.
    RULE = "rule"
    # An internal `jccs/` diagnostic code.
    INTERNAL = "internal"


class MatchKind(StrEnum):
    """
        Resolution step that matched a `jccs explain` identifier (plan 15, section 3.2).
        (StrEnum)

        Attributes
        ----------
        INTERNAL : str
            An internal `jccs/` code.
        CHECK_SELECTOR : str
            `<rule>:<check>`.
        EPITECH_CODE : str
            An Epitech code (`C-F4`).
        RULE_CODE : str
            The code of a rule of another set (`CLINUX-F1`).
        RULE_ID : str
            A qualified rule ID (`jccs:epitech/functions/number_of_lines`).
        ALIAS : str
            An alias of a rule.
        CUSTOM_CODE : str
            The `code` of a custom rule.
        ADDON_ERROR : str
            The code of an error defined by an addon (`sample:E0001`).
    """

    # An internal `jccs/` code.
    INTERNAL = "internal"
    # `<rule>:<check>`.
    CHECK_SELECTOR = "check_selector"
    # An Epitech code (`C-F4`).
    EPITECH_CODE = "epitech_code"
    # The code of a rule of another set (`CLINUX-F1`).
    RULE_CODE = "rule_code"
    # A qualified rule ID (`jccs:epitech/functions/number_of_lines`).
    RULE_ID = "rule_id"
    # An alias of a rule.
    ALIAS = "alias"
    # The `code` of a custom rule.
    CUSTOM_CODE = "custom_code"
    # The code of an error defined by an addon.
    ADDON_ERROR = "addon_error"


class ExampleMode(StrEnum):
    """
        Examples `jccs explain` shows (plan 15, section 6.6).
        (StrEnum)

        Attributes
        ----------
        FIRST : str
            The first bad example, then the first good one, truncated in text.
        ALL : str
            Every example, untruncated (`--examples`).
        NONE : str
            No example (`--no-examples`).
    """

    # The first bad example, then the first good one, truncated in text.
    FIRST = "first"
    # Every example, untruncated (`--examples`).
    ALL = "all"
    # No example (`--no-examples`).
    NONE = "none"


class StatsSection(StrEnum):
    """
        Sections of `jccs stats` that `--by` selects (plan 13, section 8.1), in display order.
        (StrEnum)

        Attributes
        ----------
        RULE : str
            Top rules.
        FILE : str
            Top files.
        CATEGORY : str
            Rule categories.
        RULESET : str
            Qualified sets of the rules (plan 22, section 7).
        LANGUAGE : str
            Languages of the rules (plan 18, section 11.6).
        DIRECTORY : str
            First path component.
        SEVERITY : str
            fatal, major, minor, info.
    """

    # Top rules.
    RULE = "rule"
    # Top files.
    FILE = "file"
    # Rule categories.
    CATEGORY = "category"
    # Qualified sets of the rules (plan 22, section 7).
    RULESET = "ruleset"
    # Languages of the rules (plan 18, section 11.6).
    LANGUAGE = "language"
    # First path component.
    DIRECTORY = "directory"
    # fatal, major, minor, info.
    SEVERITY = "severity"


class DoctorGroup(StrEnum):
    """
        Groups of `jccs doctor` checks, in run order (plan 16, section 4.3).
        (StrEnum)

        Attributes
        ----------
        INSTALL : str
            The JCCS installation.
        ENVIRONMENT : str
            Environment variables JCCS reads: HOME, the global directory, the locale, addon settings, TERM (plan 29).
        SHELL : str
            Completion and prompt files.
        PROJECT : str
            The project of the current directory.
        GLOBAL : str
            The global directory.
        INTEGRATIONS : str
            External tools.
        ADDONS : str
            The installed addons and the addons the project enables (plan 18, section 11.4).
    """

    # The JCCS installation.
    INSTALL = "install"
    # Environment variables JCCS reads.
    ENVIRONMENT = "environment"
    # Completion and prompt files.
    SHELL = "shell"
    # The project of the current directory.
    PROJECT = "project"
    # The global directory.
    GLOBAL = "global"
    # External tools.
    INTEGRATIONS = "integrations"
    # The installed addons and the addons the project enables.
    ADDONS = "addons"


class DoctorStatus(StrEnum):
    """
        Result of one `jccs doctor` check (plan 16, section 4.2).
        (StrEnum)

        Attributes
        ----------
        OK : str
            Nothing to do.
        WARNING : str
            Worth a look; never changes the exit code.
        ERROR : str
            Broken; exit code 4.
        SKIPPED : str
            Does not apply here.
    """

    # Nothing to do.
    OK = "ok"
    # Worth a look; never changes the exit code.
    WARNING = "warning"
    # Broken; exit code 4.
    ERROR = "error"
    # Does not apply here.
    SKIPPED = "skipped"


class PresetSource(StrEnum):
    """
        Where a preset of `jccs init --preset` was found (plan 16, section 2.4).
        (StrEnum)

        Attributes
        ----------
        BUILTIN : str
            Shipped with JCCS (`sources/configs/presets/`).
        GLOBAL : str
            Written by the user in `~/.JCCS-global/presets/`.
        FILE : str
            Named by its path on the command line.
        ADDON : str
            Shipped by an installed addon, named `<addon>:<preset>` (plan 18, section 7.5).
    """

    # Shipped with JCCS.
    BUILTIN = "built-in"
    # Written by the user in the global directory.
    GLOBAL = "global"
    # Named by its path.
    FILE = "file"
    # Shipped by an installed addon.
    ADDON = "addon"


class HookKind(StrEnum):
    """
        Git hook installed by `jccs init --hooks` (plan 16, sections 3.5 and 3.6).
        (StrEnum)

        Attributes
        ----------
        NONE : str
            No hook.
        GIT : str
            A `pre-commit` script in the git hooks directory.
        PRE_COMMIT : str
            A `jccs-check` entry in `.pre-commit-config.yaml`.
    """

    # No hook.
    NONE = "none"
    # A git pre-commit script.
    GIT = "git"
    # A pre-commit framework entry.
    PRE_COMMIT = "pre-commit"


class InitAction(StrEnum):
    """
        Kind of one action of `jccs init` (plan 16, section 3.3).
        (StrEnum)

        Attributes
        ----------
        CREATE : str
            New file or directory.
        BACKUP : str
            Copy of an existing file before it is replaced.
        REPLACE : str
            Write over an existing file.
        APPEND : str
            Lines added at the end of an existing file.
        INSERT : str
            Block added inside an existing file.
        KEEP : str
            Already as wanted, nothing to do.
        PRINT : str
            Instructions only, for the user to follow.
    """

    # New file or directory.
    CREATE = "create"
    # Copy of an existing file before it is replaced.
    BACKUP = "backup"
    # Write over an existing file.
    REPLACE = "replace"
    # Lines added at the end of an existing file.
    APPEND = "append"
    # Block added inside an existing file.
    INSERT = "insert"
    # Already as wanted.
    KEEP = "keep"
    # Instructions only.
    PRINT = "print"


class NotifyOn(StrEnum):
    """
        When `jccs watch --notify` sends a desktop notification (plan 14, section 3.3).
        (StrEnum)

        Attributes
        ----------
        CHANGE : str
            When the counted findings or the verdict change.
        NEW : str
            When new counted findings appear.
        ALWAYS : str
            After every run.
    """

    # When the counted findings or the verdict change.
    CHANGE = "change"
    # When new counted findings appear.
    NEW = "new"
    # After every run.
    ALWAYS = "always"


class GroupBy(StrEnum):
    """
        Blocks of the text report (`--group-by`, `[jccs] group_by`; plan 08, section 4.4).
        (StrEnum)

        Attributes
        ----------
        FILE : str
            One block per file (the 2.1.0 layout).
        RULE : str
            One block per rule.
        SEVERITY : str
            One block per severity, fatal first.
    """

    # One block per file.
    FILE = "file"
    # One block per rule.
    RULE = "rule"
    # One block per severity.
    SEVERITY = "severity"


class UiScreen(StrEnum):
    """
        Tabs `jccs ui --screen` can open first (plan 17 section 2, ui/01 UIN-13).
        (StrEnum)

        Attributes
        ----------
        PROJECTS : str
            Registry of projects (tab 0).
        OVERVIEW : str
            Verdict, score and top lists (tab 1).
        FINDINGS : str
            Table of diagnostics (tab 2).
        RULES : str
            Rule catalogue and explanations (tab 3).
        INSIGHTS : str
            History, stats and score (tab 4).
        HISTORY : str
            Alias of INSIGHTS, kept from plan 17.
        FIXES : str
            Fix session and journals (tab 5).
        LIVE : str
            Live mode (tab 6).
        PROJECT : str
            Configuration, init, presets, maintenance, paths (tab 7).
        SYSTEM : str
            Doctor, update, self-test, info, shell, logs (tab 8).
    """

    # Registry of projects.
    PROJECTS = "projects"
    # Verdict, score and top lists.
    OVERVIEW = "overview"
    # Table of diagnostics.
    FINDINGS = "findings"
    # Rule catalogue and explanations.
    RULES = "rules"
    # History, stats and score.
    INSIGHTS = "insights"
    # Alias of INSIGHTS.
    HISTORY = "history"
    # Fix session and journals.
    FIXES = "fixes"
    # Live mode.
    LIVE = "live"
    # Configuration and setup of the project.
    PROJECT = "project"
    # Installation and environment.
    SYSTEM = "system"


class FixDecision(StrEnum):
    """
        Decision of the user on one fix of a fix session (plan 07 section 12.6, ui/04 UIK-20).
        (StrEnum)

        Attributes
        ----------
        PENDING : str
            Not decided; not written.
        ACCEPTED : str
            Written when the session is applied.
        SKIPPED : str
            Not written, never offered again in a later pass.
    """

    # Not decided.
    PENDING = "pending"
    # Written at apply time.
    ACCEPTED = "accepted"
    # Not written.
    SKIPPED = "skipped"


class FixItemState(StrEnum):
    """
        State of one item of a fix session (ui/04 section 7.1, UIK-20).
        (StrEnum)

        Attributes
        ----------
        PENDING : str
            Not decided; not written.
        ACCEPTED : str
            Accepted and applied with the other accepted fixes of its file.
        SKIPPED : str
            Skipped by the user.
        REJECTED : str
            Refused by the verification, alone or with the accepted fixes of its file, or left out by a conflict.
    """

    # Not decided.
    PENDING = "pending"
    # Accepted.
    ACCEPTED = "accepted"
    # Skipped.
    SKIPPED = "skipped"
    # Refused by verification.
    REJECTED = "rejected"


class CommonNodeKind(StrEnum):
    """
        Node kinds that most languages have (plan 20, section 5.3). A frontend uses them when they apply, so that the
        generic primitives work across languages; `Vocabulary.aliases` maps one onto several kinds of a language.
        (StrEnum)

        Attributes
        ----------
        FILE : str
            Root node of a file.
        FUNCTION_DEFINITION : str
            Function with a body.
        FUNCTION_DECLARATION : str
            Function declared without a body.
        PARAMETER : str
            Parameter of a function.
        BLOCK : str
            Sequence of statements.
        IF : str
            Conditional statement.
        ELSE : str
            Alternative branch of a conditional.
        LOOP : str
            Any loop statement.
        SWITCH : str
            Multi-way branch.
        CASE : str
            Branch of a switch.
        RETURN : str
            Return statement.
        CALL : str
            Function call.
        IDENTIFIER : str
            Name.
        COMMENT : str
            Comment.
        STRING : str
            String literal.
        NUMBER : str
            Number literal.
        CLASS_DEFINITION : str
            Class, structure or record with a body.
        IMPORT : str
            Import or include of another file or module.
        ERROR : str
            Region the parser could not understand.
    """

    # Root node of a file.
    FILE = "file"
    # Function with a body.
    FUNCTION_DEFINITION = "function_definition"
    # Function declared without a body.
    FUNCTION_DECLARATION = "function_declaration"
    # Parameter of a function.
    PARAMETER = "parameter"
    # Sequence of statements.
    BLOCK = "block"
    # Conditional statement.
    IF = "if"
    # Alternative branch.
    ELSE = "else"
    # Any loop statement.
    LOOP = "loop"
    # Multi-way branch.
    SWITCH = "switch"
    # Branch of a switch.
    CASE = "case"
    # Return statement.
    RETURN = "return"
    # Function call.
    CALL = "call"
    # Name.
    IDENTIFIER = "identifier"
    # Comment.
    COMMENT = "comment"
    # String literal.
    STRING = "string"
    # Number literal.
    NUMBER = "number"
    # Class, structure or record with a body.
    CLASS_DEFINITION = "class_definition"
    # Import or include.
    IMPORT = "import"
    # Unparsed region.
    ERROR = "error"


class CommonTokenKind(StrEnum):
    """
        Token kinds that most languages have (plan 20, section 5.3).
        (StrEnum)

        Attributes
        ----------
        IDENTIFIER : str
            Name.
        KEYWORD : str
            Reserved word.
        NUMBER : str
            Number literal.
        STRING : str
            String literal.
        COMMENT : str
            Comment.
        PUNCTUATOR : str
            Bracket, separator or other punctuation.
        OPERATOR : str
            Operator.
        WHITESPACE : str
            Spaces and tabs.
        NEWLINE : str
            End of line.
        UNKNOWN : str
            Character the lexer does not recognise.
    """

    # Name.
    IDENTIFIER = "identifier"
    # Reserved word.
    KEYWORD = "keyword"
    # Number literal.
    NUMBER = "number"
    # String literal.
    STRING = "string"
    # Comment.
    COMMENT = "comment"
    # Punctuation.
    PUNCTUATOR = "punctuator"
    # Operator.
    OPERATOR = "operator"
    # Spaces and tabs.
    WHITESPACE = "whitespace"
    # End of line.
    NEWLINE = "newline"
    # Unrecognised character.
    UNKNOWN = "unknown"


class AddonSource(StrEnum):
    """
        Where an addon was found (plan 18, sections 3.1 and 3.3).
        (StrEnum)

        Attributes
        ----------
        INSTALLED : str
            Entry point of an installed distribution.
        PATH : str
            Source directory of JCCS_ADDON_PATH (development).
    """

    # Installed distribution.
    INSTALLED = "installed"
    # JCCS_ADDON_PATH directory.
    PATH = "path"


class AddonState(StrEnum):
    """
        State of an addon for one project (plan 18, section 6.2).
        (StrEnum)

        Attributes
        ----------
        ENABLED : str
            Listed by `[addons] enable` and loadable.
        REQUIRED : str
            Loaded because an enabled addon requires it.
        AVAILABLE : str
            Installed, not enabled.
        MISSING : str
            Enabled, not installed (or not in the required version range).
        INVALID : str
            Manifest refused.
        DISABLED : str
            `--no-addons`, JCCS_DISABLE_ADDONS or the global `[addons] disable`.
    """

    # Enabled by the project.
    ENABLED = "enabled"
    # Required by an enabled addon.
    REQUIRED = "required"
    # Installed, not enabled.
    AVAILABLE = "available"
    # Enabled, not installed.
    MISSING = "missing"
    # Manifest refused.
    INVALID = "invalid"
    # Disabled on this machine or for this run.
    DISABLED = "disabled"


class PoolStart(StrEnum):
    """
        How the process pool of a check starts its worker processes in this process (plan 26, sections 5.2 and 5.3).
        (StrEnum)

        Attributes
        ----------
        FORK : str
            `fork`: the workers inherit the run state (command line).
        FORKSERVER : str
            `forkserver`: the workers are forked from the server `jccs ui` started, and rebuild the run state.
        SERIAL : str
            No worker process: every check runs serial (`jccs ui` could not start its server).
    """

    # Forked from the checking process (command line).
    FORK = "fork"
    # Forked from the forkserver started by `jccs ui`.
    FORKSERVER = "forkserver"
    # No worker process.
    SERIAL = "serial"


class DirectiveVerb(StrEnum):
    """
        Verb of a JCCS suppression directive, `jccs: <verb>[<selectors>]` (plan 25, section 4.1).
        (StrEnum)

        Attributes
        ----------
        IGNORE : str
            The line of the directive.
        IGNORE_NEXT : str
            The next line that holds code.
        IGNORE_BEGIN : str
            Opens a block, closed by `ignore-end` with the same selectors.
        IGNORE_END : str
            Closes the block opened by `ignore-begin`.
        IGNORE_FILE : str
            The whole file; stands before the first code token.
    """

    # The line of the directive.
    IGNORE = "ignore"
    # The next line that holds code.
    IGNORE_NEXT = "ignore-next"
    # Opens a block.
    IGNORE_BEGIN = "ignore-begin"
    # Closes a block.
    IGNORE_END = "ignore-end"
    # The whole file.
    IGNORE_FILE = "ignore-file"


class SuppressionScope(StrEnum):
    """
        Lines a suppression directive covers (plan 25, section 3.2).
        (StrEnum)

        Attributes
        ----------
        LINE : str
            The line of the directive (every line of a multi-line token that ends there).
        NEXT_LINE : str
            The next line that holds code.
        BLOCK : str
            The lines between `ignore-begin` and its `ignore-end`.
        FILE : str
            Every line of the file.
    """

    # The line of the directive.
    LINE = "line"
    # The next line that holds code.
    NEXT_LINE = "next_line"
    # Between a begin and its end.
    BLOCK = "block"
    # The whole file.
    FILE = "file"


class SuppressionPolicy(StrEnum):
    """
        `[suppressions] policy` of a project: which inline directives are honoured (plan 25, section 10.1).
        (StrEnum)

        Attributes
        ----------
        ALLOW : str
            Every valid directive is honoured.
        REQUIRE_REASON : str
            Only directives with a reason after `--` are honoured; native forms carry none.
        FORBID : str
            No directive is honoured; each one is reported as `jccs/ignored-suppression`.
    """

    # Every valid directive is honoured.
    ALLOW = "allow"
    # Only directives with a reason.
    REQUIRE_REASON = "require-reason"
    # No directive is honoured.
    FORBID = "forbid"


class NativeScope(StrEnum):
    """
        Lines a native suppression form of a tool covers (plan 25, section 6.2), declared by an addon in
        `jccs_api.NativeSuppression.scope`.
        (StrEnum)

        Attributes
        ----------
        LINE : str
            The line of the comment (`# noqa: E501`).
        NEXT_LINE : str
            The next line (`// NOLINTNEXTLINE(...)`), physical or code line per `NextLine`.
        BEGIN : str
            Opens a block (`// NOLINTBEGIN(...)`), closed by the END form with the same names.
        END : str
            Closes a block.
        FILE : str
            The whole file (`# ruff: noqa: E501` in the module header).
    """

    # The line of the comment.
    LINE = "line"
    # The next line.
    NEXT_LINE = "next_line"
    # Opens a block.
    BEGIN = "begin"
    # Closes a block.
    END = "end"
    # The whole file.
    FILE = "file"


class NextLine(StrEnum):
    """
        Which line a NEXT_LINE native form covers (plan 25, section 6.2).
        (StrEnum)

        Attributes
        ----------
        PHYSICAL : str
            The very next line, the meaning of the tool (ESLint, clang-tidy, pylint).
        CODE : str
            The next line that holds code, the meaning of `jccs: ignore-next`.
    """

    # The very next line.
    PHYSICAL = "physical"
    # The next line that holds code.
    CODE = "code"


class NativePosition(StrEnum):
    """
        Where a native form may stand to be honoured (plan 25, section 6.2).
        (StrEnum)

        Attributes
        ----------
        ANY : str
            Anywhere.
        HEADER : str
            Before the first code token only (file forms such as `# ruff: noqa: E501`); after it, the form is
            recognised and never honoured.
        TRAILING : str
            After code on the same line only (`x = 1  # pylint: disable=...`); an own-line comment is not this form.
    """

    # Anywhere.
    ANY = "any"
    # Before the first code token.
    HEADER = "header"
    # After code on the same line.
    TRAILING = "trailing"
