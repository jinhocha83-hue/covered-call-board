"""성과 지표. 입력은 모두 TR(분배 재투자) 기준 시계열."""
from __future__ import annotations

import math

import numpy as np
import pandas as pd

PERIODS = {"1m": 21, "3m": 63, "6m": 126, "1y": 252, "3y": 756}


def period_returns(tr: pd.Series) -> dict:
    tr = tr.dropna()
    out = {}
    if tr.empty:
        return out
    last = tr.iloc[-1]
    for k, n in PERIODS.items():
        if len(tr) > n:
            out[k] = round((last / tr.iloc[-n - 1] - 1) * 100, 2)
    prev = tr[tr.index.year < tr.index[-1].year]
    if len(prev):
        out["ytd"] = round((last / prev.iloc[-1] - 1) * 100, 2)
    out["since"] = round((last / tr.iloc[0] - 1) * 100, 2)
    return out


def risk_stats(tr: pd.Series, days: int = 252) -> dict:
    tr = tr.dropna().iloc[-days - 1:]
    if len(tr) < 40:
        return {}
    r = tr.pct_change(fill_method=None).dropna()
    vol = r.std() * math.sqrt(252) * 100
    dd = (tr / tr.cummax() - 1).min() * 100
    return {"vol_1y": round(float(vol), 2), "mdd_1y": round(float(dd), 2)}


def capture(fund_tr: pd.Series, bench_tr: pd.Series) -> dict:
    """월간 수익률 기준 상승/하락 포착률(%)."""
    f = _month_end_returns(fund_tr)
    b = _month_end_returns(bench_tr.reindex(fund_tr.index, method="ffill"))
    df = pd.concat([f, b], axis=1, keys=["f", "b"]).dropna().iloc[-36:]
    if len(df) < 6:
        return {}
    up, dn = df[df.b > 0], df[df.b < 0]
    res = {}
    if len(up) >= 2 and up.b.mean() != 0:
        res["up_capture"] = round(float(up.f.mean() / up.b.mean() * 100), 1)
    if len(dn) >= 2 and dn.b.mean() != 0:
        res["down_capture"] = round(float(dn.f.mean() / dn.b.mean() * 100), 1)
    return res


def _month_end_returns(s: pd.Series) -> pd.Series:
    """일별 시계열 → 월별 마지막 값의 수익률(NaN 은 건너뛴다).

    월말 값은 groupby(월).last() 로 뽑는다 — `resample("ME")` 는 pandas 내부에서 NumPy timedelta
    경고를 내는 버전이 있어(결과는 동일) 쓰지 않는다.
    """
    s = s.dropna()
    return s.groupby(s.index.to_period("M")).last().pct_change(fill_method=None)


def dist_yield_ttm(close: pd.Series, div: pd.Series) -> float | None:
    if div is None or close.dropna().empty:
        return None
    end = close.index[-1]
    d = div[(div.index > end - pd.Timedelta(365, "D")) & (div > 0)]
    if d.empty:
        return None
    return round(float(d.sum() / close.dropna().iloc[-1] * 100), 2)


def dist_count_ttm(div: pd.Series) -> int:
    if div is None or div.empty:
        return 0
    end = div.index[-1]
    return int(((div.index > end - pd.Timedelta(365, "D")) & (div > 0)).sum())


def dist_recent(close: pd.Series, div: pd.Series | None, count_ttm: int | None = None) -> dict | None:
    """직전 분배 1회의 분배율(%)과 그 연환산 분배율(%/년).

    - pct: 직전 분배금 ÷ 분배락 전일 종가 * 100 (회차 분배율)
    - annualized: pct * 최근 1년 지급횟수 — 최근 분배 속도를 1년 기준으로 환산한 값
      (월배당 12, 주배당 52, 분기 4 …). 1년 분배율(TTM)과 나란히 보면 분배금의 최근 추세를 알 수 있다.
    """
    if div is None:
        return None
    d = div[div > 0]
    if d.empty:
        return None
    last = d.index[-1]
    prev = close[close.index < last].dropna()
    if prev.empty:
        return None
    pct = float(d.iloc[-1]) / float(prev.iloc[-1]) * 100
    n = int(count_ttm) if count_ttm else int(dist_count_ttm(div))
    n = max(n, 1)
    return {"date": last.strftime("%Y-%m-%d"), "amount": round(float(d.iloc[-1]), 4),
            "pct": round(pct, 3), "n": n, "annualized": round(pct * n, 2)}


