"""라벨링 화면의 배치 2단계 (2026-11-30, GPT-6.2 Astra 비평 — 사용자 '넷 다 진행').

지키는 것:

- **오른쪽 칸은 클래스 → 박스 → (가릴 영역 템플릿) → 태그 순서다.** 장마다 쓰는 클래스·박스 목록이 위에 있고, 템플릿 칸은 가릴
  영역(M) 도구일 때만 보인다(`renderMode` 가 `#sec-mtpl` 에 hidden). Ctrl 로 잠시 화면 끌기가 된 동안은 그대로 두고(`S.mode` —
  칸이 깜박이지 않게), 숨길 때 템플릿 미리 보기(점선)를 끈다(숨는 줄은 mouseleave 를 주지 않는다).
- **클래스·태그 추가는 칸 제목 옆의 + 가 이름 칸을 연다**(`openAddRow`) — 접힌 칸이면 펴고(그 상태도 남긴다), 열면 이름 칸에
  포커스, 닫으면 비우고 포커스를 놓는다(단축키가 다시 먹게).
- **단축키 전체는 ?**(`KEY_SHEET` → `keySheetHtml` → 대화상자). 목록에 적은 키가 실제 처리기에 있는가 — 키를 바꾸고 목록을
  잊지 않게. 글은 esc 를 지난다. ? 는 열고, 단축키 목록이 떠 있으면 ? 로도 닫는다(다른 대화상자는 ? 로 안 닫힌다).
- **프로젝트는 고르기 하나**(`renderProjects` — 전에는 탭 줄). 둘 이상일 때만 보이고, 지금 프로젝트에 on·aria-current, 제목은
  글자로만 넣는다. 지금 보기는 밑줄(style.css `.seg-btn.on`).

함수는 test_js_parity.py 와 같은 규칙으로 글자로 뗀다 — 이름이나 모양을 바꾸면 아래 목록도 맞출 것. 화면에서 실제로 그려지는지는
DB 사본 서버에서 브라우저로 봤다(2026-11-30 — 1100·1181·1280·1400·1920px 창).
"""

from __future__ import annotations

import json
import re

import pytest

from helpers import WEB, run_node
from test_js_parity import find_node, js_const_lines, js_function


@pytest.fixture(scope="module")
def node() -> str:
    found = find_node()
    if found is None:
        pytest.skip("node 가 없어 화면(JS) 쪽을 돌릴 수 없습니다")
    return found


@pytest.fixture(scope="module")
def app() -> str:
    return (WEB / "app.js").read_text(encoding="utf-8")


@pytest.fixture(scope="module")
def html() -> str:
    return (WEB / "index.html").read_text(encoding="utf-8")


@pytest.fixture(scope="module")
def css() -> str:
    return re.sub(r"\s+", " ", (WEB / "style.css").read_text(encoding="utf-8"))


# ----------------------------------------------------------------- 오른쪽 칸

def _panel(html: str) -> str:
    start = html.index('<aside class="panel panel-right" id="panel-label">')
    return html[start:html.index("</aside>", start)]


def test_right_panel_order_and_the_add_rows(html, css):
    panel = _panel(html)
    secs = re.findall(r'<section class="sec[^"]*" data-sec="(\w+)"', panel)
    assert secs == ["classes", "boxes", "mtpl", "tags"]
    assert re.search(r'<section class="sec hidden" data-sec="mtpl" id="sec-mtpl">', panel)   # 처음엔 숨김(새 박스 도구)
    assert re.search(r'<section class="sec grow" data-sec="boxes">', panel)                    # 남는 높이는 박스 칸이
    for sec, btn, row, inp in (("classes", "btn-new-class", "add-class-row", "new-class"),
                               ("tags", "btn-new-tag", "add-tag-row", "new-tag")):
        body = panel[panel.index(f'data-sec="{sec}"'):]
        body = body[:body.index("</section>")]
        head = body[:body.index('class="sec-body"')]
        assert re.search(rf'<button id="{btn}" class="linkbtn head-add"[^>]*aria-expanded="false">\+</button>', head), sec
        assert re.search(rf'<div class="add-class hidden" id="{row}">\s*<input id="{inp}"', body), sec
    # 클래스 이름 칸은 목록 위(열면 머리 바로 아래)에
    classes = panel[panel.index('data-sec="classes"'):panel.index('data-sec="boxes"')]
    assert classes.index('id="add-class-row"') < classes.index('id="class-list"')
    # 박스 칸은 오른쪽 칸의 26% 아래로 줄지 않고 태그 목록이 먼저 줄어든다(1280×720 에서 박스가 세 줄에 머물렀다)
    assert "#panel-label .sec.grow:not(.collapsed) { min-height: max(136px, 26%); }" in css
    assert re.search(r'#panel-label \.sec\[data-sec="tags"\]:not\(\.collapsed\) \{ flex: 0 1 auto; min-height: 134px; \}', css)


MODE_CASES = {
    "box": {"mode": "box"},
    "mask": {"mode": "mask"},
    "mask_ctrl": {"mode": "mask", "ctrl": True},                  # Ctrl 로 잠시 화면 끌기 — 칸은 그대로
    "pan_ctrl": {"mode": "pan", "ctrl": True},                    # 화면 끌기에서 Ctrl 은 새 박스 — 칸은 숨김
    "sam": {"mode": "sam"},
    "box_ghost": {"mode": "box", "ghost": True},                  # 템플릿 줄 위에서 B 를 눌렀다
    "mask_ghost": {"mode": "mask", "ghost": True},                # 가릴 영역 그대로면 미리 보기도 그대로
    "box_ghost_loading": {"mode": "box", "ghost": True, "loading": True},   # 사진이 아직 안 떴으면 그리지 않는다
}


