"""
    Structure fixers (plan 28, TS6): the item mover moves a top-level item of a file, with the comments attached to it
    (own-line comments right above it, with no blank line between), to another place of the file and repairs the
    blank lines around both places. `move_items` (T-46) uses it for the order of the sections of a file (TSGOOGLE-S1:
    licence, `@fileoverview`, imports, code) and for types first (TSCORE-T2). The fixer is unsafe: it proves its edits
    with `reorder_proof` (the same items, code in the same order, imports in the same order among themselves).
"""
from typing import Any

from jccs_api.fixers import Edit, FixContext, Fixer
from jccs_typescript.constants import LANGUAGES
from jccs_typescript.fixers.proofs import fixed_unit, reorder_proof
from jccs_typescript.lexer import TsToken
from jccs_typescript.nodes import TsNode
from jccs_typescript.primitives.layout import FILEOVERVIEW_TAG, LICENSE_TAG
from jccs_typescript.unit import TypeScriptUnit, analyse_source


__all__ = ["FIXERS", "MoveItems", "item_block", "move_edits"]


# Node kinds of comments placed in the tree as top-level items.
COMMENT_KINDS: frozenset[str] = frozenset({"comment", "jsdoc"})

# Rank of each section of TSGOOGLE-S1 (`typescript:file_structure`), in the order of the Google guide.
SECTION_RANKS: dict[str, int] = {"license": 0, "fileoverview": 1, "imports": 2, "code": 3}

# Declaration kinds TSCORE-T2 (`typescript:declaration_order`) moves above the code: they are erased at run time.
TYPE_KINDS: frozenset[str] = frozenset({"interface_declaration", "type_alias"})

# Statement kinds that do not count as code for TSCORE-T2 (imports, re-exports, directives, empty statements).
NEUTRAL_KINDS: frozenset[str] = frozenset({"import_declaration", "import_equals", "empty_statement", "triple_slash_directive", "directive"})


def _line_start(text: str, offset: int) -> int:
    """
        Offset of the start of the line holding an offset.

        Parameters
        ----------
        text : str
            The text.
        offset : int
            0-based offset.

        Returns
        ----------
        int
            The offset.
    """
    return max(text.rfind("\n", 0, offset), text.rfind("\r", 0, offset)) + 1


def _next_line(text: str, offset: int) -> int:
    """
        Offset of the start of the line after the one holding an offset (the end of the text on the last line).

        Parameters
        ----------
        text : str
            The text.
        offset : int
            0-based offset.

        Returns
        ----------
        int
            The offset.
    """
    while offset < len(text) and text[offset] not in "\r\n":
        offset += 1
    if text.startswith("\r\n", offset):
        return offset + 2
    return offset + 1 if offset < len(text) else offset


def _blank_before(text: str, offset: int) -> bool:
    """
        Whether the line before the line starting at an offset is blank.

        Parameters
        ----------
        text : str
            The text.
        offset : int
            Start of a line.

        Returns
        ----------
        bool
            True when it is (False on the first line).
    """
    if offset == 0:
        return False
    previous: int = _line_start(text, offset - 1)
    return not text[previous:offset].strip()


def _section(item: TsNode, index: int) -> str:
    """
        Section of a top-level item for TSGOOGLE-S1: `license`, `fileoverview`, `imports`, `code`, or "" for another
        comment or a directive.

        Parameters
        ----------
        item : TsNode
            A child of the `file` node.
        index : int
            Its position among the children.

        Returns
        ----------
        str
            The section.
    """
    if item.kind in COMMENT_KINDS:
        text: str = item.first.text if item.first is not None else ""
        if LICENSE_TAG.search(text) or (index == 0 and "copyright" in text.lower() and text.startswith("/*")):
            return "license"
        return "fileoverview" if item.kind == "jsdoc" and FILEOVERVIEW_TAG.search(text) else ""
    if item.kind in ("directive", "triple_slash_directive"):
        return ""
    return "imports" if item.kind in ("import_declaration", "import_equals") else "code"


