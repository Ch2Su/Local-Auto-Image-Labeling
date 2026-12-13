"""라벨링 화면의 안내 — 그리는 동안의 단축키 줄과 빈 화면 안내 (app.js, 2026-11-29 GPT-6.2 Astra 제안 · 사용자 '3·4번부터').

지키는 것:

- **그리는 동안은 '지금 누르면 무슨 일이 생기는지' 를 보인다.** 가릴 영역 다각형을 그리는 중이거나 사각형을 끄는 중에는 같은
  키가 다른 일을 한다(W 는 화면 이동, Enter 는 닫기, Q·E·T 는 막힘, 다각형이면 승인도 막힘). `drawingKind` 가 무엇을 그리는지
  ("poly"·"rect"·"")를 정하고 `renderDrawState` 가 body 에 `drawing`·`drawing-poly` 를 달면, style.css 가 아래 단축키 줄을
  index.html 의 `hints-poly`·`hints-rect` 로 바꾸고 다른 일을 하는 키 표시와 승인 단추를 흐리게 한다. `drawingKind` 는
  W·A·S·D 가 화면을 옮기는 때(`panDrawing`)와 같아야 한다 — 안내와 실제 키가 어긋나지 않게. 그 줄에 적은 키는 실제로 그
  일을 하는 처리기(polyKey·drawKeyBlocked·PAN_DIR)에 있는지도 본다.
- **빈 화면은 왜 비었는지에 맞춘 다음 할 일을 준다**(`emptyHint`). 이미지가 하나도 없으면 넣는 길 셋(이미지 넣기·영상 캡처·
  폴더 스캔), 작업 배치로 거른 목록이 비면 그 배치로·필터 풀기(할 일이 없는 배치면 그렇다고), 다른 필터면 필터 풀기, 그 상태의
  이미지만 없으면 이미지가 있는 상태로(많아야 둘). 전에는 늘 '폴더 스캔 → 학습 → 자동 라벨링' 이었다.
  `renderEmptyHint` 는 글을 **글자로만** 넣는다(배치 이름은 사람이 적는다), 단추는 `emptyAction` 으로 메뉴·필터의 같은 일을 부른다.

함수는 test_js_parity.py 와 같은 규칙으로 글자로 뗀다 — 이름이나 모양을 바꾸면 아래 목록도 맞출 것. node 가 없으면 건너뛴다.
화면에서 실제로 그려지는지(CSS 가 먹는지)는 브라우저로 봤다(2026-11-29 — 합성 그림 사본 서버).
"""

from __future__ import annotations

import json
import re

import pytest

from helpers import WEB, run_node
from test_js_parity import find_node, js_const, js_const_lines, js_function

DRAW_PARTS = ("rectDrawing", "panDrawing", "drawingKind", "renderDrawState")
# renderListDone·closeListDone 은 renderEmptyHint 가 끝 안내를 고쳐 그릴 때 부른다(2026-12-13) — 여기의 S 에는 listDone 이 없어 바로 돌아간다
EMPTY_PARTS = ("workLabel", "workTodo", "emptyHint", "renderEmptyHint", "renderListDone", "closeListDone", "emptyHintNodes",
               "emptyAction", "renderFootDisabled")


@pytest.fixture(scope="module")
def node() -> str:
    found = find_node()
    if found is None:
        pytest.skip("node 가 없어 화면(JS) 쪽을 돌릴 수 없습니다")
    return found


@pytest.fixture(scope="module")
def app() -> str:
    return (WEB / "app.js").read_text(encoding="utf-8")


# ----------------------------------------------------------------- 그리는 동안의 안내

DRAW_CASES = {
    "no_image": {"cur": None},
    "idle": {"cur": 5},
    "poly": {"cur": 5, "poly": 5},
    "poly_other_image": {"cur": 6, "poly": 5},                    # 다른 이미지에서 시작한 다각형(옮겨 가면 버린다)
    "rect": {"cur": 5, "drag": {"mode": "new", "mask": True, "id": 5}},
    "rect_other_image": {"cur": 6, "drag": {"mode": "new", "mask": True, "id": 5}},
    "new_box": {"cur": 5, "drag": {"mode": "new", "id": 5}},      # 새 박스(B) — 가릴 영역이 아니다
    "sam_range": {"cur": 5, "drag": {"mode": "new", "sam": True, "id": 5}},
    "moving_mask": {"cur": 5, "drag": {"mode": "move", "mask": True, "id": 5}},
    "pan": {"cur": 5, "drag": {"mode": "pan", "id": 5}},
    "poly_point_press": {"cur": 5, "poly": 5, "drag": {"mode": "poly", "id": 5}},   # 다각형 중의 누르기
}


