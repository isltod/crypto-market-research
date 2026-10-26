"""datalake/ 공용 로더 — klines (현물·무기한 접합, 빠진 봉 채움) · bookDepth (호가 깊이).

AGENTS.md §6·§9. 연구 저장소마다 빠진 봉 규칙이 갈라지는 것을 막기 위해 한 곳에 둔다.

    import sys; sys.path.insert(0, "platform/data")   # 'platform' 은 표준 모듈 이름과 겹쳐 패키지로 import 하지 않는다
    from loader import load_klines
    df = load_klines("BTCUSDT", "1m", "2017-08-17", "2021-09-01")     # Test 구간: 현물 + 무기한
    bd = load_book_depth("BTCUSDT", "2026-01-01", "2026-02-01", grid="1m")   # 1분봉 격자, 5분 넘은 값은 NaN

반환 열: timestamp, open, high, low, close, volume, quote_volume, trades,
         taker_buy_volume, taker_buy_quote_volume, market('spot'|'um'), is_filled(bool)

빠진 봉 규칙 (fork10 `scratch/pretrain_verify.py::load_segment` 와 같음):
  * 첫 실제 봉 ~ 마지막 실제 봉 사이의 빈 시각만 채운다. 양 끝은 늘리지 않는다.
  * close = 직전 종가, open = high = low = close, 거래량·거래 수 = 0, is_filled = True.
  * 무기한 아카이브는 장애 구간을 거래 0 봉으로 이미 담고 있고(is_filled=False), 현물은 봉 자체가 빠져 있다.
    둘을 같은 모양으로 맞추는 것이 목적이다. 평가에서 뺄지는 실험이 is_filled 로 정한다.

시각 정렬 (채움보다 먼저):
  * timestamp 를 해상도 격자로 내림한다. 현물 BTCUSDT 는 open_time 이 분 경계에서 어긋난 구간이 있다 —
    1m 2017-12-04 06:00 ~ 12-18 10:00 (+20.799초, 20,401봉) · 2018-02-09 09:59 ~ 02-10 05:59 (+14.789초, 1,201봉),
    5m 2018-02-09 ~ 10 (241봉). 정렬하지 않으면 격자에 맞춘 재색인이 이 봉들을 버리고 채움 봉으로 바꾼다.
  * 내림이 맞는 방향이다 — 2017-12 의 1m 을 5m 로 묶어 정상인 현물 5m 와 대조하면 올림보다 잘 맞는다 (고가 일치 71% vs 59%).
  * 내림 뒤 시각이 겹치면 원래 격자 위에 있던 봉을 남긴다 (2017-12-04 06:00 한 곳).
"""
import glob
import os
import re

import pandas as pd

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
LAKE = os.path.join(ROOT, "datalake", "raw")

COLUMNS = ["timestamp", "open", "high", "low", "close", "volume", "quote_volume", "trades",
           "taker_buy_volume", "taker_buy_quote_volume"]
VOLUME_COLS = ["volume", "quote_volume", "trades", "taker_buy_volume", "taker_buy_quote_volume"]
FREQ = {"1m": "min", "5m": "5min", "15m": "15min", "30m": "30min", "1h": "h", "1d": "D"}

# 무기한 klines 아카이브 하한 (data-policy §4 실측: 2019-12 이전 404). market="auto" 의 접합점.
UM_START = pd.Timestamp("2020-01-01")


def _partition_range(path):
    """파티션 파일명이 덮는 [시작, 끝) — 1m 월별 YYYY-MM, 그 외 연별 YYYY, 1d 는 단일(전 구간)."""
    name = os.path.basename(path)[:-len(".parquet")]
    if re.fullmatch(r"\d{4}-\d{2}", name):
        a = pd.Timestamp(name + "-01")
        return a, a + pd.offsets.MonthBegin(1)
    if re.fullmatch(r"\d{4}", name):
        a = pd.Timestamp(name + "-01-01")
        return a, a + pd.offsets.YearBegin(1)
    return pd.Timestamp.min, pd.Timestamp.max


def _read(market, symbol, interval, start, end):
    d = os.path.join(LAKE, f"binance_{market}", "klines", f"symbol={symbol}", f"interval={interval}")
    files = [f for f in sorted(glob.glob(os.path.join(d, "*.parquet")))
             if (lambda r: r[0] < end and r[1] > start)(_partition_range(f))]
    if not files:
        return pd.DataFrame(columns=COLUMNS)
    df = pd.concat((pd.read_parquet(f) for f in files), ignore_index=True)
    ts = pd.to_datetime(df["timestamp"])
    df["timestamp"] = ts.dt.floor(FREQ[interval])                 # 어긋난 open_time 정렬 (모듈 독스트링)
    df["_off_grid"] = df["timestamp"] != ts
    df = df[(df.timestamp >= start) & (df.timestamp < end)]
    df = df.sort_values(["timestamp", "_off_grid"], kind="stable").drop_duplicates("timestamp")
    return df.drop(columns="_off_grid").reset_index(drop=True)


