"""내보내기(export.py)가 원본을 지우거나 덮지 않게 (2026-11-29, Gemini 리뷰 #3·#5).

- 내보내기는 다시 쓸 때 `images/`·`labels/` 를 통째로 비운다. 그래서 내보낼 폴더가 프로젝트 데이터 폴더(DB 폴더·미라벨·정리·시드·
  학습 세트)와 같거나 그 안·위면 거절한다 — 새 프로젝트의 빈 `labeled/` 로 한 번 내보낸 뒤 정리가 원본을 그 아래로 옮기고 다시
  내보내면 원본이 통째로 지워졌다.
- 같은 이름은 해시를 붙여 가르는데, 그 해시 이름이 이미 있으면(정리가 같은 공식으로 붙인 `frame__<해시>`) 번호를 더 붙인다 — 전에는
  앞의 그림·라벨을 조용히 덮고 두 분할 목록이 같은 파일을 가리켰다.
"""

from __future__ import annotations

import hashlib
import sys
from pathlib import Path

import pytest
from PIL import Image

from autolabel.export import export_yolo
from helpers import box


def jpeg(path: Path, colour) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    Image.new("RGB", (16, 16), colour).save(path, "JPEG")
    return path


def approved(store, path: Path, split: str, cls: int) -> int:
    store.ingest_batch([{"path": str(path), "source": "collected", "width": 16, "height": 16, "status": "approved",
                         "boxes": [box(cls=cls)], "camera": None}])
    with store.connect() as con:
        i = int(con.execute("SELECT id FROM images WHERE path=?", (str(path),)).fetchone()[0])
    store.set_splits([(i, split)])
    return i


@pytest.mark.parametrize("where", ["labeled", "labeled_images", "db_folder", "unlabeled", "dataset", "parent_of_data",
                                   "seed_inside"])
def test_export_refuses_project_data_folders(cfg, store, tmp_path, where):
    out = {"labeled": cfg.labeled, "labeled_images": cfg.labeled / "images", "db_folder": cfg.db.parent,
           "unlabeled": cfg.unlabeled, "dataset": cfg.dataset, "parent_of_data": cfg.db.parent.parent,
           "seed_inside": cfg.seed_images / "out"}[where]
    with pytest.raises(RuntimeError, match="겹쳐 내보내지 않습니다"):
        export_yolo(cfg, store, out)
    assert not (out / "export_info.json").exists()


def test_a_new_folder_inside_the_db_folder_is_fine(cfg, store, tmp_path):
    """DB 폴더 안이라도 그림 폴더(미라벨·정리·시드)·학습 세트와 겹치지 않는 새 폴더는 된다 — 그림은 그 아래에만 있다."""
    out = cfg.db.parent / "labels_only"
    rep = export_yolo(cfg, store, out)
    assert rep.out_dir == out and (out / "export_info.json").exists()


def test_a_tidy_style_hashed_name_does_not_get_overwritten(cfg, store, tmp_path):
    """id 1 `labeled/images/frame.jpg`, id 2 정리가 이름을 피해 옮긴 `labeled/images/frame__<H>.jpg`(H = 그때의 미라벨 경로 해시),
    id 3 같은 미라벨 자리에 새로 들어온 `frame.jpg` — 셋 다 다른 이름으로 나가고 train·val 목록이 같은 파일을 가리키지 않는다."""
    again = cfg.unlabeled / "frame.jpg"
    h = hashlib.sha1(str(again).encode()).hexdigest()[:8]
    a = approved(store, jpeg(cfg.labeled / "images" / "frame.jpg", (255, 0, 0)), "train", 0)
    b = approved(store, jpeg(cfg.labeled / "images" / f"frame__{h}.jpg", (0, 255, 0)), "train", 1)
    c = approved(store, jpeg(again, (0, 0, 255)), "val", 2)
    out = tmp_path / "exported"
    rep = export_yolo(cfg, store, out, with_images=True)
    assert rep.images == 3
    names = sorted(p.stem for p in (out / "images").iterdir())
    assert len(names) == 3 and names == sorted(p.stem for p in (out / "labels").iterdir())
    colours = {p.stem: Image.open(p).convert("RGB").getpixel((8, 8)) for p in (out / "images").iterdir()}
    assert sorted(max(range(3), key=lambda k: v[k]) for v in colours.values()) == [0, 1, 2]     # 빨강·초록·파랑 하나씩
    train = (out / "train.txt").read_text(encoding="utf-8").split()
    val = (out / "val.txt").read_text(encoding="utf-8").split()
    assert len(train) == 2 and len(val) == 1 and not set(train) & set(val)
    assert {a, b, c}


