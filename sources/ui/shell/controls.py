from sources.ui.controls import Control


# Global flags handled by the shell itself (ui/00 section 4.1).
CONTROLS: tuple[Control, ...] = (
    Control("", "no_color", "shell.monochrome", "jccs ui --no-color and the Monochrome toggle"),
)
