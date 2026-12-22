from sources.ui.keymap import KeyBinding


# Scope of the File screen keys (a view of the Findings tab, ui/04 section 6.6).
SCOPE_FILE: str = "findings.file"

# Scope of the export dialog keys (ui/04 section 5.10).
SCOPE_EXPORT: str = "findings.export"

# Keys of the findings tab (scope "findings", ui/04 section 5.9). The minor toggle is `W`: `m` marks a row in every
# list (ui/01 section 3.2), so it cannot also toggle the minor findings.
KEYS: tuple[KeyBinding, ...] = (
    KeyBinding("findings.open", ("enter",), "findings", "Open the File screen at the row", show=False),
    KeyBinding("findings.explain_selected", ("e",), "findings", "Explain the selected code"),
    KeyBinding("findings.toggle_fatal", ("F",), "findings", "Show or hide fatal findings", show=False),
    KeyBinding("findings.toggle_major", ("M",), "findings", "Show or hide major findings", show=False),
    KeyBinding("findings.toggle_minor", ("W",), "findings", "Show or hide minor findings", show=False),
    KeyBinding("findings.toggle_info", ("i",), "findings", "Show or hide info findings", show=False),
    KeyBinding("findings.toggle_review", ("v",), "findings", "Show or hide review items", show=False),
    KeyBinding("findings.toggle_suppressed", ("u",), "findings", "Show or hide suppressed findings", show=False),
    KeyBinding("findings.toggle_known", ("K",), "findings", "Show or hide the known findings of the baseline", show=False),
    KeyBinding("findings.lower_min", ("less_than_sign",), "findings", "Lower the minimum severity", show=False),
    KeyBinding("findings.raise_min", ("greater_than_sign",), "findings", "Raise the minimum severity", show=False),
    KeyBinding("findings.toggle_new", ("n",), "findings", "New since the last full run"),
    KeyBinding("findings.cycle_group", ("b",), "findings", "Cycle the group mode"),
    KeyBinding("findings.set_top", ("t",), "findings", "Keep the N largest groups"),
    KeyBinding("findings.fold", ("space",), "findings", "Fold or unfold a group", show=False),
    KeyBinding("findings.fold_all", ("z",), "findings", "Fold every group", show=False),
    KeyBinding("findings.unfold_all", ("Z",), "findings", "Unfold every group", show=False),
    KeyBinding("findings.mark", ("m",), "findings", "Mark or unmark the row", show=False),
    KeyBinding("findings.mark_all", ("ctrl+a",), "findings", "Mark every shown row", show=False),
    KeyBinding("findings.fix", ("f",), "findings", "Fix the selection or the marked rows"),
    KeyBinding("findings.export", ("X",), "findings", "Export the report"),
    KeyBinding("findings.summary", ("equals_sign",), "findings", "Summary view"),
    KeyBinding("findings.clear_filters", ("x",), "findings", "Clear the view filters"),
    KeyBinding("findings.search", ("slash",), "findings", "Search field", show=False),
    KeyBinding("findings.copy_location", ("y",), "findings", "Copy the location", show=False),
    KeyBinding("findings.copy_row", ("Y",), "findings", "Copy the row", show=False),
    KeyBinding("findings.menu", ("full_stop",), "findings", "Context menu", show=False),
    KeyBinding("findings.sort", ("s",), "findings", "Cycle the sort column", show=False),
    KeyBinding("findings.reverse_sort", ("S",), "findings", "Reverse the sort", show=False),
    KeyBinding("file.next_diagnostic", ("n",), SCOPE_FILE, "Next diagnostic"),
    KeyBinding("file.previous_diagnostic", ("N",), SCOPE_FILE, "Previous diagnostic", overrides_global=True),
    KeyBinding("file.explain_selected", ("e",), SCOPE_FILE, "Explain the selected code"),
    KeyBinding("file.fix_preview", ("f",), SCOPE_FILE, "Fix preview of the file"),
    KeyBinding("file.open_editor", ("o",), SCOPE_FILE, "Open in the editor at the line"),
    KeyBinding("file.goto_line", ("ctrl+g",), SCOPE_FILE, "Go to line"),
    KeyBinding("file.search", ("slash",), SCOPE_FILE, "Search in the source"),
    KeyBinding("file.previous_file", ("left_curly_bracket",), SCOPE_FILE, "Previous file with findings", show=False),
    KeyBinding("file.next_file", ("right_curly_bracket",), SCOPE_FILE, "Next file with findings", show=False),
    KeyBinding("file.apply_filters", ("a",), SCOPE_FILE, "Apply the Findings filters to the list", show=False),
    KeyBinding("file.copy_location", ("y",), SCOPE_FILE, "Copy path:line:col", show=False),
    KeyBinding("file.copy_line", ("Y",), SCOPE_FILE, "Copy the source line", show=False),
    KeyBinding("file.menu", ("full_stop",), SCOPE_FILE, "Context menu", show=False),
    KeyBinding("file.splitter_left", ("ctrl+left",), SCOPE_FILE, "Move the splitter left", show=False),
    KeyBinding("file.splitter_right", ("ctrl+right",), SCOPE_FILE, "Move the splitter right", show=False),
    KeyBinding("file.cycle_pane", ("tab",), SCOPE_FILE, "Next pane", show=False, palette=False),
    KeyBinding("export.export", ("ctrl+s",), SCOPE_EXPORT, "Export"),
    KeyBinding("export.add_target", ("a", "ctrl+n"), SCOPE_EXPORT, "Add a target"),
    KeyBinding("export.remove_target", ("d", "ctrl+d"), SCOPE_EXPORT, "Remove the focused target"),
    KeyBinding("export.copy_command", ("y", "ctrl+y"), SCOPE_EXPORT, "Copy the command line"),
)
