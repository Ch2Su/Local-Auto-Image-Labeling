"""한 폴더를 한 번에 한 작업만 쓰게 하는 잠금 — OS 파일 잠금이라 프로세스가 죽으면 저절로 풀린다 (2026-12-18 2차 리뷰 P1-02).

내보내기는 내보낼 폴더 **안**의 작업 폴더(`.export_building`·`.export_old`)에 만든 뒤 바꿔 끼운다. 이 이름은 고정이고, 새 내보내기는 그것을
'지난번에 죽은 내보내기가 남긴 것' 으로 보고 지운다. 그래서 검수 서버와 CLI(또는 서버 둘)가 같은 폴더로 동시에 내보내면 서로의 작업
폴더를 지워, 그림·라벨이 한 장도 없는데 표식만 `finished: true` 인 결과가 남았다. 한 서버 안에서는 작업 큐가 하나씩 돌려 겪지 않는다.

잠금 파일은 남겨 둔다(지우면 지우는 사이 다른 쪽이 새 파일을 잠가 둘이 다른 파일을 잠근다). 잠금은 바이트 하나(Windows
`msvcrt.locking`)·파일 전체(POSIX `fcntl.flock`)이고 같은 프로세스 안의 다른 열기와도 겹치지 않는다.
"""

from __future__ import annotations

import errno
import os
import sys
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path


class FolderBusy(RuntimeError):
    """다른 작업이 그 폴더를 쓰는 중이다 — 아무것도 하지 않았다."""


# 잠금을 다른 쪽이 쥐었을 때의 errno — POSIX flock 은 EWOULDBLOCK(=EAGAIN), Windows msvcrt.locking 은 EACCES·EDEADLOCK(=EDEADLK).
# 이것만 FolderBusy 다(4차 리뷰): 그 밖(잠금을 지원하지 않는 디스크의 ENOLCK·EINVAL 등)까지 '다른 프로그램이 쓰는 중' 이라 하면
# 기다려도 풀리지 않는데(`projects._register` 는 FolderBusy 를 10초 다시 해 본다) 까닭을 잃는다.
_CONTENDED = {errno.EACCES, errno.EAGAIN, errno.EWOULDBLOCK, getattr(errno, "EDEADLK", -1), getattr(errno, "EDEADLOCK", -1)}


@contextmanager
def hold(lock: Path, busy: str) -> Iterator[None]:
    """`lock` 파일을 잠근 채로 있는다. 이미 잠겨 있으면 기다리지 않고 FolderBusy(busy)."""
    fd = os.open(lock, os.O_RDWR | os.O_CREAT, 0o644)
    try:
        try:
            if sys.platform == "win32":
                import msvcrt

                msvcrt.locking(fd, msvcrt.LK_NBLCK, 1)
            else:
                import fcntl

                fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError as exc:
            if exc.errno in _CONTENDED:
                raise FolderBusy(busy) from exc
            raise OSError(exc.errno, f"잠금 파일 {lock} 을 잠그지 못했습니다({exc.strerror or exc}) — 그 디스크가 파일 잠금을 "
                                     "지원하지 않을 수 있습니다. 아무것도 하지 않았습니다") from exc
        try:
            yield
        finally:
            if sys.platform == "win32":
                import msvcrt

                os.lseek(fd, 0, os.SEEK_SET)
                msvcrt.locking(fd, msvcrt.LK_UNLCK, 1)
            else:
                import fcntl

                fcntl.flock(fd, fcntl.LOCK_UN)
    finally:
        os.close(fd)
