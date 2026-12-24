"""검수 UI 상단 탭에 뜨는 프로젝트(데이터셋) 목록과, 검수 UI 에서 새 프로젝트 만들기.

프로젝트 하나 = config 파일 하나다. 데이터 폴더·DB·가중치·학습 결과 폴더가 전부
config 로 갈리므로 여기서는 '어떤 config 를 어떤 이름으로
띄울지'만 정한다. 서버는 프로젝트마다 `create_app(cfg)` 를 만들어 `/p/<name>` 에 붙인다
— 앱이 통째로 따로라 Store·작업큐·SAM 이 섞이지 않는다.

**서버 하나에 '현재 프로젝트' 를 두고 전환하는 방식은 쓰지 않았다.** 검수 UI 는 박스를
0.6초 뒤 자동 저장하므로, 브라우저 탭 두 개를 열어 두면 엉뚱한 프로젝트에 저장될 수 있다.

`projects.yaml` 이 없으면 `config.yaml` 하나짜리 목록으로 돈다(예전과 같은 동작).

**검수 UI 에서 만든 프로젝트 (`create_project`, 서버의 `POST /api/projects`).** 시작 모델(Ultralytics 검출 가중치)의
`model.names` 에서 클래스를 골라(이름을 바꾸거나 합치거나, 모델에 없는 클래스를 더해) 프로젝트를 만들고, 그 가중치로 곧바로
자동 라벨링할 수 있게 한다. 모델 출력 번호와 프로젝트 클래스 번호를 잇는 규칙은 classmap.py 머리말.
- **목록은 `projects.yaml` 이 아니라 그 옆 `data/projects_added.yaml` 에 덧붙인다** — projects.yaml 은 사람이 주석을 달아 쓰는
  파일이고 이 저장소에서는 git 이 담는다(공개 저장소 — 사람이 적은 프로젝트 제목이 커밋에 들어가면 안 된다). `data/` 는 git 밖이다.
  읽을 때는 projects.yaml 뒤에 이어 붙이고, 이름이 겹치면 projects.yaml 쪽을 쓴다.
- 만든 프로젝트의 자리: 설정 `data/<이름>/project.yaml`(데이터와 함께 — git 밖), 데이터 `data/<이름>/…`(DB·미라벨·정리·학습 세트·
  카메라 등록), 학습 결과 가중치 `models/<이름>/best.pt`, 학습 폴더 `runs/<이름>*`, WSL 데이터셋 `~/datasets/<이름>`. 설정은 첫
  프로젝트의 설정을 본떠(학습·추론 값 그대로) 이 자리들과 `classes`·`class_map`·`model.base` 만 바꿔 쓴다 — 주석은 옮기지 않는다.
  **서버를 켤 때 읽은 첫 프로젝트의 설정(`projects[0].cfg`)을 옮겨 적는다** — 서버를 켠 뒤 config.yaml 을 고쳤으면 서버를 다시 켠
  뒤에 만들어야 고친 값이 들어가고, 나중에 config.yaml 을 바꿔도 만든 프로젝트에는 닿지 않는다(2026-12-03 의 predict.max_det
  100 → 300 처럼. 그 전에 만든 project.yaml 을 불러올 때 맞추지는 않았다 — 사람이 일부러 적은 값과 가릴 수 없다).
- 시작 가중치가 사용자 데이터의 `weights/`(사전학습 가중치 모음 — 학습이 덮지 않는다) 안이면 그 자리를 그대로 적고, 밖이면
  (다른 프로젝트의 best.pt 처럼 학습이 끝날 때마다 바뀌는 파일, 사용자가 받은 파일) `models/<이름>/start.pt` 로 복사해 그것을
  적는다 — 나중에 원본이 바뀌거나 옮겨져도 '만들 때 고른 그 모델' 로 시작한다. 원래 경로·sha256 은 설정의 `project:` 에 남긴다.
- 학습 전에는 `Config.active_weights` 가 `model.base`(= 시작 가중치)를 쓰므로, 만든 직후의 자동 라벨링이 그 모델로 돈다.
"""

from __future__ import annotations

import copy
import hashlib
import os
import re
import shutil
import stat
import threading
import time
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Callable, Iterable

import yaml

from . import config as _config
from . import classmap as _classmap
from .classmap import plan_classes
from .config import WSL_DEFAULT_DATASET as DEFAULT_WSL_DATASET, WSL_DEFAULT_NAME as DEFAULT_WSL_NAME, Config, resolve
# wsl_train 은 여기서 불러 오지 않는다 — 서버가 켜질 때 이 모듈을 불러 WSL 모듈까지 올라왔다(P3, 루트 CLAUDE.md 'wsl_train 을 맨
# 위에서 import 하지 말 것')

PROJECTS_YAML = "projects.yaml"
ADDED_YAML = Path("data") / "projects_added.yaml"   # projects.yaml 옆(사용자 데이터 기준) — 머리말
PROJECT_CONFIG = "project.yaml"                    # data/<이름>/ 안의 설정 파일 이름
_NAME = re.compile(r"^[a-z0-9][a-z0-9_-]*$")     # 주소에 들어가므로 좁게 받는다
NAME_MAX = 40
TITLE_MAX = 60
# 새 프로젝트 이름으로 받지 않는 것 — 첫 프로젝트의 학습 폴더(runs/train*)와 겹친다
RESERVED = frozenset({"train", "runs", "models", "weights", "data", "export", "p", "api"})
# Windows 가 장치 이름으로 쓰는 이름 — 이 이름의 폴더(data/<이름>·models/<이름>)는 Windows 에서 만들 수 없다(이름에 점이 없으니 통째로만
# 본다, 4차 리뷰). 화면 `NP_WIN_DEVICE_RE` 와 같은 글자(tests/test_js_project.py)
WIN_DEVICE = re.compile(r"^(con|prn|aux|nul|com[0-9]|lpt[0-9])$")

_create_lock = threading.Lock()


@dataclass
class Project:
    name: str            # 주소에 쓰는 이름 (/p/<name>/)
    title: str           # 탭에 보이는 이름
    config_path: Path
    cfg: Config


def _read_list(path: Path, out: list[Project], seen: set[str]) -> None:
    raw = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    items = raw.get("projects") if isinstance(raw, dict) else None
    if items is not None and not isinstance(items, list):
        # `projects: 42` 처럼 목록이 아니면 그 파일을 건너뛴다 — 전에는 TypeError 로 서버가 켜지지 않았다(2026-12-19 3차 리뷰 P3-01)
        print(f"[{path.name}] projects 는 항목의 목록이어야 합니다({type(items).__name__}). 이 파일을 건너뜁니다.")
        return
    for item in items or []:
        if not isinstance(item, dict):
            print(f"[{path.name}] 항목 {item!r} 은 name·title·config 를 가진 사전이어야 합니다. 건너뜁니다.")
            continue
        name = str(item.get("name", "")).strip()
        cfg_rel = str(item.get("config", "")).strip()
        if not _NAME.match(name):
            print(f"[{path.name}] 이름 '{name}' 은 영소문자·숫자·_- 만 됩니다. 건너뜁니다.")
            continue
        if name in seen:
            print(f"[{path.name}] 이름 '{name}' 이 중복입니다. 뒤의 것을 건너뜁니다.")
            continue
        cfg_path = resolve(cfg_rel)
        if not cfg_rel or not cfg_path.exists():
            print(f"[{path.name}] '{name}' 의 설정 파일 {cfg_rel or '(없음)'} 을 찾지 못해 건너뜁니다.")
            continue
        seen.add(name)
        out.append(Project(name, str(item.get("title") or name), cfg_path, Config.load(cfg_path)))


def added_path(projects_yaml: Path) -> Path:
    """검수 UI 로 만든 프로젝트 목록 — projects.yaml 이 있는(있을) 폴더의 data/projects_added.yaml."""
    return projects_yaml.parent / ADDED_YAML


def load_projects(path: str | Path | None = None) -> list[Project]:
    """projects.yaml 을 읽어 프로젝트 목록을 만든다. 없으면 config.yaml 하나만. 그 뒤에 검수 UI 로 만든 프로젝트를 붙인다.

    config 파일이 없는 항목은 **건너뛰고 경고만 낸다** — 프로젝트 하나를 아직 안 만들었다고
    검수 UI 전체가 안 뜨면 곤란하다.
    """
    p = resolve(path or PROJECTS_YAML)
    out: list[Project] = []
    seen: set[str] = set()
    if not p.exists():
        cfg_path = resolve("config.yaml")
        out.append(Project("visible", "가시광", cfg_path, Config.load(cfg_path)))
        seen.add("visible")
    else:
        _read_list(p, out, seen)
    added = added_path(p)
    if added.exists():
        try:
            _read_list(added, out, seen)
        # 만든 프로젝트 목록이 깨져도 원래 프로젝트는 떠야 한다 — UTF-8 이 깨진 파일도(2026-12-18 Gemini 리뷰 — 전에는 서버가 안 떴다)
        except (OSError, UnicodeDecodeError, yaml.YAMLError) as exc:
            print(f"[{added.name}] 읽지 못해 건너뜁니다 — {exc}")

    if not out:
        raise RuntimeError(f"{p} 에서 쓸 수 있는 프로젝트를 하나도 찾지 못했습니다.")
    return out


# ───────────────────────────── 새 프로젝트 ─────────────────────────────

def _rel_to_root(p: Path) -> str | None:
    """사용자 데이터 폴더 안이면 '/' 로 이은 상대경로, 밖이면 None."""
    try:
        return p.resolve().relative_to(_config.ROOT.resolve()).as_posix()
    except ValueError:
        return None


def weights_path(text: str) -> Path:
    """사람이 적은 가중치 경로 — 따옴표(탐색기의 '경로로 복사')를 떼고, 상대경로는 사용자 데이터 기준.

    이름만 적었고 그 자리에 없으면 `config.pretrained_path` 와 같이 `weights/<이름>` 도 본다(폴더까지 적은 경로는 그 자리만) — 설정의 `model.base` 를
    `yolo26s.pt` 처럼 이름만 적은 프로젝트는 `cfg.base_weights` 가 그렇게 찾아 '있다' 고 알리는데(`GET /api/model`), 화면이 그 글자를
    그대로 미리 보기로 보내면 여기서는 못 찾아 '시작 모델 바꾸기' 를 열자마자 404 였다. 두 곳이 같은 파일을 가리키게 한다."""
    s = str(text or "").strip().strip('"').strip("'").strip()
    if not s:
        raise ValueError("가중치 파일 경로가 비어 있습니다")
    p = resolve(Path(s).expanduser())
    if not p.exists():
        alt = Path(_config.pretrained_path(s))
        if alt.is_absolute() and alt.is_file():
            return alt
    return p


def shown_path(p: Path) -> str:
    """화면에 돌려주는 가중치 경로 — 사용자 데이터 안이면 '/' 로 이은 상대경로(`_rel_to_root`), 밖이면 그 Path 의 글 그대로.

    `plan_change` 가 답하는 path(`rel or str(src)`)와 같은 식이다. 가중치 목록(`weight_candidates`)과 지금 시작 모델(`start_model_path`
    — `GET /api/model` 의 base_path)도 이것으로 적어, 시작 모델 창이 같은 파일을 같은 글로 받는다 — 창은 '지금 시작 모델을 다시 읽은
    것' 을 경로 글자로 알아본다(web/project.js 의 MC.filled)."""
    return _rel_to_root(p) or str(p)


