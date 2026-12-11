"""
    Self-test of the sample addon (plan 18, section 12.3): the cases `jccs addons --test sample` runs as
    `addons/sample/selftest/<id>`. They ship with the distribution (the `tests/` folder does not), so they check what an
    installed addon needs: here, the tokenizer and the settings error.
"""
from jccs_api.testing import SelfTestCase


__all__ = ["cases"]


# A sample file with every token kind.
SAMPLE_TEXT: str = "# greeting\nLET name = \"world\"\r\nprint name + 1\n\tend"


def _tokens_lossless() -> None:
    """
        The tokens of a file give the file back, with consistent offsets.

        Returns
        ----------
        None
            Nothing.

        Raises
        ----------
        AssertionError
            The tokenizer lost or moved text.
    """
    from jccs_sample.frontend import tokenize

    tokens = tokenize(SAMPLE_TEXT)
    # `if ... raise`, not `assert`: `python -O` strips assertions and the case would always pass.
    if "".join(token.text for token in tokens) != SAMPLE_TEXT:
        raise AssertionError("joining the tokens does not give the text back")
    if not all(SAMPLE_TEXT.startswith(token.text, token.offset) for token in tokens):
        raise AssertionError("a token offset is wrong")
    if [token.kind for token in tokens if token.text == "LET"] != ["keyword"]:
        raise AssertionError("LET is not a keyword")


def _settings_error() -> None:
    """
        `validate_settings` accepts a valid `max_statements` and refuses an invalid one with the addon error `sample:E0001`.

        Returns
        ----------
        None
            Nothing.

        Raises
        ----------
        AssertionError
            The error is not raised, or has another code.
    """
    from jccs_sample.errors import SampleSettingsError
    from jccs_sample.settings import validate_settings

    validate_settings({"max_statements": 3})
    try:
        validate_settings({"max_statements": 0})
    except SampleSettingsError as error:
        if error.code != "sample:E0001":
            raise AssertionError(f"unexpected code {error.code}")
        return
    raise AssertionError("max_statements = 0 is accepted")


def cases() -> tuple[SelfTestCase, ...]:
    """
        Self-test cases of the addon (the manifest `selftest` reference).

        Returns
        ----------
        tuple[SelfTestCase, ...]
            The cases.
    """
    return (
        SelfTestCase("tokens-lossless", "The tokenizer keeps every character of a file.", _tokens_lossless),
        SelfTestCase("settings-error", "An invalid max_statements raises sample:E0001.", _settings_error),
    )
