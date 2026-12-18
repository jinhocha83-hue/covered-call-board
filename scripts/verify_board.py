#!/usr/bin/env python3
"""커버드콜 보드 UI 검증 하네스 — 한 명령으로 5개 화면을 띄워 데스크톱·모바일을 훑는다.

사용
    python3 scripts/verify_board.py
    python3 scripts/verify_board.py --port 8123 --out /tmp/verify --timeout 45 --json-only

하는 일
 1. docs/ 를 http.server 로 띄운다(fetch 로 JSON 을 읽으므로 file:// 로는 화면이 비어 버린다).
 2. Playwright Chromium 으로 데스크톱 1440x900 과 모바일 390x844 에서 index·compare·simulator·structure·review 를 연다.
 3. 시장/유형/컬럼 세그, 검색, 행 클릭(드로어), CSV 내려받기, 기간·계좌 전환을 눌러 본다.
 4. 콘솔 오류·페이지 오류·HTTP 4xx/5xx·가로 스크롤·하단 독 8칸·표 행 수를 검사한다.
 5. 스크린샷 PNG 와 report.json 을 --out 디렉터리에 남긴다(기본: downloads/verify-covered-call-board).

종료 코드
 0 = 모든 검사 통과, 1 = 실패한 검사 있음(콘솔 오류·가로 스크롤 등), 2 = 실행 환경 문제.

환경
 이 워크스페이스는 Chromium 이 요구하는 시스템 라이브러리(libnspr4 등)를 기본 경로에서 찾지 못한다.
 그래서 `.local/chromelibs` 와 `.cache/ms-playwright` 가 있으면 스크립트가 스스로 LD_LIBRARY_PATH 와
 PLAYWRIGHT_BROWSERS_PATH 를 채운다. CI 에서는 `pip install -r requirements-verify.txt` 와
 `python3 -m playwright install --with-deps chromium` 만 미리 해 두면 같은 명령이 그대로 돈다.
"""
import argparse
import contextlib
import json
import os
import sys
import threading
from datetime import UTC, datetime, timedelta, timezone
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

BOARD = "covered-call-board"
REPO_ROOT = Path(__file__).resolve().parents[1]
DOCS_DIR = REPO_ROOT / "docs"
PAGES = ("index.html", "compare.html", "simulator.html", "structure.html", "review.html")
# 시뮬레이터·구조 비교는 빈 화면으로 시작하므로 실제 종목을 실은 딥링크로 검사한다(대시보드의 행 클릭과 같은 경로).
DEEP_LINKS = {
    "simulator.html": "?ids=KR%3A498400%2CUS%3AJEPI%2CKR%3A486290&acct=GENERAL&amt=100000000",
    "structure.html": "?ids=KR%3A498400%2CKR%3A486290",
}
DOCK_SIZE = 8
KST = timezone(timedelta(hours=9))

WORKSPACE = REPO_ROOT.parent
CHROMELIB_DIRS = (
    WORKSPACE / ".local" / "chromelibs" / "usr" / "lib" / "x86_64-linux-gnu",
    WORKSPACE / ".local" / "chromelibs" / "usr" / "lib",
)
BROWSER_DIRS = (WORKSPACE / ".cache" / "ms-playwright",)

