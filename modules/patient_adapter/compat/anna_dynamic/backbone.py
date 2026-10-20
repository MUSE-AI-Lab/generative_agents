"""Run-scoped clients/registry/RNG for the selected Anna helper functions."""
from __future__ import annotations

import copy
import json
from contextlib import contextmanager
from contextvars import ContextVar
from types import SimpleNamespace

_CONTEXT = ContextVar("patient_adapter_anna_context")


def active():
    return _CONTEXT.get()


@contextmanager
def bind(context):
    token = _CONTEXT.set(context)
    try:
        yield
    finally:
        _CONTEXT.reset(token)


class Registry:
    def get(self, name, default=None):
        return active().registry.get(name, default)


registry = Registry()


class ScopedRandom:
    def choices(self, *args, **kwargs):
        return active().rng.choices(*args, **kwargs)


random = ScopedRandom()


def randint(a, b):
    return active().rng.randint(a, b)


class AnnaSDKClient:
    def __init__(self):
        self.chat = SimpleNamespace(completions=self)

    def create(self, *, model, messages, tools=None, tool_choice=None, **kwargs):
        context = active()
        if tools:
            tool_name = tool_choice["function"]["name"]
            purpose = "anna." + tool_name
            definition = next(x["function"] for x in tools if x["function"]["name"] == tool_name)
            schema = copy.deepcopy(definition["parameters"])
            schema.setdefault("required", definition.get("required", list(schema.get("properties", {}))))
            def validate(payload):
                if tool_name == "generate_complaint_chain":
                    if [x["stage"] for x in payload["chain"]] != list(range(1, len(payload["chain"]) + 1)):
                        raise ValueError("Anna complaint chain must preserve sequential native stage keys")
                return payload
            # Native helper model names are call-site hints. Purpose routing is
            # authoritative: is_recognized originally shares the response model.
            value = context.runtime.json(messages, purpose=purpose, schema=schema, validator=validate)
            msg = SimpleNamespace(content=None, tool_calls=[SimpleNamespace(function=SimpleNamespace(arguments=json.dumps(value, ensure_ascii=False)))])
        else:
            value = context.runtime.text(messages, purpose="anna.response")
            msg = SimpleNamespace(content=value, tool_calls=None)
        return SimpleNamespace(choices=[SimpleNamespace(message=msg)])


def get_openai_client():
    return AnnaSDKClient()


get_complaint_client = get_counselor_client = get_emotion_client = get_openai_client
