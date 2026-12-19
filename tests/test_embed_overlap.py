"""tools/embed_overlap.py — 옛 학습 데이터와 새 데이터가 같은 장소를 찍었는지 임베딩으로 견주는 도구 (2026-11-29).

본다: 지도를 global·grid 로 줄이기(작은 지도도), 그림을 늘리지 않고 배수로 맞추기, 두 세트를 합친 평균을 빼는 정규화, 가장 가까운
짝(제 자신·같은 카메라 빼기), **문턱을 새 데이터 안의 같은 카메라(양성)·다른 카메라(음성)로 재는 것**(AI Hub `ah-*`·자동 카메라
`vid-*` 는 빼고, 그림이 하나뿐인 카메라도 빼고, 모자라면 문턱 없음), 카메라별 집계, 옛 DB 에서 `approved`·`train` 만 고르고 같은
id·이름의 경로를 다른 DB 에서 찾기, 휴지통 빼기, 그리고 가중치 없이 `yolo26n.yaml`(CPU)로 끝까지 — 캐시·짝 목록·요약·시트.
DINOv2 특징은 timm 이 있어야 해 여기서 돌리지 않는다(이 PC 의 `.venv` 에 없다 — 같은 pool·center·calibrate 를 쓴다).
"""

from __future__ import annotations

import csv
import json
import sqlite3
import sys
from pathlib import Path

import numpy as np
import pytest
from PIL import Image

from helpers import ROOT

sys.path.insert(0, str(ROOT / "tools"))
import embed_overlap as eo  # noqa: E402


def unit(v) -> np.ndarray:
    v = np.asarray(v, dtype=np.float32)
    return v / np.linalg.norm(v, axis=-1, keepdims=True)


def test_pool_gives_the_mean_and_a_grid_even_for_small_maps():
    fmap = np.zeros((2, 8, 8), dtype=np.float32)
    fmap[0, :4, :4] = 4.0                                # 왼쪽 위 칸만 켜짐
    g, grid = eo.pool(fmap, grid=2)
    assert g.tolist() == [1.0, 0.0] and grid.shape == (8,)
    assert grid.reshape(4, 2)[:, 0].tolist() == [4.0, 0.0, 0.0, 0.0]   # 칸 순서는 줄·칸
    g, grid = eo.pool(np.ones((3, 1, 2), dtype=np.float32), grid=4)    # 지도가 칸보다 작다
    assert grid.shape == (48,) and np.allclose(grid, 1.0)


def test_fit_never_enlarges_and_keeps_multiples():
    assert eo.fit(Image.new("RGB", (2560, 1440)), 640, 32).size == (640, 352)
    assert eo.fit(Image.new("RGB", (300, 200)), 640, 32).size == (288, 192)    # 키우지 않는다
    assert eo.fit(Image.new("RGB", (1280, 720)), 448, 14).size == (448, 252)


def test_center_removes_the_shared_direction_and_nearest_skips_excluded():
    shared = np.array([10.0, 0, 0, 0])
    a = np.stack([shared + [0, 1, 0, 0], shared + [0, 0, 1, 0]])
    b = np.stack([shared + [0, 0.9, 0.1, 0], shared + [0, 0, 0, 1]])
    raw = unit(a) @ unit(b).T
    assert raw.min() > 0.98                              # 날 것은 다 비슷하다
    ca, cb = eo.center(a, b)
    idx, sim = eo.nearest(ca, cb)
    assert idx.tolist() == [0, 1] or idx[0] == 0         # 첫 줄은 닮은 짝을 찾는다
    assert sim[0] > 0.5
    idx, _ = eo.nearest(ca, cb, exclude=np.array([[True, False], [False, False]]))
    assert idx[0] == 1                                    # 뺀 짝은 고르지 않는다


