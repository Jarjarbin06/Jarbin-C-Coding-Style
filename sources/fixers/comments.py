import datetime
import re
from abc import abstractmethod
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from pathlib import PurePath, PurePosixPath
from types import MappingProxyType

from sources.analysis.directives import Directive
from sources.analysis.source import Line, visual_width
from sources.analysis.syntax import Node
from sources.analysis.tokens import Token
from sources.analysis.unit import CUnit, FunctionInfo
from sources.constants import CONDITIONAL_BRANCHES, CONDITIONAL_OPENERS
from sources.diagnostics.model import Location
from sources.enums import TokenKind
from sources.fixers.base import Fixer, leading_whitespace, token_at
from sources.fixers.conflicts import apply_edits
from sources.fixers.model import Edit, FixContext
from sources.fixers.statements import move_lines, removal_drop
from sources.fixers.verify import MAKE_CONTINUATION, comments_only, make_comments_only, token_permutation
from sources.rules.primitives.comments import COMMENT_DELIMITERS, DEFINED_PATTERN
from sources.rules.primitives.layout import starts_line


# Longest line of a GNU comment template, in columns (CGNU-F1: 79 columns).
GNU_MAX_COLUMNS: int = 79

# Longest line of a kernel-doc template, in columns (CLINUX-F1: 80 columns).
LINUX_MAX_COLUMNS: int = 80

# Width of a tabulation when the length of a template line is measured (GNU and Linux: 8 columns).
TEMPLATE_TAB_WIDTH: int = 8

# Opening, continuation prefix and closing of a GNU comment: text starts after "/* ", following lines are aligned
# under it, and the comment ends with two spaces after the last sentence (GNU Coding Standards, 5.2).
GNU_OPENING: str = "/* "
GNU_CONTINUATION: str = "   "
GNU_CLOSING: str = "  */"

# Qualifiers that may surround `void` in the return type of a function that returns nothing.
VOID_WORDS: frozenset[str] = frozenset({"void", "const", "volatile"})

# A condition made of one identifier, negated as `not X` (anything else is negated as `not (X)`).
SIMPLE_CONDITION: re.Pattern[str] = re.compile(r"\w+")

# Parameters that tell the checks of `comment_conditional` apart (plan 28, V-47): CLINUX-H2 `endif_comment` (Linux form,
# no sense) and CGNU-G7 `sense` (an existing comment rewritten).
LINUX_ENDIF_ASPECT: str = "endif_comment"
SENSE_MODE: str = "sense"

# A comment that states nothing but a condition, with or without its negation (`X`, `not X`, `!X`, `not (X)`).
STATED_CONDITION: re.Pattern[str] = re.compile(r"(?:not\s+|!\s*)?(\S.*)")

# Words that mark a leading comment as an Epitech header (compared in upper case): such a header is repaired in place.
EPITECH_MARK: str = "EPITECH PROJECT"

# Year written after the mark of an Epitech header (`EPITECH PROJECT, 2026`); only a four-digit year is kept.
EPITECH_YEAR: re.Pattern[str] = re.compile(r"EPITECH PROJECT\s*,?\s*(\d{4})(?!\d)", re.IGNORECASE)

# Line of an Epitech header that introduces the description.
EPITECH_DESCRIPTION_MARK: re.Pattern[str] = re.compile(r"file\s+description\s*:?", re.IGNORECASE)

# Project name written in a header when the project has no directory (in-memory projects, root ".").
PLACEHOLDER_PROJECT_NAME: str = "project_name"

# Description written in a header that has none ({name}: the file name).
PLACEHOLDER_DESCRIPTION: str = "Describe the purpose of {name}."

# Opening line, line prefix and closing line of the Epitech header, by language (C-G1 for C, the `make` set for
# Makefiles).
EPITECH_HEADER_FORMS: Mapping[str, tuple[str, str, str]] = MappingProxyType({
    "c": ("/*", "**", "*/"),
    "make": ("##", "##", "##"),
})


def first_on_line(context: FixContext, token: Token) -> Line | None:
    """
        Line of a token when only spaces and tabs come before it on that line (a template can then go above it).

        Parameters
        ----------
        context : FixContext
            File, diagnostic and check parameters.
        token : Token
            First token of the documented item.

        Returns
        ----------
        Line | None
            The line, or None when other code shares the line.
    """
    line: Line | None = context.line(token.line)
    if line is None or line.text[:token.offset - line.start].strip(" \t") != "":
        return None
    return line


def starts_file(unit: CUnit, token: Token) -> bool:
    """
        Whether a token is the first token of its file that is not whitespace or a line break.

        Parameters
        ----------
        unit : CUnit
            The file.
        token : Token
            The token.

        Returns
        ----------
        bool
            True when nothing but layout comes before it.
    """
    return all(item.kind in (TokenKind.WHITESPACE, TokenKind.NEWLINE) for item in unit.tokens[:token.index])


def fits(lines: list[str], limit: int) -> bool:
    """
        Whether every line of a template is at most `limit` columns wide.

        Parameters
        ----------
        lines : list[str]
            The lines, indentation included.
        limit : int
            Most columns.

        Returns
        ----------
        bool
            True when every line fits.
    """
    return all(visual_width(line, TEMPLATE_TAB_WIDTH) <= limit for line in lines)


def gnu_comment(sentences: list[str], indent: str, limit: int = GNU_MAX_COLUMNS) -> list[str] | None:
    """
        A GNU block comment holding sentences: each sentence starts a line, long sentences are wrapped under the
        text of the first line, and the comment closes with two spaces after the last period.

        Parameters
        ----------
        sentences : list[str]
            The sentences, each ending with a period.
        indent : str
            Indentation of the comment.
        limit : int
            Most columns of a line.

        Returns
        ----------
        list[str] | None
            The lines with their indentation, or None when a word cannot fit.
    """
    lines: list[str] = []
    for number, sentence in enumerate(sentences):
        words: list[str] = sentence.split(" ")
        if number == len(sentences) - 1:
            words[-1] += GNU_CLOSING
        current: str = indent + (GNU_OPENING if number == 0 else GNU_CONTINUATION) + words[0]
        for word in words[1:]:
            if visual_width(f"{current} {word}", TEMPLATE_TAB_WIDTH) <= limit:
                current += " " + word
            else:
                lines.append(current)
                current = indent + GNU_CONTINUATION + word
        lines.append(current)
    return lines if fits(lines, limit) else None


