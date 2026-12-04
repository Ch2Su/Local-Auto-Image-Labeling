"""클래스 칸 — 잘못 더한 빈 클래스 지우기와 가려진 박스 빼고 세기 (2026-12-03 사용자 요청).

사용자 요청: '클래스 추가는 있는데 잘못 추가했을 경우 빈 클래스 삭제 기능이 있었으면 좋겠습니다. 가릴 영역에 가려진 박스는 현재 클래스
표시에서 뺐으면 좋겠습니다.'

- **세기**: `store.class_box_counts` 가 가릴 영역이 반 이상 덮은 박스(`masks.drops` — 학습 라벨에서 빠지는 박스)를 total·상태별 수에서
  빼고 `masked` 로 따로 센다. 영역이 있는 이미지의 판정은 (편집 버전, updated_at) 으로 캐시한다 — 다른 Store(서버와 도구는 따로 연다)가
  바꿔도 트리거가 편집 버전을 올리니 따라와야 한다. `drop_masked=False` 는 전부(지워도 되는지 볼 때).
- **지우기**: 맨 끝 클래스만, 박스가 하나도 없을 때만(휴지통·가려진 박스 포함), 설정 파일의 classes·class_map 이 가리키는 클래스는 아니고,
  작업이 돌지 않을 때만. 이름이 지금 목록과 다르면(다른 탭이 바꿈) 409. 지운 뒤 classes.txt 를 다시 쓴다.
- **2026-12-04 코드 리뷰**: 저장·되돌리기·같은 자리 일괄 수정이 클래스 번호를 확인한 뒤 쓰기 전에 그 클래스가 지워지면(또는 목록 바꾸기가
  확인한 뒤 그새 박스가 저장되면) 쓰는 트랜잭션이 다시 보고 막는다 — 서버가 목록을 읽은 바로 뒤에 다른 요청이 끝난 꼴을 대역으로
  만든다. classes.txt 를 못 쓰면 500 이 아니라 warning. 가림 캐시는 영역 한 줄을 못 읽어도 셈을 멈추지 않고, 다시 재는 SQL 은 잠금
  밖에서 돈다.
"""

from __future__ import annotations

import os
from pathlib import Path

import pytest

from helpers import CLASSES, box, keys
from test_server import ORIGIN

CAR, PERSON, BICYCLE = 2, 0, 1
# 가릴 영역(왼쪽 반)이 car(x .15–.35)를 다 덮고, bicycle(x .45–.65)은 4분의 1만, person(x .65–.85)은 안 덮는다
LEFT = (0.0, 0.0, 0.5, 1.0)


def hidden_car_image(add_image, store, name="a.jpg", *, status="approved"):
    i = add_image(name, status=status, boxes=[box(CAR, cx=0.25, w=0.2), box(BICYCLE, cx=0.55, w=0.2),
                                              box(PERSON, cx=0.75, w=0.2)])
    store.set_masks(i, [LEFT])
    return i


@pytest.fixture
def client(cfg, store):
    from fastapi.testclient import TestClient

    from autolabel.server import create_app

    app = create_app(cfg, label="시험", bind_host="127.0.0.1")
    with TestClient(app, base_url=ORIGIN) as c:
        yield c


# ----------------------------------------------------------------- 세기


def test_counts_leave_out_boxes_hidden_by_masks(store, add_image):
    hidden_car_image(add_image, store)
    add_image("b.jpg", status="pending", boxes=[box(CAR)])
    got = store.class_box_counts()
    assert got[CAR] == {"total": 1, "pending": 1, "masked": 1}             # 승인 장의 car 는 가려져 approved 칸이 없다
    assert got[BICYCLE] == {"total": 1, "approved": 1}                     # 4분의 1만 덮였다 — 학습 라벨에 남는다
    assert got[PERSON] == {"total": 1, "approved": 1}
    every = store.class_box_counts(drop_masked=False)
    assert every[CAR] == {"total": 2, "approved": 1, "pending": 1}         # 지워도 되는지 볼 때는 전부
    assert "masked" not in every[BICYCLE]


def test_counts_match_the_label_files(store, add_image):
    """빼는 판정이 학습 세트·내보내기·데이터 점검과 같은가 — `masks.drops` 로 따로 센 것과 견준다(꼭 반·조금 모자람·다각형)."""
    from autolabel import masks as M

    cases = [
        ([box(CAR, cx=0.3, w=0.2)], [(0.0, 0.0, 0.32, 1.0)]),                         # 60% — 빠진다
        ([box(CAR, cx=0.3, w=0.2)], [(0.0, 0.0, 0.28, 1.0)]),                         # 40% — 남는다
        ([box(PERSON, cx=0.5, cy=0.5, w=0.4, h=0.4)], [((0.25, 0.25), (0.75, 0.25), (0.75, 0.6), (0.25, 0.6))]),  # 다각형 75%
        ([box(PERSON, cx=0.5, cy=0.5, w=0.4, h=0.4)], [((0.25, 0.25), (0.5, 0.25), (0.5, 0.5), (0.25, 0.5))]),    # 다각형 25%
        ([box(BICYCLE, cx=0.3, w=0.2)], [(0.0, 0.0, 0.25, 1.0), (0.24, 0.0, 0.32, 1.0)]),   # 겹친 둘의 합집합 60%
    ]
    want: dict[int, int] = {}
    gone = 0
    for k, (boxes, rects) in enumerate(cases):
        i = add_image(f"c{k}.jpg", boxes=boxes)
        store.set_masks(i, rects)
        for b in boxes:
            if M.drops(b, M.clean(rects)):
                gone += 1
            else:
                want[b.cls] = want.get(b.cls, 0) + 1
    got = store.class_box_counts()
    assert {c: v["total"] for c, v in got.items() if v["total"]} == want
    assert sum(v.get("masked", 0) for v in got.values()) == gone
    assert (gone, want) == (3, {CAR: 1, PERSON: 1})                         # 입력이 뜻한 대로 갈렸다


