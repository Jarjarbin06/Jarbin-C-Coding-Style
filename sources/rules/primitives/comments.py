import re
from collections.abc import Iterator, Mapping
from dataclasses import dataclass, field
from pathlib import PurePosixPath
from typing import Any

from sources.analysis.directives import Directive
from sources.analysis.syntax import Node
from sources.analysis.tokens import Token
from sources.analysis.unit import CUnit
from sources.constants import CONDITIONAL_BRANCHES, CONDITIONAL_OPENERS
from sources.enums import ArgumentType, Layer, TokenKind
from sources.rules.arguments import ArgumentSpec
from sources.rules.definition import CheckDefinition
from sources.rules.primitives.base import CheckRun, Finding, Primitive, node_finding, token_finding
from sources.rules.primitives.constructs import export_calls
from sources.rules.primitives.layout import starts_line


# Token kinds `token_regex` can search.
SEARCHED_TOKEN_KINDS: tuple[str, ...] = (TokenKind.COMMENT.value, TokenKind.STRING.value, TokenKind.CHAR.value, TokenKind.WHITESPACE.value)

# Items `preceding_comment` can require a comment before (`exported_function`: a function definition named by a
# file-scope call of an export macro, `export_macros`).
COMMENTED_ITEMS: tuple[str, ...] = ("function_definition", "exported_function", "file_scope_variable", "static_local_variable")

# What `header_comment` checks: a comment first in the file, or the file name in that comment.
HEADER_MODES: tuple[str, ...] = ("present", "file_name")

# What `conditional_comments` checks: the comment of `#endif`, the comment of `#else`, or the sense they state.
CONDITIONAL_MODES: tuple[str, ...] = ("endif", "else", "sense")

# Tokens skipped when looking for the token before or after an item.
LAYOUT_KINDS: frozenset[TokenKind] = frozenset({TokenKind.WHITESPACE, TokenKind.NEWLINE, TokenKind.LINE_SPLICE})

# Comment delimiters removed before reading the text of a comment.
COMMENT_DELIMITERS: re.Pattern[str] = re.compile(r"^\s*(/\*+|//)|\*+/\s*$")

# `defined X` and `defined (X)`, reduced to `X` when a condition is compared with its comment.
DEFINED_PATTERN: re.Pattern[str] = re.compile(r"defined\s*\(?\s*(\w+)\s*\)?")

# Prefixes that state a negated condition in a comment (spaces removed).
NEGATION_PREFIXES: tuple[str, ...] = ("not", "!")


class TokenRegex(Primitive):
    """
        Search a regular expression inside comment, string, character or whitespace tokens, and report every match,
        located on the matched text.
        (ABC -> Primitive)

        Attributes
        ----------
        kind : str
            "token_regex".
    """

    kind = "token_regex"
    layer = Layer.SYNTAX
    parameters = (
        ArgumentSpec("kinds", ArgumentType.LIST, required=True, item_type=ArgumentType.ENUM, choices=SEARCHED_TOKEN_KINDS, description="Token kinds searched."),
        ArgumentSpec("pattern", ArgumentType.REGEX, required=True, description="Regular expression searched in the token text."),
    )
    where_keys = frozenset({"context", "not_context"})
    default_message = "{code}: '{value}' is forbidden here"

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
        kinds: frozenset[TokenKind] = frozenset(TokenKind(kind) for kind in run.parameters["kinds"])
        pattern: re.Pattern[str] = run.parameters["pattern"]
        for unit in run.units():
            for token in unit.tokens:
                if token.kind not in kinds or not run.token_selected(unit, token, frozenset()):
                    continue
                for match in pattern.finditer(token.text):
                    before: str = token.text[:match.start()]
                    breaks: int = before.count("\n")
                    column: int = token.column + match.start() if breaks == 0 else match.start() - before.rfind("\n")
                    line: int = token.line + breaks
                    yield Finding(unit.path, line, column, line, column + len(match.group()), name=match.group(), value=match.group(), node_key=(token.index, match.start()))


