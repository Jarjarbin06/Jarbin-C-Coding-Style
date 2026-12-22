from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class SymbolSet:
    """
        Marks of the prompt segment for one symbol set (plan 14, section 5.2); the segment is
        `JCCS(<mark><stale>)`.
        (dataclass)

        Attributes
        ----------
        passed : str
            Mark of a passing project.
        failed : str
            Mark of a failing project, followed by a space and the counted findings.
        error : str
            Mark of a project whose last run ended with an error.
        stale : str
            Added after the mark when the status is older than STALE_AFTER_SECONDS.
        update : str
            Added at the end of the segment while a JCCS update is available (the update notice file exists, plan 35,
            NOTICE-06).
    """

    passed: str
    failed: str
    error: str
    stale: str
    update: str = " ^"
