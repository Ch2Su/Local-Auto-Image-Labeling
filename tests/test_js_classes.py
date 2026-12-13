"""검수 화면의 클래스 칸 (2026-12-03 사용자 요청 — 잘못 더한 빈 클래스 지우기, 가려진 박스는 클래스 표시에서 빼기).

app.js 의 `classRowInfo`(줄마다 현재·전체 수와 지우기 단추의 상태)·`renderClassList`(가짜 마디)·`removeClass`(서버·묻기·다시 받기는
대역)를 글자로 떼어 node 로 **그대로** 돌린다. 덮는 몫은 진짜 `maskCover`(서버 `masks.covered` 와 같은 식 — test_js_parity.py)다.

- '현재' 는 이 이미지의 박스 가운데 가릴 영역이 반 이상 덮지 않은 것, 덮인 것은 `hidden`(줄의 title 에만). '전체' 는 서버가 이미 뺀
  `total`, 뺀 수는 `masked`.
- 지우기 단추는 서버가 `class_locked` 를 줄 때만(옛 서버면 안 그린다), 잠긴 클래스(설정 파일·class_map)에는 안 그린다. 맨 끝이 아니거나
  박스가 있으면(가려진 박스·저장 전 박스 포함) 흐린 단추이고 누르면 까닭만 알린다.
- 지우기는 저장 먼저 → 미리 보기(dry_run)로 변경 이력 줄 수 → 묻기 → 지우기 → 상태 다시 받기(필터에 있던 번호면 목록도).
- 2026-12-04 코드 리뷰: 도는 동안 다시 누른 지우기는 버린다(묻기 창이 두 번 뜨지 않게). 지운 뒤 상태 다시 받기가 실패해도 지우기는 된
  것이라 가진 목록으로 그리고 따로 알린다. 서버의 warning(classes.txt 를 못 씀)도 알린다. 왼쪽 필터 칸(`renderClassFilter`)의 수는
  가려진 박스도 센다 — 필터는 DB 의 박스로 고른다.
- 다시 리뷰(같은 날): 없어진 번호는 받아 둔 목록의 조건(`S.listAt`)에서도 뺀다(`dropGoneClasses`) — 남기면 목록 다시 받기가 실패해
  칸을 그 조건으로 되돌릴 때 필터에 되살아났다(그 장면은 진짜 `reloadList`·`setListControls`·`setFilters` 로 — `build_listat`).
- 세 번째 리뷰(같은 날): `dropGoneClasses` 는 지금 고른 클래스도 목록 안으로 당기고, `S.classes` 를 서버의 목록으로 바꾸는 세 곳
  (loadState·지우기·더하기)이 그리기 전에 부른다(진짜 loadState·더하기 처리기로 — `build_gone`).
- 독립 검증 V7(같은 날 — `build_stale`): 상태 받기(`loadState`)는 마지막에 건 것의 답만 쓰고, 더하기·지우기도 그 번호(`S.stateSeq`)를
  올린다 — 늦게 온 옛 답이 방금 더한 클래스를 빼고 고른 클래스를 앞 번호로 당겼다. 없어진 번호는 길이뿐 아니라 이름으로도 본다(다른
  탭이 지운 번호를 새 클래스가 이어받는다). 필터에서 뺐으면 요약을 고치고 알리되 목록은 다시 받지 않는다. 고른 박스가 목록 밖 번호면
  고른 클래스를 따라가지 않는다(`selectBox`).
- 그 검증(같은 날 — 8c34aa0 검증 C3·C4): 지우기는 새 목록을 바로 그린다 — 다시 받기에 그리기를 맡기면 그 답이 그새 건 다른 받기에 밀려
  버려지고 그 받기가 실패했을 때 지운 클래스가 칸에 남았다. 고른 번호가 그대로이고 이름만 바뀌었으면 '없어졌다' 가 아니라 '이름이
  바뀌었다' 로 알린다(필터 글도 '지워졌거나 이름이 바뀐').
- 2026-12-05 5935117 독립 검증 store-6(`build_adopt`): 클래스 더하기는 서버가 409 와 `adopt`(새 번호를 이미 쓰는 목록 밖 번호의 박스)를
  주면 그 수를 들어 묻고, 예면 그 409 의 번호별 수({"<번호>": n})를 adopt 에 실어 다시 보내며, 다시 보낸 것도 409 adopt 면 새 수로
  다시 묻는다(0937f1a 독립 재검증 ce-2) — 아니오면 아무것도 바꾸지 않는다. 처리기 몸통은 `addClass` 로 뺐다(`add_class_handler` 가
  그 함수와 단추에 잇는 줄을 뗀다). 더하기가 도는 동안 다시 누른 단추·Enter 는 버린다(`S.classAdding` — `build_add_twice`, Enter
  처리기는 `add_class_keys` 가 `ADD_KEYS` 줄부터 뗀다, ce-3).
이름·모양을 바꾸면 PARTS·CONSTS·LISTAT_PARTS·GONE_PARTS·STALE_PARTS·ADOPT_PARTS·ADD_KEYS 도 맞출 것.
"""

from __future__ import annotations

import json
import re

import pytest

from helpers import WEB, run_node
from test_js_parity import find_node, js_const, js_function

CONSTS = ("maskFromXyxy", "maskToXyxy", "MASK_DROP")
PARTS = ("ptsBox", "polyMask", "maskFromWire", "maskCover", "maskSlabs", "classRowInfo", "renderClassList", "removeClass",
         "removeClassNow", "renderClassFilter", "dropGoneClasses", "classGone")
# 받아 둔 목록의 조건(S.listAt) 장면 — 목록 칸을 되돌리는 진짜 reloadList·setListControls·setFilters 까지
LISTAT_PARTS = ("dropGoneClasses", "classGone", "filterState", "setFilters", "listControls", "setListControls", "reloadList",
                "removeClass", "removeClassNow")

CLASSES = ["person", "bicycle", "car", "oops"]
CAR = 2
# 화면의 박스는 {cls, cx, cy, w, h}. 가릴 영역(왼쪽 반)이 첫 car 를 다 덮고 둘째 car 는 안 덮는다
LEFT = [0.0, 0.0, 0.5, 1.0]
BOXES = [
    {"cls": CAR, "cx": 0.25, "cy": 0.5, "w": 0.2, "h": 0.2},
    {"cls": CAR, "cx": 0.75, "cy": 0.5, "w": 0.2, "h": 0.2},
    {"cls": 0, "cx": 0.55, "cy": 0.5, "w": 0.2, "h": 0.2},             # 4분의 1만 덮였다 — 남는다
    {"cls": 7, "cx": 0.75, "cy": 0.2, "w": 0.1, "h": 0.1},             # 목록 밖 번호(지운 클래스 등) — 세지 않는다
]
COUNTS = [{"total": 3, "approved": 3}, {"total": 0}, {"total": 4, "approved": 1, "pending": 3, "masked": 2}, {"total": 0}]

ROWS = {                                    # classRowInfo(classes, classBoxes, boxes, masks, locked)
    "plain": [CLASSES, COUNTS, BOXES, [LEFT], [0, 1, 2]],
    "no_masks": [CLASSES, COUNTS, BOXES, [], [0, 1, 2]],
    "old_server": [CLASSES, COUNTS, BOXES, [LEFT], None],
    "middle_open": [CLASSES, COUNTS, BOXES, [LEFT], [0]],
    "last_has_saved": [CLASSES, [*COUNTS[:3], {"total": 2, "trashed": 2}], [], [], [0, 1, 2]],
    "last_masked_only": [CLASSES, [*COUNTS[:3], {"total": 0, "masked": 1}], [], [], [0, 1, 2]],
    "last_unsaved": [CLASSES, COUNTS, [{"cls": 3, "cx": 0.25, "cy": 0.5, "w": 0.2, "h": 0.2}], [LEFT], [0, 1, 2]],
    "last_locked": [CLASSES, COUNTS, [], [], [0, 1, 2, 3]],
}

# removeClass 장면 — 대역의 답: save(저장 성공), dry(미리 보기 응답 또는 오류 글), yes(묻기에 답), real(지우기 응답 또는 오류 글)
FLOWS = {
    "ok": {"save": True, "dry": {"history": 0}, "yes": True, "real": {"classes": CLASSES[:3]}, "cur": 3, "filter": []},
    "history": {"save": True, "dry": {"history": 1234}, "yes": True, "real": {"classes": CLASSES[:3]}, "cur": 1,
                "filter": [3, 0]},
    "save_fails": {"save": False, "dry": {"history": 0}, "yes": True, "real": {"classes": CLASSES[:3]}, "cur": 3,
                   "filter": []},
    "dry_fails": {"save": True, "dry": "클래스 4번이 없습니다", "yes": True, "real": {"classes": CLASSES[:3]}, "cur": 3,
                  "filter": []},
    "declined": {"save": True, "dry": {"history": 2}, "yes": False, "real": {"classes": CLASSES[:3]}, "cur": 3,
                 "filter": []},
    "refused": {"save": True, "dry": {"history": 0}, "yes": True, "real": "'oops' 박스가 1개 있습니다", "cur": 3,
                "filter": [3]},
    # 2026-12-04 — 서버는 지웠는데 classes.txt 를 못 썼다 / 지운 뒤 상태 다시 받기가 실패했다
    "warning": {"save": True, "dry": {"history": 0}, "yes": True,
                "real": {"classes": CLASSES[:3], "warning": "classes.txt 을 쓰지 못했습니다"}, "cur": 1, "filter": []},
    "reload_fails": {"save": True, "dry": {"history": 0}, "yes": True, "real": {"classes": CLASSES[:3]}, "cur": 3,
                     "filter": [3, 0], "reload": "Failed to fetch"},
}


