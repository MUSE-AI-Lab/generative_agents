"""One sourced Common Case event; no CSV import or additional event sampling."""
from .backbone import active, get_counselor_client, registry
from .tool_calls import extract_tool_call_arguments

tools = [{"type": "function", "function": {"name": "situationalising_events",
    "description": "根据同一患者起点事件设置情境，不增加新事实。", "parameters": {
        "type": "object", "properties": {"situation": {"type": "string"}}, "required": ["situation"]}}}]


def event_trigger(profile):
    return active().event


def situationalising_events(profile):
    event = event_trigger(profile)
    response = get_counselor_client().chat.completions.create(
        model=registry.get("anna_engine_config").counselor_model_name,
        messages=[{"role": "user", "content": (
            "### 任务\n根据患者情况及起点事件描绘患者所处情境，以第二人称描述，不包含年龄/性别。"
            "这是病例起点已存在的事件，不能编造新发生的生活事件/工作婚恋经历。"
            f"\n### 患者信息\n年龄：{profile['age']}\n性别：{profile['gender']}\n### 事件\n{event}")}],
        tools=tools, tool_choice={"type": "function", "function": {"name": "situationalising_events"}})
    return extract_tool_call_arguments(response)["situation"]
