import os
import shutil
import tempfile
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

from sources.enums import InitAction


# Word printed for each kind of action once it is done (plan 16, section 3.3).
DONE_WORDS: dict[InitAction, str] = {
    InitAction.CREATE: "created",
    InitAction.BACKUP: "backed up",
    InitAction.REPLACE: "replaced",
    InitAction.APPEND: "appended",
    InitAction.INSERT: "inserted",
    InitAction.KEEP: "kept",
    InitAction.PRINT: "print",
}

# Width of the kind column of the action lines, and smallest width of the target column.
KIND_WIDTH: int = 10
TARGET_WIDTH: int = 32

# Suffix of a backup made by `jccs init --force` (then `.bak.1`, `.bak.2`...).
BACKUP_SUFFIX: str = ".bak"

# Mode of an executable file written by `jccs init` (git hook).
EXECUTABLE_MODE: int = 0o755


@dataclass(frozen=True, slots=True)
class Action:
    """
        One step of `jccs init` (plan 16, section 3.3): planned first, printed by `--dry-run`, applied otherwise.
        (dataclass)

        Attributes
        ----------
        kind : InitAction
            What the step does.
        target : str
            Path as shown (relative to the root, or starting with `~`).
        detail : str
            One-line detail ("" for none).
        apply : Callable[[], None] | None
            Performs the step (None for `keep` and `print`); raises OSError on failure.
    """

    kind: InitAction
    target: str
    detail: str = ""
    apply: Callable[[], None] | None = None

    def line(self, done: bool, width: int = TARGET_WIDTH) -> str:
        """
            Line of the step: kind (or its past form once done), target, detail.

            Parameters
            ----------
            done : bool
                Whether the step was applied (real run) rather than planned (dry run).
            width : int
                Width of the target column.

            Returns
            ----------
            str
                The line, without a newline.
        """
        word: str = DONE_WORDS[self.kind] if done else self.kind.value
        return f"{word:<{KIND_WIDTH}}{self.target:<{width}} {self.detail}".rstrip()


def target_width(actions: list[Action]) -> int:
    """
        Width of the target column of some steps: TARGET_WIDTH, or the longest target when it is longer.

        Parameters
        ----------
        actions : list[Action]
            The steps.

        Returns
        ----------
        int
            The width.
    """
    return max([TARGET_WIDTH, *(len(action.target) for action in actions)])


def next_backup(path: Path) -> Path:
    """
        Path of a new backup of a file: `<name>.bak`, else `<name>.bak.1`, `<name>.bak.2`... A backup is never
        overwritten (SETUP-07).

        Parameters
        ----------
        path : Path
            The file to back up.

        Returns
        ----------
        Path
            The first free backup path.
    """
    candidate: Path = path.with_name(path.name + BACKUP_SUFFIX)
    index: int = 0
    while candidate.exists():
        index += 1
        candidate = path.with_name(f"{path.name}{BACKUP_SUFFIX}.{index}")
    return candidate


def copy_file(source: Path, target: Path) -> None:
    """
        Copy a file with its mode and times (a backup).

        Parameters
        ----------
        source : Path
            The file.
        target : Path
            The copy.

        Returns
        ----------
        None
            Nothing.

        Raises
        ----------
        OSError
            The copy fails.
    """
    shutil.copy2(source, target)


def write_atomic(path: Path, text: str, mode: int | None = None) -> None:
    """
        Write a file through a temporary file of the same directory and a rename, so that a reader never sees a
        half-written file; parent directories are created.

        Parameters
        ----------
        path : Path
            The file.
        text : str
            Its content.
        mode : int | None
            Mode given to the file (None: the default of a new file, or the mode of the replaced one).

        Returns
        ----------
        None
            Nothing.

        Raises
        ----------
        OSError
            The file cannot be written.
    """
    path.parent.mkdir(parents=True, exist_ok=True)
    if mode is None and path.exists():
        mode = path.stat().st_mode & 0o7777
    descriptor, temporary = tempfile.mkstemp(prefix=f".{path.name}.", dir=path.parent)
    try:
        with os.fdopen(descriptor, "w", encoding="utf-8", newline="") as stream:
            stream.write(text)
        if mode is not None:
            os.chmod(temporary, mode)
        else:
            umask: int = os.umask(0)
            os.umask(umask)
            os.chmod(temporary, 0o666 & ~umask)
        os.replace(temporary, path)
    except BaseException:
        Path(temporary).unlink(missing_ok=True)
        raise


def apply_actions(actions: list[Action], on_done: Callable[[Action], None]) -> None:
    """
        Apply the steps in order, reporting each one once done. A failure stops the run: the steps already done
        stay (each is complete on its own, plan 16, section 3.3).

        Parameters
        ----------
        actions : list[Action]
            The steps.
        on_done : Callable[[Action], None]
            Called after each step (applied, kept or printed).

        Returns
        ----------
        None
            Nothing.

        Raises
        ----------
        OSError
            A step fails.
    """
    for action in actions:
        if action.apply is not None:
            action.apply()
        on_done(action)
