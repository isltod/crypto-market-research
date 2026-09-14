"""
Cross-Asset Residual Reversal Grid Search Probe
===============================================
Tests Event-Driven Lead-Lag Residual Mean Reversion across:
- Timeframes: 5m, 15m, 30m, 1h
- Beta lookback windows: 3h, 6h, 12h, 24h, 48h
- Entry z-score thresholds: 2.0, 2.5, 3.0, 3.5, 4.0
- Holding horizons: 15m, 30m, 1h, 2h, 4h, 8h, dynamic z=0
- Stop-losses: None, 3%, 5%, 7%, 10%
- Universes: Mega 3, Major 6, Full 12, plus individual pair breakdowns

Strict Gate 1: Signal at Close[i] -> Entry at Open[i+1].
Fee: 0.20% round-trip (4 fills * 0.05%).
"""

import os
import sys
import glob
import time
import numpy as np
import pandas as pd
import numba

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8")

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DATALAKE = os.path.join(BASE_DIR, "datalake", "raw", "binance_um", "klines")

MAJORS = [
    "ETHUSDT", "SOLUSDT", "BNBUSDT", "XRPUSDT", "DOGEUSDT", "ADAUSDT",
    "AVAXUSDT", "DOTUSDT", "LINKUSDT", "LTCUSDT", "NEARUSDT", "1000SHIBUSDT"
]

MEGA3 = ["ETHUSDT", "SOLUSDT", "BNBUSDT"]
MAJOR6 = ["ETHUSDT", "SOLUSDT", "BNBUSDT", "XRPUSDT", "DOGEUSDT", "ADAUSDT"]

TRAIN_SPLIT_DATE = pd.Timestamp("2023-07-01")


def load_5m_data():
    print(">> [1/4] Loading 5m klines from datalake...")
    t0 = time.time()
    dfs = {}
    
    # Load BTC
    btc_files = sorted(glob.glob(os.path.join(DATALAKE, "symbol=BTCUSDT", "interval=5m", "*.parquet")))
    df_btc = pd.concat([pd.read_parquet(f, columns=["timestamp", "open", "high", "low", "close"]) for f in btc_files], ignore_index=True)
    df_btc = df_btc.drop_duplicates(subset=["timestamp"]).sort_values("timestamp").reset_index(drop=True)
    dfs["BTCUSDT"] = df_btc
    
    # Load Alts
    for sym in MAJORS:
        files = sorted(glob.glob(os.path.join(DATALAKE, f"symbol={sym}", "interval=5m", "*.parquet")))
        if not files:
            print(f"Warning: No files for {sym}")
            continue
        df = pd.concat([pd.read_parquet(f, columns=["timestamp", "open", "high", "low", "close"]) for f in files], ignore_index=True)
        df = df.drop_duplicates(subset=["timestamp"]).sort_values("timestamp").reset_index(drop=True)
        dfs[sym] = df

    print(f"   Loaded BTC + {len(dfs)-1} Alts in {time.time()-t0:.2f}s")
    return dfs


def resample_pair(df_alt, df_btc, freq_str):
    if freq_str == "5m":
        m = pd.merge(df_alt, df_btc, on="timestamp", suffixes=("_alt", "_btc")).sort_values("timestamp").reset_index(drop=True)
        return m
    
    rule_map = {"15m": "15min", "30m": "30min", "1h": "1h"}
    rule = rule_map[freq_str]
    
    a_res = df_alt.set_index("timestamp").resample(rule).agg({
        "open": "first", "high": "max", "low": "min", "close": "last"
    }).dropna().reset_index()
    
    b_res = df_btc.set_index("timestamp").resample(rule).agg({
        "open": "first", "high": "max", "low": "min", "close": "last"
    }).dropna().reset_index()
    
    m = pd.merge(a_res, b_res, on="timestamp", suffixes=("_alt", "_btc")).sort_values("timestamp").reset_index(drop=True)
    return m


