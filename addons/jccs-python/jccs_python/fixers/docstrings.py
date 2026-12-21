"""
    Docstring fixers of the Python addon. The template fixer inserts the docstring a `python:docstrings` check finds missing, or
    the `Args:`, `Returns:`, `Yields:`, `Raises:` or `Attributes:` section (or the `Args:` entries) a Google docstring
    lacks. The parts the code decides are filled from it (parameter names, return or yield, raised exceptions, public
    attributes); the prose is a short placeholder the author replaces (`Describe area.`). The template follows the guide
    of the check (`style`): a PEP 257 one-line docstring for `pep257` and `pep8`, Google sections for `google`. It adds
    text, so the rules declare it `unsafe`; the fixer proves every edit itself: the syntax tree without docstrings is
    unchanged, or nothing is proposed.

    The docstring editor (plan 28, PY8: `docstring_literal`, `rewrite_docstring`) rewrites the lines of one docstring
    as written, prefix, quotes, escapes and indentation kept, and checks that the new value is the old value with the
    same change. The fixers built on it (`DocstringEdit`: summary period, summary mood, blank line after the summary,
    one-line docstring, closing quotes, indentation of the lines, indentation of a section) are unsafe and prove each
    edit with `code_dump` (`Fixer.proof`).
"""
import ast
import re
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, replace
from pathlib import PurePosixPath
from types import MappingProxyType
from typing import Any

from jccs_api.fixers import Edit, FixContext, Fixer
from jccs_python.constants import (CATEGORY_WORDS, CLASS_SCOPES, CODE_DUMP_PROOF, FILE_SCOPES, FUNCTION_SCOPES, INLINE_TRIVIA_KINDS, LANGUAGE,
                                   MOOD_DESCRIPTIVE, MOOD_IMPERATIVE, NAMED_ITEM_PATTERN, OVERLOAD_DECORATORS, PREFIX_PATTERN, PROPERTY_DECORATORS,
                                   SUMMARY_ENDINGS)
from jccs_python.fixers.code import node_span, split_statements
from jccs_python.fixers.proofs import code_dump, parse, same_code
from jccs_python.parsing import quiet_parse
from jccs_python.frontend import PythonFrontend, PythonUnit
from jccs_python.primitives.docstrings import (Definition, Docstrings, Section, _blank, _indent, _is_generator, _item_indent, _public_attributes,
                                               _raised_names, _returns_value, _value_lines, _verb_base, definitions, documented_parameters, mood_of,
                                               parse_sections, third_person)
from jccs_python.primitives.layout import FileLayout, with_defaults
from jccs_python.tokens import PythonToken
from jccs_python.tree import PythonNode


__all__ = [
    "DOCSTRING_FIXERS",
    "DocstringClosingQuotes",
    "DocstringEdit",
    "DocstringLiteral",
    "DocstringOneLine",
    "DocstringReindent",
    "DocstringSectionIndent",
    "DocstringSummaryBlank",
    "DocstringSummaryMood",
    "DocstringSummaryPeriod",
    "DocstringTemplate",
    "docstring_literal",
    "rewrite_docstring",
]


# Aspects of `python:docstrings` the template fixes: a missing docstring (`comment_after_def`: a non-public method
# with neither docstring nor comment, PEP 8), or a missing Google section.
TEMPLATE_ASPECTS: tuple[str, ...] = ("present", "comment_after_def", "args_section", "returns_section", "yields_section", "raises_section", "attributes_section")

# Google section that each section aspect inserts.
ASPECT_SECTIONS: Mapping[str, str] = {
    "args_section": "Args", "returns_section": "Returns", "yields_section": "Yields", "raises_section": "Raises",
    "attributes_section": "Attributes",
}

# Order of the sections of a Google function docstring (Google 3.8.3: Args, then Returns or Yields, then Raises).
FUNCTION_SECTION_ORDER: tuple[str, ...] = ("Args", "Returns", "Yields", "Raises")

# Longest template line of each guide, indentation and quotes included: PEP 8 docstring lines (72, PYPEP8-W505),
# Google lines and summaries (80, PYGOOGLE-L1 and PYGOOGLE-D2); PEP 257 sets no limit, the PEP 8 one is used.
TEMPLATE_WIDTHS: Mapping[str, int] = {"pep8": 72, "pep257": 72, "google": 80}

# Guides whose rules check the length of docstring lines: a template that cannot fit is not proposed.
STRICT_WIDTH_STYLES: frozenset[str] = frozenset({"pep8", "google"})

# Indent of Google section items under their header when neither the docstring nor the file sets one.
DEFAULT_ITEM_INDENT: int = 4

# Quotes of an inserted docstring (PEP 257 D300, Google 3.8.1).
TRIPLE_DOUBLE: str = '"""'

# Parameter key `docstring_section_indent` adds to the check parameters: the item indent the file uses.
FILE_INDENT_KEY: str = "file_indent"

# Opening quotes a docstring may use for a section to be inserted into it.
TRIPLE_QUOTES: tuple[str, ...] = ('"""', "'''")

# Token kinds that are not code, skipped when looking for the body of a definition.
NON_CODE_KINDS: frozenset[str] = frozenset({"whitespace", "nl", "comment", "continuation", "newline", "indent", "dedent"})

# First tokens of a top-level definition, separated from a module docstring inserted above it by blank lines.
DEFINITION_STARTS: frozenset[str] = frozenset({"def", "class", "async", "@"})

# Blank lines around a top-level definition (PEP 8 E302, Google 3.5).
TOP_LEVEL_BLANK_LINES: int = 2

# Largest edit distance (insertions, deletions, substitutions, swaps of two neighbours) between a misspelt `Args:` entry
# and the one missing parameter it is renamed to (plan 28, P-49).
MAX_ENTRY_DISTANCE: int = 2

# Indentation of a body moved off its header line under a new docstring (one level, PEP 8).
BODY_INDENT: str = "    "

# Imperative verb of a function summary placeholder (PEP 257 D401; Google 3.8.3 in an imperative file).
IMPERATIVE_VERB: str = "Describe"

# Descriptive verb of a function summary placeholder (Google 3.8.3 in a file of descriptive summaries).
DESCRIPTIVE_VERB: str = "Describes"


@dataclass(frozen=True, slots=True)
class Piece:
    """
        A line of a template with its shorter variants, tried in order until one fits the width of the guide.
        (dataclass)

        Attributes
        ----------
        variants : tuple[str, ...]
            The texts, without indentation, longest first.
    """

    variants: tuple[str, ...]


def _apply(text: str, edits: Sequence[Edit]) -> str:
    """
        Text after non-overlapping edits.

        Parameters
        ----------
        text : str
            The text.
        edits : Sequence[Edit]
            The edits.

        Returns
        ----------
        str
            The new text.
    """
    for edit in sorted(edits, key=lambda item: item.start, reverse=True):
        text = text[:edit.start] + edit.replacement + text[edit.end:]
    return text


def _is_property(definition: Definition) -> bool:
    """
        Whether a function is a property getter (documented like an attribute, Google 3.8.3).

        Parameters
        ----------
        definition : Definition
            The function.

        Returns
        ----------
        bool
            True for a property.
    """
    return any(decorator in PROPERTY_DECORATORS for decorator in definition.decorators)


def _file_mood(unit: PythonUnit) -> str:
    """
        Mood of the function summaries of a file: the mood of the first one written with a known verb, as the Google
        mood consistency check reads it (PYGOOGLE-D12); imperative when none has one.

        Parameters
        ----------
        unit : PythonUnit
            The unit.

        Returns
        ----------
        str
            MOOD_IMPERATIVE or MOOD_DESCRIPTIVE.
    """
    for definition in definitions(unit):
        if definition.category not in FUNCTION_SCOPES or definition.docstring is None or _is_property(definition):
            continue
        mood, _ = mood_of(definition.value)
        if mood is not None:
            return mood
    return MOOD_IMPERATIVE


