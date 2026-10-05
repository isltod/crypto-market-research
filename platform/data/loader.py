"""datalake/ klines 공용 로더 — 현물·무기한 접합, 빠진 봉 채움.

AGENTS.md §6·§9. 연구 저장소마다 빠진 봉 규칙이 갈라지는 것을 막기 위해 한 곳에 둔다.

    import sys; sys.path.insert(0, "platform/data")   # 'platform' 은 표준 모듈 이름과 겹쳐 패키지로 import 하지 않는다
    from loader import load_klines
    df = load_klines("BTCUSDT", "1m", "2017-08-17", "2021-09-01")     # Test 구간: 현물 + 무기한

반환 열: timestamp, open, high, low, close, volume, quote_volume, trades,
         taker_buy_volume, taker_buy_quote_volume, market('spot'|'um'), is_filled(bool)

빠진 봉 규칙 (fork10 `scratch/pretrain_verify.py::load_segment` 와 같음):
  * 첫 실제 봉 ~ 마지막 실제 봉 사이의 빈 시각만 채운다. 양 끝은 늘리지 않는다.
  * close = 직전 종가, open = high = low = close, 거래량·거래 수 = 0, is_filled = True.
  * 무기한 아카이브는 장애 구간을 거래 0 봉으로 이미 담고 있고(is_filled=False), 현물은 봉 자체가 빠져 있다.
    둘을 같은 모양으로 맞추는 것이 목적이다. 평가에서 뺄지는 실험이 is_filled 로 정한다.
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
    df["timestamp"] = pd.to_datetime(df["timestamp"])
    df = df[(df.timestamp >= start) & (df.timestamp < end)]
    return df.drop_duplicates("timestamp").sort_values("timestamp").reset_index(drop=True)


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
