"""박스를 고르려고 누르기만 했는데 박스가 옮겨지던 것 (2026-12-03 사용자 보고) — 화면 코드(app.js)의 마우스 처리기를 node 로 돌린다.

원인 둘:
1. **누른 손의 떨림이 옮기기가 됐다.** 박스를 누르면 바로 '옮기기' 끌기가 시작되고, 누른 자리에서 가로+세로 3px 만 움직여도
   옮기기로 쳤다(가로 2px·세로 1px 떨림도). 실제 변경 이력에서 6px 이하로 박스 하나만 옮긴 저장은 2분 안에 되돌린 것이 17%로,
   크기를 조금 바꾼 저장(0.3%)보다 훨씬 많았다 — 사람이 원하지 않은 옮기기였다. 이제 곧은 거리 `CLICK_SLOP`(6px) 전에는
   클릭이다. 넘은 뒤에는 누른 자리부터 움직인 만큼 그대로 따라간다(잃는 정밀도가 없다 — `drag_back_in`).
2. **놓은 뒤에도 박스가 커서를 따라다녔다.** 화면 글자가 캔버스까지 선택된 채 박스를 누르고 끌면 브라우저가 그 선택을 끌어
   옮기기 시작해 mouseup 이 오지 않았다(브라우저로 재현 — 선택이 없으면 오지 않는 일은 없었다). mousemove 가 버튼을 보지 않아
   다음 클릭 때까지 박스가 따라다니며 자동 저장됐다. 이제 캔버스를 끄는 동안의 `dragstart` 를 막고(`stopNativeDrag`), 버튼을 다
   뗀 mousemove(`buttons === 0`)가 오면 놓은 것으로 끝낸다.

`onCanvasMouseDown`·`onMouseMove`·`onMouseUp`·`stopNativeDrag` 와 그것들이 쓰는 함수를 app.js 에서 글자로 떼어 **그대로** 돌리고,
그리기·목록·저장 같은 화면 함수는 세기만 하는 대역이 받는다. 대조로 옛 규칙(가로+세로 3px, 버튼 확인 없음, dragstart 그대로)을
넣은 꼴도 돌려 이 모의가 버그를 실제로 가르는지 본다. 이름·모양을 바꾸면 PARTS·CONSTS·OLD 도 맞출 것.
"""

from __future__ import annotations

import json

import pytest

from helpers import WEB, run_node
from test_js_parity import find_node, js_const, js_function

CONSTS = ("HANDLE", "CLICK_SLOP", "MASK_MAX", "MASK_MAX_PTS", "clamp01")
PARTS = ("pastClickSlop", "mousePos", "dragLost", "editDragBox", "effectiveMode", "toImage", "toScreen", "boxRect",
         "clipRect", "rectToBox", "rectToBoxInside", "tooSmall", "handlePositions", "hitHandle", "hitBox", "hitMask",
         "pushUndo", "clampImg", "onCanvasMouseDown", "onMouseMove", "onMouseUp", "stopNativeDrag")
# 고치기 전 꼴 — (지금 글자, 옛 글자). 지금 글자가 없으면 테스트가 먼저 멈춘다(규칙을 바꿨으면 여기도)
OLD = (
    ("  return Math.hypot(sx - d.sx, sy - d.sy) >= CLICK_SLOP;", "  return Math.abs(sx - d.sx) + Math.abs(sy - d.sy) >= 3;"),
    ("  if (e.buttons === 0) { onMouseUp(e); return; }", ""),
    ("  if (drag) e.preventDefault();", ""),
)

W, H, SCALE = 1920, 1080, 0.5
# 박스 A(car) 는 이미지 (400..700, 300..500) = 화면 (200..350, 150..250), 가운데 (275, 200). 손잡이 se 는 화면 (350, 250)
A = {"cls": 2, "cx": 550 / W, "cy": 400 / H, "w": 300 / W, "h": 200 / H, "conf": 0.91, "origin": "auto"}
B = {"cls": 4, "cx": 1050 / W, "cy": 650 / H, "w": 100 / W, "h": 100 / H, "conf": 0.55, "origin": "auto"}
# 가릴 영역(사각형)은 이미지 (1200..1500, 100..300) = 화면 (600..750, 50..150), 가운데 (675, 100)
M = {"cx": 1350 / W, "cy": 200 / H, "w": 300 / W, "h": 200 / H}
JITTERS = ((2, 1), (3, 0), (0, -4), (4, 4), (-5, 3), (5, -3))      # 곧은 거리 6 미만 — 옛 규칙(가로+세로 3 이상)은 전부 옮기기


