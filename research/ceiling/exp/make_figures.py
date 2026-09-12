# -*- coding: utf-8 -*-
"""
그림 + RESULTS.md 생성 — results/grid.csv 를 읽어 fig/*.png 와 RESULTS.md 를 쓴다.
선정 규칙은 decisions/2026-09-12_pre_declaration.md §1 을 그대로 적용한다. 여기서 바꾸지 않는다.

실행: .venv/Scripts/python -X utf8 research/ceiling/exp/make_figures.py
"""
import os
import sys
import json
import numpy as np
import pandas as pd
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib import font_manager
from matplotlib.colors import LinearSegmentedColormap, TwoSlopeNorm

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8")

HERE = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
RES = os.path.join(HERE, "results")
FIG = os.path.join(HERE, "fig")
ART = os.path.join(HERE, "..", "..", "artifacts", "ceiling")
os.makedirs(FIG, exist_ok=True)

# 한글 폰트
for f in ("Malgun Gothic", "NanumGothic", "Noto Sans CJK KR"):
    if any(f == x.name for x in font_manager.fontManager.ttflist):
        plt.rcParams["font.family"] = f
        break
plt.rcParams["axes.unicode_minus"] = False
plt.rcParams.update({"axes.spines.top": False, "axes.spines.right": False, "axes.grid": True,
                     "grid.color": "#e6e5e1", "grid.linewidth": 0.6, "axes.edgecolor": "#b5b4ae",
                     "figure.facecolor": "#fcfcfb", "axes.facecolor": "#fcfcfb", "font.size": 10})

# 검증된 범주 팔레트 (dataviz 규약, 고정 순서). TF 6단계 / 구간 2개
CAT = ["#2a78d6", "#eb6834", "#1baf7a", "#eda100", "#e87ba4", "#008300"]
TF_ORDER = [1, 5, 15, 30, 60, 240]
TF_COLOR = dict(zip(TF_ORDER, CAT))
PERIOD_COLOR = {"2021": CAT[0], "2022_23H1": CAT[1]}
SEQ = LinearSegmentedColormap.from_list("seq_blue", ["#e8f0fb", "#2a78d6", "#0f3a75"])
DIV = LinearSegmentedColormap.from_list("div", ["#2a78d6", "#f0efec", "#e34948"])
TEXT2 = "#52514e"

E_GRID = [0.25, 0.5, 1.0, 1.5, 2.0]
FEE_MAX, MAE_MAX, PD_AUTO, PD_SEMI = 0.10, 0.02, 20.0, 5.0
S1_RANGE = 0.70
Z_GATE = 2.0


def tf_label(tf):
    return f"{tf}m" if tf < 60 else f"{tf // 60}h"


def load():
    g = pd.read_csv(os.path.join(RES, "grid.csv"))
    meta = json.load(open(os.path.join(RES, "grid_meta.json"), encoding="utf-8"))
    return g, meta


def s2_table(g, symbol, period):
    """(tf, λ) 별 real_nofund vs null 평균·표준편차·z·초과분%."""
    d = g[(g.symbol == symbol) & (g.period == period)]
    real = d[d.variant == "real_nofund"].set_index(["tf_min", "lambda_pct"])["cum_net_pct"]
    nul = d[d.variant.str.startswith("null")].groupby(["tf_min", "lambda_pct"])["cum_net_pct"].agg(["mean", "std", "count"])
    t = nul.join(real.rename("real"))
    t["excess_pct"] = (t["real"] / t["mean"] - 1) * 100
    t["z"] = (t["real"] - t["mean"]) / t["std"].replace(0, np.nan)
    pd_real = d[d.variant == "real"].set_index(["tf_min", "lambda_pct"])["per_day"]
    t["per_day"] = pd_real
    return t.reset_index()


def s1(g, symbol, period, e):
    d = g[(g.symbol == symbol) & (g.period == period) & (g.variant == "real")].copy()
    d["s1"] = d["per_day"] * np.clip(d["mean_net"] - e, 0, None)
    return d