def _neighbour(unit: CUnit, index: int, step: int) -> Token | None:
    """
        Nearest token that is not whitespace, a line break or a line splice, from a token index.

        Parameters
        ----------
        unit : CUnit
            The file.
        index : int
            Index to start from (excluded).
        step : int
            -1 to look backward, 1 to look forward.

        Returns
        ----------
        Token | None
            The token, or None at the edge of the file.
    """
    index += step
    while 0 <= index < len(unit.tokens):
        if unit.tokens[index].kind not in LAYOUT_KINDS:
            return unit.tokens[index]
        index += step
    return None


class PrecedingComment(Primitive):
    """
        Items that must be preceded by a comment of their own: function definitions, exported function definitions
        (named by a file-scope call of a macro matching `export_macros`, such as `EXPORT_SYMBOL(name);`), file-scope
        variable definitions and `static` local variables. The token before the item (blank lines allowed) must be a
        comment that starts its line, is not part of a preprocessor directive and, when `opener` is set, starts with
        it (`/**` for kernel-doc).
        (ABC -> Primitive)

        Attributes
        ----------
        kind : str
            "preceding_comment".
    """

    kind = "preceding_comment"
    layer = Layer.SYNTAX
    parameters = (
        ArgumentSpec("items", ArgumentType.LIST, required=True, item_type=ArgumentType.ENUM, choices=COMMENTED_ITEMS, description="Items that need a comment before them."),
        ArgumentSpec("opener", ArgumentType.STR, default="", description="Text the comment must start with, such as /** for kernel-doc (empty: any comment)."),
        ArgumentSpec("export_macros", ArgumentType.REGEX, description="Full-match pattern of the export macro names (needed by exported_function)."),
    )
    where_keys = frozenset({"name"})
    default_message = "{code}: no comment before '{name}'"

    def validate(self, parameters: Mapping[str, Any], check: CheckDefinition) -> None:
        """
            Require `export_macros` with the `exported_function` items.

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
                `exported_function` without `export_macros`.
        """
        if "exported_function" in parameters["items"] and parameters["export_macros"] is None:
            raise ValueError("preceding_comment needs 'export_macros' with the items exported_function")

    def _items(self, unit: CUnit, items: frozenset[str], export_macros: re.Pattern[str] | None) -> Iterator[tuple[Node, str]]:
        """
            Items of a file that need a comment, with their name.

            Parameters
            ----------
            unit : CUnit
                The file.
            items : frozenset[str]
                Enabled item kinds.
            export_macros : re.Pattern[str] | None
                Pattern of the export macro names (`exported_function`).

            Returns
            ----------
            Iterator[tuple[Node, str]]
                (node whose first token starts the item, name) pairs.
        """
        exported: frozenset[str] = frozenset()
        if "exported_function" in items and export_macros is not None:
            exported = frozenset(argument.text for _, argument in export_calls(unit, export_macros))
        for function in unit.functions:
            if "function_definition" in items or function.name in exported:
                yield function.node, function.name
        seen: set[int] = set()
        for variable in unit.variables:
            wanted: str = "static_local_variable" if variable.local else "file_scope_variable"
            if wanted not in items or not variable.is_definition or id(variable.declaration) in seen:
                continue
            seen.add(id(variable.declaration))
            yield variable.declaration, variable.name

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
        items: frozenset[str] = frozenset(run.parameters["items"])
        opener: str = run.parameters["opener"]
        export_macros: re.Pattern[str] | str | None = run.parameters["export_macros"]
        if isinstance(export_macros, str):
            export_macros = re.compile(export_macros)
        for unit in run.units():
            found: list[Finding] = []
            for node, name in self._items(unit, items, export_macros):
                if node.first is None or not run.selection.name_matches(name):
                    continue
                previous: Token | None = _neighbour(unit, node.first.index, -1)
                if (previous is not None and previous.kind is TokenKind.COMMENT and not previous.in_directive and starts_line(unit, previous)
                        and previous.text.startswith(opener)):
                    continue
                found.append(node_finding(unit.path, node, name=name))
            yield from sorted(found, key=lambda finding: (finding.line, finding.column))


