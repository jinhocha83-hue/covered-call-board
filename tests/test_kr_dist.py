"""국내 분배금(SEIBro 파서·분배락 매핑·소스 우선순위)과 샘플→실데이터 부트스트랩."""
import json
from datetime import date

import pandas as pd

from ccboard import build as B
from ccboard import kr_dist as KD
from ccboard import sources as S

SEIBRO_XML = """<data><result><ISIN value="KR7498400000"/><KOR_SECN_NM value="KODEX 200타겟위클리커버드콜"/>
<RGT_STD_DT value="20261114"/><TH1_PAY_TERM_BEGIN_DT value="20261118"/><ESTM_STDPRC value="118"/>
<RGT_RSN_DTAIL_NM value="이익분배"/><REP_SECN_NM value="삼성자산운용"/><TAXSTD value="0"/></result>
<result><ISIN value="KR70094M0005"/><KOR_SECN_NM value="신형코드"/><RGT_STD_DT value="20261130"/>
<TH1_PAY_TERM_BEGIN_DT value="20261203"/><ESTM_STDPRC value="55.5"/><RGT_RSN_DTAIL_NM value="이익분배"/></result>
<result><ISIN value="BAD"/><RGT_STD_DT value="20261130"/><ESTM_STDPRC value="1"/></result></data>"""


def test_seibro_parse():
    rows = KD.parse_rows(SEIBRO_XML)
    assert [r["code"] for r in rows] == ["498400", "0094M0"]
    assert rows[0]["record"] == "2026-11-14" and rows[0]["amount"] == 118 and rows[0]["taxstd_price"] is None
    assert rows[1]["pay"] == "2026-12-03" and rows[1]["amount"] == 55.5


def test_ex_date_mapping():
    idx = pd.bdate_range("2026-11-02", "2026-11-30")
    s = KD.ex_date_series([{"record": "2026-11-16", "amount": 10.0},   # 월요일 기준 → 락일 11/13(금)
                           {"record": "2026-11-15", "amount": 5.0},    # 일요일 기준 → 락일 11/13(금)
                           {"record": "2027-03-01", "amount": 99.0}],  # 가격 이력 밖 → 무시
                          idx)
    assert s[pd.Timestamp("2026-11-13")] == 15.0 and s.sum() == 15.0


def test_combine_priority_and_taxable():
    seib = {"A": [{"code": "A", "record": "2026-11-14", "amount": 100.0}]}
    man = {"B": [{"code": "B", "record": "2026-11-14", "amount": 50.0, "taxable": 10.0}]}
    ev, src = KD.combine("A", seib, man, {"A|2026-11-14": 4.0})
    assert src == "SEIBro" and ev[0]["taxable"] == 4.0
    ev, src = KD.combine("B", seib, man, {})
    assert src == "수동 CSV" and KD.taxable_share_ttm(ev, date(2026, 12, 1)) == 20.0
    assert KD.combine("C", seib, man, {}) == ([], None)


def test_next_distribution():
    ev = [{"record": "2026-11-28", "pay": "2026-12-03", "amount": 1.0}, {"record": "2026-11-14", "pay": "2026-11-18", "amount": 2.0}]
    assert KD.next_distribution(ev, date(2026, 12, 1))["amount"] == 1.0
    assert KD.next_distribution(ev, date(2026, 12, 7)) is None


def test_bootstrap_clears_sample(tmp_path, monkeypatch):
    out = tmp_path / "data"
    (out / "series").mkdir(parents=True)
    (out / "series" / "KR_X.json").write_text("{}")
    (out / "meta.json").write_text(json.dumps({"sample": True}))
    (out / "changelog.json").write_text(json.dumps({"events": [{"d": "x"}]}))
    monkeypatch.setattr(B, "OUT", out)
    monkeypatch.setattr(B, "STATE", tmp_path / "state.json")
    monkeypatch.setattr(S, "naver_etf_list", lambda: pd.DataFrame([{"code": "498400", "name": "KODEX 200타겟위클리커버드콜"}]))
    monkeypatch.setattr(S, "nasdaq_symbol_directory", lambda: pd.DataFrame(columns=["ticker", "name", "exchange"]))
    B.main(["--skip-prices"])
    assert not (out / "series" / "KR_X.json").exists()
    assert json.loads((out / "changelog.json").read_text(encoding="utf-8"))["events"] == []
    assert json.loads((out / "meta.json").read_text(encoding="utf-8"))["sample"] is False