def _summary(unit: PythonUnit, definition: Definition, style: str) -> Piece:
    """
        Summary placeholder of an item: a sentence ending with a period, in the imperative mood for a function (or in
        the mood of the file for `google`), like an attribute for a property.

        Parameters
        ----------
        unit : PythonUnit
            The unit.
        definition : Definition
            The item.
        style : str
            The guide.

        Returns
        ----------
        Piece
            The summary and its shorter variants.
    """
    if definition.category == "module":
        stem: str = PurePosixPath(definition.name).stem
        return Piece((f"Describe the {stem} module.", "Describe the module."))
    if definition.category == "package":
        folder: str = PurePosixPath(definition.name).parent.name
        return Piece((f"Describe the {folder} package.", "Describe the package.") if folder else ("Describe the package.",))
    if definition.category in CLASS_SCOPES:
        return Piece((f"Describe {definition.name}.", "Describe the class."))
    if _is_property(definition):
        return Piece((f"The {definition.name}.", "The property."))
    descriptive: bool = style == "google" and _file_mood(unit) == MOOD_DESCRIPTIVE
    verb: str = DESCRIPTIVE_VERB if descriptive else IMPERATIVE_VERB
    noun: str = "method" if definition.category in ("method", "init", "magic") else "function"
    return Piece((f"{verb} {definition.name}.", f"{verb} the {noun}."))


def _argument_piece(name: str, annotated: bool) -> Piece:
    """
        `Args:` entry of a parameter: no type when it is annotated, a reminder of the type otherwise (Google 3.8.3).

        Parameters
        ----------
        name : str
            The parameter, stars kept (`*args`).
        annotated : bool
            Whether it has a type annotation.

        Returns
        ----------
        Piece
            The entry and its shorter variant.
    """
    bare: str = name.lstrip("*")
    full: str = f"{name}: Describe {bare}." if annotated else f"{name}: Describe {bare} and its type."
    return Piece((full, f"{name}: Describe it."))


def _sections(unit: PythonUnit, definition: Definition, names: Sequence[str]) -> list[tuple[str, list[Piece]]]:
    """
        Google sections of an item, with their entries filled from the code.

        Parameters
        ----------
        unit : PythonUnit
            The unit.
        definition : Definition
            The item.
        names : Sequence[str]
            Sections wanted (`Args`, `Returns`, `Yields`, `Raises`, `Attributes`); a section with nothing to list is
            left out.

        Returns
        ----------
        list[tuple[str, list[Piece]]]
            (header, entries) pairs, in the order given.
    """
    found: list[tuple[str, list[Piece]]] = []
    node: PythonNode = definition.node
    for name in names:
        entries: list[Piece] = []
        if name == "Args":
            entries = [_argument_piece(parameter, annotated) for parameter, annotated in documented_parameters(unit, definition)]
        elif name == "Returns" and not _is_property(definition) and not _is_generator(node) and _returns_value(node):
            entries = [Piece(("Describe the return value.", "The return value."))]
        elif name == "Yields" and _is_generator(node):
            entries = [Piece(("Describe the yielded values.", "The yielded values."))]
        elif name == "Raises":
            entries = [Piece((f"{error}: Describe when it is raised.", f"{error}: When it is raised.")) for error in _raised_names(node)]
        elif name == "Attributes":
            entries = [Piece((f"{attribute}: Describe {attribute}.", f"{attribute}: Describe it.")) for attribute in _public_attributes(node)]
        if entries:
            found.append((name, entries))
    return found


def _fit(piece: Piece, prefix: str, suffix: str, width: int, strict: bool) -> str | None:
    """
        First variant of a piece whose line fits the width.

        Parameters
        ----------
        piece : Piece
            The variants.
        prefix : str
            Text before it on its line (indentation, opening quotes).
        suffix : str
            Text after it on its line (closing quotes).
        width : int
            Longest line.
        strict : bool
            Whether a line too long refuses the template (else the shortest variant is used).

        Returns
        ----------
        str | None
            The line, or None when none fits and the width is strict.
    """
    for variant in piece.variants:
        line: str = f"{prefix}{variant}{suffix}"
        if len(line.expandtabs()) <= width:
            return line
    return f"{prefix}{piece.variants[-1]}{suffix}" if not strict else None


def _section_lines(sections: Sequence[tuple[str, list[Piece]]], indent: str, item_indent: int, width: int, strict: bool) -> list[str] | None:
    """
        Lines of Google sections, separated by blank lines.

        Parameters
        ----------
        sections : Sequence[tuple[str, list[Piece]]]
            (header, entries) pairs.
        indent : str
            Indentation of the headers.
        item_indent : int
            Spaces between a header and its entries.
        width : int
            Longest line.
        strict : bool
            Whether a line too long refuses the template.

        Returns
        ----------
        list[str] | None
            The lines, or None when an entry cannot fit.
    """
    lines: list[str] = []
    for header, entries in sections:
        if lines:
            lines.append("")
        lines.append(f"{indent}{header}:")
        for entry in entries:
            line: str | None = _fit(entry, indent + " " * item_indent, "", width, strict)
            if line is None:
                return None
            lines.append(line)
    return lines


def _render(summary: Piece, sections: Sequence[tuple[str, list[Piece]]], indent: str, item_indent: int, width: int, strict: bool) -> list[str] | None:
    """
        Lines of a new docstring: a one-line docstring, or a summary, a blank line, the sections and the closing quotes
        on their own line (PEP 257 D200, D205, D209; Google 3.8.1).

        Parameters
        ----------
        summary : Piece
            The summary.
        sections : Sequence[tuple[str, list[Piece]]]
            (header, entries) pairs (none for a one-line docstring).
        indent : str
            Indentation of the docstring.
        item_indent : int
            Spaces between a section header and its entries.
        width : int
            Longest line.
        strict : bool
            Whether a line too long refuses the template.

        Returns
        ----------
        list[str] | None
            The lines (the first one indented too), or None when the template cannot fit.
    """
    if not sections:
        line: str | None = _fit(summary, indent + TRIPLE_DOUBLE, TRIPLE_DOUBLE, width, strict)
        return [line] if line is not None else None
    first: str | None = _fit(summary, indent + TRIPLE_DOUBLE, "", width, strict)
    body: list[str] | None = _section_lines(sections, indent, item_indent, width, strict)
    if first is None or body is None:
        return None
    return [first, "", *body, indent + TRIPLE_DOUBLE]


def _header_end(unit: PythonUnit, definition: Definition) -> PythonToken | None:
    """
        `newline` token that ends the header of a class or function, when its body starts on the next line.

        Parameters
        ----------
        unit : PythonUnit
            The unit.
        definition : Definition
            The class or function.

        Returns
        ----------
        PythonToken | None
            The token, or None when the body is on the header line (`def f(): pass`) or the header is not found.
    """
    node: PythonNode = definition.node
    if node.first is None:
        return None
    tokens: Sequence[PythonToken] = unit.tokens
    index: int = node.first.index
    while index < len(tokens) and tokens[index].text not in ("def", "class"):
        index += 1
    depth: int = 0
    while index < len(tokens):
        token: PythonToken = tokens[index]
        if token.text in ("(", "[", "{"):
            depth += 1
        elif token.text in (")", "]", "}"):
            depth -= 1
        elif token.text == ":" and depth == 0 and token.kind == "punctuator":
            break
        index += 1
    for token in tokens[index + 1:]:
        if token.kind == "newline":
            return token
        if token.kind not in INLINE_TRIVIA_KINDS:
            return None
    return None


def _body_start(unit: PythonUnit, newline: PythonToken) -> PythonToken | None:
    """
        First code token after the header of a definition.

        Parameters
        ----------
        unit : PythonUnit
            The unit.
        newline : PythonToken
            The `newline` token of the header.

        Returns
        ----------
        PythonToken | None
            The token, or None.
    """
    return next((token for token in unit.tokens[newline.index + 1:] if token.kind not in NON_CODE_KINDS), None)


