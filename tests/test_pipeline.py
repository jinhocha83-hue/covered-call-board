"""네트워크 없이 파이프라인 전체를 검증 (소스 함수 목킹)."""
import json

import numpy as np
import pandas as pd
import pytest

from ccboard import build as B
from ccboard import classify as C
from ccboard import metrics as M
from ccboard import sources as S

KW = C.load_yaml("config/keywords.yaml")


@pytest.mark.parametrize("mk,name,exp", [
    ("KR", "KODEX 200타겟위클리커버드콜", ("지수형", "대표지수", "타겟(가변)", "위클리", "KOSPI200")),
    ("KR", "TIGER 미국나스닥100타겟데일리커버드콜", ("지수형", "대표지수", "타겟(가변)", "데일리(0DTE)", "NDX")),
    ("KR", "KODEX 미국배당커버드콜액티브", ("지수형", "배당", "액티브(재량)", "미확인", "SPX")),
    ("KR", "TIGER 반도체TOP10커버드콜액티브", ("종목형", "바스켓", "액티브(재량)", "미확인", "KOSPI200")),
    ("KR", "RISE 코스닥커버드콜액티브", ("지수형", "대표지수", "액티브(재량)", "미확인", "KOSDAQ150")),
    ("KR", "TIGER 미국30년국채커버드콜액티브(H)", ("기타", "채권", "액티브(재량)", "미확인", None)),
    ("US", "YieldMax TSLA Option Income Strategy ETF", ("종목형", "단일종목", "미확인", "미확인", None)),
    ("US", "Roundhill S&P 500 0DTE Covered Call Strategy ETF", ("지수형", "대표지수", "미확인", "데일리(0DTE)", "SPX")),
    ("US", "Global X Nasdaq 100 Covered Call & Growth ETF", ("지수형", "대표지수", "미확인", "미확인", "NDX")),
    ("US", "Global X Bitcoin Covered Call ETF", ("기타", "대체자산", "미확인", "미확인", None)),
])
def test_classify(mk, name, exp):
    c = C.classify(mk, "X", name, KW)
    assert (c["type1"], c["type2"], c["ratio_type"], c["tenor"], c["benchmark"]) == exp


@pytest.mark.parametrize("mk,name,ok", [
    ("KR", "KODEX 200타겟위클리커버드콜", True),
    ("KR", "KODEX 200", False),
    ("US", "Innovator U.S. Equity Buffer ETF", False),
    ("US", "JPMorgan Equity Premium Income ETF", True),
    ("US", "YieldMax MSTR Option Income Strategy ETF", True),
])
def test_candidate(mk, name, ok):
    assert C.is_candidate(mk, name, KW) is ok


def test_meta_merge_overrides():
    meta = C.load_yaml("data/strategy_meta.yaml")
    f = {"market": "KR", "ticker": "x", "name": "KODEX 반도체타겟위클리커버드콜"}
    f.update(C.classify("KR", "x", f["name"], KW))
    C.merge_meta(f, meta)
    assert f["call_ratio_pct"] == 30 and f["target_premium_pct"] == 9 and f["ratio_type"] == "고정부분"


def test_tr_reconstruction():
    idx = pd.bdate_range("2024-01-01", periods=5)
    close = pd.Series([100, 100, 99, 99, 99.0], index=idx)
    div = pd.Series([0, 0, 1, 0, 0.0], index=idx)
    tr = M.tr_from_price_and_div(close, div)
    assert abs(tr.iloc[-1] - 100.0) < 1e-9  # 분배락 1원 = 가격 하락 1원 → TR 불변


def _fake_hist(n=700, seed=0):
    rng = np.random.default_rng(seed)
    idx = pd.bdate_range(end="2026-12-04", periods=n)
    c = pd.Series(100 * np.cumprod(1 + rng.normal(0.0003, 0.01, n)), index=idx)
    d = pd.Series(0.0, index=idx)
    d.iloc[::21] = 0.8
    return pd.DataFrame({"close": c, "adj": c, "div": d})


