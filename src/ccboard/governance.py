"""설계 문서(DESIGN_DECISIONS.md·PROMPT_MAINTENANCE.md)의 기계적 규칙 검사.

문서에만 적어 둔 규칙은 지켜지지 않는다. CI의 `pytest` 가 매 실행 아래를 확인한다.
- `data/strategy_meta.yaml`: 모든 항목에 `source` 필수, `verified: true` 는 `checked_at`(YYYY-MM-DD) 필수
- `src/`·`scripts/` 코드에 FunETF·ETFCHECK 자동 수집(funetf/etfcheck) 흔적 금지
  → DESIGN_DECISIONS.md: 두 사이트는 사람이 화면으로 대조하는 참고처일 뿐, 스크립트 수집 대상이 아니다
- 린트 억제 주석으로 넘기지 않는다 → 규칙을 끌 일이 생기면 pyproject.toml 에 이유와 함께 정책으로 남긴다
"""
from __future__ import annotations

import re
from collections.abc import Iterator
from datetime import date
from pathlib import Path

FORBIDDEN_SOURCES = ("funetf", "etfcheck")
SCAN_DIRS = ("src", "scripts")
SOURCE_SUFFIXES = (".py",)
# 규칙을 정의하는 이 파일은 금지어를 본문에 담고 있으므로 검사에서 제외한다
SELF = Path(__file__).resolve()

# 린트 억제 주석 — 생성된 문자열로 만들어 이 파일 자체가 검사에 걸리지 않게 한다
_SUPPRESSION = re.compile(r"#\s*no" + r"qa")


def meta_entries(meta: dict) -> Iterator[tuple[str, dict]]:
    """strategy_meta.yaml → (사람이 알아볼 라벨, 항목)."""
    for market in ("kr", "us"):
        for i, entry in enumerate(meta.get(market) or []):
            label = entry.get("match_name") or entry.get("ticker") or f"{market}[{i}]"
            yield f"{market}:{label}", entry


def check_strategy_meta(meta: dict) -> list[str]:
    """출처 규칙 위반 목록(비어 있으면 통과).

    - 모든 항목: `source` 가 비어 있으면 안 된다(운용사 페이지·기사여도 출처는 남긴다)
    - `verified: true`(투자설명서로 확인): `checked_at` 이 YYYY-MM-DD 형식이어야 한다
    """
    problems: list[str] = []
    for label, entry in meta_entries(meta):
        source = str(entry.get("source") or "").strip()
        if not source:
            problems.append(f"{label}: source 없음")
        if entry.get("verified") is True:
            checked = str(entry.get("checked_at") or "").strip()
            if not checked:
                problems.append(f"{label}: verified: true 인데 checked_at 없음")
            elif not _is_iso_date(checked):
                problems.append(f"{label}: checked_at 형식 오류({checked}) — YYYY-MM-DD")
    return problems


def _is_iso_date(value: str) -> bool:
    try:
        date.fromisoformat(value)
    except ValueError:
        return False
    return True


def check_forbidden_sources(root: Path) -> list[str]:
    """src/·scripts/ 코드에서 FunETF·ETFCHECK 수집 흔적을 찾는다(URL·호스트·import)."""
    problems: list[str] = []
    for rel in SCAN_DIRS:
        for path in sorted((root / rel).rglob("*")):
            if path.suffix not in SOURCE_SUFFIXES or not path.is_file():
                continue
            if path.resolve() == SELF:
                continue
            for lineno, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
                low = line.lower()
                for bad in FORBIDDEN_SOURCES:
                    if bad in low:
                        problems.append(f"{path.relative_to(root)}:{lineno}: 금지 소스 '{bad}' — 수동 대조만 허용")
    return problems


def check_no_suppression_comments(root: Path) -> list[str]:
    """린트 억제 주석이 남아 있으면 실패 — 억제 대신 코드를 고치거나 pyproject 정책으로 옮긴다."""
    problems: list[str] = []
    for rel in (*SCAN_DIRS, "tests"):
        for path in sorted((root / rel).rglob("*")):
            if path.suffix not in SOURCE_SUFFIXES or not path.is_file():
                continue
            for lineno, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
                if _SUPPRESSION.search(line):
                    problems.append(f"{path.relative_to(root)}:{lineno}: 린트 억제 주석")
    return problems
