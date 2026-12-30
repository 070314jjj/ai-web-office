#!/usr/bin/env python3
"""AI 웹 제작 회사 — 로컬 서버 (사장실 대시보드 + API + 백그라운드 스케줄러).

실행:  python server.py --open      (또는 start.bat 더블클릭)
주소:  http://localhost:8765

API:
  GET  /api/status            사무실 상태 · 로그 · 설정 · 쿼터 · 스케줄
  GET  /api/config            공개 설정
  POST /api/run-once          지금 1회 실행
  POST /api/approve           {"slug": "..."} 결재함의 사이트 승인 후 배포
  POST /api/toggle-schedule   {"enabled": true|false} (생략 시 토글)
  POST /api/config            {"auto_deploy": true|false}
정적:
  /                → web/index.html
  /styles.css /app.js → web/
  /output/...      → output/ (배포된 사이트)
  /preview/{slug}/ → state/candidates/{slug}/index.html (검수 통과 후보 미리보기)
"""
from __future__ import annotations

import argparse
import json
import mimetypes
import threading
import traceback
import urllib.parse
import webbrowser
from datetime import timedelta
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from pipeline import config as config_mod
from pipeline import docs_sync, public_info
from pipeline.orchestrator import Orchestrator
from pipeline.store import Store, iso_now, now_kst
from pipeline.util import truncate

ROOT = Path(__file__).resolve().parent


def _parse_hhmm(value: str) -> tuple[int, int]:
    try:
        h, m = str(value or "10:00").split(":")[:2]
        return int(h), int(m)
    except Exception:
        return 10, 0


# ---------------------------------------------------------------------------
# 스케줄러 스레드 (월~금 10:00 KST, 하루 1회 — 하드 리미트 max_per_week)
# ---------------------------------------------------------------------------
class SchedulerThread(threading.Thread):
    def __init__(self, store: Store, orch: Orchestrator, stop_event: threading.Event, interval: float = 10.0):
        super().__init__(daemon=True, name="ai-office-scheduler")
        self.store = store
        self.orch = orch
        self.stop_event = stop_event
        self.interval = interval

    def run(self) -> None:
        while not self.stop_event.wait(self.interval):
            try:
                self.tick()
            except Exception:  # noqa: BLE001
                traceback.print_exc(limit=2)

    def tick(self, now=None) -> str | None:
        """지금이 스케줄 슬롯이면 실행을 시작합니다. 시작했으면 슬롯 키를 반환."""
        cfg = self.orch.reload_config()
        sch = self.store.get_schedule_state()
        if not sch.get("enabled", True):
            return None
        sched = cfg.get("schedule", {})
        days = [int(d) for d in sched.get("days", [0, 1, 2, 3, 4])]
        hour, minute = _parse_hhmm(sched.get("time", "10:00"))
        now = now or now_kst()
        if now.weekday() not in days:
            return None
        slot = now.replace(hour=hour, minute=minute, second=0, microsecond=0)
        grace = int(sched.get("grace_minutes", 10))
        if not (slot <= now < slot + timedelta(minutes=grace)):
            return None
        slot_key = slot.isoformat(timespec="minutes")
        if sch.get("last_slot") == slot_key:
            return None
        ok, code, msg = self.orch.try_start("schedule")
        if code == "busy":
            return None  # 다음 tick 에서 다시 시도
        sch["last_slot"] = slot_key
        self.store.save_schedule_state(sch)
        self.store.append_log(
            "info" if ok else "error", "system",
            f"자동 스케줄 슬롯 {slot_key} — " + ("실행 시작" if ok else f"실행 안 함: {msg}"),
        )
        return slot_key


