"""학습 세트 만들기 — 검사 → 옆 폴더에 만들기 → 바꿔 끼우기 (trainer.build_dataset, 2026-11-28 포터블 앱 4단계).

그 전에는 옛 세트를 먼저 지우고 검사했다 — 클래스·승인 라벨이 없거나 그림을 못 읽어 멈추면 세트가 없는 채로 남았다. 이제는
도중에 멈추면 옛 세트(그림·라벨·data.yaml)가 그대로고, 옆 작업 폴더(`dataset.building`·`dataset.old`)도 남지 않는다. 옛 세트의
학습 캐시(.npy·.cache)만 만들기 전에 지운다(디스크를 두 벌만큼 쓰지 않게).
"""

from __future__ import annotations

import json
import os
from pathlib import Path

import pytest
import yaml
from PIL import Image

from autolabel.trainer import build_dataset
from helpers import CLASSES, box, far_hashes

CAR = CLASSES.index("car")


@pytest.fixture
def photos(store, add_image):
    """카메라 셋(train·val·test 고정 분할)에 한 장씩 — 진짜 작은 JPEG."""
    hashes = far_hashes(3)
    ids = {}
    for k, sp in enumerate(("train", "val", "test")):
        ids[sp] = add_image(f"{sp}.jpg", camera=f"cam-{k}", boxes=[box(CAR)], dhash=hashes[k], split=sp)
        path = Path(store.get_image(ids[sp])["path"])
        path.parent.mkdir(parents=True, exist_ok=True)
        Image.new("RGB", (64, 36), (40 * k, 90, 150)).save(path, quality=90)
    return ids


def files(root: Path) -> list[str]:
    return sorted(p.relative_to(root).as_posix() for p in root.rglob("*") if p.is_file())


def leftovers(root: Path) -> list[str]:
    """세트 옆에 남은 작업 폴더 — 잠금 파일(`<이름>.lock`, trainer.dataset_lock)은 일부러 남기니 빼고 센다."""
    return sorted(p.name for p in root.parent.iterdir() if p.name.startswith(root.name + ".") and p.name != root.name + ".lock")


def test_a_rebuild_replaces_the_set_and_leaves_nothing_beside_it(cfg, store, photos):
    first = build_dataset(cfg, store)
    root = cfg.dataset
    assert first.data_yaml == root / "data.yaml" and first.data_yaml.is_file()
    assert yaml.safe_load(first.data_yaml.read_text(encoding="utf-8"))["path"] == str(root)   # 최종 자리 — 작업 폴더가 아니다
    (root / "images" / "train" / "stale.jpg").write_bytes(b"x")                          # 옛 세트에만 있던 것
    build_dataset(cfg, store)
    assert "images/train/stale.jpg" not in files(root)
    assert leftovers(root) == []


def test_a_long_path_with_spaces_stays_on_one_line(cfg, store, photos, tmp_path):
    """data.yaml 의 path 는 한 줄이다 (2026-12-09 Gemini 묶음 15 P2-9) — yaml 은 빈칸이 든 80자 넘는 글을 두 줄로 접었고, WSL 로 옮길 때
    `path:` 한 줄만 바꾸는 wsl/sync_dataset.sh 가 다음 줄의 나머지를 남겨 깨진 YAML 을 만들었다(YAML 로 읽으면 같은 값이라 안 보였다)."""
    deep = tmp_path / "a folder with spaces" / ("long name " * 8).strip() / "dataset"
    cfg.raw["data"]["dataset"] = str(deep)
    rep = build_dataset(cfg, store)
    text = rep.data_yaml.read_text(encoding="utf-8")
    (line,) = [ln for ln in text.splitlines() if ln.startswith("path:")]
    assert yaml.safe_load(line)["path"] == str(cfg.dataset)                # 그 한 줄만으로 경로 전부
    assert len(str(cfg.dataset)) > 80