def start_model_path(cfg: Config) -> str:
    """지금 시작 모델(서버가 쓰는 파일 — `cfg.base_weights`, 설정에 model.base 가 없으면 기본 yolo26s.pt)을 `shown_path` 의 글로. 파일이
    없으면 ''(`GET /api/model` 의 base_exists 와 같은 확인).

    `GET /api/model` 의 base 는 설정에 적힌 글 그대로라(이름만 적은 `yolo26m.pt`·없으면 빈 글) 읽기의 답 path·가중치 목록의 글
    (`weights/…`)과 다를 수 있다. 전에는 창이 서버의 글을 코드의 첫 읽기가 끝나야 알아, 그 전에(또는 그 읽기가 실패한 뒤) 목록에서 같은
    파일을 고르면 사람이 고른 모델이 되었다 — 바꾸는 동안 다시 연 창이면 바꾸기가 끝날 때 옛 시작 모델로 되돌리는 '바꾸기' 를
    켰다."""
    src = resolve(cfg.base_weights)
    return shown_path(src) if src.is_file() else ""


_NOT_DETECT = ("sam", "mobile_sam", "fastsam")      # weights/ 의 SAM 가중치 — 검출 모델이 아니다(이름으로 목록에서만 뺀다)


def weight_candidates(projects: Iterable[Project], limit: int = 200) -> list[dict]:
    """고를 만한 가중치 — 사용자 데이터의 weights/(사전학습)·models/(학습한 것, 두 단계 아래까지)와 프로젝트마다 쓰는 가중치.

    목록에서는 파일을 열지 않는다(클래스는 고른 뒤 `read_model_info` 로 읽는다). 여기 없는 파일은 화면에서 경로를 적는다.
    설정의 model.weights 가 경로가 아닌 프로젝트(손으로 고친 숫자 등)는 그 운영 가중치만 빼고 나머지를 보인다 — 전에는 그 하나 때문에
    목록 전체가 500 이라, 멀쩡한 프로젝트에서 연 '새 프로젝트' 창도 가중치를 못 받았다(서버를 켤 때
    그 프로젝트를 알린다).
    weights/·models/ 밖의 사용처 가중치는 설정의 글을 사용자 데이터 기준 경로로 만든 그대로(resolve 하지 않는다 — '..' 가 남는다)
    `shown_path` 로 적는다 — 읽기의 답 path·`GET /api/model` 의 base_path 와 같은 글이다. `os.path.normcase` 한 키는 견주기에만 쓴다.
    같은 파일을 여러 사용처가 다른 글로 적었으면 처음 본 글이고 '시작' 을 먼저 보니, 운영 가중치가 시작 모델을 다른 글로 적어도 목록은
    시작의 글이다. 전에는 그 키로 경로를 만들어, 사용자 데이터 밖의 파일을 Windows 에서 소문자로 적었다. 그 글이 읽기의 답 path·
    `GET /api/model` 의 base_path 와 달라 시작 모델 창이 목록에서 고른 지금 시작 모델을 사람이 고른 모델로 쳤다(바꾸는 동안 다시 연 창이면 바꾸기가 끝날 때 옛 시작 모델로 되돌리는 '바꾸기' 를 켰다).
    """
    root = _config.ROOT
    uses: dict[str, list[str]] = {}
    spelled: dict[str, Path] = {}          # 견주는 키 → 설정에 적힌 그대로의 경로(처음 본 것 — 목록에 적는다)
    for pr in projects:
        mine = [("시작", pr.cfg.base_weights)]
        try:
            mine.append(("운영", str(pr.cfg.weights)))
        except TypeError:
            pass
        for what, w in mine:
            p = resolve(w)
            if p.is_file():
                key = os.path.normcase(str(p.resolve()))
                uses.setdefault(key, []).append(f"{pr.title} {what}")
                spelled.setdefault(key, p)
    found: list[Path] = []
    for folder, depth in ((root / "weights", 1), (root / "models", 3)):
        if folder.is_dir():
            for p in sorted(folder.rglob("*.pt")):
                if len(p.relative_to(folder).parts) <= depth and not p.name.lower().startswith(_NOT_DETECT):
                    found.append(p)
    for key in uses:
        if not any(os.path.normcase(str(f.resolve())) == key for f in found):
            found.append(spelled[key])
    out = []
    seen: set[str] = set()
    for p in found[:limit]:
        key = os.path.normcase(str(p.resolve()))
        if key in seen:
            continue
        seen.add(key)
        st = p.stat()
        out.append({"path": shown_path(p), "size": st.st_size,
                    "mtime": datetime.fromtimestamp(st.st_mtime).isoformat(timespec="minutes"),
                    "uses": uses.get(key, [])})
    return out


