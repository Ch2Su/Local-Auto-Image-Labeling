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
CONSTS = ("NP_NAME_MAX", "NP_PROJECT_RE", "NP_PROJECT_MAX", "NP_RESERVED", "NP_WIN_DEVICE_RE", "NP_STRIP_RE")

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
PROJECT_NAMES = ["cones", "veh5", "a", "train", "Bad", "has space", "x" * 41, "-x", "ok_name-2", "", "api",
                 # Windows 장치 이름은 막고(4차 리뷰), 그것으로 시작하기만 하는 이름은 받는다
                 "con", "nul", "aux", "prn", "com1", "lpt9", "com0", "com10", "console", "nul-2"]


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
        "  consts: { NP_NAME_MAX, NP_PROJECT_MAX, NP_RESERVED, NP_PROJECT_RE: NP_PROJECT_RE.source,",
        "            NP_WIN_DEVICE_RE: NP_WIN_DEVICE_RE.source } };",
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
    assert c["NP_WIN_DEVICE_RE"] == projects.WIN_DEVICE.pattern


def test_windows_device_names_are_refused():
    """Windows 가 장치 이름으로 쓰는 이름(con·nul·com1…)은 프로젝트 이름으로 받지 않는다 — 그 이름의 데이터 폴더를 Windows 에서 못
    만들어 등록한 뒤 만들기가 깨졌다(4차 리뷰). 그것으로 시작하기만 하는 이름은 받는다."""
    for n in ("con", "prn", "aux", "nul", "com0", "com9", "lpt1"):
        assert "Windows 가 장치 이름" in (projects.name_form_problem(n) or ""), n
    for n in ("console", "com10", "nul-2", "auxiliary"):
        assert projects.name_form_problem(n) is None, n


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
    묻지 않는다 — 전에는 그 요청이 읽기를 버려 '클래스를 읽는 중…' 과 꺼진 읽기 단추가 남았다. 사람이 시작한 읽기는 앞 모델에서 고친
    것(고른 것·고친 줄 `MC.mine`·지울 별칭·찾기 글)을 버린다. 미리 보기를 받으면 잠긴 모델 클래스(`MC.fixed`)를 그 답으로 바꾸고 바뀐
    때만 목록을 다시 그린다(이름 칸의 포커스 — 2026-12-05 264755c 검증 C2). 잠금이 바뀌어 보낼 것이 달라졌으면(잠긴 줄은 보내지
    않는다) 그것으로 한 번 더 묻는다 — 그 답이 지금 고른 것의 미리 보기다(2026-12-05 77be829 독립 검증 mp-4: 전에는 이제 보내지 않을
    줄의 문제를 담은 답을 그대로 써 '바꾸기' 가 꺼진 채 멈췄다)."""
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
        js_function(src, "mcBody"),
        js_function(src, "mcRead"),
        js_function(src, "mcSchedule"),
        "const tick = () => new Promise((r) => setTimeout(r, 0));",
        "const wait = (ms) => new Promise((r) => setTimeout(r, ms));",
        "const count = (k) => calls.filter((c) => c[0] === k).length;",
        "const NAMES = [{ id: 0, name: 'car' }, { id: 3, name: 'cone' }, { id: 5, name: 'bus' }];",
        "const READ = (path) => ({ names: NAMES, rows: [{ model: 0, fixed: true }], picks: [], path, file: path, nc: 3,",
        "                          size: 1, arch: '', same: false });",
        "const read = (p) => { ELS['#mc-path'].value = p; return mcRead(p); };   // 경로 칸에도 적는다(칸을 읽던 옛 mcRead 도 같은 경로)",
        "async function replan(rows) {             // 다시 묻고 답한다(다시 물으면 그것도 같은 rows 로 — 잠금은 프로젝트 클래스로만 정해진다)",
        "  calls = []; PENDING = [];",
        "  mcSchedule();",
        "  for (let i = 0; i < 3; i++) {",
        "    await wait(250);",
        "    if (PENDING.length <= i) break;",
        "    PENDING[i].resolve({ rows });",
        "    await tick(); await tick();",
        "  }",
        "  return { fixed: [...MC.fixed].sort((a, b) => a - b), lists: count('list'), plans: count('plan'),",
        "           bodies: calls.filter((c) => c[0] === 'api').map((c) => c[2]), pending: MC.pending,",
        "           ready: MC.planFor === JSON.stringify(mcBody()) };",
        "}",
        "(async () => {",
        "  const out = {};",
        "  MC.weights = 'weights/old.pt';",
        "  // 앞 모델에서 고친 것 — 사람이 새로 읽으면 버리고 서버가 처음 고른 것이다",
        "  MC.sel = new Map([[3, 'x']]); MC.mine = new Map([[3, 'cone']]); MC.drop = new Set(['k']); ELS['#mc-find'].value = 'q';",
        "  const r1 = read('weights/a.pt');",
        "  out.during = { reading: MC.reading, btn: ELS['#mc-read'].disabled };",
        "  mcSchedule();                            // 읽는 동안 — 묻지 않는다",
        "  await wait(250);",
        "  out.whileReading = { apis: count('api') };",
        "  PENDING[0].resolve(READ('weights/a.pt'));",
        "  await r1;",
        "  out.read = { reading: MC.reading, btn: ELS['#mc-read'].disabled, weights: MC.weights, fixed: [...MC.fixed],",
        "               sel: [...MC.sel], mine: [...MC.mine], drop: [...MC.drop], find: ELS['#mc-find'].value, pending: MC.pending,",
        "               ready: MC.planFor === JSON.stringify(mcBody()), lists: count('list') };",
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
    # 새 모델의 목록을 그렸다(2026-12-05 3988424 독립 검증 mp-5 — 그 줄을 빼도 몰랐다: 이름·고른 것은 새 모델, 화면의 줄은 앞 모델)
    assert got["read"] == {"reading": "", "btn": False, "weights": "weights/a.pt", "fixed": [0], "sel": [], "mine": [], "drop": [],
                           "find": "", "pending": False, "ready": True, "lists": 1}
    assert got["stale"] == {"reading": "weights/c.pt", "btn": True, "weights": "weights/a.pt"}
    assert got["failed"] == {"reading": "", "btn": False, "weights": ""}
    body = lambda *picks: {"weights": "weights/a.pt", "picks": [{"model": m, "name": n} for m, n in picks], "drop_aliases": []}
    # 3 이 잠겼다 — 목록을 다시 그리고, 3 을 빼고 한 번 더 묻는다(그 답만 미리 보기로 그린다)
    assert got["grew"] == {"fixed": [0, 3], "lists": 1, "plans": 1, "pending": False, "ready": True,
                           "bodies": [body((3, "cone"), (5, "bus")), body((5, "bus"))]}
    # 그대로면 목록도 그대로(포커스), 다시 묻지 않는다
    assert got["same"] == {"fixed": [0, 3], "lists": 0, "plans": 1, "pending": False, "ready": True,
                           "bodies": [body((5, "bus"))]}
    # 수는 같아도 바뀌었다 — 3 은 풀려 고른 그대로(cone) 보내고 5 는 잠겨 빠진다
    assert got["swapped"] == {"fixed": [0, 5], "lists": 1, "plans": 1, "pending": False, "ready": True,
                              "bodies": [body((5, "bus")), body((3, "cone"))]}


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
        js_function(src, "mcBody"),
        js_function(src, "mcRenderFoot"),
        js_function(src, "mcApply"),
        f"const PLAN = {json.dumps(plan, ensure_ascii=False)};",
        f"const ANSWERS = {json.dumps(answers, ensure_ascii=False)};",
        "(async () => {",
        "  const out = {};",
        "  for (const [name, a] of Object.entries(ANSWERS)) {",
        "    MC = { plan: PLAN, busy: false, pending: false, weights: 'weights/x.pt', names: [], sel: new Map(),",
        "           fixed: new Set(), drop: new Set() };",
        "    MC.planFor = JSON.stringify(mcBody());   // 그 미리 보기는 지금 고른 것의 답이다",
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


def test_model_change_names_the_boxes_a_new_class_would_take(tmp_path):
    """뒤에 붙을 번호를 이미 쓰는 박스(목록 밖 번호 — 서버 미리 보기의 adopt)가 있으면 확인 창이 그 수·번호·이미지 id 를 말하고 '지금
    클래스 번호와 박스는 그대로입니다' 라고 하지 않으며, 예면 본 번호별 수를 adopt 로 실어 보낸다 — 전에는 그 박스를 말하지 않고 그렇게
    말한 채 서버가 새 클래스에 넘겼다(2026-12-05 0937f1a 독립 재검증 ce-1). 서버가 409 adopt 로 답하면(확인한 뒤 수가 바뀌었다 — 아무것도
    안 바꿨다) 알리고 미리 보기를 다시 받는다. adopt 가 없는 409(작업이 도는 중·설정이 바뀜 등)는 전처럼 '바꾸지 못했습니다: <서버 글>'
    로 알리고 창에 서버 글을 넣을 뿐 다시 계획하지 않는다(고친 뒤의 리뷰: 이 갈래를 지키는 장면이 없어, 409 면 모두 박스 수가 바뀐
    것으로 치는 돌연변이가 살아남았다). 그런 박스가 없으면 전과 같다(확인 글·보내는 본문)."""
    node = find_node()
    if node is None:
        pytest.skip("node 가 없어 화면(JS) 쪽을 돌릴 수 없습니다")
    src = (WEB / "project.js").read_text(encoding="utf-8")
    app = (WEB / "app.js").read_text(encoding="utf-8")
    base = {"editable": True, "problems": [], "aliases": {}, "added": ["cone"], "classes": ["car", "cone"],
            "base": "weights/x.pt", "effect": "다음 학습부터 이 모델에서 시작합니다"}
    adopt = {"total": 3, "images": 22, "ids": list(range(1, 21)), "boxes": [{"index": 1, "name": "cone", "n": 3}]}
    done = {"base": "weights/x.pt", "added": ["cone"]}
    changed = {"status": 409, "detail": "확인한 뒤 그새 박스가 바뀌어 바꾸지 않았습니다(확인한 수: 번호 1 3개)",
               "data": {"adopt": {**adopt, "total": 4, "boxes": [{"index": 1, "name": "cone", "n": 4}]}}}
    busy_text = "학습 작업이 도는 중이라 시작 모델을 바꾸지 않습니다 — 끝난 뒤에 하세요"       # 서버 JobBusy — adopt 가 없는 409
    busy = {"status": 409, "detail": busy_text, "data": {"detail": busy_text}}
    moved_text = "시작 모델 파일(x.pt)이 화면이 클래스를 읽은 뒤 바뀌었습니다"
    moved = {"status": 409, "detail": moved_text, "data": {"detail": moved_text, "weights_changed": True}}
    two = {"total": 3, "images": 2, "ids": [4, 5],          # 두 번호 — 번호마다 싣는다(ef1a63c 재검증 aa-3)
           "boxes": [{"index": 1, "name": "cone", "n": 2}, {"index": 2, "name": "bus", "n": 1}]}
    scenes = {
        "adopt": {"plan": {**base, "adopt": adopt}, "yes": True, "answer": done},
        "plain": {"plan": {**base, "adopt": {}}, "yes": True, "answer": done},
        "changed": {"plan": {**base, "adopt": adopt}, "yes": True, "answer": changed},
        "busy": {"plan": {**base, "adopt": adopt}, "yes": True, "answer": busy},
        "declined": {"plan": {**base, "adopt": adopt}, "yes": False, "answer": done},
        "two": {"plan": {**base, "adopt": two}, "yes": True, "answer": done},
        "sha": {"plan": {**base, "adopt": {}}, "yes": True, "answer": done, "sha": "ab12"},   # 읽은 파일의 지문을 싣는다(P1-03)
        "weights": {"plan": {**base, "adopt": {}}, "yes": True, "answer": moved, "sha": "ab12"},   # 미리 보기 뒤 파일이 바뀌었다
    }
    script = "\n".join([
        "let calls = [], SCENE = null, MC = null;",
        "const log = (...a) => calls.push(a);",
        "const confirm = (m) => { log('confirm', m); return SCENE.yes; };",
        "const BTN = { disabled: false, textContent: '' }, NOTE = { textContent: '' };",
        "const mcPicks = () => [];",
        "const api = async (url, o) => {",
        "  log('api', url, o.method, o.body);",
        "  const a = SCENE.answer;",
        "  if (a.status) { const e = new Error(a.detail); e.status = a.status; e.data = a.data; throw e; }",
        "  return a;",
        "};",
        "const toast = (m, err) => log('toast', m, !!err);",
        "const closeModal = () => log('closeModal');",
        "const modalIs = () => true;",
        "const loadState = () => log('loadState');",
        "const mcSchedule = () => log('schedule');",
        "const mcRefresh = () => log('refresh');",
        "const mcRead = (w, keep) => log('read', w, keep);",
        "const PROBLEMS = { insertAdjacentHTML: (where, html) => log('problems', html) };",
        "const $ = (sel) => ({ '#mc-problems': PROBLEMS, '#mc-apply': BTN, '#mc-note': NOTE }[sel] ?? null);",
        js_const_lines(app, "esc"),
        js_function(src, "mcBody"),
        js_function(src, "mcRenderFoot"),
        js_function(src, "mcApply"),
        f"const SCENES = {json.dumps(scenes, ensure_ascii=False)};",
        "(async () => {",
        "  const out = {};",
        "  for (const [name, s] of Object.entries(SCENES)) {",
        "    SCENE = s;",
        "    MC = { plan: s.plan, busy: false, pending: false, weights: 'weights/x.pt', names: [], sel: new Map(),",
        "           fixed: new Set(), drop: new Set(), dlg: 1, sha: s.sha ?? '' };",
        "    MC.planFor = JSON.stringify(mcBody());",
        "    calls = []; BTN.disabled = false;",
        "    await mcApply();",
        "    out[name] = { calls, busy: MC.busy, disabled: BTN.disabled };",
        "  }",
        "  console.log(JSON.stringify(out));",
        "})();",
    ])
    got = run_node(node, script, tmp_path)
    body = {"weights": "weights/x.pt", "picks": [], "drop_aliases": []}

    a = got["adopt"]["calls"]
    ask = next(c[1] for c in a if c[0] == "confirm")
    assert ("새 클래스 번호를 이미 쓰는 박스가 3개 있습니다(번호 1 → 'cone' 3개 — 휴지통·가려진 박스 포함" in ask
            and "그 박스가 든 이미지 22장의 id: " + ", ".join(map(str, range(1, 21))) + " 외 2장" in ask
            and "이미지 행이 없는" not in ask and "바꾸면 그 박스가 새 클래스 박스가 됩니다" in ask), ask
    assert "지금 클래스 번호는 그대로입니다." in ask and "번호와 박스는 그대로" not in ask, ask
    assert ["api", "/api/model", "PUT", {**body, "adopt": {"1": 3}}] in a, a              # 본 수를 번호별로 싣는다
    assert a[-2:] == [["closeModal"], ["loadState"]]

    p = got["plain"]["calls"]                                                          # 그런 박스가 없으면 전과 같다
    assert "지금 클래스 번호와 박스는 그대로입니다." in next(c[1] for c in p if c[0] == "confirm")
    assert ["api", "/api/model", "PUT", body] in p, p

    c = got["changed"]["calls"]                                                        # 확인한 뒤 수가 바뀌었다 — 다시 계획한다
    assert [x for x in c if x[0] == "toast"] == [["toast", "바꾸지 않았습니다 — 새 클래스 번호를 쓰는 박스 수가 확인한 뒤 "
                                                         "바뀌었습니다. 미리 보기를 다시 받으니 새 수를 보고 다시 누르세요. "
                                                         f"({changed['detail']})", True]], c
    assert ["schedule"] in c and ["closeModal"] not in c and not [x for x in c if x[0] == "problems"], c
    assert got["changed"]["busy"] is False and got["changed"]["disabled"] is False

    j = got["busy"]["calls"]                                                           # adopt 없는 409 — 다른 까닭의 거절
    assert ["api", "/api/model", "PUT", {**body, "adopt": {"1": 3}}] in j, j
    assert [x for x in j if x[0] == "toast"] == [["toast", f"바꾸지 못했습니다: {busy_text}", True]], j
    assert ["problems", f"<div>서버: {busy_text}</div>"] in j and ["schedule"] not in j and ["closeModal"] not in j, j
    assert got["busy"]["busy"] is False and got["busy"]["disabled"] is False

    d = got["declined"]["calls"]                                                       # 아니오 — 보내지 않는다
    assert [x[0] for x in d] == ["confirm"], d

    t = got["two"]["calls"]                    # 두 번호의 박스 — 번호마다 본 수를 싣는다(2026-12-06 ef1a63c 재검증 aa-3: 박스가 한 번호뿐인
    ask = next(c[1] for c in t if c[0] == "confirm")                  # 장면만 있어 첫 번호만 싣는 돌연변이가 살아남았다)
    assert "번호 1 → 'cone' 2개" in ask and "번호 2 → 'bus' 1개" in ask, ask
    assert ["api", "/api/model", "PUT", {**body, "adopt": {"1": 2, "2": 1}}] in t, t

    s = got["sha"]["calls"]                    # 클래스를 읽은 파일의 지문(MC.sha)을 싣는다 — 서버가 읽은 뒤 바뀐 파일이면 409(3차 리뷰 P1-03).
    assert ["api", "/api/model", "PUT", {**body, "sha256": "ab12"}] in s, s     # 지문이 없으면(위 장면들) 싣지 않는다

    w = got["weights"]["calls"]                # 409 weights_changed — 그 파일을 다시 읽는다(고친 줄만 다시 얹기). 같은 옛 지문으로 다시 누르지
    assert [x for x in w if x[0] == "toast"] == [["toast", f"바꾸지 않았습니다 — {moved_text}", True]], w    # 않게(4차 리뷰)
    assert ["read", "weights/x.pt", True] in w and ["schedule"] not in w and ["closeModal"] not in w, w
    assert not [x for x in w if x[0] == "problems"] and got["weights"]["busy"] is False, w
    for name in ("busy", "changed", "plain"):                                          # 다른 답은 다시 읽지 않는다
        assert not [x for x in got[name]["calls"] if x[0] == "read"], name


def test_new_project_sends_the_fingerprint_of_the_weights_it_read(tmp_path):
    """새 프로젝트 만들기(`npCreate`)는 클래스를 읽을 때(`npRead`) 받은 가중치 지문을 싣는다 — 고른 모델 번호는 그 파일의 것이라, 서버가
    읽은 뒤 바뀐 파일이면 409 로 막는다(2026-12-19 3차 리뷰 P1-03). 읽기가 실패하면 지문도 비운다."""
    node = find_node()
    if node is None:
        pytest.skip("node 가 없어 화면(JS) 쪽을 돌릴 수 없습니다")
    src = (WEB / "project.js").read_text(encoding="utf-8")
    app = (WEB / "app.js").read_text(encoding="utf-8")
    script = "\n".join([
        "let calls = [], ANSWER = null;",
        "const log = (...a) => calls.push(a);",
        "const mkEl = () => ({ value: '', textContent: '', innerHTML: '', disabled: false,",
        "                      classList: { add() {}, remove() {} }, insertAdjacentHTML() {} });",
        "const ELS = { '#np-path': mkEl(), '#np-info': mkEl(), '#np-read': mkEl(), '#np-cols': mkEl(), '#np-find': mkEl(),",
        "              '#np-name': mkEl(), '#np-title': mkEl(), '#np-problems': mkEl() };",
        "const $ = (sel) => ELS[sel] ?? null;",
        "const NP = { names: [], sel: new Map(), manual: [], weights: '', sha: '', readSeq: 0, reading: 0, busy: false, dlg: 1 };",
        "const rootApi = async (url, o) => { log('api', url, o.body); if (ANSWER instanceof Error) throw ANSWER; return ANSWER; };",
        "const toast = () => {}, npRenderList = () => {}, npRender = () => {}, closeModal = () => {};",
        "const modalIs = () => true, confirm = () => true, npMB = () => '1 MB';",
        "const npPicks = () => [{ name: 'car', model: 2 }];",
        "const npPlan = () => ({ classes: ['car'], aliases: {}, problems: [] });",
        "const npProjectNameProblem = () => '';",
        "const npNorm = (s) => String(s).toLowerCase();",
        "const location = { href: '' };",
        "const setTimeout = () => 0;",
        js_const_lines(app, "esc"),
        js_function(src, "npReadBtn"),
        js_function(src, "npRead"),
        js_function(src, "npCreate"),
        "(async () => {",
        "  ELS['#np-path'].value = 'weights/m.pt'; ELS['#np-name'].value = 'cones';",
        "  ANSWER = { path: 'weights/m.pt', file: 'm.pt', sha256: 'ab12', names: [{ id: 2, name: 'car' }], nc: 1, size: 1 };",
        "  await npRead();",
        "  const read = NP.sha;",
        "  ANSWER = { title: 'cones', base_url: '/p/cones/' };",
        "  await npCreate();",
        "  const sent = calls.filter((c) => c[1] === '/api/projects').map((c) => c[2]);",
        "  ANSWER = new Error('읽지 못함');",
        "  NP.busy = false;         // npCreate 의 넘어가기 타이머가 푼다(여기 setTimeout 은 돌지 않는다) — 만드는 중에는 읽지 않는다",
        "  await npRead();",
        "  console.log(JSON.stringify({ read, sent, after: NP.sha, weights: NP.weights }));",
        "})();",
    ])
    got = run_node(node, script, tmp_path)
    assert got["read"] == "ab12"
    assert got["sent"] == [{"name": "cones", "title": "", "weights": "weights/m.pt", "classes": [{"name": "car", "model": 2}],
                            "sha256": "ab12"}]
    assert got["after"] == "" and got["weights"] == ""


def test_new_project_drops_what_it_read_when_the_weights_changed(tmp_path):
    """만들기가 409 weights_changed(읽은 뒤 그 파일이 바뀌었다)를 받으면 읽은 클래스·지문을 버려 '만들기' 를 끄고 다시 읽게 한다 —
    전에는 단추가 켜진 채 같은 옛 지문으로 다시 보내 같은 409 를 받았다(4차 리뷰). 다른 409(이름이 이미 있음)는 읽은 것을 둔다. 보낸
    창을 닫고 다시 연 창(그 창이 새로 읽은 지문)은 건드리지 않는다."""
    node = find_node()
    if node is None:
        pytest.skip("node 가 없어 화면(JS) 쪽을 돌릴 수 없습니다")
    src = (WEB / "project.js").read_text(encoding="utf-8")
    app = (WEB / "app.js").read_text(encoding="utf-8")
    script = "\n".join([
        "let ANSWER = null, SAME = true;",
        "const mkEl = () => ({ value: '', textContent: '', innerHTML: '', disabled: false, hidden: false,",
        "                      classList: { add(c) { this.owner.hidden = true; }, remove() {} }, insertAdjacentHTML() {} });",
        "const ELS = {};",
        "for (const k of ['#np-path', '#np-info', '#np-read', '#np-cols', '#np-find', '#np-name', '#np-title', '#np-problems']) {",
        "  ELS[k] = mkEl(); ELS[k].classList.owner = ELS[k]; }",
        "const $ = (sel) => ELS[sel] ?? null;",
        "const NP = { names: [], sel: new Map(), manual: [], weights: '', sha: '', readSeq: 0, reading: 0, busy: false, dlg: 1 };",
        "const rootApi = async () => { if (ANSWER.status) { const e = new Error(ANSWER.detail); e.status = ANSWER.status;",
        "  e.data = ANSWER.data; throw e; } return ANSWER; };",
        "const toast = () => {}, npRenderList = () => {}, npRender = () => {}, closeModal = () => {};",
        "const modalIs = () => SAME, confirm = () => true, npMB = () => '1 MB';",
        "const npPicks = () => [{ name: 'car', model: 2 }];",
        "const npPlan = () => ({ classes: ['car'], aliases: {}, problems: [] });",
        "const npProjectNameProblem = () => '';",
        "const npNorm = (s) => String(s).toLowerCase();",
        "const location = { href: '' };",
        "const setTimeout = () => 0;",
        js_const_lines(app, "esc"),
        js_function(src, "npReadBtn"),
        js_function(src, "npRead"),
        js_function(src, "npCreate"),
        "const READ = { path: 'weights/m.pt', file: 'm.pt', sha256: 'ab12', names: [{ id: 2, name: 'car' }], nc: 1, size: 1 };",
        "const MOVED = { status: 409, detail: '시작 모델 파일(m.pt)이 바뀌었습니다', data: { weights_changed: true } };",
        "const TAKEN = { status: 409, detail: \"'cones' 은 이미 있습니다\", data: { detail: 'x' } };",
        "const state = () => ({ sha: NP.sha, weights: NP.weights, names: NP.names.length, busy: NP.busy,",
        "                       info: ELS['#np-info'].innerHTML, hidden: ELS['#np-cols'].hidden });",
        "(async () => {",
        "  const out = {};",
        "  ELS['#np-path'].value = 'weights/m.pt'; ELS['#np-name'].value = 'cones';",
        "  for (const [name, answer, same] of [['moved', MOVED, true], ['taken', TAKEN, true], ['reopened', MOVED, false]]) {",
        "    SAME = true; ANSWER = READ; ELS['#np-cols'].hidden = false; ELS['#np-info'].innerHTML = '';",
        "    await npRead();",
        "    const seq = NP.readSeq;",
        "    ANSWER = answer; SAME = same;",
        "    await npCreate();",
        "    out[name] = { ...state(), seqMoved: NP.readSeq !== seq };",
        "  }",
        "  console.log(JSON.stringify(out));",
        "})();",
    ])
    got = run_node(node, script, tmp_path)
    m = got["moved"]
    assert (m["sha"], m["weights"], m["names"], m["busy"]) == ("", "", 0, False), m     # 읽은 것을 버려 '만들기' 가 꺼진다
    assert "바뀌었습니다" in m["info"] and m["hidden"] is True and m["seqMoved"] is True, m  # 도는 읽기의 답도 버린다
    for name in ("taken", "reopened"):                                                 # 다른 409 · 다시 연 창 — 읽은 것을 둔다
        k = got[name]
        assert (k["sha"], k["weights"], k["names"], k["busy"]) == ("ab12", "weights/m.pt", 1, False), (name, k)


# ---- '클래스 읽기' 와 만들기 (2026-12-21 Gemini 묶음 21 P2) — 만드는 중에는 읽지 않고, 만들기의 409 가 도는 읽기를 버리면 단추를 다시 켠다

NP_READ_HARNESS = r"""
let calls = [], Q = [];
const mkEl = () => ({ value: '', textContent: '', innerHTML: '', disabled: false,
                      classList: { add() {}, remove() {} }, insertAdjacentHTML() {} });
