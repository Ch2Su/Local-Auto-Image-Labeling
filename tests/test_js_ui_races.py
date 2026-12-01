"""화면의 순서 경쟁 (2026-11-29, Gemini 리뷰 — 프론트엔드 중간 항목). 함수는 app.js·capture.js 에서 글자로 떼어 그대로 돌린다.

- loadImageList: 필터를 빨리 바꿔 두 번 불렀을 때 늦게 온 앞 응답이 목록을 덮지 않는다(마지막 것만, S.listSeq).
- advanceFrom: 상태 바꾸기·태그가 끝나기 전에 사람이 다른 이미지로 갔으면 화면을 끌고 가지 않는다.
- capture.js: 다른 보기에 있는 동안은 폴링을 걸지 않고(capStartPoll), 비우기(capReset)는 도는 열기·뽑기 응답을 버린다(C.seq).
"""

from __future__ import annotations

import pytest

from helpers import WEB, run_node
from test_js_parity import find_node, js_function


@pytest.fixture(scope="module")
def got(tmp_path_factory) -> dict:
    node = find_node()
    if node is None:
        pytest.skip("node 가 없어 화면(JS) 쪽을 돌릴 수 없습니다")
    app = (WEB / "app.js").read_text(encoding="utf-8")
    cap = (WEB / "capture.js").read_text(encoding="utf-8")
    script = "\n".join([
        "const el = () => ({ value: '500', textContent: '' }); const els = {}; const $ = (q) => (els[q] = els[q] || el());",
        "let S = { chunks: [], images: [], listSeq: 0, total: 0, cur: { id: 5 } };",
        "const VIEW = 'list';",
        "const replies = [];                    // 차례로 돌려줄 첫 페이지(약속)",
        "const api = async () => await replies.shift();",
        "const listUrl = () => 'x', syncListControls = () => {}, listControls = () => ({}), renderImageList = () => {};",
        "const renderEmptyHint = () => {}, galleryLoad = async () => {};",
        "const fetchChunk = async () => {}, flatImages = () => S.chunks.flatMap((c) => (c.open ? c.images : []));",
        "const loaded = []; const loadImage = async (id) => loaded.push(id); const toast = () => {};",
        "const nextAfter = (id, before) => before[before.indexOf(id) + 1] ?? null;",
        js_function(app, "loadImageList"),
        js_function(app, "advanceFrom"),
        # capture.js
        "const C = { shown: false, poll: null, seq: 0, keepTimer: null, startTimer: null, cur: { sid: 's' }, frames: [1], cells: [] };",
        "let intervals = 0; const setInterval = () => ++intervals; const clearInterval = () => {};",
        "const capTick = () => {}, capClosePreview = () => {}; const localStorage = { removeItem() {} };",
        js_function(cap, "capStopPoll"),
        js_function(cap, "capStartPoll"),
        js_function(cap, "capReset"),
        "(async () => {",
        "  const out = {};",
        "  let slow; replies.push(new Promise((r) => { slow = r; }));",
        "  replies.push({ total: 1, images: [{ id: 'new' }] });",
        "  const first = loadImageList(); const second = loadImageList();",
        "  await second; slow({ total: 2, images: [{ id: 'old1' }, { id: 'old2' }] }); await first;",
        "  out.list = S.images.map((im) => im.id);",
        "  S.cur = { id: 9 }; await advanceFrom(5, [5, 6]); out.moved_after_leaving = [...loaded];",
        "  S.cur = { id: 5 }; await advanceFrom(5, [5, 6]); out.moved_when_still_there = [...loaded];",
        "  C.shown = false; capStartPoll(); out.poll_hidden = intervals;",
        "  C.shown = true; capStartPoll(); out.poll_shown = intervals;",
        "  const seq = C.seq; capReset(); out.reset_bumps_seq = C.seq > seq; out.cur_after_reset = C.cur;",
        "  console.log(JSON.stringify(out));",
        "})().catch((err) => { console.error((err && err.stack) || err); process.exit(1); });",
    ])
    return run_node(node, script, tmp_path_factory.mktemp("races"))


def test_a_late_reply_from_an_older_list_request_does_not_win(got):
    assert got["list"] == ["new"]


def test_advancing_leaves_the_screen_alone_when_the_person_moved_on(got):
    assert got["moved_after_leaving"] == [] and got["moved_when_still_there"] == [6]


def test_capture_polls_only_while_shown_and_reset_drops_pending_replies(got):
    assert got["poll_hidden"] == 0 and got["poll_shown"] == 1
    assert got["reset_bumps_seq"] is True and got["cur_after_reset"] is None


# ----------------------------------------------------------------- 휴지통을 누른 뒤 넘어가는 동안의 단추 (2026-12-01)

STATUS_CASES = {
    "trash_then_next": {"from": "pending", "to": "trashed", "advance": "next"},
    "trash_last_of_chunk": {"from": "pending", "to": "trashed", "advance": "stay"},
    "trash_next_fails": {"from": "pending", "to": "trashed", "advance": "fail"},
    "approve_then_next": {"from": "pending", "to": "approved", "advance": "next"},
    "back_to_pending_last": {"from": "trashed", "to": "pending", "advance": "stay"},
}