def test_build_end_to_end(tmp_path, monkeypatch):
    monkeypatch.setattr(B, "OUT", tmp_path / "data")
    monkeypatch.setattr(B, "STATE", tmp_path / "state.json")
    monkeypatch.setattr(S, "naver_etf_list", lambda: pd.DataFrame([
        {"code": "498400", "name": "KODEX 200타겟위클리커버드콜", "price": 10000, "nav": 10001, "aum_krw_100m": 60000, "r3m": 1},
        {"code": "069500", "name": "KODEX 200", "price": 50000, "nav": 50000, "aum_krw_100m": 90000, "r3m": 1},
        {"code": "0177R0", "name": "TIGER 반도체TOP10커버드콜액티브", "price": 11000, "nav": 11000, "aum_krw_100m": 9000, "r3m": 1},
    ]))
    monkeypatch.setattr(S, "nasdaq_symbol_directory", lambda: pd.DataFrame([
        {"ticker": "QYLD", "name": "Global X NASDAQ 100 Covered Call ETF", "exchange": "NASDAQ"},
        {"ticker": "SPY", "name": "SPDR S&P 500 ETF Trust", "exchange": "NYSE Arca"},
        {"ticker": "JEPI", "name": "JPMorgan Equity Premium Income ETF", "exchange": "NYSE Arca"},
    ]))
    monkeypatch.setattr(S, "yf_history", lambda syms, period="5y": {
        s: _fake_hist(seed=i) for i, s in enumerate(syms) if s != "0177R0.KS"})
    monkeypatch.setattr(S, "yf_info", lambda s: {"aum_usd": 1e9, "expense_ratio": 0.006, "issuer": "X", "inception": "2020-01-01"})
    monkeypatch.setattr(S, "naver_daily_close", lambda code, start="20200101": _fake_hist(300)["close"])
    monkeypatch.setattr(S, "naver_first_trade_date", lambda code: "2019-05-02")
    monkeypatch.setattr(S, "naver_index_close", lambda sym, count=1500: _fake_hist(seed=9)["close"])
    monkeypatch.delenv("KRX_API_KEY", raising=False)
    from ccboard import kr_dist as KD
    monkeypatch.setattr(KD, "refresh_seibro", lambda today=None, log=None: {
        "498400": [{"code": "498400", "record": "2026-10-15", "pay": "2026-10-17", "amount": 120.0, "kind": "이익분배"},
                   {"code": "498400", "record": "2026-11-14", "pay": "2026-11-18", "amount": 118.0, "kind": "이익분배"},
                   {"code": "498400", "record": "2099-01-15", "pay": "2099-01-19", "amount": 1.0, "kind": "이익분배"}]})
    monkeypatch.setattr(KD, "load_manual", dict)
    monkeypatch.setattr(KD, "load_taxable", lambda: {"498400|2026-10-15": 6.0, "498400|2026-11-14": 6.0})

    assert B.main([]) == 0
    u = json.loads((tmp_path / "data" / "universe.json").read_text(encoding="utf-8"))["funds"]
    ids = {f["id"] for f in u}
    assert ids == {"KR:498400", "KR:0177R0", "US:QYLD", "US:JEPI"}
    q = {f["id"]: f["data_quality"] for f in u}
    assert q["KR:0177R0"] == "price_only" and q["US:QYLD"] == "tr"
    kodex = next(f for f in u if f["id"] == "KR:498400")
    assert kodex["dist_source"] == "SEIBro" and kodex["taxable_share_ttm"] == 5.0
    assert kodex["dist_count_ttm"] == 2 and kodex["next_dist"]["amount"] == 1.0
    # 상장일: 국내는 첫 거래일(실측), 미국은 설정일 — 가격 이력(5년)보다 정확한 값이 표시된다
    assert kodex["listing_date"] == "2019-05-02" and kodex["listing_date_src"] == "상장일"
    qyld = next(f for f in u if f["id"] == "US:QYLD")
    assert qyld["listing_date"] == "2020-01-01" and qyld["listing_date_src"] == "설정일"
    diag = json.loads((tmp_path / "data" / "diagnostics.json").read_text(encoding="utf-8"))
    assert diag["listing_date"] == {"상장일": 2, "설정일": 2, "첫 거래일": 0}
    assert diag["dist_source"]["SEIBro"] == 1
    bm = json.loads((tmp_path / "data" / "benchmarks.json").read_text(encoding="utf-8"))
    assert set(bm) >= {"KOSPI200", "KOSDAQ150", "SPX", "NDX", "fx"} and "tr" in bm["SPX"]
    meta_out = json.loads((tmp_path / "data" / "meta.json").read_text(encoding="utf-8"))
    assert meta_out["health"] == "ok" and meta_out["fails"] == []   # 폴백 성공을 장애로 세지 않는다
    assert (tmp_path / "data" / "series" / "US_QYLD.json").exists()
    # 2회차: 신규 종목 탐지
    monkeypatch.setattr(S, "nasdaq_symbol_directory", lambda: pd.DataFrame([
        {"ticker": "QYLD", "name": "Global X NASDAQ 100 Covered Call ETF", "exchange": "NASDAQ"},
        {"ticker": "NEWW", "name": "Newco S&P 500 Covered Call ETF", "exchange": "NYSE Arca"},
    ]))
    B.main(["--skip-prices"])
    u = json.loads((tmp_path / "data" / "universe.json").read_text(encoding="utf-8"))["funds"]
    assert next(f for f in u if f["id"] == "US:NEWW")["is_new"] is True
    # --skip-prices(일일 자동 갱신)에서도 상장일이 유지된다
    assert next(f for f in u if f["id"] == "KR:498400")["listing_date"] == "2019-05-02"
    assert next(f for f in u if f["id"] == "US:QYLD")["listing_date"] == "2020-01-01"
    rq = json.loads((tmp_path / "data" / "review_queue.json").read_text(encoding="utf-8"))
    assert any(d["id"] == "US:JEPI" for d in rq["delisted"])


