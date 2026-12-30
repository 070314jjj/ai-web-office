"""검수원 현우 — 실제 브라우저(Playwright)로 완성 사이트를 열어 검수.

검사 항목
- 정적: 단일 파일(외부 의존 없음) · doctype/lang · title · meta description · viewport · 조작 요소 · 인라인 CSS/JS · h1 · 본문
- 동적(Playwright): 콘솔 에러 0건 · JS 페이지 에러 0건 · 버튼/입력 실제 동작 · 390px/1280px 가로 스크롤 없음
- Playwright 미설치/실행 불가 시: 정적 검수만 수행(fallback)하고 리포트에 명시
"""
from __future__ import annotations

import html as html_mod
import re
from datetime import datetime, timedelta, timezone
from pathlib import Path

KST = timezone(timedelta(hours=9), "KST")


def _iso_now() -> str:
    return datetime.now(KST).isoformat(timespec="seconds")


def _attrs(tag: str) -> dict:
    out = {}
    for m in re.finditer(r'([a-zA-Z_:][-a-zA-Z0-9_:.]*)\s*=\s*("([^"]*)"|\'([^\']*)\'|([^\s>]+))', tag):
        name = m.group(1).lower()
        val = m.group(3) if m.group(3) is not None else (m.group(4) if m.group(4) is not None else m.group(5))
        out[name] = val or ""
    return out


def _strip_text(html: str) -> str:
    s = re.sub(r"<script\b.*?</script>", " ", html, flags=re.S | re.I)
    s = re.sub(r"<style\b.*?</style>", " ", s, flags=re.S | re.I)
    s = re.sub(r"<[^>]+>", " ", s)
    s = html_mod.unescape(s)
    return re.sub(r"\s+", " ", s).strip()


