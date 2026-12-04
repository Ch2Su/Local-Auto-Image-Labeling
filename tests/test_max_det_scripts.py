"""max_det 측정 스크립트(`runs/max_det_1203/` — 2026-12-03, docs/experiments.md '군중 장면의 박스 한도')의 2026-12-04 코드 리뷰 두 곳.

- `tile_vs_plain.py` 는 DB 사본의 검수 대기(pending)를 전부 결과에 담았다 — 예측은 미라벨만 도니, 원래 있던 검수 대기의 옛 박스가 두
  모드에 똑같이 들어가 박스 수·클래스별 수·'max_det 닿은 장' 을 부풀렸다(12-03 측정의 두 사본에는 원래 검수 대기가 0장이라 기록된
  수치는 그대로다). 이제 돌기 전에 미라벨이던 장만 담는다.
- `compare.py` 의 '짝 지은 박스' 는 늘 0 으로 찍혔다(`sum(1 for _ in range(0))`).
- 다시 리뷰(같은 날): `tile_vs_plain.py` 가 한도를 `cfg.get("predict.max_det")` 로 적어 설정에 그 키가 없으면 null 이 남았고(실제로는
  `Config.max_det` 의 기본값으로 돈다), `compare.py` 는 null 이면 TypeError, 키가 없으면 옛 기본값 100 으로 '한도에 닿은 장' 을 셌다.

모델은 대역(`FakeLabeler` — 미라벨을 검수 대기로 바꾸고 박스를 넣는다), 설정은 임시 폴더만 가리키는 `cfg` 다(실제 DB 를 읽지 않게
스크립트의 `Config.load` 를 간다). compare.py 는 모듈 맨 위에서 도는 스크립트라 따로 띄운다.
"""

from __future__ import annotations

import importlib.util
import json
import os
import re
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace

from helpers import box

ROOT = Path(__file__).resolve().parents[1]
SCRIPTS = ROOT / "runs" / "max_det_1203"


