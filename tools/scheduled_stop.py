"""정해진 시각에 웹 UI 로 시작한 학습을 정상 중단한다.

    python tools/scheduled_stop.py 2026-09-10T06:30

이 세션이나 터미널이 닫혀도 계속 돌도록 분리해서 띄운다.

**웹 UI 의 [중단] 버튼과 같은 경로를 쓴다** (`POST /api/jobs/{id}/stop`). 그래서
Windows 학습이든 'WSL 학습' 버튼으로 시작한 학습이든 똑같이 멈춘다 — WSL 쪽은 서버가
그 요청을 받아 WSL 의 STOP 파일을 만든다. 다음 배치에서 멈추고 검증·저장한 뒤
resume.pt 를 남긴다.

운영 가중치는 건드리지 않는다 — 2026-11-16 부터 중단한 학습은 `models/best.pt` 로 올리지 않는다
(끝까지 간 학습만 `promote_weights()` 가 올린다). 이 도구로 멈춘 학습의 결과는 그 학습 폴더의 best.pt 에 있다.

**프로젝트 탭 서버(기본)에서는 프로젝트마다 API 주소가 따로다** (`/p/visible/api/...`).
그래서 `/api/projects` 로 목록을 받아 학습이 도는 프로젝트를 찾는다. `--config` 로 하나만
띄운 서버면 그 목록이 없으므로 루트(`/api/...`)를 본다. 예전에는 루트만 봐서, 탭 서버로
바뀐 뒤에는 '중단할 작업이 없다' 며 아무것도 멈추지 못했다(2026-09-23 수정).

CLI 로 돌리는 학습이면 이 스크립트 대신 정지 파일을 쓰면 된다 (`runs/STOP`).

**끝 코드** (2026-12-21 5차 전체 리뷰 P3-02 — 전에는 작업이 오류로 끝나도, 한 시간을 기다려도 안 끝나도 0 이었다):
`0` 멈춘 학습이 정상으로 끝났다(또는 멈출 학습이 없었다) · `1` 서버에 닿지 못했거나, 학습이 도는지 읽지 못한 프로젝트가 있다(몇 번 다시 해 본
뒤 — 2026-12-24 전체 리뷰: 서버는 답하는데 학습 중인 프로젝트의 상태만 500·시간 초과면, 아무것도 멈추지 못하고 0 이었다) · `2` 인자가 틀렸다 ·
`3` 멈춘 학습이 오류로 끝났다 · `4` 한 시간을 기다려도 끝나지 않았다 · `5` 서버가 중단 요청을 거절했다.
"""

from __future__ import annotations

import datetime as dt
import json
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

BASE = "http://127.0.0.1:7860"
ROOT = Path(__file__).resolve().parents[1]      # tools/ -> 저장소 루트
LOG = ROOT / "runs" / "scheduled_stop.log"


def log(msg: str) -> None:
    line = f"[{dt.datetime.now():%Y-%m-%d %H:%M:%S}] {msg}"
    print(line, flush=True)
    LOG.parent.mkdir(parents=True, exist_ok=True)
    with LOG.open("a", encoding="utf-8") as f:
        f.write(line + "\n")


TRAIN_KINDS = {"train", "resume", "train_wsl", "resume_wsl"}
OK, UNREACHABLE, USAGE, FAILED, TIMEOUT, REFUSED = 0, 1, 2, 3, 4, 5     # 끝 코드 (머리말)
RETRY_S = (10, 30, 60, 120)     # 멈출 시각에 상태를 못 읽은 곳이 있으면 이만큼씩 쉬며 다시 본다


def api(path: str, method: str = "GET"):
    req = urllib.request.Request(BASE + path, method=method)
    with urllib.request.urlopen(req, timeout=30) as r:
        return json.load(r)


def app_prefixes() -> list[str]:
    """앱 주소 앞부분들. 탭 서버면 ['/p/visible', ...], 단일 서버면 ['']."""
    try:
        return [p["base"].rstrip("/") for p in api("/api/projects")["projects"]]
    except urllib.error.HTTPError:          # 단일 설정 서버에는 /api/projects 가 없다
        return [""]
    except (urllib.error.URLError, TimeoutError, OSError):
        return []                           # 서버가 없다


def is_training(found: tuple[str, dict] | None) -> bool:
    return found is not None and found[1]["status"] == "running" and found[1]["kind"] in TRAIN_KINDS


