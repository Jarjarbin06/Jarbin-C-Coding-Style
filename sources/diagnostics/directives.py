import functools
import re
from collections.abc import Callable, Iterable, Iterator, Sequence
from dataclasses import dataclass, field, replace
from typing import Any

from sources.analysis.source import SourceFile
from sources.constants import JCCS_FORM
from sources.enums import DirectiveVerb, NativeScope, NextLine, NativePosition, SuppressionScope


# Start of a comment body that claims to be a JCCS directive (plan 25, section 4.4): `jccs` then `:`, or `jccs`, a
# space and a word right before `[` (`jccs ignore[C-F4]`, the colon forgotten); a body that starts so and does not
# parse is reported, never read as prose. `JCCS reads the file` is prose.
DIRECTIVE_CLAIM: re.Pattern[str] = re.compile(r"[ \t]*jccs(?=[ \t]*:|[ \t]+[A-Za-z][A-Za-z-]*\[)", re.IGNORECASE)

# Text a file must hold to be read for JCCS directives (the pre-scan, plan 25 section 5.3): what `DIRECTIVE_CLAIM`
# claims, anywhere in the file. A file that only names `jccs_api` or `.JCCS` is never read.
DIRECTIVE_CANDIDATE: re.Pattern[str] = re.compile(r"jccs(?:[ \t]*:|[ \t]+[A-Za-z][A-Za-z-]*\[)", re.IGNORECASE)

# A JCCS directive: `jccs:` verb `[` selectors `]` and the rest of the segment (plan 25, section 4.1).
DIRECTIVE_PATTERN: re.Pattern[str] = re.compile(r"[ \t]*jccs[ \t]*:[ \t]*(?P<verb>[A-Za-z][A-Za-z-]*)\[(?P<selectors>[^\]]*)\](?P<rest>.*)", re.IGNORECASE | re.DOTALL)

# What may follow the closing `]`: nothing, or `--` and a reason, separated by at least one space or tab.
REASON_PATTERN: re.Pattern[str] = re.compile(r"(?:[ \t]+--[ \t]*(?P<reason>.*?))?[ \t]*", re.DOTALL)

# Characters a selector never holds: wildcards and globs are refused (plan 25, SUP-04).
WILDCARD_CHARACTERS: frozenset[str] = frozenset("*?")

# Verbs by their lower-case spelling.
VERBS: dict[str, DirectiveVerb] = {verb.value: verb for verb in DirectiveVerb}

# Scope of each verb (the end of a block has the scope of its block).
VERB_SCOPES: dict[DirectiveVerb, SuppressionScope] = {
    DirectiveVerb.IGNORE: SuppressionScope.LINE,
    DirectiveVerb.IGNORE_NEXT: SuppressionScope.NEXT_LINE,
    DirectiveVerb.IGNORE_BEGIN: SuppressionScope.BLOCK,
    DirectiveVerb.IGNORE_END: SuppressionScope.BLOCK,
    DirectiveVerb.IGNORE_FILE: SuppressionScope.FILE,
}

# Opener and closer of a block comment, in the languages that have one.
BLOCK_OPENER: str = "/*"
BLOCK_CLOSER: str = "*/"


@dataclass(frozen=True, slots=True)
class Selector:
    """
        One selector of a directive, with its place in the file (plan 25, section 4.2).
        (dataclass)

        Attributes
        ----------
        text : str
            The selector as written, without the spaces around it.
        line : int
            1-based line.
        column : int
            1-based column of its first character.
        end_column : int
            1-based column just after its last character.
    """

    text: str
    line: int
    column: int
    end_column: int

    @property
    def key(self) -> str:
        """
            Comparison form: selectors match without regard to case (codes, aliases) and rule IDs are lower-case.

            Returns
            ----------
            str
                The case-folded text.
        """
        return self.text.casefold()


@dataclass(frozen=True, slots=True)
class CommentPlace:
    """
        Where the comment segment that holds a directive is, for the fixer that removes it (plan 25, section 9.4).
        (dataclass)

        Attributes
        ----------
        line : int
            1-based line of the comment token (or of the comment, in the text fallback).
        column : int
            1-based column of the comment opener.
        end_line : int
            1-based last line of the comment.
        end_column : int
            1-based column just after the comment.
        marker_column : int
            1-based column of the comment marker that opens the directive segment.
        block : bool
            Whether the comment is a block comment (`/* ... */`).
        own_line : bool
            Whether nothing but whitespace stands before the comment on its line.
        alone : bool
            Whether the directive is the only content of the comment.
    """

    line: int
    column: int
    end_line: int
    end_column: int
    marker_column: int
    block: bool
    own_line: bool
    alone: bool


