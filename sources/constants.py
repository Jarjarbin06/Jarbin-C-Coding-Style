import re
from dataclasses import replace
from collections.abc import Mapping
from pathlib import Path
from types import MappingProxyType
from typing import Any

from sources.cli.arguments import CommandSpec, FlagSpec, ValueSpec
from sources.cli.converters import (
    MAX_MEMORY_NONE,
    memory_size,
    non_empty_path,
    non_empty_str,
    non_negative_int,
    positive_float,
    positive_int,
    positive_int_or_auto,
    watch_debounce,
    watch_format,
    watch_interval,
)
from sources.enums import (
    ArgumentType,
    CodeContext,
    DoctorGroup,
    FileKind,
    GroupBy,
    HistoryMetric,
    HookKind,
    NotifyOn,
    NodeKind,
    OutputFormat,
    PromptShell,
    PromptSymbols,
    RepeatPolicy,
    SelfTestFormat,
    SeverityLevel,
    Shell,
    StatsSection,
    TokenKind,
    UiScreen,
    UpdateChannel,
)
from sources.integrations.shell.symbols import SymbolSet
from sources.rules.arguments import ArgumentSpec
from sources.utils.versions import parse_version


# ============================================================
# PROGRAM
# ============================================================

# Executable name, also the name of the root command.
PROGRAM_NAME: str = "jccs"

# One-line description of the program, used by help output.
PROGRAM_DESCRIPTION: str = "Check that C sources follow the Epitech C Coding Style (or your own rules)."

# Version of JCCS (keep in sync with pyproject.toml); used by `requires_jccs` and `min_jccs_version`.
PROGRAM_VERSION: str = "3.10.0"

# Author of JCCS, shown by `--version` (keep in sync with pyproject.toml).
PROGRAM_AUTHOR: str = "NathanAMARAGGI"

# Home page of the program (SARIF `informationUri`, plan 12).
PROGRAM_URL: str = "https://github.com/Jarjarbin06/Jarbin-C-Coding-Style"

# Contact address of the program (pyproject.toml, authors).
PROGRAM_CONTACT: str = "nathan.amaraggi@epitech.eu"

# License of the program (SPDX identifier, pyproject.toml).
PROGRAM_LICENSE: str = "GPL-3.0-or-later"

# Full text of the license.
PROGRAM_LICENSE_URL: str = "https://www.gnu.org/licenses/gpl-3.0.html"

# Oldest supported Python version (pyproject.toml, requires-python).
MINIMUM_PYTHON: tuple[int, int] = (3, 12)

# Runtime dependencies and their pinned versions (pyproject.toml, dependencies), checked by `info --check-env`.
RUNTIME_DEPENDENCIES: dict[str, str] = {
    "jarbin-toolkit-error": "1.0.1.2",
    "jarbin-toolkit-config": "1.0.0.2",
    "jarbin-toolkit-time": "1.0.0.2",
    "jarbin-toolkit-log": "1.0.1.2",
    "jarbin-toolkit-console": "1.0.0.2",
}

# Optional packages of the `[ui]` extra and their exact pins (plan 12 section 3.4, plan 17 section 10).
UI_DEPENDENCIES: dict[str, str] = {
    "textual": "8.2.8",
}


# ============================================================
# ANALYSIS (lexer, source text)
# ============================================================


# End of a physical line: CRLF, LF or a lone CR (never `str.splitlines`, which also splits on form feeds).
EOL_PATTERN: re.Pattern[str] = re.compile(r"\r\n|\n|\r")

# UTF-8 byte order mark.
UTF8_BOM: bytes = b"\xef\xbb\xbf"

# C keywords (C11, plus the C23 spellings of the most common ones).
KEYWORDS: frozenset[str] = frozenset({
    "auto", "break", "case", "char", "const", "continue", "default", "do", "double", "else", "enum",
    "extern", "float", "for", "goto", "if", "inline", "int", "long", "register", "restrict", "return",
    "short", "signed", "sizeof", "static", "struct", "switch", "typedef", "union", "unsigned", "void",
    "volatile", "while", "_Alignas", "_Alignof", "_Atomic", "_Bool", "_Complex", "_Generic",
    "_Imaginary", "_Noreturn", "_Static_assert", "_Thread_local", "bool", "true", "false",
    "alignas", "alignof", "static_assert", "thread_local", "nullptr", "typeof", "typeof_unqual",
})

# Directives that continue a conditional block at the level of its opener.
CONDITIONAL_BRANCHES: frozenset[str] = frozenset({"else", "elif", "elifdef", "elifndef"})

# Directives that open a conditional block.
CONDITIONAL_OPENERS: frozenset[str] = frozenset({"if", "ifdef", "ifndef"})

# Keywords before a tag name (`struct point`): tag uses for renames, tag declarations for the token fixers.
TAG_KEYWORDS: frozenset[str] = frozenset({"struct", "union", "enum"})

# Tokens that end a statement, so that the next token starts one (macro bodies, continuation lines).
STATEMENT_BOUNDARIES: frozenset[str] = frozenset({";", "{", "}"})

# Token kinds of layout, skipped when the code tokens around an item are looked for or compared.
LAYOUT_TOKEN_KINDS: frozenset[TokenKind] = frozenset({TokenKind.WHITESPACE, TokenKind.NEWLINE, TokenKind.LINE_SPLICE})

# Spellings of the inline assembly keyword (parser, `constructs` primitives).
ASM_KEYWORDS: frozenset[str] = frozenset({"asm", "__asm__", "__asm"})

# Encoding prefix and opening quote of a string literal or a character constant (`L"`, `u8'`).
LITERAL_START: re.Pattern[str] = re.compile(r"(u8|u|U|L)?(['\"])")

# Digits of a hexadecimal escape (any number of them) and of a universal character name.
HEX_DIGITS: str = "0123456789abcdefABCDEF"

# Odd number of backslashes at the end of a Makefile line: the line continues on the next one (a comment too).
MAKE_CONTINUATION: re.Pattern[str] = re.compile(r"(?<!\\)(?:\\\\)*\\$")

# Strength of a claim on an exact file name, a glob and a shebang (plan 20, section 3.2).
NAME_STRENGTH: int = 3
GLOB_STRENGTH: int = 2
SHEBANG_STRENGTH: int = 1

# Kind of a file no checked language claims.
OTHER_KIND: str = FileKind.OTHER.value


# ============================================================
# DIAGNOSTICS
# ============================================================


# Order of severities, from least to most severe.
SEVERITY_RANK: Mapping[SeverityLevel, int] = MappingProxyType({
    SeverityLevel.INFO: 0,
    SeverityLevel.MINOR: 1,
    SeverityLevel.MAJOR: 2,
    SeverityLevel.FATAL: 3,
})

# Code of the diagnostic emitted when a check or an analysis step crashes.
INTERNAL_ERROR_CODE: str = "jccs/internal-error"

# Code of the diagnostic emitted once per file whose language frontend raised (plan 20, section 6.3): the file's checks
# are skipped, the other files are still checked, and the run exits INTERNAL.
ANALYSIS_ERROR_CODE: str = "jccs/analysis-error"

# Codes of the diagnostics that report a bug of JCCS or of an addon: any of them makes the run exit INTERNAL and keeps
# the results of the run out of the cache.
CRASH_CODES: frozenset[str] = frozenset({INTERNAL_ERROR_CODE, ANALYSIS_ERROR_CODE})

# Code of the diagnostic emitted once per file that could only be partially parsed.
SYNTAX_ERROR_CODE: str = "jccs/syntax-error"

# Code of the diagnostic emitted for files that are not valid UTF-8.
ENCODING_CODE: str = "jccs/encoding"

# Code of the diagnostic emitted for files whose content was not loaded.
FILE_SKIPPED_CODE: str = "jccs/file-skipped"

# Code of the diagnostic emitted for a fix the verification rejected (plan 07, section 4).
FIX_REJECTED_CODE: str = "jccs/fix-rejected"

# Line comment markers of the vanilla languages, for the inline suppression directives (plan 25, section 5.2); C reads
# its directives from its comment tokens.
VANILLA_COMMENT_MARKERS: MappingProxyType[str, tuple[str, ...]] = MappingProxyType({"c": ("//",), "make": ("#",)})

# Form of the directives written with the JCCS grammar (the native forms of addons carry their tool name).
JCCS_FORM: str = "jccs"

# Code of a malformed suppression directive, or one that cannot apply (plan 25, section 9.1).
INVALID_SUPPRESSION_CODE: str = "jccs/invalid-suppression"

# Code of a selector of a JCCS directive whose active rule matched no finding in the directive's scope.
UNUSED_SUPPRESSION_CODE: str = "jccs/unused-suppression"

# Code of a directive JCCS recognises but does not honour (policy, bare native form, no reason).
IGNORED_SUPPRESSION_CODE: str = "jccs/ignored-suppression"

# Codes of the hygiene diagnostics of suppression directives; never suppressible themselves.
SUPPRESSION_HYGIENE_CODES: frozenset[str] = frozenset({INVALID_SUPPRESSION_CODE, UNUSED_SUPPRESSION_CODE, IGNORED_SUPPRESSION_CODE})

# Code of the diagnostic emitted once per file a run did not check because it reached its `--timeout` budget (IDEAS
# 1.2): the run exits TIMEOUT whatever the findings.
TIMEOUT_CODE: str = "jccs/timeout"

# Internal codes that never count toward failure, whatever the threshold (plan 06, section 4; plan 25, section 9.1).
NEVER_COUNTED_CODES: frozenset[str] = frozenset({FILE_SKIPPED_CODE, FIX_REJECTED_CODE, IGNORED_SUPPRESSION_CODE, TIMEOUT_CODE})


# ============================================================
# INSTALLATION AND BUILD
# ============================================================


# Root of the JCCS installation (the directory that holds `sources/`).
INSTALL_ROOT: Path = Path(__file__).resolve().parents[1]

# File written by the release pipeline for installs without git (PyPI, GitHub release).
BUILD_INFO_FILE: Path = INSTALL_ROOT / "sources" / "build_info.json"

# Release sources a build_info.json may declare.
RELEASE_SOURCES: frozenset[str] = frozenset({"pypi", "github-release", "archive"})


# ============================================================
# RULES AND PRIMITIVES
# ============================================================


# Reference page of each built-in category (docs/reference/rules/<page>.md), in the order of the Epitech C Coding
# Style; other categories use their name in kebab-case.
CATEGORY_PAGES: dict[str, str] = {
    "files_organization": "files-organization",
    "global_scope": "global-scope",
    "functions": "functions",
    "layout_inside_a_function_scope": "layout",
    "variables_and_types": "variables-and-types",
    "control_structures": "control-structures",
    "header_files": "header-files",
    "advanced": "advanced",
    "extensions": "extensions",
}

# Repository page of a file at a release tag: format with `version` and `path` (`jccs explain` links).
REPOSITORY_FILE_URL: str = PROGRAM_URL + "/blob/v{version}/{path}"

# Prefix of the internal diagnostic codes (`jccs/syntax-error`).
INTERNAL_CODE_PREFIX: str = "jccs/"

# Suggestions given for an unknown `jccs explain` identifier, and their `difflib` similarity cutoff (plan 15, 3.4).
EXPLAIN_SUGGESTION_COUNT: int = 3
EXPLAIN_SUGGESTION_CUTOFF: float = 0.6

# Indent of the `why:` and `see:` lines that `check --explain` prints under a diagnostic.
EXPLAIN_INDENT: str = " " * 4

# Version of the JSON printed by `jccs explain --json` (plan 15, section 7; 3: `suppressible`, plan 25).
EXPLAIN_SCHEMA_VERSION: int = 3

# Widest line of a wrapped `jccs explain` paragraph.
EXPLAIN_WRAP_WIDTH: int = 100

# Line between two explanations of one `jccs explain` run.
EXPLAIN_SEPARATOR: str = "-" * 40

# Example truncation of `jccs explain` (plan 15, section 6.6): a file longer than the budget keeps its first lines,
# every marked line with this many lines of context around it, and its last lines.
EXAMPLE_LINE_BUDGET: int = 12
EXAMPLE_HEAD_LINES: int = 5
EXAMPLE_CONTEXT_LINES: int = 2
EXAMPLE_TAIL_LINES: int = 4

# Wildcard selecting every rule: a whole selector (`-R *`), the rule name of `--only <category> <rule>`, or the
# last part of a group selector (`-R jccs:epitech/functions/*`, plan 22 section 4.3).
ANY_RULE: str = "*"

# Lines of code of one kLOC, the unit of the score and stats densities (plan 13, section 7.1).
LINES_PER_KLOC: int = 1000

# Format of a UTC time in the history store, the snapshots and the fix journal manifests.
STORE_TIME_FORMAT: str = "%Y-%m-%dT%H:%M:%SZ"

# Format of a local time shown to the user (history tables, stats header).
LOCAL_TIME_FORMAT: str = "%Y-%m-%d %H:%M"

# Highest score.
MAXIMUM_SCORE: int = 100

# Hint of `stats` and `score` for a project without a recorded full check.
NO_SNAPSHOT_HINT: str = "Run 'jccs check' on the whole project first (runs with --no-history, --ci or paths are not kept)."

# Seconds before the update check of `jccs doctor` gives up (plan 16, section 4.6).
DOCTOR_HTTP_TIMEOUT: float = 3.0

# Version of the JSON printed by `jccs doctor --json` (plan 16, section 4.5; 3: `level`, `summary.confirm`, the
# `environment` group and the new checks of plan 29).
DOCTOR_SCHEMA_VERSION: int = 3

# Repair levels of the results of `jccs doctor` (plan 29, section 2): repaired by `--fix`, repaired by `--fix` after its
# own question (an installer), or the user acts from the hint.
DOCTOR_LEVEL_AUTO: str = "auto"
DOCTOR_LEVEL_CONFIRM: str = "confirm"
DOCTOR_LEVEL_HINT: str = "hint"

# Seconds an installer run by `jccs doctor --fix` (plan 29, level `confirm`) may take before it is stopped.
DOCTOR_INSTALL_TIMEOUT: float = 300.0

# Old check IDs of `jccs doctor` kept in its JSON output for one minor version (plan 29, DOCTOR-07): old ID -> new ID.
DOCTOR_ID_ALIASES: dict[str, str] = {"addons.path": "environment.addons"}

# Every check ID `jccs doctor` can give, in run order; `<name>` stands for an addon name (plan 29, section 6.1). The
# doctor fault catalogue (`tests/JT/DOCTOR/`) checks this list against the code and holds a fault for each entry.
DOCTOR_CHECK_IDS: tuple[str, ...] = (
    "install.python", "install.dependencies", "install.rules", "install.method", "install.path", "install.launchers",
    "install.interpreters", "install.checkout", "install.pipx", "install.pipx_path", "install.update", "install.update_notice", "install.ui",
    "environment.home", "environment.global_dir", "environment.encoding", "environment.addons", "environment.terminal",
    "shell.completion.bash", "shell.completion.zsh", "shell.completion.fish", "shell.prompt", "shell.update_notice",
    "project.directory", "project.writable", "project.config", "project.schema", "project.rules", "project.cache",
    "project.journal", "project.hooks", "project.hook_languages", "project.gitignore",
    "global.directory", "global.config", "global.history", "global.history_old", "global.projects", "global.backups",
    "integrations.git", "integrations.notify", "integrations.pre_commit", "integrations.action",
    "addons.<name>.manifest", "addons.<name>.api", "addons.<name>.startup", "addons.<name>.requires",
    "addons.<name>.copies", "addons.project",
)

# Size above which `jccs doctor` warns about the result cache, in bytes (plan 16, section 4.3).
CACHE_WARNING_SIZE: int = 512 * 1024 * 1024

# Marker of the git hook written by `jccs init --hooks git` (plan 16, section 3.5).
HOOK_MARKER: str = "# jccs-hook:"

# Text of the header of every completion script JCCS generates.
COMPLETION_HEADER: str = "(generated by `jccs --completion"

# Text an rc file holds when it loads the completion at start-up.
COMPLETION_LOADER: str = "jccs --completion"

# Text an rc file holds when it loads the prompt snippet (`jccs prompt --shell` output or a file made from it).
PROMPT_LOADER: str = "jccs prompt"

# Entry of the pre-commit configuration written by `jccs init --hooks pre-commit`.
PRE_COMMIT_ENTRY: str = "id: jccs-check"

# Pre-commit configuration file at the project root.
PRE_COMMIT_FILE: str = ".pre-commit-config.yaml"

# Mode of the global directory (owner only), checked and restored by `jccs doctor`.
DIRECTORY_PRIVATE_MODE: int = 0o700

# UTC time stamp of the files `jccs doctor --fix` writes (corrupt files moved aside as `<name>.corrupt-<stamp>`, logs)
# and of the backup folders of `--clean-all`.
UTC_STAMP_FORMAT: str = "%Y%m%dT%H%M%SZ"

# Label of the score badge and of the shields.io endpoint (plan 13, sections 7.5 and 7.6).
BADGE_LABEL: str = "coding style"

# Version of the JSON printed by `jccs score --json` (plan 13, section 7.3).
SCORE_SCHEMA_VERSION: int = 2

# Folder of the global directory holding the snapshot of the last full run of each project (plan 13, section 4.4);
# 3.0.0 starts a new folder, rule IDs changed (plan 22, SET-12).
SNAPSHOT_DIRECTORY_NAME: str = "projects-3"

# Snapshot folder of JCCS 2.x, kept on disk and never read (plan 22, SET-12).
LEGACY_SNAPSHOT_DIRECTORY_NAME: str = "projects"

# Version of a snapshot file `projects-3/<id>.json` (3: suppressed diagnostics, plan 25, section 7.6).
SNAPSHOT_SCHEMA_VERSION: int = 3

# Version of a baseline file of `check --baseline-write` (plan 32, TEAM-01).
BASELINE_SCHEMA_VERSION: int = 1

# Version of the JSON printed by `jccs stats --json` (plan 13, section 8.3; 3: `suppressed` counts, plan 25).
STATS_SCHEMA_VERSION: int = 3

# Rows kept per `jccs stats` section when `--top` is not given.
DEFAULT_STATS_TOP: int = 10

# Widest bar of `jccs stats --graph`, in characters.
STATS_BAR_WIDTH: int = 40

# Characters of a `stats --graph` bar: the counted part, then the rest of the total; and their ASCII fallback.
STATS_BAR_CHARS: tuple[str, str] = ("█", "░")
ASCII_STATS_BAR_CHARS: tuple[str, str] = ("#", ".")

# Width used when the terminal size is unknown (history charts, stats bars).
DEFAULT_TERMINAL_WIDTH: int = 80

# Values of TERM that cannot draw a full-screen application (`jccs ui`, ui/10 E2, UIE-05; `doctor`).
DUMB_TERMINALS: frozenset[str] = frozenset({"", "dumb"})

# Rule file schema written by this JCCS (`rule --create`); schema 3 adds `[rule] advice`, schema 4 adds
# `[rule] rulesets` and the `[standard]` section (plan 03, section 6.7), schema 5 adds `where.field.<name>` and
# `where.min_lines` (3.4.0), schema 6 adds the `editorconfig` keys of `[argument:*]` (3.9.0, plan 36 POLISH-04).
RULE_SCHEMA_VERSION: str = "6"

# Version of the JSON of `rule --validate --json`; 2 adds `notes` (3.0.0, devs/docs/schemas.md).
RULE_VALIDATE_SCHEMA_VERSION: int = 2

# Version of the JSON of `rule --list-rulesets --json` (3.0.0).
RULESETS_JSON_SCHEMA_VERSION: int = 1

# Rule file schemas this JCCS reads.
SUPPORTED_RULE_SCHEMAS: tuple[str, ...] = ("2", "3", "4", "5", RULE_SCHEMA_VERSION)

# `[rule]` keys added by a schema, with the first schema that accepts them.
RULE_KEY_SCHEMAS: dict[str, int] = {"advice": 3, "rulesets": 4, "language": 4, "requires": 4}

# Rule file sections added by a schema, with the first schema that accepts them.
RULE_SECTION_SCHEMAS: dict[str, int] = {"standard": 4}

# `where.*` key families of a check added by a schema, with the first schema that accepts them (`field` stands for
# every `where.field.<name>`).
WHERE_KEY_SCHEMAS: dict[str, int] = {"field": 5, "min_lines": 5}

# Valid argument and parameter name: snake_case words, possibly joined by dots (`placeholders.year`).
ARGUMENT_NAME_PATTERN: re.Pattern[str] = re.compile(r"[a-z][a-z0-9_]*(?:\.[a-z0-9_]+)*")

# Valid category, rule name, check ID and example ID: snake_case.
IDENTIFIER_PATTERN: re.Pattern[str] = re.compile(r"[a-z][a-z0-9_]*")

# Directory of the built-in rulesets, one `<set>/` folder each (plan 22, SET-05).
BUILTIN_RULESETS_DIRECTORY: Path = INSTALL_ROOT / "sources" / "rules" / "sets"

# Directory of the rule files of the default C ruleset (`epitech`).
BUILTIN_RULES_DIRECTORY: Path = BUILTIN_RULESETS_DIRECTORY / "epitech"