@pytest.fixture(scope="module")
def tpl_modes(node, app, tmp_path_factory) -> dict:
    script = "\n".join([
        f"const CASES = {json.dumps(MODE_CASES)};",
        "let S, drag = null, draws = 0;",
        "const draw = () => { draws++; };",
        "const canvas = { style: {} };",
        "const tpl = { cls: new Set(['hidden']), classList: { toggle(n, on) { if (on) tpl.cls.add(n); else tpl.cls.delete(n); } } };",
        "const document = { body: { classList: { toggle() {} } }, querySelectorAll: () => [] };",
        "const $ = (sel) => (sel === '#sec-mtpl' ? tpl : null);",
        *(js_function(app, n) for n in ("effectiveMode", "rectDrawing", "drawingKind", "renderDrawState", "renderMode")),
        "const out = {};",
        "for (const [name, c] of Object.entries(CASES)) {",
        "  tpl.cls = new Set(['hidden']); draws = 0;",
        "  S = { mode: c.mode, ctrl: !!c.ctrl, samBusy: false, cur: { id: 1 }, imgId: c.loading ? 0 : 1, poly: null,",
        "        tplGhost: c.ghost ? [{ x1: 0 }] : null };",
        "  renderMode();",
        "  out[name] = { hidden: tpl.cls.has('hidden'), ghost: S.tplGhost !== null, draws };",
        "}",
        "process.stdout.write(JSON.stringify(out));",
    ])
    return run_node(node, script, tmp_path_factory.mktemp("tpl"))


@pytest.mark.parametrize("name, hidden, ghost, draws", [
    ("box", True, False, 0), ("mask", False, False, 0), ("mask_ctrl", False, False, 0), ("pan_ctrl", True, False, 0),
    ("sam", True, False, 0), ("box_ghost", True, False, 1), ("mask_ghost", False, True, 0),
    ("box_ghost_loading", True, False, 0),
])
def test_mask_templates_show_only_with_the_mask_tool(tpl_modes, name, hidden, ghost, draws):
    assert tpl_modes[name] == {"hidden": hidden, "ghost": ghost, "draws": draws}


@pytest.fixture(scope="module")
def add_rows(node, app, tmp_path_factory) -> dict:
    """openAddRow 를 가짜 마디로 — 접힌 칸에서 열기, 다시 닫기, 없는 종류."""
    script = "\n".join([
        "const els = {};",
        "const mk = (id, extra = {}) => (els[id] = { id, cls: new Set(extra.cls || []), attrs: {}, value: extra.value || '',",
        "  focused: 0, blurred: 0, dataset: extra.dataset || {}, sec: extra.sec || null,",
        "  classList: { toggle(n, on) { const c = els[id].cls; if (on === undefined) on = !c.has(n); if (on) c.add(n); else c.delete(n); return on; },",
        "               contains(n) { return els[id].cls.has(n); } },",
        "  setAttribute(k, v) { this.attrs[k] = v; }, focus() { this.focused++; }, blur() { this.blurred++; },",
        "  closest() { return this.sec; } });",
        "const sec = mk('sec-classes', { cls: ['sec', 'collapsed'], dataset: { sec: 'classes' } });",
        "mk('#add-class-row', { cls: ['add-class', 'hidden'], sec }); mk('#btn-new-class'); mk('#new-class', { value: 'old' });",
        "const $ = (sel) => els[sel] || null;",
        "const store = { secClosed: JSON.stringify({ classes: true, tags: true }) };",
        "const localStorage = { getItem: (k) => store[k] ?? null, setItem: (k, v) => { store[k] = String(v); } };",
        "const secCalls = [];",
        "function setSecClosed(s, closed) { secCalls.push([s.dataset.sec, closed]); s.classList.toggle('collapsed', closed); }",
        js_const_lines(app, "SEC_KEY"),
        js_function(app, "loadSecClosed"),
        js_const_lines(app, "ADD_ROWS"),
        js_function(app, "openAddRow"),
        "const look = () => ({ row: [...els['#add-class-row'].cls].sort(), exp: els['#btn-new-class'].attrs['aria-expanded'],",
        "  focused: els['#new-class'].focused, blurred: els['#new-class'].blurred, value: els['#new-class'].value,",
        "  sec: [...sec.cls].sort(), stored: JSON.parse(store.secClosed) });",
        "openAddRow('class', true); const opened = look();",
        "openAddRow('class', false); const closed = look();",
        "openAddRow('nothing', true);       // 없는 종류는 아무것도 안 한다",
        "process.stdout.write(JSON.stringify({ opened, closed, secCalls, after: look() }));",
    ])
    return run_node(node, script, tmp_path_factory.mktemp("addrow"))


def test_the_plus_opens_the_name_row_and_unfolds_a_folded_section(add_rows):
    o = add_rows["opened"]
    assert o["row"] == ["add-class"] and o["exp"] == "true" and o["focused"] == 1
    assert o["sec"] == ["sec"] and o["stored"] == {"classes": False, "tags": True}     # 편 것을 남긴다(다른 칸은 그대로)
    c = add_rows["closed"]
    assert c["row"] == ["add-class", "hidden"] and c["exp"] == "false" and c["blurred"] == 1 and c["value"] == ""
    assert add_rows["secCalls"] == [["classes", False]]          # 닫을 때는 칸을 접지 않는다
    assert add_rows["after"] == c


def test_the_plus_buttons_and_name_rows_are_wired(app):
    """+ 는 열고 닫고(포커스를 놓고), 넣으면 닫고, Esc 는 닫는다. 칸 머리를 누르면 접히는데 머리 안의 단추는 그 처리에서 빠진다."""
    assert re.search(r'for \(const kind of Object\.keys\(ADD_ROWS\)\) \{\s*\$\(ADD_ROWS\[kind\]\.btn\)\.onclick = \(e\) => \{\s*'
                     r'e\.currentTarget\.blur\(\);\s*openAddRow\(kind, \$\(ADD_ROWS\[kind\]\.row\)\.classList\.contains\("hidden"\)\);',
                     app)
    # 클래스 더하기의 몸통은 addClass(2026-12-05 5935117 독립 검증 store-6 에 처리기에서 뺐다 — test_js_classes.add_class_handler)
    assert '$("#btn-add-class").onclick = () => addClass();' in app
    add_class = js_function(app, "addClass")
    assert add_class.index("setClass(res.index);") < add_class.index('openAddRow("class", false);')
    assert re.search(r'\$\("#new-class"\)\.addEventListener\("keydown", \(e\) => \{[^}]*e\.key === "Escape"\) \{ '
                     r'e\.preventDefault\(\); openAddRow\("class", false\); \}', app)
    assert 'const addTagHere = async () => { if (await createTag()) openAddRow("tag", false); };' in app
    assert js_function(app, "createTag").rstrip("}").rstrip().endswith("return true;")      # 만든 때만 닫는다
    assert re.search(r'if \(e\.key === "Escape"\) \{ e\.preventDefault\(\); openAddRow\("tag", false\); \}', app)
    assert 'if (e.target.closest("button, input, kbd")) return;' in app


