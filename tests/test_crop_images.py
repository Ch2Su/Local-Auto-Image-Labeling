"""tools/crop_images.py — 화면 기준 크기와 정리된 이미지의 라벨 파일 (2026-11-27, Gemini 리뷰 묶음 8).

DB 의 width·height 는 EXIF 회전 전 원시 크기이고, 박스·가릴 영역의 정규화 좌표와 OpenCV 가 읽는 배열은 회전을 적용한
화면 기준이다. 고치기 전에는 원시 크기로 재서, 90도 돌려 보는 사진(가로·세로가 뒤바뀐다)의 보기는 틀린 박스를 세고
`--apply` 는 '읽기·크기' 로 멈췄다.

`main()` 을 `sys.argv` 로 돌린다. 그림은 작은 진짜 JPEG 이고 설정·DB 는 임시 폴더다.
"""

from __future__ import annotations

import sys
from pathlib import Path

import pytest
import yaml
from PIL import Image

from helpers import ROOT, box, keys

sys.path.insert(0, str(ROOT / "tools"))
import crop_images as ci  # noqa: E402

ORIENTATION = 0x0112


@pytest.fixture
def run(cfg, monkeypatch, capsys):
    cfg.path.write_text(yaml.safe_dump(cfg.raw, allow_unicode=True), encoding="utf-8")

    def go(*argv: str) -> tuple[int | str, str]:
        monkeypatch.setattr(sys, "argv", ["crop_images.py", "--config", str(cfg.path), "--camera", "cam-1", *argv])
        try:
            code = ci.main()
        except SystemExit as exc:
            code = exc.code
        return code, capsys.readouterr().out

    return go


def put(store, path: Path, raw: tuple[int, int], boxes, *, orientation: int | None = None, status="approved") -> int:
    """raw = 파일에 든 (가로, 세로). orientation 6 이면 화면에서는 90도 돌아 (세로, 가로)로 보인다. DB 에는 원시 크기를 적는다."""
    path.parent.mkdir(parents=True, exist_ok=True)
    exif = Image.Exif()
    if orientation:
        exif[ORIENTATION] = orientation
    Image.new("RGB", raw, (90, 120, 150)).save(path, "JPEG", quality=90, exif=exif)
    store.ingest_batch([{"path": str(path), "source": "collected", "width": raw[0], "height": raw[1], "status": status,
                         "boxes": list(boxes), "camera": "cam-1"}])
    with store.connect() as con:
        return int(con.execute("SELECT id FROM images WHERE path=?", (str(path),)).fetchone()[0])


def test_a_rotated_photo_is_cropped_in_screen_pixels(cfg, store, run):
    """원시 100×60, Orientation 6 → 화면 60×100. 박스는 화면 x 15~45·y 15~35 이고, 화면의 위 절반(60×50)만 남긴다."""
    i = put(store, cfg.unlabeled / "cam-1" / "r.jpg", (100, 60), [box(2, 0.5, 0.25, 0.5, 0.2), box(0, 0.5, 0.9, 0.2, 0.1)],
            orientation=6)
    code, out = run("--ids", str(i), "--box", "0,0,60,50")
    assert code == 0 and "60×100 → 60×50" in out and "박스 2 → 1" in out            # 아래쪽 사람(y 85~95)만 잃는다
    assert Path(store.get_image(i)["path"]).name == "r.jpg"                          # 보기만 — 그대로다

    code, out = run("--ids", str(i), "--box", "0,0,60,50", "--apply")
    assert code == 0 and "잘라 바꿈 1장" in out and "경고" not in out
    im = store.get_image(i)
    assert (Path(im["path"]).name, im["width"], im["height"], im["status"]) == ("r_c0-0-60-50.jpg", 60, 50, "approved")
    with Image.open(im["path"]) as new:
        assert new.size == (60, 50) and new.getexif().get(ORIENTATION, 1) == 1       # 돌려 놓은 그림 — 회전 표시는 없다
    assert keys(store.get_boxes(i)) == keys([box(2, 0.5, 0.5, 0.5, 0.4)])


def test_a_box_outside_the_raw_size_is_refused_by_the_screen_size(cfg, store, run):
    """영역이 화면 밖인지도 화면 크기로 본다 — 원시 가로(100) 안이어도 화면 가로(60)를 넘으면 멈춘다."""
    i = put(store, cfg.unlabeled / "cam-1" / "r.jpg", (100, 60), [box()], orientation=6)
    code, _ = run("--ids", str(i), "--box", "0,0,80,50")
    assert "밖으로 나간다" in str(code) and "60×100" in str(code)


def test_an_upright_photo_is_cropped_as_before(cfg, store, run):
    i = put(store, cfg.unlabeled / "cam-1" / "u.jpg", (100, 60), [box(2, 0.25, 0.5, 0.2, 0.5)])
    code, out = run("--ids", str(i), "--box", "0,0,50,60", "--apply")
    assert code == 0 and "100×60 → 50×60" in out
    assert keys(store.get_boxes(i)) == keys([box(2, 0.5, 0.5, 0.4, 0.5)])


