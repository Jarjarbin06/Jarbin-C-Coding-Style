"""
    Fixers (plan 19, section 2.1; plan 21, section 6). An addon subclasses `Fixer`, sets `kind` and `description`, and
    returns `Edit`s from `propose`; fixers never write files. A fixer may name its proofs (`Fixer.proofs`, `Fixer.proof`)
    and give an unsafe fallback for a safe check (`Fixer.fallback`, `Fixer.fallback_proof`); `FixContext.indent`
    (`IndentStyle`) and `FixContext.insert_line` give the indentation of the ruleset; `FixContext.project`
    (`FixProject`) is a read-only view of the project with its settings and hints, and `NameUse` the position of a use,
    call or definition it reports (plan 28, C2, C4, C5, C8). An `Edit` whose `path` names another file of the project
    makes a multi-file fix (plan 28, C6): `propose` returns the edits of every file, `Fixer.proof` is called once per
    file with a `FixContext` of that file, and the fix is verified per file, then applied, shown, journalled and rolled
    back as one unit.
"""
from sources.enums import FixApplicability
from sources.fixers.base import Fixer
from sources.fixers.model import Edit, FixContext, IndentStyle
from sources.fixers.project import FixProject, NameUse


__all__ = ["Edit", "FixApplicability", "FixContext", "FixProject", "Fixer", "IndentStyle", "NameUse"]
