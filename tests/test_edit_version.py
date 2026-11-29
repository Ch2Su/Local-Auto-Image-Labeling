"""편집 버전 `images.rev` (store 스키마 3, 2026-11-29 — GPT-6.2 Astra 리뷰 1·2번).

라벨·상태가 바뀔 때마다 DB 트리거가 1씩 올린다. updated_at(초 단위)으로는 같은 초의 두 수정을 못 가렸다. 지키는 것:
- **두 탭의 자동 저장** — 같은 이미지를 연 두 탭이 서로 다른 박스를 저장하면, 먼저 저장한 쪽이 이기고 나중 쪽은 409(아무것도 안
  씀, 지금 버전을 알려 준다). 전에는 둘 다 200 이고 나중 탭의 박스만 남았다. 같은 초 안의 두 저장도 갈린다. 버전을 안 보내는 옛
  화면·도구는 전처럼 덮는다. 화면 쪽(그린 것을 남기고 묻기)은 `tests/test_js_conflict.py`.
- **자동 라벨링** — 대상을 고르는 것과 '시작 때 본 값' 을 뜨는 것이 한 읽기다(`store.predict_snapshot`). 전에는 작업 배치의 대상
  id 를 먼저 고르고 실행이 행을 다시 읽어, 그 사이 승인한 이미지를 빈 예측으로 덮고 검수 대기로 돌렸다. 고른 뒤에 사람이 바꾼
  이미지(같은 초의 박스 수정 포함)는 덮지 않는다 — 전체 미라벨·검수 대기 포함·작업 배치 세 길 모두.

모델은 가짜다(검출 없음 — Astra 가 재현한 '빈 검출 결과'). 서버의 작업은 `AutoLabeler._load` 만 갈아 진짜 run 을 돌린다.
"""

from __future__ import annotations

import threading
from pathlib import Path
from types import SimpleNamespace

import pytest

from helpers import box, keys

torch = pytest.importorskip("torch")
results = pytest.importorskip("ultralytics.engine.results")

from autolabel import store as store_mod  # noqa: E402
from autolabel.predictor import AutoLabeler  # noqa: E402
from helpers import CLASSES  # noqa: E402

ORIGIN = "http://127.0.0.1:7860"
ONE = {"cls": 2, "cx": 0.25, "cy": 0.5, "w": 0.2, "h": 0.2}
TWO = {**ONE, "cx": 0.75}


class EmptyModel:
    """아무것도 못 찾는 모델 — 덮으면 박스가 사라지는 것이 바로 보인다."""

    names = dict(enumerate(CLASSES))

    def __init__(self, on_predict=None):
        self.on_predict = on_predict

    def predict(self, source=None, **kw):
        if self.on_predict:
            self.on_predict()
        return [SimpleNamespace(boxes=results.Boxes(torch.zeros((0, 6)), orig_shape=(100, 100)))]


@pytest.fixture
def client(cfg, store):
    from fastapi.testclient import TestClient

    from autolabel.server import create_app

    app = create_app(cfg, label="시험", bind_host="127.0.0.1")
    with TestClient(app, base_url=ORIGIN) as c:
        yield c


@pytest.fixture
def same_second(monkeypatch):
    """store 의 '지금' 을 한 값으로 묶는다 — 모든 저장이 같은 updated_at 을 쓴다(같은 초)."""
    monkeypatch.setattr(store_mod, "_now", lambda: "2026-11-29T12:00:00+00:00")


def image_on_disk(cfg, store, name: str, status: str, boxes=()) -> int:
    path = cfg.unlabeled / "cam-1" / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(b"x")                  # run 은 파일이 있는지만 본다 — 읽는 것은 가짜 모델이다
    store.ingest_batch([{"path": str(path), "source": "collected", "width": 100, "height": 100, "status": status,
                         "boxes": list(boxes), "camera": "cam-1"}])
    with store.connect() as con:
        return int(con.execute("SELECT id FROM images WHERE path=?", (str(path),)).fetchone()[0])