const ELS = {};
for (const k of ['#np-path', '#np-info', '#np-read', '#np-cols', '#np-find', '#np-name', '#np-title', '#np-problems']) ELS[k] = mkEl();
const $ = (sel) => ELS[sel] ?? null;
const NP = { names: [], sel: new Map(), manual: [], weights: '', sha: '', readSeq: 0, reading: 0, busy: false, dlg: 1 };
// 답은 차례로 — 약속(Promise)이면 그것을 기다린다(도는 읽기), status 가 있으면 그 오류
const rootApi = (url, o) => { calls.push(url); const a = Q.shift();
  if (a instanceof Promise) return a;
  if (a && a.status) { const e = new Error(a.detail); e.status = a.status; e.data = a.data; return Promise.reject(e); }
  return Promise.resolve(a); };
const toast = () => {}, npRenderList = () => {}, closeModal = () => {};
const npRender = () => npReadBtn();          // 진짜 npRender 는 끝에 npReadBtn 을 부른다(아래 테스트가 글자로 본다)
const modalIs = () => true, confirm = () => true, npMB = () => '1 MB';
const npPicks = () => [{ name: 'car', model: 2 }];
const npPlan = () => ({ classes: ['car'], aliases: {}, problems: [] });
const npProjectNameProblem = () => '';
const npNorm = (s) => String(s).toLowerCase();
const location = { href: '' };
const setTimeout = () => 0;
const READ = { path: 'weights/m.pt', file: 'm.pt', sha256: 'ab12', names: [{ id: 2, name: 'car' }], nc: 1, size: 1 };
const NEWER = { path: 'weights/m.pt', file: 'm.pt', sha256: 'cd34', names: [{ id: 0, name: 'bus' }], nc: 1, size: 1 };
const MOVED = { status: 409, detail: '시작 모델 파일(m.pt)이 바뀌었습니다', data: { weights_changed: true } };
"""


def _np_read_run(tmp_path, body: list[str]) -> dict:
    node = find_node()
    if node is None:
        pytest.skip("node 가 없어 화면(JS) 쪽을 돌릴 수 없습니다")
    src = (WEB / "project.js").read_text(encoding="utf-8")
    app = (WEB / "app.js").read_text(encoding="utf-8")
    script = "\n".join([
        NP_READ_HARNESS,
        js_const_lines(app, "esc"),
        js_function(src, "npReadBtn"),
        js_function(src, "npRead"),
        js_function(src, "npCreate"),
        "(async () => {",
        "  const out = {};",
        "  ELS['#np-path'].value = 'weights/m.pt'; ELS['#np-name'].value = 'cones';",
        *body,
        "  console.log(JSON.stringify(out));",
        "})().catch((err) => { console.error((err && err.stack) || err); process.exit(1); });",
    ])
    return run_node(node, script, tmp_path)


def test_new_project_does_not_read_classes_while_creating(tmp_path):
    """만드는 중(NP.busy)에는 '클래스 읽기' 를 하지 않는다 — Enter·목록 고르기는 꺼진 단추를 거치지 않아, 전에는 만들기가 보낸 것과 다른
    파일의 클래스가 창에 들어왔다(그리고 만들기의 409 가 그 읽기를 버렸다). 만드는 동안 단추도 꺼진다."""
    got = _np_read_run(tmp_path, [
        "  Q.push(READ); await npRead();",
        "  NP.busy = true; npRender();",
        "  out.during = { disabled: ELS['#np-read'].disabled };",
        "  const n = calls.length, seq = NP.readSeq;",
        "  Q.push(NEWER); await npRead();",
        "  out.after = { calls: calls.length - n, seqMoved: NP.readSeq !== seq, sha: NP.sha,",
        "                names: NP.names.map((x) => x.name), disabled: ELS['#np-read'].disabled };",
    ])
    assert got["during"] == {"disabled": True}
    assert got["after"] == {"calls": 0, "seqMoved": False, "sha": "ab12", "names": ["car"], "disabled": True}   # 전에는 calls 1·cd34


def test_new_project_read_button_comes_back_when_a_refused_create_drops_the_read_in_flight(tmp_path):
    """읽기가 답을 기다리는 사이 만들기가 409 weights_changed 로 읽은 것을 버리면(readSeq 를 올린다) '클래스 읽기' 가 다시 켜진다 — 전에는
    그 읽기의 finally 가 '마지막 읽기일 때만' 켜서, 창을 다시 열 때까지 단추가 꺼져 다시 읽을 수 없었다. 늦게 온 그 읽기의 답은 버린다."""
    got = _np_read_run(tmp_path, [
        "  Q.push(READ); await npRead();",
        "  let answer; Q.push(new Promise((r) => { answer = r; }));",
        "  const inFlight = npRead();",
        "  out.reading = { disabled: ELS['#np-read'].disabled };",
        "  Q.push(MOVED); await npCreate();",
        "  out.refused = { disabled: ELS['#np-read'].disabled, names: NP.names.length, sha: NP.sha, busy: NP.busy };",
        "  answer(NEWER); await inFlight;",
        "  out.late = { disabled: ELS['#np-read'].disabled, names: NP.names.length, sha: NP.sha };",
        "  Q.push(NEWER); await npRead();",
        "  out.again = { disabled: ELS['#np-read'].disabled, sha: NP.sha };",
    ])
    assert got["reading"] == {"disabled": True}
    assert got["refused"] == {"disabled": False, "names": 0, "sha": "", "busy": False}      # 전에는 disabled True
    assert got["late"] == {"disabled": False, "names": 0, "sha": ""}                          # 옛 읽기의 답은 버렸다
    assert got["again"] == {"disabled": False, "sha": "cd34"}


def test_new_project_render_sets_the_read_button_too():
    """진짜 npRender 가 끝에 npReadBtn 을 부른다 — 위 두 테스트의 대역(`npRender = () => npReadBtn()`)이 기대는 것."""
    src = (WEB / "project.js").read_text(encoding="utf-8")
    body = js_function(src, "npRender")
    assert "npReadBtn();" in body and body.rindex("npReadBtn();") > body.index('$("#np-create").disabled')


# ---- 77be829 독립 검증 (2026-12-05) — 미리 보기는 지금 고른 것의 답일 때만, 다시 읽기는 사람이 고친 줄을 다시 얹는다

MC_FLOW = r"""
let calls = [], PENDING = [];
const log = (...a) => calls.push(a);
const mkEl = () => {
  const cls = new Set();
  return { textContent: '', innerHTML: '', value: '', disabled: false,
           classList: { add: (c) => cls.add(c), remove: (c) => cls.delete(c), contains: (c) => cls.has(c) } };
};
let ELS = {};
const fresh = () => {
  ELS = Object.fromEntries(['#mc-info', '#mc-read', '#mc-cols', '#mc-find', '#mc-snippet', '#mc-preview', '#mc-problems',
                            '#mc-path', '#mc-apply', '#mc-note'].map((k) => [k, mkEl()]));
  calls = []; PENDING = [];
};
const $ = (sel) => ELS[sel] ?? null;
const api = (url, o = {}) => {
  log('api', url, o.method ?? 'GET', o.body ?? null);
  return new Promise((resolve, reject) => PENDING.push({ resolve, reject }));
};
const toast = (m, err) => log('toast', m, !!err);
const confirm = () => { log('confirm'); return true; };
const npMB = (n) => String(n);
const mcRenderList = () => log('list');
const mcRenderPlan = () => { log('plan'); mcRenderFoot(); };      // 진짜처럼 끝에 단추를 그린다
const modalIs = () => true;
const closeModal = () => log('closeModal');
const loadState = () => log('loadState');
const mcRefresh = () => log('refresh');
const tick = () => new Promise((r) => setTimeout(r, 0));
const wait = (ms) => new Promise((r) => setTimeout(r, ms));
const count = (k) => calls.filter((c) => c[0] === k).length;
// i 번째 요청에 답한다 — 그 요청이 나가지 않았으면(옛 코드·돌연변이) 넘어간다. 단언이 잡는다
const res = (i, v) => { const p = PENDING[i]; if (p) p.resolve(v); };
// 시나리오 하나가 던지거나 끝나지 않아도(옛 코드·돌연변이) 그 결과만 틀리고 나머지는 돈다
async function guard(f, ms = 3000) {
  let t;
  try {
    return await Promise.race([f(), new Promise((r) => { t = setTimeout(() => r({ hung: true }), ms); })]);
  } catch (e) {
    return { error: String(e) };
  } finally {
    clearTimeout(t);
  }
}
// 미리 보기 요청(고른 것을 싣는다) — 읽기도 같은 주소지만 경로만 싣는다
const asks = () => calls.filter((c) => c[0] === 'api' && c[1] === '/api/model/plan' && 'picks' in (c[3] ?? {})).map((c) => c[3]);
const bySel = () => [...MC.sel].sort((a, b) => a[0] - b[0]);
const mineIds = () => [...(MC.mine instanceof Map ? MC.mine.keys() : MC.mine)].sort((a, b) => a - b);
const toasts = () => calls.filter((c) => c[0] === 'toast').map((c) => [c[1], c[2]]);
const NAMES = [{ id: 0, name: 'car' }, { id: 3, name: 'cone' }, { id: 5, name: 'bus' }];
const PLAN = (tag) => ({ tag, editable: true, problems: [], aliases: {}, added: [], classes: ['car', 'cone', 'bus'],
                         base: 'weights/y.pt', effect: '다음 학습부터 이 모델에서 시작합니다', rows: [{ model: 0, fixed: true }] });
