"""새 프로젝트 대화상자(project.js)의 미리 검사가 서버 규칙과 같은가 (2026-11-29).

화면의 `npPlan`·`npNameProblem`·`npProjectNameProblem` 은 서버의 `classmap.plan_classes`·`classmap.name_problem`·
`projects.name_form_problem` 을 옮긴 것이다(고치면 둘 다). 같은 입력을 node 와 Python 에 주고 클래스 목록·class_map·문제
글을 견준다. 상수(이름 한도·쓸 수 없는 이름)도 같은 값인지 본다. 서버가 다시 검사하므로 어긋나도 잘못 만들어지지는 않지만,
화면이 '만들기' 를 막거나 풀어 주는 때가 서버와 달라진다.

시작 모델 바꾸기의 `mcPicks`·`mcGroups`(서버의 plan 을 그린다)와 `mcApply`(서버의 경고·거절을 어떻게 알리는지 — 2026-12-04)도 본다.
"""

from __future__ import annotations

import json

import pytest

from autolabel import classmap, projects
from helpers import WEB, run_node
from test_js_parity import find_node, js_const, js_const_lines, js_function

PARTS = ("npStrip", "npNorm", "npNameProblem", "npProjectNameProblem", "npPlan")
CONSTS = ("NP_NAME_MAX", "NP_PROJECT_RE", "NP_PROJECT_MAX", "NP_RESERVED", "NP_STRIP_RE")

COCO = {0: "person", 1: "bicycle", 2: "car", 3: "motorcycle", 5: "bus", 7: "truck", 9: "traffic light"}
O365 = {0: "Person", 1: "Car", 2: "Traffic cone", 3: "Truck", 4: "Pickup Truck", 5: "Ambulance", 6: "Fire Truck",
        8: "  Bus "}
CASES = [
    (COCO, [{"name": "person", "model": 0}, {"name": "bicycle", "model": 1}, {"name": "car", "model": 2}]),
    (O365, [{"name": "person", "model": 0}, {"name": "cone", "model": 2}, {"name": "responder", "model": 5},
            {"name": "responder", "model": 6}, {"name": "helmet", "model": None}]),
    (O365, [{"name": "BUS", "model": 8}, {"name": "pickup", "model": 4}, {"name": " car ", "model": 1}]),
    (COCO, [{"name": "car", "model": 2}, {"name": "truck", "model": None}]),
    (COCO, [{"name": "truck", "model": 2}]),
    (COCO, [{"name": "vehicle", "model": 2}, {"name": "car", "model": None}]),
    (COCO, [{"name": "car", "model": 2}, {"name": "auto", "model": 2}]),
    (COCO, [{"name": "x", "model": 4}]),
    (COCO, [{"name": "#note", "model": None}, {"name": "", "model": None}, {"name": "y" * 65, "model": None}]),
    (COCO, []),
    (COCO, [{"name": "car", "model": 2}, {"name": "Car", "model": None}, {"name": "vehicle", "model": 7}]),
    # 2026-12-01 Gemini 리뷰 묶음 10 — 빈 모델 이름·대소문자만 다른 모델 이름(다른 곳으로 / 같은 곳으로: 별칭 키는 하나)
    ({0: "   ", 1: "car"}, [{"name": "truck", "model": 0}, {"name": "car", "model": 1}]),
    ({0: "Car", 1: "car "}, [{"name": "auto", "model": 0}, {"name": "vehicle", "model": 1}]),
    ({0: "Car", 1: "car "}, [{"name": "auto", "model": 0}, {"name": "auto", "model": 1}]),
    # 2026-12-04 B1 검증 — YAML·splitlines 가 줄바꿈으로 읽는 글자(0x20 아래가 아닌 것)도 막고 '?' 로 보인다
    (COCO, [{"name": "a\x85b", "model": None}, {"name": "c\u2028d", "model": None},
            {"name": "e\u2029f", "model": None}, {"name": "tab\there", "model": None}]),
    # 2026-12-04 8c34aa0 검증 A3 — 앞뒤에서 떼는 글자는 서버의 str.strip() 과 같다: JS trim() 은 U+0085·0x1C–0x1F 를 남기고(끝에 U+0085 가
    # 붙은 모델 클래스를 그대로 고르면 서버는 받는데 화면은 '제어 문자' 로 막았다) U+FEFF 를 뗐다(서버는 남긴다). 글자 수는 코드
    # 포인트로 — length 는 이모지를 둘로 세어 40자를 80자로 막았고, 넘을 때 보이는 앞 20자도 10자였다
    ({0: "cone\x85", 1: "car"}, [{"name": "cone\x85", "model": 0}, {"name": "car", "model": 1}]),
    (COCO, [{"name": "\x1chelmet\x1f", "model": None}, {"name": "vest\ufeff", "model": None},
            {"name": "\xa0hat\u3000", "model": None}]),
    (COCO, [{"name": "\U0001F697" * 40, "model": None}]),
    (COCO, [{"name": "\U0001F697" * 65, "model": None}]),
]
PROJECT_NAMES = ["cones", "veh5", "a", "train", "Bad", "has space", "x" * 41, "-x", "ok_name-2", "", "api"]


