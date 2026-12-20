"""검수 서버 (server.py) — 바깥에서 들어오는 요청을 거르는 곳. 임시 DB 로 띄우고 모델은 올리지 않는다.

TestClient 는 `base_url="http://127.0.0.1:7860"` 이어야 한다(기본 testserver 는 Host 검사에서 400).
"""

from __future__ import annotations

import sqlite3
import threading
import time
from datetime import datetime

import pytest

from helpers import CLASSES, box, keys

ONE = {"cls": 2, "cx": 0.25, "cy": 0.5, "w": 0.25, "h": 0.25}
ORIGIN = "http://127.0.0.1:7860"


@pytest.fixture
def client(cfg, store):
    from fastapi.testclient import TestClient

    from autolabel.server import create_app

    app = create_app(cfg, label="시험", bind_host="127.0.0.1")
    with TestClient(app, base_url=ORIGIN) as c:
        yield c


def test_state(client, add_image):
    add_image("a.jpg", status="pending")
    got = client.get("/api/state").json()
    assert got["classes"] == CLASSES
    assert (got["counts"]["pending"], got["counts"]["total"]) == (1, 1)
    assert got["trained"] is False


def test_state_carries_the_tile_settings_the_menu_describes(client, cfg):
    """모델 메뉴 '자동 라벨링 (타일)' 의 설명은 /api/state 의 tiles 로 만든다(app.js tilesTitle — 2026-12-13 UI 리뷰 P2-5). 없는 키는
    기본값, 설정을 고치면 따라가고, 틀린 설정이면 None 이어도 상태 받기는 실패하지 않는다."""
    from autolabel.tiling import DEFAULTS

    got = client.get("/api/state").json()["tiles"]
    for key in ("grid", "min_side", "small_px", "verify_px", "verify_min_side"):
        assert got[key] == DEFAULTS[key], key
    cfg.raw.setdefault("predict", {})["tiles"] = {"verify_min_side": 0}
    assert client.get("/api/state").json()["tiles"]["verify_min_side"] == 0
    cfg.raw["predict"]["tiles"] = {"verify_px": "many"}
    r = client.get("/api/state")
    assert r.status_code == 200 and r.json()["tiles"] is None


def test_class_names_that_break_classes_txt_or_differ_only_in_case_are_refused(client, cfg, store):
    """클래스 더하기·목록 바꾸기는 '#' 로 시작하거나 줄바꿈이 든 이름, 대소문자·빈칸만 다른 이름을 400 으로 (2026-12-01, Gemini 리뷰
    묶음 10) — 전에는 200 으로 받아 classes.txt 를 되살릴 때 주석·두 줄로 읽혔고, 'Car' 와 'car' 가 둘 다 들었다(모델 이름은 대소문자를
    안 가리고 잇는다)."""
    for name in ("#comment", "line1\nline2", "tab\there", "Car", " CAR ", "x" * 65):
        r = client.post("/api/classes", json={"name": name})
        assert r.status_code == 400, name
    assert store.get_classes() == CLASSES
    assert not cfg.classes_txt.exists()                                  # 거절한 요청은 아무것도 안 쓴다
    r = client.post("/api/classes", json={"name": " car "})               # 글자까지 같은 이름은 그 클래스 그대로
    assert r.status_code == 200 and r.json()["index"] == 2
    r = client.post("/api/classes", json={"name": "vest"})
    assert r.status_code == 200 and r.json()["index"] == len(CLASSES)
    assert cfg.classes_txt.read_text(encoding="utf-8").splitlines() == [*CLASSES, "vest"]
    assert not cfg.classes_txt.with_name(cfg.classes_txt.name + ".tmp").exists()
    for names in ([*CLASSES, "Vest", "vest"], [*CLASSES, "#x"], [*CLASSES, "a\nb"]):
        assert client.put("/api/classes", json={"names": names}).status_code == 400, names
    assert store.get_classes() == [*CLASSES, "vest"]


def test_class_checks_and_writes_run_under_one_lock(client, store, monkeypatch):
    """목록 바꾸기의 검사(박스가 쓰는 번호)부터 쓰기까지가 클래스 더하기와 한 잠금이다 (2026-12-01, Gemini 리뷰 묶음 10) — 전에는
    검사·classes.txt 가 잠금 밖이라 둘이 엇갈릴 수 있었다. 목록 바꾸기가 검사에서 멈춰 있는 동안 더하기가 끝나지 않아야 한다.
    검사는 줄일 번호 이상을 쓰는 박스 세기(`Store.boxes_from_class` — 2026-12-05 3988424 독립 검증 store-1 부터 `shrink_why` 가
    부른다. 그 전에는 `max_class_id`)다 — 그 셈에 대역을 건다."""
    from autolabel.store import Store

    inside, release = threading.Event(), threading.Event()
    real = Store.boxes_from_class

    def slow(self, index):                                                # 서버는 제 Store 를 따로 연다 — 클래스에 건다
        inside.set()
        release.wait(5)
        return real(self, index)

    monkeypatch.setattr(Store, "boxes_from_class", slow)
    out = {}
    put = threading.Thread(daemon=True,
                           target=lambda: out.setdefault("put", client.put("/api/classes", json={"names": [*CLASSES, "vest"]})))
    post = threading.Thread(daemon=True,
                            target=lambda: out.setdefault("post", client.post("/api/classes", json={"name": "helmet"})))
    put.start()
    try:
        assert inside.wait(5)
        post.start()
        post.join(0.5)
        waited = post.is_alive() and "post" not in out                   # 잠금을 기다린다
    finally:                                                              # 실패해도 요청을 풀어 준다(안 풀면 클라이언트를 닫다 멈춘다)
        release.set()
        put.join(10)
        if post.is_alive() or post.ident:
            post.join(10)
    assert waited
    assert out["put"].status_code == 200 and out["post"].status_code == 200
    assert store.get_classes() == [*CLASSES, "vest", "helmet"]