const READ = (picks) => ({ ...PLAN('읽기'), names: NAMES, picks, path: 'weights/y.pt', file: 'y.pt', nc: 3, size: 1, arch: '',
                           same: false });
const btn = () => ({ pending: MC.pending, disabled: ELS['#mc-apply'].disabled, plan: MC.plan?.tag ?? null });
// 고친 줄(MC.mine)은 [번호, 그 줄의 모델 클래스 이름] 으로 준다 — 코드가 쓰는 꼴(번호 → 이름 Map, 그 전 판은 번호 Set)로 넣어, 같은 시나리오를
// 고치기 전 코드에도 돌릴 수 있게(새 테스트가 옛 코드에서 실패하는지 — tests/CLAUDE.md)
const mineOf = (pairs) => (MC.mine instanceof Map ? new Map(pairs) : new Set(pairs.map(([id]) => id)));
const mark = (id, mname) => (MC.mine instanceof Map ? MC.mine.set(id, mname) : MC.mine.add(id));   // 진짜 처리기처럼 고친 줄을 적는다
function setMC(o) {
  const { mine = [], ...rest } = o;
  Object.assign(MC, { weights: 'weights/y.pt', names: NAMES, fixed: new Set([0]), sel: new Map(), drop: new Set(),
                      plan: null, planFor: '', pending: false, reading: '', keep: false, chosen: false, filled: new Set(),
                      typed: false, rekeep: '', busy: false }, rest);
  MC.mine = mineOf(mine);
}

