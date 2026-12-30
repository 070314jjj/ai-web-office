"""시장조사원 민수 — 심층 다단계 시장조사 파이프라인.

흐름: 수집 → 중복 제거 → 후보 기획(1차 Gemini) → 점수 평가(2차 Gemini) → 최종 선정 → 리포트 저장

수집 소스 (전부 공개·비로그인):
1. Google Trends 일간 급상승 검색어 RSS  https://trends.google.com/trending/rss?geo=KR
2. 네이버 자동완성 API                   https://ac.search.naver.com/nx/ac?q=...
3. Google 자동완성(suggestqueries)       https://suggestqueries.google.com/complete/search?...
4. 기본 씨드 카테고리(계산기/변환기/체크리스트/일정·D-day/생활 유틸리티 …)
"""
from __future__ import annotations

import json
import time
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime

from .store import iso_now, now_kst
from .util import extract_json, slugify_ascii, truncate, unique_slug

UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0 Safari/537.36"
TRENDS_NS = {"ht": "https://trends.google.com/trending/rss"}

# 기본 씨드 카테고리 (키워드 수집이 실패해도 이 카테고리로 후보를 폭넓게 뽑습니다)
SEED_CATEGORIES = [
    ("계산기", ["계산기", "할인율 계산", "적금 이자 계산", "연봉 실수령액", "평균 계산", "비율 계산", "절삭 속도 계산", "용접 입열량 계산"]),
    ("변환기", ["단위 변환", "환율 계산", "진법 변환", "색상 코드 변환", "도면 치수 변환", "로마 숫자 변환"]),
    ("체크리스트", ["체크리스트 만들기", "준비물 체크리스트", "여행 짐 싸기 체크리스트", "이사 체크리스트"]),
    ("일정·D-day", ["디데이 계산", "날짜 계산", "수능 디데이", "근무일 계산", "만 나이 계산"]),
    ("생활 유틸리티", ["타이머", "타이핑 속도 측정", "글자수 세기", "비밀번호 생성", "랜덤 뽑기", "수면 시간 계산", "더치페이 계산"]),
]


# ----------------------------------------------------------------------------
# 1) 수집
# ----------------------------------------------------------------------------
def _get(url: str, timeout: float = 6.0) -> bytes:
    req = urllib.request.Request(url, headers={"User-Agent": UA, "Accept": "*/*"})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return resp.read()


def fetch_google_trends(geo: str = "KR", timeout: float = 8.0) -> list[dict]:
    url = f"https://trends.google.com/trending/rss?geo={urllib.parse.quote(geo or 'KR')}"
    root = ET.fromstring(_get(url, timeout))
    items = []
    for item in root.iter("item"):
        title = (item.findtext("title") or "").strip()
        traffic = (item.findtext("ht:approx_traffic", default="", namespaces=TRENDS_NS) or "").strip()
        if title:
            items.append({"keyword": title, "traffic": traffic})
    return items


def fetch_naver_suggest(query: str, timeout: float = 5.0) -> list[str]:
    q = urllib.parse.quote(query)
    url = (
        "https://ac.search.naver.com/nx/ac?q=" + q
        + "&con=0&frm=nv&ans=2&r_format=json&r_enc=UTF-8&r_unicode=0&t_koreng=1&run=2&rev=4&q_enc=UTF-8&st=100"
    )
    data = json.loads(_get(url, timeout).decode("utf-8", errors="replace"))
    out: list[str] = []
    for group in data.get("items", []):
        for entry in group:
            if isinstance(entry, (list, tuple)) and entry and isinstance(entry[0], str):
                out.append(entry[0].strip())
    return out


def fetch_google_suggest(query: str, timeout: float = 5.0) -> list[str]:
    q = urllib.parse.quote(query)
    url = f"https://suggestqueries.google.com/complete/search?client=firefox&hl=ko&gl=kr&q={q}"
    data = json.loads(_get(url, timeout).decode("utf-8", errors="replace"))
    if isinstance(data, list) and len(data) > 1 and isinstance(data[1], list):
        return [str(k).strip() for k in data[1] if str(k).strip()]
    return []