@pytest.mark.parametrize("where", ["set_classes", "classes_txt"])
def test_class_list_writes_stay_under_the_lock(client, cfg, store, monkeypatch, where):
    """목록 바꾸기의 쓰기 — DB 의 목록(`Store.set_classes`)과 classes.txt(처리기가 부르는 `server.write_classes_txt_file`) — 도 클래스
    더하기와 한 잠금 안이다. 위 테스트는 검사에만 대역을 걸고 DB 의 목록만 봐서, 쓰기만 잠금 밖으로 옮겨도(검사 뒤에 풀고 쓴 뒤에 다시
    쥐기 · classes.txt 를 잠금을 놓은 뒤에 쓰기 — 12-01 전의 모양) 통과했다. 그러면 그 사이에 끼인 더하기가 classes.txt 에서 빠졌다(DB 끝
    ['vest', 'helmet'], classes.txt 끝 ['cone', 'vest'] — 2026-12-05 5935117 독립 검증 store-4). 쓰기에서 멈춰 있는 동안 더하기가 끝나지
    않아야 하고, 끝난 뒤 DB 와 classes.txt 가 같아야 한다."""
    import autolabel.server as server_mod
    from autolabel.store import Store

    inside, release = threading.Event(), threading.Event()

    def pause():
        if not inside.is_set():                                           # 첫 부름 = 목록 바꾸기(더하기는 그 뒤에 보낸다)
            inside.set()
            release.wait(5)

    if where == "set_classes":
        real_set = Store.set_classes

        def slow_set(self, names, **kw):                                  # 서버는 제 Store 를 따로 연다 — 클래스에 건다
            if kw.get("drop_extra"):                                      # 목록 바꾸기의 쓰기만(더하기는 add_class 다)
                pause()
            return real_set(self, names, **kw)

        monkeypatch.setattr(Store, "set_classes", slow_set)
    else:
        real_txt = server_mod.write_classes_txt_file

        def slow_txt(c, names):
            pause()
            return real_txt(c, names)

        monkeypatch.setattr(server_mod, "write_classes_txt_file", slow_txt)
    out = {}
    put = threading.Thread(daemon=True,
                           target=lambda: out.setdefault("put", client.put("/api/classes", json={"names": [*CLASSES, "vest"]})))
    post = threading.Thread(daemon=True,
                            target=lambda: out.setdefault("post", client.post("/api/classes", json={"name": "helmet"})))
    put.start()
    try:
        assert inside.wait(5)
        post.start()
        post.join(0.5)
        waited = post.is_alive() and "post" not in out                   # 잠금을 기다린다
    finally:                                                              # 실패해도 요청을 풀어 준다(안 풀면 클라이언트를 닫다 멈춘다)
        release.set()
        put.join(10)
        if post.is_alive() or post.ident:
            post.join(10)
    assert waited
    assert out["put"].status_code == 200 and out["post"].status_code == 200
    want = [*CLASSES, "vest", "helmet"]
    assert store.get_classes() == want
    assert cfg.classes_txt.read_text(encoding="utf-8").splitlines() == want


# ----------------------------------------------------------------- 박스 저장

def test_save_boxes(client, store, add_image):
    i = add_image("a.jpg", status="pending", boxes=[box()])
    r = client.put(f"/api/images/{i}/boxes", json={"boxes": [ONE, {**ONE, "cx": 0.99, "conf": 0.5, "origin": "auto"}]})
    assert r.status_code == 200
    row = store.get_image(i)
    assert r.json() == {"ok": True, "n_boxes": 2, "n_before": 1, "n_history": 1, "rev": row["rev"],
                        "uncertainty": row["uncertainty"]}         # 목록 줄의 색 — tests/test_uncertainty_masks.py
    saved = store.get_boxes(i)
    assert keys(saved[:1]) == keys([box(cx=0.25, conf=None, origin="human")])
    assert saved[1].cx + saved[1].w / 2 == pytest.approx(1.0)           # 화면 밖으로 나간 몫은 잘라 넣는다
    assert store.box_history(i)[0]["source"] == "ui"


@pytest.mark.parametrize("body", [
    '{"boxes": [{"cls": 0, "cx": NaN, "cy": 0.5, "w": 0.1, "h": 0.1}]}',
    '{"boxes": [{"cls": 0, "cx": 0.5, "cy": 0.5, "w": Infinity, "h": 0.1}]}',
    '{"boxes": [{"cls": 0, "cx": 0.5, "cy": 0.5, "w": 0, "h": 0.1}]}',
    '{"boxes": [{"cls": -1, "cx": 0.5, "cy": 0.5, "w": 0.1, "h": 0.1}]}',
    '{"boxes": [], "masks": [{"x1": 0, "y1": 0, "x2": NaN, "y2": 1}]}',
])
def test_bad_numbers_are_rejected_not_saved(client, store, add_image, body):
    """2026-11-05 — NaN 리터럴을 받은 박스가 '이미지 전체' 박스로 둔갑해 저장됐다."""
    i = add_image("a.jpg", status="pending", boxes=[box()])
    r = client.put(f"/api/images/{i}/boxes", content=body, headers={"Content-Type": "application/json"})
    assert r.status_code == 422
    assert keys(store.get_boxes(i)) == keys([box()]) and store.history_count(i) == 0


def test_a_box_entirely_outside_the_picture_is_refused_not_silently_dropped(client, store, add_image):
    """2026-12-18 2차 리뷰 P1-04 — 박스 둘 중 하나의 중심을 2.0(이미지 오른쪽 밖)으로 보내면 200 이 오고 박스가 하나로 줄었다. 이제 몇 번째
    박스인지 말하고 422(아무것도 안 씀). 화면은 박스를 이미지 안으로 잘라 보내므로 이 길은 도구·옛 화면이다."""
    i = add_image("a.jpg", status="pending", boxes=[box(), box(cx=0.25)])
    sent = [{"cls": 0, "cx": 0.5, "cy": 0.5, "w": 0.2, "h": 0.2}, {"cls": 0, "cx": 2.0, "cy": 0.5, "w": 0.2, "h": 0.2}]
    r = client.put(f"/api/images/{i}/boxes", json={"boxes": sent})
    assert r.status_code == 422 and "2번째 박스가 이미지와 겹치지 않습니다" in r.json()["detail"]
    assert len(store.get_boxes(i)) == 2 and store.history_count(i) == 0


def test_unknown_class_and_unknown_image(client, store, add_image):
    i = add_image("a.jpg", status="pending", boxes=[box()])
    assert client.put(f"/api/images/{i}/boxes", json={"boxes": [{**ONE, "cls": len(CLASSES)}]}).status_code == 400
    assert client.put("/api/images/99999/boxes", json={"boxes": [ONE]}).status_code == 404
    assert keys(store.get_boxes(i)) == keys([box()])


