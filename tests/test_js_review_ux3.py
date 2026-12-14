"""검수 화면의 UI 리뷰 남은 작은 묶음 (2026-12-14 — 사용자 '작은 묶음 진행'). app.js 의 함수를 글자로 떼어 가짜 DOM 으로 돌린다.

지키는 것:
- 집중 모드 키 (`onKeydown`): 글자 ` 로도 키 자리 Backquote(1 왼쪽)로도 켜고 끈다 — 한글 입력기가 조합 중이면 e.key 가 'Process' 이고,
  자판에 따라 그 자리의 글자가 다르다. Shift 를 누른 ~ 와 Ctrl 을 누른 것, 키 반복은 받지 않는다. 다른 키는 그대로 간다.
- 다음 작업 열기 (`emptyHint`·`emptyHintNodes`·`emptyAction`, 리뷰 P1-2): 작업 배치 필터의 배치를 다 끝냈을 때(할 일 0)만, 할 일이
  남은 다른 배치를 작업 배치 화면의 차례(새것 먼저)로 이 배치 다음 것(없으면 맨 앞)을 연다. 단추 글은 번호만, 배치 이름은 title 에.
  누르면 배치 칸의 '열기' 와 같은 `workOpen`.
- 클래스 변경 알림의 되돌리기 (`toast`·`setClass`·`pushUndo`·`undo`, 리뷰 P1-1): 알림 뒤에 누를 수 있는 '되돌리기' 를 달고 조금 더 오래
  둔다. 그 바꾸기가 아직 되돌리기 맨 위일 때만 되돌린다 — 그 뒤에 다른 편집을 했거나, 이미 Ctrl+Z 로 되돌렸거나, 다른 장이거나,
  되돌리기 칸이 비었으면(미라벨로) 되돌리지 않고 알린다.
"""

from __future__ import annotations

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


# ----------------------------------------------------------------- 집중 모드 키

# 무엇을 시키든 조용히 받는 대역 — onKeydown 이 부르는 그 밖의 화면 함수 자리에 선다(tests/pan_harness.js 와 같은 방식)
KEY_ENV = r"""
const anything = new Proxy(function () {}, {
  get: (t, k) => (k === "then" ? undefined : k === Symbol.toPrimitive ? () => "" : anything),
  set: () => true, apply: () => anything, construct: () => anything,
});
const calls = [];
let on = false;
const S = { ctrl: false, poly: null, listDone: null, sel: -1, msel: -1, boxes: [] };
const world = {
  S, modalOpen: () => false, viewKeydown: () => false, panKeyDown: () => false, rectDrawing: () => false,
  polyKey: () => false, keyForControl: () => false, renderMode: () => {}, document: { querySelector: () => null },
  setFocusMode: (v) => { calls.push(["focus", v]); on = v; }, focusMode: () => on,
  skipOrAdvance: () => calls.push(["skip"]), undo: () => calls.push(["undo"]),
};
const env = new Proxy(world, {
  has: (t, k) => typeof k === "string" && (k in t || !(k in globalThis)),
  get: (t, k) => (typeof k !== "string" ? undefined : k in t ? t[k] : anything),
});
"""


@pytest.fixture(scope="module")
def keys(node, app, tmp_path_factory) -> dict:
    import json

    code = js_function(app, "onKeydown")
    script = "\n".join([
        KEY_ENV,
        f"const onKeydown = new Function('env', 'with (env) {{ ' + {json.dumps(code)} + '; return onKeydown; }}')(env);",
        "const press = (key, code, more = {}) => { const e = { key, code, repeat: false, shiftKey: false, ctrlKey: false,",
        "  metaKey: false, altKey: false, target: { tagName: 'CANVAS' }, prevented: false, preventDefault() { this.prevented = true; },",
        "  ...more }; const n = calls.length; onKeydown(e); return { calls: calls.slice(n), prevented: e.prevented }; };",
        "const out = {};",
        "out.plain = press('`', 'Backquote');                          // 영문 입력",
        "out.ime = press('Process', 'Backquote');                      // 한글 입력기가 조합 중",
        "out.layout = press('`', 'IntlBackslash');                     // 자판에 따라 ` 가 다른 자리",
        "out.repeat = press('`', 'Backquote', { repeat: true });",
        "out.tilde = press('~', 'Backquote', { shiftKey: true });",
        "out.ctrl = press('`', 'Backquote', { ctrlKey: true });",
        "out.skip = press('s', 'KeyS');                                // 다른 키는 그대로",
        "out.undo = press('ㅋ', 'KeyZ', { ctrlKey: true });",
        "process.stdout.write(JSON.stringify(out));",
    ])
    return run_node(node, script, tmp_path_factory.mktemp("keys"))


def test_backquote_toggles_by_character_or_by_key_position(keys):
    """한글 입력 상태에서 ` 를 눌러도 집중 모드가 켜지고 꺼진다 — 조합 중이면 e.key 가 'Process' 라 글자만 보면 놓친다."""
    assert keys["plain"] == {"calls": [["focus", True]], "prevented": True}
    assert keys["ime"] == {"calls": [["focus", False]], "prevented": True}
    assert keys["layout"] == {"calls": [["focus", True]], "prevented": True}


