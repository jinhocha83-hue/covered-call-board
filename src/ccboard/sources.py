"""외부 데이터 소스 (전부 무료).

- 국내 ETF 목록·시총·NAV : 네이버 금융 ETF 리스트 API
- 국내 일별 가격(폴백)     : 네이버 siseJson / fchart
- 미국 ETF 목록           : NASDAQ Trader Symbol Directory (nasdaqlisted / otherlisted)
- 가격·분배금·수정주가     : yfinance (KR은 {code}.KS)
- KRX OpenAPI (선택)      : 환경변수 KRX_API_KEY 가 있을 때만 사용 (openapi.krx.co.kr 무료 키)

모든 함수는 실패 시 예외를 던지고, 상위(build.py)에서 소스별로 잡아서 직전 데이터를 유지한다.
"""
from __future__ import annotations

import ast
import io
import os
import re
import time
from datetime import UTC, date, datetime, timedelta
from pathlib import Path

import pandas as pd
import requests

UA = {"User-Agent": "Mozilla/5.0 (covered-call-board; +https://github.com)"}
TIMEOUT = 30


def _yfinance_errors() -> tuple[type[BaseException], ...]:
    """yfinance 가 던지는 자체 예외(YFException) — 버전에 따라 없을 수 있어 방어적으로 가져온다."""
    try:
        from yfinance.exceptions import YFException
    except ImportError:
        return ()
    return (YFException,)


# 외부 소스·파일 입출력에서 실제로 올라오는 예외들.
# - RuntimeError: 우리 코드가 '데이터 없음·GET 실패' 때 던지는 타입(sources._get 등)
# - OSError/ValueError/TypeError/KeyError/IndexError/AttributeError: 응답·스키마가 바뀔 때
# - requests.RequestException: 연결·HTTP 오류, YFException: yfinance 자체 오류
# 이 타입만 잡고, 그 밖의 예외(진짜 버그)는 그대로 터뜨려 드러낸다.
FETCH_ERRORS: tuple[type[BaseException], ...] = (
    RuntimeError, OSError, ValueError, TypeError, KeyError, IndexError, AttributeError,
    requests.RequestException,
    *_yfinance_errors(),
)


def _get(url: str, **kw) -> requests.Response:
    last = None
    for i in range(3):
        try:
            r = requests.get(url, headers={**UA, **kw.pop("headers", {})}, timeout=TIMEOUT, **kw)
            r.raise_for_status()
            return r
        except (OSError, requests.RequestException) as e:
            last = e
            time.sleep(2 * (i + 1))
    raise RuntimeError(f"GET 실패: {url} ({last})")


# ---------------------------------------------------------------- 국내
def naver_etf_list() -> pd.DataFrame:
    """네이버 ETF 전종목. columns: code, name, price, nav, aum_krw_100m, r3m"""
    url = "https://finance.naver.com/api/sise/etfItemList.nhn?etfType=0&targetColumn=market_sum&sortOrder=desc"
    r = _get(url)
    r.encoding = r.apparent_encoding or "euc-kr"
    items = r.json()["result"]["etfItemList"]
    df = pd.DataFrame(items)
    rename = {"itemcode": "code", "itemname": "name", "nowVal": "price", "nav": "nav",
              "marketSum": "aum_krw_100m", "threeMonthEarnRate": "r3m"}
    df = df.rename(columns=rename)
    keep = [c for c in rename.values() if c in df.columns]
    return df[keep]


def krx_openapi_etf_list(bas_dd: str | None = None) -> pd.DataFrame:
    """(선택) KRX OpenAPI ETF 일별매매정보. KRX_API_KEY 필요."""
    key = os.environ.get("KRX_API_KEY")
    if not key:
        raise RuntimeError("KRX_API_KEY 없음")
    d = bas_dd or (date.today() - timedelta(days=1)).strftime("%Y%m%d")
    r = _get("https://data-dbg.krx.co.kr/svc/apis/etp/etf_bydd_trd", params={"basDd": d},
             headers={"AUTH_KEY": key})
    rows = r.json().get("OutBlock_1", [])
    df = pd.DataFrame(rows)
    if df.empty:
        raise RuntimeError("KRX OpenAPI 빈 응답 (휴장일 가능)")
    return df.rename(columns={"ISU_CD": "code", "ISU_NM": "name", "TDD_CLSPRC": "price",
                              "NAV": "nav", "MKTCAP": "mktcap", "IDX_IND_NM": "index_name"})