@pytest.fixture(scope="module")
def drawn(node, app, tmp_path_factory) -> dict:
    script = "\n".join([
        f"const CASES = {json.dumps(DRAW_CASES)};",
        "let S, drag;",
        "const cls = new Set();",
        "let writes = 0;",
        "const document = { body: { classList: { toggle(name, on) {",
        "  if (on === cls.has(name)) return on;      // DOM 의 toggle 도 이름이 그대로면 바꾸지 않는다",
        "  writes++; if (on) cls.add(name); else cls.delete(name); return on; } } } };",
        *(js_function(app, n) for n in DRAW_PARTS),
        "const out = {};",
        "for (const [name, c] of Object.entries(CASES)) {",
        "  S = { cur: c.cur == null ? null : { id: c.cur }, poly: c.poly == null ? null : { id: c.poly, pts: [[1, 1]] } };",
        "  drag = c.drag || null;",
        "  renderDrawState();",
        "  const before = writes;",
        "  renderDrawState();                          // 같은 상태로 또 — 바꿀 것이 없다",
        "  out[name] = { kind: drawingKind(), pan: panDrawing(), body: [...cls].sort(), rewrites: writes - before };",
        "}",
        "process.stdout.write(JSON.stringify(out));",
    ])
    return run_node(node, script, tmp_path_factory.mktemp("draw"))


@pytest.mark.parametrize("name, kind", [
    ("no_image", ""), ("idle", ""), ("poly", "poly"), ("poly_other_image", ""), ("rect", "rect"),
    ("rect_other_image", ""), ("new_box", ""), ("sam_range", ""), ("moving_mask", ""), ("pan", ""),
    ("poly_point_press", "poly"),
])
def test_what_is_being_drawn_and_the_body_names(drawn, name, kind):
    got = drawn[name]
    assert got["kind"] == kind
    assert got["pan"] == bool(kind)                      # W·A·S·D 가 화면을 옮기는 때와 같다 — 안내와 실제 키가 맞는다
    want = {"poly": ["drawing", "drawing-poly"], "rect": ["drawing"], "": []}[kind]
    assert got["body"] == want
    assert got["rewrites"] == 0                          # 그리기마다 불러도 DOM 을 다시 쓰지 않는다


def _between(html: str, start: str) -> str:
    """index.html 에서 id 가 start 인 span·div 의 안쪽 글."""
    m = re.search(rf'<(span|div)[^>]*id="{start}"[^>]*>(.*?)</\1>', html, re.S)
    assert m, f"index.html 에 #{start} 가 없습니다"
    return m.group(2)


def test_the_three_key_lines_switch_by_the_body_names():
    html = (WEB / "index.html").read_text(encoding="utf-8")
    css = (WEB / "style.css").read_text(encoding="utf-8")
    foot = html[html.index('<div class="stage-foot">'):]
    foot = foot[:foot.index("</section>")]
    wrap = html[html.index('<div class="canvas-wrap"'):html.index('<div class="stage-foot">')]
    assert 'id="hints-idle"' in foot                      # 평소 줄은 아래 줄에
    for hid in ("hints-poly", "hints-rect"):
        # 그리는 중 안내는 캔버스 위에 — 아래 줄은 버튼으로 차 있어 1400px 창에서 0px 로 줄었다(2026-11-29 브라우저로 봄)
        assert re.search(rf'<div class="draw-hints" id="{hid}">', wrap), hid
    flat = re.sub(r"\s+", " ", css)
    # 셋 중 하나만 — 평소엔 idle, 다각형이면 poly, 사각형(drawing 이고 drawing-poly 아님)이면 rect
    for rule in ("body:not(.drawing) .draw-hints", "body.drawing #hints-idle", "body.drawing-poly #hints-rect",
                 "body:not(.drawing-poly) #hints-poly"):
        assert rule in flat, rule
    assert re.search(r"\.draw-hints \{[^}]*position: absolute[^}]*pointer-events: none", flat)   # 캔버스 입력을 막지 않는다
    assert re.search(r"body\.drawing #btn-approve \{[^}]*opacity", flat)                # 그리는 중엔 승인이 막힌다
    assert re.search(r"body\.drawing \.domain-bar kbd", flat)                           # Q·W·E 표시


