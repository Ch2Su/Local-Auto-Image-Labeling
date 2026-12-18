"""2026-12-07 Gemini 묶음 13 — 돌연변이·엣지 검사에서 나온 결함과 테스트 공백.

결함(고친 것):
- 설정 검증이 YAML true/false 를 1.0/0.0 으로 받았다 — `predictor.keep_iou_setting`, `tiling.plain_class_iou`, `tiling.settings` 의
  grid·edge_px·min_side·overlap·cross_iou·class_iou(small_px·verify_px 는 이미 bool 을 막았다).
- `scoring.image_uncertainty` 가 conf NaN 에 NaN 을 돌려줬다 — 유한하지 않은 신뢰도는 가장 애매한 박스(1)로 센다.
- `tiling.zoom_conf`(확대 확인)가 `classes` 를 받지 않아 `detect(classes=)` 의 값이 거기까지 가지 않았다.

테스트 공백(AST 돌연변이가 살아남은 자리 — 고친 것은 없고 지금 동작을 못 박는다):
- tiling: `merge_cross` 의 같은 성분/다른 성분 기준·`max_det`·`min_conf` 경계, `tile_grid` 좌표, `run_component` 의 잘림(touch) 경계,
  `detect` 의 `max(w, h) > min_side`.
- predictor `_nms_merged`, grouping `dhash`(비트 차례·같은 값)·`close_pairs`(거리 경계·묶음 나누기)·폰 이름의 초,
  eta `tick` 의 버리는 호출·재는 중 숫자·마지막 epoch 알림, integrity `describe` 의 11장 이상,
  jobs 의 대기열에서 꺼낸 GPU 작업이 GPU 를 쥐는지·`on_line` 이 던지거나 먹은 줄.

가짜 모델은 받은 인자를 적고 정해 둔 검출을 돌려준다(torch 없이 `.cpu().numpy()` 만 흉내).
"""

from __future__ import annotations

import math
import threading
from types import SimpleNamespace

import numpy as np
import pytest

from autolabel import tiling
from autolabel.scoring import box_ambiguity, image_uncertainty
from autolabel.yolo_io import Box


class Cfg:
    def __init__(self, raw: dict):
        self.raw = raw

    def get(self, key: str, default=None):
        node = self.raw
        for part in key.split("."):
            if not isinstance(node, dict) or part not in node:
                return default
            node = node[part]
        return node


class Arr:
    def __init__(self, a):
        self.a = np.asarray(a, np.float32).reshape(-1, 6)

    def cpu(self):
        return self

    def numpy(self):
        return self.a


class FakeModel:
    """predict 의 인자를 적고, 크롭마다 `rows`(x1 y1 x2 y2 conf cls — 크롭 좌표)를 돌려준다."""

    def __init__(self, rows=()):
        self.rows = [list(r) for r in rows]
        self.calls: list[dict] = []
        self.names = {0: "person", 1: "car"}

    def predict(self, source=None, **kw):
        self.calls.append({"n": len(source), **kw})
        return [SimpleNamespace(boxes=SimpleNamespace(data=Arr(self.rows))) for _ in source]


# ================================================================= 설정의 bool

@pytest.mark.parametrize("key", ["grid", "edge_px", "min_side", "overlap", "cross_iou", "class_iou"])
@pytest.mark.parametrize("value", [True, False])
def test_tile_settings_refuse_yaml_booleans(key, value):
    with pytest.raises(ValueError, match=f"predict.tiles.{key}"):
        tiling.settings(Cfg({"predict": {"tiles": {key: value}}}))


def test_tile_settings_still_take_numbers_and_numeric_text():
    out = tiling.settings(Cfg({"predict": {"tiles": {"grid": 3, "overlap": "0.25", "edge_px": 0, "min_side": 0}}}))
    assert (out["grid"], out["overlap"], out["edge_px"], out["min_side"]) == (3, 0.25, 0, 0)


@pytest.mark.parametrize("value", [True, False])
def test_plain_class_iou_refuses_yaml_booleans(value):
    with pytest.raises(ValueError, match="predict.class_iou"):
        tiling.plain_class_iou(Cfg({"predict": {"class_iou": value}}))
    assert tiling.plain_class_iou(Cfg({"predict": {"class_iou": 0}})) == 0.0          # 0(끔)은 그대로 받는다


