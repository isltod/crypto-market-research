"""
Validation Step: Evaluate Train Candidate Models on Validation Period
====================================================================
Validation Period: 2023-07-01 00:00:00 ~ 2024-12-31 23:55:00 (1.5 years)
Test Period (2025~2026) remains STRICTLY LOCKED.

Tests:
  - Candidate 1A (Long Plateau): Z=-3.5, Vol>=2.5x, Tail>=0.40, Exit=Time 2h
  - Candidate 1B (Long Plateau): Z=-4.0, Vol>=2.0x, Tail>=0.40, Exit=Time 2h
  - Candidate 1C (Long Plateau): Z=-4.0, Vol>=2.0x, Tail>=0.50, Exit=Time 2h
  - Candidate 2  (Long TP/SL)  : Z=-4.0, Vol>=2.0x, Tail>=0.40, Exit=TP 2.0% / SL 1.0%
  - Best Short Attempt         : Z=-4.0, Vol>=4.0x, Tail>=0.50, Exit=Time 8h
"""

import os
import glob
import time
import numpy as np
import pandas as pd
import numba

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DATALAKE = os.path.join(BASE_DIR, "datalake", "raw", "binance_um")


def load_val_data():
    print(">> Loading BTCUSDT Klines & Metrics for VALIDATION (2023-07-01 ~ 2024-12-31)...")
    k_files = [os.path.join(DATALAKE, "klines", "symbol=BTCUSDT", "interval=5m", f"{y}.parquet") for y in [2023, 2024]]
    m_files = [os.path.join(DATALAKE, "metrics", "symbol=BTCUSDT", f"{y}.parquet") for y in [2023, 2024]]
    
    df_k = pd.concat([pd.read_parquet(f, columns=["timestamp", "open", "high", "low", "close", "volume"]) for f in k_files], ignore_index=True).drop_duplicates("timestamp").sort_values("timestamp").reset_index(drop=True)
    df_m = pd.concat([pd.read_parquet(f, columns=["timestamp", "sum_open_interest"]) for f in m_files], ignore_index=True).drop_duplicates("timestamp").sort_values("timestamp").reset_index(drop=True)
    df = pd.merge(df_k, df_m, on="timestamp", how="inner").sort_values("timestamp").reset_index(drop=True)
    
    df["dt"] = pd.to_datetime(df["timestamp"], unit="ms")
    val_start = pd.Timestamp("2023-07-01 00:00:00")
    val_end = pd.Timestamp("2024-12-31 23:55:00")
    
    # We load with warmup for 30d rolling stats
    warmup_start = val_start - pd.Timedelta(days=35)
    df = df[(df["dt"] >= warmup_start) & (df["dt"] <= val_end)].reset_index(drop=True)
    df["sum_open_interest"] = df["sum_open_interest"].replace(0.0, np.nan).ffill()
    
    print(f"   Loaded {len(df):,} bars (including 35d warmup from {df.dt.iloc[0]})")
    return df, val_start, val_end