def test_a_failed_build_keeps_the_old_set(cfg, store, photos):
    build_dataset(cfg, store)
    root = cfg.dataset
    before = files(root)
    # 가릴 영역이 있는 그림을 못 읽게 — 칠하다 멈춘다(RuntimeError, id 를 말한다)
    store.set_masks(photos["train"], [(0.0, 0.0, 0.5, 0.5)])
    Path(store.get_image(photos["train"])["path"]).write_bytes(b"not an image")
    with pytest.raises(RuntimeError, match=rf"\(id {photos['train']}\)"):
        build_dataset(cfg, store)
    assert files(root) == before and leftovers(root) == []


def test_nothing_is_touched_when_there_is_nothing_to_build(cfg, store, photos):
    build_dataset(cfg, store)
    root = cfg.dataset
    before = files(root)
    for i in photos.values():
        store.set_status(i, "pending")
    with pytest.raises(RuntimeError, match="승인된 라벨이 하나도 없습니다"):
        build_dataset(cfg, store)
    assert files(root) == before and leftovers(root) == []


def test_caches_of_the_old_set_go_before_building(cfg, store, photos):
    build_dataset(cfg, store)
    root = cfg.dataset
    (root / "images" / "train" / "a.npy").write_bytes(b"0" * 10)
    (root / "labels" / "train.cache").write_bytes(b"0")
    store.set_masks(photos["train"], [(0.0, 0.0, 0.5, 0.5)])
    Path(store.get_image(photos["train"])["path"]).write_bytes(b"broken")
    with pytest.raises(RuntimeError):
        build_dataset(cfg, store)
    kept = files(root)
    assert "images/train/a.npy" not in kept and "labels/train.cache" not in kept    # 캐시만 갔다
    assert "data.yaml" in kept and any(f.startswith("labels/train/") for f in kept)


def test_leftovers_of_a_crash_are_cleared(cfg, store, photos):
    """멈춘 만들기의 잔재(표식 없음) — 세트가 붙이는 이름(`이름__<8자리>`)이라 알아보고 치운다. 다른 이름이면 남의 것이다(아래 P1)."""
    root = cfg.dataset
    for tag in ("building", "old"):
        stale = root.with_name(f"{root.name}.{tag}") / "images" / "x__0123abcd.jpg"
        stale.parent.mkdir(parents=True)
        stale.write_bytes(b"x")
    build_dataset(cfg, store)
    assert leftovers(root) == [] and (root / "data.yaml").is_file()


def test_the_old_set_comes_back_when_the_swap_fails(cfg, store, photos, monkeypatch):
    """바꿔 끼우기의 두 번째 이름 바꾸기가 실패하면(다른 프로그램이 새 폴더를 잡음 등) 옛 세트를 제자리로 돌린다."""
    build_dataset(cfg, store)
    root = cfg.dataset
    before = files(root)
    real = Path.rename

    def rename(self, target):
        if self.name.endswith(".building"):
            raise PermissionError("잡혀 있음")
        return real(self, target)

    monkeypatch.setattr(Path, "rename", rename)
    with pytest.raises(PermissionError):
        build_dataset(cfg, store)
    monkeypatch.setattr(Path, "rename", real)
    assert files(root) == before and leftovers(root) == []


def test_an_image_unapproved_while_the_set_is_being_built_is_left_out(cfg, store, photos, monkeypatch):
    """세트를 만들기 시작한 뒤(옛 학습 캐시를 지우는 몇 초) 승인을 풀거나 박스·가릴 영역을 고친 이미지 (2026-11-29, Gemini 리뷰 #15) —
    전에는 분할 전에 읽은 행으로 써서 `assign[id]` KeyError 로 학습이 멈췄고, 고친 이미지는 옛 박스 + 새 영역으로 들어갔다. 이제는
    분할을 마친 뒤 행·박스·영역을 한 시점으로 다시 읽는다."""
    from autolabel import trainer

    real = trainer._drop_caches

    def meanwhile(root):
        real(root)
        store.set_status(photos["val"], "pending")                                         # 승인을 풀었다
        store.set_boxes(photos["train"], [box(CAR, cx=0.2), box(CAR, cx=0.8)])             # 박스를 고쳤다
        store.set_masks(photos["train"], [(0.7, 0.0, 1.0, 1.0)])                           # 영역을 더했다(cx 0.8 을 덮는다)

    monkeypatch.setattr(trainer, "_drop_caches", meanwhile)
    rep = build_dataset(cfg, store)
    assert not any("val.jpg" in f or "val__" in f for f in files(cfg.dataset) if f.startswith("images/val/"))
    (label,) = [p for p in (cfg.dataset / "labels" / "train").iterdir() if p.stem.startswith("train")]
    rows = label.read_text(encoding="utf-8").split("\n")
    assert len([r for r in rows if r.strip()]) == 1 and rows[0].split()[1].startswith("0.2")   # 새 박스, 덮인 것은 빠짐
    assert rep.masked == 1


