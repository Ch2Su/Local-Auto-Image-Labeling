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
    real = Store.boxes_from_class_detail                                    # 서버가 먼저 보는 셈(3988424 독립 검증 store-1 부터)
    fired = []

    def stale(self, index):
        out = real(self, index)
        if not fired:
            fired.append(True)
            store.set_boxes(i, [box(last)])                                # 확인 바로 뒤에 다른 탭이 저장했다
        return out

    monkeypatch.setattr(Store, "boxes_from_class_detail", stale)
    r = client.put("/api/classes", json={"names": CLASSES})
    detail = r.json()["detail"]
    assert fired and r.status_code == 400 and "박스가 1개" in detail and f"id: {i}." in detail, r.text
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
    A2). 같은 목록이면 아무것도 쓰지 않는다. 다른 목록은 줄을 바꿀 때 `ClassNumbering` 이다 — 빈 자리에 이름을 넣으면 그 뒤 클래스의
    번호가 옮겨 가고, 통째로 다시 매기면(drop_extra) 박스는 옛 번호 그대로라 다른 클래스가 된다(2026-12-05 264755c 독립 검증 S2 — 전에는
    둘 다 썼다). 바꿀 줄이 없으면(앞부분이 그대로) 쓰지 않고 돌아간다."""
    import sqlite3

    from autolabel.store import ClassNumbering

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
    store.set_classes(["a", "b"])                                          # 앞부분 그대로 — 바꿀 줄이 없다
    assert rows() == [(0, "a"), (1, "b"), (3, "c")]
    for names, kw in ((["a", "b", "c"], {"drop_extra": True}), (["a", "b", "x"], {}), (["a", "b", "c", "d"], {}),
                      (["a", "b"], {"refuse_rename": True})):
        with pytest.raises(ClassNumbering):
            store.set_classes(names, **kw)
        assert rows() == [(0, "a"), (1, "b"), (3, "c")], (names, kw)       # 다시 매기지도, 빈 자리에 넣지도 않았다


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


def test_add_class_refuses_a_name_that_differs_only_in_case(client, store, monkeypatch):
    """add_class 도 이미 있는 이름과 대소문자·앞뒤 빈칸만 다르면 아무것도 더하지 않고 ClassNameClash — 그렇게만 다른 두 이름이 함께 들면
    모델 예측·시드가 그 이름의 박스를 뒤의 번호로 보낸다(set_classes 의 `_name_clash` 와 같은 견주기). 2026-12-05 0937f1a 독립 재검증 cc-2 를
    고친 뒤: 전에는 글자 그대로 찾아, 서버의 확인(class_name_block)을 거치지 않는 tools/import_proposals.py 가 화면에서 더한 'Cone' 옆에
    'cone' 을 더할 수 있었다. 서버는 그 확인 뒤 다른 프로세스가 그런 이름을 더했으면 500 이 아니라 409 다."""
    from autolabel.store import ClassNameClash, Store

    n = len(store.get_classes())
    assert store.add_class(f" {CLASSES[CAR]} ") == CAR                     # 같은 글자면 그 클래스(앞뒤 빈칸은 뗀다)
    for name in (CLASSES[CAR].upper(), f" {CLASSES[CAR].title()}"):
        with pytest.raises(ClassNameClash) as err:
            store.add_class(name)
        assert f"이 DB 에는 번호 {CAR} 의 '{CLASSES[CAR]}' 로 있습니다" in err.value.problem, err.value.problem
    assert len(store.get_classes()) == n
    real = Store.add_class

    def raced(self, name, **kw):                                            # 서버가 확인한 뒤 다른 프로세스가 'Vest' 를 더했다
        real(self, "Vest")
        return real(self, name, **kw)

    monkeypatch.setattr(Store, "add_class", raced)
    r = client.post("/api/classes", json={"name": "vest"})
    assert r.status_code == 409 and f"번호 {n} 의 'Vest'" in r.json()["detail"], r.text
    assert store.get_classes() == [*CLASSES, "Vest"]


# ----------------------------------------------------------------- 독립 검증의 옛 결함 (2026-12-04 — V1[2]·V5[3]·V6[2]·V6[3])


def outside_sql(db, sql, params=()):
    """앱 밖의 손(sqlite3 셸 — 외래 키 꺼짐, recursive_triggers 꺼짐: INSERT OR REPLACE 가 지우는 줄의 DELETE 트리거를 부르지 않는다)."""
    import sqlite3

    con = sqlite3.connect(db)
    try:
        with con:
            con.execute(sql, params)
    finally:
        con.close()


def test_remove_reads_the_config_file_on_disk_again(client, cfg, store):
    """같은 프로젝트를 띄운 다른 서버의 시작 모델 바꾸기가 DB 에만 있던 클래스를 설정 파일에 적었으면 이 서버도 그 클래스를 지우지
    않는다 — 이 서버는 켤 때 읽은 `cfg.raw` 만 봐서 지웠고, 설정에는 있고 DB 에는 없는 클래스가 남았다(2026-12-04 독립 검증 V1[2]).
    설정 파일을 못 읽으면(깨진 YAML·'이름: 값' 꼴이 아님·UTF-8 아님) 지우지 않는다. 파일이 없거나 비었거나 켤 때와 같으면 전과 같다."""
    import yaml

    last = len(CLASSES)
    url = "/api/classes/remove"
    body = {"index": last, "name": "oops"}
    store.set_classes([*CLASSES, "oops"])
    assert not cfg.path.exists()
    assert client.post(url, json={**body, "dry_run": True}).status_code == 200      # 파일 없음 — 켤 때 읽은 설정만 본다

    def write(raw):
        cfg.path.write_text(yaml.safe_dump(raw, allow_unicode=True), encoding="utf-8")

    write({**cfg.raw, "classes": [*CLASSES, "oops"]})                       # 다른 서버가 설정의 classes 에 적었다
    for dry in (True, False):
        r = client.post(url, json={**body, "dry_run": dry})
        assert r.status_code == 409, r.text
        detail = r.json()["detail"]
        assert "classes 에 적힌 클래스" in detail and "이 서버를 켠 뒤 설정 파일이 바뀌었습니다" in detail, detail
    write({**cfg.raw, "class_map": {"Traffic Light": "oops"}})              # class_map 이 받아 오게 적었다
    r = client.post(url, json=body)
    assert r.status_code == 409 and "class_map" in r.json()["detail"], r.text
    for bad, why in (("classes: [car\n", "YAML 로 읽히지 않아"), ("- car\n- oops\n", "'이름: 값' 꼴이 아니라")):
        cfg.path.write_text(bad, encoding="utf-8")
        r = client.post(url, json=body)
        assert r.status_code == 409 and why in r.json()["detail"], r.text
    cfg.path.write_bytes(b"classes: [\xff]\n")
    r = client.post(url, json=body)
    assert r.status_code == 409 and "읽지 못해" in r.json()["detail"], r.text
    assert store.get_classes() == [*CLASSES, "oops"]
    cfg.path.write_text("", encoding="utf-8")                               # 빈 파일 — 적힌 것이 없다(Config.load 처럼 {})
    assert client.post(url, json={**body, "dry_run": True}).status_code == 200
    write(cfg.raw)                                                          # 켤 때와 같다 — 지운다
    assert client.post(url, json=body).status_code == 200
    assert store.get_classes() == CLASSES


def test_a_gap_in_the_class_numbers_is_named_before_adding_or_removing(client, cfg, store):
    """classes 표의 번호(idx)에 빈 자리가 있으면 — 앱은 목록의 자리를 번호로 쓰는데 지우기·뒤에 붙이기의 확인은 idx 를 본다 — 지우기
    미리 보기는 통과하고 묻고 난 뒤의 진짜 지우기만 '목록이 바뀌었습니다'(새로 고쳐도 같다)였고, 더하기는 빈 자리 뒤에 붙여 더
    어긋났다(2026-12-04 독립 검증 V6[2]). 이제 미리 보기·지우기·더하기가 모두 그 까닭(빈 번호·고치는 길)으로 409 이고 아무것도 안
    바꾼다. 빈 번호에 이름을 넣어 고치면 다시 된다."""
    from autolabel.store import ClassNumbering

    last = len(CLASSES)
    store.set_classes([*CLASSES, "oops", "vest"])
    outside_sql(cfg.db, "DELETE FROM classes WHERE idx = ?", (last,))      # 'oops' 줄을 앱 밖에서 지웠다
    assert store.get_classes() == [*CLASSES, "vest"]                       # vest 는 목록의 자리 10, idx 11
    url = "/api/classes/remove"
    for dry in (True, False):
        r = client.post(url, json={"index": last, "name": "vest", "dry_run": dry})
        assert r.status_code == 409, r.text
        detail = r.json()["detail"]
        assert f"빈 번호 {last}" in detail and f"VALUES ({last}, '이름')" in detail, detail
        assert f"'vest': idx {last + 1}, 목록의 자리 {last}" in detail and "backups/" in detail, detail
        assert "폴더 스캔이 설정·classes.txt 의 목록을 쓰는 것" in detail, detail      # classes.txt 의 목록도 막는다(_write_listed)
    r = client.post("/api/classes", json={"name": "helmet"})
    assert r.status_code == 409 and f"빈 번호 {last}" in r.json()["detail"], r.text
    with pytest.raises(ClassNumbering):
        store.remove_last_class(last, "vest", dry_run=True)
    with pytest.raises(ClassNumbering):
        store.set_classes([*CLASSES, "vest", "helmet"], refuse_rename=True)
    with store.connect() as con:
        rows = [(int(r[0]), r[1]) for r in con.execute("SELECT idx, name FROM classes WHERE idx >= ?", (last,))]
    assert rows == [(last + 1, "vest")]                                     # 아무것도 안 바꿨다
    outside_sql(cfg.db, "INSERT INTO classes(idx, name) VALUES (?, 'oops')", (last,))     # 고친다
    assert store.class_numbering_problem() is None
    assert client.post(url, json={"index": last + 1, "name": "vest"}).status_code == 200
    assert client.post("/api/classes", json={"name": "helmet"}).json()["classes"] == [*CLASSES, "oops", "helmet"]


def test_a_gap_is_named_before_the_boxes_past_the_list(client, cfg, store, add_image):
    """빈 자리 때문에 목록 밖으로 밀린 번호의 박스(빈 자리가 생기기 전에 저장한 것)가 있어도 서버는 빈 번호를 먼저 말한다 — 서버의
    번호 확인이 없으면 store 의 확인까지 가지 않고 '목록에 없는 번호의 박스가 있습니다' 로 엉뚱한 것을 고치게 했다(2026-12-04 독립
    검증 V6[2])."""
    last = len(CLASSES)
    store.set_classes([*CLASSES, "oops", "vest"])
    add_image("v.jpg", boxes=[box(last + 1)])                              # vest 박스 — 'oops' 줄이 지워지기 전에 저장했다
    outside_sql(cfg.db, "DELETE FROM classes WHERE idx = ?", (last,))
    for dry in (True, False):
        r = client.post("/api/classes/remove", json={"index": last, "name": "vest", "dry_run": dry})
        assert r.status_code == 409 and f"빈 번호 {last}" in r.json()["detail"], r.text
    assert store.get_classes() == [*CLASSES, "vest"]


def test_a_gap_made_during_the_removal_is_named_too(client, cfg, store, monkeypatch):
    """서버가 번호를 본 바로 뒤에 앱 밖에서 빈 자리가 생기면 store 의 확인(같은 쓰기 트랜잭션)이 잡고 서버는 그 까닭으로 409 를 낸다 —
    500 이 아니다(2026-12-04 독립 검증 V6[2]). 미리 보기·진짜 지우기 둘 다."""
    from autolabel.store import Store

    last = len(CLASSES)
    store.set_classes([*CLASSES, "oops"])
    real = Store.boxes_from_class_detail
    fired = []

    def then_a_gap(self, index):
        out = real(self, index)
        if not fired:
            fired.append(True)
            outside_sql(cfg.db, "DELETE FROM classes WHERE idx = 0")       # 서버가 번호를 본 뒤 — 앱 밖에서 0번 줄을 지웠다
        return out

    monkeypatch.setattr(Store, "boxes_from_class_detail", then_a_gap)
    for dry in (True, False):
        fired.clear()
        r = client.post("/api/classes/remove", json={"index": last, "name": "oops", "dry_run": dry})
        assert fired and r.status_code == 409 and "빈 번호 0" in r.json()["detail"], r.text
        outside_sql(cfg.db, "INSERT INTO classes(idx, name) VALUES (0, ?)", (CLASSES[0],))     # 되돌린다
    assert store.get_classes() == [*CLASSES, "oops"]


def test_numbering_problem_names_gaps_and_numbers_below_zero():
    from autolabel.store import _numbering_problem

    assert _numbering_problem([]) is None and _numbering_problem([(0, "a"), (1, "b")]) is None
    gap = _numbering_problem([(0, "a"), (2, "c"), (5, "f")])
    assert "빈 번호 1, 3, 4" in gap and "('c': idx 2, 목록의 자리 1)" in gap and "VALUES (1, '이름')" in gap, gap
    assert "빈 번호 1, 2, 3, 4, 5 외 3개" in _numbering_problem([(0, "a"), (9, "j")])
    low = _numbering_problem([(-1, "x"), (0, "a")])
    assert "0 보다 작은 번호 -1('x')" in low and "idx 를 0 부터 이어지게" in low and "빈 번호" not in low, low


def test_remove_last_class_dry_run_checks_without_deleting(store, add_image):
    """미리 보기(dry_run)는 진짜 지우기와 같은 트랜잭션의 확인을 거치고 지우지 않는다(2026-12-04 독립 검증 V6[2])."""
    from autolabel.store import ClassChanged, ClassInUse

    last = len(CLASSES)
    store.set_classes([*CLASSES, "oops"])
    store.remove_last_class(last, "oops", dry_run=True)
    assert store.get_classes() == [*CLASSES, "oops"]
    with pytest.raises(ClassChanged):
        store.remove_last_class(last, "other", dry_run=True)
    i = add_image("t.jpg", status="trashed", boxes=[box(last)])
    with pytest.raises(ClassInUse):
        store.remove_last_class(last, "oops", dry_run=True)
    store.set_boxes(i, [])
    store.remove_last_class(last, "oops")
    assert store.get_classes() == CLASSES


def test_remove_preview_goes_through_the_real_check(client, store, add_image, monkeypatch):
    """서버의 미리 보기도 store 의 지우기 확인(dry_run)을 거친다 — 서버가 박스를 센 바로 뒤에 다른 프로세스가 그 클래스의 박스를
    저장했으면 미리 보기부터 409 다. 전에는 미리 보기가 서버의 셈만 보고 200 이라, 서버의 셈과 store 의 확인이 갈릴 때(V6[2] 의 번호
    빈 자리처럼) 묻고 난 뒤의 지우기만 막혔다(2026-12-04 독립 검증 V6[2])."""
    from autolabel.store import Store

    last = len(CLASSES)
    store.set_classes([*CLASSES, "oops"])
    i = add_image("t.jpg", status="pending")
    real = Store.boxes_from_class_detail
    fired = []

    def then_a_box(self, index):
        out = real(self, index)
        if not fired:
            fired.append(True)
            store.set_boxes(i, [box(last)])                                 # 다른 Store(다른 프로세스와 같다)
        return out

    monkeypatch.setattr(Store, "boxes_from_class_detail", then_a_box)
    r = client.post("/api/classes/remove", json={"index": last, "name": "oops", "dry_run": True})
    assert fired and r.status_code == 409 and "그새" in r.json()["detail"], r.text
    assert store.get_classes() == [*CLASSES, "oops"]


def test_hidden_cache_follows_a_replace_that_moves_a_box_to_another_image(cfg, store, add_image):
    """앱 밖의 INSERT OR REPLACE 로 가려진 박스 줄을 다른 이미지로 옮기면 옛 이미지의 줄은 DELETE 트리거 없이 지워져 그 장의 편집
    버전이 그대로다 — 캐시가 낡아, 그 클래스·상태의 박스가 더는 없으면 /api/state 가 KeyError 로 늘 500 이었다(2026-12-04 독립 검증
    V5[3]). 캐시 표시가 박스·영역 줄 수도 본다 — 새로 연 Store 와 같은 수를 낸다."""
    from autolabel.store import Store

    a = hidden_car_image(add_image, store)                                  # 승인 — car 가 가려졌다
    b = add_image("b.jpg", status="pending", boxes=[box(PERSON)])
    assert store.class_box_counts()[CAR] == {"total": 0, "masked": 1}      # 캐시가 a 를 기억한다
    with store.connect() as con:
        row = con.execute("SELECT id FROM boxes WHERE image_id = ? AND cls = ?", (a, CAR)).fetchone()[0]
    outside_sql(cfg.db, "INSERT OR REPLACE INTO boxes(id, image_id, cls, cx, cy, w, h, conf, origin)"
                        " VALUES (?, ?, ?, 0.5, 0.5, 0.2, 0.2, NULL, 'human')", (row, b, BICYCLE))
    got = store.class_box_counts()
    assert got == Store(cfg.db).class_box_counts()
    assert CAR not in got and got[BICYCLE] == {"total": 2, "approved": 1, "pending": 1}


def test_hidden_cache_follows_a_replace_whose_stale_count_still_fits(cfg, store, add_image):
    """가려진 car 둘 가운데 하나를 앱 밖의 INSERT OR REPLACE 로 영역이 없는 다른 승인 이미지로 옮기면 낡은 캐시의 '가려진 car 2' 가
    승인 car 2 안에 그대로 들어, 다시 재기(`_hidden_fits`)에 걸리지 않는다 — 캐시 표시의 박스 줄 수가 잡는다(2026-12-04 독립 검증
    V5[3]). 없으면 car 가 전부 가려졌다고 셌다."""
    from autolabel.store import Store

    a = add_image("a.jpg", boxes=[box(CAR, cx=0.15, w=0.1), box(CAR, cx=0.35, w=0.1)])
    store.set_masks(a, [LEFT])                                              # 둘 다 덮는다
    b = add_image("b.jpg", boxes=[box(PERSON, cx=0.75, w=0.2)])             # 영역이 없는 승인 이미지
    assert store.class_box_counts()[CAR] == {"total": 0, "masked": 2}      # 캐시가 a 를 기억한다
    with store.connect() as con:
        row = con.execute("SELECT id FROM boxes WHERE image_id = ? AND cls = ? ORDER BY id LIMIT 1", (a, CAR)).fetchone()[0]
    outside_sql(cfg.db, "INSERT OR REPLACE INTO boxes(id, image_id, cls, cx, cy, w, h, conf, origin)"
                        " VALUES (?, ?, ?, 0.25, 0.5, 0.2, 0.2, NULL, 'human')", (row, b, CAR))
    got = store.class_box_counts()
    assert got == Store(cfg.db).class_box_counts()
    assert got[CAR] == {"total": 1, "approved": 1, "masked": 1}            # a 에 가려진 car 하나, b 에 보이는 car 하나


def test_hidden_cache_follows_a_replace_that_moves_a_mask(cfg, store, add_image):
    """가릴 영역 줄을 앱 밖의 INSERT OR REPLACE 로 다른 이미지로 옮기면(옛 이미지에 영역이 하나 더 남아) 옛 이미지의 car 가 다시
    보이는데 캐시는 가려졌다고 기억해, 클래스 칸의 수가 서버를 다시 켤 때까지 틀렸다(2026-12-04 독립 검증 V5[3])."""
    from autolabel.store import Store

    a = hidden_car_image(add_image, store)
    store.set_masks(a, [LEFT, (0.9, 0.9, 1.0, 1.0)])                       # 아무 박스도 안 덮는 영역 하나가 더 있다
    add_image("b.jpg", boxes=[box(CAR, cx=0.25, w=0.2)])                  # 같은 자리의 car — 아직 영역이 없다
    assert store.class_box_counts()[CAR] == {"total": 1, "approved": 1, "masked": 1}
    with store.connect() as con:
        row = con.execute("SELECT id FROM masks WHERE image_id = ? AND x2 = 0.5", (a,)).fetchone()[0]
        b = con.execute("SELECT id FROM images WHERE name = 'b.jpg'").fetchone()[0]
    outside_sql(cfg.db, "INSERT OR REPLACE INTO masks(id, image_id, x1, y1, x2, y2, poly) VALUES (?, ?, 0, 0, 0.5, 1, NULL)",
                (row, b))
    got = store.class_box_counts()
    assert got == Store(cfg.db).class_box_counts()
    assert got[CAR] == {"total": 1, "approved": 1, "masked": 1}            # 이제 b 의 car 가 가려지고 a 의 car 가 보인다


def test_a_rev_that_is_not_a_number_does_not_break_the_counts(cfg, store, add_image):
    """앱 밖에서 편집 버전(rev)에 수가 아닌 값을 넣어도 클래스 칸의 수가 멈추지 않는다 — 전에는 캐시 표시를 만드는 int() 가 /api/state
    를 늘 500 으로 만들었다(2026-12-04 독립 검증 V5[3] — 표시는 같은지만 본다)."""
    from autolabel.store import Store

    a = hidden_car_image(add_image, store)
    outside_sql(cfg.db, "UPDATE images SET rev = 'x' WHERE id = ?", (a,))
    assert store.class_box_counts() == Store(cfg.db).class_box_counts()
    assert store.class_box_counts()[CAR] == {"total": 0, "masked": 1}


def test_a_cache_entry_that_does_not_fit_is_measured_again(store, add_image):
    """캐시의 가려진 수가 같은 읽기의 박스 수에 안 들면(표시까지 비켜 간 바꾸기) 캐시를 비우고 같은 읽기 시점으로 다시 잰다 — 전에는
    out[cls] 의 KeyError 로 500, 들더라도 틀린 수였다(2026-12-04 독립 검증 V5[3])."""
    a = hidden_car_image(add_image, store)
    want = store.class_box_counts()
    mark, _per = store._hidden_cache[a]
    store._hidden_cache[a] = (mark, {CAR: 5, 99: 1})                       # 표시는 그대로인데 값이 틀렸다
    assert store.class_box_counts() == want
    assert store._hidden_cache[a][1] == {CAR: 1}


def test_counts_never_go_negative_when_the_hidden_counts_still_do_not_fit(store, add_image, monkeypatch):
    """다시 재도 안 들면(그럴 일은 없어야 한다) 든 만큼만 뺀다 — 500 도, 음수도 없다(2026-12-04 독립 검증 V5[3])."""
    from autolabel.store import Store

    hidden_car_image(add_image, store)
    monkeypatch.setattr(Store, "_hidden_counts",
                        lambda self, con: {(CAR, "approved"): 3, (99, "pending"): 1, (PERSON, "trashed"): 1})
    got = store.class_box_counts()
    assert got[CAR] == {"total": 0, "masked": 1}
    assert 99 not in got and got[PERSON] == {"total": 1, "approved": 1}
    assert all(v >= 0 for counts in got.values() for v in counts.values())


def seed_item(tmp_path, name, cls):
    """시드 COCO 넣기가 `ingest_batch` 에 넘기는 꼴의 항목 하나(박스 하나)."""
    return {"path": str(tmp_path / name), "source": "seed", "width": 10, "height": 10, "status": "approved",
            "boxes": [box(cls)], "uncertainty": 0.0, "model_version": "seed-coco"}


def table_counts(store) -> tuple[int, int]:
    with store.connect() as con:
        return tuple(con.execute(f"SELECT COUNT(*) FROM {t}").fetchone()[0] for t in ("images", "boxes"))


def class_rows(store) -> list[tuple[int, str]]:
    """classes 표 그대로(번호 순) — `get_classes` 는 빈 자리 뒤를 한 칸씩 당겨 보인다."""
    with store.connect() as con:
        return [(int(r[0]), str(r[1])) for r in con.execute("SELECT idx, name FROM classes ORDER BY idx")]


def test_ingest_batch_checks_the_class_numbers_inside_the_write(store, tmp_path):
    """`ingest_batch(check_classes={번호: 이름})`(시드 COCO 넣기)는 쓰는 트랜잭션 안에서 박스의 번호가 목록에 있고 번호를 이을 때 읽은
    이름인지 보고, 아니면 한 장도 안 넣는다(2026-12-04 독립 검증 V6[3]). 번호만 보던 때는 읽은 뒤 다른 프로세스가 맨 끝 클래스를 지우고
    새 클래스를 더하면 그 시드 박스가 새 클래스로 승인돼 들어갔다(2026-12-05 264755c 독립 검증 B3·D1). 그 밖의 넣기는 전처럼 보지
    않는다(YOLO 시드는 넣은 뒤 목록을 늘린다)."""
    from autolabel.store import ClassesChanged, UnknownClass

    last = len(CLASSES)
    with pytest.raises(UnknownClass) as err:
        store.ingest_batch([seed_item(tmp_path, "a.jpg", CAR), seed_item(tmp_path, "b.jpg", last)],
                           check_classes=dict(enumerate(CLASSES)))
    assert err.value.missing == [last] and table_counts(store) == (0, 0)
    store.set_classes([*CLASSES, "oops"])
    read = dict(enumerate(store.get_classes()))                            # 넣는 쪽이 번호를 이을 때 읽은 목록
    store.remove_last_class(last, "oops")                                  # 그 뒤 다른 프로세스가 지우고
    assert store.add_class("helmet") == last                               # 같은 번호로 새 클래스를 더했다
    with pytest.raises(ClassesChanged) as err:
        store.ingest_batch([seed_item(tmp_path, "a.jpg", CAR), seed_item(tmp_path, "b.jpg", last)], check_classes=read)
    assert err.value.indexes == [last] and table_counts(store) == (0, 0)
    with pytest.raises(TypeError):
        store.ingest_batch([seed_item(tmp_path, "a.jpg", CAR)], check_classes=True)   # 이름 없이 '본다' 만으로는 안 된다
    assert table_counts(store) == (0, 0)
    assert store.ingest_batch([seed_item(tmp_path, "a.jpg", CAR)], check_classes=read) == 1 and table_counts(store) == (1, 1)
    assert store.ingest_batch([seed_item(tmp_path, "b.jpg", last)]) == 1 and table_counts(store) == (2, 2)   # 보지 않는 길


def test_ingest_batch_checks_the_classes_inside_its_write_transaction(cfg, store, tmp_path, monkeypatch):
    """시드 COCO 넣기의 클래스 확인은 쓰기 트랜잭션(BEGIN IMMEDIATE) 안에서 돈다 — 확인을 트랜잭션 앞으로 옮겨도(그 사이 다른 프로세스가
    지울 수 있다) 전체 테스트가 통과했다(2026-12-05 264755c 독립 검증 B5·D2, 돌연변이 T14). 확인하는 동안 앱 밖의 지우기(다른 연결 —
    다른 프로세스와 같다. 이 프로세스의 쓰기 잠금 `_write_lock` 은 쥐지 않는다)는 쓰기가 끝날 때까지 기다린다."""
    import threading

    import autolabel.store as st

    last = len(CLASSES)
    store.set_classes([*CLASSES, "vest"])
    read = dict(enumerate(store.get_classes()))
    real = st._class_mismatch
    seen = {}

    def spy(con, used, expect):
        seen["in_tx"] = con.in_transaction
        t = threading.Thread(target=outside_sql, args=(cfg.db, "DELETE FROM classes WHERE idx = ?", (last,)), daemon=True)
        seen["thread"] = t
        t.start()
        t.join(0.5)
        seen["waited"] = t.is_alive()                                      # 쓰기 잠금을 쥐고 있으면 지우기가 기다린다
        return real(con, used, expect)

    monkeypatch.setattr(st, "_class_mismatch", spy)
    assert store.ingest_batch([seed_item(tmp_path, "v.jpg", last)], check_classes=read) == 1
    seen["thread"].join(10)
    assert not seen["thread"].is_alive()
    assert seen["in_tx"] and seen["waited"], seen
    assert class_rows(store) == list(enumerate(CLASSES))                   # 지우기는 넣기가 끝난 뒤에 됐다


def test_capture_and_upload_ingest_hold_the_class_lock(cfg, store, add_image, monkeypatch):
    """영상 캡처·이미지 넣기의 스캔은 class_lock 을 쥔다 — 작업 큐 밖이라 jobs.idle 이 막지 못해, 스캔이 시드 COCO 의 카테고리를 읽어 둔
    목록의 번호로 잇는 사이 클래스 지우기가 끼면 그 번호의 박스가 목록 밖에 남았다(2026-12-04 독립 검증 V6[3]). 넣기가 대역 안에서 멈춰
    있는 동안 지우기는 기다리고, 넣기가 그 클래스의 박스를 넣고 끝나면 지우기는 그 박스를 보고 409 다."""
    import threading

    from fastapi.testclient import TestClient

    import autolabel.server as srv

    got = {}

    class CaptureSpy(srv.CaptureManager):
        def __init__(self, *a, **kw):
            got["capture"] = kw["ingest"]
            super().__init__(*a, **kw)

    class UploadSpy(srv.UploadManager):
        def __init__(self, *a, **kw):
            got["upload"] = kw["ingest"]
            super().__init__(*a, **kw)

    last = len(CLASSES)
    store.set_classes([*CLASSES, "oops"])
    img = add_image("a.jpg", status="pending")
    inside, go = threading.Event(), threading.Event()

    class Report:
        def summary(self):
            return "가짜 스캔"

    def slow_scan(cfg_, store_, kind, **kw):
        inside.set()
        go.wait(10)
        store.set_boxes(img, [box(last)])                                   # 스캔이 넣은 시드 박스 — 지우려는 클래스의 번호
        return Report()

    monkeypatch.setattr(srv, "CaptureManager", CaptureSpy)
    monkeypatch.setattr(srv, "UploadManager", UploadSpy)
    monkeypatch.setattr(srv, "ingest_as_batch", slow_scan)
    app = srv.create_app(cfg, label="시험", bind_host="127.0.0.1")
    with TestClient(app, base_url=ORIGIN) as client:
        for kind in ("capture", "upload"):
            store.set_boxes(img, [])
            inside.clear()
            go.clear()
            answer = {}
            scan = threading.Thread(target=got[kind], daemon=True)
            remove = threading.Thread(daemon=True, target=lambda: answer.update(
                r=client.post("/api/classes/remove", json={"index": last, "name": "oops"})))
            try:
                scan.start()
                assert inside.wait(10), kind
                remove.start()
                remove.join(0.5)
                assert remove.is_alive(), f"{kind}: 넣는 동안 지우기가 기다리지 않았다 — {answer}"
            finally:
                go.set()
            scan.join(10)
            remove.join(10)
            assert not remove.is_alive(), kind
            r = answer["r"]
            assert r.status_code == 409 and "'oops' 박스가 1개" in r.json()["detail"], (kind, r.text)
            assert store.get_classes() == [*CLASSES, "oops"], kind


# ----------------------------------------------------------------- 264755c 독립 검증 (2026-12-05)


def test_remove_keeps_the_startup_lock_when_the_file_on_disk_differs(client, cfg, store):
    """켤 때 읽은 설정(`cfg.raw`)의 classes 가 가리키는 클래스는 디스크의 설정 파일이 그 클래스를 빼고 바뀌었어도 지우지 않는다 — 이
    서버의 다음 폴더 스캔이 cfg.raw 로 되살리고 화면은 × 를 숨겼다. 디스크의 판정이 켤 때의 판정을 갈아 치워도(`if not why:` → 늘)
    전체 테스트가 통과했다(2026-12-05 264755c 독립 검증 S4)."""
    import yaml

    last = len(CLASSES)
    cfg.raw["classes"] = [*CLASSES, "oops"]                                 # 켤 때 읽은 설정 — oops 가 적혀 있다
    store.set_classes([*CLASSES, "oops"])
    cfg.path.write_text(yaml.safe_dump({**cfg.raw, "classes": list(CLASSES)}, allow_unicode=True), encoding="utf-8")
    for dry in (True, False):
        r = client.post("/api/classes/remove", json={"index": last, "name": "oops", "dry_run": dry})
        assert r.status_code == 409 and "classes 에 적힌 클래스" in r.json()["detail"], r.text
    assert store.get_classes() == [*CLASSES, "oops"]


def test_remove_refuses_when_the_classes_on_disk_are_not_a_list(client, cfg, store):
    """서버를 켠 뒤 디스크의 설정 파일에서 classes 가 목록이 아니게 되면(숫자·참·실수·글자) 지우기·미리 보기가 409 대신 500 이었다 —
    `len()` 의 TypeError(2026-12-05 264755c 독립 검증 A3). 무엇을 가리키는지 모르면 지우지 않는다(전부 잠근다). 까닭은 켤 때·스캔의
    경고와 같은 글이다(`ingest.classes_problem` — 2026-12-05 5935117 독립 검증 store-5: 전에는 '목록이 아니라(int)' 로 따로 지었다)."""
    import yaml

    from autolabel.config import Config
    from autolabel.ingest import classes_problem

    last = len(CLASSES)
    store.set_classes([*CLASSES, "oops"])
    for bad in ("5", "true", "3.5", "abc"):
        text = f"classes: {bad}\n"
        cfg.path.write_text(text, encoding="utf-8")
        why = classes_problem(Config(yaml.safe_load(text), cfg.path))       # 켤 때·스캔이 이 설정에 찍는 글
        for dry in (True, False):
            r = client.post("/api/classes/remove", json={"index": last, "name": "oops", "dry_run": dry})
            assert r.status_code == 409 and "classes 가 목록이 아닙니다" in why and why in r.json()["detail"], (bad, r.text)
    assert store.get_classes() == [*CLASSES, "oops"]


def test_remove_refuses_when_a_class_item_on_disk_is_not_a_name(client, cfg, store):
    """디스크의 설정 파일에서 classes 의 한 항목이 이름이 아니면(빈 '-' 줄 → None, '- no' → 거짓, '- 5' → 수, '- {…}' → 사전) 그 목록이
    무엇을 가리키는지 모른다 — 목록이 아닐 때처럼 전부 잠근다. 전에는 목록의 길이만 봐서, 짧은 목록이면 그 뒤 클래스(설정에 적혔을지
    모르는)를 지웠다(2026-12-05 3988424 독립 검증 seed-2). 까닭은 켤 때·스캔의 경고와 같은 글이다 — 전에는 따로 지어 빈칸뿐인 항목을
    '클래스 이름이 아니라(str)' 라고 했고 켤 때의 경고는 같은 항목을 '비어 있습니다' 라고 했다(2026-12-05 5935117 독립 검증 store-5)."""
    import yaml

    from autolabel.config import Config
    from autolabel.ingest import classes_problem

    last = len(CLASSES)
    store.set_classes([*CLASSES, "oops"])
    for bad in ("", "no", "5", "{name: car}", "'  '"):
        text = f"classes:\n- person\n- {bad}\n"
        cfg.path.write_text(text, encoding="utf-8")
        why = classes_problem(Config(yaml.safe_load(text), cfg.path))       # 켤 때·스캔이 이 설정에 찍는 글
        for dry in (True, False):
            r = client.post("/api/classes/remove", json={"index": last, "name": "oops", "dry_run": dry})
            assert r.status_code == 409 and "classes 의 2번째 항목이" in why and why in r.json()["detail"], (bad, r.text)
            assert "따옴표로 감싸세요" in r.json()["detail"]
    assert store.get_classes() == [*CLASSES, "oops"]


@pytest.mark.parametrize("listed", [["person", "Person "], ["person", "car", "CAR"], [*CLASSES, "car"]])
def test_remove_refuses_when_the_classes_on_disk_name_a_class_twice(client, cfg, store, listed):
    """디스크의 설정 파일에서 classes 에 같은 이름이 두 번이면(대소문자·앞뒤 빈칸만 다른 것도 — 이름은 그렇게 견주어 잇는다) 이름 목록이
    아니다(`ingest.listed_names`) — 무엇을 가리키는지 모르니 전부 잠그고, 켤 때·스캔의 경고와 같은 글로 어느 두 줄인지 말한다. 전에는 그
    목록을 그대로 읽어, 짧으면 그 뒤 클래스를 지웠고 길면 '설정에 적힌 클래스' 라고만 했다(2026-12-05 5935117 독립 검증 store-5·seed-4)."""
    import yaml

    from autolabel.config import Config
    from autolabel.ingest import classes_problem

    last = len(CLASSES)
    store.set_classes([*CLASSES, "oops"])
    text = yaml.safe_dump({"classes": listed}, allow_unicode=True)
    cfg.path.write_text(text, encoding="utf-8")
    for dry in (True, False):
        r = client.post("/api/classes/remove", json={"index": last, "name": "oops", "dry_run": dry})
        assert r.status_code == 409 and "같은 이름이 두 번 이상 있습니다" in r.json()["detail"], r.text
        assert classes_problem(Config(yaml.safe_load(text), cfg.path)) in r.json()["detail"]    # 켤 때·스캔이 찍는 글 그대로
    assert store.get_classes() == [*CLASSES, "oops"]


def test_a_class_number_that_is_not_an_integer_does_not_break_the_state(client, cfg, store, add_image, capsys):
    """앱 밖에서 박스의 클래스 번호에 글자('car')·실수(2.5)·BLOB 을 쓰면 클래스 칸의 셈이 int() 로 /api/state 를 늘 500 으로
    만들었다(`class_box_counts`, 영역이 있는 장은 `_hidden_counts` 도 — 2026-12-05 264755c 독립 검증 B7: 좌표·rev·영역 줄은 이미
    견뎠다). 이제 그 박스는 빼고 서버마다 한 번 알린다. 다른 박스의 판정은 그대로다."""
    i = hidden_car_image(add_image, store)                                  # car 는 가려짐, bicycle·person 은 아님
    for bad in ("'car'", "2.5", "x'01'"):                                   # 셋 다 가려지는 자리 — 세면 가려짐으로 셌을 것
        outside_sql(cfg.db, f"INSERT INTO boxes(image_id, cls, cx, cy, w, h, origin) VALUES (?, {bad}, 0.25, 0.5, 0.2, 0.2,"
                            " 'human')", (i,))
    # 가려진 판정(`_hidden_counts`)도 그 박스를 뺀다 — 2.5 를 int() 로 car(2)로 세면 다른 장의 안 가려진 car 가 가려짐으로 빠졌다
    j = add_image("b.jpg", status="approved", boxes=[box(CAR, cx=0.75, w=0.2)])
    store.set_masks(j, [LEFT])
    outside_sql(cfg.db, "INSERT INTO boxes(image_id, cls, cx, cy, w, h, origin) VALUES (?, 2.5, 0.25, 0.5, 0.2, 0.2, 'human')",
                (j,))
    for _ in range(2):
        r = client.get("/api/state")
        assert r.status_code == 200, r.text
    boxes = r.json()["class_boxes"]
    assert boxes[CAR] == {"total": 1, "approved": 1, "masked": 1}, boxes
    assert boxes[BICYCLE] == boxes[PERSON] == {"total": 1, "approved": 1}, boxes
    out = capsys.readouterr().out
    assert out.count("클래스 번호가 정수가 아닌 박스가 4개") == 1, out
    assert "읽지 못했습니다" not in out, out                                 # 이미 알렸다 — 장마다 또 알리지 않는다


def test_numbering_problem_counts_the_gaps_without_listing_them():
    """빈 번호를 0 부터 가장 큰 번호까지 다 늘어놓아, 앱 밖에서 큰 번호를 쓴 DB 에서는 확인 한 번에 그만큼의 시간·메모리를 썼다(10억이면
    수십 초·수십 GB — 쓰기 잠금 안에서도, 2026-12-05 264755c 독립 검증 B2). 이제 셈으로 세고 앞의 다섯만 늘어놓는다."""
    import tracemalloc

    from autolabel.store import _numbering_problem

    rows = [(0, "a"), (1, "b"), (10 ** 6, "c")]
    tracemalloc.start()
    try:
        msg = _numbering_problem(rows)
        peak = tracemalloc.get_traced_memory()[1]
    finally:
        tracemalloc.stop()
    assert peak < 1 << 20, peak                                             # 전에는 1e6 에서 약 39 MiB
    assert "빈 번호 2, 3, 4, 5, 6 외 999993개" in msg and "VALUES (2, '이름')" in msg, msg
    assert "(빈 번호 1, 3)" in _numbering_problem([(0, "a"), (2, "c"), (4, "e")])          # 가장 큰 번호 뒤는 빈 자리가 아니다


def test_numbering_problem_moves_a_number_below_zero_into_the_gap():
    """0 보다 작은 번호가 빈 자리에서 옮겨 간 것이면 고치는 길은 그 줄을 빈 번호로 옮기는 것이다 — INSERT 를 권하면 이름이 UNIQUE 라
    같은 이름은 못 넣고 다른 이름을 넣으면 0 보다 작은 줄이 남아 DB 가 계속 막혔다(2026-12-05 264755c 독립 검증 B9)."""
    from autolabel.store import _numbering_problem

    msg = _numbering_problem([(-1, "person"), *((i, f"c{i}") for i in range(1, 10))])
    assert "빈 번호 0" in msg and "0 보다 작은 번호 -1('person')" in msg, msg
    assert "UPDATE classes SET idx = 0 WHERE idx = -1" in msg and "INSERT" not in msg, msg


def test_a_folder_scan_does_not_write_the_class_list_over_a_gap(cfg, store, add_image, capsys):
    """번호에 빈 자리가 있는 DB 에서 폴더 스캔(`discover_classes`)이 설정의 목록을 앞에서부터 써 빈 자리를 메웠다 — 'vest'(idx 11)가
    10 으로 옮겨 가고 vest 박스(cls 11)는 설정의 다음 이름 'helmet' 이 됐다. 서버를 켤 때 '맞출 때까지 클래스를 더하거나 지우지
    않습니다' 라고 알린 바로 그 일이다(2026-12-05 264755c 독립 검증 S2). 이제 쓰지 않고 알린다(스캔은 계속)."""
    from autolabel.ingest import discover_classes

    last = len(CLASSES)
    store.set_classes([*CLASSES, "oops", "vest"])
    add_image("v.jpg", boxes=[box(last + 1)])                              # vest 박스
    outside_sql(cfg.db, "DELETE FROM classes WHERE idx = ?", (last,))
    cfg.raw["classes"] = [*CLASSES, "vest", "helmet"]                      # 빈 자리 때문에 화면에서 못 더해 설정에 손으로 적었다
    assert discover_classes(cfg, store) == [*CLASSES, "vest"]
    assert class_rows(store) == [*enumerate(CLASSES), (last + 1, "vest")]
    out = capsys.readouterr().out
    assert "[경고] 클래스 목록을 쓰지 않았습니다" in out and f"빈 번호 {last}" in out, out
    cfg.raw["classes"] = list(CLASSES)                                     # 앞부분만 — 바꿀 줄이 없으니 쓰지 않고 말도 없다
    assert discover_classes(cfg, store) == [*CLASSES, "vest"] and "[경고]" not in capsys.readouterr().out