class DocstringTemplate(Fixer):
    """
        Insert a docstring template where a `python:docstrings` check finds a docstring missing (aspect `present`), or
        the missing Google section or `Args:` entries (aspects `args_section`, `returns_section`, `yields_section`,
        `raises_section`, `attributes_section`). The `style` of the check chooses the template.
        (Fixer)

        Attributes
        ----------
        kind : str
            `docstring_template`.
        languages : tuple[str, ...]
            `python` only.
    """

    kind = "docstring_template"
    description = "Insert a docstring template filled from the code, with placeholders for the prose."
    languages = (LANGUAGE,)

    def propose(self, context: FixContext) -> tuple[Edit, ...]:
        """
            Edit that inserts the template for the item of the diagnostic, proven to keep the code.

            Parameters
            ----------
            context : FixContext
                File, diagnostic and check parameters.

            Returns
            ----------
            tuple[Edit, ...]
                The edit, or nothing (another aspect, a syntax error, a body on the header line, a template that cannot
                fit the line width, an `Args:` name that is not a parameter, an insertion holding a backslash, an
                `@overload` signature, a generator documenting `Returns:` that also returns a value, or a code change).
        """
        parameters: dict[str, Any] = with_defaults(context.parameters, Docstrings.parameters)
        aspect: str = str(parameters["aspect"])
        if aspect not in TEMPLATE_ASPECTS:
            return ()
        unit: Any = PythonFrontend().analyse(context.source, {})
        if not isinstance(unit, PythonUnit) or unit.errors or unit.tree is None:
            return ()
        text: str = unit.source.text
        before: str | None = code_dump(text)
        if before is None:
            return ()
        data: Mapping[str, Any] = getattr(context.diagnostic, "data", None) or {}
        misspelt: bool = aspect == "args_section" and str(data.get("detail", "")).startswith("Args: names")
        definition: Definition | None = self._target(unit, context, parameters, data)
        if definition is None:
            return ()
        layout: FileLayout = FileLayout(text, unit.tokens)
        style: str = str(parameters["style"])
        if aspect == "comment_after_def" and any(decorator in OVERLOAD_DECORATORS for decorator in definition.decorators):
            return ()
        if misspelt:
            edits: tuple[Edit, ...] = self._rename_entry(unit, layout, definition, parameters)
        elif aspect in ("present", "comment_after_def"):
            edits = self._present(unit, layout, definition, style)
        else:
            edits = self._section(unit, layout, definition, ASPECT_SECTIONS[aspect], parameters, style)
        if not edits or code_dump(_apply(text, edits)) != before:
            return ()
        return edits

    @staticmethod
    def _target(unit: PythonUnit, context: FixContext, parameters: Mapping[str, Any], data: Mapping[str, Any]) -> Definition | None:
        """
            Item of the diagnostic: the one the check reports at its place (and of its category).

            Parameters
            ----------
            unit : PythonUnit
                The unit.
            context : FixContext
                The fix context.
            parameters : Mapping[str, Any]
                Parameters of the check, defaults included.
            data : Mapping[str, Any]
                Data of the diagnostic.

            Returns
            ----------
            Definition | None
                The item, or None.
        """
        location: Any = context.diagnostic.location
        category: str = str(data.get("category", ""))
        primitive: Docstrings = Docstrings()
        for definition in definitions(unit):
            if definition.category not in parameters["scope"] or (category and CATEGORY_WORDS[definition.category] != category):
                continue
            for finding in primitive._check(unit, definition, str(parameters["aspect"]), parameters, ()):
                if finding.line == location.line and finding.column == location.column:
                    return definition
        return None

    # ------------------------------------------------------------------
    # Missing docstring
    # ------------------------------------------------------------------

    def _present(self, unit: PythonUnit, layout: FileLayout, definition: Definition, style: str) -> tuple[Edit, ...]:
        """
            Edit that writes the docstring of an item: in place of a blank docstring, at the top of a module (after
            its leading comments; two blank lines follow it when a definition comes next, PEP 8 E302), or on the line after a class or function header (the blank lines between them are
            removed, PEP 257 D201 and D202; a blank line follows a class docstring, D204).

            Parameters
            ----------
            unit : PythonUnit
                The unit.
            layout : FileLayout
                The file.
            definition : Definition
                The item.
            style : str
                The guide.

            Returns
            ----------
            tuple[Edit, ...]
                The edit, or nothing.
        """
        width: int = TEMPLATE_WIDTHS.get(style, TEMPLATE_WIDTHS["pep257"])
        strict: bool = style in STRICT_WIDTH_STYLES
        names: tuple[str, ...] = ()
        if style == "google" and definition.category in FUNCTION_SCOPES and not _is_property(definition):
            names = FUNCTION_SECTION_ORDER
        elif style == "google" and definition.category in CLASS_SCOPES:
            names = ("Attributes",)
        sections: list[tuple[str, list[Piece]]] = _sections(unit, definition, names)
        item_indent: int = Docstrings()._file_indent(unit, (2, 4)) or DEFAULT_ITEM_INDENT
        eol: str = layout.eol
        summary: Piece = _summary(unit, definition, style)
        docstring: PythonNode | None = definition.docstring
        if docstring is not None:
            if docstring.first is None or docstring.last is None:
                return ()
            indent: str = layout.indentation(docstring.line)
            lines: list[str] | None = _render(summary, sections, indent, item_indent, width, strict)
            if lines is None:
                return ()
            return (Edit(docstring.first.offset, docstring.last.end_offset, eol.join(lines)[len(indent):]),)
        if definition.category in FILE_SCOPES:
            lines = _render(summary, (), "", item_indent, width, strict)
            if lines is None:
                return ()
            code: PythonToken | None = next((token for token in unit.tokens if token.kind not in NON_CODE_KINDS), None)
            if code is not None:
                gap: str = eol * TOP_LEVEL_BLANK_LINES if code.text in DEFINITION_STARTS else ""
                return (Edit(layout.row_start(code.line), layout.row_start(code.line), lines[0] + eol + gap),)
            end: int = len(layout.text)
            lead: str = eol if layout.text and not layout.text.endswith(("\n", "\r")) else ""
            return (Edit(end, end, lead + lines[0] + eol),)
        newline: PythonToken | None = _header_end(unit, definition)
        if newline is None:
            return self._split_header(unit, layout, definition, summary, sections, item_indent, width, strict)
        body: PythonToken | None = _body_start(unit, newline)
        if body is None or body.line <= newline.line:
            return ()
        indent = layout.indentation(body.line)
        lines = _render(summary, sections, indent, item_indent, width, strict)
        if lines is None:
            return ()
        row: int = newline.line + 1
        while row < body.line and _blank(layout.line_text(row)):
            row += 1
        start: int = layout.row_start(newline.line + 1)
        trailer: str = eol if definition.category in CLASS_SCOPES else ""
        return (Edit(start, layout.row_start(row), eol.join(lines) + eol + trailer),)

    @staticmethod
    def _split_header(unit: PythonUnit, layout: FileLayout, definition: Definition, summary: Piece, sections: Sequence[tuple[str, list[Piece]]],
                      item_indent: int, width: int, strict: bool) -> tuple[Edit, ...]:
        """
            Edit that writes the docstring of a class or function whose body is on its header line (plan 28, P-51):
            the body moves to the lines after the docstring, one level (4 spaces) deeper than the header, one
            statement per line (a trailing `;` is dropped, a trailing comment stays on the last line).

            Parameters
            ----------
            unit : PythonUnit
                The unit.
            layout : FileLayout
                The file.
            definition : Definition
                The class or function.
            summary : Piece
                The summary placeholder.
            sections : Sequence[tuple[str, list[Piece]]]
                The Google sections of the template.
            item_indent : int
                Spaces between a section header and its items.
            width : int
                Longest line.
            strict : bool
                Whether a line too long refuses the template.

            Returns
            ----------
            tuple[Edit, ...]
                The edit, or nothing (a header continued over several lines, a tab in the indentation, a statement of
                the body that spans several lines, or text after it that is not a comment).
        """
        tree: ast.Module | None = parse(layout.text)
        line: int = definition.node.first.line if definition.node.first is not None else 0
        header: str = layout.indentation(line)
        if tree is None or "\t" in header:
            return ()
        node: Any = next((node for node in ast.walk(tree) if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef))
                          and node.name == definition.name and node.body and node.body[0].lineno == node.body[-1].end_lineno
                          and (node.decorator_list[0].lineno if node.decorator_list else node.lineno) == line), None)
        if node is None:
            return ()
        indent: str = header + BODY_INDENT
        lines: list[str] | None = _render(summary, sections, indent, item_indent, width, strict)
        statements: str | None = split_statements(layout, node.body, indent)
        if lines is None or statements is None:
            return ()
        start, end = node_span(layout, node.body[0])[0], node_span(layout, node.body[-1])[1]
        colon: int = layout.text.rfind(":", 0, start)
        row_end: int = layout.row_start(node.body[0].lineno) + len(layout.line_text(node.body[0].lineno))
        if colon < 0 or layout.text[colon + 1:start].strip() or node.body[0].lineno != layout.text.count("\n", 0, colon) + 1:
            return ()
        rest: str = layout.text[end:row_end]
        if rest.lstrip(" \t").startswith(";"):
            end += len(rest) - len(rest.lstrip(" \t")) + 1
            rest = layout.text[end:row_end]
        if rest.strip() and not rest.lstrip(" \t").startswith("#"):
            return ()
        eol: str = layout.eol
        trailer: str = eol if definition.category in CLASS_SCOPES else ""
        return (Edit(colon + 1, end, eol + eol.join(lines) + trailer + statements),)

    @staticmethod
    def _returns_to_yields(layout: FileLayout, definition: Definition, sections: Sequence[Section]) -> tuple[Edit, ...]:
        """
            Edit that renames the `Returns:` header of a generator to `Yields:` (PYGOOGLE-D9; plan 28, P-50), the rest
            of the docstring kept.

            Parameters
            ----------
            layout : FileLayout
                The file.
            definition : Definition
                The generator.
            sections : Sequence[Section]
                Sections of its docstring.

            Returns
            ----------
            tuple[Edit, ...]
                The edit, or nothing: a generator that also returns a value (its `Returns:` may document it), or a
                docstring the editor cannot read.
        """
        if _returns_value(definition.node):
            return ()
        returns: Section | None = next((section for section in sections if section.name == "Returns"), None)
        literal: DocstringLiteral | None = docstring_literal(layout, definition)
        if returns is None or literal is None:
            return ()

        def rename(lines: list[str]) -> list[str] | None:
            """
                Lines with the header renamed.

                Parameters
                ----------
                lines : list[str]
                    The lines.

                Returns
                ----------
                list[str] | None
                    The new lines, or None when the header is not on its line.
            """
            if returns.line >= len(lines):
                return None
            text: str = lines[returns.line]
            margin: int = len(text) - len(text.lstrip())
            if not text[margin:].startswith("Returns"):
                return None
            lines[returns.line] = text[:margin] + "Yields" + text[margin + len("Returns"):]
            return lines

        edit: Edit | None = rewrite_docstring(literal, rename)
        return (edit,) if edit is not None else ()

    # ------------------------------------------------------------------
    # Missing Google section
    # ------------------------------------------------------------------

    def _section(self, unit: PythonUnit, layout: FileLayout, definition: Definition, name: str, parameters: Mapping[str, Any],
                 style: str) -> tuple[Edit, ...]:
        """
            Edit that rewrites a docstring with a missing section (or the missing `Args:` entries) inserted, the rest
            kept byte for byte: before the next section in the Google order, else after the previous one, else after
            the last line of text. The whole docstring is replaced, so that two sections fixed in one pass conflict
            and the second one is placed on the next pass, after the first.

            Parameters
            ----------
            unit : PythonUnit
                The unit.
            layout : FileLayout
                The file.
            definition : Definition
                The item.
            name : str
                The section.
            parameters : Mapping[str, Any]
                Parameters of the check (`section_indent`).
            style : str
                The guide.

            Returns
            ----------
            tuple[Edit, ...]
                The edit, or nothing.
        """
        docstring: PythonNode | None = definition.docstring
        if docstring is None or docstring.first is None or docstring.last is None:
            return ()
        raw: str = definition.raw
        prefix: re.Match[str] | None = PREFIX_PATTERN.match(raw)
        if not raw[prefix.end() if prefix else 0:].startswith(TRIPLE_QUOTES):
            return ()
        lines: list[str] = _value_lines(definition.value)
        if len(lines) != docstring.end_line - docstring.line + 1:
            return ()
        allowed: tuple[int, ...] = tuple(parameters["section_indent"])
        sections: list[Section] = parse_sections(definition.value, allowed)
        item_indent: int = _item_indent(definition.value, allowed) or Docstrings()._file_indent(unit, allowed) or DEFAULT_ITEM_INDENT
        width: int = TEMPLATE_WIDTHS.get(style, TEMPLATE_WIDTHS["pep257"])
        strict: bool = style in STRICT_WIDTH_STYLES
        header_indent: str = layout.indentation(docstring.line + sections[0].line) if sections else layout.indentation(docstring.line)
        closing: int = docstring.last.end_offset - len(TRIPLE_DOUBLE)
        eol: str = layout.eol
        insertions: list[tuple[int, str]] = []
        existing: Section | None = next((section for section in sections if section.name == name), None)
        if name == "Yields" and any(section.name == "Returns" for section in sections):
            return self._returns_to_yields(layout, definition, sections)
        if existing is not None:
            if name != "Args":
                return ()
            insertions = self._argument_entries(unit, layout, definition, existing, lines, header_indent, item_indent, width, strict, closing)
        else:
            wanted: list[tuple[str, list[Piece]]] = _sections(unit, definition, (name,))
            block: list[str] | None = _section_lines(wanted, header_indent, item_indent, width, strict) if wanted else None
            if block is None:
                return ()
            order: tuple[str, ...] = FUNCTION_SECTION_ORDER if definition.category in FUNCTION_SCOPES else ("Attributes",)
            rank: int = order.index(name)
            following: Section | None = next((section for section in sections if section.name in order and order.index(section.name) > rank), None)
            preceding: list[Section] = [section for section in sections if section.name in order and order.index(section.name) < rank]
            if following is not None:
                row: int = docstring.line + following.line
                lead: str = eol if not _blank(lines[following.line - 1]) else ""
                insertions = [(layout.row_start(row), lead + eol.join(block) + eol + eol)]
            else:
                last: int = self._section_end(lines, preceding[-1]) if preceding else max(index for index, line in enumerate(lines) if not _blank(line))
                insertions = [(self._row_end(layout, docstring.line + last, closing), eol + eol + eol.join(block))]
        if not insertions or any("\\" in insert for _, insert in insertions):
            return ()
        start: int = docstring.first.offset
        new: str = raw
        for offset, insert in sorted(insertions, key=lambda item: item[0], reverse=True):
            if not start <= offset <= docstring.last.end_offset:
                return ()
            new = new[:offset - start] + insert + new[offset - start:]
        return (Edit(start, docstring.last.end_offset, new),)

    def _argument_entries(self, unit: PythonUnit, layout: FileLayout, definition: Definition, section: Section, lines: Sequence[str],
                          header_indent: str, item_indent: int, width: int, strict: bool, closing: int) -> list[tuple[int, str]]:
        """
            Insertions of the parameters missing from an existing `Args:` section: each one after the entry of the
            parameter before it in the signature, or before the first entry.

            Parameters
            ----------
            unit : PythonUnit
                The unit.
            layout : FileLayout
                The file.
            definition : Definition
                The function.
            section : Section
                The `Args:` section.
            lines : Sequence[str]
                Lines of the docstring value (`_value_lines`).
            header_indent : str
                Indentation of the section headers.
            item_indent : int
                Spaces between a header and its entries.
            width : int
                Longest line.
            strict : bool
                Whether a line too long refuses the template.
            closing : int
                Offset of the closing quotes.

            Returns
            ----------
            list[tuple[int, str]]
                (offset, text) insertions; empty when nothing is missing, an entry cannot fit, or the section documents
                a name that is not a parameter (a misspelt entry is renamed by its author, not doubled).
        """
        first_row: int = definition.docstring.line if definition.docstring is not None else 1
        end: int = self._section_end(lines, section)
        entries: dict[str, int] = {}
        first_entry: int | None = None
        entry_indent: int | None = None
        current: str | None = None
        for index in range(section.line + 1, end + 1):
            if _blank(lines[index]):
                continue
            if entry_indent is None:
                entry_indent = _indent(lines[index])
            if _indent(lines[index]) == entry_indent:
                match: Any = NAMED_ITEM_PATTERN.fullmatch(lines[index].strip())
                current = match.group(1).lstrip("*") if match else None
                if first_entry is None:
                    first_entry = index
            if current is not None:
                entries[current] = index
        parameters: list[tuple[str, bool]] = list(documented_parameters(unit, definition))
        if any(entry not in {name.lstrip("*") for name, _ in parameters} for entry in entries):
            return []
        indent: str = layout.indentation(first_row + first_entry) if first_entry is not None else header_indent + " " * item_indent
        before: list[str] = []
        after: dict[int, list[str]] = {}
        anchor: int | None = None
        for name, annotated in parameters:
            bare: str = name.lstrip("*")
            if bare in entries:
                anchor = entries[bare]
                continue
            line: str | None = _fit(_argument_piece(name, annotated), indent, "", width, strict)
            if line is None:
                return []
            if anchor is None and first_entry is not None:
                before.append(line)
            else:
                after.setdefault(anchor if anchor is not None else section.line, []).append(line)
        eol: str = layout.eol
        insertions: list[tuple[int, str]] = []
        if before and first_entry is not None:
            insertions.append((layout.row_start(first_row + first_entry), eol.join(before) + eol))
        for index, added in after.items():
            insertions.append((self._row_end(layout, first_row + index, closing), eol + eol.join(added)))
        return insertions

    def _rename_entry(self, unit: PythonUnit, layout: FileLayout, definition: Definition, parameters: Mapping[str, Any]) -> tuple[Edit, ...]:
        """
            Edit that renames a misspelt `Args:` entry (plan 28, P-49): when the section documents exactly one name that
            is not a parameter, exactly one parameter is missing from it, and the two names are close (at most
            `MAX_ENTRY_DISTANCE` edits), the entry takes the name of the parameter; its stars and description stay.

            Parameters
            ----------
            unit : PythonUnit
                The unit.
            layout : FileLayout
                The file.
            definition : Definition
                The function.
            parameters : Mapping[str, Any]
                Parameters of the check (`section_indent`).

            Returns
            ----------
            tuple[Edit, ...]
                The edit, or nothing (several unknown or missing names, names too far apart, or a docstring whose lines
                cannot be matched with the file).
        """
        docstring: PythonNode | None = definition.docstring
        if docstring is None or docstring.first is None or docstring.last is None:
            return ()
        lines: list[str] = _value_lines(definition.value)
        if len(lines) != docstring.end_line - docstring.line + 1:
            return ()
        section: Section | None = next((item for item in parse_sections(definition.value, tuple(parameters["section_indent"])) if item.name == "Args"),
                                       None)
        if section is None:
            return ()
        entries: dict[str, int] = {}
        entry_indent: int | None = None
        for index in range(section.line + 1, self._section_end(lines, section) + 1):
            if _blank(lines[index]):
                continue
            if entry_indent is None:
                entry_indent = _indent(lines[index])
            if _indent(lines[index]) == entry_indent:
                match: Any = NAMED_ITEM_PATTERN.fullmatch(lines[index].strip())
                if match is not None:
                    entries.setdefault(match.group(1).lstrip("*"), index)
        known: list[str] = [name.lstrip("*") for name, _ in documented_parameters(unit, definition)]
        unknown: list[str] = [name for name in entries if name not in known]
        missing: list[str] = [name for name in known if name not in entries]
        if len(unknown) != 1 or len(missing) != 1 or edit_distance(unknown[0], missing[0]) > MAX_ENTRY_DISTANCE:
            return ()
        old, new = unknown[0], missing[0]
        if edit_distance(old, new) >= min(len(old), len(new)):
            return ()
        row: int = docstring.line + entries[old]
        line: str = layout.line_text(row)
        stripped: str = line.lstrip()
        offset: int = layout.row_start(row) + len(line) - len(stripped) + len(stripped) - len(stripped.lstrip("*"))
        end: int = offset + len(old)
        if layout.text[offset:end] != old or (end < len(layout.text) and (layout.text[end].isalnum() or layout.text[end] == "_")):
            return ()
        if not docstring.first.offset < offset < docstring.last.end_offset:
            return ()
        return (Edit(offset, end, new),)

    @staticmethod
    def _section_end(lines: Sequence[str], section: Section) -> int:
        """
            Index of the last non-blank line of a section.

            Parameters
            ----------
            lines : Sequence[str]
                Lines of the docstring value (`_value_lines`).
            section : Section
                The section.

            Returns
            ----------
            int
                The index (the header when the section is empty).
        """
        header: int = _indent(lines[section.line])
        end: int = section.line + 1
        last: int = section.line
        while end < len(lines) and (_blank(lines[end]) or _indent(lines[end]) > header):
            if not _blank(lines[end]):
                last = end
            end += 1
        return last

    @staticmethod
    def _row_end(layout: FileLayout, row: int, closing: int) -> int:
        """
            Offset at the end of the text of a docstring line, before its line break or the closing quotes.

            Parameters
            ----------
            layout : FileLayout
                The file.
            row : int
                1-based line.
            closing : int
                Offset of the closing quotes.

            Returns
            ----------
            int
                The offset.
        """
        return min(layout.row_start(row) + len(layout.line_text(row)), closing)


