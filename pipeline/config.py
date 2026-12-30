"""설정 · .env 로더.

- 비밀값(GEMINI_API_KEY)은 .env 파일 또는 환경변수에서만 읽습니다.
  어떤 설정 파일에도, 로그에도, 상태 파일에도 이 값을 쓰지 않습니다.
"""
from __future__ import annotations

import copy
import json
import os
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
ENV_PATH = ROOT / ".env"

# config.example.json 을 읽지 못하는 경우에도 동작하도록 최소 기본값을 내장합니다.
DEFAULTS = {
    "company_name": "한솔 웹스튜디오",
    "schedule": {
        "enabled": True,
        "days": [0, 1, 2, 3, 4],
        "time": "10:00",
        "timezone": "Asia/Seoul",
        "grace_minutes": 10,
    },
    "limits": {"max_per_week": 5, "max_retries": 3},
    "llm": {
        "routing": {
            "researcher": ["groq", "gemini"],
            "qa": ["groq", "gemini"],
            "builder": ["gemini", "groq"],
            "publisher": ["gemini", "groq"],
        },
        "groq": {
            "model": "openai/gpt-oss-120b",
            "fallback_models": ["openai/gpt-oss-20b"],
            "timeout_sec": 120,
            "max_output_tokens": 8192,
        },
    },
    "gemini": {
        "model": "gemini-3.8-flash",
        "fallback_models": ["gemini-3.6-flash", "gemini-3.5-flash-lite"],
        "researcher_timeout_sec": 120,
        "builder_timeout_sec": 240,
        "builder_max_output_tokens": 32768,
        "researcher_max_output_tokens": 8192,
    },
    "deploy": {
        "auto_deploy": False,
        "github": {
            "enabled": False,
            "repo_dir": "",
            "remote": "origin",
            "branch": "main",
            "pages_base_url": "",
        },
        "indexnow_key": "",
    },
    "researcher": {
        "trend_geo": "KR",
        "max_seeds_per_run": 18,
        "seeds": ["계산기", "단위 변환", "퍼센트 계산", "할인율", "타이머", "글자수 세기", "디데이", "환율 계산"],
    },
    "qa": {
        "mobile_width": 390,
        "mobile_height": 844,
        "desktop_width": 1280,
        "desktop_height": 800,
        "min_title_len": 8,
        "max_title_len": 70,
        "min_desc_len": 40,
        "max_desc_len": 170,
        "max_buttons_to_test": 5,
    },
}


def deep_merge(base: dict, override: dict) -> dict:
    """base 를 복사한 뒤 override 를 재귀적으로 덮어씁니다."""
    out = copy.deepcopy(base)
    for k, v in (override or {}).items():
        if isinstance(v, dict) and isinstance(out.get(k), dict):
            out[k] = deep_merge(out[k], v)
        else:
            out[k] = copy.deepcopy(v)
    return out


def load_dotenv(path: Path | None = None) -> None:
    """간단한 KEY=VALUE 형식의 .env 파일을 환경변수에 올립니다.

    이미 환경변수에 값이 있으면(예: GitHub Actions secrets) 덮어쓰지 않습니다.
    """
    env_path = Path(path) if path else ENV_PATH
    if not env_path.exists():
        return
    try:
        lines = env_path.read_text(encoding="utf-8").splitlines()
    except Exception:
        return
    for raw in lines:
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        if line.lower().startswith("export "):
            line = line[7:].strip()
        key, _, value = line.partition("=")
        key = key.strip()
        value = value.strip().strip('"').strip("'")
        if key and value and not os.environ.get(key):
            os.environ[key] = value


def get_api_key() -> str:
    """GEMINI_API_KEY 를 환경변수/.env 에서만 읽습니다. 없으면 빈 문자열."""
    load_dotenv()
    return (os.environ.get("GEMINI_API_KEY") or "").strip()


def load_config(root: Path | None = None) -> dict:
    """기본값 → config.example.json → config.json → 환경변수 순으로 합칩니다."""
    base = Path(root) if root else ROOT
    load_dotenv(base / ".env")

    cfg = copy.deepcopy(DEFAULTS)
    example = base / "config.example.json"
    if example.exists():
        try:
            cfg = deep_merge(cfg, json.loads(example.read_text(encoding="utf-8")))
        except Exception:
            pass
    local = base / "config.json"
    if local.exists():
        try:
            cfg = deep_merge(cfg, json.loads(local.read_text(encoding="utf-8")))
        except Exception:
            pass

    # 환경변수 우선 적용 (비밀값은 여기저장하지 않음)
    model_env = (os.environ.get("GEMINI_MODEL") or "").strip()
    if model_env:
        cfg["gemini"]["model"] = model_env
    pages_env = (os.environ.get("AI_OFFICE_PAGES_URL") or "").strip()
    if pages_env:
        cfg["deploy"]["github"]["pages_base_url"] = pages_env
    return cfg


def save_config(cfg: dict, root: Path | None = None) -> None:
    """런타임 설정(config.json)을 저장합니다. GEMINI_API_KEY 는 저장하지 않습니다."""
    base = Path(root) if root else ROOT
    safe = copy.deepcopy(cfg)
    safe.get("gemini", {}).pop("api_key", None)
    path = base / "config.json"
    tmp = path.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(safe, ensure_ascii=False, indent=2), encoding="utf-8")
    os.replace(tmp, path)


def ensure_config_file(root: Path | None = None) -> None:
    """config.json 이 없으면 config.example.json 을 복사해 만듭니다."""
    base = Path(root) if root else ROOT
    target = base / "config.json"
    example = base / "config.example.json"
    if not target.exists() and example.exists():
        target.write_text(example.read_text(encoding="utf-8"), encoding="utf-8")
