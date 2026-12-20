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
        *(js_function(app, n) for n in ("approveTarget", "approveText", "curRev", "renderStatusButtons", "renderFootDisabled",
                                        "setStatus", "setStatusNow")),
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


# ----------------------------------------------------------------- 기다리는 사이 바뀐 것 (2026-12-09 Gemini 묶음 15 P2-14)

@pytest.fixture(scope="module")
def waits(tmp_path_factory) -> dict:
    """답을 기다리는(await) 사이 화면이 바뀌었을 때 — 함수는 app.js·gallery.js·capture.js 에서 글자로 떼어 그대로 돌린다.
    - 이미지 보기의 여러 장 바꾸기(가릴 영역 템플릿·미라벨로)는 첫 await 앞에서 G.busy 를 쥔다 — 기다리는 사이 또 누른 것이 확인창을
      거쳐 한 번 더 보냈다.
    - 목록 받기(loadImageList)는 밀린 호출의 실패도 버린다(첫 페이지·묶음 받기 둘 다) — 그 오류가 부른 쪽으로 가 '못 받았다' 를 띄웠다.
    - 영상 캡처: 목록을 받는 사이 다른 보기로 가면 영상을 열거나 비우지 않고(captureShow), 멈추기의 답은 그 영상을 아직 볼 때만
      쓴다(capStop). 카메라 등록·지우기 뒤에는 라벨링 쪽 목록(loadState — S.camReg)도 다시 받는다.
    - 이미지 보기·영상 캡처의 Space·Enter 는 Tab 으로 온 단추면 그 단추에 맡긴다(keyForControl)."""
    node = find_node()
    if node is None:
        pytest.skip("node 가 없어 화면(JS) 쪽을 돌릴 수 없습니다")
    app = (WEB / "app.js").read_text(encoding="utf-8")
    gal = (WEB / "gallery.js").read_text(encoding="utf-8")
    cap = (WEB / "capture.js").read_text(encoding="utf-8")
    script = "\n".join([
        "const el = () => ({ value: '', textContent: '', disabled: false, focus() {},",
        "  classList: { add() {}, remove() {}, toggle() {} } });",
        "const els = {}; const $ = (q) => (els[q] = els[q] || el());",
        "$('#chunk-size').value = '500'; $('#gs-mtpl-sel').value = '3';",
        "let S = { chunks: [], images: [], listSeq: 0, total: 0, cur: null, focusByPointer: false, curTag: null };",
        "let G = { busy: false, sel: new Set([1]), items: [{ id: 1, status: 'pending', n_boxes: 2 }], pos: new Map([[1, 0]]) };",
        "const C = { shown: false, cur: null, sessions: [], cameras: [], camMode: 'new', pv: -1, focus: 0, frames: [{ k: false }] };",
        "const VIEW = 'list', MASK_MAX = 500, CAP_CUR_KEY = 'k';",
        "let calls = [], toasts = [];",
        "const log = (...a) => calls.push(a);",
        "const toast = (m) => toasts.push(String(m));",
        "const confirm = () => { log('confirm'); return true; };",
        "const listReplies = []; let handler = async () => ({});",
        "const api = async (path, opts) => { if (path === 'list') return await listReplies.shift(); log('api', path); return handler(path, opts); };",
        # loadImageList 의 둘레
        "const listUrl = () => 'list', syncListControls = () => {}, listControls = () => ({}), renderImageList = () => {};",
        "const renderEmptyHint = () => {}, galleryLoad = async () => {};",
        "let chunkGate = null; const fetchChunk = async () => { if (chunkGate) await chunkGate; };",
        "const flatImages = () => S.chunks.flatMap((c) => (c.open ? c.images : []));",
        # 이미지 보기의 둘레
        "let freshGate = null, saveGate = null;",
        "let freshSha;",
        "const freshMaskTemplate = async () => { log('fresh'); await freshGate;",
        "  return { id: 3, name: 't', rects: [1], ...(freshSha ? { sha: freshSha } : {}) }; };",
        "const saveBeforeLeaving = async () => { log('save'); if (saveGate) await saveGate; return true; };",
        "const selIds = () => [...G.sel], loadMaskTemplates = () => log('loadTpl'), reloadCurrentBoxes = async () => {};",
        "const applyToRows = () => {}, renderStatusButtons = () => {}, curRev = () => undefined, isConflict = () => false;",
        "const loadState = async () => log('loadState');",
        "const setSel = () => log('setSel'), moveFocus = () => {}, gridCols = () => 4, toggleFocusSel = () => log('toggleFocusSel');",
        "const openSelInLabel = () => log('openSelInLabel'), bulkDomain = () => {}, bulkTag = () => {};",
        # 영상 캡처의 둘레
        "let listGate = null; const capLoadList = async () => { await listGate; C.sessions = [{ sid: 's1' }]; };",
        "const capOpen = async (sid) => log('capOpen', sid), capReset = () => log('capReset'), capRenderAll = () => {};",
        "const localStorage = { getItem: () => null, setItem() {}, removeItem() {} };",
        "const capRenderExtract = () => {}, capRenderCameras = () => {}, capRenderCommit = () => {}, capCamFormClose = () => {};",
        "const capCamEditSave = async () => {}, camKeyProblem = () => null, camNewSeries = () => null;",
        "const capCamDelKeys = () => ['zz-1'], capCamDelRender = () => {}, capCamDelClose = () => {}, capCamDelCount = () => {};",
        "const capMoveFocus = () => {}, capGridCols = () => 4, capClosePreview = () => {};",
        "const capSetKeep = () => log('capSetKeep'), capPreview = (i) => log('capPreview', i);",
        js_function(app, "loadImageList"),
        js_function(app, "keyForControl"),
        *(js_function(gal, n) for n in ("gTakeRevs", "gSaveFirst", "gPendingIds", "bulkMaskTemplate", "bulkUnlabel", "galleryKey")),
        *(js_function(cap, n) for n in ("captureShow", "capStop", "capCamSave", "capCamDelSave", "captureKey")),
        "const gate = () => { let open; const p = new Promise((r, j) => { open = { ok: r, fail: j }; }); return [p, open]; };",
        "const tick = () => new Promise((r) => setTimeout(r, 0));",
        "const key = (k, onButton) => ({ key: k, repeat: false, ctrlKey: false, metaKey: false, altKey: false, shiftKey: false,",
        "  prevented: false, preventDefault() { this.prevented = true; },",
        "  target: { closest: () => (onButton ? {} : null) } });",
        "async function settle(p) { try { await p; return 'ok'; } catch (err) { return `threw: ${err.message}`; } }",
        "(async () => {",
        "  const out = {};",
        # 목록 받기 — 밀린 첫 페이지가 늦게 실패한다
        "  let [old, oldCtl] = gate(); listReplies.push(old, { total: 1, images: [{ id: 'new' }] });",
        "  const a = loadImageList(), b = loadImageList();",
        "  await b; oldCtl.fail(new Error('boom'));",
        "  out.stale_first = { a: await settle(a), list: S.images.map((im) => im.id) };",
        # 밀린 호출의 묶음 받기가 늦게 실패한다(첫 페이지는 받았다)
        "  let chunkCtl; [chunkGate, chunkCtl] = gate();",
        "  listReplies.push({ total: 1000, images: [{ id: 'c0' }] });",
        "  const c = loadImageList(new Set([0, 500])); await tick();          // 첫 페이지를 받고 둘째 묶음을 기다린다",
        "  chunkGate = null; listReplies.push({ total: 1, images: [{ id: 'newer' }] });",
        "  await loadImageList(new Set([0])); chunkCtl.fail(new Error('chunk'));",
        "  out.stale_chunk = { c: await settle(c), list: S.images.map((im) => im.id) };",
        # 지금 요청의 실패는 그대로 올라간다
        "  listReplies.push(Promise.reject(new Error('down')));",
        "  out.live_fail = await settle(loadImageList());",
        # 이미지 보기 — 가릴 영역 템플릿을 받는 사이 또 눌렀다
        "  calls = []; handler = async () => ({ changed: 1 }); let freshCtl; [freshGate, freshCtl] = gate();",
        "  const m1 = bulkMaskTemplate('add'), m2 = bulkMaskTemplate('add'); await tick(); freshCtl.ok(); await m1; await m2;",
        "  out.mask = { calls, busy: G.busy };",
        # 확인창에 보인 템플릿의 지문을 싣는다 — 그새 덮어써져 409 면 목록을 새로 받는다(4차 전체 리뷰 P2-06)
        "  calls = []; freshGate = null; freshSha = 'abc'; let sentTpl = null;",
        "  handler = async (p, o) => { sentTpl = o.body; const e = new Error('바뀜'); e.status = 409; e.data = { template_changed: true }; throw e; };",
        "  await bulkMaskTemplate('add');",
        "  out.mask_changed = { sent: sentTpl, calls: calls.map((c) => c[0]), toast: toasts.slice(-1)[0], busy: G.busy };",
        "  freshSha = undefined;",
        # 미라벨로 — 저장을 기다리는 사이 또 눌렀다
        "  calls = []; handler = async (p, o) => ({ done: o.body.ids, skipped: {}, boxes: 2, batch: 'b' });",
        "  let saveCtl; [saveGate, saveCtl] = gate();",
        "  const u1 = bulkUnlabel(), u2 = bulkUnlabel(); await tick(); saveCtl.ok(); await u1; await u2; saveGate = null;",
        "  out.unlabel = { calls, busy: G.busy };",
        # 영상 캡처 — 목록을 받는 사이 다른 보기로 갔다 / 그대로 있다
        "  calls = []; let listCtl; [listGate, listCtl] = gate(); C.cur = { sid: 's1' };",
        "  const s1 = captureShow(); C.shown = false; listCtl.ok(); await s1;",
        "  out.show_hidden = [...calls];",
        "  calls = []; listGate = null; await captureShow(); out.show_kept = [...calls];",
        # 멈추기의 답이 오기 전에 다른 영상을 열었다 / 비웠다
        "  toasts = []; let stopCtl; handler = async () => { await stopCtl.p; return { state: 'stopped' }; };",
        "  const mkStop = () => { const [p, ctl] = gate(); stopCtl = { p, ...ctl }; };",
        "  mkStop(); C.cur = { sid: 'a', state: 'running' }; const t1 = capStop(); await tick();",
        "  C.cur = { sid: 'b', state: 'running' }; stopCtl.ok(); await t1;",
        "  out.stop_other = { cur: C.cur, toasts: [...toasts] };",
        "  mkStop(); C.cur = { sid: 'a', state: 'running' }; const t2 = capStop(); await tick();",
        "  C.cur = null; stopCtl.ok(); await t2;",
        "  out.stop_cleared = { toasts: [...toasts] };",
        "  mkStop(); C.cur = { sid: 'a', state: 'running' }; const t3 = capStop(); await tick(); stopCtl.ok(); await t3;",
        "  out.stop_same = C.cur;",
        # 카메라 등록·지우기 뒤 라벨링 쪽 목록
        "  calls = []; C.cur = null; $('#cc-key').value = 'zz-1'; $('#cc-place').value = '어딘가';",
        "  handler = async () => ({ cameras: [{ key: 'zz-1' }], key: 'zz-1' });",
        "  await capCamSave(); out.cam_add = calls.map((c) => c[0]);",
        "  calls = []; handler = async () => ({ cameras: [], removed: ['zz-1'] });",
        "  await capCamDelSave(); out.cam_del = calls.map((c) => c[0]);",
        # Space·Enter — Tab 으로 온 단추 위 / 그냥
        "  out.keys = {};",
        "  for (const [name, fn] of [['gallery', galleryKey], ['capture', captureKey]]) {",
        "    for (const k of [' ', 'Enter']) for (const onButton of [true, false]) {",
        "      calls = []; const e = key(k, onButton); fn(e);",
        "      out.keys[`${name}|${k}|${onButton}`] = { calls: calls.map((c) => c[0]), prevented: e.prevented };",
        "    }",
        "  }",
        "  console.log(JSON.stringify(out));",
        "})().catch((err) => { console.error((err && err.stack) || err); process.exit(1); });",
    ])
    return run_node(node, script, tmp_path_factory.mktemp("waits"))


