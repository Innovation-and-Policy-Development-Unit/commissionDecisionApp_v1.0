"""
Google Gemini API wrapper for CDP/CMS AI features (Google AI Studio, paid tier).

Configure via:
  GEMINI_API_KEY
  GEMINI_MODEL_HAIKU  — fast / high-volume (checklist, feedback, classification)
  GEMINI_MODEL_SONNET — reasoning / drafting (briefs, minutes, similarity)

Function names/tiers ("haiku"/"sonnet") are kept as internal labels for a 1:1 mapping
from the previous Claude integration — they no longer refer to Anthropic models.
"""

from __future__ import annotations

import base64
import json
import logging
import os
import re
from typing import Any, Literal

logger = logging.getLogger("scdms.app")

ModelTier = Literal["haiku", "sonnet"]

# Rolling aliases (not pinned snapshots) — Google periodically retires pinned
# model IDs for new API keys/projects (e.g. gemini-2.5-flash-lite 404s on new
# projects as of Aug 2026); the -latest aliases track whatever generation is
# current so this doesn't need a code change every time Google cycles models.
_CURRENT_DEFAULTS: dict[ModelTier, str] = {
    "sonnet": "gemini-3.8-flash",
    "haiku": "gemini-3.5-flash-lite",
}


def _settings_attr(name: str, default: str = "") -> str:
    # 1. Runtime override stored in SystemSetting (admin-configurable via the
    #    Administration panel). Takes precedence so a key entered in the UI works
    #    without redeploying / editing .env.
    try:
        from ..models import SystemSetting

        stored = (SystemSetting.get_val(name) or "").strip()
        if stored:
            return stored
    except Exception:
        pass

    # 2. Django settings / environment (.env).
    try:
        from django.conf import settings

        return getattr(settings, name, None) or os.environ.get(name, default)
    except Exception:
        return os.environ.get(name, default)


def resolve_gemini_api_key() -> str:
    """
    Active Gemini API key: Admin SystemSetting overrides environment/.env.
    """
    try:
        from tracker.models import SystemSetting

        db_key = (SystemSetting.get_val("GEMINI_API_KEY") or "").strip()
        if db_key:
            return db_key
    except Exception:
        pass
    return (_settings_attr("GEMINI_API_KEY") or "").strip()


def gemini_config_diagnostics() -> dict:
    """Non-secret summary for Admin → System Config."""
    db_key = ""
    try:
        from tracker.models import SystemSetting

        db_key = (SystemSetting.get_val("GEMINI_API_KEY") or "").strip()
    except Exception:
        pass
    env_key = (_settings_attr("GEMINI_API_KEY") or "").strip()
    active = resolve_gemini_api_key()
    if db_key:
        source = "admin_settings"
    elif env_key:
        source = "environment"
    else:
        source = "none"
    return {
        "source": source,
        "api_key_configured": bool(active),
        "admin_key_set": bool(db_key),
        "env_key_set": bool(env_key),
        "model_haiku": get_model_id("haiku"),
        "model_sonnet": get_model_id("sonnet"),
    }


def get_gemini_client():
    """Return a Gemini client, or None if the API key is missing."""
    api_key = resolve_gemini_api_key()
    if not api_key:
        logger.warning("GEMINI_API_KEY not set — AI features are disabled.")
        return None
    try:
        from google import genai

        return genai.Client(api_key=api_key)
    except ImportError:
        logger.error("google-genai package not installed — run: pip install google-genai")
        return None


def ai_enabled() -> bool:
    # The master switch (Administration → System config) turns every AI feature
    # off without removing the key; callers already fall back when this is False.
    from . import privacy

    # Dry run counts as enabled: features run and record their requests, nothing is sent.
    return (bool(resolve_gemini_api_key()) or privacy.dry_run_enabled()) and privacy.ai_master_enabled()


def get_model_id(tier: ModelTier = "haiku") -> str:
    default = _CURRENT_DEFAULTS[tier]
    if tier == "sonnet":
        raw = _settings_attr("GEMINI_MODEL_SONNET", default)
    else:
        raw = _settings_attr("GEMINI_MODEL_HAIKU", default)
    return (raw or default).strip()


def _api_error_message(exc: Exception) -> str:
    try:
        from google.genai import errors
    except ImportError:
        return str(exc)
    if isinstance(exc, errors.APIError):
        return f"Gemini API HTTP {exc.code}: {exc.message or str(exc)}"
    return str(exc)


_RETRYABLE_HTTP_CODES = ("429", "500", "502", "503", "504")
_RETRYABLE_KEYWORDS = (
    "timeout", "timed out", "connection", "overloaded",
    "high demand", "temporarily unavailable", "unavailable",
)