# File describing a ruleset, at the root of its folder.
RULESET_FILE_NAME: str = "ruleset.ini"

# Package of everything shipped with JCCS (plan 21, REG-02): built-in rulesets (`jccs:<set>/<category>/<name>`, plan
# 22, SET-04), vanilla primitives, fixers and presets (`jccs:<preset>`, plan 18, section 7.5).
BUILTIN_PACKAGE: str = "jccs"

# Package of the custom rules of a project: rule IDs are `project:<category>/<name>` (plan 22, SET-06).
PROJECT_PACKAGE: str = "project"

# Default code prefix of custom rules (`[rules] custom_prefix`, plan 22, section 4.2).
DEFAULT_CUSTOM_PREFIX: str = "PRJ-"

# Languages of vanilla JCCS, in their order of the file-kind registry (plan 20, section 3; sources/languages/).
VANILLA_LANGUAGES: tuple[str, ...] = ("c", "make")

# Name of the C language: its rules name C node kinds, token kinds and contexts through the enums of
# `sources/enums.py`; the rules of every other language name them through the vocabulary of its frontend (plan 21).
C_LANGUAGE: str = "c"

# Migration guide from JCCS 2.x, named by every refusal of a 2.x configuration or rule ID (plan 22, SET-11).
MIGRATION_GUIDE: str = PROGRAM_URL + "/blob/main/docs/guides/migrating-to-3.md"

# Contexts excluded by default from token checks (plan 03, section 6.2).
DEFAULT_TOKEN_EXCLUDED_CONTEXTS: frozenset[CodeContext] = frozenset({CodeContext.COMMENT, CodeContext.STRING})

# Message placeholders every check may use (plan 03, section 5.2).
STANDARD_PLACEHOLDERS: frozenset[str] = frozenset({"code", "check", "path", "line", "column", "name", "value", "limit"})

# Parents whose compound body opens with a brace at the end of the header line.
BLOCK_OWNERS: frozenset[NodeKind] = frozenset({
    NodeKind.IF_STATEMENT, NodeKind.WHILE_STATEMENT, NodeKind.FOR_STATEMENT, NodeKind.DO_STATEMENT,
    NodeKind.SWITCH_STATEMENT, NodeKind.CASE_STATEMENT, NodeKind.LABELED_STATEMENT,
})

# Node kinds of structure, union and enumeration specifiers.
RECORD_KINDS: tuple[NodeKind, ...] = (NodeKind.STRUCT_SPECIFIER, NodeKind.UNION_SPECIFIER, NodeKind.ENUM_SPECIFIER)

# Node kinds of structure and union specifiers (records whose tag or size the fixers use; no enumerations).
RECORD_SPECIFIERS: frozenset[NodeKind] = frozenset({NodeKind.STRUCT_SPECIFIER, NodeKind.UNION_SPECIFIER})

# Statements that count as one simple statement: a block may lose its braces around one (`brace_usage`, `fix_braces`).
SIMPLE_STATEMENT_KINDS: frozenset[NodeKind] = frozenset({
    NodeKind.EXPRESSION_STATEMENT, NodeKind.RETURN_STATEMENT, NodeKind.BREAK_STATEMENT,
    NodeKind.CONTINUE_STATEMENT, NodeKind.GOTO_STATEMENT,
})

# Control statements whose header is followed by a body (structure checks, `split_statements`).
CONTROL_KINDS: frozenset[NodeKind] = frozenset({
    NodeKind.IF_STATEMENT, NodeKind.WHILE_STATEMENT, NodeKind.FOR_STATEMENT, NodeKind.SWITCH_STATEMENT,
})

# Marker returned when a token is the first code of its line (only indentation before it).
LINE_START: str = "<line start>"

# Marker returned when a token is the last thing on its line (only trailing whitespace after it).
LINE_END: str = "<line end>"

# Marker returned when the neighbour of a token is a comment (separated by the given whitespace).
BEFORE_COMMENT: str = "<comment>"

# Token kinds that end a physical line.
LINE_BREAK_KINDS: frozenset[TokenKind] = frozenset({TokenKind.NEWLINE, TokenKind.LINE_SPLICE})

# Check kinds reserved for Python code (plan 03, section 7.3); not supported yet.
RESERVED_KINDS: frozenset[str] = frozenset({"python", "plugin"})

# Node kinds that are declarations inside a function body.
DECLARATION_KINDS: tuple[NodeKind, ...] = (NodeKind.DECLARATION, NodeKind.TYPE_DEFINITION)

# Comment delimiters removed before reading the text of a comment.
COMMENT_DELIMITERS: re.Pattern[str] = re.compile(r"^\s*(/\*+|//)|\*+/\s*$")

# `defined X` and `defined (X)`, reduced to `X` when a condition is compared with its comment.
DEFINED_PATTERN: re.Pattern[str] = re.compile(r"defined\s*\(?\s*(\w+)\s*\)?")

# Separator that ends every instruction string of an inline assembly template but the last one.
ASM_INSTRUCTION_END: str = "\\n\\t"

# Tokens after which a macro parameter needs no parentheses.
SAFE_BEFORE_PARAMETER: frozenset[str] = frozenset({"(", ",", "[", "{", ";", "=", "#", "##", "return"})

# Tokens before which a macro parameter needs no parentheses.
SAFE_AFTER_PARAMETER: frozenset[str] = frozenset({")", ",", "]", "}", ";", "##"})

# Member access operators: the name after one is a member (a field), not a variable or a macro parameter.
MEMBER_OPERATORS: frozenset[str] = frozenset({".", "->"})

# Separator between the package and the rest of a qualified name: ruleset (`jccs:linux`), preset (`python:strict`),
# rule ID (`jccs:epitech/functions/number_of_lines`), registry entry (`<package>:<name>`).
PACKAGE_SEPARATOR: str = ":"

# Keys of the `[rule]` section.
RULE_KEYS: frozenset[str] = frozenset({
    "schema", "id", "code", "title", "summary", "rationale", "advice", "applies_to", "severity", "detection", "status",
    "since", "deprecated_by", "aliases", "tags", "docs_url", "suppressible", "requires_jccs", "supersedes",
    "conflicts_with", "rulesets", "language", "requires",
})

# Keys of an `[argument:*]` section.
ARGUMENT_KEYS: frozenset[str] = frozenset({
    "type", "default", "min", "max", "choices", "item_type", "description", "editorconfig", "editorconfig.min", "editorconfig.max",
})

# `[argument:*]` keys added by a schema, with the first schema that accepts them.
ARGUMENT_KEY_SCHEMAS: dict[str, int] = {"editorconfig": 6, "editorconfig.min": 6, "editorconfig.max": 6}

# Name of the editor settings file read by the checks (plan 36, POLISH-04).
EDITORCONFIG_FILE_NAME: str = ".editorconfig"

# Value of an `.editorconfig` property that unsets it (`max_line_length = off`): the ruleset value applies, with no
# notice (plan 37, HARDEN-21).
EDITORCONFIG_OFF: str = "off"

# `.editorconfig` properties a rule argument may take its value from, with the argument type each needs
# (`[argument:<name>] editorconfig = <property>`, plan 36 POLISH-04).
EDITORCONFIG_PROPERTY_TYPES: dict[str, str] = {
    "indent_size": "int", "tab_width": "int", "max_line_length": "int",
    "trim_trailing_whitespace": "bool", "insert_final_newline": "bool",
    "indent_style": "enum", "end_of_line": "enum",
}

# Keys every `[check:*]` section accepts, whatever its primitive.
CHECK_GENERIC_KEYS: frozenset[str] = frozenset({
    "kind", "entry", "description", "severity", "detection", "applies_to", "target", "report", "message", "fix", "fix.kind",
})

# Prefix of the selection keys of a check.
WHERE_PREFIX: str = "where."

# `where.*` keys known by the engine (each primitive accepts a subset); `field` stands for every `where.field.<name>`.
WHERE_KEYS: frozenset[str] = frozenset({"file_kind", "context", "not_context", "node", "name", "storage", "field", "min_lines"})

# Prefix of the `where.*` keys that filter on a field of the node (`where.field.<name>`, without the `where.` prefix).
WHERE_FIELD_PREFIX: str = "field."

# Field name of a `where.field.<name>` key: an identifier.
WHERE_FIELD_NAME_PATTERN: re.Pattern[str] = re.compile(r"[A-Za-z_][A-Za-z0-9_]*")

# Value of `where.field.<name>` that matches a missing field or a field whose value is None.
WHERE_FIELD_NONE: str = "none"

# Keys of the `[epitech]` section.
EPITECH_KEYS: frozenset[str] = frozenset({"ref", "version", "banana", "manual_part"})

# Keys of an `[example:*]` section.
EXAMPLE_KEYS: frozenset[str] = frozenset({"kind", "description", "expect"})

# Keys of an `[example:*:file:*]` section.
EXAMPLE_FILE_KEYS: frozenset[str] = frozenset({"code", "fixture", "final_newline"})

# Version of the JSON documents printed by `rule --json` (3: `suppressible`, plan 25).
RULE_JSON_SCHEMA_VERSION: int = 3

# Code contexts a generic token gets from its kind: the common token kind that gives it (plan 20, section 5.3).
TOKEN_KIND_CONTEXTS: tuple[str, ...] = ("comment", "string")

# Tokens that may close a construct at the indentation of the statement that opened it.
CLOSING_TEXTS: frozenset[str] = frozenset({"}", ")", "]"})

# Skeleton written by `jccs rule --create <category> <name>` (plan 03, section 5.2). Every field of schema 4 is
# present; the values make a valid `preview` rule (inactive until enabled) whose example check forbids "TODO".
RULE_SKELETON: str = """\
# JCCS rule definition (schema {schema})
# Generated by `jccs rule --create {category} {name}{language_flag}`.
# An empty value means "not set": the documented default applies.
# Code lines start with "|"; escapes: \\t \\r \\s (space) \\\\ .
# Its ID is project:{category}/{name}. The rule is in preview: enable it with
# `jccs rule --enable project:{category}/{name}` once it is ready.

[rule]
# Schema version of this file; required.
schema = {schema}
# Must equal <category>/<name> and the file location.
id = {category}/{name}
# Language of the rule (schema 4): c, make, or a language of an enabled addon; empty: the language of applies_to, else c.
language ={language}
# Code shown in reports, starting with the [rules] custom_prefix of the project (PRJ- by default); default: the ID.
code =
title =
# One-paragraph paraphrase of the rule (never a verbatim copy of an official text).
summary =
# Why the rule exists, in 1 to 4 sentences; the first one (at most 100 characters) is shown by `check --explain`.
rationale =
# How to fix a finding by hand, shown by `jccs explain` (schema 3).
advice =
# Comma-separated file kinds of the language of the rule (c, h | make | <language>:<kind>), other | any.
applies_to = {applies_to}
# info | minor | major | fatal
severity = minor
# automatic | heuristic | manual   (default for checks that do not override it)
detection = automatic
# preview | stable | deprecated
status = preview
since =
deprecated_by =
aliases =
tags =
docs_url =
# Can inline suppression and baselines hide this rule? Forced to false for fatal rules.
suppressible = true
# JCCS version constraint, e.g. >=2.1
requires_jccs =
# Packages the rule needs, with an optional version constraint, e.g. python>=1.2 (schema 4); empty: none.
requires =
supersedes =
conflicts_with =
# Rulesets this rule runs with, e.g. linux, gnu (schema 4); empty: every ruleset.
rulesets =

[standard]
# Section of the style guide the rule follows (schema 4); empty for a rule of the project.
ref =

[epitech]
# Official reference, e.g. C-L3; empty for non-Epitech rules.
ref =
# Coding-style document version this rule implements.
version =
# full | partial | none   (Banana support level as stated by the document)
banana =
# Short description of what remains to be checked by a human.
manual_part =

[argument:forbidden_word]
# int | float | bool | str | enum | regex | list | glob | path | template | word_set
type = regex
default = TODO
min =
max =
choices =
# For list: type of each item.
item_type =
description = Text that must not appear in the code.

[check:forbidden_word]
# Primitive from the catalogue (plan 03, section 6.3).
kind = text_regex
# Python entry point; only for kind = python or plugin (not supported yet).
entry =
description = Lines must not contain the forbidden word.
# Overrides of [rule] values for this check only.
severity =
detection =
applies_to =
# Selection (plan 03, section 6.2); every primitive lists the where.* keys it accepts.
target =
where.file_kind =
# Primitive-specific parameters follow, one key each.
# A value "@<argument>" reads the effective value of that argument.
on = line
pattern = @forbidden_word
mode = forbid
# each | once_per_line | once_per_node | once_per_file
report = each
# Placeholders: {{code}} {{check}} {{path}} {{line}} {{column}} {{name}} {{value}} {{limit}} + any argument.
message = {{code}}: '{{value}}' must not appear in the code
# none | safe | unsafe
fix = none
# Fix primitive (plan 07), e.g. strip_trailing_whitespace.
fix.kind =

{examples}"""

# Characters that make a pattern a glob: a `test --filter` pattern, a code selector (`C-F*`).
GLOB_CHARACTERS: frozenset[str] = frozenset("*?[")


# ============================================================
# PROJECT AND GLOBAL CONFIGURATION
# ============================================================


# Name of the JCCS directory at the project root (config, custom rules, state).
PROJECT_DIRECTORY_NAME: str = ".JCCS"

# Directories never scanned nor walked (version control and JCCS state): the scanner, the cross-file renames.
IGNORED_DIRECTORIES: frozenset[str] = frozenset({".git", PROJECT_DIRECTORY_NAME})

# Name of the project config file inside the JCCS directory, without its `.ini` extension.
CONFIG_FILE_STEM: str = "jccs"

# Full name of the project config file.
CONFIG_FILE_NAME: str = f"{CONFIG_FILE_STEM}.ini"

# Name of the project config file before JCCS 3.2.0, renamed to `CONFIG_FILE_NAME` before any load
# (`sources/configs/legacy.py`). TODO: remove in 4.0.0 with the rename.
LEGACY_CONFIG_FILE_NAME: str = ".jccs.ini"

# Content of the `.gitignore` created in the JCCS directory (state that must not be committed).
PROJECT_GITIGNORE: str = "# Generated by JCCS: local state, never committed.\ncache/\nlogs/\nfix-journal/\nstatus\n"

# Name of the status file in the JCCS directory of a project, read by the shell prompt (plan 14, section 5.1).
STATUS_FILE_NAME: str = "status"

# Folder of the run logs, inside the JCCS directory.
LOG_DIRECTORY_NAME: str = "logs"

# Folder of the fix journals, inside the JCCS directory (plan 07, section 6).
JOURNAL_DIRECTORY: str = "fix-journal"

# Entries of the JCCS directory that JCCS recreates on its own, removed by `--clean` (plan 05, section 10); the
# result cache is removed separately, wherever `cache_dir` puts it.
GENERATED_ENTRIES: tuple[str, ...] = (LOG_DIRECTORY_NAME, JOURNAL_DIRECTORY, STATUS_FILE_NAME)

# Answers that confirm a yes/no question (`history --forget`, `--clean-all`, `update`, the `init` wizard), compared in
# lower case.
CONFIRMATIONS: frozenset[str] = frozenset({"y", "yes"})

# Folder of the global directory that holds the project backups made by `--clean-all` (plan 05, section 10).
PROJECT_BACKUPS_DIRECTORY_NAME: str = "backups"

# Backups kept per project by `--clean-all`; older ones are removed.
PROJECT_BACKUP_RETENTION: int = 5

# Value of `--clean-backups` that removes the backups of every project.
ALL_BACKUPS: str = "all"

# File of a backup that holds the absolute root of the project it was made from.
BACKUP_ORIGIN_FILE_NAME: str = "origin"

# Value of the cache entry of `project_paths` when the project config turns the cache off.
CACHE_DISABLED: str = "disabled"

# Schema version of `jccs.ini` understood by this JCCS (2: `[limits]`; 3: qualified rule IDs and `[rulesets]`,
# plan 22; 4: `[suppressions]` and `[rule:<id>] suppressible`, plan 25; 5: `[jccs] baseline`, plan 32; 6: `[jccs]
# editorconfig`, plan 36; 7: `[jccs] rename_public`, plan 37; 8: `[jccs] max_memory`, plan 38).
PROJECT_CONFIG_VERSION: int = 8

# Oldest `jccs.ini` schema this JCCS reads: 1 and 2 are from JCCS 2.x and are refused with the migration guide
# (plan 22, SET-11).
MIN_PROJECT_CONFIG_VERSION: int = 3

# Default result cache directory, relative to the project root (plan 09, section 6).
DEFAULT_CACHE_DIRECTORY: str = ".JCCS/cache"

# Keys of the `[jccs]` section (run settings).
JCCS_KEYS: tuple[ArgumentSpec, ...] = (
    ArgumentSpec("version", ArgumentType.INT, default=PROJECT_CONFIG_VERSION, minimum=1, maximum=PROJECT_CONFIG_VERSION, description="Schema version of this file."),
    ArgumentSpec("min_jccs_version", ArgumentType.STR, default="", description="Oldest JCCS version able to check this project, e.g. 2.0.0."),
    ArgumentSpec("include", ArgumentType.LIST, default=(), item_type=ArgumentType.GLOB, description="Only analyse files matching these globs (every file stays in the project context)."),
    ArgumentSpec("exclude", ArgumentType.LIST, default=(), item_type=ArgumentType.GLOB, description="Files removed from the project entirely (vendored code, build output...)."),
    ArgumentSpec("max_file_size", ArgumentType.INT, default=1048576, minimum=1, description="Files larger than this many bytes are listed but not loaded."),
    ArgumentSpec("use_gitignore", ArgumentType.BOOL, default=True, description="In a git repository, only consider files git does not ignore."),
    ArgumentSpec("fail_on", ArgumentType.ENUM, default=SeverityLevel.MINOR.value, choices=tuple(level.value for level in SeverityLevel), description="Lowest severity that makes the run fail."),
    ArgumentSpec("max_errors", ArgumentType.INT, default=0, minimum=0, description="Number of failing findings tolerated before the run fails."),
    ArgumentSpec("strict_heuristics", ArgumentType.BOOL, default=False, description="Let heuristic checks fail the run (manual checks never do)."),
    ArgumentSpec("cache", ArgumentType.BOOL, default=True, description="Reuse the results of unchanged files between runs (always off under --ci unless --cache is given)."),
    ArgumentSpec("cache_dir", ArgumentType.STR, default=DEFAULT_CACHE_DIRECTORY, description="Directory of the result cache, relative to the project root."),
    ArgumentSpec("history", ArgumentType.BOOL, default=True, description="Record each check run in the history of ~/.JCCS-global (false in either the project or the global config turns it off)."),
    ArgumentSpec("explain", ArgumentType.BOOL, default=False, description="Print why each shown diagnostic matters, as with check --explain."),
    ArgumentSpec("group_by", ArgumentType.ENUM, default=GroupBy.FILE.value, choices=tuple(item.value for item in GroupBy), description="Blocks of the text report: one per file, rule or severity (check --group-by)."),
    ArgumentSpec("languages", ArgumentType.LIST, default=(), description="Languages whose files are checked (empty: c, make and every language of the enabled addons)."),
    ArgumentSpec("baseline", ArgumentType.STR, default="", description="Baseline file of known findings hidden on every check, relative to the project root (check --baseline; --no-baseline ignores it)."),
    ArgumentSpec("editorconfig", ArgumentType.BOOL, default=True, description="Let .editorconfig set the rule arguments that declare it, within the bounds of their ruleset."),
    ArgumentSpec("rename_public", ArgumentType.BOOL, default=False, description="Let unsafe fixes rename public names (exported functions, classes, constants of a package); off keeps the interface of the project."),
    ArgumentSpec("max_memory", ArgumentType.STR, default="", description="Memory budget of a check, e.g. 768M or 1G (empty: no limit); past it the check stops with exit code 4."),
)

# Key of `FixContext.parameters` telling a renaming fixer whether public names may change (`[jccs] rename_public`,
# plan 37 HARDEN-02); every fixer receives it, False when absent.
RENAME_PUBLIC_PARAMETER: str = "rename_public"

# Keys of the `[addons]` section of the project (plan 18, section 7.2).
ADDONS_KEYS: tuple[ArgumentSpec, ...] = (
    ArgumentSpec("enable", ArgumentType.LIST, default=(), description="Addons this project needs, as name or name with PEP 440 constraints (python>=1.0). A missing addon stops the run."),
)

# Keys of the `[addons]` section of the global config: addons never loaded on this machine (plan 18, section 7.4).
GLOBAL_ADDONS_KEYS: tuple[ArgumentSpec, ...] = (
    ArgumentSpec("disable", ArgumentType.LIST, default=(), description="Addons never loaded on this machine, whatever the projects enable."),
)

# Section of `jccs.ini` giving the language of files whose kind is ambiguous or unknown (plan 20, section 3.3).
FILES_SECTION: str = "files"

# Value of a `[files]` entry that makes the matching files `other` for every language (LANG-12).
FILES_NONE: str = "none"