def compute_zscores(df, window_bars):
    close_a = df["close_alt"].values
    close_b = df["close_btc"].values
    
    ret_a = np.zeros(len(close_a))
    ret_b = np.zeros(len(close_b))
    ret_a[1:] = np.log(close_a[1:] / close_a[:-1])
    ret_b[1:] = np.log(close_b[1:] / close_b[:-1])
    
    s_a = pd.Series(ret_a)
    s_b = pd.Series(ret_b)
    
    cov = s_a.rolling(window_bars, min_periods=window_bars).cov(s_b)
    var = s_b.rolling(window_bars, min_periods=window_bars).var()
    beta = cov / var
    
    mean_a = s_a.rolling(window_bars, min_periods=window_bars).mean()
    mean_b = s_b.rolling(window_bars, min_periods=window_bars).mean()
    alpha = mean_a - beta * mean_b
    
    res = s_a - (alpha + beta * s_b)
    res_mean = res.rolling(window_bars, min_periods=window_bars).mean()
    res_std = res.rolling(window_bars, min_periods=window_bars).std()
    
    z = (res - res_mean) / res_std
    return z.fillna(0.0).values


@numba.njit
def simulate_signals(open_alt, close_alt, open_btc, close_btc, z, is_train_mask,
                     entry_z, horizon_bars, is_dynamic_exit, sl_pct):
    n = len(z)
    
    # Preallocate trade records: [ret, is_train, stopped_out]
    max_trades = 20000
    rets = np.zeros(max_trades, dtype=np.float64)
    is_train_arr = np.zeros(max_trades, dtype=np.bool_)
    stopped_arr = np.zeros(max_trades, dtype=np.bool_)
    trade_count = 0
    
    i = 0
    # ensure room for horizon
    max_h = horizon_bars if horizon_bars > 0 else 96
    while i < n - max_h - 2:
        sig = 0
        if z[i] < -entry_z:
            sig = 1   # Long Alt, Short BTC
        elif z[i] > entry_z:
            sig = -1  # Short Alt, Long BTC
            
        if sig != 0 and trade_count < max_trades:
            # Enter at next bar Open
            entry_alt = open_alt[i + 1]
            entry_btc = open_btc[i + 1]
            is_train = is_train_mask[i + 1]
            
            exit_bar = i + 1 + max_h
            stopped = False
            
            for step in range(1, max_h + 1):
                cur_bar = i + 1 + step
                # Evaluate intermediate cumulative spread return
                r_a = (close_alt[cur_bar] / entry_alt - 1.0) * sig
                r_b = (close_btc[cur_bar] / entry_btc - 1.0) * (-sig)
                cur_spread = 0.5 * (r_a + r_b)
                
                # Check Stop Loss
                if sl_pct > 0.0 and cur_spread <= -sl_pct:
                    exit_bar = cur_bar
                    stopped = True
                    break
                
                # Check Dynamic Exit (z reverts to 0 or flips)
                if is_dynamic_exit:
                    if (sig == 1 and z[cur_bar] >= 0.0) or (sig == -1 and z[cur_bar] <= 0.0):
                        exit_bar = cur_bar
                        break
                elif step == horizon_bars:
                    exit_bar = cur_bar
                    break
            
            final_alt = close_alt[exit_bar]
            final_btc = close_btc[exit_bar]
            ret_a = (final_alt / entry_alt - 1.0) * sig
            ret_b = (final_btc / entry_btc - 1.0) * (-sig)
            spread_ret = 0.5 * (ret_a + ret_b)
            
            rets[trade_count] = spread_ret
            is_train_arr[trade_count] = is_train
            stopped_arr[trade_count] = stopped
            trade_count += 1
            
            i = exit_bar + 1
        else:
            i += 1
            
    return rets[:trade_count], is_train_arr[:trade_count], stopped_arr[:trade_count]


