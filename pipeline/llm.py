"""공통 LLM 호출 모듈 — 무료 API 멀티 라우팅 (Groq + Google Gemini).

- 두 키(GEMINI_API_KEY, GROQ_API_KEY) 중 '설정된 키'만으로 자동 동작합니다.
- 역할별 우선순위(기본값):
    · 시장조사원(researcher) / 검수원(qa) : Groq 우선 → 실패·한도 초과 시 Gemini 자동 폴백
    · 제작자(builder) / 배포원(publisher) : Gemini 우선 → 실패·한도 초과 시 Groq 자동 폴백
- Groq 은 OpenAI 호환 엔드포인트(https://api.groq.com/openai/v1/chat/completions)를 표준 라이브러리로 호출합니다.
- 키 값은 환경변수/.env 에서만 읽고, 로그·상태·오류 메시지에 절대 찍지 않습니다.
"""
from __future__ import annotations

import json
import os
import socket
import urllib.error
import urllib.request

from . import config as config_mod
from . import gemini as gemini_mod

GROQ_URL = "https://api.groq.com/openai/v1/chat/completions"
ROLES = ("researcher", "builder", "qa", "publisher")
DEFAULT_ROUTING = {
    "researcher": ["groq", "gemini"],
    "qa": ["groq", "gemini"],
    "builder": ["gemini", "groq"],
    "publisher": ["gemini", "groq"],
}
ENGINE_LABEL = {"groq": "Groq", "gemini": "Gemini"}


class LLMError(Exception):
    def __init__(self, message: str, attempts: list[str] | None = None):
        super().__init__(message)
        self.message = message
        self.attempts = attempts or []


def _keys() -> dict:
    config_mod.load_dotenv()
    return {
        "gemini": (os.environ.get("GEMINI_API_KEY") or "").strip(),
        "groq": (os.environ.get("GROQ_API_KEY") or "").strip(),
    }


def _gemini_models(cfg: dict) -> list[str]:
    gem = cfg.get("gemini", {})
    out = []
    for name in [gem.get("model") or "gemini-3.8-flash", *(gem.get("fallback_models") or [])]:
        if name and name not in out:
            out.append(name)
    return out


def _groq_models(cfg: dict) -> list[str]:
    g = cfg.get("llm", {}).get("groq", {})
    env_model = (os.environ.get("GROQ_MODEL") or "").strip()
    primary = env_model or g.get("model") or "openai/gpt-oss-120b"
    out = []
    for name in [primary, *(g.get("fallback_models") or [])]:
        if name and name not in out:
            out.append(name)
    return out


def role_plan(cfg: dict | None = None) -> dict:
    """역할별로 어떤 엔진이 배정됐는지(설정된 키 기준) 반환."""
    cfg = cfg or config_mod.load_config()
    keys = _keys()
    routing = {**DEFAULT_ROUTING, **(cfg.get("llm", {}).get("routing") or {})}
    plan = {}
    for role in ROLES:
        order = [e for e in routing.get(role, DEFAULT_ROUTING.get(role, ["gemini", "groq"])) if e in ("groq", "gemini")]
        if not order:
            order = list(DEFAULT_ROUTING[role])
        available = [e for e in order if keys.get(e)]
        engine = available[0] if available else None
        if engine == "groq":
            model = _groq_models(cfg)[0]
        elif engine == "gemini":
            model = _gemini_models(cfg)[0]
        else:
            model = None
        plan[role] = {
            "engine": engine,
            "engine_label": ENGINE_LABEL.get(engine, "없음") if engine else "키 없음",
            "model": model,
            "order": order,
            "available": available,
        }
    return plan


def public_llm_info(cfg: dict | None = None) -> dict:
    """UI/상태 파일에 노출해도 안전한 엔진 배정 정보(키 값 없음)."""
    cfg = cfg or config_mod.load_config()
    keys = _keys()
    plan = role_plan(cfg)
    return {
        "keys_configured": {"gemini": bool(keys["gemini"]), "groq": bool(keys["groq"])},
        "any_key_configured": bool(keys["gemini"] or keys["groq"]),
        "roles": {
            r: {"engine": p["engine"], "engine_label": p["engine_label"], "model": p["model"], "order": p["order"]}
            for r, p in plan.items()
        },
    }


