"""
    Shared helpers of the C++ fixers: the analysis of the text a fixer receives (a `FixContext` carries no unit for the
    files of an addon language; it is analysed as the check did, at the project's standard, plan 28 C-52),
    whitespace-only edit checks, the search of tokens and nodes at the position of a diagnostic, and the proof of an
    unsafe edit (plan 28, CPP2): `proven` re-analyses the edited text and keeps the edits only when a proof holds, and
    `ProvenFixer` runs its fixer's proof from the per-fix hook `Fixer.proof`, so no edit is proposed without it.
"""
import dataclasses
from collections import Counter, OrderedDict
from collections.abc import Callable, Iterable, Iterator, Mapping, Sequence
from types import MappingProxyType
from typing import Any

from jccs_api.analysis import SourceFile, build_source_file
from jccs_api.fixers import Edit, FixContext, Fixer
from jccs_cpp.constants import LANGUAGES
from jccs_cpp.facts import paths_by_name, resolve_include
from jccs_cpp.frontend import CppFrontend
from jccs_cpp.lexer import CppToken
from jccs_cpp.nodes import CppNode
from jccs_cpp.unit import CppUnit
from jccs_cpp.verifier import code_tokens, same_code, token_changes


__all__ = [
    "LANGUAGES", "ProvenFixer", "analysed", "apply_edits", "diagnostic_context", "diagnostic_position", "innermost", "is_header", "line_tokens",
    "project_paths", "project_sources", "proven", "reanalysed", "resolved_include", "token_delta", "whitespace_edits",
]


# Most analysed texts kept in memory: a fix pass asks the fixers once per diagnostic of the same text.
CACHE_SIZE: int = 16

# Characters a safe edit may remove or insert.
WHITESPACE: frozenset[str] = frozenset(" \t\r\n\f\v")

# UTF-8 byte order mark, written back in front of a re-analysed text that had one.
BOM: bytes = b"\xef\xbb\xbf"

# Analysed texts, by (path, text, standard, type names, template names), most recent last.
_UNITS: "OrderedDict[tuple[Any, ...], CppUnit]" = OrderedDict()


def _configured(context: FixContext, file: SourceFile) -> tuple[CppFrontend, Mapping[str, Any]]:
    """
        Frontend and hints a fixer analyses a text with, as the check did (plan 28, C-52): the frontend configured with
        the project's `[addon:cpp]` values (its `standard`) and the hints of the project; without a project (a fix
        context built by hand), the default standard and the file's own names.

        Parameters
        ----------
        context : FixContext
            The context.
        file : SourceFile
            The file to analyse.

        Returns
        ----------
        tuple[CppFrontend, Mapping[str, Any]]
            (configured frontend, hints).
    """
    frontend: CppFrontend = CppFrontend()
    hints: Mapping[str, Any] = MappingProxyType({})
    project: Any = getattr(context, "project", None)
    if project is not None and project.available:
        frontend = frontend.with_settings(project.settings())
        hints = project.hints()
    if not hints.get("types") and not hints.get("templates"):
        hints = frontend.hints((file,), {})
    return frontend, hints


def analysed(context: FixContext) -> CppUnit:
    """
        Unit of the file of a fix context, analysed as the check did: the unit of the project view when it holds that
        content (analysed once per pass and kept by the project during a fix run), else analysed at the project's
        standard, with the project's type and template names (cached).

        Parameters
        ----------
        context : FixContext
            The context.

        Returns
        ----------
        CppUnit
            The unit.
    """
    project: Any = getattr(context, "project", None)
    project_unit: Any = getattr(project, "unit", None)
    if project is not None and getattr(project, "available", False) and callable(project_unit):
        known: Any = project_unit(context.source.path)
        if isinstance(known, CppUnit) and known.source.text == context.source.text:
            return known
    frontend, hints = _configured(context, context.source)
    key: tuple[Any, ...] = (context.source.path, context.source.text, frontend.standard, hints.get("types"), hints.get("templates"))
    unit: CppUnit | None = _UNITS.get(key)
    if unit is not None:
        _UNITS.move_to_end(key)
        return unit
    unit = frontend.analyse(context.source, hints)
    _UNITS[key] = unit
    while len(_UNITS) > CACHE_SIZE:
        _UNITS.popitem(last=False)
    return unit


