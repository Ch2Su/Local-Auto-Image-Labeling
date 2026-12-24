"""라벨 읽기·쓰기 (yolo_io.py)."""

from __future__ import annotations

import math

import pytest
from PIL import Image

from autolabel.yolo_io import Box, _row_to_box, checked_image_size, display_size, image_size, read_yolo_txt, write_yolo_txt


def test_row_shapes():
    assert _row_to_box("3 0.5 0.5 0.2 0.1".split(), "seed") == Box(3, 0.5, 0.5, 0.2, 0.1, None, "seed")
    assert _row_to_box("3 0.5 0.5 0.2 0.1 0.87".split(), "auto") == Box(3, 0.5, 0.5, 0.2, 0.1, 0.87, "auto")
    # 7열 이상은 폴리곤 — 정점의 외접 사각형
    b = _row_to_box("1 0.25 0.25 0.75 0.25 0.5 0.75".split(), "seed")
    assert (b.cls, b.cx, b.cy, b.w, b.h, b.conf) == (1, 0.5, 0.5, 0.5, 0.5, None)


def test_polygon_with_odd_coordinates_is_an_error():
    with pytest.raises(ValueError):
        _row_to_box("1 0.1 0.1 0.2 0.2 0.3 0.3 0.4".split(), "seed")


def test_mixed_box_and_polygon_rows_are_both_read(tmp_path):
    """함정 4 — Ultralytics 는 한 파일에 두 형식이 섞이면 이미지째 버린다. 여기서는 행마다 살린다."""
    p = tmp_path / "a.txt"
    p.write_text("0 0.5 0.5 0.25 0.25\n"
                 "2 0.125 0.125 0.375 0.125 0.375 0.375 0.125 0.375\n"
                 "\n"
                 "5 0.5 0.5 0.00005 0.25\n",             # 넓이는 있지만 1e-4 아래 — 전처럼 뺀다(폭 0 은 아래 — 오류다)
                 encoding="utf-8")
    got = read_yolo_txt(p)
    assert [(b.cls, b.cx, b.cy, b.w, b.h) for b in got] == [(0, 0.5, 0.5, 0.25, 0.25), (2, 0.25, 0.25, 0.25, 0.25)]
    assert all(b.origin == "seed" for b in got)


@pytest.mark.parametrize("row", [
    "5 0.5 0.5 0.0 0.25",              # 폭 0
    "2 0.2 0.1 -0.1 0.2",              # 폭이 음수
    "1 400 100 70 80",                 # 0~1 자리에 픽셀 좌표 — 잘라 넣으면 이미지 밖이다
    "1 2.0 0.5 0.2 0.2",               # 이미지 오른쪽 밖
    "3 0.1 0.1 0.1 0.1 0.1 0.3",       # 한 점으로 모인 폴리곤(폭 0)
])
def test_a_box_with_no_area_inside_the_image_is_an_error_not_dropped(tmp_path, row):
    """2026-12-18 2차 리뷰 P1-04 — 넓이가 없거나 이미지와 전혀 안 겹치는 박스를 조용히 빼서, 그것뿐인 시드가 배경으로 승인됐다."""
    p = tmp_path / "bad.txt"
    p.write_text(f"0 0.5 0.5 0.25 0.25\n{row}\n", encoding="utf-8")
    with pytest.raises(ValueError, match=r"bad\.txt:2 이미지 안에 넓이가 없는 박스"):
        read_yolo_txt(p)


def test_short_row_names_the_file_and_line(tmp_path):
    p = tmp_path / "bad.txt"
    p.write_text("0 0.5 0.5 0.25 0.25\n0 0.5 0.5\n", encoding="utf-8")
    with pytest.raises(ValueError, match=r"bad\.txt:2"):
        read_yolo_txt(p)


def test_clamped_cuts_to_the_image():
    b = Box(0, 0.95, 0.5, 0.25, 0.5).clamped()          # 오른쪽으로 0.075 나갔다
    assert (b.cx - b.w / 2, b.cx + b.w / 2) == pytest.approx((0.825, 1.0))
    assert b.is_valid()


