"""국내 ETF 분배금 — 다중 소스 (우선순위: 수동 CSV > SEIBro > yfinance).

SEIBro(한국예탁결제원) ETF > 권리행사정보 > 분배금지급현황(BIP_CNTS06030V)
  - 로그인·키 없이 WebSquare XML 서비스(callServletService.jsp)에 POST → XML 응답
  - 공식 개발자 API가 아니라 공개 조회 화면의 요청을 재현한 것 → 화면 개편 시 깨질 수 있음.
    깨지면 월 건수 검증에서 걸러지고(None) 직전 캐시 + yfinance 폴백으로 넘어간다.
  - 조회기간 = 지급기준일 기준, 한 번에 30건, 월 단위 건수(…PlistCnt)를 먼저 받아 맞춘다.
  - 응답 열: ISIN · KOR_SECN_NM · RGT_STD_DT(지급기준일) · TH1_PAY_TERM_BEGIN_DT(실지급일)
             ESTM_STDPRC(주당분배금) · RGT_RSN_DTAIL_NM(구분) · REP_SECN_NM(운용사) · TAXSTD(과표기준가)
  - 단축코드 = ISIN 4~9번째 글자(KR7069500007 → 069500, KR70094M0005 → 0094M0)
  - '청산분배'는 제외(상장폐지 시 순자산 반환)
  참고 구현: github.com/drakedog-kr/hatzze data-pipeline/scripts/fetch_etf_dividends.py

과세표준액(주당 과세분) — TIGER '전체 분배 내역'(list.ajax)
  - 해외 IP(GitHub 러너)에서는 열리지 않는 것으로 보고됨 → 국내 PC에서만 `scripts/local_refresh_taxable.py`로 수집해
    data/kr_taxable.json 에 누적 커밋. 한 번 공시된 과표는 바뀌지 않으므로 빈 결과로 덮어쓰지 않는다.

수동 CSV: data/kr_distributions_manual.csv (code,record_date,pay_date,amount,taxable) — 최우선 적용(오류 보정용)
"""
from __future__ import annotations

import csv
import html
import json
import re
import time
from datetime import date, timedelta
from pathlib import Path
from typing import TYPE_CHECKING

import pandas as pd
import requests

if TYPE_CHECKING:  # 런타임 순환 import 방지(build → kr_dist 방향으로만 의존)
    from .build import StatusLog

ROOT = Path(__file__).resolve().parents[2]
CACHE = ROOT / "data" / "kr_dist_cache.json"
TAXABLE = ROOT / "data" / "kr_taxable.json"
MANUAL = ROOT / "data" / "kr_distributions_manual.csv"

SEIBRO_URL = "https://seibro.or.kr/websquare/engine/proworks/callServletService.jsp"
SEIBRO_SRC = "https://seibro.or.kr/websquare/control.jsp?w2xPath=/IPORTAL/user/etf/BIP_CNTS06030V.xml&menuNo=179"
SEIBRO_TASK = "ksd.safe.bip.cnts.etf.process.EtfExerInfoPTask"
HEADERS = {"User-Agent": "covered-call-board/1.0 (research; GitHub Actions)", "Referer": SEIBRO_SRC,
           "Content-Type": "application/xml; charset=UTF-8"}
PAGE = 30
PAUSE = 0.3
SKIP_KINDS = {"청산분배"}
MIN_ROWS_PER_MONTH = 50     # 지난달 이전 한 달 건수가 이보다 적으면 서비스 변경으로 판단
REFRESH_MONTHS = 3          # 매일 다시 받는 최근 개월 수(나머지는 캐시)
HISTORY_MONTHS = 36         # 캐시가 비었을 때 백필 개월 수

TIGER_LIST = "https://investments.miraeasset.com/tigeretf/ko/distribution/overall/list.ajax"
TIGER_SRC = "https://investments.miraeasset.com/tigeretf/ko/distribution/overall/list.do"