def down(x, y, button=0, buttons=1):
    return {"t": "down", "x": x, "y": y, "button": button, "buttons": buttons}


def move(x, y, buttons=1):
    return {"t": "move", "x": x, "y": y, "buttons": buttons}


def up(x, y, button=0):
    return {"t": "up", "x": x, "y": y, "button": button, "buttons": 0}


def click(x, y):
    return [down(x, y), up(x, y)]


SCENARIOS = {
    "click": click(275, 200),
    **{f"jitter_{dx}_{dy}": [down(275, 200), move(275 + dx, 200 + dy), up(275 + dx, 200 + dy)] for dx, dy in JITTERS},
    "drag6": [down(275, 200), move(281, 200), up(281, 200)],
    "drag_far": [down(275, 200), move(300, 200), move(315, 220), up(315, 220)],
    "drag_back_in": [down(275, 200), move(295, 200), move(277, 200), up(277, 200)],
    # 고른 박스의 손잡이 둘레(8px)를 누른 손이 떨렸다 — 옛 규칙은 그 변을 커서로 보내 크기가 바뀌었다
    "resize_jitter": click(275, 200) + [down(353, 253), move(355, 255), up(355, 255)],
    "resize_drag": click(275, 200) + [down(350, 250), move(360, 250), up(360, 250)],
    # mouseup 을 놓쳤다 — 10px 끈 뒤 버튼을 뗀 채 움직인다 / 누르기만 하고 버튼을 뗀 채 움직인다
    "lost_up_after_drag": [down(275, 200), move(285, 200), move(335, 240, buttons=0), move(375, 200, buttons=0)],
    "lost_up_click": [down(275, 200), move(325, 230, buttons=0), move(375, 260, buttons=0)],
    # buttons 를 모르는 브라우저(undefined) — 전처럼 놓을 때까지 끈다
    "no_buttons_field": [down(275, 200), move(285, 200, buttons=None), {"t": "mark"}, up(285, 200)],
    "dragstart": [down(275, 200), {"t": "dragstart"}, up(275, 200), {"t": "dragstart"}],
    "mask_jitter": {"mode": "mask", "events": [down(675, 100), move(677, 101), up(677, 101)]},
    "mask_drag": {"mode": "mask", "events": [down(675, 100), move(685, 100), up(685, 100)]},
    # 가운데 버튼 화면 끌기 — 놓친 mouseup 뒤에는 화면이 따라오지 않는다
    "pan_lost_up": [down(275, 200, button=1, buttons=4), move(285, 200, buttons=4), move(295, 200, buttons=0),
                    move(305, 200, buttons=0)],
}