def edit_distance(first: str, second: str) -> int:
    """
        Edit distance of two names: insertions, deletions, substitutions and swaps of two neighbouring characters
        (optimal string alignment), as a misspelt name usually differs.

        Parameters
        ----------
        first : str
            One name.
        second : str
            The other.

        Returns
        ----------
        int
            The number of edits.
    """
    rows: list[list[int]] = [[column if row == 0 else row if column == 0 else 0 for column in range(len(second) + 1)] for row in range(len(first) + 1)]
    for row in range(1, len(first) + 1):
        for column in range(1, len(second) + 1):
            cost: int = 0 if first[row - 1] == second[column - 1] else 1
            rows[row][column] = min(rows[row - 1][column] + 1, rows[row][column - 1] + 1, rows[row - 1][column - 1] + cost)
            if row > 1 and column > 1 and first[row - 1] == second[column - 2] and first[row - 2] == second[column - 1]:
                rows[row][column] = min(rows[row][column], rows[row - 2][column - 2] + 1)
    return rows[len(first)][len(second)]


# ---------------------------------------------------------------------------
# Docstring editor (plan 28, PY8)
# ---------------------------------------------------------------------------

# A transform of the lines of a docstring: the new lines, or None when the docstring is left alone.
LineTransform = Callable[[list[str]], list[str] | None]

