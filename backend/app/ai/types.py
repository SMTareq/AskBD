from dataclasses import dataclass, field


class LLMError(Exception):
    """Every configured provider failed."""


class LLMNotConfigured(LLMError):
    """No provider has an API key."""


@dataclass
class ToolCall:
    id: str
    name: str
    arguments: dict | None  # None when the model sent text that is not valid JSON
    arguments_raw: str = "{}"
    extra: dict | None = None  # provider-specific data that must be echoed back (Gemini)


@dataclass
class AssistantMessage:
    content: str
    tool_calls: list[ToolCall] = field(default_factory=list)
    provider: str = ""


def assistant_to_dict(reply: AssistantMessage) -> dict:
    """The assistant turn as the API wants it back in the message list."""
    message: dict = {"role": "assistant", "content": reply.content or ""}
    if reply.tool_calls:
        calls = []
        for call in reply.tool_calls:
            item = {
                "id": call.id,
                "type": "function",
                "function": {"name": call.name, "arguments": call.arguments_raw or "{}"},
            }
            if call.extra:
                item["extra_content"] = call.extra
            calls.append(item)
        message["tool_calls"] = calls
    return message