def insert_above(context: FixContext, line: Line, lines: list[str]) -> tuple[Edit, ...]:
    """
        Edit inserting template lines (indentation included) right above a line.

        Parameters
        ----------
        context : FixContext
            File, diagnostic and check parameters (end of line of the file).
        line : Line
            The line the template documents.
        lines : list[str]
            The template.

        Returns
        ----------
        tuple[Edit, ...]
            The insertion.
    """
    return (Edit(line.start, line.start, "".join(text + context.eol for text in lines)),)


def returns_value(function: FunctionInfo) -> bool:
    """
        Whether a function returns a value (its return type is not plain `void`).

        Parameters
        ----------
        function : FunctionInfo
            The function definition.

        Returns
        ----------
        bool
            True unless it returns `void`.
    """
    words: set[str] = set(str(function.node.fields.get("return_type", "")).split())
    return not ("void" in words and words <= VOID_WORDS and function.declarator.fields.get("pointer_depth", 0) == 0)


def function_of(context: FixContext, unit: CUnit) -> FunctionInfo | None:
    """
        Function definition a diagnostic is located on (its first token).

        Parameters
        ----------
        context : FixContext
            File, diagnostic and check parameters.
        unit : CUnit
            The file.

        Returns
        ----------
        FunctionInfo | None
            The function, or None.
    """
    location: Location = context.diagnostic.location
    for function in unit.functions:
        first: Token | None = function.node.first
        if first is not None and first.line == location.line and first.column == location.column:
            return function
    return None


class CommentTemplate(Fixer):
    """
        Base of the fixers that insert a documentation template (unsafe fixes): the documented item's parts are
        filled from the code, and short "Describe ..." sentences stand for the prose a human writes. The proposed
        edits are applied in memory and refused (no edit) when anything but comments, whitespace and line breaks
        would change (`comments_only`, the proof of the fixer: `proof`).
        (Fixer)
    """

    languages = ("c",)
    proves_comments_only = True
    proofs = ("comments_only",)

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
        edits: tuple[Edit, ...] = self.template(context, context.unit)
        if not edits or not self.proof(context, apply_edits(context.source.text, edits)):
            return ()
        return edits

    @abstractmethod
    def template(self, context: FixContext, unit: CUnit) -> tuple[Edit, ...]:
        """
            Edits inserting the template of the diagnostic.

            Parameters
            ----------
            context : FixContext
                File, diagnostic and check parameters.
            unit : CUnit
                The file.

            Returns
            ----------
            tuple[Edit, ...]
                The edits (empty when no template can be inserted).
        """


class InsertFunctionComment(CommentTemplate):
    """
        CGNU-F3: insert a GNU comment before a function definition: what it does, each argument named in upper case,
        the variable arguments, and the return value unless it returns `void`. A function that starts the file is
        left alone, since the first comment of a file is its header (CGNU-G3): it is fixed once the header is in.
        (CommentTemplate)
    """

    kind = "insert_function_comment"
    description = "insert a function comment template"

    def template(self, context: FixContext, unit: CUnit) -> tuple[Edit, ...]:
        """
            Edits inserting the template of the diagnostic.

            Parameters
            ----------
            context : FixContext
                File, diagnostic and check parameters.
            unit : CUnit
                The file.

            Returns
            ----------
            tuple[Edit, ...]
                The edits (empty when no template can be inserted).
        """
        function: FunctionInfo | None = function_of(context, unit)
        first: Token | None = function.node.first if function is not None else None
        if function is None or first is None or starts_file(unit, first):
            return ()
        line: Line | None = first_on_line(context, first)
        if line is None:
            return ()
        sentences: list[str] = [f"Describe what {function.name} does."]
        sentences += [f"{parameter.name.upper()}: describe its meaning and any unusual value." for parameter in function.parameters if parameter.name]
        if function.variadic:
            sentences.append("Describe the variable arguments.")
        if returns_value(function):
            sentences.append("Return: describe the meaning of the return value.")
        lines: list[str] | None = gnu_comment(sentences, leading_whitespace(line))
        return insert_above(context, line, lines) if lines is not None else ()


class InsertVariableComment(CommentTemplate):
    """
        CGNU-G6: insert a GNU comment saying what a static or global variable holds before its declaration (every
        variable of the declaration is named). A declaration that starts the file is left alone (see
        `insert_function_comment`).
        (CommentTemplate)
    """

    kind = "insert_variable_comment"
    description = "insert a variable comment template"

    def template(self, context: FixContext, unit: CUnit) -> tuple[Edit, ...]:
        """
            Edits inserting the template of the diagnostic.

            Parameters
            ----------
            context : FixContext
                File, diagnostic and check parameters.
            unit : CUnit
                The file.

            Returns
            ----------
            tuple[Edit, ...]
                The edits (empty when no template can be inserted).
        """
        location: Location = context.diagnostic.location
        declaration: Node | None = None
        for variable in unit.variables:
            first: Token | None = variable.declaration.first
            if first is not None and first.line == location.line and first.column == location.column:
                declaration = variable.declaration
                break
        if declaration is None or declaration.first is None or starts_file(unit, declaration.first):
            return ()
        line: Line | None = first_on_line(context, declaration.first)
        if line is None:
            return ()
        names: list[str] = [variable.name for variable in unit.variables if variable.declaration is declaration]
        subject: str = names[0] if len(names) == 1 else ", ".join(names[:-1]) + " and " + names[-1]
        lines: list[str] | None = gnu_comment([f"Describe what {subject} {'holds' if len(names) == 1 else 'hold'}."], leading_whitespace(line))
        return insert_above(context, line, lines) if lines is not None else ()


class InsertFileHeader(CommentTemplate):
    """
        CGNU-G3: insert a GNU header comment at the top of a file that starts with code: the file name, then the
        purpose of the file, or what the program is for in the file that defines `main`; an empty line follows.
        (CommentTemplate)
    """

    kind = "insert_file_header"
    description = "insert a file header comment template"

    def template(self, context: FixContext, unit: CUnit) -> tuple[Edit, ...]:
        """
            Edits inserting the template of the diagnostic.

            Parameters
            ----------
            context : FixContext
                File, diagnostic and check parameters.
            unit : CUnit
                The file.

            Returns
            ----------
            tuple[Edit, ...]
                The edits (empty when no template can be inserted).
        """
        first: Token | None = next((token for token in unit.tokens if token.kind not in (TokenKind.WHITESPACE, TokenKind.NEWLINE)), None)
        if first is None or first.kind is TokenKind.COMMENT:
            return ()
        name: str = PurePosixPath(unit.path).name
        purpose: str = "describe what the program is for." if any(function.name == "main" for function in unit.functions) else "describe the purpose of this file."
        lines: list[str] | None = gnu_comment([f"{name} -- {purpose}"], "")
        if lines is None:
            return ()
        blank: bool = len(context.source.lines) > 0 and context.source.lines[0].is_blank
        return (Edit(0, 0, "".join(text + context.eol for text in lines) + ("" if blank else context.eol)),)