# ---- 지우는 자리 지키기 (2026-12-12 리뷰 01) -------------------------------------------------------------------------------------------
# 만들기는 세트 자리·`.building`·`.old` 를 통째로 지운다. 설정에서 그 자리를 그림 폴더로 적거나 남의 폴더가 그 이름에 있으면 원본이
# 지워졌다 — 이제는 아무것도 지우기 전에 멈춘다(내보내기의 export_info.json·project_overlap 과 같은 규칙).


def originals(store, photos) -> list[bytes]:
    return [Path(store.get_image(i)["path"]).read_bytes() for i in photos.values()]


@pytest.mark.parametrize("where", ["image_root", "unlabeled", "above_unlabeled"])
def test_a_dataset_path_on_a_picture_folder_is_refused(cfg, store, photos, tmp_path, where):
    before = originals(store, photos)
    waiting = cfg.unlabeled / "cam-9" / "w.jpg"                      # 미라벨 폴더의 검수 대기 그림(원본)
    waiting.parent.mkdir(parents=True)
    waiting.write_bytes(b"jpeg")
    target = {"image_root": tmp_path / "img", "unlabeled": cfg.unlabeled, "above_unlabeled": cfg.unlabeled.parent.parent}[where]
    cfg.raw["data"]["dataset"] = str(target)
    with pytest.raises(RuntimeError, match="원본이 지워질 수 있습니다"):
        build_dataset(cfg, store)
    assert originals(store, photos) == before and waiting.read_bytes() == b"jpeg"


@pytest.mark.parametrize("tag", ["", ".building", ".old"])
def test_someone_elses_folder_at_a_dataset_place_is_left_alone(cfg, store, photos, tag):
    root = cfg.dataset
    mine = root.with_name(root.name + tag) / "notes.txt"
    mine.parent.mkdir(parents=True)
    mine.write_text("내 메모", encoding="utf-8")
    with pytest.raises(RuntimeError, match="이 프로그램이 만든 학습 세트가 아닌 것"):
        build_dataset(cfg, store)
    assert mine.read_text(encoding="utf-8") == "내 메모"


def test_a_downloaded_yolo_set_named_as_the_dataset_is_left_alone(cfg, store, photos):
    """images·labels·data.yaml 만 든 받은 세트 — 모양은 같지만 data.yaml 의 path 가 다른 폴더다."""
    root = cfg.dataset
    (root / "images" / "train").mkdir(parents=True)
    (root / "images" / "train" / "a.jpg").write_bytes(b"x")
    (root / "data.yaml").write_text("path: ../datasets/coco8\ntrain: images/train\nval: images/val\n", encoding="utf-8")
    with pytest.raises(RuntimeError, match="이 프로그램이 만든 학습 세트가 아닌 것"):
        build_dataset(cfg, store)
    assert (root / "images" / "train" / "a.jpg").read_bytes() == b"x"


def test_an_old_set_without_the_marker_is_still_rebuilt(cfg, store, photos):
    """표식이 생기기 전에 만든 세트(그리고 다른 드라이브로 옮긴 프로젝트의 그 세트)는 모양과 data.yaml 의 폴더 이름으로 알아본다."""
    from autolabel.trainer import DATASET_MARKER

    build_dataset(cfg, store)
    root = cfg.dataset
    assert (root / DATASET_MARKER).is_file()
    (root / DATASET_MARKER).unlink()
    spec = root / "data.yaml"
    spec.write_text(spec.read_text(encoding="utf-8").replace(f"path: {root}", r"path: E:\old_place\data\x\dataset"),
                    encoding="utf-8")
    build_dataset(cfg, store)
    assert (root / DATASET_MARKER).is_file() and leftovers(root) == []


