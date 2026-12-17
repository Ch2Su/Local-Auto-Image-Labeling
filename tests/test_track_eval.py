"""tools/track_eval.py — 트랙 끊김을 정답 없이 재는 수치(2026-12-02, docs/tracking.md 1단계).

모델·영상 없이 검출 목록(`Det`)을 손으로 만들어 `summarize` 의 각 수치를 본다. 트래커 설정 쓰기(`tracker_yaml`)는 Ultralytics 에 든
yaml 을 읽기만 한다(lap 이 없어도 된다).
"""

from __future__ import annotations

import sys

import pytest
import yaml

from helpers import ROOT

sys.path.insert(0, str(ROOT / "tools"))

import track_eval as te  # noqa: E402
from track_eval import Det  # noqa: E402

W, H = 1280, 720
DT = 1 / 30


def path(tid, f0, f1, x0=300.0, y0=300.0, vx=0.0, vy=0.0, w=60.0, h=40.0, cls="car", conf=0.9):
    """f0..f1(포함) 프레임 동안 (x0, y0) 에서 프레임마다 (vx, vy) 씩 가는 박스."""
    out = []
    for f in range(f0, f1 + 1):
        cx, cy = x0 + vx * (f - f0), y0 + vy * (f - f0)
        out.append(Det(f, tid, cls, conf, cx - w / 2, cy - h / 2, cx + w / 2, cy + h / 2))
    return out


def test_stride_and_buffer_follow_the_processing_rate():
    assert te.plan_stride(30, 30) == 1
    assert te.plan_stride(30, 10) == 3
    assert te.plan_stride(29.97, 5) == 6
    assert te.plan_stride(60, 30) == 2
    assert te.plan_stride(15, 30) == 1          # 원본보다 촘촘히는 못 간다
    assert te.plan_stride(0, 30) == 1
    assert te.buffer_frames(1.0, 30) == 30
    assert te.buffer_frames(1.0, 5) == 5        # 같은 1초 — stride 를 키워도 기다리는 시간이 같게
    assert te.buffer_frames(0.01, 5) == 1


def test_size_bins_scale_to_the_input_size():
    d = Det(0, 1, "car", 0.9, 0, 0, 100, 40)    # 짧은 변 40px, 1280 → 640 이면 20px
    assert te.short_side(d, W, H, 640) == 20
    assert te.size_bin(20) == "16-32"
    assert te.size_bin(5) == "<16"
    assert te.size_bin(64) == "64+"
    assert te.size_bins() == ["<16", "16-32", "32-64", "64+"]


def test_a_gap_on_the_same_path_is_one_break():
    a = path(1, 0, 20, x0=300, vx=5)
    b = path(2, 30, 60, x0=300 + 5 * 30, vx=5)    # 10 프레임 쉬고 같은 길로
    tracks = te.group_tracks(a + b)
    br = te.find_breaks(tracks, 90, DT, W, H)
    assert [(x["end"], x["start"]) for x in br] == [(1, 2)]
    assert abs(br[0]["gap_s"] - 10 * DT) < 1e-3


def test_a_track_ending_on_a_box_without_size_is_not_a_break_and_does_not_crash():
    """끝 박스의 폭·높이가 0 이면(좌표가 한 점 — 추적기가 그렇게 낼 수 있다) 거리를 그 크기로 나눌 수 없다 — 전에는 ZeroDivisionError 로
    통째로 멈췄다(2026-12-09 Gemini 묶음 15 P3). 그 끝은 짝을 찾지 않고 나머지는 그대로 센다."""
    a = path(1, 0, 20, x0=300, vx=5)
    b = path(2, 30, 60, x0=300 + 5 * 30, vx=5)
    dot = path(3, 0, 20, x0=600, w=0, h=0)          # 한 점으로 끝난다
    c = path(4, 30, 60, x0=600)
    tracks = te.group_tracks(a + b + dot + c)
    assert [(x["end"], x["start"]) for x in te.find_breaks(tracks, 90, DT, W, H)] == [(1, 2)]