async function staleAnswer() {
  // 3 을 골라 미리 보기 요청이 나간 뒤 5 도 골랐다 — 0.2초 모으는 사이에 앞 요청(3 만)의 답이 온다
  fresh();
  setMC({ sel: new Map([[3, 'cone']]) });
  mcSchedule();
  await wait(250);
  MC.sel.set(5, 'bus'); mark(5, 'bus');
  mcSchedule();
  res(0, PLAN('3 만'));
  await tick(); await tick();
  const during = { ...btn(), asks: asks().length };
  await wait(250);
  res(1, PLAN('3 과 5'));
  await tick(); await tick();
  return { during, after: btn(), asks: asks() };
}

async function staleError() {
  // 앞 요청(3 만)이 실패로 끝났는데 그 사이 5 도 골랐다 — 그 실패는 지금 고른 것의 미리 보기가 아니니 알리지 않고 다음 요청을 기다린다
  fresh();
  setMC({ sel: new Map([[3, 'cone']]) });
  mcSchedule();
  await wait(250);
  MC.sel.set(5, 'bus'); mark(5, 'bus');
  mcSchedule();
  if (PENDING[0]) PENDING[0].reject(new Error('앞 요청 실패'));
  await tick(); await tick();
  const during = { ...btn(), problems: ELS['#mc-problems'].innerHTML };
  await wait(250);
  res(1, PLAN('3 과 5'));
  await tick(); await tick();
  return { during, after: btn(), asks: asks().length };
}

async function applyGate() {
  // 미리 보기를 받은 뒤 다시 묻지 않고 고른 것이 바뀌었다(코드가 바꾼 것처럼) — 바꾸기는 보내지 않고 지금 고른 것으로 다시 묻는다
  fresh();
  setMC({ sel: new Map([[3, 'cone'], [5, 'bus']]), plan: PLAN('3 과 5') });
  MC.planFor = JSON.stringify(mcBody());
  mcRenderFoot();
  const before = btn();
  MC.sel.set(3, 'cone9');
  mcRenderFoot();                     // 다시 그려도 — 미리 보기가 답한 본문이 아니니 꺼진다
  const silent = btn();
  await mcApply();
  const gated = { ...btn(), confirms: count('confirm'), puts: calls.filter((c) => c[2] === 'PUT').length };
  await wait(250);
  res(0, PLAN('cone9'));
  await tick(); await tick();
  const ready = btn();
  const run = mcApply();
  await tick();
  const put = calls.find((c) => c[0] === 'api' && c[2] === 'PUT');
  res(1, { base: 'weights/y.pt', added: [] });
  await run;
  return { before, silent, gated, ready, asks: asks(), confirms: count('confirm'), put: put ? put[3] : null };
}

