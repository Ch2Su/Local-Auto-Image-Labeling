"""COCO 시드 읽기(coco_io.read_coco)가 시드 폴더 밖·폴더·크기 0 을 넣지 않게 (2026-11-29, Gemini 리뷰 #3-3).

시드 json 의 file_name 이 `../../밖`·절대경로면 시드 폴더 밖 파일을, 빈 이름·`.` 이면 폴더를 승인 이미지로 넣었고(`exists()`),
width·height 가 0 이면 좌표를 나누다 ZeroDivisionError 로 스캔이 멈췄다. 이제는 그 폴더 아래의 파일만, 크기는 양수만 받고 나머지는
'못 찾은 이미지' 로 알린다.
"""

from __future__ import annotations

import json

import pytest
from PIL import Image

from autolabel.coco_io import read_coco


def test_seed_images_must_be_files_under_the_seed_folder(tmp_path):
    seed = tmp_path / "seed"
    (seed / "images").mkdir(parents=True)
    Image.new("RGB", (10, 10)).save(seed / "images" / "ok.jpg")
    Image.new("RGB", (10, 10)).save(tmp_path / "secret.jpg")
    images = [
        {"id": 1, "file_name": "ok.jpg", "width": 10, "height": 10},
        {"id": 2, "file_name": "../../secret.jpg", "width": 10, "height": 10},
        {"id": 3, "file_name": str(tmp_path / "secret.jpg"), "width": 10, "height": 10},
        {"id": 4, "file_name": "", "width": 10, "height": 10},
        {"id": 5, "file_name": ".", "width": 10, "height": 10},
        {"id": 6, "file_name": "ok.jpg", "width": 0, "height": 10},
    ]
    anns = [{"id": k, "image_id": k, "category_id": 1, "bbox": [1, 1, 4, 4]} for k in range(1, 7)]
    (seed / "_annotations.coco.json").write_text(json.dumps(
        {"images": images, "annotations": anns, "categories": [{"id": 1, "name": "car"}]}), encoding="utf-8")
    records, report = read_coco(seed, {"car": 0})
    assert [r.path.name for r in records] == ["ok.jpg"] and len(records[0].boxes) == 1
    assert len(report.missing_images) == 5


def test_a_seed_json_file_inside_the_unlabeled_folder_keeps_its_images_out_of_the_camera_check(cfg, store):
    """seed_coco 에 json **파일** 하나를 적어도 그 그림 폴더는 미라벨 스캔이 건너뛴다 (2026-11-29, Gemini 리뷰) — 전에는 파일 경로를
    폴더로 견줘, 미라벨 폴더 안에 둔 시드 그림이 첫 스캔의 카메라 확인에서 '등록 안 된 카메라' 로 스캔 전체를 멈췄다."""
    from autolabel.ingest import ingest

    seed = cfg.unlabeled / "seedA"
    (seed / "images").mkdir(parents=True)
    (seed / "coco").mkdir()
    Image.new("RGB", (10, 10), (200, 30, 30)).save(seed / "images" / "a.jpg")
    ann = seed / "coco" / "train_annotations.json"
    ann.write_text(json.dumps({"images": [{"id": 1, "file_name": "a.jpg", "width": 10, "height": 10}],
                               "annotations": [{"id": 1, "image_id": 1, "category_id": 1, "bbox": [1, 1, 4, 4]}],
                               "categories": [{"id": 1, "name": "car"}]}), encoding="utf-8")
    cam = cfg.unlabeled / "cam-01"
    cam.mkdir()
    Image.new("RGB", (10, 10), (30, 200, 30)).save(cam / "cam-01_20261129_120000_000.jpg")
    cfg.cameras.write_text("cameras:\n  cam-01:\n    kind: cctv\n    place: 시험 장소\n", encoding="utf-8")
    cfg.raw["data"]["seed_coco"] = str(ann)

    report = ingest(cfg, store)
    assert report.unlabeled_images == 1
    with store.connect() as con:
        got = sorted((r[0], r[1]) for r in con.execute("SELECT name, status FROM images"))
    assert got == [("a.jpg", "approved"), ("cam-01_20261129_120000_000.jpg", "unlabeled")]


def test_a_seed_json_directly_in_the_unlabeled_folder_does_not_hide_the_cameras(cfg, store):
    """json 이 미라벨 폴더 바로 아래에 있어도 미라벨 폴더 전체를 시드로 치지 않는다(카메라 폴더의 그림은 그대로 들어간다)."""
    from autolabel.ingest import _seed_roots

    cfg.unlabeled.mkdir(parents=True, exist_ok=True)
    ann = cfg.unlabeled / "_annotations.coco.json"
    ann.write_text("{}", encoding="utf-8")
    cfg.raw["data"]["seed_coco"] = str(ann)
    roots = _seed_roots(cfg)
    assert cfg.unlabeled.resolve() not in roots and (cfg.unlabeled / "images").resolve() in roots


def seed_with(cfg, category: str, n: int = 1):
    """category 박스 하나씩이 든 시드 n 장(그림 + COCO json) — seed_coco 로 건다. 장마다 색이 다르다(바이트가 같으면 중복으로 빠진다)."""
    seed = cfg.db.parent / "seed_v6"
    (seed / "images").mkdir(parents=True)
    (seed / "coco").mkdir()
    names = ["s.jpg", *(f"s{k}.jpg" for k in range(1, n))]
    for k, name in enumerate(names):
        Image.new("RGB", (10, 10), (30, 30 + 40 * k, 200)).save(seed / "images" / name)
    (seed / "coco" / "train_annotations.json").write_text(json.dumps(       # 이름에 annotation 이 들어야 찾는다
        {"images": [{"id": k + 1, "file_name": name, "width": 10, "height": 10} for k, name in enumerate(names)],
         "annotations": [{"id": k + 1, "image_id": k + 1, "category_id": 1, "bbox": [1, 1, 4, 4]} for k in range(n)],
         "categories": [{"id": 1, "name": category}]}), encoding="utf-8")
    cfg.raw["data"]["seed_coco"] = str(seed)


def outside_sql(db, sql, params=()):
    """앱 밖의 손(sqlite3 셸)."""
    import sqlite3

    con = sqlite3.connect(db)
    try:
        with con:
            con.execute(sql, params)
    finally:
        con.close()


def class_rows(store) -> list[tuple[int, str]]:
    """classes 표 그대로(번호 순)."""
    with store.connect() as con:
        return [(int(r[0]), str(r[1])) for r in con.execute("SELECT idx, name FROM classes ORDER BY idx")]


def table_rows(store) -> tuple[int, int]:
    with store.connect() as con:
        return tuple(con.execute(f"SELECT COUNT(*) FROM {t}").fetchone()[0] for t in ("images", "boxes"))


def test_seed_coco_refuses_a_gap_in_the_class_numbers(cfg, store):
    """시드 COCO 는 카테고리를 목록의 자리로 잇는다 — DB 의 번호(idx)에 빈 자리가 있으면 그 뒤 클래스의 박스가 다른 번호(빈 번호)로
    검수 없이 승인돼 들어갔다(2026-12-04 독립 검증 V6[2]). 이제 넣지 않고 까닭을 말한다."""
    import sqlite3

    import pytest

    from autolabel.ingest import ingest
    from helpers import CLASSES

    last = len(CLASSES)
    store.set_classes([*CLASSES, "oops", "vest"])
    con = sqlite3.connect(cfg.db)
    try:
        with con:
            con.execute("DELETE FROM classes WHERE idx = ?", (last,))
    finally:
        con.close()
    seed_with(cfg, "vest")
    with pytest.raises(RuntimeError, match=f"시드 COCO 를 넣지 않았습니다 — .*빈 번호 {last}"):
        ingest(cfg, store)
    assert table_rows(store) == (0, 0)


def test_seed_coco_stops_when_its_class_is_removed_before_the_write(cfg, store, monkeypatch):
    """시드 COCO 는 카테고리 이름을 읽어 둔 목록의 번호로 잇는다 — 그 뒤 쓰기 전에 다른 프로세스(다른 서버·CLI 스캔)가 맨 끝 클래스를
    지우면 그 박스가 목록 밖 번호로 승인돼 들어가, 다음에 더한 클래스가 그 박스를 말없이 가져갔다(2026-12-04 독립 검증 V6[3] — 같은
    서버 안은 class_lock 이 막는다). 이제 쓰는 트랜잭션 안에서 번호를 보고(`ingest_batch(check_classes={번호: 이름})`) 한 장도 안 넣고
    까닭을 말한다."""
    import pytest

    from autolabel.ingest import ingest
    from autolabel.store import Store
    from helpers import CLASSES

    last = len(CLASSES)
    store.set_classes([*CLASSES, "oops"])                                   # 화면에서 더한 클래스 — 설정에는 없다
    seed_with(cfg, "oops")
    real = Store.ingest_batch
    fired = []

    def removed_first(self, items, **kw):                                   # 다시 들어오면 그대로 넘긴다(tests/CLAUDE.md)
        if not fired:
            fired.append(True)
            Store(cfg.db).remove_last_class(last, "oops")                  # 읽은 뒤·쓰기 전 — 다른 프로세스의 지우기
        return real(self, items, **kw)

    monkeypatch.setattr(Store, "ingest_batch", removed_first)
    with pytest.raises(RuntimeError, match="시드 COCO 를 넣는 사이 클래스 목록이 바뀌었습니다 — 번호 10"):
        ingest(cfg, store)
    assert fired and table_rows(store) == (0, 0) and store.get_classes() == CLASSES