# ----------------------------------------------------------------- 가릴 영역과 test

def test_masks_are_saved_only_when_sent(client, store, add_image):
    i = add_image("a.jpg", status="pending", boxes=[box()], split="train")
    area = {"x1": 0.5, "y1": 0.5, "x2": 0.75, "y2": 0.75}
    assert client.put(f"/api/images/{i}/boxes", json={"boxes": [ONE], "masks": [area]}).status_code == 200
    assert store.get_masks(i) == [(0.5, 0.5, 0.75, 0.75)]
    assert client.put(f"/api/images/{i}/boxes", json={"boxes": [ONE]}).status_code == 200       # 영역을 싣지 않은 저장
    assert store.get_masks(i) == [(0.5, 0.5, 0.75, 0.75)]
    assert client.put(f"/api/images/{i}/boxes", json={"boxes": [ONE], "masks": []}).status_code == 200
    assert store.get_masks(i) == []


def test_a_template_skips_a_photo_that_is_shown_turned(client, store, add_image):
    """여러 장에 템플릿을 넣을 때 화면 비율은 **파일의 EXIF 회전을 적용해** 본다.

    DB 의 크기는 회전 전 원시 크기다 — 16:9 로 찍은 폰 세로 사진은 원시 비율이 16:9 템플릿과 같지만 화면에서는 9:16 으로 돈다.
    2026-11-16 전에는 DB 비율이 맞으면 파일을 열지 않아 그런 사진에 영역이 엉뚱한 자리에 들어갔다. 파일을 못 여는 장은 DB 의
    크기를 믿고, 그것도 어긋나면 unreadable 로 센다.
    """
    from pathlib import Path

    from PIL import Image

    def make(name: str, *, turned: bool = False, file: bool = True, size=(192, 108)) -> int:
        image_id = add_image(name, camera="cam-01", boxes=[box()], size=size)      # DB 에는 원시 크기가 들어간다
        if file:
            path = Path(store.get_image(image_id)["path"])
            path.parent.mkdir(parents=True, exist_ok=True)
            exif = Image.Exif()
            if turned:
                exif[0x0112] = 6                    # Orientation 6 — 시계 방향으로 90도 돌려 본다
            Image.new("RGB", size, (90, 120, 150)).save(path, exif=exif)
        return image_id

    flat, turned = make("flat.jpg"), make("turned.jpg", turned=True)
    gone, odd = make("gone.jpg", file=False), make("odd.jpg", file=False, size=(100, 100))
    tpl, _ = store.save_mask_template("화면 글자", [(0.0, 0.0, 0.25, 0.1)], width=1920, height=1080)

    r = client.post("/api/bulk/mask-template", json={"ids": [flat, turned, gone, odd], "template_id": tpl})
    assert r.status_code == 200
    out = r.json()
    assert (out["changed"], out["aspect"], out["unreadable"]) == (2, 1, 1)
    assert store.get_masks(flat) == store.get_masks(gone) == [(0.0, 0.0, 0.25, 0.1)]
    assert store.get_masks(turned) == [] and store.get_masks(odd) == []


def test_test_images_take_masks_too(client, store, add_image):
    """2026-11-24 사용자 결정 — test 의 가릴 영역은 칠하지 않고 채점에서 빼는 자리다(masks.py). 전에는 409 로 막았다."""
    i = add_image("a.jpg", status="approved", boxes=[box()], split="test")
    area = {"x1": 0.5, "y1": 0.5, "x2": 0.75, "y2": 0.75}
    r = client.put(f"/api/images/{i}/boxes", json={"boxes": [ONE], "masks": [area, {"pts": PTS}]})
    assert r.status_code == 200
    assert store.get_masks(i) == [(0.5, 0.5, 0.75, 0.75), tuple(map(tuple, PTS))]
    meta = client.get(f"/api/images/{i}").json()
    assert "mask_block" not in meta and meta["masks"] == [[0.5, 0.5, 0.75, 0.75], PTS]


def test_images_of_a_camera_pinned_to_test_take_masks_too(client, cfg, store, add_image):
    cfg.cameras.write_text("cameras:\n  cam-01:\n    kind: cctv\n    place: 시험 장소\n    split: test\n", encoding="utf-8")
    i = add_image("a.jpg", status="pending", camera="cam-01")           # 전에는 분할 전이어도 막았다
    area = {"x1": 0.5, "y1": 0.5, "x2": 0.75, "y2": 0.75}
    assert client.put(f"/api/images/{i}/boxes", json={"boxes": [], "masks": [area]}).status_code == 200
    assert store.get_masks(i) == [(0.5, 0.5, 0.75, 0.75)]


# ----------------------------------------------------------------- 가릴 영역 — 다각형 (2026-11-19)

PTS = [[0.1, 0.1], [0.4, 0.15], [0.2, 0.45]]


def test_polygon_masks_go_through_the_api(client, store, add_image):
    i = add_image("a.jpg", status="pending", boxes=[box()], split="train")
    rect = {"x1": 0.5, "y1": 0.5, "x2": 0.75, "y2": 0.75}
    r = client.put(f"/api/images/{i}/boxes", json={"boxes": [ONE], "masks": [rect, {"pts": PTS}]})
    assert r.status_code == 200
    assert store.get_masks(i) == [(0.5, 0.5, 0.75, 0.75), tuple(map(tuple, PTS))]
    meta = client.get(f"/api/images/{i}").json()
    assert meta["masks"] == [[0.5, 0.5, 0.75, 0.75], PTS]               # 사각형은 숫자 넷, 다각형은 점 목록
    assert meta["mask_poly"] is True                                    # 화면은 이것이 있을 때만 다각형을 그리게 한다
    # pts 가 있으면 다각형이다 — 함께 온 x1~y2 는 보지 않는다(바깥 사각형을 실어 보내는 화면이 있어도)
    both = {"x1": 0.0, "y1": 0.0, "x2": 1.0, "y2": 1.0, "pts": PTS}
    assert client.put(f"/api/images/{i}/boxes", json={"boxes": [ONE], "masks": [both]}).status_code == 200
    assert store.get_masks(i) == [tuple(map(tuple, PTS))]