@dataclass(frozen=True, slots=True)
class Directive:
    """
        A directive read from a comment (plan 25, sections 4 and 5).
        (dataclass)

        Attributes
        ----------
        verb : DirectiveVerb
            The verb.
        form : str
            `jccs`, or the tool name of a native form.
        line : int
            1-based line where the directive text starts.
        column : int
            1-based column where the directive text starts.
        end_column : int
            1-based column just after the directive text on its line.
        selectors : tuple[Selector, ...]
            Its selectors, in written order.
        reason : str
            The reason after `--`, trimmed ("" when none).
        scope : SuppressionScope
            What it covers.
        first : int
            First covered line (0 when it covers nothing).
        last : int
            Last covered line (0 when it covers nothing; the file's last line for a file scope).
        comment : CommentPlace
            The comment that holds it.
        end : Directive | None
            The `ignore-end` that closes an `ignore-begin`.
    """

    verb: DirectiveVerb
    form: str
    line: int
    column: int
    end_column: int
    selectors: tuple[Selector, ...]
    reason: str
    scope: SuppressionScope
    first: int
    last: int
    comment: CommentPlace
    end: "Directive | None" = field(default=None, compare=False)

    def covers(self, line: int) -> bool:
        """
            Whether a line is in the scope of the directive.

            Parameters
            ----------
            line : int
                1-based line.

            Returns
            ----------
            bool
                True when covered.
        """
        return self.first > 0 and self.first <= line <= self.last


@dataclass(frozen=True, slots=True)
class DirectiveProblem:
    """
        A directive that does not parse or cannot apply: `jccs/invalid-suppression` (plan 25, section 9.1).
        (dataclass)

        Attributes
        ----------
        line : int
            1-based line.
        column : int
            1-based column of the start of the problem.
        end_column : int
            1-based column just after it.
        message : str
            What is wrong.
        hint : str
            How to write it ("" when none).
        tool : str
            Tool of a native form that is never honoured ("" for a JCCS directive).
    """

    line: int
    column: int
    end_column: int
    message: str
    hint: str = ""
    tool: str = ""


@dataclass(frozen=True, slots=True)
class DirectiveFile:
    """
        The directives of one file and the problems found while reading them.
        (dataclass)

        Attributes
        ----------
        directives : tuple[Directive, ...]
            Directives that apply, in file order (a block is its `ignore-begin`, with its `end`).
        problems : tuple[DirectiveProblem, ...]
            Invalid directives, in file order.
        ignored : tuple[DirectiveProblem, ...]
            Native forms recognised and never honoured (bare forms, a file form after the code, an unpaired block),
            reported as `jccs/ignored-suppression`; the message names the tool.
    """

    directives: tuple[Directive, ...] = ()
    problems: tuple[DirectiveProblem, ...] = ()
    ignored: tuple[DirectiveProblem, ...] = ()


# A file without any directive.
NO_DIRECTIVES: DirectiveFile = DirectiveFile()


@dataclass(frozen=True, slots=True)
class _Segment:
    """
        One comment segment: the text a directive must start, with where it is.
        (dataclass)

        Attributes
        ----------
        text : str
            Body of the segment, after its opener (and a continuation `*`), without its closer.
        line : int
            1-based line of the body start.
        column : int
            1-based column of the body start.
        place : CommentPlace
            The comment it belongs to (`alone` is filled when the directive is known).
        whole : bool
            Whether the segment is the whole content of its comment.
        raw : str
            The segment with the comment marker that opens it (what a native form pattern is searched in).
        raw_column : int
            1-based column of `raw`.
        block_lines : tuple[tuple[str, int, int], ...]
            For a line of a multi-line block comment: (body, line, column) of every line of the comment, shared by
            its segments, so that a native form can read a name list that goes on over the next lines.
        block_index : int
            Index of this segment in `block_lines`.
    """

    text: str
    line: int
    column: int
    place: CommentPlace
    whole: bool
    raw: str = ""
    raw_column: int = 0
    block_lines: tuple[tuple[str, int, int], ...] = ()
    block_index: int = 0


@dataclass(frozen=True, slots=True)
class _Layout:
    """
        Lines of a file that hold code, for the scopes (plan 25, sections 3.2 and 5.4).
        (dataclass)

        Attributes
        ----------
        code_lines : frozenset[int]
            Lines that hold a significant token (or, in the text fallback, a non-comment character).
        first_code : int
            First such line (0 when the file holds no code).
        spans : dict[int, int]
            Last line of a multi-line significant token -> its first line, when that token is the first significant
            token of its last line.
        line_count : int
            Number of lines of the file.
    """

    code_lines: frozenset[int]
    first_code: int
    spans: dict[int, int]
    line_count: int


