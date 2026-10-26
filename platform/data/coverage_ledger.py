# -*- coding: utf-8 -*-
"""
커버리지 원장 생성기 (Coverage Ledger)
======================================
기존 저장소(cabt_drl, extreme_trading_experiments)의 데이터 보유 현황을 스캔하여
"목표 구간 대비 어디가 비어 있는가"를 표로 산출한다.

이 원장의 존재 이유
-------------------
데이터가 없어서 방법론이 포기되는 게 아니라, **무엇이 취득 가능한지 적힌 곳이 없어서**
포기된다. 원장은 "없음"을 "요청하면 N분"으로 바꾸고, 취득 불가능한 것에는 명시적으로
IMPOSSIBLE 을 찍어 재조사 낭비를 막는다.

산출물
------
  manifests/coverage_files.csv   파일 단위 감사 기록 (모든 파일 1행)
  manifests/coverage_ledger.csv  원장 본체 ((kind, symbol, interval) 1행, 합집합 커버리지)
  manifests/coverage_summary.md  사람이 읽는 요약

원본은 읽기만 한다. 어떤 파일도 수정/삭제하지 않는다.

사용법:
    python platform/data/coverage_ledger.py
    python platform/data/coverage_ledger.py --quick     # pkl/parquet 대량 디렉터리는 표본만
"""

import argparse
import csv
import io
import os
import sys
from datetime import datetime, timedelta, timezone

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8")

import pandas as pd

# ─────────────────────────────────────────────────────────────────────────────
# 설정
# ─────────────────────────────────────────────────────────────────────────────
REPOS = {
    "cabt_drl": r"E:\Devs\cabt_drl",
    "ete": r"E:\Devs\extreme_trading_experiments",
}
OUT_DIR = os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))), "manifests")

# 목표 구간 시작 — BTCUSDT 기준 모든 데이터 종류가 함께 존재하는 첫날 (metrics 아카이브 하한)
TARGET_START = pd.Timestamp("2021-01-01")

# 아카이브(data.binance.vision USDⓈ-M) 실측 하한. 2026-09-10 확인.
ARCHIVE_FLOOR = {
    "klines": pd.Timestamp("2020-01-01"),
    "funding": pd.Timestamp("2020-01-01"),
    "metrics": pd.Timestamp("2021-01-01"),
    "daily_qv": pd.Timestamp("2020-01-01"),
    # 2026-10-26 실측: 일별 파일이 2023-01-01 부터 (2022-12-31 404). 월별 경로는 없다.
    "bookDepth": pd.Timestamp("2023-01-01"),
}
# 일별 파일 제공 여부 → as_of 천장을 결정한다. fundingRate 는 월별 전용(404 확인).
HAS_DAILY_FILES = {"klines": True, "metrics": True, "funding": False, "daily_qv": True, "bookDepth": True}

# 해상도 계층 (목표). 시간축만 정렬하고 이 축은 건드리지 않는다.
TIER = {
    "BTCUSDT": "1m",
    "_cross_asset": "5m",   # 메이저 12종
    "_universe": "15m",     # 상폐 포함 231종
    "_all": "1d",           # 전 종목 835
}

# 실측 바이트/행 (parquet, 2026-09-10 측정) — 잔여 수집량 추정용
BYTES_PER_ROW = {"1m": 54, "5m": 50, "15m": 45, "1h": 45, "4h": 45, "1d": 40,
                 "metrics": 53, "funding": 30, "bookDepth": 163}
BARS_PER_DAY = {"1m": 1440, "5m": 288, "15m": 96, "1h": 24, "4h": 6, "1d": 1,
                "metrics": 288, "funding": 3, "bookDepth": 2880}   # bookDepth = 30초 스냅샷
# 종류 자체가 해상도를 정하는 것 (interval 대신 kind 로 BARS_PER_DAY · BYTES_PER_ROW 를 찾는다)
KIND_KEYED = ("metrics", "funding", "bookDepth")


def as_of(kind: str) -> pd.Timestamp:
    """종류별 천장. 상수가 아니라 계산값이어야 한다 — 상수로 박으면 파편화가 재발한다."""
    now = datetime.now(timezone.utc)
    if HAS_DAILY_FILES.get(kind, False):
        return pd.Timestamp((now - timedelta(days=1)).date())      # 어제(UTC)
    first_of_month = now.replace(day=1, hour=0, minute=0, second=0, microsecond=0)
    return pd.Timestamp((first_of_month - timedelta(days=1)).date())  # 마지막 완료 월 말일


# ─────────────────────────────────────────────────────────────────────────────
# 시간 범위 추출
# ─────────────────────────────────────────────────────────────────────────────
TIME_COLS = ("datetime", "timestamp", "fundingTime", "open_time", "date", "ts")


def _to_ts(v):
    """ISO 문자열 / ms epoch / datetime 을 tz-naive Timestamp 로."""
    try:
        if isinstance(v, (int, float)) or (isinstance(v, str) and v.strip().isdigit()):
            n = float(v)
            if n > 1e11:
                return pd.Timestamp(n, unit="ms")
            if n > 1e8:
                return pd.Timestamp(n, unit="s")
        t = pd.to_datetime(v, utc=True, format="mixed")
        return pd.Timestamp(t).tz_localize(None)
    except Exception:
        try:
            t = pd.to_datetime(v)
            return pd.Timestamp(t).tz_localize(None) if getattr(t, "tzinfo", None) else pd.Timestamp(t)
        except Exception:
            return None