@pytest.mark.parametrize("mask, status", [
    ({"pts": [[0.1, "NaN"], [0.4, 0.15], [0.2, 0.45]]}, 422),           # 숫자가 아닌 꼭짓점
    ({"pts": [[0.1, 0.1, 0.3], [0.4, 0.15], [0.2, 0.45]]}, 422),        # 점은 (x, y) 둘
    ({"x1": 0.1, "y1": 0.1}, 422),                                      # 사각형도 다각형도 아니다
    ({"pts": [[0.1 + 0.001 * k, 0.1 + 0.3 * (k % 2)] for k in range(101)]}, 400),     # 꼭짓점 한도(MAX_POINTS)
])
def test_bad_polygons_are_rejected_not_saved(client, store, add_image, mask, status):
    i = add_image("a.jpg", status="pending", boxes=[box()])
    r = client.put(f"/api/images/{i}/boxes", json={"boxes": [ONE], "masks": [mask]})
    assert r.status_code == status
    assert store.get_masks(i) == [] and keys(store.get_boxes(i)) == keys([box()])


def test_nan_inside_polygon_points_is_422(client, store, add_image):
    i = add_image("a.jpg", status="pending", boxes=[box()])
    body = '{"boxes": [], "masks": [{"pts": [[0.1, NaN], [0.4, 0.15], [0.2, 0.45]]}]}'
    r = client.put(f"/api/images/{i}/boxes", content=body, headers={"Content-Type": "application/json"})
    assert r.status_code == 422 and store.get_masks(i) == []


def test_restoring_history_brings_polygons_back(client, store, add_image):
    i = add_image("a.jpg", status="pending", boxes=[box()], split="train")
    client.put(f"/api/images/{i}/boxes", json={"boxes": [ONE], "masks": [{"pts": PTS}]})
    moved = [PTS[0], [0.45, 0.15], PTS[2]]
    client.put(f"/api/images/{i}/boxes", json={"boxes": [ONE], "masks": [{"pts": moved}]})
    entry = client.get(f"/api/images/{i}/history").json()["entries"][0]          # 꼭짓점을 옮긴 저장
    assert (entry["masks_before"], entry["masks_after"]) == ([PTS], [moved])
    r = client.post(f"/api/images/{i}/history/{entry['id']}/restore", json={"which": "before"})
    assert r.status_code == 200 and r.json()["masks"] == [PTS]
    assert store.get_masks(i) == [tuple(map(tuple, PTS))]


def test_polygon_templates_through_the_api(client, store, add_image):
    i = add_image("a.jpg", status="pending", boxes=[box()], split="train")
    rect = {"x1": 0.5, "y1": 0.5, "x2": 0.75, "y2": 0.75}
    r = client.post("/api/mask-templates", json={"name": "다각형", "masks": [rect, {"pts": PTS}], "width": 1280, "height": 720})
    assert r.status_code == 200
    (tpl,) = client.get("/api/mask-templates").json()["templates"]
    assert tpl["rects"] == [[0.5, 0.5, 0.75, 0.75], PTS]
    too_many = {"pts": [[0.1 + 0.001 * k, 0.1 + 0.3 * (k % 2)] for k in range(101)]}
    assert client.post("/api/mask-templates", json={"name": "많다", "masks": [too_many]}).status_code == 400
    r = client.post("/api/bulk/mask-template", json={"ids": [i], "template_id": tpl["id"]})
    assert r.json()["changed"] == 1
    assert store.get_masks(i) == [(0.5, 0.5, 0.75, 0.75), tuple(map(tuple, PTS))]
    assert client.post("/api/history/batch/revert", json={"batch": r.json()["batch"]}).json()["reverted"] == 1
    assert store.get_masks(i) == []


# ----------------------------------------------------------------- 다른 사이트에서 부르기 막기 (_RequestGuard)

def status_call(client, **headers):
    """상태 바꾸기 요청 — 없는 이미지라 거름망을 지나면 404 다."""
    return client.post("/api/images/99999/status", json={"status": "approved"}, headers=headers).status_code


def test_plain_and_same_origin_requests_pass(client):
    assert status_call(client) == 404                                   # 헤더 없는 요청(urllib·curl — scheduled_stop.py)
    assert status_call(client, **{"Sec-Fetch-Site": "same-origin"}) == 404
    assert status_call(client, **{"Sec-Fetch-Site": "none"}) == 404
    assert status_call(client, Origin=ORIGIN) == 404
    assert status_call(client, Origin="http://localhost:7860", Host="localhost:7860") == 404


@pytest.mark.parametrize("headers", [
    {"Sec-Fetch-Site": "cross-site"},
    {"Sec-Fetch-Site": "same-site"},
    {"Origin": "http://evil.example"},
    {"Origin": "http://127.0.0.1:9999"},                # 같은 PC 의 다른 포트도 다른 출처
    {"Origin": "null"},
])
def test_cross_site_writes_are_refused(client, headers):
    """2026-11-05 — 본문 없는 POST(학습·정리·휴지통 비우기)는 아무 사이트의 페이지나 보낼 수 있었다."""
    assert status_call(client, **headers) == 403


def test_cross_site_reads_are_not_blocked(client):
    assert client.get("/api/state", headers={"Sec-Fetch-Site": "cross-site"}).status_code == 200


@pytest.mark.parametrize("host", ["evil.example:7860", "evil.example", "192.168.0.10:7860"])
def test_foreign_host_header_is_refused(client, host):
    """DNS rebinding — 남의 도메인을 127.0.0.1 로 돌려 들어오면 Host 가 그 도메인이다."""
    assert client.get("/api/state", headers={"Host": host}).status_code == 400


def test_static_files_are_revalidated(client):
    """함정 11 의 한 겹 — 화면 파일은 no-cache 라 서버를 다시 켠 뒤 옛 app.js 가 돌지 않는다."""
    r = client.get("/app.js")
    assert r.status_code == 200 and r.headers["cache-control"] == "no-cache"


