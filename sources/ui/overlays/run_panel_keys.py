from sources.ui.keymap import KeyBinding


# Keys of the run panel (scope "run_panel", ui/04 section 3.8). `F5` runs with the panel settings and keeps the panel
# open, `R` closes it: both replace their global meaning inside the panel (documented overrides, UIN-02).
KEYS: tuple[KeyBinding, ...] = (
    KeyBinding("run_panel.run", ("f5",), "run_panel", "Run with these settings", overrides_global=True),
    KeyBinding("run_panel.presets", ("f2",), "run_panel", "Presets menu"),
    KeyBinding("run_panel.save_preset", ("ctrl+s",), "run_panel", "Save as preset"),
    KeyBinding("run_panel.reset_field", ("f8",), "run_panel", "Reset the focused field"),
    KeyBinding("run_panel.reset_all", ("f9",), "run_panel", "Reset every field"),
    KeyBinding("run_panel.write_config", ("ctrl+w",), "run_panel", "Write to the configuration"),
    KeyBinding("run_panel.copy_command", ("y",), "run_panel", "Copy the command line"),
    KeyBinding("run_panel.close", ("R",), "run_panel", "Close the run panel", overrides_global=True),
    KeyBinding("run_panel.all_rules", ("plus",), "run_panel", "Rules: select every listed rule", show=False),
    KeyBinding("run_panel.no_rule", ("minus",), "run_panel", "Rules: select no rule", show=False),
    KeyBinding("run_panel.search_rules", ("slash",), "run_panel", "Rules: search", show=False),
)