def current_year() -> int:
    """
        Current year of the local clock (the year of a new Epitech header).

        Returns
        ----------
        int
            The year.
    """
    return datetime.date.today().year


def project_name(root: str) -> str:
    """
        Project name of an Epitech header: the name of the project root, the directory holding `.JCCS/`
        (`ProjectContext.root`); `PLACEHOLDER_PROJECT_NAME` for an in-memory project (root ".") or a nameless root.

        Parameters
        ----------
        root : str
            Project root.

        Returns
        ----------
        str
            The name.
    """
    name: str = PurePath(root).name.strip() if root not in ("", ".") else ""
    return name or PLACEHOLDER_PROJECT_NAME


def header_items(lines: list[str], prefix: str) -> list[str]:
    """
        Text of the lines of a leading comment without their comment marks and spaces, empty lines left out.

        Parameters
        ----------
        lines : list[str]
            The lines, comment delimiters included.
        prefix : str
            Comment mark of the language (`*` for C, `#` for Make).

        Returns
        ----------
        list[str]
            The texts.
    """
    items: list[str] = []
    for line in lines:
        text: str = line.strip(" \t").lstrip(prefix).strip(" \t")
        if text:
            items.append(text)
    return items


def header_fields(items: list[str], year: int, name: str, path: str) -> tuple[int, str, list[str]]:
    """
        Year, project name and description of a header: those of an Epitech header (`items`, which hold its mark)
        when present, the given ones otherwise. The line after the mark is the project name unless it introduces
        the description; every other line but the description mark is kept as description.

        Parameters
        ----------
        items : list[str]
            Texts of the lines of the old header (`header_items`), or nothing for a new header.
        year : int
            Year used when the old header has no four-digit year.
        name : str
            Project name used when the old header has none.
        path : str
            Path of the file (its name goes in the placeholder description).

        Returns
        ----------
        tuple[int, str, list[str]]
            (year, project name, description lines).
    """
    description: list[str] = []
    mark: int | None = next((index for index, item in enumerate(items) if EPITECH_MARK in item.upper()), None)
    if mark is not None:
        found: re.Match[str] | None = EPITECH_YEAR.search(items[mark])
        year = int(found.group(1)) if found is not None else year
        after: list[str] = items[mark + 1:]
        if after and not EPITECH_DESCRIPTION_MARK.fullmatch(after[0]):
            name = after.pop(0)
        description = [item for item in items[:mark] + after if not EPITECH_DESCRIPTION_MARK.fullmatch(item)]
    return year, name, description or [PLACEHOLDER_DESCRIPTION.format(name=PurePosixPath(path).name)]


class InsertEpitechHeader(CommentTemplate):
    """
        C-G1 (`epitech` set) and the Makefile header of the `make` set: write the standard Epitech header at the top of
        the file. The project name is the name of the project root (`project_name`), the year is the current year
        (`year`, injectable), and the description a "Describe ..." sentence. A leading comment that holds
        `EPITECH PROJECT` is rewritten into the valid header, keeping its four-digit year, project name and
        description lines; any other leading comment stays, under a new header. A new header is followed by an empty
        line, as in the examples of the rules. The proof is `comments_only` for C and `make_comments_only` for Make.
        (CommentTemplate)

        Attributes
        ----------
        year : Callable[[], int]
            Clock giving the year of a new header (`current_year`; tests give a fixed one).
    """

    kind = "insert_epitech_header"
    description = "insert or repair the Epitech file header"
    languages = ("c", "make")

    def __init__(self, year: Callable[[], int] = current_year) -> None:
        """
            Build the fixer.

            Parameters
            ----------
            year : Callable[[], int]
                Clock giving the year of a new header.

            Returns
            ----------
            None
                Nothing.
        """
        self.year: Callable[[], int] = year

    def propose(self, context: FixContext) -> tuple[Edit, ...]:
        """
            Compute the edits (see class description): the template is refused when anything but comments and blank
            lines would change, or when the fixed file would still not match the `pattern` of the check (a header
            with CRLF line endings, which the patterns of C-G1 and of the Makefile header do not accept: in an
            `epitech` run, C-G6 converts them first and the header comes in the next pass).

            Parameters
            ----------
            context : FixContext
                File, diagnostic and check parameters.

            Returns
            ----------
            tuple[Edit, ...]
                The edits.
        """
        language: str = context.source.language
        if language not in EPITECH_HEADER_FORMS:
            return ()
        edits: tuple[Edit, ...] = self.template(context, context.unit)
        if not edits:
            return ()
        after: str = apply_edits(context.source.text, edits)
        pattern: object = context.parameters.get("pattern")
        if not self.proof(context, after) or (isinstance(pattern, re.Pattern) and pattern.match(after) is None):
            return ()
        return edits

    def proof(self, context: FixContext, after: str) -> bool:
        """
            Proof of the header (plan 28, C2): `make_comments_only` for a Makefile, `comments_only` for C.

            Parameters
            ----------
            context : FixContext
                File (text before the fix), diagnostic and check parameters.
            after : str
                Text of the file with the header.

            Returns
            ----------
            bool
                True when only the leading comments (Make) or comments and layout (C) changed.
        """
        prove: Callable[[str, str], bool] = make_comments_only if context.source.language == "make" else comments_only
        return prove(context.source.text, after)

    def template(self, context: FixContext, unit: CUnit | None) -> tuple[Edit, ...]:
        """
            Edits inserting the template of the diagnostic.

            Parameters
            ----------
            context : FixContext
                File, diagnostic and check parameters.
            unit : CUnit | None
                The file (None for a Makefile; unused).

            Returns
            ----------
            tuple[Edit, ...]
                The edits (empty when no template can be inserted).
        """
        language: str = context.source.language
        opening, prefix, closing = EPITECH_HEADER_FORMS[language]
        text: str = context.source.text
        first: Line | None = next((line for line in context.source.lines if not line.is_blank), None)
        comment: tuple[int, list[str]] | None = None
        if first is not None:
            comment = self._leading_comment(context, first, language)
            if comment is None and language == "c" and first.text.lstrip(" \t").startswith("/*"):
                return ()
        items: list[str] = header_items(comment[1], prefix[0]) if comment is not None else []
        epitech: bool = any(EPITECH_MARK in item.upper() for item in items)
        year, name, description = header_fields(items if epitech else [], self.year(), project_name(context.root), context.source.path)
        lines: list[str] = [opening, f"{prefix} EPITECH PROJECT, {year:04d}", f"{prefix} {name}", f"{prefix} File description:"]
        lines += [f"{prefix} {line}" for line in description] + [closing]
        eol: str = context.eol
        if comment is not None and epitech:
            rest: str = text[comment[0]:]
            return (Edit(0, comment[0], eol.join(lines) + ("" if rest == "" or rest[0] in "\r\n" else eol)),)
        if first is None:
            return (Edit(0, len(text), "".join(line + eol for line in lines)),)
        return (Edit(0, first.start, "".join(line + eol for line in lines) + eol),)

    @staticmethod
    def _leading_comment(context: FixContext, first: Line, language: str) -> tuple[int, list[str]] | None:
        """
            The comment that opens a file: for C a `/* */` comment starting the first line that is not blank, for
            Make the comment lines that follow each other from that line (with the lines a final backslash
            continues).

            Parameters
            ----------
            context : FixContext
                File, diagnostic and check parameters.
            first : Line
                First line that is not blank.
            language : str
                `c` or `make`.

            Returns
            ----------
            tuple[int, list[str]] | None
                (offset just after the comment, its lines), or None when the file does not start with a comment (or
                with an unterminated C comment).
        """
        text: str = context.source.text
        start: int = first.start + len(first.text) - len(first.text.lstrip(" \t"))
        if language == "c":
            if not text.startswith("/*", start):
                return None
            end: int = text.find("*/", start + 2)
            return (end + 2, text[start + 2:end].splitlines()) if end >= 0 else None
        lines: list[Line] = []
        continued: bool = False
        for line in context.source.lines[first.number - 1:]:
            comment: bool = line.text.lstrip(" \t").startswith("#")
            if not (comment or continued):
                break
            lines.append(line)
            continued = MAKE_CONTINUATION.search(line.text) is not None
        return (lines[-1].end, [line.text for line in lines]) if lines else None