def test_error_responses_are_never_cached(client, cfg, add_image):
    """크롬은 캐시 헤더가 없는 410 을 기한 없이 캐시한다 — 파일이 잠깐 없을 때 받은 '원본 파일이 사라졌습니다' 가 파일이
    돌아온 뒤에도 그 썸네일 주소에 남았다(2026-11-15 시험 서버: 같은 주소가 캐시로는 410, 캐시를 건너뛰면 200)."""
    gone = add_image("gone.jpg", folder=cfg.db.parent)     # 행만 있고 파일은 없다(프로젝트 폴더 안 — 밖이면 403)
    for url in (f"/api/images/{gone}/thumb?s=256", f"/api/images/{gone}/file"):
        r = client.get(url)
        assert (r.status_code, r.headers["cache-control"]) == (410, "no-store"), url
    r = client.get("/api/images/999999")
    assert (r.status_code, r.headers["cache-control"]) == (404, "no-store")
    assert client.get("/no-such-file.js").headers["cache-control"] == "no-store"
    assert "no-store" not in client.get("/api/state").headers.get("cache-control", "")      # 성공한 응답은 그대로


def test_error_responses_are_never_cached_under_a_project_tab(cfg, store, add_image):
    """프로젝트 탭(`/p/<이름>/`)으로 띄운 서버에서도 같다 — 평소 `labeler.py review` 가 이 꼴이다."""
    from types import SimpleNamespace

    from fastapi.testclient import TestClient

    from autolabel.server import create_multi_app

    gone = add_image("gone.jpg", folder=cfg.db.parent)
    app = create_multi_app([SimpleNamespace(name="t", title="시험", cfg=cfg)], bind_host="127.0.0.1")
    with TestClient(app, base_url=ORIGIN) as c:
        r = c.get(f"/p/t/api/images/{gone}/thumb?s=256")
        assert (r.status_code, r.headers["cache-control"]) == (410, "no-store")


# ----------------------------------------------------------------- 하루 사본 (2026-11-21)

class _Clock(datetime):
    """naive now() 만 바꾸는 시계 — UTC 기록(now(timezone.utc))은 진짜 시각 그대로."""
    t = datetime(2026, 11, 19, 9, 59, 2)

    @classmethod
    def now(cls, tz=None):
        return datetime.now(tz) if tz is not None else cls.t


@pytest.fixture
def clock(monkeypatch):
    """server·store 의 '지금' 을 갈아 날짜를 넘긴다. store 쪽도 갈아 두어, 고치기 전 코드(켤 때만 뜨던)로 돌려도 켤 때의
    사본 이름은 같고 '날이 바뀐 뒤 첫 변경' 에서만 갈린다."""
    from autolabel import server
    from autolabel import store as store_mod

    monkeypatch.setattr(_Clock, "t", datetime(2026, 11, 19, 9, 59, 2))
    monkeypatch.setattr(server, "datetime", _Clock)
    monkeypatch.setattr(store_mod, "datetime", _Clock)
    return _Clock


def backups(cfg) -> list[str]:
    d = cfg.db.parent / "backups"
    return sorted(p.name for p in d.glob("*.db")) if d.exists() else []


def n_boxes(db, image_id: int) -> int:
    con = sqlite3.connect(db)
    try:
        return con.execute("SELECT COUNT(*) FROM boxes WHERE image_id=?", (image_id,)).fetchone()[0]
    finally:
        con.close()


def test_daily_backup_on_first_write_after_midnight(cfg, store, add_image, clock):
    """2026-11-21 — 하루 사본을 켤 때만 떠서, 자정을 넘겨 켜 둔 검수 서버는 다시 켤 때까지 새 사본이 없었다
    (검수 사본의 11-20 작업이 그랬다)."""
    from fastapi.testclient import TestClient

    from autolabel.server import create_app

    cfg.raw["backup"]["keep"] = 14
    i = add_image("a.jpg", status="pending", boxes=[box()])
    app = create_app(cfg, label="시험", bind_host="127.0.0.1")
    day1, day2 = "labeling_20261119_095902.db", "labeling_20261120_001000.db"
    assert backups(cfg) == [day1]                                           # 켤 때
    with TestClient(app, base_url=ORIGIN) as c:
        clock.t = datetime(2026, 11, 19, 23, 59, 59)
        assert c.put(f"/api/images/{i}/boxes", json={"boxes": [ONE]}).status_code == 200
        assert backups(cfg) == [day1]                                       # 같은 날
        clock.t = datetime(2026, 11, 20, 0, 10, 0)
        assert c.get("/api/state").status_code == 200
        assert backups(cfg) == [day1]                                       # 읽기만 해서는 뜨지 않는다
        r = c.put(f"/api/images/{i}/boxes", json={"boxes": [ONE, {**ONE, "cx": 0.75}]})
        assert r.status_code == 200
        assert backups(cfg) == [day1, day2]
        assert n_boxes(cfg.db.parent / "backups" / day2, i) == 1            # 그날 첫 변경 앞의 상태(박스 1 → 2)
        clock.t = datetime(2026, 11, 20, 9, 0, 0)
        assert c.put(f"/api/images/{i}/boxes", json={"boxes": [ONE]}).status_code == 200
        assert backups(cfg) == [day1, day2]                                 # 그날은 한 번만


def test_daily_backup_under_a_project_tab(cfg, store, add_image, clock):
    """프로젝트 탭(`/p/<이름>/`)으로 띄운 서버에서도 — 평소 `labeler.py review` 가 이 꼴이다(프로젝트 앱마다 제 DB)."""
    from types import SimpleNamespace

    from fastapi.testclient import TestClient

    from autolabel.server import create_multi_app

    cfg.raw["backup"]["keep"] = 14
    i = add_image("a.jpg", status="pending")
    app = create_multi_app([SimpleNamespace(name="t", title="시험", cfg=cfg)], bind_host="127.0.0.1")
    with TestClient(app, base_url=ORIGIN) as c:
        clock.t = datetime(2026, 11, 20, 0, 10, 0)
        assert c.get("/api/projects").status_code == 200
        assert c.put(f"/p/t/api/images/{i}/boxes", json={"boxes": [ONE]}).status_code == 200
    assert backups(cfg) == ["labeling_20261119_095902.db", "labeling_20261120_001000.db"]


def test_daily_backup_off_when_keep_zero(clock, client, cfg, add_image):
    i = add_image("a.jpg", status="pending")
    clock.t = datetime(2026, 11, 20, 0, 10, 0)
    assert client.put(f"/api/images/{i}/boxes", json={"boxes": [ONE]}).status_code == 200
    assert not (cfg.db.parent / "backups").exists()


