from importlib import import_module
from types import MappingProxyType

from sources.subcommands.base import Command


# Implementation of each available subcommand, as "module:Class"; modules are imported only when the
# subcommand runs, so `--help` and `--version` never load the engine (plan 01, P8).
COMMANDS: MappingProxyType[str, str] = MappingProxyType({
    "check": "sources.subcommands.check.command:CheckCommand",
    "watch": "sources.subcommands.watch.command:WatchCommand",
    "format": "sources.subcommands.format.command:FormatCommand",
    "rule": "sources.subcommands.rule.command:RuleCommand",
    "info": "sources.subcommands.info.command:InfoCommand",
    "test": "sources.subcommands.test.command:TestCommand",
    "update": "sources.subcommands.update.command:UpdateCommand",
    "explain": "sources.subcommands.explain.command:ExplainCommand",
    "stats": "sources.subcommands.stats.command:StatsCommand",
    "score": "sources.subcommands.score.command:ScoreCommand",
    "history": "sources.subcommands.history.command:HistoryCommand",
    "doctor": "sources.subcommands.doctor.command:DoctorCommand",
    "init": "sources.subcommands.init.command:InitCommand",
    "prompt": "sources.subcommands.prompt.command:PromptCommand",
    "ui": "sources.subcommands.ui.command:UiCommand",
    "addons": "sources.subcommands.addons.command:AddonsCommand",
})


def load_command(name: str) -> Command | None:
    """
        Instantiate the implementation of a subcommand.

        Parameters
        ----------
        name : str
            Subcommand name.

        Returns
        ----------
        Command | None
            The command, or None when the subcommand is not implemented yet.
    """
    target: str | None = COMMANDS.get(name)
    if target is None:
        return None
    module_name, _, class_name = target.partition(":")
    command_class: type[Command] = getattr(import_module(module_name), class_name)
    return command_class()