def cams_and_emb(spread: float):
    """카메라 셋(c1·c2·c3)이 넉 장씩 — 같은 카메라는 가까운 방향, ah·vid·외톨이도 섞는다."""
    rng = np.random.default_rng(0)
    cams, rows = [], []
    for k, cam in enumerate(["c1", "c2", "c3"]):
        base = np.zeros(16)
        base[k] = 1
        for _ in range(4):
            cams.append(cam)
            rows.append(base + rng.normal(0, spread, 16))
    for cam in ("ah-0001", "ah-0001", "vid-01", "vid-01", "lone"):
        cams.append(cam)
        rows.append(rng.normal(0, 1, 16))
    return cams, unit(np.stack(rows))


def test_the_threshold_comes_from_same_and_other_cameras():
    cams, emb = cams_and_emb(0.05)
    cal = eo.calibrate(emb, cams)
    assert cal["n"] == 12 and cal["cameras"] == 3                    # ah-·vid-·한 장뿐인 카메라는 빠진다
    assert cal["separable"] and cal["threshold"] > cal["neg_p99"] and cal["neg_over_threshold"] == 0
    cams, emb = cams_and_emb(3.0)                                    # 같은 카메라도 제각각 — 가를 수 없다
    cal = eo.calibrate(emb, cams)
    assert cal["threshold"] is not None and not cal["separable"]
    assert eo.calibrate(emb[:3], ["c1", "c2", "c3"])["threshold"] is None   # 같은 카메라 둘인 곳이 없다


def test_by_camera_counts_what_crosses_the_threshold():
    query = [{"camera": "a"}, {"camera": "a"}, {"camera": None}]
    ref = [{"source": "seed", "domain": "cctv", "camera": None}, {"source": "virat", "domain": "cctv", "camera": "virat-0500"}]
    rows = eo.by_camera(query, ref, np.array([0, 1, 1]), np.array([0.2, 0.9, 0.5], dtype=np.float32), 0.6)
    assert rows[0] == {"camera": "a", "n": 2, "over": 1, "max": 0.9, "median": 0.55, "nearest_source": "virat",
                       "nearest_domain": "cctv", "nearest_camera": "virat-0500"}
    assert rows[1]["camera"] == "(출처 없음)" and rows[1]["over"] == 0


def make_db(path: Path, rows: list[tuple]) -> None:
    con = sqlite3.connect(path)
    con.execute("CREATE TABLE images (id INTEGER PRIMARY KEY, name TEXT, path TEXT, camera TEXT, status TEXT, split TEXT,"
                " source TEXT, domain TEXT)")
    con.executemany("INSERT INTO images VALUES (?, ?, ?, ?, ?, ?, ?, ?)", rows)
    con.commit()
    con.close()


def picture(path: Path, color) -> str:
    path.parent.mkdir(parents=True, exist_ok=True)
    Image.new("RGB", (192, 108), color).save(path, quality=90)
    return str(path)


def test_anonymize_hides_new_camera_keys_but_keeps_the_public_ones():
    """저장소에 옮길 요약 — 새로 모은 카메라의 키(지명의 줄임말)는 번호로, 이미 git 에 있는 꼴(ah-·vid-·virat-·hw-)과 '(출처 없음)'
    은 그대로 (2026-11-29 사용자 결정 '키를 빼고 push'). 대응을 이어 쓰면 같은 카메라가 같은 번호이고 원본은 그대로다."""
    summary = {"kinds": {
        "grid": {"by_camera": [{"camera": "abc-k-0", "nearest_camera": None},
                               {"camera": "ah-0052", "nearest_camera": "virat-0500"},
                               {"camera": "vid-05", "nearest_camera": "hw-02"},
                               {"camera": "(출처 없음)", "nearest_camera": "xyz-j-1"}]},
        "global": {"by_camera": [{"camera": "xyz-j-1", "nearest_camera": None}, {"camera": "abc-k-0", "nearest_camera": None}]}}}
    before = json.dumps(summary)
    anon, labels = eo.anonymize(summary)
    assert labels == {"abc-k-0": "c01", "xyz-j-1": "c02"} and json.dumps(summary) == before
    assert [(r["camera"], r["nearest_camera"]) for r in anon["kinds"]["grid"]["by_camera"]] == [
        ("c01", None), ("ah-0052", "virat-0500"), ("vid-05", "hw-02"), ("(출처 없음)", "c02")]
    assert [r["camera"] for r in anon["kinds"]["global"]["by_camera"]] == ["c02", "c01"]
    again, more = eo.anonymize({"kinds": {"grid": {"by_camera": [{"camera": "new-k-0", "nearest_camera": None},
                                                                  {"camera": "abc-k-0", "nearest_camera": None}]}}}, labels)
    assert more == {"abc-k-0": "c01", "xyz-j-1": "c02", "new-k-0": "c03"}
    assert [r["camera"] for r in again["kinds"]["grid"]["by_camera"]] == ["c03", "c01"]
    assert "abc-k-0" not in json.dumps(anon) and "xyz-j-1" not in json.dumps(anon)


