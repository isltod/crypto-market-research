/**
 * datalake 조회 서비스 — DuckDB 로 parquet 을 직접 읽는다.
 *
 * 원칙 (AGENTS.md §5·§6):
 *   - 종목별 가장 고해상도 파티션 하나만 원천으로 쓴다. 성긴 해상도는 전부 여기서 리샘플한다.
 *     (BTCUSDT 는 1m, 메이저는 5m, 유니버스는 15m, 그 외 1d)
 *   - 이유: 같은 종목의 1h 파티션(REST 수집본)과 1m→1h 리샘플이 3개 봉에서 다르다.
 *     원천을 하나로 고정해야 화면마다 다른 값이 보이는 일이 없다.
 */
const path = require('path');
const fs = require('fs');
const duckdb = require('duckdb');
const { DATALAKE_ROOT, MAX_CANDLES, DEFAULT_LIMIT } = require('../config/constants');

const KLINES_ROOT = path.join(DATALAKE_ROOT, 'raw', 'binance_um', 'klines');
const INTERVAL_MINUTES = { '1m': 1, '5m': 5, '15m': 15, '30m': 30, '1h': 60, '4h': 240, '1d': 1440 };
const DUCK_INTERVAL = {
  '1m': '1 minute', '5m': '5 minutes', '15m': '15 minutes', '30m': '30 minutes',
  '1h': '1 hour', '4h': '4 hours', '1d': '1 day',
};

const db = new duckdb.Database(':memory:');

function query(sql, params = []) {
  return new Promise((resolve, reject) => {
    db.all(sql, ...params, (err, rows) => (err ? reject(err) : resolve(rows)));
  });
}

/** DuckDB 의 BigInt 를 JSON 직렬화 가능한 Number 로 */
function plain(row) {
  const out = {};
  for (const [k, v] of Object.entries(row)) {
    out[k] = typeof v === 'bigint' ? Number(v) : v;
  }
  return out;
}

/** datalake 에 있는 종목과 각 종목의 원천 해상도 목록 (디렉터리 구조에서 읽는다) */
function listSymbols() {
  if (!fs.existsSync(KLINES_ROOT)) return [];
  const symbols = [];
  for (const dir of fs.readdirSync(KLINES_ROOT)) {
    if (!dir.startsWith('symbol=')) continue;
    const symbol = dir.slice('symbol='.length);
    const intervals = fs.readdirSync(path.join(KLINES_ROOT, dir))
      .filter((d) => d.startsWith('interval='))
      .map((d) => d.slice('interval='.length))
      .filter((i) => i in INTERVAL_MINUTES)
      .sort((a, b) => INTERVAL_MINUTES[a] - INTERVAL_MINUTES[b]);
    if (intervals.length) symbols.push({ symbol, native: intervals[0], intervals });
  }
  return symbols.sort((a, b) => a.symbol.localeCompare(b.symbol));
}

function sourceGlob(symbol, native) {
  // DuckDB 는 Windows 에서도 슬래시 경로를 받는다
  return path.join(KLINES_ROOT, `symbol=${symbol}`, `interval=${native}`, '*.parquet').replace(/\\/g, '/');
}

/** 종목의 보유 구간 */
async function getRange(symbol) {
  const entry = listSymbols().find((s) => s.symbol === symbol);
  if (!entry) return null;
  const [row] = await query(
    `SELECT min(timestamp) AS start, max(timestamp) AS "end", count(*) AS rows
       FROM read_parquet('${sourceGlob(symbol, entry.native)}')`
  );
  return { symbol, native: entry.native, ...plain(row) };
}

/**
 * 캔들 조회 — 원천 해상도에서 요청 해상도로 리샘플. 양방향 페이징.
 *
 *   dir=back    (기본) `end` 이전의 최근 limit 봉. 왼쪽 스크롤 · 최신으로 점프
 *   dir=forward         `start` 이후의 처음 limit 봉. 오른쪽 스크롤 · 처음으로 점프
 *
 * 클라이언트는 보이는 범위 주변만 버퍼에 유지하고(창 방식), 양쪽 끝에서 이 API 로
 * 이어 받는다. `start`/`end` 는 요청 범위의 바닥·천장이다.
 *
 * @returns {{ candles: Array, meta: Object }}
 */