# 화면 상태를 한 번에 읽는 조회식 — 모든 페이지에 공통인 것만 담고, 페이지별 값은 interactions 에서 따로 본다.
METRICS_JS = """() => {
  const q = s => document.querySelector(s);
  const qa = s => [...document.querySelectorAll(s)];
  const de = document.documentElement;
  const over = qa('body *').filter(e => {
    const r = e.getBoundingClientRect();
    return r.width > 0 && r.right > de.clientWidth + 1;
  }).slice(0, 6).map(e => e.tagName.toLowerCase() + (e.id ? '#' + e.id : '') + '@' + Math.round(e.getBoundingClientRect().right));
  const dock = q('#pickle-bottom-dock');
  const foot = qa('footer, .foot').pop();
  return {
    title: document.title,
    updated: (q('#updated') || {}).innerText || '',
    clientWidth: de.clientWidth,
    scrollWidth: de.scrollWidth,
    bodyScrollWidth: document.body.scrollWidth,
    hScroll: de.scrollWidth > de.clientWidth,
    overflowers: over,
    dockItems: qa('#pickle-bottom-dock .pdk-i').length,
    dockActive: (q('#pickle-bottom-dock .pdk-i.active .pdk-lb') || {}).innerText || '',
    dockHrefs: qa('#pickle-bottom-dock .pdk-i').map(a => a.getAttribute('href')),
    dockPosition: dock ? getComputedStyle(dock).position : '',
    dockHeight: dock ? Math.round(dock.getBoundingClientRect().height) : 0,
    dockInnerScroll: (() => { const i = q('#pickle-bottom-dock .pdk-in'); return i ? { sw: i.scrollWidth, cw: i.clientWidth } : null; })(),
    bodyPadBottom: getComputedStyle(document.body).paddingBottom,
    footerBottom: foot ? Math.round(foot.getBoundingClientRect().bottom) : 0,
    dockTop: dock ? Math.round(dock.getBoundingClientRect().top) : 0,
    rows: qa('#tbl tbody tr').length,
    cards: qa('#cards .cc-card').length,
    cols: qa('#tbl thead th').length,
    cnt: (q('#cnt') || {}).innerText || '',
    tiles: qa('.tile').length,
    canvases: qa('canvas').length,
    drawerOpen: !!q('#drawer') && q('#drawer').classList.contains('open'),
    drawerChars: q('#drawer') ? q('#drawer').innerText.length : 0,
    tables: qa('table').map(t => ({ id: t.id, rows: t.querySelectorAll('tbody tr').length, cols: t.querySelectorAll('thead th').length })),
    text: document.body.innerText.slice(0, 200),
  };
}"""

OVERLAP_JS = """() => {
  const dock = document.querySelector('#pickle-bottom-dock');
  if (!dock) return null;
  const d = dock.getBoundingClientRect();
  const foot = [...document.querySelectorAll('footer, .foot')].pop();
  const bottom = foot ? foot.getBoundingClientRect().bottom : 0;
  return { dockTop: Math.round(d.top), lastBottom: Math.round(bottom), overlap: bottom > d.top + 1 };
}"""


def bootstrap_runtime():
    """Chromium 이 이 워크스페이스에서 바로 뜨도록 환경 변수를 채운다(자식 프로세스에만 영향)."""
    notes = []
    libs = [str(p) for p in CHROMELIB_DIRS if p.is_dir()]
    if libs:
        current = [p for p in os.environ.get("LD_LIBRARY_PATH", "").split(":") if p]
        missing = [p for p in libs if p not in current]
        if missing:
            os.environ["LD_LIBRARY_PATH"] = ":".join(missing + current)
            notes.append("LD_LIBRARY_PATH += " + ":".join(missing))
    if not os.environ.get("PLAYWRIGHT_BROWSERS_PATH"):
        for path in BROWSER_DIRS:
            if path.is_dir():
                os.environ["PLAYWRIGHT_BROWSERS_PATH"] = str(path)
                notes.append(f"PLAYWRIGHT_BROWSERS_PATH={path}")
                break
    user_site = WORKSPACE / ".local" / "lib" / "python3.12" / "site-packages"
    if user_site.is_dir() and str(user_site) not in sys.path:
        sys.path.append(str(user_site))
        notes.append(f"sys.path += {user_site}")
    return notes


class BoardHandler(SimpleHTTPRequestHandler):
    """정적 파일 서버 — 캐시를 끄고 접속 로그를 남기지 않는다(항상 최신 JSON 을 읽게)."""

    def end_headers(self):
        self.send_header("Cache-Control", "no-store, max-age=0")
        super().end_headers()

    def log_message(self, fmt, *args):
        pass