def test_end_to_end_on_tiny_databases(tmp_path):
    """옛 DB(경로는 노트북 것) + 경로 DB + 새 DB, 가중치 없는 yolo26n.yaml 로 끝까지 — DB 는 바이트 그대로."""
    old, paths, new = tmp_path / "old.db", tmp_path / "paths.db", tmp_path / "new.db"
    p = {i: picture(tmp_path / "old" / f"o{i}.jpg", (20 * i, 100, 200 - 20 * i)) for i in range(1, 6)}
    make_db(old, [(1, "o1.jpg", "E:/x/o1.jpg", None, "approved", "train", "seed", "cctv"),
                  (2, "o2.jpg", "E:/x/o2.jpg", None, "approved", "train", "seed", "cctv"),
                  (3, "o3.jpg", "E:/x/o3.jpg", None, "approved", "val", "seed", "cctv"),        # 학습 아님
                  (4, "o4.jpg", "E:/x/o4.jpg", None, "pending", None, "seed", "cctv"),         # 승인 아님
                  (5, "o5.jpg", "E:/x/o5.jpg", "virat-0500", "approved", "train", "virat", "cctv")])
    make_db(paths, [(i, f"o{i}.jpg", p[i], None, "approved", None, None, None) for i in (1, 3, 4, 5)]
            + [(2, "renamed.jpg", p[2], None, "approved", None, None, None)])                  # 이름이 다르면 뺀다
    q = {i: picture(tmp_path / "new" / f"n{i}.jpg", (60 * i % 255, 50, 90)) for i in range(1, 6)}
    make_db(new, [(1, "n1.jpg", q[1], "c1", "approved", None, "collected", None),
                  (2, "n2.jpg", q[2], "c1", "approved", None, "collected", None),
                  (3, "n3.jpg", q[3], "c2", "pending", None, "collected", None),
                  (4, "n4.jpg", q[4], "c2", "approved", None, "collected", None),
                  (5, "n5.jpg", q[5], "c2", "trashed", None, "collected", None)])
    ref = eo.load_ref(old, paths)
    assert [r["id"] for r in ref] == [1, 5]
    assert [r["id"] for r in eo.load_query(new)] == [1, 2, 3, 4]
    # 새 DB 옆의 등록 파일(--query-db 일 때의 자리) — 등록 안 된 키는 밖으로 보내지 않는 그림이라 ah 시트로 간다(mark_held)
    (tmp_path / "cameras.yaml").write_text("cameras:\n  c1: {kind: cctv, place: 지어낸 곳}\n  c2: {kind: cctv, place: 지어낸 곳}\n",
                                            encoding="utf-8")
    before = {f: f.read_bytes() for f in (old, paths, new)}
    out = tmp_path / "out"
    argv = ["--ref-db", str(old), "--ref-paths-db", str(paths), "--query-db", str(new), "--features", "yolo",
            "--weights", "yolo26n.yaml", "--device", "cpu", "--imgsz", "192", "--out", str(out), "--anon"]
    assert eo.main(argv) == 0
    # 저장소에 옮길 사본 — 카메라 키 대신 번호, 대응은 따로(git 밖에 두는 파일)
    anon = json.loads((out / "summary_yolo.anon.json").read_text(encoding="utf-8"))
    labels = json.loads((out / "camera_labels.json").read_text(encoding="utf-8"))
    assert set(labels) == {"c1", "c2"} and set(labels.values()) == {"c01", "c02"}
    assert {c["camera"] for c in anon["kinds"]["grid"]["by_camera"]} == {"c01", "c02"}
    summary = json.loads((out / "summary_yolo.json").read_text(encoding="utf-8"))
    assert (summary["ref"], summary["query"]) == (2, 4) and set(summary["kinds"]) == {"global", "grid"}
    for kind in ("global", "grid"):
        cal = summary["kinds"][kind]["calibration"]
        assert cal["n"] == 4 and cal["cameras"] == 2 and cal["threshold"] is not None
        assert {c["camera"] for c in summary["kinds"][kind]["by_camera"]} == {"c1", "c2"}
    with open(out / "pairs_yolo.csv", encoding="utf-8", newline="") as fh:
        pairs = list(csv.DictReader(fh))
    assert [int(r["query_id"]) for r in pairs] == [1, 2, 3, 4] and {r["ref_id_grid"] for r in pairs} <= {"1", "5"}
    assert (out / "sheets" / "yolo_grid_cctv_top.jpg").is_file() and not (out / "sheets" / "yolo_grid_ah_top.jpg").exists()
    assert {f: f.read_bytes() for f in before} == before                 # 읽기만 했다
    stamp = (out / "emb_yolo_192.npz").stat().st_mtime_ns
    assert eo.main(argv) == 0 and (out / "emb_yolo_192.npz").stat().st_mtime_ns == stamp   # 다시 돌면 캐시만 쓴다

    # 새 그림이 늘면 캐시를 읽고 닫은 뒤 다시 쓴다(옆 이름에 써서 바꿔 끼움 — 2026-12-01, Gemini 리뷰 묶음 10: 전에는 연 채로 같은
    # 파일에 썼다). 출처만 AI Hub 인 그림(키는 ah- 가 아님)은 AI Hub 시트로 간다(`local_only` — 전에는 키 머리만 봤다)
    new2 = tmp_path / "new2.db"
    make_db(new2, [(1, "n1.jpg", q[1], "c1", "approved", None, "collected", None),
                   (2, "n2.jpg", q[2], "c1", "approved", None, "collected", None),
                   (3, "n3.jpg", q[3], "c2", "pending", None, "collected", None),
                   (4, "n4.jpg", q[4], "c2", "approved", None, "collected", None),
                   (6, "m6.jpg", picture(tmp_path / "new" / "m6.jpg", (5, 200, 5)), "c3", "pending", None, "aihub_mv", "cctv")])
    argv2 = [*argv[:5], str(new2), *argv[6:]]
    assert eo.main(argv2) == 0
    assert (out / "emb_yolo_192.npz").stat().st_mtime_ns != stamp
    assert not list(out.glob("*.tmp"))
    assert (out / "sheets" / "yolo_grid_ah_top.jpg").is_file()
    with np.load(out / "emb_yolo_192.npz", allow_pickle=False) as z:
        assert len(z["keys"]) == 7                                          # 기준 2 + 새 4 + 1


