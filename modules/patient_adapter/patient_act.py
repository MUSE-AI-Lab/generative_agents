"""Official PatientAct core, with sparse sourced case and typed transport."""
from types import SimpleNamespace

from modules.doctor_adapter.context import PROJECT_ROOT
from .base import BasePatientAdapter, json_state
from .case_mapping import patient_act_case, projection_manifest


class PatientActAdapter(BasePatientAdapter):
    baseline_id = "patientact"

    def initialize(self, common_case):
        result = super().initialize(common_case)
        if any(self.config.get(k, True) is not True for k in ("use_memory", "use_pipeline", "use_trust_gating")):
            raise ValueError("PatientAct main version must preserve all three mechanisms")
        self.data = patient_act_case(self.case)
        self.projection = projection_manifest(self.case, self.baseline_id, self.data)
        return result

    def _begin_native(self):
        from .compat.patientact_native import PatientActClient
        from .compat.patienthub_client import TypedPatientHubModel, load_prompts
        settings = SimpleNamespace(data=self.data,
            prompts=load_prompts(PROJECT_ROOT / "data/prompts/patient_adapter/patient_act_zh_v1.yaml"),
            chat_model=TypedPatientHubModel(self.runtime, self.baseline_id),
            use_memory=True, use_pipeline=True, use_trust_gating=True)
        self.native = PatientActClient(settings)

    def _respond_native(self, text):
        return self.native.generate_response(text).content

    def native_state(self):
        state = {"profile": self.data["profile"], "memory": self.data["memory"], "seed": self.data["seed"]}
        if hasattr(self, "native"):
            state.update({k: json_state(getattr(self.native, k)) for k in
                ("messages", "trust_level", "reaction", "reaction_intensity", "behavior", "recent_behaviors", "resistance_pattern")})
        return state
