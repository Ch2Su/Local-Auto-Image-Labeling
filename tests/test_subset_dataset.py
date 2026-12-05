"""tools/build_subset_dataset.py — 조건에 맞는 이미지만 골라 실험용 학습 세트를 만든다.

고르는 기준이 틀리면 에러 없이 다른 데이터로 학습하게 된다. 원본 DB 를 건드리지 않는 것도 여기서 본다.
"""

from __future__ import annotations

import hashlib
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
    """`bsd.Store` 자리에 갈아 끼우는 대역 — 도구가 사본 DB 를 Store 로 열면 실패한다('사본을 뜨기 전에 멈췄다' 를 본다,
    0937f1a 독립 검증 F1)."""
    pytest.fail("사본을 떠 Store 로 열었다 — 그 전에 멈춰야 한다")


@pytest.mark.parametrize("literal", ["2.5", "'car'"])
def test_boxes_whose_class_number_is_not_an_integer_are_counted_apart_and_stop_the_set(source, tmp_path, monkeypatch, literal):
    """앱 밖에서 박스의 클래스 번호에 정수가 아닌 값을 쓰면 보기(survey)부터 names[2.5]·'car' < 정수 의 TypeError 로 멈췄고, 평가
    세트는 2.5 를 라벨에 '2.5 …' 줄로 썼다(2026-12-05 5935117 독립 검증 x-1). 이제 보기는 그 박스를 클래스로 세지 않고 따로 알리며,
    세트는 쓰기 전에 그 이미지 id 와 함께 멈춘다(평소 세트는 trainer.build_dataset 이 같은 글로 멈춘다 — test_health_dataset).
    2026-12-05 0937f1a 독립 검증 F1: 그 멈춤이 사본(<out>/labeling.db)을 뜬 뒤라, 원본을 고치고 같은 <out> 으로 다시 돌리면 '이미
    파일이 있습니다' 로 막혔다. 이제 원본을 읽기만 하고 사본을 뜨기 전에 멈추고(없던 <out> 은 만들지도, 비어 있던 <out> 에 쓰지도
    않는다), 고친 뒤 같은 <out> 으로 다시 만들어진다."""
    ids = source["ids"]
    with source["store"].connect() as con:
        con.execute(f"INSERT INTO boxes(image_id, cls, cx, cy, w, h, origin) VALUES (?, {literal}, 0.5, 0.5, 0.2, 0.2, 'human')",
                    (ids["b"],))
    con = bsd.open_readonly(source["db"])
    try:
        info = bsd.survey(con, bsd.select_ids(con), bsd.class_names(con), [])
    finally:
        con.close()
    assert dict(info["boxes"]) == {"car": 3, "person": 3, "responder": 1} and info["odd"] == 1
    assert "[경고] 클래스 번호가 정수가 아닌 박스 1개는 위의 박스 수에 넣지 않았습니다" in bsd.describe(info)

    with source["store"].connect() as con:
        con.execute("UPDATE images SET split=NULL, grp=NULL")           # 아직 나눈 적 없는 새 데이터 — 평가 전용 세트로
    out = tmp_path / "exp"
    with monkeypatch.context() as m:
        m.setattr(bsd, "Store", no_copy)
        with pytest.raises(RuntimeError, match=rf"정수가 아닌 박스가 1개 있어 평가 세트를 만들지 않고 멈췄습니다.*id: {ids['b']}\."
                                               r".*에는 아무것도 쓰지 않았습니다"):
            bsd.build(source["db"], out, force_split="test")
        assert not out.exists()
        out.mkdir()                                                     # 비어 있던 <out> 도 빈 채로 둔다
        with pytest.raises(RuntimeError, match="정수가 아닌 박스가 1개 있어"):
            bsd.build(source["db"], out, force_split="test")
        assert list(out.iterdir()) == []
    with source["store"].connect() as con:                              # 원본을 고치면 같은 <out> 으로 다시 만들어진다
        con.execute("DELETE FROM boxes WHERE typeof(cls) <> 'integer'")
    assert bsd.build(source["db"], out, force_split="test")["test"] == 4
    assert (out / "labeling.db").is_file() and (out / "dataset" / "data.yaml").is_file()


