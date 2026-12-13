"""
    Proof helpers of the unsafe fixers (plan 28, section 3 and TS4): JCCS only checks the health of an unsafe fix, so
    each unsafe fixer of the addon applies its edits to the text, analyses the result and runs its own proof of
    `TypeScriptVerifier` before it proposes them. A fixer whose proof fails proposes nothing.
"""
import re
from collections.abc import Sequence
from typing import Any

from jccs_api.analysis import build_source_file
from jccs_api.fixers import Edit, FixContext
from jccs_typescript.unit import TypeScriptUnit, analyse_source
from jccs_typescript.verifier import TypeScriptVerifier


__all__ = ["apply_edits", "fixed_unit", "indent_step", "line_indent", "removal_proven", "reorder_proof", "span_proven"]


# Leading spaces of a line of code (a JSDoc continuation line starts with `*` and is not counted).
LEADING_SPACES: re.Pattern[str] = re.compile(r"^( +)[^ *\t\r\n]", re.MULTILINE)

# Indentation step used when the file has no indented line (the Google guide indents by two spaces).
DEFAULT_INDENT_STEP: str = "  "

# Top-level node kinds the reorder proof lets move freely: comments, and declarations erased at run time.
REORDERED_FREELY: frozenset[str] = frozenset({"comment", "jsdoc", "interface_declaration", "type_alias"})

# Top-level node kinds that move only together, in their order: ES imports (hoisted, evaluated in order).
REORDERED_IN_ORDER: frozenset[str] = frozenset({"import_declaration"})


def apply_edits(text: str, edits: Sequence[Edit]) -> str:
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
    result: str = text
    for edit in sorted(edits, key=lambda item: (item.start, item.end), reverse=True):
        result = result[:edit.start] + edit.replacement + result[edit.end:]
    return result


def fixed_unit(context: FixContext, edits: Sequence[Edit]) -> TypeScriptUnit:
    """
        Unit of the file of a fix context with edits applied (same path, kind, language and byte order mark).

        Parameters
        ----------
        context : FixContext
            The context.
        edits : Sequence[Edit]
            The edits.

        Returns
        ----------
        TypeScriptUnit
            The unit of the fixed text.
    """
    original: Any = context.source
    fixed: str = apply_edits(original.text, edits)
    raw: bytes = (("\ufeff" if original.has_bom else "") + fixed).encode("utf-8", "surrogateescape")
    return analyse_source(build_source_file(original.path, raw, kind=original.kind, language=original.language))


def span_proven(context: FixContext, unit: TypeScriptUnit, edits: Sequence[Edit], node: Any = None) -> tuple[Edit, ...]:
    """
        The edits of a code fixer when `TypeScriptVerifier.span_proof` holds on the span they cover (from the start of
        the first edit to the end of the last one, widened to the whole node they rewrite), else none.

        Parameters
        ----------
        context : FixContext
            The context.
        unit : TypeScriptUnit
            Unit of the original text.
        edits : Sequence[Edit]
            The edits.
        node : Any
            The node the edits rewrite (a TsNode), whose whole extent belongs to the span; None: the edits only.

        Returns
        ----------
        tuple[Edit, ...]
            The edits, or none.
    """
    if not edits:
        return ()
    start: int = min(edit.start for edit in edits)
    end: int = max(edit.end for edit in edits)
    if node is not None:
        start = min(start, node.start_offset)
        end = max(end, node.end_offset)
    after: TypeScriptUnit = fixed_unit(context, edits)
    if after.source.text == context.source.text:
        return ()
    return tuple(edits) if TypeScriptVerifier().span_proof(unit, after, start, end) is None else ()


