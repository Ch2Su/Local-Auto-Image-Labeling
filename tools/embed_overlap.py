"""옛 학습 데이터와 새 데이터가 **같은 장소**를 찍었는지 — 이미지 임베딩으로 견준다 (DB 읽기 전용).

왜: 실험마다 '운영 m(옛 데이터 3,725장으로 학습)에서 출발한 것이 가장 낫다' 가 나왔는데(docs/experiments.md 11-18·11-25·
11-28), 운영 m 이 학습한 옛 이미지에 새 데이터와 같은 카메라·장소가 있었는지는 확인한 적이 없다(이미지가 다르다는 것만).
겹치면 그 우위의 일부는 도메인 특징이 아니라 장면을 외운 몫이고, 새 test 점수 비교도 그만큼 낙관적이다. 사용자 결정(11-29):
운영 m 특징으로 먼저, 끝나면 DINOv2 로도.

어떻게:
- **기준(ref)** = 운영 m 이 배운 이미지 — 옛 DB 의 `approved`·`train`(`--ref-db`, 운영 m 학습 직후의 사본 `bak_owl_20261109_113205`).
  그 DB 의 경로는 노트북 것이라, 같은 id 의 파일 자리는 `--ref-paths-db`(이 PC 의 검수 사본)에서 읽는다(이름이 같은지도 본다).
- **질의(query)** = 지금 DB 의 휴지통 아닌 이미지 전부(`--config`) — 분할을 아직 정하지 않았고 실험마다 다른 분할을 썼으니 전부 본다.
- **특징** `--features yolo`(기본 — 운영 m `models/best.pt` 의 백본 끝(10층) 지도) 또는 `dinov2`(timm `vit_small_patch14_dinov2.lvd142m`
  의 패치 토큰 지도 — 이 PC 의 `.venv` 에는 timm 이 없어 따로 만든 venv 로 돈다, docs/experiments.md 11-29 절). 지도 하나에서
  **global**(전체 평균 — 장면 내용)과 **grid**(4×4 평균 — 화면 배치까지)를 함께 낸다. 그림은 긴 변을 `--imgsz` 에 맞춰 줄이고
  늘리거나 채우지 않는다(채운 여백이 평균에 섞이지 않게).
- 원 임베딩은 서로 아주 비슷하다(legacy_groups: YOLO 임베딩 코사인 0.8 이상) — 정규화 → **두 세트를 합친 평균을 빼고** → 다시 정규화.
- **기준선(문턱)은 새 데이터 안에서 잰다** — 같은 카메라의 다른 그림끼리(양성)와 다른 카메라끼리(음성)의 가장 가까운 유사도. 문턱 =
  양성의 5번째 백분위(같은 카메라 그림의 95% 가 그 이상으로 짝을 찾는다). 음성 99번째 백분위보다 낮으면 이 특징으로는 '같은 장소'
  를 가를 수 없다는 뜻이라 그렇게 적는다. 카메라는 `ah-*`(AI Hub — 카메라 키가 어림)·`vid-*`(자동 카메라 — 손에 든 사진도 있다)를
  빼고 그림이 둘 이상인 것만.
- 새 그림마다 옛 학습 그림 가운데 가장 가까운 것과 그 유사도 → 카메라마다 문턱을 넘은 장수. 넘은 짝과 문턱 근처 짝을 나란히 놓은
  시트(`sheets/`)를 만든다 — **사람이 본다**(Claude 는 AI Hub 그림을 열지 않는다. 시트는 이름에 `ah` 가 든 것이 그것이다).

나오는 것(`--out`, 기본 `C:/datasets/embed_overlap` — git 밖. 옛 그림 이름·경로가 들어 있다):
  emb_<특징>.npz   임베딩 캐시(경로·크기·수정 시각이 같으면 다시 쓴다)
  pairs_<특징>.csv 새 그림마다 가장 가까운 옛 학습 그림과 유사도(global·grid)
  summary_<특징>.json  카메라별 수치·문턱·분포(경로는 없지만 **카메라 키가 든다** — 아래)
  summary_<특징>.anon.json · camera_labels.json  `--anon` 일 때 — 카메라 키를 `cNN` 으로 바꾼 요약과 그 대응
  sheets/<특징>_*.jpg  나란히 놓은 대조 시트

**저장소(git)에는 `.anon.json` 만 옮긴다** — 새로 모은 카메라의 키(`xxx-k-0` 꼴)는 화면에 찍힌 지명의 줄임말이라 지금까지 git 에
넣지 않았다(11-29 사용자 결정 '키를 빼고 push'). 이미 git 에 있는 꼴(`ah-`·`vid-`·`virat-`·`hw-`)은 그대로 둔다. 대응
`camera_labels.json` 은 git 밖에만 — 특징을 바꿔 다시 돌려도 이어 써서 같은 카메라가 같은 번호다.

    python tools/embed_overlap.py --device 1 --anon              # 운영 m 특징
    <dino venv>\\Scripts\\python.exe tools/embed_overlap.py --features dinov2 --device 1 --anon
"""

