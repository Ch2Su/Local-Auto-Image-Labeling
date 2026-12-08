"""새로 모은 카메라의 키가 git 에 들어가지 않게 (2026-12-09 리뷰 — 문서 둘과 테스트 하나에 진짜 키가 들어가 공개 저장소에 올라갔다).

새로 모은 CCTV 카메라의 키(영문 세 글자-한두 글자-번호 꼴)는 화면에 찍힌 지명의 줄임말이다 — 사용자 결정(2026-11-29 '키를 빼고
push')으로 git 에는 적지 않는다. 문서·주석에는 `tools/embed_overlap.py --anon` 이 매긴 번호(`cNN` — 대응표는 git 밖)나 '카메라 N대' 로
적고, 테스트에는 지어낸 키만 쓴다. 이미 git 에 있는 꼴(`ah-`·`vid-`·`virat-`·`hw-`·`cam-`)은 이 꼴에 걸리지 않는다.

이 테스트는 추적되는 글 파일에서 그 꼴을 글자로 찾는다. 걸리면: 진짜 키면 번호로 바꾸고, 테스트용으로 지어낸 키면 아래 `MADE_UP`
에 더한다. **커밋 메시지는 여기서 못 본다** — 메시지에도 적지 말 것.
"""

from __future__ import annotations

import re
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
KEY = re.compile(r"(?<![A-Za-z0-9-])[a-z][a-z0-9]{2}-[a-z]{1,2}-[0-9]{1,2}(?![A-Za-z0-9])")   # 가운데 글자에 숫자가 든 키도
MADE_UP = {"abc-k-0", "xyz-j-1", "new-k-0", "xxx-k-0"}       # 테스트·문서의 예시 — 실제 카메라가 아니다
TEXT = {".md", ".py", ".js", ".html", ".css", ".yaml", ".yml", ".json", ".txt", ".sh", ".bat", ".toml", ".csv", ".tsv", ".ini", ".cfg"}
SKIP_DIRS = {".git", ".venv", "graft", "data", "node_modules", "__pycache__", ".trail", ".pytest_cache"}


def tracked() -> list[Path]:
    """git 이 추적하는 파일. git 을 못 부르면(압축을 푼 사본) 저장소를 걸어서 모은다 — 건너뛰지 않는다."""
    try:
        out = subprocess.run(["git", "-C", str(ROOT), "ls-files", "-z"], capture_output=True, check=True).stdout
        names = [n for n in out.decode("utf-8").split("\0") if n]
        if names:
            return [ROOT / n for n in names]
    except (OSError, subprocess.CalledProcessError):
        pass
    return [p for p in ROOT.rglob("*") if p.is_file() and not SKIP_DIRS.intersection(p.relative_to(ROOT).parts)]


def test_the_pattern_catches_the_key_shape_and_not_the_shapes_already_in_git():
    for hit in ("q" + "rs-k-0", "q" + "rs-jk-12", "q" + "2s-k-1"):                       # 이어 붙여 만든다(이 파일이 제 검사에 걸리지 않게)
        assert KEY.fullmatch(hit) and KEY.search(f"카메라 `{hit}` 의 val 3장"), hit
    for ok in ("ah-0052", "vid-07", "hw-04", "cam-01", "virat-0503", "x-2", "sub-k-0x", "pre-abc-k-0", "c36"):
        assert not KEY.search(ok), ok


def test_no_tracked_text_file_holds_a_collected_camera_key():
    found: dict[str, list[str]] = {}
    seen = 0
    for path in tracked():
        if path.suffix.lower() not in TEXT or not path.is_file():
            continue
        seen += 1
        text = path.read_bytes().decode("utf-8", errors="ignore")
        for m in KEY.finditer(text):
            if m.group(0) not in MADE_UP:
                line = text.count("\n", 0, m.start()) + 1
                found.setdefault(m.group(0), []).append(f"{path.relative_to(ROOT).as_posix()}:{line}")
    assert seen > 100, seen                                               # 파일을 실제로 훑었다
    assert not found, ("새로 모은 카메라의 키 꼴이 추적 파일에 있다 — 진짜 키면 번호(cNN)로 바꾸고, 지어낸 키면 MADE_UP 에 더할 것: "
                       + "; ".join(f"{k} ({', '.join(v[:3])})" for k, v in sorted(found.items())))
