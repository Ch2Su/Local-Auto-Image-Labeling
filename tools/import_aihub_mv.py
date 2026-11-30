"""AI Hub '다각도 CCTV 생활안전 데이터'(MV) 영상의 키프레임을 **검수 대기(pending)** 로 넣는다 — 운영 모델 예측 + AI Hub 의
주인공 박스를 단서로 보탠 후보.

**사용자 결정(2026-11-30).** 장소 번호(`cctv_distribution`) 하나 = 카메라 키 하나, 새 도구, 시범 120장(장소 15곳 × 8장) — 먼저
보기만으로 대조 시트를 만들어 사용자가 박스 뜻·비식별화·야간을 본 뒤 넣는다. 조사 수치는 docs/provenance.md '공개 데이터셋' 의
같은 이름 항목.

**데이터.** `<root>/{Training,Validation}/01.원천데이터/*.zip`(mp4) 과 `02.라벨링데이터/*.zip`(사건마다 Json 하나). 한 사건을
카메라 둘(c1·c2)이 같은 시각에 찍었고, 영상(카메라)마다 키프레임 3장(`evidence.<view>.frame_id`)에 사건 주인공 박스가 1개씩
있다(`obj_bbox` 픽셀 xyxy, 이름은 늘 `human`). 차·보행자·세워 둔 탈것·두 번째 탑승자는 라벨돼 있지 않다 — 그래서 AI Hub 박스를
그대로 넣지 않는다. AI Hub 의 Training/Validation 은 장소로 나뉘지 않아(15곳이 양쪽에 다 있다) 그 분할은 쓰지 않고 둘 다 읽는다.

**왜 장소째 키인가.** 라벨에 카메라 번호가 없다. 영상마다 있는 것은 장소 번호(P1–P18), 카메라 모델명(3종), 촬영 배치
(`cctv_angle`)뿐이고 — c1·c2 는 늘 같은 장소·같은 배치이고, 같은 사건의 두 카메라가 같은 모델인 것이 884건이라 (장소, 모델,
배치)로도 한 대를 못 가린다. 한 장소에 배치가 여럿이라 촬영마다 카메라를 옮긴 것으로 보인다. 영상·프레임마다 키를 주면 같은
장소의 다른 각도가 train 과 test 로 갈리고, dHash·`same_camera` 로는 그 둘이 안 이어진다. 그래서 장소 하나를 키 하나
(`ah-NNNN`, kind dataset, place `AI Hub 다각도 CCTV <P>`)로 등록한다 — '카메라 = 화면 하나' 를 벗어나는 대신 같은 장소가 한
분할에만 든다. 다시 돌리면 같은 place 글의 키를 다시 쓴다(`place_keys`). **다른 장소 번호가 실제로는 같은 자리일 수 있다**
(같은 교차로의 다른 모퉁이) — 고른 프레임끼리 `same_camera` 로 견줘 장소가 다른데 같은 자리로 보이는 짝을 알린다(`cross_pairs` —
건너뛰지는 않는다. 그 그림을 사람이 보고 같으면 키를 합친다).
**같은 날 사용자가 시트로 P1 이 위치가 다른 카메라 둘임을 보고도 장소째 키를 유지하기로 했다('장소째 키 유지').** 그 둘은 라벨의
`view`(c1/c2)와 정확히 맞았다 — c1 여섯 장은 모델명 셋·배치 둘이 섞였는데도 한 위치였다(P1 8장만 봤다). 그래서 **이 키들에서는
'카메라 = 화면 하나' 를 전제로 한 기능을 쓰지 말 것**: 같은 자리 일괄 수정(출처 있는 이미지는 카메라가 같으면 grp 가 한 묶음이라
다른 화면의 같은 픽셀 자리 박스를 끌어온다)·가릴 영역 템플릿(카메라별이라 다른 화면에 걸린다). 화면은 이름의 `_c1_`/`_c2_` 로 안다.

**박스.** 주인공 박스는 세로/가로 비 중앙값이 오토바이 1.44·킥보드 1.92 로 서 있는 사람 하나보다 넓어 PM 데이터처럼 **탄 사람 +
탈것 한 박스**로 보고, `import_aihub_pm` 의 단서 규칙(`plan_hints` — 모델이 그 안에서 탈것·탄 사람을 못 찾았으면 어림한 자리에
후보, 모델 탈것 클래스가 AI Hub 종류와 다르면 클래스만 바꾼다)을 그대로 쓴다. 2026-11-30 의 시범 120장에서 운영 모델 박스와
견주니 겹친 사람 박스(69장)는 중앙값 100%·p10 97% 가, 탈것 박스(57장)는 중앙값 100%·p10 99% 가 AI Hub 박스 안에 들었고, AI Hub
박스 높이는 사람 박스의 1.52배(중앙값)로 아래로 더 내려가 탈것 아래 끝을 덮었다(탈것 아래 끝이 AI Hub 아래 끝보다 그 높이의 8%
위) — 탄 사람 + 탈것 한 박스가 맞다(그림으로는 사람이 시트로 볼 것). 틀리면 `--no-hints`(모델 예측만, 시트에는 AI Hub 박스를
회색으로 그대로 그린다). 그 120장에서 운영 모델은 탄 사람을 51장·탈것을 63장에서 못 찾았다 — 후보 박스가 많다. 탈것 종류는 사건 종류로
정하고(인도 주행 셋·킥보드 2인), 헬멧 두 묶음은 사건의 CoT 글에 탈것 낱말이 하나만 나올 때 그것으로 정한다(98% 가 오토바이 —
둘 이상이거나 없으면 그 사건은 고르지 않는다, `kind_of`). 박스는 화면 안으로 자르고, 숫자가 아니거나 화면 안에 넓이의 반도 안
남는 박스의 키프레임은 버린다.

**고르는 법.** 장소마다 `--per-place`(8)장. 장소 안에서 사건 종류를 번갈아(종류 순서와 종류 안의 사건 순서는 `--seed` 로 섞는다)
사건 하나에 한 장 — 카메라(c1·c2)와 키프레임(박스 높이 `--min-height` 80px 이상)은 섞어서 하나. 후보를 하나씩
1. 영상을 zip 에서 임시 폴더로 풀어(deflate 라 그 항목을 처음부터 푼다 — 평균 60MB) 그 프레임(`CAP_PROP_POS_FRAMES`, 라벨의 번호를
   0 부터 센 것으로 본다 — 30fps 라 한 프레임 어긋나도 단서 박스에는 상관없다)을 읽고, 화면 크기가 라벨과 다르면 건너뛴다.
2. 운영 모델(자동 라벨링과 같은 설정)의 예측이 `--max-boxes`(16)개를 넘으면 건너뛴다(붐비는 화면).
3. DB 에 이미 있는 **다른 데이터의** AI Hub 그림(PM 등)과 같은 자리(`same_camera`)면 건너뛴다 — 다른 키로 같은 자리가 들어가지
   않게. 이 도구가 넣은 그림은 장소 키가 같으니 견주지 않는다.
장소의 몫이 차거나, 후보가 떨어지거나, 몫의 `TRIES` 배(적어도 `TRIES_MIN`)를 읽으면 다음 장소로 간다. 이 도구가 전에 넣은
사건(DB 의 이름 — 휴지통 포함, 같은 사건의 다른 카메라도)은 다시 고르지 않는다 — 다시 돌리면 새 사건에서 그만큼 더 넣는다.

**쓰는 것.** 그림은 그 프레임을 JPEG(품질 95)로 `<unlabeled>/<키>/<영상 이름>_f<프레임 5자리>.jpg`(`ms_e3105_c1_f00463.jpg`)에
쓰고, DB 에 source='aihub_mv'·camera·status='pending' 으로 넣은 뒤 domain 을 'cctv' 로 정한다. 촬영 시각은 라벨의 date·time(영상
시작으로 본다) + 프레임/fps 를 한국 시간(+09:00)으로 적는다 — 시작 시각이라는 것은 어림이다. model_version 은 `<가중치>+aihub`.
새 장소의 카메라만 등록한다(`provenance.add_camera` — 쓰기 전 파일은 `backups/cameras_<시각>.yaml` 에 한 번, 고정 분할은 적지
않는다: 11-27 부터 AI Hub 도 분할에 들어간다).

**순서.** 기본은 보기만 한다(파일·DB·등록 파일을 건드리지 않는다 — DB 는 읽기 전용으로 연다). 고르고, 풀고, 추론까지 해서 셈과
대조 시트 `<DB 폴더>/aihub_mv/preview_<시각>_NN.jpg`·목록 `preview_<시각>.tsv` 를 보인다. `--apply` 면 DB 를
`labeling.db.bak_aihubmv_<시각>` 으로 떠 두고 카메라 등록 → 그림 쓰기 → DB 순으로 쓴다. 도중에 실패하면 이번에 쓴 그림과 등록을
되돌린다. 목록은 `runs/aihub_mv/import_<시각>.tsv`(장소 번호·사건 이름뿐 — 지명은 없다). 추론은 기본 CPU(`--device 0` 으로 GPU —
학습이 돌고 있으면 쓰지 말 것).

**주의.**
- `labeler.py label --all` 은 검수 대기 이미지를 모델 예측**만**으로 덮어 AI Hub 후보를 지운다 — 쓰지 말 것.
- **약관(AI Hub 데이터 이용정책):** 인공지능 학습용으로만, 승인 없는 제3자 제공 금지, 국외 반출은 수행기관·NIA 합의 필요. 이
  그림(카메라 `ah-*`·출처 `aihub_mv` — `label_qa_claude.local_only` 가 막는다)을 git·Runpod·Roboflow 로 올리지 말 것.
- **Claude 는 이 도구가 만든 대조 시트와 넣은 그림을 열지 않는다**(11-23 사용자 결정 — 셈·목록으로 확인하고 시트는 경로만 알린다).
- 간판·표지판에 실제 상호·지명이 보일 수 있다 — 카메라 키·문서·커밋에 옮기지 말 것.

    python tools/import_aihub_mv.py                       # 무엇을 넣을지 보기만 (대조 시트)
    python tools/import_aihub_mv.py --device 0 --apply    # 시범 120장 (장소 15곳 × 8)
    python tools/import_aihub_mv.py --per-place 4         # 장소마다 4장
    python tools/import_aihub_mv.py --places P1,P6        # 그 장소만
"""