def test_class_list_replace_refuses_a_gap(client, cfg, store):
    """목록 바꾸기(`PUT /api/classes` — 통째로 다시 매긴다)도 번호에 빈 자리가 있으면 409 — 다시 매기면 박스는 옛 번호 그대로라 다른
    클래스가 된다. 전에는 빈 자리를 메워 다시 매겼다(2026-12-05 264755c 독립 검증 S2 — store.set_classes 가 막는다)."""
    last = len(CLASSES)
    store.set_classes([*CLASSES, "oops", "vest"])
    outside_sql(cfg.db, "DELETE FROM classes WHERE idx = ?", (last,))
    r = client.put("/api/classes", json={"names": [*CLASSES, "vest"]})
    assert r.status_code == 409 and f"빈 번호 {last}" in r.json()["detail"], r.text
    assert class_rows(store) == [*enumerate(CLASSES), (last + 1, "vest")]


# ----------------------------------------------------------------- 77be829 독립 검증 (2026-12-05)


def test_class_list_replace_names_the_gap_before_saying_it_cannot_shrink(client, cfg, store, add_image):
    """빈 자리 뒤 클래스에 박스가 있으면 같은 길이의 목록으로 바꿔도 '클래스 11 번을 쓰는 박스가 있어 11개로 줄일 수 없습니다'(400)가
    먼저 나왔다 — 줄이지 않았는데 줄인다고 하고 빈 자리와 고치는 SQL 은 말하지 않았다(2026-12-05 77be829 독립 검증 D5). 이제 빈 자리를
    먼저 말한다(409 — store.set_classes 가 어차피 막는다)."""
    last = len(CLASSES)
    store.set_classes([*CLASSES, "oops", "vest"])
    add_image("v.jpg", boxes=[box(last + 1)])                              # vest 박스(빈 자리 뒤)
    outside_sql(cfg.db, "DELETE FROM classes WHERE idx = ?", (last,))
    r = client.put("/api/classes", json={"names": [*CLASSES, "vest"]})
    assert r.status_code == 409 and f"빈 번호 {last}" in r.json()["detail"], r.text
    assert class_rows(store) == [*enumerate(CLASSES), (last + 1, "vest")]


