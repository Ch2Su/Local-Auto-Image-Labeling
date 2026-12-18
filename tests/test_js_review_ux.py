"""검수 화면의 UI 리뷰 1단계 (2026-12-13 — 사용자 'Step 1 first'). app.js 의 함수를 글자로 떼어 가짜 DOM 으로 돌린다.

지키는 것:
- 창 크기 (P1-3, `resizeCanvas`·`fitView`·`viewIsFit`): 화면이 맞춤 그대로면 창이 바뀔 때 다시 맞춘다(전에는 배율이 남아 창을 줄이면
  오른쪽이 잘렸다). 사람이 확대·이동한 화면은 배율을 두고 가운데 보던 자리를 가운데에 둔다. 숨어서 0 이 된 크기는 기억하지 않는다.
- 배율 (`renderZoom`): 캔버스 오른쪽 아래에 원본 대비 %, 맞춤 그대로면 '맞춤' 을 붙인다. 사진이 없으면 비운다.
- 숫자 키의 대상 (P1-1, `renderClassTarget`·`setClass`): 박스를 고른 동안은 '선택한 박스 수정 중' 으로 강조하고, 숫자 키로 그 박스를
  바꾸면 토스트로 알린다(동작은 그대로). 이름은 글자로만.
- 끝 안내 (P1-2, `advanceFrom`·`renderListDone`·`closeListDone`): 보던 목록의 마지막 장을 끝내 목록이 비면 토스트 대신 캔버스 위
  안내를 띄우고 승인 단추를 숨긴다. 배치를 다 끝냈는지·검수 끝이 남았는지 가른다. 목록이 다시 차거나 다른 장을 열면 닫는다.
  안내가 떠 있는 동안 Space·Enter 는 승인하지 않는다.
- 긴 파일명 (P2-3, `splitTail`): 머리·꼬리로 나눠 꼬리(프레임 번호·시각)는 늘 보인다. 둘을 이으면 원래 이름이다.
- 타일 메뉴 설명 (P2-5, `tilesTitle`): 문턱은 /api/state 의 tiles 로 만든다 — 확대 확인은 verify_min_side 이상인 큰 사진에만이라고
  적고, 낡는 측정 수(3.6배·val 291장)는 적지 않는다.
"""

from __future__ import annotations

import json

import pytest

from helpers import WEB, run_node
from test_js_parity import find_node, js_const, js_function


@pytest.fixture(scope="module")
def node():
    found = find_node()
    if found is None:
        pytest.skip("node 가 없어 화면(JS) 쪽을 돌릴 수 없습니다")
    return found


@pytest.fixture(scope="module")
def app() -> str:
    return (WEB / "app.js").read_text(encoding="utf-8")


# ----------------------------------------------------------------- 창 크기·배율 (P1-3)

@pytest.fixture(scope="module")
def view(node, app, tmp_path_factory) -> dict:
    script = "\n".join([
        "const window = { devicePixelRatio: 1 };",
        "const canvas = { clientWidth: 1000, clientHeight: 600, width: 0, height: 0 };",
        "const ctx = { setTransform() {} };",
        "let draws = 0; const draw = () => { draws++; renderZoom(); };",
        "const zoomEl = { textContent: '' };",
        "const $ = (q) => (q === '#zoom-pct' ? zoomEl : null);",
        "const S = { cur: { width: 1600, height: 900 }, img: {}, view: { scale: 1, ox: 0, oy: 0 }, pendingFit: false, canvasSize: null };",
        *(js_function(app, n) for n in ("fitView", "viewIsFit", "renderZoom", "resizeCanvas")),
        "const size = (w, h) => { canvas.clientWidth = w; canvas.clientHeight = h; resizeCanvas(); };",
        "const snap = () => ({ ...S.view, fit: undefined, isFit: viewIsFit(), zoom: zoomEl.textContent,",
        "  w: canvas.clientWidth, h: canvas.clientHeight });",
        "const centre = () => [(canvas.clientWidth / 2 - S.view.ox) / S.view.scale, (canvas.clientHeight / 2 - S.view.oy) / S.view.scale];",
        "const out = {};",
        "size(1000, 600); fitView(); out.fitted = snap();",
        "size(600, 400); out.shrunk = snap();                       // 맞춤 그대로 — 다시 맞춘다",
        "S.view.scale = 1.5; S.view.ox = -500; S.view.oy = -200; draw();   // 사람이 확대·이동했다",
        "out.zoomed = snap(); out.centreBefore = centre();",
        "size(900, 500); out.resized = snap(); out.centreAfter = centre();",
        "size(0, 0); out.hidden = snap(); out.sizeWhileHidden = S.canvasSize;",
        "size(1100, 500); out.reshown = snap(); out.centreReshown = centre();",
        "fitView(); size(0, 0); out.hiddenFit = { ...snap(), pending: S.pendingFit };",
        "size(700, 400); out.reshownFit = snap();",
        "S.view.scale = 0.045; draw(); out.tiny = zoomEl.textContent;",
        "S.img = null; draw(); out.noPicture = zoomEl.textContent;",
        "process.stdout.write(JSON.stringify(out));",
    ])
    return run_node(node, script, tmp_path_factory.mktemp("view"))