from __future__ import annotations

import argparse
import collections
import json
import math
import os
import random
import re
import shutil
import sys
import tempfile
import zipfile
from contextlib import contextmanager
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))   # tools/ -> 저장소 루트
sys.path.insert(0, str(Path(__file__).resolve().parent))               # tools/ — import_aihub_pm

import numpy as np  # noqa: E402

import import_aihub_pm as pm  # noqa: E402
from autolabel.config import Config, resolve  # noqa: E402
from autolabel.grouping import base_name  # noqa: E402
from autolabel.provenance import add_camera, load_cameras, remove_cameras  # noqa: E402
from autolabel.store import Store, copy_db  # noqa: E402
from autolabel.yolo_io import Box  # noqa: E402

AIHUB_ROOT = Path(r"E:\datasets\21.다각도 CCTV 생활안전 데이터\3.개방데이터\2.데이터(NIA)")
SUBSETS = ("Training", "Validation")
VIDEO_DIR, LABEL_DIR = "01.원천데이터", "02.라벨링데이터"
SOURCE = "aihub_mv"          # images.source
ORIGIN = pm.ORIGIN           # boxes.origin — AI Hub 단서로 넣거나 클래스를 바꾼 박스('aihub')
RIGHTS = "AI Hub(NIA) 다각도 CCTV 생활안전 데이터 — AI 학습용으로만, 제3자 제공·국외 반출 금지"
PLACE_TEXT = "AI Hub 다각도 CCTV {}"     # 등록 파일의 place — 다시 돌릴 때 이 글로 장소의 키를 찾는다
PLACE_RE = re.compile(r"^P(\d+)$")
# <사건 종류 2자>_e<번호>_c<카메라>_f<프레임>
NAME_RE = re.compile(r"^([a-z]{2}_e\d+)_(c\d+)_f(\d+)$")
KST = timezone(timedelta(hours=9))
FPS = 30.0                   # 영상이 fps 를 안 줄 때(헤더를 본 셋은 전부 30.0)
JPEG_QUALITY = 95
TRIES, TRIES_MIN = 10, 40    # 장소마다 몫의 TRIES 배(적어도 TRIES_MIN 개) 후보까지 읽어 보고 못 채우면 그만둔다

