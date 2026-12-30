"""배포원 서연 — output/{slug}/ 패키징 + robots.txt/sitemap.xml + GitHub Pages 푸시 + IndexNow/Search Console 안내."""
from __future__ import annotations

import json
import re
import shutil
import subprocess
import urllib.parse
import urllib.request
import xml.sax.saxutils as saxutils
from datetime import datetime
from pathlib import Path

from .store import iso_now, now_kst


def _sanitize(text: str) -> str:
    """git 오류 메시지에 remote URL 자격증명이 섞여도 *** 로 가립니다."""
    return re.sub(r"(https?://)[^/@\s]+@", r"\1***@", str(text or ""))[:400]


def _today() -> str:
    return now_kst().strftime("%Y-%m-%d")


def _public_prefix(ci_mode: bool) -> str:
    """공개 URL 앞에 붙는 경로.

    GitHub Actions(CI) 모드에서는 GitHub Pages 가 docs/ 를 루트로 서빙하므로
    완성 사이트는 docs/output/{slug}/ 에 놓입니다 → URL 앞에 'output/' 이 붙습니다.
    로컬 푸시 모드에서는 output/ 폴더 자체가 저장소 루트라 접두사가 없습니다.
    """
    return "output/" if ci_mode else ""


def _site_urls(base: str, prefix: str, slug: str) -> tuple[str, str]:
    """(사이트 주소, 사이트맵 주소) — base 가 없으면 상대 경로."""
    if base:
        return f"{base}/{prefix}{slug}/", f"{base}/{prefix}{slug}/sitemap.xml"
    return f"/{prefix}{slug}/", f"/{prefix}{slug}/sitemap.xml"


def _write_site_seo_files(dest: Path, site_url: str, sitemap_url: str) -> None:
    """사이트 폴더 안의 robots.txt 와 사이트별 sitemap.xml 을 씁니다."""
    robots = "User-agent: *\nAllow: /\n\nSitemap: " + sitemap_url + "\n"
    (dest / "robots.txt").write_text(robots, encoding="utf-8")
    sitemap = (
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        '<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">\n'
        f"  <url>\n    <loc>{saxutils.escape(site_url)}</loc>\n    <lastmod>{_today()}</lastmod>\n"
        "    <changefreq>monthly</changefreq>\n    <priority>0.8</priority>\n  </url>\n"
        "</urlset>\n"
    )
    (dest / "sitemap.xml").write_text(sitemap, encoding="utf-8")


def _write_site_files(store, entry: dict, cfg: dict, base: str, prefix: str = "") -> Path:
    slug = entry["slug"]
    title = entry.get("title") or slug
    desc = entry.get("description") or f"{title} — 브라우저에서 바로 쓰는 무료 웹툴"
    src = store.candidates_dir / slug / "index.html"
    if not src.exists():
        raise FileNotFoundError(f"검수 통과한 후보 HTML이 없습니다: {src}")
    dest = store.output_dir / slug
    dest.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(src, dest / "index.html")

    site_meta = {
        "slug": slug,
        "title": title,
        "description": desc,
        "keywords": entry.get("keywords") or (entry.get("topic") or {}).get("keywords") or [],
        "published_at": iso_now(),
        "qa": entry.get("qa") or {},
        "topic": {k: (entry.get("topic") or {}).get(k) for k in ("title", "slug", "category", "why", "score", "keywords", "features")},
    }
    (dest / "site.json").write_text(json.dumps(site_meta, ensure_ascii=False, indent=2), encoding="utf-8")

    site_url, sitemap_url = _site_urls(base, prefix, slug)
    _write_site_seo_files(dest, site_url, sitemap_url)
    return dest


def _regenerate_root_files(store, cfg: dict, base: str, prefix: str = "") -> None:
    """output/ 루트의 robots.txt · 전체 sitemap.xml 을 다시 만들고,
    이미 배포된 사이트 폴더의 robots.txt · sitemap.xml 주소도 현재 prefix 로 맞춥니다."""
    out = store.output_dir
    urls = []
    if base:
        urls.append(f"{base}/")
    for child in sorted(out.iterdir()):
        if child.is_dir() and (child / "index.html").exists():
            site_url, sitemap_url = _site_urls(base, prefix, child.name)
            urls.append(site_url)
            _write_site_seo_files(child, site_url, sitemap_url)

    root_sitemap = ['<?xml version="1.0" encoding="UTF-8"?>', '<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">']
    for u in urls:
        root_sitemap += [
            "  <url>",
            f"    <loc>{saxutils.escape(u)}</loc>",
            f"    <lastmod>{_today()}</lastmod>",
            "  </url>",
        ]
    root_sitemap.append("</urlset>\n")
    (out / "sitemap.xml").write_text("\n".join(root_sitemap), encoding="utf-8")

    lines = ["User-agent: *", "Allow: /", ""]
    if base:
        lines.append(f"Sitemap: {base}/{prefix}sitemap.xml")
    (out / "robots.txt").write_text("\n".join(lines) + "\n", encoding="utf-8")


