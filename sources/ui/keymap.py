from dataclasses import dataclass, replace
from importlib import import_module


# Scope of the keys valid on every screen (ui/01 section 3.1).
SCOPE_GLOBAL: str = "global"

# Scope of the keys of every list and table (ui/01 section 3.2).
SCOPE_LIST: str = "list"

# Tab packages, in tab order (ui/00 UIC-04); each has a `keys.py` with a `KEYS` tuple.
TAB_PACKAGES: tuple[str, ...] = ("projects", "overview", "findings", "rules", "insights", "fixes", "live", "project", "system")

# Overlay packages with their own keys (`sources/ui/overlays/<name>_keys.py`, KEYS tuple).
OVERLAY_KEY_MODULES: tuple[str, ...] = ("run_panel", "jobs", "console", "explain")

# Printable form of Textual key names (help, footer, palette).
KEY_DISPLAY: dict[str, str] = {
    "question_mark": "?", "colon": ":", "left_square_bracket": "[", "right_square_bracket": "]", "full_stop": ".",
    "slash": "/", "escape": "Esc", "enter": "Enter", "space": "Space", "tab": "Tab", "shift+tab": "Shift+Tab",
    "ctrl+tab": "Ctrl+Tab", "ctrl+shift+tab": "Ctrl+Shift+Tab", "pagedown": "PgDn", "pageup": "PgUp", "home": "Home",
    "end": "End", "up": "Up", "down": "Down", "left": "Left", "right": "Right", "delete": "Del", "comma": ",",
    "plus": "+", "minus": "-", "exclamation_mark": "!", "number_sign": "#", "asterisk": "*", "less_than_sign": "<",
    "greater_than_sign": ">", "equals_sign": "=", "left_curly_bracket": "{", "right_curly_bracket": "}", "shift+f10": "Shift+F10", "menu": "Menu",
}


@dataclass(frozen=True, slots=True)
class KeyBinding:
    """
        One binding of the keymap (ui/01 section 3.2: the keymap is data; help, footer and palette come from it).
        (dataclass)

        Attributes
        ----------
        action : str
            Action name (`run`, `tab_2`, `findings.toggle_major`); custom keys name it.
        keys : tuple[str, ...]
            Textual key names, first one shown.
        scope : str
            `global`, `list`, a tab id or an overlay name.
        description : str
            Short description (footer, help, palette).
        show : bool
            Whether the footer shows it.
        palette : bool
            Whether the command palette lists it.
        overrides_global : bool
            A documented exception to UIN-02: the key replaces a global key inside this scope (`Ctrl+C` cancels the
            command in the console, UIE-08).
    """

    action: str
    keys: tuple[str, ...]
    scope: str
    description: str
    show: bool = True
    palette: bool = True
    overrides_global: bool = False

    @property
    def display(self) -> str:
        """
            Printable form of the first key (`Ctrl+P`, `?`, `R`).

            Returns
            ----------
            str
                The key.
        """
        return display_key(self.keys[0]) if self.keys else ""


def display_key(key: str) -> str:
    """
        Printable form of a Textual key name.

        Parameters
        ----------
        key : str
            Key name (`ctrl+p`, `question_mark`, `R`).

        Returns
        ----------
        str
            The printable form.
    """
    if key in KEY_DISPLAY:
        return KEY_DISPLAY[key]
    parts: list[str] = key.split("+")
    if len(parts) > 1:
        return "+".join(part.capitalize() if len(part) > 1 else part.upper() for part in parts[:-1]) + "+" + (KEY_DISPLAY.get(parts[-1], parts[-1].upper() if len(parts[-1]) == 1 else parts[-1].capitalize()))
    return key.upper() if key.startswith("f") and key[1:].isdigit() else key