class Checklist:
    """검사 항목을 모아 두고 통과/실패를 한 번에 보고한다."""

    def __init__(self):
        self.items = []

    def add(self, name, ok, detail=None):
        entry = {"name": name, "ok": bool(ok)}
        if detail is not None and detail != "" and detail != [] and detail != {}:
            entry["detail"] = detail
        self.items.append(entry)
        return bool(ok)

    @property
    def failures(self):
        return [item for item in self.items if not item["ok"]]

    def summary(self):
        total = len(self.items)
        failed = len(self.failures)
        return {"total": total, "passed": total - failed, "failed": failed, "ok": failed == 0}


def start_server(root, port):
    """로컬 정적 서버를 띄운다. 요청한 포트가 막혀 있으면 빈 포트로 넘어간다."""
    handler = partial(BoardHandler, directory=str(root))
    try:
        server = ThreadingHTTPServer(("127.0.0.1", port), handler)
        fallback = False
    except OSError:
        if port == 0:
            raise
        server = ThreadingHTTPServer(("127.0.0.1", 0), handler)
        fallback = True
    server.daemon_threads = True
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return server, server.server_address[1], fallback


def attach_signals(page, base_url):
    """콘솔 오류·페이지 오류·HTTP 4xx/5xx 를 모은다."""
    signals = {"console": [], "pageerror": [], "http": []}

    def on_console(msg):
        if msg.type == "error":
            signals["console"].append(msg.text[:300])

    def on_pageerror(err):
        signals["pageerror"].append(str(err)[:300])

    def on_response(resp):
        if resp.status >= 400 and resp.url.startswith(base_url):
            signals["http"].append(f"{resp.status} {resp.url[len(base_url):]}")

    page.on("console", on_console)
    page.on("pageerror", on_pageerror)
    page.on("response", on_response)
    return signals


def snap(page, out_dir, name, shots):
    """화면에 보이는 그대로(뷰포트)를 찍는다 — 전체 페이지 캡처는 고정 독이 문서 중간에 겹쳐 찍혀 오해를 만든다."""
    path = out_dir / name
    page.screenshot(path=str(path))
    shots.append(str(path))
    return path


def scroll_to(page, selector):
    page.evaluate("sel => { const el = document.querySelector(sel); if (el) el.scrollIntoView({block: 'start'}); }", selector)
    page.wait_for_timeout(350)


def check_signals(checks, tag, signals):
    checks.add(f"{tag} · 콘솔 오류 0건", not signals["console"], signals["console"])
    checks.add(f"{tag} · 페이지 오류 0건", not signals["pageerror"], signals["pageerror"])
    checks.add(f"{tag} · HTTP 4xx/5xx 0건", not signals["http"], signals["http"])


def check_shell(checks, tag, metrics, mobile, overlap):
    checks.add(
        f"{tag} · 가로 스크롤 없음(hScroll)",
        metrics["hScroll"] is False,
        {"scrollWidth": metrics["scrollWidth"], "clientWidth": metrics["clientWidth"],
         "overflowers": metrics["overflowers"]} if metrics["hScroll"] else None,
    )
    checks.add(f"{tag} · 하단 독 {DOCK_SIZE}칸", metrics["dockItems"] == DOCK_SIZE, metrics["dockItems"])
    checks.add(f"{tag} · 독 고정(fixed)", metrics["dockPosition"] == "fixed", metrics["dockPosition"])
    checks.add(f"{tag} · 독 현재 탭 = 커버드콜", metrics["dockActive"] == "커버드콜", metrics["dockActive"])
    checks.add(
        f"{tag} · 본문 하단 여백 ≥ 독 높이",
        _px(metrics["bodyPadBottom"]) >= metrics["dockHeight"],
        {"bodyPadBottom": metrics["bodyPadBottom"], "dockHeight": metrics["dockHeight"]},
    )
    if overlap:
        checks.add(f"{tag} · 하단 콘텐츠가 독에 가리지 않음", not overlap["overlap"], overlap)
    if mobile:
        inner = metrics["dockInnerScroll"] or {}
        checks.add(f"{tag} · 독 {DOCK_SIZE}칸이 한 줄 스크롤 컨테이너", inner.get("sw", 0) >= inner.get("cw", 0), inner)