def test_export_with_images_leaves_out_files_outside_the_picture_folders(cfg, store, tmp_path):
    """이미지를 함께 내보낼 때 그림 폴더(Config.image_roots) 밖의 path 는 복사하지 않고 빼고 알린다 (2026-11-29, Gemini 리뷰 #3-2 —
    내보내기는 밖으로 나가는 길이라 받은 DB 가 가리키는 아무 파일이나 실어 보내지 않는다). 설정 data.image_roots 에 적으면 나간다."""
    inside = approved(store, jpeg(cfg.unlabeled / "a.jpg", (255, 0, 0)), "train", 0)
    secret = approved(store, jpeg(tmp_path / "secret" / "s.jpg", (0, 255, 0)), "train", 0)
    rep = export_yolo(cfg, store, tmp_path / "out", with_images=True)
    assert rep.images == 1 and rep.outside == [str(tmp_path / "secret" / "s.jpg")]
    assert sorted(p.stem for p in (tmp_path / "out" / "images").iterdir()) == ["a"]
    assert "data.image_roots" in rep.summary()
    cfg.raw["data"]["image_roots"] = [*cfg.raw["data"]["image_roots"], str(tmp_path / "secret")]
    rep = export_yolo(cfg, store, tmp_path / "out", with_images=True)
    assert rep.images == 2 and rep.outside == []
    assert {inside, secret}


def test_a_masked_test_image_without_its_original_is_left_out_of_a_label_only_export(cfg, store, tmp_path):
    """라벨만 내보낼 때 원본이 없는 test 이미지에 가릴 영역이 있으면 채점에서 뺄 자리 그림(ignore/)을 못 쓴다 — 그 라벨만 나가면 그
    자리의 예측이 전부 헛 박스로 세지니 라벨도 쓰지 않고 '원본 없음' 으로 알린다(2026-11-29, Gemini 리뷰)."""
    path = cfg.unlabeled / "t.jpg"
    i = approved(store, jpeg(path, (1, 2, 3)), "test", 0)
    store.set_masks(i, [(0.0, 0.0, 0.5, 0.5)])
    path.unlink()
    rep = export_yolo(cfg, store, tmp_path / "out", with_images=False)
    assert rep.images == 0 and rep.missing == [str(path)]
    assert not list((tmp_path / "out" / "labels").glob("*.txt"))


def test_a_differently_cased_project_folder_is_still_caught_where_normcase_keeps_the_case(cfg, store, tmp_path, monkeypatch):
    """macOS 흉내 (2026-11-30, CI 의 macOS 에서 eval_refiner 가 같은 까닭으로 실패해 찾음) — 디스크는 대소문자를 안 가리는데
    `os.path.normcase` 도 `Path.resolve` 도 적은 글자를 그대로 두는 OS 에서, `LABELED` 로 적은 내보내기 폴더가 정리 폴더 `labeled` 와
    같은 곳인 것을 글자로는 못 본다. `config.inside` 가 있는 폴더끼리 `samefile` 로 한 번 더 본다. 대소문자를 가리는 디스크(Linux)에서는
    정말 다른 폴더라 겹치지 않는다."""
    import os
    import pathlib

    from autolabel.config import inside
    from autolabel.export import project_overlap

    (cfg.labeled / "images").mkdir(parents=True)
    shouted = cfg.labeled.parent / "LABELED"
    case_blind = shouted.exists()                       # 대소문자를 안 가리는 디스크(Windows·macOS 기본)
    monkeypatch.setattr(os.path, "normcase", lambda s: s)
    monkeypatch.setattr(pathlib.Path, "resolve", lambda self, strict=False: type(self)(os.path.abspath(self)))
    assert inside(shouted / "images" / "a.jpg", [cfg.labeled]) is case_blind
    assert (project_overlap(shouted, cfg) is not None) is case_blind
    assert inside(tmp_path / "elsewhere" / "a.jpg", [cfg.labeled]) is False


