"""
    Lexical pre-pass of the C++ frontend (plan 24, section 5.6): the type names and the template names every C++ file
    of the project declares, so that the parser of each file knows the types of the others (declaration or expression,
    `<` as template list or less-than, casts). Names after `class`, `struct`, `union`, `enum`, `using X =`, `typedef`,
    `concept`, template parameter names; template names of class, function, variable and alias templates.
"""
from collections.abc import Sequence

from jccs_cpp.lexer import CppToken
from jccs_cpp.std_names import STD_TYPES


__all__ = ["FileNames", "collect_names"]


# Class keys and `enum`: the identifier after them names a type.
TYPE_KEYWORDS: frozenset[str] = frozenset({"class", "struct", "union", "enum"})

# Introducers of vendor attributes skipped before a class name.
VENDOR_ATTRIBUTES: frozenset[str] = frozenset({"__attribute__", "__declspec", "__attribute", "alignas"})

# Tokens that end the head of a templated declaration (its name is the last identifier before them).
DECLARATION_END: frozenset[str] = frozenset({"(", "=", "{", ";"})


class FileNames:
    """
        Type and template names declared by one file.

        Attributes
        ----------
        types : set[str]
            Type names (classes, enumerations, aliases, typedefs, template type parameters).
        templates : set[str]
            Template names (class, function, variable and alias templates, concepts).
    """

    __slots__ = ("types", "templates")

    def __init__(self) -> None:
        """
            Start with no name.

            Returns
            ----------
            None
                Nothing.
        """
        self.types: set[str] = set()
        self.templates: set[str] = set()


def _skip_attributes(tokens: Sequence[CppToken], index: int) -> int:
    """
        Index after the attributes and all-caps macros that may come between a class key and the class name.

        Parameters
        ----------
        tokens : Sequence[CppToken]
            Significant tokens.
        index : int
            Index to start from.

        Returns
        ----------
        int
            First index that is not an attribute or a macro before a name.
    """
    count: int = len(tokens)
    while index < count:
        token: CppToken = tokens[index]
        if token.value == "[" and index + 1 < count and tokens[index + 1].value == "[":
            depth: int = 0
            while index < count:
                if tokens[index].value == "[":
                    depth += 1
                elif tokens[index].value == "]":
                    depth -= 1
                    if depth == 0:
                        break
                index += 1
            index += 1
            continue
        if token.text in VENDOR_ATTRIBUTES:
            index += 1
            if index < count and tokens[index].value == "(":
                index = _after_parentheses(tokens, index)
            continue
        if (token.kind == "identifier" and token.text.isupper() and len(token.text) > 1 and index + 1 < count
                and tokens[index + 1].kind == "identifier"):
            index += 1
            continue
        return index
    return index


def _last_component(tokens: Sequence[CppToken], index: int) -> int:
    """
        Index of the last name of a qualified name that starts at an index (`a::b::C` -> index of `C`).

        Parameters
        ----------
        tokens : Sequence[CppToken]
            Significant tokens.
        index : int
            Index of the first name.

        Returns
        ----------
        int
            Index of the last name.
    """
    while index + 2 < len(tokens) and tokens[index + 1].value == "::" and tokens[index + 2].kind == "identifier":
        index += 2
    return index


def _after_parentheses(tokens: Sequence[CppToken], index: int) -> int:
    """
        Index after the balanced parentheses that open at an index.

        Parameters
        ----------
        tokens : Sequence[CppToken]
            Significant tokens.
        index : int
            Index of a `(`.

        Returns
        ----------
        int
            Index after the matching `)` (the end when it is missing).
    """
    depth: int = 0
    count: int = len(tokens)
    while index < count:
        value: str = tokens[index].value
        if value == "(":
            depth += 1
        elif value == ")":
            depth -= 1
            if depth == 0:
                return index + 1
        index += 1
    return count


def _template_header_end(tokens: Sequence[CppToken], index: int) -> int:
    """
        Index of the `>` that closes the template parameter list opening at an index (`>>` counts twice).

        Parameters
        ----------
        tokens : Sequence[CppToken]
            Significant tokens.
        index : int
            Index of the `<` after `template`.

        Returns
        ----------
        int
            Index of the closing token, or -1.
    """
    depth: int = 0
    count: int = len(tokens)
    while index < count:
        value: str = tokens[index].value
        if value == "<":
            depth += 1
        elif value == ">":
            depth -= 1
        elif value == ">>":
            depth -= 2
        elif value == "(":
            index = _after_parentheses(tokens, index) - 1
        elif value in (";", "{", "}"):
            return -1
        if depth <= 0:
            return index
        index += 1
    return -1


def _template_parameters(tokens: Sequence[CppToken], start: int, end: int, names: FileNames) -> None:
    """
        Type parameter names of a template header: after `class`/`typename` (and `...`), or after a constraint.

        Parameters
        ----------
        tokens : Sequence[CppToken]
            Significant tokens.
        start : int
            Index of the `<`.
        end : int
            Index of the closing `>`.
        names : FileNames
            Receives the names.

        Returns
        ----------
        None
            Nothing.
    """
    depth: int = 0
    for index in range(start + 1, end):
        token: CppToken = tokens[index]
        if token.value in ("<", "(", "["):
            depth += 1
        elif token.value in (">", ")", "]"):
            depth -= 1
        if depth != 0 or token.kind != "identifier":
            continue
        previous: CppToken = tokens[index - 1]
        following: str = tokens[index + 1].value if index + 1 < len(tokens) else ""
        if following not in (",", ">", ">>", "="):
            continue
        if previous.value in ("class", "typename", "...") or previous.value == ">" or (previous.kind == "identifier" and previous.text not in STD_TYPES):
            names.types.add(token.text)