def _pick_col(cols):
    for c in TIME_COLS:
        if c in cols:
            return c
    return None


def csv_range(path):
    """큰 CSV 를 전량 파싱하지 않고 첫 줄 / 마지막 줄만 읽어 범위를 얻는다."""
    with open(path, "r", encoding="utf-8-sig", errors="ignore") as f:
        header = f.readline().strip()
        first = f.readline().strip()
    if not header or not first:
        return None, None, 0, None
    cols = [c.strip() for c in header.split(",")]
    col = _pick_col(cols)
    if col is None:
        return None, None, 0, None
    i = cols.index(col)

    size = os.path.getsize(path)
    with open(path, "rb") as f:
        f.seek(max(0, size - 65536))
        tail = f.read().decode("utf-8", "ignore").strip().split("\n")
    last = next((ln for ln in reversed(tail) if ln.strip() and "," in ln), first)

    def cell(line):
        parts = next(csv.reader(io.StringIO(line)))
        return parts[i] if i < len(parts) else None

    a, b = _to_ts(cell(first)), _to_ts(cell(last))
    with open(path, "r", encoding="utf-8-sig", errors="ignore") as f:
        rows = sum(1 for _ in f) - 1
    return a, b, rows, col


def parquet_range(path):
    try:
        import pyarrow.parquet as pq
        pf = pq.ParquetFile(path)
        col = _pick_col(pf.schema_arrow.names)
        if col is None:
            return None, None, 0, None
        t = pf.read(columns=[col])[col]
        s = t.to_pandas()
        return _to_ts(s.iloc[0]), _to_ts(s.iloc[-1]), pf.metadata.num_rows, col
    except Exception:
        try:
            d = pd.read_parquet(path)
            col = _pick_col(d.columns)
            return _to_ts(d[col].iloc[0]), _to_ts(d[col].iloc[-1]), len(d), col
        except Exception:
            return None, None, 0, None


def pkl_range(path):
    try:
        d = pd.read_pickle(path)
        if not isinstance(d, pd.DataFrame):
            return None, None, 0, None
        col = _pick_col(d.columns)
        if col is None:
            return None, None, len(d), None
        return _to_ts(d[col].iloc[0]), _to_ts(d[col].iloc[-1]), len(d), col
    except Exception:
        return None, None, 0, None


def read_range(path):
    ext = os.path.splitext(path)[1].lower()
    if ext == ".csv":
        return csv_range(path)
    if ext == ".parquet":
        return parquet_range(path)
    if ext == ".pkl":
        return pkl_range(path)
    return None, None, 0, None


# ─────────────────────────────────────────────────────────────────────────────
# 분류 — 디렉터리별 명시 규칙 (영리한 정규식보다 읽히는 표를 택한다)
# ─────────────────────────────────────────────────────────────────────────────
# role: RAW(원천) / PIT(시점 스냅샷) / DERIVED(재생성 가능) / LIVE / REPORT
KLINE_SUFFIX = ("_2021", "_2022_2024", "_2021_2024", "_2024_OOS", "_2025_2026_vault",
                "_4years_full", "_2025_2026")


def _split_symbol_interval(stem):
    """'BTCUSDT_1h_4years_full' -> ('BTCUSDT', '1h')"""
    parts = stem.split("_")
    if len(parts) < 2:
        return stem.upper(), None
    return parts[0].upper(), parts[1]