def test_a_stale_list_request_that_fails_late_is_dropped(waits):
    assert waits["stale_first"] == {"a": "ok", "list": ["new"]}            # 앞 요청의 늦은 실패는 버린다 — 새 목록 그대로
    assert waits["stale_chunk"] == {"c": "ok", "list": ["newer"]}          # 밀린 호출의 묶음 받기 실패도
    assert waits["live_fail"] == "threw: down"                              # 지금 요청의 실패는 부른 쪽이 안다


def test_a_template_apply_carries_what_the_confirm_showed(waits):
    """확인창에 보인 템플릿 내용의 지문(sha)을 싣는다 — 창을 연 사이 다른 탭이 덮어쓰면 서버가 409(template_changed)로 막고, 화면은
    템플릿 목록을 다시 받는다(2026-12-20 4차 전체 리뷰 P2-06). 전에는 id 만 실어 확인하지 않은 영역이 들어갔다."""
    m = waits["mask_changed"]
    assert m["sent"] == {"ids": [1], "template_id": 3, "mode": "add", "template_sha": "abc"}
    assert m["calls"] == ["fresh", "confirm", "save", "api", "loadTpl"] and m["busy"] is False
    assert "적용하지 못했습니다" in m["toast"]


def test_gallery_bulk_actions_take_busy_before_their_first_wait(waits):
    mask = [c[0] for c in waits["mask"]["calls"]]
    assert mask == ["fresh", "confirm", "save", "api"] and waits["mask"]["busy"] is False
    unlabel = [c[0] for c in waits["unlabel"]["calls"]]
    assert unlabel == ["confirm", "save", "api", "loadState"] and waits["unlabel"]["busy"] is False


