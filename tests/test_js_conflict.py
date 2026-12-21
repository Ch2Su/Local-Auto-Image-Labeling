"""두 탭의 자동 저장 충돌 — 화면 쪽 (app.js saveBoxes·resolveConflict, 2026-11-29 GPT-6.2 Astra 리뷰 1번).

같은 이미지를 연 두 탭(A·B)이 같은 편집 버전에서 서로 다른 박스를 그린다. 서버(가짜 — store.set_boxes_rev 처럼 버전이 다르면
409)는 먼저 온 A 를 받고 B 를 막는다. 지키는 것: B 의 그린 것(S.boxes)과 수정 표시는 그대로 남고, 저장 칸이 '충돌' 이 되며,
풀 때까지 저절로 다시 보내지 않고 넘어가지도 않는다. 풀기는 둘 — 덮기(409 가 알려 준 버전으로 다시 보낸다)·다시 읽기(그린 것을
버리고 서버 것을 연다). 저장이 성공하면 응답의 버전이 다음 저장의 기준이 된다. 서버 쪽은 `tests/test_edit_version.py`.

고치기 전 화면은 버전을 보내지 않아 B 가 A 를 덮었다(이 가짜 서버도 버전이 없으면 받는다 — 서버의 '옛 화면은 덮는다' 와 같다).
`PARTS` 를 app.js 에서 글자로 떼어 그대로 돌린다(이름을 바꾸면 여기도).
"""

from __future__ import annotations

import json

import pytest

from helpers import WEB, run_node
from test_js_parity import find_node, js_function

