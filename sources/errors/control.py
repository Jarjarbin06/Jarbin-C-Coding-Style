from sources.analysis.tokens import Token


class ParseError(Exception):
    """
        Raised inside the parser when the tokens do not match the grammar. It never leaves the parser: the
        region is turned into an ERROR node.
        (Exception)

        Attributes
        ----------
        token : Token | None
            Token where the problem was found (None at the end of the file).
    """

    def __init__(self, message: str, token: Token | None) -> None:
        """
            Create the error.

            Parameters
            ----------
            message : str
                Description of the problem.
            token : Token | None
                Token where the problem was found.

            Returns
            ----------
            None
                Nothing.
        """
        super().__init__(message)
        self.token: Token | None = token


class UnstableValueError(Exception):
    """
        A value has no text that stays the same from one process to the next (raised and caught inside
        `sources/engine/incremental.py:_stable`).
        (Exception)
    """


class TestTimeout(BaseException):
    """
        Raised in a test that exceeds `--timeout` (a BaseException so that test code catching Exception, and
        JarTest's own benchmark, let it through).
        (BaseException)
    """


class WatchStopped(Exception):
    """
        Raised by the SIGTERM handler to leave the loop of `jccs watch` (exit 0, WATCH-06). Never reaches the user.
        (Exception -> WatchStopped)
    """


class JobCancelled(Exception):
    """
        Raised by `JobContext.check_cancelled` inside a job body to stop at a safe point.
        (Exception)
    """