@dataclass(slots=True)
class OpenConditional:
    """
        One open `#if` / `#ifdef` / `#ifndef` block while `comment_conditional` walks the directives of a file.
        (dataclass)

        Attributes
        ----------
        opener : Directive
            The opening directive.
        negated : bool
            Whether the code that follows runs when the condition is false (`#ifndef`, or after `#else`).
        has_elif : bool
            Whether it has an `#elif` branch.
        branch : Directive | None
            Last `#elif` branch seen (plan 28, V-58: its condition is the one an `#else` or `#endif` of the chain states).
    """

    opener: Directive
    negated: bool
    has_elif: bool = False
    branch: Directive | None = None


class CommentConditional(CommentTemplate):
    """
        CGNU-G7: write the condition of an `#else` or `#endif` as its comment, with its sense: after `#ifdef X` or
        `#if X`, `#else /* not X */` and `#endif /* X */` (or `/* not X */` after an `#else`); after `#ifndef X`, the
        opposite. `defined X` is reduced to `X`, and a condition that is not one identifier is negated as
        `not (...)`. In a chain with `#elif` branches (plan 28, V-58) the condition stated is the one of the last
        branch before the `#else` or `#endif` (`#elif B` ... `#else /* not B */` ... `#endif /* not B */`; `#elifndef`
        counts as negated). Directives continued over several lines are left alone, and so is a comment that would make
        the line longer than 79 columns (CGNU-F1). Plan 28, V-47: CGNU-G7
        `sense` (`mode = sense`) rewrites a comment that states the condition in the wrong sense (`X`, `not X`,
        `!X`, nothing more) with the right one, and leaves a comment that holds more than the condition; CLINUX-H2
        `endif_comment` (`aspect = endif_comment`) appends the condition as the opener writes it
        (`#endif /* CONFIG_FOO */`, Linux form, no sense) within 80 columns (CLINUX-F1).
        (CommentTemplate)
    """

    kind = "comment_conditional"
    description = "comment #else or #endif with its condition"

    def template(self, context: FixContext, unit: CUnit) -> tuple[Edit, ...]:
        """
            Edits inserting the template of the diagnostic.

            Parameters
            ----------
            context : FixContext
                File, diagnostic and check parameters.
            unit : CUnit
                The file.

            Returns
            ----------
            tuple[Edit, ...]
                The edits (empty when no template can be inserted).
        """
        found: tuple[Directive, Directive, bool] | None = self._conditional(unit, context.diagnostic.location.line)
        if found is None:
            return ()
        opener, directive, negated = found
        written: str = " ".join("".join(token.text for token in opener.tokens[1:] if token.kind not in (TokenKind.COMMENT, TokenKind.LINE_SPLICE)).split())
        condition: str = DEFINED_PATTERN.sub(r"\1", written)
        if not condition:
            return ()
        linux: bool = context.parameters.get("aspect") == LINUX_ENDIF_ASPECT
        if negated and not linux:
            condition = f"not {condition}" if SIMPLE_CONDITION.fullmatch(condition) else f"not ({condition})"
        line: Line | None = context.line(directive.line)
        if line is None:
            return ()
        if context.parameters.get("mode") == SENSE_MODE:
            if opener.name in CONDITIONAL_BRANCHES:
                return ()
            return self._sense(directive, line, condition, DEFINED_PATTERN.sub(r"\1", written))
        last: Token = next(token for token in reversed(directive.tokens) if token.kind is not TokenKind.WHITESPACE)
        insertion: str = f" /* {written if linux else condition} */"
        limit: int = LINUX_MAX_COLUMNS if linux else GNU_MAX_COLUMNS
        if any(token.kind is TokenKind.COMMENT for token in directive.tokens) or not fits([line.text[:last.end_offset - line.start] + insertion + line.text[last.end_offset - line.start:]], limit):
            return ()
        return (Edit(last.end_offset, last.end_offset, insertion),)

    @staticmethod
    def _sense(directive: Directive, line: Line, expected: str, condition: str) -> tuple[Edit, ...]:
        """
            Edit replacing the comment of an `#else` or `#endif` that states its condition in the wrong sense (CGNU-G7
            `sense`, plan 28 V-47).

            Parameters
            ----------
            directive : Directive
                The `#else` or `#endif`.
            line : Line
                Its line.
            expected : str
                Condition to write, with its sense.
            condition : str
                Condition of the opener (`defined X` reduced to `X`).

            Returns
            ----------
            tuple[Edit, ...]
                The edit, or none when the comment holds more than the condition or the line would be too long.
        """
        comment: Token | None = next((token for token in directive.tokens if token.kind is TokenKind.COMMENT), None)
        if comment is None or comment.line != comment.end_line:
            return ()
        stated: re.Match[str] | None = STATED_CONDITION.fullmatch(" ".join(DEFINED_PATTERN.sub(r"\1", COMMENT_DELIMITERS.sub("", comment.text)).split()))
        plain: str = re.sub(r"\s+", "", condition)
        if stated is None or re.sub(r"\s+", "", stated.group(1)) not in (plain, f"({plain})"):
            return ()
        replacement: str = f"// {expected}" if comment.text.startswith("//") else f"/* {expected} */"
        if replacement == comment.text:
            return ()
        start: int = comment.offset - line.start
        if not fits([line.text[:start] + replacement + line.text[start + len(comment.text):]], GNU_MAX_COLUMNS):
            return ()
        return (Edit(comment.offset, comment.end_offset, replacement),)

    @staticmethod
    def _conditional(unit: CUnit, line: int) -> tuple[Directive, Directive, bool] | None:
        """
            The `#else` or `#endif` of a line, the directive whose condition it states (the opener, or the last
            `#elif` branch of a chain, plan 28 V-58), and whether the code it follows or ends runs when that condition
            is false.

            Parameters
            ----------
            unit : CUnit
                The file.
            line : int
                Line of the directive.

            Returns
            ----------
            tuple[Directive, Directive, bool] | None
                (opener or last branch, directive, negated), or None when the directive is not found, or it or the
                directive of its condition is continued.
        """
        stack: list[OpenConditional] = []
        for directive in unit.directives:
            if directive.name in CONDITIONAL_OPENERS:
                stack.append(OpenConditional(directive, directive.name == "ifndef"))
                continue
            if not stack or (directive.name not in CONDITIONAL_BRANCHES and directive.name != "endif"):
                continue
            frame: OpenConditional = stack[-1]
            if directive.name in CONDITIONAL_BRANCHES and directive.name != "else":
                frame.has_elif = True
                frame.branch = directive
                frame.negated = directive.name == "elifndef"
                continue
            if directive.name == "else":
                frame.negated = not frame.negated
            else:
                stack.pop()
            if directive.line == line:
                stated: Directive = frame.branch or frame.opener
                if directive.continued or stated.continued:
                    return None
                return stated, directive, frame.negated
        return None


