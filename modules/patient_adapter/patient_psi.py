"""Patient-Ψ official Web prompt projection (de72a768), without Web/KV/auth."""
from string import Template
from pathlib import Path

from modules.doctor_adapter.context import PROJECT_ROOT
from .base import BasePatientAdapter
from .case_mapping import projection_manifest, psi_profile


class PatientPsiAdapter(BasePatientAdapter):
    baseline_id = "patient_psi"

    def initialize(self, common_case):
        result = super().initialize(common_case)
        if self.config.get("patient_type", "plain") != "plain":
            raise ValueError("this main version freezes Patient-Ψ type=plain")
        self.profile = psi_profile(self.case)
        self.projection = projection_manifest(self.case, self.baseline_id, self.profile)
        return result

    def _begin_native(self):
        template = (PROJECT_ROOT / "data/prompts/patient_adapter/patient_psi_zh_v1.txt").read_text(encoding="utf-8")
        first = self.session["meeting_ordinal"] == 1
        timing = "这是首次咨询，没有既往治疗史。" if first else f"这是第{self.session['meeting_ordinal']}次咨询；本场没有自动加载旧场话语。"
        self.system = Template(template).substitute(**self.profile, timing=timing)
        self.native_messages = [{"role": "system", "content": self.system}]

    def _respond_native(self, text):
        self.native_messages.append({"role": "user", "content": text})
        reply = self.runtime.text(self.native_messages, purpose="patientpsi.response")
        self.native_messages.append({"role": "assistant", "content": reply})
        return reply

    def native_state(self):
        return {"profile": self.profile, "patient_type": "plain", "messages": getattr(self, "native_messages", [])}
