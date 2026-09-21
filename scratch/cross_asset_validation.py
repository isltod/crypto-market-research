"""
Cross-Asset Validation: Test Candidate Models on ETHUSDT and SOLUSDT
===================================================================
Tests zero-shot performance on ETH and SOL across 2022~2024 (Train + Validation).
"""

import os
import glob
import time
import numpy as np
import pandas as pd
import numba

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DATALAKE = os.path.join(BASE_DIR, "datalake", "raw", "binance_um")


def load_symbol_data(symbol, start_date="2022-01-01", end_date="2024-12-31"):
    k_files = sorted(glob.glob(os.path.join(DATALAKE, "klines", f"symbol={symbol}", "interval=5m", "*.parquet")))
    m_files = sorted(glob.glob(os.path.join(DATALAKE, "metrics", f"symbol={symbol}", "*.parquet")))
    
    df_k = pd.concat([pd.read_parquet(f, columns=["timestamp", "open", "high", "low", "close", "volume"]) for f in k_files], ignore_index=True).drop_duplicates("timestamp").sort_values("timestamp").reset_index(drop=True)
    df_m = pd.concat([pd.read_parquet(f, columns=["timestamp", "sum_open_interest"]) for f in m_files], ignore_index=True).drop_duplicates("timestamp").sort_values("timestamp").reset_index(drop=True)
    df = pd.merge(df_k, df_m, on="timestamp", how="inner").sort_values("timestamp").reset_index(drop=True)
    
    df["dt"] = pd.to_datetime(df["timestamp"], unit="ms")
    df = df[(df["dt"] >= pd.Timestamp(start_date) - pd.Timedelta(days=35)) & (df["dt"] <= pd.Timestamp(end_date))].reset_index(drop=True)
    df["sum_open_interest"] = df["sum_open_interest"].replace(0.0, np.nan).ffill()
    return df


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
    lower_tail = np.maximum(0.0, (lower_body - low_w) / rng)
    
    return oi_z, d_px, vol_mult, lower_tail


@numba.njit
def fast_sim(open_px, close_px, sig_mask, valid_mask, h_bars):
    n = len(open_px)
    max_trades = 5000
    rets = np.zeros(max_trades)
    sig_bars = np.zeros(max_trades, dtype=np.int64)
    cnt = 0
    i = 0
    while i < n - h_bars - 2:
        if sig_mask[i] and valid_mask[i] and cnt < max_trades:
            entry = open_px[i + 1]
            exit_px = close_px[i + 1 + h_bars]
            rets[cnt] = exit_px / entry - 1.0
            sig_bars[cnt] = i
            cnt += 1
            i = i + 1 + h_bars + 1
        else:
            i += 1
    return rets[:cnt], sig_bars[:cnt]


def test_cross_asset():
    fee = 0.0008
    print("=" * 105)
    print("      [교차 자산(Cross-Asset) 제로샷 검증: BTC 최적 고원 모델을 ETH, SOL에 적용]")
    print("=" * 105)
    
    for sym in ["BTCUSDT", "ETHUSDT", "SOLUSDT"]:
        df = load_symbol_data(sym, "2022-01-01", "2024-12-31")
        valid_mask = (df["dt"] >= pd.Timestamp("2022-01-01")).values
        oi_z, d_px, vol_mult, lower_tail = compute_features(df, W=3, roll_days=30)
        open_px = df["open"].values
        close_px = df["close"].values
        years = df["dt"].dt.year.values
        
        # Test Candidate 1B (Z=-4.0, Vol>=2.0x, Tail>=0.40, Time 2h)
        sig = (oi_z < -4.0) & (d_px < 0) & (vol_mult >= 2.0) & (lower_tail >= 0.40)
        rets, idxs = fast_sim(open_px, close_px, sig, valid_mask, 24)
        
        n = len(rets)
        wr = np.mean(rets > fee) * 100
        gross = np.mean(rets) * 100
        net = (np.mean(rets) - fee) * 100
        ann_n = n / 3.0
        
        tr_years = years[idxs]
        y_nets = []
        for y in [2022, 2023, 2024]:
            m = (tr_years == y)
            y_cnt = np.sum(m)
            y_net = (np.mean(rets[m]) - fee) * 100 if y_cnt > 0 else 0
            y_nets.append(f"{y}: {y_cnt}T({y_net:+.3f}%)")
            
        print(f"\n[{sym}] (2022~2024, 3년)")
        print(f"  총 거래: {n}회 (연 {ann_n:.1f}회) | 승률: {wr:.1f}% | Gross: {gross:+.3f}% | Net: {net:+.3f}%")
        print(f"  연도별: " + " | ".join(y_nets))
        
    print("\n" + "=" * 105)


if __name__ == "__main__":
    test_cross_asset()

