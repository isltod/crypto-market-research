"""
Probe: Liquidation Flush Absorption (3 Core Triggers vs +4H Regime Filter)
=========================================================================
Triggers:
  2. OI Flush: 15m/1h OI drop below historical quantile (bottom 2%, 1%, 0.5%)
  3. Volume Spike: 24h rolling volume multiple > 2.0x, 2.5x, 3.0x
  4. Absorption Tail: Lower shadow (for Long) or Upper shadow (for Short) >= 30% of range
Ablation:
  1. 4H Regime Filter: 4H EMA 200 / Macro Bull/Chop vs Bear

Strict Gate 1: Signal at Close[i] -> Entry at Open[i+1].
Taker Fee: 0.08% round-trip (0.04% x 2 fills for single-asset).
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
DATALAKE = os.path.join(BASE_DIR, "datalake", "raw", "binance_um")


def load_data():
    print(">> [1/4] Loading BTC 5m klines and metrics...")
    t0 = time.time()
    k_files = sorted(glob.glob(os.path.join(DATALAKE, "klines", "symbol=BTCUSDT", "interval=5m", "*.parquet")))
    m_files = sorted(glob.glob(os.path.join(DATALAKE, "metrics", "symbol=BTCUSDT", "*.parquet")))
    
    df_k = pd.concat([pd.read_parquet(f, columns=["timestamp", "open", "high", "low", "close", "volume"]) for f in k_files], ignore_index=True)
    df_k = df_k.drop_duplicates("timestamp").sort_values("timestamp").reset_index(drop=True)
    
    df_m = pd.concat([pd.read_parquet(f, columns=["timestamp", "sum_open_interest", "sum_taker_long_short_vol_ratio"]) for f in m_files], ignore_index=True)
    df_m = df_m.drop_duplicates("timestamp").sort_values("timestamp").reset_index(drop=True)
    
    df = pd.merge(df_k, df_m, on="timestamp", how="inner").sort_values("timestamp").reset_index(drop=True)
    print(f"   Loaded {len(df):,} bars ({df.timestamp.iloc[0]} ~ {df.timestamp.iloc[-1]}) in {time.time()-t0:.2f}s")
    return df


def prepare_features(df, W=3):
    """
    W = 3 bars = 15m window
    """
    oi = df["sum_open_interest"]
    px = df["close"]
    vol = df["volume"]
    
    # 15m changes
    d_oi = (oi / oi.shift(W) - 1.0).fillna(0.0).values
    d_px = (px / px.shift(W) - 1.0).fillna(0.0).values
    
    # 24h rolling volume mean (288 5m bars)
    vol_mean24h = vol.rolling(288, min_periods=72).mean().shift(W).fillna(vol.mean())
    vol_mult = (vol.rolling(W).sum() / (vol_mean24h * W)).fillna(1.0).values
    
    # Absorption tail ratio on W-bar aggregate
    high_w = df["high"].rolling(W).max().values
    low_w = df["low"].rolling(W).min().values
    open_w = df["open"].shift(W - 1).values
    close_w = px.values
    
    rng = high_w - low_w + 1e-8
    lower_body = np.minimum(open_w, close_w)
    upper_body = np.maximum(open_w, close_w)
    
    lower_shadow_ratio = np.maximum(0.0, (lower_body - low_w) / rng)
    upper_shadow_ratio = np.maximum(0.0, (high_w - upper_body) / rng)
    
    # 4H EMA 200 calculation (4H = 48 5m bars, 200 4H bars = 9,600 5m bars)
    ema200_4h = px.ewm(span=9600, adjust=False).mean().values
    is_above_4h_ema = (px.values >= ema200_4h)
    
    return d_oi, d_px, vol_mult, lower_shadow_ratio, upper_shadow_ratio, is_above_4h_ema


@numba.njit
def backtest_liquidation(open_px, high_px, low_px, close_px,
                         signals, tp_pct, sl_pct, max_hold_bars):
    """
    Simulates trades with TP / SL and Max Holding Horizon.
    Strict Gate 1: Signal at Close[i] -> Entry at Open[i+1].
    """
    n = len(open_px)
    max_trades = 20000
    rets = np.zeros(max_trades, dtype=np.float64)
    holds = np.zeros(max_trades, dtype=np.int64)
    outcomes = np.zeros(max_trades, dtype=np.int64)  # 1: TP, -1: SL, 0: Time
    trade_count = 0
    
    i = 0
    while i < n - max_hold_bars - 2:
        sig = signals[i]
        if sig != 0 and trade_count < max_trades:
            entry = open_px[i + 1]
            exit_bar = i + 1 + max_hold_bars
            exit_px = close_px[exit_bar]
            outcome = 0
            
            for step in range(1, max_hold_bars + 1):
                cur = i + 1 + step
                # Check intra-bar High and Low
                if sig == 1: # Long
                    ret_high = high_px[cur] / entry - 1.0
                    ret_low = low_px[cur] / entry - 1.0
                    if sl_pct > 0 and ret_low <= -sl_pct:
                        exit_bar = cur
                        exit_px = entry * (1.0 - sl_pct)
                        outcome = -1
                        break
                    if tp_pct > 0 and ret_high >= tp_pct:
                        exit_bar = cur
                        exit_px = entry * (1.0 + tp_pct)
                        outcome = 1
                        break
                else: # Short
                    ret_high = -(high_px[cur] / entry - 1.0)
                    ret_low = -(low_px[cur] / entry - 1.0)
                    if sl_pct > 0 and ret_high <= -sl_pct:
                        exit_bar = cur
                        exit_px = entry * (1.0 + sl_pct)
                        outcome = -1
                        break
                    if tp_pct > 0 and ret_low >= tp_pct:
                        exit_bar = cur
                        exit_px = entry * (1.0 - tp_pct)
                        outcome = 1
                        break
            
            # Final trade return
            ret = (exit_px / entry - 1.0) * sig
            rets[trade_count] = ret
            holds[trade_count] = exit_bar - (i + 1)
            outcomes[trade_count] = outcome
            trade_count += 1
            
            i = exit_bar + 1
        else:
            i += 1
            
    return rets[:trade_count], holds[:trade_count], outcomes[:trade_count]


def run_probe():
    df = load_data()
    open_px = df["open"].values
    high_px = df["high"].values
    low_px = df["low"].values
    close_px = df["close"].values
    
    print(">> [2/4] Computing physical indicators (OI delta, volume multiple, wick shadows)...")
    d_oi, d_px, v_mult, lower_tail, upper_tail, is_above_4h = prepare_features(df, W=3)
    
    fee_roundtrip = 0.0008  # 0.08% roundtrip (VIP 0 taker 0.04% x 2)
    
    # ── Test Grids ──
    # OI drop quantiles: bottom 1%, bottom 0.5%, bottom 0.2%
    oi_quantiles = [0.01, 0.005, 0.002]
    vol_thresholds = [2.0, 2.5, 3.0]
    tail_thresholds = [0.0, 0.25, 0.35]  # 0.0 means no tail filter (raw)
    
    # TP / SL settings:
    # 1. Pure time-exit (no TP/SL) at 1h, 2h, 4h
    # 2. Asymmetric TP/SL (TP +2.0% / SL -1.0%, TP +3.0% / SL -1.5%, TP +4.0% / SL -2.0%)
    tps_sls = [
        (0.0, 0.0, 12, "1h time-exit"),
        (0.0, 0.0, 24, "2h time-exit"),
        (0.0, 0.0, 48, "4h time-exit"),
        (0.02, 0.01, 48, "TP 2% / SL 1% (4h max)"),
        (0.03, 0.015, 48, "TP 3% / SL 1.5% (4h max)"),
        (0.04, 0.02, 48, "TP 4% / SL 2% (4h max)")
    ]
    
    results = []
    
    print("\n>> [3/4] Running ablation study: 3 Core Triggers vs +4H Regime...")
    
    for oi_q in oi_quantiles:
        oi_thr = np.quantile(d_oi, oi_q)
        for v_thr in vol_thresholds:
            for tail_thr in tail_thresholds:
                # Trigger 2 (OI Flush) + Trigger 3 (Volume Spike)
                base_long = (d_oi < oi_thr) & (v_mult > v_thr) & (d_px < 0)
                base_short = (d_oi < oi_thr) & (v_mult > v_thr) & (d_px > 0)
                
                # Trigger 4 (Absorption Tail)
                if tail_thr > 0.0:
                    long_sig = base_long & (lower_tail >= tail_thr)
                    short_sig = base_short & (upper_tail >= tail_thr)
                else:
                    long_sig = base_long
                    short_sig = base_short
                
                # Combined direction (1: Long, -1: Short)
                sig_raw = np.zeros(len(df), dtype=np.int64)
                sig_raw[long_sig] = 1
                sig_raw[short_sig] = -1
                
                # Trigger 1: 4H Regime filter
                # For Long: above 4H EMA (or non-crash). For Short: below 4H EMA.
                sig_regime = np.zeros(len(df), dtype=np.int64)
                sig_regime[long_sig & is_above_4h] = 1
                sig_regime[short_sig & (~is_above_4h)] = -1
                
                for tp, sl, h_bars, label in tps_sls:
                    for mode, sig_arr in [("3 Core (No 4H)", sig_raw), ("3 Core + 4H Regime", sig_regime)]:
                        rets, holds, outcomes = backtest_liquidation(
                            open_px, high_px, low_px, close_px,
                            sig_arr, tp, sl, h_bars
                        )
                        n = len(rets)
                        if n < 10:
                            continue
                            
                        gross = np.mean(rets) * 100.0
                        net = (np.mean(rets) - fee_roundtrip) * 100.0
                        win_rate = np.mean(rets > fee_roundtrip) * 100.0
                        annual_trades = n / 5.66
                        
                        tp_rate = np.mean(outcomes == 1) * 100.0 if tp > 0 else 0.0
                        sl_rate = np.mean(outcomes == -1) * 100.0 if sl > 0 else 0.0
                        
                        results.append({
                            "mode": mode,
                            "oi_q": f"하위 {oi_q*100:.1f}%",
                            "vol_mult": f">{v_thr}x",
                            "tail": f">={int(tail_thr*100)}%" if tail_thr > 0 else "None",
                            "exit_rule": label,
                            "trades": n,
                            "annual_n": round(annual_trades, 1),
                            "win_rate%": round(win_rate, 2),
                            "gross%": round(gross, 3),
                            "net%": round(net, 3),
                            "tp_rate%": round(tp_rate, 1),
                            "sl_rate%": round(sl_rate, 1)
                        })

    res_df = pd.DataFrame(results)
    out_csv = os.path.join(BASE_DIR, "scratch", "liquidation_probe_results.csv")
    res_df.to_csv(out_csv, index=False, encoding="utf-8-sig")
    print(f">> [4/4] Probe complete! Saved {len(res_df)} results to {out_csv}\n")
    return res_df


def print_summary(df):
    print("=" * 110)
    print("           [청산 연쇄 소진 흡수 모델: 3 Core vs 4H 관제탑 어블레이션 검증]")
    print("=" * 110)
    
    # Compare Mode averages
    print("\n[1] 3 Core 트리거 단독 vs 4H 관제탑 추가 시 평균 비교")
    print("-" * 110)
    mode_comp = df.groupby("mode").agg({
        "trades": "mean", "annual_n": "mean", "win_rate%": "mean",
        "gross%": "mean", "net%": "mean"
    })
    print(mode_comp.round(3).to_string())
    
    # Filter for positive net returns
    pos = df[df["net%"] > 0]
    print(f"\n>> 수수료(0.08%) 차감 후 순이익(Net > 0) 달성 조합: {len(pos)} / {len(df)} ({len(pos)/len(df)*100:.1f}%)")
    
    high_margin = df[df["net%"] >= 0.20]
    print(f">> Gate 3 채택 기준(Net >= +0.20%, 수수료 2배 초과) 달성 조합: {len(high_margin)} / {len(df)} ({len(high_margin)/len(df)*100:.1f}%)")
    
    print("\n" + "-" * 110)
    print("  [TOP 10: 3 Core 트리거 단독 (관제탑 없이 순수 흡수력만으로 승부)]")
    print("-" * 110)
    top_core = df[df["mode"] == "3 Core (No 4H)"].sort_values("net%", ascending=False).head(10)
    cols = ["oi_q", "vol_mult", "tail", "exit_rule", "trades", "annual_n", "win_rate%", "gross%", "net%", "tp_rate%", "sl_rate%"]
    print(top_core[cols].to_string(index=False))
    
    print("\n" + "-" * 110)
    print("  [TOP 10: 3 Core + 4H 관제탑 레짐 우산 결합]")
    print("-" * 110)
    top_regime = df[df["mode"] == "3 Core + 4H Regime"].sort_values("net%", ascending=False).head(10)
    print(top_regime[cols].to_string(index=False))
    
    print("\n" + "-" * 110)
    print("  [흡수 캔들 꼬리(Tail) 필터의 효과]")
    print("-" * 110)
    tail_comp = df.groupby("tail").agg({
        "win_rate%": "mean", "gross%": "mean", "net%": "mean"
    })
    print(tail_comp.round(3).to_string())
    
    print("\n" + "-" * 110)
    print("  [청산 방식(시간 청산 vs 손익비 2:1 TP/SL)별 성적표]")
    print("-" * 110)
    exit_comp = df.groupby("exit_rule").agg({
        "win_rate%": "mean", "gross%": "mean", "net%": "mean"
    }).sort_values("net%", ascending=False)
    print(exit_comp.round(3).to_string())
    print("=" * 110)


if __name__ == "__main__":
    df = run_probe()
    print_summary(df)

