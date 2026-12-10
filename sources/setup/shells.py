from collections.abc import Mapping
from pathlib import Path

from sources.enums import Shell


def home_of(env: Mapping[str, str]) -> Path | None:
    """
        Home directory of the user.

        Parameters
        ----------
        env : Mapping[str, str]
            Environment variables.

        Returns
        ----------
        Path | None
            `$HOME`, or None when it is not set.
    """
    home: str = env.get("HOME", "")
    return Path(home) if home else None


def login_shell(env: Mapping[str, str]) -> Shell | None:
    """
        Shell of the user, from `$SHELL`.

        Parameters
        ----------
        env : Mapping[str, str]
            Environment variables.

        Returns
        ----------
        Shell | None
            bash, zsh or fish, or None for another or no shell.
    """
    name: str = Path(env.get("SHELL", "")).name
    return next((shell for shell in Shell if shell.value == name), None)


def completion_candidates(shell: Shell, env: Mapping[str, str]) -> list[Path]:
    """
        Files where a completion script of a shell is looked for, in order (plan 16, section 4.4).

        Parameters
        ----------
        shell : Shell
            The shell.
        env : Mapping[str, str]
            Environment variables.

        Returns
        ----------
        list[Path]
            The candidate paths (user paths only when HOME is set).
    """
    home: Path | None = home_of(env)
    paths: list[Path] = []
    if shell is Shell.BASH:
        data: str = env.get("XDG_DATA_HOME", "") or (str(home / ".local" / "share") if home else "")
        if data:
            paths.append(Path(data) / "bash-completion" / "completions" / "jccs")
        paths.extend([Path("/usr/share/bash-completion/completions/jccs"), Path("/etc/bash_completion.d/jccs")])
    elif shell is Shell.ZSH:
        zdotdir: str = env.get("ZDOTDIR", "") or (str(home) if home else "")
        if zdotdir:
            paths.append(Path(zdotdir) / ".zfunc" / "_jccs")
        if home:
            paths.append(home / ".oh-my-zsh" / "custom" / "completions" / "_jccs")
        paths.extend([Path("/usr/local/share/zsh/site-functions/_jccs"), Path("/usr/share/zsh/site-functions/_jccs")])
    else:
        config: str = env.get("XDG_CONFIG_HOME", "") or (str(home / ".config") if home else "")
        if config:
            paths.append(Path(config) / "fish" / "completions" / "jccs.fish")
        paths.append(Path("/usr/share/fish/vendor_completions.d/jccs.fish"))
    return paths


def rc_file(shell: Shell, env: Mapping[str, str]) -> Path | None:
    """
        Start-up file of a shell.

        Parameters
        ----------
        shell : Shell
            The shell.
        env : Mapping[str, str]
            Environment variables.

        Returns
        ----------
        Path | None
            `~/.bashrc`, `${ZDOTDIR:-~}/.zshrc` or `${XDG_CONFIG_HOME:-~/.config}/fish/config.fish`; None without HOME.
    """
    home: Path | None = home_of(env)
    if shell is Shell.BASH:
        return home / ".bashrc" if home else None
    if shell is Shell.ZSH:
        zdotdir: str = env.get("ZDOTDIR", "") or (str(home) if home else "")
        return Path(zdotdir) / ".zshrc" if zdotdir else None
    config: str = env.get("XDG_CONFIG_HOME", "") or (str(home / ".config") if home else "")
    return Path(config) / "fish" / "config.fish" if config else None


def rc_mentions(shell: Shell, env: Mapping[str, str], text: str) -> bool:
    """
        Whether the start-up file of a shell holds a literal text (read-only).

        Parameters
        ----------
        shell : Shell
            The shell.
        env : Mapping[str, str]
            Environment variables.
        text : str
            Text looked for.

        Returns
        ----------
        bool
            True when the file exists and holds the text.
    """
    path: Path | None = rc_file(shell, env)
    if path is None:
        return False
    try:
        return text in path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return False
