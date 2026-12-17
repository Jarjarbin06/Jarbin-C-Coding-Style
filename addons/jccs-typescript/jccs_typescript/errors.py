"""
    Errors of the TypeScript addon (plan 27, section 12.1). Each class inherits from a class of `jccs_api.errors`,
    carries a code `typescript:<id>` that `jccs explain` reads, and never uses the exit code of an outcome. Frontend bugs
    are not addon errors: a raise in a hook is `jccs/analysis-error`, printed with the `issues` URL of the manifest.

    `validate_settings` (the manifest settings validator) lives here too, and the internal exceptions of the parser
    (`ParseFailure`, `TooDeep`) and of the JSONC reader (`JsoncFailure`): they carry no code and never leave the
    frontend (the parser turns the region into an `error` node, `read_jsonc` into a `JsoncResult` with an error).
"""
from collections.abc import Mapping
from typing import Any

from jccs_api.errors import ConfigError
from jccs_typescript.constants import ENTRY_POINTS_KEY, TEST_FILES_KEY, TSCONFIG_KEY
from jccs_typescript.settings import entry_points_of, glob_problem, test_files_of, tsconfig_of, tsconfig_problem


__all__ = ["JsoncFailure", "ParseFailure", "TooDeep", "TsconfigError", "TypeScriptArgumentError", "TypeScriptSettingsError", "validate_settings"]


class TypeScriptSettingsError(ConfigError):
    """
        The `[addon:typescript]` section of `jccs.ini` holds a value the addon cannot use: a `tsconfig` path outside
        the project, or an invalid glob in `entry_points` or `test_files`. Raised by the settings validator of the
        manifest when the configuration loads, with the key it is about.
        (ConfigError)

        Attributes
        ----------
        code : str
            `typescript:E0001`.
        advice : str
            How to fix the configuration.
    """

    code = "typescript:E0001"
    advice = "Set tsconfig in [addon:typescript] to a path inside the project, and entry_points and test_files to relative globs."


class TypeScriptArgumentError(ConfigError):
    """
        A rule argument combination a primitive of the addon cannot use (`style = any` with a `forbid_prefix`, an
        unknown `check` value).
        (ConfigError)

        Attributes
        ----------
        code : str
            `typescript:E0002`.
        advice : str
            How to fix the rule arguments.
    """

    code = "typescript:E0002"
    advice = "Change the [rule:<id>] arguments named in the message: the primitive cannot use this combination."


class TsconfigError(ConfigError):
    """
        The tsconfig file named by `[addon:typescript] tsconfig` exists but cannot be read, even tolerantly. A missing
        default `tsconfig.json` is not an error.
        (ConfigError)

        Attributes
        ----------
        code : str
            `typescript:E0003`.
        advice : str
            How to fix the tsconfig file.
    """

    code = "typescript:E0003"
    advice = "Fix the JSON of the tsconfig file named in the message, or point tsconfig in [addon:typescript] to another file."


class ParseFailure(Exception):
    """
        Internal: the grammar cannot parse the tokens at the current position. Caught by the statement and member
        sequences, which turn the region into an `error` node, and by the speculative parses, which backtrack.
        (Exception)
    """


class TooDeep(ParseFailure):
    """
        Internal: the nesting is deeper than `MAX_DEPTH` of `jccs_typescript.constants`; never caught by a speculative
        parse.
        (ParseFailure)
    """


class JsoncFailure(Exception):
    """
        Internal: the JSONC reader (`jccs_typescript.jsonc`) stops at an offset with a message. Caught by `read_jsonc`,
        which turns it into a `JsoncResult` with a `JsoncError`; never raised to callers.
        (Exception)

        Attributes
        ----------
        message : str
            What is wrong.
        offset : int
            0-based offset.
    """

    def __init__(self, message: str, offset: int) -> None:
        """
            Build the failure.

            Parameters
            ----------
            message : str
                What is wrong.
            offset : int
                0-based offset.

            Returns
            ----------
            None
                Nothing.
        """
        super().__init__(message)
        self.message: str = message
        self.offset: int = offset


def validate_settings(values: Mapping[str, Any]) -> None:
    """
        Settings validator of the manifest: refuses the `[addon:typescript]` values the addon cannot use, when the
        configuration loads (plan 27, section 11.2). The error names its key, so that JCCS reports the line of that
        key (exit code 3).

        Parameters
        ----------
        values : Mapping[str, Any]
            Typed values of `[addon:typescript]`, defaults included.

        Returns
        ----------
        None
            Nothing.

        Raises
        ----------
        TypeScriptSettingsError
            `tsconfig` is outside the project, or a glob of `entry_points` or `test_files` is invalid
            (`typescript:E0001`).
    """
    path: str = tsconfig_of(values)
    problem: str | None = tsconfig_problem(path)
    if problem is not None:
        raise TypeScriptSettingsError(f"[addon:typescript] {TSCONFIG_KEY} = {path!r} {problem}.", TypeScriptSettingsError.advice, key=TSCONFIG_KEY)
    for key, globs in ((ENTRY_POINTS_KEY, entry_points_of(values)), (TEST_FILES_KEY, test_files_of(values))):
        for pattern in globs:
            problem = glob_problem(pattern)
            if problem is not None:
                raise TypeScriptSettingsError(f"[addon:typescript] {key}: the glob {pattern!r} {problem}.", TypeScriptSettingsError.advice, key=key)