CLASS_KIND = {"오토바이 인도 주행": "motorcycle", "자전거 인도 주행": "bicycle",
              "전동킥보드 인도 주행": "scooter", "전동킥보드 앞뒤 2인 탑승": "scooter"}
WORD_KIND = (("오토바이", "motorcycle"), ("자전거", "bicycle"), ("킥보드", "scooter"))
SHORT = {"오토바이 인도 주행": "오토바이 인도", "자전거 인도 주행": "자전거 인도", "전동킥보드 인도 주행": "킥보드 인도",
         "전동킥보드 앞뒤 2인 탑승": "킥보드 2인", "이륜 이동수단 운전자 1인 헬멧 미착용": "헬멧 1인",
         "이륜 이동수단 탑승자 일부 또는 전체 헬멧 미착용": "헬멧 탑승자"}

Rect = tuple[float, float, float, float]


# ───────────────────────────── 라벨 ─────────────────────────────

def kind_of(event_class: str, cot: str) -> str | None:
    """사건 종류(+ CoT 글) → 탈것 종류(우리 클래스 이름). 정할 수 없으면 None(그 사건은 고르지 않는다)."""
    if event_class in CLASS_KIND:
        return CLASS_KIND[event_class]
    found = {k for word, k in WORD_KIND if word in cot}
    return found.pop() if len(found) == 1 else None


def place_order(place: str) -> tuple[int, str]:
    m = PLACE_RE.match(place)
    return (int(m.group(1)), place) if m else (10 ** 9, place)


def clean_box(raw, w: int, h: int) -> Rect | None:
    """`[x1, y1, x2, y2]`(픽셀) → 화면 안으로 자른 박스. 숫자가 아니거나 크기가 0 이하거나 화면 안에 넓이의 반도 안 남으면 None."""
    if not isinstance(raw, (list, tuple)) or len(raw) != 4:
        return None
    if not all(isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v) for v in raw):
        return None
    x1, y1, x2, y2 = (float(v) for v in raw)
    if x2 <= x1 or y2 <= y1:
        return None
    cx1, cy1, cx2, cy2 = max(0.0, x1), max(0.0, y1), min(float(w), x2), min(float(h), y2)
    if cx2 <= cx1 or cy2 <= cy1 or (cx2 - cx1) * (cy2 - cy1) < pm.CLIP_KEEP * (x2 - x1) * (y2 - y1):
        return None
    return (cx1, cy1, cx2, cy2)


@dataclass(frozen=True)
class View:
    """한 사건을 찍은 카메라 하나(영상 하나)."""
    subset: str                     # 'Training' · 'Validation'
    event: str                      # 'ms_e3105'
    view: str                       # 'c1'
    file: str                       # 'ms_e3105_c1.mp4'
    place: str                      # 'P6'
    event_class: str
    kind: str | None
    w: int
    h: int
    start: datetime | None          # 라벨의 date·time(한국 시간) — 영상 시작으로 본다
    keys: tuple[tuple[int, Rect], ...]   # (키프레임 번호, 주인공 박스) — 쓸 수 있는 것만

    @property
    def stem(self) -> str:
        return self.file[:-4] if self.file.lower().endswith(".mp4") else self.file


