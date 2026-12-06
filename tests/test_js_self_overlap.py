"""라벨링 화면의 '겹침' 경고 — 가릴 영역 때문에 학습에서 빠지는 박스는 견주지 않는다 (app.js `selfOverlaps`, 2026-12-07 사용자 요청).

지키는 것:

- 거의 같은 자리(IoU ≥ `SELF_OVERLAP`)의 박스 쌍을 박스 칸의 '⚠ 겹침'·칸 머리의 '겹침 N쌍'·승인 전 확인 창에 낸다. 그중 **가릴 영역이
  반 이상 덮어 학습 라벨에서 빠지는 박스**(`maskCover ≥ MASK_DROP` — 서버 `masks.drops` 와 같은 판정)가 낀 쌍은 내지 않는다 — 학습에
  두 번 들어가지 않으니 경고할 것이 없다(`tools/label_qa.py` 의 duplicate 도 그런 박스를 뺀 뒤에 센다).
- 반 미만으로 덮인 박스(학습에 남는다)는 그대로 견준다. 영역이 없으면 예전과 같다.
- 세 자리(박스 칸·칸 머리·승인 확인)가 모두 같은 `selfOverlaps()` 를 부른다.

함수는 test_js_parity.py 와 같은 규칙으로 글자로 뗀다 — 이름이나 모양을 바꾸면 아래 목록도 맞출 것.
"""

from __future__ import annotations

import json

import pytest

from helpers import WEB, run_node
from test_js_parity import find_node, js_const, js_function

APP = (WEB / "app.js").read_text(encoding="utf-8")
CONSTS = ("maskFromXyxy", "maskToXyxy", "MASK_DROP", "SELF_OVERLAP")
PARTS = ("ptsBox", "maskCover", "maskSlabs", "iouN", "selfOverlaps")


@pytest.fixture(scope="module")
def node() -> str:
    found = find_node()
    if found is None:
        pytest.skip("node 가 없어 화면(JS) 쪽을 돌릴 수 없습니다")
    return found


def overlaps(node: str, tmp_path, boxes: list[dict], rects: list[list[float]]) -> list[list[int]]:
    script = "\n".join([
        "const S = { boxes: [], masks: [] };",
        *(js_const(APP, c) for c in CONSTS), *(js_function(APP, f) for f in PARTS),
        f"S.boxes = {json.dumps(boxes)};",
        f"S.masks = {json.dumps(rects)}.map(maskFromXyxy);",
        "console.log(JSON.stringify(selfOverlaps().map(([i, j]) => [i, j])));",
    ])
    return run_node(node, script, tmp_path)


A = {"cls": 1, "cx": 0.30, "cy": 0.30, "w": 0.10, "h": 0.10}
A2 = {"cls": 1, "cx": 0.301, "cy": 0.30, "w": 0.10, "h": 0.10}    # A 와 거의 같은 자리
B = {"cls": 2, "cx": 0.70, "cy": 0.70, "w": 0.10, "h": 0.10}
B2 = {"cls": 2, "cx": 0.70, "cy": 0.701, "w": 0.10, "h": 0.10}


def test_no_masks_warns_as_before(node, tmp_path):
    assert overlaps(node, tmp_path, [A, A2, B, B2], []) == [[0, 1], [2, 3]]


def test_pair_under_drop_mask_is_not_warned(node, tmp_path):
    # A 쌍을 통째로 덮는 영역 — 둘 다 학습에서 빠진다. B 쌍은 그대로 경고
    assert overlaps(node, tmp_path, [A, A2, B, B2], [[0.2, 0.2, 0.4, 0.4]]) == [[2, 3]]


def test_one_dropped_box_is_enough(node, tmp_path):
    # A3(x 0.255–0.355, A 와 IoU 0.90)만 반 넘게 덮인다 — x 0.303 부터 덮으면 A 는 47%(남는다), A3 는 52%(빠진다).
    # 학습엔 A 하나만 들어가니 경고하지 않는다
    a3 = {**A, "cx": 0.305}
    assert overlaps(node, tmp_path, [A, a3], []) == [[0, 1]]
    assert overlaps(node, tmp_path, [A, a3], [[0.303, 0.2, 0.4, 0.4]]) == []


def test_partly_covered_pair_still_warned(node, tmp_path):
    # 반 미만(A 20%·A2 21%)만 덮였다 — 둘 다 학습에 남으니 여전히 겹침이다
    assert overlaps(node, tmp_path, [A, A2], [[0.33, 0.2, 0.4, 0.4]]) == [[0, 1]]


def test_all_three_places_call_it():
    assert "const overlaps = selfOverlaps();" in js_function(APP, "renderBoxList")
    status = js_function(APP, "setStatusNow") if "function setStatusNow(" in APP else js_function(APP, "setStatus")
    assert "const overlaps = selfOverlaps();" in status
