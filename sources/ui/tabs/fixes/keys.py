from sources.ui.keymap import KeyBinding


# Scope of the Session sub-tab (ui/04 section 7.2).
SCOPE_SESSION: str = "fixes.session"

# Scope of the Journals sub-tab (ui/04 section 7.7).
SCOPE_JOURNALS: str = "fixes.journals"

# Scope of the full-screen diff view (ui/04 section 7.3).
SCOPE_DIFF: str = "fixes.diff"

# Keys of the fixes tab (scope "fixes", sub-tabs "fixes.<sub-tab>"); ui/04 sections 7.3, 7.6 and 7.7 (UIK-21, UIK-25).
KEYS: tuple[KeyBinding, ...] = (
    KeyBinding("fixes.accept", ("y", "space"), SCOPE_SESSION, "Accept the fix"),
    KeyBinding("fixes.skip", ("n",), SCOPE_SESSION, "Skip the fix"),
    KeyBinding("fixes.pending", ("u",), SCOPE_SESSION, "Back to pending", show=False),
    KeyBinding("fixes.accept_file", ("a",), SCOPE_SESSION, "Accept the rest of the file"),
    KeyBinding("fixes.accept_all", ("A",), SCOPE_SESSION, "Accept every pending fix"),
    KeyBinding("fixes.skip_file", ("z",), SCOPE_SESSION, "Skip the rest of the file", show=False),
    KeyBinding("fixes.skip_all", ("Z",), SCOPE_SESSION, "Skip every pending fix", show=False),
    KeyBinding("fixes.diff_accepted", ("d",), SCOPE_SESSION, "Diff of the accepted fixes"),
    KeyBinding("fixes.diff_all", ("D",), SCOPE_SESSION, "Diff of every safe fix (check --fix --diff)"),
    KeyBinding("fixes.apply", ("ctrl+s",), SCOPE_SESSION, "Apply the accepted fixes"),
    KeyBinding("fixes.rebuild", ("b",), SCOPE_SESSION, "Rebuild the session", show=False),
    KeyBinding("fixes.open_file", ("o",), SCOPE_SESSION, "Open the File screen at the fix", show=False),
    KeyBinding("fixes.previous_file", ("left_curly_bracket",), SCOPE_SESSION, "Previous file", show=False),
    KeyBinding("fixes.next_file", ("right_curly_bracket",), SCOPE_SESSION, "Next file", show=False),
    KeyBinding("fixes.fold", ("left",), SCOPE_SESSION, "Fold the file", show=False, palette=False),
    KeyBinding("fixes.unfold", ("right",), SCOPE_SESSION, "Unfold the file", show=False, palette=False),
    KeyBinding("fixes.rollback", ("u",), SCOPE_JOURNALS, "Roll back the journal"),
    KeyBinding("fixes.copy_command", ("c",), SCOPE_JOURNALS, "Copy the rollback command"),
    KeyBinding("fixes.copy_id", ("y",), SCOPE_JOURNALS, "Copy the journal id"),
    KeyBinding("fixes.file_diff", ("enter",), SCOPE_JOURNALS, "Diff of the file", show=False, palette=False),
    KeyBinding("fixes.diff_search", ("slash",), SCOPE_DIFF, "Search in the diff"),
    KeyBinding("fixes.diff_next_match", ("n",), SCOPE_DIFF, "Next match"),
    KeyBinding("fixes.diff_previous_file", ("left_curly_bracket",), SCOPE_DIFF, "Previous file"),
    KeyBinding("fixes.diff_next_file", ("right_curly_bracket",), SCOPE_DIFF, "Next file"),
    KeyBinding("fixes.diff_copy_hunk", ("y",), SCOPE_DIFF, "Copy the hunk"),
    KeyBinding("fixes.diff_save", ("ctrl+s",), SCOPE_DIFF, "Save the diff to a file"),
    KeyBinding("fixes.diff_close", ("q",), SCOPE_DIFF, "Close the diff", show=False, overrides_global=True),
)