# ----------------------------------------------------------------- 264755c 독립 검증 (2026-12-05)


def test_a_gap_stops_only_new_seeds_not_the_unlabeled_scan(cfg, store):
    """번호에 빈 자리가 있는 DB 에서 시드 COCO 의 번호 확인이 넣을 시드가 없어도 돌아, seed_coco 를 적은 프로젝트(폴더가 없어도 —
    저장소의 config.yaml 처럼)의 모든 스캔(영상 캡처·이미지 넣기의 '넣기', 폴더 스캔, labeler.py scan)이 미라벨 이미지를 한 장도 넣지
    못했다(2026-12-05 264755c 독립 검증 A1·B1). 이제 넣을 새 시드가 있을 때만 멈추고, 없으면 클래스 목록을 건드리지 않고 미라벨을 넣는다."""
    from autolabel.workbatch import ingest_as_batch
    from helpers import CLASSES

    last = len(CLASSES)
    store.set_classes([*CLASSES, "oops", "vest"])
    seed_with(cfg, "vest")
    ingest_as_batch(cfg, store, "scan")                                     # 빈 자리가 생기기 전에 넣은 시드
    assert table_rows(store) == (1, 1)
    outside_sql(cfg.db, "DELETE FROM classes WHERE idx = ?", (last,))
    before = class_rows(store)
    cfg.unlabeled.mkdir(parents=True, exist_ok=True)
    Image.new("RGB", (10, 10), (120, 10, 60)).save(cfg.unlabeled / "u1.jpg")
    report = ingest_as_batch(cfg, store, "scan")                            # 시드는 다 넣은 것 — 번호를 쓸 일이 없다
    assert report.unlabeled_images == 1 and report.seed_already == 1 and table_rows(store) == (2, 1)
    cfg.raw["data"]["seed_coco"] = str(cfg.db.parent / "no_seed_here")    # 적혀 있지만 폴더가 없다
    Image.new("RGB", (10, 10), (10, 120, 220)).save(cfg.unlabeled / "u2.jpg")
    ingest_as_batch(cfg, store, "scan")
    assert table_rows(store) == (3, 1)
    assert class_rows(store) == before


def test_a_gap_is_checked_before_the_seed_writes_the_class_list(cfg, store, add_image):
    """시드 COCO 넣기가 설정의 목록을 DB 에 쓴 **뒤에** 번호를 봐서, 그 쓰기가 빈 자리를 메워 vest(idx 11)를 10 으로 옮긴 다음이라
    아무것도 못 보고 시드를 넣었다 — 옛 vest 박스(cls 11)는 helmet 이 되고 새 helmet 시드도 같은 번호로 승인됐다(2026-12-05 264755c
    독립 검증 S1). 이제 쓰기 전에 보고 아무것도 안 바꾼다."""
    import pytest

    from autolabel.ingest import ingest
    from helpers import CLASSES, box

    last = len(CLASSES)
    store.set_classes([*CLASSES, "oops", "vest"])
    add_image("v.jpg", boxes=[box(last + 1)])                              # vest 박스
    outside_sql(cfg.db, "DELETE FROM classes WHERE idx = ?", (last,))
    cfg.raw["classes"] = [*CLASSES, "vest", "helmet"]
    seed_with(cfg, "helmet")
    with pytest.raises(RuntimeError, match=f"시드 COCO 를 넣지 않았습니다 — .*빈 번호 {last}.*넣을 새 시드 1장"):
        ingest(cfg, store, force=True)                                      # force — v.jpg 는 행만 있다(파일 없음 검사)
    assert class_rows(store) == [*enumerate(CLASSES), (last + 1, "vest")] and table_rows(store) == (1, 1)


def test_a_gap_made_after_the_check_stops_the_class_write(cfg, store, monkeypatch):
    """번호를 본(`class_numbering_problem`) 뒤 목록을 쓰기 전에 다른 프로세스·앱 밖에서 빈 자리가 생기면 그 쓰기(`set_classes`)가 같은
    트랜잭션 안에서 막는다(`ClassNumbering`) — 스캔은 그것을 '시드 COCO 를 넣지 않았습니다' 로 알리고 아무것도 넣지도 바꾸지도 않는다
    (2026-12-05 264755c 독립 검증 S1·S2. 앞의 확인을 지나는 틈은 대역으로 연다)."""
    import pytest

    from autolabel.ingest import ingest
    from autolabel.store import Store

    gap = 3                                                                 # 설정의 classes 안의 번호(motorcycle)
    seed_with(cfg, "car")
    outside_sql(cfg.db, "DELETE FROM classes WHERE idx = ?", (gap,))
    before = class_rows(store)
    monkeypatch.setattr(Store, "class_numbering_problem", lambda self: None)   # 앞의 확인은 빈 자리가 생기기 전에 봤다
    with pytest.raises(RuntimeError, match=f"^시드 COCO 를 넣지 않았습니다 — .*빈 번호 {gap}"):
        ingest(cfg, store)
    assert class_rows(store) == before and table_rows(store) == (0, 0)


def test_seed_coco_stops_when_its_number_now_names_another_class(cfg, store, monkeypatch):
    """번호를 이은 뒤 쓰기 전에 다른 프로세스가 맨 끝 클래스를 지우고 **새 클래스까지 더하면** 번호는 다시 있어, 번호만 보는 확인을
    지나 그 시드 박스가 새 클래스(helmet)로 승인됐다(2026-12-05 264755c 독립 검증 B3·D1). 이제 이름까지 보고 한 장도 안 넣는다."""
    import pytest

    from autolabel.ingest import ingest
    from autolabel.store import Store
    from helpers import CLASSES

    last = len(CLASSES)
    store.set_classes([*CLASSES, "oops"])
    seed_with(cfg, "oops")
    real = Store.ingest_batch
    fired = []

    def swapped_first(self, items, **kw):                                   # 다시 들어오면 그대로 넘긴다(tests/CLAUDE.md)
        if not fired:
            fired.append(True)
            other = Store(cfg.db)                                           # 다른 프로세스
            other.remove_last_class(last, "oops")
            assert other.add_class("helmet") == last
        return real(self, items, **kw)

    monkeypatch.setattr(Store, "ingest_batch", swapped_first)
    with pytest.raises(RuntimeError, match=f"시드 COCO 를 넣는 사이 클래스 목록이 바뀌었습니다 — 번호 {last} 의 이름이"):
        ingest(cfg, store)
    assert fired and table_rows(store) == (0, 0) and store.get_classes() == [*CLASSES, "helmet"]


def test_every_seed_batch_is_checked_not_just_the_last(cfg, store, monkeypatch):
    """시드 COCO 는 `_BATCH` 장마다 넣는다 — 그 중간 묶음도 클래스 확인을 거친다. 중간 묶음만 확인 없이 넣어도(고치기 전의 인자)
    전체 테스트가 통과했다(시험 시드가 다 500장 아래, 2026-12-05 264755c 독립 검증 B4·D3 — 돌연변이 I1)."""
    import pytest

    from autolabel import ingest as ing
    from autolabel.store import Store
    from helpers import CLASSES

    last = len(CLASSES)
    store.set_classes([*CLASSES, "oops"])
    seed_with(cfg, "oops", n=2)
    monkeypatch.setattr(ing, "_BATCH", 1)                                   # 한 장마다 넣는다 — 둘 다 중간 묶음
    real = Store.ingest_batch
    fired = []

    def removed_first(self, items, **kw):
        if not fired:
            fired.append(True)
            Store(cfg.db).remove_last_class(last, "oops")                  # 첫 묶음을 쓰기 전 — 다른 프로세스의 지우기
        return real(self, items, **kw)

    monkeypatch.setattr(Store, "ingest_batch", removed_first)
    with pytest.raises(RuntimeError, match=f"시드 COCO 를 넣는 사이 클래스 목록이 바뀌었습니다 — 번호 {last}.*시드 1장"):
        ing.ingest(cfg, store)
    assert fired and table_rows(store) == (0, 0)


# ----------------------------------------------------------------- 77be829 독립 검증 (2026-12-05)


def seed_folder(cfg, files: dict[str, tuple[int, int, int] | str | None], category: str = "vest"):
    """시드 폴더를 손으로 — files 는 {이름: 색(새 그림) | 다른 이름(그 그림의 바이트 사본) | None(JSON 에만 있고 파일 없음)}. 장마다
    category 박스 하나. seed_coco 로 건다."""
    import shutil

    seed = cfg.db.parent / "seed_gap"
    (seed / "images").mkdir(parents=True)
    (seed / "coco").mkdir()
    for name, what in files.items():
        if isinstance(what, tuple):
            Image.new("RGB", (10, 10), what).save(seed / "images" / name)
    for name, what in files.items():
        if isinstance(what, str):
            shutil.copyfile(seed / "images" / what, seed / "images" / name)
    names = list(files)
    (seed / "coco" / "train_annotations.json").write_text(json.dumps(
        {"images": [{"id": k + 1, "file_name": name, "width": 10, "height": 10} for k, name in enumerate(names)],
         "annotations": [{"id": k + 1, "image_id": k + 1, "category_id": 1, "bbox": [1, 1, 4, 4]} for k in range(len(names))],
         "categories": [{"id": 1, "name": category}]}), encoding="utf-8")
    cfg.raw["data"]["seed_coco"] = str(seed)
    return seed


