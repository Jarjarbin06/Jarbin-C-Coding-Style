import re
from collections.abc import Iterator, Mapping
from functools import lru_cache
from typing import Any

from sources.analysis.source import Line, SourceFile, visual_overflow_index, visual_width
from sources.analysis.syntax import Node
from sources.analysis.unit import CUnit
from sources.constants import DECLARATION_KINDS
from sources.enums import ArgumentType, Layer, NodeKind, TokenKind
from sources.rules.arguments import ArgumentSpec
from sources.rules.definition import CheckDefinition
from sources.rules.primitives.base import CheckRun, Finding, Primitive


# Region value of `blank_lines` for the gap between two consecutive function definitions.
BETWEEN_FUNCTIONS_REGION: str = "between:function_definition"

# Region value of `blank_lines` for the gap between the leading declarations of a function and its statements.
AFTER_DECLARATIONS_REGION: str = "after:declarations"

# Region value of `blank_lines` for every other line of a function body (one finding per blank line).
FUNCTION_BODY_REGION: str = "function_body"

# Bytes patterns of `text_regex` kept compiled (one per distinct pattern and flags of the loaded rules).
BYTES_PATTERN_CACHE_SIZE: int = 256


@lru_cache(maxsize=BYTES_PATTERN_CACHE_SIZE)
def _bytes_pattern(pattern: str, flags: int) -> re.Pattern[bytes]:
    """
        Bytes version of a text pattern of `text_regex` (`on = "bytes"`), compiled once per pattern and flags (plan 26,
        SPEED-06).

        Parameters
        ----------
        pattern : str
            Source of the text pattern.
        flags : int
            Flags of the text pattern.

        Returns
        ----------
        re.Pattern[bytes]
            The pattern, encoded with `surrogateescape`, without `re.UNICODE`.
    """
    return re.compile(pattern.encode("utf-8", "surrogateescape"), flags & ~re.UNICODE)


def _text_files(run: CheckRun) -> Iterator[SourceFile]:
    """
        Files to analyse that have text (not binary, not skipped).

        Parameters
        ----------
        run : CheckRun
            The check run.

        Returns
        ----------
        Iterator[SourceFile]
            The files.
    """
    for source in run.files:
        if not source.binary and source.skipped is None:
            yield source


def _limit_violation(value: int, parameters: Mapping[str, Any]) -> int | None:
    """
        Compare a count with the `exact`, `min` and `max` parameters.

        Parameters
        ----------
        value : int
            The measured count.
        parameters : Mapping[str, Any]
            Bound parameters (`exact`, `min`, `max`, any of them None).

        Returns
        ----------
        int | None
            The limit that is broken, or None when the count is accepted.
    """
    if parameters.get("exact") is not None and value != parameters["exact"]:
        return parameters["exact"]
    if parameters.get("max") is not None and value > parameters["max"]:
        return parameters["max"]
    if parameters.get("min") is not None and value < parameters["min"]:
        return parameters["min"]
    return None


class TextRegex(Primitive):
    """
        Search a regular expression in the raw bytes, the decoded text or each line of a file, and forbid or
        require it.
        (ABC -> Primitive)

        Attributes
        ----------
        kind : str
            "text_regex".
    """

    kind = "text_regex"
    layer = Layer.TEXT
    parameters = (
        ArgumentSpec("on", ArgumentType.ENUM, default="line", choices=("bytes", "text", "line"), description="What the pattern is applied to."),
        ArgumentSpec("pattern", ArgumentType.REGEX, required=True, description="Regular expression."),
        ArgumentSpec("mode", ArgumentType.ENUM, default="forbid", choices=("forbid", "require"), description="Forbid every match, or require one."),
        ArgumentSpec("anchor", ArgumentType.ENUM, default="any", choices=("any", "file_start", "file_end"), description="Where a match counts (and where a missing match is reported)."),
        ArgumentSpec("skip_empty_files", ArgumentType.BOOL, default=True, description="Ignore empty files."),
    )
    default_message = "{code}: '{value}' is not allowed here"

    def _matches(self, source: SourceFile, pattern: re.Pattern[str], on: str, anchor: str) -> Iterator[tuple[int, int, int, int, str]]:
        """
            Every accepted match, as positions.

            Parameters
            ----------
            source : SourceFile
                The file.
            pattern : re.Pattern[str]
                The pattern.
            on : str
                "bytes", "text" or "line".
            anchor : str
                "any", "file_start" or "file_end".

            Returns
            ----------
            Iterator[tuple[int, int, int, int, str]]
                (line, column, end_line, end_column, matched text) of each match.
        """
        if on == "line":
            for line in source.lines:
                for match in pattern.finditer(line.text):
                    yield line.number, match.start() + 1, line.number, match.end() + 1, match.group()
            return
        if on == "bytes":
            raw_pattern: re.Pattern[bytes] = _bytes_pattern(pattern.pattern, pattern.flags)
            for match in raw_pattern.finditer(source.raw):
                if (anchor == "file_start" and match.start() != 0) or (anchor == "file_end" and match.end() != len(source.raw)):
                    continue
                line, column = source.position(source.char_offset_of_byte(match.start()))
                end_line, end_column = source.position(source.char_offset_of_byte(match.end()))
                yield line, column, end_line, end_column, match.group().decode("utf-8", "surrogateescape")
            return
        for match in pattern.finditer(source.text):
            if (anchor == "file_start" and match.start() != 0) or (anchor == "file_end" and match.end() != len(source.text)):
                continue
            line, column = source.position(match.start())
            end_line, end_column = source.position(match.end())
            yield line, column, end_line, end_column, match.group()

    def run(self, run: CheckRun) -> Iterator[Finding]:
        """
            Run the check (see class description).

            Parameters
            ----------
            run : CheckRun
                Project context, files and parameters.

            Returns
            ----------
            Iterator[Finding]
                The problems found.
        """
        pattern: re.Pattern[str] = run.parameters["pattern"]
        on: str = run.parameters["on"]
        anchor: str = run.parameters["anchor"]
        for source in run.files:
            if source.skipped is not None or (source.binary and on != "bytes"):
                continue
            if run.parameters["skip_empty_files"] and not source.raw:
                continue
            matches: Iterator[tuple[int, int, int, int, str]] = self._matches(source, pattern, on, anchor)
            if run.parameters["mode"] == "forbid":
                for line, column, end_line, end_column, text in matches:
                    yield Finding(source.path, line, column, end_line, end_column, value=text)
                continue
            if next(matches, None) is None:
                if anchor == "file_start" or not source.lines:
                    yield Finding(source.path, 1, 1)
                else:
                    last: Line = source.lines[-1]
                    yield Finding(source.path, last.number, len(last.text) + 1)


