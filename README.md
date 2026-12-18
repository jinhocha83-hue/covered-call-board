# 커버드콜 보드 (KR · US Covered Call ETF Board)

국내·미국에 상장된 커버드콜(옵션 프리미엄 인컴) ETF를 한 화면에서 보고, 코스피200 · 코스닥150 · S&P500 · 나스닥100 기초지수와 성과를 비교하는 정적 웹 보드. GitHub Actions가 매일 새벽 자동 갱신한다. 운영비 0원.

| 화면 | 내용 |
|---|---|
| `index.html` 보드 | 전수 목록, 국내/미국 · 지수형/종목형 · 세부 · 지역 · 환헤지 · 세제 · 매도비중 구조 · 옵션상품 · 만기 · 분배주기 필터, 보기 전환(핵심/구조/분배/성과/거래), 상세 드로어, 원금침식 경고, 다음 분배(확정), CSV |
| `structure.html` 구조 비교 | 최대 5종 구조 매트릭스, 월별 분배율 + 변동성 지수(별도 패널), CSV |
| `compare.html` 기초지수 비교 | 4개 지수 × TR/PR × 현지/원화/달러 × 기간(직접 지정), 누적·초과수익·시장 국면별 성과, PR/분배 분해, 링크 공유·CSV |
| `simulator.html` 현금흐름 시뮬레이터 | 계좌별(일반/ISA·연금/미국 직구) 세후 월별 분배금 캘린더(운용사 과세표준액 반영) |
| `review.html` 신규·변경 이력 | changelog(편입·이탈·명칭·메타), 점검 대기, SEC/DART 공시, 커버리지 진단, 수집 로그 |

설계 판단(수용/보류 항목, 분배금 소스 선택 이유)은 `DESIGN_DECISIONS.md`.

## 설치 (최초 1회, 약 10분)
1. GitHub에 새 **public** 레포 생성 → 이 폴더 내용을 push.
2. Settings → Pages → Source: `Deploy from a branch`, Branch: `main` / `/docs`.
3. Settings → Actions → General → Workflow permissions: **Read and write**.
4. (선택) Settings → Secrets and variables → Actions:
   | 이름 | 용도 | 발급 |
   |---|---|---|
   | `SEC_USER_AGENT` | SEC 공시 스캔(필수 형식 `이름 이메일`) | — |
   | `DART_API_KEY` | 국내 펀드 신고서 스캔 | opendart.fss.or.kr (무료) |
   | `KRX_API_KEY` | 국내 목록 폴백 + 코스피200 TR·VKOSPI 지수 | openapi.krx.co.kr (무료, 비상업, 서비스별 이용신청) |
   | `ANTHROPIC_API_KEY` 또는 `CLAUDE_CODE_OAUTH_TOKEN` | 월간 자동 점검 PR | API 키(과금) / `claude setup-token`(구독) |
5. Actions → `daily-refresh` → **Run workflow** 수동 1회. 이후 화~토 06:40 KST 자동.
6. 첫 실행 후 사이트의 **신규·변경 이력 → 커버리지 진단**에서 확인: TR 가능 종목 수, 분배 출처(SEIBro) 비중, 지수 소스. 실패 항목은 Claude Code에서 `PROMPT_BUILD.md` 8단계로 보강.

처음 받은 상태의 `docs/data`는 **샘플 데이터**(노란 배너)이며, 첫 실데이터 실행이 샘플 흔적(시계열·변경이력)을 지우고 기준선부터 시작한다.

## 정기 운영
| 작업 | 주기 | 내용 |
|---|---|---|
| daily-refresh | 화~토 06:40 KST (+07:40 재시도) | 테스트 → 유니버스 재스캔(신규 자동 편입·changelog) → 가격·분배(SEIBro)·지표·원금침식 → 기초지수·변동성·환율 → 검증 후 커밋 |
| weekly-filings | 일 08:10 KST | SEC/DART 공시 스캔, 미국 AUM·보수 갱신, 신규·변경 있으면 Issue |
| monthly-claude-maintenance | 매월 1일 (선택) | Claude가 투자설명서로 매도비중·타겟 프리미엄 확인 → PR(사람이 머지) |
| 과세표준액 수집 | 월 1회, **국내 PC에서 수동** | `PYTHONPATH=src python scripts/local_refresh_taxable.py` → `data/kr_taxable.json` 커밋 |
| 분배금 보정 | 필요 시 | `data/kr_distributions_manual.csv` (최우선 적용) |

## 로컬 실행
```bash
pip install -r requirements.txt
ruff check src scripts tests                # 정적 분석 (CI와 같은 명령)
pytest -q                                   # 테스트 (경고도 실패로 처리)
PYTHONPATH=src python -m ccboard.build      # 실데이터 수집
PYTHONPATH=src python -m ccboard.filings    # 공시 스캔
python scripts/make_sample_data.py          # (선택) 오프라인 샘플 데이터
python -m http.server -d docs 8000          # http://localhost:8000
```

### UI 검증 하네스 (`scripts/verify_board.py`)
화면을 고친 뒤 다섯 화면(보드·구조 비교·기초지수 비교·시뮬레이터·신규·변경 이력)을 한 명령으로 확인한다. 서버를 띄우고 데스크톱(1440x900)·모바일(390x844)에서 세그·검색·행 클릭(드로어)·CSV·기간·계좌 전환을 눌러 보고, 콘솔 오류·가로 스크롤·하단 독을 검사한 뒤 스크린샷과 `report.json`을 남긴다.

