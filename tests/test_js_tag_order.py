"""라벨링 화면 오른쪽 태그 목록의 순서 (app.js, 2026-12-07 사용자 요청 — 같은 CCTV 를 여러 장 할 때 떨어진 태그를 찾지 않게).

지키는 것:

- **이 이미지에 붙은 태그가 맨 위**, 그다음 **차례(`S.tagPick.ids`)에 든 태그가 그 차례대로**, 나머지는 서버가 준 순서(이름순)
  그대로다(`tagOrder`). 붙은 태그끼리도 차례가 먼저다.
- 차례는 **최근 이미지 우선**이다(`pickAfter`): 한 이미지에서 붙인 태그가 한 묶음이고, 가장 최근에 태그를 붙인 이미지의 묶음이 맨 위
  (그 안은 누른 차례), 그 아래로 그 전 이미지들의 묶음이 최근 것부터 이어진다. 지금 묶음에 이미 든 태그는 다시 붙여도 그 자리에 둔다.
  사용자와 정한 표: A 에 day·Japan·snow → day, Japan, snow / 같은 CCTV 의 B 에 같은 셋 → 그대로 / 다른 CCTV 의 C 에 night·Korea →
  night, Korea, day, Japan, snow / D 에 night·Korea·rain → night, Korea, rain, day, Japan, snow.
- 붙이는 길은 칸(`toggleImageTag` 의 on)과 T(`tagAndNext`) 둘이고 둘 다 그 이미지 id 를 넘긴다. 떼기는 적지 않는다. 차례는 localStorage 에
  프로젝트 주소별로 남고(`loadTagPick` — 깨진 값은 비우고, 처음 판의 목록 꼴도 읽는다), 지운 태그는 `loadTags` 가 뺀다(`pickPrune` —
  지금 묶음의 길이도 줄인다). 목록은 `renderTagList` 가 이 순서로 그린다.

함수는 test_js_parity.py 와 같은 규칙으로 글자로 뗀다 — 이름이나 모양을 바꾸면 아래 목록도 맞출 것.
"""

from __future__ import annotations

import json

import pytest

from helpers import WEB, run_node
from test_js_parity import find_node, js_function

APP = (WEB / "app.js").read_text(encoding="utf-8")
TAGS = [  # 서버의 순서(이름순, 대소문자 무시)
    {"id": 1, "name": "Canada"}, {"id": 2, "name": "Costa Rica"}, {"id": 3, "name": "day"}, {"id": 4, "name": "fog"},
    {"id": 5, "name": "Japan"}, {"id": 6, "name": "Korea"}, {"id": 7, "name": "night"}, {"id": 8, "name": "rain"},
    {"id": 9, "name": "snow"},
]
NAME = {t["id"]: t["name"] for t in TAGS}
DAY, JAPAN, KOREA, NIGHT, RAIN, SNOW = 3, 5, 6, 7, 8, 9


@pytest.fixture(scope="module")
def node() -> str:
    found = find_node()
    if found is None:
        pytest.skip("node 가 없어 화면(JS) 쪽을 돌릴 수 없습니다")
    return found


def order(node: str, tmp_path, mine: list[int], pick: list[int]) -> list[str]:
    script = (js_function(APP, "tagOrder") + "\n"
              + f"const tags = {json.dumps(TAGS)};\n"
              + f"console.log(JSON.stringify(tagOrder(tags, new Set({json.dumps(mine)}), {json.dumps(pick)}).map((t) => t.name)));\n")
    return run_node(node, script, tmp_path)


def picks(node: str, tmp_path, steps: list[tuple[int, int]], start: dict | None = None) -> list[dict]:
    """(이미지, 태그) 를 차례로 붙인 뒤마다의 S.tagPick."""
    script = (js_function(APP, "pickAfter") + "\n"
              + f"let p = {json.dumps(start or {'ids': [], 'round': 0, 'img': None})};\n"
              + "const out = [];\n"
              + f"for (const [img, tag] of {json.dumps(steps)}) {{ p = pickAfter(p, tag, img); out.push(p); }}\n"
              + "console.log(JSON.stringify(out));\n")
    return run_node(node, script, tmp_path)


def names(ids: list[int]) -> list[str]:
    return [NAME[i] for i in ids]


def test_order_groups(node, tmp_path):
    pick = [DAY, JAPAN]
    assert order(node, tmp_path, [DAY, JAPAN, SNOW], pick)[:3] == ["day", "Japan", "snow"]
    # 붙은 night·Korea(차례에 없으니 서버 순서) → 차례의 day·Japan → 나머지(서버 순서)
    assert order(node, tmp_path, [NIGHT, KOREA], pick) == ["Korea", "night", "day", "Japan", "Canada", "Costa Rica", "fog", "rain", "snow"]
    assert order(node, tmp_path, [], pick)[:3] == ["day", "Japan", "Canada"]
    # 붙은 것끼리도 차례가 먼저 — Japan 이 앞이면 Japan → day
    assert order(node, tmp_path, [DAY, JAPAN], [JAPAN, DAY])[:2] == ["Japan", "day"]
    assert order(node, tmp_path, [], []) == [t["name"] for t in TAGS]
    assert order(node, tmp_path, [], [99, JAPAN])[:1] == ["Japan"]    # 지운 태그 id 가 남아도 흐트리지 않는다