@pytest.fixture(scope="module")
def tag_head(node, app, tmp_path_factory) -> dict:
    """접힌 태그 칸의 머리(imageTagSummary)와 처음 접힌 칸(secStartsClosed) — 2026-12-01 Astra 비평."""
    script = "\n".join([
        "const S = { tagName: { 1: 'day', 2: 'Korea', 3: 'fog' }, tagN: { 1: 197, 2: 225, 3: 99 } };",
        *(js_function(app, n) for n in ("tagLabel", "tagsNarrowFirst", "imageTagSummary", "secStartsClosed")),
        js_const_lines(app, "SEC_DEFAULT_CLOSED"),
        "const out = {",
        "  none: imageTagSummary(null), empty: imageTagSummary({ tags: [] }), missing: imageTagSummary({}),",
        "  three: imageTagSummary({ tags: [1, 2, 3] }), unknown: imageTagSummary({ tags: [9, 1] }),",
        "  fresh: ['classes', 'boxes', 'tags', 'mtpl'].map((n) => secStartsClosed(n, {})),",
        "  opened: secStartsClosed('tags', { tags: false }), closedByHand: secStartsClosed('classes', { classes: true }),",
        "  other: secStartsClosed('tags', { classes: true }),",
        "  proto: secStartsClosed('toString', {}),",
        "};",
        "process.stdout.write(JSON.stringify(out));",
    ])
    return run_node(node, script, tmp_path_factory.mktemp("taghead"))


def test_the_folded_tag_head_shows_this_images_tags(tag_head):
    assert tag_head["none"] == "" and tag_head["empty"] == "태그 없음" and tag_head["missing"] == "태그 없음"
    assert tag_head["three"] == "fog · day · Korea"                 # 좁은 것(붙은 이미지가 적은 것)부터 — 위 줄 #img-tags 와 같은 순서
    assert tag_head["unknown"] == "day · 9"                          # 모르는 id 는 맨 뒤에 번호로


def test_tags_start_folded_unless_the_person_chose(tag_head):
    assert tag_head["fresh"] == [False, False, True, False]          # 고른 적이 없으면 태그만 접혀 시작
    assert tag_head["opened"] is False and tag_head["closedByHand"] is True and tag_head["other"] is True
    assert tag_head["proto"] is False                                # 물려받은 이름(toString)을 고른 것으로 읽지 않는다


def test_class_rows_are_compact(css):
    """클래스 줄은 위아래 여백 3px(25px 줄, 2026-12-01 사용자 '줄여 주세요') — 10줄이 323px 를 써 1280×600 에서 박스 목록이 세 줄이었다.
    2px(22px 줄)은 색 칸과 비율 막대가 붙어 보여 두지 않았다(비교 스크린샷)."""
    rule = re.search(r"\.class-list li \{([^}]*)\}", css).group(1)
    assert "padding: 3px 10px;" in rule


def test_the_tag_head_is_wired(app, html, css):
    tags = _panel(html)[_panel(html).index('data-sec="tags"'):]
    head = tags[:tags.index('class="sec-body"')]
    assert '<span id="tag-here" class="dim tag-here"></span>' in head and 'id="tag-count"' in head
    assert ".sec:not(.collapsed) .tag-here, .sec.collapsed #tag-count { display: none; }" in css   # 접히면 개수 대신 태그
    assert "here.textContent = here.title = imageTagSummary(S.cur);" in js_function(app, "renderTagList")
    assert "setSecClosed(sec, secStartsClosed(sec.dataset.sec, loadSecClosed()));" in app


# ----------------------------------------------------------------- 단축키 전체 (?)

def _handled(app: str) -> dict[str, bool]:
    """KEY_SHEET 의 키 이름 → 그 키를 실제로 받는 처리기가 있는가."""
    keydown = js_function(app, "onKeydown")
    poly, rect = js_function(app, "polyKey"), js_function(app, "rectKey")
    pan_dir = js_const_lines(app, "PAN_DIR")

    def case(ch: str) -> bool:
        return re.search(rf'case "{ch.lower()}": case "{ch.upper()}":', keydown) is not None

    got = {k: case(k) for k in "SQWETBCMDPARGFH"}
    got.update({
        "Space": 'case " ":' in keydown,
        "Enter": 'case "Enter":' in keydown and 'k === "Enter"' in poly,
        "↑": 'case "ArrowUp":' in keydown, "↓": 'case "ArrowDown":' in keydown,
        "Ctrl": 'e.key === "Control"' in keydown,
        "Ctrl+Z": 'e.code === "KeyZ"' in keydown,
        "Del": 'case "Delete":' in keydown,
        "Backspace": 'case "Backspace":' in keydown and 'k === "Backspace"' in poly,
        "Esc": 'case "Escape":' in keydown and 'k === "Escape"' in poly and 'k === "Escape"' in rect,
        "1": "/^[1-9]$/.test(e.key)" in keydown, "9": "/^[1-9]$/.test(e.key)" in keydown,
        "V": '(e.key === "v" || e.key === "V"' in js_function(app, "viewKeydown"),
        "?": 'case "?": e.preventDefault(); openKeys(); break;' in keydown,
        "`": 'e.code === "Backquote"' in keydown and "setFocusMode(!focusMode())" in keydown,
        "휠": 'canvas.addEventListener("wheel"' in app,
    })
    # 그리는 동안의 W·A·S·D 는 화면 이동(PAN_DIR), Shift 와 함께면 빠르게(panKeyDown)
    for k in "WASD":
        got[f"draw:{k}"] = f"Key{k}" in pan_dir
    return got


