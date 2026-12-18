"""화면의 '미라벨로' (2026-12-07 사용자 요청 — 검수 대기 이미지의 라벨을 지우고 미라벨로). 서버·store 쪽은 `tests/test_unlabel.py`.

app.js 의 `unlabelCurrent`·`renderStatusButtons` 와 gallery.js 의 `gPendingIds`·`renderGalleryUnlabel`·`bulkUnlabel` 을 글자로 떼어
가짜 api·confirm 으로 돌린다. 지키는 것:
- 라벨링 화면의 `#btn-unlabel` 은 검수 대기에서만 보인다. 묻고(취소하면 아무것도 안 보냄), 저장이 먼저고(못 하면 안 보냄), 이 화면이
  본 rev 를 싣는다. 409 면 다시 읽고 상태를 바꾸지 않는다. 보낸 뒤에는 S.cur 를 바로 unlabeled 로(넘어가는 사이 Space 가 승인하지
  않게), 다음 장으로 넘어간다. 그 장에 머물면 다시 읽는다(새 rev). 그리는 중·다른 일이 도는 중(navBusy)에는 묻지도 않는다.
- 이미지 보기의 단추는 고른 것 가운데 검수 대기만, 목록이 보인 편집 버전(revs)과 함께 보낸다(2026-12-18 외부 리뷰 P1-03 — 전에는 rev 없이
  보내 목록을 받은 뒤 다른 탭이 그린 박스까지 지웠다). 409 면 아무 줄도 고치지 않고 목록을 새로 받는다. 대상이 없으면 꺼진다. 답의 done 만
  줄을 고친다. 이 화면이 방금 올린 버전(앞의 저장·가릴 영역 템플릿)은 목록의 줄에 옮겨 적되, 그 전에 다른 탭이 바꾼 줄은 그대로 둔다.
- 알림은 서버 답의 batch 가 있을 때만 '변경 기록' 을 안내한다(2026-12-09 리뷰) — 박스가 없던 장만 보냈으면 이력이 없어 되돌릴 묶음도
  없는데(batch null) 전에는 되돌릴 수 있다고 알렸다.
"""

from __future__ import annotations

import json

import pytest

from helpers import WEB, run_node
from test_js_parity import find_node, js_function

CASES = {
    "ok": {"confirm": True},
    "cancel": {"confirm": False},
    "save_fails": {"confirm": True, "save": False},
    "conflict": {"confirm": True, "conflict": True},
    "not_pending_any_more": {"confirm": True, "skipped": "approved"},
    # 막힌 뒤 다시 읽기마저 실패 — 처리 안 된 거부로 남기지 않고 '다시 읽지도 못했습니다' 로 알린다(Gemini 2차 리뷰)
    "conflict_reload_fails": {"confirm": True, "conflict": True, "loadFails": True},
    "not_pending_reload_fails": {"confirm": True, "skipped": "approved", "loadFails": True},
    "stays": {"confirm": True, "stay": True},
    "busy": {"confirm": True, "busy": True},
    "drawing": {"confirm": True, "drawing": True},
    "empty": {"confirm": True, "empty": True},            # 박스가 없던 검수 대기 — 답의 boxes 0 · batch null
}


