import re
from dataclasses import dataclass


# Naming styles the converter writes (plan 28, C7): `snake_case` (`max_value`), `upper_snake` (`MAX_VALUE`),
# `upper_camel` (`MaxValue`, acronyms as words: `HttpUrl`), `lower_camel` (`maxValue`), `k_camel` (`kMaxValue`),
# `capitalized` (first letter upper, the rest kept: `My_map`) and `cap_words` (PEP 8 CapWords, acronyms kept upper:
# `HTTPServerError`).
CASE_STYLES: tuple[str, ...] = ("snake_case", "upper_snake", "upper_camel", "lower_camel", "k_camel", "capitalized", "cap_words")

# Acronyms a run of capital letters is cut into, when the whole run is made of them (`HTTPURL` gives `HTTP` and `URL`;
# a run that is not gives one word).
KNOWN_ACRONYMS: frozenset[str] = frozenset({
    "API", "ASCII", "CPU", "CSS", "CSV", "DB", "DNS", "FTP", "GPU", "GUI", "HTML", "HTTP", "HTTPS", "ID", "IO", "IP",
    "JS", "JSON", "JWT", "OS", "PDF", "RAM", "RGB", "SQL", "SSH", "SSL", "TCP", "TLS", "UDP", "UI", "URI", "URL", "UTF",
    "UUID", "XML", "YAML",
})

# Characters that separate words, and that may open or close a name as its affixes (`_private`, `$el`, `class_`).
WORD_SEPARATORS: str = "_$"

# One word of a chunk without separators, in order: a lower-case word with an optional capital and trailing digits
# (`load`, `Server`, `utf8`), capitals before a capitalised word (`HTTP` of `HTTPServer`), a run of capitals with
# trailing digits (`URL`, `MAX2`), digits with trailing lower-case letters (`2d`).
WORD_PATTERN: re.Pattern[str] = re.compile(r"[A-Z]?[a-z]+[0-9]*|[A-Z]+[0-9]*(?=[A-Z][a-z])|[A-Z]+[0-9]*|[0-9]+[a-z]*")

# Runs of separators between the chunks of a name.
SEPARATOR_PATTERN: re.Pattern[str] = re.compile(r"[_$]+")

# An ASCII identifier, `$` included (JavaScript, TypeScript).
IDENTIFIER_SHAPE: re.Pattern[str] = re.compile(r"[A-Za-z_$][A-Za-z0-9_$]*")

# Reserved identifier forms of C and C++: an underscore and a capital letter, or two underscores, at the start.
RESERVED_PATTERN: re.Pattern[str] = re.compile(r"_[A-Z]|__")


@dataclass(frozen=True, slots=True)
class NameParts:
    """
        A name cut into its affixes and its words (plan 28, C7).
        (dataclass)

        Attributes
        ----------
        prefix : str
            Leading underscores and `$` (`_` of `_private`, `$` of `$el`).
        words : tuple[str, ...]
            The words, as written (`load`, `HTTP`, `URL` for `loadHTTPURL`).
        suffix : str
            Trailing underscores and `$` (`_` of `class_` or of a Google data member).
        acronyms : tuple[bool, ...]
            For each word, whether it is an acronym: two capital letters or more in a name that has lower-case letters.
    """

    prefix: str
    words: tuple[str, ...]
    suffix: str
    acronyms: tuple[bool, ...]


def _acronym_pieces(run: str, acronyms: frozenset[str]) -> tuple[str, ...]:
    """
        Cut a run of capital letters into known acronyms, with the fewest pieces (one piece when it cannot be cut).

        Parameters
        ----------
        run : str
            Capital letters only.
        acronyms : frozenset[str]
            Acronyms to cut into.

        Returns
        ----------
        tuple[str, ...]
            The pieces, in order.
    """
    best: list[tuple[str, ...] | None] = [None] * (len(run) + 1)
    best[0] = ()
    for end in range(1, len(run) + 1):
        for start in range(end):
            previous: tuple[str, ...] | None = best[start]
            piece: str = run[start:end]
            if previous is not None and piece in acronyms and (best[end] is None or len(previous) + 1 < len(best[end] or ())):
                best[end] = (*previous, piece)
    found: tuple[str, ...] | None = best[len(run)]
    return found if found is not None and len(found) > 1 else (run,)


