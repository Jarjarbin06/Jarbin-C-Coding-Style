from pathlib import Path
from typing import Any

from sources.cli.context import CommandArguments, ParsedArguments
from sources.configs.preset import AddonPresets, Preset, PresetListing, available_presets
from sources.constants import COMPLETION_LOADER, CONFIG_EDITED, CONFIG_FILE_NAME, NO_PRESET, PROJECT_DIRECTORY_NAME, UPDATE_NOTICE_SHELL
from sources.enums import ExitCode, HookKind, InitAction, Shell
from sources.errors.environment import ProjectEnvironmentError
from sources.errors.usage import UsageError
from sources.services import Services
from sources.setup.actions import Action, target_width
from sources.setup.addons import addon_presets
from sources.setup.hooks import git_top_level
from sources.setup.project_init import (
    InitChoices,
    InitContext,
    apply_init,
    build_actions,
    completion_actions,
    config_state,
    global_dir,
    initial_preset,
    load_rules,
    next_step,
    parent_project,
    prompt_loaded,
    refuse_edited,
    group_presets,
    render_presets,
    shown,
)
from sources.setup.shells import completion_candidates, home_of, login_shell, rc_mentions
from sources.setup.update_notice import apply_choice, describe_changes, read_global
from sources.setup.wizard import ask_choice, ask_yes_no


# Former private name of the completion planner, kept for the callers of this module (moved to sources/setup, UIJ-07).
_completion_actions = completion_actions


# Flags of `init` that set up a project: without them, the update notice flags do only their own step.
PROJECT_FLAGS: tuple[str, ...] = ("preset", "force", "hooks", "install_completion", "install_prompt", "gitignore", "no_gitignore")


def _choose(flags: CommandArguments, context: InitContext, state: str, preset: Preset | None, presets: tuple[AddonPresets, ...] = ()) -> InitChoices:
    """
        Every answer of `init` (SETUP-05, SETUP-06): flags first, then the wizard for what is left when stdin and
        stdout are terminals and `-y` is absent, then the defaults.

        Parameters
        ----------
        flags : CommandArguments
            Flags of the command.
        context : InitContext
            Context.
        state : str
            State of the existing configuration.
        preset : Preset | None
            Preset named by `--preset`, else the default preset (DEFAULT_PRESET); None for `none`.
        presets : tuple[AddonPresets, ...]
            Presets of the installed addons, offered after the vanilla ones (plan 18, section 11.7).

        Returns
        ----------
        InitChoices
            The choices.

        Raises
        ----------
        UsageError
            Too many invalid answers.
        KeyboardInterrupt
            End of input in the wizard.
    """
    services: Services = context.services
    gdir: Path | None = global_dir(services)
    write_config: bool = state != CONFIG_EDITED or context.force
    preset_chosen: bool = flags["preset"].is_called
    hooks: HookKind | None = HookKind(flags["hooks"].value) if flags["hooks"].is_called else None
    completion: bool | None = True if flags["install_completion"].is_called else None
    prompt: bool | None = True if flags["install_prompt"].is_called else None
    shell: Shell | None = login_shell(services.env)
    interactive: bool = not flags["yes"].is_called and services.is_tty(services.stdin) and services.is_tty(services.stdout)
    if interactive:
        services.stderr.write(f"jccs init: set up {context.root}\n")
        if write_config and not preset_chosen:
            valid: list[PresetListing] = [listing for listing in available_presets(gdir, presets) if listing.preset is not None]
            if valid:
                services.stderr.write("Presets:\n" + "".join(
                    f"{header}\n" + "".join(f"  {listing.name}: {listing.preset.summary}\n" for listing in group if listing.preset is not None)
                    for header, group in group_presets(valid)
                ))
                answer: str = ask_choice(services, "Preset", [NO_PRESET, *(listing.name for listing in valid)], preset.name if preset is not None else NO_PRESET)
                preset = next((listing.preset for listing in valid if listing.name == answer), None)
        if hooks is None:
            answers: list[str] = [HookKind.NONE.value, HookKind.GIT.value, HookKind.PRE_COMMIT.value] if context.top is not None else [HookKind.NONE.value, HookKind.PRE_COMMIT.value]
            hooks = HookKind(ask_choice(services, "Git hook", answers, HookKind.NONE.value))
        if completion is None and shell is not None and home_of(services.env) is not None and not rc_mentions(shell, services.env, COMPLETION_LOADER):
            target: str = shown(completion_candidates(shell, services.env)[0], context)
            completion = ask_yes_no(services, f"Install the {shell.value} completion in {target}?")
        if prompt is None and shell is not None and not prompt_loaded(shell, services.env):
            prompt = ask_yes_no(services, f"Show how to add JCCS to the {shell.value} prompt?")
    return InitChoices(write_config, preset, hooks or HookKind.NONE, bool(completion), bool(prompt), not flags["no_gitignore"].is_called)


