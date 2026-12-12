"""차를 묶는 빈도 측정(`runs/merge_1212/merge_rate.py` — docs/experiments.md '검출기가 차를 묶는 빈도')의 셈.

2026-12-12 리뷰 05: '찾은 라벨' 을 묶음 예측 자신까지 넣고 한 예측이 여러 라벨에 IoU 0.5 를 넘어도 모두 찾음으로 쳐서, 찾음을 부풀리고
삼켜짐을 줄였다(val+test 640 에서 찾음 490 · 삼켜짐 8 → 바로 센 486 · 12). 이제는 묶음 예측을 뺀 예측과 한 예측에 한 라벨씩 짝짓는다.
"""

from __future__ import annotations

import importlib.util
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def load():
    spec = importlib.util.spec_from_file_location("merge_rate_1212", ROOT / "runs" / "merge_1212" / "merge_rate.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_a_merged_box_does_not_count_as_finding_the_car_it_overlaps():
    """두 대를 한 박스로 묶은 예측은 큰 차와 IoU 0.83 이다 — 그래도 그 차를 '찾은' 것이 아니다(둘 다 삼켜졌다)."""
    m = load()
    big, small = (0.0, 0.0, 0.5, 1.0), (0.5, 0.0, 0.6, 1.0)
    merged = (0.0, 0.0, 0.6, 1.0)
    assert m.iou(merged, big) > m.MATCH_IOU
    res = m.analyze([big, small], [merged])
    assert [pi for pi, *_ in res["merged"]] == [0]
    assert res["found"] == set() and res["absorbed"] == {0, 1}
    res = m.analyze([big, small], [merged, big])                 # 큰 차에 제 박스가 따로 있으면 그 차는 찾았다
    assert res["found"] == {0} and res["absorbed"] == {1}


def test_one_prediction_finds_one_car():
    """거의 포개진 두 대에 예측이 하나면 찾은 것은 한 대다(묶음 예측은 아니다 — 무리 상자가 한 대 박스와 같다)."""
    m = load()
    a, b = (0.0, 0.0, 1.0, 1.0), (0.05, 0.0, 1.0, 1.0)
    res = m.analyze([a, b], [a])
    assert res["merged"] == [] and res["found"] == {0}
    assert res["touching"] == {0, 1}
    assert m.analyze([a, b], [a, b])["found"] == {0, 1}
