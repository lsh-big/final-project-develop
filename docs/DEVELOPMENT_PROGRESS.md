# dayribbon 개발 진행 기록

> `docs/DEVELOPMENT_PLAN.md`의 20단계 계획을 추적합니다.
> 작업자는 매 단계 종료 시 이 문서를 즉시 갱신합니다.

## 전체 진행률

- 완료: 20 / 20단계 — 이후 Phase A~E(정식 전환)는 `DEVELOPMENT_PLAN.md` 참조

## 완료된 단계 (1~15)

| 단계 | 내용 | 검증 |
|---|---|---|
| 1 | 데모 프로젝트 구조·독립 환경 | 폴더/스크립트/문서 생성 완료 |
| 2 | DB 스키마·모델 | 18 테이블, startup create_all |
| 3 | 데모 데이터 시드 | 24개월 재무/시계열/뉴스/분석/보고서/결정·조치 |
| 4 | 인증·권한 | 로그인 토큰, 4역할, 쓰기 API 403 확인 |
| 5 | 조회 API | 대시보드·뉴스·금융·기업·사용자 정상 |
| 6 | 업로드 | CSV/Excel 검증·upsert·자동분석 트리거 |
| 7 | 규칙 분석 엔진 | 3영역 결과 생성·검토 상태·면책 명시 |
| 8 | 시뮬레이션 | 변수→영향·등급·가정 명시 실측 |
| 9 | 자동 분석·알림 | 업로드/이벤트/스케줄 트리거, 중복 알림 차단 |
| 10 | 의사결정·후속조치 | 생성/변경/이력/분석 상태 연동 |
| 11 | 보고서·PDF | 한글 PDF 생성·다운로드 실측 |
| 12 | 감사 로그 | 자동 기록·읽기 전용·필터 |
| 13 | 프론트엔드 | 13 라우트 전체 실데이터 렌더링 확인 |
| 14 | 스크립트·README | setup/start/stop ps1·sh, README |
| 15 | 통합 검증 | `fmtDate` 누락·`Card` props·`get_current_user` 누락 수정 |

## 진행 중 — 이번 세션 작업 범위 (16~19)

| 단계 | 항목 | 진행 |
|---|---|---|
| 16 | AGENTS.md, DEVELOPMENT_PLAN.md, 본 문서 | ✅ 완료 |
| 17 | pytest API 테스트 코드 22건 (전체 통과) | ✅ 완료 |
| 18 | 토큰 해시 저장, 로그인 실패 잠금, 업로드 용량 제한 | ✅ 완료 |
| 19 | "분석 완료"·주간 요약 알림 발행, 제품/거래처/원자재 CRUD | ✅ 완료 (업로드 미리보기 2단계는 단계 20으로 이월) |

## 미완료·알려진 한계 (정식 전환 대상)

- 실제 뉴스·금융 데이터 수집(외부 API) — 시드 데이터 사용 중
- LLM 기반 분석 — 규칙 기반 엔진으로 동작 중(화면에 명시)
- 실제 이메일/카카오 발송 — 발송 대기 큐만
- TiDB 전환 — SQLite 사용 중(ORM 분리로 대비)
- 온보딩(회원가입·기업생성·초대)
- ERP 연동 — 별도 프로젝트, 계약만 정의 예정
- PDF/OCR 업로드 — 당시 미구현. 현재 월별 손익계산서 텍스트 PDF 지원, 스캔본 OCR은 후속 범위
- 업로드 미리보기 2단계 플로우 — 단계 20으로 이월
- 멀티 워커 스케줄러 안전성(APScheduler/잡스토어)
- 배포 구성(Dockerfile/CI) — 없음

## 작업 이력

- 2026-11-25 (1차): 단계 1~15 완료 — 데모 전체 구현·검증·커밋
- 2026-11-25 (2차): 대시보드 `fmtDate` 누락·`Card` props·`demo_events` import 누락 수정 + `ErrorBoundary` 추가 + 전환 분석 보고서 작성
- 2026-11-25 (3차): 단계 16~19 진행 — 개발 문서 체계·테스트·보안·기능 보완

---

## 2026-11-25 (3차) 작업 상세 — 단계 16~19