# Keys valid on every screen (ui/01 section 3.1).
GLOBAL_KEYS: tuple[KeyBinding, ...] = (
    *(KeyBinding(f"tab_{index}", (str(index),), SCOPE_GLOBAL, f"Go to {name.capitalize()}", show=False) for index, name in enumerate(TAB_PACKAGES)),
    KeyBinding("previous_subtab", ("left_square_bracket",), SCOPE_GLOBAL, "Previous sub-tab", show=False),
    KeyBinding("next_subtab", ("right_square_bracket",), SCOPE_GLOBAL, "Next sub-tab", show=False),
    KeyBinding("next_tab", ("ctrl+tab",), SCOPE_GLOBAL, "Next tab", show=False),
    KeyBinding("previous_tab", ("ctrl+shift+tab",), SCOPE_GLOBAL, "Previous tab", show=False),
    KeyBinding("run", ("r", "f5"), SCOPE_GLOBAL, "Run the check"),
    KeyBinding("run_panel", ("R",), SCOPE_GLOBAL, "Run options"),
    KeyBinding("toggle_live", ("w",), SCOPE_GLOBAL, "Toggle live mode", show=False),
    KeyBinding("console", ("colon",), SCOPE_GLOBAL, "Command console"),
    KeyBinding("jobs", ("J",), SCOPE_GLOBAL, "Jobs panel"),
    KeyBinding("notifications", ("N",), SCOPE_GLOBAL, "Notifications", show=False),
    KeyBinding("explain", ("E",), SCOPE_GLOBAL, "Explain a code"),
    KeyBinding("command_palette", ("ctrl+p",), SCOPE_GLOBAL, "Command palette", show=False),
    KeyBinding("help", ("question_mark", "f1"), SCOPE_GLOBAL, "Help"),
    KeyBinding("back", ("q", "escape"), SCOPE_GLOBAL, "Back"),
    KeyBinding("quit", ("ctrl+q",), SCOPE_GLOBAL, "Quit", show=False),
    KeyBinding("copy_or_quit", ("ctrl+c",), SCOPE_GLOBAL, "Copy the selection, or quit", show=False, palette=False),
    KeyBinding("suspend", ("ctrl+z",), SCOPE_GLOBAL, "Suspend to the shell", show=False),
    KeyBinding("redraw", ("ctrl+l",), SCOPE_GLOBAL, "Redraw", show=False),
    KeyBinding("reload", ("ctrl+r",), SCOPE_GLOBAL, "Reload the project", show=False),
)

# Keys of every list and table (ui/01 section 3.2); widgets implement them.
LIST_KEYS: tuple[KeyBinding, ...] = (
    KeyBinding("cursor_down", ("j", "down"), SCOPE_LIST, "Move down", show=False, palette=False),
    KeyBinding("cursor_up", ("k", "up"), SCOPE_LIST, "Move up", show=False, palette=False),
    KeyBinding("first", ("g", "home"), SCOPE_LIST, "First row", show=False, palette=False),
    KeyBinding("last", ("G", "end"), SCOPE_LIST, "Last row", show=False, palette=False),
    KeyBinding("half_page_down", ("ctrl+d",), SCOPE_LIST, "Half page down", show=False, palette=False),
    KeyBinding("half_page_up", ("ctrl+u",), SCOPE_LIST, "Half page up", show=False, palette=False),
    KeyBinding("page_down", ("pagedown",), SCOPE_LIST, "Page down", show=False, palette=False),
    KeyBinding("page_up", ("pageup",), SCOPE_LIST, "Page up", show=False, palette=False),
    KeyBinding("open", ("enter",), SCOPE_LIST, "Open", show=False, palette=False),
    KeyBinding("search", ("slash",), SCOPE_LIST, "Search", palette=False),
    KeyBinding("sort", ("s",), SCOPE_LIST, "Sort", show=False, palette=False),
    KeyBinding("reverse_sort", ("S",), SCOPE_LIST, "Reverse sort", show=False, palette=False),
    KeyBinding("mark", ("m",), SCOPE_LIST, "Mark the row", show=False, palette=False),
    KeyBinding("mark_all", ("ctrl+a",), SCOPE_LIST, "Mark all shown rows", show=False, palette=False),
    KeyBinding("copy_value", ("y",), SCOPE_LIST, "Copy", show=False, palette=False),
    KeyBinding("copy_row", ("Y",), SCOPE_LIST, "Copy the row", show=False, palette=False),
    KeyBinding("context_menu", ("full_stop", "shift+f10", "menu"), SCOPE_LIST, "Menu", show=False, palette=False),
    KeyBinding("clear_filters", ("x",), SCOPE_LIST, "Clear filters", show=False, palette=False),
)


def _module_keys(module: str) -> tuple[KeyBinding, ...]:
    """
        KEYS tuple of a module, empty when the module does not exist yet.

        Parameters
        ----------
        module : str
            Dotted module name.

        Returns
        ----------
        tuple[KeyBinding, ...]
            The bindings.
    """
    try:
        return tuple(getattr(import_module(module), "KEYS", ()))
    except ModuleNotFoundError as error:
        if error.name == module:
            return ()
        raise