@pytest.mark.parametrize("value", [True, False])
def test_keep_iou_refuses_yaml_booleans(value):
    from autolabel.predictor import keep_iou_setting

    with pytest.raises(ValueError, match="predict.keep_iou"):
        keep_iou_setting(Cfg({"predict": {"keep_iou": value}}))
    assert keep_iou_setting(Cfg({"predict": {"keep_iou": 1}})) == 1.0


# ================================================================= 우선순위의 NaN

@pytest.mark.parametrize("bad", [float("nan"), float("inf"), float("-inf")])
def test_a_non_finite_confidence_counts_as_the_most_ambiguous_box(bad):
    assert box_ambiguity(bad, 0.3, 0.8) == 1.0
    got = image_uncertainty([0.95, bad])
    assert math.isfinite(got) and got == image_uncertainty([0.95, 0.0])


def test_box_ambiguity_bands_and_a_degenerate_band():
    assert [box_ambiguity(c, 0.3, 0.8) for c in (0.8, 0.3, 0.55)] == [0.0, 1.0, pytest.approx(0.5)]
    assert (box_ambiguity(0.5, 0.5, 0.5), box_ambiguity(0.49, 0.5, 0.5)) == (0.0, 1.0)


# ================================================================= 타일

def test_zoom_conf_passes_the_project_classes_to_the_model():
    img = np.zeros((200, 200, 3), np.uint8)
    for classes in (None, [0, 2]):
        model = FakeModel([[80, 80, 120, 120, 0.7, 0]])
        tiling.zoom_conf(model, img, [[90, 90, 110, 110]], zoom=64, device="cpu", classes=classes)
        assert [c["classes"] for c in model.calls] == [classes]


def test_detect_hands_its_classes_to_the_zoomed_check(monkeypatch):
    seen = []

    def fake_zoom(model, img, boxes, *, zoom, device, classes=None):
        seen.append(classes)
        return [1.0] * len(boxes)

    monkeypatch.setattr(tiling, "zoom_conf", fake_zoom)
    model = FakeModel([[20, 20, 30, 30, 0.9, 0]])
    img = np.zeros((300, 400, 3), np.uint8)
    tiling.detect(model, img, imgsz=640, device="cpu", conf=0.25, iou=0.6, max_det=300, grid=2, overlap=0.2,
                  edge_px=3, min_side=100, cross_iou=0.3, verify_px=64, classes=[0])
    assert seen == [[0]] and all(c["classes"] == [0] for c in model.calls)


@pytest.mark.parametrize("side, comps", [(100, 1), (99, 2)])
def test_tiles_start_only_above_min_side(side, comps):
    """`max(w, h) > min_side` — 같으면 통째 하나만 돈다."""
    model = FakeModel()
    tiling.detect(model, np.zeros((60, 100, 3), np.uint8), imgsz=640, device="cpu", conf=0.25, iou=0.6, max_det=300,
                  grid=2, overlap=0.2, edge_px=3, min_side=side, cross_iou=0.3)
    assert len(model.calls) == comps and model.calls[-1]["n"] == 1        # 마지막은 통째(크롭 하나)


def test_tile_grid_coordinates():
    assert tiling.tile_grid(100, 60, 2, 0.2) == [(0, 0, 56, 34), (44, 0, 100, 34), (0, 26, 56, 60), (44, 26, 100, 60)]
    assert tiling.tile_grid(100, 60, 2, 0.0) == [(0, 0, 50, 30), (50, 0, 100, 30), (0, 30, 50, 60), (50, 30, 100, 60)]


