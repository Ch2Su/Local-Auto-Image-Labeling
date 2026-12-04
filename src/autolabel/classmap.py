"""모델의 클래스(출력 번호·이름)와 프로젝트의 클래스(박스가 가리키는 번호)를 잇는 규칙 (2026-11-29, 새 프로젝트를 시작 모델에서 만들기).

**두 번호는 다른 것이다.** 프로젝트 클래스 번호는 config 의 `classes` 순서(= DB `classes` 표)이고 박스가 그 번호를 들고 있다 —
뒤에만 붙인다. 모델의 출력 번호는 가중치마다 다르다(COCO 의 car 는 2, 우리가 학습한 모델의 car 는 그 프로젝트의 순서). 그래서
**모델 출력 번호를 저장하지 않고, 모델의 클래스 이름으로 잇는다** — 가중치를 바꾸든(학습이 끝나 best.pt 가 바뀌든, 다른 시작 모델로
바꾸든) 그 모델의 `names` 를 그때 읽어 다시 잇는다. 이전 모델의 출력 번호를 새 모델에 그대로 쓰는 길은 없다.

잇는 규칙 (`build_class_map`) — 모델 클래스 이름 m 마다:
1. m 이 프로젝트 클래스 이름과 같으면(앞뒤 빈칸·대소문자 무시 — `norm`) 그 클래스. **프로젝트 라벨로 학습한 모델은 늘 여기서 끝난다**
   (학습 세트의 data.yaml 이 프로젝트 이름을 쓰므로).
2. 아니면 프로젝트의 `class_map`(모델 클래스 이름 → 프로젝트 클래스 이름 — 이름을 바꿔 가져온 것)에 있으면 그 클래스.
3. 둘 다 아니면 버린다(자동 라벨링 요약의 '버린 검출').

`class_map` 은 새 프로젝트를 만들 때 이름을 바꾼 것만 적는다(예: Objects365 의 `traffic cone` → `cone`, 여러 모델 클래스를 한
클래스로 합친 것). 이름이 같은 것은 적지 않는다(1번이 잇는다).

**만들 때 지키는 규칙 하나 (`plan_classes`)** — 프로젝트 클래스 이름이 시작 모델에도 있는 이름이면, 그 모델 클래스를 **그 이름 그대로**
골라야 한다. 이것 하나로 둘이 지켜진다:
- 고르지 않은 모델 클래스의 예측이 들어오지 않는다(예: COCO 의 truck 을 안 고르고 car 를 'truck' 으로 바꾸면, 모델의 truck 이 1번으로
  프로젝트 truck 에 들어온다 — 그래서 막는다).
- `class_map` 의 키가 프로젝트 클래스 이름과 겹치지 않는다. 겹치면 그 프로젝트로 학습한 모델의 같은 이름 출력(그 클래스)이 별칭을
  타야 할지 이름을 따라야 할지 갈린다(1번이 먼저라 별칭이 조용히 안 먹는다). 만든 뒤에 클래스를 더할 때도 별칭 키와 같은 이름은
  서버가 받지 않는다(`alias_conflicts`).

**이미 있는 프로젝트의 시작 모델을 바꿀 때 (`plan_model_change`, 같은 날)** — 지금 클래스 번호는 그대로이고 새 클래스만 뒤에 붙는다.
이름이 프로젝트 클래스와 같은 모델 클래스는 고르지 않아도 그 클래스로 이어진다(1번 — 막을 길이 없어 화면에서 잠근다). 새로 붙는 클래스에는
위의 만들 때 규칙을 그대로 건다. 예전 `class_map` 가운데 키가 새 모델에 없는 것은 남긴다(그 모델에는 아무 일도 안 한다).

체크포인트는 `read_model_info` 가 Ultralytics 의 `torch_safe_load(safe_only=True)`(8.4.212 — `torch.load(weights_only=True)` 와 알려진
클래스 목록)로 읽는다 — 사용자가 고른 파일의 pickle 코드를 돌리지 않고 `model.names` 만 본다. **파일 이름으로 클래스를 짐작하지 않는다.**
"""

from __future__ import annotations

from pathlib import Path
from typing import Any, Iterable, Mapping

