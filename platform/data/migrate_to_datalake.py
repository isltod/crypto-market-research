# -*- coding: utf-8 -*-
"""
원본 저장소 -> datalake 이관기
==============================
`cabt_drl` / `extreme_trading_experiments` 의 데이터를 이 저장소의 `datalake/` 로
**복사**한다. 원본은 읽기만 하며 수정·삭제하지 않는다. 당분간 데이터는 중복 존재한다.

그냥 복사하지 않는 이유
-----------------------
같은 캔들 데이터인데 소스마다 컬럼 이름이 다르다:
    qav / quote_asset_volume / quote_volume
    num_trades / number_of_trades / count
    datetime(ISO) / timestamp(ms epoch) / open_time
그대로 옮기면 현재의 혼란이 새 위치에 재현될 뿐이다. 이관하면서 정규화한다.

수행 내용
---------
  1. 스키마 정규화 (AGENTS.md §6)
  2. 동일 (종류, 종목, 해상도) 의 여러 소스를 timestamp 기준으로 병합
     충돌 시 우선순위: ARCHIVE(data.binance.vision) > REST(fapi)
  3. 월별 parquet 파티션으로 분할 저장 — 구멍 채우기가 파일 추가로 끝나도록
  4. 출처 대장(manifests/datalake_provenance.csv) 기록

사용법:
    python platform/data/migrate_to_datalake.py --dry-run     # 계획만 출력
    python platform/data/migrate_to_datalake.py               # 실제 이관
    python platform/data/migrate_to_datalake.py --kinds klines --symbols BTCUSDT
"""

import argparse
import csv
import os
import shutil
import sys
from collections import defaultdict
from datetime import datetime, timezone

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8")

import pandas as pd

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import coverage_ledger as CL  # noqa: E402

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
LAKE = os.path.join(ROOT, "datalake")
RAW = os.path.join(LAKE, "raw", "binance_um")
# 시장별 원천 루트. um=USDT-M 무기한(기본), spot=현물 (AGENTS.md §6)
RAW_BY_MARKET = {"um": RAW, "spot": os.path.join(LAKE, "raw", "binance_spot")}
SNAP = os.path.join(LAKE, "snapshots")
MANIFEST = os.path.join(ROOT, "manifests", "datalake_provenance.csv")

# ── 출처 판정 ────────────────────────────────────────────────────────────────
# 아카이브 수집본이 REST 수집본보다 우선한다 (AGENTS.md §2).
ARCHIVE_DIRS = ("data/flow/", "data/cross_asset_5m/", "data/universe/klines_15m/",
                "data/universe/klines_1d/", "data/universe/funding/")


def source_type(repo, rel):
    if repo == "ete" and any(rel.startswith(d) for d in ARCHIVE_DIRS):
        return "ARCHIVE"
    return "REST"


# ── 스키마 정규화 ────────────────────────────────────────────────────────────
KLINE_COLS = ["timestamp", "open", "high", "low", "close", "volume",
              "quote_volume", "trades", "taker_buy_volume", "taker_buy_quote_volume"]
KLINE_MAP = {
    "qav": "quote_volume", "quote_asset_volume": "quote_volume", "quote_volume": "quote_volume",
    "num_trades": "trades", "number_of_trades": "trades", "count": "trades", "trades": "trades",
    "taker_base_vol": "taker_buy_volume", "taker_buy_base_asset_volume": "taker_buy_volume",
    "taker_buy_vol": "taker_buy_volume", "taker_buy_volume": "taker_buy_volume",
    "taker_quote_vol": "taker_buy_quote_volume",
    "taker_buy_quote_asset_volume": "taker_buy_quote_volume",
    "taker_buy_quote_vol": "taker_buy_quote_volume",
    "taker_buy_quote_volume": "taker_buy_quote_volume",
}
FUNDING_COLS = ["timestamp", "funding_rate", "mark_price", "interval_h"]
FUNDING_MAP = {"fundingTime": "timestamp", "fundingRate": "funding_rate",
               "markPrice": "mark_price", "funding_rate": "funding_rate",
               "interval_h": "interval_h"}
METRICS_COLS = ["timestamp", "sum_open_interest", "sum_open_interest_value",
                "count_toptrader_long_short_ratio", "sum_toptrader_long_short_ratio",
                "count_long_short_ratio", "sum_taker_long_short_vol_ratio"]