def _chunk_words(chunk: str, upper: bool, acronyms: frozenset[str]) -> list[str] | None:
    """
        Words of a chunk without separators.

        Parameters
        ----------
        chunk : str
            The chunk.
        upper : bool
            Whether the whole name has no lower-case letter (its capital runs are words, never cut into acronyms).
        acronyms : frozenset[str]
            Acronyms a run of capitals is cut into.

        Returns
        ----------
        list[str] | None
            The words, or None when a character is neither an ASCII letter nor a digit.
    """
    words: list[str] = []
    position: int = 0
    for match in WORD_PATTERN.finditer(chunk):
        if match.start() != position:
            return None
        position = match.end()
        word: str = match.group()
        letters: str = word.rstrip("0123456789")
        if not upper and len(letters) > 1 and letters.isupper():
            pieces: tuple[str, ...] = _acronym_pieces(letters, acronyms)
            words.extend((*pieces[:-1], pieces[-1] + word[len(letters):]))
        else:
            words.append(word)
    return words if position == len(chunk) else None


def split_name(name: str, acronyms: frozenset[str] | None = None) -> NameParts | None:
    """
        Cut a name into its affixes and its words: separators (`_`, `$`) and case changes end a word, a run of capitals
        before a capitalised word is a word (`HTTPServer`), a run of known acronyms is cut (`HTTPURL`), digits stay
        with the word before them (`utf8`, `Vec2`).

        Parameters
        ----------
        name : str
            The name.
        acronyms : frozenset[str] | None
            Acronyms a run of capitals is cut into (None: KNOWN_ACRONYMS).

        Returns
        ----------
        NameParts | None
            The parts, or None when the name is not an ASCII identifier (`$` accepted).
    """
    if not IDENTIFIER_SHAPE.fullmatch(name):
        return None
    core: str = name.lstrip(WORD_SEPARATORS)
    prefix: str = name[:len(name) - len(core)]
    stripped: str = core.rstrip(WORD_SEPARATORS)
    suffix: str = core[len(stripped):]
    upper: bool = not any(character.islower() for character in stripped)
    words: list[str] = []
    for chunk in SEPARATOR_PATTERN.split(stripped) if stripped else ():
        found: list[str] | None = _chunk_words(chunk, upper, KNOWN_ACRONYMS if acronyms is None else acronyms)
        if found is None:
            return None
        words.extend(found)
    flags: tuple[bool, ...] = tuple(not upper and len(word.rstrip("0123456789")) > 1 and word.rstrip("0123456789").isupper() for word in words)
    return NameParts(prefix, tuple(words), suffix, flags)


def split_words(name: str, acronyms: frozenset[str] | None = None) -> tuple[str, ...]:
    """
        Words of a name, as written (`split_name` without the affixes).

        Parameters
        ----------
        name : str
            The name.
        acronyms : frozenset[str] | None
            Acronyms a run of capitals is cut into (None: KNOWN_ACRONYMS).

        Returns
        ----------
        tuple[str, ...]
            The words (empty for a name that has none or is not an ASCII identifier).
    """
    parts: NameParts | None = split_name(name, acronyms)
    return parts.words if parts is not None else ()


def is_reserved_name(name: str) -> bool:
    """
        Whether a name has a form C and C++ reserve to the implementation: `_X` (an underscore and a capital letter)
        or `__x` (two underscores) at its start.

        Parameters
        ----------
        name : str
            The name.

        Returns
        ----------
        bool
            True when it is reserved.
    """
    return RESERVED_PATTERN.match(name) is not None


