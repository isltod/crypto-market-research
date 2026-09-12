# -*- coding: utf-8 -*-
"""
완전 예지 그리드 실행 — research/ceiling/CHARTER.md §3

  종목 × 판정 TF × λ  에 대해
    real         : 실제 가격 + 펀딩 (주 결과. MAE 포함)
    real_nofund  : 실제 가격, 펀딩 0 (S2 비교용)
    null_s{k}    : 부호 무작위화 대조군 k=0..4, 펀딩 0
  구간은 Train 전체로 DP 를 돌린 뒤 진입 시각으로 all / 2021 / 2022_23H1 로 나눈다.
  BTC 5m 은 비용 민감도(c=0.04 / 0.14) 를 추가하고, λ∈{1,2,3} 을 artifacts/ceiling/ 로 내보낸다.

산출: results/grid.csv (전 셀·전 변종·전 구간), results/null.csv 는 grid.csv 의 variant 로 대신한다.
실행: .venv/Scripts/python -X utf8 research/ceiling/exp/run_grid.py [--symbols BTCUSDT,ETHUSDT] [--quick]
"""
import os
import sys
import json
import time
import argparse
import subprocess
import numpy as np
import pandas as pd

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8")

from data import (ROOT, PERIODS, MAJORS, TRAIN_START, TRAIN_END, load_source, to_tf,
                  martingale_close, source_res, data_as_of)
from dp import run_cell

HERE = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
OUT_DIR = os.path.join(HERE, "results")
ART_DIR = os.path.join(ROOT, "artifacts", "ceiling")

COST = 0.07
COST_SENS = [0.04, 0.14]
LAMS = [0.0, 0.1, 0.3, 0.5, 0.75, 1.0, 1.5, 2.0, 3.0, 5.0]
TFS_BTC = [1, 5, 15, 30, 60, 240]
TFS_ALT = [5, 15, 30, 60, 240]
N_NULL = 5
ARTIFACT_CELLS = [("BTCUSDT", 5, 1.0), ("BTCUSDT", 5, 2.0), ("BTCUSDT", 5, 3.0)]


def summarize(res, ts, tf_min, period, cost_pct, n_bars_period):
    """한 셀·한 변종·한 구간 요약행."""
    ent = ts[res["seg_i"]]
    lo, hi = PERIODS[period] if period != "all" else (TRAIN_START, TRAIN_END)
    m = (ent >= np.datetime64(lo)) & (ent <= np.datetime64(hi))
    net = res["net"][m]
    days = n_bars_period * tf_min / 1440.0
    row = {"period": period, "days": days, "trades": int(m.sum())}
    if m.sum() == 0:
        return row
    hold = (res["seg_j"][m] - res["seg_i"][m]) * tf_min
    mae = res["mae"][m]
    row.update({
        "per_day": m.sum() / days,
        "cum_net_pct": net.sum(), "ceil_per_day": net.sum() / days,
        "mean_net": net.mean(), "median_net": np.median(net),
        "p10_net": np.percentile(net, 10), "p90_net": np.percentile(net, 90),
        "hold_med_min": np.median(hold), "hold_p90_min": np.percentile(hold, 90),
        "long_share": (res["seg_s"][m] == 1).mean(),
        "fund_total_pct": res["fnd"][m].sum(),
        "fee_share": cost_pct / (net.mean() + cost_pct) if net.mean() + cost_pct > 0 else np.nan,
    })
    if not np.isnan(mae).all():
        row.update({"mae_med": np.nanmedian(mae), "mae_p90": np.nanpercentile(mae, 90),
                    "share_mae_gt_0p8": (mae > 0.8).mean(), "share_mae_gt_1p6": (mae > 1.6).mean()})
    return row


def bars_per_period(ts):
    out = {"all": len(ts)}
    for p, (lo, hi) in PERIODS.items():
        out[p] = int(((ts >= np.datetime64(lo)) & (ts <= np.datetime64(hi))).sum())
    return out


