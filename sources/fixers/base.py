from abc import ABC, abstractmethod

from sources.analysis.source import Line
from sources.analysis.tokens import Token
from sources.analysis.unit import CUnit
from sources.constants import BREAK_KINDS
from sources.enums import TokenKind
from sources.fixers.model import Edit, FixContext
from sources.fixers.verify import stream_proof


# Name of the proof of the fixers that declare `proves_comments_only` without naming their proofs.
COMMENTS_ONLY_PROOF: str = "comments_only"

# Name recorded on a fallback fix that passed `Fixer.fallback_proof` (plan 28, C4).
FALLBACK_PROOF: str = "fallback_proof"

# Name of the default proof of a safe fix, which every verifier checks: it needs no per-fix check.
WHITESPACE_PROOF: str = "whitespace_only"


class Fixer(ABC):
    """
        Turns one diagnostic into edits (plan 07). Fixers are pure: they read the file and return edits, never
        write. Returning no edit means the diagnostic cannot be fixed mechanically (e.g. a comment in the way).
        (ABC)

        Attributes
        ----------
        kind : str
            Name used in `fix.kind`.
        description : str
            What the fix does (shown in reports and diffs).
        languages : tuple[str, ...]
            Languages whose files the fixer can fix (`*`: every language; plan 21, REG-11). Empty means the languages
            of the addon that declares it (every language for an addon without one); vanilla fixers name theirs. A
            check whose `fix.kind` names a fixer that does not accept the rule's language is refused at load.
        proves_comments_only : bool
            Whether the fixer itself proves that its edits change comments and layout only (the documentation
            templates); its fixes are then also accepted in a language without a `Verifier` (Make), whose files are
            otherwise never changed by a fix. Kept for compatibility: it stands for `proofs = ("comments_only",)`.
        proofs : tuple[str, ...]
            Named proofs its edits pass (plan 28, C2), checked on each fix alone by `proof` before the fix is proposed
            (unsafe fixes, and safe fixes with a proof other than `whitespace_only`). The C stream proofs are
            `sources/fixers/verify.py:STREAM_PROOFS`; the verifier of C also accepts a batch of safe fixes under them
            ("safe with proof"). A fix of a language without a `Verifier` is accepted only with a proof.
    """

    kind: str = ""
    description: str = ""
    languages: tuple[str, ...] = ()
    proves_comments_only: bool = False
    proofs: tuple[str, ...] = ()

    @abstractmethod
    def propose(self, context: FixContext) -> tuple[Edit, ...]:
        """
            Compute the edits resolving the diagnostic of the context.

            Parameters
            ----------
            context : FixContext
                File, diagnostic and check parameters.

            Returns
            ----------
            tuple[Edit, ...]
                The edits (empty when the diagnostic cannot be fixed).
        """

    def declared_proofs(self) -> tuple[str, ...]:
        """
            Named proofs of the fixer: `proofs`, or `comments_only` for a fixer that only sets `proves_comments_only`.

            Returns
            ----------
            tuple[str, ...]
                The names (empty: the verifier of the language is the only proof).
        """
        if self.proofs:
            return self.proofs
        return (COMMENTS_ONLY_PROOF,) if self.proves_comments_only else ()

    def proof(self, context: FixContext, after: str) -> bool:
        """
            Per-fix proof hook (plan 28, C2): whether the edits of one fix, applied alone, pass the proofs of the fixer.
            The engine calls it on every unsafe fix and every safe fix with a proof other than `whitespace_only`, and
            does not propose a fix that fails. Default: the C stream proofs of `declared_proofs` on a C file (True
            without a declared proof, and for a file of another language, whose fixer overrides this method to prove
            its edits). A fixer with a proof that is not a stream normalisation overrides it.

            Parameters
            ----------
            context : FixContext
                File (text before the fix), diagnostic and check parameters.
            after : str
                Text of the file with the edits of the fix applied.

            Returns
            ----------
            bool
                True when the proof holds.
        """
        names: tuple[str, ...] = self.declared_proofs()
        if not names or names == (WHITESPACE_PROOF,) or context.unit is None:
            return True
        return stream_proof(context.source.text, after, names)

    def fallback(self, context: FixContext) -> tuple[Edit, ...]:
        """
            Unsafe fallback of a fixer of a `fix = safe` check (plan 28, C4): edits proposed only with
            `--unsafe-fixes`, when `propose` found no safe edit. The fix then carries the `unsafe` applicability.
            Default: none.

            Parameters
            ----------
            context : FixContext
                File, diagnostic and check parameters.

            Returns
            ----------
            tuple[Edit, ...]
                The edits (empty: no fallback).
        """
        return ()

    def fallback_proof(self, context: FixContext, after: str) -> bool:
        """
            Per-fix proof of a fallback fix (plan 28, C2 and C4), checked before it is proposed. Default: False, so a
            fallback is never proposed without a proof of its own (FIXES-02): a fixer with a fallback overrides it.

            Parameters
            ----------
            context : FixContext
                File (text before the fix), diagnostic and check parameters.
            after : str
                Text of the file with the fallback edits applied.

            Returns
            ----------
            bool
                True when the proof holds.
        """
        return False


