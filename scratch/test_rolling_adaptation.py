import os
import glob
import time
import pandas as pd
import numpy as np
import numba

base = r"e:\Devs\crypto_asset_auto_trader\datalake\raw\binance_um"
k_files = sorted(glob.glob(os.path.join(base, "klines", "symbol=BTCUSDT", "interval=5m", "*.parquet")))
m_files = sorted(glob.glob(os.path.join(base, "metrics", "symbol=BTCUSDT", "*.parquet")))

df_k = pd.concat([pd.read_parquet(f, columns=["timestamp", "open", "high", "low", "close", "volume"]) for f in k_files], ignore_index=True).drop_duplicates("timestamp").sort_values("timestamp").reset_index(drop=True)
df_m = pd.concat([pd.read_parquet(f, columns=["timestamp", "sum_open_interest"]) for f in m_files], ignore_index=True).drop_duplicates("timestamp").sort_values("timestamp").reset_index(drop=True)
df = pd.merge(df_k, df_m, on="timestamp").sort_values("timestamp").reset_index(drop=True)

df["dt"] = pd.to_datetime(df["timestamp"], unit="ms")
df["year"] = df["dt"].dt.year
df["sum_open_interest"] = df["sum_open_interest"].replace(0.0, np.nan).ffill()

W = 3 # 15m
df["d_oi"] = df["sum_open_interest"] / df["sum_open_interest"].shift(W) - 1.0
df["d_px"] = df["close"] / df["close"].shift(W) - 1.0
vol_mean24h = df["volume"].rolling(288, min_periods=72).mean().shift(W).fillna(df["volume"].mean())
df["vol_mult"] = df["volume"].rolling(W).sum() / (vol_mean24h * W)

# Wick shadows
high_w = df["high"].rolling(W).max().values
low_w = df["low"].rolling(W).min().values
open_w = df["open"].shift(W - 1).values
close_w = df["close"].values
rng = high_w - low_w + 1e-8
lower_body = np.minimum(open_w, close_w)
df["lower_tail"] = np.maximum(0.0, (lower_body - low_w) / rng)

# 4H EMA 200
df["ema200_4h"] = df["close"].ewm(span=9600, adjust=False).mean()
df["above_4h"] = df["close"] >= df["ema200_4h"]

# Rolling 30-day (8,640 bars) and 60-day (17,280 bars) local quantiles for d_oi
# To avoid lookahead, we shift(W)
print("Computing rolling quantiles (30d and 60d)...")
t0 = time.time()
roll_30d = 30 * 288
roll_60d = 60 * 288

