import os
import tempfile
from dataclasses import dataclass
from pathlib import Path

from sources.enums import ExitCode, RunScope, RunState


# Name of the status file in the JCCS directory of a project, read by the shell prompt (plan 14, section 5.1).
STATUS_FILE_NAME: str = "status"

# Value written for a field that does not apply (counts and score of an error).
MISSING_FIELD: str = "-"

# Run state written for each exit code of a run; any other code is an error.
STATE_BY_EXIT_CODE: dict[ExitCode, RunState] = {ExitCode.OK: RunState.PASS, ExitCode.FINDINGS: RunState.FAIL}


@dataclass(frozen=True, slots=True)
class RunStatus:
    """
        Summary of the last run of a project, one line of `.JCCS/status` (plan 14, section 5.1).
        (dataclass)

        Attributes
        ----------
        state : RunState
            pass, fail or error.
        counted : int | None
            Counted findings (None for an error).
        review : int | None
            Review items (None for an error).
        score : int | None
            Score from 0 to 100 (None for an error).
        epoch : int
            Unix time of the end of the run, in seconds.
        scope : RunScope
            Full or partial run.
    """

    state: RunState
    counted: int | None
    review: int | None
    score: int | None
    epoch: int
    scope: RunScope


def state_of(exit_code: ExitCode) -> RunState:
    """
        Run state of an exit code: OK is pass, FINDINGS is fail, anything else is an error.

        Parameters
        ----------
        exit_code : ExitCode
            Exit code of the run, before --exit-zero.

        Returns
        ----------
        RunState
            The state.
    """
    return STATE_BY_EXIT_CODE.get(exit_code, RunState.ERROR)


def _field(value: int | None) -> str:
    """
        Text of an optional number field.

        Parameters
        ----------
        value : int | None
            The value.

        Returns
        ----------
        str
            The number, or MISSING_FIELD.
    """
    return MISSING_FIELD if value is None else str(value)


def format_status(status: RunStatus) -> str:
    """
        The status line: `<state> <counted> <review> <score> <epoch> <scope>` and a line feed. An error writes
        MISSING_FIELD for the counts and the score.

        Parameters
        ----------
        status : RunStatus
            The status.

        Returns
        ----------
        str
            The line.
    """
    error: bool = status.state is RunState.ERROR
    fields: list[str] = [
        status.state.value,
        _field(None if error else status.counted),
        _field(None if error else status.review),
        _field(None if error else status.score),
        str(status.epoch),
        status.scope.value,
    ]
    return " ".join(fields) + "\n"


def write_status(directory: Path, status: RunStatus) -> bool:
    """
        Replace `<directory>/status` atomically. The JCCS directory is never created here: a project without one
        gets no status. A failure is ignored by the caller (the status only feeds the shell prompt).

        Parameters
        ----------
        directory : Path
            JCCS directory of the project (`<root>/.JCCS`).
        status : RunStatus
            The status to write.

        Returns
        ----------
        bool
            True when the file was written.
    """
    if not directory.is_dir():
        return False
    temporary: str | None = None
    try:
        descriptor, temporary = tempfile.mkstemp(dir=directory, prefix=f".{STATUS_FILE_NAME}.", suffix=".tmp")
        with os.fdopen(descriptor, "w", encoding="ascii", newline="\n") as stream:
            stream.write(format_status(status))
        os.replace(temporary, directory / STATUS_FILE_NAME)
        return True
    except OSError:
        if temporary is not None:
            try:
                os.unlink(temporary)
            except OSError:
                pass
        return False