class InsertKernelDoc(CommentTemplate):
    """
        CLINUX-F6: insert a kernel-doc comment before an exported function: `name() - ` and a brief description,
        one `@argument:` line per parameter (`@...:` for variable arguments), and a `Return:` section unless the
        function returns `void`, in the multi-line layout of the kernel (Documentation/doc-guide/kernel-doc.rst).
        Plan 28, V-59: a `/* ... */` comment right before the function (on the line above it, alone on its lines)
        becomes its kernel-doc comment, its text kept: `/** name() - <its text> */` on one line when it fits in 80
        columns, else in the multi-line layout (`/**`, ` * name() - <first line>`, ` * <next lines>`, ` */`); a text that
        already starts with the name and a dash or a colon loses that prefix. Any other comment before the function
        (a `//` comment, one that shares its line with code, ASCII art, an empty one) leaves it alone.
        (CommentTemplate)
    """

    kind = "insert_kernel_doc"
    description = "insert a kernel-doc comment template"

    def template(self, context: FixContext, unit: CUnit) -> tuple[Edit, ...]:
        """
            Edits inserting the template of the diagnostic.

            Parameters
            ----------
            context : FixContext
                File, diagnostic and check parameters.
            unit : CUnit
                The file.

            Returns
            ----------
            tuple[Edit, ...]
                The edits (empty when no template can be inserted).
        """
        function: FunctionInfo | None = function_of(context, unit)
        first: Token | None = function.node.first if function is not None else None
        if function is None or first is None:
            return ()
        previous: Token | None = next((token for token in reversed(unit.tokens[:first.index]) if token.kind not in (TokenKind.WHITESPACE, TokenKind.NEWLINE)), None)
        line: Line | None = first_on_line(context, first)
        if line is None:
            return ()
        if previous is not None and previous.kind is TokenKind.COMMENT and not previous.in_directive and first_on_line(context, previous) is not None:
            return self._convert(context, unit, function.name, previous, first)
        indent: str = leading_whitespace(line)
        body: list[str] = [f"{function.name}() - Describe what {function.name} does."]
        body += [f"@{parameter.name}: Describe this argument." for parameter in function.parameters if parameter.name]
        if function.variadic:
            body.append("@...: Describe the variable arguments.")
        if returns_value(function):
            body += ["", "Return: Describe the return value."]
        lines: list[str] = [indent + "/**"] + [indent + (" * " + text if text else " *") for text in body] + [indent + " */"]
        return insert_above(context, line, lines) if fits(lines, LINUX_MAX_COLUMNS) else ()

    @staticmethod
    def _convert(context: FixContext, unit: CUnit, name: str, comment: Token, first: Token) -> tuple[Edit, ...]:
        """
            Edit turning the block comment right before a function into its kernel-doc comment (plan 28, V-59).

            Parameters
            ----------
            context : FixContext
                File, diagnostic and check parameters.
            unit : CUnit
                The file.
            name : str
                Name of the function.
            comment : Token
                The comment before it.
            first : Token
                First token of the function.

            Returns
            ----------
            tuple[Edit, ...]
                The edit, or none when the comment cannot be converted.
        """
        parts: tuple[str, list[str]] | None = block_comment_lines(comment.text)
        following: Token | None = unit.tokens[comment.index + 1] if comment.index + 1 < len(unit.tokens) else None
        if parts is None or parts[0] != "/*" or not parts[1] or following is None or following.kind is not TokenKind.NEWLINE or first.line != comment.end_line + 1:
            return ()
        text: list[str] = list(parts[1])
        text[0] = re.sub(rf"^{re.escape(name)}(?:\(\))?\s*[-:]\s*", "", text[0]) or text[0]
        text[0] = f"{name}() - {text[0]}"
        indent: str = leading_whitespace(context.source.line(comment.line))
        lines: list[str] = [f"{indent}/** {text[0]} */"]
        if len(text) > 1 or not fits(lines, LINUX_MAX_COLUMNS):
            lines = [indent + "/**"] + [indent + (" * " + item if item else " *") for item in text] + [indent + " */"]
        if not fits(lines, LINUX_MAX_COLUMNS):
            return ()
        return (Edit(comment.offset, comment.end_offset, context.eol.join(lines)[len(indent):]),)


