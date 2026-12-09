"""학습 세트 만들기 — 검사 → 옆 폴더에 만들기 → 바꿔 끼우기 (trainer.build_dataset, 2026-11-28 포터블 앱 4단계).

그 전에는 옛 세트를 먼저 지우고 검사했다 — 클래스·승인 라벨이 없거나 그림을 못 읽어 멈추면 세트가 없는 채로 남았다. 이제는
도중에 멈추면 옛 세트(그림·라벨·data.yaml)가 그대로고, 옆 작업 폴더(`dataset.building`·`dataset.old`)도 남지 않는다. 옛 세트의
학습 캐시(.npy·.cache)만 만들기 전에 지운다(디스크를 두 벌만큼 쓰지 않게).
"""

from __future__ import annotations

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
    return sorted(p.name for p in root.parent.iterdir() if p.name.startswith(root.name + "."))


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
    root = cfg.dataset
    for tag in ("building", "old"):
        stale = root.with_name(f"{root.name}.{tag}") / "images" / "x.jpg"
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
