"""Model service layer: one place to configure and call language models.

Supports two kinds of endpoint:

- ``ollama``: Ollama's native API (``/api/tags``, ``/api/show``, ``/api/chat``).
- ``openai``: any OpenAI-compatible API (``/v1/models``, ``/v1/chat/completions``),
  which covers most model routers and servers (LiteLLM, vLLM, LM Studio, Ollama's
  own ``/v1`` endpoint and similar).

Each AI task (for example document summaries) can use a specific model, the
default model, or "auto". Auto means: if a router alias is configured, send that
name and let the host's router choose; otherwise Waypoint picks the largest
installed model that has the capabilities the task needs.

Settings come from environment variables and can be overridden by an
administrator; overrides are stored in the ``settings`` table as JSON.
"""

import json
import os
import re
import threading
import time
import urllib.error
import urllib.request

SETTINGS_KEY = "ai_config"
APIS = ("ollama", "openai")
# Tasks that exist in the app today. Each lists the capabilities its model needs.
TASKS = {
    "documents": {
        "label": "Reading documents (summary and agenda items)",
        "needs": ("completion",),
    },
    "images": {
        "label": "Reading images and scanned PDFs",
        "needs": ("completion", "vision"),
    },
    "assistant": {"label": "Trip assistant", "needs": ("completion",)},
}
# Ollama's default context window is small and silently truncates long prompts, so
# requests ask for a window sized to the prompt, within these bounds (in tokens).
MIN_CONTEXT = 4096
MAX_CONTEXT = int(os.environ.get("WAYPOINT_AI_MAX_CONTEXT", "32768"))
MAX_REPLY = 4 * 1024 * 1024
_cache = {}
_cache_lock = threading.Lock()


class AIError(ValueError):
    """A model-service problem with a message that is safe to show to users."""


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


def defaults():
    return {
        "api": os.environ.get("WAYPOINT_AI_API", "ollama"),
        "url": os.environ.get("WAYPOINT_AI_URL", "http://127.0.0.1:11434"),
        "api_key": os.environ.get("WAYPOINT_AI_KEY", ""),
        "auto_model": os.environ.get("WAYPOINT_AI_AUTO_MODEL", ""),
        "default_model": os.environ.get("WAYPOINT_MODEL", "auto"),
        "models": {},
        "timeout": int(os.environ.get("WAYPOINT_AI_TIMEOUT", "120")),
    }


def config(db):
    """Effective configuration: environment defaults plus saved admin overrides."""
    result = defaults()
    row = db.execute(
        "SELECT value FROM settings WHERE key=?", (SETTINGS_KEY,)
    ).fetchone()
    if row:
        try:
            saved = json.loads(row[0])
        except ValueError:
            saved = {}
        if isinstance(saved, dict):
            result.update({k: v for k, v in saved.items() if k in result})
    return validate(result)


def validate(value):
    """Return a clean configuration or raise ValueError."""
    if not isinstance(value, dict):
        raise ValueError("Invalid AI settings")
    api = value.get("api")
    if api not in APIS:
        raise ValueError("Choose Ollama or OpenAI-compatible")
    url = value.get("url")
    if not isinstance(url, str) or not re.fullmatch(
        r"https?://[^\s/]+(/[^\s]*)?", url.strip()
    ):
        raise ValueError(
            "Enter the model service address, such as http://127.0.0.1:11434"
        )
    text = {}
    for key in ("api_key", "auto_model", "default_model"):
        item = value.get(key, "")
        if not isinstance(item, str) or len(item) > 500:
            raise ValueError(f"Invalid {key.replace('_', ' ')}")
        text[key] = item.strip()
    models = value.get("models") or {}
    if not isinstance(models, dict):
        raise ValueError("Invalid task models")
    clean_models = {}
    for task, model in models.items():
        if task not in TASKS:
            continue
        if not isinstance(model, str) or len(model) > 200:
            raise ValueError("Invalid task model")
        if model.strip():
            clean_models[task] = model.strip()
    try:
        timeout = int(value.get("timeout", 120))
    except (TypeError, ValueError):
        raise ValueError("Timeout must be a number of seconds") from None
    if not 5 <= timeout <= 900:
        raise ValueError("Timeout must be between 5 and 900 seconds")
    return {
        "api": api,
        "url": url.strip().rstrip("/"),
        **text,
        "default_model": text["default_model"] or "auto",
        "models": clean_models,
        "timeout": timeout,
    }