def test_hidden_cache_follows_every_change(cfg, store, add_image, monkeypatch):
    """캐시는 (편집 버전, updated_at) 이 같은 이미지만 다시 재지 않는다 — 영역·박스·상태 바꾸기, 다른 Store 의 쓰기, 이미지 지우기."""
    import autolabel.store as store_mod
    from autolabel.store import Store

    a = hidden_car_image(add_image, store)
    b = hidden_car_image(add_image, store, "b.jpg")
    calls = []
    real = store_mod._masked_out
    monkeypatch.setattr(store_mod, "_masked_out", lambda row, rects, **kw: calls.append(int(row["image_id"])) or real(row, rects, **kw))

    assert store.class_box_counts()[CAR] == {"total": 0, "masked": 2}
    assert sorted(set(calls)) == [a, b]
    calls.clear()
    assert store.class_box_counts()[CAR] == {"total": 0, "masked": 2}
    assert calls == []                                                     # 바뀐 것이 없으면 다시 재지 않는다

    store.set_status(b, "pending")                                         # 상태는 캐시하지 않는다
    assert store.class_box_counts()[CAR] == {"total": 0, "masked": 2}
    store.set_masks(a, [])                                                 # 영역을 다 지웠다
    assert store.class_box_counts()[CAR] == {"total": 1, "approved": 1, "masked": 1}
    store.set_masks(a, [LEFT])
    assert store.class_box_counts()[CAR] == {"total": 0, "masked": 2}
    calls.clear()
    other = Store(cfg.db)                                                  # 서버·도구는 Store 를 따로 연다
    other.set_boxes(b, [box(CAR, cx=0.75, w=0.2)])                         # 가려지지 않는 자리로 옮겼다
    assert store.class_box_counts()[CAR] == {"total": 1, "pending": 1, "masked": 1}
    assert set(calls) == {b}                                               # 바뀐 장만 다시 잰다
    store.delete_images([a])
    assert store.class_box_counts()[CAR] == {"total": 1, "pending": 1}
    assert a not in store._hidden_cache


# ----------------------------------------------------------------- 지우기 (store)


def test_remove_last_class_only_when_it_is_the_last_and_empty(store, add_image):
    from autolabel.store import ClassChanged, ClassInUse

    store.set_classes([*CLASSES, "oops"])
    last = len(CLASSES)
    for index, name in ((last - 1, CLASSES[-1]), (last, "other"), (last + 1, "oops")):
        with pytest.raises(ClassChanged):
            store.remove_last_class(index, name)
    i = add_image("t.jpg", status="trashed", boxes=[box(last)])            # 휴지통 박스도 박스다
    store.set_masks(i, [(0.0, 0.0, 1.0, 1.0)])                             # 가려진 박스도
    with pytest.raises(ClassInUse) as err:
        store.remove_last_class(last, "oops")
    assert err.value.n == 1
    assert store.get_classes() == [*CLASSES, "oops"]
    store.set_boxes(i, [])
    store.remove_last_class(last, "oops")
    assert store.get_classes() == CLASSES


def test_history_refs_count_rows_that_hold_the_class(store, add_image):
    last = len(CLASSES)
    store.set_classes([*CLASSES, "oops"])
    i = add_image("a.jpg", boxes=[box(last), box(CAR)])
    j = add_image("b.jpg", boxes=[box(CAR)])
    store.set_boxes(i, [box(CAR)])                                         # 전: oops 가 든 목록
    store.set_boxes(i, [box(CAR, cx=0.4)])                                 # 전·후 모두 oops 없음
    store.set_boxes(j, [box(PERSON)])
    assert store.class_history_refs(last) == 1
    assert store.class_history_refs(CAR) == 3
    assert store.class_history_refs(PERSON) == 1


# ----------------------------------------------------------------- 서버


def test_state_sends_masked_counts_and_locked_classes(client, store, add_image):
    hidden_car_image(add_image, store)
    st = client.get("/api/state").json()
    assert st["class_boxes"][CAR] == {"total": 0, "masked": 1}
    assert st["class_boxes"][PERSON] == {"total": 1, "approved": 1}
    assert st["class_locked"] == list(range(len(CLASSES)))                 # 설정 파일의 클래스는 화면에서 못 지운다
    assert client.post("/api/classes", json={"name": "oops"}).status_code == 200
    assert client.get("/api/state").json()["class_locked"] == list(range(len(CLASSES)))


def test_remove_class_endpoint(client, cfg, store, add_image):
    last = len(CLASSES)
    url = "/api/classes/remove"
    for name in ("oops", "vest"):
        assert client.post("/api/classes", json={"name": name}).status_code == 200

    r = client.post(url, json={"index": last - 1, "name": CLASSES[-1]})
    assert r.status_code == 409 and "설정 파일" in r.json()["detail"]
    r = client.post(url, json={"index": last, "name": "oops"})
    assert r.status_code == 409 and "맨 끝" in r.json()["detail"]
    assert client.post(url, json={"index": last + 1, "name": "oops"}).status_code == 409     # 다른 탭이 바꾼 목록
    assert client.post(url, json={"index": last + 5, "name": "x"}).status_code == 404

    i = add_image("t.jpg", status="trashed", boxes=[box(last + 1)])
    r = client.post(url, json={"index": last + 1, "name": "vest"})
    assert r.status_code == 409 and "1개" in r.json()["detail"]
    store.set_boxes(i, [])
    r = client.post(url, json={"index": last + 1, "name": "vest", "dry_run": True})
    assert r.status_code == 200 and r.json() == {"index": last + 1, "name": "vest", "history": 1}
    assert store.get_classes() == [*CLASSES, "oops", "vest"]               # 미리 보기는 지우지 않는다

    r = client.post(url, json={"index": last + 1, "name": "vest"})
    assert r.status_code == 200 and r.json()["classes"] == [*CLASSES, "oops"]
    assert store.get_classes() == [*CLASSES, "oops"]
    assert cfg.classes_txt.read_text(encoding="utf-8").splitlines() == [*CLASSES, "oops"]
    r = client.post(url, json={"index": last, "name": "oops"})             # 이제 맨 끝
    assert r.status_code == 200 and store.get_classes() == CLASSES
    assert client.get("/api/state").json()["classes"] == CLASSES