def leading_whitespace(line: Line) -> str:
    """
        Leading spaces and tabs of a line.

        Parameters
        ----------
        line : Line
            The line.

        Returns
        ----------
        str
            The whitespace.
    """
    return line.text[:len(line.text) - len(line.text.lstrip(" \t"))]


def delete_line(line: Line) -> Edit:
    """
        Edit removing a whole line with its end of line.

        Parameters
        ----------
        line : Line
            The line.

        Returns
        ----------
        Edit
            The edit.
    """
    return Edit(line.start, line.end + len(line.eol), "")


def token_at(unit: CUnit, line: int, column: int, *, whitespace: bool = False) -> Token | None:
    """
        Token starting at a position (the position of a diagnostic).

        Parameters
        ----------
        unit : CUnit
            The file.
        line : int
            1-based line.
        column : int
            1-based column.
        whitespace : bool
            Whether a whitespace token is looked for (otherwise whitespace is skipped).

        Returns
        ----------
        Token | None
            The token, or None.
    """
    for token in unit.tokens_on_line(line):
        if token.column == column and (token.kind is TokenKind.WHITESPACE) == whitespace:
            return token
    return None


def token_end(token: Token) -> int:
    """
        Offset just after a token.

        Parameters
        ----------
        token : Token
            The token.

        Returns
        ----------
        int
            The offset.
    """
    return token.offset + len(token.text)


def set_gap_before(unit: CUnit, token: Token, wanted: str) -> Edit | None:
    """
        Edit setting the whitespace between a token and the previous token of its line. Nothing is done at the
        start of a line (that is indentation) or when the gap is already right.

        Parameters
        ----------
        unit : CUnit
            The file.
        token : Token
            The token.
        wanted : str
            Whitespace wanted ("" to attach).

        Returns
        ----------
        Edit | None
            The edit, or None when nothing can or must change.
    """
    tokens: tuple[Token, ...] = unit.tokens
    index: int = token.index - 1
    if index < 0 or tokens[index].kind in BREAK_KINDS:
        return None
    previous: Token = tokens[index]
    if previous.kind is TokenKind.WHITESPACE:
        if index == 0 or tokens[index - 1].kind in BREAK_KINDS or previous.text == wanted:
            return None
        return Edit(previous.offset, token_end(previous), wanted)
    return Edit(token.offset, token.offset, wanted) if wanted else None


def set_gap_after(unit: CUnit, token: Token, wanted: str) -> Edit | None:
    """
        Edit setting the whitespace between a token and the next token of its line. Nothing is done at the end
        of a line, before a comment, or when the gap is already right.

        Parameters
        ----------
        unit : CUnit
            The file.
        token : Token
            The token.
        wanted : str
            Whitespace wanted ("" to attach).

        Returns
        ----------
        Edit | None
            The edit, or None when nothing can or must change.
    """
    tokens: tuple[Token, ...] = unit.tokens
    index: int = token.index + 1
    if index >= len(tokens) or tokens[index].kind in BREAK_KINDS or tokens[index].kind is TokenKind.COMMENT:
        return None
    following: Token = tokens[index]
    if following.kind is TokenKind.WHITESPACE:
        after: Token | None = tokens[index + 1] if index + 1 < len(tokens) else None
        if after is None or after.kind in BREAK_KINDS or after.kind is TokenKind.COMMENT or following.text == wanted:
            return None
        return Edit(following.offset, token_end(following), wanted)
    return Edit(token_end(token), token_end(token), wanted) if wanted else None


def only_layout_between(unit: CUnit, first: Token, last: Token) -> bool:
    """
        Whether only whitespace and newlines lie strictly between two tokens (no comment, splice or directive).

        Parameters
        ----------
        unit : CUnit
            The file.
        first : Token
            Earlier token.
        last : Token
            Later token.

        Returns
        ----------
        bool
            True when the gap can be rewritten freely.
    """
    return all(token.kind in (TokenKind.WHITESPACE, TokenKind.NEWLINE) for token in unit.tokens[first.index + 1:last.index])