DAILY_QV_COLS = ["timestamp", "quote_volume"]
# bookDepth (2026-10-26 추가): 아카이브 원본은 스냅샷 하나가 구간별 여러 행(timestamp, percentage, depth, notional)이다.
# 레이크는 timestamp 로 중복을 지우므로 스냅샷 하나를 한 행으로 펼친다 — 정보 손실 없음.
#   {bid|ask}_qty_{N}bp = 현재가 기준 N bp 안에 쌓인 누적 호가 수량(BTC), {bid|ask}_usd_{N}bp = 같은 범위의 금액(USDT)
#   bid = percentage 음수(아래), ask = 양수(위). 20bp(±0.2%) 구간은 원본에 나중에 추가되어 그 전 날짜는 NaN.
BOOKDEPTH_BPS = (20, 100, 200, 300, 400, 500)
BOOKDEPTH_COLS = ["timestamp"] + [f"{side}_{v}_{bp}bp" for v in ("qty", "usd")
                                  for side in ("bid", "ask") for bp in BOOKDEPTH_BPS]


def _time_series(df):
    """cabt_drl CSV 는 timestamp(ms)와 datetime(ISO)을 동시에 갖는다. ISO 를 우선한다."""
    for c in ("datetime", "fundingTime", "date", "open_time", "timestamp", "ts"):
        if c in df.columns:
            s = df[c]
            if pd.api.types.is_numeric_dtype(s):
                unit = "ms" if s.iloc[0] > 1e11 else "s"
                t = pd.to_datetime(s, unit=unit, utc=True)
            else:
                t = pd.to_datetime(s, utc=True, format="mixed")
            return pd.DatetimeIndex(t).tz_localize(None)
    return None


def normalize(df, kind):
    t = _time_series(df)
    if t is None:
        return None
    if kind == "klines":
        out = pd.DataFrame({"timestamp": t})
        ren = {c: KLINE_MAP.get(c, c) for c in df.columns}
        d = df.rename(columns=ren)
        for c in KLINE_COLS[1:]:
            out[c] = pd.to_numeric(d[c], errors="coerce") if c in d.columns else float("nan")
        return out[KLINE_COLS]
    if kind == "funding":
        d = df.rename(columns={c: FUNDING_MAP.get(c, c) for c in df.columns})
        out = pd.DataFrame({"timestamp": t})
        for c in FUNDING_COLS[1:]:
            out[c] = pd.to_numeric(d[c], errors="coerce") if c in d.columns else float("nan")
        return out[FUNDING_COLS]
    if kind == "metrics":
        out = pd.DataFrame({"timestamp": t})
        for c in METRICS_COLS[1:]:
            out[c] = pd.to_numeric(df[c], errors="coerce") if c in df.columns else float("nan")
        return out[METRICS_COLS]
    if kind == "daily_qv":
        out = pd.DataFrame({"timestamp": t})
        out["quote_volume"] = pd.to_numeric(
            df["qv"] if "qv" in df.columns else df.iloc[:, 1], errors="coerce")
        return out[DAILY_QV_COLS]
    return None


def load(path, kind):
    ext = os.path.splitext(path)[1].lower()
    if ext == ".csv":
        df = pd.read_csv(path, encoding="utf-8-sig", low_memory=False)
    elif ext == ".parquet":
        df = pd.read_parquet(path)
    elif ext == ".pkl":
        df = pd.read_pickle(path)
        if not isinstance(df, pd.DataFrame):
            return None
    else:
        return None
    return normalize(df, kind)


# ── 파티션 단위 ──────────────────────────────────────────────────────────────
# 목표: 파일 하나가 대략 1~30MB. 너무 잘면 스캔이 느려지고, 너무 크면 구멍을
# 채울 때 전체 재작성이 되어 아무도 안 채우게 된다.
#   1m  -> 월별 (월 약 2.4MB)      1d -> 단일 파일 (전체 약 40KB)
#   bookDepth -> 월별 (30초 스냅샷, 하루 약 2,880행)
#   그 외 -> 연별
PARTITION_BY = {"1m": "M", "1d": "A"}


def partition_unit(kind, interval):
    if kind == "daily_qv":
        return "A"
    if kind == "bookDepth":
        return "M"
    if kind in ("funding", "metrics"):
        return "Y"
    return PARTITION_BY.get(interval, "Y")


def partition_key(ts, unit):
    if unit == "A":
        return "all"
    if unit == "M":
        return ts.strftime("%Y-%m")
    return ts.strftime("%Y")