def test_health_fallback_and_optional(monkeypatch):
    """1순위 실패 후 폴백 성공은 정상(FALLBACK), optional 패널 미수집은 WARN 으로만 남는다."""
    bcfg = {
        "KOSPI200": {"label": "코스피200", "currency": "KRW",
                     "price": [{"source": "yfinance", "symbol": "^KS200"},
                               {"source": "naver_index", "symbol": "KPI200"}],
                     "tr": [{"source": "krx_openapi", "endpoint": "x", "symbol": "코스피 200 TR"},
                            {"source": "yfinance_adj", "symbol": "069500.KS"}]},
        "fx": {"USDKRW": {"source": "yfinance", "symbol": "KRW=X"}},
        "volatility": {"VKOSPI": {"label": "VKOSPI", "optional": True,
                                  "tries": [{"source": "yfinance", "symbol": "^VKOSPI"}]}},
    }
    idx = pd.bdate_range(end="2026-12-04", periods=40)

    def fake(src):
        if src["symbol"] in ("^KS200", "^VKOSPI"):
            raise RuntimeError("no data")
        return pd.Series(np.linspace(100, 110, len(idx)), index=idx)

    monkeypatch.delenv("KRX_API_KEY", raising=False)
    monkeypatch.setattr(B, "_fetch_index", fake)
    log = B.StatusLog()
    out, _ = B.build_benchmarks(bcfg, log)
    assert out["KOSPI200"]["price"]["src"] == "KPI200"                 # 폴백 소스 채택
    assert log.level_of("bench_KOSPI200_price") is B.Level.FALLBACK    # 실패가 아니라 폴백(정상)
    assert log.get("bench_KOSPI200_price").source == "KPI200"
    assert log.level_of("bench_KOSPI200_tr") is B.Level.OK             # KRX는 키 없음 → 건너뜀, ETF TR로 성공
    assert log.level_of("vol_VKOSPI") is B.Level.WARN                  # optional 패널 미수집
    h = B.summarize_health(log)
    assert h["fails"] == []
    assert h["warnings"] == ["vol_VKOSPI"]
    assert h["health"] == "ok"
    assert "VKOSPI" not in out["volatility"]