def build(app: str, old: bool) -> str:
    parts = [js_function(app, name) for name in PARTS]
    if old:
        text = "\n".join(parts)
        for new, was in OLD:
            assert text.count(new) == 1, f"app.js 에서 '{new.strip()}' 를 한 번 찾지 못했습니다 — OLD 를 맞출 것"
            text = text.replace(new, was)
        parts = [text]
    return "\n".join([
        f"const W = {W}, H = {H};",
        "const canvas = { getBoundingClientRect: () => ({ left: 0, top: 0 }) };",
        "const nope = (n) => () => { throw new Error(n + ' 는 이 장면에서 불리면 안 된다'); };",
        "const polyVertices = nope('polyVertices'), polyMidpoints = nope('polyMidpoints'), hitPoint = nope('hitPoint');",
        "const editDragPoly = nope('editDragPoly'), polyTooSmall = nope('polyTooSmall'), inPoly = nope('inPoly');",
        "const polyAreaPx = nope('polyAreaPx'), samBox = nope('samBox'), polyClick = nope('polyClick');",
        "const draw = () => {}, renderMode = () => {}, renderBoxList = () => {}, toast = () => {}, polyStart = () => {};",
        "let S = null, drag = null, prevented = 0;",
        "const markDirty = () => { S.dirty = true; S.marks += 1; };",
        "const selectBox = (i) => { S.sel = i; S.msel = -1; };",
        "const selectMask = (i) => { S.msel = i; if (i >= 0) S.sel = -1; };",
        *(js_const(app, name) for name in CONSTS),
        *parts,
        "const SC = " + json.dumps(SCENARIOS) + ";",
        "const A = " + json.dumps(A) + ", B = " + json.dumps(B) + ", M = " + json.dumps(M) + ";",
        "const ev = (e) => { const o = { clientX: e.x, clientY: e.y, button: e.button || 0,",
        "  preventDefault() { prevented += 1; } }; if (e.buttons !== null) o.buttons = e.buttons; return o; };",
        "const out = {};",
        "for (const [name, sc] of Object.entries(SC)) {",
        "  const events = Array.isArray(sc) ? sc : sc.events;",
        f"  S = {{ cur: {{ id: 1, width: W, height: H }}, imgId: 1, view: {{ scale: {SCALE}, ox: 0, oy: 0 }},",
        "        mode: (Array.isArray(sc) ? null : sc.mode) || 'box', ctrl: false, sel: -1, msel: -1, poly: null,",
        "        boxes: [{ ...A }, { ...B }], masks: [{ ...M }], undo: [], masksTouched: false, dirty: false, marks: 0 };",
        "  drag = null; prevented = 0;",
        "  const marks = [];",
        "  for (const e of events) {",
        "    if (e.t === 'down') onCanvasMouseDown(ev(e));",
        "    else if (e.t === 'move') onMouseMove(ev(e));",
        "    else if (e.t === 'up') onMouseUp(ev(e));",
        "    else if (e.t === 'dragstart') stopNativeDrag(ev({}));",
        "    else if (e.t === 'mark') marks.push({ drag: !!drag, box: { ...S.boxes[0] } });",
        "  }",
        "  out[name] = { boxes: S.boxes, masks: S.masks, sel: S.sel, msel: S.msel, marks: S.marks, undo: S.undo.length,",
        "                drag: drag && drag.mode, prevented, ox: S.view.ox, mark: marks, masksTouched: S.masksTouched };",
        "}",
        "console.log(JSON.stringify(out));",
    ])


@pytest.fixture(scope="module")
def node() -> str:
    found = find_node()
    if found is None:
        pytest.skip("node 가 없어 화면(JS) 쪽을 돌릴 수 없습니다")
    return found


@pytest.fixture(scope="module")
def got(node, tmp_path_factory) -> dict:
    app = (WEB / "app.js").read_text(encoding="utf-8")
    return run_node(node, build(app, old=False), tmp_path_factory.mktemp("drag_new"))


@pytest.fixture(scope="module")
def old(node, tmp_path_factory) -> dict:
    """대조 — 옛 규칙을 넣은 꼴(OLD)."""
    app = (WEB / "app.js").read_text(encoding="utf-8")
    return run_node(node, build(app, old=True), tmp_path_factory.mktemp("drag_old"))


def shifted(box: dict, dx_px: float, dy_px: float) -> dict:
    return {**box, "cx": box["cx"] + dx_px / W, "cy": box["cy"] + dy_px / H}


def same_place(a: dict, b: dict) -> bool:
    return all(abs(a[k] - b[k]) < 1e-12 for k in ("cx", "cy", "w", "h"))


def untouched(r: dict) -> bool:
    """박스·영역이 처음 그대로이고 저장·되돌리기·이력에 남을 것이 없다."""
    return r["boxes"] == [A, B] and r["masks"] == [M] and r["marks"] == 0 and r["undo"] == 0


def test_a_click_selects_and_changes_nothing(got):
    r = got["click"]
    assert untouched(r) and r["sel"] == 0 and r["drag"] is None


@pytest.mark.parametrize("dx,dy", JITTERS)
def test_a_shaky_click_is_still_a_click(got, dx, dy):
    """누른 손이 곧은 거리 6px 안에서 떨렸다 — 고르기만 한다(자동 라벨의 신뢰도도 그대로)."""
    r = got[f"jitter_{dx}_{dy}"]
    assert untouched(r) and r["sel"] == 0 and r["drag"] is None