from __future__ import annotations

import argparse
import csv
import json
import os
import sqlite3
import sys
import types
from collections import Counter, defaultdict
from contextlib import closing
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw, ImageFont, ImageOps

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))   # tools/ -> 저장소 루트
sys.path.insert(0, str(ROOT / "tools"))
os.environ.setdefault("YOLO_AUTOINSTALL", "false")

from autolabel.yolo_io import plain_image_open  # noqa: E402
from label_qa_claude import held_rule, local_only  # noqa: E402

REF_DB = r"C:\datasets\local_auto_labeling_archive\20261110\data\visible\labeling.db.bak_owl_20261109_113205"
REF_PATHS_DB = r"C:\datasets\lal_review_old\data\labeling.db"
DINO = "vit_small_patch14_dinov2.lvd142m"
GRID = 4
POS_PCT, NEG_PCT = 5, 99
CALIB_SKIP = ("ah-", "vid-")             # 기준선에서 뺄 카메라 키 머리 — 위 머리말
KEEP_KEYS = ("ah-", "vid-", "virat-", "hw-")   # 이미 git 에 있는 키 꼴 — `--anon` 이 그대로 둔다(위 머리말)


def ro(path) -> sqlite3.Connection:
    """읽기 전용. 주소는 `as_uri`(경로의 `#`·`?`·`%` 를 이스케이프) — `file:{as_posix()}` 로 이어 붙이던 때는 `dir#1/test.db` 의 `#`
    뒤가 잘려 `mode=ro` 가 빠지고 빈 파일 `dir` 을 새로 만들었다. 없는 파일이면 sqlite3 가 오류를 낸다.

    **옆에 `-wal` 이 있으면 `mode=ro` 로 WAL 까지 읽는다**(리뷰) — 이 DB 는 WAL 이라 검수 서버가 켜져 있으면 최근 커밋이
    아직 `-wal` 에만 있다. `immutable=1` 은 본 파일만 읽어 그것을 놓쳤다(쓰는 도중의 본 파일을 읽을 수도 있었다). `-wal` 이 없으면
    모든 커밋이 본 파일에 있으니 전처럼 `immutable=1`(파일을 아예 건드리지 않는다 — 보관 폴더의 옛 DB)."""
    p = Path(path).resolve()
    if p.with_name(p.name + "-wal").exists():
        con = None
        try:
            con = sqlite3.connect(p.as_uri() + "?mode=ro", uri=True, timeout=30.0)
            con.execute("SELECT count(*) FROM sqlite_master").fetchone()
            con.row_factory = sqlite3.Row
            return con
        except sqlite3.OperationalError as exc:
            # 연 연결은 닫고 넘어간다 — 전에는 읽기에서 실패한 연결을 쥔 채 두어, Windows 에서 그 DB 를 옮기거나 지울 수 없었다
            # (2026-12-09 Gemini 묶음 15 P2-11)
            if con is not None:
                con.close()
            print(f"  [알림] {p.name} 의 WAL 까지 읽지 못해({exc}) 본 파일만 읽습니다 — 최근 커밋이 빠질 수 있다", file=sys.stderr)
    con = sqlite3.connect(p.as_uri() + "?mode=ro&immutable=1", uri=True)
    con.row_factory = sqlite3.Row
    return con


