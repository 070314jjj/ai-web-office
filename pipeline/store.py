"""상태 파일(state/*.json) 저장소.

모든 상태는 ai-web-office/state/ 아래 JSON 파일로 영속 저장합니다.
- state/status.json    : 사무실 직원 상태 · 현재 실행 단계 · 결재함 · 완성 사이트
- state/logs.json      : 실시간 로그
- state/quota.json     : 주간 생성 횟수(하드 리미트 3회)
- state/schedule.json  : 자동 스케줄 ON/OFF · 마지막 실행 슬롯
"""
from __future__ import annotations

import json
import os
import threading
from datetime import datetime, timedelta, timezone
from pathlib import Path

KST = timezone(timedelta(hours=9), "KST")

# 직원 상태값(6종): idle | working | fixing | waiting_approval | done | error
# short_label: 캐릭터 머리 위 팻말에 항상 보이는 한 줄 문구(12~16자 이내)
DEFAULT_EMPLOYEES = {
    "researcher": {"name": "민수", "role": "시장조사원", "short": "조사", "status": "idle", "short_label": "휴식 중 · 대기", "message": "대기 중 — 커피 한잔 ☕"},
    "builder": {"name": "지윤", "role": "제작자", "short": "제작", "status": "idle", "short_label": "휴식 중 · 대기", "message": "대기 중 — 커피 한잔 ☕"},
    "qa": {"name": "현우", "role": "검수원", "short": "검수", "status": "idle", "short_label": "휴식 중 · 대기", "message": "대기 중 — 커피 한잔 ☕"},
    "publisher": {"name": "서연", "role": "배포·SEO", "short": "배포", "status": "idle", "short_label": "휴식 중 · 대기", "message": "대기 중 — 커피 한잔 ☕"},
}

EMPLOYEE_STATUSES = ("idle", "working", "fixing", "waiting_approval", "done", "error")


def now_kst() -> datetime:
    return datetime.now(KST)


def iso_now() -> str:
    return now_kst().isoformat(timespec="seconds")


def week_key(dt: datetime | None = None) -> str:
    dt = dt or now_kst()
    iso = dt.isocalendar()
    return f"{iso.year}-W{iso.week:02d}"


def week_resets_at(dt: datetime | None = None) -> str:
    dt = dt or now_kst()
    days = (7 - dt.weekday()) % 7
    if days == 0:
        days = 7
    nxt = (dt + timedelta(days=days)).replace(hour=0, minute=0, second=0, microsecond=0)
    return nxt.isoformat(timespec="seconds")


class QuotaExceeded(Exception):
    pass


