from sources.constants import DISTRIBUTION_PREFIX


def install_command(name: str, target: object | None = None) -> str:
    """
        Command that installs an addon for the install method of the running JCCS (plan 18, section 3.2). JCCS never
        runs it. The portable archive holds no addon (plan 33, ARCH-07): the command installs JCCS from PyPI with it.

        Parameters
        ----------
        name : str
            Addon name.
        target : object | None
            `InstallTarget` of the running JCCS; None detects it.

        Returns
        ----------
        str
            The command.
    """
    from sources.constants import INSTALL_ROOT, INSTALLER_PIP, INSTALLER_PIPX, INSTALLER_UV, METHOD_ARCHIVE
    from sources.integrations.update.installers import METHOD_GIT, detect_install

    distribution: str = DISTRIBUTION_PREFIX + name
    if target is None:
        try:
            from sources.utils.build_info import collect_build_info

            target = detect_install(collect_build_info().source, INSTALL_ROOT)
        except (OSError, ValueError):
            return f"pip install {distribution}"
    method: str = getattr(target, "method", "")
    installer: str | None = getattr(target, "installer", None)
    location: object = getattr(target, "location", "")
    if method == METHOD_GIT:
        return f"uv pip install --python {location}/.venv/bin/python {distribution}"
    if installer == INSTALLER_PIPX:
        return f"pipx inject jarbin-c-coding-style {distribution}"
    if installer == INSTALLER_UV:
        return f"uv tool install --with {distribution} jarbin-c-coding-style"
    if installer == INSTALLER_PIP:
        return f"{location}/bin/python -m pip install {distribution}"
    if method == METHOD_ARCHIVE:
        return f"pipx install 'jarbin-c-coding-style[ui]' && pipx inject jarbin-c-coding-style {distribution} (the archive holds no addon)"
    return f"pip install {distribution}"