def is_directive_comment(text: str) -> bool:
    """
        Whether a comment token is a JCCS directive (`/* jccs: ignore[C-L3] -- reason */`, `// jccs: ...`, `# jccs:`):
        its body, without the comment delimiters, starts with what `DIRECTIVE_CLAIM` claims. The comment rules leave
        such comments alone (plan 37, HARDEN-16).

        Parameters
        ----------
        text : str
            Text of the comment token, delimiters included.

        Returns
        ----------
        bool
            True for a directive.
    """
    body: str = text.strip()
    for opening in ("/*", "//", "#"):
        if body.startswith(opening):
            body = body[len(opening):]
            break
    body = body.lstrip("*! \t")
    return DIRECTIVE_CLAIM.match(body) is not None


def has_candidate(text: str, markers: Iterable[str] = ()) -> bool:
    """
        Pre-scan of a file's text (plan 25, section 5.3): whether it may hold a JCCS directive or a native form.

        Parameters
        ----------
        text : str
            Decoded text of the file.
        markers : Iterable[str]
            Literal markers of the native forms enabled for the file's language.

        Returns
        ----------
        bool
            False when the file surely holds no directive.
    """
    if "jccs" in text.casefold() and DIRECTIVE_CANDIDATE.search(text) is not None:
        return True
    return any(marker and marker in text for marker in markers)


def _token_segments(token: Any, line_markers: tuple[str, ...], lines: Sequence[Any]) -> Iterator[_Segment]:
    """
        Segments of one comment token: each line of a block comment, the body of a line comment and each line
        comment marker inside it that follows a space (`# type: ignore  # jccs: ...`).

        Parameters
        ----------
        token : Any
            A comment token (`text`, `line`, `column`, `end_line`, `end_column`).
        line_markers : tuple[str, ...]
            Line comment markers of the language, longest first.
        lines : Sequence[Any]
            Lines of the file (`text`), to know whether the comment stands alone on its line.

        Returns
        ----------
        Iterator[_Segment]
            The segments.
    """
    text: str = token.text
    before: str = lines[token.line - 1].text[:token.column - 1] if 0 < token.line <= len(lines) else ""
    own_line: bool = not before.strip()
    if text.startswith(BLOCK_OPENER):
        parts: list[str] = text.replace("\r\n", "\n").replace("\r", "\n").split("\n")
        bodies: list[tuple[str, int, int, CommentPlace]] = []
        for index, part in enumerate(parts):
            line: int = token.line + index
            column: int = token.column if index == 0 else 1
            body: str = part
            if index == 0:
                body = body[len(BLOCK_OPENER):]
                column += len(BLOCK_OPENER)
                while body.startswith("*") and not body.startswith(BLOCK_CLOSER):
                    body = body[1:]
                    column += 1
            else:
                stripped: str = body.lstrip(" \t")
                column += len(body) - len(stripped)
                body = stripped
                if body.startswith("*") and not body.startswith(BLOCK_CLOSER):
                    body = body[1:]
                    column += 1
            if index == len(parts) - 1 and body.rstrip().endswith(BLOCK_CLOSER):
                body = body.rstrip()[:-len(BLOCK_CLOSER)]
            bodies.append((body, line, column, CommentPlace(token.line, token.column, token.end_line, token.end_column, token.column if index == 0 else column, True, own_line, False)))
        shared: tuple[tuple[str, int, int], ...] = tuple((body, line, column) for body, line, column, _ in bodies) if len(bodies) > 1 else ()
        for index, (body, line, column, place) in enumerate(bodies):
            yield _Segment(body, line, column, place, len(parts) == 1, body, column, shared, index)
        return
    marker: str = next((item for item in line_markers if text.startswith(item)), "")
    if not marker:
        return
    start: int = len(marker)
    while True:
        following: int = -1
        for item in line_markers:
            position: int = text.find(item, start)
            while position > 0 and text[position - 1] not in " \t":
                position = text.find(item, position + 1)
            if position > 0 and (following < 0 or position < following):
                following = position
        body = text[start:following] if following >= 0 else text[start:]
        opener: int = start - len(marker)
        place = CommentPlace(token.line, token.column, token.end_line, token.end_column, token.column + opener, False, own_line and opener == 0, False)
        raw: str = text[opener:following] if following >= 0 else text[opener:]
        yield _Segment(body, token.line, token.column + start, place, opener == 0 and following < 0, raw, token.column + opener)
        if following < 0:
            return
        marker = next(item for item in line_markers if text.startswith(item, following))
        start = following + len(marker)


