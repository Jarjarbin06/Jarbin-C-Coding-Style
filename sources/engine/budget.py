from collections.abc import Callable, Iterable
from time import monotonic

from sources.constants import TIMEOUT_CODE
from sources.diagnostics.model import Diagnostic, Location
from sources.enums import SeverityLevel


class RunBudget:
    """
        Time budget of a check run (`check --timeout`, IDEAS 1.2). The run asks `expired()` before each file it would
        lex, parse or check, and before the checks that span the file set; once the deadline is past, it checks
        nothing more, records the files it left in `not_analysed`, and `cut` tells the outcome that the run stopped
        early. A file in progress is never interrupted: the parser cannot be.

        Attributes
        ----------
        seconds : float
            The budget.
        deadline : float
            Value of the clock at which the budget is spent.
        not_analysed : set[str]
            Files the run did not check, by relative path.
        cut : bool
            Whether the run stopped early (files left, or the checks spanning the file set not run).
    """

    def __init__(self, seconds: float, clock: Callable[[], float] | None = None) -> None:
        """
            Start the budget now.

            Parameters
            ----------
            seconds : float
                The budget, > 0.
            clock : Callable[[], float] | None
                Clock in seconds (tests give a fake one); None for `time.monotonic`, read when the budget starts.

            Returns
            ----------
            None
                Nothing.
        """
        self.seconds: float = seconds
        self._clock: Callable[[], float] = clock if clock is not None else monotonic
        self.deadline: float = self._clock() + seconds
        self.not_analysed: set[str] = set()
        self.cut: bool = False

    def expired(self) -> bool:
        """
            Whether the budget is spent; the first `True` marks the run as cut.

            Returns
            ----------
            bool
                True once the deadline is past.
        """
        if self.cut or self._clock() >= self.deadline:
            self.cut = True
        return self.cut

    def leave(self, paths: Iterable[str]) -> None:
        """
            Record files the run did not check.

            Parameters
            ----------
            paths : Iterable[str]
                Relative paths.

            Returns
            ----------
            None
                Nothing.
        """
        self.cut = True
        self.not_analysed.update(paths)

    def reason(self) -> str:
        """
            Explanation of a cut run, for the outcome.

            Returns
            ----------
            str
                `time budget of <s> s exceeded: <n> file(s) not analysed`, or that the checks spanning the file set
                did not run when every file was checked.
        """
        if not self.not_analysed:
            return f"time budget of {self.seconds:g} s exceeded: the checks spanning the file set did not run"
        return f"time budget of {self.seconds:g} s exceeded: {len(self.not_analysed)} file(s) not analysed"

    def diagnostics(self) -> list[Diagnostic]:
        """
            One `jccs/timeout` diagnostic per file not analysed, in path order (never counted toward failure).

            Returns
            ----------
            list[Diagnostic]
                The diagnostics.
        """
        message: str = f"file not analysed: the run reached its time budget of {self.seconds:g} s (--timeout)"
        return [Diagnostic(TIMEOUT_CODE, None, TIMEOUT_CODE, SeverityLevel.INFO, message, Location(path, 1, 1)) for path in sorted(self.not_analysed)]
