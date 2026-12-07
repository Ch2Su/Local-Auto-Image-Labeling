"""두 탭의 자동 저장 충돌 — 화면 쪽 (app.js saveBoxes·resolveConflict, 2026-11-29 GPT-6.2 Astra 리뷰 1번).

같은 이미지를 연 두 탭(A·B)이 같은 편집 버전에서 서로 다른 박스를 그린다. 서버(가짜 — store.set_boxes_rev 처럼 버전이 다르면
409)는 먼저 온 A 를 받고 B 를 막는다. 지키는 것: B 의 그린 것(S.boxes)과 수정 표시는 그대로 남고, 저장 칸이 '충돌' 이 되며,
풀 때까지 저절로 다시 보내지 않고 넘어가지도 않는다. 풀기는 둘 — 덮기(409 가 알려 준 버전으로 다시 보낸다)·다시 읽기(그린 것을
버리고 서버 것을 연다). 저장이 성공하면 응답의 버전이 다음 저장의 기준이 된다. 서버 쪽은 `tests/test_edit_version.py`.

고치기 전 화면은 버전을 보내지 않아 B 가 A 를 덮었다(이 가짜 서버도 버전이 없으면 받는다 — 서버의 '옛 화면은 덮는다' 와 같다).
`PARTS` 를 app.js 에서 글자로 떼어 그대로 돌린다(이름을 바꾸면 여기도).
"""

from __future__ import annotations

import pytest

from helpers import WEB, run_node
from test_js_parity import find_node, js_function

PARTS = ("saveBoxes", "curRev", "isConflict", "isClassChange", "usedClassNames", "classChangeText", "showConflictLabel",
         "showConflict", "resolveConflict", "flushSave", "saveBeforeLeaving", "markDirty")