def _text_segments(source: SourceFile, line_markers: tuple[str, ...], native_markers: tuple[str, ...] = ()) -> Iterator[_Segment]:
    """
        Segments of a language without tokens (plan 25, section 5.2): an own-line comment, or a marker after a space
        or tab followed by `jccs`.

        Parameters
        ----------
        source : SourceFile
            The file.
        line_markers : tuple[str, ...]
            Line comment markers of the language, longest first.
        native_markers : tuple[str, ...]
            Literal markers of the native forms: a trailing comment that holds one is a segment too.

        Returns
        ----------
        Iterator[_Segment]
            The segments.
    """
    for line in source.lines:
        text: str = line.text
        stripped: str = text.lstrip(" \t")
        indent: int = len(text) - len(stripped)
        marker: str = next((item for item in line_markers if stripped.startswith(item)), "")
        if marker:
            column: int = indent + 1
            end: int = len(text) + 1
            yield _Segment(stripped[len(marker):], line.number, column + len(marker), CommentPlace(line.number, column, line.number, end, column, False, True, False), True,
                           stripped, column)
            continue
        for item in line_markers:
            position: int = text.find(item)
            while position > 0:
                rest: str = text[position + len(item):]
                if text[position - 1] in " \t" and (rest.lstrip(" \t").casefold().startswith("jccs") or any(native in rest for native in native_markers)):
                    yield _Segment(rest, line.number, position + len(item) + 1,
                                   CommentPlace(line.number, position + 1, line.number, len(text) + 1, position + 1, False, False, False), True,
                                   text[position:], position + 1)
                    break
                position = text.find(item, position + 1)


def _layout(source: SourceFile, tokens: Sequence[Any] | None, trivia_kinds: frozenset[str], line_markers: tuple[str, ...]) -> _Layout:
    """
        Code lines of a file, from its significant tokens, or from its text when the language has none.

        Parameters
        ----------
        source : SourceFile
            The file.
        tokens : Sequence[Any] | None
            Its tokens (None or empty: text fallback).
        trivia_kinds : frozenset[str]
            Token kinds that carry no code.
        line_markers : tuple[str, ...]
            Line comment markers of the language.

        Returns
        ----------
        _Layout
            The code lines.
    """
    code: set[int] = set()
    spans: dict[int, int] = {}
    if tokens:
        first_on_line: set[int] = set()
        for token in tokens:
            if str(token.kind) in trivia_kinds:
                continue
            code.update(range(token.line, token.end_line + 1))
            if token.end_line > token.line and token.end_line not in first_on_line:
                spans[token.end_line] = token.line
            first_on_line.add(token.line)
            first_on_line.add(token.end_line)
    else:
        for line in source.lines:
            stripped: str = line.text.strip()
            if stripped and not any(stripped.startswith(marker) for marker in line_markers):
                code.add(line.number)
    return _Layout(frozenset(code), min(code) if code else 0, spans, len(source.lines))


def _parse(segment: _Segment, problems: list[DirectiveProblem]) -> tuple[DirectiveVerb, tuple[Selector, ...], str, int] | None:
    """
        Parse the JCCS directive a segment holds (plan 25, section 4).

        Parameters
        ----------
        segment : _Segment
            The segment.
        problems : list[DirectiveProblem]
            Receives the problem of a segment that claims to be a directive and does not parse.

        Returns
        ----------
        tuple[DirectiveVerb, tuple[Selector, ...], str, int] | None
            (verb, selectors, reason, end column), or None when the segment holds no valid directive.
    """
    claim: re.Match[str] | None = DIRECTIVE_CLAIM.match(segment.text)
    if claim is None:
        return None
    start: int = segment.column + len(segment.text) - len(segment.text.lstrip(" \t"))
    whole_end: int = segment.column + len(segment.text.rstrip())

    def refuse(message: str, hint: str = "", column: int = start, end: int = whole_end) -> None:
        problems.append(DirectiveProblem(segment.line, column, max(end, column + 1), message, hint))

    found: re.Match[str] | None = DIRECTIVE_PATTERN.match(segment.text)
    if found is None:
        refuse("malformed jccs directive", "write `jccs: ignore[<code>] -- <reason>`, with no space before `[`")
        return None
    verb: DirectiveVerb | None = VERBS.get(found.group("verb").casefold())
    if verb is None:
        refuse(f"unknown directive verb '{found.group('verb')}'", "use ignore, ignore-next, ignore-begin, ignore-end or ignore-file")
        return None
    rest: str = found.group("rest")
    tail: re.Match[str] | None = REASON_PATTERN.fullmatch(rest)
    if tail is None:
        column: int = segment.column + found.start("rest")
        refuse("unexpected text after the directive", "write the reason after ` -- `", column)
        return None
    selectors: list[Selector] = []
    offset: int = found.start("selectors")
    for part in found.group("selectors").split(","):
        text: str = part.strip(" \t")
        lead: int = len(part) - len(part.lstrip(" \t"))
        column = segment.column + offset + lead
        if not text:
            refuse("empty selector", "name a rule code, an alias or a rule ID", segment.column + offset, segment.column + offset + max(len(part), 1))
            return None
        if any(character in WILDCARD_CHARACTERS for character in text):
            refuse(f"selector '{text}' uses a wildcard", "name each rule: wildcards and globs are refused", column, column + len(text))
            return None
        selectors.append(Selector(text, segment.line, column, column + len(text)))
        offset += len(part) + 1
    reason: str = (tail.group("reason") or "").strip() if verb is not DirectiveVerb.IGNORE_END else ""
    return verb, tuple(selectors), reason, segment.column + len(segment.text.rstrip())