def test_capture_does_not_open_or_clear_a_video_after_leaving_the_view(waits):
    assert waits["show_hidden"] == []
    assert waits["show_kept"] == [["capOpen", "s1"]]


def test_a_stop_reply_only_touches_the_video_it_stopped(waits):
    assert waits["stop_other"] == {"cur": {"sid": "b", "state": "running"}, "toasts": []}
    assert waits["stop_cleared"] == {"toasts": []}                          # 비운 뒤의 답 — TypeError 알림이 없다
    assert waits["stop_same"] == {"sid": "a", "state": "stopped"}


def test_registering_or_removing_a_camera_refreshes_the_label_side(waits):
    assert waits["cam_add"] == ["api", "loadState"]
    assert waits["cam_del"] == ["confirm", "api", "loadState"]


def test_space_and_enter_on_a_tabbed_button_press_that_button(waits):
    keys = waits["keys"]
    for view in ("gallery", "capture"):
        for k in (" ", "Enter"):
            assert keys[f"{view}|{k}|true"] == {"calls": [], "prevented": False}, (view, k)
    assert keys["gallery| |false"] == {"calls": ["toggleFocusSel"], "prevented": True}
    assert keys["gallery|Enter|false"] == {"calls": ["openSelInLabel"], "prevented": True}
    assert keys["capture| |false"] == {"calls": ["capSetKeep"], "prevented": True}
    assert keys["capture|Enter|false"] == {"calls": ["capPreview"], "prevented": True}


