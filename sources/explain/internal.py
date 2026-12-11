from types import MappingProxyType

from sources.constants import ANALYSIS_ERROR_CODE, ENCODING_CODE, FILE_SKIPPED_CODE, FIX_REJECTED_CODE, INTERNAL_ERROR_CODE, SYNTAX_ERROR_CODE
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
        "Raise max_file_size in .JCCS/.jccs.ini, fix the permissions, or exclude the file.",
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
})
