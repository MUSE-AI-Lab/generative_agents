"""Injected host for source-ported PatientHub core classes (no Hydra/LiteLLM)."""
import copy
from types import SimpleNamespace


def flatten_conv(messages, roles=None):
    roles = roles or {"user": "Therapist", "assistant": "Client"}
    return "\n".join(f"{roles[m['role']]}: {m['content']}" for m in messages if m["role"] in roles)


class InjectedBaseClient:
    def __init__(self, configs):
        self.configs = configs
        self.data = copy.deepcopy(configs.data)
        self.prompts = configs.prompts
        self.chat_model = configs.chat_model
        self.therapist = None
        self.build_sys_prompt()

    def reset(self):
        self.build_sys_prompt()
        self.therapist = None


class TypedPatientHubModel:
    def __init__(self, runtime, baseline_id):
        self.runtime, self.baseline_id = runtime, baseline_id

    def generate(self, messages, response_format=None):
        if response_format is None:
            return SimpleNamespace(content=self.runtime.text(messages, purpose=f"{self.baseline_id}.response"))
        return self.runtime.json(messages, purpose=f"{self.baseline_id}.{response_format.__name__}",
                                 schema=response_format.model_json_schema(), validator=response_format.model_validate)


def load_prompts(path, language="zh"):
    import yaml
    from jinja2 import Environment, StrictUndefined
    env = Environment(undefined=StrictUndefined, autoescape=False)
    values = yaml.safe_load(path.read_text(encoding="utf-8"))
    if language not in values:
        raise ValueError("missing explicitly configured patient prompt language")
    return {name: env.from_string(text) for name, text in values[language].items()}
