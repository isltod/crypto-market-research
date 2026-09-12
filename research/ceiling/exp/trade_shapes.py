# -*- coding: utf-8 -*-
"""
신의 거래 모양 비교 — 실제 vs 부호 무작위화 대조군. BTC 5m λ=2, 펀딩 0. VERDICT §6.
  거래 하나하나는 짝지을 수 없으나 모양의 분포는 비교할 수 있다 (천장 비교와 같은 논리).
  진입 직전 1h 이동(새 방향 기준) · 극점 진입 비율 · 거래 내부 되돌림 깊이 · 수익 절반 도달 시점
산출: results/trade_shapes.txt
실행: .venv/Scripts/python -X utf8 research/ceiling/exp/trade_shapes.py
"""
import os, sys, numpy as np
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8")
from data import load_source, to_tf, martingale_close
from dp import run_cell

OUT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "results", "trade_shapes.txt")
TF, LAM, C, PRE, N_NULL = 5, 2.0, 0.07, 12, 3     # PRE = 직전 1h (5m 12봉)


def shapes(cl, res):
    si, sj, ss, net = res["seg_i"], res["seg_j"], res["seg_s"], res["net"]
    sg = np.where(ss == 1, 1.0, -1.0)
    ok = si >= PRE
    si, sj, sg, net = si[ok], sj[ok], sg[ok], net[ok]
    pre = sg * (cl[si] / cl[si - PRE] - 1) * 100          # 직전 1h 이동, 새 방향 기준 (음수 = 반대로 왔음)
    size = sg * (cl[sj] / cl[si] - 1) * 100
    ret = np.empty(len(si)); half = np.empty(len(si))
    for q, (i, j, s) in enumerate(zip(si, sj, sg)):
        p = s * (cl[i:j + 1] / cl[i] - 1) * 100
        ret[q] = (np.maximum.accumulate(p) - p).max() / max(size[q], 1e-9)
        half[q] = np.argmax(p >= size[q] / 2) / max(j - i, 1)
    return dict(pre=pre, ret=ret, half=half, net=net)


def agg(d):
    v = d["pre"] < -0.5; f = d["pre"] > 0.5
    return dict(n=len(d["net"]), V_share=v.mean(), V_profit=d["net"][v].sum() / d["net"].sum(), V_mean=d["net"][v].mean(),
                F_share=f.mean(), F_profit=d["net"][f].sum() / d["net"].sum(), F_mean=d["net"][f].mean(),
                pre_med=np.median(d["pre"]), ret_med=np.median(d["ret"]), ret_p90=np.percentile(d["ret"], 90),
                half_med=np.median(d["half"]))


def main():
    k, fund, _ = load_source("BTCUSDT"); src = k["close"].values
    close, f_tf, ts, idx = to_tf(k, fund, TF); z = f_tf * 0
    R = agg(shapes(close, run_cell(close, z, C, LAM)))
    N = [agg(shapes(nc := martingale_close(src, s)[idx], run_cell(nc, z, C, LAM))) for s in range(N_NULL)]
    Nm = {q: np.mean([n[q] for n in N]) for q in R}; Ns = {q: np.std([n[q] for n in N]) for q in R}
    rows = [("거래 수", "n", "{:.0f}"),
            ("진입 직전 1h 이동 중앙값 (새 방향 기준, %)", "pre_med", "{:+.2f}"),
            ("극점 진입 비율 (직전 1h 가 반대로 >0.5%)", "V_share", "{:.1%}"),
            ("  └ 수익 비중", "V_profit", "{:.1%}"), ("  └ 회당 순익 (%)", "V_mean", "{:+.2f}"),
            ("돌파형 진입 비율 (직전 1h 가 같은 방향 >0.5%)", "F_share", "{:.1%}"),
            ("  └ 수익 비중", "F_profit", "{:.1%}"), ("  └ 회당 순익 (%)", "F_mean", "{:+.2f}"),
            ("거래 내부 되돌림 깊이 / 거래 크기, 중앙값", "ret_med", "{:.2f}"), ("  └ P90", "ret_p90", "{:.2f}"),
            ("수익 절반 도달 시점 (보유시간 비율), 중앙값", "half_med", "{:.2f}")]
    L = [f"BTC {TF}m λ={LAM} 펀딩 0 — 실제 vs 대조군 {N_NULL} seed 평균 (±σ)", "",
         f"{'지표':<44} {'실제':>9} {'대조군':>9} {'±σ':>7}"]
    for name, key, fmt in rows:
        L.append(f"{name:<44} {fmt.format(R[key]):>9} {fmt.format(Nm[key]):>9} {Ns[key]:>7.3f}")
    txt = "\n".join(L); print(txt)
    open(OUT, "w", encoding="utf-8", newline="\n").write(txt + "\n")


if __name__ == "__main__":
    main()
