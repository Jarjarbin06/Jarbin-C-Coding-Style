from sources.ui.controls import Control


# Commands and flags reached from the project tab (rows of ui/00 sections 4.1 and 4.7).
CONTROLS: tuple[Control, ...] = (
    Control("", "paths", "project.paths", "Project > Paths: the rows of jccs --paths, then the global locations"),
    Control("", "clean", "project.maintenance.clean", "Project > Maintenance: Clean the generated state"),
    Control("", "clean_all", "project.maintenance.clean_all", "Project > Maintenance: Back up and remove .JCCS"),
    Control("", "restore", "project.maintenance.restore", "Project > Maintenance: backup list, Restore"),
    Control("", "clean_backups", "project.maintenance.delete_backups", "Project > Maintenance: delete the backups of one or every project"),
    Control("check", "config", "project.configuration.choose_file", "Project > Configuration: -c file picker, kept for the session (UIP-10)"),
    Control("init", None, "project.init", "Project > Init wizard"),
    Control("init", "root", "project.init.directory", "Init step 1: the directory"),
    Control("init", "preset", "project.init.preset", "Init step 2: a preset, a preset file or none"),
    Control("init", "list_presets", "project.presets", "Project > Presets and the Init preset list"),
    Control("init", "force", "project.init.force", "Init: the Replace it (--force) checkboxes of steps 2, 3 and 4"),
    Control("init", "hooks", "project.init.hooks", "Init step 3: none, git or pre-commit"),
    Control("init", "install_completion", "project.init.completion", "Init step 4: install the completion"),
    Control("init", "install_prompt", "project.init.prompt", "Init step 4: prompt instructions"),
    Control("init", "gitignore", "project.init.gitignore", "Init step 5: add the local state to .gitignore"),
    Control("init", "no_gitignore", "project.init.gitignore", "Init step 5 unchecked"),
    Control("init", "yes", "project.init", "Always passed: the wizard asked every question (UIJ-06)"),
    Control("init", "dry_run", "project.init.review", "Init step 6: review (dry run)"),
)