@pytest.mark.parametrize("bad", [
    Box(0, math.nan, 0.5, 0.1, 0.1),
    Box(0, 0.5, 0.5, math.inf, 0.1),
    Box(0, 0.5, 0.5, 0.1, 0.1, conf=math.nan),
])
def test_nan_and_infinity_never_become_a_valid_box(bad):
    """2026-11-05 — NaN 좌표가 clamped 에서 '이미지 전체' 박스로 둔갑해 is_valid 를 통과했다."""
    assert not bad.clamped().is_valid()


def test_invalid_boxes():
    assert not Box(-1, 0.5, 0.5, 0.1, 0.1).is_valid()
    assert not Box(0, 0.5, 0.5, 1e-4, 0.1).is_valid()       # 하한은 '초과'


def test_write_then_read(tmp_path):
    p = tmp_path / "labels" / "x.txt"
    boxes = [Box(0, 0.5, 0.5, 0.25, 0.25, 0.9, "auto"), Box(9, 0.125, 0.875, 0.0625, 0.0625, None, "human"),
             Box(1, 0.5, 0.5, 0.0, 0.1)]                    # 쓸 수 없는 박스는 빠진다
    write_yolo_txt(p, boxes)
    assert p.read_text(encoding="utf-8").count("\n") == 2
    got = read_yolo_txt(p, origin="human")
    assert [(b.cls, b.cx, b.cy, b.w, b.h, b.conf) for b in got] == [
        (0, 0.5, 0.5, 0.25, 0.25, None), (9, 0.125, 0.875, 0.0625, 0.0625, None)]

    write_yolo_txt(p, [])                                   # 박스가 없으면 빈 파일(배경 샘플)
    assert p.read_text(encoding="utf-8") == ""


def test_numpy_integers_are_class_numbers(tmp_path):
    """모델 출력의 numpy 정수는 정수 번호로 쓴다 — 정수가 아닌 번호를 막는 판정(x-1)이 이것까지 막으면 안 된다."""
    import numpy as np

    p = tmp_path / "x.txt"
    write_yolo_txt(p, [Box(np.int64(3), 0.5, 0.5, 0.25, 0.25), Box(np.int32(0), 0.25, 0.25, 0.125, 0.125)])
    assert [line.split()[0] for line in p.read_text(encoding="utf-8").splitlines()] == ["3", "0"]


def test_display_size_swaps_for_rotated_exif(tmp_path):
    """DB 의 width/height 는 원시 크기, 화면·박스 좌표는 회전을 적용한 크기다 (CLAUDE.md 'EXIF 회전 이미지')."""
    p = tmp_path / "r.jpg"
    exif = Image.Exif()
    exif[0x0112] = 6
    Image.new("RGB", (40, 20)).save(p, exif=exif)
    assert image_size(p) == (40, 20)
    assert display_size(p) == (20, 40)

    q = tmp_path / "plain.jpg"
    Image.new("RGB", (40, 20)).save(q)
    assert display_size(q) == image_size(q) == (40, 20)


def test_a_file_that_is_not_an_image_never_starts_a_package_install(tmp_path, monkeypatch):
    """Ultralytics(8.4.212)는 import 될 때 `PIL.Image.open` 을 제 함수로 바꾼다 — Pillow 가 파일을 못 알아보면 `pi-heif` 를
    지금 쓰는 파이썬 환경에 설치하려 들고, 못 깔면 ModuleNotFoundError 를 낸다. 2026-11-23 에 웹 이미지 올리기의 테스트
    (이름만 .jpg 인 글자 파일)가 전체 테스트에서만 그렇게 실패했다: 앞선 테스트가 Ultralytics 를 올려 둔 프로세스였다.
    `image_size` 는 원래의 `Image.open` 으로 연다 — 여기서는 그 갈아 끼우기를 흉내 낸다(진짜 Ultralytics 를 올리지 않는다)."""
    import sys
    import types

    import autolabel.yolo_io as yolo_io

    # 진짜 원래 함수 — 전체 테스트에서는 앞선 테스트가 Ultralytics 를 이미 올려 `Image.open` 이 갈아 끼워져 있다(그것을 원래
    # 함수로 잡으면 이 테스트가 진짜 설치를 돌린다 — 11-23 에 그렇게 겪었다)
    original = yolo_io.plain_image_open()
    installs: list = []

    def image_open(filename, *args, **kwargs):               # ultralytics.utils.patches.image_open 과 같은 꼴
        try:
            return original(filename, *args, **kwargs)
        except Image.UnidentifiedImageError:
            installs.append(str(filename))                   # 진짜는 여기서 check_requirements("pi-heif") — 설치를 돌린다
            raise ModuleNotFoundError("No module named 'pi_heif'") from None

    fake = types.ModuleType("ultralytics.utils.patches")
    fake._image_open = original
    monkeypatch.setitem(sys.modules, "ultralytics.utils.patches", fake)
    monkeypatch.setattr(Image, "open", image_open)

    junk = tmp_path / "notes.jpg"
    junk.write_bytes(b"this is not a jpeg at all")
    with pytest.raises(Image.UnidentifiedImageError):        # OSError 다 — 스캔·올리기가 '읽지 못한 파일' 로 거른다
        image_size(junk)
    assert installs == []
    good = tmp_path / "ok.jpg"
    Image.new("RGB", (40, 20)).save(good)
    assert image_size(good) == (40, 20)
    assert yolo_io.plain_image_open() is original
    # 그 모듈이 원래 함수를 다른 이름으로 들게 되면(Ultralytics 를 올렸다) 지금의 Image.open 으로 돌아간다 — 조용히 깨지지 않는다
    del fake._image_open
    assert yolo_io.plain_image_open() is image_open


