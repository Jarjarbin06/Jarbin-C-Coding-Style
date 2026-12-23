from dataclasses import dataclass
from pathlib import Path

from sources.enums import UiScreen


@dataclass(frozen=True, slots=True)
class UiOptions:
    """
        What `jccs ui` was started with, after the start-up checks of `run_ui` (plan 17 section 10). Pure data:
        this module never imports Textual (UIQ-02).
        (dataclass)

        Attributes
        ----------
        root : Path | None
            Project root, or None when no project was found (Projects tab, plan 17 U4).
        config_file : Path | None
            Configuration file given with `-c`.
        screen : UiScreen | None
            Tab asked with `--screen`, None for the default.
        watch : bool
            Live mode from the start (`--watch`).
        theme : str | None
            Theme asked with `--theme` (already validated), None for `[ui] theme` or the default.
        mouse : bool
            Mouse support (`--no-mouse` turns it off).
        monochrome : bool
            Monochrome rendering (`--no-color`, `NO_COLOR`).
        config_error : str | None
            Message of an invalid project configuration at start (UIE-04: the UI opens on Project > Configuration).
        pin_warning : str | None
            Text of the Textual version warning (E4), shown again as a toast at first paint.
        rulesets : tuple[str, ...]
            `--ruleset` values (already validated): every check of the session runs with them (plan 22, SET-13).
        no_suppressions : bool
            `--no-suppressions`: every check of the session honours no inline directive (plan 25, section 7.4).
        max_memory : str | None
            `--max-memory` as written: the memory budget of every check of the session (plan 38, MEM-07), or None.
        startup_doctor : bool
            Whether the start-up `doctor --offline` runs once per session (UIS-02); tests turn it off unless they
            test it.
        prefetch_tabs : bool
            Whether the lazy tabs are mounted in the background once the UI is idle (tests mount them on first show
            only).
        pool_warning : str | None
            Why the forkserver of the check workers could not start (`run_ui`, plan 26 section 5.3): the checks run
            serial; shown as a toast at first paint.
    """

    root: Path | None = None
    config_file: Path | None = None
    screen: UiScreen | None = None
    watch: bool = False
    theme: str | None = None
    mouse: bool = True
    monochrome: bool = False
    config_error: str | None = None
    pin_warning: str | None = None
    rulesets: tuple[str, ...] = ()
    no_suppressions: bool = False
    max_memory: str | None = None
    startup_doctor: bool = True
    prefetch_tabs: bool = True
    pool_warning: str | None = None
