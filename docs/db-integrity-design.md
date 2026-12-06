# 손상된 DB 방어를 한 곳으로 — 설계안

> **구현 상태 (2026-12-06, 사용자 결정 '1 a, 범위는 D1·D3·D5 만'):** D1·D3·D5 를 스키마 4 로 구현했다 — 정책 (a) 손상된 DB 는
> 열 때 거절한다. 코드는 `src/autolabel/integrity.py`(트리거·검사·`repair`), 규칙은 src/autolabel/CLAUDE.md '앱 밖에서 쓴 줄'.
> 이 안과 다른 점: D1 의 트리거는 클래스 번호가 정수인지만 보고(목록에 없는 번호는 D4 라 그대로 adopt 흐름이 다룬다) 박스 좌표가 숫자인지도
> 본다(박스·사각형 좌표의 inf 도 — 처음 구현은 inf 를 숫자로 보아 지나보냈고 리뷰 뒤 막았다). **D2(번호 빈자리)·D4(목록 밖 번호 — adopt 흐름)는 손대지 않았다.** 아래는 고르기 전의 안 그대로다.

지금 코드는 **앱 밖(sqlite3 등)에서 DB 를 손으로 고쳐 생긴 상태**를 쓰는 곳마다 따로 막는다. 이 문서는 그것을 "DB 가 스스로
막고, 열 때 한 번 검사한다" 로 바꾸는 안이다. 고를 것은 맨 아래 '정할 것'.

## 1. 지금 막고 있는 손상 (2026-12-06 실측)

| | 손상 | 지금 막는 곳 | 실제 DB |
|---|---|---|---|
| D1 | `boxes.cls` 가 정수가 아니다(2.5·'car'·BLOB) | `yolo_io.is_class_number`·`ODD_CLASS_SQL`·`refuse_odd_classes`, `store._NUMERIC_CLS`, health·split·export·trainer, 도구 7개(crop·mask·import_proposals·merge_class·build_subset·label_qa 둘) | 0 |
| D2 | `classes.idx` 에 빈 자리가 있다 | `store.class_numbering_problem`/`_numbering_problem`(45줄)·`ClassNumbering`, ingest·projects·server | 없음(0–9) |
| D3 | 이미지 행이 없는 박스·영역(외래 키를 끄고 images 를 지움) | `boxes_from_class_detail` 의 lost, `server.lost_boxes_why` | 0 |
| D4 | 클래스 목록에 없는 번호의 박스 | adopt 흐름 전체 — `_adopted`·`_adopt_check`·`adopt_info`·`ClassAdopts`·`projects.ModelAdopts`·`server.adopt_reply`(37줄)·화면의 묻기 창(app.js·project.js) | 0 |
| D5 | 가릴 영역 줄을 못 읽는다(다각형 JSON 이 깨짐·BLOB) | `store._readable_mask`(23줄), `_hidden_counts` 의 건너뛰기 | 0 |

- 실제 DB(스키마 3, 이미지 478·박스 7,021·영역 2,511)는 다섯 가지 모두 0 이다(`mode=ro` 로 셌다).
- 크기:
  - 위 함수·클래스 정의만 약 250줄이다(아래 '남길 것' 의 둘은 뺐다).
  - 부르는 곳의 분기와 그 주석이 src·tools 에 300줄쯤 더 있다.
  - 이 경우를 만드는 테스트는 약 100개·2,300줄이다(`test_class_remove.py` 33개가 가장 많다).

**남길 것(손상 방어가 아니다):**
- 동시 쓰기 경합: `UnknownClass`·`ClassesChanged`·편집 버전 409.
- 사람이 고친 설정 파일: `ingest.classes_problem`·`listed_names`·`ClassNameClash`.
- 화면 입력 검사.

## 2. 안 — 불변식은 DB 가 지키고, 열 때 한 번 본다

**(1) 스키마 4 — 트리거로 쓰기를 막는다.**
- 트리거는 DB 파일에 들어 있어 앱 밖 sqlite3 의 쓰기도 막는다.
- 외래 키 설정(`PRAGMA foreign_keys`)과 상관없이 돈다.
- 이 PC 의 SQLite 3.53.4 로 확인한 것:
  - `1.0`·`'1'` 은 INTEGER 친화성으로 정수가 된 뒤 BEFORE 트리거에 닿는다.
  - 2.5·'car'·BLOB·목록에 없는 5 는 거절된다.
  - 외래 키를 끄고 images 행을 지워도 AFTER DELETE 트리거가 박스를 지운다.

| 트리거 | 막는 것 |
|---|---|
| `boxes` BEFORE INSERT / UPDATE OF cls | D1·D4 — 정수가 아니거나 `classes` 에 없는 번호 |
| `images` AFTER DELETE → 그 이미지의 boxes·masks 지우기 | D3 |
| `masks` BEFORE INSERT / UPDATE | D5 — 좌표가 유한한 숫자가 아니거나, `poly` 가 `json_valid`·배열·꼭짓점 3개 이상이 아님 |
| `classes` BEFORE DELETE | D4 — 그 번호를 쓰는 박스가 있으면 거절 |

