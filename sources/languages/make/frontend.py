import re
from collections.abc import Callable, Iterable, Mapping
from types import MappingProxyType
from typing import Any

from sources.analysis.source import SourceFile
from sources.languages.frontend import Health, LanguageFrontend, TextUnit, Unit, Verifier


# Odd number of backslashes at the end of a physical Makefile line: the logical line continues on the next one.
MAKE_LINE_CONTINUATION: re.Pattern[str] = re.compile(r"(?<!\\)(?:\\\\)*\\$")

# Opening and closing lines of a multi-line variable (`define NAME` ... `endef`): every line between them is part of
# the value, blank lines included.
MAKE_DEFINE: re.Pattern[str] = re.compile(r"(?:(?:override|export|private)\s+)*define(?:\s|$)")
MAKE_ENDEF: re.Pattern[str] = re.compile(r"endef(?:\s|#|$)")

# Kinds of the items of a Makefile stream (`make_stream`): a recipe line (starts with a tab, given to the shell as
# written), a comment line (`#` first, trailing whitespace not significant), a line of a `define` block, and any other
# line (rules, assignments, directives: compared as written, trailing whitespace included, since make keeps it in
# variable values).
RECIPE_ITEM: str = "recipe"
COMMENT_ITEM: str = "comment"
DEFINE_ITEM: str = "define"
LINE_ITEM: str = "line"

# One item of a Makefile stream: (kind, text of the logical line).
MakeItem = tuple[str, str]


def logical_lines(text: str) -> list[str]:
    """
        Logical lines of a Makefile: `\\r\\n` read as `\\n` (GNU make drops the carriage return of a CRLF line end),
        and the physical lines that a final odd number of backslashes continues joined with their line breaks kept.

        Parameters
        ----------
        text : str
            Text of the Makefile.

        Returns
        ----------
        list[str]
            The logical lines, without their final line break.
    """
    lines: list[str] = []
    current: list[str] = []
    for physical in text.replace("\r\n", "\n").split("\n"):
        current.append(physical)
        if MAKE_LINE_CONTINUATION.search(physical) is None:
            lines.append("\n".join(current))
            current = []
    if current:
        lines.append("\n".join(current))
    if lines and lines[-1] == "":
        lines.pop()
    return lines


def make_stream(text: str) -> tuple[MakeItem, ...]:
    """
        Significant stream of a Makefile (plan 28, C11): its logical lines (`logical_lines`), each read as a recipe, a
        comment, a line of a `define` block or another line. Blank lines outside a `define` block are left out, and a
        comment is compared without its trailing whitespace; everything else is compared as written.

        Parameters
        ----------
        text : str
            Text of the Makefile.

        Returns
        ----------
        tuple[MakeItem, ...]
            The items, in order.
    """
    items: list[MakeItem] = []
    inside: bool = False
    for line in logical_lines(text):
        stripped: str = line.strip(" \t")
        if inside:
            items.append((DEFINE_ITEM, line))
            inside = MAKE_ENDEF.match(stripped) is None
            continue
        if line.startswith("\t"):
            items.append((RECIPE_ITEM, line))
        elif not stripped:
            continue
        elif stripped.startswith("#"):
            items.append((COMMENT_ITEM, line.rstrip(" \t")))
        else:
            items.append((LINE_ITEM, line))
            inside = MAKE_DEFINE.match(stripped) is not None
    return tuple(items)


# Named proofs the Make verifier accepts besides layout (plan 28, C2 and C11): each normalises one item of a Makefile
# stream (None drops it). `comments_only` drops the comment lines.
MAKE_STREAM_PROOFS: Mapping[str, Callable[[MakeItem], MakeItem | None]] = MappingProxyType({
    "whitespace_only": lambda item: item,
    "comments_only": lambda item: None if item[0] == COMMENT_ITEM else item,
})


class MakeVerifier(Verifier):
    """
        Safe-fix verification of Makefiles (plan 28, C11): two versions are the same program when their streams of
        logical lines (`make_stream`) are identical. So a fix may change line endings from CRLF to LF, blank lines
        outside `define` blocks and the trailing whitespace of comment lines, and nothing that make reads. Health counts
        the logical lines that are not comments (no parser, so no error).
        (Verifier)
    """

    def same_program(self, before: Any, after: Any, proofs: Iterable[str] = ()) -> str | None:
        """
            Whether a fix changed nothing make reads. The named proofs of the fixes (`MAKE_STREAM_PROOFS`) are accepted
            besides layout; an unknown name accepts nothing more.

            Parameters
            ----------
            before : Any
                TextUnit before the fix.
            after : Any
                TextUnit after the fix.
            proofs : Iterable[str]
                Names of the proofs of the fixes.

            Returns
            ----------
            str | None
                None when accepted, else the reason.
        """
        old: tuple[MakeItem, ...] = make_stream(before.source.text)
        new: tuple[MakeItem, ...] = make_stream(after.source.text)
        for name in sorted(set(proofs)):
            normalise: Callable[[MakeItem], MakeItem | None] | None = MAKE_STREAM_PROOFS.get(name)
            if normalise is not None:
                old = tuple(item for item in map(normalise, old) if item is not None)
                new = tuple(item for item in map(normalise, new) if item is not None)
        if old != new:
            return "the fix would change a line that make reads"
        return None

    def health(self, unit: Any) -> Health:
        """
            Health of a Makefile: no error, one item per logical line that is not a comment.

            Parameters
            ----------
            unit : Any
                A TextUnit.

            Returns
            ----------
            Health
                Its health.
        """
        return Health(0, sum(1 for kind, _ in make_stream(unit.source.text) if kind != COMMENT_ITEM))


class MakeFrontend(LanguageFrontend):
    """
        The Make frontend: text only (plan 20, section 9.2, LANG-13). Its units hold the file, no token and no tree;
        its rules are text rules. Its verifier (`MakeVerifier`, plan 28 C11) reads logical lines, recipes and comments,
        so that Make files get safe fixes.
        (LanguageFrontend)
    """

    name = "make"
    version = "1"

    def analyse(self, source: SourceFile, hints: Mapping[str, Any]) -> Unit:
        """
            Wrap a Makefile in a text unit.

            Parameters
            ----------
            source : SourceFile
                The file.
            hints : Mapping[str, Any]
                Unused.

            Returns
            ----------
            Unit
                The TextUnit.
        """
        return TextUnit(source)

    def verifier(self) -> Verifier | None:
        """
            The Make verifier.

            Returns
            ----------
            Verifier | None
                MakeVerifier.
        """
        return MakeVerifier()
