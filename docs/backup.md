# 다른 디스크 백업 — 담긴 것·다시 뜨기·되살리기

데이터와 DB 는 git 이 아니라 백업으로 지킨다. 검수 서버가 하루 한 번 남기는 DB 사본(`data/visible/backups/`)은 원본과 **같은 디스크**라
디스크가 죽으면 같이 잃는다 — 그래서 다른 물리 디스크의 날짜 폴더로 따로 뜬다. **백업의 위치와 마지막 날짜는 git 밖 `CLAUDE.local.md`**,
백업마다 담긴 것은 그 폴더의 `BACKUP_INFO.txt` 에 있다.

**마지막 백업 (2026-12-18):** 날짜 폴더 `20261218` 에 저장소 파일 12,281개 9.53GB(md5 전부 같음)와 sqlite `backup()` 으로 뜬 DB(integrity ok,
표 10개의 행 수가 원본과 같음 — 이미지 523 · 박스 7,726 · 가릴 영역 2,716, 12-16 의 분할). 12-08 에 없던 출발 가중치·12-16 운영 가중치·ITS
카메라 등록과 영상이 들었다. **그 뒤에 생긴 것은 백업에 없다.** 파일마다의 md5 는 그 폴더의 `md5.tsv`.

**그 전 것 (2026-12-08 — 이 PC 의 첫 백업, 그대로 두었다):** 날짜 폴더 `20261208` 에 아래 robocopy 로 뜬 저장소 파일 6,604개 8.40GB(md5 대조)와
sqlite `backup()` 으로 뜬 DB(integrity ok, 표 10개의 행 수가 원본과 같음 — 이미지 523 · 박스 7,726 · 가릴 영역 2,716). 11-10 에 비운 옛
데이터의 보관 폴더도 같은 디스크에 한 벌 더 떴다(7,132개 5.32GB, md5 전부 같음).

옛 노트북에서 뜬 11월 백업 셋(10-31 · 11-05 · 11-10 — 서로 덧씌워 되살리는 순서, 옛 데이터를 비우기 직전 DB)의 기록은
`git show 137f1ed:docs/backup.md` 에 있다. 그 폴더들은 노트북에 있었고 이 PC 에는 없다 — 옛 데이터는 보관 폴더가 전부다.

## 다시 뜨기

PowerShell 에서 `$src` = 저장소, `$dst` = 새 날짜 폴더. **이전 날짜 폴더를 지울지 먼저 물을 것.**

```powershell
robocopy $src $dst /E /XJ /COPY:DAT /DCOPY:DAT /R:1 /W:1 /MT:8 /XD "$src\.venv" "$src\graft" "$src\data\visible\dataset" "$src\data\visible\thumbs" "$src\data\visible\capture" "$src\data\visible\upload" "$src\.claude\worktrees" __pycache__ /XF labeling.db labeling.db-wal labeling.db-shm labeling.db-journal *.tar
```

종료 코드 0–7 이 성공이다(1 은 '복사함'). 빼는 것은 다시 만들 수 있는 것(`.venv`·`graft`·학습 세트·썸네일·캡처 임시 파일·이미지
넣기의 임시 묶음 — 넣기 전 사본이고 서버를 다시 켜면 지운다, `upload.py` 머리말)과 살아 있는 DB 파일이다 — **DB 는 파일 복사가
아니라 sqlite `backup()` 으로** `$dst\data\visible\labeling.db` 에 뜬다(저장소 폴더에서, `<dst>` 를 바꿔):

```powershell
.venv\Scripts\python.exe -c "import sqlite3; s=sqlite3.connect('data/visible/labeling.db'); d=sqlite3.connect(r'<dst>\data\visible\labeling.db'); s.backup(d); d.close(); s.close()"
```

뜬 뒤에는 파일 수·md5 와 DB 의 `PRAGMA integrity_check`·표별 행 수를 원본과 견주고 `BACKUP_INFO.txt` 에 적는다.

## 되살리기

**README '새 PC 에서 시작하기' 4·5단계대로 네 폴더(`data/visible`·`models`·`weights`·`runs`)만** 가져온다. 백업 폴더로 저장소를 통째로
덮지 말 것 — 그 안의 `.git` 과 옛 문서까지 덮여 저장소가 백업 시점으로 돌아간다. 되살리기 전에는 `labeler.py` 와 검수 UI 를 띄우지 않는다
(빈 `labeling.db` 를 새로 만든다).