def test_nothing_in_the_package_opens_images_through_the_patched_opener():
    """이 패키지에서 그림을 여는 곳은 전부 `plain_image_open` 을 쓴다 (2026-11-25, Gemini 리뷰 묶음 6) — `Image.open` 을 직접
    부르는 줄이 하나라도 생기면, Ultralytics 가 올라온 검수 서버에서 깨진 그림 하나가 패키지 설치를 일으킨다(위 테스트).
    그 전에는 `image_size` 만 이랬고 썸네일·`display_size`·dHash·정리의 점검·EXIF 시각·칠한 사본이 그대로였다."""
    from helpers import ROOT

    direct = [f"{p.name}:{n}" for p in sorted((ROOT / "src" / "autolabel").glob("*.py"))
              for n, line in enumerate(p.read_text(encoding="utf-8").splitlines(), 1) if "Image.open(" in line]
    assert direct == []


def test_the_tools_that_load_a_model_open_images_the_same_way():
    """같은 프로세스에 YOLO 를 올리는 도구와 평가 스크립트도 그렇다 (2026-11-27, Gemini 리뷰 묶음 7) — 깨진 그림에서 OSError
    대신 `ModuleNotFoundError: pi_heif` 가 났다. 모델을 올리는 도구를 더하면 이 목록에 넣을 것(주석에도 그 글자를 여는
    괄호까지 쓰면 걸린다). `wsl/eval_test.py` 는 프로젝트 코드를 import 하지 않아 자동 설치 끄기도 제 손으로 둔다."""
    from helpers import ROOT

    loaders = [ROOT / "tools" / n for n in ("import_aihub_pm.py", "label_qa.py", "domain_review.py",
                                             "train_refiner.py", "eval_refiner.py", "embed_overlap.py",
                                             "track_eval.py")]
    loaders.append(ROOT / "wsl" / "eval_test.py")
    for p in loaders:
        text = p.read_text(encoding="utf-8")
        assert "YOLO" in text, p.name                                   # 목록이 낡지 않았는지
    # 모델을 올리는 도구의 함수를 가져다 쓰는 도구도 같다 (2026-11-27, 묶음 8 — YOLO 를 직접 적지 않아도 가져온 함수가 올린다.
    # 글자로는 못 찾으니 가져오는 줄로 찾는다. 그렇게 쓰던 domain_review 는 2026-12-06 에 그 함수를 제 파일로 옮겼다)
    names = {p.stem for p in loaders}
    borrowers = [p for p in sorted((ROOT / "tools").glob("*.py")) if p not in loaders and any(
        line.startswith(tuple(f"{kind} {n}" for n in names for kind in ("from", "import")))
        for line in p.read_text(encoding="utf-8").splitlines())]
    loaders = loaders[:-1] + borrowers + loaders[-1:]
    for p in loaders:
        text = p.read_text(encoding="utf-8")
        assert [n for n, line in enumerate(text.splitlines(), 1) if "Image.open(" in line] == [], p.name
    # 모델을 올리는데 이 목록에 없는 도구가 생기면 알린다
    others = sorted(p.name for p in (ROOT / "tools").glob("*.py")
                    if p not in loaders and "from ultralytics import YOLO" in p.read_text(encoding="utf-8")
                    and "Image.open(" in p.read_text(encoding="utf-8"))
    assert others == []
    text = loaders[-1].read_text(encoding="utf-8")
    assert text.index('os.environ.setdefault("YOLO_AUTOINSTALL", "false")') < text.index("from ultralytics")


