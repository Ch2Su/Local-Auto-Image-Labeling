"""검수 화면의 UI 리뷰 2단계 (2026-12-13 — 사용자 '2단계로 넘어가요'). app.js 의 함수를 글자로 떼어 가짜 DOM 으로 돌린다.

지키는 것:
- 집중 모드 (사용자 '집중 모드 하나'·키 `, `setFocusMode`): 라벨링에서 왼쪽 목록·목록 폭 손잡이·오른쪽 칸을 함께 숨긴다(이미지 보기·
  세 칸을 통째로 쓰는 보기는 그대로). 위 줄의 단추와 ` 가 켜고 끈다(키 반복은 버린다). 이 브라우저에 남고, 끌 때는 목록의 지금 줄로
  내린다. 숨은 클래스 칸 대신 캔버스 왼쪽 아래(`#focus-info`)가 숫자 키의 대상을 적는다. H(변경 내역)는 오른쪽 칸을 쓰니 집중 모드를 끈다.
- 상태 이름 (사용자 '공통만, 검수 끝 그대로'): 위쪽 수치는 '검수 대기'·'승인됨'(상태 칸과 같은 글), 정보 줄·이미지 보기의 미리 보기는
  영어 상태 값 대신 `statusName`. 목록의 '새로 받기' 는 작업 배치·데이터 점검과 같은 '새로 고침'. 상태 칸의 title 이 검수 끝을 설명한다.
- 작업 진행 줄 (P2-4, `workProgress`·`renderWorkProgress`): 목록이 작업 배치 하나로 걸러져 있을 때만 캔버스 왼쪽 위에. 휴지통은 세지
  않고 남은 것은 미라벨·검수 대기, 퍼센트는 내림. 배치 이름은 글자로만. 배치 필터를 풀면 숨는다.
- 첫 화면 (P2-1, `emptyHint`·`emptyHintNodes`·`emptyAction`): 이미지·폴더 가져오기는 이 누름 안에서 작업 배치의 파일 고르기를 열고
  작업 배치로 간다. 다른 프로젝트 열기는 프로젝트 고르기 메뉴를 연다. 열린 이미지가 없으면 승인·휴지통은 꺼지고, 이전·다음은 목록이
  비었을 때만 꺼진다(`renderFootDisabled`).
"""

from __future__ import annotations

import json
import re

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


@pytest.fixture(scope="module")
def html() -> str:
    return (WEB / "index.html").read_text(encoding="utf-8")


@pytest.fixture(scope="module")
def css() -> str:
    return (WEB / "style.css").read_text(encoding="utf-8")


# ----------------------------------------------------------------- 집중 모드

@pytest.fixture(scope="module")
def focus(node, app, tmp_path_factory) -> dict:
    script = "\n".join([
        "const set = () => { const c = new Set(); return { c, toggle(n, on) { if (on) c.add(n); else c.delete(n); },",
        "  contains: (n) => c.has(n) }; };",
        "const document = { body: { classList: set() } };",
        "const btn = { textContent: '집중', title: '', classList: set() };",
        "const $ = (q) => (q === '#btn-focus' ? btn : null);",
        "const store = new Map(); let broken = false;",
        "const localStorage = { setItem(k, v) { if (broken) throw new Error('꽉 참'); store.set(k, v); },",
        "  removeItem(k) { if (broken) throw new Error('꽉 참'); store.delete(k); } };",
        "let marks = 0; const markCurrent = () => marks++;",
        js_const(app, "FOCUS_KEY"),
        js_function(app, "setFocusMode"),
        js_const(app, "focusMode"),
        "const look = () => ({ on: focusMode(), body: [...document.body.classList.c], btn: btn.textContent,",
        "  btnOn: btn.classList.contains('on'), title: btn.title, saved: store.get('focusMode') ?? null, marks });",
        "const out = {};",
        "setFocusMode(true); out.on = look();",
        "setFocusMode(false); out.off = look();",
        "broken = true; setFocusMode(true); out.broken = look();          // 저장을 못 해도 켜진다",
        "process.stdout.write(JSON.stringify(out));",
    ])
    return run_node(node, script, tmp_path_factory.mktemp("focus"))