# ------------------------------------------------------------------ SEIBro
def _body(action: str, start: int, frm: date, to: date) -> str:
    return (f'<reqParam action="{action}" task="{SEIBRO_TASK}">'
            f'<START_PAGE value="{start}"/><END_PAGE value="{start + PAGE - 1}"/>'
            '<etf_sort_cd value=""/><etf_big_sort_cd value=""/><isin value=""/><mngco_custno value=""/>'
            '<RGT_RSN_DTAIL_SORT_CD value=""/>'
            f'<fromRGT_STD_DT value="{frm:%Y%m%d}"/><toRGT_STD_DT value="{to:%Y%m%d}"/>'
            '<MENU_NO value="179"/><W2XPATH value="/IPORTAL/user/etf/BIP_CNTS06030V.xml"/></reqParam>')


def _call(action: str, start: int, frm: date, to: date, session=None) -> str | None:
    s = session or requests
    for attempt in range(3):
        try:
            r = s.post(SEIBRO_URL, data=_body(action, start, frm, to).encode("utf-8"), headers=HEADERS, timeout=40)
            if r.status_code == 200:
                return r.content.decode("utf-8", "ignore")
        except requests.RequestException:
            pass
        time.sleep(3 * (attempt + 1))
    return None


def _ymd(v: str) -> str:
    return f"{v[:4]}-{v[4:6]}-{v[6:]}"


def parse_rows(xml: str) -> list[dict]:
    """SEIBro 응답 XML → 행 목록(검증 통과분만). 테스트 가능하도록 분리."""
    out = []
    for blk in re.findall(r"<result>(.*?)</result>", xml, flags=re.DOTALL):
        d = {k: html.unescape(v) for k, v in re.findall(r'<([A-Z_0-9]+) value="([^"]*)"', blk)}
        isin, rec, pay, amt = d.get("ISIN", ""), d.get("RGT_STD_DT", ""), d.get("TH1_PAY_TERM_BEGIN_DT", ""), d.get("ESTM_STDPRC", "")
        if len(isin) != 12 or len(rec) != 8 or not amt:
            continue
        try:
            date.fromisoformat(_ymd(rec))
            amount = float(amt.replace(",", ""))
        except ValueError:
            continue
        taxstd = d.get("TAXSTD", "").replace(",", "")
        out.append({
            "code": isin[3:9], "isin": isin, "name": d.get("KOR_SECN_NM", "").strip(),
            "record": _ymd(rec), "pay": _ymd(pay) if len(pay) == 8 else None, "amount": amount,
            "kind": d.get("RGT_RSN_DTAIL_NM", ""), "issuer": d.get("REP_SECN_NM", ""),
            "taxstd_price": float(taxstd) if taxstd and taxstd != "0" else None,
        })
    return out


def seibro_month(year: int, month: int, session=None) -> list[dict] | None:
    frm = date(year, month, 1)
    to = date(year + (month == 12), month % 12 + 1, 1) - timedelta(days=1)
    head = _call("exerInfoDtramtPayStatPlistCnt", 1, frm, to, session)
    m = re.search(r'LIST_CNT value="(\d+)"', head or "")
    if not m:
        return None
    total = int(m.group(1))
    rows, seen, start = [], set(), 1
    while len(seen) < total:
        page = _call("exerInfoDtramtPayStatPlist", start, frm, to, session)
        if page is None:
            return None
        time.sleep(PAUSE)
        got = parse_rows(page)
        raw_n = len(re.findall(r"<result>", page))
        if raw_n == 0:
            break
        for r in got:
            key = (r["isin"], r["record"], r["kind"])
            if key not in seen:
                seen.add(key)
                rows.append(r)
        start += PAGE
        if start > total + PAGE:
            break
    if len(seen) < total * 0.98:  # 일부 행은 검증 탈락할 수 있으나 대량 누락은 실패로 본다
        return None
    return rows


