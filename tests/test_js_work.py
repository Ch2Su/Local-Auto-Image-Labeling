"""작업 배치의 화면 쪽 (app.js approveTarget·setStatus·setStatusNow, work.js workOpen·upExtOk, 2026-11-23) — node 로 돌려 본다.

지키는 것:

- **승인(Space)이 어디로 가는가.** '모아서 한꺼번에'(hold)인 배치의 이미지는 먼저 '검수 끝'(reviewed)으로, 검수 끝인 장에서는
  승인(approved)으로, 그 밖(배치 없음·'바로 추가' 배치)은 지금까지처럼 곧바로 승인으로. **이미 승인된 장은 어느 배치에서든
  승인 그대로다** — 승인된 장에서 Space 로 넘기는 것이 그 장을 데이터셋에서 빼면 안 된다(처음 쓴 식이 그랬다).
- **'검수 끝' 도 사람이 봤다는 표시다.** 승인 전 확인(사진이 뜨기 전·그리던 다각형·겹친 박스·자동 라벨링이 그새 넣은 박스·
  휴지통)을 검수 끝에도 건다 — 검수 끝은 나중에 보지 않고 한꺼번에 승인으로 올라간다. 건너뛰기·검수 대기로는 그대로다.
- **배치 열기**(`workOpen`)는 필터를 그 배치 하나로 바꾸고 라벨링으로 간다. 고치던 박스를 저장하지 못하면 아무것도 바꾸지 않고,
  목록을 못 받으면 필터를 되돌린다(reloadList·hcOpenFiltered 와 같은 약속).
- 화면이 넣기 전에 거르는 형식(`upExtOk`)이 서버(`upload.clean_name`)가 받는 것과 같다.

함수는 test_js_parity.py 와 같은 규칙으로 글자로 뗀다 — 이름이나 모양을 바꾸면 `APP_PARTS`·`WORK_PARTS` 도 맞출 것.
node 가 없으면 건너뛴다.
"""

from __future__ import annotations

import json

import pytest

from autolabel.upload import UploadError, clean_name
from helpers import WEB, run_node
from test_js_parity import find_node, js_const, js_function

APP_PARTS = ("approveTarget", "approveText", "workLabel", "workTodo", "setStatus", "setStatusNow", "nextAfter", "curRev",
             "isConflict")
# liveFilters·classGone: 되돌릴 때 그새 지운(이름이 바뀐) 클래스를 뺀다
OPEN_APP_PARTS = ("noFilters", "filterState", "setFilters", "liveFilters", "classGone")
WORK_PARTS = ("workFirstStatus", "workOpen", "upExtOk")

HOLD = {"id": 7, "kind": "scan", "name": None, "hold": True}
DIRECT = {"id": 8, "kind": "upload", "name": "묶음", "hold": False}


@pytest.fixture(scope="module")
def node() -> str:
    found = find_node()
    if found is None:
        pytest.skip("node 가 없어 화면(JS) 쪽을 돌릴 수 없습니다")
    return found


# ----------------------------------------------------------------- 승인이 가는 곳

