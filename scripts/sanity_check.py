"""빌드 결과 검증 — 소스 장애로 유니버스가 급감하면 커밋을 막는다(exit 1).

CI의 빌드 단계 뒤에 돈다. `git show HEAD:docs/data/universe.json` 으로 직전 결과와 비교한다.
"""
import json
import subprocess
import sys
from pathlib import Path

UNIVERSE = Path("docs/data/universe.json")
GIT = "git"  # PATH 조회 — 절대경로를 쓰지 않는다(러너 환경마다 다름)


def load_current() -> list[dict]:
    return json.loads(UNIVERSE.read_text(encoding="utf-8"))["funds"]


def load_previous() -> list[dict]:
    """직전 커밋의 유니버스. 첫 실행(파일 없음)이거나 git 이 없으면 빈 목록."""
    try:
        prev_txt = subprocess.run([GIT, "show", "HEAD:docs/data/universe.json"],
                                   capture_output=True, text=True, check=True).stdout
        return json.loads(prev_txt)["funds"]
    except (OSError, subprocess.SubprocessError, ValueError):
        return []


def main() -> int:
    cur = load_current()
    prev = load_previous()

    for mk in ("KR", "US"):
        a = sum(f["market"] == mk for f in prev)
        b = sum(f["market"] == mk for f in cur)
        print(f"{mk}: {a} → {b}")
        if a >= 10 and b < a * 0.7:
            print(f"::error::{mk} 유니버스 30% 이상 감소 — 소스 장애 의심, 커밋 중단")
            return 1

    nodata = sum(f.get("data_quality") in (None, "no_data", "error") for f in cur)
    print(f"가격 미수집: {nodata}/{len(cur)}")
    if cur and nodata / len(cur) > 0.5:
        print("::error::절반 이상 가격 미수집 — yfinance 차단 의심, 커밋 중단")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