def _start(v: dict) -> datetime | None:
    try:
        return datetime.strptime(f"{v.get('date')} {v.get('time')}", "%Y-%m-%d %H:%M:%S").replace(tzinfo=KST)
    except (TypeError, ValueError):
        return None


def parse_event(data: bytes, subset: str, name: str, why: collections.Counter) -> list[View]:
    """사건 Json 하나 → 카메라마다 View. 못 읽으면 [] 와 이유."""
    try:
        d = json.loads(data.decode("utf-8-sig"))
        ann = d["annotations"]
        videos = d["videos"]
        event_class = str(ann.get("event_class") or "")
    except Exception:
        why["Json 을 못 읽음"] += 1
        return []
    event = Path(name).stem
    caps = ann.get("caption") or {}
    cot = " ".join(str(s) for c in caps.values() if isinstance(c, dict)
                   for s in (c.get("cot") or {}).values()) if isinstance(caps, dict) else ""
    kind = kind_of(event_class, cot)
    evidence = ann.get("evidence") or {}
    out: list[View] = []
    for v in videos if isinstance(videos, list) else []:
        try:
            view, file, place = str(v["view"]), str(v["filename"]), str(v["cctv_distribution"])
            w, h = int(v["width"]), int(v["height"])
        except (KeyError, TypeError, ValueError):
            why["영상 칸이 모자람"] += 1
            continue
        e = evidence.get(view) if isinstance(evidence, dict) else None
        e = e if isinstance(e, dict) else {}
        keys = []
        for frame, box in zip(e.get("frame_id") or [], e.get("obj_bbox") or []):
            r = clean_box(box, w, h)
            if r is None or not isinstance(frame, int) or isinstance(frame, bool) or frame < 0:
                why["버린 키프레임(박스·번호)"] += 1
                continue
            keys.append((frame, r))
        out.append(View(subset, event, view, file, place, event_class, kind, w, h, _start(v), tuple(keys)))
    return out


def read_labels(root: Path) -> tuple[list[View], collections.Counter]:
    """`<root>/<Training|Validation>/02.라벨링데이터` 의 zip(과 풀어 둔 Json) → View 목록, 버린 이유별 수."""
    why: collections.Counter = collections.Counter()
    out: list[View] = []
    for subset in SUBSETS:
        d = root / subset / LABEL_DIR
        if not d.is_dir():
            continue
        for zp in sorted(d.glob("*.zip")):
            with zipfile.ZipFile(zp) as z:
                for name in sorted(n for n in z.namelist() if n.lower().endswith(".json")):
                    out += parse_event(z.read(name), subset, name, why)
        for p in sorted(d.rglob("*.json")):
            out += parse_event(p.read_bytes(), subset, p.name, why)
    seen: set[tuple[str, str]] = set()
    uniq: list[View] = []
    for v in out:                                   # zip 과 풀어 둔 Json 에 같은 사건이 있으면 하나만
        if (v.event, v.view) in seen:
            why["같은 영상이 또 있음"] += 1
            continue
        seen.add((v.event, v.view))
        uniq.append(v)
    return uniq, why


# ───────────────────────────── 영상 ─────────────────────────────

class Videos:
    """원천 영상을 읽는다 — `01.원천데이터` 의 zip 안이나 풀어 둔 폴더에서, 이름(`ms_e3105_c1.mp4`)으로 찾는다.
    OpenCV 는 한글 경로를 못 여는 일이 있어 늘 ASCII 이름의 임시 파일로 옮겨 연다."""

    def __init__(self, root: Path):
        self.root = root
        self._index: dict[str, tuple[Path, str | None]] | None = None
        self._open: dict[Path, zipfile.ZipFile] = {}
        self.dupes = 0
        self.tmp = Path(tempfile.mkdtemp(prefix="aihub_mv_"))

    def index(self) -> dict[str, tuple[Path, str | None]]:
        if self._index is None:
            idx: dict[str, tuple[Path, str | None]] = {}
            for subset in SUBSETS:
                d = self.root / subset / VIDEO_DIR
                if not d.is_dir():
                    continue
                for zp in sorted(d.glob("*.zip")):
                    with zipfile.ZipFile(zp) as z:
                        for n in z.namelist():
                            if n.lower().endswith(".mp4"):
                                self.dupes += Path(n).name in idx
                                idx.setdefault(Path(n).name, (zp, n))
                for p in sorted(d.rglob("*.mp4")):
                    self.dupes += p.name in idx
                    idx.setdefault(p.name, (p, None))
            self._index = idx
        return self._index

    def has(self, file: str) -> bool:
        return file in self.index()

    def frame(self, file: str, frame: int) -> tuple[np.ndarray, float] | None:
        """영상 이름·프레임 번호(0 부터) → (BGR 배열, fps). 없거나 못 읽으면 None."""
        import cv2

        hit = self.index().get(file)
        if hit is None:
            return None
        src, member = hit
        local = self.tmp / "clip.mp4"
        try:
            if member is None:
                shutil.copyfile(src, local)
            else:
                z = self._open.get(src)
                if z is None:
                    z = self._open[src] = zipfile.ZipFile(src)
                with z.open(member) as fi, local.open("wb") as fo:     # zipfile 이 CRC 를 확인한다
                    shutil.copyfileobj(fi, fo, 1 << 20)
            cap = cv2.VideoCapture(str(local))
            try:
                if not cap.isOpened():
                    return None
                fps = cap.get(cv2.CAP_PROP_FPS) or FPS
                cap.set(cv2.CAP_PROP_POS_FRAMES, frame)
                ok, img = cap.read()
            finally:
                cap.release()
            return (img, float(fps)) if ok and img is not None else None
        finally:
            local.unlink(missing_ok=True)

    def close(self) -> None:
        for z in self._open.values():
            z.close()
        self._open.clear()
        shutil.rmtree(self.tmp, ignore_errors=True)