def current_job() -> tuple[tuple[str, dict] | None, list[str]]:
    """((앱 주소 앞부분, 작업), 상태를 읽지 못한 곳들). 작업은 도는 학습이 있으면 그것, 없으면 가장 최근 작업 하나(없으면 None).
    **읽지 못한 곳이 있으면 '도는 학습이 없다' 고 할 수 없다** — 거기서 돌고 있을 수 있다."""
    prefixes = app_prefixes()
    if not prefixes:
        return None, [BASE]                 # 서버가 없다
    latest, unread = None, []
    for prefix in prefixes:
        try:
            job = api(f"{prefix}/api/state").get("job")
        except (urllib.error.URLError, TimeoutError, OSError) as exc:
            unread.append(f"{prefix or '/'} ({exc})")
            continue
        if not job:
            continue
        if is_training((prefix, job)):
            return (prefix, job), unread
        latest = latest or (prefix, job)
    return latest, unread


def job_status(prefix: str, job_id: int) -> dict | None:
    try:
        return api(f"{prefix}/api/jobs/{job_id}")
    except (urllib.error.URLError, TimeoutError, OSError):
        return None


def main() -> int:
    if len(sys.argv) < 2:
        print(__doc__)
        return USAGE
    try:
        target = dt.datetime.fromisoformat(sys.argv[1])
    except ValueError:
        print(f"시각을 읽지 못했습니다: {sys.argv[1]!r} — 예: 2026-09-10T06:30")
        return USAGE
    log(f"예약 중단 대기 시작 — 목표 {target:%Y-%m-%d %H:%M}")

    while True:
        now = dt.datetime.now()
        if now >= target:
            break
        remain = (target - now).total_seconds()
        # 한 시간마다 살아 있음을 남긴다. 마지막 구간은 촘촘히 본다.
        time.sleep(min(remain, 1800))
        if remain > 1800:
            found, unread = current_job()
            st = f"{found[0] or '/'} {found[1]['kind']} {found[1]['status']}" if found else "없음"
            log(f"대기 중 — 남은 {remain/3600:.1f}시간, 학습 상태 {st}"
                + (f", 읽지 못한 곳 {', '.join(unread)}" if unread else ""))

    for wait in (*RETRY_S, None):
        found, unread = current_job()
        if is_training(found) or not unread or wait is None:
            break
        log(f"상태를 읽지 못한 곳이 있습니다: {', '.join(unread)} — {wait}초 뒤 다시 봅니다.")
        time.sleep(wait)
    if not is_training(found):
        last = f"가장 최근 작업: {found[0] or '/'} {found[1]['kind']} {found[1]['status']}" if found else ""
        if unread:
            log(f"중단하지 못했습니다 — 도는 학습을 찾지 못했지만 상태를 읽지 못한 곳이 있어 학습이 없다고 할 수 없습니다: {', '.join(unread)}"
                f"{f' ({last})' if last else ''}. 수동으로 확인하세요.")
            return UNREACHABLE
        log(f"도는 학습이 없습니다 ({last or '작업이 하나도 없습니다'}). 아무것도 하지 않습니다.")
        return OK
    prefix, job = found

    log(f"작업 {job['id']} ({prefix or '/'} {job['kind']}) 중단 요청 — 현재 진행: {(job.get('progress') or '')[:80]}")
    try:
        api(f"{prefix}/api/jobs/{job['id']}/stop", method="POST")
    except urllib.error.HTTPError as exc:            # 그사이 끝났다(409) 등 — 무엇이 거절됐는지 남긴다
        log(f"서버가 중단 요청을 거절했습니다 — HTTP {exc.code}")
        return REFUSED
    except (urllib.error.URLError, TimeoutError, OSError) as exc:
        log(f"중단 요청을 보내지 못했습니다 — {type(exc).__name__}: {exc}")
        return UNREACHABLE

    # 진행 중이던 epoch 과 최종 검증이 끝날 때까지 기다린다.
    deadline = time.time() + 3600
    reached = True
    while time.time() < deadline:
        time.sleep(30)
        got = job_status(prefix, job["id"])
        reached = got is not None
        job = got or job
        if job["status"] != "running":
            break
    if job["status"] != "running":
        log(f"중단 완료 — 상태 {job['status']}")
        if job.get("result"):
            log(f"결과: {json.dumps(job['result'], ensure_ascii=False)[:400]}")
        if job.get("error"):
            log(f"오류: {job['error']}")
        return FAILED if job["status"] == "error" else OK
    if not reached:
        log("1시간 동안 서버에 닿지 못해 학습이 끝났는지 모릅니다. 수동으로 확인하세요.")
        return UNREACHABLE
    log("1시간을 기다렸으나 아직 종료되지 않았습니다. 수동으로 확인하세요.")
    return TIMEOUT


if __name__ == "__main__":
    raise SystemExit(main())
