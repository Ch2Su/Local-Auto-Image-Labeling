"""지금 DB 의 라벨로 test 점수를 다시 재고, **결과를 기록에 쌓는다** (모델끼리 비교하는 기준선).

라벨을 고치면 옛 기준선과 비교가 끊긴다. 그때 같은 가중치로 다시 재서 기준선을 갱신하려고
만들었다. `labeler.py train` 의 `build_dataset` 은 DB 에 쓰지만(미배정 이미지를 배정한다)
이 스크립트는 **DB 를 읽기 전용으로만 열고**, test 분할만 따로 복사해 재고 지운다.

    python tools/test_baseline.py --domains                         # 정해진 도메인을 한 번에 (권장)
    python tools/test_baseline.py                                   # models/best.pt 를 지금 라벨로 (전체만)
    python tools/test_baseline.py --weights models/best_visible2.pt # 옛 모델 (점수는 부풀려져 있다 — CLAUDE.md)
    python tools/test_baseline.py --history                         # 쌓인 기록만 표로 본다 (재지 않음)
    python tools/test_baseline.py --data data/visible/dataset/data.yaml   # 이미 만들어 둔 데이터셋으로
    python tools/test_baseline.py --keep                            # 만든 test 폴더를 남긴다

**기록**: 잴 때마다 `runs/test_baseline/history.jsonl` 에 한 줄씩 쌓는다(카메라 도메인 `cam:<키>` 와 `--like` 의 기록은 git 밖의
`history_local.jsonl` 에 — 카메라 키는 git 에 넣지 않는다. `--history` 는 둘 다 읽는다) — 가중치
이름·SHA-256·해상도·도메인·장수·박스 수와 전체·**클래스별** mAP50-95/mAP50/P/R. 새로 잰 것은
같은 도메인의 직전 기록과 클래스별로 나란히 보여 준다. **test 장수·박스 수가 직전과 다르면
라벨·분할이 바뀐 것이라 점수 차이에 그 몫이 섞인다고 알린다.** 클래스가 7개에서 9개로 늘면서
평균만으로는 모델을 견줄 수 없게 돼서(CLAUDE.md '현재 데이터 상태') 클래스별로 남긴다.

**도메인** (`--domains`, 또는 `--domain 이름` 하나만):
  all 전체 / cctv·drone·noncctv 사람이 검수 UI 에서 정한 images.domain(Q·W·E) / nodrone 드론 제외 /
  undomain 아직 도메인이 없는 것. **2026-11-04 부터 images.domain 으로 가른다** — 그 전에는 경로·출처로
  갈랐는데(드론=경로에 stabilized_, CCTV=seed 중 드론 아님, 비CCTV=source 'unlabeled') 사람이 다 나누고 보니
  옛 CCTV 5,312장 중 909장이 비CCTV·128장이 드론이었다(tools/domain_review.py). 뜻이 바뀐 다섯 도메인은 기록에
  `domain_rule: images.domain` 을 남기고 이름표에 '(손 분류)' 를 붙여, 직전 기록과 견주기·--history 표에서 옛 것과
  섞이지 않게 한다. 도메인이 없는 새 수집분은 cameras.yaml 로 짐작한다(설치 drone → 드론, kind cctv → CCTV,
  kind phone → 비CCTV, 그 밖은 미분류).
  **2026-10-03 부터 all·nodrone 은 Objects365(source='o365')를 뺀다** — 그 사진이 test 로 들어와도
  09-27 기준선과 같은 범위를 잰다. Objects365 만은 o365, 전부 합친 것은 all_o365.
  **출처 (docs/provenance.md):** legacy(출처 없는 지난 수집분 — seed·unlabeled) / collected(카메라
  폴더로 들어온 새 수집분). 그 분할에 카메라가 붙은 이미지가 있으면 `--domains` 가 `cam:<키>` 와 cameras.yaml 의
  `kind:<형태>`·`mount:<설치>` 도 잰다(카메라째 한 분할이라 test 의 카메라 = 처음 보는 카메라다).
  all 은 collected 도 담는다 — 새 수집분이 test 로 들어오면 장수가 바뀌었다고 알리니, 09-27 기준선과 같은
  범위는 legacy 로 견줄 것.

**가릴 영역 = 채점에서 뺄 자리 (2026-11-24 사용자 결정 — src/autolabel/masks.py 머리말 'test 의 영역').** 그림은 원본 그대로
복사하고(칠하지 않는다), 반 이상 덮인 정답 박스는 라벨에서 빼고(`masks.drops` — 학습 세트와 같은 판정), 칠할 자리를
`ignore/<분할>/<이름>.png` 로 남겨 그 자리에 반 이상 든 예측을 셈에서 뺀다(`wsl/eval_test.py` 의 `ignore_validator` — pod·WSL
평가와 같은 코드). 기록의 `ignore` 에 영역이 있던 장수·뺀 정답 박스·운영 문턱(predict.conf) 위에서 뺀 예측 수를 남긴다.
`boxes` 는 뺀 뒤의 정답 수다 — 11-24 전 기록과 장수·박스 수가 다르면 그 몫이 섞인 것이다.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import shutil
import sqlite3
import sys
from collections import Counter
from datetime import date, datetime
from pathlib import Path

import yaml

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))   # tools/ -> 저장소 루트

from autolabel.classmap import norm
from autolabel.config import Config, resolve
from autolabel.integrity import RefusedDB, open_readonly
from autolabel.masks import IGNORE_DIR, from_row, split_boxes, write_ignore
from autolabel.provenance import load_cameras
from autolabel.yolo_io import IMG_EXTS, Box, write_yolo_txt

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "wsl"))
from eval_test import ignore_path, ignore_summary, ignore_validator  # noqa: E402  — 채점에서 뺄 자리는 pod·WSL 평가와 같은 코드로

HISTORY = "runs/test_baseline/history.jsonl"
# 이름표에 카메라 키(`cam:<키>` — `--domains` 가 그 분할의 카메라마다 잰다)나 경로 조각(`--like`·`--not-like`)이 드는 기록은 git 밖의
# 이 파일에 쌓는다 — history.jsonl 은 runs/ 화이트리스트로 git 에 담기고(자동 커밋 훅은 카메라 키를 보지 않는다), 새로 모은 카메라의
# 키는 지명의 줄임말이다(루트 CLAUDE.md 'git', 2026-12-18 Gemini 리뷰 P1). `--history`·직전 기록 견주기는 둘 다 읽는다
LOCAL_HISTORY = "runs/test_baseline/history_local.jsonl"


def record_is_local(domain: str) -> bool:
    """그 도메인 키의 기록을 git 밖 기록(LOCAL_HISTORY)에 둘까 — 카메라 도메인과 임시 조건(`custom#<조건 해시>` — 옛 기록은 `custom`),
    `--data` 로 준 세트(`data:<yaml 이름>` — 아무 세트나 줄 수 있어 이름표에 무엇이 들지 모른다, Gemini 2차 리뷰)."""
    return domain.startswith(("cam:", "data:")) or domain == "custom" or domain.startswith("custom#")


def custom_key(db: Path, like: str | None, not_like: str | None) -> str:
    """`--like`·`--not-like` 기록의 도메인 키 — 조건과 DB(프로젝트)의 해시를 붙인다(2026-12-20 4차 전체 리뷰 P2-10: 전에는 모든 조건이
    `custom` 하나라 `--like cars-A` 뒤의 `--like cars-B` 가 그것을 '직전 기록' 으로 견줬다). 조건 글자는 키에 넣지 않는다 — 경로
    조각이라 이름표(`domain_label`, git 밖 기록)에만 둔다."""
    raw = json.dumps([os.path.normcase(str(Path(db).resolve())), like, not_like], ensure_ascii=False)
    return "custom#" + hashlib.sha256(raw.encode("utf-8")).hexdigest()[:8]


def file_sha256(path: Path) -> bytes:
    """파일의 sha256 — 조각씩 읽는다(2026-12-21 Gemini 묶음 21 P2: 전에는 그림을 통째로 메모리에 올렸다). 값은 통째로 잰 것과 같아
    전에 적은 지문과 그대로 견준다. 못 읽으면 OSError."""
    with open(path, "rb") as f:
        return hashlib.file_digest(f, "sha256").digest()


def split_fingerprint(items: list[dict]) -> str:
    """`build_split` 이 뽑은 그 분할(이미지 id·그림·라벨·채점에서 뺄 자리 그림)의 지문 — 임시 조건 기록은 고른 이미지와 그 정답이
    같을 때만 견준다(2026-12-20 4차 전체 리뷰 P2-10 — 같은 조건이라도 그새 승인·분할·박스가 바뀌면 다른 test 다)."""
    def digest(path: Path) -> bytes:
        try:
            return file_sha256(path)
        except OSError:
            return b"<none>"

    h = hashlib.sha256()
    for it in sorted(items, key=lambda x: x["id"]):
        img = Path(it["img"])                                  # <out>/images/<분할>/<이름> — 라벨·ignore 는 build_split 이 쓴 자리
        root, split = img.parent.parent.parent, img.parent.name
        h.update(str(it["id"]).encode("utf-8") + b"\0" + digest(img) + digest(root / "labels" / split / f"{img.stem}.txt")
                 + digest(root / IGNORE_DIR / split / f"{img.stem}.png"))
    return h.hexdigest()[:16]


def append_history(recs: list[dict], shared: Path, local: Path) -> list[tuple[Path, int]]:
    """기록을 git 에 담기는 파일(shared)과 git 밖 파일(local)에 나눠 덧붙인다 — (파일, 줄 수) 의 목록."""
    wrote = []
    for path, part in ((shared, [r for r in recs if not record_is_local(r["domain"])]),
                       (local, [r for r in recs if record_is_local(r["domain"])])):
        if not part:
            continue
        path.parent.mkdir(parents=True, exist_ok=True)
        with open(path, "a", encoding="utf-8") as f:
            for rec in part:
                f.write(json.dumps(rec, ensure_ascii=False) + "\n")
        wrote.append((path, len(part)))
    return wrote
def like_literal(text: str) -> str:
    """LIKE 패턴 안에서 글자 그대로 찾게 `\\`·`%`·`_` 앞에 `\\` 를 붙인다(`ESCAPE '\\'` 와 함께 쓴다)."""
    return text.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


# build_split 이 쓰는 폴더 — 이미 있는 폴더는 이 둘의 **아래**(기본 자리)이거나 이 표식이 있을 때만 비운다(`clear_out`)
OWN_ROOTS = ("runs/test_baseline", "runs/test_tiles")
SPLIT_MARK = ".test_split_out.json"
SPLIT_TOOL = "tools/test_baseline.py build_split"

# 이름: (보여 줄 이름, 이미지 한 장을 받을지 가르는 함수). 판정은 DB 행(path, source)과 dom(아래
# fill_domains — images.domain, 없으면 카메라 등록 파일로 짐작한 것)으로 한다.
# 'all'·'nodrone' 은 Objects365(source='o365', 10-03 부터)를 뺀다 — 09-27 기준선과 비교가 이어지게.
# --history 가 이름표로 묶으니, 뜻이 바뀌면 이름표도 바꾼다(11-04 '(손 분류)').
DOMAINS = {
    "all": ("전체", lambda r: r["source"] != "o365"),
    "cctv": ("CCTV(손 분류)", lambda r: r["dom"] == "cctv"),
    "drone": ("드론(손 분류)", lambda r: r["dom"] == "drone"),
    "noncctv": ("비CCTV(손 분류)", lambda r: r["dom"] == "noncctv"),
    "nodrone": ("드론 제외(손 분류)", lambda r: r["dom"] != "drone" and r["source"] != "o365"),
    "undomain": ("도메인 미분류", lambda r: r["dom"] is None),
    "o365": ("Objects365", lambda r: r["source"] == "o365"),
    "all_o365": ("전체+O365", lambda r: True),
    "legacy": ("출처 없음(legacy)", lambda r: r["source"] in ("seed", "unlabeled")),
    "collected": ("새 수집분", lambda r: r["source"] == "collected"),
}
# 11-04 에 images.domain 으로 뜻이 바뀐 도메인 — 기록에 규칙을 남기고 같은 규칙의 기록끼리만 견준다
DOMAIN_RULE = "images.domain"
MANUAL = {"cctv", "drone", "noncctv", "nodrone", "undomain"}


def file_key(key: str) -> str:
    """도메인 키를 파일·폴더 이름에 쓸 꼴로. `cam:<키>`·`kind:`·`mount:` 의 ':' 를 그대로 쓰면 Windows 에서 목록·yaml 이
    NTFS 대체 스트림(`test_kind` 의 숨은 스트림)으로 조용히 써지고 결과 폴더를 만들다 멈췄다(2026-12-06 `--domain kind:dataset`).
    기록의 `domain` 은 원래 키 그대로 둔다."""
    return re.sub(r"[^\w.-]", "_", key)


def registry(cfg: Config, items: list[dict]) -> dict | None:
    """그 분할에 카메라가 붙은 이미지가 있으면 카메라 등록 파일. 없거나 못 읽으면 None."""
    if not any(it.get("camera") for it in items):
        return None
    try:
        return load_cameras(cfg.cameras)
    except ValueError as exc:
        print(f"  [알림] 카메라 등록 파일을 못 읽어 형태·설치로는 가르지 않습니다: {str(exc).splitlines()[0]}")
        return None


def fill_domains(items: list[dict], reg: dict | None) -> None:
    """it['dom'] = 사람이 정한 images.domain. 없으면 카메라 등록 파일로 짐작한다 — 드론에 단 카메라는 drone,
    kind cctv 는 cctv, 폰은 noncctv, 그 밖(화면 캡처·데이터셋)은 모른다(None, '도메인 미분류')."""
    for it in items:
        dom = it.get("domain")
        cam = reg.get(it.get("camera")) if reg and it.get("camera") else None
        if dom is None and cam is not None:
            dom = "drone" if cam.mount == "drone" else {"cctv": "cctv", "phone": "noncctv"}.get(cam.kind)
        it["dom"] = dom


def source_domains(items: list[dict], reg: dict | None) -> dict:
    """그 분할에 있는 카메라로 도메인을 만든다: cam:<키>, kind:<형태>, mount:<설치> (docs/provenance.md).

    등록 파일을 못 읽었으면(reg None) 카메라별만 잰다(형태·설치는 등록 파일에만 있다).
    """
    keys = sorted({it["camera"] for it in items if it.get("camera")})
    if not keys:
        return {}
    out = {f"cam:{k}": (f"카메라 {k}", lambda r, k=k: r.get("camera") == k) for k in keys}
    if reg is None:
        return out
    for attr in ("kind", "mount"):
        for v in sorted({getattr(reg[k], attr) for k in keys if k in reg}):
            out[f"{attr}:{v}"] = (f"{attr} {v}", lambda r, a=attr, v=v:
                                  r.get("camera") in reg and getattr(reg[r["camera"]], a) == v)
    return out


def parse_args():
    p = argparse.ArgumentParser(description="지금 라벨로 test 점수를 다시 재고 기록에 쌓는다 (DB 읽기 전용).")
    p.add_argument("--config", default=None)
    p.add_argument("--weights", default=None, help="기본: config 의 운영 가중치(models/best.pt)")
    p.add_argument("--split", default="test", choices=["test", "val"])
    p.add_argument("--data", default=None, help="이미 있는 data.yaml 로 잰다 (새로 만들지 않음)")
    p.add_argument("--imgsz", type=int, default=None, help="기본: model.imgsz (학습 해상도)")
    p.add_argument("--out", default=None, help="만들 폴더 (기본: runs/test_baseline/<날짜>_<가중치>_<split>)")
    p.add_argument("--keep", action="store_true", help="만든 이미지 폴더를 지우지 않는다")
    p.add_argument("--domains", action="store_true", help="정해진 도메인(전체·CCTV·드론·비CCTV·드론 제외·미분류 — 넷은 images.domain 손 분류, Objects365·전체+O365·legacy·새 수집분)과 그 분할의 카메라 도메인을 한 번에 잰다")
    p.add_argument("--domain", default=None,
                   help=f"도메인 하나만: {', '.join(sorted(DOMAINS))}, 또는 cam:<카메라키>·kind:<형태>·mount:<설치>")
    p.add_argument("--like", default=None,
                   help="경로에 이 문자열이 든 이미지만 (임시 조건. 정해진 도메인은 --domain)")
    p.add_argument("--not-like", default=None, help="경로에 이 문자열이 든 이미지는 뺀다")
    p.add_argument("--history", action="store_true", help="쌓인 기록만 표로 보여 주고 끝낸다")
    p.add_argument("--no-record", action="store_true", help="기록에 쌓지 않는다")
    p.add_argument("--note", default="", help="기록에 함께 남길 메모 (예: '9클래스 첫 학습')")
    return p.parse_args()


def clear_out(out: Path) -> None:
    """build_split 이 쓸 폴더를 비운다 — 없거나 빈 폴더, 기본 자리(`OWN_ROOTS` 의 **아래**) 폴더, 이 도구의 표식(`SPLIT_MARK` 의 tool)이
    있는 폴더만. 그 밖이면 아무것도 안 지우고 멈춘다 (전에는 있으면 통째로 지워, `--out` 에 다른 폴더를 잘못 주면 그
    폴더가 사라졌다. `runs/test_baseline` 자체도 안 된다 — 기록 `history.jsonl` 이 거기 있다)."""
    out = Path(out)
    if not out.exists():
        return
    if not out.is_dir():
        raise SystemExit(f"[중단] {out} 는 폴더가 아닙니다 — 다른 --out 을 줄 것")
    if any(out.iterdir()):
        real = out.resolve()
        own = any(resolve(r).resolve() in real.parents for r in OWN_ROOTS)
        try:
            marked = json.loads((out / SPLIT_MARK).read_text(encoding="utf-8")).get("tool") == SPLIT_TOOL
        except (OSError, ValueError, AttributeError):
            marked = False
        if not (own or marked):
            raise SystemExit(f"[중단] {out} 는 이 도구가 만든 폴더가 아니라 비우지 않습니다 — 없는 폴더·빈 폴더를 주거나 "
                             "--out 을 빼고 기본 자리(runs/test_baseline/…·runs/test_tiles/…)를 쓸 것")
    shutil.rmtree(out)


def build_split(cfg: Config, split: str, out: Path,
                like: str | None = None, not_like: str | None = None, names: list[str] | None = None) -> list[dict]:
    """DB(읽기 전용)에서 그 분할만 복사해 Ultralytics 가 읽을 수 있는 폴더로 만든다.

    복사한 이미지마다 {id, path, source, img(복사본), counts(클래스별 박스 수), ignored(가릴 영역 때문에 뺀 정답 박스 수),
    masked(영역이 있나)} 를 돌려준다. 가릴 영역이 있으면 반 이상 덮인 박스를 라벨에서 빼고 칠할 자리를 ignore/ 그림으로 남긴다
    (머리말 — 그림은 칠하지 않는다).
    도메인별 목록은 이걸 걸러 txt 로 만든다 — 이미지를 도메인마다 다시 복사하지 않는다.

    이미지·박스·영역은 **한 읽기 트랜잭션**으로 읽는다(2026-12-19 3차 리뷰 P2-01 — 전에는 따로 읽어, 그 사이 승인·분할·박스가 바뀌면
    목록과 라벨이 다른 때의 것이었다). names 를 주면(앞서 읽은 클래스 이름) 같은 트랜잭션에서 지금 이름과 견주고 다르면 멈춘다.
    """
    try:
        con = open_readonly(cfg.db)  # 앱 밖에서 쓴 꼴의 줄이 있으면 폴더를 비우거나 쓰기 전에 멈춘다(integrity.py)
    except RefusedDB as exc:
        raise SystemExit(f"[중단] {exc}") from exc
    con.row_factory = sqlite3.Row
    con.execute("BEGIN")             # 읽기 트랜잭션 — 아래 SELECT 가 모두 같은 때의 DB 를 본다(읽기 전용 연결이라 쓰지 않는다)
    if names is not None and [r[0] for r in con.execute("SELECT name FROM classes ORDER BY idx")] != list(names):
        con.close()
        raise SystemExit("[중단] 클래스 목록이 읽는 사이 바뀌었습니다 — 다시 돌릴 것")
    cols = {r[1] for r in con.execute("PRAGMA table_info(images)")}
    cam_sql = "camera" if "camera" in cols else "NULL AS camera"   # 출처 열이 생기기 전 DB 도 읽는다
    dom_sql = "domain" if "domain" in cols else "NULL AS domain"   # 도메인 열(11-03)도 마찬가지
    sql = f"SELECT id, path, source, {cam_sql}, {dom_sql} FROM images WHERE status='approved' AND split=?"
    args: list = [split]
    # 글자 그대로 찾는다 — `_`·`%` 는 LIKE 에서 아무 글자라 `--like ab_test` 가 `abZtest` 도 골랐다(2026-12-20 4차 전체 리뷰 P2-11).
    # 대소문자는 전처럼 ASCII 만 가리지 않는다(LIKE)
    if like:
        sql += " AND path LIKE ? ESCAPE '\\'"
        args.append(f"%{like_literal(like)}%")
    if not_like:
        sql += " AND path NOT LIKE ? ESCAPE '\\'"
        args.append(f"%{like_literal(not_like)}%")
    rows = con.execute(sql + " ORDER BY id", args).fetchall()
    boxes: dict[int, list[Box]] = {}
    for r in con.execute(
        "SELECT b.image_id, b.cls, b.cx, b.cy, b.w, b.h, b.conf, b.origin FROM boxes b"
        " JOIN images i ON i.id = b.image_id WHERE i.status='approved' AND i.split=?", (split,)
    ):
        boxes.setdefault(r["image_id"], []).append(
            Box(r["cls"], r["cx"], r["cy"], r["w"], r["h"], r["conf"], r["origin"]))
    masks: dict[int, list] = {}
    try:      # 다각형 열(11-19)이 없는 옛 DB 는 NULL(사각형)로, masks 표가 없는 DB(11-09 전)는 영역 없이 읽는다
        poly = "m.poly" if "poly" in {r[1] for r in con.execute("PRAGMA table_info(masks)")} else "NULL"
        for r in con.execute(f"SELECT m.image_id, m.x1, m.y1, m.x2, m.y2, {poly} FROM masks m JOIN images i ON i.id = m.image_id"
                             " WHERE i.status='approved' AND i.split=? ORDER BY m.image_id, m.id", (split,)):
            masks.setdefault(r[0], []).append(from_row(*tuple(r)[1:]))
    except sqlite3.OperationalError:
        pass
    con.rollback()
    con.close()

    img_dir, lab_dir = out / "images" / split, out / "labels" / split
    clear_out(out)
    img_dir.mkdir(parents=True)
    lab_dir.mkdir(parents=True)
    (out / SPLIT_MARK).write_text(json.dumps({"tool": SPLIT_TOOL}) + "\n", encoding="utf-8")

    items = []
    for r in rows:
        src = Path(r["path"])
        if not src.exists():
            print(f"  파일 없음, 건너뜀: {src}")
            continue
        stem = f"{src.stem}__{r['id']}"     # 다른 폴더의 동명 파일 충돌 방지 (여기선 id 로 충분)
        dst = img_dir / f"{stem}{src.suffix}"
        shutil.copy2(src, dst)
        bs, dropped = boxes.get(r["id"], []), []
        rects = masks.get(r["id"])
        if rects:
            bs, dropped = split_boxes(bs, rects)
            write_ignore(src, out / IGNORE_DIR / split / f"{stem}.png", rects)
        write_yolo_txt(lab_dir / f"{stem}.txt", bs)
        items.append({"id": r["id"], "path": r["path"], "source": r["source"], "camera": r["camera"],
                      "domain": r["domain"], "img": dst, "counts": Counter(b.cls for b in bs),
                      "ignored": len(dropped), "masked": bool(rects)})
    return items


def class_names(cfg: Config) -> list[str]:
    """DB 의 클래스 이름(번호 순). `integrity.open_readonly` 로 연다 (2026-12-09 Gemini 묶음 15 P2-11) — build_split 보다 먼저 불려서, 전에는
    더 새 프로그램이 만든 DB 를 지금 꼴로 읽었고 없는 DB 는 sqlite3 traceback 이었다. 그런 DB 는 `[중단]` 하고 멈춘다."""
    try:
        con = open_readonly(cfg.db)
    except (RefusedDB, FileNotFoundError) as exc:
        raise SystemExit(f"[중단] {exc}") from exc
    try:
        return [r[0] for r in con.execute("SELECT name FROM classes ORDER BY idx")]
    finally:
        con.close()


def yaml_names(raw) -> list[str] | None:
    """data.yaml 의 names — 목록이거나 {번호: 이름}(0 부터 빈 자리 없이). 그 밖이면 None."""
    if isinstance(raw, list):
        return [str(n) for n in raw]
    if isinstance(raw, dict):
        try:
            by = {int(k): v for k, v in raw.items()}
        except (TypeError, ValueError):
            return None
        if len(by) != len(raw) or sorted(by) != list(range(len(by))):
            return None
        return [str(by[i]) for i in range(len(by))]
    return None


def data_names_problem(data_names: list[str] | None, names: list[str]) -> str | None:
    """`--data` 세트의 클래스(data.yaml 의 names)가 DB 클래스 목록의 **앞부분과 번호까지 같은가** — 다르면 그 까닭(2026-12-19 3차 리뷰
    P1-04). 라벨 파일은 번호만 적으니, 순서가 다른 세트를 재면 다른 클래스끼리 맞춰 점수가 조용히 틀린다. 모델은 따로
    `check_class_order` 가 DB 와 견준다 — 둘 다 DB 의 앞부분이면 서로도 맞는다. 이름은 `classmap.norm` 으로 견준다. 부분 세트처럼 뒤쪽
    클래스를 뺀 세트는 괜찮다."""
    if data_names is None:
        return "names 를 읽지 못했습니다(목록이나 0 부터 빈 자리 없는 {번호: 이름}이어야 한다)"
    if not data_names:
        return "names 가 비었습니다"
    if len(data_names) > len(names):
        return f"클래스가 DB 보다 많습니다 ({len(data_names)}개 > {len(names)}개)"
    if [norm(n) for n in data_names] != [norm(n) for n in names[:len(data_names)]]:
        return "클래스 번호가 DB 와 다릅니다"
    return None


def data_key(data: Path) -> str:
    """`--data` 기록의 도메인 키 — 폴더 이름·파일 이름과 **자리의 해시**(2026-12-19 3차 리뷰 P2-05: 전에는 `data:<파일 이름>` 이라
    다른 세트의 data.yaml 끼리 같은 키가 되어 '직전 기록' 이 다른 세트였다). 기록은 git 밖이다(`record_is_local`)."""
    real = data.resolve()
    tag = hashlib.sha256(os.path.normcase(str(real)).encode("utf-8")).hexdigest()[:8]
    return f"data:{real.parent.name}/{real.name}#{tag}"


def data_split_fingerprint(data: Path, spec: dict, split: str) -> tuple[str, int]:
    """`--data` 세트의 그 분할의 지문과 그림 수 — 그림마다 (자리, 그림의 바이트, 짝 라벨의 바이트, 채점에서 뺄 자리 그림 `ignore/…png` 의 바이트)를
    이은 SHA-256 앞 16자(3차 리뷰 P2-05: 같은 자리의 세트를 다시 만들면(학습 세트는 학습마다 다시 만든다) 키가 같아도 다른 test 다 ·
    4차 리뷰: 가릴 영역만 바꿔도 채점이 달라지는데 ignore 그림이 빠져 있었다 — 그 자리는 평가와 같은 `eval_test.ignore_path`). 직전 기록은
    지문까지 같을 때만 견준다.
    분할은 폴더·그림 목록(.txt)·그 목록 — Ultralytics 처럼 `path` 기준으로 풀고, 라벨은 Ultralytics `img2label_paths` 와 같은 자리다(마지막
    `/images/` 를 `/labels/` 로 — 없으면 그림 옆, 확장자만 `.txt`). 그림은 크기가 아니라 바이트로 본다(4차 전체 리뷰 P2-09: 크기가 같은
    다른 그림·그림 옆 라벨을 바꿔도 지문이 같아 다른 test 와 견줬다)."""
    base = Path(str(spec.get("path") or ""))
    base = base if base.is_absolute() else (data.parent / base)
    entries = spec.get(split)
    pictures: list[Path] = []
    for entry in entries if isinstance(entries, list) else [entries]:
        where = Path(str(entry))
        where = where if where.is_absolute() else base / where
        if where.is_dir():
            pictures += [f for f in where.rglob("*") if f.is_file() and f.suffix.lower() in IMG_EXTS]
        elif where.suffix.lower() == ".txt" and where.is_file():
            for line in where.read_text(encoding="utf-8").splitlines():
                line = line.strip()
                if not line:
                    continue
                item = Path(line)
                if line.startswith("./"):
                    item = where.parent / line[2:]
                elif not item.is_absolute():
                    item = base / item
                pictures.append(item)
        elif where.is_file():
            pictures.append(where)
    h = hashlib.sha256()
    for pic in sorted(pictures, key=lambda q: q.as_posix()):
        text = pic.as_posix()
        cut = text.rfind("/images/")
        swapped = text[:cut] + "/labels/" + text[cut + len("/images/"):] if cut >= 0 else text
        label = Path(swapped.rsplit(".", 1)[0] + ".txt")          # Ultralytics img2label_paths 와 같다
        try:
            body = file_sha256(pic).hex()
        except OSError:
            body = "<none>"
        try:
            lab = label.read_bytes()
        except OSError:
            lab = b"<none>"
        ign = ignore_path(pic)
        try:
            ig = ign.read_bytes() if ign is not None else b"<no images dir>"
        except OSError:
            ig = b"<none>"                     # 뺄 자리가 없는 그림(대부분)
        rel = text[len(base.as_posix()) + 1:] if text.startswith(base.as_posix() + "/") else text
        h.update(f"{rel}\0{body}\0".encode("utf-8") + hashlib.sha256(lab).digest() + hashlib.sha256(ig).digest())
    return h.hexdigest()[:16], len(pictures)


def check_class_order(model_names, names: list[str], weights: str) -> None:
    """모델의 클래스가 DB 클래스 목록의 **앞부분과 번호까지 같은지** 본다. 다르면 멈춘다.

    평가는 클래스를 번호로만 견준다 — 순서가 다르면 엉뚱한 클래스끼리 맞춰 점수가 조용히 틀리고, 모델에 DB 에
    없는 클래스가 있으면(예: van 을 합치기 전 9클래스 모델) 그 예측은 맞을 GT 가 없다(test_tiles 는 끝에서
    IndexError). 모델이 뒤쪽 클래스를 모르는 것은 괜찮다 — visible-3 은 pickup 을 모른다.
    """
    model_list = [model_names.get(i) for i in range(len(model_names))] \
        if isinstance(model_names, dict) else list(model_names)
    if len(model_list) <= len(names) and model_list == names[:len(model_list)]:
        return
    why = (f"모델 클래스가 DB 보다 많습니다 ({len(model_list)}개 > {len(names)}개)"
           if len(model_list) > len(names) else "클래스 번호가 DB 와 다릅니다")
    raise SystemExit(f"가중치 {weights}: {why} — 평가는 번호로 견주므로 그대로 재면 점수가 틀립니다.\n"
                     f"  모델: {model_list}\n  DB  : {names}")


def write_yaml(path: Path, root: Path, val: str, names: list[str]) -> Path:
    """학습은 하지 않으므로 train 도 val 과 같게 둔다. val 은 폴더나 이미지 목록 txt.

    yaml.safe_dump 로 쓴다(2026-12-09, Gemini 리뷰 묶음 15 P3) — 전에는 글자를 이어 붙여, ': '·'#' 가 든 경로나 클래스 이름이 다른
    값으로 읽혔다. width 를 넓혀 빈칸이 든 긴 경로도 한 줄로 둔다(기본 80자에서 접힌다)."""
    spec = {"path": str(root), "train": val, "val": val, "test": val, "names": dict(enumerate(names))}
    path.write_text(yaml.safe_dump(spec, allow_unicode=True, sort_keys=False, width=10_000), encoding="utf-8")
    return path


def sha256(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def summarize(res, names: list[str], counts: Counter | None) -> dict:
    """Ultralytics 검증 결과를 기록 한 줄로."""
    b = res.box
    per = {}
    for k, c in enumerate(res.ap_class_index):
        p, r, ap50, ap = b.class_result(k)
        per[names[c] if c < len(names) else f"cls_{c}"] = {
            "map": round(float(ap), 4), "map50": round(float(ap50), 4),
            "p": round(float(p), 4), "r": round(float(r), 4),
            "n": int(counts[c]) if counts is not None else None,
        }
    return {"map": round(float(b.map), 4), "map50": round(float(b.map50), 4),
            "precision": round(float(b.mp), 4), "recall": round(float(b.mr), 4), "classes": per}


def load_history(path: Path) -> list[dict]:
    if not path.exists():
        return []
    out = []
    for line in path.read_text(encoding="utf-8").splitlines():
        if line.strip():
            try:
                out.append(json.loads(line))
            except ValueError:
                pass
    return out


def print_result(rec: dict, prev: dict | None, names: list[str]) -> None:
    """새로 잰 것을 직전 기록(같은 도메인·분할)과 클래스별로 나란히."""
    title = f"[{rec['domain_label']}] {rec['images']}장 / 박스 {rec['boxes']}개"
    ig = rec.get("ignore") or {}
    if ig.get("images"):
        title += (f" (가릴 영역 {ig['images']}장 — 정답 {ig.get('boxes', 0)}개와 그 자리의 예측"
                  f" {ig.get('preds_at_conf', 0)}개(conf ≥ {ig.get('conf')})를 채점에서 뺌)")
    print(f"\n{title}   mAP50-95 {rec['map']:.4f}   mAP50 {rec['map50']:.4f}"
          f"   P {rec['precision']:.4f}   R {rec['recall']:.4f}")
    if prev:
        same_set = (prev.get("images"), prev.get("boxes")) == (rec["images"], rec["boxes"])
        print(f"  직전 기록: {prev['at'][:16]} {prev['weights_name']} (sha {prev['sha256'][:8]})"
              f" imgsz {prev['imgsz']} — mAP50-95 {prev['map']:.4f} ({rec['map'] - prev['map']:+.4f})")
        if not same_set:
            print(f"  [주의] test 구성이 다릅니다 ({prev.get('images')}장/{prev.get('boxes')}개 ->"
                  f" {rec['images']}장/{rec['boxes']}개). 라벨·분할이 바뀐 몫이 차이에 섞여 있습니다.")
    print(f"  {'클래스':<11}{'박스':>6}{'mAP50-95':>10}{'mAP50':>8}{'P':>7}{'R':>7}" + ("   직전 대비" if prev else ""))
    for n in names:
        c = rec["classes"].get(n)
        if c is None:
            continue
        line = f"  {n:<11}{(c['n'] if c['n'] is not None else '-'):>6}{c['map']:>10.4f}{c['map50']:>8.4f}{c['p']:>7.3f}{c['r']:>7.3f}"
        if prev:
            pc = prev["classes"].get(n)
            line += f"   {c['map'] - pc['map']:+.4f}" if pc else "   (직전엔 없음)"
        print(line)


def print_history(*paths: Path) -> None:
    recs = [r for path in paths for r in load_history(path)]
    if not recs:
        print(f"기록이 없습니다: {', '.join(map(str, paths))}")
        return
    names = []
    for r in recs:
        for n in r["classes"]:
            if n not in names:
                names.append(n)
    by_dom: dict[str, list[dict]] = {}
    for r in recs:
        by_dom.setdefault(f"{r['domain_label']} ({r['split']})", []).append(r)
    short = lambda n: n[:6]
    for dom, rows in by_dom.items():
        print(f"\n== {dom} ==")
        print(f"{'시각':<17}{'가중치':<22}{'imgsz':>6}{'장':>6}{'박스':>7}{'mAP':>8}"
              + "".join(f"{short(n):>8}" for n in names) + "  메모")
        for r in rows:
            label = f"{r['weights_name']}·{r['sha256'][:6]}"
            # `--data` 로 잰 기록은 장·박스 수를 모른다(None) — 전에는 그 기록이 하나라도 있으면 표를 그리다 TypeError 로 멈췄다(2026-12-12 리뷰)
            n_img, n_box = ("-" if r.get(k) is None else r[k] for k in ("images", "boxes"))
            print(f"{r['at'][:16]:<17}{label[:21]:<22}{r['imgsz']:>6}{n_img:>6}{n_box:>7}"
                  f"{r['map']:>8.4f}"
                  + "".join(f"{r['classes'][n]['map']:>8.4f}" if n in r["classes"] else f"{'-':>8}"
                            for n in names)
                  + f"  {r.get('note', '')}")


def main():
    args = parse_args()
    cfg = Config.load(args.config)
    hist_path, local_path = resolve(HISTORY), resolve(LOCAL_HISTORY)
    if args.history:
        print_history(hist_path, local_path)
        return

    weights = str(resolve(args.weights)) if args.weights else cfg.active_weights()
    imgsz = args.imgsz or cfg.imgsz
    out = resolve(args.out) if args.out else resolve(
        f"runs/test_baseline/{date.today():%Y%m%d}_{Path(weights).stem}_{args.split}")
    names = class_names(cfg)

    # 무엇을 잴지: [(도메인 키, 보여 줄 이름, 이미지 목록 또는 None=폴더 전체, 데이터 yaml)]
    plan = []
    data_fp = None                  # --data 세트의 그 분할 지문 — 직전 기록은 지문까지 같을 때만 견준다
    if args.data:
        data = resolve(args.data)
        try:
            spec = yaml.safe_load(data.read_text(encoding="utf-8"))
        except (OSError, UnicodeDecodeError, yaml.YAMLError) as exc:
            raise SystemExit(f"데이터셋 {data} 를 읽지 못했습니다: {exc}") from None
        if not isinstance(spec, dict) or not spec.get(args.split):
            raise SystemExit(f"데이터셋 {data} 에 '{args.split}' 분할이 없습니다 — 그 yaml 에 있는 분할을 --split 으로 고르세요.")
        problem = data_names_problem(yaml_names(spec.get("names")), names)
        if problem:
            raise SystemExit(f"데이터셋 {data}: {problem} — 평가는 번호로 견주므로 그대로 재면 점수가 틀립니다.\n"
                             f"  세트: {spec.get('names')}\n  DB  : {names}")
        data_fp, n_pic = data_split_fingerprint(data, spec, args.split)
        print(f"데이터셋 {data} (이미 있는 것) — {args.split} 분할 그림 {n_pic}장 (지문 {data_fp})")
        key = data_key(data)
        plan.append((key, f"데이터셋 {key[5:].split('#')[0]}", None, data))
    else:
        items = build_split(cfg, args.split, out, args.like, args.not_like, names=names)
        n_box = sum(sum(it["counts"].values()) for it in items)
        print(f"{args.split} {len(items)}장 / 박스 {n_box}개 -> {out}")
        reg = registry(cfg, items)
        fill_domains(items, reg)
        domains = {**DOMAINS, **source_domains(items, reg)}
        if args.like or args.not_like:
            keys = ["all"]          # 임시 조건은 그 조건 하나만 잰다 (아래서 이름을 custom 으로)
        elif args.domains or args.domain:
            keys = list(domains) if args.domains else [args.domain]
        else:
            keys = ["all"]
        if args.domain and args.domain not in domains:
            raise SystemExit(f"도메인 '{args.domain}' 이 없습니다 (이 분할에 있는 것: {', '.join(domains)})")
        for key in keys:
            label, keep = domains[key]
            if args.like or args.not_like:
                key, label = custom_key(cfg.db, args.like, args.not_like), f"조건 like={args.like} not_like={args.not_like}"
                keep = lambda r: True       # noqa: E731  임시 조건은 출처를 가리지 않는다
                data_fp = split_fingerprint(items)
            sub = [it for it in items if keep(it)]
            if not sub:
                print(f"  [{label}] 해당 이미지가 0장이라 건너뜁니다.")
                continue
            listing = out / f"{args.split}_{file_key(key)}.txt"
            listing.write_text("\n".join(str(it["img"]) for it in sub) + "\n", encoding="utf-8")
            plan.append((key, label, sub, write_yaml(out / f"data_{file_key(key)}.yaml", out, listing.name, names)))

    if not plan:
        print("잴 것이 없습니다.")
        return

    from ultralytics import YOLO

    validator = ignore_validator()
    op_conf = float(cfg.get("predict.conf", 0.25))
    model = YOLO(weights)
    check_class_order(model.names, names, weights)
    digest = sha256(Path(weights))
    print(f"가중치 {weights} (sha256 {digest[:12]}…) / imgsz {imgsz} / split {args.split}", flush=True)
    history = load_history(hist_path) + load_history(local_path)
    new_recs = []
    for key, label, sub, data in plan:
        # 이 도구가 만든 yaml 은 train·val·test 가 같은 목록이라 val 로 잰다. --data 로 받은 yaml 은 --split 의 분할을 잰다 —
        # 2026-12-09(Gemini 리뷰 묶음 15) 전에는 여기도 val 이라, 기본 --split test 로 학습 세트의 data.yaml 을 주면 val 을 재고
        # 기록에는 test 로 남겼다. 그 yaml 에 그 분할이 없으면 위(--data)에서 멈춘다
        res = model.val(data=str(data), split=args.split if args.data else "val", imgsz=imgsz, device=cfg.device,
                        workers=0, plots=False, verbose=False, validator=validator,
                        project=str(out.parent), name=f"{out.name}_{file_key(key)}_val", exist_ok=True)
        counts = sum((it["counts"] for it in sub), Counter()) if sub is not None else None
        rec = {
            "at": datetime.now().isoformat(timespec="seconds"),
            "weights": str(Path(weights)), "weights_name": Path(weights).name, "sha256": digest,
            "imgsz": imgsz, "split": args.split, "domain": key, "domain_label": label,
            "images": len(sub) if sub is not None else None,
            "boxes": sum(counts.values()) if counts is not None else None,
            **summarize(res, names, counts),
            "note": args.note,
        }
        ig = ignore_summary(validator, op_conf)
        if sub is not None:
            ig["images"] = sum(1 for it in sub if it["masked"])       # 영역이 있던 장(그림이 없을 수 없다 — 위에서 썼다)
            ig["boxes"] = sum(it["ignored"] for it in sub)
        if ig.get("images"):
            rec["ignore"] = {**ig, "conf": op_conf}
        if key in MANUAL:
            rec["domain_rule"] = DOMAIN_RULE
        if data_fp:
            rec["data_fingerprint"] = data_fp
        prev = next((r for r in reversed(history)       # 같은 규칙으로 가른 기록끼리만 (11-04 전 cctv 는 옛 규칙)
                     if r["domain"] == key and r["split"] == args.split
                     and r.get("domain_rule") == rec.get("domain_rule")
                     and r.get("data_fingerprint") == rec.get("data_fingerprint")), None)
        print_result(rec, prev, names)
        new_recs.append(rec)

    if not args.no_record:
        for path, n in append_history(new_recs, hist_path, local_path):
            where = "  (git 밖 — 카메라·임시 조건)" if path == local_path else ""
            print(f"\n기록에 {n}줄을 더했습니다: {path}{where}  (표로 보기: --history)")

    if not args.keep and not args.data:
        shutil.rmtree(out / "images", ignore_errors=True)
        print(f"복사본은 지웠다 (라벨·목록·data yaml 은 {out} 에 남는다). 남기려면 --keep")


if __name__ == "__main__":      # Windows spawn (CLAUDE.md 함정 7)
    main()