# ---- 표식과 모양을 어디까지 믿나 (2026-12-13 후속 리뷰 P1) ------------------------------------------------------------------------------
# 전에는 표식 파일이 있기만 하면, 또는 맨 위 이름이 세트의 것(images·labels·…)뿐이면 우리 것으로 보고 통째로 지웠다 — 임시 폴더에서
# 개인 사진·다른 프로젝트의 세트·깨진 표식이 든 폴더가 지워지는 것을 재현했다. 이제 표식은 **이 DB** 를 가리켜야 하고(적힌 다른 DB 가
# 지금 안 보여도 — 외장 드라이브가 빠졌을 수 있다 — 지우지 않는다), 표식 없는 폴더는 그림·라벨 이름이 모두 세트가 붙이는
# `이름__<8자리>` 꼴이어야 한다(사용자 결정 — 소유가 불분명하면 지우기보다 멈춘다).

PLACES = ["", ".building", ".old"]


def place(root: Path, tag: str) -> Path:
    return root.with_name(root.name + tag)


@pytest.mark.parametrize("tag", PLACES)
def test_an_unmarked_folder_of_pictures_is_left_alone(cfg, store, photos, tag):
    """맨 위가 `images/` 뿐이라 '멈춘 만들기의 잔재' 로 보던 폴더 — 그 안이 세트가 만든 이름이 아니면 남의 것이다."""
    pic = place(cfg.dataset, tag) / "images" / "photo.jpg"
    pic.parent.mkdir(parents=True)
    pic.write_bytes(b"my photo")
    with pytest.raises(RuntimeError, match="이 프로그램이 만든 학습 세트가 아닌 것"):
        build_dataset(cfg, store)
    assert pic.read_bytes() == b"my photo"


@pytest.mark.parametrize("tag", PLACES)
@pytest.mark.parametrize("other", ["gone", "present"])
def test_a_set_marked_for_another_db_is_left_alone(cfg, store, photos, tmp_path, tag, other):
    """다른 DB 가 적힌 표식 — 그 DB 가 지금 없어도(외장 드라이브를 뺐을 때와 가를 수 없다) 지우지 않는다. 안의 이름은 세트의 꼴이다."""
    from autolabel.trainer import DATASET_MARKER

    other_db = tmp_path / "elsewhere" / "labeling.db"
    if other == "present":
        other_db.parent.mkdir(parents=True)
        other_db.write_bytes(b"another project")
    folder = place(cfg.dataset, tag)
    label = folder / "labels" / "train" / "a__0123abcd.txt"
    label.parent.mkdir(parents=True)
    label.write_text("0 0.5 0.5 0.1 0.1\n", encoding="utf-8")
    (folder / DATASET_MARKER).write_text(json.dumps({"made_by": "autolabel", "db": str(other_db)}), encoding="utf-8")
    with pytest.raises(RuntimeError, match="다른 DB"):
        build_dataset(cfg, store)
    assert label.read_text(encoding="utf-8") == "0 0.5 0.5 0.1 0.1\n"


@pytest.mark.parametrize("marker", ["{깨진 json", '{"made_by": "someone"}', '["autolabel"]'])
def test_a_broken_marker_does_not_vouch_for_the_folder(cfg, store, photos, marker):
    from autolabel.trainer import DATASET_MARKER

    folder = place(cfg.dataset, ".old")
    mine = folder / "images" / "photo.jpg"
    mine.parent.mkdir(parents=True)
    mine.write_bytes(b"my photo")
    (folder / DATASET_MARKER).write_text(marker, encoding="utf-8")
    with pytest.raises(RuntimeError, match="이 프로그램이 만든 학습 세트가 아닌 것"):
        build_dataset(cfg, store)
    assert mine.read_bytes() == b"my photo"