# ───────────────────────────── 두 탭의 자동 저장 ─────────────────────────────

def test_two_tabs_saving_the_same_image_the_later_one_gets_409(client, store, add_image, same_second):
    i = add_image("a.jpg", status="pending", boxes=[box()])
    seen = client.get(f"/api/images/{i}").json()["rev"]            # 두 탭이 같은 버전을 보고 있다
    a = client.put(f"/api/images/{i}/boxes", json={"boxes": [ONE], "rev": seen})
    assert a.status_code == 200 and a.json()["rev"] != seen
    b = client.put(f"/api/images/{i}/boxes", json={"boxes": [TWO], "rev": seen})
    assert b.status_code == 409 and b.json()["conflict"] is True and b.json()["rev"] == a.json()["rev"]
    assert "그린 것은 화면에 남아" in b.json()["detail"] and b.headers["cache-control"] == "no-store"
    assert [round(x.cx, 4) for x in store.get_boxes(i)] == [0.25]            # 먼저 저장한 탭의 박스 그대로
    assert len(store.box_history(i)) == 1                                   # 409 는 이력도 안 남긴다
    # 같은 초에 이어서 저장 — 앞 저장이 준 버전으로는 되고, 그 저장 뒤에는 그 버전이 낡는다
    c = client.put(f"/api/images/{i}/boxes", json={"boxes": [ONE, TWO], "rev": a.json()["rev"]})
    assert c.status_code == 200 and c.json()["rev"] != a.json()["rev"]
    assert client.put(f"/api/images/{i}/boxes", json={"boxes": [ONE], "rev": a.json()["rev"]}).status_code == 409
    # 사람이 '내 것으로 덮기' 를 고르면 409 가 알려 준 버전으로 다시 보낸다
    d = client.put(f"/api/images/{i}/boxes", json={"boxes": [TWO], "rev": c.json()["rev"]})
    assert d.status_code == 200 and [round(x.cx, 4) for x in store.get_boxes(i)] == [0.75]


def test_status_change_and_mask_only_save_also_move_the_version(client, store, add_image, same_second):
    """상태만 바꾼 것(다른 탭의 승인)·영역만 바꾼 저장도 버전을 올린다 — 낡은 버전의 박스 저장은 409."""
    i = add_image("a.jpg", status="pending", boxes=[box()])
    seen = client.get(f"/api/images/{i}").json()["rev"]
    assert client.post(f"/api/images/{i}/status", json={"status": "approved"}).status_code == 200
    assert client.put(f"/api/images/{i}/boxes", json={"boxes": [ONE], "rev": seen}).status_code == 409
    seen = client.get(f"/api/images/{i}").json()["rev"]
    store.set_masks(i, [(0.0, 0.0, 0.1, 0.1)])
    assert client.put(f"/api/images/{i}/boxes", json={"boxes": [ONE], "rev": seen}).status_code == 409


def test_a_save_without_a_version_still_overwrites(client, store, add_image):
    """버전을 안 보내는 옛 화면·도구(auto_capture 등)는 전처럼 덮는다 — 응답의 rev 로 다음부터 견줄 수 있다."""
    i = add_image("a.jpg", status="pending", boxes=[box()])
    r = client.put(f"/api/images/{i}/boxes", json={"boxes": [ONE]})
    assert r.status_code == 200 and r.json()["rev"] == client.get(f"/api/images/{i}").json()["rev"]


def test_restore_returns_the_version_to_save_with(client, store, add_image):
    i = add_image("a.jpg", status="pending", boxes=[box()])
    seen = client.get(f"/api/images/{i}").json()["rev"]
    saved = client.put(f"/api/images/{i}/boxes", json={"boxes": [ONE], "rev": seen}).json()
    (entry,) = store.box_history(i)
    back = client.post(f"/api/images/{i}/history/{entry['id']}/restore", json={"which": "before"}).json()
    assert back["rev"] != saved["rev"] and back["rev"] == client.get(f"/api/images/{i}").json()["rev"]
    assert client.put(f"/api/images/{i}/boxes", json={"boxes": [TWO], "rev": back["rev"]}).status_code == 200