### 완료 사항
- **문서 체계(16)**: `AGENTS.md`, `docs/DEVELOPMENT_PLAN.md`(20단계), `DEVELOPMENT_PROGRESS.md` 신설
- **테스트(17)**: `backend/tests/` pytest 22건 구축 — 인증/권한/재무CRUD/제품·거래처·원자재CRUD/업로드(검증·용량제한)/대시보드/알림설정/주간요약/감사로그/시뮬레이션. **전체 통과(22/22)**
- **보안(18)**:
  - 토큰 해시 저장(`hash_token` — DB 유출 시 원문 복원 불가), 로그인·me·logout 모두 해시 조회로 전환
  - 로그인 실패 5회 → 15분 잠금(429, 인메모리)
  - 업로드 20MB 용량 제한(413)
- **기능(19)**:
  - 알림 설정 게이팅 실제 적용: `risk_alert`/`important_news`/`kpi_change`/`analysis_done` 플래그가 알림 발행을 제어
  - "분석 완료" 알림 발행(`run_pipeline`), "주간 요약" 알림(`weekly_summary` + 스케줄러 연동, 7일 중복 차단)
  - 제품/거래처/원자재 CRUD API(`/api/financial/records/{kind}` 목록·upsert·삭제)
  - 프론트엔드 `InternalData` 페이지에 "제품·거래처·원자재" 탭 신설(직접 입력·목록·삭제)
- 프론트엔드 빌드 검증 통과(646 모듈, dist-verify 출력)

### 주의/미해결
- `frontend/dist` 폴더에 ACL 손상(삭제 불가) — 빌드 산출물이라 동작 무관, `--outDir`로 우회 검증. 환경 문제로 추후 OS 재부팅/관리자 권한 필요 가능성 있음
- `requirements.txt`에 pytest·httpx 추가됨 (테스트 의존성)
- 기존 세션 토큰은 해시 적용으로 무효화 — 재로그인 필요
- 업로드 "미리보기 2단계" 플로우는 다음 단계(20)로 이월

---

## 2026-11-25 (4차) 작업 상세 — 단계 20 (정식 전환 준비)

### 완료 사항
- **환경변수화**: `VITE_API_BASE`로 API 베이스 주소 분리(빌드 후 직접 호출 지원), `TOKEN_TTL_HOURS`·`DEMO_EVENTS_ENABLED` env화
- **보안 정리**: 미사용 하드코딩 `SECRET_KEY` 제거(코드에서 실제 미사용 확인 후 삭제)
- **데모 라우터 격리**: `demo_events` 라우터를 `DEMO_EVENTS_ENABLED` 플래그로 게이트 — 실서비스에서 0 설정 시 노출 차단
- **LLM 인터페이스**: `services/llm_provider.py` — `run_analysis()` 진입점(LLM 우선·실패 시 규칙 엔진 폴백), 파이프라인·스케줄러 모두 이 경로로 통일. env: `LLM_API_KEY`/`LLM_BASE_URL`/`LLM_MODEL`
- **수집 어댑터 골격**: `services/collectors/` — `Collector`/`CollectorResult` 공통 인터페이스 + EXIM 환율·ECOS 금리·뉴스 스텁(API 키 미설정 시 `enabled=False`, Phase B에서 실구현)
- **업로드 미리보기 2단계**: `POST /api/financial/upload/preview`(검증만, 저장 없음) + `_prepare_df`로 검증 로직 공유 + 프론트 "1.미리보기 → 2.업로드 확정" 플로우(상위 10행·경고 표시)
- **배포 구성**: `backend/Dockerfile`, `frontend/Dockerfile`(nginx + `/api` 프록시), `nginx.conf`, `docker-compose.yml`, `.dockerignore`
- **TiDB 대비**: `.env.example`에 `mysql+pymysql://` 예시·수집/LLM 키 문서화, requirements에 pymysql·alembic 주석 추가

### 검증
- pytest **23/23 통과** (미리보기 비저장 검증 테스트 추가)
- 프론트엔드 빌드 통과 (dist-verify 출력 후 삭제)

### 20단계 계획 전체 완료
- 1~15 데모 구현, 16 문서 체계, 17 테스트, 18 보안, 19 기능 보완, 20 전환 준비
- 이후 작업은 `DEVELOPMENT_PLAN.md`의 Phase A~E(정식 전환)로 진행

---

# 정식 전환 작업 기록 (dayribbon 정식 프로젝트)

> 원본 데모 `dayribbon-bi-demo` 보존, 정식 프로젝트 `dayribbon`에서 진행.
> 20단계 데모 계획과 별개 번호: 전환 단계 A~E (`PRODUCTION_PLAN_A.md`)

## 2026-11-25 — 전환 단계 A: 기반 시스템 구축 [완료]