def out_dir(kind, symbol, interval, market="um"):
    p = os.path.join(RAW_BY_MARKET[market], kind, f"symbol={symbol}")
    return os.path.join(p, f"interval={interval}") if kind == "klines" and interval else p


# ── 이관할 것 / 말 것 ────────────────────────────────────────────────────────
# 계산으로 만들어진 파생물은 옮기지 않는다 (AGENTS.md §10). 다만 REST 로 '수집된'
# 캐시 CSV 는 아카이브가 못 덮는 꼬리를 갖고 있으므로 소스로 포함한다.
SKIP_SUBSTR = ("48w_timeline", "cross_asset_timeline_4h", "test_df_hmm_cache",
               "trades_log", "/experiments/", "/sensitivity/", "/live/")
MIGRATE_KINDS = ("klines", "funding", "metrics", "daily_qv")


def collect_sources():
    files = CL.scan()
    groups, pit = defaultdict(list), []
    for f in files:
        rel = f["path"]
        if f["role"] == "PIT":
            pit.append(f)
            continue
        if f["kind"] not in MIGRATE_KINDS or not f["symbol"]:
            continue
        if any(s in "/" + rel for s in SKIP_SUBSTR):
            continue
        f["src_type"] = source_type(f["repo"], rel)
        f["abs"] = os.path.join(CL.REPOS[f["repo"]], rel.replace("/", os.sep))
        groups[(f["kind"], f["symbol"], f["interval"])].append(f)
    return groups, pit, files


def merge_group(kind, fs):
    """여러 소스를 timestamp 로 병합. 충돌 시 ARCHIVE 가 이긴다."""
    frames, used = [], []
    for f in sorted(fs, key=lambda x: (x["src_type"] != "ARCHIVE", x["path"])):
        try:
            d = load(f["abs"], kind)
        except Exception as e:
            print(f"    ! 읽기 실패 {f['repo']}:{f['path']} — {type(e).__name__}: {e}")
            continue
        if d is None or d.empty:
            continue
        d["_prio"] = 0 if f["src_type"] == "ARCHIVE" else 1
        d["_src"] = f"{f['repo']}:{f['path']}"
        frames.append(d)
        used.append(f)
    if not frames:
        return None, [], 0, 0
    df = pd.concat(frames, ignore_index=True)
    df = df.dropna(subset=["timestamp"]).sort_values(["timestamp", "_prio"], kind="mergesort")

    key = "close" if kind == "klines" else (
        "funding_rate" if kind == "funding" else (
            "quote_volume" if kind == "daily_qv" else "sum_open_interest"))
    dup = df.duplicated("timestamp", keep=False)
    conflicts = 0
    if dup.any() and key in df.columns:
        g = df[dup].groupby("timestamp")[key].nunique(dropna=False)
        conflicts = int((g > 1).sum())
    dropped = int(df.duplicated("timestamp", keep="first").sum())
    df = df.drop_duplicates("timestamp", keep="first").reset_index(drop=True)
    return df, used, dropped, conflicts


def write_partitions(df, kind, symbol, interval, dry):
    unit = partition_unit(kind, interval)
    d = out_dir(kind, symbol, interval)
    keys = df["timestamp"].map(lambda t: partition_key(t, unit))
    written = []
    for k, part in df.groupby(keys, sort=True):
        p = os.path.join(d, f"{k}.parquet")
        body = part.drop(columns=["_prio", "_src"], errors="ignore").reset_index(drop=True)
        if not dry:
            os.makedirs(d, exist_ok=True)
            body.to_parquet(p, index=False, compression="snappy")
        written.append((p, k, len(body), body["timestamp"].min(), body["timestamp"].max()))
    return written


