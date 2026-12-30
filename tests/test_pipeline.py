"""오케스트레이터 · 무료 API 라우팅 · 배포 · docs 동기화 테스트 (가짜 LLM 주입, QA는 실제 Playwright)."""
from __future__ import annotations

import copy
import json
import os
import shutil
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from pipeline import config as config_mod  # noqa: E402
from pipeline import gemini as gemini_mod  # noqa: E402
from pipeline import llm  # noqa: E402
from pipeline.orchestrator import Orchestrator  # noqa: E402
from pipeline.store import Store  # noqa: E402
from tests.samples import ERROR_HTML, GOOD_HTML  # noqa: E402

FAKE_KEYS = {"GEMINI_API_KEY": "dummy-test-gemini", "GROQ_API_KEY": "dummy-test-groq"}

PLANNER_JSON = json.dumps({
    "candidates": [
        {
            "title": "글자수 세기 프로", "slug": "char-counter", "category": "생활 유틸리티",
            "target_user": "자기소개서를 쓰는 취업 준비생", "problem": "글자수 제한 확인이 번거롭다",
            "tagline": "공백 포함·제외 글자수 즉시 계산",
            "description": "문장을 붙여넣으면 공백 포함/제외 글자수와 단어 수를 바로 계산해 주는 무료 도구입니다.",
            "search_keywords": ["글자수 세기", "글자수 계산기"], "features": ["글자수 계산", "단어 수 세기"],
            "design_notes": "밝은 카드형", "sample_inputs": ["안녕하세요"],
        },
        {
            "title": "절삭 속도 계산기", "slug": "cut-speed-calc", "category": "계산기",
            "target_user": "기계 가공 현장 작업자", "problem": "절삭 속도를 매번 외우기 어렵다",
            "tagline": "공구 지름·RPM으로 절삭 속도 계산",
            "description": "공구 지름과 회전수(RPM)를 넣으면 절삭 속도(m/min)를 계산해 주는 현장용 도구입니다.",
            "search_keywords": ["절삭 속도", "절삭 속도 계산"], "features": ["절삭 속도 계산"],
            "design_notes": "깔끔한 계산기", "sample_inputs": ["50", "1200"],
        },
    ]
}, ensure_ascii=False)

SCORER_JSON = json.dumps({
    "scores": [
        {"slug": "char-counter", "demand": 26, "competition": 18, "utility": 22, "spam_safety": 17, "total": 83,
         "strengths": "검색 수요가 꾸준하고 한 페이지로 완성도 높게 구현 가능", "risks": "경쟁 사이트가 다소 있음", "reject_reason": ""},
        {"slug": "cut-speed-calc", "demand": 14, "competition": 20, "utility": 19, "spam_safety": 18, "total": 71,
         "strengths": "틈새 수요가 분명함", "risks": "검색량이 적음", "reject_reason": "검색 수요가 1위 후보보다 낮음"},
    ],
    "winner_slug": "char-counter",
    "selection_reason": "검색 수요 26/30과 실용성 22/25가 가장 높고, 단일 HTML로 완성도 있게 구현할 수 있어 1위로 선정했습니다.",
}, ensure_ascii=False)


class StubLLM:
    """실제 API 대신 응답을 돌려주는 테스트용 LLM (호출 기록 저장)."""

    def __init__(self, build_responses, planner=PLANNER_JSON, scorer=SCORER_JSON):
        self.build_responses = list(build_responses)
        self.planner = planner
        self.scorer = scorer
        self.calls: list[dict] = []

    def __call__(self, prompt, system=None, role="builder", cfg=None, timeout=None, max_output_tokens=None):
        self.calls.append({"role": role, "prompt": prompt})
        if role == "researcher":
            if "[평가할 후보 기획안]" in prompt:
                return self.scorer, {"engine": "groq", "model": "openai/gpt-oss-120b", "attempts": []}
            return self.planner, {"engine": "groq", "model": "openai/gpt-oss-120b", "attempts": []}
        if role == "builder":
            idx = sum(1 for c in self.calls if c["role"] == "builder") - 1
            resp = self.build_responses[min(idx, len(self.build_responses) - 1)]
            return resp, {"engine": "gemini", "model": "gemini-3.8-flash", "attempts": []}
        raise AssertionError(f"예상하지 못한 역할: {role}")


def make_env(tmp: Path, overrides: dict | None = None):
    cfg_base = copy.deepcopy(config_mod.DEFAULTS)
    cfg_base["deploy"]["github"]["enabled"] = False
    cfg_base["deploy"]["github"]["pages_base_url"] = ""
    cfg_base["deploy"]["auto_deploy"] = False
    if overrides:
        cfg_base = config_mod.deep_merge(cfg_base, overrides)
    (tmp / "config.example.json").write_text(json.dumps(cfg_base, ensure_ascii=False, indent=2), encoding="utf-8")
    if not (tmp / "web").exists():
        shutil.copytree(ROOT / "web", tmp / "web")
    cfg = config_mod.load_config(tmp)
    store = Store(tmp, max_per_week=int(cfg["limits"]["max_per_week"]))
    orch = Orchestrator(store, cfg, stage_delay=0)
    return store, orch, cfg


