"""바이트가 같은 그림 찾기 (dupcheck.py) — 못 읽는 파일 하나가 스캔·이미지 넣기 전체를 멈추지 않게 (2026-11-29, Gemini 리뷰).

전에는 크기가 같은 기존 그림을 열다가 OSError(다른 프로그램이 잠금·권한)가 나면 그대로 올라가 스캔이 멈췄다. 이제 그 파일은
누구와도 '같다' 고 하지 않는다. 잠금은 OS 마다 달라 `file_md5` 를 그 경로에서만 실패하는 대역으로 간다.
"""
from __future__ import annotations

import pytest

from autolabel import dupcheck
from autolabel.dupcheck import DupIndex, find_duplicates


def row(i: int, path) -> dict:
    return {"id": i, "path": str(path), "status": "approved", "split": None, "n_boxes": 0}


@pytest.fixture
def files(tmp_path, monkeypatch):
    a, b, c, new = (tmp_path / n for n in ("a.jpg", "b.jpg", "c.jpg", "new.jpg"))
    for p in (a, b, c, new):
        p.write_bytes(b"same bytes")            # 넷 다 크기·내용이 같다
    real = dupcheck.file_md5

    def locked(path):
        if str(path) == str(a):
            raise PermissionError(13, "다른 프로그램이 쓰는 중", str(path))
        return real(path)

    monkeypatch.setattr(dupcheck, "file_md5", locked)
    return a, b, c, new


def test_an_unreadable_existing_file_is_skipped_not_fatal(files):
    a, b, c, new = files
    idx = DupIndex([row(1, a), row(2, b)])
    assert idx.find(str(new))["id"] == 2        # 못 읽는 a 는 건너뛰고 b 와 짝


def test_an_unreadable_new_file_matches_nothing(files):
    a, b, c, new = files
    assert DupIndex([row(2, b)]).find(str(a)) is None


def test_duplicate_groups_leave_out_unreadable_files(files):
    a, b, c, new = files
    groups = find_duplicates([row(1, a), row(2, b), row(3, c)])
    assert [[r["id"] for r in g] for g in groups] == [[2, 3]]
