from sources.ui.keymap import KeyBinding


# Keys of the command console (ui/01 section 8, ui/10 UIE-08).
KEYS: tuple[KeyBinding, ...] = (
    KeyBinding("console.complete", ("tab",), "console", "Complete", show=False),
    KeyBinding("console.history_previous", ("up",), "console", "Previous line", show=False),
    KeyBinding("console.history_next", ("down",), "console", "Next line", show=False),
    KeyBinding("console.interrupt", ("ctrl+c",), "console", "Cancel the command", overrides_global=True),
    KeyBinding("console.end_input", ("ctrl+d",), "console", "End of input"),
    KeyBinding("console.save_output", ("ctrl+s",), "console", "Save output"),
    KeyBinding("console.search_output", ("ctrl+f",), "console", "Search output"),
)