def test_a_gap_does_not_stop_the_scan_for_a_seed_copy_that_never_goes_in(cfg, store):
    """빈 자리가 있을 때 '넣을 새 시드' 를 경로로만 세어, 이미 넣은 시드와 바이트가 같은 사본(로보플로 재내보내기 — 넣는 길에서는 중복으로
    늘 빠진다) 하나 때문에 빈 자리가 있는 동안 모든 스캔이 멈추고 같은 스캔의 미라벨 이미지도 못 넣었다 — '맞춘 뒤 다시 스캔하면
    넣습니다' 도 틀렸다(2026-12-05 77be829 독립 검증 gap-1). 이제 넣는 길처럼 중복을 거르고, 그 사본은 중복으로 알린다."""
    from autolabel.workbatch import ingest_as_batch
    from helpers import CLASSES

    last = len(CLASSES)
    store.set_classes([*CLASSES, "oops", "vest"])
    seed = seed_folder(cfg, {"s.jpg": (30, 30, 200), "s.rf.abc.jpg": "s.jpg"})
    first = ingest_as_batch(cfg, store, "scan")                             # 빈 자리가 생기기 전 — 사본은 중복으로 빠진다
    assert table_rows(store) == (1, 1) and [d["path"] for d in first.duplicates] == [str((seed / "images" / "s.rf.abc.jpg").resolve())]
    outside_sql(cfg.db, "DELETE FROM classes WHERE idx = ?", (last,))
    before = class_rows(store)
    cfg.unlabeled.mkdir(parents=True, exist_ok=True)
    Image.new("RGB", (10, 10), (120, 10, 60)).save(cfg.unlabeled / "u1.jpg")
    report = ingest_as_batch(cfg, store, "scan")
    assert report.unlabeled_images == 1 and table_rows(store) == (2, 1) and class_rows(store) == before
    assert [d["path"] for d in report.duplicates] == [str((seed / "images" / "s.rf.abc.jpg").resolve())]
    assert report.seed_images == 1 and report.seed_already == 1


def test_a_gap_scan_still_reports_the_seed_folder(cfg, store):
    """빈 자리로 시드를 넣지 않는 스캔의 요약에서 COCO 줄과 'JSON 에 있으나 파일이 없는 이미지' 경고(tools/prune_seed_json.py 를 돌리라는
    신호)가 사라졌다(2026-12-05 77be829 독립 검증 gap-4). 시드 장수도 본다 — 셈을 빼도 테스트가 통과해 요약이 '신규 -1장' 이 될 수
    있었다(같은 검증 gap-5)."""
    from autolabel.workbatch import ingest_as_batch
    from helpers import CLASSES

    last = len(CLASSES)
    store.set_classes([*CLASSES, "oops", "vest"])
    seed_folder(cfg, {"s.jpg": (30, 30, 200), "gone.jpg": None})
    first = ingest_as_batch(cfg, store, "scan")
    outside_sql(cfg.db, "DELETE FROM classes WHERE idx = ?", (last,))
    report = ingest_as_batch(cfg, store, "scan")
    assert (report.seed_images, report.seed_already, report.seed_boxes) == (1, 1, 0)
    text = report.summary()
    assert "COCO 파일 1개에서 이미지 1장" in text and "JSON 에 있으나 파일이 없는 이미지 1장 (예: ['gone.jpg'])" in text, text
    assert "시드 이미지        : 1장  (신규 0장 / 박스 0개, 기존 1장)" in text, text
    assert report.coco.summary() == first.coco.summary()                   # 넣는 길과 같은 COCO 줄(3988424 독립 검증 seed-4)


def test_seed_coco_checks_the_names_it_mapped_not_the_names_at_the_write(cfg, store, monkeypatch):
    """시드 박스의 번호는 읽어 둔 목록으로 잇는다 — 넣는 트랜잭션이 확인하는 이름도 **그때 읽은 것**이어야 한다. 그 사이(중복 검사가 DB
    이미지 색인을 만들고 해시를 재는 동안) 다른 프로세스가 빈 'oops' 를 지우고 'helmet' 을 더하면 'oops' 시드 박스가 helmet 으로 승인될
    뻔했다 — 넣기 직전에 이름을 다시 읽게 바꿔도 테스트가 다 통과했다(바꾸기를 넣는 함수 안에서만 일으켰다, 2026-12-05 77be829 독립
    검증 gap-2). 대역은 클래스(`_DupGuard`)에 걸고 다시 들어오면 그대로 넘긴다."""
    import pytest

    from autolabel import ingest as ing
    from autolabel.store import Store
    from helpers import CLASSES

    last = len(CLASSES)
    store.set_classes([*CLASSES, "oops"])
    seed_with(cfg, "oops")
    real = ing._DupGuard.blocked
    fired = []

    def swapped_first(self, path, boxes=None):
        if not fired:
            fired.append(True)
            other = Store(cfg.db)                                           # 다른 프로세스 — 번호를 이은 뒤·넣기 전
            other.remove_last_class(last, "oops")
            assert other.add_class("helmet") == last
        return real(self, path, boxes)

    monkeypatch.setattr(ing._DupGuard, "blocked", swapped_first)
    with pytest.raises(RuntimeError, match=f"시드 COCO 를 넣는 사이 클래스 목록이 바뀌었습니다 — 번호 {last} 의 이름이"):
        ing.ingest(cfg, store)
    assert fired and table_rows(store) == (0, 0) and store.get_classes() == [*CLASSES, "helmet"]


def test_seed_coco_is_not_mapped_when_the_config_classes_is_not_a_list(cfg, store):
    """설정의 classes 가 목록이 아니면(숫자) 시드 COCO 넣기가 TypeError 로 스캔을 멈췄고, 글자면 한 글자씩 클래스 이름으로 읽어 DB 의 앞
    번호를 덮었다(2026-12-05 77be829 독립 검증 server-3). 이제 무엇으로 이을지 모르니 넣을 새 시드가 있으면 그 까닭으로 멈추고(아무것도
    안 넣고 안 바꾼다), 다 넣은 시드뿐이면 미라벨만 넣는다."""
    import pytest

    from autolabel.workbatch import ingest_as_batch
    from helpers import CLASSES

    seed_with(cfg, "car")
    for bad in (5, "abc"):
        cfg.raw["classes"] = bad
        with pytest.raises(RuntimeError, match=r"시드 COCO 를 넣지 않았습니다 — 설정 파일\(config.yaml\)의 classes 가 목록이 "
                                               r"아닙니다.*넣을 새 시드 1장"):
            ingest_as_batch(cfg, store, "scan")
        assert table_rows(store) == (0, 0) and store.get_classes() == CLASSES, bad
    cfg.raw["classes"] = list(CLASSES)
    ingest_as_batch(cfg, store, "scan")
    assert table_rows(store) == (1, 1)
    cfg.raw["classes"] = "abc"
    cfg.unlabeled.mkdir(parents=True, exist_ok=True)
    Image.new("RGB", (10, 10), (120, 10, 60)).save(cfg.unlabeled / "u1.jpg")
    report = ingest_as_batch(cfg, store, "scan")
    assert report.unlabeled_images == 1 and report.seed_already == 1 and table_rows(store) == (2, 1)
    assert store.get_classes() == CLASSES


# ----------------------------------------------------------------- 3988424 독립 검증 (2026-12-05)


def seed_raw(cfg, names: list[str], annotations: list[dict], categories: list[dict], missing: tuple[str, ...] = ()):
    """시드 폴더를 JSON 그대로 — names 의 그림을 장마다 다른 색으로 만들고(missing 은 JSON 에만 있고 파일 없음), 주석·카테고리는 받은
    그대로 적는다. seed_coco 로 건다."""
    seed = cfg.db.parent / "seed_raw"
    (seed / "images").mkdir(parents=True)
    (seed / "coco").mkdir()
    for k, name in enumerate(names):
        if name not in missing:
            Image.new("RGB", (10, 10), (30 + 50 * k, 90, 200)).save(seed / "images" / name)
    (seed / "coco" / "train_annotations.json").write_text(json.dumps(
        {"images": [{"id": k + 1, "file_name": name, "width": 10, "height": 10} for k, name in enumerate(names)],
         "annotations": annotations, "categories": categories}), encoding="utf-8")
    cfg.raw["data"]["seed_coco"] = str(seed)
    return seed


VEST_AND_PED = [{"id": 1, "name": "vest"}, {"id": 2, "name": "pedestrian"}]