def _update_notice(services: Services, install: bool, dry_run: bool, header: bool = True) -> ExitCode:
    """
        `--install-update-notice` and `--remove-update-notice` (plan 35, NOTICE-04): write or remove the block of the
        shell start-up files and store the choice in the global config; alone, `init` does nothing else.

        Parameters
        ----------
        services : Services
            Process seams.
        install : bool
            Whether the block is written (else removed).
        dry_run : bool
            Whether nothing is written.
        header : bool
            Whether the `jccs init` header line is printed (the flags alone).

        Returns
        ----------
        ExitCode
            OK.

        Raises
        ----------
        ProjectEnvironmentError
            A start-up file cannot be read or written.
    """
    try:
        changes: list[Any] = apply_choice(services, install, dry_run=dry_run)
    except OSError as error:
        raise ProjectEnvironmentError(f"Cannot change the shell start-up files: {error.strerror or error}.") from None
    lines: list[str] = describe_changes(changes)
    if header:
        services.stdout.write("jccs init: dry run, nothing is written.\n" if dry_run else "jccs init: update notice\n")
    if not lines:
        lines = ["update notice already in place" if install else "no update notice to remove"]
    services.stdout.write("".join(f"  {line}\n" for line in lines))
    return ExitCode.OK


def run_init(arguments: ParsedArguments, services: Services) -> ExitCode:
    """
        `jccs init`: set up a project (plan 16, section 3): `.JCCS/` with a configuration rendered from a preset,
        the root `.gitignore`, a git hook or a pre-commit entry, the shell completion and the prompt instructions.
        Every question comes first; then the steps are planned (refusals included) and applied in order, or only
        printed with `--dry-run`.

        Parameters
        ----------
        arguments : ParsedArguments
            Parsed command line.
        services : Services
            Process seams.

        Returns
        ----------
        ExitCode
            OK.

        Raises
        ----------
        UsageError
            `-r` is not a directory, `--preset` replaces an edited configuration without `--force`, or the wizard
            got too many invalid answers.
        PresetError
            The preset is invalid.
        ProjectEnvironmentError
            A step cannot be set up or written.
    """
    flags: CommandArguments = arguments.command
    presets: tuple[AddonPresets, ...] = addon_presets(services, no_addons=bool(arguments.value("no_addons")))
    if flags["list_presets"].is_called:
        gdir: Path | None = global_dir(services)
        services.stdout.write(render_presets(available_presets(gdir, presets), gdir))
        return ExitCode.OK
    notice: bool | None = True if flags["install_update_notice"].is_called else False if flags["remove_update_notice"].is_called else None
    if notice is not None and not any(flags[name].is_called for name in PROJECT_FLAGS):
        return _update_notice(services, notice, flags["dry_run"].is_called)
    root: Path = (services.cwd / Path(flags["root"].value)).resolve()
    if not root.is_dir():
        raise UsageError(f"'{root}' is not a directory.", "Give -r an existing directory.")
    rules: list[Any] = load_rules()
    config_path: Path = root / PROJECT_DIRECTORY_NAME / CONFIG_FILE_NAME
    state: str = config_state(config_path, rules, services.env, presets)
    preset: Preset | None = initial_preset(flags["preset"].value if flags["preset"].is_called else None, state, config_path, services, presets)
    refuse_edited(root, state, flags["preset"].is_called, flags["force"].is_called)
    parent: Path | None = parent_project(root)
    if parent is not None and not (root / PROJECT_DIRECTORY_NAME).is_dir():
        services.stderr.write(f"jccs: warning: a parent directory is already a JCCS project: {parent}; this creates a nested project\n")
    context: InitContext = InitContext(services, root, git_top_level(root, services.env), flags["force"].is_called, rules)
    choices: InitChoices = _choose(flags, context, state, preset, presets)
    actions, _ = build_actions(choices, state, context)
    dry_run: bool = flags["dry_run"].is_called
    width: int = target_width(actions)
    interactive: bool = not flags["yes"].is_called and services.is_tty(services.stdin) and services.is_tty(services.stdout)
    if notice is None and interactive and global_dir(services) is not None:
        current: str | None = read_global(services).update_notice
        notice = ask_yes_no(services, "Show update notices in new terminals?", default=current in (None, UPDATE_NOTICE_SHELL))
    if dry_run:
        services.stdout.write("jccs init: dry run, nothing is written.\n" + "".join(action.line(False, width) + "\n" for action in actions))
        if notice is not None:
            _update_notice(services, notice, True, header=False)
        return ExitCode.OK
    services.stdout.write(f"jccs init: {root}\n")
    printed: list[Action] = [action for action in actions if action.kind is InitAction.PRINT]

    def report(action: Action) -> None:
        """
            Print a step once done (instructions are kept for the next steps).

            Parameters
            ----------
            action : Action
                The step.

            Returns
            ----------
            None
                Nothing.
        """
        if action.kind is not InitAction.PRINT:
            services.stdout.write(action.line(True, width) + "\n")
            services.stdout.flush()

    apply_init(actions, report)
    if notice is not None:
        _update_notice(services, notice, False, header=False)
    lines: list[str] = ["", "Next steps:", *(next_step(action) for action in printed), "  Check the project: jccs check"]
    services.stdout.write("\n".join(lines) + "\n")
    return ExitCode.OK