# ----------------------------------------------------------------------------- 그림
def fig_frontier(g):
    fig, axes = plt.subplots(1, 3, figsize=(14, 4.4), sharey=True)
    for ax, period in zip(axes, ["all", "2021", "2022_23H1"]):
        d = g[(g.symbol == "BTCUSDT") & (g.variant == "real") & (g.period == period)]
        for tf in TF_ORDER:
            x = d[d.tf_min == tf].sort_values("lambda_pct")
            if x.empty:
                continue
            ax.plot(x.per_day, x.ceil_per_day, "-o", ms=4, lw=2, color=TF_COLOR[tf], label=tf_label(tf))
            ax.annotate(tf_label(tf), (x.per_day.iloc[0], x.ceil_per_day.iloc[0]), xytext=(4, 0),
                        textcoords="offset points", fontsize=8, color=TEXT2, va="center")
        ax.set_xscale("log")
        ax.set_title({"all": "Train 전체", "2021": "2021", "2022_23H1": "2022~2023H1"}[period], fontsize=11)
        ax.set_xlabel("일평균 거래수 (log)")
        ax.axvspan(1, 3, color="#e6e5e1", alpha=0.5, lw=0)
    axes[0].set_ylabel("천장 (%/일, 단리)")
    axes[0].legend(title="판정 TF", fontsize=8, frameon=False, loc="upper left")
    fig.suptitle("완전 예지 프론티어 — BTCUSDT, c=0.07%, 펀딩 반영. 회색 띠 = 일 1~3회", fontsize=11)
    fig.tight_layout()
    fig.savefig(os.path.join(FIG, "frontier.png"), dpi=130)
    plt.close(fig)


def fig_s1_heatmap(g):
    d = g[(g.symbol == "BTCUSDT") & (g.variant == "real") & (g.period == "all") & (g.tf_min == 5)].sort_values("lambda_pct")
    M = np.array([[pdv * max(mn - e, 0) for e in E_GRID] for pdv, mn in zip(d.per_day, d.mean_net)])
    fig, ax = plt.subplots(figsize=(7.2, 5.2))
    im = ax.imshow(M, cmap=SEQ, aspect="auto", origin="lower")
    ax.set_xticks(range(len(E_GRID)), [f"{e:.2f}" for e in E_GRID])
    ax.set_yticks(range(len(d)), [f"λ={l:.2f}  ({p:.1f}회/일, 회당 {m:+.2f}%)" for l, p, m in zip(d.lambda_pct, d.per_day, d.mean_net)], fontsize=8)
    ax.set_xlabel("타이밍 손실 e (%/거래)")
    ax.grid(False)
    for i in range(M.shape[0]):
        j = int(np.argmax(M[i]))
        for jj in range(M.shape[1]):
            ax.text(jj, i, f"{M[i, jj]:.1f}", ha="center", va="center", fontsize=8,
                    color="white" if M[i, jj] > M.max() * 0.55 else "#0b0b0b")
    for j in range(M.shape[1]):
        i = int(np.argmax(M[:, j]))
        ax.add_patch(plt.Rectangle((j - 0.5, i - 0.5), 1, 1, fill=False, ec="#0b0b0b", lw=1.6))
    fig.colorbar(im, ax=ax, label="S1 실현가능 (%/일, 단리)")
    ax.set_title("S1 = 회/일 × max(회당천장 - e, 0) — BTCUSDT 5m, Train 전체. 테두리 = 열별 최대", fontsize=10)
    fig.tight_layout()
    fig.savefig(os.path.join(FIG, "s1_heatmap.png"), dpi=130)
    plt.close(fig)