@pytest.fixture(scope="module")
def approve(node, tmp_path_factory) -> dict:
    app = (WEB / "app.js").read_text(encoding="utf-8")
    cases = {
        "none_pending": {"work": None, "status": "pending"},
        "none_unlabeled": {"work": None, "status": "unlabeled"},
        "direct_pending": {"work": DIRECT, "status": "pending"},
        "direct_reviewed": {"work": DIRECT, "status": "reviewed"},        # 방식을 끄기 전에 검수 끝이 된 장
        "hold_pending": {"work": HOLD, "status": "pending"},
        "hold_unlabeled": {"work": HOLD, "status": "unlabeled"},          # 손으로 그린 장
        "hold_skipped": {"work": HOLD, "status": "skipped"},
        "hold_reviewed": {"work": HOLD, "status": "reviewed"},
        "hold_approved": {"work": HOLD, "status": "approved"},
        # 승인 전 확인 — 검수 끝으로 가는 길에도 걸리는가
        "hold_no_photo": {"work": HOLD, "status": "pending", "imgId": None},
        "hold_poly": {"work": HOLD, "status": "pending", "poly": True},
        "hold_rect": {"work": HOLD, "status": "pending", "rect": True},     # 가릴 영역 사각형을 끄는 중(11-29 Gemini 묶음 9)
        "hold_trashed": {"work": HOLD, "status": "trashed"},
        "hold_overlap_no": {"work": HOLD, "status": "pending", "overlaps": True, "confirm": False},
        "hold_overlap_yes": {"work": HOLD, "status": "pending", "overlaps": True, "confirm": True},
        "hold_predict_changed": {"work": HOLD, "status": "pending", "job": "predict", "serverBoxes": 3},
        "hold_predict_same": {"work": HOLD, "status": "pending", "job": "predict", "serverBoxes": 2},
        "hold_save_fails": {"work": HOLD, "status": "pending", "saveOk": False},
        # 자동 라벨링 중 서버 박스 다시 보기가 실패 — 상태는 그대로라 '상태는 바꿨지만' 이라고 하지 않는다(2026-12-09 Gemini 묶음 15 P3)
        "hold_predict_check_fails": {"work": HOLD, "status": "pending", "job": "predict", "serverFails": True},
        "none_advance_fails": {"work": None, "status": "pending", "advanceFails": True},     # 보낸 뒤의 실패 — 그 글이 맞다
        # 서버가 막았다(409) — 다시 읽고 알린다. 다시 읽기마저 실패하면 '상태는 바꿨지만' 이 아니라 그렇게 말한다(Gemini 2차 리뷰)
        "none_conflict": {"work": None, "status": "pending", "conflict": True},
        "none_conflict_reload_fails": {"work": None, "status": "pending", "conflict": True, "loadFails": True},
        "hold_conflict_reload_fails": {"work": HOLD, "status": "pending", "conflict": True, "holdConflict": True, "loadFails": True},
        # 자동 라벨링이 박스를 넣었는데 다시 읽기가 실패 — '다시 읽었으니' 를 먼저 띄우지 않는다
        "hold_predict_changed_reload_fails": {"work": HOLD, "status": "pending", "job": "predict", "serverBoxes": 3,
                                              "loadFails": True},
        # 승인이 아닌 것은 그대로
        "hold_skip": {"work": HOLD, "status": "pending", "to": "skipped", "imgId": None},
        "hold_back": {"work": HOLD, "status": "reviewed", "to": "pending"},
        "hold_next_only": {"work": HOLD, "status": "reviewed", "to": None},
        "hold_trash": {"work": HOLD, "status": "pending", "to": "trashed", "poly": True},
    }
    script = "\n".join([
        f"const CASES = {json.dumps(cases, ensure_ascii=False)};",
        "let S, log, sc;",
        "const navBusy = () => false;",
        "const rectDrawing = () => !!sc.rect;      // 가릴 영역 사각형을 끄는 중(2026-11-29, Gemini 리뷰 묶음 9)",
        "const toast = (msg, bad) => { log.toasts.push(String(msg)); };",
        "const confirm = (msg) => { log.asked++; return !!sc.confirm; };",
        "const saveBeforeLeaving = async () => sc.saveOk !== false;",
        "const selfOverlaps = () => (sc.overlaps ? [[0, 1, 0.9]] : []);",
        "const clsName = (c) => `cls${c}`;",
        "const sameBoxes = (a, b) => a.length === b.length;",
        "const renderStatusButtons = () => { log.rendered.push(S.cur.status); };",
        "const loadState = async () => {}, loadImageList = async () => {}, openChunkWith = async () => {};",
        "const keepCurrentRow = async (fn) => fn();",
        "const loadImage = async (id) => { log.loaded.push(id); if (sc.loadFails) throw new Error('읽기 오류'); };",
        "const advanceFrom = async (id) => { log.advanced.push(id); if (sc.advanceFails) throw new Error('목록 오류'); };",
        "const api = async (path, opts) => {",
        "  if (opts && opts.method === 'POST') { log.posts.push([path, opts.body.status]);",
        "    if (sc.conflict) { const e = new Error('충돌'); e.status = 409; e.data = { conflict: true, rev: 4, hold: !!sc.holdConflict };",
        "      throw e; }",
        "    return { ok: true }; }",
        "  if (sc.serverFails) throw new Error('서버 오류');",
        "  return { boxes: new Array(sc.serverBoxes ?? 2).fill({}) };     // 자동 라벨링 중의 '서버 박스 다시 보기'",
        "};",
        *(js_function(app, name) for name in APP_PARTS),
        "(async () => {",
        "  const out = {};",
        "  for (const [name, c] of Object.entries(CASES)) {",
        "    sc = c;",
        "    log = { posts: [], toasts: [], asked: 0, rendered: [], loaded: [], advanced: [] };",
        "    S = { cur: { id: 5, status: c.status, work: c.work }, imgId: 'imgId' in c ? c.imgId : 5, poly: c.poly ? {} : null,",
        "          boxes: [{ cls: 0 }, { cls: 1 }], images: [{ id: 5 }, { id: 6 }], jobKind: c.job || null, statusBusy: false };",
        "    const target = approveTarget(S.cur), text = approveText(S.cur);",
        "    await setStatus('to' in c ? c.to : 'approved');",
        "    out[name] = { target, text, ...log, status: S.cur.status, busy: S.statusBusy };",
        "  }",
        "  out.labels = [workLabel({ id: 7, name: null, kind_name: '영상 캡처', kind: 'capture' }),",
        "                workLabel({ id: 8, name: '묶음', kind_name: '이미지 올리기', kind: 'upload' }),",
        "                workTodo({ counts: { unlabeled: 1, pending: 2, reviewed: 3, approved: 9, skipped: 4, trashed: 5 } }),",
        "                workTodo({ counts: { approved: 9, skipped: 4, trashed: 5 } }), approveTarget(null), approveText(null)];",
        "  console.log(JSON.stringify(out));",
        "})().catch((err) => { console.error((err && err.stack) || err); process.exit(1); });",
    ])
    return run_node(node, script, tmp_path_factory.mktemp("approve"))


def test_without_a_holding_batch_space_approves_as_before(approve):
    for name in ("none_pending", "none_unlabeled", "direct_pending", "direct_reviewed"):
        got = approve[name]
        assert got["target"] == "approved" and got["posts"] == [["/api/images/5/status", "approved"]], name
        assert got["status"] == "approved" and got["advanced"] == [5] and got["busy"] is False, name
    assert approve["none_pending"]["text"] == "승인 후 다음"
    assert approve["direct_reviewed"]["text"] == "데이터셋에 추가 후 다음"


def test_in_a_holding_batch_space_marks_reviewed_first(approve):
    for name in ("hold_pending", "hold_unlabeled", "hold_skipped"):
        got = approve[name]
        assert (got["target"], got["text"]) == ("reviewed", "검수 끝 후 다음"), name
        assert got["posts"] == [["/api/images/5/status", "reviewed"]] and got["status"] == "reviewed", name
        assert got["rendered"] == ["reviewed"] and got["advanced"] == [5], name      # 단추도 새 상태를 따른다