# Runs kept per project in the history when no config sets `[history] limit` (plan 13, section 3.4).
DEFAULT_HISTORY_LIMIT: int = 500

# Keys of the `[history]` section (history store). The limit has no default in the file, so that an unset project
# value lets the global config decide.
HISTORY_KEYS: tuple[ArgumentSpec, ...] = (
    ArgumentSpec("limit", ArgumentType.INT, default=None, minimum=10, maximum=100000, description=f"Runs kept per project in the history, oldest removed first (not set: the global config, else {DEFAULT_HISTORY_LIMIT})."),
)

# Keys of the `[paths]` section (relative to the .JCCS directory).
PATHS_KEYS: tuple[ArgumentSpec, ...] = (
    ArgumentSpec("rules_dir", ArgumentType.STR, default="rules", description="Directory of custom rules (<category>/<name>.ini)."),
)

# Keys of the `[rules]` section (rule selection).
RULES_KEYS: tuple[ArgumentSpec, ...] = (
    ArgumentSpec("enable", ArgumentType.LIST, default=(), description="Selectors enabled on top of the stable rules (preview rules included)."),
    ArgumentSpec("disable", ArgumentType.LIST, default=(), description="Selectors disabled (a selector may name one check: C-L1:check_id)."),
    ArgumentSpec("custom_prefix", ArgumentType.STR, default=DEFAULT_CUSTOM_PREFIX, description="Prefix every code of a custom rule starts with."),
)

# Keys of the `[rulesets]` section: the ruleset of each language (plan 22, section 5.2). No default in the file: an
# unset language uses its default set.
RULESETS_KEYS: tuple[ArgumentSpec, ...] = tuple(
    ArgumentSpec(language, ArgumentType.STR, default=None, description=f"Ruleset of the {language} files (not set: the default set of the language).")
    for language in VANILLA_LANGUAGES
)

# Universal keys of a `[rule:<id>]` section, besides the rule arguments and `check.<id>.*` keys.
RULE_SETTING_KEYS: tuple[ArgumentSpec, ...] = (
    ArgumentSpec("enabled", ArgumentType.BOOL, description="Force the rule on or off."),
    ArgumentSpec("suppressible", ArgumentType.BOOL, description="false: inline directives never suppress this rule (cannot make a non-suppressible rule suppressible)."),
    ArgumentSpec("severity", ArgumentType.ENUM, choices=tuple(level.value for level in SeverityLevel), description="Severity of the rule."),
    ArgumentSpec("include", ArgumentType.LIST, default=(), item_type=ArgumentType.GLOB, description="Only check files matching these globs."),
    ArgumentSpec("exclude", ArgumentType.LIST, default=(), item_type=ArgumentType.GLOB, description="Never check files matching these globs."),
)

# Keys of a `check.<check_id>.<key>` entry of a `[rule:<id>]` section.
CHECK_SETTING_KEYS: tuple[ArgumentSpec, ...] = (
    ArgumentSpec("enabled", ArgumentType.BOOL, description="Turn one check on or off."),
    ArgumentSpec("severity", ArgumentType.ENUM, choices=tuple(level.value for level in SeverityLevel), description="Severity of one check."),
)

# Keys of an `[override:<glob>]` section.
OVERRIDE_KEYS: tuple[ArgumentSpec, ...] = (
    ArgumentSpec("enable", ArgumentType.LIST, default=(), description="Selectors enabled for matching files."),
    ArgumentSpec("disable", ArgumentType.LIST, default=(), description="Selectors disabled for matching files."),
)

# Keys of the `[limits]` section: tolerated findings per severity, past which an external grader (the Epitech
# automated tests) rejects the project (plan 05, section 4.6). An empty value means no limit.
LIMITS_KEYS: tuple[ArgumentSpec, ...] = (
    ArgumentSpec("name", ArgumentType.STR, default="", description="Name of the grader the limits come from, shown in the verdict (e.g. Epitech TA)."),
    ArgumentSpec("fatal", ArgumentType.INT, default=None, minimum=0, description="Fatal findings tolerated (not set: no limit)."),
    ArgumentSpec("major", ArgumentType.INT, default=None, minimum=0, description="Major findings tolerated (not set: no limit)."),
    ArgumentSpec("minor", ArgumentType.INT, default=None, minimum=0, description="Minor findings tolerated (not set: no limit)."),
    ArgumentSpec("info", ArgumentType.INT, default=None, minimum=0, description="Info findings tolerated (not set: no limit)."),
)

# Values of `[suppressions] unused`: the severity of `jccs/unused-suppression`, or `off` (plan 25, section 10.1).
SUPPRESSION_UNUSED_CHOICES: tuple[str, ...] = ("off", "info", "minor", "major")

# Value of `[suppressions] native` that honours every native tool the enabled addons declare, and the one for none.
SUPPRESSION_NATIVE_ALL: str = "all"
SUPPRESSION_NATIVE_NONE: str = "none"

# Keys of the `[suppressions]` section (plan 25, section 10.1), project-only: they change the verdict. No default in
# the file: an unset key keeps the behaviour of a project without the section (allow, every native tool, info).
SUPPRESSIONS_KEYS: tuple[ArgumentSpec, ...] = (
    ArgumentSpec("policy", ArgumentType.ENUM, default=None, choices=("allow", "require-reason", "forbid"), description="Which inline directives are honoured (not set: allow)."),
    ArgumentSpec("native", ArgumentType.LIST, default=None, description="Native tools honoured: tool names, all or none (not set: all)."),
    ArgumentSpec("unused", ArgumentType.ENUM, default=None, choices=SUPPRESSION_UNUSED_CHOICES, description="Severity of jccs/unused-suppression, or off (not set: info)."),
)

# Default seconds between two polls of `jccs watch` (plan 14, section 4.1).
WATCH_DEFAULT_INTERVAL: float = 0.5

# Default quiet seconds before `jccs watch` re-runs after a change (plan 14, section 2.4).
WATCH_DEFAULT_DEBOUNCE: float = 0.2

# Keys of the `[watch]` section (plan 05, section 4.7), in the project and the global config. No default in the file,
# so that an unset project value lets the global config decide; `--on-change` has no key (values are never executed).
WATCH_KEYS: tuple[ArgumentSpec, ...] = (
    ArgumentSpec("interval", ArgumentType.FLOAT, default=None, minimum=0.1, maximum=10, description=f"Seconds between two polls of jccs watch (not set: {WATCH_DEFAULT_INTERVAL})."),
    ArgumentSpec("debounce", ArgumentType.FLOAT, default=None, minimum=0, maximum=5, description=f"Quiet seconds before jccs watch re-runs after a change (not set: {WATCH_DEFAULT_DEBOUNCE})."),
    ArgumentSpec("clear", ArgumentType.BOOL, default=None, description="Whether jccs watch clears the screen before each run (not set: true)."),
    ArgumentSpec("notify", ArgumentType.BOOL, default=None, description="Whether jccs watch sends desktop notifications (not set: false)."),
    ArgumentSpec("notify_on", ArgumentType.ENUM, default=None, choices=tuple(item.value for item in NotifyOn), description="When jccs watch notifies (not set: change)."),
)

# Name of the limits in the verdict when `[limits] name` is not set.
DEFAULT_LIMITS_NAME: str = "limits"

# Fixed sections and their keys.
FIXED_SECTIONS: MappingProxyType[str, tuple[ArgumentSpec, ...]] = MappingProxyType({
    "jccs": JCCS_KEYS,
    "paths": PATHS_KEYS,
    "rules": RULES_KEYS,
    "rulesets": RULESETS_KEYS,
    "addons": ADDONS_KEYS,
    "history": HISTORY_KEYS,
    "limits": LIMITS_KEYS,
    "watch": WATCH_KEYS,
    "suppressions": SUPPRESSIONS_KEYS,
})

# Sections of `jccs.ini` added by a schema version, with the first `[jccs] version` that accepts them.
CONFIG_SECTION_SCHEMAS: MappingProxyType[str, int] = MappingProxyType({"limits": 2, "watch": 2, "rulesets": 3, "addons": 3, "files": 3, "suppressions": 4})

# Keys of the `[jccs]` section of the global config (personal keys only: verdict keys stay project-only, plan 05).
GLOBAL_JCCS_KEYS: tuple[ArgumentSpec, ...] = tuple(spec for spec in JCCS_KEYS if spec.name in ("history", "max_memory"))

# Theme of `jccs ui` when neither `--theme` nor `[ui] theme` names one (plan 17 section 8.1).
UI_DEFAULT_THEME: str = "jccs-dark"

# Themes `jccs ui --theme` accepts (plan 17 section 8.1): the JCCS themes, then the built-in themes of the pinned
# Textual (UI_DEPENDENCIES). Shell completion offers them without importing Textual; a JarTest keeps the list equal to
# the themes the UI registers.
UI_THEME_NAMES: tuple[str, ...] = (
    "jccs-dark", "jccs-light", "jccs-high-contrast", "jccs-ansi",
    "textual-dark", "textual-light", "nord", "gruvbox", "catppuccin-mocha", "dracula", "tokyo-night", "monokai",
    "flexoki", "catppuccin-latte", "catppuccin-frappe", "catppuccin-macchiato", "solarized-light", "solarized-dark",
    "rose-pine", "rose-pine-moon", "rose-pine-dawn", "atom-one-dark", "atom-one-light", "ansi-dark", "ansi-light",
)

# Symbol sets of `jccs ui` (`[ui] symbols`, ui/03 section 3.10): auto picks ascii on non-UTF-8 terminals.
UI_SYMBOL_SETS: tuple[str, ...] = ("auto", "unicode", "ascii")

# Keys of the `[ui]` section of the global config (plan 05 section 12.2, ui/01 and ui/03). No default in the file:
# an unset key keeps the built-in behaviour.
UI_KEYS: tuple[ArgumentSpec, ...] = (
    ArgumentSpec("theme", ArgumentType.STR, default=None, description=f"Colour theme of jccs ui (not set: {UI_DEFAULT_THEME})."),
    ArgumentSpec("mouse", ArgumentType.BOOL, default=None, description="Whether jccs ui uses the mouse (not set: true)."),
    ArgumentSpec("keys", ArgumentType.STR, default=None, description="Custom key bindings of jccs ui, as action:key pairs separated by commas."),
    ArgumentSpec("bell", ArgumentType.BOOL, default=None, description="Whether jccs ui rings the bell on job failures and PASSED to FAILED (not set: false)."),
    ArgumentSpec("symbols", ArgumentType.ENUM, default=None, choices=UI_SYMBOL_SETS, description="Symbol set of jccs ui (not set: auto)."),
    ArgumentSpec("animations", ArgumentType.BOOL, default=None, description="Whether jccs ui animates drawers and scrolling (not set: true)."),
)

# File of the update state directory holding the notice line while a newer release is known (plan 35, NOTICE-02),
# read by the shell block and the prompt snippets.
NOTICE_FILE_NAME: str = "update-notice"

# Variable that turns the background update check off for one process (plan 35, NOTICE-09).
NO_UPDATE_CHECK_VARIABLE: str = "JCCS_NO_UPDATE_CHECK"

# Where the update notice shows (plan 35, NOTICE-04): the block of the shell start-up files, a line at the end of the
# output, or nowhere.
UPDATE_NOTICE_SHELL: str = "shell"
UPDATE_NOTICE_OUTPUT: str = "output"
UPDATE_NOTICE_OFF: str = "off"

# Keys of the `[update]` section of the global config (plan 35, NOTICE-09). `notice` has no default in the file: unset
# means not asked yet.
GLOBAL_UPDATE_KEYS: tuple[ArgumentSpec, ...] = (
    ArgumentSpec("check", ArgumentType.BOOL, default=True, description="Look for a new JCCS release once a day, in the background (false: never)."),
    ArgumentSpec("notice", ArgumentType.ENUM, default=None, choices=(UPDATE_NOTICE_SHELL, UPDATE_NOTICE_OUTPUT, UPDATE_NOTICE_OFF),
                 description="Where a new release is announced: shell (new terminals), output (end of jccs output) or off (not set: asked once)."),
)

# Sections and keys of the global config `~/.JCCS-global/config.ini` (plan 05, section 2).
GLOBAL_SECTIONS: MappingProxyType[str, tuple[ArgumentSpec, ...]] = MappingProxyType({
    "jccs": GLOBAL_JCCS_KEYS,
    "history": HISTORY_KEYS,
    "watch": WATCH_KEYS,
    "ui": UI_KEYS,
    "addons": GLOBAL_ADDONS_KEYS,
    "update": GLOBAL_UPDATE_KEYS,
})

# Prefix of per-rule sections.
RULE_SECTION_PREFIX: str = "rule:"

# Prefix of path-scoped override sections.
OVERRIDE_SECTION_PREFIX: str = "override:"

# Prefix of the settings section of an enabled addon (`[addon:python]`, plan 18 section 7.3).
ADDON_SECTION_PREFIX: str = "addon:"

# Prefix of per-check keys inside a `[rule:<id>]` section.
CHECK_KEY_PREFIX: str = "check."

# Built-in presets of `jccs init --preset` (plan 16, section 2): one `<name>.ini` file each.
BUILTIN_PRESETS_DIRECTORY: Path = INSTALL_ROOT / "sources" / "configs" / "presets"

# Folder of the global directory holding the presets written by the user (plan 16, section 2.4).
GLOBAL_PRESETS_DIRECTORY_NAME: str = "presets"

# Extension of a preset file.
PRESET_FILE_SUFFIX: str = ".ini"

# Section of a preset file that describes the preset; every other section is copied into `jccs.ini`.
PRESET_SECTION: str = "preset"

# Version of the preset format understood by this JCCS (`[preset] schema`; 2: qualified rule IDs and `[rulesets]`,
# plan 22; 3: `[suppressions]`, plan 25).
PRESET_SCHEMA_VERSION: int = 3

# Sections of a preset added by a preset schema version, with the first `[preset] schema` that accepts them.
PRESET_SECTION_SCHEMAS: MappingProxyType[str, int] = MappingProxyType({"suppressions": 3})

# Oldest preset format this JCCS reads: schema 1 is from JCCS 2.x and is refused with the migration guide (plan 22,
# SET-11).
MIN_PRESET_SCHEMA_VERSION: int = 2

# Name of a preset: lower-case letters, digits, `-` and `_`, starting with a letter or a digit.
PRESET_NAME_PATTERN: re.Pattern[str] = re.compile(r"[a-z0-9][a-z0-9_-]*")

# Value of `--preset` (and wizard answer) that means the built-in defaults, without any preset; no preset may use it.
NO_PRESET: str = "none"

# Built-in preset of `jccs init` when `--preset` is not given (plan 16, SETUP-38).
DEFAULT_PRESET: str = "epitech"

# Longest `extends` chain of a preset (the preset itself included); a longer chain is refused as a likely cycle.
PRESET_EXTENDS_DEPTH: int = 8

# Keys of the `[preset]` section of a preset file (plan 16, section 2.1).
PRESET_KEYS: tuple[ArgumentSpec, ...] = (
    ArgumentSpec("name", ArgumentType.STR, default="", description="Name of the preset; equals the file name without .ini."),
    ArgumentSpec("description", ArgumentType.STR, default="", description="What the preset is for, shown by --list-presets and the wizard."),
    ArgumentSpec("schema", ArgumentType.INT, default=PRESET_SCHEMA_VERSION, minimum=1, description="Version of the preset format."),
    ArgumentSpec("extends", ArgumentType.STR, default="", description="Preset applied first; this preset's values win over it."),
    ArgumentSpec("min_jccs_version", ArgumentType.STR, default="", description="Oldest JCCS version able to use the preset."),
)

# Directory or file marking the root of a git repository.
GIT_MARKER: str = ".git"

# First line of the generated .JCCS/.gitignore (a file starting with it is upgraded when entries are added).
PROJECT_GITIGNORE_HEADER: str = PROJECT_GITIGNORE.splitlines()[0]

# Characters starting a comment line of an INI file (configuration files, presets).
COMMENT_PREFIXES: tuple[str, ...] = ("#", ";")

# Section header line of an INI file: `[name]` at the start of a line (config editor, UI configuration drafts).
SECTION_HEADER_PATTERN: re.Pattern[str] = re.compile(r"\[([^\[\]]+)\]\s*")

# Indentation of the items of a multi-line list value written in a `jccs.ini`.
LIST_VALUE_INDENT: str = "    "


# ============================================================
# RESULT CACHE
# ============================================================


# Recorded runs the History section of the HTML report shows (plan 36, POLISH-07).
HTML_HISTORY_RUNS: int = 50

# Version of the `jsonl` report: the `schema_version` of its first line (plan 36, POLISH-16).
JSONL_SCHEMA_VERSION: int = 1

# Most finding rows of the `markdown` report; the others are counted under the table (a GitHub comment holds 65536
# characters).
MARKDOWN_MAX_ROWS: int = 200

# Version of the `review:` report of `check --report` (plan 36, POLISH-06).
REVIEW_SCHEMA_VERSION: int = 1

# Hidden text that marks the review comments of JCCS, so that a later run updates or removes them.
REVIEW_MARKER: str = "jccs-review"

# Most review comments one run posts; the other suggestions are summed up in the review body.
REVIEW_COMMENT_LIMIT: int = 30

# Version of the database layout and of the encoded entries; any change of either must increase it.
CACHE_SCHEMA_VERSION: int = 2

# Name of the database file inside the cache directory.
CACHE_FILE_NAME: str = "cache.sqlite"

# Environment variable that traces the result cache of a check on stderr when set to 1: one line per missed file with
# the reason, a summary, and the rows pruned on save (plan 36, POLISH-01).
DEBUG_CACHE_VARIABLE: str = "JCCS_DEBUG_CACHE"

# Most `facts` entries kept by the LRU pruning (two per file version: lexical names and file facts).
CACHE_MAX_FACT_ENTRIES: int = 50_000

# Most bytes of `facts` keys and data kept by the LRU pruning.
CACHE_MAX_FACT_BYTES: int = 64 * 1024 * 1024

# Most `files` entries kept by the LRU pruning (one per path, so deleted files are the ones that go).
CACHE_MAX_FILE_ENTRIES: int = 20_000

# Most bytes of `files` paths, keys and data kept by the LRU pruning.
CACHE_MAX_FILE_BYTES: int = 32 * 1024 * 1024

# Byte size of one row, by table, used by the pruning.
CACHE_ROW_SIZES: tuple[tuple[str, str, int, int], ...] = (
    ("facts", "length(CAST(key AS BLOB)) + length(CAST(data AS BLOB))", CACHE_MAX_FACT_ENTRIES, CACHE_MAX_FACT_BYTES),
    ("files", "length(CAST(path AS BLOB)) + length(CAST(key AS BLOB)) + length(CAST(data AS BLOB))", CACHE_MAX_FILE_ENTRIES, CACHE_MAX_FILE_BYTES),
)


# ============================================================
# FIXERS
# ============================================================


# Spaces per indentation level, and columns between two tab stops, of a ruleset without an indentation rule (the fixers
# read the indentation of the ruleset, `sources/fixers/model.py:IndentStyle`, plan 28 C8).
INDENT_WIDTH: int = 4

# Token kinds that end a physical line.
BREAK_KINDS: frozenset[TokenKind] = frozenset({TokenKind.NEWLINE, TokenKind.LINE_SPLICE})

# Marker git prints after a line that has no end of line.
NO_NEWLINE_MARKER: str = "\\ No newline at end of file\n"

# Number of journals kept; older ones are deleted when a new one is created (plan 07, FIX-05).
JOURNAL_RETENTION: int = 5

# `--rollback` value meaning the most recent journal.
LATEST_JOURNAL: str = "latest"

# Answers of the interactive question (plan 07, section 12.3).
ANSWER_YES: str = "y"
ANSWER_NO: str = "n"
ANSWER_ALL: str = "A"
ANSWER_FILE: str = "a"
ANSWER_QUIT: str = "q"

# Manifest file of a journal.
JOURNAL_MANIFEST_NAME: str = "manifest.json"

# Directory holding the original files inside a journal.
JOURNAL_ORIGINALS_DIRECTORY: str = "originals"

# Vanilla fixers no rule names: they fix an internal `jccs/*` diagnostic (plan 25, section 9.4: the unused-directive
# fixer of `jccs/unused-suppression`).
INTERNAL_FIXER_KINDS: frozenset[str] = frozenset({"remove_unused_suppression"})

# `fix.kind` of the unsafe fixer that removes unused JCCS directives (plan 25, section 9.4).
UNUSED_SUPPRESSION_FIXER: str = "remove_unused_suppression"

