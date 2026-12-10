from dataclasses import replace

from textual.theme import BUILTIN_THEMES, Theme

from sources.constants import UI_DEFAULT_THEME


# Colour roles of each JCCS theme (ui/03 section 3.2), in the order of the table.
_ROLES: tuple[str, ...] = (
    "background", "surface", "panel", "boost", "border", "text", "text-secondary", "text-muted", "text-disabled",
    "accent", "focus", "selection", "selection-text", "fatal", "major", "minor", "info", "review", "new", "fixed",
    "pass", "fail", "error", "limits-accepted", "limits-rejected", "diff-add", "diff-add-bg", "diff-remove",
    "diff-remove-bg", "warning", "success", "link",
)

# Values of the roles per JCCS theme (ui/03 section 3.2).
_VALUES: dict[str, tuple[str, ...]] = {
    "jccs-dark": (
        "#11151c", "#171c24", "#1e2530", "#2b3442", "#5d6b82", "#e6e9ef", "#b4bccb", "#8f99ab", "#6b778a",
        "#4fb3ff", "#4fb3ff", "#1b3350", "#e6e9ef", "#ff6ad5", "#ff6e64", "#f5c542", "#8fb0d6", "#2ec4b6", "#c3a6ff",
        "#56d364", "#56d364", "#ff6e64", "#ff9e64", "#56d364", "#ff6e64", "#7ee787", "#12301c", "#ff8b82", "#3b1618",
        "#f5c542", "#56d364", "#6cc4ff",
    ),
    "jccs-light": (
        "#f6f8fa", "#ffffff", "#eef1f5", "#e3e8ee", "#75818f", "#1f2328", "#424a53", "#5a636e", "#75818f",
        "#0a5fc2", "#0a5fc2", "#dbeafe", "#1f2328", "#a3168e", "#c4271e", "#7d5800", "#3e5a7a", "#0b6e66", "#6f3bc6",
        "#116329", "#116329", "#c4271e", "#b04700", "#116329", "#c4271e", "#116329", "#dafbe1", "#a40e26", "#ffebe9",
        "#7d5800", "#116329", "#0550ae",
    ),
    "jccs-high-contrast": (
        "#000000", "#000000", "#0d0d0d", "#1a1a1a", "#ffffff", "#ffffff", "#ffffff", "#d9d9d9", "#a6a6a6",
        "#ffff00", "#ffff00", "#ffff00", "#000000", "#ff8cff", "#ff8080", "#ffd75f", "#9cd3ff", "#00ffff", "#d7afff",
        "#5fff87", "#5fff87", "#ff8080", "#ffaf5f", "#5fff87", "#ff8080", "#5fff87", "#002a00", "#ff8c8c", "#3a0000",
        "#ffd75f", "#5fff87", "#9cd3ff",
    ),
}

# Whether each JCCS theme is dark.
_DARK: dict[str, bool] = {"jccs-dark": True, "jccs-light": False, "jccs-high-contrast": True}

# Name of the 16-colour JCCS theme (ui/03 UIV-06).
ANSI_THEME: str = "jccs-ansi"


def _jccs_theme(name: str) -> Theme:
    """
        Build a JCCS theme from its role values (ui/03 section 3.3).

        Parameters
        ----------
        name : str
            `jccs-dark`, `jccs-light` or `jccs-high-contrast`.

        Returns
        ----------
        Theme
            The Textual theme.
    """
    role: dict[str, str] = dict(zip(_ROLES, _VALUES[name], strict=True))
    variables: dict[str, str] = {f"jccs-{key}": value for key, value in role.items() if key not in ("background", "surface", "panel", "boost", "text")}
    variables.update({
        "jccs-text": role["text"],
        "text-muted": role["text-muted"],
        "text-disabled": role["text-disabled"],
        "border": role["focus"],
        "border-blurred": role["border"],
        "block-cursor-background": role["selection"],
        "block-cursor-foreground": role["selection-text"],
        "block-cursor-text-style": "bold",
        "block-cursor-blurred-background": role["boost"],
        "block-hover-background": role["boost"],
        "input-selection-background": role["selection"],
        "footer-key-foreground": role["accent"],
        "scrollbar": role["border"],
        "scrollbar-hover": role["text-muted"],
        "scrollbar-active": role["accent"],
        "link-color": role["link"],
        "link-style": "underline",
    })
    return Theme(
        name=name, primary=role["accent"], secondary=role["review"], accent=role["accent"], warning=role["warning"],
        error=role["fail"], success=role["pass"], foreground=role["text"], background=role["background"],
        surface=role["surface"], panel=role["panel"], boost=role["boost"], dark=_DARK[name], variables=variables,
    )


