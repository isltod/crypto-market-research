import os
import glob
import pandas as pd
import numpy as np

base = r"e:\Devs\crypto_asset_auto_trader\datalake\raw\binance_um"
k_files = sorted(glob.glob(os.path.join(base, "klines", "symbol=BTCUSDT", "interval=1h", "*.parquet")))
m_files = sorted(glob.glob(os.path.join(base, "metrics", "symbol=BTCUSDT", "*.parquet")))

df_k = pd.concat([pd.read_parquet(f, columns=["timestamp", "open", "high", "low", "close", "volume"]) for f in k_files], ignore_index=True).drop_duplicates("timestamp").sort_values("timestamp").reset_index(drop=True)
df_m = pd.concat([pd.read_parquet(f, columns=["timestamp", "sum_open_interest"]) for f in m_files], ignore_index=True).drop_duplicates("timestamp").sort_values("timestamp").reset_index(drop=True)

df_m["dt"] = pd.to_datetime(df_m["timestamp"], unit="ms")
df_m = df_m.set_index("dt").resample("1h").last().dropna().reset_index()
df_k["timestamp"] = pd.to_datetime(df_k["timestamp"]).astype(np.int64) // 10**6
df_m["timestamp"] = df_m["dt"].astype(np.int64) // 10**6

df = pd.merge(df_k, df_m[["timestamp", "sum_open_interest"]], on="timestamp").sort_values("timestamp").reset_index(drop=True)
df["sum_open_interest"] = df["sum_open_interest"].replace(0.0, np.nan).ffill()
df["dt"] = pd.to_datetime(df["timestamp"], unit="ms")
df["year"] = df["dt"].dt.year

# 4H OI delta and price delta
df["d_oi_4h"] = df["sum_open_interest"] / df["sum_open_interest"].shift(4) - 1.0
df["d_px_4h"] = df["close"] / df["close"].shift(4) - 1.0

# 24h, 48h, 72h forward return
df["fwd_24h"] = (df["close"].shift(-24) / df["open"].shift(-1) - 1.0) * 100
df["fwd_48h"] = (df["close"].shift(-48) / df["open"].shift(-1) - 1.0) * 100
df["fwd_72h"] = (df["close"].shift(-72) / df["open"].shift(-1) - 1.0) * 100

# Rolling 30d local quantile of 4H OI drop
roll = 30 * 24
df["oi_q01"] = df["d_oi_4h"].rolling(roll, min_periods=roll//2).quantile(0.01).shift(4)

# Macro Flush condition
macro_flush = (df["d_oi_4h"] < df["oi_q01"]) & (df["d_px_4h"] < -0.03)

print(f"Total BTC 1H Macro Flushes (d_oi_4h < 30d 1% cut, 4h price drop < -3%): {macro_flush.sum()}")
print(f"  Forward 24h: {df.loc[macro_flush, 'fwd_24h'].mean():+.3f}% (WR: {(df.loc[macro_flush, 'fwd_24h']>0).mean()*100:.1f}%)")
print(f"  Forward 48h: {df.loc[macro_flush, 'fwd_48h'].mean():+.3f}% (WR: {(df.loc[macro_flush, 'fwd_48h']>0).mean()*100:.1f}%)")
print(f"  Forward 72h: {df.loc[macro_flush, 'fwd_72h'].mean():+.3f}% (WR: {(df.loc[macro_flush, 'fwd_72h']>0).mean()*100:.1f}%)")

for y in [2021, 2022, 2023, 2024, 2025, 2026]:
    sub = macro_flush & (df["year"] == y)
    print(f"  {y} ({sub.sum()} events): 48h fwd return = {df.loc[sub, 'fwd_48h'].mean():+.3f}%")