# Languages of each vanilla fixer (plan 21, REG-11), kept here free of imports like the names: the text fixers work on
# the lines of any file, the layout and comment template fixers read the C syntax tree. JT_FIXERS_JCCS_Registry checks
# that it equals the `languages` of `sources/fixers/registry.py:FIXERS`.
VANILLA_FIXER_LANGUAGES: Mapping[str, tuple[str, ...]] = MappingProxyType({
    "remove_unused_suppression": ("*",),
    "strip_trailing_whitespace": ("*",),
    "remove_leading_blank_lines": ("*",),
    "trim_trailing_blank_lines": ("*",),
    "ensure_final_newline": ("*",),
    "normalize_line_endings": ("*",),
    "indent_with_spaces": ("*",),
    "round_indentation": ("*",),
    "indent_directive": ("c",),
    "fix_spacing": ("c",),
    "place_braces": ("c",),
    "separate_functions": ("c",),
    "blank_after_declarations": ("c",),
    "remove_blank_line": ("*",),
    "insert_function_comment": ("c",),
    "insert_variable_comment": ("c",),
    "insert_file_header": ("c",),
    "comment_conditional": ("c",),
    "insert_kernel_doc": ("c",),
    "insert_epitech_header": ("c", "make"),
    "split_statements": ("c",),
    "reindent_line": ("c",),
    "indent_with_tabs": ("c",),
    "close_token_gap": ("c",),
    "column_one": ("c",),
    "void_parameter_list": ("c",),
    "split_declaration": ("c",),
    "fix_braces": ("c",),
    "prototype_form": ("c",),
    "kernel_alloc": ("c",),
    "macro_body": ("c",),
    "comment_sentences": ("c",),
    "insert_include_guard": ("c",),
    "rename_identifier": ("c",),
    "break_before_operator": ("c",),
    "join_else_if": ("c",),
    "join_continued_lines": ("c",),
    "reflow_block_comment": ("c",),
    "remove_modeline": ("c",),
    "header_file_name": ("c",),
    "replace_escape_e": ("c",),
    "bool_literals": ("c",),
    "split_comma_statement": ("c",),
    "kernel_macros": ("c",),
    "add_static": ("c",),
    "add_const": ("c",),
    "move_export": ("c",),
    "hoist_condition_assignment": ("c",),
    "hoist_declaration": ("c",),
    "place_form_feed": ("c",),
    "ternary_to_if": ("c",),
    "logic_to_if": ("c",),
    "split_assignments": ("c",),
    "move_declaration_up": ("c",),
    "split_record_declaration": ("c",),
    "move_body_comment": ("c",),
    "standard_keyword": ("c",),
    "define_to_enum": ("c",),
    "explicit_int": ("c",),
    "gnu_message_text": ("c",),
    "include_instead_of_declaration": ("c",),
    "warn_once": ("c",),
    "join_string": ("c",),
    "split_asm_template": ("c",),
})

# Context lines around each change of a fix: diffs (plan 07, section 4), `check -i` and the fix session hunks.
FIX_CONTEXT_LINES: int = 3

# How a tab is shown in a hunk, so that a fix changing tabs into spaces is visible (`check -i`, fix session).
TAB_MARK: str = "→   "

# Name of the default proof of a safe fix, which every verifier checks: it needs no per-fix check.
WHITESPACE_PROOF: str = "whitespace_only"

# Name of the proof of the fixers that declare `proves_comments_only` without naming their proofs.
COMMENTS_ONLY_PROOF: str = "comments_only"

# Name recorded on a fallback fix that passed `Fixer.fallback_proof` (plan 28, C4).
FALLBACK_PROOF: str = "fallback_proof"

# Name of the stream proof of joined continuation lines (plan 28, V-10): line splices are dropped, and the space
# before a directive token is read through them (`#define A 1 + \` then `    2` states a space before `2`, like the
# joined `#define A 1 + 2`; `#define F\` then `(x)` states none, like `#define F(x)`).
SPLICE_PROOF: str = "splice_only"

# Token kinds of the gap between two significant tokens that `splice_only` reads through.
SPLICE_GAP_KINDS: frozenset[TokenKind] = frozenset({TokenKind.WHITESPACE, TokenKind.LINE_SPLICE})

# Nodes whose body may be a block of one statement that `same_tree_modulo_braces` flattens, by the field of the body.
BRACE_BODY_FIELDS: dict[NodeKind, tuple[str, ...]] = {
    NodeKind.IF_STATEMENT: ("consequence", "alternative"),
    NodeKind.WHILE_STATEMENT: ("body",),
    NodeKind.FOR_STATEMENT: ("body",),
    NodeKind.DO_STATEMENT: ("body",),
}

# Nodes that `same_declarations` compares declarator by declarator.
DECLARATION_NODE_KINDS: frozenset[NodeKind] = frozenset({NodeKind.DECLARATION, NodeKind.FIELD_DECLARATION})

# Tokens `do_while_body` adds before a macro body.
DO_WHILE_OPENING: tuple[str, ...] = ("do", "{")

# Tokens `do_while_body` adds after a macro body (a `;` is added first when the body does not end with one).
DO_WHILE_CLOSING: tuple[str, ...] = ("}", "while", "(", "0", ")")


# ============================================================
# ENGINE
# ============================================================


# Longest time given to git to list the files of a repository, in seconds.
GIT_TIMEOUT: float = 30.0

# Steps of the progress of a check (`sources/engine/progress.py`), in run order: the configuration, the addons, the
# rules and the plan are prepared, the files of the project are loaded from disk, hashed and looked up in the result
# cache, the project context is built from the files, the C files are read (tokens and typedef names) then parsed, the
# cached results are read, every file to analyse is checked (with workers, their results are then collected), the new
# results are saved in the cache, the checks that span files (project rules) run, the findings are finished
# (suppressions, fingerprints), the report is written and the run is recorded in the history.
PROGRESS_CONFIGURING: str = "Configuring"
PROGRESS_LOADING: str = "Loading"
PROGRESS_INDEXING: str = "Indexing"
PROGRESS_CONTEXT: str = "Building context"
PROGRESS_READING: str = "Reading"
PROGRESS_PARSING: str = "Parsing"
PROGRESS_CACHE_READ: str = "Reading cache"
PROGRESS_CHECKING: str = "Checking"
PROGRESS_COLLECTING_RESULTS: str = "Collecting results"
PROGRESS_CACHE_WRITE: str = "Saving cache"
PROGRESS_PROJECT_RULES: str = "Checking project rules"
PROGRESS_FINISHING: str = "Finishing"
PROGRESS_REPORT: str = "Writing report"
PROGRESS_HISTORY: str = "Recording history"

# Units counted by the progress steps (`CheckProgress.unit`): files by default.
PROGRESS_FILE_UNIT: str = "file"
PROGRESS_CHECK_UNIT: str = "check"
PROGRESS_FINDING_UNIT: str = "finding"
PROGRESS_REPORT_UNIT: str = "report"
PROGRESS_RUN_UNIT: str = "run"
PROGRESS_STEP_UNIT: str = "step"

# Steps of PROGRESS_CONFIGURING: configuration and addons, rule catalog, plan, then the files to load (plan 36).
CONFIGURING_STEPS: int = 3

# Files decoded between two progress updates of PROGRESS_CONTEXT.
CONTEXT_BATCH: int = 100

# Findings fingerprinted between two progress updates of PROGRESS_FINISHING (a report per finding would cost more than
# the step).
PROGRESS_FINDING_BATCH: int = 2000

# Step of the progress of `check --fix` (`fix_project`): after PROGRESS_COLLECTING, the files with fixes of one file are
# fixed, then the groups of multi-file fixes, then the fixed contents are checked again (PROGRESS_CHECKING); from the
# second pass on, the step names its pass (PROGRESS_PASS).
PROGRESS_FIXING: str = "Fixing"

# Step of the progress of `check --fix` before PROGRESS_FIXING: the fixes of the diagnostics are proposed and proved,
# counted by file with fixable diagnostics.
PROGRESS_COLLECTING: str = "Collecting fixes"
PROGRESS_PASS: str = "{step} (pass {number})"

# Unit counted by the progress of the groups of multi-file fixes of a pass (`CheckProgress.unit`).
PROGRESS_FIX_GROUP: str = "fix group"

# Below this forecast duration of a run, in seconds, `--parallel auto` checks every file in the main process: forking
# the workers would cost more than it saves (plan 26, section 5.1).
PARALLEL_MIN_SECONDS: float = 2.0

# Below this number of analysed files of a checked language, `--parallel auto` runs serial (plan 26, section 5.1).
PARALLEL_MIN_FILES: int = 50

# Batches of files the process pool cuts per worker (plan 26, section 5.2): the files are sorted largest first and
# cut into batches of about the same size in bytes, so that the last batches are small and no worker waits alone on
# a long file at the end.
POOL_BATCHES_PER_WORKER: int = 4

# Cost of one file in the batch sizes of the pool, in bytes, added to its size: a file costs a check run per check
# whatever its size.
POOL_FILE_OVERHEAD_BYTES: int = 1024

# Rule and check named by the `jccs/internal-error` of the files a crashed worker process did not finish.
POOL_CHECK_RULE: str = "jccs"
POOL_CHECK_ID: str = "pool"

# JCCS modules the forkserver of `jccs ui` imports once at start (plan 26, section 5.3), so that its workers start with
# the engine, the catalog, the frontends and what a check imports on its way already loaded; the modules of the
# installed addons are added by `run_ui`.
FORKSERVER_PRELOAD: tuple[str, ...] = (
    "sources.engine.api",
    "sources.engine.pool",
    "sources.fixers.base",
    "sources.insights.store",
    "sources.languages.registry",
    "sources.languages.make.frontend",
    "sources.languages.view",
)


# ============================================================
# OUTPUTS
# ============================================================


# Characters XML 1.0 cannot contain, even escaped (replaced by U+FFFD).
INVALID_XML_CHARACTERS: re.Pattern[str] = re.compile("[^\t\n\r -퟿-�\U00010000-\U0010ffff]")

# Severity names, from the most to the least severe (report order of the totals).
SEVERITY_ORDER: tuple[SeverityLevel, ...] = (SeverityLevel.FATAL, SeverityLevel.MAJOR, SeverityLevel.MINOR, SeverityLevel.INFO)

# Severity values, from the most to the least severe (rule pickers, charts).
SEVERITY_NAMES: tuple[str, ...] = tuple(level.value for level in SEVERITY_ORDER)

# Severity values, from the least to the most severe (`--min-severity` and `--fail-on` pickers, stats rows).
SEVERITY_NAMES_ASCENDING: tuple[str, ...] = tuple(reversed(SEVERITY_NAMES))

# Console level: per-file findings, review items, per-rule summary and result.
LEVEL_NORMAL: int = 0

# Console level (`-s`): per-rule summary and result.
LEVEL_SILENT: int = 1

# Console level (`--super-silent`): result line only.
LEVEL_SUPER_SILENT: int = 2

# Console level (`--extreme-silent`): nothing.
LEVEL_EXTREME_SILENT: int = 3


# ============================================================
# INSIGHTS (status, history)
# ============================================================

# Environment variable naming the global directory (tests, CI, read-only homes); it MUST be absolute (plan 13, 2.1).
GLOBAL_DIRECTORY_VARIABLE: str = "JCCS_GLOBAL_DIR"

# Global config file, in the global directory (plan 05, section 2).
GLOBAL_CONFIG_FILE_NAME: str = "config.ini"

# History database, in the global directory (plan 13, section 3); 3.0.0 starts a new file, rule IDs changed (plan 22,
# SET-12).
HISTORY_FILE_NAME: str = "history-3.sqlite"

# Files SQLite keeps next to a database in WAL mode; it creates them with the mode of the database, so a store that was
# read-only once keeps read-only ones (`jccs doctor` `global.history`, found by the incident replays of plan 29).
SQLITE_SIDECAR_SUFFIXES: tuple[str, ...] = ("-wal", "-shm")

# History database of JCCS 2.x, kept on disk and never read (plan 22, SET-12).
LEGACY_HISTORY_FILE_NAME: str = "history.sqlite"

# Schema version of the history database this JCCS writes and reads (3: `runs.rulesets`, plan 13, INS-25; 4:
# `runs.suppressed`, plan 25, section 7.6; 5: `runs.rules`, plan 36, POLISH-10).
SCHEMA_VERSION: int = 5

# Note `history` prints while the project has no run in the new store and the 2.x store exists (plan 22, section 9).
HISTORY_RESTART_NOTE: str = "History starts again with JCCS 3.0.0 (rule IDs changed); 2.x runs are kept in {path}."

# Colour of the value part of the badge and its shields.io name, by grade (plan 13, section 7.5).
GRADE_COLOURS: dict[str, tuple[str, str]] = {
    "A": ("#4c1", "brightgreen"),
    "B": ("#97ca00", "green"),
    "C": ("#a4a61d", "yellowgreen"),
    "D": ("#dfb317", "yellow"),
    "E": ("#fe7d37", "orange"),
    "F": ("#e05d44", "red"),
}

# Version of the `history --json` output contract (plan 13, section 9.5; 3: `suppressed`, plan 25; 4: `rules`, plan 36,
# POLISH-10).
HISTORY_SCHEMA_VERSION: int = 4

# Sections whose rows have a density column.
STATS_DENSITY_SECTIONS: frozenset[StatsSection] = frozenset({StatsSection.FILE, StatsSection.DIRECTORY})

# Name of the Directories row of the files at the project root (`jccs stats`, Insights > Stats).
STATS_ROOT_DIRECTORY: str = "."

# How the rows of the files at the project root are named in the Directories section.
STATS_ROOT_LABEL: str = "(root)"

# Title of each `jccs stats` section (plan 13 section 8.1).
STATS_SECTION_TITLES: dict[StatsSection, str] = {
    StatsSection.RULE: "Top rules",
    StatsSection.FILE: "Top files",
    StatsSection.CATEGORY: "Categories",
    StatsSection.RULESET: "Rulesets",
    StatsSection.LANGUAGE: "Languages",
    StatsSection.DIRECTORY: "Directories",
    StatsSection.SEVERITY: "Severities",
}

# Singular and plural noun of the rows of each section, for the "without failing findings" line.
STATS_SECTION_NOUNS: dict[StatsSection, tuple[str, str]] = {
    StatsSection.RULE: ("rule", "rules"),
    StatsSection.FILE: ("file", "files"),
    StatsSection.CATEGORY: ("category", "categories"),
    StatsSection.RULESET: ("ruleset", "rulesets"),
    StatsSection.LANGUAGE: ("language", "languages"),
    StatsSection.DIRECTORY: ("folder", "folders"),
    StatsSection.SEVERITY: ("severity", "severities"),
}

# Rows `history` shows when --limit is not given (without --graph); also the default range of Insights > History.
DEFAULT_HISTORY_ROWS: int = 20


# ============================================================
# INTEGRATIONS (git, shell prompt, update)
# ============================================================


# Seconds after which the prompt marks a status as stale (plan 14, section 5.2).
STALE_AFTER_SECONDS: int = 3600

# Name around the mark of the segment, so the segment says it comes from JCCS: `JCCS(✘ 12)`.
SEGMENT_LABEL: str = "JCCS"

# Segment texts of each symbol set. Nerd glyphs are Font Awesome code points of Nerd Fonts (check, times, warning,
# clock).
SYMBOL_SETS: MappingProxyType[PromptSymbols, SymbolSet] = MappingProxyType({
    PromptSymbols.UNICODE: SymbolSet("✔", "✘", "!", "~", " ⬆"),
    PromptSymbols.ASCII: SymbolSet("+", "x", "!", "~", " ^"),
    PromptSymbols.NERD: SymbolSet("\uf00c", "\uf00d", "\uf071", " \uf017", " \uf062"),
})

# Install methods (build_info sources, plan 12).
METHOD_GIT: str = "git"

METHOD_RELEASE: str = "github-release"

# Install method of the portable archive `jccs-<version>-linux-x86_64.tar.gz` (plan 33, ARCH-06): a folder with the
# launcher `bin/jccs` and an embedded CPython in `python/`.
METHOD_ARCHIVE: str = "archive"

# Launcher of the archive, relative to its folder, and the folder of its embedded CPython (plan 33, section 3).
ARCHIVE_LAUNCHER: str = "bin/jccs"
ARCHIVE_PYTHON_DIRECTORY: str = "python"

# Machine names of the archive assets, by `platform.machine()` (plan 33: Linux x86_64 only).
ARCHIVE_MACHINES: MappingProxyType[str, str] = MappingProxyType({"x86_64": "x86_64", "amd64": "x86_64"})

# PyPI distribution of JCCS (plan 12, DIST-02).
DISTRIBUTION_NAME: str = "jarbin-c-coding-style"

# GitHub repository of JCCS (owner/name).
GITHUB_REPOSITORY: str = "Jarjarbin06/Jarbin-C-Coding-Style"

DEFAULT_PYPI_URL: str = "https://pypi.org/pypi"

DEFAULT_GITHUB_API_URL: str = "https://api.github.com"

DEFAULT_GITHUB_RAW_URL: str = "https://raw.githubusercontent.com"

# Directory of the binaries kept for `--rollback` (GitHub release installs).
BACKUP_DIRECTORY_NAME: str = "backups"

# Start of the script line that lists the addons a completion script was generated with (plan 18, section 11.9).
ADDONS_HEADER: str = "# Addons: "

# Installers of a PyPI install (`jccs update`, `jccs addons --install`, `jccs ui` install hints).
INSTALLER_PIP: str = "pip"
INSTALLER_PIPX: str = "pipx"
INSTALLER_UV: str = "uv"

# Files pipx and uv write at the root of the environment they create: they name the installer whatever `PIPX_HOME`
# or `UV_TOOL_DIR` moved it to (`detect_install`, found by the install matrix of plan 29).
PIPX_METADATA_FILE: str = "pipx_metadata.json"
UV_TOOL_RECEIPT_FILE: str = "uv-receipt.toml"

# Where pipx keeps its virtual environments and its command links, and the variables that move them
# (`jccs doctor` check `install.pipx`, IDEAS 8.3).
PIPX_HOME_VARIABLE: str = "PIPX_HOME"
PIPX_BIN_DIR_VARIABLE: str = "PIPX_BIN_DIR"
PIPX_DEFAULT_HOME: str = ".local/share/pipx"
PIPX_DEFAULT_BIN_DIR: str = ".local/bin"

# Optional extra of `jccs ui`, and the module that tells whether it is installed (plan 12 section 3.4, DIST-09).
UI_EXTRA_MODULE: str = "textual"

# `--changed-only` value selecting the files staged in the index (git hooks).
STAGED_REF: str = ":staged"

# `--pin` value that removes the pin and installs the latest version of the channel (also the UI pin picker).
PIN_LATEST: str = "latest"


# ============================================================
# SUBCOMMANDS
# ============================================================


# `check` flags declared by the CLI specification but not implemented yet (decision of 2026-12-01).
UNAVAILABLE_FLAGS: tuple[str, ...] = ()

# Bytes read at once from standard input (`--stdin`, `--stdin-filelist`).
STDIN_CHUNK_BYTES: int = 65536

# Largest `--stdin` buffer read (plan 37, HARDEN-47); the engine then applies `max_file_size` to it like to a file.
STDIN_MAX_BYTES: int = 64 * 1024 * 1024

# Largest baseline file read (`--baseline`, `[jccs] baseline`; plan 37, HARDEN-47): about 600 000 findings.
BASELINE_MAX_BYTES: int = 128 * 1024 * 1024

# Seconds between two samples of the memory watchdog (plan 38, MEM-08).
MEMORY_SAMPLE_SECONDS: float = 0.1

# Share of the budget at which the watchdog stops the run (plan 38, MEM-08).
MEMORY_STOP_RATIO: float = 0.95

# Estimated memory of the parent process of a check before any file (interpreter, rules, configuration).
MEMORY_BASE_BYTES: int = 96 * 1024 ** 2

# Estimated memory of one worker process of a check before its files (plan 38, MEM-08).
WORKER_BASE_BYTES: int = 64 * 1024 ** 2

# Budget used without `max_memory` to choose the worker count of `-p auto` (plan 38, MEM-08: the 1 GB goal), with no
# watchdog and no refusal.
DEFAULT_MEMORY_GOAL: int = 1024 ** 3

# Estimated bytes of tokens per byte of C source (plan 38, MEM-01; measured on redis `ziplist.c`: 100 KB of source,
# 4.6 MB of tokens).
TOKEN_BYTES_PER_SOURCE_BYTE: int = 46

# Largest estimated size of the tokens a project context keeps from its lex pass for the parse pass and the checks
# (plan 38, MEM-01, counted in the memory budget).
CONTEXT_TOKEN_CACHE_BYTES: int = 64 * 1024 * 1024

# Estimated bytes of a C unit (tokens, tree, index and facts) per byte of source (plan 38, MEM-01; measured on redis
# `ziplist.c`: 100 KB of source, about 9.5 MB of unit).
UNIT_BYTES_PER_SOURCE_BYTE: int = 95

# Estimated peak bytes of the analysis of one file per byte of its source (plan 38, MEM-08: the unit, the tokens and
# the temporary objects while it is built; measured on a C file of 1.6 MB, 440 MB against 96 MB of base).
FILE_PEAK_BYTES_PER_SOURCE_BYTE: int = 220

# Largest estimated size of the units of the checked files that a project context keeps from its parse pass for their
# checks (plan 38, MEM-01): a project that fits is parsed once, a larger one parses the others again for their checks.
CONTEXT_UNIT_KEEP_BYTES: int = 256 * 1024 * 1024