def _git(args: list[str], cwd: Path, timeout: int = 120) -> tuple[bool, str]:
    try:
        proc = subprocess.run(
            ["git", "-C", str(cwd), *args],
            capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=timeout,
        )
        out = (proc.stdout or "") + ("\n" + proc.stderr if proc.stderr else "")
        return proc.returncode == 0, _sanitize(out.strip())
    except FileNotFoundError:
        return False, "git 명령을 찾을 수 없습니다. Git for Windows를 설치하면 GitHub 자동 푸시를 쓸 수 있어요."
    except Exception as exc:  # noqa: BLE001
        return False, _sanitize(str(exc))


def _copy_output_to_repo_dir(store, repo_dir: Path) -> None:
    """repo_dir 가 output/ 과 다른 폴더일 때, output 내용물을 복사(동기화)합니다."""
    repo_dir.mkdir(parents=True, exist_ok=True)
    for item in store.output_dir.iterdir():
        if item.name == ".git":
            continue
        target = repo_dir / item.name
        if item.is_dir():
            if target.exists():
                shutil.rmtree(target)
            shutil.copytree(item, target, ignore=shutil.ignore_patterns(".git", "*.tmp"))
        else:
            shutil.copy2(item, target)


def _git_deploy(store, cfg: dict, slug: str, title: str) -> dict:
    gh = cfg.get("deploy", {}).get("github", {}) or {}
    remote = gh.get("remote") or "origin"
    branch = gh.get("branch") or "main"
    repo_dir_cfg = (gh.get("repo_dir") or "").strip()

    if repo_dir_cfg:
        repo_dir = Path(repo_dir_cfg)
        if not repo_dir.is_absolute():
            repo_dir = (store.root / repo_dir).resolve()
        _copy_output_to_repo_dir(store, repo_dir)
        target = repo_dir
    else:
        target = store.output_dir

    steps: list[dict] = []
    ok, out = _git(["rev-parse", "--is-inside-work-tree"], target)
    if not ok or "true" not in out.lower():
        return {
            "status": "not_configured",
            "message": "GitHub 자동 푸시는 켜져 있지만 대상 폴더가 git 저장소가 아닙니다. README의 'GitHub Pages 자동 배포' 순서를 따라 저장소를 연결하세요.",
            "steps": [{"name": "git 저장소 확인", "ok": False, "detail": out[:200]}],
        }
    steps.append({"name": "git 저장소 확인", "ok": True, "detail": str(target)})

    ok, out = _git(["add", "-A"], target)
    steps.append({"name": "git add -A", "ok": ok, "detail": out[:200]})
    if not ok:
        return {"status": "push_failed", "message": "git add 실패", "steps": steps}

    ok_diff, _ = _git(["diff", "--cached", "--quiet"], target)
    committed = False
    if ok_diff:
        steps.append({"name": "git commit", "ok": True, "detail": "변경 없음 — 커밋 생략"})
    else:
        ok, out = _git(
            ["-c", "user.name=ai-office-bot", "-c", "user.email=actions@users.noreply.github.com",
             "commit", "-m", f"publish: {slug} — {title}"],
            target,
        )
        committed = ok
        steps.append({"name": "git commit", "ok": ok, "detail": out[:200]})
        if not ok:
            return {"status": "push_failed", "message": "git commit 실패", "steps": steps}

    ok, out = _git(["push", remote, branch], target, timeout=180)
    steps.append({"name": f"git push {remote} {branch}", "ok": ok, "detail": out[:200]})
    if not ok:
        return {"status": "push_failed", "message": "git push 실패 — 원격 저장소/권한을 확인하세요.", "steps": steps}
    return {
        "status": "pushed",
        "message": f"GitHub({remote}/{branch})에 커밋·푸시했습니다. GitHub Pages가 곧 반영합니다." + ("" if committed else " (변경분 없음)"),
        "steps": steps,
    }