def load_klines(symbol, interval, start, end, market="auto", fill=True):
    """[start, end) 의 klines.

    market: "um" | "spot" | "auto". auto 는 UM_START 이전을 현물, 이후를 무기한으로 잇는다.
    fill:   True 면 빠진 봉을 채우고 is_filled 로 표시한다.
    """
    start, end = pd.Timestamp(start), pd.Timestamp(end)
    if market == "auto":
        parts = []
        if start < UM_START:
            parts.append(_read("spot", symbol, interval, start, min(end, UM_START)).assign(market="spot"))
        if end > UM_START:
            parts.append(_read("um", symbol, interval, max(start, UM_START), end).assign(market="um"))
        parts = [p for p in parts if len(p)]
        df = pd.concat(parts, ignore_index=True) if parts else pd.DataFrame(columns=COLUMNS + ["market"])
    elif market in ("um", "spot"):
        df = _read(market, symbol, interval, start, end).assign(market=market)
    else:
        raise ValueError(f"market 은 um / spot / auto: {market!r}")
    if df.empty:
        raise FileNotFoundError(f"datalake 에 {symbol} {interval} {start:%Y-%m-%d}~{end:%Y-%m-%d} ({market}) 가 없다 "
                                "— manifests/coverage_summary.md 를 먼저 확인")

    df["is_filled"] = False
    if not fill:
        return df
    full = pd.date_range(df.timestamp.iloc[0], df.timestamp.iloc[-1], freq=FREQ[interval])
    if len(full) == len(df):
        return df
    df = df.set_index("timestamp").reindex(full)
    miss = df.close.isna()
    df["close"] = df.close.ffill()
    for k in ("open", "high", "low"):
        df.loc[miss, k] = df.close[miss]
    df[VOLUME_COLS] = df[VOLUME_COLS].fillna(0.0)
    df["trades"] = df["trades"].astype("int64")
    if market == "auto":
        df.loc[miss, "market"] = ["spot" if t < UM_START else "um" for t in df.index[miss]]
    else:
        df.loc[miss, "market"] = market
    df["is_filled"] = miss.values
    return df.rename_axis("timestamp").reset_index()


def load_book_depth(symbol, start, end, grid=None, max_age="5min"):
    """[start, end) 의 호가 깊이 스냅샷 (bookDepth, 약 30초 간격). 아카이브 하한 2023-01-01 (data-policy §4).

    한 행 = 스냅샷 하나. 열: timestamp, {bid|ask}_{qty|usd}_{20|100|200|300|400|500}bp
      qty = 현재가 기준 N bp 안에 쌓인 누적 호가 수량(BTC), usd = 같은 범위의 금액(USDT). bid = 아래, ask = 위.
      20bp(±0.2%) 열은 원본에 나중에 추가되어 그 전 날짜는 NaN.
    스냅샷 시각은 초 단위로 불규칙하다 (grid=None 이면 원본 시각 그대로).

    grid:    "1m" · "5m" 등 (FREQ 키) 이면 klines 와 같은 격자로 한 봉 = 한 행. 각 행은 그 봉이 닫히기 전
             (timestamp + 봉 길이 미만) 마지막 스냅샷이다 — 봉 마감에 알 수 있는 값이라 load_klines 결과에 timestamp 로 그대로 붙인다.
    max_age: grid 일 때 봉 마감 기준 이보다 오래된 스냅샷은 이어 쓰지 않고 깊이 열을 NaN 으로 둔다.
             기본 5분 — 2025-05 ~ 2026-05 에 잦은 짧은 건너뜀은 99% 가 4분 이내다 (data-policy §6).
             추가 열: snapshot_ts (쓴 스냅샷의 원본 시각, 없으면 NaT),
                      depth_filled (봉 안에 스냅샷이 없어 앞 봉의 것을 이어 씀 — klines 의 is_filled 와 겹치지 않게 이름을 달리한다).
             양 끝은 klines 처럼 늘리지 않는다 — 첫 스냅샷이 든 봉 ~ 마지막 스냅샷이 든 봉.
    """
    start, end = pd.Timestamp(start), pd.Timestamp(end)
    age = pd.Timedelta(max_age)
    lo = start - age if grid else start                             # 첫 봉이 이어 쓸 직전 스냅샷까지
    d = os.path.join(LAKE, "binance_um", "bookDepth", f"symbol={symbol}")
    files = [f for f in sorted(glob.glob(os.path.join(d, "*.parquet")))
             if (lambda r: r[0] < end and r[1] > lo)(_partition_range(f))]
    if files:
        df = pd.concat((pd.read_parquet(f) for f in files), ignore_index=True)
        df["timestamp"] = pd.to_datetime(df["timestamp"])
        df = df[(df.timestamp >= lo) & (df.timestamp < end)]
    if not files or df.empty:
        raise FileNotFoundError(f"datalake 에 {symbol} bookDepth {start:%Y-%m-%d}~{end:%Y-%m-%d} 가 없다 "
                                "— manifests/coverage_summary.md 를 먼저 확인")
    df = df.sort_values("timestamp").drop_duplicates("timestamp").reset_index(drop=True)
    if not grid:
        return df

    freq = FREQ[grid]
    step = pd.Timedelta(pd.tseries.frequencies.to_offset(freq))
    first = max(start.ceil(freq), df.timestamp.iloc[0].floor(freq))
    last = min(end, df.timestamp.iloc[-1].floor(freq) + step)
    g = pd.DataFrame({"timestamp": pd.date_range(first, last, freq=freq, inclusive="left")})
    g["_close"] = g.timestamp + step
    out = pd.merge_asof(g, df.rename(columns={"timestamp": "snapshot_ts"}), left_on="_close", right_on="snapshot_ts",
                        direction="backward", allow_exact_matches=False, tolerance=age)
    out["depth_filled"] = out.snapshot_ts < out.timestamp
    return out.drop(columns="_close")