def test_the_rotated_size_and_the_scene_hash_also_use_the_plain_opener(tmp_path, monkeypatch):
    """갈아 끼운 `Image.open`(못 알아보는 파일에서 설치를 돌리는 것)을 흉내 내고, 그림을 여는 다른 길도 그것을 건드리지 않는지."""
    import sys
    import types

    import autolabel.yolo_io as yolo_io
    from autolabel.grouping import dhash
    from autolabel.masks import write_masked
    from autolabel.provenance import _from_exif

    original = yolo_io.plain_image_open()
    opened: list = []

    def image_open(filename, *args, **kwargs):
        opened.append(str(filename))
        raise ModuleNotFoundError("No module named 'pi_heif'")

    fake = types.ModuleType("ultralytics.utils.patches")
    fake._image_open = original
    monkeypatch.setitem(sys.modules, "ultralytics.utils.patches", fake)
    monkeypatch.setattr(Image, "open", image_open)

    junk = tmp_path / "notes.jpg"
    junk.write_bytes(b"this is not a jpeg at all")
    good = tmp_path / "ok.jpg"
    original_new = Image.new("RGB", (40, 20), (10, 200, 30))
    original_new.save(good)
    with pytest.raises(Image.UnidentifiedImageError):
        display_size(junk)
    assert display_size(good) == (40, 20)
    assert dhash(junk) is None and dhash(good)                 # 못 읽는 파일은 해시 없음(전과 같다), 설치는 안 돈다
    assert _from_exif(junk) is None and _from_exif(good) is None
    write_masked(good, tmp_path / "out" / "masked.jpg", [(0.0, 0.0, 0.5, 1.0)])
    assert (tmp_path / "out" / "masked.jpg").exists()
    assert opened == []


def test_importing_the_package_turns_off_ultralytics_auto_install_unless_told_otherwise():
    """`import autolabel` 이 `YOLO_AUTOINSTALL=false` 를 기본으로 둔다 — Ultralytics 가 모자란 패키지를 이 `.venv`(다른 프로젝트도
    쓴다)에 스스로 깔지 않게. 사람이 정해 둔 값은 그대로 둔다. conftest 가 먼저 정해 두므로 새 프로세스로 본다."""
    import os
    import subprocess
    import sys

    from helpers import ROOT

    code = "import os, autolabel; print(os.environ.get('YOLO_AUTOINSTALL'))"
    env = {k: v for k, v in os.environ.items() if k != "YOLO_AUTOINSTALL"}
    env["PYTHONPATH"] = str(ROOT / "src")

    def run(extra: dict) -> str:
        done = subprocess.run([sys.executable, "-c", code], env={**env, **extra}, capture_output=True, text=True, timeout=60)
        assert done.returncode == 0, done.stderr
        return done.stdout.strip()

    assert run({}) == "false"
    assert run({"YOLO_AUTOINSTALL": "true"}) == "true"


def test_wsl_scripts_turn_off_autoinstall_before_ultralytics():
    """wsl/ 의 스크립트는 autolabel 을 import 하지 않는다 — Ultralytics 를 부르는 것은 제가 `YOLO_AUTOINSTALL=false` 를 기본으로
    둔다(첫 ultralytics import 보다 앞에서). train_wsl.py·probe_vram.py 에는 없었다(2026-12-12 리뷰 — 그 사이 train_ignore.py 의
    주석은 'train_wsl.py 와 같은 까닭' 이라고 적고 있었다)."""
    import re

    from helpers import ROOT

    line = 'os.environ.setdefault("YOLO_AUTOINSTALL", "false")'
    found = []
    for p in sorted((ROOT / "wsl").glob("*.py")):
        text = p.read_text(encoding="utf-8")
        first = re.search(r"^\s*(from|import) ultralytics", text, re.M)
        if first is None:
            continue
        found.append(p.name)
        assert re.search(rf"^{re.escape(line)}", text, re.M), p.name               # 맨 왼쪽 — 함수 안이 아니라 불러올 때
        assert text.index(line) < first.start(), p.name
    assert {"train_wsl.py", "probe_vram.py", "eval_test.py", "train_ignore.py"} <= set(found)