async function keepMerge() {
  // 바꾸기가 끝난 뒤의 다시 읽기(keep) — 사람이 고친 줄(3 의 이름, 5 를 푼 것)과 지울 별칭은 다시 얹고, 고치지 않은 줄(9)은 새
  // class_map 으로 서버가 처음 고른 것을 받는다. 찾기 글도 그대로
  fresh();
  const names = [...NAMES, { id: 9, name: 'van' }];
  setMC({ names, sel: new Map([[3, 'cone2'], [9, 'car']]), drop: new Set(['pylon']), mine: [[3, 'cone'], [5, 'bus']],
          plan: PLAN('앞') });
  MC.planFor = JSON.stringify(mcBody());
  ELS['#mc-find'].value = 'co';
  const r = mcRead('weights/y.pt', true);
  const during = { reading: MC.reading, keep: MC.keep, ...btn() };
  res(0, { ...READ([{ model: 3, name: 'cone' }, { model: 5, name: 'bus' }, { model: 9, name: 'vehicle' }]), names });
  await r;
  const read = { sel: bySel(), mine: mineIds(), drop: [...MC.drop], find: ELS['#mc-find'].value,
                 reading: MC.reading, keep: MC.keep, lists: count('list'), readBtn: ELS['#mc-read'].disabled, ...btn() };
  await wait(250);
  res(1, PLAN('다시 얹은 것'));
  await tick(); await tick();
  return { during, read, asks: asks(), after: { ...btn(), readBtn: ELS['#mc-read'].disabled } };
}

async function editsWhileReading() {
  // 다시 읽는 동안 사람이 3 을 고르고 5 를 풀고 옛 별칭 하나를 지우기로 골랐다(진짜 처리기처럼 고친 줄을 MC.mine 에 — 다시 묻기는 읽는
  // 중이라 나가지 않는다). 읽기가 끝나도 그것은 그대로다
  fresh();
  setMC({ sel: new Map([[5, 'bus']]), plan: PLAN('앞') });
  MC.planFor = JSON.stringify(mcBody());
  const r = mcRead('weights/y.pt', true);
  MC.sel.set(3, 'cone'); mark(3, 'cone'); mcSchedule();
  MC.sel.delete(5); mark(5, 'bus'); mcSchedule();
  MC.drop.add('pylon'); mcSchedule();
  const whileReading = count('api');
  res(0, READ([{ model: 5, name: 'coach' }]));
  await r;
  const read = { sel: bySel(), mine: mineIds(), drop: [...MC.drop], readBtn: ELS['#mc-read'].disabled, ...btn() };
  await wait(250);
  return { whileReading, read, asks: asks() };
}

async function keepUnchanged() {
  // 다시 읽기인데 고친 것이 없다 — 서버가 처음 고른 그대로 그 답을 미리 보기로 쓰고 다시 묻지 않는다
  fresh();
  setMC({ sel: new Map([[5, 'bus']]), plan: PLAN('앞') });
  MC.planFor = JSON.stringify(mcBody());
  const r = mcRead('weights/y.pt', true);
  res(0, READ([{ model: 5, name: 'coach' }]));
  await r;
  await wait(250);
  return { sel: bySel(), ...btn(), asks: asks().length, plans: count('plan'), lists: count('list') };
}

async function keepGone() {
  // 다시 얹는 읽기인데 새로 읽은 모델에 사람이 고친 번호(7)가 없다(같은 경로의 파일을 그새 다른 모델로 바꿨다) — 그 줄은 얹지 않는다
  fresh();
  setMC({ names: [...NAMES, { id: 7, name: 'tram' }], sel: new Map([[5, 'bus'], [7, 'tram']]), mine: [[7, 'tram']],
          plan: PLAN('앞') });
  MC.planFor = JSON.stringify(mcBody());
  const r = mcRead('weights/y.pt', true);
  res(0, READ([{ model: 5, name: 'bus' }]));          // 읽은 모델의 names 는 NAMES(0·3·5) — 7 이 없다
  await r;
  const read = { sel: bySel(), mine: mineIds(), ...btn() };
  await wait(250);
  return { read, asks: asks().length, plans: count('plan'), lists: count('list'), toasts: toasts() };
}

async function keepSameIdOtherName() {
  // 다시 얹는 읽기인데 같은 경로의 파일이 그새 다른 모델로 바뀌어, 사람이 고친 번호(7)는 있지만 다른 클래스('bicycle')다 — 얹지 않고
  // 알린다(얹으면 'bicycle' 예측을 사람이 'tram' 에 적은 이름으로 받는다)
  fresh();
  setMC({ names: [...NAMES, { id: 7, name: 'tram' }], sel: new Map([[5, 'bus'], [7, 'tram2']]), mine: [[7, 'tram']], plan: PLAN('앞') });
  MC.planFor = JSON.stringify(mcBody());
  const r = mcRead('weights/y.pt', true);
  res(0, { ...READ([{ model: 5, name: 'bus' }]), names: [...NAMES, { id: 7, name: 'bicycle' }] });
  await r;
  const read = { sel: bySel(), mine: mineIds(), ...btn() };
  await wait(250);
  return { read, asks: asks().length, toasts: toasts() };
}

const VAN = [...NAMES, { id: 9, name: 'van' }];
async function failKeep() {        // 고친 창의 다시 얹는 읽기가 실패한다(서버를 다시 켰다·파일이 잠겼다) — 실패한 뒤의 창
  fresh();
  setMC({ names: VAN, sel: new Map([[3, 'cone2'], [9, 'car']]), mine: [[3, 'cone']], drop: new Set(['pylon']), plan: PLAN('앞') });
  MC.planFor = JSON.stringify(mcBody());
  ELS['#mc-find'].value = 'co';
  const r = mcRead('weights/y.pt', true);
  if (PENDING[0]) PENDING[0].reject(new Error('연결이 끊겼습니다'));
  await r;
  return { names: MC.names.length, weights: MC.weights, sel: bySel(), mine: mineIds(), drop: [...MC.drop],
           hidden: ELS['#mc-cols'].classList.contains('hidden'), info: ELS['#mc-info'].innerHTML, find: ELS['#mc-find'].value,
           readBtn: ELS['#mc-read'].disabled, rekeep: MC.rekeep ?? null, ...btn() };
}

async function keepFailsThenEdit() {
  // 실패한 뒤 사람이 5 를 고른다 — 고른 것 전부를 그대로 묻지 않고(9 는 옛 class_map 으로 서버가 처음 고른 것) 그 파일을 다시 얹는
  // 읽기로 읽어, 새로 처음 고른 것(9 → vehicle) 위에 고친 줄(3·5)과 지울 별칭을 얹고 그 본문으로 묻는다
  const failed = await failKeep();
  MC.sel.set(5, 'bus'); mark(5, 'bus'); mcSchedule();
  const during = { reading: MC.reading, keep: MC.keep, reads: calls.filter((c) => c[0] === 'api').map((c) => c[3]) };
  res(1, { ...READ([{ model: 9, name: 'vehicle' }]), names: VAN });
  await tick(); await tick(); await tick();
  const read = { sel: bySel(), mine: mineIds(), drop: [...MC.drop], find: ELS['#mc-find'].value, rekeep: MC.rekeep ?? null,
                 info: ELS['#mc-info'].innerHTML, ...btn() };
  await wait(250);
  res(2, PLAN('다시 얹은 것'));
  await tick(); await tick();
  return { failed, during, read, asks: asks(), after: btn() };
}

async function keepFailsThenRead(path, answered) {
  // 실패한 뒤 사람이 경로 칸의 파일을 '클래스 읽기' 로 읽는다 — 그 파일이면(경로 글자가 달라도 서버가 돌려준 경로가 같으면) 다시
  // 얹고, 다른 파일이면 사람이 시작한 읽기답게 고친 것을 버린다
  await failKeep();
  ELS['#mc-path'].value = path;
  const r = mcReadChosen();
  res(1, { ...READ([{ model: 9, name: 'vehicle' }]), names: VAN, path: answered, file: answered.split('/').pop() });
  await r;
  const read = { sel: bySel(), mine: mineIds(), drop: [...MC.drop], weights: MC.weights, chosen: MC.chosen ?? null,
                 rekeep: MC.rekeep ?? null, info: ELS['#mc-info'].innerHTML, ...btn() };
  await wait(250);                    // 다시 얹었으면 그 본문으로 다시 묻는다(0.2초 모아서)
  return { ...read, asks: asks().length };
}

async function keepFailsTwice() {
  // 실패한 뒤 같은 파일을 '클래스 읽기' 로 다시 읽었는데 또 실패한다 — 그 읽기도 다시 얹는 읽기라 고친 것을 그대로 두고 그 파일을 계속
  // 기억한다(사람이 시작한 읽기의 실패처럼 목록을 숨기고 읽은 가중치를 비우지 않는다)
  await failKeep();
  ELS['#mc-path'].value = 'weights/y.pt';
  const r = mcReadChosen();
  if (PENDING[1]) PENDING[1].reject(new Error('또 끊겼습니다'));
  await r;
  return { names: MC.names.length, weights: MC.weights, sel: bySel(), mine: mineIds(), drop: [...MC.drop],
           hidden: ELS['#mc-cols'].classList.contains('hidden'), info: ELS['#mc-info'].innerHTML, rekeep: MC.rekeep ?? null,
           ...btn() };
}

// ---- 5935117 독립 검증 (2026-12-05) — 코드가 채운 지금 시작 모델을 다시 읽는 것은 고른 것이 아니다(mp-1)·실패한 다시 얹기 뒤(mp-2·mp-4)
const OLD = 'weights/old.pt';
// 읽기 요청(고른 것 없이 경로만)의 경로들
const reads = () => calls.filter((c) => c[0] === 'api' && c[1] === '/api/model/plan' && !('picks' in (c[3] ?? {})))
                         .map((c) => c[3].weights);
const at = (path, picks = [], names = NAMES) => ({ ...READ(picks), names, path, file: path.split('/').pop() });

async function chosenOf(path, answered, before = {}) {
  // 코드가 지금 시작 모델(old.pt)을 채워 읽은 창에서 경로 칸의 path 를 사람이 읽는다(mcReadChosen) — 읽기 전·답을 받은 뒤 고른 모델인가
  fresh();
  setMC({ filled: new Set([OLD]), weights: OLD, ...before });
  ELS['#mc-path'].value = path;
  const r = mcReadChosen();
  const during = MC.chosen;
  if (answered) res(0, at(answered));
  await r;
  return { during, after: MC.chosen, reads: reads(), toasts: toasts() };
}