def test_remove_preview_counts_boxes_past_the_list_like_the_real_remove(client, store, add_image):
    """목록 밖 번호(손상된 박스 — 클래스를 SQL 로 줄였다 등)의 박스가 있으면 진짜 지우기(`store.remove_last_class` — `cls >= 번호`)는
    막는데, 미리 보기(dry_run)는 그 번호만 세어 통과시켰다 — 화면은 묻기 창까지 띄운 뒤 '그새 이 클래스 박스가 1개 생겼습니다' 로
    끝났다(지우려던 클래스 자체의 박스는 0개였다 — 2026-12-04 다시 리뷰). 이제 둘 다 같은 규칙으로 막고 까닭을 말한다. 화면의 수
    (`/api/state`)는 목록 안 번호만 주니 × 는 켜진 채다."""
    last = len(CLASSES)
    url = "/api/classes/remove"
    assert client.post("/api/classes", json={"name": "oops"}).status_code == 200
    i = add_image("t.jpg", status="trashed", boxes=[box(last + 2)])        # 목록에 없는 번호(oops 다음다음)
    for dry in (True, False):
        r = client.post(url, json={"index": last, "name": "oops", "dry_run": dry})
        assert r.status_code == 409, r.text
        assert "목록에 없는 번호" in r.json()["detail"] and "1개" in r.json()["detail"], r.text
        # 찾을 곳 — 그 박스가 든 이미지의 id 와 'id 로 열기'(상태를 가리지 않는다 — 이 이미지는 휴지통에 있다). 전에는 데이터 점검의
        # '박스 위치' 로 보냈는데 그 보기는 휴지통에 든 이미지를 열지 않아, 이 장면의 박스는 어디에서도 못 찾았다(2026-12-04 8c34aa0 검증 B3)
        detail = r.json()["detail"]
        assert f"이미지 1장의 id: {i}." in detail and "'id 로 열기'" in detail and "cls_" not in detail, r.text
    found = client.get("/api/images", params={"ids": str(i)}).json()              # 그 칸이 부르는 길 — 휴지통에 있어도 연다
    assert [row["id"] for row in found["images"]] == [i] and found["missing"] == []
    assert store.get_classes() == [*CLASSES, "oops"]
    assert client.get("/api/state").json()["class_boxes"][last] == {"total": 0}  # 화면은 모른다 — 서버가 까닭을 알린다
    store.set_boxes(i, [])
    assert client.post(url, json={"index": last, "name": "oops", "dry_run": True}).status_code == 200
    assert client.post(url, json={"index": last, "name": "oops"}).status_code == 200
    assert store.get_classes() == CLASSES


def test_remove_preview_counts_boxes_whose_image_row_is_gone(client, store, add_image, cfg):
    """이미지 행이 없는 박스(외래 키가 꺼진 sqlite3 셸로 images 행을 지웠다 등)도 진짜 지우기(`cls >= 번호` — boxes 표 그대로)는 막는데,
    미리 보기는 이미지를 잇는 class_box_counts 로 세어 통과시켰다 — 묻기 창까지 띄운 뒤 '그새 … 생겼습니다' 409 였다(2026-12-04 세 번째
    리뷰). 이제 둘 다 boxes 표 그대로 센다(`store.boxes_from_class`)."""
    import sqlite3

    last = len(CLASSES)
    url = "/api/classes/remove"
    assert client.post("/api/classes", json={"name": "oops"}).status_code == 200
    i = add_image("t.jpg", status="pending", boxes=[box(last), box(last + 1)])
    con = sqlite3.connect(cfg.db)                       # 외래 키 꺼짐(sqlite3 기본) — 앱 밖의 손
    try:
        with con:
            con.execute("DELETE FROM images WHERE id=?", (i,))
    finally:
        con.close()
    assert store.boxes_from_class(last) == {last: 1, last + 1: 1}
    assert store.boxes_from_class(last + 2) == {}
    assert store.boxes_from_class_detail(last) == {last: (1, 1), last + 1: (1, 1)}
    for dry in (True, False):
        r = client.post(url, json={"index": last, "name": "oops", "dry_run": dry})
        assert r.status_code == 409, r.text
        detail = r.json()["detail"]
        # 어느 화면에도 없는 박스다 — '바꾸거나 지운 뒤에'·데이터 점검의 cls_N 으로 보내지 않고 그 박스라고 말한다(2026-12-04 독립
        # 검증 V6: 전에는 "'oops' 박스가 1개 … 바꾸거나 지운 뒤에" 였는데 클래스 칸·목록·데이터 점검 모두 0 이었다)
        assert "이미지 행이 없는 박스가 2개" in detail and "어느 화면에도 나오지 않" in detail, detail
        assert "'oops' 박스가" not in detail and "목록에 없는 번호" not in detail and "cls_" not in detail, detail
        assert "backups/" in detail and "DELETE FROM boxes WHERE image_id NOT IN (SELECT id FROM images)" in detail, detail
    assert store.get_classes() == [*CLASSES, "oops"]
    st = client.get("/api/state").json()
    assert st["class_boxes"][last] == {"total": 0}                          # 화면에는 정말 없다
    assert client.get("/api/health", params={"scope": "all", "masked": "keep"}).json()["classes"][last]["boxes"] == 0