def test_set_classes_refuses_to_shorten_when_the_gap_is_behind_the_list(cfg, store):
    """`set_classes(drop_extra=True)`(통째로 다시 매기기)는 빈 자리가 새 목록 **뒤에** 있어도 막는다 — 그 범위 안에는 바꿀 줄이 없어도
    다시 매기면 빈 자리 뒤의 'vest'(idx 11)가 지워진다. 빈 자리가 목록 안인 경우만 시험해서 거절 조건의 `drop_extra or` 를 빼도 전체
    테스트가 통과했고, 그러면 아무것도 안 쓰고 조용히 돌아가 PUT /api/classes 가 200 을 주고 classes.txt 만 10개로 썼다(2026-12-05 77be829
    독립 검증 server-4 — tools/build_subset_dataset.py 도 이것을 부른다)."""
    from autolabel.store import ClassNumbering

    last = len(CLASSES)
    store.set_classes([*CLASSES, "oops", "vest"])
    outside_sql(cfg.db, "DELETE FROM classes WHERE idx = ?", (last,))
    for kw in ({}, {"refuse_used": True}):
        with pytest.raises(ClassNumbering):
            store.set_classes(list(CLASSES), drop_extra=True, **kw)
        assert class_rows(store) == [*enumerate(CLASSES), (last + 1, "vest")], kw