def py_plan(names: dict, picks: list[dict]) -> dict:
    try:
        classes, aliases = classmap.plan_classes(names, picks)
        return {"classes": classes, "aliases": aliases, "problems": []}
    except ValueError as exc:
        return {"classes": None, "aliases": None, "problems": str(exc).split("\n")}


@pytest.fixture(scope="module")
def got(tmp_path_factory) -> dict:
    node = find_node()
    if node is None:
        pytest.skip("node 가 없어 화면(JS) 쪽을 돌릴 수 없습니다")
    src = (WEB / "project.js").read_text(encoding="utf-8")
    cases = [([{"id": i, "name": n} for i, n in names.items()], picks) for names, picks in CASES]
    script = "\n".join([
        *(js_const(src, c) for c in CONSTS),
        *(js_function(src, f) for f in PARTS),
        f"const CASES = {json.dumps(cases, ensure_ascii=False)};",
        f"const NAMES = {json.dumps(PROJECT_NAMES)};",
        "const out = { plans: CASES.map(([names, picks]) => { const r = npPlan(names, picks);",
        "  return r.problems.length ? { classes: null, aliases: null, problems: r.problems }",
        "                           : { classes: r.classes, aliases: r.aliases, problems: [] }; }),",
        "  names: NAMES.map((n) => npProjectNameProblem(n) === null),",
        "  consts: { NP_NAME_MAX, NP_PROJECT_MAX, NP_RESERVED, NP_PROJECT_RE: NP_PROJECT_RE.source } };",
        "console.log(JSON.stringify(out));",
    ])
    return run_node(node, script, tmp_path_factory.mktemp("np"))


@pytest.mark.parametrize("i", range(len(CASES)))
def test_plan_matches_the_server(got, i):
    assert got["plans"][i] == py_plan(*CASES[i])


def test_project_name_check_matches_the_server(got):
    # 빈 이름은 화면만 따로 알린다('적으세요') — 서버도 꼴이 틀렸다고 거절한다
    assert got["names"] == [projects.name_form_problem(n) is None for n in PROJECT_NAMES]


def test_constants_match(got):
    c = got["consts"]
    assert (c["NP_NAME_MAX"], c["NP_PROJECT_MAX"]) == (classmap.NAME_MAX, projects.NAME_MAX)
    assert c["NP_PROJECT_RE"] == projects._NAME.pattern
    assert sorted(c["NP_RESERVED"]) == sorted(projects.RESERVED)