def _traffic_bonus(traffic: str) -> int:
    digits = "".join(ch for ch in (traffic or "") if ch.isdigit())
    try:
        n = int(digits or 0)
    except ValueError:
        n = 0
    if n >= 5000:
        return 4
    if n >= 1000:
        return 3
    if n >= 200:
        return 2
    if n > 0:
        return 1
    return 0


def collect_signals(cfg: dict) -> dict:
    """실제 검색 시그널을 모읍니다. 일부 소스가 실패해도 나머지로 계속 진행합니다."""
    rcfg = cfg.get("researcher", {})
    geo = rcfg.get("trend_geo", "KR")
    seeds_all = [str(s).strip() for s in (rcfg.get("seeds") or []) if str(s).strip()]
    max_seeds = int(rcfg.get("max_seeds_per_run", 18) or 18)

    # 주차마다 다른 씨앗 키워드 묶음을 돌려 가며 조사
    if seeds_all:
        offset = (datetime.now().isocalendar().week * 7) % len(seeds_all)
        seeds = (seeds_all[offset:] + seeds_all[:offset])[:max_seeds]
    else:
        seeds = []

    errors: list[str] = []
    trends: list[dict] = []
    naver: dict[str, list[str]] = {}
    google: dict[str, list[str]] = {}

    def job_trends():
        return ("trends", fetch_google_trends(geo))

    def job_naver(seed: str):
        return ("naver", seed, fetch_naver_suggest(seed))

    def job_google(seed: str):
        return ("google", seed, fetch_google_suggest(seed))

    jobs = []
    with ThreadPoolExecutor(max_workers=6) as pool:
        jobs.append(pool.submit(job_trends))
        for s in seeds:
            jobs.append(pool.submit(job_naver, s))
            jobs.append(pool.submit(job_google, s))
        for fut in as_completed(jobs):
            try:
                res = fut.result()
            except Exception as exc:  # noqa: BLE001
                errors.append(str(exc)[:120])
                continue
            if res[0] == "trends":
                trends = res[1]
            elif res[0] == "naver":
                naver[res[1]] = res[2]
            elif res[0] == "google":
                google[res[1]] = res[2]

    agg: dict[str, dict] = {}

    def add(keyword: str, source: str, bonus: int = 0):
        kw = (keyword or "").strip()
        if len(kw) < 2 or len(kw) > 40:
            return
        entry = agg.setdefault(kw, {"keyword": kw, "sources": set(), "bonus": 0})
        entry["sources"].add(source)
        entry["bonus"] = max(entry["bonus"], bonus)

    for t in trends:
        add(t["keyword"], "google_trends", _traffic_bonus(t.get("traffic", "")))
    for kws in naver.values():
        for kw in kws:
            add(kw, "naver")
    for kws in google.values():
        for kw in kws:
            add(kw, "google")

    candidates = []
    for entry in agg.values():
        score = len(entry["sources"]) * 2 + entry["bonus"] + (1 if len(entry["keyword"]) >= 4 else 0)
        candidates.append({"keyword": entry["keyword"], "sources": sorted(entry["sources"]), "score": score})
    candidates.sort(key=lambda c: (-c["score"], c["keyword"]))

    return {
        "collected_at": iso_now(),
        "geo": geo,
        "sources": {
            "google_trends": {"ok": bool(trends), "count": len(trends), "top": trends[:10]},
            "naver_suggest": {"ok": bool(naver), "queries": len(naver), "keywords": sum(len(v) for v in naver.values())},
            "google_suggest": {"ok": bool(google), "queries": len(google), "keywords": sum(len(v) for v in google.values())},
            "seed_categories": {"ok": True, "count": len(SEED_CATEGORIES)},
        },
        "candidates": candidates[:80],
        "seeds_used": seeds,
        "errors": errors[:5],
    }


# ----------------------------------------------------------------------------
# 2) 중복 제거
# ----------------------------------------------------------------------------
def _norm(text: str) -> str:
    return "".join(str(text or "").lower().split())


