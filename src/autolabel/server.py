"""검수 웹 UI 서버 (FastAPI).

이미지는 항상 DB에 등록된 id로만 서빙한다. 클라이언트가 보낸 경로를 그대로
열지 않으므로 경로 탈출(path traversal) 여지가 없다.
"""

from __future__ import annotations

import hashlib
import math
import os
import re
import secrets
import shutil
import threading
import time
import unicodedata
from collections import Counter
from datetime import datetime
from pathlib import Path
from typing import Literal
from urllib.parse import urlsplit

import yaml
from fastapi import FastAPI, HTTPException, Query, Request
from fastapi.encoders import jsonable_encoder
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from PIL import Image, ImageOps
from pydantic import BaseModel, ConfigDict, Field, model_validator
from starlette.concurrency import run_in_threadpool
from starlette.datastructures import Headers
from starlette.requests import ClientDisconnect
from starlette.responses import JSONResponse, PlainTextResponse

from .camera_move import MoveBlocked, apply_move, plan_move
from .camera_rename import RenameBlocked, RenameStuck, apply_rename, plan_rename
from .capture import MAX_EVERY, MAX_FRAMES, MIN_EVERY, CaptureError, CaptureManager, RunChanged
from .capture import MAX_FRAMES as CAPTURE_MAX_FRAMES
from .capture import MIN_FREE as CAPTURE_MIN_FREE
from .classmap import alias_conflicts, check_class_map, name_problem
from .classmap import norm as norm_class
from .config import ROOT, Config, resolve
from .config import write_classes_txt as write_classes_txt_file
from .paths import APP
from .export import default_export_dir, export_yolo
from .folder_lock import FolderBusy
from .health import GRID as HEALTH_GRID
from .health import SCOPES as HEALTH_SCOPES
from .health import cell_images as health_cell_images
from .health import heatmap as health_heatmap
from .health import masked_out as health_masked_out
from .health import report as health_report
from .ingest import classes_problem, discover_classes, heal_config_classes, listed_names
from .jobs import STOPPABLE as STOPPABLE_JOBS
from .jobs import JobBusy, JobManager
from .predictor import AutoLabeler, LiveDetector
from .masks import MAX_MASKS, MAX_POINTS, to_wire
from .masks import clean as clean_masks
from .provenance import (SPLITS, CameraExists, CameraFileBusy, CameraMissing, add_camera, camera_fields, capture_time,
                         edit_camera, is_camera_key, load_cameras, remove_cameras, tz_text)
from .scoring import image_uncertainty
from .segmenter import Segmenter, SegmenterUnavailable
from .stopper import StopSignal
from .tiling import settings as tile_settings
from .store import (DOMAINS, LIVE, NO_CAMERA, NO_DOMAIN, NO_SPLIT, NO_TAG, NO_WORK, WORK_NAME_MAX, BulkChanged, ClassAdopts,
                    ClassChanged, ClassesChanged, ClassInUse, ClassNameClash, ClassNumbering, EditConflict, FileChanged, HoldChanged, Store,
                    TagFilter, TemplateExists, UnknownClass)
from .tidy import prune_missing, purge_trashed, tidy_approved
from .trainer import find_resume_point
from .trainer import resume_train as run_resume
from .trainer import train as run_train
from .upload import MAX_FILE_BYTES, MAX_FILES, UploadError, UploadManager
from .workbatch import KIND_NAMES as WORK_KIND_NAMES
from .workbatch import ingest_as_batch
from .yolo_io import IMG_EXTS, Box, display_size, plain_image_open

WEB_DIR = APP.resource_dir / "web"           # 화면 파일 — 프로그램에 딸린 읽기 전용 리소스(paths.py, 개발 모드 = src/autolabel/web)

# 이미지를 열거나 EXIF 를 읽다 나는 예외. OSError(열 수 없는 파일)만 잡았더니 손상된 EXIF 는
# SyntaxError('not a TIFF file'), 아주 큰 이미지는 DecompressionBombError, 일부 손상은 ValueError 로 나와 500 이 됐다.
_UNREADABLE = (OSError, SyntaxError, ValueError, Image.DecompressionBombError)


class BoxIn(BaseModel):
    # NaN·Infinity 는 422. FastAPI 는 본문을 json.loads 로 읽어 NaN 리터럴을 받고, 그 박스는
    # Box.clamped 에서 '이미지 전체' 박스로 둔갑했다.
    model_config = ConfigDict(allow_inf_nan=False)

    cls: int = Field(ge=0)
    cx: float
    cy: float
    w: float = Field(gt=0)
    h: float = Field(gt=0)
    conf: float | None = None
    origin: str = "human"


class MaskIn(BaseModel):
    # 가릴 영역 하나 — 사각형은 정규화 xyxy (masks.py), 다각형은 pts 꼭짓점 [[x, y], …] (pts 가
    # 있으면 다각형이고 x1~y2 는 보지 않는다). NaN·Infinity 는 박스처럼 422. 옛 화면은 x1~y2 만 보낸다.
    model_config = ConfigDict(allow_inf_nan=False)

    x1: float | None = None
    y1: float | None = None
    x2: float | None = None
    y2: float | None = None
    pts: list[tuple[float, float]] | None = None

    @model_validator(mode="after")
    def _shape(self):
        if self.pts is None and None in (self.x1, self.y1, self.x2, self.y2):
            raise ValueError("가릴 영역은 x1·y1·x2·y2(사각형)나 pts(다각형 꼭짓점)가 있어야 합니다")
        return self

    def value(self):
        """masks.py 의 꼴 — 사각형 (x1, y1, x2, y2), 다각형 ((x, y), …)."""
        return tuple(self.pts) if self.pts is not None else (self.x1, self.y1, self.x2, self.y2)


class BoxesIn(BaseModel):
    boxes: list[BoxIn]
    # None(옛 화면·영역을 손대지 않은 저장)이면 영역은 그대로 둔다. [] 면 모두 지운다.
    masks: list[MaskIn] | None = None
    # 이 화면이 마지막으로 본 편집 버전(GET 의 rev·앞 저장의 응답 rev). 지금 버전과 다르면 409 — 그 사이 다른 탭·작업이 바꿨다
    # (store.set_boxes_rev). 없으면(옛 화면·도구) 견주지 않고 덮는다
    rev: int | None = None
    # 이 화면이 박스의 클래스 번호를 고를 때 든 {번호: 이름}(박스가 쓰는 번호만). 쓰는 트랜잭션에서 지금 이름과 다르면 409 —
    # 다른 탭이 맨 끝 클래스를 지우고 같은 번호로 새 클래스를 더했다(2026-12-07 리뷰). 없으면(옛 화면·도구) 번호만 본다
    class_names: dict[int, str] | None = None
    # 이 화면이 연 그림의 DB 원시 크기(GET 의 width·height). 지금 크기와 다르면 409 file_changed — 그새 그림을 잘라 냈다(`tools/crop_images`).
    # 그 화면의 좌표는 옛 그림 기준이라 덮어쓰기를 고를 수 없다(2026-12-20 4차 전체 리뷰 P1-03). 없으면(옛 화면·도구) 견주지 않는다
    size: tuple[int, int] | None = None


class StatusIn(BaseModel):
    status: str
    # 화면이 본 편집 버전 — 다르면 409(그 사이 다른 탭·작업이 바꿨다, 보지 않은 것을 승인하지 않게). 없으면 견주지 않는다
    rev: int | None = None


class DomainIn(BaseModel):
    domain: str | None          # cctv | noncctv | drone, None = 미분류로 되돌림


class TagIn(BaseModel):
    name: str


class ImageTagIn(BaseModel):
    tag_id: int
    on: bool = True             # True 붙이기, False 떼기


# 여러 장을 한꺼번에 바꾸는 요청이 받는 이미지 id 수 — 실수·장난으로 끝없는 목록이 들어오지 않게(2026-11-27 에 네 요청의
# 상한을 맞췄다: 전에는 카메라 옮기기만 있었다). 영상 캡처의 번호 목록은 한 번에 뽑는 장수(capture.MAX_FRAMES)까지.
BULK_IDS_MAX = 20000


class BulkTagIn(BaseModel):     # 이미지 보기 탭에서 여러 장을 골라 한꺼번에
    ids: list[int] = Field(max_length=BULK_IDS_MAX)
    tag_id: int
    on: bool = True


class BulkDomainIn(BaseModel):
    ids: list[int] = Field(max_length=BULK_IDS_MAX)
    domain: str | None


class UnlabelIn(BaseModel):     # 검수 대기 → 박스 지우고 미라벨 (라벨링 한 장·이미지 보기 여러 장 — store.unlabel_pending)
    ids: list[int] = Field(max_length=BULK_IDS_MAX)
    # 라벨링 한 장일 때 화면이 본 편집 버전(ids 가 하나일 때만) — 다르면 409, 보지 않은 박스를 지우지 않게
    rev: int | None = None
    # 이미지 보기 여러 장일 때 {id: 목록이 보인 편집 버전} — 하나라도 다르면 409(아무것도 안 지움). 안 싣는 옛 화면은 견주지 않는다
    revs: dict[int, int] | None = Field(default=None, max_length=BULK_IDS_MAX)


class MaskTemplateIn(BaseModel):    # 가릴 영역 템플릿 — 지금 이미지의 영역을 이름으로 남긴다
    name: str
    masks: list[MaskIn]
    width: int | None = Field(default=None, gt=0)       # 만든 이미지의 화면 크기 — 비율이 다른 그림을 가린다
    height: int | None = Field(default=None, gt=0)
    image_id: int | None = None
    overwrite: bool = False                             # 같은 이름이 있으면 409, true 면 덮어쓴다


class TemplateNameIn(BaseModel):
    name: str


class BulkMaskTemplateIn(BaseModel):
    ids: list[int] = Field(max_length=BULK_IDS_MAX)
    template_id: int
    mode: Literal["add", "remove"] = "add"
    # 화면이 확인창에 보인 템플릿 내용의 지문(GET /api/mask-templates 의 sha). 지금 템플릿과 다르면 409 — 확인창을 연 사이 다른 탭이 같은
    # 이름으로 덮어썼다(2026-12-20 4차 전체 리뷰 P2-06). 없으면(옛 화면·도구) 견주지 않는다
    template_sha: str | None = None


class BulkCameraIn(BaseModel):
    # 고른 이미지만 다른(등록된) 카메라로 옮긴다 (camera_move.py). dry_run 은 무엇이 바뀔지만 센다(확인 문구용)
    ids: list[int] = Field(min_length=1, max_length=BULK_IDS_MAX)
    camera: str = Field(min_length=1, max_length=40)
    dry_run: bool = False


class ClassIn(BaseModel):
    name: str
    # 새 번호를 이미 쓰는 박스(목록 밖 번호)를 새 클래스 박스로 두고 더한다 — 없으면(기본) 그런 박스가 있을 때 409 와 `adopt` 로
    # 묻는다(server.adopt_reply). 값은 그 409 의 번호별 박스 수 {"<번호>": n}(adopt.boxes) 그대로 —
    # 쓰기 트랜잭션이 지금 센 수와 꼭 같을 때만 더하고(그 번호를 쓰는 박스가 이제 없으면 그대로 더한다 — 넘길 박스가 없다), 다르면
    # 지금 수로 다시 409(store._adopt_check). 전에는 참·거짓 하나라, 확인한 뒤 그새 그 번호로
    # 들어온 박스(폴더 스캔·다른 탭)까지 묻지 않고 넘겼다
    adopt: dict[int, int] | None = None


class ClassesIn(BaseModel):
    names: list[str]
    adopt: dict[int, int] | None = None  # ClassIn 과 같다 — 목록을 늘려 새로 생기는 번호마다


class ClassRemoveIn(BaseModel):
    """맨 끝의 빈 클래스 지우기. 이름은 화면이 본 것 — 그새 목록이 바뀌었으면 409."""
    index: int
    name: str
    dry_run: bool = False


class WeightsIn(BaseModel):
    path: str = Field(max_length=1024)


class ProjectClassIn(BaseModel):
    name: str = Field(max_length=200)
    model: int | None = None           # 시작 모델의 출력 번호 — 없으면 모델에 없는 손 라벨 클래스


class ProjectIn(BaseModel):
    """새 프로젝트 (projects.create_project). classes 는 프로젝트 클래스 순서대로 — 같은 이름은 한 클래스로 합친다."""
    name: str = Field(max_length=100)
    title: str = Field(default="", max_length=200)
    weights: str = Field(max_length=1024)
    classes: list[ProjectClassIn] = Field(max_length=2000)
    # 클래스를 읽을 때 받은 가중치 지문(inspect 의 sha256) — classes 의 model 번호는 그 파일의 것이다. 다르면 409(3차 리뷰 P1-03).
    # 없으면(옛 화면·도구) 읽기·복사 사이의 변화만 본다
    sha256: str | None = Field(default=None, max_length=64)


class ModelPickIn(BaseModel):
    model: int                         # 새 시작 모델의 출력 번호
    name: str = Field(max_length=200)  # 받을 프로젝트 클래스 — 지금 클래스면 그리로, 아니면 뒤에 붙는 새 클래스


class ModelChangeIn(BaseModel):
    """시작 모델 바꾸기 (projects.change_model). picks 가 없으면(미리 보기만) 지금 class_map 으로 고른 것."""
    weights: str = Field(max_length=1024)
    picks: list[ModelPickIn] | None = Field(default=None, max_length=5000)
    drop_aliases: list[str] = Field(default_factory=list, max_length=2000)
    # 붙일 새 클래스 번호를 이미 쓰는 박스를 그 클래스 박스로 두고 바꾼다 — 미리 보기의 adopt.boxes 번호별 수 {"<번호>": n}(ClassIn 의
    # adopt 와 같다. 바꾸기만 본다). 없는데 그런 박스가 있으면 409
    adopt: dict[int, int] | None = None
    # 클래스를 읽을 때 받은 가중치 지문(plan 의 sha256 — 바꾸기만 본다). picks 의 model 번호는 그 파일의 것이다 — 다르면 409(3차 리뷰
    # P1-03). 없으면(옛 화면) 전처럼
    sha256: str | None = Field(default=None, max_length=64)


class PredictIn(BaseModel):
    # 이미 검수 대기(pending)인 것까지 다시 돌릴지 여부
    include_pending: bool = False
    # 타일 추론으로 돌릴지 (메뉴 '자동 라벨링 (타일)' — tiling.py). 기본은 통째 추론
    tiles: bool = False
    # 이 작업 배치의 이미지만 (workbatch.py — 작업 배치 보기의 '자동 라벨링'). 없으면 전체
    work_batch: int | None = Field(None, ge=1)


class WorkBatchEditIn(BaseModel):
    # 작업 배치 고치기 — 보낸 칸만 본다. name 을 빈 글로 보내면 이름을 지운다(화면이 종류·시각으로 적는다).
    # hold: true = 검수한 장을 '검수 끝' 으로 모아 두었다가 한꺼번에 데이터셋에, false = 검수하는 대로 승인
    name: str | None = Field(None, max_length=200)
    hold: bool | None = None


class TrainIn(BaseModel):
    epochs: int | None = None


class ResumeIn(BaseModel):
    # VRAM 이 모자라 공유 메모리로 페이징될 때 줄여서 이어가기 위한 값.
    batch: int | None = None


class TrashItem(BaseModel):
    id: int
    rev: int


class PurgeIn(BaseModel):
    # 확인창이 본 휴지통({id, rev} — GET /api/trash). 이 장들 가운데 버전이 그대로인 것만 지운다(2026-12-18 2차 리뷰 P1-01).
    # 없으면(목록을 안 싣는 옛 화면) 지우지 않는다 — 영구 삭제라 '지금 휴지통 전부' 로 넘겨짚지 않는다
    items: list[TrashItem] | None = None


class ExportIn(BaseModel):
    out_dir: str | None = None      # 없으면 export/<프로젝트> (export.default_export_dir)
    with_images: bool = False


class RestoreIn(BaseModel):
    # 이력 한 줄의 어느 쪽으로 되돌릴지. 'before' = 그 저장 직전 상태
    which: str = Field("before", pattern="^(before|after)$")
    # 화면이 본 편집 버전 — 다르면 409 (BoxesIn.rev 와 같다). 없으면 견주지 않는다
    rev: int | None = None


class SamePlaceIn(BaseModel):
    """같은 자리 일괄 수정. box 는 기준 박스의 정규화 (cx, cy, w, h)."""

    model_config = ConfigDict(allow_inf_nan=False)       # 좌표는 BoxIn 과 같이 유한한 수만

    box: list[float] = Field(min_length=4, max_length=4)
    to_cls: int = Field(ge=0)
    from_cls: list[int] | None = None       # None 이면 모든 클래스
    iou: float = Field(0.85, ge=0.3, le=1.0)
    expected: int | None = None             # 적용 때: 미리 보기에서 본 '바꿀 이미지 수'
    to_name: str | None = None              # 적용 때: 화면이 받는 클래스를 고를 때 본 이름 — 다르면 409 (BoxesIn.class_names)
    token: str | None = Field(None, max_length=64)   # 적용 때: 미리 보기가 돌려준 '바꿀 박스' 지문 — 다르면 409 (`_change_token`)


class BatchIn(BaseModel):
    batch: str


class SegmentIn(BaseModel):
    """SAM 프롬프트. 좌표는 이 API 의 다른 곳과 같이 0~1 정규화 값이다.

    point 만 주면 '클릭 한 번으로 박스', box 만 주면 '대충 그린 박스 다듬기',
    둘 다 주면 박스로 범위를 가두고 점으로 대상을 가리킨다(겹친 객체에 가장 정확).
    """

    model_config = ConfigDict(allow_inf_nan=False)       # 좌표는 BoxIn 과 같이 유한한 수만

    point: list[float] | None = Field(None, min_length=2, max_length=2)
    box: list[float] | None = Field(None, min_length=4, max_length=4)
    cls: int = Field(0, ge=0)


class CaptureExtractIn(BaseModel):
    # 영상 캡처 (capture.py) — 몇 초마다 한 장, 뽑을 구간(영상 안 초). 범위 확인은 CaptureManager 가 한다
    model_config = ConfigDict(allow_inf_nan=False)

    every: float
    t_from: float = 0.0
    t_to: float | None = None


class CaptureStateIn(BaseModel):
    # 화면에서 고른 것 — 다시 열면 이어지게 남긴다. drop 은 화면이 아는 앞 upto 장 안에서 뺄 번호
    camera: str | None = Field(None, max_length=64)
    start: str | None = Field(None, max_length=40)
    drop: list[int] | None = Field(None, max_length=CAPTURE_MAX_FRAMES)
    upto: int | None = Field(None, ge=0)
    # drop 의 번호를 고른 뽑기(화면의 run) — 다르면 409 `run`(다른 탭이 다시 뽑았다, 5차 전체 리뷰 P1-04). 안 실으면 전처럼
    run: int | None = None


class CaptureCommitIn(BaseModel):
    # 비우면 이 영상용 카메라를 자동으로 등록해 넣는다(vid-NN — capture.auto_camera, 2026-11-11 사용자 요청)
    camera: str | None = Field(None, max_length=64)
    # 영상 첫 프레임의 현지 시각. 비우면 시각 없는 이름으로 넣는다(촬영 시각 '모름' — capture.notime_name, 11-10 사용자 요청)
    start: str | None = Field(None, max_length=40)
    keep: list[int] = Field(max_length=CAPTURE_MAX_FRAMES)
    run: int | None = None                  # keep 을 고른 뽑기 — CaptureStateIn.run 과 같다


class CameraIn(BaseModel):
    # 새 카메라 (provenance.add_camera — 영상 캡처 탭의 '＋ 새로'). 값 규칙은 add_camera 가 본다(load_cameras 와 같다)
    key: str = Field(min_length=1, max_length=40)
    kind: str = "cctv"
    place: str = Field(min_length=1, max_length=120)
    mount: str | None = None
    split: str | None = None
    tz: str | None = Field(None, max_length=20)
    view: str | None = Field(None, max_length=200)
    resolution: str | None = Field(None, max_length=40)
    rights: str | None = Field(None, max_length=200)
    note: str | None = Field(None, max_length=300)


class UploadBeginIn(BaseModel):
    # 웹 이미지 올리기 (upload.py). camera 를 비우면 넣을 때 이 묶음용 카메라를 자동으로 등록한다(vid-NN)
    camera: str | None = Field(None, max_length=64)
    name: str | None = Field(None, max_length=200)       # 작업 배치 이름 (없어도 된다)
    # 키를 적어 준 새 카메라 — 영상 캡처의 '＋ 새로' 와 같은 칸·검사, 등록은 넣을 때(camera 와 함께 줄 수 없다)
    new_camera: CameraIn | None = None


class CameraEditIn(BaseModel):
    # 카메라 고치기 (provenance.edit_camera) — 보낸 칸만 본다. new_key 는 이미지가 있으면 폴더·파일 이름·DB 까지
    # 함께 바꾼다(camera_rename.py, 2026-11-11)
    new_key: str | None = Field(None, max_length=40)
    kind: str | None = None
    place: str | None = Field(None, max_length=120)
    mount: str | None = None
    split: str | None = None
    tz: str | None = Field(None, max_length=20)
    view: str | None = Field(None, max_length=200)
    resolution: str | None = Field(None, max_length=40)
    rights: str | None = Field(None, max_length=200)
    note: str | None = Field(None, max_length=300)


class CameraRemoveIn(BaseModel):
    # 카메라 등록 지우기 (provenance.remove_cameras) — 여러 대를 한 번에(파일도 한 번만 바꾼다)
    keys: list[str] = Field(min_length=1, max_length=500)


_ID_MAX = 2**63 - 1      # SQLite INTEGER 의 상한


def _to_id(tok: str) -> int | None:
    """ASCII 숫자로만 된 2^63 미만의 수면 그 값, 아니면 None.

    str.isdigit 은 '²'·'٣' 같은 유니코드 숫자도 참이라 int() 에서 500 이 나거나(²) 다른 수로 읽혔고(٣ → 3),
    2^63 이상은 SQLite 에 넘길 때 OverflowError(500)였다. 자릿수를 먼저 봐서 아주 긴 숫자로 int() 를 부르지 않는다.
    """
    if not (tok.isascii() and tok.isdigit()) or len(tok.lstrip("0")) > 19:
        return None
    v = int(tok)
    return v if v <= _ID_MAX else None


def _id_list(text: str | None, what: str) -> list[int]:
    """'3,7 12' → [3, 7, 12] (겹치면 하나만, 준 순서대로). 숫자가 아닌 조각이 있으면 400."""
    tokens = [t for t in (text or "").replace(",", " ").split() if t]
    ids = [_to_id(t) for t in tokens]
    if any(i is None for i in ids):
        raise HTTPException(400, f"{what}는 번호(0 이상 정수)를 쉼표로 구분해 주세요.")
    return list(dict.fromkeys(ids))


_DASHES = str.maketrans(dict.fromkeys("‐‑‒–—―−~〜", "-"))
IDS_MAX = 10_000


def _id_ranges(text: str) -> list[int]:
    """'id 로 열기' 의 id 목록 — '5532, 5493–5497 4435' (2026-11-05 범위 추가, app.js `parseIds` 와 같은 규칙).

    쉼표·공백·세미콜론·가운뎃점으로 나누고, 범위는 -·–·—·~ 어느 것이든 된다(거꾸로 쓰면 거꾸로).
    넣은 순서대로, 겹치는 id 는 처음 것만. 읽을 수 없는 조각이 있거나 IDS_MAX 개를 넘으면 400.
    """
    norm = re.sub(r"\s*-\s*", "-", unicodedata.normalize("NFKC", text).translate(_DASHES))
    out: dict[int, None] = {}
    for tok in re.split(r"[\s,;·、]+", norm):
        if not tok:
            continue
        # [0-9] 로 받는다 — \d 는 NFKC 뒤에도 남는 유니코드 숫자(٣ 등)까지 받는데 app.js 의 \d 는 ASCII 뿐이다
        m = re.fullmatch(r"([0-9]+)(?:-([0-9]+))?", tok)
        if not m:
            raise HTTPException(400, f"id 로 읽을 수 없는 조각: '{tok}' — 숫자나 범위(5493-5497)를 쉼표·공백으로 구분해 주세요.")
        a = _to_id(m.group(1))
        b = _to_id(m.group(2)) if m.group(2) else a
        if a is None or b is None:
            raise HTTPException(400, f"id 가 너무 큽니다: '{tok}' (2^63 미만)")
        if len(out) + abs(b - a) + 1 > IDS_MAX:
            raise HTTPException(400, f"id 는 한 번에 {IDS_MAX:,}개까지 열 수 있습니다.")
        step = 1 if a <= b else -1
        out.update(dict.fromkeys(range(a, b + step, step)))
    return list(out)


