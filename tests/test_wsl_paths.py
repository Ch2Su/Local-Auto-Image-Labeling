"""WSL 스크립트가 저장소 자리를 스스로 구하는가 (2026-11-28 — Grok 리뷰를 대조하다 찾음).

노트북에서는 저장소가 E: 라 WSL 에서 `/mnt/e/local_auto_labeling` 이었고, 스크립트 몇 곳이 그 경로를 그대로 적어 두었다:
`wsl/sync_dataset.sh` 의 기본 원본(인자 없이 돌리면 데스크탑에서 '데이터셋이 없습니다'), `wsl/train_wsl.py` 의 안내 두 줄(동기화
명령·학습 뒤 가중치 복사 명령 — 11-27 의 n·m 1280 학습 로그에도 틀린 경로가 찍혔다). 웹 UI 의 WSL 버튼은 경로를 넘겨서
(`wsl_train.to_linux`) 영향이 없었고, 손으로 돌릴 때만 틀렸다. 이제 스크립트가 제 자리에서 저장소를 구한다.
"""

from __future__ import annotations

import ast
import re
import sys

from helpers import ROOT

sys.path.insert(0, str(ROOT / "wsl"))
import train_wsl as T  # noqa: E402

WSL = ROOT / "wsl"


def test_train_wsl_points_at_its_own_repository_when_the_dataset_is_missing(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(sys, "argv", ["train_wsl.py", "--project", str(tmp_path / "runs"),
                                      "--data", str(tmp_path / "none" / "data.yaml")])
    assert T.main() == 1
    out = capsys.readouterr().out
    assert str(T.REPO / "wsl" / "sync_dataset.sh") in out and "/mnt/e" not in out
    assert T.REPO == ROOT


def test_no_wsl_script_runs_with_a_fixed_drive_path():
    """주석·머리말의 예시(노트북 /mnt/e/…)는 괜찮다 — 실행되는 글자(파이썬 문자열·셸 명령 줄)에 드라이브가 박혀 있으면 안 된다."""
    found = []
    for p in sorted(WSL.glob("*.py")):
        tree = ast.parse(p.read_text(encoding="utf-8"))
        docs = {id(n.body[0].value) for n in ast.walk(tree)
                if isinstance(n, (ast.Module, ast.FunctionDef, ast.ClassDef)) and n.body
                and isinstance(n.body[0], ast.Expr) and isinstance(n.body[0].value, ast.Constant)}
        for node in ast.walk(tree):
            if isinstance(node, ast.Constant) and isinstance(node.value, str) and id(node) not in docs \
                    and re.search(r"/mnt/[a-z]/", node.value):
                found.append(f"{p.name}:{node.lineno}")
    for p in sorted(WSL.glob("*.sh")):
        for n, line in enumerate(p.read_text(encoding="utf-8").splitlines(), 1):
            if not line.lstrip().startswith("#") and re.search(r"/mnt/[a-z]/", line):
                found.append(f"{p.name}:{n}")
    assert found == []


def test_sync_dataset_defaults_to_the_dataset_next_to_itself():
    text = (WSL / "sync_dataset.sh").read_text(encoding="utf-8")
    assert re.search(r'^REPO="\$\(cd "\$\(dirname "\$\{BASH_SOURCE\[0\]\}"\)/\.\." && pwd\)"', text, re.M)
    assert re.search(r'^SRC="\$\{1:-\$REPO/data/visible/dataset\}"', text, re.M)


# ───────────── 2026-11-29 Gemini 리뷰 #1·#14 — 셸을 거치지 않는 WSL 명령, data.yaml 의 path ─────────────

def test_wsl_commands_run_without_a_shell(monkeypatch):
    """WSL 안의 명령은 `--exec` 로(셸 없이) — `--` 는 남은 명령줄을 bash 에 글자로 넘겨 `p(1).pt` 에서 문법 오류가 나고 `$(...)` 를
    실행했다(이 PC 의 WSL 로 확인). 인자는 하나씩 그대로 간다. 홈 경로를 묻는 것도 같다(셸이 필요한 곳은 `sh -c` 를 직접 준다)."""
    from types import SimpleNamespace

    from autolabel import wsl_train

    s = wsl_train.WslSettings(distro="Ubuntu", python="/py", project="/runs", dataset="/data/a (1)", name="n",
                              workers=1, cache="ram")
    cmd = s.cmd("bash", "/x/sync.sh", "/mnt/c/a b/p(1)", "x$(id)y;z")
    assert cmd[1:4] == ["-d", "Ubuntu", "--exec"] and "--" not in cmd
    assert cmd[4:] == ["bash", "/x/sync.sh", "/mnt/c/a b/p(1)", "x$(id)y;z"]
    seen = []
    monkeypatch.setattr(wsl_train, "_home_cache", {})
    monkeypatch.setattr(wsl_train.subprocess, "run",
                        lambda args, **kw: seen.append(args) or SimpleNamespace(returncode=0, stdout=b"/home/u\n", stderr=b""))
    assert wsl_train._wsl_home("Ubuntu") == "/home/u"
    assert seen[0][3:] == ["--exec", "sh", "-c", "echo $HOME"]


def _git_bash():
    import shutil
    from pathlib import Path

    if sys.platform != "win32":
        return shutil.which("bash")
    p = Path(r"C:\Program Files\Git\bin\bash.exe")             # Windows 의 bash 는 WSL 것일 수 있어 Git 의 것만
    return str(p) if p.exists() else None


def test_sync_writes_any_folder_name_into_data_yaml_as_a_quoted_path(tmp_path):
    """sync_dataset.sh 가 data.yaml 의 path 를 WSL 폴더로 바꾸는 줄 — 그 줄들을 떼어 bash 로 돌린다(rsync 는 안 씀). 폴더 이름의
    `&`·`|`·역슬래시·`'`·`#`·`: ` 가 그대로 YAML 문자열로 읽혀야 한다(전에는 sed 의 바꿀 글자에 그대로 넣어 `&` 가 '찾은 글자' 로
    바뀌고 `|` 에서 sed 가 깨졌으며, `#`·`: ` 는 YAML 이 다르게 읽었다). Git Bash 가 없는 Windows 에서는 줄 모양만 본다."""
    import subprocess

    import yaml

    text = (WSL / "sync_dataset.sh").read_text(encoding="utf-8")
    assert 'sed -i "s|^path:' not in text
    lines = text.splitlines()
    start = next(i for i, ln in enumerate(lines) if ln.startswith('dst_abs="$DST"'))
    end = next(i for i in range(start, len(lines)) if lines[i].startswith('mv "$tmp" "$DST/data.yaml"'))
    block = "\n".join(lines[start:end + 1])
    assert "ENVIRON[" in block and 'DST_PATH="$dst_abs"' in block
    bash = _git_bash()
    if bash is None:
        return
    for name in ("plain", "a&b|c", "it's #1", "x: y", "back" + chr(92) + "slash"):
        dst = tmp_path / f"d{abs(hash(name))}"
        dst.mkdir()
        (dst / "data.yaml").write_text("path: C:/old/dataset\ntrain: train.txt\n", encoding="utf-8")
        want = f"/home/u/datasets/{name}"
        script = tmp_path / "run.sh"
        script.write_text("set -euo pipefail\ncd \"$1\"\nDST=\"$2\"\n" + block.replace('"$DST/data.yaml"', '"data.yaml"')
                          .replace('tmp="$DST/data.yaml.tmp"', 'tmp="data.yaml.tmp"') + "\n", encoding="utf-8", newline="\n")
        done = subprocess.run([bash, str(script), str(dst), want], capture_output=True, text=True, encoding="utf-8")
        assert done.returncode == 0, done.stderr
        got = yaml.safe_load((dst / "data.yaml").read_text(encoding="utf-8"))
        assert got == {"path": want, "train": "train.txt"}, name
    # 상대경로로 준 DST 는 지금 폴더를 붙여 적는다 (2026-12-01, Gemini 리뷰 묶음 10 — Ultralytics 는 상대 path 를 제 datasets_dir
    # 기준으로 읽는다). 블록은 data.yaml 을 지금 폴더에서 찾으므로 DST 글자만 상대경로로 준다
    rel = tmp_path / "rel"
    rel.mkdir()
    (rel / "data.yaml").write_text("path: C:/old/dataset\ntrain: train.txt\n", encoding="utf-8")
    done = subprocess.run([bash, str(script), str(rel), "datasets/x"], capture_output=True, text=True, encoding="utf-8")
    assert done.returncode == 0, done.stderr
    got = yaml.safe_load((rel / "data.yaml").read_text(encoding="utf-8"))["path"]
    assert got.startswith("/") and got.endswith("/rel/datasets/x"), got


def test_wsl_paths_must_be_absolute_and_unc_paths_are_refused(monkeypatch, tmp_path):
    """WSL 경로의 가장자리 (2026-11-29, Gemini 리뷰) — 설정의 '~other' 는 /home/<나>other 로, 상대경로는 wsl.localhost 아래의 '<배포판><이름>'
    으로 깨졌다. 이제 절대경로(/…)·~·~/… 만 받는다. 드라이브 글자가 없는 Windows 경로(네트워크 공유)는 /mnt/<드라이브> 로 바꿀 수
    없어 IndexError 대신 알린다."""
    import pytest

    from autolabel import wsl_train
    from autolabel.config import Config

    monkeypatch.setattr(wsl_train, "_wsl_home", lambda distro: "/home/u")
    ok = wsl_train.WslSettings.from_cfg(Config({"wsl": {"dataset": "~/d", "project": "/runs", "python": "~"}}, tmp_path / "c.yaml"))
    assert (ok.dataset, ok.project, ok.python) == ("/home/u/d", "/runs", "/home/u")
    for bad in ("~other/d", "datasets/x"):
        with pytest.raises(RuntimeError, match="절대경로"):
            wsl_train.WslSettings.from_cfg(Config({"wsl": {"dataset": bad}}, tmp_path / "c.yaml"))
    with pytest.raises(ValueError, match="드라이브"):
        wsl_train.to_linux(chr(92) * 2 + "server" + chr(92) + "share" + chr(92) + "x")


def test_sync_drops_the_old_picture_cache_before_copying():
    """사본에 남은 .npy(지난 학습의 cache: disk)를 복사하기 전에 지우는가 — Ultralytics 의 load_image 는 .npy 가 있으면 캐시 설정과
    상관없이 읽고, rsync 는 .npy 를 빼고 맞추니(--exclude 는 --delete 로도 안 지운다) 그림을 바꿔도 지문은 같은 채 옛 픽셀로
    학습했다(2026-12-20 4차 전체 리뷰 P1-05). .sh 는 돌리지 않고 글자로 본다(tests/CLAUDE.md)."""
    lines = [s.strip() for s in (WSL / "sync_dataset.sh").read_text(encoding="utf-8").splitlines()
             if s.strip() and not s.strip().startswith("#")]
    drop = next(k for k, s in enumerate(lines) if s.startswith('find "$DST/images"') and "-name '*.npy' -delete" in s)
    first_copy = next(k for k, s in enumerate(lines) if s.startswith("rsync"))
    assert drop < first_copy
    assert not any(s.startswith(("if ", "elif ")) for s in lines[drop - 1:drop])          # 조건 없이 늘 지운다


def test_sync_stops_when_the_old_picture_cache_cannot_be_removed():
    """옛 그림 캐시(.npy)를 못 지우면(권한·잠김) 복사·학습으로 넘어가지 않고 멈춘다 — `set -e` 가 find 의 실패를 받게 오류를 버리지
    않는다. 전에는 `2>/dev/null || true` 로 삼켜 옛 캐시가 남은 채 학습이 옛 픽셀을 읽었다(2026-12-21 Gemini 묶음 21 P2). 첫 복사에서는
    images/ 가 아직 없으니 먼저 만든다(없는 폴더의 find 도 실패다). .sh 는 돌리지 않고 글자로 본다(tests/CLAUDE.md)."""
    lines = [s.strip() for s in (WSL / "sync_dataset.sh").read_text(encoding="utf-8").splitlines()
             if s.strip() and not s.strip().startswith("#")]
    assert "set -euo pipefail" in lines
    drop = next(k for k, s in enumerate(lines) if s.startswith('find "$DST/images"') and "-name '*.npy' -delete" in s)
    assert "2>/dev/null" not in lines[drop] and "||" not in lines[drop], lines[drop]
    made = next(k for k, s in enumerate(lines) if s == 'mkdir -p "$DST/images"')
    assert made < drop


class _BrokenPipe:
    """첫 조각은 주고 둘째 읽기에서 OSError 를 내는 출력 — 9P·파이프가 끊긴 흉내."""

    def __init__(self) -> None:
        self.reads = 0

    def read1(self, n: int) -> bytes:
        self.reads += 1
        if self.reads == 1:
            return "에폭 1/3 끝\n".encode()
        raise OSError(5, "입출력 오류")


class _Proc:
    def __init__(self, *_a, **_k) -> None:
        self.stdout = _BrokenPipe()
        self.polls = 0
        self.terminated = False

    def poll(self):
        self.polls += 1
        return 0 if self.polls >= 3 else None                     # 읽기가 끊긴 뒤에도 잠깐 더 돈다

    def wait(self):
        return 0

    def terminate(self):
        self.terminated = True


def test_a_reader_that_fails_does_not_leave_the_job_running_forever(monkeypatch, capsys):
    """2026-12-21 5차 전체 리뷰 P2-10 — WSL 출력을 읽는 스레드가 예외로 멈추면 끝 표시(None)를 넣지 않아, 고리가 프로세스가 끝난 뒤에도
    0.5초마다 영영 돌았다(작업이 '진행 중' 으로 남아 GPU 자리를 쥠). 이제 끝 표시는 늘 넣고, 알린 뒤 프로세스가 끝날 때까지 중단을 받으며
    기다린다."""
    import threading
    from types import SimpleNamespace

    from autolabel import wsl_train

    monkeypatch.setattr(wsl_train.subprocess, "Popen", _Proc)
    done: list = []
    job = SimpleNamespace(cancel_requested=False)
    th = threading.Thread(target=lambda: done.append(wsl_train._stream(["wsl"], job)), daemon=True)
    th.start()
    th.join(15)
    assert done, "읽기가 끊긴 뒤 _stream 이 끝나지 않았다"
    code, tail, cancelled = done[0]
    assert (code, cancelled) == (0, False) and "에폭 1/3 끝" in tail
    said = capsys.readouterr().out
    assert said.count("[경고] WSL 출력을 읽지 못하고 있습니다(OSError") == 1 and "중단은 그대로" not in said


class _Flaky:
    """진짜 파이프를 감싸 정해 둔 차례의 읽기만 OSError 로 어긋내는 출력."""

    def __init__(self, pipe, bad: set[int]) -> None:
        self.pipe, self.bad, self.reads = pipe, bad, 0

    def read1(self, n: int) -> bytes:
        self.reads += 1
        if self.reads in self.bad:
            raise OSError(1450, "시스템 자원이 모자랍니다")
        return self.pipe.read1(n)


def _run_flaky(monkeypatch, child: str, bad: set[int], *, stop=None) -> tuple:
    """파이썬 자식을 진짜로 띄워 `_stream` 으로 읽는다 — 20초 안에 끝나지 않으면 (None, …). stop 을 주면 바로 중단을 요청하고, 요청을 받을 때
    그 파일을 만든다(WSL 쪽 정지 파일)."""
    import subprocess
    import threading
    from types import SimpleNamespace

    from autolabel import wsl_train

    real, started = subprocess.Popen, []

    def popen(cmd, **kw):
        proc = real(cmd, **kw)
        proc.stdout = _Flaky(proc.stdout, bad)
        started.append(proc)
        return proc

    job, done = SimpleNamespace(cancel_requested=stop is not None), []
    on_cancel = (lambda: stop.write_text("stop", encoding="utf-8")) if stop is not None else None
    with monkeypatch.context() as m:
        m.setattr(wsl_train.subprocess, "Popen", popen)
        m.setattr(wsl_train, "READ_WAIT_S", 0.02, raising=False)
        th = threading.Thread(target=lambda: done.append(wsl_train._stream([sys.executable, "-c", child], job, on_cancel=on_cancel)),
                              daemon=True)
        th.start()
        try:
            th.join(20)
            return done[0] if done else (None, "", False)
        finally:
            for proc in started:
                if proc.poll() is None:
                    proc.kill()


# 파이프 하나에 다 못 들어가는 출력(1MB 남짓) — 읽는 쪽이 그만두면 자식은 print 에서 막힌다
CHATTY = "for i in range(5000): print('x' * 200, flush=True)\nprint('RESULT_DIR=/runs/train', flush=True)\n"


def test_a_failed_read_loses_neither_the_rest_of_the_output_nor_the_result(monkeypatch, capsys):
    """2026-12-24 전체 리뷰 — 읽기가 한 번 어긋나면 읽는 스레드가 그만두어, 출력이 많은 학습은 print 에서 막힌 채 작업이 '도는 중' 으로 남고
    출력이 적은 학습은 끝나도 RESULT_DIR 을 못 읽어 실패로 적혔다. 이제 다시 읽는다 — 잠깐 어긋난 것은 알리지도 않는다."""
    for child in ("print('RESULT_DIR=/runs/train', flush=True)\n", CHATTY):
        code, tail, cancelled = _run_flaky(monkeypatch, child, {1, 2, 4})
        assert (code, cancelled) == (0, False) and tail.rstrip().endswith("RESULT_DIR=/runs/train")
    out = capsys.readouterr().out
    assert out.count("x" * 200) == 5000 and "[경고]" not in out


def test_a_stop_reaches_a_run_whose_output_could_not_be_read_for_a_while(tmp_path, monkeypatch, capsys):
    """출력이 밀려 막힌 학습은 정지 파일을 보지 못한다 — 다시 읽히면 본다. 오래 어긋나면 그렇다고 알린다(전에는 '중단은 그대로 받습니다')."""
    stop = tmp_path / "STOP"
    child = ("import os\nfor i in range(5000): print('x' * 200, flush=True)\n"          # 여기서 막힌다 — 정지 파일은 그 뒤에야 본다
             f"print('STOPPED=' + str(int(os.path.exists({str(stop)!r}))), flush=True)\n")
    code, tail, cancelled = _run_flaky(monkeypatch, child, set(range(2, 40)), stop=stop)
    assert (code, cancelled) == (0, True) and tail.rstrip().endswith("STOPPED=1")
    assert capsys.readouterr().out.count("[경고] WSL 출력을 읽지 못하고 있습니다") == 1