# Run of characters that marks ASCII art or a table in a comment: a line of it is not reflowed (plan 28, V-49, V-59).
ASCII_ART: re.Pattern[str] = re.compile(r"[-=_+*#~|<>/\\]{3,}|\|.*\||\t")


def block_comment_lines(text: str) -> tuple[str, list[str]] | None:
    """
        Opening and text lines of a terminated block comment: the text of the opening line, then of each other line
        without its indentation and its leading `*` (and one space after it), then the text before `*/`; empty first
        and last lines are left out, trailing spaces are removed. Shared by `reflow_block_comment` and
        `insert_kernel_doc` (plan 28, V-49, V-59).

        Parameters
        ----------
        text : str
            Text of the comment, from `/*` to `*/`.

        Returns
        ----------
        tuple[str, list[str]] | None
            (`/*` or `/**`, the text lines), or None for a line comment, an unterminated comment, a banner (`/***`) or
            ASCII art and tables (`ASCII_ART`).
    """
    if not text.startswith("/*") or not text.endswith("*/") or len(text) < 4 or text.startswith("/***"):
        return None
    opening: str = "/**" if text.startswith("/**") and len(text) > 4 else "/*"
    lines: list[str] = []
    for number, raw in enumerate(text[len(opening):-2].split("\n")):
        line: str = raw.rstrip("\r").rstrip(" \t")
        if number > 0:
            line = line.lstrip(" \t")
            if line.startswith("*"):
                line = line[2:] if line.startswith("* ") else line[1:]
        else:
            line = line.strip(" \t")
        if ASCII_ART.search(line):
            return None
        lines.append(line.rstrip(" \t"))
    if lines and not lines[0]:
        lines.pop(0)
    if lines and not lines[-1]:
        lines.pop()
    return opening, lines


def covering_comment(unit: CUnit, line: int) -> Token | None:
    """
        Comment token that starts on, ends on or spans a line (the first one of the line).

        Parameters
        ----------
        unit : CUnit
            The file.
        line : int
            1-based line.

        Returns
        ----------
        Token | None
            The comment, or None.
    """
    return next((token for token in unit.tokens if token.kind is TokenKind.COMMENT and token.line <= line <= token.end_line), None)


def alone_on_lines(unit: CUnit, comment: Token) -> bool:
    """
        Whether a comment is the only token of its lines besides whitespace (nothing before it on its first line,
        nothing after it on its last line).

        Parameters
        ----------
        unit : CUnit
            The file.
        comment : Token
            The comment.

        Returns
        ----------
        bool
            True when it is alone.
    """
    before: Token | None = unit.tokens[comment.index - 1] if comment.index > 0 else None
    after: Token | None = unit.tokens[comment.index + 1] if comment.index + 1 < len(unit.tokens) else None
    if before is not None and before.kind is TokenKind.WHITESPACE:
        before = unit.tokens[before.index - 1] if before.index > 0 else None
    if after is not None and after.kind is TokenKind.WHITESPACE:
        after = unit.tokens[after.index + 1] if after.index + 1 < len(unit.tokens) else None
    return (before is None or before.kind is TokenKind.NEWLINE) and (after is None or after.kind is TokenKind.NEWLINE)


class ReflowBlockComment(CommentTemplate):
    """
        CLINUX-F6 `multi_line` (plan 28, V-49): rewrite a multi-line block comment in the preferred layout, `/*` (or
        `/**`) alone on the first line, ` * text` on each line, ` */` alone on the last line, at the indentation of the
        comment (`block_comment_lines` gives the text). Refused: a comment that shares a line with code, a line
        past 80 columns (CLINUX-F1), a banner (`/***`), ASCII art and tables. The proof is `comments_only`.
        (CommentTemplate)
    """

    kind = "reflow_block_comment"
    description = "rewrite the comment in the multi-line layout"

    def template(self, context: FixContext, unit: CUnit) -> tuple[Edit, ...]:
        """
            Edits rewriting the comment of the diagnostic.

            Parameters
            ----------
            context : FixContext
                File, diagnostic and check parameters.
            unit : CUnit
                The file.

            Returns
            ----------
            tuple[Edit, ...]
                The edits (empty when the comment cannot be rewritten).
        """
        comment: Token | None = covering_comment(unit, context.diagnostic.location.line)
        if comment is None or not comment.is_block_comment or comment.line == comment.end_line or comment.in_directive or not alone_on_lines(unit, comment):
            return ()
        parts: tuple[str, list[str]] | None = block_comment_lines(comment.text)
        if parts is None or not parts[1]:
            return ()
        indent: str = leading_whitespace(context.source.line(comment.line))
        lines: list[str] = [indent + parts[0]] + [indent + (" * " + text if text else " *") for text in parts[1]] + [indent + " */"]
        if not fits(lines, LINUX_MAX_COLUMNS):
            return ()
        replacement: str = context.eol.join(lines)[len(indent):]
        return (Edit(comment.offset, comment.end_offset, replacement),) if replacement != comment.text else ()


# Text of an emacs local variables block: it runs from the `Local Variables:` line to the `End:` line.
EMACS_VARIABLES_START: re.Pattern[str] = re.compile(r"\bLocal Variables:")
EMACS_VARIABLES_END: re.Pattern[str] = re.compile(r"\bEnd:")

# Comment marks left out when the text of a comment line is compared with a modeline.
COMMENT_LINE_MARKS: re.Pattern[str] = re.compile(r"^\s*(?:/\*+|//+|\*+(?!/))?\s*|\s*\*+/\s*$")