def test_the_drawing_key_lines_name_keys_the_handlers_really_take(app):
    """그리는 동안의 줄에 적은 키가 실제로 그 일을 하는 처리기에 있는가 — 키를 바꾸고 안내를 잊지 않게."""
    html = (WEB / "index.html").read_text(encoding="utf-8")
    pan_dir = js_const(app, "PAN_DIR")
    blocked = js_function(app, "drawKeyBlocked")
    shared = {
        "Shift": "e.shiftKey" in js_function(app, "panKeyDown"),
        **{k: f"Key{k}" in pan_dir for k in "WASD"},
        **{k: f"{k.lower()}:" in blocked for k in "QET"},
    }
    # 다각형은 polyKey, 사각형은 rectKey(2026-11-29 Gemini 리뷰 묶음 9 — Esc 버리기·승인 막기)가 받는다
    for hid, handler in (("hints-poly", "polyKey"), ("hints-rect", "rectKey")):
        body = js_function(app, handler)
        own = {"Enter": 'k === "Enter"' in body, "Backspace": 'k === "Backspace"' in body, "Esc": 'k === "Escape"' in body}
        keys = re.findall(r"<kbd>([^<]+)</kbd>", _between(html, hid))
        assert keys, hid
        for k in keys:
            assert {**shared, **own}.get(k), f"#{hid} 의 {k} 를 받는 처리기를 찾지 못했습니다"
        if "승인" in _between(html, hid):                       # '승인은 끝낸·놓은 뒤' 라고 적었으면 그 처리기가 Space 를 막는다
            assert 'k === " "' in body, hid


def test_drawing_state_follows_mode_changes_and_redraws(app):
    """다각형은 시작·점·닫기·버리기마다 renderMode 를, 사각형은 끄는 동안 draw 를 부른다 — 둘 다 renderDrawState 를 부른다."""
    assert "renderDrawState();" in js_function(app, "renderMode")
    assert "renderDrawState();" in js_function(app, "draw")


# ----------------------------------------------------------------- 빈 화면 안내

ZERO = {"pending": 0, "unlabeled": 0, "reviewed": 0, "approved": 0, "skipped": 0, "trashed": 0}
NONE = "__none__"


def f(status="pending", **kw):
    base = {"status": status, "classes": [], "empty": False, "camera": "", "domain": "", "split": "", "work": "",
            "tagF": {"inc": [], "exc": [], "any": False, "none": False}}
    base.update(kw)
    return base


DONE_WORK = {"id": 7, "kind": "upload", "name": "골목 사진", "counts": {"approved": 12, "skipped": 1}}
OPEN_WORK = {"id": 8, "kind": "capture", "kind_name": "영상 캡처", "name": None, "counts": {"unlabeled": 4}}

EMPTY_CASES = {
    "listed": {"total": 3, "counts": {**ZERO, "pending": 3}, "f": f()},
    "no_images": {"total": 0, "counts": ZERO, "f": f()},
    "no_images_filtered": {"total": 0, "counts": ZERO, "f": f(camera="cam-01")},     # 필터보다 '아예 없음' 이 먼저
    "old_server_counts": {"total": 0, "counts": {"pending": 0, "unlabeled": 0, "approved": 0, "skipped": 0}, "f": f()},
    "no_images_projects": {"total": 0, "counts": ZERO, "f": f(), "projects": 2},        # 다른 프로젝트가 있다
    "no_counts": {"total": 0, "counts": None, "f": f()},
    "work_done": {"total": 0, "counts": {**ZERO, "approved": 12}, "f": f(work="7"), "work": DONE_WORK},
    "work_open": {"total": 0, "counts": {**ZERO, "unlabeled": 4}, "f": f(work="8"), "work": OPEN_WORK},
    "work_unknown": {"total": 0, "counts": {**ZERO, "approved": 1}, "f": f(work="9")},    # 배치 목록이 아직 안 왔다
    "work_none": {"total": 0, "counts": {**ZERO, "approved": 1}, "f": f(work=NONE)},
    "camera": {"total": 0, "counts": {**ZERO, "pending": 5}, "f": f(camera="cam-01")},
    "classes": {"total": 0, "counts": {**ZERO, "pending": 5}, "f": f("approved", classes=[2])},
    "tag_none": {"total": 0, "counts": {**ZERO, "pending": 5}, "f": f(tagF={"inc": [], "exc": [], "any": False, "none": True})},
    "tag_any_only": {"total": 0, "counts": {**ZERO, "unlabeled": 5}, "f": f(tagF={"inc": [], "exc": [], "any": True, "none": False})},
    "pending_empty": {"total": 0, "counts": {**ZERO, "unlabeled": 5, "approved": 3, "trashed": 2}, "f": f()},
    "approved_empty": {"total": 0, "counts": {**ZERO, "pending": 2, "skipped": 1}, "f": f("approved")},
    "ids_empty": {"total": 0, "counts": {**ZERO, "pending": 2}, "f": f("ids")},
    "live_only_trash": {"total": 0, "counts": {**ZERO, "trashed": 2}, "f": f("live")},
}


@pytest.fixture(scope="module")
def hints(node, app, tmp_path_factory) -> dict:
    script = "\n".join([
        f"const CASES = {json.dumps(EMPTY_CASES, ensure_ascii=False)};",
        js_const(app, "EMPTY_STATUS"),
        *(js_function(app, n) for n in ("workLabel", "workTodo", "emptyHint")),
        "const out = {};",
        "for (const [name, c] of Object.entries(CASES)) out[name] = emptyHint({ ...c, work: c.work || null, noneKey: '__none__' });",
        "process.stdout.write(JSON.stringify(out));",
    ])
    return run_node(node, script, tmp_path_factory.mktemp("empty"))