def collect_existing(store, status: dict) -> dict:
    """이미 만든 주제(output/ · history.json · status)를 모아 중복 판별용 집합을 만듭니다."""
    slugs: set[str] = set()
    titles: list[str] = []
    keywords: list[str] = []

    # output/ 폴더 (실제 배포된 사이트)
    try:
        for child in store.output_dir.iterdir():
            if child.is_dir() and (child / "index.html").exists():
                slugs.add(child.name.lower())
                meta_path = child / "site.json"
                if meta_path.exists():
                    try:
                        meta = json.loads(meta_path.read_text(encoding="utf-8"))
                        if meta.get("title"):
                            titles.append(str(meta["title"]))
                        keywords.extend(str(k) for k in (meta.get("keywords") or []))
                    except Exception:
                        pass
    except Exception:
        pass

    # state/history.json (지금까지 만든 모든 주제 기록)
    history = store.get_history()
    for h in history:
        if not isinstance(h, dict):
            continue
        if h.get("slug"):
            slugs.add(str(h["slug"]).lower())
        if h.get("title"):
            titles.append(str(h["title"]))
        keywords.extend(str(k) for k in (h.get("keywords") or []))

    # status 의 각 목록
    for key in ("published", "pending", "manual_review"):
        for item in status.get(key, []) or []:
            if not isinstance(item, dict):
                continue
            if item.get("slug"):
                slugs.add(str(item["slug"]).lower())
            if item.get("title"):
                titles.append(str(item["title"]))
            topic = item.get("topic") or {}
            keywords.extend(str(k) for k in (topic.get("keywords") or item.get("keywords") or []))

    def dedupe(seq):
        seen, out = set(), []
        for x in seq:
            n = _norm(x)
            if n and n not in seen:
                seen.add(n)
                out.append(str(x))
        return out

    return {
        "slugs": sorted(slugs),
        "titles": dedupe(titles),
        "keywords": dedupe(keywords),
        "history_count": len(history),
    }


def _is_duplicate_text(text: str, existing: dict) -> bool:
    n = _norm(text)
    if not n:
        return False
    if n in {_norm(s) for s in existing.get("slugs", [])}:
        return True
    for t in existing.get("titles", []):
        nt = _norm(t)
        if nt and (n == nt or (len(nt) >= 3 and (nt in n or n in nt))):
            return True
    for k in existing.get("keywords", []):
        nk = _norm(k)
        if nk and (n == nk or (len(nk) >= 3 and nk in n)):
            return True
    return False


def dedupe_keywords(candidates: list[dict], existing: dict) -> tuple[list[dict], list[dict]]:
    kept, removed = [], []
    for c in candidates:
        if _is_duplicate_text(c["keyword"], existing):
            removed.append(c)
        else:
            kept.append(c)
    return kept, removed