async function chosenNameOnly() {
  // 설정의 시작 모델이 이름만 적혔다(model.base: yolo26m.pt) — 코드가 그 글자로 읽으면 서버는 weights/yolo26m.pt 로 돌려준다. 그 뒤 목록에서
  // 그 파일을 골라도(글자가 다르다) 고른 모델이 아니다
  fresh();
  setMC({ filled: new Set(['yolo26m.pt']), weights: '' });
  const code = mcRead('yolo26m.pt');
  res(0, at('weights/yolo26m.pt'));
  await code;
  ELS['#mc-path'].value = 'weights/yolo26m.pt';
  const r = mcReadChosen();
  const during = MC.chosen;
  res(1, at('weights/yolo26m.pt'));
  await r;
  return { during, after: MC.chosen, filled: [...(MC.filled ?? [])].sort(), reads: reads() };
}

// ---- 0937f1a 독립 재검증 (2026-12-05) — 지금 시작 모델을 다시 읽은 것은 답을 받을 때도 알아본다(sm-1)
async function chosenLateFilled(path) {
  // 지금 설정(GET model)이 오기 전에 사람이 경로 칸의 path 를 읽는다 — 그때는 MC.filled 가 비어 고른 모델이다. 답이 오기 전에 지금 설정이
  // 와(이름만 적힌 old.pt, 서버의 글 weights/old.pt — openModelChange 가 MC.filled 를 채운다) 답을 받는다. 그 시작 모델이면 고른 것에서 뺀다
  fresh();
  setMC({ filled: new Set(), weights: '' });
  ELS['#mc-path'].value = path;
  const r = mcReadChosen();
  const during = MC.chosen;
  MC.filled = new Set(['old.pt', OLD]);
  res(0, at(path === 'old.pt' ? OLD : path));
  await r;
  return { during, after: MC.chosen, filled: [...MC.filled].sort() };
}

async function chosenSame(same) {
  // 서버가 글자를 맞춰 주지 않는 같은 파일 — 사용자 데이터 밖의 지금 시작 모델(설정·서버의 글 D:/Ext/Model_X.pt)을 다른 대소문자로 적어
  // 읽었다(답의 path 도 적은 그대로다). 서버가 지금 시작 모델이라고 답하면(same) 고른 모델이 아니다
  fresh();
  setMC({ filled: new Set(['D:/Ext/Model_X.pt']), weights: 'D:/Ext/Model_X.pt' });
  ELS['#mc-path'].value = 'd:/ext/model_x.pt';
  const r = mcReadChosen();
  const during = MC.chosen;
  res(0, { ...at('d:/ext/model_x.pt'), same });
  await r;
  return { during, after: MC.chosen };
}

async function failNewBase(path = 'weights/z.pt', o = {}) {
  // 코드가 채운 옛 시작 모델(old.pt)에서 줄 3 을 고치고 별칭 하나를 지우기로 고른 창 — 바꾸기가 끝나 바꾼 시작 모델(x.pt)을 다시 얹는 읽기로
  // 읽다 실패한다. 실패한 파일(x.pt)과 지금 목록의 가중치(MC.weights = old.pt)가 다르다. 경로 칸은 path(사람이 적어 둔 다른 경로 —
  // mcRefresh 는 적은 글을 덮지 않는다)
  fresh();
  setMC({ weights: OLD, names: VAN, sel: new Map([[3, 'cone2'], [9, 'car']]), mine: [[3, 'cone']], drop: new Set(['pylon']),
          plan: PLAN('앞'), filled: new Set([OLD]), ...o });
  MC.planFor = JSON.stringify(mcBody());
  ELS['#mc-path'].value = path;
  const r = mcRead('weights/x.pt', true);
  if (PENDING[0]) PENDING[0].reject(new Error('연결이 끊겼습니다'));
  await r;
  return { weights: MC.weights, rekeep: MC.rekeep ?? null, info: ELS['#mc-info'].innerHTML, sel: bySel(), mine: mineIds(),
           drop: [...MC.drop], hidden: ELS['#mc-cols'].classList.contains('hidden'), ...btn() };
}

async function failNewBaseThenEdit() {
  // 실패한 뒤 줄 5 를 고른다 — 실패한 그 파일(x.pt)을 다시 얹는 읽기로 읽는다. 지금 목록의 옛 시작 모델(old.pt)을 읽으면 그리로 되돌리는
  // '바꾸기' 가 켜진다(mp-4)
  const failed = await failNewBase();
  MC.sel.set(5, 'bus'); mark(5, 'bus'); mcSchedule();
  const asked = reads();
  res(1, at('weights/x.pt', [{ model: 9, name: 'vehicle' }], VAN));
  await tick(); await tick(); await tick();
  const read = { weights: MC.weights, sel: bySel(), mine: mineIds(), drop: [...MC.drop], rekeep: MC.rekeep ?? null,
                 info: ELS['#mc-info'].innerHTML };
  await wait(250);
  return { failed, asked, read, asks: asks() };
}

async function failNewBaseThenReadOther(o = {}) {
  // 실패한 뒤 '클래스 읽기' — 경로 칸의 다른 파일(z.pt)을 읽는다. 고친 것은 버리지만 무엇을 몇 개 버렸는지 창에 적는다(mp-2)
  const failed = await failNewBase('weights/z.pt', o);
  const r = mcReadChosen();
  res(1, at('weights/z.pt', [{ model: 9, name: 'vehicle' }], VAN));
  await r;
  return { failed, asked: reads(), weights: MC.weights, sel: bySel(), mine: mineIds(), drop: [...MC.drop],
           rekeep: MC.rekeep ?? null, info: ELS['#mc-info'].innerHTML, toasts: toasts(), ...btn() };
}