def fig_s2_excess(g):
    fig, axes = plt.subplots(1, 3, figsize=(14, 4.4), sharey=True)
    for ax, period in zip(axes, ["all", "2021", "2022_23H1"]):
        t = s2_table(g, "BTCUSDT", period)
        for tf in TF_ORDER:
            x = t[t.tf_min == tf].sort_values("lambda_pct")
            if x.empty:
                continue
            band = 2 * x["std"] / x["mean"] * 100
            ax.fill_between(x.per_day, -band, band, color=TF_COLOR[tf], alpha=0.08, lw=0)
            ax.plot(x.per_day, x.excess_pct, "-o", ms=4, lw=2, color=TF_COLOR[tf], label=tf_label(tf))
            ax.annotate(tf_label(tf), (x.per_day.iloc[-1], x.excess_pct.iloc[-1]), xytext=(4, 0),
                        textcoords="offset points", fontsize=8, color=TEXT2, va="center")
        ax.axhline(0, color="#0b0b0b", lw=0.8)
        ax.set_xscale("log")
        ax.set_xlabel("일평균 거래수 (log)")
        ax.set_title({"all": "Train 전체", "2021": "2021", "2022_23H1": "2022~2023H1"}[period], fontsize=11)
    axes[0].set_ylabel("초과분 = 실제천장 / 대조군천장 - 1 (%)")
    axes[0].legend(title="판정 TF", fontsize=8, frameon=False, loc="lower left")
    fig.suptitle("S2 구조 초과분 — BTCUSDT, 펀딩 0. 띠 = 대조군 ±2σ (5 seed)", fontsize=11)
    fig.tight_layout()
    fig.savefig(os.path.join(FIG, "s2_excess.png"), dpi=130)
    plt.close(fig)


def fig_trade_scatter():
    p = os.path.join(ART, "btcusdt_5m_l200", "trades.csv")
    if not os.path.exists(p):
        return
    tr = pd.read_csv(p, parse_dates=["entry_time", "exit_time"])
    tr["hold_h"] = (tr.exit_time - tr.entry_time).dt.total_seconds() / 3600
    tr["period"] = np.where(tr.entry_time.dt.year == 2021, "2021", "2022_23H1")
    fig, ax = plt.subplots(figsize=(8, 5))
    for per, c in PERIOD_COLOR.items():
        x = tr[tr.period == per]
        ax.scatter(x.hold_h, x.pnl, s=9, color=c, alpha=0.55, lw=0, label=f"{per} ({len(x)}회)")
    ax.set_xscale("log")
    ax.set_xlabel("보유시간 (h, log)")
    ax.set_ylabel("거래당 순익 (%)")
    ax.axvspan(8, tr.hold_h.max() * 1.1, color="#e6e5e1", alpha=0.4, lw=0)
    ax.text(8.5, tr.pnl.max() * 0.95, "8h 초과", fontsize=8, color=TEXT2)
    ax.legend(frameon=False, fontsize=9)
    ax.set_title("완전 예지 거래의 모양 — BTCUSDT 5m, λ=2.0 (일 2.1회). 점 하나 = 거래 하나", fontsize=10)
    fig.tight_layout()
    fig.savefig(os.path.join(FIG, "trade_scatter.png"), dpi=130)
    plt.close(fig)


