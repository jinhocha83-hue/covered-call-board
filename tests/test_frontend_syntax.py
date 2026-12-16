"""docs/*.html 인라인 스크립트와 assets/*.js 문법 검사 (node 필요, 없으면 skip)."""
import re
import shutil
import subprocess
from pathlib import Path

import pytest

DOCS = Path(__file__).resolve().parents[1] / "docs"
NODE = shutil.which("node")


def _sources():
    for js in sorted((DOCS / "assets").glob("*.js")):
        yield js.name, js.read_text(encoding="utf-8")
    for html in sorted(DOCS.glob("*.html")):
        text = html.read_text(encoding="utf-8")
        for i, block in enumerate(re.findall(r"<script>(.*?)</script>", text, re.DOTALL)):
            yield f"{html.name}#{i}", block


@pytest.mark.skipif(NODE is None, reason="node 없음")
@pytest.mark.parametrize("name,code", list(_sources()), ids=lambda x: x if isinstance(x, str) and len(x) < 40 else "")
def test_js_syntax(tmp_path, name, code):
    f = tmp_path / "s.js"
    f.write_text(code, encoding="utf-8")
    r = subprocess.run([NODE, "--check", str(f)], capture_output=True, text=True)
    assert r.returncode == 0, f"{name}: {r.stderr[:500]}"


def test_pages_have_nav_and_common():
    for html in DOCS.glob("*.html"):
        t = html.read_text(encoding="utf-8")
        assert "<nav></nav>" in t and "assets/common.js" in t, html.name
