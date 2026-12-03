import dataclasses
import hashlib
from collections import Counter
from collections.abc import Callable, Iterable

from sources.diagnostics.model import Diagnostic


# Number of hexadecimal characters kept from the SHA-256 digest (plan 06, DIAG-03).
FINGERPRINT_LENGTH: int = 32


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


def assign_fingerprints(diagnostics: Iterable[Diagnostic], line_text: Callable[[str, int], str]) -> tuple[Diagnostic, ...]:
    """
        Give every diagnostic its fingerprint. The diagnostics must be in their final, sorted order: the
        occurrence index counts identical triples in that order.

        Parameters
        ----------
        diagnostics : Iterable[Diagnostic]
            Sorted diagnostics.
        line_text : Callable[[str, int], str]
            Raw text of a line, from (path, 1-based line number); "" when unknown.

        Returns
        ----------
        tuple[Diagnostic, ...]
            The same diagnostics, in the same order, with `fingerprint` set.
    """
    seen: Counter[tuple[str, str, str]] = Counter()
    result: list[Diagnostic] = []
    for diagnostic in diagnostics:
        text: str = normalize_line_text(line_text(diagnostic.location.path, diagnostic.location.line))
        triple: tuple[str, str, str] = (diagnostic.rule_id, diagnostic.location.path, text)
        fingerprint: str = compute_fingerprint(*triple, seen[triple])
        seen[triple] += 1
        result.append(dataclasses.replace(diagnostic, fingerprint=fingerprint))
    return tuple(result)