def diagnostic_position(context: FixContext) -> tuple[int, int]:
    """
        Line and column of the diagnostic of a fix context.

        Parameters
        ----------
        context : FixContext
            The context.

        Returns
        ----------
        tuple[int, int]
            (line, column), 1-based.
    """
    location: Any = context.diagnostic.location
    return int(location.line), int(location.column)


def project_sources(context: FixContext) -> dict[str, SourceFile]:
    """
        C++ files of the project of a fix context, by path (empty without a project view).

        Parameters
        ----------
        context : FixContext
            The context.

        Returns
        ----------
        dict[str, SourceFile]
            The files.
    """
    project: Any = getattr(context, "project", None)
    if project is None or not project.available:
        return {}
    return {file.path: file for file in project.files(context.source.language or LANGUAGES[0])}


def diagnostic_context(context: FixContext) -> FixContext | None:
    """
        Context of the file of the diagnostic, from the context of any file of a multi-file fix (plan 28, C6: JCCS
        proves each file of the fix with a context of that file and the diagnostic of the fix).

        Parameters
        ----------
        context : FixContext
            Context of a file of the fix.

        Returns
        ----------
        FixContext | None
            The context itself for the file of the diagnostic, a copy bound to the file of the diagnostic for another
            file, or None when the project does not hold that file.
    """
    location: Any = getattr(context.diagnostic, "location", None)
    path: str = str(getattr(location, "path", "") or context.source.path)
    if path == context.source.path:
        return context
    source: SourceFile | None = project_sources(context).get(path)
    return dataclasses.replace(context, source=source) if source is not None else None


def project_paths(context: FixContext) -> frozenset[str]:
    """
        Relative paths of the C++ files of the project of a fix context (C5), as `cpp:include_graph` reads them; only
        the file itself without a project.

        Parameters
        ----------
        context : FixContext
            The context.

        Returns
        ----------
        frozenset[str]
            The paths.
    """
    project: Any = getattr(context, "project", None)
    if project is None or not project.available:
        return frozenset({context.source.path})
    return frozenset(file.path for file in project.files(context.source.language or LANGUAGES[0])) | {context.source.path}


def resolved_include(context: FixContext, target: str, including: str | None = None, paths: frozenset[str] | None = None) -> str | None:
    """
        Project file an include names, resolved as the checks of the addon resolve it (`facts.resolve_include`:
        relative to the including file, then the unique project file whose path ends with the target).

        Parameters
        ----------
        context : FixContext
            The context.
        target : str
            Text between the delimiters.
        including : str | None
            Including file (None: the file of the context).
        paths : frozenset[str] | None
            `project_paths(context)`, when already computed.

        Returns
        ----------
        str | None
            The included path, or None (an external header, or several candidates).
    """
    known: frozenset[str] = paths if paths is not None else project_paths(context)
    return resolve_include(including or context.source.path, target, known, paths_by_name(known))


def is_header(context: FixContext) -> bool:
    """
        Whether the file of a fix context is a header (its kind is not a source kind: `header`, `cpp:header`).

        Parameters
        ----------
        context : FixContext
            The context.

        Returns
        ----------
        bool
            True for a header.
    """
    return not str(context.source.kind or "").endswith("source")


def _is_word_character(character: str) -> bool:
    """
        Whether a character belongs to a word token: an identifier, a keyword, a number or an alternative operator
        token (`and`, `bitand`).

        Parameters
        ----------
        character : str
            One character ("" past either end of the text).

        Returns
        ----------
        bool
            True for a letter, a digit or `_`.
    """
    return character.isalnum() or character == "_"


