"""
    Errors of addons (plan 19, section 6). Every class is the JCCS class itself, so the application reports addon
    errors like its own. An addon error class inherits from one of them, MAY set `code` (`<addon>:<id>`) and `advice`
    for `jccs explain`, and MUST NOT use the exit code of an outcome (0, 10, 84, 130): such a class is refused when it
    is created (`InvalidErrorDefinition`).
"""
from sources.enums import ExitCode
from sources.errors.addons import AddonError, AddonLoadError
from sources.errors.base import InvalidErrorDefinition, JccsError, suggestion_hint
from sources.errors.config import ConfigError
from sources.errors.environment import ProjectEnvironmentError
from sources.errors.usage import UsageError


__all__ = [
    "AddonError",
    "AddonLoadError",
    "ConfigError",
    "ExitCode",
    "InvalidErrorDefinition",
    "JccsError",
    "ProjectEnvironmentError",
    "UsageError",
    "suggestion_hint",
]
