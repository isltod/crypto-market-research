# -*- coding: utf-8 -*-
"""
결손 원인 분해 — VERDICT §5 열린 질문에 대한 답. BTCUSDT 1m Train.
  1) 1m 수익률 자기상관 / 부호 런 길이  → "추세 길이" 가설
  2) 분산비 VR(h)                        → 규모별 되돌림
  3) 큰 봉(|r| 상위 1%) 뒤 같은 방향 이동  → 부호–크기 결합
산출: results/decompose.txt
실행: .venv/Scripts/python -X utf8 research/ceiling/exp/decompose.py
"""
import os, sys, numpy as np
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8")
from data import load_source

OUT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "results", "decompose.txt")
L = []
def p(s=""): L.append(s); print(s)

k, _, _ = load_source("BTCUSDT"); c = k["close"].values; lr = np.diff(np.log(c))
null = lr * np.random.default_rng(0).choice([-1.0, 1.0], size=len(lr))
ac = lambda x, l: np.corrcoef(x[:-l], x[l:])[0, 1]
def runs(x):
    s = np.sign(x); s = s[s != 0]; ch = np.flatnonzero(np.diff(s) != 0)
    return np.diff(np.concatenate([[0], ch + 1, [len(s)]])).mean()

p("1) 1m 수익률 자기상관 (실제 | 가짜 seed0)")
for l in (1, 2, 3, 5, 10, 30, 60): p(f"   lag {l:>2}: {ac(lr, l):+.4f} | {ac(null, l):+.4f}")
p(f"   부호 런 길이 평균: 실제 {runs(lr):.3f} | 가짜 {runs(null):.3f}")
p("\n2) 분산비 VR(h) = Var(h분 수익률) / (h × Var(1분)) — 1 랜덤워크, <1 되돌림")
for h in (5, 15, 30, 60, 240, 720, 1440, 4320):
    n = len(lr) // h * h
    r = lr[:n].reshape(-1, h).sum(1); rn = null[:n].reshape(-1, h).sum(1)
    p(f"   h={h:>5}m ({h/60:>5.1f}h): 실제 {r.var()/(h*lr.var()):.3f} | 가짜 {rn.var()/(h*null.var()):.3f}")
p("\n3) 큰 1분 봉(|r| 상위 1%) 뒤 k분 같은 방향 누적이동 (부호 × 이후 누적수익, bp)")
thr = np.quantile(np.abs(lr), 0.99); idx = np.where(np.abs(lr[:-300]) > thr)[0]
for kk in (1, 5, 15, 60, 240):
    f = np.array([np.sign(lr[i]) * lr[i+1:i+1+kk].sum() for i in idx])
    fn = np.array([np.sign(null[i]) * null[i+1:i+1+kk].sum() for i in idx])
    p(f"   +{kk:>3}m: 실제 {f.mean()*1e4:+7.1f}bp (같은방향 {(f>0).mean():.2f}) | 가짜 {fn.mean()*1e4:+6.1f}bp")
p(f"   큰 봉 크기 중앙값 {np.median(np.abs(lr[idx]))*1e4:.0f}bp, n={len(idx)}")
open(OUT, "w", encoding="utf-8", newline="\n").write("\n".join(L) + "\n")