def test_focus_mode_hides_the_panels_by_a_body_class_and_is_remembered(focus):
    on = focus["on"]
    assert on["on"] and on["body"] == ["focus-mode"] and on["btnOn"]
    assert on["btn"] == "패널 보기" and "끄기 (`)" in on["title"] and on["saved"] == "1"
    assert on["marks"] == 0                                  # 숨기는 동안은 목록을 내리지 않는다


def test_leaving_focus_mode_scrolls_the_list_back_to_the_current_row(focus):
    off = focus["off"]
    assert not off["on"] and off["body"] == [] and not off["btnOn"]
    assert off["btn"] == "집중" and "(`)" in off["title"] and off["saved"] is None
    assert off["marks"] == 1                                 # 숨은 동안의 scrollIntoView 는 먹지 않았다


def test_focus_mode_still_works_when_it_cannot_be_saved(focus):
    assert focus["broken"]["on"] and focus["broken"]["btn"] == "패널 보기"


def test_the_backquote_key_toggles_focus_mode_and_h_leaves_it(app):
    keys = js_function(app, "onKeydown")
    assert 'if (e.key === "`" || (e.code === "Backquote" && !e.shiftKey)) {' in keys   # 키 자리 — test_js_review_ux3
    h = keys[keys.index('case "h": case "H"'):]
    h = h[:h.index("break;")]
    assert h.index("if (focusMode() && !S.histOpen) setFocusMode(false);") < h.index("toggleHistory();")  # 내역은 오른쪽 칸
    sheet = app[app.index("const KEY_SHEET"):]
    assert '[["`"], "집중 모드' in sheet[:sheet.index("];\n")]


def test_focus_mode_is_wired_to_the_button_and_restored_at_start(app, html):
    assert 'id="btn-focus"' in html and html.index('id="btn-fit"') < html.index('id="btn-focus"')
    assert '$("#btn-focus").onclick = (e) => { e.currentTarget.blur(); setFocusMode(!focusMode()); };' in app
    assert 'if (localStorage.getItem(FOCUS_KEY) === "1") setFocusMode(true);' in app


def test_focus_mode_only_hides_the_labeling_panels(css):
    sel = "body.focus-mode:not(.view-gallery):not(.view-full)"
    assert f"{sel} .layout {{ grid-template-columns: minmax(0, 1fr); }}" in css
    rule = css[css.index(f"{sel} .panel-left,"):]
    rule = rule[:rule.index("}")]
    for part in (".panel-left", ".list-resizer", "#panel-label", "display: none"):
        assert part in rule, part
    assert "body.focus-mode .focus-info" in css and "pointer-events: none" in css[css.index(".focus-info {"):][:400]


@pytest.fixture(scope="module")
def target(node, app, tmp_path_factory) -> dict:
    """숫자 키의 대상은 클래스 칸 위 줄과 집중 모드의 캔버스 왼쪽 아래 줄에 같은 글로."""
    script = "\n".join([
        js_const(app, "clsName"),
        "const set = () => { const c = new Set(); return { c, toggle(n, on) { if (on) c.add(n); else c.delete(n); },",
        "  contains: (n) => c.has(n) }; };",
        "const label = { textContent: '' }, fiCls = { textContent: '' };",
        "const el = { title: '', classList: set(), querySelector: (q) => (q === '.ct-what' ? label : null) };",
        "const fi = { classList: set(), querySelector: (q) => (q === '.fi-cls' ? fiCls : null) };",
        "const $ = (q) => (q === '#cls-target' ? el : q === '#focus-info' ? fi : null);",
        "const S = { classes: ['person', '<b>car</b>'], boxes: [{ cls: 1 }], sel: -1, curClass: 0 };",
        js_function(app, "renderClassTarget"),
        "const out = {};",
        "renderClassTarget(); out.idle = { text: fiCls.textContent, editing: fi.classList.contains('editing') };",
        "S.sel = 0; renderClassTarget(); out.sel = { text: fiCls.textContent, editing: fi.classList.contains('editing'),",
        "  same: fiCls.textContent === label.textContent };",
        "process.stdout.write(JSON.stringify(out));",
    ])
    return run_node(node, script, tmp_path_factory.mktemp("target2"))


