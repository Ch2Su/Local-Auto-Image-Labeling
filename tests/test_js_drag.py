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
3. (2026-12-04 코드 리뷰) 화면 끌기(가운데 버튼·끌기 모드·Ctrl+왼쪽)의 '클릭이면 박스 고르기' 가 놓은 자리를 보지 않아, mouseup 을 놓친 뒤
   박스 위로 다시 들어온 첫 움직임(2 의 끝내기)이 그 박스를 골랐다. 이제 놓은 자리도 누른 자리에서 `CLICK_SLOP` 안이어야 클릭이다.
4. (2026-12-07 사용자 보고) 가릴 영역 다각형을 그리는 중에 커서를 옮기며 누르면 꼭짓점이 안 찍혔다 — 놓은 자리가 누른 자리에서
   가로+세로 4px 만 벗어나도 알림 없이 버렸다. 이제 늘 **누른 자리**에 찍는다(`OLD_POLY` 가 옛 꼴).

`onCanvasMouseDown`·`onMouseMove`·`onMouseUp`·`stopNativeDrag` 와 그것들이 쓰는 함수를 app.js 에서 글자로 떼어 **그대로** 돌리고,
그리기·목록·저장 같은 화면 함수는 세기만 하는 대역이 받는다. 대조로 옛 규칙(가로+세로 3px, 버튼 확인 없음, dragstart 그대로)을
넣은 꼴도 돌려 이 모의가 버그를 실제로 가르는지 본다. 이름·모양을 바꾸면 PARTS·CONSTS·OLD 도 맞출 것.
"""

from __future__ import annotations

import json

import pytest

from autolabel.masks import SAME
from helpers import WEB, run_node
from test_js_parity import find_node, js_const, js_function

CONSTS = ("HANDLE", "CLICK_SLOP", "MASK_MAX", "MASK_MAX_PTS", "clamp01")
PARTS = ("pastClickSlop", "mousePos", "dragLost", "editDragBox", "effectiveMode", "toImage", "toScreen", "boxRect",
         "clipRect", "rectToBox", "rectToBoxInside", "tooSmall", "handlePositions", "hitHandle", "hitBox", "hitMask",
         "pushUndo", "clampImg", "onCanvasMouseDown", "onMouseMove", "onMouseUp", "stopNativeDrag", "dropDrag")
# 고치기 전 꼴 — (지금 글자, 옛 글자). 지금 글자가 없으면 테스트가 먼저 멈춘다(규칙을 바꿨으면 여기도)
OLD = (
    ("  return Math.hypot(sx - d.sx, sy - d.sy) >= CLICK_SLOP;", "  return Math.abs(sx - d.sx) + Math.abs(sy - d.sy) >= 3;"),
    ("  if (e.buttons === 0) { onMouseUp(e); return; }", ""),
    ("  if (drag) e.preventDefault();", ""),
    # 화면 끌기의 '클릭' 판정에 놓은 자리를 보지 않던 꼴(2026-12-04 코드 리뷰)
    ("    if ((drag.moved || 0) < 4 && !pastClickSlop(drag, sx, sy)) selectBox(hitBox(sx, sy));",
     "    if ((drag.moved || 0) < 4) selectBox(hitBox(sx, sy));"),
)
# 사람이 고친 박스(origin human)로 두는 일을 놓을 때(onMouseUp)만 하던 꼴(2026-12-20 4차 전체 리뷰 P1-02)
OLD_ORIGIN = (('  else { drag.box.origin = "human"; drag.box.conf = null; }', ""),)
# 다각형 중의 누르기를 놓은 자리로 보고 4px 넘게 움직였으면 버리던 꼴(2026-12-07 사용자 보고)
OLD_POLY = (
    ("    polyClick(d.sx, d.sy);",
     "    const [sx, sy] = mousePos(e);\n    if (Math.abs(sx - d.sx) + Math.abs(sy - d.sy) < 4) polyClick(sx, sy);"),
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
    # 화면 끌기의 클릭은 박스를 고른다(가운데 버튼·끌기 모드, 떨림 포함) — 빈 곳에서 누르고 mouseup 을 놓친 뒤 박스 위로 다시
    # 들어온 첫 움직임은 클릭이 아니다(2026-12-04 코드 리뷰: 그 자리의 박스를 골랐다)
    "pan_click": [down(275, 200, button=1, buttons=4), up(275, 200, button=1)],
    "pan_mode_click": {"mode": "pan", "events": [down(275, 200), move(277, 201), up(277, 201)]},
    "pan_lost_up_onto_box": [down(100, 400, button=1, buttons=4), move(275, 200, buttons=0)],
    "pan_mode_lost_up_onto_box": {"mode": "pan", "events": [down(100, 400), move(275, 200, buttons=0)]},
    # Ctrl+왼쪽(박스 모드에서 Ctrl 을 누르고 있으면 화면 끌기 — effectiveMode)도 같은 길이다(다시 리뷰: 표에는 셋이라 적고 둘만 돌렸다)
    "pan_ctrl_click": {"ctrl": True, "events": [down(275, 200), move(277, 201), up(277, 201)]},
    "pan_ctrl_lost_up_onto_box": {"ctrl": True, "events": [down(100, 400), move(275, 200, buttons=0)]},
    # 끌면 화면이 움직이고 박스는 그대로다 — Ctrl 이 정말 화면 끌기로 바꾸는지는 이것으로 가른다(위 둘은 박스 모드로 돌아도 답이
    # 같다: Ctrl 을 끊어 보니 그대로 통과했다)
    "pan_mode_drag": {"mode": "pan", "events": [down(275, 200), move(295, 200), up(295, 200)]},
    # 다각형을 그리는 중(점 둘) — 가만히 누르기 / 커서를 옮기며 누르기(놓은 자리가 12·8px 벗어남) / 영역 위를 누르기
    "poly_click": {"mode": "mask", "poly": True, "events": [down(400, 300), up(400, 300)]},
    "poly_moving_click": {"mode": "mask", "poly": True, "events": [down(400, 300), move(406, 304), up(412, 308)]},
    "poly_moving_on_mask": {"mode": "mask", "poly": True, "events": [down(675, 100), move(680, 103), up(690, 110)]},
    "pan_ctrl_drag": {"ctrl": True, "events": [down(275, 200), move(295, 200), up(295, 200)]},
    # 끄는 도중 라벨링을 떠났다(setView → dropDrag, 2026-12-09 Gemini 리뷰 묶음 15) — 그 뒤의 움직임·놓기는 숨은 캔버스 위다
    "leave_mid_move": [down(275, 200), move(300, 200), {"t": "leave"}, move(340, 220), up(340, 220)],
    "leave_mid_new": [down(100, 400), move(160, 460), {"t": "leave"}, move(40, 30), up(40, 30)],
    "leave_mid_mask_rect": {"mode": "mask", "events": [down(100, 400), move(160, 460), {"t": "leave"}, up(40, 30)]},
    "leave_mid_pan": {"mode": "pan", "events": [down(275, 200), {"t": "leave"}, up(275, 200)]},
    # 끄는 **도중**의 박스 — 이 순간 ↓·Space 로 넘기거나 자동 저장이 돌면 이 값이 저장된다(2026-12-20 4차 전체 리뷰 P1-02)
    "mark_mid_move": [down(275, 200), move(300, 200), {"t": "mark"}, up(300, 200)],
    "mark_mid_resize": click(275, 200) + [down(350, 250), move(360, 250), {"t": "mark"}, up(360, 250)],
}


def build(app: str, old=()) -> str:
    """old — 넣을 옛 꼴 (지금 글자, 옛 글자) 목록(OLD 전부 또는 일부)."""
    parts = [js_function(app, name) for name in PARTS]
    if old:
        text = "\n".join(parts)
        for new, was in old:
            assert text.count(new) == 1, f"app.js 에서 '{new.strip()}' 를 한 번 찾지 못했습니다 — OLD 를 맞출 것"
            text = text.replace(new, was)
        parts = [text]
    return "\n".join([
        f"const W = {W}, H = {H};",
        "const canvas = { getBoundingClientRect: () => ({ left: 0, top: 0 }) };",
        "const nope = (n) => () => { throw new Error(n + ' 는 이 장면에서 불리면 안 된다'); };",
        "const polyVertices = nope('polyVertices'), polyMidpoints = nope('polyMidpoints'), hitPoint = nope('hitPoint');",
        "const editDragPoly = nope('editDragPoly'), polyTooSmall = nope('polyTooSmall'), inPoly = nope('inPoly');",
        "const polyAreaPx = nope('polyAreaPx'), samBox = nope('samBox');",
        "const polyClick = (x, y) => { S.polyClicks.push([x, y]); };",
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
        "        mode: (Array.isArray(sc) ? null : sc.mode) || 'box', ctrl: !Array.isArray(sc) && !!sc.ctrl, sel: -1, msel: -1,",
        "        poly: !Array.isArray(sc) && sc.poly ? { id: 1, pts: [[100, 100], [300, 120]], cur: null } : null, polyClicks: [],",
        "        boxes: [{ ...A }, { ...B }], masks: [{ ...M }], undo: [], masksTouched: false, dirty: false, marks: 0 };",
        "  drag = null; prevented = 0;",
        "  const marks = [];",
        "  for (const e of events) {",
        "    if (e.t === 'down') onCanvasMouseDown(ev(e));",
        "    else if (e.t === 'move') onMouseMove(ev(e));",
        "    else if (e.t === 'up') onMouseUp(ev(e));",
        "    else if (e.t === 'dragstart') stopNativeDrag(ev({}));",
        "    else if (e.t === 'leave') dropDrag();",
        "    else if (e.t === 'mark') marks.push({ drag: !!drag, box: { ...S.boxes[0] } });",
        "  }",
        "  out[name] = { boxes: S.boxes, masks: S.masks, sel: S.sel, msel: S.msel, marks: S.marks, undo: S.undo.length,",
        "                drag: drag && drag.mode, prevented, ox: S.view.ox, mark: marks, masksTouched: S.masksTouched,",
        "                polyClicks: S.polyClicks };",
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
    return run_node(node, build(app), tmp_path_factory.mktemp("drag_new"))


@pytest.fixture(scope="module")
def old(node, tmp_path_factory) -> dict:
    """대조 — 옛 규칙을 넣은 꼴(OLD)."""
    app = (WEB / "app.js").read_text(encoding="utf-8")
    return run_node(node, build(app, OLD), tmp_path_factory.mktemp("drag_old"))


@pytest.fixture(scope="module")
def old_pan(node, tmp_path_factory) -> dict:
    """대조 — 화면 끌기의 클릭 판정만 옛 꼴(OLD 끝). 버튼을 뗀 움직임으로 끝내기(2026-12-03)는 그대로라 그 길로 온 끝내기가 박스를 고른다."""
    app = (WEB / "app.js").read_text(encoding="utf-8")
    return run_node(node, build(app, OLD[-1:]), tmp_path_factory.mktemp("drag_old_pan"))


def shifted(box: dict, dx_px: float, dy_px: float) -> dict:
    return {**box, "cx": box["cx"] + dx_px / W, "cy": box["cy"] + dy_px / H}


def same_place(a: dict, b: dict) -> bool:
    """같은 자리 — 네 좌표의 차가 모두 SAME 이하(tests/CLAUDE.md, masks.same_rect 와 같은 기준)."""
    return all(abs(a[k] - b[k]) <= SAME for k in ("cx", "cy", "w", "h"))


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


def test_a_pan_click_selects_but_a_lost_mouseup_elsewhere_does_not(got):
    for name in ("pan_click", "pan_mode_click", "pan_ctrl_click"):
        r = got[name]
        assert r["sel"] == 0 and r["drag"] is None and untouched(r), name           # 누른 자리의 박스를 고른다
    for name in ("pan_lost_up_onto_box", "pan_mode_lost_up_onto_box", "pan_ctrl_lost_up_onto_box"):
        r = got[name]
        assert r["sel"] == -1 and r["drag"] is None and untouched(r), name          # 다시 들어온 자리의 박스는 고르지 않는다


def test_a_pan_drag_moves_the_view_not_the_box(got):
    """끌기 모드와 박스 모드의 Ctrl+왼쪽은 박스 위에서 끌어도 화면만 옮긴다 — 박스 모드였으면 그 박스가 따라 옮겨졌다."""
    for name in ("pan_mode_drag", "pan_ctrl_drag"):
        r = got[name]
        assert r["ox"] == 20 and r["sel"] == -1 and r["drag"] is None and untouched(r), name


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


def test_the_old_pan_click_rule_reproduces_the_review(old_pan):
    """대조: 놓은 자리를 보지 않던 클릭 판정으로는 다시 들어온 자리의 박스를 고른다(떨림 클릭은 그대로 고른다)."""
    assert old_pan["pan_lost_up_onto_box"]["sel"] == 0 and old_pan["pan_mode_lost_up_onto_box"]["sel"] == 0
    assert old_pan["pan_ctrl_lost_up_onto_box"]["sel"] == 0
    assert old_pan["pan_click"]["sel"] == 0 and old_pan["pan_mode_click"]["sel"] == 0 and old_pan["pan_ctrl_click"]["sel"] == 0


@pytest.fixture(scope="module")
def old_poly(node, tmp_path_factory) -> dict:
    """대조 — 다각형 중의 누르기만 옛 꼴(OLD_POLY)."""
    app = (WEB / "app.js").read_text(encoding="utf-8")
    return run_node(node, build(app, OLD_POLY), tmp_path_factory.mktemp("drag_old_poly"))


def test_a_polygon_click_while_moving_still_adds_the_point(got):
    """다각형을 그리는 중에는 커서를 옮기며 눌러도 누른 자리에 꼭짓점을 찍는다 — 영역 위여도. 박스·영역은 그대로다."""
    assert got["poly_click"]["polyClicks"] == [[400, 300]]
    assert got["poly_moving_click"]["polyClicks"] == [[400, 300]]
    assert got["poly_moving_on_mask"]["polyClicks"] == [[675, 100]]
    for name in ("poly_click", "poly_moving_click", "poly_moving_on_mask"):
        assert untouched(got[name]) and got[name]["drag"] is None, name


def test_the_old_polygon_rule_reproduces_the_report(old_poly):
    """대조: 옛 꼴은 가만히 누른 것만 찍고, 옮기며 누른 것은 알림 없이 버린다."""
    assert old_poly["poly_click"]["polyClicks"] == [[400, 300]]
    assert old_poly["poly_moving_click"]["polyClicks"] == []
    assert old_poly["poly_moving_on_mask"]["polyClicks"] == []


def test_leaving_labeling_mid_drag_ends_it_without_using_the_hidden_canvas(got):
    """끄는 도중 라벨링을 떠났다(보기 단추 등 — setView 가 dropDrag 를 부른다, 2026-12-09 Gemini 리뷰 묶음 15). 그 뒤 숨은 캔버스 위의
    움직임·놓기는 아무것도 바꾸지 않는다 — 전에는 옮기던 박스가 계속 따라 움직이고, 새 박스·영역은 크기 0 인 캔버스로 잰 자리에
    생겨 자동 저장됐다.
    - 옮기던 박스는 떠나기 전까지 옮긴 자리에 남고 onMouseUp 처럼 사람이 고친 박스(origin human)가 된다.
    - 새 박스·가릴 영역 사각형·화면 끌기는 놓은 자리가 없으니 아무것도 만들지 않는다(화면 끌기의 '클릭이면 고르기' 도 없다)."""
    r = got["leave_mid_move"]
    box = r["boxes"][0]
    assert same_place(box, shifted(A, 25 / 0.5, 0)) and (box["origin"], box["conf"]) == ("human", None)
    assert r["boxes"][1] == B and r["undo"] == 1 and r["drag"] is None
    for name in ("leave_mid_new", "leave_mid_mask_rect", "leave_mid_pan"):
        r = got[name]
        assert untouched(r) and r["drag"] is None and r["sel"] == -1 and r["masksTouched"] is False, name


@pytest.fixture(scope="module")
def old_origin(node, tmp_path_factory) -> dict:
    """대조 — 끄는 도중에는 origin·신뢰도를 그대로 두던 꼴(OLD_ORIGIN)."""
    app = (WEB / "app.js").read_text(encoding="utf-8")
    return run_node(node, build(app, OLD_ORIGIN), tmp_path_factory.mktemp("drag_old_origin"))


@pytest.mark.parametrize("name", ["mark_mid_move", "mark_mid_resize"])
def test_a_box_is_marked_human_while_it_is_still_being_dragged(got, old_origin, name):
    """옮기거나 크기를 바꾸는 **도중**에도 박스는 이미 사람이 고친 것이다. 전에는 놓을 때만 바꿔, 끄는 도중 ↓ 로 넘기면(놓기는 그 뒤
    dragLost 로 끝난다) 옮긴 좌표가 origin auto·신뢰도 0.91 그대로 저장되고 다음 자동 라벨링이 그 박스를 예측으로 바꿨다(4차 전체 리뷰
    P1-02). 대조(old_origin)는 옛 꼴이 그 값을 냈는지 본다."""
    mark = got[name]["mark"][0]
    assert mark["drag"] and not same_place(mark["box"], A)                      # 아직 끄는 중이고 이미 옮겨졌다
    assert (mark["box"]["origin"], mark["box"]["conf"]) == ("human", None)
    was = old_origin[name]["mark"][0]
    assert (was["box"]["origin"], was["box"]["conf"]) == ("auto", 0.91)
    assert (got[name]["boxes"][0]["origin"], got[name]["undo"]) == ("human", 1)        # 되돌리기는 여전히 한 칸