class LineMetric(Primitive):
    """
        Measure every line of a file and compare the measure with a maximum.
        (ABC -> Primitive)

        Attributes
        ----------
        kind : str
            "line_metric".
    """

    kind = "line_metric"
    layer = Layer.TEXT
    parameters = (
        ArgumentSpec("measure", ArgumentType.ENUM, default="visual_columns", choices=("visual_columns", "characters", "bytes"), description="What is measured."),
        ArgumentSpec("tab_width", ArgumentType.INT, default=8, minimum=1, description="Columns between two tab stops (visual_columns only)."),
        ArgumentSpec("max", ArgumentType.INT, required=True, minimum=0, description="Largest accepted measure."),
    )
    default_message = "{code}: line is {value} columns long (max {limit})"

    def run(self, run: CheckRun) -> Iterator[Finding]:
        """
            Run the check (see class description).

            Parameters
            ----------
            run : CheckRun
                Project context, files and parameters.

            Returns
            ----------
            Iterator[Finding]
                The problems found.
        """
        measure: str = run.parameters["measure"]
        tab_width: int = run.parameters["tab_width"]
        limit: int = run.parameters["max"]
        for source in _text_files(run):
            for line in source.lines:
                overflow: int | None
                if measure == "visual_columns":
                    value: int = visual_width(line.text, tab_width)
                    overflow = visual_overflow_index(line.text, tab_width, limit)
                elif measure == "characters":
                    value = len(line.text)
                    overflow = limit if value > limit else None
                else:
                    value = len(line.text.encode("utf-8", "surrogateescape"))
                    overflow = None
                    if value > limit:
                        overflow = len(line.text.encode("utf-8", "surrogateescape")[:limit].decode("utf-8", "ignore"))
                if value > limit:
                    yield Finding(source.path, line.number, (overflow or 0) + 1, line.number, len(line.text) + 1, value=value, limit=limit)