def test_store_refuses_a_stale_version_without_writing(store, add_image, same_second):
    i = add_image("a.jpg", status="pending", boxes=[box()])
    rev = store.get_image(i)["rev"]
    _, _, new = store.set_boxes_rev(i, [box(cx=0.3)], expect_rev=rev)
    with pytest.raises(store_mod.EditConflict) as err:
        store.set_boxes_rev(i, [box(cx=0.7)], expect_rev=rev)
    assert err.value.rev == new and keys(store.get_boxes(i)) == keys([box(cx=0.3)])


# ───────────────────────────── 자동 라벨링 ─────────────────────────────

def approve_right_after_pick(monkeypatch, store, image_id: int, boxes) -> None:
    """대상을 고른 바로 뒤에 사람이 박스를 고치고 승인한다 — 고치기 전 코드의 고르기(work_batch_image_ids·list_images)든 지금의
    predict_snapshot 이든, 고른 값을 돌려주기 직전에 끼어든다(한 번만)."""
    done = []

    def wrap(name):
        real = getattr(store_mod.Store, name, None)
        if real is None:
            return

        def picked(self, *a, **kw):
            out = real(self, *a, **kw)
            if not done:
                done.append(1)
                self.set_boxes(image_id, boxes, source="ui")
                self.set_status(image_id, "approved")
            return out

        monkeypatch.setattr(store_mod.Store, name, picked)

    for name in ("predict_snapshot", "work_batch_image_ids"):
        wrap(name)


def wait_job(client, job: dict) -> dict:
    for _ in range(3000):
        got = client.get(f"/api/jobs/{job['id']}").json()
        if got["status"] != "running":
            return got
        threading.Event().wait(0.02)
    raise AssertionError("작업이 끝나지 않았습니다")


@pytest.mark.parametrize("body", [{"work_batch": "?"}, {"work_batch": "?", "include_pending": True}])
def test_an_image_approved_after_the_batch_was_picked_is_not_overwritten(client, cfg, store, monkeypatch, body):
    """Astra 재현 그대로 — 작업 배치의 자동 라벨링이 대상을 고른 뒤 사람이 승인했다. 빈 검출로 덮이면 박스가 사라지고 검수
    대기로 돌아간다. 이제는 그대로 두고 '건너뜀' 으로 센다."""
    monkeypatch.setattr(AutoLabeler, "_load", lambda self: EmptyModel())
    wb = store.create_work_batch("manual")
    i = image_on_disk(cfg, store, "a.jpg", "unlabeled")
    other = image_on_disk(cfg, store, "b.jpg", "unlabeled")
    store.set_work_batch([i, other], wb)
    approve_right_after_pick(monkeypatch, store, i, [box(cx=0.3)])
    job = wait_job(client, client.post("/api/jobs/predict", json={**body, "work_batch": wb}).json())
    assert job["status"] == "done", job
    assert job["result"]["skipped_changed"] == 1 and job["result"]["processed"] == 1
    assert store.get_image(i)["status"] == "approved" and keys(store.get_boxes(i)) == keys([box(cx=0.3)])
    assert store.get_image(other)["status"] == "pending"                    # 다른 장은 그대로 돈다


@pytest.mark.parametrize("statuses", [None, ("unlabeled", "pending")])
def test_all_unlabeled_and_with_pending_paths_keep_the_picked_state(cfg, store, monkeypatch, statuses):
    """배치 없는 두 길(전체 미라벨 · 검수 대기 포함)도 같다 — 고른 뒤 승인한 이미지는 덮지 않는다."""
    i = image_on_disk(cfg, store, "a.jpg", "unlabeled")
    approve_right_after_pick(monkeypatch, store, i, [box(cx=0.3)])
    labeler = AutoLabeler(cfg, store)
    labeler._model = EmptyModel()
    report = labeler.run(statuses=statuses)
    assert report.targets == 1 and report.skipped_changed == 1 and report.processed == 0
    assert store.get_image(i)["status"] == "approved" and keys(store.get_boxes(i)) == keys([box(cx=0.3)])