def test_held_shifted_and_ctrl_backquote_do_not_toggle(keys):
    assert keys["repeat"] == {"calls": [], "prevented": True}       # 누르고 있어도 한 번만
    assert keys["tilde"]["calls"] == [] and keys["ctrl"]["calls"] == []


def test_other_keys_still_reach_their_handlers(keys):
    assert keys["skip"]["calls"] == [["skip"]] and keys["undo"]["calls"] == [["undo"]]


# ----------------------------------------------------------------- 다음 작업 열기

def _batch(i, todo, total=10):
    """id i 인 배치 — todo 장이 검수 대기, 나머지는 승인."""
    return {"id": i, "name": f"이름 {i}", "kind": "upload", "total": total, "counts": {"pending": todo, "approved": total - todo}}


@pytest.fixture(scope="module")
def nexts(node, app, tmp_path_factory) -> dict:
    import json

    # 작업 배치 화면의 차례(서버가 id 큰 것부터)
    works = [_batch(6, 3), _batch(5, 0, total=0), _batch(4, 0), _batch(3, 2), _batch(2, 0), _batch(1, 4)]
    script = "\n".join([
        js_const(app, "EMPTY_STATUS"),
        *(js_function(app, n) for n in ("workLabel", "workTodo", "emptyHint", "emptyHintNodes", "emptyAction")),
        f"const works = {json.dumps(works, ensure_ascii=False)};",
        "const by = (id) => works.find((b) => b.id === id);",
        "const f = (work) => ({ status: 'pending', work: String(work), classes: [], tagF: { inc: [], exc: [], none: false } });",
        "const hint = (id, list = works) => emptyHint({ total: 0, counts: { approved: 5 }, f: f(id), work: by(id), works: list,",
        "  noneKey: '__none__' });",
        "const acts = (h) => h.actions.map((a) => a.slice());",
        "const out = {};",
        "out.middle = acts(hint(4));                                   // 4 다음(더 오래된) 할 일 있는 배치는 3",
        "out.last = acts(hint(2));                                     // 2 뒤로는 1",
        "works.find((b) => b.id === 1).counts = { approved: 10 };",
        "out.wrap = acts(hint(2));                                     // 뒤에 없으면 맨 앞(6)",
        "out.none = acts(hint(4, [by(4), by(2)]));                     // 할 일 남은 다른 배치가 없다",
        "out.unfinished = acts(hint(6));                               // 이 배치에 할 일이 남았다(필터만 다 봤다)",
        "out.noList = acts(emptyHint({ total: 0, counts: { approved: 5 }, f: f(4), work: by(4), noneKey: '__none__' }));",
        # 단추 — 이름은 title 에만, 누르면 workOpen
        "const made = [];",
        "const document = { createElement: () => { const el = { className: '', textContent: '', title: '', onclick: null,",
        "  append() {} }; made.push(el); return el; } };",
        "emptyHintNodes(hint(4));",
        "out.buttons = made.filter((el) => el.onclick).map((el) => ({ text: el.textContent, title: el.title, cls: el.className }));",
        "const opened = []; const workOpen = (id) => opened.push(id); const setView = () => {};",
        "made.find((el) => el.onclick && el.textContent.startsWith('다음 작업')).onclick();",
        "out.opened = opened;",
        "process.stdout.write(JSON.stringify(out));",
    ])
    return run_node(node, script, tmp_path_factory.mktemp("nexts"))


def test_a_finished_batch_offers_the_next_batch_with_work_left(nexts):
    assert nexts["middle"][0] == ["open-work:3", "다음 작업 열기 (작업 3)", "작업 3 · 이름 3 — 할 일 2장"]
    assert [a[0] for a in nexts["middle"][1:]] == ["work", "clear"]           # 원래 단추는 그대로 뒤에
    assert nexts["last"][0][0] == "open-work:1"


def test_with_nothing_after_it_the_next_batch_wraps_to_the_first_open_one(nexts):
    assert nexts["wrap"][0][0] == "open-work:6"


def test_no_next_button_without_another_open_batch_or_before_the_batch_is_done(nexts):
    for case in ("none", "unfinished", "noList"):
        assert [a[0] for a in nexts[case]] == ["work", "clear"], case


def test_the_next_button_names_the_batch_only_in_its_title_and_opens_it_like_the_batch_card(nexts):
    first = nexts["buttons"][0]
    assert first == {"text": "다음 작업 열기 (작업 3)", "title": "작업 3 · 이름 3 — 할 일 2장", "cls": "btn btn-sm"}
    assert all(b["title"] == "" for b in nexts["buttons"][1:])
    assert nexts["opened"] == ["3"]


def test_the_empty_hint_gets_the_batch_list(app):
    body = js_function(app, "renderEmptyHint")
    assert "works: S.works" in body