def test_daily_backup_failure_does_not_block_saving(cfg, store, add_image, clock, monkeypatch, capsys):
    """사본을 못 떠도 저장은 되고, 그날은 다시 시도하지 않는다(디스크가 찼을 때 저장마다 뜨려 들지 않게)."""
    from fastapi.testclient import TestClient

    from autolabel import store as store_mod
    from autolabel.server import create_app

    cfg.raw["backup"]["keep"] = 14
    i = add_image("a.jpg", status="pending")
    app = create_app(cfg, label="시험", bind_host="127.0.0.1")
    tried = []

    def full(self, keep=14, now=None):
        tried.append(now)
        raise OSError("디스크가 가득 찼다")

    monkeypatch.setattr(store_mod.Store, "backup_daily", full)
    with TestClient(app, base_url=ORIGIN) as c:
        clock.t = datetime(2026, 11, 20, 0, 10, 0)
        for cx in (0.25, 0.5, 0.75):
            assert c.put(f"/api/images/{i}/boxes", json={"boxes": [{**ONE, "cx": cx}]}).status_code == 200
    assert tried == [datetime(2026, 11, 20, 0, 10, 0)]
    assert "DB 백업 실패" in capsys.readouterr().out
    assert store.get_boxes(i)[0].cx == pytest.approx(0.75)


