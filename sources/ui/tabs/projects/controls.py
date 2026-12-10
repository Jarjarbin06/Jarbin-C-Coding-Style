from sources.ui.controls import Control


# Commands and flags reached from the projects tab (rows of ui/00 section 4).
CONTROLS: tuple[Control, ...] = (
    Control("history", "projects", "projects.table", "Projects tab: the registry of history --projects merged with the recent list"),
)
