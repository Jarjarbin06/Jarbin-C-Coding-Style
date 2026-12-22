from typing import Any


# JSON Schema type names and the Python types they accept.
JSON_TYPES: dict[str, tuple[type, ...]] = {
    "object": (dict,),
    "array": (list,),
    "string": (str,),
    "integer": (int,),
    "number": (int, float),
    "boolean": (bool,),
    "null": (type(None),),
}


def _type_matches(value: Any, name: str) -> bool:
    """
        Whether a value has a JSON Schema type (booleans are not numbers).

        Parameters
        ----------
        value : Any
            The value.
        name : str
            JSON Schema type name.

        Returns
        ----------
        bool
            True when it matches.
    """
    if name in ("integer", "number") and isinstance(value, bool):
        return False
    return isinstance(value, JSON_TYPES[name])


def schema_errors(schema: dict[str, Any], value: Any, path: str = "$") -> list[str]:
    """
        Validate a value against the subset of JSON Schema used by the shipped schemas: type, const, enum, required,
        properties, additionalProperties (schema form), items, minimum and oneOf. No dependency needed.

        Parameters
        ----------
        schema : dict[str, Any]
            The schema.
        value : Any
            The value.
        path : str
            Location of the value, for messages.

        Returns
        ----------
        list[str]
            Problems found (empty when the value is valid).
    """
    if "oneOf" in schema:
        matching: int = sum(1 for option in schema["oneOf"] if not schema_errors(option, value, path))
        if matching != 1:
            return [f"{path}: matches {matching} of the {len(schema['oneOf'])} oneOf schemas, not exactly one"]
    if "const" in schema and value != schema["const"]:
        return [f"{path}: expected {schema['const']!r}"]
    if "enum" in schema and value not in schema["enum"]:
        return [f"{path}: {value!r} not in {schema['enum']}"]
    if "type" in schema:
        names: list[str] = schema["type"] if isinstance(schema["type"], list) else [schema["type"]]
        if not any(_type_matches(value, name) for name in names):
            return [f"{path}: {type(value).__name__} is not {'/'.join(names)}"]
    errors: list[str] = []
    if isinstance(value, (int, float)) and not isinstance(value, bool) and "minimum" in schema and value < schema["minimum"]:
        errors.append(f"{path}: {value} < {schema['minimum']}")
    if isinstance(value, dict):
        errors.extend(f"{path}: missing '{key}'" for key in schema.get("required", ()) if key not in value)
        for key, item in value.items():
            if key in schema.get("properties", {}):
                errors.extend(schema_errors(schema["properties"][key], item, f"{path}.{key}"))
            elif isinstance(schema.get("additionalProperties"), dict):
                errors.extend(schema_errors(schema["additionalProperties"], item, f"{path}.{key}"))
    if isinstance(value, list) and "items" in schema:
        for index, item in enumerate(value):
            errors.extend(schema_errors(schema["items"], item, f"{path}[{index}]"))
    return errors