def test_sheet_part_follows_the_local_only_rule():
    """시트를 가르는 규칙은 밖으로 보내지 않는 규칙과 같다 — 출처 aihub_pm·aihub_mv 이거나 키가 ah- 로 시작."""
    assert eo.sheet_part({"source": "aihub_mv", "camera": "c3"}) == "ah"
    assert eo.sheet_part({"source": "aihub_pm", "camera": None}) == "ah"
    assert eo.sheet_part({"source": "collected", "camera": "ah-101"}) == "ah"
    assert eo.sheet_part({"source": "collected", "camera": "hw-01"}) == "cctv"
    assert eo.sheet_part({"camera": None}) == "cctv"


def test_its_and_unregistered_pictures_of_the_new_data_go_to_the_held_sheet(tmp_path):
    """새 데이터의 그림은 `held_rule` 로 가른다 — ITS 영상으로 자동 등록한 카메라(장소에 ITS 받기 도구의 파일 이름)와 등록 파일에 없는
    키의 그림도 Claude 가 열지 않는 ah 시트로(4차 리뷰: 전에는 `local_only` 만 봐 cctv 시트에 들었다). 등록한 보통 카메라는 cctv.
    카메라 번호는 지어낸 999… 다."""
    reg = tmp_path / "cameras.yaml"
    reg.write_text("cameras:\n  cam-a: {kind: cctv, place: 지어낸 곳}\n"
                   "  vid-01: {kind: cctv, place: '모름 — 영상 its-999009_20261219_101500.mp4'}\n", encoding="utf-8")
    items = [{"source": "collected", "camera": "cam-a"}, {"source": "collected", "camera": "vid-01"},
             {"source": "collected", "camera": "cam-z"}, {"source": "seed", "camera": None}]
    eo.mark_held(items, reg)
    assert [eo.sheet_part(it) for it in items] == ["cctv", "ah", "ah", "cctv"]
    assert eo.pair_part(items[0], items[3]) == "cctv" and eo.pair_part(items[0], items[1]) == "ah"


