import re
from collections.abc import Mapping
from typing import Any

from rich.style import Style
from textual import events
from textual.widgets import TextArea
from textual.widgets.text_area import TextAreaTheme


# Section header line of the rule file dialect.
SECTION_LINE: re.Pattern[str] = re.compile(r"^\s*\[([^\[\]]+)\]\s*$")

# Key line of the dialect (`key = value`).
KEY_LINE: re.Pattern[str] = re.compile(r"^(\s*)([a-z][a-z0-9_.]*\+?)(\s*=\s*)(.*)$")

# Code line (`|` after the indentation).
CODE_LINE: re.Pattern[str] = re.compile(r"^(\s*)\|(.*)$")

# Escapes of a code line.
ESCAPE: re.Pattern[str] = re.compile(r"\\[trs\\]")

# Argument reference (`@max_lines`).
REFERENCE: re.Pattern[str] = re.compile(r"@([a-z][a-z0-9_]*)")

# Keys whose value is checked against an enumeration, by section kind (`*` for any section).
ENUM_KEYS: dict[tuple[str, str], str] = {
    ("*", "severity"): "severity", ("*", "detection"): "detection", ("rule", "status"): "status", ("check", "kind"): "kind",
    ("check", "fix"): "fix", ("example", "kind"): "example_kind", ("argument", "type"): "type",
}

# Highlight names (TextAreaTheme syntax styles) of each token, and the theme variable that colours it.
TOKEN_VARIABLES: dict[str, str] = {
    "heading": "jccs-accent", "keyword": "jccs-link", "comment": "jccs-text-muted", "string": "jccs-success",
    "number": "jccs-minor", "escape": "jccs-warning", "reference": "jccs-info", "error": "jccs-error", "type": "jccs-major",
    "function": "jccs-link", "operator": "jccs-text-secondary",
}

# Pygments token types mapped to highlight names (C code lines, as SourceView).
PYGMENTS_NAMES: tuple[tuple[str, str], ...] = (
    ("Token.Comment", "comment"), ("Token.Literal.String", "string"), ("Token.Literal.Number", "number"),
    ("Token.Keyword.Type", "type"), ("Token.Keyword", "keyword"), ("Token.Name.Function", "function"), ("Token.Operator", "operator"),
)


def section_kind(name: str) -> str:
    """
        Kind of a section (`rule`, `epitech`, `argument`, `check`, `example`, `example_file`).

        Parameters
        ----------
        name : str
            Section name.

        Returns
        ----------
        str
            The kind.
    """
    if name.startswith("example:") and ":file:" in name:
        return "example_file"
    return name.split(":", 1)[0]


def tokenize_rule_text(text: str, vocabulary: Mapping[str, tuple[str, ...]]) -> dict[int, list[tuple[int, int | None, str]]]:
    """
        Highlights of a rule file (ui/06 section 8.4, UIR-09): a line tokenizer, no grammar; columns are UTF-8 byte
        offsets as TextArea expects.

        Parameters
        ----------
        text : str
            The buffer.
        vocabulary : Mapping[str, tuple[str, ...]]
            Words of the dialect (RulesBackend.rule_file_vocabulary).

        Returns
        ----------
        dict[int, list[tuple[int, int | None, str]]]
            (start, end, highlight name) by line index.
    """
    highlights: dict[int, list[tuple[int, int | None, str]]] = {}
    arguments: set[str] = {match.group(1).split(":", 1)[1].strip() for line in text.splitlines()
                           for match in [SECTION_LINE.match(line)] if match is not None and match.group(1).startswith("argument:")}
    kind: str = ""

    def byte(line: str, column: int) -> int:
        return len(line[:column].encode("utf-8"))

    for index, line in enumerate(text.split("\n")):
        spans: list[tuple[int, int | None, str]] = []
        stripped: str = line.strip()
        section: re.Match[str] | None = SECTION_LINE.match(line)
        if section is not None:
            kind = section_kind(section.group(1).strip())
            spans.append((0, None, "heading"))
        elif stripped.startswith(("#", ";")):
            spans.append((0, None, "comment"))
        elif (code := CODE_LINE.match(line)) is not None:
            start: int = len(code.group(1)) + 1
            spans.append((byte(line, start - 1), byte(line, start), "operator"))
            spans.extend(_c_spans(line, start, code.group(2)))
            for escape in ESCAPE.finditer(line, start):
                spans.append((byte(line, escape.start()), byte(line, escape.end()), "escape"))
        elif (entry := KEY_LINE.match(line)) is not None:
            key: str = entry.group(2)
            key_start: int = len(entry.group(1))
            spans.append((byte(line, key_start), byte(line, key_start + len(key)), "keyword"))
            value_start: int = key_start + len(key) + len(entry.group(3))
            value: str = entry.group(4)
            enum: str | None = ENUM_KEYS.get((kind, key)) or ENUM_KEYS.get(("*", key))
            allowed: tuple[str, ...] = ("good", "bad") if enum == "example_kind" else tuple(vocabulary.get(enum or "", ()))
            if enum is not None and value.strip() and allowed and value.strip() not in allowed:
                spans.append((byte(line, value_start), None, "error"))
            for reference in REFERENCE.finditer(value):
                name: str = "reference" if reference.group(1) in arguments else "error"
                spans.append((byte(line, value_start + reference.start()), byte(line, value_start + reference.end()), name))
        if spans:
            highlights[index] = spans
    return highlights