def _inside(v: dict) -> bool:
    return v["ox"] >= -1e-9 and v["oy"] >= -1e-9 and v["ox"] + 1600 * v["scale"] <= v["w"] + 1e-9 \
        and v["oy"] + 900 * v["scale"] <= v["h"] + 1e-9


def test_a_fitted_view_is_refitted_when_the_window_shrinks(view):
    """전에는 창을 줄여도 맞춤 배율이 남아 오른쪽이 잘렸다(리뷰: 1280 → 1024 에서 '맞춤' 을 다시 눌러야 했다)."""
    assert view["fitted"]["isFit"] and view["fitted"]["zoom"] == "맞춤 61%"
    shrunk = view["shrunk"]
    assert shrunk["isFit"] and _inside(shrunk) and shrunk["scale"] < view["fitted"]["scale"]
    assert shrunk["zoom"] == "맞춤 37%"


def test_a_zoomed_view_keeps_its_scale_and_the_point_in_the_middle(view):
    assert not view["zoomed"]["isFit"] and view["zoomed"]["zoom"] == "150%"
    assert view["resized"]["scale"] == 1.5
    assert view["centreAfter"] == pytest.approx(view["centreBefore"])


def test_a_hidden_canvas_is_not_remembered_as_a_size(view):
    """보기를 바꿔 캔버스가 숨으면(0×0) 화면을 건드리지 않고, 다시 보일 때 숨기 전 크기와 견준다."""
    assert view["hidden"]["scale"] == 1.5 and view["sizeWhileHidden"] == {"w": 900, "h": 500}
    assert view["centreReshown"] == pytest.approx(view["centreBefore"])
    assert view["hiddenFit"]["pending"] is True                  # 맞춤이던 화면은 보일 때 맞춘다
    assert view["reshownFit"]["isFit"] and _inside(view["reshownFit"]) and view["reshownFit"]["w"] == 700


def test_the_zoom_label_is_short_and_empty_without_a_picture(view):
    assert view["tiny"] == "4.5%" and view["noPicture"] == ""


def test_draw_keeps_the_zoom_and_class_target_current(app):
    body = js_function(app, "draw")
    head = body.split("if (S.cur && S.img && S.imgId !== S.cur.id) return;")[0]
    assert "renderZoom();" in head and "renderClassTarget();" in head     # 사진이 뜨기 전 일찍 돌아가는 줄보다 앞


# ----------------------------------------------------------------- 숫자 키의 대상 (P1-1)

@pytest.fixture(scope="module")
def target(node, app, tmp_path_factory) -> dict:
    script = "\n".join([
        js_const(app, "clsName"),
        "let writes = 0, html = 0;",
        "const label = { _t: '', get textContent() { return this._t; }, set textContent(v) { writes++; this._t = v; },",
        "  set innerHTML(v) { html++; } };",
        "const cls = new Set();",
        "const el = { title: '', querySelector: (q) => (q === '.ct-what' ? label : null),",
        "  classList: { toggle(n, on) { if (on) cls.add(n); else cls.delete(n); }, contains: (n) => cls.has(n) } };",
        "const $ = (q) => (q === '#cls-target' ? el : null);",
        "const toasts = []; const toast = (m) => toasts.push(m);",
        "let undos = 0, dirty = 0; const pushUndo = () => undos++, markDirty = () => dirty++, refresh = () => renderClassTarget();",
        "const S = { classes: ['person', 'car', '<b>x</b>'], boxes: [{ cls: 1, conf: 0.4, origin: 'auto' }], sel: -1, curClass: 0 };",
        *(js_function(app, n) for n in ("renderClassTarget", "setClass")),
        "const look = () => ({ text: label.textContent, editing: cls.has('editing'), title: el.title });",
        "const out = {};",
        "renderClassTarget(); out.idle = look();",
        "const w = writes; renderClassTarget(); out.rewrites = writes - w;",
        "S.sel = 0; renderClassTarget(); out.selected = look();",
        "setClass(0); out.changed = { ...look(), box: S.boxes[0], toasts: [...toasts], undos, dirty };",
        "setClass(0); out.same = { toasts: toasts.length, undos };          // 같은 클래스를 다시 — 아무것도 안 한다",
        "S.sel = -1; setClass(2); out.newBox = { ...look(), toasts: toasts.length, cur: S.curClass, box: S.boxes[0].cls };",
        "S.classes = []; renderClassTarget(); out.none = look().text;",
        "out.html = html;",
        "process.stdout.write(JSON.stringify(out));",
    ])
    return run_node(node, script, tmp_path_factory.mktemp("target"))