def test_a_same_second_box_edit_during_inference_is_not_overwritten(cfg, store, same_second):
    """검수 대기까지 다시 돌리는 중 — 추론하는 사이 같은 초에 사람이 박스를 고쳤다(상태는 그대로 pending). updated_at 으로는
    시작 때와 같아 보여 빈 예측으로 덮였다. 편집 버전은 달라 덮지 않는다."""
    i = image_on_disk(cfg, store, "a.jpg", "pending", boxes=[box()])
    labeler = AutoLabeler(cfg, store)
    labeler._model = EmptyModel(on_predict=lambda: store.set_boxes(i, [box(cx=0.3), box(cx=0.7)], source="ui"))
    report = labeler.run(statuses=("unlabeled", "pending"))
    assert report.skipped_changed == 1 and store.get_image(i)["status"] == "pending"
    assert keys(store.get_boxes(i)) == keys([box(cx=0.3), box(cx=0.7)])


def test_an_untouched_image_is_still_labeled_and_an_empty_batch_runs_nothing(cfg, store):
    """아무도 안 건드렸으면 전처럼 예측으로 바꾸고 검수 대기로. 미라벨이 없는 배치는 다른 배치·배치 없는 이미지를 돌리지 않는다."""
    i = image_on_disk(cfg, store, "a.jpg", "unlabeled")
    loose = image_on_disk(cfg, store, "b.jpg", "unlabeled")
    wb = store.create_work_batch("manual")
    store.set_work_batch([i], wb)
    labeler = AutoLabeler(cfg, store)
    labeler._model = EmptyModel()
    report = labeler.run(statuses=("unlabeled",), work_batch=wb)
    assert (report.targets, report.processed) == (1, 1) and store.get_image(i)["status"] == "pending"
    empty = store.create_work_batch("manual")
    store.set_work_batch([image_on_disk(cfg, store, "c.jpg", "approved", boxes=[box()])], empty)
    report = labeler.run(statuses=("unlabeled",), work_batch=empty)
    assert report.targets == 0 and store.get_image(loose)["status"] == "unlabeled"
    assert Path(store.get_image(loose)["path"]).exists()


# ───────────── Gemini 리뷰 (2026-11-29) #8c·#9 ─────────────

def test_restore_with_a_stale_version_is_refused(client, store, add_image):
    """변경 내역 되돌리기도 화면이 본 버전과 견준다(#8c) — 전에는 다른 탭이 고친 것을 409 없이 덮었다."""
    i = add_image("a.jpg", status="pending", boxes=[box()])
    seen = client.get(f"/api/images/{i}").json()["rev"]
    mine = client.put(f"/api/images/{i}/boxes", json={"boxes": [ONE], "rev": seen}).json()
    (entry,) = store.box_history(i)
    other = client.put(f"/api/images/{i}/boxes", json={"boxes": [TWO], "rev": mine["rev"]}).json()   # 다른 탭
    r = client.post(f"/api/images/{i}/history/{entry['id']}/restore", json={"which": "before", "rev": mine["rev"]})
    assert r.status_code == 409 and r.json()["rev"] == other["rev"]
    assert [round(x.cx, 4) for x in store.get_boxes(i)] == [0.75]              # 다른 탭의 것 그대로
    ok = client.post(f"/api/images/{i}/history/{entry['id']}/restore", json={"which": "before", "rev": other["rev"]})
    assert ok.status_code == 200