def save(db, value):
    """Store admin settings. An empty api_key keeps the saved key unless clear_api_key."""
    current = config(db)
    incoming = dict(value)
    if not incoming.get("api_key"):
        incoming["api_key"] = (
            "" if incoming.get("clear_api_key") is True else current["api_key"]
        )
    incoming.pop("clear_api_key", None)
    clean = validate({**current, **incoming})
    db.execute(
        "INSERT INTO settings(key,value) VALUES(?,?) ON CONFLICT(key) DO UPDATE SET value=excluded.value",
        (SETTINGS_KEY, json.dumps(clean)),
    )
    with _cache_lock:
        _cache.clear()
    return clean


def public(cfg):
    """Configuration safe to send to the browser (the API key is never returned)."""
    shown = {k: v for k, v in cfg.items() if k != "api_key"}
    shown["api_key_set"] = bool(cfg["api_key"])
    return shown


def _request(cfg, path, payload=None, timeout=None):
    url = cfg["url"]
    if cfg["api"] == "openai" and not url.endswith("/v1"):
        url += "/v1"
    headers = {"Content-Type": "application/json"}
    if cfg["api_key"]:
        headers["Authorization"] = "Bearer " + cfg["api_key"]
    data = json.dumps(payload).encode() if payload is not None else None
    req = urllib.request.Request(url + path, data=data, headers=headers)
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}), _NoRedirect())
    try:
        with opener.open(req, timeout=timeout or cfg["timeout"]) as reply:
            return json.loads(reply.read(MAX_REPLY))
    except urllib.error.HTTPError as exc:
        try:
            detail = json.loads(exc.read(4096)).get("error", "")
            if isinstance(detail, dict):
                detail = detail.get("message", "")
        except (ValueError, AttributeError, OSError):
            detail = ""
        raise AIError(
            f"Model service error {exc.code}" + (f": {detail}" if detail else "")
        ) from None
    except (OSError, ValueError):
        raise AIError(f"Model service unavailable at {cfg['url']}") from None


def _size(text):
    """Parse sizes like '9.7B' or '137M' into a number of parameters."""
    match = re.fullmatch(r"\s*([\d.]+)\s*([KMBT]?)\s*", str(text or ""), re.I)
    if not match:
        return 0
    scale = {"": 1, "K": 1e3, "M": 1e6, "B": 1e9, "T": 1e12}[match[2].upper()]
    return float(match[1]) * scale


def list_models(cfg, fresh=False):
    """Installed or served models: [{name, capabilities (list or None), size}]."""
    key = (cfg["api"], cfg["url"], cfg["api_key"])
    with _cache_lock:
        hit = _cache.get(key)
    if hit and not fresh and time.monotonic() - hit[0] < 60:
        return hit[1]
    models = []
    if cfg["api"] == "ollama":
        tags = _request(cfg, "/api/tags", timeout=10).get("models", [])
        for tag in tags:
            name = tag.get("name") or tag.get("model")
            if not isinstance(name, str):
                continue
            try:
                shown = _request(cfg, "/api/show", {"model": name}, timeout=10)
            except AIError:
                shown = {}
            capabilities = shown.get("capabilities")
            size = (tag.get("details") or {}).get("parameter_size") or (
                shown.get("details") or {}
            ).get("parameter_size", "")
            models.append({"name": name, "capabilities": capabilities, "size": size})
    else:
        for item in _request(cfg, "/models", timeout=10).get("data", []):
            if isinstance(item, dict) and isinstance(item.get("id"), str):
                models.append({"name": item["id"], "capabilities": None, "size": ""})
    with _cache_lock:
        _cache[key] = (time.monotonic(), models)
    return models


def _capable(model, needs):
    caps = model["capabilities"]
    if caps is None:  # Unknown (OpenAI-compatible servers): assume text chat only.
        return set(needs) <= {"completion"}
    return set(needs) <= set(caps)


