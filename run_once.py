#!/usr/bin/env python3
"""1회 실행 CLI 엔트리포인트 (GitHub Actions · 로컬 겸용).

예)
  python run_once.py --mode=ci        GitHub Actions 용: 조사→제작→검수→통과 시 자동 배포 → docs/ 동기화
  python run_once.py --mode=local     로컬 설정(deploy.auto_deploy)을 그대로 따라 1회 실행

종료 코드: 0 = 정상 완료(배포/결재 대기/보류 기록) · 2 = 설정·한도·실행 오류
"""
from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from pipeline import config as config_mod  # noqa: E402
from pipeline import docs_sync, llm, public_info  # noqa: E402
from pipeline.orchestrator import Orchestrator  # noqa: E402
from pipeline.store import Store, iso_now  # noqa: E402


def _write_step_summary(lines: list[str]) -> None:
    path = os.environ.get("GITHUB_STEP_SUMMARY")
    if not path:
        return
    try:
        with open(path, "a", encoding="utf-8") as f:
            f.write("\n".join(lines) + "\n")
    except Exception:
        pass


def _print_summary(result: dict, store: Store, cfg: dict) -> None:
    code = result.get("code")
    lines = ["## 🏢 AI 웹 제작 회사 — 1회 실행 결과", ""]
    lines.append(f"- 시각: {iso_now()}")
    lines.append(f"- 결과 코드: `{code}`")
    if result.get("title"):
        lines.append(f"- 주제: **{result['title']}** (`/{result.get('slug', '')}/`)")
    if result.get("attempts"):
        lines.append(f"- 제작 시도: {result['attempts']}회")
    deploy = result.get("deploy") or {}
    if deploy:
        lines.append(f"- 배포 상태: `{deploy.get('status')}` — {deploy.get('message', '')}")
        if deploy.get("site_url"):
            lines.append(f"- 사이트 주소: {deploy['site_url']}")
        if deploy.get("sitemap_url"):
            lines.append(f"- 사이트맵: {deploy['sitemap_url']}")
    if result.get("message") and not deploy:
        lines.append(f"- 메시지: {result['message']}")

    q = store.get_quota()
    lines.append("")
    lines.append(f"- 이번 주 생성 사용: **{q.get('used')}/{q.get('max_per_week')}** (남은 {q.get('remaining')}회 · {q.get('week')})")
    st = store.get_status()
    lines.append(f"- 상태 파일: `state/status.json` · 결재함 {len(st.get('pending', []))}건 · 완성 사이트 {len(st.get('published', []))}개 · 보류 {len(st.get('manual_review', []))}건")

    text = "\n".join(lines)
    print("\n" + text + "\n")
    _write_step_summary(lines)


def main() -> int:
    parser = argparse.ArgumentParser(description="AI 웹 제작 회사 — 1회 실행")
    parser.add_argument("--mode", choices=["ci", "local"], default="local", help="ci = GitHub Actions(통과 시 자동 배포 + docs 동기화)")
    parser.add_argument("--no-auto-deploy", action="store_true", help="ci 모드에서도 자동 배포를 끄고 결재 대기로만 기록")
    parser.add_argument("--no-sync-docs", action="store_true", help="docs/ 정적 폴더 동기화 생략")
    parser.add_argument("--stage-delay", type=float, default=None, help="단계 사이 딜레이(초). 기본 0.9 / ci 모드 0.3")
    args = parser.parse_args()

    config_mod.ensure_config_file(ROOT)
    cfg = config_mod.load_config(ROOT)
    store = Store(ROOT, max_per_week=int(cfg.get("limits", {}).get("max_per_week", 5)))
    ci_mode = args.mode == "ci"
    delay = args.stage_delay if args.stage_delay is not None else (0.3 if ci_mode else 0.9)
    orch = Orchestrator(store, cfg, stage_delay=delay)

    info = llm.public_llm_info(cfg)
    print("=" * 62)
    print(f"  AI 웹 제작 회사 — 1회 실행 (mode={args.mode})")
    print(f"  엔진: 조사={info['roles']['researcher']['engine_label']}({info['roles']['researcher']['model'] or '-'}) · "
          f"제작={info['roles']['builder']['engine_label']}({info['roles']['builder']['model'] or '-'})")
    print(f"  키 설정: Groq={'예' if info['keys_configured']['groq'] else '아니오'} · Gemini={'예' if info['keys_configured']['gemini'] else '아니오'}")
    print("=" * 62)

    auto_override = True if (ci_mode and not args.no_auto_deploy) else None
    result = orch.run_sync(
        trigger="ci" if ci_mode else "cli",
        auto_deploy_override=auto_override,
        ci_mode=ci_mode,
    )

    if not args.no_sync_docs:
        try:
            docs_sync.sync_docs(store, orch.cfg)
        except Exception as exc:  # noqa: BLE001
            print(f"[warn] docs/ 동기화 실패: {exc}")

    _print_summary(result, store, orch.cfg)

    if result.get("ok"):
        return 0
    return 2


if __name__ == "__main__":
    sys.exit(main())