def test_strip_takes_off_what_the_server_strips(tmp_path):
    """npStrip 이 앞뒤에서 떼는 글자가 서버의 `str.strip()` 이 떼는 글자와 같은가 — 0–0xFFFF 의 모든 글자로(서로게이트는 빼고).
    가운데 글자는 떼지 않는다(2026-12-04 8c34aa0 검증 A3 — JS trim() 과 Python 의 빈칸 모음은 여섯 글자가 다르다 — 0x1C–0x1F·U+0085 와 U+FEFF)."""
    node = find_node()
    if node is None:
        pytest.skip("node 가 없어 화면(JS) 쪽을 돌릴 수 없습니다")
    src = (WEB / "project.js").read_text(encoding="utf-8")
    script = "\n".join([
        js_const(src, "NP_STRIP_RE"), js_function(src, "npStrip"),
        "const ends = [], middle = [];",
        "for (let c = 0; c < 0x10000; c++) {",
        "  if (c >= 0xd800 && c <= 0xdfff) continue;",
        "  const ch = String.fromCharCode(c);",
        "  if (npStrip('a' + ch) === 'a' && npStrip(ch + 'a') === 'a' && npStrip(ch + ch) === '') ends.push(c);",
        "  if (npStrip('a' + ch + 'a') !== 'a' + ch + 'a') middle.push(c);",
        "}",
        "console.log(JSON.stringify({ ends, middle, nul: npStrip(null), num: npStrip(7) }));",
    ])
    got = run_node(node, script, tmp_path)
    want = [c for c in range(0x10000) if not 0xD800 <= c <= 0xDFFF
            and ("a" + chr(c)).strip() == "a" and (chr(c) + "a").strip() == "a"]
    assert got["ends"] == want
    assert {0x85, 0x1C, 0x1F} <= set(want) and 0xFEFF not in want          # trim() 과 갈리던 글자
    assert got["middle"] == []
    assert (got["nul"], got["num"]) == ("", "7")


def test_model_change_helpers_follow_the_server_plan(tmp_path):
    """시작 모델 바꾸기(mc*)는 규칙을 옮겨 두지 않고 서버의 plan 을 그린다 — 보낼 고른 것(`mcPicks` — 잠긴 것은 뺀다)과 미리 보기의
    줄(`mcGroups` — 번호마다 이어지는 모델 클래스·새로 붙는지)이 서버의 plan 과 같은 뜻인지 본다."""
    node = find_node()
    if node is None:
        pytest.skip("node 가 없어 화면(JS) 쪽을 돌릴 수 없습니다")
    classes, aliases = ["walker", "car", "helmet"], {"person": "walker"}
    picks = [{"model": 0, "name": "walker"}, {"model": 2, "name": "cone"}, {"model": 4, "name": "car"}]
    plan = classmap.plan_model_change(O365, classes, aliases, picks)
    fixed = sorted(r["model"] for r in plan["rows"] if r["fixed"])
    sel = [[p["model"], p["name"]] for p in picks] + [[1, "car"]]        # 잠긴 Car 를 골라 둔 것처럼 — 보내지 않아야 한다
    src = (WEB / "project.js").read_text(encoding="utf-8")
    names = [{"id": i, "name": n} for i, n in sorted(O365.items())]
    script = "\n".join([
        js_function(src, "mcPicks"), js_function(src, "mcGroups"),
        f"const names = {json.dumps(names, ensure_ascii=False)};",
        f"const plan = {json.dumps(plan, ensure_ascii=False)};",
        f"const picks = mcPicks(names, new Map({json.dumps(sel, ensure_ascii=False)}), new Set({json.dumps(fixed)}));",
        "const groups = mcGroups(plan.classes, plan.classes.length - plan.added.length, plan.rows);",
        "console.log(JSON.stringify({ picks, groups }));",
    ])
    got = run_node(node, script, tmp_path)
    assert got["picks"] == picks                                           # 모델 번호 순, 잠긴 것 빠짐
    again = classmap.plan_model_change(O365, classes, aliases, got["picks"])
    assert again["classes"] == plan["classes"] and again["aliases"] == plan["aliases"]
    cmap = classmap.build_class_map(O365, plan["classes"], plan["aliases"])
    want = [{"id": i, "name": c, "from": [O365[m] for m in sorted(cmap) if cmap[m] == i], "added": i >= len(classes)}
            for i, c in enumerate(plan["classes"])]
    assert got["groups"] == want
    assert want[1]["from"] == ["Car", "Pickup Truck"] and want[3] == {"id": 3, "name": "cone", "from": ["Traffic cone"],
                                                                      "added": True}