def test_remove_class_names_each_kind_of_blocking_box(client, store, add_image, cfg):
    """보이는 박스·목록 밖 번호·이미지 행이 없는 박스가 함께 있으면 셋을 따로 센다 — 이미지 행이 없는 것은 앞의 둘에 넣지 않는다
    (2026-12-04 독립 검증 V6). 목록 밖 번호는 그 박스가 든 이미지의 id 로 'id 로 열기' 에 보낸다 — 이미지 목록의 클래스 필터는 목록
    안 번호만 받는다(400 — 같은 날 8c34aa0 검증 B3). 데이터 점검의 '박스 위치' 에도 그 번호가 나온다(휴지통에 든 것은 빼고)."""
    import sqlite3

    last = len(CLASSES)
    url = "/api/classes/remove"
    assert client.post("/api/classes", json={"name": "oops"}).status_code == 200
    a = add_image("a.jpg", status="approved", boxes=[box(last), box(last), box(last + 1)])
    gone = add_image("b.jpg", status="pending", boxes=[box(last), box(last + 3)])
    con = sqlite3.connect(cfg.db)                       # 외래 키 꺼짐 — 앱 밖의 손
    try:
        with con:
            con.execute("DELETE FROM images WHERE id=?", (gone,))
    finally:
        con.close()
    r = client.post(url, json={"index": last, "name": "oops", "dry_run": True})
    assert r.status_code == 409, r.text
    detail = r.json()["detail"]
    assert "'oops' 박스가 2개" in detail and "목록에 없는 번호의 박스가 1개" in detail, detail
    assert "이미지 행이 없는 박스가 2개" in detail, detail
    assert f"이미지 1장의 id: {a}." in detail and "'id 로 열기'" in detail, detail       # 행이 없는 이미지는 열 수 없으니 빼고
    # 데이터 점검에도 있다 — 히트맵의 그 번호(범위 휴지통만 빼고 전부·가려진 박스 넣고 셈)
    heat = client.get("/api/health/heatmap", params={"scope": "all", "masked": "keep", "cls": last + 1}).json()
    assert heat["boxes"] == 1, heat
    assert client.get("/api/images", params={"status": "live", "cls": last + 1}).status_code == 400   # 목록 필터는 안 받는다
    # 클래스 표의 줄은 목록 안인지(listed)를 함께 준다 — 화면은 목록 밖 줄을 눌렀을 때 그 400 대신 박스 위치로 보낸다
    rows = {r["idx"]: r for r in client.get("/api/health", params={"scope": "all", "masked": "keep"}).json()["classes"]}
    assert (rows[last]["listed"], rows[last + 1]["listed"], rows[last + 1]["name"]) == (True, False, f"cls_{last + 1}")
    assert all(rows[i]["listed"] for i in range(last + 1))
    assert store.get_classes() == [*CLASSES, "oops"]


def test_remove_class_refused_while_a_job_runs(client, store, monkeypatch):
    from autolabel import jobs as jobs_mod

    store.set_classes([*CLASSES, "oops"])
    monkeypatch.setattr(jobs_mod.JobManager, "busy", property(lambda self: True))
    r = client.post("/api/classes/remove", json={"index": len(CLASSES), "name": "oops"})
    assert r.status_code == 409
    assert store.get_classes() == [*CLASSES, "oops"]


def test_class_list_change_refused_while_a_job_runs(client, store, monkeypatch):
    """목록 바꾸기(PUT /api/classes — 줄이기 포함)도 작업이 도는 동안은 409 — 자동 라벨링은 시작할 때 읽은 목록으로 박스를 만들어,
    도는 동안 줄이면 목록 밖 번호의 박스가 남았다(2026-12-04 다시 리뷰 — 지우기는 이미 막았다. 그 뒤 쓰기도 번호를 다시 봐 그 장을
    건너뛰지만, 그러면 그 장들의 예측이 조용히 빠진다)."""
    from autolabel import jobs as jobs_mod

    store.set_classes([*CLASSES, "oops"])
    busy = jobs_mod.JobManager.busy
    monkeypatch.setattr(jobs_mod.JobManager, "busy", property(lambda self: True))
    r = client.put("/api/classes", json={"names": CLASSES})
    assert r.status_code == 409 and "작업이 도는 중" in r.json()["detail"], r.text
    assert store.get_classes() == [*CLASSES, "oops"]
    monkeypatch.setattr(jobs_mod.JobManager, "busy", busy)
    assert client.put("/api/classes", json={"names": CLASSES}).status_code == 200
    assert store.get_classes() == CLASSES


def test_class_map_targets_are_locked(client, cfg, store):
    """class_map 이 모델 클래스를 받아 오는 클래스는 못 지운다 — 지우면 그 별칭이 갈 곳을 잃는다. 틀린 모양이면 전부 잠근다."""
    last = len(CLASSES)
    store.set_classes([*CLASSES, "oops"])
    cfg.raw["class_map"] = {"Traffic Light": "oops"}
    assert client.get("/api/state").json()["class_locked"] == list(range(last + 1))
    r = client.post("/api/classes/remove", json={"index": last, "name": "oops"})
    assert r.status_code == 409 and "class_map" in r.json()["detail"]
    cfg.raw["class_map"] = ["not", "a", "dict"]
    assert client.get("/api/state").json()["class_locked"] == list(range(last + 1))
    assert client.post("/api/classes/remove", json={"index": last, "name": "oops"}).status_code == 409
    del cfg.raw["class_map"]
    assert client.post("/api/classes/remove", json={"index": last, "name": "oops"}).status_code == 200
    assert store.get_classes() == CLASSES


def test_shorter_config_list_leaves_the_rest_removable(client, cfg, store):
    """설정 파일보다 DB 의 목록이 길면(화면에서 더한 것) 그 뒤만 지울 수 있다 — 설정 파일이 짧아진 경우도."""
    cfg.raw["classes"] = CLASSES[:8]
    st = client.get("/api/state").json()
    assert st["class_locked"] == list(range(8))
    assert client.post("/api/classes/remove", json={"index": 8, "name": CLASSES[8]}).status_code == 409   # 맨 끝이 아니다
    assert client.post("/api/classes/remove", json={"index": 9, "name": CLASSES[9]}).status_code == 200
    assert store.get_classes() == CLASSES[:9]


# ----------------------------------------------------------------- 지우기와 쓰기가 겹칠 때 (2026-12-04 코드 리뷰)


def after_the_nth_read(monkeypatch, act, nth=1):
    """서버가 클래스 목록을 nth 번째로 읽은 바로 뒤에 다른 요청(act)이 끝난 꼴 — 그 틈이 요청의 확인과 쓰기 사이다. 서버는 Store 를
    따로 여니 대역은 클래스에 건다(tests/CLAUDE.md '경합'). 돌았는지는 돌려준 목록으로 본다."""
    from autolabel.store import Store

    real = Store.get_classes
    seen, fired = [], []

    def stale(self):
        out = real(self)
        seen.append(len(out))
        if len(seen) == nth:
            act()
            fired.append(True)
        return out

    monkeypatch.setattr(Store, "get_classes", stale)
    return fired