def acts(h):
    return [a for a, _ in h["actions"]]


def test_a_listed_image_just_needs_picking(hints):
    assert hints["listed"] == {"text": "왼쪽 목록에서 이미지를 고르세요.", "actions": []}


@pytest.mark.parametrize("name", ["no_images", "no_images_filtered", "old_server_counts"])
def test_with_no_images_at_all_it_is_the_first_run_screen(hints, name):
    """이미지가 하나도 없으면 첫 화면 (2026-12-13 UI 리뷰 P2-1 — 사용자 '첫 실행 화면'): 제목 · 이미지·폴더 가져오기(바로 파일 고르기)·
    영상에서 뽑기가 큰 단추(첫째가 주 동작) · 폴더 스캔은 작게. 프로젝트가 하나뿐이면 다른 프로젝트 열기는 없다."""
    h = hints[name]
    assert h["title"] == "첫 작업을 시작하세요" and h["big"] == 3
    assert acts(h) == ["files", "dir", "capture", "scan"]
    assert "아직 이미지가 없습니다" in h["text"] and "폴더 스캔 → 학습" not in h["text"]


def test_the_first_run_screen_offers_other_projects_only_when_there_are_some(hints):
    assert acts(hints["no_images_projects"]) == ["files", "dir", "capture", "scan", "projects"]
    assert "title" not in hints["camera"] and "title" not in hints["work_done"]     # 첫 화면만 제목이 있다


def test_unknown_counts_do_not_claim_the_data_is_empty(hints):
    h = hints["no_counts"]
    assert "아직" not in h["text"] and h["actions"] == []


def test_an_emptied_work_batch_points_back_to_the_batches(hints):
    done = hints["work_done"]
    assert acts(done) == ["work", "clear"]
    assert "작업 7 · 골목 사진" in done["text"] and "다 끝냈습니다" in done["text"]
    assert "'검수 대기' 이미지가 없습니다" in done["text"]
    still = hints["work_open"]                                    # 미라벨이 남은 배치 — 끝났다고 하지 않는다
    assert acts(still) == ["work", "clear"] and "다 끝냈습니다" not in still["text"]
    assert "작업 8 · 영상 캡처" in still["text"]
    assert "작업 9" in hints["work_unknown"]["text"]
    assert "작업 배치가 없는 이미지" in hints["work_none"]["text"]


@pytest.mark.parametrize("name", ["camera", "classes", "tag_none"])
def test_other_filters_offer_to_clear_them(hints, name):
    h = hints[name]
    assert acts(h) == ["clear"] and "필터에 맞는" in h["text"]


def test_an_empty_status_offers_statuses_that_have_images(hints):
    h = hints["pending_empty"]
    assert h["actions"] == [["status:unlabeled", "미라벨 5장 보기"], ["status:approved", "승인됨 3장 보기"]]   # 많아야 둘
    assert "'검수 대기' 이미지가 없습니다" in h["text"] and "자동 라벨링" in h["text"]
    a = hints["approved_empty"]
    assert a["actions"] == [["status:pending", "검수 대기 2장 보기"], ["status:skipped", "건너뜀 1장 보기"]]
    assert "자동 라벨링" not in a["text"]                         # 미라벨이 없으면 권하지 않는다
    assert acts(hints["tag_any_only"]) == ["status:unlabeled"]    # '하나라도' 는 거르는 조건이 아니다
    assert hints["ids_empty"]["text"].startswith("지정한 id 의 이미지가 없습니다")
    assert hints["live_only_trash"]["actions"] == [["status:trashed", "휴지통 2장 보기"]]


def test_the_status_names_match_the_status_select(app):
    html = (WEB / "index.html").read_text(encoding="utf-8")
    sel = html[html.index('<select id="filter-status"'):]
    sel = sel[:sel.index("</select>")]
    options = dict(re.findall(r'<option value="(\w+)"[^>]*>([^<]+)</option>', sel))
    statuses = json.loads(js_const(app, "EMPTY_STATUS").split("=", 1)[1].strip().rstrip(";"))
    for value, name in statuses:
        assert options[value] == name