# ───────────────────────────── 고르기 ─────────────────────────────

@dataclass
class Pick:
    """고른 프레임 하나. `pm.write_sheets` 가 쓰는 속성(bucket·stem·data·w·h·pm·boxes·camera)을 같은 이름으로 둔다."""
    view: View
    frame: int
    data: bytes                     # JPEG
    w: int
    h: int
    pm: list                        # AI Hub 박스(pm.PM — 탄 사람 + 탈것으로 본다), 시트에 회색으로
    preds: list
    boxes: list[Box]
    score: float
    hints: pm.Hints
    scene: pm.Scene
    captured_at: str | None
    camera: str = ""

    @property
    def place(self) -> str:
        return self.view.place

    @property
    def stem(self) -> str:
        return f"{self.view.stem}_f{self.frame:05d}"

    @property
    def bucket(self) -> str:
        return f"{self.view.place} {SHORT.get(self.view.event_class, self.view.event_class)}"


def captured(view: View, frame: int, fps: float) -> str | None:
    if view.start is None:
        return None
    dt = view.start + timedelta(seconds=frame / (fps or FPS))
    return dt.isoformat(timespec="milliseconds" if dt.microsecond else "seconds")


def event_order(views: list[View], rng: random.Random, *, min_height: float, taken: set[str],
                places: set[str] | None = None) -> dict[str, list[list[View]]]:
    """{장소: [사건마다 쓸 수 있는 카메라들, …]} — 장소 안에서 사건 종류를 번갈아 늘어놓는다(종류 순서·종류 안의 순서는 섞는다).
    taken(이미 넣은 사건)·탈것 종류를 모르는 사건·주인공 박스가 min_height 보다 작은 키프레임뿐인 카메라는 뺀다."""
    by_event: dict[str, list[View]] = collections.defaultdict(list)
    for v in views:
        if v.kind is None or v.event in taken or (places and v.place not in places):
            continue
        if any(r[3] - r[1] >= min_height for _, r in v.keys):
            by_event[v.event].append(v)
    by_place: dict[str, dict[str, list[str]]] = collections.defaultdict(lambda: collections.defaultdict(list))
    for event, vs in sorted(by_event.items()):
        by_place[vs[0].place][vs[0].event_class].append(event)
    out: dict[str, list[list[View]]] = {}
    for place in sorted(by_place, key=place_order):
        classes = sorted(by_place[place])
        rng.shuffle(classes)
        queues = []
        for c in classes:
            q = list(by_place[place][c])
            rng.shuffle(q)
            queues.append(q)
        seq: list[list[View]] = []
        while any(queues):
            for q in queues:
                if q:
                    seq.append(sorted(by_event[q.pop(0)], key=lambda v: v.view))
        out[place] = seq
    return out


@contextmanager
def cv_threads():
    """고르기·짝 견주기 동안만 OpenCV 스레드를 되돌린다 — import_aihub_pm.choose 와 같은 까닭(Ultralytics 가 import 때 하나로
    줄여, 그대로면 특징점 정합이 3배쯤 느리다)."""
    import cv2

    threads = cv2.getNumThreads()
    cv2.setNumThreads(max(1, min(16, os.cpu_count() or 1)))
    try:
        yield cv2
    finally:
        cv2.setNumThreads(threads)


