"""tools/track_compare.py — 두 추적 실행을 맞대어 한쪽만 이은 곳(ID 바뀜 후보)을 찾기 (2026-12-02, docs/tracking.md '정할 것' 2).

검출 목록을 손으로 만들어 짝짓기·이은 곳의 종류(함께 나온 적 있는 두 트랙을 건너뛴 cross · 끊김을 이은 repair)·합계·시트 고르기를
본다. 영상·모델 없이 돈다.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

from helpers import ROOT

sys.path.insert(0, str(ROOT / "tools"))

import track_compare as tc  # noqa: E402
import track_eval as te  # noqa: E402
from track_eval import Det  # noqa: E402

DT = 1 / 30


def box(f, tid, x, y=300.0, w=60.0, h=40.0, cls="car"):
    return Det(f, tid, cls, 0.9, x - w / 2, y - h / 2, x + w / 2, y + h / 2)


def test_same_detections_pair_up_one_to_one_above_the_iou():
    base = [box(0, 1, 300), box(0, 2, 330), box(1, 1, 300)]
    other = [box(0, 7, 301), box(0, 8, 329), box(0, 9, 700), box(1, 7, 302)]
    m = tc.match_frames(base, other, 0.5)
    assert m == {(0, 7): 1, (0, 8): 2, (1, 7): 1}               # 멀리 있는 9 는 짝 없음, 7·8 이 같은 기준을 나눠 갖지 않음


def test_a_join_across_a_base_break_is_a_repair():
    base = [box(f, 1, 300 + f) for f in range(0, 10)] + [box(f, 2, 300 + f) for f in range(14, 30)]
    other = [box(f, 5, 300 + f) for f in range(0, 30)]            # 끊김 자리(10–13)도 견줄 쪽만 잡았다
    joins = tc.find_joins(base, other, tc.match_frames(base, other), DT)
    assert len(joins) == 1
    j = joins[0]
    assert (j["A"], j["B"], j["kind"], j["together"]) == (1, 2, "repair", 0)
    assert (j["a"].f, j["b"].f) == (9, 14) and abs(j["gap_s"] - 5 * DT) < 1e-3   # 기준이 못 잡은 사이의 검출은 건너뛴다


def test_jumping_between_two_tracks_seen_together_is_a_cross():
    car1 = [box(f, 1, 300 + 2 * f) for f in range(0, 30)]
    car2 = [box(f, 2, 360 + f, y=330) for f in range(0, 30)]      # 기준은 두 차를 내내 따로 잡았다
    other = [box(f, 5, 300 + 2 * f) for f in range(0, 15)] + [box(f, 5, 360 + f, y=330) for f in range(15, 30)] + \
        [box(f, 6, 360 + f, y=330) for f in range(0, 15)] + [box(f, 6, 300 + 2 * f) for f in range(15, 30)]
    joins = tc.find_joins(car1 + car2, other, tc.match_frames(car1 + car2, other), DT)
    assert [(j["other_tid"], j["A"], j["B"], j["kind"]) for j in joins] == [(5, 1, 2, "cross"), (6, 2, 1, "cross")]
    assert joins[0]["together"] == 30 and joins[0]["a_after"] and joins[0]["b_before"]


def test_base_losing_and_refinding_a_track_is_not_a_cross():
    # 기준: A 가 0–9 · 20–29, 그 사이 B 가 12–17 (같은 차의 임시 트랙) — A·B 는 같은 프레임에 나온 적이 없다
    base = [box(f, 1, 300) for f in list(range(0, 10)) + list(range(20, 30))] + [box(f, 2, 300) for f in range(12, 18)]
    other = [box(f, 5, 300) for f in range(0, 30)]
    joins = tc.find_joins(base, other, tc.match_frames(base, other), DT)
    assert [j["kind"] for j in joins] == ["repair", "repair"]
    assert joins[0]["a_after"]                                    # 'A 가 b 뒤에도 보인다' 는 참이지만 cross 가 아니다


def test_a_one_frame_visit_to_another_track_is_not_lasting():
    car1 = [box(f, 1, 300 + 2 * f) for f in range(0, 40)]
    car2 = [box(f, 2, 330 + 2 * f, y=310) for f in range(0, 40)]
    # 견줄 쪽 트랙이 프레임 20 하나만 car2 에 붙었다 돌아온다(A→B→A)
    other = [box(f, 5, 330 + 2 * f, y=310) if f == 20 else box(f, 5, 300 + 2 * f) for f in range(0, 40)] + \
        [box(f, 6, 330 + 2 * f, y=310) for f in range(0, 40) if f != 20]
    joins = tc.find_joins(car1 + car2, other, tc.match_frames(car1 + car2, other), DT, min_run_s=0.5)
    mine = [j for j in joins if j["other_tid"] == 5]
    assert [(j["A"], j["B"], j["kind"]) for j in mine] == [(1, 2, "cross"), (2, 1, "cross")]
    assert not any(j["lasting"] for j in mine)
    assert mine[0]["a_run_s"] == round(20 * DT, 3) and mine[0]["b_run_s"] == round(DT, 3)


def test_same_base_track_or_unmatched_detections_make_no_join():
    base = [box(f, 1, 300) for f in range(0, 20)]
    other = [box(f, 5, 300) for f in range(0, 20)] + [box(f, 6, 800) for f in range(0, 20)]
    assert tc.find_joins(base, other, tc.match_frames(base, other), DT) == []


def test_summaries_add_up_and_size_uses_the_smaller_box():
    j_small = {"kind": "cross", "a": box(0, 1, 300, w=20, h=12), "b": box(1, 1, 300), "lasting": True}
    j_big = {"kind": "repair", "a": box(0, 2, 300, w=200, h=140), "b": box(1, 2, 300, w=200, h=140), "lasting": False}
    s = tc.summarize_joins([j_small, j_big], 0.5, 1280, 720, 640)
    assert (s["joins"], s["cross"], s["repair"], s["cross_per_min"]) == (2, 1, 1, 2.0)
    assert (s["cross_lasting"], s["repair_lasting"]) == (1, 0)
    assert s["by_size"]["<16"] == {"cross": 1} and s["by_size"]["64+"] == {"repair": 1}
    s["minutes"] = 0.5
    s2 = dict(tc.summarize_joins([], 1.5, 1280, 720, 640), minutes=1.5)
    tot = tc.add_up([s, s2])
    assert (tot["videos"], tot["minutes"], tot["cross"], tot["cross_per_min"]) == (2, 2.0, 1, 0.5)
    assert (tot["cross_lasting"], tot["cross_lasting_per_min"]) == (1, 0.5)


def test_sheet_rows_take_the_asked_number_of_each_kind_and_mix_them():
    joins = [("v.mp4", {"kind": "cross", "n": i}) for i in range(10)] + [("v.mp4", {"kind": "repair", "n": i}) for i in range(10)]
    rows = tc.pick_rows(joins, 4, 3, seed=1)
    assert Counter_of(rows) == {"cross": 4, "repair": 3}
    assert rows == tc.pick_rows(joins, 4, 3, seed=1)              # 씨앗이 같으면 같은 줄
    assert [r[1]["kind"] for r in rows] != ["cross"] * 4 + ["repair"] * 3   # 종류 순서대로 늘어놓지 않는다
    assert Counter_of(tc.pick_rows(joins, 50, 0)) == {"cross": 10}


def Counter_of(rows):
    from collections import Counter
    return dict(Counter(r[1]["kind"] for r in rows))


def test_crop_region_holds_every_box_and_stays_inside():
    r = tc.crop_region([box(0, 1, 30), box(0, 2, 100)], 640, 480)
    assert r[0] == 0 and r[1] >= 0 and r[2] <= 640 and r[3] <= 480
    assert r[0] <= 0 and r[2] >= 130


def test_track_csv_round_trip(tmp_path):
    dets = [box(0, 1, 300), box(3, 2, 400, cls="truck")]
    te.write_tracks(tmp_path / "v.csv", dets)
    assert te.read_tracks(tmp_path / "v.csv") == dets


def run_dir(root, tag, video="v.mp4", seconds=0.0, frames=0):
    d = root / tag
    d.mkdir(parents=True)
    (d / "groups.json").write_text(json.dumps({"config": {"imgsz": 640, "weights": "w.pt"}}), encoding="utf-8")
    (d / "summary.jsonl").write_text(json.dumps({"video": video, "group": "g", "stride": 1, "fps_proc": 30.0, "frames": frames,
                                                 "seconds": seconds, "width": 640, "height": 360}) + "\n", encoding="utf-8")
    te.write_tracks(d / f"{Path(video).stem}.csv", [])


def test_a_run_of_zero_minutes_prints_dashes_instead_of_stopping(tmp_path, monkeypatch, capsys):
    """프레임이 없는 영상만 든 실행은 분당 수가 None — 전에는 표를 찍다 `None.__format__` TypeError 로 멈췄다."""
    run_dir(tmp_path, "a")
    run_dir(tmp_path, "b")
    (tmp_path / "v.mp4").write_bytes(b"")
    monkeypatch.setattr(sys, "argv", ["track_compare", str(tmp_path / "v.mp4"), "--base", "a", "--other", "b",
                                      "--out", str(tmp_path), "--sheet-cross", "0", "--sheet-repair", "0"])
    tc.main()
    out = capsys.readouterr().out
    assert "\nall " in out and " - " in out, out


@pytest.mark.parametrize("tag", ["../x", "..", "a/b", "a\\b", "C:x", ""])
def test_tags_outside_the_result_folder_stop(tmp_path, tag):
    with pytest.raises(SystemExit, match="태그는 결과 폴더 바로 아래"):
        tc.load_run(tmp_path, tag)


def test_a_box_off_the_frame_gives_a_blank_crop_not_a_crash(tmp_path, monkeypatch):
    """화면 밖 박스는 자를 자리가 비어 cv2.resize 가 멈췄다 — 이제 그 칸은 검은 칸이다."""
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
    a, b = box(0, 1, 5000, w=4, h=4), box(5, 2, 5000, w=4, h=4)
    j = {"a": a, "b": b, "A": 1, "B": 2, "kind": "repair", "other_tid": 9, "gap_s": 0.1, "together": 0,
         "a_after": False, "b_before": False, "a_run_s": 1.0, "b_run_s": 1.0}
    assert tc.make_sheet([("v.mp4", j)], {"v.mp4": tmp_path / "v.mp4"}, {"v.mp4": 1}, {"v.mp4": {}},
                         tmp_path / "s.jpg") == 1
    assert (tmp_path / "s.jpg").is_file()


def test_runs_that_processed_different_lengths_stop(tmp_path, monkeypatch):
    """한쪽만 --max-frames 로 줄인 실행끼리(2026-12-07 리뷰) — 짧은 쪽이 끝난 뒤의 프레임은 짝이 없어 이은 곳이 0 인데 분은 견줄 쪽
    길이로 세어 분당 cross 가 줄어 보였다. 이제 처리한 프레임 수가 다르면 멈춘다."""
    run_dir(tmp_path, "a", seconds=60.0, frames=1800)
    run_dir(tmp_path, "b", seconds=600.0, frames=18000)
    (tmp_path / "v.mp4").write_bytes(b"")
    monkeypatch.setattr(sys, "argv", ["track_compare", str(tmp_path / "v.mp4"), "--base", "a", "--other", "b",
                                      "--out", str(tmp_path), "--sheet-cross", "0", "--sheet-repair", "0"])
    with pytest.raises(SystemExit, match="처리한 프레임 수가 다릅니다.*a 1800 · b 18000"):
        tc.main()


def test_context_takes_the_nearest_detection_on_its_own_side_only():
    track = [box(f, 5, 300) for f in (0, 3, 9, 10, 20, 26)]
    assert tc.context_det(track, 10, 5).f == 3                    # 10 보다 앞에서 5 에 가장 가까운 것
    assert tc.context_det(track, 10, 15).f == 20                  # 뒤쪽에서만 — 10 자신은 아니다
    assert tc.context_det(track, 26, 40) is None                  # 트랙이 그 뒤로 이어지지 않으면 없음
    assert tc.context_det(track, 0, -15) is None


def test_extra_boxes_fit_in_the_crop_without_widening_its_padding():
    main = [box(0, 1, 300, w=40, h=40)]                           # 280–320, 둘레 40 → 240–360
    assert tc.crop_region(main, 1000, 600)[0] == 240
    far = box(0, 1, 500, w=40, h=40)                              # 480–520 — 제 긴 변의 반(20)만 둘레로
    x1, _, x2, _ = tc.crop_region(main, 1000, 600, extra=(far,))
    assert (x1, x2) == (240, 540)                                 # 함께 넣어 넓혔다면 둘레가 240 이 되어 x1 이 40 이 된다


class FakeCap:
    """프레임 번호를 회색 밝기로 담은 그림을 돌려주는 VideoCapture 대역 — 어느 프레임을 읽었는지 시트에서 수로 본다."""
    seen: list[int] = []

    def __init__(self, _path):
        self.pos = 0

    def set(self, _prop, pos):
        self.pos = int(pos)
        FakeCap.seen.append(self.pos)

    def read(self):
        import numpy as np
        return True, np.full((360, 640, 3), min(250, self.pos), np.uint8)

    def release(self):
        pass


def test_sheet_with_context_reads_the_frames_before_a_and_after_b(tmp_path, monkeypatch):
    import cv2
    import numpy as np
    monkeypatch.setattr(cv2, "VideoCapture", FakeCap)
    FakeCap.seen = []
    other = [box(f, 5, 300 + f) for f in range(0, 60)]
    a, b = other[29], other[30]
    j = {"a": a, "b": b, "A": 1, "B": 2, "kind": "repair", "other_tid": 5, "gap_s": DT, "together": 0,
         "a_after": False, "b_before": False, "a_run_s": 1.0, "b_run_s": 1.0, "side": 40.0}
    common = ([("v.mp4", j)], {"v.mp4": tmp_path / "v.mp4"}, {"v.mp4": 2}, {"v.mp4": {}})
    assert tc.make_sheet(*common, tmp_path / "two.jpg") == 1
    assert FakeCap.seen == [29 * 2, 30 * 2]                       # 처리 간격 2 — 원본 프레임 번호로 찾는다
    FakeCap.seen = []
    assert tc.make_sheet(*common, tmp_path / "four.jpg", other_tracks={"v.mp4": {5: other}}, context={"v.mp4": 15}) == 1
    assert FakeCap.seen == [14 * 2, 29 * 2, 30 * 2, 45 * 2]
    two, four = (cv2.imdecode(np.fromfile(str(tmp_path / n), np.uint8), cv2.IMREAD_COLOR) for n in ("two.jpg", "four.jpg"))
    assert two.shape[0] == four.shape[0] and four.shape[1] > 1.8 * two.shape[1]
    rows = (tmp_path / "four.csv").read_text(encoding="utf-8").splitlines()
    assert rows[0].endswith(",side,before_f,after_f") and rows[1].endswith(",40.0,14,45")


def test_sheet_keeps_only_joins_big_enough_to_judge_and_leaves_the_old_sheet(tmp_path, monkeypatch, capsys):
    """12-02 시트는 50줄 중 32줄이 짧은 변 16px 미만이라 사람이 같은 차인지 못 갈랐다(12-11) — 이제 작은 이은 곳은 시트에 안 싣는다."""
    import cv2
    monkeypatch.setattr(cv2, "VideoCapture", FakeCap)
    big = dict(w=60, h=40)                                        # 640×360 · 입력 640 이면 짧은 변 40px
    small = dict(w=20, h=12)
    base = [box(f, 1, 100, **big) for f in range(0, 30)] + [box(f, 2, 100, **big) for f in range(30, 60)] + \
        [box(f, 3, 500, **small) for f in range(0, 30)] + [box(f, 4, 500, **small) for f in range(30, 60)]
    other = [box(f, 7, 100, **big) for f in range(0, 60)] + [box(f, 8, 500, **small) for f in range(0, 60)]
    for tag, dets in (("a", base), ("b", other)):
        run_dir(tmp_path, tag, seconds=2.0, frames=60)
        te.write_tracks(tmp_path / tag / "v.csv", dets)
    (tmp_path / "v.mp4").write_bytes(b"")
    old = tmp_path / "compare_a_vs_b" / "swaps_sheet.jpg"
    old.parent.mkdir()
    old.write_bytes(b"12-02")
    monkeypatch.setattr(sys, "argv", ["track_compare", str(tmp_path / "v.mp4"), "--base", "a", "--other", "b",
                                      "--out", str(tmp_path)])
    tc.main()
    assert "cross 0 · repair 1" in capsys.readouterr().out
    rows = (tmp_path / "compare_a_vs_b" / "swaps_sheet_min32.csv").read_text(encoding="utf-8").splitlines()
    assert len(rows) == 2 and ",7,1,2," in rows[1]                # 큰 차의 이은 곳 하나만
    assert old.read_bytes() == b"12-02"
    joins = (tmp_path / "compare_a_vs_b" / "joins.csv").read_text(encoding="utf-8").splitlines()
    assert joins[0].endswith(",lasting,side") and sorted(r.rsplit(",", 1)[1] for r in joins[1:]) == ["12.0", "40.0"]