@pytest.fixture(scope="module")
def rendered(node, app, tmp_path_factory) -> dict:
    """renderEmptyHint 를 가짜 DOM 으로 — 열린 이미지가 없으면 가운데에, 있으면(보던 이미지가 남았다) 빈 목록의 줄에 낸다.
    글은 글자로만 들어가고, 단추는 emptyAction 으로 가는가. emptyAction 의 갈래도."""
    script = "\n".join([
        js_const(app, "EMPTY_STATUS"),
        *(js_function(app, n) for n in EMPTY_PARTS),
        "const calls = [];",
        "const el = (tag) => ({ tag, children: [], className: '', textContent: '', onclick: null,",
        "  append(...c) { this.children.push(...c); }, replaceChildren(...c) { this.children = [...c]; },",
        "  set innerHTML(v) { calls.push(['innerHTML', v]); } });",
        "const document = { createElement: el };",
        "const box = el('div'), row = el('li');",
        "let listEmpty = true;",
        "const status = { value: 'pending' };",
        "const $ = (sel) => (sel === '#empty-hint' ? box : sel === '#filter-status' ? status",
        "  : sel === '#image-list li.list-empty' ? (listEmpty ? row : null) : null);",
        "const setView = (v) => calls.push(['setView', v]);",
        "const startJob = (k) => calls.push(['startJob', k]);",
        "const clearFilters = () => calls.push(['clearFilters']);",
        "const reloadList = () => calls.push(['reloadList', status.value]);",
        "let FILTER = { status: 'pending', classes: [], empty: false, camera: '', domain: '', split: '', work: '7',",
        "  tagF: { inc: [], exc: [], any: false, none: false } };",
        "const filterState = () => FILTER;",
        "const S = { cur: null, total: 0, counts: { pending: 0, unlabeled: 0, reviewed: 0, approved: 2, skipped: 0, trashed: 0 },",
        "  works: [{ id: 7, kind: 'upload', name: '<b>굵게</b>', counts: { approved: 2 } }], workNoneKey: '__none__' };",
        "const look = (n) => ({ text: n.children[0]?.textContent, cls: n.children[0]?.className,",
        "  buttons: (n.children[1]?.children || []).map((b) => b.textContent) });",
        "renderEmptyHint();                                   // 열린 이미지 없음 — 가운데에, 목록의 줄은 짧게",
        "const noImage = { center: look(box), row: look(row) };",
        "for (const b of box.children[1].children) b.onclick();",
        "for (const a of ['capture', 'scan', 'status:unlabeled', 'nonsense']) emptyAction(a);",
        "S.cur = { id: 1 }; box.children = ['kept'];",
        "renderEmptyHint();                                   // 보던 이미지가 남았다 — 가운데는 그대로, 목록의 줄에",
        "const stale = { center: box.children, row: look(row) };",
        "listEmpty = false; FILTER = { ...FILTER, work: '' }; S.total = 3;",
        "renderEmptyHint();                                   // 목록이 차 있으면 줄이 없다 — 가운데도 그대로",
        "process.stdout.write(JSON.stringify({ noImage, stale, calls, full: box.children }));",
    ])
    return run_node(node, script, tmp_path_factory.mktemp("render"))


def test_the_hint_is_written_as_text_with_buttons_that_do_the_same_as_the_menus(rendered):
    center = rendered["noImage"]["center"]
    assert "작업 7 · <b>굵게</b>" in center["text"] and center["cls"] == "empty-text"  # 배치 이름이 태그로 읽히지 않는다
    assert center["buttons"] == ["작업 배치로", "필터 풀기"]
    assert rendered["noImage"]["row"] == {"text": "해당 상태의 이미지가 없습니다", "cls": "empty-text", "buttons": []}
    assert rendered["calls"] == [["setView", "work"], ["clearFilters"], ["setView", "capture"], ["startJob", "scan"],
                                 ["reloadList", "unlabeled"]]               # 모르는 할 일은 아무것도 안 한다·innerHTML 없음


def test_with_an_image_still_open_the_hint_goes_to_the_empty_list_row(rendered):
    """필터를 바꿨거나 작업 배치의 마지막 장을 승인해 목록이 비어도 가운데에는 보던 이미지가 남는다 — 그때는 목록의 줄에."""
    stale = rendered["stale"]
    assert stale["center"] == ["kept"]
    assert "작업 7 · <b>굵게</b>" in stale["row"]["text"] and stale["row"]["buttons"] == ["작업 배치로", "필터 풀기"]
    assert rendered["full"] == ["kept"]


def test_the_hint_is_refreshed_where_the_reason_can_change(app):
    for fn in ("loadImageList", "clearCurrent", "loadWorks"):
        assert "renderEmptyHint();" in js_function(app, fn), fn
    empty_branch = js_function(app, "renderImageList").split("S.chunks.forEach")[0]
    assert 'li.className = "list-empty";' in empty_branch and "renderEmptyHint();" in empty_branch


# ----------------------------------------------------------------- 캔버스 위 = 그리는 도구, 아래 = 끝내는 동작 (같은 날 재배치)

TOOL_KEYS = {"box": "B", "sam": "C", "mask": "M", "pan": "D"}


def _bars() -> tuple[str, str]:
    html = (WEB / "index.html").read_text(encoding="utf-8")
    head = html[html.index('<div class="stage-head">'):html.index('<div class="canvas-wrap"')]
    foot = html[html.index('<div class="stage-foot">'):]
    return head, foot[:foot.index("</section>")]