# Using rolling quantile or rolling z-score
# Rolling z-score of d_oi:
oi_mean_30d = df["d_oi"].rolling(roll_30d, min_periods=roll_30d//2).mean().shift(W)
oi_std_30d = df["d_oi"].rolling(roll_30d, min_periods=roll_30d//2).std().shift(W)
df["oi_z_30d"] = (df["d_oi"] - oi_mean_30d) / (oi_std_30d + 1e-8)

# Also rolling 60d z-score
oi_mean_60d = df["d_oi"].rolling(roll_60d, min_periods=roll_60d//2).mean().shift(W)
oi_std_60d = df["d_oi"].rolling(roll_60d, min_periods=roll_60d//2).std().shift(W)
df["oi_z_60d"] = (df["d_oi"] - oi_mean_60d) / (oi_std_60d + 1e-8)

print(f"Computed in {time.time()-t0:.2f}s")

@numba.njit
def fast_backtest(open_px, high_px, low_px, close_px, sigs, tp_pct, sl_pct, max_hold):
    n = len(open_px)
    rets = np.zeros(20000, dtype=np.float64)
    sig_bars = np.zeros(20000, dtype=np.int64)
    cnt = 0
    i = 0
    while i < n - max_hold - 2:
        if sigs[i] != 0 and cnt < 20000:
            sig = sigs[i]
            entry = open_px[i + 1]
            exit_bar = i + 1 + max_hold
            exit_px = close_px[exit_bar]
            
            for step in range(1, max_hold + 1):
                cur = i + 1 + step
                if sig == 1:
                    if sl_pct > 0 and (low_px[cur] / entry - 1.0) <= -sl_pct:
                        exit_bar = cur
                        exit_px = entry * (1.0 - sl_pct)
                        break
                    if tp_pct > 0 and (high_px[cur] / entry - 1.0) >= tp_pct:
                        exit_bar = cur
                        exit_px = entry * (1.0 + tp_pct)
                        break
                elif sig == -1:
                    if sl_pct > 0 and (-(high_px[cur] / entry - 1.0)) <= -sl_pct:
                        exit_bar = cur
                        exit_px = entry * (1.0 + sl_pct)
                        break
                    if tp_pct > 0 and (-(low_px[cur] / entry - 1.0)) >= tp_pct:
                        exit_bar = cur
                        exit_px = entry * (1.0 - tp_pct)
                        break
            
            rets[cnt] = (exit_px / entry - 1.0) * sig
            sig_bars[cnt] = i
            cnt += 1
            i = exit_bar + 1
        else:
            i += 1
    return rets[:cnt], sig_bars[:cnt]

open_px = df["open"].values
high_px = df["high"].values
low_px = df["low"].values
close_px = df["close"].values
fee = 0.0008

# Compare 3 setups:
# Setup 1: Original Static Global (0.5% quantile = -1.68%)
# Setup 2: Rolling 30d z-score < -2.5
# Setup 3: Rolling 60d z-score < -2.5

oi_q_static = df["d_oi"].quantile(0.005)
sig_static_core = ((df["d_oi"] < oi_q_static) & (df["vol_mult"] > 2.5) & (df["lower_tail"] >= 0.25) & (df["d_px"] < 0)).astype(int).values
sig_static_regime = (sig_static_core == 1) & df["above_4h"].values

sig_roll30_core = ((df["oi_z_30d"] < -2.5) & (df["vol_mult"] > 2.5) & (df["lower_tail"] >= 0.25) & (df["d_px"] < 0)).astype(int).values
sig_roll30_regime = (sig_roll30_core == 1) & df["above_4h"].values

sig_roll60_core = ((df["oi_z_60d"] < -2.5) & (df["vol_mult"] > 2.5) & (df["lower_tail"] >= 0.25) & (df["d_px"] < 0)).astype(int).values
sig_roll60_regime = (sig_roll60_core == 1) & df["above_4h"].values

experiments = [
    ("Static Global (Core)", sig_static_core),
    ("Static Global (+4H)", sig_static_regime.astype(int)),
    ("Rolling 30d Z<-2.5 (Core)", sig_roll30_core),
    ("Rolling 30d Z<-2.5 (+4H)", sig_roll30_regime.astype(int)),
    ("Rolling 60d Z<-2.5 (Core)", sig_roll60_core),
    ("Rolling 60d Z<-2.5 (+4H)", sig_roll60_regime.astype(int)),
]

print("\n" + "="*95)
print(f"{'Experiment':<28} | {'Total Trades':<12} | {'Win Rate':<9} | {'Gross%':<8} | {'Net%':<8} | {'Annual N':<8}")
print("="*95)

for name, sig_arr in experiments:
    rets, idxs = fast_backtest(open_px, high_px, low_px, close_px, sig_arr, 0.03, 0.015, 48)
    n = len(rets)
    if n == 0:
        continue
    wr = np.mean(rets > fee) * 100
    gross = np.mean(rets) * 100
    net = (np.mean(rets) - fee) * 100
    ann_n = n / 5.66
    print(f"{name:<28} | {n:<12} | {wr:<8.1f}% | {gross:<7.3f}% | {net:<7.3f}% | {ann_n:<7.1f}")
    
    # Yearly breakdown
    trade_years = df["year"].iloc[idxs].values
    yr_str = []
    for y in [2021, 2022, 2023, 2024, 2025, 2026]:
        y_mask = (trade_years == y)
        y_n = np.sum(y_mask)
        y_net = (np.mean(rets[y_mask]) - fee) * 100 if y_n > 0 else 0.0
        yr_str.append(f"{y}: {y_n}T({y_net:+.2f}%)")
    print("   └─ " + " | ".join(yr_str))


