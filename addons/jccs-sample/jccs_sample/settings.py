"""
    Settings of the sample addon (plan 18, section 7.3): the validator of `[addon:sample]` that the manifest names in
    `validate_settings`. JCCS calls it with the typed values when the configuration of a project loads, so a bad value
    is a configuration error (exit 3) before any rule runs.
"""
from collections.abc import Mapping
from typing import Any

from jccs_sample.addon import ADDON
from jccs_sample.constants import DEFAULT_MAX_STATEMENTS, MAX_STATEMENTS_KEY
from jccs_sample.errors import SampleSettingsError


__all__ = ["validate_settings"]


def validate_settings(values: Mapping[str, Any]) -> None:
    """
        Validate the typed `[addon:sample]` values beyond their types: `max_statements` is a whole number of 1 or more.

        Parameters
        ----------
        values : Mapping[str, Any]
            Typed values (the defaults when the section is absent).

        Returns
        ----------
        None
            Nothing.

        Raises
        ----------
        SampleSettingsError
            `max_statements` is not a whole number of 1 or more (`sample:E0001`).
    """
    value: Any = values.get(MAX_STATEMENTS_KEY, DEFAULT_MAX_STATEMENTS)
    if isinstance(value, bool) or not isinstance(value, int) or value < 1:
        raise SampleSettingsError(f"[addon:{ADDON.name}] {MAX_STATEMENTS_KEY} = {value!r} is not a whole number of 1 or more.", SampleSettingsError.advice,
                                  key=MAX_STATEMENTS_KEY)