# Estimated bytes of the text, lines and line starts decoded from one byte of a file (plan 38, MEM-03: a `Line`
# object per line, the text and the offsets).
DERIVED_BYTES_PER_SOURCE_BYTE: int = 12

# Largest estimated size of the text and lines of the lazy files kept after use (plan 38, MEM-03).
DERIVED_SOURCE_BYTES: int = 32 * 1024 * 1024

# Units a check keeps when its context does not keep them all (plan 38, MEM-01): the most recent ones, for the rules
# that read the unit of another file several times.
CONTEXT_UNITS_KEPT: int = 4

# Mode of a new report or output file before the umask (plan 37, HARDEN-30): a normal file, not a private one.
NEW_FILE_MODE: int = 0o666

# Largest `--stdin-filelist` input, in bytes and in paths (plan 37, HARDEN-47).
FILELIST_MAX_BYTES: int = 64 * 1024 * 1024
FILELIST_MAX_PATHS: int = 1_000_000

# Byte order marks of the wide text encodings a source file may be saved in, longest first (plan 37, HARDEN-12).
WIDE_ENCODING_BOMS: tuple[tuple[bytes, str], ...] = (
    (b"\xff\xfe\x00\x00", "UTF-32"), (b"\x00\x00\xfe\xff", "UTF-32"), (b"\xff\xfe", "UTF-16"), (b"\xfe\xff", "UTF-16"),
)

# Language and file suffixes of each official addon, known without loading it: the languages a run skips when the
# addons a project enables are disabled, and how their files are counted (plan 37, HARDEN-15).
OFFICIAL_ADDON_LANGUAGES: Mapping[str, tuple[str, ...]] = MappingProxyType({
    "python": (".py", ".pyi"), "cpp": (".cpp", ".hpp", ".cc", ".hh", ".cxx"), "typescript": (".ts", ".tsx", ".mts", ".cts"),
})

# Tokens and units the fix engine keeps by content, so a proof and its scoped comparison share one analysis (plan 37,
# HARDEN-44); plan 38 bounds it in bytes.
ANALYSIS_CACHE_ENTRIES: int = 8

# Deepest nesting of expressions, blocks and initializers the C parser follows; a deeper construct is a parse error
# of its region (plan 37, HARDEN-07; about 6 Python frames per level, under the default recursion limit of 1000).
PARSE_DEPTH_LIMIT: int = 100

# Value of `--output` / `--report` meaning standard output.
STDOUT_PATH: str = "-"

# JSON Schema of the `check --format json` report (plan 08, section 4).
REPORT_SCHEMA_FILE: Path = INSTALL_ROOT / "sources" / "outputs" / "json" / "report.schema.json"

# JSON Schemas of `jccs doctor --json` and `jccs explain --json` (plan 16 §4.5, plan 15 §7; plan 36, POLISH-14).
DOCTOR_SCHEMA_FILE: Path = INSTALL_ROOT / "sources" / "outputs" / "json" / "doctor.schema.json"
EXPLAIN_SCHEMA_FILE: Path = INSTALL_ROOT / "sources" / "outputs" / "json" / "explain.schema.json"

# Suite of the self-test shipped with the program (plan 11, section 8).
SELFTEST_SUITE: str = "selftest"

# Suite of the development JarTest suite (tests/, checkout only).
JARTEST_SUITE: str = "jartest"

# Test statuses.
STATUS_PASSED: str = "passed"

STATUS_FAILED: str = "failed"

STATUS_ERROR: str = "error"

STATUS_SKIPPED: str = "skipped"

# Indent of the nested rows of a text output (`stats` sections, `doctor` groups, `addons`, `explain` sections).
TEXT_INDENT: str = "  "

# Label of each self-test status (text report, System > Self-test table).
STATUS_LABELS: dict[str, str] = {STATUS_PASSED: "PASS", STATUS_FAILED: "FAIL", STATUS_ERROR: "ERROR", STATUS_SKIPPED: "SKIP"}


# ============================================================
# ADDONS
# ============================================================


# Origin of the registry entries of an addon (plan 21): `addon:<name>`.
ADDON_ORIGIN_PREFIX: str = "addon:"

# Environment variable listing addon source directories, `:`-separated (plan 18, section 3.3).
ADDON_PATH_VARIABLE: str = "JCCS_ADDON_PATH"

# Environment variable that disables every addon, like `--no-addons` (plan 18, section 7.4).
DISABLE_ADDONS_VARIABLE: str = "JCCS_DISABLE_ADDONS"

# Prefix of the distribution name of an addon: `jccs-<name>` (ADD-02).
DISTRIBUTION_PREFIX: str = "jccs-"

# Entry point group every addon distribution registers its manifest under (plan 18, section 3.1).
ADDON_ENTRY_POINT_GROUP: str = "jccs.addons"

# Manifest fields that hold lazy references, in the order `jccs addons --show` lists them.
REFERENCE_FIELDS: tuple[str, ...] = ("primitives", "fixers", "errors", "selftest")

# One requirement: an addon name and an optional list of specifiers (`python`, `cpp>=1.0,<2`).
ADDON_REQUIREMENT_PATTERN: re.Pattern[str] = re.compile(r"\s*(?P<name>[a-z][a-z0-9]*(-[a-z0-9]+)*)\s*(?P<specifiers>[<>=!~].*)?")


# ============================================================
# SETUP (init, doctor, info)
# ============================================================


# Mode of an executable file written by `jccs init` (git hook).
EXECUTABLE_MODE: int = 0o755

# State of an existing hook file, compared with the script `init` would write (plan 16, section 3.5).
HOOK_OWNED: str = "owned"
HOOK_SAME: str = "same"
HOOK_FOREIGN: str = "foreign"

# Version of the git hook script; written after HOOK_MARKER (`# jccs-hook: 1`).
HOOK_VERSION: int = 1

# Line of a pre-commit configuration that already holds the JCCS hook.
ENTRY_PATTERN: re.Pattern[str] = re.compile(r"^\s*(-\s*)?id:\s*jccs-check\s*(#.*)?$")

# `rev:` line of a repository entry of a pre-commit configuration.
REV_PATTERN: re.Pattern[str] = re.compile(r"^\s*(-\s*)?rev:\s*['\"]?([^'\"#\s]+)")

# Version of the `info --json` / `--plain` output contract (plan 02, section 6; 3: the `cache_key` query, plan 32).
INFO_SCHEMA_VERSION: int = 3

# Query flags of `info`, in display order (mutually exclusive).
QUERY_FLAGS: tuple[str, ...] = ("version", "author", "contact", "build", "rules_count", "schema", "config_path", "check_env", "license", "addons", "cache_key")

# Statuses of an environment check of `info --check-env`.
STATUS_OK: str = "ok"
STATUS_WARN: str = "warn"
STATUS_FAIL: str = "fail"

# Statuses of the addon lines of `info --check-env` (plan 18, section 11.5): an invalid or missing addon fails the
# check like STATUS_FAIL; a disabled one does not.
STATUS_DISABLED: str = "disabled"
STATUS_INVALID: str = "invalid"
STATUS_MISSING: str = "missing"

# Statuses of `info --check-env` that make the environment broken (exit 4).
FAILING_STATUSES: frozenset[str] = frozenset({STATUS_FAIL, STATUS_INVALID, STATUS_MISSING})

# State of `.JCCS/jccs.ini` before `init` runs.
CONFIG_ABSENT: str = "absent"
CONFIG_UNTOUCHED: str = "untouched"
CONFIG_EDITED: str = "edited"

# File of the fish prompt snippet, loaded by fish on its own (`conf.d`).
FISH_PROMPT_FILE: str = "~/.config/fish/conf.d/jccs-prompt.fish"

# Width of the status word of `jccs doctor` (text output, System > Doctor tree rows).
DOCTOR_STATUS_WIDTH: int = 9

# Step zsh users run after a completion repair or a new completion file (JCCS never deletes it).
ZCOMPDUMP_COMMAND: str = "rm -f ~/.zcompdump*"


# ============================================================
# DOCUMENTATION PAGES
# ============================================================


# Separator of breadcrumb items.
BREADCRUMB_SEPARATOR: str = " › "

# Maximum length of a prose line (docs/STYLE.md, "Text formatting").
DOCS_LINE_WIDTH: int = 120

# First line of every generated page (invisible once rendered); also how stale generated pages are recognised.
GENERATED_MARKER: str = "<!-- Generated by scripts/generate_docs.py from the code. Do not edit: run `make docs`. -->"

# Version written in the "Since" column of a flag or a rule that does not record the version that introduced it.
FIRST_VERSION: str = "2.0.0"


# ============================================================
# UI (terminal user interface)
# ============================================================


# Section of the addons and its key of the addons never loaded, in the global file (plan 18, section 7).
ADDONS_SECTION: str = "addons"
DISABLE_KEY: str = "disable"

# Columns of the Project > Addons table (ui/08 section 9).
ADDON_COLUMNS: tuple[str, ...] = ("Name", "Version", "Source", "API", "State", "Summary")

# Why every addon is off in a UI session started with `--no-addons` (the handler sets JCCS_DISABLE_ADDONS for every
# job, so both sources read the same here).
SESSION_DISABLED_REASON: str = f"jccs ui --no-addons or {DISABLE_ADDONS_VARIABLE}"

# Formats an export can copy to the clipboard instead of writing a file.
CLIPBOARD_FORMATS: frozenset[str] = frozenset({"text", "json", "github"})

# Largest text copied to the clipboard by an export (ui/04 section 5.10).
CLIPBOARD_LIMIT: int = 1024 * 1024

# Extension of each report format, for default export paths.
FORMAT_EXTENSIONS: dict[str, str] = {"text": "txt", "json": "json", "junit": "xml", "sarif": "sarif", "github": "txt", "html": "html"}

# Formats that ignore explanations.
NO_EXPLAIN_FORMATS: frozenset[str] = frozenset({"junit", "github"})

# Severity order of the UI, most severe first (`F`, `M`, `m`, `i`).
SEVERITY_LETTERS: dict[str, str] = {"fatal": "F", "major": "M", "minor": "m", "info": "i"}

# Banner of a configuration of JCCS 2.x (ui/10 E139).
MIGRATION_BANNER: str = "Configuration from JCCS 2.x: rule IDs changed in 3.0.0. See the migration guide."

# History store busy (ui/10 E80 to E83).
STORE_BUSY: str = "busy"

# Store written by a newer JCCS (ui/10 E83).
STORE_NEWER: str = "newer"

# No usable global directory (ui/10 E16, relative JCCS_GLOBAL_DIR).
STORE_NO_DIRECTORY: str = "no-directory"

# Range of the Debounce field, in seconds (ui/05 section 4.4, W2).
DEBOUNCE_RANGE: tuple[float, float] = (0.0, 5.0)

# Range of the Interval field, in seconds (ui/05 section 4.4, W1).
INTERVAL_RANGE: tuple[float, float] = (0.1, 10.0)

# Default path of the JSON lines export, relative to the project root (ui/05 section 8.1).
DEFAULT_JSON_PATH: str = ".JCCS/live.jsonl"

# Watched files and poll seconds above which the state part suggests exclude globs (ui/05 section 4.5).
LARGE_TREE: tuple[int, float] = (5000, 0.05)

# Flags of a check command line that live runs never take: live mode never applies a fix (plan 17, FIX-11).
NEVER_IN_LIVE: frozenset[str] = frozenset({"--fix", "--diff", "-i", "--interactive", "--rollback", "--no-backup"})

# Disk states of a draft file (ui/08 section 4.10).
DISK_SAME: str = "same"
DISK_CHANGED: str = "changed"
DISK_DELETED: str = "deleted"
DISK_UNREADABLE: str = "unreadable"

# Values of `[limits]` filled by `Epitech TA values` (ui/08 section 4.4).
EPITECH_LIMITS: tuple[tuple[str, str], ...] = (("name", "Epitech TA"), ("fatal", "0"), ("major", "0"), ("minor", "3"))

# Decision of opening a project in the UI (ui/08 section 2.5, UIP-02).
OPEN_ERROR: str = "error"
OPEN_NESTED: str = "nested"
OPEN_NOT_SET_UP: str = "not-set-up"

# Key of the recent list in `<global>/ui/state.json` (ui/08 UIP-01).
RECENT_KEY: str = "recent_projects"

# Projects kept in the recent list, newest first.
RECENT_LIMIT: int = 50

# Scope of a configuration draft of the global file (Project > Configuration).
CONFIG_SCOPE_GLOBAL: str = "global"

# Largest payload copied with OSC 52; a larger one is saved to a file (ui/06 section 8.9, ui/07 section 11).
COPY_LIMIT: int = 64 * 1024

# Group of the custom rules in the Explain browser and the Rules tab.
CUSTOM_GROUP: str = "Custom rules of this project"

# Group of the internal codes in the Explain browser.
INTERNAL_GROUP: str = "Internal codes"

# Short names of the detection levels (Det column).
DETECTION_SHORT: dict[str, str] = {"automatic": "auto", "heuristic": "heu", "manual": "man"}

# State of an off rule of a set the run does not use (ui/06 section 2, plan 22 SET-09).
NOT_SELECTED: str = "not selected"

# Largest part of a log file loaded at once (ui/09 section 8.3: the last 5 MiB).
LOG_LOAD_LIMIT: int = 5 * 1024 * 1024

# Reload tags of a console command or a job: what the app reloads after it (ui/02 section 7).
RELOAD_PROJECT: str = "project"
RELOAD_REPORT: str = "report"
RELOAD_HISTORY: str = "history"
RELOAD_INSTALL: str = "install"

# Marker of a control that only the command console offers (ui/00 UIC-07).
CONSOLE_ONLY: str = "console"

# Scope of a run limited to the changed files (ui/04 section 3.1).
SCOPE_CHANGED: str = "changed"

# Name of the preset of the configuration (every field follows the configuration).
PRESET_CONFIGURATION: str = "Configuration"

# Name of the built-in staged-files preset (disabled outside git).
PRESET_STAGED: str = "Staged files"

# Fields whose change marks the report stale (ui/04 UIK-01). `parallel` is in neither this list nor the display one:
# the worker count never changes the result (plan 26, SPEED-03).
RUN_ANALYSIS_FIELDS: tuple[str, ...] = (
    "scope", "paths", "changed_ref", "list_paths", "list_nul", "include", "exclude", "rulesets", "only", "overrides",
    "fail_on", "strict", "max_errors", "cache", "cache_dir", "record_history", "run_log", "log_format", "show_log", "trace",
    "baseline", "no_baseline", "changed_lines",
)

# Fields applied to the shown report at once, without a run (ui/04 UIK-01).
RUN_DISPLAY_FIELDS: tuple[str, ...] = ("min_severity", "since_last", "group_by", "top", "explain", "summary_only")

# Run panel sections and their fields (a section is marked `*` when one of its fields differs).
RUN_SECTION_FIELDS: dict[str, tuple[str, ...]] = {
    "scope": ("scope", "paths"),
    "files": ("include", "exclude"),
    "rules": ("rulesets", "only"),
    "overrides": ("overrides",),
    "outcome": ("fail_on", "strict", "max_errors"),
    "display": RUN_DISPLAY_FIELDS,
    "advanced": ("cache", "record_history", "run_log", "log_format", "show_log", "trace", "parallel", "baseline", "no_baseline", "changed_lines"),
}

# Built-in run presets (ui/04 section 2.5): name and the fields they set.
BUILTIN_PRESETS: tuple[tuple[str, dict[str, Any]], ...] = (
    (PRESET_CONFIGURATION, {}),
    (PRESET_STAGED, {"scope": SCOPE_CHANGED, "changed_ref": STAGED_REF}),
    ("Strict", {"strict": True}),
    ("Major and fatal", {"fail_on": "major", "min_severity": "major"}),
)

# Group modes of the Findings table (`flat` is the UI-only sortable table, ui/04 UIK-14).
GROUP_MODES: tuple[str, ...] = ("flat", "file", "rule", "severity")

# Events the app broadcasts to every tab when the session changes (ui/02 section 7).
EVENT_PROJECT: str = "project"
EVENT_CONFIG: str = "config"
EVENT_REPORT: str = "report"
EVENT_HISTORY: str = "history"
EVENT_INSTALL: str = "install"
EVENT_RUN_SETTINGS: str = "run-settings"
EVENT_LIVE: str = "live"
EVENT_CHECK_STARTED: str = "check-started"
EVENT_CHECK_FAILED: str = "check-failed"

# Name of the UI directory inside the global directory.
UI_DIRECTORY_NAME: str = "ui"

# State file of the UI, inside the UI directory.
UI_STATE_FILE_NAME: str = "state.json"

# Command console history file, inside the UI directory.
CONSOLE_HISTORY_FILE_NAME: str = "console-history"

# Columns of the Findings table: (id, title, default shown, drop order when narrow; 0 never dropped).
FINDINGS_COLUMNS: tuple[tuple[str, str, bool, int], ...] = (
    ("mark", "Mk", True, 0),
    ("live", "Live", False, 5),
    ("sev", "Sev", True, 0),
    ("code", "Code", True, 0),
    ("location", "Location", True, 0),
    ("message", "Message", True, 0),
    ("fix", "Fix", True, 4),
    ("new", "New", True, 3),
    ("cnt", "Cnt", True, 6),
    ("rule", "Rule", False, 1),
    ("category", "Category", False, 2),
    ("language", "Language", False, 1),
)

# Sortable columns of the Findings table, in the order `s` cycles them.
FINDINGS_SORT_COLUMNS: tuple[str, ...] = ("sev", "code", "location", "message", "fix", "new", "cnt", "rule", "category", "language")

# Fix filter values of the Findings table.
FIX_FILTERS: tuple[str, ...] = ("any", "safe", "none")

# Key of the git state in `session.extra` (several tabs read it).
EXTRA_GIT: str = "check.git"

# Stale reason of a report whose files changed on disk (ui/04 section 8).
STALE_FILES: str = "files changed on disk"

# Key of the export waiting for the next report (`Run and export`).
EXTRA_PENDING_EXPORT: str = "export.pending"

# Key of `ProjectSession.extra` holding the action to run after the next report (ui/10 E58: check again first).
AFTER_CHECK: str = "fixes.after_check"

# Reload tags of a fix write and of a rollback (ui/04 section 9: a check follows).
FIXES_WRITE_RELOADS: frozenset[str] = frozenset({RELOAD_REPORT})

# Result of FixAllModal when the user writes the fixes.
ANSWER_WRITE: str = "write"

# Result of FixAllModal when the user opens Fixes > Session instead (ui/04 UIK-18).
ANSWER_REVIEW: str = "review"

# State of a journal file that a rollback restores (ui/04 section 7.7).
JOURNAL_STATE_RESTORABLE: str = "restorable"

# Range presets of Insights > History (ui/07 section 4.1): `--limit` values, 0 for all.
LIMIT_PRESETS: tuple[int, ...] = (20, 50, 100, 500, 0)

# Since presets of Insights > History: `--since` values, "" for any.
SINCE_PRESETS: tuple[tuple[str, str], ...] = (("", "any"), ("1d", "1 day"), ("7d", "7 days"), ("30d", "30 days"), ("90d", "90 days"))

# Chart metrics, in the order `M` cycles them (`history --metric`).
METRICS: tuple[str, ...] = ("counted", "score", "severity")

# Stats sections in CLI order (`--by` values).
STATS_SECTIONS: tuple[str, ...] = ("rule", "file", "category", "ruleset", "language", "directory", "severity")

# Values of the When select of the notifications (plan 14 section 3.3), with their one-line help.
NOTIFY_CHOICES: tuple[tuple[str, str], ...] = (
    ("change", "counted findings changed, or an error appeared or went away"),
    ("new", "new counted findings only"),
    ("always", "after every run"),
)

# Project file of the file selector (`f`) of Project > Configuration.
FILE_PROJECT: str = "project"

# Key of `ProjectSession.extra` set while the open project has no `.JCCS/` (ui/08 section 2.5, UIP-02): Overview
# shows the `Not set up` banner and no check runs until asked.
NOT_SET_UP_KEY: str = "not_set_up"

# Text shown while the first model builds (ui/06 section 3.1).
RULES_LOADING: str = "Loading rules..."

# Text of the empty Detail and Editor sub-tabs (ui/06 section 2.1).
NO_SELECTION: str = "Select a rule in the Catalogue."

# Example modes cycled by `v` (ui/06 section 10.3): first pair, all (`--examples`), hidden (`--no-examples`).
EXAMPLE_MODES: tuple[str, ...] = ("first", "all", "none")

# Title of each example mode.
EXAMPLE_MODE_TITLES: dict[str, str] = {"first": "first pair", "all": "all", "none": "hidden"}

# Self-test export formats and their file extension (ui/09 section 5.5).
SELFTEST_EXPORT_FORMATS: dict[str, str] = {"text": "txt", "json": "json", "junit": "xml"}

# Self-test statuses that need attention.
SELFTEST_PROBLEMS: frozenset[str] = frozenset({"failed", "error"})

# Failed self-tests rerun one by one at most; more asks to rerun their groups (ui/09 UIS-08).
SELFTEST_RERUN_LIMIT: int = 20