def test_every_key_in_the_sheet_is_taken_by_a_real_handler(app):
    sheet = js_const_lines(app, "KEY_SHEET")
    handled = _handled(app)
    parts = re.split(r'^  \["([^"]+)", \[\r?$', sheet, flags=re.M)      # [앞, 제목, 몸, 제목, 몸 …]
    groups = dict(zip(parts[1::2], parts[2::2]))
    assert list(groups) == ["한 장 끝내기", "그리는 도구", "박스 · 영역", "화면", "가릴 영역을 그리는 동안"]
    seen, rows = set(), 0
    for title, body in groups.items():
        for keys in re.findall(r"^    \[\[([^\]]*)\], ", body, flags=re.M):
            rows += 1
            for raw in re.findall(r'"([^"]+)"', keys):
                for k in raw.split("–"):                  # "1–9" 는 두 키
                    # 그리는 동안의 W·A·S·D 는 화면 이동이다(평소의 S 는 건너뛰기, W 는 비CCTV)
                    name = f"draw:{k}" if title == "가릴 영역을 그리는 동안" and k in "WASD" else k
                    assert handled.get(name), f"단축키 목록({title})의 {raw} 를 받는 처리기를 찾지 못했습니다"
                    seen.add(k)
    assert rows == sheet.count("\n    [[") and rows > 20                # 줄을 하나도 빠뜨리지 않고 읽었다
    # 단추에 적힌 키(위 줄의 도구·예측 비교, 아래 줄)는 목록에도 있다
    html = (WEB / "index.html").read_text(encoding="utf-8")
    stage = html[html.index('<section class="stage">'):html.index("</section>", html.index('<section class="stage">'))]
    for k in re.findall(r"<button[^>]*>[^<]*<kbd>([^<]+)</kbd></button>", stage):
        assert k in seen, f"단추의 키 {k} 가 단축키 목록에 없습니다"


@pytest.fixture(scope="module")
def sheet_html(node, app, tmp_path_factory) -> str:
    script = "\n".join([
        js_const_lines(app, "esc"),
        js_function(app, "keySheetHtml"),
        "const SHEET = [['<b>묶음</b>', [[['1–9'], '고르기'], [['Ctrl+Z', '?'], '<i>되돌리기</i>'], [[], '키 없음']]]];",
        "process.stdout.write(JSON.stringify(keySheetHtml(SHEET)));",
    ])
    return run_node(node, script, tmp_path_factory.mktemp("sheet"))


def test_the_sheet_escapes_text_and_draws_ranges(sheet_html):
    assert sheet_html.startswith('<div class="keys-sheet"><section><h4>&lt;b&gt;묶음&lt;/b&gt;</h4><dl>')
    assert "<dt><kbd>1</kbd>–<kbd>9</kbd></dt><dd>고르기</dd>" in sheet_html
    assert "<dt><kbd>Ctrl+Z</kbd> <kbd>?</kbd></dt><dd>&lt;i&gt;되돌리기&lt;/i&gt;</dd>" in sheet_html
    assert "<dt></dt><dd>키 없음</dd>" in sheet_html


KEY_CASES = {
    "open": {"modal": False, "key": "?"},
    "close_sheet": {"modal": True, "sheet": True, "key": "?"},
    "other_modal": {"modal": True, "sheet": False, "key": "?"},          # 다른 대화상자는 ? 로 안 닫힌다
    "esc_other": {"modal": True, "sheet": False, "key": "Escape"},
    "space_under_sheet": {"modal": True, "sheet": True, "key": " "},     # 목록이 떠 있는 동안 승인 안 됨
}


@pytest.fixture(scope="module")
def keyed(node, app, tmp_path_factory) -> dict:
    """onKeydown 을 그대로 — 부르는 화면 함수는 이름만 적는 대역(test_js_pan 의 하네스와 같은 방식)."""
    script = "\n".join([
        f"const CASES = {json.dumps(KEY_CASES)};",
        "let calls = [], C;",
        "const world = { modalOpen: () => C.modal, $: (sel) => (sel === '#modal-body .keys-sheet' && C.sheet ? {} : null),",
        "  viewKeydown: () => false, panKeyDown: () => false, rectDrawing: () => false,",
        "  S: { poly: null, ctrl: false, msel: -1, sel: -1, predOn: false }, document: { querySelector: () => null } };",
        "const env = new Proxy(world, { has: (t, k) => typeof k === 'string' && (k in t || !(k in globalThis)),",
        "  get: (t, k) => (typeof k !== 'string' ? undefined : k in t ? t[k] : (...a) => { calls.push(k); }) });",
        "const SRC = " + json.dumps(js_function(app, "onKeydown")) + ";",
        "const onKeydown = new Function('env', 'with (env) { return ' + SRC + '; }')(env);",
        "const out = {};",
        "for (const [name, c] of Object.entries(CASES)) {",
        "  C = c; calls = [];",
        "  const e = { key: c.key, code: '', repeat: false, shiftKey: c.key === '?', ctrlKey: false, metaKey: false, altKey: false,",
        "    target: { tagName: 'BODY' }, prevented: false, preventDefault() { this.prevented = true; } };",
        "  onKeydown(e);",
        "  out[name] = { calls, prevented: e.prevented };",
        "}",
        "process.stdout.write(JSON.stringify(out));",
    ])
    return run_node(node, script, tmp_path_factory.mktemp("keys"))


@pytest.mark.parametrize("name, calls, prevented", [
    ("open", ["openKeys"], True), ("close_sheet", ["closeModal"], True), ("other_modal", [], False),
    ("esc_other", ["closeModal"], True), ("space_under_sheet", [], False),
])
def test_question_mark_opens_and_closes_the_sheet(keyed, name, calls, prevented):
    assert keyed[name] == {"calls": calls, "prevented": prevented}


