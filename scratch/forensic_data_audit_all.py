"""
Forensic Data Quality & Integrity Audit for All Required Data
============================================================
Audits:
  1. BTCUSDT + 12 Major Altcoins (5m Klines & Metrics)
  2. Timestamp continuity and gap detection (2021-01-01 to 2026-08-31)
  3. OHLC physical invariants (H >= max(O,C), L <= min(O,C), H >= L, P > 0)
  4. Volume & Taker Volume integrity (NaNs, Bounds, Frozen runs, Linear interpolation)
  5. Open Interest (OI) integrity (NaNs, Zeros, Frozen runs, Interpolation, Spikes)
  6. Timestamp alignment between Klines and Metrics
"""

import os
import sys
import glob
import time
import numpy as np
import pandas as pd

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8")

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DATALAKE = os.path.join(BASE_DIR, "datalake", "raw", "binance_um")

SYMBOLS = [
    "BTCUSDT", "ETHUSDT", "SOLUSDT", "BNBUSDT", "XRPUSDT", "DOGEUSDT",
    "ADAUSDT", "AVAXUSDT", "DOTUSDT", "LINKUSDT", "LTCUSDT", "NEARUSDT", "1000SHIBUSDT"
]

START_DATE = "2021-01-01"
END_DATE = "2026-08-31 23:55:00"


def max_identical_run(arr):
    valid = (~np.isnan(arr)) & (arr > 0)
    diff = np.diff(arr)
    zero_diff = (diff == 0) & valid[1:]
    max_run = 0
    cur_run = 0
    for v in zero_diff:
        if v:
            cur_run += 1
            if cur_run > max_run:
                max_run = cur_run
        else:
            cur_run = 0
    return max_run


def max_linear_run(arr):
    diff1 = np.diff(arr)
    diff2 = np.diff(diff1)
    lin = (np.abs(diff2) < 1e-9) & (np.abs(diff1[1:]) > 1e-5)
    max_run = 0
    cur_run = 0
    for v in lin:
        if v:
            cur_run += 1
            if cur_run > max_run:
                max_run = cur_run
        else:
            cur_run = 0
    return max_run


def audit_symbol(sym):
    # ── 1. Audit Klines ──
    k_pattern = os.path.join(DATALAKE, "klines", f"symbol={sym}", "interval=5m", "*.parquet")
    k_files = sorted(glob.glob(k_pattern))
    if not k_files:
        return {"sym": sym, "error": "No Klines files"}
    
    df_k = pd.concat([pd.read_parquet(f) for f in k_files], ignore_index=True)
    df_k = df_k.drop_duplicates("timestamp").sort_values("timestamp").reset_index(drop=True)
    start = "2022-01-01" if sym == "1000SHIBUSDT" else START_DATE
    df_k = df_k[(df_k["timestamp"] >= start) & (df_k["timestamp"] <= END_DATE)].reset_index(drop=True)
    
    n_k = len(df_k)
    ts_k = df_k["timestamp"]
    
    # Check Timestamp Gaps
    expected_delta = pd.Timedelta(minutes=5)
    actual_deltas = ts_k.diff()[1:]
    gaps = actual_deltas[actual_deltas > expected_delta]
    gap_count = len(gaps)
    total_gap_mins = int((gaps.sum() - len(gaps) * expected_delta).total_seconds() / 60) if gap_count > 0 else 0
    
    # OHLC physical invariants
    o = df_k["open"].values
    h = df_k["high"].values
    l = df_k["low"].values
    c = df_k["close"].values
    v = df_k["volume"].values
    tb = df_k["taker_buy_volume"].values
    
    h_viol = np.sum(h < np.maximum(o, c) - 1e-6)
    l_viol = np.sum(l > np.minimum(o, c) + 1e-6)
    hl_viol = np.sum(h < l - 1e-6)
    p_nonpos = np.sum((o <= 0) | (h <= 0) | (l <= 0) | (c <= 0))
    
    # Extreme return anomalies (|ret| > 25% in 5 min)
    ret_5m = np.abs(c[1:] / c[:-1] - 1.0)
    extreme_spikes = np.sum(ret_5m > 0.25)
    
    # Volume checks
    nan_v = np.sum(np.isnan(v))
    nan_tb = np.sum(np.isnan(tb))
    neg_v = np.sum(v < 0)
    tb_exceed = np.sum(tb > v + 1e-6)
    zero_v = np.sum(v == 0)
    
    v_frozen = max_identical_run(v)
    v_linear = max_linear_run(v)
    tb_ratio = tb / np.where(v == 0, np.nan, v)
    tb_frozen = max_identical_run(tb_ratio)
    tb_linear = max_linear_run(tb_ratio)
    
    # ── 2. Audit Metrics (Open Interest) ──
    m_pattern = os.path.join(DATALAKE, "metrics", f"symbol={sym}", "*.parquet")
    m_files = sorted(glob.glob(m_pattern))
    
    if m_files:
        df_m = pd.concat([pd.read_parquet(f) for f in m_files], ignore_index=True)
        df_m = df_m.drop_duplicates("timestamp").sort_values("timestamp").reset_index(drop=True)
        df_m = df_m[(df_m["timestamp"] >= start) & (df_m["timestamp"] <= END_DATE)].reset_index(drop=True)
        n_m = len(df_m)
        
        oi = df_m["sum_open_interest"].values
        nan_oi = int(np.sum(np.isnan(oi)))
        zero_oi = int(np.sum(oi == 0))
        neg_oi = int(np.sum(oi < 0))
        
        oi_frozen = max_identical_run(oi)
        oi_linear = max_linear_run(oi)
        
        # Merge alignment check with Klines
        # Does OI match with Klines timestamps?
        mrg = pd.merge(df_k[["timestamp"]], df_m[["timestamp"]], on="timestamp", how="inner")
        mrg_count = len(mrg)
        mrg_ratio = mrg_count / n_k * 100.0
    else:
        n_m = 0
        nan_oi = zero_oi = neg_oi = oi_frozen = oi_linear = 0
        mrg_count = 0
        mrg_ratio = 0.0

    return {
        "sym": sym,
        "k_bars": n_k,
        "gaps": gap_count,
        "gap_mins": total_gap_mins,
        "ohlc_viol": int(h_viol + l_viol + hl_viol + p_nonpos),
        "extreme_spikes": int(extreme_spikes),
        "zero_vol": int(zero_v),
        "v_tb_err": int(nan_v + nan_tb + neg_v + tb_exceed),
        "tb_frozen": tb_frozen,
        "tb_linear": tb_linear,
        "m_bars": n_m,
        "nan_oi": nan_oi,
        "zero_oi": zero_oi,
        "oi_frozen": oi_frozen,
        "oi_linear": oi_linear,
        "sync%": round(mrg_ratio, 2)
    }