# Key line of the rule file dialect (`key = value`), for the rule file editor.
RULE_FILE_KEY_LINE: re.Pattern[str] = re.compile(r"^(\s*)([a-z][a-z0-9_.]*\+?)(\s*=\s*)(.*)$")


# ============================================================
# REUSABLE FLAG VALUES
# ============================================================

# A filesystem path ("-" is accepted and means stdin/stdout where relevant).
VALUE_PATH: ValueSpec = ValueSpec("path", non_empty_path)

# A rule category name.
VALUE_CATEGORY: ValueSpec = ValueSpec("category", non_empty_str)

# A rule name inside a category (`rule --create`).
VALUE_RULE: ValueSpec = ValueSpec("rule", non_empty_str)

# One rule: its qualified ID (`jccs:epitech/functions/number_of_lines`) or its code (`C-F4`) (plan 22, SET-04).
VALUE_RULE_ID: ValueSpec = ValueSpec("rule", non_empty_str)

# A rule selector: qualified ID, qualified group, code or code pattern, optionally `:<check>` (plan 22, section 4).
VALUE_SELECTOR: ValueSpec = ValueSpec("selector", non_empty_str)

# A ruleset, alone or for one language: `linux`, `c=linux`, `c=jccs:linux` (plan 22, section 5.2).
VALUE_RULESET: ValueSpec = ValueSpec("[language=]set", non_empty_str)

# A rule argument name.
VALUE_RULE_ARGUMENT: ValueSpec = ValueSpec("arg", non_empty_str)

# A rule argument value (converted later by the rule's own argument type).
VALUE_RULE_ARGUMENT_VALUE: ValueSpec = ValueSpec("value", str)

# A duration in seconds, strictly positive.
VALUE_SECONDS: ValueSpec = ValueSpec("seconds", positive_float, requirement="seconds > 0")

# A memory budget (`--max-memory`, plan 38 MEM-07): `768M`, `1G`, `1.5G`, at least 256M, or `none`.
VALUE_MEMORY: ValueSpec = ValueSpec("size", memory_size, requirement=f"a size such as 768M or 1G, at least 256M, or {MAX_MEMORY_NONE}")


# ============================================================
# GLOBAL FLAGS (no subcommand)
# ============================================================

# Flags accepted before any subcommand; the ones marked `inherited` are also accepted after it.
GLOBAL_FLAGS: tuple[FlagSpec, ...] = (
    # Short usage line.
    FlagSpec(
        name="usage",
        short="-h",
        description="Print short usage line and exit.",
        inherited=True
    ),
    # Full help.
    FlagSpec(
        name="help",
        long="--help",
        description="Print full help documentation and exit.",
        inherited=True
    ),
    # Program version.
    FlagSpec(
        name="version",
        short="-v",
        long="--version",
        description="Print program name, version, author and exit."
    ),
    # Disable ANSI colors everywhere.
    FlagSpec(
        name="no_color",
        long="--no-color",
        description="Disable ANSI colors globally, inherited by every subcommand.",
        inherited=True,
    ),
    # Run without any addon (plan 18, section 6.1).
    FlagSpec(
        name="no_addons",
        long="--no-addons",
        description="Load no addon, like JCCS_DISABLE_ADDONS=1: only the vanilla languages (c, make) are checked, inherited by every subcommand.",
        inherited=True,
        since="3.0.0",
    ),
    # Shell completion script.
    FlagSpec(
        name="completion",
        long="--completion",
        description="Print a shell completion script to stdout.",
        values=(ValueSpec("shell", Shell),),
    ),
    # Resolved directories.
    FlagSpec(
        name="paths",
        long="--paths",
        description="Print the resolved config, rule and log directories in use."
    ),
    # Remove the generated files of the project (plan 05, section 10).
    FlagSpec(
        name="clean",
        long="--clean",
        description="Remove the cache, logs, fix journals and status of the project's .JCCS, alone or before a subcommand.",
        inherited=True,
        conflicts=("clean_all", "usage", "help", "version", "completion", "paths", "restore", "clean_backups"),
        since="2.2.0",
    ),
    # Remove the whole project directory, after a backup (plan 05, section 10).
    FlagSpec(
        name="clean_all",
        long="--clean-all",
        description="Back up the project's .JCCS (config, custom rules) to ~/.JCCS-global, then remove it, after a confirmation; alone, never with a command.",
        conflicts=("clean", "usage", "help", "version", "completion", "paths", "restore", "clean_backups"),
        since="2.2.0",
    ),
    # Restore a backup made by --clean-all (plan 05, section 10).
    FlagSpec(
        name="restore",
        long="--restore",
        description="Restore the latest --clean-all backup of a project (folder name) into the .JCCS of the current project.",
        values=(ValueSpec("project", non_empty_str),),
        since="2.2.0",
    ),
    # Remove backups made by --clean-all (plan 05, section 10).
    FlagSpec(
        name="clean_backups",
        long="--clean-backups",
        description="Remove the --clean-all backups of a project (folder name), or of every project with 'all', after a confirmation.",
        values=(ValueSpec("project", non_empty_str),),
        since="2.2.0",
    ),
)

# Global flags that select an action, at most one per run.
GLOBAL_EXCLUSIVE_GROUPS: tuple[tuple[str, ...], ...] = (
    ("usage", "help", "version", "completion", "paths", "restore", "clean_backups"),
)


# ============================================================
# `check` — scan the project against rules
# ============================================================

# Flags of the `check` subcommand.
CHECK_FLAGS: tuple[FlagSpec, ...] = (
    # Directory to analyze.
    FlagSpec(
        name="root",
        short="-r",
        long="--root",
        description="Root directory to analyze.",
        values=(VALUE_PATH,),
        default=Path("."),
    ),
    # Paths excluded from the scan.
    FlagSpec(
        name="exclude",
        short="-e",
        long="--exclude",
        description="Exclude one or more paths from scanning.",
        values=(VALUE_PATH,),
        variadic=True,
        repeat=RepeatPolicy.ACCUMULATE,
        default=(),
    ),
    # Rules selected for this run, as selectors (qualified IDs, groups, codes).
    FlagSpec(
        name="only",
        short="-R",
        long="--only",
        description="Restrict this run to specific rule(s): qualified IDs, groups such as jccs:epitech/functions/*, codes or code patterns such as C-F*.",
        values=(VALUE_SELECTOR,),
        variadic=True,
        repeat=RepeatPolicy.ACCUMULATE,
        default=(),
    ),
    # Rule argument overrides, as (rule, arg, value) tuples.
    FlagSpec(
        name="override",
        short="-S",
        long="--override",
        description="Override a rule argument for this run only, not persisted (rule: qualified ID or code).",
        values=(VALUE_RULE_ID, VALUE_RULE_ARGUMENT, VALUE_RULE_ARGUMENT_VALUE),
        repeat=RepeatPolicy.ACCUMULATE,
        default=(),
    ),
    # Ruleset of a language for this run.
    FlagSpec(
        name="ruleset",
        long="--ruleset",
        description="Ruleset of a language for this run (repeatable): linux, or c=linux; wins over [rulesets].",
        values=(VALUE_RULESET,),
        repeat=RepeatPolicy.ACCUMULATE,
        default=(),
        since="3.0.0",
    ),
    # Console level 1.
    FlagSpec(
        name="silent",
        short="-s",
        long="--silent",
        description="Minimal output (summaries only)."
    ),
    # Console level 2.
    FlagSpec(
        name="super_silent",
        long="--super-silent",
        description="Only the final result."
    ),
    # Console level 3.
    FlagSpec(
        name="extreme_silent",
        long="--extreme-silent",
        description="No output at all."
    ),
    # Debug output.
    FlagSpec(
        name="verbose",
        short="-V",
        long="--verbose",
        description="Debug-level execution output."
    ),
    # Full trace.
    FlagSpec(
        name="super_verbose",
        long="--super-verbose",
        description="Full execution trace with timings."
    ),
    # JSON log file.
    FlagSpec(
        name="json_log",
        short="-j",
        long="--json-log",
        description="Write the run log as JSON Lines (jccs_<time>.jsonl) instead of JAR-LOG."
    ),
    # No log file.
    FlagSpec(
        name="no_log",
        long="--no-log",
        description="Disable log file creation.",
        conflicts=("json_log", "show_log"),
    ),
    # Print the log at the end.
    FlagSpec(
        name="show_log",
        long="--show-log",
        description="Print the generated log at termination."
    ),
    # Explicit configuration file or directory.
    FlagSpec(
        name="config",
        short="-c",
        long="--config",
        description="Use a specific .ini rule config file/dir instead of defaults.",
        values=(VALUE_PATH,),
    ),
    # Report format.
    FlagSpec(
        name="format",
        short="-f",
        long="--format",
        description="Report format written to stdout or to --output.",
        values=(ValueSpec("format", OutputFormat),),
        default=OutputFormat.TEXT,
    ),
    # Report destination.
    FlagSpec(
        name="output",
        short="-o",
        long="--output",
        description="Write the report to a file instead of stdout.",
        values=(VALUE_PATH,),
    ),
    # Extra report artifacts.
    FlagSpec(
        name="report",
        long="--report",
        description="Write an extra report file, [FORMAT:]PATH; without FORMAT, the extension decides (.txt, .json, .xml, .sarif, .html, .jsonl, .md).",
        values=(VALUE_PATH,),
        repeat=RepeatPolicy.ACCUMULATE,
        default=(),
    ),
    # CI bundle.
    FlagSpec(
        name="ci",
        long="--ci",
        description="Bundle: no-color, non-interactive, deterministic exit codes."
    ),
    # Failure threshold.
    FlagSpec(
        name="fail_on",
        long="--fail-on",
        description="Fail only on findings at or above this severity.",
        values=(ValueSpec("level", SeverityLevel),),
        default=SeverityLevel.MINOR,
    ),
    # Lowest severity shown in the output and the reports.
    FlagSpec(
        name="min_severity",
        long="--min-severity",
        description="Hide diagnostics below this severity from the output and the reports (the verdict and the exit code do not change).",
        values=(ValueSpec("level", SeverityLevel),),
        default=SeverityLevel.MINOR,
        since="2.1.0",
    ),
    # Error budget.
    FlagSpec(
        name="max_errors",
        long="--max-errors",
        description="Allow up to N counted findings before failing (progressive adoption).",
        values=(ValueSpec("n", non_negative_int),),
        default=0,
    ),
    # Scan only files changed since a git ref.
    FlagSpec(
        name="changed_only",
        long="--changed-only",
        description="Report only on files changed since a git ref, or ':staged' for the index (fast PR checks).",
        values=(ValueSpec("git-ref", non_empty_str, requirement="git ref (branch, tag, commit), or :staged for the index"),),
        conflicts=("stdin_filelist",),
    ),
    # Findings of the changed lines only (plan 32, TEAM-02).
    FlagSpec(
        name="changed_lines",
        long="--changed-lines",
        description="Report only the findings on lines added or changed since a git ref, or ':staged' for the index (implies --changed-only).",
        values=(ValueSpec("git-ref", non_empty_str, requirement="git ref (branch, tag, commit), or :staged for the index"),),
        conflicts=("changed_only", "stdin_filelist", "stdin", "baseline_write"),
        since="3.8.0",
    ),
    # Baseline of known findings (plan 32, TEAM-01).
    FlagSpec(
        name="baseline",
        long="--baseline",
        description="Hide the known findings listed in a baseline file: only new findings are shown, counted and fail the run (default: [jccs] baseline).",
        values=(VALUE_PATH,),
        conflicts=("baseline_write", "no_baseline", "since_last"),
        since="3.8.0",
    ),
    # Write the baseline file of the run (plan 32, TEAM-01).
    FlagSpec(
        name="baseline_write",
        long="--baseline-write",
        description="Write every finding of the run to a baseline file (exit code 0 when written); write it again to prune fixed findings.",
        values=(VALUE_PATH,),
        conflicts=("stdin", "diff", "rollback"),
        since="3.8.0",
    ),
    # Turn the baseline of the configuration off (plan 32, TEAM-01).
    FlagSpec(
        name="no_baseline",
        long="--no-baseline",
        description="Ignore the [jccs] baseline file of the project for this run.",
        conflicts=("baseline_write",),
        since="3.8.0",
    ),
    # Totals only.
    FlagSpec(
        name="summary_only",
        long="--summary-only",
        description="Print only the totals: findings by rule, the counts and the result, without the findings themselves (every format)."
    ),
    # Warnings are errors.
    FlagSpec(
        name="strict",
        long="--strict",
        description="Count heuristic review items toward failure."
    ),
    # Files to scan.
    FlagSpec(
        name="include",
        long="--include",
        description="Only scan files matching the given glob(s).",
        values=(ValueSpec("glob", non_empty_str, requirement="glob, e.g. src/*.c"),),
        variadic=True,
        repeat=RepeatPolicy.ACCUMULATE,
        default=(),
    ),
    # Worker count (None = auto).
    FlagSpec(
        name="parallel",
        short="-p",
        long="--parallel",
        description="Number of worker processes that check the files, and fix them with --fix (default: auto, one per usable CPU, serial for a small run); "
                    "1 runs in one process.",
        values=(ValueSpec("n", positive_int_or_auto),),
        since="3.3.0",
    ),
    # Whole-run time budget (IDEAS 1.2).
    FlagSpec(
        name="timeout",
        long="--timeout",
        description="Stop checking files once the run has taken this many seconds: the files left are reported as not analysed and the run exits 5 (CI pipeline safety).",
        values=(VALUE_SECONDS,),
        conflicts=("fix", "rollback"),
        since="3.6.0",
    ),
    # Memory budget of the run (plan 38, MEM-07).
    FlagSpec(
        name="max_memory",
        long="--max-memory",
        description="Stop the check with exit 4 before it uses more memory than this size (768M, 1G; at least 256M); wins over [jccs] max_memory; none lifts it.",
        values=(VALUE_MEMORY,),
        since="3.9.2",
    ),
    # Result cache directory (plan 09, section 6).
    FlagSpec(
        name="cache",
        long="--cache",
        description="Reuse the results of unchanged files from this cache directory, relative to the current directory (default: the [jccs] cache_dir key, .JCCS/cache; turns the cache on under --ci).",
        values=(ValueSpec("dir", non_empty_path),),
        conflicts=("no_cache",),
        since="2.1.0",
    ),
    # Run without the result cache.
    FlagSpec(
        name="no_cache",
        long="--no-cache",
        description="Analyse every file again, without reading or writing the result cache.",
        conflicts=("cache",),
        since="2.1.0",
    ),
    # Show the suppressed findings (plan 25, section 8).
    FlagSpec(
        name="show_suppressed",
        long="--show-suppressed",
        description="Also list the findings an inline jccs: directive (or an honoured native form) suppresses, with its reason; they never count.",
        conflicts=("no_suppressions",),
        since="3.5.0",
    ),
    # Honour no inline directive (plan 25, section 7.4).
    FlagSpec(
        name="no_suppressions",
        long="--no-suppressions",
        description="Honour no inline suppression directive: every finding counts as if none existed (audits); the run is not recorded in the history.",
        conflicts=("show_suppressed",),
        since="3.5.0",
    ),
    # Explain the shown diagnostics (plan 15, section 9).
    FlagSpec(
        name="explain",
        long="--explain",
        description="Print why each shown diagnostic matters and the jccs explain command to learn more (text, json, sarif and html).",
        conflicts=("summary_only", "super_silent", "extreme_silent"),
        since="2.2.0",
    ),
    # Only what changed since the last full run (plan 13, section 5).
    FlagSpec(
        name="since_last",
        long="--since-last",
        description="Show only the findings new since the last recorded full check, with New and Fixed counts.",
        conflicts=("stdin", "diff", "rollback"),
        since="2.2.0",
    ),
    # Blocks of the text report (plan 08, section 4.4).
    FlagSpec(
        name="group_by",
        long="--group-by",
        description="Group the text report by file, rule or severity (default: [jccs] group_by, file).",
        values=(ValueSpec("key", GroupBy),),
        conflicts=("summary_only", "super_silent", "extreme_silent"),
        since="2.2.0",
    ),
    # Largest groups only (plan 08, section 4.5).
    FlagSpec(
        name="top",
        long="--top",
        description="Show only the N largest groups of the text report (counted findings first).",
        values=(ValueSpec("n", positive_int),),
        conflicts=("summary_only", "super_silent", "extreme_silent"),
        since="2.2.0",
    ),
    # Ask before each fix (plan 07, section 12).
    FlagSpec(
        name="interactive",
        short="-i",
        long="--interactive",
        description="With --fix, show each safe fix and ask before applying it.",
        requires=("fix",),
        conflicts=("diff", "ci", "stdin", "stdin_filelist", "rollback", "super_silent", "extreme_silent"),
        since="2.2.0",
    ),
    # Run not recorded in the history (plan 13, section 4.1).
    FlagSpec(
        name="no_history",
        long="--no-history",
        description="Do not record this run in the history of ~/.JCCS-global.",
        since="2.2.0",
    ),
    # File list from stdin.
    FlagSpec(
        name="stdin_filelist",
        long="--stdin-filelist",
        description="Read the list of files to scan from stdin (one per line).",
    ),
    # NUL-separated file list.
    FlagSpec(
        name="null",
        long="--null",
        description="With --stdin-filelist, paths are separated by NUL characters (git -z, find -print0).",
        requires=("stdin_filelist",),
    ),
    # Analyse a buffer read from stdin.
    FlagSpec(
        name="stdin",
        long="--stdin",
        description="Analyse the content read from stdin as the file named by --stdin-filename (unsaved editor buffer).",
        requires=("stdin_filename",),
        conflicts=("stdin_filelist", "changed_only"),
    ),
    # Name of the stdin buffer.
    FlagSpec(
        name="stdin_filename",
        long="--stdin-filename",
        description="Path the --stdin content belongs to (decides the file kind, the rules and the reported path).",
        values=(VALUE_PATH,),
        requires=("stdin",),
    ),
    # GitHub annotation cap.
    FlagSpec(
        name="max_annotations",
        long="--max-annotations",
        description="With the github format, emit at most N annotations (most severe first).",
        values=(ValueSpec("n", non_negative_int),),
    ),
    # Never fail on findings.
    FlagSpec(
        name="exit_zero",
        long="--exit-zero",
        description="Always exit 0, whatever the findings."
    ),
    # Apply safe fixes.
    FlagSpec(
        name="fix",
        long="--fix",
        description="Apply the safe fixes (whitespace and layout only) and rewrite the files."
    ),
    # Show fixes as a diff.
    FlagSpec(
        name="diff",
        long="--diff",
        description="With --fix, print a unified diff instead of writing changes.",
        requires=("fix",),
    ),
    # Fix without saving the originals.
    FlagSpec(
        name="no_backup",
        long="--no-backup",
        description="With --fix, do not save the original files in a fix journal (.JCCS/fix-journal/).",
        requires=("fix",),
        conflicts=("diff",),
    ),
    # Also apply the unsafe fixes (plan 07, FIX-08).
    FlagSpec(
        name="unsafe_fixes",
        long="--unsafe-fixes",
        description="With --fix, also apply the unsafe fixes (checks with fix = unsafe: they may change tokens, not only layout).",
        requires=("fix",),
        since="3.0.0",
    ),
    # Undo a fixing run.
    FlagSpec(
        name="rollback",
        long="--rollback",
        description="Restore the files of a fix journal (an ID, or 'latest'); files edited since the fix are kept.",
        values=(ValueSpec("id", non_empty_str, requirement=f"fix journal ID, or {LATEST_JOURNAL}"),),
        conflicts=("fix", "diff"),
    ),
)

# `check` flags of which at most one may be called (console verbosity levels).
CHECK_EXCLUSIVE_GROUPS: tuple[tuple[str, ...], ...] = (
    ("silent", "super_silent", "extreme_silent", "verbose", "super_verbose"),
)

# The `check` subcommand.
CHECK_COMMAND: CommandSpec = CommandSpec(
    name="check",
    description="Scan the project against rules.",
    flags=CHECK_FLAGS,
    exclusive_groups=CHECK_EXCLUSIVE_GROUPS,
    operands=VALUE_PATH,
)


# ============================================================
# `watch` — re-check on file changes
# ============================================================

# `check` flags that `watch` accepts with the same meaning, applied to every run (plan 14, section 4.2).
WATCH_SHARED_FLAGS: tuple[str, ...] = (
    "root", "config", "exclude", "include", "only", "cache", "no_cache", "fail_on", "strict", "min_severity",
    "max_errors", "explain", "silent", "summary_only", "format", "report", "changed_only", "group_by", "top",
    "ruleset", "parallel", "show_suppressed", "no_suppressions", "max_memory",
)

# Report formats `watch -f` accepts (text screen, or JSON lines).
WATCH_FORMATS: tuple[str, ...] = ("text", "json")

# Seconds after the debounce start past which a run starts even if files keep changing (plan 14, section 2.4).
WATCH_DEBOUNCE_CAP: float = 2.0

# Lines read on stdin that stop `watch` (stripped, lower case).
WATCH_QUIT_WORDS: frozenset[str] = frozenset({"q", "quit"})

