from sources.ui.controls import Control


# Global flags handled by the shell itself (ui/00 section 4.1).
CONTROLS: tuple[Control, ...] = (
    Control("", "no_color", "shell.monochrome", "jccs ui --no-color and the Monochrome toggle"),
    Control("", "no_addons", "shell.no_addons", "jccs ui --no-addons: every job of the session runs with JCCS_DISABLE_ADDONS=1"),
)
