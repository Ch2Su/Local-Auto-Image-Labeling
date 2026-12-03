"""클래스 칸 — 잘못 더한 빈 클래스 지우기와 가려진 박스 빼고 세기 (2026-12-03 사용자 요청).

사용자 요청: '클래스 추가는 있는데 잘못 추가했을 경우 빈 클래스 삭제 기능이 있었으면 좋겠습니다. 가릴 영역에 가려진 박스는 현재 클래스
표시에서 뺐으면 좋겠습니다.'

- **세기**: `store.class_box_counts` 가 가릴 영역이 반 이상 덮은 박스(`masks.drops` — 학습 라벨에서 빠지는 박스)를 total·상태별 수에서
  빼고 `masked` 로 따로 센다. 영역이 있는 이미지의 판정은 (편집 버전, updated_at) 으로 캐시한다 — 다른 Store(서버와 도구는 따로 연다)가
  바꿔도 트리거가 편집 버전을 올리니 따라와야 한다. `drop_masked=False` 는 전부(지워도 되는지 볼 때).
- **지우기**: 맨 끝 클래스만, 박스가 하나도 없을 때만(휴지통·가려진 박스 포함), 설정 파일의 classes·class_map 이 가리키는 클래스는 아니고,
  작업이 돌지 않을 때만. 이름이 지금 목록과 다르면(다른 탭이 바꿈) 409. 지운 뒤 classes.txt 를 다시 쓴다.
"""

from __future__ import annotations

import pytest

from helpers import CLASSES, box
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


def test_remove_class_refused_while_a_job_runs(client, store, monkeypatch):
    from autolabel import jobs as jobs_mod

    store.set_classes([*CLASSES, "oops"])
    monkeypatch.setattr(jobs_mod.JobManager, "busy", property(lambda self: True))
    r = client.post("/api/classes/remove", json={"index": len(CLASSES), "name": "oops"})
    assert r.status_code == 409
    assert store.get_classes() == [*CLASSES, "oops"]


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
