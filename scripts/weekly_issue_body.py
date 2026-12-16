"""주간 점검 Issue 본문: 최근 7일 changelog(편입·이탈·명칭·메타 변경) + 미처리 공시 수."""
import json
from datetime import date, timedelta
from pathlib import Path

CHANGELOG = Path("docs/data/changelog.json")
FILINGS = Path("docs/data/filings.json")


def main() -> int:
    since = (date.today() - timedelta(days=7)).isoformat()
    events = [e for e in json.loads(CHANGELOG.read_text(encoding="utf-8"))["events"] if e["d"] >= since]
    filings = json.loads(FILINGS.read_text(encoding="utf-8")).get("items", [])
    print("최근 7일 변경 사항입니다. `PROMPT_MAINTENANCE.md`를 Claude Code로 실행해 "
          "`data/strategy_meta.yaml`을 갱신하세요.\n")
    if events:
        print("| 일자 | 구분 | 종목 | 내용 |\n|---|---|---|---|")
        for e in events:
            print(f"| {e['d']} | {e['type']} | {e['name']} ({e['id']}) | {e['detail']} |")
    print(f"\n미처리 공시(SEC/DART): {sum(1 for x in filings if not x.get('reviewed'))}건 — docs/data/filings.json")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
