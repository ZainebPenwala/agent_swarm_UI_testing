"""LiteLLM wrapper providing a unified chat interface for all agents.

Supports Anthropic Claude and OpenAI GPT models interchangeably via the --model flag.
API keys are loaded from environment variables.
"""

from __future__ import annotations

import json
import os
import warnings
from typing import Any

import litellm
from dotenv import load_dotenv

load_dotenv()

# Silence litellm success/failure logs
litellm.success_callback = []
litellm.failure_callback = []

# Suppress Pydantic v2 serialization warnings emitted internally by litellm
# when deserialising OpenAI API responses. These are cosmetic and not actionable.
warnings.filterwarnings(
    "ignore",
    message="Pydantic serializer warnings",
    category=UserWarning,
)
warnings.filterwarnings(
    "ignore",
    message="PydanticSerializationUnexpectedValue",
    category=UserWarning,
)

# Automatically drop unsupported parameters for any model rather than raising an
# error. For example: temperature for o1/o3/gpt-5 reasoning models, or
# tool_choice for models that don't support parallel tool calls.
litellm.drop_params = True

# Alias map: short names -> litellm model strings.
# Unknown model strings are passed through as-is so users can supply any
# litellm-compatible identifier (e.g. "groq/llama3-70b-8192", "bedrock/...").
MODEL_ALIASES: dict[str, str] = {
    "claude-sonnet-4-5": "claude-sonnet-4-5",
    "claude-sonnet-4.5": "claude-sonnet-4-5",
    "claude-3-5-sonnet": "claude-3-5-sonnet-20241022",
    "claude-3-5-haiku": "claude-3-5-haiku-20241022",
    "claude-3-opus": "claude-3-opus-20240229",
    "claude-opus-4": "claude-opus-4-5",
    "gpt-4o": "gpt-4o",
    "gpt-4o-mini": "gpt-4o-mini",
    "gpt-4-turbo": "gpt-4-turbo",
    "gpt-5": "gpt-5",
    "gpt-5-mini": "gpt-5-mini",
}

# Models that use max_completion_tokens instead of max_tokens.
# drop_params=True would just drop max_tokens for these models, losing the
# limit entirely, so we explicitly convert the key instead.
# Covers: o1*, o3*, o4*, gpt-5* families (OpenAI reasoning/next-gen models).
_MAX_COMPLETION_TOKENS_PREFIXES = ("o1", "o3", "o4", "gpt-5")

DEFAULT_MODEL = os.getenv("SWARM_DEFAULT_MODEL", "claude-sonnet-4-5")


def resolve_model(model: str) -> str:
    """Resolve a short model alias to a full litellm model string."""
    return MODEL_ALIASES.get(model, model)


def _uses_max_completion_tokens(model: str) -> bool:
    """Return True if this model requires max_completion_tokens instead of max_tokens."""
    return any(model.startswith(p) for p in _MAX_COMPLETION_TOKENS_PREFIXES)


def _supports_temperature(model: str) -> bool:
    """Return False for models that reject any temperature value other than 1.

    litellm.drop_params=True only drops *unknown* parameters. 'temperature' is a
    known OpenAI parameter so litellm still sends it even for models that don't
    support it (gpt-5-mini, o1, o3, o4 families). We suppress it explicitly.
    """
    return not any(model.startswith(p) for p in _MAX_COMPLETION_TOKENS_PREFIXES)


async def chat(
    messages: list[dict[str, Any]],
    tools: list[dict[str, Any]] | None = None,
    model: str = DEFAULT_MODEL,
    temperature: float = 0.7,
    max_tokens: int = 4096,
) -> dict[str, Any]:
    """Send a chat completion request and return the response message dict.

    Args:
        messages: OpenAI-format message list.
        tools: Optional list of tool schemas (OpenAI function-calling format).
        model: Model alias or full litellm model string.
        temperature: Sampling temperature. Omitted entirely for reasoning models
            (gpt-5/o1/o3/o4) which only accept the default value of 1.
        max_tokens: Maximum tokens in the response.

    Returns:
        The response message dict with keys: role, content, tool_calls (if any).
    """
    resolved = resolve_model(model)

    # Explicitly convert max_tokens → max_completion_tokens for reasoning models.
    # drop_params would drop the limit entirely rather than rename it.
    token_key = "max_completion_tokens" if _uses_max_completion_tokens(resolved) else "max_tokens"

    kwargs: dict[str, Any] = {
        "model": resolved,
        "messages": messages,
        token_key: max_tokens,
    }
    if _supports_temperature(resolved):
        kwargs["temperature"] = temperature

    if tools:
        kwargs["tools"] = tools
        kwargs["tool_choice"] = "auto"

    response = await litellm.acompletion(**kwargs)
    msg = response.choices[0].message

    result: dict[str, Any] = {
        "role": msg.role,
        "content": msg.content or "",
    }

    if msg.tool_calls:
        result["tool_calls"] = [
            {
                "id": tc.id,
                "type": "function",
                "function": {
                    "name": tc.function.name,
                    "arguments": tc.function.arguments,
                },
            }
            for tc in msg.tool_calls
        ]

    return result


def parse_tool_call_args(tool_call: dict[str, Any]) -> dict[str, Any]:
    """Parse the JSON arguments from a tool call dict."""
    args_str = tool_call["function"]["arguments"]
    if isinstance(args_str, str):
        return json.loads(args_str)
    return args_str


def build_tool_result_message(tool_call_id: str, content: str) -> dict[str, Any]:
    """Build a tool result message to append to the conversation."""
    return {
        "role": "tool",
        "tool_call_id": tool_call_id,
        "content": content,
    }