PARTS = ("saveBoxes", "curRev", "isConflict", "isClassChange", "isFileChange", "usedClassNames", "classChangeText", "showConflictLabel",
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


# ── 서버의 답을 기다리는 사이에 또 고친 것 (2026-12-18 외부 리뷰 P2-02) ─────────────────────────────

@pytest.fixture(scope="module")
def waiting(tmp_path_factory) -> dict:
    """`reloadCurrentBoxes`(일괄 수정·영역 템플릿·미라벨 뒤 다시 읽기)와 `restoreEntry`(변경 내역의 되돌리기)의 답을 붙잡아 두고, 그 사이
    박스를 하나 그린 뒤 놓는다. 서버는 편집 버전이 다르면 409 를 주는 가짜다."""
    node = find_node()
    if node is None:
        pytest.skip("node 가 없어 화면(JS) 쪽을 돌릴 수 없습니다")
    app = (WEB / "app.js").read_text(encoding="utf-8")
    script = "\n".join([
        "const box = (cx) => ({ cls: 2, cx, cy: 0.5, w: 0.2, h: 0.2, conf: null, origin: 'human' });",
        "let server, held = [], hold = false;",
        "const copy = (x) => JSON.parse(JSON.stringify(x));",
        "const gate = () => (hold ? new Promise((go) => held.push(go)) : Promise.resolve());",
        "const refuse = () => { const e = new Error('충돌'); e.status = 409;",
        "  e.data = { detail: '충돌', conflict: true, rev: server.rev }; return e; };",
        "const api = async (path, opts) => {",
        "  if (opts && opts.method === 'PUT') {",
        "    if (opts.body.rev !== server.rev) throw refuse();",
        "    server.boxes = copy(opts.body.boxes); if (opts.body.masks) server.masks = copy(opts.body.masks); server.rev += 1;",
        "    return { n_boxes: server.boxes.length, n_history: 1, uncertainty: 0, rev: server.rev }; }",
        "  if (opts && opts.method === 'POST') {                  // 되돌리기 — 서버는 바로 되돌리고 답만 늦다",
        "    if (opts.body.rev !== server.rev) { await gate(); throw refuse(); }",
        "    server.boxes = [box(0.1)]; server.rev += 1;",
        "    const r = copy({ n_boxes: 1, n_before: 1, n_history: 2, uncertainty: 0, rev: server.rev, boxes: server.boxes, masks: server.masks,",
        "      status: server.revive });                    // 미라벨에 박스를 되살리면 서버가 검수 대기로 돌린다(2차 리뷰 P2-01)",
        "    await gate(); return r; }",
        "  const meta = copy({ ...server, uncertainty: 0.2, n_history: 2, mask_poly: true });",
        "  await gate(); return meta;",
        "};",
        "const els = {}, toasts = [], calls = [];",
        "const $ = (q) => (els[q] = els[q] || { textContent: '', className: '', title: '' });",
        "const setTimeout = () => 1, clearTimeout = () => {}, confirm = () => answers.shift(), toast = (m) => toasts.push(m);",
        "let answers = [];",
        "const showSaved = () => { $('#save-state').textContent = '저장됨'; $('#save-state').className = 'save-state saved'; };",
        "const setHistCount = () => {}, setRowBoxes = (id, n) => calls.push(['row', n]), loadHistory = () => {}, fmtTime = (t) => t;",
        "const loadState = async () => {}, draw = () => {}, renderBoxList = () => {}, refresh = () => {}, polyCancel = () => {};",
        "const maskFromWire = (m) => m, maskToBody = (m) => m, renderMaskTemplates = () => {}, renderImgMeta = () => {};",
        "const renderStatusButtons = () => calls.push(['buttons', S.cur.status]);",
        "const refreshCurMeta = async () => calls.push(['meta', S.cur.status]);     // 정보 줄을 다시 받아 그린다",
        "let loadFails = false;",
        "const loadImage = async (id) => { calls.push(['load', id]); if (loadFails) throw new Error('끊김');",
        "  S.cur = { id, rev: server.rev, status: server.status }; S.boxes = copy(server.boxes);",
        "  S.masks = copy(server.masks); S.dirty = false; S.conflict = null; S.masksTouched = false; };",
        "let S = null;",
        *(js_function(app, name) for name in (*PARTS, "pushUndo", "reloadCurrentBoxes", "restoreEntry")),
        "const open = () => ({ cur: { id: 7, rev: 3, status: 'pending' }, boxes: [box(0.5)], masks: [], masksTouched: false,",
        "  dirty: false, rev: 1, saving: null, conflict: null, histOpen: false, undo: [], images: [{ id: 7, status: 'pending' }],",
        "  classes: ['person', 'bicycle', 'car'] });",
        "const start = (change) => { held = []; hold = true; toasts.length = 0; calls.length = 0;",
        "  server = { rev: 3, status: 'pending', boxes: [box(0.5)], masks: [], ...change }; S = open(); };",
        "const drawOne = (cx) => { pushUndo(); S.boxes.push(box(cx)); markDirty(); };",
        "const until = async (ok) => { for (let i = 0; i < 200 && !ok(); i++) await new Promise((go) => setImmediate(go));",
        "  if (!ok()) throw new Error('기다리던 요청이 오지 않았다'); };",
        "const free = () => { hold = false; held.splice(0).forEach((go) => go()); };",
        "const view = () => ({ cxs: S.boxes.map((b) => b.cx), rev: S.cur.rev, status: S.cur.status, dirty: S.dirty, undo: S.undo.length,",
        "  conflict: S.conflict, label: $('#save-state').className, row: S.images[0].status, toasts: toasts.slice(), calls: calls.slice(),",
        "  server: server.boxes.map((b) => b.cx), server_rev: server.rev });",
        "const run = async (fn, during) => { const p = fn(); await until(() => held.length > 0); await during(); free(); await p; return view(); };",
        "const h = { id: 11, at: 'T', n_before: 1, masks_before: null };",
        "(async () => {",
        "  const out = {};",
        "  // 서버가 이 장을 바꾼 뒤(버전 4) 다시 읽는 사이에 그렸다",
        "  start({ rev: 4, status: 'unlabeled', boxes: [] });",
        "  out.reload = await run(reloadCurrentBoxes, async () => drawOne(0.8));",
        "  await saveBoxes(); out.reload_saved = view();",
        "  // 서버는 이 장을 바꾸지 않았다 — 그린 것은 그냥 저장된다",
        "  start({}); out.same = await run(reloadCurrentBoxes, async () => drawOne(0.8)); await saveBoxes(); out.same_saved = view();",
        "  // 고친 것이 없으면 서버 것을 받는다",
        "  start({ rev: 4, status: 'unlabeled', boxes: [] }); out.plain = await run(reloadCurrentBoxes, async () => {});",
        "  // 다시 읽기 둘의 답이 거꾸로 왔다 — 늦게 온 옛 답은 버린다",
        "  start({}); const first = reloadCurrentBoxes(); await until(() => held.length === 1); const late = held.shift();",
        "  server.rev = 5; server.boxes = [box(0.3)]; const second = reloadCurrentBoxes(); await until(() => held.length === 1);",
        "  free(); await second; late(); await first; out.crossed = view();",
        "  // 되돌리기를 기다리는 사이에 그렸다 — 화면의 것을 남기고 충돌로 묻는다",
        "  start({}); answers = [true]; out.restore = await run(() => restoreEntry(h), async () => drawOne(0.8));",
        "  answers = [true]; await resolveConflict(); out.restore_mine = view();",
        "  start({}); answers = [true]; await run(() => restoreEntry(h), async () => drawOne(0.8));",
        "  answers = [false, true]; await resolveConflict(); out.restore_theirs = view();",
        "  // 답보다 자동 저장이 먼저 갔다(409 — 이미 충돌을 알렸다)",
        "  start({}); answers = [true]; out.restore_saved = await run(() => restoreEntry(h), async () => { drawOne(0.8); await saveBoxes(); });",
        "  // 그 충돌을 답이 오기 전에 '화면의 것으로' 풀었다 — 늦은 답이 또 충돌로 만들지 않는다",
        "  start({}); answers = [true, true]; out.restore_solved = await run(() => restoreEntry(h),",
        "    async () => { drawOne(0.8); await saveBoxes(); await resolveConflict(); });",
        "  // 영역까지 되돌리는 줄이면 '화면의 것으로' 가 화면의 영역도 보낸다",
        "  for (const early of [false, true]) { start({ masks: [{ a: 1 }] }); S.masks = [{ a: 2 }]; answers = [true];",
        "    await run(() => restoreEntry({ ...h, masks_before: [] }), async () => { drawOne(0.8); if (early) await saveBoxes(); });",
        "    answers = [true]; await resolveConflict(); out[`restore_masks_${early}`] = server.masks; }",
        "  start({}); answers = [true]; out.restore_plain = await run(() => restoreEntry(h), async () => {});",
        "  // 미라벨 장을 되돌렸다 — 서버가 검수 대기로 돌렸다는 답을 화면의 상태·단추·목록 줄이 따른다(고친 것이 있어도)",
        "  for (const drew of [false, true]) { start({ status: 'unlabeled', revive: 'pending' }); S.cur.status = 'unlabeled';",
        "    S.images[0].status = 'unlabeled'; answers = [true];",
        "    out[`restore_revived_${drew}`] = await run(() => restoreEntry(h), async () => { if (drew) drawOne(0.8); }); }",
        "  // 서버가 되돌리기를 막았다(그사이 다른 탭이 바꿨다 — 409): 다시 읽고 알린다 · 다시 읽기가 실패하면 그렇다고 · 다른 장으로 갔으면",
        "  // 읽지 않는다(4차 리뷰 — 전에는 그 실패가 처리 안 된 거부였고 글은 늘 '다시 읽었으니')",
        "  start({ rev: 4 }); answers = [true]; out.restore_refused = await run(() => restoreEntry(h), async () => {});",
        "  start({ rev: 4 }); answers = [true]; loadFails = true;",
        "  out.restore_refused_unread = await run(() => restoreEntry(h), async () => {}); loadFails = false;",
        "  start({ rev: 4 }); answers = [true];",
        "  out.restore_refused_away = await run(() => restoreEntry(h), async () => { S.cur = { id: 8, rev: 1, status: 'pending' }; });",
        "  console.log(JSON.stringify(out));",
        "})().catch((err) => { console.error((err && err.stack) || err); process.exit(1); });",
    ])
    return run_node(node, script, tmp_path_factory.mktemp("waiting"))


def test_a_refused_restore_reads_the_image_again_and_says_so_only_when_it_did(waiting):
    """되돌리기를 서버가 막으면(409) 지금 이미지를 다시 읽고서야 '다시 읽었으니' 라고 쓴다 — 다시 읽기가 실패하면 '다시 읽지도
    못했습니다', 기다리는 사이 다른 이미지로 갔으면 읽지 않는다(4차 리뷰: 전에는 다시 읽기의 실패가 처리 안 된 거부로 새고, 글은 늘
    '다시 읽었으니' 였다 — setStatusNow·unlabelCurrent 는 묶음 18 에서 고쳤다)."""
    r = waiting["restore_refused"]
    assert ["load", 7] in r["calls"] and r["rev"] == 4 and "다시 읽었으니" in r["toasts"][-1], r
    u = waiting["restore_refused_unread"]
    assert ["load", 7] in u["calls"] and any("다시 읽지도 못했습니다(끊김)" in m for m in u["toasts"]), u
    assert not any("다시 읽었으니" in m for m in u["toasts"]), u
    a = waiting["restore_refused_away"]
    assert not [c for c in a["calls"] if c[0] == "load"] and "다시 열어" in a["toasts"][-1], a
    assert not any("다시 읽었으니" in m for m in a["toasts"]), a


def test_reloading_never_drops_what_was_drawn_while_waiting(waiting):
    """서버가 바꾼 장을 다시 읽는 사이에 그린 박스 — 전에는 답이 그 박스와 되돌리기 칸까지 지우고 '저장됨' 인 채로 두었다."""
    r = waiting["reload"]
    assert r["cxs"] == [0.5, 0.8] and r["dirty"] is True and r["undo"] == 1 and r["rev"] == 3
    assert r["status"] == r["row"] == "unlabeled" and ["buttons", "unlabeled"] in r["calls"]      # 상태는 맞춘다
    saved = waiting["reload_saved"]                     # 그 저장은 서버가 막는다 — 사람이 고른다
    assert saved["conflict"] == {"id": 7, "rev": 4} and saved["server"] == [] and saved["cxs"] == [0.5, 0.8]
    same = waiting["same_saved"]
    assert waiting["same"]["cxs"] == [0.5, 0.8] and same["server"] == [0.5, 0.8] and same["conflict"] is None
    assert same["dirty"] is False and same["rev"] == same["server_rev"] == 4


def test_reloading_without_edits_still_takes_the_server_copy(waiting):
    plain = waiting["plain"]
    assert plain["cxs"] == [] and plain["rev"] == 4 and plain["status"] == "unlabeled" and plain["dirty"] is False
    assert ["row", 0] in plain["calls"]
    crossed = waiting["crossed"]                        # 거꾸로 온 답 — 새 버전의 것이 남는다
    assert crossed["cxs"] == [0.3] and crossed["rev"] == 5


def test_restoring_keeps_what_was_drawn_while_waiting_and_asks(waiting):
    """'변경 내역' 의 되돌리기를 기다리는 사이에 그린 박스 — 전에는 되돌린 것으로 덮였다. 이제 화면에 남고 저장 충돌로 묻는다."""
    r = waiting["restore"]
    assert r["cxs"] == [0.5, 0.8] and r["dirty"] is True and r["server"] == [0.1]
    assert r["conflict"] == {"id": 7, "rev": 4} and r["label"] == "save-state conflict"
    assert any("그대로 두었습니다" in t for t in r["toasts"]) and not any("개로 되돌렸습니다" in t for t in r["toasts"])
    assert waiting["restore_mine"]["server"] == [0.5, 0.8] and waiting["restore_mine"]["conflict"] is None
    assert waiting["restore_theirs"]["cxs"] == [0.1] and waiting["restore_theirs"]["conflict"] is None
    early = waiting["restore_saved"]                    # 자동 저장이 먼저 409 를 받았다 — 한 번만 알린다
    assert early["cxs"] == [0.5, 0.8] and early["conflict"] == {"id": 7, "rev": 4} and len(early["toasts"]) == 1
    assert waiting["restore_masks_false"] == waiting["restore_masks_true"] == [{"a": 2}]
    solved = waiting["restore_solved"]
    assert solved["conflict"] is None and solved["dirty"] is False and solved["server"] == [0.5, 0.8] and solved["rev"] == 5


def test_restoring_without_edits_still_shows_the_restored_boxes(waiting):
    r = waiting["restore_plain"]
    assert r["cxs"] == [0.1] and r["rev"] == 4 and r["undo"] == 1 and r["conflict"] is None
    assert any("개로 되돌렸습니다" in t for t in r["toasts"])


@pytest.mark.parametrize("drew", [False, True])
def test_restoring_an_unlabeled_image_takes_the_pending_status_the_server_gave(waiting, drew):
    """2026-12-18 2차 리뷰 P2-01 — 서버는 미라벨 장에 박스를 되살리며 검수 대기로 돌리고 답에 상태를 싣는다. 화면이 옛 상태(미라벨)를 두면
    '미라벨로' 단추가 숨고 Space 가 그 장을 미라벨로 본다. 되돌리기를 기다리는 사이 고친 것이 있어도 상태는 맞춘다."""
    r = waiting[f"restore_revived_{str(drew).lower()}"]
    assert r["status"] == r["row"] == "pending" and ["buttons", "pending"] in r["calls"]
    # 정보 줄(#img-meta)의 상태 글도 새로 그린다 — 전에는 단추만 바뀌고 그 줄은 '미라벨' 로 남았다(Gemini 2차 리뷰)
    assert ["meta", "pending"] in r["calls"]
    assert ["meta", "pending"] not in waiting["restore_plain"]["calls"]          # 상태가 그대로면 다시 받지 않는다


# ------------------------------------------------- 저장을 기다리는 사이 번호의 이름이 바뀐 것 (2026-12-20 4차 전체 리뷰 P2-04)
# 이 탭은 1번 = bus 로 박스를 그렸고 0.6초 자동 저장을 기다린다. 그사이 다른 탭이 1번을 bicycle 로 바꾸고 이 탭이 상태를 다시 받았다
# (진짜 loadState 처럼 바꾼 뒤 dropGoneClasses(old)). 전에는 보내는 순간의 목록으로 이름을 달아 {1: bicycle} 을 실었고 서버 검사를 그대로
# 지나 bus 로 그린 박스가 bicycle 로 저장됐다. 이제 고칠 때 본 이름(bus)을 실어 409 classes_changed 로 막힌다. 이 탭이 스스로 더한
# 클래스(고칠 때 없던 번호)는 지금 목록의 이름이다.

HELD_PARTS = (*PARTS, "dropGoneClasses", "classGone")


@pytest.fixture(scope="module")
def held(tmp_path_factory) -> dict:
    node = find_node()
    if node is None:
        pytest.skip("node 가 없어 화면(JS) 쪽을 돌릴 수 없습니다")
    app = (WEB / "app.js").read_text(encoding="utf-8")
    script = "\n".join([
        "const box = (cls) => ({ cls, cx: 0.5, cy: 0.5, w: 0.2, h: 0.2, conf: null, origin: 'human' });",
        "const server = { rev: 3, names: ['person', 'bus', 'car'], boxes: [], bodies: [] };",
        "const api = async (path, opts) => {",
        "  server.bodies.push(JSON.parse(JSON.stringify(opts.body)));",
        "  const sent = opts.body.class_names || {};",
        "  const bad = Object.keys(sent).map(Number).filter((i) => server.names[i] !== sent[i]);",
        "  if (bad.length) { const e = new Error('클래스 목록이 바뀜'); e.status = 409;",
        "    e.data = { detail: e.message, classes_changed: { indexes: bad, was: Object.fromEntries(bad.map((i) => [i, sent[i]])),",
        "      now: Object.fromEntries(bad.map((i) => [i, server.names[i]])) }, classes: server.names }; throw e; }",
        "  server.boxes = opts.body.boxes; server.rev += 1;",
        "  return { ok: true, n_boxes: opts.body.boxes.length, n_history: 1, rev: server.rev, uncertainty: 0 };",
        "};",
        "const els = {};",
        "const $ = (q) => (els[q] = els[q] || { textContent: '', className: '', title: '' });",
        "const setTimeout = () => 1, clearTimeout = () => {};",
        "let answers = [];",
        "const toast = () => {}, confirm = () => answers.shift();",
        "const showSaved = () => {}, setHistCount = () => {}, loadHistory = () => {}, maskToBody = (m) => m, setRowBoxes = () => {};",
        "const draw = () => {}, renderBoxList = () => {}, loadImage = async () => {};",
        "// 진짜 loadState 처럼 — 서버의 목록으로 바꾼 바로 뒤 dropGoneClasses(old)",
        "const loadState = async () => { const old = S.classes; S.classes = server.names.slice(); dropGoneClasses(old); };",
        "let S = { cur: { id: 7, rev: 3 }, boxes: [], masks: [], masksTouched: false, dirty: false, dirtyClasses: null, rev: 0,",
        "  saving: null, conflict: null, histOpen: false, classes: ['person', 'bus', 'car'], filterClasses: new Set(), listAt: null,",
        "  curClass: 1 };",
        *(js_function(app, name) for name in HELD_PARTS),
        "const tick = () => new Promise((r) => setImmediate(r));",
        "(async () => {",
        "  const out = {};",
        "  S.boxes.push(box(1)); markDirty();                        // 1번(bus)으로 그렸다 — 저장을 기다린다",
        "  server.names = ['person', 'bicycle', 'car']; await loadState();   // 그새 다른 탭이 1번을 바꿨고 이 탭이 다시 받았다",
        "  out.held = S.dirtyClasses;",
        "  await saveBoxes(); await tick(); await tick();",
        "  out.sent = server.bodies[0].class_names;",
        "  out.refused = { saved: server.boxes.length, dirty: S.dirty, conflict: !!(S.conflict && S.conflict.classes) };",
        "  answers = [true]; await resolveConflict();                // 새 목록(bicycle)으로 보내기로 골랐다",
        "  out.resent = server.bodies.slice(-1)[0].class_names;",
        "  out.after = { saved: server.boxes.length, dirty: S.dirty, held: S.dirtyClasses };",
        "  // 이 탭이 스스로 클래스를 더하고(고칠 때는 없던 3번) 그 클래스로 그렸다 — 막히지 않는다",
        "  const n = server.bodies.length;",
        "  S.boxes.push(box(0)); markDirty();",
        "  server.names = ['person', 'bicycle', 'car', 'cone']; { const old = S.classes; S.classes = server.names.slice(); dropGoneClasses(old); }",
        "  S.boxes.push(box(3)); markDirty();",
        "  await saveBoxes();",
        "  out.added = { sent: server.bodies[n].class_names, saved: server.boxes.length, dirty: S.dirty, held: S.dirtyClasses };",
        "  console.log(JSON.stringify(out));",
        "})().catch((err) => { console.error((err && err.stack) || err); process.exit(1); });",
    ])
    return run_node(node, script, tmp_path_factory.mktemp("held"))


def test_a_save_waiting_through_a_class_rename_carries_the_old_name(held):
    assert held["held"] == ["person", "bus", "car"]                  # 고칠 때 본 목록을 붙잡았다
    assert held["sent"] == {"1": "bus"}                                # 전에는 {"1": "bicycle"} — 서버 검사를 지나 저장됐다
    assert held["refused"] == {"saved": 0, "dirty": True, "conflict": True}


def test_choosing_the_new_list_sends_its_names_and_lets_go(held):
    assert held["resent"] == {"1": "bicycle"}
    assert held["after"] == {"saved": 1, "dirty": False, "held": None}


def test_a_class_this_tab_added_while_editing_is_not_a_conflict(held):
    a = held["added"]
    assert a["sent"] == {"0": "person", "1": "bicycle", "3": "cone"} and a["saved"] == 3
    assert a["dirty"] is False and a["held"] is None


# ------------------------------------------------- 같은 이미지를 다시 받는 사이 세 번 연달아 저장한 것 (2026-12-20 4차 전체 리뷰 P3-02)
# loadImageNow 는 받는 사이 저장이 돌면(화면 버전이 바뀜) 한 번 더 받는다 — 세 번까지. 받을 때마다 또 고쳐 저장했으면 세 번째에 받은
# 것도 그 저장보다 옛것이다. 전에는 그것을 그대로 써서 마지막 수정이 화면에서 사라지고 버전도 옛 값으로 돌아갔다. 이제 지금 화면(방금
# 저장한 그대로)을 둔다. 화면 함수는 무엇이든 받는 대역(anything)이 받는다(nav_harness.js 와 같은 방식).


@pytest.fixture(scope="module")
def reload_race(tmp_path_factory) -> dict:
    node = find_node()
    if node is None:
        pytest.skip("node 가 없어 화면(JS) 쪽을 돌릴 수 없습니다")
    app = (WEB / "app.js").read_text(encoding="utf-8")
    code = "\n".join(js_function(app, name) for name in ("loadImage", "loadImageNow"))
    script = "\n".join([
        f"const CODE = {json.dumps(code)};",
        "const anything = new Proxy(function () {}, { get: (t, k) => (k === 'then' ? undefined",
        "  : k === Symbol.toPrimitive ? () => '' : anything), set: () => true, apply: () => anything, construct: () => anything });",
        "const box = (cx) => ({ cls: 2, cx, cy: 0.5, w: 0.2, h: 0.2, conf: null, origin: 'human' });",
        "const server = { rev: 3, boxes: [box(0.5)] };",
        "const S = { cur: { id: 7, rev: 3 }, boxes: [box(0.5)], masks: [], loadSeq: 0, loading: 0 };",
        "let saves = 0, fetches = 0;",
        "const world = {",
        "  S,",
        "  api: async () => { fetches++; return { id: 7, rev: server.rev, boxes: server.boxes.map((b) => ({ ...b })), masks: [],",
        "    status: 'pending', width: 100, height: 60, name: 'f.jpg', updated_at: 't', n_history: 0 }; },",
        "  saveBeforeLeaving: async () => {",
        "    saves++;",
        "    if (saves === 1) return true;                              // 열기 전 — 남은 수정이 없다",
        "    const cx = 0.5 + 0.05 * (saves - 1);                       // 받는 사이 또 고쳐 저장했다 — 서버·화면이 한 칸 나아간다",
        "    S.boxes = [box(cx)]; server.boxes = [box(cx)]; server.rev += 1; S.cur.rev = server.rev;",
        "    return true;",
        "  },",
        "};",
        "const env = new Proxy(world, { has: (t, k) => typeof k === 'string' && (k in t || !(k in globalThis)),",
        "  get: (t, k) => (typeof k !== 'string' ? undefined : k in t ? t[k] : anything) });",
        "const loadImage = new Function('env', 'with (env) {\\n' + CODE + '\\nreturn loadImage;\\n}')(env);",
        "(async () => {",
        "  await loadImage(7);",
        "  console.log(JSON.stringify({ rev: S.cur.rev, server: server.rev, cxs: S.boxes.map((b) => b.cx), fetches }));",
        "})().catch((err) => { console.error((err && err.stack) || err); process.exit(1); });",
    ])
    return run_node(node, script, tmp_path_factory.mktemp("reload_race"))


def test_three_saves_during_a_reload_keep_the_screen_that_was_saved(reload_race):
    r = reload_race
    assert r["fetches"] == 3 and r["server"] == 6
    assert r["rev"] == 6                                               # 전에는 5 — 세 번째에 받은 옛 버전
    assert r["cxs"] == [pytest.approx(0.65)]                           # 전에는 0.6 — 마지막 수정이 화면에서 사라졌다


# ------------------------------------------------- 그새 그림을 잘라 낸 장의 저장 (2026-12-20 4차 전체 리뷰 P1-03)
# 화면은 연 그림의 DB 원시 크기(S.cur.rawSize)를 저장에 싣는다. 서버(가짜 — put_boxes 처럼)는 지금 크기와 다르면 409 file_changed.
# 지키는 것: 그린 것·수정 표시가 남고, '충돌' 을 눌러도 덮기는 묻지 않고 다시 읽기만 묻는다(첫 질문에 '확인' 해도 덮지 않는다).


@pytest.fixture(scope="module")
def cropped(tmp_path_factory) -> dict:
    node = find_node()
    if node is None:
        pytest.skip("node 가 없어 화면(JS) 쪽을 돌릴 수 없습니다")
    app = (WEB / "app.js").read_text(encoding="utf-8")
    script = "\n".join([
        "const box = (cx) => ({ cls: 2, cx, cy: 0.5, w: 0.2, h: 0.2, conf: null, origin: 'human' });",
        "const server = { rev: 4, size: [40, 60], boxes: [box(0.5)], bodies: [] };",
        "const api = async (path, opts) => {",
        "  server.bodies.push(JSON.parse(JSON.stringify(opts.body)));",
        "  const s = opts.body.size;",
        "  if (s && (s[0] !== server.size[0] || s[1] !== server.size[1])) { const e = new Error('그림이 바뀜'); e.status = 409;",
        "    e.data = { detail: e.message, file_changed: true, rev: server.rev, size: server.size }; throw e; }",
        "  server.boxes = opts.body.boxes; server.rev += 1;",
        "  return { ok: true, n_boxes: opts.body.boxes.length, n_history: 1, rev: server.rev };",
        "};",
        "const els = {};",
        "const $ = (q) => (els[q] = els[q] || { textContent: '', className: '', title: '' });",
        "const toasts = [], asked = [], loaded = [];",
        "const setTimeout = () => 1, clearTimeout = () => {};",
        "let answers = [];",
        "const toast = (m) => toasts.push(m), confirm = (m) => { asked.push(m); return answers.shift(); };",
        "const showSaved = () => {}, setHistCount = () => {}, loadHistory = () => {}, maskToBody = (m) => m, setRowBoxes = () => {};",
        "const loadState = async () => {}, draw = () => {}, renderBoxList = () => {};",
        "const loadImage = async (id) => { loaded.push(id); S.cur = { id, rev: server.rev, rawSize: server.size.slice() };",
        "  S.boxes = server.boxes.slice(); S.dirty = false; S.conflict = null; };",
        "// 자르기 전 80×60 으로 연 화면 — Ctrl+Z 로 옛 좌표를 되살렸다(버전은 자른 뒤의 4 를 안다: 작업 뒤 동기화가 받았다)",
        "let S = { cur: { id: 7, rev: 4, rawSize: [80, 60] }, boxes: [box(0.8)], masks: [], masksTouched: false, dirty: true,",
        "  dirtyClasses: null, rev: 1, saving: null, conflict: null, histOpen: false, classes: ['person', 'bicycle', 'car'] };",
        *(js_function(app, name) for name in PARTS),
        "(async () => {",
        "  const out = {};",
        "  await saveBoxes();",
        "  out.sent_size = server.bodies[0].size;",
        "  out.refused = { saved: server.boxes.map((b) => b.cx), dirty: S.dirty, conflict: S.conflict,",
        "    title: $('#save-state').title, toast: toasts.slice(-1)[0] || '' };",
        "  answers = [true]; await resolveConflict();                // 첫 질문에 '확인' — 덮기가 아니라 다시 읽기 질문이다",
        "  out.first = { asked: asked.slice(), puts: server.bodies.length, saved: server.boxes.map((b) => b.cx), loaded: loaded.slice(),",
        "    conflict: !!S.conflict, dirty: S.dirty };",
        "  console.log(JSON.stringify(out));",
        "})().catch((err) => { console.error((err && err.stack) || err); process.exit(1); });",
    ])
    return run_node(node, script, tmp_path_factory.mktemp("cropped"))


def test_a_save_on_a_cropped_picture_is_refused_and_kept_on_screen(cropped):
    assert cropped["sent_size"] == [80, 60]
    r = cropped["refused"]
    assert r["saved"] == [0.5] and r["dirty"] is True and r["conflict"] == {"id": 7, "file": True, "rev": 4}
    assert "그림 파일이 그사이 바뀌" in r["title"] and "그림 파일이 그사이 바뀌" in r["toast"]


def test_a_cropped_picture_offers_only_a_reload(cropped):
    f = cropped["first"]
    assert len(f["asked"]) == 1 and "다시 읽을까요" in f["asked"][0] and "덮어씁니다" not in f["asked"][0]
    assert f["puts"] == 1 and f["saved"] == [0.5] and f["conflict"] is False and f["dirty"] is False   # 덮지 않았다 — 다시 읽었다
    assert f["loaded"] == [7]


# ------------------------------------------------- 다시 읽지 못한 뒤의 덮기 — 붙잡아 둔 옛 클래스 목록 (2026-12-21 Gemini 묶음 21 P2)
# 1번(bus)으로 그린 채 저장을 기다리는 사이 다른 탭이 1번을 bicycle 로 바꿨고(이 탭은 옛 목록을 S.dirtyClasses 에 붙잡았다), 또 다른
# 탭이 이 이미지를 먼저 저장해 이 탭의 저장은 편집 버전 충돌(409 conflict)이다. '다시 읽기' 를 골랐는데 받지 못해 충돌로 돌아왔다. 전에는
# 다시 읽기 전에 비운 S.dirtyClasses 를 되살리지 않아, 이어서 고른 '덮기' 가 그린 번호를 새 이름({1: bicycle})으로 실어 서버의 클래스
# 검사를 지나 bus 로 그린 박스가 bicycle 로 저장됐다. 이제 옛 이름({1: bus})을 실어 409 classes_changed 로 묻는다.


@pytest.fixture(scope="module")
def reload_failed_held(tmp_path_factory) -> dict:
    node = find_node()
    if node is None:
        pytest.skip("node 가 없어 화면(JS) 쪽을 돌릴 수 없습니다")
    app = (WEB / "app.js").read_text(encoding="utf-8")
    script = "\n".join([
        "const box = (cls) => ({ cls, cx: 0.5, cy: 0.5, w: 0.2, h: 0.2, conf: null, origin: 'human' });",
        "const server = { rev: 4, names: ['person', 'bus', 'car'], boxes: [], bodies: [] };",
        "const api = async (path, opts) => {",
        "  server.bodies.push(JSON.parse(JSON.stringify(opts.body)));",
        "  if (opts.body.rev !== undefined && opts.body.rev !== server.rev) {",
        "    const e = new Error('충돌'); e.status = 409; e.data = { detail: '충돌', conflict: true, rev: server.rev }; throw e; }",
        "  const sent = opts.body.class_names || {};",
        "  const bad = Object.keys(sent).map(Number).filter((i) => server.names[i] !== sent[i]);",
        "  if (bad.length) { const e = new Error('클래스 목록이 바뀜'); e.status = 409;",
        "    e.data = { detail: e.message, classes_changed: { indexes: bad, was: Object.fromEntries(bad.map((i) => [i, sent[i]])),",
        "      now: Object.fromEntries(bad.map((i) => [i, server.names[i]])) }, classes: server.names }; throw e; }",
        "  server.boxes = opts.body.boxes; server.rev += 1;",
        "  return { ok: true, n_boxes: opts.body.boxes.length, n_history: 1, rev: server.rev, uncertainty: 0 };",
        "};",
        "const els = {};",
        "const $ = (q) => (els[q] = els[q] || { textContent: '', className: '', title: '' });",
        "const setTimeout = () => 1, clearTimeout = () => {};",
        "let answers = [];",
        "const toast = () => {}, confirm = () => answers.shift();",
        "const showSaved = () => {}, setHistCount = () => {}, loadHistory = () => {}, maskToBody = (m) => m, setRowBoxes = () => {};",
        "const draw = () => {}, renderBoxList = () => {};",
        "const loadImage = async () => { throw new Error('네트워크'); };          // 다시 읽기가 늘 실패한다",
        "const loadState = async () => { const old = S.classes; S.classes = server.names.slice(); dropGoneClasses(old); };",
        "let S = { cur: { id: 7, rev: 3 }, boxes: [], masks: [], masksTouched: false, dirty: false, dirtyClasses: null, rev: 0,",
        "  saving: null, conflict: null, histOpen: false, classes: ['person', 'bus', 'car'], filterClasses: new Set(), listAt: null,",
        "  curClass: 1 };",
        *(js_function(app, name) for name in HELD_PARTS),
        "(async () => {",
        "  const out = {};",
        "  S.boxes.push(box(1)); markDirty();                                  // 1번(bus)으로 그렸다",
        "  server.names = ['person', 'bicycle', 'car']; await loadState();      // 그새 1번이 bicycle 로 바뀌었다",
        "  out.held = S.dirtyClasses;",
        "  await saveBoxes();                                                   // 편집 버전 충돌(서버는 4, 이 탭은 3)",
        "  out.refused = { conflict: S.conflict, dirty: S.dirty };",
        "  answers = [false, true]; await resolveConflict();                   // 덮지 않고 다시 읽기 — 받지 못했다",
        "  out.after_reload = { conflict: S.conflict, dirty: S.dirty, held: S.dirtyClasses };",
        "  answers = [true]; await resolveConflict();                          // 이번에는 덮는다",
        "  out.sent = server.bodies.slice(-1)[0].class_names;",
        "  out.saved = server.boxes.length;",
        "  out.end = { dirty: S.dirty, classes_conflict: !!(S.conflict && S.conflict.classes) };",
        "  console.log(JSON.stringify(out));",
        "})().catch((err) => { console.error((err && err.stack) || err); process.exit(1); });",
    ])
    return run_node(node, script, tmp_path_factory.mktemp("reload_failed_held"))


def test_a_failed_reload_keeps_the_class_names_the_drawing_was_made_with(reload_failed_held):
    r = reload_failed_held
    assert r["held"] == ["person", "bus", "car"]
    assert r["refused"] == {"conflict": {"id": 7, "rev": 4}, "dirty": True}
    assert r["after_reload"] == {"conflict": {"id": 7, "rev": 4}, "dirty": True, "held": ["person", "bus", "car"]}   # 전에는 held None


def test_overwriting_after_a_failed_reload_still_asks_about_the_renamed_class(reload_failed_held):
    r = reload_failed_held
    assert r["sent"] == {"1": "bus"}                                   # 전에는 {"1": "bicycle"} — 검사를 지나 bicycle 로 저장됐다
    assert r["saved"] == 0 and r["end"] == {"dirty": True, "classes_conflict": True}
