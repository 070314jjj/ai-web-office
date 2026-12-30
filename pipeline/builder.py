"""제작자 지윤 — Gemini로 단일 HTML/CSS/JS 반응형 웹툴 생성 (+ QA 피드백 반영 재제작)."""
from __future__ import annotations

import json

from .util import extract_html


class BuildError(Exception):
    """HTML 생성 실패(응답 형식 오류 등)."""


BUILDER_SYSTEM = """당신은 1인 웹 스튜디오 '한솔 웹스튜디오'의 제작자 '지윤'입니다.
당신의 일은 주어진 주제로 '실제로 작동하는' 한국어 단일 HTML 웹툴을 완성하는 것입니다.

[출력 형식 — 반드시 지킬 것]
- 오직 완전한 HTML 문서 하나만 출력하세요. <!DOCTYPE html> 로 시작해 </html> 로 끝납니다.
- 설명 문장·코드 펜스(```)·머리말을 절대 붙이지 마세요.

[기술 규칙 — 하나라도 어기면 검수에서 불합격]
1. 단일 파일: 모든 CSS는 <style> 안에, 모든 JS는 <script> 안에 넣으세요. 외부 CDN·외부 스크립트·외부 스타일시트·외부 이미지·외부 폰트를 쓰지 마세요. (오프라인에서도 그대로 동작해야 함)
2. <html lang="ko">, <meta charset="utf-8">, <meta name="viewport" content="width=device-width, initial-scale=1"> 필수.
3. <title>은 10~55자 한국어로 서비스 이름 + 핵심 기능이 드러나게. (70자 절대 초과 금지)
4. <meta name="description" content="..."> 은 60~150자 한국어 설명. <meta property="og:title">, <meta property="og:description">, <meta name="theme-color"> 도 넣으세요.
5. 실제 작동: 핵심 기능이 모두 자바스크립트로 실제 계산·변환·생성되어야 합니다. '준비 중' 같은 가짜 버튼 금지.
6. 상호작용 검수 통과: 화면에 <button> 또는 <input>/<select> 같은 조작 요소가 있어야 하고, 버튼을 누르면 결과 영역의 DOM(글자·요소)이 실제로 바뀌어야 합니다. 핵심 동작에 alert()/prompt()/confirm() 을 쓰지 말고, 결과는 페이지 안 결과 카드에 표시하세요.
7. 콘솔 에러 0건: JS는 <script> 맨 끝에서 DOMContentLoaded 또는 defer 없이(document 끝에 위치) 안전하게 초기화하세요. null 참조·정의되지 않은 함수·문법 오류 금지. console.log 는 남기지 마세요. eval 금지.
8. 모바일 우선 반응형: *{box-sizing:border-box} 포함, body/컨테이너 max-width:100%, 고정 px 너비 금지(최대 100%). 360px 폭에서도 가로 스크롤이 생기면 안 됩니다(overflow-x 금지). 입력창·버튼은 모바일에서 넓게(flex-wrap).
9. 접근성: <label for>, 버튼 type, 결과 영역 aria-live="polite", 글자 대비 충분히.
10. 디자인: 밝고 깔끔한 카드형 UI. 배경은 부드러운 크림/파스텔 톤, 포인트 색 1~2개, 둥근 모서리(14~20px), 여유 있는 여백, 시스템 폰트 스택('Pretendard','Apple SD Gothic Neo','Malgun Gothic',sans-serif). 이모지 아이콘 활용. 첫 화면에 예시 값이 미리 채워져 있어 바로 '계산/변환' 버튼을 누르면 결과가 나오도록 하세요. 필요하면 첫 로드에서도 결과를 한 번 계산해 보여 주세요.
11. 페이지 구성: 헤더(제목+한 줄 설명) → 도구 카드(입력/버튼) → 결과 카드 → 사용 방법/설명(2~3줄) → 푸터. 페이지 본문 글자 300자 이상.
12. 길이는 대략 250~550줄 HTML로 충분합니다. 과도하게 거대하게 만들지 마세요.
13. 보안·정책: 의료·법률·투자 조언, 도박, 성인, 개인정보 수집, 외부 전송(fetch/XHR) 금지."""


def format_feedback(feedback: dict | None) -> str:
    """QA 불합격 리포트를 제작자에게 전달할 문장으로 바꿉니다."""
    if not feedback:
        return ""
    lines = ["[이전 검수 불합격 사유 — 이번 응답에서 반드시 전부 고칠 것]"]
    for item in feedback.get("failed", []) or []:
        lines.append(f"- {item.get('name', item.get('id'))}: {item.get('detail', '')}")
    ce = feedback.get("console_errors") or []
    if ce:
        lines.append("- 콘솔 에러 원문: " + " | ".join(str(x)[:200] for x in ce[:5]))
    pe = feedback.get("page_errors") or []
    if pe:
        lines.append("- 페이지 에러 원문: " + " | ".join(str(x)[:200] for x in pe[:5]))
    metrics = feedback.get("metrics") or {}
    if metrics.get("overflow_offenders"):
        lines.append("- 390px 화면에서 넘친 요소: " + ", ".join(str(x) for x in metrics["overflow_offenders"][:5]))
    lines.append("위 문제를 모두 해결한, 완전한 새 HTML 문서를 처음부터 끝까지 다시 출력하세요.")
    return "\n".join(lines)


def build_site(
    topic: dict,
    cfg: dict,
    llm_fn,
    feedback: dict | None = None,
    attempt: int = 1,
) -> tuple[str, dict]:
    """주제로 단일 HTML 문서를 생성합니다. (html, {"engine", "model"} 메타) 반환."""
    attempts = int(cfg.get("limits", {}).get("max_retries", 3)) + 1
    prompt_parts = [
        "[만들 주제]",
        json.dumps(
            {
                "title": topic.get("title"),
                "slug": topic.get("slug"),
                "category": topic.get("category"),
                "tagline": topic.get("tagline"),
                "description": topic.get("description"),
                "keywords": topic.get("keywords"),
                "features": topic.get("features"),
                "design_notes": topic.get("design_notes"),
                "target_user": topic.get("target_user"),
                "problem": topic.get("problem"),
                "sample_inputs": topic.get("sample_inputs"),
            },
            ensure_ascii=False,
            indent=1,
        ),
        "",
        f"시도 {attempt}/{attempts}입니다. 위 주제의 모든 핵심 기능이 실제로 동작하는 단일 HTML 문서 하나를 출력하세요.",
    ]
    fb = format_feedback(feedback)
    if fb:
        prompt_parts += ["", fb]

    prompt = "\n".join(prompt_parts)
    gem = cfg.get("gemini", {})
    text, meta = llm_fn(
        prompt,
        system=BUILDER_SYSTEM,
        role="builder",
        cfg=cfg,
        timeout=int(gem.get("builder_timeout_sec", 240)),
        max_output_tokens=int(gem.get("builder_max_output_tokens", 32768)),
    )
    try:
        html = extract_html(text)
    except Exception as exc:  # noqa: BLE001
        raise BuildError(f"완전한 HTML 문서를 받지 못했습니다: {exc}") from exc
    if len(html) < 400:
        raise BuildError("생성된 HTML이 너무 짧습니다(400자 미만).")
    return html, meta
