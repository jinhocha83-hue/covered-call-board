"""이름 기반 1차 분류 + 전략 메타(투자설명서 확인값) 병합."""
from __future__ import annotations

import re
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[2]

KR_ISSUER = {
    "KODEX": "삼성자산운용", "TIGER": "미래에셋자산운용", "ACE": "한국투자신탁운용",
    "RISE": "KB자산운용", "SOL": "신한자산운용", "PLUS": "한화자산운용", "KIWOOM": "키움투자자산운용",
    "HANARO": "NH-Amundi자산운용", "1Q": "하나자산운용", "TIME": "타임폴리오자산운용",
    "BNK": "BNK자산운용", "WON": "우리자산운용", "KOACT": "삼성액티브자산운용", "TRUSTON": "트러스톤자산운용",
    "DAISHIN343": "대신자산운용", "UNICORN": "현대자산운용", "FOCUS": "브이아이자산운용",
    "마이다스": "마이다스에셋자산운용", "MIDAS": "마이다스에셋자산운용", "에셋플러스": "에셋플러스자산운용",
}

UNKNOWN = "미확인"


def load_yaml(rel: str) -> dict:
    p = ROOT / rel
    return yaml.safe_load(p.read_text(encoding="utf-8")) if p.exists() else {}


def _has(name: str, words) -> bool:
    n = name.lower()
    return any(w.lower() in n for w in words)


def is_candidate(market: str, name: str, kw: dict) -> bool:
    u = kw["universe"]
    if market == "KR":
        return _has(name, u["kr_include"]) and not _has(name, u["kr_exclude"])
    return _has(name, u["us_include"]) and not _has(name, u["us_exclude"])


def detect_benchmark(market: str, name: str) -> str | None:
    n = name.lower().replace(" ", "")
    us_like = market == "US" or _has(name, ["미국", "s&p", "나스닥", "nasdaq"])
    if us_like:
        if _has(n, ["나스닥", "nasdaq", "innovation-100", "qqq", "빅테크", "magnificent", "테크top", "반도체"]):
            return "NDX"
        if _has(n, ["s&p500", "s&p", "미국500", "spy", "spx", "500"]):
            return "SPX"
        return None
    if _has(n, ["코스닥"]):
        return "KOSDAQ150"
    if re.search(r"(코스피200|^\D*\s?200|200타겟|200위클리|200커버드콜|200데일리)", name.replace(" ", "")) or _has(n, ["코스피", "kospi"]):
        return "KOSPI200"
    # 국내 섹터/배당 커버드콜은 코스피200 옵션을 쓰는 경우가 많아 기본 비교지수로 둔다
    return "KOSPI200"


