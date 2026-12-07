# -*- coding: utf-8 -*-
"""
멱등 아카이브 수집기
====================
`data.binance.vision` 에서 **빠진 구간만** 받아 `datalake/` 에 채운다 (AGENTS.md §7).

기존 수집기와 다른 점
---------------------
    if output_file.exists(): return      # 금지. 파일이 한 번 생기면 영영 안 자란다.

대신 레이크의 보유 구간을 읽고 [start, end) 와의 **차집합**만 받는다.
몇 번을 돌려도 결과가 같다. 이미 있으면 조용히 건너뛴다.

수집 단위와 파티션 단위는 다르다:
    klines    : 월별 zip (진행 중인 달은 일별 zip) -> 1m 은 월별 파티션, 그 외 연별
    metrics   : 일별 zip 만 존재                   -> 연별 파티션
    funding   : 월별 zip 만 존재                   -> 연별 파티션
    bookDepth : 일별 zip 만 존재 (2023-01-01~)     -> 월별 파티션, 스냅샷 하나를 한 행으로 펼쳐 저장

사용법:
    python platform/data/fetch_archive.py --symbol BTCUSDT --kind klines --interval 1m \
                                  --start 2021-01-01 --end 2022-01-01
    python platform/data/fetch_archive.py --symbol BTCUSDT --kind metrics --start 2021-01-01 --end 2022-01-01
    python platform/data/fetch_archive.py ... --dry-run
"""

import argparse
import csv
import glob
import io
import os
import sys
import zipfile
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8")

import pandas as pd
import requests

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import coverage_ledger as CL          # noqa: E402
import migrate_to_datalake as MIG     # noqa: E402

VISION_BY_MARKET = {"um": "https://data.binance.vision/data/futures/um",
                    "spot": "https://data.binance.vision/data/spot"}
VISION = VISION_BY_MARKET["um"]
ROOT = MIG.ROOT

# 아카이브 원본 컬럼. 헤더가 없는 파일이 있으므로 이름을 미리 알고 있어야 한다.
# (2021 klines 는 헤더 없음, 2021 metrics 는 헤더 있음 — 실측 확인)
KLINE_RAW = ["open_time", "open", "high", "low", "close", "volume", "close_time",
             "quote_volume", "count", "taker_buy_volume", "taker_buy_quote_volume", "ignore"]
FUNDING_RAW = ["calc_time", "funding_interval_hours", "last_funding_rate"]
DAILY_ONLY = ("metrics", "bookDepth")   # 아카이브에 일별 zip 만 있는 종류


def _get(url, retries=4):
    for i in range(retries):
        try:
            r = requests.get(url, timeout=120)
            if r.status_code == 404:
                return None
            r.raise_for_status()
            return r.content
        except Exception:
            if i == retries - 1:
                raise
    return None


def _unzip_csv(content, names=None):
    z = zipfile.ZipFile(io.BytesIO(content))
    raw = z.open(z.namelist()[0]).read().decode("utf-8", "ignore")
    first = raw.split("\n", 1)[0]
    head = first.split(",")[0].strip().replace(".", "").replace("-", "")
    if not head.isdigit():
        return pd.read_csv(io.StringIO(raw))
    return pd.read_csv(io.StringIO(raw), header=None, names=names)


