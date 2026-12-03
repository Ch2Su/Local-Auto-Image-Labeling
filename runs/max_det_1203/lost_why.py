import json, sys
from pathlib import Path
import numpy as np
d = Path(sys.argv[1])
res = json.loads((d/"result.json").read_text(encoding="utf-8"))
sp = json.loads((d/"split.json").read_text(encoding="utf-8"))
P, T = res["modes"]["plain"]["images"], res["modes"]["tiles"]["images"]
def xy(b,w,h): return np.array([(b["cx"]-b["w"]/2)*w,(b["cy"]-b["h"]/2)*h,(b["cx"]+b["w"]/2)*w,(b["cy"]+b["h"]/2)*h])
def iou(a,b):
    x1,y1=max(a[0],b[0]),max(a[1],b[1]); x2,y2=min(a[2],b[2]),min(a[3],b[3])
    i=max(0,x2-x1)*max(0,y2-y1); u=(a[2]-a[0])*(a[3]-a[1])+(b[2]-b[0])*(b[3]-b[1])-i
    return i/u if u>0 else 0
def ioa(a,b):  # a 가 b 안에 든 몫
    x1,y1=max(a[0],b[0]),max(a[1],b[1]); x2,y2=min(a[2],b[2]),min(a[3],b[3])
    return max(0,x2-x1)*max(0,y2-y1)/((a[2]-a[0])*(a[3]-a[1]))
rows=[]
for b in sp["lost_p"]:
    im=P[b["img"]]; w,h=im["w"],im["h"]; a=xy(b,w,h)
    best=max(((iou(a,xy(t,w,h)),t["conf"],ioa(xy(t,w,h),a)) for t in T[b["img"]]["boxes"]), default=(0,0,0))
    rows.append(best)
r=np.array(rows)
print("빠진 통째 박스", len(r))
for lo,hi in [(0,0.1),(0.1,0.2),(0.2,0.3),(0.3,0.5),(0.5,1.01)]:
    m=(r[:,0]>=lo)&(r[:,0]<hi); print(f"  타일 모드 박스와의 최대 IoU {lo}-{hi}: {m.sum()}  (그 타일 박스 conf 중앙 {np.median(r[m,1]) if m.any() else 0:.2f}, 그 박스가 빠진 박스 안에 든 몫 중앙 {np.median(r[m,2]) if m.any() else 0:.2f})")