def ro_rows(path, sql: str) -> list[sqlite3.Row]:
    """읽기 전용으로 열어 한 번 읽고 닫는다(Windows 에서 연결을 쥔 채 두면 그 파일을 옮기거나 지울 수 없다)."""
    with closing(ro(path)) as con:
        return con.execute(sql).fetchall()


def load_ref(ref_db, paths_db) -> list[dict]:
    """운영 m 이 배운 이미지 — ref_db 의 approved·train 을 같은 id 의 paths_db 행(이름이 같아야 한다)의 파일 자리로."""
    rows = [dict(r) for r in ro_rows(
        ref_db, "SELECT id, name, source, domain, camera FROM images WHERE status='approved' AND split='train' ORDER BY id")]
    have = {r["id"]: r for r in ro_rows(paths_db, "SELECT id, name, path FROM images")}
    out, lost = [], 0
    for r in rows:
        h = have.get(r["id"])
        if h is None or h["name"] != r["name"]:
            lost += 1
            continue
        out.append({**r, "path": h["path"], "key": f"ref:{r['id']}"})
    if lost:
        print(f"  [알림] 기준 {lost}장은 경로 DB 에서 같은 id·이름을 못 찾아 뺐다")
    return out


def sheet_part(item: dict) -> str:
    """그림 한 장이 어느 시트로 가나 — 밖으로 보내지 않는 그림은 'ah'(Claude 가 열지 않는 시트), 나머지는 'cctv'. 새 데이터의 그림은
    `held`(`mark_held` — `label_qa_claude.held_rule`: ITS 영상으로 자동 등록한 카메라·등록 파일에 없는 키까지)를, 옛 학습 그림은
    `local_only`(출처·키)로 본다 — 옛 DB 의 등록 파일은 보관 폴더에 있고 그때는 ITS 를 넣는 길이 없었다."""
    return "ah" if item.get("held") or local_only(item.get("source"), item.get("camera")) else "cctv"


def pair_part(query: dict, ref: dict) -> str:
    """짝 한 줄이 어느 시트로 가나 — 두 그림 가운데 하나라도 AI Hub 면 'ah'(시트 한 줄에 두 그림이 함께 그려진다)."""
    return "ah" if "ah" in (sheet_part(query), sheet_part(ref)) else "cctv"


def mark_held(items: list[dict], cameras) -> None:
    """새 데이터의 그림마다 `held` — 밖으로 보내지 않는 그림인가(`label_qa_claude.held_rule`, 4차 리뷰: 전에는 `local_only` 만 봐
    ITS 영상으로 자동 등록한 카메라의 그림이 Claude 가 여는 cctv 시트에 들었다). cameras 는 그 DB 의 카메라 등록 파일 자리.
    못 읽으면 멈춘다."""
    held = held_rule(types.SimpleNamespace(cameras=Path(cameras)))
    for it in items:
        it["held"] = held(it.get("source"), it.get("camera"))


def load_query(db) -> list[dict]:
    """지금 DB 의 휴지통 아닌 이미지 전부. source 는 AI Hub 시트를 가르는 데 쓴다(`label_qa_claude.local_only`)."""
    return [{**dict(r), "key": f"q:{r['id']}"} for r in ro_rows(
        db, "SELECT id, name, path, source, camera, status, split FROM images WHERE status<>'trashed' ORDER BY id")]


def open_rgb(path) -> Image.Image:
    with plain_image_open()(path) as im:
        return ImageOps.exif_transpose(im).convert("RGB")


def fit(im: Image.Image, long_side: int, mult: int) -> Image.Image:
    """긴 변을 long_side 로 줄이고(키우지 않는다) 두 변을 mult 의 배수로 — 채우지 않는다."""
    w, h = im.size
    s = min(1.0, long_side / max(w, h))
    nw, nh = max(mult, round(w * s / mult) * mult), max(mult, round(h * s / mult) * mult)
    return im.resize((nw, nh), Image.BILINEAR)