def tr_from_price_and_div(close: pd.Series, div: pd.Series | None) -> pd.Series:
    """가격 + 분배금으로 TR 지수 재구성(분배락일 재투자)."""
    close = close.dropna()
    if div is None:
        return close / close.iloc[0] * 100
    d = div.reindex(close.index).fillna(0)
    r = (close + d) / close.shift(1) - 1
    r.iloc[0] = 0
    return (1 + r).cumprod() * 100


def nav_erosion(close: pd.Series, days: int = 252) -> float | None:
    """1년 가격(분배 제외) 변화 — 원금 잠식 정도 확인용."""
    c = close.dropna()
    if len(c) <= days:
        return None
    return round(float((c.iloc[-1] / c.iloc[-days - 1] - 1) * 100), 2)


def to_series_json(s: pd.Series, decimals: int = 4) -> dict:
    s = s.dropna()
    return {"d": [x.strftime("%Y-%m-%d") for x in s.index],
            "v": [round(float(v), decimals) for v in s.values]}


def clean(x):
    if isinstance(x, float) and (np.isnan(x) or np.isinf(x)):
        return None
    return x


# ---------------------------------------------------------------- 분배 구조
def dist_history(close: pd.Series, div: pd.Series | None, months: int = 24) -> dict:
    """월별 분배금·분배율(% of 직전 종가) + 개별 이벤트. 주배당은 월 합산."""
    if div is None:
        return {"m": [], "amt": [], "pct": [], "n": [], "events": []}
    d = div[div > 0]
    if d.empty:
        return {"m": [], "amt": [], "pct": [], "n": [], "events": []}
    px_before = close.shift(1).reindex(d.index).fillna(close.reindex(d.index))
    ev = pd.DataFrame({"amt": d, "pct": d / px_before * 100})
    ev = ev[ev.index > ev.index[-1] - pd.DateOffset(months=months)]
    g = ev.groupby(ev.index.to_period("M"))
    return {
        "m": [str(p) for p in g.size().index],
        "amt": [round(float(x), 4) for x in g["amt"].sum()],
        "pct": [round(float(x), 3) for x in g["pct"].sum()],
        "n": [int(x) for x in g.size()],
        "events": [{"d": i.strftime("%Y-%m-%d"), "amt": round(float(r.amt), 4), "pct": round(float(r.pct), 3)}
                   for i, r in ev.iterrows()],
    }


WEEKDAY = ["월", "화", "수", "목", "금", "토", "일"]


def dist_pattern(div: pd.Series | None) -> tuple[str | None, str | None]:
    """(분배주기, 지급시점[분배락 기준])"""
    if div is None:
        return None, None
    d = div[div > 0]
    if d.empty:
        return None, None
    d = d[d.index > d.index[-1] - pd.Timedelta(365, "D")]
    n = len(d)
    if n >= 40:
        wd = pd.Series(d.index.weekday).mode().iloc[0]
        return "주배당", f"매주 {WEEKDAY[wd]}요일"
    freq = "월배당" if n >= 10 else "분기배당" if n >= 3 else "반기·연배당"
    day = float(pd.Series(d.index.day).median())
    timing = "월초" if day <= 10 else "월중" if day <= 20 else "월말"
    return freq, timing


def erosion_check(perf: dict, price_chg_1y, dist_yield, bench_tr_1y) -> list[str]:
    r = []
    tr1 = perf.get("1y")
    dy = dist_yield or 0
    if price_chg_1y is not None and price_chg_1y <= -15 and dy >= 10:
        r.append(f"1년 가격 {price_chg_1y:.1f}% (분배율 {dy:.1f}%)")
    if tr1 is not None and tr1 < 0 and dy >= 10:
        r.append(f"고분배(분배율 {dy:.1f}%)에도 1년 TR {tr1:.1f}%")
    if tr1 is not None and bench_tr_1y is not None and bench_tr_1y > 0 and tr1 < 0:
        r.append(f"기초지수 TR +{bench_tr_1y:.1f}% 상승에도 손실")
    return r


def avg_trading_value(close: pd.Series, volume: pd.Series | None, days: int = 20):
    if volume is None:
        return None
    v = (close * volume).dropna().iloc[-days:]
    return float(v.mean()) if len(v) else None