def fig_symbol_year(g, tf, lam):
    syms = list(g.symbol.unique())
    per = ["2021", "2022_23H1"]
    A = np.full((len(syms), 2), np.nan)
    Z = np.full((len(syms), 2), np.nan)
    for i, s in enumerate(syms):
        for j, p in enumerate(per):
            r = g[(g.symbol == s) & (g.period == p) & (g.variant == "real") & (g.tf_min == tf) & (g.lambda_pct == lam)]
            if len(r):
                A[i, j] = r.per_day.iloc[0]      # λ 가 회당 크기를 고정하므로 종목 차이는 빈도에 나타난다
            t = s2_table(g, s, p)
            t = t[(t.tf_min == tf) & (t.lambda_pct == lam)]
            if len(t):
                Z[i, j] = t.z.iloc[0]
    fig, axes = plt.subplots(1, 2, figsize=(10, 0.42 * len(syms) + 1.6))
    for ax, M, cmap, title, norm in [
        (axes[0], A, SEQ, "일평균 거래수 (같은 λ = 같은 회당 크기)", None),
        (axes[1], Z, DIV, "S2 z-점수 (실제 - 대조군) / σ", TwoSlopeNorm(0, min(np.nanmin(Z), -1), max(np.nanmax(Z), 1))),
    ]:
        im = ax.imshow(M, cmap=cmap, aspect="auto", norm=norm)
        ax.set_xticks([0, 1], ["2021", "2022~23H1"])
        ax.set_yticks(range(len(syms)), [s.replace("USDT", "") for s in syms], fontsize=8)
        ax.grid(False)
        for i in range(len(syms)):
            for j in range(2):
                if not np.isnan(M[i, j]):
                    ax.text(j, i, f"{M[i, j]:+.1f}" if M is Z else f"{M[i, j]:.1f}", ha="center", va="center", fontsize=8)
        ax.set_title(title, fontsize=10)
        fig.colorbar(im, ax=ax, fraction=0.05)
    fig.suptitle(f"종목 × 구간 — 판정 {tf_label(tf)}, λ={lam}", fontsize=11)
    fig.tight_layout()
    fig.savefig(os.path.join(FIG, "symbol_year.png"), dpi=130)
    plt.close(fig)


# ----------------------------------------------------------------------------- 표
def md_table(df, cols, fmts):
    head = "| " + " | ".join(c[1] for c in cols) + " |\n|" + "|".join("---:" if f != "s" else ":---" for _, f in zip(cols, fmts)) + "|\n"
    body = ""
    for _, r in df.iterrows():
        cells = []
        for (c, _), f in zip(cols, fmts):
            v = r[c]
            cells.append(str(v) if f == "s" else ("—" if pd.isna(v) else format(v, f)))
        body += "| " + " | ".join(cells) + " |\n"
    return head + body


def apply_rules(g):
    """사전 선언 §1 을 그대로 적용. 반환: dict(단계별 결과)."""
    out = {}
    z21 = s2_table(g, "BTCUSDT", "2021").set_index(["tf_min", "lambda_pct"])
    z22 = s2_table(g, "BTCUSDT", "2022_23H1").set_index(["tf_min", "lambda_pct"])
    zall = s2_table(g, "BTCUSDT", "all").set_index(["tf_min", "lambda_pct"])
    cells = zall.index
    gate_all = zall.z > Z_GATE
    gate_both = (z21.z.reindex(cells) > Z_GATE) & (z22.z.reindex(cells) > Z_GATE)
    out["n_cells"] = len(cells)
    out["gate_all"] = list(cells[gate_all.fillna(False)])
    out["gate_both"] = list(cells[gate_both.fillna(False)])
    out["neg_both"] = list(cells[((z21.z.reindex(cells) < -Z_GATE) & (z22.z.reindex(cells) < -Z_GATE)).fillna(False)])
    real = g[(g.symbol == "BTCUSDT") & (g.variant == "real") & (g.period == "all")].set_index(["tf_min", "lambda_pct"])
    filt = (real.fee_share <= FEE_MAX) & (real.share_mae_gt_1p6.fillna(0) <= MAE_MAX)
    out["filter_auto"] = list(real.index[filt & (real.per_day <= PD_AUTO)])
    out["filter_semi"] = list(real.index[filt & (real.per_day <= PD_SEMI)])

    def s1_range(cands, e):
        d = real.loc[[c for c in cands if c in real.index]].copy()
        if d.empty:
            return None
        d["s1"] = d.per_day * np.clip(d.mean_net - e, 0, None)
        m = d.s1.max()
        if m <= 0:
            return None
        sel = d[d.s1 >= S1_RANGE * m].sort_values("s1", ascending=False)
        return sel

    out["ranges"] = {}
    for label, cands in [("auto", out["filter_auto"]), ("semi", out["filter_semi"])]:
        gated = [c for c in cands if c in out["gate_both"]]
        out["ranges"][label] = {"gated": {e: s1_range(gated, e) for e in (0.5, 1.0, 1.5)},
                                "ungated": {e: s1_range(cands, e) for e in (0.5, 1.0, 1.5)}}
    return out