@pytest.fixture(scope="module")
def got(tmp_path_factory) -> dict:
    node = find_node()
    if node is None:
        pytest.skip("node 가 없어 화면(JS) 쪽을 돌릴 수 없습니다")
    app = (WEB / "app.js").read_text(encoding="utf-8")
    gal = (WEB / "gallery.js").read_text(encoding="utf-8")
    from test_js_parity import js_const_lines
    script = "\n".join([
        f"const CASES = {json.dumps(CASES)};",
        "let S, G, sc, calls, toasts;",
        "const mk = () => { const c = new Set(); return { innerHTML: '', title: '', textContent: '', disabled: false, cls: c,",
        "  classList: { toggle(n, on) { if (on) c.add(n); else c.delete(n); } } }; };",
        "let els = {}; const $ = (q) => (els[q] = els[q] || mk());",
        "const navBusy = () => !!sc.busy, panDrawing = () => !!sc.drawing;",
        "const saveBeforeLeaving = async () => { calls.push(['save']); if (sc.savedRev) S.cur.rev = sc.savedRev;",
        "  if (sc.reload) G.items = JSON.parse(JSON.stringify(sc.reload));   // 저장을 기다리는 사이 목록을 다시 받았다(필터 바꾸기 등)",
        "  return sc.save !== false; };",
        "const toast = (m) => toasts.push(String(m));",
        "const confirm = (m) => { calls.push(['confirm']); return sc.confirm; };",
        "const isConflict = (e) => !!(e && e.conflict);",
        "const galleryLoad = async () => { calls.push(['galleryLoad']); };",
        "const api = async (path, opts) => {",
        "  calls.push(['api', path, JSON.parse(JSON.stringify(opts.body)), S.cur && S.cur.status]);",
        "  if (sc.conflict) { const e = new Error('409'); e.conflict = true; e.data = { stale: sc.stale || [] }; throw e; }",
        "  const ids = opts.body.ids;",
        "  if (sc.skipped) return { done: [], skipped: { [ids[0]]: sc.skipped }, boxes: 0 };",
        "  if (sc.empty) return { done: ids, skipped: {}, boxes: 0, batch: null };",
        "  return { done: ids, skipped: {}, boxes: 2, batch: '12-09 미라벨로' };",
        "};",
        "const loadImage = async (id) => { calls.push(['loadImage', id]); if (sc.loadFails) throw new Error('읽기 오류'); };",
        "const loadState = async () => { calls.push(['loadState', S.cur && S.cur.status]); };",
        "const loadImageList = async () => {}, openChunkWith = async () => {}, keepCurrentRow = async (fn) => fn();",
        "const nextAfter = () => 6;",
        "const advanceFrom = async (id) => { calls.push(['advance', id]); if (!sc.stay) S.cur = { id: 6, status: 'pending', rev: 1 }; };",
        "const refresh = () => {}, curRev = () => (S.cur ? S.cur.rev : undefined);",
        "const reloadCurrentBoxes = async () => calls.push(['reloadCurrent']);",
        "let applied = [];",
        "const applyToRows = (ids, fn) => { for (const im of G.items) if (ids.includes(im.id)) fn(im); applied = ids; };",
        "const selIds = () => [...G.sel];",
        js_const_lines(app, "BACK_TO_PENDING"),
        *(js_function(app, n) for n in ("approveTarget", "approveText", "renderStatusButtons", "renderFootDisabled", "unlabelCurrent")),
        *(js_function(gal, n) for n in ("gTakeRevs", "gSaveFirst", "gPendingIds", "renderGalleryUnlabel", "bulkUnlabel")),
        "(async () => {",
        "  const out = { label: {}, buttons: {} };",
        "  for (const st of ['pending', 'approved', 'reviewed', 'skipped', 'trashed', 'unlabeled']) {",
        "    els = {}; S = { cur: { id: 5, status: st } }; renderStatusButtons();",
        "    out.buttons[st] = !$('#btn-unlabel').cls.has('hidden');",
        "  }",
        "  for (const [name, c] of Object.entries(CASES)) {",
        "    sc = c; calls = []; toasts = []; els = {};",
        "    S = { cur: { id: 5, status: 'pending', rev: 7 }, boxes: [{}, {}], undo: [1], sel: 0, images: [{ id: 5 }, { id: 6 }], statusBusy: false };",
        "    let rejected = null;",
        "    try { await unlabelCurrent(); } catch (err) { rejected = err.message; }     // 부르는 쪽은 기다리지 않는다 — 새면 처리 안 된 거부",
        "    out.label[name] = { calls, toasts, cur: S.cur, busy: S.statusBusy, boxes: S.boxes.length, rejected };",
        "  }",
        "  // 이미지 보기 — 고른 셋 가운데 검수 대기 둘",
        "  sc = { confirm: true }; calls = []; toasts = []; els = {};",
        "  S = { cur: { id: 2, status: 'pending' } };",
        "  G = { busy: false, sel: new Set([1, 2, 3]), items: [",
        "    { id: 1, status: 'pending', n_boxes: 3, rev: 11 }, { id: 2, status: 'pending', n_boxes: 1, rev: 12 }, { id: 3, status: 'approved', n_boxes: 4, rev: 13 }],",
        "    pos: new Map([[1, 0], [2, 1], [3, 2]]) };",
        "  renderGalleryUnlabel();",
        "  out.gal_label = { n: $('#gs-unlabel-n').textContent, off: $('#gs-unlabel').disabled };",
        "  await bulkUnlabel();",
        "  out.gal = { calls, toasts, items: G.items, applied, busy: G.busy, cur: S.cur };",
        "  G.sel = new Set([3]); renderGalleryUnlabel();",
        "  out.gal_none = { off: $('#gs-unlabel').disabled, n: $('#gs-unlabel-n').textContent };",
        "  calls = []; await bulkUnlabel(); out.gal_none.calls = calls;",
        "  sc = { confirm: true, empty: true }; calls = []; toasts = []; G.busy = false; G.sel = new Set([1]);",
        "  G.items[0].status = 'pending'; S = { cur: { id: 9, status: 'approved' } };",
        "  await bulkUnlabel(); out.gal_empty = { toasts, calls };",
        "  // 이미지 보기 — 409 · 앞의 저장이 올린 버전 · 이 화면이 바꾼 버전 옮겨 적기",
        "  const gal = () => { calls = []; toasts = []; applied = []; G.busy = false; G.sel = new Set([1, 2]);",
        "    G.items = [{ id: 1, status: 'pending', n_boxes: 3, rev: 11 }, { id: 2, status: 'pending', n_boxes: 1, rev: 12 }]; };",
        "  sc = { confirm: true, conflict: true, stale: [2] }; gal(); S = { cur: null };",
        "  await bulkUnlabel(); out.gal_conflict = { calls, toasts, items: G.items, applied, busy: G.busy };",
        "  sc = { confirm: true, savedRev: 15 }; gal(); S = { cur: { id: 2, status: 'pending', rev: 12 } };",
        "  await bulkUnlabel(); out.gal_saved = calls.find((c) => c[0] === 'api')[2];",
        "  sc = { confirm: true, savedRev: 15 }; gal(); S = { cur: { id: 2, status: 'pending', rev: 14 } };   // 목록은 12 때 것",
        "  await bulkUnlabel(); out.gal_saved_stale = calls.find((c) => c[0] === 'api')[2];",
        "  sc = { confirm: true, reload: [{ id: 1, status: 'pending', n_boxes: 5, rev: 30 }] }; gal(); S = { cur: null };",
        "  await bulkUnlabel(); out.gal_reloaded = calls.find((c) => c[0] === 'api')[2];",
        "  gal(); gTakeRevs({ 1: [11, 14], 2: [13, 20], 99: [1, 2] }); out.take = G.items.map((im) => im.rev); gTakeRevs(undefined);",
        "  console.log(JSON.stringify(out));",
        "})().catch((err) => { console.error((err && err.stack) || err); process.exit(1); });",
    ])
    return run_node(node, script, tmp_path_factory.mktemp("unlabel"))