def choose(order: dict[str, list[list[View]]], videos: Videos, lab: pm.Labeler, rng: random.Random, *,
           per_place: int, min_height: float, max_boxes: int, foreign: list[pm.Scene], hints: bool = True,
           log=print) -> tuple[list[Pick], dict[str, collections.Counter]]:
    """장소마다 per_place 장. foreign(다른 데이터의 AI Hub 화면)과 같은 자리인 프레임은 건너뛴다."""
    picks: list[Pick] = []
    report: dict[str, collections.Counter] = {}
    with cv_threads() as cv2:
        for place, seq in order.items():
            why: collections.Counter = collections.Counter()
            report[place] = why
            why["후보 사건"] = len(seq)
            got = tries = 0
            limit = max(TRIES_MIN, TRIES * per_place)
            for cams in seq:
                if got >= per_place:
                    break
                if tries >= limit:
                    why["그만 봄(읽은 수 한도)"] = tries
                    break
                tries += 1
                view = rng.choice(cams)
                tall = [(f, r) for f, r in view.keys if r[3] - r[1] >= min_height]
                frame, box = rng.choice(tall)
                if not videos.has(view.file):
                    why["영상 없음"] += 1
                    continue
                got_frame = videos.frame(view.file, frame)
                if got_frame is None:
                    why["프레임을 못 읽음"] += 1
                    continue
                img, fps = got_frame
                h, w = img.shape[:2]
                if (w, h) != (view.w, view.h):
                    why["화면 크기가 라벨과 다름"] += 1
                    continue
                preds = lab.detect(img)
                if len(preds) > max_boxes:
                    why["붐빔"] += 1
                    continue
                ok, enc = cv2.imencode(".jpg", img, [cv2.IMWRITE_JPEG_QUALITY, JPEG_QUALITY])
                if not ok:
                    why["JPEG 로 못 씀"] += 1
                    continue
                data = enc.tobytes()
                scene = pm.scene_of(data)
                if any(pm.same_camera(scene, s) for s in foreign):
                    why["다른 AI Hub 그림과 같은 자리"] += 1
                    continue
                hint = [pm.PM(0, view.kind, *box)]
                boxes, score, plan = lab.boxes(preds, hint if hints else [], w, h)
                picks.append(Pick(view, frame, data, w, h, hint, preds, boxes, score, plan, scene,
                                  captured(view, frame, fps)))
                got += 1
            why["고름"] = got
            log(f"  {place}: {got}/{per_place} (읽은 후보 {tries})")
    return picks, report


def cross_pairs(picks: list[Pick]) -> list[tuple[Pick, Pick]]:
    """장소가 다른데 같은 카메라 자리로 보이는 짝(`same_camera` — 넉넉한 어림). 건너뛰지 않고 알리기만 한다."""
    out = []
    with cv_threads():
        for i, a in enumerate(picks):
            for b in picks[i + 1:]:
                if a.place != b.place and pm.same_camera(a.scene, b.scene):
                    out.append((a, b))
    return out


# ───────────────────────────── DB·키 ─────────────────────────────

@dataclass
class Existing:
    events: set[str] = field(default_factory=set)          # 이 도구가 넣은 사건(휴지통 포함)
    foreign: list[pm.Scene] = field(default_factory=list)  # 다른 데이터의 AI Hub 화면(파일이 남은 것)
    n_mine: int = 0


def event_of(name: str) -> str | None:
    m = NAME_RE.match(base_name(name))
    return m.group(1) if m else None


def existing(store: Store) -> Existing:
    """DB 의 AI Hub 그림(`pm.known` — 출처가 PM 이거나 키가 `ah-NNNN`, 휴지통 포함)과 이 도구가 넣은 그림."""
    out = Existing()
    with store.connect() as con:
        mine = con.execute("SELECT name FROM images WHERE source = ?", (SOURCE,)).fetchall()
    for r in mine:
        out.n_mine += 1
        if (e := event_of(r["name"])):
            out.events.add(e)
    for k in pm.known(store):
        e = event_of(k.name)
        if e:                                       # 이 데이터의 이름 — 손으로 넣은 것도 같은 사건이면 다시 고르지 않는다
            out.events.add(e)
        elif k.scene is not None:
            out.foreign.append(k.scene)
    return out


def place_keys(cfg: Config) -> dict[str, str]:
    """등록 파일에서 이 도구가 등록한 장소의 키 {장소: 키} — place 글이 `PLACE_TEXT` 꼴인 `ah-NNNN` 카메라."""
    prefix = PLACE_TEXT.format("")
    out: dict[str, str] = {}
    for key, cam in load_cameras(cfg.cameras).items():
        place = cam.place[len(prefix):] if cam.place.startswith(prefix) else ""
        if pm.KEY_RE.match(key) and PLACE_RE.match(place):
            out.setdefault(place, key)
    return out


def assign_keys(cfg: Config, store: Store, picks: list[Pick]) -> tuple[dict[str, str], list[str]]:
    """장소마다 키를 정해 picks 에 적는다 → ({장소: 키}, 새로 등록할 장소들). 등록된 장소는 그 키, 새 장소는 다음 번호."""
    have = place_keys(cfg)
    places = sorted({p.place for p in picks}, key=place_order)
    new = [pl for pl in places if pl not in have]
    keys = dict(have)
    keys.update(zip(new, pm.next_keys(pm.used_keys(cfg, store), len(new))))
    for p in picks:
        p.camera = keys[p.place]
    return {pl: keys[pl] for pl in places}, new


def backup(cfg: Config, stamp: str) -> Path:
    return copy_db(cfg.db, cfg.db.with_name(f"{cfg.db.name}.bak_aihubmv_{stamp}"))


