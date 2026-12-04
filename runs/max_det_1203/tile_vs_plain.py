"""미라벨 이미지에 통째·타일 자동 라벨링을 운영 코드 그대로(AutoLabeler.run) 돌려 견준다 — 실제 DB 는 읽기만 하고
쓰기는 DB 사본 두 개에만 한다. 결과: <out>/result.json (모드별 박스·시간·요약) — 이미지 경로가 들어 있으니 저장소 밖에 둘 것.

    python tile_vs_plain.py <out 폴더> [장치=1] [max_det]     # max_det 을 주면 predict.max_det 을 그 값으로 바꿔 잰다
    python compare.py <out>/result.json                       # 클래스별 수·짝 없는 박스(→ <out>/diff.json)
    python diff_sheet.py <out>                                # 같은 사람 다른 박스 / 새로 찾음·빠짐 가르기 + 크롭 시트
    python zoom_sheet.py <out> new|lost <시작> <개수>          # 확대 대조 시트(빨강 대상·파랑 통째·초록 타일)
    python lost_why.py <out>                                  # 빠진 통째 박스가 타일 모드의 어느 박스와 겹치나

2026-12-03 측정 — docs/experiments.md '군중 장면의 박스 한도'."""
import json
import sqlite3
import sys
import time
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "src"))

from autolabel.config import Config  # noqa: E402
from autolabel.predictor import AutoLabeler  # noqa: E402
from autolabel.store import Store  # noqa: E402


def copy_db(src: Path, dst: Path) -> None:
    if dst.exists():
        dst.unlink()
    # 주소는 as_uri 로 — 경로를 글자로 이어 붙이면 '#' 가 든 경로에서 '?mode=ro' 가 떨어져 나가 다른(빈) DB 를 연다(2026-12-04 리뷰)
    s = sqlite3.connect(src.resolve().as_uri() + "?mode=ro", uri=True)
    d = sqlite3.connect(dst)
    s.backup(d)
    d.close()
    s.close()


def main():
    out = Path(sys.argv[1])
    device = sys.argv[2] if len(sys.argv) > 2 else "1"
    out.mkdir(parents=True, exist_ok=True)
    cfg = Config.load(REPO / "config.yaml")
    cfg.raw.setdefault("model", {})["device"] = int(device) if device.isdigit() else device
    if len(sys.argv) > 3:
        cfg.raw.setdefault("predict", {})["max_det"] = int(sys.argv[3])
    # 실제로 돈 값 — 설정에 predict.max_det 이 없으면 AutoLabeler 는 Config.max_det 의 기본값으로 돈다(2026-12-04 리뷰: 전에는
    # cfg.get 으로 적어 그때 null 이 남고 compare.py 가 멈췄다)
    res_md = cfg.max_det
    src = cfg.db
    res = {"device": device, "max_det": res_md, "modes": {}}
    for mode in ("plain", "tiles"):
        db = out / f"{mode}.db"
        copy_db(src, db)
        store = Store(db)
        # 이번에 예측할 장 — 사본에 원래 있던 검수 대기(pending)는 견주지 않는다(옛 박스가 두 모드에 똑같이 들어가 수치를
        # 부풀린다 — 2026-12-04 코드 리뷰. 12-03 측정의 두 사본에는 원래 검수 대기가 0장이라 기록된 수치는 그대로다)
        con = sqlite3.connect(db.resolve().as_uri() + "?mode=ro", uri=True)
        todo = {r[0] for r in con.execute("select id from images where status='unlabeled'")}
        con.close()
        lab = AutoLabeler(cfg, store)
        t0 = time.perf_counter()
        rep = lab.run(statuses=("unlabeled",), tiles=(mode == "tiles"))
        dt = time.perf_counter() - t0
        print(rep.summary(), flush=True)
        print(f"[{mode}] {dt:.1f}s", flush=True)
        con = sqlite3.connect(db.resolve().as_uri() + "?mode=ro", uri=True)
        con.row_factory = sqlite3.Row
        imgs = {}
        for r in con.execute("select id, name, camera, width, height, path, model_version from images "
                             "where status='pending' order by id"):
            if r["id"] not in todo:
                continue
            imgs[r["id"]] = {"name": r["name"], "camera": r["camera"], "w": r["width"], "h": r["height"],
                             "path": r["path"], "mv": r["model_version"],
                             "boxes": [{"cls": int(b.cls), "cx": b.cx, "cy": b.cy, "w": b.w, "h": b.h, "conf": b.conf}
                                       for b in store.get_boxes(r["id"])]}
        con.close()
        res["modes"][mode] = {"seconds": dt, "summary": rep.summary(), "processed": rep.processed,
                              "boxes": rep.boxes, "tiled": rep.tiled, "tile_checked": rep.tile_checked,
                              "tile_rejected": rep.tile_rejected, "merged": rep.merged, "images": imgs}
    res["classes"] = Store(out / "plain.db").get_classes()
    (out / "result.json").write_text(json.dumps(res, ensure_ascii=False, indent=1), encoding="utf-8")
    print("saved", out / "result.json")


if __name__ == "__main__":
    main()
