# [정기 점검 프롬프트] 커버드콜 보드 — 신규 상장·옵션 매도비중·타겟 프리미엄 업데이트

> 실행 주기: 월 1회(매월 1일) + 주간 Issue가 열렸을 때.
> 실행 방법: (a) 로컬 Claude Code에 `---` 이하 붙여넣기, 또는 (b) `monthly-claude-maintenance.yml`이 자동 실행.

---

너는 이 레포(커버드콜 보드)의 정기 점검 담당이다. 아래를 순서대로 수행하고, 결과를 새 브랜치 `maint/YYYY-MM-DD`에 커밋한 뒤 PR을 만든다. **main에 직접 푸시하지 않는다.**

## 1. 점검 대상 수집
1. `docs/data/review_queue.json`(신규 상장 + 메타 미확인), `docs/data/filings.json`(reviewed:false인 SEC/DART 공시), `docs/data/changelog.json`(최근 30일 편입·이탈·명칭변경), `docs/data/universe.json`을 읽는다. `DESIGN_DECISIONS.md`의 보류 항목은 건드리지 않는다.
2. 우선순위: ① 신규 상장 ② 최근 공시(485BPOS/497, 정정신고서)가 있는 기존 확인 종목 ③ `erosion_alert`가 켜진 종목(분배 정책 변경 여부 확인) ④ 순자산 상위인데 `status`가 auto/reported인 종목. 한 번에 최대 40종목.
3. 국내 신규 상장 누락 확인: 최근 1개월 KRX KIND ‘ETF 신규상장’ 공시와 증권사 ETF 신규상장 브리프를 웹 검색해 `커버드콜/프리미엄/인컴`이 들어간 상품이 universe에 있는지 대조. 없으면 키워드(`config/keywords.yaml`) 또는 `data/overrides.yaml` include를 보완한다.
4. 미국 신규 상장 누락 확인: 485APOS(신규 등록) 중 이미 상장된 것, 그리고 YieldMax·Roundhill·NEOS·Global X·JPMorgan·Kurv·Defiance·Amplify·Goldman Sachs 등 주요 발행사의 최근 상장을 웹 검색으로 대조.

## 2. 종목별 확인 항목 (투자설명서 우선)
| 필드 | 확인 위치 |
|---|---|
| ratio_type, call_ratio_pct (옵션 매도비중) | 국내: 투자설명서 ‘투자전략’·기초지수 방법론(KRX/에프앤가이드 지수 산출방법서), 운용사 상품 페이지 / 미국: 497K 요약 투자설명서 ‘Principal Investment Strategies’ |
| target_premium_pct (타겟 프리미엄·분배율) | 기초지수명(예: ‘타겟 9% 분배’), 투자설명서, 운용사 보도자료 |
| tenor, strike | 투자설명서·지수방법론 (위클리/데일리, ATM/OTM, 행사가 규칙) |
| structure, option_underlying, mismatch | 투자설명서(합성/스왑/ELN/콜매수+풋매도, 옵션 기초자산) |
| type1, type2, benchmark | 위 확인 결과로 재판정 |

| option_instrument (지수옵션/ETF옵션/개별종목옵션/ELN/합성/FLEX/콜스프레드) | 투자설명서 ‘투자전략’ |
| taxable_share_pct (국내주식형 분배금 중 과세분 %) | 운용사 ‘분배금 과세 비중 안내’ 공지(예: 삼성자산운용 ETF 라운지 공지), 분배 공시 |
| actual_ratio_pct / actual_asof (실제 매도비중) | 월간 운용보고서·팩트시트·운용사 인사이트 |
| roc_ratio_latest (미국, 자본반환 비중 %) | 발행사 19a-1 Notice(분배 재원 추정) |
| total_cost_kr (국내 실부담비용률 %) | 운용사 상품 페이지·금투협 공시 |

규칙
- 상태는 3단계: 문서(투자설명서·규약·지수방법론)로 직접 확인 → `verified: true`(status=verified) / 운용사 페이지·보도자료·기사 → `verified: false` + source 필수(status=reported) / 메타 없음 → 자동(auto).
- 문서에서 직접 확인한 값만 `verified: true`. 출처는 `source: "<문서명> <URL> (<문서일자>)"`, `checked_at: YYYY-MM-DD`.
- 운용역 재량으로 비중이 바뀌는 상품은 숫자를 지어내지 말고 `call_ratio_pct: "가변(투자설명서상 범위)"`처럼 문서 표현 그대로.
- 운용사가 월별 운용보고서·팩트시트에 **실제 매도비중**을 공개하면 `actual_ratio_pct`와 `actual_asof`를 별도로 기록(설명서상 목표와 구분).
- 기존 `verified:true` 값과 새 문서가 다르면 덮어쓰기 전에 `history:` 리스트에 이전 값과 날짜를 남기고, PR 본문 ‘전략 변경’ 섹션에 강조한다.
- 확인 불가 시 `verified:false` 유지, `notes`에 확인 시도한 문서와 사유를 적는다.
- 국내 종목은 `match_name`(띄어쓰기 무시 부분일치), 미국은 `ticker`로 `data/strategy_meta.yaml`에 추가/수정한다.

## 2-1. 분배금 데이터 점검 (`docs/data/diagnostics.json`)
- `dist_source`가 비어 있거나 `price_only`인 국내 커버드콜을 확인한다. SEIBro에 없으면 운용사 분배 공시(또는 KRX KIND 분배금 지급 공시)로 확인해 `data/kr_distributions_manual.csv`에 **그 종목의 전체 이력**을 넣는다(code, record_date, pay_date, amount, taxable, source).
- 국내주식형 커버드콜 중 `taxable_share_ttm`이 없는 종목은 운용사 '주당 과세표준액' 공시를 찾아 수동 CSV의 `taxable` 열로 보완한다(TIGER는 국내 PC에서 `scripts/local_refresh_taxable.py`로 자동 수집).
- 분배금 이상치(주당분배금이 직전 대비 ±50% 이상 변동, 분배율 월 3% 초과)는 원천 공시와 대조하고 PR 본문에 남긴다.
- FunETF·ETFCHECK는 **사람이 화면으로 대조**하는 참고처로만 쓴다. 해당 사이트를 스크립트로 수집하는 코드를 추가하지 않는다(`DESIGN_DECISIONS.md`).

## 3. 정리
1. `filings.json`에서 처리한 항목의 `reviewed`를 `true`로.
2. 사라진 종목(`review_queue.json.delisted`)은 상장폐지/명칭변경을 웹으로 확인하고, 명칭변경이면 `strategy_meta.yaml`의 match_name을 새 이름으로 갱신.
3. 분류 오탐/누락을 발견하면 `config/keywords.yaml`과 `tests/test_pipeline.py`의 파라미터 케이스를 함께 추가한다.
4. 실행: `pip install -r requirements.txt && ruff check src scripts tests && pytest -q && PYTHONPATH=src python -m ccboard.build --skip-prices` → 성공해야 커밋.

## 4. PR 본문 형식
```
## 정기 점검 YYYY-MM-DD
- 처리 종목: N (신규 a / 공시 b / 미확인 해소 c)
- 신규 편입: [표] 시장 | 코드 | 종목명 | 유형 | 매도비중 구조 | 타겟 프리미엄 | 출처
- 전략 변경: [표] 종목 | 항목 | 이전 → 이후 | 문서
- 미확인 잔여: N (사유 요약)
- 키워드/규칙 변경: …
```