def test_without_a_selection_the_line_names_the_new_box_class(target):
    assert target["idle"]["text"] == "새 박스 클래스 · person" and not target["idle"]["editing"]
    assert target["rewrites"] == 0                                 # draw 마다 불려도 같으면 쓰지 않는다


def test_a_selected_box_is_shown_as_the_thing_the_number_keys_change(target):
    sel = target["selected"]
    assert sel["text"] == "선택한 박스 수정 중 · car" and sel["editing"] and "Esc" in sel["title"]


def test_changing_the_selected_box_by_number_key_says_so(target):
    """리뷰가 재현한 것: 트럭을 그린 뒤 다음 차를 위해 3 을 누르면 그 트럭이 car 로 바뀌어 저장된다. 동작은 두고 알린다."""
    ch = target["changed"]
    assert ch["box"] == {"cls": 0, "conf": None, "origin": "human"} and ch["undos"] == 1 and ch["dirty"] == 1
    assert ch["toasts"] == ["고른 박스: car → person"]                 # 되돌리기 단추는 test_js_review_ux3
    assert ch["text"] == "선택한 박스 수정 중 · person"
    assert target["same"] == {"toasts": 1, "undos": 1}


def test_without_a_selection_a_number_key_only_picks_the_next_class_as_text(target):
    nb = target["newBox"]
    assert nb["cur"] == 2 and nb["box"] == 0 and nb["toasts"] == 1     # 박스는 그대로, 알림 없음
    assert nb["text"] == "새 박스 클래스 · <b>x</b>" and target["html"] == 0
    assert target["none"] == "클래스가 없습니다"


# ----------------------------------------------------------------- 끝 안내 (P1-2)

DONE_PARTS = ("workLabel", "workTodo", "emptyHint", "renderEmptyHint", "renderListDone", "closeListDone", "emptyHintNodes",
              "emptyAction", "nextAfter", "advanceFrom", "renderFootDisabled")