def _capital(word: str) -> str:
    """
        A word with a capital first letter and the rest in lower case.

        Parameters
        ----------
        word : str
            The word.

        Returns
        ----------
        str
            The capitalised word.
    """
    return word[:1].upper() + word[1:].lower()


def _render(words: list[str], acronyms: list[bool], style: str, core: str) -> str:
    """
        The words of a name written in a style, without affixes.

        Parameters
        ----------
        words : list[str]
            The words of the name (a leading `k` of a kCamelCase name dropped).
        acronyms : list[bool]
            Whether each word is an acronym.
        style : str
            One of CASE_STYLES.
        core : str
            The name without its affixes, as written (for `capitalized`).

        Returns
        ----------
        str
            The rendered core.
    """
    if style == "snake_case":
        return "_".join(word.lower() for word in words)
    if style == "upper_snake":
        return "_".join(word.upper() for word in words)
    if style == "upper_camel":
        return "".join(_capital(word) for word in words)
    if style == "lower_camel":
        return words[0].lower() + "".join(_capital(word) for word in words[1:])
    if style == "k_camel":
        return "k" + "".join(_capital(word) for word in words)
    if style == "cap_words":
        return "".join(word if acronym else _capital(word) for word, acronym in zip(words, acronyms, strict=True))
    return core[:1].upper() + core[1:]


def convert_case(name: str, style: str, *, prefix: str = "", suffix: str = "", keep_affixes: bool = True, allow_reserved: bool = False,
                 acronyms: frozenset[str] | None = None) -> str | None:
    """
        Write a name in a naming style (plan 28, C7). The converter refuses rather than guesses: it returns None when
        the result would not split back into the same words (two digit runs joined, `x86_64` in camel case), is not an
        identifier, or has a reserved form. Keyword and collision checks are the caller's (they differ per language).

        Parameters
        ----------
        name : str
            The name.
        style : str
            One of CASE_STYLES.
        prefix : str
            Text the result must start with, added to the words when missing (inside the kept affixes).
        suffix : str
            Text the result must end with, added to the words when missing (`_t`, `Error`, `_`).
        keep_affixes : bool
            Keep the leading and trailing underscores and `$` of the name (`_private`, `class_`).
        allow_reserved : bool
            Accept a result of a reserved form (`_X`, `__x`), as Python private names are.
        acronyms : frozenset[str] | None
            Acronyms a run of capitals is cut into (None: KNOWN_ACRONYMS).

        Returns
        ----------
        str | None
            The name in the style (the name itself when it already is), or None when it cannot be converted safely.

        Raises
        ----------
        ValueError
            The style is not one of CASE_STYLES.
    """
    if style not in CASE_STYLES:
        raise ValueError(f"Unknown naming style {style!r}; expected one of {', '.join(CASE_STYLES)}.")
    parts: NameParts | None = split_name(name, acronyms)
    if parts is None or not parts.words:
        return None
    words: list[str] = list(parts.words)
    flags: list[bool] = list(parts.acronyms)
    core: str = name[len(parts.prefix):len(name) - len(parts.suffix)]
    if len(words) > 1 and words[0] == "k" and core[:1] == "k" and core[1:2].isupper():
        words, flags = words[1:], flags[1:]
    rendered: str = _render(words, flags, style, core)
    if style != "capitalized":
        back: NameParts | None = split_name(rendered, acronyms)
        expected: list[str] = [word.lower() for word in (["k", *words] if style == "k_camel" else words)]
        if back is None or [word.lower() for word in back.words] != expected:
            return None
    before, after = (parts.prefix, parts.suffix) if keep_affixes else ("", "")
    if suffix and not (before + rendered + after).endswith(suffix):
        rendered += suffix
    if prefix and not (before + rendered + after).startswith(prefix):
        rendered = prefix + rendered
    result: str = before + rendered + after
    if not IDENTIFIER_SHAPE.fullmatch(result) or (not allow_reserved and is_reserved_name(result)):
        return None
    return result
