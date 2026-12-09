from dataclasses import dataclass
from importlib import import_module

from sources.cli.arguments import CommandSpec
from sources.ui.keymap import TAB_PACKAGES


# Marker of a control that only the command console offers (ui/00 UIC-07).
CONSOLE_ONLY: str = "console"

# Modules holding CONTROLS tuples besides the tabs (shell, overlays).
OTHER_CONTROL_MODULES: tuple[str, ...] = ("sources.ui.shell.controls", "sources.ui.overlays.run_panel_controls")


@dataclass(frozen=True, slots=True)
class Control:
    """
        Where a command or a flag of `jccs` lives in the UI (ui/00 section 4): one row of the coverage matrix, held
        as data so that the coverage gate can walk the command tree (UIC-05). Never imports Textual (UIQ-02).
        (dataclass)

        Attributes
        ----------
        command : str
            Command path (`check`, `rule`, empty for the global flags).
        flag : str | None
            Flag name (`fail_on`), None for the command itself.
        control : str
            Screen element (`findings.export`), or CONSOLE_ONLY.
        description : str
            Short description of the control.
    """

    command: str
    flag: str | None
    control: str
    description: str = ""


def _module_controls(module: str) -> tuple[Control, ...]:
    """
        CONTROLS tuple of a module, empty when the module does not exist yet.

        Parameters
        ----------
        module : str
            Dotted module name.

        Returns
        ----------
        tuple[Control, ...]
            The controls.
    """
    try:
        return tuple(getattr(import_module(module), "CONTROLS", ()))
    except ModuleNotFoundError as error:
        if error.name == module:
            return ()
        raise


def all_controls() -> tuple[Control, ...]:
    """
        Every control row: tabs, shell and overlays.

        Returns
        ----------
        tuple[Control, ...]
            The registry.
    """
    controls: list[Control] = []
    for name in TAB_PACKAGES:
        controls.extend(_module_controls(f"sources.ui.tabs.{name}.controls"))
    for module in OTHER_CONTROL_MODULES:
        controls.extend(_module_controls(module))
    return tuple(controls)


def missing_controls(root: CommandSpec, controls: tuple[Control, ...] | None = None) -> list[str]:
    """
        Commands and flags of the command tree without a control (the coverage gate, UIC-05). `jccs ui` itself and
        the help flags are not checked.

        Parameters
        ----------
        root : CommandSpec
            Root of the command tree.
        controls : tuple[Control, ...] | None
            Registry to check (default: every control).

        Returns
        ----------
        list[str]
            One `command --flag` entry per missing row.
    """
    registry: tuple[Control, ...] = controls if controls is not None else all_controls()
    covered: set[tuple[str, str | None]] = {(control.command, control.flag) for control in registry}
    missing: list[str] = []

    def walk(command: CommandSpec, path: str) -> None:
        if path == "ui":
            return
        if path and (path, None) not in covered:
            missing.append(path)
        for flag in command.flags:
            if flag.name in ("help", "usage") or (path and flag.inherited):
                continue
            if (path, flag.name) not in covered:
                missing.append(f"{path or root.name} {flag.long or flag.short}")
        for child in command.subcommands:
            walk(child, child.name if not path else f"{path} {child.name}")

    walk(root, "")
    return missing