def test_tools_sit_above_the_canvas_and_finishing_actions_below(app):
    """Astra 제안 1번(사용자 '위 줄 하나로') — 위 줄은 그리는 도구와 예측 비교, 아래는 끝내는 동작.
    2026-11-30 (Astra 비평 2단계, 사용자 '넷 다 진행'): 아래를 두 줄로 — 윗줄(foot-meta)은 촬영 형태(앞에 '지정 후 다음')·평소 단축키·
    단축키 전체(?)·휴지통(오른쪽 끝, 승인과 다른 줄), 아랫줄(foot-main)은 이전·건너뛰기·승인·검수 대기로·저장 상태**만**."""
    head, foot = _bars()
    tools = re.findall(r'<button[^>]*class="btn btn-sm tool" data-mode="(\w+)"[^>]*>[^<]*<kbd>(\w)</kbd>', head)
    assert tools == list(TOOL_KEYS.items())                       # 새 박스·SAM·가릴 영역·화면 끌기, 단추마다 그 키
    assert 'id="btn-pred"' in head and 'class="tool-bar"' in head
    for later in ('class="domain-bar"', 'id="save-state"', 'id="btn-approve"', 'id="btn-trash"'):
        assert later not in head, later
    assert foot.index('class="foot-row foot-meta"') < foot.index('class="foot-row foot-main"')   # 승인 줄이 맨 아래
    meta = foot[foot.index('class="foot-row foot-meta"'):foot.index('class="foot-row foot-main"')]
    main = foot[foot.index('class="foot-row foot-main"'):]
    for row, order in ((meta, ['class="domain-bar"', 'id="hints-idle"', 'id="btn-keys"', 'id="btn-trash"', 'id="btn-purge"']),
                       (main, ['id="btn-prev"', 'id="btn-skip"', 'id="btn-approve"', 'id="btn-to-pending"', 'id="save-state"'])):
        at = [row.index(x) for x in order]
        assert at == sorted(at), dict(zip(order, at))
    # 아랫줄엔 그 밖의 것이 없다 — id 없는 마디(도메인 묶음 같은)도
    tags = re.findall(r"<(?:button|span|div)\b[^>]*>", main)
    assert [re.search(r'id="([\w-]+)"', t).group(1) if 'id="' in t else t for t in tags] == [
        "btn-prev", "btn-skip", "btn-approve", "btn-to-pending", "save-state"]
    domain = meta[meta.index('class="domain-bar"'):meta.index('id="hints-idle"')]
    assert "지정 후 다음" in domain.split("<button")[0]        # 단추 앞의 글 — 토글이 아니라 정하고 다음 장으로
    assert "tool-bar" not in foot and "btn-pred" not in foot
    css = re.sub(r"\s+", " ", (WEB / "style.css").read_text(encoding="utf-8"))
    assert re.search(r"\.foot-meta #btn-keys \{ margin-left: auto;", css)        # 단축키·휴지통은 윗줄의 오른쪽 끝
    # 가운데 칸이 좁으면(760px 아래): 단추의 키 표시를 뺀다 — 1100px 창에서 두 줄이 가운데 폭을 넘었다. 2026-11-30 부터 창 폭(@media
    # 1180px)이 아니라 가운데 칸의 폭(@container stage)으로 가른다: 가운데 폭은 끌어 넓히는 왼쪽 목록에도 달려, 1181–1279px 창에서
    # 위 줄이 넘쳐 '맞춤' 이, 아래 줄이 넘쳐 휴지통이 잘렸다(브라우저로 봄)
    assert re.search(r"\.stage \{ container: stage / inline-size; \}", css)
    narrow = css[css.index("@container stage (max-width: 759px)"):]
    narrow = narrow[:narrow.index("} }") + 3]
    assert ".stage-head .btn kbd, .stage-foot .btn kbd { display: none; }" in narrow
    assert "@media (max-width: 1180px)" not in css                                              # 창 폭으로 가르지 않는다
    # 그래도 넘치면 아래 줄은 잘리지 말고 둘째 줄로 — 어느 폭에서나(1280px 창에서 휴지통이 잘렸다, Astra 비평). 11-30 부터 두 줄 각각
    assert re.search(r"\.foot-row \{ gap: 8px; flex-wrap: wrap;", css)
    assert re.search(r"\.stage-foot \{ display: flex; flex-direction: column;", css)
    assert re.search(r"\.stage-head \.img-name \{ flex-shrink: 0; max-width: 30%; \}", css)       # 이름은 지킨다
    # 좁은 칸 규칙은 같은 무게의 바탕 규칙(.tool-bar .tool·.img-name)보다 뒤에 있어야 이긴다
    base = [css.index(".tool-bar .tool { padding:"), css.index(".stage-head .img-name { flex-shrink: 0")]
    assert css.index("@container stage (max-width: 759px)") > max(base)
    # 전의 모드 표시는 남지 않았다(주석의 옛 이름은 괜찮다)
    assert '$("#mode-badge")' not in app and 'id="mode-badge"' not in head + foot and ".mode-badge" not in css