def test_a_second_export_into_the_same_folder_waits_its_turn_instead_of_wiping_the_first(cfg, store, tmp_path, monkeypatch):
    """2026-12-18 2차 리뷰 P1-02 — 검수 서버와 CLI(또는 서버 둘)가 같은 폴더로 동시에 내보냈다. 작업 폴더 이름이 고정이라 둘째가 첫째의
    `.export_building` 을 '죽은 내보내기가 남긴 것' 으로 지웠고, 그림·라벨이 0개인데 표식은 `finished: true` 였다. 이제 둘째는 그 폴더의
    잠금(`.export.lock`)에 걸려 아무것도 안 하고 멈추고, 첫째는 끝까지 간다. 경합은 첫째가 쓰는 도중에 둘째를 불러 만든다."""
    from autolabel import export as export_mod
    from autolabel.folder_lock import FolderBusy

    for k, colour in enumerate([(200, 0, 0), (0, 200, 0)]):
        approved(store, jpeg(cfg.unlabeled / f"p{k}.jpg", colour), "train", 0)
    out = tmp_path / "out"
    real = export_mod._write_export
    second: list = []

    def write_then_race(*args, **kw):
        real(*args, **kw)                                   # 첫째가 작업 폴더에 다 썼다 — 바꿔 끼우기 직전
        with pytest.raises(FolderBusy, match="다른 내보내기가 도는 중"):
            export_yolo(cfg, store, out, with_images=False)
        second.append(True)

    monkeypatch.setattr(export_mod, "_write_export", write_then_race)
    rep = export_yolo(cfg, store, out, with_images=True)

    assert second == [True] and rep.images == 2
    assert len(list((out / "images").iterdir())) == 2 and len(list((out / "labels").glob("p*.txt"))) == 2
    assert (out / "data.yaml").exists() and not (out / ".export_building").exists()


@pytest.mark.parametrize("code, busy", [("EACCES", True), ("EAGAIN", True), ("ENOLCK", False), ("EINVAL", False)])
def test_only_a_held_lock_reads_as_busy(tmp_path, monkeypatch, code, busy):
    """잠금이 다른 쪽에 쥐어져 실패한 것(EACCES·EAGAIN 등)만 FolderBusy — 잠금을 지원하지 않는 디스크(ENOLCK·EINVAL)는 그 까닭을 담은
    OSError 다(4차 리뷰: 전에는 모든 OSError 를 '다른 프로그램이 쓰는 중' 으로 바꿔, 기다려도 안 풀리는데 까닭을 잃었다). OS 의 잠금
    함수는 대역이다(세 OS 에서 같은 길로)."""
    import errno
    import types

    from autolabel.folder_lock import FolderBusy, hold

    def refuse(*_a):
        raise OSError(getattr(errno, code), code)

    fake = types.SimpleNamespace(LK_NBLCK=2, LK_UNLCK=0, locking=refuse, LOCK_EX=2, LOCK_NB=4, LOCK_UN=8, flock=refuse)
    monkeypatch.setitem(sys.modules, "msvcrt" if sys.platform == "win32" else "fcntl", fake)
    lock = tmp_path / ".x.lock"
    if busy:
        with pytest.raises(FolderBusy, match="쓰는 중"):
            with hold(lock, "다른 작업이 쓰는 중"):
                pass
    else:
        with pytest.raises(OSError, match="잠그지 못했습니다") as caught:
            with hold(lock, "다른 작업이 쓰는 중"):
                pass
        assert not isinstance(caught.value, FolderBusy) and caught.value.errno == getattr(errno, code)