def item_block(unit: TypeScriptUnit, items: list[TsNode], position: int) -> tuple[int, int] | None:
    """
        Lines of a top-level item with its attached comments: from the start of the line of the first own-line
        comment right above it (no blank line between, not a licence or `@fileoverview`), to the start of the line
        after it.

        Parameters
        ----------
        unit : TypeScriptUnit
            The unit.
        items : list[TsNode]
            The children of the `file` node.
        position : int
            Index of the item.

        Returns
        ----------
        tuple[int, int] | None
            (start, end) offsets, or None when the item shares a line with another one.
    """
    text: str = unit.source.text
    item: TsNode = items[position]
    start: int = _line_start(text, item.start_offset)
    end: int = _next_line(text, item.end_offset)
    if text[start:item.start_offset].strip() or text[item.end_offset:end].strip():
        trailing: TsNode | None = items[position + 1] if position + 1 < len(items) else None
        if trailing is None or trailing.kind != "comment" or text[item.end_offset:trailing.start_offset].strip() or text[start:item.start_offset].strip() \
                or text[trailing.end_offset:_next_line(text, trailing.end_offset)].strip() or "\n" in text[item.end_offset:trailing.start_offset]:
            return None
        end = _next_line(text, trailing.end_offset)
    if item.kind in COMMENT_KINDS:
        return start, end
    index: int = position - 1
    while index >= 0 and items[index].kind in COMMENT_KINDS and _section(items[index], index) == "":
        comment: TsNode = items[index]
        comment_start: int = _line_start(text, comment.start_offset)
        if text[comment_start:comment.start_offset].strip() or text[comment.end_offset:start].strip() or _blank_before(text, start):
            break
        start = comment_start
        index -= 1
    return start, end


def move_edits(unit: TypeScriptUnit, items: list[TsNode], position: int, target: int, after: bool, eol: str) -> tuple[Edit, ...]:
    """
        Edits that move a top-level item with its attached comments (TS6): removed with its lines (and one blank line
        when blank lines surround it), inserted after the item `target` (`after`, the last item of its own section:
        no blank line between) or before the block of the item `target` (a blank line between, the item starting a new
        section).

        Parameters
        ----------
        unit : TypeScriptUnit
            The unit.
        items : list[TsNode]
            The children of the `file` node.
        position : int
            Index of the moved item.
        target : int
            Index of the item the moved one goes after or before.
        after : bool
            Whether it goes after `target` (else before).
        eol : str
            Line break of the file.

        Returns
        ----------
        tuple[Edit, ...]
            The edits, or none when an item shares its line with another one.
    """
    text: str = unit.source.text
    moved: tuple[int, int] | None = item_block(unit, items, position)
    anchor: tuple[int, int] | None = item_block(unit, items, target)
    if moved is None or anchor is None:
        return ()
    start, end = moved
    block: str = text[start:end]
    if not block.endswith(("\n", "\r")):
        block += eol
    removal_start: int = start
    if _blank_before(text, start) and (end >= len(text) or not text[end:_next_line(text, end)].strip()):
        removal_start = _line_start(text, start - 1)
    if after:
        insertion: int = anchor[1]
        if insertion >= len(text) and not text.endswith(("\n", "\r")):
            return (Edit(insertion, insertion, eol + block.rstrip("\r\n")), Edit(removal_start, end, ""))
        return Edit(insertion, insertion, block), Edit(removal_start, end, "")
    insertion = anchor[0]
    return Edit(insertion, insertion, block + eol), Edit(removal_start, end, "")