def load(name: str):
    spec = importlib.util.spec_from_file_location(f"max_det_{name}", SCRIPTS / f"{name}.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


class FakeLabeler:
    """AutoLabeler.run 의 꼴만 — 고른 상태의 장을 검수 대기로 바꾸고 박스 하나(타일 모드는 둘)를 넣는다."""

    def __init__(self, cfg, store):
        self.store = store

    def run(self, statuses, tiles=False):
        with self.store.connect() as con:
            marks = ",".join("?" * len(statuses))
            ids = [int(r[0]) for r in con.execute(f"SELECT id FROM images WHERE status IN ({marks})", tuple(statuses))]
        for i in ids:
            self.store.set_boxes(i, [box(cls=0, cx=0.3)] + ([box(cls=0, cx=0.7)] if tiles else []))
            self.store.set_status(i, "pending")
        return SimpleNamespace(summary=lambda: f"{len(ids)}장", processed=len(ids), boxes=len(ids), tiled=0,
                               tile_checked=0, tile_rejected=0, merged=0)


def test_tile_vs_plain_keeps_only_the_images_it_labeled(cfg, store, add_image, tmp_path, monkeypatch):
    old = add_image("old.jpg", status="pending", boxes=[box(cls=2), box(cls=2, cx=0.2)])   # 원래 있던 검수 대기
    new = add_image("new.jpg", status="unlabeled")
    mod = load("tile_vs_plain")
    monkeypatch.setattr(mod, "Config", SimpleNamespace(load=lambda path: cfg))
    monkeypatch.setattr(mod, "AutoLabeler", FakeLabeler)
    out = tmp_path / "out"
    monkeypatch.setattr(sys, "argv", ["tile_vs_plain.py", str(out), "cpu"])
    mod.main()
    res = json.loads((out / "result.json").read_text(encoding="utf-8"))
    for mode, n in (("plain", 1), ("tiles", 2)):
        imgs = res["modes"][mode]["images"]
        assert list(imgs) == [str(new)], mode                       # 원래 있던 검수 대기(old)는 담지 않는다
        assert len(imgs[str(new)]["boxes"]) == n, mode
    assert str(old) not in res["modes"]["plain"]["images"]


def test_tile_vs_plain_records_the_max_det_it_ran_with(cfg, store, add_image, tmp_path, monkeypatch):
    """적는 한도는 실제로 돈 값 — 설정에 predict.max_det 이 없으면 `Config.max_det` 의 기본값, 실행 인자로 주면 그 값. 그렇게
    만든 result.json 을 compare.py 가 그대로 읽어 그 한도로 센다(다시 리뷰: 두 스크립트를 따로만 시험해, 만든 파일을 compare 가
    못 읽는 것을 놓쳤다)."""
    from autolabel.config import MAX_DET

    add_image("new.jpg", status="unlabeled")
    mod = load("tile_vs_plain")
    monkeypatch.setattr(mod, "Config", SimpleNamespace(load=lambda path: cfg))
    monkeypatch.setattr(mod, "AutoLabeler", FakeLabeler)
    assert "max_det" not in (cfg.raw.get("predict") or {})
    for argv, want in (([], MAX_DET), (["50"], 50)):
        out = tmp_path / f"out{len(argv)}"
        monkeypatch.setattr(sys, "argv", ["tile_vs_plain.py", str(out), "cpu", *argv])
        mod.main()
        assert json.loads((out / "result.json").read_text(encoding="utf-8"))["max_det"] == want, argv
        text = compare_file(out / "result.json")
        assert f"max_det({want}) 닿은 장: 통째 0 타일 0" in text and "짝 지은 박스 1 · 타일에만 1" in text, text


def two_images(**extra) -> dict:
    """통째는 1·2 박스, 타일은 2·2 박스 — 짝 3, 타일에만 1."""
    img = {"name": "a.jpg", "camera": "cam-01", "w": 100, "h": 100, "path": "a.jpg", "mv": None}
    b1 = {"cls": 0, "cx": 0.3, "cy": 0.5, "w": 0.2, "h": 0.2, "conf": 0.9}
    b2 = {"cls": 0, "cx": 0.7, "cy": 0.5, "w": 0.2, "h": 0.2, "conf": 0.8}
    return {**extra, "classes": ["person"], "modes": {
        "plain": {"images": {"1": {**img, "boxes": [b1]}, "2": {**img, "boxes": [b1, b2]}}},
        "tiles": {"images": {"1": {**img, "boxes": [b1, b2]}, "2": {**img, "boxes": [b1, b2]}}},
    }}


def compare_file(path: Path) -> str:
    run = subprocess.run([sys.executable, str(SCRIPTS / "compare.py"), str(path)], capture_output=True, check=True,
                         env={**os.environ, "PYTHONIOENCODING": "utf-8"})
    return run.stdout.decode("utf-8")


def run_compare(tmp_path, res: dict) -> str:
    path = tmp_path / "result.json"
    path.write_text(json.dumps(res), encoding="utf-8")
    return compare_file(path)


def test_compare_prints_the_matched_box_count(tmp_path):
    text = run_compare(tmp_path, two_images(max_det=300))
    m = re.search(r"짝 지은 박스 (\d+) · 타일에만 (\d+) · 통째에만 (\d+)", text)
    assert m, text
    assert m.groups() == ("3", "1", "0")


def test_compare_counts_images_at_the_recorded_max_det_only(tmp_path):
    """'한도에 닿은 장' 은 결과에 적힌 한도로만 센다 — 적힌 것이 없거나 null 이면 세지 않고 그렇다고 찍는다."""
    assert "max_det(2) 닿은 장: 통째 1 타일 2" in run_compare(tmp_path, two_images(max_det=2))
    for res in (two_images(max_det=None), two_images()):
        text = run_compare(tmp_path, res)
        assert "결과에 한도가 적혀 있지 않아 세지 않음" in text and "짝 지은 박스 3" in text, text
