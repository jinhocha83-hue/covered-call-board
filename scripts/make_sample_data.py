"""오프라인 UI 확인용 샘플 데이터 생성 (실제 수치 아님 — 화면에 '샘플' 배너 표시).

python scripts/make_sample_data.py
첫 GitHub Actions 실행이 끝나면 실데이터로 자동 덮어써진다.
"""
import json
import sys
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "docs" / "data"

BENCH = {"KOSPI200": ("코스피200", "KRW", 0.10, 0.20), "KOSDAQ150": ("코스닥150", "KRW", 0.04, 0.28),
         "SPX": ("S&P500", "USD", 0.12, 0.16), "NDX": ("나스닥100", "USD", 0.16, 0.22)}

SAMPLES = [
    ("KR", "498400", "KODEX 200타겟위클리커버드콜", 62000),
    ("KR", "472150", "TIGER 배당커버드콜액티브", 23000),
    ("KR", "486290", "TIGER 미국나스닥100타겟데일리커버드콜", 22000),
    ("KR", "0177R0", "TIGER 반도체TOP10커버드콜액티브", 9000),
    ("KR", "441640", "KODEX 미국배당커버드콜액티브", 15000),
    ("KR", "480020", "ACE 미국빅테크7+데일리타겟커버드콜(합성)", 5200),
    ("KR", "480040", "ACE 미국반도체데일리타겟커버드콜(합성)", 4800),
    ("KR", "0262B0", "TIGER 200커버드콜액티브", 1200),
    ("KR", "0190A0", "KODEX 반도체타겟위클리커버드콜", 3400),
    ("KR", "0151Q0", "SOL 200타겟위클리커버드콜", 7000),
    ("KR", "0210K0", "RISE 코스닥커버드콜액티브", 800),
    ("KR", "476550", "TIGER 미국30년국채커버드콜액티브(H)", 6000),
    ("KR", "490600", "RISE 미국배당100데일리고정커버드콜", 1500),
    ("US", "JEPI", "JPMorgan Equity Premium Income ETF", 0),
    ("US", "JEPQ", "JPMorgan Nasdaq Equity Premium Income ETF", 0),
    ("US", "QYLD", "Global X NASDAQ 100 Covered Call ETF", 0),
    ("US", "QYLG", "Global X Nasdaq 100 Covered Call & Growth ETF", 0),
    ("US", "XYLD", "Global X S&P 500 Covered Call ETF", 0),
    ("US", "SPYI", "NEOS S&P 500 High Income ETF", 0),
    ("US", "QDTE", "Roundhill Innovation-100 0DTE Covered Call Strategy ETF", 0),
    ("US", "XDTE", "Roundhill S&P 500 0DTE Covered Call Strategy ETF", 0),
    ("US", "TSLY", "YieldMax TSLA Option Income Strategy ETF", 0),
    ("US", "NVDY", "YieldMax NVDA Option Income Strategy ETF", 0),
    ("US", "MAGY", "Roundhill Magnificent Seven Covered Call ETF", 0),
    ("US", "BCCC", "Global X Bitcoin Covered Call ETF", 0),
]


def _review_reason(f: dict) -> str:
    if f["is_new"]:
        return "신규 상장"
    if f.get("status") == "auto":
        return "메타 없음 — 이름 기반 추정"
    return "공시·기사 기반 — 투자설명서 확인 필요"