def classify(repo, rel):
    rel = rel.replace("\\", "/")
    base = os.path.basename(rel)
    stem, ext = os.path.splitext(base)
    d = os.path.dirname(rel)

    if ext in (".png", ".log", ".json", ".md", ".gitkeep"):
        if "/live/" in rel or d.endswith("live"):
            return dict(role="LIVE", kind="live", symbol="", interval="")
        return dict(role="REPORT" if ext == ".png" else "DERIVED",
                    kind="artifact", symbol="", interval="")
    if "/live/" in rel or d.endswith("data/live"):
        return dict(role="LIVE", kind="live", symbol="", interval="")

    # ── cabt_drl ────────────────────────────────────────────────────────────
    if repo == "cabt_drl":
        if d == "data/universe/klines":
            return dict(role="RAW", kind="klines", symbol=stem.upper(), interval="1h")
        if d == "data/universe/funding":
            return dict(role="RAW", kind="funding", symbol=stem.upper(), interval="")
        if d == "data/universe/daily_klines":
            return dict(role="RAW", kind="daily_qv", symbol=stem.upper(), interval="1d")
        if d == "data/universe":
            return dict(role="PIT", kind="snapshot", symbol="", interval="")
        if d == "data/experiments/funding_2025_2026":
            return dict(role="RAW", kind="funding", symbol=stem.split("_")[0].upper(), interval="")
        if d.startswith("data/experiments") or d.startswith("data/sensitivity"):
            return dict(role="DERIVED", kind="experiment", symbol="", interval="")
        if d == "data":
            if stem.endswith("_funding_rate"):
                return dict(role="RAW", kind="funding",
                            symbol=stem[:-len("_funding_rate")].upper(), interval="")
            if stem == "trades_log":
                return dict(role="DERIVED", kind="experiment", symbol="", interval="")
            if stem.startswith("test_df"):
                return dict(role="DERIVED", kind="cache", symbol="", interval="")
            sym, itv = _split_symbol_interval(stem)
            if itv:
                return dict(role="RAW", kind="klines", symbol=sym, interval=itv)

    # ── extreme_trading_experiments ─────────────────────────────────────────
    if repo == "ete":
        if d == "data/universe/klines_15m":
            return dict(role="RAW", kind="klines", symbol=stem.upper(), interval="15m")
        if d == "data/universe/klines_1d":
            return dict(role="RAW", kind="klines", symbol=stem.upper(), interval="1d")
        if d == "data/universe/funding":
            return dict(role="RAW", kind="funding", symbol=stem.upper(), interval="")
        if d == "data/universe":
            return dict(role="PIT", kind="snapshot", symbol="", interval="")
        if d == "data/cross_asset_5m":
            return dict(role="RAW", kind="klines",
                        symbol=stem.replace("_5m", "").upper(), interval="5m")
        if d == "data/cross_asset_timeline_4h":
            return dict(role="DERIVED", kind="timeline", symbol=stem.split("_")[0].upper(),
                        interval="4h")
        if d == "data/flow":
            if stem.endswith("_metrics"):
                return dict(role="RAW", kind="metrics",
                            symbol=stem[:-len("_metrics")].upper(), interval="5m")
            sym, itv = _split_symbol_interval(stem)
            # 1m 이 루트. 5m 은 1m 에서 리샘플 가능하므로 파생으로 분류한다.
            role = "RAW" if itv == "1m" else "DERIVED"
            return dict(role=role, kind="klines", symbol=sym, interval=itv)
        if d == "data":
            if "timeline" in stem:
                return dict(role="DERIVED", kind="timeline", symbol="BTCUSDT", interval="5m")
            if "cache" in stem:   # btc_15m_4years_cache / btc_5m_4years_cache / 6months
                itv = "15m" if "_15m_" in stem else ("5m" if "_5m_" in stem else "")
                return dict(role="DERIVED", kind="klines", symbol="BTCUSDT", interval=itv)

    return dict(role="DERIVED", kind="unknown", symbol="", interval="")


# ─────────────────────────────────────────────────────────────────────────────
# 구간 연산
# ─────────────────────────────────────────────────────────────────────────────
def merge_ranges(ranges):
    rs = sorted([(a, b) for a, b in ranges if a is not None and b is not None and a <= b])
    if not rs:
        return []
    out = [list(rs[0])]
    for a, b in rs[1:]:
        if a <= out[-1][1] + pd.Timedelta(days=1):
            out[-1][1] = max(out[-1][1], b)
        else:
            out.append([a, b])
    return [(a, b) for a, b in out]


def find_gaps(have, want_start, want_end, tol):
    gaps, cur = [], want_start
    for a, b in have:
        if b < want_start or a > want_end:
            continue
        if a - cur > tol:
            gaps.append((cur, min(a, want_end)))
        cur = max(cur, b)
    if want_end - cur > tol:
        gaps.append((cur, want_end))
    return [(a, b) for a, b in gaps if b - a > tol]


ABSENT_CSV = os.path.join(OUT_DIR, "archive_absent.csv")


def load_absent():
    """아카이브에 실제로 없다고 확인된 구간 (platform/data/fetch_archive.py --verify-absent).

    이걸 결손으로 계속 보고하면 이후 모든 에이전트가 같은 구간을 영원히 다시 긁는다.
    """
    out = {}
    if not os.path.exists(ABSENT_CSV):
        return out
    for _, r in pd.read_csv(ABSENT_CSV).iterrows():
        itv = "" if pd.isna(r.get("interval")) else str(r["interval"])
        key = (r["kind"], r["symbol"], itv)
        out.setdefault(key, []).append((pd.Timestamp(r["start"]), pd.Timestamp(r["end"])))
    return out


def subtract_ranges(gaps, absents):
    """결손 구간에서 '취득 불가로 확인된' 구간을 뺀다."""
    if not absents:
        return gaps, []
    remaining, removed = [], []
    for a, b in gaps:
        pieces = [(a, b)]
        for x, y in absents:
            nxt = []
            for p, q in pieces:
                if y <= p or x >= q:
                    nxt.append((p, q))
                    continue
                removed.append((max(p, x), min(q, y)))
                if p < x:
                    nxt.append((p, x))
                if y < q:
                    nxt.append((y, q))
            pieces = nxt
        remaining.extend(pieces)
    return remaining, removed


def fmt(t):
    return t.strftime("%Y-%m-%d") if t is not None and not pd.isna(t) else ""


def fmt_ranges(rs):
    return " | ".join(f"{fmt(a)}~{fmt(b)}" for a, b in rs)


def est_mb(kind, interval, gaps):
    key = kind if kind in KIND_KEYED else interval
    bpd, bpr = BARS_PER_DAY.get(key), BYTES_PER_ROW.get(key)
    if not bpd or not bpr:
        return ""
    days = sum((b - a).total_seconds() for a, b in gaps) / 86400
    return round(days * bpd * bpr / 1e6, 3)