def apply(cfg: Config, store: Store, picks: list[Pick], new_places: list[str], version: str,
          stamp: str) -> tuple[int, Path]:
    """새 장소 카메라 등록 → 그림 쓰기 → DB. 도중에 실패하면 이번에 쓴 그림과 등록을 되돌린다. → (넣은 장수, 목록 파일)."""
    backup_dir = cfg.db.parent / "backups"
    keys = {p.place: p.camera for p in picks}
    sizes = {p.place: f"{p.w}x{p.h}" for p in picks}
    registered: list[str] = []
    written: list[Path] = []
    try:
        for n, place in enumerate(new_places):
            add_camera(cfg.cameras, keys[place],
                       {"kind": "dataset", "place": PLACE_TEXT.format(place), "mount": "unknown",
                        "view": "여러 카메라·촬영 배치(장소째 한 키)", "resolution": sizes[place], "rights": RIGHTS,
                        "split": None},
                       backup_dir=backup_dir if n == 0 else None,        # 쓰기 전 파일은 한 번만 남긴다
                       comment=f"tools/import_aihub_mv.py {stamp}" if n == 0 else None)
            registered.append(keys[place])
        items = []
        for p in picks:
            dst = cfg.unlabeled / p.camera / f"{p.stem}.jpg"
            if dst.exists():
                raise RuntimeError(f"이미 있는 파일: {dst}")
            dst.parent.mkdir(parents=True, exist_ok=True)
            dst.write_bytes(p.data)
            written.append(dst)
            items.append({"path": str(dst.resolve()), "source": SOURCE, "width": p.w, "height": p.h,
                          "status": "pending", "boxes": p.boxes, "uncertainty": p.score, "model_version": version,
                          "camera": p.camera, "captured_at": p.captured_at})
        store.ingest_batch(items)
    except BaseException:
        for f in written:
            f.unlink(missing_ok=True)
        for d in {f.parent for f in written}:
            try:
                d.rmdir()
            except OSError:
                pass
        if registered:
            try:
                remove_cameras(cfg.cameras, registered)
            except Exception as exc:                 # 되돌리지 못한 등록은 알린다 — 빈 카메라라 scan 은 막지 않는다
                print(f"[경고] 등록을 되돌리지 못했습니다({exc}) — {cfg.cameras} 에서 {', '.join(registered)} 를 볼 것")
        raise
    paths = [it["path"] for it in items]
    with store.connect() as con:
        ids = [r[0] for k in range(0, len(paths), 500)
               for r in con.execute(f"SELECT id FROM images WHERE path IN ({','.join('?' * len(paths[k:k + 500]))})",
                                    paths[k:k + 500])]
    store.set_domain(ids, "cctv")
    manifest = write_list(picks, resolve("runs") / "aihub_mv" / f"import_{stamp}.tsv")
    return len(ids), manifest


def write_list(picks: list[Pick], path: Path, pairs: list[tuple[Pick, Pick]] = ()) -> Path:
    """고른 프레임의 목록(장소·카메라 키·사건·카메라·프레임·탈것·박스 수·시각)을 TSV 로. pairs 가 있으면 끝에 따로."""
    path.parent.mkdir(parents=True, exist_ok=True)
    lines = ["place\tcamera\tevent\tevent_class\tview\tframe\tname\tkind\tauto_boxes\taihub_boxes\tcaptured_at\tsubset"]
    for p in picks:
        v = p.view
        lines.append(f"{v.place}\t{p.camera}\t{v.event}\t{v.event_class}\t{v.view}\t{p.frame}\t{p.stem}\t{v.kind}\t"
                     f"{sum(1 for b in p.boxes if b.origin == 'auto')}\t{sum(1 for b in p.boxes if b.origin == ORIGIN)}\t"
                     f"{p.captured_at or ''}\t{v.subset}")
    if pairs:
        lines += ["", "# 장소가 다른데 같은 자리로 보이는 짝 (same_camera — 사람이 그림으로 볼 것)", "place_a\tname_a\tplace_b\tname_b"]
        lines += [f"{a.place}\t{a.stem}\t{b.place}\t{b.stem}" for a, b in pairs]
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return path


# ───────────────────────────── 실행 ─────────────────────────────