def refresh_seibro(today: date | None = None, log: StatusLog | None = None) -> dict:
    """캐시를 갱신하고 {code: [events]} 반환. 실패한 달은 캐시 유지.

    `log`(build.StatusLog)에 수집 상태를 남긴다: 첫 요청부터 실패하면 fail,
    일부 달만 실패해 캐시로 버티면 warn, 전부 성공하면 ok.
    """
    today = today or date.today()
    if log is None:  # 순환 import 회피: build 가 kr_dist 를 먼저 import 한다
        from .build import StatusLog
        log = StatusLog()
    cache = json.loads(CACHE.read_text(encoding="utf-8")) if CACHE.exists() else {"months": {}}
    months = cache["months"]
    n_back = REFRESH_MONTHS if months else HISTORY_MONTHS
    y, m = today.year, today.month
    ok = fail = 0
    sess = requests.Session()
    for i in range(n_back):
        key = f"{y}-{m:02d}"
        rows = seibro_month(y, m, sess)
        if rows is None or (i > 0 and len(rows) < MIN_ROWS_PER_MONTH):
            fail += 1
            if i == 0 and fail == 1 and not months:
                # 첫 달부터 실패 & 캐시 없음 → 서비스 불가로 판단하고 중단(불필요한 요청 방지)
                log.fail("kr_dist_seibro", detail="첫 요청 실패 — 해외 IP 차단 또는 화면 개편 의심")
                return _by_code(months)
        else:
            months[key] = [r for r in rows if r["kind"] not in SKIP_KINDS]
            ok += 1
        m -= 1
        if m == 0:
            y, m = y - 1, 12
    # 오래된 달 정리(최근 60개월만)
    for k in sorted(months)[:-60]:
        months.pop(k)
    CACHE.parent.mkdir(parents=True, exist_ok=True)
    CACHE.write_text(json.dumps({"months": months, "updated": today.isoformat()}, ensure_ascii=False), encoding="utf-8")
    status_detail = f"{ok}개월 갱신" + (f", 실패 {fail}개월(캐시 유지)" if fail else "") + f", 캐시 {len(months)}개월"
    if fail:
        log.warn("kr_dist_seibro", detail=status_detail, source="seibro")
    else:
        log.ok("kr_dist_seibro", detail=status_detail, source="seibro")
    return _by_code(months)


def load_cached() -> dict:
    cache = json.loads(CACHE.read_text(encoding="utf-8")) if CACHE.exists() else {"months": {}}
    return _by_code(cache["months"])


def _by_code(months: dict) -> dict:
    out: dict[str, list[dict]] = {}
    for rows in months.values():
        for r in rows:
            out.setdefault(r["code"], []).append(r)
    for v in out.values():
        v.sort(key=lambda r: r["record"])
    return out


# ------------------------------------------------------------------ 과세표준액(TIGER, 국내 IP 전용)
def tiger_taxable(months: int = 15, today: date | None = None) -> dict[str, float]:
    """(code|record) → 주당 과세표준액. 국내 IP에서만 동작할 가능성이 높다."""
    today = today or date.today()
    hdr = {"User-Agent": HEADERS["User-Agent"], "Referer": TIGER_SRC, "X-Requested-With": "XMLHttpRequest"}
    out: dict[str, float] = {}
    y, m = today.year, today.month
    for _ in range(months):
        idx = 1
        while True:
            try:
                r = requests.get(TIGER_LIST, headers=hdr, timeout=40, params={
                    "pageIndex": idx, "firstIndex": (idx - 1) * 20, "listCnt": 20, "selectYear": y, "selectMonth": m})
                page = r.text if r.status_code == 200 else None
            except requests.RequestException:
                page = None
            time.sleep(0.7)
            if page is None:
                break
            tot = re.search(r'data-tot-cnt="(\d+)"', page)
            for tr in re.findall(r"<tr[^>]*>(.*?)</tr>", page, flags=re.DOTALL):
                cells = [html.unescape(re.sub(r"<[^>]+>", "", c)).strip() for c in re.findall(r"<td[^>]*>(.*?)</td>", tr, flags=re.DOTALL)]
                code = re.search(r'<p class="code">\((.*?)\)</p>', tr, flags=re.DOTALL)
                if not code or len(cells) < 7:
                    continue
                try:
                    date.fromisoformat(cells[2])
                    out[f"{code.group(1).strip()}|{cells[2]}"] = float(cells[5].replace(",", "") or 0)
                except ValueError:
                    continue
            if tot is None or idx * 20 >= int(tot.group(1)):
                break
            idx += 1
        m -= 1
        if m == 0:
            y, m = y - 1, 12
    return out


