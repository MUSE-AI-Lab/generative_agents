"""Small strict output contracts for the standalone Doctor, not town helpers."""
import json
import re


def object_schema(properties):
    return {"type": "object", "properties": properties,
            "required": list(properties), "additionalProperties": False}


def validate(value, schema):
    kind = schema.get("type")
    if kind == "object":
        if not isinstance(value, dict) or set(value) != set(schema["required"]):
            raise ValueError("expected exactly the required JSON fields")
        for key, child in schema["properties"].items():
            validate(value[key], child)
    elif kind == "array":
        if not isinstance(value, list):
            raise ValueError("expected JSON array")
        for item in value:
            validate(item, schema["items"])
    elif kind == "boolean" and type(value) is not bool:
        raise ValueError("expected JSON boolean")
    elif kind == "string":
        if not isinstance(value, str):
            raise ValueError("expected JSON string")
        if schema.get("pattern") and not re.search(schema["pattern"], value):
            raise ValueError("nonempty turn_goal required")
    if "enum" in schema and value not in schema["enum"]:
        raise ValueError("value outside current legal enum")
    return value


def strict_parse(text):
    def unique(pairs):
        result = {}
        for key, value in pairs:
            if key in result:
                raise ValueError("duplicate JSON key")
            result[key] = value
        return result
    return json.loads(text, object_pairs_hook=unique,
                      parse_constant=lambda _: (_ for _ in ()).throw(ValueError("nonfinite JSON")))