FOCUS_CASES = {
    "body_enter": {"key": "Enter", "on": []},
    "body_space": {"key": " ", "on": []},
    "tab_button_enter": {"key": "Enter", "on": ["button"]},          # Tab 으로 '단축키' 단추에 가서 Enter
    "tab_button_space": {"key": " ", "on": ["button"]},
    "tab_link_enter": {"key": "Enter", "on": ["a[href]"]},           # 프로젝트 링크
    "tab_link_space": {"key": " ", "on": ["a[href]"]},               # Space 는 링크를 누르지 않는다 — 승인
    "tab_kbd_in_button": {"key": "Enter", "on": ["button"], "tag": "KBD"},   # 단추 안의 글자에서 올라온 것
    "mouse_button_enter": {"key": "Enter", "on": ["button"], "pointer": True},  # 마우스로 눌러 포커스가 남은 단추
    "mouse_button_space": {"key": " ", "on": ["button"], "pointer": True},
}


@pytest.fixture(scope="module")
def focused(node, app, tmp_path_factory) -> dict:
    """onKeydown·keyForControl 을 그대로 — 포커스가 어디 있을 때 Enter·Space 가 승인하는가 (2026-12-01, GPT-6.2 Astra 리뷰).
    target 의 closest 는 그 마디가 맞는 선택자(on)만 아는 가짜다."""
    script = "\n".join([
        f"const CASES = {json.dumps(FOCUS_CASES)};",
        "let calls = [], C;",
        "const world = { modalOpen: () => false, $: () => null, viewKeydown: () => false, panKeyDown: () => false,",
        "  rectDrawing: () => false, S: { poly: null, ctrl: false, msel: -1, sel: -1, focusByPointer: false },",
        "  document: { querySelector: () => null } };",
        "const env = new Proxy(world, { has: (t, k) => typeof k === 'string' && (k in t || !(k in globalThis)),",
        "  get: (t, k) => (typeof k !== 'string' ? undefined : k in t ? t[k] : (...a) => { calls.push(k); }) });",
        "const load = (name, src) => new Function('env', 'with (env) { return ' + src + '; }')(env);",
        "world.keyForControl = load('keyForControl', " + json.dumps(js_function(app, "keyForControl")) + ");",
        "const onKeydown = load('onKeydown', " + json.dumps(js_function(app, "onKeydown")) + ");",
        "const out = {};",
        "for (const [name, c] of Object.entries(CASES)) {",
        "  C = c; calls = []; world.S.focusByPointer = !!c.pointer;",
        "  const target = { tagName: c.tag || (c.on.length ? 'BUTTON' : 'BODY'),",
        "    closest(sel) { return sel.split(',').some((s) => c.on.includes(s.trim())) ? this : null; } };",
        "  const e = { key: c.key, code: '', repeat: false, shiftKey: false, ctrlKey: false, metaKey: false, altKey: false,",
        "    target, prevented: false, preventDefault() { this.prevented = true; } };",
        "  onKeydown(e);",
        "  out[name] = { calls, prevented: e.prevented };",
        "}",
        "process.stdout.write(JSON.stringify(out));",
    ])
    return run_node(node, script, tmp_path_factory.mktemp("focus"))


@pytest.mark.parametrize("name, approves", [
    ("body_enter", True), ("body_space", True),
    ("tab_button_enter", False), ("tab_button_space", False), ("tab_link_enter", False), ("tab_link_space", True),
    ("tab_kbd_in_button", False), ("mouse_button_enter", True), ("mouse_button_space", True),
])
def test_enter_on_a_keyboard_focused_control_presses_it_instead_of_approving(focused, name, approves):
    """승인하면 preventDefault 로 단추가 안 눌린다 — 승인하지 않을 때는 preventDefault 도 하지 않아 브라우저가 그 단추를 누른다."""
    assert focused[name] == ({"calls": ["setStatus"], "prevented": True} if approves else {"calls": [], "prevented": False})


def test_focus_origin_is_tracked_for_keyForControl(app):
    """포커스가 마우스로 왔는지는 처리기 셋이 적는다 — 연결은 글자로(누른 바로 뒤의 focusin 이면 마우스)."""
    assert "let lastPointerAt = -Infinity;" in app
    for line in ('document.addEventListener("pointerdown", notePointer, true);',
                 'document.addEventListener("focusin", noteFocus, true);',
                 'document.addEventListener("keydown", noteFocusKey, true);'):
        assert line in app, line
    assert "if (keyForControl(e)) break;" in js_function(app, "onKeydown")


# (이름, [(시각 ms, 일)…], 마지막 focusin 이 마우스로 쳐지는가) — 일: 'down' 누름 · 'focus' focusin · 그 밖은 keydown 의 key
FOCUS_ORIGIN = [
    ("click", [(0, "down"), (10, "focus")], True),
    ("tab_right_after_click", [(0, "down"), (100, "Tab"), (110, "focus")], False),     # 2026-12-01 Gemini 리뷰 묶음 10
    ("arrow_right_after_click", [(0, "down"), (50, "ArrowDown"), (60, "focus")], False),
    ("other_key_keeps_the_click", [(0, "down"), (20, "a"), (30, "focus")], True),
    ("long_after_click", [(0, "down"), (600, "focus")], False),
    ("click_again_after_tab", [(0, "down"), (10, "Tab"), (20, "down"), (30, "focus")], True),
    ("never_clicked", [(5, "focus")], False),
]


def test_tab_right_after_a_click_is_not_taken_for_the_mouse(node, app, tmp_path):
    """단추를 누른 바로 뒤(500ms 안)에 Tab·화살표로 다음 단추에 가면 그 포커스는 키보드로 온 것이다 (2026-12-01, Gemini 리뷰 묶음 10) —
    전에는 마우스로 쳐 Enter 가 그 단추 대신 승인했다. notePointer·noteFocus·noteFocusKey 를 가짜 시계로 그대로 돌린다."""
    script = "\n".join([
        "let T = 0; const performance = { now: () => T }; const S = { focusByPointer: false };",
        "let lastPointerAt = -Infinity;",
        js_function(app, "notePointer"), js_function(app, "noteFocus"), js_function(app, "noteFocusKey"),
        f"const CASES = {json.dumps(FOCUS_ORIGIN)};",
        "const out = {};",
        "for (const [name, steps] of CASES) {",
        "  lastPointerAt = -Infinity; S.focusByPointer = false;",
        "  for (const [t, what] of steps) {",
        "    T = t;",
        "    if (what === 'down') notePointer(); else if (what === 'focus') noteFocus(); else noteFocusKey({ key: what });",
        "  }",
        "  out[name] = S.focusByPointer;",
        "}",
        "process.stdout.write(JSON.stringify(out));",
    ])
    got = run_node(node, script, tmp_path)
    assert got == {name: want for name, _, want in FOCUS_ORIGIN}


