# -*- coding: utf-8 -*-
"""
완전 예지 DP 핵심 — 3상태(무포지션/롱/숏) 최적 경로와 거래 추출.

출처: extreme_trading_experiments/experiments/perfect_foresight/perfect_foresight_dp.py 의 dp_unlimited
      (원본 저장소는 읽기 전용이므로 복사). 거래 추출·MAE 는 numba 로 다시 썼다.

규약: research/ceiling/CHARTER.md §4
  체결 = 판정 TF 봉 종가. 진입·청산 각 (c+λ)/2, 반전은 청산+진입.
  펀딩 = 정산 봉에 포지션 보유 시 롱 −rate / 숏 +rate.
  집계 = 거래당 단순수익률 단리 합산(%).
  MAE  = 진입 봉 마감 이후 ~ 청산 봉 마감까지 원천 해상도 고저 기준.
"""
import numpy as np
from numba import njit


@njit(cache=True)
def dp_unlimited(lr, fund, side_cost):
    """lr[t]=log(c_t/c_{t-1}), fund[t]=봉 t 에서 정산되는 펀딩율(롱 기준 비용), side_cost=(c+λ)/2 (소수).
    반환: (최적값(로그), path) — path[t]∈{0,1,2} = 봉 t 동안 보유 포지션."""
    n = lr.shape[0]
    V = np.full(3, -1e18)
    V[0] = 0.0
    pos = np.array([0.0, 1.0, -1.0])
    back = np.zeros((n, 3), dtype=np.int8)
    for t in range(1, n):
        newV = np.empty(3)
        for s in range(3):
            best = -1e18
            arg = 0
            for sp in range(3):
                val = V[sp] - abs(pos[s] - pos[sp]) * side_cost
                if val > best:
                    best = val
                    arg = sp
            newV[s] = best + pos[s] * lr[t] - pos[s] * fund[t]
            back[t, s] = arg
        V = newV
    end_best = -1e18
    end_s = 0
    for s in range(3):
        val = V[s] - abs(pos[s]) * side_cost
        if val > end_best:
            end_best = val
            end_s = s
    path = np.zeros(n, dtype=np.int8)
    s = end_s
    for t in range(n - 1, 0, -1):
        path[t] = s
        s = back[t, s]
    return end_best, path


@njit(cache=True)
def segments(path):
    """path 를 (진입봉 i, 청산봉 j, side) 구간으로. 진입 종가 = close[i], 청산 종가 = close[j], 보유 봉 i+1..j."""
    n = path.shape[0]
    out_i = np.empty(n, dtype=np.int64)
    out_j = np.empty(n, dtype=np.int64)
    out_s = np.empty(n, dtype=np.int8)
    k = 0
    t = 1
    while t < n:
        if path[t] == 0:
            t += 1
            continue
        s = path[t]
        j = t
        while j + 1 < n and path[j + 1] == s:
            j += 1
        out_i[k] = t - 1
        out_j[k] = j
        out_s[k] = s
        k += 1
        t = j + 1
    return out_i[:k], out_j[:k], out_s[:k]


@njit(cache=True)
def trade_stats(seg_i, seg_j, seg_s, close, cum_fund, src_idx, src_high, src_low):
    """거래별 raw%, 펀딩%, MAE% (원천 고저). src_idx[t] = TF 봉 t 의 원천 인덱스(봉 마감 위치).
    src_high/src_low 길이 0 이면 MAE 를 NaN 으로 둔다 (대조군)."""
    m = seg_i.shape[0]
    raw = np.empty(m)
    fnd = np.empty(m)
    mae = np.empty(m)
    has_hl = src_high.shape[0] > 0
    for k in range(m):
        i = seg_i[k]
        j = seg_j[k]
        sgn = 1.0 if seg_s[k] == 1 else -1.0
        ep = close[i]
        raw[k] = sgn * (close[j] / ep - 1.0) * 100.0
        fnd[k] = sgn * (cum_fund[j] - cum_fund[i]) * 100.0
        if has_hl:
            a = src_idx[i] + 1
            b = src_idx[j] + 1
            worst = 0.0
            if sgn > 0:
                lo = src_low[a]
                for q in range(a, b):
                    if src_low[q] < lo:
                        lo = src_low[q]
                worst = (1.0 - lo / ep) * 100.0
            else:
                hi = src_high[a]
                for q in range(a, b):
                    if src_high[q] > hi:
                        hi = src_high[q]
                worst = (hi / ep - 1.0) * 100.0
            mae[k] = worst if worst > 0.0 else 0.0
        else:
            mae[k] = np.nan
    return raw, fnd, mae


def run_cell(close, fund, cost_pct, lam_pct, src_idx=None, src_high=None, src_low=None):
    """한 셀 실행. 반환: dict(seg_i, seg_j, seg_s, raw, fnd, net, mae)."""
    n = len(close)
    lr = np.zeros(n)
    lr[1:] = np.log(close[1:] / close[:-1])
    cum_fund = np.cumsum(fund)
    rt = (cost_pct + lam_pct) / 100.0
    _, path = dp_unlimited(lr, fund, rt / 2.0)
    si, sj, ss = segments(path)
    if src_idx is None:
        src_idx = np.arange(n, dtype=np.int64)
    empty = np.empty(0)
    raw, fnd, mae = trade_stats(
        si, sj, ss, close, cum_fund, src_idx,
        empty if src_high is None else src_high,
        empty if src_low is None else src_low,
    )
    net = raw - fnd - cost_pct          # λ 는 빈도 손잡이. 순익에서 빼지 않는다
    return {"seg_i": si, "seg_j": sj, "seg_s": ss, "raw": raw, "fnd": fnd, "net": net, "mae": mae}