@pytest.fixture(scope="module")
def done(node, app, tmp_path_factory) -> dict:
    script = "\n".join([
        js_const(app, "EMPTY_STATUS"),
        *(js_function(app, n) for n in DONE_PARTS),
        "let html = 0;",
        "const el = (tag) => { const c = new Set(); const kids = {}; return { tag, children: [], textContent: '', onclick: null,",
        "  className: '', cls: c, classList: { add: (n) => c.add(n), remove: (n) => c.delete(n), contains: (n) => c.has(n),",
        "    toggle: (n, on) => (on ? c.add(n) : c.delete(n)) },",
        "  querySelector: (q) => (kids[q] = kids[q] || el(q)), kids,",
        "  append(...x) { this.children.push(...x); }, replaceChildren(...x) { this.children = [...x]; },",
        "  set innerHTML(v) { html++; } }; };",
        "const document = { createElement: el };",
        "const hint = el('div'), row = el('li'), box = el('div'), approve = el('button'), status = { value: 'pending' };",
        "box.cls.add('hidden');",
        "const $ = (q) => ({ '#empty-hint': hint, '#image-list li.list-empty': row, '#list-done': box, '#btn-approve': approve,",
        "  '#filter-status': status })[q] || null;",
        "const calls = []; const setView = (v) => calls.push(['setView', v]), clearFilters = () => calls.push(['clear']);",
        "const startJob = () => {}, reloadList = () => {};",
        "const toasts = []; const toast = (m) => toasts.push(m);",
        "const loaded = []; const loadImage = async (id) => loaded.push(id);",
        "let FILTER = { status: 'pending', classes: [], empty: false, camera: '', domain: '', split: '', work: '7',",
        "  tagF: { inc: [], exc: [], any: false, none: false } };",
        "const filterState = () => FILTER;",
        "const C0 = { unlabeled: 0, pending: 0, reviewed: 0, approved: 0, skipped: 0, trashed: 0 };",
        "const S = { images: [], total: 0, cur: { id: 5 }, listDone: null, workNoneKey: '__none__',",
        "  counts: { ...C0, approved: 47, skipped: 3 },",
        "  works: [{ id: 7, kind: 'upload', name: '<i>퇴근길</i>', counts: { ...C0, approved: 47, skipped: 3 } }] };",
        "const look = () => ({ hidden: box.cls.has('hidden'), title: box.kids['.ld-title']?.textContent,",
        "  sub: box.kids['.ld-sub']?.textContent, text: box.kids['.ld-body']?.children[0]?.textContent,",
        "  buttons: (box.kids['.ld-body']?.children[1]?.children || []).map((b) => b.textContent),",
        "  approveHidden: approve.cls.has('done-hide'), listDone: S.listDone });",
        "(async () => {",
        "  const out = {};",
        "  await advanceFrom(5, [4, 5]); out.batchDone = { ...look(), toasts: [...toasts], loaded: [...loaded] };",
        "  for (const b of box.kids['.ld-body'].children[1].children) b.onclick();",
        "  out.calls = [...calls];",
        "  S.total = 3; renderEmptyHint(); out.refilled = look();          // 목록이 다시 찼다 — 끝낸 장을 보는 동안은 닫지 않는다",
        "  S.total = 0; S.works[0].counts = { ...C0, approved: 2, reviewed: 5 };     // 모아서 한꺼번에 — 검수 끝이 남았다",
        "  await advanceFrom(5, [5]); out.reviewedLeft = look();",
        "  S.cur = { id: 6 }; renderEmptyHint(); out.otherImage = look();   // 다른 장을 열었다",
        "  FILTER = { ...FILTER, work: '' };",
        "  S.cur = { id: 9 }; await advanceFrom(9, [1, 2]); out.notInList = { ...look(), toasts: [...toasts] };   // 목록에 없던 장",
        "  out.html = html;",
        "  process.stdout.write(JSON.stringify(out));",
        "})().catch((err) => { console.error((err && err.stack) || err); process.exit(1); });",
    ])
    return run_node(node, script, tmp_path_factory.mktemp("done"))


def test_finishing_the_last_image_of_a_batch_shows_a_done_card_not_a_toast(done):
    """리뷰: 한 장을 넣고 승인하면 왼쪽은 완료 안내, 가운데는 방금 승인한 장, 아래는 '승인 후 다음', 토스트는 '표시할 이미지가
    없습니다' 라 끝났는지 헷갈렸다."""
    d = done["batchDone"]
    assert not d["hidden"] and d["listDone"] == 5 and d["toasts"] == [] and d["loaded"] == []
    assert d["title"] == "✓ 이 작업 배치의 할 일을 다 끝냈습니다"
    assert d["sub"] == "작업 7 · <i>퇴근길</i> · 50장 중 승인됨 47 · 건너뜀 3"      # 배치 이름은 글자로
    assert "이 배치는 할 일을 다 끝냈습니다" in d["text"] and d["buttons"] == ["작업 배치로", "필터 풀기"]
    assert d["approveHidden"] is True
    assert done["calls"] == [["setView", "work"], ["clear"]] and done["html"] == 0


def test_the_card_stays_while_the_finished_image_is_shown_and_closes_when_another_opens(done):
    """목록이 다시 차도(그새 자동 라벨링·다른 탭이 배치에 장을 더했다) 끝낸 그 장을 보는 동안은 닫지 않는다 — 2026-12-18 Gemini 리뷰:
    전에는 닫아서 승인 단추가 돌아와, 한 번 더 누른 Space 가 그 '검수 끝' 장을 데이터셋에 올렸다. 제목만 바꾼다."""
    r = done["refilled"]
    assert not r["hidden"] and r["listDone"] == 5 and r["approveHidden"] is True
    assert r["title"] == "✓ 이 장까지 다 봤습니다 — 목록에 새 이미지가 들어왔습니다"
    assert r["text"] == "왼쪽 목록에서 이미지를 고르세요." and r["buttons"] == []
    o = done["otherImage"]
    assert o["hidden"] and o["listDone"] is None and o["approveHidden"] is False


def test_a_batch_with_reviewed_images_left_is_not_called_finished(done):
    r = done["reviewedLeft"]
    assert not r["hidden"] and r["title"] == "✓ 이 목록의 이미지를 다 봤습니다"
    assert r["sub"].endswith("검수 끝 5장은 작업 배치의 '데이터셋에 추가' 로 넣습니다")


def test_an_image_that_was_not_in_the_list_still_gets_the_old_toast(done):
    n = done["notInList"]
    assert n["hidden"] and n["listDone"] is None and n["toasts"] == ["표시할 이미지가 없습니다."]