def kinds(case) -> list[str]:
    return [c[0] for c in case["calls"]]


def test_button_shows_only_for_pending(got):
    assert got["buttons"] == {"pending": True, "approved": False, "reviewed": False, "skipped": False,
                              "trashed": False, "unlabeled": False}


def test_unlabel_asks_saves_sends_rev_and_moves_on(got):
    case = got["label"]["ok"]
    assert kinds(case)[:3] == ["confirm", "save", "api"]
    api = case["calls"][2]
    assert api[1] == "/api/bulk/unlabel" and api[2] == {"ids": [5], "rev": 7}
    load_state = next(c for c in case["calls"] if c[0] == "loadState")
    assert load_state[1] == "unlabeled"                 # 넘어가는 사이에도 지금 장은 이미 미라벨 — Space 가 승인하지 않게
    assert ["advance", 5] in case["calls"] and case["cur"]["id"] == 6
    assert "loadImage" not in kinds(case) and case["busy"] is False


def test_cancel_save_failure_busy_and_drawing_send_nothing(got):
    for name in ("cancel", "save_fails", "busy", "drawing"):
        case = got["label"][name]
        assert "api" not in kinds(case), name
        assert case["cur"] == {"id": 5, "status": "pending", "rev": 7} and case["busy"] is False, name
    assert kinds(got["label"]["busy"]) == [] and kinds(got["label"]["drawing"]) == []      # 묻지도 않는다


def test_conflict_and_not_pending_reload_without_changing_status(got):
    for name in ("conflict", "not_pending_any_more"):
        case = got["label"][name]
        assert kinds(case)[-1] == "loadImage" and case["cur"]["status"] == "pending", name
        assert "advance" not in kinds(case) and case["boxes"] == 2, name
        assert any("미라벨로 보내지 않았습니다" in t for t in case["toasts"]), name


