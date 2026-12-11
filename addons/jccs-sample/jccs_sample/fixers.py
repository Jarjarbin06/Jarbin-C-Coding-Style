"""
    Fixers of the sample addon (plan 21, section 6). Rule files name them `fix.kind = sample:lowercase_keyword`. A fixer
    returns edits and never writes; the frontend verifier accepts the result (only keyword case changed).
"""
from jccs_api.fixers import Edit, FixContext, Fixer
from jccs_sample.constants import KEYWORD_KIND
from jccs_sample.frontend import tokenize


__all__ = ["FIXERS", "LowercaseKeyword"]


class LowercaseKeyword(Fixer):
    """
        Write a keyword in lower case (`LET` -> `let`).
        (Fixer)

        Attributes
        ----------
        kind : str
            `lowercase_keyword`.
        description : str
            What the fix does.
        languages : tuple[str, ...]
            `sample` only.
    """

    kind = "lowercase_keyword"
    description = "Write the keyword in lower case."
    languages = ("sample",)

    def propose(self, context: FixContext) -> tuple[Edit, ...]:
        """
            Replace the keyword at the position of the diagnostic by its lower-case spelling.

            Parameters
            ----------
            context : FixContext
                File and diagnostic.

            Returns
            ----------
            tuple[Edit, ...]
                One edit, or none when no keyword starts at that position.
        """
        location = context.diagnostic.location
        for token in tokenize(context.source.text):
            if token.line == location.line and token.column == location.column and token.kind == KEYWORD_KIND:
                return (Edit(token.offset, token.offset + len(token.text), token.text.lower()),) if token.text != token.text.lower() else ()
        return ()


# Every fixer of the addon (the manifest `fixers` reference).
FIXERS: tuple[Fixer, ...] = (LowercaseKeyword(),)