def test_a_folder_that_is_not_an_export_gets_no_lock_file(cfg, store, tmp_path):
    """남의 폴더(표식 없이 파일이 있음)는 잠금 파일을 만들기 전에 거절한다 — 거절한 폴더에 우리 파일을 남기지 않는다."""
    out = tmp_path / "photos"
    out.mkdir()
    (out / "mine.txt").write_text("x", encoding="utf-8")
    with pytest.raises(RuntimeError, match="이미 다른 파일이 있습니다"):
        export_yolo(cfg, store, out)
    assert sorted(p.name for p in out.iterdir()) == ["mine.txt"]


def test_an_image_export_whose_originals_are_all_gone_keeps_the_last_one(cfg, store, tmp_path):
    """2026-12-18 2차 리뷰 P2-06 — 원본 폴더(외장 드라이브)가 빠진 채 그림까지 다시 내보내면 모든 장이 '원본 없음' 으로 빠지고, 빈 결과가
    지난번 내보내기를 바꿔 끼운 뒤 `finished: true` 로 남았다. 이제 한 장도 못 썼으면 바꿔 끼우지 않고 멈춘다(지난번 것과 표식 그대로)."""
    import json

    path = jpeg(cfg.unlabeled / "only.jpg", (10, 20, 30))
    approved(store, path, "train", 0)
    out = tmp_path / "out"
    export_yolo(cfg, store, out, with_images=True)
    before = (out / "export_info.json").read_text(encoding="utf-8")
    path.unlink()

    with pytest.raises(RuntimeError, match="원본을 하나도 쓰지 못했습니다"):
        export_yolo(cfg, store, out, with_images=True)

    assert (out / "export_info.json").read_text(encoding="utf-8") == before
    assert json.loads(before)["images"] == 1
    assert len(list((out / "images").iterdir())) == 1 and len(list((out / "labels").glob("only*.txt"))) == 1
    assert not (out / ".export_building").exists()


# ------------------------------------------------- 바꿔 끼우는 도중 프로세스가 죽은 내보내기 (2026-12-20 4차 전체 리뷰 P2-08)
# 강제 종료·정전을 흉내 낸다: k 번째 파일 일(옮기기·바꾸기·지우기·폴더 만들기)에서 '죽고', 그 뒤로는 그런 일이 하나도 되지 않는다
# (except 의 되돌리기도). k 는 이번 내보내기의 모든 자리를 돈다. 그다음 내보내기가 실패해도(새 결과를 못 만듦) 폴더는 지난번 것이든 이번 것이든 **한 벌**이어야 하고
# 표식의 박스 수가 실제 라벨과 같아야 한다. 전에는 다음 내보내기가 .export_old 를 지워 지난번 라벨을 잃었고, 바꾼 뒤 표식 쓰기가
# 실패하면 표식이 지난번 수를 말했다.

class _Killed(BaseException):
    pass


def _kill_at(monkeypatch, k: int | None) -> dict:
    """k 번째 파일 일에서 죽는다(None 이면 세기만). 죽은 뒤로는 옮기기·지우기·만들기가 모두 _Killed."""
    import os
    import shutil

    seen = {"n": 0, "dead": False}
    real = {name: getattr(os, name) for name in ("rename", "replace", "unlink", "remove", "rmdir", "mkdir")}
    real_rmtree = shutil.rmtree

    def guard(name):
        def call(*a, **kw):
            if seen["dead"]:
                raise _Killed()
            seen["n"] += 1
            if k is not None and seen["n"] == k:
                seen["dead"] = True
                raise _Killed()
            return real[name](*a, **kw)
        return call

    for name in real:
        monkeypatch.setattr(os, name, guard(name))

    def rmtree(*a, **kw):
        if seen["dead"]:
            raise _Killed()
        seen["n"] += 1
        if k is not None and seen["n"] == k:
            seen["dead"] = True
            raise _Killed()
        return real_rmtree(*a, **kw)

    monkeypatch.setattr(shutil, "rmtree", rmtree)
    return seen


def _label_boxes(out: Path) -> int:
    return sum(len(p.read_text(encoding="utf-8").split("\n")) - 1 for p in (out / "labels").glob("*.txt"))