@pytest.fixture(scope="module")
def got(tmp_path_factory) -> dict:
    node = find_node()
    if node is None:
        pytest.skip("node 가 없어 화면(JS) 쪽을 돌릴 수 없습니다")
    app = (WEB / "app.js").read_text(encoding="utf-8")
    script = "\n".join([
        "const box = (cx) => ({ cls: 2, cx, cy: 0.5, w: 0.2, h: 0.2, conf: null, origin: 'human' });",
        "const server = { rev: 3, boxes: [box(0.5)], puts: [] };",
        "const api = async (path, opts) => {",
        "  server.puts.push(opts.body.rev);",
        "  if (opts.body.rev !== undefined && opts.body.rev !== server.rev) {",
        "    const e = new Error('충돌'); e.status = 409; e.data = { detail: '충돌', conflict: true, rev: server.rev }; throw e; }",
        "  server.boxes = opts.body.boxes; server.rev += 1;",
        "  return { ok: true, n_boxes: opts.body.boxes.length, n_history: 1, rev: server.rev };",
        "};",
        "const els = {};",
        "const $ = (q) => (els[q] = els[q] || { textContent: '', className: '', title: '' });",
        "const toasts = [], loaded = [], timers = [];",
        "const setTimeout = (fn, ms) => { timers.push(ms); return timers.length; }, clearTimeout = () => {};",
        "let failLoad = false;",
        "let answers = [];",
        "const toast = (m, bad) => toasts.push(m);",
        "const confirm = () => answers.shift();",
        "const showSaved = () => { $('#save-state').textContent = '저장됨'; $('#save-state').className = 'save-state saved'; };",
        "const setHistCount = () => {}, setRowBoxes = () => {}, loadHistory = () => {}, maskToBody = (m) => m;",
        "const loadState = async () => {}, draw = () => {}, renderBoxList = () => {};",
        "const loadImage = async (id) => { if (failLoad) { failLoad = false; throw new Error('네트워크'); }",
        "  loaded.push(id); S.cur = { id, rev: server.rev }; S.boxes = server.boxes.slice();",
        "  S.dirty = false; S.conflict = null; };",
        "const tab = (cx) => ({ cur: { id: 7, rev: 3 }, boxes: [box(0.5), box(cx)], masks: [], masksTouched: false,",
        "  dirty: true, rev: 1, saving: null, conflict: null, histOpen: false, classes: ['person', 'bicycle', 'car'] });",
        "let S = null;",
        *(js_function(app, name) for name in PARTS),
        "const view = () => ({ cxs: S.boxes.map((b) => b.cx), dirty: S.dirty, conflict: S.conflict, rev: S.cur.rev,",
        "  state: $('#save-state').className, label: $('#save-state').textContent });",
        "(async () => {",
        "  const out = {};",
        "  const A = tab(0.2), B = tab(0.8);",
        "  S = A; await saveBoxes(); out.a = view();",
        "  S = B; await saveBoxes(); out.b = view(); out.server_after_b = server.boxes.map((b) => b.cx);",
        "  out.toast_b = toasts.slice(-1)[0] || '';",
        "  const puts = server.puts.length;",
        "  B.rev += 1; await saveBoxes(); out.resent_while_conflict = server.puts.length - puts;",
        "  B.boxes.push(box(0.6)); markDirty(); out.dirty_in_conflict = { ...view(), timers: timers.length };",
        "  B.boxes.pop();",
        "  failLoad = true; answers = [false, true]; await resolveConflict(); out.reload_failed = view();",
        "  out.leave = await saveBeforeLeaving(); out.toast_leave = toasts.slice(-1)[0] || '';",
        "  answers = [false, false]; await resolveConflict(); out.kept = { ...view(), puts: server.puts.length - puts };",
        "  answers = [true]; await resolveConflict(); out.overwrote = view(); out.server_after_overwrite = server.boxes.map((b) => b.cx);",
        "  out.sent_rev = server.puts.slice(-1)[0];",
        "  // 같은 일을 다시 — 이번에는 서버 것을 다시 읽는다",
        "  const C = tab(0.9); C.cur.rev = server.rev - 1; S = C; await saveBoxes();",
        "  answers = [false, true]; await resolveConflict(); out.reloaded = { ...view(), loaded };",
        "  console.log(JSON.stringify(out));",
        "})().catch((err) => { console.error((err && err.stack) || err); process.exit(1); });",
    ])
    return run_node(node, script, tmp_path_factory.mktemp("conflict"))


def test_first_tab_saves_and_takes_the_new_version(got):
    assert got["a"]["dirty"] is False and got["a"]["rev"] == 4 and got["a"]["conflict"] is None


def test_second_tab_is_refused_and_keeps_its_drawing(got):
    b = got["b"]
    assert got["server_after_b"] == [0.5, 0.2]                  # 먼저 저장한 A 의 박스 그대로
    assert b["cxs"] == [0.5, 0.8] and b["dirty"] is True        # B 가 그린 것·수정 표시는 남는다
    assert b["conflict"] == {"id": 7, "rev": 4} and b["state"] == "save-state conflict" and "충돌" in b["label"]
    assert "화면에 남아" in got["toast_b"]


def test_no_automatic_resend_and_no_leaving_while_in_conflict(got):
    assert got["resent_while_conflict"] == 0
    assert got["leave"] is False and "충돌" in got["toast_leave"]


def test_declining_both_choices_keeps_everything_as_is(got):
    kept = got["kept"]
    assert kept["puts"] == 0 and kept["cxs"] == [0.5, 0.8] and kept["dirty"] is True and kept["conflict"] is not None


def test_overwrite_resends_with_the_version_the_409_reported(got):
    assert got["sent_rev"] == 4 and got["server_after_overwrite"] == [0.5, 0.8]
    ov = got["overwrote"]
    assert ov["dirty"] is False and ov["conflict"] is None and ov["rev"] == 5


def test_reload_drops_the_drawing_and_opens_the_server_copy(got):
    r = got["reloaded"]
    assert r["loaded"] == [7] and r["dirty"] is False and r["conflict"] is None and r["cxs"] == [0.5, 0.8]


