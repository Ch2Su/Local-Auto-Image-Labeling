"""train / val / test 배정 (split.py) — 한 번 정한 배정이 움직이면 그때까지 잰 test 점수를 쓸 수 없게 된다."""

from __future__ import annotations

import pytest

from autolabel.split import ensure_splits
from helpers import box, far_hashes, plain_name

CAMERAS = """\
cameras:
  cam-01:
    kind: cctv
    place: 시험 장소 A
    split:
  cam-02:
    kind: cctv
    place: 시험 장소 B
    split: test
  cam-03:
    kind: cctv
    place: 시험 장소 C
    split: train
"""


def db_splits(store) -> dict[int, str | None]:
    with store.connect() as con:
        return {int(r["id"]): r["split"] for r in con.execute("SELECT id, split FROM images")}


def db_groups(store) -> dict[int, str | None]:
    with store.connect() as con:
        return {int(r["id"]): r["grp"] for r in con.execute("SELECT id, grp FROM images")}


@pytest.fixture
def singles(add_image):
    """서로 이어지지 않는 이미지 n 장 (이름 규칙에 안 걸리고 dHash 가 멀다)."""

    def make(n: int, seed: int = 1, start: int = 0) -> list[int]:
        return [add_image(plain_name(start + k), boxes=[box(cls=k % 4)], dhash=h)
                for k, h in enumerate(far_hashes(n, seed))]

    return make


def test_nothing_to_split(cfg, store):
    assign, report = ensure_splits(cfg, store)
    assert assign == {} and report.total == 0


def test_a_scene_never_spans_two_splits(cfg, store, add_image, singles):
    hashes = iter(far_hashes(36, seed=7))
    series = {name: [add_image(f"{name}_{n:04d}.jpg", boxes=[box(cls=n % 3)], dhash=next(hashes)) for n in range(1, 13)]
              for name in ("alpha", "beta", "gamma")}
    loose = singles(60, seed=8)
    assign, report = ensure_splits(cfg, store)

    for ids in series.values():
        assert len({assign[i] for i in ids}) == 1
    assert set(assign) == {i for ids in series.values() for i in ids} | set(loose)
    assert set(assign.values()) == {"train", "val", "test"}
    assert report.counts["train"] > report.counts["val"] >= report.counts["test"] > 0
    assert report.moved == {} and report.mixed == {}
    assert report.assigned == len(assign) and report.biggest_group == 12
    assert db_splits(store) == assign                   # DB 에 고정된다


def test_pending_images_are_not_assigned(cfg, store, add_image, singles):
    singles(10)
    waiting = add_image("waiting.jpg", status="pending", dhash="00000000000000ff")
    assign, _ = ensure_splits(cfg, store)
    assert waiting not in assign and db_splits(store)[waiting] is None


def test_running_again_changes_nothing(cfg, store, singles):
    singles(40)
    first, _ = ensure_splits(cfg, store)
    second, report = ensure_splits(cfg, store)
    assert second == first
    assert report.assigned == 0 and report.moved == {}


def test_new_images_follow_their_scene_and_old_ones_stay(cfg, store, add_image, singles):
    hashes = far_hashes(12, seed=3)
    scene = [add_image(f"alpha_{n:04d}.jpg", dhash=hashes[n]) for n in range(10)]
    singles(40, seed=4)
    first, _ = ensure_splits(cfg, store)

    late = add_image("alpha_0500.jpg", dhash=hashes[10])        # 같은 계열의 새 프레임
    second, report = ensure_splits(cfg, store)
    assert second[late] == first[scene[0]]
    assert {i: second[i] for i in first} == first
    assert report.assigned == 1 and report.moved == {}


def test_a_new_image_bridging_train_and_test_moves_nobody(cfg, store, add_image, singles):
    """2026-10-25 — 새 이미지가 train 묶음과 test 묶음을 dHash 로 이어 붙이면, 예전에는 소수 쪽 기존 이미지가 다수결로
    옮겨졌다(test 기준선이 바뀌거나 학습한 이미지가 test 로 들어간다). 이제는 옮기지 않고 알린다."""
    singles(40)
    first, _ = ensure_splits(cfg, store)
    in_train = next(i for i, s in first.items() if s == "train")
    in_test = next(i for i, s in first.items() if s == "test")
    # 두 기존 이미지는 거리 4 라 서로 이어지지 않는다. 새 이미지는 양쪽과 거리 2 다
    store.set_dhashes([(in_train, "0000000000000000"), (in_test, "000000000000000f")])
    bridge = add_image("bridge.jpg", dhash="0000000000000003")

    second, report = ensure_splits(cfg, store)
    assert report.moved == {}
    assert {i: second[i] for i in first} == first
    assert second[in_train] == "train" and second[in_test] == "test"
    assert list(report.mixed.values()) == [{"train": 1, "test": 1}]
    assert second[bridge] in ("train", "test") and report.assigned == 1
    groups = db_groups(store)
    assert groups[in_train] == groups[in_test] == groups[bridge]
    assert "두 분할에 걸칩니다" in report.summary()


