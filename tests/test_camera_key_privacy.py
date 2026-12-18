"""새로 모은 카메라의 키가 git 에 들어가지 않게 (2026-12-09 리뷰 — 문서 둘과 테스트 하나에 진짜 키가 들어가 공개 저장소에 올라갔다).

새로 모은 CCTV 카메라의 키(영문 세 글자-한두 글자-번호 꼴)는 화면에 찍힌 지명의 줄임말이다 — 사용자 결정(2026-11-29 '키를 빼고
push')으로 git 에는 적지 않는다. 문서·주석에는 `tools/embed_overlap.py --anon` 이 매긴 번호(`cNN` — 대응표는 git 밖)나 '카메라 N대' 로
적고, 테스트에는 지어낸 키만 쓴다. 이미 git 에 있는 꼴(`ah-`·`vid-`·`virat-`·`hw-`·`cam-`)은 이 꼴에 걸리지 않는다.

ITS 카메라의 키(`its-<번호>`)도 적지 않는다 (2026-12-18 — 테스트 하나에 등록된 카메라의 번호 둘이 촬영 시각과 함께 올라가 있었다). 번호는
지명이 아니지만 ITS API 의 목록에서 그 번호로 이름·좌표가 나온다. 아무 수나 지어내면 진짜 번호일 수 있어(그날 예시로 쓰던 셋 중 둘이
목록에 있었다) 지어낸 번호는 `MADE_UP_ITS` 꼴(999 로 시작하는 여섯 자리 — 목록의 가장 큰 번호는 다섯 자리다)로만 쓴다. **검사에
걸려야 하는 예시도 999 로 시작하는 다른 자릿수로 짓는다** — 12-18 Gemini 리뷰: 이 파일의 경계 예시(`its-`·`its_` 옆의 숫자)에 등록된
카메라의 번호 하나가, 걸리는 예시에 목록에 있는 번호 둘이 남아 있었다(12-18 목록 10,840대는 1–96274 — 그 예시들은 목록에 없다).

이 테스트는 추적되는 파일(확장자와 상관없이 — NUL 바이트가 없는 것)에서 그 꼴을 글자로 찾는다(ITS 는 대소문자 없이). 걸리면: 진짜
키면 번호로 바꾸고, 테스트용으로 지어낸 키면 아래 `MADE_UP` 에 더한다. **커밋 메시지와 `its-` 없이 숫자만 적은 번호는 여기서 못
본다** — 거기에도 적지 말 것.
"""

from __future__ import annotations

import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
KEY = re.compile(r"(?<![A-Za-z0-9-])[a-z][a-z0-9]{2}-[a-z]{1,2}-[0-9]{1,2}(?![A-Za-z0-9])")   # 가운데 글자에 숫자가 든 키도
ITS = re.compile(r"(?<![A-Za-z0-9-])its-[0-9]+(?![A-Za-z0-9])", re.IGNORECASE)               # 파일 이름(its-<번호>_<시각>)도
MADE_UP = {"abc-k-0", "xyz-j-1", "new-k-0", "xxx-k-0"}       # 테스트·문서의 예시 — 실제 카메라가 아니다
MADE_UP_ITS = re.compile("its-" + r"999[0-9]{3}", re.IGNORECASE)   # 이어 붙인 것은 이 줄이 제 검사에 걸리지 않게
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


def collected_keys(text: str) -> list[re.Match]:
    """글 속의 새로 모은 카메라의 키 — 지어낸 것은 뺀다."""
    return ([m for m in KEY.finditer(text) if m.group(0) not in MADE_UP]
            + [m for m in ITS.finditer(text) if not MADE_UP_ITS.fullmatch(m.group(0))])


def test_the_pattern_catches_the_key_shape_and_not_the_shapes_already_in_git():
    for hit in ("q" + "rs-k-0", "q" + "rs-jk-12", "q" + "2s-k-1"):                       # 이어 붙여 만든다(이 파일이 제 검사에 걸리지 않게)
        assert KEY.fullmatch(hit) and KEY.search(f"카메라 `{hit}` 의 val 3장"), hit
    for ok in ("ah-0052", "vid-07", "hw-04", "cam-01", "virat-0503", "x-2", "sub-k-0x", "pre-abc-k-0", "c36"):
        assert not KEY.search(ok), ok


def test_an_its_camera_number_is_caught_and_a_made_up_one_is_not():
    # 999 로 시작해도 여섯 자리가 아니면 걸린다 — 예시도 그렇게 짓는다(ITS 목록에 없는 번호, 머리말)
    for number in ("999", "9990", "99900", "9990011"):
        for prefix in ("its-", "ITS-"):
            hit = prefix + number
            for text in (hit, f"카메라 {hit}번", f'"{hit}_20260102_030405.mp4"', f"clips/{hit}/a.jpg"):
                assert [m.group(0) for m in collected_keys(text)] == [hit], text
    for ok in ("its-999001", "ITS-999001", "its-999001_20260102_030405.mp4", "its-<번호>", "its-*", "bits-99900", "xits-999",
               "its_99900", "its-99900x"):
        assert not collected_keys(ok), ok


def test_a_key_in_a_file_without_a_text_extension_is_caught(tmp_path, monkeypatch):
    """확장자가 없거나 낯선 파일(.gitignore·LICENSE)도 본다 — 12-18 전에는 확장자 목록에 있는 글 파일만 봤다. 그림 같은 이진 파일은 뺀다."""
    key = "q" + "rs-k-0"                                                                 # 이어 붙여 만든다(위와 같다)
    for name in (".gitignore", "LICENSE", "notes.ignore"):
        (tmp_path / name).write_text(f"# {key}\n", encoding="utf-8")
    (tmp_path / "frame.jpg").write_bytes(b"\xff\xd8\x00" + key.encode())
    monkeypatch.setattr(sys.modules[__name__], "tracked", lambda: sorted(tmp_path.iterdir()))
    found, seen = scan_tracked()
    assert seen == 3, seen
    assert sorted(found) == [key] and len(found[key]) == 3, found


def scan_tracked() -> tuple[dict[str, list[str]], int]:
    """추적 파일 가운데 글 파일(첫 8KB 에 NUL 바이트가 없는 것)의 키 → ['경로:줄'], 그리고 훑은 파일 수."""
    found: dict[str, list[str]] = {}
    seen = 0
    for path in tracked():
        if not path.is_file():
            continue
        data = path.read_bytes()
        if b"\0" in data[:8192]:                                          # 그림·가중치 같은 이진 파일
            continue
        seen += 1
        text = data.decode("utf-8", errors="ignore")
        for m in collected_keys(text):
            line = text.count("\n", 0, m.start()) + 1
            where = path.relative_to(ROOT).as_posix() if path.is_relative_to(ROOT) else path.name
            found.setdefault(m.group(0), []).append(f"{where}:{line}")
    return found, seen


def test_no_tracked_text_file_holds_a_collected_camera_key():
    found, seen = scan_tracked()
    assert seen > 100, seen                                              # 파일을 실제로 훑었다
    assert not found, ("새로 모은 카메라의 키 꼴이 추적 파일에 있다 — 진짜 키면 번호(cNN)로 바꾸고, 지어낸 키면 MADE_UP 에 더할 것"
                       "(지어낸 ITS 번호는 999 로 시작하는 여섯 자리로): "
                       + "; ".join(f"{k} ({', '.join(v[:3])})" for k, v in sorted(found.items())))
