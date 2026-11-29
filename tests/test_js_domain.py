"""도메인 칸의 이스케이프 (app.js domainBadge — 2026-11-29, Gemini 리뷰 #4).

`images.domain` 은 DB 에서 오고, DB 는 다른 PC·사람에게서 올 수 있다(검수 UI 는 정해진 값만 넣지만 받은 DB 는 아니다). 목록 줄
(`itemRow`)과 이미지 보기 칸(gallery.js `fillCell`)이 그 값을 그대로 innerHTML 에 넣어, 값에 든 HTML·속성이 같은 출처에서 돌았다.
지키는 것: 아는 값(cctv·noncctv·drone)만 class 에 붙고 이름으로 보인다, 모르는 값은 글자 그대로(이스케이프) 보이고 class 에
붙지 않는다, 값이 없으면 칸이 없다(목록) 또는 '미분류'(이미지 보기). `__proto__` 같은 이름도 아는 값으로 치지 않는다.
"""

from __future__ import annotations

import pytest

from helpers import WEB, run_node
from test_js_parity import find_node, js_const, js_const_lines, js_function


@pytest.fixture(scope="module")
def got(tmp_path_factory) -> dict:
    node = find_node()
    if node is None:
        pytest.skip("node 가 없어 화면(JS) 쪽을 돌릴 수 없습니다")
    app = (WEB / "app.js").read_text(encoding="utf-8")
    script = "\n".join([
        js_const_lines(app, "esc"),
        js_const(app, "DOMAIN_NAME"),
        js_function(app, "domainBadge"),
        "const out = {",
        "  known: domainBadge('drone'),",
        "  none: domainBadge(null), none_gallery: domainBadge('', '미분류'),",
        "  evil: domainBadge('x\" onmouseover=\"alert(1)'),",
        "  tag: domainBadge('<img src=x onerror=alert(1)>'),",
        "  proto: domainBadge('__proto__'),",
        "};",
        "console.log(JSON.stringify(out));",
    ])
    return run_node(node, script, tmp_path_factory.mktemp("domain"))


def test_known_domains_get_their_class_and_name(got):
    assert got["known"] == '<span class="dom dom-drone">드론</span>'
    assert got["none"] == "" and got["none_gallery"] == '<span class="dom">미분류</span>'


def test_unknown_values_are_escaped_and_never_become_a_class(got):
    assert got["evil"] == '<span class="dom">x&quot; onmouseover=&quot;alert(1)</span>'
    assert got["tag"] == '<span class="dom">&lt;img src=x onerror=alert(1)&gt;</span>'
    assert got["proto"] == '<span class="dom">__proto__</span>'
