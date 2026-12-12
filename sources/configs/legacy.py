from pathlib import Path

from sources.constants import CONFIG_FILE_NAME, LEGACY_CONFIG_FILE_NAME, PROJECT_DIRECTORY_NAME
from sources.errors.config import ProjectConfigError
from sources.errors.environment import ProjectEnvironmentError


# TODO: remove this module in 4.0.0, with LEGACY_CONFIG_FILE_NAME and its callers.

# Config files renamed by this process, in order, until `take_renamed_configs` reads them.
_renamed: list[Path] = []


def rename_legacy_config(directory: Path | None) -> Path | None:
    """
        Rename the project config file of JCCS 3.1.0 and older (`.JCCS/.jccs.ini`) to `.JCCS/jccs.ini`. Only the
        name changes: the content, the permissions and the schema version stay as they are. Called before any load
        of a project config file, until 4.0.0.

        Parameters
        ----------
        directory : Path | None
            JCCS directory (`<root>/.JCCS`), or a project root holding one; None does nothing.

        Returns
        ----------
        Path | None
            The renamed file, None when nothing was renamed.

        Raises
        ----------
        ProjectConfigError
            Both `.jccs.ini` and `jccs.ini` exist: JCCS does not choose between them.
        ProjectEnvironmentError
            The file cannot be renamed.
    """
    if directory is None:
        return None
    if directory.name != PROJECT_DIRECTORY_NAME and (directory / PROJECT_DIRECTORY_NAME).is_dir():
        directory = directory / PROJECT_DIRECTORY_NAME
    legacy: Path = directory / LEGACY_CONFIG_FILE_NAME
    if not legacy.is_file():
        return None
    target: Path = directory / CONFIG_FILE_NAME
    if target.exists() or target.is_symlink():
        raise ProjectConfigError(f"Both {LEGACY_CONFIG_FILE_NAME} and {CONFIG_FILE_NAME} exist in '{directory}'.",
                                 f"JCCS 3.2.0 reads {CONFIG_FILE_NAME} only: keep one file and delete {LEGACY_CONFIG_FILE_NAME}.", path=str(legacy))
    try:
        legacy.rename(target)
    except OSError as error:
        raise ProjectEnvironmentError(f"Cannot rename '{legacy}' to {CONFIG_FILE_NAME}: {error.strerror}.",
                                      f"Rename it yourself: mv {legacy} {target}") from None
    _renamed.append(target)
    return target


def take_renamed_configs() -> list[Path]:
    """
        Config files renamed by `rename_legacy_config` since the last call, and forget them.

        Returns
        ----------
        list[Path]
            The new paths, in rename order.
    """
    renamed: list[Path] = list(_renamed)
    _renamed.clear()
    return renamed


def current_config_path(config_file: Path) -> Path:
    """
        Path of a config file after the rename of `rename_legacy_config`: a `.jccs.ini` named on the command line
        (`--config .JCCS/.jccs.ini`, as in CI files written for JCCS 3.1.0) gives the renamed `jccs.ini` of the same
        directory. Any other path is returned as is, after the rename of its directory.

        Parameters
        ----------
        config_file : Path
            A config file path.

        Returns
        ----------
        Path
            The path to read.

        Raises
        ----------
        ProjectConfigError
            Both `.jccs.ini` and `jccs.ini` exist.
        ProjectEnvironmentError
            The file cannot be renamed.
    """
    if config_file.parent.name != PROJECT_DIRECTORY_NAME:
        return config_file
    rename_legacy_config(config_file.parent)
    if config_file.name == LEGACY_CONFIG_FILE_NAME and not config_file.exists():
        return config_file.with_name(CONFIG_FILE_NAME)
    return config_file