def _px(value):
    try:
        return float(str(value).replace("px", "").strip() or 0)
    except ValueError:
        return 0.0


def table_rows(metrics, table_id):
    for table in metrics["tables"]:
        if table["id"] == table_id:
            return table["rows"]
    return 0


def fc(text, needle):
    return needle in (text or "")


def verify_index(page, tag, metrics, checks, result, out_dir, shots, mobile, timeout_ms, prefix):
    """보드 본화면: 목록 표·카드, 시장/유형 세그, 컬럼 세그, 검색, 드로어."""
    checks.add(f"{tag} · 목록 표 행 > 0", metrics["rows"] > 0, {"rows": metrics["rows"], "cnt": metrics["cnt"]})
    checks.add(f"{tag} · 모바일 카드 목록 생성", metrics["cards"] >= metrics["rows"], metric_pair(metrics))
    checks.add(f"{tag} · 표시 개수 문구", fc(metrics["cnt"], "개 표시"), metrics["cnt"])
    checks.add(f"{tag} · 갱신 시각 표시", fc(metrics["updated"], "갱신"), metrics["updated"])
    checks.add(f"{tag} · 타일 요약 5칸", metrics["tiles"] == 5, metrics["tiles"])
    snap(page, out_dir, f"{prefix}_top.png", shots)

    base_rows = metrics["rows"]
    page.click('#mkt button[data-v="US"]')
    page.wait_for_timeout(500)
    us = page.evaluate(METRICS_JS)
    result["market_us"] = {"rows": us["rows"], "cnt": us["cnt"]}
    checks.add(f"{tag} · 시장 세그(미국) 필터", 0 < us["rows"] < base_rows, {"before": base_rows, "after": us["rows"]})
    page.click('#mkt button[data-v="ALL"]')
    page.wait_for_timeout(400)

    base_cols = page.evaluate("() => document.querySelectorAll('#tbl thead th').length")
    page.click('#view button[data-v="dist"]')
    page.wait_for_timeout(500)
    dist = page.evaluate(METRICS_JS)
    result["view_dist"] = {"cols": dist["cols"], "rows": dist["rows"]}
    checks.add(f"{tag} · 컬럼 세그(분배) 확장", dist["cols"] > base_cols,
               {"before": base_cols, "after": dist["cols"]})
    checks.add(f"{tag} · 분배 컬럼 후 가로 스크롤 없음", dist["hScroll"] is False,
               dist["overflowers"] if dist["hScroll"] else None)
    page.click('#view button[data-v="core"]')
    page.wait_for_timeout(400)

    page.fill("#q", "TIGER")
    page.wait_for_timeout(600)
    search = page.evaluate(METRICS_JS)
    result["search"] = {"rows": search["rows"], "cnt": search["cnt"]}
    checks.add(f"{tag} · 검색 필터", 0 < search["rows"] < base_rows, {"before": base_rows, "after": search["rows"]})
    page.fill("#q", "")
    page.wait_for_timeout(400)

    page.click(('#cards .cc-card' if mobile else '#tbl tbody tr') + ':first-child [data-open]')
    page.wait_for_timeout(800)
    drawer = page.evaluate(METRICS_JS)
    result["drawer"] = {"open": drawer["drawerOpen"], "chars": drawer["drawerChars"]}
    checks.add(f"{tag} · 행 클릭 드로어 열림", drawer["drawerOpen"] and drawer["drawerChars"] > 200,
               {"open": drawer["drawerOpen"], "chars": drawer["drawerChars"]})
    checks.add(f"{tag} · 드로어 열린 상태 가로 스크롤 없음", drawer["hScroll"] is False,
               drawer["overflowers"] if drawer["hScroll"] else None)
    snap(page, out_dir, f"{prefix}_drawer.png", shots)
    page.keyboard.press("Escape")
    page.wait_for_timeout(400)
    closed = page.evaluate(METRICS_JS)
    checks.add(f"{tag} · Esc 로 드로어 닫힘", not closed["drawerOpen"], closed["drawerOpen"])

    scroll_to(page, ".tbl-wrap")
    snap(page, out_dir, f"{prefix}_table.png", shots)
    if not mobile:
        result["csv"] = verify_csv(page, out_dir, timeout_ms, checks)


