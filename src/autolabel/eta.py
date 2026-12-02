"""학습 중 남은 시간 어림 (2026-12-02, 사용자 요청 — 'epoch 이 일정 이상 돌 때까지 잰 다음 남은 예상 시간을 보여 주기').

epoch 이 끝날 때마다 `EpochClock.tick(끝난 epoch, 전체 epoch)` 을 부른다. 재는 것은 **epoch 끝과 끝 사이**의 시간이다.

- 첫 epoch 끝까지는 데이터 캐시·모델 올리기·워커 띄우기가 섞인다 — 끝과 끝 사이만 재니 저절로 빠진다.
- `MIN_EPOCHS` 개를 잰 뒤에야 남은 시간을 낸다. 그 전에는 '재는 중' 만 알린다(화면에 몇 개를 쟀는지).
- 최근 `WINDOW` 개의 **중앙값** × 남은 epoch 수. 평균이 아니라 중앙값이라 가끔 튀는 epoch(다른 앱이 GPU 를 쓴 때 —
  CLAUDE.md 함정 9)에 덜 흔들린다. 계속 느려지면 몇 epoch 뒤 따라간다.
- 들어가지 않는 것: 마지막 epoch 뒤의 최종 검증(best.pt 로 한 번 더)·그래프 저장, 조기 종료(patience — 걸리면 더 일찍
  끝난다. 지금 설정 patience 120 > epochs 100 에서는 안 걸린다). close_mosaic 구간(마지막 10 epoch)의 시간 차이도 따로 보정하지 않는다.

Windows 학습은 `trainer` 의 콜백이, WSL 학습은 `wsl/train_wsl.py` 가 epoch 마다 찍는 `EPOCH_DONE=k/N` 줄을 Windows 쪽
(`wsl_train`)이 받아 부른다 — train_wsl.py 는 이 프로젝트 코드를 import 하지 않으니(DetectView 도 부른다) 어림은 여기 한 곳에서 한다.
"""

from __future__ import annotations

import re
import statistics
import time
from datetime import datetime, timedelta
from typing import Callable

MIN_EPOCHS = 3          # 이만큼 잰 뒤에 남은 시간을 낸다
WINDOW = 10             # 최근 이만큼의 중앙값
ANNOUNCE_EVERY = 10     # 로그에는 처음 나온 때와 이 epoch 마다 한 줄

MARK = "EPOCH_DONE="    # train_wsl.py 가 찍는 줄의 머리
_MARK_LINE = re.compile(r"EPOCH_DONE=(\d+)/(\d+)")


def parse_mark(line: str) -> tuple[int, int] | None:
    """`EPOCH_DONE=k/N` 줄이면 (k, N), 아니면 None. 줄 전체가 표식이어야 한다(앞뒤 공백만 허용)."""
    m = _MARK_LINE.fullmatch(line.strip())
    return (int(m.group(1)), int(m.group(2))) if m else None


def duration_text(seconds: float) -> str:
    """'45초'·'12분'·'1시간 9분' — 1분 넘으면 분 단위로 반올림한다."""
    s = max(0, round(seconds))
    if s < 60:
        return f"{s}초"
    m = (s + 30) // 60
    if m < 60:
        return f"{m}분"
    h, m = divmod(m, 60)
    return f"{h}시간 {m}분" if m else f"{h}시간"


def finish_text(now: datetime, seconds: float) -> str:
    """끝날 시각 — 오늘이면 '18:42', 내일이면 '내일 03:12', 그 뒤면 '12-05 03:12'."""
    end = now + timedelta(seconds=seconds)
    days = (end.date() - now.date()).days
    if days == 0:
        return end.strftime("%H:%M")
    if days == 1:
        return "내일 " + end.strftime("%H:%M")
    return end.strftime("%m-%d %H:%M")


class EpochClock:
    """epoch 끝마다 `tick` 을 부르면 남은 시간 어림(dict)을 돌려준다. 화면은 그 dict 의 `text` 를 그대로 보인다."""

    def __init__(self, *, min_epochs: int = MIN_EPOCHS, window: int = WINDOW,
                 clock: Callable[[], float] = time.monotonic, now: Callable[[], datetime] = datetime.now) -> None:
        self.min_epochs = max(1, int(min_epochs))
        self.window = max(1, int(window))
        self._clock = clock
        self._now = now
        self._last: tuple[int, float] | None = None     # (끝난 epoch, 그때 시각)
        self._spans: list[float] = []                   # epoch 하나에 든 초
        self._announced = False

    def tick(self, done: int, total: int) -> dict | None:
        """epoch `done`(1부터 — 이어하기면 중간부터)이 끝났다. 지금의 어림을 돌려준다.

        None 은 무시할 호출이다 — Ultralytics 의 최종 검증은 epoch 을 하나 올려 같은 콜백을 한 번 더 부르고(`done > total`),
        같은 epoch 이 두 번 오거나 거꾸로 가면 잴 것이 없다."""
        try:
            done, total = int(done), int(total)
        except (TypeError, ValueError):
            return None
        if total <= 0 or done <= 0 or done > total:
            return None
        t = self._clock()
        if self._last is not None:
            prev, at = self._last
            if done <= prev:
                return None
            # 표식을 놓쳐 epoch 이 건너뛰었으면 그 사이를 나눈다
            self._spans.append((t - at) / (done - prev))
        self._last = (done, t)
        return self.estimate(done, total)

    def estimate(self, done: int, total: int) -> dict:
        n = len(self._spans)
        out: dict = {"epoch": done, "total": total, "measured": n, "need": self.min_epochs}
        if n < self.min_epochs:
            out["text"] = f"남은 시간 재는 중 — epoch {self.min_epochs - n}개 더 (epoch {done}/{total})"
            return out
        per = statistics.median(self._spans[-self.window:])
        left = (total - done) * per
        finish = finish_text(self._now(), left)
        out.update(sec_per_epoch=round(per, 1), remaining_s=round(left), finish_at=finish)
        out["text"] = (f"남은 시간 약 {duration_text(left)} · {finish} 쯤 끝 (epoch {done}/{total}, "
                       f"epoch 당 {duration_text(per)})") if done < total else "마지막 epoch 끝 — 최종 검증·저장 중"
        return out

    def announce(self, est: dict | None) -> str | None:
        """로그에 남길 한 줄 — 어림이 처음 나온 때와 그 뒤 `ANNOUNCE_EVERY` epoch 마다. 그 밖에는 None(화면 칸만 갱신)."""
        if not est or est.get("remaining_s") is None or est["epoch"] >= est["total"]:
            return None
        if self._announced and est["epoch"] % ANNOUNCE_EVERY:
            return None
        self._announced = True
        return (f"[남은 시간] epoch {est['epoch']}/{est['total']} · epoch 당 {duration_text(est['sec_per_epoch'])}"
                f"(최근 {min(est['measured'], self.window)}개 중앙값) · 약 {duration_text(est['remaining_s'])} 남음 → "
                f"{est['finish_at']} 쯤 끝 (최종 검증 빼고)")