def static_checks(html: str, cfg: dict) -> tuple[list[dict], dict]:
    """브라우저 없이 HTML 문자열만으로 하는 검사."""
    qcfg = cfg.get("qa", {})
    min_title = int(qcfg.get("min_title_len", 8))
    max_title = int(qcfg.get("max_title_len", 70))
    min_desc = int(qcfg.get("min_desc_len", 40))
    max_desc = int(qcfg.get("max_desc_len", 170))

    checks: list[dict] = []
    metrics: dict = {}

    def add(cid: str, name: str, passed: bool, detail: str):
        checks.append({"id": cid, "name": name, "passed": bool(passed), "detail": detail})

    # 1) 단일 파일 — 외부 의존 없음
    external = []
    for m in re.finditer(r"<script\b[^>]*>", html, re.I):
        a = _attrs(m.group(0))
        if a.get("src") and re.match(r"(https?:)?//", a["src"].strip(), re.I):
            external.append("script src=" + a["src"][:60])
    for m in re.finditer(r"<link\b[^>]*>", html, re.I):
        a = _attrs(m.group(0))
        href = (a.get("href") or "").strip()
        if re.match(r"(https?:)?//", href, re.I) and ("stylesheet" in (a.get("rel") or "").lower() or "preload" in (a.get("rel") or "").lower() or "font" in (a.get("rel") or "").lower()):
            external.append("link href=" + href[:60])
        if re.match(r"(https?:)?//", href, re.I) and ("icon" in (a.get("rel") or "").lower()):
            external.append("link icon href=" + href[:60])
    for m in re.finditer(r"<img\b[^>]*>", html, re.I):
        a = _attrs(m.group(0))
        if re.match(r"(https?:)?//", (a.get("src") or "").strip(), re.I):
            external.append("img src=" + a["src"][:60])
    if re.search(r"@import\s+(url\()?['\"]?https?://", html, re.I):
        external.append("@import 외부 CSS")
    add("single_file", "단일 파일(외부 의존 없음)", len(external) == 0,
        "외부 리소스 없이 한 파일로 동작" if not external else "외부 의존 발견: " + ", ".join(external[:3]))

    # 2) doctype + lang
    has_doctype = bool(re.search(r"<!doctype\s+html", html, re.I))
    html_tag = re.search(r"<html\b[^>]*>", html, re.I)
    lang = (_attrs(html_tag.group(0)).get("lang", "") if html_tag else "").lower()
    add("lang_doctype", "DOCTYPE + 한국어 lang", has_doctype and lang.startswith("ko"),
        f"doctype={'OK' if has_doctype else '없음'}, lang='{lang or '없음'}'")

    # 3) title
    tm = re.search(r"<title[^>]*>(.*?)</title>", html, re.S | re.I)
    title = html_mod.unescape(re.sub(r"<[^>]+>", "", tm.group(1))).strip() if tm else ""
    metrics["title"] = title
    metrics["title_len"] = len(title)
    title_ok = min_title <= len(title) <= max_title
    add("title", "title 태그", title_ok,
        f"'{title}' ({len(title)}자, 기준 {min_title}~{max_title}자)" if title else "title 태그가 없습니다")

    # 4) meta description
    desc = ""
    for m in re.finditer(r"<meta\b[^>]*>", html, re.I):
        a = _attrs(m.group(0))
        if (a.get("name") or "").lower() == "description":
            desc = a.get("content", "").strip()
            break
    metrics["description_len"] = len(desc)
    desc_ok = min_desc <= len(desc) <= max_desc
    add("meta_description", "meta description", desc_ok,
        f"{len(desc)}자 (기준 {min_desc}~{max_desc}자)" + ("" if desc else " — 설명 메타 태그가 없습니다"))

    # 5) viewport
    viewport = ""
    for m in re.finditer(r"<meta\b[^>]*>", html, re.I):
        a = _attrs(m.group(0))
        if (a.get("name") or "").lower() == "viewport":
            viewport = a.get("content", "")
            break
    vp_ok = "width=device-width" in viewport.replace(" ", "")
    add("viewport", "모바일 viewport 메타", vp_ok, viewport or "viewport 메타 태그가 없습니다")

    # 6) 조작 요소
    buttons = len(re.findall(r"<button\b", html, re.I))
    inputs = 0
    for m in re.finditer(r"<input\b[^>]*>", html, re.I):
        a = _attrs(m.group(0))
        if (a.get("type") or "text").lower() != "hidden":
            inputs += 1
    selects = len(re.findall(r"<select\b", html, re.I))
    textareas = len(re.findall(r"<textarea\b", html, re.I))
    metrics["buttons"] = buttons
    metrics["inputs"] = inputs + selects + textareas
    add("controls", "조작 요소(버튼/입력) 존재", (buttons + inputs + selects + textareas) >= 1,
        f"버튼 {buttons}개 · 입력 {inputs + selects + textareas}개")

    # 7) 인라인 CSS/JS
    has_style = bool(re.search(r"<style\b", html, re.I))
    has_script = bool(re.search(r"<script\b", html, re.I))
    add("inline_assets", "인라인 CSS/JS 포함", has_style and has_script,
        f"<style> {'OK' if has_style else '없음'} · <script> {'OK' if has_script else '없음'}")

    # 8) h1
    h1m = re.search(r"<h1\b[^>]*>(.*?)</h1>", html, re.S | re.I)
    h1 = html_mod.unescape(re.sub(r"<[^>]+>", "", h1m.group(1))).strip() if h1m else ""
    add("h1", "h1 제목 표시", bool(h1), f"'{h1[:40]}'" if h1 else "h1 태그가 없습니다")

    # 9) 본문 내용
    text = _strip_text(html)
    metrics["text_len"] = len(text)
    add("content", "본문 내용 충분", len(text) >= 120, f"본문 글자 {len(text)}자 (기준 120자 이상)")

    return checks, metrics


def _hash_body(page) -> str:
    return page.evaluate(
        """() => {
            const s = document.body ? document.body.innerHTML : '';
            let h = 0;
            for (let i = 0; i < s.length; i++) { h = (h * 31 + s.charCodeAt(i)) >>> 0; }
            return s.length + ':' + h;
        }"""
    )


def _layout_probe(page) -> dict:
    return page.evaluate(
        """() => {
            const vw = window.innerWidth;
            const sw = Math.max(document.documentElement.scrollWidth || 0, document.body ? document.body.scrollWidth : 0);
            const offenders = [];
            const els = document.querySelectorAll('body *');
            for (const el of els) {
                const r = el.getBoundingClientRect();
                if (r.width > 0 && r.height > 0 && r.right > vw + 1.5) {
                    const cls = (typeof el.className === 'string' ? el.className : '').trim().split(/\\s+/)[0] || '';
                    offenders.push(el.tagName.toLowerCase() + (el.id ? '#' + el.id : '') + (cls ? '.' + cls : '') + ' (right=' + Math.round(r.right) + ')');
                    if (offenders.length >= 6) break;
                }
            }
            return {vw, sw, offenders};
        }"""
    )