# 클래스 이름 한도 — classes.txt 는 줄마다 하나이고 '#' 로 시작하는 줄을 주석으로 읽는다(ingest.discover_classes).
NAME_MAX = 64


def norm(name: Any) -> str:
    """이름 견주기 — 앞뒤 빈칸과 대소문자를 무시한다(예전 build_class_map 과 같은 규칙)."""
    return str(name).strip().lower()


def names_dict(names: Any) -> dict[int, str]:
    """모델의 names(dict 번호→이름 또는 list)를 {번호: 이름} 으로."""
    if names is None:
        return {}
    items = names.items() if hasattr(names, "items") else enumerate(names)
    return {int(i): str(n) for i, n in items}


def build_class_map(model_names: Any, our_classes: list[str],
                    aliases: Mapping[str, str] | None = None) -> dict[int, int]:
    """모델 출력 번호 → 프로젝트 클래스 번호. 규칙은 머리말(이름이 같으면 그것, 아니면 `aliases`, 둘 다 아니면 없음)."""
    lookup = {norm(n): i for i, n in enumerate(our_classes)}
    alias = {norm(k): norm(v) for k, v in (aliases or {}).items()}
    out: dict[int, int] = {}
    for mid, mname in names_dict(model_names).items():
        key = norm(mname)
        if key in lookup:
            out[mid] = lookup[key]
        elif alias.get(key) in lookup:
            out[mid] = lookup[alias[key]]
    return out


def mapped_names(cmap: Mapping[int, int], our_classes: list[str]) -> dict[int, str]:
    """이어지는 모델 출력 번호 → 그 프로젝트 클래스 이름. 차량 겹침 정리(tiling.VEHICLES)는 이 이름으로 묶는다 —
    `pickup truck` 을 pickup 으로 받는 모델도 프로젝트에서 차량이면 차량으로 본다."""
    return {int(m): our_classes[p] for m, p in cmap.items() if 0 <= p < len(our_classes)}


def check_class_map(raw: Any) -> dict[str, str]:
    """config 의 `class_map` 을 검사해 {모델 클래스 이름: 프로젝트 클래스 이름} 으로. 없으면 {}."""
    if raw is None:
        return {}
    if not isinstance(raw, dict):
        raise ValueError("config 의 class_map 은 '모델 클래스 이름: 프로젝트 클래스 이름' 꼴의 사전이어야 합니다.")
    out: dict[str, str] = {}
    seen: set[str] = set()
    for k, v in raw.items():
        if not isinstance(v, str) or not str(k).strip() or not v.strip():
            raise ValueError(f"config 의 class_map 항목 {k!r}: {v!r} — 둘 다 비지 않은 이름이어야 합니다.")
        if norm(k) in seen:
            raise ValueError(f"config 의 class_map 에 {k!r} 가 두 번 있습니다(대소문자·빈칸만 다른 것도 같은 이름입니다).")
        seen.add(norm(k))
        out[str(k).strip()] = v.strip()
    return out


def alias_conflicts(aliases: Mapping[str, str], classes: Iterable[str]) -> list[str]:
    """별칭이 어긋난 곳 — 키가 프로젝트 클래스 이름과 같거나(그 별칭은 안 먹는다), 가리키는 클래스가 없다."""
    names = {norm(c) for c in classes}
    out = []
    for k, v in aliases.items():
        if norm(k) in names:
            out.append(f"class_map 의 '{k}' 는 프로젝트 클래스 이름이기도 해서 '{v}' 로 가는 별칭이 먹지 않습니다")
        elif norm(v) not in names:
            out.append(f"class_map 의 '{k}' → '{v}': 프로젝트에 '{v}' 클래스가 없습니다")
    return out


_LINE_BREAKS = "\x85\u2028\u2029"       # 0x20 아래가 아닌데 YAML·str.splitlines 가 줄바꿈으로 읽는 글자


def _control(c: str) -> bool:
    return ord(c) < 32 or c in _LINE_BREAKS