def add_odd_box(cfg, image_id: int, cls) -> None:
    """앱 밖에서 클래스 번호에 정수가 아닌 값(글자·실수·BLOB — SQL 글자 그대로)을 쓴 박스."""
    outside_sql(cfg.db, f"INSERT INTO boxes(image_id, cls, cx, cy, w, h, origin) VALUES (?, {cls}, 0.5, 0.5, 0.2, 0.2, 'human')",
                (image_id,))


def test_text_or_blob_class_numbers_do_not_block_removing_or_shrinking(client, cfg, store, add_image):
    """앱 밖에서 박스의 클래스 번호에 글자('car')·BLOB 을 쓰면 클래스 칸은 그 박스를 빼고(B7) 맨 끝 클래스의 × 를 켜는데, 지우기(미리
    보기·진짜)는 `int('car')` 로 500, 목록 줄이기(`PUT /api/classes`)는 `MAX(cls)` 가 글자를 골라 500 이었다. int() 만 고쳐도
    `cls >= 번호` 가 글자·BLOB 을 어느 수보다도 크게 봐 모든 맨 끝 지우기가 막혔다(2026-12-05 77be829 독립 검증 server-2). 글자·BLOB
    번호는 어느 클래스 번호도 가리키지 않으니 지우기·줄이기를 막지 않고, 그 박스는 그대로 둔다(고치는 것은 사람 — 칸의 경고)."""
    last = len(CLASSES)
    store.set_classes([*CLASSES, "oops"])
    i = add_image("a.jpg", boxes=[box(CAR)])
    for bad in ("'car'", "x'01'"):
        add_odd_box(cfg, i, bad)
    assert client.get("/api/state").json()["class_boxes"][last] == {"total": 0}
    r = client.post("/api/classes/remove", json={"index": last, "name": "oops", "dry_run": True})
    assert r.status_code == 200, r.text
    r = client.post("/api/classes/remove", json={"index": last, "name": "oops"})
    assert r.status_code == 200 and store.get_classes() == list(CLASSES), r.text
    store.set_classes([*CLASSES, "oops"])
    r = client.put("/api/classes", json={"names": list(CLASSES)})
    assert r.status_code == 200 and store.get_classes() == list(CLASSES), r.text
    assert store.max_class_id() == CAR
    with store.connect() as con:
        assert con.execute("SELECT COUNT(*) FROM boxes WHERE typeof(cls) <> 'integer'").fetchone()[0] == 2