def _runtime_checks(html_path: Path, cfg: dict, static_ck: list[dict], metrics: dict) -> tuple[list[dict], dict, list[str], list[str], str | None]:
    """Playwright 로 실제 브라우저 검수. 실패 시 (…, fallback_reason) 반환."""
    try:
        from playwright.sync_api import sync_playwright
    except Exception as exc:  # noqa: BLE001
        return [], {}, [], [], f"Playwright 미설치: {exc}"

    qcfg = cfg.get("qa", {})
    mobile_w = int(qcfg.get("mobile_width", 390))
    mobile_h = int(qcfg.get("mobile_height", 844))
    desktop_w = int(qcfg.get("desktop_width", 1280))
    desktop_h = int(qcfg.get("desktop_height", 800))
    max_buttons = int(qcfg.get("max_buttons_to_test", 5))

    console_errors: list[str] = []
    page_errors: list[str] = []
    runtime_ck: list[dict] = []
    rt_metrics: dict = {}

    def add(cid: str, name: str, passed: bool, detail: str):
        runtime_ck.append({"id": cid, "name": name, "passed": bool(passed), "detail": detail})

    url = html_path.resolve().as_uri()
    try:
        with sync_playwright() as p:
            try:
                browser = p.chromium.launch(headless=True)
            except Exception:
                browser = p.chromium.launch(headless=True, args=["--no-sandbox"])
            try:
                ctx = browser.new_context(viewport={"width": desktop_w, "height": desktop_h}, locale="ko-KR")
                page = ctx.new_page()
                page.set_default_timeout(3000)

                def on_console(msg):
                    if msg.type == "error":
                        text = msg.text
                        if "favicon" in text.lower():
                            return
                        console_errors.append(text[:300])

                page.on("console", on_console)
                page.on("pageerror", lambda err: page_errors.append(str(err)[:300]))
                page.on("dialog", lambda d: d.dismiss())
                page.goto(url, wait_until="load", timeout=15000)
                page.wait_for_timeout(350)

                # 데스크톱 레이아웃
                desk = _layout_probe(page)
                rt_metrics["desktop"] = desk

                # ---- 인터랙션: 버튼 클릭 / 입력 후 화면(DOM) 변화 확인 ----
                btn_sel = 'button, input[type="button"], input[type="submit"], input[type="reset"], [role="button"]'
                tested = 0
                changed = 0
                click_errors: list[str] = []
                try:
                    total_btns = page.locator(btn_sel).count()
                except Exception:
                    total_btns = 0

                # 먼저 첫 입력칸에 예시 값을 넣어 본다 (계산기류가 기본값으로 동작하도록)
                try:
                    text_input = page.locator('input[type="text"], input[type="number"], input[type="search"], input:not([type]), textarea').first
                    if text_input.count() > 0 and text_input.is_visible():
                        text_input.fill("42", timeout=1200)
                except Exception:
                    pass

                for i in range(min(total_btns, max_buttons)):
                    loc = page.locator(btn_sel).nth(i)
                    try:
                        if not loc.is_visible() or not loc.is_enabled():
                            continue
                    except Exception:
                        continue
                    tested += 1
                    before = _hash_body(page)
                    try:
                        loc.click(timeout=1500)
                    except Exception as exc:  # noqa: BLE001
                        click_errors.append(f"{i}번 버튼 클릭 실패: {str(exc)[:100]}")
                        continue
                    page.wait_for_timeout(160)
                    after = _hash_body(page)
                    if after != before:
                        changed += 1

                # 버튼으로 변화가 없으면 Enter 키로도 시도
                if changed == 0:
                    try:
                        text_input = page.locator('input[type="text"], input[type="number"], input[type="search"], input:not([type]), textarea').first
                        if text_input.count() > 0 and text_input.is_visible():
                            before = _hash_body(page)
                            text_input.press("Enter")
                            page.wait_for_timeout(160)
                            if _hash_body(page) != before:
                                changed += 1
                    except Exception:
                        pass

                rt_metrics["buttons_found"] = total_btns
                rt_metrics["buttons_tested"] = tested
                rt_metrics["buttons_changed"] = changed
                rt_metrics["click_errors"] = click_errors[:3]

                rt_metrics["_console_errors_at_end"] = len(console_errors)
                rt_metrics["_page_errors_at_end"] = len(page_errors)

                # ---- 모바일 뷰포트 ----
                page.set_viewport_size({"width": mobile_w, "height": mobile_h})
                page.wait_for_timeout(250)
                mob = _layout_probe(page)
                rt_metrics["mobile"] = mob
                rt_metrics["mobile_viewport"] = f"{mobile_w}x{mobile_h}"

                page.close()
                ctx.close()
            finally:
                browser.close()
    except Exception as exc:  # noqa: BLE001
        return [], {}, console_errors, page_errors, f"브라우저 실행 실패: {str(exc)[:200]}"

    # ---- 평가 ----
    add("console_errors", "콘솔 에러 0건", len(console_errors) == 0,
        "콘솔 에러 없음" if not console_errors else f"콘솔 에러 {len(console_errors)}건: " + console_errors[0][:120])
    add("page_errors", "JS 예외 0건", len(page_errors) == 0,
        "JS 예외 없음" if not page_errors else f"JS 예외 {len(page_errors)}건: " + page_errors[0][:120])

    if tested == 0:
        add("interaction", "버튼/입력 실제 동작", False, "화면에서 누를 수 있는 버튼을 찾지 못했습니다.")
    else:
        add("interaction", "버튼/입력 실제 동작", changed >= 1,
            f"버튼 {tested}개 테스트 → {changed}개에서 화면 변화 확인" if changed >= 1
            else f"버튼 {tested}개를 눌렀지만 화면(DOM)이 하나도 바뀌지 않았습니다. 실제 동작하는 버튼이 필요합니다.")

    mod = rt_metrics.get("mobile") or {}
    desk_ok = (rt_metrics.get("desktop") or {}).get("sw", 0) <= (rt_metrics.get("desktop") or {}).get("vw", desktop_w) + 1
    mob_ok = mod.get("sw", 0) <= mod.get("vw", mobile_w) + 1
    if desk_ok and mob_ok:
        add("responsive_layout", "가로 스크롤 없음 (데스크톱·모바일)", True,
            f"데스크톱 {desktop_w}px · 모바일 {mobile_w}px 모두 화면 폭 안에 들어옴")
    else:
        parts = []
        if not mob_ok:
            parts.append(f"모바일 {mobile_w}px에서 내용 폭 {mod.get('sw')}px > 화면 {mod.get('vw')}px (가로 스크롤 발생)")
        if not desk_ok:
            d = rt_metrics.get("desktop") or {}
            parts.append(f"데스크톱 {desktop_w}px에서 내용 폭 {d.get('sw')}px 초과")
        add("responsive_layout", "가로 스크롤 없음 (데스크톱·모바일)", False, "; ".join(parts))

    off = (mod.get("offenders") or [])[:5]
    rt_metrics["overflow_offenders"] = off

    merged_metrics = {**metrics, **{k: v for k, v in rt_metrics.items() if not k.startswith("_")}}
    return runtime_ck, merged_metrics, console_errors, page_errors, None