def test_a_reviewed_image_goes_to_the_dataset_and_an_approved_one_stays_there(approve):
    got = approve["hold_reviewed"]                               # 검수 끝인 장에서 한 번 더 — 그 장만 데이터셋에
    assert (got["target"], got["text"], got["posts"]) == ("approved", "데이터셋에 추가 후 다음", [["/api/images/5/status", "approved"]])
    got = approve["hold_approved"]                               # 이미 승인된 장 — '검수 끝' 으로 내려가면 데이터셋에서 빠진다
    assert (got["target"], got["text"], got["posts"]) == ("approved", "승인 후 다음", [["/api/images/5/status", "approved"]])
    assert got["status"] == "approved"


def test_the_checks_before_approval_also_guard_reviewed(approve):
    """사진이 아직 안 떴거나, 다각형을 그리는 중이거나, 휴지통이면 '검수 끝' 으로도 보내지 않는다."""
    for name, word in (("hold_no_photo", "사진이 아직 화면에 없어"), ("hold_poly", "그리던 다각형"), ("hold_trashed", "휴지통"),
                       ("hold_rect", "사각형을 끄는 중")):
        got = approve[name]
        assert got["posts"] == [] and got["advanced"] == [] and word in got["toasts"][0], name
    assert approve["hold_no_photo"]["status"] == "pending"
    no, yes = approve["hold_overlap_no"], approve["hold_overlap_yes"]         # 겹친 박스는 한 번 묻는다
    assert (no["asked"], no["posts"], no["status"]) == (1, [], "pending")
    assert (yes["asked"], yes["posts"]) == (1, [["/api/images/5/status", "reviewed"]])
    changed = approve["hold_predict_changed"]                    # 자동 라벨링이 그새 박스를 넣었다 — 다시 읽고 멈춘다
    assert changed["posts"] == [] and changed["loaded"] == [5] and "자동 라벨링" in changed["toasts"][0]
    assert approve["hold_predict_same"]["posts"] == [["/api/images/5/status", "reviewed"]]
    assert approve["hold_save_fails"]["posts"] == []             # 저장을 못 했으면 상태도 바꾸지 않는다


def test_a_failure_before_the_status_is_sent_does_not_say_it_was_changed(approve):
    """자동 라벨링 중 승인 전에 서버 박스를 다시 보다 실패하면 상태는 그대로다 — 전에는 setStatus 가 '상태는 바꿨지만 다음 이미지로
    넘어가지 못했습니다' 로 알려 승인된 줄 알았다(2026-12-09 Gemini 묶음 15 P3). 보낸 뒤의 실패에는 그 글이 그대로 맞다."""
    got = approve["hold_predict_check_fails"]
    assert got["posts"] == [] and got["status"] == "pending" and got["busy"] is False
    assert len(got["toasts"]) == 1 and "바꾸지 않았습니다" in got["toasts"][0] and "바꿨지만" not in got["toasts"][0]
    after = approve["none_advance_fails"]
    assert after["posts"] == [["/api/images/5/status", "approved"]] and after["status"] == "approved"
    assert len(after["toasts"]) == 1 and after["toasts"][0].startswith("상태는 바꿨지만 다음 이미지로 넘어가지 못했습니다")


def test_other_status_changes_are_left_alone(approve):
    """건너뛰기·검수 대기로·휴지통은 배치 방식과 상관없고, 승인 전 확인도 걸리지 않는다(사진이 안 떠도 건너뛸 수 있다)."""
    assert approve["hold_skip"]["posts"] == [["/api/images/5/status", "skipped"]] and approve["hold_skip"]["asked"] == 0
    assert approve["hold_back"]["posts"] == [["/api/images/5/status", "pending"]]
    assert approve["hold_trash"]["posts"] == [["/api/images/5/status", "trashed"]]
    nxt = approve["hold_next_only"]                              # 상태를 바꾸지 않는 '다음'
    assert nxt["posts"] == [] and nxt["advanced"] == [5] and nxt["status"] == "reviewed"


def test_labels_and_what_is_left(approve):
    assert approve["labels"] == ["작업 7 · 영상 캡처", "작업 8 · 묶음", 6, 0, "approved", "승인 후 다음"]


# ----------------------------------------------------------------- 배치 열기

