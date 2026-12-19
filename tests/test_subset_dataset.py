"""tools/build_subset_dataset.py — 조건에 맞는 이미지만 골라 실험용 학습 세트를 만든다.

고르는 기준이 틀리면 에러 없이 다른 데이터로 학습하게 된다. 원본 DB 를 건드리지 않는 것도 여기서 본다.
"""

from __future__ import annotations

import hashlib
import json
import os
import stat
import sys
import tarfile
from pathlib import Path

import pytest
import yaml
from PIL import Image

from autolabel.masks import GRAY
from autolabel.store import Store
from helpers import CLASSES, ROOT, box

sys.path.insert(0, str(ROOT / "tools"))
import build_subset_dataset as bsd  # noqa: E402

RED = (200, 10, 10)
CAR, PERSON, RESPONDER = CLASSES.index("car"), CLASSES.index("person"), CLASSES.index("responder")


@pytest.fixture
def source(tmp_path):
    """작은 원본 프로젝트 — DB 와 진짜 그림 파일. {이름: id} 와 DB 경로를 돌려준다."""
    root = tmp_path / "source"
    (root / "img").mkdir(parents=True)
    store = Store(root / "labeling.db")
    store.set_classes(CLASSES)
    ids: dict[str, int] = {}

    def add(name, *, domain="cctv", status="approved", split="train", boxes=(), grp="g1"):
        path = root / "img" / f"{name}.jpg"
        Image.new("RGB", (64, 48), RED).save(path, quality=95)
        store.ingest_batch([{"path": str(path), "source": "seed", "width": 64, "height": 48, "status": status,
                             "boxes": list(boxes)}])
        with store.connect() as con:
            i = int(con.execute("SELECT id FROM images WHERE path=?", (str(path),)).fetchone()[0])
        store.set_domain([i], domain)
        if split:
            store.set_splits([(i, split)])
        if grp:
            store.set_groups([(i, grp)])
        ids[name] = i
        return i

    # a: 위 절반을 가린다 — 그 안의 박스는 학습 라벨에서 빠지고 아래 박스는 남는다
    a = add("a", boxes=[box(cls=CAR, cx=0.5, cy=0.25, w=0.25, h=0.25), box(cls=PERSON, cx=0.5, cy=0.75, w=0.25, h=0.25)])
    store.set_masks(a, [(0.0, 0.0, 1.0, 0.5)])
    add("b", split="val", boxes=[box(cls=PERSON)], grp="g2")
    c = add("c", split="test", boxes=[box(cls=CAR, cx=0.5, cy=0.25, w=0.25, h=0.25)], grp="g3")
    store.set_masks(c, [(0.0, 0.0, 1.0, 0.5)])             # test 는 칠하지도, 박스를 빼지도 않는다
    add("has_responder", boxes=[box(cls=CAR), box(cls=RESPONDER, cx=0.25)], grp="g4")
    add("not_cctv", domain="noncctv", boxes=[box(cls=CAR)], grp="g5")
    add("pending", status="pending", boxes=[box(cls=CAR)], grp="g6")
    plaza = add("plaza", boxes=[box(cls=PERSON)], grp="g7")
    store.set_image_tag([plaza], store.create_tag("plaza"), True)
    return {"db": root / "labeling.db", "root": root, "ids": ids, "store": store}


def digest(path: Path) -> str:
    return hashlib.sha1(path.read_bytes()).hexdigest()


def stems(folder: Path) -> set[str]:
    """세트 안의 이름에서 경로 해시 꼬리표를 뗀 것."""
    return {p.stem.rsplit("__", 1)[0] for p in folder.iterdir()} if folder.exists() else set()


def labels(folder: Path, name: str) -> list[list[str]]:
    (path,) = [p for p in folder.iterdir() if p.stem.rsplit("__", 1)[0] == name]
    return [line.split() for line in path.read_text(encoding="utf-8").splitlines()]