def test_the_keys_button_and_the_sheet_css(app, html, css):
    assert '<button id="btn-keys"' in html and "<kbd>?</kbd>" in html[html.index('id="btn-keys"'):][:120]
    assert '$("#btn-keys").onclick = (e) => { e.currentTarget.blur(); openKeys(); };' in app
    assert 'openModal("단축키", keySheetHtml(KEY_SHEET));' in js_function(app, "openKeys")
    assert ".keys-sheet section { break-inside: avoid;" in css


# ----------------------------------------------------------------- 프로젝트 고르기·지금 보기

PROJECTS = [{"name": "visible", "title": "가시광", "base": "/p/visible/"},
            {"name": "cones", "title": "<b>라바콘</b>", "base": "/p/cones/"}]


@pytest.fixture(scope="module")
def projects(node, app, tmp_path_factory) -> dict:
    script = "\n".join([
        f"const LIST = {json.dumps(PROJECTS)};",
        "const mk = () => { const c = new Set(); return { cls: c, children: [], attrs: {}, textContent: '', _html: null,",
        "  classList: { toggle(n, on) { if (on) c.add(n); else c.delete(n); } },",
        "  set innerHTML(v) { if (v !== '') throw new Error('innerHTML 로 글을 넣었다: ' + v); this.children = []; },",
        "  appendChild(x) { this.children.push(x); }, setAttribute(k, v) { this.attrs[k] = v; } }; };",
        "const els = { '#projects': mk(), '#proj-list': mk(), '#proj-cur': mk() };",
        "els['#projects'].cls.add('hidden');",
        "const $ = (sel) => els[sel] || null;",
        "const document = { title: '처음', createElement: () => mk() };",
        "let BASE;",
        js_function(app, "renderProjects"),
        "const look = () => ({ hidden: els['#projects'].cls.has('hidden'), cur: els['#proj-cur'].textContent, title: document.title,",
        "  items: els['#proj-list'].children.map((a) => ({ cls: a.className, href: a.href, text: a.textContent, title: a.title,",
        "    current: a.attrs['aria-current'] || null })) });",
        "BASE = '/p/cones/'; renderProjects(LIST); const two = look();",
        "BASE = '/p/visible/'; renderProjects(LIST.slice(0, 1)); const one = look();",
        "BASE = '/p/gone/'; renderProjects(LIST); const unknown = look();",
        "process.stdout.write(JSON.stringify({ two, one, unknown }));",
    ])
    return run_node(node, script, tmp_path_factory.mktemp("proj"))


def test_projects_are_one_selector(projects):
    two = projects["two"]
    assert two["hidden"] is False and two["cur"] == "<b>라바콘</b>" and two["title"] == "<b>라바콘</b> · 로컬 자동 라벨링"
    assert [i["href"] for i in two["items"]] == ["/p/visible/", "/p/cones/"]
    assert [i["cls"] for i in two["items"]] == ["menu-item proj-item", "menu-item proj-item on"]
    assert [i["current"] for i in two["items"]] == [None, "page"]
    assert two["items"][1]["text"] == "<b>라바콘</b>"                 # 제목은 글자로 — innerHTML 이면 대역이 던진다
    assert projects["one"]["hidden"] is True                           # 하나뿐이면 숨는다
    assert projects["unknown"]["cur"] == "프로젝트" and all(i["current"] is None for i in projects["unknown"]["items"])


def test_the_top_bar_markup_and_css(app, html, css):
    top = html[html.index('<header class="topbar">'):html.index("</header>")]
    assert re.search(r'<div class="menu proj-menu hidden" id="projects">\s*<button class="btn menu-btn proj-btn"', top)
    assert 'id="proj-list"' in top and 'class="tabs' not in top and ".tabs" not in css
    assert "renderProjects(list);" in js_function(app, "loadProjects")
    assert ".proj-menu .menu-list { left: 0; right: auto; }" in css           # 왼쪽에 있는 메뉴는 왼쪽에 맞춘다
    # 지금 보기는 밑줄 — 칠한 바탕이 아니다
    on = re.search(r"\.seg-btn\.on \{([^}]*)\}", css).group(1)
    assert "border-bottom-color: var(--accent)" in on and "background" not in on
    assert re.search(r"\.seg \{[^}]*align-self: stretch;", css)                # 밑줄이 상단바 아래 선에 닿는다
    # 좁은 창: 수치가 줄고 단추 글은 꺾이지 않는다
    assert re.search(r"\.counts \{[^}]*white-space: nowrap; min-width: 0; overflow: hidden;", css)
    assert ".actions .btn { white-space: nowrap; }" in css


# ----------------------------------------------------------------- Gemini 리뷰 묶음 11 (2026-12-02, 사본 서버 실기 점검에서)

def test_top_counts_drop_whole_items_instead_of_cutting_a_word(app, css):
    """좁은 창에서 상단 수치가 글자 중간('미라벨' → '미리')에서 잘렸다 — 한 줄 높이로 막고 넘치는 칸은 둘째 줄(안 보임)로 감긴다.
    검수 끝·미라벨·건너뜀(.minor)이 먼저 빠지고 검수 대기·승인됨·휴지통이 남는다(12-13 UI 리뷰 2단계 — 상태 칸과 같은 이름). 전부는 #counts 의 title. 사본 서버에서 1024·1100·1280·1400
    창으로 잘린 칸이 없는 것을 봤다(브라우저)."""
    assert re.search(r"\.counts \{ flex-wrap: wrap; height: 19px; line-height: 19px; row-gap: 0; \}", css)
    assert ".counts .minor { order: 1; }" in css
    body = js_function(app, "loadState")
    for name in ("검수 끝", "미라벨", "건너뜀"):
        assert re.search(r'<span class="minor"[^>]*>' + name, body), name
    for name in ("검수 대기", "승인됨"):
        assert re.search(r"`<span[^>]*>" + name + " <b>", body), name
    assert '$("#counts").title = ' in body