def test_a_db_path_with_a_hash_is_opened_read_only(tmp_path):
    """경로에 `#` 가 든 DB 도 읽기 전용으로 연다 (2026-12-01, Gemini 리뷰 묶음 10) — `file:{as_posix()}` 로 붙이던 때는 `#` 뒤가 URI
    조각으로 잘려 `mode=ro` 가 빠지고, 잘린 이름(`dir`)의 빈 DB 를 새로 만들어 열었다."""
    db = tmp_path / "dir#1" / "test.db"
    db.parent.mkdir()
    make_db(db, [(1, "a.jpg", "x/a.jpg", "c1", "approved", None, "collected", None)])
    raw = db.read_bytes()
    assert [r["name"] for r in eo.ro_rows(db, "SELECT name FROM images")] == ["a.jpg"]
    assert not (tmp_path / "dir").exists() and db.read_bytes() == raw
    assert sorted(p.name for p in db.parent.iterdir()) == ["test.db"]     # -wal·-shm 도 없다


def test_a_live_wal_database_is_read_with_its_recent_commits(tmp_path):
    """검수 서버가 켜져 있으면 최근 커밋이 아직 `-wal` 에만 있다 — `immutable=1` 은 본 파일만 읽어 그것을 놓쳤다 (2026-12-01, 리뷰).
    옆에 `-wal` 이 있으면 `mode=ro` 로 WAL 까지 읽는다. 쓰는 연결을 열어 둔 채(자동 체크포인트 끔) 견준다."""
    db = tmp_path / "live.db"
    w = sqlite3.connect(db)
    try:
        w.execute("PRAGMA journal_mode=WAL")
        w.execute("PRAGMA wal_autocheckpoint=0")
        w.execute("CREATE TABLE images (id INTEGER PRIMARY KEY, name TEXT)")
        w.commit()
        w.execute("PRAGMA wal_checkpoint(TRUNCATE)")                      # 표까지는 본 파일에
        w.executemany("INSERT INTO images VALUES (?, ?)", [(1, "a.jpg"), (2, "b.jpg")])
        w.commit()                                                          # 이 두 줄은 -wal 에만
        assert (tmp_path / "live.db-wal").stat().st_size > 0
        assert [r["name"] for r in eo.ro_rows(db, "SELECT name FROM images ORDER BY id")] == ["a.jpg", "b.jpg"]
        old = sqlite3.connect(db.resolve().as_uri() + "?mode=ro&immutable=1", uri=True)
        try:                                                                # 대조 — 전의 열기는 두 줄을 못 봤다
            assert old.execute("SELECT count(*) FROM images").fetchone()[0] == 0
        finally:
            old.close()
    finally:
        w.close()


