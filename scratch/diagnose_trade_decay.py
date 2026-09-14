import os
import glob
import time
import pandas as pd
import numpy as np

base = r"e:\Devs\crypto_asset_auto_trader\datalake\raw\binance_um"
k_files = sorted(glob.glob(os.path.join(base, "klines", "symbol=BTCUSDT", "interval=5m", "*.parquet")))
m_files = sorted(glob.glob(os.path.join(base, "metrics", "symbol=BTCUSDT", "*.parquet")))

df_k = pd.concat([pd.read_parquet(f, columns=["timestamp", "open", "high", "low", "close", "volume"]) for f in k_files], ignore_index=True).drop_duplicates("timestamp").sort_values("timestamp").reset_index(drop=True)
df_m = pd.concat([pd.read_parquet(f, columns=["timestamp", "sum_open_interest"]) for f in m_files], ignore_index=True).drop_duplicates("timestamp").sort_values("timestamp").reset_index(drop=True)
df = pd.merge(df_k, df_m, on="timestamp").sort_values("timestamp").reset_index(drop=True)

df["dt"] = pd.to_datetime(df["timestamp"], unit="ms")
df["year"] = df["dt"].dt.year

# Replace 0 with NaN and ffill
df["sum_open_interest"] = df["sum_open_interest"].replace(0.0, np.nan).ffill()

# 15m changes (W=3)
W = 3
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

# Global quantiles
oi_q_002 = df["d_oi"].quantile(0.002)
oi_q_005 = df["d_oi"].quantile(0.005)
oi_q_010 = df["d_oi"].quantile(0.010)

print(f"Global 15m OI drop thresholds (Cleaned 0.0s) across 2021~2026:")
print(f"  하위 0.2%: {oi_q_002*100:.3f}% (즉, 15분 만에 OI -{abs(oi_q_002)*100:.2f}% 이상 급감)")
print(f"  하위 0.5%: {oi_q_005*100:.3f}%")
print(f"  하위 1.0%: {oi_q_010*100:.3f}%\n")

summary_rows = []
for yr, g in df.groupby("year"):
    tot_bars = len(g)
    mean_oi = g["sum_open_interest"].mean()
    mean_close = g["close"].mean()
    local_q002 = g["d_oi"].quantile(0.002)
    local_q005 = g["d_oi"].quantile(0.005)
    
    # Global threshold hits
    hit_g002 = (g["d_oi"] < oi_q_002).sum()
    hit_g005 = (g["d_oi"] < oi_q_005).sum()
    
    # Core Long signal (OI < global_0.5%, Vol > 2.5x, Tail >= 25%, d_px < 0)
    sig_core = (g["d_oi"] < oi_q_005) & (g["vol_mult"] > 2.5) & (g["lower_tail"] >= 0.25) & (g["d_px"] < 0)
    sig_regime = sig_core & g["above_4h"]
    
    # Local adaptive Long signal (OI < local_0.5%, Vol > 2.5x, Tail >= 25%, d_px < 0)
    sig_adaptive_core = (g["d_oi"] < local_q005) & (g["vol_mult"] > 2.5) & (g["lower_tail"] >= 0.25) & (g["d_px"] < 0)
    sig_adaptive_regime = sig_adaptive_core & g["above_4h"]
    
    # Time spent above 4h EMA
    pct_above_4h = g["above_4h"].mean() * 100
    
    summary_rows.append({
        "Year": yr,
        "Bars": tot_bars,
        "Avg BTC Price": f"${mean_close:,.0f}",
        "Local 0.2% OI Cut": f"{local_q002*100:.2f}%",
        "Local 0.5% OI Cut": f"{local_q005*100:.2f}%",
        "Global 0.2% Hits": hit_g002,
        "Global 0.5% Hits": hit_g005,
        "Above 4H EMA%": f"{pct_above_4h:.1f}%",
        "Static 3 Core": sig_core.sum(),
        "Static +4H Regime": sig_regime.sum(),
        "Adaptive 3 Core": sig_adaptive_core.sum(),
        "Adaptive +4H": sig_adaptive_regime.sum(),
    })

res = pd.DataFrame(summary_rows)
print(res.to_string(index=False))

# Now let's examine why +4H Regime kills so many signals
print("\n" + "="*80)
print("Diagnostic: Why does 4H Regime kill so many signals?")
print("="*80)
all_core_long = (df["d_oi"] < oi_q_005) & (df["vol_mult"] > 2.5) & (df["lower_tail"] >= 0.25) & (df["d_px"] < 0)
killed_by_4h = all_core_long & (~df["above_4h"])
survived_4h = all_core_long & df["above_4h"]

print(f"Total Static Core Long signals: {all_core_long.sum()}")
print(f"  Killed by 4H Regime (below 4H EMA): {killed_by_4h.sum()} ({killed_by_4h.sum()/all_core_long.sum()*100:.1f}%)")
print(f"  Survived 4H Regime (above 4H EMA): {survived_4h.sum()} ({survived_4h.sum()/all_core_long.sum()*100:.1f}%)")

# Let's inspect what happens to the trades killed by 4H EMA vs survived
# Forward 2h return
fwd_ret_2h = (df["close"].shift(-24) / df["open"].shift(-1) - 1.0) * 100
print(f"\nForward 2h Return of Surviving Signals (Above 4H EMA): {fwd_ret_2h[survived_4h].mean():.3f}% (Win rate: {(fwd_ret_2h[survived_4h]>0.08).mean()*100:.1f}%, N={survived_4h.sum()})")
print(f"Forward 2h Return of Killed Signals (Below 4H EMA): {fwd_ret_2h[killed_by_4h].mean():.3f}% (Win rate: {(fwd_ret_2h[killed_by_4h]>0.08).mean()*100:.1f}%, N={killed_by_4h.sum()})")