def naver_daily_close(code: str, start: str = "20200101") -> pd.Series:
    """네이버 일별 종가(분배 미반영 가격). 폴백 전용."""
    end = date.today().strftime("%Y%m%d")
    url = (f"https://api.finance.naver.com/siseJson.naver?symbol={code}&requestType=1"
           f"&startTime={start}&endTime={end}&timeframe=day")
    txt = _get(url).text.strip()
    rows = ast.literal_eval(txt)
    hdr, body = rows[0], rows[1:]
    df = pd.DataFrame(body, columns=[h.strip() for h in hdr])
    s = pd.Series(df.iloc[:, 4].astype(float).values,
                  index=pd.to_datetime(df.iloc[:, 0].astype(str).str.strip()))
    return s.sort_index()


def naver_first_trade_date(code: str) -> str:
    """국내 종목 첫 거래일 = 상장일 (네이버 일별시세 전체 이력의 첫 행).

    ETF는 상장일에 바로 거래가 시작되므로 첫 거래일이 곧 상장일이다(예: 069500 → 2002-10-14).
    """
    s = naver_daily_close(code, start="19900101").dropna()
    if s.empty:
        raise RuntimeError(f"가격 이력 없음: {code}")
    return s.index[0].strftime("%Y-%m-%d")


def naver_index_close(symbol: str, count: int = 1500) -> pd.Series:
    """네이버 지수 일별 종가 (예: KPI200). fchart XML."""
    url = f"https://fchart.stock.naver.com/sise.nhn?symbol={symbol}&timeframe=day&count={count}&requestType=0"
    txt = _get(url).text
    data = re.findall(r'data="([^"]+)"', txt)
    if not data:
        raise RuntimeError(f"네이버 지수 데이터 없음: {symbol}")
    rec = [d.split("|") for d in data]
    s = pd.Series([float(r[4]) for r in rec], index=pd.to_datetime([r[0] for r in rec]))
    return s.sort_index()


# ---------------------------------------------------------------- 미국
def nasdaq_symbol_directory() -> pd.DataFrame:
    """미국 상장 전 종목(ETF 플래그 포함). columns: ticker, name, exchange, etf"""
    frames = []
    a = _get("https://www.nasdaqtrader.com/dynamic/SymDir/nasdaqlisted.txt").text
    df = pd.read_csv(io.StringIO(a), sep="|")
    df = df[df["Symbol"].notna() & ~df["Symbol"].astype(str).str.startswith("File Creation")]
    frames.append(pd.DataFrame({"ticker": df["Symbol"], "name": df["Security Name"],
                                "exchange": "NASDAQ", "etf": df["ETF"], "test": df["Test Issue"]}))
    b = _get("https://www.nasdaqtrader.com/dynamic/SymDir/otherlisted.txt").text
    df = pd.read_csv(io.StringIO(b), sep="|")
    df = df[df["ACT Symbol"].notna() & ~df["ACT Symbol"].astype(str).str.startswith("File Creation")]
    ex = {"A": "NYSE American", "N": "NYSE", "P": "NYSE Arca", "Z": "Cboe BZX", "V": "IEX"}
    frames.append(pd.DataFrame({"ticker": df["ACT Symbol"], "name": df["Security Name"],
                                "exchange": df["Exchange"].map(ex).fillna(df["Exchange"]),
                                "etf": df["ETF"], "test": df["Test Issue"]}))
    out = pd.concat(frames, ignore_index=True)
    out = out[(out["etf"] == "Y") & (out["test"] == "N")]
    return out[["ticker", "name", "exchange"]].drop_duplicates("ticker")


# ---------------------------------------------------------------- yfinance
def yf_history(symbols: list[str], period: str = "5y") -> dict[str, pd.DataFrame]:
    """여러 심볼 일괄. 반환: {symbol: DataFrame[close, adj, div]}"""
    import yfinance as yf

    out: dict[str, pd.DataFrame] = {}
    for i in range(0, len(symbols), 80):  # 배치
        chunk = symbols[i:i + 80]
        raw = yf.download(chunk, period=period, auto_adjust=False, actions=True,
                          group_by="ticker", threads=True, progress=False)
        for s in chunk:
            df = _tidy_symbol_frame(raw, s)
            if df is not None:
                out[s] = df
        time.sleep(1.5)
    return out


def _tidy_symbol_frame(raw: pd.DataFrame, symbol: str) -> pd.DataFrame | None:
    """일괄 다운로드 결과에서 한 심볼만 뽑아 정리한다. 그 심볼이 없거나 형태가 다르면 None."""
    try:
        sub = raw[symbol] if isinstance(raw.columns, pd.MultiIndex) else raw
        df = pd.DataFrame({
            "close": sub["Close"],
            "adj": sub["Adj Close"],
            "div": sub.get("Dividends", 0.0),
            "volume": sub.get("Volume", float("nan")),
        }).dropna(subset=["close"])
    except (KeyError, ValueError, TypeError, IndexError):
        return None
    return df if len(df) > 5 else None