def _indexnow(store, cfg: dict, base: str, slug: str, prefix: str = "") -> dict:
    key = (cfg.get("deploy", {}).get("indexnow_key") or "").strip()
    if not key:
        return {"status": "skipped", "message": "IndexNow 키가 설정되지 않았습니다(선택 사항)."}
    if not base:
        return {"status": "skipped", "message": "pages_base_url 이 없어 IndexNow URL을 만들 수 없습니다."}

    # IndexNow 키 확인용 파일을 사이트 루트에 둡니다(키 자체가 공개 확인 토큰).
    try:
        (store.output_dir / f"{key}.txt").write_text(key, encoding="utf-8")
    except Exception:
        pass

    host = urllib.parse.urlparse(base).netloc
    key_location = f"{base}/{prefix}{key}.txt"
    urls = [f"{base}/{prefix}{slug}/", f"{base}/{prefix}sitemap.xml"]
    body = json.dumps({"host": host, "key": key, "keyLocation": key_location, "urlList": urls}).encode("utf-8")
    req = urllib.request.Request(
        "https://api.indexnow.org/indexnow",
        data=body, method="POST",
        headers={"Content-Type": "application/json; charset=utf-8", "User-Agent": "ai-web-office/1.0"},
    )
    try:
        with urllib.request.urlopen(req, timeout=15) as resp:
            code = resp.status
        ok = code in (200, 202)
        return {"status": "submitted" if ok else "failed", "http_status": code, "message": f"IndexNow 제출 완료 (HTTP {code})" if ok else f"IndexNow 응답 HTTP {code}"}
    except Exception as exc:  # noqa: BLE001
        return {"status": "failed", "message": f"IndexNow 제출 실패: {str(exc)[:150]}"}


def publish(
    store,
    entry: dict,
    cfg: dict,
    log_fn=None,
    ci_mode: bool = False,
) -> dict:
    """검수 통과한 후보 사이트를 배포합니다. 결과(deploy 기록)를 반환합니다."""
    slug = entry["slug"]
    title = entry.get("title") or slug
    gh = cfg.get("deploy", {}).get("github", {}) or {}
    base = (gh.get("pages_base_url") or "").strip().rstrip("/")

    def log(level: str, msg: str):
        if log_fn:
            log_fn(level, msg)

    prefix = _public_prefix(ci_mode)
    _write_site_files(store, entry, cfg, base, prefix)
    _regenerate_root_files(store, cfg, base, prefix)
    log("success", f"output/{slug}/ 폴더에 완성물 저장 · robots.txt · sitemap.xml 생성")
    log("info", "전체 사이트 지도(output/sitemap.xml · output/robots.txt) 갱신")

    steps: list[dict] = [{"name": "패키징(output/{slug}/ + robots.txt + sitemap.xml)", "ok": True, "detail": f"output/{slug}/"}]

    if ci_mode:
        deploy = {
            "status": "ci_commit",
            "message": "GitHub Actions 워크플로가 output/·docs/·state/ 변경을 커밋·푸시해 GitHub Pages에 반영합니다.",
            "steps": steps,
        }
    elif gh.get("enabled"):
        res = _git_deploy(store, cfg, slug, title)
        res["steps"] = steps + (res.get("steps") or [])
        deploy = res
        log("success" if res["status"] == "pushed" else "warn", res.get("message", ""))
    else:
        deploy = {
            "status": "not_configured",
            "message": "GitHub 자동 푸시가 꺼져 있어 로컬 output/ 폴더에만 저장했습니다. (config.json deploy.github.enabled=true 로 켤 수 있어요)",
            "steps": steps,
        }
        log("info", "GitHub 자동 푸시 꺼짐 — 로컬 output/ 저장만 완료")

    indexnow = _indexnow(store, cfg, base, slug, prefix) if not ci_mode or base else {"status": "skipped", "message": "pages_base_url 미설정"}
    if indexnow.get("status") not in ("skipped", None):
        log("success" if indexnow.get("status") == "submitted" else "warn", indexnow.get("message", "IndexNow"))

    site_url = f"{base}/{prefix}{slug}/" if base else f"output/{slug}/"
    sitemap_url = f"{base}/{prefix}sitemap.xml" if base else "output/sitemap.xml"
    guidance = {
        "site_url": site_url,
        "sitemap_url": sitemap_url,
        "search_console_url": "https://search.google.com/search-console/sitemaps",
        "notes": [
            "Google Search Console > Sitemaps 에 위 sitemap URL을 제출하세요 (사이트맵 제출은 1회만 하면 됩니다).",
            "IndexNow 키를 config.json deploy.indexnow_key 에 넣으면 Bing·Naver 등에 자동 제출됩니다.",
            "색인(검색 노출)까지는 보통 며칠이 걸리고, 최종 반영은 검색엔진이 결정합니다.",
        ],
    }

    deploy.update({
        "at": iso_now(),
        "pages_base_url": base,
        "site_url": site_url,
        "sitemap_url": sitemap_url,
        "indexnow": indexnow,
        "guidance": guidance,
    })
    return deploy
