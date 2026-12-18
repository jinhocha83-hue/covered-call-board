"""verify_board.py 하네스의 뼈대 검사 — 브라우저 없이 도는 부분만 확인한다.

목적: 보드를 개편할 때 하네스가 조용히 어긋나지 않게 한다(선택자·검사 집계·딥링크 화면 목록).
브라우저를 띄우는 실행 자체는 `python3 scripts/verify_board.py` 로 따로 돌린다(CI 게이트에는 넣지 않는다).
"""
import importlib.util
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts" / "verify_board.py"


def _load_harness():
    spec = importlib.util.spec_from_file_location("verify_board", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    sys.modules.setdefault("verify_board", module)
    spec.loader.exec_module(module)
    return module


def test_checklist_summary():
    mod = _load_harness()
    checks = mod.Checklist()
    checks.add("통과", True)
    checks.add("실패", False, {"why": 1})
    assert checks.summary() == {"total": 2, "passed": 1, "failed": 1, "ok": False}
    assert [item["name"] for item in checks.failures] == ["실패"]
    assert checks.failures[0]["detail"] == {"why": 1}


def test_table_rows_helper():
    mod = _load_harness()
    metrics = {"tables": [{"id": "cl", "rows": 16}, {"id": "rq", "rows": 306}]}
    assert mod.table_rows(metrics, "rq") == 306
    assert mod.table_rows(metrics, "nope") == 0
    assert mod._px("67px") == 67.0
    assert mod._px("n/a") == 0.0


def test_probe_selectors_match_shell():
    """하네스가 의존하는 하단 독·보드 표 선택자가 실제 문서에 있는지."""
    mod = _load_harness()
    html = (ROOT / "docs" / "index.html").read_text(encoding="utf-8")
    assert 'id="pickle-bottom-dock"' in html
    assert 'id="tbl"' in html and 'id="cards"' in html
    assert mod.DOCK_SIZE == 8
    assert "pickle-bottom-dock .pdk-i" in mod.METRICS_JS


def test_pages_and_deep_links_point_to_real_files():
    mod = _load_harness()
    for name in mod.PAGES:
        assert (ROOT / "docs" / name).is_file(), name
    for name in mod.DEEP_LINKS:
        assert name in mod.PAGES


@pytest.mark.parametrize("page", ["index.html", "compare.html", "simulator.html", "structure.html", "review.html"])
def test_every_page_has_verifier(page):
    mod = _load_harness()
    assert page in mod.VERIFIERS
