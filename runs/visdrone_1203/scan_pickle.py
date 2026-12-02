"""남이 올린 .pt 를 열지(언피클하지) 않고 pickle 이 부르는 전역(모듈·이름)을 모두 늘어놓는다.
pickletools.genops 는 명령을 읽기만 한다 — 아무것도 실행하지 않는다. 인자: .pt 경로."""
import pickletools
import sys
import zipfile
from collections import Counter

STR_OPS = {"SHORT_BINUNICODE", "BINUNICODE", "BINUNICODE8", "UNICODE", "SHORT_BINSTRING", "BINSTRING", "STRING"}


def scan(data: bytes) -> Counter:
    memo, stack, found = {}, [], Counter()
    for op, arg, _ in pickletools.genops(data):
        n = op.name
        if n in STR_OPS:
            stack.append(arg)
        elif n in ("BINPUT", "LONG_BINPUT", "PUT"):
            memo[arg] = stack[-1] if stack else None
        elif n == "MEMOIZE":
            memo[len(memo)] = stack[-1] if stack else None
        elif n in ("BINGET", "LONG_BINGET", "GET"):
            stack.append(memo.get(arg))
        elif n == "GLOBAL":
            mod, name = arg.split(" ", 1)
            found[(mod, name)] += 1
            stack.append(None)
        elif n == "STACK_GLOBAL":
            found[(stack[-2], stack[-1])] += 1
            stack.append(None)
        elif n in ("INST", "OBJ", "EXT1", "EXT2", "EXT4"):
            found[("<op>", n)] += 1
            stack.append(None)
        else:
            stack.append(None)
    return found


def main():
    z = zipfile.ZipFile(sys.argv[1])
    pkls = [n for n in z.namelist() if n.endswith(".pkl")]
    print("zip 항목", len(z.namelist()), "· pickle", pkls)
    for n in pkls:
        found = scan(z.read(n))
        mods = Counter(m.split(".")[0] if isinstance(m, str) else str(m) for (m, _), c in found.items())
        print(f"[{n}] 서로 다른 전역 {len(found)}개 · 최상위 모듈별 {dict(mods)}")
        for (m, name), c in sorted(found.items(), key=lambda kv: (str(kv[0][0]), str(kv[0][1]))):
            if not (isinstance(m, str) and m.startswith(("ultralytics.nn.", "torch.nn.modules."))):
                print(f"   {m}.{name}  ×{c}")
        print("   (ultralytics.nn.* · torch.nn.modules.* 의 클래스는 줄여서 뺐다:",
              sum(1 for (m, _) in found if isinstance(m, str) and m.startswith(("ultralytics.nn.", "torch.nn.modules."))), "개)")


if __name__ == "__main__":
    main()
