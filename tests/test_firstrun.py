"""처음 실행 — 빈 사용자 데이터 폴더에 기본 설정을 만든다 (firstrun.py — 포터블 0.3, 2026-12-12 리뷰 07).

그 전에는 빈 폴더를 `LAL_USER_DATA` 로 주면 모든 명령이 '설정 파일을 찾을 수 없습니다' 로 멈췄다. 지키는 것:
- 빈(또는 없는) 폴더에는 `defaults/` 의 config.yaml·projects.yaml 을 그대로 옮겨 쓰고, 그 설정으로 명령·검수 서버가 돈다.
- 개발 모드의 저장소 자체, 비어 있지 않은 폴더에는 아무것도 쓰지 않는다. 이미 설정이 있으면 손대지 않는다.
- 기본 설정의 학습·추론 값은 개발 설정(저장소의 config.yaml)과 같다 — 키를 더하거나 값을 바꾸면 둘 다(다른 것은 이 PC 에 묶인 값뿐).
"""

from __future__ import annotations

import os
import subprocess
import sys
import tomllib
from pathlib import Path

import pytest
import yaml

from autolabel import firstrun
from autolabel.config import Config
from autolabel.paths import ENV_USER_DATA, AppPaths
from helpers import ROOT

DEFAULTS = ROOT / "src" / "autolabel" / "defaults"
# 개발 설정과 다르게 두는 값 — 이 PC 에 묶인 것(데이터 자리·출발 가중치·장치·WSL 환경)만
LOCAL_ONLY = {"data", "model.base", "model.device", "wsl"}


def _app(user: Path, source: Path | None = None) -> AppPaths:
    return AppPaths(install_dir=ROOT, resource_dir=ROOT / "src" / "autolabel", user_data_dir=user, source_dir=source)


def _flat(d: dict, prefix: str = "") -> dict:
    out = {}
    for k, v in d.items():
        key = f"{prefix}{k}"
        if isinstance(v, dict):
            out.update(_flat(v, key + "."))
        else:
            out[key] = v
    return out


def _local(key: str) -> bool:
    return any(key == p or key.startswith(p + ".") for p in LOCAL_ONLY)


# ------------------------------------------------------------------ 쓰기

def test_an_empty_folder_gets_the_default_settings(tmp_path):
    user = tmp_path / "UserData"                       # 포터블 폴더의 UserData/ 는 처음에 없다
    app = _app(user)
    assert firstrun.needs_setup(app)
    written = firstrun.setup_user_data(app)
    assert [p.name for p in written] == ["config.yaml", "projects.yaml"]
    for p in written:
        assert p.read_bytes() == (DEFAULTS / p.name).read_bytes()
    assert sorted(p.name for p in user.iterdir()) == ["config.yaml", "projects.yaml"]   # 데이터 폴더는 만들지 않는다
    assert not firstrun.needs_setup(app) and firstrun.setup_user_data(app) == []        # 두 번째는 아무것도 안 한다


def test_os_files_alone_still_count_as_empty(tmp_path):
    (tmp_path / "desktop.ini").write_text("x", encoding="utf-8")
    (tmp_path / ".DS_Store").write_bytes(b"x")
    assert [p.name for p in firstrun.setup_user_data(_app(tmp_path))] == ["config.yaml", "projects.yaml"]