def build(app: str) -> str:
    return "\n".join([
        "let S = null, calls = [];",
        "const log = (...a) => calls.push(a);",
        "const toast = (m, err) => log('toast', m, !!err);",
        "const classColor = (i) => '#c' + i;",
        "const setClass = (i) => log('setClass', i);",
        # 가짜 마디 — innerHTML 에 든 class 이름만 querySelector 가 찾는다
        "function node(tag) {",
        "  const kids = {}, props = {};",
        "  const n = { tag, className: '', title: '', onclick: null, children: [], attrs: {}, dataset: {},",
        "    style: { setProperty(k, v) { props[k] = v; } },",
        "    props, appendChild(c) { this.children.push(c); }, append(...cs) { this.children.push(...cs); },",
        "    setAttribute(k, v) { this.attrs[k] = v; },",
        "    querySelector(sel) {",
        "      const cls = sel.replace(/^\\./, '');",
        "      if (!new RegExp('class=\"' + cls + '[\" ]').test(this._html || '')) return null;",
        "      return kids[sel] || (kids[sel] = node(sel));",
        "    } };",
        # innerHTML = '' 은 진짜처럼 자식을 비운다(다시 그린 목록만 남게)
        "  Object.defineProperty(n, 'innerHTML', { get() { return this._html || ''; },",
        "    set(v) { this._html = v; if (v === '') this.children.length = 0; } });",
        "  return n;",
        "}",
        "let UL = node('ul'), PANEL = node('div');",
        "const $ = (sel) => sel === '#class-list' ? UL : sel === '#cf-panel' ? PANEL : null;",
        "const document = { createElement: (t) => node(t), createTextNode: (text) => ({ text }) };",
        "const syncClassFilter = () => log('syncClassFilter');",
        "let ANS = null;",
        "const saveBeforeLeaving = async () => {",
        "  log('save');",
        "  if (ANS.save === 'throw') throw new Error('저장 중 오류');",
        "  return ANS.save;",
        "};",
        "const confirm = (m) => { log('confirm', m); return ANS.yes; };",
        "const loadState = async (o) => { log('loadState', o); if (ANS.reload) throw new Error(ANS.reload); };",
        "const reloadList = () => log('reloadList');",
        "const api = async (url, o) => {",
        "  log('api', url, o.method, o.body);",
        "  const r = o.body.dry_run ? ANS.dry : ANS.real;",
        "  if (typeof r === 'string') throw new Error(r);",
        "  return r;",
        "};",
        *(js_const(app, name) for name in CONSTS),
        *(js_function(app, name) for name in PARTS),
        "const ROWS = " + json.dumps(ROWS) + ";",
        "const FLOWS = " + json.dumps(FLOWS) + ";",
        "const out = { rows: {}, flows: {} };",
        "for (const [name, [classes, counts, boxes, masks, locked]] of Object.entries(ROWS)) {",
        "  out.rows[name] = classRowInfo(classes, counts, boxes, masks.map(maskFromXyxy), locked && new Set(locked));",
        "}",
        # 그리기 — 지금 이미지와 상태를 S 로 두고 줄을 그린 뒤, 단추를 누른다
        "S = { classes: ROWS.plain[0], classBoxes: ROWS.plain[1], boxes: ROWS.plain[2], masks: [maskFromXyxy(ROWS.plain[3][0])],",
        "      classLocked: new Set([0, 1, 2]), curClass: 2, filterClasses: new Set([2]), filterEmpty: false };",
        "renderClassList();",
        "const RENDERED = [...UL.children];",
        "const realRemove = removeClass;",
        "out.render = RENDERED.map((li) => {",
        "  const del = li.querySelector('.cls-del');",
        "  return { cls: li.className, title: li.title, html: li.innerHTML, nm: li.querySelector('.nm').textContent, bar: li.props['--bar'],",
        "           del: del && { title: del.title, disabled: del.attrs['aria-disabled'] } };",
        "});",
        # 왼쪽 필터 칸 — 줄마다 [칸, 이름 글, 수]
        "const filterRows = () => PANEL.children.filter((r) => r.tag === 'label' && r.children[0].dataset.cls !== undefined)",
        "  .map((r) => ({ name: r.children[1].text, n: r.children[2].textContent, title: r.children[2].title,",
        "                 checked: r.children[0].checked }));",
        "renderClassFilter();",
        "out.filter = filterRows();",
        "const fresh = (f) => ({ classes: [...CLASSES_ALL], curClass: f.cur, filterClasses: new Set(f.filter), filterEmpty: false,",
        "                        classBoxes: ROWS.plain[1], boxes: [], masks: [], classLocked: new Set([0, 1, 2]) });",
        "(async () => {",
        "  for (const [name, f] of Object.entries(FLOWS)) {",
        "    ANS = f; calls = [];",
        "    S = fresh(f);",
        "    await realRemove(3);",
        "    out.flows[name] = { calls, classes: S.classes, cur: S.curClass, filter: [...S.filterClasses].sort(),",
        "                        list: UL.children.map((li) => li.querySelector('.nm').textContent),",
        "                        panel: filterRows().map((r) => r.name) };",
        "  }",
        # 빨리 두 번 누르기 — 첫 지우기가 저장을 기다리는 사이에 다시 누른다. 끝난 뒤에는 다시 누를 수 있다
        "  ANS = FLOWS.ok; calls = []; S = fresh(FLOWS.ok);",
        "  await Promise.all([realRemove(3), realRemove(3)]);",
        "  out.double = { calls: calls.map((c) => c[0]), removing: S.classRemoving };",
        "  calls = []; S.classes = [...CLASSES_ALL];",
        "  await realRemove(3);",
        "  out.again = calls.map((c) => c[0]);",
        # 도중에 예외가 나도 막아 둔 것은 풀린다
        "  ANS = { save: 'throw' }; calls = []; S = fresh(FLOWS.ok);",
        "  try { await realRemove(3); out.threw = null; } catch (err) { out.threw = err.message; }",
        "  out.afterThrow = { removing: S.classRemoving };",
        "  ANS = FLOWS.ok; calls = [];",
        "  await realRemove(3);",
        "  out.afterThrow.calls = calls.map((c) => c[0]);",
        # 단추 누르기 — 줄의 onclick 으로 가지 않고, 흐린 단추는 까닭만(저장에서 멈추는 대역으로)
        "  ANS = { save: false }; S = fresh(FLOWS.ok);",
        "  const clicks = [];",
        "  for (const li of RENDERED) {",
        "    const del = li.querySelector('.cls-del');",
        "    if (!del) continue;",
        "    calls = []; let stopped = 0, blurred = 0;",
        "    del.onclick({ stopPropagation() { stopped += 1; }, currentTarget: { blur() { blurred += 1; } } });",
        "    clicks.push({ calls: calls.map((c) => c[0]), stopped, blurred });",
        "  }",
        "  out.clicks = clicks;",
        "  console.log(JSON.stringify(out));",
        "})();",
    ]).replace("[...CLASSES_ALL]", json.dumps(CLASSES))


# 서버의 목록이 이 탭의 것보다 짧을 때(다른 탭의 × 등) — 진짜 loadState·클래스 더하기 처리기·dropGoneClasses 로
GONE_PARTS = ("loadState", "predictMenuText", "tilesTitle", "dropGoneClasses", "classGone", "noteGoneClasses", "loadFilterLists")
# 늦게 온 상태 받기의 답·지운 번호를 이어받은 새 클래스·고른 박스의 목록 밖 번호 (2026-12-04 독립 검증 V7)
STALE_PARTS = (*GONE_PARTS, "selectBox", "removeClass", "removeClassNow")
# 클래스 더하기의 몸통(2026-12-05 5935117 독립 검증 store-6 에 처리기에서 이름 있는 함수로 뺐다)과 단추에 잇는 줄
ADD_WIRE = '$("#btn-add-class").onclick = () => addClass();'


def add_class_handler(app: str) -> str:
    """클래스 더하기 단추 — `addClass` 와 단추에 잇는 줄(test_js_review_layout 도 이 함수를 본다)."""
    assert ADD_WIRE in app, "클래스 더하기 단추가 addClass 를 부르지 않는다"
    return js_function(app, "addClass") + "\n" + ADD_WIRE