@pytest.mark.parametrize("button", ["btn-approve", "btn-trash", "btn-to-pending", "btn-purge", "btn-unlabel", "btn-skip"])
def test_status_buttons_let_go_of_focus_when_pressed(button):
    """상태 단추는 누르자마자 포커스를 놓는다(P2-14) — 확인창이 닫히면 포커스가 그 단추로 돌아오는데 누른 지 500ms 가 지나
    keyForControl 이 키보드로 온 단추로 보고, 다음 Space 가 승인 대신 그 단추(휴지통 비우기 등)를 다시 눌렀다. 처리기 연결은
    글자로만 본다(화면 조작은 테스트가 못 본다)."""
    import re

    app = (WEB / "app.js").read_text(encoding="utf-8")
    assert re.search(r'\$\("#' + re.escape(button) + r'"\)\.onclick = \(e\) => \{\s*e\.currentTarget\.blur\(\);', app), button


def test_a_prediction_is_not_taken_before_the_photo_is_shown(tmp_path):
    """예측 비교의 항목 받기(A·✓)는 승인처럼 이 이미지의 사진이 뜬 뒤에만 (2026-12-09 Gemini 묶음 15 P3) — 다음 장의 사진이 아직 받는
    중인데 예측이 먼저 오면 사람이 보지 못한 박스를 넣었다."""
    node = find_node()
    src = (WEB / "app.js").read_text(encoding="utf-8")
    script = js_function(src, "acceptFinding") + """
const out = [];
const toasts = [];
const toast = (m) => toasts.push(m);
let S;
const pushUndo = () => S.undo.push(1), markDirty = () => {}, selectBox = (i) => { S.sel = i; };
for (const imgId of [6, 7]) {                      // 6 = 앞 장의 사진이 아직 떠 있다, 7 = 이 장의 사진이 떴다
  S = { cur: { id: 7 }, imgId, boxes: [], undo: [], sel: -1, findHot: 0,
        pred: { preds: [{ cls: 1, cx: 0.5, cy: 0.5, w: 0.1, h: 0.1 }] } };
  acceptFinding({ kind: "missing", pred: 0 });
  out.push(S.boxes.length);
}
console.log(JSON.stringify({ out, toasts }));
"""
    got = run_node(node, script, tmp_path)
    assert got["out"] == [0, 1]
    assert len(got["toasts"]) == 1 and "사진이 아직 화면에 없어" in got["toasts"][0]


