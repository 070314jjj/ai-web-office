"""UI(/api/status, /api/config, docs/state/public_config.json)에 내보내는 공개 정보.

비밀값은 절대 포함하지 않습니다. (키는 '설정됨/안됨' 여부만 노출)
"""
from __future__ import annotations

import importlib.util
from datetime import datetime, timedelta

from . import llm
from .store import KST, iso_now, now_kst

DAY_NAMES = ["월", "화", "수", "목", "금", "토", "일"]


def days_label(days: list[int]) -> str:
    names = [DAY_NAMES[int(d) % 7] for d in (days or []) if isinstance(d, (int, float)) or str(d).isdigit()]
    return "·".join(names) if names else "없음"


def _parse_hhmm(value: str) -> tuple[int, int]:
    try:
        h, m = str(value or "10:00").split(":")[:2]
        return max(0, min(23, int(h))), max(0, min(59, int(m)))
    except Exception:
        return 10, 0


def compute_next_run(cfg: dict, sch: dict, now: datetime | None = None) -> str | None:
    if not sch.get("enabled", True):
        return None
    sched = cfg.get("schedule", {})
    days = [int(d) for d in sched.get("days", [0, 1, 2, 3, 4])]
    hour, minute = _parse_hhmm(sched.get("time", "10:00"))
    now = now or now_kst()
    for offset in range(0, 15):
        day = (now + timedelta(days=offset)).date()
        if day.weekday() not in days:
            continue
        slot = datetime(day.year, day.month, day.day, hour, minute, tzinfo=KST)
        if slot > now:
            return slot.isoformat(timespec="seconds")
    return None


def build_schedule_info(store, cfg: dict) -> dict:
    sch = store.get_schedule_state()
    sched = cfg.get("schedule", {})
    days = [int(d) for d in sched.get("days", [0, 1, 2, 3, 4])]
    return {
        "enabled": bool(sch.get("enabled", True)),
        "days": days,
        "days_label": days_label(days),
        "time": sched.get("time", "10:00"),
        "timezone": sched.get("timezone", "Asia/Seoul"),
        "grace_minutes": int(sched.get("grace_minutes", 10)),
        "last_slot": sch.get("last_slot"),
        "next_run_at": compute_next_run(cfg, sch),
        "cron_utc": "0 1 * * 1-5",
    }


def build_public_config(store, cfg: dict) -> dict:
    llm_info = llm.public_llm_info(cfg)
    deploy = cfg.get("deploy", {})
    github = deploy.get("github", {})
    try:
        pw_available = importlib.util.find_spec("playwright") is not None
    except Exception:
        pw_available = False
    return {
        "company_name": cfg.get("company_name", "한솔 웹스튜디오"),
        "api_key_configured": bool(llm_info["any_key_configured"]),
        "llm": llm_info,
        "model": cfg.get("gemini", {}).get("model"),
        "limits": cfg.get("limits", {"max_per_week": 5, "max_retries": 3}),
        "deploy": {
            "auto_deploy": bool(deploy.get("auto_deploy", False)),
            "github_enabled": bool(github.get("enabled", False)),
            "pages_base_url": github.get("pages_base_url", ""),
            "repo_dir_set": bool(github.get("repo_dir")),
            "indexnow_configured": bool(deploy.get("indexnow_key")),
        },
        "playwright_available": pw_available,
        "generated_at": iso_now(),
    }


def build_quota_info(store) -> dict:
    q = store.get_quota()
    return {
        "week": q.get("week"),
        "used": q.get("used", 0),
        "max": q.get("max_per_week", store.max_per_week),
        "remaining": q.get("remaining", 0),
        "resets_at": q.get("resets_at"),
        "timezone": "Asia/Seoul",
        "history": (q.get("history") or [])[-8:],
    }
