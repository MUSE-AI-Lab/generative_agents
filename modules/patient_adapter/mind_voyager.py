"""PatientHub MindVoyager reimplementation; original post-response mediator."""
from types import SimpleNamespace
import copy

from modules.doctor_adapter.context import PROJECT_ROOT
from .base import BasePatientAdapter, json_state
from .case_mapping import mind_voyager_case, projection_manifest


class MindVoyagerAdapter(BasePatientAdapter):
    baseline_id = "mindvoyager"

    def initialize(self, common_case):
        result = super().initialize(common_case)
        if self.config.get("preset_level", "hard") != "hard":
            raise ValueError("main MindVoyager version freezes hard; register variants separately")
        self.data = mind_voyager_case(self.case)
        self.projection = projection_manifest(self.case, self.baseline_id, self.data)
        return result

    def _begin_native(self):
        from .compat.mindvoyager_native import MindVoyagerClient
        from .compat.patienthub_client import TypedPatientHubModel, load_prompts
        settings = SimpleNamespace(data=self.data, preset_level="hard",
            prompts=load_prompts(PROJECT_ROOT / "references/PatientHub/data/prompts/client/mindVoyager.yaml"),
            chat_model=TypedPatientHubModel(self.runtime, self.baseline_id))
        from jinja2 import Environment, StrictUndefined
        original = (PROJECT_ROOT / "references/PatientHub/data/prompts/client/mindVoyager.yaml").read_text(encoding="utf-8")
        import yaml
        # Public identity does not disclose masked cognitive/biographical history.
        settings.prompts["system_prompt"] = Environment(undefined=StrictUndefined).from_string(
            f"公共身份：{self.case.name}，{self.case.age}岁。\n" + yaml.safe_load(original)["zh"]["system_prompt"])
        self.native = MindVoyagerClient(settings)
        self.native.behavior_settings = copy.deepcopy(self.native.behavior_settings)

    def _respond_native(self, text):
        return self.native.generate_response(text).content

    def native_state(self):
        state = {"case_projection": self.data}
        if hasattr(self, "native"):
            state.update({k: json_state(getattr(self.native, k)) for k in
                ("messages", "visible_external_count", "visible_internal_keys", "turn_count", "behavior_settings")})
        return state
