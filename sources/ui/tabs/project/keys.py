from sources.ui.keymap import KeyBinding


# Scope of each sub-tab of the project tab (ui/08 sections 4 to 8).
SCOPE_CONFIGURATION: str = "project.configuration"
SCOPE_INIT: str = "project.init"
SCOPE_PRESETS: str = "project.presets"
SCOPE_MAINTENANCE: str = "project.maintenance"
SCOPE_PATHS: str = "project.paths"
SCOPE_ADDONS: str = "project.addons"

# Keys of the Configuration sub-tab (ui/08 section 4).
CONFIGURATION_KEYS: tuple[KeyBinding, ...] = (
    KeyBinding("project.configuration.save", ("ctrl+s",), SCOPE_CONFIGURATION, "Save (diff first)"),
    KeyBinding("project.configuration.revert", ("u",), SCOPE_CONFIGURATION, "Revert the unsaved changes"),
    KeyBinding("project.configuration.toggle_raw", ("t",), SCOPE_CONFIGURATION, "Raw or structured editor"),
    KeyBinding("project.configuration.diff", ("v",), SCOPE_CONFIGURATION, "Diff of the unsaved changes"),
    KeyBinding("project.configuration.switch_file", ("f",), SCOPE_CONFIGURATION, "Project or global file"),
    KeyBinding("project.configuration.choose_file", ("c",), SCOPE_CONFIGURATION, "Another configuration file (-c)"),
    KeyBinding("project.configuration.project_file", ("C",), SCOPE_CONFIGURATION, "Use the project file again", show=False),
    KeyBinding("project.configuration.undo", ("alt+z",), SCOPE_CONFIGURATION, "Undo"),
    KeyBinding("project.configuration.redo", ("alt+shift+z",), SCOPE_CONFIGURATION, "Redo", show=False),
    KeyBinding("project.configuration.edit_field", ("enter",), SCOPE_CONFIGURATION, "Edit the field", show=False),
    KeyBinding("project.configuration.unset_field", ("delete",), SCOPE_CONFIGURATION, "Unset the field, or remove the section", show=False),
    KeyBinding("project.configuration.add_rule", ("a",), SCOPE_CONFIGURATION, "Add a rule section", show=False),
    KeyBinding("project.configuration.add_override", ("o",), SCOPE_CONFIGURATION, "Add an override", show=False),
    KeyBinding("project.configuration.add_files", ("l",), SCOPE_CONFIGURATION, "Add a [files] glob (file language)", show=False),
    KeyBinding("project.configuration.move_up", ("alt+up",), SCOPE_CONFIGURATION, "Move the override up", show=False),
    KeyBinding("project.configuration.move_down", ("alt+down",), SCOPE_CONFIGURATION, "Move the override down", show=False),
    KeyBinding("project.configuration.test_glob", ("T",), SCOPE_CONFIGURATION, "Files the override glob matches", show=False),
    KeyBinding("project.configuration.limits_values", ("L",), SCOPE_CONFIGURATION, "Epitech TA values in [limits]", show=False),
    KeyBinding("project.configuration.upgrade", ("U",), SCOPE_CONFIGURATION, "Upgrade the schema version", show=False),
    KeyBinding("project.configuration.open_editor", ("e",), SCOPE_CONFIGURATION, "Open the file in $EDITOR", show=False),
)

# Keys of the Init sub-tab (ui/08 section 5).
INIT_KEYS: tuple[KeyBinding, ...] = (
    KeyBinding("project.init.next_step", ("alt+n",), SCOPE_INIT, "Next step"),
    KeyBinding("project.init.previous_step", ("alt+b",), SCOPE_INIT, "Previous step"),
    KeyBinding("project.init.apply", ("ctrl+s",), SCOPE_INIT, "Apply (Review step)"),
    KeyBinding("project.init.copy_command", ("y",), SCOPE_INIT, "Copy the command line"),
    KeyBinding("project.init.preview_mode", ("t",), SCOPE_INIT, "Preview: description or jccs.ini", show=False),
    *(KeyBinding(f"project.init.step_{index}", (f"alt+{index}",), SCOPE_INIT, f"Go to step {index}", show=False) for index in range(1, 8)),
)