def metric_pair(metrics):
    return {"rows": metrics["rows"], "cards": metrics["cards"]}


def verify_csv(page, out_dir, timeout_ms, checks):
    """CSV 버튼이 표 전체를 파일로 내려받는지 확인한다."""
    from playwright.sync_api import Error as PlaywrightError

    result = {"ok": False}
    try:
        with page.expect_download(timeout=timeout_ms * 1000) as info:
            page.click("#csvBtn")
        download = info.value
        target = out_dir / f"{BOARD}_export.csv"
        download.save_as(str(target))
        lines = target.read_text(encoding="utf-8-sig", errors="replace").count("\n") + 1
        result.update({"ok": True, "filename": download.suggested_filename, "bytes": target.stat().st_size,
                       "lines": lines, "path": str(target)})
    except PlaywrightError as exc:
        result["error"] = f"{type(exc).__name__}: {exc}"[:300]
    checks.add("desktop · CSV 내려받기 동작", result["ok"] and result.get("lines", 0) > 100,
               {k: result.get(k) for k in ("filename", "bytes", "lines", "error")})
    return result


def verify_compare(page, tag, metrics, checks, result, out_dir, shots, mobile, timeout_ms, prefix):
    """기초지수 비교: 지표 표·범례·기간 전환."""
    rows = table_rows(metrics, "mt")
    checks.add(f"{tag} · 성과 지표 표 행 > 0", rows > 0, {"mt": rows, "tables": metrics["tables"]})
    checks.add(f"{tag} · 차트 캔버스 존재", metrics["canvases"] > 0, metrics["canvases"])
    legend = page.evaluate("() => (document.querySelector('#legend') || {}).innerText || ''")
    checks.add(f"{tag} · 범례(선택 상품) 표시", len(legend) > 5, legend[:80])
    before = page.evaluate("() => (document.querySelector('#sub') || {}).innerText || ''")
    page.click('#period button[data-v="3M"]')
    page.wait_for_timeout(1200)
    after = page.evaluate("() => (document.querySelector('#sub') || {}).innerText || ''")
    result["period"] = {"before": before, "after": after}
    checks.add(f"{tag} · 기간 탭(3M) 전환", bool(after) and after != before, {"before": before, "after": after})
    page.click('#bench button[data-v="NDX"]')
    page.wait_for_timeout(1400)
    bench = page.evaluate(METRICS_JS)
    title = page.evaluate("() => (document.querySelector('#title') || {}).innerText || ''")
    result["bench_ndx"] = {"title": title, "hScroll": bench["hScroll"]}
    checks.add(f"{tag} · 기초지수(나스닥100) 전환", fc(title, ")") or fc(title, "vs"), title)
    checks.add(f"{tag} · 지수 전환 후 가로 스크롤 없음", bench["hScroll"] is False,
               bench["overflowers"] if bench["hScroll"] else None)