def test_an_export_killed_mid_swap_leaves_one_whole_result(cfg, store, tmp_path, monkeypatch):
    import json
    import shutil

    from autolabel import export

    a = approved(store, jpeg(cfg.unlabeled / "a.jpg", (10, 20, 30)), "train", 0)
    approved(store, jpeg(cfg.unlabeled / "b.jpg", (40, 50, 60)), "val", 1)
    out, snap = tmp_path / "out", tmp_path / "snap"
    export_yolo(cfg, store, out)                                            # 지난번 것 — 박스 2개
    shutil.copytree(out, snap)
    store.set_boxes(a, [box(cls=0), box(cls=2, cx=0.2)])                     # 이번 것 — 박스 3개

    with monkeypatch.context() as m:                                        # 이번 내보내기의 파일 일 수
        count = _kill_at(m, None)
        export_yolo(cfg, store, out)
    total = count["n"]
    assert total >= 10

    real_write = export._write_export
    outcomes = set()
    for k in range(1, total + 1):
        shutil.rmtree(out)
        shutil.copytree(snap, out)
        with monkeypatch.context() as m:
            _kill_at(m, k)
            with pytest.raises(_Killed):
                export_yolo(cfg, store, out)
        with monkeypatch.context() as m:                                    # 다음 내보내기 — 새 결과를 못 만들고 실패한다
            def broken(*a, **kw):
                raise RuntimeError("깨진 그림")
            m.setattr(export, "_write_export", broken)
            with pytest.raises(RuntimeError, match="깨진 그림"):
                export_yolo(cfg, store, out)
        info = json.loads((out / "export_info.json").read_text(encoding="utf-8"))
        assert (out / "labels").is_dir(), k
        assert info["boxes"] == _label_boxes(out), (k, info["boxes"], _label_boxes(out))
        assert not (out / ".export_old").exists() and not (out / ".export_swap.json").exists(), k
        outcomes.add(info["boxes"])
    assert export._write_export is real_write
    assert outcomes == {2, 3}                       # 바꾸기 전에 죽으면 지난번 것, 표식을 놓은 뒤에 죽으면 이번 것
    export_yolo(cfg, store, out)                    # 그 뒤 평소 내보내기는 그대로 된다
    assert json.loads((out / "export_info.json").read_text(encoding="utf-8"))["boxes"] == _label_boxes(out) == 3


# ------------------------------------------------- 실패한 바꾸기를 되돌리다 죽은 내보내기 (2026-12-21 Gemini 묶음 21 P1)
# k 번째 파일 일이 한 번 **실패하고**(OSError — 다른 프로그램이 연 폴더) 되돌리기가 돌다가 그 뒤 j 번째 파일 일에서 **죽는다**. 전에는
# 되돌리는 동안 기록이 B(지난번 것은 모두 _OLD 에 있다)로 남아, 제자리로 되돌려 둔 지난번 것을 다음 내보내기의 _recover 가 '끼우다 만
# 새것' 으로 보고 지웠다 — 지난번 라벨을 잃었다. 이제 새것을 다 뺀 뒤 지난번 것을 되돌리기 전에 A 로 적는다.

def _fail_then_kill(monkeypatch, k: int, j: int | None, watch: Path | None = None) -> dict:
    """k 번째 파일 일은 OSError 로 한 번 실패하고, 그 뒤 j 번째 일에서 죽는다(None 이면 죽지 않고 그 뒤 일을 센다). watch 를 주면 그
    폴더가 있을 때 한 일의 번호를 `inside` 에, 실패 뒤 그 폴더가 있을 때 한 마지막 일의 번호(실패 뒤로 센)를 `rollback` 에 적는다
    (바꾸기 — `.export_old` 가 있는 동안 — 의 일만 실패시키고, 되돌리기 — `.export_old` 를 지우기까지 — 안에서만 죽여 보려고)."""
    import os
    import shutil

    seen = {"n": 0, "after": 0, "failed": False, "dead": False, "inside": [], "rollback": 0}
    real = {name: getattr(os, name) for name in ("rename", "replace", "unlink", "remove", "rmdir", "mkdir")}
    real_rmtree = shutil.rmtree

    def step(fn, *a, _quiet=False, **kw):
        if seen["dead"]:
            raise _Killed()
        seen["n"] += 1
        here = watch is not None and watch.is_dir()
        if here:
            seen["inside"].append(seen["n"])
        if seen["failed"]:
            seen["after"] += 1
            if here:
                seen["rollback"] = seen["after"]
            if j is not None and seen["after"] == j:
                seen["dead"] = True
                raise _Killed()
        elif seen["n"] == k:
            seen["failed"] = True
            if _quiet:                          # rmtree(ignore_errors=True) — 진짜처럼 실패를 삼킨다(지우지 못한 채)
                return None
            raise PermissionError(13, "다른 프로그램이 연 폴더")
        return fn(*a, **kw)

    for name, fn in real.items():
        monkeypatch.setattr(os, name, lambda *a, _fn=fn, **kw: step(_fn, *a, **kw))
    monkeypatch.setattr(shutil, "rmtree", lambda *a, **kw: step(real_rmtree, *a, _quiet=bool(kw.get("ignore_errors")), **kw))
    return seen