@pytest.mark.parametrize("force", [False, True])
@pytest.mark.parametrize("literal", ["2.5", "'car'", "x'01'"])
def test_apply_stops_before_touching_the_out_folder_and_reruns_once_the_source_is_fixed(source, tmp_path, monkeypatch,
                                                                                       capsys, literal, force):
    """`--apply` 는 미리 보기가 센 그런 박스(고를 이미지의 것)가 있으면 build() 를 부르지 않고 1 로 끝난다 — 그 박스·이미지 id·찾는 SQL
    을 말하고 --out 은 만들지도 않는다. 원본을 고친 뒤 같은 명령은 그대로 만든다. 2026-12-05 0937f1a 독립 검증 F1 — 전에는 미리 보기가
    '--apply 는 멈춥니다' 라고 하고도 build() 가 사본(<out>/labeling.db)을 뜬 뒤에야 멈춰, 다시 돌린 같은 명령이 '이미 파일' 로 막혔다."""
    ids = source["ids"]
    with source["store"].connect() as con:
        con.execute(f"INSERT INTO boxes(image_id, cls, cx, cy, w, h, origin) VALUES (?, {literal}, 0.5, 0.5, 0.2, 0.2, 'human')",
                    (ids["b"],))
        if force:
            con.execute("UPDATE images SET split=NULL, grp=NULL")
    out = tmp_path / "runs" / "exp"
    argv = ["build_subset_dataset.py", "--source-db", str(source["db"]), "--out", str(out), "--apply"]
    monkeypatch.setattr(sys, "argv", argv + (["--force-split", "test"] if force else []))
    assert bsd.main() == 1
    said = capsys.readouterr().out
    what = "평가 세트" if force else "학습 세트"
    assert f"정수가 아닌 박스가 1개 있어 {what}를 만들지 않고 멈췄습니다" in said and f"id: {ids['b']}." in said, said
    assert bsd.ODD_CLASS_SQL in said
    assert not (tmp_path / "runs").exists()
    with source["store"].connect() as con:
        con.execute("DELETE FROM boxes WHERE typeof(cls) <> 'integer'")
    assert bsd.main() == 0
    assert (out / "labeling.db").is_file() and (out / "subset_info.json").is_file()


def test_an_odd_box_in_an_image_that_is_not_picked_does_not_stop_the_set(source, tmp_path, monkeypatch, capsys):
    """멈추는 것은 쓸 박스(고른 이미지의 것)만이다 — 미리 보기가 세는 것과 같다. 검수 대기·다른 도메인·뺄 클래스가 든 이미지, `--tag` 가
    고르지 않거나 `--not-tag` 가 뺀 이미지의 그런 박스는 세트에 들어가지 않으니 `build()` 도 `--apply` 도 막지 않는다(0937f1a 독립 검증
    F1. 리뷰 T1 — 미리 보기의 셈이 `--apply` 를 막게 된 뒤로, 그 셈과 build() 의 확인이 고른 이미지·태그만 보는지 지키는 테스트가 없었다)."""
    ids = source["ids"]

    def odd(name):
        with source["store"].connect() as con:
            con.execute("INSERT INTO boxes(image_id, cls, cx, cy, w, h, origin) VALUES (?, 'car', 0.5, 0.5, 0.2, 0.2, 'human')",
                        (ids[name],))

    def apply(out, *extra):
        monkeypatch.setattr(sys, "argv", ["build_subset_dataset.py", "--source-db", str(source["db"]), "--out", str(out),
                                          "--apply", *extra])
        code = bsd.main()
        return code, capsys.readouterr().out

    for name in ("pending", "not_cctv", "has_responder"):
        odd(name)
    info = bsd.build(source["db"], tmp_path / "exp")
    assert (info["train"], info["val"], info["test"]) == (2, 1, 1)
    code, said = apply(tmp_path / "exp_main")
    assert code == 0 and "정수가 아닌" not in said, said
    odd("a")                                                              # 태그가 없는 장 — --tag plaza 는 고르지 않는다
    assert bsd.build(source["db"], tmp_path / "exp_tag", tags=["plaza"], force_split="test")["test"] == 1
    code, said = apply(tmp_path / "exp_tag_main", "--tag", "plaza", "--force-split", "test")
    assert code == 0 and "정수가 아닌" not in said, said
    with source["store"].connect() as con:                                # 그 박스를 태그가 붙은 장으로 — --not-tag plaza 가 뺀다
        con.execute("UPDATE boxes SET image_id = ? WHERE image_id = ? AND typeof(cls) <> 'integer'", (ids["plaza"], ids["a"]))
    info = bsd.build(source["db"], tmp_path / "exp_not_tag", not_tags=["plaza"])
    assert (info["train"], info["val"], info["test"]) == (1, 1, 1)
    code, said = apply(tmp_path / "exp_not_tag_main", "--not-tag", "plaza")
    assert code == 0 and "정수가 아닌" not in said, said


