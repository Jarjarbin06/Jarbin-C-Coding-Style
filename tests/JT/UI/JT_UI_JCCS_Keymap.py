from jarbin_toolkit_jartest import Assertion, JarTest

from sources.ui.keymap import GLOBAL_KEYS, SCOPE_GLOBAL, KeyBinding, all_keys, conflicts, display_key, parse_custom_keys
from tests.JT.helpers import suite_exit_code


def JT_keymap_no_conflict() -> None:
    """
        No key is bound twice in a scope, and no screen key reuses a global key (UIN-02).

        Returns
        ----------
        None
            Nothing.
    """
    problems: list[str] = conflicts(all_keys())
    Assertion(not problems, "key conflicts: " + "; ".join(problems))


def JT_keymap_conflict_detected() -> None:
    """
        A screen key equal to a global key, and a key bound twice in a scope, are reported.

        Returns
        ----------
        None
            Nothing.
    """
    keymap: tuple[KeyBinding, ...] = (*GLOBAL_KEYS, KeyBinding("a.one", ("r",), "findings", "One"),
                                      KeyBinding("b.one", ("z",), "findings", "B"), KeyBinding("b.two", ("z",), "findings", "C"))
    problems: list[str] = conflicts(keymap)
    Assertion(any("global key of run" in problem for problem in problems), "screen key r not reported")
    Assertion(any("bound to b.one and b.two" in problem for problem in problems), "double binding not reported")


def JT_keymap_override_allowed() -> None:
    """
        A documented override (`Ctrl+C` in the console, UIE-08) is not a conflict.

        Returns
        ----------
        None
            Nothing.
    """
    keymap: tuple[KeyBinding, ...] = (*GLOBAL_KEYS, KeyBinding("console.interrupt", ("ctrl+c",), "console", "Cancel", overrides_global=True))
    Assertion(not conflicts(keymap), "documented override reported as a conflict")


def JT_keymap_every_tab_has_digit() -> None:
    """
        Each of the nine tabs has its digit key (UIC-04, ui/01 LIMIT on Ctrl+Tab).

        Returns
        ----------
        None
            Nothing.
    """
    digits: set[str] = {binding.keys[0] for binding in GLOBAL_KEYS if binding.action.startswith("tab_")}
    Assertion.eq(digits, {str(index) for index in range(9)}, "tab digits missing")


def JT_keymap_display() -> None:
    """
        Keys are shown in their printable form.

        Returns
        ----------
        None
            Nothing.
    """
    Assertion.eq(display_key("ctrl+p"), "Ctrl+P", "ctrl+p")
    Assertion.eq(display_key("question_mark"), "?", "question mark")
    Assertion.eq(display_key("R"), "R", "uppercase key")
    Assertion.eq(display_key("f5"), "F5", "function key")


def JT_keymap_custom_keys() -> None:
    """
        `[ui] keys` remaps a global action; unknown actions, malformed entries, screen keys and taken keys are
        warnings and keep the default (UIN-03).

        Returns
        ----------
        None
            Nothing.
    """
    keymap: tuple[KeyBinding, ...] = (*GLOBAL_KEYS, KeyBinding("findings.toggle", ("z",), "findings", "Toggle"))
    remapped, warnings = parse_custom_keys("run:f6, nothing:x, bad, quit:z, help:r", keymap)
    actions: dict[str, tuple[str, ...]] = {binding.action: binding.keys for binding in remapped if binding.scope == SCOPE_GLOBAL}
    Assertion.eq(actions["run"], ("f6",), "run not remapped")
    Assertion.eq(actions["quit"], ("ctrl+q",), "quit remapped onto a screen key")
    Assertion.eq(actions["help"], ("question_mark", "f1"), "help remapped onto the key of run")
    Assertion.eq(len(warnings), 4, f"warnings: {warnings}")


def JT_keymap_custom_keys_empty() -> None:
    """
        Without `[ui] keys`, the keymap is unchanged and there is no warning.

        Returns
        ----------
        None
            Nothing.
    """
    keymap: tuple[KeyBinding, ...] = all_keys()
    remapped, warnings = parse_custom_keys(None, keymap)
    Assertion(remapped == keymap and not warnings, "keymap changed without [ui] keys")


# ---------------------------------------------------------------------------
# Run
# ---------------------------------------------------------------------------

# Test group of sources/ui/keymap.py (ui/11 section 7.3).
JTT_JCCS_UI_Keymap: JarTest = JarTest()
JTT_JCCS_UI_Keymap.fetch()

if __name__ == "__main__":
    JTT_EXIT_CODE: int = JTT_JCCS_UI_Keymap.run()
    raise SystemExit(JTT_EXIT_CODE or suite_exit_code(JTT_JCCS_UI_Keymap))