def name_problem(name: str) -> str | None:
    """프로젝트 클래스 이름으로 쓸 수 없으면 그 이유. 화면 `npNameProblem`(project.js)과 같은 글이다 — 고치면 둘 다.

    줄바꿈으로 읽히는 글자는 0x20 아래 말고도 막는다(U+0085·U+2028·U+2029 — 2026-12-04 B1 검증): PyYAML 은 U+0085 를 따옴표 안에 날로
    써서 다시 읽으면 빈칸이 되고(DB 와 설정 파일의 이름이 갈려 그 뒤로 시작 모델 바꾸기가 막혔다), classes.txt 를 되살리는
    `splitlines` 는 셋 다에서 줄을 나눈다. 글에서는 그 글자를 '?' 로 보인다."""
    if not name:
        return "클래스 이름이 비어 있습니다"
    if len(name) > NAME_MAX:
        return f"클래스 이름 '{name[:20]}…' 이 {NAME_MAX}자를 넘습니다"
    if any(_control(c) for c in name):
        shown = "".join("?" if _control(c) else c for c in name)
        return f"클래스 이름 '{shown}' 에 줄바꿈·탭 같은 제어 문자가 있습니다"
    if name.startswith("#"):
        return f"클래스 이름 '{name}' — '#' 로 시작하면 classes.txt 에서 주석으로 읽힙니다"
    return None


def plan_classes(model_names: Any, picks: list[dict]) -> tuple[list[str], dict[str, str]]:
    """새 프로젝트의 클래스 목록과 `class_map` 을 정한다. 틀리면 ValueError(사람이 읽을 이유를 모두 모아서).

    picks — 프로젝트 클래스 순서대로 `{"name": 프로젝트 이름, "model": 모델 출력 번호 또는 None}`. model 이 없으면 모델에 없는
    손 라벨 클래스다. 같은 프로젝트 이름이 여러 번 나오면 한 클래스로 합친다(자리는 처음 나온 곳, 표기도 처음 것).
    """
    names = names_dict(model_names)
    by_norm: dict[str, list[int]] = {}
    for mid, mname in names.items():
        by_norm.setdefault(norm(mname), []).append(mid)

    problems: list[str] = []
    classes: list[str] = []
    first: dict[str, str] = {}                  # norm(프로젝트 이름) → 처음 표기
    target: dict[int, str] = {}                 # 고른 모델 번호 → 프로젝트 이름(처음 표기)
    for pick in picks:
        name = str(pick.get("name") or "").strip()
        why = name_problem(name)
        if why:
            problems.append(why)
            continue
        key = norm(name)
        if key not in first:
            first[key] = name
            classes.append(name)
        mid = pick.get("model")
        if mid is None:
            continue
        try:
            mid = int(mid)
        except (TypeError, ValueError):
            problems.append(f"모델 클래스 번호 {mid!r} 가 숫자가 아닙니다")
            continue
        if mid not in names:
            problems.append(f"모델에 {mid}번 클래스가 없습니다")
        elif mid in target:
            problems.append(f"모델의 {mid}번 '{names[mid]}' 을 두 번 골랐습니다")
        else:
            target[mid] = first[key]

    if not classes and not problems:
        problems.append("클래스를 하나 이상 고르거나 더하세요")

    # 머리말의 규칙: 모델에도 있는 이름의 프로젝트 클래스는 그 모델 클래스를 그 이름 그대로
    for key, name in first.items():
        for mid in by_norm.get(key, []):
            got = target.get(mid)
            if got is None:
                problems.append(
                    f"'{name}' 은 모델에도 있는 이름입니다(모델의 {mid}번) — 모델의 '{names[mid]}' 을 함께 고르세요. "
                    "고르지 않으면 그 예측이 이 클래스로 들어옵니다"
                )
            elif norm(got) != key:
                problems.append(
                    f"'{name}' 은 모델에도 있는 이름입니다(모델의 {mid}번) — 모델의 '{names[mid]}' 을 '{got}' 로 바꾸면서 "
                    f"'{name}' 을 프로젝트 클래스로 둘 수 없습니다(프로젝트로 학습한 모델의 '{name}' 과 갈립니다)"
                )
    # class_map 의 키(모델 클래스 이름)는 대소문자·빈칸을 가리지 않고 하나여야 한다(check_class_map) — 모델에 'Car'·'car' 처럼만 다른
    # 이름이 둘 있어 서로 다른 프로젝트 이름으로 바꿔 가져오거나, 이름이 빈 모델 클래스를 바꿔 가져오면 저장 직후 설정이 깨졌다
    # (2026-11-29, Gemini 리뷰 — plan_model_change 는 이미 막는다)
    seen_alias: dict[str, str] = {}
    for mid, t in sorted(target.items()):
        k = norm(names[mid])
        if k == norm(t):
            continue
        if not k:
            problems.append(f"모델의 {mid}번 클래스 이름이 비어 있어 '{t}' 로 바꿔 가져올 수 없습니다")
        elif seen_alias.get(k, norm(t)) != norm(t):
            problems.append(f"모델에 대소문자·빈칸만 다른 '{names[mid]}' 이 여럿이라 서로 다른 이름으로 바꿔 가져올 수 없습니다")
        else:
            seen_alias[k] = norm(t)
    if problems:
        raise ValueError("\n".join(dict.fromkeys(problems)))

    aliases: dict[str, str] = {}
    for mid, t in sorted(target.items()):
        if norm(names[mid]) != norm(t) and norm(names[mid]) not in {norm(a) for a in aliases}:
            aliases[names[mid]] = t
    return classes, aliases