def build_gone(app: str) -> str:
    """다른 탭이 클래스를 지워 서버의 목록이 줄었다 — 이 탭은 다섯 개를 들고 4·0 번으로 걸러 받았다. 상태 다시 받기(진짜 loadState —
    지금 고른 클래스가 4번 / 1번)와 클래스 더하기(진짜 처리기 — 서버는 줄어든 목록 뒤에 새 클래스를 붙여 돌려준다), 목록이 다 빈 때."""
    five = [*CLASSES, "extra"]
    return "\n".join([
        "let S = null, calls = [], ANS = null;",
        "const log = (...a) => calls.push(a);",
        "const EL = {};",
        "const $ = (sel) => EL[sel] || (EL[sel] = { value: '', innerHTML: '', title: '', disabled: false, textContent: '' });",
        "const api = async (url) => { log('api', url); return ANS[url]; };",
        # 그릴 때의 고른 클래스·필터를 적는다 — 고른 줄을 맞게 그렸나
        "const renderClassList = () => log('renderClassList', S.curClass);",
        "const renderClassFilter = () => log('renderClassFilter', S.curClass, [...S.filterClasses]);",
        "const renderFilterSummary = () => log('renderFilterSummary', [...S.filterClasses]);",
        "const watchJob = () => {}, noteQueue = () => {}, queuePollNext = () => {}, noteDequeued = () => {};     // 작업 대기열 (test_job_queue)",
        "const toast = (m, err) => log('toast', m, !!err);",
        "const setClass = (i) => { log('setClass', i); S.curClass = i; };",
        "const openAddRow = (kind, open) => log('openAddRow', kind, open);",
        *(js_function(app, name) for name in GONE_PARTS),
        add_class_handler(app),
        "const fresh = (cur) => ({ classes: " + json.dumps(five) + ", curClass: cur, filterClasses: new Set([4, 0]),",
        "                          listAt: { status: 'all', classes: [4, 0] }, jobPoll: null, stateSeq: 0 });",
        "const snap = () => ({ cur: S.curClass, filter: [...S.filterClasses].sort(), listAt: [...S.listAt.classes].sort(),",
        "                      calls: calls.map((c) => [...c]) });",
        "const out = {};",
        "(async () => {",
        "  ANS = { '/api/state': { classes: " + json.dumps(CLASSES[:3]) + ", counts: {}, class_boxes: [] } };",
        "  for (const cur of [4, 1]) {",
        "    S = fresh(cur); calls = [];",
        "    await loadState({ lists: false });",
        "    out['load' + cur] = snap();",
        "  }",
        # 더한 뒤 상태를 다시 받는다(그 전에 건 상태 받기의 답은 버린다 — build_stale)
        "  ANS = { '/api/classes': { classes: " + json.dumps([*CLASSES[:3], "new"]) + ", index: 3 },",
        "          '/api/state': { classes: " + json.dumps([*CLASSES[:3], "new"]) + ", counts: {}, class_boxes: [] } };",
        "  S = fresh(4); calls = []; $('#new-class').value = 'new';",
        "  await EL['#btn-add-class'].onclick();",
        "  out.add = snap();",
        "  S = fresh(2); calls = []; S.classes = []; dropGoneClasses();",
        "  out.empty = snap();",
        "  console.log(JSON.stringify(out));",
        "})();",
    ])


def build_stale(app: str) -> str:
    """상태 받기(진짜 loadState)의 답을 테스트가 정한 때에 준다(먼저 건 것부터 pending 에). 클래스 더하기는 진짜 처리기 — 서버 답은 ANS.
    장면: 상태 받기가 도는 사이 더하기 · 버린 답에서도 필터 칸 목록은 받기 · 다른 탭이 지운 번호를 새 클래스가 이어받음(상태 받기·
    더하기) · 이 탭이 아직 모르던 클래스(데이터 점검이 건 필터) · 목록 밖 번호의 박스 고르기 · 지우기의 다시 받기가 밀려 버려지고 그
    다른 받기는 실패(진짜 removeClass — 그린 목록은 DRAWN)."""
    four = json.dumps(CLASSES)
    three = json.dumps(CLASSES[:3])
    five = json.dumps([*CLASSES, "bus2"])
    renamed = json.dumps([*CLASSES[:3], "truck2"])
    return "\n".join([
        "let S = null, calls = [], pending = [], fails = [], ANS = {}, DRAWN = [];",
        "const log = (...a) => calls.push(a);",
        "const EL = {};",
        "const $ = (sel) => EL[sel] || (EL[sel] = { value: '', innerHTML: '', title: '', disabled: false, textContent: '' });",
        "const api = (url) => { log('api', url);",
        "  return url === '/api/state' ? new Promise((ok, no) => { pending.push(ok); fails.push(no); }) : Promise.resolve(ANS[url]); };",
        # 그린 목록(클래스 칸·필터 칸이 어느 S.classes 로 그려졌나)
        "const renderClassList = () => { log('renderClassList', S.curClass); DRAWN.push(['list', [...S.classes]]); };",
        "const renderClassFilter = () => { log('renderClassFilter', S.curClass, [...S.filterClasses]);",
        "  DRAWN.push(['filter', [...S.classes]]); };",
        "const saveBeforeLeaving = async () => true, confirm = () => true;",
        "const renderFilterSummary = () => log('renderFilterSummary', [...S.filterClasses]);",
        "const renderBoxList = () => {}, draw = () => {}, watchJob = () => {}, openAddRow = () => {};",
        "const noteQueue = () => {}, queuePollNext = () => {}, noteDequeued = () => {};",
        "const toast = (m, err) => log('toast', m, !!err);",
        "const setClass = (i) => { log('setClass', i); S.curClass = i; };",
        "const listed = (name) => () => log('list', name);",
        "const loadCameras = listed('cameras'), loadDomains = listed('domains'), loadSplits = listed('splits'),",
        "      loadTags = listed('tags'), loadWorks = listed('works');",
        # 목록을 다시 받는 길 — 불리면 안 된다(보던 자리를 지킨다)
        "const reloadList = () => log('reloadList'), loadImageList = () => log('loadImageList'), refreshList = () => log('refreshList');",
        *(js_function(app, name) for name in STALE_PARTS),
        add_class_handler(app),
        "const state = (classes) => ({ classes, counts: {}, class_boxes: [] });",
        "const fresh = (classes, cur, filter) => ({ classes: [...classes], curClass: cur, filterClasses: new Set(filter),",
        "  listAt: { status: 'all', classes: [...filter] }, jobPoll: null, stateSeq: 0, boxes: [] });",
        "const tick = () => new Promise((r) => setImmediate(r));",
        "const snap = () => ({ classes: [...S.classes], cur: S.curClass, filter: [...S.filterClasses].sort(),",
        "  listAt: [...S.listAt.classes].sort(), calls: calls.map((c) => [...c]) });",
        "const out = {};",
        "(async () => {",
        # 1. 자동 저장 뒤의 상태 받기가 도는 사이 'bus2' 를 더해 골랐다. 옛 답(넷)이 나중에 와도 버리고, 더한 뒤 다시 받은 답만 쓴다
        f"  S = fresh({four}, 1, []); calls = []; pending = [];",
        "  const a = loadState({ lists: false });",
        f"  ANS = {{ '/api/classes': {{ classes: {five}, index: 4 }} }}; $('#new-class').value = 'bus2';",
        "  await EL['#btn-add-class'].onclick();",
        "  out.added = { ...snap(), waiting: pending.length };",
        f"  pending[0](state({four})); await a; await tick();",
        "  out.stale = snap();",
        f"  pending[1](state({five})); await tick();",
        "  out.fresh = snap();",
        # 2. 버린 답이어도 필터 칸의 장수 목록은 받는다(그 요청은 상태와 따로다)
        f"  S = fresh({four}, 1, []); calls = []; pending = [];",
        "  const b = loadState();",
        "  S.stateSeq += 1;                                           // 그사이 클래스를 더하거나 지웠다",
        f"  pending[0](state({four})); await b;",
        "  out.stale_lists = { lists: calls.filter((c) => c[0] === 'list').map((c) => c[1]),",
        "                      drawn: calls.some((c) => c[0] === 'renderClassList') };",
        # 3. 다른 탭이 'oops'(3)를 지우고 'truck2' 를 더했다 — 같은 번호, 다른 이름. 3번으로 걸러 받았고 3번을 골라 두었다
        f"  S = fresh({four}, 3, [3, 0]); calls = []; pending = [];",
        "  const c = loadState({ lists: false });",
        f"  pending[0](state({renamed})); await c;",
        "  out.renamed = snap();",
        # 3b. 그 번호를 쓰지 않았으면 조용히
        f"  S = fresh({four}, 1, [0]); calls = []; pending = [];",
        "  const c2 = loadState({ lists: false });",
        f"  pending[0](state({renamed})); await c2;",
        "  out.renamed_unused = snap();",
        # 4. 다른 탭이 'oops' 를 지운 뒤 이 탭이 'truck2' 를 더했다 — 서버는 3번을 준다
        f"  S = fresh({four}, 3, [3, 0]); calls = []; pending = [];",
        f"  ANS = {{ '/api/classes': {{ classes: {renamed}, index: 3 }} }}; $('#new-class').value = 'truck2';",
        "  await EL['#btn-add-class'].onclick();",
        f"  pending[0](state({renamed})); await tick();",
        "  out.add_renamed = snap();",
        # 5. 이 탭은 셋만 알고, 데이터 점검이 서버의 목록으로 3번 필터를 걸었다 — 넷을 받아도 그대로
        f"  S = fresh({json.dumps(CLASSES[:3])}, 0, [3]); calls = []; pending = [];",
        "  const d = loadState({ lists: false });",
        f"  pending[0](state({four})); await d;",
        "  out.newer = snap();",
        # 6. 목록 밖 번호(7·-1)의 박스를 골라도 고른 클래스는 그대로, 목록 안이면 따라간다
        f"  S = fresh({four}, 1, []); S.boxes = [{{ cls: 7 }}, {{ cls: 2 }}, {{ cls: -1 }}, {{ cls: 4 }}];",
        "  out.pick = [0, 1, 2, 3, -1].map((i) => { selectBox(i); return S.curClass; });",
        # 7. 'oops'(3)를 지웠다 — 지운 뒤의 상태 다시 받기가 도는 사이 자동 저장 뒤의 받기가 걸려 지우기의 답은 버려지고, 그 받기는 실패했다
        f"  S = fresh({four}, 1, [0]); calls = []; pending = []; fails = []; DRAWN = [];",
        f"  ANS = {{ '/api/classes/remove': {{ history: 0, classes: {three} }} }};",
        "  const rm = removeClass(3);",
        "  for (let i = 0; i < 50 && !pending.length; i++) await tick();",
        "  const other = loadState({ lists: false });",
        f"  pending[0](state({three})); await tick();",
        "  fails[1](new Error('Failed to fetch'));",
        "  let otherErr = null;",
        "  try { await other; } catch (err) { otherErr = err.message; }",
        "  await rm;",
        "  out.removed_superseded = { ...snap(), drawn: DRAWN, otherErr };",
        "  console.log(JSON.stringify(out));",
        "})().catch((err) => { console.error((err && err.stack) || err); process.exit(1); });",
    ])