@pytest.fixture(scope="module")
def opened(node, tmp_path_factory) -> dict:
    app = (WEB / "app.js").read_text(encoding="utf-8")
    work = (WEB / "work.js").read_text(encoding="utf-8")
    works = [
        {"id": 7, "counts": {"unlabeled": 3, "pending": 5, "reviewed": 1, "approved": 2}},
        {"id": 8, "counts": {"unlabeled": 4, "pending": 0, "reviewed": 0, "approved": 0}},
        {"id": 9, "counts": {"unlabeled": 0, "pending": 0, "reviewed": 2, "approved": 6}},
        {"id": 10, "counts": {"unlabeled": 0, "pending": 0, "reviewed": 0, "approved": 6}},
    ]
    cases = {
        "pending_first": {"id": 7},
        "unlabeled_next": {"id": 8},
        "reviewed_next": {"id": 9},
        "all_done": {"id": 10},
        "a_chip": {"id": 7, "status": "approved"},
        "no_batch": {"id": "__none__", "status": "pending"},
        "from_capture": {"id": 7, "view": "capture"},
        "from_label": {"id": 7, "view": "label"},
        "left_meanwhile": {"id": 7, "leave": True},
        "save_fails": {"id": 7, "saveOk": False},
        "list_fails": {"id": 7, "listFails": True},
        # 저장 뒤 상태 다시 받기가 클래스 3번을 없앴다(다른 탭이 지웠다) — 되돌릴 때 되살리지 않는다(2026-12-04 독립 검증 V7)
        "list_fails_class_gone": {"id": 7, "listFails": True, "shrink": 3},
        # 그새 다른 탭이 3번을 지우고 같은 번호로 새 클래스를 더했다(이름이 바뀌었다) — 그 번호도 되살리지 않는다(8c34aa0 검증 C1)
        "list_fails_class_renamed": {"id": 7, "listFails": True, "rename": "truck2"},
        # 이 탭은 셋만 알고 3번 필터는 데이터 점검이 서버의 목록으로 걸었다 — 다시 받지 않았으면 그대로 되돌린다(8c34aa0 검증 C2)
        "list_fails_unknown_class": {"id": 7, "listFails": True, "known": 3},
        "empty_list": {"id": 7, "empty": True},
        "busy": {"id": 7, "navBusy": True},
        "unknown_batch": {"id": 42},
    }
    script = "\n".join([
        f"const CASES = {json.dumps(cases)}, WORKS = {json.dumps(works)};",
        "let S, W, VIEW, log, sc, els;",
        "const $ = (sel) => els[sel] || (els[sel] = { value: '', on: false,",
        "  classList: { toggle: (name, v) => { if (name === 'on') els[sel].on = !!v; } } });",
        "const tagFilter = { render() {} }, syncClassFilter = () => {}, renderWorkBar = () => { log.bars.push(S.filterWork); };",
        "const syncListControls = () => { log.syncs++; };",
        "const navBusy = () => !!sc.navBusy;",
        # shrink: 저장 뒤의 상태 다시 받기가 클래스 목록을 그만큼으로 줄였다(진짜 loadState 처럼 없어진 번호를 필터에서 뺀다).
        # rename: 그 받기가 3번의 이름이 바뀐 목록을 받았다(다른 탭이 지우고 같은 번호로 더했다 — dropGoneClasses 처럼 필터에서 뺀다)
        "const saveBeforeLeaving = async () => {",
        "  if (sc.shrink != null) { S.classes = S.classes.slice(0, sc.shrink);",
        "    for (const k of [...S.filterClasses]) if (k >= sc.shrink) S.filterClasses.delete(k); }",
        "  if (sc.rename != null) { S.classes = [...S.classes.slice(0, 3), sc.rename]; S.filterClasses.delete(3); }",
        "  return sc.saveOk !== false;",
        "};",
        "const toast = (msg, bad) => { log.toasts.push(String(msg)); };",
        "const loadWorks = async () => { log.reloads++; };",
        "const loadImage = async (id) => { log.loaded.push(id); };",
        "const setView = async (v) => { log.views.push(v); VIEW = v; };",
        *(js_function(app, name) for name in OPEN_APP_PARTS),
        "const loadImageList = async () => {",
        "  log.listed.push(filterState());",
        "  if (sc.leave) VIEW = 'health';                         // 받는 사이 다른 보기로 갔다",
        "  if (sc.listFails) throw new Error('서버가 꺼져 있습니다');",
        "  S.images = sc.empty ? [] : [{ id: 42 }];",
        "};",
        *(js_function(work, name) for name in WORK_PARTS),
        "(async () => {",
        "  const out = {};",
        "  for (const [name, c] of Object.entries(CASES)) {",
        "    sc = c; els = {};",
        "    log = { listed: [], loaded: [], views: [], toasts: [], bars: [], syncs: 0, reloads: 0 };",
        "    W = { opening: false }; VIEW = c.view || 'work';",
        "    S = { works: WORKS, workNoneKey: '__none__', classes: ['person', 'bicycle', 'car', 'truck'].slice(0, c.known ?? 4),",
        "          filterClasses: new Set([3]), filterEmpty: false, filterCamera: 'cam-01',",
        "          filterDomain: '', filterSplit: '', filterWork: '', tagF: { inc: [], exc: [], any: false, none: false },",
        "          images: [{ id: 11 }] };",
        "    $('#filter-status').value = 'approved'; $('#filter-camera').value = 'cam-01';",
        "    await workOpen(c.id, c.status || null);",
        "    out[name] = { ...log, now: filterState(), view: VIEW, opening: W.opening,",
        "                  select: [$('#filter-work').value, $('#filter-work').on] };",
        "  }",
        "  console.log(JSON.stringify(out));",
        "})().catch((err) => { console.error((err && err.stack) || err); process.exit(1); });",
    ])
    return run_node(node, script, tmp_path_factory.mktemp("workopen"))


def want(work: str, status: str) -> dict:
    return {"status": status, "classes": [], "empty": False, "camera": "", "domain": "", "split": "", "work": work,
            "tagF": {"inc": [], "exc": [], "any": False, "none": False}}


BEFORE = {"status": "approved", "classes": [3], "empty": False, "camera": "cam-01", "domain": "", "split": "", "work": "",
          "tagF": {"inc": [], "exc": [], "any": False, "none": False}}


def test_opening_a_batch_filters_the_list_to_it_and_goes_to_labeling(opened):
    got = opened["pending_first"]                                # 할 일이 있는 상태부터 — 검수 대기
    assert got["listed"] == [want("7", "pending")] and got["now"] == want("7", "pending")    # 다른 필터는 푼다
    assert (got["loaded"], got["views"], got["view"], got["select"]) == ([42], ["label"], "label", ["7", True])
    assert got["bars"][-1] == "7" and got["toasts"] == [] and got["opening"] is False
    assert opened["unlabeled_next"]["now"]["status"] == "unlabeled"
    assert opened["reviewed_next"]["now"]["status"] == "reviewed"
    assert opened["all_done"]["now"]["status"] == "live"         # 할 일이 없으면 휴지통 빼고 전부
    assert opened["a_chip"]["now"] == want("7", "approved")      # 상태 칩을 눌렀으면 그 상태로
    assert opened["no_batch"]["now"] == want("__none__", "pending") and opened["no_batch"]["reloads"] == 0
    assert opened["empty_list"]["loaded"] == [] and opened["empty_list"]["views"] == ["label"]


