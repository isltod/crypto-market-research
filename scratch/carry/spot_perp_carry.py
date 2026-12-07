"""BTC 현물 롱 + 무기한 숏 (같은 수량) 캐리 모의 계산 — 펀딩 · 베이시스 · 비용 · 증거금.

자본 E 를 현물(명목 N) 과 무기한 증거금(N / L) 으로 나눈다 → N = k·E, k = L / (L + 1).
매시 손익 = q·ΔS − q·ΔF (+ 펀딩 시각이면 r · q · F). 현물 가격이 마지막 맞춤 때보다 ±b (= 0.5 / L) 움직이면
두 다리를 다시 k·E 로 맞춘다 (비용 = 바꾼 명목 × (현물 0.10% + 무기한 0.05%)). 시작 · 끝에 양쪽 진입 · 청산 비용.
증거금 위험: 맞춘 뒤 무기한 1시간 고가가 F_ref · (1 + 1/L − 0.5%) 를 넘으면 '청산 위험' 으로 센다 (그사이 증거금 보충 없음 가정).
데이터: datalake BTCUSDT 1m 현물 · 무기한, 펀딩. 2020-09-01 (펀딩 보유 시작) ~ 2026-12-04.
"""
import glob
import itertools
import os
import sys

sys.stdout.reconfigure(encoding='utf-8')
import numpy as np
import pandas as pd

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), '..', '..'))
sys.path.insert(0, os.path.join(ROOT, 'platform', 'data'))
from loader import load_klines  # noqa: E402

START, END = pd.Timestamp('2020-09-01'), pd.Timestamp('2026-12-05')
FEE_S, FEE_F = 0.0010, 0.0005

s1 = load_klines('BTCUSDT', '1m', START, END, market='spot')
f1 = load_klines('BTCUSDT', '1m', START, END, market='um')
m1 = s1[['timestamp', 'close', 'is_filled']].merge(f1[['timestamp', 'close', 'high', 'is_filled']], on='timestamp', suffixes=('_s', '_f'))
print(f"1분봉 현물 {len(s1):,} · 무기한 {len(f1):,} · 맞춘 {len(m1):,} · 채운 봉 현물 {int(s1.is_filled.sum())} 무기한 {int(f1.is_filled.sum())}")

# ---------------------------------------------------------------- 베이시스 (무기한 ÷ 현물 − 1)
bp = (m1.close_f / m1.close_s - 1) * 1e4
ok = ~(m1.is_filled_s | m1.is_filled_f)
b = pd.Series(bp[ok].values, index=m1.timestamp[ok])
print(f"베이시스 bp: 중앙 {b.median():+.1f} · 1% {b.quantile(.01):+.1f} · 99% {b.quantile(.99):+.1f} · 최소 {b.min():+.0f} ({b.idxmin()}) · 최대 {b.max():+.0f} ({b.idxmax()})")
for y, g in b.groupby(b.index.year):
    print(f"  {y}: 중앙 {g.median():+.1f} · 1 ~ 99% {g.quantile(.01):+.1f} ~ {g.quantile(.99):+.1f}")

# ---------------------------------------------------------------- 1시간 봉 (끝 시각 기준)
m1['end'] = m1.timestamp.dt.floor('h') + pd.Timedelta(hours=1)
h = m1.groupby('end').agg(S=('close_s', 'last'), F=('close_f', 'last'), Fh=('high', 'max'))
fd = pd.concat([pd.read_parquet(p) for p in sorted(glob.glob(os.path.join(ROOT, 'datalake', 'raw', 'binance_um', 'funding', 'symbol=BTCUSDT', '*.parquet')))])
fd = fd[(fd.timestamp >= START) & (fd.timestamp < END)]
fr = fd.groupby(fd.timestamp.dt.floor('h')).funding_rate.sum()
h['r'] = fr.reindex(h.index).fillna(0.0)
print(f"1시간 봉 {len(h):,} · 펀딩 {int((h.r != 0).sum()):,}회 반영 (원장 {len(fd):,}회)")