def pool(fmap: np.ndarray, grid: int = GRID) -> tuple[np.ndarray, np.ndarray]:
    """(C, H, W) 지도 → (global (C,), grid (C·g·g,)). H·W 가 grid 보다 작으면 그만큼 되풀이해 늘려 나눈다."""
    c, h, w = fmap.shape
    g = fmap.mean(axis=(1, 2))
    if h < grid or w < grid:
        fmap = np.repeat(np.repeat(fmap, -(-grid // h), axis=1), -(-grid // w), axis=2)
        c, h, w = fmap.shape
    ys = np.linspace(0, h, grid + 1).round().astype(int)
    xs = np.linspace(0, w, grid + 1).round().astype(int)
    cells = [fmap[:, ys[i]:ys[i + 1], xs[j]:xs[j + 1]].mean(axis=(1, 2)) for i in range(grid) for j in range(grid)]
    return g, np.concatenate(cells)


def yolo_maps(paths: list[str], weights: str, imgsz: int, device: str):
    """운영 m 백본 끝(Detect 앞 neck 이 받는 가장 깊은 백본 층)의 지도 — 그림마다 (C, H, W). Ultralytics 의 _predict_once 를 그 층에서 멈춘다."""
    import torch
    from ultralytics import YOLO

    net = YOLO(weights).model.float().eval()
    stop = len(net.yaml["backbone"]) - 1          # 백본의 마지막 층 — yolo26: 10(C2PSA), train_refiner 의 '층 0–10' 과 같다
    dev = torch.device(f"cuda:{device}" if device != "cpu" and torch.cuda.is_available() else "cpu")
    net.to(dev)
    with torch.inference_mode():
        for p in paths:
            im = fit(open_rgb(p), imgsz, 32)
            x = torch.from_numpy(np.asarray(im, dtype=np.float32) / 255.0).permute(2, 0, 1)[None].to(dev)
            y = []
            for m in net.model:
                if m.f != -1:
                    x = y[m.f] if isinstance(m.f, int) else [x if j == -1 else y[j] for j in m.f]
                x = m(x)
                y.append(x if m.i in net.save else None)
                if m.i == stop:
                    break
            yield x[0].float().cpu().numpy()


def dino_maps(paths: list[str], name: str, imgsz: int, device: str):
    """DINOv2 의 패치 토큰 지도 — 그림마다 (C, H/14, W/14). timm 이 있어야 한다(이 PC 의 `.venv` 에는 없다 — 머리말)."""
    import timm
    import torch

    model = timm.create_model(name, pretrained=True, num_classes=0, dynamic_img_size=True).eval()
    dev = torch.device(f"cuda:{device}" if device != "cpu" and torch.cuda.is_available() else "cpu")
    model.to(dev)
    mean = torch.tensor([0.485, 0.456, 0.406]).view(3, 1, 1)
    std = torch.tensor([0.229, 0.224, 0.225]).view(3, 1, 1)
    skip = getattr(model, "num_prefix_tokens", 1)
    with torch.inference_mode():
        for p in paths:
            im = fit(open_rgb(p), imgsz, 14)
            x = (torch.from_numpy(np.asarray(im, dtype=np.float32) / 255.0).permute(2, 0, 1) - mean) / std
            tok = model.forward_features(x[None].to(dev))[0, skip:]          # (H·W, C)
            h, w = im.height // 14, im.width // 14
            yield tok.float().cpu().numpy().T.reshape(-1, h, w)


def model_id(features: str, args) -> str:
    """임베딩을 만든 모델 — 가중치 파일이면 자리·크기·수정 시각, 아니면(timm 이름·yaml) 이름 그대로."""
    name = str(args.weights if features == "yolo" else args.dino)
    p = Path(name)
    if p.is_file():
        st = p.stat()
        return f"{features}|{p.resolve()}|{st.st_size}|{st.st_mtime_ns}"
    return f"{features}|{name}"


def embed_all(items: list[dict], features: str, args, cache: Path) -> dict[str, dict[str, np.ndarray]]:
    """{key: {'global', 'grid'}} — 캐시는 **같은 모델**(`model_id`)이고 그림의 경로·크기·수정 시각이 같을 때만 다시 쓴다.
    캐시 이름은 특징 종류·긴 변뿐이라, 모델을 적어 두지 않던 때는 `--weights` 를 바꿔도 옛 모델의 임베딩을 그대로 썼다
    (리뷰). 모델이 다르거나 적혀 있지 않은 옛 캐시는 버리고 새로 만든다."""
    def stamp(p):
        st = os.stat(p)
        return f"{p}|{st.st_size}|{int(st.st_mtime)}"

    mid = model_id(features, args)
    have: dict[str, dict[str, np.ndarray]] = {}
    if cache.exists():
        # 다 읽고 닫는다 — 열어 둔 채 같은 파일에 다시 쓰면 Windows 가 막는다
        with np.load(cache, allow_pickle=False) as z:
            was = str(z["model"]) if "model" in z.files else None
            if was == mid:
                for k, s, g, gr in zip(z["keys"].tolist(), z["stamps"].tolist(), z["global"], z["grid"]):
                    have[s] = {"global": g, "grid": gr, "key": k}
            else:
                print(f"  [알림] 캐시 {cache.name} 는 다른 모델({was or '적혀 있지 않음'})로 만든 것이라 쓰지 않고 새로 만든다")
    out, todo = {}, []
    for it in items:
        s = stamp(it["path"])
        if s in have:
            out[it["key"]] = have[s]
        else:
            todo.append((it, s))
    if todo:
        maps = (yolo_maps if features == "yolo" else dino_maps)(
            [it["path"] for it, _ in todo], args.weights if features == "yolo" else args.dino, args.imgsz, args.device)
        for n, ((it, s), fmap) in enumerate(zip(todo, maps), 1):
            g, gr = pool(fmap)
            out[it["key"]] = have[s] = {"global": g, "grid": gr, "key": it["key"]}
            if n % 100 == 0 or n == len(todo):
                print(f"\r  임베딩 {n}/{len(todo)}", end="", flush=True)
        print()
        stamps = list(have)
        # 옆 이름에 다 쓴 뒤 바꿔 끼운다 — 도중에 멈춰도 옛 캐시가 그대로다. 파일 객체로 넘긴다(경로로 주면 np.savez 가 .npz 를 붙인다)
        tmp = cache.with_name(cache.name + ".tmp")
        with open(tmp, "wb") as fh:
            np.savez(fh, model=np.array(mid), keys=np.array([have[s]["key"] for s in stamps]), stamps=np.array(stamps),
                     **{"global": np.stack([have[s]["global"] for s in stamps]),
                        "grid": np.stack([have[s]["grid"] for s in stamps])})
        os.replace(tmp, cache)
    return out


def center(*sets: np.ndarray) -> list[np.ndarray]:
    """정규화 → 모든 세트를 합친 평균을 빼고 → 다시 정규화(legacy_groups 와 같은 까닭 — 원 임베딩은 서로 너무 비슷하다)."""
    norm = [s / np.linalg.norm(s, axis=1, keepdims=True).clip(1e-8) for s in sets]
    mu = np.concatenate(norm).mean(0)
    return [(s - mu) / np.linalg.norm(s - mu, axis=1, keepdims=True).clip(1e-8) for s in norm]


def nearest(q: np.ndarray, r: np.ndarray, exclude: np.ndarray | None = None, step: int = 512) -> tuple[np.ndarray, np.ndarray]:
    """q 의 줄마다 r 에서 가장 가까운 줄(코사인 — 이미 정규화돼 있다)의 번호와 유사도. exclude[i, j] 가 참인 짝은 견주지 않는다."""
    idx = np.empty(len(q), dtype=int)
    sim = np.empty(len(q), dtype=np.float32)
    for i in range(0, len(q), step):
        s = q[i:i + step] @ r.T
        if exclude is not None:
            s = np.where(exclude[i:i + step], -np.inf, s)
        idx[i:i + step] = s.argmax(1)
        sim[i:i + step] = s.max(1)
    return idx, sim


def calibrate(emb: np.ndarray, cams: list[str | None]) -> dict:
    """새 데이터 안의 기준선 — 같은 카메라의 다른 그림(양성)과 다른 카메라(음성)의 가장 가까운 유사도 분포와 문턱."""
    ok = np.array([bool(c) and not c.startswith(CALIB_SKIP) for c in cams])
    n_cam = Counter(c for c, k in zip(cams, ok) if k)
    use = np.array([k and n_cam[c] >= 2 for c, k in zip(cams, ok)])
    if use.sum() < 4 or len({c for c, u in zip(cams, use) if u}) < 2:
        return {"n": int(use.sum()), "threshold": None, "note": "같은 카메라 그림이 둘 이상인 카메라가 둘 넘게 있어야 잰다"}
    e = emb[use]
    cs = np.array([c for c, u in zip(cams, use) if u])
    same = cs[:, None] == cs[None, :]
    eye = np.eye(len(e), dtype=bool)
    _, pos = nearest(e, e, exclude=~same | eye)
    _, neg = nearest(e, e, exclude=same)
    t = float(np.percentile(pos, POS_PCT))
    n99 = float(np.percentile(neg, NEG_PCT))
    return {"n": int(len(e)), "cameras": int(len(set(cs.tolist()))), "threshold": round(t, 4),
            "pos": {p: round(float(np.percentile(pos, p)), 4) for p in (5, 25, 50, 75, 95)},
            "neg": {p: round(float(np.percentile(neg, p)), 4) for p in (50, 90, 95, 99)},
            "neg_p99": round(n99, 4), "separable": t > n99,
            "neg_over_threshold": round(float((neg >= t).mean()), 4)}


def by_camera(query: list[dict], ref: list[dict], idx: np.ndarray, sim: np.ndarray, t: float | None) -> list[dict]:
    """카메라마다 — 장수·문턱을 넘은 장수·가장 높은 유사도·그 짝의 옛 출처·도메인."""
    groups: dict[str, list[int]] = defaultdict(list)
    for i, q in enumerate(query):
        groups[q["camera"] or "(출처 없음)"].append(i)
    out = []
    for cam, ii in groups.items():
        best = max(ii, key=lambda i: sim[i])
        r = ref[idx[best]]
        out.append({"camera": cam, "n": len(ii), "over": int(sum(1 for i in ii if t is not None and sim[i] >= t)),
                    "max": round(float(sim[best]), 4), "median": round(float(np.median(sim[ii])), 4),
                    "nearest_source": r["source"], "nearest_domain": r["domain"], "nearest_camera": r["camera"]})
    return sorted(out, key=lambda d: (-d["over"], -d["max"]))


def anonymize(summary: dict, labels: dict[str, str] | None = None) -> tuple[dict, dict[str, str]]:
    """저장소에 옮길 요약 — `KEEP_KEYS` 꼴이 아닌 카메라 키를 `c01`·`c02` … 로 바꾼 사본과 {키: 번호}. labels 를 주면 그 대응을
    이어 쓴다(특징이 다른 요약끼리 같은 카메라가 같은 번호). 번호는 요약에 나오는 차례(카메라별 표 — 겹친 것부터)."""
    labels = dict(labels or {})

    def label(k):
        if not k or k.startswith(KEEP_KEYS) or k.startswith("("):
            return k
        if k not in labels:
            labels[k] = f"c{len(labels) + 1:02d}"
        return labels[k]

    out = json.loads(json.dumps(summary))
    for kind in out["kinds"].values():
        for r in kind["by_camera"]:
            r["camera"] = label(r["camera"])
            r["nearest_camera"] = label(r["nearest_camera"])
    return out, labels


def font(size: int):
    for name in ("malgun.ttf", "NanumGothic.ttf", "AppleGothic.ttf", "DejaVuSans.ttf"):
        try:
            return ImageFont.truetype(name, size)
        except OSError:
            continue
    return ImageFont.load_default()


def sheet(pairs: list[tuple[dict, dict, float, float]], title: str, path: Path, w: int = 360) -> None:
    """한 줄에 (새 그림 | 가장 가까운 옛 학습 그림) — 위에 유사도·카메라."""
    if not pairs:
        return
    h = w * 9 // 16 + 22
    canvas = Image.new("RGB", (w * 2 + 12, 30 + h * len(pairs)), (24, 24, 24))
    d = ImageDraw.Draw(canvas)
    f = font(14)
    d.text((6, 6), title, fill=(255, 255, 255), font=f)
    for k, (q, r, s_glob, s_grid) in enumerate(pairs):
        y = 30 + k * h
        for j, it in enumerate((q, r)):
            try:
                im = open_rgb(it["path"])
                im.thumbnail((w, w * 9 // 16))
                canvas.paste(im, (j * (w + 12), y + 20))
            except Exception as exc:  # noqa: BLE001 — 시트 한 칸이 못 열려도 나머지는 만든다
                d.text((j * (w + 12) + 4, y + 40), f"못 엶: {type(exc).__name__}", fill=(255, 120, 120), font=f)
        d.text((4, y + 2), f"새 {q['camera'] or '-'} #{q['id']}  |  옛 학습 #{r['id']} {r['source']}/{r['domain'] or '-'}"
                           f"  ·  global {s_glob:.3f} grid {s_grid:.3f}", fill=(255, 220, 120), font=f)
    canvas.save(path, quality=88)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="옛 학습 데이터와 새 데이터가 같은 장소를 찍었는지 — 이미지 임베딩으로 (DB 읽기 전용).")
    ap.add_argument("--config", default=None, help="새 데이터의 설정(기본 저장소 config.yaml)")
    ap.add_argument("--query-db", default=None, help="새 데이터 DB 를 바로(주면 --config 를 읽지 않는다)")
    ap.add_argument("--ref-db", default=REF_DB)
    ap.add_argument("--ref-paths-db", default=REF_PATHS_DB)
    ap.add_argument("--features", choices=("yolo", "dinov2"), default="yolo")
    ap.add_argument("--weights", default=str(ROOT / "models" / "best.pt"), help="yolo 특징의 가중치(기본 운영 m)")
    ap.add_argument("--dino", default=DINO, help="dinov2 특징의 timm 모델 이름")
    ap.add_argument("--imgsz", type=int, default=None, help="긴 변(기본 yolo 640 · dinov2 448)")
    ap.add_argument("--device", default="0")
    ap.add_argument("--out", default=r"C:\datasets\embed_overlap")
    ap.add_argument("--sheet-pairs", type=int, default=24, help="시트 한 장의 짝 수")
    ap.add_argument("--anon", action="store_true", help="카메라 키를 번호로 바꾼 요약(.anon.json)도 쓴다 — 저장소에는 이것만")
    args = ap.parse_args(argv)
    args.imgsz = args.imgsz or (640 if args.features == "yolo" else 448)

    if args.query_db is None:
        from autolabel.config import Config
        qcfg = Config.load(args.config)
        args.query_db, cameras = qcfg.db, qcfg.cameras
    else:
        cameras = Path(args.query_db).parent / "cameras.yaml"     # 등록 파일의 기본 자리(DB 옆 — Config.cameras)
    out = Path(args.out)
    (out / "sheets").mkdir(parents=True, exist_ok=True)
    ref = [r for r in load_ref(args.ref_db, args.ref_paths_db) if Path(r["path"]).is_file()]
    query = [q for q in load_query(args.query_db) if Path(q["path"]).is_file()]
    mark_held(query, cameras)
    if not ref or not query:
        # 견줄 것이 없으면 여기서 멈춘다 — 그대로 가면 빈 배열로 임베딩·견주기를 하다 알아보기 어려운 오류가 났다
        print(f"[멈춤] {'기준(옛 학습 데이터)' if not ref else '새 데이터'} 가운데 파일이 있는 이미지가 없습니다 — "
              f"{'--ref-db·--ref-paths-db' if not ref else '--query-db·--config'} 를 볼 것", file=sys.stderr)
        return 1
    tag = args.features if args.features == "yolo" else f"dinov2_{args.dino.split('.')[0]}"
    print(f"기준(운영 m 이 배운 옛 이미지) {len(ref)}장 · 새 데이터 {len(query)}장 · 특징 {tag} {args.imgsz}")
    emb = embed_all(ref + query, args.features, args, out / f"emb_{tag}_{args.imgsz}.npz")

    result = {"features": tag, "imgsz": args.imgsz, "ref": len(ref), "query": len(query), "grid": GRID, "kinds": {}}
    sims, cen = {}, {}
    for kind in ("global", "grid"):
        r, q = center(np.stack([emb[x["key"]][kind] for x in ref]), np.stack([emb[x["key"]][kind] for x in query]))
        cen[kind] = (r, q)
        cal = calibrate(q, [x["camera"] for x in query])
        idx, sim = nearest(q, r)
        t = cal.get("threshold")
        sims[kind] = (idx, sim)
        result["kinds"][kind] = {
            "calibration": cal,
            "over_threshold": int((sim >= t).sum()) if t is not None else None,
            "query_to_ref": {p: round(float(np.percentile(sim, p)), 4) for p in (50, 90, 99)},
            "by_camera": by_camera(query, ref, idx, sim, t)}
        print(f"  [{kind}] 문턱 {t} (같은 카메라 양성 5% · 다른 카메라 음성 99% {cal.get('neg_p99')} — "
              f"{'가를 수 있다' if cal.get('separable') else '이 특징으로는 같은 장소를 못 가른다'}) · "
              f"옛 학습 그림과 문턱을 넘은 새 그림 {result['kinds'][kind]['over_threshold']}장")

    with open(out / f"pairs_{tag}.csv", "w", encoding="utf-8", newline="") as fh:
        wr = csv.writer(fh)
        wr.writerow(["query_id", "camera", "status", "query_path", "ref_id_global", "sim_global", "ref_id_grid", "sim_grid",
                     "ref_path_grid", "ref_source", "ref_domain"])
        for i, x in enumerate(query):
            rg, rr = ref[sims["global"][0][i]], ref[sims["grid"][0][i]]
            wr.writerow([x["id"], x["camera"], x["status"], x["path"], rg["id"], round(float(sims["global"][1][i]), 4),
                         rr["id"], round(float(sims["grid"][1][i]), 4), rr["path"], rr["source"], rr["domain"]])
    (out / f"summary_{tag}.json").write_text(json.dumps(result, ensure_ascii=False, indent=1), encoding="utf-8")
    if args.anon:
        lab_path = out / "camera_labels.json"
        old = json.loads(lab_path.read_text(encoding="utf-8")) if lab_path.exists() else {}
        anon, labels = anonymize(result, old)
        (out / f"summary_{tag}.anon.json").write_text(json.dumps(anon, ensure_ascii=False, indent=1), encoding="utf-8")
        lab_path.write_text(json.dumps(labels, ensure_ascii=False, indent=1), encoding="utf-8")

    # 시트 — 문턱을 넘은 짝(grid 로 높은 순)·그 아래 가장 높은 짝, AI Hub 는 따로(사람만 본다 — Claude 는 이름에 ah 가 든 시트를
    # 열지 않는다). 가르는 규칙은 밖으로 보내지 않는 규칙과 같다(새 데이터는 `label_qa_claude.held_rule` — ITS 영상·등록 파일에 없는
    # 키까지, 4차 리뷰 · 옛 학습 그림은 `local_only` — 출처 aihub_pm·aihub_mv 이거나 키가
    # ah- 로 시작, 2026-12-01 Gemini 리뷰 묶음 10: 전에는 키 머리만 봐서 출처만 AI Hub 인 그림이 cctv 시트에 섞일 수 있었다).
    # 짝의 **두 그림 다** 본다 — 오른쪽(옛 학습 그림)이 AI Hub 여도 ah 시트로(같은 날 리뷰: 새 그림 쪽만 봤다). 한 줄의 두 유사도는
    # 그 짝의 것이다 — 전에는 다른 특징의 수치를 그 특징이 고른 **다른** 옛 그림과의 유사도로 적었다(같은 날 리뷰)
    def pair_sims(i: int, j: int) -> tuple[float, float]:
        return tuple(float(cen[k][1][i] @ cen[k][0][j]) for k in ("global", "grid"))

    for kind in ("grid", "global"):
        idx, sim = sims[kind]
        t = result["kinds"][kind]["calibration"].get("threshold")
        order = np.argsort(-sim)
        for part in ("cctv", "ah"):
            ii = [i for i in order.tolist() if pair_part(query[i], ref[idx[i]]) == part]
            top = [(query[i], ref[idx[i]], *pair_sims(i, int(idx[i]))) for i in ii[:args.sheet_pairs]]
            sheet(top, f"{tag} {kind} 가장 가까운 짝 {len(top)}개 ({part}) — 문턱 {t}",
                  out / "sheets" / f"{tag}_{kind}_{part}_top.jpg")
    print(f"끝: {out} (summary_{tag}.json · pairs_{tag}.csv · sheets/)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
