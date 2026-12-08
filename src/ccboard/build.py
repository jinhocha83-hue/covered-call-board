"""일일 빌드: 유니버스 탐지 → 분류 → 가격/분배 → 지표 → docs/data/*.json

실행: python -m ccboard.build            (PYTHONPATH=src)
옵션: --skip-prices  (유니버스/분류만)  --info  (US 기본정보 강제 갱신)
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import time
import traceback
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pandas as pd

from . import classify as C
from . import kr_dist as KD
from . import metrics as M
from . import sources as S

ROOT = Path(__file__).resolve().parents[2]
OUT = ROOT / "docs" / "data"
STATE = ROOT / "data" / "state.json"
KST = timezone(timedelta(hours=9))
NEW_DAYS = 30
LISTING_REFRESH_DAYS = 7  # 상장일 캐시 주기(정적 정보 — 주 1회면 충분)


def jdump(path: Path, obj) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(obj, ensure_ascii=False, separators=(",", ":"), default=str), encoding="utf-8")


def load_json(path: Path, default):
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except Exception:  # noqa: BLE001
        return default


# ------------------------------------------------------------------ universe
def build_universe(kw, overrides, status) -> list[dict]:
    funds: list[dict] = []
    prev = {f["id"]: f for f in load_json(OUT / "universe.json", {"funds": []})["funds"]}

    # 국내
    try:
        try:
            kr = S.naver_etf_list()
            status["kr_list"] = "naver ok"
        except Exception as e:  # noqa: BLE001
            kr = S.krx_openapi_etf_list()
            status["kr_list"] = f"krx_openapi ok (naver 실패: {e})"
        inc, exc = set(overrides["include"]["kr"] or []), set(overrides["exclude"]["kr"] or [])
        for _, r in kr.iterrows():
            code, name = str(r["code"]), str(r["name"])
            if code in exc or not (code in inc or C.is_candidate("KR", name, kw)):
                continue
            funds.append({"id": f"KR:{code}", "market": "KR", "ticker": code, "name": name,
                          "yf": f"{code}.KS", "price": _num(r.get("price")), "nav": _num(r.get("nav")),
                          "aum_krw_100m": _num(r.get("aum_krw_100m")), "currency": "KRW"})
    except Exception as e:  # noqa: BLE001
        status["kr_list"] = f"FAIL → 직전 유니버스 유지: {e}"
        funds += [f for f in prev.values() if f["market"] == "KR"]

    # 미국
    try:
        us = S.nasdaq_symbol_directory()
        status["us_list"] = "nasdaqtrader ok"
        inc, exc = set(overrides["include"]["us"] or []), set(overrides["exclude"]["us"] or [])
        for _, r in us.iterrows():
            t, name = str(r["ticker"]), str(r["name"])
            if t in exc or not (t in inc or C.is_candidate("US", name, kw)):
                continue
            funds.append({"id": f"US:{t}", "market": "US", "ticker": t, "name": name, "yf": t,
                          "exchange": r["exchange"], "currency": "USD"})
    except Exception as e:  # noqa: BLE001
        status["us_list"] = f"FAIL → 직전 유니버스 유지: {e}"
        funds += [f for f in prev.values() if f["market"] == "US"]
    return funds


def _num(x):
    try:
        return float(str(x).replace(",", ""))
    except Exception:  # noqa: BLE001
        return None


# ------------------------------------------------------------------ main
def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--skip-prices", action="store_true")
    ap.add_argument("--info", action="store_true")
    ap.add_argument("--listing", action="store_true", help="상장일 캐시 강제 갱신")
    a = ap.parse_args(argv)

    kw = C.load_yaml("config/keywords.yaml")
    bcfg = C.load_yaml("config/benchmarks.yaml")
    meta = C.load_yaml("data/strategy_meta.yaml")
    overrides = C.load_yaml("data/overrides.yaml")
    state = load_json(STATE, {"funds": {}, "info": {}, "info_refreshed": None, "baseline_done": False})
    if state.get("baseline_done") and not any(v.get("baseline") for v in state["funds"].values()):
        # 기준선 플래그 도입 전 상태: 이미 있던 종목은 기준선 편입으로 본다(전 종목 '신규' 방지)
        for v in state["funds"].values():
            v["baseline"] = True
    status: dict = {}
    today = datetime.now(KST).strftime("%Y-%m-%d")

    prev_funds = {f["id"]: f for f in load_json(OUT / "universe.json", {"funds": []})["funds"]}
    if load_json(OUT / "meta.json", {}).get("sample"):
        # 첫 실데이터 실행: 샘플 흔적 제거(변경이력·시계열 오염 방지)
        import shutil
        prev_funds = {}
        for sub in ("series", "dist"):
            shutil.rmtree(OUT / sub, ignore_errors=True)
        for fn in ("changelog.json", "universe.json"):
            (OUT / fn).unlink(missing_ok=True)
        status["bootstrap"] = "샘플 데이터 제거 후 첫 실데이터 빌드"
    funds = build_universe(kw, overrides, status)

    # 분류 + 메타 병합 + 신규 판정
    for f in funds:
        f.update(C.classify(f["market"], f["ticker"], f["name"], kw))
        f["issuer"] = C.issuer_of(f["market"], f["name"])
        C.merge_meta(f, meta)
        st = state["funds"].setdefault(f["id"], {"first_seen": today})
        if not state["baseline_done"]:
            st["baseline"] = True  # 첫 실데이터 빌드 = 기준선 편입 → 신규 배지 제외
        st["last_seen"] = today
        st["name"] = f["name"]
        f["first_seen"] = st["first_seen"]
        f["is_new"] = state["baseline_done"] and not st.get("baseline") and (
            datetime.fromisoformat(today) - datetime.fromisoformat(st["first_seen"])).days <= NEW_DAYS
    state["baseline_done"] = True
    live_ids = {f["id"] for f in funds}
    delisted = [{"id": k, **v} for k, v in state["funds"].items() if k not in live_ids]

    # US 기본정보(AUM/보수/설정일) — 주 1회 캐시
    need_info = a.info or not state.get("info_refreshed") or (
        datetime.fromisoformat(today) - datetime.fromisoformat(state["info_refreshed"])).days >= 7
    if need_info and not a.skip_prices:
        n_ok = 0
        for f in funds:
            if f["market"] != "US":
                continue
            try:
                state["info"][f["id"]] = S.yf_info(f["yf"])
                n_ok += 1
                time.sleep(0.4)
            except Exception:  # noqa: BLE001
                pass
        state["info_refreshed"] = today
        status["us_info"] = f"refreshed {n_ok}"
    for f in funds:
        info = state["info"].get(f["id"], {})
        for k in ("aum_usd", "expense_ratio", "inception", "issuer"):
            if info.get(k) is not None and (k != "issuer" or f["market"] == "US"):
                f[k] = info[k]

    # 상장일 — 국내는 첫 거래일(네이버), 미국은 운용 설정일(yfinance). 주 1회 캐시
    if not a.skip_prices or a.listing:
        refresh_listing_dates(funds, state, status, today, force=a.listing)

    # 기초지수
    bench_out, bench_tr = {}, {}
    if not a.skip_prices:
        bench_out, bench_tr = build_benchmarks(bcfg, status)

    # 국내 분배금(SEIBro → 수동 CSV 우선, 실패 시 캐시) + 과세표준액
    kr_ctx = {"seibro": {}, "manual": KD.load_manual(), "taxable": KD.load_taxable(), "today": datetime.now(KST).date()}
    if not a.skip_prices and any(f["market"] == "KR" for f in funds):
        try:
            kr_ctx["seibro"] = KD.refresh_seibro(kr_ctx["today"], status)
        except Exception as e:  # noqa: BLE001
            status["kr_dist_seibro"] = f"FAIL {e} → 캐시 사용"
            kr_ctx["seibro"] = KD.load_cached()

    # 가격·분배·지표
    if a.skip_prices:  # 지표는 직전 값 유지
        keep = ("perf", "vol_1y", "mdd_1y", "dist_yield_ttm", "dist_count_ttm", "dist_last", "price_chg_1y", "dist_contrib_1y", "dist_freq",
                "payout_timing", "target_achievement", "atv20", "premium_discount", "excess_1y", "up_capture", "down_capture",
                "erosion_alert", "erosion_reasons", "data_quality", "dist_source", "taxable_share_ttm", "next_dist",
                "last_close", "listing_date_est", "price_asof", "listing_date", "listing_date_src")
        for f in funds:
            for k in keep:
                if k in prev_funds.get(f["id"], {}) and k not in f:
                    f[k] = prev_funds[f["id"]][k]
    if not a.skip_prices:
        hist = {}
        try:
            hist = S.yf_history([f["yf"] for f in funds])
            status["prices"] = f"yfinance {len(hist)}/{len(funds)}"
        except Exception as e:  # noqa: BLE001
            status["prices"] = f"FAIL yfinance: {e}"
        for f in funds:
            try:
                attach_perf(f, hist.get(f["yf"]), bench_tr, kr_ctx)
            except Exception:  # noqa: BLE001
                f["data_quality"] = "error"
                traceback.print_exc()

    # 상장일 확정 — 캐시(실측) → 미국 설정일 → 가격 이력 시작일(추정)
    for f in funds:
        e = (state.get("listing") or {}).get(f["id"], {})
        d, src = e.get("d"), e.get("src")
        if not d and f.get("inception"):
            d, src = f["inception"], "설정일"
        if not d and f.get("listing_date_est"):
            d, src = f["listing_date_est"], "첫 거래일"
        if d:
            f["listing_date"], f["listing_date_src"] = d, src

    # 리뷰 큐: 신규 or 메타 미확인
    review = [{"id": f["id"], "name": f["name"], "market": f["market"], "first_seen": f["first_seen"],
               "reason": "신규 상장" if f.get("is_new") else ("메타 없음 — 이름 기반 추정" if f.get("status") == "auto" else "공시·기사 기반 — 투자설명서 확인 필요")}
              for f in funds if f.get("is_new") or not f.get("verified")]
    review.sort(key=lambda r: (r["reason"] != "신규 상장", r["market"], r["name"]))
    write_changelog(prev_funds, funds, today)

    funds.sort(key=lambda f: (f["market"], -(f.get("aum_krw_100m") or (f.get("aum_usd") or 0) / 1e8)))
    jdump(OUT / "universe.json", {"funds": [{k: M.clean(v) for k, v in f.items()} for f in funds]})
    jdump(OUT / "review_queue.json", {"items": review, "delisted": delisted})
    jdump(OUT / "tax.json", C.load_yaml("config/tax.yaml"))
    if bench_out:
        jdump(OUT / "benchmarks.json", bench_out)
    diag = diagnostics(funds, bench_out, status)
    jdump(OUT / "diagnostics.json", diag)
    health = summarize_health(status)
    jdump(OUT / "meta.json", {
        "updated_kst": datetime.now(KST).strftime("%Y-%m-%d %H:%M"),
        **health,
        "sample": False,
        "price_asof": diag.get("price_asof"),
        "counts": {"KR": sum(f["market"] == "KR" for f in funds), "US": sum(f["market"] == "US" for f in funds),
                   "new": sum(bool(f.get("is_new")) for f in funds), "review": len(review)},
        "status": status,
    })
    jdump(STATE, state)
    print(json.dumps(status, ensure_ascii=False, indent=1))
    return 0


def refresh_listing_dates(funds: list[dict], state: dict, status: dict, today: str, force: bool = False) -> None:
    """상장일 수집·캐시(state['listing']).

    국내: 네이버 일별시세의 첫 거래일(=상장일) — 5년 제한 없이 전 이력을 본다.
    미국: yfinance fundInceptionDate(운용 설정일) — 설정일이 상장일과 사실상 같다.
    값이 없는 종목이 생기면 주기를 기다리지 않고 그 종목만 채운다.
    """
    lst = state.setdefault("listing", {})
    last = state.get("listing_refreshed")
    due = (force or not last or not all(f["id"] in lst for f in funds)
           or (datetime.fromisoformat(today) - datetime.fromisoformat(last)).days >= LISTING_REFRESH_DAYS)
    if not due:
        return
    n_ok = n_fail = 0
    for f in funds:
        fid = f["id"]
        if f["market"] == "KR":
            if lst.get(fid, {}).get("d"):
                n_ok += 1
                continue
            try:
                lst[fid] = {"d": S.naver_first_trade_date(f["ticker"]), "src": "상장일"}
                n_ok += 1
                time.sleep(0.15)
            except Exception:  # noqa: BLE001
                n_fail += 1
        else:
            info = (state.get("info") or {}).get(fid) or {}
            d = info.get("inception") or info.get("first_trade_date")
            if d:
                lst[fid] = {"d": d, "src": "설정일"}
                n_ok += 1
    state["listing_refreshed"] = today
    status["listing_dates"] = f"ok {n_ok}" if not n_fail else f"ok {n_ok} · 실패 {n_fail}(직전 값·가격이력 유지)"


def diagnostics(funds: list[dict], bench_out: dict, status: dict) -> dict:
    """첫 실행·장애 점검용 커버리지 리포트 (review.html 에 표시)."""
    def cnt(pred):
        return sum(1 for f in funds if pred(f))
    asof = sorted([f["price_asof"] for f in funds if f.get("price_asof")])
    out = {
        "price_asof": asof[-1] if asof else None,
        "funds": {"KR": cnt(lambda f: f["market"] == "KR"), "US": cnt(lambda f: f["market"] == "US")},
        "quality": {q: cnt(lambda f, q=q: f.get("data_quality") == q) for q in ("tr", "price_only", "no_data", "error")},
        "dist_source": {s: cnt(lambda f, s=s: f.get("dist_source") == s) for s in ("SEIBro", "수동 CSV", "yfinance", None)},
        "kr_taxable_known": cnt(lambda f: f.get("taxable_share_ttm") is not None),
        "listing_date": {s_: cnt(lambda f, s_=s_: f.get("listing_date_src") == s_)
                         for s_ in ("상장일", "설정일", "첫 거래일")},
        "listing_date_missing": [f["id"] for f in funds if not f.get("listing_date")][:50],
        "meta_status": {s: cnt(lambda f, s=s: f.get("status") == s) for s in ("verified", "reported", "auto")},
        "stale_price": [f["id"] for f in funds if f.get("price_asof") and asof and f["price_asof"] < asof[-1][:8] + "01"][:50],
        "benchmarks": {k: {b: (v.get(b) or {}).get("src") for b in ("price", "tr")} for k, v in bench_out.items() if k not in ("fx", "volatility")},
        "volatility": sorted((bench_out.get("volatility") or {}).keys()),
    }
    out["dist_source"] = {str(k): v for k, v in out["dist_source"].items()}
    return out


WATCH = ["name", "ratio_type", "call_ratio_pct", "target_premium_pct", "tenor", "structure", "option_instrument", "status"]


def write_changelog(prev: dict, funds: list[dict], today: str) -> None:
    """신규 편입·목록 이탈·명칭/전략 메타 변경 이력 (최근 1000건)."""
    path = OUT / "changelog.json"
    log = load_json(path, {"events": []})["events"]
    if prev:  # 첫 실행은 기준선
        cur = {f["id"]: f for f in funds}
        for i, f in cur.items():
            if i not in prev:
                log.append({"d": today, "id": i, "name": f["name"], "type": "편입", "detail": "신규 탐지"})
                continue
            for k in WATCH:
                a, b = prev[i].get(k), f.get(k)
                if a != b and not (a is None and b is None):
                    log.append({"d": today, "id": i, "name": f["name"], "type": "명칭변경" if k == "name" else "메타변경",
                                "detail": f"{k}: {a} → {b}"})
        for i, f in prev.items():
            if i not in cur:
                log.append({"d": today, "id": i, "name": f["name"], "type": "이탈", "detail": "목록에서 사라짐(상장폐지·명칭변경 의심)"})
    jdump(path, {"events": log[-1000:]})


def summarize_health(status: dict) -> dict:
    """status 문자열의 수준 표기로 보드 헬스를 판정한다.

    - FAIL: 핵심 데이터(목록·가격·기초지수·환율)를 끝내 받지 못한 경우 → degraded/error
    - WARN: optional 패널(변동성 등) 미수집 — 보드는 정상, 참고용으로만 남긴다
    - ok / fallback / skip: 정상 (1순위 실패 후 대체 소스에서 성공한 경우 포함)
    """
    fails = [k for k, v in status.items() if str(v).startswith("FAIL")]
    warnings = [k for k, v in status.items() if str(v).startswith("WARN")]
    health = "ok" if not fails else ("degraded" if len(fails) <= 3 else "error")
    return {"health": health, "fails": fails, "warnings": warnings}


def _skip_reason(src: dict) -> str | None:
    """키가 없어 건너뛰는 소스 — 실패가 아니라 'skip'으로 기록한다."""
    if src.get("source") == "krx_openapi" and not os.environ.get("KRX_API_KEY"):
        return "skip KRX_API_KEY 미설정"
    return None


def build_benchmarks(bcfg, status):
    """기초지수 시계열 수집 — 소스 폴백.

    1순위 소스가 실패하고 뒤 소스에서 성공하면 'fallback'(정상)으로 기록하고 장애로 세지 않는다.
    모든 소스가 실패한 항목만 'FAIL'로 집계한다.
    """
    out, tr_map = {"fx": {}}, {}
    for key, cfg in bcfg.items():
        if key in ("fx", "volatility"):
            continue
        item = {"label": cfg["label"], "currency": cfg["currency"]}
        for basis in ("price", "tr"):
            got, tried = None, []
            for src in cfg[basis]:
                skip = _skip_reason(src)
                if skip:
                    continue
                try:
                    s = _fetch_index(src)
                    item[basis] = {**M.to_series_json(s.iloc[-1300:], 2), "src": src["symbol"], "note": src.get("note", "")}
                    if basis == "tr":
                        tr_map[key] = s
                    got = src["symbol"]
                    break
                except Exception as e:  # noqa: BLE001
                    tried.append(f"{src['symbol']}: {e}")
            if got:
                status[f"bench_{key}_{basis}"] = f"ok {got}" if not tried else f"fallback {got} ← 실패: {'; '.join(tried)}"
            else:
                status[f"bench_{key}_{basis}"] = (f"FAIL 모든 소스 실패: {'; '.join(tried)}" if tried
                                                  else "FAIL 사용 가능한 소스 없음(KRX_API_KEY 미설정)")
        out[key] = item
    out["volatility"] = {}
    for key, cfg in (bcfg.get("volatility") or {}).items():
        optional = bool(cfg.get("optional"))
        got, tried = None, []
        for src in cfg["tries"]:
            if _skip_reason(src):
                continue
            try:
                s = _fetch_index(src)
                out["volatility"][key] = {"label": cfg["label"], **M.to_series_json(s.iloc[-800:], 2)}
                got = src["symbol"]
                break
            except Exception as e:  # noqa: BLE001
                tried.append(f"{src['symbol']}: {e}")
        if got:
            status[f"vol_{key}"] = f"ok {got}" if not tried else f"fallback {got} ← 실패: {'; '.join(tried)}"
        else:
            # optional 패널은 미수집이어도 WARN(참고) — 전체 보드를 '수집 장애'로 만들지 않는다
            level = "WARN" if optional else "FAIL"
            detail = "; ".join(tried) or "무료 원천 없음(KRX_API_KEY 미설정)"
            status[f"vol_{key}"] = f"{level} 지수 미수집 → 패널 제외: {detail}"
    try:
        fx = _fetch_index(bcfg["fx"]["USDKRW"])
        out["fx"]["USDKRW"] = M.to_series_json(fx.iloc[-1300:], 2)
        status["fx"] = "ok"
    except Exception as e:  # noqa: BLE001
        status["fx"] = f"FAIL {e}"
    return out, tr_map


def _fetch_index(src) -> pd.Series:
    if src["source"] == "krx_openapi":
        return S.krx_index_series(src["endpoint"], src.get("names") or [src["symbol"]])
    if src["source"] == "naver_index":
        return S.naver_index_close(src["symbol"])
    h = S.yf_history([src["symbol"]]).get(src["symbol"])
    if h is None:
        raise RuntimeError("no data")
    return h["adj"] if src["source"] == "yfinance_adj" else h["close"]


def attach_perf(f: dict, h: pd.DataFrame | None, bench_tr: dict, kr_ctx: dict | None = None) -> None:
    vol, div, src = None, None, None
    if h is None or h.empty:
        if f["market"] != "KR":
            f["data_quality"] = "no_data"
            return
        close = S.naver_daily_close(f["ticker"])  # 가격(분배 미반영)
    else:
        close = h["close"]
        vol = h["volume"] if "volume" in h else None
        if (h["div"].fillna(0) > 0).any():
            div, src = h["div"], "yfinance"
    close = close.dropna()
    if f["market"] == "KR" and kr_ctx is not None:
        events, ksrc = KD.combine(f["ticker"], kr_ctx["seibro"], kr_ctx["manual"], kr_ctx["taxable"])
        if events:  # 국내는 공시 원천(SEIBro/수동)을 yfinance보다 우선
            div, src = KD.ex_date_series(events, close.index), ksrc
            f["taxable_share_ttm"] = KD.taxable_share_ttm(events, kr_ctx["today"])
            nd = KD.next_distribution(events, kr_ctx["today"])
            f["next_dist"] = {k: nd.get(k) for k in ("record", "pay", "amount")} if nd else None
    # 분배 이력이 없는데 1년 이상 상장 → 분배금 미수집 의심(TR 아님)
    quality = "tr" if src or len(close) <= 252 else "price_only"
    f["dist_source"] = src
    compute_fund(f, close, div, vol, bench_tr, quality, OUT)
    f["price_asof"] = close.index[-1].strftime("%Y-%m-%d")


def compute_fund(f: dict, close: pd.Series, div, vol, bench_tr: dict, quality: str, out_dir: Path) -> None:
    """지표 계산 + series/dist 파일 기록 (샘플 생성기와 공용)."""
    close = close.dropna()
    tr = M.tr_from_price_and_div(close, div)
    f["data_quality"] = quality
    f["last_close"] = round(float(close.iloc[-1]), 4)
    f["listing_date_est"] = close.index[0].strftime("%Y-%m-%d")
    f["perf"] = M.period_returns(tr)
    f.update(M.risk_stats(tr))
    f["dist_yield_ttm"] = M.dist_yield_ttm(close, div)
    f["dist_count_ttm"] = M.dist_count_ttm(div) if div is not None else None
    f["dist_last"] = M.dist_recent(close, div, f["dist_count_ttm"])
    f["price_chg_1y"] = M.nav_erosion(close)
    # 수익률 분해: TR ≈ 가격 + 분배 기여
    if f["perf"].get("1y") is not None and f["price_chg_1y"] is not None:
        f["dist_contrib_1y"] = round(f["perf"]["1y"] - f["price_chg_1y"], 2)
    f["dist_freq"], f["payout_timing"] = M.dist_pattern(div)
    tp = f.get("target_premium_pct")
    if isinstance(tp, (int, float)) and tp > 0 and f["dist_yield_ttm"] and len(close) > 240:
        f["target_achievement"] = round(f["dist_yield_ttm"] / tp * 100, 0)
    atv = M.avg_trading_value(close, vol)
    if atv is not None:
        f["atv20"] = round(atv / (1e8 if f["market"] == "KR" else 1e6), 2)  # KR 억원, US $M
    if f["market"] == "KR" and f.get("nav") and f.get("price"):
        f["premium_discount"] = round((f["price"] / f["nav"] - 1) * 100, 2)
    b = f.get("benchmark")
    btr1 = None
    if b in bench_tr:
        btr = bench_tr[b]
        bperf = M.period_returns(btr.reindex(tr.index, method="ffill").dropna())
        btr1 = bperf.get("1y")
        f["excess_1y"] = round(f["perf"]["1y"] - btr1, 2) if "1y" in f["perf"] and btr1 is not None else None
        f.update(M.capture(tr, btr))
    reasons = M.erosion_check(f["perf"], f["price_chg_1y"], f["dist_yield_ttm"], btr1)
    f["erosion_alert"] = bool(reasons)
    f["erosion_reasons"] = reasons
    key = f["id"].replace(":", "_")
    jdump(out_dir / "series" / f"{key}.json",
          {"tr": M.to_series_json(tr.iloc[-1300:]), "px": M.to_series_json(close.iloc[-1300:]), "q": quality})
    jdump(out_dir / "dist" / f"{key}.json", M.dist_history(close, div))


if __name__ == "__main__":
    sys.exit(main())
