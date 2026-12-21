from collections.abc import Callable
from dataclasses import dataclass


@dataclass(frozen=True)
class CheckProgress:
    """
        Progress of a check (`CheckOptions.on_progress`) or of its fixes (`fix_project(progress=)`): how many items of
        the current step are done.
        (dataclass)

        Attributes
        ----------
        step : str
            `PROGRESS_READING`, `PROGRESS_PARSING`, `PROGRESS_CHECKING` or `PROGRESS_FIXING` (with its pass,
            `PROGRESS_PASS`).
        done : int
            Items of the step done.
        total : int
            Items of the step.
        unit : str
            What is counted, singular ("file", or `PROGRESS_FIX_GROUP`).
    """

    step: str
    done: int
    total: int
    unit: str = "file"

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
            Text shown by `jccs check` and `jccs ui`: `Checking 80/150 files (53%)`, `Fixing (pass 2) 3/4 fix groups (75%)`.

            Returns
            ----------
            str
                The text.
        """
        return f"{self.step} {self.done}/{self.total} {self.unit}{'s' if self.total != 1 else ''} ({self.percent}%)"


# Called with the step, the files done and the files of the step (`sources/analysis/project.py` reports through it).
StepCallback = Callable[[str, int, int], None]