def test_stage_head_wraps_when_the_middle_is_narrow(css):
    """가운데가 좁으면(1024px 창 504px) 위 줄이 넘쳐 '맞춤' 이 밖으로 밀렸다 — 620px 아래에서는 이름이 한 줄을 다 쓰고 도구는 다음
    줄로. 바탕 규칙·759px 규칙보다 뒤에 있어야 이긴다."""
    rule = "@container stage (max-width: 619px) { .stage-head { flex-wrap: wrap; row-gap: 4px; } .stage-head .img-name { flex-basis: 100%; max-width: none; } }"
    assert rule in css
    assert css.index(rule) > css.index("@container stage (max-width: 759px)") > css.index(".stage-head .img-name { flex-shrink: 0; max-width: 30%; }")


def test_keyboard_focus_ring_is_light_enough_to_lose_to_specific_rules(css):
    """Tab 포커스가 어두운 바탕에서 안 보였다 — :focus-visible 링. :where 로 가볍게 두어 따로 정한 표시가 이긴다(사본 서버에서 Tab →
    select 에 2px 파란 테두리를 봤다)."""
    assert (":where(button, a, select, input, textarea, summary, [tabindex]):focus-visible { outline: 2px solid var(--accent); "
            "outline-offset: 2px; }") in css
    assert css.index(":focus-visible") < css.index(".gallery-grid {")       # 뒤의 outline: none 이 이긴다


CF_SCRIPT = """
function el(cls) { const s = new Set(cls); return { attrs: {}, blurred: false,
  classList: { contains: (c) => s.has(c), add: (c) => s.add(c), remove: (c) => s.delete(c), toggle: (c) => (s.has(c) ? (s.delete(c), false) : (s.add(c), true)) },
  setAttribute(k, v) { this.attrs[k] = v; }, getAttribute(k) { return this.attrs[k]; }, blur() { this.blurred = true; } }; }
let panel, tog, inner;
const document = { body: { tag: "body" }, activeElement: null };
const $ = (q) => (q === "#cf-panel" ? panel : q === "#cf-toggle" ? tog : null);
%s
%s
function run(open, key, focusInside) {
  panel = el(open ? [] : ["hidden"]); tog = el([]); tog.attrs["aria-expanded"] = open ? "true" : "false";
  inner = el([]); panel.contains = (n) => n === inner; document.activeElement = focusInside ? inner : document.body;
  const e = { key, prevented: false, stopped: false, preventDefault() { this.prevented = true; }, stopPropagation() { this.stopped = true; } };
  classFilterKey(e);
  return { hidden: panel.classList.contains("hidden"), aria: tog.attrs["aria-expanded"], prevented: e.prevented, stopped: e.stopped, blurred: inner.blurred };
}
process.stdout.write(JSON.stringify({ esc: run(true, "Escape", true), escBody: run(true, "Escape", false), closed: run(false, "Escape", true), other: run(true, "a", true) }));
"""


def test_escape_closes_the_class_filter_popover(node, app, tmp_path):
    """클래스 필터 칸(#cf-panel)이 Esc 로 닫히지 않았다(위 메뉴·태그 칸은 닫혔다). classFilterKey·closeClassFilter 를 가짜 마디로 그대로
    돌린다 — 열린 칸만 닫고 그 Esc 를 막으며(다른 Esc 처리로 가지 않게) 칸 안의 포커스는 놓는다. 캡처 단계로 붙는지는 글자로."""
    got = run_node(node, CF_SCRIPT % (js_function(app, "closeClassFilter"), js_function(app, "classFilterKey")), tmp_path)
    assert got["esc"] == {"hidden": True, "aria": "false", "prevented": True, "stopped": True, "blurred": True}
    assert got["escBody"]["hidden"] and not got["escBody"]["blurred"]
    assert got["closed"] == {"hidden": True, "aria": "false", "prevented": False, "stopped": False, "blurred": False}
    assert got["other"]["hidden"] is False and not got["other"]["prevented"]
    assert 'document.addEventListener("keydown", classFilterKey, true);' in app
    assert "if (!open) fitClassFilter(panel);" in app


PLACE_SCRIPT = """
%s
const W = 400, H = 300, th = 15;
const out = {};
out.below = placeFindLabel(100, 100, 50, 40, 80, th, W, H, []);
out.bottom = placeFindLabel(100, 260, 50, 30, 80, th, W, H, []);                 // 아래 자리는 캔버스 밖 → 위
const placed = [[100, 142, 80, 15]];
out.nudged = placeFindLabel(110, 100, 50, 40, 80, th, W, H, placed);          // 같은 자리가 차 있으면 한 줄 비킨다
out.right = placeFindLabel(380, 100, 30, 30, 80, th, W, H, []);               // 오른쪽 끝을 넘지 않게
out.cramped = placeFindLabel(10, 0, 50, 300, 80, th, W, H, []);               // 위아래 다 밖 → 캔버스 안으로 밀어 넣음
process.stdout.write(JSON.stringify(out));
"""


def test_finding_labels_stay_inside_the_canvas_and_avoid_each_other(node, app, tmp_path):
    """예측 비교 꼬리표가 늘 박스 바로 아래라 붙은 박스끼리 겹치고 화면 맨 아래에서는 캔버스 밖으로 나갔다 — placeFindLabel 을
    그대로 돌린다. '못 봄' 꼬리표에는 오른쪽 목록의 긴 글을 붙이지 않는다(글자로)."""
    got = run_node(node, PLACE_SCRIPT % js_function(app, "placeFindLabel"), tmp_path)
    assert got["below"] == [100, 142]
    assert got["bottom"] == [100, 260 - 15 - 2]
    assert got["nudged"] == [110, 142 + 16]
    assert got["right"] == [400 - 80, 132]
    assert got["cramped"][1] == 300 - 15 and got["cramped"][0] == 10
    body = js_function(app, "drawFindings")
    assert 'f.kind === "unseen" ? `${FIND.label.unseen}: ${clsName(S.boxes[f.label].cls)}`' in body
    assert "placeFindLabel(" in body