def test_staying_on_the_image_reloads_it(got):
    case = got["label"]["stays"]
    assert kinds(case)[-1] == "loadImage" and case["calls"][-1] == ["loadImage", 5]
    assert case["cur"]["status"] == "unlabeled" and case["boxes"] == 0


def test_gallery_sends_only_pending_and_updates_those_rows(got):
    assert got["gal_label"] == {"n": "검수 대기 2장", "off": False}
    gal = got["gal"]
    api = next(c for c in gal["calls"] if c[0] == "api")
    assert api[1] == "/api/bulk/unlabel" and api[2] == {"ids": [1, 2], "revs": {"1": 11, "2": 12}}     # 목록이 보인 버전
    assert kinds(gal)[:3] == ["confirm", "save", "api"]                            # 장수와 상관없이 묻고, 저장이 먼저
    st = {im["id"]: (im["status"], im["n_boxes"]) for im in gal["items"]}
    assert st == {1: ("unlabeled", 0), 2: ("unlabeled", 0), 3: ("approved", 4)}
    assert "reloadCurrent" in kinds(gal) and gal["busy"] is False                  # 라벨링 쪽 지금 이미지가 대상이었다
    assert got["gal_none"]["off"] is True and got["gal_none"]["n"] == "검수 대기 0장"
    assert "api" not in kinds(got["gal_none"])


def test_gallery_conflict_changes_nothing_and_fetches_the_list_again(got):
    """목록을 받은 뒤 다른 탭이 바꾼 장이 있으면 서버가 409 — 줄을 고치지 않고 목록을 새로 받아 다시 보게 한다."""
    c = got["gal_conflict"]
    assert kinds(c) == ["confirm", "save", "api", "galleryLoad"] and c["applied"] == [] and c["busy"] is False
    assert [im["status"] for im in c["items"]] == ["pending", "pending"]
    assert len(c["toasts"]) == 1 and "1장" in c["toasts"][0] and "아무것도 지우지 않았습니다" in c["toasts"][0]


def test_versions_this_screen_raised_itself_are_not_a_conflict(got):
    """앞의 저장이 올린 버전은 싣는 값도 그 뒤 것이다 — 제 저장을 '다른 탭이 바꿨다' 로 막지 않게. 다만 목록이 그 저장 **전부터** 옛
    것이었으면(다른 탭이 바꿨고 이 목록은 못 봤다) 올리지 않아 서버가 막는다."""
    assert got["gal_saved"]["revs"] == {"1": 11, "2": 15}
    assert got["gal_saved_stale"]["revs"] == {"1": 11, "2": 12}
    assert got["take"] == [14, 12]                                 # 바꾸기 전 버전이 목록과 같은 줄만


def test_versions_are_the_ones_the_confirm_box_showed_even_if_the_list_reloads_while_saving(got):
    """2026-12-18 Gemini 리뷰: 버전을 저장(await) 뒤에 모아, 그사이 목록을 다시 받으면 이 화면이 보지 못한 버전(다른 탭이 더한 박스 —
    확인창의 박스 수 3 이 아니라 5)을 싣고, 새 목록에서 빠진 줄(2)은 아예 안 실어 서버가 덮었다. 확인창을 띄울 때의 것을 싣는다."""
    assert got["gal_reloaded"]["ids"] == [1, 2]
    assert got["gal_reloaded"]["revs"] == {"1": 11, "2": 12}


def test_the_toast_points_to_the_change_log_only_when_there_is_a_batch_to_revert(got):
    ok, empty = got["label"]["ok"], got["label"]["empty"]
    assert any("변경 기록" in t and "박스 2개" in t for t in ok["toasts"]), ok["toasts"]
    assert empty["toasts"] and not any("변경 기록" in t for t in empty["toasts"]), empty["toasts"]
    assert empty["cur"]["id"] == 6                      # 보내고 넘어가는 것은 같다
    assert any("변경 기록" in t for t in got["gal"]["toasts"]), got["gal"]["toasts"]
    gal = got["gal_empty"]
    assert "api" in [c[0] for c in gal["calls"]]
    assert gal["toasts"] and "1장을 미라벨로" in gal["toasts"][-1] and "변경 기록" not in gal["toasts"][-1], gal["toasts"]