def test_saving_or_changing_status_of_an_image_deleted_meanwhile_is_404(client, store, add_image, monkeypatch):
    """서버가 '있다' 고 본 뒤 쓰기 전에 지워진 이미지(휴지통 비우기·prune) (#9) — 전에는 박스 저장이 FOREIGN KEY 500, 상태는
    '200, rev 0' 으로 성공한 척했다."""
    i = add_image("a.jpg", status="pending", boxes=[box()])
    seen = store.get_image(i)
    store.delete_images([i])
    monkeypatch.setattr(store, "get_image", lambda image_id: dict(seen))       # 확인은 지나갔다
    assert client.put(f"/api/images/{i}/boxes", json={"boxes": [ONE]}).status_code == 404
    assert client.put(f"/api/images/{i}/boxes", json={"boxes": []}).status_code == 404
    assert client.post(f"/api/images/{i}/status", json={"status": "approved"}).status_code == 404
    with pytest.raises(LookupError):
        store.set_status(i, "approved")


def test_same_place_bulk_change_checks_the_boxes_it_found(store, add_image):
    """같은 자리 일괄 수정은 찾을 때 본 박스 값을 적용하는 트랜잭션에서 다시 본다(#9) — 박스 행 id 는 AUTOINCREMENT 가 아니라, 그
    사이 그 박스를 지우고 새로 그리면 같은 id 가 다른 물체에 붙었다. 다르면 아무것도 안 바꾼다."""
    i = add_image("a.jpg", status="approved", boxes=[box(cls=2, cx=0.3)])
    j = add_image("b.jpg", status="approved", boxes=[box(cls=2, cx=0.6)])
    with store.connect() as con:
        bi, bj = (int(con.execute("SELECT id FROM boxes WHERE image_id=?", (k,)).fetchone()[0]) for k in (i, j))
        found = {r["id"]: (int(r["cls"]), r["cx"], r["cy"], r["w"], r["h"])
                 for r in con.execute("SELECT * FROM boxes WHERE id IN (?, ?)", (bi, bj))}
    store.set_boxes(j, [box(cls=0, cx=0.9)])                                   # 그 사이 j 의 박스를 바꿨다
    with store.connect() as con:                                               # 같은 행 id 가 새 박스에 붙은 꼴로 만든다
        con.execute("UPDATE boxes SET id=? WHERE image_id=?", (bj, j))
    with pytest.raises(store_mod.BulkChanged):
        store.set_class_bulk({i: [bi], j: [bj]}, 5, batch="t", expect=found)
    assert [b.cls for b in store.get_boxes(i)] == [2] and [b.cls for b in store.get_boxes(j)] == [0]
    assert store.set_class_bulk({i: [bi]}, 5, batch="t2", expect={bi: found[bi]}) == 1
    assert [b.cls for b in store.get_boxes(i)] == [5]


def test_tool_writes_compare_the_edit_version_too(store, add_image, same_second):
    """도구가 쓰는 길(set_masks — mask_images, replace_file — crop_images·import_virat)도 (상태, 편집 버전) 을 견준다 (2026-11-29,
    Gemini 리뷰 #10). 같은 초에 검수 화면이 고친 장을 updated_at 으로는 못 가려 덮었다. 옛 꼴(updated_at 문자열)도 받는다."""
    i = add_image("a.jpg", status="pending", boxes=[box()])
    seen = store.get_image(i)
    store.set_boxes(i, [box(cx=0.3)])                                          # 같은 초에 사람이 고쳤다
    assert store.get_image(i)["updated_at"] == seen["updated_at"]
    assert store.set_masks(i, [(0.0, 0.0, 0.1, 0.1)], expect=(seen["status"], seen["rev"])) is False
    assert store.get_masks(i) == [] and keys(store.get_boxes(i)) == keys([box(cx=0.3)])
    now = store.get_image(i)
    assert store.set_masks(i, [(0.0, 0.0, 0.1, 0.1)], expect=(now["status"], now["rev"])) is True
    assert store.replace_file(i, now["path"], 10, 10, [box()], expect=(now["status"], now["rev"]),
                              uncertainty=0.1, model_version="m", masks=[(0.0, 0.0, 0.1, 0.1)]) is False   # 영역을 넣어 버전이 올랐다