def _sha256(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def _copy_bytes(src: Path, dst: Path) -> None:
    """시작 가중치를 내용만 복사한다(`shutil.copyfile` — 권한·속성·플래그·시각은 옮기지 않는다). `shutil.copy2` 는 원본의 읽기
    전용(Windows 속성)·macOS 의 잠금 플래그(Finder '잠금' = uchg)까지 옮겨, 사본을 지우지도 바꿔 끼우지도 못해 실패한 바꾸기·
    만들기가 치우지 못한 수백 MB 사본이 남았다(2026-12-04 B1 검증 — 읽기 전용, 8c34aa0 검증 A5 — macOS 플래그는 쓰기를 더해도
    안 풀린다). 사본은 늘 이 앱이 만든 쓸 수 있는 파일이다."""
    shutil.copyfile(src, dst)


def _unlink_quiet(path: Path) -> bool:
    """지운다(없으면 그대로) — Windows 의 읽기 전용 파일은 쓰기를 더한 뒤 한 번 더. 못 지우면 거짓."""
    try:
        path.unlink(missing_ok=True)
        return True
    except PermissionError:
        try:
            os.chmod(path, stat.S_IREAD | stat.S_IWRITE)
            path.unlink(missing_ok=True)
            return True
        except OSError:
            return False
    except OSError:
        return False


def _taken(projects: Iterable[Project]) -> dict[str, str]:
    """다른 프로젝트가 이미 쓰는 이름 → 무엇으로 쓰는지(학습 폴더·WSL 이름·데이터 폴더)."""
    out: dict[str, str] = {}
    for pr in projects:
        out.setdefault(pr.name, f"프로젝트 '{pr.title}' 의 이름")
        run = str(pr.cfg.get("train.overrides.name") or "train")
        out.setdefault(run, f"프로젝트 '{pr.title}' 의 학습 폴더(runs/{run})")
        # 적지 않았으면 WSL 학습이 쓰는 기본값이 그 프로젝트의 것이다(wsl_train.WslSettings.from_cfg)
        wsl = str(pr.cfg.get("wsl.name") or DEFAULT_WSL_NAME)
        if wsl:
            out.setdefault(wsl, f"프로젝트 '{pr.title}' 의 WSL 학습 이름")
        ds = str(pr.cfg.get("wsl.dataset") or DEFAULT_WSL_DATASET).rstrip("/").rsplit("/", 1)[-1]
        if ds:
            out.setdefault(ds, f"프로젝트 '{pr.title}' 의 WSL 데이터셋(~/datasets/{ds})")
        out.setdefault(pr.cfg.db.parent.name, f"프로젝트 '{pr.title}' 의 데이터 폴더")
    return out


def name_form_problem(name: str) -> str | None:
    """새 프로젝트 이름의 꼴이 틀렸으면 그 이유."""
    if not _NAME.match(name or ""):
        return "이름은 영소문자·숫자로 시작하고 영소문자·숫자·_·- 만 됩니다(주소 /p/<이름>/ 에 들어갑니다)"
    if len(name) > NAME_MAX:
        return f"이름이 {NAME_MAX}자를 넘습니다"
    if name in RESERVED:
        return f"'{name}' 은 쓸 수 없는 이름입니다(학습·데이터 폴더 이름과 겹칩니다)"
    if WIN_DEVICE.match(name):
        return f"'{name}' 은 Windows 가 장치 이름으로 쓰는 이름이라 폴더를 만들 수 없습니다 — 다른 이름을 쓰세요"
    return None


def name_taken(name: str, projects: Iterable[Project]) -> str | None:
    """다른 프로젝트가 쓰거나 폴더가 이미 있으면 그 이유."""
    why = _taken(projects).get(name)
    if why:
        return f"'{name}' 은 이미 {why}입니다"
    root = _config.ROOT
    for d in (root / "data" / name, root / "models" / name):
        if d.exists():
            return f"폴더 {d} 가 이미 있습니다 — 다른 이름을 쓰거나 그 폴더를 먼저 치우세요"
    return None


def project_config(template: Config, *, name: str, title: str, base: str, classes: list[str],
                   aliases: dict[str, str], record: dict) -> dict:
    """새 프로젝트의 설정 — 첫 프로젝트의 설정을 본떠 자리·클래스·시작 모델만 바꾼다(머리말)."""
    raw = copy.deepcopy(template.raw)
    d = f"data/{name}"
    raw["data"] = {
        # 시드는 없다 — 본뜬 설정의 seed_coco 를 그대로 두면 그 프로젝트의 정답이 이 프로젝트에 승인으로 들어온다
        "seed_images": f"{d}/seed/images",
        "seed_labels": f"{d}/seed/labels",
        "unlabeled": f"{d}/unlabeled",
        "cameras": f"{d}/cameras.yaml",
        "labeled": f"{d}/labeled",
        "dataset": f"{d}/dataset",
        "db": f"{d}/labeling.db",
        "allow_duplicates": bool(template.get("data.allow_duplicates", False)),
    }
    raw["classes"] = list(classes)
    raw.pop("class_map", None)
    if aliases:
        raw["class_map"] = dict(aliases)
    model = dict(raw.get("model") or {})
    model["base"] = base
    model["weights"] = f"models/{name}/best.pt"
    raw["model"] = model
    train = dict(raw.get("train") or {})
    overrides = dict(train.get("overrides") or {})
    overrides["name"] = name
    train["overrides"] = overrides
    raw["train"] = train
    # WSL 데이터셋·실행 이름은 본뜬 설정에 wsl 이 없어도 늘 이 프로젝트의 것으로 적는다(다른 값 — enabled 등 — 은 그대로).
    # 전에는 wsl 이 없는 설정을 본뜨면 아무것도 안 적어, 새 프로젝트 둘이 다 기본값(~/datasets/visible·visible)으로 같은 자리를
    # --delete 동기화로 덮었다(GPT-6.2 Astra 리뷰).
    wsl = dict(raw["wsl"]) if isinstance(raw.get("wsl"), dict) else {}
    wsl["dataset"] = f"~/datasets/{name}"
    wsl["name"] = name
    raw["wsl"] = wsl
    raw["project"] = {"title": title, **record}
    return raw


_CONFIG_LEGEND = """\
#   classes   순서 = 프로젝트 클래스 번호(박스가 이 번호를 든다). 뒤에만 붙일 것.
#   class_map 모델 클래스 이름 → 프로젝트 클래스 이름 — 시작 모델에서 이름을 바꿔 가져온 것만(이름이 같은 것은 저절로 이어진다).
#             모델 출력 번호는 적지 않는다 — 가중치를 바꾸면 그 모델의 names 로 다시 잇는다(src/autolabel/classmap.py).
"""
_CONFIG_HEAD = """\
# 검수 UI '새 프로젝트' 로 만든 설정 ({when}). 첫 프로젝트의 설정({template})을 본떠 데이터·가중치 자리와
# classes·class_map·model.base 만 바꿨다(src/autolabel/projects.py 머리말 — 주석은 옮기지 않았다).
""" + _CONFIG_LEGEND
_CONFIG_HEAD_CHANGED = """\
# 검수 UI '새 프로젝트' 로 만든 설정 ({created}). '모델 → 시작 모델 바꾸기' 로 {when} 에 다시 썼다 — 이 파일은 그때마다
# 통째로 다시 쓰므로 손으로 단 주석은 남지 않는다(src/autolabel/projects.py 의 change_model).
""" + _CONFIG_LEGEND


def _write_bytes(path: Path, data: bytes) -> None:
    """임시 파일에 쓰고 바꿔 끼운다 — 못 쓰면 임시 파일을 지우고 예외를 그대로 낸다(2026-12-04 리뷰: 전에는 `.tmp` 가 남았다)."""
    tmp = path.with_name(path.name + ".tmp")
    try:
        tmp.write_bytes(data)
        os.replace(tmp, path)
    except BaseException:
        try:
            tmp.unlink(missing_ok=True)
        except OSError:
            pass
        raise


def _write_text(path: Path, text: str) -> None:
    _write_bytes(path, text.encode("utf-8"))        # 줄끝은 글 그대로(\n) — newline="\n" 으로 쓰던 것과 같은 바이트


# 목록 파일을 다른 프로세스가 쓰는 동안 기다리는 시간 — 읽고 한 줄 더해 쓰는 데 1초도 안 걸린다
REGISTER_WAIT_S = 10.0


def _register(added: Path, name: str, title: str, cfg_rel: str) -> None:
    """목록 파일(`data/projects_added.yaml`)에 한 줄을 더한다 — 읽고 더하고 쓰는 동안 옆 `<이름>.lock` 의 OS 잠금을 쥔다(2026-12-19 3차
    리뷰 P2-08: 서버 둘·서버와 명령줄이 동시에 만들면 둘 다 옛 목록을 읽고 제 줄만 더해 써서 먼저 쓴 쪽의 줄이 사라졌다 — 그 앞 리뷰에서
    '한 서버 안의 잠금으로 충분하다' 고 넘긴 것은 틀렸다). 다른 쪽이 쥐었으면 `REGISTER_WAIT_S` 까지 기다리고, 그래도 못 쥐면 FolderBusy."""
    from .folder_lock import FolderBusy, hold

    added.parent.mkdir(parents=True, exist_ok=True)
    lock = added.with_name(added.name + ".lock")
    deadline = time.monotonic() + REGISTER_WAIT_S
    while True:
        try:
            with hold(lock, f"다른 프로그램이 프로젝트 목록 {added} 를 쓰는 중입니다 — 아무것도 만들지 않았습니다. 잠시 뒤 다시 만드세요."):
                _register_locked(added, name, title, cfg_rel)
            return
        except FolderBusy:
            if time.monotonic() >= deadline:
                raise
            time.sleep(0.05)


def _register_locked(added: Path, name: str, title: str, cfg_rel: str) -> None:
    items: list = []
    if added.exists():
        # 못 읽는 목록을 새 줄 하나로 덮지 않는다(남이 만든 프로젝트의 줄이 사라진다) — 고칠 파일을 말하고 멈춘다(서버 400, 만들던 폴더는
        # create_project 가 치운다 — 2026-12-18 Gemini 리뷰)
        try:
            raw = yaml.safe_load(added.read_text(encoding="utf-8")) or {}
        except (UnicodeDecodeError, yaml.YAMLError) as exc:
            raise ValueError(f"{added} 를 읽지 못해 새 프로젝트를 목록에 넣지 않았습니다 — 그 파일을 고치거나 옮긴 뒤 다시 만드세요 "
                             f"({str(exc).splitlines()[0]})") from None
        # 꼴이 다른 목록(사전이 아닌 맨 위·목록이 아닌 projects)을 새 줄 하나로 덮지 않는다 — 전에는 맨 위가 목록이면 통째로 덮고,
        # `projects: 42` 면 TypeError, 글자면 글자마다 한 줄로 다시 썼다(3차 리뷰 P3-01)
        got = raw.get("projects") if isinstance(raw, dict) else None
        if (raw and not isinstance(raw, dict)) or (got is not None and not isinstance(got, list)):
            raise ValueError(f"{added} 의 꼴이 프로젝트 목록(projects: [ … ])이 아니라 새 프로젝트를 목록에 넣지 않았습니다 — 그 파일을 "
                             "고치거나 옮긴 뒤 다시 만드세요")
        items = list(got or [])
    # 같은 이름의 옛 줄은 뺀다 — 폴더를 손으로 지워 탭에서 빠진(설정이 없어 건너뛰는) 프로젝트를 같은
    # 이름으로 다시 만들면 줄이 둘이 되고, 읽을 때는 앞의 옛 줄(옛 제목)이 이겼다
    items = [it for it in items if not (isinstance(it, dict) and str(it.get("name") or "") == name)]
    items.append({"name": name, "title": title, "config": cfg_rel})
    head = ("# 검수 UI '새 프로젝트' 로 만든 프로젝트 목록 (src/autolabel/projects.py). projects.yaml 뒤에 탭으로 붙는다.\n"
            "# 항목을 지우면 탭에서만 빠진다 — 데이터 폴더(data/<이름>/)·가중치(models/<이름>/)는 그대로 남는다.\n")
    _write_text(added, head + yaml.safe_dump({"projects": items}, allow_unicode=True, sort_keys=False))


def create_project(*, name: str, title: str, weights: str, picks: list[dict], template: Config,
                   projects: list[Project], projects_yaml: Path | None = None,
                   read_info: Callable[[Path], dict] | None = None,
                   expect_sha256: str | None = None) -> tuple[Project, dict]:
    """새 프로젝트를 만들고 목록 파일에 덧붙인다. (프로젝트, 요약) — 요약은 화면에 보일 것(클래스·별칭·시작 가중치).

    picks 는 `classmap.plan_classes` 의 그것(프로젝트 순서대로 `{name, model}`). 틀린 값은 ValueError, 이미 있는 이름·폴더는
    FileExistsError — 어느 것이든 아무것도 쓰지 않는다. 도중에 실패하면 이번에 만든 폴더를 지운다(처음에 없던 것만이다).

    expect_sha256 은 화면이 클래스를 읽을 때 받은 지문(`/api/projects/inspect` 의 sha256) — picks 의 모델 번호는 그 파일의 것이다. 지금
    파일이 다르거나, 클래스를 읽는 사이·복사하는 사이 바뀌었으면 WeightsChanged(3차 리뷰 P1-03 — 전에는 읽은 뒤 바뀐 파일의 번호로
    만들었다). None 이면(지문을 안 싣는 옛 화면·도구) 읽기·복사 사이의 변화만 본다.
    """
    name = str(name or "").strip()
    title = str(title or "").strip() or name
    if len(title) > TITLE_MAX or any(ord(c) < 32 for c in title):
        raise ValueError(f"제목은 {TITLE_MAX}자 안쪽 한 줄로 적으세요")
    why = name_form_problem(name)
    if why:
        raise ValueError(why)
    src = weights_path(weights)
    with _create_lock:
        why = name_taken(name, projects)
        if why:
            raise FileExistsError(why)
        try:
            sha = _sha256(src)
        except FileNotFoundError:
            raise
        except OSError as exc:
            raise ValueError(f"시작 모델({src.name})을 읽지 못했습니다({exc})") from exc
        if expect_sha256 and sha != expect_sha256:
            forget_cached(src)                  # 화면이 받은 지문이 캐시의 옛 값일 수 있다 — 다시 읽으면 새로 잰다
            raise WeightsChanged(weights_changed_text(src))
        # 없는 파일·검출 모델이 아님 → FileNotFoundError·ValueError. 시험은 classmap.read_model_info 를 가짜로 바꾼다
        info = (read_info or _classmap.read_model_info)(src)
        classes, aliases = plan_classes(info["names"], picks)

        root = _config.ROOT
        data_dir, models_dir = root / "data" / name, root / "models" / name
        rel = _rel_to_root(src)
        in_weights = rel is not None and rel.split("/", 1)[0] == "weights"
        base = rel if in_weights else f"models/{name}/start.pt"
        # 쓸 글은 아무것도 만들기 전에 만들고 다시 읽어 본다(`_read_back` — 시작 모델 바꾸기와 같다). 모델 클래스 이름(class_map 의
        # 키)은 name_problem 을 거치지 않아, 그 이름에 U+0085 가 들면 다시 읽을 때 빈칸이 되어 그 모델 클래스의 예측이 말없이
        # 버려졌다(2026-12-04 8c34aa0 검증 A1)
        when = datetime.now().astimezone().isoformat(timespec="seconds")
        record = {"created": when, "start_weights": rel or str(src), "start_sha256": sha,
                  "start_classes": len(info["names"])}
        raw = project_config(template, name=name, title=title, base=base, classes=classes,
                             aliases=aliases, record=record)
        cfg_path = data_dir / PROJECT_CONFIG
        template_name = _rel_to_root(template.path) or template.path.name
        text = (_CONFIG_HEAD.format(when=when[:10], template=template_name)
                + yaml.safe_dump(raw, allow_unicode=True, sort_keys=False))
        _read_back(text, raw)                           # 다시 읽어 다르면 ValueError — 아무것도 만들지 않았다
        made: list[Path] = []
        try:
            data_dir.mkdir(parents=True)
            made.append(data_dir)
            if not in_weights:
                models_dir.mkdir(parents=True)
                made.append(models_dir)
                _copy_bytes(src, models_dir / "start.pt")     # 내용만 — 읽기 전용·잠금이 옮으면 아래 rmtree 가 못 치운다
            # 클래스를 읽거나 복사하는 사이 파일이 바뀌었으면 읽은 클래스와 둔 파일이 다른 모델이다 — 만들지 않는다(아래가 폴더를 치운다)
            if not _hash_is(src if in_weights else models_dir / "start.pt", sha):
                raise WeightsChanged(weights_changed_text(src))
            _write_text(cfg_path, text)
            cfg = Config.load(cfg_path)
            cfg.unlabeled.mkdir(parents=True, exist_ok=True)

            from .store import Store

            store = Store(cfg.db)
            store.set_classes(classes, drop_extra=True)
            cfg.classes_txt.write_text("\n".join(classes) + "\n", encoding="utf-8")

            _register(added_path(projects_yaml or resolve(PROJECTS_YAML)), name, title,
                      _rel_to_root(cfg_path) or str(cfg_path))
        except BaseException:
            for d in reversed(made):
                shutil.rmtree(d, ignore_errors=True)
            raise

    project = Project(name, title, cfg_path, cfg)
    summary = {
        "name": name, "title": title, "config": _rel_to_root(cfg_path) or str(cfg_path),
        "classes": classes, "class_map": aliases, "base": base,
        "copied": not in_weights, "start_weights": record["start_weights"],
    }
    return project, summary


# ───────────────────────────── 시작 모델 바꾸기 ─────────────────────────────
# 이미 있는 프로젝트의 시작 모델(model.base)과 class_map 을 검수 UI '모델 → 시작 모델 바꾸기…' 에서 바꾼다. 클래스 규칙은
# classmap.plan_model_change — 지금 클래스 번호는 그대로이고 새 클래스만 뒤에 붙는다. 박스는 손대지 않는다(모델 출력 번호를 저장하지
# 않으므로 바꿀 것이 없다). 자동 라벨링은 학습한 가중치(model.weights)가 있으면 그것이고 없으면 시작 모델이다(Config.active_weights).
# - **설정 파일을 다시 쓰는 것은 '새 프로젝트' 로 만든 `data/<이름>/project.yaml` 뿐이다**(`editable_problem`). 사람이 주석을 달아 쓰는
#   config.yaml(이 저장소에서는 git 이 담는다)은 다시 쓰면 주석이 지워지므로, 화면이 그 파일에 적을 내용(`config_snippet`)만 보인다.
# - 서버를 켠 뒤 설정 파일이 바뀌었으면(손으로 고침) 쓰지 않는다(`ConfigChanged`) — 메모리의 옛 값으로 덮지 않게.
# - 시작 가중치가 weights/ 밖이면 만들 때처럼 복사한다 — `models/<이름>/start_<sha256 12자>.pt`(같은 파일이면 다시 복사하지 않는다,
#   전의 start*.pt 는 지우지 않는다 — 그 모델로 돌아갈 수 있게). 바꾼 기록은 설정의 `project.model_history`.

class NotEditable(RuntimeError):
    """화면에서 다시 쓰지 않는 설정 파일."""


class ConfigChanged(RuntimeError):
    """서버를 켠 뒤 설정 파일이 바뀌었다."""


class ConfigWriteFailed(RuntimeError):
    """시작 모델 바꾸기의 쓰기가 실패했다 — 가중치 복사·설정 파일(다른 프로그램이 쥠·읽기 전용·디스크 꽉 참)·DB 클래스. 글이 무엇이
    바뀌었는지(대개 아무것도 — 실패한 쓰기 앞의 것은 되돌린다)를 말한다. 서버는 500 에 그 글을 싣는다."""


class WeightsChanged(RuntimeError):
    """고른 가중치 파일이 화면이 읽은(미리 보기·클래스 읽기) 뒤 바뀌었다 — 화면이 고른 모델 출력 번호(picks)가 다른 모델의 번호가 된다
    (2026-12-19 3차 리뷰 P1-03). 아무것도 만들거나 바꾸지 않았다. 서버는 409 — 다시 읽고 고르게 한다."""


def weights_changed_text(path: Path) -> str:
    return (f"시작 모델 파일({path.name})이 화면이 클래스를 읽은 뒤 바뀌었습니다 — 고른 번호가 다른 모델의 번호가 되어 아무것도 "
            "만들거나 바꾸지 않았습니다. '클래스 읽기' 로 다시 읽고 고른 뒤 하세요")


class ModelAdopts(RuntimeError):
    """시작 모델 바꾸기가 붙일 새 클래스 번호를 이미 쓰는 박스(목록 밖 번호 — 앱 밖에서 쓴 줄·이름을 잃은 클래스)가 있는데, 요청의
    adopt(사람이 미리 보기에서 확인한 {번호: 개수})가 없거나 지금 센 수와 다르다 — 아무것도 바꾸지 않았다(가중치를 복사하기 전에
    멈췄거나, 쓰기 트랜잭션이 막아 설정 파일을 옛 바이트로 되돌리고 이번에 복사한 가중치를 지운 뒤). held 는 지금 센 {번호: 개수},
    names 는 {번호: 붙일 이름}, confirmed 는 요청이 실어 온 수(없으면 None). 서버는 클래스 더하기와 같은 409(`server.adopt_reply`)로
    답한다(전에는 묻지 않고 그 박스를 새 클래스에 넘겼다)."""

    def __init__(self, held: dict[int, int], names: dict[int, str], confirmed: dict[int, int] | None):
        super().__init__("새 클래스 번호를 이미 쓰는 박스가 있습니다: "
                         + ", ".join(f"{k}번 {n}개" for k, n in sorted(held.items())))
        self.held = held
        self.names = names
        self.confirmed = confirmed


_change_lock = threading.Lock()
_info_cache: dict[tuple, dict] = {}
_info_lock = threading.Lock()                          # 캐시 사전 — 요청 스레드 여럿이 함께 고친다


def editable_problem(cfg: Config) -> str | None:
    """화면에서 이 프로젝트의 설정 파일을 다시 쓸 수 없으면 그 이유."""
    if cfg.path.name == PROJECT_CONFIG and cfg.get("project.created"):
        return None
    rel = _rel_to_root(cfg.path) or str(cfg.path)
    return (f"이 프로젝트의 설정({rel})은 사람이 주석을 달아 쓰는 파일이라 화면에서 다시 쓰지 않습니다 — 아래 내용을 그 파일에 "
            "직접 적고 서버를 다시 켜세요")


def read_info_cached(src: Path, read_info: Callable[[Path], dict] | None = None) -> dict:
    """`read_model_info` 를 파일(자리·크기·수정 시각)마다 한 번만 — 고르는 동안 미리 보기가 체크포인트를 거듭 읽지 않게."""
    fn = read_info or _classmap.read_model_info
    try:
        st = src.stat()
        key = (fn, os.path.normcase(str(src.resolve())), st.st_size, st.st_mtime_ns)
    except OSError:
        return fn(src)                                  # 없는 파일 — 읽는 쪽이 FileNotFoundError 를 낸다
    with _info_lock:
        hit = _info_cache.get(key)
    if hit is None:
        hit = fn(src)                                   # 읽기는 잠금 밖 — 느린 체크포인트가 다른 파일의 미리 보기를 막지 않게
        with _info_lock:                                # 전에는 두 스레드가 같은 첫 키를 골라 둘째가 KeyError 를 냈다
            while len(_info_cache) >= 4 and key not in _info_cache:
                _info_cache.pop(next(iter(_info_cache)))
            _info_cache[key] = hit
    return hit


_sha_cache: dict[tuple, str] = {}


def sha256_cached(src: Path) -> str:
    """가중치의 sha256 을 파일(자리·크기·수정 시각)마다 한 번만 — 미리 보기·클래스 읽기가 화면에 돌려주는 지문(3차 리뷰 P1-03). 만들기·
    바꾸기는 이것과 견주되 제 해시는 캐시 없이 다시 잰다(`_sha256`) — 크기·시각이 같은 다른 파일이어도 어긋남이 잡힌다."""
    st = src.stat()
    key = (os.path.normcase(str(src.resolve())), st.st_size, st.st_mtime_ns)
    with _info_lock:
        hit = _sha_cache.get(key)
    if hit is None:
        hit = _sha256(src)                              # 잠금 밖 — 큰 파일의 해시가 다른 미리 보기를 막지 않게
        with _info_lock:
            while len(_sha_cache) >= 8 and key not in _sha_cache:
                _sha_cache.pop(next(iter(_sha_cache)))
            _sha_cache[key] = hit
            # 지문을 새로 쟀다 — 남은 클래스 캐시가 같은 내용에서 읽은 것인지 모른다(지문 캐시가 먼저 밀려났을 수 있다). 버리면 다음
            # 읽기가 이 지문의 파일에서 다시 읽는다(Gemini 묶음 21 P2 — 옛 클래스가 새 지문과 함께 나가지 않게)
            for stale in [k for k in _info_cache if k[1] == key[0]]:
                del _info_cache[stale]
    return hit


def forget_cached(src: Path) -> None:
    """그 파일의 캐시한 지문·클래스를 버린다 — 새로 잰 해시가 캐시와 다르면 부른다(2026-12-21 Gemini 묶음 21 P2: 크기·수정 시각이
    같은 채 바뀐 파일은 캐시가 옛 지문·클래스를 계속 내, 만들기·바꾸기가 409 를 내고 화면이 다시 읽어도 같은 옛 지문을 받았다)."""
    try:
        name = os.path.normcase(str(src.resolve()))
    except (OSError, RuntimeError):
        return
    with _info_lock:
        for key in [k for k in _sha_cache if k[0] == name]:
            del _sha_cache[key]
        for key in [k for k in _info_cache if k[1] == name]:
            del _info_cache[key]


def _sha_or_none(src: Path) -> str | None:
    """미리 보기의 지문 — 못 읽으면(잠긴 파일·네트워크 드라이브) None. 미리 보기는 캐시한 클래스로 그리니 여기서 멈추지 않고, 바꾸기가
    제 해시에서 '읽지 못했습니다' 로 말한다(ConfigWriteFailed). 지문이 없는 바꾸기는 지문 견주기를 건너뛴다."""
    try:
        return sha256_cached(src)
    except OSError:
        return None


def weights_moving_text(path: Path) -> str:
    return (f"시작 모델 파일({path.name})이 클래스를 읽는 사이 바뀌었습니다(학습이 그 파일을 쓰는 중일 수 있습니다) — 잠시 뒤 "
            "'클래스 읽기' 로 다시 읽으세요")


def info_and_sha(src: Path, read: Callable[[Path], dict], *, strict: bool) -> tuple[dict, str | None]:
    """체크포인트의 정보(클래스)와 그 파일의 지문을 함께 — 지문을 읽기 **앞뒤로** 재어 다르면(읽는 사이 파일이 바뀌었다) WeightsChanged
    (4차 리뷰: 전에는 클래스를 읽은 뒤에 잰 지문이라, 그사이 바뀐 파일의 지문이 옛 클래스와 함께 나가 만들기·바꾸기의 지문 견주기를
    그대로 지나갔다). strict 면 못 읽는 지문은 예외(OSError — 클래스 읽기), 아니면 None(미리 보기 — `_sha_or_none`). 앞 지문은
    캐시(자리·크기·수정 시각)이고 **뒤 지문은 새로 잰다** — 크기·수정 시각이 같은 채 바뀐 파일은 캐시로는 앞뒤가 같아 옛 지문이
    나갔다(2026-12-21 Gemini 묶음 21 P2). 다르면 그 파일의 캐시를 버리고 WeightsChanged — 다시 읽으면 새로 잰다.

    **못 읽은 것은 바뀐 것이 아니다**(strict 가 아닐 때, 2026-12-24 전체 리뷰): 뒤 지문을 못 재면(백신·복사가 잠깐 쥔 파일) 캐시의 클래스와 앞
    지문으로 답한다 — 전에는 None 과 견주어 '바뀌었습니다' 로 막고 캐시까지 버려, 바뀌지 않은 파일의 미리 보기가 409, 그다음엔 500 이었다.
    앞 지문만 못 쟀으면 캐시한 클래스가 지금 파일의 것인지 모르니 캐시를 버리고 한 번 더 읽는다."""
    for again in (True, False):
        before = sha256_cached(src) if strict else _sha_or_none(src)
        info = read(src)
        try:
            after = _sha256(src)
        except OSError:
            if strict:
                raise
            return info, before
        if before == after:
            return info, after
        forget_cached(src)
        if before is not None or not again:
            break
    raise WeightsChanged(weights_moving_text(src))


def current_classes(cfg: Config, store) -> list[str]:
    """지금 프로젝트 클래스 — DB 와 설정의 classes 중 긴 쪽(검수 UI 로 더한 클래스는 DB 에만, 손으로 더한 것은 설정에만 있을 수
    있다). 앞부분이 서로 다르면 ValueError — 어느 번호가 맞는지 모르므로 바꾸지 않는다(글은 `ingest.class_front_problem` — 폴더
    스캔은 설정이 맞을 때만 권한다). 설정의 classes 가 이름 목록이 아니어도 ValueError(`ingest.classes_problem`)."""
    from .ingest import class_front_problem, classes_problem, config_classes

    db = [str(c) for c in store.get_classes()]
    conf = config_classes(cfg)
    if conf is None:
        raise ValueError(classes_problem(cfg))
    problem = class_front_problem(conf, db)
    if problem:
        raise ValueError(problem)
    return db if len(db) >= len(conf) else conf


def _same_dir(a: Path, b: Path) -> bool:
    """같은 폴더인가 — `_same_file` 은 파일만 봐서 폴더 둘을 견주면 늘 거짓이었다(전에 복사해 둔
    models/<이름>/start_*.pt 로 돌아갈 때도 '복사할 자리' 로 보였다)."""
    try:
        return a.is_dir() and b.is_dir() and os.path.samefile(a, b)
    except OSError:
        return False


def _same_file(a: Path, b: Path) -> bool:
    try:
        return a.is_file() and b.is_file() and os.path.samefile(a, b)
    except OSError:
        return False


def plan_change(cfg: Config, store, *, weights: str, picks: list[dict] | None = None,
                drop_aliases: Iterable[str] = (), read_info: Callable[[Path], dict] | None = None) -> dict:
    """시작 모델을 바꾸면 어떻게 되는지 — 쓰지 않는다. picks 가 None 이면 지금 class_map 으로 고른 것(`default_picks`)."""
    src = weights_path(weights)
    # FileNotFoundError·ValueError · 읽는 사이 바뀐 파일은 WeightsChanged — 지문을 앞뒤로 잰다(info_and_sha, 4차 리뷰)
    info, sha = info_and_sha(src, lambda s: read_info_cached(s, read_info), strict=False)
    classes = current_classes(cfg, store)
    aliases = cfg.class_map
    if picks is None:
        picks = _classmap.default_picks(info["names"], classes, aliases)
    plan = _classmap.plan_model_change(info["names"], classes, aliases, picks, drop_aliases)
    rel = _rel_to_root(src)
    same = _same_file(src, resolve(cfg.base_weights))
    if same:
        # 설정의 글 그대로(설정이 바뀌지 않는다). 설정에 model.base 가 없으면(서버는 기본 yolo26s.pt) 그 파일을 적는 글 — 2026-12-05 0937f1a
        # 독립 재검증 sm-1 을 고친 뒤의 리뷰 R1: 전에는 str(None) 이라 미리 보기가 '시작 모델 → None', 손으로 쓰는 설정에 적을 내용이
        # 'model: base: None' 이었고 project.yaml 이면 바꾸기가 model.base 를 'None' 으로 써 그 뒤 시작 모델 파일이 없다고 했다
        base, copy_to = str(cfg.get("model.base") or "") or rel or str(src), None
    elif rel is not None and rel.split("/", 1)[0] == "weights":
        base, copy_to = rel, None
    elif rel is not None and src.name.startswith("start") and _same_dir(src.parent, cfg.weights.parent):
        base, copy_to = rel, None                      # 이 프로젝트가 전에 복사해 둔 시작 가중치 — 그대로 다시 쓴다
    else:
        base, copy_to = None, (_rel_to_root(cfg.weights.parent) or str(cfg.weights.parent))
    why = editable_problem(cfg)
    trained = cfg.weights.exists()
    w_rel = _rel_to_root(cfg.weights) or str(cfg.weights)
    effect = (f"학습한 가중치({w_rel})가 있어 자동 라벨링은 그것으로 합니다 — 바꾸는 시작 모델은 다음 학습의 출발점이 됩니다"
              if trained else "학습한 가중치가 아직 없어 자동 라벨링이 이 모델로 돕니다")
    ok_picks = []
    for p in picks:
        try:
            ok_picks.append({"model": int(p.get("model")), "name": str(p.get("name") or "")})
        except (TypeError, ValueError):
            pass
    out = {
        "path": rel or str(src), "file": src.name, "size": src.stat().st_size, "sha256": sha,
        "task": info.get("task"), "arch": info.get("arch", ""), "nc": len(info["names"]),
        "names": [{"id": i, "name": n} for i, n in sorted(info["names"].items())],
        "picks": ok_picks, **plan,
        "base": base, "copy_to": copy_to, "same": same, "trained": trained, "effect": effect,
        "editable": why is None, "why": why,
    }
    # DB 의 클래스 번호(idx)에 빈 자리가 있으면 클래스를 붙이는 바꾸기(새 클래스·설정에만 있던 클래스)는 쓰는 트랜잭션이 막는다
    # (store.set_classes 의 ClassNumbering) — 미리 보기에서부터 그 까닭을 말해 바꾸기 단추가 꺼지고, change_model 은 무엇이든 쓰기
    # 전에 멈춘다(전에는 미리 보기가 통과하고 바꾸기만 '그사이 다른 프로그램이 클래스를 더했다' 409 였다).
    # 붙이는 것이 없으면 그대로 된다 — 같은 목록은 쓰지 않는다(8c34aa0 검증 A2)
    db_classes = store.get_classes()
    if [str(c) for c in out["classes"]] != [str(c) for c in db_classes]:
        numbering = store.class_numbering_problem()
        if numbering:
            out["problems"] = [*out["problems"], numbering]
    # DB 목록 뒤에 붙을 번호(지금 DB 길이 이상 — 설정에만 있던 클래스도 이 바꾸기가 DB 에 붙인다)를 이미 쓰는 박스 — store.set_classes 의
    # 확인(_adopted)과 같은 셈이다. 화면이 묻고 확인한 수를 바꾸기(adopt)에 싣는다. 없으면 빈 사전(전에는 이 박스를 보지 않아, 확인 창은 '지금 클래스 번호와 박스는 그대로입니다' 라고 하고 그 박스를 말없이 새 클래스에 넘겼다)
    held = store.adopt_info(len(db_classes), len(out["classes"]))
    out["adopt"] = {} if not held["boxes"] else {
        "total": held["total"], "images": held["images"], "ids": held["ids"],
        "boxes": [{"index": k, "name": str(out["classes"][k]), "n": n} for k, n in sorted(held["boxes"].items())]}
    if why:
        out["snippet"] = config_snippet(cfg, base or rel or str(src), plan) + adopt_note(out["adopt"])
    return out


def adopt_note(adopt: dict) -> str:
    """손으로 쓰는 설정의 조각 끝에 붙이는 알림 — 새로 붙는 번호를 이미 쓰는 박스(미리 보기의 adopt). 그 설정은 화면이 바꾸지 않으니
    확인 창(묻기)이 없고, 적은 뒤 서버를 켜면 `ingest.heal_config_classes` 가 묻지 않고 붙여 그 박스가 새 클래스 박스가 된다 — 그래서
    적기 전에 알린다(전에는 미리 보기·조각·안내 어디에도 그 박스가 없었다). 없으면 빈 글."""
    if not adopt or not adopt.get("boxes"):
        return ""
    each = ", ".join(f"번호 {b['index']}({b['name']}) {b['n']}개" for b in adopt["boxes"])
    ids = adopt.get("ids") or []
    lines = [f"# 주의: 새로 붙는 번호를 이미 쓰는 박스가 있습니다 — {each}. 위대로 적고 서버를 다시 켜면 묻지 않고 그 박스가 새 클래스"
             " 박스가 됩니다 — 그러면 안 되면 적기 전에 그 박스를 고치세요."]
    if adopt.get("images"):
        more = adopt["images"] - len(ids)
        lines.append(f"# 그 박스가 든 이미지 {adopt['images']}장의 id: {', '.join(str(i) for i in ids)}"
                     + (f" 외 {more}장" if more > 0 else ""))
    return "\n".join(lines) + "\n"


def config_snippet(cfg: Config, base: str, plan: dict) -> str:
    """손으로 쓰는 설정 파일에 적을 내용. 붙일 클래스 이름은 주석 줄이어도 YAML 로 적는다(`yaml.safe_dump` — 'no'·'1'·'null'·날짜 꼴은
    따옴표가 붙고, 줄을 접지 않는다) — 안내대로 주석을 풀어 적으면 적은 이름 그대로 읽힌다. 전에는 `#   - no` 처럼 따옴표 없이 적어, 안내대로 붙이면 YAML 이 거짓·참·수·None·날짜로 읽어 classes 전체가 이름 목록이 아닌 것이
    됐다(앱이 내준 글을 앱 스스로 거부했다). classes 는 그 설정 파일에 적힌 꼴을 따른다(`_classes_snippet`)."""
    parts = [yaml.safe_dump({"model": {"base": base}}, allow_unicode=True, sort_keys=False).rstrip()]
    if plan["aliases"]:
        parts.append(yaml.safe_dump({"class_map": plan["aliases"]}, allow_unicode=True, sort_keys=False).rstrip())
    elif cfg.get("class_map"):
        parts.append("# class_map: 키를 지운다")
    if plan["added"]:
        want = [str(n) for n in plan["classes"]]
        parts.append(_classes_snippet(cfg.path, want, len(want) - len(plan["added"])))
    return "\n".join(parts) + "\n"


def _classes_snippet(path: Path, want: list[str], start: int) -> str:
    """`config_snippet` 의 classes 부분 — want(붙인 뒤의 전체 목록, 번호 start 부터가 새 클래스)가 되게 그 설정 파일에 적힌 꼴을 따른다.
    파일의 classes 가 '- 이름' 줄로 적은 목록(block)이고 그 이름들이 want 의 앞부분이면 모자란 뒤쪽을 같은 들여쓰기의 '- 이름' 줄로
    보이고, 그 밖이면 — [ ] 목록(flow)·앵커·태그·별칭을 단 목록·앞부분이 다름·classes 가 없음·파일을 못 읽음 — classes 를 통째로 바꿀
    한 줄(flow 꼴)을 보인다. 줄마다 맨 앞의 '#   ' 만 떼면 된다. 전에는 늘 '- 이름' 줄을 보여,
    저장소의 config.yaml 처럼 classes 를 한 줄 [ ] 목록으로 적은 파일에 붙이면 YAML 오류로 설정 파일 전체를 못 읽었고, [ ] 안으로 옮겨
    적으면 블록 꼴에서는 따옴표가 없던 'a,b' 가 두 클래스로 읽혔다. 파일의 classes 가 want 의 앞부분이 아니면(서버가 읽은 뒤 손으로
    고쳤다 — 서버가 읽은 목록은 늘 want 의 앞부분이다: `current_classes`) 통째로 바꿀 줄이 그 고친 것을 덮으니 그것도 알린다.
    목록에 단 앵커·태그('&names'·'!!seq')는 통째로 바꿀 줄에도 그대로 적는다 — 빼고 적으면 다른 키가 별칭(*names)으로 그 목록을 가져다
    쓰는 설정은 안내대로 바꾼 뒤 'found undefined alias' 로 설정 파일 전체를 못 읽는다."""
    col, have, props, item_anchor = _file_classes(path)
    if col is not None and have is not None and len(have) < len(want) and want[:len(have)] == have:
        items = yaml.safe_dump(want[len(have):], allow_unicode=True, default_flow_style=False, width=10**9)
        return (f"# classes 목록 끝에 붙인다(번호 {len(have)}부터 — 중간에 끼우지 말 것. 줄마다 맨 앞의 '#   ' 를 뗀다):\n"
                + "\n".join(f"#   {' ' * col}{line}" for line in items.splitlines()))
    if item_anchor:                                             # 바꿀 줄이 항목 앵커를 버린다 — 손으로 더하게 한다(sn-1)
        names = yaml.safe_dump(want[start:], allow_unicode=True, default_flow_style=True, width=10**9).strip()
        out = (f"# classes 의 항목에 앵커(&…)가 있어 통째로 바꿀 줄을 만들지 않았습니다 — 다른 키가 그 앵커를 별칭(*…)으로 쓰면 "
               f"앵커를 지운 순간 설정 파일 전체를 못 읽습니다. 앵커는 그대로 두고 classes 끝(번호 {start}부터)에 이 이름들을 차례로 "
               f"더하세요: {names}")
    else:
        line = ("classes: " + (f"{props} " if props else "")
                + yaml.safe_dump(want, allow_unicode=True, default_flow_style=True, width=10**9).strip())
        out = (f"# classes 를 이 한 줄로 바꾼다(맨 앞의 '#   ' 를 떼고, 지금의 classes 를 — 그 아래 '- 이름' 줄이나 닫는 ']' 까지 — 지운 "
               f"자리에 둔다. classes 가 없으면 더한다. 번호 {start}부터가 새 클래스):\n#   {line}")
    if have is not None and (len(have) >= len(want) or want[:len(have)] != have):
        out += ("\n# (지금 설정 파일의 classes 가 서버가 읽은 것과 다릅니다 — 위 안내는 서버가 읽은 목록에 붙인 것이라 그 뒤 고친 것과 "
                "맞지 않습니다. 서버를 다시 켠 뒤 다시 보세요)")
    return out


def _file_classes(path: Path) -> tuple[int | None, list[str] | None, str, bool]:
    """설정 파일(path)의 글에 적힌 classes — ('- 이름' 줄로 적은 목록이면 그 '-' 의 칸 위치 아니면 None, 이름 목록이면 그 이름들 — 없으면
    [] — 아니면 None, 목록에 단 앵커·태그의 글 — 없으면 ''). 꼴은 글을 `yaml.compose` 로 읽은 노드로 본다(글을 패턴으로 찾지 않는다) —
    [ ] 목록은 `SequenceNode.flow_style` 이 참이다. '- 이름' 줄 목록의 노드는 첫 '-' 에서 시작하니 그 칸이 '-' 의 칸이다 — 앵커·태그를
    단 목록은 '&'·'!' 에서 시작해 칸 위치가 None 이고(통째로 바꿀 한 줄을 보인다 — 드물어서 '-' 의 칸을 따로 찾지 않았다), 그 앵커·
    태그는 그 자리의 토큰(`yaml.scan`)에서 적힌 글 그대로 가져와 그 줄에 함께 적게 한다(다른 키가 별칭으로 그 목록을 쓴다). 별칭(*이름)이 가리키는 목록은 classes 키보다 앞의 앵커에서 시작하니 그것으로 가려 칸 위치도
    앵커도 주지 않는다(그 앵커를 옮겨 적으면 같은 앵커가 둘이 되어 읽지 못한다 — 별칭 줄만 바꾸면 된다). 넷째 값은 항목에 단 앵커
    (`- &p person`)가 있는가다 — 통째로 바꿀 줄은 그 앵커를 살리지 못해 다른 키의 `*p` 가 깨진다.
    못 읽으면(없는 파일·UTF-8 아님·깨진 YAML·'이름: 값' 꼴이 아닌 문서) (None, None, '', False)."""
    from .ingest import listed_names

    try:
        text = path.read_text(encoding="utf-8")
        root = yaml.compose(text, Loader=yaml.SafeLoader)
        loaded = yaml.safe_load(text)
    except (OSError, ValueError, yaml.YAMLError):              # UnicodeDecodeError 는 ValueError 다
        return None, None, "", False
    if not isinstance(root, yaml.MappingNode) or not isinstance(loaded, dict):
        return None, None, "", False
    have = listed_names(loaded.get("classes"))
    key = node = None
    for k, v in root.value:
        if isinstance(k, yaml.ScalarNode) and k.value == "classes":
            key, node = k, v                                    # 같은 키가 둘이면 뒤의 것(safe_load 처럼)
    if not isinstance(node, yaml.SequenceNode):                 # 목록이 아니다·classes 가 없다
        return None, have, "", False
    at = node.start_mark.index
    if at < key.end_mark.index:                                 # 별칭 — 앞에서 앵커를 단 목록이다
        return None, have, "", False
    props, body, item_anchor = [], None, False
    for tok in yaml.scan(text, Loader=yaml.SafeLoader):         # 위에서 읽은 글이라 오류가 나지 않는다
        if tok.start_mark.index < at:
            continue
        if body is None and isinstance(tok, (yaml.AnchorToken, yaml.TagToken)):
            props.append(text[tok.start_mark.index:tok.end_mark.index])   # 목록에 단 앵커·태그
            continue
        if body is None:
            body = tok.start_mark.index                         # 목록이 시작됐다('['·'-')
        if tok.start_mark.index >= node.end_mark.index:
            break
        if isinstance(tok, yaml.AnchorToken):                   # 항목에 단 앵커(- &p person) — 끝에 붙이는 줄은 괜찮다
            item_anchor = True
            break
    if props:                                                   # 앵커·태그를 단 목록 — [ ] 목록이든 '- 이름' 줄이든
        return None, have, " ".join(props), item_anchor
    if node.flow_style:                                         # [ ] 목록
        return None, have, "", item_anchor
    return node.start_mark.column, have, "", item_anchor


def _hash_is(path: Path, sha: str) -> bool:
    """path 가 그 sha256 의 파일인가 — 못 읽으면 아니다(다시 복사해 본다)."""
    try:
        return path.is_file() and _sha256(path) == sha
    except OSError:
        return False


def _copy_start(src: Path, dest: Path, sha: str | None = None) -> None:
    """시작 가중치를 dest 로 — 옆의 임시 파일에 내용만 복사해(`_copy_bytes`) 바꿔 끼운다. 못 하면 반쯤 쓴 임시 파일을 지우고
    (체크포인트는 수백 MB 라 디스크가 찬 때 그대로 남았다 — 2026-12-04 세 번째 리뷰 검증) ConfigWriteFailed. 임시 파일마저 못
    지우면 그 이름을 글에 넣는다(8c34aa0 검증 A5 — 전에는 말없이 남았다). sha 를 주면 임시 파일이 그 내용인지 보고 다르면(해시를
    잰 뒤 복사하는 사이 원본이 바뀌었다) 바꿔 끼우지 않고 WeightsChanged(3차 리뷰 P1-03 — 이름(sha)과 내용이 다른 사본을 두지 않게)."""
    tmp = dest.with_name(dest.name + ".tmp")
    try:
        dest.parent.mkdir(parents=True, exist_ok=True)
        _copy_bytes(src, tmp)
        if sha is not None and not _hash_is(tmp, sha):
            raise WeightsChanged(weights_changed_text(src))
        os.replace(tmp, dest)
    except BaseException as exc:
        left = "" if _unlink_quiet(tmp) else (f" 반쯤 쓴 임시 파일({_rel_to_root(tmp) or tmp})을 지우지 못했습니다 — 그 파일을 쥔 "
                                              "프로그램을 닫고 손으로 지우세요.")
        if isinstance(exc, OSError):
            raise ConfigWriteFailed(
                f"시작 모델을 {_rel_to_root(dest.parent) or dest.parent} 에 복사하지 못했습니다({exc}) — 시작 모델·클래스는 바꾸지 "
                f"않았습니다. 디스크 남은 공간과 그 폴더에 쓸 수 있는지 본 뒤 다시 하세요.{left}") from exc
        if left:
            print(f"[경고]{left}", flush=True)
        raise


_STALE_COPY = re.compile(r"start_[0-9a-f]{12}\.pt\.tmp")
STALE_COPY_AGE = 3600.0                                 # 초 — 이보다 오래 안 바뀐 임시 파일만 끊긴 복사로 본다


def sweep_stale_copies(folder: Path, *, older_than: float = STALE_COPY_AGE, now: float | None = None) -> list[str]:
    """끊긴 시작 모델 복사가 남긴 임시 파일(`start_<sha 앞 12자>.pt.tmp` — `_copy_start`)을 지우고 찍을 줄을 돌려준다. `_copy_start` 는 실패하면 임시 파일을 지우지만 복사 도중 프로세스가 죽으면(창 닫기·정전) 수백 MB 가 남았고,
    같은 가중치를 다시 고를 때만 덮였다 — 가중치 목록(`weight_candidates`)은 *.pt 만 보여 화면에서도 안 보였다. 서버를 켤 때와
    시작 모델 바꾸기 앞에서(`_change_lock` 안) 부른다. 수정 시각이 older_than 초보다 오래된 일반 파일만 — 같은 프로젝트를 띄운 다른
    서버가 지금 복사하는 임시 파일은 쓰는 동안 시각이 바뀐다. 이름이 그 꼴이 아닌 파일·링크는 건드리지 않는다. 못 지우면 그 줄에
    알린다(경고는 '[경고] ' 로 시작)."""
    try:
        entries = list(folder.iterdir())
    except OSError:
        return []                                       # 폴더가 없다(아직 복사한 적 없음)·못 읽는다
    now = time.time() if now is None else now
    out: list[str] = []
    for p in sorted(entries):
        if not _STALE_COPY.fullmatch(p.name):
            continue
        try:
            st = p.lstat()
        except OSError:
            continue
        if not stat.S_ISREG(st.st_mode) or now - st.st_mtime < older_than:
            continue
        where = _rel_to_root(p) or str(p)
        if _unlink_quiet(p):
            out.append(f"끊긴 시작 모델 복사가 남긴 임시 파일을 지웠습니다: {where} ({st.st_size / 1048576:.0f}MB)")
        else:
            out.append(f"[경고] 끊긴 시작 모델 복사가 남긴 임시 파일({where})을 지우지 못했습니다 — 그 파일을 쥔 프로그램을 닫고 "
                       "손으로 지우세요")
    return out


def _read_back(text: str, raw: dict) -> dict:
    """설정 글을 다시 읽은 값 — 쓰려던 classes·class_map·model.base 와 다르면 ValueError(아무것도 쓰기 전에 본다 — 새 프로젝트
    만들기·시작 모델 바꾸기). PyYAML 은 U+0085(NEL)를 따옴표 안에 날로 써서 다시 읽으면 빈칸이 된다 — 그대로 쓰면 DB 와 설정의
    클래스 이름이 갈려 그 뒤로 시작 모델 바꾸기가 막혔다(2026-12-04 B1 검증. 새 이름은 `classmap.name_problem` 이 막는다 — 이것은
    DB 에 이미 그런 이름이 든 때). class_map 의 키(모델 클래스 이름)는 name_problem 을 거치지 않으니 여기서만 걸린다 — 어긋난 것을
    모두 이름으로 말한다(8c34aa0 검증 A1: 전에는 클래스만 말해, 모델 클래스 이름 때문이면 무엇을 빼야 할지 알 수 없었다)."""
    def key(d) -> tuple:
        model = d.get("model")
        return d.get("classes"), d.get("class_map"), model.get("base") if isinstance(model, dict) else None

    try:
        back = yaml.safe_load(text) or {}
    except yaml.YAMLError as exc:
        raise ValueError(f"설정 파일에 쓸 글을 다시 읽지 못했습니다({exc}) — 아무것도 바꾸지 않았습니다") from exc
    if isinstance(back, dict) and key(back) == key(raw):
        return back
    got = back if isinstance(back, dict) else {}
    have = got.get("classes") or []
    amap = got.get("class_map") if isinstance(got.get("class_map"), dict) else {}
    parts = [f"클래스 {n!r}" for n in raw.get("classes") or [] if n not in have]
    parts += [f"모델 클래스 {k!r} → '{v}'(class_map) — 그 모델 클래스는 이름에 그런 글자가 있어 다른 이름으로 가져올 수 없으니 "
              "고르지 마세요" for k, v in (raw.get("class_map") or {}).items() if amap.get(k) != v]
    if key(got)[2] != key(raw)[2]:
        parts.append(f"시작 모델 경로 {key(raw)[2]!r}")
    which = f"({' · '.join(parts)})" if parts else ""
    raise ValueError(f"설정 파일에 그대로 적을 수 없는 이름이 있습니다{which} — 다시 읽으면 줄바꿈으로 읽히는 글자(U+0085 등)가 "
                     "빈칸으로 바뀝니다. 아무것도 바꾸지 않았습니다")


def change_model(cfg: Config, store, *, weights: str, picks: list[dict], drop_aliases: Iterable[str] = (),
                 read_info: Callable[[Path], dict] | None = None, adopt: dict[int, int] | None = None,
                 expect_sha256: str | None = None) -> dict:
    """시작 모델과 class_map 을 바꾸고(새 클래스는 뒤에 붙인다) 설정 파일을 다시 쓴다. `cfg.raw` 도 바꿔 끼워 서버가 곧바로 쓴다.

    DB 목록 뒤에 붙을 번호를 이미 쓰는 박스(미리 보기의 adopt)가 있으면 adopt(사람이 확인한 {번호: 개수})가 지금 센 것과 꼭 같을
    때만 바꾼다(확인한 뒤 그 박스가 없어졌으면 그대로 바꾼다 — 넘길 박스가 없다) — 없거나 다르면 가중치를 복사하기 전에 ModelAdopts.
    같은 수를 DB 쓰기 트랜잭션(`set_classes(adopt=…)`)에도 실어,
    그사이 박스가 바뀌었으면 거기서도 막고 설정 파일을 되돌린 뒤 ModelAdopts(되돌리지 않았거나 못 했으면 아래의 다른 DB 쓰기 실패와
    같이 ConfigChanged·ConfigWriteFailed — 글이 그 박스를 말한다). 전에는 묻지 않고 그 박스를 새
    클래스에 넘겼다.

    못 쓰는 설정 → NotEditable, 서버를 켠 뒤 바뀐 설정·그새 바뀐 DB 클래스 → ConfigChanged, 틀린 고르기·설정 파일에 그대로 적을 수
    없는 이름 → ValueError, 없는 파일 → FileNotFoundError — 어느 것이든 아무것도 쓰지 않는다(쓸 글은 가중치를 복사하기 전에 만들어
    다시 읽어 본다 — `_read_back`). 쓰는 순서: 가중치 복사 → **설정 파일 → DB 클래스**(뒤에 붙이기만) → classes.txt. 가중치를 못
    읽거나 못 복사하거나 설정 파일을 못 쓰면 ConfigWriteFailed — DB·classes.txt 는 건드리기 전이고, 이번에 새로 복사한 가중치·임시
    파일도 지운다(2026-12-04 다시 리뷰: 전에는 DB 에 새 클래스를 붙인 뒤 설정 파일을 써서, 못 쓰면 500 인데 클래스만 붙고 시작 모델은
    옛것이었다. 세 번째 리뷰 검증: 반쯤 복사한 가중치 임시 파일이 남았다). DB 쓰기는 늘 부르고(앞에서 읽은 목록은 해시·복사하는
    동안 낡는다 — 같은 목록이면 set_classes 가 트랜잭션 안에서 보고 쓰지 않는다) 같은 트랜잭션 안에서 바꿀 번호에 다른 이름이 없는지
    본다(설정 파일을 쓰는 사이 다른 프로세스가 더한 클래스를 덮지 않게 — 있으면 ConfigChanged). DB 쓰기가 실패하면 설정 파일을 옛
    바이트로 되돌린다 — 그새 다른 프로그램이 설정 파일을 다시 썼으면 되돌리지 않는다(그 내용을 지우지 않게). 되돌리기마저 실패하면
    설정에만 새 시작 모델·클래스가 남는다 — 서버를 다시 켤 때 `ingest.heal_config_classes` 가 그 클래스를 DB 뒤에 붙인다(프로세스가
    두 쓰기 사이에 죽은 때도 같다. 다른 프로그램이 클래스를 더해 앞부분이 갈렸으면 붙이지 않고 알린다 — 손으로 고칠 것). DB 를 쓴
    뒤로는 예외로 끝내지 않는다 — `cfg.raw` 는 쓴 글로 바꿔 끼우고(다시 읽지 않는다), classes.txt 를 못 맞추면 돌려주는 값의 `warning`.
    """
    from .store import ClassAdopts, ClassesChanged, ClassNameClash

    with _change_lock:
        for line in sweep_stale_copies(cfg.weights.parent):    # 전에 끊긴 복사의 임시 파일 — 서버를 켠 채 쌓이지 않게(V2[5])
            print(line, flush=True)
        why = editable_problem(cfg)
        if why:
            raise NotEditable(why)
        old_bytes = cfg.path.read_bytes()               # DB 쓰기가 실패하면 이 바이트 그대로 되돌린다
        disk = yaml.safe_load(old_bytes.decode("utf-8")) or {}
        if disk != cfg.raw:
            raise ConfigChanged(f"설정 파일({cfg.path.name})이 서버를 켠 뒤 바뀌었습니다 — 서버를 다시 켠 뒤 하세요")
        plan = plan_change(cfg, store, weights=weights, picks=picks, drop_aliases=drop_aliases, read_info=read_info)
        if plan["problems"]:
            raise ValueError("\n".join(plan["problems"]))
        classes = plan["classes"]
        # 새로 붙이는 것이 없어도 DB·classes.txt 를 마지막 목록에 맞춘다 (GPT-6.2 Astra 리뷰) — 설정에만 있던 클래스
        # (손으로 더한 것 — current_classes 가 긴 쪽을 고른다)가 전에는 응답·설정에만 들고 DB 에 없어, 그 클래스의 예측이 저장되지
        # 않았다. set_classes 는 뒤에 붙이기만 하니 앞의 번호(박스가 가리키는 것)는 그대로다.
        now = [str(c) for c in store.get_classes()]
        if now != list(classes)[:len(now)]:
            # 계획한 뒤 DB 의 클래스가 바뀌었다(다른 프로세스·탭이 더함) — 계획한 목록으로 쓰면 그 자리의 이름을 덮어 박스 번호의 뜻이
            # 바뀐다. 가중치를 복사하기 전에 본다 — 쓰기 직전의 같은 확인은 set_classes(refuse_rename)
            raise ConfigChanged("클래스 목록이 그사이 바뀌었습니다 — 다시 열어 고른 뒤 하세요")
        # 뒤에 붙을 번호를 이미 쓰는 박스는 사람이 확인한 수(adopt)와 꼭 같을 때만 넘긴다 — 가중치를 복사하거나 설정 파일을 쓰기 전에
        # 본다(전에는 set_classes 의 기본 adopt=True 로 묻지 않고 넘겼다 — 클래스 더하기·목록
        # 늘리기는 같은 박스 때문에 묻는다). 그 박스가 이제 없으면 adopt 와 상관없이 그대로 간다(넘길 박스가 없다 — store._adopt_check
        # 와 같다). 쓰기 직전의 같은 확인은 아래 set_classes(adopt=…) — 그새 바뀐 수를 막는다
        held = {int(b["index"]): int(b["n"]) for b in (plan.get("adopt") or {}).get("boxes", [])}
        want = None if adopt is None else {int(k): int(v) for k, v in dict(adopt).items()}
        if held and held != want:
            raise ModelAdopts(held, {k: str(classes[k]) for k in held}, want)

        src = weights_path(weights)
        try:
            sha = _sha256(src)
        except FileNotFoundError:
            raise
        except OSError as exc:
            # 미리 보기는 캐시한 정보로 그렸으니 여기서 처음 못 읽을 수 있다(네트워크 드라이브·잠긴 파일) — 전에는 글 없는 500(B1 검증)
            raise ConfigWriteFailed(f"시작 모델({src.name})을 읽지 못했습니다({exc}) — 아무것도 바꾸지 않았습니다. 그 파일을 쥔 "
                                    "프로그램이나 네트워크 드라이브를 본 뒤 다시 하세요") from exc
        # 화면이 클래스를 읽은 그 파일인가 — picks 의 모델 번호는 그 파일의 것이다(3차 리뷰 P1-03). 위 plan 은 캐시(크기·시각)로 읽었을
        # 수 있지만 이 해시는 새로 쟀다 — 바뀐 파일이면 크기·시각이 같아도 여기서 멈춘다. 지문을 안 싣는 옛 화면은 전처럼
        if expect_sha256 and sha != expect_sha256:
            forget_cached(src)                  # 위 plan·화면의 지문이 캐시의 옛 값일 수 있다 — 다시 읽으면 새로 잰다
            raise WeightsChanged(weights_changed_text(src))
        base, dest = plan["base"], None
        if base is None:
            dest = cfg.weights.parent / f"start_{sha[:12]}.pt"
            base = _rel_to_root(dest) or str(dest)

        # 쓸 글은 가중치를 복사하기 전에 만들고 다시 읽어 본다 — 전에는 복사한 뒤 만들다 실패하면(손으로 고친 project.created 의
        # 줄바꿈이 머리 주석을 끊었다) 복사한 가중치만 남고 글 없는 500 이었다(2026-12-04 B1 검증)
        when = datetime.now().astimezone().isoformat(timespec="seconds")
        raw = copy.deepcopy(disk)
        old_base = str((raw.get("model") or {}).get("base") or "")
        model = dict(raw.get("model") or {})
        model["base"] = base
        raw["model"] = model
        raw["classes"] = list(classes)
        raw.pop("class_map", None)
        if plan["aliases"]:
            raw["class_map"] = dict(plan["aliases"])
        project = dict(raw.get("project") or {})
        history = list(project.get("model_history") or [])
        history.append({"at": when, "from": old_base, "base": base, "weights": plan["path"], "sha256": sha,
                        "classes": plan["nc"], "added": list(plan["added"])})
        project["model_history"] = history
        raw["project"] = project
        # 머리 주석에 넣는 글은 한 줄로 — 줄을 바꾸는 글자(손으로 고친 값)가 들면 그 뒤가 YAML 로 읽혔다(B1 검증)
        created = "".join(c if c.isprintable() else " " for c in str(project.get("created") or "")[:10]) or "?"
        text = (_CONFIG_HEAD_CHANGED.format(created=created, when=when[:10])
                + yaml.safe_dump(raw, allow_unicode=True, sort_keys=False))
        new_raw = _read_back(text, raw)                 # 다시 읽은 것(Config.load 와 같다) — 쓰려던 것과 다르면 ValueError
        written = text.encode("utf-8")                  # 줄끝은 글 그대로(\n) — _write_text 와 같은 바이트

        copied = fresh = False
        if dest is not None and not _hash_is(dest, sha):
            existed = os.path.lexists(dest)
            # 못 하면 임시 파일을 지우고 ConfigWriteFailed. 해시를 잰 뒤 복사하는 사이 원본이 바뀌었으면 바꿔 끼우지 않고 WeightsChanged
            _copy_start(src, dest, sha)
            # 이번에 새로 만든 파일만 지울 수 있다(fresh) — 이름과 내용이 어긋난 채 있던 사본(손으로 바꿈·깨짐)은 설정이 그 자리를
            # 가리킬 수 있으니, 덮어쓴 것(이제 이름에 맞는 내용)을 남긴다(B1 검증: 전에는 지워 설정이 없는 파일을 가리켰다)
            copied, fresh = True, not existed

        def drop_copy() -> None:
            """이번에 새로 복사한 가중치를 지운다 — 설정 파일이 옛것 그대로일 때만 부른다. '바꾸지 않았습니다' 가 맞게, 디스크가 찬
            때 그 공간도 돌려준다(2026-12-04 세 번째 리뷰 검증). 디스크의 설정이 그 파일 이름을 담고 있으면(같은 프로젝트를 띄운
            다른 서버가 그새 같은 가중치로 바꿨다) 남기고, 못 읽어도 남긴다. 못 지우면 알린다(B1 검증 — 전에는 말없이 남았다)."""
            if not fresh or dest is None:
                return
            try:
                if dest.name in cfg.path.read_text(encoding="utf-8", errors="replace"):
                    return
            except OSError:
                return
            if not _unlink_quiet(dest):
                print(f"[경고] 이번에 복사한 시작 모델({_rel_to_root(dest) or dest})을 지우지 못했습니다 — 설정은 그 파일을 "
                      "가리키지 않으니 손으로 지워도 됩니다", flush=True)

        # 설정 파일이 먼저다 — 다른 프로그램이 쥐었거나 읽기 전용이면 여기서 멈추고 DB·classes.txt 는 그대로다(독스트링)
        try:
            _write_text(cfg.path, text)                 # = written 의 바이트(아래 '그새 다른 프로그램이 다시 썼나' 가 견준다)
        except OSError as exc:
            drop_copy()
            raise ConfigWriteFailed(f"설정 파일({cfg.path.name})을 쓰지 못했습니다({exc}) — 시작 모델·클래스는 바꾸지 않았습니다. "
                                    "그 파일을 연 프로그램을 닫거나 읽기 전용을 풀거나 디스크 남은 공간을 본 뒤 다시 하세요") from exc
        try:
            # 늘 쓴다 — 앞에서 읽은 목록(now)은 해시·복사하는 동안 낡을 수 있다: 그사이 다른 프로세스가 DB 에만 있던 맨 끝 클래스를
            # 지웠으면 쓰지 않고 넘어가 설정과 DB 가 갈렸다(2026-12-04 B1 검증). 같은 목록이면 set_classes 가 그 트랜잭션 안에서 보고
            # 쓰지 않는다 — 번호에 빈 자리가 있는 DB 에서는 같은 행을 다시 넣다 UNIQUE 로 실패해, 클래스를 더하지 않는 바꾸기까지 늘
            # 500 이었다(8c34aa0 검증 A2). 같은 트랜잭션 안에서 바꿀 번호에 다른 이름이 들었으면 멈춘다 — 설정 파일을 쓰는 사이 다른
            # 프로세스가 더한 클래스를 계획한 이름으로 덮어 그 박스의 뜻이 바뀌었다(세 번째 리뷰 검증). 뒤에 붙을 번호를 쓰는 박스도
            # 같은 트랜잭션이 사람이 확인한 수(want — 없으면 하나라도 있으면)와 견줘 막는다(ClassAdopts)
            store.set_classes(classes, refuse_rename=True, adopt=False if want is None else want)
        except BaseException as exc:
            # 붙일 이름이 그새 다른 프로세스가 더한 클래스와 겹쳐도(ClassNameClash — 계획한 목록에는 같은 이름이 없다) 목록이 바뀐
            # 것이다(set_classes 가 UNIQUE 에 걸릴 쓰기를 그 예외로 막는다 — 놓치면 500)
            changed = isinstance(exc, (ClassesChanged, ClassNameClash))
            # 확인한 뒤 뒤에 붙을 번호의 박스 수가 바뀌었다 — DB 는 쓰지 않았다. 되돌리는 길은 위와 같고 끝에 ModelAdopts(409 —
            # 화면이 미리 보기를 다시 받아 새 수로 묻는다). 2026-12-05 0937f1a 독립 재검증 ce-1
            adopts = isinstance(exc, ClassAdopts)
            # 되돌리기 전에 디스크의 설정이 이번에 쓴 바이트 그대로인지 본다 — 클래스가 바뀐 것은 다른 프로그램이 함께 쓴다는 뜻이고,
            # 그 프로그램이 그새 설정 파일을 다시 썼으면 옛 바이트로 덮어 그 바꾸기를 지웠다(B1 검증)
            try:
                theirs = cfg.path.read_bytes() != written
            except OSError:
                theirs = False                          # 못 읽으면 되돌려 본다 — 그것도 못 하면 아래 stuck
            if theirs:
                what = ("클래스 목록이 그사이 바뀌었습니다(다른 프로그램이 클래스를 더했습니다)" if changed
                        else f"새 클래스 번호를 쓰는 박스가 확인한 뒤 바뀌었습니다({exc})" if adopts
                        else f"클래스를 DB 에 붙이지 못했습니다({exc})")
                msg = (f"{what} — 그새 다른 프로그램이 설정 파일({cfg.path.name})도 다시 써서 되돌리지 않았습니다(그 내용을 지우지 "
                       "않게). 이번 시작 모델·클래스는 DB 에 쓰지 않았습니다. 서버를 다시 켜 설정을 다시 읽은 뒤 확인하고 다시 하세요")
                print(f"[경고] {msg}", flush=True)
                drop_copy()                             # 지금 설정이 그 파일을 가리키면 남긴다(drop_copy 가 본다)
                if changed or adopts:
                    raise ConfigChanged(msg) from exc
                if isinstance(exc, Exception):
                    raise ConfigWriteFailed(msg) from exc
                raise exc
            try:
                _write_bytes(cfg.path, old_bytes)       # DB 는 옛 목록 그대로다 — 설정 파일도 옛 바이트로
            except OSError as rexc:
                if changed:
                    # 앞부분 이름이 다르니 서버를 다시 켜도 붙이지 않는다(ingest.append_config_classes) — 손으로 고쳐야 한다. 폴더
                    # 스캔은 설정의 이름으로 DB 를 덮는다(B1 검증 — 전에는 '서버를 다시 켜면 붙입니다' 를 앞세웠다)
                    stuck = (f"클래스 목록이 그사이 바뀌었고(다른 프로그램이 클래스를 더했습니다) 설정 파일({cfg.path.name})도 "
                             f"되돌리지 못했습니다({rexc}) — 설정에는 "
                             "새 시작 모델과, 다른 프로그램이 클래스를 더한 번호에 이번에 고른 이름이 적혀 있습니다. 서버를 다시 켜도 "
                             "맞춰지지 않으니 그 파일을 쥔 프로그램을 닫고 설정 파일의 classes 를 DB 의 목록(검수 화면의 클래스 칸)과 "
                             "같게 손으로 고치세요 — '데이터 → 폴더 스캔' 은 설정의 이름으로 DB 를 덮어, 그 프로그램이 더한 클래스의 "
                             "박스가 다른 클래스가 됩니다")
                elif adopts:
                    # 설정에만 새 시작 모델·클래스가 남았다 — 서버를 다시 켜거나 `labeler.py label` 을 돌리면 heal_config_classes 가,
                    # `labeler.py scan` 은 discover_classes 가 그 클래스를 묻지 않고 붙여(잃은 이름을 되살리는 길이라 set_classes 의
                    # adopt 기본 그대로) 이번에 막은 박스가 새 클래스 박스가 된다 — 그것을 먼저 말한다(고친 뒤 다시 보니 처음 글은 다시 켜기만 말했다). 켜 둔 서버의 '폴더 스캔' 은 서버가 쥔 설정(cfg.raw —
                    # 이 길에서는 바꿔 끼우지 않는다)으로 하니 붙이지 않는다
                    stuck = (f"새 클래스 번호를 쓰는 박스가 확인한 뒤 바뀌어({exc}) 클래스를 DB 에 붙이지 않았고 설정 파일"
                             f"({cfg.path.name})도 되돌리지 못했습니다({rexc}) — 설정에는 새 시작 모델·클래스가 적혀 있고 DB 에는 "
                             "없습니다. 서버를 다시 켜거나 labeler.py 의 scan·label 을 돌리면 설정에만 있는 뒤쪽 클래스를 묻지 않고 "
                             "DB 에 붙여 그 번호의 박스가 새 클래스 박스가 됩니다 — 그대로 둘 것이 아니면 그 전에 그 파일을 쥔 프로그램을 "
                             "닫고 설정 파일의 classes 를 DB 의 목록(검수 화면의 클래스 칸)과 같게 손으로 고치세요")
                else:
                    # 설정에만 새 시작 모델·클래스가 남았다 — 서버를 다시 켜면 앞부분이 같을 때 ingest.heal_config_classes 가 붙인다
                    # (전에는 '서버를 다시 켜면 설정을 다시 읽습니다' 였는데, 다시 켜도 그 클래스는 DB 에 안 들어가 예측이 버려졌다)
                    stuck = (f"클래스를 DB 에 붙이지 못했고({exc}) 설정 파일({cfg.path.name})도 되돌리지 못했습니다({rexc}) — 설정에는 "
                             "새 시작 모델·클래스가 적혀 있고 DB 에는 없습니다. 그 파일을 쥔 프로그램을 닫고 서버를 다시 켜면 설정에만 "
                             "있는 뒤쪽 클래스를 DB 에 붙입니다(앞 번호의 이름이 같을 때 — 다르면 설정 파일을 손으로 고칠 것)")
                print(f"[경고] {stuck}", flush=True)
                if isinstance(exc, Exception):
                    raise ConfigWriteFailed(stuck) from exc
                raise exc           # 여기서 맨 raise 는 되돌리기의 OSError 를 낸다
            drop_copy()
            if changed:
                raise ConfigChanged("클래스 목록이 그사이 바뀌었습니다(다른 프로그램이 클래스를 더했습니다) — 시작 모델·클래스는 "
                                    "바꾸지 않았습니다. 다시 열어 고른 뒤 하세요") from exc
            if adopts:                                  # 설정 파일을 되돌리고 복사본도 지웠다 — 아무것도 바뀌지 않았다
                raise ModelAdopts(exc.held, {k: str(classes[k]) for k in exc.held}, want) from exc
            if isinstance(exc, Exception):
                raise ConfigWriteFailed(f"클래스를 DB 에 붙이지 못했습니다({exc}) — 설정 파일도 되돌려 시작 모델·클래스는 바꾸지 "
                                        "않았습니다. 잠시 뒤 다시 하세요") from exc
            raise
        # 여기부터는 설정 파일·DB 를 이미 바꿨다 — 무엇이 실패해도 예외로 끝내지 않는다(2026-12-04 세 번째 리뷰 검증: 전에는 그 뒤
        # DB·설정 파일을 다시 읽다 실패하면 바꾸기는 됐는데 글 없는 500 이고, cfg.raw 가 옛 값이라 다시 할 때마다 ConfigChanged 였다).
        # 바꿔 끼운다(한 번에) — 서버의 모든 곳이 같은 Config 를 쥐고 있다. 예측 비교는 가중치 경로가 바뀌면 다시 올린다
        cfg.raw = new_raw
        try:
            names = [str(c) for c in store.get_classes()]
            txt = "\n".join(names) + "\n"
            try:
                same = cfg.classes_txt.is_file() and cfg.classes_txt.read_text(encoding="utf-8") == txt
            except (OSError, UnicodeDecodeError):
                same = False
            # 못 써도 멈추지 않는다 — 응답의 warning 으로 알린다(전에는 여기서 PermissionError 가 나면 500 이었다)
            warning = None if same else _config.write_classes_txt(cfg, names)
        except Exception as exc:
            try:
                txt_name = cfg.classes_txt.name             # 실패한 것이 이 자리 자체면 여기서도 난다 — 그러면 이름만(B1 검증)
            except Exception:
                txt_name = "classes.txt"
            warning = (f"시작 모델은 바꿨지만 {txt_name} 을 맞추지 못했습니다({exc}) — 그 파일은 옛 목록 그대로이고, 다음에 "
                       "클래스를 더하거나 지울 때 다시 씁니다")
    return {"base": base, "copied": copied, "classes": classes, "added": plan["added"], "class_map": plan["aliases"],
            "removed": plan["removed"], "kept": plan["kept"], "trained": plan["trained"], "effect": plan["effect"],
            "config": _rel_to_root(cfg.path) or str(cfg.path), **({"warning": warning} if warning else {})}