def test_reloading_after_a_revert_takes_the_status_back_from_the_server(tmp_path):
    """'미라벨로' 묶음을 되돌리면 서버는 그 장을 검수 대기로 돌린다 — 지금 이미지를 다시 읽는 `reloadCurrentBoxes` 가 상태·우선순위·
    열었을 때의 박스 수·정보 줄·단추·목록의 그 줄까지 서버 값으로 맞춘다(2026-12-09, Gemini 리뷰 묶음 15). 전에는 박스와 rev 만 받아
    화면은 미라벨인 채로 '미라벨로' 단추가 숨고 정보 줄·목록의 박스 수가 옛 값이었다. 그새 다른 이미지로 갔으면 아무것도 바꾸지 않는다."""
    node = find_node()
    if node is None:
        pytest.skip("node 가 없어 화면(JS) 쪽을 돌릴 수 없습니다")
    app = (WEB / "app.js").read_text(encoding="utf-8")
    script = "\n".join([
        "let S, calls = [];",
        "const META = { rev: 9, status: 'pending', uncertainty: 0.4, boxes: [{ cls: 0 }, { cls: 1 }], masks: [], n_history: 2 };",
        "let moveAway = false;",
        "const api = async (path) => { calls.push(['api', path]); if (moveAway) S.cur = { id: 6, status: 'approved' };",
        "  return JSON.parse(JSON.stringify(META)); };",
        "const saveBeforeLeaving = async () => true;",
        "const polyCancel = () => {}, maskFromWire = (m) => m, renderMaskTemplates = () => {}, setHistCount = () => {};",
        "const refresh = () => {}, loadHistory = () => {};",
        "const renderStatusButtons = () => calls.push(['buttons', S.cur.status]);",
        "const renderImgMeta = (m) => calls.push(['meta', m.status, m.uncertainty]);",
        "const setRowBoxes = (id, n, u) => calls.push(['row', id, n, u]);",
        js_function(app, "reloadCurrentBoxes"),
        "(async () => {",
        "  const fresh = () => ({ cur: { id: 5, status: 'unlabeled', rev: 3, uncertainty: 0 }, loadedCount: 0, boxes: [],",
        "    images: [{ id: 5, status: 'unlabeled', n_boxes: 0, uncertainty: 0 }], histOpen: false });",
        "  const out = {};",
        "  S = fresh(); await reloadCurrentBoxes();",
        "  out.back = { cur: S.cur, loaded: S.loadedCount, row: S.images[0], boxes: S.boxes.length, calls };",
        "  S = fresh(); calls = []; moveAway = true; await reloadCurrentBoxes();",
        "  out.away = { cur: S.cur, loaded: S.loadedCount, row: S.images[0], calls };",
        "  console.log(JSON.stringify(out));",
        "})().catch((err) => { console.error((err && err.stack) || err); process.exit(1); });",
    ])
    out = run_node(node, script, tmp_path)
    back = out["back"]
    assert back["cur"] == {"id": 5, "status": "pending", "rev": 9, "uncertainty": 0.4}
    assert back["loaded"] == 2 and back["boxes"] == 2 and back["row"]["status"] == "pending"
    assert ["buttons", "pending"] in back["calls"] and ["meta", "pending", 0.4] in back["calls"]
    assert ["row", 5, 2, 0.4] in back["calls"]
    away = out["away"]                                  # 받는 사이 다른 이미지로 갔다 — 그 이미지·목록을 건드리지 않는다
    assert away["cur"] == {"id": 6, "status": "approved"} and away["loaded"] == 0
    assert away["row"]["status"] == "unlabeled" and [c[0] for c in away["calls"]] == ["api"]


@pytest.mark.parametrize("name", ["conflict_reload_fails", "not_pending_reload_fails"])
def test_a_failed_reload_after_a_refusal_is_reported_not_leaked(got, name):
    """Gemini 2차 리뷰 — 서버가 막은(409·검수 대기 아님) 뒤의 다시 읽기가 실패하면 그 오류가 `unlabelCurrent` 밖으로 샜다(단추 처리기는
    기다리지 않아 처리 안 된 거부). 알림은 '다시 읽었으니' 였다. 이제 잡아서 다시 읽지 못했다고 말한다 — 상태·박스는 그대로."""
    case = got["label"][name]
    assert case["rejected"] is None and case["busy"] is False
    assert case["cur"]["status"] == "pending" and case["boxes"] == 2 and "advance" not in kinds(case)
    assert len(case["toasts"]) == 1 and "다시 읽지도 못했습니다" in case["toasts"][0] and "읽기 오류" in case["toasts"][0]
    assert "다시 읽었" not in case["toasts"][0]
