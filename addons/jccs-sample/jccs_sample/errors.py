"""
    Errors of the sample addon (plan 18, section 9.1). Each class inherits from a class of `jccs_api.errors`, carries a
    code `sample:<id>` that `jccs explain` reads, and never uses the exit code of an outcome.
"""
from jccs_api.errors import ConfigError


__all__ = ["SampleSettingsError"]


class SampleSettingsError(ConfigError):
    """
        The `[addon:sample]` section of `.jccs.ini` holds a value the sample primitives cannot use.
        (ConfigError)

        Attributes
        ----------
        code : str
            `sample:E0001`.
        advice : str
            How to fix the configuration.
    """

    code = "sample:E0001"
    advice = "Set max_statements in [addon:sample] to a whole number of 1 or more."