# ─────────────────────────────────────────────────────────────────────────────
# 해상도 계층 판정
#   TARGET        : 그 종목의 기준 해상도 — 구멍을 채워야 하는 대상
#   SUPERSEDED    : 기준보다 성긴 해상도 — 기준 해상도에서 리샘플되므로 수집 대상 아님
#   LEGACY_UNIQUE : SUPERSEDED 이지만 기준 해상도가 못 덮는 구간을 갖고 있음 — 보존 대상
# ─────────────────────────────────────────────────────────────────────────────
MINUTES = {"1m": 1, "5m": 5, "15m": 15, "30m": 30, "1h": 60, "4h": 240, "1d": 1440}


def target_interval(symbol, tiers):
    if symbol == "BTCUSDT":
        return TIER["BTCUSDT"]
    if symbol in tiers["cross_asset"]:
        return TIER["_cross_asset"]
    if symbol in tiers["universe"]:
        return TIER["_universe"]
    return TIER["_all"]


# ─────────────────────────────────────────────────────────────────────────────
# 보유하지 않은 데이터 종류 — "없음"이 아니라 "가격표가 붙은 선택지"로 기록한다.
# 이 표가 없으면 에이전트는 취득 가능한 데이터를 말없이 포기한다.
# (2026-09-10 data.binance.vision 실측. 2026-10-26 정정 — bookDepth 는 월별 경로만 보고 'IMPOSSIBLE' 로
#  잘못 적었었다. 일별 경로에 2023-01-01 부터 있어 이제 보유 종류(TARGET)로 수집한다. bookTicker 는 2024-04 까지만.)
# ─────────────────────────────────────────────────────────────────────────────
UNHELD = [
    dict(kind="aggTrades", symbol="BTCUSDT", interval="tick", status="FETCHABLE",
         est="≈47GB", note="체결 틱. 실측 847MB/월(zip). 전략1 슬리피지·체결 모델 실증용"),
    dict(kind="trades", symbol="BTCUSDT", interval="tick", status="FETCHABLE",
         est="≈78GB", note="실측 1,405MB/월(zip). aggTrades 로 대체 가능한 경우가 많음"),
    dict(kind="bookTicker", symbol="BTCUSDT", interval="tick", status="OVER_BUDGET",
         est="≈370GB", note="최우선호가. 실측 6,713MB/월(zip). 여유 디스크 초과 — 구간 한정 필수. "
                            "**2024-04 까지만 제공** (2024-05 부터 404, 2026-10-26 확인)"),
    dict(kind="liquidation", symbol="*", interval="", status="IMPOSSIBLE",
         est="", note="아카이브 미제공. 라이브 웹소켓 수집 외 방법 없음"),
    dict(kind="metrics", symbol="(universe 218종)", interval="5m", status="FETCHABLE",
         est="≈5.6GB", note="OI·롱숏비율. 현재 13종만 보유. 아카이브 하한 2021-01-01"),
]

VISION = "https://data.binance.vision/data/futures/um"


def probe_2021(pairs, workers=16):
    """2021-01 월별 파일 존재 여부를 아카이브에 직접 묻는다.
    보유 데이터가 2022-01 에서 시작하는 종목은 '2021 미상장'인지 '수집 안 함'인지
    파일만 봐서는 구분되지 않는다. 이 구분이 없으면 원장이 거짓 결손을 보고한다."""
    import requests
    from concurrent.futures import ThreadPoolExecutor

    def one(si):
        sym, itv = si
        url = f"{VISION}/monthly/klines/{sym}/{itv}/{sym}-{itv}-2021-01.zip"
        try:
            return si, requests.head(url, timeout=20).status_code == 200
        except Exception:
            return si, None

    out = {}
    with ThreadPoolExecutor(max_workers=workers) as ex:
        for i, (si, ok) in enumerate(ex.map(one, pairs), 1):
            out[si] = ok
            if i % 50 == 0:
                print(f"  ... 아카이브 조회 {i}/{len(pairs)}", flush=True)
    return out


LAKE_ROOT = os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))), "datalake")


def classify_lake(rel):
    """datalake 레이아웃: raw/binance_um/{kind}/symbol=X[/interval=Y]/{part}.parquet"""
    parts = rel.replace("\\", "/").split("/")
    if parts[0] == "snapshots":
        return dict(role="PIT", kind="snapshot", symbol="", interval="")
    if len(parts) >= 4 and parts[0] == "raw":
        kind, sym, itv = parts[2], "", ""
        for seg in parts[3:]:
            if seg.startswith("symbol="):
                sym = seg[len("symbol="):]
            elif seg.startswith("interval="):
                itv = seg[len("interval="):]
        if kind == "daily_qv":
            itv = "1d"
        elif kind == "metrics":
            itv = "5m"
        elif kind == "bookDepth":
            itv = "30s"
        return dict(role="RAW", kind=kind, symbol=sym, interval=itv)
    return dict(role="DERIVED", kind="unknown", symbol="", interval="")