# Verb a native scope stands for.
NATIVE_VERBS: dict[NativeScope, DirectiveVerb] = {
    NativeScope.LINE: DirectiveVerb.IGNORE,
    NativeScope.NEXT_LINE: DirectiveVerb.IGNORE_NEXT,
    NativeScope.BEGIN: DirectiveVerb.IGNORE_BEGIN,
    NativeScope.END: DirectiveVerb.IGNORE_END,
    NativeScope.FILE: DirectiveVerb.IGNORE_FILE,
}


def _holds_marker(text: str, forms: Sequence[Any]) -> bool:
    """
        Whether a text holds the literal marker of a native form (with the case rule of the form): the cheap test
        before a name list is read over the next lines of a block comment.

        Parameters
        ----------
        text : str
            The text.
        forms : Sequence[NativeSuppression]
            Native forms of the language.

        Returns
        ----------
        bool
            True when a marker is in the text.
    """
    folded: str = text.casefold()
    return any(form.marker in text if form.case_sensitive else form.marker.casefold() in folded for form in forms)


def _native(segment: _Segment, forms: Sequence[Any], late: bool = False) -> tuple[Any, re.Match[str]] | None:
    """
        The first native form of a language whose pattern matches a comment segment and whose position allows it
        (plan 25, section 6): a TRAILING form is skipped on an own-line comment, a HEADER form after the first line of
        code; when only such a HEADER form matches, it is returned so that the comment is reported as not honoured.

        Parameters
        ----------
        segment : _Segment
            The segment.
        forms : Sequence[NativeSuppression]
            Native forms of the language, in declaration order.
        late : bool
            Whether the segment stands at or after the first line of code.

        Returns
        ----------
        tuple[NativeSuppression, re.Match[str]] | None
            The form and its match, or None.
    """
    raw: str = segment.raw or segment.text
    fallback: tuple[Any, re.Match[str]] | None = None
    for form in forms:
        if form.position is NativePosition.TRAILING and segment.place.own_line:
            continue
        if form.case_sensitive and form.marker not in raw or not form.case_sensitive and form.marker.casefold() not in raw.casefold():
            continue
        found: re.Match[str] | None = form.compiled().search(raw)
        if found is None:
            continue
        if late and form.position is NativePosition.HEADER:
            fallback = fallback or (form, found)
            continue
        return form, found
    return fallback


@functools.lru_cache(maxsize=None)
def _separator(pattern: str) -> re.Pattern[str]:
    """
        The compiled separator of a native form (a regular expression, checked when the form is declared).

        Parameters
        ----------
        pattern : str
            The `separator` of the form.

        Returns
        ----------
        re.Pattern[str]
            The compiled expression.
    """
    return re.compile(pattern)


def _locator(segment: _Segment) -> tuple[str, Callable[[int], tuple[int, int]]]:
    """
        Text a native form is searched in, and the map from a position in it to its (line, column) in the file. For
        a line of a multi-line block comment, the text goes on with the next lines of the comment, joined by one
        space, so that a name list wrapped over several lines is read whole (plan 25, LIMIT lifted in JCCS 3.5.0).

        Parameters
        ----------
        segment : _Segment
            The segment.

        Returns
        ----------
        tuple[str, Callable[[int], tuple[int, int]]]
            (text, locate).
    """
    raw: str = segment.raw or segment.text
    starts: list[tuple[int, int, int]] = [(0, segment.line, segment.raw_column or segment.column)]
    joined: str = raw
    for body, line, column in segment.block_lines[segment.block_index + 1:]:
        joined += " "
        starts.append((len(joined), line, column))
        joined += body

    def locate(position: int) -> tuple[int, int]:
        start, line, column = next(item for item in reversed(starts) if item[0] <= position)
        return line, column + position - start

    return joined, locate


