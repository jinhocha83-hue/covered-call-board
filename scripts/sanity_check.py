"""빌드 결과 검증 — 소스 장애로 유니버스가 급감하면 커밋을 막는다(exit 1)."""
import json
import subprocess
import sys

cur = json.load(open("docs/data/universe.json", encoding="utf-8"))["funds"]
try:
    prev_txt = subprocess.run(["git", "show", "HEAD:docs/data/universe.json"], capture_output=True, text=True, check=True).stdout
    prev = json.loads(prev_txt)["funds"]
except Exception:  # noqa: BLE001  첫 실행
    prev = []

for mk in ("KR", "US"):
    a = sum(f["market"] == mk for f in prev)
    b = sum(f["market"] == mk for f in cur)
    print(f"{mk}: {a} → {b}")
    if a >= 10 and b < a * 0.7:
        print(f"::error::{mk} 유니버스 30% 이상 감소 — 소스 장애 의심, 커밋 중단")
        sys.exit(1)
nodata = sum(f.get("data_quality") in (None, "no_data", "error") for f in cur)
print(f"가격 미수집: {nodata}/{len(cur)}")
if cur and nodata / len(cur) > 0.5:
    print("::error::절반 이상 가격 미수집 — yfinance 차단 의심, 커밋 중단")
    sys.exit(1)