def test_box_save_refused_when_its_class_was_removed_after_the_check(client, store, add_image, monkeypatch):
    """박스 저장이 번호를 확인한 뒤 쓰기 전에 다른 탭이 그 (빈 맨 끝) 클래스를 지웠다 — 전에는 목록에 없는 번호의 박스가 남아, 나중에
    더한 클래스가 그 번호를 이어받아 그 박스를 말없이 가져갔다. 이제 쓰는 트랜잭션이 다시 보고 400(아무것도 안 씀)."""
    last = len(CLASSES)
    store.set_classes([*CLASSES, "oops"])
    i = add_image("a.jpg", status="pending", boxes=[box(CAR)])
    rev = store.get_image(i)["rev"]
    fired = after_the_nth_read(monkeypatch, lambda: store.remove_last_class(last, "oops"))
    r = client.put(f"/api/images/{i}/boxes",
                   json={"boxes": [{"cls": last, "cx": 0.5, "cy": 0.5, "w": 0.2, "h": 0.2}], "rev": rev})
    assert fired and r.status_code == 400 and str(last) in r.json()["detail"]
    assert store.get_classes() == CLASSES
    assert keys(store.get_boxes(i)) == keys([box(CAR)]) and store.history_count(i) == 0
    assert store.max_class_id() < last
    assert store.add_class("vest") == last and keys(store.get_boxes(i)) == keys([box(CAR)])   # 새 클래스가 가져갈 박스가 없다


def test_history_restore_refused_when_its_class_was_removed_after_the_check(client, store, add_image, monkeypatch):
    last = len(CLASSES)
    store.set_classes([*CLASSES, "oops"])
    i = add_image("a.jpg", status="pending", boxes=[box(last)])
    store.set_boxes(i, [box(CAR)])                                         # 이력 한 줄 — 전: oops 박스
    entry = store.box_history(i)[0]
    fired = after_the_nth_read(monkeypatch, lambda: store.remove_last_class(last, "oops"))
    r = client.post(f"/api/images/{i}/history/{entry['id']}/restore",
                    json={"which": "before", "rev": store.get_image(i)["rev"]})
    assert fired and r.status_code == 400
    assert store.get_classes() == CLASSES and keys(store.get_boxes(i)) == keys([box(CAR)])


@pytest.mark.parametrize("nth", [1, 2])
def test_same_place_apply_refused_when_the_target_class_was_removed_after_the_check(client, store, add_image,
                                                                                   monkeypatch, nth):
    """같은 자리 일괄 수정 — 미리 보기 조건을 확인할 때(1) 또는 묶음 이름을 지을 때(2) 읽은 목록 뒤에 그 클래스를 지웠다. 전에는
    1 이면 묶음 이름에서 500, 2 면 목록에 없는 번호로 바꿨다. 이제 둘 다 400 이고 아무것도 안 바꾼다. 같은 묶음(grp)은 대역으로 준다."""
    from autolabel.store import Store

    last = len(CLASSES)
    store.set_classes([*CLASSES, "oops"])
    i = add_image("a.jpg", boxes=[box(CAR, cx=0.3)])
    j = add_image("b.jpg", boxes=[box(CAR, cx=0.3)])
    with store.connect() as con:
        rows = [{**dict(r), "split": None, "status": "approved", "iou": 1.0}
                for r in con.execute("SELECT id, image_id, cls, cx, cy, w, h FROM boxes WHERE image_id=?", (j,))]
    monkeypatch.setattr(Store, "same_place",
                        lambda self, image_id, ref, *, from_cls, iou_min: {"grp": "g1", "group_size": 2, "matches": rows})
    fired = after_the_nth_read(monkeypatch, lambda: store.remove_last_class(last, "oops"), nth=nth)
    r = client.post(f"/api/images/{i}/same-place/apply", json={"box": [0.3, 0.5, 0.25, 0.25], "to_cls": last, "expected": 1})
    assert fired and r.status_code == 400, r.text
    assert store.get_classes() == CLASSES
    assert [b.cls for b in store.get_boxes(j)] == [CAR] and store.history_count(j) == 0


def test_class_list_shrink_refused_when_a_box_was_saved_after_the_check(client, store, add_image, monkeypatch):
    """목록 바꾸기(PUT /api/classes)가 박스가 쓰는 번호를 확인한 뒤 줄이기 전에 그 번호의 박스가 저장됐다 — 전에는 목록 밖 번호의
    박스를 남기고 줄였다. 이제 줄이는 트랜잭션이 다시 세어 400."""
    from autolabel.store import Store

    last = len(CLASSES)
    store.set_classes([*CLASSES, "oops"])
    i = add_image("a.jpg", boxes=[])
    real = Store.max_class_id

    def stale(self):
        out = real(self)
        store.set_boxes(i, [box(last)])                                    # 확인 바로 뒤에 다른 탭이 저장했다
        return out

    monkeypatch.setattr(Store, "max_class_id", stale)
    r = client.put("/api/classes", json={"names": CLASSES})
    assert r.status_code == 400 and "1개" in r.json()["detail"]
    assert store.get_classes() == [*CLASSES, "oops"] and [b.cls for b in store.get_boxes(i)] == [last]


def test_store_checks_classes_inside_the_write(store, add_image):
    from autolabel.store import ClassInUse, UnknownClass

    last = len(CLASSES)
    i = add_image("a.jpg", boxes=[box(CAR)])
    rev = store.get_image(i)["rev"]
    with pytest.raises(UnknownClass) as err:
        store.set_boxes_rev(i, [box(CAR), box(last), box(last + 3)], check_classes=True)
    assert err.value.missing == [last, last + 3]
    assert keys(store.get_boxes(i)) == keys([box(CAR)]) and store.get_image(i)["rev"] == rev
    store.set_boxes_rev(i, [box(last)])                                    # 묻지 않으면 전처럼 쓴다(도구·옛 길)
    store.set_boxes(i, [box(CAR)])
    with store.connect() as con:
        bid = int(con.execute("SELECT id FROM boxes WHERE image_id=?", (i,)).fetchone()[0])
    with pytest.raises(UnknownClass):
        store.set_class_bulk({i: [bid]}, last, batch="x")
    assert [b.cls for b in store.get_boxes(i)] == [CAR]
    store.set_classes([*CLASSES, "oops"])
    store.set_boxes(i, [box(last)])
    with pytest.raises(ClassInUse) as err:
        store.set_classes(CLASSES, drop_extra=True, refuse_used=True)
    assert (err.value.index, err.value.n) == (last, 1) and store.get_classes() == [*CLASSES, "oops"]
    store.set_classes(CLASSES, drop_extra=True)                            # 묻지 않으면 전처럼 줄인다(도구의 길)
    assert store.get_classes() == CLASSES