def test_putting_in_leftover_uploads_runs_once_and_refreshes_the_list(tmp_path):
    """남은 묶음 넣기·버리기(work.js workLeft)는 도는 동안 또 누른 것을 버리고, 넣은 것이 있으면 라벨링 목록도 다시 받는다
    (2026-12-09 Gemini 묶음 15 P3) — 전에는 묻기부터 다시 해 같은 묶음을 두 번 보냈고, 상태·배치만 받아 새 이미지가 목록에 없었다."""
    node = find_node()
    src = (WEB / "work.js").read_text(encoding="utf-8")
    script = js_function(src, "workLeft") + """
const calls = [];
const W = { leftBusy: false };
let release;
const gate = () => new Promise((r) => { release = r; });
const confirm = () => { calls.push("confirm"); return true; };
const api = async (url, o) => { calls.push(o.method + " " + url); await gate(); return { added: 1 }; };
const workShowResult = () => calls.push("shown");
const toast = (m) => calls.push("toast:" + m);
const loadState = async () => calls.push("loadState"), loadWorks = async () => calls.push("loadWorks");
const loadImageList = async () => calls.push("loadImageList"), workReload = async () => calls.push("workReload");
const tick = () => new Promise((r) => setTimeout(r, 0));
(async () => {
  const out = {};
  for (const commit of [true, false]) {
    calls.length = 0;
    const first = workLeft([{ sid: "s1" }], commit);
    await tick();
    await workLeft([{ sid: "s1" }], commit);         // 기다리는 사이 또 눌렀다
    release();
    await first;
    out[commit ? "commit" : "drop"] = [...calls];
  }
  out.busyAfter = W.leftBusy;
  console.log(JSON.stringify(out));
})();
"""
    got = run_node(node, script, tmp_path)
    assert got["commit"] == ["confirm", "POST /api/upload/s1/commit", "shown", "loadState", "loadWorks", "loadImageList",
                             "workReload"]
    assert got["drop"] == ["confirm", "DELETE /api/upload/s1", "loadState", "loadWorks", "workReload"]
    assert got["busyAfter"] is False