def is_retryable_ai_error(message: str) -> bool:
    """True for transient AI-provider errors worth an automatic retry — rate
    limits, momentary overload, timeouts — as opposed to permanent failures
    (missing API key, bad request, invalid response) that won't resolve
    themselves no matter how many times the call is repeated."""
    if not message:
        return False
    msg = message.lower()
    if any(f"http {code}" in msg for code in _RETRYABLE_HTTP_CODES):
        return True
    return any(kw in msg for kw in _RETRYABLE_KEYWORDS)


def _extract_text(response) -> str:
    return (getattr(response, "text", None) or "").strip()


_FENCE_RE = re.compile(r"^```(?:json)?\s*|\s*```$", re.MULTILINE)


def _parse_json_text(text: str) -> Any:
    cleaned = _FENCE_RE.sub("", text.strip()).strip()
    return json.loads(cleaned)


def complete_text_with_error(
    *,
    system: str,
    user: str,
    tier: ModelTier = "haiku",
    max_tokens: int = 8192,
    _json_output: bool = False,
) -> tuple[str | None, str | None]:
    """Returns (text, error_message). On success error is None."""
    from . import privacy

    if not privacy.ai_master_enabled():
        return None, privacy.DISABLED_MESSAGE
    model = get_model_id(tier)
    # Per-feature switch and sensitive-case rule, whichever feature is calling.
    blocked = privacy.call_gate()
    if blocked:
        privacy.record_outbound(status="blocked", reason=blocked, model=model)
        return None, blocked
    masker = privacy.Masker()
    try:
        privacy.check_egress([system, user])
        masked_system, masked_user = masker.mask_all(system, user)
    except privacy.EgressBlocked as exc:
        privacy.record_outbound(status="blocked", reason=str(exc), model=model)
        return None, str(exc)
    if privacy.dry_run_enabled():
        privacy.record_outbound(status="dry_run", system=masked_system, user=masked_user, model=model, masker=masker)
        return None, privacy.DRY_RUN_MESSAGE
    client = get_gemini_client()
    if client is None:
        return None, "GEMINI_API_KEY is not set"

    try:
        from google.genai import types

        response = client.models.generate_content(
            model=model,
            contents=masked_user,
            config=types.GenerateContentConfig(
                system_instruction=masked_system,
                max_output_tokens=max_tokens,
            ),
        )
        text = _extract_text(response)
        privacy.record_outbound(status="sent", system=masked_system, user=masked_user, model=model,
                                masker=masker, reply=text)
        if not text:
            return None, f"Gemini returned empty content (model={model})"
        return masker.unmask(text, json_safe=_json_output), None
    except Exception as exc:
        logger.exception("GEMINI_TEXT_FAIL | model=%s | %s", model, exc)
        privacy.record_outbound(status="failed", system=masked_system, user=masked_user, model=model,
                                masker=masker, reason=_api_error_message(exc))
        return None, _api_error_message(exc)


def complete_text(
    *,
    system: str,
    user: str,
    tier: ModelTier = "haiku",
    max_tokens: int = 8192,
) -> str | None:
    """Single user turn; returns assistant text or None on failure."""
    text, _err = complete_text_with_error(
        system=system, user=user, tier=tier, max_tokens=max_tokens
    )
    return text


def complete_json_with_error(
    *,
    system: str,
    user: str,
    tier: ModelTier = "haiku",
    max_tokens: int = 8192,
) -> tuple[Any | None, str | None]:
    """Structured JSON response. Returns (data, error_message)."""
    sys = (
        f"{system.strip()}\n\n"
        "Respond with valid JSON only. No markdown code fences or commentary."
    )
    text, err = complete_text_with_error(
        system=sys, user=user, tier=tier, max_tokens=max_tokens, _json_output=True
    )
    if err:
        return None, err
    try:
        return _parse_json_text(text), None
    except json.JSONDecodeError as exc:
        logger.error("GEMINI_JSON_PARSE_FAIL | %s | body=%r", exc, text[:500])
        return None, f"Gemini returned invalid JSON: {exc}"


def complete_json(
    *,
    system: str,
    user: str,
    tier: ModelTier = "haiku",
    max_tokens: int = 8192,
) -> dict | list | None:
    """Structured JSON response (object or array)."""
    data, _err = complete_json_with_error(
        system=system, user=user, tier=tier, max_tokens=max_tokens
    )
    return data


