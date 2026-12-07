"""현물 롱 + 무기한 숏 (같은 코인) 캐리 — 1차: 펀딩 수입만.

무기한 숏이 받는 펀딩(펀딩률 > 0 이면 수취)만 더한다. 베이시스 손익 · 비용 · 자본 효율은 아직 없다 → 수입의 상한.
명목 1 (현물 1 + 무기한 숏 1) 대비 %. 데이터: datalake funding (as_of 2026-11-30).
"""
import glob
import os
import sys

sys.stdout.reconfigure(encoding='utf-8')
import numpy as np
import pandas as pd

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), '..', '..'))
SYMS = ['BTCUSDT', 'ETHUSDT', 'SOLUSDT', 'XRPUSDT', 'BNBUSDT', 'DOGEUSDT', 'ADAUSDT', 'AVAXUSDT', 'LINKUSDT',
        'LTCUSDT', 'DOTUSDT', 'NEARUSDT', '1000SHIBUSDT']
END = pd.Timestamp('2026-12-01')


def load(sym):
    fs = sorted(glob.glob(os.path.join(ROOT, 'datalake', 'raw', 'binance_um', 'funding', f'symbol={sym}', '*.parquet')))
    d = pd.concat([pd.read_parquet(f) for f in fs], ignore_index=True)
    d = d[d.timestamp < END].drop_duplicates('timestamp').sort_values('timestamp')
    return d


daily = {}
for s in SYMS:
    d = load(s)
    day = d.set_index('timestamp').funding_rate.resample('D').sum() * 100     # %/일
    daily[s] = day
    print(f"{s:13s} {d.timestamp.min():%Y-%m-%d} ~ {d.timestamp.max():%Y-%m-%d %H:%M} · {len(d):,}회 · 음수 비율 {(d.funding_rate < 0).mean():.0%}")
D = pd.DataFrame(daily)

# ---------------------------------------------------------------- 연도별 (연 %, 단순 합)
yr = D.groupby(D.index.year).sum()
cnt = D.groupby(D.index.year).count()
ann = yr / cnt * 365
print('\n연 환산 펀딩 수입 (명목 대비 %, 그해 보유일 기준):')
print(ann.round(1).T.to_string())

# ---------------------------------------------------------------- 균등 바구니 (그날 있는 종목 평균)
P = D.mean(axis=1)
B = D['BTCUSDT']


def stats(x, name):
    m = x.resample('MS').sum()
    r30 = x.rolling(30).sum()
    yrs = len(x) / 365
    print(f"  {name:28s} 연 {x.sum() / yrs:+6.1f}% · 월 마이너스 {(m < 0).mean():4.0%} ({len(m)}개월) · 최악 월 {m.min():+5.2f}% · "
          f"최악 30일 {r30.min():+5.2f}% · 최장 마이너스 월 연속 {max((len(list(g)) for k, g in __import__('itertools').groupby(m < 0) if k), default=0)}")


SEG = [('Test 무기한 2020-01 ~ 2021-08', '2020-01-01', '2021-08-31'),
       ('(경계 2021-09 ~ 12)', '2021-09-01', '2021-12-31'),
       ('Validation 2022-01 ~ 2024-02', '2022-01-01', '2024-02-29'),
       ('Train 2024-03 ~ 2026-10-04', '2024-03-01', '2026-10-04'),
       ('미래 확인 2026-10-05 ~ 11-30', '2026-10-05', '2026-11-30')]
for nm, x in (('BTC', B), ('메이저 13종 균등', P)):
    print(f'\n■ {nm}')
    for seg, a, b in SEG:
        stats(x[a:b].dropna(), seg)
    print('  Train 반기:')
    for a, b in (('2024-03-01', '2024-06-30'), ('2024-07-01', '2024-12-31'), ('2025-01-01', '2025-06-30'),
                 ('2025-07-01', '2025-12-31'), ('2026-01-01', '2026-06-30'), ('2026-07-01', '2026-10-04')):
        stats(x[a:b].dropna(), f'{a[:7]} ~ {b[:7]}')

# ---------------------------------------------------------------- 최근 월별 (바구니)
m = P.resample('MS').sum()
print('\n바구니 월별 (최근 14개월, %):', ' · '.join(f"{i:%Y-%m} {v:+.2f}" for i, v in m.tail(14).items()))
