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
    assert "".join(token.text for token in tokens) == SAMPLE_TEXT, "joining the tokens does not give the text back"
    assert all(SAMPLE_TEXT.startswith(token.text, token.offset) for token in tokens), "a token offset is wrong"
    assert [token.kind for token in tokens if token.text == "LET"] == ["keyword"], "LET is not a keyword"


def _settings_error() -> None:
    """
        An invalid `max_statements` raises the addon error `sample:E0001`.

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
    from jccs_sample.primitives import statement_limit

    assert statement_limit({}) == 20 and statement_limit({"max_statements": 3}) == 3, "statement_limit does not read the key"
    try:
        statement_limit({"max_statements": 0})
    except SampleSettingsError as error:
        assert error.code == "sample:E0001", f"unexpected code {error.code}"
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
