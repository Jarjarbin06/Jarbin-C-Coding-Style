import difflib
from collections.abc import Callable

from sources.analysis.source import SourceFile
from sources.fixers.conflicts import apply_edits
from sources.fixers.interactive import ANSWER_ALL, ANSWER_FILE, ANSWER_NO, ANSWER_QUIT, ANSWER_YES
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

# How a tab is shown in a hunk, so that a fix changing tabs into spaces is visible.
TAB_MARK: str = "→   "

# Lines of context around the change of a fix.
CONTEXT_LINES: int = 3


def fix_hunk(fix: Fix, source: SourceFile, style: Style) -> str:
    """
        Unified diff of one fix alone against the current text of its file (plan 07, section 12.2).

        Parameters
        ----------
        fix : Fix
            The fix.
        source : SourceFile
            Its file, as it is now.
        style : Style
            Colours.

        Returns
        ----------
        str
            The hunk, ending with a newline.
    """
    fixed: str = apply_edits(source.text, fix.edits)
    lines: list[str] = []
    for line in difflib.unified_diff(source.text.splitlines(keepends=True), fixed.splitlines(keepends=True),
                                     f"a/{fix.path}", f"b/{fix.path}", n=CONTEXT_LINES):
        text: str = line.rstrip("\n").replace("\t", TAB_MARK)
        if text.startswith("+") and not text.startswith("+++"):
            text = style.success(text)
        elif text.startswith("-") and not text.startswith("---"):
            text = style.failure(text)
        elif text.startswith("@@"):
            text = style.dim(text)
        lines.append(text)
    return "\n".join(lines) + "\n"


def make_asker(services: Services, style: Style) -> Callable[[Fix, SourceFile], str]:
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
        Callable[[Fix, SourceFile], str]
            Asks about one fix and returns the answer.
    """
    def ask(fix: Fix, source: SourceFile) -> str:
        """
            Show one fix and read the answer.

            Parameters
            ----------
            fix : Fix
                The fix.
            source : SourceFile
                Its file, as it is now.

            Returns
            ----------
            str
                The answer.
        """
        location = fix.diagnostic.location
        services.stderr.write(f"\n{style.bold(f'{fix.path}:{location.line}:{location.column}')} [{fix.diagnostic.code}] {ReportView.message(fix.diagnostic)}\n")
        services.stderr.write(fix_hunk(fix, source, style))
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