@pytest.mark.parametrize("bad", ["empty", "missing", "null"])
@pytest.mark.parametrize("why", ["gap", "not-list"])
def test_a_scan_that_cannot_map_the_seed_does_not_read_boxes_it_would_drop(cfg, store, why, bad):
    """번호를 이을 수 없어 시드를 넣지 않는 스캔(번호의 빈 자리·이름 목록이 아닌 classes)이 보고를 채우려 **모든** 카테고리의 bbox 를
    읽어, 넣는 길에서는 좌표를 읽기 전에 버리는 카테고리(pedestrian)의 bbox 가 [] 거나 없거나 null 이면 이미 다 넣은 시드 폴더인데도
    스캔이 파이썬 예외로 멈췄다 — 같은 스캔의 미라벨 이미지도 못 넣었다(2026-12-05 3988424 독립 검증 seed-1). 이제 넣는 길처럼 버린다."""
    from autolabel.workbatch import ingest_as_batch
    from helpers import CLASSES

    last = len(CLASSES)
    store.set_classes([*CLASSES, "oops", "vest"])
    ped = {"id": 2, "image_id": 1, "category_id": 2}
    if bad != "missing":
        ped["bbox"] = [] if bad == "empty" else None
    seed_raw(cfg, ["s.jpg"], [{"id": 1, "image_id": 1, "category_id": 1, "bbox": [1, 1, 4, 4]}, ped], VEST_AND_PED)
    first = ingest_as_batch(cfg, store, "scan")                             # 넣는 길 — pedestrian 은 좌표를 읽기 전에 버린다
    assert table_rows(store) == (1, 1) and first.coco.unknown_categories == {"pedestrian": 1}
    if why == "gap":
        outside_sql(cfg.db, "DELETE FROM classes WHERE idx = ?", (last,))
    else:
        cfg.raw["classes"] = 5
    cfg.unlabeled.mkdir(parents=True, exist_ok=True)
    Image.new("RGB", (10, 10), (120, 10, 60)).save(cfg.unlabeled / "u1.jpg")
    report = ingest_as_batch(cfg, store, "scan")
    assert report.unlabeled_images == 1 and report.seed_already == 1 and table_rows(store) == (2, 1)
    assert report.coco.summary() == first.coco.summary()


def test_a_scan_that_cannot_map_the_seed_reports_it_like_the_insert_path(cfg, store):
    """번호를 이을 수 없어 시드를 넣지 않는 스캔의 COCO 줄이 넣는 길과 달랐다 — 버리는 카테고리의 박스까지 '박스 N개' 로 세고 '클래스
    목록에 없어 버린 카테고리' 줄이 빠졌으며, 버리는 카테고리의 크기 0 박스를 '크기가 0 이라 버린 박스' 로 알렸다(2026-12-05 3988424
    독립 검증 seed-4). 이제 같은 시드 폴더면 빈 자리일 때도·classes 가 이름 목록이 아닐 때도 넣는 길과 같은 줄이다."""
    from autolabel.workbatch import ingest_as_batch
    from helpers import CLASSES

    last = len(CLASSES)
    store.set_classes([*CLASSES, "oops", "vest"])
    seed_raw(cfg, ["s.jpg", "gone.jpg"],
             [{"id": 1, "image_id": 1, "category_id": 1, "bbox": [1, 1, 4, 4]},
              {"id": 2, "image_id": 1, "category_id": 2, "bbox": [5, 5, 3, 3]},
              {"id": 3, "image_id": 1, "category_id": 2, "bbox": [2, 2, 0, 3]}],          # 크기 0 — 넣는 길은 좌표를 읽기 전에 버린다
             VEST_AND_PED, missing=("gone.jpg",))
    want = ingest_as_batch(cfg, store, "scan").coco.summary()
    assert want.splitlines() == ["COCO 파일 1개에서 이미지 1장 / 박스 1개", "  클래스 목록에 없어 버린 카테고리: pedestrian(2)",
                                 "  JSON 에 있으나 파일이 없는 이미지 1장 (예: ['gone.jpg'])"], want
    outside_sql(cfg.db, "DELETE FROM classes WHERE idx = ?", (last,))
    assert ingest_as_batch(cfg, store, "scan").coco.summary() == want
    cfg.raw["classes"] = "abc"
    assert ingest_as_batch(cfg, store, "scan").coco.summary() == want
    assert table_rows(store) == (1, 1)


@pytest.mark.parametrize("bad", [None, False, {"name": "car"}, "  ", 5])
def test_config_class_items_that_are_not_names_are_not_used(cfg, store, capsys, bad):
    """설정의 classes 는 목록이어도 항목이 이름이 아닐 수 있다 — YAML 은 빈 '-' 줄을 None, '- no' 를 거짓, '- name: car' 를 사전, '- 5' 를
    수로 읽는다. 맨 위가 목록인지만 봐서 항목을 str() 로 바꿔 'None'·'False' 같은 이름으로 읽었고, 폴더 스캔·시드 넣기가 DB 의 그 번호
    (cone) 이름을 그것으로 덮었다(2026-12-05 3988424 독립 검증 seed-2). 이제 목록이 아닐 때처럼 어디서도 쓰지 않고 몇 번째 항목인지와
    고칠 것을 말한다."""
    from autolabel import ingest
    from autolabel.workbatch import ingest_as_batch
    from helpers import CLASSES

    n = len(CLASSES)
    cfg.raw["classes"] = [*CLASSES[:-1], bad]
    assert ingest.config_classes(cfg) is None
    assert ingest.discover_classes(cfg, store) == CLASSES
    out = capsys.readouterr().out
    assert f"[경고] 클래스 목록을 쓰지 않았습니다 — 설정 파일(config.yaml)의 classes 의 {n}번째 항목이" in out, out
    seed_with(cfg, "car")
    with pytest.raises(RuntimeError, match=f"시드 COCO 를 넣지 않았습니다 — .*classes 의 {n}번째 항목이.*넣을 새 시드 1장"):
        ingest_as_batch(cfg, store, "scan")
    (line,) = ingest.heal_config_classes(cfg, store)
    assert f"classes 의 {n}번째 항목이" in line and "따옴표로 감싸세요" in line, line
    assert store.get_classes() == CLASSES and table_rows(store) == (0, 0)


@pytest.mark.parametrize("kind", ["capture", "upload"])
def test_only_the_folder_scan_renames_db_classes_for_the_seed(cfg, store, kind):
    """시드 COCO 를 이으려 설정의 classes 를 DB 에 쓰면 같은 번호의 다른 이름을 설정의 이름으로 덮는다 — 그것은 폴더 스캔의 일인데(서버를
    켤 때의 경고와 README 가 그렇게 안내한다), seed_coco 가 적혀 있으면 넣을 시드가 없어도(폴더가 없어도) 영상 캡처·이미지 넣기가 DB 의
    이름을 덮어 그 번호의 박스가 다른 클래스가 됐다(2026-12-05 3988424 독립 검증 seed-3). 이제 영상 캡처·이미지 넣기는 덮지 않고, 그때
    넣을 새 시드가 있으면 까닭을 말하고 멈춘다(아무것도 안 넣고 안 바꾼다). 폴더 스캔은 그대로 덮는다."""
    from autolabel.workbatch import ingest_as_batch
    from helpers import CLASSES

    conf = [*CLASSES[:2], "sedan", *CLASSES[3:]]                            # 2 번: 설정 sedan · DB car
    cfg.raw["classes"] = conf
    cfg.raw["data"]["seed_coco"] = str(cfg.db.parent / "no_seed_here")    # 적혀 있지만 폴더가 없다(저장소의 config.yaml 처럼)
    cfg.unlabeled.mkdir(parents=True, exist_ok=True)
    u1, u2 = cfg.unlabeled / "u1.jpg", cfg.unlabeled / "u2.jpg"
    Image.new("RGB", (10, 10), (120, 10, 60)).save(u1)
    report = ingest_as_batch(cfg, store, kind, mine=[u1])
    assert report.unlabeled_images == 1 and store.get_classes() == CLASSES and table_rows(store) == (1, 0)
    seed_with(cfg, "car")                                                   # 넣을 새 시드가 생겼다
    Image.new("RGB", (10, 10), (10, 120, 220)).save(u2)
    with pytest.raises(RuntimeError, match="시드 COCO 를 넣지 않았습니다 — 영상 캡처·이미지 넣기는 DB 의 클래스 이름을 바꾸지 "
                                           "않습니다 — .*설정 'sedan' ↔ DB 'car'.*넣을 새 시드 1장"):
        ingest_as_batch(cfg, store, kind, mine=[u2])
    assert store.get_classes() == CLASSES and table_rows(store) == (1, 0)
    ingest_as_batch(cfg, store, "scan")                                     # 폴더 스캔은 설정의 이름으로 덮는다(안내 그대로)
    assert store.get_classes() == conf and table_rows(store) == (3, 0)


# ----------------------------------------------------------------- 5935117 독립 검증 (2026-12-05)


def unlabeled_one(cfg, name: str = "u1.jpg", color=(120, 10, 60)):
    """미라벨 폴더 바로 아래의 작은 그림 하나(장마다 색을 달리 줄 것 — 바이트가 같으면 중복으로 빠진다)."""
    cfg.unlabeled.mkdir(parents=True, exist_ok=True)
    path = cfg.unlabeled / name
    Image.new("RGB", (10, 10), color).save(path)
    return path


