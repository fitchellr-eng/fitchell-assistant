"""Универсальный stdlib-клиент для Gemini, OpenAI и Anthropic (без сторонних пакетов)."""

import base64
import json
from urllib import error, request

from security import mask_secrets


class LLMError(RuntimeError):
    pass


def _post_json(url: str, payload: dict, headers: dict, timeout: int) -> dict:
    data = json.dumps(payload).encode("utf-8")
    req = request.Request(url, data=data, headers=headers, method="POST")
    try:
        with request.urlopen(req, timeout=timeout) as resp:
            return json.loads(resp.read().decode("utf-8"))
    except error.HTTPError as exc:
        body = exc.read().decode("utf-8", errors="ignore")[:300]
        raise LLMError(mask_secrets(f"HTTP {exc.code}: {body}")) from exc
    except Exception as exc:  # noqa: BLE001
        raise LLMError(mask_secrets(f"Ошибка сети: {exc}")) from exc


def generate_reply(
    provider: str,
    api_key: str,
    model: str,
    system_prompt: str,
    history: list,
    timeout: int = 30,
) -> tuple:
    """Возвращает (text, input_tokens, output_tokens)."""
    prov = (provider or "none").lower().strip()
    if prov == "none":
        return (
            "ИИ-провайдер отключён (provider=none). Работают локальные команды /ivy и /health за 0 токенов.",
            0,
            0,
        )
    if not api_key or "PASTE_" in api_key:
        raise LLMError("В config.json не указан действующий api_key.")
    if not model:
        raise LLMError("В config.json не указана модель (model).")

    if prov == "gemini":
        url = (
            f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"
        )
        contents = []
        for msg in history:
            role = "model" if msg.get("role") == "assistant" else "user"
            contents.append({"role": role, "parts": [{"text": msg.get("content", "")}]})
        payload = {
            "system_instruction": {"parts": [{"text": system_prompt}]},
            "contents": contents,
        }
        headers = {
            "Content-Type": "application/json",
            "x-goog-api-key": api_key,
        }
        data = _post_json(url, payload, headers, timeout)
        candidates = data.get("candidates") or []
        parts = ((candidates[0].get("content") or {}).get("parts") or []) if candidates else []
        text_parts = [p.get("text", "") for p in parts if not p.get("thought") and p.get("text")]
        usage = data.get("usageMetadata") or {}
        in_tok = int(usage.get("promptTokenCount") or 0)
        out_tok = int(usage.get("candidatesTokenCount") or 0) + int(usage.get("thoughtsTokenCount") or 0)
        return ("\n".join(text_parts).strip() or "Пустой ответ модели.", in_tok, out_tok)

    if prov == "openai":
        url = "https://api.openai.com/v1/chat/completions"
        messages = [{"role": "system", "content": system_prompt}]
        for msg in history:
            messages.append({"role": msg.get("role", "user"), "content": msg.get("content", "")})
        payload = {"model": model, "messages": messages}
        headers = {
            "Content-Type": "application/json",
            "Authorization": f"Bearer {api_key}",
        }
        data = _post_json(url, payload, headers, timeout)
        choices = data.get("choices") or []
        text = ((choices[0].get("message") or {}).get("content") or "").strip() if choices else ""
        usage = data.get("usage") or {}
        return (text or "Пустой ответ модели.", int(usage.get("prompt_tokens") or 0), int(usage.get("completion_tokens") or 0))

    if prov == "anthropic":
        url = "https://api.anthropic.com/v1/messages"
        messages = [
            {"role": msg.get("role", "user"), "content": msg.get("content", "")}
            for msg in history
        ]
        payload = {
            "model": model,
            "max_tokens": 1024,
            "system": system_prompt,
            "messages": messages,
        }
        headers = {
            "Content-Type": "application/json",
            "x-api-key": api_key,
            "anthropic-version": "2023-06-01",
        }
        data = _post_json(url, payload, headers, timeout)
        blocks = data.get("content") or []
        text_parts = [b.get("text", "") for b in blocks if b.get("type") == "text"]
        usage = data.get("usage") or {}
        return ("\n".join(text_parts).strip() or "Пустой ответ модели.", int(usage.get("input_tokens") or 0), int(usage.get("output_tokens") or 0))

    raise LLMError(f"Неизвестный провайдер: {provider}. Допустимо: gemini, openai, anthropic, none.")


def transcribe_audio_gemini(
    api_key: str,
    model: str,
    audio_bytes: bytes,
    mime_type: str = "audio/ogg",
    timeout: int = 60,
) -> tuple:
    """Расшифровывает голосовое сообщение через Gemini API (inlineData).
    Возвращает (text, input_tokens, output_tokens).
    """
    if not api_key or "PASTE_" in api_key:
        raise LLMError("В config.json не указан действующий api_key для расшифровки аудио.")
    if not model:
        raise LLMError("В config.json не указана модель (model).")
    if not audio_bytes:
        raise LLMError("Получен пустой аудиофайл.")

    url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"
    encoded = base64.b64encode(audio_bytes).decode("ascii")
    payload = {
        "contents": [
            {
                "role": "user",
                "parts": [
                    {
                        "text": (
                            "Точно расшифруй речь из аудиозаписи на языке оригинала. "
                            "Верни только распознанный текст, без комментариев и пояснений."
                        )
                    },
                    {
                        "inlineData": {
                            "mimeType": mime_type or "audio/ogg",
                            "data": encoded,
                        }
                    },
                ],
            }
        ]
    }
    headers = {
        "Content-Type": "application/json",
        "x-goog-api-key": api_key,
    }
    data = _post_json(url, payload, headers, timeout)
    candidates = data.get("candidates") or []
    parts = ((candidates[0].get("content") or {}).get("parts") or []) if candidates else []
    text_parts = [p.get("text", "") for p in parts if not p.get("thought") and p.get("text")]
    usage = data.get("usageMetadata") or {}
    in_tok = int(usage.get("promptTokenCount") or 0)
    out_tok = int(usage.get("candidatesTokenCount") or 0) + int(usage.get("thoughtsTokenCount") or 0)
    return ("\n".join(text_parts).strip(), in_tok, out_tok)