# Keys of the Presets sub-tab (ui/08 section 6).
PRESETS_KEYS: tuple[KeyBinding, ...] = (
    KeyBinding("project.presets.view", ("enter",), SCOPE_PRESETS, "View the preset", show=False),
    KeyBinding("project.presets.new_preset", ("n",), SCOPE_PRESETS, "New global preset"),
    KeyBinding("project.presets.duplicate", ("c",), SCOPE_PRESETS, "Duplicate as a global preset"),
    KeyBinding("project.presets.edit", ("e",), SCOPE_PRESETS, "Edit the global preset"),
    KeyBinding("project.presets.delete", ("d",), SCOPE_PRESETS, "Delete the global preset"),
    KeyBinding("project.presets.apply", ("A",), SCOPE_PRESETS, "Apply to the project"),
    KeyBinding("project.presets.view_mode", ("t",), SCOPE_PRESETS, "Preset file, rendered or diff", show=False),
)

# Keys of the Maintenance sub-tab (ui/08 section 7).
MAINTENANCE_KEYS: tuple[KeyBinding, ...] = (
    KeyBinding("project.maintenance.clean", ("c",), SCOPE_MAINTENANCE, "Clean the generated state"),
    KeyBinding("project.maintenance.write_baseline", ("B",), SCOPE_MAINTENANCE, "Write the baseline of the known findings"),
    KeyBinding("project.maintenance.format", ("f",), SCOPE_MAINTENANCE, "Format the project (layout fixes, diff first)"),
    KeyBinding("project.maintenance.clean_all", ("C",), SCOPE_MAINTENANCE, "Back up and remove .JCCS"),
    KeyBinding("project.maintenance.restore", ("b",), SCOPE_MAINTENANCE, "Restore the latest backup"),
    KeyBinding("project.maintenance.delete_backups", ("d",), SCOPE_MAINTENANCE, "Delete the backups of the key"),
    KeyBinding("project.maintenance.delete_all_backups", ("D",), SCOPE_MAINTENANCE, "Delete every backup", show=False),
    KeyBinding("project.maintenance.toggle_scope", ("p",), SCOPE_MAINTENANCE, "This project only, or every backup", show=False),
)

# Keys of the Paths sub-tab (ui/08 section 8).
PATHS_KEYS: tuple[KeyBinding, ...] = (
    KeyBinding("project.paths.copy_path", ("y",), SCOPE_PATHS, "Copy the path"),
    KeyBinding("project.paths.open_path", ("o",), SCOPE_PATHS, "Open"),
    KeyBinding("project.paths.reveal", ("v",), SCOPE_PATHS, "Reveal in the file manager"),
    KeyBinding("project.paths.copy_all", ("P",), SCOPE_PATHS, "Copy all as --paths text"),
)

# Keys of the Addons sub-tab (ui/08 section 9; read-only: installing and enabling stay in the terminal and the
# Configuration editor).
ADDONS_KEYS: tuple[KeyBinding, ...] = (
    KeyBinding("project.addons.check", ("c",), SCOPE_ADDONS, "Check the addon (addons --check <name>)"),
    KeyBinding("project.addons.check_all", ("C",), SCOPE_ADDONS, "Check every addon (addons --check)"),
    KeyBinding("project.addons.copy_json", ("y",), SCOPE_ADDONS, "Copy as JSON (addons --json)"),
    KeyBinding("project.addons.copy_install", ("I",), SCOPE_ADDONS, "Copy the install command", show=False),
    KeyBinding("project.addons.test", ("t",), SCOPE_ADDONS, "Test the addon (addons --test <name>)"),
    KeyBinding("project.addons.test_all", ("T",), SCOPE_ADDONS, "Test every addon (addons --test)", show=False),
    KeyBinding("project.addons.rerun_failed", ("F",), SCOPE_ADDONS, "Rerun the failed addon tests", show=False),
    KeyBinding("project.addons.export_tests", ("X",), SCOPE_ADDONS, "Export the test report", show=False),
    KeyBinding("project.addons.enable", ("e",), SCOPE_ADDONS, "Enable the addon in the project ([addons] enable)"),
    KeyBinding("project.addons.disable", ("d",), SCOPE_ADDONS, "Disable the addon in the project"),
    KeyBinding("project.addons.settings", ("o",), SCOPE_ADDONS, "Settings of the addon ([addon:<name>])", show=False),
    KeyBinding("project.addons.machine_disable", ("D",), SCOPE_ADDONS, "Disable or enable the addon on this machine (global [addons] disable)", show=False),
)

# Keys of the project tab (scope "project.<sub-tab>").
KEYS: tuple[KeyBinding, ...] = (*CONFIGURATION_KEYS, *INIT_KEYS, *PRESETS_KEYS, *MAINTENANCE_KEYS, *PATHS_KEYS, *ADDONS_KEYS)
