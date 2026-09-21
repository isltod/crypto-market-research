"""
Train Grid Search: Liquidation Flush Absorption (Long vs Short Separated)
========================================================================
Strict Isolation: Train Period = 2021-01-01 00:00:00 ~ 2023-06-30 23:55:00
Validation (2023H2~2024) and Test (2025~2026) are strictly excluded.

Features:
  - Rolling 30d (8,640 bars) Dynamic Z-Score of 15m OI delta (W=3 bars shift to eliminate lookahead)
  - 24h Rolling Volume multiple (W=3 bars shift)
  - Lower Tail (Long) and Upper Tail (Short) wick ratio
  - Zero OI glitch cleaned: replace(0.0, np.nan).ffill()
  - Strict Gate 1: Signal at Close[i] -> Entry at Open[i+1]
  - Taker fee: 0.08% roundtrip (0.04% x 2)

Grids:
  - Z_OI: [-4.0, -3.5, -3.0, -2.5, -2.0, -1.5] (6 levels)
  - Vol_Mult: [1.5, 2.0, 2.5, 3.0, 3.5, 4.0] (6 levels)
  - Tail_Ratio: [0.0, 0.20, 0.30, 0.40, 0.50, 0.60] (6 levels)
  - Exit_Rules: 10 rules (5 time-based + 5 TP/SL)
Total: 2,160 Long + 2,160 Short = 4,320 combinations.
"""

import os
import glob
import time
import numpy as np
import pandas as pd
import numba

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DATALAKE = os.path.join(BASE_DIR, "datalake", "raw", "binance_um")


def load_train_data():
    print(">> [1/5] Loading BTCUSDT Klines & Metrics for TRAIN (2021-01-01 ~ 2023-06-30)...")
    t0 = time.time()
    
    # Load 2021, 2022, 2023 files
    k_files = [os.path.join(DATALAKE, "klines", "symbol=BTCUSDT", "interval=5m", f"{y}.parquet") for y in [2021, 2022, 2023]]
    m_files = [os.path.join(DATALAKE, "metrics", "symbol=BTCUSDT", f"{y}.parquet") for y in [2021, 2022, 2023]]
    
    df_k = pd.concat([pd.read_parquet(f, columns=["timestamp", "open", "high", "low", "close", "volume"]) for f in k_files], ignore_index=True)
    df_k = df_k.drop_duplicates("timestamp").sort_values("timestamp").reset_index(drop=True)
    
    df_m = pd.concat([pd.read_parquet(f, columns=["timestamp", "sum_open_interest"]) for f in m_files], ignore_index=True)
    df_m = df_m.drop_duplicates("timestamp").sort_values("timestamp").reset_index(drop=True)
    
    df = pd.merge(df_k, df_m, on="timestamp", how="inner").sort_values("timestamp").reset_index(drop=True)
    
    # Strictly truncate to Train: 2021-01-01 ~ 2023-06-30
    df["dt"] = pd.to_datetime(df["timestamp"], unit="ms")
    train_end = pd.Timestamp("2023-06-30 23:55:00")
    df = df[df["dt"] <= train_end].reset_index(drop=True)
    
    # Clean zero OI glitch
    df["sum_open_interest"] = df["sum_open_interest"].replace(0.0, np.nan).ffill()
    
    print(f"   Train bars: {len(df):,} ({df.dt.iloc[0]} ~ {df.dt.iloc[-1]}) in {time.time()-t0:.2f}s")
    return df


