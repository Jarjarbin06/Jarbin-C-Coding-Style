import re
from collections.abc import Iterator

from sources.analysis.source import SourceFile
from sources.enums import ArgumentType, Layer
from sources.rules.arguments import ArgumentSpec
from sources.rules.primitives.base import CheckRun, Finding, Primitive
from sources.utils.globs import match_glob


# Magic numbers of compiled binaries, by format name.
BINARY_MAGICS: dict[str, tuple[bytes, ...]] = {
    "elf": (b"\x7fELF",),
    "mach_o": (b"\xfe\xed\xfa\xce", b"\xfe\xed\xfa\xcf", b"\xce\xfa\xed\xfe", b"\xcf\xfa\xed\xfe", b"\xca\xfe\xba\xbe"),
    "pe": (b"MZ",),
    "archive": (b"!<arch>\n",),
}

# Lines that only C code contains (preprocessor include, or a function definition header followed by a brace).
C_SOURCE_PATTERN: re.Pattern[str] = re.compile(
    r"^[ \t]*#[ \t]*include[ \t]*[<\"]|^[A-Za-z_][\w \t\*]*\b[A-Za-z_]\w*[ \t]*\([^;{}]*\)[ \t]*\n?\{",
    re.MULTILINE,
)


class PathPattern(Primitive):
    """
        Forbid repository files whose path matches one of a list of globs (a glob without `/` matches the file
        name anywhere in the tree).
        (ABC -> Primitive)

        Attributes
        ----------
        kind : str
            "path_pattern".
    """

    kind = "path_pattern"
    layer = Layer.REPOSITORY
    parameters = (
        ArgumentSpec("patterns", ArgumentType.LIST, required=True, item_type=ArgumentType.GLOB, description="Forbidden path globs."),
    )
    where_keys = frozenset({"name"})
    default_message = "{code}: '{path}' must not be in the repository"

    def run(self, run: CheckRun) -> Iterator[Finding]:
        """
            Run the check (see class description).

            Parameters
            ----------
            run : CheckRun
                Project context, files and parameters.

            Returns
            ----------
            Iterator[Finding]
                The problems found.
        """
        for source in run.files:
            matched: list[str] = [pattern for pattern in run.parameters["patterns"] if match_glob(source.path, pattern)]
            if matched and run.selection.name_matches(source.path):
                yield Finding(source.path, 1, 1, name=source.path, value=matched[0], node_key=source.path)


def sniff_format(source: SourceFile) -> str | None:
    """
        Recognise the content of a file: compiled binary formats, or C source code.

        Parameters
        ----------
        source : SourceFile
            The file.

        Returns
        ----------
        str | None
            "elf", "mach_o", "pe", "archive", "c_source", or None.
    """
    for name, magics in BINARY_MAGICS.items():
        if source.raw.startswith(magics):
            if name != "pe" or source.binary:
                return name
    if not source.binary and source.text and C_SOURCE_PATTERN.search(source.text):
        return "c_source"
    return None


class ContentSniff(Primitive):
    """
        Forbid files whose content has one of the given formats (compiled binaries, or C code in a file that
        does not have a C extension).
        (ABC -> Primitive)

        Attributes
        ----------
        kind : str
            "content_sniff".
    """

    kind = "content_sniff"
    layer = Layer.REPOSITORY
    parameters = (
        ArgumentSpec("formats", ArgumentType.LIST, required=True, item_type=ArgumentType.ENUM, choices=("elf", "mach_o", "pe", "archive", "c_source"), description="Forbidden content formats."),
    )
    where_keys = frozenset({"name"})
    default_message = "{code}: '{path}' contains {value} content"

    def run(self, run: CheckRun) -> Iterator[Finding]:
        """
            Run the check (see class description).

            Parameters
            ----------
            run : CheckRun
                Project context, files and parameters.

            Returns
            ----------
            Iterator[Finding]
                The problems found.
        """
        formats: frozenset[str] = frozenset(run.parameters["formats"])
        for source in run.files:
            if source.skipped is not None or not run.selection.name_matches(source.path):
                continue
            found: str | None = sniff_format(source)
            if found in formats:
                yield Finding(source.path, 1, 1, name=source.path, value=found, node_key=source.path)