class RemoveModeline(CommentTemplate):
    """
        CLINUX-G4 `emacs_mode`, `emacs_variables`, `vim_modeline` (plan 28, V-50): delete an editor modeline. A comment
        that holds nothing else is deleted with its line (or with the space that separates it from the code on its
        line); in a block comment that holds other text, only the lines of the modeline go (from `Local Variables:` to
        `End:` for an emacs block), and a modeline on the opening or closing line leaves `/*` or ` */` there. Refused:
        a modeline outside a comment, a modeline that shares its line with other text of the comment, and an emacs
        block without its `End:` line in the same comment. The line of the modeline is found with the `pattern` of the
        check. The proof is `comments_only`.
        (CommentTemplate)
    """

    kind = "remove_modeline"
    description = "delete the editor modeline"

    @staticmethod
    def _text(line: str) -> str:
        """
            Text of a comment line without its comment marks and surrounding spaces.

            Parameters
            ----------
            line : str
                The line.

            Returns
            ----------
            str
                The text.
        """
        return COMMENT_LINE_MARKS.sub("", line.rstrip("\r")).strip()

    def _modeline(self, context: FixContext, lines: list[str], index: int) -> tuple[int, int] | None:
        """
            Lines of the modeline of the diagnostic inside a comment.

            Parameters
            ----------
            context : FixContext
                File, diagnostic and check parameters (`pattern` of the check).
            lines : list[str]
                Lines of the comment.
            index : int
                0-based line of the diagnostic inside the comment.

            Returns
            ----------
            tuple[int, int] | None
                (first, last) 0-based lines of the modeline, or None when the modeline shares its line with other text
                or an emacs block has no end.
        """
        text: str = self._text(lines[index])
        if EMACS_VARIABLES_START.search(text):
            if not text.startswith("Local Variables:"):
                return None
            last: int | None = next((number for number in range(index, len(lines)) if EMACS_VARIABLES_END.search(self._text(lines[number]))), None)
            return (index, last) if last is not None else None
        pattern: object = context.parameters.get("pattern")
        found: re.Match[str] | None = re.search(pattern, text) if isinstance(pattern, (str, re.Pattern)) else None
        return (index, index) if found is not None and found.start() == 0 else None

    def template(self, context: FixContext, unit: CUnit) -> tuple[Edit, ...]:
        """
            Edits deleting the modeline of the diagnostic.

            Parameters
            ----------
            context : FixContext
                File, diagnostic and check parameters.
            unit : CUnit
                The file.

            Returns
            ----------
            tuple[Edit, ...]
                The edits (empty when the modeline cannot be deleted alone).
        """
        number: int = context.diagnostic.location.line
        comment: Token | None = covering_comment(unit, number)
        if comment is None or comment.in_directive or not comment.terminated:
            return ()
        lines: list[str] = comment.text.split("\n")
        found: tuple[int, int] | None = self._modeline(context, lines, number - comment.line)
        if found is None:
            return ()
        first, last = found
        rest: list[str] = [self._text(line) for position, line in enumerate(lines) if not first <= position <= last]
        if not any(rest):
            return self._whole(context, unit, comment)
        if first == 0 and last == len(lines) - 1:
            return ()
        start: Line = context.source.line(comment.line + first)
        end: Line = context.source.line(comment.line + last)
        if first == 0:
            opening: str = "/**" if comment.text.startswith("/**") else "/*"
            return (Edit(comment.offset + len(opening), end.end, ""),)
        if last == len(lines) - 1:
            return (Edit(start.start, comment.end_offset, leading_whitespace(context.source.line(comment.line)) + " */"),)
        return (Edit(start.start, end.end + len(end.eol), ""),)

    @staticmethod
    def _whole(context: FixContext, unit: CUnit, comment: Token) -> tuple[Edit, ...]:
        """
            Edit deleting a comment that holds nothing but the modeline: with its lines when it is alone on them, else
            with the whitespace that separates it from the code before (or after) it.

            Parameters
            ----------
            context : FixContext
                File, diagnostic and check parameters.
            unit : CUnit
                The file.
            comment : Token
                The comment.

            Returns
            ----------
            tuple[Edit, ...]
                The edit.
        """
        if alone_on_lines(unit, comment):
            first: Line = context.source.line(comment.line)
            last: Line = context.source.line(comment.end_line)
            return (Edit(first.start, last.end + len(last.eol), ""),)
        tokens: tuple[Token, ...] = unit.tokens
        before: Token | None = tokens[comment.index - 1] if comment.index > 0 else None
        after: Token | None = tokens[comment.index + 1] if comment.index + 1 < len(tokens) else None
        if before is not None and before.kind is TokenKind.WHITESPACE and (after is None or after.kind is TokenKind.NEWLINE):
            return (Edit(before.offset, comment.end_offset, ""),)
        if after is not None and after.kind is TokenKind.WHITESPACE:
            return (Edit(comment.offset, after.end_offset, ""),)
        return (Edit(comment.offset, comment.end_offset, ""),)


# Text of a GNU header comment that starts with a file name: the name and the ` -- ` after it.
HEADER_NAME: re.Pattern[str] = re.compile(r"[\w.+-]+\.\w+(?=\s+--\s)")


class HeaderFileName(CommentTemplate):
    """
        CGNU-G3 `file_name` (plan 28, V-51): write the name of the file at the start of its header comment,
        `name.c -- <text>`, or replace the file name the comment starts with (`other.c -- <text>`). A one-line header
        that becomes longer than 79 columns (CGNU-F1) is rewrapped with `gnu_comment`. Refused: an empty comment, a
        header of several lines whose first line would be too long. The proof is `comments_only`.
        (CommentTemplate)
    """

    kind = "header_file_name"
    description = "name the file in its header comment"

    def template(self, context: FixContext, unit: CUnit) -> tuple[Edit, ...]:
        """
            Edits naming the file in its header.

            Parameters
            ----------
            context : FixContext
                File, diagnostic and check parameters.
            unit : CUnit
                The file.

            Returns
            ----------
            tuple[Edit, ...]
                The edits (empty when the header cannot be changed).
        """
        comment: Token | None = next((token for token in unit.tokens if token.kind not in (TokenKind.WHITESPACE, TokenKind.NEWLINE)), None)
        if comment is None or comment.kind is not TokenKind.COMMENT or not comment.terminated:
            return ()
        name: str = PurePosixPath(unit.path).name
        opening: str = "//" if comment.text.startswith("//") else "/*"
        inner: str = comment.text[len(opening):-2] if opening == "/*" else comment.text[len(opening):]
        start: int = len(opening) + len(inner) - len(inner.lstrip(" \t*"))
        written: re.Match[str] | None = HEADER_NAME.match(comment.text, start)
        if written is not None:
            text: str = comment.text[:start] + name + comment.text[written.end():]
        elif inner.strip(" \t*\r\n"):
            text = comment.text[:start] + f"{name} -- " + comment.text[start:]
        else:
            return ()
        line: Line = context.source.line(comment.line)
        first: str = line.text[:comment.offset - line.start] + text.split("\n")[0]
        if fits([first.rstrip("\r")], GNU_MAX_COLUMNS):
            return (Edit(comment.offset, comment.end_offset, text),)
        if opening != "/*" or comment.line != comment.end_line or comment.offset != line.start:
            return ()
        sentence: str = " ".join(text[len(opening):-2].split())
        lines: list[str] | None = gnu_comment([sentence], "")
        return (Edit(comment.offset, comment.end_offset, context.eol.join(lines)),) if lines is not None else ()


