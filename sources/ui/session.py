from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from sources.engine.api import CheckReport


@dataclass
class ProjectSession:
    """
        State of the open project, shared by every tab (plan 17 section 3.1). Only the UI thread changes it. Never
        imports Textual.
        (dataclass)

        Attributes
        ----------
        root : Path | None
            Project root, None without a project.
        config_file : Path | None
            Configuration given with `-c` or chosen in Project > Configuration.
        config_error : str | None
            Message of an invalid configuration (ui/10 E19, UIE-04), None when valid.
        report : CheckReport | None
            Report shown (after `--min-severity` and `--since-last`, like the text output).
        analysed : CheckReport | None
            Report as analysed (every severity), for the tiles, the score and the status file.
        generation : int
            Number of the last check started; older results are dropped (plan 17 UI-05).
        run_number : int
            Number of checks finished in the session (header `run #N`).
        last_run_time : float | None
            Wall-clock time of the last finished check.
        last_run_duration : float | None
            Seconds of the last finished check.
        last_exit_code : int | None
            Exit code of the last finished check.
        check_error : str | None
            Message of the last check that failed (configuration became invalid, ui/10 E71).
        running : bool
            Whether a check job runs.
        run_settings : dict[str, Any]
            Run settings of the project (owned by the Run panel, ui/04 section 2).
        live : bool
            Whether live mode is on.
        extra : dict[str, Any]
            State tabs share with each other (filters asked from another tab...).
        rulesets : tuple[str, ...]
            `jccs ui --ruleset` values: every check of the session runs with them, whatever project is open.
        no_suppressions : bool
            `jccs ui --no-suppressions`: every check of the session honours no inline directive (plan 25).
        max_memory : str | None
            `jccs ui --max-memory`: the memory budget of every check of the session (plan 38, MEM-07), or None.
    """

    root: Path | None = None
    config_file: Path | None = None
    config_error: str | None = None
    report: CheckReport | None = None
    analysed: CheckReport | None = None
    generation: int = 0
    run_number: int = 0
    last_run_time: float | None = None
    last_run_duration: float | None = None
    last_exit_code: int | None = None
    check_error: str | None = None
    running: bool = False
    run_settings: dict[str, Any] = field(default_factory=dict)
    live: bool = False
    extra: dict[str, Any] = field(default_factory=dict)
    rulesets: tuple[str, ...] = ()
    no_suppressions: bool = False
    max_memory: str | None = None

    @property
    def has_project(self) -> bool:
        """
            Whether a project is open.

            Returns
            ----------
            bool
                True with a root.
        """
        return self.root is not None

    def reset_project(self, root: Path | None, config_file: Path | None = None) -> None:
        """
            Switch to another project (or none), forgetting the reports of the previous one.

            Parameters
            ----------
            root : Path | None
                New root.
            config_file : Path | None
                Configuration of the new project.

            Returns
            ----------
            None
                Nothing.
        """
        self.root = root
        self.config_file = config_file
        self.config_error = None
        self.report = None
        self.analysed = None
        self.generation += 1
        self.run_number = 0
        self.last_run_time = None
        self.last_run_duration = None
        self.last_exit_code = None
        self.check_error = None
        self.running = False
        self.run_settings = {}
        self.extra = {}