def verify_simulator(page, tag, metrics, checks, result, out_dir, shots, mobile, timeout_ms, prefix):
    """세후 현금흐름 시뮬레이터: 딥링크로 실은 종목·타일·표·계좌 전환."""
    rows = page.evaluate("() => document.querySelectorAll('#rows .sim-row').length")
    checks.add(f"{tag} · 종목 행 로드", rows > 0, {"sim_rows": rows})
    checks.add(f"{tag} · 요약 타일 4칸", metrics["tiles"] == 4, metrics["tiles"])
    checks.add(f"{tag} · 종목별 내역 표 행 > 0", table_rows(metrics, "tb") > 0, {"tb": table_rows(metrics, "tb")})
    checks.add(f"{tag} · 차트 캔버스 존재", metrics["canvases"] > 0, metrics["canvases"])
    page.click('#acct button:nth-child(2)')
    page.wait_for_timeout(1000)
    isa = page.evaluate(METRICS_JS)
    isa_rows = page.evaluate("() => document.querySelectorAll('#rows .sim-row').length")
    result["acct_isa"] = {"tiles": isa["tiles"], "rows": isa_rows, "hScroll": isa["hScroll"]}
    checks.add(f"{tag} · 계좌 유형(ISA) 전환", isa["tiles"] == 4 and isa_rows == rows,
               {"tiles": isa["tiles"], "rows": isa_rows})
    checks.add(f"{tag} · 계좌 전환 후 가로 스크롤 없음", isa["hScroll"] is False,
               isa["overflowers"] if isa["hScroll"] else None)


def verify_structure(page, tag, metrics, checks, result, out_dir, shots, mobile, timeout_ms, prefix):
    """ETF 구조 비교: 딥링크 2종목 매트릭스."""
    matrix = next((t for t in metrics["tables"] if t["id"] == "mx"), {"rows": 0, "cols": 0})
    result["matrix"] = matrix
    checks.add(f"{tag} · 구조 매트릭스 열 > 1", matrix["cols"] > 1, matrix)
    checks.add(f"{tag} · 구조 매트릭스 항목 행 > 0", matrix["rows"] > 0, matrix)
    checks.add(f"{tag} · 월별 분배율 차트", metrics["canvases"] > 0, metrics["canvases"])


def verify_review(page, tag, metrics, checks, result, out_dir, shots, mobile, timeout_ms, prefix):
    """신규·공시 점검: 변경 이력·진단·이벤트 필터."""
    cl = table_rows(metrics, "cl")
    rq = table_rows(metrics, "rq")
    result["review_tables"] = metrics["tables"]
    checks.add(f"{tag} · 변경 이력 표 행 > 0", cl > 0, {"cl": cl})
    checks.add(f"{tag} · 점검 대기 표 로드", rq > 0, {"rq": rq})
    checks.add(f"{tag} · 커버리지 진단 타일", metrics["tiles"] >= 4, metrics["tiles"])
    page.click('#evt button[data-v="편입"]')
    page.wait_for_timeout(700)
    filtered = page.evaluate(METRICS_JS)
    after = table_rows(filtered, "cl")
    result["event_filter"] = {"before": cl, "after": after}
    checks.add(f"{tag} · 이벤트 필터(편입) 동작", 0 <= after <= cl, {"before": cl, "after": after})
    checks.add(f"{tag} · 필터 후 가로 스크롤 없음", filtered["hScroll"] is False,
               filtered["overflowers"] if filtered["hScroll"] else None)


VERIFIERS = {
    "index.html": verify_index,
    "compare.html": verify_compare,
    "simulator.html": verify_simulator,
    "structure.html": verify_structure,
    "review.html": verify_review,
}
# 각 화면에서 한 장 더 찍을 위치(스크롤 지점) — 화면마다 의미 있는 구역이 다르다.
EXTRA_SHOTS = {
    "compare.html": "table",
    "simulator.html": "table",
    "structure.html": "table",
    "review.html": "table",
}