def test_a_write_cut_short_leaves_no_half_written_setting(tmp_path, monkeypatch):
    """처음 실행이 config.yaml 을 쓰다 멈추면 (2026-12-18 Gemini 리뷰) — 전에는 제 이름에 바로 써서(`x`) 반쪽 파일이 남았고, 다음
    실행은 '설정이 있다' 로 보고 깨진 설정을 읽었다(같은 때 다른 실행이 읽어도 반쪽). 이제 옆 이름에 다 쓴 뒤 옮긴다."""
    import builtins

    class HalfWriter:
        def __init__(self, f):
            self.f = f

        def write(self, data):
            self.f.write(data[: len(data) // 2])
            raise OSError("disk full")

        def __enter__(self):
            return self

        def __exit__(self, *exc):
            self.f.close()

    user = tmp_path / "UserData"
    with monkeypatch.context() as m:                                    # 이 블록에서만 갈아 끼운다(다른 픽스처의 것은 그대로)
        m.setattr(firstrun, "open", lambda path, mode="r", *a, **k: HalfWriter(builtins.open(path, mode, *a, **k)), raising=False)
        with pytest.raises(OSError, match="disk full"):
            firstrun.setup_user_data(_app(user))
    assert list(user.iterdir()) == []                                  # 반쪽 config.yaml 도, 쓰던 옆 이름도 없다
    assert firstrun.needs_setup(_app(user))
    written = firstrun.setup_user_data(_app(user))                     # 다시 실행하면 그대로 처음부터
    assert [p.read_bytes() for p in written] == [(DEFAULTS / n).read_bytes() for n in firstrun.FILES]


def test_another_first_run_still_writing_does_not_make_the_folder_look_used(tmp_path):
    """동시에 처음 실행한 다른 쪽이 옆 이름에 쓰는 중이면 그 파일은 '다른 것' 이 아니다 — 거절하지 않고, 먼저 놓은 쪽 것은 덮지 않는다."""
    (tmp_path / ".config.yaml.firstrun-1f2e3d4c.tmp").write_bytes(b"half")
    (tmp_path / "projects.yaml").write_bytes(b"# other run\n")          # 다른 쪽이 먼저 놓았다(config.yaml 은 아직)
    with pytest.raises(firstrun.FirstRunRefused):
        firstrun.setup_user_data(_app(tmp_path))                        # projects.yaml 만 있는 반쯤 된 폴더는 그대로 거절
    (tmp_path / "projects.yaml").unlink()
    written = firstrun.setup_user_data(_app(tmp_path))
    assert [p.name for p in written] == ["config.yaml", "projects.yaml"]
    assert firstrun._publish(tmp_path / "config.yaml", b"other") is False        # 이미 있으면 덮지 않는다
    assert (tmp_path / "config.yaml").read_bytes() == (DEFAULTS / "config.yaml").read_bytes()
    assert sorted(p.name for p in tmp_path.iterdir()) == [".config.yaml.firstrun-1f2e3d4c.tmp", "config.yaml", "projects.yaml"]


def test_a_folder_with_other_things_is_left_alone(tmp_path):
    (tmp_path / "my_photos").mkdir()
    (tmp_path / "notes.txt").write_text("x", encoding="utf-8")
    with pytest.raises(firstrun.FirstRunRefused, match="다른 것이 있습니다"):
        firstrun.setup_user_data(_app(tmp_path))
    assert sorted(p.name for p in tmp_path.iterdir()) == ["my_photos", "notes.txt"]


def test_a_half_made_folder_is_left_alone(tmp_path):
    """projects.yaml 만 있고 config.yaml 이 없는 폴더 — 사람이 볼 일이다(덮지 않는다)."""
    (tmp_path / "projects.yaml").write_text("projects: []\n", encoding="utf-8")
    with pytest.raises(firstrun.FirstRunRefused):
        firstrun.setup_user_data(_app(tmp_path))
    assert (tmp_path / "projects.yaml").read_text(encoding="utf-8") == "projects: []\n"
    assert not (tmp_path / "config.yaml").exists()


def test_the_source_repository_is_never_filled_with_defaults(tmp_path):
    """개발 모드에서 저장소의 config.yaml 이 없어졌으면 git 으로 되살릴 일이다 — 기본 설정으로 덮지 않는다."""
    with pytest.raises(firstrun.FirstRunRefused, match="git"):
        firstrun.setup_user_data(_app(tmp_path, source=tmp_path))
    assert list(tmp_path.iterdir()) == []


def test_an_existing_setting_is_never_touched(tmp_path):
    (tmp_path / "config.yaml").write_text("classes: [a]\n", encoding="utf-8")
    assert firstrun.setup_user_data(_app(tmp_path)) == []
    assert (tmp_path / "config.yaml").read_text(encoding="utf-8") == "classes: [a]\n"


def test_a_broken_install_says_so(tmp_path):
    app = AppPaths(install_dir=tmp_path, resource_dir=tmp_path / "res", user_data_dir=tmp_path / "u", source_dir=None)
    with pytest.raises(firstrun.FirstRunRefused, match="설치가 깨졌다"):
        firstrun.setup_user_data(app)
    assert not (tmp_path / "u").exists()


# ------------------------------------------------------------------ 기본 설정의 값

def test_the_defaults_match_the_development_settings():
    """학습·추론·검수 값은 개발 설정과 같다 — 다른 것은 LOCAL_ONLY 뿐. config.yaml 에 키를 더하면 기본 설정에도 넣을 것."""
    dev = _flat(yaml.safe_load((ROOT / "config.yaml").read_text(encoding="utf-8")))
    new = _flat(yaml.safe_load((DEFAULTS / "config.yaml").read_text(encoding="utf-8")))
    assert {k for k in dev if not _local(k)} == {k for k in new if not _local(k)}
    assert {k: v for k, v in new.items() if not _local(k)} == {k: v for k, v in dev.items() if not _local(k)}
    assert {k for k in dev if k.startswith("wsl.")} == {k for k in new if k.startswith("wsl.")}
    # 값이 달라도 되는 키도 **있기는 해야** 한다 — 출발 가중치가 빠지면 학습이 말없이 코드 기본값 yolo26s.pt 로 돈다(Config.base_weights)
    for key in ("model.base", "model.device"):
        assert dev.get(key) not in (None, "") and new.get(key) not in (None, ""), key


def test_the_defaults_are_portable(tmp_path):
    raw = yaml.safe_load((DEFAULTS / "config.yaml").read_text(encoding="utf-8"))
    assert raw["model"]["device"] == "auto"
    # 개발 설정의 출발 가중치는 git 밖의 파일이라(2026-12-16) 그대로 옮겨 오면 처음 쓰는 사람의 학습·첫 자동 라벨링이 멈춘다 —
    # Ultralytics 가 받아 올 수 있는 공식 이름이어야 한다
    assert raw["model"]["base"] == "weights/yolo26m.pt"
    assert raw["wsl"]["enabled"] is False
    assert raw["server"]["host"] == "127.0.0.1"
    for key, value in raw["data"].items():                # 데이터는 전부 사용자 데이터 폴더 안의 상대경로
        if isinstance(value, str):
            assert not Path(value).is_absolute() and value.startswith("data/main/"), key
    for key in ("python", "project", "dataset"):          # WSL 학습이 받는 꼴(wsl_train.WslSettings — 켜면 바로 쓸 수 있게)
        assert raw["wsl"][key].startswith(("/", "~/")), key
    projects = yaml.safe_load((DEFAULTS / "projects.yaml").read_text(encoding="utf-8"))["projects"]
    assert [p["config"] for p in projects] == ["config.yaml"]
    (tmp_path / "config.yaml").write_bytes((DEFAULTS / "config.yaml").read_bytes())
    cfg = Config.load(tmp_path / "config.yaml")
    from autolabel import tiling

    tiling.settings(cfg)                                  # 설정 검사를 지난다(틀리면 ValueError)
    tiling.plain_class_iou(cfg)


def test_the_defaults_ship_with_the_package():
    meta = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))
    assert "defaults/*" in meta["tool"]["setuptools"]["package-data"]["autolabel"]
    assert sorted(p.name for p in DEFAULTS.iterdir()) == sorted(firstrun.FILES)