@pytest.mark.parametrize("seeded", ["sedan_and_empty_car", "sedan_only"])
@pytest.mark.parametrize("kind", ["capture", "upload"])
def test_counting_a_seed_it_cannot_map_reads_the_config_names_first(cfg, store, kind, seeded):
    """번호를 이을 수 없어 시드를 넣지 않는 스캔(`_count_coco`)이 '받을 카테고리' 로 칠 목록의 어림(`_seed_count_index`)은 설정의 목록이
    앞 번호를 차지한다 — 영상 캡처·이미지 넣기는 DB 의 이름을 바꾸지 않으니, 설정 2번 'sedan'·DB 2번 'car' 이면 맞춘 뒤 넣는 길이 쓸
    이름은 'sedan' 이다. 그 부분을 빼고 DB 의 이름만으로 어림해도 전체 테스트가 통과했다(2026-12-05 5935117 독립 검증 seed-1, 돌연변이
    `listed = []`) — 그러면 넣는 길이 좌표를 읽기 전에 버리는 'car' 의 빈 bbox 를 읽다 ValueError 로 넣기 전체가 멈췄고(미라벨도 못
    넣음), 'sedan' 박스는 '버린 카테고리' 로 셌다. 이제 그때도 넣는 길과 같은 COCO 줄이다."""
    from autolabel.workbatch import ingest_as_batch
    from helpers import CLASSES

    conf = [*CLASSES[:2], "sedan", *CLASSES[3:]]
    cfg.raw["classes"] = conf
    store.set_classes(conf)                                                 # 시드를 넣을 때는 2번이 sedan 이었다
    anns = [{"id": 1, "image_id": 1, "category_id": 1, "bbox": [1, 1, 4, 4]}]
    cats = [{"id": 1, "name": "sedan"}]
    if seeded == "sedan_and_empty_car":
        anns.append({"id": 2, "image_id": 1, "category_id": 2, "bbox": []})     # 넣는 길은 car 를 좌표를 읽기 전에 버린다
        cats.append({"id": 2, "name": "car"})
    seed_raw(cfg, ["s.jpg"], anns, cats)
    want = ingest_as_batch(cfg, store, "scan").coco.summary()
    assert want.splitlines()[0] == "COCO 파일 1개에서 이미지 1장 / 박스 1개" and table_rows(store) == (1, 1), want
    outside_sql(cfg.db, "UPDATE classes SET name = 'car' WHERE idx = 2")    # 앱 밖에서 DB 2번만 car 로 — 설정은 sedan 그대로
    u1 = unlabeled_one(cfg)
    report = ingest_as_batch(cfg, store, kind, mine=[u1])
    assert report.unlabeled_images == 1 and report.seed_already == 1 and table_rows(store) == (2, 1)
    assert report.coco.summary() == want
    assert store.get_classes() == CLASSES                                   # 영상 캡처·이미지 넣기는 이름을 바꾸지 않는다


@pytest.mark.parametrize("extra", ["car", "Car", "car ", " CAR"])
def test_a_config_list_naming_a_class_twice_is_not_used(cfg, store, capsys, extra):
    """설정의 classes 에 같은 이름이 두 번이면(글자 그대로든, 대소문자·앞뒤 빈칸만 다르든) 이름 목록이 아니다. 글자 그대로면 그 목록을
    DB 에 쓰다 UNIQUE 로 실패해 영상 캡처·이미지 넣기·폴더 스캔이 시드가 없어도 미라벨 이미지까지 한 장도 못 넣었고(2026-12-05 5935117
    독립 검증 seed-3), 대소문자·빈칸만 다르면 켤 때의 맞추기가 'Car' 를 DB 뒤에 붙여 그 뒤 시드와 자동 라벨링의 car 박스가 새 번호로
    갈렸다(seed-4 — 이름은 대소문자·빈칸 없이 견주어 잇는다). 이제 어디서도 쓰지 않고 두 이름을 말한다. 넣을 새 시드가 있을 때만 멈춘다."""
    from autolabel import ingest
    from autolabel.classmap import build_class_map
    from autolabel.workbatch import ingest_as_batch
    from helpers import CLASSES

    n = len(CLASSES)
    cfg.raw["classes"] = [*CLASSES, extra]
    cfg.raw["data"]["seed_coco"] = str(cfg.db.parent / "no_seed_here")    # 적혀 있지만 폴더가 없다(저장소의 config.yaml 처럼)
    for k, kind in enumerate(("capture", "upload", "scan")):
        u = unlabeled_one(cfg, f"u{k}.jpg", (120, 10 + 60 * k, 60))
        report = ingest_as_batch(cfg, store, kind, mine=None if kind == "scan" else [u])
        assert report.unlabeled_images == k + 1 and table_rows(store) == (k + 1, 0), kind
        assert store.get_classes() == CLASSES, kind                         # 두 번째 이름을 DB 뒤에 붙이지 않는다
    problem = ingest.classes_problem(cfg)
    assert ingest.heal_config_classes(cfg, store) == [f"[경고] {problem} — 고칠 때까지 설정과 DB 의 클래스를 맞추지 않습니다"]
    assert store.get_classes() == CLASSES and not cfg.classes_txt.exists()
    assert problem.startswith(f"설정 파일(config.yaml)의 classes 에 같은 이름이 두 번 이상 있습니다(3번째 'car' = {n + 1}번째 "
                              f"{extra!r})") and "원래 이름으로 되돌리세요" in problem, problem
    assert ingest.config_classes(cfg) is None
    assert ingest.discover_classes(cfg, store) == CLASSES
    assert f"[경고] 클래스 목록을 쓰지 않았습니다 — {problem}" in capsys.readouterr().out
    seed_with(cfg, "car")                                                   # 넣을 새 시드 — 무엇으로 이을지 모르니 멈춘다
    with pytest.raises(RuntimeError, match="시드 COCO 를 넣지 않았습니다 — 설정 파일\\(config.yaml\\)의 classes 에 같은 이름이 두 번 "
                                           "이상 있습니다.*넣을 새 시드 1장"):
        ingest_as_batch(cfg, store, "scan")
    assert store.get_classes() == CLASSES and table_rows(store) == (3, 0)
    assert build_class_map({0: "car"}, store.get_classes()) == {0: CLASSES.index("car")}    # 자동 라벨링의 car 도 그대로 2번


@pytest.mark.parametrize("where", ["middle", "last"])
def test_the_same_name_advice_keeps_every_class_number(cfg, store, capsys, where):
    """같은 이름이 두 번인 설정의 classes 를 고치는 법은 겹친 이름이 목록의 어디에 있든 맞아야 한다 — 전에는 'DB 의 클래스 목록과 같은
    자리의 줄을 남기고 다른 줄을 지웁니다' 라고 해, 5번째 줄(bus)을 'car' 로 잘못 적고 끝에 vest 를 더한 사람이 그대로 5번째 줄을 지우면
    그 뒤 클래스가 한 칸씩 당겨진 목록이 검사를 지나 폴더 스캔이 DB 의 bus(4)를 truck 으로 … cone(9)을 vest 로 경고 없이 바꿨다
    (2026-12-05 0937f1a 독립 재검증 cc-1). 이제 잘못 적은 이름을 원래 이름(같은 자리의 DB 클래스)으로 되돌리라 하고, 지워도 되는 것은 맨
    끝 이름뿐이라고 한다 — 그대로 고친 목록은 DB 의 번호를 하나도 옮기지 않는다."""
    from autolabel import ingest
    from helpers import CLASSES

    conf = list(CLASSES)
    if where == "middle":
        conf[4] = "car"                                                     # 5번째(bus)를 car 로 잘못 적었다
    conf.append("vest" if where == "middle" else "car")                    # 끝에 붙인 새 클래스 — last 는 그것을 car 로 잘못 적었다
    cfg.raw["classes"] = conf
    (line,) = ingest.heal_config_classes(cfg, store)
    assert f"(3번째 'car' = {5 if where == 'middle' else len(conf)}번째 'car')" in line, line
    for words in ("잘못 적은 이름을 원래 이름으로 되돌리세요", "원래 이름은 같은 자리의 DB 클래스", "검수 화면 클래스 칸",
                  "지워도 되는 것은 맨 끝 이름뿐입니다", "가운데 이름을 지우면 그 뒤 클래스의 번호가 하나씩 당겨져 박스가 다른 클래스를 가리킵니다"):
        assert words in line, (words, line)
    assert "지웁니다" not in line and "한 줄만 남기세요" not in line, line
    if where == "middle":
        conf[4] = store.get_classes()[4]                                    # 안내대로 — 같은 자리의 DB 클래스(bus)로 되돌린다
    else:
        conf.pop()                                                          # 맨 끝 이름은 지워도 된다
    cfg.raw["classes"] = conf
    ingest.discover_classes(cfg, store)                                     # 폴더 스캔의 목록 쓰기
    assert "[경고]" not in capsys.readouterr().out
    assert class_rows(store) == list(enumerate([*CLASSES, "vest"] if where == "middle" else CLASSES))


def test_a_config_name_differing_only_in_case_from_a_kept_db_class_is_not_written(cfg, store, capsys):
    """설정의 이름이 목록보다 뒤라 그대로 두는 DB 클래스와 대소문자·앞뒤 빈칸만 달라도 쓰지 않는다 — 화면에서 더한 'Van'(10)이 있는 DB 에
    설정의 5번째를 'van' 으로 바꾼 폴더 스캔이 'van'(4)·'Van'(10)을 함께 두어(UNIQUE 는 글자 그대로라 막지 않는다) 자동 라벨링의 van
    예측과 시드의 van 카테고리가 뒤의 번호(10)로 갔다(2026-12-05 0937f1a 독립 재검증 cc-2 — 이름은 대소문자·앞뒤 빈칸 없이 견주어
    잇는다: `classmap.norm`). 이제 그 목록은 쓰지 않고 겹치는 두 이름과 DB 의 번호를 말한다."""
    from autolabel import ingest
    from helpers import CLASSES

    store.set_classes([*CLASSES, "Van"])
    conf = list(CLASSES)
    conf[4] = "van"
    cfg.raw["classes"] = conf
    assert ingest.discover_classes(cfg, store) == [*CLASSES, "Van"]
    out = capsys.readouterr().out
    assert ("[경고] 클래스 목록을 쓰지 않았습니다(설정 파일(config.yaml)의 classes 를 DB 에 맞추지 않음) — 쓰려는 클래스 목록의 5번째 "
            "'van' 이 DB 에는 번호 10 로 있습니다('Van' — 대소문자·앞뒤 빈칸만 달라도 같은 이름으로 읽힙니다.") in out, out
    assert class_rows(store) == list(enumerate([*CLASSES, "Van"]))


