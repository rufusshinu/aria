"""AI provider layer. Each provider turns (system, history, tools) into (text, tool calls)."""
import json

import httpx

from .config import ai_settings


class ProviderError(Exception):
    pass


class AnthropicProvider:
    default_base = "https://api.anthropic.com"

    def __init__(self, cfg):
        self.cfg = cfg

    def chat(self, system: str, history: list[dict], tools: list[dict]) -> tuple[str, list[tuple[str, dict]]]:
        data = _post(
            f"{(self.cfg['base_url'] or self.default_base).rstrip('/')}/v1/messages",
            {"x-api-key": self.cfg["key"], "anthropic-version": "2023-06-01"},
            {"model": self.cfg["model"], "max_tokens": 1500, "system": system, "messages": history,
             "tools": [{"name": t["name"], "description": t["description"], "input_schema": t["parameters"]} for t in tools]},
        )
        blocks = data.get("content", [])
        text = "".join(b.get("text", "") for b in blocks if b.get("type") == "text")
        return text, [(b["name"], b.get("input") or {}) for b in blocks if b.get("type") == "tool_use"]


class OpenAICompatibleProvider:
    default_base = "https://api.openai.com/v1"

    def __init__(self, cfg):
        self.cfg = cfg

    def chat(self, system, history, tools):
        headers = {"Authorization": f"Bearer {self.cfg['key']}"} if self.cfg["key"] else {}
        data = _post(
            f"{(self.cfg['base_url'] or self.default_base).rstrip('/')}/chat/completions", headers,
            {"model": self.cfg["model"], "messages": [{"role": "system", "content": system}, *history],
             "tools": [{"type": "function", "function": t} for t in tools]},
        )
        message = data["choices"][0]["message"]
        calls = []
        for call in message.get("tool_calls") or []:
            try:
                calls.append((call["function"]["name"], json.loads(call["function"]["arguments"] or "{}")))
            except json.JSONDecodeError:
                continue
        return message.get("content") or "", calls


def _post(url: str, headers: dict, body: dict) -> dict:
    try:
        response = httpx.post(url, headers=headers, json=body, timeout=60)
        response.raise_for_status()
        return response.json()
    except httpx.HTTPStatusError as exc:
        raise ProviderError(f"the AI service returned HTTP {exc.response.status_code}") from exc
    except (httpx.HTTPError, ValueError) as exc:
        raise ProviderError("the AI service could not be reached") from exc


PROVIDERS = {"anthropic": AnthropicProvider, "openai": OpenAICompatibleProvider}


def get_provider():
    """Return the configured external provider, or None for offline mode."""
    cfg = ai_settings()
    cls = PROVIDERS.get(cfg["provider"])
    if not cls or not cfg["model"]:
        return None
    if not cfg["key"] and not cfg["base_url"]:
        return None
    return cls(cfg)


def status() -> dict:
    cfg, provider = ai_settings(), get_provider()
    return {"configured": provider is not None, "provider": cfg["provider"] if provider else "offline",
            "model": cfg["model"] if provider else None}
