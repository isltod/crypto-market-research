"""현물 · 무기한 1m 감사 — 두 시장이 다 있는 구간에서 같은 분끼리 비교한다.

역순 3분할의 Test 는 2019-12 이전이 현물이다 (AGENTS.md §9). 현물 구간 결과를 무기한과 같은 뜻으로
읽어도 되는지 판단할 근거를 만든다. 결과는 reference/data-policy.md §6 에 옮긴다.

    .venv/Scripts/python platform/data/audit_spot_um.py --start 2020-01-01 --end 2021-01-01
"""
import argparse
import sys

import numpy as np
import pandas as pd

sys.stdout.reconfigure(encoding="utf-8")
sys.path.insert(0, __import__("os").path.dirname(__file__))
from loader import FREQ, load_klines  # noqa: E402


def q(s, ps=(1, 5, 50, 95, 99)):
    return " · ".join(f"p{p} {np.nanpercentile(s, p):+.2f}" for p in ps)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--symbol", default="BTCUSDT")
    ap.add_argument("--interval", default="1m")
    ap.add_argument("--start", default="2020-01-01")
    ap.add_argument("--end", default="2021-01-01")
    a = ap.parse_args()

    raw = {m: load_klines(a.symbol, a.interval, a.start, a.end, market=m, fill=False) for m in ("spot", "um")}
    full = pd.date_range(a.start, a.end, freq=FREQ[a.interval], inclusive="left")
    print(f"# {a.symbol} {a.interval} 현물 vs 무기한 — {a.start} ~ {a.end} (끝 제외)\n")

    print("## 빠진 봉\n")
    print("| 시장 | 기대 봉 | 보유 | 빠진 봉 | 거래 0 봉 |\n|---|---|---|---|---|")
    for m, d in raw.items():
        print(f"| {m} | {len(full):,} | {len(d):,} | {len(full) - len(d):,} | {(d.trades == 0).sum():,} |")

    s, u = (raw[m].set_index("timestamp") for m in ("spot", "um"))
    j = s.join(u, how="inner", lsuffix="_s", rsuffix="_u")
    j = j[(j.trades_s > 0) & (j.trades_u > 0)]
    print(f"\n양쪽 모두 거래가 있는 분: {len(j):,} ({len(j) / len(full):.1%})\n")

    print("## 가격\n")
    bp = (j.close_u / j.close_s - 1) * 1e4
    print(f"* 종가 차 (무기한 − 현물, bp): 평균 {bp.mean():+.2f} · {q(bp)}")
    print(f"* |종가 차| 중앙값 {bp.abs().median():.2f}bp, 10bp 초과 {(bp.abs() > 10).mean():.2%}")
    rs, ru = np.log(j.close_s).diff(), np.log(j.close_u).diff()
    ok = j.index.to_series().diff() == pd.Timedelta(FREQ[a.interval] if FREQ[a.interval][0].isdigit() else "1" + FREQ[a.interval])
    rs, ru = rs[ok], ru[ok]
    print(f"* 1봉 로그수익률 상관 {rs.corr(ru):.4f}, 표준편차 비 (무기한/현물) {ru.std() / rs.std():.3f}")
    rng_s, rng_u = (j.high_s - j.low_s) / j.close_s * 1e4, (j.high_u - j.low_u) / j.close_u * 1e4
    print(f"* 봉 고저폭 중앙값 (bp): 현물 {rng_s.median():.2f} · 무기한 {rng_u.median():.2f}")
    flat_s, flat_u = (j.close_s == j.open_s).mean(), (j.close_u == j.open_u).mean()
    print(f"* 시가 = 종가 봉 비율: 현물 {flat_s:.2%} · 무기한 {flat_u:.2%}")
    sign = (np.sign(j.close_s - j.open_s) == np.sign(j.close_u - j.open_u)).mean()
    print(f"* 봉 방향(종가−시가 부호) 일치율 {sign:.2%}")

    print("\n## 거래량 · 공격적 매수\n")
    print("| 지표 | 현물 | 무기한 | 무기한/현물 |\n|---|---|---|---|")
    for k, lab in (("quote_volume", "분당 거래대금 중앙값 (USDT)"), ("trades", "분당 거래 수 중앙값")):
        vs, vu = j[f"{k}_s"].median(), j[f"{k}_u"].median()
        print(f"| {lab} | {vs:,.0f} | {vu:,.0f} | {vu / vs:.2f} |")
    tb_s, tb_u = j.taker_buy_volume_s / j.volume_s, j.taker_buy_volume_u / j.volume_u
    print(f"| 공격적 매수 비율 평균 | {tb_s.mean():.4f} | {tb_u.mean():.4f} | {tb_u.mean() / tb_s.mean():.3f} |")
    print(f"| 공격적 매수 비율 표준편차 | {tb_s.std():.4f} | {tb_u.std():.4f} | {tb_u.std() / tb_s.std():.3f} |")
    print(f"\n* 공격적 매수 비율 상관 (같은 분) {tb_s.corr(tb_u):.4f}")
    print(f"* 거래대금 로그 상관 {np.log(j.quote_volume_s).corr(np.log(j.quote_volume_u)):.4f}")

    print("\n## 월별 종가 차 중앙값 (bp)\n")
    mo = bp.groupby(bp.index.to_period("M")).median()
    print(" · ".join(f"{p.strftime('%m')} {v:+.1f}" for p, v in mo.items()))


if __name__ == "__main__":
    main()