def test_dropping_a_split_from_the_ratios_stops_before_writing(cfg, store, singles):
    """2026-11-05 — test_ratio 를 0 으로 바꾸면 test 이미지가 경고 없이 train·val 로 흡수됐다."""
    singles(40)
    ensure_splits(cfg, store)
    before = db_splits(store)
    assert "test" in before.values()
    cfg.raw["train"]["test_ratio"] = 0
    with pytest.raises(RuntimeError):
        ensure_splits(cfg, store)
    assert db_splits(store) == before


def test_without_test_ratio_only_train_and_val(cfg, store, singles):
    cfg.raw["train"]["test_ratio"] = 0
    singles(30)
    assign, _ = ensure_splits(cfg, store)
    assert set(assign.values()) == {"train", "val"}


def test_a_zero_val_ratio_drops_val_like_test(cfg, store, singles):
    """val_ratio 0 이면 val 을 쓰지 않는다 — 데이터 점검(`health.used_splits`)·test_ratio 0 과 같다 (2026-11-29, Gemini 리뷰). 전에는
    val 이 비율 0 으로 남아, val 이미지가 있는 채 0 으로 바꿔도 멈추지 않았다."""
    cfg.raw["train"].update(val_ratio=0, test_ratio=0.2)
    singles(30)
    assign, _ = ensure_splits(cfg, store)
    assert set(assign.values()) == {"train", "test"}


def test_dropping_val_from_the_ratios_also_stops_before_writing(cfg, store, singles):
    singles(40)
    ensure_splits(cfg, store)
    before = db_splits(store)
    assert "val" in before.values()
    cfg.raw["train"]["val_ratio"] = 0
    with pytest.raises(RuntimeError, match="비율 설정에 없는 분할"):
        ensure_splits(cfg, store)
    assert db_splits(store) == before


@pytest.mark.parametrize("val, test", [(-0.1, 0.2), (0.2, -0.05), (float("nan"), 0.1), ("abc", 0.1)])
def test_negative_or_non_numeric_ratios_stop(cfg, store, singles, val, test):
    singles(10)
    cfg.raw["train"].update(val_ratio=val, test_ratio=test)
    with pytest.raises(RuntimeError, match="val_ratio"):
        ensure_splits(cfg, store)
    assert set(db_splits(store).values()) <= {None}


def test_boxes_under_a_masking_region_do_not_steer_the_split(cfg, store, add_image):
    """가릴 영역이 반 이상 덮은 박스는 라벨 파일에 없다 — 계층화가 그 박스로 클래스 비중을 맞추면 안 된다 (2026-11-25,
    Gemini 리뷰 묶음 6).

    네 장을 반반으로 나눈다. `decoy` 에는 차 박스 20개가 있지만 전부 영역 아래라 라벨에는 하나도 없고, 라벨에 남는 차는
    `one`·`two` 의 하나씩뿐이다. 고치기 전에는 DB 의 박스(22개)로 비중을 맞춰 decoy 를 한쪽에, one·two 를 **함께** 반대쪽에
    넣었다 — 한 분할에는 차 라벨이 하나도 없었다(실제 DB 의 사본에서는 val 에 사람 라벨이 433개 중 6개였다)."""
    from autolabel import masks

    cfg.raw["train"].update(val_ratio=0.5, test_ratio=0)
    hashes = far_hashes(4, seed=5)
    decoy = add_image(plain_name(0), dhash=hashes[0],
                      boxes=[box(cls=2, cx=0.05 + 0.045 * k, cy=0.5, w=0.04, h=0.04) for k in range(20)])
    add_image(plain_name(1), dhash=hashes[1], boxes=[box(cls=0)])
    one = add_image(plain_name(2), dhash=hashes[2], boxes=[box(cls=2)])
    two = add_image(plain_name(3), dhash=hashes[3], boxes=[box(cls=2)])
    store.set_masks(decoy, [(0.0, 0.0, 1.0, 1.0)])

    assign, report = ensure_splits(cfg, store)
    assert sorted(report.counts.values()) == [2, 2]
    assert assign[one] != assign[two]                       # 라벨에 남는 차가 두 분할에 하나씩
    rects = store.masks_by_image()
    cars = {"train": 0, "val": 0}
    for im, boxes in store.approved_with_boxes():           # 라벨 파일에 들어갈 박스로 따로 센다(학습 세트와 같은 함수)
        keep, _ = masks.split_boxes(boxes, rects.get(im["id"], []))
        cars[assign[im["id"]]] += sum(1 for b in keep if b.cls == 2)
    assert cars == {"train": 1, "val": 1}
    # 보고의 클래스 비중도 라벨 기준이다 — 차는 반반(전에는 DB 박스로 20/22 대 2/22)
    assert report.shares["train"]["car"] == report.shares["val"]["car"] == 0.5