def test_a_tidied_image_keeps_its_label_file_in_step(cfg, store, run):
    """정리된 이미지(labeled/images/)를 자르면 옆의 라벨 파일도 새 이름·새 박스로 — 옛 것은 옛 그림과 함께 보관 폴더로."""
    img = cfg.labeled / "images" / "cam-1" / "t.jpg"
    i = put(store, img, (100, 60), [box(2, 0.25, 0.5, 0.2, 0.5)])
    labels = cfg.labeled / "labels" / "cam-1"
    labels.mkdir(parents=True)
    (labels / "t.txt").write_text("2 0.250000 0.500000 0.200000 0.500000\n", encoding="utf-8")

    code, out = run("--ids", str(i), "--box", "0,0,50,60", "--apply")
    assert code == 0, out
    assert sorted(p.name for p in labels.iterdir()) == ["t_c0-0-50-60.txt"]
    assert (labels / "t_c0-0-50-60.txt").read_text(encoding="utf-8") == "2 0.500000 0.500000 0.400000 0.500000\n"
    kept = next((cfg.db.parent / "backups").glob("crop_*"))
    assert sorted(p.name for p in kept.iterdir()) == ["manifest.tsv", "t.jpg", "t.txt"]


@pytest.mark.parametrize("where", ["kept", "away"])
@pytest.mark.parametrize("literal", ["2.5", "'car'", "x'01'"])
def test_an_image_with_an_odd_class_box_is_skipped_and_the_run_goes_on(cfg, store, run, literal, where):
    """클래스 번호가 정수가 아닌 박스(앱 밖에서 sqlite3 로 쓴 2.5·'car'·BLOB)가 든 이미지는 자르지 않고 건너뛴다 — 보기부터 그 장을
    `[경고]`(이미지 id·찾는 SQL)로 알리고, `--apply` 는 다른 장을 자르고 1 로 끝난다. 건너뛴 장의 그림·박스·라벨 파일은 그대로다.
    2026-12-05 0937f1a 독립 검증 F2 — 전에는 글자·BLOB 은 계획의 `is_valid`(cls >= 0), 영역 밖으로 잘려 나가는 박스(away)는 잃는
    클래스 셈(names[2.5]·'car' < 정수)에서 TypeError 로 보기부터 통째로 멈췄고, 남는 2.5(kept)는 그 장을 자른 뒤 새 라벨 파일만
    건너뛰었다. (그 앞 2026-12-05: `write_yolo_txt` 가 그런 박스를 막게 되자 `except OSError` 만 보던 이 도구가 첫 장에서 멈췄다 —
    그 except 는 마지막 막으로 남았다.)"""
    labels = cfg.labeled / "labels" / "cam-1"
    labels.mkdir(parents=True)
    ids = []
    for stem in ("a", "b"):
        ids.append(put(store, cfg.labeled / "images" / "cam-1" / f"{stem}.jpg", (100, 60), [box(2, 0.25, 0.5, 0.2, 0.5)]))
        (labels / f"{stem}.txt").write_text("2 0.250000 0.500000 0.200000 0.500000\n", encoding="utf-8")
    cx = 0.25 if where == "kept" else 0.85                       # 남길 영역(x 0~50) 안 · 영역 밖으로 잘려 나간다(x 75~95)
    with store.connect() as con:
        con.execute(f"INSERT INTO boxes(image_id, cls, cx, cy, w, h, origin) VALUES (?, {literal}, ?, 0.5, 0.2, 0.5, 'human')",
                    (ids[0], cx))
    a_boxes = keys(store.get_boxes(ids[0]))

    code, out = run("--ids", f"{ids[0]},{ids[1]}", "--box", "0,0,50,60")                 # 보기만
    assert code == 0 and f"{ids[0]} approved a.jpg: 건너뜀 — 클래스 번호가 정수가 아닌 박스 1개" in out, out
    assert f"{ids[1]} approved b.jpg: 박스 1 → 1" in out, out
    assert "[경고] 클래스 번호가 정수가 아닌 박스" in out and f"id: {ids[0]}." in out and ci.ODD_CLASS_SQL in out, out

    code, out = run("--ids", f"{ids[0]},{ids[1]}", "--box", "0,0,50,60", "--apply")
    assert code == 1 and "잘라 바꿈 1장" in out and f"자르지 않은 것 [{ids[0]}]" in out, out
    assert "\n1장 · 100×60 → 50×60" in out, out             # 요약은 자를 장만(2026-12-06 ef1a63c 재검증 A — 전에는 건너뛴 장까지 2장)
    assert [Path(store.get_image(i)["path"]).name for i in ids] == ["a.jpg", "b_c0-0-50-60.jpg"]
    assert keys(store.get_boxes(ids[0])) == a_boxes and (cfg.labeled / "images" / "cam-1" / "a.jpg").is_file()
    assert sorted(p.name for p in labels.iterdir()) == ["a.txt", "b_c0-0-50-60.txt"]
    assert (labels / "a.txt").read_text(encoding="utf-8") == "2 0.250000 0.500000 0.200000 0.500000\n"
    assert (labels / "b_c0-0-50-60.txt").read_text(encoding="utf-8") == "2 0.500000 0.500000 0.400000 0.500000\n"
    kept = next((cfg.db.parent / "backups").glob("crop_*"))
    assert sorted(p.name for p in kept.iterdir()) == ["b.jpg", "b.txt", "manifest.tsv"]