def test_health_levels_and_no_string_parsing():
    """헬스는 level 로만 판정한다 — detail 문구에 FAIL/WARN 이 들어 있어도 오분류하지 않는다."""
    log = B.StatusLog()
    log.ok("prices", detail="FAIL 은 아니고 정상입니다")
    log.fallback("bench_a", detail="실패: FAIL 401 unauthorized", source="KPI200")
    log.skip("listing", detail="--skip-prices")
    assert B.summarize_health(log)["health"] == "ok"
    assert B.summarize_health(log)["fails"] == []

    log.warn("vol_VKOSPI", detail="FAIL 하진 않지만 미수집")
    h = B.summarize_health(log)
    assert h["health"] == "ok" and h["warnings"] == ["vol_VKOSPI"]

    log.fail("prices", detail="timeout")
    h = B.summarize_health(log)
    assert h["fails"] == ["prices"] and h["health"] == "degraded"

    many = B.StatusLog()
    for i in range(4):
        many.fail(f"b{i}", detail="x")
    assert B.summarize_health(many)["health"] == "error"


def test_health_status_object_shape():
    """HealthStatus 는 level·source·detail 을 가지며, 사람이 읽는 한 줄도 함께 준다."""
    st = B.HealthStatus(key="prices", level=B.Level.FALLBACK, source="KPI200", detail="실패: ^KS200: no data")
    assert st.to_dict() == {"key": "prices", "level": "fallback", "source": "KPI200",
                            "detail": "실패: ^KS200: no data"}
    assert st.line == "fallback KPI200 실패: ^KS200: no data"
    log = B.StatusLog()
    log.ok("prices", detail="25/25종목", source="yfinance")
    log.fail("fx", detail="timeout")
    assert log.as_dict() == {"prices": "ok yfinance 25/25종목", "fx": "fail timeout"}
    assert len(log) == 2 and "prices" in log


def test_core_benchmark_total_failure_is_counted(monkeypatch):
    bcfg = {"NDX": {"label": "나스닥100", "currency": "USD",
                    "price": [{"source": "yfinance", "symbol": "^NDX"}],
                    "tr": [{"source": "yfinance", "symbol": "^XNDX"}]},
            "fx": {"USDKRW": {"source": "yfinance", "symbol": "KRW=X"}},
            "volatility": {}}

    def boom(src):
        raise RuntimeError("no data")

    monkeypatch.setattr(B, "_fetch_index", boom)
    log = B.StatusLog()
    out, _ = B.build_benchmarks(bcfg, log)
    h = B.summarize_health(log)
    assert set(h["fails"]) == {"bench_NDX_price", "bench_NDX_tr", "fx"}
    assert h["health"] == "degraded"
    assert "price" not in out["NDX"]


def test_derived_fields():
    meta = C.load_yaml("data/strategy_meta.yaml")
    def mk(m, name):
        f = {"market": m, "ticker": "x", "name": name}
        f.update(C.classify(m, "x", name, KW))
        return C.merge_meta(f, meta)
    a = mk("KR", "KODEX 200타겟위클리커버드콜")
    assert (a["tax_code"], a["option_instrument"], a["status"], a["currency_hedge"]) == ("KR_DOMESTIC", "지수옵션", "reported", "해당없음")
    b = mk("KR", "TIGER 미국30년국채커버드콜액티브(H)")
    assert (b["tax_code"], b["currency_hedge"], b["status"]) == ("KR_FOREIGN", "환헤지(H)", "auto")
    c = mk("KR", "ACE 미국빅테크7+데일리타겟커버드콜(합성)")
    assert c["option_instrument"] == "ETF옵션" and c["mismatch"] is True
    assert mk("US", "JPMorgan Equity Premium Income ETF")["option_instrument"] in ("ELN", "미확인")


def test_dist_pattern_and_history():
    idx = pd.bdate_range("2025-01-01", "2026-12-04")
    close = pd.Series(100.0, index=idx)
    div = pd.Series(0.0, index=idx)
    div[idx[idx.day_of_week == 3]] = 0.2
    assert M.dist_pattern(div) == ("주배당", "매주 목요일")
    div2 = pd.Series(0.0, index=idx)
    for p in pd.period_range("2025-01", "2026-11", freq="M"):
        d = idx[(idx.to_period("M") == p) & (idx.day >= 14)][0]
        div2[d] = 1.0
    assert M.dist_pattern(div2) == ("월배당", "월중")
    h = M.dist_history(close, div2)
    assert len(h["m"]) <= 25 and abs(h["pct"][-1] - 1.0) < 1e-9


