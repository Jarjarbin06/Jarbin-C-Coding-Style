"""
    Naming adapter of the C++ addon (plan 28, CPP6): the shared name-case converter of JCCS (`jccs_api.naming`, C7)
    driven by the parameters of a `cpp:naming` check. `conforming_name` gives the name a rename fix writes: the type
    prefix of `forbid_pattern` dropped, the first style of `style` applied to the name without its prefix and suffix,
    the required affixes added; it refuses (None) a result that `style_matches` does not accept, that the check would
    still report, that is a keyword or that is reserved (`_X`, `__x`).
"""
import dataclasses
import re
from collections.abc import Mapping, Sequence
from types import MappingProxyType
from typing import Any

from jccs_api.naming import convert_case, is_reserved_name
from jccs_cpp.lexer import KEYWORD_TABLES
from jccs_cpp.primitives.declarations import CppNaming, Entity, ScanContext, style_matches


__all__ = ["CONTEXTUAL_KEYWORDS", "conforming_name", "default_style", "is_keyword"]


# Identifiers with a special meaning in some places (contextual keywords, module names): never a rename target.
CONTEXTUAL_KEYWORDS: frozenset[str] = frozenset({"final", "override", "import", "module", "main"})

# Style written for an entity when the check only forbids one (`forbid_style`, `forbid_pattern`): types, concepts and
# type template parameters are UpperCamelCase, macros ALL_CAPS, every other name snake_case.
TYPE_STYLE: str = "upper_camel"

# Style of the other names when the check only forbids one.
VALUE_STYLE: str = "snake_case"

# Style of macros when the check only forbids one.
MACRO_STYLE: str = "upper_snake"

# Template parameter kinds that name a type (they take the type style).
TYPE_PARAMETER_KINDS: frozenset[str] = frozenset({"type", "template", "constrained"})

# The checker whose problem test a new name must pass.
_NAMING: CppNaming = CppNaming()


def is_keyword(name: str) -> bool:
    """
        Whether a name is a keyword of any C++ standard (C++23 included, alternative tokens too) or a contextual
        keyword.

        Parameters
        ----------
        name : str
            The name.

        Returns
        ----------
        bool
            True for a keyword.
    """
    return name in CONTEXTUAL_KEYWORDS or any(name in table for table in KEYWORD_TABLES.values())


def default_style(entity: Entity) -> str:
    """
        Style written for an entity when its check names none (it only forbids a style or a pattern).

        Parameters
        ----------
        entity : Entity
            The entity.

        Returns
        ----------
        str
            One of the styles of `cpp:naming`.
    """
    if entity.target == "macro":
        return MACRO_STYLE
    if entity.target in ("type", "concept") or entity.target == "template_parameter" and entity.parameter_kind in TYPE_PARAMETER_KINDS:
        return TYPE_STYLE
    return VALUE_STYLE


def _value(parameters: Mapping[str, Any], key: str) -> Any:
    """
        Bound value of a `cpp:naming` parameter, or its declared default.

        Parameters
        ----------
        parameters : Mapping[str, Any]
            Bound parameters of the check.
        key : str
            Parameter name.

        Returns
        ----------
        Any
            The value.
    """
    return _NAMING.value(ScanContext(parameters), key)


def _without_type_prefix(name: str, pattern: Any) -> str | None:
    """
        A name without the type prefix a `forbid_pattern` matches at its start (`iCount` gives `Count`).

        Parameters
        ----------
        name : str
            The name.
        pattern : Any
            The pattern (compiled or text; it ends with the upper-case letter that starts the rest of the name).

        Returns
        ----------
        str | None
            The rest of the name, or None when the pattern does not match a prefix followed by a capital.
    """
    compiled: re.Pattern[str] = pattern if isinstance(pattern, re.Pattern) else re.compile(str(pattern))
    match: re.Match[str] | None = compiled.search(name)
    if match is None or match.start() != 0 or match.end() < 2 or not name[match.end() - 1].isupper():
        return None
    return name[match.end() - 1:]


def conforming_name(entity: Entity, parameters: Mapping[str, Any], prefix: str = "", suffix: str = "",
                    settings: Mapping[str, Any] = MappingProxyType({}), root_name: str = "") -> str | None:
    """
        Name an entity gets from a rename fix of a `cpp:naming` check (plan 28, C-38 to C-42).

        Parameters
        ----------
        entity : Entity
            The reported entity.
        parameters : Mapping[str, Any]
            Bound parameters of the check (`style`, `forbid_style`, `forbid_pattern`, `prefix`, `suffix`...).
        prefix : str
            Required prefix, placeholders replaced ("" for none).
        suffix : str
            Required suffix, placeholders replaced ("" for none).
        settings : Mapping[str, Any]
            Typed `[addon:cpp]` values (for the problem test of the check).
        root_name : str
            Name of the project root directory (for the problem test of the check).

        Returns
        ----------
        str | None
            The new name, or None when the check accepts the name, or no new name passes the check, is not a keyword and
            is not reserved.
    """
    context: ScanContext = ScanContext(parameters, None, settings, root_name)
    if _NAMING._problem(entity, prefix, suffix, context, {}) is None:
        return None
    name: str = entity.name
    core: str = name
    pattern: Any = _value(parameters, "forbid_pattern")
    if pattern is not None and (pattern.search(name) if isinstance(pattern, re.Pattern) else re.search(str(pattern), name)):
        stripped: str | None = _without_type_prefix(name, pattern)
        if stripped is None:
            return None
        core = stripped
    if prefix and core.startswith(prefix):
        core = core[len(prefix):]
    has_suffix: bool = bool(suffix) and core.endswith(suffix) and len(core) > len(suffix)
    if has_suffix:
        core = core[:-len(suffix)]
    styles: Sequence[str] = [style for style in _value(parameters, "style") if style != "any"]
    style: str = styles[0] if styles else default_style(entity)
    converted: str | None = convert_case(core, style, keep_affixes=False)
    if converted is None or not style_matches(converted, style):
        return None
    if suffix and (has_suffix or _value(parameters, "suffix_required")):
        converted += suffix
    result: str = prefix + converted
    if result == name or is_keyword(result) or is_reserved_name(result):
        return None
    if _NAMING._problem(dataclasses.replace(entity, name=result), prefix, suffix, context, {}) is not None:
        return None
    return result