def test_model_change_read_and_replan_keep_their_state(tmp_path):
    """읽기(`mcRead`)는 읽는 동안 그 경로를 `MC.reading` 에 두고 마지막 읽기가 끝나면(됐든 못 했든) 비운다 — 바꾸기가 끝났을 때 그
    경로를 다시 읽으려고(mcRefresh). 앞 읽기가 늦게 끝나도 뒤 읽기의 것은 비우지 않는다. 읽는 동안 미리 보기 다시 묻기(`mcSchedule`)는
    묻지 않는다 — 전에는 그 요청이 읽기를 버려 '클래스를 읽는 중…' 과 꺼진 읽기 단추가 남았다. 미리 보기를 받으면 잠긴 모델
    클래스(`MC.fixed`)를 그 답으로 바꾸고 바뀐 때만 목록을 다시 그린다(이름 칸의 포커스 — 2026-12-05 264755c 검증 C2)."""
    node = find_node()
    if node is None:
        pytest.skip("node 가 없어 화면(JS) 쪽을 돌릴 수 없습니다")
    src = (WEB / "project.js").read_text(encoding="utf-8")
    app = (WEB / "app.js").read_text(encoding="utf-8")
    script = "\n".join([
        "let calls = [], PENDING = [];",
        "const log = (...a) => calls.push(a);",
        "const mkEl = () => ({ textContent: '', innerHTML: '', value: '', disabled: false,",
        "                      classList: { add() {}, remove() {} } });",
        "const ELS = Object.fromEntries(['#mc-info', '#mc-read', '#mc-cols', '#mc-find', '#mc-snippet', '#mc-preview',",
        "                                '#mc-problems', '#mc-path'].map((k) => [k, mkEl()]));",
        "const $ = (sel) => ELS[sel] ?? null;",
        "const api = (url, o) => { log('api', url, o.body);",
        "  return new Promise((resolve, reject) => PENDING.push({ resolve, reject })); };",
        "const toast = (m, err) => log('toast', m, !!err);",
        "const npMB = (n) => String(n);",
        "const mcRenderFoot = () => log('foot');",
        "const mcRenderList = () => log('list');",
        "const mcRenderPlan = () => log('plan');",
        js_const_lines(app, "esc"),
        js_const_lines(src, "MC"),
        js_function(src, "mcPicks"),
        js_function(src, "mcRead"),
        js_function(src, "mcSchedule"),
        "const tick = () => new Promise((r) => setTimeout(r, 0));",
        "const wait = (ms) => new Promise((r) => setTimeout(r, ms));",
        "const count = (k) => calls.filter((c) => c[0] === k).length;",
        "const NAMES = [{ id: 0, name: 'car' }, { id: 3, name: 'cone' }, { id: 5, name: 'bus' }];",
        "const READ = (path) => ({ names: NAMES, rows: [{ model: 0, fixed: true }], picks: [], path, file: path, nc: 3,",
        "                          size: 1, arch: '', same: false });",
        "const read = (p) => { ELS['#mc-path'].value = p; return mcRead(p); };   // 경로 칸에도 적는다(칸을 읽던 옛 mcRead 도 같은 경로)",
        "async function replan(rows) {             // 다시 묻고 답한다 — 그 사이 목록·미리 보기를 몇 번 그렸나",
        "  calls = []; PENDING = [];",
        "  mcSchedule();",
        "  await wait(250);",
        "  const body = calls.find((c) => c[0] === 'api')?.[2] ?? null;",
        "  PENDING[0].resolve({ rows });",
        "  await tick(); await tick();",
        "  return { fixed: [...MC.fixed].sort((a, b) => a - b), lists: count('list'), plans: count('plan'), body };",
        "}",
        "(async () => {",
        "  const out = {};",
        "  MC.weights = 'weights/old.pt';",
        "  MC.edited = true;                        // 앞 모델에서 고친 것 — 새로 읽으면 서버가 처음 고른 것이다",
        "  const r1 = read('weights/a.pt');",
        "  out.during = { reading: MC.reading, btn: ELS['#mc-read'].disabled };",
        "  mcSchedule();                            // 읽는 동안 — 묻지 않는다",
        "  await wait(250);",
        "  out.whileReading = { apis: count('api') };",
        "  PENDING[0].resolve(READ('weights/a.pt'));",
        "  await r1;",
        "  out.read = { reading: MC.reading, btn: ELS['#mc-read'].disabled, weights: MC.weights, fixed: [...MC.fixed],",
        "               edited: MC.edited };",
        "  calls = []; PENDING = [];",
        "  const r2 = read('weights/b.pt');",
        "  const r3 = read('weights/c.pt');",
        "  PENDING[0].resolve(READ('weights/b.pt'));   // 앞 읽기가 늦게 끝났다",
        "  await r2;",
        "  out.stale = { reading: MC.reading, btn: ELS['#mc-read'].disabled, weights: MC.weights };",
        "  PENDING[1].reject(new Error('못 읽음'));",
        "  await r3;",
        "  out.failed = { reading: MC.reading, btn: ELS['#mc-read'].disabled, weights: MC.weights };",
        "  Object.assign(MC, { weights: 'weights/a.pt', names: NAMES, fixed: new Set([0]), sel: new Map([[3, 'cone'], [5, 'bus']]),",
        "                      reading: '' });",
        "  out.grew = await replan([{ model: 0, fixed: true }, { model: 3, fixed: true }]);",
        "  out.same = await replan([{ model: 3, fixed: true }, { model: 0, fixed: true }]);",
        "  out.swapped = await replan([{ model: 0, fixed: true }, { model: 5, fixed: true }]);",
        "  console.log(JSON.stringify(out));",
        "})();",
    ])
    got = run_node(node, script, tmp_path)
    assert got["during"] == {"reading": "weights/a.pt", "btn": True}
    assert got["whileReading"] == {"apis": 1}                               # 읽기의 요청 하나뿐
    assert got["read"] == {"reading": "", "btn": False, "weights": "weights/a.pt", "fixed": [0], "edited": False}
    assert got["stale"] == {"reading": "weights/c.pt", "btn": True, "weights": "weights/a.pt"}
    assert got["failed"] == {"reading": "", "btn": False, "weights": ""}
    assert got["grew"]["body"] == {"weights": "weights/a.pt", "picks": [{"model": 3, "name": "cone"},
                                                                        {"model": 5, "name": "bus"}],
                                   "drop_aliases": []}
    assert got["grew"] == {**got["grew"], "fixed": [0, 3], "lists": 1, "plans": 1}
    assert got["same"] == {**got["same"], "fixed": [0, 3], "lists": 0, "plans": 1}       # 그대로면 목록은 그대로(포커스)
    assert got["swapped"] == {**got["swapped"], "fixed": [0, 5], "lists": 1, "plans": 1}  # 수는 같아도 바뀌었다