### 환경 분리
- 정식 프로젝트: `E:\송성근(심화)\dayribbon\dayribbon` (독립 git, main 브랜치)
- 원본 데모 `dayribbon-bi-demo` 미수정 보존, ERP 프로젝트 무수정
- E: 드라이브 여유공간 0으로 백엔드 venv는 `C:\venvs\dayribbon`에 설치
  (테스트 명령: `C:/venvs/dayribbon/Scripts/python.exe -m pytest tests`)
- 프론트 빌드 검증은 `C:\dayribbon-build` 작업공간(node_modules junction)에서 수행

### DB (TiDB 준비)
- `pymysql`·`alembic` 의존성 실제 추가(requirements.txt)
- `database.py`: 비-sqlite 시 pool_size/pool_recycle/pool_pre_ping, `DB_SSL_CA` TLS
- `GET /api/health/db` — SELECT 1 기반 연결 상태 API
- `APP_ENV=production` 시 DATABASE_URL 미설정·sqlite 지정이면 RuntimeError로 시작 거부
- production 기본값: SEED_DEMO·DEMO_EVENTS_ENABLED 자동 비활성
- Alembic 초기화 + 최초 마이그레이션 `033a6f74f669 initial schema` (22테이블)
  — upgrade→downgrade→upgrade SQLite 검증 통과. TiDB 실접속은 접속 정보 대기(외부 설정)
- 금액 컬럼 Float 유지 결정: float64 유효자릿수(~15자리)가 현재 규모(조 단위 원화)에 충분.
  Decimal(Numeric(20,2)) 전환은 데이터 규모 확대 시 별도 마이그레이션으로 검토

### 인증
- POST /api/auth/register (이메일 중복 409, 비밀번호 min 8, 기업 미소속 생성)
- POST /api/auth/change-password (현재 비밀번호 검증, 기존 세션 전체 무효화)
- POST /api/auth/password-reset/request + /confirm (해시 토큰·1회용·1시간 만료,
  이메일 미연동으로 데모 토큰 응답 포함 — 발송 연동 시 제거)
- 기존 유지: 토큰 해시 저장·만료·로그아웃 무효화·로그인 5회 잠금

### 워크스페이스·권한
- memberships 테이블 (user↔company M:N, 유니크 제약)
- users.company_id → 활성 기업 포인터(nullable, 회원가입 직후 NULL)
- Company 모델 데모 기본값 제거 — 신규 기업 빈 상태 시작
- POST /api/companies (기업 등록 → OWNER 소속·알림설정 생성, 데모 데이터 미생성)
- GET /api/companies/mine, POST /api/companies/select (소속 검증 필수)
- company_invites: 생성(ADMIN+, OWNER 초대 불가)·목록·취소·수락(이메일 일치 검증)·만료
- PUT /api/users/{id} OWNER 보호(OWNER 변경·부여는 OWNER만), DELETE 접근 해제
- require_write에 소속 기업 필수 가드, 감사로그 company_id NULL 안전 처리

### 프론트엔드
- Signup.jsx, Onboarding.jsx (기업 등록·초대 수락·소속 기업 선택)
- RequireAuth: company_id 없으면 /onboarding 리다이렉트
- Login: /api/health mode 기반 데모 계정 표시(운영에서 미노출), 회원가입 링크
- Settings 사용자 탭: 워크스페이스 전환·초대 생성/목록/취소·권한 변경·접근 해제

### 테스트·검증
- pytest 39/39 통과 (회귀 23 + 신규 16: 가입·중복·기업등록·OWNER·초대수락/만료/취소/
  이메일 불일치·ADMIN 상승 차단·교차기업 격리·접근해제·미소속 쓰기 차단·
  비밀번호 변경/재설정·health/db·소속검증)
- 프론트엔드 vite build 통과 (C: 작업공간에서 검증)
- 운영 안전장치 검증: prod+mysql → 데모 차단 / prod+URL 없음 → 시작 거부

### 미완료·외부 설정 대기
- TiDB 실제 접속 검증 — 접속 정보 필요 (DATABASE_URL, DB_SSL_CA)
- 이메일 발송 모듈 — 초대/재설정 토큰 현재 응답 반환 방식
- TiDB 타겟 마이그레이션 실환경 적용
- 프론트엔드 로컬 실행 — E: 드라이브 공간 확보 후 node_modules 설치 필요

---

## 복구·다중 PC 환경 구축 (전환 A 이후 점검 작업)