def test_it_comes_from_wherever_it_was_opened_but_does_not_drag_you_back(opened):
    assert opened["from_capture"]["views"] == ["label"]          # 영상 캡처의 '작업 N 열기'
    assert opened["from_label"]["views"] == []                   # 이미 라벨링이면 보기는 그대로
    left = opened["left_meanwhile"]                              # 받는 사이 다른 보기로 갔다 — 끌고 오지 않는다
    assert (left["views"], left["view"], left["now"]["work"]) == ([], "health", "7")


def test_nothing_changes_when_edits_cannot_be_saved_or_another_step_is_running(opened):
    for name in ("save_fails", "busy"):
        got = opened[name]
        assert (got["now"], got["listed"], got["views"], got["view"]) == (BEFORE, [], [], "work"), name
        assert got["opening"] is False


def test_filters_go_back_when_the_list_cannot_be_fetched(opened):
    got = opened["list_fails"]
    assert got["listed"] == [want("7", "pending")]               # 물을 때는 새 조건이었다
    assert got["now"] == BEFORE and got["select"] == ["", False] and got["bars"][-1] == ""
    assert (got["views"], got["view"], got["loaded"], got["syncs"]) == ([], "work", [], 1)
    assert got["toasts"] == ["목록을 받지 못했습니다: 서버가 꺼져 있습니다"] and got["opening"] is False


def test_going_back_does_not_bring_back_a_class_removed_meanwhile(opened):
    """앞 필터의 사본은 저장보다 먼저 뜬다 — 저장 뒤의 상태 다시 받기가 지운 클래스(3번)를 필터에서 뺐는데, 목록을 못 받아 그 사본으로
    되돌리면 3번이 되살아나 그 뒤 목록이 늘 비었다(AND 필터 — 2026-12-04 독립 검증 V7, health.js hcOpenFiltered 와 같다)."""
    got = opened["list_fails_class_gone"]
    assert got["now"] == {**BEFORE, "classes": []}
    assert got["toasts"] == ["목록을 받지 못했습니다: 서버가 꺼져 있습니다"]


def test_going_back_drops_a_class_number_whose_name_changed_meanwhile(opened):
    """그새 다른 탭이 3번을 지우고 같은 번호로 새 클래스를 더했다 — 번호는 남아도 다른 클래스다. 되돌릴 때 길이만 보면 그 번호가 필터에
    남아 새 클래스(빈 클래스)로 거른 목록이 됐다(2026-12-04 8c34aa0 검증 C1 — dropGoneClasses 와 같은 규칙 classGone 으로 뺀다)."""
    got = opened["list_fails_class_renamed"]
    assert got["now"] == {**BEFORE, "classes": []}
    assert got["toasts"] == ["목록을 받지 못했습니다: 서버가 꺼져 있습니다"]


def test_going_back_keeps_a_class_number_this_tab_did_not_know(opened):
    """이 탭은 클래스 셋만 알고 3번 필터는 데이터 점검이 서버의 목록으로 걸었다 — 클래스 목록을 다시 받지 않았으면 아무것도 빼지
    않는다. 전에는 길이로 빼 그 필터를 잃었다(2026-12-04 8c34aa0 검증 C2)."""
    got = opened["list_fails_unknown_class"]
    assert got["now"] == BEFORE
    assert got["toasts"] == ["목록을 받지 못했습니다: 서버가 꺼져 있습니다"]


def test_a_batch_that_was_just_made_is_fetched_once(opened):
    """방금 넣은 배치는 받아 둔 목록에 아직 없다 — 한 번 받고 연다(필터 칸과 머리줄이 그 배치를 알아야 한다)."""
    got = opened["unknown_batch"]
    assert got["reloads"] == 1 and got["now"] == want("42", "live") and got["views"] == ["label"]
    assert opened["pending_first"]["reloads"] == 0


# ----------------------------------------------------------------- 목록 주소

def test_the_list_address_carries_the_batch(node, tmp_path):
    """목록·이미지 보기·묶음 펼치기가 모두 `listUrl` 로 묻는다 — 배치 필터가 여기 안 실리면 배치를 열어도 전체 목록이 온다."""
    app = (WEB / "app.js").read_text(encoding="utf-8")
    script = "\n".join([
        "const els = { '#filter-status': { value: 'pending' }, '#filter-order': { value: 'recent' } };",
        "const $ = (sel) => els[sel];",
        "const S = { ids: [3, 4], filterEmpty: false, filterClasses: new Set(), filterCamera: '', filterDomain: '',",
        "            filterSplit: '', filterWork: '', tagF: { inc: [], exc: [], any: false, none: false }, tagNoneKey: '__none__' };",
        "const compressIds = (ids) => ids.join(',');",
        js_function(app, "tagQuery"), js_function(app, "listUrl"),
        "const out = [listUrl(100, 0)];",
        "S.filterWork = '7'; out.push(listUrl(100, 200));",
        "S.filterWork = '__none__'; S.filterCamera = 'cam-01'; out.push(listUrl(50, 0));",
        "els['#filter-status'].value = 'ids'; out.push(listUrl(10, 0));",
        "console.log(JSON.stringify(out));",
    ])
    assert run_node(node, script, tmp_path) == [
        "/api/images?status=pending&order=recent&limit=100&offset=0",
        "/api/images?status=pending&order=recent&limit=100&offset=200&wb=7",
        "/api/images?status=pending&order=recent&limit=50&offset=0&camera=cam-01&wb=__none__",
        "/api/images?ids=3,4&limit=10&offset=0",                 # '지정한 id' 는 필터를 보지 않는다
    ]


# ----------------------------------------------------------------- 형식 거르기 (화면 ↔ 서버)

