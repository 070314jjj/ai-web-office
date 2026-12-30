# 🏢 한솔 웹스튜디오 — AI 웹 제작 회사 (탑다운 미니 사무실)

AI 직원 **4명**(시장조사원 민수 · 제작자 지윤 · 검수원 현우 · 배포원 서연)이 탑다운 미니 사무실에서 **실제로**
시장조사 → 제작 → 검수(Playwright 실제 브라우저) → 결재 → 배포까지 해내는 1인 웹 스튜디오 시스템입니다.

- 사무실 화면은 **가짜 애니메이션이 아니라** 백엔드가 갱신하는 `state/status.json` · `state/logs.json`을
  1.5초마다 읽어 캐릭터 위치·머리 위 팻말·결재함·로그를 실시간으로 반영합니다.
- 무료 API 멀티 라우팅: **Groq + Google Gemini** (둘 중 하나만 키가 있어도 동작, 실패·한도 초과 시 자동 폴백)
- 하드 리미트: **주 5회 생성(월~금 하루 1회 10:00 KST · 주말 휴무)** / **제작↔검수 최대 3회 재시도**
- 실행 방법 2가지
  1. **내 Windows PC에서 로컬 서버로** (`setup.bat` → `start.bat`)
  2. **PC 없이 무료 GitHub Actions + GitHub Pages로** (24시간 켜 둘 필요 없음 — [아래 안내](#-github-actions--github-pages-무료-클라우드로-돌리기))

---

## ⚡ 3분 만에 시작하기 (Windows PC)

### 1. 준비물
- Python 3.11 이상 — https://www.python.org/downloads/ 에서 설치할 때 **`Add python.exe to PATH` 꼭 체크**
- 무료 API 키 **하나 이상** (둘 다 무료·카드 등록 없음)

| 키 | 발급 주소 | 우선 담당 역할 |
|---|---|---|
| `GEMINI_API_KEY` | https://aistudio.google.com/apikey | 제작자(긴 HTML 생성)·배포원 우선, 막히면 조사원/검수원 폴백 |
| `GROQ_API_KEY` | https://console.groq.com/keys | 시장조사원·검수원 우선, 막히면 제작자 폴백 |

### 2. 압축 풀고 설치
1. `ai-web-office.zip` 압축을 풀어 원하는 폴더에 둡니다. (예: `C:\ai-web-office`)
2. **`setup.bat` 더블클릭** — 가상환경(`.venv`) 생성 → `playwright` 설치 → 검수용 Chromium 설치 → `.env`·`config.json` 자동 생성
3. 열린 메모장에서 **`.env`** 파일에 키를 넣고 저장합니다.

```env
GEMINI_API_KEY=여기에_발급받은_키
GROQ_API_KEY=여기에_발급받은_키
```
> ⚠️ 키를 코드·채팅·스크린샷·zip 파일에 적지 마세요. `.env` 는 `.gitignore` 로 git 에도 올라가지 않습니다.

### 3. 켜기
- **`start.bat` 더블클릭** → 서버가 켜지고 브라우저가 자동으로 `http://localhost:8765` 사장실 화면을 엽니다.
- 사장실에서 **`▶ 지금 1회 실행`** 을 누르면 직원들이 일을 시작합니다.
- 끄려면 검은 콘솔 창에서 `Ctrl+C` 또는 창 닫기.

> API 키가 없으면? 직원들은 대기 상태로 있고, 실행을 누르면 **가짜로 진행하지 않고**
> "API 키가 필요해요" 실제 오류를 배너·`state/status.json`·`state/logs.json`에 기록합니다.

---

## 🖥️ 사장실 대시보드 사용법

| 영역 | 설명 |
|---|---|
| **탑다운 미니 사무실** | 직원 4명이 책상·회의실·휴게실·사장실 앞을 실제 상태에 따라 이동. 머리 위 한 줄 팻말이 항상 표시됩니다. |
| **머리 위 팻말 색상** | 파랑=작업 중 / 주황=QA 피드백 반영(수정) 중 / 보라·노랑=사장님 결재 대기 / 민트=완료 / 빨강=오류 / 회색=휴식·대기 |
| **직원 카드 4개** | 역할·상태·짧은 작업 문구·**배정된 무료 엔진 배지**(`Groq · gpt-oss-120b` / `Gemini · gemini-3.8-flash`) |
| **▶ 지금 1회 실행** | 즉시 1회 파이프라인 실행 (수동 실행도 주 5회 한도에 포함) |
| **주 5회 자동 스케줄** | 월·화·수·목·금 10:00 KST, 토·일 휴무. ON/OFF 토글 |
| **이번 주 생성 한도** | `사용/5` · 남은 횟수 · 초기화 시각(다음 주 월요일 00:00 KST) |
| **배포 방식** | 기본값 `사장 승인 후 배포(안전)` · 토글로 `검수 통과 즉시 자동 배포` 선택 |
| **🔎 시장조사 리포트** | 후보 5~7개의 **100점 채점표**(수요 30 · 경쟁 25 · 실용·광고 25 · 스팸 안전 20), 선정 이유, 리스크, 탈락 사유 |
| **📥 대표실 결재함** | 검수 통과 사이트의 미리보기 링크 · 검수 리포트 · 재시도 횟수 · **`승인 후 배포`** 버튼 |
| **🌐 완성된 사이트** | 배포된 사이트 링크 · sitemap · Search Console/IndexNow 안내 |
| **🚧 보류함** | 최대 3회 재시도 후에도 통과하지 못한 안건(무한 루프 없이 멈춤) |
| **📜 실시간 로그** | 직원별 실제 작업 로그 (수집 → 중복 제거 → 후보 기획 → 점수 평가 → 최종 선정 → 제작 → 검수 → 배포) |

---

## 🧠 직원 4명 & 파이프라인

1. **시장조사원 민수 (research)** — 심층 다단계 시장조사
   - **수집**: Google Trends RSS(KR) + 네이버 자동완성 + Google 자동완성 + 씨드 카테고리(계산기/변환기/체크리스트/일정·D-day/생활 유틸리티)
   - **중복 제거**: `output/` 폴더 · `state/history.json` 의 제목·슬러그·키워드와 겹치면 제외
   - **후보 기획(1차 Gemini/Groq)**: 후보 5~7개 기획안 (타깃 유저·문제·핵심 기능·예상 검색어)
   - **점수 평가(2차)**: 검색 수요 30 / 낮은 경쟁도 25 / 웹툴 실용성·재방문·광고 적합성 25 / 구글 스팸 안전성 20 = 100점 + 장점·리스크·탈락 사유
   - **최종 선정** 후 리포트 저장: `state/research_latest.json`, `state/research_reports/{시각}-{slug}.json`
2. **제작자 지윤 (build)** — Gemini 우선(실패 시 Groq 자동 폴백)으로 **단일 HTML 파일**(인라인 CSS/JS, 외부 CDN 없음, 모바일 반응형) 생성. 재작업 시 QA 불합격 사유를 프롬프트에 그대로 넣어 수정.
3. **검수원 현우 (qa)** — **Playwright 헤드리스 Chromium으로 실제로 열어서**
   - 콘솔 에러 0건 · JS 예외 0건
   - 버튼 클릭/입력 후 화면(DOM) 실제 변화 (동작 안 하는 버튼 불합격)
   - 390px 모바일 · 1280px 데스크톱 가로 스크롤 없음
   - title 길이 · meta description · viewport · lang=ko · 외부 의존 없음 · h1 · 본문 분량
   - **불합격 시 사유를 붙여 제작자에게 반송 (최대 3회 재시도 → 초과 시 `manual_review` 보류)**
   - Playwright가 없으면 정적 검수 fallback (리포트에 명시)
4. **배포원 서연 (publish)** — 통과 시 `output/{slug}/` 저장 + `robots.txt` · `sitemap.xml`(사이트별·전체) 생성 + GitHub 푸시(설정 시) + IndexNow 제출(키 설정 시) + Search Console 제출 안내 기록
   - 기본은 **사장 승인 후 배포**. 승인 전에는 `preview/{slug}/` 로 미리보기만 제공.

### 무료 엔진 라우팅 (`pipeline/llm.py`)
- `researcher`, `qa` → **Groq 우선** (`openai/gpt-oss-120b`, 실패/한도 초과 시 `openai/gpt-oss-20b` → Gemini 폴백)
- `builder`, `publisher` → **Gemini 우선** (`gemini-3.8-flash`, 404 시 `gemini-3.6-flash` → `gemini-3.5-flash-lite` → Groq 폴백)
- 키가 하나만 있어도 자동으로 그 키로 모든 역할 동작. `GEMINI_MODEL` / `GROQ_MODEL` 환경변수로 모델 변경 가능.
- *(2026-12-30 공식 문서 기준: `gemini-2.5-flash` 는 deprecated → `gemini-3.5-flash-lite` 로 자동 라우팅. 무료 Flash 모델 `gemini-3.8-flash` 가용성·Groq `openai/gpt-oss-120b` 가용성 실확인 완료)*

### 하드 리미트
- `max_per_week: 5` — `state/quota.json` 에 주간 카운트 영속 저장 (월요일 00:00 KST 초기화, 수동·CI 실행 모두 포함)
- `max_retries: 3` — 제작→검수 최대 3회 **재시도**(최초 1회 + 재시도 3회 = 최대 4회 시도). 초과 시 `manual_review` 로 멈추고 무한 루프 금지
- 스케줄: **월~금 매일 1회 10:00 KST** (`0 1 * * 1-5` UTC · 토·일 휴무)

---

## ☁️ GitHub Actions + GitHub Pages (무료 클라우드로 돌리기)

PC를 24시간 켜 둘 필요 없이, **GitHub Actions(무료)** 가 정해진 시간에 AI 직원을 실행하고 결과를 **GitHub Pages(무료)** 로 보여 줍니다.

### 준비 (저장소는 공개 public 권장 — Actions 무료 무제한)

1. GitHub에서 새 저장소를 만듭니다. (예: `ai-web-office`)
2. 이 폴더(`ai-web-office/`)를 저장소 루트로 올립니다. (`.env` 는 `.gitignore` 로 절대 올라가지 않음)

```bash
cd ai-web-office
git init
git add .
git commit -m "init: AI 웹 제작 회사"
git branch -M main
git remote add origin https://github.com/<아이디>/<저장소>.git
git push -u origin main
```

3. **Secrets 등록**: 저장소 → `Settings` → `Secrets and variables` → `Actions` → `New repository secret`
   - `GEMINI_API_KEY` = Google AI Studio 키
   - `GROQ_API_KEY` = Groq 키
4. **Pages 켜기**: 저장소 → `Settings` → `Pages` → `Build and deployment` → **Source: `GitHub Actions`**
5. **수동 1회 실행**: `Actions` 탭 → `AI 웹 제작 회사 — 주 5회 자동 실행 (월~금 10:00 KST)` → `Run workflow`
6. 1~3분 뒤 사장실 화면이 열립니다:
   `https://<아이디>.github.io/<저장소>/`

### 워크플로가 하는 일 (`.github/workflows/ai-office.yml`)
1. `ubuntu-latest` 체크아웃 → Python 3.12 → `playwright` + Chromium 설치
2. `python run_once.py --mode=ci` — 시장조사 → 제작 → Playwright 검수(최대 3회 재시도) → 통과 시 자동으로 `output/{slug}/`·`state/*`·`docs/` 갱신
3. `state/` · `output/` · `docs/` 변경분을 자동 `git commit & push`
4. `docs/` 를 `actions/upload-pages-artifact` → `actions/deploy-pages` 로 GitHub Pages 배포
- 스케줄: `cron: '0 1 * * 1-5'` (월~금 01:00 UTC = **10:00 KST**, 주말 휴무). GitHub cron 은 몇 분 지연될 수 있습니다.
- API 키는 **`${{ secrets.GEMINI_API_KEY }}` · `${{ secrets.GROQ_API_KEY }}`** 로만 주입되며 코드·로그·파일에 기록되지 않습니다.
- `Run workflow` 입력값 `auto_deploy` 를 끄면 통과해도 배포하지 않고 `결재 대기` 상태로만 기록합니다.

### GitHub Pages 모드에서 사장실 화면
- `docs/` 안에 `index.html`, `styles.css`, `app.js`, `state/`, `output/`, `preview/` 가 함께 배포되어 **서버 없이 그대로 동작**합니다.
- `app.js` 는 `/api/status` 가 없으면 자동으로 **상대 경로** `./state/status.json`, `./state/logs.json`, `./state/quota.json`, `./state/public_config.json` 을 읽습니다(dual-mode).
- GitHub Pages 모드에서는 `▶ 지금 1회 실행` 버튼이 **`▶ GitHub Actions에서 지금 1회 실행`** 링크로 바뀌고, 스케줄·배포 토글은 Actions cron 설정을 따릅니다.

### (선택) 로컬 PC에서 GitHub 저장소로 직접 푸시하기
`config.json` 에서:
```json
"deploy": {
  "auto_deploy": false,
  "github": { "enabled": true, "repo_dir": "", "remote": "origin", "branch": "main", "pages_base_url": "https://아이디.github.io/저장소/" },
  "indexnow_key": ""
}
```
- `repo_dir` 가 비어 있으면 `output/` 폴더 자체를 git 저장소로 사용합니다. (`output` 에서 `git init` → `git remote add origin ...` → `git push -u origin main`)
- `repo_dir` 에 다른 저장소 경로를 적으면 배포 시 그 폴더로 `output/` 내용을 동기화하고 커밋·푸시합니다.
- `indexnow_key` (선택): Bing·Naver 등에 새 사이트를 자동 제출(IndexNow). 키는 공개 확인 토큰입니다.

---

## 🗂️ 폴더 구조

```
ai-web-office/
├─ server.py                 로컬 HTTP 서버 + API + 백그라운드 스케줄러
├─ run_once.py               1회 실행 CLI (GitHub Actions: --mode=ci)
├─ sync_docs.py              docs/ 정적 폴더 수동 동기화
├─ setup.bat / start.bat     Windows 더블클릭 설치/실행
├─ config.example.json       설정 예시 → 첫 실행 시 config.json 자동 생성
├─ .env.example              API 키 입력 예시 (.env 로 복사해 사용, 키는 절대 커밋 금지)
├─ requirements.txt          playwright 하나만
├─ .github/workflows/ai-office.yml   GitHub Actions (월~금 10:00 KST · 수동 실행 · Pages 배포)
├─ pipeline/
│  ├─ config.py              설정/.env 로더 (키는 환경변수로만)
│  ├─ llm.py                 무료 API 멀티 라우팅 (Groq ↔ Gemini 자동 폴백)
│  ├─ gemini.py              Gemini REST (urllib)
│  ├─ researcher.py          심층 시장조사 (수집→중복제거→기획→채점→선정→리포트)
│  ├─ builder.py             단일 HTML 웹툴 생성 (+ QA 피드백 반영)
│  ├─ qa.py                  Playwright 실검수 + 정적 fallback
│  ├─ publisher.py           output/{slug}/ · robots.txt · sitemap.xml · git push · IndexNow
│  ├─ orchestrator.py        전체 파이프라인·재시도·결재·배포
│  ├─ docs_sync.py           docs/ 정적 배포 폴더 동기화
│  ├─ public_info.py         UI용 공개 정보(키 노출 없음)
│  └─ store.py               state/*.json 영속 저장
├─ web/                      사장실 대시보드 (index.html · styles.css · app.js)
├─ state/                    status.json · logs.json · quota.json · schedule.json · history.json · research_latest.json
├─ output/                   배포된 완성 사이트 {slug}/ + sitemap.xml + robots.txt
├─ docs/                     GitHub Pages 정적 배포본 (web + state + output + preview)
└─ tests/                    QA·파이프라인 단위 테스트
```

### API 엔드포인트 (로컬 서버)
| 메서드 | 경로 | 설명 |
|---|---|---|
| GET | `/api/status` | 상태·로그·설정·쿼터·스케줄 한 번에 |
| GET | `/api/config` | 공개 설정(키 설정 여부·모델 배정·배포 설정) |
| POST | `/api/run-once` | 지금 1회 실행 |
| POST | `/api/approve` | `{"slug": "..."}` 결재함 승인 후 배포 |
| POST | `/api/toggle-schedule` | `{"enabled": true/false}` (생략 시 토글) |
| POST | `/api/config` | `{"auto_deploy": true/false}` |
| GET | `/output/{slug}/`, `/preview/{slug}/` | 완성 사이트 · 검수 통과 후보 미리보기 |

---

## 🧪 검증 · 테스트

```bash
# 문법 검사
python -m py_compile server.py run_once.py sync_docs.py pipeline/*.py

# QA 단위 테스트 (정상 HTML 통과 / 오류 HTML 불합격 / 모바일 넘침 불합격 / 파이프라인 재시도·보류·쿼터·라우팅)
python -m unittest discover -s tests -v

# CLI 1회 실행 (로컬 설정대로)
python run_once.py --mode=local

# docs/ 수동 동기화
python sync_docs.py
```

---

## 🛟 문제 해결

| 증상 | 해결 |
|---|---|
| "API 키가 필요해요" 배너 | `.env`(로컬) 또는 GitHub Secrets(Actions)에 `GEMINI_API_KEY` / `GROQ_API_KEY` 중 하나 이상 입력 후 재시작 |
| 429 한도 초과 | 자동으로 다른 무료 엔진으로 폴백됩니다. 둘 다 막히면 잠시 뒤 다시 실행 (로그·상태에 원인 기록) |
| 검수에서 계속 불합격 → 보류함 | 결재함/보류함의 마지막 검수 리포트에서 실패 항목 확인. 주제를 바꾸거나 수동으로 HTML을 다듬으세요 |
| Playwright 미설치 | `setup.bat` 을 다시 실행하거나 `.venv\Scripts\python -m playwright install chromium`. 없으면 정적 검수로 동작(리포트에 명시) |
| 포트 8765 사용 중 | `python server.py --port 8766` |
| GitHub Pages 404 | Settings → Pages → Source 가 **GitHub Actions** 인지, Actions 실행이 성공했는지 확인 |
| Actions `configure-pages` 실패 | Pages 가 아직 켜지지 않았습니다. Settings → Pages → Source: GitHub Actions 로 한 번 켜 주세요 |
| Actions 실행이 몇 분 늦음 | GitHub cron 은 무료 러너 혼잡 시 지연될 수 있습니다(정상) |
| `output/` 로컬 푸시 실패 | `config.json` 의 `deploy.github.enabled` 와 git 원격/브랜치 확인. 실패 사유는 `state/logs.json` 에 기록 |

## 🔐 보안 메모
- `GEMINI_API_KEY` · `GROQ_API_KEY` 는 `.env` 또는 GitHub Secrets 에서만 읽고, **코드·로그·상태 파일·스크린샷·zip 어디에도 저장하지 않습니다.**
- `.env` 는 `.gitignore` 로 제외되어 git / GitHub 에 올라가지 않습니다.
- `state/*.json`, `docs/state/public_config.json` 에는 키 값이 아니라 "설정됨 여부"만 기록됩니다.
- IndexNow 키(`deploy.indexnow_key`)는 검색엔진 소유 확인용 공개 토큰입니다(비밀키 아님).
