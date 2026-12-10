"""
    Primitives of the sample addon (plan 21, section 4). Their kinds are bare: JCCS qualifies them with the addon name,
    so rule files write `kind = sample:keyword_case`. Primitives read the project through `project_view(run)` only.
"""
from collections.abc import Iterator, Mapping
from typing import Any

from jccs_api.primitives import CheckRun, Finding, Layer, Primitive, project_view, token_finding
from jccs_sample.addon import ADDON, DEFAULT_MAX_STATEMENTS
from jccs_sample.errors import SampleSettingsError
from jccs_sample.frontend import KEYWORD_KIND, SampleUnit, statements


__all__ = ["PRIMITIVES", "KeywordCase", "StatementCount", "statement_limit"]


# Key of `[addon:sample]` read by StatementCount.
MAX_STATEMENTS_KEY: str = "max_statements"


def statement_limit(settings: Mapping[str, Any]) -> int:
    """
        Most statements allowed in one file, from the `[addon:sample]` values of the project.

        Parameters
        ----------
        settings : Mapping[str, Any]
            Typed values of `[addon:sample]` (empty when the section is absent).

        Returns
        ----------
        int
            The limit (the key default when absent).

        Raises
        ----------
        SampleSettingsError
            The value is not a whole number of 1 or more.
    """
    value: Any = settings.get(MAX_STATEMENTS_KEY, DEFAULT_MAX_STATEMENTS)
    if isinstance(value, bool) or not isinstance(value, int) or value < 1:
        raise SampleSettingsError(f"[addon:{ADDON.name}] {MAX_STATEMENTS_KEY} = {value!r} is not a whole number of 1 or more.")
    return value


class KeywordCase(Primitive):
    """
        Keywords written in their canonical lower-case spelling (`LET` -> `let`).
        (Primitive)

        Attributes
        ----------
        kind : str
            `keyword_case`.
        layer : Layer
            TOKENS.
        languages : tuple[str, ...]
            `sample` only.
        data_keys : frozenset[str]
            `expected`: the canonical spelling.
        default_message : str
            Message when the check sets none.
    """

    kind = "keyword_case"
    layer = Layer.TOKENS
    languages = ("sample",)
    data_keys = frozenset({"expected"})
    default_message = "{code}: keyword '{name}' is written '{expected}'"

    def run(self, run: CheckRun) -> Iterator[Finding]:
        """
            Report every keyword token that is not lower-case.

            Parameters
            ----------
            run : CheckRun
                Project, files and parameters.

            Returns
            ----------
            Iterator[Finding]
                One finding per keyword.
        """
        view: Any = project_view(run)
        for source in run.files:
            unit: Any = view.unit(source.path)
            if not isinstance(unit, SampleUnit):
                continue
            for token in unit.tokens:
                if token.kind == KEYWORD_KIND and token.text != token.text.lower():
                    yield token_finding(source.path, token, value=token.text, data={"expected": token.text.lower()})


class StatementCount(Primitive):
    """
        Files with at most `max_statements` statements (`[addon:sample]` of `.jccs.ini`).
        (Primitive)

        Attributes
        ----------
        kind : str
            `statement_count`.
        layer : Layer
            TOKENS.
        languages : tuple[str, ...]
            `sample` only.
        default_message : str
            Message when the check sets none.
    """

    kind = "statement_count"
    layer = Layer.TOKENS
    languages = ("sample",)
    default_message = "{code}: {value} statements in the file (max {limit})"

    def run(self, run: CheckRun) -> Iterator[Finding]:
        """
            Report a file with too many statements, at its first statement over the limit.

            Parameters
            ----------
            run : CheckRun
                Project, files and parameters.

            Returns
            ----------
            Iterator[Finding]
                One finding per file over the limit.

            Raises
            ----------
            SampleSettingsError
                The configured limit is invalid (reported as an internal error of the addon).
        """
        view: Any = project_view(run)
        limit: int = statement_limit(view.settings(ADDON.name))
        for source in run.files:
            unit: Any = view.unit(source.path)
            if not isinstance(unit, SampleUnit):
                continue
            lines: tuple[int, ...] = statements(unit.tokens)
            if len(lines) > limit:
                yield Finding(source.path, lines[limit], 1, value=len(lines), limit=limit)


# Every primitive of the addon (the manifest `primitives` reference).
PRIMITIVES: tuple[Primitive, ...] = (KeywordCase(), StatementCount())
