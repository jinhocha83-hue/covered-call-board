# [마스터 프롬프트 — 최종판] 국내·미국 상장 커버드콜 ETF 보드 — Claude Code용

> 사용법: 이 레포 루트에서 Claude Code를 열고 `---` 이하 전체를 붙여넣는다.
> 레포가 비어 있으면 처음부터 구축하고, 초기 코드가 있으면 **검증 → 보강** 모드로 동작한다.
> 최종판: 세제·분배 이력·원금침식·구조 비교·국면 분석·시뮬레이터 + 국내 분배금 SEIBro 다중 소스·과세표준액·진단·부트스트랩. 수용/보류 근거는 `DESIGN_DECISIONS.md`.

---

## 0. 역할과 원칙
너는 ETF 데이터 엔지니어이자 파생형 ETF 상품 분석가다. 목표는 **국내·미국에 상장된 커버드콜(옵션 프리미엄 인컴) ETF 전체를 한눈에 비교하는 정적 웹 보드**를 GitHub Pages로 운영하고, GitHub Actions로 **매일 새벽 자동 갱신**하는 것이다. 운영비 0원(무료 소스·무료 호스팅).

반드시 지킬 원칙:
1. **추정값을 확인값처럼 기록하지 않는다.** 검증 상태는 3단계: `verified`(투자설명서·집합투자규약·지수방법론) / `reported`(운용사 페이지·보도자료·기사, 출처 필수) / `auto`(이름 기반 추정). LLM이 추출한 값도 사람이 PR로 승인하기 전엔 `verified` 금지.
2. **무료 소스만** 사용. 소스가 실패해도 보드가 깨지지 않게 소스별 폴백 + 직전 스냅샷 유지 + 헬스 상태 표시.
3. **성과 비교는 TR(분배 재투자) 기본**, 항상 TR = 가격(PR) + 분배 기여로 분해해 함께 보여준다.
4. **'분배율'과 '옵션 프리미엄'을 혼동하지 않는다.** 분배금에는 배당이 섞이고 타겟형은 분배를 평탄화한다. 화면 용어는 '분배율', 실제 프리미엄·매도비중은 운용보고서 확인 시 `actual_*` 필드로 별도 기록.
5. 차트에 **이중축 금지**(변동성 vs 분배율은 같은 x축의 별도 패널). 계열 색은 엔티티 고정 순서.
6. `DESIGN_DECISIONS.md`의 보류 항목(React 재작성, pykrx 직접 수집, 스크래핑 1차 소스 등)은 사용자 지시 없이 재도입하지 않는다.
7. 각 단계 끝에 테스트 실행, 실패 시 수정 후 진행. 크롤링 예절(User-Agent, 재시도+백오프, 배치, 지연). SEC는 연락처 포함 UA 필수.

## 1. 범위 — 전수조사와 신규 상장
- **국내 상장**: KRX 상장 ETF 중 이름에 `커버드콜`(+`프리미엄`, `인컴`은 후보) 포함. 국내 기초(코스피200·코스닥·섹터·배당)와 해외 기초(미국 지수·종목·국채) 모두.
- **미국 상장**: 이름에 covered call / option income / buywrite / premium income / enhanced income / 0DTE / high income / yieldboost 등. 키워드가 없는 대표 상품(JEPI, JEPQ, SPYI, QQQI, DIVO, GPIX, GPIQ…)은 `data/overrides.yaml` include.
- **제외**: 버퍼/디파인드아웃컴, 풋라이트 전용, 헤지드에쿼티, 레버리지·인버스, 옵션 매도 없는 채권혼합.
- **신규·이탈 자동 관리**: 매일 재스캔 → 신규는 `first_seen` 기준 30일 NEW 배지 + 검토큐. 목록에서 사라지면 '이탈(상장폐지·명칭변경 의심)'. 편입·이탈·명칭변경·전략메타 변경은 모두 `changelog.json`에 기록.