def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--config", default=None)
    ap.add_argument("--root", type=Path, default=AIHUB_ROOT, help="'2.데이터(NIA)' 폴더 (Training·Validation 이 든 곳)")
    ap.add_argument("--per-place", type=int, default=8, help="장소마다 고를 장수 (기본 8 — 15곳이면 120장)")
    ap.add_argument("--places", default=None, help="이 장소만 (쉼표로: P1,P6)")
    ap.add_argument("--seed", type=int, default=20261130, help="사건·카메라·키프레임을 섞는 씨앗")
    ap.add_argument("--min-height", type=float, default=80.0, help="주인공 박스 최소 높이(px)")
    ap.add_argument("--max-boxes", type=int, default=16, help="모델 예측 박스가 이보다 많은 프레임은 건너뛴다")
    ap.add_argument("--weights", default=None, help="모델 (기본: 자동 라벨링과 같은 운영 가중치)")
    ap.add_argument("--device", default="cpu", help="추론 장치 (기본 cpu, GPU 는 0)")
    ap.add_argument("--no-hints", action="store_true", help="AI Hub 박스로 후보를 보태지 않는다 (모델 예측만)")
    ap.add_argument("--no-cross", action="store_true", help="장소끼리 같은 자리 견주기를 건너뛴다")
    ap.add_argument("--no-sheet", action="store_true", help="대조 시트를 그리지 않는다")
    ap.add_argument("--apply", action="store_true", help="실제로 쓴다 (기본은 보기만)")
    args = ap.parse_args()
    if args.per_place < 1:
        raise SystemExit("--per-place 는 1 이상")

    cfg = Config.load(args.config)
    store = pm.open_store(cfg, write=args.apply)
    pm.warn_odd_keys(cfg)
    classes = store.get_classes()
    if not any((args.root / s / LABEL_DIR).is_dir() for s in SUBSETS):
        raise SystemExit(f"{args.root} 에 Training\\{LABEL_DIR}·Validation\\{LABEL_DIR} 폴더가 없습니다 (--root)")
    places = {s.strip() for s in args.places.split(",") if s.strip()} if args.places else None
    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    out_dir = cfg.db.parent / "aihub_mv"

    print("라벨을 읽는다…", flush=True)
    views, why = read_labels(args.root)
    unknown = len({v.event for v in views if v.kind is None})
    print(f"  사건 {len({v.event for v in views}):,} · 영상 {len(views):,} · 장소 {len({v.place for v in views})}"
          + (f" · 탈것 종류를 못 정한 사건 {unknown}(고르지 않음)" if unknown else "")
          + (f" · 버림 {dict(why)}" if why else ""))
    if places and not places & {v.place for v in views}:
        raise SystemExit(f"--places {sorted(places)} 가 라벨에 없습니다")
    old = existing(store)
    lab = pm.Labeler(cfg, classes, args.weights, args.device)
    rng = random.Random(args.seed)
    order = event_order(views, rng, min_height=args.min_height, taken=old.events, places=places)
    videos = Videos(args.root)
    try:
        print(f"고른다 (장소마다 {args.per_place}장, 이 도구가 전에 넣은 사건 {len(old.events)}개는 뺀다)…", flush=True)
        picks, report = choose(order, videos, lab, rng, per_place=args.per_place, min_height=args.min_height,
                               max_boxes=args.max_boxes, foreign=old.foreign, hints=not args.no_hints)
        if videos.dupes:
            print(f"[알림] 이름이 같은 영상이 {videos.dupes}개 — 처음 찾은 것을 썼다")
    finally:
        videos.close()
    keys, new_places = assign_keys(cfg, store, picks)

    print("\n장소 | 키 | 고름 | 후보 사건 | 건너뜀")
    for place, seen in report.items():
        skipped = {k: v for k, v in seen.items() if k not in ("고름", "후보 사건")}
        key = keys.get(place, "-")
        print(f"{place} | {key}{' (새)' if place in new_places else ''} | {seen['고름']} | {seen['후보 사건']:,} | "
              f"{skipped or '-'}")
    n_auto = collections.Counter(classes[b.cls] for p in picks for b in p.boxes if b.origin == "auto")
    n_hint = collections.Counter(classes[b.cls] for p in picks for b in p.boxes if b.origin == ORIGIN)
    notes: collections.Counter = collections.Counter()
    for p in picks:
        notes.update(p.hints.notes)
    print(f"합계 {len(picks)}장 · 사건 종류 {dict(collections.Counter(p.bucket.split(' ', 1)[1] for p in picks))}")
    print(f"  모델 박스 {sum(n_auto.values()):,}:", dict(sorted(n_auto.items())))
    print(f"  AI Hub 단서로 넣거나 클래스를 바꾼 박스 {sum(n_hint.values()):,}:", dict(sorted(n_hint.items())))
    if not args.no_hints:
        print("  AI Hub 박스마다:", dict(notes.most_common()))
    night = sum(1 for p in picks if p.captured_at and not 6 <= int(p.captured_at[11:13]) < 18)
    print(f"  라벨 시각이 18–06시인 장: {night}")
    pairs: list[tuple[Pick, Pick]] = []
    if picks and not args.no_cross:
        pairs = cross_pairs(picks)
        by = collections.Counter(tuple(sorted((a.place, b.place), key=place_order)) for a, b in pairs)
        print(f"  장소가 다른데 같은 자리로 보이는 짝 {len(pairs)}개" +
              (": " + ", ".join(f"{a}–{b} {n}" for (a, b), n in by.most_common()) if by else ""))
    if picks and not args.no_sheet:
        sheets = pm.write_sheets(picks, classes, out_dir, stamp)
        print(f"  대조 시트 {len(sheets)}장: {out_dir}\\preview_{stamp}_NN.jpg")

    if not args.apply:
        if picks:
            print(f"  목록: {write_list(picks, out_dir / f'preview_{stamp}.tsv', pairs)}")
        print(f"\n(보기만 했다. 넣으려면 --apply — {cfg.unlabeled}\\ah-NNNN\\ 에 쓰고 새 장소의 카메라를 등록하고 "
              "DB 에 검수 대기로 넣는다)")
        return 0
    if not picks:
        print("넣을 것이 없다.")
        return 0
    print(f"DB 를 떠 두었다: {backup(cfg, stamp)}")
    n, manifest = apply(cfg, store, picks, new_places, lab.version, stamp)
    print(f"\n검수 대기로 {len(picks)}장을 넣었다(도메인 CCTV {n}장, 새 카메라 "
          f"{', '.join(keys[p] for p in new_places) or '없음'}). 목록: {manifest}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