(async () => {
  const out = {};
  out.staleAnswer = await guard(staleAnswer);
  out.staleError = await guard(staleError);
  out.applyGate = await guard(applyGate);
  out.keepMerge = await guard(keepMerge);
  out.editsWhileReading = await guard(editsWhileReading);
  out.keepUnchanged = await guard(keepUnchanged);
  out.keepGone = await guard(keepGone);
  out.keepSameIdOtherName = await guard(keepSameIdOtherName);
  out.keepFailsThenEdit = await guard(keepFailsThenEdit);
  out.keepFailsSame = await guard(() => keepFailsThenRead('weights/y.pt', 'weights/y.pt'));
  out.keepFailsSpelled = await guard(() => keepFailsThenRead('./weights/y.pt', 'weights/y.pt'));
  out.keepFailsOther = await guard(() => keepFailsThenRead('weights/z.pt', 'weights/z.pt'));
  out.keepFailsTwice = await guard(keepFailsTwice);
  out.chosen = {};
  for (const [name, path, answered, before] of [['same', OLD, OLD], ['spelled', './weights/old.pt', OLD],
                                                ['other', 'weights/y.pt', 'weights/y.pt'], ['empty', '', null],
                                                ['emptyAfterPick', '', null, { chosen: true, weights: 'weights/y.pt' }],
                                                ['backToFilled', OLD, OLD, { chosen: true, weights: 'weights/y.pt' }]]) {
    out.chosen[name] = await guard(() => chosenOf(path, answered, before));
  }
  out.chosenNameOnly = await guard(chosenNameOnly);
  out.chosenLateFilled = { start: await guard(() => chosenLateFilled('old.pt')),
                           other: await guard(() => chosenLateFilled('weights/y.pt')) };
  out.chosenSame = { yes: await guard(() => chosenSame(true)), no: await guard(() => chosenSame(false)) };
  out.failNewBaseThenEdit = await guard(failNewBaseThenEdit);
  out.failNewBaseThenReadOther = await guard(failNewBaseThenReadOther);
  // 고친 것 없이(고른 모델만) 다시 읽다 실패한 창 — 다른 파일을 읽어도 버린 것이 없으니 적지 않는다
  out.failNoEditsThenReadOther = await guard(() => failNewBaseThenReadOther({ mine: [], drop: new Set(), chosen: true }));
  console.log(JSON.stringify(out));
})();
"""


@pytest.fixture(scope="module")
def flow(tmp_path_factory) -> dict:
    node = find_node()
    if node is None:
        pytest.skip("node 가 없어 화면(JS) 쪽을 돌릴 수 없습니다")
    src = (WEB / "project.js").read_text(encoding="utf-8")
    app = (WEB / "app.js").read_text(encoding="utf-8")
    script = "\n".join([
        js_const_lines(app, "esc"),
        js_const_lines(src, "MC"),
        *(js_function(src, f) for f in ("mcPicks", "mcBody", "mcReadChosen", "mcRead", "mcSchedule", "mcRenderFoot", "mcApply")),
        MC_FLOW,
    ])
    return run_node(node, script, tmp_path_factory.mktemp("mcflow"))


def _body(*picks, drop=()):
    return {"weights": "weights/y.pt", "picks": [{"model": m, "name": n} for m, n in picks], "drop_aliases": list(drop)}


def test_model_change_drops_a_preview_of_what_was_picked_before(flow):
    """미리 보기 요청을 낸 뒤 더 고쳤으면 그 요청의 답은 버린다 — 0.2초 모으는 사이에 와도(77be829 독립 검증 mp-1: 표를 타이머가 돌 때
    올려, 그 사이에 온 앞 요청의 답으로 '바꾸기' 가 켜졌다 — 확인 창은 그 낡은 미리 보기로, 보내는 것은 지금 고른 것으로 만들었다)."""
    s = flow["staleAnswer"]
    assert s["during"] == {"pending": True, "disabled": True, "plan": None, "asks": 1}
    assert s["after"] == {"pending": False, "disabled": False, "plan": "3 과 5"}
    assert s["asks"] == [_body((3, "cone")), _body((3, "cone"), (5, "bus"))]


def test_model_change_ignores_a_failed_preview_of_what_was_picked_before(flow):
    """미리 보기를 묻고 나서 더 고쳤으면 그 요청의 실패도 알리지 않는다 — 지금 고른 것의 미리 보기가 아니다(77be829 독립 검증 mp-1: 표를
    타이머가 돌 때 올리면 그 실패가 '미리 보기를 받지 못했습니다' 로 뜨고 기다리는 표시를 내렸다. 답이 오면 지금 고른 것과 본문을 견주는
    검사(mp-4)도 낡은 답을 버리지만, 실패에는 견줄 본문이 없다)."""
    s = flow["staleError"]
    assert s["during"] == {"pending": True, "disabled": True, "plan": None, "problems": ""}
    assert s["after"] == {"pending": False, "disabled": False, "plan": "3 과 5"} and s["asks"] == 2


def test_model_change_sends_only_what_its_preview_answered(flow):
    """바꾸기는 미리 보기가 답한 본문(MC.planFor)과 지금 고른 것이 같을 때만 보낸다 — 다르면 묻지도 보내지도 않고 지금 고른 것으로 다시
    묻는다(그 답을 받으면 그것으로 묻고 보낸다)."""
    s = flow["applyGate"]
    assert s["before"] == {"pending": False, "disabled": False, "plan": "3 과 5"}
    assert s["silent"] == {"pending": False, "disabled": True, "plan": "3 과 5"}
    assert s["gated"] == {"pending": True, "disabled": True, "plan": "3 과 5", "confirms": 0, "puts": 0}
    assert s["ready"] == {"pending": False, "disabled": False, "plan": "cone9"}
    assert s["asks"] == [_body((3, "cone9"), (5, "bus"))]
    assert s["confirms"] == 1 and s["put"] == _body((3, "cone9"), (5, "bus"))


def test_model_change_reread_puts_back_only_what_the_person_changed(flow):
    """바꾸기가 끝난 뒤의 다시 읽기는 새 class_map 으로 서버가 처음 고른 것 위에 사람이 고친 줄(이름·풀기)과 지울 별칭만 다시 얹고, 그
    본문으로 다시 묻는다 — 고치지 않은 줄은 새로 처음 고른 것을 받는다(77be829 독립 검증 mp-2: 전에는 고른 것 전부를 그대로 다시 물어,
    옛 class_map 으로 처음 고른 줄이 첫 바꾸기의 별칭을 사람 모르게 되돌렸다). 찾기 글은 그대로, 다시 물은 답이 올 때까지 바꾸기는
    꺼진다. 다시 얹어 다시 묻는 갈래에서도 '클래스 읽기' 단추는 다시 켜진다(그 갈래는 다시 묻기가 표를 올려 읽기의 finally 가 단추를 켜지
    않는다 — 3988424 독립 검증 mp-3: 읽기가 켜는 줄을 빼도 몰랐다)."""
    s = flow["keepMerge"]
    assert s["during"] == {"reading": "weights/y.pt", "keep": True, "pending": True, "disabled": True, "plan": "앞"}
    r = s["read"]
    assert r["sel"] == [[3, "cone2"], [9, "vehicle"]]          # 3 은 고친 이름, 5 는 푼 그대로, 9 는 새로 처음 고른 것
    assert r["mine"] == [3, 5] and r["drop"] == ["pylon"] and r["find"] == "co"
    assert (r["reading"], r["keep"], r["pending"], r["disabled"], r["plan"], r["lists"]) == ("", False, True, True, None, 1)
    assert s["asks"] == [_body((3, "cone2"), (9, "vehicle"), drop=["pylon"])]
    assert r["readBtn"] is False
    assert s["after"] == {"pending": False, "disabled": False, "plan": "다시 얹은 것", "readBtn": False}


def test_model_change_keeps_what_was_changed_while_rereading(flow):
    """다시 읽는 동안 고른 것·푼 것·지울 별칭도 읽기가 끝날 때 다시 얹는다(77be829 독립 검증 mp-5: 전에는 손대지 않은 창의 다시 읽기가
    그 사이 고른 것을 읽기가 끝날 때 말없이 지웠다). 읽는 동안에는 다시 묻지 않는다."""
    s = flow["editsWhileReading"]
    assert s["whileReading"] == 1                               # 읽기의 요청 하나뿐
    assert s["read"] == {"sel": [[3, "cone"]], "mine": [3, 5], "drop": ["pylon"], "pending": True, "disabled": True, "plan": None,
                         "readBtn": False}
    assert s["asks"] == [_body((3, "cone"), drop=["pylon"])]


def test_model_change_reread_without_changes_uses_its_answer(flow):
    """고친 것이 없는 다시 읽기는 서버가 새로 처음 고른 그대로이고, 그 읽기의 답이 곧 미리 보기다 — 다시 묻지 않는다. 그 갈래도 새로
    읽은 목록을 그린다(3988424 독립 검증 mp-5)."""
    s = flow["keepUnchanged"]
    assert s == {"sel": [[5, "coach"]], "pending": False, "disabled": False, "plan": "읽기", "asks": 0, "plans": 1, "lists": 1}


def test_model_change_reread_drops_an_edit_for_a_class_the_model_no_longer_has(flow):
    """다시 얹는 읽기에서 사람이 고친 번호가 새로 읽은 모델에 없으면(같은 경로의 파일을 그새 다른 모델로 바꿨다) 그 줄은 얹지 않는다 —
    얹으면 목록에 없는(그래서 풀 수도 없는) 모델 클래스를 보내, 미리 보기가 '모델에 7번 클래스가 없습니다' 로 바꾸기를 끈 채 둔다
    (classmap.plan_model_change). 남은 것이 서버가 처음 고른 그대로면 그 읽기의 답을 쓴다. 못 얹은 것은 알린다."""
    s = flow["keepGone"]
    assert s["read"] == {"sel": [[5, "bus"]], "mine": [], "pending": False, "disabled": False, "plan": "읽기"}
    assert s["asks"] == 0 and s["plans"] == 1 and s["lists"] == 1
    assert s["toasts"] == [["다시 읽은 모델에는 그 클래스가 없어 고친 것을 얹지 못했습니다: 7 tram", True]]


def test_model_change_reread_does_not_put_an_edit_on_another_class_with_the_same_number(flow):
    """다시 얹는 읽기는 번호와 그 줄의 모델 클래스 이름이 둘 다 같은 줄에만 고친 것을 얹는다 — 같은 경로의 파일이 그새 다른 모델로
    바뀌어 번호는 남고 클래스가 달라졌으면 얹지 않고 알린다(2026-12-05 3988424 독립 검증 mp-4: 번호만 보아 'tram' 에 적은 이름
    'tram2' 를 새 모델의 7번 'bicycle' 에 얹어 보냈다 — 그대로 바꾸면 bicycle 예측이 tram2 로 들어간다)."""
    s = flow["keepSameIdOtherName"]
    assert s["read"] == {"sel": [[5, "bus"]], "mine": [], "pending": False, "disabled": False, "plan": "읽기"}
    assert s["asks"] == 0
    assert s["toasts"] == [["다시 읽은 모델에는 그 클래스가 없어 고친 것을 얹지 못했습니다: 7 tram", True]]


def test_model_change_failed_reread_keeps_what_was_changed(flow):
    """바꾸기가 끝난 뒤의 다시 얹는 읽기가 실패해도 목록·고른 것·고친 줄·지울 별칭·찾기 글을 그대로 두고 바꾸기만 끈다. 그 뒤 줄을 고치면
    고른 것 전부를 그대로 묻지 않고(나머지 줄은 옛 class_map 으로 서버가 처음 고른 것) 그 파일을 다시 얹는 읽기로 읽어 그 위에 얹는다
    (2026-12-05 3988424 독립 검증 mp-2: 전에는 목록을 숨기고 읽은 가중치를 비워 다시 묻지도 못했고, 다음 읽기가 고른 것을 말없이
    지웠다)."""
    s = flow["keepFailsThenEdit"]
    f = s["failed"]
    assert (f["names"], f["weights"], f["hidden"], f["readBtn"], f["rekeep"]) == (4, "weights/y.pt", False, False, "weights/y.pt")
    assert f["sel"] == [[3, "cone2"], [9, "car"]] and f["mine"] == [3] and f["drop"] == ["pylon"] and f["find"] == "co"
    assert (f["pending"], f["disabled"], f["plan"]) == (False, True, None)
    assert "다시 읽지 못했습니다: 연결이 끊겼습니다" in f["info"] and "그대로 두었습니다" in f["info"]
    d = s["during"]
    assert d["reading"] == "weights/y.pt" and d["keep"] is True
    assert d["reads"] == [{"weights": "weights/y.pt"}, {"weights": "weights/y.pt"}]      # 고른 것 없이 경로만 — 다시 읽기다
    r = s["read"]
    assert r["sel"] == [[3, "cone2"], [5, "bus"], [9, "vehicle"]] and r["mine"] == [3, 5] and r["drop"] == ["pylon"]
    assert r["find"] == "co" and r["rekeep"] == "" and (r["pending"], r["disabled"], r["plan"]) == (True, True, None)
    # 고친 것을 다시 얹었다 — '버렸습니다' 를 띄우지 않는다(2026-12-05 0937f1a 독립 재검증 sm-4: 그 안내의 다시 얹는 읽기 막을 빼도 몰랐다)
    assert "<b>y.pt</b>" in r["info"] and "버렸습니다" not in r["info"]
    assert s["asks"] == [_body((3, "cone2"), (5, "bus"), (9, "vehicle"), drop=["pylon"])]
    assert s["after"] == {"pending": False, "disabled": False, "plan": "다시 얹은 것"}


@pytest.mark.parametrize("case", ["keepFailsSame", "keepFailsSpelled"])
def test_model_change_reading_the_failed_file_again_puts_the_edits_back(flow, case):
    """다시 얹는 읽기가 실패한 뒤 사람이 그 파일을 '클래스 읽기' 로 다시 읽으면 고친 것을 다시 얹는다 — 경로 글자가 달라도 서버가 돌려준
    경로가 같으면 같은 파일이다(mp-2). 그 읽기는 사람이 고른 것이다(MC.chosen). 다시 얹었으니 '버렸습니다' 를 띄우지 않는다(2026-12-05
    0937f1a 독립 재검증 sm-4: 그 안내가 다시 얹는 읽기(again)를 보지 않거나 경로 글자로만(retry) 보게 해도 몰랐다 — 그 판은 다시 얹은 창에
    빨간 '버렸습니다' 를 남겼다)."""
    s = flow[case]
    assert s["sel"] == [[3, "cone2"], [9, "vehicle"]] and s["mine"] == [3] and s["drop"] == ["pylon"], case
    assert (s["weights"], s["chosen"], s["rekeep"], s["asks"]) == ("weights/y.pt", True, "", 1), case
    assert "<b>y.pt</b>" in s["info"] and "버렸습니다" not in s["info"], case


def test_model_change_reading_another_file_after_a_failed_reread_drops_the_edits(flow):
    """실패한 뒤 다른 파일을 읽으면 사람이 시작한 읽기답게 고친 것을 버리고 그 모델에서 서버가 처음 고른 것으로 시작한다(얹지 않는다)."""
    s = flow["keepFailsOther"]
    assert s["sel"] == [[9, "vehicle"]] and s["mine"] == [] and s["drop"] == []
    assert (s["weights"], s["chosen"], s["rekeep"], s["asks"], s["plan"], s["disabled"]) == \
        ("weights/z.pt", True, "", 0, "읽기", False)


def test_model_change_failed_file_failing_again_still_keeps_the_edits(flow):
    """실패한 파일을 '클래스 읽기' 로 다시 읽었는데 또 실패해도 그 읽기는 다시 얹는 읽기다 — 고친 것과 목록을 그대로 두고 그 파일을 계속
    기억한다(3988424 독립 검증 mp-2 의 고침에서 돌연변이로 찾은 빈틈: 실패한 파일을 다시 읽는 것을 다시 얹는 읽기로 보지 않게 해도
    테스트가 통과했다 — 그러면 둘째 실패가 목록을 숨기고 고친 것을 버린다)."""
    s = flow["keepFailsTwice"]
    assert (s["names"], s["weights"], s["hidden"], s["rekeep"]) == (4, "weights/y.pt", False, "weights/y.pt")
    assert s["sel"] == [[3, "cone2"], [9, "car"]] and s["mine"] == [3] and s["drop"] == ["pylon"]
    assert (s["pending"], s["disabled"], s["plan"]) == (False, True, None)
    assert "다시 읽지 못했습니다: 또 끊겼습니다" in s["info"]


# ---- 5935117 독립 검증 (2026-12-05)

def test_model_change_rereading_the_code_filled_model_is_not_a_pick(flow):
    """사람이 시작한 읽기(`mcReadChosen`)는 코드가 창을 열 때 채워 읽은 지금 시작 모델(MC.filled)이면 고른 모델이 아니다 — 경로 글자가
    같으면 읽기 전에, 다른 글자로 적은 같은 파일('./…', 이름만 적힌 시작 모델을 목록의 경로로)은 서버가 돌려준 경로로 안다. 다른 모델은
    고른 것이고, 고른 뒤 그 모델로 돌아가면 다시 고른 것이 아니다(2026-12-05 5935117 독립 검증 mp-1: 전에는 경로 칸이 비지 않았으면 늘
    고른 모델이라, 바꾸기가 끝난 뒤 옛 시작 모델을 다시 얹는 읽기로 읽고 그리로 되돌리는 '바꾸기' 를 켰다)."""
    c = flow["chosen"]
    assert (c["same"]["during"], c["same"]["after"], c["same"]["reads"]) == (False, False, ["weights/old.pt"])
    # 다른 글자로 적은 같은 파일 — 읽기 전에는 모른다(그동안 바꾸기가 끝나면 그 읽기를 그대로 다시 읽는다), 답이 오면 고른 것이 아니다
    assert (c["spelled"]["during"], c["spelled"]["after"]) == (True, False)
    assert (c["other"]["during"], c["other"]["after"], c["other"]["reads"]) == (True, True, ["weights/y.pt"])
    assert (c["backToFilled"]["during"], c["backToFilled"]["after"]) == (False, False)
    n = flow["chosenNameOnly"]
    assert n["filled"] == ["weights/yolo26m.pt", "yolo26m.pt"] and n["reads"] == ["yolo26m.pt", "weights/yolo26m.pt"]
    assert (n["during"], n["after"]) == (False, False)


def test_model_change_reading_the_start_model_is_not_a_pick_when_its_answer_shows_it(flow):
    """사람이 시작한 읽기가 지금 시작 모델이었는지는 답을 받을 때도 다시 본다 — (1) 지금 설정이 오기 전에 시작해(그때는 MC.filled 가
    비었다) 답이 그 뒤에 오면, 읽은 글이 이제 MC.filled 에 있으니 고른 모델이 아니다(그 전에 끝난 읽기는 서버의 same 이 알린다). (2) 서버가
    글자를 맞춰 주지 않는 같은 파일(사용자 데이터 밖의 시작 모델을 다른 대소문자로)은 서버가 지금 시작 모델이라고 답하면(same) 고른 모델이
    아니다. 다른 모델이나 same 이 거짓인 답은 그대로 고른 모델이다(2026-12-05 0937f1a 독립 재검증 sm-1: 전에는 답의 경로만, 그것도 읽은
    글이 MC.filled 에 없을 때만 보아 둘 다 고른 모델로 남았다 — 바꾸는 동안 다시 연 창이면 바꾸기가 끝날 때 옛 시작 모델로 되돌리는
    '바꾸기' 를 켰다)."""
    late = flow["chosenLateFilled"]
    assert (late["start"]["during"], late["start"]["after"]) == (True, False)
    assert late["start"]["filled"] == ["old.pt", "weights/old.pt"]
    assert (late["other"]["during"], late["other"]["after"]) == (True, True)
    same = flow["chosenSame"]
    assert (same["yes"]["during"], same["yes"]["after"]) == (True, False)
    assert (same["no"]["during"], same["no"]["after"]) == (True, True)


def test_model_change_empty_path_read_keeps_whether_a_model_was_picked(flow):
    """경로 칸이 빈 '클래스 읽기' 는 아무것도 읽지 않고(알림만) 고른 모델인지도 바꾸지 않는다 — 빈 칸은 고른 것이 아니고, 이미 고른 모델은
    그대로다(2026-12-05 5935117 독립 검증 mp-5: 경로 칸이 빈 읽기를 아무 테스트도 하지 않았다)."""
    c = flow["chosen"]
    empty = [["가중치 파일 경로를 적거나 목록에서 고르세요", True]]
    assert c["empty"] == {"during": False, "after": False, "reads": [], "toasts": empty}
    assert c["emptyAfterPick"] == {"during": True, "after": True, "reads": [], "toasts": empty}


def _x_body(*picks, drop=()):
    return {"weights": "weights/x.pt", "picks": [{"model": m, "name": n} for m, n in picks], "drop_aliases": list(drop)}


def test_model_change_failed_reread_of_the_new_base_rereads_that_file(flow):
    """코드가 채운 옛 시작 모델에서 고친 창이 바꾼 시작 모델(x.pt)을 다시 얹는 읽기로 읽다 실패하면 그 파일(x.pt)을 기억하고 — 지금 목록의
    가중치(MC.weights = old.pt)가 아니라 — 줄을 고치면 그 파일을 다시 읽어 고친 것을 얹는다(2026-12-05 5935117 독립 검증 mp-4: 실패한
    경로와 MC.weights 가 늘 같은 경우만 시험해, 둘을 바꿔 쓰는 돌연변이가 살았다 — 그 판은 옛 시작 모델을 읽어 그리로 되돌리는 '바꾸기' 를
    켰다)."""
    s = flow["failNewBaseThenEdit"]
    f = s["failed"]
    assert (f["weights"], f["rekeep"], f["hidden"]) == ("weights/old.pt", "weights/x.pt", False)
    assert f["sel"] == [[3, "cone2"], [9, "car"]] and f["mine"] == [3] and f["drop"] == ["pylon"]
    assert s["asked"] == ["weights/x.pt", "weights/x.pt"]                    # 실패한 읽기, 줄을 고친 뒤의 다시 읽기 — 둘 다 x.pt
    r = s["read"]
    assert r["weights"] == "weights/x.pt" and r["rekeep"] == ""
    assert r["sel"] == [[3, "cone2"], [5, "bus"], [9, "vehicle"]] and r["mine"] == [3, 5] and r["drop"] == ["pylon"]
    assert "<b>x.pt</b>" in r["info"] and "버렸습니다" not in r["info"]       # 다시 얹었다(2026-12-05 0937f1a 독립 재검증 sm-4)
    assert s["asks"] == [_x_body((3, "cone2"), (5, "bus"), (9, "vehicle"), drop=["pylon"])]


def test_model_change_failed_reread_names_the_file_and_reports_dropped_edits(flow):
    """다시 얹는 읽기가 실패한 안내는 실패한 파일을 적고 그 파일을 다시 읽는 길(줄 고치기·경로 칸을 그 파일로 두고 '클래스 읽기')만
    권한다 — 경로 칸에는 사람이 적은 다른 경로가 있을 수 있다. 그래도 '클래스 읽기' 로 경로 칸의 다른 파일을 읽으면 고친 것은 버리되
    무엇을 몇 개 버렸는지 창에 적는다. 버린 것이 없으면 적지 않는다(2026-12-05 5935117 독립 검증 mp-2: 전에는 안내가 파일 이름 없이
    '같은 파일을 클래스 읽기로' 를 권해, 그 단추가 경로 칸의 다른 파일을 읽고 고친 줄·이름을 알림 없이 버렸다)."""
    s = flow["failNewBaseThenReadOther"]
    info = s["failed"]["info"]
    assert "다시 읽지 못했습니다: 연결이 끊겼습니다" in info and "<b>weights/x.pt</b>" in info
    assert "경로 칸을 이 파일로 두고 '클래스 읽기'" in info and "경로 칸의 다른 파일을 읽으면 고친 것은 버립니다" in info
    assert "같은 파일을 '클래스 읽기' 로 다시 읽거나" not in info               # 경로 칸이 무엇이든 '클래스 읽기' 를 권하던 글
    assert s["asked"] == ["weights/x.pt", "weights/z.pt"]
    assert (s["weights"], s["sel"], s["mine"], s["drop"], s["rekeep"]) == ("weights/z.pt", [[9, "vehicle"]], [], [], "")
    assert (s["pending"], s["disabled"], s["plan"]) == (False, False, "읽기")
    assert ('<div class="err">다시 읽지 못한 weights/x.pt 에서 고친 것(고친 줄 1개·지울 별칭 1개)은 버렸습니다 — 다른 파일을 읽어 이 모델에서 '
            '서버가 처음 고른 것으로 시작합니다</div>') in s["info"]
    n = flow["failNoEditsThenReadOther"]
    assert n["failed"]["rekeep"] == "weights/x.pt" and n["weights"] == "weights/z.pt"
    assert "버렸습니다" not in n["info"]