class MoveItems(Fixer):
    """
        Move a top-level item to its place in the file (`TSGOOGLE-S1`, `TSCORE-T2`; plan 28, T-46): an import goes
        right after the last import before the code (or before the first code item, with a blank line), the
        `@fileoverview` JSDoc and the licence go above what must follow them, and (TSCORE-T2) an interface or a type
        alias goes above the first code statement, after the other types. Own-line comments right above the item
        move with it and the blank lines are repaired. Refused for classes and enums, for an import that is not the
        first misplaced one (side-effect imports keep their order), for an item in a namespace body, and for an item
        that shares a line with another one. Unsafe: `reorder_proof` shows the file holds the same items, the code in
        the same order and the imports in the same order among themselves.
        (Fixer)

        Attributes
        ----------
        kind : str
            `move_items`.
        description : str
            What the fix does.
        languages : tuple[str, ...]
            `typescript`.
    """

    kind = "move_items"
    description = "Move the item to its place in the file."
    languages = LANGUAGES

    def propose(self, context: FixContext) -> tuple[Edit, ...]:
        """
            Move the top-level item at the diagnostic.

            Parameters
            ----------
            context : FixContext
                File and diagnostic.

            Returns
            ----------
            tuple[Edit, ...]
                The edits, or none.
        """
        unit: TypeScriptUnit = analyse_source(context.source)
        if unit.tree is None:
            return ()
        items: list[TsNode] = list(unit.tree.children)
        location: Any = context.diagnostic.location
        line: int = int(location.line)
        column: int = int(location.column)
        position: int | None = None
        for index, item in enumerate(items):
            first: TsToken | None = item.first
            declaration: Any = item.fields.get("declaration") if item.kind == "export_declaration" else item
            name: Any = declaration.children[0] if isinstance(declaration, TsNode) and declaration.children else None
            if (first is not None and (first.line, first.column) == (line, column)) or (isinstance(name, TsNode) and (name.line, name.column) == (line, column)):
                position = index
                break
        if position is None:
            return ()
        placed: tuple[int, bool] | None = self._target(items, position)
        if placed is None:
            return ()
        edits: tuple[Edit, ...] = move_edits(unit, items, position, placed[0], placed[1], context.eol)
        if not edits or reorder_proof(unit, fixed_unit(context, edits)) is not None:
            return ()
        return edits

    @staticmethod
    def _target(items: list[TsNode], position: int) -> tuple[int, bool] | None:
        """
            Where a misplaced item goes: (index of the item it goes after, True) when an item of its own section comes
            before the first item that must follow it, else (index of that first item, False).

            Parameters
            ----------
            items : list[TsNode]
                The children of the `file` node.
            position : int
                Index of the item.

            Returns
            ----------
            tuple[int, bool] | None
                The target, or None when the item is in place or cannot move.
        """
        item: TsNode = items[position]
        declaration: Any = item.fields.get("declaration") if item.kind == "export_declaration" else item
        if isinstance(declaration, TsNode) and declaration.kind in TYPE_KINDS:
            def later(index: int) -> bool:
                """
                    Whether an item is code for TSCORE-T2.

                    Parameters
                    ----------
                    index : int
                        Index of the item.

                    Returns
                    ----------
                    bool
                        True for code.
                """
                node: TsNode = items[index]
                inner: Any = node.fields.get("declaration") if node.kind == "export_declaration" else node
                if node.kind in COMMENT_KINDS or node.kind in NEUTRAL_KINDS or (isinstance(inner, TsNode) and inner.kind in TYPE_KINDS | {"enum_declaration"}):
                    return False
                if node.kind == "export_declaration" and inner is None:
                    return node.fields.get("form") in ("assignment", "default")
                return True

            def same(index: int) -> bool:
                """
                    Whether an item is a type declaration.

                    Parameters
                    ----------
                    index : int
                        Index of the item.

                    Returns
                    ----------
                    bool
                        True for a type.
                """
                node: TsNode = items[index]
                inner: Any = node.fields.get("declaration") if node.kind == "export_declaration" else node
                return isinstance(inner, TsNode) and inner.kind in TYPE_KINDS
        else:
            section: str = _section(item, position)
            if section not in ("license", "fileoverview", "imports"):
                return None
            rank: int = SECTION_RANKS[section]

            def later(index: int) -> bool:
                """
                    Whether an item belongs to a section after the one of the moved item.

                    Parameters
                    ----------
                    index : int
                        Index of the item.

                    Returns
                    ----------
                    bool
                        True when it does.
                """
                other: str = _section(items[index], index)
                return bool(other) and SECTION_RANKS[other] > rank

            def same(index: int) -> bool:
                """
                    Whether an item belongs to the section of the moved item.

                    Parameters
                    ----------
                    index : int
                        Index of the item.

                    Returns
                    ----------
                    bool
                        True when it does.
                """
                return _section(items[index], index) == section

            if section == "imports" and item.kind != "import_declaration":
                return None
        first_later: int | None = next((index for index in range(position) if later(index)), None)
        if first_later is None:
            return None
        if section_is_imports(item) and any(same(index) for index in range(first_later, position)):
            return None
        previous: int | None = next((index for index in range(first_later - 1, -1, -1) if same(index)), None)
        return (previous, True) if previous is not None else (first_later, False)


def section_is_imports(item: TsNode) -> bool:
    """
        Whether an item is an ES import declaration (it keeps its order among the imports).

        Parameters
        ----------
        item : TsNode
            The item.

        Returns
        ----------
        bool
            True when it is.
    """
    return item.kind == "import_declaration"


# Fixer instances of this family.
FIXERS: tuple[Fixer, ...] = (MoveItems(),)