def test_focus_info_mirrors_the_class_target_line(target):
    assert target["idle"] == {"text": "새 박스 클래스 · person", "editing": False}
    assert target["sel"] == {"text": "선택한 박스 수정 중 · <b>car</b>", "editing": True, "same": True}   # 글자로만


def test_the_focus_info_line_sits_in_the_canvas(html):
    wrap = html[html.index('id="canvas-wrap"'):]
    wrap = wrap[:wrap.index('class="draw-hints"')]
    assert 'id="focus-info"' in wrap and 'id="work-progress"' in wrap


# ----------------------------------------------------------------- 상태 이름·새로 고침

@pytest.fixture(scope="module")
def names(node, app, tmp_path_factory) -> dict:
    script = "\n".join([
        js_const(app, "EMPTY_STATUS"),
        js_function(app, "statusName"),
        "const out = {};",
        "for (const s of ['pending', 'unlabeled', 'reviewed', 'approved', 'skipped', 'trashed', 'weird', null, undefined])",
        "  out[String(s)] = statusName(s);",
        "process.stdout.write(JSON.stringify(out));",
    ])
    return run_node(node, script, tmp_path_factory.mktemp("names"))


def test_status_values_are_shown_by_their_korean_names(names):
    assert names == {"pending": "검수 대기", "unlabeled": "미라벨", "reviewed": "검수 끝", "approved": "승인됨",
                     "skipped": "건너뜀", "trashed": "휴지통", "weird": "weird", "null": "", "undefined": ""}


def test_the_info_line_and_the_gallery_preview_use_the_status_name(app):
    assert "${statusName(meta.status)}" in js_function(app, "renderImgMeta")
    gal = (WEB / "gallery.js").read_text(encoding="utf-8")
    assert "${statusName(im.status)}" in gal and "${im.status}" not in gal


def test_the_top_counts_use_the_same_names_as_the_status_select(app):
    body = js_function(app, "loadState")
    assert "<span>검수 대기 <b>${c.pending}</b></span>" in body and ">승인됨 <b>${c.approved}</b></span>" in body
    assert "<span>대기 <b>" not in body and ">승인 <b>" not in body
    assert "`검수 대기 ${c.pending}`" in body and "`승인됨 ${c.approved}`" in body


def test_the_work_view_and_batch_bar_call_approved_images_by_the_same_name(app):
    work = (WEB / "work.js").read_text(encoding="utf-8")
    assert '["approved", "승인됨"]' in work and '["approved", "데이터셋"]' not in work
    assert '["approved", "승인됨"]' in js_function(app, "renderWorkBar")


def test_every_refresh_button_is_called_new_refresh(html, app):
    for btn in ("btn-reload-list", "wk-reload", "hc-reload"):
        tag = html[html.index(f'id="{btn}"'):]
        assert tag[tag.index(">") + 1:].startswith("↻ 새로 고침"), btn
    for name in ("index.html", "app.js", "gallery.js", "work.js", "health.js"):
        assert "새로 받기'" not in (WEB / name).read_text(encoding="utf-8").replace("전에는 '새로 받기", ""), name
    assert "'↻ 새로 고침'" in app


def test_the_status_select_explains_reviewed(html):
    tag = html[html.index('<select id="filter-status"'):]
    tag = tag[:tag.index(">")]
    assert "검수 끝: 검수는 끝났지만 아직 데이터셋에 넣지 않은 이미지" in tag and "승인됨: 데이터셋에 든 이미지" in tag


# ----------------------------------------------------------------- 작업 진행 줄 (P2-4)

PROGRESS = {
    "mixed": {"id": 7, "name": "퇴근길", "counts": {"unlabeled": 2, "pending": 3, "reviewed": 5, "approved": 8, "skipped": 2,
                                                    "trashed": 4}},
    "floor": {"id": 8, "name": "새벽", "counts": {"pending": 1, "approved": 2}},
    "done": {"id": 9, "name": "<b>굵게</b>", "counts": {"approved": 3, "trashed": 1}},
    "empty": {"id": 10, "kind": "upload", "name": None, "counts": {"trashed": 2}},
    "big": {"id": 11, "name": "많음", "counts": {"pending": 1500, "approved": 500}},
}