def derived_variables(theme: Theme) -> dict[str, str]:
    """
        `jccs-*` variables of a theme that does not define them, derived from its own fields (ui/03 UIV-05).

        Parameters
        ----------
        theme : Theme
            A Textual theme.

        Returns
        ----------
        dict[str, str]
            The variables.
    """
    colors: dict[str, str] = theme.to_color_system().generate()
    colors.update(theme.variables)
    error: str = colors["error"]
    success: str = colors["success"]
    warning: str = colors["warning"]
    accent: str = colors["accent"]
    return {
        "jccs-fatal": error, "jccs-major": error, "jccs-fail": error, "jccs-limits-rejected": error, "jccs-error": error,
        "jccs-minor": warning, "jccs-warning": warning, "jccs-info": colors["primary"], "jccs-review": colors["secondary"],
        "jccs-new": accent, "jccs-fixed": success, "jccs-pass": success, "jccs-success": success,
        "jccs-limits-accepted": success, "jccs-diff-add": success, "jccs-diff-add-bg": colors.get("success-muted", "transparent"),
        "jccs-diff-remove": error, "jccs-diff-remove-bg": colors.get("error-muted", "transparent"),
        "jccs-accent": accent, "jccs-focus": accent, "jccs-link": accent,
        "jccs-selection": colors["block-cursor-background"], "jccs-selection-text": colors["block-cursor-foreground"],
        "jccs-border": colors["border-blurred"], "jccs-text": colors["foreground"], "jccs-text-secondary": colors["foreground"],
        "jccs-text-muted": colors["text-muted"], "jccs-text-disabled": colors["text-disabled"],
    }


def _ansi_theme() -> Theme:
    """
        `jccs-ansi`: the 16-colour theme, ANSI colour names so the terminal palette decides (ui/03 UIV-06).

        Returns
        ----------
        Theme
            The theme.
    """
    base: Theme = BUILTIN_THEMES["ansi-dark"]
    variables: dict[str, str] = dict(base.variables)
    variables.update({
        "jccs-fatal": "ansi_bright_magenta", "jccs-major": "ansi_bright_red", "jccs-minor": "ansi_yellow",
        "jccs-info": "ansi_blue", "jccs-review": "ansi_cyan", "jccs-new": "ansi_magenta", "jccs-fixed": "ansi_green",
        "jccs-pass": "ansi_green", "jccs-fail": "ansi_red", "jccs-error": "ansi_bright_red",
        "jccs-limits-accepted": "ansi_green", "jccs-limits-rejected": "ansi_red", "jccs-diff-add": "ansi_green",
        "jccs-diff-add-bg": "ansi_default", "jccs-diff-remove": "ansi_red", "jccs-diff-remove-bg": "ansi_default",
        "jccs-warning": "ansi_yellow", "jccs-success": "ansi_green", "jccs-link": "ansi_bright_blue",
        "jccs-accent": "ansi_bright_blue", "jccs-focus": "ansi_bright_blue", "jccs-selection": "ansi_white",
        "jccs-selection-text": "ansi_black", "jccs-border": "ansi_bright_black", "jccs-text": "ansi_default",
        "jccs-text-secondary": "ansi_default", "jccs-text-muted": "ansi_bright_black", "jccs-text-disabled": "ansi_bright_black",
    })
    return replace(base, name=ANSI_THEME, variables=variables)


def all_themes() -> list[Theme]:
    """
        Every theme `jccs ui` registers: the JCCS themes, `jccs-ansi`, and each Textual built-in theme with the
        derived `jccs-*` variables (plan 17 UI-11).

        Returns
        ----------
        list[Theme]
            The themes.
    """
    themes: list[Theme] = [_jccs_theme(name) for name in _VALUES]
    themes.append(_ansi_theme())
    for theme in BUILTIN_THEMES.values():
        variables: dict[str, str] = derived_variables(theme)
        variables.update(theme.variables)
        themes.append(replace(theme, variables=variables))
    return themes


def theme_names() -> tuple[str, ...]:
    """
        Names accepted by `--theme` and `[ui] theme`.

        Returns
        ----------
        tuple[str, ...]
            JCCS themes first, then the Textual ones.
    """
    return tuple(theme.name for theme in all_themes())


def resolve_theme(flag: str | None, setting: str | None) -> tuple[str, str | None]:
    """
        Theme of the session: `--theme`, else `[ui] theme`, else the default (plan 17 section 8.1). An unknown
        `[ui] theme` is a warning (ui/10 E22).

        Parameters
        ----------
        flag : str | None
            `--theme` (already validated).
        setting : str | None
            `[ui] theme`.

        Returns
        ----------
        tuple[str, str | None]
            The theme name and a warning.
    """
    if flag:
        return flag, None
    if setting and setting not in theme_names():
        return UI_DEFAULT_THEME, f"[ui] theme ignored: unknown theme '{setting}'. The default is used."
    return setting or UI_DEFAULT_THEME, None
