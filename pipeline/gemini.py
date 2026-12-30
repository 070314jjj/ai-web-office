"""Google Gemini REST 클라이언트 (표준 라이브러리 urllib 만 사용).

- 키는 환경변수 / .env 에서만 읽고, 요청 헤더로만 보냅니다. 로그·상태 파일에 남기지 않습니다.
- 모델명은 2026-12 공식 문서(ai.google.dev/gemini-api/docs/pricing, /models)에서
  무료 티어로 제공되는 Flash 모델을 기본값(gemini-3.8-flash)으로 두었습니다.
  (기존 gemini-2.5-flash 는 deprecated 되어 gemini-3.5-flash-lite 로 자동 라우팅됩니다.)
- GEMINI_MODEL 환경변수 또는 config.json 의 gemini.model 로 바꿀 수 있습니다.
"""
from __future__ import annotations

import json
import socket
import urllib.error
import urllib.request

from . import config as config_mod

API_BASE = "https://generativelanguage.googleapis.com/v1beta/models"


class GeminiError(Exception):
    """Gemini 호출 실패. 사용자에게 보여 줄 한국어 메시지를 담습니다."""

    def __init__(self, message: str, status_code: int | None = None, detail: str = ""):
        super().__init__(message)
        self.message = message
        self.status_code = status_code
        self.detail = detail


def _friendly_http_error(code: int, raw: str) -> str:
    snippet = raw.strip().replace("\n", " ")[:300]
    if code in (400, 401, 403):
        return f"API 키가 올바르지 않거나 이 모델을 쓸 권한이 없습니다. (HTTP {code}) {snippet}"
    if code == 404:
        return f"모델을 찾을 수 없습니다. (HTTP 404) {snippet}"
    if code == 429:
        return f"무료 호출 한도를 넘었습니다. 잠시 뒤에 다시 시도하세요. (HTTP 429) {snippet}"
    if code >= 500:
        return f"Gemini 서버가 잠시 응답하지 않습니다. (HTTP {code}) {snippet}"
    return f"Gemini 요청 실패 (HTTP {code}) {snippet}"


def _post(url: str, body: dict, api_key: str, timeout: int) -> dict:
    data = json.dumps(body, ensure_ascii=False).encode("utf-8")
    req = urllib.request.Request(
        url,
        data=data,
        method="POST",
        headers={
            "Content-Type": "application/json",
            "x-goog-api-key": api_key,
            "User-Agent": "ai-web-office/1.0",
        },
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        raw = ""
        try:
            raw = exc.read().decode("utf-8", errors="replace")
        except Exception:
            pass
        raise GeminiError(_friendly_http_error(exc.code, raw), status_code=exc.code, detail=raw[:500]) from exc
    except (socket.timeout, TimeoutError) as exc:
        raise GeminiError(f"Gemini 응답이 {timeout}초 안에 오지 않았습니다.", detail=str(exc)) from exc
    except urllib.error.URLError as exc:
        raise GeminiError(f"인터넷 연결 문제로 Gemini에 요청하지 못했습니다: {exc.reason}", detail=str(exc)) from exc
    except json.JSONDecodeError as exc:
        raise GeminiError("Gemini 응답을 해석하지 못했습니다.", detail=str(exc)) from exc


def _extract_text(payload: dict) -> str:
    feedback = payload.get("promptFeedback") or {}
    if feedback.get("blockReason"):
        raise GeminiError(f"Gemini가 요청을 거부했습니다: {feedback.get('blockReason')}")
    candidates = payload.get("candidates") or []
    if not candidates:
        raise GeminiError("Gemini 응답에 결과가 없습니다.")
    cand = candidates[0]
    parts = ((cand.get("content") or {}).get("parts")) or []
    texts = []
    for part in parts:
        if part.get("thought"):
            continue  # 사고 과정(thinking) 텍스트는 결과물에서 제외
        if isinstance(part.get("text"), str):
            texts.append(part["text"])
    text = "".join(texts).strip()
    if not text:
        finish = cand.get("finishReason") or "UNKNOWN"
        if finish == "MAX_TOKENS":
            raise GeminiError("Gemini 응답이 토큰 한도에서 잘렸습니다. 다시 시도해 주세요.")
        raise GeminiError(f"Gemini가 빈 응답을 보냈습니다. (finishReason: {finish})")
    return text


def generate(
    prompt: str,
    system: str | None = None,
    cfg: dict | None = None,
    api_key: str | None = None,
    timeout: int | None = None,
    max_output_tokens: int | None = None,
) -> tuple[str, str]:
    """Gemini generateContent 호출. (텍스트, 사용한 모델명) 을 반환합니다."""
    cfg = cfg or config_mod.load_config()
    key = (api_key if api_key is not None else config_mod.get_api_key()) or ""
    if not key.strip():
        raise GeminiError(
            "GEMINI_API_KEY 가 설정되지 않았습니다. ai-web-office/.env 파일(또는 GitHub Actions secret)에 키를 넣어 주세요."
        )

    gem = cfg.get("gemini", {})
    models: list[str] = []
    for name in [gem.get("model", "gemini-3.8-flash"), *(gem.get("fallback_models") or [])]:
        if name and name not in models:
            models.append(name)

    body: dict = {"contents": [{"role": "user", "parts": [{"text": prompt}]}]}
    if system:
        body["system_instruction"] = {"parts": [{"text": system}]}
    if max_output_tokens:
        body["generationConfig"] = {"maxOutputTokens": int(max_output_tokens)}

    last_error: GeminiError | None = None
    for model in models:
        url = f"{API_BASE}/{model}:generateContent"
        try:
            payload = _post(url, body, key.strip(), int(timeout or 120))
            return _extract_text(payload), model
        except GeminiError as exc:
            last_error = exc
            # 모델을 찾지 못한 경우(404)에만 다음 폴백 모델을 시도합니다.
            if exc.status_code == 404:
                continue
            raise
    if last_error:
        raise last_error
    raise GeminiError("사용할 수 있는 Gemini 모델이 없습니다.")


def list_models(api_key: str | None = None, timeout: int = 30) -> list[str]:
    """연결 확인용: 이 키로 쓸 수 있는 모델 이름 목록."""
    key = (api_key if api_key is not None else config_mod.get_api_key()) or ""
    if not key.strip():
        raise GeminiError("GEMINI_API_KEY 가 설정되지 않았습니다.")
    req = urllib.request.Request(
        f"{API_BASE}?pageSize=200",
        headers={"x-goog-api-key": key.strip(), "User-Agent": "ai-web-office/1.0"},
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            data = json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        raw = ""
        try:
            raw = exc.read().decode("utf-8", errors="replace")
        except Exception:
            pass
        raise GeminiError(_friendly_http_error(exc.code, raw), status_code=exc.code) from exc
    except Exception as exc:  # noqa: BLE001
        raise GeminiError(f"모델 목록을 가져오지 못했습니다: {exc}") from exc
    names = []
    for m in data.get("models", []):
        name = str(m.get("name", ""))
        if name.startswith("models/"):
            name = name[len("models/"):]
        names.append(name)
    return names
