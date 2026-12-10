from sources.ui.keymap import KeyBinding


# Keys of the jobs panel (ui/02 section 11); never a global key nor a list key (UIN-02).
KEYS: tuple[KeyBinding, ...] = (
    KeyBinding("jobs.show_log", ("enter",), "jobs", "Log"),
    KeyBinding("jobs.cancel_job", ("c",), "jobs", "Cancel"),
    KeyBinding("jobs.rerun_job", ("t",), "jobs", "Rerun"),
    KeyBinding("jobs.copy_command", ("y",), "jobs", "Copy command line"),
    KeyBinding("jobs.clear_finished", ("D",), "jobs", "Clear finished"),
)
