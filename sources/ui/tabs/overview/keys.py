from sources.ui.keymap import KeyBinding


# Keys of the overview tab (scope "overview", ui/04 section 4); `r`, `R`, `w` and `E` are global keys.
KEYS: tuple[KeyBinding, ...] = (
    KeyBinding("overview.fix_all", ("f",), "overview", "Fix all safe fixes"),
    KeyBinding("overview.export", ("X",), "overview", "Export the report"),
)
