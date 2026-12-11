"""
    Errors of the C++ addon (plan 24, section 12.1). Each class inherits from a class of `jccs_api.errors`, carries a
    code `cpp:<id>` that `jccs explain` reads, and never uses the exit code of an outcome. Frontend bugs are not addon
    errors: a raise in a hook is `jccs/analysis-error`, printed with the `issues` URL of the manifest.
"""
from jccs_api.errors import ConfigError


__all__ = ["CppArgumentError", "CppSettingsError"]


class CppSettingsError(ConfigError):
    """
        The `[addon:cpp]` section of `.jccs.ini` holds a value the addon cannot use: `project_name` gives an empty
        identifier once its non-identifier characters are replaced, or `standard` is not a known C++ standard. Raised
        by the settings validator of the manifest when the configuration loads, with the key it is about.
        (ConfigError)

        Attributes
        ----------
        code : str
            `cpp:E0001`.
        advice : str
            How to fix the configuration.
    """

    code = "cpp:E0001"
    advice = "Set project_name in [addon:cpp] to a name with at least one letter or digit, or remove it to use the project directory name."


class CppArgumentError(ConfigError):
    """
        A rule argument combination a primitive of the addon cannot use (`style = any` with a `prefix`, an unknown
        placeholder in a pattern).
        (ConfigError)

        Attributes
        ----------
        code : str
            `cpp:E0002`.
        advice : str
            How to fix the rule arguments.
    """

    code = "cpp:E0002"
    advice = "Change the [rule:<id>] arguments named in the message: the primitive cannot use this combination."
