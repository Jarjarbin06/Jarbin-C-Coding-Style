from sources.ui.keymap import KeyBinding


# Keys of the projects tab (scope "projects", ui/08 section 2.3).
KEYS: tuple[KeyBinding, ...] = (
    KeyBinding("projects.open_selected", ("enter",), "projects", "Open the project", show=False),
    KeyBinding("projects.open_directory", ("a",), "projects", "Open a directory"),
    KeyBinding("projects.new_project", ("n",), "projects", "New project"),
    KeyBinding("projects.set_up", ("i",), "projects", "Set up the project (init)"),
    KeyBinding("projects.forget", ("d",), "projects", "Forget the history, or remove from the recent list"),
    KeyBinding("projects.forget_all", ("D",), "projects", "Forget every project", show=False),
    KeyBinding("projects.filter", ("slash",), "projects", "Filter by path or name"),
    KeyBinding("projects.missing_only", ("M",), "projects", "Show missing projects only", show=False),
    KeyBinding("projects.sort", ("s",), "projects", "Sort by the next column", show=False),
    KeyBinding("projects.reverse_sort", ("S",), "projects", "Reverse the sort", show=False),
    KeyBinding("projects.menu", ("full_stop",), "projects", "Menu", show=False),
)