def resolve(cfg, task):
    """Pick the model name to request for a task."""
    needs = TASKS[task]["needs"]
    choice = cfg["models"].get(task) or cfg["default_model"] or "auto"
    if choice != "auto":
        return choice
    if cfg["auto_model"]:
        return cfg["auto_model"]
    candidates = [m for m in list_models(cfg) if _capable(m, needs)]
    if not candidates:
        raise AIError(f"No available model can handle {TASKS[task]['label'].lower()}")
    return max(candidates, key=lambda m: _size(m["size"]))["name"]


def plan(cfg):
    """Which model each task would use right now, for the settings screen."""
    result = {}
    for task in TASKS:
        try:
            result[task] = resolve(cfg, task)
        except AIError as exc:
            result[task] = "Unavailable: " + str(exc)
    return result


def parse_json(text):
    """Parse a JSON object from a model reply, tolerating code fences or extra text."""
    try:
        return json.loads(text)
    except ValueError:
        pass
    start, end = text.find("{"), text.rfind("}")
    if start < 0 or end <= start:
        raise ValueError("Reply did not contain JSON")
    return json.loads(text[start : end + 1])


def context_size(messages, max_tokens):
    """A context window (tokens) big enough for the prompt plus the reply."""
    chars = sum(len(str(m.get("content", ""))) for m in messages)
    chars += sum(3000 * len(m.get("images") or []) for m in messages)  # ~1k tokens each
    needed = chars // 3 + max_tokens + 256  # ~3 characters per token, conservatively
    size = MIN_CONTEXT
    while size < needed and size < MAX_CONTEXT:
        size *= 2
    return min(size, MAX_CONTEXT)


def _openai_messages(messages):
    """Ollama-style messages (with optional base64 "images") to OpenAI format."""
    result = []
    for m in messages:
        images = m.get("images")
        if not images:
            result.append({k: v for k, v in m.items() if k != "images"})
            continue
        parts = [{"type": "text", "text": m.get("content", "")}]
        for b64 in images:
            mime = "image/png" if b64.startswith("iVBOR") else "image/jpeg"
            if b64.startswith("UklGR"):
                mime = "image/webp"
            parts.append(
                {"type": "image_url", "image_url": {"url": f"data:{mime};base64,{b64}"}}
            )
        result.append({"role": m["role"], "content": parts})
    return result


def chat(cfg, task, messages, *, json_mode=True, max_tokens=800):
    """Send a chat request for a task. Returns (reply_text, model_name).

    A message may carry "images": a list of base64-encoded images (needs a model
    with vision, such as the "images" task's model).
    """
    model = resolve(cfg, task)
    if cfg["api"] == "ollama":
        payload = {
            "model": model,
            "stream": False,
            "messages": messages,
            "options": {
                "temperature": 0,
                "num_predict": max_tokens,
                "num_ctx": context_size(messages, max_tokens),
            },
        }
        if json_mode:
            payload["format"] = "json"
        try:
            installed = list_models(cfg)
        except AIError:
            installed = []
        caps = next((m["capabilities"] for m in installed if m["name"] == model), None)
        if caps and "thinking" in caps:
            payload["think"] = False
        try:
            reply = _request(cfg, "/api/chat", payload)
        except AIError:
            if not json_mode:
                raise
            # Some models can't use Ollama's JSON mode; the prompt still asks for JSON.
            payload.pop("format")
            reply = _request(cfg, "/api/chat", payload)
        text = (reply.get("message") or {}).get("content")
    else:
        payload = {
            "model": model,
            "messages": _openai_messages(messages),
            "temperature": 0,
            "max_tokens": max_tokens,
        }
        if json_mode:
            payload["response_format"] = {"type": "json_object"}
        try:
            reply = _request(cfg, "/chat/completions", payload)
        except AIError:
            if not json_mode:
                raise
            # Some servers reject response_format; the prompt still asks for JSON.
            payload.pop("response_format")
            reply = _request(cfg, "/chat/completions", payload)
        choices = reply.get("choices") or [{}]
        text = (choices[0].get("message") or {}).get("content")
        model = reply.get("model") or model  # A router reports the model it chose.
    if not isinstance(text, str):
        raise AIError("Model returned an empty reply")
    return text, model