def build_listat(app: str) -> str:
    """3·0 번으로 걸러 받은 목록에서 3번(맨 끝)을 지운 뒤 목록 다시 받기가 실패하는 장면 — 상태 다시 받기가 된 때와 실패한 때.
    loadState 대역은 진짜처럼 dropGoneClasses() 를 부른다(진짜가 그런지는 test_load_state_drops_gone_classes 가 글자로 본다)."""
    return "\n".join([
        "let S = null, calls = [], MODE = null;",
        "const log = (...a) => calls.push(a);",
        "const EL = {};",
        "const $ = (sel) => EL[sel] || (EL[sel] = { value: '', classList: { toggle() {} } });",
        "const tagFilter = null;",
        "const syncClassFilter = () => log('syncClassFilter');",
        "const renderWorkBar = () => {};",
        "const syncListControls = () => {};",
        "const renderClassList = () => log('renderClassList');",
        "const renderClassFilter = () => log('renderClassFilter');",
        "const toast = (m, err) => log('toast', m, !!err);",
        "const confirm = () => true;",
        "const saveBeforeLeaving = async () => true;",
        "const loadImage = async (id) => log('loadImage', id);",
        "const loadImageList = async () => { log('loadImageList'); throw new Error('Failed to fetch'); };",
        "const loadState = async () => {",
        "  log('loadState');",
        "  if (MODE === 'reload_fails') throw new Error('Failed to fetch');",
        "  dropGoneClasses();",
        "};",
        "const api = async (url, o) => o.body.dry_run ? { history: 0 } : { classes: " + json.dumps(CLASSES[:3]) + " };",
        *(js_function(app, name) for name in LISTAT_PARTS),
        "const out = {};",
        "(async () => {",
        "  for (const mode of ['reload_ok', 'reload_fails']) {",
        "    MODE = mode; calls = [];",
        "    S = { classes: " + json.dumps(CLASSES) + ", curClass: 3, filterClasses: new Set([3, 0]), filterEmpty: false,",
        "          filterCamera: '', filterDomain: '', filterSplit: '', filterWork: '', tagF: { inc: [], exc: [] }, images: [] };",
        "    $('#filter-status').value = 'all'; $('#filter-order').value = 'name'; $('#chunk-size').value = '100';",
        "    S.listAt = listControls();                       // 3·0 번으로 걸러 받은 목록",
        "    await removeClass(3);",
        "    await new Promise((r) => setTimeout(r, 20));     // 기다리지 않고 부른 reloadList 가 끝나게",
        "    out[mode] = { filter: [...S.filterClasses].sort(), listAt: [...S.listAt.classes].sort(),",
        "                  calls: calls.map((c) => c[0]), toasts: calls.filter((c) => c[0] === 'toast').map((c) => c[1]) };",
        "  }",
        "  console.log(JSON.stringify(out));",
        "})();",
    ])


# 클래스 더하기가 새 번호를 이미 쓰는 박스(서버의 409 adopt)를 묻는가 — 진짜 addClass·처리기 줄과 그 안에서 부르는 셋
ADOPT_PARTS = ("dropGoneClasses", "classGone", "noteGoneClasses")
ADOPT_DETAIL = "새 클래스의 번호를 이미 쓰는 박스가 2개 있습니다 — 더하면 그 박스가 'vest' 박스가 됩니다. 그 박스가 든 이미지 1장의 id: 7"
ADOPT = {"total": 2, "images": 1, "ids": [7], "boxes": [{"index": 4, "name": "vest", "n": 2}]}
ASKS = {"status": 409, "detail": ADOPT_DETAIL, "data": {"detail": ADOPT_DETAIL, "adopt": ADOPT}}
# 다시 보낸 요청에 서버가 다시 묻는다 — 확인한 뒤 그새 그 번호의 박스가 늘었다(2026-12-05 0937f1a 독립 재검증 ce-2)
AGAIN_DETAIL = ("확인한 뒤 그새 박스가 바뀌어 더하지 않았습니다(확인한 수: 번호 4 2개) — 새 클래스의 번호를 이미 쓰는 박스가 3개 "
                "있습니다 — 더하면 그 박스가 'vest' 박스가 됩니다")
AGAIN = {"total": 3, "images": 2, "ids": [7, 9], "boxes": [{"index": 4, "name": "vest", "n": 3}]}
ASKS_AGAIN = {"status": 409, "detail": AGAIN_DETAIL, "data": {"detail": AGAIN_DETAIL, "adopt": AGAIN}}
ADDED = {"classes": [*CLASSES, "vest"], "index": 4}
GAP = "클래스 번호(idx)에 빈 자리가 있습니다"
# 장면 — yes: 묻기에 답(목록이면 차례대로), answers: 서버 답(차례대로 — status 가 있으면 그 status·data 를 단 오류)
ADDS = {
    "declined": {"yes": False, "answers": [ASKS]},
    "accepted": {"yes": True, "answers": [ASKS, ADDED]},
    "plain": {"yes": True, "answers": [ADDED]},
    "other_409": {"yes": True, "answers": [{"status": 409, "detail": GAP, "data": {"detail": GAP}}]},
    "resend_fails": {"yes": True, "answers": [ASKS, {"status": 400, "detail": "클래스 이름이 비어 있습니다.",
                                                      "data": {"detail": "클래스 이름이 비어 있습니다."}}]},
    "re_asked": {"yes": [True, True], "answers": [ASKS, ASKS_AGAIN, ADDED]},
    "re_declined": {"yes": [True, False], "answers": [ASKS, ASKS_AGAIN]},
}