def simulate(L):
    k, band = L / (L + 1), 0.5 / L
    S, F, Fh, R = h.S.values, h.F.values, h.Fh.values, h.r.values
    E = 1.0
    q = k * E / S[0]
    cost = q * S[0] * (FEE_S + FEE_F)
    E -= cost
    Sref, Fref = S[0], F[0]
    eq = np.empty(len(S)); eq[0] = E
    fund = basis = 0.0; nreb = 0; risk = []
    for i in range(1, len(S)):
        d_basis = q * ((S[i] - S[i - 1]) - (F[i] - F[i - 1]))
        d_fund = R[i] * q * F[i]
        E += d_basis + d_fund
        basis += d_basis; fund += d_fund
        if Fh[i] >= Fref * (1 + 1 / L - 0.005):
            risk.append(h.index[i])
        if abs(S[i] / Sref - 1) >= band:
            q2 = k * E / S[i]
            c = abs(q2 - q) * S[i] * (FEE_S + FEE_F)
            E -= c; cost += c; q = q2; Sref, Fref = S[i], F[i]; nreb += 1
        eq[i] = E
    c = q * S[-1] * (FEE_S + FEE_F)
    eq[-1] -= c; cost += c
    return pd.Series(eq, index=h.index), dict(fund=fund, basis=basis, cost=cost, nreb=nreb, risk=risk)


def stats(e, name):
    e = e.dropna()
    yrs = (e.index[-1] - e.index[0]).total_seconds() / (365.25 * 86400)
    tot = e.iloc[-1] / e.iloc[0] - 1
    cagr = (1 + tot) ** (1 / yrs) - 1
    mdd = (e / e.cummax() - 1).min()
    mon = e.resample('ME').last().pct_change().dropna() if len(e) > 0 else pd.Series(dtype=float)
    mon = pd.concat([pd.Series([e.resample('ME').last().iloc[0] / e.iloc[0] - 1], index=[e.resample('ME').last().index[0]]), mon])
    streak = max((len(list(g)) for kk, g in itertools.groupby(mon < 0) if kk), default=0)
    cal = cagr / -mdd if mdd < 0 else float('inf')
    print(f"  {name:30s} CAGR {cagr * 100:+6.2f}% · MTM MDD {mdd * 100:6.2f}% · 칼마 {cal:7.1f} · 월 마이너스 {(mon < 0).mean():4.0%} "
          f"({len(mon)}개월, 최장 {streak}) · 최악 월 {mon.min() * 100:+5.2f}%")


SEG = [('Test 무기한 2020-09 ~ 2021-08', '2020-09-01', '2021-09-01'),
       ('(경계 2021-09 ~ 12)', '2021-09-01', '2022-01-01'),
       ('Validation 2022-01 ~ 2024-02', '2022-01-01', '2024-03-01'),
       ('Train 2024-03 ~ 2026-10-04', '2024-03-01', '2026-10-05'),
       ('미래 확인 2026-10-05 ~ 12-04', '2026-10-05', '2026-12-05')]
HALF = [('2024-03-01', '2024-07-01'), ('2024-07-01', '2025-01-01'), ('2025-01-01', '2025-07-01'),
        ('2025-07-01', '2026-01-01'), ('2026-01-01', '2026-07-01'), ('2026-07-01', '2026-10-05')]

for L in (1, 2, 3):
    e, info = simulate(L)
    print(f"\n■ 무기한 {L}배 (자본 대비 명목 {L / (L + 1):.2f}) · 다시 맞춤 ±{50 / L:.0f}% · {info['nreb']}회 · 펀딩 {info['fund'] * 100:+.1f}%p · "
          f"베이시스 {info['basis'] * 100:+.2f}%p · 비용 {info['cost'] * 100:.2f}%p (자본 1 대비 누적, 단리) · 청산 위험 {len(info['risk'])}시간"
          + (f" (처음 {info['risk'][0]})" if info['risk'] else ''))
    for nm, a, z in SEG:
        stats(e[a:z], nm)
    print('  Train 반기:')
    for a, z in HALF:
        stats(e[a:z], f'{a[:7]} ~ {pd.Timestamp(z) - pd.Timedelta(days=1):%Y-%m}')
    if L == 2:
        d = e.resample('D').last().pct_change()
        px = h.S.resample('D').last().pct_change()
        worst = px.abs().sort_values(ascending=False).head(10).index
        print('  BTC 가장 크게 움직인 10일의 캐리 손익:')
        print('   ' + ' · '.join(f"{t:%Y-%m-%d} BTC {px[t] * 100:+.1f}% → {d[t] * 100:+.3f}%" for t in sorted(worst)))
        print(f"  일 손익: 최악 {d.min() * 100:+.3f}% ({d.idxmin():%Y-%m-%d}) · 최고 {d.max() * 100:+.3f}% ({d.idxmax():%Y-%m-%d}) · 마이너스 날 {(d < 0).mean():.0%}")