def run_grid():
    dfs = load_5m_data()
    df_btc = dfs["BTCUSDT"]
    
    timeframes = ["5m", "15m", "30m", "1h"]
    beta_hours = [3, 6, 12, 24, 48]
    entry_zs = [2.0, 2.5, 3.0, 3.5, 4.0]
    
    # horizons in hours (0 for dynamic z-exit)
    horizons_hours = [0.25, 0.5, 1.0, 2.0, 4.0, 8.0, 0.0]  # 0.0 is dynamic z=0
    sl_pcts = [0.0, 0.03, 0.05, 0.07, 0.10]
    
    tf_bars_per_hour = {"5m": 12, "15m": 4, "30m": 2, "1h": 1}
    
    print("\n>> [2/4] Pre-processing and caching resampled pairs and z-scores...")
    # Cache structure: cache[tf][sym] = (df, {beta_h: z_array})
    cache = {}
    
    for tf in timeframes:
        t_start_tf = time.time()
        cache[tf] = {}
        bph = tf_bars_per_hour[tf]
        for sym in MAJORS:
            if sym not in dfs:
                continue
            pair_df = resample_pair(dfs[sym], df_btc, tf)
            z_dict = {}
            for bh in beta_hours:
                w_bars = max(int(bh * bph), 6)
                z_dict[bh] = compute_zscores(pair_df, w_bars)
            cache[tf][sym] = (pair_df, z_dict)
        print(f"   Prepped TF={tf:3s} ({len(cache[tf])} pairs) in {time.time()-t_start_tf:.2f}s")
    
    print("\n>> [3/4] Running Numba Grid Search across all parameter combinations...")
    t_sim_start = time.time()
    
    results = []
    total_combos = len(timeframes) * len(beta_hours) * len(entry_zs) * len(horizons_hours) * len(sl_pcts)
    print(f"   Total core combinations to test: {total_combos} per universe/coin")
    
    combo_idx = 0
    fee_roundtrip = 0.0020  # 0.20% (4 fills x 0.05%)
    
    for tf in timeframes:
        bph = tf_bars_per_hour[tf]
        for bh in beta_hours:
            for ez in entry_zs:
                for hh in horizons_hours:
                    is_dynamic = (hh == 0.0)
                    h_bars = int(hh * bph) if not is_dynamic else int(8.0 * bph)
                    if not is_dynamic and h_bars < 1:
                        h_bars = 1
                    
                    for sl in sl_pcts:
                        combo_idx += 1
                        
                        # Store all trades for this combo across all coins
                        all_trades = []
                        all_is_train = []
                        all_stopped = []
                        
                        coin_results = {}
                        
                        for sym in MAJORS:
                            if sym not in cache[tf]:
                                continue
                            pair_df, z_dict = cache[tf][sym]
                            z_arr = z_dict[bh]
                            
                            oa = pair_df["open_alt"].values
                            ca = pair_df["close_alt"].values
                            ob = pair_df["open_btc"].values
                            cb = pair_df["close_btc"].values
                            is_train_mask = (pair_df["timestamp"] < TRAIN_SPLIT_DATE).values
                            
                            r, tr, st = simulate_signals(
                                oa, ca, ob, cb, z_arr, is_train_mask,
                                ez, h_bars, is_dynamic, sl
                            )
                            if len(r) > 0:
                                all_trades.append(r)
                                all_is_train.append(tr)
                                all_stopped.append(st)
                                coin_results[sym] = r
                        
                        if not all_trades:
                            continue
                            
                        trades_cat = np.concatenate(all_trades)
                        is_train_cat = np.concatenate(all_is_train)
                        stopped_cat = np.concatenate(all_stopped)
                        
                        n_total = len(trades_cat)
                        if n_total < 10:
                            continue
                            
                        gross_mean = np.mean(trades_cat) * 100.0
                        net_mean = (np.mean(trades_cat) - fee_roundtrip) * 100.0
                        win_rate = np.mean(trades_cat > fee_roundtrip) * 100.0
                        stop_rate = np.mean(stopped_cat) * 100.0
                        
                        # Train (IS) vs Test (OOS)
                        train_trades = trades_cat[is_train_cat]
                        test_trades = trades_cat[~is_train_cat]
                        
                        net_train = (np.mean(train_trades) - fee_roundtrip) * 100.0 if len(train_trades) > 5 else np.nan
                        net_test = (np.mean(test_trades) - fee_roundtrip) * 100.0 if len(test_trades) > 5 else np.nan
                        
                        results.append({
                            "tf": tf,
                            "beta_h": bh,
                            "entry_z": ez,
                            "horizon_h": "dynamic" if is_dynamic else f"{hh}h",
                            "sl_pct": f"{int(sl*100)}%" if sl > 0 else "None",
                            "trades": n_total,
                            "win_rate": win_rate,
                            "gross_ret%": gross_mean,
                            "net_ret%": net_mean,
                            "net_train%": net_train,
                            "net_test%": net_test,
                            "stop_rate%": stop_rate
                        })

    print(f">> [4/4] Simulation finished in {time.time()-t_sim_start:.2f}s! Evaluated {len(results)} active combinations.")
    
    res_df = pd.DataFrame(results)
    out_csv = os.path.join(BASE_DIR, "scratch", "grid_results.csv")
    res_df.to_csv(out_csv, index=False, encoding="utf-8-sig")
    print(f"   Full results saved to: {out_csv}")
    
    return res_df


