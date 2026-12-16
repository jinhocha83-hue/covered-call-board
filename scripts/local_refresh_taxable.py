"""[국내 PC 전용] 운용사 공시 '주당 과세표준액'을 받아 data/kr_taxable.json 에 누적한다.

왜 로컬인가: 운용사 사이트는 해외 IP(GitHub Actions)에서 막히는 경우가 많다. 한 번 공시된 과표는 바뀌지 않으므로
국내 PC에서 월 1회 실행해 커밋하면 Actions 빌드가 그 값을 계속 쓴다(빈 결과로 덮어쓰지 않음).

현재 지원: TIGER(미래에셋) '전체 분배 내역'. 다른 운용사는 data/kr_distributions_manual.csv 의 taxable 열로 보완.

실행:
    PYTHONPATH=src python scripts/local_refresh_taxable.py [--months 15]
    git add data/kr_taxable.json && git commit -m "data: 과세표준액 갱신" && git push
"""
import argparse
import sys
from pathlib import Path


def main(argv: list[str] | None = None) -> int:
    sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))  # 소스 트리에서 바로 실행
    from ccboard import kr_dist as KD

    ap = argparse.ArgumentParser()
    ap.add_argument("--months", type=int, default=15)
    a = ap.parse_args(argv)
    got = KD.tiger_taxable(a.months)
    if not got:
        print("TIGER 과표 0건 — 해외 IP이거나 사이트 구조 변경. 국내 네트워크에서 다시 실행하세요.")
        return 1
    added = KD.save_taxable(got)
    print(f"TIGER 과표 {len(got)}건 수신, 신규 {added}건 추가 → {KD.TAXABLE}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