def to_lake(df, kind):
    """아카이브 원본 -> 레이크 정규 스키마 (AGENTS.md §6)"""
    if kind == "klines":
        t = pd.to_numeric(df["open_time"])
        t = t.where(t < 10**14, t // 1000)          # 현물 아카이브는 2025-01 부터 마이크로초 (밀리초는 ~1.8e12)
        out = pd.DataFrame({"timestamp": pd.to_datetime(t, unit="ms")})
        pairs = [("open", "open"), ("high", "high"), ("low", "low"), ("close", "close"),
                 ("volume", "volume"), ("quote_volume", "quote_volume"), ("count", "trades"),
                 ("taker_buy_volume", "taker_buy_volume"),
                 ("taker_buy_quote_volume", "taker_buy_quote_volume")]
        for src, dst in pairs:
            out[dst] = pd.to_numeric(df[src], errors="coerce")
        return out[MIG.KLINE_COLS]
    if kind == "metrics":
        out = pd.DataFrame({"timestamp": pd.to_datetime(df["create_time"])})
        for c in MIG.METRICS_COLS[1:]:
            out[c] = pd.to_numeric(df[c], errors="coerce") if c in df.columns else float("nan")
        return out[MIG.METRICS_COLS]
    if kind == "funding":
        out = pd.DataFrame({"timestamp": pd.to_datetime(pd.to_numeric(df["calc_time"]), unit="ms")})
        out["funding_rate"] = pd.to_numeric(df["last_funding_rate"], errors="coerce")
        out["mark_price"] = float("nan")
        out["interval_h"] = pd.to_numeric(df["funding_interval_hours"], errors="coerce")
        return out[MIG.FUNDING_COLS]
    if kind == "bookDepth":
        # (timestamp, percentage, depth, notional) 긴 형태 → 스냅샷 하나 = 한 행 (MIG.BOOKDEPTH_COLS)
        pct = pd.to_numeric(df["percentage"], errors="coerce")
        bp = (pct.abs() * 100).round().astype("Int64")
        side = pd.Series(["bid" if p < 0 else "ask" for p in pct], index=df.index)
        d = pd.DataFrame({"timestamp": pd.to_datetime(df["timestamp"]), "side": side, "bp": bp,
                          "qty": pd.to_numeric(df["depth"], errors="coerce"),
                          "usd": pd.to_numeric(df["notional"], errors="coerce")})
        d = d[d.bp.isin(MIG.BOOKDEPTH_BPS)]
        w = d.pivot_table(index="timestamp", columns=["side", "bp"], values=["qty", "usd"], aggfunc="last")
        w.columns = [f"{s}_{v}_{b}bp" for v, s, b in w.columns]
        return w.reset_index().reindex(columns=MIG.BOOKDEPTH_COLS)
    raise ValueError(kind)


def held_by_period(kind, symbol, interval, market="um"):
    """레이크가 이미 갖고 있는 구간을 (연-월) -> 행수 로 집계한다."""
    d = MIG.out_dir(kind, symbol, interval, market)
    counts = {}
    for f in sorted(glob.glob(os.path.join(d, "*.parquet"))):
        try:
            s = pd.read_parquet(f, columns=["timestamp"])["timestamp"]
        except Exception:
            continue
        for k, n in s.dt.to_period("M").value_counts().items():
            counts[str(k)] = counts.get(str(k), 0) + int(n)
    return counts


def held_days(kind, symbol, interval, market="um"):
    """레이크가 이미 갖고 있는 날짜 -> 행수."""
    d = MIG.out_dir(kind, symbol, interval, market)
    counts = {}
    for f in sorted(glob.glob(os.path.join(d, "*.parquet"))):
        s = pd.read_parquet(f, columns=["timestamp"])["timestamp"]
        for k, n in s.dt.strftime("%Y-%m-%d").value_counts().items():
            counts[k] = counts.get(k, 0) + int(n)
    return counts


def missing_days_whole_file(kind, symbol, interval, start, end, market="um"):
    """bookDepth: 일별 파일 하나를 통째로 받으므로 '그날 행이 하나라도 있으면 받은 것' 이다.

    아카이브의 일별 파일 자체가 스냅샷 수가 들쑥날쑥하다 (2,880 기대인데 2개뿐인 날도 있다 — 2024-06-12).
    행 수 98% 규칙을 쓰면 그런 날이 낀 달을 매번 통째로 다시 받는다 (2026-10-26 실측: 다시 돌리면 509일).
    """
    have = held_days(kind, symbol, interval, market)
    today = pd.Timestamp(datetime.now(timezone.utc).date())
    days = pd.date_range(pd.Timestamp(start).normalize(), min(pd.Timestamp(end), today + pd.Timedelta(days=1)),
                         freq="D", inclusive="left")
    return [("daily", d.strftime("%Y-%m-%d")) for d in days if have.get(d.strftime("%Y-%m-%d"), 0) == 0]


def missing_units(kind, symbol, interval, start, end, held, completeness=0.98, force_daily=False):
    """[start, end) 에서 아직 없는 수집 단위를 나열한다.

    한 달이 기대 봉 수의 98% 이상이면 보유로 본다 — 거래소 점검 등으로 몇 봉이
    비는 것은 정상이며, 그것 때문에 매번 재수집하면 멱등성이 깨진다.
    """
    key = kind if kind in ("metrics", "funding", "bookDepth") else interval
    bpd = CL.BARS_PER_DAY.get(key, 24)
    units = []
    cur = pd.Timestamp(start).to_period("M")
    last = (pd.Timestamp(end) - pd.Timedelta(seconds=1)).to_period("M")
    today = pd.Timestamp(datetime.now(timezone.utc).date())
    this_month = today.to_period("M")
    while cur <= last:
        expected = cur.days_in_month * bpd
        if held.get(str(cur), 0) < expected * completeness:
            if kind in DAILY_ONLY or cur >= this_month or force_daily:
                # 일별 파일로만 존재하거나(metrics · bookDepth), 아직 진행 중인 달
                d0 = max(pd.Timestamp(start), cur.start_time).normalize()
                d1 = min(pd.Timestamp(end), cur.end_time, today).normalize()
                for d in pd.date_range(d0, d1, freq="D"):
                    if d < pd.Timestamp(end):
                        units.append(("daily", d.strftime("%Y-%m-%d")))
            else:
                units.append(("monthly", str(cur)))
        cur += 1
    return units


def build_url(kind, symbol, interval, scope, period, market="um"):
    if kind == "klines":
        base = VISION_BY_MARKET[market]
        return f"{base}/{scope}/klines/{symbol}/{interval}/{symbol}-{interval}-{period}.zip"
    if market != "um":
        raise ValueError(f"{kind} 는 um 시장에만 있다")
    if kind == "metrics":
        return f"{VISION}/daily/metrics/{symbol}/{symbol}-metrics-{period}.zip"
    if kind == "funding":
        return f"{VISION}/monthly/fundingRate/{symbol}/{symbol}-fundingRate-{period}.zip"
    if kind == "bookDepth":
        # 월별 경로는 없다 (404). 2026-09-10 원장이 월별만 보고 'IMPOSSIBLE' 로 잘못 적었던 원인.
        return f"{VISION}/daily/bookDepth/{symbol}/{symbol}-bookDepth-{period}.zip"
    raise ValueError(kind)


def fetch(symbol, kind, interval, start, end, dry=False, workers=8, quiet=False,
          force_daily=False, market="um"):
    """force_daily: 월별 파일이 특정 날짜를 누락한 경우가 있다(MINAUSDT 2023-02 실측).
    그럴 때 일별 파일로 내려가면 채워지는 날이 있다."""
    held = held_by_period(kind, symbol, interval, market)
    if kind == "bookDepth":
        units = missing_days_whole_file(kind, symbol, interval, start, end, market)
    else:
        units = missing_units(kind, symbol, interval, start, end, held, force_daily=force_daily)
    if not quiet:
        label = interval if interval else "-"
        print(f"[{kind}/{symbol}/{label}] {start} ~ {end}")
        print(f"  레이크 보유 {sum(held.values()):,}행 / 받을 단위 {len(units)}개")
    if not units:
        if not quiet:
            print("  -> 빠진 구간 없음. 아무것도 하지 않는다.")
        return None, 0, 0
    if dry:
        if not quiet:
            preview = ", ".join(p for _, p in units[:3])
            more = " ..." if len(units) > 3 else ""
            print(f"  [DRY-RUN] {preview}{more}")
        return None, len(units), 0

    names = KLINE_RAW if kind == "klines" else (FUNDING_RAW if kind == "funding" else None)

    def one(u):
        scope, period = u
        content = _get(build_url(kind, symbol, interval, scope, period, market))
        if content is None:
            return period, None
        return period, to_lake(_unzip_csv(content, names), kind)

    frames, absent = [], []
    with ThreadPoolExecutor(max_workers=workers) as ex:
        for i, (period, df) in enumerate(ex.map(one, units), 1):
            if df is None:
                absent.append(period)
            else:
                frames.append(df)
            if i % 50 == 0 and not quiet:
                print(f"  ... {i}/{len(units)} 다운로드", flush=True)
    if absent and not quiet:
        tail = " ..." if len(absent) > 5 else ""
        print(f"  ! 아카이브에 없음 {len(absent)}건: {absent[:5]}{tail}")
    if not frames:
        return None, len(units), len(absent)
    new = pd.concat(frames, ignore_index=True)
    if not quiet:
        print(f"  받은 행 {len(new):,}  ({new.timestamp.min()} ~ {new.timestamp.max()})")
    return new, len(units), len(absent)


def merge_into_lake(new, kind, symbol, interval, market="um"):
    """기존 파티션과 병합해 다시 쓴다. 기존 값이 우선 — 받은 것으로 덮어쓰지 않는다."""
    unit = MIG.partition_unit(kind, interval)
    d = MIG.out_dir(kind, symbol, interval, market)
    os.makedirs(d, exist_ok=True)
    new = new.dropna(subset=["timestamp"])
    keys = new["timestamp"].map(lambda t: MIG.partition_key(t, unit))
    touched, added = [], 0
    for k, part in new.groupby(keys, sort=True):
        p = os.path.join(d, f"{k}.parquet")
        before = 0
        if os.path.exists(p):
            old = pd.read_parquet(p)
            before = len(old)
            part = pd.concat([old, part], ignore_index=True)
        part = part.sort_values("timestamp", kind="mergesort")
        part = part.drop_duplicates("timestamp", keep="first").reset_index(drop=True)
        part.to_parquet(p, index=False, compression="snappy")
        added += len(part) - before
        touched.append((p, k, before, len(part)))
    return touched, added


def append_provenance(touched, kind, symbol, interval, market="um"):
    mp = os.path.join(ROOT, "manifests", "datalake_provenance.csv")
    if not os.path.exists(mp) or not touched:
        return 0
    now = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M")
    rows = []
    for p, k, before, after in touched:
        rows.append(dict(out_path=os.path.relpath(p, ROOT).replace("\\", "/"), kind=kind,
                         symbol=symbol, interval=interval, partition=k, rows=after,
                         start="", end="", sources=f"archive:{VISION_BY_MARKET[market]}", source_types="ARCHIVE",
                         dup_dropped="", value_conflicts="", written_at=now))
    with open(mp, "a", newline="", encoding="utf-8-sig") as f:
        csv.DictWriter(f, fieldnames=list(rows[0].keys())).writerows(rows)
    return len(rows)


def run_one(symbol, kind, interval, start, end, dry, workers, quiet=False):
    new, n_units, n_absent = fetch(symbol, kind, interval, start, end,
                                   dry=dry, workers=workers, quiet=quiet)
    if dry:
        return n_units, 0, 0          # dry 에서는 '받을 단위 수' 를 돌려준다
    if new is None:
        return 0, 0, n_absent
    touched, added = merge_into_lake(new, kind, symbol, interval)
    n = append_provenance(touched, kind, symbol, interval)
    return len(touched), added, n_absent


def from_ledger(dry, workers):
    """원장에서 TARGET/PARTIAL·EMPTY 인 시리즈를 전부 채운다.

    원장의 want_start/want_end 는 종목의 상장·폐지 시점이 이미 반영된 값이므로
    (AGENTS.md §8) 그대로 쓰면 채울 수 없는 구간을 긁지 않는다.
    """
    lp = os.path.join(ROOT, "manifests", "coverage_ledger.csv")
    led = pd.read_csv(lp)
    todo = led[(led.tier_role == "TARGET")
               & (led.status.isin(["PARTIAL", "EMPTY"]))
               & (led.kind.isin(list(ARCHIVE_KINDS)))].copy()
    todo = todo.sort_values(["kind", "interval", "symbol"], na_position="first")
    print(f"원장 기준 대상 {len(todo)}개 시리즈\n")

    tot_parts = tot_rows = tot_absent = 0
    failed = []
    for i, (_, r) in enumerate(todo.iterrows(), 1):
        itv = "" if pd.isna(r.interval) else str(r.interval)
        if r.kind != "klines":
            itv = "5m" if r.kind == "metrics" else ""
        start = str(r.want_start)
        end = (pd.Timestamp(r.want_end) + pd.Timedelta(days=1)).strftime("%Y-%m-%d")
        head = f"[{i}/{len(todo)}] {r.kind}/{r.symbol}/{itv or '-'}"
        try:
            parts, rows, absent = run_one(r.symbol, r.kind, itv, start, end,
                                          dry, workers, quiet=True)
        except Exception as e:
            failed.append((r.kind, r.symbol, itv, f"{type(e).__name__}: {e}"))
            print(f"{head}  ! 실패 — {type(e).__name__}: {e}", flush=True)
            continue
        tot_parts += parts
        tot_rows += rows
        tot_absent += absent
        if dry:
            note = f"받을 단위 {parts}개" if parts else "빠진 구간 없음"
        else:
            note = f"+{rows:,}행 / 파티션 {parts}개" if rows else "변화 없음"
        extra = f" / 아카이브 없음 {absent}" if absent else ""
        print(f"{head}  {note}{extra}", flush=True)

    print(f"\n{'[DRY-RUN] ' if dry else ''}일괄 수집 완료")
    print(f"  시리즈 {len(todo)}  ->  파티션 {tot_parts:,}개 갱신, 순증 {tot_rows:,}행")
    print(f"  아카이브에 없어 건너뛴 단위 {tot_absent:,}개")
    if failed:
        print(f"  실패 {len(failed)}건:")
        for f in failed[:10]:
            print(f"    {f}")


ABSENT_CSV = os.path.join(ROOT, "manifests", "archive_absent.csv")
ABSENT_FIELDS = ["kind", "symbol", "interval", "start", "end", "units_checked", "verified_at", "note"]
ARCHIVE_KINDS = ("klines", "metrics", "funding", "bookDepth")   # data.binance.vision 이 제공하는 종류


def load_absent_rows():
    if not os.path.exists(ABSENT_CSV):
        return []
    with open(ABSENT_CSV, newline="", encoding="utf-8-sig") as f:
        return [dict(r) for r in csv.DictReader(f)]


def merge_absent(existing, new_rows):
    """새 확인 결과를 기존 기록에 **더한다**. 덮어쓰지 않는다.

    이 파일은 누적 원장이다. 매 실행은 '지금 원장에 남은 결손' 만 확인하므로
    이전에 확인해 둔 구간은 이번 결과에 없다 — 덮어쓰면 그 기록이 사라지고
    다음 원장 생성에서 전부 '채워야 할 구멍' 으로 되살아난다 (2026-09-19 실측).

    같은 (kind, symbol, interval) 에서 새 구간이 기존 구간 끝에 바로 이어지면
    (천장이 앞으로 밀려 TAIL 이 늘어난 경우) 한 행으로 연장한다. 그 외는 행을 추가한다.
    이미 기존 구간 안에 들어 있는 것은 확인일만 갱신한다.
    """
    merged = [dict(r) for r in existing]
    n_ext = n_new = 0
    for r in new_rows:
        key = (r["kind"], r["symbol"], r["interval"])
        hit = None
        for m in merged:
            if (m["kind"], m["symbol"], m.get("interval") or "") != key:
                continue
            if m["start"] <= r["start"] and r["end"] <= m["end"]:
                m["verified_at"] = r["verified_at"]
                hit = m
                break
            if m["end"] == r["start"]:
                m["end"] = r["end"]
                m["units_checked"] = str(int(m["units_checked"]) + int(r["units_checked"]))
                m["verified_at"] = r["verified_at"]
                n_ext += 1
                hit = m
                break
        if hit is None:
            merged.append({k: str(r.get(k, "")) for k in ABSENT_FIELDS})
            n_new += 1
    merged.sort(key=lambda m: (m["kind"], m["symbol"], m.get("interval") or "", m["start"]))
    return merged, n_ext, n_new


def verify_absent(workers=16):
    """원장에 남은 결손 구간이 '아카이브에 실제로 없는지' 확인해 기록한다.

    수집을 끝내고도 남은 구간은 두 가지 중 하나다 — 수집기 결함이거나,
    아카이브가 원래 갖고 있지 않거나. 후자를 기록해두지 않으면 이후 모든
    에이전트가 같은 구간을 영원히 다시 긁는다 (AGENTS.md §1 의 IMPOSSIBLE).
    """
    led = pd.read_csv(os.path.join(ROOT, "manifests", "coverage_ledger.csv"))
    todo = led[(led.tier_role == "TARGET") & (led.status == "PARTIAL")]
    # 아카이브가 제공하지 않는 종류(daily_qv 등)는 404 가 '없음' 의 증거가 아니다.
    # 기록하면 REST 로 채울 수 있는 것을 '취득 불가' 로 포기하게 된다.
    for _, r in todo[~todo.kind.isin(ARCHIVE_KINDS)].iterrows():
        print(f"  - {r.kind}/{r.symbol}: 아카이브 대상 아님. 확인하지 않는다")
    todo = todo[todo.kind.isin(ARCHIVE_KINDS)]
    print(f"확인할 결손 시리즈 {len(todo)}개\n")

    checks, meta = [], []
    for _, r in todo.iterrows():
        itv = "" if pd.isna(r.interval) else str(r.interval)
        if r.kind == "metrics":
            itv = "5m"
        elif r.kind in ("funding", "bookDepth"):
            itv = ""
        for part in str(r.gaps).split(" | "):
            try:
                a, b = [pd.Timestamp(x) for x in part.split("~")]
            except ValueError:
                continue
            units = []
            if r.kind in DAILY_ONLY or (b - a).days <= 40:
                for d in pd.date_range(a.normalize(), (b - pd.Timedelta(days=1)).normalize()):
                    units.append(("daily", d.strftime("%Y-%m-%d")))
            else:
                cur, last = a.to_period("M"), (b - pd.Timedelta(days=1)).to_period("M")
                while cur <= last:
                    units.append(("monthly", str(cur)))
                    cur += 1
            # 부분 보유 월을 '월별 단위'로 조회하면 200 이 나오지만, 그 200 은
            # 이미 갖고 있는 데이터일 뿐 결손 구간이 취득 가능하다는 뜻이 아니다.
            # 월별 단위에만 이 제외를 적용한다 (일별 단위는 그날 자체를 묻는 것이므로 유효).
            held = held_by_period(r.kind, r.symbol, itv)
            units = [(sc, pe) for sc, pe in units
                     if sc != "monthly" or held.get(pe[:7], 0) == 0][:400]
            meta.append((r.kind, r.symbol, itv, a, b, len(checks), len(units)))
            checks.extend((r.kind, r.symbol, itv, s, p) for s, p in units)

    def probe(c):
        kind, sym, itv, scope, period = c
        try:
            return requests.head(build_url(kind, sym, itv, scope, period), timeout=25).status_code
        except Exception:
            return None

    print(f"아카이브 조회 {len(checks)}건...")
    codes = []
    with ThreadPoolExecutor(max_workers=workers) as ex:
        for i, code in enumerate(ex.map(probe, checks), 1):
            codes.append(code)
            if i % 200 == 0:
                print(f"  ... {i}/{len(checks)}", flush=True)

    rows, now = [], datetime.now(timezone.utc).strftime("%Y-%m-%d")
    for kind, sym, itv, a, b, off, n in meta:
        seg = codes[off:off + n]
        if not seg:
            continue                      # 확인할 단위가 없다 = 판정 불가. 조용히 넘어간다.
        present = sum(1 for c in seg if c == 200)
        if present == 0:
            rows.append(dict(kind=kind, symbol=sym, interval=itv,
                             start=a.strftime("%Y-%m-%d"), end=b.strftime("%Y-%m-%d"),
                             units_checked=len(seg), verified_at=now,
                             note="아카이브 전 단위 404 — 취득 불가"))
        else:
            print(f"  ! {kind}/{sym}/{itv} {a:%Y-%m-%d}~{b:%Y-%m-%d}: "
                  f"{present}/{len(seg)} 단위가 존재한다. 수집기로 재시도 대상")
    merged, n_ext, n_new = merge_absent(load_absent_rows(), rows)
    if rows:
        with open(ABSENT_CSV, "w", newline="", encoding="utf-8-sig") as f:
            w = csv.DictWriter(f, fieldnames=ABSENT_FIELDS)
            w.writeheader()
            w.writerows(merged)
    print(f"\n확인 불가(IMPOSSIBLE) 구간 {len(rows)}개 (기존 연장 {n_ext} · 신규 {n_new}) — "
          f"{os.path.relpath(ABSENT_CSV, ROOT)} 총 {len(merged)}행.")
    print("원장을 다시 생성하면 '채워야 할 구멍' 에서 제외된다.")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--from-ledger", action="store_true",
                    help="원장의 결손 시리즈를 전부 채운다 (--symbol 등 불필요)")
    ap.add_argument("--verify-absent", action="store_true",
                    help="남은 결손이 아카이브에 실제로 없는지 확인해 기록한다")
    ap.add_argument("--symbol")
    ap.add_argument("--kind", choices=["klines", "metrics", "funding", "bookDepth"])
    ap.add_argument("--interval", default="")
    ap.add_argument("--start")
    ap.add_argument("--end", help="배타적 상한 (예: 2022-01-01)")
    ap.add_argument("--workers", type=int, default=12)
    ap.add_argument("--daily", action="store_true",
                    help="월별 대신 일별 파일로 받는다 (월별이 일부 날짜를 누락한 경우)")
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--market", choices=["um", "spot"], default="um",
                    help="um=USDT-M 무기한(기본, raw/binance_um), spot=현물(raw/binance_spot, klines 만)")
    a = ap.parse_args()
    if a.market == "spot" and a.kind and a.kind != "klines":
        ap.error("--market spot 은 --kind klines 만 지원한다")

    if a.verify_absent:
        verify_absent(a.workers)
        return
    if a.from_ledger:
        from_ledger(a.dry_run, a.workers)
        return

    for req in ("symbol", "kind", "start", "end"):
        if not getattr(a, req):
            ap.error(f"--{req} 가 필요하다 (또는 --from-ledger 사용)")
    if a.kind == "klines" and not a.interval:
        ap.error("--kind klines 는 --interval 이 필요하다")
    itv = a.interval if a.kind == "klines" else ("5m" if a.kind == "metrics" else "")

    new, _, _ = fetch(a.symbol, a.kind, itv, a.start, a.end, dry=a.dry_run,
                      workers=a.workers, force_daily=a.daily, market=a.market)
    if new is None or a.dry_run:
        return
    touched, added = merge_into_lake(new, a.kind, a.symbol, itv, a.market)
    print(f"  파티션 {len(touched)}개 갱신, 순증 {added:,}행")
    for p, k, before, after in sorted(touched)[:14]:
        print(f"    {k}.parquet  {before:>9,} -> {after:>9,}  (+{after - before:,})")
    if len(touched) > 14:
        print(f"    ... 외 {len(touched) - 14}개")
    n = append_provenance(touched, a.kind, a.symbol, itv, a.market)
    if n:
        print(f"  출처 대장에 {n}행 추가")


if __name__ == "__main__":
    main()
