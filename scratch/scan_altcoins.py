import os
import glob
import pandas as pd
import numpy as np
from cross_asset_validation import load_symbol_data, compute_features, fast_sim

fee = 0.0008
print(f"{'Symbol':<12} | {'Trades':<7} | {'Ann_N':<6} | {'WinRate':<8} | {'Gross%':<8} | {'Net%':<8} | {'2022 Net':<10} | {'2023 Net':<10} | {'2024 Net'}")
print('-'*85)

for sym in ['SOLUSDT', 'DOGEUSDT', 'AVAXUSDT', 'LINKUSDT', 'BNBUSDT', 'ADAUSDT', 'XRPUSDT']:
    try:
        df = load_symbol_data(sym, '2022-01-01', '2024-12-31')
        valid_mask = (df['dt'] >= pd.Timestamp('2022-01-01')).values
        oi_z, d_px, vol_mult, lower_tail = compute_features(df, W=3, roll_days=30)
        open_px = df['open'].values
        close_px = df['close'].values
        years = df['dt'].dt.year.values
        
        sig = (oi_z < -4.0) & (d_px < 0) & (vol_mult >= 2.0) & (lower_tail >= 0.40)
        rets, idxs = fast_sim(open_px, close_px, sig, valid_mask, 24)
        
        n = len(rets)
        if n < 10:
            continue
        wr = np.mean(rets > fee) * 100
        gross = np.mean(rets) * 100
        net = (np.mean(rets) - fee) * 100
        ann_n = n / 3.0
        
        tr_years = years[idxs]
        n22 = (tr_years == 2022)
        n23 = (tr_years == 2023)
        n24 = (tr_years == 2024)
        net22 = (np.mean(rets[n22]) - fee) * 100 if np.sum(n22) > 0 else 0
        net23 = (np.mean(rets[n23]) - fee) * 100 if np.sum(n23) > 0 else 0
        net24 = (np.mean(rets[n24]) - fee) * 100 if np.sum(n24) > 0 else 0
        
        print(f"{sym:<12} | {n:<7} | {ann_n:<6.1f} | {wr:<7.1f}% | {gross:<7.3f}% | {net:<7.3f}% | {net22:<+9.3f}% | {net23:<+9.3f}% | {net24:<+.3f}%")
    except Exception as e:
        print(f"{sym}: error {e}")