def scan_lake():
    """이관된 datalake 를 스캔한다. 원본 저장소가 아닌 이쪽이 이제 기준이다."""
    files = []
    for dirpath, dirnames, filenames in os.walk(LAKE_ROOT):
        for fn in filenames:
            p = os.path.join(dirpath, fn)
            rel = os.path.relpath(p, LAKE_ROOT).replace("\\", "/")
            c = classify_lake(rel)
            rec = dict(repo="lake", path=rel, size=os.path.getsize(p), **c)
            if c["role"] == "RAW":
                a, b, n, col = read_range(p)
                rec.update(start=a, end=b, rows=n, time_col=col or "")
            else:
                rec.update(start=None, end=None, rows=0, time_col="")
            files.append(rec)
            if len(files) % 500 == 0:
                print(f"  ... {len(files)}개 스캔", flush=True)
    return files


def scan():
    files = []
    for repo, root in REPOS.items():
        for sub in ("data", "results"):
            base = os.path.join(root, sub)
            if not os.path.isdir(base):
                continue
            for dirpath, dirnames, filenames in os.walk(base):
                dirnames[:] = [x for x in dirnames if x not in ("__pycache__", ".ipynb_checkpoints")]
                for fn in filenames:
                    p = os.path.join(dirpath, fn)
                    rel = os.path.relpath(p, root).replace("\\", "/")
                    c = classify(repo, rel)
                    rec = dict(repo=repo, path=rel, size=os.path.getsize(p), **c)
                    if c["role"] in ("RAW", "DERIVED") and c["kind"] in (
                            "klines", "funding", "metrics", "daily_qv", "timeline"):
                        a, b, n, col = read_range(p)
                        rec.update(start=a, end=b, rows=n, time_col=col or "")
                    else:
                        rec.update(start=None, end=None, rows=0, time_col="")
                    files.append(rec)
                    if len(files) % 400 == 0:
                        print(f"  ... {len(files)}개 스캔", flush=True)
    return files


REGISTRY = os.path.join(REPOS["ete"], "data", "universe", "symbol_registry.csv")


def build_lifespans(groups, probe=False):
    """종목별 상장/폐지 시점을 **한 번** 확정한다.

    이 단계가 없으면 원장은 두 종류의 거짓 결손을 보고한다:
      · 미상장 구간 — 2023년에 상장한 종목의 2021~2022 를 '결손'으로 셈
      · 폐지 이후 구간 — 2022년에 사라진 LUNAUSDT 의 2023~2026 을 '결손'으로 셈
    둘 다 채울 수 없는 구간이며, 섞이면 원장 전체가 신뢰를 잃는다.
    """
    have_start, have_end = {}, {}
    for (kind, sym, itv), fs in groups.items():
        ss = [f["start"] for f in fs if f["start"] is not None]
        ee = [f["end"] for f in fs if f["end"] is not None]
        if ss:
            have_start[sym] = min(have_start.get(sym, ss[0]), min(ss))
        if ee:
            have_end[sym] = max(have_end.get(sym, ee[0]), max(ee))

    reg = {}
    if os.path.exists(REGISTRY):
        r = pd.read_csv(REGISTRY)
        for _, row in r.iterrows():
            reg[str(row["symbol"]).upper()] = dict(
                first=_to_ts(row.get("first_date")),
                last_trade=_to_ts(row.get("last_trade_date")))
    # 스냅샷일 = 레지스트리가 본 마지막 날. 파일에 생성일 컬럼이 없어 last_trade_date 최댓값으로 추정한다.
    lts = [v["last_trade"] for v in reg.values() if v["last_trade"] is not None]
    reg_snapshot = max(lts) if lts else pd.Timestamp.max

    ceiling = as_of("klines")
    # 보유 시작이 수집 하한(2022-01) 부근인 종목만 2021 상장 여부가 모호하다
    ambiguous = sorted({s for s, t in have_start.items()
                        if pd.Timestamp("2021-12-20") <= t <= pd.Timestamp("2022-01-10")})
    probed = probe_2021([(s, "1d") for s in ambiguous]) if (probe and ambiguous) else {}

    life = {}
    for sym in set(have_start) | set(have_end):
        st, note = have_start.get(sym), ""
        if st is not None and pd.Timestamp("2021-12-20") <= st <= pd.Timestamp("2022-01-10"):
            p = probed.get((sym, "1d"))
            if p is True:
                st, note = TARGET_START, "2021-01 아카이브 존재 → 실제 소급 대상"
            elif p is False:
                note = "2021-01 아카이브 없음 → 미상장. 결손 아님"
            else:
                note = "상장일 미확인(--probe 로 판정)"
        elif st is not None and st > TARGET_START + pd.Timedelta(days=10):
            note = f"{fmt(st)} 상장 추정 — 그 이전은 결손 아님"
        rf = reg.get(sym, {}).get("first")
        if rf is not None and st is not None and TARGET_START < rf < st:
            st = rf

        end, lt = ceiling, reg.get(sym, {}).get("last_trade")
        # is_live 는 신뢰할 수 없다(ALPHAUSDT 등). last_trade_date 를 권위로 쓴다.
        # 단 last_trade_date == 레지스트리 스냅샷일 은 "그날까지 살아 있었다" 일 뿐 종료가 아니다
        # (살아 있는 520종이 전부 스냅샷일 2026-08-31 로 찍혀 꼬리 결손이 사라졌던 버그).
        # 레이크 보유 끝으로는 판정하지 않는다 — 폐지 뒤 무거래 봉이 남아 있다 (AGIXUSDT 15m 등).
        if lt is not None and lt >= reg_snapshot:
            lt = None
        if lt is not None and lt < ceiling - pd.Timedelta(days=7):
            end = lt
            note = (note + " | " if note else "") + f"{fmt(lt)} 거래 종료(폐지/중단) — 이후 결손 아님"
        life[sym] = dict(start=st or TARGET_START, end=end, note=note)
    return life