- E: 드라이브 용량 부족(0바이트)으로 C:에서 수행했던 작업물과 USB 원본을 전수 비교
- `diff -r` 결과 C:\dayribbon-build 소스 = USB 소스 완전 동일 → 누락 소스 없음
- git 이력 2커밋(bfa3b78, 7c77401) 및 전환 A 산출물 전체 USB 보존 확인
- C:에만 있던 인증 정보·중요 파일 없음 확인
- `.gitignore`에 `.env`·`*.pem`·`*.key`·`secrets/` 추가 (인증 정보는 USB 보관·Git 미포함)
- 개발용 `.env`를 프로젝트 루트에 생성 — 실제 키 확보 시 여기에만 기록
- 다중 PC 규칙 확정: USB=소스·git·문서·인증파일, 각 PC=venv·node_modules·빌드 산출물
- 재검증: pytest 39/39 통과, vite build 통과, uvicorn 실기동 + 회원가입/로그인/health-db 실API 확인, vite dev 서빙 + /api 프록시 확인
- 주의: 이 PC의 venv는 `C:\venvs\dayribbon`, 프론트 빌드 작업공간은 `C:\dayribbon-build` (node_modules junction). 다른 PC에서는 각자 `python -m venv` + `npm install` 수행

---

## 정식 전환 단계 B — 실제 데이터 수집 (완료)

### 환경 보완 (전환 B 사전 작업)
- `scripts/sync-local.ps1`/`sync-local.sh`: USB→PC 로컬 작업공간 미러링 (robocopy/rsync).
  .env·*.pem·*.key·secrets/·.git·node_modules·venv·dist·runtime·data 제외 — 민감정보 로컬 복제 차단
- `scripts/check-secrets.ps1`/`.sh`: 민감정보 Git 추적 검사 (git ls-files 스캔)
- `setup.ps1`/`setup.sh`: 동기화→로컬 venv 생성→pip install→npm install 자동화
- `start.ps1`/`stop.ps1`/`start.sh`/`stop.sh`: 로컬 작업공간(`DAYRIBBON_LOCAL`, 기본 C:\dayribbon-build / ~/dayribbon-local)에서 실행하도록 갱신 — 드라이브 문자 무의존(스크립트 위치 기준)
- `.env` USB 보관·Git 미추적·동기화 제외 확인

### 수집기 실구현 (services/collectors/)
- `base.py`: `get_json`/`get_text` HTTP 헬퍼(httpx, 타임아웃·에러 래핑) + Collector 프로토콜
- `EximFxCollector`: 수출입은행 환율 API 실호출 — USD/JPY(100)/EUR/CNH → USD_KRW 등 시계열. EXIM_API_KEY 필요
- `EcosRateCollector`: 한국은행 ECOS StatisticSearch — 기준금리(722Y001/010100000) 월 시계열. ECOS_API_KEY 필요
- `NewsCollector`(news_stub.py): RSS 피드 수집 — API 키 불필요, NEWS_RSS_URLS 다중 피드, xml.etree 파싱, 제목·요약·링크만 저장(원문 전재 없음)

### 수집 서비스 (services/collection_service.py)
- 기업별 저장: 수집 1회 → 모든 기업에 복제 저장(기존 company_id 조회 모델 유지)
- 중복 차단: MarketSeries (company_id, series_key, month) 유니크 upsert, NewsItem link/제목 dedup
- 뉴스 분류: 키워드 기반 카테고리(환율/금리/공급망/원자재/수출입)·감성·기업 프로필 관련도 점수
- 출처 표기: source 필드 + link, 실수집은 is_demo=False — 감사로그 collection.run 기록

### 연동
- `GET /api/collection/status`, `POST /api/collection/run` (ADMIN+) — routers/collection.py
- 스케줄러: COLLECT_INTERVAL_SEC(기본 6h)마다 활성 수집기 전 기업 수집
- 프론트: Settings "데이터 수집" 탭(수집기 상태·수집 현황·수동 실행), 뉴스 상세에 실수집 배지+원문 링크
- 모델: NewsItem.link 추가, MarketSeries 유니크 제약 — 마이그레이션 9a0e03dfc4e4 (upgrade/downgrade 검증)

### 검증
- pytest 52/52 통과 (신규 13: EXIM/ECOS/RSS 파싱·비활성·upsert·dedup·격리·API 권한)
- 실기동 검증: RSS 뉴스 30건 실수집(is_demo=False, 실제 언론사 출처), 재실행 중복 0건

