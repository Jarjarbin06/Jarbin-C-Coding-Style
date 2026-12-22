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
            One of the `PROGRESS_*` steps of `sources/constants.py` (`PROGRESS_LOADING` ... `PROGRESS_REPORT`), or
            `PROGRESS_FIXING` (with its pass, `PROGRESS_PASS`).
        done : int
            Items of the step done.
        total : int
            Items of the step.
        unit : str
            What is counted, singular ("file", `PROGRESS_FIX_GROUP`, `PROGRESS_CHECK_UNIT`, `PROGRESS_FINDING_UNIT`,
            `PROGRESS_REPORT_UNIT`).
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


# Called with the step, the items done and the items of the step, and optionally the unit counted (`unit=`, "file" by
# default; `sources/analysis/project.py` and the engine report through it).
StepCallback = Callable[..., None]