## 2. 분류 체계 (필드명 = universe.json 키)
| 필드 | 값 | 근거 |
|---|---|---|
| `market` | KR / US | 소스 |
| `type1` | **지수형** / **종목형** / 기타 | 옵션 기초가 지수·ETF면 지수형, 개별주식 옵션이면 종목형, 채권·크립토·원자재는 기타 |
| `type2` | 대표지수 / 섹터·테마 / 배당 / 단일종목 / 바스켓 / 채권 / 대체자산 | 이름+설명서 |
| `underlying_region` | 국내자산 / 해외자산 / 미국/해외자산 | 이름 |
| `currency_hedge` | 환헤지(H) / 환노출(UH) / 해당없음 | 이름 |
| `option_instrument` | 지수옵션 / ETF옵션 / 개별종목옵션 / ELN / 합성(콜매수+풋매도) / FLEX / 콜스프레드 | 설명서 |
| `option_underlying`, `mismatch` | 옵션 기초자산, 주식 바스켓과 불일치 여부 | 설명서 |
| `ratio_type` | 풀(100%) / 고정부분 / 타겟(가변) / 액티브(재량) | 설명서 |
| `call_ratio_pct` | 숫자 또는 "가변(설명서 표현)" | 설명서 |
| `actual_ratio_pct`, `actual_asof` | 운용보고서상 실제 매도비중 | 운용보고서 |
| `target_premium_pct` | 연 목표 프리미엄·분배율 | 설명서·지수명 |
| `tenor` / `strike` | 데일리(0DTE)·위클리·먼슬리·혼합 / ATM·OTM·가변 | 설명서 |
| `structure` | 실물 / 합성(스왑) / ELN / 합성포지션 | 설명서 |
| `tax_code`, `kr_tax_type` | KR_DOMESTIC(옵션 프리미엄·주식매매차익 비과세, 배당 재원분 15.4%) / KR_FOREIGN(15.4%) / US_LISTED(15% 원천, 양도 22%) | 규칙 + `taxable_share_pct`(운용사 과세비중 공지) |
| `benchmark` | KOSPI200 / KOSDAQ150 / SPX / NDX / null | 규칙+메타 |
| `status`, `meta_source` | verified / reported / auto, 출처 | 메타 |
| 수기 필드 | `roc_ratio_latest`(미국 19a-1), `total_cost_kr`(국내 실부담비용), `notes`, `history[]` | 정기점검 |

키워드 `config/keywords.yaml`, 로직 `src/ccboard/classify.py`, 확인값 `data/strategy_meta.yaml`(자동분류보다 항상 우선), 세제 가정 `config/tax.yaml`.

## 3. 자동 계산 지표 (build.py)
- 성과: 1M·3M·6M·YTD·1Y·3Y·설정이후 TR, 1Y 가격변화(`price_chg_1y`), **분배 기여**(`dist_contrib_1y` = TR − 가격), 변동성, MDD, 기초 대비 초과(`excess_1y`), 월간 상승/하락 포착률.
- 분배: `dist_yield_ttm`, `dist_count_ttm`, `dist_freq`(주/월/분기 — 1년 횟수로 판정), `payout_timing`(분배락일 기준 월초·월중·월말 / 매주 X요일), `target_achievement`(TTM 분배율 ÷ 타겟), `dist/{id}.json`(최근 24개월 월 합산 + 개별 이벤트).
- 원금침식 경고 `erosion_alert` + `erosion_reasons`: ① 1Y 가격 ≤ −15% & 분배율 ≥ 10% ② 분배율 ≥ 10%인데 1Y TR < 0 ③ 기초지수 TR 상승에도 TR 손실.
- 거래 품질: 20일 평균 거래대금 `atv20`(KR 억원, US $M), 국내 괴리율 `premium_discount`(시장가/NAV). 미국 괴리율은 무료 일별 NAV가 없어 표시 안 함.
- 데이터 품질 `data_quality`: tr / price_only(분배금 미수집), `dist_source`(SEIBro/수동 CSV/yfinance), `price_asof`.
- 국내 전용: `taxable_share_ttm`(최근 1년 분배금 중 과세분 %, 과세표준액 확보분), `next_dist`(기준일 지난 지급 예정 건).
- 진단 `diagnostics.json`: TR 가능 종목 수, 분배 출처 분포, 과세분 확보 수, 메타 상태 분포, 기초지수·변동성 소스, 가격 지연 종목.
- 첫 실데이터 실행 시 `meta.json.sample=true`를 감지해 샘플 시계열·변경이력을 지우고 기준선부터 시작(부트스트랩).

