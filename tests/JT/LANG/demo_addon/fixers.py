"""
    Fixer of the test-only `demo` addon: a layout fix that the generic token verifier accepts.
"""
from jccs_api.fixers import Edit, FixContext, Fixer
from tests.JT.LANG.demo_addon.frontend import tokenize


class SqueezeSpaces(Fixer):
    """
        Replace a run of spaces between two tokens by one space.
        (Fixer)

        Attributes
        ----------
        kind : str
            `squeeze_spaces`.
        description : str
            What the fix does.
        languages : tuple[str, ...]
            `demo` only.
    """

    kind = "squeeze_spaces"
    description = "Use one space between two tokens."
    languages = ("demo",)

    def propose(self, context: FixContext) -> tuple[Edit, ...]:
        """
            Replace the whitespace token at the position of the diagnostic by one space.

            Parameters
            ----------
            context : FixContext
                File and diagnostic.

            Returns
            ----------
            tuple[Edit, ...]
                One edit, or none when no run of spaces starts there.
        """
        location = context.diagnostic.location
        for token in tokenize(context.source.text):
            if token.line == location.line and token.column == location.column and token.kind == "whitespace" and token.text != " ":
                return (Edit(token.offset, token.offset + len(token.text), " "),)
        return ()


# Every fixer of the addon.
FIXERS: tuple[Fixer, ...] = (SqueezeSpaces(),)