# ───────────── 2026-12-18 리뷰 P2-04 — 잘못된 라벨 줄은 잘라 읽지 않고 알린다 ─────────────

@pytest.mark.parametrize("row", [
    "2.9 0.5 0.5 0.2 0.2", "-0.5 0.5 0.5 0.2 0.2", "-1 0.5 0.5 0.2 0.2", "nan 0.5 0.5 0.2 0.2", "inf 0.5 0.5 0.2 0.2",
    "1e300 0.5 0.5 0.2 0.2", "2 nan 0.5 0.2 0.2", "2 0.5 0.5 0.2 0.2 inf",
    "2 0.1 0.1 nan 0.1 0.3 0.3", "2 0.1 0.1 0.3 inf 0.3 0.3",          # 폴리곤 — min/max 가 nan 을 조용히 버렸다
])
def test_a_wrong_class_or_number_is_an_error_not_another_box(tmp_path, row):
    p = tmp_path / "bad.txt"
    p.write_text(f"0 0.5 0.5 0.25 0.25\n{row}\n", encoding="utf-8")
    with pytest.raises(ValueError, match=r"bad\.txt:2"):
        read_yolo_txt(p)


def test_a_class_written_as_a_whole_decimal_is_fine(tmp_path):
    p = tmp_path / "ok.txt"
    p.write_text("2.0 0.5 0.5 0.25 0.25\n0 0.5 0.5 0.25 0.25\n", encoding="utf-8")
    assert [(b.cls, type(b.cls)) for b in read_yolo_txt(p)] == [(2, int), (0, int)]


def seeds(cfg, **labels) -> None:
    from PIL import Image

    cfg.seed_images.mkdir(parents=True, exist_ok=True)
    cfg.seed_labels.mkdir(parents=True, exist_ok=True)
    for k, (name, text) in enumerate(labels.items()):
        Image.new("RGB", (64, 36), (20 * k, 90, 200)).save(cfg.seed_images / f"{name}.jpg")
        (cfg.seed_labels / f"{name}.txt").write_text(text, encoding="utf-8")


def scanned(store) -> dict[str, tuple[str, list[int]]]:
    with store.connect() as con:
        rows = con.execute("SELECT id, name, status FROM images ORDER BY name").fetchall()
    return {r["name"]: (r["status"], [b.cls for b in store.get_boxes(r["id"])]) for r in rows}


def test_a_seed_with_a_broken_label_is_listed_instead_of_approved(cfg, store):
    """시드는 검수 없이 승인으로 들어간다 — 라벨이 잘못된 장은 넣지 않고 알리고, 나머지는 넣는다. 전에는 깨진 파일 하나가 스캔 전체를
    멈췄고, 목록에 없는 번호는 이름 없는 클래스로 승인됐다."""
    from autolabel.ingest import ingest

    seeds(cfg, good="2 0.5 0.5 0.2 0.2\n", half="2.9 0.5 0.5 0.2 0.2\n", short="2 0.5\n", stray="0 0.5 0.5 0.2 0.2\n57 0.5 0.5 0.2 0.2\n",
          empty="")
    (cfg.seed_labels / "short.txt").write_bytes(b"\xff\xfe\x00bad")                    # 글자가 아닌 파일
    report = ingest(cfg, store)
    assert scanned(store) == {"good.jpg": ("approved", [2]), "empty.jpg": ("approved", [])}
    assert report.seed_images == 2 and len(report.bad_labels) == 3
    text = report.summary()
    assert "넣지 않은 시드 3장" in text and all(f"{n}.txt" in text for n in ("half", "short", "stray")) and "57" in text
    # 고치면 다음 스캔에 들어간다
    (cfg.seed_labels / "stray.txt").write_text("0 0.5 0.5 0.2 0.2\n5 0.5 0.5 0.2 0.2\n", encoding="utf-8")
    assert len(ingest(cfg, store).bad_labels) == 2
    assert scanned(store)["stray.jpg"] == ("approved", [0, 5])