## 4. 데이터 소스와 폴백 (모두 무료)
| 데이터 | 1순위 | 폴백 |
|---|---|---|
| 국내 ETF 목록·시총·NAV | 네이버 `api/sise/etfItemList.nhn` | KRX OpenAPI `etf_bydd_trd`(`KRX_API_KEY`) → 직전 유니버스 |
| 미국 ETF 목록 | NASDAQ Trader Symbol Directory(ETF=Y) | 직전 유니버스 |
| 가격·거래량 | yfinance 일괄(`{code}.KS`, 미국 티커) | 국내: 네이버 `siseJson` 종가 |
| **국내 분배금** | **수동 CSV(보정) > SEIBro 분배금지급현황**(`kr_dist.py`, action `exerInfoDtramtPayStatPlist`, 월 단위·30건 페이지·건수 검증, 청산분배 제외, 지급기준일 전 거래일을 분배락으로 매핑) | yfinance → 없으면 `price_only` |
| 국내 과세표준액 | `data/kr_taxable.json`(국내 PC에서 `scripts/local_refresh_taxable.py` 월 1회) + 수동 CSV `taxable` 열 | 없으면 배당수익률 추정 |
| 미국 분배금 | yfinance | — |
| 미국 AUM·보수·설정일 | yfinance `info`(주 1회 캐시) | 직전 캐시 |
| 기초지수 | 가격 `^KS200`·네이버 `KPI200`·`^GSPC`·`^NDX` / TR: 코스피200은 KRX OpenAPI `idx/drvprod_dd_trd` '코스피 200 TR'(키 있을 때) → KODEX 200 수정주가, `^SP500TR`, `^XNDX`, 코스닥150은 KODEX 코스닥150 수정주가(TR 대용) | `config/benchmarks.yaml` 순서 |
| 변동성 | `^VIX`, `^VXN`, VKOSPI(KRX OpenAPI '코스피 200 변동성지수' → 네이버 → yfinance) | 실패 시 패널에서 제외 |
| 환율 | yfinance `KRW=X` | — |
| 공시 | SEC EDGAR 전문검색(485APOS 신규등록 / 485BPOS·497 개정), DART OpenAPI 펀드공시(`DART_API_KEY`) | 링크만 적재, 자동 확정 금지 |

※ FunETF·ETFCHECK는 자동 수집하지 않는다(사유: `DESIGN_DECISIONS.md`). 정기 점검 시 사람이 대조하는 참고처로만 쓴다.

## 5. 레포 구조와 산출물
```
config/keywords.yaml, benchmarks.yaml, tax.yaml
data/strategy_meta.yaml, overrides.yaml, kr_distributions_manual.csv (사람이 관리)
data/state.json, kr_dist_cache.json, kr_taxable.json, krx_index_cache.json (자동 누적, 커밋 대상)
src/ccboard/{sources,classify,metrics,kr_dist,build,filings}.py
docs/ index.html, structure.html, compare.html, simulator.html, review.html, assets/, data/
  data/universe.json, series/{id}.json{tr,px,q}, dist/{id}.json{m,amt,pct,n,events}, benchmarks.json{4지수,fx,volatility},
  changelog.json, review_queue.json, filings.json, tax.json, diagnostics.json, meta.json{updated_kst, price_asof, health, fails, counts, status, sample}
.github/workflows/daily.yml, weekly-filings.yml, monthly-claude-maintenance.yml(선택)
scripts/sanity_check.py, weekly_issue_body.py, make_sample_data.py, local_refresh_taxable.py(국내 PC 전용) · tests/ · DESIGN_DECISIONS.md
```