def test_a_real_drag_moves_by_the_whole_motion(got):
    """6px 를 넘으면 옮기기 — 문턱만큼을 잃지 않고 누른 자리부터 움직인 만큼 옮긴다. 사람이 손댄 박스가 된다."""
    for name, (dx, dy) in {"drag6": (6, 0), "drag_far": (40, 20), "drag_back_in": (2, 0)}.items():
        r = got[name]
        box = r["boxes"][0]
        assert same_place(box, shifted(A, dx / 0.5, dy / 0.5)), name
        assert (box["origin"], box["conf"]) == ("human", None), name
        assert r["boxes"][1] == B and r["undo"] == 1 and r["marks"] >= 1 and r["drag"] is None, name


def test_a_shaky_press_on_a_handle_does_not_resize(got):
    r = got["resize_jitter"]
    assert untouched(r) and r["sel"] == 0


def test_a_handle_drag_still_resizes(got):
    box = got["resize_drag"]["boxes"][0]
    assert abs((box["cx"] - box["w"] / 2) * W - 400) < 1e-9            # 왼쪽 변은 그대로
    assert abs((box["cx"] + box["w"] / 2) * W - 720) < 1e-9            # 오른쪽 변은 커서 자리(화면 360)로
    assert box["origin"] == "human"


def test_a_lost_mouseup_ends_the_drag_where_the_button_was_released(got):
    """10px 끌어 20px(이미지) 옮긴 뒤 mouseup 을 놓쳤다 — 버튼을 뗀 첫 움직임에서 끝나고 박스는 더 따라가지 않는다."""
    r = got["lost_up_after_drag"]
    assert r["drag"] is None
    assert same_place(r["boxes"][0], shifted(A, 20, 0)) and r["boxes"][0]["origin"] == "human"


def test_a_click_whose_mouseup_was_lost_does_not_drag_the_box_along(got):
    r = got["lost_up_click"]
    assert untouched(r) and r["drag"] is None and r["sel"] == 0


def test_browsers_without_buttons_keep_dragging_until_mouseup(got):
    r = got["no_buttons_field"]
    assert r["mark"][0]["drag"] is True and same_place(r["mark"][0]["box"], shifted(A, 20, 0))
    assert r["drag"] is None and same_place(r["boxes"][0], shifted(A, 20, 0))


def test_native_drag_is_blocked_only_while_dragging_on_the_canvas(got):
    assert got["dragstart"]["prevented"] == 1


def test_masks_follow_the_same_rule(got):
    r = got["mask_jitter"]
    assert untouched(r) and r["msel"] == 0 and r["masksTouched"] is False
    r = got["mask_drag"]
    assert same_place(r["masks"][0], shifted(M, 20, 0)) and r["masksTouched"] is True and r["boxes"] == [A, B]


def test_a_middle_button_pan_stops_when_its_mouseup_is_lost(got):
    r = got["pan_lost_up"]
    assert r["ox"] == 10 and r["drag"] is None and untouched(r)


def test_the_old_rules_reproduce_the_report(old):
    """대조: 옛 규칙(가로+세로 3px, 버튼 확인 없음, dragstart 그대로)으로는 이 모의에서 같은 누르기가 박스를 옮긴다."""
    for dx, dy in JITTERS:
        r = old[f"jitter_{dx}_{dy}"]
        assert same_place(r["boxes"][0], shifted(A, dx / 0.5, dy / 0.5)) and r["boxes"][0]["origin"] == "human", (dx, dy)
    assert old["resize_jitter"]["boxes"][0] != A
    # mouseup 을 놓친 누르기 — 버튼을 뗀 채 움직인 마지막 자리까지 박스가 따라갔다
    assert same_place(old["lost_up_click"]["boxes"][0], shifted(A, 200, 120)) and old["lost_up_click"]["drag"] == "move"
    assert same_place(old["lost_up_after_drag"]["boxes"][0], shifted(A, 200, 0))
    assert old["pan_lost_up"]["ox"] == 30
    assert old["dragstart"]["prevented"] == 0
