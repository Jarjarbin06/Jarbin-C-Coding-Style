import re
from dataclasses import dataclass

from sources.constants import PROGRAM_URL
from sources.enums import InitAction


# Line of a pre-commit configuration that already holds the JCCS hook.
ENTRY_PATTERN: re.Pattern[str] = re.compile(r"^\s*(-\s*)?id:\s*jccs-check\s*(#.*)?$")

# Top-level `repos:` key in block style (nothing after the colon but blanks or a comment).
REPOS_PATTERN: re.Pattern[str] = re.compile(r"^repos:\s*(#.*)?$")

# Top-level `repos:` key in flow style (`repos: [...]`).
FLOW_PATTERN: re.Pattern[str] = re.compile(r"^repos:\s*[\[{]")

# `rev:` line of a repository entry.
REV_PATTERN: re.Pattern[str] = re.compile(r"^\s*(-\s*)?rev:\s*['\"]?([^'\"#\s]+)")

# First item of a sequence, with its indentation.
ITEM_PATTERN: re.Pattern[str] = re.compile(r"^(\s*)- ")

# YAML anchor or alias outside quotes (`&name`, `*name`).
ANCHOR_PATTERN: re.Pattern[str] = re.compile(r"(?:^|[\s\[{,:-])[&*][A-Za-z0-9_]")

# Quoted YAML scalar, removed before looking for anchors.
QUOTED_PATTERN: re.Pattern[str] = re.compile(r"\"[^\"]*\"|'[^']*'")

# First line of a pre-commit configuration created by `jccs init`.
CREATED_HEADER: str = "# pre-commit configuration (created by jccs init)."

# Indentation of the items of an empty `repos` block.
DEFAULT_ITEM_INDENT: int = 2


@dataclass(frozen=True, slots=True)
class PreCommitMerge:
    """
        What `jccs init --hooks pre-commit` does to `.pre-commit-config.yaml` (plan 16, section 3.6).
        (dataclass)

        Attributes
        ----------
        kind : InitAction
            create, insert or keep.
        text : str | None
            New content of the file (None for keep).
        note : str
            Detail printed with the action ("" for none).
        refusal : str
            Why the file cannot be edited ("" when it can).
    """

    kind: InitAction
    text: str | None = None
    note: str = ""
    refusal: str = ""


def entry_block(version: str, cache_dir: str, indent: int = 0) -> list[str]:
    """
        Lines of the JCCS repository entry, with `rev` set to a version and the cache kept on under the `--ci` of
        the hook (SETUP-20).

        Parameters
        ----------
        version : str
            JCCS version (`3.0.0`).
        cache_dir : str
            Result cache directory, relative to the root.
        indent : int
            Indentation of the `- repo:` line.

        Returns
        ----------
        list[str]
            The lines.
    """
    pad: str = " " * indent
    return [
        f"{pad}- repo: {PROGRAM_URL}",
        f"{pad}  rev: v{version}",
        f"{pad}  hooks:",
        f"{pad}    - id: jccs-check",
        f"{pad}      args: [--cache, {cache_dir}]",
    ]


def _content(line: str) -> str:
    """
        A line without its comment and its quoted scalars (for the anchor test).

        Parameters
        ----------
        line : str
            The line.

        Returns
        ----------
        str
            What is left.
    """
    stripped: str = QUOTED_PATTERN.sub("", line)
    return stripped.split(" #", 1)[0] if not stripped.lstrip().startswith("#") else ""


def merge_pre_commit(text: str | None, version: str, cache_dir: str) -> PreCommitMerge:
    """
        Add the JCCS entry to a pre-commit configuration, line by line, without a YAML library (SETUP-10). A layout
        this function cannot edit safely is refused (`refusal` set) so that the user pastes the block by hand.

        Parameters
        ----------
        text : str | None
            Current content, or None when the file does not exist.
        version : str
            JCCS version for `rev`.
        cache_dir : str
            Result cache directory, relative to the root.

        Returns
        ----------
        PreCommitMerge
            The change.
    """
    if text is None:
        return PreCommitMerge(InitAction.CREATE, "\n".join([CREATED_HEADER, "repos:", *entry_block(version, cache_dir, DEFAULT_ITEM_INDENT)]) + "\n", "jccs-check")
    lines: list[str] = text.splitlines()
    for index, line in enumerate(lines):
        if ENTRY_PATTERN.match(line):
            revs: list[str] = [match.group(2) for match in (REV_PATTERN.match(item) for item in lines[:index]) if match]
            if revs and revs[-1] != f"v{version}":
                return PreCommitMerge(InitAction.KEEP, note=f"jccs-check already listed at {revs[-1]} (this JCCS is v{version})")
            return PreCommitMerge(InitAction.KEEP, note="jccs-check already listed")
    seen_content: bool = False
    for line in lines:
        if line[:1] == "\t" or re.match(r"^ *\t", line):
            return PreCommitMerge(InitAction.KEEP, refusal="it is indented with tabs")
        if line.strip() in ("---", "...") and seen_content:
            return PreCommitMerge(InitAction.KEEP, refusal="it holds several YAML documents")
        if line.strip() and not line.lstrip().startswith("#") and line.strip() != "---":
            seen_content = True
    start: int | None = next((index for index, line in enumerate(lines) if REPOS_PATTERN.match(line)), None)
    if start is None:
        if any(FLOW_PATTERN.match(line) for line in lines):
            return PreCommitMerge(InitAction.KEEP, refusal="its repos list is in flow style ([...])")
        return PreCommitMerge(InitAction.KEEP, refusal="it has no top-level repos: key")
    end: int = len(lines)
    for index in range(start + 1, len(lines)):
        line = lines[index]
        if line[:1] not in ("", " ", "#", "-"):
            end = index
            break
    block: list[str] = lines[start + 1:end]
    if any(ANCHOR_PATTERN.search(_content(line)) for line in block):
        return PreCommitMerge(InitAction.KEEP, refusal="its repos list uses YAML anchors or aliases")
    indent: int = next((len(match.group(1)) for match in (ITEM_PATTERN.match(line) for line in block if not line.lstrip().startswith("#")) if match), DEFAULT_ITEM_INDENT)
    last: int = start
    for index in range(start + 1, end):
        if lines[index].strip() and not lines[index].lstrip().startswith("#"):
            last = index
    updated: list[str] = [*lines[:last + 1], *entry_block(version, cache_dir, indent), *lines[last + 1:]]
    return PreCommitMerge(InitAction.INSERT, "\n".join(updated) + "\n", "jccs-check")
