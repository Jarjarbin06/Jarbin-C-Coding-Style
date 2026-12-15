from sources.diagnostics.suppression import UNUSED_SUPPRESSION_FIXER
from sources.fixers.base import COMMENTS_ONLY_PROOF, Fixer
from sources.fixers.model import Edit, FixContext


class RemoveUnusedSuppression(Fixer):
    """
        `jccs/unused-suppression` (plan 25, section 9.4): remove what an inline directive suppresses for nothing. The
        unused selectors leave the list (and the matching `ignore-end`); a directive left without selector goes with
        its comment (an own-line comment with its line, a trailing one with the spaces before it). The edits are
        planned by `sources/diagnostics/suppression.py` when it reports the directive, on the first unused selector of
        each directive, and carried in the diagnostic data; a comment that holds other text gets no fix. Unsafe: the
        directive may serve another configuration. The proof is `comments_only`.
        (Fixer)
    """

    kind = UNUSED_SUPPRESSION_FIXER
    description = "remove the unused suppression directive"
    languages = ("*",)
    proofs = (COMMENTS_ONLY_PROOF,)

    def propose(self, context: FixContext) -> tuple[Edit, ...]:
        """
            The edits planned for the directive of the diagnostic.

            Parameters
            ----------
            context : FixContext
                File and diagnostic (its `data["edits"]`: `[start, end, replacement]` offsets).

            Returns
            ----------
            tuple[Edit, ...]
                The edits (none when the diagnostic carries no plan or an offset is out of the file).
        """
        planned: object = context.diagnostic.data.get("edits")
        if not isinstance(planned, (list, tuple)):
            return ()
        size: int = len(context.source.text)
        edits: list[Edit] = []
        for item in planned:
            if not isinstance(item, (list, tuple)) or len(item) != 3:
                return ()
            start, end, replacement = item
            if not (isinstance(start, int) and isinstance(end, int) and isinstance(replacement, str)) or not 0 <= start <= end <= size:
                return ()
            edits.append(Edit(start, end, replacement))
        return tuple(sorted(edits, key=lambda edit: edit.start))
