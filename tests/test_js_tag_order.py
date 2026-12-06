"""라벨링 화면 오른쪽 태그 목록의 순서 (app.js, 2026-12-07 사용자 요청).

지키는 것:

- **이 이미지에 붙은 태그가 맨 위**, 그다음 **이 탭에서 붙인 차례(`S.tagPick`)에 든 태그가 그 차례대로**, 나머지는 서버가 준 순서
  (이름순) 그대로다(`tagOrder`). 붙은 태그끼리도 붙인 차례가 먼저다. 사용자가 든 예: day 를 먼저, Japan 을 다음에 붙였으면
  day·Japan·snow 가 붙은 이미지는 day → Japan → snow → 나머지, night·Korea 가 붙은 이미지는 그 둘 → day → Japan → 나머지,
  태그가 없는 이미지는 day → Japan → 나머지.
- 차례는 **처음 붙인 때만** 적는다 — 다시 붙여도 뒤로 가지 않고, 떼어도 빠지지 않는다(다른 이미지에서는 여전히 쓰는 태그). 붙이는 길은
  칸(`toggleImageTag` 의 on)과 T(`tagAndNext`) 둘이고, 떼기는 적지 않는다. 차례는 localStorage 에 프로젝트 주소별로 남고(`loadTagPick` —
  깨진 값은 비운다), 지운 태그는 `loadTags` 가 뺀다. 목록은 `renderTagList` 가 이 순서로 그린다.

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
    {"id": 5, "name": "Japan"}, {"id": 6, "name": "Korea"}, {"id": 7, "name": "night"}, {"id": 8, "name": "snow"},
]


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


DAY, JAPAN, KOREA, NIGHT, SNOW = 3, 5, 6, 7, 8


def test_user_examples(node, tmp_path):
    pick = [DAY, JAPAN]   # day 를 먼저, Japan 을 다음에 붙였다
    assert order(node, tmp_path, [DAY, JAPAN, SNOW], pick)[:3] == ["day", "Japan", "snow"]
    # 붙은 night·Korea(서버 순서대로) → 붙인 차례의 day·Japan → 나머지(서버 순서)
    assert order(node, tmp_path, [NIGHT, KOREA], pick) == ["Korea", "night", "day", "Japan", "Canada", "Costa Rica", "fog", "snow"]
    assert order(node, tmp_path, [], pick) == ["day", "Japan", "Canada", "Costa Rica", "fog", "Korea", "night", "snow"]


def test_checked_follow_pick_order_and_nothing_picked_keeps_server_order(node, tmp_path):
    # 붙은 것끼리도 붙인 차례가 먼저 — Japan 을 먼저 붙였으면 Japan → day
    assert order(node, tmp_path, [DAY, JAPAN], [JAPAN, DAY])[:2] == ["Japan", "day"]
    # 붙인 적이 없으면 붙은 것만 위로, 나머지는 서버 순서 그대로
    assert order(node, tmp_path, [SNOW], []) == ["snow", "Canada", "Costa Rica", "day", "fog", "Japan", "Korea", "night"]
    assert order(node, tmp_path, [], []) == [t["name"] for t in TAGS]
    # 지운 태그의 id 가 차례에 남아 있어도 다른 순서를 흐트리지 않는다
    assert order(node, tmp_path, [], [99, JAPAN])[:1] == ["Japan"]


def test_pick_is_first_time_only_and_saved(node, tmp_path):
    script = (
        "const store = {};\n"
        "const localStorage = { getItem: (k) => (k in store ? store[k] : null), setItem: (k, v) => { store[k] = String(v); } };\n"
        "const BASE = '/p/x/';\nconst TAG_PICK_KEY = `tagPick:${BASE}`;\nconst S = { tagPick: [] };\n"
        + js_function(APP, "loadTagPick") + "\n" + js_function(APP, "notePickedTag") + "\n"
        + "const out = {};\n"
        "notePickedTag(3); notePickedTag(5); notePickedTag(3);\n"
        "out.after = S.tagPick; out.saved = store[TAG_PICK_KEY];\n"
        "S.tagPick = []; loadTagPick(); out.loaded = S.tagPick;\n"
        "store[TAG_PICK_KEY] = '{broken'; loadTagPick(); out.broken = S.tagPick;\n"
        "store[TAG_PICK_KEY] = '[1, \"x\", 2.5, 4]'; loadTagPick(); out.mixed = S.tagPick;\n"
        "console.log(JSON.stringify(out));\n")
    out = run_node(node, script, tmp_path)
    assert out["after"] == [3, 5]          # 다시 붙여도 뒤로 가지 않는다
    assert json.loads(out["saved"]) == [3, 5]
    assert out["loaded"] == [3, 5]
    assert out["broken"] == []
    assert out["mixed"] == [1, 4]


def test_wiring():
    """붙이는 두 길만 차례를 적고, 목록은 그 순서로 그리고, 지운 태그는 빠지고, 켤 때 읽는다."""
    toggle = js_function(APP, "toggleImageTag")
    assert "if (on) notePickedTag(tagId);" in toggle
    assert "notePickedTag(tagId);" in js_function(APP, "tagAndNext")
    assert "for (const t of tagOrder(S.tags, mine, S.tagPick))" in js_function(APP, "renderTagList")
    assert "S.tagPick = S.tagPick.filter((id) => id in S.tagName);" in js_function(APP, "loadTags")
    assert "  loadTagPick();\n" in APP
    assert "const TAG_PICK_KEY = `tagPick:${BASE}`;" in APP