NAMES = ["a.jpg", "A.JPG", "b.jpeg", "c.png", "d.bmp", "e.webp", "f.tif", "g.tiff", "h.avif", "i.heic", "j.gif", "k.txt",
         "noext", "", ".jpg", "a.jpg.exe", "dir/sub/x.png", "dir\\sub\\y.PNG", "movie.mp4", "trail.jpg. ", "a.", "x.svg",
         "한글 이름.jpg", "two.dots.jpeg", "..\\..\\evil.jpg", "a.jpg/"]


def test_the_page_filters_the_same_formats_the_server_takes(node, tmp_path):
    """화면은 넣기 전에 이미지가 아닌 파일을 뺀다(`upExtOk`) — 서버가 받는 것(`upload.clean_name`)과 어긋나면 받을 파일을
    화면이 빼거나, 화면이 넣은 파일을 서버가 하나씩 거절한다."""
    work = (WEB / "work.js").read_text(encoding="utf-8")
    script = "\n".join([
        "const W = { limits: null };",
        "const WK_EXTS = ['.jpg', '.jpeg', '.png', '.bmp', '.webp', '.tif', '.tiff', '.avif'];",
        js_function(work, "upExtOk"),
        f"console.log(JSON.stringify({json.dumps(NAMES, ensure_ascii=False)}.map(upExtOk)));",
    ])
    got = run_node(node, script, tmp_path)

    def server_takes(name: str) -> bool:
        try:
            clean_name(name)
        except UploadError:
            return False
        return True

    assert got == [server_takes(n) for n in NAMES]
    assert got[:9] == [True] * 9 and got[9:14] == [False] * 5       # 받는 아홉 가지와, heic·gif·txt·확장자 없음·빈 이름


def test_the_fallback_list_of_formats_matches_the_server(node):
    """서버가 한도를 알려 주기 전에 쓰는 화면의 기본 형식 목록(WK_EXTS)이 yolo_io.IMG_EXTS 와 같다."""
    import re

    from autolabel.yolo_io import IMG_EXTS

    work = (WEB / "work.js").read_text(encoding="utf-8")
    line = next(ln for ln in work.splitlines() if ln.startswith("const WK_EXTS = "))
    assert sorted(re.findall(r'"(\.\w+)"', line)) == sorted(IMG_EXTS)
    html = (WEB / "index.html").read_text(encoding="utf-8")
    accept = re.search(r'<input id="wk-files"[^>]*accept="([^"]+)"', html, flags=re.S).group(1)
    assert sorted(a for a in accept.split(",") if a.startswith(".")) == sorted(IMG_EXTS)


# ----------------------------------------------------------------- 새 카메라 키 (2026-11-29 사용자 요청)
# 이미지 넣기의 '＋ 새 카메라' 와 영상 캡처의 '＋ 새로'·'고치기…' 가 같은 화면 검사(app.js camKeyProblem·camNewSeries)를 쓰고,
# 그 규칙은 서버(provenance.key_problem)와 같아야 한다 — 화면이 받아 보낸 키를 서버가 거절하거나, 화면이 막은 키를 서버가 받으면
# 안 된다. 서버는 다시 본다.

KEYS = ["hw-10", "cam-01", "0cam", "a", "ah-0101", "ah-12345", "ah-101", "ah-12", "ah-0101a", "ah-", "ah-x", "aha-101",
        "Cam-1", "cam 1", "-cam", "cam_1", "캠-1", "", "ah-0101\n", "hw-10 ", "vid-07"]
CAM_PARTS = ("CAM_KEY_RE", "CAM_AIHUB_RE")
REG = [{"key": "hw-01", "kind": "cctv", "mount": "pole"}, {"key": "hw-09", "kind": "cctv", "mount": "pole"},
       {"key": "vid-03", "kind": "cctv"}]


@pytest.fixture(scope="module")
def keys(node, tmp_path_factory) -> dict:
    app = (WEB / "app.js").read_text(encoding="utf-8")
    work = (WEB / "work.js").read_text(encoding="utf-8")
    capture = (WEB / "capture.js").read_text(encoding="utf-8")
    script = "\n".join([
        *(js_const(app, name) for name in CAM_PARTS),
        js_function(app, "camKeyProblem"), js_function(app, "camNewSeries"),
        js_const(work, "WK_NEW"), js_function(work, "workNewProblem"), js_function(work, "upBeginBody"),
        "const C = { cameras: [] };",
        js_function(capture, "capKeySeries"),
        f"const KEYS = {json.dumps(KEYS, ensure_ascii=False)}, REG = {json.dumps(REG)};",
        "console.log(JSON.stringify({",
        "  bare: KEYS.map((k) => camKeyProblem(k)),",
        "  taken: ['hw-01', 'hw-10'].map((k) => camKeyProblem(k, REG)),",
        "  except: camKeyProblem('hw-01', REG, 'hw-01'),",
        "  series: ['hw-10', 'hw-1', 'vid-04', 'pk-01', 'lot', 'ah-0101'].map((k) => camNewSeries(k, REG)),",
        "  next: capKeySeries(REG).map((e) => [e.next, e.last.kind, e.last.mount || null]),",
        "  problems: [",
        "    workNewProblem({ key: '', place: '곳' }, REG),",
        "    workNewProblem({ key: 'ah-101', place: '곳' }, REG),",
        "    workNewProblem({ key: 'hw-09', place: '곳' }, REG),",
        "    workNewProblem({ key: 'hw-10', place: '' }, REG),",
        "    workNewProblem({ key: 'hw-10', place: '곳' }, REG),",
        "  ],",
        "  bodies: [",
        "    upBeginBody(WK_NEW, { key: 'hw-10', place: '곳', kind: 'cctv', mount: 'pole', tz: null }, '묶음'),",
        "    upBeginBody('', null, ''),",
        "    upBeginBody('hw-01', null, '묶음'),",
        "  ],",
        "}));",
    ])
    return run_node(node, script, tmp_path_factory.mktemp("keys"))