def test_each_tool_button_means_the_same_mode_as_its_key(app):
    """단추의 data-mode 가 app.js 의 모드이고, 단추에 적은 키가 keydown 에서 그 모드로 간다 — 단추를 누르면 그 모드로(포커스를 놓고)."""
    modes = js_const(app, "MODE_LABEL")
    keydown = js_function(app, "onKeydown")
    for mode, key in TOOL_KEYS.items():
        assert f"{mode}:" in modes
        assert re.search(rf'case "{key.lower()}": case "{key}":[^\n]*setMode\("{mode}"\)', keydown), (mode, key)
    wiring = app[app.index('document.querySelectorAll(".tool-bar [data-mode]").forEach((b) => {\n  b.onclick'):]
    wiring = wiring[:wiring.index("});")]
    assert "e.currentTarget.blur(); setMode(b.dataset.mode);" in wiring


MODE_CASES = {
    "box": {"mode": "box"},
    "sam_waiting": {"mode": "sam", "samBusy": True},
    "mask_poly": {"mode": "mask", "poly": 3},
    "ctrl_from_box": {"mode": "box", "ctrl": True},              # Ctrl 을 누른 동안 화면 끌기
    "ctrl_from_pan": {"mode": "pan", "ctrl": True},              # 화면 끌기에서는 반대로 새 박스
}


@pytest.fixture(scope="module")
def modes(node, app, tmp_path_factory) -> dict:
    script = "\n".join([
        f"const CASES = {json.dumps(MODE_CASES)};",
        "let S, drag = null;",
        "const canvas = { style: {} };",
        "const mk = (mode) => { const c = new Set(); return { dataset: { mode }, attrs: {},",
        "  classList: { toggle(n, on) { if (on) c.add(n); else c.delete(n); } , list: c },",
        "  setAttribute(k, v) { this.attrs[k] = v; } }; };",
        "const BTNS = ['box', 'sam', 'mask', 'pan'].map(mk);",
        "const polyN = { textContent: '' };",
        "const bodyCls = new Set();",
        "const document = { body: { classList: { toggle(n, on) { if (on) bodyCls.add(n); else bodyCls.delete(n); } } },",
        "  querySelectorAll: (sel) => (sel === '.tool-bar [data-mode]' ? BTNS : []) };",
        "const $ = (sel) => (sel === '#poly-n' ? polyN : null);",
        *(js_function(app, n) for n in ("effectiveMode", "rectDrawing", "drawingKind", "renderDrawState", "renderMode")),
        "const out = {};",
        "for (const [name, c] of Object.entries(CASES)) {",
        "  S = { mode: c.mode, ctrl: !!c.ctrl, samBusy: !!c.samBusy, cur: { id: 1 },",
        "        poly: c.poly ? { id: 1, pts: Array.from({ length: c.poly }, () => [0, 0]) } : null };",
        "  polyN.textContent = '';",
        "  renderMode();",
        "  out[name] = { buttons: Object.fromEntries(BTNS.map((b) => [b.dataset.mode,",
        "    { cls: [...b.classList.list].sort(), pressed: b.attrs['aria-pressed'] }])), polyN: polyN.textContent,",
        "    body: [...bodyCls].sort() };",
        "}",
        "process.stdout.write(JSON.stringify(out));",
    ])
    return run_node(node, script, tmp_path_factory.mktemp("modes"))


@pytest.mark.parametrize("name, lit, extra", [
    ("box", "box", []), ("sam_waiting", "sam", []), ("mask_poly", "mask", []),
    ("ctrl_from_box", "pan", ["temp"]), ("ctrl_from_pan", "box", ["temp"]),
])
def test_render_mode_lights_the_current_tool(modes, name, lit, extra):
    got = modes[name]["buttons"]
    for mode, b in got.items():
        want = (["on", *extra] if mode == lit else []) + (["busy"] if mode == "sam" and name == "sam_waiting" else [])
        assert b["cls"] == sorted(want), (mode, b)
        assert b["pressed"] == ("true" if mode == lit else "false")


def test_the_polygon_point_count_moves_to_the_drawing_banner(modes):
    assert modes["mask_poly"]["polyN"] == "3" and modes["mask_poly"]["body"] == ["drawing", "drawing-poly"]
    assert modes["box"]["polyN"] == ""                             # 그리는 중이 아니면 건드리지 않는다
    html = (WEB / "index.html").read_text(encoding="utf-8")
    assert '<span id="poly-n">' in _between(html, "hints-poly")


# ----------------------------------------------------------------- 누르기 전에 무엇을 하게 되는지 (같은 날 Astra 제안 1·2번)