def test_builds_only_what_matches_and_keeps_the_source_untouched(source, tmp_path):
    before = {p: digest(p) for p in [source["db"], *sorted((source["root"] / "img").iterdir())]}
    out = tmp_path / "exp"
    info = bsd.build(source["db"], out)
    ds = out / "dataset"

    assert (info["train"], info["val"], info["test"]) == (2, 1, 1)
    assert stems(ds / "images" / "train") == {"a", "plaza"}
    assert stems(ds / "images" / "val") == {"b"} and stems(ds / "images" / "test") == {"c"}
    spec = yaml.safe_load((ds / "data.yaml").read_text(encoding="utf-8"))
    assert list(spec["names"].values()) == CLASSES[:8]             # responder·cone 은 목록에서도 빠진다
    assert Path(spec["path"]) == ds and spec["test"] == "images/test"

    # 가릴 영역: train 은 칠하고 반 이상 가려진 박스를 뺀다, test 는 칠하지 않고(실제 화면) 박스만 뺀다 — 그 자리는 ignore/
    assert [row[0] for row in labels(ds / "labels" / "train", "a")] == [str(PERSON)]
    assert (info["masked"], info["mask_dropped"], info["masked_test"]) == (1, 2, 1)
    (painted,) = [p for p in (ds / "images" / "train").iterdir() if p.stem.startswith("a__")]
    with Image.open(painted) as im:
        assert all(abs(v - GRAY) <= 6 for v in im.getpixel((32, 6))) and im.getpixel((32, 40))[0] > 150
    (kept,) = (ds / "images" / "test").iterdir()
    assert kept.read_bytes() == (source["root"] / "img" / "c.jpg").read_bytes()
    assert labels(ds / "labels" / "test", "c") == []                     # 2026-11-24 — 전에는 박스 그대로였다
    assert (ds / "ignore" / "test" / f"{kept.stem}.png").is_file()

    # 사본에는 고른 이미지만, 원본은 바이트까지 그대로
    copy = Store(out / "labeling.db")
    assert copy.counts()["total"] == 4 and copy.get_classes() == CLASSES[:8]
    assert {p: digest(p) for p in before} == before
    assert (out / "subset_info.json").exists() and not (out / "dataset.tar").exists()


def test_filters(source):
    con = bsd.open_readonly(source["db"])
    ids = source["ids"]
    pick = lambda **kw: set(bsd.select_ids(con, **kw))
    try:
        assert pick() == {ids[n] for n in ("a", "b", "c", "has_responder", "plaza")}             # 승인 + cctv
        assert pick(drop_cls=[8, 9]) == {ids[n] for n in ("a", "b", "c", "plaza")}
        assert pick(domain="any") == pick() | {ids["not_cctv"]}
        assert pick(domain="noncctv") == {ids["not_cctv"]}
        assert pick(tags=["plaza"]) == {ids["plaza"]}
        assert pick(not_tags=["plaza", "no-such-tag"]) == pick() - {ids["plaza"]}
        assert ids["pending"] not in pick(domain="any")
    finally:
        con.close()


def test_tag_filter_reaches_the_dataset(source, tmp_path):
    info = bsd.build(source["db"], tmp_path / "exp", not_tags=["plaza"])
    assert info["train"] == 1 and stems(tmp_path / "exp" / "dataset" / "images" / "train") == {"a"}


def test_criteria_given_as_one_shot_iterators_are_read_once(source, tmp_path):
    """고르는 기준을 한 번만 도는 반복자로 줘도 쓰기 전 확인과 세트가 같은 기준을 본다(2026-12-05 0937f1a 독립 검증 F1 의 리뷰 R2 — 확인이
    반복자를 다 써 버려, 세트가 아무 클래스도 빼지 않고 responder 가 든 장까지 넣었다. 그 전에도 subset_info 의 기준 칸은 빈 목록이었다)."""
    info = bsd.build(source["db"], tmp_path / "exp", drop_classes=iter(["responder", "cone"]), not_tags=iter(["plaza"]))
    assert info["classes"] == CLASSES[:8] and (info["train"], info["val"], info["test"]) == (1, 1, 1)
    assert stems(tmp_path / "exp" / "dataset" / "images" / "train") == {"a"}
    assert (info["criteria"]["drop_classes"], info["criteria"]["not_tags"]) == (["responder", "cone"], ["plaza"])
    info = bsd.build(source["db"], tmp_path / "exp_tag", tags=iter(["plaza"]), force_split="test")
    assert info["test"] == 1 and info["criteria"]["tags"] == ["plaza"]


def test_dropped_classes_must_be_the_last_ones():
    assert bsd.split_classes(CLASSES, ["cone", "responder"]) == (CLASSES[:8], [8, 9])
    assert bsd.split_classes(CLASSES, []) == (CLASSES, [])
    with pytest.raises(ValueError):
        bsd.split_classes(CLASSES, ["responder"])           # cone 이 뒤에 남는다 — 번호가 밀린다
    with pytest.raises(ValueError):
        bsd.split_classes(CLASSES, ["forklift"])


