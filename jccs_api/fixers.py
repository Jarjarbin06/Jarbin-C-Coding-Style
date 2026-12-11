"""
    Fixers (plan 19, section 2.1; plan 21, section 6). An addon subclasses `Fixer`, sets `kind` and `description`, and
    returns `Edit`s from `propose`; fixers never write files.
"""
from sources.enums import FixApplicability
from sources.fixers.base import Fixer
from sources.fixers.model import Edit, FixContext


__all__ = ["Edit", "FixApplicability", "FixContext", "Fixer"]
