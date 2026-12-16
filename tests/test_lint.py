"""린트 게이트 — `ruff check src scripts tests` 를 테스트로도 돌린다.

원래는 워크플로(.github/workflows/main.yml)에 ruff 단계를 두는 것이 맞지만, 이 레포에 쓰는
GitHub App 에 `workflows` 권한이 없어 워크플로 파일을 커밋할 수 없다(2026-12-16 확인).
그래서 CI 가 이미 실행하는 pytest 단계를 통해 같은 검사를 건다.

워크플로에 ruff 단계가 추가되면 이 파일은 지워도 된다(중복 실행을 피하려면).
로컬에 ruff 가 없으면 skip 한다 — `pip install -r requirements.txt` 로 설치된다.
"""
import importlib.util
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
HAS_RUFF = importlib.util.find_spec("ruff") is not None


@pytest.mark.skipif(not HAS_RUFF, reason="ruff 없음 — pip install -r requirements.txt")
def test_ruff_clean():
    r = subprocess.run([sys.executable, "-m", "ruff", "check", "src", "scripts", "tests"],
                       cwd=ROOT, capture_output=True, text=True)
    assert r.returncode == 0, f"ruff {r.returncode}\n{r.stdout}\n{r.stderr}"