@pytest.fixture(scope="module")
def progress(node, app, tmp_path_factory) -> dict:
    script = "\n".join([
        f"const CASES = {json.dumps(PROGRESS, ensure_ascii=False)};",
        "const set = () => { const c = new Set(); return { c, toggle(n, on) { if (on) c.add(n); else c.delete(n); },",
        "  contains: (n) => c.has(n) }; };",
        "const text = { textContent: '' }, fill = { style: { width: '' } };",
        "let html = 0;",
        "const el = { classList: set(), set innerHTML(v) { html++; },",
        "  querySelector: (q) => (q === '.wp-text' ? text : q === '.wp-bar > i' ? fill : null) };",
        "const bar = { classList: set() };",
        "const $ = (q) => (q === '#work-progress' ? el : q === '#work-bar' ? bar : null);",
        "const S = { filterWork: '', works: Object.values(CASES) };",
        *(js_function(app, n) for n in ("workLabel", "workProgress", "renderWorkProgress", "renderWorkBar")),
        "const out = { calc: {}, shown: {} };",
        "for (const [name, b] of Object.entries(CASES)) out.calc[name] = workProgress(b);",
        "for (const name of ['mixed', 'done']) {",
        "  renderWorkProgress(CASES[name]);",
        "  out.shown[name] = { text: text.textContent, width: fill.style.width, hidden: el.classList.contains('hidden'),",
        "    done: el.classList.contains('done') };",
        "}",
        "renderWorkBar();                                   // 배치 필터를 풀었다 — 왼쪽 줄과 함께 숨는다",
        "out.cleared = { hidden: el.classList.contains('hidden'), bar: bar.classList.contains('hidden') };",
        "out.html = html;",
        "process.stdout.write(JSON.stringify(out));",
    ])
    return run_node(node, script, tmp_path_factory.mktemp("progress"))


def test_progress_counts_seen_images_and_leaves_the_trash_out(progress):
    p = progress["calc"]["mixed"]
    assert (p["live"], p["left"], p["pct"]) == (20, 5, 75)
    assert p["text"] == "작업 7 · 퇴근길 · 진행 75% · 15/20장 · 남은 5장 · 검수 끝 5장 추가 대기"


def test_progress_rounds_down_so_unfinished_never_reads_100(progress):
    assert progress["calc"]["floor"]["pct"] == 66
    big = progress["calc"]["big"]
    assert big["pct"] == 25 and "500/2,000장 · 남은 1,500장" in big["text"]


def test_a_finished_or_empty_batch_says_so(progress):
    done = progress["calc"]["done"]
    assert done["pct"] == 100 and done["text"].endswith("· 3/3장 · 다 봤습니다")
    assert progress["calc"]["empty"] == {"text": "작업 10 · upload · 이미지 없음", "pct": 0, "left": 0, "live": 0}


def test_the_progress_line_is_text_with_a_bar_and_hides_without_a_batch(progress):
    mixed = progress["shown"]["mixed"]
    assert mixed["width"] == "75%" and not mixed["hidden"] and not mixed["done"]
    done = progress["shown"]["done"]
    assert "<b>굵게</b>" in done["text"] and done["done"] and done["width"] == "100%"   # 배치 이름은 글자로
    assert progress["cleared"] == {"hidden": True, "bar": True}
    assert progress["html"] == 0


def test_the_progress_line_stays_out_of_the_way(css):
    rule = css[css.index(".work-progress {"):][:400]
    assert "pointer-events: none" in rule
    assert "body.drawing .work-progress" in css                              # 그리는 중 안내와 같은 자리
    assert ".canvas-wrap:has(#list-done:not(.hidden)) .work-progress" in css   # 끝 안내가 배치를 끝냈는지 적는다


# ----------------------------------------------------------------- 첫 화면·꺼진 단추 (P2-1)