def test_seed_numbers_follow_the_list_the_scan_will_write(cfg, tmp_path):
    """설정·classes.txt 에 적힌 목록이면 DB 가 아직 비었어도 그 번호까지, 목록이 없는 첫 스캔은 시드의 번호로 목록을 짓는다(전과 같다)."""
    from autolabel.ingest import discover_classes, ingest
    from autolabel.store import Store

    seeds(cfg, a="1 0.5 0.5 0.2 0.2\n", b="2 0.5 0.5 0.2 0.2\n")
    cfg.raw["classes"] = ["car", "bus"]
    listed = Store(tmp_path / "listed.db")
    assert len(ingest(cfg, listed).bad_labels) == 1 and scanned(listed) == {"a.jpg": ("approved", [1])}
    cfg.raw["classes"] = []
    cfg.classes_txt.parent.mkdir(parents=True, exist_ok=True)
    cfg.classes_txt.write_text("car\nbus\n", encoding="utf-8")
    by_txt = Store(tmp_path / "by_txt.db")
    assert len(ingest(cfg, by_txt).bad_labels) == 1
    cfg.classes_txt.unlink()
    first = Store(tmp_path / "first.db")
    assert ingest(cfg, first).bad_labels == []
    assert discover_classes(cfg, first) == ["class_0", "class_1", "class_2"]


def test_a_seed_whose_only_box_is_outside_the_picture_is_not_approved_as_background(cfg, store):
    """2026-12-18 2차 리뷰 P1-04 재현 — 픽셀 좌표 줄과 폭이 음수인 줄만 있는 시드가 박스 0개 '승인' 으로 들어가 배경으로 학습됐다. 이제
    넣지 않고 '넣지 않은 시드' 로 알린다. 빈 라벨 파일(일부러 둔 배경)은 전처럼 승인된다."""
    from autolabel.ingest import ingest

    seeds(cfg, wrong="1 400 100 70 80\n2 0.2 0.1 -0.1 0.2\n", background="")
    report = ingest(cfg, store)
    assert scanned(store) == {"background.jpg": ("approved", [])}
    assert len(report.bad_labels) == 1 and "wrong.txt:1" in report.bad_labels[0]


def test_a_seed_is_not_approved_into_a_class_swapped_in_while_the_scan_ran(cfg, store):
    """2026-12-18 2차 리뷰 P1-03 — 시드 라벨(.txt)의 번호는 스캔을 시작할 때 목록과 견주고 넣을 때는 다시 보지 않았다. 그사이 다른
    프로세스(다른 DB 연결)가 맨 끝 클래스 'extra' 를 지우고 'wrong' 을 더하면 같은 번호 10 을 이어받아, 'extra' 로 그린 박스가 'wrong' 으로
    승인됐다. 이제 넣는 트랜잭션이 이름까지 견줘 그 묶음을 넣지 않고 멈춘다(COCO 시드와 같다)."""
    from autolabel.ingest import ingest
    from autolabel.store import Store

    store.add_class("extra")                              # 화면에서 더한 클래스 — 번호 10
    seeds(cfg, a="10 0.5 0.5 0.2 0.2\n")
    real = store.ingest_batch
    other = Store(cfg.db)

    def swap_first(items, **kw):
        if items and kw.get("check_classes") is not None and not getattr(swap_first, "done", False):
            swap_first.done = True
            other.remove_last_class(10, "extra")
            other.add_class("wrong")                      # 같은 번호 10
        return real(items, **kw)

    store.ingest_batch = swap_first
    with pytest.raises(RuntimeError, match="클래스 목록이 바뀌었습니다 — 번호 10"):
        ingest(cfg, store)
    assert scanned(store) == {} and store.class_names_by_idx()[10] == "wrong"