def test_the_page_checks_a_new_key_by_the_servers_rule(keys):
    """화면의 키 검사(camKeyProblem)가 서버(provenance.key_problem)와 같은 키를 받고 같은 키를 막는다 — 꼴·'ah-' 규칙
    (AI Hub 그림의 카메라는 ah-NNNN 만 — 겹침 점검이 그 꼴만 본다). 서버는 앞뒤 빈칸을 떼고 보므로 견주기 전에 뗀다(화면은
    workNewSpec·capCamSave 가 trim 한 값을 넘긴다) — 끝의 줄바꿈은 떼지 않은 채로도 견준다."""
    from autolabel.provenance import key_problem

    got = [not p for p in keys["bare"]]
    assert got == [key_problem(k) is None for k in KEYS]
    assert got[:6] == [True] * 6 and got[6:11] == [False] * 5 and got[11] is True        # aha-101 은 'ah-' 규칙 밖
    assert "숫자 네 자리" in keys["bare"][KEYS.index("ah-101")]


def test_a_registered_key_is_refused_except_the_one_being_edited(keys):
    assert keys["taken"] == ["이미 등록된 키입니다", ""]
    assert keys["except"] == ""                                       # 고치기 — 그 카메라 자신의 키는 겹침이 아니다


def test_a_new_series_is_asked_about_and_the_next_numbers_are_offered(keys):
    """등록된 계열(hw-·vid-)의 키는 묻지 않고, 처음 보는 앞머리는 지명이 드러나지 않는지 한 번 더 묻는다(앞머리를 돌려준다).
    다음 번호 칩은 계열마다 — 작업 배치의 넣기는 S.camReg 를 넘긴다(capKeySeries 의 cams)."""
    assert keys["series"] == [None, None, None, "pk-", "lot", "ah-"]
    assert keys["next"] == [["hw-10", "cctv", "pole"], ["vid-04", "cctv", None]]


def test_the_upload_form_needs_a_good_key_and_a_place(keys):
    p = keys["problems"]
    assert "키를 적으세요" in p[0] and "숫자 네 자리" in p[1] and "이미 등록된" in p[2] and "장소" in p[3]
    assert p[4] == ""


def test_the_upload_request_carries_the_new_camera_only_when_asked(keys):
    """'＋ 새 카메라' 면 camera 없이 new_camera 를, '자동'·등록된 키는 전처럼 camera 만 보낸다(서버 UploadBeginIn)."""
    new, auto, picked = keys["bodies"]
    assert new == {"camera": None, "new_camera": {"key": "hw-10", "place": "곳", "kind": "cctv", "mount": "pole", "tz": None},
                   "name": "묶음"}
    assert auto == {"camera": None, "name": None} and picked == {"camera": "hw-01", "name": "묶음"}


def test_the_new_camera_option_cannot_be_a_registered_key():
    """카메라 칸의 '새 카메라' 값(WK_NEW)은 키 꼴이 아니다 — 같은 이름의 카메라를 등록해도 겹치지 않는다."""
    from autolabel.provenance import key_problem

    work = (WEB / "work.js").read_text(encoding="utf-8")
    value = json.loads(js_const(work, "WK_NEW").split("=", 1)[1].split(";")[0].strip())
    assert key_problem(value) is not None


# ----------------------------------------------------------------- 이미지 넣기의 카메라 찾기 (2026-12-07 사용자 요청)

@pytest.fixture(scope="module")
def up_cam_plan(tmp_path_factory) -> dict:
    """`wkUpCamPlan` — 찾는 글에 맞는 등록 카메라 줄과 고를 값. 장소는 지어낸 것."""
    node = find_node()
    if node is None:
        pytest.skip("node 가 없어 화면(JS) 쪽을 돌릴 수 없습니다")
    work = (WEB / "work.js").read_text(encoding="utf-8")
    app = (WEB / "app.js").read_text(encoding="utf-8")
    script = "\n".join([
        js_const(work, "WK_PICK"), js_const(work, "WK_NEW"),
        js_function(app, "camMatches"), js_function(work, "wkUpCamPlan"),
        "const cams = [{ key: 'hw-01', place: '가짜 나들목', kind: 'cctv' }, { key: 'hw-02', place: '가짜 터널', kind: 'cctv' },",
        "  { key: 'ph-01', place: '가짜 골목', kind: 'phone' }];",
        "const p = (q, prev, queryOnly, want) => { const r = wkUpCamPlan(cams, q, prev, queryOnly, want);",
        "  return { target: r.target, keys: r.cams.map((c) => c.key), none: r.none }; };",
        "console.log(JSON.stringify({",
        "  typing: p('터널', WK_PICK, true, 'hw-01'),        // 찾는 글만 바뀜 — '고르세요' 그대로(제안 카메라로 안 바뀜)",
        "  kept: p('골목', 'hw-02', true, WK_PICK),           // 고른 카메라는 안 맞아도 맨 위에",
        "  auto: p('zzz', '', true, 'hw-01'),                 // '자동' 그대로, 맞는 것 없음",
        "  fresh: p('골목', null, false, 'hw-01'),            // 새 파일 — 제안(want)이 안 맞아도 줄에 남는다",
        "  fresh2: p('', null, false, WK_PICK),",
        "  changed: p('', 'gone', false, 'hw-02'),            // 등록에서 빠진 앞 값 — 제안으로",
        "  pick: p('', WK_PICK, false, 'hw-02'),              // 등록이 바뀐 때 '고르세요' 는 전처럼 제안으로",
        "  isNew: p('hw', WK_NEW, true, WK_PICK),",
        "}));",
    ])
    return run_node(node, script, tmp_path_factory.mktemp("up_cam_plan"))