def run_qa(html_path: str | Path, cfg: dict, use_playwright: bool = True) -> dict:
    """HTML 파일 하나를 검수해 리포트(dict)를 반환합니다."""
    path = Path(html_path)
    try:
        html = path.read_text(encoding="utf-8", errors="replace")
    except Exception as exc:  # noqa: BLE001
        return {
            "passed": False, "score": 0, "mode": "static", "checks": [],
            "failed": [{"id": "read", "name": "HTML 읽기", "detail": str(exc)}],
            "console_errors": [], "page_errors": [], "metrics": {}, "tested_at": _iso_now(),
        }

    static_ck, metrics = static_checks(html, cfg)
    checks = list(static_ck)
    console_errors: list[str] = []
    page_errors: list[str] = []
    mode = "static"
    note = ""

    if use_playwright:
        rt_ck, rt_metrics, console_errors, page_errors, fallback = _runtime_checks(path, cfg, static_ck, metrics)
        if fallback:
            note = f"Playwright 실행 불가로 정적 검수만 수행했습니다 ({fallback})"
        else:
            mode = "playwright"
            checks.extend(rt_ck)
            metrics = rt_metrics
    else:
        note = "정적 검수 모드로 실행했습니다 (Playwright 사용 안 함)."

    failed = [{"id": c["id"], "name": c["name"], "detail": c["detail"]} for c in checks if not c["passed"]]
    passed_count = sum(1 for c in checks if c["passed"])
    score = int(round(100 * passed_count / len(checks))) if checks else 0
    passed = len(failed) == 0 and len(checks) > 0
    # 메트릭에서 내부 키 제거
    metrics = {k: v for k, v in (metrics or {}).items() if not k.startswith("_")}

    report = {
        "passed": passed,
        "score": score,
        "mode": mode,
        "checks": checks,
        "failed": failed,
        "console_errors": console_errors[:8],
        "page_errors": page_errors[:8],
        "metrics": metrics,
        "tested_at": _iso_now(),
    }
    if note:
        report["note"] = note
    return report
