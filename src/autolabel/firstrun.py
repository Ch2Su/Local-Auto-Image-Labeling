"""처음 실행 — 사용자 데이터 폴더에 설정이 없으면 기본 설정을 만든다 (포터블 0.3, 2026-12-12 리뷰 07).

빈 폴더를 `LAL_USER_DATA` 로 주거나 포터블 폴더의 `UserData/` 가 아직 없을 때, 그 전에는 '설정 파일을 찾을 수 없습니다' 로 멈췄다.
여기서는 프로그램에 딸린 기본 설정(`<리소스>/defaults/` 의 `config.yaml`·`projects.yaml`)을 그 폴더에 옮겨 쓴다 — 데이터 폴더(DB·
미라벨 …)는 쓰지 않는다. 그것은 설정을 읽은 뒤 저장소(`Store`)·스캔이 늘 하던 대로 만든다.

**쓰지 않는 때** (`FirstRunRefused` — 무엇을 할지 말한다):
- 개발 모드에서 사용자 데이터가 소스 저장소 자체일 때 — 저장소의 config.yaml 이 없어진 것이니 git 으로 되살릴 일이다(기본 설정으로
  덮으면 개발 설정과 다른 파일이 저장소에 생긴다).
- 폴더가 비어 있지 않을 때(OS 가 만드는 숨김 파일 `IGNORED` 만 있으면 빈 것으로 본다) — 엉뚱한 폴더를 가리켰을 때 그 안에 설정·
  데이터 폴더를 흩뿌리지 않게. projects.yaml 만 있고 config.yaml 이 없는 반쯤 된 폴더도 여기에 든다(사람이 볼 일이다).

설정을 부르는 쪽은 `cli.main` 하나다 — `--config` 를 주지 않은 명령이 기본 자리(`config.DEFAULT_CONFIG`)에 설정이 없을 때만 부른다.
파일은 하나씩 '없을 때만 만들기'(`x`) 로 쓴다 — 두 프로세스가 동시에 처음 실행해도 한쪽 것을 덮지 않는다.
"""

from __future__ import annotations

from pathlib import Path

from .paths import APP, AppPaths

DEFAULTS_DIR = "defaults"                       # 리소스 폴더 안 — pyproject 의 package-data 에 넣었다
FILES = ("config.yaml", "projects.yaml")        # 옮겨 쓰는 순서 — config.yaml 이 마지막이면 반쯤 쓴 폴더로 보이니 먼저
IGNORED = frozenset({".DS_Store", "desktop.ini", "Thumbs.db", ".localized"})


class FirstRunRefused(RuntimeError):
    """기본 설정을 쓰지 않았다 — 까닭과 할 일을 담는다."""


def needs_setup(app: AppPaths = APP) -> bool:
    """사용자 데이터 폴더에 config.yaml 이 없는가."""
    return not (app.user_data_dir / "config.yaml").exists()


def defaults_dir(app: AppPaths = APP) -> Path:
    return app.resource_dir / DEFAULTS_DIR


def setup_user_data(app: AppPaths = APP) -> list[Path]:
    """기본 설정을 사용자 데이터 폴더에 쓰고 쓴 파일을 돌려준다. 이미 config.yaml 이 있으면 아무것도 안 하고 []."""
    user = app.user_data_dir
    if not needs_setup(app):
        return []
    if app.source_dir is not None and _same(user, app.source_dir):
        raise FirstRunRefused(
            f"저장소의 설정 파일이 없습니다: {user / 'config.yaml'} — 개발 모드에서는 기본 설정을 만들지 않습니다"
            "(git 으로 되살릴 것: git checkout -- config.yaml)")
    if user.exists():
        if not user.is_dir():
            raise FirstRunRefused(f"사용자 데이터 자리가 폴더가 아닙니다: {user}")
        others = sorted(p.name for p in user.iterdir() if p.name not in IGNORED)
        if others:
            shown = ", ".join(others[:5]) + (" …" if len(others) > 5 else "")
            raise FirstRunRefused(
                f"사용자 데이터 폴더에 설정(config.yaml)이 없는데 다른 것이 있습니다: {user} ({shown}) — 기본 설정을 만들지 않습니다. "
                "빈 폴더를 주거나(LAL_USER_DATA) 그 폴더에 config.yaml 을 넣을 것")
    src = defaults_dir(app)
    missing = [name for name in FILES if not (src / name).is_file()]
    if missing:
        raise FirstRunRefused(f"프로그램에 딸린 기본 설정이 없습니다: {src} ({', '.join(missing)}) — 설치가 깨졌다")
    user.mkdir(parents=True, exist_ok=True)
    written = []
    for name in FILES:
        dest = user / name
        data = (src / name).read_bytes()
        try:
            with open(dest, "xb") as f:            # 없을 때만 — 그사이 다른 프로세스가 쓴 것은 덮지 않는다
                f.write(data)
        except FileExistsError:
            continue
        written.append(dest)
    return written


def _same(a: Path, b: Path) -> bool:
    try:
        return a.resolve() == b.resolve() or (a.exists() and b.exists() and a.samefile(b))
    except OSError:
        return False