def test_when_every_image_is_skipped_nothing_is_backed_up(cfg, store, run):
    """고른 장이 모두 그런 박스로 건너뛰어지면 `--apply` 는 DB 사본·보관 폴더를 만들지 않고 1 로 끝난다(0937f1a 독립 검증 F2 —
    전에는 계획의 TypeError 로 멈췄다)."""
    i = put(store, cfg.unlabeled / "cam-1" / "u.jpg", (100, 60), [box(2, 0.25, 0.5, 0.2, 0.5)])
    with store.connect() as con:
        con.execute("UPDATE boxes SET cls = 'car' WHERE image_id = ?", (i,))
    code, out = run("--ids", str(i), "--box", "0,0,50,60", "--apply")
    assert code == 1 and "자를 이미지가 없다" in out and f"id: {i}." in out, out
    assert not list(cfg.db.parent.glob("labeling.db.bak_crop_*")) and not list((cfg.db.parent / "backups").glob("crop_*"))
    assert Path(store.get_image(i)["path"]).name == "u.jpg"


def test_a_lost_box_with_a_negative_class_number_is_not_named_as_the_last_class(cfg, store, run):
    """잃는 박스의 클래스 이름은 목록 안의 번호만 — 앱 밖에서 쓴 -1 을 names[-1] 로 읽어 맨 끝 클래스(cone)로 셌다(0937f1a 독립 검증 F2
    에서 고친 같은 줄)."""
    i = put(store, cfg.unlabeled / "cam-1" / "n.jpg", (100, 60), [box(2, 0.25, 0.5, 0.2, 0.5), box(0, 0.85, 0.5, 0.2, 0.5)])
    with store.connect() as con:
        con.execute("UPDATE boxes SET cls = -1 WHERE image_id = ? AND cls = 0", (i,))
    code, out = run("--ids", str(i), "--box", "0,0,50,60")
    assert code == 0 and "잃는 것 {'-1': 1}" in out, out


def test_two_runs_in_one_second_keep_both_backups(cfg, store, run, monkeypatch):
    """같은 초에 다른 장을 두 번 자르면 둘째가 첫 실행 전 DB 사본을 덮고 보관 폴더 mkdir 에서 죽었다 — 남은 사본에는 이미 자른 첫 장이
    들어 있었다(2026-12-06 ef1a63c 재검증 D). 이제 사본·보관 폴더가 둘이고 첫 사본은 첫 실행 전 그대로다."""
    from test_tools_edges import freeze_store_clock

    from autolabel.store import Store

    stamp = freeze_store_clock(monkeypatch)
    a = put(store, cfg.unlabeled / "cam-1" / "a.jpg", (100, 60), [box(2, 0.25, 0.5, 0.2, 0.5)])
    b = put(store, cfg.unlabeled / "cam-1" / "b.jpg", (100, 60), [box(2, 0.25, 0.5, 0.2, 0.5)])
    for i in (a, b):
        code, out = run("--ids", str(i), "--box", "0,0,50,60", "--apply")
        assert code == 0 and "잘라 바꿈 1장" in out, out
    baks = sorted(p.name for p in cfg.db.parent.glob("labeling.db.bak_crop_*"))
    assert baks == [f"labeling.db.bak_crop_{stamp}", f"labeling.db.bak_crop_{stamp}_2"], baks
    assert sorted(p.name for p in (cfg.db.parent / "backups").glob("crop_*")) == [f"crop_{stamp}", f"crop_{stamp}_2"]
    first = Store(cfg.db.parent / baks[0])
    assert Path(first.get_image(a)["path"]).name == "a.jpg"                 # 첫 실행 전 그대로


def test_an_existing_keep_folder_stops_before_the_backup(cfg, store, run, monkeypatch):
    """보관 폴더 이름이 이미 있으면(같은 초의 다른 실행이 만들었다) DB 사본을 뜨기 전에 멈춘다 — 그림·DB 그대로(재검증 D)."""
    from test_tools_edges import freeze_store_clock

    stamp = freeze_store_clock(monkeypatch)
    i = put(store, cfg.unlabeled / "cam-1" / "a.jpg", (100, 60), [box(2, 0.25, 0.5, 0.2, 0.5)])
    (cfg.db.parent / "backups" / f"crop_{stamp}").mkdir(parents=True)
    with pytest.raises(FileExistsError):
        run("--ids", str(i), "--box", "0,0,50,60", "--apply")
    assert not list(cfg.db.parent.glob("labeling.db.bak_crop_*"))
    assert Path(store.get_image(i)["path"]).name == "a.jpg"