class HeaderComment(Primitive):
    """
        The first token of a file is a comment (`present`), and that comment names the file (`file_name`: the base
        name of the file appears in it). Empty files are not checked; `file_name` says nothing when there is no
        header comment.
        (ABC -> Primitive)

        Attributes
        ----------
        kind : str
            "header_comment".
    """

    kind = "header_comment"
    layer = Layer.SYNTAX
    parameters = (
        ArgumentSpec("mode", ArgumentType.ENUM, default="present", choices=HEADER_MODES, description="What is checked."),
    )
    default_message = "{code}: the file does not start with a comment"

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
        mode: str = run.parameters["mode"]
        for unit in run.units():
            first: Token | None = _neighbour(unit, -1, 1)
            if first is None:
                continue
            name: str = PurePosixPath(unit.path).name
            if first.kind is not TokenKind.COMMENT:
                if mode == "present":
                    yield Finding(unit.path, 1, 1, name=name, node_key=unit.path)
            elif mode == "file_name" and name not in first.text:
                yield token_finding(unit.path, first, name=name, value=name, node_key=unit.path)


@dataclass(slots=True)
class _Conditional:
    """
        One open `#if` / `#ifdef` / `#ifndef` block while walking the directives of a file.
        (dataclass)

        Attributes
        ----------
        opener : Directive
            The opening directive.
        condition : str
            Its condition, as written (comments removed).
        negated : bool
            Whether the code that follows runs when the condition is false (`#ifndef`, or after `#else`).
        nested : bool
            Whether it is inside another conditional or contains one.
        has_elif : bool
            Whether it has an `#elif` branch (its sense is then not checked).
    """

    opener: Directive
    condition: str
    negated: bool
    nested: bool = False
    has_elif: bool = field(default=False)


def _comment_of(directive: Directive) -> Token | None:
    """
        Comment written on a directive line.

        Parameters
        ----------
        directive : Directive
            The directive.

        Returns
        ----------
        Token | None
            The first comment token, or None.
    """
    return next((token for token in directive.tokens if token.kind is TokenKind.COMMENT), None)


def _condition_text(directive: Directive) -> str:
    """
        Condition of an opening directive, without comments, spaces removed and `defined X` reduced to `X`.

        Parameters
        ----------
        directive : Directive
            An `#if`, `#ifdef` or `#ifndef` directive.

        Returns
        ----------
        str
            The condition.
    """
    text: str = "".join(token.text for token in directive.operand_tokens if token.kind is not TokenKind.COMMENT)
    return re.sub(r"\s+", "", DEFINED_PATTERN.sub(r"\1", text))


def _states(comment: Token, condition: str, negated: bool) -> bool:
    """
        Whether a comment states a condition with the given sense (`foo`, `not foo` or `!foo`).

        Parameters
        ----------
        comment : Token
            The comment.
        condition : str
            The condition (see `_condition_text`).
        negated : bool
            Whether the comment must state the negated condition.

        Returns
        ----------
        bool
            True when the comment starts with the condition in the right sense.
    """
    text: str = re.sub(r"\s+", "", DEFINED_PATTERN.sub(r"\1", COMMENT_DELIMITERS.sub("", comment.text)))
    if not negated:
        return text.startswith(condition)
    return any(text.startswith(prefix + condition) or text.startswith(f"{prefix}({condition})") for prefix in NEGATION_PREFIXES)


