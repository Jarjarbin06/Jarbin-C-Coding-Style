import math
from collections.abc import Mapping
from types import MappingProxyType
from typing import Any

from sources.diagnostics.model import Diagnostic, Location
from sources.enums import Detection, FixApplicability, SeverityLevel
from sources.errors.exceptions import InternalError


# Types stored as themselves in JSON (checked with `type(value) in`, so subclasses such as enums are refused).
PLAIN_TYPES: tuple[type, ...] = (str, int, bool, type(None))

# Tag of an encoded tuple: {"t": [items]}.
TUPLE_TAG: str = "t"

# Tag of an encoded list: {"l": [items]}.
LIST_TAG: str = "l"

# Tag of an encoded dict with string keys: {"d": {key: value}}.
DICT_TAG: str = "d"

# Tag of an encoded read-only mapping (MappingProxyType) with string keys: {"m": {key: value}}.
PROXY_TAG: str = "m"

# Every field of an encoded diagnostic, in order (the fingerprint is left out: it is recomputed after the merge).
DIAGNOSTIC_FIELDS: tuple[str, ...] = (
    "rule_id", "check_id", "code", "severity", "message", "location", "detection", "review", "data", "fix", "fix_kind", "tags",
)


class CacheCodecError(InternalError):
    """
        A diagnostic cannot be encoded for the cache (unsupported value in its data), or a cached entry is not a
        valid encoded diagnostic. Never shown to the user: the caller skips caching the file, or treats the entry
        as a miss.
        (JException -> JccsError -> InternalError)

        Attributes
        ----------
        exit_code : ExitCode
            Always ExitCode.INTERNAL.
    """


def _encode_value(value: Any, where: str) -> Any:
    """
        Encode one value of a diagnostic `data` mapping into JSON-compatible data that decodes to an equal value
        of the same type.

        Parameters
        ----------
        value : Any
            The value.
        where : str
            Path of the value inside `data`, for the error message.

        Returns
        ----------
        Any
            JSON-compatible data.

        Raises
        ----------
        CacheCodecError
            The value (or a value inside it) has an unsupported type, a non-string mapping key, or is a float
            that is not finite.
    """
    kind: type = type(value)
    if kind in PLAIN_TYPES:
        return value
    if kind is float:
        if not math.isfinite(value):
            raise CacheCodecError(f"cannot cache the non-finite float at '{where}'.")
        return value
    if kind is tuple or kind is list:
        items: list[Any] = [_encode_value(item, f"{where}[{index}]") for index, item in enumerate(value)]
        return {TUPLE_TAG if kind is tuple else LIST_TAG: items}
    if kind is dict or kind is MappingProxyType:
        return {DICT_TAG if kind is dict else PROXY_TAG: _encode_mapping(value, where)}
    raise CacheCodecError(f"cannot cache the value of type '{kind.__name__}' at '{where}'.")


def _encode_mapping(mapping: Mapping[str, Any], where: str) -> dict[str, Any]:
    """
        Encode the items of a mapping with string keys.

        Parameters
        ----------
        mapping : Mapping[str, Any]
            The mapping.
        where : str
            Path of the mapping inside `data`, for the error message.

        Returns
        ----------
        dict[str, Any]
            Encoded items, by key.

        Raises
        ----------
        CacheCodecError
            A key is not a string, or a value cannot be encoded.
    """
    encoded: dict[str, Any] = {}
    for key, item in mapping.items():
        if type(key) is not str:
            raise CacheCodecError(f"cannot cache the non-string key {key!r} at '{where}'.")
        encoded[key] = _encode_value(item, f"{where}.{key}")
    return encoded