def _native_selectors(form: Any, found: re.Match[str], locate: Callable[[int], tuple[int, int]]) -> tuple[Selector, ...]:
    """
        Names of a native form match, as selectors with their places: the `names` group is split with the form's
        separator, and each name is trimmed.

        Parameters
        ----------
        form : NativeSuppression
            The form.
        found : re.Match[str]
            Its match.
        locate : Callable[[int], tuple[int, int]]
            Position in the matched text -> (line, column).

        Returns
        ----------
        tuple[Selector, ...]
            The names (empty for a bare form).
    """
    names: str | None = found.group("names")
    if not names or not names.strip():
        return ()
    base: int = found.start("names")
    selectors: list[Selector] = []
    offset: int = 0
    parts: list[tuple[int, int]] = [(match.start(), match.end()) for match in _separator(form.separator).finditer(names) if match.end() > match.start()]
    for start, end in [*parts, (len(names), len(names))]:
        part: str = names[offset:start]
        text: str = part.strip()
        if text:
            line, column = locate(base + offset + len(part) - len(part.lstrip()))
            selectors.append(Selector(text, line, column, column + len(text)))
        offset = end
    return tuple(selectors)


def _wrapped(segment: _Segment, form: Any, found: re.Match[str]) -> tuple[re.Match[str], Callable[[int], tuple[int, int]], int]:
    """
        The match of a native form, read over the next lines of its block comment when its name list goes on there.

        Parameters
        ----------
        segment : _Segment
            The segment the form matched.
        form : NativeSuppression
            The form.
        found : re.Match[str]
            Its match in the segment's raw text.

        Returns
        ----------
        tuple[re.Match[str], Callable[[int], tuple[int, int]], int]
            (match, locate, last line the names reach).
    """
    raw: str = segment.raw or segment.text
    column: int = segment.raw_column or segment.column

    def locate(position: int) -> tuple[int, int]:
        return segment.line, column + position

    if segment.block_index + 1 >= len(segment.block_lines):
        return found, locate, segment.line
    joined, joined_locate = _locator(segment)
    longer: re.Match[str] | None = form.compiled().search(joined)
    if longer is None or longer.start() != found.start() or longer.group("names") is None or longer.end("names") <= len(raw):
        return found, locate, segment.line
    return longer, joined_locate, joined_locate(max(longer.end("names") - 1, 0))[0]


@dataclass(frozen=True, slots=True)
class _CommentToken:
    """
        A comment token (or a line of text) built from a comment, for `read_native_comment`.
        (dataclass)

        Attributes
        ----------
        text : str
            The comment.
        line : int
            1-based first line.
        column : int
            1-based column.
        end_line : int
            1-based last line.
        end_column : int
            1-based column just after it (not used).
    """

    text: str
    line: int
    column: int
    end_line: int
    end_column: int


def read_native_comment(comment: str, forms: Sequence[Any], own_line: bool = True) -> tuple[Any, tuple[str, ...]] | None:
    """
        The native form that reads one comment, alone, and the names it reads (the example cases of
        `jccs addons --test`): the same matching as in a file, the comment standing in the header of the file.

        Parameters
        ----------
        comment : str
            The comment as written: a line comment with its marker (`# noqa: E501`), or a block comment with its
            opener and closer (`/* eslint-disable eqeqeq */`), on one line or several.
        forms : Sequence[NativeSuppression]
            Native forms of the language, in declaration order.
        own_line : bool
            Whether the comment stands alone on its line (False: after code).

        Returns
        ----------
        tuple[NativeSuppression, tuple[str, ...]] | None
            (form, names as written; empty for a bare form), or None when no form reads the comment.
    """
    text: str = comment.replace("\r\n", "\n").replace("\r", "\n")
    if text.startswith(BLOCK_OPENER):
        lead: str = "" if own_line else "x "
        token: _CommentToken = _CommentToken(text, 1, len(lead) + 1, text.count("\n") + 1, 1)
        segments: list[_Segment] = list(_token_segments(token, (), (_CommentToken(lead + text, 1, 1, 1, 1),)))
    else:
        place: CommentPlace = CommentPlace(1, 1, 1, len(text) + 1, 1, False, own_line, True)
        segments = [_Segment(text, 1, 1, place, True, text, 1)]
    for segment in segments:
        native: tuple[Any, re.Match[str]] | None = _native(segment, forms)
        if native is None and segment.block_index + 1 < len(segment.block_lines) and _holds_marker(segment.raw or segment.text, forms):
            native = _native(replace(segment, raw=_locator(segment)[0]), forms)
            native = native if native is not None and native[1].start() < len(segment.raw or segment.text) else None
        if native is None:
            continue
        form, found = native
        found, locate, _ = _wrapped(segment, form, found)
        return form, tuple(selector.text for selector in _native_selectors(form, found, locate))
    return None