@pytest.mark.parametrize("extra", ["car", "Car", "CAR"])
def test_a_classes_txt_naming_a_class_twice_is_not_written(cfg, store, capsys, extra):
    """설정의 classes 가 비어 폴더 스캔이 classes.txt 의 이름을 쓸 때도 끝에 더한 이름이 DB 의 클래스와 같으면(대소문자만 달라도) 쓰지
    않는다 — 전에는 그대로 써, 끝에 'Car' 를 더한 classes.txt 면 DB 에 'car'(2)·'Car'(10)가 함께 들어 자동 라벨링의 car 예측이 새
    'Car' 로 저장됐다(2026-12-05 0937f1a 독립 재검증 cc-2). 이제 DB 에 쓰는 마지막 관문(`store._name_clash`)이 막아 그 파일과 두 이름·DB
    의 번호를 말하고 DB 는 그대로 둔다(스캔은 계속한다). 고칠 것은 설정의 같은 이름 글과 한 글이다(`SAME_NAME_FIX` — 줄을 지우라고 하지
    않는다)."""
    from autolabel import ingest
    from autolabel.classmap import build_class_map
    from autolabel.store import SAME_NAME_FIX
    from helpers import CLASSES

    cfg.raw["classes"] = []
    cfg.classes_txt.write_text("\n".join([*CLASSES, extra]) + "\n", encoding="utf-8")
    assert ingest.discover_classes(cfg, store) == CLASSES
    out = capsys.readouterr().out
    same = "" if extra == "car" else f" — 'car'·'{extra}' 은 대소문자·앞뒤 빈칸만 달라 같은 이름으로 읽힙니다"
    assert (f"[경고] 클래스 목록을 쓰지 않았습니다({cfg.classes_txt} 를 DB 에 맞추지 않음) — 쓰려는 클래스 목록에 '{extra}' 이 두 번 "
            f"있습니다(3번째·11번째 — DB 에서는 번호 2{same}) — 클래스 이름은 하나씩이어야 합니다. {SAME_NAME_FIX}") in out, out
    assert class_rows(store) == list(enumerate(CLASSES))
    assert build_class_map({0: "car"}, store.get_classes()) == {0: CLASSES.index("car")}    # 자동 라벨링의 car 는 그대로 2번


def test_a_classes_txt_mirroring_an_old_same_name_pair_scans_quietly(cfg, store, capsys):
    """DB 에 예전 판·앱 밖이 남긴 같은 이름 둘('car'(2)·'Car'(10))이 이미 있으면 앱이 DB 를 옮겨 적은 classes.txt 도 그 둘을 담는다 — 그
    목록을 DB 를 모르는 같은 이름 검사로 먼저 거르면 폴더 스캔마다 따를 수 없는 경고('원래 이름으로 되돌리세요' — 두 이름 다 이미 그
    자리의 DB 이름이다)가 뜨고 끝에 더한 클래스도 붙지 않는다(2026-12-05 0937f1a 독립 재검증 cc-2 의 리뷰 R2). 그래서 마지막 관문만
    거르고, 그 관문은 이 쓰기가 만들지 않는 겹침을 막지 않는다 — 같은 목록은 말없이 지나가고 끝에 더한 클래스는 붙는다."""
    from autolabel import ingest
    from autolabel.config import write_classes_txt
    from helpers import CLASSES

    cfg.raw["classes"] = []
    outside_sql(cfg.db, "INSERT INTO classes(idx, name) VALUES (?, 'Car')", (len(CLASSES),))   # 예전 판이 남긴 겹침
    old = [*CLASSES, "Car"]
    assert write_classes_txt(cfg, store.get_classes()) is None                 # 앱이 DB 를 옮겨 적는 그대로
    for _scan in range(2):
        assert ingest.discover_classes(cfg, store) == old
        assert capsys.readouterr().out == ""
    cfg.classes_txt.write_text(cfg.classes_txt.read_text(encoding="utf-8") + "vest\n", encoding="utf-8")    # 끝에 클래스를 더했다
    assert ingest.discover_classes(cfg, store) == [*old, "vest"]
    assert capsys.readouterr().out == ""
    assert class_rows(store) == list(enumerate([*old, "vest"]))


@pytest.mark.parametrize("kind", ["capture", "upload", "scan"])
def test_a_config_list_with_a_middle_class_removed_does_not_stop_the_ingest(cfg, store, capsys, kind):
    """설정에서 가운데 클래스(bus)를 지운 9개 목록이면 DB 의 뒤쪽 이름(cone, 9번)이 설정의 앞 번호(8번)에 온다 — 뒤의 클래스를 그대로 두는
    목록 쓰기(`set_classes`)가 같은 이름을 또 넣다 UNIQUE 로 실패해, 폴더 스캔이 시드가 없어도 미라벨 이미지까지 한 장도 못 넣었다
    (2026-12-05 5935117 독립 검증 seed-3 — 영상 캡처가 '설정이 맞을 때만' 권하는 바로 그 폴더 스캔이다). 이제 그 목록은 쓰지 않고(어느
    넣기든 — 그대로 쓰면 그 뒤 클래스의 번호가 옮겨 간다) 겹치는 이름과 DB 의 번호를 말한다. 넣을 새 시드가 있을 때만 멈춘다."""
    from autolabel import ingest
    from autolabel.workbatch import ingest_as_batch
    from helpers import CLASSES

    nine = [c for c in CLASSES if c != "bus"]
    cfg.raw["classes"] = nine
    clash = "쓰려는 클래스 목록의 9번째 'cone' 이 DB 에는 번호 9 로 있습니다"
    assert ingest.discover_classes(cfg, store) == CLASSES                   # 시드 폴더 없이(seed_images) — 폴더 스캔의 목록 쓰기
    out = capsys.readouterr().out
    assert "[경고] 클래스 목록을 쓰지 않았습니다(설정 파일(config.yaml)의 classes 를 DB 에 맞추지 않음) — " + clash in out, out
    assert "순서를 바꾸면 그 뒤 클래스의 번호가 옮겨 가" in out, out
    cfg.raw["data"]["seed_coco"] = str(cfg.db.parent / "no_seed_here")    # 적혀 있지만 폴더가 없다 — 시드를 이으려 목록을 쓴다
    u1 = unlabeled_one(cfg)
    mine = None if kind == "scan" else [u1]
    report = ingest_as_batch(cfg, store, kind, mine=mine)
    assert report.unlabeled_images == 1 and table_rows(store) == (1, 0)
    assert class_rows(store) == list(enumerate(CLASSES))
    seed_with(cfg, "car")                                                   # 넣을 새 시드가 생기면 그 까닭으로 멈춘다
    with pytest.raises(RuntimeError, match=f"시드 COCO 를 넣지 않았습니다 — {clash}.*넣을 새 시드 1장"):
        ingest_as_batch(cfg, store, kind, mine=mine)
    assert class_rows(store) == list(enumerate(CLASSES)) and table_rows(store) == (1, 0)


@pytest.mark.parametrize("problem", ["clash", "gap"])
@pytest.mark.parametrize("source", ["config", "classes_txt"])
def test_the_class_write_warning_names_the_file_it_read(cfg, store, capsys, source, problem):
    """폴더 스캔이 클래스 목록을 쓰지 못한 경고(`_write_listed`)는 그 목록을 읽은 파일을 가리킨다 — 전에는 classes.txt 에서 읽은 목록도
    '설정의 classes 를 DB 에 맞추지 않음' 이라고 해, 비어 있는 설정의 classes 를 찾게 했다(2026-12-05 0937f1a 독립 재검증 cc-3). 이름이
    그대로 둘 DB 의 뒤쪽 클래스와 겹친 때(`ClassNameClash`)도, 번호에 빈 자리가 있는 때(`ClassNumbering`)도 같다."""
    from autolabel import ingest
    from helpers import CLASSES

    if problem == "clash":
        names = [c for c in CLASSES if c != "bus"]                          # 가운데 클래스를 지웠다 — cone 이 9번째로 온다
        why = "쓰려는 클래스 목록의 9번째 'cone' 이 DB 에는 번호 9 로 있습니다"
    else:
        outside_sql(cfg.db, "DELETE FROM classes WHERE idx = 4")
        names = [*CLASSES, "vest"]
        why = "DB 의 클래스 번호(classes 표의 idx)가 0 부터 빈 자리 없이 이어지지 않습니다(빈 번호 4)"
    before = class_rows(store)
    if source == "config":
        cfg.raw["classes"] = names
        head = "[경고] 클래스 목록을 쓰지 않았습니다(설정 파일(config.yaml)의 classes 를 DB 에 맞추지 않음) — "
    else:
        cfg.raw["classes"] = []
        cfg.classes_txt.write_text("# 클래스 목록\n" + "\n".join(names) + "\n", encoding="utf-8")
        head = f"[경고] 클래스 목록을 쓰지 않았습니다({cfg.classes_txt} 를 DB 에 맞추지 않음) — "
    ingest.discover_classes(cfg, store)
    out = capsys.readouterr().out
    assert head + why in out, out
    assert class_rows(store) == before