# Lines read on stdin that run `watch` again without a change (stripped, lower case; WATCH-16).
WATCH_RERUN_WORDS: frozenset[str] = frozenset({"r", "run"})

# Version of the JSON lines of `watch -f json` (plan 14, section 2.10; 3: `suppressed` of a run, plan 25; 4: the
# embedded report is JSON report schema 4, plan 32).
WATCH_JSON_SCHEMA_VERSION: int = 4

# Shortest time between two desktop notifications, in seconds; one inside the window is dropped (WATCH-10).
NOTIFY_MIN_GAP: float = 2.0

# Seconds before a notification command is stopped.
NOTIFY_TIMEOUT: float = 2.0

# Milliseconds a notification stays on screen.
NOTIFY_EXPIRE_MS: int = 5000

# Consecutive notification failures after which notifications are turned off for the session.
NOTIFY_MAX_FAILURES: int = 3

# Key of the memo of a project whose `release` keeps the most recent units instead of dropping them (plan 30): its
# value is (cap, paths in release order). The fix engine sets it, since every pass reads the units of the files again.
KEPT_UNITS_MEMO_KEY: str = "kept_units"

# Description of `watch --parallel`: the one of `check` names `--fix`, which `watch` does not have.
WATCH_PARALLEL_DESCRIPTION: str = "Number of worker processes that check the files of each run (default: auto, one per usable CPU, serial for a small run); 1 runs in one process."

# Release that added `watch`: a flag `watch` shares with `check` is in `watch` since that release at the earliest.
WATCH_FIRST_VERSION: str = "2.2.0"

# Flags of the `watch` subcommand (plan 14, section 4; plan 02, section 10).
WATCH_FLAGS: tuple[FlagSpec, ...] = (
    *(replace(flag, conflicts=tuple(name for name in flag.conflicts if name in WATCH_SHARED_FLAGS),
              since=max(flag.since or WATCH_FIRST_VERSION, WATCH_FIRST_VERSION, key=parse_version),
              description=WATCH_PARALLEL_DESCRIPTION if flag.name == "parallel" else flag.description)
      if flag.name != "format" else
      replace(flag, description="Text screen, or one JSON object per run (json); other formats with --report FORMAT:PATH.",
              values=(ValueSpec("format", watch_format, WATCH_FORMATS),), since=WATCH_FIRST_VERSION)
      for flag in CHECK_FLAGS if flag.name in WATCH_SHARED_FLAGS),
    # Poll interval.
    FlagSpec(
        name="interval",
        long="--interval",
        description=f"Seconds between two scans for changes, 0.1 to 10 (default: [watch] interval, else {WATCH_DEFAULT_INTERVAL}).",
        values=(ValueSpec("seconds", watch_interval),),
        since="2.2.0",
    ),
    # Debounce.
    FlagSpec(
        name="debounce",
        long="--debounce",
        description=f"Quiet seconds after a change before the check runs, 0 to 5 (default: [watch] debounce, else {WATCH_DEFAULT_DEBOUNCE}).",
        values=(ValueSpec("seconds", watch_debounce),),
        since="2.2.0",
    ),
    # No screen clearing.
    FlagSpec(
        name="no_clear",
        long="--no-clear",
        description="Print each run below the previous one instead of redrawing the screen.",
        since="2.2.0",
    ),
    # Desktop notifications.
    FlagSpec(
        name="notify",
        long="--notify",
        description="Send a desktop notification after a run (notify-send or gdbus).",
        since="2.2.0",
    ),
    # When to notify.
    FlagSpec(
        name="notify_on",
        long="--notify-on",
        description="When to notify: change (counted findings changed, or an error appeared or went away), new (new counted findings) or always.",
        values=(ValueSpec("when", NotifyOn),),
        since="2.2.0",
    ),
    # Hook.
    FlagSpec(
        name="on_change",
        long="--on-change",
        description="Shell command run after each check, with JCCS_EXIT, JCCS_COUNTED, JCCS_NEW and JCCS_FIXED set.",
        values=(ValueSpec("command", str),),
        since="2.2.0",
    ),
)

# The `watch` subcommand.
WATCH_COMMAND: CommandSpec = CommandSpec(
    name="watch",
    description="Check the project, then check it again after every file change, until q + Enter or Ctrl-C.",
    flags=WATCH_FLAGS,
    operands=VALUE_PATH,
)


# ============================================================
# `format` — apply the layout fixes until none applies
# ============================================================

# `check` flags that `format` accepts with the same meaning (plan 34, section 2.3).
FORMAT_SHARED_FLAGS: tuple[str, ...] = (
    "root", "config", "exclude", "include", "ruleset", "parallel", "cache", "no_cache", "stdin", "stdin_filename", "max_memory",
)

# Release that added `format`: every flag of `format` is in it since that release.
FORMAT_FIRST_VERSION: str = "3.10.0"

# Flags of `check` that `format --stdin` cannot be combined with, besides the paths (plan 34, section 2.3).
FORMAT_STDIN_CONFLICTS: tuple[str, ...] = ("diff", "parallel")

# Flags of the `format` subcommand (plan 34, section 2.3).
FORMAT_FLAGS: tuple[FlagSpec, ...] = (
    *(replace(flag, conflicts=tuple(name for name in flag.conflicts if name in FORMAT_SHARED_FLAGS) + (FORMAT_STDIN_CONFLICTS if flag.name == "stdin" else ()),
              since=FORMAT_FIRST_VERSION,
              description=("Analyse the content read from stdin as the file named by --stdin-filename and print it formatted on stdout."
                           if flag.name == "stdin" else
                           "Number of worker processes that fix the files (default: auto, one per usable CPU, serial for a small run); 1 runs in one process."
                           if flag.name == "parallel" else flag.description))
      for flag in CHECK_FLAGS if flag.name in FORMAT_SHARED_FLAGS),
    # Report only.
    FlagSpec(
        name="check",
        long="--check",
        description="Write nothing: list the files that would change, and exit 84 when one would.",
        since=FORMAT_FIRST_VERSION,
    ),
    # Diff only.
    FlagSpec(
        name="diff",
        long="--diff",
        description="Write nothing: print the unified diff of every change, and exit 84 when a file would change.",
        since=FORMAT_FIRST_VERSION,
    ),
    # Layout rules kept.
    FlagSpec(
        name="select",
        long="--select",
        description="Apply only the layout fixes of these rules or checks (selectors as for check --only); a rule without a layout fix is refused.",
        values=(VALUE_SELECTOR,),
        variadic=True,
        repeat=RepeatPolicy.ACCUMULATE,
        default=(),
        since=FORMAT_FIRST_VERSION,
    ),
    # Layout rules left out.
    FlagSpec(
        name="ignore",
        long="--ignore",
        description="Leave out the layout fixes of these rules or checks (selectors as for check --only).",
        values=(VALUE_SELECTOR,),
        variadic=True,
        repeat=RepeatPolicy.ACCUMULATE,
        default=(),
        since=FORMAT_FIRST_VERSION,
    ),
    # No per-file line.
    FlagSpec(
        name="quiet",
        short="-q",
        long="--quiet",
        description="Print no line per file and no summary; errors are still printed.",
        since=FORMAT_FIRST_VERSION,
    ),
)

# The `format` subcommand.
FORMAT_COMMAND: CommandSpec = CommandSpec(
    name="format",
    description="Apply the safe layout fixes of the active rules until none applies.",
    flags=FORMAT_FLAGS,
    operands=VALUE_PATH,
)


# ============================================================
# `rule` — manage and inspect rules
# ============================================================

# Flags of the `rule` subcommand.
RULE_FLAGS: tuple[FlagSpec, ...] = (
    # List rules.
    FlagSpec(
        name="list",
        short="-l",
        long="--list",
        description="Show all categories, rules and configurable arguments."
    ),
    # Create a custom rule.
    FlagSpec(
        name="create",
        short="-c",
        long="--create",
        description="Generate a new custom rule .ini with every available customization field present.",
        values=(VALUE_CATEGORY, ValueSpec("name", non_empty_str, requirement="name of the new rule, e.g. no_todo")),
    ),
    # Show one rule.
    FlagSpec(
        name="show",
        long="--show",
        description="Display one rule's full config and metadata (rule: qualified ID or code).",
        values=(VALUE_RULE_ID,),
    ),
    # Persist an argument value.
    FlagSpec(
        name="set",
        short="-s",
        long="--set",
        description="Persist an argument value into the rule's .ini.",
        values=(VALUE_RULE_ID, VALUE_RULE_ARGUMENT, VALUE_RULE_ARGUMENT_VALUE),
    ),
    # Enable a rule.
    FlagSpec(
        name="enable",
        long="--enable",
        description="Turn a rule on by default (a rule of another ruleset joins the run alone).",
        values=(VALUE_RULE_ID,),
    ),
    # Disable a rule.
    FlagSpec(
        name="disable",
        long="--disable",
        description="Turn a rule off by default.",
        values=(VALUE_RULE_ID,),
    ),
    # Delete a custom rule.
    FlagSpec(
        name="delete",
        long="--delete",
        description="Remove a custom rule definition.",
        values=(VALUE_RULE_ID,),
    ),
    # Validate a rule file.
    FlagSpec(
        name="validate",
        long="--validate",
        description="Check everything about a rule file: syntax, schema, file name and folder, code prefix, clashes with the other rules, references, rulesets, the project settings of the rule, and its examples; notes say what is legal but probably wrong.",
        values=(VALUE_PATH,),
    ),
    # Language of the rule `--create` writes.
    FlagSpec(
        name="language",
        long="--language",
        description="Language of the rule --create writes (c, make, or a language of an enabled addon): sets [rule] language and file kinds.",
        values=(ValueSpec("language", non_empty_str),),
        since="3.0.0",
    ),
    # Restrict listing to a category.
    FlagSpec(
        name="category",
        long="--category",
        description="Scope --list/--search to one category.",
        values=(ValueSpec("name", non_empty_str),),
    ),
    # JSON output.
    FlagSpec(
        name="json",
        long="--json",
        description="Emit rule listing/details as JSON."
    ),
    # Reset a rule.
    FlagSpec(
        name="reset",
        long="--reset",
        description="Restore a rule's .ini to its default template values.",
        values=(VALUE_RULE_ID,),
    ),
    # Clone a rule.
    FlagSpec(
        name="duplicate",
        long="--duplicate",
        description="Copy a rule of any ruleset into the project as a custom rule (project:<category>/<name>, code PRJ-..., the original code as alias).",
        values=(VALUE_RULE_ID,),
    ),
    # Export a rule.
    FlagSpec(
        name="export",
        long="--export",
        description="Write a rule's current config out to a given path.",
        values=(VALUE_RULE_ID, VALUE_PATH),
    ),
    # Import a rule.
    FlagSpec(
        name="import_rule",
        long="--import",
        description="Add a rule from an external .ini file.",
        values=(VALUE_PATH,),
    ),
    # Search rules.
    FlagSpec(
        name="search",
        long="--search",
        description="Find rules by keyword in their name or description.",
        values=(ValueSpec("keyword", non_empty_str, requirement="keyword of a rule name or description"),),
    ),
    # List the rulesets.
    FlagSpec(
        name="list_rulesets",
        long="--list-rulesets",
        description="List the rulesets of every language (package, language, title, code prefix, default, selected).",
        since="3.0.0",
    ),
    # Ruleset shown.
    FlagSpec(
        name="ruleset",
        long="--ruleset",
        description="Ruleset of a language for the states shown (repeatable): linux, or c=linux; wins over [rulesets].",
        values=(VALUE_RULESET,),
        repeat=RepeatPolicy.ACCUMULATE,
        default=(),
        since="3.0.0",
    ),
)

# `rule` flags that select an action, at most one per run.
RULE_EXCLUSIVE_GROUPS: tuple[tuple[str, ...], ...] = (
    (
        "list", "create", "show", "set", "enable", "disable", "delete",
        "validate", "reset", "duplicate", "export", "import_rule", "search", "list_rulesets",
    ),
)

# The `rule` subcommand.
RULE_COMMAND: CommandSpec = CommandSpec(
    name="rule",
    description="Manage and inspect rules.",
    flags=RULE_FLAGS,
    exclusive_groups=RULE_EXCLUSIVE_GROUPS,
)


# ============================================================
# `info` — program and environment info
# ============================================================

# Flags of the `info` subcommand.
INFO_FLAGS: tuple[FlagSpec, ...] = (
    # Version only.
    FlagSpec(
        name="version",
        long="--version",
        description="Print program version."
    ),
    # Everything as JSON.
    FlagSpec(
        name="json",
        long="--json",
        description="Emit version, author, contact, build, rule counts as JSON."
    ),
    # Author only.
    FlagSpec(
        name="author",
        long="--author",
        description="Print author name only."
    ),
    # Contact only.
    FlagSpec(
        name="contact",
        long="--contact",
        description="Print contact email only."
    ),
    # Build information.
    FlagSpec(
        name="build",
        long="--build",
        description="Print build date, commit hash, compiler/runtime info."
    ),
    # Rule counts.
    FlagSpec(
        name="rules_count",
        long="--rules-count", description="Print number of available categories/rules."),
    # Plain output.
    FlagSpec(
        name="plain",
        long="--plain",
        description="Force uncolored single-line output for log scraping."
    ),
    # JSON report schema.
    FlagSpec(
        name="schema",
        long="--schema",
        description="Print the JSON schema used by `check --format json`."
    ),
    # Resolved config paths.
    FlagSpec(
        name="config_path",
        long="--config-path",
        description="Print the resolved config/rule path(s) in effect."
    ),
    # Environment preflight.
    FlagSpec(
        name="check_env",
        long="--check-env",
        description="Verify runtime dependencies and environment setup."
    ),
    # License.
    FlagSpec(
        name="license",
        long="--license",
        description="Print license information."
    ),
    # Installed addons.
    FlagSpec(
        name="addons",
        long="--addons",
        description="Print one line per installed addon: name, version, state for this project, API.",
        since="3.0.0",
    ),
    # Key of the result cache for CI (plan 32, TEAM-04).
    FlagSpec(
        name="cache_key",
        long="--cache-key",
        description="Print a key for the CI cache of the result cache: a hash of the JCCS version, the enabled addons and the project configuration.",
        since="3.8.0",
    ),
)

# `info` flags that select what to print, at most one per run; and output styles that cannot be combined.
INFO_EXCLUSIVE_GROUPS: tuple[tuple[str, ...], ...] = (
    ("version", "author", "contact", "build", "rules_count", "schema", "config_path", "check_env", "license", "addons", "cache_key"),
    ("json", "plain"),
)

# The `info` subcommand.
INFO_COMMAND: CommandSpec = CommandSpec(
    name="info",
    description="Program and environment info (CI-friendly).",
    flags=INFO_FLAGS,
    exclusive_groups=INFO_EXCLUSIVE_GROUPS,
)


# ============================================================
# `update` — update JCCS itself
# ============================================================

# Flags of the `update` subcommand.
UPDATE_FLAGS: tuple[FlagSpec, ...] = (
    # Check only.
    FlagSpec(
        name="check",
        long="--check",
        description="Check for an available update without installing."
    ),
    # Release channel.
    FlagSpec(
        name="channel",
        long="--channel",
        description="Choose the update channel.",
        values=(ValueSpec("channel", UpdateChannel),),
        default=UpdateChannel.STABLE,
    ),
    # Non-interactive.
    FlagSpec(
        name="yes",
        short="-y",
        long="--yes",
        description="Skip the confirmation prompt."
    ),
    # JSON output.
    FlagSpec(
        name="json",
        long="--json",
        description="Report update availability/result as JSON."
    ),
    # Pin a version.
    FlagSpec(
        name="pin",
        long="--pin",
        description="Lock the installation to a specific version.",
        values=(ValueSpec("version", non_empty_str, requirement="version, e.g. 3.3.0"),),
    ),
    # Roll back.
    FlagSpec(
        name="rollback",
        long="--rollback",
        description="Revert to the previously installed version.",
        conflicts=("pin", "channel"),
    ),
    # Release notes.
    FlagSpec(
        name="notes",
        long="--notes",
        description="Print the changelog for the latest (or --pin'd) version."
    ),
)

# `update` flags that select an action, at most one per run.
UPDATE_EXCLUSIVE_GROUPS: tuple[tuple[str, ...], ...] = (
    ("check", "rollback", "notes"),
)

# The `update` subcommand.
UPDATE_COMMAND: CommandSpec = CommandSpec(
    name="update",
    description="Update JCCS itself.",
    flags=UPDATE_FLAGS,
    exclusive_groups=UPDATE_EXCLUSIVE_GROUPS,
)


# ============================================================
# `test` — run JCCS's own internal test suite
# ============================================================

# Flags of the `test` subcommand.
TEST_FLAGS: tuple[FlagSpec, ...] = (
    # Test name filter.
    FlagSpec(
        name="filter",
        long="--filter",
        description="Run only tests matching a name pattern.",
        values=(ValueSpec("pattern", non_empty_str, requirement="test ID glob, or a group such as selftest/rules"),),
    ),
    # Report format.
    FlagSpec(
        name="format",
        short="-f",
        long="--format",
        description="Report format: text (each test printed as soon as it has run, as [i/N], then a summary), json or junit for CI dashboards. A test that cannot run on this machine is SKIP and does not fail the run.",
        values=(ValueSpec("format", SelfTestFormat),),
        default=SelfTestFormat.TEXT,
    ),
    # Report destination.
    FlagSpec(
        name="output",
        short="-o",
        long="--output",
        description="Write the test report to a file.",
        values=(VALUE_PATH,),
    ),
    # List suites only.
    FlagSpec(
        name="list",
        long="--list",
        description="List available internal test suites without running them.",
        conflicts=("seed", "timeout"),
    ),
    # Ordering seed.
    FlagSpec(
        name="seed",
        long="--seed",
        description="Seed for reproducible randomized test ordering.",
        values=(ValueSpec("n", int),),
    ),
    # Per-test time budget.
    FlagSpec(
        name="timeout",
        long="--timeout",
        description="Fail a test if it exceeds this duration.",
        values=(VALUE_SECONDS,),
    ),
)

# The `test` subcommand.
TEST_COMMAND: CommandSpec = CommandSpec(
    name="test",
    description="Run JCCS's own internal test suite.",
    flags=TEST_FLAGS,
)


# ============================================================
# `history` — recorded check runs
# ============================================================

# Flags of the `history` subcommand (plan 13, section 9).
HISTORY_FLAGS: tuple[FlagSpec, ...] = (
    # Project.
    FlagSpec(
        name="root",
        short="-r",
        long="--root",
        description="Project whose history is shown.",
        values=(VALUE_PATH,),
        default=Path("."),
        since="2.2.0",
    ),
    # Number of rows.
    FlagSpec(
        name="limit",
        long="--limit",
        description="Number of runs (or projects) shown, 0 for all (default 20; with --graph, the terminal width).",
        values=(ValueSpec("n", non_negative_int, requirement="number >= 0, 0 for all"),),
        since="2.2.0",
    ),
    # Oldest run shown.
    FlagSpec(
        name="since",
        long="--since",
        description="Show the runs started since a date (2026-11-01) or a duration (30m, 12h, 7d, 2w).",
        values=(ValueSpec("when", non_empty_str, requirement="date (2026-11-01) or duration (30m, 12h, 7d, 2w)"),),
        since="2.2.0",
    ),
    # Partial runs too.
    FlagSpec(
        name="all_scopes",
        long="--all-scopes",
        description="Include partial runs (paths, --changed-only, --only, --include) besides full runs.",
        since="2.2.0",
    ),
    # Chart instead of the table.
    FlagSpec(
        name="graph",
        long="--graph",
        description="Draw a terminal chart of the runs instead of the table.",
        conflicts=("json",),
        since="2.2.0",
    ),
    # Value drawn by the chart.
    FlagSpec(
        name="metric",
        long="--metric",
        description="Value drawn by --graph.",
        values=(ValueSpec("metric", HistoryMetric),),
        default=HistoryMetric.COUNTED,
        requires=("graph",),
        since="2.2.0",
    ),
    # Registry of the projects.
    FlagSpec(
        name="projects",
        long="--projects",
        description="List every recorded project with its last result.",
        conflicts=("graph", "since", "all_scopes"),
        since="2.2.0",
    ),
    # Remove recorded runs.
    FlagSpec(
        name="forget",
        long="--forget",
        description="Remove the history of the project (asks for confirmation).",
        conflicts=("graph", "projects", "limit", "since", "all_scopes"),
        since="2.2.0",
    ),
    # Every project.
    FlagSpec(
        name="all",
        long="--all",
        description="With --forget, remove the history of every project.",
        requires=("forget",),
        since="2.2.0",
    ),
    # No confirmation.
    FlagSpec(
        name="yes",
        short="-y",
        long="--yes",
        description="Do not ask for confirmation before --forget.",
        requires=("forget",),
        since="2.2.0",
    ),
    # JSON output.
    FlagSpec(
        name="json",
        long="--json",
        description="Print the runs, the projects or the forgotten projects as JSON.",
        since="2.2.0",
    ),
)