def all_keys() -> tuple[KeyBinding, ...]:
    """
        Every binding: global, list, tabs and overlays.

        Returns
        ----------
        tuple[KeyBinding, ...]
            The keymap.
    """
    keys: list[KeyBinding] = [*GLOBAL_KEYS, *LIST_KEYS]
    for name in TAB_PACKAGES:
        keys.extend(_module_keys(f"sources.ui.tabs.{name}.keys"))
    for name in OVERLAY_KEY_MODULES:
        keys.extend(_module_keys(f"sources.ui.overlays.{name}_keys"))
    return tuple(keys)


def keys_of(scope: str, keymap: tuple[KeyBinding, ...] | None = None) -> tuple[KeyBinding, ...]:
    """
        Bindings of one scope.

        Parameters
        ----------
        scope : str
            The scope.
        keymap : tuple[KeyBinding, ...] | None
            Keymap to read (default: every binding).

        Returns
        ----------
        tuple[KeyBinding, ...]
            The bindings.
    """
    return tuple(binding for binding in (keymap if keymap is not None else all_keys()) if binding.scope == scope)


def conflicts(keymap: tuple[KeyBinding, ...]) -> list[str]:
    """
        Key conflicts (UIN-02): a key bound twice in one scope, or a screen key equal to a global key.

        Parameters
        ----------
        keymap : tuple[KeyBinding, ...]
            The keymap.

        Returns
        ----------
        list[str]
            One message per conflict.
    """
    problems: list[str] = []
    global_keys: dict[str, str] = {key: binding.action for binding in keymap if binding.scope == SCOPE_GLOBAL for key in binding.keys}
    seen: dict[tuple[str, str], str] = {}
    for binding in keymap:
        for key in binding.keys:
            owner: str | None = seen.get((binding.scope, key))
            if owner is not None and owner != binding.action:
                problems.append(f"{binding.scope}: {display_key(key)} is bound to {owner} and {binding.action}")
            seen[(binding.scope, key)] = binding.action
            if binding.scope != SCOPE_GLOBAL and key in global_keys and not binding.overrides_global:
                problems.append(f"{binding.scope}: {display_key(key)} of {binding.action} is the global key of {global_keys[key]}")
    return problems


def parse_custom_keys(text: str | None, keymap: tuple[KeyBinding, ...]) -> tuple[tuple[KeyBinding, ...], list[str]]:
    """
        Apply `[ui] keys` (UIN-03): `action:key` pairs separated by commas remap global actions. An unknown action,
        an empty key or a key of a screen binding is a warning and the default stays.

        Parameters
        ----------
        text : str | None
            The value of `[ui] keys`.
        keymap : tuple[KeyBinding, ...]
            The default keymap.

        Returns
        ----------
        tuple[tuple[KeyBinding, ...], list[str]]
            The keymap with the remaps, and the warnings.
    """
    if not text or not text.strip():
        return keymap, []
    warnings: list[str] = []
    actions: dict[str, KeyBinding] = {binding.action: binding for binding in keymap if binding.scope == SCOPE_GLOBAL}
    screen_keys: set[str] = {key for binding in keymap if binding.scope != SCOPE_GLOBAL for key in binding.keys}
    remaps: dict[str, str] = {}
    for entry in text.split(","):
        entry = entry.strip()
        if not entry:
            continue
        action, separator, key = entry.partition(":")
        action, key = action.strip(), key.strip().lower() if len(key.strip()) > 1 else key.strip()
        if not separator or not key:
            warnings.append(f"[ui] keys: '{entry}' ignored: expected action:key.")
        elif action not in actions:
            warnings.append(f"[ui] keys: unknown action '{action}' ignored.")
        elif key in screen_keys:
            warnings.append(f"[ui] keys: {display_key(key)} of '{action}' ignored: it is a screen key.")
        else:
            remaps[action] = key
    used: dict[str, str] = {key: binding.action for binding in keymap if binding.scope == SCOPE_GLOBAL for key in binding.keys}
    result: list[KeyBinding] = []
    for binding in keymap:
        if binding.scope == SCOPE_GLOBAL and binding.action in remaps:
            key = remaps[binding.action]
            if used.get(key, binding.action) != binding.action:
                warnings.append(f"[ui] keys: {display_key(key)} of '{binding.action}' ignored: it is the key of '{used[key]}'.")
                result.append(binding)
                continue
            result.append(replace(binding, keys=(key,)))
        else:
            result.append(binding)
    return tuple(result), warnings