def _c_spans(line: str, start: int, code: str) -> list[tuple[int, int | None, str]]:
    """
        Highlights of the C text of a code line (Pygments `c` lexer).

        Parameters
        ----------
        line : str
            Whole line.
        start : int
            Column of the C text.
        code : str
            The C text.

        Returns
        ----------
        list[tuple[int, int | None, str]]
            The spans.
    """
    try:
        from pygments.lexers.c_cpp import CLexer
    except ImportError:
        return []
    spans: list[tuple[int, int | None, str]] = []
    column: int = start
    for token, value in CLexer().get_tokens(code):
        if value == "\n":
            continue
        name: str = next((highlight for prefix, highlight in PYGMENTS_NAMES if str(token).startswith(prefix)), "")
        if name:
            spans.append((len(line[:column].encode("utf-8")), len(line[:column + len(value)].encode("utf-8")), name))
        column += len(value)
    return spans


class RuleFileArea(TextArea):
    """
        Editor of a custom rule file (ui/06 section 8.4): line numbers, undo and redo, the rule dialect highlighted
        by a line tokenizer with Pygments C in code lines; `Tab` inserts a tab only inside `|` lines, elsewhere it
        moves the focus.
        (TextArea -> RuleFileArea)

        Attributes
        ----------
        vocabulary : Mapping[str, tuple[str, ...]]
            Words of the dialect.
        problem_lines : set[int]
            1-based lines of the validation problems, underlined.
    """

    def __init__(self, text: str = "", *, vocabulary: Mapping[str, tuple[str, ...]] | None = None, **kwargs: Any) -> None:
        """
            Create the editor.

            Parameters
            ----------
            text : str
                Initial text.
            vocabulary : Mapping[str, tuple[str, ...]] | None
                Words of the dialect.
            **kwargs : Any
                TextArea arguments.

            Returns
            ----------
            None
                Nothing.
        """
        self.vocabulary: Mapping[str, tuple[str, ...]] = vocabulary or {}
        self.problem_lines: set[int] = set()
        super().__init__(text, show_line_numbers=True, tab_behavior="focus", soft_wrap=False, **kwargs)

    def on_mount(self) -> None:
        """
            Register the theme built from the theme variables (colours only through them, UIV-02).

            Returns
            ----------
            None
                Nothing.
        """
        self.apply_theme()

    def apply_theme(self) -> None:
        """
            Build the syntax styles from the app theme variables; no colour in monochrome.

            Returns
            ----------
            None
                Nothing.
        """
        variables: dict[str, str] = getattr(self.app, "theme_variables", {}) or {}
        mono: bool = self.app.screen_stack[0].has_class("-mono") if self.app.screen_stack else False
        styles: dict[str, Style] = {}
        for name, variable in TOKEN_VARIABLES.items():
            colour: str | None = variables.get(variable)
            try:
                styles[name] = Style(bold=name == "heading", underline=name == "error") if mono or not colour else Style(
                    color=colour, bold=name == "heading", underline=name == "error")
            except Exception:
                styles[name] = Style(bold=name == "heading", underline=name == "error")
        self.register_theme(TextAreaTheme("jccs-rule", syntax_styles=styles))
        self.theme = "jccs-rule"
        self._build_highlight_map()
        self.refresh()

    def _build_highlight_map(self) -> None:
        """
            Highlights from the line tokenizer instead of a tree-sitter query.

            Returns
            ----------
            None
                Nothing.
        """
        self._line_cache.clear()
        self._highlights.clear()
        for line, spans in tokenize_rule_text(self.text, getattr(self, "vocabulary", {})).items():
            self._highlights[line].extend(spans)
        for line in getattr(self, "problem_lines", set()):
            if line >= 1:
                self._highlights[line - 1].append((0, None, "error"))

    def show_problems(self, lines: set[int]) -> None:
        """
            Underline the lines of the validation problems.

            Parameters
            ----------
            lines : set[int]
                1-based lines.

            Returns
            ----------
            None
                Nothing.
        """
        if lines != self.problem_lines:
            self.problem_lines = set(lines)
            self._build_highlight_map()
            self.refresh()

    async def _on_key(self, event: events.Key) -> None:
        """
            `Tab` inserts a tab inside a code line (escaped `\\t` stays the way to write one in other values).

            Parameters
            ----------
            event : events.Key
                The key.

            Returns
            ----------
            None
                Nothing.
        """
        if event.key == "tab" and not self.read_only:
            row: int = self.cursor_location[0]
            if CODE_LINE.match(self.document.get_line(row)):
                event.stop()
                event.prevent_default()
                self.insert("\t")
                return
        await super()._on_key(event)

    def current_section(self) -> str:
        """
            Section of the cursor line.

            Returns
            ----------
            str
                Section name ("" before the first header).
        """
        row: int = self.cursor_location[0]
        for index in range(row, -1, -1):
            match: re.Match[str] | None = SECTION_LINE.match(self.document.get_line(index))
            if match is not None:
                return match.group(1).strip()
        return ""

    def completions(self) -> list[str]:
        """
            Completion candidates at the cursor (ui/06 section 8.4): section names on an empty line before any key,
            keys of the current section, enum values after `=`, argument names after `@`.

            Returns
            ----------
            list[str]
                The candidates (full words).
        """
        row, column = self.cursor_location
        line: str = self.document.get_line(row)[:column]
        section: str = self.current_section()
        kind: str = section_kind(section) if section else ""
        if self.current_word().startswith("@"):
            return sorted({match.group(1).split(":", 1)[1].strip() for text_line in self.text.splitlines()
                           for match in [SECTION_LINE.match(text_line)] if match is not None and match.group(1).startswith("argument:")})
        entry: re.Match[str] | None = KEY_LINE.match(line)
        if entry is not None and "=" in line:
            key: str = entry.group(2)
            enum: str | None = ENUM_KEYS.get((kind, key)) or ENUM_KEYS.get(("*", key))
            if enum == "example_kind":
                return ["bad", "good"]
            return list(self.vocabulary.get(enum or "", ()))
        if line.strip().startswith("["):
            return [f"[{name}" for name in self.vocabulary.get("sections", ())]
        return list(self.vocabulary.get(kind, ()))

    def current_word(self) -> str:
        """
            Word before the cursor (what a completion replaces).

            Returns
            ----------
            str
                The word.
        """
        row, column = self.cursor_location
        line: str = self.document.get_line(row)[:column]
        match: re.Match[str] | None = re.search(r"[\[@]?[a-z0-9_.:]*$", line)
        return match.group(0) if match is not None else ""

    def complete(self, word: str) -> None:
        """
            Replace the word before the cursor with a completion.

            Parameters
            ----------
            word : str
                The completion.

            Returns
            ----------
            None
                Nothing.
        """
        typed: str = self.current_word()
        row, column = self.cursor_location
        prefix: str = "@" if typed.startswith("@") and not word.startswith("@") else ""
        self.replace(prefix + word, (row, column - len(typed)), (row, column))

    def find_next(self, needle: str) -> bool:
        """
            Select the next occurrence of a text after the cursor (wrapping).

            Parameters
            ----------
            needle : str
                The text.

            Returns
            ----------
            bool
                Whether it was found.
        """
        if not needle:
            return False
        lines: list[str] = self.text.split("\n")
        row, column = self.cursor_location
        order: list[int] = list(range(row, len(lines))) + list(range(0, row + 1))
        for position, index in enumerate(order):
            start: int = column if position == 0 else 0
            found: int = lines[index].find(needle, start)
            if position == len(order) - 1 and index == row and found >= column:
                found = -1
            if found >= 0:
                from textual.widgets.text_area import Selection

                self.selection = Selection((index, found), (index, found + len(needle)))
                self.scroll_cursor_visible()
                return True
        return False