# Endings of a summary that `docstring_summary_period` leaves alone: a summary that introduces something (`:`, `,`,
# `;`), a question or an exclamation (Google accepts them), a period already there, and an escaped line break.
PERIOD_SKIP_ENDINGS: tuple[str, ...] = (":", ",", ";", "?", "!", ".", "\\")

# Start of a doctest line, never ended with a period.
DOCTEST_PROMPT: str = ">>>"

# First word of a summary, letters only, not followed by a letter, digit, underscore, quote or hyphen.
FIRST_WORD_PATTERN: re.Pattern[str] = re.compile(r"([A-Za-z]+)(?![\w'-])")

# Decorator endings of property accessors, whose summaries are not judged on the mood.
ACCESSOR_SUFFIXES: tuple[str, ...] = (".setter", ".getter", ".deleter")

# Prefix of test functions, whose summaries are not rewritten (PEP 257 checks skip them).
TEST_PREFIX: str = "test"

# Detail of a Google `summary_line` finding that `docstring_summary_period` fixes (the length part is not fixable).
SUMMARY_ENDING_DETAIL: str = "the summary line does not end"


@dataclass(frozen=True, slots=True)
class DocstringLiteral:
    """
        One docstring as written (plan 28, PY8): its place, prefix and quotes, its raw lines and its value lines.
        (dataclass)

        Attributes
        ----------
        start : int
            Offset of the prefix (or of the opening quotes).
        end : int
            Offset just after the closing quotes.
        prefix : str
            String prefix letters (`r`, `u`), "" without.
        quotes : str
            Opening and closing quotes (`\"\"\"`, `'''`, `"` or `'`).
        lines : tuple[str, ...]
            Source text between the quotes, split on the line break of the file.
        values : tuple[str, ...]
            Value of the docstring, split on `\\n`: as many lines as `lines`.
        eol : str
            Line break inside the docstring.
        indent : str
            Indentation of the line of the opening quotes.
        alone : bool
            Whether the opening quotes start their line (nothing but indentation before them).
        column : int
            Width of the text before the opening quotes on their line, tabs expanded.
    """

    start: int
    end: int
    prefix: str
    quotes: str
    lines: tuple[str, ...]
    values: tuple[str, ...]
    eol: str
    indent: str
    alone: bool
    column: int


def _literal_value(raw: str) -> str | None:
    """
        Value of a string literal written alone.

        Parameters
        ----------
        raw : str
            The literal, prefix and quotes included.

        Returns
        ----------
        str | None
            The value, or None when it is not one `str` literal.
    """
    try:
        tree: Any = quiet_parse(raw, mode="eval")
    except (SyntaxError, ValueError, RecursionError, MemoryError):
        return None
    body: Any = tree.body
    return body.value if isinstance(body, ast.Constant) and isinstance(body.value, str) else None