def _joins_words(text: str, edits: list[Edit]) -> bool:
    """
        Whether whitespace-only edits leave no whitespace between two word tokens (`a and b` would become `aand b`,
        another program).

        Parameters
        ----------
        text : str
            Text of the file.
        edits : list[Edit]
            Edits, sorted, not overlapping.

        Returns
        ----------
        bool
            True when the edited text glues a word character to another one across a removed gap.
    """
    pieces: list[str] = []
    joints: list[int] = []
    cursor: int = 0
    edit: Edit
    for edit in edits:
        pieces.append(text[cursor:edit.start])
        pieces.append(edit.replacement)
        if not edit.replacement:
            joints.append(sum(len(piece) for piece in pieces))
        cursor = edit.end
    pieces.append(text[cursor:])
    result: str = "".join(pieces)
    return any(0 < joint < len(result) and _is_word_character(result[joint - 1]) and _is_word_character(result[joint])
               for joint in joints)


def whitespace_edits(text: str, edits: Iterable[tuple[int, int, str]]) -> tuple[Edit, ...]:
    """
        Edits of a safe fix, when every one replaces whitespace by whitespace and no word token (identifier, keyword,
        number, alternative operator token) is glued to another one (else none: the fix is not safe).

        Parameters
        ----------
        text : str
            Text of the file.
        edits : Iterable[tuple[int, int, str]]
            (start, end, replacement) offsets.

        Returns
        ----------
        tuple[Edit, ...]
            The edits, sorted; empty when one is not whitespace-only, changes nothing, or glues two word tokens.
    """
    result: list[Edit] = []
    for start, end, replacement in edits:
        if not 0 <= start <= end <= len(text) or not set(text[start:end]) <= WHITESPACE or not set(replacement) <= WHITESPACE:
            return ()
        if text[start:end] != replacement:
            result.append(Edit(start, end, replacement))
    result.sort()
    if _joins_words(text, result):
        return ()
    return tuple(result)


def line_tokens(unit: CppUnit, line: int, column: int = 1) -> Iterator[CppToken]:
    """
        Tokens that start on a line at or after a column.

        Parameters
        ----------
        unit : CppUnit
            The unit.
        line : int
            1-based line.
        column : int
            1-based column.

        Returns
        ----------
        Iterator[CppToken]
            The tokens.
    """
    for token in unit.tokens:
        if token.line > line:
            return
        if token.line == line and token.column >= column:
            yield token


def innermost(unit: CppUnit, kinds: Iterable[str], line: int, column: int) -> CppNode | None:
    """
        Smallest node of some kinds that holds a position (or, when none holds it, the first one that starts on its
        line).

        Parameters
        ----------
        unit : CppUnit
            The unit.
        kinds : Iterable[str]
            Node kinds.
        line : int
            1-based line.
        column : int
            1-based column.

        Returns
        ----------
        CppNode | None
            The node.
    """
    wanted: frozenset[str] = frozenset(kinds)
    holding: CppNode | None = None
    on_line: CppNode | None = None
    for node in unit.tree.walk():
        if node.kind not in wanted or node.first is None:
            continue
        if (node.line, node.column) <= (line, column) <= (node.end_line, node.end_column):
            if holding is None or node.end_offset - node.start_offset <= holding.end_offset - holding.start_offset:
                holding = node
        if on_line is None and node.line == line:
            on_line = node
    return holding or on_line


def apply_edits(text: str, edits: Iterable[Edit]) -> str:
    """
        Text with edits applied (they must not overlap).

        Parameters
        ----------
        text : str
            The text.
        edits : Iterable[Edit]
            The edits.

        Returns
        ----------
        str
            The edited text.
    """
    for edit in sorted(edits, key=lambda item: (item.start, item.end), reverse=True):
        text = text[:edit.start] + edit.replacement + text[edit.end:]
    return text