_LOOPBACK = ("127.0.0.1", "localhost", "::1")
_SAFE_METHODS = frozenset({"GET", "HEAD", "OPTIONS"})


def _host_port(netloc: str, scheme: str) -> tuple[str, int] | None:
    """'127.0.0.1:7860'·'[::1]:7860'·'LOCALHOST' → (호스트 소문자, 포트 — 없으면 scheme 기본값). 못 읽으면 None."""
    try:
        u = urlsplit(f"//{netloc}")
        host, port = u.hostname, u.port
    except ValueError:              # '[::1' 처럼 깨졌거나 포트가 숫자가 아니다
        return None
    if not host:
        return None
    return host, port or (443 if scheme in ("https", "wss") else 80)


class _RequestGuard:
    """다른 사이트에서 부르기(CSRF)·DNS rebinding 을 막는다. 바깥 앱에 한 번만 건다.

    - 본문 없는 POST(학습·정리·휴지통 비우기·작업 중단 …)는 브라우저의 'simple request' 라, 아무 사이트의 페이지나
      사전 확인 없이 보내 200 을 받았다. 그래서 GET·HEAD·OPTIONS 가 아닌 요청은 `Sec-Fetch-Site` 가 있으면
      same-origin·none 만, `Origin` 이 있으면 그 host:port 가 요청의 Host 와 같아야 한다(아니면 403). 둘 다 없는 요청
      (urllib 의 tools/scheduled_stop.py, curl)은 브라우저가 아니라 그대로 받는다.
    - DNS rebinding: 남의 도메인을 127.0.0.1 로 돌려 '같은 출처' 로 들어오면 Host 가 그 도메인이다. Host 가 루프백·
      bind 주소가 아니면 400. 0.0.0.0·:: 로 열었으면(다른 PC 에서 접속) Host 는 보지 않는다.
    Starlette 의 TrustedHostMiddleware 는 Host 를 ':' 로 잘라 '[::1]:7860' 을 '[' 로 읽는다(IPv6 루프백이 400) —
    그래서 같은 일(허용 목록 밖이면 400 'Invalid host header')을 여기서 직접 한다.
    """

    def __init__(self, app, bind_host: str | None = None) -> None:
        self.app = app
        bind = (bind_host or "").strip().strip("[]").lower()
        self.allowed = None if bind in ("0.0.0.0", "::") else {*_LOOPBACK, *([bind] if bind else [])}

    async def __call__(self, scope, receive, send) -> None:
        if scope["type"] not in ("http", "websocket"):
            await self.app(scope, receive, send)
            return
        headers = Headers(scope=scope)
        scheme = scope.get("scheme", "http")
        host = _host_port(headers.get("host", ""), scheme)
        if self.allowed is not None and (host is None or host[0] not in self.allowed):
            await PlainTextResponse("Invalid host header", status_code=400)(scope, receive, send)
            return
        if scope["type"] == "http" and scope["method"] not in _SAFE_METHODS:
            why = None
            site = headers.get("sec-fetch-site")
            if site is not None and site not in ("same-origin", "none"):
                why = f"다른 사이트에서 온 요청입니다 (Sec-Fetch-Site: {site})"
            origin = headers.get("origin")
            if why is None and origin is not None:
                o = urlsplit(origin)
                o_hp = _host_port(o.netloc, o.scheme) if o.scheme in ("http", "https") else None
                if o_hp is None or o_hp != host:
                    why = f"다른 출처에서 온 요청입니다 (Origin: {origin[:80]})"
            if why:      # HTTPException 과 같은 꼴({"detail": …}) — 검수 UI 의 토스트가 그대로 읽는다
                await JSONResponse({"detail": f"{why} — 검수 UI 에서만 바꿀 수 있습니다."}, status_code=403)(
                    scope, receive, send)
                return
        await self.app(scope, receive, send)


class _DailyBackup:
    """DB 하루 사본(store.backup_daily)을 언제 뜰지.

    켤 때 한 번 뜨고, 켜 둔 채 날이 바뀌면 그날 첫 변경 요청(GET·HEAD·OPTIONS 가 아닌 것 — _BackupOnWrite) 앞에서 한 번
    더 뜬다. 전에는 켤 때만 떠서, 자정을 넘겨 켜 둔 검수 서버는 다시 켤 때까지 새 사본이 없었다(검수 사본의 11-20 작업 —
    docs/next.md 6번). 변경 요청 앞이면 충분하다 — 그 전까지 DB 는 어제 끝 상태 그대로다(자정을 넘겨 도는 자동 라벨링
    작업이 쓰는 몫만 다음 변경 요청 때의 사본에 섞인다). 동시에 들어온 요청에도 하나만 뜨게 잠근다. 실패해도 검수는
    되어야 하므로 알리기만 하고 그날은 다시 시도하지 않는다(디스크가 찼을 때 저장마다 사본을 뜨려 들지 않게).

    **`day` 는 사본을 다 뜬(또는 실패한) 뒤에 바꾼다.** 뜨기 전에 바꾸면, 뜨는 동안 들어온 다른 변경
    요청이 `due()` 에서 '오늘 것은 끝났다' 를 보고 잠금을 기다리지 않은 채 DB 에 써 버렸다 — 날이 바뀐 뒤의 변경이 그날 사본에
    섞일 수 있었다. 지금은 그 요청도 `run` 의 잠금에서 기다렸다가, 앞의 것이 끝난 것을 보고 지나간다.
    """

    def __init__(self, store: Store, keep: int, label: str) -> None:
        self.store, self.keep, self.label = store, keep, label
        self.day = None                         # 마지막으로 사본을 뜬(또는 뜨다 실패한) 날 (date)
        self.lock = threading.Lock()

    def due(self) -> bool:
        return self.keep > 0 and datetime.now().date() != self.day

    def run(self, why: str = "") -> Path | None:
        if self.keep <= 0:
            return None
        with self.lock:
            now = datetime.now()
            if now.date() == self.day:          # 같이 기다리던 요청 — 앞의 것이 이미 떴다
                return None
            try:
                made = self.store.backup_daily(self.keep, now=now)
            except Exception as exc:  # noqa: BLE001
                print(f"[{self.label}] DB 백업 실패 (검수는 계속됩니다): {exc}")
                return None
            finally:
                self.day = now.date()           # 끝난 뒤에야 — 그 전까지 다른 변경 요청은 due() 가 참이라 잠금에서 기다린다
        if made:
            print(f"[{self.label}] DB 백업{why}: {made}")
        return made


class _BackupOnWrite:
    """변경 요청 앞에서, 하루 사본이 밀렸으면(_DailyBackup.due) 먼저 뜬다. 하루에 한 요청만 기다린다 — 그 밖에는 날짜
    비교 하나다. 프로젝트 앱마다 건다(탭 서버에서도 프로젝트마다 제 DB 를 뜬다). _RequestGuard 가 막은 요청은 오지 않는다."""

    def __init__(self, app, daily: _DailyBackup) -> None:
        self.app, self.daily = app, daily

    async def __call__(self, scope, receive, send) -> None:
        if scope["type"] == "http" and scope["method"] not in _SAFE_METHODS and self.daily.due():
            await run_in_threadpool(self.daily.run, " (날이 바뀜)")
        await self.app(scope, receive, send)


def _json_finite(v):
    """JSON 에 넣을 수 없는 수(NaN·±Infinity)를 글자로 바꾼다 — 422 응답의 detail.input 용."""
    if isinstance(v, float) and not math.isfinite(v):
        return str(v)
    if isinstance(v, dict):
        return {k: _json_finite(x) for k, x in v.items()}
    if isinstance(v, (list, tuple)):
        return [_json_finite(x) for x in v]
    return v


async def _validation_error(request, exc: RequestValidationError) -> JSONResponse:
    """FastAPI 기본 422 와 같고, 받은 값(input)의 NaN·Infinity 만 글자로 바꾼다. 본문의 NaN 을 BoxIn 이
    거르면 그 값이 detail.input 에 그대로 실려 Starlette JSONResponse(allow_nan=False)가 422 대신 500 을 냈다."""
    return JSONResponse(status_code=422, content={"detail": _json_finite(jsonable_encoder(exc.errors()))})


async def _sqlite_overflow(request, exc: OverflowError) -> JSONResponse:
    """요청에 실린 정수(주소의 이미지 번호·쿼리·본문)가 SQLite 정수의 범위(±2^63)를 넘으면 sqlite3 가 값을 넘길 때 OverflowError 를
    낸다 — 500 대신 400 (2026-12-09 Gemini 묶음 15 P2-7; 끝점마다 `int` 의 범위를 적지 않고 한 곳에서). sqlite3 의 그 글이 아닌
    OverflowError 는 그대로 500 이다(우리 코드의 셈이 넘친 것 — 400 으로 가리지 않는다)."""
    if "SQLite INTEGER" not in str(exc):
        raise exc
    return JSONResponse(status_code=400, content={"detail": "번호가 너무 큽니다 — SQLite 정수의 범위(2^63 미만) 안의 수를 주세요."})


def weights_changed_reply(exc: Exception) -> JSONResponse:
    """시작 모델 파일이 화면이 읽은 뒤(또는 읽는 사이) 바뀌었다 — 409 에 `weights_changed` 를 실어 화면이 그 파일을 다시 읽게 한다(4차
    리뷰: 전에는 글만 보내, 화면은 같은 옛 지문으로 다시 눌러 같은 409 를 받았다). 아무것도 만들거나 바꾸지 않았다."""
    return JSONResponse(status_code=409, content={"detail": str(exc), "weights_changed": True})


def _tag_filter(tag: str | None, xtag: str | None, tagmode: str) -> TagFilter | None:
    """목록 API 의 태그 조건(store.TagFilter). `tag=__none__` 이면 태그 없는 것 — xtag·tagmode 는 보지 않는다."""
    if tag == NO_TAG:
        return TagFilter(none=True)
    if tagmode not in ("all", "any"):
        raise HTTPException(400, f"알 수 없는 tagmode: {tagmode} (all 또는 any)")
    inc, exc = _id_list(tag, "태그"), _id_list(xtag, "뺄 태그")
    if set(inc) & set(exc):
        raise HTTPException(400, "같은 태그를 넣기와 빼기에 함께 줄 수 없습니다.")
    return TagFilter(tuple(inc), tuple(exc), tagmode == "any") if inc or exc else None


def _work_filter(wb: str | None) -> int | str | None:
    """목록 API 의 `wb=` 를 store 의 작업 배치 조건으로 — 번호, `__none__`(배치 없음), 없으면 None. 읽을 수 없으면 400."""
    if wb is None or wb == "":
        return None
    if wb == NO_WORK:
        return NO_WORK
    n = _to_id(wb)
    if n is None:
        raise HTTPException(400, f"작업 배치 번호로 읽을 수 없습니다: {wb[:40]}")
    return n