def snapshot_date(f):
    """파일명에 날짜가 있으면 그것을, 없으면 수정 시각을 시점으로 삼는다."""
    import re
    m = re.search(r"(20\d{2}-\d{2}-\d{2})", os.path.basename(f["path"]))
    if m:
        return m.group(1)
    src = os.path.join(CL.REPOS[f["repo"]], f["path"].replace("/", os.sep))
    return datetime.fromtimestamp(os.path.getmtime(src), timezone.utc).strftime("%Y-%m-%d")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dry-run", action="store_true", help="계획만 출력하고 쓰지 않는다")
    ap.add_argument("--kinds", default="", help="쉼표 구분 (klines,funding,metrics,daily_qv)")
    ap.add_argument("--symbols", default="", help="쉼표 구분. 미지정 시 전부")
    args = ap.parse_args()
    kinds = {k.strip() for k in args.kinds.split(",") if k.strip()} or set(MIGRATE_KINDS)
    syms = {s.strip().upper() for s in args.symbols.split(",") if s.strip()}
    dry = args.dry_run

    print("원본 스캔 (읽기 전용)...")
    groups, pit, _ = collect_sources()
    todo = {k: v for k, v in groups.items()
            if k[0] in kinds and (not syms or k[1] in syms)}
    print(f"이관 대상: {len(todo)}개 그룹 / 소스 파일 {sum(len(v) for v in todo.values()):,}개")
    if dry:
        print("\n[DRY-RUN] 아무것도 쓰지 않는다.\n")

    prov, n_files, n_rows, n_conf, failed = [], 0, 0, 0, []
    for i, ((kind, sym, itv), fs) in enumerate(sorted(todo.items()), 1):
        df, used, dropped, conflicts = merge_group(kind, fs)
        if df is None or df.empty:
            failed.append((kind, sym, itv))
            continue
        parts = write_partitions(df, kind, sym, itv, dry)
        n_files += len(parts)
        n_rows += len(df)
        n_conf += conflicts
        if conflicts:
            print(f"  ⚠ {kind}/{sym}/{itv}: 소스 간 값 충돌 {conflicts}건 "
                  f"(ARCHIVE 우선 적용) — 소스 {len(used)}개")
        for p, k, n, a, b in parts:
            prov.append(dict(
                out_path=os.path.relpath(p, ROOT).replace("\\", "/"),
                kind=kind, symbol=sym, interval=itv, partition=k, rows=n,
                start=a.strftime("%Y-%m-%d %H:%M"), end=b.strftime("%Y-%m-%d %H:%M"),
                sources="; ".join(f"{u['repo']}:{u['path']}" for u in used),
                source_types="+".join(sorted({u["src_type"] for u in used})),
                dup_dropped=dropped, value_conflicts=conflicts,
                written_at=datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M")))
        if i % 100 == 0:
            print(f"  ... {i}/{len(todo)} 그룹", flush=True)

    # 시점 스냅샷은 변환 없이 날짜 폴더로 복사한다 (재현 불가 자료)
    n_snap = 0
    for f in pit:
        dt = snapshot_date(f)
        src = os.path.join(CL.REPOS[f["repo"]], f["path"].replace("/", os.sep))
        dst = os.path.join(SNAP, dt, f"{f['repo']}__{os.path.basename(f['path'])}")
        if not dry:
            os.makedirs(os.path.dirname(dst), exist_ok=True)
            shutil.copy2(src, dst)
        prov.append(dict(out_path=os.path.relpath(dst, ROOT).replace("\\", "/"),
                         kind="snapshot", symbol="", interval="", partition=dt, rows="",
                         start="", end="", sources=f"{f['repo']}:{f['path']}",
                         source_types="PIT", dup_dropped="", value_conflicts="",
                         written_at=datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M")))
        n_snap += 1

    if not dry:
        os.makedirs(os.path.dirname(MANIFEST), exist_ok=True)
        with open(MANIFEST, "w", newline="", encoding="utf-8-sig") as f:
            w = csv.DictWriter(f, fieldnames=list(prov[0].keys()))
            w.writeheader()
            w.writerows(prov)

    size = sum(os.path.getsize(os.path.join(dp, fn))
               for dp, _, fns in os.walk(LAKE) for fn in fns) / 1e9 if os.path.isdir(LAKE) else 0
    print(f"\n{'[DRY-RUN] ' if dry else ''}이관 결과")
    print(f"  그룹 {len(todo):,}  ->  파티션 파일 {n_files:,}개, {n_rows:,}행")
    print(f"  시점 스냅샷 {n_snap}개")
    print(f"  소스 간 값 충돌 {n_conf}건 (ARCHIVE 우선 적용)")
    if failed:
        print(f"  읽기 실패 {len(failed)}건: {failed[:5]}")
    if not dry:
        print(f"  datalake/ 용량 {size:.2f} GB")
        print(f"  출처 대장 {os.path.relpath(MANIFEST, ROOT)} ({len(prov):,}행)")


if __name__ == "__main__":
    main()