def test_far_or_differently_sized_or_late_starts_are_not_breaks():
    a = path(1, 0, 20, x0=300)
    far = path(2, 25, 60, x0=600)                 # 박스 긴 변(60)의 다섯 배 떨어짐
    big = path(3, 25, 60, x0=300, w=150, h=100)   # 넓이 제곱근 비 2.5
    late = path(4, 90, 120, x0=300)               # 70 프레임(2.3초) 뒤
    tracks = te.group_tracks(a + far + big + late)
    assert te.find_breaks(tracks, 150, DT, W, H) == []


def test_tracks_at_the_frame_edge_or_the_clip_ends_are_left_out():
    edge_end = path(1, 0, 20, x0=1280 - 31)       # 오른쪽 끝에 닿은 채 끝남 — 화면 밖으로 나감
    edge_new = path(2, 25, 60, x0=1280 - 31)
    at_end = path(3, 0, 89, x0=300)               # 영상 끝까지
    from_start = path(4, 0, 50, x0=700)           # 영상 처음부터 — 이 시작은 끊김의 뒤쪽이 될 수 없다
    early_end = path(5, 0, 0, x0=700)
    tracks = te.group_tracks(edge_end + edge_new + at_end + from_start + early_end)
    assert te.find_breaks(tracks, 90, DT, W, H) == []


def test_one_start_pairs_with_one_end_only():
    a = path(1, 0, 20, x0=300)
    b = path(2, 0, 22, x0=305)                    # 거의 같은 자리에서 끝난 둘
    c = path(3, 30, 60, x0=301)
    br = te.find_breaks(te.group_tracks(a + b + c), 90, DT, W, H)
    assert len(br) == 1 and br[0]["start"] == 3 and br[0]["end"] == 1   # 더 가까운 쪽(예측 자리 거리)


def test_class_flicker_counts_changes_on_tracks_longer_than_a_second():
    t = path(1, 0, 39)
    t = [d if d.f < 10 or d.f >= 20 else Det(d.f, d.tid, "truck", d.conf, d.x1, d.y1, d.x2, d.y2) for d in t]
    short = [Det(d.f, 2, "bus" if d.f % 2 else "car", d.conf, d.x1, d.y1 + 200, d.x2, d.y2 + 200) for d in path(2, 0, 10)]
    s = te.summarize(t + short, 60, DT, W, H, 640)
    assert s["flicker"]["eligible"] == 1                       # 11 프레임(0.37초) 트랙은 빼고
    assert s["flicker"]["changed"] == 1 and s["flicker"]["changes"] == 2
    assert abs(s["flicker"]["majority_sum"] - 30 / 40) < 1e-9
    assert s["transitions"] == {"car>truck": 1, "truck>car": 1}
    assert s["by_class"]["car"]["flicker"] == 1


def test_dual_tracks_are_overlapping_vehicles_of_different_classes():
    car = path(1, 0, 9)
    truck = path(2, 0, 9, cls="truck", x0=302)
    person = path(3, 0, 9, cls="person", x0=300)               # 사람과 차는 실제로 겹친다 — 세지 않는다
    same = path(4, 0, 9, x0=301)                               # 같은 클래스끼리는 트래커·NMS 몫
    pairs, frames = te.dual_pairs(car + truck + person + same)
    assert pairs == {(1, 2), (2, 4)} and frames == 10


def test_still_tracks_stay_near_their_anchor_for_long_enough():
    still = path(1, 0, 330, vx=0.02)                            # 11초 동안 6.6px — 박스 높이 40 의 1/4 안
    moving = path(2, 0, 330, x0=100, y0=500, vx=1.0)
    s = te.summarize(still + moving, 331, DT, W, H, 640, still_s=10.0)
    assert s["still"] == 1 and s["by_class"]["car"]["still"] == 1
    assert te.still_span(moving, DT) < 1.0