def test_remove_names_a_box_whose_class_number_is_a_fraction(client, cfg, store, add_image):
    """실수 번호(앱 밖에서 쓴 10.5)의 박스는 클래스 칸의 수·필터에 안 나오는데(B7), 지우기는 int() 로 10 번 클래스의 박스로 세어
    "'oops' 박스가 1개 있습니다 — 다른 클래스로 바꾸거나 지운 뒤에" 라고 했다 — 칸은 0 이고 필터로도 못 찾는 박스다(2026-12-05 77be829
    독립 검증 server-2). 맨 끝을 지우면 그 박스는 목록 밖이 되니 여전히 막되, 정수가 아닌 번호의 박스라고 그 이미지와 고치는 길을
    말한다. 목록 줄이기는 400(쓰기 트랜잭션의 셈)이고, 남는 자리의 실수(9.5)는 막지 않는다."""
    last = len(CLASSES)
    store.set_classes([*CLASSES, "oops"])
    i = add_image("a.jpg", boxes=[box(CAR)])
    add_odd_box(cfg, i, last + 0.5)
    assert client.get("/api/state").json()["class_boxes"][last] == {"total": 0}
    for dry in (True, False):
        r = client.post("/api/classes/remove", json={"index": last, "name": "oops", "dry_run": dry})
        detail = r.json()["detail"]
        assert r.status_code == 409 and "클래스 번호가 정수가 아닌 박스가 1개" in detail and f"id: {i}." in detail, r.text
        assert "'oops' 박스가" not in detail and "목록에 없는 번호" not in detail, detail
    assert store.get_classes() == [*CLASSES, "oops"]
    r = client.put("/api/classes", json={"names": list(CLASSES)})
    assert r.status_code == 400 and "줄일 수 없습니다" in r.json()["detail"], r.text
    assert store.get_classes() == [*CLASSES, "oops"]
    outside_sql(cfg.db, "UPDATE boxes SET cls = ? WHERE typeof(cls) = 'real'", (last - 0.5,))
    r = client.post("/api/classes/remove", json={"index": last, "name": "oops"})
    assert r.status_code == 200 and store.get_classes() == list(CLASSES), r.text


# ----------------------------------------------------------------- 3988424 독립 검증 (2026-12-05)


def test_class_list_shrink_names_a_box_whose_class_number_is_a_fraction(client, cfg, store, add_image, monkeypatch):
    """목록 줄이기(PUT /api/classes)는 정수 번호만 보는 max_class_id 로 먼저 보고, 실수 번호(앱 밖에서 쓴 10.5)의 박스는 쓰기 트랜잭션이
    막은 뒤 '클래스 10 번 이상을 쓰는 박스가 1개' 라고 했다 — 클래스 칸·필터에 안 나와 어디에서도 찾을 수 없는 박스다(2026-12-05
    3988424 독립 검증 store-1). 이제 지우기처럼 정수가 아닌 번호의 박스라고 그 이미지와 고치는 길을 말한다 — 확인 뒤 그새 생긴 박스도."""
    from autolabel.store import Store

    last = len(CLASSES)
    store.set_classes([*CLASSES, "oops"])
    i = add_image("a.jpg", boxes=[box(CAR)])
    add_odd_box(cfg, i, last + 0.5)
    r = client.put("/api/classes", json={"names": list(CLASSES)})
    detail = r.json()["detail"]
    assert r.status_code == 400 and "클래스 번호가 정수가 아닌 박스가 1개" in detail and f"id: {i}." in detail, r.text
    assert f"클래스 {last} 번 이상을 쓰는 박스" not in detail and "줄일 수 있습니다" in detail, detail
    outside_sql(cfg.db, "DELETE FROM boxes WHERE typeof(cls) = 'real'")
    real = Store.boxes_from_class_detail
    fired = []

    def stale(self, index):                                                 # 확인 바로 뒤에 앱 밖에서 실수 번호를 썼다
        out = real(self, index)
        if not fired:
            fired.append(True)
            add_odd_box(cfg, i, last + 0.5)
        return out

    monkeypatch.setattr(Store, "boxes_from_class_detail", stale)
    r = client.put("/api/classes", json={"names": list(CLASSES)})
    detail = r.json()["detail"]
    assert fired and r.status_code == 400 and "클래스 번호가 정수가 아닌 박스가 1개" in detail and f"id: {i}." in detail, r.text
    assert store.get_classes() == [*CLASSES, "oops"]


