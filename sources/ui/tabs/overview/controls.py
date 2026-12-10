from sources.ui.controls import Control


# Commands and flags reached from the overview tab (rows of ui/00 section 4).
CONTROLS: tuple[Control, ...] = (
    Control("check", None, "overview.run", "Overview: the check runs at start, with r, F5 and the Run button"),
)
