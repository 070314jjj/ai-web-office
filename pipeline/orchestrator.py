"""사무실 총괄(오케스트레이터) — 시장조사 → 제작 ↔ 검수(최대 3회 재시도) → 결재 → 배포."""
from __future__ import annotations

import json
import threading
import time
import traceback
from datetime import datetime

from . import builder as builder_mod
from . import config as config_mod
from . import docs_sync, llm, publisher as publisher_mod, qa as qa_mod, researcher as researcher_mod
from .store import iso_now, now_kst
from .util import truncate

TRIGGER_LABEL = {"manual": "사장님 수동 실행", "schedule": "자동 스케줄", "ci": "GitHub Actions", "cli": "CLI 실행"}
STAGE_TO_EMP = {"kickoff": "researcher", "researcher": "researcher", "builder": "builder", "qa": "qa", "publishing": "publisher"}
ROLE_TO_EMP = {"researcher": "researcher", "qa": "qa", "builder": "builder", "publisher": "publisher"}


class Orchestrator:
    def __init__(self, store, cfg: dict | None = None, stage_delay: float = 0.9):
        self.store = store
        self.root = store.root
        self.cfg = cfg or config_mod.load_config(self.root)
        self.stage_delay = float(stage_delay)
        self._lock = threading.Lock()
        self._running = False
        self._approving = False

    # ------------------------------------------------------------------ utils
    def reload_config(self) -> dict:
        self.cfg = config_mod.load_config(self.root)
        return self.cfg

    def is_busy(self) -> bool:
        return self._running or self._approving

    def _pause(self, seconds: float = 1.0) -> None:
        if self.stage_delay > 0:
            time.sleep(min(seconds, self.stage_delay))

    def _llm_fn(self, llm_fn, run_id: str):
        """역할별 무료 엔진 라우팅(Groq/Gemini) 호출 래퍼. 테스트에서는 가짜 함수 주입 가능."""
        if llm_fn is not None:
            return llm_fn

        def call(prompt, system=None, role="builder", cfg=None, timeout=None, max_output_tokens=None):
            emp = ROLE_TO_EMP.get(role, "system")

            def log_fn(level, message):
                self.store.append_log(level, emp, message, run_id)

            return llm.generate(
                prompt, system=system, role=role, cfg=cfg or self.cfg,
                timeout=timeout, max_output_tokens=max_output_tokens, log_fn=log_fn,
            )

        return call

    def _hint_for(self, stage: str | None, code: str | None = None) -> str:
        if code == "no_api_key":
            return "ai-web-office/.env 파일에 GEMINI_API_KEY / GROQ_API_KEY 중 하나 이상을 넣어 주세요. (GitHub Actions는 저장소 Secrets에 등록)"
        if code == "quota_exceeded":
            return "주 5회 한도는 다음 주 월요일 00:00(KST)에 초기화됩니다."
        if stage == "researcher":
            return "인터넷 연결과 무료 API 키·한도를 확인한 뒤 다시 실행하세요."
        if stage == "builder":
            return "무료 API 한도 초과이거나 응답 형식 문제일 수 있습니다. 잠시 뒤 다시 실행하세요."
        if stage == "qa":
            return "마지막 검수 리포트를 확인하세요."
        return "설정과 로그를 확인한 뒤 다시 실행하세요."

    # ------------------------------------------------------------ preflight
    def preflight(self, cfg: dict) -> tuple[bool, str, str]:
        llm_info = llm.public_llm_info(cfg)
        if not llm_info["any_key_configured"]:
            return (
                False, "no_api_key",
                "GROQ_API_KEY / GEMINI_API_KEY 가 모두 설정되지 않았습니다. ai-web-office/.env 파일에 키를 넣어 주세요. (실제 호출 없이 시뮬레이션하지 않습니다)",
            )
        q = self.store.get_quota()
        if int(q.get("used", 0)) >= int(q.get("max_per_week", 3)):
            return (
                False, "quota_exceeded",
                f"이번 주 생성 한도({q['used']}/{q['max_per_week']})에 도달했습니다. 다음 주 월요일 00:00(KST)에 초기화됩니다.",
            )
        return True, "ok", "실행 가능"

    def _record_preflight_error(self, code: str, message: str, trigger: str) -> None:
        st = self.store.get_status()
        now = iso_now()
        st["run"].update({
            "active": False,
            "stage": "error",
            "stage_label": "실행 불가",
            "substage": None,
            "trigger": trigger,
            "finished_at": now,
            "message": message,
            "error": {"stage": "config" if code == "no_api_key" else "quota", "code": code, "message": message, "hint": self._hint_for(None, code), "at": now},
        })
        if code == "no_api_key":
            for emp_id in ("researcher", "builder", "qa", "publisher"):
                self.store.set_employee(st, emp_id, "error", "API 키 확인 필요", message)
        else:
            self.store.set_employee(st, "researcher", "error", "주간 한도 소진", message)
        self.store.save_status(st)
        self.store.append_log("error", "system", message)

    # -------------------------------------------------------------- start run
    def try_start(self, trigger: str = "manual") -> tuple[bool, str, str]:
        """비동기로 1회 실행을 시작합니다. (ok, code, message) 반환."""
        with self._lock:
            if self._running or self._approving:
                return False, "busy", "이미 작업이 진행 중입니다. 끝난 뒤 다시 시도해 주세요."
            cfg = self.reload_config()
            ok, code, msg = self.preflight(cfg)
            if not ok:
                self._record_preflight_error(code, msg, trigger)
                return False, code, msg
            self._running = True
        t = threading.Thread(target=self._run_guarded, args=(trigger, None, None, False), daemon=True)
        t.start()
        return True, "started", "직원들이 일을 시작했습니다."

    def _run_guarded(self, trigger: str, llm_fn, auto_deploy_override, ci_mode: bool) -> None:
        try:
            self._run(trigger, llm_fn, auto_deploy_override, ci_mode)
        finally:
            with self._lock:
                self._running = False

    def run_sync(self, trigger: str = "cli", llm_fn=None, auto_deploy_override=None, ci_mode: bool = False) -> dict:
        """CLI/CI 용 동기 실행. 결과 dict 반환."""
        with self._lock:
            if self._running or self._approving:
                return {"ok": False, "code": "busy", "message": "이미 작업이 진행 중입니다."}
            cfg = self.reload_config()
            ok, code, msg = self.preflight(cfg)
            if not ok:
                self._record_preflight_error(code, msg, trigger)
                return {"ok": False, "code": code, "message": msg}
            self._running = True
        try:
            return self._run(trigger, llm_fn, auto_deploy_override, ci_mode)
        finally:
            with self._lock:
                self._running = False

    # ------------------------------------------------------------------- run
    def _run(self, trigger: str, llm_fn, auto_deploy_override, ci_mode: bool) -> dict:
        store = self.store
        cfg = self.reload_config()
        llm_info = llm.public_llm_info(cfg)
        max_retries = int(cfg.get("limits", {}).get("max_retries", 3))
        total_attempts = max_retries + 1
        run_id = "run-" + now_kst().strftime("%Y%m%d-%H%M%S")

        # run_id 가 정해졌으니 로그 래퍼 재생성
        def log(level: str, who: str, message: str):
            store.append_log(level, who, message, run_id)

        if llm_fn is None:
            def call_llm(prompt, system=None, role="builder", cfg=None, timeout=None, max_output_tokens=None):
                emp = ROLE_TO_EMP.get(role, "system")
                return llm.generate(
                    prompt, system=system, role=role, cfg=cfg or self.cfg,
                    timeout=timeout, max_output_tokens=max_output_tokens,
                    log_fn=lambda lvl, m: log(lvl, emp, m),
                )
        else:
            call_llm = llm_fn

        st = store.get_status()
        st["run"] = {
            "id": run_id,
            "active": True,
            "stage": "kickoff",
            "stage_label": "착수 회의",
            "substage": None,
            "trigger": trigger,
            "started_at": iso_now(),
            "finished_at": None,
            "attempt": 0,
            "max_retries": max_retries,
            "total_attempts": total_attempts,
            "topic": None,
            "slug": None,
            "message": "직원 4명이 회의실에 모여 오늘 만들 주제를 정리합니다.",
            "error": None,
        }
        st["qa"] = {"attempts": 0, "passed": None, "report": None, "history": []}
        st["research"] = None

        roles = llm_info["roles"]
        log(
            "info", "system",
            f"실행 시작 — {TRIGGER_LABEL.get(trigger, trigger)} · 엔진 배정: 조사 {roles['researcher']['engine_label']}({roles['researcher']['model'] or '-'}) / "
            f"제작 {roles['builder']['engine_label']}({roles['builder']['model'] or '-'})",
        )

        stage_now = "kickoff"
        try:
            # ---- 0. 착수 회의 ------------------------------------------
            for emp_id in ("researcher", "builder", "qa", "publisher"):
                store.set_employee(st, emp_id, "working", "착수 회의 중", "회의실에서 오늘 만들 주제와 역할을 정리하는 중…")
            store.save_status(st)
            self._pause(1.2)

            # ---- 1. 시장조사 (심층) -------------------------------------
            stage_now = "researcher"
            st["run"].update(stage="researcher", stage_label="시장조사", substage="수집", message="시장조사원 민수가 검색 수요를 수집하기 시작합니다.")
            store.set_employee(st, "researcher", "working", "키워드 수집 중", "구글 트렌드·자동완성에서 키워드를 모으는 중…")
            store.set_employee(st, "builder", "idle", "휴식 중 · 대기", "조사 결과를 기다리는 중 ☕")
            store.set_employee(st, "qa", "idle", "휴식 중 · 대기", "조사 결과를 기다리는 중 ☕")
            store.set_employee(st, "publisher", "idle", "휴식 중 · 대기", "조사 결과를 기다리는 중 ☕")
            store.save_status(st)
            log("info", "researcher", "심층 시장조사 시작: 수집 → 중복 제거 → 후보 기획 → 점수 평가 → 최종 선정")

            progress_labels = {
                "collect": "키워드 수집 중",
                "dedupe": "중복 주제 제외 중",
                "plan": "후보 기획 중",
                "score": "점수 채점 중",
                "select": "최종 선정 중",
            }

            def progress(key: str, label: str, message: str, level: str = "info"):
                short = progress_labels.get(key, "시장조사 중")
                cur = store.get_status()
                cur["run"].update(stage="researcher", stage_label="시장조사", substage=label, message=message)
                store.set_employee(cur, "researcher", "working", short, message)
                store.save_status(cur)
                store.append_log(level, "researcher", f"[{label}] {message}", run_id)

            existing = researcher_mod.collect_existing(store, st)
            report, topic = researcher_mod.run_research(
                cfg, existing, call_llm, progress=progress,
                sleep_fn=(time.sleep if self.stage_delay > 0 else None),
                stage_delay=self.stage_delay,
            )

            report_path = store.save_research_report(report)
            report["report_path"] = report_path
            st = store.get_status()
            st["research"] = report
            st["run"]["topic"] = topic
            st["run"]["slug"] = topic["slug"]
            store.save_status(st)
            log("info", "researcher", f"리서치 리포트 저장: {report_path} (소요 {report['total_duration_ms'] / 1000:.1f}초)")

            # 주간 한도 1회 소모(생성 시작)
            q = store.consume_quota(f"{topic['title']} ({topic['slug']})")
            log("info", "system", f"주간 생성 카운트 {q['used']}/{q['max_per_week']} 사용 (남은 {q['remaining']}회 · 수동/CI 실행 포함)")

            # ---- 2. 제작 ↔ 검수 루프 -------------------------------------
            slug = topic["slug"]
            title = topic["title"]
            attempt = 1
            retries = 0
            feedback = None
            history: list[dict] = []
            report: dict | None = None
            build_meta: dict | None = None
            cand_dir = store.candidates_dir / slug
            cand_dir.mkdir(parents=True, exist_ok=True)
            html_path = cand_dir / "index.html"

            while True:
                st = store.get_status()
                st["run"].update(attempt=attempt, substage=f"제작 시도 {attempt}/{total_attempts}")
                stage_now = "builder"
                if attempt == 1:
                    st["run"].update(stage="builder", stage_label="제작", message=f"제작자 지윤이 '{title}' 웹툴을 만드는 중 (시도 {attempt}/{total_attempts})")
                    store.set_employee(st, "builder", "working", "HTML 제작 중", f"'{title}' 단일 HTML 웹툴 제작 중 (시도 {attempt}/{total_attempts})")
                else:
                    st["run"].update(stage="builder", stage_label="제작(재작업)", message=f"검수 피드백을 반영해 다시 만드는 중 (재시도 {attempt - 1}/{max_retries})")
                    store.set_employee(st, "builder", "fixing", "QA 피드백 반영 중", f"불합격 사유를 고쳐 다시 만드는 중 (재시도 {attempt - 1}/{max_retries})")
                store.set_employee(st, "qa", "idle", "제작 완료 대기", "지윤이 만드는 중… 기다리는 중 ☕")
                store.set_employee(st, "publisher", "idle", "휴식 중 · 대기", "검수가 끝나기를 기다리는 중 ☕")
                store.save_status(st)
                if attempt == 1:
                    log("info", "builder", f"제작 시작: '{title}' (/{slug}/) — 시도 {attempt}/{total_attempts}")
                else:
                    log("info", "builder", f"재작업 시작 (재시도 {attempt - 1}/{max_retries}) — QA 불합격 사유 반영")
                store.append_log("info", "builder", "엔진 호출 중… (무료 엔진 자동 라우팅)", run_id)

                try:
                    html, build_meta = builder_mod.build_site(topic, cfg, call_llm, feedback=feedback, attempt=attempt)
                    build_err = None
                except builder_mod.BuildError as exc:
                    html, build_err = None, str(exc)
                # LLMError 등은 아래 except 로 올라가 상위 오류 처리

                if html is None:
                    report = {
                        "passed": False, "score": 0, "mode": "none", "attempt": attempt, "checks": [],
                        "failed": [{"id": "build", "name": "HTML 생성", "detail": build_err or "알 수 없는 생성 오류"}],
                        "console_errors": [], "page_errors": [], "metrics": {}, "tested_at": iso_now(),
                    }
                    history.append({"attempt": attempt, "passed": False, "score": 0, "failed": [f"HTML 생성: {truncate(build_err or '', 80)}"]})
                    st = store.get_status()
                    st["qa"] = {"attempts": attempt, "passed": False, "report": report, "history": history}
                    store.save_status(st)
                    log("warn", "qa", f"시도 {attempt}/{total_attempts} 실패: 완전한 HTML을 받지 못했습니다 — {truncate(build_err or '', 120)}")
                    if retries >= max_retries:
                        break
                    retries += 1
                    attempt += 1
                    feedback = report
                    continue

                # 후보 저장
                html_path.write_text(html, encoding="utf-8")
                (cand_dir / "candidate.json").write_text(
                    json.dumps({
                        "slug": slug, "title": title, "attempt": attempt, "engine": build_meta,
                        "topic": topic, "created_at": iso_now(),
                    }, ensure_ascii=False, indent=2), encoding="utf-8",
                )
                log("success", "builder", f"'{title}' HTML 생성 완료 (시도 {attempt} · {build_meta.get('engine', '?')}:{build_meta.get('model', '?')} · {len(html):,}자)")

                # ---- 검수 ----
                stage_now = "qa"
                st = store.get_status()
                st["run"].update(stage="qa", stage_label="검수", substage=f"검수 시도 {attempt}/{total_attempts}", message=f"검수원 현우가 '{title}'을(를) 실제 브라우저로 검수 중 (시도 {attempt}/{total_attempts})")
                store.set_employee(st, "builder", "idle", "검수 대기", "현우의 검수 결과를 기다리는 중 ☕")
                store.set_employee(st, "qa", "working", "오류 검사 중", f"Playwright로 '{title}' 검수 중 (시도 {attempt}/{total_attempts})")
                store.save_status(st)
                log("info", "qa", f"검수 시작 (시도 {attempt}/{total_attempts}) — 실제 브라우저로 콘솔 에러·버튼 동작·모바일 가로 스크롤·SEO 확인")

                report = qa_mod.run_qa(html_path, cfg)
                report["attempt"] = attempt
                report["engine"] = build_meta
                (cand_dir / "qa_report.json").write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")

                history.append({
                    "attempt": attempt, "passed": report["passed"], "score": report["score"], "mode": report["mode"],
                    "failed": [f["name"] for f in report.get("failed", [])],
                })
                st = store.get_status()
                st["qa"] = {"attempts": attempt, "passed": report["passed"], "report": report, "history": history}
                store.save_status(st)

                if report["passed"]:
                    log("success", "qa", f"검수 통과 ✅ — 점수 {report['score']}점 · 시도 {attempt}회 · 모드 {report['mode']}")
                    break

                first = report["failed"][0] if report.get("failed") else {"name": "알 수 없음", "detail": ""}
                log("warn", "qa", f"검수 불합격 ❌ (시도 {attempt}/{total_attempts}) — {len(report['failed'])}건: {truncate(first['name'], 40)} · {truncate(first['detail'], 90)}")
                if retries >= max_retries:
                    break
                retries += 1
                attempt += 1
                feedback = report

            # ---- 3. 검수 결과 분기 ----------------------------------------
            assert report is not None
            if not report["passed"]:
                reason = f"최대 재시도({max_retries}회) 초과 — 마지막 실패: " + (report["failed"][0]["name"] + " · " + truncate(report["failed"][0]["detail"], 120) if report.get("failed") else "알 수 없음")
                st = store.get_status()
                now = iso_now()
                st["run"].update({
                    "active": False, "stage": "manual_review", "stage_label": "보류(manual_review)", "substage": None,
                    "finished_at": now, "message": f"검수 {attempt}회 시도 후에도 통과하지 못해 보류함으로 보냈습니다.",
                    "error": {"stage": "qa", "code": "manual_review", "message": reason, "hint": self._hint_for("qa"), "at": now},
                })
                st["manual_review"].insert(0, {
                    "id": run_id, "slug": slug, "title": title, "reason": reason, "attempts": attempt,
                    "max_retries": max_retries, "report": report, "history": history, "at": now, "topic": topic,
                })
                st["manual_review"] = st["manual_review"][:30]
                store.set_employee(st, "researcher", "idle", "휴식 중 · 대기", "조사 완료 — 다음 주제 대기 중 ☕")
                store.set_employee(st, "builder", "error", "보류 · 검수 미통과", "사유를 다 반영했는데도 기준을 넘지 못했어요")
                store.set_employee(st, "qa", "error", "불합격 통보 완료", "검수 기준을 통과하지 못했습니다")
                store.set_employee(st, "publisher", "idle", "휴식 중 · 대기", "배포할 통과작이 없어요")
                store.save_status(st)
                log("error", "system", f"최대 재시도({max_retries}회) 초과 → 보류(manual_review)로 이동: {slug}")
                store.append_history({"slug": slug, "title": title, "keywords": topic.get("keywords", []), "status": "manual_review", "reason": reason, "run_id": run_id})
                self._safe_sync_docs(cfg)
                return {"ok": True, "code": "manual_review", "slug": slug, "title": title, "attempts": attempt, "message": reason}

            # ---- 검수 통과: 후보 메타 저장 + 결재함 등록 -------------------
            qa_summary = {
                "passed": True, "score": report["score"], "attempts": attempt, "mode": report["mode"],
                "checks": report["checks"], "metrics": report["metrics"], "history": history,
            }
            entry = {
                "id": run_id, "slug": slug, "title": title, "description": topic.get("description", ""),
                "keywords": topic.get("keywords", []), "category": topic.get("category"),
                "preview_url": f"preview/{slug}/", "created_at": iso_now(),
                "topic": topic, "qa": qa_summary,
            }
            (cand_dir / "candidate.json").write_text(
                json.dumps({**entry, "attempt": attempt, "engine": build_meta}, ensure_ascii=False, indent=2), encoding="utf-8",
            )
            store.append_history({"slug": slug, "title": title, "keywords": topic.get("keywords", []), "status": "passed", "run_id": run_id})

            auto_deploy = bool(cfg.get("deploy", {}).get("auto_deploy", False))
            if auto_deploy_override is not None:
                auto_deploy = bool(auto_deploy_override)

            st = store.get_status()
            if auto_deploy:
                st["pending"].insert(0, entry)
                store.save_status(st)
                log("info", "publisher", "자동 배포 모드 ON — 결재 대기 없이 바로 배포합니다")
                deploy = self._do_publish(entry, ci_mode=ci_mode, run_id=run_id)
                return {"ok": True, "code": "published", "slug": slug, "title": title, "deploy": deploy, "attempts": attempt}

            st["pending"].insert(0, entry)
            st["pending"] = st["pending"][:20]
            now = iso_now()
            st["run"].update({
                "active": False, "stage": "awaiting_approval", "stage_label": "사장님 결재 대기", "substage": None,
                "finished_at": now, "message": f"검수 통과! '{title}' 사이트가 사장님 승인을 기다리고 있습니다.",
            })
            store.set_employee(st, "researcher", "done", "주제 발굴 완료", f"'{title}' 주제로 확정! 리서치 리포트가 저장됐어요.")
            store.set_employee(st, "builder", "done", "제작 완료!", f"'{title}' 웹툴 완성 (시도 {attempt}회)")
            store.set_employee(st, "qa", "done", "검수 통과!", f"통과 · 점수 {report['score']}점 · 시도 {attempt}회")
            store.set_employee(st, "publisher", "waiting_approval", "사장님 결재 대기", "결재함에 올렸어요. 승인하면 바로 배포합니다!")
            store.save_status(st)
            log("success", "publisher", f"결재함에 등록: '{title}' (/{slug}/) — 미리보기 preview/{slug}/")
            log("info", "publisher", "사장님이 '승인 후 배포'를 누르면 output/ 저장 + robots.txt/sitemap.xml + GitHub/IndexNow 배포를 진행합니다.")
            self._safe_sync_docs(cfg)
            return {"ok": True, "code": "awaiting_approval", "slug": slug, "title": title, "attempts": attempt, "score": report["score"]}

        except Exception as exc:  # noqa: BLE001
            err_msg = getattr(exc, "message", None) or str(exc) or exc.__class__.__name__
            st = store.get_status()
            now = iso_now()
            stage_label_map = {"researcher": "시장조사", "builder": "제작", "qa": "검수", "publishing": "배포", "kickoff": "착수 회의"}
            st["run"].update({
                "active": False, "stage": "error", "stage_label": "오류",
                "finished_at": now,
                "message": f"작업 중단: {truncate(err_msg, 140)}",
                "error": {"stage": stage_now, "code": "exception", "message": err_msg, "hint": self._hint_for(stage_now), "at": now},
            })
            emp = STAGE_TO_EMP.get(stage_now, "researcher")
            short_map = {"researcher": "조사 오류 발생", "builder": "제작 오류 발생", "qa": "검수 오류 발생", "publisher": "배포 오류 발생"}
            store.set_employee(st, emp, "error", short_map.get(emp, "작업 오류 발생"), truncate(err_msg, 190))
            store.save_status(st)
            log("error", emp, f"[{stage_label_map.get(stage_now, stage_now)} 오류] {truncate(err_msg, 300)}")
            store.append_log("error", "system", traceback.format_exc(limit=3).splitlines()[-1][:300], run_id)
            self._safe_sync_docs(cfg)
            return {"ok": False, "code": "error", "stage": stage_now, "message": err_msg}

    # ---------------------------------------------------------------- approve
    def start_approve(self, slug: str) -> tuple[bool, str, str]:
        with self._lock:
            if self._running or self._approving:
                return False, "busy", "작업이 진행 중일 때는 승인할 수 없습니다. 끝난 뒤 다시 눌러 주세요."
            st = self.store.get_status()
            entry = next((p for p in st.get("pending", []) if p.get("slug") == slug), None)
            if not entry:
                return False, "not_found", "결재함에서 해당 사이트를 찾지 못했습니다."
            self._approving = True
        t = threading.Thread(target=self._approve_guarded, args=(slug,), daemon=True)
        t.start()
        return True, "started", "승인 완료 — 배포를 시작합니다."

    def approve_sync(self, slug: str) -> dict:
        """테스트/CLI 용 동기 승인."""
        with self._lock:
            st = self.store.get_status()
            entry = next((p for p in st.get("pending", []) if p.get("slug") == slug), None)
            if not entry:
                return {"ok": False, "code": "not_found", "message": "결재함에서 해당 사이트를 찾지 못했습니다."}
        return self._approve(entry)

    def _approve_guarded(self, slug: str) -> None:
        try:
            st = self.store.get_status()
            entry = next((p for p in st.get("pending", []) if p.get("slug") == slug), None)
            if entry:
                self._approve(entry)
        finally:
            with self._lock:
                self._approving = False

    def _approve(self, entry: dict) -> dict:
        self.reload_config()
        st = self.store.get_status()
        now = iso_now()
        run_id = (st.get("run") or {}).get("id")
        st["run"].update({
            "active": True, "stage": "publishing", "stage_label": "배포 중", "substage": None,
            "finished_at": None, "slug": entry["slug"],
            "message": f"'{entry['title']}' 승인 확인 — 배포를 준비합니다.", "error": None,
        })
        self.store.set_employee(st, "publisher", "working", "배포 준비 중", f"'{entry['title']}' output/ 패키징·sitemap 생성 중…")
        self.store.save_status(st)
        self.store.append_log("info", "publisher", f"사장님 승인 확인 — '{entry['title']}' 배포 시작", run_id)
        try:
            deploy = self._do_publish(entry, ci_mode=False, run_id=run_id)
            return {"ok": True, "code": "published", "slug": entry["slug"], "deploy": deploy}
        except Exception as exc:  # noqa: BLE001
            msg = getattr(exc, "message", None) or str(exc)
            st = self.store.get_status()
            st["run"].update({
                "active": False, "stage": "error", "stage_label": "배포 오류", "finished_at": iso_now(),
                "message": f"배포 중 오류: {truncate(msg, 140)}",
                "error": {"stage": "publishing", "code": "exception", "message": msg, "hint": self._hint_for("publishing"), "at": iso_now()},
            })
            self.store.set_employee(st, "publisher", "error", "배포 오류 발생", truncate(msg, 190))
            self.store.save_status(st)
            self.store.append_log("error", "publisher", f"배포 실패: {truncate(msg, 300)}", run_id)
            return {"ok": False, "code": "error", "message": msg}

    def _do_publish(self, entry: dict, ci_mode: bool, run_id: str | None) -> dict:
        store = self.store
        cfg = self.cfg
        slug = entry["slug"]
        title = entry.get("title") or slug

        def plog(level: str, msg: str):
            store.append_log(level, "publisher", msg, run_id)

        deploy = publisher_mod.publish(store, entry, cfg, log_fn=plog, ci_mode=ci_mode)

        st = store.get_status()
        st["pending"] = [p for p in st.get("pending", []) if p.get("slug") != slug]
        status_ok = deploy.get("status") in ("pushed", "ci_commit", "not_configured")
        now = iso_now()
        rec = {
            "slug": slug,
            "title": title,
            "description": entry.get("description", ""),
            "keywords": entry.get("keywords", []),
            "category": entry.get("category"),
            "url": f"output/{slug}/",
            "preview_url": f"preview/{slug}/",
            "published_at": now,
            "deploy": deploy,
            "topic": {k: (entry.get("topic") or {}).get(k) for k in ("title", "slug", "category", "why", "score", "keywords", "features", "description")},
            "qa": entry.get("qa"),
        }
        st["published"] = [rec] + [p for p in st.get("published", []) if p.get("slug") != slug]
        st["published"] = st["published"][:60]

        if deploy.get("status") == "push_failed":
            stage_label = "배포 실패(로컬 저장됨)"
            msg = f"'{title}' 로컬 output/ 저장 완료 — GitHub 푸시는 실패했습니다: {deploy.get('message', '')}"
        elif deploy.get("status") == "pushed":
            stage_label = "배포 완료"
            msg = f"'{title}' GitHub 배포 완료! 🚀 {deploy.get('site_url', '')}"
        elif deploy.get("status") == "ci_commit":
            stage_label = "배포 완료(CI)"
            msg = f"'{title}' 배포 완료 — GitHub Actions가 커밋·푸시합니다. {deploy.get('site_url', '')}"
        else:
            stage_label = "배포 완료(로컬)"
            msg = f"'{title}' output/{slug}/ 에 저장 완료 — GitHub 자동 푸시는 꺼져 있습니다."

        st["run"].update({
            "active": False, "stage": "published", "stage_label": stage_label, "substage": None,
            "finished_at": now, "slug": slug, "message": msg, "error": None,
        })
        store.set_employee(st, "researcher", "idle", "휴식 중 · 대기", "다음 주제를 기다리는 중 ☕")
        store.set_employee(st, "builder", "idle", "휴식 중 · 대기", "다음 제작을 기다리는 중 ☕")
        store.set_employee(st, "qa", "idle", "휴식 중 · 대기", "다음 검수를 기다리는 중 ☕")
        store.set_employee(st, "publisher", "done", "배포 완료!", truncate(msg, 120))
        store.save_status(st)

        plog("success" if status_ok else "warn", f"배포 결과: {slug} → {deploy.get('site_url', 'output/' + slug + '/')} · 상태 {deploy.get('status')}")
        guidance = deploy.get("guidance") or {}
        if guidance.get("sitemap_url"):
            plog("info", f"Search Console 안내: {guidance.get('sitemap_url')} 을 Sitemaps에 제출하세요 (1회).")
        self._safe_sync_docs(cfg)
        return deploy

    def _safe_sync_docs(self, cfg: dict) -> None:
        try:
            docs_sync.sync_docs(self.store, cfg)
        except Exception as exc:  # noqa: BLE001
            self.store.append_log("warn", "system", f"docs/ 동기화 실패: {truncate(str(exc), 120)}")