def default_picks(model_names: Any, classes: list[str], aliases: Mapping[str, str] | None = None) -> list[dict]:
    """기존 프로젝트에서 시작 모델을 바꿀 때 화면이 처음 보일 고른 것 — 지금 `class_map` 이 이 모델의 클래스를 받고 있으면 그대로.

    이름이 프로젝트 클래스와 같은 모델 클래스는 넣지 않는다(고르지 않아도 늘 이어진다 — `plan_model_change`).
    """
    have = {norm(c): c for c in classes}
    alias = {norm(k): v for k, v in (aliases or {}).items()}
    out = []
    for mid, mname in names_dict(model_names).items():
        key = norm(mname)
        if key in have:
            continue
        t = alias.get(key)
        if t is not None and norm(t) in have:
            out.append({"model": mid, "name": have[norm(t)]})
    return out


def plan_model_change(model_names: Any, classes: list[str], aliases: Mapping[str, str] | None,
                      picks: list[dict], drop_aliases: Iterable[str] = ()) -> dict:
    """이미 있는 프로젝트의 시작 모델을 바꿀 때의 클래스와 `class_map` (2026-11-29). 틀린 곳은 raise 하지 않고 problems 에 모은다
    (화면이 고르는 동안 미리 보려고 — 쓰는 쪽 `projects.change_model` 이 problems 가 있으면 멈춘다).

    - **지금 클래스의 번호는 그대로다** — 박스가 그 번호를 든다. 새 모델에서 받을 새 클래스만 뒤에 붙인다.
    - 프로젝트 클래스와 이름이 같은 모델 클래스는 고르지 않아도 그 클래스로 이어진다(`build_class_map` 1번 — 막을 길이 없다). 다른
      클래스로 보내려 하면 문제로 낸다.
    - picks — `{"model": 모델 출력 번호, "name": 받을 프로젝트 클래스 이름}`. 이름이 지금 클래스면 그리로(이름이 다르면 별칭), 아니면 새
      클래스로 뒤에 붙는다(처음 나온 표기로, 모델 번호 순). 고르지 않은 모델 클래스는 버린다.
    - 새로 붙는 클래스 이름이 새 모델에도 있으면 그 모델 클래스를 그 이름 그대로 골라야 한다 — 만들 때의 규칙(`plan_classes`)과 같다.
    - 옛 `class_map` 가운데 키가 새 모델에 있는 것은 picks 가 정한다(빠지면 지운다). 새 모델에 없는 것은 남긴다 — 그 모델로
      돌아가면 다시 먹고, 지금 모델에는 아무 일도 안 한다. `drop_aliases`(키) 로 지운다.

    돌려주는 것: classes(지금 것 + 붙일 것), added(붙일 것), aliases(새 class_map), kept(남긴 옛 별칭 키), removed(지운 옛 별칭 키),
    rows(모델 클래스마다 `{model, name, to, id, fixed, added}` — to·id 는 잇는 프로젝트 클래스, 버리면 None), problems.
    """
    names = names_dict(model_names)
    by_norm: dict[str, list[int]] = {}
    for mid, mname in names.items():
        by_norm.setdefault(norm(mname), []).append(mid)
    have = {norm(c): c for c in classes}
    old = dict(aliases or {})
    drop = {norm(k) for k in drop_aliases}

    problems: list[str] = []
    want: dict[str, str] = {}                   # norm(모델 클래스 이름) → 받을 이름(사람이 적은 그대로)
    seen_mid: set[int] = set()
    for pick in picks:
        mid = pick.get("model")
        try:
            mid = int(mid)
        except (TypeError, ValueError):
            problems.append(f"모델 클래스 번호 {mid!r} 가 숫자가 아닙니다")
            continue
        if mid not in names:
            problems.append(f"모델에 {mid}번 클래스가 없습니다")
            continue
        if mid in seen_mid:
            problems.append(f"모델의 {mid}번 '{names[mid]}' 을 두 번 골랐습니다")
            continue
        seen_mid.add(mid)
        name = str(pick.get("name") or "").strip()
        why = name_problem(name)
        if why:
            problems.append(why)
            continue
        mkey = norm(names[mid])
        if not mkey:
            # 이름이 빈 모델 클래스는 별칭 키가 될 수 없다(check_class_map) — 전에는 받아 두었다가 project.yaml 을 쓴 뒤 설정을 읽을
            # 때마다 ValueError 가 났다 (2026-12-01, Gemini 리뷰 묶음 10 — plan_classes 와 같은 규칙)
            problems.append(f"모델의 {mid}번 클래스 이름이 비어 있어 '{name}' 로 받을 수 없습니다")
            continue
        if mkey in have:
            if norm(name) != mkey:
                problems.append(f"모델의 '{names[mid]}' 은 프로젝트 클래스 '{have[mkey]}' 와 이름이 같아 늘 그 클래스로 이어집니다 — "
                                f"'{name}' 로 보낼 수 없습니다")
            continue
        if mkey in want and norm(want[mkey]) != norm(name):
            problems.append(f"모델에 '{names[mid]}' 이 여럿입니다 — 같은 이름은 한 클래스로만 보낼 수 있습니다")
            continue
        want[mkey] = name

    # 붙일 클래스 — 모델 번호 순으로 처음 나온 표기
    added: list[str] = []
    spelled: dict[str, str] = {}                # norm(받을 이름) → 프로젝트에서 쓸 표기
    for mid in sorted(names):
        t = want.get(norm(names[mid]))
        if t is None:
            continue
        tk = norm(t)
        if tk in have:
            spelled[tk] = have[tk]
        elif tk not in spelled:
            spelled[tk] = t
            added.append(t)
    for a in added:
        ak = norm(a)
        for mid in by_norm.get(ak, []):
            got = want.get(ak)
            if got is None:
                problems.append(f"새 클래스 '{a}' 는 모델에도 있는 이름입니다(모델의 {mid}번) — 모델의 '{names[mid]}' 을 함께 고르세요. "
                                "고르지 않으면 그 예측이 이 클래스로 들어옵니다")
            elif norm(got) != ak:
                problems.append(f"새 클래스 '{a}' 는 모델에도 있는 이름입니다(모델의 {mid}번) — 모델의 '{names[mid]}' 을 '{got}' 로 "
                                f"바꾸면서 '{a}' 를 새 클래스로 둘 수 없습니다(프로젝트로 학습한 모델의 '{a}' 와 갈립니다)")
    new_classes = list(classes) + added
    new_names = {norm(c) for c in new_classes}

    new_aliases: dict[str, str] = {}
    for mid in sorted(names):
        mkey = norm(names[mid])
        t = want.get(mkey)
        if t is not None and norm(t) != mkey and not any(norm(k) == mkey for k in new_aliases):
            new_aliases[names[mid]] = spelled[norm(t)]
    kept: list[str] = []
    removed: list[str] = []
    for k, v in old.items():
        kk = norm(k)
        if kk in by_norm or kk in drop:
            if not any(norm(n) == kk for n in new_aliases):
                removed.append(k)
            continue
        if kk in new_names:
            problems.append(f"예전 class_map 의 '{k}' → '{v}' 는 키가 프로젝트 클래스 이름과 같아 먹지 않습니다 — 지우세요")
        elif norm(v) not in new_names:
            problems.append(f"예전 class_map 의 '{k}' → '{v}': 프로젝트에 '{v}' 클래스가 없습니다 — 지우세요")
        new_aliases[k] = v
        kept.append(k)

    try:
        check_class_map(new_aliases)            # 쓸 class_map 이 설정에서 다시 읽히는가 — 읽히지 않는 설정은 쓰지 않는다
    except ValueError as exc:
        problems.append(str(exc))
    cmap = build_class_map(names, new_classes, new_aliases)
    if not cmap:
        problems.append("이 모델의 클래스가 프로젝트 클래스에 하나도 이어지지 않습니다 — 자동 라벨링이 아무것도 넣지 못합니다")
    rows = []
    for mid in sorted(names):
        p = cmap.get(mid)
        rows.append({"model": mid, "name": names[mid], "to": None if p is None else new_classes[p], "id": p,
                     "fixed": norm(names[mid]) in have, "added": p is not None and p >= len(classes)})
    return {"classes": new_classes, "added": added, "aliases": new_aliases, "kept": kept, "removed": removed,
            "rows": rows, "problems": list(dict.fromkeys(problems))}