def test_a_failed_wal_read_closes_its_connection(tmp_path, monkeypatch):
    """옆에 `-wal` 이 있어 WAL 까지 읽으려다 실패하면 그 연결을 닫고 본 파일만 읽는다 (2026-12-09 Gemini 묶음 15 P2-11) — 전에는 실패한
    연결을 쥔 채 두어 Windows 에서 그 DB 를 옮기거나 지울 수 없었다."""
    db = tmp_path / "x.db"
    make_db(db, [(1, "a.jpg", "x/a.jpg", "c1", "approved", None, "collected", None)])
    (tmp_path / "x.db-wal").write_bytes(b"")
    real = sqlite3.connect
    opened = []

    class Fails:                                   # WAL 까지 읽는 연결 — 첫 읽기에서 실패한다
        closed = False

        def execute(self, *a):
            raise sqlite3.OperationalError("unable to open database file")

        def close(self):
            self.closed = True

    def connect(database, *a, **kw):
        if "immutable" in str(database):
            return real(database, *a, **kw)
        opened.append(Fails())
        return opened[-1]

    monkeypatch.setattr(eo.sqlite3, "connect", connect)
    assert [r["name"] for r in eo.ro_rows(db, "SELECT name FROM images")] == ["a.jpg"]
    assert len(opened) == 1 and opened[0].closed


def test_the_cache_is_not_reused_for_another_model(tmp_path, monkeypatch):
    """캐시 이름은 특징 종류·긴 변뿐이라 `--weights` 를 바꿔도 옛 모델의 임베딩을 그대로 썼다 (2026-12-01, 리뷰). 모델(가중치 파일이면
    자리·크기·수정 시각)을 캐시에 적고, 다르거나 적혀 있지 않으면 버린다."""
    from types import SimpleNamespace

    calls = []

    def fake_maps(paths, weights, imgsz, device):
        calls.append((weights, len(paths)))
        for _ in paths:
            yield np.ones((4, 8, 8), dtype=np.float32) * (1 + len(calls))

    monkeypatch.setattr(eo, "yolo_maps", fake_maps)
    items = [{"key": f"q:{i}", "path": picture(tmp_path / "img" / f"{i}.jpg", (10 * i, 0, 0))} for i in range(3)]
    wa, wb = tmp_path / "a.pt", tmp_path / "b.pt"
    wa.write_bytes(b"a")
    wb.write_bytes(b"bb")
    cache = tmp_path / "emb_yolo_640.npz"
    args = lambda w: SimpleNamespace(weights=str(w), dino=eo.DINO, imgsz=640, device="cpu")  # noqa: E731
    eo.embed_all(items, "yolo", args(wa), cache)
    eo.embed_all(items, "yolo", args(wa), cache)                            # 같은 모델 — 캐시만
    got = eo.embed_all(items, "yolo", args(wb), cache)                      # 다른 가중치 — 다시 만든다
    assert calls == [(str(wa), 3), (str(wb), 3)]
    assert float(got["q:0"]["global"][0]) == 3.0                            # 둘째 모델의 값
    with np.load(cache, allow_pickle=False) as z:
        assert str(z["model"]) == eo.model_id("yolo", args(wb))
    # 모델이 적혀 있지 않은 옛 캐시도 버린다
    with open(cache, "wb") as fh:
        np.savez(fh, keys=np.array(["q:0"]), stamps=np.array(["x"]), **{"global": np.ones((1, 4)), "grid": np.ones((1, 64))})
    eo.embed_all(items, "yolo", args(wb), cache)
    assert calls[-1] == (str(wb), 3)


def test_a_pair_goes_to_the_ai_hub_sheet_when_either_picture_is_ai_hub():
    """시트 한 줄에는 새 그림과 옛 학습 그림이 함께 그려진다 — 오른쪽만 AI Hub 여도 ah 시트로 (2026-12-01, 리뷰)."""
    cctv, ah_src, ah_key = {"source": "collected", "camera": "hw-01"}, {"source": "aihub_mv", "camera": "c3"}, \
        {"source": "seed", "camera": "ah-0005"}
    assert eo.pair_part(cctv, cctv) == "cctv"
    assert eo.pair_part(cctv, ah_src) == "ah" and eo.pair_part(cctv, ah_key) == "ah" and eo.pair_part(ah_src, cctv) == "ah"