def prepare_features(df, W=3, roll_days=30):
    print(">> [2/5] Computing physical features with zero lookahead (W-shift)...")
    t0 = time.time()
    
    oi = df["sum_open_interest"]
    px = df["close"]
    vol = df["volume"]
    
    # 15m changes
    d_oi = (oi / oi.shift(W) - 1.0).fillna(0.0).values
    d_px = (px / px.shift(W) - 1.0).fillna(0.0).values
    
    # Rolling 30d mean & std of d_oi (shifted by W)
    roll_bars = roll_days * 288
    d_oi_s = pd.Series(d_oi)
    oi_mean = d_oi_s.rolling(roll_bars, min_periods=roll_bars // 2).mean().shift(W).fillna(0.0).values
    oi_std = d_oi_s.rolling(roll_bars, min_periods=roll_bars // 2).std().shift(W).fillna(1.0).values
    oi_std[oi_std < 1e-6] = 1e-6
    oi_z = (d_oi - oi_mean) / oi_std
    
    # 24h rolling volume mean (shifted by W)
    vol_mean24h = vol.rolling(288, min_periods=72).mean().shift(W).fillna(vol.mean()).values
    vol_mult = (vol.rolling(W).sum().values / (vol_mean24h * W + 1e-8))
    vol_mult = np.nan_to_num(vol_mult, nan=1.0)
    
    # W-bar aggregate wick shadows
    high_w = df["high"].rolling(W).max().values
    low_w = df["low"].rolling(W).min().values
    open_w = df["open"].shift(W - 1).values
    close_w = px.values
    
    rng = high_w - low_w + 1e-8
    lower_body = np.minimum(open_w, close_w)
    upper_body = np.maximum(open_w, close_w)
    
    lower_tail = np.maximum(0.0, (lower_body - low_w) / rng)
    upper_tail = np.maximum(0.0, (high_w - upper_body) / rng)
    
    print(f"   Features ready in {time.time()-t0:.2f}s")
    return oi_z, d_px, vol_mult, lower_tail, upper_tail


@numba.njit
def simulate_trades(open_px, high_px, low_px, close_px,
                    sig_mask, direction, tp_pct, sl_pct, max_hold_bars):
    """
    direction: 1 for Long, -1 for Short
    Strict Gate 1: Signal at Close[i] -> Entry at Open[i+1].
    Non-overlapping execution (i advances to exit_bar + 1).
    """
    n = len(open_px)
    max_trades = 20000
    rets = np.zeros(max_trades, dtype=np.float64)
    sig_indices = np.zeros(max_trades, dtype=np.int64)
    trade_count = 0
    
    i = 0
    while i < n - max_hold_bars - 2:
        if sig_mask[i] and trade_count < max_trades:
            entry = open_px[i + 1]
            exit_bar = i + 1 + max_hold_bars
            exit_px = close_px[exit_bar]
            
            for step in range(1, max_hold_bars + 1):
                cur = i + 1 + step
                if direction == 1:  # Long
                    r_high = high_px[cur] / entry - 1.0
                    r_low = low_px[cur] / entry - 1.0
                    if sl_pct > 0 and r_low <= -sl_pct:
                        exit_bar = cur
                        exit_px = entry * (1.0 - sl_pct)
                        break
                    if tp_pct > 0 and r_high >= tp_pct:
                        exit_bar = cur
                        exit_px = entry * (1.0 + tp_pct)
                        break
                else:  # Short
                    r_high = -(high_px[cur] / entry - 1.0)
                    r_low = -(low_px[cur] / entry - 1.0)
                    if sl_pct > 0 and r_high <= -sl_pct:
                        exit_bar = cur
                        exit_px = entry * (1.0 + sl_pct)
                        break
                    if tp_pct > 0 and r_low >= tp_pct:
                        exit_bar = cur
                        exit_px = entry * (1.0 - tp_pct)
                        break
            
            ret = (exit_px / entry - 1.0) * direction
            rets[trade_count] = ret
            sig_indices[trade_count] = i
            trade_count += 1
            i = exit_bar + 1
        else:
            i += 1
            
    return rets[:trade_count], sig_indices[:trade_count]


def run_dense_grid():
    df = load_train_data()
    open_px = df["open"].values
    high_px = df["high"].values
    low_px = df["low"].values
    close_px = df["close"].values
    years = df["dt"].dt.year.values
    n_years_train = 2.5
    fee = 0.0008  # 0.08% taker fee
    
    oi_z, d_px, vol_mult, lower_tail, upper_tail = prepare_features(df, W=3, roll_days=30)
    
    # ── Dense Grids ──
    z_oi_levels = [-4.0, -3.5, -3.0, -2.5, -2.0, -1.5]
    vol_levels = [1.5, 2.0, 2.5, 3.0, 3.5, 4.0]
    tail_levels = [0.0, 0.20, 0.30, 0.40, 0.50, 0.60]
    
    # 10 Exit Rules
    exit_rules = [
        # 5 Time exits
        (0.0, 0.0, 6, "Time 30m"),
        (0.0, 0.0, 12, "Time 1h"),
        (0.0, 0.0, 24, "Time 2h"),
        (0.0, 0.0, 48, "Time 4h"),
        (0.0, 0.0, 96, "Time 8h"),
        # 5 Asymmetric TP/SL (max 4h = 48 bars)
        (0.015, 0.010, 48, "TP 1.5% / SL 1.0%"),
        (0.020, 0.010, 48, "TP 2.0% / SL 1.0%"),
        (0.030, 0.015, 48, "TP 3.0% / SL 1.5%"),
        (0.040, 0.020, 48, "TP 4.0% / SL 2.0%"),
        (0.050, 0.025, 48, "TP 5.0% / SL 2.5%"),
    ]
    
    print(f">> [3/5] Running 2,160 Long combinations on Train...")
    t0 = time.time()
    long_results = []
    
    for z_thr in z_oi_levels:
        for v_thr in vol_levels:
            for tail_thr in tail_levels:
                # Long Condition: extreme OI drop + price drop + volume spike + lower tail
                if tail_thr > 0.0:
                    sig_mask = (oi_z < z_thr) & (d_px < 0) & (vol_mult >= v_thr) & (lower_tail >= tail_thr)
                else:
                    sig_mask = (oi_z < z_thr) & (d_px < 0) & (vol_mult >= v_thr)
                
                for tp, sl, h_bars, rule_name in exit_rules:
                    rets, s_idx = simulate_trades(
                        open_px, high_px, low_px, close_px,
                        sig_mask, 1, tp, sl, h_bars
                    )
                    n = len(rets)
                    if n < 5:
                        continue
                    
                    gross = np.mean(rets) * 100.0
                    net = (np.mean(rets) - fee) * 100.0
                    win_rate = np.mean(rets > fee) * 100.0
                    ann_n = n / n_years_train
                    
                    # Yearly breakdown
                    tr_years = years[s_idx]
                    n_2021 = np.sum(tr_years == 2021)
                    n_2022 = np.sum(tr_years == 2022)
                    n_2023 = np.sum(tr_years == 2023)
                    
                    net_2021 = (np.mean(rets[tr_years == 2021]) - fee) * 100.0 if n_2021 > 0 else 0.0
                    net_2022 = (np.mean(rets[tr_years == 2022]) - fee) * 100.0 if n_2022 > 0 else 0.0
                    net_2023 = (np.mean(rets[tr_years == 2023]) - fee) * 100.0 if n_2023 > 0 else 0.0
                    
                    # Positive years count
                    pos_years = int(net_2021 > 0) + int(net_2022 > 0) + int(net_2023 > 0)
                    
                    # Cumulative PnL drawdown
                    cum_pnl = np.cumsum(rets - fee)
                    peak = np.maximum.accumulate(cum_pnl)
                    mdd = np.max(peak - cum_pnl) * 100.0
                    
                    long_results.append({
                        "side": "Long",
                        "z_oi": z_thr,
                        "vol_mult": v_thr,
                        "tail": tail_thr,
                        "exit_rule": rule_name,
                        "trades": n,
                        "annual_n": round(ann_n, 1),
                        "win_rate%": round(win_rate, 2),
                        "gross%": round(gross, 3),
                        "net%": round(net, 3),
                        "mdd%": round(mdd, 2),
                        "pos_years": pos_years,
                        "n_2021": n_2021, "net_2021": round(net_2021, 3),
                        "n_2022": n_2022, "net_2022": round(net_2022, 3),
                        "n_2023H1": n_2023, "net_2023H1": round(net_2023, 3)
                    })
    
    print(f"   Long grid completed in {time.time()-t0:.2f}s ({len(long_results)} valid records)")
    
    print(f"\n>> [4/5] Running 2,160 Short combinations on Train...")
    t0 = time.time()
    short_results = []
    
    for z_thr in z_oi_levels:
        for v_thr in vol_levels:
            for tail_thr in tail_levels:
                # Short Condition: extreme OI drop + price jump + volume spike + upper tail
                if tail_thr > 0.0:
                    sig_mask = (oi_z < z_thr) & (d_px > 0) & (vol_mult >= v_thr) & (upper_tail >= tail_thr)
                else:
                    sig_mask = (oi_z < z_thr) & (d_px > 0) & (vol_mult >= v_thr)
                
                for tp, sl, h_bars, rule_name in exit_rules:
                    rets, s_idx = simulate_trades(
                        open_px, high_px, low_px, close_px,
                        sig_mask, -1, tp, sl, h_bars
                    )
                    n = len(rets)
                    if n < 5:
                        continue
                    
                    gross = np.mean(rets) * 100.0
                    net = (np.mean(rets) - fee) * 100.0
                    win_rate = np.mean(rets > fee) * 100.0
                    ann_n = n / n_years_train
                    
                    tr_years = years[s_idx]
                    n_2021 = np.sum(tr_years == 2021)
                    n_2022 = np.sum(tr_years == 2022)
                    n_2023 = np.sum(tr_years == 2023)
                    
                    net_2021 = (np.mean(rets[tr_years == 2021]) - fee) * 100.0 if n_2021 > 0 else 0.0
                    net_2022 = (np.mean(rets[tr_years == 2022]) - fee) * 100.0 if n_2022 > 0 else 0.0
                    net_2023 = (np.mean(rets[tr_years == 2023]) - fee) * 100.0 if n_2023 > 0 else 0.0
                    
                    pos_years = int(net_2021 > 0) + int(net_2022 > 0) + int(net_2023 > 0)
                    
                    cum_pnl = np.cumsum(rets - fee)
                    peak = np.maximum.accumulate(cum_pnl)
                    mdd = np.max(peak - cum_pnl) * 100.0
                    
                    short_results.append({
                        "side": "Short",
                        "z_oi": z_thr,
                        "vol_mult": v_thr,
                        "tail": tail_thr,
                        "exit_rule": rule_name,
                        "trades": n,
                        "annual_n": round(ann_n, 1),
                        "win_rate%": round(win_rate, 2),
                        "gross%": round(gross, 3),
                        "net%": round(net, 3),
                        "mdd%": round(mdd, 2),
                        "pos_years": pos_years,
                        "n_2021": n_2021, "net_2021": round(net_2021, 3),
                        "n_2022": n_2022, "net_2022": round(net_2022, 3),
                        "n_2023H1": n_2023, "net_2023H1": round(net_2023, 3)
                    })
                    
    print(f"   Short grid completed in {time.time()-t0:.2f}s ({len(short_results)} valid records)")
    
    # Save CSVs
    print("\n>> [5/5] Saving separated results to CSV...")
    df_long = pd.DataFrame(long_results)
    df_short = pd.DataFrame(short_results)
    
    out_long = os.path.join(BASE_DIR, "scratch", "train_long_results.csv")
    out_short = os.path.join(BASE_DIR, "scratch", "train_short_results.csv")
    
    df_long.to_csv(out_long, index=False, encoding="utf-8-sig")
    df_short.to_csv(out_short, index=False, encoding="utf-8-sig")
    print(f"   Saved Long results to: {out_long}")
    print(f"   Saved Short results to: {out_short}")
    
    return df_long, df_short


if __name__ == "__main__":
    df_l, df_s = run_dense_grid()