def test_a_source_db_holding_an_old_same_name_pair_still_builds(source, tmp_path):
    """예전 판·앱 밖이 남긴 대소문자만 다른 두 클래스('car'·'Car' — 글자가 달라 UNIQUE 에 안 걸린다)가 든 원본도 세트를 만든다. 사본의
    클래스 목록을 통째로 다시 쓰는 store.set_classes(…, drop_extra=True) 가 그 두 줄을 같은 번호에 그대로 옮겨 적는 것이라 막지 않는다 —
    2026-12-05 0937f1a 독립 재검증 cc-2 의 첫 고침은 drop_extra 에 견줄 DB 줄을 주지 않아 그런 원본이면 '두 번 있습니다' 로 멈췄다(그
    고침의 리뷰 R1). 지금 판은 그 두 이름을 하나로 합치지 않는다 — 그런 DB 를 고치는 것은 SAME_NAME_FIX."""
    import sqlite3

    with sqlite3.connect(source["db"]) as con:
        con.execute("INSERT INTO classes(idx, name) VALUES (?, 'Car')", (len(CLASSES),))
    con.close()
    out = tmp_path / "exp"
    info = bsd.build(source["db"], out, drop_classes=[])
    assert info["classes"] == [*CLASSES, "Car"]
    assert Store(out / "labeling.db").get_classes() == [*CLASSES, "Car"]
    spec = yaml.safe_load((out / "dataset" / "data.yaml").read_text(encoding="utf-8"))
    assert list(spec["names"].values()) == [*CLASSES, "Car"]
    out2 = tmp_path / "exp2"                                    # 뒤의 'Car' 를 빼는 세트 — 남는 목록에 겹침이 없다
    assert bsd.build(source["db"], out2, drop_classes=["Car"])["classes"] == CLASSES


def test_unassigned_images_stop_the_build(source, tmp_path):
    """여기서 새로 나누면 원본에서 잰 점수와 견줄 수 없다."""
    with source["store"].connect() as con:
        con.execute("UPDATE images SET split=NULL WHERE id=?", (source["ids"]["b"],))
    with pytest.raises(RuntimeError, match="분할"):
        bsd.build(source["db"], tmp_path / "exp")


def test_test_only_set_for_unseen_data(source, tmp_path):
    with source["store"].connect() as con:
        con.execute("UPDATE images SET split=NULL, grp=NULL")           # 아직 나눈 적 없는 새 데이터
    out = tmp_path / "exp"
    info = bsd.build(source["db"], out, force_split="test", tar=True)
    ds = out / "dataset"
    assert (info["train"], info["val"], info["test"]) == (0, 0, 4)
    assert stems(ds / "images" / "test") == {"a", "b", "c", "plaza"}
    # 가릴 영역은 채점에서 뺄 자리 — 그림은 원본 그대로, 반 이상 가려진 박스는 빼고 그 자리를 ignore/ 그림으로(2026-11-24.
    # 전에는 박스까지 그대로라 그 자리의 물체를 찾은 예측이 전부 헛 박스로 세어졌다)
    assert [row[0] for row in labels(ds / "labels" / "test", "a")] == [str(PERSON)]
    (raw,) = [p for p in (ds / "images" / "test").iterdir() if p.stem.startswith("a__")]
    assert raw.read_bytes() == (source["root"] / "img" / "a.jpg").read_bytes()
    assert {p.stem for p in (ds / "ignore" / "test").iterdir()} == {raw.stem} | {
        p.stem for p in (ds / "images" / "test").iterdir() if p.stem.startswith("c__")}
    assert (info["masked"], info["mask_dropped"]) == (2, 2)
    spec = yaml.safe_load((ds / "data.yaml").read_text(encoding="utf-8"))
    assert spec["train"] == spec["val"] == spec["test"] == "images/test"
    assert (out / "dataset.tar").stat().st_size == info["tar_bytes"] > 0
    with tarfile.open(out / "dataset.tar") as tf:                     # pod 로 보내는 묶음에도 그 자리 그림이 들어간다
        assert any(n.startswith("dataset/ignore/test/a__") for n in tf.getnames())


