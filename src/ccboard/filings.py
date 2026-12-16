"""투자설명서/신고서 모니터링 (주 1회) → docs/data/filings.json

- 미국: SEC EDGAR 전문검색(무료, User-Agent 필수)
    485APOS = 신규 펀드 등록(보통 ~75일 후 상장 → '상장 예정' 파이프라인)
    485BPOS/497 = 투자설명서 개정·보충 (옵션 매도비중/전략 변경 체크 대상)
- 국내: DART OpenAPI 펀드공시(pblntf_ty=G). 환경변수 DART_API_KEY 필요(무료 발급).
    '커버드콜' 포함 신고서/정정신고서 → 신규 상장 예정 및 전략 변경 확인 대상

자동 파싱으로 매도비중을 '확정'하지 않는다. 링크와 함께 검토 큐에 올리고,
PROMPT_MAINTENANCE.md 로 Claude Code가 문서를 읽어 strategy_meta.yaml 을 갱신한다.
"""
from __future__ import annotations

import json
import os
from datetime import date, timedelta
from pathlib import Path

import requests

from . import sources as S

ROOT = Path(__file__).resolve().parents[2]
OUT = ROOT / "docs" / "data" / "filings.json"
SEC_UA = {"User-Agent": os.environ.get("SEC_USER_AGENT", "covered-call-board research contact@example.com")}

US_QUERIES = ['"covered call"', '"option income"', '"call options" "premium income"', '"0DTE"']


def sec_scan(days: int = 14) -> list[dict]:
    end, start = date.today(), date.today() - timedelta(days=days)
    seen, out = set(), []
    for q in US_QUERIES:
        r = requests.get("https://efts.sec.gov/LATEST/search-index", headers=SEC_UA, timeout=30, params={
            "q": q, "forms": "485APOS,485BPOS,497", "dateRange": "custom",
            "startdt": start.isoformat(), "enddt": end.isoformat()})
        r.raise_for_status()
        for h in r.json().get("hits", {}).get("hits", []):
            s = h.get("_source", {})
            adsh = s.get("adsh") or h.get("_id", "").split(":")[0]
            if adsh in seen:
                continue
            seen.add(adsh)
            cik = (s.get("ciks") or [""])[0].lstrip("0")
            out.append({
                "market": "US", "form": s.get("form") or s.get("root_form"), "date": s.get("file_date"),
                "entity": ", ".join(s.get("display_names", [])[:2]),
                "kind": "상장 예정(신규 등록)" if (s.get("form") or "").startswith("485A") else "투자설명서 개정/보충",
                "url": f"https://www.sec.gov/Archives/edgar/data/{cik}/{adsh.replace('-', '')}/" if cik else None,
                "query": q,
            })
    return out


def dart_scan(days: int = 14) -> list[dict]:
    key = os.environ.get("DART_API_KEY")
    if not key:
        raise RuntimeError("DART_API_KEY 없음")
    end, start = date.today(), date.today() - timedelta(days=days)
    out, page = [], 1
    while True:
        r = requests.get("https://opendart.fss.or.kr/api/list.json", timeout=30, params={
            "crtfc_key": key, "bgn_de": start.strftime("%Y%m%d"), "end_de": end.strftime("%Y%m%d"),
            "pblntf_ty": "G", "page_no": page, "page_count": 100})
        j = r.json()
        for it in j.get("list", []):
            txt = f"{it.get('corp_name', '')} {it.get('report_nm', '')} {it.get('flr_nm', '')}"
            if "커버드콜" in txt or "프리미엄" in txt:
                out.append({
                    "market": "KR", "form": it.get("report_nm"), "date": it.get("rcept_dt"),
                    "entity": it.get("corp_name"), "filer": it.get("flr_nm"),
                    "kind": "정정/신고서",
                    "url": f"https://dart.fss.or.kr/dsaf001/main.do?rcpNo={it.get('rcept_no')}",
                })
        if page >= int(j.get("total_page", 1) or 1):
            break
        page += 1
    return out


def main() -> int:
    res, status = [], {}
    for name, fn in (("sec", sec_scan), ("dart", dart_scan)):
        try:
            items = fn()
            res += items
            status[name] = f"ok {len(items)}"
        except S.FETCH_ERRORS as e:
            status[name] = f"FAIL {e}"
    prev = json.loads(OUT.read_text(encoding="utf-8")) if OUT.exists() else {"items": []}

    def keyf(x: dict) -> tuple:
        return x.get("url"), x.get("form")

    merged = {keyf(x): x for x in prev.get("items", [])}
    for x in res:
        merged.setdefault(keyf(x), {**x, "reviewed": False})
    items = sorted(merged.values(), key=lambda x: x.get("date") or "", reverse=True)[:400]
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps({"scanned": date.today().isoformat(), "status": status, "items": items},
                              ensure_ascii=False, indent=0), encoding="utf-8")
    print(status)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