@pytest.mark.parametrize("x1, x2, touch", [
    (10, 53, [1, 0, 1, 0]),        # 오른쪽 안 경계(56) 에서 edge_px(3) 안 — 같으면 잘린 것
    (10, 52, [0, 0, 0, 0]),
    (3, 20, [0, 1, 0, 1]),         # 왼쪽 안 경계(44 에서 시작한 타일) — 3 이하이면 잘린 것
    (4, 20, [0, 0, 0, 0]),
])
def test_run_component_marks_boxes_cut_by_an_inner_tile_edge(x1, x2, touch):
    model = FakeModel([[x1, 10, x2, 20, 0.9, 0]])
    d, _ = tiling.run_component(model, np.zeros((60, 100, 3), np.uint8), "g2", overlap=0.2, edge_px=3, imgsz=640,
                                device="cpu")
    assert d[:, 6].astype(int).tolist() == touch
    assert d[1, 0] == x1 + 44 and d[2, 1] == 10 + 26                 # 타일 좌표 → 이미지 좌표


def test_run_component_full_never_marks_a_cut():
    model = FakeModel([[0, 0, 100, 60, 0.9, 0]])
    d, _ = tiling.run_component(model, np.zeros((60, 100, 3), np.uint8), "full", overlap=0.2, edge_px=3, imgsz=640,
                                device="cpu")
    assert d[:, 6].tolist() == [0]


def rows(*boxes):
    """(x1, x2, conf, cls, comp) → merge_cross 의 열 8개(y 는 0~10, touch 0)."""
    return np.array([[x1, 0, x2, 10, c, k, 0, comp] for x1, x2, c, k, comp in boxes], np.float32)


def test_merge_cross_uses_the_lower_bar_only_across_components():
    """IoU 0.43(가로로 4 어긋난 10×10) — 같은 성분끼리는 iou_same(0.6) 아래라 둘 다 남고, 다른 성분이면 iou_cross(0.3) 위라 하나만."""
    same = tiling.merge_cross(rows((0, 10, 0.9, 0, 0), (4, 14, 0.8, 0, 0)), 0.6, 0.3, 300, 0.25)
    cross = tiling.merge_cross(rows((0, 10, 0.9, 0, 1), (4, 14, 0.8, 0, 0)), 0.6, 0.3, 300, 0.25)
    other_cls = tiling.merge_cross(rows((0, 10, 0.9, 0, 1), (4, 14, 0.8, 1, 0)), 0.6, 0.3, 300, 0.25)
    assert (len(same), len(cross), len(other_cls)) == (2, 1, 2)
    assert cross[0, 4] == pytest.approx(0.9)


def test_merge_cross_stops_at_max_det_and_keeps_the_min_conf_itself():
    d = rows((0, 10, 0.9, 0, 0), (20, 30, 0.8, 0, 0), (40, 50, 0.7, 0, 0), (60, 70, 0.25, 0, 0))
    assert tiling.merge_cross(d, 0.6, 0.3, 2, 0.25)[:, 4].tolist() == pytest.approx([0.9, 0.8])
    assert len(tiling.merge_cross(d, 0.6, 0.3, 300, 0.25)) == 4                 # 0.25 는 문턱 그 자체 — 남는다
    assert len(tiling.merge_cross(d, 0.6, 0.3, 300, 0.26)) == 3


def test_merge_cross_a_removed_box_does_not_remove_others():
    """a(0.9)가 b(0.8)를 지우면, b 와만 겹치는 c(0.7)는 남는다 — 지워진 박스는 다른 박스를 못 지운다."""
    d = rows((0, 10, 0.9, 0, 0), (2, 12, 0.8, 0, 0), (9, 19, 0.7, 0, 0))
    assert tiling.merge_cross(d, 0.5, 0.5, 300, 0.25)[:, 4].tolist() == pytest.approx([0.9, 0.7])


# ================================================================= predictor._nms_merged