def build_ledger(files, probe=False):
    groups = {}
    for f in files:
        if f["role"] != "RAW" or not f["symbol"]:
            continue
        groups.setdefault((f["kind"], f["symbol"], f["interval"]), []).append(f)

    tiers = {
        "cross_asset": {s for (k, s, i) in groups if k == "klines" and i == "5m"},
        "universe": {s for (k, s, i) in groups if k == "klines" and i == "15m"},
    }
    life = build_lifespans(groups, probe=probe)
    absent_map = load_absent()

    rows = []
    for (kind, sym, itv), fs in sorted(groups.items()):
        floor = ARCHIVE_FLOOR.get(kind, TARGET_START)
        tgt = target_interval(sym, tiers)
        key = kind if kind in KIND_KEYED else itv
        bpd = BARS_PER_DAY.get(key, 24)
        tol = pd.Timedelta(days=max(1.0, 3.0 / bpd))
        have = merge_ranges([(f["start"], f["end"]) for f in fs])

        lf = life.get(sym, dict(start=TARGET_START, end=as_of(kind), note=""))
        ws = max(TARGET_START, floor, lf["start"])
        we = min(as_of(kind), lf["end"])
        note = lf["note"]

        if kind == "daily_qv":
            # 1d klines 의 quote_volume 과 같은 값 (BTCUSDT 1,712일 대조, 차 중앙값 0 — 2026-10-05).
            # 아카이브 상품이 아니라 수집기도 없다. 보존하되 채울 의무는 없다.
            tier_role = "SUPERSEDED"
        elif kind in KIND_KEYED or itv == tgt:
            tier_role = "TARGET"
        elif MINUTES.get(itv, 0) > MINUTES.get(tgt, 0):
            tier_role = "SUPERSEDED"
        else:
            tier_role = "BONUS"   # 기준보다 고해상도 - 보존하되 채울 의무는 없다

        if tier_role in ("SUPERSEDED", "BONUS"):
            gaps, status = [], tier_role
            why = "1d klines quote_volume 으로 대체" if kind == "daily_qv" else f"기준 해상도 {tgt} 에서 리샘플"
            note = (note + " | " if note else "") + f"{why} — 수집 대상 아님"
        elif we <= ws:
            gaps, status = [], "COMPLETE"
            note = (note + " | " if note else "") + "목표 구간 없음(상장 전/폐지 후)"
        else:
            gaps = find_gaps(have, ws, we, tol) if have else [(ws, we)]
            gaps, impossible = subtract_ranges(gaps, absent_map.get((kind, sym, itv), []))
            gaps = [(a, b) for a, b in gaps if b - a > tol]   # 차집합 잔여 조각 제거
            if impossible:
                note = (note + " | " if note else "") + "아카이브 미보유 구간 제외"
            status = "COMPLETE" if not gaps else ("EMPTY" if not have else "PARTIAL")

        rows.append(dict(
            kind=kind, symbol=sym, interval=itv, tier_role=tier_role, status=status,
            want_start=fmt(ws), want_end=fmt(we),
            have=fmt_ranges(have), gaps=fmt_ranges(gaps),
            gap_days=round(sum((b - a).total_seconds() for a, b in gaps) / 86400, 1),
            est_fetch_mb=est_mb(kind, itv, gaps), archive_floor=fmt(floor),
            absent=fmt_ranges(absent_map.get((kind, sym, itv), [])),
            repos="+".join(sorted({f["repo"] for f in fs})), files=len(fs),
            rows=sum(f["rows"] for f in fs),
            size_mb=round(sum(f["size"] for f in fs) / 1e6, 1), note=note))

    for u in UNHELD:
        rows.append(dict(kind=u["kind"], symbol=u["symbol"], interval=u["interval"],
                         tier_role="OPTION", status=u["status"], want_start="", want_end="",
                         have="", gaps="", gap_days="", est_fetch_mb=u["est"], archive_floor="",
                         repos="", files=0, rows=0, size_mb=0, note=u["note"]))
    return rows


def gap_signature(gaps_str, want_end):
    """결손을 모양으로 요약한다. 종목마다 다른 날짜를 그대로 묶으면 롤업이 폭발한다."""
    if not gaps_str:
        return ""
    sig = []
    for part in gaps_str.split(" | "):
        try:
            a, b = [pd.Timestamp(x) for x in part.split("~")]
        except Exception:
            sig.append(part)
            continue
        days = (b - a).days
        if a <= TARGET_START + pd.Timedelta(days=31):
            sig.append("HEAD:2021 소급")
        elif want_end and b >= pd.Timestamp(want_end) - pd.Timedelta(days=31):
            sig.append(f"TAIL:최근 {days}일")
        else:
            bucket = "<1개월" if days < 31 else ("1~6개월" if days < 186 else ">6개월")
            sig.append(f"MID:{bucket}")
    return " + ".join(sig)


