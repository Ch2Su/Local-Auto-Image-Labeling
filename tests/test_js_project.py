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