def build_adopt(app: str) -> str:
    """클래스 더하기(진짜 `addClass` — 단추의 처리기 줄로 부른다). 서버 답은 장면의 차례대로, 묻기는 장면의 yes(2026-12-05 5935117
    독립 검증 store-6)."""
    return "\n".join([
        "let S = null, calls = [], ANS = [], YES = false;",
        "const log = (...a) => calls.push(a);",
        "const EL = {};",
        "const $ = (sel) => EL[sel] || (EL[sel] = { value: '' });",
        "const api = async (url, o) => {",
        "  log('api', url, o.method, o.body);",
        "  const r = ANS.shift();",
        "  if (r && r.status) { const e = new Error(r.detail); e.status = r.status; e.data = r.data; throw e; }",
        "  return r;",
        "};",
        "const confirm = (m) => { log('confirm', m); return Array.isArray(YES) ? YES.shift() : YES; };",
        "const toast = (m, err) => log('toast', m, !!err);",
        "const setClass = (i) => { log('setClass', i); S.curClass = i; };",
        "const openAddRow = (kind, open) => log('openAddRow', kind, open);",
        "const renderClassFilter = () => log('renderClassFilter');",
        "const renderFilterSummary = () => log('renderFilterSummary');",
        "const loadState = async (o) => log('loadState', o);",
        *(js_function(app, name) for name in ADOPT_PARTS),
        add_class_handler(app),
        "const ADDS = " + json.dumps(ADDS) + ";",
        "const out = {};",
        "(async () => {",
        "  for (const [name, f] of Object.entries(ADDS)) {",
        "    S = { classes: " + json.dumps(CLASSES) + ", curClass: 1, filterClasses: new Set(), listAt: null, stateSeq: 0 };",
        "    calls = []; ANS = [...f.answers]; YES = Array.isArray(f.yes) ? [...f.yes] : f.yes; $('#new-class').value = ' vest ';",
        "    await EL['#btn-add-class'].onclick();",
        "    out[name] = { calls, classes: S.classes, cur: S.curClass, seq: S.stateSeq, typed: $('#new-class').value, left: ANS.length,",
        "                  adding: S.classAdding ?? null };",
        "  }",
        "  console.log(JSON.stringify(out));",
        "})().catch((err) => { console.error((err && err.stack) || err); process.exit(1); });",
    ])


# 클래스 칸의 Enter 처리기 — 단추를 누른다(그 처리기 줄부터 맨 왼쪽 '});' 까지 글자로)
ADD_KEYS = '$("#new-class").addEventListener("keydown", (e) => {'


def add_class_keys(app: str) -> str:
    assert ADD_KEYS in app, "클래스 칸의 Enter 처리기가 없다"
    start = app.index(ADD_KEYS)
    return app[start:app.index("\n});", start) + len("\n});")]


def build_add_twice(app: str) -> str:
    """클래스 더하기를 도는 동안 다시 누른다(2026-12-05 0937f1a 독립 재검증 ce-3) — 서버 답은 테스트가 놓아 줄 때까지 기다린다(PENDING).
    첫 POST 가 도는 사이 단추와 Enter, 묻기 창이 떠 있는 동안 단추와 Enter. 취소한 뒤·오류로 끝난 뒤에는 다시 누를 수 있다."""
    return "\n".join([
        "let S = null, calls = [], PENDING = [], YES = [], DURING = null;",
        "const log = (...a) => calls.push(a);",
        "const EL = {};",
        "const mk = () => ({ value: '', on: {}, addEventListener(t, f) { this.on[t] = f; }, click() { return this.onclick(); } });",
        "const $ = (sel) => EL[sel] || (EL[sel] = mk());",
        "const api = (url, o) => { log('api', url, o.method, o.body); return new Promise((ok, no) => PENDING.push({ ok, no })); };",
        "const confirm = (m) => { log('confirm', m); if (DURING) { const f = DURING; DURING = null; f(); } return YES.shift(); };",
        "const toast = (m, err) => log('toast', m, !!err);",
        "const setClass = (i) => { log('setClass', i); S.curClass = i; };",
        "const openAddRow = (kind, open) => log('openAddRow', kind, open);",
        "const renderClassFilter = () => log('renderClassFilter');",
        "const renderFilterSummary = () => log('renderFilterSummary');",
        "const loadState = async (o) => log('loadState', o);",
        *(js_function(app, name) for name in ADOPT_PARTS),
        add_class_handler(app),
        add_class_keys(app),
        f"const ASKS = {json.dumps(ASKS, ensure_ascii=False)}, ADDED = {json.dumps(ADDED)};",
        "const tick = async () => { for (let i = 0; i < 5; i++) await new Promise((r) => setTimeout(r, 0)); };",
        "const answer = (r) => { const p = PENDING.shift(); if (!p) return log('no-request');",
        "  if (r.status) { const e = new Error(r.detail); e.status = r.status; e.data = r.data; p.no(e); } else p.ok(r); };",
        "const press = () => EL['#btn-add-class'].onclick();",
        "const enter = () => EL['#new-class'].on.keydown({ key: 'Enter', isComposing: false, keyCode: 13 });",
        "const fresh = () => { S = { classes: " + json.dumps(CLASSES) + ", curClass: 1, filterClasses: new Set(), listAt: null,",
        "                            stateSeq: 0 }; calls = []; $('#new-class').value = ' vest '; };",
        "// 끝나지 않으면(옛 코드 — 둘째 요청이 첫 답을 가져가 다시 보내기가 답을 못 받는다) 그 결과만 틀린다",
        "const settle = (p) => Promise.race([p.then(() => 'done'), new Promise((r) => setTimeout(() => r('hung'), 500))]);",
        "(async () => {",
        "  const out = {};",
        "  fresh(); YES = [true];",
        "  const first = press();",
        "  await tick();",
        "  const again = press(); enter();                        // 첫 POST 가 도는 사이",
        "  await tick();",
        "  out.whilePosting = PENDING.length;",
        "  DURING = () => { press(); enter(); };                  // 묻기 창이 떠 있는 동안",
        "  answer(ASKS);",
        "  await tick();",
        "  out.afterAsk = PENDING.length;",
        "  while (PENDING.length) answer(ADDED);",
        "  out.first = await settle(first); out.again = await settle(again);",
        "  await tick();",
        "  out.double = { calls, adding: S.classAdding ?? null, classes: S.classes, typed: $('#new-class').value };",
        "  fresh(); YES = [false];                                // 취소 — 아무것도 바꾸지 않고 풀린다",
        "  const c1 = press(); await tick(); answer(ASKS);",
        "  out.c1 = await settle(c1);",
        "  out.cancelled = { calls, adding: S.classAdding ?? null, classes: S.classes, left: PENDING.length };",
        "  calls = []; YES = [true];                              // 그 뒤에는 다시 누를 수 있다 — Enter 로(처리기가 단추를 누른다)",
        "  enter(); await tick(); answer(ADDED); await tick();",
        "  out.afterCancel = { calls, adding: S.classAdding ?? null, classes: S.classes };",
        "  fresh(); YES = [];                                     // 오류로 끝나도 풀린다",
        "  const e1 = press(); await tick(); answer({ status: 400, detail: '클래스 이름이 비어 있습니다.', data: {} });",
        "  out.e1 = await settle(e1);",
        "  out.failed = { calls, adding: S.classAdding ?? null };",
        "  calls = [];",
        "  const e2 = press(); await tick(); answer(ADDED); out.e2 = await settle(e2);",
        "  out.afterFail = { calls: calls.map((c) => c[0]), adding: S.classAdding ?? null };",
        "  console.log(JSON.stringify(out));",
        "})().catch((err) => { console.error((err && err.stack) || err); process.exit(1); });",
    ])


@pytest.fixture(scope="module")
def node() -> str:
    found = find_node()
    if found is None:
        pytest.skip("node 가 없어 화면(JS) 쪽을 돌릴 수 없습니다")
    return found


@pytest.fixture(scope="module")
def got(node, tmp_path_factory) -> dict:
    app = (WEB / "app.js").read_text(encoding="utf-8")
    return run_node(node, build(app), tmp_path_factory.mktemp("classes"))


@pytest.fixture(scope="module")
def listat(node, tmp_path_factory) -> dict:
    app = (WEB / "app.js").read_text(encoding="utf-8")
    return run_node(node, build_listat(app), tmp_path_factory.mktemp("listat"))


@pytest.fixture(scope="module")
def gone(node, tmp_path_factory) -> dict:
    app = (WEB / "app.js").read_text(encoding="utf-8")
    return run_node(node, build_gone(app), tmp_path_factory.mktemp("gone"))


@pytest.fixture(scope="module")
def stale(node, tmp_path_factory) -> dict:
    app = (WEB / "app.js").read_text(encoding="utf-8")
    return run_node(node, build_stale(app), tmp_path_factory.mktemp("stale"))


@pytest.fixture(scope="module")
def adopt(node, tmp_path_factory) -> dict:
    app = (WEB / "app.js").read_text(encoding="utf-8")
    return run_node(node, build_adopt(app), tmp_path_factory.mktemp("adopt"))


@pytest.fixture(scope="module")
def twice(node, tmp_path_factory) -> dict:
    app = (WEB / "app.js").read_text(encoding="utf-8")
    return run_node(node, build_add_twice(app), tmp_path_factory.mktemp("twice"))


def toasts(r: dict) -> list:
    return [c[1] for c in r["calls"] if c[0] == "toast"]


def relisted(r: dict) -> list:
    return [c[0] for c in r["calls"] if c[0] in ("reloadList", "loadImageList", "refreshList")]


def row(got, name, i):
    return got["rows"][name][i]