def test_prediction_write_checks_classes_too(store, add_image):
    """자동 라벨링의 쓰기(`apply_prediction`)도 쓰는 트랜잭션 안에서 번호를 본다 — 시작한 뒤 다른 프로세스(CLI·도구)가 맨 끝 클래스를
    지웠으면 그 장은 쓰지 않고 '바뀐 장' 으로 넘긴다(2026-12-04 다시 리뷰: 서버 안에서는 jobs.idle 이 막지만 다른 프로세스와는 겹친다)."""
    last = len(CLASSES)
    store.set_classes([*CLASSES, "oops"])
    i = add_image("p.jpg", status="unlabeled")
    seen = (store.get_image(i)["status"], int(store.get_image(i)["rev"]))
    store.remove_last_class(last, "oops")                                  # 작업이 시작할 때 읽은 목록에는 있었다
    assert store.apply_prediction(i, [box(CAR), box(last)], expect=seen, uncertainty=0.5, model_version="m") is False
    assert store.get_boxes(i) == [] and store.get_image(i)["status"] == "unlabeled"
    assert store.apply_prediction(i, [box(CAR)], expect=seen, uncertainty=0.5, model_version="m") is True
    assert [b.cls for b in store.get_boxes(i)] == [CAR] and store.get_image(i)["status"] == "pending"


def test_classes_txt_failure_is_a_warning_not_a_failed_request(client, cfg, store, monkeypatch):
    """지운 뒤 classes.txt 를 못 쓰면(Windows 에서 다른 프로그램이 파일을 쥐었다) 전에는 500 — 화면은 실패로 보이는데 DB 에서는
    지워져 있었다. 이제 200 과 warning 이고 임시 파일은 남지 않는다. 더하기·목록 바꾸기도 같다."""
    last = len(CLASSES)
    store.set_classes([*CLASSES, "oops"])
    real = os.replace
    tmp = cfg.classes_txt.with_name(cfg.classes_txt.name + ".tmp")

    def held(src, dst):
        if Path(dst) == cfg.classes_txt:
            raise PermissionError(13, "다른 프로그램이 쓰는 중", str(dst))
        return real(src, dst)

    monkeypatch.setattr(os, "replace", held)
    r = client.post("/api/classes/remove", json={"index": last, "name": "oops"})
    assert r.status_code == 200 and r.json()["classes"] == CLASSES
    assert cfg.classes_txt.name in r.json()["warning"]
    assert store.get_classes() == CLASSES and not tmp.exists()
    r = client.post("/api/classes", json={"name": "vest"})
    assert r.status_code == 200 and r.json()["index"] == last and "warning" in r.json()
    r = client.put("/api/classes", json={"names": CLASSES})
    assert r.status_code == 200 and "warning" in r.json() and store.get_classes() == CLASSES
    assert not tmp.exists()
    monkeypatch.setattr(os, "replace", real)
    r = client.post("/api/classes", json={"name": "vest"})
    assert r.status_code == 200 and "warning" not in r.json()
    assert cfg.classes_txt.read_text(encoding="utf-8").splitlines() == [*CLASSES, "vest"]


# ----------------------------------------------------------------- 가림 캐시 (2026-12-04 코드 리뷰)


def test_an_unreadable_mask_row_does_not_break_the_state(client, store, add_image, capsys):
    """영역 한 줄의 다각형 JSON 이 깨졌다 — 전에는 /api/state 가 통째로 500 이라 검수 화면이 뜨지 않았다. 이제 그 줄만 빼고 세고
    장마다 한 번 알린다. 다른 장의 가려진 박스는 그대로 빠진다."""
    a = hidden_car_image(add_image, store)
    b = hidden_car_image(add_image, store, "b.jpg")
    # 뒤의 둘은 다시 리뷰(같은 날)에서 — 아주 깊이 겹친 배열(RecursionError)·float 로 못 바꾸는 큰 정수(OverflowError)는 빠져 있었다
    deep, huge = "[" * 100000 + "]" * 100000, "[[1" + "0" * 400 + ", 0.1], [0.2, 0.3], [0.4, 0.5]]"
    with store.connect() as con:
        for bad in ("{not json", "[]", '{"a": 1}', "[[0.1]]", deep, huge):
            con.execute("INSERT INTO masks(image_id, x1, y1, x2, y2, poly) VALUES (?, 0, 0, 1, 1, ?)", (b, bad))
        # 세 번째 리뷰 — UTF-8 이 아닌 TEXT(앱 밖에서 쓴 것): 커서가 줄을 꺼내다 OperationalError 를 내 _readable_mask 까지 오지도 못했다
        con.execute("INSERT INTO masks(image_id, x1, y1, x2, y2, poly) VALUES (?, 0, 0, 1, 1, CAST(x'5b5b30ff' AS TEXT))", (b,))
        con.execute("INSERT INTO masks(image_id, x1, y1, x2, y2, poly) VALUES (?, CAST(x'ff' AS TEXT), 0, 1, 1, NULL)", (b,))
    r = client.get("/api/state")
    assert r.status_code == 200
    assert r.json()["class_boxes"][CAR] == {"total": 0, "masked": 2}       # b 의 car 는 남은 (온전한) 영역이 덮는다
    assert client.get("/api/state").status_code == 200
    out = capsys.readouterr().out
    assert out.count(f"이미지 {b} 의 가릴 영역") == 1 and f"이미지 {a} " not in out
    with store.connect() as con:
        con.execute("DELETE FROM masks WHERE image_id=? AND poly IS NULL", (b,))   # 온전한 영역을 지웠다 — 깨진 줄만 남았다
    assert client.get("/api/state").json()["class_boxes"][CAR] == {"total": 1, "approved": 1, "masked": 1}