def dedupe_proposals(proposals: list[dict], existing: dict) -> tuple[list[dict], list[dict]]:
    kept, removed = [], []
    existing_slugs = {s.lower() for s in existing.get("slugs", [])}
    for p in proposals:
        slug = slugify_ascii(str(p.get("slug") or ""))
        duplicate = slug in existing_slugs or _is_duplicate_text(str(p.get("title") or ""), existing)
        if not duplicate:
            # 후보 키워드 중 이미 다룬 키워드가 과반이면 중복으로 간주
            kws = [str(k) for k in (p.get("search_keywords") or p.get("keywords") or [])]
            if kws and sum(1 for k in kws if _is_duplicate_text(k, existing)) >= max(2, len(kws) // 2 + 1):
                duplicate = True
        if duplicate:
            removed.append(p)
        else:
            kept.append(p)
    return kept, removed


# ----------------------------------------------------------------------------
# 프롬프트
# ----------------------------------------------------------------------------
PLANNER_SYSTEM = """당신은 1인 웹 스튜디오 '한솔 웹스튜디오'의 시장조사원 '민수'입니다.
지금은 1단계 '후보 기획'입니다. 실제 수집 시그널과 씨드 카테고리를 참고해, 서로 다른 결의 웹툴 기획안 5~7개를 만드세요.

아주 중요한 제약:
- 결과물은 서버 없이 브라우저에서만 동작하는 단일 HTML 파일(HTML+CSS+JS) 하나로 만듭니다. 로그인·결제·서버 저장·외부 API·파일 업로드가 필요한 아이디어는 금지입니다.
- 한국인 일반 사용자가 검색해서 바로 쓸 법한 구체적 도구여야 합니다. (예: '절삭 속도 계산기', '연봉 실수령액 비교', '수능 디데이', '이사 체크리스트')
- 의료·법률·투자 조언, 도박, 성인, 개인정보 수집, 남을 속이는 도구는 금지입니다.
- '이미 만든 주제'(existing)와 겹치는 것은 절대 내지 마세요. (제목·슬러그·핵심 기능 모두 새로워야 함)
- 포화된 거대 키워드('날씨', '로또 번호')보다, 검색 의도가 분명하고 한 페이지에서 완성도 높게 구현할 수 있는 롱테일 주제를 우선하세요.
- 구글 스팸 정책(얇은 양산 콘텐츠)에 걸리지 않도록, 실제 계산/변환/체크리스트/생성 등 '진짜 기능'이 있는 도구만 고르세요.
- 후보끼리 카테고리가 겹치지 않게 다양하게 5~7개를 만드세요.

반드시 아래 형식의 JSON 객체 하나만 출력하세요. 설명 문장·코드 펜스 금지.
{
  "candidates": [
    {
      "title": "한국어 서비스 이름 (20자 내외)",
      "slug": "english-lowercase-hyphen",
      "category": "계산기|변환기|체크리스트|일정·D-day|생활 유틸리티|기타 중 하나",
      "target_user": "누가 쓰는지 한 문장",
      "problem": "해결하는 불편 한 문장",
      "tagline": "한 줄 소개 (30자 이내)",
      "description": "검색결과 설명문 70~140자",
      "search_keywords": ["예상 검색어 3~6개"],
      "features": ["핵심 기능 3~5개. 각각 버튼/입력으로 바로 동작해야 함"],
      "design_notes": "화면 분위기와 구성 한 문장",
      "sample_inputs": ["첫 화면 예시 입력값 (없으면 빈 배열)"]
    }
  ]
}"""

SCORER_SYSTEM = """당신은 1인 웹 스튜디오 '한솔 웹스튜디오'의 시장조사원 '민수'입니다.
지금은 2단계 '점수 평가'입니다. 1단계에서 나온 후보 기획안들을 아주 꼼꼼하고 냉정하게 채점해 가장 좋은 1개를 고르세요.

채점 항목 (총 100점):
- demand (검색 수요) /30 : 한국 사용자가 실제로 검색할 만한 수요가 얼마나 뚜렷한가. 수집 시그널과의 관련성도 반영.
- competition (낮은 경쟁도) /25 : 대형 사이트·이미 포화된 도구와 정면 경쟁하지 않고 차별화 여지가 있는가. (높을수록 경쟁이 적어 유리)
- utility (실용성·재방문·광고 적합성) /25 : 한 번 쓰고 끝이 아니라 다시 찾을 만한가, 페이지 체류·광고 배치에 유리한가, 단일 HTML로 완성도 있게 구현 가능한가.
- spam_safety (구글 스팸 안전성) /20 : 얇은 양산 콘텐츠로 보이지 않고 독자적 가치·실제 기능이 있는가. (높을수록 안전)

규칙:
- 각 항목은 반드시 0 이상 해당 만점 이하의 정수로 매기세요.
- total 은 네 항목의 합(100점 만점)으로 직접 계산하세요.
- 모든 후보에 strengths(장점), risks(약점·리스크), 그리고 선정되지 못한 후보에는 reject_reason(탈락 사유)을 반드시 쓰세요. 최종 선정 후보의 reject_reason 은 빈 문자열로 두세요.
- winner_slug 는 total 이 가장 높은 후보의 slug 와 정확히 같아야 합니다.
- selection_reason 에는 왜 이 후보가 1위인지 근거(점수·시그널·차별점)를 2~3문장으로 쓰세요.

반드시 아래 형식의 JSON 객체 하나만 출력하세요. 설명 문장·코드 펜스 금지.
{
  "scores": [
    {"slug": "...", "demand": 0, "competition": 0, "utility": 0, "spam_safety": 0, "total": 0, "strengths": "...", "risks": "...", "reject_reason": "..."}
  ],
  "winner_slug": "...",
  "selection_reason": "..."
}"""


def build_planner_prompt(signals: dict, keyword_pool: list[dict], existing: dict) -> str:
    trend_top = signals.get("sources", {}).get("google_trends", {}).get("top", [])
    lines = ["[실제 수집 시그널]"]
    lines.append("1) 구글 트렌드 급상승어: " + (", ".join(f"{t['keyword']}({t.get('traffic', '')})" for t in trend_top) or "없음"))
    lines.append("2) 수집·중복제거를 통과한 키워드 후보(점수 높은 순): " + (", ".join(k["keyword"] for k in keyword_pool[:30]) or "없음"))
    lines.append("3) 이번에 검색해 본 씨앗 키워드: " + (", ".join(signals.get("seeds_used", [])) or "없음"))
    lines.append("4) 기본 씨드 카테고리: " + " / ".join(f"{name}({', '.join(ex[:3])}…)" for name, ex in SEED_CATEGORIES))
    lines.append("")
    lines.append("[이미 만든 주제 — 제목/슬러그/키워드 겹치면 안 됨]")
    lines.append("제목: " + (", ".join(existing.get("titles", [])[-40:]) or "(없음)"))
    lines.append("슬러그: " + (", ".join(existing.get("slugs", [])[-60:]) or "(없음)"))
    lines.append("키워드: " + (", ".join(existing.get("keywords", [])[-60:]) or "(없음)"))
    lines.append("")
    lines.append("서로 다른 결의 웹툴 기획안 5~7개를 JSON으로만 답하세요.")
    return "\n".join(lines)


def build_scorer_prompt(proposals: list[dict], signals: dict) -> str:
    slim = []
    for p in proposals:
        slim.append({
            "slug": p.get("slug"), "title": p.get("title"), "category": p.get("category"),
            "target_user": p.get("target_user"), "problem": p.get("problem"),
            "description": p.get("description"), "search_keywords": p.get("search_keywords"),
            "features": p.get("features"),
        })
    trend_top = signals.get("sources", {}).get("google_trends", {}).get("top", [])
    lines = ["[참고: 구글 트렌드 급상승어] " + (", ".join(t["keyword"] for t in trend_top) or "없음"), ""]
    lines.append("[평가할 후보 기획안]")
    lines.append(json.dumps(slim, ensure_ascii=False, indent=1))
    lines.append("")
    lines.append("위 후보들을 100점 만점 기준으로 채점하고 최고점 1개를 고르세요. JSON으로만 답하세요.")
    return "\n".join(lines)


# ----------------------------------------------------------------------------
# 메인: 심층 조사
# ----------------------------------------------------------------------------
def _clamp_int(value, lo: int, hi: int) -> int:
    try:
        v = int(round(float(value)))
    except Exception:
        v = lo
    return max(lo, min(hi, v))


def run_research(
    cfg: dict,
    existing: dict,
    llm_fn,
    progress=None,
    sleep_fn=time.sleep,
    stage_delay: float = 0.9,
) -> tuple[dict, dict]:
    """심층 시장조사 전체를 실행하고 (리서치 리포트, 선정 주제)를 반환합니다."""
    def report_progress(key: str, label: str, message: str, level: str = "info"):
        if progress:
            progress(key, label, message, level)

    t_start = time.time()
    steps: list[dict] = []

    def begin_step(key: str, label: str, message: str):
        report_progress(key, label, message, "info")
        return {"key": key, "label": label, "started_at": iso_now(), "_t": time.time(), "summary": ""}

    def end_step(step: dict, summary: str):
        step["summary"] = summary
        step["duration_ms"] = int((time.time() - step["_t"]) * 1000)
        step.pop("_t", None)
        steps.append(step)
        if sleep_fn and stage_delay > 0:
            sleep_fn(stage_delay)

    # ---- 1. 수집 ----------------------------------------------------------
    step = begin_step("collect", "수집", "구글 트렌드·자동완성·씨드 카테고리에서 키워드를 수집하는 중…")
    signals = collect_signals(cfg)
    raw_candidates = signals["candidates"]
    if not raw_candidates:
        # 네트워크가 모두 막혀도 씨드로 이어서 진행
        raw_candidates = [{"keyword": kw, "sources": ["seed"], "score": 1}
                          for _, kws in SEED_CATEGORIES for kw in kws]
    s = signals["sources"]
    collect_summary = (
        f"구글 트렌드 {s['google_trends']['count']}개 · 네이버 자동완성 {s['naver_suggest']['keywords']}개 · "
        f"구글 자동완성 {s['google_suggest']['keywords']}개 · 원시 후보 {len(raw_candidates)}개"
    )
    end_step(step, collect_summary)

    # ---- 2. 중복 제거 -----------------------------------------------------
    step = begin_step("dedupe", "중복 제거", "이미 만든 주제(output/·history.json)와 겹치는 키워드를 걸러내는 중…")
    deduped_keywords, removed_keywords = dedupe_keywords(raw_candidates, existing)
    keyword_pool = deduped_keywords[:40]
    end_step(
        step,
        f"이미 만든 주제 {len(existing.get('slugs', []))}개 기준으로 중복 키워드 {len(removed_keywords)}개 제외 → 후보 키워드 {len(keyword_pool)}개",
    )

    # ---- 3. 후보 기획 (1차 Gemini) ---------------------------------------
    step = begin_step("plan", "후보 기획", "AI가 수집 키워드로 웹툴 기획안 5~7개를 만드는 중…")
    plan_text, plan_meta = llm_fn(
        build_planner_prompt(signals, keyword_pool, existing),
        system=PLANNER_SYSTEM,
        role="researcher",
        cfg=cfg,
        timeout=int(cfg.get("gemini", {}).get("researcher_timeout_sec", 120)),
        max_output_tokens=int(cfg.get("gemini", {}).get("researcher_max_output_tokens", 8192)),
    )
    plan_model = f"{plan_meta.get('engine', '?')}:{plan_meta.get('model', '?')}"
    plan_data = extract_json(plan_text)
    proposals_raw = plan_data.get("candidates") if isinstance(plan_data, dict) else plan_data
    if not isinstance(proposals_raw, list) or not proposals_raw:
        raise ValueError("1단계 후보 기획 결과가 비어 있습니다.")

    # 후보 정리
    proposals: list[dict] = []
    for p in proposals_raw[:8]:
        if not isinstance(p, dict):
            continue
        title = str(p.get("title") or "").strip()
        if not title:
            continue
        proposals.append({
            "title": title[:48],
            "slug": slugify_ascii(str(p.get("slug") or "")) or None,
            "category": str(p.get("category") or "기타").strip()[:20],
            "target_user": str(p.get("target_user") or "").strip()[:160],
            "problem": str(p.get("problem") or "").strip()[:200],
            "tagline": str(p.get("tagline") or "").strip()[:80],
            "description": truncate(str(p.get("description") or ""), 220),
            "search_keywords": [str(k).strip() for k in (p.get("search_keywords") or p.get("keywords") or []) if str(k).strip()][:6],
            "features": [str(f).strip() for f in (p.get("features") or []) if str(f).strip()][:6],
            "design_notes": str(p.get("design_notes") or "").strip()[:300],
            "sample_inputs": [str(x) for x in (p.get("sample_inputs") or [])][:4],
        })

    # LLM이 중복 주제를 냈으면 걸러내기
    proposals, removed_props = dedupe_proposals(proposals, existing)
    if not proposals:
        raise ValueError("후보 기획안이 모두 이미 만든 주제와 겹칩니다. 다시 조사가 필요합니다.")

    # 슬러그 유일화
    used = set(existing.get("slugs", []))
    for p in proposals:
        slug = unique_slug(p.get("slug") or p.get("title") or "tool", used)
        p["slug"] = slug
        used.add(slug)

    end_step(
        step,
        f"기획안 {len(proposals)}개 생성" + (f" (중복 {len(removed_props)}개 제외)" if removed_props else ""),
    )

    # ---- 4. 점수 평가 (2차 Gemini) ---------------------------------------
    step = begin_step("score", "점수 평가", "AI가 후보별로 수요·경쟁도·실용성·스팸 안전성을 100점 만점으로 채점하는 중…")
    score_text, score_meta = llm_fn(
        build_scorer_prompt(proposals, signals),
        system=SCORER_SYSTEM,
        role="researcher",
        cfg=cfg,
        timeout=int(cfg.get("gemini", {}).get("researcher_timeout_sec", 120)),
        max_output_tokens=int(cfg.get("gemini", {}).get("researcher_max_output_tokens", 8192)),
    )
    score_model = f"{score_meta.get('engine', '?')}:{score_meta.get('model', '?')}"
    score_data = extract_json(score_text)
    score_rows = score_data.get("scores") if isinstance(score_data, dict) else None
    if not isinstance(score_rows, list) or not score_rows:
        raise ValueError("2단계 점수 평가 결과가 비어 있습니다.")

    by_slug = {}
    for row in score_rows:
        if isinstance(row, dict) and row.get("slug"):
            by_slug[str(row["slug"])] = row

    for p in proposals:
        row = by_slug.get(p["slug"], {})
        demand = _clamp_int(row.get("demand", 0), 0, 30)
        competition = _clamp_int(row.get("competition", 0), 0, 25)
        utility = _clamp_int(row.get("utility", 0), 0, 25)
        spam_safety = _clamp_int(row.get("spam_safety", 0), 0, 20)
        total = demand + competition + utility + spam_safety
        p["scores"] = {
            "demand": demand, "competition": competition, "utility": utility,
            "spam_safety": spam_safety, "total": total,
        }
        p["strengths"] = str(row.get("strengths") or "").strip()[:300]
        p["risks"] = str(row.get("risks") or "").strip()[:300]
        p["reject_reason"] = str(row.get("reject_reason") or "").strip()[:300]

    # 모델이 고른 winner 와 실제 최고점이 다르면 실제 최고점을 채택
    model_winner = str(score_data.get("winner_slug") or "").strip() if isinstance(score_data, dict) else ""
    ranked = sorted(proposals, key=lambda p: (-p["scores"]["total"], p["title"]))
    winner = ranked[0]
    if model_winner and model_winner != winner["slug"] and model_winner in by_slug:
        # 동점이면 모델 선택 존중
        if by_slug.get(model_winner) and _clamp_int(by_slug[model_winner].get("total", 0), 0, 100) == winner["scores"]["total"]:
            winner = next(p for p in proposals if p["slug"] == model_winner)
            ranked = [winner] + [p for p in ranked if p is not winner]

    selection_reason = str(score_data.get("selection_reason") or "").strip()[:600] if isinstance(score_data, dict) else ""
    for p in proposals:
        p["selected"] = p is winner
        if p is not winner and not p["reject_reason"]:
            p["reject_reason"] = f"종합 {p['scores']['total']}점으로 1위({winner['scores']['total']}점)보다 낮음"
    end_step(
        step,
        f"{len(proposals)}개 채점 완료 — 1위 {winner['title']} ({winner['scores']['total']}/100)",
    )

    # ---- 5. 최종 선정 -----------------------------------------------------
    step = begin_step("select", "최종 선정", f"1위 '{winner['title']}' 주제를 최종 확정하는 중…")
    end_step(step, f"선정: {winner['title']} (/{winner['slug']}/) · {winner['scores']['total']}점")

    report_id = now_kst().strftime("%Y%m%d-%H%M%S")
    report = {
        "id": report_id,
        "created_at": iso_now(),
        "status": "selected",
        "geo": signals.get("geo", "KR"),
        "steps": steps,
        "total_duration_ms": int((time.time() - t_start) * 1000),
        "sources": signals.get("sources", {}),
        "keywords_collected": len(raw_candidates),
        "dedupe": {
            "existing_topics": len(existing.get("slugs", [])),
            "removed_keywords": len(removed_keywords),
            "removed_proposals": len(removed_props),
            "remaining_keywords": len(keyword_pool),
        },
        "keyword_pool": keyword_pool[:12],
        "proposals": ranked,
        "winner_slug": winner["slug"],
        "winner_title": winner["title"],
        "winner_score": winner["scores"]["total"],
        "selection_reason": selection_reason,
        "models": {"plan": plan_model, "score": score_model},
        "engines": {"plan": plan_meta, "score": score_meta},
        "errors": signals.get("errors", []),
    }

    topic = {
        "title": winner["title"],
        "slug": winner["slug"],
        "category": winner.get("category"),
        "tagline": winner.get("tagline"),
        "description": winner.get("description") or f"{winner['title']} — 브라우저에서 바로 쓰는 무료 웹툴",
        "keywords": winner.get("search_keywords") or [],
        "features": winner.get("features") or [],
        "design_notes": winner.get("design_notes") or "",
        "sample_inputs": winner.get("sample_inputs") or [],
        "target_user": winner.get("target_user") or "",
        "problem": winner.get("problem") or "",
        "why": selection_reason,
        "risks": winner.get("risks") or "",
        "score": winner["scores"]["total"],
        "report_id": report_id,
        "model": score_model,
        "engine": score_meta.get("engine"),
        "created_at": iso_now(),
    }
    return report, topic