def build_rollup(ledger):
    """에이전트가 실제로 읽을 수 있는 크기로 접는다. 정확한 날짜는 원장 본체에 남는다."""
    agg = {}
    for r in ledger:
        sig = gap_signature(r["gaps"], r["want_end"]) if r["tier_role"] != "OPTION" else ""
        k = (r["kind"], r["interval"], r["tier_role"], r["status"], sig)
        a = agg.setdefault(k, dict(symbols=[], size_mb=0.0, est=0.0, est_txt="", notes=set()))
        a["symbols"].append(r["symbol"])
        a["size_mb"] += float(r["size_mb"] or 0)
        try:
            a["est"] += float(r["est_fetch_mb"])
        except (TypeError, ValueError):
            if r["est_fetch_mb"]:
                a["est_txt"] = str(r["est_fetch_mb"])
        if r["note"]:
            a["notes"].add(r["note"].split(" | ")[0])
    out = []
    for (kind, itv, tier, status, sig), a in agg.items():
        syms = sorted(a["symbols"])
        est = a["est_txt"] or (round(a["est"], 2) if a["est"] else ("" if tier == "OPTION" else 0.0))
        out.append(dict(
            kind=kind, interval=itv, tier_role=tier, status=status, gap_shape=sig,
            symbol_count=len(syms),
            symbols=", ".join(syms) if len(syms) <= 6 else f"{', '.join(syms[:5])} 외 {len(syms)-5}종",
            held_mb=round(a["size_mb"], 1), est_fetch_mb=est,
            note=" / ".join(sorted(a["notes"]))[:200]))
    order = {"TARGET": 0, "OPTION": 1, "BONUS": 2, "SUPERSEDED": 3}
    return sorted(out, key=lambda r: (order.get(r["tier_role"], 3),
                                      r["status"] == "COMPLETE", -r["symbol_count"]))