def reanalysed(context: FixContext, text: str) -> CppUnit:
    """
        Unit of the file of a fix context with another text (its BOM kept), analysed like `analysed` does.

        Parameters
        ----------
        context : FixContext
            The context.
        text : str
            The new text.

        Returns
        ----------
        CppUnit
            The unit.
    """
    source: SourceFile = context.source
    raw: bytes = (BOM if source.has_bom else b"") + text.encode("utf-8", "surrogateescape")
    file: SourceFile = build_source_file(source.path, raw, kind=source.kind, language=source.language)
    frontend, hints = _configured(context, file)
    return frontend.analyse(file, hints)


def proven(context: FixContext, unit: CppUnit, edits: Sequence[Edit], proof: Callable[[CppUnit, CppUnit], str | None] = same_code) -> tuple[Edit, ...]:
    """
        The edits, when the text they give passes a proof (by default `verifier.same_code`: same code tokens, no new
        error node), else none.

        Parameters
        ----------
        context : FixContext
            The context.
        unit : CppUnit
            Unit of the text before the edits.
        edits : Sequence[Edit]
            The edits.
        proof : Callable[[CppUnit, CppUnit], str | None]
            The proof: None when the units before and after pass it, else the reason.

        Returns
        ----------
        tuple[Edit, ...]
            The edits, or none.
    """
    text: str = apply_edits(context.source.text, edits)
    if text == context.source.text or proof(unit, reanalysed(context, text)) is not None:
        return ()
    return tuple(edits)


def token_delta(before: CppUnit, after: CppUnit, lost: Iterable[str], gained: Iterable[str]) -> str | None:
    """
        Proof of an edit by its token multiset: the code tokens (comments, whitespace and newlines aside) the text lost
        and gained, counted over the whole file, are exactly the expected ones, and no parse error is added. A token
        that only moved counts neither as lost nor as gained.

        Parameters
        ----------
        before : CppUnit
            Unit before the fix.
        after : CppUnit
            Unit after the fix.
        lost : Iterable[str]
            Texts of the tokens the fix must remove (net of the ones it inserts again).
        gained : Iterable[str]
            Texts of the tokens the fix must insert (net of the ones it removes).

        Returns
        ----------
        str | None
            None when the proof holds, else the reason.
    """
    if token_changes(before, after) is None:
        return "the fix adds a parse error or breaks a line end"
    old: Counter[str] = Counter(item[1] for item in code_tokens(before))
    new: Counter[str] = Counter(item[1] for item in code_tokens(after))
    expected_lost: Counter[str] = Counter(lost)
    expected_gained: Counter[str] = Counter(gained)
    expected_lost, expected_gained = expected_lost - expected_gained, expected_gained - expected_lost
    if old - new != expected_lost or new - old != expected_gained:
        return f"the fix removes {dict(old - new)} and inserts {dict(new - old)}"
    return None


class ProvenFixer(Fixer):
    """
        Fixer that proves each of its fixes (plan 28, section 3 and CPP2): it names its proof in `proofs`, and the
        per-fix hook `Fixer.proof`, which JCCS calls on the fix alone before proposing it, re-analyses the fixed text and
        runs `prove`. A fix whose proof fails is never proposed.
        (Fixer)

        Attributes
        ----------
        languages : tuple[str, ...]
            `cpp`.
    """

    languages = LANGUAGES

    def proof(self, context: FixContext, after: str) -> bool:
        """
            Whether one fix of this fixer, applied alone, passes `prove`.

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
        if after == context.source.text:
            return False
        return self.prove(context, analysed(context), reanalysed(context, after)) is None

    def prove(self, context: FixContext, before: CppUnit, after: CppUnit) -> str | None:
        """
            The proof of the fixer, on the units before and after one fix. Default: no new parse error and no `//`
            comment or directive left without its end of line (`verifier.token_changes`); fixers narrow it.

            Parameters
            ----------
            context : FixContext
                File (text before the fix), diagnostic and check parameters.
            before : CppUnit
                Unit before the fix.
            after : CppUnit
                Unit after the fix.

            Returns
            ----------
            str | None
                None when the proof holds, else the reason.
        """
        return None if token_changes(before, after) is not None else "the fix adds a parse error or breaks a line end"