def compute_features(df, W=3, roll_days=30):
    oi = df["sum_open_interest"]
    px = df["close"]
    vol = df["volume"]
    
    d_oi = (oi / oi.shift(W) - 1.0).fillna(0.0).values
    d_px = (px / px.shift(W) - 1.0).fillna(0.0).values
    
    roll_bars = roll_days * 288
    d_oi_s = pd.Series(d_oi)
    oi_mean = d_oi_s.rolling(roll_bars, min_periods=roll_bars // 2).mean().shift(W).fillna(0.0).values
    oi_std = d_oi_s.rolling(roll_bars, min_periods=roll_bars // 2).std().shift(W).fillna(1.0).values
    oi_std[oi_std < 1e-6] = 1e-6
    oi_z = (d_oi - oi_mean) / oi_std
    
    vol_mean24h = vol.rolling(288, min_periods=72).mean().shift(W).fillna(vol.mean()).values
    vol_mult = (vol.rolling(W).sum().values / (vol_mean24h * W + 1e-8))
    vol_mult = np.nan_to_num(vol_mult, nan=1.0)
    
    high_w = df["high"].rolling(W).max().values
    low_w = df["low"].rolling(W).min().values
    open_w = df["open"].shift(W - 1).values
    close_w = px.values
    rng = high_w - low_w + 1e-8
    lower_body = np.minimum(open_w, close_w)
    upper_body = np.maximum(open_w, close_w)
    lower_tail = np.maximum(0.0, (lower_body - low_w) / rng)
    upper_tail = np.maximum(0.0, (high_w - upper_body) / rng)
    
    return oi_z, d_px, vol_mult, lower_tail, upper_tail


@numba.njit
def sim_val(open_px, high_px, low_px, close_px, sig_mask, val_mask,
            direction, tp_pct, sl_pct, max_hold):
    n = len(open_px)
    max_trades = 5000
    rets = np.zeros(max_trades, dtype=np.float64)
    sig_bars = np.zeros(max_trades, dtype=np.int64)
    trade_count = 0
    
    i = 0
    while i < n - max_hold - 2:
        if sig_mask[i] and val_mask[i] and trade_count < max_trades:
            entry = open_px[i + 1]
            exit_bar = i + 1 + max_hold
            exit_px = close_px[exit_bar]
            
            for step in range(1, max_hold + 1):
                cur = i + 1 + step
                if direction == 1:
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
                else:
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
            sig_bars[trade_count] = i
            trade_count += 1
            i = exit_bar + 1
        else:
            i += 1
            
    return rets[:trade_count], sig_bars[:trade_count]


def run_validation():
    df, val_start, val_end = load_val_data()
    val_mask = (df["dt"] >= val_start).values
    
    oi_z, d_px, vol_mult, lower_tail, upper_tail = compute_features(df, W=3, roll_days=30)
    
    open_px = df["open"].values
    high_px = df["high"].values
    low_px = df["low"].values
    close_px = df["close"].values
    years = df["dt"].dt.year.values
    fee = 0.0008
    
    candidates = [
        ("Candidate 1A (Long)", 1, -3.5, 2.5, 0.40, 0.0, 0.0, 24, "Time 2h"),
        ("Candidate 1B (Long)", 1, -4.0, 2.0, 0.40, 0.0, 0.0, 24, "Time 2h"),
        ("Candidate 1C (Long)", 1, -4.0, 2.0, 0.50, 0.0, 0.0, 24, "Time 2h"),
        ("Candidate 2  (Long)", 1, -4.0, 2.0, 0.40, 0.02, 0.01, 48, "TP 2% / SL 1%"),
        ("Best Short Attempt", -1, -4.0, 4.0, 0.50, 0.0, 0.0, 96, "Time 8h"),
    ]
    
    print("\n" + "=" * 105)
    print("           [VALIDATION 검증 결과: 2023-07-01 ~ 2024-12-31 (1.5년 ETF 전환기)]")
    print("=" * 105)
    print(f"{'Model Name':<22} | {'Trades':<7} | {'Annual N':<8} | {'Win Rate':<8} | {'Gross%':<8} | {'Net%':<8} | {'2023H2 Net':<11} | {'2024 Net'}")
    print("-" * 105)
    
    for name, direction, z_thr, v_thr, tail_thr, tp, sl, h_bars, rule_str in candidates:
        if direction == 1:
            sig = (oi_z < z_thr) & (d_px < 0) & (vol_mult >= v_thr) & (lower_tail >= tail_thr)
        else:
            sig = (oi_z < z_thr) & (d_px > 0) & (vol_mult >= v_thr) & (upper_tail >= tail_thr)
            
        rets, idxs = sim_val(open_px, high_px, low_px, close_px, sig, val_mask,
                             direction, tp, sl, h_bars)
        n = len(rets)
        if n == 0:
            print(f"{name:<22} | {0:<7} | {'N/A'}")
            continue
            
        wr = np.mean(rets > fee) * 100
        gross = np.mean(rets) * 100
        net = (np.mean(rets) - fee) * 100
        ann_n = n / 1.5
        
        tr_years = years[idxs]
        n_23 = np.sum(tr_years == 2023)
        n_24 = np.sum(tr_years == 2024)
        net_23 = (np.mean(rets[tr_years == 2023]) - fee) * 100 if n_23 > 0 else 0.0
        net_24 = (np.mean(rets[tr_years == 2024]) - fee) * 100 if n_24 > 0 else 0.0
        
        print(f"{name:<22} | {n:<7} | {ann_n:<8.1f} | {wr:<7.1f}% | {gross:<7.3f}% | {net:<7.3f}% | {net_23:<+10.3f}% | {net_24:<+.3f}%")
        
    print("=" * 105)


if __name__ == "__main__":
    run_validation()