def _swap_folder(root: Path) -> tuple[Path, dict, dict]:
    """지난번 내보내기(표식 old)와 다 만든 작업 폴더(새것 — 지난번에 없던 이름 train.txt 도)."""
    import json

    from autolabel import export

    out = root / "out"
    old = {"labels": "old labels", "classes.txt": "old classes", "data.yaml": "old yaml"}
    new = {"labels": "new labels", "classes.txt": "new classes", "data.yaml": "new yaml", "train.txt": "new train"}
    for base, entries in ((out, old), (out / export._WORK, new)):
        base.mkdir(parents=True)
        for name, text in entries.items():
            if name == "labels":
                (base / name).mkdir()
                (base / name / "x.txt").write_text(text, encoding="utf-8")
            else:
                (base / name).write_text(text, encoding="utf-8")
    (out / export.MARKER).write_text(json.dumps({"v": "old"}), encoding="utf-8")
    return out, old, new


def _swap_state(out: Path) -> tuple[str, dict]:
    import json

    from autolabel import export

    marker = json.loads((out / export.MARKER).read_text(encoding="utf-8"))["v"]
    have = {}
    for name in export._ENTRIES:
        p = out / name
        if p.is_dir():
            have[name] = (p / "x.txt").read_text(encoding="utf-8")
        elif p.exists():
            have[name] = p.read_text(encoding="utf-8")
    return marker, have


def test_a_failed_swap_killed_while_putting_the_last_one_back_keeps_it(tmp_path, monkeypatch):
    from autolabel import export

    out, old, new = _swap_folder(tmp_path / "count")
    with monkeypatch.context() as m:                                        # 바꾸기의 파일 일 수
        count = _fail_then_kill(m, 0, None)
        export._swap_in(out, {"v": "new"})
    assert _swap_state(out) == ("new", new)
    total = count["n"]
    assert total >= 10

    runs = 0
    for k in range(1, total + 1):
        out, *_ = _swap_folder(tmp_path / f"k{k}")
        with monkeypatch.context() as m:                                    # 실패 뒤 되돌리기(.export_old 를 지우기까지)의 파일 일 수
            seen = _fail_then_kill(m, k, None, watch=out / export._OLD)
            try:
                export._swap_in(out, {"v": "new"})
            except OSError:
                refused = True
            else:
                refused = False                                             # 표식을 놓은 뒤의 치우기가 실패했다 — 바꾸기는 끝났다
        if not refused:
            assert _swap_state(out) == ("new", new), k
            continue
        assert _swap_state(out) == ("old", old), k                           # 다 되돌렸다
        for j in range(1, seen["rollback"] + 1):
            out, *_ = _swap_folder(tmp_path / f"k{k}j{j}")
            with monkeypatch.context() as m:
                _fail_then_kill(m, k, j)
                with pytest.raises(_Killed):
                    export._swap_in(out, {"v": "new"})
            export._recover(out)                                            # 다음 내보내기가 잠금 안에서 먼저 하는 일
            marker, have = _swap_state(out)
            assert (marker, have) == ("old", old), (k, j, marker, have)     # 전에는 되돌려 둔 지난번 이름을 지웠다
            assert not (out / export._SWAP).exists(), (k, j)
            runs += 1
    assert runs >= 10