def test_upload_camera_search_keeps_what_was_chosen(up_cam_plan):
    g = up_cam_plan
    assert g["typing"] == {"target": "?", "keys": ["hw-02"], "none": False}
    assert g["kept"] == {"target": "hw-02", "keys": ["hw-02", "ph-01"], "none": False}
    assert g["auto"] == {"target": "", "keys": [], "none": True}
    # 고를 값이 줄에 없으면 select 가 아무것도 안 고른 채 value "" — '자동' 으로 넣는다. 그래서 늘 줄에 남긴다
    assert g["fresh"] == {"target": "hw-01", "keys": ["hw-01", "ph-01"], "none": False}
    assert g["fresh2"] == {"target": "?", "keys": ["hw-01", "hw-02", "ph-01"], "none": False}
    assert g["changed"]["target"] == "hw-02" and g["pick"]["target"] == "hw-02"
    assert g["isNew"] == {"target": "+new", "keys": ["hw-01", "hw-02"], "none": False}


def test_upload_camera_search_is_wired():
    work = (WEB / "work.js").read_text(encoding="utf-8")
    html = (WEB / "index.html").read_text(encoding="utf-8")
    assert html.index('id="wk-up-cam-search" type="search"') < html.index('<select id="wk-up-camera"')
    body = js_function(work, "workRenderUp")
    assert 'sel.dataset.q !== q' in body and "sel.dataset.q = q;" in body           # 찾는 글이 바뀌면 다시 채운다
    assert "const plan = wkUpCamPlan(cams, q, prev, queryOnly, want);" in body and "sel.value = plan.target;" in body
    assert "for (const c of plan.cams)" in body and "sel.lastChild.disabled = true;" in body
    assert '$("#wk-up-cam-search").addEventListener("input", (e) => { W.camQuery = e.target.value; workRenderUp(); });' in work
    keyed = work[work.index('$("#wk-up-cam-search").addEventListener("keydown"'):]
    keyed = keyed[:keyed.index("\n});") + 4]
    assert "if (e.isComposing || e.keyCode === 229) return;" in keyed                # 한글 조합을 끝내는 Enter
    assert 'camMatches(S.camReg || [], e.target.value)[0]' in keyed and '$("#wk-up-camera").value = hit.key; workRenderUp();' in keyed
    assert "workUpload" not in keyed                                                    # Enter 는 고르기만 — 넣지 않는다
    assert 'e.key === "Escape" && e.target.value' in keyed and 'W.camQuery = "";' in keyed


def test_a_refused_status_change_says_whether_it_could_reload(approve):
    """Gemini 2차 리뷰 — 상태 바꾸기가 409 로 막힌 뒤 다시 읽기가 실패하면 그 오류가 setStatus 로 올라가 '상태는 바꿨지만 다음 이미지로
    넘어가지 못했습니다' 가 떴다(상태는 그대로인데). 이제 다시 읽지 못했다고 말한다. 다시 읽었으면 전처럼 '다시 읽었으니'."""
    ok = approve["none_conflict"]
    assert ok["posts"] == [["/api/images/5/status", "approved"]] and ok["loaded"] == [5] and ok["status"] == "pending"
    assert len(ok["toasts"]) == 1 and "다시 읽었으니" in ok["toasts"][0] and ok["advanced"] == []
    for name in ("none_conflict_reload_fails", "hold_conflict_reload_fails"):
        got = approve[name]
        assert got["status"] == "pending" and got["advanced"] == [] and got["busy"] is False, name
        assert len(got["toasts"]) == 1, (name, got["toasts"])
        assert "다시 읽지도 못했습니다" in got["toasts"][0] and "바꿨지만" not in got["toasts"][0], name
        assert "다시 읽었으니" not in got["toasts"][0], name
    assert "모아서 한꺼번에" in approve["hold_conflict_reload_fails"]["toasts"][0]
    changed = approve["hold_predict_changed_reload_fails"]
    assert changed["posts"] == [] and len(changed["toasts"]) == 1 and "다시 읽었으니" not in changed["toasts"][0]
    assert "바꾸지 않았습니다" in changed["toasts"][0]


def test_closing_the_window_while_uploading_asks_first(node, tmp_path):
    """Gemini 2차 리뷰 — README 는 '올리는 중에 창을 닫으면 넣지 않은 묶음은 버립니다' 라고 했지만 닫을 때 버리는 코드도, 묻는 코드도
    없었다(올린 것은 서버에 묶음으로 남아 다음에 '그대로 넣기'·'버리기' 로 뜬다). 이제 넣는 중(`W.up.sending`)에만 브라우저가 한 번
    묻는다 — 고른 채 기다리는 중이나 넣기 칸이 빈 때는 묻지 않는다. 처리기가 창에 걸려 있는지도 글자로 본다."""
    work = (WEB / "work.js").read_text(encoding="utf-8")
    assert 'window.addEventListener("beforeunload", workLeaving);' in work.splitlines()
    script = "\n".join([
        "let W;",
        js_function(work, "workLeaving"),
        "const ask = (up) => { W = { up }; const e = { prevented: false, returnValue: undefined,",
        "  preventDefault() { this.prevented = true; } }; workLeaving(e); return [e.prevented, e.returnValue === ''];",
        "};",
        "console.log(JSON.stringify([ask({ sending: true }), ask({ sending: false }), ask(null)]));",
    ])
    assert run_node(node, script, tmp_path) == [[True, True], [False, False], [False, False]]