CAP_SCRIPT = """
function btn(title) { return { disabled: false, title, dataset: {} }; }
const nodes = { "#cap-camera": { innerHTML: "", value: "" }, "#cap-cam-edit": btn("고치는 설명"), "#cap-cam-del": btn("지우는 설명") };
const $ = (q) => nodes[q];
const esc = (s) => String(s);
const camLabel = (c) => c.key;
const capCamFlags = () => [];
const C = { cur: null, cameras: [] };
%s
capRenderCameras();
const none = { edit: [nodes["#cap-cam-edit"].disabled, nodes["#cap-cam-edit"].title], del: [nodes["#cap-cam-del"].disabled, nodes["#cap-cam-del"].title] };
C.cameras = [{ key: "hw-01", kind: "cctv", place: "x" }];
capRenderCameras();
const some = { edit: [nodes["#cap-cam-edit"].disabled, nodes["#cap-cam-edit"].title], del: [nodes["#cap-cam-del"].disabled, nodes["#cap-cam-del"].title] };
process.stdout.write(JSON.stringify({ none, some }));
"""


def test_capture_edit_and_delete_are_off_without_cameras(node, tmp_path):
    """등록된 카메라가 없으면 영상 캡처의 '고치기…'·'지우기…' 를 끈다(눌러도 빈 칸만 열렸다). 카메라가 생기면 켜고 원래 설명(title)을
    되돌린다 — capRenderCameras 를 가짜 마디로 그대로."""
    cap = (WEB / "capture.js").read_text(encoding="utf-8")
    funcs = js_function((WEB / "app.js").read_text(encoding="utf-8"), "camMatches") + "\n" + js_function(cap, "capRenderCameras")
    got = run_node(node, CAP_SCRIPT % funcs, tmp_path)
    assert got["none"]["edit"][0] is True and "등록된 카메라가 없습니다" in got["none"]["edit"][1]
    assert got["none"]["del"][0] is True
    assert got["some"] == {"edit": [False, "고치는 설명"], "del": [False, "지우는 설명"]}


def test_short_empty_texts_in_narrow_fields(html):
    """250·270px 칸 안에서 잘리거나 꺾이던 글 — id 칸의 예시는 짧게(자세한 것은 title), 이미지 보기의 빈 카메라·템플릿 칸은 짧은 이름과
    title 로."""
    assert 'placeholder="id 로 열기"' in html       # 'id (예: 812, 5493-5497)' 도 250px 칸에서 잘렸다(사본 서버 화면) — 예시는 title
    gal = (WEB / "gallery.js").read_text(encoding="utf-8")
    assert """'<option value="">템플릿 없음</option>'""" in gal
    assert 'add("", "등록된 카메라 없음", ' in gal


# ----------------------------------------------------------------- 좁은 창 (2026-12-07 브라우저 검증 · 사용자 '좌우 칸 줄이기 + 최소 폭')

BODY_MIN = 760


def _lerp_clamp(css: str, var: str) -> tuple[float, float, float, float]:
    """`--이름: clamp(LOpx, calc((100vw - 760px) * K + LOpx), HIpx);` 에서 (LO, K, HI, 시작 폭) — 식 모양을 바꾸면 여기도."""
    m = re.search(var + r": clamp\((\d+)px, calc\(\(100vw - (\d+)px\) \* ([\d.]+) \+ (\d+)px\), (\d+)px\);", css)
    assert m, var
    lo, start, k, lo2, hi = m.groups()
    assert lo == lo2
    return float(lo), float(k), float(hi), float(start)


def _at(spec: tuple[float, float, float, float], w: float) -> float:
    lo, k, hi, start = spec
    return min(hi, max(lo, (w - start) * k + lo))


@pytest.mark.parametrize("window", [480, 662, 760, 820, 900, 1000, 1023, 1024, 1280, 1920])
def test_narrow_windows_shrink_the_side_panels_and_keep_the_canvas(css, window):
    """662px 창에서 250·270px 칸이 520px 를 차지해 캔버스가 142px, 위 줄의 화면 끌기 단추가 오른쪽 칸 밑에 깔렸다. 이제 1024 → 760px
    사이에서 좌우 칸이 250→180·270→220px 로 줄어 가운데가 360px 아래로 가지 않고, 760px 아래는 body 의 최소 폭으로 가로 스크롤한다.
    1024px 이상은 전과 같다. 브라우저(합성 사본 서버, iframe 662·760·820·900·1024·1280px)에서 단추가 가려지지 않고 위 줄·아래 줄·
    상단바가 넘치지 않는 것을 봤다."""
    left, right = _lerp_clamp(css, "--left-min"), _lerp_clamp(css, "--right-w")
    w = max(window, BODY_MIN)                          # 그보다 좁으면 가로 스크롤 — 배치는 760px 창과 같다
    middle = w - _at(left, w) - _at(right, w)
    assert middle >= 360 - 0.5, (window, middle)
    if window >= 1024:
        assert (_at(left, w), _at(right, w)) == (250, 270)


def test_the_narrow_layout_rules_are_wired(app, css):
    assert "grid-template-columns: var(--left-eff) minmax(0, 1fr) var(--right-w);" in css    # 1fr 이면 가운데가 칸 밑으로 넘쳤다
    assert "--left-eff: clamp(var(--left-min), var(--left-w, 250px), max(var(--left-min), min(900px, calc(100vw - 420px - var(--right-w)))));" in css
    assert f"body {{ min-width: {BODY_MIN}px; }}" in css and "html { overflow-x: auto; }" in css
    assert "body.view-gallery .layout { --left-eff: var(--left-min); }" in css
    # 760px 창에서 상단바가 44px 넘쳐 '변경 기록' 이 창 밖으로 — 1024 아래는 앱 이름을 뺀다
    assert "@media (max-width: 1023px) { .topbar .brand { display: none; } }" in css
    # 목록 폭 끌기의 끝은 보이는 오른쪽 칸 폭으로 잰다(줄어든 칸을 270 으로 셈하지 않게)
    assert 'const right = $(".panel-right").getBoundingClientRect().width || 270;' in app
    assert "window.innerWidth - right - 420" in app and "window.innerWidth - 270 - 420" not in app
