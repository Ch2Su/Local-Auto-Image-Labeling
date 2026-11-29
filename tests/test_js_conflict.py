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

PARTS = ("saveBoxes", "curRev", "isConflict", "showConflictLabel", "showConflict", "resolveConflict", "flushSave",
         "saveBeforeLeaving", "markDirty")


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
        "const loadState = async () => {};",
        "const loadImage = async (id) => { if (failLoad) { failLoad = false; throw new Error('네트워크'); }",
        "  loaded.push(id); S.cur = { id, rev: server.rev }; S.boxes = server.boxes.slice();",
        "  S.dirty = false; S.conflict = null; };",
        "const tab = (cx) => ({ cur: { id: 7, rev: 3 }, boxes: [box(0.5), box(cx)], masks: [], masksTouched: false,",
        "  dirty: true, rev: 1, saving: null, conflict: null, histOpen: false });",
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