def test_here_leaves_out_boxes_hidden_by_masks(got):
    car = row(got, "plain", CAR)
    assert (car["here"], car["hidden"]) == (1, 1)
    person = row(got, "plain", 0)
    assert (person["here"], person["hidden"]) == (1, 0)                # 4분의 1만 덮인 박스는 남는다
    assert [r["here"] + r["hidden"] for r in got["rows"]["plain"]] == [1, 0, 2, 0]   # 목록 밖 번호는 세지 않는다
    car = row(got, "no_masks", CAR)
    assert (car["here"], car["hidden"]) == (2, 0)


def test_total_is_what_the_server_sent(got):
    car = row(got, "plain", CAR)
    assert (car["total"], car["masked"]) == (4, 2)
    assert row(got, "plain", 1)["total"] == 0


def test_delete_button_state(got):
    rows = got["rows"]
    assert [r["del"] for r in rows["plain"][:3]] == [None, None, None]                # 잠긴 클래스에는 단추가 없다
    assert rows["plain"][3]["del"]["ok"] is True
    assert all(r["del"] is None for r in rows["old_server"])                           # 잠금 정보를 안 주는 옛 서버
    assert all(r["del"] is None for r in rows["last_locked"])
    mid = rows["middle_open"][1]["del"]
    assert mid["ok"] is False and "맨 끝" in mid["why"] and "'oops'" in mid["why"]
    for name, n in (("last_has_saved", 2), ("last_masked_only", 1), ("last_unsaved", 1)):
        d = rows[name][3]["del"]
        assert d["ok"] is False and f"{n}개" in d["why"], name                         # 휴지통·가려진 박스·저장 전 박스도 박스다


def test_rendered_rows(got):
    lis = got["render"]
    assert [li["nm"] for li in lis] == CLASSES
    assert [li["cls"] for li in lis] == ["", "", "active", ""]
    assert [li["del"] is not None for li in lis] == [False, False, False, True]
    assert lis[3]["del"]["disabled"] == "false" and "지우기" in lis[3]["del"]["title"]
    car = lis[CAR]
    assert '<span class="here">1</span>' in car["html"] and '<span class="cnt">4</span>' in car["html"]
    lines = car["title"].split("\n")
    assert lines[1] == "이 이미지: 1개 (가릴 영역에 가려 뺀 박스 1개 더)"
    assert lines[2] == "전체: 4개 (가릴 영역에 가려 뺀 박스 2개 더)"
    assert lis[0]["title"].split("\n")[1:3] == ["이 이미지: 1개", "전체: 3개"]
    assert car["bar"] == "100%" and lis[0]["bar"] == "75%"                            # 막대도 뺀 수로


def test_button_click_does_not_pick_the_class(got):
    (click,) = got["clicks"]
    assert click["stopped"] == 1 and click["blurred"] == 1                             # 줄의 클래스 고르기로 가지 않는다
    assert click["calls"][:1] == ["save"]                                              # 지우기로 갔다


# 지우기가 끝까지 간 때의 순서 — 새 목록을 바로 그리고(필터 칸을 그리면 syncClassFilter) 수치를 다시 받는다(2026-12-04 8c34aa0 검증 C3)
REMOVED = ["save", "api", "confirm", "api", "syncClassFilter", "loadState", "toast"]


def test_remove_flow(got):
    f = got["flows"]
    ok = f["ok"]
    names = [c[0] for c in ok["calls"]]
    assert names == REMOVED
    assert ok["calls"][1][1:] == ["/api/classes/remove", "POST", {"index": 3, "name": "oops", "dry_run": True}]
    assert ok["calls"][3][1:] == ["/api/classes/remove", "POST", {"index": 3, "name": "oops"}]
    assert ok["calls"][5][1] == {"lists": False}
    assert "변경 이력" not in ok["calls"][2][1] and "'oops' (4번)" in ok["calls"][2][1]
    assert (ok["classes"], ok["cur"]) == (CLASSES[:3], 2)                              # 지운 번호를 골라 두었으면 맨 끝으로
    assert ok["calls"][-1] == ["toast", "클래스 'oops' 을 지웠습니다", False]

    h = f["history"]
    assert "변경 이력 1,234줄" in h["calls"][2][1] and "4" in h["calls"][2][1]
    assert [c[0] for c in h["calls"]][-2:] == ["reloadList", "toast"]                  # 필터에 있던 번호 — 목록도 다시
    assert h["cur"] == 1

    assert [c[0] for c in f["save_fails"]["calls"]] == ["save"]                        # 저장이 안 되면 묻지도 않는다
    assert [c[0] for c in f["dry_fails"]["calls"]] == ["save", "api", "toast"]
    assert f["dry_fails"]["calls"][-1][2] is True
    assert [c[0] for c in f["declined"]["calls"]] == ["save", "api", "confirm"]
    assert f["declined"]["classes"] == CLASSES
    r = f["refused"]
    assert [c[0] for c in r["calls"]] == ["save", "api", "confirm", "api", "toast"]
    assert r["calls"][-1][2] is True and r["classes"] == CLASSES                       # 서버가 거절하면 화면 목록 그대로


def test_remove_reports_the_server_warning(got):
    """서버는 지웠는데 classes.txt 를 못 썼다(2026-12-04 코드 리뷰 — 전에는 500 이라 지운 것을 몰랐다)."""
    w = got["flows"]["warning"]
    assert [c[0] for c in w["calls"]] == REMOVED
    assert w["classes"] == CLASSES[:3]
    assert w["calls"][-1] == ["toast", "클래스 'oops' 을 지웠습니다 — classes.txt 을 쓰지 못했습니다", True]


def test_remove_survives_a_failed_reload(got):
    """지운 뒤 상태 다시 받기가 실패해도 지우기는 된 것이다 — '지우지 못했다' 로 알리지 않고, 가진 목록으로 그린다(받기 전에 — C3)."""
    r = got["flows"]["reload_fails"]
    names = [c[0] for c in r["calls"]]
    assert names[:6] == REMOVED[:6]                                                    # 필터 칸도 받기 전에 다시 그렸다
    assert names[-2:] == ["reloadList", "toast"]                                       # 필터에 있던 번호 — 목록도 다시
    msg, err = r["calls"][-1][1:]
    assert msg.startswith("클래스 'oops' 을 지웠습니다") and "Failed to fetch" in msg and err is True
    assert r["classes"] == CLASSES[:3] and r["cur"] == 2
    assert r["filter"] == [0]                                                          # 없어진 번호는 필터에서 뺐다
    assert r["list"] == CLASSES[:3] and r["panel"] == CLASSES[:3]


def test_removed_class_does_not_come_back_from_the_saved_list_filter(listat):
    """지운 번호가 받아 둔 목록의 조건(S.listAt)에 남으면, 목록 다시 받기가 실패해 칸을 그 조건으로 되돌릴 때 필터에 되살아났다 —
    클래스 필터는 AND 라 그 뒤 목록이 늘 비고, 그 번호를 이어받은 새 클래스가 골라진 채로 나온다(2026-12-04 다시 리뷰)."""
    for mode in ("reload_ok", "reload_fails"):
        r = listat[mode]
        assert "loadImageList" in r["calls"], mode                       # 진짜 reloadList 가 목록을 받으려다 실패했다
        assert any(t.startswith("목록을 받지 못했습니다") for t in r["toasts"]), mode
        assert (r["filter"], r["listAt"]) == ([0], [0]), (mode, r)


def test_load_state_drops_gone_classes():
    """위 장면의 loadState 대역은 dropGoneClasses() 를 부른다 — 진짜 loadState 도 그런가(글자로). 필터에서만 따로 지우는 옛 줄이
    다시 생기면 S.listAt 이 빠진다."""
    app = (WEB / "app.js").read_text(encoding="utf-8")
    body = js_function(app, "loadState")
    assert "dropGoneClasses(old)" in body and "S.filterClasses.delete" not in body
    assert "S.filterClasses.delete" not in js_function(app, "removeClassNow")


def test_a_shorter_server_list_drops_gone_classes_on_reload(gone):
    """다른 탭이 클래스를 지워 서버의 목록이 줄면(× ·PUT /api/classes·CLI) 상태 다시 받기(진짜 loadState)가 없어진 번호를 필터·받아
    둔 목록의 조건에서 빼고, 지금 고른 클래스도 목록 안으로 당긴다 — 전에는 고른 클래스가 없어진 번호에 남아 다음에 그린 박스가 그
    번호로 저장에서 400 이었다(2026-12-04 세 번째 리뷰). 클래스 칸은 당긴 뒤에 그린다(고른 줄이 맞게)."""
    r = gone["load4"]
    assert (r["cur"], r["filter"], r["listAt"]) == (2, [0], [0])
    assert ["renderClassList", 2] in r["calls"]                                       # 그릴 때 이미 당겼다
    (msg,) = toasts(r)                                                                 # 번호가 없어졌다 — 이름이 바뀐 것과 갈라 알린다
    assert "고른 클래스가 목록에서 없어졌습니다('extra' → 'car')" in msg and "이름이 바뀌었습니다" not in msg
    assert gone["load1"]["cur"] == 1                                                   # 목록 안의 번호는 그대로
    e = gone["empty"]
    assert (e["cur"], e["filter"], e["listAt"]) == (0, [], [])                         # 목록이 다 비어도 -1 이 아니다


