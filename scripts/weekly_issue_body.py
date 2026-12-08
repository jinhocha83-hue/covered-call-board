"""주간 점검 Issue 본문: 최근 7일 changelog(편입·이탈·명칭·메타 변경) + 미처리 공시 수."""
import json
from datetime import date, timedelta

since = (date.today() - timedelta(days=7)).isoformat()
ev = [e for e in json.load(open("docs/data/changelog.json", encoding="utf-8"))["events"] if e["d"] >= since]
fl = json.load(open("docs/data/filings.json", encoding="utf-8")).get("items", [])
print("최근 7일 변경 사항입니다. `PROMPT_MAINTENANCE.md`를 Claude Code로 실행해 `data/strategy_meta.yaml`을 갱신하세요.\n")
if ev:
    print("| 일자 | 구분 | 종목 | 내용 |\n|---|---|---|---|")
    for e in ev:
        print(f"| {e['d']} | {e['type']} | {e['name']} ({e['id']}) | {e['detail']} |")
print(f"\n미처리 공시(SEC/DART): {sum(1 for x in fl if not x.get('reviewed'))}건 — docs/data/filings.json")