def test_nms_merged_only_touches_the_merged_classes_and_keeps_order():
    from autolabel.predictor import _nms_merged

    a, b = Box(2, 0.5, 0.5, 0.2, 0.2, 0.6), Box(2, 0.5, 0.5, 0.2, 0.2, 0.9)        # 같은 자리 — 낮은 a 를 지운다
    p1, p2 = Box(0, 0.2, 0.2, 0.1, 0.1, 0.8), Box(0, 0.2, 0.2, 0.1, 0.1, 0.7)      # 합치지 않은 클래스 — 둘 다 남는다
    c = Box(2, 0.9, 0.9, 0.1, 0.1, None)                                            # 신뢰도 없음(0 으로) — 겹치지 않아 남는다
    assert _nms_merged([p1, a, p2, b, c], {2}, 0.5) == [p1, p2, b, c]
    assert _nms_merged([p1, a, p2, b, c], set(), 0.5) == [p1, a, p2, b, c]
    from autolabel.predictor import _iou_xywh

    near = Box(2, 0.5 + 0.2 / 3, 0.5, 0.2, 0.2, 0.5)                                # b 와 IoU 0.5 언저리
    edge = _iou_xywh(b, near)
    assert _nms_merged([b, near], {2}, edge) == [b]                                 # 문턱과 같으면 지운다(≥)
    assert _nms_merged([b, near], {2}, edge + 1e-9) == [b, near]


# ================================================================= grouping

def test_dhash_bit_order_and_equal_neighbours(tmp_path):
    """9×8 그림(줄이지 않는다) — 오른쪽이 더 밝으면 1, 같으면 0. 첫 줄이 맨 앞 8비트다."""
    from PIL import Image

    from autolabel.grouping import dhash

    def save(name, rowsv):
        p = tmp_path / name
        Image.fromarray(np.array(rowsv, np.uint8), "L").save(p)
        return p

    up, down, flat = list(range(0, 90, 10)), list(range(80, -10, -10)), [50] * 9
    assert dhash(save("up.png", [up] * 8)) == "f" * 16
    assert dhash(save("flat.png", [flat] * 8)) == "0" * 16
    assert dhash(save("top.png", [up] + [down] * 7)) == "ff" + "0" * 14
    assert dhash(save("last.png", [down] * 7 + [up])) == "0" * 14 + "ff"


def test_close_pairs_distance_edge_and_blocks():
    from autolabel.grouping import DHASH_MAX, close_pairs

    h = [f"{0:016x}", f"{(1 << DHASH_MAX) - 1:016x}", f"{(1 << (DHASH_MAX + 1)) - 1:016x}"]
    for block in (1, 2, 512):
        assert close_pairs([1, 2, 3], h, block=block) == [(1, 2), (2, 3)]
    assert close_pairs([], []) == []


def test_close_pairs_finds_exactly_what_the_bit_by_bit_comparison_found():
    """2026-12-18 2차 리뷰 P3-02 — 비트를 하나씩 펼쳐 견주던 것(block × N × 64 바이트)을 64비트 XOR 의 1 비트 수로 바꾸고 쌍을 차례로
    내게 했다. 같은 쌍을 같은 차례로 내는가 — 옛 식을 그대로 옮겨 둔 것과 견준다(높은 비트·같은 해시·블록 경계 포함)."""
    import random

    import numpy as np

    from autolabel.grouping import close_pairs, iter_close_pairs

    def old(ids, hashes, max_dist, block):
        arr = np.array([int(x, 16) for x in hashes], dtype=np.uint64)
        bits = np.unpackbits(arr.view(np.uint8).reshape(-1, 8)[:, ::-1], axis=1)
        out = []
        for s in range(0, len(ids), block):
            e = min(s + block, len(ids))
            d = (bits[s:e, None, :] != bits[None, :, :]).sum(axis=2)
            out += [(ids[s + a], ids[b]) for a, b in np.argwhere(d <= max_dist) if s + a < b]
        return out

    rng = random.Random(1207)
    base = [rng.getrandbits(64) for _ in range(12)]
    vals = [v ^ sum(1 << rng.randrange(64) for _ in range(rng.randrange(5))) for v in base for _ in range(25)]
    vals += [0xFFFFFFFFFFFFFFFF, 0xFFFFFFFFFFFFFFFE, 0x8000000000000000, 0, 0]
    hashes = [f"{v:016x}" for v in vals]
    ids = [1000 + 3 * k for k in range(len(vals))]
    for max_dist, block in ((0, 7), (2, 64), (6, 512), (3, 1)):
        want = old(ids, hashes, max_dist, block)
        assert close_pairs(ids, hashes, max_dist, block) == want and list(iter_close_pairs(ids, hashes, max_dist, 97)) == want
    assert len(old(ids, hashes, 6, 512)) > 100