def yf_info(symbol: str) -> dict:
    import yfinance as yf

    info = yf.Ticker(symbol).info or {}
    er = info.get("netExpenseRatio") or info.get("annualReportExpenseRatio")
    inc = info.get("fundInceptionDate")
    ft = info.get("firstTradeDateEpochUtc")
    return {
        "aum_usd": info.get("totalAssets"),
        "expense_ratio": float(er) if er is not None else None,
        "issuer": info.get("fundFamily"),
        "long_name": info.get("longName"),
        "inception": datetime.fromtimestamp(inc, tz=UTC).strftime("%Y-%m-%d") if inc else None,
        "first_trade_date": datetime.fromtimestamp(ft, tz=UTC).strftime("%Y-%m-%d") if ft else None,
        "category": info.get("category"),
    }


# ---------------------------------------------------------------- KRX OpenAPI 지수(선택, KRX_API_KEY)
KRX_IDX_CACHE = Path(__file__).resolve().parents[2] / "data" / "krx_index_cache.json"
# KRX OpenAPI는 기준일 자료를 '다음 영업일 08:00 KST'에 공개한다. 그 전 실행(06:40·07:40 리프레시)이 받는
# 빈 응답은 휴장일이 아니라 '아직 미공개'이므로, 이 기간 안의 빈 응답은 캐시에 굳히지 않고 다음 실행에서 다시 받는다.
KRX_PUBLISH_SETTLE_DAYS = 5


def krx_index_series(endpoint: str, names: list[str], days: int = 400, max_calls: int = 320) -> pd.Series:
    """KRX OpenAPI 일별 지수(예: idx/drvprod_dd_trd 의 '코스피 200 변동성지수', '코스피 200 TR').

    하루 1회 호출로 그날 전 지수가 오므로 날짜별로 캐시하고 빠진 평일만 채운다.
    서비스별 '이용신청·승인'이 따로 필요할 수 있다(401이면 승인 필요).
    """
    import json as _json

    key = os.environ.get("KRX_API_KEY")
    if not key:
        raise RuntimeError("KRX_API_KEY 없음")
    cache = _json.loads(KRX_IDX_CACHE.read_text(encoding="utf-8")) if KRX_IDX_CACHE.exists() else {}
    ep = cache.setdefault(endpoint, {})
    today = date.today()
    want = list(pd.bdate_range(end=today - timedelta(days=1), periods=days))
    missing = [d for d in reversed(want) if d.strftime("%Y%m%d") not in ep][:max_calls]
    try:
        for ts in missing:
            d = ts.strftime("%Y%m%d")
            r = requests.get(f"https://data-dbg.krx.co.kr/svc/apis/{endpoint}", params={"basDd": d},
                             headers={"AUTH_KEY": key, **UA}, timeout=TIMEOUT)
            if r.status_code == 401:
                raise RuntimeError(f"KRX OpenAPI 401 — '{endpoint}' 서비스 이용신청·승인 필요")
            if r.status_code != 200:
                continue
            rows = r.json().get("OutBlock_1") or []
            if not rows and (today - ts.date()).days < KRX_PUBLISH_SETTLE_DAYS:
                continue  # 아직 공개 전 — 캐시하지 않고 다음 실행에서 재시도
            day = {}
            for x in rows:
                nm = str(x.get("IDX_NM", "")).strip()
                val = _to_float(x.get("CLSPRC_IDX"))
                if val is not None:
                    day[nm] = val
            ep[d] = day  # 공개된 빈 응답(휴장일)만 기록해 재요청하지 않음
            time.sleep(0.05)
    finally:
        # 중간에 401·예외로 끝나도 이미 받은 날짜는 남긴다
        KRX_IDX_CACHE.parent.mkdir(parents=True, exist_ok=True)
        KRX_IDX_CACHE.write_text(_json.dumps(cache, ensure_ascii=False), encoding="utf-8")
    pts = {}
    for d, day in ep.items():
        for nm in names:
            if nm in day:
                pts[pd.Timestamp(d)] = day[nm]
                break
    if len(pts) < 20:
        sample = next((list(v)[:12] for v in ep.values() if v), [])
        raise RuntimeError(f"지수명 불일치: {names} (응답 예: {sample})")
    return pd.Series(pts).sort_index()


def _to_float(v: object) -> float | None:
    """'1,234.5' 처럼 쉼표가 섞인 숫자 문자열 → float. 숫자가 아니면 None."""
    try:
        return float(str(v).replace(",", ""))
    except (TypeError, ValueError):
        return None
