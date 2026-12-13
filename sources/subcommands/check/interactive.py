import difflib
from collections.abc import Callable, Mapping

from sources.analysis.source import SourceFile
from sources.constants import ANSWER_ALL, ANSWER_FILE, ANSWER_NO, ANSWER_QUIT, ANSWER_YES, FIX_CONTEXT_LINES, TAB_MARK
from sources.fixers.conflicts import apply_edits
from sources.fixers.diff import file_lines
from sources.fixers.model import Fix
from sources.outputs.report import ReportView
from sources.outputs.terminal.style import Style
from sources.services import Services


# Question asked before each fix (plan 07, section 12.3).
PROMPT: str = "Apply? [y]es [n]o [a]ll in file [A]ll [q]uit [?]help "

# Help printed for `?`.
HELP: str = (
    "y: apply this fix\n"
    "n: skip this fix (its finding stays)\n"
    "a: apply this fix and every remaining fix of this file\n"
    "A: apply this fix and every remaining fix of every file\n"
    "q: stop asking; the fixes accepted so far are written\n"
    "?: print this help\n"
)

# Answers accepted, as typed (`a` and `A` differ).
ANSWERS: frozenset[str] = frozenset({ANSWER_YES, ANSWER_NO, ANSWER_FILE, ANSWER_ALL, ANSWER_QUIT})


def _colored(lines: list[str], style: Style) -> list[str]:
    """
        Colours of diff lines: additions in green, removals in red, hunk headers dimmed; tabs shown with TAB_MARK.

        Parameters
        ----------
        lines : list[str]
            Diff lines.
        style : Style
            Colours.

        Returns
        ----------
        list[str]
            The lines, without their end of line.
    """
    result: list[str] = []
    for line in lines:
        text: str = line.rstrip("\n").replace("\t", TAB_MARK)
        if text.startswith("+") and not text.startswith("+++"):
            text = style.success(text)
        elif text.startswith("-") and not text.startswith("---"):
            text = style.failure(text)
        elif text.startswith("@@"):
            text = style.dim(text)
        result.append(text)
    return result


def fix_hunk(fix: Fix, source: SourceFile, style: Style, others: Mapping[str, SourceFile] | None = None) -> str:
    """
        Unified diff of one fix alone against the current text of its file (plan 07, section 12.2); a multi-file fix
        (plan 28, C6) shows every file it edits, the file of the diagnostic first.

        Parameters
        ----------
        fix : Fix
            The fix.
        source : SourceFile
            Its file, as it is now.
        style : Style
            Colours.
        others : Mapping[str, SourceFile] | None
            The other files of a multi-file fix, as they are now.

        Returns
        ----------
        str
            The hunk, ending with a newline.
    """
    files: dict[str, SourceFile] = {fix.path: source, **dict(others or {})}
    lines: list[str] = []
    for path in fix.paths:
        if path not in files:
            continue
        text: str = files[path].text
        fixed: str = apply_edits(text, fix.edits_for(path))
        lines.extend(_colored(list(difflib.unified_diff(file_lines(text), file_lines(fixed), f"a/{path}", f"b/{path}",
                                                        n=FIX_CONTEXT_LINES)), style))
    return "\n".join(lines) + "\n"


def make_asker(services: Services, style: Style) -> Callable[..., str]:
    """
        The question of `check --fix --interactive`, on stderr (the report stays on stdout). Any other input, an empty
        line included, asks again; end of input is `q`.

        Parameters
        ----------
        services : Services
            Process seams (stdin, stderr).
        style : Style
            Colours.

        Returns
        ----------
        Callable[..., str]
            Asks about one fix and returns the answer (a multi-file fix also gets its other files).
    """
    def ask(fix: Fix, source: SourceFile, others: Mapping[str, SourceFile] | None = None) -> str:
        """
            Show one fix and read the answer.

            Parameters
            ----------
            fix : Fix
                The fix.
            source : SourceFile
                Its file, as it is now.
            others : Mapping[str, SourceFile] | None
                The other files of a multi-file fix (plan 28, C6), shown with it.

            Returns
            ----------
            str
                The answer.
        """
        location = fix.diagnostic.location
        services.stderr.write(f"\n{style.bold(f'{fix.path}:{location.line}:{location.column}')} [{fix.diagnostic.code}] {ReportView.message(fix.diagnostic)}\n")
        services.stderr.write(fix_hunk(fix, source, style, others))
        while True:
            services.stderr.write(PROMPT)
            services.stderr.flush()
            line: str = services.stdin.readline()
            if not line:
                services.stderr.write("\n")
                return ANSWER_QUIT
            answer: str = line.strip()
            if answer in ANSWERS:
                return answer
            if answer == "?":
                services.stderr.write(HELP)

    return ask