# ----------------------------------------------------------------- 카메라

def test_a_camera_goes_whole_and_pins_are_obeyed(cfg, store, add_image, singles):
    cfg.cameras.write_text(CAMERAS, encoding="utf-8")
    hashes = iter(far_hashes(30, seed=5))
    free = [add_image(f"a{plain_name(k)}", camera="cam-01", boxes=[box()], dhash=next(hashes)) for k in range(9)]
    held_out = [add_image(f"b{plain_name(k)}", camera="cam-02", boxes=[box()], dhash=next(hashes)) for k in range(6)]
    singles(50, seed=6)
    assign, report = ensure_splits(cfg, store)

    assert len({assign[i] for i in free}) == 1
    assert {assign[i] for i in held_out} == {"test"}
    assert report.cameras["cam-02"] == {"test": 6}
    assert len(report.cameras["cam-01"]) == 1


def test_a_pin_does_not_move_images_that_were_already_assigned(cfg, store, add_image, singles):
    cfg.cameras.write_text(CAMERAS, encoding="utf-8")
    hashes = far_hashes(4, seed=9)
    old = add_image("old.jpg", camera="cam-02", dhash=hashes[0], split="train")     # 고정을 적기 전에 train 이 됐다
    singles(30, seed=10)
    new = add_image("new.jpg", camera="cam-02", dhash=hashes[1])
    assign, report = ensure_splits(cfg, store)
    assert assign[old] == "train" and assign[new] == "test"
    assert report.moved == {} and list(report.pin_kept.values()) == [{"train": 1}]


def test_conflicting_pins_in_one_scene_stop_before_writing(cfg, store, add_image, singles):
    cfg.cameras.write_text(CAMERAS, encoding="utf-8")
    singles(20)
    add_image("x.jpg", camera="cam-02", dhash="00000000000000ff")       # test 고정
    add_image("y.jpg", camera="cam-03", dhash="00000000000000ff")       # train 고정인데 화면이 같다
    with pytest.raises(RuntimeError):
        ensure_splits(cfg, store)
    assert set(db_splits(store).values()) == {None}
    assert set(db_groups(store).values()) == {None}


def test_a_broken_camera_file_stops_the_split(cfg, store, add_image, singles):
    cfg.cameras.write_text("cameras:\n  cam-01:\n    kind: nonsense\n", encoding="utf-8")
    singles(10)
    add_image("x.jpg", camera="cam-01", dhash="00000000000000ff")
    with pytest.raises(RuntimeError):
        ensure_splits(cfg, store)
    assert set(db_splits(store).values()) == {None}


# ───────────── 2026-11-29 Gemini 리뷰 #6 ─────────────

def test_a_camera_keeps_its_split_while_its_only_approved_image_is_unapproved(cfg, store, add_image, singles):
    """카메라의 유일한 승인 이미지(train)를 잠시 검수 대기로 내린 사이 같은 카메라의 새 이미지를 승인해 분할하면, 그 새 이미지도 그
    카메라의 분할(train)로 간다(고치기 전 코드는 이 입력에서 test 로 보냈다) — 승인 이미지만 보던 때는 다른 분할로 가 다시 승인하면 한 카메라가 두 분할로 갈렸다."""
    singles(20)
    h = far_hashes(2, seed=7)
    first = add_image("x1.jpg", camera="cam-x", boxes=[box(cls=2)], dhash=h[0])
    ensure_splits(cfg, store)
    store.set_splits([(first, "train")])                                     # 그 카메라는 train 에 있다
    store.set_status(first, "pending")                                       # 잠시 내렸다
    second = add_image("x2.jpg", camera="cam-x", boxes=[box(cls=2)], dhash=h[1])
    assign, rep = ensure_splits(cfg, store)
    assert assign[second] == "train"
    store.set_status(first, "approved")
    assign, rep = ensure_splits(cfg, store)
    assert assign[first] == assign[second] == "train" and rep.cameras["cam-x"] == {"train": 2}