def test_one_label_file_shared_by_two_pictures_approves_neither(cfg, store):
    """`frame.jpg`·`frame.png` 가 `frame.txt` 하나를 가리킨다 — 전에는 내용이 다른 두 그림이 같은 박스로 승인됐다(2026-12-20 4차 전체
    리뷰 P2-02). 이제 둘 다 넣지 않고 알린다. 이름이 겹치지 않는 그림은 그대로 들어간다."""
    from PIL import Image

    from autolabel.ingest import ingest

    seeds(cfg, frame="2 0.5 0.5 0.2 0.2\n", other="0 0.5 0.5 0.2 0.2\n")
    Image.new("RGB", (64, 36), (240, 10, 10)).save(cfg.seed_images / "frame.png")
    report = ingest(cfg, store)
    assert scanned(store) == {"other.jpg": ("approved", [0])}
    assert len(report.bad_labels) == 2 and all("frame.txt" in m and "2장" in m for m in report.bad_labels)
    (cfg.seed_images / "frame.png").rename(cfg.seed_images / "frame2.png")       # 이름을 가르면 들어간다(frame2 는 라벨 없음)
    ingest(cfg, store)
    assert scanned(store)["frame.jpg"] == ("approved", [2]) and scanned(store)["frame2.png"] == ("approved", [])


def test_two_different_labels_for_one_picture_are_not_picked_silently(cfg, store, tmp_path):
    """설정의 라벨 폴더(`seed_labels`)와 images→labels 자리 둘 다에 라벨이 있고 내용이 다르다 — 전에는 images→labels 쪽을 말없이 썼다
    (4차 전체 리뷰 P2-02). 이제 넣지 않고 두 경로를 알린다. 내용이 같으면 전처럼 넣는다."""
    from PIL import Image

    from autolabel.ingest import ingest

    root = tmp_path / "seedset"
    (root / "images").mkdir(parents=True)
    (root / "labels").mkdir()
    other = tmp_path / "fixed_labels"
    other.mkdir()
    for k, name in enumerate(("a", "b")):
        Image.new("RGB", (64, 36), (30 * k, 90, 200)).save(root / "images" / f"{name}.jpg")
    (root / "labels" / "a.txt").write_text("2 0.5 0.5 0.2 0.2\n", encoding="utf-8")
    (other / "a.txt").write_text("0 0.5 0.5 0.2 0.2\n", encoding="utf-8")         # 고친 라벨 — 내용이 다르다
    (root / "labels" / "b.txt").write_text("1 0.5 0.5 0.2 0.2\n", encoding="utf-8")
    (other / "b.txt").write_text("1 0.5 0.5 0.2 0.2\n", encoding="utf-8")         # 같은 내용 — 문제없다
    cfg.raw["data"]["seed_images"] = str(root / "images")
    cfg.raw["data"]["seed_labels"] = str(other)
    report = ingest(cfg, store)
    assert scanned(store) == {"b.jpg": ("approved", [1])}
    (msg,) = report.bad_labels
    assert "a.jpg" in msg and str(root / "labels" / "a.txt") in msg and str(other / "a.txt") in msg


@pytest.mark.parametrize("raised, seen", [
    (RuntimeError("Failed to decode frame 0"), OSError), (EOFError("failed to decode next frame"), OSError),
    (OSError("image file is truncated"), OSError), (SyntaxError("broken PNG file"), SyntaxError), (ValueError("bad size"), ValueError),
    (Image.DecompressionBombError("too big"), Image.DecompressionBombError),
], ids=lambda v: type(v).__name__ if isinstance(v, Exception) else v.__name__)
@pytest.mark.parametrize("where", ["open", "load"])
def test_whatever_a_decoder_raises_comes_out_as_an_unreadable_picture(tmp_path, monkeypatch, where, raised, seen):
    """2026-12-24 전체 리뷰 — 새 그림을 들이는 검사(`checked_image_size`)는 픽셀까지 푼다. 그림을 푸는 코드가 내는 예외는 형식마다
    다르다(깨진 AVIF 는 RuntimeError) — 부르는 쪽이 '못 읽는 그림' 으로 아는 것(OSError·SyntaxError·ValueError·너무 큰 그림)은 그대로,
    그 밖은 까닭을 담은 OSError 로 낸다."""
    from autolabel import yolo_io

    class Picture:
        size = (16, 9)

        def __enter__(self):
            return self

        def __exit__(self, *_a):
            return False

        def load(self):
            raise raised

    def opened(path):
        if where == "open":
            raise raised
        return Picture()

    monkeypatch.setattr(yolo_io, "plain_image_open", lambda: opened)
    with pytest.raises(seen) as got:
        checked_image_size(tmp_path / "a.avif")
    assert str(raised) in str(got.value) and (got.value is raised or got.value.__cause__ is raised)