def test_model_change_reports_the_server_warning(tmp_path):
    """시작 모델 바꾸기는 됐는데 classes.txt 를 못 썼으면 서버가 응답에 warning 을 싣는다 — 화면(`mcApply`)은 그 글을 오류 알림으로
    띄우고 대화상자를 닫는다(2026-12-04 세 번째 리뷰 — 클래스 지우기의 같은 길은 test_js_classes 가 보는데 이 길은 아무 테스트도 돌리지
    않았다). warning 이 없으면 보통 알림, 서버가 거절하면(설정 파일을 못 씀 — 아무것도 안 바꿨다) 닫지 않고 서버의 글을 대화상자에."""
    node = find_node()
    if node is None:
        pytest.skip("node 가 없어 화면(JS) 쪽을 돌릴 수 없습니다")
    src = (WEB / "project.js").read_text(encoding="utf-8")
    app = (WEB / "app.js").read_text(encoding="utf-8")
    plan = {"editable": True, "problems": [], "aliases": {}, "added": ["cone"], "classes": ["car", "cone"],
            "base": "weights/x.pt", "effect": "다음 학습부터 이 모델에서 시작합니다"}
    answers = {
        "warned": {"base": "weights/x.pt", "added": ["cone"], "warning": "classes.txt 을 쓰지 못했습니다"},
        "plain": {"base": "weights/x.pt", "added": []},
        # 서버의 글은 OSError 글(따옴표 든 경로)을 그대로 싣는다 — 대화상자에는 HTML 로 들어가니 이스케이프되는지도 본다
        "refused": "설정 파일(project.yaml)을 쓰지 못했습니다(<x> & 'y') — 시작 모델·클래스는 바꾸지 않았습니다",
    }
    # 단추(#mc-apply)는 진짜 mcRenderFoot 이 MC.busy 로 끄고 켠다 — 요청하는 동안 꺼져 있고(두 번 누르기), 거절된 뒤 다시 켜지는지
    # (세 번째 리뷰 검증: 대역 mcRenderFoot 은 단추를 안 봐서 catch 의 mcRenderFoot·busy 되돌리기를 빼도 통과했다). esc 도 진짜.
    script = "\n".join([
        "let calls = [], ANS = null, MC = null;",
        "const log = (...a) => calls.push(a);",
        "const confirm = () => true;",
        "const BTN = { disabled: false, textContent: '' }, NOTE = { textContent: '' };",
        "const mcPicks = () => [];",
        "const api = async (url, o) => {",
        "  log('api', url, o.method, BTN.disabled);",
        "  if (typeof ANS === 'string') throw new Error(ANS);",
        "  return ANS;",
        "};",
        "const toast = (m, err) => log('toast', m, !!err);",
        "const closeModal = () => log('closeModal');",
        "const modalIs = () => true;            // 그 창이 그대로 열려 있다(다시 연 창·다른 창은 test_js_modal)",
        "const loadState = () => log('loadState');",
        "const PROBLEMS = { insertAdjacentHTML: (where, html) => log('problems', html) };",
        "const $ = (sel) => ({ '#mc-problems': PROBLEMS, '#mc-apply': BTN, '#mc-note': NOTE }[sel] ?? null);",
        js_const_lines(app, "esc"),
        js_function(src, "mcRenderFoot"),
        js_function(src, "mcApply"),
        f"const PLAN = {json.dumps(plan, ensure_ascii=False)};",
        f"const ANSWERS = {json.dumps(answers, ensure_ascii=False)};",
        "(async () => {",
        "  const out = {};",
        "  for (const [name, a] of Object.entries(ANSWERS)) {",
        "    MC = { plan: PLAN, busy: false, pending: false, weights: 'weights/x.pt', names: [], sel: new Map(),",
        "           fixed: new Set(), drop: new Set() };",
        "    ANS = a; calls = []; BTN.disabled = false;",
        "    await mcApply();",
        "    out[name] = { calls, busy: MC.busy, disabled: BTN.disabled };",
        "  }",
        "  console.log(JSON.stringify(out));",
        "})();",
    ])
    got = run_node(node, script, tmp_path)
    for name in answers:
        assert ["api", "/api/model", "PUT", True] in got[name]["calls"], name     # 요청하는 동안 단추는 꺼져 있다
    w = got["warned"]["calls"]
    assert [c for c in w if c[0] == "toast"] == [
        ["toast", "시작 모델을 바꿨습니다 — weights/x.pt · 새 클래스 cone — classes.txt 을 쓰지 못했습니다", True]]
    assert w[-2:] == [["closeModal"], ["loadState"]]                       # 바꾸기는 됐다 — 닫고 다시 받는다
    assert [c for c in got["plain"]["calls"] if c[0] == "toast"] == [["toast", "시작 모델을 바꿨습니다 — weights/x.pt", False]]
    r = got["refused"]["calls"]
    assert ["closeModal"] not in r
    assert got["refused"]["busy"] is False and got["refused"]["disabled"] is False     # 다시 누를 수 있다
    assert [c for c in r if c[0] == "toast"] == [["toast", f"바꾸지 못했습니다: {answers['refused']}", True]]
    shown = [c[1] for c in r if c[0] == "problems"]
    assert len(shown) == 1 and "바꾸지 않았습니다" in shown[0]
    assert "(&lt;x&gt; &amp; &#39;y&#39;)" in shown[0] and "<x>" not in shown[0]