def verify_page(browser, base_url, out_dir, tag, page_name, width, height, mobile, timeout_ms, checks, shots, report, holder):
    context = browser.new_context(
        viewport={"width": width, "height": height},
        device_scale_factor=2 if mobile else 1,
        is_mobile=mobile,
        has_touch=mobile,
        accept_downloads=True,
        permissions=["clipboard-read", "clipboard-write"],
    )
    page = context.new_page()
    holder.update(page=page, context=context)  # 상호작용이 멈췄을 때 그 화면을 찍어 두려고 넘겨 둔다
    page.set_default_timeout(timeout_ms)
    signals = attach_signals(page, base_url)
    url = f"{base_url}/{page_name}{DEEP_LINKS.get(page_name, '')}"
    page.goto(url, wait_until="networkidle")
    page.wait_for_timeout(1200)
    metrics = page.evaluate(METRICS_JS)
    result = {"url": url, "viewport": f"{width}x{height}", "metrics": metrics}
    page_tag = f"{tag}/{page_name}"

    page.evaluate("window.scrollTo(0, document.body.scrollHeight)")
    page.wait_for_timeout(400)
    overlap = page.evaluate(OVERLAP_JS)
    page.evaluate("window.scrollTo(0, 0)")
    page.wait_for_timeout(250)

    check_signals(checks, page_tag, signals)
    check_shell(checks, page_tag, metrics, mobile, overlap)
    stem = page_name.replace(".html", "")
    prefix = f"{BOARD}_{tag}_{stem}"
    if page_name != "index.html":
        snap(page, out_dir, f"{prefix}_top.png", shots)
    VERIFIERS[page_name](page, page_tag, metrics, checks, result, out_dir, shots, mobile, timeout_ms, prefix)

    if EXTRA_SHOTS.get(page_name) and page.query_selector("table"):
        scroll_to(page, "table")
        snap(page, out_dir, f"{prefix}_table.png", shots)

    check_signals(checks, page_tag, signals)
    result["signals"] = signals
    result["overlap"] = overlap
    report[tag][page_name] = result
    context.close()


def check_static_files(checks):
    for name in PAGES:
        checks.add(f"docs/{name} 존재", (DOCS_DIR / name).is_file(), str(DOCS_DIR / name))
    universe = DOCS_DIR / "data" / "universe.json"
    if universe.is_file():
        try:
            payload = json.loads(universe.read_text(encoding="utf-8"))
            checks.add("universe.json 파싱", isinstance(payload.get("funds"), list) and len(payload["funds"]) > 0,
                       f"{len(payload['funds'])} funds")
        except (OSError, json.JSONDecodeError) as exc:
            checks.add("universe.json 파싱", False, str(exc))