def main():
    print("=" * 115)
    print("                [데이터 레이크 전수 포렌식 품질 및 무결성 감사 보고서]")
    print(f"                기간: {START_DATE} ~ {END_DATE} (5.6년)")
    print("=" * 115)
    t0 = time.time()
    
    rows = []
    for sym in SYMBOLS:
        res = audit_symbol(sym)
        rows.append(res)
        print(f"  Audit complete: {sym:<14} (Klines {res['k_bars']:,} bars, Sync {res['sync%']}%)")
        
    df = pd.DataFrame(rows)
    print("\n" + "=" * 115)
    print("                                      [전수 감사 결과 요약표]")
    print("=" * 115)
    
    cols = [
        "sym", "k_bars", "gaps", "gap_mins", "ohlc_viol", "v_tb_err",
        "tb_frozen", "tb_linear", "m_bars", "nan_oi", "oi_frozen", "oi_linear", "sync%"
    ]
    print(df[cols].to_string(index=False))
    
    print("\n" + "-" * 115)
    print("  [컬럼별 무결성 판정 기준]")
    print("-" * 115)
    print("  • ohlc_viol : High < max(O,C) 또는 Low > min(O,C) 또는 Price <= 0 (0이어야 정상)")
    print("  • v_tb_err  : Volume/TakerBuy 결손, 음수, 또는 TakerBuy > Volume (0이어야 정상)")
    print("  • tb_frozen : 테이커 비율 연속 동일값 런 (0~1이어야 정상, 수치 고착 없음)")
    print("  • tb_linear : 테이커 비율 2차 미분=0 선형 보간 런 (0~1이어야 정상, 가짜 보간 없음)")
    print("  • nan_oi    : 미체결약정(OI) 결손치 개수")
    print("  • oi_frozen : 미체결약정(OI) 연속 동일값 런 (동결 피드 검출)")
    print("  • sync%     : Klines 캔들과 Metrics 지표 간의 타임스탬프 동기화율(%)")
    print(f"\n전체 13종 전수 포렌식 감사 완료 소요 시간: {time.time()-t0:.2f}s")
    print("=" * 115)


if __name__ == "__main__":
    main()

