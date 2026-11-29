"""검수 UI 상단 탭에 뜨는 프로젝트(데이터셋) 목록과, 검수 UI 에서 새 프로젝트 만들기.

프로젝트 하나 = config 파일 하나다. 데이터 폴더·DB·가중치·학습 결과 폴더가 전부
config 로 갈리므로 여기서는 '어떤 config 를 어떤 이름으로
띄울지'만 정한다. 서버는 프로젝트마다 `create_app(cfg)` 를 만들어 `/p/<name>` 에 붙인다
— 앱이 통째로 따로라 Store·작업큐·SAM 이 섞이지 않는다.

**서버 하나에 '현재 프로젝트' 를 두고 전환하는 방식은 쓰지 않았다.** 검수 UI 는 박스를
0.6초 뒤 자동 저장하므로, 브라우저 탭 두 개를 열어 두면 엉뚱한 프로젝트에 저장될 수 있다.

`projects.yaml` 이 없으면 `config.yaml` 하나짜리 목록으로 돈다(예전과 같은 동작).

**검수 UI 에서 만든 프로젝트 (2026-11-29 — `create_project`, 서버의 `POST /api/projects`).** 시작 모델(Ultralytics 검출 가중치)의
`model.names` 에서 클래스를 골라(이름을 바꾸거나 합치거나, 모델에 없는 클래스를 더해) 프로젝트를 만들고, 그 가중치로 곧바로
자동 라벨링할 수 있게 한다. 모델 출력 번호와 프로젝트 클래스 번호를 잇는 규칙은 classmap.py 머리말.
- **목록은 `projects.yaml` 이 아니라 그 옆 `data/projects_added.yaml` 에 덧붙인다** — projects.yaml 은 사람이 주석을 달아 쓰는
  파일이고 이 저장소에서는 git 이 담는다(공개 저장소 — 사람이 적은 프로젝트 제목이 커밋에 들어가면 안 된다). `data/` 는 git 밖이다.
  읽을 때는 projects.yaml 뒤에 이어 붙이고, 이름이 겹치면 projects.yaml 쪽을 쓴다.
- 만든 프로젝트의 자리: 설정 `data/<이름>/project.yaml`(데이터와 함께 — git 밖), 데이터 `data/<이름>/…`(DB·미라벨·정리·학습 세트·
  카메라 등록), 학습 결과 가중치 `models/<이름>/best.pt`, 학습 폴더 `runs/<이름>*`, WSL 데이터셋 `~/datasets/<이름>`. 설정은 첫
  프로젝트의 설정을 본떠(학습·추론 값 그대로) 이 자리들과 `classes`·`class_map`·`model.base` 만 바꿔 쓴다 — 주석은 옮기지 않는다.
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
import threading
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Callable, Iterable

import yaml

from . import config as _config
from . import classmap as _classmap
from .classmap import plan_classes
from .config import Config, resolve

PROJECTS_YAML = "projects.yaml"
ADDED_YAML = Path("data") / "projects_added.yaml"   # projects.yaml 옆(사용자 데이터 기준) — 머리말
PROJECT_CONFIG = "project.yaml"                    # data/<이름>/ 안의 설정 파일 이름
_NAME = re.compile(r"^[a-z0-9][a-z0-9_-]*$")     # 주소에 들어가므로 좁게 받는다
NAME_MAX = 40
TITLE_MAX = 60
# 새 프로젝트 이름으로 받지 않는 것 — 첫 프로젝트의 학습 폴더(runs/train*)와 겹친다
RESERVED = frozenset({"train", "runs", "models", "weights", "data", "export", "p", "api"})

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
        except (OSError, yaml.YAMLError) as exc:      # 만든 프로젝트 목록이 깨져도 원래 프로젝트는 떠야 한다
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
    """사람이 적은 가중치 경로 — 따옴표(탐색기의 '경로로 복사')를 떼고, 상대경로는 사용자 데이터 기준."""
    s = str(text or "").strip().strip('"').strip("'").strip()
    if not s:
        raise ValueError("가중치 파일 경로가 비어 있습니다")
    return resolve(Path(s).expanduser())


_NOT_DETECT = ("sam", "mobile_sam", "fastsam")      # weights/ 의 SAM 가중치 — 검출 모델이 아니다(이름으로 목록에서만 뺀다)


def weight_candidates(projects: Iterable[Project], limit: int = 200) -> list[dict]:
    """고를 만한 가중치 — 사용자 데이터의 weights/(사전학습)·models/(학습한 것, 두 단계 아래까지)와 프로젝트마다 쓰는 가중치.

    목록에서는 파일을 열지 않는다(클래스는 고른 뒤 `read_model_info` 로 읽는다). 여기 없는 파일은 화면에서 경로를 적는다.
    """
    root = _config.ROOT
    uses: dict[str, list[str]] = {}
    for pr in projects:
        for what, w in (("시작", pr.cfg.base_weights), ("운영", str(pr.cfg.weights))):
            p = resolve(w)
            if p.is_file():
                uses.setdefault(os.path.normcase(str(p.resolve())), []).append(f"{pr.title} {what}")
    found: list[Path] = []
    for folder, depth in ((root / "weights", 1), (root / "models", 3)):
        if folder.is_dir():
            for p in sorted(folder.rglob("*.pt")):
                if len(p.relative_to(folder).parts) <= depth and not p.name.lower().startswith(_NOT_DETECT):
                    found.append(p)
    for key in uses:
        if not any(os.path.normcase(str(f.resolve())) == key for f in found):
            found.append(Path(key))
    out = []
    seen: set[str] = set()
    for p in found[:limit]:
        key = os.path.normcase(str(p.resolve()))
        if key in seen:
            continue
        seen.add(key)
        st = p.stat()
        out.append({"path": _rel_to_root(p) or str(p), "size": st.st_size,
                    "mtime": datetime.fromtimestamp(st.st_mtime).isoformat(timespec="minutes"),
                    "uses": uses.get(key, [])})
    return out


def _sha256(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def _taken(projects: Iterable[Project]) -> dict[str, str]:
    """다른 프로젝트가 이미 쓰는 이름 → 무엇으로 쓰는지(학습 폴더·WSL 이름·데이터 폴더)."""
    out: dict[str, str] = {}
    for pr in projects:
        out.setdefault(pr.name, f"프로젝트 '{pr.title}' 의 이름")
        run = str(pr.cfg.get("train.overrides.name") or "train")
        out.setdefault(run, f"프로젝트 '{pr.title}' 의 학습 폴더(runs/{run})")
        wsl = str(pr.cfg.get("wsl.name") or "")
        if wsl:
            out.setdefault(wsl, f"프로젝트 '{pr.title}' 의 WSL 학습 이름")
        ds = str(pr.cfg.get("wsl.dataset") or "").rstrip("/").rsplit("/", 1)[-1]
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
    if isinstance(raw.get("wsl"), dict):
        wsl = dict(raw["wsl"])
        wsl["dataset"] = f"~/datasets/{name}"
        wsl["name"] = name
        raw["wsl"] = wsl
    raw["project"] = {"title": title, **record}
    return raw


_CONFIG_HEAD = """\
# 검수 UI '새 프로젝트' 로 만든 설정 ({when}). 첫 프로젝트의 설정({template})을 본떠 데이터·가중치 자리와
# classes·class_map·model.base 만 바꿨다(src/autolabel/projects.py 머리말 — 주석은 옮기지 않았다).
#   classes   순서 = 프로젝트 클래스 번호(박스가 이 번호를 든다). 뒤에만 붙일 것.
#   class_map 모델 클래스 이름 → 프로젝트 클래스 이름 — 시작 모델에서 이름을 바꿔 가져온 것만(이름이 같은 것은 저절로 이어진다).
#             모델 출력 번호는 적지 않는다 — 가중치를 바꾸면 그 모델의 names 로 다시 잇는다(src/autolabel/classmap.py).
"""


def _write_text(path: Path, text: str) -> None:
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(text, encoding="utf-8", newline="\n")
    os.replace(tmp, path)


def _register(added: Path, name: str, title: str, cfg_rel: str) -> None:
    items: list = []
    if added.exists():
        raw = yaml.safe_load(added.read_text(encoding="utf-8")) or {}
        items = list(raw.get("projects") or []) if isinstance(raw, dict) else []
    items.append({"name": name, "title": title, "config": cfg_rel})
    head = ("# 검수 UI '새 프로젝트' 로 만든 프로젝트 목록 (src/autolabel/projects.py). projects.yaml 뒤에 탭으로 붙는다.\n"
            "# 항목을 지우면 탭에서만 빠진다 — 데이터 폴더(data/<이름>/)·가중치(models/<이름>/)는 그대로 남는다.\n")
    added.parent.mkdir(parents=True, exist_ok=True)
    _write_text(added, head + yaml.safe_dump({"projects": items}, allow_unicode=True, sort_keys=False))


def create_project(*, name: str, title: str, weights: str, picks: list[dict], template: Config,
                   projects: list[Project], projects_yaml: Path | None = None,
                   read_info: Callable[[Path], dict] | None = None) -> tuple[Project, dict]:
    """새 프로젝트를 만들고 목록 파일에 덧붙인다. (프로젝트, 요약) — 요약은 화면에 보일 것(클래스·별칭·시작 가중치).

    picks 는 `classmap.plan_classes` 의 그것(프로젝트 순서대로 `{name, model}`). 틀린 값은 ValueError, 이미 있는 이름·폴더는
    FileExistsError — 어느 것이든 아무것도 쓰지 않는다. 도중에 실패하면 이번에 만든 폴더를 지운다(처음에 없던 것만이다).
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
        # 없는 파일·검출 모델이 아님 → FileNotFoundError·ValueError. 시험은 classmap.read_model_info 를 가짜로 바꾼다
        info = (read_info or _classmap.read_model_info)(src)
        classes, aliases = plan_classes(info["names"], picks)

        root = _config.ROOT
        data_dir, models_dir = root / "data" / name, root / "models" / name
        made: list[Path] = []
        try:
            data_dir.mkdir(parents=True)
            made.append(data_dir)
            rel = _rel_to_root(src)
            in_weights = rel is not None and rel.split("/", 1)[0] == "weights"
            if in_weights:
                base = rel
            else:
                models_dir.mkdir(parents=True)
                made.append(models_dir)
                shutil.copy2(src, models_dir / "start.pt")
                base = f"models/{name}/start.pt"
            when = datetime.now().astimezone().isoformat(timespec="seconds")
            record = {"created": when, "start_weights": rel or str(src), "start_sha256": _sha256(src),
                      "start_classes": len(info["names"])}
            raw = project_config(template, name=name, title=title, base=base, classes=classes,
                                 aliases=aliases, record=record)
            cfg_path = data_dir / PROJECT_CONFIG
            template_name = _rel_to_root(template.path) or template.path.name
            _write_text(cfg_path, _CONFIG_HEAD.format(when=when[:10], template=template_name)
                        + yaml.safe_dump(raw, allow_unicode=True, sort_keys=False))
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