def export_artifact(symbol, tf, lam, res, close, ts, cost, git_sha, as_of):
    run_id = f"{symbol.lower()}_{tf}m_l{int(round(lam * 100)):03d}"
    d = os.path.join(ART_DIR, run_id)
    os.makedirs(d, exist_ok=True)
    si, sj, ss = res["seg_i"], res["seg_j"], res["seg_s"]
    nxt = np.append(si[1:], -1)
    tr = pd.DataFrame({
        "entry_time": ts[si], "exit_time": ts[sj],
        "side": np.where(ss == 1, "L", "S"),
        "entry": close[si], "exit": close[sj],
        "pnl": np.round(res["net"], 4),
        "exit_reason": np.where(nxt == sj, "reverse", "flat"),
    })
    tr.to_csv(os.path.join(d, "trades.csv"), index=False)
    mk = pd.DataFrame({"time": ts[si], "type": "signal", "label": np.where(ss == 1, "L", "S")})
    last = pd.DataFrame({"time": [ts[sj[-1]]], "type": ["signal"], "label": ["X"]})
    pd.concat([mk, last]).to_csv(os.path.join(d, "markers.csv"), index=False)
    eq = np.cumsum(res["net"])
    dd = np.maximum.accumulate(eq) - eq
    pd.DataFrame({"time": ts[sj], "equity": np.round(eq, 4), "drawdown": np.round(dd, 4)}).to_csv(
        os.path.join(d, "equity.csv"), index=False)
    meta = {
        "strategy": "ceiling", "run_id": run_id, "kind": "perfect_foresight_dp",
        "symbol": symbol, "tf_min": tf, "source_res_min": source_res(symbol),
        "lambda_pct": lam, "cost_pct": cost, "funding": True,
        "period": {"train_start": str(TRAIN_START), "train_end": str(TRAIN_END)},
        "data_as_of": as_of, "git_sha": git_sha, "n_trades": int(len(tr)),
        "equity_unit": "단리 누적 %, 청산 시점 기준",
        "time_semantics": "봉 시가 시각(UTC). 체결은 그 봉의 종가",
        "generated_at": pd.Timestamp.utcnow().strftime("%Y-%m-%d %H:%M:%S UTC"),
    }
    with open(os.path.join(d, "meta.json"), "w", encoding="utf-8") as f:
        json.dump(meta, f, ensure_ascii=False, indent=2)
    return run_id


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--symbols", default=None)
    ap.add_argument("--quick", action="store_true", help="BTC 5m, λ 3개, null 1개 — 배관 점검용")
    a = ap.parse_args()

    symbols = a.symbols.split(",") if a.symbols else ["BTCUSDT"] + MAJORS
    lams, n_null = LAMS, N_NULL
    if a.quick:
        symbols, lams, n_null = ["BTCUSDT"], [1.0, 2.0, 3.0], 1
    try:
        git_sha = subprocess.check_output(["git", "rev-parse", "--short", "HEAD"], cwd=ROOT).decode().strip()
    except Exception:
        git_sha = "unknown"
    as_of = data_as_of()
    os.makedirs(OUT_DIR, exist_ok=True)
    rows = []
    t0 = time.time()

    for symbol in symbols:
        k, fund, n_gap = load_source(symbol)
        src_close = k["close"].values.astype(np.float64)
        src_high = k["high"].values.astype(np.float64)
        src_low = k["low"].values.astype(np.float64)
        nulls = [martingale_close(src_close, seed) for seed in range(n_null)]
        tfs = TFS_BTC if symbol == "BTCUSDT" else TFS_ALT
        if a.quick:
            tfs = [5]
        print(f"\n=== {symbol} | 원천 {source_res(symbol)}m | {len(k):,} 봉 | 결손 채움 {n_gap} | "
              f"{k['timestamp'].iloc[0]} ~ {k['timestamp'].iloc[-1]}")
        for tf in tfs:
            close, f_tf, ts, idx = to_tf(k, fund, tf)
            zeros = np.zeros_like(f_tf)
            nb = bars_per_period(ts)
            for lam in lams:
                t1 = time.time()
                variants = [("real", close, f_tf, COST, True)]
                variants.append(("real_nofund", close, zeros, COST, False))
                for s in range(n_null):
                    variants.append((f"null_s{s}", nulls[s][idx], zeros, COST, False))
                if symbol == "BTCUSDT" and tf == 5:
                    for c in COST_SENS:
                        variants.append((f"real_c{int(c*100):03d}", close, f_tf, c, True))
                for name, cl, fd, c, with_mae in variants:
                    res = run_cell(cl, fd, c, lam, idx, src_high if with_mae else None, src_low if with_mae else None)
                    for period in ("all",) + tuple(PERIODS):
                        r = summarize(res, ts, tf, period, c, nb[period])
                        rows.append({"symbol": symbol, "tf_min": tf, "lambda_pct": lam, "cost_pct": c,
                                     "variant": name, "n_gap": n_gap, **r})
                    if name == "real" and (symbol, tf, lam) in ARTIFACT_CELLS:
                        rid = export_artifact(symbol, tf, lam, res, close, ts, c, git_sha, as_of)
                        print(f"      → artifacts/ceiling/{rid}")
                r_all = next(x for x in rows[::-1] if x["variant"] == "real" and x["period"] == "all")
                nulls_all = [x["cum_net_pct"] for x in rows if x["symbol"] == symbol and x["tf_min"] == tf
                             and x["lambda_pct"] == lam and x["variant"].startswith("null") and x["period"] == "all"]
                nf = next(x for x in rows[::-1] if x["variant"] == "real_nofund" and x["period"] == "all")
                print(f"  [{tf:>3}m] λ={lam:4.2f} | {r_all.get('trades',0):>7,d}회 {r_all.get('per_day',0):>6.2f}/일 | "
                      f"천장 {r_all.get('cum_net_pct',0):>+9.0f}% 회당 {r_all.get('mean_net',0):>+6.2f}% | "
                      f"펀딩0 {nf.get('cum_net_pct',0):>+9.0f}% vs 대조군 {np.mean(nulls_all):>+9.0f}±{np.std(nulls_all):>5.0f} | "
                      f"{time.time()-t1:.1f}s")
        pd.DataFrame(rows).to_csv(os.path.join(OUT_DIR, "grid.csv"), index=False, encoding="utf-8-sig")

    df = pd.DataFrame(rows)
    df.to_csv(os.path.join(OUT_DIR, "grid.csv"), index=False, encoding="utf-8-sig")
    with open(os.path.join(OUT_DIR, "grid_meta.json"), "w", encoding="utf-8") as f:
        json.dump({"git_sha": git_sha, "data_as_of": as_of, "cost_pct": COST, "lambdas": lams,
                   "n_null": n_null, "symbols": symbols, "rows": len(df),
                   "generated_at": pd.Timestamp.utcnow().strftime("%Y-%m-%d %H:%M:%S UTC"),
                   "elapsed_s": round(time.time() - t0)}, f, ensure_ascii=False, indent=2)
    print(f"\n저장: results/grid.csv ({len(df)}행) | {time.time()-t0:.0f}s")


if __name__ == "__main__":
    main()