def analyze_results(df):
    print("\n" + "=" * 100)
    print("                      [GRID SEARCH RESULT SUMMARY & AUDIT]")
    print("=" * 100)
    
    # Filter for fee survival
    survivors = df[df["net_ret%"] > 0.0]
    n_total = len(df)
    n_surv = len(survivors)
    print(f">> 전체 평가 조합: {n_total:,}개")
    print(f">> 수수료(0.20%) 차감 후 순이익(Net > 0) 생존 조합: {n_surv}개 ({n_surv/n_total*100:.2f}%)")
    
    high_survivors = df[df["net_ret%"] >= 0.20]
    print(f">> Gate 3 채택 기준(Net >= +0.20%, 수수료의 2배 마진) 생존 조합: {len(high_survivors)}개 ({len(high_survivors)/n_total*100:.2f}%)")
    
    print("\n" + "-" * 100)
    print("  [TOP 15 조합: 순익(Net Ret %) 기준]")
    print("-" * 100)
    cols = ["tf", "beta_h", "entry_z", "horizon_h", "sl_pct", "trades", "win_rate", "gross_ret%", "net_ret%", "net_train%", "net_test%", "stop_rate%"]
    top15 = df.sort_values("net_ret%", ascending=False).head(15)
    print(top15[cols].to_string(index=False))
    
    print("\n" + "-" * 100)
    print("  [타임프레임별 평균 성적표]")
    print("-" * 100)
    tf_grp = df.groupby("tf").agg({
        "trades": "mean", "win_rate": "mean", "gross_ret%": "mean", "net_ret%": "mean",
        "net_train%": "mean", "net_test%": "mean"
    }).loc[["5m", "15m", "30m", "1h"]]
    print(tf_grp.round(3).to_string())
    
    print("\n" + "-" * 100)
    print("  [진입 시그마(z)별 평균 성적표 - 단조성 검증]")
    print("-" * 100)
    z_grp = df.groupby("entry_z").agg({
        "trades": "mean", "win_rate": "mean", "gross_ret%": "mean", "net_ret%": "mean"
    })
    print(z_grp.round(3).to_string())
    
    print("\n" + "-" * 100)
    print("  [손절선(SL)별 평균 성적표 - 넉넉한 손절선 효과 검증]")
    print("-" * 100)
    sl_grp = df.groupby("sl_pct").agg({
        "trades": "mean", "win_rate": "mean", "gross_ret%": "mean", "net_ret%": "mean", "stop_rate%": "mean"
    })
    print(sl_grp.round(3).to_string())

    print("\n" + "-" * 100)
    print("  [보유 시간별 평균 성적표]")
    print("-" * 100)
    h_grp = df.groupby("horizon_h").agg({
        "trades": "mean", "win_rate": "mean", "gross_ret%": "mean", "net_ret%": "mean"
    })
    print(h_grp.round(3).to_string())
    
    print("=" * 100)


if __name__ == "__main__":
    df = run_grid()
    analyze_results(df)