def test_two_fraction_class_numbers_are_counted_together(client, cfg, store, add_image):
    """정수가 아닌 번호의 박스는 번호가 달라도(10.5·11.5) None 키 하나에 모아 센다 — 묶음을 번호(b.cls)로 나누게 바꿔도 전체 테스트가
    통과했다(두 줄이 같은 None 키를 덮어 '1개' 가 된다, 2026-12-05 3988424 독립 검증 store-2)."""
    last = len(CLASSES)
    store.set_classes([*CLASSES, "oops"])
    i = add_image("a.jpg", boxes=[box(CAR)])
    j = add_image("b.jpg", boxes=[box(CAR)])
    add_odd_box(cfg, i, last + 0.5)
    add_odd_box(cfg, j, last + 1.5)
    assert store.boxes_from_class_detail(last) == {None: (2, 0)}
    r = client.post("/api/classes/remove", json={"index": last, "name": "oops", "dry_run": True})
    detail = r.json()["detail"]
    assert r.status_code == 409 and "클래스 번호가 정수가 아닌 박스가 2개" in detail and f"이미지 2장의 id: {i}, {j}." in detail, r.text
    r = client.put("/api/classes", json={"names": list(CLASSES)})
    assert r.status_code == 400 and "클래스 번호가 정수가 아닌 박스가 2개" in r.json()["detail"], r.text


def test_a_fraction_box_without_its_image_row_is_named_once(client, cfg, store, add_image):
    """실수 번호의 박스가 이미지 행도 없으면(앱 밖에서 이미지 행을 지웠다) '이미지 행이 없는 박스' 로만 말한다 — 정수가 아닌 박스 줄에서
    빼지 않게 바꿔도(odd = odd_n) 전체 테스트가 통과했고, 그러면 '정수가 아닌 박스가 1개 … 이미지 0장의 id: .' 라는 따라 할 수 없는 줄이
    더해졌다(2026-12-05 3988424 독립 검증 store-3). 목록 줄이기도 같다."""
    last = len(CLASSES)
    store.set_classes([*CLASSES, "oops"])
    i = add_image("a.jpg", boxes=[box(CAR)])
    add_odd_box(cfg, i, last + 0.5)
    outside_sql(cfg.db, "DELETE FROM images WHERE id = ?", (i,))           # 외래 키 꺼짐(sqlite3 기본) — 앱 밖의 손
    assert store.boxes_from_class_detail(last) == {None: (1, 1)}
    for r in (client.post("/api/classes/remove", json={"index": last, "name": "oops", "dry_run": True}),
              client.put("/api/classes", json={"names": list(CLASSES)})):
        detail = r.json()["detail"]
        assert r.status_code in (400, 409) and "이미지 행이 없는 박스가 1개" in detail, r.text
        assert "정수가 아닌 박스" not in detail and "0장" not in detail, detail
    assert store.get_classes() == [*CLASSES, "oops"]


def test_box_image_ids_skip_text_class_numbers(client, cfg, store, add_image):
    """목록 밖 정수 번호(13)의 박스가 든 이미지를 말할 때 글자 번호('car')의 박스가 든 이미지는 넣지 않는다 — SQLite 는 글자를 어느
    수보다도 크게 정렬해 `cls >= ?` 가 글자 줄도 고르는데, 형(typeof) 조건을 빼도 전체 테스트가 통과했다(2026-12-05 3988424 독립 검증
    store-4)."""
    last = len(CLASSES)
    store.set_classes([*CLASSES, "oops"])
    i = add_image("a.jpg", boxes=[box(last + 3)])                          # 목록 밖 번호(앱 밖의 손상)
    j = add_image("b.jpg", boxes=[box(CAR)])
    add_odd_box(cfg, j, "'car'")
    assert store.images_with_boxes_from(last + 1) == ([i], 1)
    r = client.post("/api/classes/remove", json={"index": last, "name": "oops", "dry_run": True})
    assert r.status_code == 409 and f"이미지 1장의 id: {i}." in r.json()["detail"], r.text
    r = client.put("/api/classes", json={"names": list(CLASSES)})
    assert r.status_code == 400 and f"이미지 1장의 id: {i}." in r.json()["detail"], r.text


def test_an_infinite_class_number_does_not_break_the_class_list_or_the_state(client, cfg, store, add_image):
    """실수 번호가 무한대(앱 밖에서 쓴 1e400)여도 목록 줄이기는 400 으로 그 박스를 말하고(500 이 아니다), 가장 큰 정수 번호
    (`max_class_id` — 첫 스캔의 임시 이름이 쓴다)는 실수 번호를 보지 않는다 — 실수까지 보게 바꿔도 전체 테스트가 통과했고, 그러면 10.5
    를 '클래스 10 번을 쓰는 박스' 라고 했고 무한대는 int() 의 OverflowError 로 500 이었다(2026-12-05 3988424 독립 검증 store-5)."""
    last = len(CLASSES)
    store.set_classes([*CLASSES, "oops"])
    i = add_image("a.jpg", boxes=[box(CAR)])
    add_odd_box(cfg, i, "1e400")
    assert store.max_class_id() == CAR
    r = client.put("/api/classes", json={"names": list(CLASSES)})
    assert r.status_code == 400 and "클래스 번호가 정수가 아닌 박스가 1개" in r.json()["detail"], r.text
    assert client.get("/api/state").status_code == 200
    outside_sql(cfg.db, "UPDATE boxes SET cls = 10.5 WHERE typeof(cls) = 'real'")
    assert store.max_class_id() == CAR
    r = client.put("/api/classes", json={"names": list(CLASSES)})
    assert r.status_code == 400 and f"클래스 {last} 번을 쓰는 박스가 있어" not in r.json()["detail"], r.text
    assert store.get_classes() == [*CLASSES, "oops"]


# ----------------------------------------------------------------- 5935117 독립 검증 (2026-12-05)


def test_class_list_shrink_names_integer_boxes_without_their_image_row_once(client, cfg, store, add_image):
    """목록 줄이기(PUT)의 글은 정수 번호의 박스 가운데 이미지 행이 없는 것을 '클래스 N 번 이상을 쓰는 박스' 줄에서 빼고 '이미지 행이 없는
    박스' 로만 말한다 — 정수 갈래의 빼기를 지키는 테스트가 없어(PUT 에서 이미지 행을 지운 것은 실수 번호 하나뿐), 다 빠진 번호를 남겨
    '박스가 0개 … 이미지 0장의 id: .' 를 붙이거나, 행 없는 박스를 실수 번호에서만 세어 까닭 없는 '10개로 줄일 수 없습니다 — ' 를 내거나,
    빼지 않아 같은 박스를 두 번 세도('박스가 2개 … 이미지 1장' 과 '이미지 행이 없는 박스가 1개') 전체 테스트가 통과했다(2026-12-05
    5935117 독립 검증 store-1)."""
    last = len(CLASSES)
    store.set_classes([*CLASSES, "oops"])
    g = add_image("g.jpg", boxes=[box(last)])
    outside_sql(cfg.db, "DELETE FROM images WHERE id = ?", (g,))           # 외래 키 꺼짐(sqlite3 기본) — 앱 밖의 손
    assert store.boxes_from_class_detail(last) == {last: (1, 1)}
    r = client.put("/api/classes", json={"names": list(CLASSES)})
    detail = r.json()["detail"]
    assert r.status_code == 400 and "이미지 행이 없는 박스가 1개" in detail, r.text
    assert f"클래스 {last} 번 이상을 쓰는 박스" not in detail and "박스가 0개" not in detail and "0장" not in detail, detail
    a = add_image("a.jpg", boxes=[box(last)])                              # 보이는 박스 하나 — 이제 같은 번호에 둘(하나는 행 없음)
    assert store.boxes_from_class_detail(last) == {last: (2, 1)}
    r = client.put("/api/classes", json={"names": list(CLASSES)})
    detail = r.json()["detail"]
    assert r.status_code == 400 and f"클래스 {last} 번 이상을 쓰는 박스가 1개 있습니다" in detail, r.text
    assert f"이미지 1장의 id: {a}." in detail and "이미지 행이 없는 박스가 1개" in detail, detail
    assert store.get_classes() == [*CLASSES, "oops"]


def test_box_image_ids_keep_integer_and_fraction_numbers_apart(client, cfg, store, add_image):
    """정수 번호 박스의 이미지 목록과 실수 번호(odd) 박스의 목록은 서로의 이미지를 넣지 않는다 — 글자 번호로만 시험해서, odd 를 무시하고
    두 목록을 같은 술어(`_NUMERIC_CLS`)로 고르거나 정수 목록에 실수까지 넣어도 전체 테스트가 통과했다. 그러면 목록 줄이기·지우기의 두
    줄이 저마다 설명한 박스가 없는 이미지를 하나씩 더 들었다(2026-12-05 5935117 독립 검증 store-2)."""
    last = len(CLASSES)
    store.set_classes([*CLASSES, "oops"])
    i = add_image("a.jpg", boxes=[box(last + 1)])                          # 목록 밖 정수 번호(앱 밖의 손상)
    j = add_image("b.jpg", boxes=[box(CAR)])
    add_odd_box(cfg, j, last + 0.5)                                        # 실수 번호
    assert store.images_with_boxes_from(last) == ([i], 1)
    assert store.images_with_boxes_from(last, odd=True) == ([j], 1)
    assert store.images_with_boxes_from(last + 1) == ([i], 1) and store.images_with_boxes_from(last + 1, odd=True) == ([], 0)
    for r in (client.put("/api/classes", json={"names": list(CLASSES)}),
              client.post("/api/classes/remove", json={"index": last, "name": "oops", "dry_run": True})):
        detail = r.json()["detail"]
        assert r.status_code in (400, 409) and "클래스 번호가 정수가 아닌 박스가 1개" in detail, r.text
        assert detail.count(f"이미지 1장의 id: {i}.") == 1 and detail.count(f"이미지 1장의 id: {j}.") == 1, detail
        assert "이미지 2장" not in detail, detail
    assert store.get_classes() == [*CLASSES, "oops"]


