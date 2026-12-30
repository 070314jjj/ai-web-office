"""작은 공용 도구들."""
from __future__ import annotations

import json
import re
from datetime import datetime


def extract_json(text: str):
    """LLM 응답에서 첫 번째 JSON 객체를 꺼냅니다. (코드 펜스/잡담이 섞여도 시도)"""
    if not text:
        raise ValueError("빈 응답")
    raw = text.strip()
    # ```json ... ``` 펜스 제거
    fence = re.search(r"```(?:json)?\s*(.*?)```", raw, re.S)
    if fence:
        raw = fence.group(1).strip()
    try:
        return json.loads(raw)
    except Exception:
        pass
    start = raw.find("{")
    end = raw.rfind("}")
    if start != -1 and end > start:
        candidate = raw[start : end + 1]
        try:
            return json.loads(candidate)
        except Exception:
            # 후행 쉼표 정도는 정리해서 재시도
            cleaned = re.sub(r",\s*([}\]])", r"\1", candidate)
            return json.loads(cleaned)
    raise ValueError("응답에서 JSON 객체를 찾지 못했습니다.")


def extract_html(text: str) -> str:
    """LLM 응답에서 완성된 단일 HTML 문서를 꺼냅니다."""
    if not text:
        raise ValueError("빈 응답")
    raw = text.strip()
    fence = re.search(r"```(?:html)?\s*(.*?)```", raw, re.S | re.I)
    if fence and "<html" in fence.group(1).lower():
        raw = fence.group(1).strip()
    low = raw.lower()
    start = low.find("<!doctype html")
    if start == -1:
        start = low.find("<html")
    end = low.rfind("</html>")
    if start != -1 and end != -1 and end > start:
        raw = raw[start : end + len("</html>")]
    elif start != -1:
        raw = raw[start:]
    # 앞쪽 설명 문장이 섞여 있으면 제거
    m = re.search(r"<!doctype html|<html", raw, re.I)
    if m and m.start() > 0:
        raw = raw[m.start():]
    if "<html" not in raw.lower() or "</html>" not in raw.lower():
        raise ValueError("응답에 완전한 HTML 문서(<html>...</html>)가 없습니다.")
    return raw.strip() + "\n"


def slugify_ascii(value: str) -> str:
    value = (value or "").strip().lower()
    value = re.sub(r"[^a-z0-9-]+", "-", value)
    value = re.sub(r"-{2,}", "-", value).strip("-")
    return value[:48]


def unique_slug(base: str, existing: set[str]) -> str:
    base = slugify_ascii(base) or "tool-" + datetime.now().strftime("%Y%m%d%H%M")
    if base not in existing:
        return base
    i = 2
    while f"{base}-{i}" in existing:
        i += 1
    return f"{base}-{i}"


def truncate(text: str, n: int) -> str:
    text = (text or "").replace("\n", " ").strip()
    return text if len(text) <= n else text[: n - 1] + "…"