class PipelineTest(unittest.TestCase):
    def setUp(self):
        self.tmp_obj = tempfile.TemporaryDirectory()
        self.tmp = Path(self.tmp_obj.name)

    def tearDown(self):
        self.tmp_obj.cleanup()

    @mock.patch.dict(os.environ, FAKE_KEYS, clear=False)
    def test_full_flow_retry_then_approve_publish(self):
        store, orch, cfg = make_env(self.tmp)
        stub = StubLLM([ERROR_HTML, GOOD_HTML])  # 1차 불합격 → 2차 통과

        result = orch.run_sync(trigger="cli", llm_fn=stub)
        self.assertTrue(result["ok"], result)
        self.assertEqual(result["code"], "awaiting_approval")
        self.assertEqual(result["attempts"], 2)
        self.assertEqual(result["slug"], "char-counter")

        st = store.get_status()
        self.assertEqual(st["run"]["stage"], "awaiting_approval")
        self.assertEqual(st["qa"]["attempts"], 2)
        self.assertEqual([h["passed"] for h in st["qa"]["history"]], [False, True])
        self.assertEqual(len(st["pending"]), 1)
        self.assertEqual(st["pending"][0]["preview_url"], "preview/char-counter/")
        self.assertEqual(st["employees"]["publisher"]["status"], "waiting_approval")
        self.assertEqual(st["employees"]["publisher"]["short_label"], "사장님 결재 대기")

        # 재시도 때 제작자에게 QA 불합격 사유가 전달됐는지
        builder_calls = [c for c in stub.calls if c["role"] == "builder"]
        self.assertEqual(len(builder_calls), 2)
        self.assertNotIn("이전 검수 불합격 사유", builder_calls[0]["prompt"])
        self.assertIn("이전 검수 불합격 사유", builder_calls[1]["prompt"])

        # 심층 시장조사 리포트 저장 (단계 5개 + 후보 점수표)
        rep = st["research"]
        self.assertIsNotNone(rep)
        self.assertEqual([s["key"] for s in rep["steps"]], ["collect", "dedupe", "plan", "score", "select"])
        self.assertEqual(rep["winner_slug"], "char-counter")
        self.assertEqual(rep["proposals"][0]["scores"]["total"], 83)
        self.assertTrue((store.state_dir / "research_latest.json").exists())
        reports = list((store.state_dir / "research_reports").glob("*-char-counter.json"))
        self.assertEqual(len(reports), 1)
        self.assertIn("중복", " ".join(s["label"] for s in rep["steps"]))

        # 쿼터 1회 사용 + history 기록
        self.assertEqual(store.get_quota()["used"], 1)
        hist = store.get_history()
        self.assertEqual(hist[-1]["slug"], "char-counter")

        # 로그에 단계별 흐름이 남았는지
        logs = " ".join(l["message"] for l in store.get_logs())
        for word in ("수집", "중복 제거", "후보 기획", "점수 평가", "최종 선정", "검수 통과"):
            self.assertIn(word, logs)

        # docs/ 정적 동기화 확인
        self.assertTrue((store.docs_dir / "index.html").exists())
        self.assertTrue((store.docs_dir / "state" / "status.json").exists())
        self.assertTrue((store.docs_dir / "preview" / "char-counter" / "index.html").exists())

        # 승인 → 배포
        ap = orch.approve_sync("char-counter")
        self.assertTrue(ap["ok"], ap)
        self.assertEqual(ap["code"], "published")
        self.assertEqual(ap["deploy"]["status"], "not_configured")  # GitHub 푸시 꺼짐 → 로컬 저장

        out_dir = store.output_dir / "char-counter"
        self.assertTrue((out_dir / "index.html").exists())
        self.assertTrue((out_dir / "robots.txt").exists())
        self.assertTrue((out_dir / "sitemap.xml").exists())
        self.assertIn("/char-counter/", (out_dir / "sitemap.xml").read_text(encoding="utf-8"))
        self.assertTrue((store.output_dir / "sitemap.xml").exists())
        self.assertTrue((store.output_dir / "robots.txt").exists())
        self.assertIn("/char-counter/", (store.output_dir / "sitemap.xml").read_text(encoding="utf-8"))

        st = store.get_status()
        self.assertEqual(st["run"]["stage"], "published")
        self.assertEqual(len(st["pending"]), 0)
        self.assertEqual(len(st["published"]), 1)
        self.assertEqual(st["published"][0]["url"], "output/char-counter/")
        self.assertEqual(st["published"][0]["deploy"]["status"], "not_configured")
        self.assertEqual(st["employees"]["publisher"]["status"], "done")

        # docs/ 에 output·state 가 동기화됐는지
        self.assertTrue((store.docs_dir / "output" / "char-counter" / "index.html").exists())
        docs_status = json.loads((store.docs_dir / "state" / "status.json").read_text(encoding="utf-8"))
        self.assertEqual(len(docs_status["published"]), 1)

    @mock.patch.dict(os.environ, FAKE_KEYS, clear=False)
    def test_manual_review_after_max_retries(self):
        store, orch, cfg = make_env(self.tmp, {"limits": {"max_retries": 1}})
        stub = StubLLM([ERROR_HTML])  # 계속 불합격

        result = orch.run_sync(trigger="cli", llm_fn=stub)
        self.assertTrue(result["ok"], result)
        self.assertEqual(result["code"], "manual_review")
        self.assertEqual(result["attempts"], 2)  # 최초 1회 + 재시도 1회(max_retries=1)

        st = store.get_status()
        self.assertEqual(st["run"]["stage"], "manual_review")
        self.assertEqual(st["run"]["error"]["code"], "manual_review")
        self.assertEqual(len(st["manual_review"]), 1)
        self.assertEqual(st["manual_review"][0]["attempts"], 2)
        self.assertEqual(len(st["pending"]), 0)
        self.assertEqual(len(st["published"]), 0)
        self.assertEqual(store.get_quota()["used"], 1)
        self.assertFalse((store.output_dir / "char-counter").exists())
        logs = " ".join(l["message"] for l in store.get_logs())
        self.assertIn("최대 재시도", logs)
        self.assertEqual(store.get_history()[-1]["status"], "manual_review")

    def test_no_api_key_records_real_error(self):
        env = {k: v for k, v in os.environ.items() if k not in ("GEMINI_API_KEY", "GROQ_API_KEY")}
        with mock.patch.dict(os.environ, env, clear=True):
            store, orch, cfg = make_env(self.tmp)
            stub = StubLLM([GOOD_HTML])
            result = orch.run_sync(trigger="cli", llm_fn=stub)

        self.assertFalse(result["ok"])
        self.assertEqual(result["code"], "no_api_key")
        self.assertEqual(stub.calls, [])  # 시뮬레이션처럼 가짜로 진행하지 않음
        st = store.get_status()
        self.assertEqual(st["run"]["stage"], "error")
        self.assertEqual(st["run"]["error"]["code"], "no_api_key")
        self.assertIn("GROQ_API_KEY", st["run"]["error"]["message"])
        self.assertIn("시뮬레이션하지 않습니다", st["run"]["error"]["message"])
        self.assertEqual(store.get_quota()["used"], 0)
        for emp in ("researcher", "builder", "qa", "publisher"):
            self.assertEqual(st["employees"][emp]["status"], "error")
            self.assertEqual(st["employees"][emp]["short_label"], "API 키 확인 필요")
        logs = store.get_logs()
        self.assertEqual(logs[-1]["level"], "error")
        self.assertIn("API_KEY", logs[-1]["message"])

    @mock.patch.dict(os.environ, FAKE_KEYS, clear=False)
    def test_quota_exceeded_stops_without_calling_llm(self):
        store, orch, cfg = make_env(self.tmp, {"limits": {"max_per_week": 1}})
        stub = StubLLM([GOOD_HTML])
        first = orch.run_sync(trigger="cli", llm_fn=stub)
        self.assertEqual(first["code"], "awaiting_approval")
        self.assertEqual(store.get_quota()["used"], 1)

        calls_before = len(stub.calls)
        second = orch.run_sync(trigger="cli", llm_fn=stub)
        self.assertFalse(second["ok"])
        self.assertEqual(second["code"], "quota_exceeded")
        self.assertEqual(len(stub.calls), calls_before)  # LLM 호출 없음
        self.assertEqual(store.get_quota()["used"], 1)
        st = store.get_status()
        self.assertEqual(st["run"]["error"]["code"], "quota_exceeded")
        self.assertIn("한도", st["run"]["error"]["message"])
        self.assertEqual(st["employees"]["researcher"]["short_label"], "주간 한도 소진")

    @mock.patch.dict(os.environ, FAKE_KEYS, clear=False)
    def test_llm_role_routing_and_fallback(self):
        cfg = copy.deepcopy(config_mod.DEFAULTS)
        plan = llm.role_plan(cfg)
        self.assertEqual(plan["researcher"]["engine"], "groq")
        self.assertEqual(plan["qa"]["engine"], "groq")
        self.assertEqual(plan["builder"]["engine"], "gemini")
        self.assertEqual(plan["publisher"]["engine"], "gemini")
        self.assertEqual(plan["researcher"]["model"], "openai/gpt-oss-120b")
        self.assertEqual(plan["builder"]["model"], "gemini-3.8-flash")

        # Gemini 키만 있을 때 → 모든 역할 Gemini
        only_gemini = {"GEMINI_API_KEY": "dummy", "GROQ_API_KEY": ""}
        with mock.patch.dict(os.environ, only_gemini, clear=False):
            plan2 = llm.role_plan(cfg)
            self.assertEqual(plan2["researcher"]["engine"], "gemini")
            self.assertEqual(plan2["builder"]["engine"], "gemini")

        # Groq 키만 있을 때 → 모든 역할 Groq
        only_groq = {"GEMINI_API_KEY": "", "GROQ_API_KEY": "dummy"}
        with mock.patch.dict(os.environ, only_groq, clear=False):
            plan3 = llm.role_plan(cfg)
            self.assertEqual(plan3["builder"]["engine"], "groq")
            self.assertEqual(plan3["researcher"]["engine"], "groq")

        # Groq 429 → Gemini 자동 폴백 (researcher)
        with mock.patch.dict(os.environ, FAKE_KEYS, clear=False):
            with mock.patch.object(llm, "_groq_call", side_effect=gemini_mod.GeminiError("Groq 무료 호출 한도 초과 (HTTP 429)", status_code=429)):
                with mock.patch.object(gemini_mod, "generate", return_value=("gemini result", "gemini-3.8-flash")):
                    text, meta = llm.generate("hi", role="researcher", cfg=cfg)
        self.assertEqual(text, "gemini result")
        self.assertEqual(meta["engine"], "gemini")
        self.assertTrue(any("429" in a for a in meta["attempts"]))

        # Gemini 429 → Groq 자동 폴백 (builder)
        with mock.patch.dict(os.environ, FAKE_KEYS, clear=False):
            with mock.patch.object(gemini_mod, "generate", side_effect=gemini_mod.GeminiError("무료 호출 한도 (HTTP 429)", status_code=429)):
                with mock.patch.object(llm, "_groq_call", return_value="groq result"):
                    text2, meta2 = llm.generate("hi", role="builder", cfg=cfg)
        self.assertEqual(text2, "groq result")
        self.assertEqual(meta2["engine"], "groq")
        self.assertEqual(meta2["model"], "openai/gpt-oss-120b")

    @mock.patch.dict(os.environ, FAKE_KEYS, clear=False)
    def test_auto_deploy_mode_publishes_without_approval(self):
        store, orch, cfg = make_env(self.tmp, {"deploy": {"auto_deploy": True}})
        stub = StubLLM([GOOD_HTML])
        result = orch.run_sync(trigger="cli", llm_fn=stub)
        self.assertEqual(result["code"], "published")
        self.assertEqual(result["deploy"]["status"], "not_configured")
        st = store.get_status()
        self.assertEqual(len(st["pending"]), 0)
        self.assertEqual(len(st["published"]), 1)
        self.assertTrue((store.output_dir / "char-counter" / "index.html").exists())

    def test_ci_publish_urls_include_output_prefix(self):
        """GitHub Pages(docs/) 배포 모드에서는 공개 URL 앞에 output/ 이 붙어야 합니다."""
        from pipeline import publisher as publisher_mod
        store, orch, cfg = make_env(self.tmp, {"deploy": {"github": {"pages_base_url": "https://example.github.io/demo"}}})
        cand = store.candidates_dir / "char-counter"
        cand.mkdir(parents=True, exist_ok=True)
        (cand / "index.html").write_text(GOOD_HTML, encoding="utf-8")
        entry = {"slug": "char-counter", "title": "글자수 세기 프로", "description": "설명", "keywords": ["글자수"]}

        deploy = publisher_mod.publish(store, entry, cfg, ci_mode=True)
        self.assertEqual(deploy["site_url"], "https://example.github.io/demo/output/char-counter/")
        self.assertEqual(deploy["sitemap_url"], "https://example.github.io/demo/output/sitemap.xml")
        self.assertIn("/demo/output/char-counter/", (store.output_dir / "char-counter" / "sitemap.xml").read_text(encoding="utf-8"))
        self.assertIn("/demo/output/char-counter/sitemap.xml", (store.output_dir / "char-counter" / "robots.txt").read_text(encoding="utf-8"))
        self.assertIn("/demo/output/char-counter/", (store.output_dir / "sitemap.xml").read_text(encoding="utf-8"))
        self.assertIn("/demo/output/sitemap.xml", (store.output_dir / "robots.txt").read_text(encoding="utf-8"))


if __name__ == "__main__":
    unittest.main(verbosity=2)