@pytest.fixture(scope="module")
def labels(node, app, tmp_path_factory) -> dict:
    """위쪽 메뉴의 자동 라벨링 글(predictMenuText)·작업 칸 제목(jobTitle)·작업 배치 카드의 주 단추(workOpenLabel·workCard)."""
    work = (WEB / "work.js").read_text(encoding="utf-8")
    cards = {
        "mixed": {"pending": 12, "unlabeled": 6},
        "unlabeled_only": {"unlabeled": 6},
        "reviewed_left": {"reviewed": 3, "approved": 5},
        "done": {"approved": 5, "skipped": 1},
        "many": {"pending": 1234},
    }
    script = "\n".join([
        f"const CARDS = {json.dumps(cards)};",
        js_const(app, "JOB_NAME"),
        js_const_lines(work, "WK_STATUS"),
        *(js_function(app, n) for n in ("jobTitle", "predictMenuText")),
        *(js_function(work, n) for n in ("workFirstStatus", "workOpenLabel", "workCard")),
        "const W = { busy: new Set() };",
        "const S = { queue: [], jobNow: null };",
        js_function(work, "workQueueInfo"),
        "const camLabel = (c) => c.key, wkWhen = () => '';",
        "const fake = () => ({ textContent: '', title: '' });",
        "const document = { createElement: () => { const parts = { '.wk-name': fake(), '.wk-meta': fake() };",
        "  return { dataset: {}, className: '', innerHTML: '', querySelector: (s) => parts[s] }; } };",
        "const out = { menu: [predictMenuText({ unlabeled: 1234 }), predictMenuText(null), predictMenuText({ unlabeled: 0 })],",
        "  titles: [jobTitle({ kind: 'predict', scope: '작업 3의 미라벨' }), jobTitle({ kind: 'predict' }),",
        "           jobTitle({ kind: 'scan', scope: '' }), jobTitle({ kind: 'mystery' })], cards: {} };",
        "for (const [name, counts] of Object.entries(CARDS)) {",
        "  const b = { id: 7, kind: 'scan', name: null, counts, total: Object.values(counts).reduce((a, n) => a + n, 0), cameras: [] };",
        "  const html = workCard(b).innerHTML;",
        r"""  const main = html.match(/<button class="btn btn-sm btn-primary" data-act="open" data-status="(\w+)"[^>]*>([^<]*)<\/button>/);""",
        r"""  const predict = html.match(/data-act="predict"[^>]*>([^<]*)<\/button>/);""",
        "  out.cards[name] = { label: workOpenLabel(b), status: main && main[1], button: main && main[2], predict: predict && predict[1] };",
        "}",
        "process.stdout.write(JSON.stringify(out));",
    ])
    return run_node(node, script, tmp_path_factory.mktemp("labels"))


def test_the_menu_says_auto_labeling_runs_over_the_whole_project(labels, app):
    assert labels["menu"][0] == {"plain": "자동 라벨링 — 전체 미라벨 1,234장", "tiles": "자동 라벨링 (타일) — 전체 미라벨 1,234장"}
    assert labels["menu"][1]["plain"] == "자동 라벨링 — 전체 미라벨"          # 수를 모르면 범위만
    assert labels["menu"][2]["plain"] == "자동 라벨링 — 전체 미라벨 0장"
    state = js_function(app, "loadState")
    assert "predictMenuText(c)" in state and '$("#btn-predict").textContent = pm.plain;' in state
    assert '$("#btn-predict-tiles").textContent = pm.tiles;' in state


def test_the_job_title_carries_what_it_runs_over(labels, app):
    assert labels["titles"] == ["자동 라벨링 — 작업 3의 미라벨", "자동 라벨링", "폴더 스캔", "mystery"]
    assert '$("#job-kind").textContent = jobTitle(job);' in js_function(app, "watchJob")


@pytest.mark.parametrize("name, status, button", [
    ("mixed", "pending", "검수 대기 12장 열기"),          # 검수 대기 → 미라벨 → 검수 끝 순(workFirstStatus)
    ("unlabeled_only", "unlabeled", "미라벨 6장 열기"),   # 손으로 시작하는 길도 보인다
    ("reviewed_left", "reviewed", "검수 끝 3장 열기"),
    ("done", "live", "열기"),                             # 할 일이 없으면 휴지통 빼고 전체
    ("many", "pending", "검수 대기 1,234장 열기"),
])
def test_the_batch_card_names_where_open_goes(labels, name, status, button):
    card = labels["cards"][name]
    assert (card["status"], card["button"], card["label"]) == (status, button, button)   # 적힌 상태를 그대로 넘긴다


def test_the_batch_card_keeps_its_own_auto_label_count(labels):
    assert labels["cards"]["mixed"]["predict"] == "자동 라벨링 (미라벨 6장)"
    assert labels["cards"]["done"]["predict"] == "자동 라벨링"
