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



@pytest.mark.parametrize("own", [True, False], ids=["own-label", "no-own-label"])
@pytest.mark.parametrize("twin", ["label", "picture"])
def test_cropping_never_overwrites_another_pictures_label_file(cfg, store, run, twin, own):
    """2026-12-18 2차 리뷰 P2-05 — 새 그림 이름만 견주고 짝 라벨(`<새 이름>.txt`)은 그대로 덮어썼다. 그 이름의 라벨이 이미 있거나(다른
    그림의 것) 이름이 같은 다른 확장자 그림이 옆에 있으면, 그 장은 아무것도 바꾸지 않고(그림·DB·라벨 그대로) 경고로 남긴다.
    정리된 이미지에 제 라벨 파일이 없어도 같다(no-own-label — Gemini 2차 리뷰: 전에는 제 라벨이 있을 때만 봐서, 새 그림이 이미 있던
    `<새 이름>.txt` 와 말없이 짝이 됐다)."""
    img = cfg.labeled / "images" / "cam-1" / "t.jpg"
    i = put(store, img, (100, 60), [box(2, 0.25, 0.5, 0.2, 0.5)])
    labels = cfg.labeled / "labels" / "cam-1"
    labels.mkdir(parents=True)
    if own:
        (labels / "t.txt").write_text("2 0.250000 0.500000 0.200000 0.500000\n", encoding="utf-8")
    if twin == "label":
        (labels / "t_c0-0-50-60.txt").write_text("0 0.1 0.1 0.1 0.1\n", encoding="utf-8")
    else:
        Image.new("RGB", (8, 8)).save(img.with_name("T_c0-0-50-60.png"))      # 대소문자만 다른 이름도 같은 짝이다
    before = store.get_image(i)

    code, out = run("--ids", str(i), "--box", "0,0,50,60", "--apply")
    assert code == 1 and ("새 라벨 이름이 이미 있음" if twin == "label" else "같은 이름의 다른 그림이 있음") in out, out
    assert store.get_image(i)["path"] == before["path"] and img.exists()
    assert not img.with_name("t_c0-0-50-60.jpg").exists()
    if own:
        assert (labels / "t.txt").read_text(encoding="utf-8") == "2 0.250000 0.500000 0.200000 0.500000\n"
    else:
        assert not (labels / "t.txt").exists()
    if twin == "label":
        assert (labels / "t_c0-0-50-60.txt").read_text(encoding="utf-8") == "0 0.1 0.1 0.1 0.1\n"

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


def test_boxes_from_before_the_crop_cannot_come_back_on_an_empty_picture(cfg, store, run):
    """박스를 다 지운 장을 잘라 낸 뒤, 지우기 전 기록으로 되돌리기 — 서버가 막는다(2026-12-18 외부 리뷰 P1-04: 빈 장의 자르기는 이력이
    남지 않아 자르기 전 화면 좌표의 박스가 자른 그림에 그대로 들어갔다)."""
    from fastapi.testclient import TestClient

    from autolabel.server import create_app

    i = put(store, cfg.unlabeled / "cam-1" / "e.jpg", (100, 60), [box(2, 0.8, 0.8, 0.1, 0.1)])
    store.set_boxes(i, [])
    wiped = store.box_history(i)[0]["id"]
    code, out = run("--ids", str(i), "--box", "0,0,50,60", "--apply")
    assert code == 0, out
    with TestClient(create_app(cfg), base_url="http://127.0.0.1:7860") as c:
        r = c.post(f"/api/images/{i}/history/{wiped}/restore", json={"which": "before"})
        assert r.status_code == 409 and "그림을 잘라" in r.json()["detail"], r.text
    assert store.get_boxes(i) == []


def test_the_priority_after_cropping_skips_a_box_the_masks_drop(cfg, store, run):
    """자른 뒤 다시 매기는 우선순위도 가릴 영역이 학습에서 빼는 박스를 세지 않는다(store.scored_boxes — 서버 저장과 같은 규칙,
    a0bd31f). 전에는 덮인 애매한 박스(conf 0.5)까지 세어 목록 색이 주황으로 남았다(2026-12-07 Gemini 묶음 13)."""
    from autolabel.scoring import image_uncertainty

    sure, vague = box(2, 0.1, 0.5, 0.1, 0.2, conf=0.95), box(2, 0.35, 0.5, 0.1, 0.2, conf=0.5)
    i = put(store, cfg.unlabeled / "cam-1" / "m.jpg", (100, 60), [sure, vague])
    store.set_masks(i, [(0.28, 0.3, 0.42, 0.7)])                              # vague(x 0.30–0.40) 를 통째로 덮는다
    code, out = run("--ids", str(i), "--box", "0,0,50,60", "--apply")
    assert code == 0 and "잘라 바꿈 1장" in out, out
    assert len(store.get_boxes(i)) == 2 and len(store.get_masks(i)) == 1
    assert store.get_image(i)["uncertainty"] == image_uncertainty([0.95]) != image_uncertainty([0.95, 0.5])