def test_reset_also_clears_unapproved_images(cfg, store, add_image, singles):
    """다시 나누기(reset)는 승인 아닌 이미지의 옛 분할·묶음도 비운다 — 남으면 다시 승인할 때 리셋 전 분할이 섞였고, 없앤 분할(test_ratio
    0)이 남아 있으면 그 뒤 분할이 '비율 설정에 없는 분할' 로 멈췄다."""
    ids = singles(30)
    ensure_splits(cfg, store)
    old_test = next(i for i, s in db_splits(store).items() if s == "test")
    store.set_status(old_test, "pending")
    cfg.raw["train"]["test_ratio"] = 0
    _, rep = ensure_splits(cfg, store, reset=True)
    assert rep.cleared >= 1 and db_splits(store)[old_test] is None and db_groups(store)[old_test] is None
    store.set_status(old_test, "approved")
    assign, _ = ensure_splits(cfg, store)                                    # 전에는 여기서 멈췄다
    assert assign[old_test] in ("train", "val") and set(assign.values()) <= {"train", "val"}
    assert len(assign) == len(ids)


def test_reset_clears_unapproved_images_even_with_nothing_approved(cfg, store, add_image, singles):
    """승인 이미지가 하나도 없어도 다시 나누기는 옛 분할·묶음을 비운다 (2026-12-09 Gemini 묶음 15 P3) — 전에는 '승인 없음' 에서
    먼저 돌아가 남은 test 분할이 다음에 승인할 때 그대로 섞였다."""
    ids = singles(30)
    ensure_splits(cfg, store)
    for i in ids:
        store.set_status(i, "pending")
    _, rep = ensure_splits(cfg, store, reset=True)
    assert rep.total == 0 and rep.cleared == len(ids)
    assert set(db_splits(store).values()) == {None} and set(db_groups(store).values()) == {None}


def test_reset_clears_an_image_approved_after_the_list_was_read(cfg, store, add_image, singles, monkeypatch):
    """다시 나누기가 승인 목록을 읽은 뒤 승인된 이미지도 옛 분할을 남기지 않는다 (2026-12-19 3차 리뷰 P2-03) — 전에는 다시 나눌 목록에도,
    '승인 아님' 비우기에도 들지 않아 리셋 전 test 분할이 그대로 남았다(학습한 장이 평가로·평가 장이 그대로). 그 장은 분할 없이 남아
    다음 분할이 새로 나눈다."""
    ids = singles(30)
    ensure_splits(cfg, store)
    late = next(i for i, s in db_splits(store).items() if s == "test")
    store.set_status(late, "pending")
    real = store.approved_class_counts

    def read_then_approve(*a, **k):
        items = real(*a, **k)
        store.set_status(late, "approved")                  # 목록을 읽은 바로 뒤에 승인했다
        return items

    monkeypatch.setattr(store, "approved_class_counts", read_then_approve)
    assign, rep = ensure_splits(cfg, store, reset=True)
    assert late not in assign and db_splits(store)[late] is None and db_groups(store)[late] is None
    monkeypatch.setattr(store, "approved_class_counts", real)
    assign, _ = ensure_splits(cfg, store)
    assert assign[late] in ("train", "val", "test") and len(assign) == len(ids)


def test_the_split_score_weighs_image_counts_without_any_box():
    """박스가 하나도 없으면(배경만) 장수 몫의 무게가 0 이라 어느 배정이든 점수가 0 으로 같았다 (2026-12-09 Gemini 묶음 15 P3) —
    흔들어 본 배정 가운데 장수 비율에 가까운 것을 고르게 무게는 1 을 남긴다."""
    from autolabel.split import _deviation

    groups = {f"g{i}": [{"counts": {}}] for i in range(10)}
    ratios = {"train": 0.7, "val": 0.15, "test": 0.15}
    near = {f"g{i}": s for i, s in enumerate(["train"] * 7 + ["val"] * 2 + ["test"])}
    far = {f"g{i}": "train" for i in range(10)}
    assert _deviation(groups, near, ratios) < _deviation(groups, far, ratios)


