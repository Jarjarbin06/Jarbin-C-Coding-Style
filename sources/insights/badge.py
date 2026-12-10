from xml.sax.saxutils import escape

from sources.constants import BADGE_LABEL


# Colour of the value part of the badge and its shields.io name, by grade (plan 13, section 7.5).
GRADE_COLOURS: dict[str, tuple[str, str]] = {
    "A": ("#4c1", "brightgreen"),
    "B": ("#97ca00", "green"),
    "C": ("#a4a61d", "yellowgreen"),
    "D": ("#dfb317", "yellow"),
    "E": ("#fe7d37", "orange"),
    "F": ("#e05d44", "red"),
}

# Advance width in pixels of printable ASCII characters in Verdana 11 px (static table: the badge is byte-identical
# for the same score). Characters not listed use DEFAULT_ADVANCE.
ADVANCES: dict[str, float] = {
    " ": 3.9, "(": 4.5, ")": 4.5, "-": 4.6, ".": 3.9, "/": 4.9, ":": 4.5,
    **{digit: 7.0 for digit in "0123456789"},
    **dict(zip("ABCDEFGHIJKLMNOPQRSTUVWXYZ", (7.5, 7.5, 7.7, 8.5, 6.9, 6.3, 8.5, 8.3, 4.6, 5.0, 7.6, 6.1, 9.3, 8.2, 8.7, 6.6, 8.7, 7.6, 7.5, 6.8, 8.1, 7.5, 10.9, 7.5, 6.8, 7.5))),
    **dict(zip("abcdefghijklmnopqrstuvwxyz", (6.6, 6.8, 5.7, 6.8, 6.6, 3.8, 6.8, 6.9, 3.0, 3.8, 6.5, 3.0, 10.6, 6.9, 6.6, 6.8, 6.8, 4.7, 5.6, 4.3, 6.9, 6.5, 8.9, 6.5, 6.5, 5.8))),
}

# Advance width of a character missing from ADVANCES.
DEFAULT_ADVANCE: float = 7.0

# Height of the badge in pixels.
BADGE_HEIGHT: int = 20

# Horizontal padding of each part (5 px on each side).
PART_PADDING: int = 10


def text_width(text: str) -> int:
    """
        Width in pixels of a text in Verdana 11 px, from the static advance table.

        Parameters
        ----------
        text : str
            The text.

        Returns
        ----------
        int
            The width, rounded up.
    """
    total: float = sum(ADVANCES.get(char, DEFAULT_ADVANCE) for char in text)
    return int(total) + (0 if total == int(total) else 1)


def badge_message(score: int, grade: str) -> str:
    """
        Value part of the badge and of the shields endpoint.

        Parameters
        ----------
        score : int
            Score from 0 to 100.
        grade : str
            Grade letter.

        Returns
        ----------
        str
            E.g. "56 E".
    """
    return f"{score} {grade}"


def render_badge(score: int, grade: str) -> str:
    """
        Flat SVG badge of a score (plan 13, section 7.5): grey label part, grade-coloured value part, white text with
        a light shadow. No script, no external reference, no timestamp.

        Parameters
        ----------
        score : int
            Score from 0 to 100.
        grade : str
            Grade letter.

        Returns
        ----------
        str
            The SVG document.
    """
    message: str = badge_message(score, grade)
    left: int = text_width(BADGE_LABEL) + PART_PADDING
    right: int = text_width(message) + PART_PADDING
    width: int = left + right
    colour: str = GRADE_COLOURS.get(grade, GRADE_COLOURS["F"])[0]
    title: str = escape(f"{BADGE_LABEL}: {message}")
    label_x: float = left / 2
    message_x: float = left + right / 2
    return (
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{width}" height="{BADGE_HEIGHT}" role="img" aria-label="{title}">'
        f"<title>{title}</title>"
        '<linearGradient id="s" x2="0" y2="100%"><stop offset="0" stop-color="#bbb" stop-opacity=".1"/>'
        '<stop offset="1" stop-opacity=".1"/></linearGradient>'
        f'<clipPath id="r"><rect width="{width}" height="{BADGE_HEIGHT}" rx="3" fill="#fff"/></clipPath>'
        f'<g clip-path="url(#r)"><rect width="{left}" height="{BADGE_HEIGHT}" fill="#555"/>'
        f'<rect x="{left}" width="{right}" height="{BADGE_HEIGHT}" fill="{colour}"/>'
        f'<rect width="{width}" height="{BADGE_HEIGHT}" fill="url(#s)"/></g>'
        '<g fill="#fff" text-anchor="middle" font-family="Verdana,DejaVu Sans,sans-serif" font-size="11">'
        f'<text x="{label_x:g}" y="15" fill="#010101" fill-opacity=".3">{escape(BADGE_LABEL)}</text>'
        f'<text x="{label_x:g}" y="14">{escape(BADGE_LABEL)}</text>'
        f'<text x="{message_x:g}" y="15" fill="#010101" fill-opacity=".3">{escape(message)}</text>'
        f'<text x="{message_x:g}" y="14">{escape(message)}</text></g></svg>\n'
    )


def shields_payload(score: int, grade: str) -> dict[str, object]:
    """
        shields.io endpoint object of a score (plan 13, section 7.6); `schemaVersion` is the shields key.

        Parameters
        ----------
        score : int
            Score from 0 to 100.
        grade : str
            Grade letter.

        Returns
        ----------
        dict[str, object]
            The object.
    """
    return {"schemaVersion": 1, "label": BADGE_LABEL, "message": badge_message(score, grade), "color": GRADE_COLOURS.get(grade, GRADE_COLOURS["F"])[1]}
