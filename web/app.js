/* ==========================================================================
   한솔 웹스튜디오 — 사장실 대시보드 (app.js)
   - 로컬 서버 모드: /api/status 를 1.5초 폴링
   - GitHub Pages 정적 모드: API 실패 시 ./state/*.json 을 상대 경로로 읽음
   - 탑다운 미니 사무실: Canvas + 머리 위 HTML 펫말(배지)
   ========================================================================== */
(function () {
  "use strict";

  // ------------------------------------------------------------------ utils
  const $ = (sel, root) => (root || document).querySelector(sel);
  const $$ = (sel, root) => Array.from((root || document).querySelectorAll(sel));
  const esc = (v) =>
    String(v == null ? "" : v)
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;")
      .replace(/'/g, "&#39;");

  function toDate(iso) {
    if (!iso) return null;
    const d = new Date(iso);
    return isNaN(d.getTime()) ? null : d;
  }
  function fmtTime(iso) {
    const d = toDate(iso);
    if (!d) return "--:--:--";
    return d.toLocaleTimeString("ko-KR", { timeZone: "Asia/Seoul", hour12: false, hour: "2-digit", minute: "2-digit", second: "2-digit" });
  }
  function fmtDateTime(iso) {
    const d = toDate(iso);
    if (!d) return "-";
    try {
      return d.toLocaleString("ko-KR", { timeZone: "Asia/Seoul", month: "numeric", day: "numeric", weekday: "short", hour: "2-digit", minute: "2-digit", hour12: false });
    } catch (e) {
      return d.toLocaleString();
    }
  }
  function fmtDur(ms) {
    if (ms == null) return "-";
    const s = Math.max(0, Math.round(ms / 100) / 10);
    return s >= 60 ? `${Math.floor(s / 60)}분 ${Math.round(s % 60)}초` : `${s}초`;
  }

  // ------------------------------------------------------------------ state
  const DATA = {
    mode: "loading", // loading | server | static | offline
    status: null,
    logs: [],
    config: null,
    quota: null,
    schedule: null,
    lastOk: 0,
    lastError: null,
    openDetails: new Set(),
  };

  const EMP_ORDER = ["researcher", "builder", "qa", "publisher"];
  const EMP_META = {
    researcher: { name: "민수", role: "시장조사원", emoji: "🔎", color: "#6fbf9a", soft: "#e2f4ec", roleId: "researcher" },
    builder: { name: "지윤", role: "제작자", emoji: "💻", color: "#f09483", soft: "#fbe4de", roleId: "builder" },
    qa: { name: "현우", role: "검수원", emoji: "🔬", color: "#6f9fd8", soft: "#e2ecfa", roleId: "qa" },
    publisher: { name: "서연", role: "배포·SEO", emoji: "🚀", color: "#e9b04b", soft: "#fbf0d9", roleId: "publisher" },
  };
  const STATUS_LABEL = {
    idle: "휴식 중",
    working: "작업 중",
    fixing: "수정 중",
    waiting_approval: "결재 대기",
    done: "완료",
    error: "오류",
  };
  const WHO_LABEL = { researcher: "민수", builder: "지윤", qa: "현우", publisher: "서연", system: "시스템", boss: "사장님" };

  // ------------------------------------------------------------------ fetch
  async function fetchJSON(url, timeoutMs) {
    const ctrl = new AbortController();
    const timer = setTimeout(() => ctrl.abort(), timeoutMs || 3500);
    try {
      const res = await fetch(url, { cache: "no-store", signal: ctrl.signal });
      if (!res.ok) return null;
      const text = await res.text();
      try {
        return JSON.parse(text);
      } catch (e) {
        return null;
      }
    } catch (e) {
      return null;
    } finally {
      clearTimeout(timer);
    }
  }

  const IS_PAGES_HOST = /\.github\.io$/i.test(location.hostname || "");

  async function loadData() {
    if (loadData._busy) return;
    loadData._busy = true;
    const t = Date.now();
    try {
      // 1) 로컬 서버 모드 (GitHub Pages 도메인에서는 건너뛰고 정적 파일을 바로 읽음)
      if (!IS_PAGES_HOST && !loadData._noApi) {
        const api = await fetchJSON(`api/status?t=${t}`, 2600);
        if (api && api.ok && api.status) {
          DATA.mode = "server";
          DATA.status = api.status;
          DATA.logs = Array.isArray(api.logs) ? api.logs : [];
          DATA.config = api.config || null;
          DATA.quota = api.quota || null;
          DATA.schedule = api.schedule || null;
          DATA.lastOk = Date.now();
          DATA.lastError = null;
          afterData();
          return;
        }
        loadData._noApi = true; // API 없음 → 이후엔 정적 모드만 사용
      }
      // 2) GitHub Pages 정적 모드 (상대 경로)
      const [st, logs, quota, pub] = await Promise.all([
        fetchJSON(`state/status.json?t=${t}`, 4000),
        fetchJSON(`state/logs.json?t=${t}`, 4000),
        fetchJSON(`state/quota.json?t=${t}`, 4000),
        fetchJSON(`state/public_config.json?t=${t}`, 4000),
      ]);
      if (st && typeof st === "object" && st.run) {
        DATA.mode = "static";
        DATA.status = st;
        DATA.logs = Array.isArray(logs) ? logs : [];
        DATA.config = (pub && pub.config) || null;
        DATA.schedule = (pub && pub.schedule) || null;
        if (pub && pub.quota) {
          DATA.quota = pub.quota;
        } else if (quota) {
          DATA.quota = { week: quota.week, used: quota.used, max: quota.max_per_week || 5, remaining: quota.remaining, resets_at: quota.resets_at };
        }
        DATA.lastOk = Date.now();
        DATA.lastError = null;
        afterData();
        return;
      }
      throw new Error("상태 파일을 읽지 못했습니다");
    } catch (e) {
      DATA.lastError = String(e && e.message ? e.message : e);
      if (!DATA.status) DATA.mode = "offline";
      renderHeader();
      renderErrorBanner();
    } finally {
      loadData._busy = false;
    }
  }

  function afterData() {
    if (window.OFFICE && window.OFFICE.syncFromData) window.OFFICE.syncFromData(DATA);
    renderAll();
  }

  // ======================================================================
  //  RENDER — 상단/배너/사원/컨트롤/결재함/완성/보류/연구/로그
  // ======================================================================
  function renderAll() {
    renderHeader();
    renderErrorBanner();
    renderOfficeHead();
    renderEmployees();
    renderControls();
    renderPending();
    renderPublished();
    renderManualReview();
    renderResearch();
    renderLogs();
  }

  function renderHeader() {
    const modePill = $("#mode-pill");
    const keyPill = $("#key-pill");
    const footer = $("#footer-mode");
    if (DATA.mode === "server") {
      modePill.className = "pill pill-mode mode-server";
      modePill.textContent = "🟢 로컬 서버 연결됨";
      footer.textContent = "로컬 서버 모드 · 1.5초마다 state/status.json 실시간 반영";
    } else if (DATA.mode === "static") {
      modePill.className = "pill pill-mode mode-static";
      modePill.textContent = "☁️ GitHub Pages 모드";
      footer.textContent = "GitHub Pages 정적 모드 · GitHub Actions가 state/·output/·docs/를 갱신";
    } else if (DATA.mode === "offline") {
      modePill.className = "pill pill-mode mode-offline";
      modePill.textContent = "🔴 연결 끊김";
      footer.textContent = "상태를 불러오지 못했습니다";
    } else {
      modePill.className = "pill pill-mode";
      modePill.textContent = "연결 중…";
    }

    const cfg = DATA.config;
    if (cfg) {
      if (cfg.api_key_configured) {
        keyPill.className = "pill pill-key ok";
        keyPill.textContent = "🔑 무료 API 준비됨";
        keyPill.title = "Groq + Gemini 중 설정된 키로 자동 동작";
      } else {
        keyPill.className = "pill pill-key missing";
        keyPill.textContent = "⚠ API 키 미설정";
        keyPill.title = "GEMINI_API_KEY / GROQ_API_KEY 를 .env 또는 GitHub Secrets 에 넣어 주세요";
      }
    } else {
      keyPill.className = "pill pill-key";
      keyPill.textContent = "API 키 확인 중…";
    }
  }

  function renderErrorBanner() {
    const el = $("#error-banner");
    const cfg = DATA.config;
    const st = DATA.status;
    const err = st && st.run && st.run.error;
    let html = "";
    let soft = false;

    if (DATA.mode === "offline" && !st) {
      html = `<b>⚠ 상태를 불러오지 못했어요</b>로컬 서버가 꺼져 있거나, 정적 파일(state/status.json)이 아직 없습니다. <span class="banner-hint">👉 로컬: <code>start.bat</code> 실행 · GitHub Pages: Actions 실행 후 새로고침</span>`;
    } else if (err) {
      const titleMap = {
        config: "⚠ API 키가 필요해요 (실제 호출 없이 시뮬레이션하지 않습니다)",
        quota: "⛔ 이번 주 생성 한도를 다 썼어요",
        researcher: "⚠ 시장조사 중 오류가 발생했어요",
        builder: "⚠ 제작 중 오류가 발생했어요",
        qa: "⚠ 검수 후 보류되었거나 오류가 발생했어요",
        publishing: "⚠ 배포 중 오류가 발생했어요",
      };
      html = `<b>${esc(titleMap[err.stage] || "⚠ 작업이 중단되었어요")}</b>${esc(err.message || "")}`;
      if (err.hint) html += `<span class="banner-hint">👉 다음 단계: ${esc(err.hint)}</span>`;
      if (err.code === "no_api_key") {
        html += `<span class="banner-hint">${DATA.mode === "static"
          ? "GitHub 저장소 Settings → Secrets and variables → Actions 에 <code>GEMINI_API_KEY</code> · <code>GROQ_API_KEY</code> 를 넣어 주세요."
          : "ai-web-office 폴더의 <code>.env</code> 파일에 <code>GEMINI_API_KEY=...</code> · <code>GROQ_API_KEY=...</code> 중 하나 이상을 넣고 서버를 다시 켜세요."
        }</span>`;
      }
    } else if (cfg && !cfg.api_key_configured) {
      soft = true;
      html = `<b>🔑 아직 무료 API 키가 없어요</b>직원들이 실제로 일하려면 키가 하나 이상 필요합니다. (이 화면은 지금 대기 상태만 보여 주고, 가짜로 일하는 척하지 않습니다.)<span class="banner-hint">${DATA.mode === "static"
        ? "GitHub 저장소 Settings → Secrets → Actions 에 <code>GEMINI_API_KEY</code> · <code>GROQ_API_KEY</code> 를 등록하세요."
        : "<code>.env</code> 파일에 <code>GEMINI_API_KEY</code> / <code>GROQ_API_KEY</code> 를 넣고 다시 시작하세요."
      }</span>`;
    }

    if (!html) {
      el.className = "banner hidden";
      el.innerHTML = "";
    } else {
      el.className = "banner" + (soft ? " soft" : "");
      el.innerHTML = html;
    }
  }

  function renderOfficeHead() {
    const st = DATA.status;
    const badge = $("#stage-badge");
    const msg = $("#run-message");
    const chip = $("#approval-chip");
    const run = (st && st.run) || {};
    const pending = (st && st.pending) || [];

    badge.textContent = run.stage_label || "대기 중";
    let cls = "stage-idle";
    const stage = run.stage || "idle";
    if (stage === "awaiting_approval" || stage === "manual_review") cls = "stage-wait";
    else if (stage === "published") cls = "stage-done";
    else if (stage === "error") cls = "stage-error";
    else if (run.active) cls = "stage-active";
    badge.className = "stage-badge " + cls;

    let text = run.message || "아직 실행 전입니다. 직원들이 휴게실에서 대기 중이에요.";
    if (run.active && run.attempt && (stage === "builder" || stage === "qa")) {
      const total = run.total_attempts || ((run.max_retries || 3) + 1);
      text += `  (시도 ${run.attempt}/${total})`;
    }
    msg.textContent = text;

    if (pending.length > 0) {
      chip.classList.remove("hidden");
      $("#approval-chip-count").textContent = String(pending.length);
    } else {
      chip.classList.add("hidden");
    }
  }

  function shortModel(m) {
    if (!m) return "";
    return String(m).replace(/^openai\//, "").replace(/^gemini-/, "");
  }

  function engineInfoFor(roleId) {
    const cfg = DATA.config;
    if (!cfg || !cfg.llm || !cfg.llm.roles) return null;
    return cfg.llm.roles[roleId] || null;
  }

  function renderEmployees() {
    const strip = $("#employee-strip");
    const emps = (DATA.status && DATA.status.employees) || {};
    let html = "";
    for (const id of EMP_ORDER) {
      const meta = EMP_META[id];
      const e = emps[id] || { status: "idle", short_label: "휴식 중 · 대기", message: "대기 중", name: meta.name, role: meta.role };
      const st = STATUS_LABEL[e.status] ? e.status : "idle";
      const eng = engineInfoFor(meta.roleId);
      let engHtml = "";
      if (eng) {
        if (eng.engine) {
          engHtml = `<span class="emp-engine e-${esc(eng.engine)}" title="역할 우선순위: ${esc((eng.order || []).join(" → "))} · 모델: ${esc(eng.model || "")}">${esc(eng.engine_label)} · ${esc(shortModel(eng.model))}</span>`;
        } else {
          engHtml = `<span class="emp-engine e-none" title="무료 API 키가 없습니다">키 없음</span>`;
        }
      }
      html += `
        <div class="emp-card">
          <div class="emp-avatar" style="background:${meta.soft};color:${meta.color}" aria-hidden="true">${meta.emoji}</div>
          <div class="emp-main">
            <div class="emp-name-row">
              <span class="emp-name">${esc(e.name || meta.name)}</span>
              <span class="emp-role">${esc(e.role || meta.role)}</span>
            </div>
            <div class="emp-name-row" style="margin-top:3px">
              <span class="emp-chip c-${st}">${STATUS_LABEL[st]}</span>
              <span class="emp-label">${esc(e.short_label || STATUS_LABEL[st])}</span>
            </div>
            <div class="emp-msg">${esc(e.message || "")}</div>
            ${engHtml}
          </div>
        </div>`;
    }
    strip.innerHTML = html;
  }

  function renderControls() {
    const st = DATA.status;
    const run = (st && st.run) || {};
    const quota = DATA.quota || { used: 0, max: 5, remaining: 5 };
    const sched = DATA.schedule || { enabled: true, days_label: "월·화·수·목·금", time: "10:00", next_run_at: null };
    const cfg = DATA.config || {};
    const deploy = cfg.deploy || {};
    const isStatic = DATA.mode !== "server";

    // 한도
    const max = quota.max || 5;
    const used = quota.used || 0;
    $("#quota-text").textContent = `${used} / ${max}`;
    let pips = "";
    for (let i = 0; i < max; i++) pips += `<span class="pip ${i < used ? "used" : "left"}"></span>`;
    $("#quota-pips").innerHTML = pips;
    $("#quota-week").textContent = `이번 주 (${quota.week || "-"}) · 남은 ${Math.max(0, max - used)}회`;
    $("#quota-reset").textContent = quota.resets_at ? `초기화: ${fmtDateTime(quota.resets_at)}` : "";

    // 실행 버튼
    const runBtn = $("#run-once-btn");
    const actionsBtn = $("#actions-link-btn");
    if (isStatic) {
      runBtn.classList.add("hidden");
      actionsBtn.classList.remove("hidden");
      actionsBtn.href = actionsUrl();
      $("#run-hint").textContent = "GitHub Pages 모드에서는 GitHub Actions의 'Run workflow'로 실행합니다. (1~3분 뒤 이 화면에 반영)";
    } else {
      runBtn.classList.remove("hidden");
      actionsBtn.classList.add("hidden");
      const busy = !!run.active;
      runBtn.disabled = busy;
      runBtn.classList.toggle("working", busy);
      runBtn.textContent = busy ? "직원들이 일하는 중…" : "▶ 지금 1회 실행";
      $("#run-hint").textContent = "수동 실행도 주 5회 한도에 포함됩니다. (제작→검수 최대 3회 재시도)";
    }

    // 스케줄
    const stToggle = $("#schedule-toggle");
    stToggle.setAttribute("aria-checked", sched.enabled ? "true" : "false");
    stToggle.disabled = isStatic;
    $("#schedule-desc").textContent = `${sched.days_label || "월·화·수·목·금"} ${sched.time || "10:00"} (KST)`;
    $("#schedule-state").textContent = sched.enabled
      ? (isStatic ? "ON — GitHub Actions cron (0 1 * * 1-5 UTC)" : "ON — 자동 실행 중")
      : "OFF — 자동 실행 멈춤";
    $("#schedule-next").textContent = sched.enabled && sched.next_run_at
      ? `다음 실행: ${fmtDateTime(sched.next_run_at)}${isStatic ? " (동기화 시점 기준)" : ""}`
      : (sched.enabled ? "" : "켜면 다음 평일 10:00에 실행됩니다");

    // 배포 방식
    const auto = !!deploy.auto_deploy;
    const dToggle = $("#auto-deploy-toggle");
    dToggle.setAttribute("aria-checked", auto ? "true" : "false");
    dToggle.classList.add("amber");
    dToggle.disabled = isStatic;
    $("#deploy-mode-desc").textContent = auto ? "검수 통과 즉시 자동 배포" : "사장 승인 후 배포 (안전)";
    let hint = auto
      ? "검수를 통과하면 결재 없이 바로 output/ 저장 + GitHub 배포까지 진행합니다."
      : "기본값은 검수 통과 후 사장님이 '승인 후 배포'를 눌러야 GitHub로 배포됩니다.";
    if (deploy.github_enabled) hint += " GitHub 자동 푸시: 켜짐";
    else hint += " GitHub 자동 푸시: 꺼짐(로컬 output/ 저장만)";
    if (isStatic) hint += " · GitHub Pages 모드에서는 Actions가 자동으로 커밋·배포합니다.";
    $("#deploy-hint").textContent = hint;
  }

  function actionsUrl() {
    const host = location.hostname || "";
    if (host.endsWith(".github.io")) {
      const owner = host.split(".")[0];
      const parts = location.pathname.split("/").filter(Boolean);
      const repo = parts[0] || "";
      if (repo) return `https://github.com/${owner}/${repo}/actions/workflows/ai-office.yml`;
      return `https://github.com/${owner}`;
    }
    if (DATA.config && DATA.config.deploy && DATA.config.deploy.actions_url) return DATA.config.deploy.actions_url;
    return "https://github.com";
  }

  function checksHtml(report, prefix) {
    if (!report || !Array.isArray(report.checks) || !report.checks.length) return "";
    let html = '<ul class="qa-checks">';
    for (const c of report.checks) {
      html += `<li><span class="${c.passed ? "ok" : "ng"}">${c.passed ? "✓" : "✗"}</span><span class="ck-name">${esc(c.name)}</span><span class="ck-detail">${esc(c.detail || "")}</span></li>`;
    }
    html += "</ul>";
    const m = report.metrics || {};
    const bits = [];
    if (m.title_len != null) bits.push(`제목 ${m.title_len}자`);
    if (m.description_len != null) bits.push(`설명 ${m.description_len}자`);
    if (m.buttons_tested != null) bits.push(`버튼 ${m.buttons_changed || 0}/${m.buttons_tested} 동작`);
    if (report.console_errors) bits.push(`콘솔에러 ${report.console_errors.length}`);
    if (report.page_errors) bits.push(`JS예외 ${report.page_errors.length}`);
    if (m.mobile) bits.push(`모바일 폭 ${m.mobile.sw}/${m.mobile.vw}px`);
    let extra = bits.length ? `<div class="qa-metrics">${esc(bits.join(" · "))}</div>` : "";
    if (report.mode === "static" || report.note) {
      extra += `<div class="qa-metrics">⚠ ${esc(report.note || "정적 검수 모드로 통과 (Playwright 미사용)")}</div>`;
    }
    return html + extra;
  }

  function historyHtml(hist) {
    if (!Array.isArray(hist) || !hist.length) return "";
    let html = '<div class="history-row">';
    for (const h of hist) {
      html += `<span class="history-pill ${h.passed ? "ok" : "ng"}" title="${esc((h.failed || []).join(", "))}">시도 ${esc(h.attempt)} ${h.passed ? "통과" : "불합격"}</span>`;
    }
    return html + "</div>";
  }

  function renderPending() {
    const list = $("#pending-list");
    const pending = (DATA.status && DATA.status.pending) || [];
    $("#pending-count").textContent = String(pending.length);
    if (!pending.length) {
      list.innerHTML = `<div class="empty-box">아직 결재할 안건이 없어요.<br>직원들이 검수를 통과한 사이트를 만들면 이곳에 미리보기와 함께 올라옵니다.</div>`;
      return;
    }
    const run = (DATA.status && DATA.status.run) || {};
    const isStatic = DATA.mode !== "server";
    let html = "";
    for (const p of pending) {
      const qa = p.qa || {};
      const detailId = `qa-${p.slug}`;
      const isOpen = DATA.openDetails.has(detailId);
      html += `
        <div class="pending-item">
          <div class="chips-row">
            <span class="chip pass">✓ 검수 통과</span>
            <span class="chip">시도 ${esc(qa.attempts || 1)}회</span>
            <span class="chip info">${esc(qa.score != null ? qa.score + "점" : "통과")}</span>
            ${qa.mode === "static" ? '<span class="chip orange">정적 검수</span>' : ""}
          </div>
          <h4 class="item-title">${esc(p.title)}</h4>
          <div class="item-meta">/${esc(p.slug)}/ · ${esc(p.category || "웹툴")} · ${esc(fmtDateTime(p.created_at))}</div>
          <p class="item-desc">${esc(p.description || "")}</p>
          <div class="item-actions">
            <a class="btn ghost" href="${esc(p.preview_url || "preview/" + p.slug + "/")}" target="_blank" rel="noopener">미리보기 ↗</a>
            ${isStatic
              ? `<a class="btn primary" href="${esc(actionsUrl())}" target="_blank" rel="noopener">Actions에서 반영</a>`
              : `<button class="btn primary" type="button" data-approve="${esc(p.slug)}" ${run.active ? "disabled" : ""}>승인 후 배포</button>`}
          </div>
          <details class="qa-details" data-detail-id="${esc(detailId)}" ${isOpen ? "open" : ""}>
            <summary>검수 리포트 자세히 보기 (${esc((qa.checks || []).length)}개 항목)</summary>
            ${checksHtml(qa, detailId)}
            ${historyHtml(qa.history)}
          </details>
        </div>`;
    }
    list.innerHTML = html;
  }

  function deployChip(deploy) {
    const s = deploy && deploy.status;
    if (s === "pushed") return '<span class="chip pass">GitHub 배포 완료</span>';
    if (s === "ci_commit") return '<span class="chip pass">Actions 커밋·배포</span>';
    if (s === "push_failed") return '<span class="chip fail">푸시 실패</span>';
    return '<span class="chip wait">로컬 저장만</span>';
  }

  function renderPublished() {
    const list = $("#published-list");
    const items = (DATA.status && DATA.status.published) || [];
    $("#published-count").textContent = String(items.length);
    if (!items.length) {
      list.innerHTML = `<div class="empty-box">아직 완성된 사이트가 없어요.<br>결재함에서 승인하거나 자동 배포를 켜면 여기에 쌓입니다.</div>`;
      return;
    }
    let html = "";
    for (const it of items) {
      const dep = it.deploy || {};
      const g = dep.guidance || {};
      const idx = dep.indexnow || {};
      html += `
        <div class="pub-item">
          <div class="chips-row">
            ${deployChip(dep)}
            <span class="chip">${esc(it.category || "웹툴")}</span>
            ${it.qa && it.qa.attempts ? `<span class="chip">시도 ${esc(it.qa.attempts)}회</span>` : ""}
          </div>
          <h4 class="item-title">${esc(it.title)}</h4>
          <div class="item-meta">/${esc(it.slug)}/ · ${esc(fmtDateTime(it.published_at))}</div>
          <div class="item-actions">
            <a class="btn ghost" href="${esc(it.url || "output/" + it.slug + "/")}" target="_blank" rel="noopener">사이트 열기 ↗</a>
            <a class="btn ghost" href="${esc(it.url || "output/" + it.slug + "/")}sitemap.xml" target="_blank" rel="noopener">sitemap.xml</a>
          </div>
          ${dep.message ? `<div class="deploy-line">${esc(dep.message)}</div>` : ""}
          <div class="guidance">
            ${g.site_url ? `<div class="g-row">🌐 사이트: <code>${esc(g.site_url)}</code></div>` : ""}
            ${g.sitemap_url ? `<div class="g-row">🗺️ 사이트맵: <code>${esc(g.sitemap_url)}</code></div>` : ""}
            <div class="g-row">🔍 <a href="${esc(g.search_console_url || "https://search.google.com/search-console/sitemaps")}" target="_blank" rel="noopener">Google Search Console</a>에 사이트맵 제출 (1회)</div>
            <div class="g-row">⚡ IndexNow: ${idx.status === "submitted" ? "제출 완료 ✅" : idx.status === "failed" ? "제출 실패 ⚠" : "건너뜀(선택)"} ${idx.message ? "— " + esc(idx.message) : ""}</div>
          </div>
        </div>`;
    }
    list.innerHTML = html;
  }

  function renderManualReview() {
    const list = $("#review-list");
    const items = (DATA.status && DATA.status.manual_review) || [];
    $("#review-count").textContent = String(items.length);
    if (!items.length) {
      list.innerHTML = `<div class="empty-box">보류된 안건이 없습니다.검수 3회 재시도 후에도 통과하지 못한 사이트만 여기로 옵니다.</div>`;
      return;
    }
    let html = "";
    for (const it of items) {
      const detailId = `mr-${it.slug}`;
      const isOpen = DATA.openDetails.has(detailId);
      const rep = it.report || {};
      html += `
        <div class="review-item">
          <div class="chips-row">
            <span class="chip fail">보류 (manual_review)</span>
            <span class="chip">시도 ${esc(it.attempts || 0)}회</span>
          </div>
          <h4 class="item-title">${esc(it.title || it.slug)}</h4>
          <div class="item-meta">/${esc(it.slug)}/ · ${esc(fmtDateTime(it.at))}</div>
          <div class="reason-text">${esc(it.reason || "")}</div>
          <details class="qa-details" data-detail-id="${esc(detailId)}" ${isOpen ? "open" : ""}>
            <summary>마지막 검수 리포트 보기</summary>
            ${checksHtml(rep, detailId)}
            ${historyHtml(it.history)}
          </details>
        </div>`;
    }
    list.innerHTML = html;
  }

  const RESEARCH_STEPS = ["수집", "중복 제거", "후보 기획", "점수 평가", "최종 선정"];

  function renderResearch() {
    const body = $("#research-body");
    const meta = $("#research-meta");
    const st = DATA.status || {};
    const run = st.run || {};
    const rep = st.research;

    // 진행 중 표시
    let progressHtml = "";
    if (run.active && run.stage === "researcher") {
      const curIdx = Math.max(0, RESEARCH_STEPS.indexOf(run.substage || "수집"));
      let chips = "";
      RESEARCH_STEPS.forEach((label, i) => {
        const cls = i < curIdx ? "done" : i === curIdx ? "active" : "";
        chips += `<span class="rstep ${cls}">${i < curIdx ? "✓ " : ""}${esc(label)}</span>`;
      });
      progressHtml = `<div class="research-empty"><div>🔎 민수가 심층 시장조사를 진행 중입니다 — ${esc(run.message || "")}</div><div class="research-progress">${chips}</div></div>`;
    }

    if (!rep) {
      meta.textContent = "";
      body.innerHTML = progressHtml || `<div class="research-empty">아직 시장조사 리포트가 없습니다.<br>'지금 1회 실행'을 누르면 민수가 <b>수집 → 중복 제거 → 후보 기획(5~7개) → 100점 채점 → 최종 선정</b> 순서로 조사해 이곳에 리포트를 남깁니다.</div>`;
      return;
    }

    meta.textContent = `리포트 ${rep.id || ""} · ${fmtDateTime(rep.created_at)} · 총 ${fmtDur(rep.total_duration_ms)}`;

    const proposals = Array.isArray(rep.proposals) ? rep.proposals : [];
    const dedupe = rep.dedupe || {};
    const engines = rep.models || {};
    const steps = Array.isArray(rep.steps) ? rep.steps : [];

    let winnerHtml = "";
    const winner = proposals.find((p) => p.selected) || proposals[0];
    if (winner) {
      winnerHtml = `
        <div class="research-winner">
          <div class="w-label">🏆 최종 선정 주제 · ${esc(winner.category || "웹툴")}</div>
          <div class="w-title">${esc(winner.title)} <span class="muted" style="font-size:0.75rem;font-weight:700">/${esc(winner.slug)}/</span></div>
          <div class="w-score"><b>${esc(winner.scores ? winner.scores.total : "-")}</b><span class="muted">/ 100점</span></div>
          <div class="w-reason">${esc(rep.selection_reason || winner.strengths || "—")}</div>
          ${winner.risks ? `<div class="w-risk">⚠ 리스크: ${esc(winner.risks)}</div>` : ""}
        </div>`;
    }

    const statsHtml = `
      <div class="research-stats">
        <div class="rstat"><div class="v">${esc(rep.keywords_collected != null ? rep.keywords_collected : "-")}개</div><div class="k">수집 키워드</div></div>
        <div class="rstat"><div class="v">${esc(dedupe.removed_keywords != null ? dedupe.removed_keywords : 0)}개</div><div class="k">중복 제거</div></div>
        <div class="rstat"><div class="v">${esc(proposals.length)}개</div><div class="k">후보 기획안</div></div>
        <div class="rstat"><div class="v">${esc(fmtDur(rep.total_duration_ms))}</div><div class="k">조사 소요</div></div>
      </div>`;

    let stepsHtml = "";
    if (steps.length) {
      stepsHtml = '<div class="rsteps">' + steps.map((s) => `<span class="rstep-line">${esc(s.label)} <b>${esc(fmtDur(s.duration_ms))}</b></span>`).join("") + "</div>";
    }

    let rows = "";
    proposals.forEach((p, i) => {
      const sc = p.scores || {};
      const pct = (v, m) => Math.max(0, Math.min(100, Math.round(((v || 0) / m) * 100)));
      const reasonMain = p.selected
        ? `🏆 <b>선정</b> — ${esc(p.strengths || rep.selection_reason || "")}`
        : `탈락 — ${esc(p.reject_reason || "")}`;
      rows += `
        <tr class="${p.selected ? "selected" : ""}">
          <td><span class="total ${p.selected ? "top" : ""}">${p.selected ? '<span class="star">★</span> ' : "#" + (i + 1) + " "}${esc(sc.total != null ? sc.total : "-")}</span><div class="cand-sub">/ 100</div></td>
          <td>
            <div class="cand-title">${esc(p.title)} <span class="cand-sub">/${esc(p.slug)}/</span></div>
            <div class="cand-sub">${esc(p.category || "")}${p.target_user ? " · " + esc(p.target_user) : ""}</div>
          </td>
          <td>
            <div class="mini-bars">
              <div class="mini-bar-row"><span class="k">수요 /30</span><span class="mini-bar"><i style="width:${pct(sc.demand, 30)}%"></i></span><b>${esc(sc.demand != null ? sc.demand : "-")}</b></div>
              <div class="mini-bar-row"><span class="k">경쟁 /25</span><span class="mini-bar b2"><i style="width:${pct(sc.competition, 25)}%"></i></span><b>${esc(sc.competition != null ? sc.competition : "-")}</b></div>
              <div class="mini-bar-row"><span class="k">실용 /25</span><span class="mini-bar b3"><i style="width:${pct(sc.utility, 25)}%"></i></span><b>${esc(sc.utility != null ? sc.utility : "-")}</b></div>
              <div class="mini-bar-row"><span class="k">안전 /20</span><span class="mini-bar b4"><i style="width:${pct(sc.spam_safety, 20)}%"></i></span><b>${esc(sc.spam_safety != null ? sc.spam_safety : "-")}</b></div>
            </div>
          </td>
          <td class="reason">${reasonMain}${p.risks ? `<div class="reason risk" style="margin-top:4px">⚠ ${esc(p.risks)}</div>` : ""}</td>
        </tr>`;
    });

    let tableHtml = "";
    if (rows) {
      tableHtml = `
        <div class="score-table-wrap">
          <table class="score-table">
            <thead>
              <tr>
                <th>총점</th>
                <th>후보 기획안</th>
                <th>세부 점수 (수요30 · 경쟁25 · 실용25 · 스팸안전20)</th>
                <th>선정 이유 · 리스크 · 탈락 사유</th>
              </tr>
            </thead>
            <tbody>${rows}</tbody>
          </table>
        </div>`;
    }

    const pool = Array.isArray(rep.keyword_pool) ? rep.keyword_pool : [];
    const poolHtml = pool.length
      ? `<div><div class="label" style="margin-bottom:5px">수집·중복제거를 통과한 키워드 후보 (상위 ${pool.length}개)</div><div class="pool-chips">${pool.map((k) => `<span class="pool-chip">${esc(k.keyword || k)}</span>`).join("")}</div></div>`
      : "";

    const metaLine = `<div class="small muted">점수 평가 엔진: ${esc(engines.score || "-")} · 후보 기획: ${esc(engines.plan || "-")} · <a href="state/research_latest.json" target="_blank" rel="noopener">전체 리포트 JSON 보기 ↗</a></div>`;

    body.innerHTML = [progressHtml, `<div class="research-top">${winnerHtml}${statsHtml}</div>`, stepsHtml, tableHtml, poolHtml, metaLine].filter(Boolean).join("");
  }

  function renderLogs() {
    const el = $("#log-list");
    const logs = (DATA.logs || []).slice(-120);
    if (!logs.length) {
      el.innerHTML = `<div class="log-empty">아직 기록된 로그가 없습니다.</div>`;
      return;
    }
    const nearBottom = el.scrollHeight - el.scrollTop - el.clientHeight < 80;
    let html = "";
    for (const l of logs) {
      const who = l.who || "system";
      html += `<div class="log-line lvl-${esc(l.level || "info")}">
        <span class="log-time">${esc(fmtTime(l.ts))}</span>
        <span class="log-who w-${esc(who)}">${esc(WHO_LABEL[who] || who)}</span>
        <span class="log-msg">${esc(l.message || "")}</span>
      </div>`;
    }
    el.innerHTML = html;
    if (nearBottom || !renderLogs._inited) {
      el.scrollTop = el.scrollHeight;
      renderLogs._inited = true;
    }
  }

  // ======================================================================
  //  ACTIONS
  // ======================================================================
  let toastTimer = null;
  function toast(msg, isError) {
    const el = $("#toast");
    el.textContent = msg;
    el.className = "toast" + (isError ? " error" : "");
    clearTimeout(toastTimer);
    toastTimer = setTimeout(() => el.classList.add("hidden"), 3200);
  }

  async function postJSON(path, body) {
    try {
      const res = await fetch(path, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(body || {}),
      });
      let data = {};
      try {
        data = await res.json();
      } catch (e) {
        data = {};
      }
      return { ok: res.ok && data.ok !== false, status: res.status, data };
    } catch (e) {
      return { ok: false, status: 0, data: { message: "서버에 연결하지 못했습니다." } };
    }
  }

  function bindEvents() {
    const runBtn = $("#run-once-btn");
    if (runBtn) {
      runBtn.addEventListener("click", async () => {
        runBtn.disabled = true;
        runBtn.classList.add("working");
        const res = await postJSON("api/run-once", {});
        toast((res.data && res.data.message) || (res.ok ? "실행을 시작했습니다." : "실행하지 못했습니다."), !res.ok);
        setTimeout(loadData, 250);
        if (!res.ok) {
          runBtn.disabled = false;
          runBtn.classList.remove("working");
        }
      });
    }

    const stToggle = $("#schedule-toggle");
    if (stToggle) {
      stToggle.addEventListener("click", async () => {
        if (DATA.mode !== "server") return;
        const res = await postJSON("api/toggle-schedule", {});
        if (res.ok) toast("자동 스케줄을 " + (res.data.schedule && res.data.schedule.enabled ? "켰습니다 (매주 월~금 10:00 KST)" : "껐습니다"));
        else toast((res.data && res.data.message) || "변경하지 못했습니다.", true);
        loadData();
      });
    }

    const dToggle = $("#auto-deploy-toggle");
    if (dToggle) {
      dToggle.addEventListener("click", async () => {
        if (DATA.mode !== "server") return;
        const cur = !!(DATA.config && DATA.config.deploy && DATA.config.deploy.auto_deploy);
        const res = await postJSON("api/config", { auto_deploy: !cur });
        if (res.ok) toast(!cur ? "자동 배포를 켰습니다 — 검수 통과 즉시 배포됩니다." : "자동 배포를 껐습니다 — 사장 승인 후 배포합니다.");
        else toast((res.data && res.data.message) || "변경하지 못했습니다.", true);
        loadData();
      });
    }

    const pendingList = $("#pending-list");
    if (pendingList) {
      pendingList.addEventListener("click", async (ev) => {
        const btn = ev.target.closest("button[data-approve]");
        if (!btn) return;
        const slug = btn.getAttribute("data-approve");
        btn.disabled = true;
        btn.textContent = "배포 중…";
        const res = await postJSON("api/approve", { slug });
        toast((res.data && res.data.message) || (res.ok ? "승인 완료 — 배포를 시작합니다." : "승인하지 못했습니다."), !res.ok);
        if (!res.ok) {
          btn.disabled = false;
          btn.textContent = "승인 후 배포";
        }
        setTimeout(loadData, 300);
      });

      pendingList.addEventListener("toggle", (ev) => {
        const det = ev.target;
        if (!det || !det.matches || !det.matches("details.qa-details")) return;
        const id = det.getAttribute("data-detail-id");
        if (!id) return;
        if (det.open) DATA.openDetails.add(id);
        else DATA.openDetails.delete(id);
      }, true);
    }

    const reviewList = $("#review-list");
    if (reviewList) {
      reviewList.addEventListener("toggle", (ev) => {
        const det = ev.target;
        if (!det || !det.matches || !det.matches("details.qa-details")) return;
        const id = det.getAttribute("data-detail-id");
        if (!id) return;
        if (det.open) DATA.openDetails.add(id);
        else DATA.openDetails.delete(id);
      }, true);
    }
  }

  function startClock() {
    const el = $("#clock");
    const tick = () => {
      try {
        el.textContent = "🕒 " + new Date().toLocaleTimeString("ko-KR", { timeZone: "Asia/Seoul", hour12: false }) + " KST";
      } catch (e) {
        el.textContent = new Date().toLocaleTimeString();
      }
    };
    tick();
    setInterval(tick, 1000);
  }

  // ======================================================================
  //  OFFICE CANVAS + 머리 위 펫말(HTML 배지)
  // ======================================================================
  const W = 1000, H = 650;

  const CHAR_DEFS = [
    { id: "researcher", name: "민수", color: "#6fbf9a", dark: "#3d8a6a", light: "#dff3e9", soft: "#e2f4ec", deskX: 148, label: "조사팀" },
    { id: "builder", name: "지윤", color: "#f09483", dark: "#c05a48", light: "#fbe3dd", soft: "#fbe4de", deskX: 372, label: "제작팀" },
    { id: "qa", name: "현우", color: "#6f9fd8", dark: "#3d6dab", light: "#dfeaf9", soft: "#e2ecfa", deskX: 596, label: "검수팀" },
    { id: "publisher", name: "서연", color: "#e9b04b", dark: "#a87417", light: "#fbf0d9", soft: "#fbf0d9", deskX: 820, label: "배포팀" },
  ];

  const WORK_Y = 248;
  const MEETING_SPOTS = [
    { x: 140, y: 428, pose: "stand" },
    { x: 202, y: 414, pose: "stand" },
    { x: 264, y: 428, pose: "stand" },
    { x: 336, y: 494, pose: "stand" },
  ];
  const LOUNGE_SPOTS = [
    { x: 690, y: 450, pose: "sit" },
    { x: 762, y: 450, pose: "sit" },
    { x: 834, y: 450, pose: "sit" },
    { x: 896, y: 494, pose: "stand" },
  ];
  const BOSS_SPOT = { x: 481, y: 572, pose: "stand" };

  const OFFICE = (function () {
    let canvas, ctx, wrap, badgeLayer;
    let cssW = 0, cssH = 0, dpr = 1;
    let chars = [];
    let badgeEls = {};
    let pendingCount = 0;
    let running = false;
    let lastTs = 0;
    let t0 = performance.now();

    function init() {
      canvas = $("#office-canvas");
      wrap = $("#office-wrap");
      badgeLayer = $("#badge-layer");
      if (!canvas || !wrap) return;
      ctx = canvas.getContext("2d");
      chars = CHAR_DEFS.map((def, i) => {
        const sp = LOUNGE_SPOTS[i];
        return {
          ...def,
          idx: i,
          x: sp.x, y: sp.y,
          tx: sp.x, ty: sp.y,
          targetPose: sp.pose,
          pose: sp.pose,
          moving: false,
          seed: 1.7 + i * 2.31,
          status: "idle",
          shortLabel: "휴식 중 · 대기",
          message: "대기 중",
          labelText: "휴식 중 · 대기",
        };
      });
      // 배지 DOM 생성
      badgeLayer.innerHTML = "";
      badgeEls = {};
      CHAR_DEFS.forEach((def) => {
        const b = document.createElement("div");
        b.className = "emp-badge st-idle";
        b.innerHTML = `<span class="dot"></span><span class="nm">${def.name}</span><span class="lb">확인 중…</span><span class="dots">…</span>`;
        badgeLayer.appendChild(b);
        badgeEls[def.id] = b;
      });
      resize();
      if (window.ResizeObserver) {
        new ResizeObserver(resize).observe(wrap);
      } else {
        window.addEventListener("resize", resize);
      }
      requestAnimationFrame(frame);
    }

    function resize() {
      if (!wrap) return;
      const rect = wrap.getBoundingClientRect();
      cssW = Math.max(1, rect.width);
      cssH = Math.max(1, rect.height);
      dpr = Math.min(window.devicePixelRatio || 1, 2);
      canvas.width = Math.round(cssW * dpr);
      canvas.height = Math.round(cssH * dpr);
    }

    function syncFromData(data) {
      const st = data.status || {};
      const run = st.run || {};
      const emps = st.employees || {};
      pendingCount = Array.isArray(st.pending) ? st.pending.length : 0;
      running = !!run.active;
      const kickoff = run.active && run.stage === "kickoff";
      chars.forEach((c, i) => {
        const e = emps[c.id] || { status: "idle", short_label: "휴식 중 · 대기", message: "대기 중" };
        const status = ["idle", "working", "fixing", "waiting_approval", "done", "error"].includes(e.status) ? e.status : "idle";
        c.status = status;
        c.shortLabel = e.short_label || STATUS_LABEL[status];
        c.message = e.message || "";
        // 위치 타깃
        let spot;
        if (kickoff) spot = MEETING_SPOTS[i];
        else if (status === "idle") spot = LOUNGE_SPOTS[i];
        else if (status === "waiting_approval") spot = BOSS_SPOT;
        else spot = { x: WORK_POS_X(c), y: WORK_Y, pose: "stand" };
        c.tx = spot.x;
        c.ty = spot.y;
        c.targetPose = spot.pose;
        // 배지 갱신
        const b = badgeEls[c.id];
        if (b) {
          b.className = "emp-badge st-" + status;
          const lb = b.querySelector(".lb");
          if (lb) lb.textContent = c.shortLabel;
          b.title = `${c.name} · ${STATUS_LABEL[status]}\n${c.message || ""}`;
        }
      });
    }

    function WORK_POS_X(c) { return c.deskX; }

    // ------------------------------------------------------- canvas helpers
    function rr(x, y, w, h, r) {
      r = Math.min(r, w / 2, h / 2);
      ctx.beginPath();
      ctx.moveTo(x + r, y);
      ctx.arcTo(x + w, y, x + w, y + h, r);
      ctx.arcTo(x + w, y + h, x, y + h, r);
      ctx.arcTo(x, y + h, x, y, r);
      ctx.arcTo(x, y, x + w, y, r);
      ctx.closePath();
    }
    function fillRR(x, y, w, h, r, fill, stroke, lw) {
      rr(x, y, w, h, r);
      if (fill) { ctx.fillStyle = fill; ctx.fill(); }
      if (stroke) { ctx.strokeStyle = stroke; ctx.lineWidth = lw || 1.5; ctx.stroke(); }
    }
    function ellipse(x, y, rx, ry, fill, stroke, lw) {
      ctx.beginPath();
      ctx.ellipse(x, y, rx, ry, 0, 0, Math.PI * 2);
      if (fill) { ctx.fillStyle = fill; ctx.fill(); }
      if (stroke) { ctx.strokeStyle = stroke; ctx.lineWidth = lw || 1.5; ctx.stroke(); }
    }
    function line(x1, y1, x2, y2, color, lw) {
      ctx.beginPath();
      ctx.moveTo(x1, y1);
      ctx.lineTo(x2, y2);
      ctx.strokeStyle = color;
      ctx.lineWidth = lw || 1;
      ctx.stroke();
    }
    function circle(x, y, r, fill, stroke, lw) {
      ctx.beginPath();
      ctx.arc(x, y, r, 0, Math.PI * 2);
      if (fill) { ctx.fillStyle = fill; ctx.fill(); }
      if (stroke) { ctx.strokeStyle = stroke; ctx.lineWidth = lw || 1.5; ctx.stroke(); }
    }
    function labelPill(x, y, text) {
      ctx.font = '700 11px "Pretendard","Malgun Gothic","Noto Sans CJK KR",sans-serif';
      const w = ctx.measureText(text).width + 18;
      fillRR(x, y, w, 21, 10.5, "#fffdf8", "#e5d5bf", 1.2);
      ctx.fillStyle = "#6b5a49";
      ctx.textAlign = "center";
      ctx.textBaseline = "middle";
      ctx.fillText(text, x + w / 2, y + 11.2);
    }

    // --------------------------------------------------------- background
    function drawBackground(t) {
      // 바깥 + 바닥
      ctx.fillStyle = "#e9dcc7";
      ctx.fillRect(0, 0, W, H);
      fillRR(14, 14, 972, 622, 26, "#f7eedd", "#e3d1b7", 2);

      // 마룻바닥 결
      ctx.save();
      rr(16, 16, 968, 618, 24);
      ctx.clip();
      for (let y = 52; y < 640; y += 34) {
        line(14, y, 986, y, "rgba(211,184,148,0.32)", 1.4);
      }
      for (let row = 0; row < 18; row++) {
        const y = 52 + row * 34;
        for (let x = (row % 2 === 0 ? 70 : 160); x < 986; x += 230) {
          line(x, y - 34, x, y, "rgba(211,184,148,0.22)", 1.2);
        }
      }
      // 창가 햇살
      const grd = ctx.createLinearGradient(420, 90, 330, 420);
      grd.addColorStop(0, "rgba(255,246,214,0.35)");
      grd.addColorStop(1, "rgba(255,246,214,0)");
      ctx.fillStyle = grd;
      ctx.beginPath();
      ctx.moveTo(440, 100); ctx.lineTo(640, 100); ctx.lineTo(520, 420); ctx.lineTo(300, 420);
      ctx.closePath();
      ctx.fill();
      ctx.restore();

      // 상단 벽면
      fillRR(14, 14, 972, 82, 26, "#f1e4cf", "#e3d1b7", 2);
      ctx.fillStyle = "#e6d4ba";
      ctx.fillRect(16, 88, 968, 8);

      // 책장
      fillRR(56, 28, 246, 56, 10, "#c99f74", "#b98c60", 2);
      const bookColors = ["#e07b39", "#6fbf9a", "#6f9fd8", "#e9b04b", "#f09483", "#8368c9", "#f3d27a", "#7fb7b0"];
      for (let i = 0; i < 11; i++) {
        const bw = 12 + (i % 3) * 2;
        const bh = 30 + (i % 4) * 3;
        const bx = 66 + i * 20;
        fillRR(bx, 76 - bh, bw, bh, 2.5, bookColors[i % bookColors.length], "rgba(90,60,30,0.2)", 1);
      }
      fillRR(64, 72, 230, 5, 2.5, "#b5885c");

      // 창문
      fillRR(430, 26, 208, 56, 12, "#cfe6f8", "#bda589", 5);
      ctx.save();
      rr(433, 29, 202, 50, 8);
      ctx.clip();
      ellipse(475 + Math.sin(t * 0.25) * 14, 50, 26, 10, "rgba(255,255,255,0.85)");
      ellipse(520 + Math.sin(t * 0.21 + 1) * 18, 42, 20, 8, "rgba(255,255,255,0.7)");
      ellipse(600 + Math.sin(t * 0.19 + 2) * 12, 62, 24, 9, "rgba(255,255,255,0.75)");
      ctx.restore();
      line(499, 26, 499, 82, "#bda589", 4);
      line(569, 26, 569, 82, "#bda589", 4);

      // 게시판(작은 차트)
      fillRR(700, 28, 102, 56, 8, "#fffdf7", "#c9a87f", 4);
      const bars = [14, 24, 18, 30, 22];
      const barColors = ["#6fbf9a", "#6f9fd8", "#e9b04b", "#f09483", "#8368c9"];
      bars.forEach((bh, i) => fillRR(712 + i * 16, 76 - bh, 10, bh, 3, barColors[i]));
      line(708, 76, 794, 76, "#cbb698", 1.5);

      // 벽시계 (실제 한국 시간)
      const nowK = new Date(new Date().toLocaleString("en-US", { timeZone: "Asia/Seoul" }));
      circle(880, 55, 23, "#fffdf8", "#b28a5d", 4);
      const hAng = ((nowK.getHours() % 12) + nowK.getMinutes() / 60) * (Math.PI / 6) - Math.PI / 2;
      const mAng = nowK.getMinutes() * (Math.PI / 30) - Math.PI / 2;
      line(880, 55, 880 + Math.cos(hAng) * 11, 55 + Math.sin(hAng) * 11, "#5b4a3a", 3);
      line(880, 55, 880 + Math.cos(mAng) * 16, 55 + Math.sin(mAng) * 16, "#5b4a3a", 2);
      circle(880, 55, 2.5, "#e07b39");

      // 화분 (상단 우측 코너)
      drawPlant(950, 250, 1.0, t, 0.4);

      // ---------- 워크스테이션 4개 ----------
      CHAR_DEFS.forEach((def, i) => {
        const cx = def.deskX;
        const matColors = ["#e9f3ec", "#f9eae4", "#e7eef9", "#f8f0dd"];
        fillRR(cx - 106, 100, 212, 198, 22, matColors[i], "rgba(150,120,80,0.12)", 1.5);
        labelPill(cx - 98, 106, def.label);
        drawChair(cx, WORK_Y + 10);
        const ch = chars[i];
        const active = ch && (ch.status === "working" || ch.status === "fixing") && !(running && ch.pose === "walk");
        drawDesk(cx, def, active, t);
      });

      // ---------- 회의실 ----------
      fillRR(34, 342, 336, 286, 22, "#f1e4d0", "rgba(160,125,80,0.18)", 1.5);
      labelPill(46, 350, "회의실");
      // 화이트보드
      fillRR(58, 380, 104, 54, 8, "#fffdf8", "#c9a87f", 4);
      line(68, 394, 122, 394, "#c8d7e8", 3);
      line(68, 404, 142, 404, "#f0c9a8", 3);
      line(68, 414, 108, 414, "#b7dccb", 3);
      line(68, 424, 136, 424, "#e4d4bd", 3);
      // 테이블
      ellipse(214, 496, 100, 14, "rgba(120,85,45,0.12)");
      ellipse(210, 488, 108, 54, "#e7cdaa", "#cfae85", 2.5);
      ellipse(210, 488, 86, 40, "rgba(255,255,255,0.18)");
      fillRR(184, 478, 40, 22, 3, "#fffdf8", "#d9c7ae", 1);
      line(190, 484, 214, 484, "#d9c7ae", 2);
      line(190, 490, 208, 490, "#d9c7ae", 2);
      circle(252, 494, 7, "#fff", "#d3bda0", 1.5);
      circle(252, 494, 4, "#c68a5a");
      drawPlant(262, 470, 0.5, t, 1.1);
      // 의자
      const chairPos = [[128, 402, 46, 18], [240, 402, 46, 18], [128, 556, 46, 18], [240, 556, 46, 18]];
      chairPos.forEach(([x, y, w, h]) => fillRR(x, y, w, h, 8, "#d9b891", "#c5a077", 1.5));
      fillRR(58, 474, 18, 44, 8, "#d9b891", "#c5a077", 1.5);
      fillRR(336, 474, 18, 44, 8, "#d9b891", "#c5a077", 1.5);
      drawPlant(56, 606, 0.75, t, 0.2);

      // ---------- 사장실 ----------
      fillRR(386, 342, 190, 286, 22, "#f4e7d3", "rgba(160,125,80,0.18)", 1.5);
      labelPill(398, 350, "사장실");
      drawPlant(400, 606, 0.7, t, 0.8);
      // 사장 의자
      fillRR(450, 416, 62, 18, 8, "#a58367", "#8a6b52", 1.5);
      fillRR(458, 426, 46, 32, 12, "#8a6b52", "#77593f", 1.5);
      // 사장 책상
      ellipse(481, 532, 78, 10, "rgba(120,85,45,0.13)");
      fillRR(408, 458, 146, 66, 14, "#d2a97e", "#bd9368", 2);
      fillRR(414, 462, 134, 9, 4.5, "rgba(255,255,255,0.22)");
      // 명패
      fillRR(452, 488, 58, 18, 4, "#fffdf8", "#c9a87f", 1.2);
      ctx.font = '800 11px "Pretendard","Malgun Gothic","Noto Sans CJK KR",sans-serif';
      ctx.fillStyle = "#6b5a49";
      ctx.textAlign = "center";
      ctx.textBaseline = "middle";
      ctx.fillText("사장님", 481, 497.5);
      // 결재함 트레이
      const pulse = pendingCount > 0 ? 0.5 + 0.5 * Math.sin(t * 4) : 0;
      if (pendingCount > 0) {
        circle(531, 480, 20 + pulse * 3, `rgba(240,180,41,${0.14 + pulse * 0.16})`);
      }
      fillRR(518, 472, 26, 22, 4, "#8d7a68", "#776352", 1.2);
      fillRR(521, 467, 20, 7, 2, "#fffdf8", "#d9c7ae", 1);
      if (pendingCount > 0) {
        circle(546, 462, 8.5, "#f0b429", "#fff", 2);
        ctx.font = '900 11px "Pretendard","Malgun Gothic",sans-serif';
        ctx.fillStyle = "#fff";
        ctx.textAlign = "center";
        ctx.textBaseline = "middle";
        ctx.fillText("!", 546, 462.5);
      }

      // ---------- 휴게실 ----------
      fillRR(590, 342, 376, 286, 22, "#f6e9d8", "rgba(160,125,80,0.18)", 1.5);
      labelPill(602, 350, "휴게실");
      ellipse(770, 500, 168, 102, "#ecc5a7");
      ellipse(770, 500, 122, 70, "#f3d6be");
      // 소파
      fillRR(636, 402, 232, 36, 15, "#f2b49a", "#e09c7d", 1.5);
      fillRR(636, 426, 232, 46, 15, "#e89a77", "#d5865f", 1.5);
      line(713, 430, 713, 470, "rgba(180,100,70,0.35)", 2);
      line(790, 430, 790, 470, "rgba(180,100,70,0.35)", 2);
      fillRR(648, 430, 32, 26, 8, "#fff3e6", "#e9d2bb", 1.2);
      fillRR(822, 430, 32, 26, 8, "#f7d27a", "#e2b552", 1.2);
      // 커피 테이블
      ellipse(770, 560, 54, 24, "rgba(120,85,45,0.10)");
      ellipse(770, 555, 52, 23, "#dcb891", "#c69f78", 2);
      circle(756, 550, 7, "#fff", "#cdb494", 1.5);
      circle(756, 550, 4, "#b07a4a");
      circle(786, 558, 6, "#fff", "#cdb494", 1.5);
      fillRR(764, 562, 26, 10, 2, "#fffdf8", "#d9c7ae", 1);
      // 커피 머신
      fillRR(906, 418, 36, 50, 7, "#6f5d4d", "#5d4c3e", 2);
      fillRR(912, 424, 24, 11, 3, "#8d7a68");
      circle(924, 428, 2.5, "#f0b429");
      fillRR(916, 450, 16, 11, 3, "#fffdf8", "#d9c7ae", 1.2);
      // 김 나는 커피
      const steam = 0.5 + 0.5 * Math.sin(t * 2.4);
      ctx.strokeStyle = `rgba(255,255,255,${0.55 + steam * 0.3})`;
      ctx.lineWidth = 2;
      ctx.beginPath();
      ctx.moveTo(922, 446);
      ctx.quadraticCurveTo(918 + Math.sin(t * 3) * 3, 440, 922, 434);
      ctx.stroke();
      ctx.beginPath();
      ctx.moveTo(928, 446);
      ctx.quadraticCurveTo(932 + Math.sin(t * 3 + 1) * 3, 438, 927, 432);
      ctx.stroke();
      // 머그 선반
      line(898, 410, 950, 410, "#c9a87f", 4);
      ["#f09483", "#6fbf9a", "#6f9fd8"].forEach((c, k) => fillRR(902 + k * 16, 396, 11, 12, 3, c, "rgba(90,60,30,0.18)", 1));
      drawPlant(606, 604, 0.8, t, 0.6);
      drawPlant(944, 610, 0.8, t, 1.7);

      // 상태 문구 별도 그림 없음 — HTML 배지가 담당
    }

    function drawChair(x, y) {
      ellipse(x, y + 22, 26, 7, "rgba(120,85,45,0.10)");
      fillRR(x - 24, y - 4, 48, 30, 12, "#e7d4bb", "#d2bc9e", 1.5);
      fillRR(x - 20, y + 2, 40, 16, 8, "#f2e3cd");
    }

    function drawDesk(cx, def, active, t) {
      const y = 118;
      ellipse(cx, y + 84, 86, 9, "rgba(120,85,45,0.12)");
      fillRR(cx - 84, y, 168, 80, 14, "#dcb890", "#c79f77", 2);
      fillRR(cx - 78, y + 4, 156, 10, 5, "rgba(255,255,255,0.22)");

      // 모니터
      fillRR(cx - 7, y + 42, 14, 8, 2, "#7d6a58");
      fillRR(cx - 40, y + 2, 80, 46, 8, active ? "#38424f" : "#4b5563", "#2f3842", 2);
      fillRR(cx - 35, y + 7, 70, 36, 5, active ? "#eef8ff" : "#dbe5ee");
      if (active) {
        const c1 = def.color, c2 = def.dark;
        for (let k = 0; k < 3; k++) {
          const w = [26, 42, 20][k] + Math.sin(t * 3.5 + k * 1.4 + def.deskX) * 6;
          fillRR(cx - 28, y + 13 + k * 9, Math.max(8, w), 4, 2, k === 0 ? c2 : c1);
        }
        circle(cx + 25, y + 15, 2.6, "#3fb38a");
      } else {
        circle(cx, y + 25, 3, "#b9c7d4");
      }

      // 키보드 · 마우스
      fillRR(cx - 28, y + 54, 56, 13, 4, "#f7f0e4", "#d8c5ab", 1.2);
      for (let k = 0; k < 5; k++) circle(cx - 18 + k * 9, y + 60.5, 1.5, "#ccb99f");
      ellipse(cx + 38, y + 62, 5, 7, "#f7f0e4", "#d8c5ab", 1.2);

      // 머그컵
      fillRR(cx - 68, y + 32, 12, 13, 3, def.light, def.dark, 1.3);
      ctx.beginPath();
      ctx.arc(cx - 55, y + 38, 4, -Math.PI / 2, Math.PI / 2);
      ctx.strokeStyle = def.dark; ctx.lineWidth = 1.4; ctx.stroke();
      if (active) {
        const s = 0.55 + 0.4 * Math.sin(t * 2.6 + def.deskX);
        ctx.strokeStyle = `rgba(160,140,120,${s})`;
        ctx.lineWidth = 1.6;
        ctx.beginPath();
        ctx.moveTo(cx - 64, y + 30);
        ctx.quadraticCurveTo(cx - 68 + Math.sin(t * 3) * 2, y + 25, cx - 64, y + 20);
        ctx.stroke();
      }

      // 역할별 소품 (오른쪽)
      if (def.id === "researcher") {
        ["#e07b39", "#6f9fd8", "#6fbf9a"].forEach((c, k) => fillRR(cx + 48, y + 54 - k * 8, 26, 7, 2, c, "rgba(60,40,20,0.2)", 1));
      } else if (def.id === "builder") {
        fillRR(cx + 46, y + 44, 12, 12, 2, "#f7d27a", "#d9b14c", 1);
        fillRR(cx + 60, y + 46, 12, 12, 2, "#f7b8b0", "#d99b92", 1);
        fillRR(cx + 52, y + 58, 12, 12, 2, "#b7dccb", "#93c2ae", 1);
      } else if (def.id === "qa") {
        fillRR(cx + 46, y + 40, 26, 32, 4, "#fffdf8", "#c9a87f", 1.4);
        fillRR(cx + 50, y + 34, 12, 7, 2, "#a58367");
        line(cx + 51, y + 50, cx + 63, y + 50, "#c8d7e8", 2);
        line(cx + 51, y + 57, cx + 66, y + 57, "#c8d7e8", 2);
        line(cx + 51, y + 64, cx + 60, y + 64, "#3fb38a", 2.4);
      } else {
        fillRR(cx + 46, y + 44, 27, 18, 3, "#fffdf8", "#d9c7ae", 1.3);
        ctx.beginPath();
        ctx.moveTo(cx + 46, y + 45); ctx.lineTo(cx + 59.5, y + 55); ctx.lineTo(cx + 73, y + 45);
        ctx.strokeStyle = "#d9c7ae"; ctx.lineWidth = 1.3; ctx.stroke();
      }
    }

    function drawPlant(x, y, s, t, seed) {
      const sway = Math.sin(t * 1.1 + seed) * 2.5 * s;
      ellipse(x, y + 2 * s, 16 * s, 6 * s, "rgba(90,65,40,0.14)");
      fillRR(x - 12 * s, y - 10 * s, 24 * s, 20 * s, 5 * s, "#d39a6d", "#bd8457", 1.5);
      const leafColors = ["#7fc59c", "#5da982", "#98d4b3"];
      for (let k = 0; k < 5; k++) {
        const ang = -Math.PI / 2 + (k - 2) * 0.5;
        const len = (26 + (k % 2) * 8) * s;
        const lx = x + Math.cos(ang) * len * 0.7 + sway * 0.4;
        const ly = y - 10 * s + Math.sin(ang) * len * 0.9;
        ctx.beginPath();
        ctx.ellipse(lx, ly, 7 * s, 13 * s, ang + Math.PI / 2 + sway * 0.02, 0, Math.PI * 2);
        ctx.fillStyle = leafColors[k % 3];
        ctx.fill();
      }
    }

    // ---------------------------------------------------------- characters
    function drawCharacter(c, t) {
      const x = c.x;
      let y = c.y;
      const breathe = c.moving ? 0 : Math.sin(t * 2.2 + c.seed) * 0.8;
      const bob = c.moving ? Math.sin(t * 13 + c.seed) * 2.6 : 0;
      y += breathe * 0.5 + bob;

      // 그림자
      ellipse(x, c.y + 22, 18, 6.5, "rgba(85,60,35,0.16)");

      // 결재 대기 펄스 링
      if (c.status === "waiting_approval") {
        const p = (t * 0.9) % 1;
        ctx.beginPath();
        ctx.arc(x, c.y - 2, 22 + p * 16, 0, Math.PI * 2);
        ctx.strokeStyle = `rgba(240,180,41,${0.55 * (1 - p)})`;
        ctx.lineWidth = 3;
        ctx.stroke();
      }
      if (c.status === "error") {
        ctx.beginPath();
        ctx.arc(x, c.y - 2, 26, 0, Math.PI * 2);
        ctx.strokeStyle = "rgba(217,83,79,0.35)";
        ctx.lineWidth = 2.5;
        ctx.stroke();
      }

      // 발 (걸을 때만)
      if (c.moving) {
        const step = Math.sin(t * 13 + c.seed) * 4;
        ellipse(x - 8, c.y + 22 - Math.max(0, step), 5, 3, "#5b4a3a");
        ellipse(x + 8, c.y + 22 - Math.max(0, -step), 5, 3, "#5b4a3a");
      }

      // 몸통
      fillRR(x - 17, y - 4, 34, 28, 14, c.color, "rgba(70,45,20,0.22)", 1.6);
      ellipse(x, y + 10, 10, 7.5, "rgba(255,255,255,0.42)");

      // 머리
      const cy = y - 18;
      circle(x, cy, 18.5, "#ffe4d0", "rgba(95,60,35,0.22)", 1.6);

      // 헤어 / 모자
      if (c.id === "researcher") {
        ctx.beginPath();
        ctx.arc(x, cy, 18.5, Math.PI * 1.02, Math.PI * 1.98);
        ctx.closePath();
        ctx.fillStyle = "#7d5a44";
        ctx.fill();
      } else if (c.id === "builder") {
        ctx.beginPath();
        ctx.arc(x, cy, 18.5, Math.PI * 1.04, Math.PI * 1.96);
        ctx.closePath();
        ctx.fillStyle = "#5f4636";
        ctx.fill();
        ctx.beginPath();
        ctx.arc(x, cy, 20.5, Math.PI * 1.08, Math.PI * 1.92);
        ctx.strokeStyle = "#4b4238"; ctx.lineWidth = 3.2; ctx.stroke();
        circle(x - 19, cy + 2, 5, "#4b4238");
        circle(x + 19, cy + 2, 5, "#4b4238");
      } else if (c.id === "qa") {
        ctx.beginPath();
        ctx.arc(x, cy, 18.8, Math.PI * 1.0, Math.PI * 2.0);
        ctx.closePath();
        ctx.fillStyle = "#4f86c6";
        ctx.fill();
        fillRR(x - 17, cy - 6, 34, 6.5, 3, "#3d70ab");
      } else {
        ctx.beginPath();
        ctx.arc(x, cy, 19.2, Math.PI * 0.98, Math.PI * 2.02);
        ctx.closePath();
        ctx.fillStyle = "#e2a53a";
        ctx.fill();
        fillRR(x - 19, cy - 8, 38, 7.5, 3.5, "#f3c467");
      }

      // 안경 (조사원)
      if (c.id === "researcher") {
        circle(x - 7.5, cy + 3, 5.6, "rgba(255,255,255,0.5)", "#5b4a3a", 1.5);
        circle(x + 7.5, cy + 3, 5.6, "rgba(255,255,255,0.5)", "#5b4a3a", 1.5);
        line(x - 2, cy + 3, x + 2, cy + 3, "#5b4a3a", 1.5);
      }

      // 표정
      const sittingCalm = c.pose === "sit" && c.status === "idle";
      const blink = ((t * 1000 + c.seed * 900) % 3900) < 130;
      ctx.fillStyle = "#3f3226";
      if (sittingCalm) {
        // 웃는 눈 (반달)
        ctx.strokeStyle = "#3f3226"; ctx.lineWidth = 1.9;
        [x - 6.5, x + 6.5].forEach((ex) => {
          ctx.beginPath();
          ctx.arc(ex, cy + 3.5, 3.2, Math.PI * 1.1, Math.PI * 1.9);
          ctx.stroke();
        });
      } else if (blink) {
        line(x - 9, cy + 3, x - 4, cy + 3, "#3f3226", 1.9);
        line(x + 4, cy + 3, x + 9, cy + 3, "#3f3226", 1.9);
      } else {
        if (c.id !== "researcher") {
          circle(x - 6.5, cy + 3, 2.2, "#3f3226");
          circle(x + 6.5, cy + 3, 2.2, "#3f3226");
        } else {
          circle(x - 7.5, cy + 3, 2.0, "#3f3226");
          circle(x + 7.5, cy + 3, 2.0, "#3f3226");
        }
        circle(x - 8 + 0.7, cy + 2.2, 0.7, "#fff");
        circle(x + 5 + 0.7, cy + 2.2, 0.7, "#fff");
      }
      // 볼 · 입
      circle(x - 11.5, cy + 8, 3.1, "rgba(240,140,130,0.38)");
      circle(x + 11.5, cy + 8, 3.1, "rgba(240,140,130,0.38)");
      ctx.beginPath();
      ctx.arc(x, cy + 7.2, 4.6, Math.PI * 0.15, Math.PI * 0.85);
      ctx.strokeStyle = "#a45a48";
      ctx.lineWidth = 1.7;
      ctx.stroke();

      // 손 (일하는 중 타이핑 / 휴식 중 커피)
      if (c.status === "working" || c.status === "fixing") {
        const hand = Math.sin(t * (c.status === "fixing" ? 14 : 10) + c.seed) * 2.4;
        ellipse(x - 10, y + 18 + hand, 4.2, 3.4, "#ffe4d0", "rgba(95,60,35,0.25)", 1.2);
        ellipse(x + 10, y + 18 - hand, 4.2, 3.4, "#ffe4d0", "rgba(95,60,35,0.25)", 1.2);
      } else if (c.pose === "sit") {
        // 커피잔 들고 쉬는 중
        const sip = Math.sin(t * 0.7 + c.seed) > 0.88;
        const cupX = sip ? x + 4 : x + 13;
        const cupY = sip ? cy + 10 : y + 10;
        fillRR(cupX - 4.5, cupY - 4, 9, 10, 2.5, "#fffdf8", "#b99a78", 1.3);
        ctx.beginPath();
        ctx.arc(cupX + 5, cupY + 1, 2.6, -Math.PI / 2, Math.PI / 2);
        ctx.strokeStyle = "#b99a78"; ctx.lineWidth = 1.2; ctx.stroke();
        const s = 0.5 + 0.45 * Math.sin(t * 2.4 + c.seed);
        ctx.strokeStyle = `rgba(255,255,255,${s})`;
        ctx.lineWidth = 1.5;
        ctx.beginPath();
        ctx.moveTo(cupX - 1, cupY - 6);
        ctx.quadraticCurveTo(cupX - 4 + Math.sin(t * 3 + c.seed) * 2, cupY - 11, cupX - 1, cupY - 15);
        ctx.stroke();
      }

      // 상태 배지 (머리 옆 작은 원형)
      const bx = x + 17, by = cy - 15;
      if (c.status === "done") {
        circle(bx, by, 8, "#3fb38a", "#fff", 2);
        ctx.strokeStyle = "#fff"; ctx.lineWidth = 2.2;
        ctx.beginPath();
        ctx.moveTo(bx - 3.6, by); ctx.lineTo(bx - 1, by + 2.7); ctx.lineTo(bx + 4, by - 2.8);
        ctx.stroke();
      } else if (c.status === "error") {
        circle(bx, by, 8, "#d9534f", "#fff", 2);
        ctx.fillStyle = "#fff"; ctx.font = '900 12px "Pretendard","Malgun Gothic",sans-serif';
        ctx.textAlign = "center"; ctx.textBaseline = "middle";
        ctx.fillText("!", bx, by + 0.5);
      } else if (c.status === "waiting_approval") {
        circle(bx, by, 8, "#f0b429", "#fff", 2);
        ctx.fillStyle = "#fff"; ctx.font = '900 12px "Pretendard","Malgun Gothic",sans-serif';
        ctx.textAlign = "center"; ctx.textBaseline = "middle";
        ctx.fillText("!", bx, by + 0.5);
      } else if (c.status === "fixing") {
        circle(bx, by, 8, "#ee8a2c", "#fff", 2);
        ctx.strokeStyle = "#fff"; ctx.lineWidth = 2;
        ctx.beginPath();
        ctx.arc(bx, by, 3.6, t * 4, t * 4 + Math.PI * 1.4);
        ctx.stroke();
      }
    }

    // ----------------------------------------------------------- frame loop
    function stepMovement(dt) {
      const speed = 175;
      for (const c of chars) {
        const dx = c.tx - c.x, dy = c.ty - c.y;
        const dist = Math.hypot(dx, dy);
        if (dist > 2.5) {
          const move = Math.min(dist, speed * dt);
          c.x += (dx / dist) * move;
          c.y += (dy / dist) * move;
          c.moving = true;
          c.pose = "walk";
        } else {
          c.x = c.tx; c.y = c.ty;
          c.moving = false;
          c.pose = c.targetPose;
        }
      }
    }

    function updateBadges() {
      if (!wrap || !cssW) return;
      const scaleX = cssW / W, scaleY = cssH / H;
      const rects = [];
      for (const c of chars) {
        const b = badgeEls[c.id];
        if (!b) continue;
        const w = b.offsetWidth || 80;
        const h = b.offsetHeight || 22;
        const headTop = (c.y - 40) * scaleY;
        let x = c.x * scaleX - w / 2;
        let y = headTop - h - 2;
        x = Math.max(3, Math.min(cssW - w - 3, x));
        y = Math.max(2, y);
        rects.push({ id: c.id, el: b, x, y, w, h });
      }
      // 겹침 해결: 좌우로 밀어내고, 그래도 겹치면 위로 쌓기
      for (let iter = 0; iter < 5; iter++) {
        for (let i = 0; i < rects.length; i++) {
          for (let j = i + 1; j < rects.length; j++) {
            const a = rects[i], b = rects[j];
            const ox = Math.min(a.x + a.w, b.x + b.w) - Math.max(a.x, b.x);
            const oy = Math.min(a.y + a.h, b.y + b.h) - Math.max(a.y, b.y);
            if (ox > -3 && oy > -2) {
              const push = (ox + 4) / 2;
              if (a.x + a.w / 2 <= b.x + b.w / 2) { a.x -= push; b.x += push; }
              else { a.x += push; b.x -= push; }
              a.x = Math.max(3, Math.min(cssW - a.w - 3, a.x));
              b.x = Math.max(3, Math.min(cssW - b.w - 3, b.x));
            }
          }
        }
      }
      for (let iter = 0; iter < 3; iter++) {
        for (let i = 0; i < rects.length; i++) {
          for (let j = i + 1; j < rects.length; j++) {
            const a = rects[i], b = rects[j];
            const ox = Math.min(a.x + a.w, b.x + b.w) - Math.max(a.x, b.x);
            const oy = Math.min(a.y + a.h, b.y + b.h) - Math.max(a.y, b.y);
            if (ox > 0 && oy > 0) {
              // cap(하단) 글자를 기준으로 한 배지를 위로 올려 쌓음
              if (a.y + a.h <= b.y + b.h) b.y = Math.max(2, a.y - b.h - 3);
              else a.y = Math.max(2, b.y - a.h - 3);
            }
          }
        }
      }
      for (const r of rects) {
        r.el.style.transform = `translate(${Math.round(r.x)}px, ${Math.round(r.y)}px)`;
      }
    }

    function frame(ts) {
      if (!ctx) return;
      const dt = Math.min(0.05, (ts - lastTs) / 1000 || 0.016);
      lastTs = ts;
      const t = (ts - t0) / 1000;
      stepMovement(dt);

      // 캔버스 초기화 & 스케일
      ctx.setTransform(1, 0, 0, 1, 0, 0);
      ctx.clearRect(0, 0, canvas.width, canvas.height);
      const sx = (cssW / W) * dpr;
      const sy = (cssH / H) * dpr;
      ctx.setTransform(sx, 0, 0, sy, 0, 0);

      drawBackground(t);

      // 사람 (아래쪽에 있는 사람이 위로 그려지게)
      const sorted = [...chars].sort((a, b) => a.y - b.y);
      for (const c of sorted) drawCharacter(c, t);

      updateBadges();
      requestAnimationFrame(frame);
    }

    return { init, syncFromData, resize };
  })();
  window.OFFICE = OFFICE;

  // ======================================================================
  //  BOOT
  // ======================================================================
  function boot() {
    startClock();
    bindEvents();
    try {
      OFFICE.init();
    } catch (e) {
      console.error("office init failed", e);
    }
    loadData();
    setInterval(() => {
      if (!document.hidden) loadData();
    }, 1500);
    document.addEventListener("visibilitychange", () => {
      if (!document.hidden) loadData();
    });
  }

  if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", boot);
  else boot();
})();