def test_test_only_set_can_paint_masks(source, tmp_path, monkeypatch):
    """가릴 영역이 '라벨하지 않기로 한 물체' 를 덮은 데이터는, 칠하지 않으면 그 물체를 찾은 예측이 헛 박스로 세어진다."""
    out = tmp_path / "exp"
    info = bsd.build(source["db"], out, force_split="test", paint_masks=True)
    ds = out / "dataset"
    assert (info["test"], info["masked"], info["mask_dropped"]) == (4, 2, 2)
    assert [row[0] for row in labels(ds / "labels" / "test", "a")] == [str(PERSON)]
    assert labels(ds / "labels" / "test", "c") == []
    (painted,) = [p for p in (ds / "images" / "test").iterdir() if p.stem.startswith("a__")]
    with Image.open(painted) as im:
        assert all(abs(v - GRAY) <= 6 for v in im.getpixel((32, 6))) and im.getpixel((32, 40))[0] > 150
    assert digest(source["root"] / "img" / "a.jpg") != digest(painted)             # 원본이 아니라 칠한 사본이다
    with monkeypatch.context() as m:        # 인자가 틀린 것은 사본을 뜨기 전에 본다(0937f1a 독립 검증 F1 — 전에는 사본을 뜨고 클래스
        m.setattr(bsd, "Store", no_copy)    # 목록까지 바꾼 뒤에 멈춰 exp2/labeling.db 가 남았다)
        with pytest.raises(ValueError):
            bsd.build(source["db"], tmp_path / "exp2", paint_masks=True)           # 평소 세트는 train·val 만 칠한다
    assert not (tmp_path / "exp2").exists()


def no_copy(*a, **k):
    """`bsd.Store` 자리에 갈아 끼우는 대역 — 도구가 사본 DB 를 Store 로 열면 실패한다('사본을 뜨기 전에 멈췄다' 를 본다)."""
    pytest.fail("사본을 떠 Store 로 열었다 — 그 전에 멈춰야 한다")


@pytest.mark.parametrize("force", [False, True])
def test_a_damaged_source_stops_before_the_out_folder_and_builds_once_repaired(source, tmp_path, monkeypatch, capsys, force):
    """원본 DB 에 앱 밖에서 쓴 꼴의 줄(무결성 트리거를 지우고 쓴 것 — integrity.py)이 있으면 보기도 `--apply` 도 `build()` 도
    사본을 뜨기 전에 멈춘다 — 무엇이 몇 개인지와 고치는 명령을 말하고, 없던 <out> 은 만들지도, 비어 있던 <out> 에 쓰지도 않는다.
    `labeler.py repair --apply` 로 고친 뒤 같은 <out> 으로 다시 만들어진다."""
    from helpers import as_old_db

    from autolabel.integrity import DamagedDB, repair
    ids = source["ids"]
    with source["store"].connect() as con:
        if force:
            con.execute("UPDATE images SET split=NULL, grp=NULL")           # 아직 나눈 적 없는 새 데이터 — 평가 전용 세트로
        as_old_db(con)
        con.execute("INSERT INTO boxes(image_id, cls, cx, cy, w, h, origin) VALUES (?, 2.5, 0.5, 0.5, 0.2, 0.2, 'human')",
                    (ids["b"],))
    split = "test" if force else None
    out = tmp_path / "runs" / "exp"
    monkeypatch.setattr(bsd, "Store", no_copy)
    for apply in ([], ["--apply"]):
        monkeypatch.setattr(sys, "argv", ["build_subset_dataset.py", "--source-db", str(source["db"]), "--out", str(out),
                                          *apply] + (["--force-split", "test"] if force else []))
        assert bsd.main() == 1
        said = capsys.readouterr().out
        assert "[중단]" in said and "클래스 번호가 정수가 아니거나 좌표가 유한한 숫자가 아닌 박스 1개" in said and "repair" in said, said
    with pytest.raises(DamagedDB, match=rf"이미지 id {ids['b']}"):
        bsd.build(source["db"], out, force_split=split)
    assert not (tmp_path / "runs").exists()
    out.mkdir(parents=True)                                                 # 비어 있던 <out> 도 빈 채로 둔다
    with pytest.raises(DamagedDB):
        bsd.build(source["db"], out, force_split=split)
    assert list(out.iterdir()) == []
    monkeypatch.setattr(bsd, "Store", Store)
    assert repair(source["db"], apply=True)["counts"] == {"odd_boxes": 1}
    assert bsd.build(source["db"], out, force_split=split)["test"] == (4 if force else 1)
    assert (out / "labeling.db").is_file() and (out / "dataset" / "data.yaml").is_file()


