"""
    Errors of the Python addon (plan 23, section 9). Each class inherits from a class of `jccs_api.errors`, carries a
    code `python:<id>` that `jccs explain` reads, and never uses the exit code of an outcome.
"""
import sys

from jccs_api.errors import ConfigError


__all__ = ["ModuleNameError", "TargetVersionError"]


class TargetVersionError(ConfigError):
    """
        `target_version` of `[addon:python]`, or the lower bound of `requires-python` in `pyproject.toml`, is not a
        Python version from 3.7 to the running interpreter, or `pyproject.toml` cannot be read.
        (ConfigError)

        Attributes
        ----------
        code : str
            `python:E0001`.
        advice : str
            How to fix the configuration.
    """

    code = "python:E0001"
    advice = f"Set target_version to 3.7 to {sys.version_info.major}.{sys.version_info.minor}, or fix requires-python."


class ModuleNameError(ConfigError):
    """
        An item of `known_first_party` or `known_third_party` of `[addon:python]` is not a dotted module name.
        (ConfigError)

        Attributes
        ----------
        code : str
            `python:E0002`.
        advice : str
            How to fix the configuration.
    """

    code = "python:E0002"
    advice = "Write top-level module names (mypkg)."