# The `history` subcommand.
HISTORY_COMMAND: CommandSpec = CommandSpec(
    name="history",
    description="Show the recorded check runs of the project.",
    flags=HISTORY_FLAGS,
)


# ============================================================
# `explain` — why a rule exists
# ============================================================

# Flags of the `explain` subcommand (plan 15, section 2).
EXPLAIN_FLAGS: tuple[FlagSpec, ...] = (
    # Every known code.
    FlagSpec(
        name="list",
        long="--list",
        description="Print every code with its title, one per line.",
        since="2.2.0",
    ),
    # JSON output.
    FlagSpec(
        name="json",
        long="--json",
        description="Print the explanation (or the list) as JSON.",
        since="2.2.0",
    ),
    # Every example.
    FlagSpec(
        name="examples",
        long="--examples",
        description="Show every example of the rule, untruncated, instead of the first bad and good ones.",
        conflicts=("no_examples", "list"),
        since="2.2.0",
    ),
    # No example.
    FlagSpec(
        name="no_examples",
        long="--no-examples",
        description="Show no example.",
        conflicts=("examples", "list"),
        since="2.2.0",
    ),
    # Configuration file.
    FlagSpec(
        name="config",
        short="-c",
        long="--config",
        description="Configuration file (or directory) whose values are shown as the effective ones.",
        values=(VALUE_PATH,),
        since="2.2.0",
    ),
    # Project.
    FlagSpec(
        name="root",
        short="-r",
        long="--root",
        description="Directory where the project discovery starts (default: the current directory).",
        values=(VALUE_PATH,),
        default=Path("."),
        since="2.2.0",
    ),
    # Ruleset.
    FlagSpec(
        name="ruleset",
        long="--ruleset",
        description="Ruleset of a language for the effective values shown and for --list (repeatable): linux, or c=linux.",
        values=(VALUE_RULESET,),
        repeat=RepeatPolicy.ACCUMULATE,
        default=(),
        since="3.0.0",
    ),
)

# The `explain` subcommand.
EXPLAIN_COMMAND: CommandSpec = CommandSpec(
    name="explain",
    description="Explain why a rule exists, how it is set in the project and how to fix or turn it off.",
    flags=EXPLAIN_FLAGS,
    operands=ValueSpec("code", non_empty_str),
    operand_help="Code to explain: rule code, qualified rule ID, check selector, alias or internal code (not with --list).",
    single_operand=True,
)


# ============================================================
# `stats` — statistics of the project
# ============================================================

# Flags of the `stats` subcommand (plan 13, section 8.4). `stats` never analyses: it reads the snapshot of the last
# full `check` run of the project.
STATS_FLAGS: tuple[FlagSpec, ...] = (
    # Project.
    FlagSpec(
        name="root",
        short="-r",
        long="--root",
        description="Project whose last recorded check is shown.",
        values=(VALUE_PATH,),
        default=Path("."),
        since="2.2.0",
    ),
    # Sections shown.
    FlagSpec(
        name="by",
        long="--by",
        description="Show only this section (repeatable); the totals are always shown.",
        values=(ValueSpec("section", StatsSection),),
        repeat=RepeatPolicy.ACCUMULATE,
        default=(),
        since="2.2.0",
    ),
    # Rows per section.
    FlagSpec(
        name="top",
        long="--top",
        description="Rows per section (the severities section is never cut).",
        values=(ValueSpec("n", positive_int),),
        default=DEFAULT_STATS_TOP,
        since="2.2.0",
    ),
    # Rows without failing findings.
    FlagSpec(
        name="all_rows",
        long="--all-rows",
        description="Also list the rules, files, categories and folders that have no failing finding (always in JSON).",
        since="2.2.0",
    ),
    # Chart instead of the tables.
    FlagSpec(
        name="graph",
        long="--graph",
        description="Draw each section as horizontal bars (failing findings, then the others) instead of a table.",
        conflicts=("json",),
        since="2.2.0",
    ),
    # JSON output.
    FlagSpec(
        name="json",
        long="--json",
        description="Print the statistics as JSON.",
        since="2.2.0",
    ),
    # Failure threshold.
    FlagSpec(
        name="fail_on",
        long="--fail-on",
        description="Lowest severity of a counted finding (default: the one of the recorded check).",
        values=(ValueSpec("level", SeverityLevel),),
        since="2.2.0",
    ),
    # Lowest severity in the tables.
    FlagSpec(
        name="min_severity",
        long="--min-severity",
        description="Lowest severity entering the section tables.",
        values=(ValueSpec("level", SeverityLevel),),
        default=SeverityLevel.INFO,
        since="2.2.0",
    ),
)

# The `stats` subcommand.
STATS_COMMAND: CommandSpec = CommandSpec(
    name="stats",
    description="Show statistics of the last full check of the project: totals, density, and the rules, files and directories with most findings.",
    flags=STATS_FLAGS,
)


# ============================================================
# `score` — score of the last check
# ============================================================

# Flags of the `score` subcommand (plan 13, section 7.7). `score` never analyses: it reads the snapshot of the last
# full `check` run of the project.
SCORE_FLAGS: tuple[FlagSpec, ...] = (
    # Project.
    FlagSpec(
        name="root",
        short="-r",
        long="--root",
        description="Project whose last recorded full check is scored.",
        values=(VALUE_PATH,),
        default=Path("."),
        since="2.2.0",
    ),
    # JSON output.
    FlagSpec(
        name="json",
        long="--json",
        description="Print the score as JSON.",
        conflicts=("shields",),
        since="2.2.0",
    ),
    # SVG badge.
    FlagSpec(
        name="badge",
        long="--badge",
        description="Also write an SVG badge of the score to this file.",
        values=(VALUE_PATH,),
        since="2.2.0",
    ),
    # shields.io endpoint.
    FlagSpec(
        name="shields",
        long="--shields",
        description="Print the shields.io endpoint JSON instead of the text.",
        conflicts=("json",),
        since="2.2.0",
    ),
    # Minimum score.
    FlagSpec(
        name="fail_under",
        long="--fail-under",
        description="Exit 84 when the score is below N (0 to 100).",
        values=(ValueSpec("n", non_negative_int, requirement="score, 0 to 100"),),
        since="2.2.0",
    ),
    # Strict score.
    FlagSpec(
        name="strict",
        long="--strict",
        description="Score as with check --strict: every severity counts and review items weigh 0.5.",
        since="2.2.0",
    ),
)

# The `score` subcommand.
SCORE_COMMAND: CommandSpec = CommandSpec(
    name="score",
    description="Show the score (0 to 100, A to F) of the last full check of the project, with a badge for READMEs.",
    flags=SCORE_FLAGS,
)


# ============================================================
# `doctor` — health of the installation and the project
# ============================================================

# Flags of the `doctor` subcommand (plan 16, section 4.1).
DOCTOR_FLAGS: tuple[FlagSpec, ...] = (
    # Project.
    FlagSpec(
        name="root",
        short="-r",
        long="--root",
        description="Directory where the project discovery starts (default: the current directory).",
        values=(VALUE_PATH,),
        default=Path("."),
        since="2.2.0",
    ),
    # Groups.
    FlagSpec(
        name="only",
        long="--only",
        description="Run only this group of checks (repeatable).",
        values=(ValueSpec("group", DoctorGroup),),
        repeat=RepeatPolicy.ACCUMULATE,
        default=(),
        since="2.2.0",
    ),
    # No network.
    FlagSpec(
        name="offline",
        long="--offline",
        description="Skip the update check, the only check that uses the network.",
        since="2.2.0",
    ),
    # JSON output.
    FlagSpec(
        name="json",
        long="--json",
        description="Print the results as JSON.",
        since="2.2.0",
    ),
    # Repairs.
    FlagSpec(
        name="fix",
        long="--fix",
        description="Apply the safe local repairs (after a confirmation), ask about each repair that runs an installer, then check again.",
        since="2.2.0",
    ),
    # No confirmation.
    FlagSpec(
        name="yes",
        short="-y",
        long="--yes",
        description="Do not ask for confirmation before --fix (the repairs that run an installer or edit a committed file still ask).",
        requires=("fix",),
        since="2.2.0",
    ),
    # No installer repair.
    FlagSpec(
        name="no_install",
        long="--no-install",
        description="With --fix, offer no repair that runs an installer or edits a committed file (CI, scripts).",
        requires=("fix",),
        since="3.6.0",
    ),
)

# The `doctor` subcommand.
DOCTOR_COMMAND: CommandSpec = CommandSpec(
    name="doctor",
    description="Check the installation, the shell files, the project and the global folder, and repair what is safe.",
    flags=DOCTOR_FLAGS,
)


# ============================================================
# `init` — set up a project
# ============================================================

# Flags of the `init` subcommand (plan 16, section 3.1).
INIT_FLAGS: tuple[FlagSpec, ...] = (
    # Project.
    FlagSpec(
        name="root",
        short="-r",
        long="--root",
        description="Directory to set up (default: the current directory; no upward search).",
        values=(VALUE_PATH,),
        default=Path("."),
        since="2.2.0",
    ),
    # Preset.
    FlagSpec(
        name="preset",
        long="--preset",
        description="Preset written into .JCCS/jccs.ini: a name from --list-presets (default: epitech), the path of a preset file, or none for the built-in defaults.",
        values=(ValueSpec("preset", non_empty_str),),
        since="2.2.0",
    ),
    # Preset list.
    FlagSpec(
        name="list_presets",
        long="--list-presets",
        description="List the available presets and where they come from, then exit.",
        conflicts=("preset", "force", "hooks", "install_completion", "install_prompt", "install_update_notice", "remove_update_notice", "gitignore",
                   "no_gitignore", "yes", "dry_run"),
        since="2.2.0",
    ),
    # Replace.
    FlagSpec(
        name="force",
        long="--force",
        description="Replace an edited jccs.ini, a foreign git hook or a foreign completion file, after a backup.",
        since="2.2.0",
    ),
    # Git hook.
    FlagSpec(
        name="hooks",
        long="--hooks",
        description="Install a git pre-commit hook, a pre-commit framework entry, or none.",
        values=(ValueSpec("kind", HookKind),),
        since="2.2.0",
    ),
    # Completion installation.
    FlagSpec(
        name="install_completion",
        long="--install-completion",
        description="Install the completion script of the shell of $SHELL (jccs --completion <shell> prints it).",
        since="3.0.0",
    ),
    # Prompt installation.
    FlagSpec(
        name="install_prompt",
        long="--install-prompt",
        description="Print how to add the JCCS segment to the prompt of the shell of $SHELL (jccs prompt prints the segment).",
        since="3.0.0",
    ),
    # Update notice in new terminals (plan 35, NOTICE-04).
    FlagSpec(
        name="install_update_notice",
        long="--install-update-notice",
        description="Show a line in new terminals when a JCCS update is available: add a block to the start-up file of each shell, after a backup.",
        conflicts=("remove_update_notice",),
        since="3.8.0",
    ),
    # Remove the update notice block (plan 35, NOTICE-04).
    FlagSpec(
        name="remove_update_notice",
        long="--remove-update-notice",
        description="Remove the update notice block from the shell start-up files; JCCS then prints the notice at the end of its output.",
        conflicts=("install_update_notice",),
        since="3.8.0",
    ),
    # Root .gitignore.
    FlagSpec(
        name="gitignore",
        long="--gitignore",
        description="Add .JCCS/cache/, .JCCS/logs/ and .JCCS/status to the root .gitignore (default).",
        conflicts=("no_gitignore",),
        since="2.2.0",
    ),
    # No root .gitignore.
    FlagSpec(
        name="no_gitignore",
        long="--no-gitignore",
        description="Leave the root .gitignore unchanged.",
        conflicts=("gitignore",),
        since="2.2.0",
    ),
    # No wizard.
    FlagSpec(
        name="yes",
        short="-y",
        long="--yes",
        description="Ask no question: use the flags and the defaults.",
        since="2.2.0",
    ),
    # Dry run.
    FlagSpec(
        name="dry_run",
        long="--dry-run",
        description="Print what would be done, write nothing.",
        since="2.2.0",
    ),
)

# The `init` subcommand.
INIT_COMMAND: CommandSpec = CommandSpec(
    name="init",
    description="Set up a project: .JCCS from a preset, git hook, shell completion and .gitignore.",
    flags=INIT_FLAGS,
)


# ============================================================
# `prompt` — shell prompt segment
# ============================================================

# Flags of the `prompt` subcommand (plan 14, section 5.11).
PROMPT_FLAGS: tuple[FlagSpec, ...] = (
    # Snippet of a shell.
    FlagSpec(
        name="shell",
        long="--shell",
        description="Print the prompt snippet of a shell, to source from its startup file.",
        values=(ValueSpec("shell", PromptShell),),
        since="2.2.0",
    ),
    # Segment of the current directory.
    FlagSpec(
        name="status",
        long="--status",
        description="Print the prompt segment of the project of the current directory.",
        since="2.2.0",
    ),
    # Symbol set.
    FlagSpec(
        name="symbols",
        long="--symbols",
        description="Symbols of the segment: ascii, unicode or nerd (Nerd Font icons).",
        values=(ValueSpec("symbols", PromptSymbols),),
        default=PromptSymbols.UNICODE,
        since="2.2.0",
    ),
)

# `prompt` flags that select an action, at most one per run.
PROMPT_EXCLUSIVE_GROUPS: tuple[tuple[str, ...], ...] = (
    ("shell", "status"),
)

# The `prompt` subcommand.
PROMPT_COMMAND: CommandSpec = CommandSpec(
    name="prompt",
    description="Show the last check result in the shell prompt.",
    flags=PROMPT_FLAGS,
    exclusive_groups=PROMPT_EXCLUSIVE_GROUPS,
)


# ============================================================
# `ui` — terminal user interface
# ============================================================

# Flags of the `ui` subcommand (plan 17 section 2, ui/01 UIN-13).
UI_FLAGS: tuple[FlagSpec, ...] = (
    # First tab.
    FlagSpec(
        name="screen",
        long="--screen",
        description="Tab shown at start (history is an alias of insights).",
        values=(ValueSpec("screen", UiScreen),),
        since="2.2.0",
    ),
    # Live mode from the start.
    FlagSpec(
        name="watch",
        long="--watch",
        description="Start in live mode: check again after every file change.",
        since="2.2.0",
    ),
    # Colour theme.
    FlagSpec(
        name="theme",
        long="--theme",
        description="Colour theme (default: [ui] theme, else jccs-dark); any Textual theme name is accepted.",
        values=(ValueSpec("name", non_empty_str),),
        since="2.2.0",
    ),
    # Mouse support off.
    FlagSpec(
        name="no_mouse",
        long="--no-mouse",
        description="Disable mouse support (the terminal keeps its own text selection).",
        since="2.2.0",
    ),
    # Configuration file.
    FlagSpec(
        name="config",
        short="-c",
        long="--config",
        description="Use a specific .ini config file/dir instead of the project one.",
        values=(VALUE_PATH,),
        since="2.2.0",
    ),
    # Ruleset.
    FlagSpec(
        name="ruleset",
        long="--ruleset",
        description="Ruleset of a language for the runs of this session (repeatable): linux, or c=linux; wins over [rulesets].",
        values=(VALUE_RULESET,),
        repeat=RepeatPolicy.ACCUMULATE,
        default=(),
        since="3.0.0",
    ),
    # Honour no inline directive in the checks of the session (plan 25, section 7.4).
    FlagSpec(
        name="no_suppressions",
        long="--no-suppressions",
        description="Every check of the session honours no inline suppression directive (audits); its runs are not recorded in the history.",
        since="3.5.0",
    ),
    # Memory budget of the checks of the session (plan 38, MEM-07).
    FlagSpec(
        name="max_memory",
        long="--max-memory",
        description="Every check of the session stops with exit 4 before it uses more memory than this size (768M, 1G); wins over [jccs] max_memory; none lifts it.",
        values=(VALUE_MEMORY,),
        since="3.9.2",
    ),
)

# The `ui` subcommand.
UI_COMMAND: CommandSpec = CommandSpec(
    name="ui",
    description="Open the terminal user interface: every jccs command with mouse and keyboard.",
    flags=UI_FLAGS,
    operands=VALUE_PATH,
    operand_help="Project directory (default: the project of the current directory, else the Projects tab).",
    single_operand=True,
)


# ============================================================
# `addons` — installed addons
# ============================================================

# Version of the JSON printed by `jccs addons --json` (plan 18, section 6.2).
ADDONS_SCHEMA_VERSION: int = 1

# Flags of the `addons` subcommand (plan 18, section 6.2).
ADDONS_FLAGS: tuple[FlagSpec, ...] = (
    # Every installed addon.
    FlagSpec(
        name="list",
        long="--list",
        description="List every installed addon with its version, source, API and state for this project (default); with --test, list the test cases without running them.",
        since="3.0.0",
    ),
    # One addon.
    FlagSpec(
        name="show",
        long="--show",
        description="Show the manifest of one installed addon: languages, config keys, rulesets, presets, rules count, install command.",
        values=(ValueSpec("name", non_empty_str, requirement="name of an installed addon"),),
        since="3.0.0",
    ),
    # Full load.
    FlagSpec(
        name="check",
        long="--check",
        description="Load every installed addon (or the one named as operand) fully: references, rulesets, presets; exit 3 on a broken addon.",
        since="3.0.0",
    ),
    # Shipped checks.
    FlagSpec(
        name="test",
        long="--test",
        description="Run the checks every installed addon (or the one named as operand) ships: manifest, rule examples, native suppression examples, self-test cases; exit 84 when one fails.",
        since="3.0.0",
    ),
    # JSON output.
    FlagSpec(
        name="json",
        long="--json",
        description="Print the result as JSON (with --test: the JSON test report, like --format json).",
        since="3.0.0",
    ),
    # Test name filter.
    FlagSpec(
        name="filter",
        long="--filter",
        description="With --test: run only the tests whose ID matches a glob, or a group (addons/sample/rules).",
        values=(ValueSpec("pattern", non_empty_str, requirement="test ID glob, or a group such as addons/<name>/rules"),),
        requires=("test",),
        since="3.0.0",
    ),
    # Report format.
    FlagSpec(
        name="format",
        short="-f",
        long="--format",
        description="With --test: report format, text (each test printed as soon as it has run, then a summary), json or junit.",
        values=(ValueSpec("format", SelfTestFormat),),
        default=SelfTestFormat.TEXT,
        requires=("test",),
        conflicts=("json",),
        since="3.0.0",
    ),
    # Report destination.
    FlagSpec(
        name="output",
        short="-o",
        long="--output",
        description="With --test: write the test report to a file.",
        values=(VALUE_PATH,),
        requires=("test",),
        since="3.0.0",
    ),
    # Ordering seed.
    FlagSpec(
        name="seed",
        long="--seed",
        description="With --test: seed for a reproducible random order of the tests.",
        values=(ValueSpec("n", int),),
        requires=("test",),
        conflicts=("list",),
        since="3.0.0",
    ),
    # Per-test time budget.
    FlagSpec(
        name="timeout",
        long="--timeout",
        description="With --test: fail a test that runs longer than this duration.",
        values=(VALUE_SECONDS,),
        requires=("test",),
        conflicts=("list",),
        since="3.0.0",
    ),
)

# `addons` flags that select an action, at most one per run (`--list` with `--test` lists the test cases).
ADDONS_EXCLUSIVE_GROUPS: tuple[tuple[str, ...], ...] = (
    ("list", "show", "check"),
    ("show", "check", "test"),
)

# The `addons` subcommand.
ADDONS_COMMAND: CommandSpec = CommandSpec(
    name="addons",
    description="List, show, check and test the installed addons (read-only).",
    flags=ADDONS_FLAGS,
    exclusive_groups=ADDONS_EXCLUSIVE_GROUPS,
    operands=ValueSpec("name", non_empty_str),
    operand_help="Addon checked by --check or tested by --test (default: every installed addon).",
    single_operand=True,
)


# ============================================================
# COMMAND TREE
# ============================================================

# Root of the command tree: the program, its global flags and every subcommand. Give it to `ArgumentParser`.
ROOT_COMMAND: CommandSpec = CommandSpec(
    name=PROGRAM_NAME,
    description=PROGRAM_DESCRIPTION,
    flags=GLOBAL_FLAGS,
    subcommands=(CHECK_COMMAND, WATCH_COMMAND, FORMAT_COMMAND, RULE_COMMAND, INFO_COMMAND, UPDATE_COMMAND, TEST_COMMAND, EXPLAIN_COMMAND, STATS_COMMAND, SCORE_COMMAND, HISTORY_COMMAND, DOCTOR_COMMAND, INIT_COMMAND, PROMPT_COMMAND, UI_COMMAND, ADDONS_COMMAND),
    exclusive_groups=GLOBAL_EXCLUSIVE_GROUPS,
)

# Lone surrogates that `surrogateescape` decoding leaves for the bytes of a file that are not UTF-8 (`\udce9` for the
# byte 0xe9): a diagnostic shows them as `\xe9`, since no output, cache or history store can encode them.
ESCAPED_BYTE_PATTERN: re.Pattern[str] = re.compile("[\udc80-\udcff]")