def complete_json_with_images(
    *,
    system: str,
    user_text: str,
    images: list[tuple[str, str]],
    tier: ModelTier = "sonnet",
    max_tokens: int = 8192,
) -> tuple[Any | None, str | None]:
    """Vision: images as list of (media_type, base64_data). Returns parsed JSON."""
    from . import privacy

    if not privacy.ai_master_enabled():
        return None, privacy.DISABLED_MESSAGE
    model = get_model_id(tier)
    # Per-feature switch and sensitive-case rule, whichever feature is calling.
    blocked = privacy.call_gate()
    if blocked:
        privacy.record_outbound(status="blocked", reason=blocked, model=model)
        return None, blocked
    # Page images can't be masked, so they only go out if an admin allows it.
    if not privacy.images_allowed():
        privacy.record_outbound(status="blocked", reason=privacy.IMAGES_MESSAGE, model=model, images=len(images or []))
        return None, privacy.IMAGES_MESSAGE
    if not images:
        return None, "No images provided for vision extraction"
    masker = privacy.Masker()
    try:
        privacy.check_egress([system, user_text])
        sys, masked_user = masker.mask_all(
            f"{system.strip()}\n\n"
            "Respond with valid JSON only. No markdown code fences or commentary.",
            user_text,
        )
    except privacy.EgressBlocked as exc:
        privacy.record_outbound(status="blocked", reason=str(exc), model=model, images=len(images))
        return None, str(exc)
    if privacy.dry_run_enabled():
        privacy.record_outbound(status="dry_run", system=sys, user=masked_user, model=model, masker=masker,
                                images=len(images[:10]))
        return None, privacy.DRY_RUN_MESSAGE
    client = get_gemini_client()
    if client is None:
        return None, "GEMINI_API_KEY is not set"

    try:
        from google.genai import types

        parts: list[types.Part] = []
        for media_type, b64 in images[:10]:
            parts.append(types.Part.from_bytes(data=base64.b64decode(b64), mime_type=media_type))
        parts.append(types.Part.from_text(text=masked_user))

        response = client.models.generate_content(
            model=model,
            contents=parts,
            config=types.GenerateContentConfig(
                system_instruction=sys,
                max_output_tokens=max_tokens,
            ),
        )
        text = _extract_text(response)
        privacy.record_outbound(status="sent", system=sys, user=masked_user, model=model, masker=masker,
                                reply=text, images=len(images[:10]))
        if not text:
            return None, f"Gemini returned empty content (model={model})"
        return _parse_json_text(masker.unmask(text, json_safe=True)), None
    except Exception as exc:
        logger.exception("GEMINI_VISION_FAIL | %s", exc)
        privacy.record_outbound(status="failed", system=sys, user=masked_user, model=model, masker=masker,
                                reason=_api_error_message(exc), images=len(images[:10]))
        return None, _api_error_message(exc)


def complete_chat_with_error(
    *,
    system: str,
    messages: list[dict[str, str]],
    tier: ModelTier = "haiku",
    max_tokens: int = 4096,
) -> tuple[str | None, str | None]:
    """Multi-turn chat. messages: [{\"role\": \"user\"|\"assistant\", \"content\": \"...\"}, ...]."""
    from . import privacy

    if not privacy.ai_master_enabled():
        return None, privacy.DISABLED_MESSAGE
    model = get_model_id(tier)
    # Per-feature switch and sensitive-case rule, whichever feature is calling.
    blocked = privacy.call_gate()
    if blocked:
        privacy.record_outbound(status="blocked", reason=blocked, model=model)
        return None, blocked
    masker = privacy.Masker()
    try:
        privacy.check_egress([system, *[m.get("content", "") for m in messages]])
        masked_system, *masked_turns = masker.mask_all(system, *[m.get("content", "") for m in messages])
    except privacy.EgressBlocked as exc:
        privacy.record_outbound(status="blocked", reason=str(exc), model=model)
        return None, str(exc)
    transcript = "\n\n".join(
        f"[{'user' if m.get('role') == 'user' else 'model'}] {masked}" for m, masked in zip(messages, masked_turns)
    )
    if privacy.dry_run_enabled():
        privacy.record_outbound(status="dry_run", system=masked_system, user=transcript, model=model, masker=masker)
        return None, privacy.DRY_RUN_MESSAGE
    client = get_gemini_client()
    if client is None:
        return None, "GEMINI_API_KEY is not set"

    try:
        from google.genai import types

        contents = [
            types.Content(
                role="user" if m.get("role") == "user" else "model",
                parts=[types.Part.from_text(text=masked)],
            )
            for m, masked in zip(messages, masked_turns)
        ]
        response = client.models.generate_content(
            model=model,
            contents=contents,
            config=types.GenerateContentConfig(
                system_instruction=masked_system,
                max_output_tokens=max_tokens,
            ),
        )
        text = _extract_text(response)
        privacy.record_outbound(status="sent", system=masked_system, user=transcript, model=model,
                                masker=masker, reply=text)
        if not text:
            return None, f"Gemini returned empty content (model={model})"
        return masker.unmask(text), None
    except Exception as exc:
        logger.exception("GEMINI_CHAT_FAIL | model=%s | %s", model, exc)
        privacy.record_outbound(status="failed", system=masked_system, user=transcript, model=model,
                                masker=masker, reason=_api_error_message(exc))
        return None, _api_error_message(exc)