def test_class_list_refusal_says_shrink_only_when_the_list_gets_shorter(client, cfg, store, add_image, monkeypatch):
    """목록 바꾸기(PUT)가 막을 때 늘리기·이름만 바꾸기·같은 목록 그대로도 'N개로 줄일 수 없습니다 … 줄일 수 있습니다' 라고 했다 — 줄이지
    않는 요청에 줄인다고 하고 줄이라고 안내했다(2026-12-05 5935117 독립 검증 store-3). 이제 줄이는 요청(지금 목록보다 짧다 — 같은 잠금
    안에서 읽는다)만 그렇게 말하고, 그 밖은 '이 목록(N개)으로 바꿀 수 없습니다 … 바꿀 수 있습니다' 다 — 실수 번호 박스 줄의 끝
    (`odd_boxes_why` 의 then)도, 확인 뒤 그새 저장된 박스를 쓰기 트랜잭션이 막은 때(`ClassInUse`)의 글도."""
    from autolabel.store import Store

    last = len(CLASSES)
    store.set_classes([*CLASSES, "oops"])
    i = add_image("a.jpg", boxes=[box(last + 5)])                          # 목록 밖 번호(앱 밖의 손)
    add_odd_box(cfg, i, last + 5.5)                                        # 실수 번호도
    for names in ([*CLASSES, "oops", "vest"], [*CLASSES, "renamed"], [*CLASSES, "oops"]):      # 늘리기·이름 바꾸기·같은 목록
        r = client.put("/api/classes", json={"names": names})
        detail = r.json()["detail"]
        assert r.status_code == 400 and detail.startswith(f"이 목록({len(names)}개)으로 바꿀 수 없습니다 — "), r.text
        assert "줄일" not in detail and detail.count("바꿀 수 있습니다") == 2 and f"id: {i}." in detail, detail
    r = client.put("/api/classes", json={"names": list(CLASSES)})          # 진짜 줄이기는 그대로
    detail = r.json()["detail"]
    assert r.status_code == 400 and detail.startswith(f"{last}개로 줄일 수 없습니다 — "), r.text
    assert detail.count("줄일 수 있습니다") == 2 and "바꿀 수 있습니다" not in detail, detail
    assert store.get_classes() == [*CLASSES, "oops"]

    outside_sql(cfg.db, "DELETE FROM boxes WHERE image_id = ?", (i,))
    real = Store.boxes_from_class_detail
    fired = []

    def stale(self, index):                                                 # 확인 바로 뒤에 다른 탭이 늘릴 목록 밖 번호로 저장했다
        out = real(self, index)
        if not fired:
            fired.append(True)
            store.set_boxes(i, [box(last + 2)])
        return out

    monkeypatch.setattr(Store, "boxes_from_class_detail", stale)
    r = client.put("/api/classes", json={"names": [*CLASSES, "oops", "vest"]})
    detail = r.json()["detail"]
    assert fired and r.status_code == 400 and detail.startswith("이 목록(12개)으로 바꿀 수 없습니다 — "), r.text
    assert "줄일" not in detail and f"id: {i}." in detail, detail
    # 다시 센 것이 비면(그새 다시 고쳤다) 쓰기 트랜잭션이 센 수로 말한다 — 그 글도 줄이지 않는 요청에 줄인다고 하지 않는다
    monkeypatch.setattr(Store, "boxes_from_class_detail", lambda self, index: {})
    r = client.put("/api/classes", json={"names": [*CLASSES, "oops", "vest"]})
    assert r.status_code == 400 and r.json()["detail"] == f"클래스 {last + 2} 번 이상을 쓰는 박스가 1개 있어 이 목록(12개)으로 바꿀 수 없습니다.", r.text
    r = client.put("/api/classes", json={"names": list(CLASSES)})
    assert r.status_code == 400 and r.json()["detail"] == f"클래스 {last} 번 이상을 쓰는 박스가 1개 있어 {last}개로 줄일 수 없습니다.", r.text
    assert store.get_classes() == [*CLASSES, "oops"]


def test_adding_a_class_asks_before_it_takes_boxes_past_the_list(client, cfg, store, add_image):
    """목록에 없는 번호(앱 밖에서 쓴 줄·이름을 잃은 클래스)의 박스가 있으면 맨 끝 지우기는 그 박스 때문에 막는데, 클래스 더하기는 200 으로
    그 번호를 새 클래스에 주어 그 박스가 말없이 새 클래스 박스가 됐다 — 승인 장이면 아무도 그 클래스로 그리지 않은 박스가 학습에 들어간다
    (2026-12-05 5935117 독립 검증 store-6 — `store.UnknownClass` 머리말이 결함이라고 한 결과). 이제 409 로 그 수와 그 박스가 든 이미지를
    말하고(화면이 묻는 데 쓰는 `adopt` 도) 아무것도 안 더한다. 그 409 의 번호별 수를 adopt 로 실어 다시 보내면 그대로 더한다(참·거짓은
    받지 않는다 — 2026-12-05 0937f1a 독립 재검증 ce-2). 그 뒤 번호의 박스·실수 번호의 박스는 새 클래스가 가져가지 않으니 세지 않는다 —
    이미지 행이 없는 박스의 수도 새 번호의 것만 센다(0937f1a 독립 재검증 ce-4: 그 뒤 번호·실수 번호의 이미지 행 없는 박스까지 세는
    돌연변이를 이 테스트가 잡지 못했다 — 전에는 그런 박스가 없었다)."""
    last = len(CLASSES)
    store.set_classes([*CLASSES, "oops"])
    s = add_image("s.jpg", status="approved", boxes=[box(CAR), box(last + 1), box(last + 1)])      # 새 번호(oops 다음) 둘
    t = add_image("t.jpg", status="trashed", boxes=[box(last + 1)])                                # 휴지통도 박스다
    add_image("u.jpg", boxes=[box(last + 2)])                                                      # 그 뒤 번호
    v = add_image("v.jpg", boxes=[box(CAR)])
    add_odd_box(cfg, v, last + 1.5)                                                                # 실수 번호
    # 이미지 행이 없는 박스(앱 밖의 손) — 그 뒤 번호 하나와 새 번호 이상의 실수 번호 하나. 새 클래스가 가져가지 않는다(ce-4)
    x = add_image("x.jpg", boxes=[box(last + 2)])
    y = add_image("y.jpg", boxes=[box(CAR)])
    add_odd_box(cfg, y, last + 2.5)
    outside_sql(cfg.db, "DELETE FROM images WHERE id IN (?, ?)", (x, y))
    before = client.get("/api/state").json()["class_boxes"]
    r = client.post("/api/classes", json={"name": "vest"})
    assert r.status_code == 409, r.text
    body = r.json()
    detail = body["detail"]
    assert "박스가 3개" in detail and f"번호 {last + 1} → 'vest' 3개" in detail and "'vest' 박스가 됩니다" in detail, detail
    assert f"이미지 2장의 id: {s}, {t} — " in detail and "'id 로 열기'" in detail, detail
    assert f'요청의 adopt 에 이 번호별 수 {{"{last + 1}": 3}} 를 그대로' in detail, detail                # 다시 보낼 꼴(ce-2)
    assert "이미지 행이 없는" not in detail and "그새 박스가 바뀌어" not in detail, detail
    assert body["adopt"] == {"total": 3, "images": 2, "ids": [s, t], "lost": 0,
                             "boxes": [{"index": last + 1, "name": "vest", "n": 3}]}
    assert store.get_classes() == [*CLASSES, "oops"] and not cfg.classes_txt.exists()            # 아무것도 안 더했다
    assert client.get("/api/state").json()["class_boxes"] == before
    r = client.post("/api/classes", json={"name": "vest", "adopt": True})                          # 참·거짓은 받지 않는다(ce-2)
    assert r.status_code == 422 and store.get_classes() == [*CLASSES, "oops"], r.text
    r = client.post("/api/classes", json={"name": "vest", "adopt": {str(last + 1): 3}})            # 본 수 그대로 — 알고 더한다
    assert r.status_code == 200 and r.json()["index"] == last + 1, r.text
    assert store.get_classes() == [*CLASSES, "oops", "vest"]
    assert cfg.classes_txt.read_text(encoding="utf-8").splitlines() == [*CLASSES, "oops", "vest"]
    assert client.get("/api/state").json()["class_boxes"][last + 1] == {"total": 3, "approved": 2, "trashed": 1}
    r = client.post("/api/classes", json={"name": "vest"})                                         # 이미 있는 이름 — 더하지 않는다
    assert r.status_code == 200 and r.json()["index"] == last + 1, r.text
    # 그 뒤 번호(12)는 이제 새 번호다 — 이미지 행이 없는 박스만 있어도 묻는다(어느 화면에도 없는 박스라 이미지 id 는 말하지 않는다).
    # 실수 번호(12.5)의 이미지 행 없는 박스는 여기서도 세지 않는다(ce-4)
    outside_sql(cfg.db, "DELETE FROM images WHERE id IN (SELECT image_id FROM boxes WHERE cls = ?)", (last + 2,))
    r = client.post("/api/classes", json={"name": "helmet"})
    detail = r.json()["detail"]
    assert r.status_code == 409 and "그 가운데 2개는 이미지 행이 없는 박스" in detail and "id:" not in detail, r.text
    assert r.json()["adopt"] == {"total": 2, "images": 0, "ids": [], "lost": 2,
                                 "boxes": [{"index": last + 2, "name": "helmet", "n": 2}]}
    assert store.get_classes() == [*CLASSES, "oops", "vest"]