# ---------------------------------------------------------------------------
# HTTP 핸들러
# ---------------------------------------------------------------------------
class OfficeHTTPServer(ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = True

    def __init__(self, addr, handler, store: Store, orch: Orchestrator, root: Path):
        super().__init__(addr, handler)
        self.store = store
        self.orch = orch
        self.root = root


def make_handler():
    class Handler(BaseHTTPRequestHandler):
        server_version = "AIWebOffice/1.0"

        # ---- helpers ----
        def log_message(self, fmt, *args):  # 콘솔 조용히 (오류만 출력)
            pass

        @property
        def store(self) -> Store:
            return self.server.store  # type: ignore[attr-defined]

        @property
        def orch(self) -> Orchestrator:
            return self.server.orch  # type: ignore[attr-defined]

        def _send_json(self, code: int, payload: dict) -> None:
            body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
            self.send_response(code)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            try:
                self.wfile.write(body)
            except BrokenPipeError:
                pass

        def _send_file(self, path: Path, cache: str = "no-store") -> None:
            if not path.exists() or not path.is_file():
                self._send_json(404, {"ok": False, "error": "파일을 찾을 수 없습니다."})
                return
            ctype = mimetypes.guess_type(str(path))[0] or "application/octet-stream"
            if path.suffix == ".html":
                ctype = "text/html"
            if ctype.startswith("text/") or ctype in ("application/javascript", "application/json", "application/xml"):
                ctype += "; charset=utf-8"
            data = path.read_bytes()
            self.send_response(200)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(data)))
            self.send_header("Cache-Control", cache)
            self.end_headers()
            try:
                self.wfile.write(data)
            except BrokenPipeError:
                pass

        def _safe_join(self, base: Path, rel: str) -> Path | None:
            try:
                candidate = (base / rel).resolve()
                base_res = base.resolve()
                if candidate == base_res or base_res in candidate.parents:
                    return candidate
            except Exception:
                pass
            return None

        def _read_json_body(self) -> dict:
            try:
                n = int(self.headers.get("Content-Length") or 0)
            except ValueError:
                n = 0
            if n <= 0 or n > 1_000_000:
                return {}
            raw = self.rfile.read(n)
            try:
                data = json.loads(raw.decode("utf-8"))
                return data if isinstance(data, dict) else {}
            except Exception:
                return {}

        # ---- payload builders ----
        def _status_payload(self) -> dict:
            cfg = config_mod.load_config(self.server.root)  # type: ignore[attr-defined]
            st = self.store.get_status()
            return {
                "ok": True,
                "mode": "server",
                "server_time": iso_now(),
                "status": st,
                "logs": self.store.get_logs()[-120:],
                "config": public_info.build_public_config(self.store, cfg),
                "quota": public_info.build_quota_info(self.store),
                "schedule": public_info.build_schedule_info(self.store, cfg),
            }

        # ---- GET ----
        def do_GET(self):  # noqa: N802
            try:
                parsed = urllib.parse.urlparse(self.path)
                path = urllib.parse.unquote(parsed.path)
                root: Path = self.server.root  # type: ignore[attr-defined]

                if path in ("/api/status", "/api/status/"):
                    self._send_json(200, self._status_payload())
                    return
                if path in ("/api/config", "/api/config/"):
                    cfg = config_mod.load_config(root)
                    self._send_json(200, {"ok": True, "config": public_info.build_public_config(self.store, cfg)})
                    return
                if path in ("/api/health", "/api/health/"):
                    self._send_json(200, {"ok": True, "time": iso_now()})
                    return

                if path in ("/", "/index.html"):
                    self._send_file(self.store.web_dir / "index.html")
                    return

                # web 정적 파일 (/styles.css, /app.js …)
                rel = path.lstrip("/")
                if rel.startswith("web/"):
                    rel = rel[4:]
                web_file = self._safe_join(self.store.web_dir, rel)
                if web_file and web_file.is_file():
                    self._send_file(web_file)
                    return

                # 배포된 사이트 /output/{slug}/...
                if path.startswith("/output/"):
                    target = self._safe_join(self.store.output_dir, path[len("/output/"):])
                    if target is None:
                        self._send_json(403, {"ok": False, "error": "잘못된 경로입니다."})
                        return
                    if target.is_dir():
                        target = target / "index.html"
                    self._send_file(target)
                    return

                # 결재 대기 후보 미리보기 /preview/{slug}/...
                if path.startswith("/preview/"):
                    rest = path[len("/preview/"):]
                    parts = [p for p in rest.split("/") if p]
                    if not parts:
                        self._send_json(404, {"ok": False, "error": "미리보기를 찾을 수 없습니다."})
                        return
                    slug = parts[0]
                    sub = "/".join(parts[1:]) or "index.html"
                    if sub.endswith("/"):
                        sub += "index.html"
                    if sub == "index.html" and len(parts) == 1:
                        sub = "index.html"
                    target = self._safe_join(self.store.candidates_dir / slug, sub)
                    if target is None or not target.is_file():
                        target = self.store.candidates_dir / slug / "index.html"
                    if target.is_dir():
                        target = target / "index.html"
                    self._send_file(target)
                    return

                # 연구 리포트 등 state 정적 열람 (로컬 전용)
                if path.startswith("/state/"):
                    target = self._safe_join(self.store.state_dir, path[len("/state/"):])
                    if target and target.is_file():
                        self._send_file(target)
                        return

                self._send_json(404, {"ok": False, "error": f"찾을 수 없는 경로: {path}"})
            except Exception:  # noqa: BLE001
                traceback.print_exc(limit=3)
                self._send_json(500, {"ok": False, "error": "서버 내부 오류"})

        # ---- POST ----
        def do_POST(self):  # noqa: N802
            try:
                parsed = urllib.parse.urlparse(self.path)
                path = urllib.parse.unquote(parsed.path)
                body = self._read_json_body()
                root: Path = self.server.root  # type: ignore[attr-defined]

                if path == "/api/run-once":
                    ok, code, msg = self.orch.try_start("manual")
                    status = 200 if ok else (409 if code == "busy" else 400)
                    self._send_json(status, {"ok": ok, "code": code, "message": msg})
                    return

                if path == "/api/approve":
                    slug = str(body.get("slug") or "").strip()
                    if not slug:
                        self._send_json(400, {"ok": False, "code": "bad_request", "message": "slug 가 필요합니다."})
                        return
                    ok, code, msg = self.orch.start_approve(slug)
                    status = 200 if ok else (409 if code == "busy" else 404)
                    self._send_json(status, {"ok": ok, "code": code, "message": msg})
                    return

                if path == "/api/toggle-schedule":
                    sch = self.store.get_schedule_state()
                    if "enabled" in body:
                        sch["enabled"] = bool(body["enabled"])
                    else:
                        sch["enabled"] = not bool(sch.get("enabled", True))
                    self.store.save_schedule_state(sch)
                    cfg = config_mod.load_config(root)
                    info = public_info.build_schedule_info(self.store, cfg)
                    self.store.append_log("info", "system", f"자동 스케줄 {'ON' if sch['enabled'] else 'OFF'} — 매주 {info['days_label']} {info['time']} (KST)")
                    self._send_json(200, {"ok": True, "schedule": info})
                    return

                if path == "/api/config":
                    if "auto_deploy" not in body:
                        self._send_json(400, {"ok": False, "code": "bad_request", "message": "auto_deploy 값이 필요합니다."})
                        return
                    cfg = config_mod.load_config(root)
                    cfg.setdefault("deploy", {})["auto_deploy"] = bool(body["auto_deploy"])
                    config_mod.save_config(cfg, root)
                    self.store.append_log(
                        "info", "system",
                        "배포 모드 변경: " + ("검수 통과 즉시 자동 배포" if cfg["deploy"]["auto_deploy"] else "사장 승인 후 배포(안전)"),
                    )
                    self._send_json(200, {"ok": True, "config": public_info.build_public_config(self.store, cfg)})
                    return

                self._send_json(404, {"ok": False, "error": f"알 수 없는 API: {path}"})
            except Exception:  # noqa: BLE001
                traceback.print_exc(limit=3)
                self._send_json(500, {"ok": False, "error": "서버 내부 오류"})

    return Handler