@pytest.mark.parametrize("force", [None, "test"])
def test_a_stop_after_the_copy_leaves_nothing_behind(source, tmp_path, monkeypatch, force):
    """사본을 뜬 뒤에 멈춰도(여기서는 세트를 쓰는 단계가 던진다) 이 호출이 만든 것만 지운다: 없던 <out> 은 그 위에 만든 폴더까지,
    비어 있던 <out> 은 빈 채로. 그래야 같은 <out> 으로 다시 돌릴 수 있다(전에는 <out>/labeling.db 가 남아 '이미 파일' 로 막혔다)."""
    if force:
        with source["store"].connect() as con:
            con.execute("UPDATE images SET split=NULL, grp=NULL")
    real_write, real_build = bsd.write_test_only, bsd.build_dataset

    def stop(*a, **k):
        (store,) = [x for x in a if isinstance(x, Store)]
        assert store.db_path.is_file() and store.db_path.parent != source["root"]   # 사본(<out>/labeling.db)을 뜬 뒤다
        raise RuntimeError("세트를 쓰다 멈춤")

    monkeypatch.setattr(bsd, "write_test_only", stop)
    monkeypatch.setattr(bsd, "build_dataset", stop)
    out = tmp_path / "new" / "deeper" / "exp"
    with pytest.raises(RuntimeError, match="세트를 쓰다 멈춤") as caught:
        bsd.build(source["db"], out, force_split=force)
    assert not (tmp_path / "new").exists()                              # 이 호출이 만든 위 폴더까지
    assert not getattr(caught.value, "__notes__", None)                 # 다 지웠으니 덧붙일 말이 없다
    empty = tmp_path / "empty"
    empty.mkdir()
    with pytest.raises(RuntimeError, match="세트를 쓰다 멈춤"):
        bsd.build(source["db"], empty, force_split=force)
    assert empty.is_dir() and list(empty.iterdir()) == []
    monkeypatch.setattr(bsd, "write_test_only", real_write)
    monkeypatch.setattr(bsd, "build_dataset", real_build)
    for again in (out, empty):                                          # 같은 자리로 다시 만든다
        assert bsd.build(source["db"], again, force_split=force)["test"] == (4 if force else 1)


@pytest.mark.parametrize("read_only", [False, True])
@pytest.mark.parametrize("stop", ["full disk", "ctrl-c"])
def test_a_stop_after_the_set_is_written_leaves_nothing_behind(source, tmp_path, monkeypatch, stop, read_only):
    """세트(dataset/)를 다 쓴 뒤에 멈춰도 — dataset.tar 를 쓰다 디스크가 차거나(OSError) Ctrl+C(KeyboardInterrupt) — 이 호출이 만든 것만
    지운다: 없던 <out> 은 그 위에 만든 폴더까지, 비어 있던 <out> 은 dataset/ 같은 하위 폴더까지 지우고 빈 채로. 원본 그림이 읽기 전용이면
    (Windows 는 세트에 넣는 shutil.copy2 가 사본에도 그 속성을 옮긴다) 그것도 풀고 지운다 — 경고 없이 같은 자리로 다시 만든다.
    2026-12-05 0937f1a 독립 검증 F1 의 리뷰 T2·R1 — 지금까지의 테스트는 세트를 쓰기 전의 멈춤(<out> 에 labeling.db 하나)만 봐서, 하위
    폴더를 남기는 지우기·Ctrl+C 를 놓치는 지우기가 통과했고, 읽기 전용 사본에서는 지우기가 멈춰 세트가 통째로 남았다(Windows)."""
    imgs = sorted((source["root"] / "img").iterdir())
    if read_only:
        for p in imgs:
            os.chmod(p, stat.S_IREAD)
    real_write = bsd.write_test_only

    def full_disk(*a, **k):
        raise OSError(28, "No space left on device")

    def written_then_interrupted(store, root, **kw):
        info = real_write(store, root, **kw)                            # 세트를 다 쓴 뒤에 Ctrl+C
        assert (root / "data.yaml").is_file() and info["test"] == 4
        raise KeyboardInterrupt

    empty = tmp_path / "empty"
    empty.mkdir()
    try:
        for out in (tmp_path / "new" / "exp", empty):
            with monkeypatch.context() as m:
                if stop == "full disk":
                    m.setattr(bsd.tarfile, "open", full_disk)
                else:
                    m.setattr(bsd, "write_test_only", written_then_interrupted)
                with pytest.raises(OSError if stop == "full disk" else KeyboardInterrupt) as caught:
                    bsd.build(source["db"], out, force_split="test", tar=True)
            assert not getattr(caught.value, "__notes__", None), caught.value.__notes__   # 다 지웠으니 덧붙일 말이 없다
            if out == empty:
                assert empty.is_dir() and list(empty.iterdir()) == []
            else:
                assert not (tmp_path / "new").exists()
            assert bsd.build(source["db"], out, force_split="test")["test"] == 4           # 같은 자리로 다시 만든다
    finally:
        for p in tmp_path.rglob("*"):                                   # 읽기 전용을 풀어 둔다(임시 폴더를 지울 수 있게)
            if p.is_file():
                os.chmod(p, stat.S_IREAD | stat.S_IWRITE)


