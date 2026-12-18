"""라벨 파일의 클래스 번호 — 학습 세트·내보내기 (2026-12-18 외부 리뷰 P1-01).

라벨의 번호는 `data.yaml` 의 `names` 의 **자리**로 읽힌다. 전에는 클래스 이름을 먼저 읽고 박스를 나중에 읽어, 그 사이 더한 클래스의 박스가
이름 목록에 없는 번호로 나갔고, classes 표의 번호에 빈 자리가 있으면 그 뒤 클래스가 한 칸씩 당겨진 이름으로 나갔다 — 둘 다 경고가 없었다
(Ultralytics 는 목록 밖 번호가 든 그림을 라벨째 버린다). 이제는 이름과 박스를 한 읽기로 뜨고, 번호가 어긋나면 분할·옛 세트·지난번
내보내기를 건드리기 전에 멈춘다.
"""

from __future__ import annotations

from pathlib import Path

import pytest
import yaml
from PIL import Image

from autolabel import export, trainer
from autolabel.store import ClassNumbering, ClassOutside, Store
from helpers import CLASSES, box, far_hashes

CAR = CLASSES.index("car")


@pytest.fixture
def photos(store, add_image) -> dict[str, int]:
    """train·val·test 한 장씩 — 분할은 아직 배정하지 않은 새 장 하나를 더 둔다(멈출 때 분할을 쓰지 않는지 보려고)."""
    ids = {}
    for k, (name, split) in enumerate((("train", "train"), ("val", "val"), ("test", "test"), ("fresh", None))):
        ids[name] = add_image(f"{name}.jpg", camera=f"cam-{k}", boxes=[box(CAR)], dhash=far_hashes(4)[k], split=split)
        path = Path(store.get_image(ids[name])["path"])
        path.parent.mkdir(parents=True, exist_ok=True)
        Image.new("RGB", (64, 36), (50 * k, 90, 150)).save(path, quality=90)
    return ids


def tree(folder: Path) -> dict[str, bytes]:
    return {p.relative_to(folder).as_posix(): p.read_bytes() for p in sorted(folder.rglob("*")) if p.is_file()}


def names_of(data_yaml: Path) -> list[str]:
    got = yaml.safe_load(data_yaml.read_text(encoding="utf-8"))["names"]
    return [got[i] for i in range(len(got))]


def numbers_in(labels: Path) -> set[int]:
    return {int(line.split()[0]) for p in labels.rglob("*.txt") for line in p.read_text(encoding="utf-8").splitlines()}


@pytest.mark.parametrize("what", ["dataset", "export"])
def test_a_class_added_just_before_the_snapshot_comes_with_its_name(cfg, store, photos, monkeypatch, tmp_path, what):
    """세트를 만드는 사이(분할 배정·옛 캐시 지우기) 다른 탭이 클래스를 더하고 그 박스를 저장했다 — 이름과 박스가 같은 시점이어야 한다."""
    real = Store.approved_snapshot

    def late(self, *a, **k):
        if "drone" not in self.get_classes():
            idx = self.add_class("drone")
            self.set_boxes(photos["train"], [box(CAR), box(idx, 0.2, 0.2)])
        return real(self, *a, **k)

    monkeypatch.setattr(Store, "approved_snapshot", late)
    if what == "dataset":
        rep = trainer.build_dataset(cfg, store)
        root = cfg.dataset
        assert rep.classes == [*CLASSES, "drone"] and rep.per_class["drone"] == 1
    else:
        root = tmp_path / "out"
        export.export_yolo(cfg, store, root)
        assert (root / "classes.txt").read_text(encoding="utf-8").split("\n")[-2] == "drone"
    assert names_of(root / "data.yaml") == [*CLASSES, "drone"]
    assert numbers_in(root / "labels") == {CAR, len(CLASSES)}


def test_a_gap_in_the_class_numbers_stops_both_before_anything_changes(cfg, store, photos, tmp_path):
    """앱 밖에서 classes 의 1번 줄을 지웠다 — 전에는 2번(car)의 라벨이 3번째 이름(truck)으로 읽히는 세트가 말없이 나왔다."""
    out = tmp_path / "out"
    with store.connect() as con:
        con.execute("UPDATE images SET split=NULL WHERE id=?", (photos["fresh"],))
    trainer_before = built(cfg, store)
    export.export_yolo(cfg, store, out)
    out_before = tree(out)
    with store.connect() as con:
        con.execute("UPDATE images SET split=NULL WHERE id=?", (photos["fresh"],))
        con.execute("DELETE FROM classes WHERE idx=1")
    for go in (lambda: trainer.build_dataset(cfg, store), lambda: export.export_yolo(cfg, store, out)):
        with pytest.raises(ClassNumbering, match="만들지 않았습니다.*빈 번호 1"):
            go()
    assert store.get_image(photos["fresh"])["split"] is None                 # 분할을 쓰기 전에 멈췄다
    assert tree(cfg.dataset) == trainer_before and tree(out) == out_before    # 지난번 것도 그대로