def test_drawing_again_while_in_conflict_keeps_the_conflict_label(got):
    """충돌 뒤 또 그리면 (2026-11-29, Gemini 리뷰 #8a) — 전에는 markDirty 가 '수정됨' 으로 덮어 충돌 표시가 사라진 채 저장도 안 됐다."""
    d = got["dirty_in_conflict"]
    assert d["state"] == "save-state conflict" and "충돌" in d["label"] and d["timers"] == 0 and d["dirty"] is True


def test_a_failed_reload_returns_to_the_conflict(got):
    """'다시 읽기' 가 네트워크 오류로 실패하면 충돌 상태로 돌아가 다시 고를 수 있다(전에는 표시만 남고 누름이 먹지 않았다)."""
    r = got["reload_failed"]
    assert r["conflict"] == {"id": 7, "rev": 4} and r["dirty"] is True and r["cxs"] == [0.5, 0.8]


# ------------------------------------------------- 클래스 번호를 다시 쓴 사이의 저장 (2026-12-07 리뷰)
# 다른 탭이 맨 끝 클래스 'cone'(2번)을 지우고 같은 번호로 'barrier' 를 더했다. 이 탭은 옛 목록으로 cone 박스를 그렸다. 저장에 실은
# {번호: 이름} 이 지금과 다르니 서버(가짜 — put_boxes 처럼)가 409 classes_changed 로 막는다. 지키는 것: 그린 것·수정 표시가 남고, 클래스
# 목록을 다시 받아 다시 그리며, 풀 때까지 저절로 보내지 않고, 풀기의 '확인' 은 지금(새) 목록의 이름으로 보낸다(편집 버전은 그대로).


@pytest.fixture(scope="module")
def reused(tmp_path_factory) -> dict:
    node = find_node()
    if node is None:
        pytest.skip("node 가 없어 화면(JS) 쪽을 돌릴 수 없습니다")
    app = (WEB / "app.js").read_text(encoding="utf-8")
    script = "\n".join([
        "const box = (cls) => ({ cls, cx: 0.5, cy: 0.5, w: 0.2, h: 0.2, conf: null, origin: 'human' });",
        "const server = { rev: 3, names: ['person', 'bicycle', 'barrier'], boxes: [], bodies: [] };",
        "const api = async (path, opts) => {",
        "  server.bodies.push(JSON.parse(JSON.stringify(opts.body)));",
        "  const sent = opts.body.class_names || {};",
        "  const bad = Object.keys(sent).map(Number).filter((i) => server.names[i] !== sent[i]);",
        "  if (bad.length) { const e = new Error('클래스 목록이 바뀜'); e.status = 409;",
        "    e.data = { detail: e.message, classes_changed: { indexes: bad, was: Object.fromEntries(bad.map((i) => [i, sent[i]])),",
        "      now: Object.fromEntries(bad.map((i) => [i, server.names[i]])) }, classes: server.names }; throw e; }",
        "  if (opts.body.rev !== undefined && opts.body.rev !== server.rev) {",
        "    const e = new Error('충돌'); e.status = 409; e.data = { detail: '충돌', conflict: true, rev: server.rev }; throw e; }",
        "  server.boxes = opts.body.boxes; server.rev += 1;",
        "  return { ok: true, n_boxes: opts.body.boxes.length, n_history: 1, rev: server.rev, uncertainty: 0.25 };",
        "};",
        "const els = {};",
        "const $ = (q) => (els[q] = els[q] || { textContent: '', className: '', title: '' });",
        "const toasts = [], asked = [], timers = [], drawn = [];",
        "const setTimeout = (fn, ms) => { timers.push(ms); return timers.length; }, clearTimeout = () => {};",
        "let answers = [];",
        "const toast = (m) => toasts.push(m);",
        "const confirm = (m) => { asked.push(m); return answers.shift(); };",
        "const showSaved = () => { $('#save-state').className = 'save-state saved'; };",
        "const rows = [];",
        "const setHistCount = () => {}, loadHistory = () => {}, maskToBody = (m) => m;",
        "const setRowBoxes = (id, n, u) => rows.push([id, n, u]);",
        "let stateCalls = 0;",
        "const loadState = async () => { stateCalls += 1; S.classes = server.names.slice(); };",
        "const draw = () => drawn.push('draw'), renderBoxList = () => drawn.push('list');",
        "const loadImage = async () => {};",
        "let S = { cur: { id: 7, rev: 3 }, boxes: [box(0), box(2)], masks: [], masksTouched: false, dirty: true, rev: 1,",
        "  saving: null, conflict: null, histOpen: false, classes: ['person', 'bicycle', 'cone'] };",
        *(js_function(app, name) for name in PARTS),
        "const tick = () => new Promise((r) => setImmediate(r));",
        "(async () => {",
        "  const out = {};",
        "  await saveBoxes(); await tick(); await tick();",
        "  out.sent_names = server.bodies[0].class_names;",
        "  out.after = { cls: S.boxes.map((b) => b.cls), dirty: S.dirty, conflict: S.conflict, classes: S.classes,",
        "    state: $('#save-state').className, title: $('#save-state').title, stateCalls, drawn: drawn.slice() };",
        "  out.toast = toasts.slice(-1)[0] || '';",
        "  out.server_boxes = server.boxes.length;",
        "  const n = server.bodies.length;",
        "  S.rev += 1; await saveBoxes(); out.resent = server.bodies.length - n;",
        "  S.boxes.push(box(1)); markDirty(); out.timers = timers.length;",
        "  answers = [true]; await resolveConflict();",
        "  out.asked = asked.slice(-1)[0] || '';",
        "  const last = server.bodies.slice(-1)[0];",
        "  out.resolved = { names: last.class_names, rev: last.rev, dirty: S.dirty, conflict: S.conflict, saved: server.boxes.length,",
        "    row: rows.slice(-1)[0] };",
        "  console.log(JSON.stringify(out));",
        "})().catch((err) => { console.error((err && err.stack) || err); process.exit(1); });",
    ])
    return run_node(node, script, tmp_path_factory.mktemp("reused"))


