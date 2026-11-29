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