def apply_two_sided(g):
    """사후 선언 decisions/2026-09-12_two_sided_rule.md §2. z 로 거르고 초과분으로 고른다."""
    T = {p: s2_table(g, "BTCUSDT", p).set_index(["tf_min", "lambda_pct"]) for p in ("all", "2021", "2022_23H1")}
    real = g[(g.symbol == "BTCUSDT") & (g.variant == "real") & (g.period == "all")].set_index(["tf_min", "lambda_pct"])
    d = pd.DataFrame({"per_day": real.per_day, "mean_net": real.mean_net, "fee": real.fee_share,
                      "mae16": real.share_mae_gt_1p6.fillna(0),
                      "exc_all": T["all"].excess_pct, "exc_21": T["2021"].excess_pct, "exc_22": T["2022_23H1"].excess_pct,
                      "z_21": T["2021"].z, "z_22": T["2022_23H1"].z})
    d["gate"] = (d.z_21.abs() > Z_GATE) & (d.z_22.abs() > Z_GATE) & (np.sign(d.exc_21) == np.sign(d.exc_22))
    retail = (d.fee <= FEE_MAX) & (d.mae16 <= MAE_MAX)
    out = {"n_gate": int(d.gate.sum()), "n_cells": len(d), "table": d}
    for name, cap in (("auto", PD_AUTO), ("semi", PD_SEMI)):
        c = d[d.gate & retail & (d.per_day <= cap)].copy()
        c["abs_exc"] = c.exc_all.abs()
        c = c.sort_values("abs_exc", ascending=False)
        m = c.abs_exc.max() if len(c) else 0
        out[name] = {"n": len(c), "top": c.head(8), "range": c[c.abs_exc >= 0.9 * m] if m else c}
    return out


def range_text(sel):
    if sel is None or sel.empty:
        return "해당 없음"
    top = sel.iloc[0]
    rows = "; ".join(f"{tf_label(tf)}·λ{lam:g} ({r.per_day:.1f}회/일, 회당 {r.mean_net:+.2f}%, S1 {r.s1:.1f})"
                     for (tf, lam), r in sel.iterrows())
    return (f"중심 **{tf_label(top.name[0])}·λ{top.name[1]:g}** → 범위: 회/일 {sel.per_day.min():.1f}~{sel.per_day.max():.1f}, "
            f"회당 {sel.mean_net.min():+.2f}~{sel.mean_net.max():+.2f}%, TF {{{', '.join(tf_label(t) for t in sorted(set(sel.index.get_level_values(0))))}}}  \n  셀: {rows}")


