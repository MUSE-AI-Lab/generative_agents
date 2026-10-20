"""Lazy factories and upstream/source-port provenance; no mutable patient registry."""
import copy
import hashlib
import json
from pathlib import Path

from modules.doctor_adapter.context import PROJECT_ROOT
from .routing import ADAPTER_VERSION, VARIANT_ID, validate_llm_config, validate_roleplay_check_policy

BASELINES = {
    "patient_psi": ("patient_psi", "PatientPsiAdapter", "official implementation, adapted", "de72a768e5366d3e94f7d8c711c563fb4a5b4d26"),
    "roleplaydoh": ("roleplay_doh", "RoleplayDohAdapter", "PSI-Bench reimplementation, input-fixed adapted", "25dffb453a95b23dec9bef927a4f5350ef422737"),
    "anna_base": ("anna_base", "AnnaBaseAdapter", "official public partial implementation, base adapted", "e5db8f7eacc34f569777e82022166b7e0bf51a4d"),
    "patientact": ("patient_act", "PatientActAdapter", "official implementation, sparse-case adapted", "54d5c8761a9055a1e86d153715607ef9fa26358a"),
    "mindvoyager": ("mind_voyager", "MindVoyagerAdapter", "PatientHub reimplementation, hard adapted", "54d5c8761a9055a1e86d153715607ef9fa26358a"),
}


def verify_source_ports():
    directory = Path(__file__).parent / "compat"
    mapping = json.loads((directory / "SOURCE_MAP.json").read_text(encoding="utf-8"))
    for target, item in mapping.items():
        if hashlib.sha256((PROJECT_ROOT / item["path"]).read_bytes()).hexdigest() != item["source_sha256"]:
            raise ValueError(f"upstream source drift: {item['path']}")
        if hashlib.sha256((directory / target).read_bytes()).hexdigest() != item["port_sha256"]:
            raise ValueError(f"selected source port changed without review: {target}")
    return mapping


def load_patient_config(baseline_id, source=None):
    if baseline_id not in BASELINES:
        raise ValueError("unknown frozen patient baseline")
    if source is None:
        value = json.loads((PROJECT_ROOT / f"experiments/config/patient_adapter/{baseline_id}.json").read_text(encoding="utf-8"))
    elif isinstance(source, dict):
        value = copy.deepcopy(source)
    else:
        value = json.loads(Path(source).read_text(encoding="utf-8"))
    if value.get("schema_version") != 2 or value.get("baseline_id") != baseline_id or value.get("variant_id") != VARIANT_ID:
        raise ValueError("patient configuration identity/lifecycle mismatch")
    common = {"schema_version", "adapter_version", "baseline_id", "variant_id", "seed", "llm"}
    extras = {"patient_psi": {"patient_type"}, "roleplaydoh": {"check_backend_policy"},
        "anna_base": {"complaint_use_sft_model", "emotion_use_sft_model", "memory_top_k", "memory_window_size", "memory_window_stride", "embedding"},
        "patientact": {"use_memory", "use_pipeline", "use_trust_gating", "input_schema_version"}, "mindvoyager": {"preset_level"}}
    if set(value) - common - extras[baseline_id]:
        raise ValueError("unknown/private patient configuration fields")
    if value.get("adapter_version") != ADAPTER_VERSION or type(value.get("seed")) is not int:
        raise ValueError("patient adapter version/seed mismatch")
    value["llm"] = validate_llm_config(value["llm"], baseline_id)
    if "check_backend_policy" in value:
        value["check_backend_policy"] = validate_roleplay_check_policy(value["check_backend_policy"])
    for options in (value.get("embedding", {}),):
        if options.get("api_key") not in {None, "", "EMPTY"}:
            raise ValueError("credentials must be environment variables, never saved configuration")
    return value


def create_patient(baseline_id, config=None, **kwargs):
    from importlib import import_module
    verify_source_ports()
    value = load_patient_config(baseline_id, config)
    runtime = kwargs.get("runtime")
    if runtime and runtime.kind == "live" and runtime.config != value["llm"]:
        raise ValueError("patient config differs from effective runtime routing")
    module, cls, identity, commit = BASELINES[baseline_id]
    patient = getattr(import_module(f"{__package__}.{module}"), cls)(value, **kwargs)
    patient.implementation_identity, patient.upstream_commit = identity, commit
    return patient