def docstring_literal(layout: FileLayout, definition: Definition) -> DocstringLiteral | None:
    """
        The docstring of an item as written, for the docstring editor.

        Parameters
        ----------
        layout : FileLayout
            The file.
        definition : Definition
            The item.

        Returns
        ----------
        DocstringLiteral | None
            The docstring, or None: no docstring, several strings concatenated, line breaks that are not those of the
            file, or a value whose lines are not the lines of the source (an escaped line break, a `\\n` escape).
    """
    docstring: PythonNode | None = definition.docstring
    if docstring is None or docstring.first is None or docstring.last is None or docstring.first.index != docstring.last.index:
        return None
    start: int = docstring.first.offset
    end: int = docstring.last.end_offset
    raw: str = layout.text[start:end]
    match: re.Match[str] | None = PREFIX_PATTERN.match(raw)
    prefix: str = match.group(0) if match else ""
    rest: str = raw[len(prefix):]
    quotes: str = next((quotes for quotes in ('"""', "'''", '"', "'") if rest.startswith(quotes)), "")
    if not quotes or len(rest) < 2 * len(quotes) or not rest.endswith(quotes):
        return None
    body: str = rest[len(quotes):len(rest) - len(quotes)]
    eol: str = "\r\n" if "\r" in body else "\n"
    if "\r" in body and not body.count("\r") == body.count("\r\n") == body.count("\n"):
        return None
    value: str | None = _literal_value(raw)
    if value is None:
        return None
    lines: list[str] = body.split(eol)
    values: list[str] = value.split("\n")
    if len(lines) != len(values):
        return None
    before: str = layout.text[layout.row_start(docstring.line):start]
    return DocstringLiteral(start, end, prefix, quotes, tuple(lines), tuple(values), eol, layout.indentation(docstring.line),
                            not before.strip(), len(before.expandtabs()))


def rewrite_docstring(literal: DocstringLiteral, transform: LineTransform) -> Edit | None:
    """
        Edit that rewrites the lines of a docstring with a transform. The transform runs on the source lines and on
        the value lines: the new literal must have the transformed value, so an escape that the transform would
        change, or a quote that would close the literal, refuses the edit.

        Parameters
        ----------
        literal : DocstringLiteral
            The docstring.
        transform : LineTransform
            The change, applied to a copy of the lines.

        Returns
        ----------
        Edit | None
            The edit of the whole literal, or None (left alone, nothing changed, or another value).
    """
    lines: list[str] | None = transform(list(literal.lines))
    values: list[str] | None = transform(list(literal.values))
    if lines is None or values is None or tuple(lines) == literal.lines:
        return None
    raw: str = f"{literal.prefix}{literal.quotes}{literal.eol.join(lines)}{literal.quotes}"
    if _literal_value(raw) != "\n".join(values):
        return None
    return Edit(literal.start, literal.end, raw)


def _first_text(lines: Sequence[str]) -> int | None:
    """
        Index of the first line of a docstring that holds text.

        Parameters
        ----------
        lines : Sequence[str]
            The lines.

        Returns
        ----------
        int | None
            The index, or None for an empty docstring.
    """
    return next((index for index, line in enumerate(lines) if not _blank(line)), None)


def _accessor_or_test(definition: Definition) -> bool:
    """
        Whether a function is a property accessor or a test, whose summary mood is not rewritten.

        Parameters
        ----------
        definition : Definition
            The function.

        Returns
        ----------
        bool
            True for a property, a setter, getter or deleter, or a `test` function.
    """
    if definition.name.startswith(TEST_PREFIX):
        return True
    return any(decorator in PROPERTY_DECORATORS or decorator.endswith(ACCESSOR_SUFFIXES) for decorator in definition.decorators)


class DocstringEdit(Fixer):
    """
        Base of the fixers that rewrite one docstring with the docstring editor: they find the item of the diagnostic,
        build a transform of its lines, and prove the edit with `code_dump` (only docstrings changed).
        (Fixer)

        Attributes
        ----------
        languages : tuple[str, ...]
            `python` only.
        proofs : tuple[str, ...]
            `code_dump`.
        aspects : tuple[str, ...]
            Aspects of `python:docstrings` the fixer handles.
    """

    languages = (LANGUAGE,)
    proofs = (CODE_DUMP_PROOF,)
    aspects: tuple[str, ...] = ()

    def propose(self, context: FixContext) -> tuple[Edit, ...]:
        """
            Edit that rewrites the docstring of the item of the diagnostic.

            Parameters
            ----------
            context : FixContext
                File, diagnostic and check parameters.

            Returns
            ----------
            tuple[Edit, ...]
                The edit, or nothing (another aspect, a syntax error, an item not found, a docstring the editor cannot
                read, or a case the fixer skips).
        """
        parameters: dict[str, Any] = with_defaults(context.parameters, Docstrings.parameters)
        if str(parameters["aspect"]) not in self.aspects:
            return ()
        unit: Any = PythonFrontend().analyse(context.source, {})
        if not isinstance(unit, PythonUnit) or unit.errors or unit.tree is None:
            return ()
        data: Mapping[str, Any] = getattr(context.diagnostic, "data", None) or {}
        definition: Definition | None = _located(unit, context, parameters)
        if definition is None:
            return ()
        layout: FileLayout = FileLayout(unit.source.text, unit.tokens)
        literal: DocstringLiteral | None = docstring_literal(layout, definition)
        if literal is None:
            return ()
        transform: LineTransform | None = self.transform(definition, literal, parameters, data)
        if transform is None:
            return ()
        edit: Edit | None = rewrite_docstring(literal, transform)
        return (edit,) if edit is not None else ()

    def proof(self, context: FixContext, after: str) -> bool:
        """
            `code_dump` proof (plan 28, C2 and PY1): the syntax tree without docstrings is unchanged.

            Parameters
            ----------
            context : FixContext
                File before the fix.
            after : str
                Text of the file with the fix applied.

            Returns
            ----------
            bool
                True when only docstrings changed.
        """
        return same_code(context.source.text, after)

    def transform(self, definition: Definition, literal: DocstringLiteral, parameters: Mapping[str, Any],
                  data: Mapping[str, Any]) -> LineTransform | None:
        """
            Change of the lines of the docstring.

            Parameters
            ----------
            definition : Definition
                The item.
            literal : DocstringLiteral
                Its docstring.
            parameters : Mapping[str, Any]
                Parameters of the check, defaults included.
            data : Mapping[str, Any]
                Data of the diagnostic.

            Returns
            ----------
            LineTransform | None
                The transform, or None when the case is skipped.
        """
        return None


def _located(unit: PythonUnit, context: FixContext, parameters: Mapping[str, Any]) -> Definition | None:
    """
        Item of a diagnostic: the one whose finding of the check is at the place of the diagnostic.

        Parameters
        ----------
        unit : PythonUnit
            The unit.
        context : FixContext
            The fix context.
        parameters : Mapping[str, Any]
            Parameters of the check, defaults included.

        Returns
        ----------
        Definition | None
            The item, or None.
    """
    location: Any = context.diagnostic.location
    aspect: str = str(parameters["aspect"])
    primitive: Docstrings = Docstrings()
    items: tuple[Definition, ...] = tuple(definition for definition in definitions(unit) if definition.category in parameters["scope"])
    if aspect == "mood_consistency":
        findings: list[Any] = list(primitive._mood_consistency(unit, parameters))
    else:
        findings = [finding for definition in items for finding in primitive._check(unit, definition, aspect, parameters, ())]
    keys: set[int] = {finding.node_key for finding in findings if finding.line == location.line and finding.column == location.column}
    return next((definition for definition in items if id(definition.node) in keys), None)


class DocstringSummaryPeriod(DocstringEdit):
    """
        End the summary line of a docstring with a period (PYPEP257-D400, PYGOOGLE-D2 `summary`).
        (DocstringEdit)

        Attributes
        ----------
        kind : str
            `docstring_summary_period`.
    """

    kind = "docstring_summary_period"
    description = "End the summary line of the docstring with a period."
    aspects = ("summary_period", "summary_line")

    def transform(self, definition: Definition, literal: DocstringLiteral, parameters: Mapping[str, Any],
                  data: Mapping[str, Any]) -> LineTransform | None:
        """
            Append `.` to the summary line, in place of its trailing spaces.

            Parameters
            ----------
            definition : Definition
                The item.
            literal : DocstringLiteral
                Its docstring.
            parameters : Mapping[str, Any]
                `aspect`.
            data : Mapping[str, Any]
                `detail` (a Google summary too long is not fixed).

            Returns
            ----------
            LineTransform | None
                The transform, or None for the length part of `summary_line`.
        """
        if parameters["aspect"] == "summary_line" and not str(data.get("detail", "")).startswith(SUMMARY_ENDING_DETAIL):
            return None

        def period(lines: list[str]) -> list[str] | None:
            """
                Lines with a period after the summary, or None: a summary that continues on the next line, ends with
                a colon, a comma, a semicolon, a question or exclamation mark or a backslash, or is a doctest.

                Parameters
                ----------
                lines : list[str]
                    The lines.

                Returns
                ----------
                list[str] | None
                    The new lines.
            """
            index: int | None = _first_text(lines)
            if index is None or (index + 1 < len(lines) and not _blank(lines[index + 1])):
                return None
            text: str = lines[index].rstrip()
            if text.endswith(PERIOD_SKIP_ENDINGS) or text.lstrip().startswith(DOCTEST_PROMPT):
                return None
            lines[index] = text + "."
            return lines

        return period