def test_a_resent_class_add_hands_over_only_the_boxes_the_person_saw(client, cfg, store, add_image):
    """409 에서 확인한 뒤 다시 보낸 더하기·목록 늘리기는 본 번호별 수를 adopt 로 싣고, 쓰기 트랜잭션이 센 수가 그것과 꼭 같을 때만
    쓴다(그 번호를 쓰는 박스가 이제 없으면 그대로 — 넘길 박스가 없다. 아래 store 쪽 테스트의 끝) — 전에는 adopt: true 하나라, 묻는 사이
    폴더 스캔·다른 탭이 그 번호로 넣은 박스까지 묻지 않고 새 클래스에 넘겼다(2026-12-05
    0937f1a 독립 재검증 ce-2: 409 에서 1개를 보고 '예' 를 눌렀는데 그새 들어온 2개까지 3개가 넘어갔다). 다르면 아무것도 안 바꾸고 지금 센
    수로 다시 409 — 글 앞에 '확인한 뒤 그새 바뀌었다' 와 확인한 수를 말한다."""
    last = len(CLASSES)
    store.set_classes([*CLASSES, "oops"])
    a = add_image("a.jpg", boxes=[box(last + 1)])
    r = client.post("/api/classes", json={"name": "vest"})
    assert r.status_code == 409 and r.json()["adopt"]["boxes"] == [{"index": last + 1, "name": "vest", "n": 1}], r.text
    seen = {str(x["index"]): x["n"] for x in r.json()["adopt"]["boxes"]}                 # 화면이 다시 보내는 꼴
    b = add_image("b.jpg", boxes=[box(last + 1), box(last + 1)])                       # 묻는 사이 폴더 스캔이 그 번호로 넣었다
    r = client.post("/api/classes", json={"name": "vest", "adopt": seen})
    assert r.status_code == 409, r.text
    detail = r.json()["detail"]
    assert detail.startswith(f"확인한 뒤 그새 박스가 바뀌어 더하지 않았습니다(확인한 수: 번호 {last + 1} 1개) — 새 클래스의 번호를 "
                             "이미 쓰는 박스가 3개 있습니다"), detail
    assert r.json()["adopt"]["boxes"] == [{"index": last + 1, "name": "vest", "n": 3}] and r.json()["adopt"]["ids"] == [a, b]
    assert store.get_classes() == [*CLASSES, "oops"] and not cfg.classes_txt.exists()   # 아무것도 안 더했다
    r = client.post("/api/classes", json={"name": "vest", "adopt": {str(last + 1): 3}})  # 새 수를 보고 다시 — 더한다
    assert r.status_code == 200 and r.json()["index"] == last + 1, r.text
    # 목록 늘리기(PUT)도 같다
    names = [*CLASSES, "oops", "vest", "helmet"]
    add_image("c.jpg", boxes=[box(last + 2)])
    r = client.put("/api/classes", json={"names": names})
    assert r.status_code == 409 and r.json()["adopt"]["boxes"] == [{"index": last + 2, "name": "helmet", "n": 1}], r.text
    add_image("d.jpg", boxes=[box(last + 2)])
    r = client.put("/api/classes", json={"names": names, "adopt": {str(last + 2): 1}})
    assert r.status_code == 409, r.text
    assert r.json()["detail"].startswith(f"확인한 뒤 그새 박스가 바뀌어 바꾸지 않았습니다(확인한 수: 번호 {last + 2} 1개) — "), r.text
    assert r.json()["adopt"]["boxes"] == [{"index": last + 2, "name": "helmet", "n": 2}]
    assert store.get_classes() == [*CLASSES, "oops", "vest"]
    assert client.put("/api/classes", json={"names": names, "adopt": True}).status_code == 422
    r = client.put("/api/classes", json={"names": names, "adopt": {str(last + 2): 2}})
    assert r.status_code == 200 and store.get_classes() == names, r.text


def test_growing_the_class_list_asks_before_new_numbers_take_boxes(client, cfg, store, add_image):
    """목록 바꾸기(PUT /api/classes)로 늘릴 때도 같다 — 새로 생기는 번호마다 그 번호를 이미 쓰는 박스를 세어 409(아무것도 안 바꿈),
    그 번호별 수를 adopt 로 실으면 그대로 바꾼다(ce-2). 새 목록보다 뒤 번호의 박스는 전처럼 400(바꾼 뒤에도 목록 밖에 남는다)이
    먼저다(store-6)."""
    last = len(CLASSES)
    store.set_classes([*CLASSES, "oops"])
    a = add_image("a.jpg", boxes=[box(last + 1)])
    b = add_image("b.jpg", boxes=[box(last + 2), box(last + 2)])
    g = add_image("g.jpg", boxes=[box(last + 2)])
    outside_sql(cfg.db, "DELETE FROM images WHERE id = ?", (g,))           # 이미지 행이 없는 박스(앱 밖의 손)
    names = [*CLASSES, "oops", "vest", "helmet"]
    r = client.put("/api/classes", json={"names": names[:-1]})             # 하나만 늘리면 helmet 번호의 박스가 목록 밖에 남는다
    assert r.status_code == 400 and f"클래스 {last + 2} 번 이상을 쓰는 박스가 2개 있습니다" in r.json()["detail"], r.text
    r = client.put("/api/classes", json={"names": names})
    assert r.status_code == 409, r.text
    body = r.json()
    assert body["adopt"]["boxes"] == [{"index": last + 1, "name": "vest", "n": 1}, {"index": last + 2, "name": "helmet", "n": 3}]
    assert (body["adopt"]["total"], body["adopt"]["images"], body["adopt"]["ids"], body["adopt"]["lost"]) == (4, 2, [a, b], 1)
    detail = body["detail"]
    assert f"번호 {last + 1} → 'vest' 1개 · 번호 {last + 2} → 'helmet' 3개" in detail and "새 클래스 박스가 됩니다" in detail, detail
    assert f"이미지 2장의 id: {a}, {b} — " in detail and "그 가운데 1개는 이미지 행이 없는 박스" in detail, detail
    assert "바꾸면" in detail and "다시 바꾸고" in detail and f'{{"{last + 1}": 1, "{last + 2}": 3}}' in detail, detail
    assert store.get_classes() == [*CLASSES, "oops"] and not cfg.classes_txt.exists()
    r = client.put("/api/classes", json={"names": names, "adopt": {str(last + 1): 1, str(last + 2): 3}})
    assert r.status_code == 200 and r.json()["classes"] == names, r.text
    assert store.get_classes() == names and cfg.classes_txt.read_text(encoding="utf-8").splitlines() == names
    assert [b.cls for b in store.get_boxes(a)] == [last + 1]                # 번호는 그대로 — 그 번호의 클래스가 생겼다


def test_store_hands_boxes_to_a_new_class_only_when_allowed(cfg, store, add_image):
    """`add_class`·`set_classes` 의 adopt=False 는 같은 쓰기 트랜잭션 안에서 새 번호를 이미 쓰는 정수 번호 박스를 세어 `ClassAdopts`
    (아무것도 안 씀). 실수(10.5)·글자 번호는 어느 클래스 번호와도 같지 않아 세지 않는다. 기본(adopt=True)은 전과 같다 — 잃은 이름을
    설정에서 되살리는 길(폴더 스캔 `discover_classes`·서버를 켤 때의 `append_config_classes`)은 그 번호의 박스를 되찾아야 한다(함정 12,
    store-6)."""
    from autolabel.ingest import append_config_classes, discover_classes
    from autolabel.store import ClassAdopts

    last = len(CLASSES)
    v = add_image("v.jpg", boxes=[box(CAR)])
    add_odd_box(cfg, v, last + 0.5)
    add_odd_box(cfg, v, "'car'")
    assert store.add_class("oops", adopt=False) == last                    # 실수·글자 번호는 막지 않는다
    s = add_image("s.jpg", boxes=[box(last + 1)])                          # 'vest' 의 이름을 잃은 박스
    for write in (lambda: store.add_class("vest", adopt=False),
                  lambda: store.set_classes([*CLASSES, "oops", "vest"], drop_extra=True, refuse_used=True, adopt=False)):
        with pytest.raises(ClassAdopts) as err:
            write()
        assert err.value.held == {last + 1: 1}
        assert class_rows(store) == [*enumerate([*CLASSES, "oops"])]        # 아무것도 안 썼다
    cfg.raw["classes"] = [*CLASSES, "oops", "vest"]                        # 설정에는 이름이 남아 있다
    assert discover_classes(cfg, store) == [*CLASSES, "oops", "vest"]      # 폴더 스캔 — 되찾는다
    store.set_classes([*CLASSES, "oops"], drop_extra=True)                 # 다시 잃었다(도구의 줄이기)
    assert append_config_classes(cfg, store) == ["vest"]                   # 서버를 켤 때의 맞추기 — 되찾는다
    assert store.get_classes()[last + 1] == "vest" and [b.cls for b in store.get_boxes(s)] == [last + 1]
    add_image("w.jpg", boxes=[box(last + 2)])
    assert store.add_class("helmet") == last + 2                           # add_class 의 기본도 전과 같다(도구의 더하기 — 묻는 것은 화면·API)


def test_store_hands_boxes_over_only_at_the_counts_the_person_saw(store, add_image):
    """adopt 가 {번호: 개수}(409 에서 확인한 수)면 같은 쓰기 트랜잭션 안에서 센 것이 꼭 같을 때만 쓴다 — 늘거나 줄거나 다른 번호면 지금 센
    수로 `ClassAdopts` 이고 아무것도 안 쓴다(2026-12-05 0937f1a 독립 재검증 ce-2 — 전에는 참·거짓 하나라 확인한 뒤 그새 생긴 박스까지
    넘겼다). 그런 박스가 이제 없으면 넘길 것이 없으니 쓴다."""
    from autolabel.store import ClassAdopts

    last = len(CLASSES)
    a = add_image("a.jpg", boxes=[box(last), box(last)])                    # 'vest' 가 받을 번호의 박스 둘
    for adopt in ({}, {last: 1}, {last: 3}, {last: 2, last + 1: 1}, {last + 1: 2}):
        for write in (lambda: store.add_class("vest", adopt=adopt),
                      lambda: store.set_classes([*CLASSES, "vest"], drop_extra=True, refuse_used=True, adopt=adopt)):
            with pytest.raises(ClassAdopts) as err:
                write()
            assert err.value.held == {last: 2}, adopt                       # 지금 센 수 — 화면이 이것으로 다시 묻는다
            assert class_rows(store) == [*enumerate(CLASSES)]               # 아무것도 안 썼다
    assert store.add_class("vest", adopt={last: 2}) == last                  # 본 수 그대로 — 넘긴다
    store.set_classes(CLASSES, drop_extra=True)                              # (도구의 줄이기) 다시 목록 밖
    store.set_classes([*CLASSES, "vest"], drop_extra=True, refuse_used=True, adopt={last: 2})
    assert store.get_classes() == [*CLASSES, "vest"] and [b.cls for b in store.get_boxes(a)] == [last, last]
    store.set_boxes(a, [])                                                   # 그 박스를 고쳤다 — 넘길 것이 없다
    assert store.add_class("helmet", adopt={last + 1: 5}) == last + 1
