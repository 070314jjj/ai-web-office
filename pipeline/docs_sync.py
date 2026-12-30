"""GitHub Pages 정적 배포용 docs/ 폴더 동기화.

docs/ 구성 (서버 없이 그대로 동작하는 정적 사이트):
  docs/index.html, styles.css, app.js   ← web/ 복사
  docs/state/*.json                     ← status, logs, quota, schedule, history, research_latest, public_config
  docs/output/...                       ← 배포된 output/ 복사
  docs/preview/{slug}/index.html        ← 결재 대기 중인 후보 미리보기
  docs/.nojekyll
"""
from __future__ import annotations

import json
import shutil
from pathlib import Path

from .public_info import build_public_config, build_quota_info, build_schedule_info
from .store import iso_now


def _copy_web(store, docs: Path) -> None:
    web = store.web_dir
    if not web.exists():
        return
    for item in web.iterdir():
        if item.is_file():
            shutil.copy2(item, docs / item.name)


def _copy_state(store, cfg: dict, docs: Path) -> None:
    st_dir = docs / "state"
    st_dir.mkdir(parents=True, exist_ok=True)
    # 상태 파일들
    for name in ("status.json", "logs.json", "quota.json", "schedule.json", "history.json", "research_latest.json"):
        src = store.state_dir / name
        if src.exists():
            shutil.copy2(src, st_dir / name)
    # 정적 모드에서 쓰는 공개 설정/스케줄/쿼터 스냅샷 (비밀값 없음)
    public = {
        "config": build_public_config(store, cfg),
        "schedule": build_schedule_info(store, cfg),
        "quota": build_quota_info(store),
        "synced_at": iso_now(),
    }
    (st_dir / "public_config.json").write_text(json.dumps(public, ensure_ascii=False, indent=2), encoding="utf-8")


def _copy_output(store, docs: Path) -> None:
    src = store.output_dir
    dest = docs / "output"
    if dest.exists():
        shutil.rmtree(dest)
    dest.mkdir(parents=True, exist_ok=True)
    if src.exists():
        for item in src.iterdir():
            if item.name == ".git" or item.name.endswith(".tmp"):
                continue
            target = dest / item.name
            if item.is_dir():
                shutil.copytree(item, target, ignore=shutil.ignore_patterns(".git", "*.tmp"))
            else:
                shutil.copy2(item, target)


def _copy_preview(store, docs: Path) -> None:
    src = store.candidates_dir
    dest = docs / "preview"
    if dest.exists():
        shutil.rmtree(dest)
    dest.mkdir(parents=True, exist_ok=True)
    if not src.exists():
        return
    for child in src.iterdir():
        if not child.is_dir():
            continue
        index = child / "index.html"
        if index.exists():
            target = dest / child.name
            target.mkdir(parents=True, exist_ok=True)
            shutil.copy2(index, target / "index.html")
            report = child / "qa_report.json"
            if report.exists():
                shutil.copy2(report, target / "qa_report.json")


def sync_docs(store, cfg: dict) -> dict:
    """docs/ 폴더를 최신 상태로 동기화하고 요약을 반환합니다."""
    docs = store.docs_dir
    docs.mkdir(parents=True, exist_ok=True)
    _copy_web(store, docs)
    _copy_state(store, cfg, docs)
    _copy_output(store, docs)
    _copy_preview(store, docs)
    (docs / ".nojekyll").write_text("", encoding="utf-8")
    return {
        "synced_at": iso_now(),
        "docs_dir": str(docs),
        "html": (docs / "index.html").exists(),
        "output_sites": [d.name for d in (docs / "output").iterdir() if d.is_dir()] if (docs / "output").exists() else [],
    }