def test_daily_backup_once_under_concurrent_writes(store, clock, monkeypatch):
    """날이 바뀐 직후 요청이 몰려도(자동 저장·썸네일) 사본은 하나다 — 늦게 온 요청은 앞의 것을 기다렸다 지나간다."""
    from autolabel import store as store_mod
    from autolabel.server import _DailyBackup

    made = []

    def slow(self, keep=14, now=None):
        time.sleep(0.05)
        made.append(now)

    monkeypatch.setattr(store_mod.Store, "backup_daily", slow)
    daily = _DailyBackup(store, 14, "시험")
    clock.t = datetime(2026, 11, 20, 0, 10, 0)
    threads = [threading.Thread(target=daily.run) for _ in range(8)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert made == [datetime(2026, 11, 20, 0, 10, 0)] and not daily.due()


def test_writes_that_arrive_while_the_daily_backup_copies_wait_for_it(store, clock, monkeypatch):
    """2026-11-23 Gemini 리뷰 — `run` 이 사본을 뜨기 **전에** 오늘 날짜를 적어서, 뜨는 동안 들어온 변경 요청은 `due()` 에서
    '오늘 것은 끝났다' 를 보고 기다리지 않은 채 DB 에 썼다(날이 바뀐 뒤의 변경이 그날 사본에 섞일 수 있었다). 위의 테스트는
    `run` 만 불러 이 길(`_BackupOnWrite` → `due()`)을 지나지 않는다 — 여기서는 미들웨어를 두 요청으로 부른다."""
    import asyncio

    from autolabel import store as store_mod
    from autolabel.server import _BackupOnWrite, _DailyBackup

    copying, release = threading.Event(), threading.Event()
    events: list[str] = []

    def slow(self, keep=14, now=None):
        events.append("사본 시작")
        copying.set()
        assert release.wait(5)
        events.append("사본 끝")

    async def app(scope, receive, send):                    # 변경 요청이 DB 에 쓰는 자리
        events.append(f"쓰기 {scope['path']}")

    monkeypatch.setattr(store_mod.Store, "backup_daily", slow)
    daily = _DailyBackup(store, 14, "시험")
    daily.day = datetime(2026, 11, 19).date()               # 켤 때 뜬 것 — 어제
    clock.t = datetime(2026, 11, 20, 0, 10, 0)
    guard = _BackupOnWrite(app, daily)

    def put(path):
        asyncio.run(guard({"type": "http", "method": "PUT", "path": path}, None, None))

    first = threading.Thread(target=put, args=("/a",))
    first.start()
    assert copying.wait(5)                                  # 자정 뒤 첫 변경이 사본을 뜨는 중에
    second = threading.Thread(target=put, args=("/b",))
    second.start()
    time.sleep(0.2)                                         # 기다리지 않는다면 이 사이에 쓴다
    assert "쓰기 /b" not in events
    release.set()
    first.join(5)
    second.join(5)
    assert events == ["사본 시작", "사본 끝", "쓰기 /a", "쓰기 /b"] or events == ["사본 시작", "사본 끝", "쓰기 /b", "쓰기 /a"]
    assert not daily.due()


# ----------------------------------------------------------------- 여러 장을 한꺼번에 바꾸는 요청의 상한 (2026-11-27)

@pytest.mark.parametrize("url, body", [
    ("/api/bulk/tag", {"tag_id": 1}),
    ("/api/bulk/domain", {"domain": "cctv"}),
    ("/api/bulk/mask-template", {"template_id": 1}),
    ("/api/bulk/camera", {"camera": "cam-01"}),
])
def test_bulk_requests_refuse_an_endless_id_list(client, url, body):
    """이미지 id 목록은 20,000개까지 — 넘으면 일을 시작하기 전에 422 (Gemini 리뷰 묶음 8: 전에는 카메라 옮기기에만 있었다)."""
    from autolabel.server import BULK_IDS_MAX

    assert BULK_IDS_MAX == 20000
    r = client.post(url, json={**body, "ids": list(range(1, BULK_IDS_MAX + 2))})
    assert r.status_code == 422, r.text
    assert client.post(url, json={**body, "ids": [999999]}).status_code != 422       # 상한 안이면 꼴은 받는다


def test_numbers_past_the_sqlite_range_are_a_400_not_a_500(client, add_image):
    """주소·쿼리·본문의 정수가 SQLite 정수의 범위(±2^63)를 넘으면 400 (2026-12-09 Gemini 묶음 15 P2-7) — 전에는 sqlite3 가 값을 넘길 때
    낸 OverflowError 가 500 이었다(TestClient 는 그것을 예외로 던진다). 범위 안의 없는 번호는 그대로 404."""
    big = 2 ** 63
    for r in (client.get(f"/api/images/{big}"), client.get(f"/api/images/{-big - 1}"),
              client.put(f"/api/images/{big}/boxes", json={"boxes": []}),
              client.get("/api/images", params={"status": "all", "offset": big})):
        assert r.status_code == 400 and "너무 큽니다" in r.json()["detail"], (r.request.url, r.text)
    assert client.get(f"/api/images/{big - 1}").status_code == 404


def test_list_limits_must_be_positive(client, add_image):
    """목록의 limit 은 1 이상·offset 은 0 이상 (P2-7) — SQLite 는 LIMIT -1 을 '끝까지' 로 읽어 음수 limit 이 한도 없이 전부를 줬다."""
    for i in range(3):
        add_image(f"l{i}.jpg", status="pending")
    assert len(client.get("/api/images", params={"status": "pending", "limit": 1}).json()["images"]) == 1
    for params in ({"limit": -1}, {"limit": 0}, {"offset": -1}, {"ids": "1,2", "offset": -1}):
        r = client.get("/api/images", params={"status": "pending", **params})
        assert r.status_code == 422, (params, r.text)
    assert client.get("/api/history", params={"limit": -1}).status_code == 422


def test_capture_frame_lists_are_capped_at_one_extraction(client):
    """영상 캡처의 번호 목록(뺄 것·넣을 것)은 한 번에 뽑는 장수까지 — 세션을 찾기 전에 422."""
    from autolabel.capture import MAX_FRAMES

    sid = "20261127_120000_abcd"
    many = list(range(MAX_FRAMES + 1))
    assert client.put(f"/api/capture/{sid}/state", json={"drop": many, "upto": 1}).status_code == 422
    assert client.post(f"/api/capture/{sid}/commit", json={"keep": many}).status_code == 422
    assert client.put(f"/api/capture/{sid}/state", json={"drop": [1], "upto": 1}).status_code == 404


def test_original_and_thumb_refuse_files_outside_the_project(client, cfg, store, tmp_path):
    """받은 DB 의 path 가 프로젝트 밖의 파일을 가리키면 (2026-11-29, GPT-6.2 Astra 리뷰) — 파일이 있어도 원본·썸네일은 403 이고
    있는지도 알리지 않는다(없는 밖 파일도 403). DB 폴더 안과 설정 data 에 적은 바깥 폴더의 그림은 그대로 내준다. DB 폴더 안의
    링크가 밖을 가리키면 밖이다(이 PC 가 링크를 만들 수 있을 때)."""
    from PIL import Image

    def row(path: Path, make: bool = True) -> int:
        if make:
            path.parent.mkdir(parents=True, exist_ok=True)
            Image.new("RGB", (40, 30), (200, 10, 10)).save(path, "JPEG")
        store.ingest_batch([{"path": str(path), "source": "collected", "width": 40, "height": 30, "status": "pending",
                             "boxes": [], "camera": None}])
        with store.connect() as con:
            return int(con.execute("SELECT id FROM images WHERE path=?", (str(path),)).fetchone()[0])

    secret = row(tmp_path / "secret" / "s.jpg")
    nothing = row(tmp_path / "secret" / "none.jpg", make=False)
    ours = row(cfg.unlabeled / "_" / "in.jpg")
    ext = row(tmp_path / "ext" / "e.jpg")
    for i in (secret, nothing, ext):
        for url in (f"/api/images/{i}/file", f"/api/images/{i}/thumb?s=160"):
            r = client.get(url)
            assert r.status_code == 403 and "내주지 않습니다" in r.json()["detail"], url
            assert r.headers["cache-control"] == "no-store"
    for url in (f"/api/images/{ours}/file", f"/api/images/{ours}/thumb?s=160"):
        assert client.get(url).status_code == 200, url
    cfg.raw["data"]["unlabeled"] = str(tmp_path / "ext")             # 사람이 설정에 적은 바깥 폴더
    assert client.get(f"/api/images/{ext}/file").status_code == 200
    assert client.get(f"/api/images/{ext}/thumb?s=160").status_code == 200
    link = cfg.db.parent / "linked.jpg"
    try:
        link.symlink_to(tmp_path / "secret" / "s.jpg")
    except OSError:
        return                                                         # 링크를 못 만드는 PC(Windows 일반 권한)
    assert client.get(f"/api/images/{row(link, make=False)}/file").status_code == 403


def test_db_folder_meta_files_and_folders_are_not_served(client, cfg, store, tmp_path):
    """그림 폴더 안이어도 그림 파일만 (2026-11-29, Gemini 리뷰 #2) — DB 폴더의 cameras.yaml(장소 이름)·labeling.db·백업 자리의
    그림·확장자가 그림인 폴더는 원본·썸네일로 내주지 않는다. 받은 DB 의 rel 이 그 자리를 가리켜도 열 때 path 를 그리로 고치지 않는다."""
    from autolabel.store import Store
    from PIL import Image

    base = cfg.db.parent
    (base / "cameras.yaml").write_text("cam-1:\n  place: 비밀\n", encoding="utf-8")
    (base / "backups").mkdir(exist_ok=True)
    Image.new("RGB", (8, 8)).save(base / "backups" / "b.jpg")
    (base / "unlabeled" / "_" / "folder.jpg").mkdir(parents=True)

    def row(path: Path) -> int:
        store.ingest_batch([{"path": str(path), "source": "collected", "width": 8, "height": 8, "status": "pending",
                             "boxes": [], "camera": None}])
        with store.connect() as con:
            return int(con.execute("SELECT id FROM images WHERE path=?", (str(path),)).fetchone()[0])

    for target in (base / "cameras.yaml", cfg.db, base / "backups" / "b.jpg"):
        i = row(target)
        for url in (f"/api/images/{i}/file", f"/api/images/{i}/thumb?s=160"):
            assert client.get(url).status_code == 403, (target.name, url)
    d = row(base / "unlabeled" / "_" / "folder.jpg")
    assert client.get(f"/api/images/{d}/file").status_code == 410          # 폴더 — 전에는 FileResponse 가 500
    assert client.get(f"/api/images/{d}/thumb?s=160").status_code == 410

    gone = row(tmp_path / "moved-away" / "x.jpg")                          # 받은 DB: path 의 파일은 없고 rel 이 메타 파일
    with store.connect() as con:
        con.execute("UPDATE images SET rel='cameras.yaml' WHERE id=?", (gone,))
    again = Store(cfg.db)
    assert store.get_image(gone)["path"] == str(tmp_path / "moved-away" / "x.jpg")
    assert again.relocated and again.relocated["bad"] == 1


def test_a_picture_named_link_to_a_meta_file_is_not_served(client, cfg, store, tmp_path):
    """그림 이름의 링크가 그림 아닌 자리(DB 폴더의 cameras.yaml)로 가면 원본·썸네일로 내주지 않는다 (2026-12-01, Gemini 리뷰 묶음 10).
    전에는 확장자를 적힌 이름으로만 봐서 `Config.image_file_ok` 가 참이었다(푼 자리가 DB 폴더 안이라 그림 폴더 검사도 지났다)."""
    from test_image_relpath import picture_link_to_non_picture

    base = cfg.db.parent
    link = base / "unlabeled" / "c01" / "evil.jpg"
    picture_link_to_non_picture(link, base)
    assert not cfg.image_file_ok(link)
    store.ingest_batch([{"path": str(link), "source": "collected", "width": 8, "height": 8, "status": "pending",
                         "boxes": [], "camera": None}])
    with store.connect() as con:
        i = int(con.execute("SELECT id FROM images WHERE path=?", (str(link),)).fetchone()[0])
    for url in (f"/api/images/{i}/file", f"/api/images/{i}/thumb?s=160"):
        assert client.get(url).status_code == 403, url
    real = base / "unlabeled" / "c01" / "ok.jpg"
    real.write_bytes(b"x")
    assert cfg.image_file_ok(real)                                        # 평범한 그림은 그대로


def test_sam_and_live_prediction_do_not_open_files_outside_the_project(client, store, tmp_path):
    """SAM(점·박스로 박스 만들기)과 예측 비교(P)도 그림 폴더 밖·그림 아닌 path 는 열지 않는다(403, Gemini 리뷰 #3-2) — 모델을 올리기
    전에 막는다."""
    from PIL import Image

    p = tmp_path / "secret" / "s.jpg"
    p.parent.mkdir(parents=True)
    Image.new("RGB", (8, 8)).save(p)
    store.ingest_batch([{"path": str(p), "source": "collected", "width": 8, "height": 8, "status": "pending",
                         "boxes": [], "camera": None}])
    with store.connect() as con:
        i = int(con.execute("SELECT id FROM images WHERE path=?", (str(p),)).fetchone()[0])
    assert client.get(f"/api/images/{i}/predict").status_code == 403
    assert client.post(f"/api/images/{i}/segment", json={"point": [0.5, 0.5], "cls": 0}).status_code == 403


def test_a_template_overwritten_after_the_confirm_is_not_applied(client, store, add_image):
    """확인창을 연 사이 다른 탭이 같은 이름의 템플릿을 덮어썼다 — 전에는 id 만 실어 확인하지 않은 영역([0.6, 0.6, 0.8, 0.8])이
    200 으로 들어갔다(2026-12-20 4차 전체 리뷰 P2-06). 이제 화면이 실은 지문(sha)이 지금 템플릿과 다르면 409, 아무것도 안 바꾼다.
    이름만 바꾼 것은 넣을 영역이 같아 막지 않는다. 지문을 안 싣는 옛 화면은 전처럼 지금 것을 넣는다."""
    i = add_image("a.jpg", status="pending", boxes=[box()], split="train")
    first = {"x1": 0.1, "y1": 0.1, "x2": 0.2, "y2": 0.2}
    client.post("/api/mask-templates", json={"name": "t", "masks": [first], "width": 1280, "height": 720})
    (seen,) = client.get("/api/mask-templates").json()["templates"]
    assert seen["sha"]
    r = client.post("/api/mask-templates", json={"name": "t", "masks": [{"x1": 0.6, "y1": 0.6, "x2": 0.8, "y2": 0.8}],
                                                 "width": 1280, "height": 720, "overwrite": True})
    assert r.status_code == 200, r.text
    r = client.post("/api/bulk/mask-template", json={"ids": [i], "template_id": seen["id"], "template_sha": seen["sha"]})
    assert r.status_code == 409 and r.json()["template_changed"] is True, r.text
    assert store.get_masks(i) == [] and store.history_count(i) == 0
    (now,) = client.get("/api/mask-templates").json()["templates"]
    assert client.put(f"/api/mask-templates/{now['id']}", json={"name": "t2"}).status_code == 200
    (renamed,) = client.get("/api/mask-templates").json()["templates"]
    assert renamed["sha"] == now["sha"]
    r = client.post("/api/bulk/mask-template", json={"ids": [i], "template_id": now["id"], "template_sha": now["sha"]})
    assert r.status_code == 200 and store.get_masks(i) == [(0.6, 0.6, 0.8, 0.8)], r.text


def test_an_opened_image_is_read_at_one_moment(client, store, add_image, monkeypatch):
    """한 장을 열면(`GET /api/images/<id>`) 줄·박스·영역·태그·이력 수를 한 읽기 트랜잭션으로 읽는다 (2026-12-20 4차 전체 리뷰 P3-01) —
    전에는 따로 읽어, 줄을 읽은 뒤 다른 연결(다른 탭)이 저장하면 새 박스·영역에 옛 편집 버전 rev 가 붙어 나가 다음 저장이 괜히
    '충돌' 이 됐다. 여기서는 영역을 읽기 직전에 다른 연결이 박스·영역·태그를 바꾼다 — 응답은 모두 그 전의 것이어야 한다."""
    from autolabel import store as store_mod
    from autolabel.store import Store

    i = add_image("a.jpg", status="pending", boxes=[box()])
    before = client.get(f"/api/images/{i}").json()
    tag = store.create_tag("야간")
    other = Store(store.db_path)
    real = store_mod._read_masks
    fired = []

    def meanwhile(con, image_id):
        if not fired:
            fired.append(1)
            other.set_boxes(i, [box(), box(cx=0.2)])
            other.set_masks(i, [(0.1, 0.1, 0.3, 0.3)])
            other.set_image_tag([i], tag, True)
        return real(con, image_id)

    monkeypatch.setattr(store_mod, "_read_masks", meanwhile)
    got = client.get(f"/api/images/{i}").json()
    assert fired
    assert got["rev"] == before["rev"] and len(got["boxes"]) == 1 and got["masks"] == [] and got["tags"] == []
    assert got["n_history"] == before["n_history"]
    monkeypatch.setattr(store_mod, "_read_masks", real)
    now = client.get(f"/api/images/{i}").json()                            # 다시 열면 바뀐 것이 한 벌로
    assert now["rev"] == store.get_image(i)["rev"] > before["rev"]
    assert len(now["boxes"]) == 2 and len(now["masks"]) == 1 and now["tags"] == [tag]
    assert client.get("/api/images/999999").status_code == 404
