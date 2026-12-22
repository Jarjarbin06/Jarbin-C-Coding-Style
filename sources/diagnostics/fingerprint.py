import hashlib
import re
from collections import Counter
from collections.abc import Callable, Iterable

from sources.diagnostics.model import Diagnostic, Location


# Number of hexadecimal characters kept from the SHA-256 digest (plan 06, DIAG-03).
FINGERPRINT_LENGTH: int = 32


# A comment that holds a JCCS directive, in any comment syntax JCCS reads (`//`, `#`, `/* */`): removed from the line
# text before hashing, so adding a trailing directive keeps the fingerprint (plan 25, SUP-18). The grammar is fixed in
# the core, so this does not depend on the configuration.
DIRECTIVE_COMMENT: re.Pattern[str] = re.compile(r"[ \t]*(?://+|#+|/\*+)[ \t]*jccs[ \t]*:.*?(?:\*/|$)", re.IGNORECASE)


def strip_directive_comments(text: str) -> str:
    """
        Remove the comments that hold a JCCS directive from a line (plan 25, SUP-18).

        Parameters
        ----------
        text : str
            Raw line text.

        Returns
        ----------
        str
            The text without them.
    """
    return DIRECTIVE_COMMENT.sub("", text) if "jccs" in text.casefold() else text


def normalize_line_text(text: str) -> str:
    """
        Normalise the text of the offending line: leading/trailing whitespace trimmed, internal whitespace
        collapsed to one space (plan 06, section 6).

        Parameters
        ----------
        text : str
            Raw line text, without its end of line.

        Returns
        ----------
        str
            The normalised text.
    """
    return " ".join(text.split())


def compute_fingerprint(rule_id: str, path: str, line_text: str, occurrence: int) -> str:
    """
        Fingerprint of one diagnostic: sha256(rule_id \\0 path \\0 normalized_line_text \\0 occurrence_index),
        truncated (plan 06, DIAG-03). Line numbers are excluded on purpose, so the fingerprint survives
        unrelated edits.

        Parameters
        ----------
        rule_id : str
            Rule identifier (`<category>/<name>` or `jccs/*`).
        path : str
            File, relative POSIX path.
        line_text : str
            Normalised text of the first line of the span.
        occurrence : int
            Index of this (rule, path, text) triple among identical ones, in file order.

        Returns
        ----------
        str
            32 hexadecimal characters.
    """
    payload: bytes = "\0".join((rule_id, path, line_text, str(occurrence))).encode("utf-8", "surrogatepass")
    return hashlib.sha256(payload).hexdigest()[:FINGERPRINT_LENGTH]


def assign_fingerprints(diagnostics: Iterable[Diagnostic], line_text: Callable[[str, int], str],
                        progress: Callable[[int, int], None] | None = None, batch: int = 2000) -> tuple[Diagnostic, ...]:
    """
        Give every diagnostic its fingerprint, in one pass that builds each final diagnostic once and normalises
        each line once (plan 26, SPEED-06). The diagnostics must be in their final, sorted order: the occurrence
        index counts identical triples in that order.

        Parameters
        ----------
        diagnostics : Iterable[Diagnostic]
            Sorted diagnostics.
        line_text : Callable[[str, int], str]
            Raw text of a line, from (path, 1-based line number); "" when unknown.
        progress : Callable[[int, int], None] | None
            Called with (diagnostics done, diagnostics) every `batch` diagnostics and after the last one.
        batch : int
            Diagnostics between two progress calls.

        Returns
        ----------
        tuple[Diagnostic, ...]
            The same diagnostics, in the same order, with `fingerprint` set.
    """
    seen: Counter[tuple[str, str, str]] = Counter()
    texts: dict[tuple[str, int], str] = {}
    result: list[Diagnostic] = []
    items: list[Diagnostic] = list(diagnostics)
    for done, item in enumerate(items, 1):
        location: Location = item.location
        place: tuple[str, int] = (location.path, location.line)
        text: str | None = texts.get(place)
        if text is None:
            text = texts[place] = normalize_line_text(strip_directive_comments(line_text(*place)))
        triple: tuple[str, str, str] = (item.rule_id, location.path, text)
        occurrence: int = seen[triple]
        seen[triple] = occurrence + 1
        result.append(Diagnostic(
            item.rule_id, item.check_id, item.code, item.severity, item.message, location, item.detection, item.review, item.data, item.fix,
            item.fix_kind, item.tags, compute_fingerprint(*triple, occurrence), item.suppressed,
        ))
        if progress is not None and (done % batch == 0 or done == len(items)):
            progress(done, len(items))
    return tuple(result)