def test_recent_image_first_user_table(node, tmp_path):
    """사용자와 정한 표 그대로 — A·B 는 같은 CCTV, C·D 는 다른 CCTV."""
    A, B, C, D = 11, 12, 13, 14
    steps = [(A, DAY), (A, JAPAN), (A, SNOW), (B, DAY), (B, JAPAN), (B, SNOW), (C, NIGHT), (C, KOREA),
             (D, NIGHT), (D, KOREA), (D, RAIN)]
    out = picks(node, tmp_path, steps)
    assert names(out[2]["ids"]) == ["day", "Japan", "snow"]
    assert names(out[5]["ids"]) == ["day", "Japan", "snow"]
    assert names(out[6]["ids"]) == ["night", "day", "Japan", "snow"]      # 다른 이미지 — 새 묶음이 맨 위에서 시작
    assert names(out[7]["ids"]) == ["night", "Korea", "day", "Japan", "snow"]
    assert names(out[10]["ids"]) == ["night", "Korea", "rain", "day", "Japan", "snow"]
    assert out[10]["round"] == 3 and out[10]["img"] == D
    # 다음 이미지(태그 없음)의 목록
    assert order(node, tmp_path, [], out[10]["ids"])[:6] == ["night", "Korea", "rain", "day", "Japan", "snow"]


def test_same_round_keeps_place_and_order_within_image(node, tmp_path):
    A, B = 21, 22
    # B 에서 Japan 을 먼저, day 를 다음에 누르면 B 의 차례대로 Japan → day
    out = picks(node, tmp_path, [(A, DAY), (A, JAPAN), (B, JAPAN), (B, DAY)])
    assert names(out[-1]["ids"]) == ["Japan", "day"]
    # 지금 묶음에 이미 든 태그를 다시 붙이면(떼었다 다시) 그 자리 그대로 — 같은 상태를 돌려준다
    out = picks(node, tmp_path, [(A, DAY), (A, JAPAN), (A, SNOW), (A, DAY)])
    assert names(out[-1]["ids"]) == ["day", "Japan", "snow"] and out[-1]["round"] == 3
    # 앞 묶음에 있던 태그를 새 이미지에서 붙이면 새 묶음으로 올라온다(앞 묶음에서는 빠진다)
    out = picks(node, tmp_path, [(A, DAY), (A, JAPAN), (A, SNOW), (B, SNOW)])
    assert names(out[-1]["ids"]) == ["snow", "day", "Japan"] and out[-1]["round"] == 1


def test_prune_and_storage(node, tmp_path):
    script = (
        "const store = {};\n"
        "const localStorage = { getItem: (k) => (k in store ? store[k] : null), setItem: (k, v) => { store[k] = String(v); } };\n"
        "const BASE = '/p/x/';\nconst TAG_PICK_KEY = `tagPick:${BASE}`;\nconst S = { tagPick: { ids: [], round: 0, img: null } };\n"
        + "\n".join(js_function(APP, n) for n in ("loadTagPick", "saveTagPick", "pickAfter", "pickPrune", "notePickedTag")) + "\n"
        "const out = {};\n"
        "notePickedTag(3, 1); notePickedTag(5, 1); notePickedTag(7, 2);\n"
        "out.after = S.tagPick; out.saved = JSON.parse(store[TAG_PICK_KEY]);\n"
        "S.tagPick = null; loadTagPick(); out.loaded = S.tagPick;\n"
        "out.pruned = pickPrune({ ids: [7, 3, 5], round: 2, img: 2 }, { 3: 'day', 5: 'Japan' });\n"
        "store[TAG_PICK_KEY] = '{broken'; loadTagPick(); out.broken = S.tagPick;\n"
        "store[TAG_PICK_KEY] = '[1, \"x\", 2.5, 4, 1]'; loadTagPick(); out.old = S.tagPick;\n"
        "store[TAG_PICK_KEY] = JSON.stringify({ ids: [1, 2], round: 9, img: 'x' }); loadTagPick(); out.clamped = S.tagPick;\n"
        "console.log(JSON.stringify(out));\n")
    out = run_node(node, script, tmp_path)
    assert out["after"] == {"ids": [7, 3, 5], "round": 1, "img": 2}
    assert out["saved"] == out["after"]
    assert out["loaded"] == out["after"]
    assert out["pruned"] == {"ids": [3, 5], "round": 1, "img": 2}       # 지금 묶음의 7 이 빠져 묶음 길이도 1
    assert out["broken"] == {"ids": [], "round": 0, "img": None}
    assert out["old"] == {"ids": [1, 4], "round": 0, "img": None}        # 처음 판의 목록 꼴
    assert out["clamped"] == {"ids": [1, 2], "round": 2, "img": None}


def test_wiring():
    """붙이는 두 길만 그 이미지 id 와 함께 차례를 적고, 목록은 그 순서로 그리고, 지운 태그는 빠지고, 켤 때 읽는다."""
    assert "if (on) notePickedTag(tagId, id);" in js_function(APP, "toggleImageTag")
    assert "notePickedTag(tagId, id);" in js_function(APP, "tagAndNext")
    assert "for (const t of tagOrder(S.tags, mine, S.tagPick.ids))" in js_function(APP, "renderTagList")
    assert "S.tagPick = pickPrune(S.tagPick, S.tagName);" in js_function(APP, "loadTags")
    assert "  loadTagPick();\n" in APP
    assert "const TAG_PICK_KEY = `tagPick:${BASE}`;" in APP