def _groq_call(model: str, prompt: str, system: str | None, api_key: str, timeout: int, max_output_tokens: int | None) -> str:
    messages = []
    if system:
        messages.append({"role": "system", "content": system})
    messages.append({"role": "user", "content": prompt})
    body: dict = {"model": model, "messages": messages}
    if max_output_tokens:
        body["max_tokens"] = int(max_output_tokens)
    data = json.dumps(body, ensure_ascii=False).encode("utf-8")
    req = urllib.request.Request(
        GROQ_URL,
        data=data,
        method="POST",
        headers={
            "Content-Type": "application/json",
            "Authorization": f"Bearer {api_key}",
            "User-Agent": "ai-web-office/1.0",
        },
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            payload = json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        raw = ""
        try:
            raw = exc.read().decode("utf-8", errors="replace")
        except Exception:
            pass
        snippet = raw.strip().replace("\n", " ")[:200]
        if exc.code in (400, 401, 403):
            msg = f"Groq API 키가 올바르지 않거나 권한이 없습니다. (HTTP {exc.code})"
        elif exc.code == 404:
            msg = f"Groq 모델을 찾을 수 없습니다: {model} (HTTP 404)"
        elif exc.code == 429:
            msg = f"Groq 무료 호출 한도 초과 (HTTP 429)"
        elif exc.code >= 500:
            msg = f"Groq 서버 오류 (HTTP {exc.code})"
        else:
            msg = f"Groq 요청 실패 (HTTP {exc.code}) {snippet}"
        err = gemini_mod.GeminiError(msg, status_code=exc.code, detail=snippet)
        raise err from exc
    except (socket.timeout, TimeoutError) as exc:
        raise gemini_mod.GeminiError(f"Groq 응답이 {timeout}초 안에 오지 않았습니다.") from exc
    except urllib.error.URLError as exc:
        raise gemini_mod.GeminiError(f"인터넷 연결 문제로 Groq에 요청하지 못했습니다: {exc.reason}") from exc
    except json.JSONDecodeError as exc:
        raise gemini_mod.GeminiError("Groq 응답을 해석하지 못했습니다.") from exc

    try:
        content = payload["choices"][0]["message"]["content"]
    except Exception as exc:  # noqa: BLE001
        raise gemini_mod.GeminiError("Groq 응답에 결과가 없습니다.") from exc
    text = (content or "").strip()
    if not text:
        raise gemini_mod.GeminiError("Groq가 빈 응답을 보냈습니다.")
    return text


def generate(
    prompt: str,
    system: str | None = None,
    role: str = "builder",
    cfg: dict | None = None,
    timeout: int | None = None,
    max_output_tokens: int | None = None,
    log_fn=None,
) -> tuple[str, dict]:
    """역할(role)에 맞는 무료 엔진을 우선 호출하고, 실패/한도 초과 시 다른 엔진으로 자동 폴백.

    반환: (텍스트, {"engine": "groq"|"gemini", "model": "...", "attempts": [...]})
    """
    cfg = cfg or config_mod.load_config()
    keys = _keys()
    routing = {**DEFAULT_ROUTING, **(cfg.get("llm", {}).get("routing") or {})}
    order = [e for e in routing.get(role, DEFAULT_ROUTING.get(role, ["gemini", "groq"])) if e in ("groq", "gemini")]
    if not order:
        order = list(DEFAULT_ROUTING.get(role, ["gemini", "groq"]))

    attempts: list[str] = []
    for engine in order:
        key = keys.get(engine, "")
        if not key:
            attempts.append(f"{ENGINE_LABEL[engine]}: API 키 없음")
            continue
        if engine == "groq":
            models = _groq_models(cfg)
            eng_timeout = int(timeout or cfg.get("llm", {}).get("groq", {}).get("timeout_sec", 120))
        else:
            models = _gemini_models(cfg)
            eng_timeout = int(timeout or 120)

        for model in models:
            try:
                if engine == "groq":
                    text = _groq_call(model, prompt, system, key, eng_timeout, max_output_tokens)
                else:
                    text, used_model = gemini_mod.generate(
                        prompt, system=system, cfg=cfg, api_key=key,
                        timeout=eng_timeout, max_output_tokens=max_output_tokens,
                    )
                    model = used_model
                return text, {"engine": engine, "model": model, "attempts": attempts}
            except gemini_mod.GeminiError as exc:
                attempts.append(f"{ENGINE_LABEL[engine]}/{model}: {exc.message}")
                if exc.status_code == 404:
                    continue  # 이 엔진의 다음 모델 시도
                # 한도 초과·키 오류·서버 오류·시간 초과 → 다음 엔진으로 폴백
                if log_fn:
                    log_fn("warn", f"{ENGINE_LABEL[engine]} 호출 실패 → 다음 무료 엔진으로 자동 폴백 ({exc.message[:90]})")
                break
            except Exception as exc:  # noqa: BLE001
                attempts.append(f"{ENGINE_LABEL[engine]}/{model}: {str(exc)[:120]}")
                if log_fn:
                    log_fn("warn", f"{ENGINE_LABEL[engine]} 호출 오류 → 다음 무료 엔진으로 자동 폴백 ({str(exc)[:90]})")
                break

    raise LLMError(
        "사용 가능한 무료 AI 엔진이 모두 실패했습니다. 키(GEMINI_API_KEY / GROQ_API_KEY)와 무료 한도를 확인하세요. "
        + (" | ".join(attempts[-4:]) if attempts else ""),
        attempts=attempts,
    )