def test_each_sheet_row_shows_both_similarities_of_its_own_pair(tmp_path, monkeypatch):
    """한 줄의 global·grid 유사도는 그 줄의 짝(새 그림 i · 그 특징이 고른 옛 그림 j)의 것이다 (2026-12-01, 리뷰) — 전에는 다른 특징의
    수치를 그 특징이 고른 **다른** 옛 그림과의 유사도로 적었다. 임베딩은 정해 둔 난수, 시트는 받은 줄만 적는 대역으로."""
    rng = np.random.default_rng(3)
    old, paths, new = tmp_path / "old.db", tmp_path / "paths.db", tmp_path / "new.db"
    n_ref, n_q = 12, 8
    p = {i: picture(tmp_path / "old" / f"o{i}.jpg", (i, 0, 0)) for i in range(1, n_ref + 1)}
    make_db(old, [(i, f"o{i}.jpg", "x", None, "approved", "train", "seed", "cctv") for i in p])
    make_db(paths, [(i, f"o{i}.jpg", p[i], None, "approved", None, None, None) for i in p])
    q = {i: picture(tmp_path / "new" / f"n{i}.jpg", (0, i, 0)) for i in range(1, n_q + 1)}
    make_db(new, [(i, f"n{i}.jpg", q[i], f"c{i % 2}", "approved", None, "collected", None) for i in q])
    vecs = {f"ref:{i}": {"global": rng.normal(size=6), "grid": rng.normal(size=6)} for i in p}
    vecs.update({f"q:{i}": {"global": rng.normal(size=6), "grid": rng.normal(size=6)} for i in q})
    monkeypatch.setattr(eo, "embed_all", lambda items, *a, **k: {it["key"]: vecs[it["key"]] for it in items})
    rows = []
    monkeypatch.setattr(eo, "sheet", lambda pairs, title, path, **k: rows.extend((title, pr) for pr in pairs))
    argv = ["--ref-db", str(old), "--ref-paths-db", str(paths), "--query-db", str(new), "--features", "yolo",
            "--weights", "unused", "--device", "cpu", "--out", str(tmp_path / "out")]
    assert eo.main(argv) == 0
    ref_keys, q_keys = [f"ref:{i}" for i in p], [f"q:{i}" for i in q]
    cen = {k: eo.center(np.stack([vecs[x][k] for x in ref_keys]), np.stack([vecs[x][k] for x in q_keys]))
           for k in ("global", "grid")}
    nearest = {k: eo.nearest(cen[k][1], cen[k][0])[0] for k in ("global", "grid")}
    assert any(nearest["global"][i] != nearest["grid"][i] for i in range(n_q))   # 두 특징이 다른 옛 그림을 고르는 줄이 있다
    assert len(rows) == 2 * n_q
    for title, (qq, rr, s_glob, s_grid) in rows:
        i, j = q_keys.index(f"q:{qq['id']}"), ref_keys.index(f"ref:{rr['id']}")
        assert s_glob == pytest.approx(float(cen["global"][1][i] @ cen["global"][0][j]))
        assert s_grid == pytest.approx(float(cen["grid"][1][i] @ cen["grid"][0][j]))


def test_main_stops_when_there_is_nothing_to_compare(tmp_path, capsys):
    """기준이나 새 데이터 가운데 파일이 있는 이미지가 없으면 임베딩 전에 알리고 멈춘다(종료 코드 1, 출력 폴더의 시트 없음)."""
    old, paths, new = tmp_path / "old.db", tmp_path / "paths.db", tmp_path / "new.db"
    o = picture(tmp_path / "old" / "o1.jpg", (10, 10, 10))
    make_db(old, [(1, "o1.jpg", "E:/x/o1.jpg", None, "approved", "train", "seed", "cctv")])
    make_db(paths, [(1, "o1.jpg", o, None, "approved", None, None, None)])
    make_db(new, [(1, "gone.jpg", str(tmp_path / "gone.jpg"), "c1", "approved", None, "collected", None)])
    argv = ["--ref-db", str(old), "--ref-paths-db", str(paths), "--query-db", str(new), "--features", "yolo",
            "--weights", "yolo26n.yaml", "--device", "cpu", "--out", str(tmp_path / "out")]
    assert eo.main(argv) == 1
    assert "새 데이터" in capsys.readouterr().err
    assert not list((tmp_path / "out").glob("*.npz"))
