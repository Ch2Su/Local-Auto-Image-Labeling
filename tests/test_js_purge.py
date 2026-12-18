"""화면의 휴지통 비우기 (2026-12-18 2차 리뷰 P1-01). 서버·tidy 쪽은 `tests/test_tidy.py`.

app.js 의 `purgeTrash` 를 글자로 떼어 가짜 api·confirm·startJob 으로 돌린다. 지키는 것: 확인창의 장수는 화면이 들고 있던 수(`S.counts`)가
아니라 지금 서버에서 받은 휴지통(`GET /api/trash`)이고, 그 목록({id, rev})을 그대로 작업 요청에 싣는다 — 전에는 빈 요청을 보내 서버가
그때의 휴지통 전부를 지웠다. 취소하면 아무것도 보내지 않고, 비었으면 묻지 않는다.
"""

from __future__ import annotations

import json

import pytest

from helpers import WEB, run_node
from test_js_parity import find_node, js_function

TRASH = [{"id": 3, "rev": 7}, {"id": 9, "rev": 2}]
CASES = {
    "ok": {"items": TRASH, "confirm": True},
    "cancel": {"items": TRASH, "confirm": False},
    "empty": {"items": [], "confirm": True},
}


@pytest.fixture(scope="module")
def got(tmp_path_factory) -> dict:
    node = find_node()
    if node is None:
        pytest.skip("node 가 없어 화면(JS) 쪽을 돌릴 수 없습니다")
    app = (WEB / "app.js").read_text(encoding="utf-8")
    script = "\n".join([
        f"const CASES = {json.dumps(CASES)};",
        "let sc, calls;",
        "const S = { counts: { trashed: 1 } };             // 화면이 들고 있던 옛 장수 — 쓰면 안 된다",
        "const toast = (m) => calls.push(['toast', String(m)]);",
        "const confirm = (m) => { calls.push(['confirm', String(m)]); return sc.confirm; };",
        "const startJob = (kind, body) => calls.push(['startJob', kind, JSON.parse(JSON.stringify(body))]);",
        "const api = async (path) => { calls.push(['api', path]); return { items: sc.items }; };",
        js_function(app, "purgeTrash"),
        "(async () => {",
        "  const out = {};",
        "  for (const [name, c] of Object.entries(CASES)) { sc = c; calls = []; await purgeTrash(); out[name] = calls; }",
        "  console.log(JSON.stringify(out));",
        "})();",
    ])
    return run_node(node, script, tmp_path_factory.mktemp("purge"))


def test_the_confirm_box_counts_the_trash_it_just_read_and_sends_that_list(got):
    calls = got["ok"]
    assert calls[0] == ["api", "/api/trash"]
    assert calls[1][0] == "confirm" and "휴지통의 2장" in calls[1][1]
    assert calls[2] == ["startJob", "purge", {"items": TRASH}]


def test_cancelling_sends_nothing(got):
    assert [c[0] for c in got["cancel"]] == ["api", "confirm"]


def test_an_empty_trash_is_not_asked_about(got):
    assert got["empty"] == [["api", "/api/trash"], ["toast", "휴지통이 비어 있습니다."]]