@pytest.mark.parametrize("force", [None, "test"])
def test_a_stop_after_the_copy_leaves_nothing_behind(source, tmp_path, monkeypatch, force):
    """사본을 뜬 뒤에 멈춰도(여기서는 확인과 사본 뜨기 사이에 앱 밖에서 쓴 줄 — 세트를 쓰기 전의 거절이 막는다) 이 호출이 만든 것만
    지운다: 없던 <out> 은 그 위에 만든 폴더까지, 비어 있던 <out> 은 빈 채로. 그래야 같은 <out> 으로 다시 돌릴 수 있다(0937f1a 독립 검증
    F1 — 전에는 <out>/labeling.db 가 남아 '이미 파일' 로 막혔다)."""
    if force:
        with source["store"].connect() as con:
            con.execute("UPDATE images SET split=NULL, grp=NULL")
    real_write, real_build = bsd.write_test_only, bsd.build_dataset

    def odd_in_the_copy(store):
        with store.connect() as con:                                    # 사본(<out>/labeling.db)에 쓴다 — 원본은 그대로
            con.execute("INSERT INTO boxes(image_id, cls, cx, cy, w, h, origin) SELECT id, 2.5, 0.5, 0.5, 0.2, 0.2, 'human'"
                        " FROM images ORDER BY id LIMIT 1")

    def late_write(store, root, **kw):
        odd_in_the_copy(store)
        return real_write(store, root, **kw)

    def late_build(cfg, store):
        odd_in_the_copy(store)
        return real_build(cfg, store)

    monkeypatch.setattr(bsd, "write_test_only", late_write)
    monkeypatch.setattr(bsd, "build_dataset", late_build)
    out = tmp_path / "new" / "deeper" / "exp"
    with pytest.raises(RuntimeError, match="정수가 아닌 박스가 1개 있어") as caught:
        bsd.build(source["db"], out, force_split=force)
    assert not (tmp_path / "new").exists()                              # 이 호출이 만든 위 폴더까지
    assert not getattr(caught.value, "__notes__", None)                 # 다 지웠으니 덧붙일 말이 없다
    empty = tmp_path / "empty"
    empty.mkdir()
    with pytest.raises(RuntimeError, match="정수가 아닌 박스가 1개 있어"):
        bsd.build(source["db"], empty, force_split=force)
    assert empty.is_dir() and list(empty.iterdir()) == []
    monkeypatch.setattr(bsd, "write_test_only", real_write)
    monkeypatch.setattr(bsd, "build_dataset", real_build)
    for again in (out, empty):                                          # 원본은 그대로라(쓴 것은 사본) 같은 자리로 다시 만든다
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