class ConditionalComments(Primitive):
    """
        Comments of conditional directives: every `#endif` has a comment, except for a short conditional that is not
        nested (`endif`); every `#else` has a comment (`else`); the comment of an `#else` or `#endif` states the
        condition with its sense, `not X` after `#ifndef X` or after the `#else` of `#ifdef X` (`sense`, chains with
        `#elif` are not checked).
        (ABC -> Primitive)

        Attributes
        ----------
        kind : str
            "conditional_comments".
    """

    kind = "conditional_comments"
    layer = Layer.TOKENS
    parameters = (
        ArgumentSpec("mode", ArgumentType.ENUM, required=True, choices=CONDITIONAL_MODES, description="What is checked."),
        ArgumentSpec("short_lines", ArgumentType.INT, default=5, minimum=0, description="Most lines between a non-nested opener and its #endif for the #endif to need no comment."),
    )
    default_message = "{code}: #{name} has no comment"

    def _check(self, unit: CUnit, frame: _Conditional, directive: Directive, mode: str, short_lines: int) -> Finding | None:
        """
            Problem of an `#else` or `#endif` directive.

            Parameters
            ----------
            unit : CUnit
                The file.
            frame : _Conditional
                Its conditional (sense already flipped after `#else`).
            directive : Directive
                The `#else` or `#endif`.
            mode : str
                What is checked.
            short_lines : int
                Most lines of a short conditional.

            Returns
            ----------
            Finding | None
                The finding, or None.
        """
        comment: Token | None = _comment_of(directive)
        location: Token = directive.tokens[0]
        if mode == "sense":
            if comment is None or frame.has_elif or _states(comment, frame.condition, frame.negated):
                return None
            expected: str = ("not " if frame.negated else "") + frame.condition
            return token_finding(unit.path, location, name=directive.name, value=expected, node_key=directive.line)
        if comment is not None or directive.name != mode:
            return None
        if mode == "endif" and not frame.nested and directive.line - frame.opener.line - 1 <= short_lines:
            return None
        return token_finding(unit.path, location, name=directive.name, value=directive.name, node_key=directive.line)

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
        mode: str = run.parameters["mode"]
        short_lines: int = run.parameters["short_lines"]
        for unit in run.units():
            stack: list[_Conditional] = []
            for directive in unit.directives:
                if directive.name in CONDITIONAL_OPENERS:
                    if stack:
                        stack[-1].nested = True
                    stack.append(_Conditional(directive, _condition_text(directive), directive.name == "ifndef", nested=bool(stack)))
                elif directive.name in CONDITIONAL_BRANCHES and stack:
                    frame: _Conditional = stack[-1]
                    if directive.name != "else":
                        frame.has_elif = True
                        continue
                    frame.negated = not frame.negated
                    finding: Finding | None = self._check(unit, frame, directive, mode, short_lines)
                    if finding is not None:
                        yield finding
                elif directive.name == "endif" and stack:
                    finding = self._check(unit, stack.pop(), directive, mode, short_lines)
                    if finding is not None:
                        yield finding


# Start of a sentence in a comment: the comment opening, or an end of sentence followed by whitespace (and the
# leading star of the next line of a block comment), then a word.
SENTENCE_START_PATTERN: re.Pattern[str] = re.compile(r"(?:\A\s*(?:/\*+|//+)|[.?!])\s+(?:\*\s+)?([A-Za-z][A-Za-z0-9_]*)(?=(.?))")

# Abbreviations whose period does not end a sentence (checked at the end of the text before the period).
ABBREVIATIONS: tuple[str, ...] = ("e.g", "i.e", "etc", "vs", "cf")

# Characters that, right after a word, show that it is a file name, a path, a call or a part of an identifier.
NAME_FOLLOWERS: frozenset[str] = frozenset({".", "/", "(", "_", "-", ":", "["})


class SentenceStart(Primitive):
    """
        Sentences of comments that start with a lower-case word, when that word is not an identifier or a keyword
        written in the code of the file (a lower-case identifier keeps its spelling), nor a file name, a path or a
        call. Abbreviations such as "e.g." do not end a sentence; comments on directive lines are not checked.
        (ABC -> Primitive)

        Attributes
        ----------
        kind : str
            "sentence_start".
    """

    kind = "sentence_start"
    layer = Layer.TOKENS
    default_message = "{code}: the sentence starting with '{name}' does not start with a capital letter"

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
        for unit in run.units():
            names: frozenset[str] = frozenset(token.text for token in unit.tokens if token.kind in (TokenKind.IDENTIFIER, TokenKind.KEYWORD))
            for comment in unit.comments:
                if comment.in_directive:
                    continue
                for match in SENTENCE_START_PATTERN.finditer(comment.text):
                    word: str = match.group(1)
                    if not word[0].islower() or word in names or match.group(2) in NAME_FOLLOWERS:
                        continue
                    if match.group(0)[0] in ".?!" and comment.text[:match.start()].lower().endswith(ABBREVIATIONS):
                        continue
                    before: str = comment.text[:match.start(1)]
                    breaks: int = before.count("\n")
                    column: int = comment.column + match.start(1) if breaks == 0 else match.start(1) - before.rfind("\n")
                    line: int = comment.line + breaks
                    yield Finding(unit.path, line, column, line, column + len(word), name=word, value=word, node_key=(comment.index, match.start(1)))