def create_app(cfg: Config, *, label: str = "이 프로젝트", bind_host: str | None = None,
               guard: bool = True) -> FastAPI:
    """프로젝트 하나의 앱. guard 는 바깥 앱일 때만 켠다 — 탭 서버(create_multi_app)는 바깥 앱이 한 번 건다.
    bind_host 는 서버가 연 주소(labeler.py review 의 --host, 없으면 config 의 server.host) — _RequestGuard 참고."""
    store = Store(cfg.db)
    # 열 때 한 일 — 열을 더함(작업 배치 2026-11-23·상대경로 11-28, 직전 사본 경로)·옮긴 DB 의 이미지 경로 다시 찾기(Store.__init__)
    for line in store.open_notes():
        print(f"[{label}] {line}")
    # DB 하루 사본 (<DB 폴더>/backups/, 최근 backup.keep 개) — 켤 때, 그리고 켜 둔 채 날이 바뀌면 그날 첫 변경 요청
    # 앞에서(_DailyBackup·_BackupOnWrite, 2026-11-21). 실패해도 검수는 되어야 하므로 알리기만 한다. **켤 때 DB 에 쓰는 것(아래
    # 클래스 맞추기)보다 앞이다** — 그날 사본이 쓰기 전 DB 여야 한다(2026-12-04 B1 검증: 전에는 맞춘 뒤에 떠서 맞추기 전 사본이 없었다)
    try:
        keep = int(cfg.get("backup.keep", 14))
    except (TypeError, ValueError) as exc:
        print(f"[{label}] DB 백업 실패 (검수는 계속됩니다): backup.keep — {exc}")
        keep = 0
    daily = _DailyBackup(store, keep, label)
    daily.run()
    # 설정에만 있는 뒤쪽 클래스를 DB 에 붙인다 — 시작 모델 바꾸기가 설정 파일을 쓴 뒤 DB 에 쓰기 전에 끊긴 때 등(덮지는 않는다 —
    # 앞부분이 다르면 알리기만, ingest.heal_config_classes — 2026-12-04 세 번째 리뷰 검증·B1 검증). 못 해도 서버는 켠다 — 그 함수는
    # 예외를 내지 않지만, 설정의 값 하나가 서버를(탭 서버면 모든 프로젝트를) 못 켜게 하지 않게 여기서도 받는다(전에는 classes 가 숫자·참·실수면 그 함수의 첫 줄이 TypeError 를 냈다)
    try:
        for line in heal_config_classes(cfg, store):
            print(f"[{label}] {line}")
    except Exception as exc:
        print(f"[{label}] [경고] 설정과 DB 의 클래스를 맞추지 못했습니다({type(exc).__name__}: {exc})")
    # 시작 모델 바꾸기의 복사가 끊겨(창 닫기·정전) 남은 수백 MB 임시 파일 — 같은 가중치를 다시 고를 때만 덮였다(projects.sweep_stale_copies). 한 시간 넘게 안 바뀐 것만 — 다른 서버가 지금 복사하는 것은 건드리지 않는다
    from .projects import sweep_stale_copies

    try:
        weights_dir = cfg.weights.parent
    except TypeError:
        # model.weights 가 경로 글자가 아니다(손으로 고친 숫자 등) — 서버는 켜되(전에는 TypeError 로
        # 서버를, 여러 프로젝트를 띄우면 모두를 못 켰다) 무엇을 고칠지 말한다: 이 프로젝트의 상태·시작 모델 창·자동 라벨링은 고칠 때까지
        # 오류를 내고 학습은 끝난 뒤 운영 가중치를 올리지 못한다(전에는 '치우기를 건너뜁니다' 만 찍었다)
        weights_dir = None
        print(f"[{label}] [경고] 설정 파일({cfg.path.name})의 model.weights 가 경로가 아닙니다"
              f"({type(cfg.get('model.weights')).__name__}: {repr(cfg.get('model.weights'))[:40]}) — 고칠 때까지 이 프로젝트의 화면"
              "(상태·시작 모델 창)과 자동 라벨링이 오류를 내고, 학습은 끝난 뒤 운영 가중치를 올리지 못합니다. 설정 파일의 "
              "model.weights 를 가중치 경로로 고친 뒤 서버를 다시 켜세요(끊긴 시작 모델 복사 치우기도 건너뜁니다)")
    if weights_dir is not None:
        try:
            for line in sweep_stale_copies(weights_dir):
                print(f"[{label}] {line}")
        except Exception as exc:        # 못 해도 서버는 켠다
            print(f"[{label}] [경고] 끊긴 시작 모델 복사 치우기를 건너뜁니다({type(exc).__name__}: {exc})")
    # 이름을 바꿔 가져온 클래스(class_map, 2026-11-29)가 어긋났으면 알린다 — 그 모델 클래스의 예측은 버려진다
    try:
        for line in alias_conflicts(cfg.class_map, store.get_classes()):
            print(f"[{label}] [경고] {line}")
    except ValueError as exc:
        print(f"[{label}] [경고] {exc} — 자동 라벨링·예측 비교가 이 설정을 고칠 때까지 멈춥니다")
    jobs = JobManager(label)          # label 은 'GPU 를 누가 쓰는 중' 안내에 쓰인다
    # 스캔(ingest)은 '폴더 스캔' 작업과 영상 캡처의 '넣기'(작업 큐 밖, capture.py)가 함께 부른다 — 겹치지 않게
    ingest_lock = threading.Lock()
    sam = Segmenter(cfg)
    live = LiveDetector(cfg)          # '예측 비교'(P). 처음 쓸 때 올린다
    app = FastAPI(title="Local Auto Labeling", docs_url="/api/docs")
    app.add_exception_handler(RequestValidationError, _validation_error)
    app.add_exception_handler(OverflowError, _sqlite_overflow)

    def free_gpu() -> None:
        """학습·자동 라벨링을 시작하기 전에 검수용 모델(SAM·예측 비교)을 내린다.
        8GB 카드에서는 몇백 MB 도 아깝고, 모자라면 에러 없이 느려지기만 한다(함정 9).
        다른 탭(프로젝트)에서 올린 것도 함께 내린다 — GPU 는 프로세스 전체가 하나다."""
        from . import predictor as _p, segmenter as _s

        for m in {sam, live, _s._active, _p._live_active}:
            if m is not None:
                m.release()

    app.add_middleware(_BackupOnWrite, daily=daily)     # 하루 사본(위) — 켜 둔 채 날이 바뀌면 그날 첫 변경 요청 앞에서

    def score_of(boxes: list[Box]) -> float:
        """박스 목록의 검수 우선순위(uncertainty). 같은 자리 일괄 수정·되돌리기도 이것으로 다시 매긴다."""
        return image_uncertainty(
            [b.conf for b in boxes],
            low=float(cfg.get("review.low_band", 0.30)),
            high=float(cfg.get("review.high_band", 0.80)),
            empty=float(cfg.get("review.empty_score", 0.60)),
        )

    # 클래스 목록을 바꾸는 길(클래스 추가·고치기·시작 모델 바꾸기)을 한 줄로 세운다 — 시작 모델 바꾸기가 계획한 목록으로 쓰는 사이
    # 더한 클래스가 덮이지 않게
    class_lock = threading.Lock()

    def save_boxes(image_id: int, boxes: list[Box], *, source: str, batch: str | None = None,
                   masks: list | None = None, expect_rev: int | None = None,
                   class_names: dict[int, str] | None = None, revive_unlabeled: bool = False,
                   expect_size: tuple[int, int] | None = None):
        """박스(와 masks 를 주면 가릴 영역)를 저장하고 검수 우선순위를 다시 매긴다. (바뀌기 전 개수, 뒤 개수, 편집 버전).
        expect_rev 가 지금 버전과 다르면 store.EditConflict, 박스의 클래스가 쓰는 순간 목록에 없으면 store.UnknownClass(둘 다
        아무것도 안 씀 — 부르는 쪽이 요청을 받을 때 번호를 봤어도 그새 맨 끝 클래스를 지웠을 수 있다). class_names(화면이 번호를 고를
        때 든 {번호: 이름})를 주면 이름이 다를 때 store.ClassesChanged(아무것도 안 씀 — 그새 지우고 같은 번호로 새 클래스를 더했다)."""
        # 우선순위는 store 가 쓴 뒤의 가릴 영역으로 매긴다(가려져 학습에서 빠지는 박스는 세지 않는다 — store.scored_boxes)
        return store.set_boxes_rev(image_id, boxes, score=score_of, source=source, batch=batch,
                                   masks=masks, expect_rev=expect_rev,
                                   check_classes=True if class_names is None else class_names,
                                   revive_unlabeled=revive_unlabeled, expect_size=expect_size)

    def saved_score(image_id: int):
        """저장한 뒤 이 이미지의 검수 우선순위 — 화면이 목록 줄의 색을 맞춘다(가릴 영역만 바꾼 저장도 값이 바뀐다)."""
        row = store.get_image(image_id)
        return row["uncertainty"] if row else None

    def check_mask_count(masks_in: list[MaskIn]) -> None:
        """한 장 한도(MAX_MASKS)와 다각형 꼭짓점 한도(MAX_POINTS) — 넘으면 400 (화면 app.js 도 같은 한도로 막는다)."""
        if len(masks_in) > MAX_MASKS:
            raise HTTPException(400, f"가릴 영역은 한 장에 {MAX_MASKS}개까지입니다.")
        if any(m.pts is not None and len(m.pts) > MAX_POINTS for m in masks_in):
            raise HTTPException(400, f"다각형의 꼭짓점은 {MAX_POINTS}개까지입니다.")

    def clean_mask_input(row, masks_in: list[MaskIn] | None) -> list | None:
        """요청의 영역을 정리한다. 너무 많으면 400. test 이미지도 받는다 — 그 영역은 칠하지 않고 채점에서 뺀다(masks.py 'test 의
        영역', 2026-11-24 사용자 결정. 그 전에는 409 로 막았다)."""
        if masks_in is None:
            return None
        check_mask_count(masks_in)
        return clean_masks([m.value() for m in masks_in])

    # ------------------------------------------------------------- 상태 / 목록

    def _rel(p: Path) -> str:
        """확인창에 보여 줄 경로 — 사용자 데이터 폴더(개발 모드 = 저장소) 안이면 상대경로, 밖이면 그대로."""
        try:
            return Path(p).resolve().relative_to(ROOT).as_posix()
        except ValueError:
            return str(p)

    # 정리·내보내기 확인창에 쓰는 이 프로젝트의 실제 폴더 (예전엔 문구에 옛 경로가 박혀 있었다).
    # 설정이 앱과 함께 고정이라 한 번만 계산한다 — /api/state 는 박스를 저장할 때마다 불린다.
    ui_paths = {
        "unlabeled": _rel(cfg.unlabeled),
        "labeled": _rel(cfg.labeled),
        "export": _rel(default_export_dir(cfg)),
    }

    # 엔드포인트의 `-> dict` 반환 주석은 지우지 말 것 — FastAPI 가 이 주석으로 Pydantic 직렬화를 거쳐
    # NaN(작업 결과의 지표 등)을 null 로 바꿔 준다. 빼면 Starlette JSONResponse(allow_nan=False)가 500 을 낸다.
    @app.get("/api/state")
    def get_state() -> dict:
        job = jobs.current()
        classes = store.get_classes()
        per_class = store.class_box_counts()      # 가릴 영역이 반 이상 덮은 박스는 total 에서 빼고 masked 로
        return {
            "classes": classes,
            "class_boxes": [per_class.get(i, {"total": 0}) for i in range(len(classes))],
            "class_locked": sorted(class_locked(classes)),
            "counts": store.counts(),
            "weights": cfg.active_weights(),
            "trained": cfg.weights.exists(),
            "confident_at": float(cfg.get("predict.confident_at", 0.90)),
            "job": job.to_dict() if job else None,
            "queue": jobs.queue(),          # 대기열(배치 자동 라벨링 — jobs.py 머리말)
            "dequeued": jobs.from_queue(),  # 대기열에서 시작한 최근 작업 — 화면이 보지 못한 사이 끝난 것을 알린다(app.js noteDequeued)
            "paths": ui_paths,
            "tiles": _tile_settings(),      # 모델 메뉴 '자동 라벨링 (타일)' 의 설명(app.js tilesTitle)
        }

    def _tile_settings() -> dict | None:
        """지금 설정의 predict.tiles(`tiling.settings` — 없는 키는 기본값). 화면이 타일 메뉴의 설명을 이 값으로 만든다(2026-12-13 UI 리뷰
        P2-5 — 12-12 에 확대 확인을 큰 사진에만 남긴 뒤에도 index.html 에 박아 둔 글은 '모든 박스를 확인' 이라고 적고 있었다). 설정이
        틀렸으면 None — 상태 받기는 실패하지 않고, 타일 작업을 시작할 때 그 오류를 말한다."""
        try:
            return tile_settings(cfg)
        except ValueError:
            return None

    def _list_row(r: dict) -> dict:
        out = {
            "id": r["id"],
            "name": r["name"],
            "status": r["status"],
            "source": r["source"],
            "width": r["width"],
            "height": r["height"],
            "n_boxes": r["n_boxes"],
            "rev": r["rev"],           # 목록이 보인 편집 버전 — 이미지 보기의 '미라벨로' 가 실어 보낸다
            "uncertainty": round(float(r["uncertainty"]), 4),
            "camera": r.get("camera"),
            "domain": r.get("domain"),
            "split": r.get("split"),
            "work": r.get("work_batch"),
            "tags": sorted(int(t) for t in r["tag_ids"].split(",")) if r.get("tag_ids") else [],
        }
        if "rare_score" in r:      # '드문 클래스 먼저' 정렬일 때만
            out.update(rare_score=r["rare_score"], rare_cls=r["rare_cls"],
                       rare_groups=r["rare_groups"])
        return out

    @app.get("/api/images")
    def list_images(
        # limit 은 1 이상·offset 은 0 이상 (2026-12-09 Gemini 묶음 15 P2-7) — SQLite 는 LIMIT -1 을 '끝까지' 로 읽어 음수 limit 이 한도 없이
        # 전부를 돌려줬고, 음수 offset 은 id 목록의 잘라 내기(found[offset:…])를 뒤에서부터로 바꿨다
        status: str = "pending", limit: int = Query(300, ge=1), offset: int = Query(0, ge=0), order: str = "uncertainty",
        ids: str | None = None, cls: str | None = None, empty: bool = False,
        camera: str | None = None, domain: str | None = None, split: str | None = None,
        tag: str | None = None, xtag: str | None = None, tagmode: str = "all", wb: str | None = None,
    ) -> dict:
        """`cls=2,4` 는 **두 클래스를 모두 가진** 이미지만, `empty=1` 은 박스가 없는 이미지만.

        둘을 같이 주면 `empty` 가 이긴다 (store.list_images 참고). `domain=__none__` 은 미분류,
        `split=__none__` 은 미배정. `tag=3,7` 은 그 태그가 **모두** 붙은 것(`tagmode=any` 면 하나라도),
        `xtag=5,9` 는 그중 하나라도 붙은 것을 뺀다. `tag=__none__` 은 태그 없는 것(`xtag` 는 보지 않는다).
        `wb=7` 은 작업 배치 7 의 이미지만, `wb=__none__` 은 배치 없는 이미지(workbatch.py).
        """
        if ids is not None:
            # 'id 로 열기': 쉼표·공백으로 구분한 id 와 범위(5493-5497). 상태 필터를 무시하고 준 순서대로.
            wanted = _id_ranges(ids)
            found = store.list_images(ids=wanted, limit=len(wanted) or 1)
            found_ids = {r["id"] for r in found}
            return {
                "total": len(found),
                "offset": offset,
                "images": [_list_row(r) for r in found[offset:offset + limit]],
                "missing": [i for i in wanted if i not in found_ids],
            }

        wanted_cls: list[int] | None = None
        if cls:
            n_classes = len(store.get_classes())
            wanted_cls = sorted(_id_list(cls, "클래스"))
            if any(c >= n_classes for c in wanted_cls):
                raise HTTPException(400, f"없는 클래스 번호입니다: {wanted_cls}")

        camera = camera or None     # `camera=__none__` 은 출처 없는 이미지(legacy) — store.NO_CAMERA
        domain = domain or None
        if domain and domain not in (*DOMAINS, NO_DOMAIN):
            raise HTTPException(400, f"알 수 없는 도메인: {domain}")
        split = split or None
        if split and split not in (*SPLITS, NO_SPLIT):
            raise HTTPException(400, f"알 수 없는 분할: {split}")
        tag_f = _tag_filter(tag, xtag, tagmode)
        work = _work_filter(wb)
        rows = store.list_images(
            status=status, limit=limit, offset=offset, order=order,
            classes=wanted_cls, empty=empty, camera=camera, domain=domain, split=split, tag=tag_f, work=work,
        )
        if empty or wanted_cls or camera or domain or split or tag_f is not None or work is not None:
            # 거르면 상태별 개수를 쓸 수 없다. 목록 묶음이 이 수로 나뉘므로 같은 조건으로 센다.
            total = store.count_images(status=status, classes=wanted_cls, empty=empty,
                                       camera=camera, domain=domain, split=split, tag=tag_f, work=work)
        else:
            counts = store.counts()
            if status == LIVE:          # 휴지통만 뺀 전부 (store._list_where)
                total = counts["total"] - counts.get("trashed", 0)
            else:
                total = counts["total"] if status in ("all", None) else counts.get(status, 0)
        return {"total": total, "offset": offset, "images": [_list_row(r) for r in rows]}

    def _cameras() -> tuple[dict, str | None]:
        """등록 파일의 카메라와 읽기 오류. 화면 표시용이라 오류가 나도 목록은 DB 로 보여 준다."""
        try:
            return load_cameras(cfg.cameras), None
        except ValueError as exc:
            return {}, str(exc)

    def _camera_place(key: str | None) -> str | None:
        if not key:
            return None
        cam = _cameras()[0].get(key)
        return cam.place if cam else None

    @app.get("/api/cameras")
    def list_cameras() -> dict:
        """카메라 필터용: DB 에 있는 카메라(휴지통 제외)와 등록 파일의 장소·형태 (docs/provenance.md).
        registered 는 등록 파일의 카메라 전부(이미지가 아직 없는 것도) — 이미지 보기의 '카메라 옮기기' 가 고를 목록이다."""
        reg, error = _cameras()
        counts = store.camera_counts()
        cams = [{"key": k, "n": n, "place": reg[k].place if k in reg else None,
                  "kind": reg[k].kind if k in reg else None,
                  "mount": reg[k].mount if k in reg else None,
                  "split": reg[k].split if k in reg else None}
                for k, n in sorted((k, n) for k, n in counts.items() if k)]
        registered = [{"key": k, "n": counts.get(k, 0), "place": c.place, "kind": c.kind, "mount": c.mount, "split": c.split}
                      for k, c in sorted(reg.items())]
        return {"cameras": cams, "registered": registered, "no_camera": counts.get(None, 0), "none_key": NO_CAMERA,
                "error": error}

    # ── 작업 배치 (2026-11-23 사용자 요청, workbatch.py · web/work.js): 한 번에 넣은 묶음을 따로 보고 검수한 뒤 데이터셋에 ──
    # 주소를 /api/images/… 밑에 두지 않는다({image_id} 경로와 겹치면 FastAPI 가 422 에서 멈춘다 — /api/bulk 와 같은 이유).

    def _work_out(row: dict, cams: dict | None = None) -> dict:
        """화면에 주는 배치 한 줄 — 카메라에 장소를 붙인다(장소는 화면에만 쓴다). 여러 줄을 낼 때는 등록(`cams`)을 한 번
        읽어 넘긴다 — 안 넘기면 줄마다 cameras.yaml 을 다시 읽는다(2026-11-27: 목록이 배치 수만큼 읽었다)."""
        if cams is None:
            cams = _cameras()[0]
        return {**row, "kind_name": WORK_KIND_NAMES.get(row["kind"], row["kind"]),
                "cameras": [{**c, "place": cams[c["key"]].place if c["key"] in cams else None} for c in row["cameras"]]}

    def _work_brief(batch_id) -> dict | None:
        return None if batch_id is None else store.work_batch_brief(int(batch_id))

    def _work_or_404(batch_id: int) -> dict:
        row = store.get_work_batch(batch_id)
        if row is None:
            raise HTTPException(404, "그런 작업 배치가 없습니다.")
        return row

    @app.get("/api/work-batches")
    def list_work_batches() -> dict:
        """작업 배치 전부(새것부터)와 배치 없는 이미지의 상태별 장수. 필터 칸과 '작업 배치' 보기가 함께 쓴다."""
        cams = _cameras()[0]
        return {"batches": [_work_out(r, cams) for r in store.list_work_batches()],
                "unbatched": store.unbatched_counts(), "none_key": NO_WORK,
                "name_max": WORK_NAME_MAX}

    @app.get("/api/work-batches/{batch_id}")
    def get_work_batch(batch_id: int) -> dict:
        return _work_out(_work_or_404(batch_id))

    @app.put("/api/work-batches/{batch_id}")
    def edit_work_batch(batch_id: int, payload: WorkBatchEditIn) -> dict:
        """이름·'모아서 한꺼번에'(hold)를 고친다 — 보낸 칸만. 이미지의 상태는 바꾸지 않는다: hold 를 꺼도 이미 '검수 끝' 인
        장은 그대로 남아 '데이터셋에 추가' 를 기다린다."""
        sent = payload.model_fields_set
        try:
            ok = store.update_work_batch(batch_id, name=payload.name, set_name="name" in sent,
                                         hold=payload.hold if "hold" in sent else None)
        except ValueError as exc:
            raise HTTPException(400, str(exc)) from exc
        if not ok:
            raise HTTPException(404, "그런 작업 배치가 없습니다.")
        return _work_out(_work_or_404(batch_id))

    @app.post("/api/work-batches/{batch_id}/add")
    def add_work_batch_to_dataset(batch_id: int) -> dict:
        """그 배치의 '검수 끝' 을 전부 승인(데이터셋)으로 올린다. 검수 대기·미라벨은 그대로 둔다 — 사람이 보지 않은
        이미지는 이 길로도 승인되지 않는다."""
        _work_or_404(batch_id)
        added = store.add_reviewed_to_dataset(batch_id)
        print(f"[{label}] 작업 배치 {batch_id}: 검수 끝 {added}장을 데이터셋(승인)에 넣음")
        return {"ok": True, "added": added, "batch": _work_out(_work_or_404(batch_id))}

    @app.get("/api/domains")
    def list_domains() -> dict:
        """도메인 필터용: 도메인별 이미지 수(휴지통 제외)와 미분류 수."""
        counts = store.domain_counts()
        return {"domains": [{"key": d, "n": counts.get(d, 0)} for d in DOMAINS],
                "none": counts.get(None, 0), "none_key": NO_DOMAIN}

    @app.get("/api/splits")
    def list_splits() -> dict:
        """분할 필터용: 분할별 이미지 수(휴지통 제외)와 미배정 수. 분할은 여기서 바꾸지 않는다."""
        counts = store.split_counts()
        return {"splits": [{"key": s, "n": counts.get(s, 0)} for s in SPLITS],
                "none": counts.get(None, 0), "none_key": NO_SPLIT}

    # ── 데이터 점검 (2026-11-15 사용자 요청, health.py · web/health.js): 지금 데이터의 생김새를 센다. 읽기만 한다 ──

    def _health_snapshot(scope: str, *, tags: bool = True) -> dict:
        if scope not in HEALTH_SCOPES:
            raise HTTPException(400, f"알 수 없는 범위: {scope}")
        return store.health_snapshot(approved_only=scope == "approved", tags=tags)

    def _health_masked(masked: str) -> bool:
        if masked not in ("drop", "keep"):
            raise HTTPException(400, f"masked 는 drop 또는 keep 입니다: {masked}")
        return masked == "drop"

    def _health_cls(cls: int | None) -> int | None:
        """히트맵을 거를 클래스 번호 — 목록 밖 번호(음수 포함)도 받는다: 데이터 점검의 클래스 표가 그런 박스를 cls_N 줄로 보이고, 그 줄을
        누르면 화면이 이 번호로 박스 위치를 연다(health.js hcOpenClass). 전에는 음수를 400 으로 막아, 음수 박스가 맨 끝 클래스로 세이던
        것을 고친 뒤(2026-12-09 Gemini 묶음 15 P2-8) 그 줄을 눌러도 열리지 않았다. 번호는 박스와 견주기만 한다(DB 에 넘기지 않는다)."""
        return cls

    @app.get("/api/health")
    def get_health(scope: str = "approved", imgsz: int | None = None, masked: str = "drop",
                   heat: bool = False, cls: int | None = None, camera: str | None = None) -> dict:
        """데이터 점검 화면의 수치 전부. `scope=approved` 는 승인 이미지만(학습에 들어가는 것), `all` 은 휴지통만 뺀다.
        `imgsz` 는 박스 크기를 잴 학습 입력 크기(비우면 model.imgsz) — 긴 변을 거기에 맞췄을 때의 짧은 변 px 로 센다.
        `masked=drop`(기본)은 가릴 영역이 반 이상 덮어 학습 라벨에서 빠지는 박스를 세지 않고, `keep` 은 DB 박스를 전부 센다.
        `heat=1` 이면 **같은 스냅샷으로** 히트맵도 `heatmap` 에 싣는다(`cls`·`camera` 는 /api/health/heatmap 과 같고 히트맵만
        거른다) — 화면을 열 때 DB 를 두 번 읽고 덮인 몫을 두 번 재지 않게."""
        size = int(cfg.imgsz) if imgsz is None else int(imgsz)
        if not 32 <= size <= 8192:
            raise HTTPException(400, "imgsz 는 32~8192 입니다.")
        drop = _health_masked(masked)
        heat_cls = _health_cls(cls) if heat else None
        snap = _health_snapshot(scope)
        gone = health_masked_out(snap) if heat else None    # 덮인 몫을 한 번만 재서 수치와 히트맵이 함께 쓴다
        reg, error = _cameras()
        out = health_report(snap, store.get_classes(), reg, scope=scope, imgsz=size, drop_masked=drop, gone=gone,
                            val_ratio=float(cfg.get("train.val_ratio", 0.2)),
                            test_ratio=float(cfg.get("train.test_ratio", 0.0)), counts=store.counts())
        # list_status: 이 범위와 **같은 이미지**를 주는 목록 상태 필터 — 화면이 줄을 눌러 이미지 보기로 넘길 때 쓴다.
        # 범위 all 은 휴지통을 빼므로 목록의 'all'(휴지통 포함)이 아니라 LIVE 다 (2026-11-15 리뷰에서 고침)
        out.update(default_imgsz=int(cfg.imgsz), camera_error=error, none_camera=NO_CAMERA, none_split=NO_SPLIT,
                   list_status="approved" if scope == "approved" else LIVE)
        if heat:
            out["heatmap"] = health_heatmap(snap, cls=heat_cls, camera=camera or None, drop_masked=drop, gone=gone)
        return out

    @app.get("/api/health/heatmap")
    def get_health_heatmap(scope: str = "approved", cls: int | None = None, camera: str | None = None,
                           cell: str | None = None, masked: str = "drop") -> dict:
        """박스 중심이 놓인 자리의 격자(정규화 좌표, health.GRID). `cls`·`camera`(출처 없음은 `__none__`)로 거르고,
        `cell=x,y` 를 주면 격자 대신 **그 칸에 박스 중심이 있는 이미지 id 만** 준다(`cell` — 많으면 앞의 1,000개).
        `masked` 는 /api/health 와 같다. 조건을 바꿔 히트맵만 다시 받을 때·칸을 누를 때 쓴다(화면을 열 때는 /api/health 의
        `heat=1`). 태그 수는 세지 않고, 덮인 몫은 거른 뒤 남은 박스만 잰다."""
        drop = _health_masked(masked)
        cls = _health_cls(cls)
        at = None
        if cell:
            m = re.fullmatch(r"(\d{1,3}),(\d{1,3})", cell.strip())
            if not m or int(m[1]) >= HEALTH_GRID[0] or int(m[2]) >= HEALTH_GRID[1]:
                raise HTTPException(400, f"칸은 x,y 로 적습니다(0~{HEALTH_GRID[0] - 1}, 0~{HEALTH_GRID[1] - 1}): {cell}")
            at = (int(m[1]), int(m[2]))
        snap = _health_snapshot(scope, tags=False)
        if at is not None:      # 칸을 눌렀을 때 — 그 칸의 박스만 잰다(격자 전체를 다시 세지 않는다, 2026-11-15)
            return {"grid": list(HEALTH_GRID),
                    "cell": health_cell_images(snap, at, cls=cls, camera=camera or None, drop_masked=drop)}
        return health_heatmap(snap, cls=cls, camera=camera or None, drop_masked=drop)

    # ── 태그: 비슷한 이미지끼리 사람이 이름을 붙여 묶는다. 라벨이 아니다 ──

    @app.get("/api/tags")
    def list_tags() -> dict:
        """태그(이름순)와 붙은 이미지 수, 태그 없는 이미지 수(모두 휴지통 제외)."""
        return {"tags": store.list_tags(), "none": store.untagged_count(), "none_key": NO_TAG}

    @app.post("/api/tags")
    def create_tag(payload: TagIn) -> dict:
        try:
            tag_id = store.create_tag(payload.name)
        except ValueError as exc:
            raise HTTPException(400, str(exc)) from exc
        return {"ok": True, "id": tag_id}

    @app.put("/api/tags/{tag_id}")
    def rename_tag(tag_id: int, payload: TagIn) -> dict:
        try:
            found = store.rename_tag(tag_id, payload.name)
        except ValueError as exc:
            raise HTTPException(400, str(exc)) from exc
        if not found:
            raise HTTPException(404, "없는 태그입니다.")
        return {"ok": True}

    @app.delete("/api/tags/{tag_id}")
    def delete_tag(tag_id: int) -> dict:
        n = store.delete_tag(tag_id)
        if n is None:
            raise HTTPException(404, "없는 태그입니다.")
        return {"ok": True, "detached": n}

    @app.post("/api/images/{image_id}/tags")
    def post_image_tag(image_id: int, payload: ImageTagIn) -> dict:
        """이 이미지에 태그를 붙이거나 뗀다. (같은 장면 묶음째 하기는 2026-11-04 사용자 결정으로 뺐다.)"""
        if store.get_image(image_id) is None:
            raise HTTPException(404, "이미지를 찾을 수 없습니다.")
        try:
            n = store.set_image_tag([image_id], payload.tag_id, payload.on)
        except ValueError as exc:
            raise HTTPException(404, str(exc)) from exc
        return {"ok": True, "changed": n}

    @app.post("/api/images/{image_id}/domain")
    def post_domain(image_id: int, payload: DomainIn) -> dict:
        """이 이미지의 도메인을 정한다. (같은 장면 묶음째 하기는 2026-11-04 사용자 결정으로 뺐다.)"""
        if store.get_image(image_id) is None:
            raise HTTPException(404, "이미지를 찾을 수 없습니다.")
        try:
            n = store.set_domain([image_id], payload.domain)
        except ValueError as exc:
            raise HTTPException(400, str(exc)) from exc
        return {"ok": True, "changed": n}

    # ── 이미지 보기 탭: 여러 장을 골라 태그·도메인을 한꺼번에 바꾼다 ──
    # /api/images/... 밑에 두지 않는다 — /api/images/{image_id}/... 와 겹치면 FastAPI 는 그 경로로 들어가
    # image_id 검사(422)에서 멈추고 다음 경로를 찾지 않는다.

    @app.post("/api/bulk/tag")
    def bulk_tag(payload: BulkTagIn) -> dict:
        """이미지 여러 장에 태그를 붙이거나 뗀다. changed = 실제로 바뀐 장수."""
        if not payload.ids:
            raise HTTPException(400, "이미지를 고르세요.")
        try:
            n = store.set_image_tag(sorted(set(payload.ids)), payload.tag_id, payload.on)
        except ValueError as exc:
            raise HTTPException(404, str(exc)) from exc
        return {"ok": True, "changed": n}

    @app.post("/api/bulk/domain")
    def bulk_domain(payload: BulkDomainIn) -> dict:
        """이미지 여러 장의 도메인을 정한다(None = 미분류). changed = 바꾼 행 수."""
        if not payload.ids:
            raise HTTPException(400, "이미지를 고르세요.")
        try:
            n = store.set_domain(sorted(set(payload.ids)), payload.domain)
        except ValueError as exc:
            raise HTTPException(400, str(exc)) from exc
        return {"ok": True, "changed": n}

    @app.post("/api/bulk/unlabel")
    def bulk_unlabel(payload: UnlabelIn) -> dict:
        """검수 대기 이미지의 박스를 지우고 미라벨로 (2026-12-07 사용자 요청). 검수 대기가 아닌 장은 건너뛰고 skipped 에 지금 상태를
        적는다. 일괄 수정 묶음(batch)이라 상단 변경 기록에서 되돌린다 — 박스와 함께 검수 대기로 돌아간다(store.revert_batch).
        가릴 영역·태그는 그대로. next_id 는 라벨링 한 장일 때 넘어갈 다음 검수 대기(상태 바꾸기와 같다).
        답의 batch 는 **지운 박스가 있을 때만** 준다 — 박스가 없던 검수 대기 장만 보냈으면 이력 줄이 없어 되돌릴 묶음도 없다(None —
        화면은 batch 가 있을 때만 '변경 기록' 을 안내한다). 화면이 본 편집 버전(한 장 rev · 여러 장 revs)이 하나라도 다르면 409 이고
        아무것도 지우지 않는다 — 답의 stale 이 다른 장의 id."""
        ids = list(dict.fromkeys(payload.ids))
        if not ids:
            raise HTTPException(400, "이미지를 고르세요.")
        if payload.rev is not None and len(ids) != 1:
            raise HTTPException(400, "rev 는 한 장일 때만 보냅니다.")
        # 끝의 #xxxx — 같은 초에 같은 장수로 두 번 보내도(두 탭) 묶음 이름이 겹쳐 되돌리기가 둘을 함께 되돌리지 않게(다른 일괄
        # 수정과 같다 — 2026-12-09 Gemini 묶음 15 P3)
        batch = (f"{datetime.now():%m-%d %H:%M:%S} 미라벨로 {len(ids)}장"
                 + (f" (id {ids[0]})" if len(ids) == 1 else "") + f" — 라벨 지움 #{secrets.token_hex(2)}")
        try:
            got = store.unlabel_pending(ids, batch=batch,
                                        expect_revs=payload.revs if payload.rev is None else {ids[0]: payload.rev})
        except EditConflict as exc:
            what = "이 이미지를" if len(ids) == 1 else f"고른 이미지 가운데 {len(exc.stale)}장을"
            return JSONResponse(status_code=409, content={
                "detail": f"다른 탭이나 작업이 {what} 먼저 바꿔서 미라벨로 보내지 않았습니다 — 다시 읽어 확인할 것.",
                "conflict": True, "rev": exc.rev, "stale": sorted(exc.stale)})
        if len(ids) == 1 and got["skipped"].get(ids[0]) == "gone":
            raise HTTPException(404, "이미지를 찾을 수 없습니다.")
        return {"ok": True, **got, "skipped": {str(k): v for k, v in got["skipped"].items()},
                "batch": batch if got["boxes"] else None,
                "next_id": store.next_image_id(ids[0], status="pending") if len(ids) == 1 else None}

    # ── 가릴 영역 템플릿 (사용자 요청): 고정 카메라 화면처럼 같은 자리를 여러 장에 덮을 때 이름(카메라A_1 …)을
    # 붙여 둔 영역 묶음. 적용하면 이미지의 영역으로 복사된다(store 의 mask_templates 주석). 한 장 적용은 검수 화면이 영역을
    # 더해 평소처럼 저장(PUT boxes)하고, 여러 장은 이미지 보기에서 /api/bulk/mask-template — 일괄 수정 묶음(source bulk)이라
    # 상단 변경 기록에서 묶음째 되돌린다(store.revert_batch 가 영역도 되돌린다).

    @app.get("/api/mask-templates")
    def list_mask_templates() -> dict:
        return {"templates": store.list_mask_templates()}

    @app.post("/api/mask-templates")
    def save_mask_template(payload: MaskTemplateIn) -> dict:
        """영역을 이름으로 남긴다. 같은 이름이 있으면 409 — overwrite=true 로 다시 보내면 덮어쓴다."""
        check_mask_count(payload.masks)
        camera = None
        if payload.image_id is not None and (row := store.get_image(payload.image_id)) is not None:
            camera = row["camera"]
        try:
            tid, replaced = store.save_mask_template(
                payload.name, [m.value() for m in payload.masks],
                width=payload.width, height=payload.height, image_id=payload.image_id, camera=camera,
                overwrite=payload.overwrite)
        except TemplateExists as exc:
            raise HTTPException(409, str(exc)) from exc
        except ValueError as exc:
            raise HTTPException(400, str(exc)) from exc
        return {"ok": True, "id": tid, "replaced": replaced}

    @app.put("/api/mask-templates/{template_id}")
    def rename_mask_template(template_id: int, payload: TemplateNameIn) -> dict:
        try:
            found = store.rename_mask_template(template_id, payload.name)
        except ValueError as exc:       # 겹치는 이름(TemplateExists)도 — 이름 바꾸기로 다른 템플릿을 덮지는 않는다
            raise HTTPException(400, str(exc)) from exc
        if not found:
            raise HTTPException(404, "없는 템플릿입니다(다른 창에서 지웠을 수 있습니다).")
        return {"ok": True}

    @app.delete("/api/mask-templates/{template_id}")
    def delete_mask_template(template_id: int) -> dict:
        """템플릿만 지운다 — 이미 적용한 이미지의 영역은 그대로."""
        if not store.delete_mask_template(template_id):
            raise HTTPException(404, "없는 템플릿입니다(다른 창에서 지웠을 수 있습니다).")
        return {"ok": True}

    def _display_ratio(row) -> float | None:
        """이 이미지의 화면(EXIF 회전 적용) 가로/세로. 파일을 못 열면 None."""
        try:
            w, h = display_size(Path(row["path"]))
        except _UNREADABLE:
            return None
        return w / h if w and h else None

    @app.post("/api/bulk/mask-template")
    def bulk_mask_template(payload: BulkMaskTemplateIn) -> dict:
        """고른 이미지들에 템플릿 영역을 더하거나(add) 뺀다(remove). 바뀐 장수와 건너뛴 이유별 장수를 돌려준다.

        더하기는 화면 비율이 템플릿을 만든 그림과 1% 넘게
        다른 이미지를 건너뛴다(다른 카메라·크기의 그림을 엉뚱하게 덮지 않게). **비율은 파일을 열어 EXIF 회전을 적용한 화면
        크기로 본다** — DB 의 크기는 회전 전 원시 크기라, 원시 비율은 템플릿과 같은데 90도 돌려 보는 사진(16:9 로 찍은 폰
        세로 사진)을 가려내지 못한다. 2026-11-16 전에는 DB 비율이 맞으면 파일을 열지 않았다(1천 장에 2초를 아끼려고) — 그런
        사진에는 영역이 엉뚱한 자리에 들어갔다. 파일을 못 열면 DB 의 크기로 보고, 그것도 어긋나면 unreadable 로 센다.
        빼기는 템플릿과 좌표가 같은 영역만 빼므로 비율을 보지 않는다. 바뀐 이미지마다 이력(source bulk, 같은 batch)이 남는다.
        """
        if not payload.ids:
            raise HTTPException(400, "이미지를 고르세요.")
        tpl = store.get_mask_template(payload.template_id)
        if tpl is None:
            raise HTTPException(404, "없는 템플릿입니다(다른 창에서 지웠을 수 있습니다).")
        # 확인한 템플릿과 같은가 — 아래는 지금 읽은 tpl 의 영역을 넣으니, 이 견주기를 지나면 확인한 그 영역이 들어간다
        if payload.template_sha is not None and payload.template_sha != tpl["sha"]:
            return JSONResponse(status_code=409, content={
                "detail": f"템플릿 '{tpl['name']}' 이(가) 확인한 뒤 바뀌었습니다(다른 창에서 덮어썼을 수 있습니다) — 아무것도 바꾸지 "
                          "않았습니다. 다시 확인하고 적용하세요.", "template_changed": True})
        ids = list(dict.fromkeys(payload.ids))
        n_aspect = n_unreadable = 0
        if payload.mode == "add" and tpl["width"] and tpl["height"]:
            want = tpl["width"] / tpl["height"]
            near = lambda ratio: abs(ratio - want) <= 0.01 * want
            rows = store.image_sizes(ids)
            keep = []
            for i in ids:
                row = rows.get(i)                       # 없는 이미지는 store 가 missing 으로 센다
                if row is not None:
                    ratio = _display_ratio(row)         # 화면(EXIF 회전 적용) 비율 — 원시 비율만 봐서는 도는 그림을 모른다
                    if ratio is None:                   # 파일을 못 열었다 — DB 의 크기가 맞으면 그것을 믿는다(영역은 DB 에만 쓴다)
                        if not (row["width"] and row["height"] and near(row["width"] / row["height"])):
                            n_unreadable += 1
                            continue
                    elif not near(ratio):
                        n_aspect += 1
                        continue
                keep.append(i)
            ids = keep
        verb = "더하기" if payload.mode == "add" else "빼기"
        batch = (f"{datetime.now():%m-%d %H:%M:%S} 가릴 영역 템플릿 '{tpl['name']}' {verb}"
                 f" (고른 {len(payload.ids)}장) #{secrets.token_hex(2)}")
        res = store.apply_mask_template(ids, tpl["rects"], mode=payload.mode, batch=batch, score=score_of)
        return {**res, "aspect": n_aspect, "unreadable": n_unreadable,
                "batch": batch if res["changed"] else None}

    @app.get("/api/images/{image_id}")
    def get_image(image_id: int) -> dict:
        # 줄·박스·영역·태그·이력 수·다음 장을 한 읽기 트랜잭션으로(2026-12-20 4차 전체 리뷰 P3-01 — 따로 읽으면 새 박스에 옛 rev 가 붙었다)
        detail = store.image_detail(image_id, next_status="pending")
        if detail is None:
            raise HTTPException(404, "이미지를 찾을 수 없습니다.")
        row, boxes = detail["row"], detail["boxes"]
        return {
            "id": row["id"],
            "name": row["name"],
            "path": row["path"],
            "width": row["width"],
            "height": row["height"],
            "status": row["status"],
            "source": row["source"],
            "uncertainty": round(float(row["uncertainty"]), 4),
            "model_version": row["model_version"],
            # 이미지 URL 의 캐시 무효화 토큰으로 쓴다 (아래 /file 주석 참고).
            "updated_at": row["updated_at"],
            # 편집 버전 (store 스키마 3) — 화면이 박스를 저장할 때 돌려보내 다른 탭의 저장을 덮지 않게 한다
            "rev": int(row["rev"]),
            "boxes": [b.to_dict() for b in boxes],
            "next_id": detail["next_id"],
            "n_history": detail["n_history"],
            "grp": row["grp"],
            "split": row["split"],
            "camera": row["camera"],
            "captured_at": row["captured_at"],
            "camera_place": _camera_place(row["camera"]),
            "domain": row["domain"],
            # 작업 배치 — {id, kind, name, hold} 또는 없음. 화면은 hold 로 승인(Space)이 '검수 끝' 으로
            # 갈지 곧바로 '승인' 으로 갈지 정한다(app.js approveTarget)
            "work": _work_brief(row["work_batch"]),
            "tags": detail["tags"],
            # 가릴 영역(사각형 [x1, y1, x2, y2]·다각형 [[x, y], …]) — masks.py. test 이미지도 둔다(채점에서 뺄 자리, 11-24)
            "masks": [to_wire(m) for m in detail["masks"]],
            # 이 서버는 다각형을 안다 — 화면은 이것이 참일 때만 다각형을 그리게 한다. 서버를 다시 켜기 전에
            # 페이지만 새로 고친 화면(새 app.js + 옛 서버)이 다각형을 옛 서버로 보내 바깥 사각형으로 바뀌지 않게
            "mask_poly": True,
        }

    def _servable(path: Path) -> None:
        """프로젝트의 그림 폴더(`cfg.image_roots` — DB 폴더·설정 data 의 폴더) 밖이면 403 — 있는지도 알리지 않는다
        (GPT-6.2 Astra 리뷰: 받은 DB 의 `images.path` 가 아무 파일이나 가리키면 원본 보기가 그것을 내줬다)."""
        if not cfg.image_file_ok(path):        # 그림 폴더 안 · 그림 확장자 · DB 폴더의 메타 자리 아님
            raise HTTPException(403, "프로젝트 데이터 폴더(DB 폴더·설정 data 의 폴더) 밖이거나 그림 파일이 아니라 내주지 않습니다 — "
                                     "그 폴더를 설정의 data 에 적거나 이미지를 데이터 폴더로 옮길 것")

    @app.get("/api/images/{image_id}/file")
    def get_image_file(image_id: int):
        row = store.get_image(image_id)
        if row is None:
            raise HTTPException(404, "이미지를 찾을 수 없습니다.")
        path = Path(row["path"])
        _servable(path)
        if not path.is_file():                  # 폴더면 FileResponse 가 500 을 냈다
            raise HTTPException(410, f"원본 파일이 사라졌습니다: {path}")
        # 예전 스키마는 images.id 가 rowid 별칭이라, 마지막 행을 지우면 같은 id 가 다음
        # 이미지에 다시 붙었다(CLAUDE.md 함정 11, 지금은 AUTOINCREMENT). 그러면 이 URL 은
        # 그대로인데 내용만 바뀌어 브라우저가 예전 이미지를 보여준다. 겹겹이 막는 한 겹이다.
        # no-cache = "쓰기 전에 반드시 물어봐라". ETag 가 같으면 304 라 재전송은 없다.
        return FileResponse(path, headers={"Cache-Control": "no-cache"})

    thumb_dir = cfg.db.parent / "thumbs"
    thumb_sizes = (160, 256, 384)       # 받는 크기를 정해 둔다 — 아무 값이나 받으면 캐시가 끝없이 는다

    @app.get("/api/images/{image_id}/thumb")
    def get_image_thumb(image_id: int, s: int = 256):
        """이미지 보기 탭의 썸네일(JPEG, 긴 변 s). 원본(폰 사진 4000×3000, PNG 크롭도 수 MB)을 수백 장 그대로
        받으면 느려서 줄여 보낸다. `<DB 폴더>/thumbs/` 에 남겨 다시 쓴다 — 이름에 원본의 수정 시각·크기를 넣어
        원본이 바뀌면 새로 만든다. 지워도 다시 만들어지는 캐시다(백업에서 뺀다)."""
        if s not in thumb_sizes:
            raise HTTPException(400, f"썸네일 크기는 {thumb_sizes} 가운데 하나입니다.")
        row = store.get_image(image_id)
        if row is None:
            raise HTTPException(404, "이미지를 찾을 수 없습니다.")
        path = Path(row["path"])
        _servable(path)
        try:
            st = path.stat()
        except OSError:
            raise HTTPException(410, f"원본 파일이 사라졌습니다: {path}") from None
        if not path.is_file():
            raise HTTPException(410, f"원본 파일이 사라졌습니다: {path}")
        out = thumb_dir / f"{image_id}_{s}_{st.st_mtime_ns}_{st.st_size}.jpg"
        if not out.exists():
            thumb_dir.mkdir(parents=True, exist_ok=True)
            tmp = out.with_name(f"{out.stem}.{secrets.token_hex(4)}.tmp")
            try:
                with plain_image_open()(path) as im:                     # 갈아 끼운 Image.open 을 거치지 않는다(yolo_io)
                    im.draft("RGB", (s, s))                              # JPEG 은 1/2·1/4·1/8 로 풀어 빠르다
                    im = ImageOps.exif_transpose(im).convert("RGB")      # 화면처럼 회전(CLAUDE.md 'EXIF 회전')
                    im.thumbnail((s, s))
                    im.save(tmp, "JPEG", quality=82)
            except _UNREADABLE as exc:
                tmp.unlink(missing_ok=True)
                raise HTTPException(415, f"썸네일을 만들지 못했습니다: {type(exc).__name__}: {exc}") from exc
            try:
                os.replace(tmp, out)            # 반쯤 쓴 파일이 보이지 않게
            except PermissionError:
                # Windows: 다른 요청이 같은 썸네일을 보내는 중이면 바꿔 끼울 수 없다 — 그쪽이 만든 것을 쓴다
                tmp.unlink(missing_ok=True)
                if not out.exists():
                    raise
        return FileResponse(out, media_type="image/jpeg", headers={"Cache-Control": "no-cache"})

    # ------------------------------------------------------------------ 편집

    @app.put("/api/images/{image_id}/boxes")
    def put_boxes(image_id: int, payload: BoxesIn) -> dict:
        row = store.get_image(image_id)
        if row is None:
            raise HTTPException(404, "이미지를 찾을 수 없습니다.")
        n_classes = len(store.get_classes())
        boxes: list[Box] = []
        for k, b in enumerate(payload.boxes, 1):
            if b.cls >= n_classes:
                raise HTTPException(400, f"없는 클래스 인덱스입니다: {b.cls}")
            box = Box(b.cls, b.cx, b.cy, b.w, b.h, b.conf, b.origin).clamped()
            if not (box.w > 0 and box.h > 0):
                # 이미지와 전혀 안 겹치는 박스 — 전에는 조용히 빼고 200 이라 박스가 하나 준 채 저장됐다(2026-12-18 2차 리뷰 P1-04).
                # 화면은 박스를 이미지 안으로 잘라 보내므로 이 길은 도구·옛 화면이다. 1e-4 이하의 아주 작은 박스는 전처럼 뺀다
                raise HTTPException(422, f"{k}번째 박스가 이미지와 겹치지 않습니다(중심 {b.cx:.3f}, {b.cy:.3f}) — 아무것도 저장하지 "
                                         "않았습니다.")
            if box.is_valid():
                boxes.append(box)
        masks = clean_mask_input(row, payload.masks)
        # 화면이 고를 때 본 이름 — 박스가 쓰는 번호만 견준다(쓰지 않는 번호의 이름이 바뀐 것은 이 저장과 상관없다)
        names = None
        if payload.class_names is not None:
            used = {b.cls for b in boxes}
            names = {k: v for k, v in payload.class_names.items() if k in used}
        try:
            n_before, n_after, rev = save_boxes(image_id, boxes, source="ui", masks=masks, expect_rev=payload.rev,
                                                class_names=names, expect_size=payload.size)
        except LookupError:                     # 확인한 뒤 그새 지워졌다 — 전에는 FOREIGN KEY 500·거짓 200
            raise HTTPException(404, "이미지를 찾을 수 없습니다.") from None
        except UnknownClass as exc:             # 위의 확인 뒤 그새 그 클래스를 지웠다 — 아무것도 쓰지 않았다
            raise HTTPException(400, f"없는 클래스 인덱스입니다: {', '.join(map(str, exc.missing))}") from exc
        except ClassesChanged as exc:
            # 화면이 번호를 고를 때 본 이름과 지금 이름이 다르다 — 다른 탭이 맨 끝 클래스를 지우고 같은 번호로 새 클래스를 더했다.
            # 아무것도 쓰지 않았다. 화면은 그린 것을 둔 채 클래스 목록을 다시 받고 사람에게 묻는다(app.js saveBoxes·resolveConflict)
            now = store.get_classes()
            was = {i: names[i] for i in exc.indexes if names and i in names}
            return JSONResponse(status_code=409, content={
                "detail": "클래스 목록이 그사이 바뀌어 저장하지 않았습니다("
                          # 사람이 읽는 번호는 클래스 칸·화면 classChangeText 와 같은 1부터(classes_changed 의 키는 0부터 그대로)
                          + ", ".join(f"{i + 1}번 {was.get(i, '?')} → {now[i] if i < len(now) else '없음'}" for i in exc.indexes)
                          + ") — 그린 것은 화면에 남아 있습니다.",
                "classes_changed": {"indexes": exc.indexes, "was": {str(i): n for i, n in was.items()},
                                    "now": {str(i): now[i] for i in exc.indexes if i < len(now)}},
                "classes": now})
        except FileChanged as exc:
            # 그새 그림 파일이 바뀌었다(잘라 냄) — 아무것도 쓰지 않았다. 화면의 좌표는 옛 그림 기준이라 덮기는 없고 다시 읽기만 고른다
            # (app.js saveBoxes·resolveConflict, 2026-12-20 4차 전체 리뷰 P1-03)
            w0, h0 = payload.size or (0, 0)
            return JSONResponse(status_code=409, content={
                "detail": f"그림 파일이 그사이 바뀌어(크기 {w0}×{h0} → {exc.size[0]}×{exc.size[1]} — 잘라 내기 등) 저장하지 않았습니다 — "
                          "화면의 박스는 옛 그림의 좌표라 덮어쓸 수 없습니다. 다시 읽으세요.",
                "file_changed": True, "rev": exc.rev, "size": list(exc.size)})
        except EditConflict as exc:
            # 그 사이 다른 탭·작업이 이 이미지를 바꿨다 — 아무것도 쓰지 않았다. 화면은 그린 것을 그대로 두고 사람에게 묻는다
            # (app.js saveBoxes·resolveConflict, 2026-11-29 GPT-6.2 Astra 리뷰)
            return JSONResponse(status_code=409, content={
                "detail": "다른 탭이나 작업이 이 이미지를 먼저 바꿔서 저장하지 않았습니다 — 그린 것은 화면에 남아 있습니다.",
                "conflict": True, "rev": exc.rev})
        return {"ok": True, "n_boxes": n_after, "n_before": n_before,
                "n_history": store.history_count(image_id), "rev": rev, "uncertainty": saved_score(image_id)}

    # ------------------------------------------------------------- 변경 이력

    @app.get("/api/images/{image_id}/history")
    def get_history(image_id: int) -> dict:
        if store.get_image(image_id) is None:
            raise HTTPException(404, "이미지를 찾을 수 없습니다.")
        return {"entries": store.box_history(image_id)}

    @app.post("/api/images/{image_id}/history/{entry_id}/restore")
    def restore_history(image_id: int, entry_id: int, payload: RestoreIn | None = None) -> dict:
        """이력 한 줄의 전(또는 후) 상태로 박스를 되돌린다. 되돌린 것도 이력에 남는다."""
        entry = store.history_entry(entry_id)
        if entry is None or entry["image_id"] != image_id:
            raise HTTPException(404, "그 이력을 찾을 수 없습니다.")
        which = payload.which if payload else "before"
        # 그림을 잘라 바꾼 뒤(source='crop')에는 그 전 박스가 통째 화면 좌표라 되돌리면 어긋난다.
        # 자르기 한 줄 자신은 '후' 만 지금 좌표다.
        if any(c > entry_id or (c == entry_id and which == "before") for c in store.crop_entries(image_id)):
            raise HTTPException(409, "이 기록 뒤에 그림을 잘라 박스 좌표가 달라져서 되돌릴 수 없습니다.")
        n_classes = len(store.get_classes())
        boxes = [Box(**b) for b in entry[which]]
        if any(b.cls >= n_classes for b in boxes):
            raise HTTPException(400, "지금 없는 클래스 번호가 들어 있어 되돌릴 수 없습니다.")
        # 그 저장에서 가릴 영역도 바뀌었으면 영역도 그때로 (아니면 None — 지금 영역을 그대로 둔다)
        masks = entry[f"masks_{which}"]
        try:
            # 화면이 본 편집 버전과 견준다(전에는 견주지 않아 다른 탭이 고친 것을 409 없이 덮었다)
            # 미라벨에 박스를 되살리면 같은 쓰기로 검수 대기로(일괄 되돌리기 revert_batch 와 같은 규칙 — 2026-12-18 2차 리뷰 P2-01)
            n_before, n_after, rev = save_boxes(image_id, boxes, source="restore", masks=masks,
                                                expect_rev=payload.rev if payload else None, revive_unlabeled=True)
        except LookupError:
            raise HTTPException(404, "이미지를 찾을 수 없습니다.") from None
        except UnknownClass as exc:             # 위의 확인 뒤 그새 그 클래스를 지웠다
            raise HTTPException(400, "지금 없는 클래스 번호가 들어 있어 되돌릴 수 없습니다.") from exc
        except EditConflict as exc:
            return JSONResponse(status_code=409, content={
                "detail": "다른 탭이나 작업이 이 이미지를 먼저 바꿔서 되돌리지 않았습니다 — 다시 읽어 확인할 것.",
                "conflict": True, "rev": exc.rev})
        now = store.get_image(image_id)
        return {"ok": True, "n_boxes": n_after, "n_before": n_before, "rev": rev, "uncertainty": saved_score(image_id),
                "n_history": store.history_count(image_id), "status": now["status"] if now else None,
                "boxes": [b.to_dict() for b in store.get_boxes(image_id)],
                "masks": [to_wire(m) for m in store.get_masks(image_id)]}

    # ------------------------------------------------------- 같은 자리 일괄 수정

    def _same_place(image_id: int, p: SamePlaceIn) -> tuple[dict, list[dict]]:
        classes = store.get_classes()
        if p.to_cls >= len(classes) or any(c >= len(classes) for c in (p.from_cls or [])):
            raise HTTPException(400, "없는 클래스 번호입니다.")
        try:
            found = store.same_place(image_id, tuple(p.box), from_cls=p.from_cls, iou_min=p.iou)
        except LookupError as exc:
            raise HTTPException(404, str(exc)) from exc
        except ValueError as exc:
            raise HTTPException(400, str(exc)) from exc
        change = [m for m in found["matches"] if m["cls"] != p.to_cls]
        return found, change

    def _change_token(change: list[dict]) -> str:
        """바꿀 박스들(행 id·이미지·클래스·좌표)과 그 이미지의 상태·분할·편집 버전의 지문 — 미리 보기가 돌려주고 적용이 다시 찾은 것과
        견준다. 수만 견주면 미리 본 뒤 다른 탭에서 박스를 옮겨 한 장이 빠지고 다른 장이 들어와도 수가 같아 미리 보지 않은 장을
        바꿨다(2026-12-12 리뷰 03). 상태·분할이 빠져, 미리 볼 때 검수 대기·train 이던 장이 그새 승인·test 가 되어도 확인 없이 바꿨다
        (확인창은 미리 본 상태·분할로 test·승인 경고를 띄운다 — 2026-12-20 4차 전체 리뷰 P2-05)."""
        rows = sorted((int(m["id"]), int(m["image_id"]), int(m["cls"]), repr(m["cx"]), repr(m["cy"]), repr(m["w"]), repr(m["h"]),
                       str(m["status"]), str(m["split"] or ""), int(m["rev"]))
                      for m in change)
        return hashlib.sha256(repr(rows).encode("utf-8")).hexdigest()[:32]

    @app.post("/api/images/{image_id}/same-place")
    def same_place_preview(image_id: int, payload: SamePlaceIn) -> dict:
        """같은 묶음·같은 자리 박스를 찾아 **무엇이 바뀔지만** 알려준다 (DB 는 그대로)."""
        found, change = _same_place(image_id, payload)
        classes = store.get_classes()
        count = lambda key: dict(Counter(key(m) for m in change).most_common())
        return {
            "grp": found["grp"],
            "group_size": found["group_size"],
            "matched": len(found["matches"]),
            "to_change": len(change),
            "already": len(found["matches"]) - len(change),
            "by_class": count(lambda m: classes[m["cls"]] if m["cls"] < len(classes) else f"cls_{m['cls']}"),
            "by_split": count(lambda m: m["split"] or "미배정"),
            "by_status": count(lambda m: m["status"]),
            "ids": [m["image_id"] for m in change],
            "token": _change_token(change),
        }

    @app.post("/api/images/{image_id}/same-place/apply")
    def same_place_apply(image_id: int, payload: SamePlaceIn) -> dict:
        """미리 보기와 같은 조건으로 다시 찾아 클래스를 바꾼다. 그 사이 수가 달라졌으면 409."""
        found, change = _same_place(image_id, payload)
        if payload.expected is not None and len(change) != payload.expected:
            raise HTTPException(
                409, f"미리 본 뒤로 대상이 바뀌었습니다 ({payload.expected} -> {len(change)}장). "
                     "다시 확인하고 적용하세요.")
        if payload.token is not None and payload.token != _change_token(change):
            raise HTTPException(
                409, f"미리 본 뒤로 대상이 바뀌었습니다(수는 {len(change)}개로 같지만 박스나 그 이미지의 상태·분할이 다름) — 다시 확인하고 "
                     "적용하세요.")
        if not change:
            return {"changed": 0, "batch": None}
        classes = store.get_classes()
        # 그새 맨 끝 클래스를 지웠으면 이름이 없다 — 여기서 500 으로 멈추지 않는다. 받는 클래스(to_cls)가 지워졌으면 아래
        # set_class_bulk 가 400 으로 막고, 바꿀 클래스(from_cls)만 지워졌으면(박스가 0개라 지우기가 통과했다 — 바꿀 박스도 없다) 그대로
        # 가고 묶음 이름에 cls_N 이 남는다
        cname = lambda c: classes[c] if 0 <= c < len(classes) else f"cls_{c}"
        src = "·".join(cname(c) for c in payload.from_cls) if payload.from_cls else "모든 클래스"
        batch = (f"{datetime.now():%m-%d %H:%M:%S} {found['grp']} {src}→{cname(payload.to_cls)}"
                 f" ({len(change)}장) #{secrets.token_hex(2)}")
        by_image: dict[int, list[int]] = {}
        for m in change:
            by_image.setdefault(m["image_id"], []).append(m["id"])
        # 찾을 때 본 박스 값 — 적용하는 트랜잭션 안에서 그대로인지 다시 본다(박스 행 id 는 다시 쓰일 수 있다)
        expect = {m["id"]: (int(m["cls"]), m["cx"], m["cy"], m["w"], m["h"]) for m in change}
        images = {m["image_id"]: (m["status"], m["split"], int(m["rev"])) for m in change}
        try:
            n = store.set_class_bulk(by_image, payload.to_cls, batch=batch, score=score_of, expect=expect,
                                     to_name=payload.to_name, expect_images=images)
        except BulkChanged as exc:
            raise HTTPException(409, f"미리 본 뒤로 대상 박스가 바뀌었습니다 — 다시 확인하고 적용하세요. ({exc})") from exc
        except UnknownClass as exc:             # _same_place 의 확인 뒤 그새 그 클래스를 지웠다
            raise HTTPException(400, "없는 클래스 번호입니다.") from exc
        except ClassesChanged as exc:           # 화면이 고른 뒤 그새 지우고 같은 번호로 새 클래스를 더했다 — 아무것도 안 바꿨다
            raise HTTPException(409, f"클래스 목록이 그사이 바뀌어({payload.to_cls + 1}번이 '{payload.to_name}' 이 아닙니다) 바꾸지 "
                                     "않았습니다 — 창을 닫고 클래스를 다시 고르세요.") from exc
        return {"changed": n, "batch": batch}

    @app.post("/api/history/batch/revert")
    def revert_batch(payload: BatchIn) -> dict:
        """일괄 수정 한 묶음을 되돌린다. 그 뒤 또 고친 이미지는 건너뛴다."""
        try:
            reverted, skipped = store.revert_batch(payload.batch, score=score_of)
        except ValueError as exc:   # 되돌리면 목록에 없는 클래스가 생긴다 (클래스를 합쳐 뺀 묶음)
            raise HTTPException(409, str(exc)) from exc
        if not reverted and not skipped:
            raise HTTPException(404, "그 일괄 수정을 찾을 수 없습니다.")
        return {"reverted": reverted, "skipped": skipped}

    @app.get("/api/history")
    def recent_history(limit: int = Query(200, ge=1), shrunk: bool = False, source: str | None = None) -> dict:
        """최근 박스 변경. shrunk=1 이면 박스 수가 줄어든 저장만 (일괄 검수 뒤 점검용)."""
        return {
            "entries": store.recent_history(limit=min(limit, 2000), shrunk=shrunk, source=source),
            "batches": store.batches(),
        }

    @app.post("/api/images/{image_id}/segment")
    def post_segment(image_id: int, payload: SegmentIn) -> dict:
        """SAM 으로 박스 하나를 만들어 돌려준다. DB 에는 쓰지 않는다.

        저장은 기존 경로(PUT /boxes)를 그대로 쓴다. 사람이 확인하고 고친 뒤
        저장하는 흐름이어야 하고, 여기서 바로 쓰면 되돌리기와 어긋난다.
        """
        row = store.get_image(image_id)
        if row is None:
            raise HTTPException(404, "이미지를 찾을 수 없습니다.")
        if payload.point is None and payload.box is None:
            raise HTTPException(400, "point 또는 box 중 하나는 필요합니다.")
        n_classes = len(store.get_classes())
        if n_classes and payload.cls >= n_classes:
            raise HTTPException(400, f"없는 클래스 인덱스입니다: {payload.cls}")

        path = Path(row["path"])
        _servable(path)                         # 그림 폴더 밖·그림 아닌 파일은 열지 않는다
        if not path.exists():
            raise HTTPException(410, f"원본 파일이 사라졌습니다: {path}")

        # 정규화 좌표 -> 픽셀. SAM 은 픽셀 좌표를 받는다.
        # DB 크기가 아니라 **EXIF 회전을 적용한 크기**로 바꾼다. SAM(Ultralytics)은 회전된
        # 이미지를 읽는데, DB 에는 회전 전 크기가 있어서 회전 사진에서는 엉뚱한 곳을 찍었다.
        try:
            w, h = (float(v) for v in display_size(path))
        except _UNREADABLE as exc:      # 썸네일과 같다 — 손상 EXIF·너무 큰 이미지는 500 이 아니라 415
            raise HTTPException(415, f"이미지를 읽지 못했습니다: {type(exc).__name__}: {exc}") from exc
        point = (payload.point[0] * w, payload.point[1] * h) if payload.point else None
        box = None
        if payload.box:
            x1, y1, x2, y2 = payload.box
            box = (min(x1, x2) * w, min(y1, y2) * h, max(x1, x2) * w, max(y1, y2) * h)

        try:
            result, score = sam.segment(path, point=point, box=box, cls=payload.cls)
        except SegmenterUnavailable as exc:
            raise HTTPException(503, str(exc)) from exc
        except FileNotFoundError as exc:
            raise HTTPException(410, str(exc)) from exc
        if not result.is_valid():
            raise HTTPException(422, "SAM 이 만든 영역이 너무 작습니다.")
        return {"box": result.to_dict(), "score": round(score, 4)}

    @app.get("/api/images/{image_id}/predict")
    def get_predict(image_id: int) -> dict:
        """'예측 비교'(P): 운영 가중치로 이 이미지 한 장을 추론해 돌려준다. DB 에는 쓰지 않는다."""
        row = store.get_image(image_id)
        if row is None:
            raise HTTPException(404, "이미지를 찾을 수 없습니다.")
        path = Path(row["path"])
        _servable(path)                         # 그림 폴더 밖·그림 아닌 파일은 열지 않는다
        if not path.exists():
            raise HTTPException(410, f"원본 파일이 사라졌습니다: {path}")
        try:
            return live.predict(path, store.get_classes())
        except Exception as exc:  # noqa: BLE001 — 모델·장치 문제를 그대로 알린다
            raise HTTPException(503, f"예측을 돌리지 못했습니다: {type(exc).__name__}: {exc}") from exc

    @app.get("/api/sam")
    def get_sam_status() -> dict:
        return sam.status()

    @app.post("/api/sam/release")
    def post_sam_release() -> dict:
        """SAM 을 내려 VRAM 을 돌려준다. 학습을 시작하기 전에 쓴다."""
        sam.release()
        return {"ok": True, **sam.status()}

    @app.post("/api/images/{image_id}/status")
    def post_status(image_id: int, payload: StatusIn) -> dict:
        if store.get_image(image_id) is None:
            raise HTTPException(404, "이미지를 찾을 수 없습니다.")
        try:
            rev = store.set_status(image_id, payload.status, expect_rev=payload.rev, hold_check=True)
        except LookupError:                     # 확인한 뒤 그새 지워졌다
            raise HTTPException(404, "이미지를 찾을 수 없습니다.") from None
        except ValueError as exc:
            raise HTTPException(400, str(exc)) from exc
        except HoldChanged as exc:              # 화면이 본 뒤 다른 탭이 배치를 '모아서 한꺼번에' 로 바꿨다(2026-12-18 2차 리뷰 P2-02)
            return JSONResponse(status_code=409, content={
                "detail": "이 이미지의 작업 배치가 '모아서 한꺼번에' 라 곧바로 승인하지 않았습니다 — 다시 읽어 '검수 끝' 으로 누를 것.",
                "conflict": True, "hold": True, "rev": exc.rev})
        except EditConflict as exc:
            return JSONResponse(status_code=409, content={
                "detail": "다른 탭이나 작업이 이 이미지를 먼저 바꿔서 상태를 바꾸지 않았습니다 — 다시 읽어 확인할 것.",
                "conflict": True, "rev": exc.rev})
        return {"ok": True, "next_id": store.next_image_id(image_id, status="pending"), "rev": rev}

    # ---------------------------------------------------------------- 클래스

    def alias_key_block(names) -> None:
        """class_map 의 키(모델 클래스 이름)와 같은 이름의 프로젝트 클래스는 받지 않는다 — 그 별칭이 조용히 안 먹게 된다
        (classmap.py 머리말)."""
        try:
            keys = {norm_class(k): (k, v) for k, v in cfg.class_map.items()}
        except ValueError as exc:
            raise HTTPException(400, str(exc)) from exc
        for n in names:
            hit = keys.get(norm_class(n))
            if hit:
                raise HTTPException(400, f"'{n.strip()}' 는 config 의 class_map 에서 모델의 '{hit[0]}' 를 '{hit[1]}' 클래스로 "
                                         "받는 데 쓰는 이름입니다 — 다른 이름을 쓰세요")

    def write_classes_txt(names: list[str]) -> str | None:
        """classes.txt 에 전체 목록(`config.write_classes_txt` — 규칙·이유는 그 docstring). **못 쓰면 경고를 찍고 그 글을 돌려준다** —
        부르는 쪽은 DB 의 목록을 이미 바꿨으니 요청을 500 으로 끝내지 않고 응답의 `warning` 으로 알린다."""
        msg = write_classes_txt_file(cfg, names)
        if msg:
            print(f"[{label}] [경고] {msg}", flush=True)
        return msg

    def class_name_block(names: list[str], have: list[str] = ()) -> None:
        """프로젝트 클래스 이름으로 못 쓰는 이름(`classmap.name_problem` — '#' 시작·줄바꿈·길이)과 대소문자·빈칸만 다른 이름
        (모델 이름은 그렇게 견주어 잇는다 — `classmap.norm`)을 400 으로 (전에는 '#comment'·
        줄바꿈이 든 이름을 받아 classes.txt 를 되살릴 때 주석·두 줄로 읽혔다). have — 이미 있는 이름(같은 글자는 그 클래스)."""
        for n in names:
            why = name_problem(n)
            if why:
                raise HTTPException(400, why)
        seen = {norm_class(h): h for h in have}
        for n in names:
            other = seen.get(norm_class(n))
            if other is not None and other != n:
                raise HTTPException(400, f"클래스 이름 '{n}' 은 '{other}' 와 대소문자·빈칸만 다릅니다 — 같은 클래스로 읽힙니다")
            seen[norm_class(n)] = n

    @app.post("/api/classes")
    def add_class(payload: ClassIn) -> dict:
        name = payload.name.strip()
        # 검사·더하기·classes.txt 까지 한 잠금 — 시작 모델 바꾸기(class_map 을 바꾼다)와 겹치지 않게
        with class_lock:
            numbering = store.class_numbering_problem()     # 빈 자리 뒤에 더하면 목록의 자리와 번호가 더 어긋난다(V6[2])
            if numbering:
                raise HTTPException(409, numbering)
            class_name_block([name], store.get_classes())
            alias_key_block([name])
            try:
                idx = store.add_class(name, adopt=False if payload.adopt is None else payload.adopt)
            except ValueError as exc:
                raise HTTPException(400, str(exc)) from exc
            except ClassAdopts as exc:          # 새 번호를 이미 쓰는 박스가 있다 — 아무것도 안 더했다. 화면은 묻고 본 수를 adopt 로 다시 보낸다
                return adopt_reply({k: name for k in exc.held}, exc.held, confirmed=payload.adopt)
            except ClassNameClash as exc:       # 위의 확인 뒤 다른 프로세스(폴더 스캔·도구)가 대소문자만 다른 이름을 더했다 — 안 더했다
                raise HTTPException(409, exc.problem) from exc
            except ClassNumbering as exc:       # 위의 확인 뒤 다른 프로세스가 번호에 빈 자리를 냈다 — 안 더했다(store 가 트랜잭션 안에서 본다)
                raise HTTPException(409, str(exc)) from exc
            classes = store.get_classes()
            warn = write_classes_txt(classes)
        return {"index": idx, "classes": classes, **({"warning": warn} if warn else {})}

    def class_locked(classes: list[str], raw: dict | None = None) -> dict[int, str]:
        """화면에서 지울 수 없는 클래스 {번호: 까닭} — 설정 파일의 classes 에 적힌 것(다음 폴더 스캔이
        `discover_classes` 로 되살린다)과 class_map 이 모델 클래스를 받아 오는 것(지우면 그 별칭이 갈 곳을 잃는다). class_map 이
        틀린 모양이면 전부 잠근다(무엇을 가리키는지 모른다). raw 는 볼 설정 — 기본은 서버를 켤 때 읽은 `cfg.raw`, 지우기는 디스크의
        설정 파일을 다시 읽은 것도 본다(`disk_config`). classes 가 이름 목록이 아니면(손으로 고친 숫자·
        참·글자, 빈 `-` 줄 같은 이름 아닌 항목 — `ingest.listed_names`) 전부 잠근다 — 전에는 len() 의 TypeError 로 지우기·미리 보기가
        409 대신 500 이었다. 까닭은 켤 때·스캔의 경고와 같은 글이다
        (`ingest.classes_problem` — 전에는 글을 따로 지어 빈칸뿐인 항목을 '클래스 이름이 아니라(str)'
        라고 했고, 같은 이름이 두 번인 목록(이것도 이름 목록이 아니다 — seed-3·seed-4)에는 '1번째 항목이 …(NoneType)' 이라고 할 뻔했다)."""
        raw = cfg.raw if raw is None else raw
        listed = raw.get("classes")
        names = listed_names(listed)
        if names is None:
            why = classes_problem(cfg, raw)
            return {i: f"설정의 classes 가 어느 클래스를 가리키는지 몰라 지울 수 없습니다 — {why}" for i in range(len(classes))}
        n_cfg = len(names)
        out = {i: f"설정 파일({cfg.path.name})의 classes 에 적힌 클래스라 화면에서 지울 수 없습니다 — 다음 폴더 스캔이 되살립니다"
               for i in range(min(n_cfg, len(classes)))}
        try:
            aliases = check_class_map(raw.get("class_map"))         # = cfg.class_map (raw 가 cfg.raw 일 때)
        except ValueError as exc:
            return {**{i: f"설정의 class_map 이 틀린 모양이라 지울 수 없습니다: {exc}" for i in range(len(classes))}, **out}
        # 대상 이름은 모델 예측을 이을 때처럼(build_class_map — classmap.norm) 대소문자·앞뒤 빈칸을 가리지 않고 견준다 — 글자 그대로
        # 견주던 때는 class_map 이 'Cone' 으로 받아 오는 'cone' 클래스를 지울 수 있어 그 별칭이 갈 곳을 잃었다(2026-12-09 Gemini 묶음 15 P2-5)
        at = {}
        for i, c in enumerate(classes):
            at.setdefault(norm_class(c), i)
        for key, target in aliases.items():
            i = at.get(norm_class(target))
            if i is not None and i not in out:
                out[i] = f"설정의 class_map 이 모델의 '{key}' 를 이 클래스로 받아 와서 지울 수 없습니다"
        return out

    def disk_config() -> dict | None:
        """설정 파일을 지금 디스크에서 다시 읽은 것 — 파일이 없으면 None(파일 없이 만든 설정 — 켤 때 읽은 것만 본다), 빈 문서는 {}.
        못 읽으면 409 — 무엇이 적혀 있는지 모르면 지우지 않는다: UTF-8 이 아님(앞의 BOM 은 YAML 이 건너뛴다)·깨진 YAML·'이름: 값'
        꼴이 아닌 문서. `Config.load`(`safe_load(...) or {}`)는 [] · false · 0 같은 빈 값의 문서도 {} 로 읽지만 여기서는 409 다
        (전에는 'Config.load 와 같은 읽기' 라고 적었다). 클래스 지우기가 부른다: 같은 프로젝트를
        띄운 다른 서버의 시작 모델 바꾸기가 DB 에만 있던 클래스를 설정 파일에 적었는데, 이 서버는 켤 때 읽은 `cfg.raw` 만 봐서 그
        클래스를 지워 설정과 DB 가 갈렸다."""
        name = cfg.path.name
        try:
            text = cfg.path.read_text(encoding="utf-8")
        except FileNotFoundError:
            return None
        except (OSError, ValueError) as exc:            # ValueError — UTF-8 로 안 읽힌다
            raise HTTPException(409, f"설정 파일({name})을 읽지 못해 클래스를 지우지 않았습니다({exc}) — 설정 파일을 본 뒤 다시 "
                                     "하세요") from exc
        try:
            data = yaml.safe_load(text)
        except yaml.YAMLError as exc:
            raise HTTPException(409, f"설정 파일({name})이 YAML 로 읽히지 않아 클래스를 지우지 않았습니다({exc}) — 설정 파일을 "
                                     "고친 뒤 다시 하세요") from exc
        if data is None:
            return {}
        if not isinstance(data, dict):
            raise HTTPException(409, f"설정 파일({name})이 '이름: 값' 꼴이 아니라 클래스를 지우지 않았습니다 — 설정 파일을 고친 뒤 "
                                     "다시 하세요")
        return data

    def list_change_words(n_names: int, n_now: int) -> tuple[str, str]:
        """목록 바꾸기(`PUT /api/classes`)를 막는 글의 머리와 고친 뒤에 할 수 있는 일 — **줄이는 요청(n_names < 지금 길이 n_now)만**
        '줄일' 이라 하고, 같은 길이·늘리기·이름만 바꾸기는 '이 목록(N개)으로 바꿀' 이라 한다(전에는
        어느 거절이든 'N개로 줄일 수 없습니다 … 줄일 수 있습니다' 라 늘리는 요청에도 줄인다고 하고 줄이라고 안내했다)."""
        if n_names < n_now:
            return f"{n_names}개로 줄일 수 없습니다", "줄일 수 있습니다"
        return f"이 목록({n_names}개)으로 바꿀 수 없습니다", "바꿀 수 있습니다"

    def shrink_why(n_names: int, n_now: int) -> str | None:
        """목록을 n_names 개로 바꾸면 목록 밖이 될 박스(그 번호 이상 — `set_classes(refuse_used=True)` 와 같은 셈)를 고칠 곳으로 말하는
        글, 없으면 None — `PUT /api/classes` 가 쓴다. 그 박스가 든 이미지의 id 를 말한다(목록 밖 번호면 클래스 칸에 없다). n_now 는 같은 잠금
        안에서 읽은 지금 목록의 길이 — 줄이는 요청인지로 글을 고른다(`list_change_words`)."""
        held = store.boxes_from_class(n_names)
        if not held:
            return None
        head, then = list_change_words(n_names, n_now)
        ids, n_img = store.images_with_boxes_from(n_names)
        more = f" 외 {n_img - len(ids)}장" if n_img > len(ids) else ""
        return (f"{head} — 클래스 {min(held)} 번 이상을 쓰는 박스가 {sum(held.values())}개 있습니다(휴지통·가려진 박스 포함) — 그 박스가 든 "
                f"이미지 {n_img}장의 id: {', '.join(map(str, ids))}{more}. 다른 클래스로 바꾸거나 지운 뒤에 {then}")

    def adopt_reply(new: dict[int, str], held: dict[int, int], act: str = "더하",
                    confirmed: dict[int, int] | None = None) -> JSONResponse:
        """클래스(new — {새 번호: 이름})를 더하면 그 번호를 이미 쓰는 박스(held — `store.ClassAdopts`. 목록 밖 번호라 클래스 칸·필터에
        안 나온다 — 앱 밖에서 쓴 줄이거나 이름을 잃은 클래스의 박스)가 말없이 새 클래스 박스가 된다 — 409 와 그 글·`adopt`(화면이 묻는 데
        쓰는 값)로 답한다(전에는 맨 끝 지우기는 같은 박스 때문에 막으면서 더하기·목록 늘리기는
        200 으로 그 박스를 새 클래스에 넘겼다: 승인 장이면 아무도 그 클래스로 그리지 않은 박스가 학습에 들어간다). 요청의 adopt 에 이
        409 의 번호별 수({"<번호>": n})를 실어 다시 보내면, 쓰기 트랜잭션이 센 수가 그것과 꼭 같을 때만 그대로 한다(그 번호를 쓰는 박스가
        이제 없어도 그대로 — 넘길 박스가 없으니 묻지 않는다. 그래서 held 는 늘 비어 있지 않다) — confirmed 는 요청이
        실어 온 수이고, 있으면(센 수와 달랐다) 확인한 뒤 박스가 바뀌었다고 앞에 말한다(전에는 adopt:
        true 하나라 확인한 뒤 그새 생긴 박스까지 넘겼다). 그 박스가 든 이미지는 지우기의 '목록에 없는 번호' 와 같이 id 로 말하고(앞
        20장 — 'id 로 열기', `store.adopt_info`). act 는 요청의
        말(더하기 '더하' · 목록 바꾸기·시작 모델 바꾸기 '바꾸')."""
        lo, hi = min(held), max(held) + 1
        info = store.adopt_info(lo, hi)
        ids, n_img = info["ids"], info["images"]
        total = sum(held.values())
        each = " · ".join(f"번호 {k} → '{new[k]}' {n}개" for k, n in sorted(held.items()))
        what = f"'{new[lo]}' 박스" if len(held) == 1 else "새 클래스 박스"
        msg = ""
        if confirmed is not None:
            saw = " · ".join(f"번호 {k} {n}개" for k, n in sorted(confirmed.items())) or "없음"
            msg = f"확인한 뒤 그새 박스가 바뀌어 {act}지 않았습니다(확인한 수: {saw}) — "
        msg += (f"새 클래스의 번호를 이미 쓰는 박스가 {total}개 있습니다({each} — 휴지통·가려진 박스 포함, 목록에 없는 번호라 클래스 칸·"
                f"필터에는 나오지 않습니다) — {act}면 그 박스가 {what}가 됩니다")
        if n_img:
            more = f" 외 {n_img - len(ids)}장" if n_img > len(ids) else ""
            msg += (f". 그 박스가 든 이미지 {n_img}장의 id: {', '.join(map(str, ids))}{more} — 왼쪽 목록 위 'id 로 열기' 칸에 넣고 Enter 를 "
                    "누르면 열립니다(휴지통에 든 것도)")
        want = "{" + ", ".join(f'"{k}": {n}' for k, n in sorted(held.items())) + "}"
        msg += (f". 그대로 둘 것이면 확인한 뒤 다시 {act}고(요청의 adopt 에 이 번호별 수 {want} 를 그대로 — 그 뒤 박스가 또 바뀌면 다시 "
                "묻습니다), 아니면 그 박스의 클래스를 먼저 고치세요")
        return JSONResponse(status_code=409, content={
            "detail": msg,
            "adopt": {"total": total, "images": n_img, "ids": ids,
                      "boxes": [{"index": k, "name": new[k], "n": n} for k, n in sorted(held.items())]}})

    @app.post("/api/classes/remove")
    def remove_class(payload: ClassRemoveIn) -> dict:
        """잘못 더한 빈 클래스를 지운다 (2026-12-03 사용자 요청). **맨 끝 클래스만**(가운데를 빼면 뒤 번호가 밀려 박스·변경
        이력·학습한 가중치가 다른 클래스를 가리킨다 — `store.remove_last_class`), 박스가 하나도 없을 때만(휴지통·가려진 박스
        포함), 설정 파일·class_map 에 없는 것만(`class_locked`), 작업이 돌지 않을 때만(자동 라벨링은 시작할 때 읽은 목록으로
        박스를 만든다 — 도는 중에 지우면 그 번호를 낸 장의 예측은 쓰이지 않고 빠진다, `store.apply_prediction`). dry_run 이면 지우지 않고 변경 이력에 그 번호의 박스가 든 줄 수(`history`)를 돌려준다 — 화면이 묻기 전에 알린다."""
        i, name = payload.index, payload.name
        warn = None
        try:
            with jobs.idle(), class_lock:
                # 번호(idx)에 빈 자리가 있으면 아래의 자리 검사와 store 의 번호 검사가 갈린다 — 미리 보기는 통과하고 진짜 지우기만
                # '목록이 바뀌었습니다' 였다(새로 고쳐도 같았다)
                numbering = store.class_numbering_problem()
                if numbering:
                    raise HTTPException(409, numbering)
                classes = store.get_classes()
                if not 0 <= i < len(classes):
                    raise HTTPException(404, f"클래스 {i + 1}번이 없습니다 — 화면을 새로 고치세요")
                if classes[i] != name:
                    raise HTTPException(409, f"{i + 1}번 클래스가 '{name}' 이 아니라 '{classes[i]}' 입니다 — 다른 탭에서 목록이 "
                                             "바뀌었습니다. 화면을 새로 고치세요")
                why = class_locked(classes).get(i)
                if not why:
                    # 디스크의 설정 파일도 본다 — 같은 프로젝트를 띄운 다른 서버(또는 사람)가 그새 이 클래스를 적었을 수 있다(V1[2])
                    disk = disk_config()
                    if disk is not None and disk != cfg.raw:
                        why = class_locked(classes, disk).get(i)
                        if why:
                            why += (" (이 서버를 켠 뒤 설정 파일이 바뀌었습니다 — 다른 서버·프로그램이 고쳤습니다. 서버를 다시 켜면 화면도 "
                                    "그 설정을 따릅니다)")
                if why:
                    raise HTTPException(409, why)
                if i != len(classes) - 1:
                    raise HTTPException(409, f"맨 끝 클래스('{classes[-1]}')만 지울 수 있습니다 — 가운데 클래스를 빼면 뒤 클래스의 "
                                             "번호가 밀려 박스·변경 이력·학습한 가중치가 다른 클래스를 가리킵니다")
                # store.remove_last_class 와 같은 셈 — boxes 표 그대로(휴지통 포함), 그 번호 이상(뒤 번호는 목록 밖). 전에는 이미지를 잇는
                # class_box_counts 로 세고 뒤 번호를 빼, 미리 보기는 200 인데 묻고 난 뒤의 지우기가 '그새 생겼습니다' 409 였다. 목록 밖
                # 번호는 이미지 목록의 필터가 받지 않으니(400) 그 박스가 든 이미지의 id 를 말한다 — 'id 로 열기' 는 상태를 가리지 않는다
                held = store.boxes_from_class(i)
                used = held.get(i, 0)
                beyond = sum(n for k, n in held.items() if k > i)
                why = []
                if used:
                    why.append(f"'{name}' 박스가 {used}개 있습니다(휴지통·가려진 박스 포함) — 다른 클래스로 바꾸거나 지운 뒤에 "
                               "지울 수 있습니다")
                if beyond:
                    ids, n_img = store.images_with_boxes_from(i + 1)
                    more = (f" 외 {n_img - len(ids)}장(고친 뒤 다시 누르면 남은 것을 알려 줍니다)" if n_img > len(ids)
                            else "")
                    why.append(f"목록에 없는 번호의 박스가 {beyond}개 있습니다(휴지통·가려진 박스 포함) — 그 박스가 든 이미지 "
                               f"{n_img}장의 id: {', '.join(map(str, ids))}{more}. 왼쪽 목록 위 'id 로 열기' 칸에 이 id 를 "
                               "넣고 Enter 를 누르면 열립니다(휴지통에 든 것도). 그 박스의 클래스를 먼저 고쳐야 지울 수 있습니다")
                if why:
                    raise HTTPException(409, " · ".join(why))
                if payload.dry_run:
                    # 진짜 지우기와 같은 트랜잭션의 확인을 거친다 — 미리 보기는 통과하는데 묻고 난 뒤의 지우기만 막히는 일이 위의 검사를
                    # 바꿔도 다시 생기지 않게
                    store.remove_last_class(i, name, dry_run=True)
                    return {"index": i, "name": name, "history": store.class_history_refs(i)}
                store.remove_last_class(i, name)
                classes = store.get_classes()
                warn = write_classes_txt(classes)       # 못 써도 지우기는 됐다 — 500 대신 경고로
        except JobBusy as exc:
            what = _JOB_NAMES.get(str(exc), str(exc))       # jobs.idle — 도는 작업의 종류
            raise HTTPException(409, f"{what} 작업이 도는 중이라 클래스를 지우지 않습니다 — 끝난 뒤에 하세요") from exc
        except ClassNumbering as exc:
            raise HTTPException(409, exc.problem) from exc
        except ClassChanged as exc:
            raise HTTPException(409, "클래스 목록이 바뀌었습니다 — 화면을 새로 고치세요") from exc
        except ClassInUse as exc:
            raise HTTPException(409, f"그새 이 번호(또는 그 뒤 번호)의 박스가 {exc.n}개 생겼습니다 — 지우지 않았습니다") from exc
        print(f"[{label}] 클래스를 지웠습니다: {i + 1}번 '{name}' — 남은 {len(classes)}개")
        return {"classes": classes, **({"warning": warn} if warn else {})}

    @app.put("/api/classes")
    def set_classes(payload: ClassesIn) -> dict:
        names = [n.strip() for n in payload.names if n.strip()]
        try:
            # 작업이 돌지 않을 때만 (2026-12-04 리뷰 — 클래스 지우기와 같다): 자동 라벨링은 시작할 때 읽은 목록으로 박스를 만들고,
            # 쓰기(store.apply_prediction)는 그 번호가 지금 목록에 없으면 그 장을 쓰지 않고 '바뀐 장' 으로 넘긴다 — 도는 동안
            # 줄이면 그 장들의 예측이 조용히 빠진다. 같은 큐의 스캔은 시드 박스를 ingest_batch 로 넣어 번호를 보지 않는다.
            # 검사·바꾸기·classes.txt 까지 한 잠금(add_class 와 같다)
            with jobs.idle(), class_lock:
                if len({norm_class(n) for n in names}) != len(names):
                    raise HTTPException(400, "클래스 이름이 중복됩니다(대소문자·빈칸만 다른 것도 같은 이름입니다).")
                class_name_block(names)
                alias_key_block(names)
                # 번호(idx)에 빈 자리가 있으면 먼저 그것을 말한다 — store.set_classes 가 어차피 막는데(아래 409), 빈 자리 뒤 클래스에
                # 박스가 있으면 아래의 '줄일 수 없습니다'(400)가 먼저 나와 목록을 줄이지 않았는데 줄인다고 했다
                numbering = store.class_numbering_problem()
                if numbering:
                    raise HTTPException(409, numbering)
                n_now = len(store.get_classes())    # 줄이는 요청인지 — 막는 글을 고른다(store-3, list_change_words)
                why = shrink_why(len(names), n_now)     # 쓰기 트랜잭션과 같은 셈
                if why:
                    raise HTTPException(400, why)
                try:
                    # 위의 확인 뒤 그새 저장된 박스가 새 목록 밖 번호를 쓰면 쓰기 트랜잭션 안에서 다시 막는다.
                    # 늘려서 새로 생기는 번호를 이미 쓰는 박스도 같은 트랜잭션이 막는다(adopt — store-6)
                    store.set_classes(names, drop_extra=True, refuse_used=True,
                                      adopt=False if payload.adopt is None else payload.adopt)
                except ClassInUse as exc:
                    head, _then = list_change_words(len(names), n_now)
                    raise HTTPException(400, shrink_why(len(names), n_now) or f"클래스 {exc.index} 번 이상을 쓰는 박스가 "
                                             f"{exc.n}개 있어 {head}.") from exc
                except ClassAdopts as exc:          # 아무것도 안 바꿨다 — 409 의 번호별 수를 adopt 로 다시 보내면 그대로 바꾼다(ce-2)
                    return adopt_reply({k: names[k] for k in exc.held}, exc.held, "바꾸", confirmed=payload.adopt)
                except ClassNumbering as exc:
                    # 번호에 빈 자리가 있으면 통째로 다시 매기지 않는다 — 박스는 옛 번호 그대로라 다른 클래스가 된다(store.set_classes 가 막는다. 전에는 500)
                    raise HTTPException(409, exc.problem) from exc
                warn = write_classes_txt(names)
                classes = store.get_classes()
        except JobBusy as exc:
            what = _JOB_NAMES.get(str(exc), str(exc))       # jobs.idle — 도는 작업의 종류
            raise HTTPException(409, f"{what} 작업이 도는 중이라 클래스 목록을 바꾸지 않습니다 — 끝난 뒤에 하세요") from exc
        return {"classes": classes, **({"warning": warn} if warn else {})}

    # ------------------------------------------------------------ 시작 모델
    # '모델 → 시작 모델 바꾸기…' (projects.change_model·classmap.plan_model_change, 화면 web/project.js 의 mc*).
    # 프로젝트 앱에 둔다 — `--config` 로 하나만 띄운 서버에서도 된다(새 프로젝트 만들기는 루트 앱).

    @app.get("/api/model")
    def get_model() -> dict:
        from . import projects as _projects

        why = _projects.editable_problem(cfg)
        try:
            aliases, bad = cfg.class_map, None
        except ValueError as exc:
            aliases, bad = {}, str(exc)
        try:
            classes = _projects.current_classes(cfg, store)       # 미리 보기(plan_change)와 같은 목록
        except ValueError as exc:
            classes, bad = store.get_classes(), (bad or str(exc))
        return {
            # 상대경로는 사용자 데이터 기준으로 본다(resolve) — Path 그대로면 서버를 켠 폴더 기준이 된다
            "base": str(cfg.get("model.base") or ""), "base_exists": resolve(cfg.base_weights).is_file(),
            # 그 파일을 읽기의 답 path·가중치 목록과 같은 글로(없으면 '') — 시작 모델 창이 이 답을 받자마자(첫 읽기 전에)
            # 지금 시작 모델을 알아본다(projects.start_model_path)
            "base_path": _projects.start_model_path(cfg),
            "weights": _rel(cfg.weights), "trained": cfg.weights.exists(), "active": _rel(resolve(cfg.active_weights())),
            "classes": classes, "class_map": aliases, "class_map_error": bad,
            "alias_problems": alias_conflicts(aliases, classes),
            "editable": why is None, "why": why, "config": _rel(cfg.path),
            "history": cfg.get("project.model_history") or [],
        }

    @app.get("/api/model/weights")
    def model_weights() -> dict:
        from . import projects as _projects

        here = _projects.Project("", label, cfg.path, cfg)
        return {"weights": _projects.weight_candidates([here])}

    @app.post("/api/model/plan")
    def model_plan(payload: ModelChangeIn) -> dict:
        """바꾸면 어떻게 되는지 — 쓰지 않는다. 고르는 동안 화면이 거듭 부른다(체크포인트는 파일마다 한 번만 읽는다)."""
        from . import projects as _projects

        picks = None if payload.picks is None else [p.model_dump() for p in payload.picks]
        try:
            return _projects.plan_change(cfg, store, weights=payload.weights, picks=picks,
                                         drop_aliases=payload.drop_aliases)
        except _projects.WeightsChanged as exc:      # 읽는 사이 파일이 바뀌었다(info_and_sha) — 화면이 다시 읽는다
            return weights_changed_reply(exc)
        except FileNotFoundError as exc:
            raise HTTPException(404, str(exc)) from exc
        except ValueError as exc:
            raise HTTPException(400, str(exc)) from exc

    @app.put("/api/model")
    def model_change(payload: ModelChangeIn) -> dict:
        from . import projects as _projects

        if payload.picks is None:
            raise HTTPException(400, "고른 클래스(picks)가 없습니다 — 미리 보기는 POST /api/model/plan")
        try:
            # 작업이 돌지 않을 때만, 바꾸는 동안은 새 작업도 클래스 추가도 못 끼게(전에는 busy 를 잠금 없이 보고,
            # 클래스 추가와도 겹쳐 그 사이 더한 클래스를 계획한 목록이 덮었다)
            with jobs.idle(), class_lock:
                summary = _projects.change_model(cfg, store, weights=payload.weights,
                                                 picks=[p.model_dump() for p in payload.picks],
                                                 drop_aliases=payload.drop_aliases, adopt=payload.adopt,
                                                 expect_sha256=payload.sha256)
        except _projects.ModelAdopts as exc:
            # 붙일 새 번호를 이미 쓰는 박스가 있는데 확인한 수(adopt)가 없거나 지금 센 것과 다르다 — 아무것도 바꾸지 않았다(설정 파일을
            # 되돌리고 이번에 복사한 가중치도 지운 뒤). 클래스 더하기와 같은 409
            return adopt_reply(exc.names, exc.held, "바꾸", confirmed=exc.confirmed)
        except JobBusy as exc:
            what = _JOB_NAMES.get(str(exc), str(exc))       # jobs.idle — 도는 작업의 종류
            raise HTTPException(409, f"{what} 작업이 도는 중이라 시작 모델을 바꾸지 않습니다 — 끝난 뒤에 하세요") from exc
        except _projects.WeightsChanged as exc:
            return weights_changed_reply(exc)
        except (_projects.NotEditable, _projects.ConfigChanged) as exc:
            raise HTTPException(409, str(exc)) from exc
        except _projects.ConfigWriteFailed as exc:
            # 설정 파일을 못 썼다 — 아무것도 바꾸지 않았다고 알린다(2026-12-04 다시 리뷰: 전에는 맨 500 인데 DB 에는 클래스가 붙었다)
            raise HTTPException(500, str(exc)) from exc
        except FileNotFoundError as exc:
            raise HTTPException(404, str(exc)) from exc
        except ValueError as exc:
            raise HTTPException(400, str(exc)) from exc
        added = f", 새 클래스 {', '.join(summary['added'])}" if summary["added"] else ""
        print(f"[{label}] 시작 모델을 바꿨습니다: {summary['base']}{added} — class_map {len(summary['class_map'])}개")
        if summary.get("warning"):          # classes.txt 를 못 썼다 — 바꾸기는 됐다(config.write_classes_txt)
            print(f"[{label}] [경고] {summary['warning']}", flush=True)
        return summary

    # ------------------------------------------------------------------ 작업

    @app.post("/api/jobs/scan")
    def job_scan() -> dict:
        def work(job) -> dict:
            with ingest_lock:
                # 이 스캔이 새로 등록한 미라벨 이미지는 작업 배치 하나가 된다 (workbatch.py)
                report = ingest_as_batch(cfg, store, "scan")
            # 목록 쓰기만 class_lock 안에서 (2026-12-09, Gemini 리뷰 묶음 15) — 클래스 더하기는 작업 큐 밖이라(jobs.idle 이 없다)
            # 전에는 이 쓰기와 겹쳐, DB 목록이 비었을 때 방금 더한 이름을 임시 이름(class_0)으로 덮고 classes.txt 도 서로 덮었다.
            # 스캔 본체는 그대로 잠금 밖이다(몇 분 동안 더하기를 세우지 않게 — 아래 '영상 캡처' 머리 주석)
            with class_lock:
                discover_classes(cfg, store)
            print(report.summary())
            return {"counts": store.counts(), "classes": store.get_classes(), "work": report.work}

        return _start(jobs, "scan", work)

    @app.post("/api/jobs/predict")
    def job_predict(payload: PredictIn) -> dict:
        wb = payload.work_batch
        if wb is not None:
            _work_or_404(wb)         # 없는 배치는 작업을 만들기 전에 알린다

        def work(job) -> dict:
            free_gpu()
            labeler = AutoLabeler(cfg, store)
            # 미라벨만(include_pending 이면 검수 대기도), 배치를 주면 그 배치에서만 — '검수 끝'·승인은 건드리지 않는다.
            # 대상은 run 이 '시작 때 본 값' 을 뜨는 같은 읽기에서 고른다(GPT-6.2 Astra 리뷰 — 전에는 여기서 id 를
            # 먼저 고르고 run 이 행을 다시 읽어, 그 사이 승인한 이미지의 승인 상태를 기준으로 삼아 예측으로 덮었다)
            statuses = ("unlabeled", "pending") if payload.include_pending else ("unlabeled",)

            def progress(n: int, total: int, name: str) -> None:
                job.progress = f"{n}/{total}  {name}"

            report = labeler.run(statuses=statuses, work_batch=wb, progress=progress, tiles=payload.tiles)
            print(report.summary())
            return {"processed": report.processed, "boxes": report.boxes, "work_batch": wb,
                    "skipped_changed": report.skipped_changed, "tiled": report.tiled if payload.tiles else None}

        # 무엇을 돌리는지를 작업 칸 제목에 남긴다 (GPT-6.2 Astra 제안 1번 — 위쪽 메뉴는 프로젝트 전체, 작업 배치 카드는
        # 그 배치만인데 둘 다 '자동 라벨링' 이었다)
        what = "미라벨·검수 대기" if payload.include_pending else "미라벨"
        scope = (f"작업 {wb}의 {what}" if wb is not None else f"전체 {what}") + (" · 타일" if payload.tiles else "")
        if wb is None:
            return _start(jobs, "predict", work, scope)     # 위쪽 메뉴·영상 캡처 도구의 '미라벨 전부' — 돌면 그대로 409
        # 배치 하나는 대기열로 (2026-12-07 사용자 요청 — jobs.py 머리말): 작업이 돌면 거절하지 않고 서서 앞 작업이 끝나면 시작한다.
        # 같은 배치가 이미 돌거나 서 있으면 다시 넣지 않는다(타일·검수 대기 포함 여부가 달라도 — 한 배치에 하나)
        how, it = jobs.submit("predict", work, scope, key=f"predict:{wb}", work_batch=wb)
        queue = jobs.queue()
        if how in ("started", "running"):
            out = it.to_dict()
            if how == "running":
                out["already"] = "running"
            return {**out, "queue": queue}
        mine = next((q for q in queue if q["id"] == it.id), None)
        if mine is None:
            # 세운 뒤 대기열을 다시 읽는 사이 앞 작업이 끝나 이 항목이 시작했다 — 시작한 작업으로 답한다(화면이 작업 칸을 연다).
            # 지금 작업이 아니어도(벌써 끝나 다음 항목이 이어 시작했다) 그 항목에서 시작한 작업을 찾는다 — 전에는 지금 작업만 보아
            # `queued: null`·id 없는 답이 나가 화면이 watchJob(undefined) 를 불렀다(2026-12-09 Gemini 묶음 15 P3)
            started = jobs.started_from(it.id)
            if started is not None:
                return {**started.to_dict(), "queue": queue}
        return {"queued": mine, "already": "waiting" if how == "waiting" else None, "queue": queue}

    @app.post("/api/jobs/train")
    def job_train(payload: TrainIn) -> dict:
        def work(job) -> dict:
            # SAM·예측 비교 모델이 올라와 있으면 내린다. 8GB 카드에서는 0.55GB 도 아깝고,
            # VRAM 이 모자라면 에러 없이 몇 배 느려지기만 한다(CLAUDE.md 함정 9).
            free_gpu()
            # 중단 버튼과 정지 파일(runs/STOP) 둘 다 받는다. 작업 스레드라 신호
            # 핸들러는 못 걸지만 파일 확인은 어느 스레드에서든 된다. 정지 파일은 세트 잠금을 쥔 뒤에 지운다(on_locked — 잠금을 못
            # 쥐는 둘째 학습이 도는 학습의 STOP 을 먼저 지웠다, 5차 전체 리뷰 P2-07)
            stop = StopSignal(clear_now=False)
            try:
                return run_train(
                    cfg, store, epochs=payload.epochs,
                    should_stop=lambda: job.cancel_requested or stop(),
                    on_eta=lambda est: setattr(job, "eta", est),     # 작업 칸의 남은 시간 (eta.py)
                    on_locked=stop.start,
                )
            finally:
                stop.finish()

        return _start(jobs, "train", work)

    @app.post("/api/jobs/resume")
    def job_resume(payload: ResumeIn | None = None) -> dict:
        """중단된 학습을 이어서 진행한다."""
        batch = payload.batch if payload else None

        def work(job) -> dict:
            free_gpu()         # job_train 과 같은 이유
            stop = StopSignal(clear_now=False)               # job_train 과 같다
            try:
                return run_resume(
                    cfg, store, batch=batch,
                    should_stop=lambda: job.cancel_requested or stop(),
                    on_eta=lambda est: setattr(job, "eta", est),
                    on_locked=stop.start,
                )
            finally:
                stop.finish()

        return _start(jobs, "resume", work)

    # -------------------------------------------------------------- WSL 학습

    # WSL 학습은 Windows 의 선택 기능이다 (포터블 2단계) — 모듈은 WSL 요청이 올 때만 불러 온다(`_wsl`).
    # `supported` 가 거짓이면(Windows 가 아니거나 WSL 스크립트가 없다) 화면은 버튼을 감추고, 작업은 GPU 를 잡기 전에 400.

    def _wsl():
        from . import wsl_train
        return wsl_train

    def _wsl_supported():
        ok, why = _wsl().supported()
        if not ok:
            raise HTTPException(400, why)
        return _wsl()

    @app.get("/api/wsl")
    def get_wsl() -> dict:
        """WSL 학습을 쓸 수 있는지, 이어 학습할 지점이 있는지. `supported` 가 거짓이면 이 PC 에는 없는 기능이다(화면은 버튼을 감춘다)."""
        wsl_train = _wsl()
        supported, _ = wsl_train.supported()
        ok, why = wsl_train.check(cfg)
        point = wsl_train.find_resume(cfg) if ok else None
        return {
            "supported": supported,
            "available": ok,
            "reason": why,
            "resume": None if point is None else {
                "epoch": point.done,
                "total": point.total_epochs,
                "kind": point.kind,
                "lost": point.lost,
                "run": point.run_dir.name,
            },
        }

    @app.post("/api/jobs/train_wsl")
    def job_train_wsl() -> dict:
        wsl_train = _wsl_supported()

        def work(job) -> dict:
            # WSL 도 같은 RTX 를 쓴다. Windows 쪽 SAM·예측 비교가 잡은 몫도 돌려준다.
            free_gpu()
            return wsl_train.train(cfg, store, job)

        return _start(jobs, "train_wsl", work)

    @app.post("/api/jobs/resume_wsl")
    def job_resume_wsl() -> dict:
        wsl_train = _wsl_supported()

        def work(job) -> dict:
            free_gpu()
            return wsl_train.train(cfg, store, job, resume=True)

        return _start(jobs, "resume_wsl", work)

    @app.get("/api/resume-point")
    def resume_point() -> dict:
        """이어 학습이 가능한지, 가능하면 어디서부터인지 알려준다."""
        point = find_resume_point(cfg)
        if point is None:
            return {"available": False}
        return {
            "available": True,
            "epoch": point.done,
            "total": point.total_epochs,
            "lost": point.lost,
            "kind": point.kind,
            "summary": point.summary(),
        }

    @app.post("/api/jobs/tidy")
    def job_tidy() -> dict:
        def work(job) -> dict:
            def progress(n: int, total: int, name: str) -> None:
                job.progress = f"{n}/{total}  {name}"

            report = tidy_approved(cfg, store, progress=progress)
            print(report.summary())
            # 사람이 탐색기에서 지운 이미지의 DB 항목도 함께 걷어낸다.
            pruned = prune_missing(cfg, store)
            print(pruned.summary())
            return {
                "moved": report.moved,
                "dest": str(report.dest),
                "pruned": pruned.deleted,
                "prune_aborted": pruned.aborted,
                "prune_held": pruned.n_held,
            }

        return _start_moving_files("tidy", work)

    def _start_moving_files(kind: str, work) -> dict:
        """정리·휴지통 비우기를 시작한다 — 영상 캡처·이미지 넣기가 넣는 중(넣기 잠금 commit_lock 을 쥐었다)이면 시작하지 않는다(409).
        넣기는 그 잠금을 쥔 채 처음에 `_capture_blocker` 로 이 작업이 도는지 보고 막히는데, 반대쪽(넣는 중에 정리 시작)은 막지
        않아 넣기의 중복 검사·스캔이 정리가 옮기는 파일을 읽었다(2026-12-09 Gemini 묶음 15 P2-2). **잠금을 쥔 채 작업을 시작해**
        (작업은 시작하는 그 자리에서 '도는 중' 이 된다) 확인과 시작 사이에 넣기가 끼지 못하게 한다 — 그 뒤의 넣기는 blocker 가
        막는다. 잠금을 기다리지 않는다: 넣기는 스캔까지 몇십 초 쥔다."""
        if not capman.commit_lock.acquire(blocking=False):
            raise HTTPException(409, "영상 캡처·이미지 넣기(또는 카메라 고치기)가 도는 중입니다 — 끝난 뒤 다시 누르세요.")
        try:
            return _start(jobs, kind, work)
        finally:
            capman.commit_lock.release()

    @app.get("/api/trash")
    def get_trash() -> dict:
        """휴지통의 장과 편집 버전 — 휴지통 비우기 확인창이 이것을 보이고 그대로 `POST /api/jobs/purge` 에 싣는다."""
        return {"items": [{"id": i, "rev": r} for i, r in sorted(store.trashed_revs().items())]}

    @app.post("/api/jobs/purge")
    def job_purge(payload: PurgeIn | None = None) -> dict:
        """휴지통 비우기: 확인창이 본 장들(payload.items)의 원본 파일과 DB 항목을 영구 삭제한다."""
        if payload is None or payload.items is None:
            raise HTTPException(400, "지울 장의 목록이 없습니다 — 화면을 새로 고친 뒤 다시 비우세요(서버가 바뀌었습니다).")
        if not payload.items:
            raise HTTPException(400, "휴지통이 비어 있습니다.")
        only = {it.id: it.rev for it in payload.items}

        def work(job) -> dict:
            def progress(n: int, total: int, name: str) -> None:
                job.progress = f"{n}/{total}  {name}"

            report = purge_trashed(cfg, store, progress=progress, only=only)
            print(report.summary())
            return {"deleted": report.rows_deleted, "files": report.files_deleted, "kept": report.kept, "newer": report.newer}

        return _start_moving_files("purge", work)

    @app.post("/api/jobs/export")
    def job_export(payload: ExportIn) -> dict:
        def work(job) -> dict:
            report = export_yolo(
                cfg, store, resolve(payload.out_dir) if payload.out_dir else None,
                with_images=payload.with_images,
            )
            print(report.summary())
            return {"out_dir": str(report.out_dir), "images": report.images}

        return _start(jobs, "export", work)

    @app.post("/api/jobs/{job_id}/stop")
    def stop_job(job_id: int) -> dict:
        job = jobs.get(job_id)
        if job is None:
            raise HTTPException(404, "작업을 찾을 수 없습니다.")
        if job.kind not in STOPPABLE_JOBS:
            # 중단을 보지 않는 작업 — 받았다고 하면 아무 일도 없이 끝까지 돈다(5차 전체 리뷰 P2-08)
            what = _JOB_NAMES.get(job.kind, job.kind)
            raise HTTPException(409, f"{what} 작업은 중단할 수 없습니다 — 학습·이어 학습만 멈출 수 있습니다.")
        ok = jobs.cancel(job_id)
        if not ok:
            raise HTTPException(409, "이미 끝난 작업입니다.")
        return {"ok": True}

    @app.get("/api/jobs/{job_id}")
    def get_job(job_id: int) -> dict:
        job = jobs.get(job_id)
        if job is None:
            raise HTTPException(404, "작업을 찾을 수 없습니다.")
        # 대기열도 함께 — 화면이 작업 칸을 볼 때마다(1.2초) 배치 카드의 '대기 중(N번째)' 를 맞춘다
        return {**job.to_dict(), "queue": jobs.queue()}

    # 대기열 (jobs.py 머리말) — /api/jobs/{job_id} 와 겹치지 않게 따로 둔다(그 경로는 정수만 받아 'queue' 를 422 로 막는다).
    # 메모리에만 있어 서버를 다시 켜면 사라진다(시작하기 전이라 아무것도 쓰지 않았다 — 다시 누르면 된다)
    @app.get("/api/job-queue")
    def get_job_queue() -> dict:
        return {"queue": jobs.queue()}

    @app.delete("/api/job-queue/{qid}")
    def cancel_queued(qid: int) -> dict:
        item = jobs.unqueue(qid)
        if item is None:
            raise HTTPException(404, "대기열에 없습니다 — 이미 시작했거나 취소된 항목입니다.")
        return {"ok": True, "removed": item.to_dict(0), "queue": jobs.queue()}

    # ------------------------------------------------------------------ 영상 캡처 (capture.py)
    # 영상을 올려 몇 초마다 한 장 뽑고, 고른 것만 unlabeled/<카메라>/ 에 넣는다. 작업 큐(jobs)를 쓰지 않는다 — 학습이
    # 도는 몇 시간 동안에도 캡처할 수 있게. 넣기의 스캔만 '폴더 스캔' 과 같은 잠금(ingest_lock)을 쥔다.
    # 넣기는 class_lock 도 쥔다 — 작업 큐 밖이라 jobs.idle 이 막지 못해, 스캔이 시드 COCO 의 카테고리를
    # 읽어 둔 목록의 번호로 잇는 사이 맨 끝 클래스를 지우면 그 시드 박스가 목록 밖 번호로 남았다(다음에 더한 클래스가 가져갔다). 잠금
    # 순서는 capman.commit_lock → ingest_lock → class_lock — class_lock 을 쥔 길(클래스 더하기·지우기·목록·시작 모델 바꾸기)은 앞의
    # 둘을 쥐지 않는다. 다른 프로세스(CLI 스캔)와는 store.ingest_batch(check_classes) 가 쓰는 순간 본다. '폴더 스캔' 작업은 스캔
    # 본체에서는 쥐지 않는다 — 작업 큐에서 돌아 클래스 지우기·목록 바꾸기·시작 모델 바꾸기(jobs.idle)와 겹치지 않고, 몇 분 걸리는
    # 스캔 동안 클래스 더하기를 세우지 않게(더하기는 뒤에 붙이기만 해 스캔의 번호를 바꾸지 않는다). 스캔 뒤의 목록 쓰기
    # (discover_classes)만 ingest_lock 을 놓은 뒤 class_lock 안에서 한다(job_scan).

    def _capture_ingest(mine=None, note: str | None = None):
        with ingest_lock, class_lock:
            # 이번에 옮긴 프레임(mine)은 이 영상의 작업 배치로, 함께 걸린 다른 새 파일은 '폴더 스캔' 배치로 (workbatch.py)
            report = ingest_as_batch(cfg, store, "capture", mine=mine or (), note=note)
        print(f"[{label}] 영상 캡처 넣기 — 스캔:\n{report.summary()}")
        return report

    def _capture_blocker() -> str | None:
        job = jobs.current()
        if job is not None and job.status == "running" and job.kind in ("tidy", "purge"):
            name = {"tidy": "정리", "purge": "휴지통 비우기"}[job.kind]
            return f"'{name}' 작업이 파일을 옮기는 중입니다 — 끝난 뒤 넣으세요."
        return None

    capman = CaptureManager(cfg, ingest=_capture_ingest, blocker=_capture_blocker,
                            known_paths=lambda: {os.path.normcase(p) for p in store.known_statuses()},
                            used_cameras=lambda: {k for k in store.camera_counts(with_trashed=True) if k},
                            # 이미지 넣기 묶음이 적어 둔 새 키를 자동 번호가 피한다(upman 은 아래에서 만든다 — 부를 때 찾는다)
                            reserved_keys=lambda: upman.waiting_keys())

    def _cap(fn, *args, **kwargs):
        try:
            return fn(*args, **kwargs)
        except RunChanged as exc:
            # 지금 뽑기 번호를 싣는다 — 화면이 그 영상을 다시 연다(capture.js capRunChanged)
            return JSONResponse(status_code=409, content={"detail": str(exc), "run": exc.run})
        except CaptureError as exc:
            raise HTTPException(exc.status, str(exc)) from None

    @app.post("/api/cameras")
    def register_camera(payload: CameraIn) -> dict:
        """새 카메라를 cameras.yaml 끝에 더한다 (영상 캡처 탭의 '＋ 새로', 2026-11-10). 주석·다른 카메라는 그대로 두고,
        쓰기 전 파일은 `<DB 폴더>/backups/cameras_<시각>.yaml`. 수정·삭제는 하지 않는다(파일을 손으로)."""
        try:
            cam = add_camera(cfg.cameras, payload.key, payload.model_dump(exclude={"key"}),
                             backup_dir=cfg.db.parent / "backups",
                             comment=f"{datetime.now():%Y-%m-%d %H:%M} 검수 UI '영상 캡처' 에서 등록")
        except (CameraExists, CameraFileBusy) as exc:
            raise HTTPException(409, str(exc)) from None
        except ValueError as exc:
            raise HTTPException(400, str(exc)) from None
        print(f"[{label}] 카메라 등록: {cam.key} ({cam.kind}) -> {cfg.cameras}")   # 장소는 찍지 않는다
        cams, error = _camera_rows()
        return {"key": cam.key, "tz": tz_text(cam.tz), "cameras": cams, "camera_error": error}

    def _camera_usage(keys) -> dict[str, dict]:
        """카메라마다 그 카메라를 쓰는 것 — DB 이미지 수(휴지통 포함)·그중 분할이 정해진 수·가릴 영역이 있는 수와
        파일이 남은 카메라 폴더(unlabeled·labeled)."""
        stats = store.camera_image_stats()
        out = {}
        for k in keys:
            folders = [d for d in (cfg.unlabeled / k, cfg.labeled / "images" / k, cfg.labeled / "labels" / k)
                       if d.is_dir() and any(p.is_file() for p in d.rglob("*"))]
            s = stats.get(k, {})
            out[k] = {"db": s.get("db", 0), "assigned": s.get("assigned", 0), "masked": s.get("masked", 0),
                      "files": [_rel(d) for d in folders]}
        return out

    def _camera_rows() -> tuple[list[dict], str | None]:
        """화면용 등록 카메라 목록 + 쓰는 곳(db·assigned·masked·files) + 고치기 칸에 채울 지금 값(fields)."""
        cams, error = capman.cameras()
        usage = _camera_usage([c["key"] for c in cams])
        fields = camera_fields(cfg.cameras)
        return [{**c, **usage[c["key"]], "fields": fields.get(c["key"], {})} for c in cams], error

    def _camera_check(key: str, values: dict) -> dict:
        """카메라 고치기에서 막을 것(잠금을 쥐고 부른다) — 등록돼 있나, 고정 분할을 바꿔도 되나. 돌려주는 것: 쓰는 곳."""
        try:
            old = load_cameras(cfg.cameras).get(key)
        except ValueError as exc:
            raise HTTPException(400, f"카메라 등록 파일을 읽지 못했습니다:\n{exc}") from None
        if old is None:
            raise HTTPException(404, f"등록돼 있지 않은 카메라: {key}")
        use = _camera_usage([key])[key]
        if "split" in values:
            want = (values["split"] or "").strip() or None
            if want != old.split and use["assigned"]:
                raise HTTPException(409, f"'{key}' 의 이미지 {use['assigned']}장이 이미 분할에 들어가 있어 고정 분할을 바꿀 수 "
                                         "없습니다 — 바꾸면 이 카메라가 두 분할로 갈립니다(정한 분할은 옮기지 않는다).")
        return use

    def _edit_camera(key: str, values: dict, new_key: str | None, *, dry_run: bool = False):
        try:
            return edit_camera(cfg.cameras, key, values, new_key=new_key, backup_dir=cfg.db.parent / "backups",
                               dry_run=dry_run)
        except CameraMissing as exc:
            raise HTTPException(404, str(exc)) from None
        except (CameraExists, CameraFileBusy) as exc:
            raise HTTPException(409, str(exc)) from None
        except ValueError as exc:
            raise HTTPException(400, str(exc)) from None

    def _recount_times(cam) -> int:
        """시간대를 바꾼 카메라 이미지의 촬영 시각을 새 시간대로 다시 센다(파일 이름의 시각 — EXIF 에 시간대가 있던 것과
        다시 셀 수 없는 것(이름에 시각 없음·파일 없음)은 그대로)."""
        pairs = []
        for r in store.camera_images(cam.key):
            v = capture_time(Path(r["path"]), cam.tz)
            if v is not None and v != r["captured_at"]:
                pairs.append((r["id"], v))
        return store.set_captured_at(pairs)

    def _rename_plan(key: str, new_key: str):
        try:
            return plan_rename(cfg, store, key, new_key)
        except RenameBlocked as exc:
            raise HTTPException(409, str(exc)) from None

    def _rename_with_files(key: str, new_key: str, values: dict):
        """이미지가 있는 카메라의 키 바꾸기 (camera_rename.py) — 폴더·파일 이름·DB·cameras.yaml 을 함께.
        **작업 큐에서 돌린다** — 학습·자동 라벨링·정리처럼 파일 경로를 읽는 작업과 겹치지 않게(도는 작업이 있으면 409, 바꾸는
        동안은 다른 작업이 시작되지 않는다). 이 요청은 끝날 때까지 기다렸다 결과를 돌려준다."""
        box: dict = {}

        def work(job) -> dict:
            try:
                with capman.commit_lock, ingest_lock:
                    _camera_check(key, values)                      # 기다리는 사이에 바뀌었을 수 있다 — 다시 본다
                    _edit_camera(key, values, new_key, dry_run=True)
                    plan = _rename_plan(key, new_key)
                    print(f"카메라 키 바꾸기 {key} -> {new_key}: 파일 {len(plan.files)}개(이름 바꿈 {plan.renamed}), "
                          f"DB 경로 {len(plan.moves)}장, 카메라 {plan.camera_rows}장")
                    report = apply_rename(cfg, store, plan, edit_yaml=lambda: _edit_camera(key, values, new_key))
                    box["renamed"] = True
                    cam, changed = report.pop("yaml")
                    _rename_sessions(key, cam.key)              # 같은 잠금 안에서(아래 change_camera)
                    recalculated = _recount_times(cam) if "tz" in changed else 0
            except HTTPException as exc:
                box["http"] = exc
                raise RuntimeError(exc.detail) from None
            except Exception as exc:
                box["error"] = exc
                raise
            box["out"] = (cam, changed, recalculated, report)
            return {k: v for k, v in report.items() if k not in ("left", "backup")}

        try:
            job = jobs.start("camera_rename", work)
        except RuntimeError:
            cur = jobs.current()
            name = _JOB_NAMES.get(cur.kind, cur.kind) if cur else "다른"
            raise HTTPException(409, f"'{name}' 작업이 도는 중이라 키를 바꿀 수 없습니다 — 폴더·파일 이름을 바꾸는 일이라 다른 "
                                     "작업과 겹치지 않게 합니다. 끝난 뒤 다시 하세요.") from None
        deadline = time.monotonic() + 600
        while job.status == "running" and not ({"out", "http", "error"} & box.keys()) and time.monotonic() < deadline:
            time.sleep(0.05)
        if "http" in box:
            raise box["http"]
        if "error" in box:
            exc = box["error"]
            if box.get("renamed"):
                raise HTTPException(500, f"키는 {new_key} 로 바꿨지만 그 뒤에 멈췄습니다: {type(exc).__name__}: {exc}")
            if isinstance(exc, RenameStuck):
                raise HTTPException(500, str(exc))
            raise HTTPException(500, f"키를 바꾸지 못해 되돌렸습니다(바뀐 것 없음): {type(exc).__name__}: {exc}")
        if "out" not in box:
            raise HTTPException(504, "아직 바꾸는 중입니다(10분 넘게) — 끝나면 라벨링 화면의 작업 칸에 뜹니다. 그 뒤 새로 고치세요.")
        return box["out"]

    def _rename_sessions(old: str, new: str) -> None:
        """넣기 전인 영상 캡처 세션·이미지 올리기 묶음이 고른 카메라 키를 새 키로 — **넣기와 같은 잠금(commit_lock) 안에서** 부를 것
        (잠금을 푼 뒤 바꾸던 때는 그 사이 넣기가 옛 키로 돌아 '등록에 없는 카메라' 로 깨졌다)."""
        capman.rename_camera(old, new)
        upman.rename_camera(old, new)       # 넣기 전인 이미지 올리기 묶음도 새 키로

    @app.put("/api/cameras/{key}")
    def change_camera(key: str, payload: CameraEditIn) -> dict:
        """등록된 카메라를 고친다 (영상 캡처 탭의 '고치기…', 2026-11-10). 보낸 칸만 보고 그 줄만 고친다(provenance.edit_camera).
        **이미지가 있는 카메라의 키 바꾸기**는 폴더·파일 이름·DB 까지 함께 바꾼다(2026-11-11 사용자 요청 — _rename_with_files).
        막는 것(409, 아무것도 안 바꿈): 분할이 정해진 이미지가 있는 카메라의 고정 분할 바꾸기(split.py 는 정한 분할을 옮기지 않아
        같은 카메라가 두 분할로 갈린다), 키 바꾸기에서 새 카메라 폴더에 파일이
        있거나 다른 작업이 도는 때. 시간대를 바꾸면 그 카메라 이미지의 촬영 시각을 새 시간대로 다시 센다. 넣기·스캔과 겹치지
        않게 지우기와 같은 잠금을 쥔다."""
        values = payload.model_dump(exclude_unset=True)
        new_key = (values.pop("new_key", None) or "").strip() or None
        if new_key == key:
            new_key = None
        report = None
        with capman.commit_lock, ingest_lock:
            use = _camera_check(key, values)
            moving = bool(new_key) and bool(use["db"] or use["files"])
            if moving:
                # 값이 틀리거나(400) 새 키가 이미 있거나 새 폴더에 파일이 있으면(409) 작업을 만들기 전에 알린다
                _edit_camera(key, values, new_key, dry_run=True)
                _rename_plan(key, new_key)
            else:
                cam, changed = _edit_camera(key, values, new_key)
                if "key" in changed:
                    _rename_sessions(key, cam.key)
                recalculated = _recount_times(cam) if "tz" in changed and use["db"] else 0
        if moving:
            cam, changed, recalculated, report = _rename_with_files(key, new_key, values)
        if changed:
            print(f"[{label}] 카메라 고침: {key}{f' -> {cam.key}' if cam.key != key else ''} ({', '.join(changed)})"
                  + (f", 파일 {report['files']}개·DB {report['db_camera']}장 함께" if report else "")
                  + (f", 촬영 시각 {recalculated}장 다시 셈" if recalculated else ""))
        cams, error = _camera_rows()
        return {"key": cam.key, "changed": changed, "recalculated": recalculated, "tz": tz_text(cam.tz),
                "rename": report, "cameras": cams, "camera_error": error}

    @app.post("/api/cameras/remove")
    def unregister_cameras(payload: CameraRemoveIn) -> dict:
        """카메라 등록을 cameras.yaml 에서 뺀다 (영상 캡처 탭의 '지우기', 2026-11-10). **그 카메라의 이미지가 DB(휴지통 포함)나
        unlabeled·labeled 의 카메라 폴더에 남아 있으면 막는다**(409, 아무것도 안 뺀다) — 등록이 빠진 폴더는 scan 을 멈추고,
        DB 행은 장소·고정 분할을 잃는다. 검사와 빼기 사이에 넣기·스캔이 끼지 않게 두 잠금을 쥔다(넣기와 같은 순서)."""
        keys = list(dict.fromkeys(k.strip() for k in payload.keys))
        bad = [k for k in keys if not is_camera_key(k)]
        if bad:
            # 꼴이 틀린 키는 잠금·폴더 훑기 전에 거절 — 전에는 `../`·절대경로 키로 unlabeled 밖을 rglob 해 그 자리에 파일이 있는지가
            # 409 글로 드러났다
            raise HTTPException(400, f"카메라 키 꼴이 아닙니다: {', '.join(bad[:5])}")
        with capman.commit_lock, ingest_lock:
            usage = _camera_usage(keys)
            busy = {k: u for k, u in usage.items() if u["db"] or u["files"]}
            if busy:
                why = "; ".join(f"{k}: " + ", ".join(([f"DB 이미지 {u['db']}장"] if u["db"] else [])
                                                       + [f"{f} 에 파일" for f in u["files"]]) for k, u in busy.items())
                raise HTTPException(409, f"이미지가 남아 있는 카메라는 지울 수 없습니다(아무것도 안 지움) — {why}")
            # 넣기 전인 이미지 올리기 묶음이 고른 카메라도 막는다 — 지우면 그 묶음은 넣을 수 없고, 묶음의
            # 카메라를 바꾸는 길이 없어 올린 그림을 버려야 한다(영상 캡처 세션은 카메라를 다시 고를 수 있어 비우기만 한다)
            waiting = upman.using(keys)
            if waiting:
                why = ", ".join(f"{k}({n}묶음)" for k, n in waiting.items())
                raise HTTPException(409, "넣기 전인 이미지 올리기 묶음이 고른 카메라는 지울 수 없습니다(아무것도 안 지움) — "
                                         f"{why}. 작업 배치 보기에서 그 묶음을 넣거나 버린 뒤 다시 하세요.")
            try:
                removed = remove_cameras(cfg.cameras, keys, backup_dir=cfg.db.parent / "backups")
            except CameraMissing as exc:
                raise HTTPException(404, str(exc)) from None
            except CameraFileBusy as exc:
                raise HTTPException(409, str(exc)) from None
            except ValueError as exc:
                raise HTTPException(400, str(exc)) from None
        capman.forget_cameras(removed)
        print(f"[{label}] 카메라 등록 지움: {', '.join(removed)} -> {cfg.cameras}")
        cams, error = _camera_rows()
        return {"removed": removed, "cameras": cams, "camera_error": error}

    # ── 고른 이미지만 다른 카메라로 (2026-11-15 사용자 요청, camera_move.py) — 이미지 보기 오른쪽 칸의 '카메라 옮기기' ──

    def _move_plan(ids: list[int], key: str):
        """(계획, 등록 카메라). 등록 파일을 못 읽으면 400, 옮길 수 없으면 409 — 아무것도 바꾸지 않는다."""
        cams, error = _cameras()
        if error:
            raise HTTPException(400, f"카메라 등록 파일을 읽지 못했습니다:\n{error}")
        try:
            return plan_move(cfg, store, ids, key, cams), cams
        except MoveBlocked as exc:
            raise HTTPException(409, str(exc)) from None

    def _move_in_job(ids: list[int], key: str) -> dict:
        """작업 큐에서 옮기고 끝날 때까지 기다린다 — 카메라 키 바꾸기(_rename_with_files)와 같은 이유: 파일 경로를 읽는
        학습·자동 라벨링·정리와 겹치지 않게(도는 작업이 있으면 409, 옮기는 동안은 다른 작업이 시작되지 않는다)."""
        box: dict = {}

        def work(job) -> dict:
            try:
                with capman.commit_lock, ingest_lock:
                    plan, cams = _move_plan(ids, key)           # 기다리는 사이에 바뀌었을 수 있다 — 다시 본다
                    report = apply_move(cfg, store, plan, cams)
            except HTTPException as exc:
                box["http"] = exc
                raise RuntimeError(exc.detail) from None
            except Exception as exc:
                box["error"] = exc
                raise
            box["out"] = report
            return {k: v for k, v in report.items() if k not in ("rows", "left", "names")}

        try:
            job = jobs.start("camera_move", work)
        except RuntimeError:
            cur = jobs.current()
            name = _JOB_NAMES.get(cur.kind, cur.kind) if cur else "다른"
            raise HTTPException(409, f"'{name}' 작업이 도는 중이라 옮길 수 없습니다 — 파일 이름·폴더를 바꾸는 일이라 다른 "
                                     "작업과 겹치지 않게 합니다. 끝난 뒤 다시 하세요.") from None
        deadline = time.monotonic() + 600
        while job.status == "running" and not ({"out", "http", "error"} & box.keys()) and time.monotonic() < deadline:
            time.sleep(0.05)
        if "http" in box:
            raise box["http"]
        if "error" in box:      # apply_move 는 DB 를 고치기 전의 실패면 만든 새 이름을 지운다 — 그 뒤로는 예외를 내지 않는다
            exc = box["error"]
            raise HTTPException(500, f"옮기지 못했습니다(바뀐 것 없음): {type(exc).__name__}: {exc}")
        if "out" not in box:
            raise HTTPException(504, "아직 옮기는 중입니다(10분 넘게) — 끝나면 라벨링 화면의 작업 칸에 뜹니다. 그 뒤 새로 고치세요.")
        return box["out"]

    @app.post("/api/bulk/camera")
    def bulk_camera(payload: BulkCameraIn) -> dict:
        """고른 이미지를 다른(이미 등록된) 카메라로 옮긴다 — 파일 이름 앞머리·카메라 폴더·DB(camera·path·name·촬영 시각)를
        함께, 묶음(grp)은 비운다(camera_move.py). 이미 그 카메라인 이미지는 건너뛴다(same).
        막는 것(409, 아무것도 안 바꿈): 등록 안 된 카메라, 없는·출처 없는 이미지, 분할이 정해진 이미지를 옮기면 그 카메라가 두
        분할에 걸치는 때, 새 경로가 이미 쓰이는 때, 다른 작업이 도는 때.
        dry_run 이면 세기만 한다(화면의 확인 문구). /api/images/... 밑에 두지 않는다(위 '이미지 보기 탭' 주석)."""
        ids = list(dict.fromkeys(payload.ids))
        key = payload.camera.strip()
        with capman.commit_lock, ingest_lock:
            plan, _ = _move_plan(ids, key)          # 막힐 것은 작업을 만들기 전에 알린다
        if payload.dry_run or not plan.items:
            return {"ok": True, "dry_run": payload.dry_run, **plan.summary(), "rows": []}
        report = _move_in_job(ids, key)
        print(f"[{label}] 카메라 옮김: {report['moved']}장 -> {key}"
              + (f" (못 지운 옛 이름 {report['left_n']}개)" if report["left_n"] else ""))
        return {"ok": True, "dry_run": False, **report, "place": _camera_place(key)}

    @app.get("/api/capture")
    def capture_list() -> dict:
        cams, error = _camera_rows()
        return {"sessions": capman.list(), "cameras": cams, "camera_error": error,
                "unlabeled": ui_paths["unlabeled"],
                "limits": {"min_every": MIN_EVERY, "max_every": MAX_EVERY, "max_frames": MAX_FRAMES}}

    @app.post("/api/capture/upload")
    async def capture_upload(request: Request, name: str, size: int | None = None,
                             mtime: int | None = None) -> dict:
        """영상 파일을 본문 그대로 받는다(multipart 가 아니다 — 몇 GB 를 메모리에 올리지 않고 8MB 씩 쓴다).
        size 는 브라우저가 아는 파일 크기(받은 것과 다르면 버린다), mtime 은 파일 수정 시각(ms) — 시작 시각 제안용."""
        sess, dst = await run_in_threadpool(_cap, capman.begin_upload, name, size, mtime)
        written = 0
        digest = hashlib.sha1()             # 내용 지문 — 시각 없이 넣을 때 이름에 쓴다(capture.notime_name)

        def put(f, data: bytes) -> None:
            f.write(data)
            digest.update(data)

        # 받다가 그만둘 이유: 알려 준 크기보다 많이 온다(끝까지 받아도 어차피 버린다 — 전에는
        # 다 쓴 뒤에야 견줬다), 크기를 안 알려 준 올리기가 디스크를 MIN_FREE 아래로 채운다(begin_upload 는 크기를 알 때만 본다)
        over = None
        try:
            with open(dst, "wb") as f:
                buf = bytearray()
                async for chunk in request.stream():
                    buf += chunk
                    if size is not None and written + len(buf) > size:
                        over = f"받은 크기가 다릅니다(알려 준 {size:,} 바이트보다 많이 옵니다) — 다시 올리세요."
                        break
                    if len(buf) >= 8 << 20:
                        await run_in_threadpool(put, f, bytes(buf))
                        written += len(buf)
                        buf.clear()
                        if size is None and shutil.disk_usage(dst.parent).free < CAPTURE_MIN_FREE:
                            over = "디스크에 남은 공간이 모자라 올리기를 멈췄습니다."
                            break
                if buf and over is None:
                    await run_in_threadpool(put, f, bytes(buf))
                    written += len(buf)
        except ClientDisconnect:
            await run_in_threadpool(capman.discard, sess.sid, force=True)
            raise HTTPException(400, "올리기가 끊겼습니다.") from None
        except OSError as exc:
            await run_in_threadpool(capman.discard, sess.sid, force=True)
            raise HTTPException(500, f"영상을 쓰지 못했습니다: {exc}") from exc
        except BaseException:
            # 요청이 취소됐거나(서버를 끄는 중) 뜻밖의 오류 — 세션을 치우지 않으면 '올리는 중' 으로 남아 화면의 비우기(force 없이)도
            # 거절하고 반쯤 쓴 영상이 디스크에 남았다(2026-12-09 Gemini 묶음 15 P2-7 — 이미지 올리기 upload_file 과 같은 길). 취소
            # 중에는 await 할 수 없으니 바로 부른다(세션 폴더 지우기뿐이다)
            capman.discard(sess.sid, force=True)
            raise
        if over is not None:
            await run_in_threadpool(capman.discard, sess.sid, force=True)
            raise HTTPException(507 if size is None else 400, over)
        if not written or (size is not None and written != size):
            await run_in_threadpool(capman.discard, sess.sid, force=True)
            raise HTTPException(400, f"받은 크기가 다릅니다({written:,} / {size:,} 바이트) — 다시 올리세요."
                                if written else "빈 파일입니다.")
        return await run_in_threadpool(_cap, capman.finish_upload, sess, written, digest.hexdigest())

    @app.get("/api/capture/{sid}")
    def capture_get(sid: str, since: int = 0) -> dict:
        """세션 상세 + since 번째부터의 프레임 — 뽑는 동안 화면이 새 것만 받아 간다(run 이 바뀌면 처음부터)."""
        return _cap(capman.get, sid).detail(since)

    @app.post("/api/capture/{sid}/extract")
    def capture_extract(sid: str, payload: CaptureExtractIn) -> dict:
        return _cap(capman.start_extract, sid, payload.every, payload.t_from, payload.t_to)

    @app.post("/api/capture/{sid}/stop")
    def capture_stop(sid: str) -> dict:
        return _cap(capman.stop_extract, sid)

    @app.put("/api/capture/{sid}/state")
    def capture_state(sid: str, payload: CaptureStateIn) -> dict:
        return _cap(capman.update, sid, camera=payload.camera, start=payload.start, drop=payload.drop,
                    upto=payload.upto, run=payload.run)

    @app.post("/api/capture/{sid}/commit")
    def capture_commit(sid: str, payload: CaptureCommitIn) -> dict:
        return _cap(capman.commit, sid, payload.camera, payload.start, payload.keep, run=payload.run)

    @app.delete("/api/capture/{sid}")
    def capture_discard(sid: str, run: int | None = None) -> dict:
        """run 을 실으면 지금 뽑기가 그것일 때만 닫는다 — 그사이 다시 뽑았으면 아무것도 지우지 않고 409(`run`). tools/auto_capture.py 가 싣는다."""
        return _cap(lambda: {"ok": True, "left": capman.discard(sid, run=run)})

    def _capture_file(sid: str, i: int, thumb: bool, r: int | None):
        s = _cap(capman.get, sid)
        with s.lock:
            n, run = len(s.frames), s.run
        if r is not None and r != run:
            # 화면은 주소에 run 을 붙인다(?r=) — 다른 뽑기의 그림을 그 주소로 내주면 옛 run 의 캐시 자리에 새 그림이 한 시간 남고,
            # 옛 화면이 새 그림을 보고 옛 번호를 고른다(5차 전체 리뷰 P1-04). 캐시하지 않는 오류로(no_cache_web)
            raise HTTPException(409, "그사이 다시 뽑았습니다 — 화면을 새로 받으세요.")
        if not 0 <= i < n:
            raise HTTPException(404, "그런 프레임이 없습니다.")
        path = s.frame_path(i, thumb=thumb)
        if not path.exists():
            raise HTTPException(410, "프레임 파일이 없습니다 — 이미 넣었을 수 있습니다.")
        # 세션·run·번호가 같으면 내용도 같아 캐시해도 된다
        return FileResponse(path, media_type="image/jpeg", headers={"Cache-Control": "private, max-age=3600"})

    @app.get("/api/capture/{sid}/thumb/{i}")
    def capture_thumb(sid: str, i: int, r: int | None = None):
        return _capture_file(sid, i, True, r)

    @app.get("/api/capture/{sid}/frame/{i}")
    def capture_frame(sid: str, i: int, r: int | None = None):
        return _capture_file(sid, i, False, r)

    # ------------------------------------------------------------------ 이미지 올리기 (upload.py)
    # 브라우저에서 고른 이미지를 임시 폴더에 받아 두었다가 '넣기' 때만 unlabeled/<카메라>/ 로 옮겨 스캔한다(작업 배치 하나).
    # 영상 캡처처럼 작업 큐를 쓰지 않고, 넣기는 같은 두 잠금(capman.commit_lock → ingest_lock)을 같은 순서로 쥔다.

    def _upload_ingest(mine=None, note: str | None = None, name: str | None = None):
        with ingest_lock, class_lock:                   # 영상 캡처의 넣기와 같은 까닭·순서(위 _capture_ingest, V6[3])
            report = ingest_as_batch(cfg, store, "upload", mine=mine or (), note=note, name=name)
        print(f"[{label}] 이미지 넣기 — 스캔:\n{report.summary()}")
        return report

    upman = UploadManager(
        cfg, ingest=_upload_ingest, blocker=_capture_blocker, commit_lock=capman.commit_lock,
        dup_rows=lambda: [{k: r[k] for k in ("id", "path", "status", "split", "n_boxes")}
                          for r in store.list_images(status="all", limit=10**9)],
        used_cameras=lambda: {k for k in store.camera_counts(with_trashed=True) if k})

    def _up(fn, *args, **kwargs):
        try:
            return fn(*args, **kwargs)
        except UploadError as exc:
            raise HTTPException(exc.status, str(exc)) from None

    @app.get("/api/upload")
    def upload_list() -> dict:
        """넣지 않은 묶음과 받는 한도·형식. 카메라 목록은 /api/capture 의 것을 함께 쓴다(화면 work.js)."""
        return {"sessions": upman.list(), "unlabeled": ui_paths["unlabeled"],
                "limits": {"max_files": MAX_FILES, "max_bytes": MAX_FILE_BYTES, "exts": sorted(IMG_EXTS)}}

    @app.post("/api/upload")
    def upload_begin(payload: UploadBeginIn) -> dict:
        new = payload.new_camera.model_dump() if payload.new_camera is not None else None
        return _up(upman.begin, payload.camera, payload.name, new)

    @app.post("/api/upload/{sid}/file")
    async def upload_file(request: Request, sid: str, name: str, size: int | None = None) -> dict:
        """이미지 하나를 본문 그대로 받는다(영상 올리기와 같은 꼴 — multipart 가 아니다). size 는 브라우저가 아는 크기."""
        sess, dst, final = await run_in_threadpool(_up, upman.reserve, sid, name, size)
        written = 0
        # 받다가 그만둘 이유 (영상 올리기 capture_upload 와 같게): 한 장 한도·알려 준 크기보다
        # 많이 온다(끝까지 받아도 accept 가 버린다 — 전에는 알려 준 크기를 넘어도 한도 200MB 까지 다 썼다), 크기를 안 알려 준
        # 올리기가 디스크를 MIN_FREE 아래로 채운다(reserve 는 크기를 알 때만 본다 — 8MB 마다 본다)
        over = None
        check_at = 8 << 20
        try:
            with open(dst, "xb") as f:               # 같은 이름을 둘이 쓰지 않는다(reserve 가 자리를 잡았다)
                async for chunk in request.stream():
                    written += len(chunk)
                    if written > MAX_FILE_BYTES:
                        over = (413, f"{final}: 한 장은 {MAX_FILE_BYTES // 1024 ** 2}MB 까지입니다.")
                        break
                    if size is not None and written > size:
                        over = (400, f"{final}: 받은 크기가 다릅니다(알려 준 {size:,} 바이트보다 많이 옵니다) — 다시 올리세요.")
                        break
                    await run_in_threadpool(f.write, chunk)
                    if size is None and written >= check_at:
                        check_at = written + (8 << 20)
                        if shutil.disk_usage(dst.parent).free < CAPTURE_MIN_FREE:
                            over = (507, "디스크에 남은 공간이 모자라 올리기를 멈췄습니다.")
                            break
        except ClientDisconnect:
            await run_in_threadpool(upman.reject, sess, dst)
            raise HTTPException(400, "올리기가 끊겼습니다.") from None
        except OSError as exc:
            await run_in_threadpool(upman.reject, sess, dst)
            raise HTTPException(500, f"파일을 쓰지 못했습니다: {exc}") from exc
        except BaseException:
            # 요청이 취소됐거나(서버를 끄는 중) 뜻밖의 오류 — 자리를 돌려주지 않으면 이 이름이 '받는 중' 으로 남아 묶음을
            # 넣을 수 없다(upload.commit 의 409). 취소 중에는 await 할 수 없으니 여기서 바로 부른다(파일 하나 지우기뿐이다)
            upman.reject(sess, dst)
            raise
        if over is not None:
            await run_in_threadpool(upman.reject, sess, dst)
            raise HTTPException(*over)
        item = await run_in_threadpool(_up, upman.accept, sess, dst, written, size)
        return {"ok": True, "sent": name, **item}

    @app.post("/api/upload/{sid}/commit")
    def upload_commit(sid: str) -> dict:
        return _up(upman.commit, sid)

    @app.delete("/api/upload/{sid}")
    def upload_discard(sid: str) -> dict:
        return {"ok": True, "left": _up(upman.discard, sid)}

    # ------------------------------------------------------------------ 정적

    @app.middleware("http")
    async def no_cache_web(request, call_next):
        # StaticFiles 는 Cache-Control 없이 ETag·Last-Modified 만 보낸다. 그러면 브라우저가
        # 휴리스틱으로 app.js 를 '신선하다'고 보고 서버에 묻지 않아, UI 를 고친 뒤 서버를
        # 재시작해도 옛 코드가 돌 수 있다. no-cache 는 매번 ETag 로 확인만 하니(304) 비용이 없다.
        response = await call_next(request)
        if response.status_code >= 400:
            # 오류 응답은 브라우저가 기억하지 않게. 크롬은 캐시 헤더가 없는 410 을 **기한 없이** 캐시한다 —
            # 파일이 잠깐 없을 때 받은 '원본 파일이 사라졌습니다'(410)가 파일이 돌아온 뒤에도 그 썸네일 주소에 남았다
            # (시험 서버에서 봄: 같은 주소가 캐시로는 410, 캐시를 건너뛰어 받으면 200 — 썸네일 주소에는 ?v= 도 없다).
            response.headers.setdefault("Cache-Control", "no-store")
        if not request.url.path.startswith("/api/"):
            response.headers.setdefault("Cache-Control", "no-cache")
        return response

    app.mount("/", StaticFiles(directory=WEB_DIR, html=True), name="web")
    if guard:
        app.add_middleware(_RequestGuard, bind_host=bind_host or str(cfg.get("server.host", "127.0.0.1")))
    return app


