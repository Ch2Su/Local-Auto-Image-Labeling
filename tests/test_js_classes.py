"""검수 화면의 클래스 칸 (2026-12-03 사용자 요청 — 잘못 더한 빈 클래스 지우기, 가려진 박스는 클래스 표시에서 빼기).

app.js 의 `classRowInfo`(줄마다 현재·전체 수와 지우기 단추의 상태)·`renderClassList`(가짜 마디)·`removeClass`(서버·묻기·다시 받기는
대역)를 글자로 떼어 node 로 **그대로** 돌린다. 덮는 몫은 진짜 `maskCover`(서버 `masks.covered` 와 같은 식 — test_js_parity.py)다.

- '현재' 는 이 이미지의 박스 가운데 가릴 영역이 반 이상 덮지 않은 것, 덮인 것은 `hidden`(줄의 title 에만). '전체' 는 서버가 이미 뺀
  `total`, 뺀 수는 `masked`.
- 지우기 단추는 서버가 `class_locked` 를 줄 때만(옛 서버면 안 그린다), 잠긴 클래스(설정 파일·class_map)에는 안 그린다. 맨 끝이 아니거나
  박스가 있으면(가려진 박스·저장 전 박스 포함) 흐린 단추이고 누르면 까닭만 알린다.
- 지우기는 저장 먼저 → 미리 보기(dry_run)로 변경 이력 줄 수 → 묻기 → 지우기 → 상태 다시 받기(필터에 있던 번호면 목록도).
이름·모양을 바꾸면 PARTS·CONSTS 도 맞출 것.
"""

from __future__ import annotations

import json

import pytest

from helpers import WEB, run_node
from test_js_parity import find_node, js_const, js_function

CONSTS = ("maskFromXyxy", "maskToXyxy", "MASK_DROP")
PARTS = ("ptsBox", "polyMask", "maskFromWire", "maskCover", "maskSlabs", "classRowInfo", "renderClassList", "removeClass")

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
        "  const n = { tag, className: '', title: '', onclick: null, children: [], attrs: {}, style: { setProperty(k, v) { props[k] = v; } },",
        "    props, appendChild(c) { this.children.push(c); },",
        "    setAttribute(k, v) { this.attrs[k] = v; },",
        "    querySelector(sel) {",
        "      const cls = sel.replace(/^\\./, '');",
        "      if (!new RegExp('class=\"' + cls + '[\" ]').test(this._html || '')) return null;",
        "      return kids[sel] || (kids[sel] = node(sel));",
        "    } };",
        "  Object.defineProperty(n, 'innerHTML', { get() { return this._html || ''; }, set(v) { this._html = v; } });",
        "  return n;",
        "}",
        "let UL = node('ul');",
        "const $ = (sel) => sel === '#class-list' ? UL : null;",
        "const document = { createElement: (t) => node(t) };",
        "let ANS = null;",
        "const saveBeforeLeaving = async () => { log('save'); return ANS.save; };",
        "const confirm = (m) => { log('confirm', m); return ANS.yes; };",
        "const loadState = async (o) => { log('loadState', o); };",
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
        "      classLocked: new Set([0, 1, 2]), curClass: 2 };",
        "renderClassList();",
        "const removed = [];",
        "const realRemove = removeClass;",
        "out.render = UL.children.map((li) => {",
        "  const del = li.querySelector('.cls-del');",
        "  return { cls: li.className, title: li.title, html: li.innerHTML, nm: li.querySelector('.nm').textContent, bar: li.props['--bar'],",
        "           del: del && { title: del.title, disabled: del.attrs['aria-disabled'] } };",
        "});",
        "(async () => {",
        "  for (const [name, f] of Object.entries(FLOWS)) {",
        "    ANS = f; calls = [];",
        "    S = { classes: [...CLASSES_ALL], curClass: f.cur, filterClasses: new Set(f.filter) };",
        "    await realRemove(3);",
        "    out.flows[name] = { calls, classes: S.classes, cur: S.curClass };",
        "  }",
        # 단추 누르기 — 줄의 onclick 으로 가지 않고, 흐린 단추는 까닭만
        "  const clicks = [];",
        "  for (const li of UL.children) {",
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


def test_remove_flow(got):
    f = got["flows"]
    ok = f["ok"]
    names = [c[0] for c in ok["calls"]]
    assert names == ["save", "api", "confirm", "api", "loadState", "toast"]
    assert ok["calls"][1][1:] == ["/api/classes/remove", "POST", {"index": 3, "name": "oops", "dry_run": True}]
    assert ok["calls"][3][1:] == ["/api/classes/remove", "POST", {"index": 3, "name": "oops"}]
    assert ok["calls"][4][1] == {"lists": False}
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


def test_css_hides_the_button_until_hover():
    css = (WEB / "style.css").read_text(encoding="utf-8")
    assert ".class-list .cls-del {" in css
    base = css.split(".class-list .cls-del {", 1)[1].split("}", 1)[0]
    assert "visibility: hidden" in base.replace(":hidden", ": hidden")
    for sel in (".class-list li:hover .cls-del", ".class-list li.active .cls-del", ".class-list .cls-del:focus-visible"):
        assert sel in css, sel