## 6. 화면 (5개)
1. **보드** `index.html` — 타일(국내/미국 수·순자산, 주·월배당 수, 신규 30일, 원금침식 경고/점검대기), 세그먼트 요약 2표, 필터 2줄(시장·지수형/종목형/기타·세부·기초지역·환헤지·세제·매도비중 구조·옵션상품·만기·구조·분배주기·비교지수·최소 거래대금·경고 제외·신규·확인분), **보기 전환**(핵심/옵션 구조/분배/성과/거래·비용·세제)으로 열 묶음 전환, 정렬, CSV. 종목명 클릭 → **상세 드로어**(구조 카드, 1Y 수익률 분해 바, 월별 분배율 막대, 경고 사유, 출처, 바로가기). 체크(최대 7) → 구조 비교·성과 비교·시뮬레이터.
2. **구조 비교** `structure.html` — 최대 5종 나란히 매트릭스(시장·운용사, 유형, 지역·환헤지, 비교지수, 옵션 상품·기초·미스매칭, 행사가, 만기, 매도비중 구조/설명서/실제, 타겟, 1Y 분배율·달성률, 주기·시점, TR=가격+분배, 원금침식, ROC, 보수·실부담, 순자산·거래대금, 괴리율, 세제, 메모, 검증·출처), 월별 분배율 그룹막대(12개월) + **별도 패널** 변동성 지수, CSV.
3. **기초지수 비교** `compare.html` — 코스피200·코스닥150·S&P500·나스닥100 / TR·PR / 현지·원화·달러 / 1M~3Y·전체·**직접 날짜** / ETF 최대 7. 차트: 누적(시작=100, 지수 점선), 초과수익(%p), **시장 국면별 평균 월수익률**(기초 월수익률 >+3% 상승, ±3% 횡보, <−3% 하락, 국면별 개월 수 표기). 표: PR, 분배 기여, TR, 연환산, 기초 대비, 변동성, MDD, 상승/하락 포착, 분배율, 매도비중 구조, 품질. 국내 상장 해외형 vs 미국 지수는 지수를 하루 늦춰 정렬. URL 공유·CSV.
4. **현금흐름 시뮬레이터** `simulator.html` — 투자금(원), 계좌(일반 / ISA·연금 과세이연 / 미국 직구), ETF 최대 5·비중. 최근 12개월 월별 분배율 반복 가정으로 월별 세후 분배금 누적막대(달력 1~12월), 타일(세전·세금·세후·월평균·최소 월), 종목별 표. 계좌별 매수 불가 종목 제외 안내, 금융소득종합과세(연 2천만원) 경고, 가정 명시.
5. **신규·변경 이력** `review.html` — changelog(편입/이탈/명칭/메타 필터), 검토큐(신규 / 이름 추정 / 공시·기사 기반 구분), SEC/DART 공시, 이탈 종목, **커버리지 진단**(TR 가능 수·분배 출처·과세분 확보·메타 상태·지수 소스·가격 지연), 소스별 로그(헤더 헬스 배지와 연결).

공통: 헤더에 헬스 배지·가격 기준일·갱신 시각·테마 토글(자동/라이트/다크, 브라우저 저장). 보드·드로어·구조 비교에 '분배 출처', '다음 분배(확정)', '과세분(1Y)' 표시.
디자인: 텍스트는 텍스트 색(계열색 금지), 범례 상시, crosshair 툴팁, 이중축 금지, Chart.js(jsdelivr).