def create_multi_app(projects: list, *, bind_host: str | None = None) -> FastAPI:
    """프로젝트마다 앱을 만들어 `/p/<name>` 에 붙인다 (검수 UI 상단 탭, 2026-09-21).

    앱이 통째로 따로라 Store·작업큐·SAM 이 섞이지 않는다. GPU 는 하나뿐이므로 학습·추론만
    `jobs._claim_gpu` 로 프로젝트를 가로질러 막는다. 다른 사이트에서 부르기 막기(_RequestGuard)는 바깥 앱에 한 번 건다.
    """
    from fastapi.responses import RedirectResponse

    root = FastAPI(title="Local Auto Labeling", docs_url=None)
    root.add_middleware(_RequestGuard,
                        bind_host=bind_host or str(projects[0].cfg.get("server.host", "127.0.0.1")))
    # 프로젝트 앱(create_app)과 같은 처리기 — 바깥 앱의 주소(새 프로젝트·클래스 읽기)에도 본문의 NaN 이 500 대신 422 로, SQLite 범위
    # 밖 정수가 400 으로 나간다(4차 리뷰: 바깥 앱에는 걸려 있지 않았다)
    root.add_exception_handler(RequestValidationError, _validation_error)
    root.add_exception_handler(OverflowError, _sqlite_overflow)

    from . import classmap as _classmap, projects as _projects

    projects = list(projects)         # 새 프로젝트를 만들면 여기에 더한다(탭 목록)
    # 손상돼 띄우지 않은 프로젝트도 이름·학습 폴더·WSL 이름·데이터 폴더는 그대로 그것의 것이다 — 새 프로젝트가 겹쳐 가져가면 고친 뒤
    # 다시 켤 때 서로 덮는다. 그래서 겹침 검사(`create_project` 의 `name_taken`)는 띄운 것이 아니라 이 목록 전부를 본다.
    known = list(projects)

    @root.get("/api/projects")
    def list_projects() -> dict:
        return {
            "projects": [
                {"name": p.name, "title": p.title, "base": f"/p/{p.name}/"} for p in projects
            ],
            "can_create": True,       # `--config` 로 하나만 띄운 서버에는 이 주소가 없다 — 화면은 '새 프로젝트' 를 감춘다
        }

    # ── 새 프로젝트 (시작 모델에서 클래스 가져오기, projects.create_project·classmap.py) ──
    @root.get("/api/projects/weights")
    def project_weights() -> dict:
        return {"weights": _projects.weight_candidates(projects)}

    @root.post("/api/projects/inspect")
    def project_inspect(payload: WeightsIn) -> dict:
        """고른 가중치의 클래스(model.names) — 파일 이름으로 짐작하지 않고 체크포인트에서 읽는다."""
        try:
            path = _projects.weights_path(payload.path)
            # 만들기가 견주는 지문 — 읽기 앞뒤로 재어 읽은 클래스가 이 지문의 파일 것이다(3차 리뷰 P1-03 · 4차 리뷰). 시험은
            # read_model_info 를 가짜로 바꾼다(모델 없이 — 부를 때 찾으니 바꾼 것이 쓰인다)
            info, sha = _projects.info_and_sha(path, _classmap.read_model_info, strict=True)
        except _projects.WeightsChanged as exc:
            return weights_changed_reply(exc)
        except FileNotFoundError as exc:
            raise HTTPException(404, str(exc)) from exc
        except ValueError as exc:
            raise HTTPException(400, str(exc)) from exc
        except OSError as exc:
            raise HTTPException(400, f"시작 모델을 읽지 못했습니다({exc})") from exc
        return {"path": payload.path.strip().strip('"').strip("'").strip(), "file": path.name, "sha256": sha,
                "size": path.stat().st_size, "task": info["task"], "arch": info["arch"], "nc": info["nc"],
                "names": [{"id": i, "name": n} for i, n in sorted(info["names"].items())]}

    @root.post("/api/projects")
    def project_create(payload: ProjectIn) -> dict:
        try:
            p, summary = _projects.create_project(
                name=payload.name, title=payload.title, weights=payload.weights,
                picks=[c.model_dump() for c in payload.classes], template=projects[0].cfg, projects=known,
                expect_sha256=payload.sha256)
        except _projects.WeightsChanged as exc:
            return weights_changed_reply(exc)
        except (FileExistsError, FolderBusy) as exc:     # FolderBusy — 목록 파일을 다른 프로그램이 쓰는 중
            raise HTTPException(409, str(exc)) from exc
        except FileNotFoundError as exc:
            raise HTTPException(404, str(exc)) from exc
        except ValueError as exc:
            raise HTTPException(400, str(exc)) from exc
        except OSError as exc:               # 잠금을 지원하지 않는 디스크(folder_lock)·쓰기 실패 — 까닭을 담아
            raise HTTPException(500, f"만들지 못했습니다: {exc}") from exc
        # 이제부터 이 이름·폴더는 그 프로젝트의 것이다(목록 파일에 적었다) — 띄우지 못해도 겹침 검사에 남긴다
        known.append(p)
        # 서버를 다시 켜지 않고 붙인다 — 앱이 따로라 다른 프로젝트의 Store·작업은 그대로다
        try:
            app = create_app(p.cfg, label=p.title, guard=False)
        except Exception as exc:
            # 만든 것(설정·폴더·목록 줄)은 지우지 않는다 — 소유가 분명해도 지우기보다 알린다(4차 리뷰: 전에는 처리 안 된 500 이라
            # 화면은 '만들지 못했습니다' 로 읽고 같은 이름으로 다시 만들다 '이미 있습니다' 에 막혔다)
            print(f"[새 프로젝트] [경고] {p.title}: 만들어 목록에 적었지만 띄우지 못했습니다({type(exc).__name__}: {exc})")
            raise HTTPException(500, f"프로젝트 '{p.name}' 은 만들어 목록에 적었지만 이 서버에 띄우지 못했습니다({type(exc).__name__}: "
                                     f"{exc}) — 까닭을 고친 뒤 검수 서버를 다시 켜면 탭에 나옵니다. 같은 이름으로 다시 만들지 마세요") from exc
        root.mount(f"/p/{p.name}", app)
        projects.append(p)
        print(f"[새 프로젝트] {p.title}: /p/{p.name}/ ({summary['config']}) — 클래스 {len(summary['classes'])}개, "
              f"시작 가중치 {summary['base']}")
        return {**summary, "base_url": f"/p/{p.name}/"}

    @root.get("/")
    def home() -> RedirectResponse:
        return RedirectResponse(f"/p/{projects[0].name}/")

    # 열지 않는 DB(integrity.RefusedDB — 앱 밖에서 쓴 꼴의 줄이 든 손상 DB, 더 새 프로그램이 만든 DB)인 프로젝트는 빼고 나머지를
    # 띄운다 — 한 프로젝트 때문에 다른 프로젝트까지 검수를 못 하게 하지 않는다(도구들과 같은 부모 예외로 잡는다). 모두 그러면 처음
    # 것의 글로 멈춘다(cli 가 '오류:' 로 알린다). 뺀 프로젝트의 이름·폴더는 위 `known` 이 계속 지킨다.
    from .integrity import RefusedDB
    apps, refused = [], []
    for p in projects:
        try:
            apps.append((p, create_app(p.cfg, label=p.title, guard=False)))
        except RefusedDB as exc:
            refused.append(exc)
            print(f"[경고] 프로젝트 '{p.title}' ({p.name}) 는 띄우지 않았습니다 — {exc}")
    if not apps:
        raise refused[0]
    projects[:] = [p for p, _app in apps]
    root.state.projects = projects    # 띄운 프로젝트(cli 의 안내가 이 목록을 찍는다)
    for p, app in apps:
        root.mount(f"/p/{p.name}", app)
    return root


# 작업 이름 (화면 app.js watchJob 의 표와 같다) — 다른 작업 때문에 막을 때 알리는 데 쓴다
_JOB_NAMES = {"scan": "폴더 스캔", "predict": "자동 라벨링", "train": "학습", "resume": "이어서 학습", "train_wsl": "WSL 학습",
              "resume_wsl": "WSL 이어하기", "tidy": "정리", "purge": "휴지통 비우기", "export": "내보내기",
              "camera_rename": "카메라 키 바꾸기", "camera_move": "카메라 옮기기"}


def _start(jobs: JobManager, kind: str, work, scope: str = "") -> dict:
    try:
        job = jobs.start(kind, work, scope)
    except RuntimeError as exc:
        # 이미 다른 작업이 도는 중. 프런트에서 토스트로 그대로 보여준다.
        raise HTTPException(409, str(exc)) from exc
    return job.to_dict()