@pytest.mark.parametrize("listed", ["bus_removed", "cone_to_vest"])
def test_a_gap_is_reported_before_a_name_clash(cfg, store, capsys, listed):
    """번호에 빈 자리가 있는 DB 에 그대로 둘 뒤쪽 클래스와 겹치는 목록을 쓰려 하면 빈 자리를 먼저 말한다 — `set_classes` 는 빈 자리
    (`ClassNumbering`)를 이름 겹침(`ClassNameClash`)보다 먼저 본다. 겹침 글대로 고친 목록도 DB 의 줄을 하나라도 바꾸거나 더하면 빈
    자리 때문에 다시 막히니 먼저 고칠 것은 빈 자리다. 두 확인의 순서를 바꾼 돌연변이를 잡는 테스트가 없었다(2026-12-05 0937f1a 독립
    재검증 cc-4)."""
    from autolabel import ingest
    from autolabel.store import ClassNumbering
    from helpers import CLASSES

    last = len(CLASSES)
    store.set_classes([*CLASSES, "oops", "vest"])
    outside_sql(cfg.db, "DELETE FROM classes WHERE idx = ?", (last,))      # 앱 밖에서 oops(10)를 지웠다 — vest 는 11 그대로
    before = class_rows(store)
    names = [c for c in CLASSES if c != "bus"] if listed == "bus_removed" else [*CLASSES[:-1], "vest"]
    with pytest.raises(ClassNumbering) as err:                              # 겹침(cone 9·vest 11)보다 빈 자리(10)가 먼저
        store.set_classes(names)
    assert f"빈 번호 {last}" in err.value.problem, err.value.problem
    cfg.raw["classes"] = names
    ingest.discover_classes(cfg, store)
    out = capsys.readouterr().out
    assert f"빈 번호 {last}" in out and "쓰려는 클래스 목록의" not in out, out
    assert class_rows(store) == before


@pytest.mark.parametrize("second", ["car", "Car", " car"])
def test_seed_categories_naming_a_class_twice_stop_with_the_reason(cfg, store, second):
    """설정의 classes 도 DB 의 클래스도 없어 시드 COCO 의 카테고리 이름으로 목록을 정하는데 같은 이름이 두 번이면(합친 데이터셋 — 번호만
    다른 'car' 둘) 그 목록을 DB 에 쓰다 UNIQUE 의 sqlite3.IntegrityError 로 스캔이 죽었고(2026-12-05 5935117 독립 검증 seed-3), 대소문자·
    앞뒤 빈칸만 다르면('car'·'Car') 그대로 DB 에 써 번호를 이을 때 뒤의 것이 이겨 'car' 카테고리의 박스까지 모두 번호 1('Car')로 검수
    없이 승인됐다(2026-12-05 0937f1a 독립 재검증 cc-2). 이제 쓰지 않고 그 json 과 겹친 이름을 말하며 멈춘다(넣을 새 시드가 있으니 —
    아무것도 넣지 않는다). 안내대로 설정에 classes 를 적으면 두 카테고리의 박스가 이름으로 이어져 한 클래스로 들어간다."""
    from autolabel.workbatch import ingest_as_batch

    cfg.raw["classes"] = []
    outside_sql(cfg.db, "DELETE FROM classes")
    seed_raw(cfg, ["s.jpg"], [{"id": 1, "image_id": 1, "category_id": 1, "bbox": [1, 1, 4, 4]},
                              {"id": 2, "image_id": 1, "category_id": 2, "bbox": [5, 5, 3, 3]}],
             [{"id": 1, "name": "car"}, {"id": 2, "name": second}])
    with pytest.raises(RuntimeError) as err:
        ingest_as_batch(cfg, store, "scan")
    msg = str(err.value)
    assert msg.startswith("시드 COCO 를 넣지 않았습니다 — 시드 COCO 카테고리("), msg
    assert (f"train_annotations.json)에 같은 이름이 두 번 이상 있습니다('car' = {second!r}) — 대소문자·앞뒤 빈칸만 다른 것도 같은 "
            "클래스로 읽힙니다. 같은 클래스면 설정 파일(config.yaml)의 classes 에 클래스 목록을 적고") in msg, msg
    assert "다른 클래스면 json 의 카테고리 이름을 서로 다르게 고친 뒤" in msg and "넣을 새 시드 1장" in msg, msg
    assert class_rows(store) == [] and table_rows(store) == (0, 0)
    cfg.raw["classes"] = ["car"]                                            # 안내대로 — 설정에 적으면 카테고리를 이름으로 잇는다
    ingest_as_batch(cfg, store, "scan")
    with store.connect() as con:
        assert sorted(int(r[0]) for r in con.execute("SELECT cls FROM boxes")) == [0, 0]
    assert class_rows(store) == [(0, "car")] and table_rows(store) == (1, 2)


def test_a_coco_seed_is_checked_against_the_picture_it_names(cfg, store):
    """2026-12-18 2차 리뷰 P2-04 — COCO 시드는 JSON 의 width·height 를 그대로 믿었다. 실제 640×480 인 그림을 1280×960 으로 적으면 DB 에
    1280×960 이 들어가고 박스가 절반 크기로 나눠졌으며, 그림이 아닌 파일도 승인됐다. 이제 YOLO 시드처럼 그림의 헤더를 읽어 크기가 다르면
    '넣지 않은 시드', 못 읽으면 '읽지 못한 파일' 로 알린다. EXIF 회전 그림은 회전을 적용한 크기로 적어도 받고, DB 에는 원시 크기를 적는다."""
    from autolabel.ingest import ingest

    seed = cfg.db.parent / "seed_coco_check"
    (seed / "images").mkdir(parents=True)
    Image.new("RGB", (64, 48), (200, 30, 30)).save(seed / "images" / "right.jpg")
    Image.new("RGB", (64, 48), (30, 200, 30)).save(seed / "images" / "wrong.jpg")
    (seed / "images" / "broken.jpg").write_bytes(b"not a picture")
    exif = Image.Exif()
    exif[0x0112] = 6                                   # 90도 회전 — 화면 크기 48×64
    Image.new("RGB", (64, 48), (30, 30, 200)).save(seed / "images" / "turned.jpg", exif=exif)
    images = [
        {"id": 1, "file_name": "right.jpg", "width": 64, "height": 48},
        {"id": 2, "file_name": "wrong.jpg", "width": 1280, "height": 960},
        {"id": 3, "file_name": "broken.jpg", "width": 64, "height": 48},
        {"id": 4, "file_name": "turned.jpg", "width": 48, "height": 64},
    ]
    anns = [{"id": k, "image_id": k, "category_id": 1, "bbox": [4, 4, 16, 16]} for k in range(1, 5)]
    (seed / "_annotations.coco.json").write_text(json.dumps(
        {"images": images, "annotations": anns, "categories": [{"id": 1, "name": "car"}]}), encoding="utf-8")
    cfg.raw["data"]["seed_coco"] = str(seed)

    report = ingest(cfg, store)

    with store.connect() as con:
        got = {r["name"]: (r["status"], r["width"], r["height"]) for r in con.execute("SELECT name, status, width, height FROM images")}
    assert got == {"right.jpg": ("approved", 64, 48), "turned.jpg": ("approved", 64, 48)}
    assert len(report.bad_labels) == 1 and "wrong.jpg" in report.bad_labels[0] and "1280×960" in report.bad_labels[0]
    assert len(report.unreadable) == 1 and report.unreadable[0].startswith("broken.jpg")


@pytest.mark.parametrize("bbox, why", [
    ([4, 4, 0, 16], "넓이가 없습니다"),               # 너비 0
    ([200, 4, 16, 16], "넓이가 없습니다"),            # 통째로 그림 밖(64×48)
    (["a", 4, 16, 16], "숫자 네 개가 아닙니다"),
    ([4, 4, 16], "숫자 네 개가 아닙니다"),
    (None, "숫자 네 개가 아닙니다"),
])
def test_a_coco_seed_whose_box_has_no_area_is_not_approved_as_background(cfg, store, bbox, why):
    """2026-12-18 Gemini 2차 리뷰 — YOLO 시드(P1-04)와 달리 COCO 시드는 넓이 없는 박스·숫자 아닌 좌표를 그 박스만 빼고(또는 파이썬 예외로
    스캔째 멈추고) 넣어, 박스가 그것뿐인 장이 '배경' 으로 승인됐다. 이제 그 장은 넣지 않고 '넣지 않은 시드' 로 알린다 — 같은 JSON 의 다른
    장은 그대로 들어간다. 1e-4 이하의 아주 작은 박스는 전처럼 빼고 센다(dropped_invalid)."""
    from autolabel.ingest import ingest

    seed = cfg.db.parent / "seed_coco_area"
    (seed / "images").mkdir(parents=True)
    Image.new("RGB", (64, 48), (200, 30, 30)).save(seed / "images" / "bad.jpg")
    Image.new("RGB", (64, 48), (30, 200, 30)).save(seed / "images" / "good.jpg")
    images = [{"id": 1, "file_name": "bad.jpg", "width": 64, "height": 48},
              {"id": 2, "file_name": "good.jpg", "width": 64, "height": 48}]
    anns = [{"id": 1, "image_id": 1, "category_id": 1, "bbox": bbox},
            {"id": 2, "image_id": 2, "category_id": 1, "bbox": [4, 4, 16, 16]},
            {"id": 3, "image_id": 2, "category_id": 1, "bbox": [30, 30, 0.001, 0.001]}]     # 아주 작다 — 전처럼 뺀다
    (seed / "_annotations.coco.json").write_text(json.dumps(
        {"images": images, "annotations": anns, "categories": [{"id": 1, "name": "car"}]}), encoding="utf-8")
    cfg.raw["data"]["seed_coco"] = str(seed)

    report = ingest(cfg, store)

    with store.connect() as con:
        got = {r["name"]: r["status"] for r in con.execute("SELECT name, status FROM images")}
        n_boxes = con.execute("SELECT COUNT(*) FROM boxes").fetchone()[0]
    assert got == {"good.jpg": "approved"} and n_boxes == 1
    assert len(report.bad_labels) == 1 and "bad.jpg" in report.bad_labels[0] and why in report.bad_labels[0]
    assert report.coco.dropped_invalid == 1 and report.coco.images == 1


