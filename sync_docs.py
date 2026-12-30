#!/usr/bin/env python3
"""docs/ 정적 폴더를 지금 상태로 수동 동기화합니다. (python sync_docs.py)"""
from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from pipeline import config as config_mod  # noqa: E402
from pipeline import docs_sync  # noqa: E402
from pipeline.store import Store  # noqa: E402


def main() -> int:
    config_mod.ensure_config_file(ROOT)
    cfg = config_mod.load_config(ROOT)
    store = Store(ROOT, max_per_week=int(cfg.get("limits", {}).get("max_per_week", 5)))
    res = docs_sync.sync_docs(store, cfg)
    print("docs/ 동기화 완료:", res)
    return 0


if __name__ == "__main__":
    sys.exit(main())