async function getKlines({ symbol, interval, start, end, limit, dir = 'back' }) {
  const entry = listSymbols().find((s) => s.symbol === symbol);
  if (!entry) throw new Error(`datalake 에 없는 종목: ${symbol}`);
  if (!(interval in DUCK_INTERVAL)) throw new Error(`지원하지 않는 해상도: ${interval}`);
  if (INTERVAL_MINUTES[interval] < INTERVAL_MINUTES[entry.native]) {
    throw new Error(`${symbol} 의 원천 해상도는 ${entry.native} 이다. ${interval} 은 만들 수 없다.`);
  }
  const n = Math.min(Math.max(Number(limit) || DEFAULT_LIMIT, 1), MAX_CANDLES);

  const glob = sourceGlob(symbol, entry.native);
  const bucket = `time_bucket(INTERVAL '${DUCK_INTERVAL[interval]}', timestamp)`;
  const order = dir === 'forward' ? 'ASC' : 'DESC';
  const select = `
    SELECT epoch(${bucket})::BIGINT       AS time,
           first(open  ORDER BY timestamp) AS open,
           max(high)                        AS high,
           min(low)                         AS low,
           last(close  ORDER BY timestamp)  AS close,
           sum(volume)                      AS volume,
           sum(quote_volume)                AS quote_volume,
           sum(trades)                      AS trades,
           count(*)                         AS bars
      FROM read_parquet('${glob}')`;

  async function run(startTs, endTs) {
    const where = [];
    const params = [];
    if (startTs) { where.push('timestamp >= ?::TIMESTAMP'); params.push(startTs); }
    if (endTs) { where.push('timestamp < ?::TIMESTAMP'); params.push(endTs); }
    const whereSql = where.length ? `WHERE ${where.join(' AND ')}` : '';
    // n+1 봉을 받아 하나 더 있으면 has_more
    return query(`${select} ${whereSql} GROUP BY 1 ORDER BY 1 ${order} LIMIT ${n + 1}`, params);
  }

  // 빠른 경로: 요청 봉 수의 2배 폭만 스캔한다. 매번 전 구간(수년)을 훑어 LIMIT 를 고르면
  // 1분봉에서 페이지당 700ms 가 걸린다. 결손·거래중단으로 그 폭 안에 n+1 봉이 안 차면
  // 정확성을 위해 전 구간으로 다시 조회한다.
  const spanMs = (n + 1) * INTERVAL_MINUTES[interval] * 60 * 1000 * 2;
  let rows = null;
  if (dir === 'back' && end) {
    const narrowStart = new Date(new Date(end).getTime() - spanMs).toISOString();
    const lo = start && new Date(start) > new Date(narrowStart) ? start : narrowStart;
    rows = await run(lo, end);
    if (rows.length <= n && lo !== start) rows = null;        // 폭 안에 안 참 → 전 구간
  } else if (dir === 'forward' && start) {
    const narrowEnd = new Date(new Date(start).getTime() + spanMs).toISOString();
    const hi = end && new Date(end) < new Date(narrowEnd) ? end : narrowEnd;
    rows = await run(start, hi);
    if (rows.length <= n && hi !== end) rows = null;
  }
  if (rows === null) rows = await run(start, end);

  const hasMore = rows.length > n;
  const page = (hasMore ? rows.slice(0, n) : rows).map(plain);
  const candles = dir === 'forward' ? page : page.reverse();

  return {
    candles,
    meta: {
      symbol, interval, native: entry.native,
      resampled: interval !== entry.native,
      count: candles.length,
      start: candles.length ? candles[0].time : null,
      end: candles.length ? candles[candles.length - 1].time : null,
      has_more: hasMore,
      dir,
      limit: n,
    },
  };
}

module.exports = { listSymbols, getRange, getKlines, INTERVAL_MINUTES };