def _scope(verb: DirectiveVerb, line: int, layout: _Layout) -> tuple[int, int]:
    """
        Lines a line, next-line or file directive covers.

        Parameters
        ----------
        verb : DirectiveVerb
            The verb (not a block verb).
        line : int
            Line of the directive.
        layout : _Layout
            Code lines of the file.

        Returns
        ----------
        tuple[int, int]
            (first, last) covered lines; (0, 0) for nothing.
    """
    if verb is DirectiveVerb.IGNORE:
        return layout.spans.get(line, line), line
    if verb is DirectiveVerb.IGNORE_NEXT:
        following: list[int] = [number for number in layout.code_lines if number > line]
        target: int = min(following) if following else 0
        return target, target
    return 1, max(layout.line_count, 1)


def read_directives(source: SourceFile, tokens: Sequence[Any] | None, comment_kinds: frozenset[str], trivia_kinds: frozenset[str],
                    line_markers: Iterable[str], native_forms: Sequence[Any] = ()) -> DirectiveFile:
    """
        The JCCS directives of a file (plan 25, sections 4 and 5): read from its comment tokens, or from its lines
        with the comment markers of its language when it has no tokens. Pure and deterministic.

        Parameters
        ----------
        source : SourceFile
            The file.
        tokens : Sequence[Any] | None
            Lossless tokens of the file, or None / empty for a language without tokens.
        comment_kinds : frozenset[str]
            Token kinds that are comments.
        trivia_kinds : frozenset[str]
            Token kinds that carry no code (comments included).
        line_markers : Iterable[str]
            Line comment markers of the language (`#`, `//`).
        native_forms : Sequence[NativeSuppression]
            Native suppression forms of the language (plan 25, section 6); their directives carry the tool name as
            form, and are read whatever `[suppressions] native` says (the selection applies later).

        Returns
        ----------
        DirectiveFile
            The directives that apply, the problems and the native forms never honoured.
    """
    markers: tuple[str, ...] = tuple(sorted({marker for marker in line_markers if marker}, key=len, reverse=True))
    natives: tuple[str, ...] = tuple(form.marker for form in native_forms)
    if not has_candidate(source.text, natives):
        return NO_DIRECTIVES
    if tokens:
        segments: Iterator[_Segment] = (segment for token in tokens if str(token.kind) in comment_kinds for segment in _token_segments(token, markers, source.lines))
    elif markers:
        segments = _text_segments(source, markers, natives)
    else:
        return NO_DIRECTIVES
    layout: _Layout = _layout(source, tokens, trivia_kinds, markers)
    problems: list[DirectiveProblem] = []
    ignored: list[DirectiveProblem] = []
    header_files: set[tuple[int, int]] = set()
    directives: list[Directive] = []
    opened: list[Directive] = []
    consumed: set[tuple[int, int, int]] = set()
    for segment in segments:
        parsed: tuple[DirectiveVerb, tuple[Selector, ...], str, int] | None = _parse(segment, problems)
        form_name: str = JCCS_FORM
        if parsed is None:
            if DIRECTIVE_CLAIM.match(segment.text) or not native_forms or (segment.place.line, segment.place.column, segment.line) in consumed:
                continue
            late: bool = bool(layout.first_code) and segment.line >= layout.first_code
            native: tuple[Any, re.Match[str]] | None = _native(segment, native_forms, late)
            if native is None and segment.block_index + 1 < len(segment.block_lines) and _holds_marker(segment.raw or segment.text, native_forms):
                joined: str = _locator(segment)[0]
                native = _native(replace(segment, raw=joined), native_forms, late)
                native = native if native is not None and native[1].start() < len(segment.raw or segment.text) else None
            if native is None:
                continue
            form, found = native
            found, locate, reach = _wrapped(segment, form, found)
            consumed.update((segment.place.line, segment.place.column, line) for line in range(segment.line + 1, reach + 1))
            start_column: int = (segment.raw_column or segment.column) + found.start()
            end_column = (segment.raw_column or segment.column) + (found.end() if reach == segment.line else len((segment.raw or segment.text).rstrip()))
            native_selectors: tuple[Selector, ...] = _native_selectors(form, found, locate)
            if not native_selectors:
                ignored.append(DirectiveProblem(segment.line, start_column, end_column, f"blanket {form.tool} directive (no rule list, or a name for every rule) is never honoured",
                                                "name each rule it suppresses", form.tool))
                continue
            if form.position is NativePosition.HEADER and layout.first_code and segment.line >= layout.first_code:
                ignored.append(DirectiveProblem(segment.line, start_column, end_column, f"{form.tool} file directive after the first line of code is not honoured",
                                                "use a next-line form or a jccs: ignore-begin block", form.tool))
                continue
            native_verb: DirectiveVerb = NATIVE_VERBS[form.scope]
            place = CommentPlace(segment.place.line, segment.place.column, segment.place.end_line, segment.place.end_column, segment.place.marker_column,
                                 segment.place.block, segment.place.own_line, segment.whole)
            if native_verb is DirectiveVerb.IGNORE_NEXT and form.next_line is NextLine.PHYSICAL:
                after: int = segment.place.end_line if reach > segment.line else segment.line
                target: int = after + 1 if after < layout.line_count else 0
                directives.append(Directive(native_verb, form.tool, segment.line, start_column, end_column, native_selectors, "", SuppressionScope.NEXT_LINE,
                                            target, target, place))
                continue
            parsed = (native_verb, native_selectors, "", end_column)
            form_name = form.tool
            if native_verb is DirectiveVerb.IGNORE_BEGIN and getattr(form, "header_file", False):
                header_files.add((segment.line, start_column))
            column_override: int = start_column
        else:
            column_override = 0
        verb, selectors, reason, end_column = parsed
        column: int = column_override or segment.column + len(segment.text) - len(segment.text.lstrip(" \t"))
        place: CommentPlace = CommentPlace(segment.place.line, segment.place.column, segment.place.end_line, segment.place.end_column, segment.place.marker_column,
                                           segment.place.block, segment.place.own_line, segment.whole)
        scope: SuppressionScope = VERB_SCOPES[verb]
        native_form: bool = form_name != JCCS_FORM
        if verb is DirectiveVerb.IGNORE_FILE and not native_form:
            if layout.first_code and segment.line >= layout.first_code:
                problems.append(DirectiveProblem(segment.line, column, end_column, "ignore-file stands after the first line of code",
                                                 "move it to the top of the file, under the header comment"))
                continue
        if verb is DirectiveVerb.IGNORE_BEGIN:
            opened.append(Directive(verb, form_name, segment.line, column, end_column, selectors, reason, scope, 0, 0, place))
            continue
        if verb is DirectiveVerb.IGNORE_END:
            keys: frozenset[str] = frozenset(selector.key for selector in selectors)
            match: int = next((index for index in range(len(opened) - 1, -1, -1)
                               if opened[index].form == form_name and frozenset(item.key for item in opened[index].selectors) == keys), -1)
            closing: Directive = Directive(verb, form_name, segment.line, column, end_column, selectors, "", scope, 0, 0, place)
            if match < 0:
                (ignored if native_form else problems).append(DirectiveProblem(
                    segment.line, column, end_column, f"{form_name} end of block without a matching begin" if native_form else "ignore-end without a matching ignore-begin",
                    "an end of block repeats the names of its begin" if native_form else "an ignore-end repeats the selectors of its ignore-begin",
                    form_name if native_form else ""))
                continue
            begin: Directive = opened.pop(match)
            first: int = begin.line + 1
            last: int = segment.line - 1
            directives.append(Directive(begin.verb, begin.form, begin.line, begin.column, begin.end_column, begin.selectors, begin.reason, scope,
                                        first if first <= last else 0, last if first <= last else 0, begin.comment, closing))
            continue
        first, last = _scope(verb, segment.line, layout)
        directives.append(Directive(verb, form_name, segment.line, column, end_column, selectors, reason, scope, first, last, place))
    for begin in opened:
        if begin.form != JCCS_FORM and (begin.line, begin.column) in header_files and (not layout.first_code or begin.line < layout.first_code):
            directives.append(Directive(DirectiveVerb.IGNORE_FILE, begin.form, begin.line, begin.column, begin.end_column, begin.selectors, "",
                                        SuppressionScope.FILE, 1, max(layout.line_count, 1), begin.comment))
            continue
        if begin.form != JCCS_FORM:
            ignored.append(DirectiveProblem(begin.line, begin.column, begin.end_column, f"{begin.form} block is never closed", "close it with its end form", begin.form))
            continue
        problems.append(DirectiveProblem(begin.line, begin.column, begin.end_column, "ignore-begin is never closed",
                                         "close the block with an ignore-end that repeats its selectors"))
    directives.sort(key=lambda item: (item.line, item.column))
    problems.sort(key=lambda item: (item.line, item.column))
    ignored.sort(key=lambda item: (item.line, item.column))
    return DirectiveFile(tuple(directives), tuple(problems), tuple(ignored))