def test_two_images_with_the_same_name_keep_both_originals(cfg, store, run):
    """다른 폴더의 같은 이름 그림을 한 번에 자르면 보관 폴더에서 둘째가 첫째의 자르기 전 원본을 덮었다 (2026-12-12 리뷰 — POSIX 의
    rename 은 조용히 바꾸고 Windows 에서는 shutil.move 가 copy2 로 덮는다). 둘째는 `<이름>__id<번호>` 로 옮기고, 정리된 그림의 라벨
    파일도 같은 줄기로 짝을 맞추며, 목록의 kept_as 에 적는다."""
    a = cfg.unlabeled / "cam-1" / "day1" / "f.jpg"
    b = cfg.labeled / "images" / "cam-1" / "f.jpg"
    i = put(store, a, (100, 60), [box(2, 0.25, 0.5, 0.2, 0.5)])
    j = put(store, b, (100, 60), [box(2, 0.25, 0.5, 0.2, 0.5)])
    Image.new("RGB", (100, 60), (200, 30, 30)).save(b, "JPEG", quality=90)      # 둘째는 다른 그림 — 덮이면 바이트가 같아진다
    labels = cfg.labeled / "labels" / "cam-1"
    labels.mkdir(parents=True)
    (labels / "f.txt").write_text("2 0.250000 0.500000 0.200000 0.500000\n", encoding="utf-8")
    want = {i: a.read_bytes(), j: b.read_bytes()}

    code, out = run("--ids", f"{i},{j}", "--box", "0,0,50,60", "--apply")
    assert code == 0 and "잘라 바꿈 2장" in out and "경고" not in out, out
    kept = next((cfg.db.parent / "backups").glob("crop_*"))
    assert sorted(p.read_bytes() for p in kept.glob("*.jpg")) == sorted(want.values())   # 두 원본이 다 남았다
    rows = [ln.split("\t") for ln in (kept / "manifest.tsv").read_text(encoding="utf-8").splitlines()]
    assert rows[0][-1] == "kept_as"
    got = {int(r[0]): r[-1] for r in rows[1:]}
    later = next(k for k, name in got.items() if name != "f.jpg")             # 먼저 옮긴 쪽은 옛 이름 그대로
    assert sorted(got.values()) == ["f.jpg", f"f__id{later}.jpg"]
    for image_id, name in got.items():
        assert (kept / name).read_bytes() == want[image_id], name
    label = Path(got[j]).stem + ".txt"                                       # 정리된 그림의 옛 라벨은 그 그림과 같은 줄기로
    assert sorted(p.name for p in kept.iterdir()) == sorted(["manifest.tsv", *got.values(), label])


def _between_check_and_write(monkeypatch, then):
    """도구가 새 이름이 없는 것을 본 바로 뒤(tidied_label 을 부르는 자리 — 쓰기 전)에 `then(old)` 을 한 번 돌린다."""
    real = ci.tidied_label
    done = []

    def hook(cfg_, old):
        if not done:
            done.append(True)
            then(old)
        return real(cfg_, old)

    monkeypatch.setattr(ci, "tidied_label", hook)


def test_a_same_crop_that_finishes_first_keeps_its_picture(cfg, store, run, monkeypatch):
    """같은 장을 같은 영역으로 두 프로세스가 자른다 — 이쪽이 새 이름이 없는 것을 본 뒤 다른 쪽이 새 그림·DB 를 끝냈다. 전에는 이쪽이 그
    그림을 덮어쓰고 버전 충돌을 만나 '제가 쓴' 그 파일을 지워 DB 가 없는 파일을 가리켰다(백업에서 되살려야 했다 — 2026-12-20 4차 전체
    리뷰 P1-01). 이제 새 그림은 '없을 때만 만들기' 라 이쪽이 멈추고 다른 쪽의 그림·DB 는 그대로다."""
    i = put(store, cfg.unlabeled / "cam-1" / "u.jpg", (100, 60), [box(2, 0.25, 0.5, 0.2, 0.5)])

    def other_finishes(old):
        row = store.get_image(i)
        new = old.with_name(ci.crop_name(row["name"], (0, 0, 50, 60)))
        new.write_bytes(b"theirs")
        assert store.replace_file(i, str(new.resolve()), 50, 60, [box(2, 0.5, 0.5, 0.4, 0.5)],
                                  expect=(row["status"], row["rev"]), uncertainty=0.0, model_version="",
                                  keep_status=True, source="crop")

    _between_check_and_write(monkeypatch, other_finishes)
    code, out = run("--ids", str(i), "--box", "0,0,50,60", "--apply")
    assert code == 1 and "새 이름이 이미 있음" in out, out
    im = store.get_image(i)
    assert Path(im["path"]).name == "u_c0-0-50-60.jpg"
    assert Path(im["path"]).read_bytes() == b"theirs"            # 다른 쪽이 쓴 그림이 남았다 — DB 가 가리키는 파일이 있다
    assert (cfg.unlabeled / "cam-1" / "u.jpg").exists()           # 이쪽은 옛 그림도 옮기지 않았다


