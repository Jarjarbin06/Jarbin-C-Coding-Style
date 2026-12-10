from sources.ui.keymap import KeyBinding


# Keys of the Explain viewer (ui/06 section 10.5); `N`, `E`, `q` and `Escape` replace their global meaning inside it
# (the viewer is a modal: `E` and `q` close it, `N` jumps to the previous match), a documented exception to UIN-02.
KEYS: tuple[KeyBinding, ...] = (
    KeyBinding("explain.open_editor", ("enter",), "explain", "Open the rule editor"),
    KeyBinding("explain.examples_mode", ("v",), "explain", "Examples: first pair, all, hidden"),
    KeyBinding("explain.copy_json", ("c",), "explain", "Copy explain --json"),
    KeyBinding("explain.copy_text", ("Y",), "explain", "Copy the text"),
    KeyBinding("explain.copy_code", ("y",), "explain", "Copy the code"),
    KeyBinding("explain.open_link", ("o",), "explain", "Open the documentation link"),
    KeyBinding("explain.duplicate_rule", ("D",), "explain", "Duplicate as custom", show=False),
    KeyBinding("explain.next_match", ("n",), "explain", "Next match", show=False),
    KeyBinding("explain.previous_match", ("N",), "explain", "Previous match", show=False, overrides_global=True),
    KeyBinding("explain.close", ("escape", "E", "q"), "explain", "Close", overrides_global=True),
)