class BlankLines(Primitive):
    """
        Count blank lines in a region (start of file, end of file, between two function definitions) and
        compare the count with `exact`, `min` and `max`.
        (ABC -> Primitive)

        Attributes
        ----------
        kind : str
            "blank_lines".
    """

    kind = "blank_lines"
    layer = Layer.SYNTAX
    parameters = (
        ArgumentSpec("region", ArgumentType.ENUM, required=True, choices=("file_start", "file_end", BETWEEN_FUNCTIONS_REGION, AFTER_DECLARATIONS_REGION, FUNCTION_BODY_REGION), description="Region whose blank lines are counted."),
        ArgumentSpec("exact", ArgumentType.INT, minimum=0, description="Required number of blank lines."),
        ArgumentSpec("min", ArgumentType.INT, minimum=0, description="Smallest accepted number of blank lines."),
        ArgumentSpec("max", ArgumentType.INT, minimum=0, description="Largest accepted number of blank lines."),
    )
    default_message = "{code}: {value} blank line(s) (expected {limit})"

    def validate(self, parameters: Mapping[str, Any], check: CheckDefinition) -> None:
        """
            Require at least one of `exact`, `min` and `max`.

            Parameters
            ----------
            parameters : Mapping[str, Any]
                Bound parameter values.
            check : CheckDefinition
                The check definition.

            Returns
            ----------
            None
                Nothing.

            Raises
            ----------
            ValueError
                No limit is given.
        """
        if parameters["region"] != FUNCTION_BODY_REGION and all(parameters.get(key) is None for key in ("exact", "min", "max")):
            raise ValueError("blank_lines needs at least one of 'exact', 'min' or 'max'")

    def _between_functions(self, run: CheckRun, unit: CUnit) -> Iterator[Finding]:
        """
            Check the gaps between consecutive top-level function definitions. Gaps holding anything but blank
            lines and comments (declarations, directives) are ignored.

            Parameters
            ----------
            run : CheckRun
                The check run.
            unit : CUnit
                The file.

            Returns
            ----------
            Iterator[Finding]
                The problems found.
        """
        code_lines: set[int] = set()
        comment_lines: set[int] = set()
        for token in unit.tokens:
            if token.kind is TokenKind.COMMENT:
                comment_lines.update(range(token.line, token.end_line + 1))
            elif not token.is_trivia:
                code_lines.update(range(token.line, token.end_line + 1))
        items: list[Node] = unit.tree.children
        for previous, current in zip(items, items[1:]):
            if previous.kind is not NodeKind.FUNCTION_DEFINITION or current.kind is not NodeKind.FUNCTION_DEFINITION:
                continue
            gap: range = range(previous.end_line + 1, current.line)
            if any(number in code_lines for number in gap):
                continue
            blank: int = sum(1 for number in gap if number not in comment_lines and unit.source.line(number).is_blank)
            limit: int | None = _limit_violation(blank, run.parameters)
            if limit is not None:
                yield Finding(unit.path, current.line, current.column, value=blank, limit=limit, name=current.name, node_key=id(current))

    def _declaration_gap(self, unit: CUnit, body: Node) -> tuple[Node | None, range]:
        """
            Gap between the leading declarations of a function body and its first statement.

            Parameters
            ----------
            unit : CUnit
                The file.
            body : Node
                The function body.

            Returns
            ----------
            tuple[Node | None, range]
                The first statement after the declarations (None when there is none or no declaration), and the
                lines of the gap.
        """
        items: list[Node] = body.children
        count: int = 0
        while count < len(items) and items[count].kind in DECLARATION_KINDS:
            count += 1
        if count == 0 or count == len(items):
            return None, range(0)
        return items[count], range(items[count - 1].end_line + 1, items[count].line)

    def _function_bodies(self, run: CheckRun, region: str) -> Iterator[Finding]:
        """
            Blank lines inside function bodies: the declaration gap (`after:declarations`), or every other blank
            line (`function_body`, reported one by one).

            Parameters
            ----------
            run : CheckRun
                The check run.
            region : str
                The region.

            Returns
            ----------
            Iterator[Finding]
                The problems found.
        """
        for unit in run.units():
            comment_lines: set[int] = set()
            for token in unit.comments:
                comment_lines.update(range(token.line, token.end_line + 1))
            for function in unit.functions:
                body: Node = function.node.fields["body"]
                statement, gap = self._declaration_gap(unit, body)
                if region == AFTER_DECLARATIONS_REGION:
                    if statement is None:
                        continue
                    blank: int = sum(1 for number in gap if unit.source.line(number).is_blank)
                    limit: int | None = _limit_violation(blank, run.parameters)
                    if limit is not None:
                        yield Finding(unit.path, statement.line, statement.column, value=blank, limit=limit, name=function.name, node_key=id(body))
                    continue
                for number in range(body.line + 1, body.end_line):
                    if number in gap or number in comment_lines or not unit.source.line(number).is_blank:
                        continue
                    yield Finding(unit.path, number, 1, value=1, limit=0, name=function.name, node_key=(id(body), number))

    def run(self, run: CheckRun) -> Iterator[Finding]:
        """
            Run the check (see class description).

            Parameters
            ----------
            run : CheckRun
                Project context, files and parameters.

            Returns
            ----------
            Iterator[Finding]
                The problems found.
        """
        region: str = run.parameters["region"]
        if region == BETWEEN_FUNCTIONS_REGION:
            for unit in run.units():
                yield from self._between_functions(run, unit)
            return
        if region in (AFTER_DECLARATIONS_REGION, FUNCTION_BODY_REGION):
            yield from self._function_bodies(run, region)
            return
        for source in _text_files(run):
            lines: tuple[Line, ...] = source.lines
            if region == "file_start":
                count: int = 0
                while count < len(lines) and lines[count].is_blank:
                    count += 1
                limit: int | None = _limit_violation(count, run.parameters)
                if limit is not None:
                    yield Finding(source.path, 1, 1, value=count, limit=limit)
                continue
            last_content: int = len(lines)
            while last_content > 0 and lines[last_content - 1].is_blank:
                last_content -= 1
            count = len(lines) - last_content
            limit = _limit_violation(count, run.parameters)
            if limit is not None:
                line: int = min(last_content + limit + 1, len(lines)) if count > limit else max(len(lines), 1)
                yield Finding(source.path, line, 1, value=count, limit=limit)