@pytest.mark.parametrize("made", [False, True])
def test_undo_out_clears_the_read_only_flag_it_meets(tmp_path, made):
    """`_undo_out` 은 지우지 못한 읽기 전용 파일의 속성을 풀고 지운다 — 하위 폴더 안도, 비어 있던 <out> 갈래의 맨 위 파일도(0937f1a 독립
    검증 F1 의 리뷰 R1). Windows 가 아니면 읽기 전용이어도 지워지니 거기서는 그대로 통과한다."""
    out = tmp_path / "out"
    (out / "dataset" / "images").mkdir(parents=True)
    try:
        for p in (out / "top.txt", out / "dataset" / "images" / "a.jpg"):
            p.write_bytes(b"x")
            os.chmod(p, stat.S_IREAD)
        assert bsd._undo_out(out, [out] if made else []) is None
        assert (not out.exists()) if made else (out.is_dir() and list(out.iterdir()) == [])
    finally:
        for p in tmp_path.rglob("*"):
            if p.is_file():
                os.chmod(p, stat.S_IREAD | stat.S_IWRITE)


def test_a_stop_that_cannot_clean_up_says_so(source, tmp_path, monkeypatch):
    """이 호출이 쓴 것을 지우지 못하면(다른 프로그램이 잡은 파일 등) 멈춘 까닭에 그것을 덧붙인다 — 같은 --out 으로 다시 돌리기 전에
    지우라고(0937f1a 독립 검증 F1). 여기서는 사본을 뜬 뒤 '파일이 없는 이미지' 로 멈춘다."""
    (source["root"] / "img" / "a.jpg").unlink()

    def locked(path, *a, **k):
        raise PermissionError(13, "다른 프로그램이 쓰는 중", str(path))

    monkeypatch.setattr(bsd.shutil, "rmtree", locked)
    with pytest.raises(RuntimeError, match="파일이 없는 이미지 1장") as caught:
        bsd.build(source["db"], tmp_path / "exp")
    notes = getattr(caught.value, "__notes__", [])
    assert len(notes) == 1 and "다 지우지 못했습니다" in notes[0] and "같은 --out 으로 다시 돌리기 전에" in notes[0], notes


def test_never_writes_into_an_existing_folder_or_next_to_the_source(source, tmp_path):
    out = tmp_path / "exp"
    out.mkdir()
    (out / "keep.txt").write_text("x", encoding="utf-8")
    with pytest.raises(RuntimeError, match="이미 파일"):
        bsd.build(source["db"], out)
    assert [p.name for p in out.iterdir()] == ["keep.txt"]
    with pytest.raises(RuntimeError, match="원본 DB"):
        bsd.build(source["db"], source["root"] / "exp")


def test_path_map_points_the_copy_at_moved_files(source, tmp_path):
    """옛 DB 는 옮기기 전의 절대경로를 들고 있다."""
    moved = tmp_path / "moved"
    (source["root"] / "img").rename(moved)
    with pytest.raises(RuntimeError, match="파일이 없는"):
        bsd.build(source["db"], tmp_path / "exp1")
    # 사본을 뜬 뒤에 멈춰도 남기지 않는다 — 같은 자리로 다시 돌린다(0937f1a 독립 검증 F1: 전에는 exp1/labeling.db 가 남아 '이미 파일')
    assert not (tmp_path / "exp1").exists()
    info = bsd.build(source["db"], tmp_path / "exp1", path_map=[(str(source["root"] / "img"), str(moved))])
    assert info["train"] == 2
    con = bsd.open_readonly(source["db"])
    try:
        assert all(str(source["root"] / "img") in r[0] for r in con.execute("SELECT path FROM images"))    # 원본 DB 는 그대로
    finally:
        con.close()