def classify(market: str, ticker: str, name: str, kw: dict) -> dict:
    n = name
    out = {
        "type1": "지수형", "type2": UNKNOWN, "ratio_type": UNKNOWN, "tenor": UNKNOWN,
        "structure": "실물", "mgmt": "패시브", "hedged": None, "call_ratio_pct": None,
        "target_premium_pct": None, "strike": UNKNOWN, "option_underlying": None, "mismatch": False,
    }
    tr = kw["type_rules"]
    if any(_has(n, grp) for grp in tr["기타"]):
        out["type1"] = "기타"
    elif _has(n, tr["종목형_단일"]) or (market == "US" and re.search(r"\b[A-Z]{2,5}\b Option Income", n)):
        out["type1"], out["type2"] = "종목형", "단일종목"
    elif _has(n, tr["종목형_바스켓"]):
        out["type1"], out["type2"] = "종목형", "바스켓"

    if out["type2"] == UNKNOWN:
        for t2, words in kw["type2_rules"].items():
            if _has(n, words):
                out["type2"] = t2
                break

    for k, words in kw["ratio_rules"].items():
        if words and _has(n, words):
            out["ratio_type"] = k
            break
    # 이름에 50%/30% 등 숫자가 있으면 고정 비중 추출
    m = re.search(r"(\d{2})\s?%", n)
    if m and out["ratio_type"] in (UNKNOWN, "고정부분"):
        out["ratio_type"], out["call_ratio_pct"] = "고정부분", int(m.group(1))
    m = re.search(r"\+?(\d{1,2})%\s?프리미엄|target\s?(\d{2})", n, re.IGNORECASE)
    if m:
        out["target_premium_pct"] = int(m.group(1) or m.group(2))

    for k, words in kw["tenor_rules"].items():
        if _has(n, words):
            out["tenor"] = k
            break
    for k, words in kw["structure_rules"].items():
        if _has(n, words):
            out["structure"] = k
    if _has(n, ["액티브", "active"]):
        out["mgmt"] = "액티브"
    foreign = _has(n, ["미국", "글로벌", "s&p", "나스닥", "차이나", "중국", "일본", "인도", "유럽"])
    if market == "KR":
        out["underlying_region"] = "해외자산" if foreign else "국내자산"
        out["currency_hedge"] = ("환헤지(H)" if ("(H)" in n or "헤지" in n) else "환노출(UH)") if foreign else "해당없음"
        out["hedged"] = out["currency_hedge"] == "환헤지(H)" if foreign else None
    else:
        out["underlying_region"] = "미국/해외자산"
        out["currency_hedge"] = "해당없음"
    out["benchmark"] = detect_benchmark(market, n)
    us_like = market == "US" or _has(n, ["미국", "s&p", "나스닥", "nasdaq"])
    if out["benchmark"] is None and us_like and out["type1"] != "기타":
        out["benchmark"] = "SPX"  # 미국 배당·테마형 기본 비교지수
    if out["type1"] == "종목형" and out["type2"] == "단일종목":
        out["benchmark"] = None
    return out


def issuer_of(market: str, name: str) -> str | None:
    if market == "KR":
        head = name.split(" ")[0]
        return KR_ISSUER.get(head.upper(), KR_ISSUER.get(head))
    return name.split(" ")[0]


def derive(fund: dict) -> dict:
    """메타 병합 후 파생 필드(옵션 상품 종류·세제)를 확정."""
    if not fund.get("option_instrument"):
        st = fund.get("structure", "")
        if st == "ELN":
            oi = "ELN"
        elif st.startswith("합성포지션"):
            oi = "합성(콜매수+풋매도)"
        elif fund.get("type1") == "종목형":
            oi = "개별종목옵션"
        elif fund["market"] == "KR" and fund.get("underlying_region") == "국내자산" and fund.get("type1") == "지수형":
            oi = "지수옵션"
        else:
            oi = UNKNOWN
        fund["option_instrument"] = oi
    if fund["market"] == "US":
        fund["tax_code"] = "US_LISTED"
    elif fund.get("underlying_region") == "국내자산" and fund.get("type1") != "기타":
        fund["tax_code"] = "KR_DOMESTIC"
    else:
        fund["tax_code"] = "KR_FOREIGN"
    fund["kr_tax_type"] = {"US_LISTED": "미국 상장", "KR_DOMESTIC": "국내주식형(프리미엄 비과세)",
                           "KR_FOREIGN": "국내상장 해외형(15.4%)"}[fund["tax_code"]]
    return fund


def merge_meta(fund: dict, meta: dict) -> dict:
    """strategy_meta.yaml 의 확인값을 덮어쓴다. 매칭되면 meta_source 기록."""
    entries = meta.get("kr" if fund["market"] == "KR" else "us", []) or []
    hit = None
    for e in entries:
        if fund["market"] == "KR" and e.get("match_name") and e["match_name"].replace(" ", "") in fund["name"].replace(" ", ""):
            hit = e
            break
        if fund["market"] == "US" and e.get("ticker", "").upper() == fund["ticker"].upper():
            hit = e
            break
    if not hit:
        fund["verified"] = False
        fund["status"] = "auto"
        fund["meta_source"] = "이름 기반 자동분류"
        return derive(fund)
    for k, v in hit.items():
        if k in ("match_name", "ticker", "source", "verified", "history"):
            continue
        if v is not None:
            fund[k] = v
    fund["verified"] = bool(hit.get("verified"))
    fund["status"] = "verified" if fund["verified"] else "reported"
    fund["meta_source"] = hit.get("source", "")
    return derive(fund)