def read_model_info(path: str | Path) -> dict:
    """체크포인트에서 클래스 이름을 읽는다 — 모델을 올리지 않고, pickle 코드를 돌리지 않는다(머리말).

    돌려주는 것: names({번호: 이름}), nc, task, kind(모델 클래스 이름), arch(모델 yaml 이름 — 있으면).
    Ultralytics YOLO 검출 모델(DetectionModel)만 받는다 — 분할·자세·분류·OBB·RT-DETR·열린 어휘(World·YOLOE)는 자동 라벨링의
    `YOLO(...).predict` 가 박스를 같은 뜻으로 내지 않거나 다른 길로 올려야 해서 ValueError.
    """
    p = Path(path)
    if p.suffix.lower() != ".pt":
        raise ValueError(f"{p.name}: Ultralytics PyTorch 가중치(.pt)만 읽습니다")
    if not p.is_file():
        # 없는 파일을 Ultralytics 에 넘기면 이름이 공식 자산과 같을 때 인터넷에서 받아 온다(attempt_download_asset) — 먼저 막는다
        raise FileNotFoundError(f"파일이 없습니다: {p}")
    from ultralytics.nn.tasks import torch_safe_load

    try:
        ckpt, _ = torch_safe_load(str(p), safe_only=True)
    except Exception as exc:                       # 손상·TorchScript·목록 밖 클래스(TypeError), 모르는 모듈 등
        raise ValueError(f"{p.name}: Ultralytics 가중치로 읽지 못했습니다 — {exc}") from exc
    if not isinstance(ckpt, dict):
        raise ValueError(f"{p.name}: Ultralytics 체크포인트(사전)가 아닙니다")
    model = ckpt.get("ema") or ckpt.get("model")
    if model is None:
        raise ValueError(f"{p.name}: 체크포인트에 모델이 없습니다")
    kind = type(model).__name__
    task = (ckpt.get("train_args") or {}).get("task") or getattr(model, "task", None)
    if kind != "DetectionModel" or task not in (None, "detect"):
        what = f"모델 {kind}" + (f", task {task}" if task else "")
        raise ValueError(f"{p.name}: Ultralytics YOLO 검출 모델이 아닙니다({what}) — 검출(detect) 가중치를 고르세요")
    task = task or "detect"
    names = names_dict(getattr(model, "names", None))
    if not names:
        raise ValueError(f"{p.name}: 체크포인트에 클래스 이름(model.names)이 없습니다")
    arch = ""
    y = getattr(model, "yaml", None)
    if isinstance(y, dict):
        arch = str(y.get("yaml_file") or "")
    return {"names": names, "nc": len(names), "task": task, "kind": kind, "arch": arch}