def test_a_leftover_with_a_half_written_marker_is_still_cleared(cfg, store, photos):
    """표식을 쓰다 멈춘 `.building`(표식이 깨짐) — 안이 세트의 이름뿐이면 모양으로 알아보고 치운다."""
    from autolabel.trainer import DATASET_MARKER

    folder = place(cfg.dataset, ".building")
    (folder / "images" / "train").mkdir(parents=True)
    (folder / "images" / "train" / "x__0123abcd.jpg").write_bytes(b"x")
    (folder / DATASET_MARKER).write_text('{"made_by": "auto', encoding="utf-8")
    build_dataset(cfg, store)
    assert leftovers(cfg.dataset) == [] and (cfg.dataset / "data.yaml").is_file()


def test_an_old_set_holding_a_file_the_set_never_makes_is_left_alone(cfg, store, photos):
    """표식 전의 세트 모양(data.yaml 의 path 이름도 맞다)이라도 세트가 만들지 않는 이름의 파일이 있으면 지우지 않는다."""
    from autolabel.trainer import DATASET_MARKER

    build_dataset(cfg, store)
    root = cfg.dataset
    (root / DATASET_MARKER).unlink()
    stray = root / "images" / "train" / "holiday.jpg"
    stray.write_bytes(b"not from the set")
    with pytest.raises(RuntimeError, match="이 프로그램이 만든 학습 세트가 아닌 것"):
        build_dataset(cfg, store)
    assert stray.read_bytes() == b"not from the set"


def test_a_moved_projects_set_is_still_ours(cfg, store, photos):
    """프로젝트 폴더를 통째로 옮긴 세트 — 표식의 절대경로는 옛 자리지만 세트 기준 상대경로(`db_rel`)가 지금 DB 를 가리킨다."""
    from autolabel.trainer import DATASET_MARKER

    build_dataset(cfg, store)
    marker = cfg.dataset / DATASET_MARKER
    info = json.loads(marker.read_text(encoding="utf-8"))
    assert info["db_rel"] == os.path.relpath(cfg.db, cfg.dataset).replace(os.sep, "/")
    info["db"] = str(Path("/old_drive/project/data/visible/labeling.db"))
    marker.write_text(json.dumps(info), encoding="utf-8")
    build_dataset(cfg, store)
    assert marker.is_file() and leftovers(cfg.dataset) == []


# ---- val 을 빌리는 때 (2026-12-12 리뷰 06) -------------------------------------------------------------------------------------------


def test_a_val_that_lost_its_originals_is_not_borrowed_from_train(cfg, store, photos):
    """val 로 배정된 이미지의 원본이 다 사라지면 — 전에는 train 한 장을 val 로 빌려 아무 말 없이 학습했다(best.pt 를 학습 그림으로
    고르고, 끝까지 가면 운영 가중치까지 바뀐다). 처음 학습(val 배정이 없음)과 갈라 멈춘다. 옛 세트는 그대로다."""
    build_dataset(cfg, store)
    before = files(cfg.dataset)
    Path(store.get_image(photos["val"])["path"]).unlink()
    with pytest.raises(RuntimeError, match="val 로 배정된 승인 이미지 1장의 원본이 모두 없어"):
        build_dataset(cfg, store)
    assert files(cfg.dataset) == before and leftovers(cfg.dataset) == []


def test_a_borrowed_val_is_said_in_the_summary(cfg, store, add_image):
    i = add_image("one.jpg", camera="cam-0", boxes=[box(CAR)], dhash=far_hashes(1)[0], split="train")
    path = Path(store.get_image(i)["path"])
    path.parent.mkdir(parents=True, exist_ok=True)
    Image.new("RGB", (64, 36), (90, 120, 150)).save(path, quality=90)
    rep = build_dataset(cfg, store)
    assert rep.val_borrowed and "train 1장을 검증셋으로 빌려 썼습니다" in rep.summary()


# ---- 이어 학습이 세트가 바뀐 것을 안다 (2026-12-12 리뷰 04) -------------------------------------------------------------------------