def write_results(g, meta, rules):
    L = []
    L.append("# ceiling — 결과\n")
    L.append(f"> `exp/run_grid.py` + `exp/make_figures.py` 생성. 사람이 편집하지 않는다.  \n"
             f"> git `{meta['git_sha']}` · data_as_of `{meta['data_as_of']}` · {meta['generated_at']} · "
             f"{meta['rows']}행 · {meta['elapsed_s']}s · 종목 {len(meta['symbols'])} · λ {meta['lambdas']} · 대조군 {meta['n_null']} seed\n")
    L.append("설계 [`CHARTER.md`](CHARTER.md) · 선정 규칙 [`decisions/2026-09-12_pre_declaration.md`](decisions/2026-09-12_pre_declaration.md). "
             "수수료 비중 = c / (회당순익 + c). 천장은 단리 %.\n")

    # 1 프론티어
    L.append("## 1. 프론티어 — BTCUSDT, c=0.07%, 펀딩 반영\n\n![](fig/frontier.png)\n")
    d = g[(g.symbol == "BTCUSDT") & (g.variant == "real") & (g.period == "all")]
    for name, col, f in [("일평균 거래수", "per_day", ".1f"), ("천장 %/일", "ceil_per_day", ".1f"), ("회당 순익 %", "mean_net", "+.2f"),
                         ("보유 중앙 (분)", "hold_med_min", ".0f"), ("수수료 비중", "fee_share", ".1%"), ("MAE>1.6% 비율", "share_mae_gt_1p6", ".1%")]:
        pv = d.pivot(index="lambda_pct", columns="tf_min", values=col).reindex(columns=TF_ORDER)
        pv.columns = [tf_label(t) for t in pv.columns]
        L.append(f"**{name}** (행 λ, 열 판정 TF)\n")
        L.append("| λ | " + " | ".join(pv.columns) + " |\n|---:|" + "---:|" * len(pv.columns))
        for lam, r in pv.iterrows():
            L.append(f"| {lam:g} | " + " | ".join("—" if pd.isna(v) else format(v, f) for v in r) + " |")
        L.append("")

    # 2 S2
    L.append("## 2. S2 구조 초과분 — 실제(펀딩 0) vs 부호 무작위화 대조군\n\n![](fig/s2_excess.png)\n")
    for period in ["all", "2021", "2022_23H1"]:
        t = s2_table(g, "BTCUSDT", period)
        pz = t.pivot(index="lambda_pct", columns="tf_min", values="z").reindex(columns=TF_ORDER)
        pe = t.pivot(index="lambda_pct", columns="tf_min", values="excess_pct").reindex(columns=TF_ORDER)
        L.append(f"**{ {'all': 'Train 전체', '2021': '2021', '2022_23H1': '2022~2023H1'}[period] }** — 셀 = 초과분% (z)\n")
        L.append("| λ | " + " | ".join(tf_label(c) for c in pz.columns) + " |\n|---:|" + "---:|" * len(pz.columns))
        for lam in pz.index:
            L.append(f"| {lam:g} | " + " | ".join("—" if pd.isna(pe.loc[lam, c]) else f"{pe.loc[lam, c]:+.1f}% ({pz.loc[lam, c]:+.1f})" for c in pz.columns) + " |")
        L.append("")

    # 3 S1
    L.append("## 3. S1 실현가능 — 회/일 × max(회당천장 - e, 0)\n\n![](fig/s1_heatmap.png)\n")
    L.append("**e = 1.0%, Train 전체** (행 λ, 열 TF, 단위 %/일)\n")
    d1 = s1(g, "BTCUSDT", "all", 1.0).pivot(index="lambda_pct", columns="tf_min", values="s1").reindex(columns=TF_ORDER)
    L.append("| λ | " + " | ".join(tf_label(c) for c in d1.columns) + " |\n|---:|" + "---:|" * len(d1.columns))
    for lam, r in d1.iterrows():
        L.append(f"| {lam:g} | " + " | ".join("—" if pd.isna(v) else f"{v:.1f}" for v in r) + " |")
    L.append("")

    # 4 선정 규칙 적용
    L.append("## 4. 선정 규칙 적용 (사전 선언 §1, 기계 적용)\n")
    L.append(f"1. **S2 게이트 (z > {Z_GATE})** — Train 전체: {len(rules['gate_all'])}/{rules['n_cells']} 셀 통과"
             + (f" → {', '.join(f'{tf_label(t)}·λ{l:g}' for t, l in rules['gate_all'])}" if rules["gate_all"] else " → **없음**"))
    L.append(f"2. **구간 일치 (2021 ∧ 2022~23H1 모두 z > {Z_GATE})** — {len(rules['gate_both'])} 셀"
             + (f" → {', '.join(f'{tf_label(t)}·λ{l:g}' for t, l in rules['gate_both'])}" if rules["gate_both"] else " → **없음**"))
    L.append(f"   - 참고: 양 구간 모두 z < −{Z_GATE} (실제가 대조군보다 **낮음**) 인 셀 {len(rules['neg_both'])}개. "
             "게이트는 단측이므로 선정에 쓰지 않는다. 해석은 VERDICT.")
    L.append(f"3. **제약 필터** (수수료 비중 ≤ {FEE_MAX:.0%}, MAE>1.6% ≤ {MAE_MAX:.0%}) — 완전자동(≤{PD_AUTO:.0f}회/일) {len(rules['filter_auto'])} 셀, "
             f"반자동(≤{PD_SEMI:.0f}회/일) {len(rules['filter_semi'])} 셀")
    for label, name in [("auto", "완전자동"), ("semi", "반자동")]:
        R = rules["ranges"][label]
        L.append(f"4. **S1 최대 (e=1.0%, 게이트 통과 셀만) — {name}**: {range_text(R['gated'][1.0])}")
        L.append(f"5. **e 민감도 — {name}**: e=0.5 → {range_text(R['gated'][0.5])}  \n   e=1.5 → {range_text(R['gated'][1.5])}")
    L.append("")
    L.append("**참고 — 게이트를 적용하지 않았을 때의 S1 범위** (선정이 아니라 데이터. 규칙 1이 실패한 경우 VERDICT 가 이 표를 어떻게 쓸지 정한다)\n")
    for label, name in [("auto", "완전자동"), ("semi", "반자동")]:
        R = rules["ranges"][label]["ungated"]
        for e in (0.5, 1.0, 1.5):
            L.append(f"- {name}, e={e}: {range_text(R[e])}")
    L.append("")

    # 4b 사후 양측 규칙
    two = apply_two_sided(g)
    L.append("## 4b. 사후 양측 규칙 적용 ([`decisions/2026-09-12_two_sided_rule.md`](decisions/2026-09-12_two_sided_rule.md) §2 — **결과 관측 후 정한 규칙**)\n")
    L.append(f"1. 게이트 (양 구간 |z| > {Z_GATE}, 같은 부호): {two['n_gate']}/{two['n_cells']} 셀 통과")
    for name, label, cap in (("auto", "완전자동", PD_AUTO), ("semi", "반자동", PD_SEMI)):
        R = two[name]
        L.append(f"2. 개인 제약 (수수료 ≤ {FEE_MAX:.0%}, MAE>1.6% ≤ {MAE_MAX:.0%}, ≤ {cap:.0f}회/일) — **{label}**: {R['n']} 셀")
        if R["n"]:
            r = R["range"]
            L.append(f"3. 초과분 절대값 최대의 90% 이상 — **{label}**: 판정 {{{', '.join(tf_label(t) for t in sorted(set(r.index.get_level_values(0))))}}} · "
                     f"회/일 {r.per_day.min():.1f}~{r.per_day.max():.1f} · 회당 {r.mean_net.min():+.2f}~{r.mean_net.max():+.2f}%\n")
            L.append("| 순위 | TF | λ | 회/일 | 회당 천장 | 초과분 전체 | 2021 | 22~23H1 | z 2021 | z 22~23H1 |\n|---:|:---|---:|---:|---:|---:|---:|---:|---:|---:|")
            for i, ((tf, lam), x) in enumerate(R["top"].iterrows(), 1):
                L.append(f"| {i} | {tf_label(tf)} | {lam:g} | {x.per_day:.1f} | {x.mean_net:+.2f}% | {x.exc_all:+.1f}% | {x.exc_21:+.1f}% | {x.exc_22:+.1f}% | {x.z_21:+.1f} | {x.z_22:+.1f} |")
            L.append("")
    L.append("게이트는 통과했지만 제약에서 빠진 셀 — 1h: MAE>1.6% 비율 3~4% (50배 청산선). 4h·λ≤0.3: 수수료 비중 > 10%. 1m·5m: 게이트 통과, 초과분 −5~−11% 로 범위 밖.\n")

    # 5 비용 민감도
    L.append("## 5. 비용 민감도 — BTCUSDT 5m\n")
    d = g[(g.symbol == "BTCUSDT") & (g.tf_min == 5) & (g.period == "all") & (g.variant.isin(["real", "real_c004", "real_c014"]))]
    pv = d.pivot(index="lambda_pct", columns="cost_pct", values="ceil_per_day")
    pd_ = d.pivot(index="lambda_pct", columns="cost_pct", values="per_day")
    L.append("| λ | " + " | ".join(f"c={c:.2f} 천장/일 (회/일)" for c in pv.columns) + " |\n|---:|" + "---:|" * len(pv.columns))
    for lam in pv.index:
        L.append(f"| {lam:g} | " + " | ".join(f"{pv.loc[lam, c]:.1f} ({pd_.loc[lam, c]:.1f})" for c in pv.columns) + " |")
    L.append("")

    # 6 종목
    L.append("## 6. 종목 × 구간 — 판정 5m\n\n![](fig/symbol_year.png)\n")
    for lam in (1.0, 2.0):
        L.append(f"**λ={lam}** — 회당 천장 % / 회/일 / S2 z (2021 · 2022~23H1)\n")
        L.append("| 종목 | 회당 2021 | 회당 22~23H1 | 회/일 2021 | 회/일 22~23H1 | z 2021 | z 22~23H1 | 결손 채움 |\n|:---|---:|---:|---:|---:|---:|---:|---:|")
        for s in g.symbol.unique():
            row = []
            for p in ("2021", "2022_23H1"):
                r = g[(g.symbol == s) & (g.period == p) & (g.variant == "real") & (g.tf_min == 5) & (g.lambda_pct == lam)]
                t = s2_table(g, s, p)
                t = t[(t.tf_min == 5) & (t.lambda_pct == lam)]
                row.append((r.mean_net.iloc[0] if len(r) else np.nan, r.per_day.iloc[0] if len(r) else np.nan, t.z.iloc[0] if len(t) else np.nan))
            ng = int(g[g.symbol == s].n_gap.iloc[0])
            L.append(f"| {s} | {row[0][0]:+.2f} | {row[1][0]:+.2f} | {row[0][1]:.1f} | {row[1][1]:.1f} | {row[0][2]:+.1f} | {row[1][2]:+.1f} | {ng} |")
        L.append("")

    # 7 거래 모양
    L.append("## 7. 거래의 모양 — 대표 run\n\n![](fig/trade_scatter.png)\n")
    L.append("| run_id | 셀 | 거래수 | 용도 |\n|:---|:---|---:|:---|")
    for rid in sorted(os.listdir(ART)) if os.path.isdir(ART) else []:
        mp = os.path.join(ART, rid, "meta.json")
        if os.path.exists(mp):
            m = json.load(open(mp, encoding="utf-8"))
            L.append(f"| `artifacts/ceiling/{rid}` | {m['symbol']} {m['tf_min']}m λ={m['lambda_pct']} | {m['n_trades']:,} | 뷰어 오버레이 (마커·에쿼티) |")
    L.append("")
    with open(os.path.join(HERE, "RESULTS.md"), "w", encoding="utf-8", newline="\n") as f:
        f.write("\n".join(L))


def main():
    g, meta = load()
    fig_frontier(g)
    fig_s1_heatmap(g)
    fig_s2_excess(g)
    fig_trade_scatter()
    fig_symbol_year(g, 5, 1.0)
    rules = apply_rules(g)
    write_results(g, meta, rules)
    print("fig/ 5장, RESULTS.md 생성")
    print("게이트 통과(전체):", [(tf_label(t), l) for t, l in rules["gate_all"]])
    print("게이트 통과(양 구간):", [(tf_label(t), l) for t, l in rules["gate_both"]])
    print("음의 초과(양 구간):", len(rules["neg_both"]), "셀")


if __name__ == "__main__":
    main()
