# -*- coding: utf-8 -*-
"""
datalake 로더 — Train 구간 원천 해상도 klines + 펀딩, TF 리샘플, 마팅게일 대조군.

AGENTS.md 데이터 규약: datalake/ 만 읽는다 · as_of 는 계산값 · 3분할 Train = 2021-01-01 ~ 2023-06-30.
타임스탬프는 UTC naive (datalake 정규화 스키마). 봉 timestamp = 시가 시각.
"""
import os
import glob
import numpy as np
import pandas as pd

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..", ".."))
LAKE = os.path.join(ROOT, "datalake", "raw", "binance_um")

TRAIN_START = pd.Timestamp("2021-01-01")
TRAIN_END = pd.Timestamp("2023-06-30 23:59:59")
PERIODS = {"2021": (pd.Timestamp("2021-01-01"), pd.Timestamp("2021-12-31 23:59:59")),
           "2022_23H1": (pd.Timestamp("2022-01-01"), TRAIN_END)}

SOURCE_RES = {"BTCUSDT": 1}   # 그 외 5m
MAJORS = ["ETHUSDT", "SOLUSDT", "XRPUSDT", "DOGEUSDT", "ADAUSDT", "BNBUSDT",
          "DOTUSDT", "LINKUSDT", "LTCUSDT", "NEARUSDT", "AVAXUSDT", "1000SHIBUSDT"]


def source_res(symbol):
    return SOURCE_RES.get(symbol, 5)


def load_source(symbol):
    """Train 구간 원천 해상도 klines. 반환 DataFrame(timestamp, high, low, close) + funding 배열(원천 봉 단위)."""
    res = source_res(symbol)
    kdir = os.path.join(LAKE, "klines", f"symbol={symbol}", f"interval={res}m")
    files = sorted(glob.glob(os.path.join(kdir, "*.parquet")))
    if res == 1:
        files = [f for f in files if os.path.basename(f)[:4] in ("2021", "2022", "2023")]
    else:
        files = [f for f in files if os.path.basename(f)[:4] in ("2021", "2022", "2023")]
    k = pd.concat([pd.read_parquet(f, columns=["timestamp", "high", "low", "close"]) for f in files], ignore_index=True)
    k["timestamp"] = pd.to_datetime(k["timestamp"])
    k = k[(k["timestamp"] >= TRAIN_START) & (k["timestamp"] <= TRAIN_END)]
    k = k.drop_duplicates("timestamp").sort_values("timestamp").reset_index(drop=True)
    # 결손 봉은 균일 격자로 채운다 (종가 ffill, 고저 = 종가). TF 리샘플이 봉 경계에 맞아야 한다.
    # 상장 이전 구간은 채우지 않는다 — 첫 봉부터 시작.
    full = pd.date_range(k["timestamp"].iloc[0], k["timestamp"].iloc[-1], freq=f"{res}min")
    n_gap = len(full) - len(k)
    if n_gap:
        k = k.set_index("timestamp").reindex(full)
        k["close"] = k["close"].ffill()
        k["high"] = k["high"].fillna(k["close"])
        k["low"] = k["low"].fillna(k["close"])
        k = k.rename_axis("timestamp").reset_index()

    fdir = os.path.join(LAKE, "funding", f"symbol={symbol}")
    ff = [os.path.join(fdir, f"{y}.parquet") for y in (2021, 2022, 2023)]
    ff = [f for f in ff if os.path.exists(f)]
    fund = np.zeros(len(k))
    if ff:
        f = pd.concat([pd.read_parquet(p, columns=["timestamp", "funding_rate"]) for p in ff], ignore_index=True)
        f["timestamp"] = pd.to_datetime(f["timestamp"]).dt.floor(f"{res}min")
        f = f[(f["timestamp"] >= TRAIN_START) & (f["timestamp"] <= TRAIN_END)]
        f = f.groupby("timestamp")["funding_rate"].sum()
        pos = k["timestamp"].searchsorted(f.index.values)
        ok = (pos < len(k))
        ok &= (k["timestamp"].values[np.minimum(pos, len(k) - 1)] == f.index.values)
        fund[pos[ok]] = f.values[ok]
    return k, fund, n_gap


def to_tf(k, fund, tf_min):
    """원천 → 판정 TF. 체결 = TF 봉 마감 = k번째 원천 종가. 펀딩은 TF 봉이 덮는 원천 구간의 합.
    반환: close, fund_tf, ts, src_idx (TF 봉 t 의 원천 인덱스 = 마감 봉)."""
    res = source_res_of(k)
    step = tf_min // res
    n_src = len(k)
    idx = np.arange(step - 1, n_src, step)
    close = k["close"].values[idx].astype(np.float64)
    ts = k["timestamp"].values[idx - (step - 1)]      # TF 봉 시가 시각 = 첫 원천 봉 시각
    cf = np.concatenate([[0.0], np.cumsum(fund)])
    f_tf = np.diff(cf[np.concatenate([[0], idx + 1])])
    return close, f_tf, ts, idx


def source_res_of(k):
    d = (k["timestamp"].iloc[1] - k["timestamp"].iloc[0]).total_seconds() / 60
    return int(round(d))


def martingale_close(close_src, seed):
    """부호 무작위화 대조군: 원천 로그수익률의 부호를 Rademacher 로 뒤집고 가격을 재구성. |r| 열 보존."""
    lr = np.diff(np.log(close_src))
    rng = np.random.default_rng(seed)
    sgn = rng.choice(np.array([-1.0, 1.0]), size=lr.shape[0])
    out = np.empty_like(close_src)
    out[0] = close_src[0]
    out[1:] = close_src[0] * np.exp(np.cumsum(lr * sgn))
    return out


def data_as_of():
    """klines as_of = 보유 최신 파티션의 마지막 봉 (계산값)."""
    p = sorted(glob.glob(os.path.join(LAKE, "klines", "symbol=BTCUSDT", "interval=1m", "*.parquet")))[-1]
    return str(pd.read_parquet(p, columns=["timestamp"])["timestamp"].max())