def test_hidden_counts_measure_outside_the_lock(store, add_image, monkeypatch):
    """다시 재는 동안(SQL·판정) 캐시 잠금을 쥐지 않는다 — 전에는 그동안 다른 /api/state 가 모두 줄을 섰다. SQL 은 연결의
    trace 로, 영역 읽기(`_readable_mask`)·박스 판정(`_masked_out`)은 감싸서 그때마다 잠금을 본다(다시 리뷰: 전에는 박스 판정만
    봐서, 영역 SELECT·영역 읽기를 잠금 안에 넣어도 통과했다)."""
    import contextlib

    import autolabel.store as store_mod

    hidden_car_image(add_image, store)
    seen = []                                               # (무엇, 그때 잠금을 쥐었나)
    real_out, real_read, real_connect = store_mod._masked_out, store_mod.Store._readable_mask, store_mod.Store.connect

    @contextlib.contextmanager
    def traced(self):
        with real_connect(self) as con:
            con.set_trace_callback(lambda sql: seen.append((sql, self._hidden_lock.locked())))
            yield con

    monkeypatch.setattr(store_mod.Store, "connect", traced)
    monkeypatch.setattr(store_mod.Store, "_readable_mask",
                        lambda self, *a: seen.append(("read", self._hidden_lock.locked())) or real_read(self, *a))
    monkeypatch.setattr(store_mod, "_masked_out",
                        lambda row, rects, **kw: seen.append(("judge", store._hidden_lock.locked())) or real_out(row, rects, **kw))
    assert store.class_box_counts()[CAR] == {"total": 0, "masked": 1}
    what = [w for w, _ in seen]
    assert "read" in what and "judge" in what               # 다시 쟀다 — 탐지가 그 길을 지났다
    assert any("FROM masks WHERE image_id IN" in w for w in what) and any("FROM boxes WHERE image_id IN" in w for w in what)
    assert [w for w, locked in seen if locked] == []


def test_blob_mask_rows_count_like_the_label_files(client, store, add_image, capsys):
    """앱 밖에서 BLOB 으로 쓴 영역 줄 — 학습 세트·분할(`approved_class_counts`)은 bytes 그대로 json.loads 로 읽어(BOM·UTF-16·UTF-32 를
    알아본다) 그 박스를 라벨에서 빼는데, 클래스 칸은 bytes 를 전부 UTF-8 로 풀다 못 읽는다고 그 영역을 빼 수가 어긋났다(2026-12-04
    B1 검증 V5). 다각형 줄의 x1 이 UTF-8 이 아닌 BLOB 이어도 다각형만 쓰니 읽힌다. 이제 TEXT 칸만 풀고 경고도 없다."""
    import json

    poly = json.dumps([[0, 0], [0.5, 0], [0.5, 1], [0, 1]])                 # 왼쪽 반 — car(x .15–.35)를 다 덮는다
    rows = [(0, poly.encode("utf-8-sig")), (0, poly.encode("utf-16")), (0, poly.encode("utf-32")), (b"\xff\xfe", poly)]
    ids = []
    for k, (x1, p) in enumerate(rows):
        i = add_image(f"p{k}.jpg", status="approved", boxes=[box(CAR, cx=0.25, w=0.2)])
        with store.connect() as con:                                       # bytes 는 BLOB 으로 들어간다
            con.execute("INSERT INTO masks(image_id, x1, y1, x2, y2, poly) VALUES (?, ?, 0, 0.5, 1, ?)", (i, x1, p))
            assert con.execute("SELECT typeof(poly), typeof(x1) FROM masks WHERE image_id=?", (i,)).fetchone()[:] == (
                ("blob", "real") if k < 3 else ("text", "blob"))
        ids.append(i)
    labels = {r["id"]: r["counts"] for r in store.approved_class_counts()}
    assert all(labels[i] == {} for i in ids)                                # 라벨 파일에는 car 가 없다
    assert store.class_box_counts()[CAR] == {"total": 0, "masked": 4}       # 클래스 칸도 같다
    assert client.get("/api/state").json()["class_boxes"][CAR] == {"total": 0, "masked": 4}
    assert "가릴 영역" not in capsys.readouterr().out


def test_box_rows_that_are_not_numbers_do_not_break_the_state(client, store, add_image, capsys):
    """영역이 있는 장의 박스 줄 좌표가 수가 아니다(앱 밖에서 씀 — UTF-8 이 아닌 TEXT·'abc') — 전에는 글자로 꺼내다 커서가, 수가 아니면
    덮는 몫 셈이 /api/state 를 늘 500 으로 만들었다(검수 화면이 안 뜬다, 2026-12-04 B1 검증 V5 — 영역 줄만 고쳤었다). 이제 그 박스만
    '안 가려짐' 으로 세고 장마다 한 번 알린다. 다른 박스의 판정은 그대로다."""
    i = hidden_car_image(add_image, store)
    with store.connect() as con:
        con.execute("INSERT INTO boxes(image_id, cls, cx, cy, w, h, origin) VALUES (?, ?, CAST(x'ff' AS TEXT), 0.5, 0.2, 0.2,"
                    " 'human')", (i, CAR))
        con.execute("INSERT INTO boxes(image_id, cls, cx, cy, w, h, origin) VALUES (?, ?, 'abc', 0.5, 0.2, 0.2, 'human')", (i, CAR))
    r = client.get("/api/state")
    assert r.status_code == 200, r.text
    assert r.json()["class_boxes"][CAR] == {"total": 2, "approved": 2, "masked": 1}   # 온전한 car 는 가려짐, 둘은 안 가려짐
    assert client.get("/api/state").status_code == 200
    assert capsys.readouterr().out.count(f"이미지 {i} 의 박스") == 1


def test_an_updated_at_that_is_not_utf8_does_not_break_the_state(client, store, add_image):
    """영역이 있는 장의 updated_at 이 UTF-8 이 아닌 TEXT 다(앱 밖에서 씀) — 가림 캐시가 그 값을 글자로 꺼내다 /api/state 가 늘 500
    이었다(2026-12-04 B1 검증 V5). 캐시 표시로 같은지만 보니 바이트로 꺼낸다."""
    i = hidden_car_image(add_image, store)
    with store.connect() as con:
        con.execute("UPDATE images SET updated_at = CAST(x'ff' AS TEXT) WHERE id=?", (i,))
    r = client.get("/api/state")
    assert r.status_code == 200, r.text
    assert r.json()["class_boxes"][CAR] == {"total": 0, "masked": 1}