def test_summary_and_aggregate_add_up():
    a = path(1, 0, 20, x0=300, vx=5)
    b = path(2, 30, 60, x0=450, vx=5)
    c = path(3, 0, 89, x0=700, y0=500, w=20, h=12)              # 짧은 변 12 → 640 기준 6px
    s1 = te.summarize(a + b + c, 90, DT, W, H, 640)
    assert s1["tracks"] == 3 and s1["breaks"] == 1
    assert s1["by_size"]["<16"] == {"tracks": 1, "breaks": 0}
    assert s1["by_size"]["16-32"] == {"tracks": 2, "breaks": 1}  # 40px → 20px
    assert s1["concurrent_median"] == 2
    s1["ms_per_frame"] = 10.0
    s2 = te.summarize(path(9, 0, 5), 30, DT, W, H, 640)
    s2["ms_per_frame"] = 20.0
    agg = te.aggregate([s1, s2])
    assert agg["tracks"] == 4 and agg["breaks"] == 1 and agg["break_rate"] == 0.25
    assert agg["by_size"]["16-32"]["rate"] == round(1 / 3, 3)
    assert agg["short_share"] == 0.5                             # 0.7초·0.2초 / 1초 넘는 둘
    assert agg["ms_per_frame"] == 15.0
    c1 = te.compact(s1)
    assert "lengths_s" not in c1 and c1["len_median_s"] == 1.03


def test_coverage_is_confident_detections_that_came_out_as_tracks():
    t = path(1, 0, 9, conf=0.9) + path(2, 0, 9, x0=700, conf=0.2)    # 둘째 트랙은 0.25 아래 — 몫에 안 든다
    s1 = te.summarize(t, 10, DT, W, H, 640, raw25=40)
    assert s1["tracked25"] == 10 and s1["raw25"] == 40
    s2 = te.summarize(path(3, 0, 9), 10, DT, W, H, 640, raw25=10)
    agg = te.aggregate([s1, s2])
    assert (agg["raw25"], agg["tracked25"], agg["coverage"]) == (50, 20, 0.4)
    old = te.summarize(path(4, 0, 9), 10, DT, W, H, 640)                # 세지 않은 실행은 몫을 비운다
    assert te.aggregate([old])["coverage"] is None


def test_before_tracker_drops_cross_class_vehicle_duplicates_and_counts():
    import numpy as np
    import torch
    from types import SimpleNamespace
    from ultralytics.engine.results import Results

    names = {0: "car", 1: "truck", 2: "person"}
    boxes = torch.tensor([
        [100, 100, 200, 160, 0.9, 0],     # car
        [102, 101, 201, 161, 0.5, 1],     # 같은 차를 truck 으로 — 지운다
        [100, 100, 200, 160, 0.8, 2],     # 사람은 차와 겹쳐도 남긴다
        [400, 100, 500, 160, 0.2, 1],     # 다른 자리 truck — 남지만 0.25 아래라 세지 않는다
    ])
    res = Results(np.zeros((480, 720, 3), np.uint8), path="v.mp4", names=names, boxes=boxes)
    empty = Results(np.zeros((480, 720, 3), np.uint8), path="v.mp4", names=names, boxes=torch.zeros((0, 6)))
    pred = SimpleNamespace(results=[res, empty])
    raw: list[int] = []
    te.before_tracker(pred, raw, frozenset({0, 1}), 0.6, dedup=True)
    assert pred.results[0].boxes.cls.int().tolist() == [0, 2, 1] and raw == [2, 0]

    pred = SimpleNamespace(results=[res])
    raw = []
    te.before_tracker(pred, raw, frozenset({0, 1}), 0.6, dedup=False)  # 끄면 그대로 넘기고 세기만
    assert len(pred.results[0].boxes) == 4 and raw == [3]