- **D2(빈 자리)는 트리거로 막지 않는다.**
  - 지금 `set_classes` 는 `DELETE FROM classes` 를 한 뒤 다시 넣는다. 줄마다 도는 트리거는 지우는 도중의 빈 자리에 걸린다.
  - SQLite 에는 커밋 때 보는(deferred) 트리거가 없다.
  - 그래서 D2 는 (2)의 열 때 검사와 클래스를 쓰는 함수 한 곳(`set_classes` 끝의 확인)에서만 본다.

**(2) 열 때 한 번 검사 — `integrity.check(con)`.**
- D1–D5 를 SQL 몇 줄로 센다. 박스 수만 개여도 ms 단위다.
- `Store` 를 열 때 부른다. 읽기 전용 열기(`ReadOnlyStore`·도구의 `mode=ro`)도 같은 검사를 한다.
  - 읽기 전용 사본(보관 폴더·`C:\datasets\` 의 옛 DB)은 스키마를 올릴 수 없다. 그래서 그 사본에서도 같은 검사가 알려야 한다.
- 손상이 있으면 '정할 것' 1 대로 한다.

**(3) 지우는 것.**
- 1절의 D1–D5 방어 코드를 지운다.
- 화면의 adopt 묻기 창과 그 409 도 지운다.
- 그것을 만드는 테스트는 "트리거가 그 쓰기를 거절한다"·"열 때 검사가 그것을 알린다" 몇 개로 바꾼다.

## 3. 위험

- **열린 뒤에 생긴 손상.** 앱이 켜져 있는 동안 밖에서 트리거까지 지우면(`DROP TRIGGER`·`writable_schema`) 다음에 열 때까지 모른다.
  - 그 사이에 쓰는 곳은 친절한 409 대신 TypeError(500)로 멈출 수 있다.
  - 트리거만 지우지 않으면 밖의 쓰기는 sqlite3 쪽에서 에러로 막힌다.
- **`INSERT OR REPLACE` 로 images 행을 바꾸면** 지운 쪽의 DELETE 트리거가 돌지 않는다(`recursive_triggers` 가 꺼져 있어서). 그 박스는 이미지 행 없이 남는다.
  - 같은 꼴의 우회(REPLACE 가 DELETE 트리거를 비켜 감)가 `_hidden_counts` 주석에도 적혀 있다.
  - 열 때 검사가 다음에 잡는다.
- **클래스를 바꾸는 쓰기 순서.** `set_classes`·`remove_last_class`·`tools/merge_class.py`·시드 COCO 넣기가 트리거를 지나는 순서로 써야 한다.
  - 예: 클래스를 먼저 만들고 박스를 넣는다. 박스를 옮긴 뒤 클래스를 지운다.
  - 지금 순서가 이미 그런지는 아직 다 보지 않았다.
- **스키마 4 로 올린 DB 는 옛 코드가 열지 않는다**(더 새 번호는 거절한다). 노트북 등 다른 클론도 코드를 같이 올려야 한다. 이전 스키마 변경 때와 같다.
- **고치는 범위가 넓다.**
  - store·server·projects·ingest·health·split·export·trainer·화면 JS 두 개·도구 7개, 그리고 테스트 약 100개를 고친다.
  - 한 번에 하지 않고 단계를 나눈다(4절).

## 4. 하게 되면 순서

1. `integrity.check` + 열 때 검사 + `labeler.py check` 에 보고를 더한다. 아직 아무것도 지우지 않는다.
2. 스키마 4 마이그레이션을 만든다. 직전에 `backups/labeling_before_integrity_<시각>.db` 로 사본을 뜬다(지금 마이그레이션들과 같은 꼴).
   - `tests/test_schema_version.py` 에 '3 → 4' 를 더한다.
3. 도구 7개의 D1 검사를 지운다(위험이 가장 작다).
4. health·split·export·trainer 의 D1, store 의 D3·D5 를 지운다.
5. adopt 흐름(D4)을 지운다. 서버 409·화면 묻기 창·`projects.ModelAdopts` 가 함께 빠진다. 가장 크고 가장 위험하다.

단계마다 전체 pytest 를 돌리고, 코드와 문서를 따로 커밋한다.

## 5. 정할 것

1. **열 때 손상이 있으면:**
   - (a) 열지 않고, 무엇이 몇 개인지와 고치는 명령을 알린다. **권장** — 데이터를 몰래 옮기지 않는다.
   - (b) 사본을 뜬 뒤 그 줄을 격리 표로 옮기고 계속한다.
   - 지금 DB 는 0 이라 어느 쪽이든 바로 막히지 않는다.
2. **범위:**
   - D1·D3·D5 만 할지(4절 1–4단계).
   - adopt 흐름(D4, 5단계)까지 할지 — 가장 많이 줄지만 화면까지 바뀐다.
3. **언제** — 지금 할지, 수집 등 다른 일 뒤로 미룰지.