### 외부 설정 대기
- EXIM_API_KEY — 환율 실수집 (구현 완료·키 대기)
- ECOS_API_KEY — 기준금리 실수집 (구현 완료·키 대기)
- NEWS_API_KEY — 검색 API 뉴스 보강 (RSS로 기본 동작 중)

---

## 2026-11-26 — 내부 데이터 관리 개선 [완료]

- 기준 월별로 월별 재무·제품별 실적·거래처별 실적·원자재 구매의 등록 현황과 데이터를 조회한다. 쓰기 권한이 있으면 직접 입력·수정·삭제 및 파일 업로드를 할 수 있다.
- Excel·CSV 미리보기에서 신규·갱신·변경 없음·오류 건수와 기존 값·변경 값을 표시한다. 필수값·연월·수치 오류와 내용이 다른 중복 식별값은 등록을 차단한다. 미리보기 이후 반영 대상이 바뀌면 다시 검증해야 한다.
- 등록 시각·방식과 업로드 처리 건수를 저장한다. 마이그레이션 `73d981a79ff2` 적용 후 기존 데이터의 출처와 처리 건수는 원래 기록을 기준으로 비워 둔다.
- 검증 완료 범위는 pytest 54개, Vite 운영 빌드, SQLite 마이그레이션 적용·되돌리기·재적용, Edge 업로드 미리보기와 Excel 양식 응답이다. 기존 로컬 데모 DB도 백업 후 마이그레이션했다.

## 2026-11-26 — 내부 데이터 단위·매출 대사·변경 이력 [완료]

- 입력 화면과 Excel 양식에 원화 환산 구매 금액, 결제 통화, 월평균 원/달러 환율을 명시했다. Excel의 입력 안내 시트에 단위와 필수 여부를 표시하고 이전 영문·한글 헤더도 인식한다.
- 월별 총매출과 거래처 합계를 원 단위로 비교한다. 전체 거래처 등록을 표시한 달에만 차이를 불일치로 구분하며 확인 범위는 월별로 저장한다.
- 직접 등록·수정·삭제와 파일 업로드로 바뀐 항목의 이전 값과 이후 값을 기록한다. 변경 이력은 기업과 기준 월에 따라 조회하며, 마이그레이션 `c38fe0b91da4`부터 기록한다.
- pytest 56개, Vite 운영 빌드, SQLite 마이그레이션 적용·되돌리기·재적용을 검증했다.
- 차입금과 외화 결제예정 정보의 등록·조회는 아래 작업에서 구현했다. 분석 연동은 후속 범위다.

### 매출 대사 화면 사용성 개선 [완료]

- 매출 대사 결과에서 기준 월을 유지한 채 월별 재무 또는 거래처 데이터 표로 이동한다. 이동 시 표 제목에 키보드 포커스를 둔다.
- 등록 현황 카드는 등록 건수나 미등록을 표시한다. 거래처 집계 범위와 합계 일치 여부는 매출 대사 영역에서 확인한다.

## 2026-11-26 — 외화 결제예정·차입금 현황·월별 마감 [완료]

- 외화 결제예정은 예정일로 조회하고, 기본 기간은 한국 시간 기준 오늘부터 30일이다. 통화별 수취·지급·순수취 예정액을 표시하고 완료 건은 예정 집계에서 제외한다.
- 차입금 현황은 차입 식별자별로 조회일과 같거나 이전에 등록된 최신 잔액을 조회한다. 같은 차입 식별자와 기준일 조합은 한 건만 저장한다. 변동금리의 다음 재산정일과 임박한 일정을 표시한다.
- 월별 마감은 기존 네 가지 데이터 현황과 거래처 매출 대사 결과를 확인자·시각·메모와 함께 저장한다. 입력 값과 대사 범위가 바뀐 항목을 재확인 대상으로 표시하고, 확인 중 값이 달라지면 최신 체크리스트를 요구한다.
- 최초 범위는 직접 입력·조회다. 외화 금액은 통화 단위 그대로 집계하며, 환율 변환 및 위험 시뮬레이션 자동 연결은 후속 범위다. 기존 데모 DB는 백업한 뒤 리비전 `e74a0d5c19b2`로 갱신했다.
- 백엔드 테스트 59개, Vite 운영 빌드와 SQLite 마이그레이션 적용·되돌리기·재적용을 검증했다. Edge에서 세 탭과 각 조회 기준을 확인했다.

## 2026-11-30 — 내부 실적 입력·업로드 검증 [완료]