def write_summary(path, files, ledger, rollup):
    need = [r for r in rollup if r["tier_role"] == "TARGET" and r["status"] != "COMPLETE"]
    total = sum(float(r["est_fetch_mb"]) for r in need
                if isinstance(r["est_fetch_mb"], float))
    held = sum(f["size"] for f in files) / 1e9
    L = ["# 커버리지 원장 요약\n",
         f"생성: {datetime.now(timezone.utc):%Y-%m-%d %H:%M} UTC  ·  "
         f"스캔 {len(files):,}개 파일  ·  보유 {held:.2f} GB\n",
         f"> 스캔 대상: `{'datalake/' if os.path.isdir(LAKE_ROOT) else '원본 저장소 2곳'}` · "
         "읽기 전용. 이 도구는 어떤 파일도 수정·삭제하지 않는다.\n",
         "## 1. 천장(as_of) — 상수가 아니라 계산값\n",
         "상수로 박으면 파편화가 재발한다. 매 실행마다 다시 계산된다.\n",
         "| 종류 | 일별 파일 | as_of | 아카이브 하한 |", "|---|---|---|---|"]
    for k in ("klines", "metrics", "funding", "bookDepth"):
        L.append(f"| {k} | {'있음' if HAS_DAILY_FILES[k] else '**없음(월별 전용)**'} | "
                 f"{fmt(as_of(k))} | {fmt(ARCHIVE_FLOOR[k])} |")
    L += ["\n`as_of` 는 계산값이고 실제 보유 끝은 수집 결과다. 아카이브 일별 파일은 하루가량 늦게 게시되므로 "
          "보유 끝이 `as_of` 보다 1일 이내로 짧은 것은 결손으로 세지 않는다 (허용 오차 max(1일, 3봉))."]
    L += [f"\n목표 구간 시작: **{fmt(TARGET_START)}** — BTCUSDT 기준 metrics 아카이브 하한 (3분할 경계는 AGENTS.md §9)\n",
          f"## 2. 채워야 할 구멍 — 합계 약 {total/1000:.2f} GB\n",
          "| 종류 | 해상도 | 종목 | 결손 모양 | 예상 수집량 |", "|---|---|---|---|---|"]
    for r in need[:24]:
        e = r["est_fetch_mb"]
        est = (f"{e:,.0f} MB" if isinstance(e, float) and e >= 1
               else ("<1 MB" if isinstance(e, float) else (e or "—")))
        L.append(f"| {r['kind']} | {r['interval'] or '—'} | {r['symbol_count']}종 | "
                 f"{r['gap_shape'] or '—'} | {est} |")
    if len(need) > 24:
        rest = sum(r["symbol_count"] for r in need[24:])
        L.append(f"| … | | {rest}종 | 잔여 {len(need)-24}개 패턴 | `coverage_rollup.csv` 참조 |")
    if not need:
        L.append("취득 가능한 구간은 모두 보유하고 있다. 채울 수 없는 구간은 §3 참조.\n")

    if os.path.exists(ABSENT_CSV):
        ab = pd.read_csv(ABSENT_CSV)
        L += [f"\n## 3. 아카이브에 없어 채울 수 없는 구간 — {len(ab)}건\n",
              "`platform/data/fetch_archive.py --verify-absent` 로 전 단위 404 를 확인한 구간이다.",
              "**다시 채우려 시도하지 않는다.** 새 결손이 생기면 같은 명령으로 재확인한다.\n",
              "| 종류 | 해상도 | 종목 | 구간 | 확인일 |", "|---|---|---|---|---|"]
        for key, g in ab.groupby(["kind", "interval", "start", "end"], dropna=False):
            kind, itv, st, en = key
            syms = sorted(str(x) for x in g["symbol"])
            shown = ", ".join(syms) if len(syms) <= 4 else f"{', '.join(syms[:3])} 외 {len(syms)-3}종"
            itv_s = "—" if (isinstance(itv, float) and pd.isna(itv)) or itv == "" else itv
            L.append(f"| {kind} | {itv_s} | {shown} | {st} ~ {en} | {g['verified_at'].iloc[0]} |")

    L += ["\n## 4. 취득 가능하지만 보유하지 않은 것 — 가격표\n",
          "이 표가 없으면 에이전트는 취득 가능한 데이터를 말없이 포기한다.\n",
          "| 종류 | 상태 | 추정 용량 | 비고 |", "|---|---|---|---|"]
    for r in rollup:
        if r["tier_role"] == "OPTION":
            L.append(f"| {r['kind']} | {r['status']} | {r['est_fetch_mb'] or '—'} | {r['note']} |")
    L += ["\n## 4. 수집 대상 아님 — 기준 해상도에서 리샘플\n",
          "| 종류 | 해상도 | 종목 | 보유 |", "|---|---|---|---|"]
    for r in rollup:
        if r["tier_role"] in ("SUPERSEDED", "BONUS"):
            L.append(f"| {r['kind']} | {r['interval']} | {r['symbol_count']}종 | {r['held_mb']:,.0f} MB |")
    roles = {}
    for f in files:
        roles.setdefault(f["role"], [0, 0])
        roles[f["role"]][0] += 1
        roles[f["role"]][1] += f["size"]
    L += ["\n## 5. 파일 역할 분포\n", "| 역할 | 파일 수 | 용량 |", "|---|---|---|"]
    for role, (n, sz) in sorted(roles.items(), key=lambda x: -x[1][1]):
        L.append(f"| {role} | {n:,} | {sz/1e6:,.0f} MB |")
    L.append("\nRAW=원천 · PIT=재현 불가 시점 스냅샷 · DERIVED=재생성 가능 · "
             "LIVE=페이퍼 트레이딩 기록 · REPORT=실험 산출물\n")
    open(path, "w", encoding="utf-8").write("\n".join(L))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--probe", action="store_true",
                    help="2022-01 에서 시작하는 종목의 2021 상장 여부를 아카이브에 조회")
    ap.add_argument("--sources", action="store_true",
                    help="datalake 대신 원본 두 저장소를 스캔한다 (이관 전 상태 확인용)")
    args = ap.parse_args()
    os.makedirs(OUT_DIR, exist_ok=True)

    use_lake = os.path.isdir(LAKE_ROOT) and not args.sources
    print(f"스캔 시작 — 대상: {'datalake/' if use_lake else '원본 저장소 2곳'} (읽기 전용)...")
    files = scan_lake() if use_lake else scan()
    print(f"파일 {len(files):,}개 스캔 완료")
    ledger = build_ledger(files, probe=args.probe)
    rollup = build_rollup(ledger)

    fp = os.path.join(OUT_DIR, "coverage_files.csv")
    with open(fp, "w", newline="", encoding="utf-8-sig") as f:
        w = csv.writer(f)
        w.writerow(["repo", "path", "role", "kind", "symbol", "interval",
                    "start", "end", "rows", "size_bytes", "time_col"])
        for r in sorted(files, key=lambda x: (x["repo"], x["path"])):
            w.writerow([r["repo"], r["path"], r["role"], r["kind"], r["symbol"], r["interval"],
                        fmt(r["start"]), fmt(r["end"]), r["rows"], r["size"], r["time_col"]])

    lp = os.path.join(OUT_DIR, "coverage_ledger.csv")
    cols = ["kind", "symbol", "interval", "tier_role", "status", "want_start", "want_end",
            "have", "gaps", "absent", "gap_days", "est_fetch_mb", "archive_floor", "repos",
            "files", "rows", "size_mb", "note"]
    with open(lp, "w", newline="", encoding="utf-8-sig") as f:
        w = csv.DictWriter(f, fieldnames=cols)
        w.writeheader()
        w.writerows(ledger)

    rp = os.path.join(OUT_DIR, "coverage_rollup.csv")
    with open(rp, "w", newline="", encoding="utf-8-sig") as f:
        w = csv.DictWriter(f, fieldnames=["kind", "interval", "tier_role", "status", "gap_shape",
                                          "symbol_count", "symbols", "held_mb", "est_fetch_mb", "note"])
        w.writeheader()
        w.writerows(rollup)

    sp = os.path.join(OUT_DIR, "coverage_summary.md")
    write_summary(sp, files, ledger, rollup)
    print(f"\n  {fp}\n  {lp}   ({len(ledger)}행, 감사용)"
          f"\n  {rp}  ({len(rollup)}행, 에이전트 read 대상)\n  {sp}")


if __name__ == "__main__":
    main()