# ----------------------------------------------------------------- 클래스 변경 알림의 되돌리기

@pytest.fixture(scope="module")
def undo_toast(node, app, tmp_path_factory) -> dict:
    script = "\n".join([
        js_const(app, "clsName"),
        # 알림 칸 — 글을 쓰면 단추가 지워진다(textContent 처럼)
        "const cls = new Set();",
        "const el = { _s: '', kids: [], get textContent() { return this._s; }, set textContent(v) { this._s = v; this.kids = []; },",
        "  append(b) { this.kids.push(b); }, classList: { toggle(n, on) { if (on) cls.add(n); else cls.delete(n); },",
        "  add: (n) => cls.add(n), remove: (n) => cls.delete(n) } };",
        "const $ = (q) => (q === '#toast' ? el : null);",
        "const document = { createElement: () => ({ className: '', textContent: '', onclick: null }) };",
        "const delays = []; const setTimeout = (fn, ms) => { delays.push(ms); return 1; }; const clearTimeout = () => {};",
        "let dirty = 0; const markDirty = () => dirty++, refresh = () => {};",
        "const S = {};",
        *(js_function(app, n) for n in ("toast", "pushUndo", "undo", "setClass")),
        "const reset = (id = 7) => { S.classes = ['person', 'car']; S.boxes = [{ cls: 1, conf: 0.4, origin: 'auto' }]; S.masks = [];",
        "  S.sel = 0; S.curClass = 0; S.undo = []; S.cur = { id }; delays.length = 0; };",
        "const press = () => { let blurred = 0; el.kids[0].onclick({ currentTarget: { blur: () => blurred++ } }); return blurred; };",
        "const look = () => ({ text: el.textContent, button: el.kids.map((b) => [b.textContent, b.className]), hidden: cls.has('hidden'),",
        "  cls: S.boxes[0].cls, undo: S.undo.length });",
        "const out = {};",
        # 바로 누른다 → 되돌린다
        "reset(); setClass(0); out.shown = { ...look(), delay: delays[0] };",
        "out.blurred = press(); out.undone = look();",
        # 그 뒤에 다른 편집(옮기기) → 되돌리지 않는다
        "reset(); setClass(0); const btn = el.kids[0]; pushUndo(); S.boxes[0].cx = 0.5;",
        "el.kids = [btn]; press(); out.later = look();",
        # Ctrl+Z 로 이미 되돌렸다 → 한 번 더 되돌리지 않는다(그 앞의 편집까지 날아가지 않게)
        "reset(); pushUndo(); S.boxes[0].w = 0.2; setClass(0); const b2 = el.kids[0]; undo();",
        "el.kids = [b2]; press(); out.twice = look();",
        # 다른 장 / 미라벨로 되돌리기 칸이 비었다
        "reset(); setClass(0); const b3 = el.kids[0]; S.cur = { id: 8 }; el.kids = [b3]; press(); out.otherImage = look();",
        "reset(); setClass(0); const b4 = el.kids[0]; S.undo = []; el.kids = [b4]; press(); out.emptied = look();",
        # 단추 없는 알림·오류 알림은 그대로
        "toast('그냥 알림'); out.plain = { button: el.kids.length, delay: delays[delays.length - 1] };",
        "toast('오류', true); out.err = { delay: delays[delays.length - 1], err: cls.has('err') };",
        "process.stdout.write(JSON.stringify(out));",
    ])
    return run_node(node, script, tmp_path_factory.mktemp("undo_toast"))


def test_the_class_change_toast_has_an_undo_button_and_stays_a_bit_longer(undo_toast):
    s = undo_toast["shown"]
    assert s["text"] == "고른 박스: car → person" and s["button"] == [["되돌리기 (Ctrl+Z)", "linkbtn toast-act"]]
    assert s["delay"] == 5000 and not s["hidden"]
    assert undo_toast["plain"] == {"button": 0, "delay": 2500} and undo_toast["err"] == {"delay": 6000, "err": True}


def test_pressing_undo_reverts_the_class_change_and_closes_the_toast(undo_toast):
    assert undo_toast["blurred"] == 1                       # Space 가 그 단추를 다시 누르지 않게
    u = undo_toast["undone"]
    assert u["cls"] == 1 and u["undo"] == 0 and u["hidden"]


def test_undo_from_the_toast_never_reverts_something_else(undo_toast):
    """그 뒤의 편집·이미 한 Ctrl+Z·다른 장·비워진 되돌리기 칸에서는 되돌리지 않고 알린다 — 누르면 엉뚱한 편집이 날아갔다."""
    later = undo_toast["later"]
    assert later["cls"] == 0 and later["undo"] == 2 and later["text"].startswith("이미 되돌렸거나")
    twice = undo_toast["twice"]
    assert twice["cls"] == 1 and twice["undo"] == 1 and twice["text"].startswith("이미 되돌렸거나")
    for case in ("otherImage", "emptied"):
        assert undo_toast[case]["cls"] == 0 and undo_toast[case]["text"].startswith("이미 되돌렸거나"), case