def test_groups_come_from_the_review_sheet_and_the_camera_folder(tmp_path):
    sheet = tmp_path / "review.tsv"
    sheet.write_text("its_id\tvisible\tnote\n999001\tO\t공사\n999002\tX\t\n", encoding="utf-8")   # 지어낸 번호(test_camera_key_privacy)
    review = te.read_review(sheet)
    assert review == {"999001": "O", "999002": "X"}
    assert te.group_of(tmp_path / "its-999001_20260102_030405.mp4", review) == "its_seen"
    assert te.group_of(tmp_path / "its-999002_20260102_030405.mp4", review) == "its_unseen"
    assert te.group_of(tmp_path / "its-999003_20260102_030405.mp4", review) == "its"
    assert te.group_of(tmp_path / "videos" / "hw-04" / "a.mp4", review) == "rp_hw04"
    assert te.group_of(tmp_path / "videos" / "hw-01" / "a.mp4", review) == "rp_other"
    assert te.read_review(tmp_path / "none.tsv") == {}


def test_tracker_yaml_changes_only_the_buffer(tmp_path):
    import ultralytics
    from pathlib import Path

    src = Path(ultralytics.__file__).parent / "cfg" / "trackers" / "bytetrack.yaml"
    out = te.tracker_yaml("bytetrack", 7, tmp_path)
    a = yaml.safe_load(src.read_text(encoding="utf-8"))
    b = yaml.safe_load(out.read_text(encoding="utf-8"))
    assert b.pop("track_buffer") == 7
    a.pop("track_buffer")
    assert a == b


def test_tracker_settings_can_be_changed_by_name_and_typos_stop(tmp_path):
    import pytest

    sets = te.parse_sets(["fuse_score=false", " match_thresh = 0.9 "])
    assert sets == {"fuse_score": "false", "match_thresh": "0.9"}
    b = yaml.safe_load(te.tracker_yaml("bytetrack", 30, tmp_path, sets).read_text(encoding="utf-8"))
    assert b["fuse_score"] is False and b["match_thresh"] == 0.9 and b["track_buffer"] == 30
    assert sets == {"fuse_score": "false", "match_thresh": "0.9"}             # 넘긴 사전은 그대로
    with pytest.raises(SystemExit):
        te.tracker_yaml("bytetrack", 30, tmp_path, {"fuse_scor": "false"})    # 없는 키는 조용히 지나가지 않는다
    for bad in (["track_buffer=60"], ["fuse_score"], ["fuse_score=a;b"], ["Fuse=1"]):
        with pytest.raises(SystemExit):
            te.parse_sets(bad)


def test_find_videos_takes_folders_and_files(tmp_path):
    (tmp_path / "x").mkdir()
    for n in ("x/a.mp4", "x/b.MKV", "x/c.txt", "d.avi"):
        (tmp_path / n).write_bytes(b"")
    got = te.find_videos([str(tmp_path / "x"), str(tmp_path / "d.avi")])
    assert [p.name for p in got] == ["a.mp4", "b.MKV", "d.avi"]


def test_project_classes_stops_when_the_config_classes_is_not_a_name_list(tmp_path):
    """DB 에 클래스가 없으면 설정의 classes 를 쓴다 — 그대로 list() 해 'abc' 면 'a'·'b'·'c' 를 프로젝트 클래스로 읽어 모델 클래스를 하나도
    잇지 못했고 숫자면 TypeError 였다(2026-12-05 3988424 독립 검증 seed-6). 이제 무엇이 틀렸는지 말하고 멈춘다."""
    import pytest

    from autolabel.config import Config

    db = str(tmp_path / "none" / "labeling.db")                              # DB 가 없다 — 설정의 classes 를 쓴다
    for bad in ("abc", 5, ["car", None]):
        with pytest.raises(SystemExit, match=r"설정 파일\(c.yaml\)의 classes"):
            te.project_classes(Config({"data": {"db": db}, "classes": bad}, tmp_path / "c.yaml"))
    assert te.project_classes(Config({"data": {"db": db}, "classes": ["car", "bus"]}, tmp_path / "c.yaml")) == ["car", "bus"]