def test_path_map_rules_apply_once_and_fill_rel(source, tmp_path):
    """--path-map 적용은 미리 보기(map_path)와 같은 규칙 — 줄마다 처음 맞는 규칙 하나만 (2026-11-29, Gemini 리뷰). 전에는 규칙마다
    UPDATE 를 차례로 돌려, 앞 규칙이 옮긴 경로를 뒤 규칙(moved → 없는 곳)이 또 바꿔 '파일이 없는 이미지' 로 멈췄다. rel 도 고친다."""
    moved = tmp_path / "moved"
    (source["root"] / "img").rename(moved)
    rules = [(str(source["root"] / "img"), str(moved)), (str(moved), str(tmp_path / "nowhere"))]
    assert all(bsd.map_path(str(source["root"] / "img" / "a.jpg"), rules) == str(moved / "a.jpg") for _ in range(1))
    info = bsd.build(source["db"], tmp_path / "exp", path_map=rules)
    assert info["train"] == 2


def test_a_negative_class_number_is_not_counted_as_the_last_class(source):
    """앱 밖에서 쓴 -1 을 보기(survey)가 names[-1] 로 읽어 맨 끝 클래스로 셌다 — 이 세트에 없는 클래스의 박스로 보였다(2026-12-06
    ef1a63c 재검증 C). 목록 안의 번호만 이름으로, 그 밖은 cls_<번호> 로 센다."""
    ids = source["ids"]
    with source["store"].connect() as con:
        con.execute("INSERT INTO boxes(image_id, cls, cx, cy, w, h, origin) VALUES (?, -1, 0.5, 0.5, 0.2, 0.2, 'human')", (ids["b"],))
    con = bsd.open_readonly(source["db"])
    try:
        names = bsd.class_names(con)
        info = bsd.survey(con, bsd.select_ids(con), names, [])
    finally:
        con.close()
    assert info["boxes"]["cls_-1"] == 1 and names[-1] not in info["boxes"], dict(info["boxes"])


def test_a_subset_without_val_is_not_built_on_a_borrowed_train_picture(source, tmp_path):
    """고른 이미지에 val 이 없으면 build_dataset 이 train 한 장을 val 로 빌린다 — 전에는 부분 세트가 그것을 'val 1장' 으로 세고
    요약에도 말하지 않아 pod 로 보낸 세트의 검증이 학습한 그림이었다(2026-12-19 3차 리뷰 P1-05). 기본은 멈추고 아무것도 남기지
    않으며, --allow-borrowed-val 이면 만들고 그렇다고 적는다. val 이 있는 평소 세트도 독립 val 수를 적는다."""
    out = tmp_path / "no_val"
    with pytest.raises(RuntimeError, match="val 로 빌리게 됩니다"):
        bsd.build(source["db"], out, tags=["plaza"])          # plaza 는 train 한 장뿐 — val 이 없다
    assert not out.exists()
    info = bsd.build(source["db"], out, tags=["plaza"], allow_borrowed_val=True)
    assert (info["train"], info["val"], info["val_borrowed"], info["val_independent"]) == (1, 1, True, 0)
    saved = json.loads((out / "subset_info.json").read_text(encoding="utf-8"))
    assert saved["val_borrowed"] is True and saved["val_independent"] == 0
    info = bsd.build(source["db"], tmp_path / "with_val")
    assert (info["val"], info["val_borrowed"], info["val_independent"]) == (1, False, 1)