def test_save_carries_the_names_the_tab_picked_from(reused):
    assert reused["sent_names"] == {"0": "person", "2": "cone"}            # 박스가 쓰는 번호만


def test_a_reused_class_number_is_refused_and_the_drawing_kept(reused):
    a = reused["after"]
    assert reused["server_boxes"] == 0                                      # 서버는 아무것도 쓰지 않았다
    assert a["cls"] == [0, 2] and a["dirty"] is True and a["state"] == "save-state conflict"
    assert a["conflict"]["id"] == 7 and a["conflict"]["classes"]["indexes"] == [2] and "rev" not in a["conflict"]
    # 번호는 클래스 칸(`.idx` = i + 1)과 같은 1부터 — 번호 2(0부터)는 칸에 '3' 으로 보인다(2026-12-07 브라우저 검증: 전에는 '2번')
    assert "3번 cone → barrier" in reused["toast"] and "3번 cone → barrier" in a["title"]
    assert "2번 cone" not in reused["toast"] + a["title"]
    # 클래스 목록을 다시 받아 그 번호가 이제 무엇인지 다시 그렸다
    assert a["stateCalls"] == 1 and a["classes"] == ["person", "bicycle", "barrier"] and a["drawn"] == ["draw", "list"]


def test_no_resend_until_the_person_chooses(reused):
    assert reused["resent"] == 0 and reused["timers"] == 0


def test_choosing_to_save_sends_the_new_names_with_the_same_version(reused):
    assert "3번 cone → barrier" in reused["asked"] and "새 이름" in reused["asked"]
    r = reused["resolved"]
    assert r["names"] == {"0": "person", "1": "bicycle", "2": "barrier"} and r["rev"] == 3
    assert r["dirty"] is False and r["conflict"] is None and r["saved"] == 3
    assert r["row"] == [7, 3, 0.25]                                         # 목록 줄의 우선순위도 서버가 매긴 값으로