def test_adding_a_class_drops_classes_another_tab_removed(gone):
    """클래스 더하기는 S.classes 를 서버의 목록으로 바꾸는 셋째 길이다 — 그새 다른 탭이 줄였으면 없어진 번호를 필터·받아 둔 목록의
    조건에서 뺀다(전에는 그 번호가 남아 AND 필터가 목록을 비웠다 — 2026-12-04 세 번째 리뷰). 새 클래스를 고르는 것은 그대로."""
    r = gone["add"]
    assert (r["filter"], r["listAt"]) == ([0], [0])
    assert ["renderClassFilter", 3, [0]] in r["calls"]                                # 필터 칸을 그릴 때 이미 빠졌다
    assert ["setClass", 3] in r["calls"] and r["cur"] == 3


def test_a_late_state_answer_does_not_undo_a_class_just_added(stale):
    """자동 저장 뒤의 상태 받기가 도는 사이 클래스를 더해 골랐다 — 전에는 늦게 온 옛 답(더하기 전 목록)이 새 클래스를 목록에서 빼고
    고른 클래스를 앞 번호로 당겼고, 다시 받은 답이 목록을 되돌려도 고른 클래스는 그대로라 다음 박스가 말없이 다른 클래스로 저장됐다
    (2026-12-04 독립 검증 V7). 이제 더하기가 상태 받기 번호를 올려 그 전에 건 답을 버리고, 상태를 다시 받는다."""
    bus2 = len(CLASSES)
    added = stale["added"]
    assert (added["classes"], added["cur"], added["waiting"]) == ([*CLASSES, "bus2"], bus2, 2)   # 옛 답 + 더한 뒤 다시 받기
    assert stale["stale"]["classes"] == [*CLASSES, "bus2"] and stale["stale"]["cur"] == bus2
    fresh = stale["fresh"]
    assert (fresh["classes"], fresh["cur"]) == ([*CLASSES, "bus2"], bus2)
    assert toasts(fresh) == []                                                         # 아무것도 없어지지 않았다


def test_a_dropped_state_answer_still_refreshes_the_filter_lists(stale):
    """버린 답이어도 필터 칸의 장수 목록 다섯은 받는다 — 그 요청은 상태와 따로라, 버리면 상태를 바꾼 뒤의 장수가 다음 받기까지 낡는다."""
    r = stale["stale_lists"]
    assert sorted(r["lists"]) == sorted(["cameras", "domains", "splits", "tags", "works"])
    assert r["drawn"] is False                                                         # 옛 답으로 클래스 칸을 그리지 않았다


def test_a_class_number_taken_over_by_a_new_class_counts_as_gone(stale):
    """다른 탭이 맨 끝 클래스를 지우고 새 클래스를 더하면 같은 번호를 이어받는다 — 길이만 보면 필터·받아 둔 목록의 조건·고른 클래스가
    말없이 새 클래스를 가리켰다(2026-12-04 독립 검증 V7). 이름이 바뀐 번호는 빼고, 필터 요약을 고치고, 알린다. 목록은 다시 받지 않는다
    (보던 자리를 지킨다 — '↻ 새로 고침')."""
    r = stale["renamed"]
    assert r["classes"] == [*CLASSES[:3], "truck2"]
    assert (r["filter"], r["listAt"], r["cur"]) == ([0], [0], 3)
    assert ["renderFilterSummary", [0]] in r["calls"]
    (msg,) = toasts(r)
    assert "'↻ 새로 고침'" in msg and "지워졌거나 이름이 바뀐 클래스를 클래스 필터에서 뺐습니다" in msg
    # 고른 번호는 그대로(3) — '없어졌다' 가 아니라 이름이 바뀌었다고 알린다(2026-12-04 8c34aa0 검증 C4 — 그 번호의 박스는 그대로다)
    assert "고른 클래스 번호의 이름이 바뀌었습니다('oops' → 'truck2'" in msg and "없어졌습니다" not in msg
    assert relisted(r) == []
    quiet = stale["renamed_unused"]                                                    # 그 번호를 안 썼으면 조용히
    assert (quiet["filter"], quiet["cur"], toasts(quiet)) == ([0], 1, [])
    assert not any(c[0] == "renderFilterSummary" for c in quiet["calls"])


def test_adding_a_class_onto_a_number_another_tab_freed_drops_it_from_the_filter(stale):
    """다른 탭이 지운 번호를 이 탭의 더하기가 이어받았다 — 그 번호로 걸러 둔 필터가 새 클래스(빈 클래스)를 고른 채 남았다. 빼고 알리고,
    고른 클래스는 새 클래스로 고른다(그건 알리지 않는다)."""
    r = stale["add_renamed"]
    assert (r["filter"], r["listAt"], r["cur"]) == ([0], [0], 3)
    assert ["renderFilterSummary", [0]] in r["calls"] and ["setClass", 3] in r["calls"]
    (msg,) = toasts(r)
    assert "'↻ 새로 고침'" in msg and "고른 클래스" not in msg
    assert relisted(r) == []


def test_a_class_this_tab_did_not_know_yet_stays_in_the_filter(stale):
    """데이터 점검은 서버의 목록으로 필터를 건다 — 이 탭이 아직 모르던 번호는 이름을 견줄 수 없으니 그대로 둔다."""
    r = stale["newer"]
    assert (r["filter"], r["listAt"], toasts(r)) == ([3], [3], [])


def test_picking_a_box_with_an_unknown_class_keeps_the_picked_class(stale):
    """고른 박스의 클래스를 새 박스가 받는다 — 목록 밖 번호(그새 지운 클래스·손상된 번호)면 따라가지 않는다. 따라가면 다음 박스가
    그 번호로 저장에서 400 이었다(2026-12-04 독립 검증 V7)."""
    assert stale["pick"] == [1, 2, 2, 2, 2]


def test_removing_draws_the_new_list_even_when_its_reload_is_dropped(stale):
    """지운 뒤의 상태 다시 받기는 그새 건 다른 받기(자동 저장 뒤)에 밀려 버려질 수 있다 — 전에는 그 받기에 클래스 칸·필터 칸 그리기를
    맡겨, 그 다른 받기마저 실패하면 아무도 그리지 않아 지운 클래스가 칸에 남았다(누르면 그 번호를 골라 다음 박스가 400 — 2026-12-04
    8c34aa0 검증 C3). 이제 지우기가 새 목록을 바로 그린다. 지우기는 된 것이니 알림은 그대로다."""
    r = stale["removed_superseded"]
    assert r["otherErr"] == "Failed to fetch"                                          # 장면이 그대로 만들어졌다
    assert r["classes"] == CLASSES[:3] and (r["cur"], r["filter"]) == (1, [0])
    assert ["list", CLASSES[:3]] in r["drawn"] and ["filter", CLASSES[:3]] in r["drawn"]
    assert toasts(r) == ["클래스 'oops' 을 지웠습니다"]


def test_every_server_class_list_drops_gone_classes_before_drawing():
    """S.classes 를 서버의 목록으로 바꾸는 곳(loadState·클래스 지우기·클래스 더하기)은 그 뒤 그리기 전에 dropGoneClasses() 를 부른다 —
    클래스 더하기가 빠져 있었고 loadState 는 클래스 칸을 먼저 그렸다(2026-12-04 세 번째 리뷰). 새 길을 만들면 같이."""
    app = (WEB / "app.js").read_text(encoding="utf-8")
    sites = [m.start() for m in re.finditer(r"^\s*S\.classes = ", app, re.M)]
    assert len(sites) == 3, len(sites)
    for at in sites:
        rest = app[at:]
        span = rest[:re.search(r"^}", rest, re.M).start()]                              # 그 함수·처리기의 끝까지
        assert "dropGoneClasses(old)" in span, span[:200]                               # 바꾸기 전 목록과 이름으로도 견준다
        before = span[:span.index("dropGoneClasses(old)")]
        assert "renderClassList();" not in before and "renderClassFilter();" not in before, before
        # 바로 앞 줄들: 바꾸기 전 목록을 쥐고, 상태 받기 번호를 올리거나(더하기·지우기) 그 번호가 마지막 것인지 봤다(loadState) —
        # 그래야 그 전에 건 상태 받기의 늦은 답이 이 목록을 덮지 않는다(2026-12-04 독립 검증 V7)
        head = app[app.rfind("\n", 0, max(0, at - 400)):at]
        assert "const old = S.classes;" in head, head
        assert "S.stateSeq += 1;" in head or "if (seq !== S.stateSeq)" in head, head


