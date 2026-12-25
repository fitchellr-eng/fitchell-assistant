"""Универсальный stdlib-клиент для Gemini, OpenAI (Codex) и Anthropic (Claude).

Работает без сторонних пакетов.
- Текст и фото (vision): gemini, openai, anthropic.
- Аудио/голосовые: OpenAI (/v1/audio/transcriptions, по умолчанию gpt-transcribe)
  и Gemini (inlineData). У Anthropic Messages API нет встроенного STT.
"""

import base64
import json
import uuid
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


def _build_multipart(fields: dict, file_field: str, filename: str, content_type: str, file_bytes: bytes) -> tuple:
    boundary = f"----AssistantBoundary{uuid.uuid4().hex}"
    chunks = []
    for k, v in fields.items():
        if v is None or v == "":
            continue
        chunks.append(
            f"--{boundary}\r\n"
            f'Content-Disposition: form-data; name="{k}"\r\n\r\n'
            f"{v}\r\n".encode("utf-8")
        )
    safe_name = (filename or "audio.ogg").replace('"', "").replace("\r", "").replace("\n", "")
    chunks.append(
        f"--{boundary}\r\n"
        f'Content-Disposition: form-data; name="{file_field}"; filename="{safe_name}"\r\n'
        f"Content-Type: {content_type or 'application/octet-stream'}\r\n\r\n".encode("utf-8")
    )
    chunks.append(file_bytes)
    chunks.append(f"\r\n--{boundary}--\r\n".encode("utf-8"))
    return (b"".join(chunks), f"multipart/form-data; boundary={boundary}")


def generate_reply(
    provider: str,
    api_key: str,
    model: str,
    system_prompt: str,
    history: list,
    timeout: int = 30,
    image_bytes: bytes = None,
    image_mime: str = "image/jpeg",
) -> tuple:
    """Возвращает (text, input_tokens, output_tokens).
    При передаче image_bytes добавляет изображение к последнему сообщению пользователя.
    """
    prov = (provider or "none").lower().strip()
    if prov == "none":
        return (
            "ИИ-провайдер отключён (provider=none). Работают локальные команды /ivy, /health, /status и /usage за 0 токенов.",
            0,
            0,
        )
    if not api_key or "PASTE_" in api_key:
        raise LLMError("В config.json не указан действующий api_key.")
    if not model:
        raise LLMError("В config.json не указана модель (model).")

    encoded_img = base64.b64encode(image_bytes).decode("ascii") if image_bytes else ""

    if prov == "gemini":
        url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"
        contents = []
        for idx, msg in enumerate(history):
            role = "model" if msg.get("role") == "assistant" else "user"
            parts = [{"text": msg.get("content", "")}]
            if encoded_img and idx == len(history) - 1 and role == "user":
                parts.append({"inlineData": {"mimeType": image_mime or "image/jpeg", "data": encoded_img}})
            contents.append({"role": role, "parts": parts})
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
        for idx, msg in enumerate(history):
            role = msg.get("role", "user")
            text = msg.get("content", "")
            if encoded_img and idx == len(history) - 1 and role == "user":
                messages.append({
                    "role": role,
                    "content": [
                        {"type": "text", "text": text},
                        {"type": "image_url", "image_url": {"url": f"data:{image_mime or 'image/jpeg'};base64,{encoded_img}"}},
                    ],
                })
            else:
                messages.append({"role": role, "content": text})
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
        messages = []
        for idx, msg in enumerate(history):
            role = msg.get("role", "user")
            text = msg.get("content", "")
            if encoded_img and idx == len(history) - 1 and role == "user":
                messages.append({
                    "role": role,
                    "content": [
                        {
                            "type": "image",
                            "source": {
                                "type": "base64",
                                "media_type": image_mime or "image/jpeg",
                                "data": encoded_img,
                            },
                        },
                        {"type": "text", "text": text},
                    ],
                })
            else:
                messages.append({"role": role, "content": text})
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
        raise LLMError("В config.json не указан действующий api_key для расшифровки аудио (Gemini).")
    if not model:
        raise LLMError("В config.json не указана модель (model) для Gemini.")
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


def transcribe_audio_openai(
    api_key: str,
    model: str,
    audio_bytes: bytes,
    filename: str = "voice.ogg",
    mime_type: str = "audio/ogg",
    language: str = "",
    timeout: int = 60,
) -> tuple:
    """Расшифровывает голосовое сообщение через OpenAI Audio Transcriptions API.
    Актуальная рекомендуемая модель: gpt-transcribe.
    Возвращает (text, input_tokens, output_tokens).
    """
    if not api_key or "PASTE_" in api_key:
        raise LLMError("В config.json не указан действующий api_key для расшифровки аудио (OpenAI).")
    if not audio_bytes:
        raise LLMError("Получен пустой аудиофайл.")

    use_model = (model or "gpt-transcribe").strip()
    body, content_type = _build_multipart(
        fields={"model": use_model, "language": language},
        file_field="file",
        filename=filename or "voice.ogg",
        content_type=mime_type or "audio/ogg",
        file_bytes=audio_bytes,
    )
    url = "https://api.openai.com/v1/audio/transcriptions"
    req = request.Request(
        url,
        data=body,
        headers={
            "Authorization": f"Bearer {api_key}",
            "Content-Type": content_type,
        },
        method="POST",
    )
    try:
        with request.urlopen(req, timeout=timeout) as resp:
            data = json.loads(resp.read().decode("utf-8"))
    except error.HTTPError as exc:
        err_body = exc.read().decode("utf-8", errors="ignore")[:300]
        raise LLMError(mask_secrets(f"OpenAI HTTP {exc.code}: {err_body}")) from exc
    except Exception as exc:  # noqa: BLE001
        raise LLMError(mask_secrets(f"Ошибка сети OpenAI Audio: {exc}")) from exc

    text = str(data.get("text") or "").strip()
    usage = data.get("usage") or {}
    in_tok = int(usage.get("input_tokens") or 0)
    out_tok = int(usage.get("output_tokens") or 0)
    return (text, in_tok, out_tok)