class DocstringSummaryMood(DocstringEdit):
    """
        Rewrite the first word of a summary in the mood the check expects: the imperative (PYPEP257-D401, `Returns`
        to `Return`), or the mood of the file (PYGOOGLE-D12, `Fetch` to `Fetches` in a descriptive file). Only the
        verbs of the list of `mood_of` are rewritten; the capital is kept; properties and tests are skipped.
        (DocstringEdit)

        Attributes
        ----------
        kind : str
            `docstring_summary_mood`.
    """

    kind = "docstring_summary_mood"
    description = "Rewrite the first verb of the summary in the expected mood."
    aspects = ("summary_mood", "mood_consistency")

    def transform(self, definition: Definition, literal: DocstringLiteral, parameters: Mapping[str, Any],
                  data: Mapping[str, Any]) -> LineTransform | None:
        """
            Replace the first word of the summary with the verb in the other mood.

            Parameters
            ----------
            definition : Definition
                The function.
            literal : DocstringLiteral
                Its docstring.
            parameters : Mapping[str, Any]
                `aspect`.
            data : Mapping[str, Any]
                `expected` (the verb the check asks for, compared with the computed one).

            Returns
            ----------
            LineTransform | None
                The transform, or None: a property, an accessor, a test, a word in capitals, a verb out of the list,
                or a verb other than the one the check expects.
        """
        if definition.category not in FUNCTION_SCOPES or _accessor_or_test(definition):
            return None
        index: int | None = _first_text(literal.values)
        if index is None:
            return None
        match: re.Match[str] | None = FIRST_WORD_PATTERN.match(literal.values[index].lstrip())
        if match is None:
            return None
        word: str = match.group(1)
        mood, base = mood_of(word)
        if mood is None or (len(word) > 1 and word.isupper()):
            return None
        if mood == MOOD_IMPERATIVE:
            if parameters["aspect"] != "mood_consistency":
                return None
            replacement: str = third_person(base)
            if _verb_base(replacement) != base:
                return None
        else:
            replacement = base
        expected: str = str(data.get("expected", ""))
        if expected and expected.lower() != replacement:
            return None
        replacement = replacement.capitalize() if word[0].isupper() else replacement

        def mood(lines: list[str]) -> list[str] | None:
            """
                Lines with the first word of the summary replaced, or None when the summary does not start with it.

                Parameters
                ----------
                lines : list[str]
                    The lines.

                Returns
                ----------
                list[str] | None
                    The new lines.
            """
            first: int | None = _first_text(lines)
            if first is None:
                return None
            stripped: str = lines[first].lstrip()
            found: re.Match[str] | None = FIRST_WORD_PATTERN.match(stripped)
            if found is None or found.group(1) != word:
                return None
            lines[first] = lines[first][:len(lines[first]) - len(stripped)] + replacement + stripped[len(word):]
            return lines

        return mood


class DocstringSummaryBlank(DocstringEdit):
    """
        Separate the summary line from the description with one blank line (PYPEP257-D205, PYGOOGLE-D3): insert it,
        or remove the extra blank lines for `pep257`.
        (DocstringEdit)

        Attributes
        ----------
        kind : str
            `docstring_summary_blank`.
    """

    kind = "docstring_summary_blank"
    description = "Leave one blank line between the summary line and the description."
    aspects = ("summary_blank",)

    def transform(self, definition: Definition, literal: DocstringLiteral, parameters: Mapping[str, Any],
                  data: Mapping[str, Any]) -> LineTransform | None:
        """
            Insert one empty line after the summary, or drop the blank lines after the first one (`pep257`).

            Parameters
            ----------
            definition : Definition
                The item.
            literal : DocstringLiteral
                Its docstring.
            parameters : Mapping[str, Any]
                `style`.
            data : Mapping[str, Any]
                Unused.

            Returns
            ----------
            LineTransform | None
                The transform.
        """
        keep_extra: bool = parameters["style"] == "google"

        def blank(lines: list[str]) -> list[str] | None:
            """
                Lines with one blank line after the summary, or None: a summary line that does not end with a
                period, a question or an exclamation mark (it wraps over the next line), or no description.

                Parameters
                ----------
                lines : list[str]
                    The lines.

                Returns
                ----------
                list[str] | None
                    The new lines.
            """
            index: int | None = _first_text(lines)
            if index is None or not lines[index].rstrip().endswith(SUMMARY_ENDINGS):
                return None
            following: int = index + 1
            while following < len(lines) and _blank(lines[following]):
                following += 1
            if following >= len(lines):
                return None
            count: int = following - index - 1
            if count == 0:
                return [*lines[:index + 1], "", *lines[index + 1:]]
            if count > 1 and not keep_extra:
                return [*lines[:index + 2], *lines[following:]]
            return None

        return blank


class DocstringOneLine(DocstringEdit):
    """
        Join a one-line docstring written over several lines into `\"\"\"Text.\"\"\"` (PYPEP257-D200, PYPEP8-P804),
        when the joined line fits the width of the guide (72 columns for `pep8` and `pep257`, 80 for `google`).
        (DocstringEdit)

        Attributes
        ----------
        kind : str
            `docstring_one_line`.
    """

    kind = "docstring_one_line"
    description = "Join the one-line docstring and its quotes on one line."
    aspects = ("one_line",)

    def transform(self, definition: Definition, literal: DocstringLiteral, parameters: Mapping[str, Any],
                  data: Mapping[str, Any]) -> LineTransform | None:
        """
            Keep only the text of the docstring, stripped, on the line of the opening quotes.

            Parameters
            ----------
            definition : Definition
                The item.
            literal : DocstringLiteral
                Its docstring.
            parameters : Mapping[str, Any]
                `style` (the width).
            data : Mapping[str, Any]
                Unused.

            Returns
            ----------
            LineTransform | None
                The transform, or None: a text ending with a quote or a backslash, or a joined line too long.
        """
        texts: list[str] = [line.strip() for line in literal.lines if not _blank(line)]
        if len(texts) != 1 or texts[0].endswith((literal.quotes[0], "\\")):
            return None
        width: int = TEMPLATE_WIDTHS.get(str(parameters["style"]), TEMPLATE_WIDTHS["pep257"])
        if literal.column + len(literal.prefix) + 2 * len(literal.quotes) + len(texts[0]) > width:
            return None

        def join(lines: list[str]) -> list[str] | None:
            """
                The single text line, stripped.

                Parameters
                ----------
                lines : list[str]
                    The lines.

                Returns
                ----------
                list[str] | None
                    One line, or None when the lines hold more than one text.
            """
            found: list[str] = [line.strip() for line in lines if not _blank(line)]
            return found if len(found) == 1 else None

        return join


class DocstringClosingQuotes(DocstringEdit):
    """
        Move the closing quotes of a multi-line docstring onto their own line, at the indentation of the opening
        quotes, and drop the trailing spaces of the last line (PYPEP257-D209, PYPEP8-P803).
        (DocstringEdit)

        Attributes
        ----------
        kind : str
            `docstring_closing_quotes`.
    """

    kind = "docstring_closing_quotes"
    description = "Move the closing quotes of the docstring onto their own line."
    aspects = ("closing_quotes",)

    def transform(self, definition: Definition, literal: DocstringLiteral, parameters: Mapping[str, Any],
                  data: Mapping[str, Any]) -> LineTransform | None:
        """
            End the last line of text and add a line holding the indentation, before the closing quotes.

            Parameters
            ----------
            definition : Definition
                The item.
            literal : DocstringLiteral
                Its docstring.
            parameters : Mapping[str, Any]
                Unused.
            data : Mapping[str, Any]
                Unused.

            Returns
            ----------
            LineTransform | None
                The transform, or None: the opening quotes do not start their line (`def f(): \"\"\"...`).
        """
        if not literal.alone:
            return None
        indent: str = literal.indent

        def closing(lines: list[str]) -> list[str] | None:
            """
                Lines with an indentation line after the last one, or None: a last line that is blank (the quotes are
                already alone) or ends with a backslash.

                Parameters
                ----------
                lines : list[str]
                    The lines.

                Returns
                ----------
                list[str] | None
                    The new lines.
            """
            if len(lines) < 2 or _blank(lines[-1]) or lines[-1].rstrip().endswith("\\"):
                return None
            return [*lines[:-1], lines[-1].rstrip(), indent]

        return closing