def test_remove_lists_at_most_twenty_image_ids(client, store, add_image):
    """목록 밖 번호의 박스가 든 이미지가 많으면 앞 20장의 id 와 남은 장수를 말한다 — 글이 끝없이 길어지지 않게(2026-12-04 8c34aa0 검증
    B3). 고치고 다시 누르면 남은 것을 말한다."""
    last = len(CLASSES)
    assert client.post("/api/classes", json={"name": "oops"}).status_code == 200
    ids = [add_image(f"t{k}.jpg", status="pending", boxes=[box(last + 1)]) for k in range(23)]
    r = client.post("/api/classes/remove", json={"index": last, "name": "oops", "dry_run": True})
    assert r.status_code == 409, r.text
    detail = r.json()["detail"]
    assert f"목록에 없는 번호의 박스가 23개" in detail and f"이미지 23장의 id: {', '.join(map(str, ids[:20]))} 외 3장(" in detail
    assert store.images_with_boxes_from(last + 1) == (ids[:20], 23)
    assert store.images_with_boxes_from(last + 1, limit=50) == (ids, 23)
    assert store.images_with_boxes_from(last + 2) == ([], 0)
    for i in ids[:20]:
        store.set_boxes(i, [])
    detail = client.post("/api/classes/remove", json={"index": last, "name": "oops", "dry_run": True}).json()["detail"]
    assert f"이미지 3장의 id: {', '.join(map(str, ids[20:]))}." in detail and " 외 " not in detail, detail


def test_same_class_list_writes_nothing_even_with_a_gap_in_the_numbers(store):
    """번호에 빈 자리가 있는 DB(앱 밖 SQL·예전의 더하기·지우기 경합 — 0·1·3)에 같은 목록을 다시 쓰면, 앞 번호를 지우고 다시 넣다 3번의
    이름과 겹쳐 UNIQUE 로 실패했다 — 시작 모델 바꾸기가 늘 DB 를 쓰게 된 뒤로 클래스를 더하지 않는 바꾸기까지 500(2026-12-04 8c34aa0 검증
    A2). 같은 목록이면 아무것도 쓰지 않는다. 다른 목록은 예전처럼 쓴다(빈 자리에 이름이 겹치면 여전히 실패 — 그 DB 는 손으로 고친다)."""
    import sqlite3

    store.set_classes(["a", "b", "c"], drop_extra=True)
    con = sqlite3.connect(store.db_path)
    try:
        with con:
            con.execute("UPDATE classes SET idx = 3 WHERE idx = 2")
    finally:
        con.close()

    def rows():
        with store.connect() as c:
            return [(int(r["idx"]), str(r["name"])) for r in c.execute("SELECT idx, name FROM classes ORDER BY idx")]

    assert rows() == [(0, "a"), (1, "b"), (3, "c")]
    for kw in ({}, {"refuse_rename": True}):
        store.set_classes(["a", "b", "c"], **kw)
        assert rows() == [(0, "a"), (1, "b"), (3, "c")], kw                # 그대로 — 아무것도 쓰지 않았다
    store.set_classes(["a", "b", "c"], drop_extra=True)                    # 목록 바꾸기(줄이기)는 예전처럼 통째로 쓴다
    assert rows() == [(0, "a"), (1, "b"), (2, "c")]


# ----------------------------------------------------------------- 클래스 더하기 (2026-12-04 B1 검증)


def test_add_class_reads_and_inserts_in_one_write(store, monkeypatch):
    """클래스 더하기가 맨 끝 번호를 읽은 뒤 넣기 전에 다른 프로세스가 맨 끝 클래스를 지우면 번호에 구멍이 났다(읽기는 자동 커밋이라
    잠금이 없었다 — 그 뒤 시작 모델 바꾸기가 늘 '그사이 바뀌었습니다' 로 막혔다, B1 검증 V1). 이제 읽기·넣기가 한 쓰기 트랜잭션이라
    그 사이의 지우기는 잠금에 막힌다. 맨 끝 번호를 읽은 바로 뒤(넣기 전)에 다른 연결이 지우기를 해 보는 대역으로 그 틈을 만든다 —
    넣기 직전에 해 보면 BEGIN IMMEDIATE 를 읽기 뒤로 옮겨도(읽기는 다시 잠금 밖) 통과했다(2026-12-04 8c34aa0 검증 D1)."""
    import contextlib
    import sqlite3

    import autolabel.store as store_mod

    store.set_classes([*CLASSES, "oops"])
    tried = []
    real_connect = store_mod.Store.connect

    class Fetched:                                  # 이미 읽은 한 줄을 돌려주는 커서
        def __init__(self, row):
            self._row = row

        def fetchone(self):
            return self._row

    class Spy:
        def __init__(self, con):
            self._con = con

        def __getattr__(self, k):
            return getattr(self._con, k)

        def execute(self, sql, *a):
            cur = self._con.execute(sql, *a)
            if "MAX(idx)+1" not in sql or tried:
                return cur
            row = cur.fetchone()                                            # 맨 끝 번호를 읽었다 — 넣기 전
            other = sqlite3.connect(store.db_path, timeout=0.2)            # 다른 프로세스 — 맨 끝(oops) 지우기
            try:
                other.execute("BEGIN IMMEDIATE")
                other.execute("DELETE FROM classes WHERE idx = (SELECT MAX(idx) FROM classes)")
                other.commit()
                tried.append("removed")
            except sqlite3.OperationalError as exc:
                tried.append(str(exc))
            finally:
                other.close()
            return Fetched(row)

    @contextlib.contextmanager
    def spying(self):
        with real_connect(self) as con:
            yield Spy(con)

    monkeypatch.setattr(store_mod.Store, "connect", spying)
    got = store.add_class("vest")
    monkeypatch.setattr(store_mod.Store, "connect", real_connect)
    assert tried == ["database is locked"]                                  # 그 사이의 지우기는 막혔다
    with store.connect() as con:
        idx = [int(r[0]) for r in con.execute("SELECT idx FROM classes ORDER BY idx")]
    assert idx == list(range(len(idx)))                                    # 번호에 구멍이 없다
    assert got == len(CLASSES) + 1 and store.get_classes() == [*CLASSES, "oops", "vest"]