@pytest.fixture(scope="module")
def moving(tmp_path_factory) -> dict:
    """setStatus → setStatusNow 를 그대로, 단추는 진짜 renderStatusButtons 로(가짜 마디). 서버 응답 뒤 상태판(loadState)·목록을
    다시 받는 동안 단추가 무엇을 보이는지 적는다 — 휴지통을 누르면 다음 장이 뜰 때까지 그 자리에 '휴지통 비우기'(원본까지 영구
    삭제를 묻는 단추)가 보였다(2026-12-01 사용자). 넘어가는 장의 새 상태는 그 장에 머물 때만 단추에 그린다."""
    node = find_node()
    if node is None:
        pytest.skip("node 가 없어 화면(JS) 쪽을 돌릴 수 없습니다")
    app = (WEB / "app.js").read_text(encoding="utf-8")
    import json
    from test_js_parity import js_const_lines
    script = "\n".join([
        f"const CASES = {json.dumps(STATUS_CASES)};",
        "let S, sc, timeline, toasts;",
        "const mk = () => { const c = new Set(); return { innerHTML: '', title: '', cls: c,",
        "  classList: { toggle(n, on) { if (on) c.add(n); else c.delete(n); } } }; };",
        "const els = {}; const $ = (q) => (els[q] = els[q] || mk());",
        "const shown = () => ['#btn-trash', '#btn-purge', '#btn-approve', '#btn-to-pending']",
        "  .filter((q) => !$(q).cls.has('hidden')).map((q) => q.slice(5));",
        "const snap = (what) => timeline.push([what, S.cur && S.cur.id, S.cur && S.cur.status, shown()]);",
        "const navBusy = () => false, rectDrawing = () => false, selfOverlaps = () => [], saveBeforeLeaving = async () => true;",
        "const toast = (m) => toasts.push(String(m)), confirm = () => true, isConflict = () => false;",
        "const api = async (path, opts) => { snap('post'); return { ok: true, rev: 4 }; };",
        "const loadState = async () => snap('loadState');",
        "const loadImageList = async () => snap('list'), openChunkWith = async () => {}, keepCurrentRow = async (fn) => fn();",
        "const nextAfter = () => 6;",
        "const advanceFrom = async (id) => {",
        "  if (sc.advance === 'fail') throw new Error('받지 못함');",
        "  if (sc.advance === 'next') { S.cur = { id: 6, status: 'pending' }; renderStatusButtons(); }   // loadImage 가 그린다",
        "  snap('advanced');",
        "};",
        js_const_lines(app, "BACK_TO_PENDING"),
        *(js_function(app, n) for n in ("approveTarget", "approveText", "curRev", "renderStatusButtons", "setStatus",
                                        "setStatusNow")),
        "(async () => {",
        "  const out = {};",
        "  for (const [name, c] of Object.entries(CASES)) {",
        "    sc = c; timeline = []; toasts = [];",
        "    S = { cur: { id: 5, status: c.from }, imgId: 5, poly: null, boxes: [], images: [{ id: 5 }, { id: 6 }], statusBusy: false };",
        "    renderStatusButtons();          // 이미지를 열었을 때의 단추",
        "    snap('opened');",
        "    await setStatus(c.to);",
        "    snap('done');",
        "    out[name] = { timeline, toasts, busy: S.statusBusy };",
        "  }",
        "  console.log(JSON.stringify(out));",
        "})().catch((err) => { console.error((err && err.stack) || err); process.exit(1); });",
    ])
    return run_node(node, script, tmp_path_factory.mktemp("moving"))


def _while_moving(case: dict) -> list:
    return [row for row in case["timeline"] if row[0] in ("post", "loadState", "list")]


def test_trashing_never_shows_the_purge_button_while_moving_on(moving):
    case = moving["trash_then_next"]
    for what, cur, status, buttons in _while_moving(case):
        assert cur == 5 and "purge" not in buttons, (what, buttons)       # 넘어가는 동안 휴지통 비우기가 안 보인다
        assert "trash" in buttons, (what, buttons)                          # 누른 단추는 그 자리에 그대로
    states = {status for what, cur, status, buttons in _while_moving(case) if what != "post"}
    assert states == {"trashed"}                         # 상태는 바로 바뀐다 — 넘어가는 사이 Space 가 휴지통 장을 승인하지 않게
    assert case["timeline"][-1] == ["done", 6, "pending", ["trash", "approve"]]     # 다음 장의 단추


def test_staying_on_the_image_shows_its_new_buttons(moving):
    """묶음의 마지막이라 그 장에 머물면 휴지통 장의 단추(비우기·검수 대기로)로 — 전처럼(2026-11-05 — 승인이 남아 보였다)."""
    assert moving["trash_last_of_chunk"]["timeline"][-1] == ["done", 5, "trashed", ["purge", "to-pending"]]
    failed = moving["trash_next_fails"]                  # 다음 장을 못 받아도 머문 장의 단추는 새 상태로, 실패는 알린다
    assert failed["timeline"][-1] == ["done", 5, "trashed", ["purge", "to-pending"]] and failed["busy"] is False
    assert any("다음 이미지로 넘어가지 못했습니다" in t for t in failed["toasts"])
    back = moving["back_to_pending_last"]                # 휴지통에서 꺼내고 머물면 다시 휴지통·승인
    assert back["timeline"][-1] == ["done", 5, "pending", ["trash", "approve"]]


def test_approving_keeps_the_same_buttons_while_moving(moving):
    for what, cur, status, buttons in _while_moving(moving["approve_then_next"]):
        assert buttons == ["trash", "approve"], (what, buttons)
