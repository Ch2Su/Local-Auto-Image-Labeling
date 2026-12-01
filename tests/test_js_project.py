"""새 프로젝트 대화상자(project.js)의 미리 검사가 서버 규칙과 같은가 (2026-11-29).

화면의 `npPlan`·`npNameProblem`·`npProjectNameProblem` 은 서버의 `classmap.plan_classes`·`classmap.name_problem`·
`projects.name_form_problem` 을 옮긴 것이다(고치면 둘 다). 같은 입력을 node 와 Python 에 주고 클래스 목록·class_map·문제
글을 견준다. 상수(이름 한도·쓸 수 없는 이름)도 같은 값인지 본다. 서버가 다시 검사하므로 어긋나도 잘못 만들어지지는 않지만,
화면이 '만들기' 를 막거나 풀어 주는 때가 서버와 달라진다.
"""

from __future__ import annotations

import json

import pytest

from autolabel import classmap, projects
from helpers import WEB, run_node
from test_js_parity import find_node, js_const, js_function

PARTS = ("npNorm", "npNameProblem", "npProjectNameProblem", "npPlan")
CONSTS = ("NP_NAME_MAX", "NP_PROJECT_RE", "NP_PROJECT_MAX", "NP_RESERVED")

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