def _templated_name(tokens: Sequence[CppToken], index: int, names: FileNames) -> None:
    """
        Name of the declaration after a template header: a class template, an alias template, a concept, or a function
        or variable template (the last identifier before `(`, `=`, `{` or `;`).

        Parameters
        ----------
        tokens : Sequence[CppToken]
            Significant tokens.
        index : int
            Index after the template header.
        names : FileNames
            Receives the name.

        Returns
        ----------
        None
            Nothing.
    """
    count: int = len(tokens)
    if index < count and tokens[index].value == "requires":
        depth: int = 0
        index += 1
        while index < count:
            value: str = tokens[index].value
            if value in ("(", "<"):
                depth += 1
            elif value in (")", ">"):
                depth -= 1
            elif depth == 0 and tokens[index].kind == "keyword" and value not in ("requires", "true", "false", "sizeof", "noexcept"):
                break
            index += 1
    last: str = ""
    angle: int = 0
    while index < count:
        token: CppToken = tokens[index]
        value = token.value
        if token.kind == "keyword" and value in ("class", "struct", "union") and angle == 0:
            position: int = _skip_attributes(tokens, index + 1)
            if position < count and tokens[position].kind == "identifier":
                position = _last_component(tokens, position)
                names.templates.add(tokens[position].text)
                names.types.add(tokens[position].text)
            return
        if token.kind == "keyword" and value in ("using", "concept") and index + 1 < count and tokens[index + 1].kind == "identifier":
            names.templates.add(tokens[index + 1].text)
            if value == "using":
                names.types.add(tokens[index + 1].text)
            return
        if token.kind == "keyword" and value == "template":
            return
        if value == "<":
            angle += 1
        elif value == ">":
            angle = max(angle - 1, 0)
        elif value == ">>":
            angle = max(angle - 2, 0)
        elif angle == 0 and value in DECLARATION_END:
            break
        elif angle == 0 and token.kind == "identifier":
            last = token.text
        elif angle == 0 and value == "operator":
            return
        index += 1
    if last:
        names.templates.add(last)


def _typedef_names(tokens: Sequence[CppToken], index: int, names: FileNames) -> None:
    """
        Names declared by a `typedef` that starts at an index: identifiers right before `;`, `,` or `[` outside
        parentheses, and the pointer name inside `(*Name)`.

        Parameters
        ----------
        tokens : Sequence[CppToken]
            Significant tokens.
        index : int
            Index of the `typedef`.
        names : FileNames
            Receives the names.

        Returns
        ----------
        None
            Nothing.
    """
    count: int = len(tokens)
    braces: int = 0
    parens: int = 0
    index += 1
    while index < count:
        token: CppToken = tokens[index]
        value: str = token.value
        if value == "{":
            braces += 1
        elif value == "}":
            braces -= 1
            if braces < 0:
                return
        elif value == "(":
            parens += 1
        elif value == ")":
            parens -= 1
        elif braces == 0 and value == ";":
            if tokens[index - 1].kind == "identifier" and parens == 0:
                names.types.add(tokens[index - 1].text)
            return
        if braces == 0 and token.kind == "identifier" and index + 1 < count:
            following: str = tokens[index + 1].value
            previous: str = tokens[index - 1].value
            if parens == 0 and following in (",", "["):
                names.types.add(token.text)
            elif parens == 1 and following == ")" and previous in ("*", "&", "^"):
                names.types.add(token.text)
        index += 1


def collect_names(tokens: Sequence[CppToken]) -> FileNames:
    """
        Type and template names a file declares (lexical: no parse, never raises).

        Parameters
        ----------
        tokens : Sequence[CppToken]
            Every token of the file.

        Returns
        ----------
        FileNames
            The names.
    """
    names: FileNames = FileNames()
    significant: list[CppToken] = [token for token in tokens if token.is_significant]
    count: int = len(significant)
    for index, token in enumerate(significant):
        if token.kind != "keyword":
            continue
        value: str = token.value
        if value in TYPE_KEYWORDS:
            position: int = index + 1
            if value == "enum" and position < count and significant[position].value in ("class", "struct"):
                position += 1
            position = _skip_attributes(significant, position)
            if position < count and significant[position].kind == "identifier":
                position = _last_component(significant, position)
                previous: str = significant[index - 1].value if index > 0 else ""
                if previous not in ("<", ",") or value == "enum":
                    names.types.add(significant[position].text)
        elif value == "using" and index + 2 < count and significant[index + 1].kind == "identifier" and significant[index + 2].value in ("=", "["):
            names.types.add(significant[index + 1].text)
        elif value == "typedef":
            _typedef_names(significant, index, names)
        elif value == "concept" and index + 1 < count and significant[index + 1].kind == "identifier":
            names.templates.add(significant[index + 1].text)
        elif value == "template" and index + 1 < count and significant[index + 1].value == "<":
            end: int = _template_header_end(significant, index + 1)
            if end < 0:
                continue
            _template_parameters(significant, index + 1, end, names)
            _templated_name(significant, end + 1, names)
    return names
