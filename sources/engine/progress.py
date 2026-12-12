from collections.abc import Callable
from dataclasses import dataclass


@dataclass(frozen=True)
class CheckProgress:
    """
        Progress of a check (`CheckOptions.on_progress`): how many files of the current step are done.
        (dataclass)

        Attributes
        ----------
        step : str
            `PROGRESS_READING`, `PROGRESS_PARSING` or `PROGRESS_CHECKING`.
        done : int
            Files of the step done.
        total : int
            Files of the step.
    """

    step: str
    done: int
    total: int

    @property
    def percent(self) -> int:
        """
            Part of the step done, rounded down (100 for an empty step).

            Returns
            ----------
            int
                0 to 100.
        """
        return self.done * 100 // self.total if self.total > 0 else 100

    def text(self) -> str:
        """
            Text shown by `jccs check` and `jccs ui`: `Checking 80/150 files (53%)`.

            Returns
            ----------
            str
                The text.
        """
        return f"{self.step} {self.done}/{self.total} file{'s' if self.total != 1 else ''} ({self.percent}%)"


# Called with the step, the files done and the files of the step (`sources/analysis/project.py` reports through it).
StepCallback = Callable[[str, int, int], None]
