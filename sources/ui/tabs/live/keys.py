from sources.ui.keymap import KeyBinding


# Scope of the keys of the live tab.
SCOPE_LIVE: str = "live"

# Keys of the live tab (ui/05 section 13); `w` and `r` are global keys (ui/01).
KEYS: tuple[KeyBinding, ...] = (
    KeyBinding("live.pause", ("p",), SCOPE_LIVE, "Pause or resume live mode"),
    KeyBinding("live.details", ("enter",), SCOPE_LIVE, "Details of the selected run", show=False),
    KeyBinding("live.hook_output", ("h",), SCOPE_LIVE, "Show the hook output", show=False),
    KeyBinding("live.test_notification", ("t",), SCOPE_LIVE, "Send a test notification", show=False),
    KeyBinding("live.open", ("o",), SCOPE_LIVE, "Open the first new finding or changed file of the run", show=False),
    KeyBinding("live.copy_json", ("y",), SCOPE_LIVE, "Copy the JSON line of the run", show=False),
    KeyBinding("live.copy_command", ("Y",), SCOPE_LIVE, "Copy the equivalent jccs watch command"),
    KeyBinding("live.save_watch", ("ctrl+w",), SCOPE_LIVE, "Save the session values to [watch]"),
    KeyBinding("live.run_menu", ("full_stop", "shift+f10", "menu"), SCOPE_LIVE, "Menu of the selected run", show=False, palette=False),
)