@pytest.fixture(scope="module")
def first(node, app, tmp_path_factory) -> dict:
    script = "\n".join([
        "const calls = [];",
        "const el = (tag) => ({ tag, children: [], className: '', textContent: '', onclick: null,",
        "  append(...c) { this.children.push(...c); } });",
        "const document = { createElement: el };",
        "const fake = (q) => ({ click: () => calls.push(['click', q]), disabled: false });",
        "const els = {}; const $ = (q) => (els[q] = els[q] || fake(q));",
        "const setTimeout = (fn) => { calls.push(['later']); fn(); };",
        "const setView = (v) => calls.push(['setView', v]);",
        "const startJob = () => {}, clearFilters = () => {}, reloadList = () => {};",
        *(js_function(app, n) for n in ("emptyHintNodes", "emptyAction", "renderFootDisabled")),
        "const out = {};",
        "const h = { title: '첫 작업을 시작하세요', text: '<i>글</i>', big: 3,",
        "  actions: [['files', 'a'], ['dir', 'b'], ['capture', 'c'], ['scan', 'd'], ['projects', 'e']] };",
        "const nodes = emptyHintNodes(h);",
        "out.nodes = nodes.map((n) => [n.className, n.textContent]);",
        "out.buttons = nodes[2].children.map((b) => b.className);",
        "out.plain = emptyHintNodes({ text: 'x', actions: [['clear', 'y']] }).map((n) => n.className);",
        "out.plainButtons = emptyHintNodes({ text: 'x', actions: [['clear', 'y']] })[1].children.map((b) => b.className);",
        "for (const a of ['files', 'dir', 'projects']) { calls.push(['--', a]); emptyAction(a); }",
        "out.calls = calls;",
        "const offs = () => Object.fromEntries(['#btn-approve', '#btn-trash', '#btn-prev', '#btn-skip'].map((q) => [q, $(q).disabled]));",
        "globalThis.S = { cur: null, images: [] }; renderFootDisabled(); out.empty = offs();",
        "S.images = [{ id: 1 }]; renderFootDisabled(); out.listed = offs();",
        "S.cur = { id: 1 }; renderFootDisabled(); out.open = offs();",
        "S.cur = null; delete S.images; renderFootDisabled(); out.noList = offs();",
        "process.stdout.write(JSON.stringify(out));",
    ])
    return run_node(node, script, tmp_path_factory.mktemp("first"))


def test_the_first_run_screen_has_a_title_and_big_buttons(first):
    assert first["nodes"][:2] == [["empty-title", "첫 작업을 시작하세요"], ["empty-text", "<i>글</i>"]]
    assert first["buttons"] == ["btn btn-primary", "btn", "btn", "btn btn-sm", "btn btn-sm"]
    assert first["plain"] == ["empty-text", "empty-actions"] and first["plainButtons"] == ["btn btn-sm"]


def test_importing_opens_the_file_picker_within_the_click_then_goes_to_the_batches(first):
    calls = first["calls"]
    files = calls[calls.index(["--", "files"]) + 1:calls.index(["--", "dir"])]
    assert files == [["click", "#wk-files"], ["setView", "work"]]       # 고르기 창이 먼저 — 보기를 바꾼 뒤면 막힐 수 있다
    folder = calls[calls.index(["--", "dir"]) + 1:calls.index(["--", "projects"])]
    assert folder == [["click", "#wk-dir"], ["setView", "work"]]
    assert calls[calls.index(["--", "projects"]) + 1:] == [["later"], ["click", "#projects .menu-btn"]]


def test_foot_buttons_are_off_without_an_image(first):
    assert first["empty"] == {"#btn-approve": True, "#btn-trash": True, "#btn-prev": True, "#btn-skip": True}
    assert first["listed"] == {"#btn-approve": True, "#btn-trash": True, "#btn-prev": False, "#btn-skip": False}   # 첫 장을 연다
    assert first["open"] == {"#btn-approve": False, "#btn-trash": False, "#btn-prev": False, "#btn-skip": False}
    assert first["noList"]["#btn-prev"] is True


def test_foot_buttons_follow_both_image_changes_and_list_changes(app):
    assert "renderFootDisabled();" in js_function(app, "renderStatusButtons")
    assert "renderFootDisabled();" in js_function(app, "renderEmptyHint")
    assert "renderEmptyHint();" in js_function(app, "clearCurrent")


def test_other_projects_are_counted_for_the_first_run_screen(app):
    body = js_function(app, "loadProjects")
    assert "S.projectCount = list.length;" in body and "if (!S.cur) renderEmptyHint();" in body
    assert "projects: S.projectCount || 0" in js_function(app, "renderEmptyHint")


def test_the_first_run_title_is_styled(css):
    assert re.search(r"\.empty-hint \.empty-title \{[^}]*font-size: 20px", css)