@pytest.mark.parametrize("body, part", [
    (b"{not json", "읽지 못했습니다"),
    ("\ufeff{}".encode("utf-16"), "읽지 못했습니다"),
    (b"[1, 2]", "COCO 꼴"),
    (json.dumps({"images": [{"id": 1}], "annotations": [], "categories": []}).encode(), "칸이 COCO 꼴이 아닙니다"),
])
def test_a_broken_coco_json_stops_the_scan_naming_the_file(cfg, store, body, part):
    """깨진 JSON·UTF-8, 맨 위가 사전이 아닌 것, 빠진 칸(file_name 없는 image)은 파이썬 예외(JSONDecodeError·KeyError)로 스캔이 멈췄다 —
    어느 파일인지 말하지 않았다. 이제 그 파일을 짚는 글로 멈추고 아무것도 넣지 않는다."""
    from autolabel.coco_io import CocoFormatError
    from autolabel.ingest import ingest

    seed = cfg.db.parent / "seed_coco_broken"
    seed.mkdir(parents=True)
    (seed / "_annotations.coco.json").write_bytes(body)
    cfg.raw["data"]["seed_coco"] = str(seed)

    with pytest.raises(CocoFormatError, match=part) as info:
        ingest(cfg, store)
    assert "_annotations.coco.json" in str(info.value)
    with store.connect() as con:
        assert con.execute("SELECT COUNT(*) FROM images").fetchone()[0] == 0


# ------------------------------------------------- id 가 겹치거나 없는 것을 가리키는 COCO (2026-12-20 4차 전체 리뷰 P2-03)
# 시드는 검수 없이 승인된다. 전에는 그런 annotation 을 조용히 버려 박스가 빠진 장이 승인되거나(image_id 가 글자 "1"), 같은 id 의 두
# 이미지가 같은 박스를 받았다. 이제 그 파일 전체를 짚어 멈추고 아무것도 넣지 않는다.

@pytest.mark.parametrize("case", ["image_id_as_text", "dangling_image", "dangling_category", "dup_image", "dup_category"])
def test_a_coco_file_with_broken_ids_stops_before_anything_goes_in(cfg, store, case):
    from autolabel.coco_io import CocoFormatError
    from autolabel.ingest import ingest

    names = ["a.jpg", "b.jpg"]
    anns = [{"id": 1, "image_id": 1, "category_id": 1, "bbox": [1, 1, 4, 4]},
            {"id": 2, "image_id": 2, "category_id": 1, "bbox": [2, 2, 4, 4]}]
    cats = [{"id": 1, "name": "car", "supercategory": "x"}]
    if case == "image_id_as_text":
        anns[1]["image_id"] = "2"
    elif case == "dangling_image":
        anns[1]["image_id"] = 9
    elif case == "dangling_category":
        anns[1]["category_id"] = 7
    elif case == "dup_category":
        cats = cats + [{"id": 1, "name": "bus", "supercategory": "x"}]
    seed = seed_raw(cfg, names, anns, cats)
    f = seed / "coco" / "train_annotations.json"
    if case == "dup_image":
        data = json.loads(f.read_text(encoding="utf-8"))
        data["images"][1]["id"] = 1
        f.write_text(json.dumps(data), encoding="utf-8")
    with pytest.raises(CocoFormatError) as e:
        ingest(cfg, store)
    assert str(f) in str(e.value) and "아무것도 넣지 않았습니다" in str(e.value)
    assert table_rows(store) == (0, 0)


def test_integer_ids_written_as_floats_still_match(cfg, store):
    """1 과 1.0 은 전처럼 같은 id 다(dict 찾기와 같게) — 숫자 형만 다른 내보내기를 막지 않는다."""
    from autolabel.ingest import ingest

    anns = [{"id": 1, "image_id": 1.0, "category_id": 1.0, "bbox": [1, 1, 4, 4]}]
    seed_raw(cfg, ["a.jpg"], anns, [{"id": 1, "name": "car", "supercategory": "x"}])
    ingest(cfg, store)
    assert table_rows(store) == (1, 1)


# ------------------------------------------------- EXIF 회전 그림의 COCO 박스 (2026-12-20 4차 전체 리뷰 P1-04)
# 라벨은 EXIF 회전을 적용한 화면 기준이다. EXIF 를 모르는 도구가 원시 그림(40×20)에 그린 COCO(크기 40×20)를 전에는 그대로 넣어 박스가
# 엉뚱한 자리에 승인됐다. 이제 화면 기준으로 옮긴다 — 정답은 공식(raw_to_display)이 아니라 PIL 의 exif_transpose 로 돌린 그림에서
# 빨간 사각형이 실제로 있는 자리다. 크기로 가를 수 없는 것(정사각·뒤집기)은 넣지 않고 알린다.

def _exif_seed(cfg, name: str, size: tuple[int, int], orient: int, red: tuple[int, int, int, int], json_size=None):
    """원시 크기 size 의 그림에 빨간 사각형(red = x, y, w, h — 원시 픽셀)을 칠하고 EXIF Orientation 을 단다. COCO 는 그 원시 좌표."""
    seed = cfg.db.parent / "seed_exif"
    (seed / "images").mkdir(parents=True, exist_ok=True)
    (seed / "coco").mkdir(exist_ok=True)
    im = Image.new("RGB", size, (0, 0, 0))
    x, y, w, h = red
    im.paste((255, 0, 0), (x, y, x + w, y + h))
    exif = Image.Exif()
    exif[0x0112] = orient
    im.save(seed / "images" / name, exif=exif)
    jw, jh = json_size or size
    (seed / "coco" / "train_annotations.json").write_text(json.dumps(
        {"images": [{"id": 1, "file_name": name, "width": jw, "height": jh}],
         "annotations": [{"id": 1, "image_id": 1, "category_id": 1, "bbox": [x, y, w, h]}],
         "categories": [{"id": 1, "name": "car", "supercategory": "x"}]}), encoding="utf-8")
    cfg.raw["data"]["seed_coco"] = str(seed)
    return seed / "images" / name


def _red_on_screen(path) -> tuple[float, float, float, float]:
    """exif_transpose 로 돌린 그림에서 빨간 사각형의 (cx, cy, w, h) — 정규화."""
    from PIL import ImageOps

    from autolabel.yolo_io import plain_image_open

    with plain_image_open()(path) as im:
        shown = ImageOps.exif_transpose(im).convert("RGB")
    W, H = shown.size
    px = shown.load()
    xs = [x for x in range(W) for y in range(H) if px[x, y][0] > 200 and px[x, y][1] < 60]
    ys = [y for x in range(W) for y in range(H) if px[x, y][0] > 200 and px[x, y][1] < 60]
    x0, x1, y0, y1 = min(xs), max(xs) + 1, min(ys), max(ys) + 1
    return ((x0 + x1) / 2 / W, (y0 + y1) / 2 / H, (x1 - x0) / W, (y1 - y0) / H)


@pytest.mark.parametrize("orient", [5, 6, 7, 8])
def test_coco_boxes_drawn_on_the_unrotated_picture_land_where_the_screen_shows_them(cfg, store, orient):
    from autolabel.ingest import ingest

    pic = _exif_seed(cfg, "r.png", (40, 20), orient, (2, 3, 8, 5))
    report = ingest(cfg, store)
    assert not report.bad_labels, report.bad_labels
    (row,) = store.list_images(status="approved")
    (b,) = store.get_boxes(row["id"])
    assert (row["width"], row["height"]) == (40, 20)                  # DB 는 원시 크기(약속 그대로)
    assert (b.cx, b.cy, b.w, b.h) == pytest.approx(_red_on_screen(pic), abs=1e-6)


def test_coco_drawn_on_the_rotated_picture_is_kept_as_it_is(cfg, store):
    """JSON 의 크기가 화면 크기(20×40)면 이미 화면 기준이다 — 옮기지 않는다(전과 같다)."""
    from autolabel.ingest import ingest

    _exif_seed(cfg, "s.png", (40, 20), 6, (2, 3, 8, 5), json_size=(20, 40))
    ingest(cfg, store)
    (row,) = store.list_images(status="approved")
    (b,) = store.get_boxes(row["id"])
    assert (b.cx, b.cy, b.w, b.h) == pytest.approx((6 / 20, 5.5 / 40, 8 / 20, 5 / 40))


@pytest.mark.parametrize("size,orient", [((30, 30), 6), ((40, 20), 3), ((40, 20), 2)])
def test_a_rotated_picture_whose_frame_cannot_be_told_is_left_out(cfg, store, size, orient):
    from autolabel.ingest import ingest

    _exif_seed(cfg, "q.png", size, orient, (2, 3, 8, 5))
    report = ingest(cfg, store)
    assert table_rows(store) == (0, 0)
    assert len(report.bad_labels) == 1 and f"Orientation {orient}" in report.bad_labels[0]