def test_a_picture_moved_to_another_camera_meanwhile_is_left_alone(cfg, store, run, monkeypatch):
    """그새 카메라 옮기기(`move_camera_rows` — 편집 버전을 올리지 않고 경로·카메라만 바꾼다)가 그 장을 옮겼다. 전에는 버전이 같아
    옛 폴더(cam-1)에 쓴 새 그림의 경로를 그대로 적어, 카메라는 cam-2 인데 경로는 cam-1 이 됐다(4차 전체 리뷰 P2-01)."""
    src = cfg.unlabeled / "cam-1" / "u.jpg"
    i = put(store, src, (100, 60), [box(2, 0.25, 0.5, 0.2, 0.5)])
    dst = cfg.unlabeled / "cam-2" / "u.jpg"

    def moved(old):
        dst.parent.mkdir(parents=True)
        src.rename(dst)
        store.move_camera_rows([(i, str(src.resolve()), str(dst.resolve()), "cam-1", "cam-2", None)])

    _between_check_and_write(monkeypatch, moved)
    code, out = run("--ids", str(i), "--box", "0,0,50,60", "--apply")
    assert code == 0 and "도는 사이 바뀌어 그대로 둔 것" in out, out
    im = store.get_image(i)
    assert (Path(im["path"]), im["camera"], im["width"]) == (dst.resolve(), "cam-2", 100)   # 옮긴 그대로 — 자르지 않았다
    assert dst.exists() and not (cfg.unlabeled / "cam-1" / "u_c0-0-50-60.jpg").exists()     # 옛 폴더에 쓴 새 그림은 치웠다


def test_a_screen_opened_before_the_crop_cannot_save_its_old_coordinates(cfg, store, run):
    """자르기 전에 연 화면(크기 100×60)이 그 뒤 저장한다 — Ctrl+Z 로 되살린 옛 좌표, 또는 충돌 창의 '덮어쓰기'(자른 뒤의 버전을 싣는다).
    전에는 버전만 맞으면 받아 자르기 전 좌표가 자른 그림에 들어갔다(2026-12-20 4차 전체 리뷰 P1-03). 이제 화면이 연 그림의 크기(size)가
    지금과 다르면 409 file_changed 로 아무것도 쓰지 않는다. 크기를 싣지 않는 옛 화면·도구는 전처럼 받는다."""
    from fastapi.testclient import TestClient

    from autolabel.server import create_app

    i = put(store, cfg.unlabeled / "cam-1" / "o.jpg", (100, 60), [box(2, 0.25, 0.5, 0.2, 0.5)])
    code, out = run("--ids", str(i), "--box", "0,0,50,60", "--apply")
    assert code == 0, out
    after = keys(store.get_boxes(i))
    rev = store.get_image(i)["rev"]
    stale = [{"cls": 2, "cx": 0.25, "cy": 0.5, "w": 0.2, "h": 0.5, "conf": None, "origin": "human"}]   # 자르기 전 좌표
    with TestClient(create_app(cfg), base_url="http://127.0.0.1:7860") as c:
        r = c.put(f"/api/images/{i}/boxes", json={"boxes": stale, "rev": rev, "size": [100, 60]})
        assert r.status_code == 409 and r.json()["file_changed"] is True and r.json()["size"] == [50, 60], r.text
        assert "100×60 → 50×60" in r.json()["detail"]
        assert keys(store.get_boxes(i)) == after and store.get_image(i)["rev"] == rev          # 아무것도 쓰지 않았다
        ok = c.put(f"/api/images/{i}/boxes", json={"boxes": stale, "rev": rev, "size": [50, 60]})   # 다시 읽은 화면
        assert ok.status_code == 200, ok.text