class Store:
    def __init__(self, root: Path | str | None = None, max_per_week: int = 5, log_limit: int = 400):
        self.root = Path(root).resolve() if root else Path(__file__).resolve().parent.parent
        self.state_dir = self.root / "state"
        self.output_dir = self.root / "output"
        self.candidates_dir = self.state_dir / "candidates"
        self.web_dir = self.root / "web"
        self.docs_dir = self.root / "docs"
        self.max_per_week = int(max_per_week)
        self.log_limit = int(log_limit)
        for d in (self.state_dir, self.output_dir, self.candidates_dir):
            d.mkdir(parents=True, exist_ok=True)
        self._lock = threading.RLock()

    # ---------- JSON helpers ----------
    def read_json(self, path: Path, default):
        try:
            if path.exists():
                return json.loads(path.read_text(encoding="utf-8"))
        except Exception:
            pass
        return json.loads(json.dumps(default, ensure_ascii=False)) if isinstance(default, (dict, list)) else default

    def write_json(self, path: Path, obj) -> None:
        with self._lock:
            path.parent.mkdir(parents=True, exist_ok=True)
            tmp = path.with_name(path.name + f".{os.getpid()}.tmp")
            tmp.write_text(json.dumps(obj, ensure_ascii=False, indent=2), encoding="utf-8")
            os.replace(tmp, path)

    # ---------- status ----------
    @property
    def status_path(self) -> Path:
        return self.state_dir / "status.json"

    def default_status(self) -> dict:
        now = iso_now()
        return {
            "updated_at": now,
            "company_name": "한솔 웹스튜디오",
            "run": {
                "id": None,
                "active": False,
                "stage": "idle",
                "stage_label": "대기 중",
                "trigger": None,
                "started_at": None,
                "finished_at": None,
                "attempt": 0,
                "max_retries": 3,
                "total_attempts": 4,
                "topic": None,
                "slug": None,
                "message": "아직 실행 전입니다. 직원들이 휴게실에서 대기 중이에요.",
                "error": None,
            },
            "employees": {
                k: {**v, "id": k, "updated_at": now} for k, v in DEFAULT_EMPLOYEES.items()
            },
            "qa": {"attempts": 0, "passed": None, "report": None, "history": []},
            "research": None,
            "pending": [],
            "published": [],
            "manual_review": [],
        }

    def normalize_status(self, st: dict) -> dict:
        base = self.default_status()
        if not isinstance(st, dict):
            return base
        for key in ("run", "qa", "employees"):
            if not isinstance(st.get(key), dict):
                st[key] = base[key]
        for key in ("pending", "published", "manual_review"):
            if not isinstance(st.get(key), list):
                st[key] = []
        merged_run = {**base["run"], **st.get("run", {})}
        st["run"] = merged_run
        qa = {**base["qa"], **st.get("qa", {})}
        for k in ("history",):
            if not isinstance(qa.get(k), list):
                qa[k] = []
        st["qa"] = qa
        for k, v in base["employees"].items():
            if k not in st["employees"] or not isinstance(st["employees"][k], dict):
                st["employees"][k] = v
            else:
                st["employees"][k] = {**v, **st["employees"][k], "id": k}
        st.setdefault("research", None)
        st.setdefault("updated_at", iso_now())
        st.setdefault("company_name", "한솔 웹스튜디오")
        return st

    def get_status(self) -> dict:
        with self._lock:
            st = self.read_json(self.status_path, None)
            if st is None:
                st = self.default_status()
            return self.normalize_status(st)

    def save_status(self, st: dict) -> None:
        st["updated_at"] = iso_now()
        self.write_json(self.status_path, st)

    def set_employee(self, st: dict, emp_id: str, status: str, short_label: str, message: str) -> None:
        emp = st["employees"].setdefault(emp_id, {"id": emp_id, **DEFAULT_EMPLOYEES.get(emp_id, {})})
        emp["status"] = status if status in EMPLOYEE_STATUSES else "working"
        emp["short_label"] = (short_label or "").strip()[:18]
        emp["message"] = message
        emp["updated_at"] = iso_now()

    def set_all_employees_idle(self, st: dict, short_label: str = "휴식 중 · 대기", message: str = "대기 중 — 커피 한잔 ☕") -> None:
        for emp_id in DEFAULT_EMPLOYEES:
            self.set_employee(st, emp_id, "idle", short_label, message)

    # ---------- logs ----------
    @property
    def logs_path(self) -> Path:
        return self.state_dir / "logs.json"

    def get_logs(self) -> list:
        logs = self.read_json(self.logs_path, [])
        return logs if isinstance(logs, list) else []

    def append_log(self, level: str, who: str, message: str, run_id: str | None = None) -> dict:
        with self._lock:
            logs = self.get_logs()
            entry = {
                "ts": iso_now(),
                "level": level,  # info | success | warn | error
                "who": who,      # researcher | builder | qa | publisher | boss | system
                "message": message,
                "run_id": run_id,
            }
            logs.append(entry)
            if len(logs) > self.log_limit:
                logs = logs[-self.log_limit:]
            self.write_json(self.logs_path, logs)
            return entry

    # ---------- quota ----------
    @property
    def quota_path(self) -> Path:
        return self.state_dir / "quota.json"

    def get_quota(self) -> dict:
        with self._lock:
            q = self.read_json(self.quota_path, {})
            wk = week_key()
            if q.get("week") != wk:
                q = {
                    "week": wk,
                    "used": 0,
                    "max_per_week": self.max_per_week,
                    "updated_at": iso_now(),
                    "history": q.get("history", [])[-30:] if isinstance(q.get("history"), list) else [],
                }
                self.write_json(self.quota_path, q)
            q["max_per_week"] = self.max_per_week
            q["remaining"] = max(0, self.max_per_week - int(q.get("used", 0)))
            q["resets_at"] = week_resets_at()
            q["timezone"] = "Asia/Seoul"
            return q

    def consume_quota(self, note: str = "") -> dict:
        """생성 1회를 주간 카운트에 영속 기록합니다. 한도 초과 시 QuotaExceeded."""
        with self._lock:
            q = self.get_quota()
            if int(q.get("used", 0)) >= self.max_per_week:
                raise QuotaExceeded(
                    f"이번 주 생성 한도({q.get('used')}/{self.max_per_week})에 도달했습니다. 다음 주 월요일 00:00(KST)에 초기화됩니다."
                )
            q["used"] = int(q.get("used", 0)) + 1
            q["updated_at"] = iso_now()
            hist = q.get("history", [])
            hist.append({"at": iso_now(), "week": q["week"], "note": note[:120]})
            q["history"] = hist[-30:]
            self.write_json(self.quota_path, q)
            q["remaining"] = max(0, self.max_per_week - q["used"])
            q["resets_at"] = week_resets_at()
            return q

    # ---------- history (이미 만든 주제 기록 — 중복 방지) ----------
    @property
    def history_path(self) -> Path:
        return self.state_dir / "history.json"

    def get_history(self) -> list:
        h = self.read_json(self.history_path, [])
        return h if isinstance(h, list) else []

    def append_history(self, entry: dict) -> None:
        with self._lock:
            hist = self.get_history()
            hist.append({**entry, "at": iso_now()})
            self.write_json(self.history_path, hist[-200:])

    # ---------- 연구 리포트 ----------
    @property
    def research_latest_path(self) -> Path:
        return self.state_dir / "research_latest.json"

    @property
    def research_reports_dir(self) -> Path:
        return self.state_dir / "research_reports"

    def save_research_report(self, report: dict) -> str:
        """state/research_latest.json + state/research_reports/{id}-{slug}.json 에 저장."""
        with self._lock:
            self.research_reports_dir.mkdir(parents=True, exist_ok=True)
            username = f"{report.get('id', 'report')}-{report.get('winner_slug', 'topic')}.json"
            self.write_json(self.research_reports_dir / username, report)
            self.write_json(self.research_latest_path, report)
            return f"state/research_reports/{username}"

    # ---------- schedule state ----------
    @property
    def schedule_path(self) -> Path:
        return self.state_dir / "schedule.json"

    def get_schedule_state(self) -> dict:
        with self._lock:
            s = self.read_json(self.schedule_path, {})
            if not isinstance(s, dict):
                s = {}
            if "enabled" not in s:
                s["enabled"] = True
            s.setdefault("last_slot", None)
            return s

    def save_schedule_state(self, s: dict) -> None:
        s["updated_at"] = iso_now()
        self.write_json(self.schedule_path, s)
