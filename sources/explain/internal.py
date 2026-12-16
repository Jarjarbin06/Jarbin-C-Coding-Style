from types import MappingProxyType

from sources.constants import (
    ANALYSIS_ERROR_CODE,
    ENCODING_CODE,
    FILE_SKIPPED_CODE,
    FIX_REJECTED_CODE,
    IGNORED_SUPPRESSION_CODE,
    INTERNAL_ERROR_CODE,
    INVALID_SUPPRESSION_CODE,
    SYNTAX_ERROR_CODE,
    TIMEOUT_CODE,
    UNUSED_SUPPRESSION_CODE,
)
from sources.explain.model import InternalCode


# Explanation of every internal diagnostic code (plan 15, section 10); a JarTest checks that each `*_CODE` is here.
INTERNAL_CODES: MappingProxyType[str, InternalCode] = MappingProxyType({
    SYNTAX_ERROR_CODE: InternalCode(
        "Syntax error",
        "JCCS could not parse part of the file, so the rules that need its structure skip that region. The other "
        "rules still run on the whole file.",
        "Fix the syntax error and compile the file; the region is checked again on the next run.",
    ),
    ENCODING_CODE: InternalCode(
        "Encoding",
        "The file is not valid UTF-8, so its lines and columns cannot be measured reliably. JCCS skips the checks "
        "that depend on them.",
        "Convert the file to UTF-8, for example with iconv.",
    ),
    FILE_SKIPPED_CODE: InternalCode(
        "File skipped",
        "The file was listed but not loaded: it is larger than max_file_size, or it cannot be read. No rule checked "
        "it, and it never counts toward failure.",
        "Raise max_file_size in .JCCS/jccs.ini, fix the permissions, or exclude the file.",
    ),
    TIMEOUT_CODE: InternalCode(
        "Time budget reached",
        "The run reached the time budget of --timeout before it checked this file, so no rule checked it. The files "
        "checked before keep their findings, the run exits 5, and the run is not recorded in the history.",
        "Raise --timeout, check fewer files at once (paths, --changed-only), or exclude the generated files that are "
        "slow to analyse.",
    ),
    FIX_REJECTED_CODE: InternalCode(
        "Fix rejected",
        "A safe fix failed its verification, so JCCS did not write it. The file is left as it was and the original "
        "finding stays.",
        "Fix the line by hand, and report the case so that the fixer can be corrected.",
    ),
    INTERNAL_ERROR_CODE: InternalCode(
        "Internal error",
        "A rule crashed on this file, so its findings for the file are missing. It is a bug in JCCS, or in the addon "
        "the message names, not in the checked code.",
        "Report it with the output of jccs info --build and the smallest file that reproduces it: to the addon when "
        "the message names one (at the address it gives), else to JCCS.",
    ),
    ANALYSIS_ERROR_CODE: InternalCode(
        "Analysis error",
        "The frontend of the file's language crashed on it, so no rule checked this file. The other files were "
        "checked, and the run exits 1. It is a bug in the addon (or JCCS) the message names, not in the checked code.",
        "Report it with the output of jccs info --build and the smallest file that reproduces it, to the addon the "
        "message names (at the address it gives), else to JCCS. Until it is fixed, exclude the file or map it to none "
        "in [files].",
    ),
    INVALID_SUPPRESSION_CODE: InternalCode(
        "Invalid suppression",
        "An inline jccs directive cannot apply, so it suppresses nothing and its findings stay visible. It is "
        "malformed, names an unknown rule or check, is an unpaired ignore-begin or ignore-end, is an ignore-file below "
        "the first code line, targets a rule that cannot be suppressed, or lacks a reason under policy = "
        "require-reason.",
        "Correct the directive, for example: // jccs: ignore[C-L3] -- aligned with the table above (# jccs: in "
        "Makefiles). [suppressions] policy = require-reason makes the reason after -- mandatory.",
    ),
    UNUSED_SUPPRESSION_CODE: InternalCode(
        "Unused suppression",
        "A selector of an inline jccs directive matched no finding of its active rule. The code was fixed since, or "
        "the directive is on the wrong line; a stale directive would silently hide a future finding.",
        "Remove the selector or the directive (jccs check --fix --unsafe-fixes does it), or move it to the line of "
        "the finding: int value = 1+2; // jccs: ignore[C-L3] -- aligned. [suppressions] unused sets its severity.",
    ),
    IGNORED_SUPPRESSION_CODE: InternalCode(
        "Ignored suppression",
        "JCCS recognised a suppression comment but does not honour it, so the finding stays and counts. The "
        "[suppressions] policy is forbid, or the comment is a native form without a rule list, a native form under "
        "policy = require-reason, or a scoped pylint disable. This code never counts toward failure.",
        "Fix the finding, or write a jccs directive with a reason where the project allows it: "
        "// jccs: ignore[C-L3] -- aligned. [suppressions] policy and native decide what is honoured.",
    ),
})