def test_test_only_names_go_through_the_same_collision_check_as_the_dataset(source, tmp_path, monkeypatch):
    """Gemini 2차 리뷰 — 평가 전용 세트(`--force-split test`)는 이름을 `write_test_only` 안에서 따로 지어, 학습 세트의 겹침 처리
    (`trainer.unique_stem`, 2차 리뷰 P2-09)를 거치지 않았다. 이름(대소문자 무시)과 경로 해시 앞 8자리가 같은 두 그림은 한 파일로 가 한쪽이
    다른 쪽 라벨로 채점됐다. 겹침은 dataset_stem 을 갈아 만든다 — 이제 둘 다 제 라벨과 함께 남는다."""
    import autolabel.trainer as trainer

    monkeypatch.setattr(trainer, "dataset_stem", lambda src: f"{src.stem.lower()}__deadbeef")
    store, root = source["store"], source["root"]
    for folder, name, cx, colour in (("day1", "F", 0.25, (10, 200, 10)), ("day2", "f", 0.75, (10, 10, 200))):
        path = root / folder / f"{name}.jpg"
        path.parent.mkdir()
        Image.new("RGB", (64, 48), colour).save(path, quality=95)
        store.ingest_batch([{"path": str(path), "source": "seed", "width": 64, "height": 48, "status": "approved",
                             "boxes": [box(cls=CAR, cx=cx)]}])
        with store.connect() as con:
            i = int(con.execute("SELECT id FROM images WHERE path=?", (str(path),)).fetchone()[0])
        store.set_domain([i], "cctv")

    out = tmp_path / "exp_twins"
    info = bsd.build(source["db"], out, force_split="test")
    lab = out / "dataset" / "labels" / "test"
    twins = sorted(p for p in lab.iterdir() if p.stem.casefold().startswith("f__"))
    assert len(twins) == 2 and len({p.name.casefold() for p in twins}) == 2
    assert any(p.stem == "f__deadbeef" for p in twins)          # 학습 세트와 같은 함수로 지었다
    got = sorted(float(p.read_text(encoding="utf-8").split()[1]) for p in twins)
    assert got == [0.25, 0.75] and info["test"] == 6
    assert len([p for p in (out / "dataset" / "images" / "test").iterdir() if p.stem.casefold().startswith("f__")]) == 2


def test_a_gap_in_the_class_numbers_stops_before_anything_is_chosen(source, tmp_path, monkeypatch, capsys):
    """클래스 번호에 빈 자리가 있으면(앱 밖에서 줄을 지움) 보기·`--apply`·`build()` 모두 사본을 뜨기 전에 멈춘다 — 도구는 목록의 자리를
    박스 번호로 써서(뺄 클래스·박스 세기) 빈 자리 뒤에서는 다른 클래스의 박스를 빼거나 셌다(4차 리뷰: 전에는 사본을 떠 고른 뒤에야
    세트 만들기가 멈췄다). 없던 <out> 은 만들지 않는다."""
    import sqlite3

    con = sqlite3.connect(source["db"])                                     # 앱 밖의 손(sqlite3 셸)
    try:
        with con:
            con.execute("DELETE FROM classes WHERE idx = 3")                # 3 이 빈다 — 뒤 번호는 그대로
    finally:
        con.close()
    out = tmp_path / "runs" / "exp"
    monkeypatch.setattr(bsd, "Store", no_copy)
    for apply in ([], ["--apply"]):
        monkeypatch.setattr(sys, "argv", ["build_subset_dataset.py", "--source-db", str(source["db"]), "--out", str(out),
                                          *apply])
        assert bsd.main() == 1
        said = capsys.readouterr().out
        assert said.startswith("[중단]") and "번호" in said, said
    with pytest.raises(ValueError, match="번호"):
        bsd.build(source["db"], out)
    assert not (tmp_path / "runs").exists()


def test_the_dry_run_warns_when_val_would_be_borrowed(source, tmp_path, monkeypatch, capsys):
    """보기만에서도 고른 이미지에 val 이 없으면(그대로 `--apply` 하면 train 한 장을 빌리게 돼 멈춘다) 미리 알린다 — 전에는 `--apply` 에서야
    알았다(4차 리뷰). val 이 있거나 `--allow-borrowed-val`·평가 전용 세트(`--force-split test`)면 알리지 않는다."""
    def dry(*extra):
        monkeypatch.setattr(sys, "argv", ["build_subset_dataset.py", "--source-db", str(source["db"]),
                                          "--out", str(tmp_path / "x"), *extra])
        assert bsd.main() == 0
        return capsys.readouterr().out

    assert "val 로 배정된 장이 없습니다" in dry("--tag", "plaza")                # plaza 는 train 한 장뿐
    assert "val 로 배정된 장이 없습니다" not in dry()
    assert "val 로 배정된 장이 없습니다" not in dry("--tag", "plaza", "--allow-borrowed-val")
    assert "val 로 배정된 장이 없습니다" not in dry("--tag", "plaza", "--force-split", "test")
    assert not (tmp_path / "x").exists()
