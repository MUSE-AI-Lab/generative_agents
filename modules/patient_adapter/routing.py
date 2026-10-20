"""Versioned patient purpose routing; independent of the town model factory."""
from __future__ import annotations

import copy
from urllib.parse import urlsplit

from modules.model.endpoint_pool import resolve_endpoint_urls

ROUTING_PROFILE = "hybrid_cost_v1"
VARIANT_ID = "native_lifecycle_hybrid_cost_v1"
ADAPTER_VERSION = "patient_adapter_v2"


def validate_roleplay_check_policy(policy):
    """The already verified check-only override; never change refine routing."""
    expected = {'schema_version': 1, 'policy_id': 'roleplaydoh_deepseek_nothink_check_v1',
        'purpose': 'roleplaydoh.check', 'model': 'deepseek-flash',
        'base_url': 'https://api.deepseek.com', 'api_key_env': 'DEEPSEEK_API_KEY',
        'thinking': {'type': 'disabled'}, 'temperature': .5, 'max_tokens': 8192,
        'retry': 3, 'timeout_seconds': 120}
    if (not isinstance(policy, dict) or any(policy.get(k) != v for k, v in expected.items())
            or set(policy) - set(expected) - {'provenance'}):
        raise ValueError('invalid explicit RoleplayDoh DeepSeek check policy')
    return copy.deepcopy(policy)

API_PURPOSES = frozenset({
    "patientpsi.response", "roleplaydoh.refine", "anna.generate_complaint_chain",
    "anna.response", "patientact.Response", "mindvoyager.response",
})
PURPOSES_BY_BASELINE = {
    "patient_psi": ("patientpsi.response",),
    "roleplaydoh": ("roleplaydoh.draft", "roleplaydoh.check", "roleplaydoh.refine"),
    "anna_base": (
        "anna.fill_bdi", "anna.fill_ghq", "anna.fill_sass", "anna.generate_complaint_chain",
        "anna.situationalising_events", "anna.analyze_style", "anna.summarizing_scale",
        "anna.summarizing_changes", "anna.emotion_inference", "anna.is_recognized",
        "anna.is_need", "anna.search_knowledge", "anna.response",
    ),
    "patientact": (
        "patientact.TopicExtraction", "patientact.Reaction", "patientact.Behavior",
        "patientact.ResistancePattern", "patientact.Response", "patientact.TrustUpdate",
    ),
    "mindvoyager": (
        "mindvoyager.response", "mindvoyager.OpennessAssessment",
        "mindvoyager.QuestionFacilitationAssessment",
    ),
}
ALL_PURPOSE_ROUTES = {
    p: "api" if p in API_PURPOSES else "local"
    for purposes in PURPOSES_BY_BASELINE.values() for p in purposes
}


def purpose_routes(baseline_id):
    return {p: ALL_PURPOSE_ROUTES[p] for p in PURPOSES_BY_BASELINE[baseline_id]}


def validate_llm_config(config, baseline_id=None):
    """Fail closed on new purposes or changes to the agreed API allowlist."""
    value = copy.deepcopy(config)
    if set(value) != {"routing_profile", "purpose_routes", "routes"}:
        raise ValueError("patient LLM requires explicit hybrid routing configuration")
    if value["routing_profile"] != ROUTING_PROFILE:
        raise ValueError("unknown patient routing profile")
    expected = [purpose_routes(baseline_id)] if baseline_id else [purpose_routes(b) for b in PURPOSES_BY_BASELINE]
    if value["purpose_routes"] not in expected:
        raise ValueError("patient purpose routes differ from the frozen hybrid API allowlist")
    if set(value["routes"]) != {"api", "local"}:
        raise ValueError("patient runtime requires api and local routes")
    allowed = {"provider", "model", "base_url", "api_key", "api_key_env", "temperature",
               "thinking", "reasoning_effort", "enable_thinking", "retry", "timeout_seconds",
               "structured_transport", "max_tokens", "load_balancing"}
    for route, options in value["routes"].items():
        if set(options) - allowed:
            raise ValueError(f"unknown patient {route} transport option")
        if options.get("api_key") not in {None, "", "EMPTY"}:
            raise ValueError("patient credentials must use api_key_env")
        transport = "json" if route == "api" else "json_schema"
        if options.get("provider") != "openai" or options.get("structured_transport") != transport:
            raise ValueError("patient routes require schema-validated OpenAI-compatible JSON transport")
        if type(options.get("retry")) is not int or options["retry"] < 1:
            raise ValueError("patient route retry must be positive")
        if not isinstance(options.get("timeout_seconds"), (int, float)) or options["timeout_seconds"] <= 0:
            raise ValueError("patient route timeout must be positive")
        if options.get("max_tokens") is not None and (type(options["max_tokens"]) is not int or options["max_tokens"] < 1):
            raise ValueError("patient route max_tokens must be positive or null")
    api = value["routes"]["api"]
    if "load_balancing" in api:
        raise ValueError("patient API route cannot use the local endpoint pool")
    required = {"model": "deepseek-flash", "base_url": "https://api.deepseek.com",
                "temperature": .5, "thinking": {"type": "enabled"}, "reasoning_effort": "high"}
    if any(api.get(k) != v for k, v in required.items()) or "enable_thinking" in api:
        raise ValueError("patient API route requires frozen 0929 DeepSeek parameters")
    if not api.get("api_key_env"):
        raise ValueError("patient API route requires an environment credential")
    local = value["routes"]["local"]
    if "load_balancing" in local:
        pool = local["load_balancing"]
        if (not isinstance(pool, dict) or set(pool) != {"enabled", "ports"}
                or type(pool["enabled"]) is not bool or not isinstance(pool["ports"], list)
                or any(type(port) is not int or not 1 <= port <= 65535 for port in pool["ports"])
                or len(set(pool["ports"])) != len(pool["ports"])):
            raise ValueError("patient local load_balancing requires enabled and unique legal integer ports")
    url = urlsplit(local.get("base_url", ""))
    if (url.scheme not in {"http", "https"} or url.hostname not in {"127.0.0.1", "localhost", "::1"}
            or url.username or url.password or url.query or url.fragment or url.path.rstrip("/") != "/v1"):
        raise ValueError("patient local route requires a loopback /v1 endpoint")
    if (local.get("model") != "qwen3-8b-vllm" or local.get("temperature") != .5
            or local.get("enable_thinking") is not False or "thinking" in local or "reasoning_effort" in local):
        raise ValueError("patient local route requires explicit nonthinking Qwen3-8B parameters")
    resolve_endpoint_urls(local)  # also reject an enabled empty pool before any request
    return value