def test_the_fingerprint_sees_a_label_change_at_the_same_count(cfg, store, photos):
    from autolabel.trainer import dataset_fingerprint

    build_dataset(cfg, store)
    first = dataset_fingerprint(cfg.dataset)
    build_dataset(cfg, store)
    assert dataset_fingerprint(cfg.dataset) == first                              # 같은 DB 로 다시 만들면 같다
    (cfg.dataset / "labels" / "train" / "x.cache").write_bytes(b"cache")          # 학습 캐시는 보지 않는다
    assert dataset_fingerprint(cfg.dataset) == first
    store.set_boxes(photos["val"], [box(CLASSES.index("truck"))])                 # 장수는 같고 val 의 클래스만 바뀜
    build_dataset(cfg, store)
    assert dataset_fingerprint(cfg.dataset) != first


def test_resume_warns_when_the_set_was_rebuilt_with_other_labels(cfg, store, photos, tmp_path, capsys):
    from autolabel.trainer import dataset_record, ensure_resume_dataset, record_run_dataset

    build_dataset(cfg, store)
    run = tmp_path / "runs" / "train"
    record_run_dataset(run, dataset_record(cfg.dataset))
    ensure_resume_dataset(cfg, store, run)
    assert "[경고]" not in capsys.readouterr().out                                  # 그대로면 말이 없다
    store.set_boxes(photos["val"], [box(CLASSES.index("truck"))])
    build_dataset(cfg, store)                                                     # 그 사이 세트를 다시 만들었다(WSL 학습 버튼 등)
    ensure_resume_dataset(cfg, store, run)
    assert "이 학습을 시작할 때의 세트와 다릅니다" in capsys.readouterr().out


def test_training_records_the_set_it_used(cfg, store, photos, tmp_path, monkeypatch):
    """학습이 시작될 때(Ultralytics 가 학습 폴더를 정한 뒤) 그 폴더에 세트 지문을 남긴다 — 가짜 YOLO 로 콜백만 돌린다."""
    import sys
    import types

    from autolabel import trainer

    run = tmp_path / "runs" / "train7"

    class FakeYOLO:
        def __init__(self, *_a, **_k):
            self.cbs = {}

        def add_callback(self, name, fn):
            self.cbs.setdefault(name, []).append(fn)

        def train(self, **_kw):
            for fn in self.cbs.get("on_pretrain_routine_start", []):
                fn(types.SimpleNamespace(save_dir=str(run)))
            raise KeyboardInterrupt("여기까지만")

    monkeypatch.setitem(sys.modules, "ultralytics", types.SimpleNamespace(YOLO=FakeYOLO))
    with pytest.raises(KeyboardInterrupt):
        trainer.train(cfg, store)
    assert trainer._run_record(run)["fingerprint"] == trainer.dataset_fingerprint(cfg.dataset)


def test_two_pictures_whose_set_names_collide_keep_their_own_labels(cfg, store, add_image, monkeypatch):
    """2026-12-18 2차 리뷰 P2-09 — 세트의 파일 이름은 `<이름>__<경로 해시 8자리>` 다. 다른 폴더의 같은 이름 그림 둘의 해시가 겹치면(2^32
    분의 1) 그림·라벨이 같은 파일로 가 한쪽 그림이 다른 쪽 라벨로 학습됐다. 이제 겹치면 해시를 다시 내 둘 다 제 라벨과 함께 남는다.
    겹침은 dataset_stem 을 갈아 만든다(대소문자만 다른 이름도 같은 파일로 본다)."""
    import autolabel.trainer as trainer

    monkeypatch.setattr(trainer, "dataset_stem", lambda src: f"{src.stem.lower()}__deadbeef")
    hashes = far_hashes(2)
    ids = [add_image(name, camera="cam-0", boxes=[box(CAR, cx=cx)], dhash=h, split="train")
           for name, cx, h in (("day1/F.jpg", 0.25, hashes[0]), ("day2/f.jpg", 0.75, hashes[1]))]
    for k, i in enumerate(ids):
        path = Path(store.get_image(i)["path"])
        path.parent.mkdir(parents=True, exist_ok=True)
        Image.new("RGB", (64, 36), (60 * k, 90, 150)).save(path, quality=90)
    val = Path(store.get_image(add_image("v.jpg", camera="cam-1", boxes=[box(CAR)], dhash=far_hashes(3)[2], split="val"))["path"])
    val.parent.mkdir(parents=True, exist_ok=True)
    Image.new("RGB", (64, 36), (9, 9, 9)).save(val)

    build_dataset(cfg, store)
    labels = sorted((cfg.dataset / "labels" / "train").glob("*.txt"))
    assert len(labels) == 2 and len({p.name.casefold() for p in labels}) == 2
    assert len(list((cfg.dataset / "images" / "train").iterdir())) == 2
    got = sorted(float(p.read_text(encoding="utf-8").split()[1]) for p in labels)
    assert got == [0.25, 0.75]                       # 둘 다 제 박스 — 나중 것이 앞 것을 덮지 않았다
    assert all(trainer._SET_STEM.search(p.stem) for p in labels)