def main(argv=None):
    parser = argparse.ArgumentParser(description="커버드콜 보드 UI 검증 하네스(5개 화면 · 데스크톱/모바일)")
    parser.add_argument("--port", type=int, default=0, help="로컬 서버 포트(기본 0 = 빈 포트 자동)")
    parser.add_argument("--out", default=str(WORKSPACE / "downloads" / f"verify-{BOARD}"),
                        help="스크린샷·report.json 을 남길 디렉터리")
    parser.add_argument("--timeout", type=float, default=30.0, help="페이지·선택자 대기 한도(초)")
    parser.add_argument("--json-only", action="store_true", help="사람용 요약을 stderr 에 찍지 않는다")
    args = parser.parse_args(argv)

    notes = bootstrap_runtime()
    try:
        from playwright.sync_api import Error as PlaywrightError
        from playwright.sync_api import sync_playwright
    except ImportError:
        print(json.dumps({"board": BOARD, "ok": False,
                          "error": "playwright 미설치 — pip install -r requirements-verify.txt 후 "
                                   "python3 -m playwright install --with-deps chromium"}, ensure_ascii=False))
        return 2

    if not (DOCS_DIR / "index.html").is_file():
        print(json.dumps({"board": BOARD, "ok": False, "error": f"문서 없음: {DOCS_DIR / 'index.html'}"}, ensure_ascii=False))
        return 2

    out_dir = Path(args.out).expanduser().resolve()
    out_dir.mkdir(parents=True, exist_ok=True)
    checks = Checklist()
    shots = []
    started = datetime.now(UTC)
    report = {"board": BOARD, "started_at": datetime.now(KST).isoformat(timespec="seconds"),
              "runtime_notes": notes, "out_dir": str(out_dir), "desktop": {}, "mobile": {}}

    server, port, fallback = start_server(DOCS_DIR, args.port)
    base_url = f"http://127.0.0.1:{port}"
    report["base_url"] = base_url
    if fallback:
        report["port_fallback"] = f"{args.port} 사용 중 → {port}"

    check_static_files(checks)
    env_failure = False
    try:
        with sync_playwright() as playwright:
            browser = playwright.chromium.launch()
            report["browser"] = {"name": "chromium", "version": browser.version}
            for tag, width, height, mobile in (("desktop", 1440, 900, False), ("mobile", 390, 844, True)):
                for page_name in PAGES:
                    page_tag = f"{tag}/{page_name}"
                    holder = {}
                    try:
                        verify_page(browser, base_url, out_dir, tag, page_name, width, height, mobile,
                                    int(args.timeout * 1000), checks, shots, report, holder)
                    except PlaywrightError as exc:
                        # 한 화면이 멈춰도 나머지 화면 검사는 계속한다(어디가 어떻게 멈춰는지 보고).
                        report[tag][page_name] = {"error": f"{type(exc).__name__}: {exc}"[:400]}
                        checks.add(f"{page_tag} · 페이지 검증 완료", False, report[tag][page_name]["error"])
                        page = holder.get("page")
                        if page is not None:
                            with contextlib.suppress(PlaywrightError):
                                snap(page, out_dir, f"{BOARD}_{tag}_{page_name.replace('.html', '')}_failure.png", shots)
            browser.close()
    except PlaywrightError as exc:
        env_failure = True
        report["error"] = f"브라우저 실행 실패: {type(exc).__name__}: {exc}"[:400]
        checks.add("브라우저 기동", False, report["error"])
    finally:
        server.shutdown()
        server.server_close()

    report["elapsed_s"] = round((datetime.now(UTC) - started).total_seconds(), 1)
    report["checks"] = checks.items
    report["summary"] = checks.summary()
    report["screenshots"] = shots
    report["finished_at"] = datetime.now(KST).isoformat(timespec="seconds")
    report["command"] = ("python3 scripts/verify_board.py " + " ".join(argv if argv is not None else sys.argv[1:])).rstrip()
    if not report["summary"]["ok"] and "error" not in report:
        report["error"] = "실패한 검사: " + ", ".join(item["name"] for item in checks.failures[:6])

    report_path = out_dir / "report.json"
    report_path.write_text(json.dumps(report, ensure_ascii=False, indent=1), encoding="utf-8")
    summary_keys = ("board", "base_url", "summary", "elapsed_s", "error")
    print(json.dumps({k: report[k] for k in summary_keys if k in report}, ensure_ascii=False, indent=1))
    if not args.json_only:
        print_summary(report, checks, report_path)
    if env_failure:
        return 2
    return 0 if report["summary"]["ok"] else 1


def print_summary(report, checks, report_path):
    summary = report["summary"]
    lines = [f"[{BOARD}] UI 검증 — {summary['passed']}/{summary['total']} 통과 · {report['elapsed_s']}초",
             f"  서버 {report['base_url']}"]
    for item in checks.failures:
        lines.append(f"  ✗ {item['name']}: {json.dumps(item.get('detail'), ensure_ascii=False)[:300]}")
    lines.append(f"  스크린샷 {len(report['screenshots'])}장 → {report['out_dir']}")
    lines.append(f"  리포트 {report_path}")
    print("\n".join(lines), file=sys.stderr)


if __name__ == "__main__":
    sys.exit(main())