def test_find_videos_stops_on_two_videos_with_the_same_name(tmp_path):
    """하위 폴더의 같은 이름 영상은 `<이름>.csv`·summary 를 서로 덮었다 — 확장자·대소문자만 다른 것도. 같은 파일을 두 번 준 것은 하나다."""
    for n in ("x/a.mp4", "y/a.mp4", "z/B.mp4", "z/b.avi", "w/c.mp4"):
        (tmp_path / n).parent.mkdir(exist_ok=True)
        (tmp_path / n).write_bytes(b"")
    for dirs in (["x", "y"], ["z"]):
        with pytest.raises(SystemExit, match="이름이 같은 영상"):
            te.find_videos([str(tmp_path / d) for d in dirs])
    got = te.find_videos([str(tmp_path / "w"), str(tmp_path / "w" / "c.mp4")])
    assert [p.name for p in got] == ["c.mp4"]


@pytest.mark.parametrize("tag", ["../x", "..", ".", "a/b", "a\\b", "C:x", ""])
def test_a_tag_must_be_one_folder_name(tag):
    assert te.tag_problem(tag)


def test_plain_tags_are_fine():
    assert te.tag_problem("base") is None and te.tag_problem("best_botsort_f10_s1280_b2_dd_fuse_score=False") is None


def test_a_break_off_the_frame_gives_a_blank_crop_not_a_crash(tmp_path, monkeypatch):
    import cv2
    import numpy as np

    class Cap:
        def __init__(self, _path):
            pass

        def set(self, *_a):
            pass

        def read(self):
            return True, np.zeros((360, 640, 3), np.uint8)

        def release(self):
            pass

    monkeypatch.setattr(cv2, "VideoCapture", Cap)
    tracks = {1: [Det(0, 1, "car", 0.9, 5000, 300, 5004, 304)], 2: [Det(5, 2, "car", 0.9, 5001, 300, 5005, 304)]}
    s = {"break_list": [{"end": 1, "start": 2, "gap_s": 0.1, "dist": 1.0}]}
    assert te.make_sheet([(tmp_path / "v.mp4", s, tracks, 1)], tmp_path / "s.jpg", 1) == 1


def test_the_sheet_is_written_under_a_folder_with_a_korean_name(tmp_path, monkeypatch):
    """시트는 한글 폴더 아래에도 생긴다 (2026-12-09 Gemini 묶음 15 P2-12) — `cv2.imwrite` 는 Windows 에서 ASCII 가 아닌 경로면 아무 말 없이
    False 만 돌려줘 CSV 만 남고 그림이 없었다. 이제 인코딩한 바이트를 파이썬으로 쓴다(`write_jpg`) — 읽어 되돌려 같은 크기인지 본다."""
    import cv2
    import numpy as np

    class Cap:
        def __init__(self, _path):
            pass

        def set(self, *_a):
            pass

        def read(self):
            return True, np.full((360, 640, 3), 90, np.uint8)

        def release(self):
            pass

    monkeypatch.setattr(cv2, "VideoCapture", Cap)
    out = tmp_path / "추적 시트" / "끊김.jpg"
    out.parent.mkdir()
    tracks = {1: [Det(0, 1, "car", 0.9, 100, 100, 160, 140)], 2: [Det(5, 2, "car", 0.9, 102, 100, 162, 140)]}
    s = {"break_list": [{"end": 1, "start": 2, "gap_s": 0.1, "dist": 1.0}]}
    assert te.make_sheet([(tmp_path / "v.mp4", s, tracks, 1)], out, 1) == 1
    img = cv2.imdecode(np.fromfile(str(out), np.uint8), cv2.IMREAD_COLOR)
    assert img is not None and img.shape[0] == 184 and out.with_suffix(".csv").is_file()