def test_a_recovery_that_dies_halfway_is_finished_by_the_next_one(tmp_path, monkeypatch):
    """2026-12-24 전체 리뷰 — 바꾸다 죽은 내보내기를 되살리다(`_recover`) 또 멈추면(다른 프로그램이 연 폴더·강제 종료) 기록이 B 로 남아, 그다음
    내보내기가 되돌려 둔 지난번 것을 '끼우다 만 새것' 으로 보고 지웠다(위의 `_swap_in` 되돌리기와 같은 실수). 바꾸기를 k 번째, 되살리기를
    j 번째 파일 일에서 죽이는 모든 짝에서, 그다음 되살리기가 끊기지 않은 되살리기와 같은 한 벌로 돌려놓는지 본다."""
    from autolabel import export

    def killed(name: str, k: int) -> Path:
        out, *_ = _swap_folder(tmp_path / name)
        with monkeypatch.context() as m:
            _kill_at(m, k)
            with pytest.raises(_Killed):
                export._swap_in(out, {"v": "new"})
        return out

    out, old, new = _swap_folder(tmp_path / "count")
    with monkeypatch.context() as m:
        count = _kill_at(m, None)
        export._swap_in(out, {"v": "new"})
    assert count["n"] >= 10

    outcomes, tried = set(), 0
    for k in range(1, count["n"] + 1):
        out = killed(f"k{k}", k)
        with monkeypatch.context() as m:                                    # 끊기지 않은 되살리기 — 결과와 파일 일 수
            steps = _kill_at(m, None)
            export._recover(out)
        whole = _swap_state(out)
        assert whole in (("old", old), ("new", new)), (k, whole)
        outcomes.add(whole[0])
        for j in range(1, steps["n"] + 1):
            out = killed(f"k{k}j{j}", k)
            with monkeypatch.context() as m:
                _kill_at(m, j)
                with pytest.raises(_Killed):
                    export._recover(out)
            export._recover(out)
            assert _swap_state(out) == whole, (k, j)                        # 전에는 되돌려 둔 이름이 사라졌다
            assert not (out / export._SWAP).exists(), (k, j)
            tried += 1
    assert outcomes == {"old", "new"} and tried >= 20


def test_ctrl_c_right_after_the_new_marker_is_placed_keeps_the_new_export(cfg, store, tmp_path, monkeypatch):
    """새 표식을 놓은(os.replace) 바로 뒤의 Ctrl+C — 바꾸기는 끝났다. 전에는 except 가 되돌리기를 돌려 지난번 라벨을 제자리로 돌리고
    기록을 지워, 표식(이번 박스 수)과 라벨(지난번)이 어긋난 채 남았다(2026-12-21 Gemini 묶음 21 P3). 이제 표식이 이 바꾸기의 것이면
    되돌리지 않는다."""
    import json
    import os

    from autolabel import export

    a = approved(store, jpeg(cfg.unlabeled / "a.jpg", (10, 20, 30)), "train", 0)
    out = tmp_path / "out"
    export_yolo(cfg, store, out)                                            # 지난번 것 — 박스 1개
    store.set_boxes(a, [box(cls=0), box(cls=2, cx=0.2)])                     # 이번 것 — 박스 2개
    real = os.replace

    def interrupted(src, dst, *a, **kw):
        real(src, dst, *a, **kw)
        if Path(dst).name == export.MARKER and Path(src).parent.name == export._WORK and Path(dst).parent == out:
            raise KeyboardInterrupt

    with monkeypatch.context() as m:
        m.setattr(os, "replace", interrupted)
        with pytest.raises(KeyboardInterrupt):
            export_yolo(cfg, store, out)
    info = json.loads((out / "export_info.json").read_text(encoding="utf-8"))
    assert info["boxes"] == _label_boxes(out) == 2, (info["boxes"], _label_boxes(out))   # 전에는 표식 2 · 라벨 1
    export_yolo(cfg, store, out)                                            # 다음 내보내기가 남은 기록·_OLD 를 치운다
    assert not (out / ".export_old").exists() and not (out / ".export_swap.json").exists()
    assert json.loads((out / "export_info.json").read_text(encoding="utf-8"))["boxes"] == _label_boxes(out) == 2