def _decode_value(data: Any) -> Any:
    """
        Decode one value encoded by `_encode_value`.

        Parameters
        ----------
        data : Any
            JSON data.

        Returns
        ----------
        Any
            The value.

        Raises
        ----------
        CacheCodecError
            The data is not a valid encoded value.
    """
    kind: type = type(data)
    if kind in PLAIN_TYPES or kind is float:
        return data
    if kind is not dict or len(data) != 1:
        raise CacheCodecError(f"invalid cached value {data!r}.")
    tag: str
    payload: Any
    (tag, payload), = data.items()
    if tag in (TUPLE_TAG, LIST_TAG) and type(payload) is list:
        items: list[Any] = [_decode_value(item) for item in payload]
        return tuple(items) if tag == TUPLE_TAG else items
    if tag in (DICT_TAG, PROXY_TAG) and type(payload) is dict:
        mapping: dict[str, Any] = {key: _decode_value(item) for key, item in payload.items()}
        return mapping if tag == DICT_TAG else MappingProxyType(mapping)
    raise CacheCodecError(f"invalid cached value {data!r}.")


def encode_diagnostic(diagnostic: Diagnostic) -> dict[str, Any]:
    """
        Encode a diagnostic for the cache: every field but the fingerprint, enums by value, the location as a
        list, and `data` with tagged containers so that the decoded value is equal and of the same type.

        Parameters
        ----------
        diagnostic : Diagnostic
            The diagnostic.

        Returns
        ----------
        dict[str, Any]
            JSON-compatible data (see DIAGNOSTIC_FIELDS).

        Raises
        ----------
        CacheCodecError
            `data` holds a value that cannot be cached exactly (the caller must not cache the file).
    """
    location: Location = diagnostic.location
    if type(diagnostic.data) is not dict and type(diagnostic.data) is not MappingProxyType:
        raise CacheCodecError(f"cannot cache diagnostic data of type '{type(diagnostic.data).__name__}'.")
    return {
        "rule_id": diagnostic.rule_id,
        "check_id": diagnostic.check_id,
        "code": diagnostic.code,
        "severity": diagnostic.severity.value,
        "message": diagnostic.message,
        "location": [location.path, location.line, location.column, location.end_line, location.end_column],
        "detection": diagnostic.detection.value,
        "review": diagnostic.review,
        "data": _encode_value(diagnostic.data, "data"),
        "fix": diagnostic.fix.value,
        "fix_kind": diagnostic.fix_kind,
        "tags": list(diagnostic.tags),
    }


def decode_diagnostic(data: Mapping[str, Any]) -> Diagnostic:
    """
        Rebuild a diagnostic encoded by `encode_diagnostic` (its fingerprint is "", to be assigned again).

        Parameters
        ----------
        data : Mapping[str, Any]
            Encoded diagnostic.

        Returns
        ----------
        Diagnostic
            A diagnostic equal to the encoded one.

        Raises
        ----------
        CacheCodecError
            The data is not a valid encoded diagnostic (the caller treats the entry as a miss).
    """
    try:
        if set(data) != set(DIAGNOSTIC_FIELDS):
            raise CacheCodecError(f"invalid cached diagnostic fields {sorted(data)!r}.")
        location: list[Any] = data["location"]
        if type(location) is not list or len(location) != 5:
            raise CacheCodecError(f"invalid cached location {location!r}.")
        payload: Any = _decode_value(data["data"])
        if type(payload) is not dict and type(payload) is not MappingProxyType:
            raise CacheCodecError(f"invalid cached diagnostic data {data['data']!r}.")
        if type(data["tags"]) is not list or any(type(tag) is not str for tag in data["tags"]):
            raise CacheCodecError(f"invalid cached tags {data['tags']!r}.")
        return Diagnostic(
            rule_id=data["rule_id"],
            check_id=data["check_id"],
            code=data["code"],
            severity=SeverityLevel(data["severity"]),
            message=data["message"],
            location=Location(*location),
            detection=Detection(data["detection"]),
            review=data["review"],
            data=payload,
            fix=FixApplicability(data["fix"]),
            fix_kind=data["fix_kind"],
            tags=tuple(data["tags"]),
        )
    except (TypeError, ValueError, KeyError, AttributeError) as error:
        raise CacheCodecError(f"invalid cached diagnostic: {error}.") from error