def _shifted(line: str, delta: int) -> str | None:
    """
        A line with its indentation made wider (delta > 0) or narrower (delta < 0).

        Parameters
        ----------
        line : str
            The line.
        delta : int
            Spaces to add, or to remove when negative.

        Returns
        ----------
        str | None
            The line, or None when its indentation holds a tab or is too narrow to remove the spaces.
    """
    margin: str = line[:len(line) - len(line.lstrip())]
    if "\t" in margin or len(margin) + delta < 0:
        return None
    return " " * (len(margin) + delta) + line.lstrip()


class DocstringReindent(DocstringEdit):
    """
        Indent the lines of a docstring like its opening quotes (PYPEP257-D207 under-indented, D208 over-indented;
        plan 28, P-18): every line after the first is moved by the same number of spaces, so that the least indented
        one is at the indentation of the quotes and the relative indentation of lists and code blocks (doctests
        included) is kept; a line that holds only the closing quotes gets the indentation of the quotes. A docstring
        whose quotes do not start their line, with a tab in its indentation, a line continued with a backslash, or
        whose last line of text would stay deeper than the quotes, is left alone.
        (DocstringEdit)

        Attributes
        ----------
        kind : str
            `docstring_reindent`.
    """

    kind = "docstring_reindent"
    description = "Indent the docstring like its opening quotes."
    aspects = ("indentation",)

    def transform(self, definition: Definition, literal: DocstringLiteral, parameters: Mapping[str, Any],
                  data: Mapping[str, Any]) -> LineTransform | None:
        """
            Move the lines after the first one by the same number of spaces.

            Parameters
            ----------
            definition : Definition
                The item.
            literal : DocstringLiteral
                Its docstring.
            parameters : Mapping[str, Any]
                Unused.
            data : Mapping[str, Any]
                Unused.

            Returns
            ----------
            LineTransform | None
                The transform, or None: quotes after code, a tab in the indentation of the quotes, a one-line docstring
                or a line ending with a backslash.
        """
        width: int = len(literal.indent)
        if (not literal.alone or literal.indent != " " * width or len(literal.lines) < 2
                or any(line.rstrip().endswith("\\") for line in literal.lines[:-1])):
            return None

        def reindent(lines: list[str]) -> list[str] | None:
            """
                Lines moved so that the least indented one is at the indentation of the quotes.

                Parameters
                ----------
                lines : list[str]
                    The lines.

                Returns
                ----------
                list[str] | None
                    The new lines, or None (no text after the first line, a tab, or a last line of text that stays
                    deeper than the quotes).
            """
            texts: list[int] = [index for index in range(1, len(lines)) if not _blank(lines[index])]
            if not texts:
                return None
            delta: int = width - min(_indent(lines[index]) for index in texts)
            new: list[str] = list(lines)
            for index in texts:
                line: str | None = _shifted(lines[index], delta)
                if line is None:
                    return None
                new[index] = line
            if _blank(lines[-1]):
                new[-1] = " " * width
            elif _indent(new[-1]) > width:
                return None
            return new

        return reindent


# The detail of a `section_format` finding that `docstring_section_indent` fixes: the section and the indent found.
SECTION_INDENT_DETAIL: re.Pattern[str] = re.compile(r"'(\w+):' content is indented (\d+) spaces under its header")


class DocstringSectionIndent(DocstringEdit):
    """
        Indent the content of a Google section by the item indent of the file (PYGOOGLE-D11 "indented N spaces under
        its header"; plan 28, P-19): the lines of the section move by the same number of spaces, continuation lines
        with their item, and the other misindented sections of the docstring move with it (plan 31, FIXQ-02). The indent is the one the file uses (`section_indent`), else 4 when it is allowed, else the
        first allowed one. The other problems of the check (a header not alone on its line, a section without content,
        an item not written `name: description`) and a section with a line less indented than its first item are left
        alone.
        (DocstringEdit)

        Attributes
        ----------
        kind : str
            `docstring_section_indent`.
    """

    kind = "docstring_section_indent"
    description = "Indent the section content by the item indent of the file."
    aspects = ("section_format",)

    def transform(self, definition: Definition, literal: DocstringLiteral, parameters: Mapping[str, Any],
                  data: Mapping[str, Any]) -> LineTransform | None:
        """
            Move the content of the section of the diagnostic.

            Parameters
            ----------
            definition : Definition
                The item.
            literal : DocstringLiteral
                Its docstring.
            parameters : Mapping[str, Any]
                `section_indent`, and `file_indent` (the item indent of the file, set by `propose`).
            data : Mapping[str, Any]
                `detail`.

            Returns
            ----------
            LineTransform | None
                The transform, or None for another problem.
        """
        match: re.Match[str] | None = SECTION_INDENT_DETAIL.match(str(data.get("detail", "")))
        if match is None:
            return None
        allowed: tuple[int, ...] = tuple(parameters["section_indent"])
        target: Any = parameters.get(FILE_INDENT_KEY)
        if not isinstance(target, int):
            target = DEFAULT_ITEM_INDENT if DEFAULT_ITEM_INDENT in allowed else (allowed[0] if allowed else None)
        name: str = match.group(1)
        expected: tuple[int, ...] = (target,) if isinstance(target, int) else allowed
        if not isinstance(target, int):
            return None
        moves: list[tuple[Section, int]] = []
        for section in parse_sections(definition.value, expected):
            for _, problem in section.problems:
                found_match: re.Match[str] | None = SECTION_INDENT_DETAIL.search(problem)
                if found_match is not None and found_match.group(1) == section.name:
                    moves.append((section, int(found_match.group(2))))
                    break
        if not any(section.name == name for section, _ in moves):
            return None
        column: int = target

        def indent(lines: list[str]) -> list[str] | None:
            """
                Lines with the content of every misindented section moved to the item indent (each section by its own
                difference, so that the fix of one section of a docstring fixes the others too instead of one per
                pass: plan 31, FIXQ-02).

                Parameters
                ----------
                lines : list[str]
                    The lines.

                Returns
                ----------
                list[str] | None
                    The new lines, or None (a line less indented than the first item of a section, or a tab).
            """
            new: list[str] = list(lines)
            for section, found in moves:
                if section.line >= len(lines):
                    return None
                header: int = _indent(lines[section.line])
                delta: int = column - found
                first: int | None = None
                for index in range(section.line + 1, len(lines)):
                    if _blank(lines[index]):
                        continue
                    if _indent(lines[index]) <= header:
                        break
                    if first is None:
                        first = _indent(lines[index])
                        if first - header != found:
                            return None
                    if _indent(lines[index]) < first:
                        return None
                    line: str | None = _shifted(lines[index], delta)
                    if line is None:
                        return None
                    new[index] = line
                if first is None:
                    return None
            return new

        return indent

    def propose(self, context: FixContext) -> tuple[Edit, ...]:
        """
            Edit that moves the section content of the diagnostic, with the item indent of the file.

            Parameters
            ----------
            context : FixContext
                File, diagnostic and check parameters.

            Returns
            ----------
            tuple[Edit, ...]
                The edit, or nothing.
        """
        parameters: dict[str, Any] = with_defaults(context.parameters, Docstrings.parameters)
        if str(parameters["aspect"]) not in self.aspects:
            return ()
        unit: Any = PythonFrontend().analyse(context.source, {})
        if not isinstance(unit, PythonUnit) or unit.errors or unit.tree is None:
            return ()
        reference: int | None = Docstrings()._file_indent(unit, tuple(parameters["section_indent"]))
        if reference is None:
            return super().propose(context)
        return super().propose(replace(context, parameters=MappingProxyType({**context.parameters, FILE_INDENT_KEY: reference})))


# Docstring fixers of the addon, registered by `jccs_python.fixers.FIXERS`.
DOCSTRING_FIXERS: tuple[Fixer, ...] = (DocstringTemplate(), DocstringSummaryPeriod(), DocstringSummaryMood(), DocstringSummaryBlank(),
                                       DocstringOneLine(), DocstringClosingQuotes(), DocstringReindent(), DocstringSectionIndent())
