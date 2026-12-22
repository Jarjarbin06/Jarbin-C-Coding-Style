from collections.abc import Mapping
from types import MappingProxyType
from typing import Any

from sources.outputs.terminal.layout import ascii_only


# Unicode symbol set of the UI (ui/03 section 3.10); every glyph is one cell wide.
UNICODE: MappingProxyType[str, str] = MappingProxyType({
    "fatal": "F", "major": "M", "minor": "m", "info": "i", "review": "?",
    "pass": "✔", "fail": "✘", "error": "!", "stale": "~", "warning": "!", "information": "i",
    "cursor": "▶", "marked": "●", "badge": "•", "live": "●",
    "sort_ascending": "▲", "sort_descending": "▼",
    "trend_up": "↑", "trend_down": "↓", "trend_flat": "→", "arrow": "→",
    "expand": "▸", "collapse": "▾", "tree_bar": "│", "tree_tee": "├─", "tree_last": "└─",
    "checked": "[x]", "unchecked": "[ ]", "mixed": "[-]", "radio_on": "(•)", "radio_off": "( )",
    "spinner": "⠋⠙⠹⠸⠼⠴⠦⠧⠇⠏", "sparkline": "▁▂▃▄▅▆▇█", "bar_fill": "█", "bar_rest": "░", "bar_eighths": "▏▎▍▌▋▊▉",
    "threshold": "┃", "ellipsis": "…", "separator": "│", "close": "✕", "step_pending": "○", "step_skipped": "–",
    "step_done": "✔", "step_failed": "✘", "stderr": "!", "update": "⬆",
})

# ASCII symbol set (same keys).
ASCII: MappingProxyType[str, str] = MappingProxyType({
    "fatal": "F", "major": "M", "minor": "m", "info": "i", "review": "?",
    "pass": "+", "fail": "x", "error": "!", "stale": "~", "warning": "!", "information": "i",
    "cursor": ">", "marked": "*", "badge": "*", "live": "*",
    "sort_ascending": "^", "sort_descending": "v",
    "trend_up": "^", "trend_down": "v", "trend_flat": "-", "arrow": "->",
    "expand": ">", "collapse": "v", "tree_bar": "|", "tree_tee": "|-", "tree_last": "`-",
    "checked": "[x]", "unchecked": "[ ]", "mixed": "[-]", "radio_on": "(*)", "radio_off": "( )",
    "spinner": "|/-\\", "sparkline": "_.-:=+*#", "bar_fill": "#", "bar_rest": ".", "bar_eighths": "",
    "threshold": "|", "ellipsis": "...", "separator": "|", "close": "x", "step_pending": "-", "step_skipped": "-",
    "step_done": "+", "step_failed": "x", "stderr": "!", "update": "^",
})


def choose_symbols(setting: str | None, stream: Any, env: Mapping[str, str]) -> MappingProxyType[str, str]:
    """
        Symbol set of the session (`[ui] symbols`, ui/03 UIV-10): `auto` picks ASCII when the output is not UTF-8 or
        TERM is `linux`.

        Parameters
        ----------
        setting : str | None
            `auto`, `unicode`, `ascii`, or None for auto.
        stream : Any
            Output stream.
        env : Mapping[str, str]
            Environment.

        Returns
        ----------
        MappingProxyType[str, str]
            The symbol set.
    """
    if setting == "unicode":
        return UNICODE
    if setting == "ascii":
        return ASCII
    if ascii_only(stream) or env.get("TERM") == "linux":
        return ASCII
    return UNICODE