def test_dist_recent():
    """최근 분배율 = 직전 분배 1회의 분배율을 최근 1년 지급횟수로 연환산."""
    idx = pd.bdate_range("2026-01-01", periods=40)
    close = pd.Series(1000.0, index=idx)
    div = pd.Series(0.0, index=idx)
    div.iloc[[10, 30]] = 10.0
    r = M.dist_recent(close, div, 12)
    assert r["pct"] == 1.0 and r["annualized"] == 12.0 and r["n"] == 12
    assert r["date"] == idx[30].strftime("%Y-%m-%d")
    # 지급횟수를 넘기지 않으면 분배 이력에서 직접 센다
    assert M.dist_recent(close, div)["n"] == 2 and M.dist_recent(close, div)["annualized"] == 2.0
    assert M.dist_recent(close, None) is None


def test_erosion():
    assert M.erosion_check({"1y": -3}, -18, 14, 5)  # 3개 사유 모두
    assert len(M.erosion_check({"1y": -3}, -18, 14, 5)) == 3
    assert M.erosion_check({"1y": 8}, -2, 12, 10) == []


def test_changelog(tmp_path, monkeypatch):
    monkeypatch.setattr(B, "OUT", tmp_path)
    prev = {"US:A": {"id": "US:A", "name": "A", "ratio_type": "미확인"}, "US:B": {"id": "US:B", "name": "B"}}
    cur = [{"id": "US:A", "name": "A2", "ratio_type": "고정부분"}, {"id": "US:C", "name": "C"}]
    B.write_changelog(prev, cur, "2026-12-07")
    ev = json.loads((tmp_path / "changelog.json").read_text(encoding="utf-8"))["events"]
    kinds = sorted(e["type"] for e in ev)
    assert kinds == ["메타변경", "명칭변경", "이탈", "편입"]


def test_krx_index_recent_empty_is_retried(monkeypatch, tmp_path):
    """일일 리프레시(06:40)가 기준일 공개(다음 영업일 08:00) 전에 돌아도 빈 응답을 캐시에 굳히지 않는다."""
    from datetime import date, timedelta

    monkeypatch.setenv("KRX_API_KEY", "dummy")
    monkeypatch.setattr(S, "KRX_IDX_CACHE", tmp_path / "krx_index_cache.json")
    monkeypatch.setattr(S.time, "sleep", lambda s: None)
    bdays = list(pd.bdate_range(end=date.today() - timedelta(days=1), periods=25))
    published = {d.strftime("%Y%m%d"): [{"IDX_NM": "코스피 200 변동성지수", "CLSPRC_IDX": f"{50 + i}"}]
                 for i, d in enumerate(bdays[:-1])}

    class R:
        status_code = 200

        def __init__(self, rows):
            self._rows = rows

        def json(self):
            return {"OutBlock_1": self._rows}

    monkeypatch.setattr(S.requests, "get", lambda url, params=None, headers=None, timeout=None:
                        R(published.get(params["basDd"], [])))
    s = S.krx_index_series("idx/drvprod_dd_trd", ["코스피 200 변동성지수"], days=25)
    newest = bdays[-1].strftime("%Y%m%d")
    assert len(s) == 24 and newest not in {d.strftime("%Y%m%d") for d in s.index}
    cache = json.loads((tmp_path / "krx_index_cache.json").read_text(encoding="utf-8"))
    assert newest not in cache["idx/drvprod_dd_trd"]        # 미공개 빈 응답은 기록하지 않는다

    # 다음 실행(=공개 이후)에 그날 값이 채워진다
    published[newest] = [{"IDX_NM": "코스피 200 변동성지수", "CLSPRC_IDX": "60"}]
    s2 = S.krx_index_series("idx/drvprod_dd_trd", ["코스피 200 변동성지수"], days=25)
    assert len(s2) == 25 and s2.index[-1].strftime("%Y%m%d") == newest