def test_phone_names_count_seconds_of_the_day():
    from autolabel.grouping import name_series

    assert name_series("20261101_120530.jpg") == ("phone 20261101", 12 * 3600 + 5 * 60 + 30)


# ================================================================= eta

def test_tick_ignores_empty_backwards_and_final_validation_calls():
    from autolabel.eta import EpochClock

    t = iter(range(0, 10_000, 30))
    c = EpochClock(min_epochs=3, clock=lambda: next(t))
    assert [c.tick(0, 0), c.tick(0, 10), c.tick(11, 10), c.tick("x", 10)] == [None] * 4
    texts = [c.tick(k, 10)["text"] for k in (1, 2, 3)]
    assert texts == ["남은 시간 재는 중 — epoch 3개 더 (epoch 1/10)", "남은 시간 재는 중 — epoch 2개 더 (epoch 2/10)",
                     "남은 시간 재는 중 — epoch 1개 더 (epoch 3/10)"]
    assert c.tick(3, 10) is None and c.tick(2, 10) is None


def test_the_last_epoch_is_not_announced_even_as_the_first_estimate():
    from autolabel.eta import EpochClock

    t = iter(range(0, 10_000, 30))
    c = EpochClock(min_epochs=1, clock=lambda: next(t))
    c.tick(1, 2)
    est = c.tick(2, 2)
    assert est["remaining_s"] == 0 and c.announce(est) is None
    c2 = EpochClock(min_epochs=1, clock=lambda: next(t))
    c2.tick(1, 3)
    assert c2.announce(c2.tick(2, 3)).startswith("[남은 시간] epoch 2/3")


# ================================================================= integrity.describe

def test_describe_lists_ten_image_ids_and_counts_the_rest():
    from autolabel.integrity import Found, describe

    eleven = describe(Found(rows={"odd_boxes": [(k, 100 + k) for k in range(11)] + [(99, None)]}), "x.db")
    assert "박스 12개 (이미지 id " + ", ".join(str(100 + k) for k in range(10)) + " 외 1장 · image_id 가 정수가 아닌 줄 1개)" in eleven
    ten = describe(Found(rows={"odd_boxes": [(k, 100 + k) for k in range(10)]}), "x.db")
    assert "외" not in ten.split("\n")[1] and "109)" in ten


# ================================================================= jobs

def test_a_gpu_job_started_from_the_queue_holds_the_gpu():
    """대기열에서 꺼낸 GPU 작업도 GPU 를 쥔다 — 그 사이 다른 프로젝트의 GPU 작업은 거절된다(꺼낼 때 `_claim_gpu`)."""
    from autolabel import jobs as jobs_mod
    from autolabel.jobs import JobManager

    mine, other = JobManager("이"), JobManager("다른")
    first, second = threading.Event(), threading.Event()
    started = threading.Event()

    def scan(job):
        assert first.wait(10)
        return {}

    def predict(job):
        started.set()
        assert second.wait(10)
        return {}

    try:
        mine.start("scan", scan)
        assert mine.submit("predict", predict, key="predict:1")[0] == "queued"
        first.set()
        assert started.wait(10)
        with pytest.raises(RuntimeError):
            other.start("train", lambda job: {})
        second.set()
        for _ in range(1000):
            if not mine.busy and not mine.queue():
                break
            threading.Event().wait(0.01)
        job = other.start("train", lambda job: {})          # 놓은 뒤에는 시작한다
        for _ in range(1000):
            if job.status != "running":
                break
            threading.Event().wait(0.01)
        assert job.status == "done"
    finally:
        first.set()
        second.set()
        jobs_mod._release_gpu()


def test_an_on_line_hook_that_raises_or_eats_lines_does_not_break_the_log():
    from test_jobs import LF, run_job

    def hook(man, job):
        def on_line(line):
            if line.startswith("boom"):
                raise ValueError("hook")
            return line.startswith("EPOCH")
        job.on_line = on_line

    log = run_job([hook, "start" + LF, "boom line" + LF, "EPOCH_DONE=1/3" + LF, "end" + LF])
    assert log == ["start", "boom line", "end"]