def test_space_does_not_approve_while_the_done_card_is_up_and_other_images_close_it(app):
    space = js_function(app, "onKeydown").split('case " ":')[1].split('case "s":')[0]
    assert space.index("if (S.listDone != null)") < space.index('setStatus("approved")')
    assert "if (S.listDone != null && S.listDone !== id) closeListDone();" in js_function(app, "loadImageNow")
    assert '$("#list-done .ld-close").onclick' in app
    html = (WEB / "index.html").read_text(encoding="utf-8")
    assert 'id="list-done" class="list-done hidden"' in html and 'class="ld-close' in html


# ----------------------------------------------------------------- 긴 파일명 (P2-3)

NAMES = {
    "frame": "camera_20261213_183000_000001",
    "short": "short_name_01",
    "screenshot": "스크린샷 2026-02-01 123456",
    "nosep": "IMGABCDEFGHIJKLMNOP0001",
}


@pytest.fixture(scope="module")
def tails(node, app, tmp_path_factory) -> dict:
    script = "\n".join([
        js_function(app, "splitTail"),
        f"const NAMES = {json.dumps(NAMES, ensure_ascii=False)};",
        "const out = {}; for (const [k, s] of Object.entries(NAMES)) out[k] = splitTail(s);",
        "process.stdout.write(JSON.stringify(out));",
    ])
    return run_node(node, script, tmp_path_factory.mktemp("tails"))


def test_long_names_keep_their_frame_number_as_the_tail(tails):
    assert tails["frame"] == ["camera_20261213_183000", "_000001"]
    assert tails["screenshot"] == ["스크린샷 2026-02-01", " 123456"]
    assert tails["nosep"] == ["IMGABCDEFGHIJKL", "MNOP0001"]                # 구분자가 없으면 끝 8자
    assert tails["short"] == ["short_name_01", ""]
    for k, (hd, tl) in tails.items():
        assert hd + tl == NAMES[k]


def test_rows_without_tags_use_the_head_and_tail_spans(app):
    row = js_function(app, "itemRow")
    assert '<span class="bn mid"><span class="hd"></span><span class="tl"></span></span>' in row
    assert "splitTail(shortName(im.name))" in row
    css = (WEB / "style.css").read_text(encoding="utf-8")
    assert ".image-list .bn.mid > .tl { flex: none;" in css and ".image-list .bn.mid > .hd {" in css


# ----------------------------------------------------------------- 타일 메뉴 설명 (P2-5)

@pytest.fixture(scope="module")
def titles(node, app, tmp_path_factory) -> dict:
    from autolabel.tiling import DEFAULTS
    script = "\n".join([
        js_function(app, "tilesTitle"),
        f"const D = {json.dumps(DEFAULTS)};",
        "process.stdout.write(JSON.stringify({ base: tilesTitle(D), all: tilesTitle({ ...D, verify_min_side: 0 }),",
        "  off: tilesTitle({ ...D, verify_px: 0 }), every: tilesTitle({ ...D, small_px: 0 }), none: tilesTitle(null) }));",
    ])
    return run_node(node, script, tmp_path_factory.mktemp("titles"))


def test_the_tile_menu_says_the_zoom_check_is_only_for_big_photos(titles):
    base = titles["base"]
    assert "긴 변이 800px 넘는 이미지는 2×2 조각" in base and "긴 변 32px 미만" in base
    assert "긴 변이 3000px 이상인 큰 사진에서는 조각이 낸 박스를 저장 전에 원본 해상도로 확대해" in base
    for stale in ("3.6", "291", "1,601"):
        assert stale not in base                                        # 낡는 측정 수는 README 에만


def test_the_tile_menu_follows_the_settings(titles):
    assert "큰 사진" not in titles["all"] and "조각이 낸 박스를 저장 전에 원본 해상도로 확대" in titles["all"]
    assert "확대" not in titles["off"]
    assert "조각에서 나온 박스를 모두 더합니다" in titles["every"]
    assert "predict.tiles" in titles["none"] and "확대" not in titles["none"]


def test_the_tile_texts_no_longer_carry_old_numbers(app):
    assert '$("#btn-predict-tiles").title = tilesTitle(st.tiles);' in js_function(app, "loadState")
    html = (WEB / "index.html").read_text(encoding="utf-8")
    tile_btn = html.split('id="btn-predict-tiles"')[1].split("</button>")[0]
    assert "3.6" not in tile_btn and "291" not in tile_btn
    work = (WEB / "work.js").read_text(encoding="utf-8")
    assert "약 2배" not in work