def removal_proven(context: FixContext, unit: TypeScriptUnit, edits: Sequence[Edit], removed: frozenset[str]) -> tuple[Edit, ...]:
    """
        The edits of a fixer that only removes tokens (unused parameters, an unused destructured element) when no
        parse error is added and `TypeScriptVerifier.bindings_proof` holds from the fixed text back to the original
        with the removed token texts as insertions (plan 28, TS2): every reference keeps its binding, and every token of
        the fixed text is a token of the original in the same order. Else none.

        Parameters
        ----------
        context : FixContext
            The context.
        unit : TypeScriptUnit
            Unit of the original text.
        edits : Sequence[Edit]
            The edits.
        removed : frozenset[str]
            Texts of the significant tokens the edits remove.

        Returns
        ----------
        tuple[Edit, ...]
            The edits, or none.
    """
    if not edits:
        return ()
    after: TypeScriptUnit = fixed_unit(context, edits)
    if after.source.text == context.source.text:
        return ()
    verifier: TypeScriptVerifier = TypeScriptVerifier()
    if verifier.health(after).errors > verifier.health(unit).errors:
        return ()
    return tuple(edits) if verifier.bindings_proof(after, unit, {}, removed) is None else ()


def line_indent(text: str, offset: int) -> str:
    """
        Leading whitespace of the line holding an offset.

        Parameters
        ----------
        text : str
            The text.
        offset : int
            0-based offset.

        Returns
        ----------
        str
            The spaces and tabs at the start of the line.
    """
    start: int = max(text.rfind("\n", 0, offset), text.rfind("\r", 0, offset)) + 1
    end: int = start
    while end < len(text) and text[end] in " \t":
        end += 1
    return text[start:end]


def indent_step(text: str) -> str:
    """
        One indentation level of a file: the smallest indentation of its code lines (JSDoc continuation lines left
        out), else two spaces (the Google guide).

        Parameters
        ----------
        text : str
            The text.

        Returns
        ----------
        str
            The spaces of one level.
    """
    widths: list[int] = [len(match.group(1)) for match in LEADING_SPACES.finditer(text)]
    return " " * min(widths) if widths else DEFAULT_INDENT_STEP


def _reorder_role(node: Any) -> str:
    """
        Role of a top-level item for the reorder proof: `free` (a comment, an interface or a type alias, exported or
        not), `import` (an ES import declaration) or `code` (anything else, `import x = require()` included: it runs in
        place).

        Parameters
        ----------
        node : Any
            A child of the `file` node.

        Returns
        ----------
        str
            The role.
    """
    target: Any = node
    if node.kind == "export_declaration" and node.fields.get("declaration") is not None:
        target = node.fields.get("declaration")
    if target.kind in REORDERED_FREELY:
        return "free"
    return "import" if target.kind in REORDERED_IN_ORDER else "code"


def reorder_proof(before: TypeScriptUnit, after: TypeScriptUnit) -> str | None:
    """
        Reorder proof of plan 28, TS4: the fixed file holds the same top-level items with the same text, only their
        order and the blank lines between them change; the code items keep their order, the ES imports keep their
        order among themselves (their side effects run in that order) and may move across code (they are hoisted),
        comments, interfaces and type aliases may move anywhere (they are erased); no parse error is added.

        Parameters
        ----------
        before : TypeScriptUnit
            Unit before the fix.
        after : TypeScriptUnit
            Unit after the fix.

        Returns
        ----------
        str | None
            None when the proof holds, else the reason.
    """
    verifier: TypeScriptVerifier = TypeScriptVerifier()
    if verifier.health(after).errors > verifier.health(before).errors:
        return "the fix adds a parse error"
    if before.tree is None or after.tree is None:
        return "a file has no tree"
    old: list[tuple[str, str]] = [(_reorder_role(node), before.source.text[node.start_offset:node.end_offset]) for node in before.tree.children]
    new: list[tuple[str, str]] = [(_reorder_role(node), after.source.text[node.start_offset:node.end_offset]) for node in after.tree.children]
    if sorted(old) != sorted(new):
        return "the top-level items changed"
    for role in ("code", "import"):
        if [text for kind, text in old if kind == role] != [text for kind, text in new if kind == role]:
            return f"the {role} items changed order"
    return None