def test_images_without_any_box_still_spread_over_the_splits(cfg, store, add_image):
    """박스가 하나도 없는 데이터(배경만·전부 가려짐)도 장수 비율로 나뉜다 (2026-11-29, Gemini 리뷰 — 전에는 전부 train 이었다)."""
    for k, h in enumerate(far_hashes(40, 3)):
        add_image(plain_name(k), boxes=[], dhash=h)
    assign, _ = ensure_splits(cfg, store)
    got = {s: sum(1 for v in assign.values() if v == s) for s in ("train", "val", "test")}
    assert got["val"] >= 4 and got["test"] >= 3 and got["train"] >= 20


# ───────────── 출발 가중치가 배웠을 수 있는 새 카메라 (2026-12-17 리뷰) ─────────────

def _two_rounds(cfg, store, add_image, singles):
    """먼저 나뉜 카메라(test)·승인을 푼 카메라(val)가 있고, 새 카메라 셋이 들어온다 — 하나는 사람이 test 로 고정했다."""
    cfg.cameras.write_text(CAMERAS, encoding="utf-8")
    hashes = iter(far_hashes(12, seed=21))
    add_image("old1.jpg", camera="cam-old", dhash=next(hashes), split="test")
    store.set_status(add_image("off1.jpg", camera="cam-off", dhash=next(hashes), split="val"), "pending")
    singles(20, seed=22)
    for name in ("old2", "off2", "pin"):
        add_image(f"{name}.jpg", camera={"old2": "cam-old", "off2": "cam-off", "pin": "cam-02"}[name], dhash=next(hashes))
    # 새 카메라 — 이미 test 인 장면과 화면이 같아 test 로 따라간다
    shown = next(hashes)
    add_image("seen.jpg", dhash=shown, split="test")
    return [add_image(f"new{k}.jpg", camera="cam-01", dhash=shown) for k in range(2)]


def test_a_new_camera_in_val_or_test_is_announced(cfg, store, add_image, singles):
    """출발 가중치가 우리 데이터로 학습한 것이면, 처음 평가 분할로 간 카메라를 알린다 — 전에는 겹쳐도 말이 없었다."""
    cfg.raw["model"]["base"] = "weights/start_mine_10cls.pt"
    new = _two_rounds(cfg, store, add_image, singles)
    assign, report = ensure_splits(cfg, store)
    assert {assign[i] for i in new} == {"test"}                              # 배정은 바꾸지 않는다
    assert report.fresh_eval == {"cam-01": {"test": 2}}                      # 전부터 있던 카메라·사람이 고정한 카메라는 빼고
    line = next(x for x in report.summary().splitlines() if "처음 val·test 로 간 카메라" in x)
    assert "1대: cam-01 test 2" in line and "embed_overlap" in line
    _, again = ensure_splits(cfg, store)
    assert again.fresh_eval == {} and "처음 val·test" not in again.summary()  # 한 번만


def test_official_start_weights_need_no_such_notice(cfg, store, add_image, singles):
    cfg.raw["model"]["base"] = "weights/yolo26m.pt"                          # COCO — 우리 장소를 배운 적이 없다
    _two_rounds(cfg, store, add_image, singles)
    _, report = ensure_splits(cfg, store)
    assert report.fresh_eval == {} and report.cameras["cam-01"] == {"test": 2}


@pytest.mark.parametrize("base, notice", [
    ("weights/yolo26m-mine.pt", True),       # 12-18 Gemini 리뷰: 공식 계열 이름 뒤에 제 이름을 붙인 가중치를 공식으로 봐 알림이 꺼졌다
    ("custom.yaml", False),                  # 모델 설정(처음부터 만든다)은 계열 이름이 아니어도 우리 장소를 배운 적이 없다
    ("yolo26m.yaml", False),
])
def test_the_notice_follows_what_the_start_weights_could_have_seen(cfg, store, add_image, singles, base, notice):
    cfg.raw["model"]["base"] = base
    _two_rounds(cfg, store, add_image, singles)
    _, report = ensure_splits(cfg, store)
    assert report.fresh_eval == ({"cam-01": {"test": 2}} if notice else {})


def test_resplitting_announces_every_camera_it_puts_in_val_or_test(cfg, store, add_image, singles):
    cfg.raw["model"]["base"] = "weights/start_mine_10cls.pt"
    _two_rounds(cfg, store, add_image, singles)
    ensure_splits(cfg, store)
    _, report = ensure_splits(cfg, store, reset=True)
    free = {cam: {s: n for s, n in c.items() if s != "train"} for cam, c in report.cameras.items() if cam != "cam-02"}
    assert report.fresh_eval == {cam: c for cam, c in free.items() if c}