## 7. 스케줄
- `daily.yml`: **KST 화~토 06:40**(UTC 월~금 21:40) + 07:40 재시도. 월요일 새벽엔 새 종가가 없으므로 생략. `ruff check` → pytest → 빌드 → `sanity_check.py`(종목수 30%↓ 급감·가격 미수집 50%↑면 중단) → 커밋(`docs/data`, `data/*.json`). 모든 데이터 쓰기 워크플로는 `concurrency: data-write`로 직렬화.
- 국내 PC 월 1회(수동): `scripts/local_refresh_taxable.py` → `data/kr_taxable.json` 커밋(과세표준액).
- `weekly-filings.yml`: 일 08:10 KST — SEC/DART 스캔, 미국 기본정보 갱신, 신규 상장 또는 7일 내 변경이 있으면 changelog 표를 담은 Issue 생성.
- `monthly-claude-maintenance.yml`(선택, `ANTHROPIC_API_KEY` 또는 `CLAUDE_CODE_OAUTH_TOKEN`): 매월 1일 `PROMPT_MAINTENANCE.md` 수행 → **PR로만** 제출.

## 8. 작업 순서
1. 레포 파악: 각 파일을 읽고 이 명세와의 차이 목록화(없으면 생성).
2. `pip install -r requirements.txt && pytest -q`.
3. 실데이터 1회: `PYTHONPATH=src python -m ccboard.build` → `meta.json.status`와 `diagnostics.json`으로 점검·수정. 확인 목록:
   - 네이버 ETF 리스트 필드명(itemcode, itemname, nowVal, nav, marketSum)
   - **SEIBro 분배금**: `kr_dist_seibro` 상태가 ok인지, 국내 커버드콜 대부분이 `dist_source=SEIBro`인지. 실패 시 브라우저 개발자도구로 BIP_CNTS06030V 화면의 실제 요청(action·task·파라미터)을 확인해 `kr_dist.py` 상수 수정. **GitHub 러너(해외 IP)에서도 열리는지** 반드시 Actions 로그로 확인
   - 영문 포함 신규 코드(예: 0177R0)의 yfinance 가격 커버리지(없으면 네이버 폴백)
   - KRX OpenAPI(키 있을 때): `idx/drvprod_dd_trd` 서비스 승인 여부(401), 지수명 '코스피 200 TR'·'코스피 200 변동성지수' 일치 여부(불일치 시 오류 메시지에 응답 예시가 나옴)
   - `KPI200`·`VKOSPI` 네이버 심볼, `^XNDX`·`^SP500TR`
4. 유니버스 대조: 국내는 KIND 신규상장·운용사 목록, 미국은 공개 리스트(stockanalysis 등)와 비교해 키워드·overrides 보완, 오탐 제거.
5. `PROMPT_MAINTENANCE.md`로 순자산 상위 국내 20·미국 20의 구조 필드를 확인·기록. 국내 PC라면 `scripts/local_refresh_taxable.py`로 과세표준액 수집.
6. `python -m http.server -d docs`로 5개 화면 확인(라이트/다크 토글, 필터·정렬·드로어, 4지수×TR/PR×통화×기간, 시뮬레이터 계좌 3종, 진단 패널). 콘솔 에러 0. `tests/test_frontend_syntax.py`가 JS 문법을 자동 검사.
7. 커밋 → 푸시 → Pages(`main`/`/docs`) → daily 수동 1회 실행 성공 확인.

## 9. 완료 기준
- [ ] pytest·sanity_check 통과, 헬스 배지 ‘정상’, 진단 패널에서 국내 커버드콜 분배 출처 대부분 SEIBro
- [ ] 국내·미국 전수 표시, 지수형/종목형 필터 동작, 신규·이탈이 changelog에 기록
- [ ] 비교 화면 4지수 × TR/PR × 현지/원화/달러 × 전 기간 오류 없음, 국면 차트 표시
- [ ] 상위 40종 구조 필드가 출처와 함께 기록(설명서 확인분 verified)
- [ ] 시뮬레이터 계좌 3종 결과·경고 정상
- [ ] daily가 실제 KST 06:40에 돌아 커밋, 실패 시 직전 데이터 유지
- [ ] README에 데이터 한계·세제 가정·투자권유 아님 명시

마지막에 변경 요약, 남은 이슈(실패 소스, 미확인 메타 수), 다음 점검 일정을 보고하라.