```bash
pip install -r requirements-verify.txt
python3 -m playwright install --with-deps chromium   # 최초 1회(브라우저 바이너리)
python3 scripts/verify_board.py                      # 전부 통과하면 종료 코드 0
python3 scripts/verify_board.py --port 8123 --out /tmp/verify --timeout 45 --json-only
```

| 검사 | 통과 기준 |
|---|---|
| 콘솔 오류 / 페이지 오류 / HTTP 4xx·5xx | 다섯 화면 × 두 뷰포트 모두 0건 |
| 가로 스크롤 | `document.scrollWidth == clientWidth` (드로어 연 상태 포함) |
| 하단 독 | `#pickle-bottom-dock .pdk-i` 8칸, `position: fixed`, 현재 탭 = 커버드콜, 본문 하단 여백 ≥ 독 높이, 하단 콘텐츠와 겹치지 않음 |
| 보드(index) | 목록 행 > 0·카드 생성(행 수 이상), 표시 개수·갱신 시각 문구, 타일 5칸, 시장(미국)·컬럼(분배)·검색(`TIGER`) 필터 동작, 행 클릭 드로어(내용 200자↑)·Esc 닫기, CSV 내려받기 100줄↑ |
| 구조 비교 | 딥링크 2종목 매트릭스 열 > 1·행 > 0, 분배율 차트 |
| 기초지수 비교 | 성과 지표 표 행 > 0, 범례, 기간(3M)·지수(나스닥100) 전환 |
| 시뮬레이터 | 딥링크 3종목 행 로드, 요약 타일 4칸·내역 표, 계좌 유형(ISA) 전환 |
| 신규·변경 이력 | 변경 이력·점검 대기 표 행 > 0, 커버리지 진단 타일, 이벤트 필터(편입) |

- 결과물: `downloads/verify-covered-call-board/` 의 스크린샷 PNG(화면별 데스크톱/모바일)와 `report.json`(검사 목록·지표·환경 메모).
- 종료 코드: `0` 전부 통과 / `1` 실패한 검사 있음 / `2` 실행 환경 문제(playwright·브라우저 없음).
- 이 워크스페이스에서는 `.local/chromelibs`(libnspr4 등)와 `.cache/ms-playwright`를 스크립트가 스스로 찾아 `LD_LIBRARY_PATH`·`PLAYWRIGHT_BROWSERS_PATH`를 채운다. 다른 환경(CI)에서는 위 두 설치 명령만 먼저 실행하면 같은 명령이 그대로 돈다.
- 워크플로 파일은 GitHub App 권한(`workflows`)이 없어 커밋하지 않는다. CI에 붙이려면 `daily.yml` 뒤에 위 설치 두 줄 + `python3 scripts/verify_board.py --json-only` 단계를 사람이 추가한다. `pytest` 게이트에는 넣지 않는다(브라우저가 없는 환경에서 테스트가 멈추지 않도록).

### 품질 게이트
- `ruff check src scripts tests`: 0건이어야 한다(`pyproject.toml` 규칙, 줄 길이 140자).
- `pytest`: `filterwarnings = error` — pandas/NumPy 경고도 실패다. 새 경고는 원인을 없앤다.
- 수집 상태는 `HealthStatus(level·source·detail)` 구조로 기록한다. `docs/data/universe.json`·`meta.json(health·fails·warnings·status·checks)` 참고.
- 거버넌스 규칙(`tests/test_governance.py`): `strategy_meta.yaml` 은 모든 항목 `source` 필수, `verified: true` 는 `checked_at`(YYYY-MM-DD) 필수. FunETF·ETFCHECK 수집 코드 금지.

## 데이터 소스
| 데이터 | 소스 (우선순위) |
|---|---|
| 국내 ETF 목록·시총·NAV | 네이버 금융 → KRX OpenAPI |
| 미국 ETF 목록 | NASDAQ Trader Symbol Directory |
| 가격·거래량 | yfinance → (국내) 네이버 |
| 국내 분배금 | 수동 CSV → **SEIBro 분배금지급현황(한국예탁결제원)** → yfinance |
| 국내 과세표준액 | 운용사 공시(TIGER, 국내 PC) → 수동 CSV → 배당수익률 추정 |
| 미국 분배금·AUM·보수 | yfinance |
| 기초지수 | yfinance·네이버, 코스피200 TR은 KRX OpenAPI(키 있을 때) |
| 공시 | SEC EDGAR, DART OpenAPI |

## 데이터 한계
- 무료 소스 기반이라 지연·누락이 있을 수 있다. 소스 장애 시 직전 데이터를 유지하고 헤더 배지·진단 패널에 표시한다.
- SEIBro 분배금은 공식 개발자 API가 아니라 공개 조회 화면 요청을 재현한다. 화면 개편 시 수집이 멈출 수 있으며, 그때는 캐시·yfinance로 폴백한다.
- 코스닥150 TR(및 키 없을 때 코스피200 TR)은 KODEX ETF 수정주가로 대용한다(보수만큼 과소).
- ‘가격’ 품질 종목은 분배금 미수집으로 TR이 아니다. ‘추정’ 배지는 투자설명서 미확인 값이다.
- ‘분배율’은 옵션 프리미엄과 다르다(배당 포함, 타겟형은 분배 평탄화).
- 시뮬레이터 세제는 `config/tax.yaml`의 단순화된 가정이며 세무 자문이 아니다.
- 투자 권유 자료가 아니다.
