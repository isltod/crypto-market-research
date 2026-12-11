# -*- coding: utf-8 -*-
"""
README 첫 그림 — results/grid.csv 에서 BTC · λ=1 · Train 전체 한 줄만 뽑아 막대로 그린다.
새 계산은 없다. 전체 그림은 make_figures.py 가 그린다.

실행: python -X utf8 research/ceiling/exp/make_readme_figure.py
"""
import os
import sys
import numpy as np
import pandas as pd
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib import font_manager

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8")

HERE = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
for f in ("Malgun Gothic", "NanumGothic", "Noto Sans CJK KR"):
    if any(f == x.name for x in font_manager.fontManager.ttflist):
        plt.rcParams["font.family"] = f
        break
plt.rcParams["axes.unicode_minus"] = False

BLUE, BAND, INK, INK2, SURFACE = "#2a78d6", "#d9d8d3", "#0b0b0b", "#52514e", "#fcfcfb"
TF = [(1, "1분"), (5, "5분"), (15, "15분"), (30, "30분"), (60, "1시간"), (240, "4시간")]
LAMBDA = 1.0

g = pd.read_csv(os.path.join(HERE, "results", "grid.csv"), encoding="utf-8-sig")
g = g[(g.symbol == "BTCUSDT") & (g.period == "all") & (g.cost_pct == 0.07) & (g.n_gap == 0) & (g.lambda_pct == LAMBDA)]

rows = []
for tf, name in TF:
    c = g[g.tf_min == tf].set_index("variant")
    null = c.loc[[f"null_s{i}" for i in range(5)], "cum_net_pct"]
    m = null.mean()
    rows.append((name, (c.loc["real_nofund", "cum_net_pct"] / m - 1) * 100, 2 * null.std(ddof=1) / m * 100,
                 c.loc["real_nofund", "per_day"]))

fig, ax = plt.subplots(figsize=(7.2, 3.9), dpi=200, facecolor=SURFACE)
ax.set_facecolor(SURFACE)
x = np.arange(len(rows))
for i, (name, ex, band, pd_) in enumerate(rows):
    ax.bar(i, 2 * band, bottom=-band, width=0.62, color=BAND, zorder=1)
    ax.bar(i, ex, width=0.42, color=BLUE, zorder=2)
    ax.text(i, ex - 0.6, f"{ex:.0f}%", ha="center", va="top", fontsize=11, color=INK, fontweight="bold")
ax.axhline(0, color=INK2, lw=1, zorder=3)
ax.set_xticks(x, [f"{n}\n하루 {p:.1f}회" for n, _, _, p in rows], fontsize=9.5, color=INK2)
ax.set_ylim(-20, 6.5)
ax.set_yticks([])
for s in ax.spines.values():
    s.set_visible(False)
ax.tick_params(length=0)
ax.text(len(rows) - 0.6, 4.3, "회색: 섞은 시장끼리의 차이 (±2σ)", ha="right", va="bottom", fontsize=9, color=INK2)
fig.text(0.04, 0.945, "미래를 다 아는 거래자의 수익: 실제 시장과 방향을 섞은 시장의 차이", fontsize=12, fontweight="bold", color=INK)
fig.text(0.04, 0.885, "비트코인 선물, 2021년 1월 ~ 2023년 6월 · 0 = 방향을 무작위로 섞은 시장 5개의 평균", fontsize=9.5, color=INK2)
fig.subplots_adjust(left=0.04, right=0.98, top=0.85, bottom=0.15)
out = os.path.join(HERE, "fig", "readme_real_vs_shuffled.png")
fig.savefig(out, facecolor=SURFACE)
for r in rows:
    print(r)
print(out)