def test_a_build_while_another_process_holds_the_set_changes_nothing(cfg, store, photos):
    """2026-12-18 Gemini 2차 리뷰 — 작업 큐의 GPU 자리는 한 프로세스 안의 잠금이라, 서버가 학습하는 동안 명령줄 `labeler.py train`(또는 서버
    둘)이 같은 `<세트>.building` 을 지우고 쓰고 학습 중인 세트를 바꿔 끼웠다. 이제 세트 옆 `<이름>.lock` 의 OS 잠금을 다른 쪽이 쥐고
    있으면 아무것도 지우기 전에 멈춘다. '다른 프로세스' 는 다른 스레드가 같은 파일을 따로 열어 잠가 흉내 낸다(OS 잠금은 열기마다다 —
    folder_lock.py 머리말)."""
    import threading

    from autolabel.folder_lock import FolderBusy, hold
    import autolabel.trainer as trainer

    build_dataset(cfg, store)
    root = cfg.dataset
    before = files(root)
    (root / "images" / "train" / "kept.npy").write_bytes(b"cache")       # 만들기가 지우는 캐시 — 멈추면 그대로여야 한다
    held, release = threading.Event(), threading.Event()

    def other() -> None:
        with hold(trainer._beside(root, "lock"), "busy"):
            held.set()
            release.wait(10)

    th = threading.Thread(target=other, daemon=True)
    th.start()
    try:
        assert held.wait(10)
        with pytest.raises(FolderBusy, match="다른 학습"):
            build_dataset(cfg, store)
        assert files(root) == sorted(before + ["images/train/kept.npy"]) and leftovers(root) == []
    finally:
        release.set()
        th.join(10)
    build_dataset(cfg, store)                        # 놓은 뒤에는 그대로 만든다
    assert "images/train/kept.npy" not in files(root)


def test_training_holds_the_set_so_another_build_waits_its_turn(cfg, store, photos, monkeypatch):
    """학습(train)은 세트를 만든 뒤 그것으로 학습하는 동안 잠금을 쥔다 — 그 안의 build_dataset 은 같은 스레드라 지나가고, 그 사이 다른
    쪽의 만들기는 멈춘다. 학습 본체(`_train_locked`)를 대역으로 갈아 그 안에서 세트를 만들고 다른 스레드의 만들기를 부른다."""
    import threading

    from autolabel.folder_lock import FolderBusy
    import autolabel.trainer as trainer

    monkeypatch.setattr(type(cfg), "check_base_weights", lambda self: None)
    seen: list = []

    def fake_train(cfg_, store_, **kw):
        build_dataset(cfg_, store_)                  # 같은 스레드 — 잠금을 다시 쥐지 않고 지나간다
        def other():
            try:
                build_dataset(cfg_, store_)
                seen.append("built")
            except FolderBusy:
                seen.append("busy")
        th = threading.Thread(target=other, daemon=True)
        th.start()
        th.join(10)
        return {"ok": True}

    monkeypatch.setattr(trainer, "_train_locked", fake_train)
    assert trainer.train(cfg, store) == {"ok": True}
    assert seen == ["busy"]
    build_dataset(cfg, store)                        # 학습이 끝나면 놓는다
    assert (cfg.dataset / "data.yaml").is_file() and leftovers(cfg.dataset) == []