# Words whose period does not end a sentence (e.g. and i.e. hold a period, so they are refused as words with a period
# inside): `comment_sentences` leaves the text after them alone (plan 28, V-48).
SENTENCE_ABBREVIATIONS: frozenset[str] = frozenset({
    "al", "approx", "ca", "cf", "ch", "co", "dept", "dr", "eq", "esp", "est", "etc", "ex", "fig", "inc", "incl", "jr",
    "ltd", "max", "min", "misc", "mr", "mrs", "ms", "no", "nr", "op", "pp", "resp", "sec", "sr", "st", "std", "viz",
    "vol", "vs",
})

# Word written right before a sentence end: letters, digits, periods and closing quotes or brackets.
WORD_BEFORE_END: re.Pattern[str] = re.compile(r"([\w.'\")\]]*)[.?!]$")

# A version number before a sentence end (`1.2.`, `v3.`): the period may belong to the number.
VERSION_WORD: re.Pattern[str] = re.compile(r"[vV]?\d+(?:\.\d+)+|[vV]\d+")

# Marks of commented-out code in a comment: statement ends, blocks and operators that prose does not use.
CODE_MARKS: re.Pattern[str] = re.compile(r"[;{}]|==|!=|->|&&|\|\||\+\+|--|\w\(")

# Text that may stand between a sentence end and the next word: spaces, line breaks and the star of a block comment
# continuation line.
SENTENCE_GAP: re.Pattern[str] = re.compile(r"[.?!][ \t]*(?:\r?\n[ \t]*\*?[ \t]*)?[ \t]*$")


class CommentSentences(Fixer):
    """
        CGNU-G5 `two_spaces`, `capital_letter` (plan 28, V-48; heuristic checks: review item fixes): put a second
        space after the end of a sentence, or write the first letter of a sentence in upper case (the check already
        leaves identifiers of the file, file names and paths alone). Left alone: a period after an abbreviation (the
        checks skip e.g. and i.e.; `SENTENCE_ABBREVIATIONS`), a single letter or a word with a period inside
        (initials, file names), a version number, and a comment that looks like commented-out code (`CODE_MARKS`).
        A second space that makes a line longer than 79 columns (CGNU-F1) is rejected by the regression check (plan
        28, C3). Proof: `comments_only`.
        (Fixer)
    """

    kind = "comment_sentences"
    languages = ("c",)
    description = "space or capitalise the sentences of a comment"
    proofs = ("comments_only",)

    @staticmethod
    def _comment(unit: CUnit, offset: int) -> Token | None:
        """
            Comment holding an offset.

            Parameters
            ----------
            unit : CUnit
                The file.
            offset : int
                Character offset.

            Returns
            ----------
            Token | None
                The comment, or None (code, or code inside the comment).
        """
        comment: Token | None = next((token for token in unit.comments if token.offset <= offset < token.end_offset), None)
        if comment is None or CODE_MARKS.search(COMMENT_DELIMITERS.sub("", comment.text)):
            return None
        return comment

    @staticmethod
    def _real_end(text: str) -> bool:
        """
            Whether the text before an offset ends with a sentence end that is not an abbreviation, an initial, a file
            name or a version number.

            Parameters
            ----------
            text : str
                Text of the comment up to and including the `.`, `?` or `!`.

            Returns
            ----------
            bool
                True for a real sentence end.
        """
        found: re.Match[str] | None = WORD_BEFORE_END.search(text)
        if found is None:
            return False
        word: str = found.group(1).strip("'\")]")
        if not word or VERSION_WORD.fullmatch(word) or "." in word or (len(word) == 1 and word.isalpha()):
            return False
        return word.lower() not in SENTENCE_ABBREVIATIONS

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
        location: Location = context.diagnostic.location
        line: Line | None = context.line(location.line)
        if unit is None or line is None or not 1 <= location.column <= len(line.text):
            return ()
        offset: int = line.start + location.column - 1
        text: str = context.source.text
        comment: Token | None = self._comment(unit, offset)
        if comment is None:
            return ()
        before: str = text[comment.offset:offset + 1]
        if text[offset] in ".?!":
            if text[offset + 1:offset + 2] != " " or text[offset + 2:offset + 3] in (" ", "\t") or not self._real_end(before):
                return ()
            return (Edit(offset + 1, offset + 1, " "),)
        if not text[offset].islower():
            return ()
        gap: re.Match[str] | None = SENTENCE_GAP.search(text[comment.offset:offset])
        if gap is not None and not self._real_end(text[comment.offset:comment.offset + gap.start() + 1]):
            return ()
        return (Edit(offset, offset + 1, text[offset].upper()),)


class MoveBodyComment(Fixer):
    """
        C-F8 `comment_in_body` (plan 28, V-52): move a comment of a function body above the function, right above its
        first line, so after the comment of the function when it has one; comments moved one by one keep their order.
        The comment loses the indentation of the body (every line of a block comment loses the indentation of its
        first line), and a blank line its removal would leave twice, or right inside a bracket of the body, goes with
        it (C-L6 `other_blank_line`; the statement mover, C9). Only a comment alone on its lines, in a function whose
        first line starts with it. Left alone: a comment after code on its line or followed by code (an end-of-line
        comment), a comment in a directive, commented-out code (`;`, brackets, `==`, `->`, `&&`, a call), a block
        comment whose lines are less indented than its first, an unparsed region. Proof: only comments changed
        (`comments_only`), and the tokens moved as one run, the indentation of the comment lines aside
        (`token_permutation`).
        (Fixer)
    """

    kind = "move_body_comment"
    languages = ("c",)
    description = "move the comment above the function"
    proofs = ("comments_only", "token_permutation")

    def proof(self, context: FixContext, after: str) -> bool:
        """
            Only comments changed, and they moved as one run.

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
        before: str = context.source.text
        return comments_only(before, after) and token_permutation(before, after, ("comment_layout_only",))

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
        comment: Token | None = token_at(unit, location.line, location.column) if unit is not None else None
        if unit is None or comment is None or comment.kind is not TokenKind.COMMENT or comment.in_directive or unit.in_error(comment.offset):
            return ()
        if not alone_on_lines(unit, comment) or CODE_MARKS.search(COMMENT_DELIMITERS.sub(" ", comment.text)) is not None:
            return ()
        function: FunctionInfo | None = unit.function_at(comment.offset)
        body: Node | None = function.node.fields.get("body") if function is not None else None
        start: Token | None = function.node.first if function is not None else None
        if function is None or body is None or start is None or not body.contains_offset(comment.offset) or not starts_line(unit, start):
            return ()
        drop: frozenset[int] = removal_drop(context, comment.line, comment.end_line, body)
        return move_lines(context, comment.line, comment.end_line, start.line, drop, indent="")
