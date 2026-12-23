import json
from collections.abc import Callable, Iterable
from typing import Any


# Value standing for the streamed array in a document (`stream_document`); no report holds this string.
STREAM_MARKER: str = "\u0000jccs-stream\u0000"

# Indentation of the JSON documents of the reports (`json.dumps(..., indent=2)`).
JSON_INDENT: int = 2


def stream_document(document: Any, items: Iterable[Any], write: Callable[[str], None], indent: int | None = JSON_INDENT) -> None:
    """
        Write an indented JSON document whose one array is written item by item (plan 38, MEM-04): the document holds
        `STREAM_MARKER` in place of that array. The output is byte for byte `json.dumps(document, indent=indent,
        ensure_ascii=False)` with the items in place of the marker, without building the array nor the whole string.

        Parameters
        ----------
        document : Any
            The document, with `STREAM_MARKER` as the value of the streamed array (exactly once).
        items : Iterable[Any]
            The items of the array, in order.
        write : Callable[[str], None]
            Called with each piece of the text.
        indent : int | None
            Indentation of the document (`JSON_INDENT`), or None for the compact one-line form of the HTML report.

        Returns
        ----------
        None
            Nothing.

        Raises
        ----------
        ValueError
            The document does not hold the marker exactly once.
    """
    text: str = json.dumps(document, indent=indent, ensure_ascii=False)
    marker: str = json.dumps(STREAM_MARKER, ensure_ascii=False)
    parts: list[str] = text.split(marker)
    if len(parts) != 2:
        raise ValueError("the document must hold the stream marker exactly once")
    prefix, suffix = parts
    if indent is None:
        write(prefix + "[")
        for position, item in enumerate(items):
            write((", " if position else "") + json.dumps(item, ensure_ascii=False))
        write("]" + suffix)
        return
    line: str = prefix[prefix.rfind("\n") + 1:]
    indent: str = line[:len(line) - len(line.lstrip(" "))]
    inner: str = indent + " " * JSON_INDENT
    write(prefix)
    first: bool = True
    for item in items:
        piece: str = json.dumps(item, indent=JSON_INDENT, ensure_ascii=False).replace("\n", "\n" + inner)
        write(("[\n" if first else ",\n") + inner + piece)
        first = False
    write("[]" if first else "\n" + indent + "]")
    write(suffix)


def collect(writer: Callable[[Callable[[str], None]], None]) -> str:
    """
        Text a streaming writer produces, joined (the string form of a streamed report).

        Parameters
        ----------
        writer : Callable[[Callable[[str], None]], None]
            Called with the function that receives each piece.

        Returns
        ----------
        str
            The text.
    """
    pieces: list[str] = []
    writer(pieces.append)
    return "".join(pieces)
