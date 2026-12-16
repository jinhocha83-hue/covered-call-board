"""거버넌스 규칙 검사 — DESIGN_DECISIONS.md·PROMPT_MAINTENANCE.md 의 기계적 규칙이 지켜지는지 확인한다.

검사기 자체가 실제로 위반을 잡는지(자기 테스트)와, 이 레포가 지금 규칙을 지키는지를 함께 본다.
"""
import pytest

from ccboard import classify as C
from ccboard import governance as G

ROOT = C.ROOT


@pytest.fixture(scope="module")
def meta() -> dict:
    return C.load_yaml("data/strategy_meta.yaml")


def test_strategy_meta_matches_rules(meta):
    """이 레포의 전략 메타: 모든 항목에 출처, verified 는 checked_at 날짜까지."""
    assert G.check_strategy_meta(meta) == []


def test_meta_rule_catches_missing_source_and_checked_at():
    bad = {"kr": [{"match_name": "A", "verified": True},
                  {"match_name": "B", "verified": True, "source": "투자설명서 p.12", "checked_at": "2026-13-01"},
                  {"match_name": "C", "verified": False, "source": ""}],
           "us": [{"ticker": "XYZ", "verified": True, "source": "497K", "checked_at": "2026-10-05"}]}
    problems = G.check_strategy_meta(bad)
    assert "kr:A: source 없음" in problems
    assert "kr:A: verified: true 인데 checked_at 없음" in problems
    assert any("kr:B: checked_at 형식 오류" in p for p in problems)
    assert "kr:C: source 없음" in problems
    assert not any(p.startswith("us:") for p in problems)   # 규칙을 지킨 항목은 문제 없음


def test_no_scraping_of_forbidden_sources():
    """FunETF·ETFCHECK 는 사람이 화면으로 대조하는 참고처 — 코드로 수집하지 않는다."""
    assert G.check_forbidden_sources(ROOT) == []


def test_forbidden_source_detector_flags(tmp_path):
    (tmp_path / "src").mkdir()
    (tmp_path / "scripts").mkdir()
    (tmp_path / "src" / "fetch.py").write_text(
        'URL = "https://www.funetf.co.kr/api/etf"\n', encoding="utf-8")
    (tmp_path / "scripts" / "check.py").write_text("# etfcheck 참고\n", encoding="utf-8")
    problems = G.check_forbidden_sources(tmp_path)
    assert len(problems) == 2
    assert problems[0].startswith("src/fetch.py:1")
    assert "etfcheck" in problems[1]


def test_no_lint_suppression_comments():
    """린트 억제 주석을 남기지 않는다(ruff check 가 0건이어도 억제는 부채)."""
    assert G.check_no_suppression_comments(ROOT) == []


def test_suppression_detector_flags(tmp_path):
    (tmp_path / "src").mkdir()
    (tmp_path / "src" / "x.py").write_text(
        "try:\n    pass\nexcept Exception:  # no" + "qa: BLE001\n    pass\n", encoding="utf-8")
    assert G.check_no_suppression_comments(tmp_path)