# ------------------------------------------------------------------ 실제 실행 (새 프로세스 — APP 은 import 때 정해진다)

def _run(user: Path, code: str) -> subprocess.CompletedProcess:
    env = {**os.environ, ENV_USER_DATA: str(user), "PYTHONIOENCODING": "utf-8"}
    return subprocess.run([sys.executable, "-c", code], cwd=ROOT, env=env, capture_output=True, text=True,
                          encoding="utf-8", timeout=240)


SMOKE = r"""
import sys
sys.path.insert(0, 'src')
from autolabel.cli import main
rc = main(['status'])
print('RC', rc)
if rc == 0:
    from fastapi.testclient import TestClient
    from autolabel.projects import load_projects
    from autolabel.server import create_multi_app
    projects = load_projects()
    print('PROJECTS', [p.name for p in projects])
    with TestClient(create_multi_app(projects, bind_host='127.0.0.1'), base_url='http://127.0.0.1:7860') as c:
        r = c.get('/', follow_redirects=False)
        print('ROOT', r.status_code, r.headers.get('location'))
        print('STATE', c.get('/p/main/api/state').status_code)
"""


def test_a_first_run_in_an_empty_folder_starts_the_commands_and_the_server(tmp_path):
    user = tmp_path / "empty"
    user.mkdir()
    out = _run(user, SMOKE)
    assert out.returncode == 0, out.stderr[-2000:]
    assert "[처음 실행]" in out.stdout and "RC 0" in out.stdout, out.stdout[-2000:]
    assert "PROJECTS ['main']" in out.stdout
    assert "ROOT 307 /p/main/" in out.stdout and "STATE 200" in out.stdout
    assert (user / "config.yaml").read_bytes() == (DEFAULTS / "config.yaml").read_bytes()
    assert (user / "data" / "main" / "labeling.db").is_file()
    again = _run(user, "import sys; sys.path.insert(0, 'src'); from autolabel.cli import main; print('RC', main(['status']))")
    assert "RC 0" in again.stdout and "[처음 실행]" not in again.stdout


def test_a_first_run_in_a_folder_with_other_things_stops_without_writing(tmp_path):
    user = tmp_path / "busy"
    user.mkdir()
    (user / "keep.txt").write_text("x", encoding="utf-8")
    out = _run(user, "import sys; sys.path.insert(0, 'src'); from autolabel.cli import main; print('RC', main(['status']))")
    assert "RC 1" in out.stdout, out.stdout + out.stderr
    assert "다른 것이 있습니다" in out.stderr
    assert sorted(p.name for p in user.iterdir()) == ["keep.txt"]