def main() -> int:
    sys.path.insert(0, str(ROOT / "src"))  # 소스 트리에서 바로 실행
    from ccboard import classify as C
    from ccboard import metrics as M
    from ccboard.build import compute_fund

    rng = np.random.default_rng(11)
    idx = pd.bdate_range(end="2026-12-04", periods=900)

    def gbm(mu, vol):
        r = rng.normal(mu / 252, vol / np.sqrt(252), len(idx))
        return pd.Series(r, index=idx)

    bench_r, bench_out = {}, {"fx": {}}
    for k, (lab, cur, mu, vol) in BENCH.items():
        r = gbm(mu, vol)
        bench_r[k] = r
        tr = (1 + r).cumprod() * 100
        px = (1 + r - (0.018 if cur == "KRW" else 0.013) / 252).cumprod() * 100
        bench_out[k] = {"label": lab, "currency": cur,
                        "price": {**M.to_series_json(px, 2), "src": "SAMPLE", "note": ""},
                        "tr": {**M.to_series_json(tr, 2), "src": "SAMPLE", "note": "샘플"}}
    fx = (1 + gbm(0.01, 0.08)).cumprod() * 1350
    bench_out["fx"]["USDKRW"] = M.to_series_json(fx, 2)
    bench_out["volatility"] = {}
    for k, lab, base in (("VIX", "VIX (S&P500)", 17), ("VXN", "VXN (나스닥100)", 21), ("VKOSPI", "VKOSPI (코스피200)", 20)):
        v = pd.Series(base + np.cumsum(rng.normal(0, 0.8, len(idx))), index=idx).clip(9, 60)
        bench_out["volatility"][k] = {"label": lab, **M.to_series_json(v, 2)}

    kw = C.load_yaml("config/keywords.yaml")
    meta = C.load_yaml("data/strategy_meta.yaml")
    bench_tr = {k: (1 + v).cumprod() * 100 for k, v in bench_r.items()}
    funds = []
    (OUT / "series").mkdir(parents=True, exist_ok=True)
    for mk, t, name, aum in SAMPLES:
        f = {"id": f"{mk}:{t}", "market": mk, "ticker": t, "name": name,
             "currency": "KRW" if mk == "KR" else "USD", "yf": f"{t}.KS" if mk == "KR" else t}
        f.update(C.classify(mk, t, name, kw))
        f["issuer"] = C.issuer_of(mk, name)
        C.merge_meta(f, meta)
        b = f.get("benchmark") or "NDX"
        br = bench_r[b]
        ratio = (f.get("call_ratio_pct") if isinstance(f.get("call_ratio_pct"), (int, float)) else 60) / 100
        prem = (f.get("target_premium_pct") or 12) / 100 / 252
        r = (1 - ratio) * br + ratio * np.minimum(br, 0.012) + prem + rng.normal(0, 0.001, len(idx))
        if f["type2"] == "단일종목":
            r = r * 2.2
        start = rng.integers(0, 500)
        r = r.iloc[start:]
        div = pd.Series(0.0, index=r.index)
        pay = r.index[r.index.is_month_end | (pd.Series(r.index.day, index=r.index) >= 26).values]
        pay = set(pd.Series(pay).groupby([pd.Series(pay).dt.year, pd.Series(pay).dt.month]).first())
        lvl = 10000.0 if mk == "KR" else 50.0
        px_vals = []
        for d, rr in r.items():
            lvl = lvl * (1 + rr)
            if d in pay:
                amt = lvl * (prem * 21 + 0.001)
                div[d] = amt
                lvl -= amt
            px_vals.append(lvl)
        close = pd.Series(px_vals, index=r.index)
        if f["type2"] == "단일종목" or (mk == "US" and t in ("QDTE", "XDTE")):  # 주배당 샘플
            div = pd.Series(0.0, index=r.index)
            for d in r.index[r.index.day_of_week == 3]:
                div[d] = close[d] * (prem * 5 + 0.0005)
        volume = pd.Series(rng.integers(2e5, 3e6, len(close)), index=close.index).astype(float)
        if mk == "KR":
            f["aum_krw_100m"] = aum
            f["price"] = float(close.iloc[-1])
            f["nav"] = float(close.iloc[-1]) * (1 - rng.normal(0, 0.002))
        else:
            f["aum_usd"] = float(rng.integers(1, 400)) * 1e8
            f["expense_ratio"] = round(float(rng.choice([0.0035, 0.006, 0.0068, 0.0097, 0.0099])), 4)
        f["first_seen"] = "2026-01-01"
        f["is_new"] = bool(start > 470)
        compute_fund(f, close, div, volume, bench_tr, "tr", OUT)
        f["dist_source"] = "SEIBro" if mk == "KR" else "yfinance"
        f["price_asof"] = close.index[-1].strftime("%Y-%m-%d")
        if f["tax_code"] == "KR_DOMESTIC":
            f["taxable_share_ttm"] = round(float(rng.uniform(0, 12)), 1)
        last_amt = float(div[div > 0].iloc[-1]) if (div > 0).any() else None
        f["next_dist"] = ({"record": "2026-12-15", "pay": "2026-12-17", "amount": round(last_amt, 2)}
                          if last_amt and mk == "KR" else None)
        funds.append({k: M.clean(v) for k, v in f.items()})

    review = [{"id": f["id"], "name": f["name"], "market": f["market"], "first_seen": f["first_seen"],
               "reason": _review_reason(f)}
              for f in funds if f["is_new"] or not f["verified"]]
    _write(C, funds, review, bench_out)
    print("sample written:", len(funds))
    return 0


def _write(C, funds: list[dict], review: list[dict], bench_out: dict) -> None:
    def dump(name: str, obj) -> None:
        (OUT / name).write_text(json.dumps(obj, ensure_ascii=False), encoding="utf-8")

    dump("universe.json", {"funds": funds})
    dump("benchmarks.json", bench_out)
    dump("review_queue.json", {"items": review, "delisted": []})
    dump("diagnostics.json", {
        "price_asof": "2026-12-04", "funds": {"KR": 13, "US": 12},
        "quality": {"tr": 25, "price_only": 0, "no_data": 0, "error": 0},
        "dist_source": {"SEIBro": 13, "yfinance": 12, "수동 CSV": 0, "None": 0}, "kr_taxable_known": 8,
        "meta_status": {"verified": 0, "reported": 17, "auto": 8}, "stale_price": [],
        "benchmarks": {k: {"price": "SAMPLE", "tr": "SAMPLE"} for k in BENCH},
        "volatility": ["VIX", "VXN", "VKOSPI"]})
    dump("tax.json", C.load_yaml("config/tax.yaml"))
    dump("changelog.json", {"events": [
        {"d": "2026-11-28", "id": "KR:0262B0", "name": "TIGER 200커버드콜액티브", "type": "편입",
         "detail": "신규 탐지 (샘플)"},
        {"d": "2026-11-20", "id": "US:QYLG", "name": "Global X Nasdaq 100 Covered Call & Growth ETF",
         "type": "메타변경", "detail": "status: auto → reported (샘플)"}]})
    dump("filings.json", {"scanned": None, "status": {}, "items": []})
    dump("meta.json", {
        "updated_kst": "SAMPLE", "sample": True, "price_asof": "2026-12-04", "health": "ok", "fails": [],
        "counts": {"KR": sum(f["market"] == "KR" for f in funds), "US": sum(f["market"] == "US" for f in funds),
                   "new": sum(bool(f["is_new"]) for f in funds), "review": len(review)},
        "status": {"note": "샘플 데이터"}})


if __name__ == "__main__":
    sys.exit(main())