- 미리보기와 확정은 동일한 multipart `data_kind`를 사용한다. 기존 쿼리 방식과 월별 재무 기본값을 지원하며 두 위치의 유형이 충돌하면 요청을 거부한다. 월별 재무·제품별 실적·거래처별 실적·원자재 구매 양식은 입력 시트, 필수 열 안내, 데모 예시 시트를 제공한다.
- 직접 입력과 Excel(.xlsx)·CSV(UTF-8/CP949)는 유효한 연월, 필수 명칭, 유한한 금액을 공통 기준으로 검증한다. 0과 영업손실을 허용하며 빈 선택 항목은 기존 값을 유지한다. CSV의 인용된 줄바꿈 뒤에도 원본 행 번호를 표시한다.
- 미리보기에는 전체 행 수, 신규·갱신·변경 없음·오류 건수와 최대 10개의 검증 통과 행을 표시한다. 같은 내용의 중복 행은 전체에 포함하고 저장 건수에서는 제외한다. 충돌 중복이나 필수값 오류가 있으면 전체 등록을 차단한다.
- 확정 시 파일과 저장 대상을 다시 검증하고, 파일 내용이나 반영 대상이 바뀌면 미리보기를 다시 실행한다. 검증에 실패한 확정 요청의 업로드 이력과 감사 로그를 유지한다. 성공 시 대상 목록을 새로 불러오고 업로드 이력으로 이동할 수 있다.
- pytest 68개와 Vite 운영 빌드를 통과했다. Edge의 격리된 데모 DB에서 오류 행·확정 잠금, 수정 파일의 미리보기, 제품·월별 재무 확정과 이력, 제품 저장 경로의 격리, 대시보드 매출·영업이익 반영을 확인했다.

### 대시보드와 분석 반영 시점

- 대시보드는 다음 조회에서 월별 재무와 제품 수익률·거래처 집중도를 다시 집계한다. 월별 추이는 최근 12개월, 제품 수익률은 최근 3개월, 거래처 집중도는 등록된 최근 3개 월을 사용한다.
- 월별 재무 직접 저장과 값이 바뀐 재무 업로드는 저장 중 기존 자동 분석을 실행한다. 월별 재무 삭제와 제품·거래처 변경은 대시보드 집계에 반영되고 저장된 분석 결과는 기존 수동 실행이나 스케줄에서 갱신된다. 스케줄러는 기본 120초마다 위험을 점검하고 마지막 분석이 없거나 24시간을 넘으면 결과를 새로 생성한다.
- 분석 담당자와 발표 전에 최근 3개월 제품 데이터가 없고 과거 데이터만 있을 때 빈 수익률 목록을 처리하는 방식을 합의한다. 이 조건에서 분석 예외로 정상 월별 재무의 직접 저장과 업로드 확정이 모두 HTTP 500을 반환하고, 재무 행은 저장되지 않는 것을 재현했다. 수동 실행으로 시연할지, 삭제·상세 실적 변경 뒤 자동 재분석을 추가할지는 응답 시간과 분석·알림 생성 빈도를 함께 검토한다.

## 2026-12-03 — 월별 손익계산서 PDF 업로드 [완료]

- 내부 데이터 관리의 월별 재무에서 PDF 파일을 선택할 수 있다. 텍스트형 한글 손익계산서의 기간과 원화 단위를 검증하고, 매출액·영업이익과 명시된 원자재비·인건비·기타비용을 원 단위로 환산한다.
- 미리보기에는 원본 쪽, 금액과 단위가 표시된다. 금액을 확인하거나 수정하고 다시 검증한 뒤 확정한다. PDF 원본은 외부 서비스로 보내거나 보관하지 않으며, 기존 업로드 이력과 변경 이력에 등록 결과를 기록한다.
- 여러 기간·비교 열에 대한 금액을 추정하지 않는다. 기준 월이 검증된 경우 모호한 계정은 비워 사용자가 원본을 보고 입력할 수 있다. 연간·분기·누계 자료와 단위를 확인할 수 없는 자료는 월별 등록을 차단한다. 스캔본 OCR과 연간·분기 별도 저장은 후속 범위다.
- 최근 3개월 제품별 실적이 비어 있어도 월별 재무 저장 뒤 자동 분석이 완료되도록 제품별 수익률의 자료 부족을 표시한다.
- 한글 PDF로 금액 환산과 원본 쪽 표시, 수정값 재검증, 미리보기 없이 확정 시 거부, 등록 이력을 검증했다. 백엔드 pytest 76개와 Vite 운영 빌드가 통과했다.