# ---------------------------------------------------------------------------
# main
# ---------------------------------------------------------------------------
def build_app(root: Path = ROOT, start_scheduler: bool = True):
    config_mod.ensure_config_file(root)
    cfg = config_mod.load_config(root)
    store = Store(root, max_per_week=int(cfg.get("limits", {}).get("max_per_week", 5)))
    orch = Orchestrator(store, cfg)
    try:
        docs_sync.sync_docs(store, cfg)
    except Exception:  # noqa: BLE001
        traceback.print_exc(limit=2)
    stop_event = threading.Event()
    scheduler = SchedulerThread(store, orch, stop_event, interval=10.0)
    if start_scheduler:
        scheduler.start()
    return store, orch, scheduler, stop_event


def main() -> None:
    parser = argparse.ArgumentParser(description="AI 웹 제작 회사 — 사장실 서버")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8765)
    parser.add_argument("--open", action="store_true", help="시작 후 기본 브라우저로 사장실 화면 열기")
    parser.add_argument("--no-scheduler", action="store_true", help="자동 스케줄러 끄기(테스트용)")
    args = parser.parse_args()

    store, orch, scheduler, stop_event = build_app(ROOT, start_scheduler=not args.no_scheduler)
    cfg = orch.reload_config()
    info = public_info.build_public_config(store, cfg)
    url = f"http://localhost:{args.port}"

    server = OfficeHTTPServer((args.host, args.port), make_handler(), store, orch, ROOT)
    print("=" * 62)
    print("  🏢 한솔 웹스튜디오 — AI 웹 제작 회사 (사장실 서버)")
    print("=" * 62)
    print(f"  주소          : {url}")
    print(f"  Groq API 키   : {'설정됨 ✅' if info['llm']['keys_configured']['groq'] else '없음 ❌'}")
    print(f"  Gemini API 키 : {'설정됨 ✅' if info['llm']['keys_configured']['gemini'] else '없음 ❌'}")
    print(f"  Playwright QA : {'사용 가능 ✅' if info['playwright_available'] else '미설치(정적 검수만)'}")
    print(f"  모델 배정     : 조사={info['llm']['roles']['researcher']['engine_label']}({info['llm']['roles']['researcher']['model'] or '-'}) · "
          f"제작={info['llm']['roles']['builder']['engine_label']}({info['llm']['roles']['builder']['model'] or '-'})")
    print(f"  주간 한도     : {info['limits']['max_per_week']}회 · 재시도 최대 {info['limits']['max_retries']}회")
    print("  종료하려면 이 창에서 Ctrl+C 를 누르세요.")
    print("=" * 62)

    if args.open:
        threading.Timer(0.9, lambda: webbrowser.open(url)).start()

    try:
        server.serve_forever(poll_interval=0.4)
    except KeyboardInterrupt:
        print("\n서버를 종료합니다…")
    finally:
        stop_event.set()
        server.shutdown()
        server.server_close()


if __name__ == "__main__":
    main()
