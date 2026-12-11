from sources.constants import CONSOLE_ONLY, WATCH_FLAGS, WATCH_SHARED_FLAGS
from sources.ui.controls import Control


# Control of each `watch` flag of its own (ui/00 section 4.3, ui/05 section 15).
_OWN: dict[str, tuple[str, str]] = {
    "interval": ("live.session.interval", "Live tab: Interval field, saved to [watch] with Ctrl+W"),
    "debounce": ("live.session.debounce", "Live tab: Debounce field, saved to [watch] with Ctrl+W"),
    "no_clear": (CONSOLE_ONLY, "Not applicable: the UI redraws; the console runs the text form"),
    "notify": ("live.notifications.toggle", "Live tab: Desktop notifications toggle"),
    "notify_on": ("live.notifications.when", "Live tab: When select of the notifications"),
    "on_change": ("live.hook", "Live tab: Hook command field with its confirmation"),
    "format": ("live.export.json", "Live tab: Export each run, JSON lines file (-f json); the text form is the Live tab itself"),
    "report": ("live.export.reports", "Live tab: Export each run, report targets FORMAT:PATH"),
}

# Commands and flags reached from the live tab (rows of ui/00 section 4.3): the command, its own flags, and the
# flags shared with `check`, which live runs take from the Run panel.
CONTROLS: tuple[Control, ...] = (
    Control("watch", None, "live", "Live tab (6), w starts and stops live mode"),
    *(Control("watch", flag.name, *_OWN[flag.name]) if flag.name in _OWN else
      Control("watch", flag.name, "run_panel", "Run panel: live runs use the run settings")
      for flag in WATCH_FLAGS if flag.name in _OWN or flag.name in WATCH_SHARED_FLAGS),
)