def built(cfg, store) -> dict[str, bytes]:
    trainer.build_dataset(cfg, store)
    return tree(cfg.dataset)


@pytest.mark.parametrize("num", [len(CLASSES) + 3, -1])
def test_a_box_with_a_number_outside_the_list_stops_both_and_names_the_image(cfg, store, photos, tmp_path, num):
    with store.connect() as con:
        con.execute("INSERT INTO boxes(image_id, cls, cx, cy, w, h, origin) VALUES (?, ?, 0.5, 0.5, 0.2, 0.2, 'human')",
                    (photos["val"], num))
    for go in (lambda: trainer.build_dataset(cfg, store), lambda: export.export_yolo(cfg, store, tmp_path / "out")):
        with pytest.raises(ClassOutside) as err:
            go()
        assert f"번호({num})" in str(err.value) and f"id: {photos['val']}." in str(err.value)
    assert store.get_image(photos["fresh"])["split"] is None
    assert not cfg.dataset.exists() and not (tmp_path / "out").exists()
    store.set_status(photos["val"], "pending")                               # 승인이 아닌 장의 박스는 라벨로 나가지 않는다
    store.set_splits([(photos["fresh"], "val")])
    trainer.build_dataset(cfg, store)
    export.export_yolo(cfg, store, tmp_path / "out")


# ───────────── 내보내기는 다 만든 뒤 바꿔 끼운다 (2026-12-18 외부 리뷰 P2-03) ─────────────

def test_an_export_that_dies_midway_leaves_the_last_one_alone(cfg, store, photos, tmp_path, monkeypatch):
    """전에는 지난번 것을 먼저 비우고 써서, 도중에 멈추면(디스크 부족) 지난번 내보내기가 사라지고 몇 장만 남았다."""
    out = tmp_path / "out"
    export.export_yolo(cfg, store, out, with_images=True)
    (out / "memo.txt").write_text("사람이 둔 파일", encoding="utf-8")
    before = tree(out)
    store.set_boxes(photos["train"], [box(CAR, 0.3, 0.3)])
    real, calls = export.write_yolo_txt, []

    def full(path, boxes):
        calls.append(path)
        if len(calls) == 2:
            raise OSError(28, "No space left on device")
        return real(path, boxes)

    with monkeypatch.context() as m:
        m.setattr(export, "write_yolo_txt", full)
        with pytest.raises(OSError):
            export.export_yolo(cfg, store, out, with_images=True)
    assert tree(out) == before and not (out / ".export_building").exists()     # 표식(finished)까지 그대로

    rep = export.export_yolo(cfg, store, out, with_images=True)
    after = tree(out)
    assert rep.cleared and after["memo.txt"] == before["memo.txt"]              # 다른 파일은 지우지 않는다
    assert after["labels/train.txt"] != before["labels/train.txt"]
    assert sorted(p.name for p in out.iterdir() if p.name.startswith(".export")) == [".export.lock"]   # 잠금 파일만 남는다(folder_lock)


def test_a_swap_that_cannot_finish_puts_the_last_export_back(cfg, store, photos, tmp_path, monkeypatch):
    """끼우다 하나를 못 옮기면(다른 프로그램이 그 폴더를 연 채) 옮긴 것을 모두 되돌린다 — 두 번의 라벨이 섞이지 않게."""
    out = tmp_path / "out"
    export.export_yolo(cfg, store, out, with_images=True)
    before = tree(out)
    store.set_boxes(photos["train"], [box(CAR, 0.3, 0.3)])
    real = Path.rename

    def locked(self, target):
        if self.parent.name == ".export_building" and self.name == "data.yaml":
            raise PermissionError(13, "in use")
        return real(self, target)

    with monkeypatch.context() as m:
        m.setattr(Path, "rename", locked)
        with pytest.raises(PermissionError):
            export.export_yolo(cfg, store, out, with_images=True)
    assert tree(out) == before and not (out / ".export_old").exists()


def test_an_export_drops_what_the_last_one_had_and_this_one_does_not(cfg, store, photos, tmp_path):
    """빠진 장의 라벨·이번에 없는 분할 목록·그 폴더로 학습한 라벨 캐시는 남지 않는다(죽은 내보내기의 작업 폴더도)."""
    out = tmp_path / "out"
    export.export_yolo(cfg, store, out, with_images=True)
    (out / "labels.cache").write_bytes(b"cache")
    (out / ".export_building" / "labels").mkdir(parents=True)
    store.set_status(photos["test"], "trashed")
    export.export_yolo(cfg, store, out, with_images=False)
    assert sorted(p.name for p in out.iterdir()) == [".export.lock", "classes.txt", "data.yaml", "export_info.json", "labels", "train.txt",
                                                     "val.txt"]
    assert not (out / "labels" / "test.txt").exists()