# 더하기가 끝까지 간 때의 순서(서버 답 뒤) — 필터 칸을 그리고, 새 클래스를 고르고, 칸을 닫고, 수치를 다시 받는다
ADD_DONE = ["renderClassFilter", "setClass", "openAddRow", "loadState"]


def test_adding_a_class_asks_before_it_takes_boxes_past_the_list(adopt):
    """서버가 409 와 adopt(새 번호를 이미 쓰는 목록 밖 번호의 박스 — 앱 밖에서 쓴 줄·이름을 잃은 클래스)를 주면 그 수를 들어 묻고, 예면
    본 번호별 수({"4": 2})를 adopt 로 실어 다시 보낸다(2026-12-05 0937f1a 독립 재검증 ce-2 — 전에는 adopt: true 하나라 확인한 뒤 그새 생긴
    박스까지 넘어갔다). 아니오면 아무것도 바꾸지 않는다 — 친 이름도 그대로 둔다(2026-12-05 5935117 독립 검증 store-6: 전에는 서버가
    묻지 않고 새 클래스에 그 박스를 넘겼다). 다른 409·400 은 전처럼 알리기만 한다."""
    d = adopt["declined"]
    assert [c[0] for c in d["calls"]] == ["api", "confirm"], d["calls"]
    assert d["calls"][0][1:] == ["/api/classes", "POST", {"name": "vest"}]
    ask = d["calls"][1][1]
    assert ask.startswith(ADOPT_DETAIL) and "그 박스 2개를 'vest' 박스로 두고 더할까요?" in ask and "아무것도 바꾸지 않습니다" in ask, ask
    assert (d["classes"], d["cur"], d["seq"], d["typed"], d["left"]) == (CLASSES, 1, 0, " vest ", 0)

    a = adopt["accepted"]
    assert [c[0] for c in a["calls"]] == ["api", "confirm", "api", *ADD_DONE], a["calls"]
    assert a["calls"][2][1:] == ["/api/classes", "POST", {"name": "vest", "adopt": {"4": 2}}]
    assert (a["classes"], a["cur"], a["seq"], a["typed"], a["left"]) == ([*CLASSES, "vest"], 4, 1, "", 0)

    # 다시 보낸 것도 409 adopt — 그새 박스가 바뀌었다. 새 수로 다시 묻고, 예면 새 수를 싣는다(ce-2)
    q = adopt["re_asked"]
    assert [c[0] for c in q["calls"]] == ["api", "confirm", "api", "confirm", "api", *ADD_DONE], q["calls"]
    assert q["calls"][2][1:] == ["/api/classes", "POST", {"name": "vest", "adopt": {"4": 2}}]
    again = q["calls"][3][1]
    assert again.startswith(AGAIN_DETAIL) and "그 박스 3개를 'vest' 박스로 두고 더할까요?" in again, again
    assert q["calls"][4][1:] == ["/api/classes", "POST", {"name": "vest", "adopt": {"4": 3}}]
    assert (q["classes"], q["cur"], q["typed"], q["left"]) == ([*CLASSES, "vest"], 4, "", 0)
    n = adopt["re_declined"]                                                           # 다시 물었을 때 취소 — 아무것도 안 바꾼다
    assert [c[0] for c in n["calls"]] == ["api", "confirm", "api", "confirm"], n["calls"]
    assert (n["classes"], n["cur"], n["seq"], n["typed"], n["left"]) == (CLASSES, 1, 0, " vest ", 0)

    p = adopt["plain"]                                                                 # 막을 박스가 없으면 묻지 않는다
    assert [c[0] for c in p["calls"]] == ["api", *ADD_DONE] and p["classes"] == [*CLASSES, "vest"], p["calls"]

    o = adopt["other_409"]                                                             # adopt 가 없는 409 — 알리기만
    assert [c[0] for c in o["calls"]] == ["api", "toast"] and o["calls"][-1][1:] == [GAP, True], o["calls"]
    assert (o["classes"], o["typed"]) == (CLASSES, " vest ")

    f = adopt["resend_fails"]                                                          # 다시 보낸 것이 막혔다 — 알리고 그대로
    assert [c[0] for c in f["calls"]] == ["api", "confirm", "api", "toast"], f["calls"]
    assert f["calls"][-1][1:] == ["클래스 이름이 비어 있습니다.", True] and f["classes"] == CLASSES
    # 어느 끝(더함·취소·오류)이든 도는 중 표시가 풀린다(ce-3 — S.classAdding)
    assert all(r["adding"] is False for r in adopt.values()), {k: r["adding"] for k, r in adopt.items()}


def test_adding_a_class_ignores_presses_while_it_runs(twice):
    """더하기가 도는 동안(첫 POST 를 기다리는 사이, 묻기 창이 떠 있는 동안) 다시 누른 단추·Enter 는 버린다 — 전에는 POST 가 도는 사이 한
    번 더 누르면 POST 가 둘 나가고 묻기 창이 두 번 떴으며, 둘 다 예면 다시 보내기도 두 번 나갔다(2026-12-05 0937f1a 독립 재검증 ce-3 —
    클래스 지우기의 S.classRemoving 과 같은 막이가 더하기에는 없었다). 취소·오류로 끝나도 풀려 다시 누를 수 있다."""
    assert (twice["whilePosting"], twice["afterAsk"]) == (1, 1), twice                 # 도는 동안 요청은 늘 하나
    assert (twice["first"], twice["again"]) == ("done", "done"), twice
    d = twice["double"]
    assert [c[0] for c in d["calls"]] == ["api", "confirm", "api", *ADD_DONE], d["calls"]
    assert d["calls"][0][1:] == ["/api/classes", "POST", {"name": "vest"}]
    assert d["calls"][2][1:] == ["/api/classes", "POST", {"name": "vest", "adopt": {"4": 2}}]
    assert (d["adding"], d["classes"], d["typed"]) == (False, [*CLASSES, "vest"], "")
    c = twice["cancelled"]                                                             # 취소 — 아무것도 안 바꾸고 풀린다
    assert twice["c1"] == "done" and [x[0] for x in c["calls"]] == ["api", "confirm"], c["calls"]
    assert (c["adding"], c["classes"], c["left"]) == (False, CLASSES, 0)
    a = twice["afterCancel"]                                                           # 그 뒤 Enter 는 보통처럼 더한다
    assert [x[0] for x in a["calls"]] == ["api", *ADD_DONE] and a["calls"][0][1:] == ["/api/classes", "POST", {"name": "vest"}], a
    assert (a["adding"], a["classes"]) == (False, [*CLASSES, "vest"])
    f = twice["failed"]                                                                # 오류로 끝나도 풀린다
    assert twice["e1"] == "done" and [x[0] for x in f["calls"]] == ["api", "toast"] and f["adding"] is False, f
    assert twice["e2"] == "done" and twice["afterFail"] == {"calls": ["api", *ADD_DONE], "adding": False}


def test_remove_ignores_a_second_press_while_running(got):
    """× 를 빨리 두 번 누르면 묻기 창이 두 번 뜨고 둘째 지우기가 서버 오류로 끝났다(2026-12-04 코드 리뷰)."""
    assert got["double"]["calls"] == REMOVED
    assert got["double"]["removing"] is False
    assert got["again"] == REMOVED                                                     # 끝난 뒤에는 다시 누를 수 있다
    assert got["threw"] == "저장 중 오류"
    assert got["afterThrow"]["removing"] is False                                     # 예외로 끝나도 풀린다
    assert got["afterThrow"]["calls"] == REMOVED


def test_filter_counts_include_masked_boxes(got):
    """필터는 DB 의 박스로 고른다 — 가려진 박스만 남은 클래스도 고르면 장이 나오니 0 으로 보이면 안 된다(2026-12-04 코드 리뷰)."""
    rows = got["filter"]
    assert [r["name"] for r in rows] == CLASSES
    assert [r["n"] for r in rows] == ["3", "0", "6", "0"]                             # car: 뺀 4 + 가려진 2
    assert rows[CAR]["title"] == "가릴 영역에 가려진 박스 2개 포함" and rows[0]["title"] == ""
    assert [r["checked"] for r in rows] == [False, False, True, False]


def test_css_hides_the_button_until_hover():
    """보이지 않을 때도 Tab 은 닿아야 한다 — visibility: hidden 이면 키보드로 고르지 않은 줄의 × 를 못 눌렀다(2026-12-04 코드 리뷰)."""
    css = (WEB / "style.css").read_text(encoding="utf-8")
    assert ".class-list .cls-del {" in css
    base = css.split(".class-list .cls-del {", 1)[1].split("}", 1)[0]
    assert "visibility" not in base and "display: none" not in base
    assert "opacity: 0" in base and "pointer-events: none" in base                     # 숨은 동안은 줄 클릭이 그대로 간다
    show = (".class-list li:hover .cls-del, .class-list li.active .cls-del, .class-list li:focus-within .cls-del {"
            " opacity: 1; pointer-events: auto; }")
    assert show in css
    assert ".class-list li:focus-within .cls-del.off" in css