def load_taxable() -> dict[str, float]:
    return json.loads(TAXABLE.read_text(encoding="utf-8")).get("items", {}) if TAXABLE.exists() else {}


def save_taxable(new: dict[str, float]) -> int:
    """기존 값과 병합(빈 결과로 덮어쓰지 않음). 추가된 건수 반환."""
    cur = load_taxable()
    before = len(cur)
    cur.update(new)
    TAXABLE.parent.mkdir(parents=True, exist_ok=True)
    TAXABLE.write_text(json.dumps({"updated": date.today().isoformat(), "items": cur}, ensure_ascii=False, indent=0), encoding="utf-8")
    return len(cur) - before


# ------------------------------------------------------------------ 수동 CSV
def load_manual() -> dict:
    out: dict[str, list[dict]] = {}
    if not MANUAL.exists():
        return out
    with MANUAL.open(encoding="utf-8-sig") as fh:
        for r in csv.DictReader(fh):
            if not r.get("code") or r["code"].startswith("#"):
                continue
            out.setdefault(r["code"].strip(), []).append({
                "code": r["code"].strip(), "record": r["record_date"].strip(), "pay": (r.get("pay_date") or "").strip() or None,
                "amount": float(r["amount"]), "taxable": float(r["taxable"]) if r.get("taxable") else None, "kind": "수동"})
    return out


# ------------------------------------------------------------------ 결합 → 가격 인덱스 위의 분배락 시계열
def ex_date_series(events: list[dict], index: pd.DatetimeIndex) -> pd.Series:
    """지급기준일 D → 분배락일 = D 이전 마지막 거래일(국내 T+2 결제). 가격 인덱스 위 Series."""
    s = pd.Series(0.0, index=index)
    if not len(index):
        return s
    for e in events:
        rec = pd.Timestamp(e["record"])
        pos = index.searchsorted(rec)  # rec 이상 첫 위치
        exi = pos - 1
        if exi < 0 or (pos == len(index) and rec > index[-1] + pd.Timedelta(4, "D")):
            continue  # 가격 이력 밖 또는 아직 분배락 전인 분배
        s.iloc[exi] += e["amount"]
    return s


def combine(code: str, seibro: dict, manual: dict, taxable: dict) -> tuple[list[dict], str | None]:
    """우선순위로 이벤트 목록과 출처 반환. taxable(주당 과세분) 병합."""
    if code in manual:
        ev, src = manual[code], "수동 CSV"
    elif code in seibro:
        ev, src = seibro[code], "SEIBro"
    else:
        return [], None
    out = []
    for e in ev:
        e = dict(e)
        t = e.get("taxable")
        if t is None:
            t = taxable.get(f"{code}|{e['record']}")
        e["taxable"] = min(t, e["amount"]) if t is not None else None
        out.append(e)
    return out, src


def taxable_share_ttm(events: list[dict], asof: date) -> float | None:
    """최근 1년 분배금 중 과세분 비율(과표 확인된 건만). 확인분이 절반 미만이면 None."""
    recent = [e for e in events if date.fromisoformat(e["record"]) > asof - timedelta(days=365)]
    known = [e for e in recent if e.get("taxable") is not None]
    if not recent or len(known) < max(1, len(recent) / 2):
        return None
    amt = sum(e["amount"] for e in known)
    return round(sum(e["taxable"] for e in known) / amt * 100, 1) if amt else None


def next_distribution(events: list[dict], asof: date) -> dict | None:
    """지급 예정 건(실지급일이 오늘 이후). 기준일이 지나면 SEIBro에 실리므로 지급 전 확정 분배를 보여줄 수 있다."""
    fut = [e for e in events if date.fromisoformat(e.get("pay") or e["record"]) >= asof]
    return min(fut, key=lambda e: e.get("pay") or e["record"]) if fut else None
