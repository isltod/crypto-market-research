/**
 * artifacts 조회 서비스 — 실험 산출물(architecture.md §7-2 규약)을 읽는다.
 *
 *   artifacts/{strategy}/{run_id}/
 *   ├── meta.json      전략, 파라미터, data_as_of, git_sha, 기간
 *   ├── trades.csv     entry_time, exit_time, side, entry, exit, pnl, exit_reason
 *   ├── markers.csv    time, type(signal|regime_change), label
 *   ├── bands.csv      time, upper, mid, lower                (선택)
 *   └── equity.csv     time, equity, drawdown
 *
 * CSV 는 DuckDB read_csv 로 읽는다 (§9 미결 → 결정, 2026-09-14). 캔들과 조회 경로가 하나이고,
 * run 이 커지면 시간 범위 필터를 같은 방식으로 붙일 수 있다.
 * 시각은 전부 UTC epoch 초로 바꿔 보낸다. 규약의 time 은 **봉 시가 시각**이며 체결은 그 봉 종가다 —
 * 표시 위치의 스냅은 클라이언트가 meta.tf_min 으로 계산한다.
 */
const path = require('path');
const fs = require('fs');
const duckdb = require('duckdb');
const { ARTIFACTS_ROOT } = require('../config/constants');

const db = new duckdb.Database(':memory:');

function query(sql) {
  return new Promise((resolve, reject) => {
    db.all(sql, (err, rows) => (err ? reject(err) : resolve(rows)));
  });
}

function plain(row) {
  const out = {};
  for (const [k, v] of Object.entries(row)) out[k] = typeof v === 'bigint' ? Number(v) : v;
  return out;
}

const ID_RE = /^[A-Za-z0-9_.-]+$/;
function runDir(strategy, runId) {
  if (!ID_RE.test(strategy) || !ID_RE.test(runId)) throw new Error('잘못된 run 식별자');
  return path.join(ARTIFACTS_ROOT, strategy, runId);
}

function readMeta(dir) {
  const p = path.join(dir, 'meta.json');
  if (!fs.existsSync(p)) return null;
  return JSON.parse(fs.readFileSync(p, 'utf8'));
}

/** artifacts/ 아래 모든 run — meta.json 이 있는 디렉터리만 */
function listRuns() {
  if (!fs.existsSync(ARTIFACTS_ROOT)) return [];
  const runs = [];
  for (const strategy of fs.readdirSync(ARTIFACTS_ROOT)) {
    const sdir = path.join(ARTIFACTS_ROOT, strategy);
    if (!fs.statSync(sdir).isDirectory()) continue;
    for (const runId of fs.readdirSync(sdir)) {
      const dir = path.join(sdir, runId);
      if (!fs.statSync(dir).isDirectory()) continue;
      const meta = readMeta(dir);
      if (!meta) continue;
      runs.push({
        strategy, run_id: runId,
        symbol: meta.symbol, tf_min: meta.tf_min, n_trades: meta.n_trades,
        period: meta.period, kind: meta.kind,
        files: ['trades', 'markers', 'bands', 'equity', 'channel'].filter((f) => fs.existsSync(path.join(dir, `${f}.csv`)))
          .concat(fs.existsSync(path.join(dir, 'states.parquet')) ? ['states'] : []),
      });
    }
  }
  return runs.sort((a, b) => a.strategy.localeCompare(b.strategy) || a.run_id.localeCompare(b.run_id));
}

/** CSV 한 파일 → 행 배열. `timeCols` 는 epoch 초로 변환한다 */
async function readCsv(dir, name, timeCols) {
  const p = path.join(dir, `${name}.csv`);
  if (!fs.existsSync(p)) return null;
  const file = p.replace(/\\/g, '/');
  const cols = (await query(`DESCRIBE SELECT * FROM read_csv('${file}', auto_detect=true)`)).map((r) => r.column_name);
  const select = cols.map((c) =>
    timeCols.includes(c) ? `epoch("${c}"::TIMESTAMP)::BIGINT AS "${c}"` : `"${c}"`
  ).join(', ');
  const orderBy = timeCols.find((c) => cols.includes(c)) || cols[0];
  const rows = await query(`SELECT ${select} FROM read_csv('${file}', auto_detect=true) ORDER BY "${orderBy}"`);
  return rows.map(plain);
}

/** run 하나 — meta + 있는 파일 전부 */
async function getRun(strategy, runId) {
  const dir = runDir(strategy, runId);
  const meta = readMeta(dir);
  if (!meta) return null;
  const [trades, markers, bands, equity, channel] = await Promise.all([
    readCsv(dir, 'trades', ['entry_time', 'exit_time']),
    readCsv(dir, 'markers', ['time']),
    readCsv(dir, 'bands', ['time']),
    readCsv(dir, 'equity', ['time']),
    readCsv(dir, 'channel', ['time']),
  ]);
  const hasStates = fs.existsSync(path.join(dir, 'states.parquet'));
  return { strategy, run_id: runId, meta, trades, markers, bands, equity, channel, has_states: hasStates };
}

const STATE_COLS = ['vr', 'mom', 'ppnl', 'gbm_core', 'gbm_cusum', 'core', 'cusum', 'agree'];
const DUCK_INTERVAL = {
  '1m': '1 minute', '5m': '5 minutes', '15m': '15 minutes', '30m': '30 minutes',
  '1h': '1 hour', '4h': '4 hours', '1d': '1 day',
};

/**
 * 봉별 상태 — 버퍼 범위만, 요청 해상도로 접어서.
 *   1m: 원값 (1/0/−1). agree 는 0~5 또는 −1
 *   그 외: 봉 안 1m 중 마스크 있는 것의 on 비율(0~1, 없으면 null). agree 는 평균. cov = 마스크 있는 비율
 * 캔들과 같은 time_bucket 이라 봉 시각이 일치한다. 값의 의미(on 비율)는 클라이언트가 알파로 그린다.
 */
async function getStates(strategy, runId, { start, end, interval = '1m' }) {
  const p = path.join(runDir(strategy, runId), 'states.parquet');
  if (!fs.existsSync(p)) return null;
  if (!(interval in DUCK_INTERVAL)) throw new Error(`지원하지 않는 해상도: ${interval}`);
  const file = p.replace(/\\/g, '/');
  const where = [];
  if (start) where.push(`timestamp >= '${new Date(start).toISOString().slice(0, 19)}'::TIMESTAMP`);
  if (end) where.push(`timestamp < '${new Date(end).toISOString().slice(0, 19)}'::TIMESTAMP`);
  const whereSql = where.length ? `WHERE ${where.join(' AND ')}` : '';
  let sql;
  if (interval === '1m') {
    sql = `SELECT epoch(timestamp)::BIGINT AS time, ${STATE_COLS.join(', ')} FROM read_parquet('${file}') ${whereSql} ORDER BY 1`;
  } else {
    const bucket = `time_bucket(INTERVAL '${DUCK_INTERVAL[interval]}', timestamp)`;
    const agg = STATE_COLS.map((c) => (c === 'agree'
      ? `avg(CASE WHEN agree >= 0 THEN agree END) AS agree`
      : `avg(CASE WHEN ${c} >= 0 THEN ${c}::DOUBLE END) AS ${c}`)).join(', ');
    sql = `SELECT epoch(${bucket})::BIGINT AS time, ${agg},
                  avg(CASE WHEN agree >= 0 THEN 1.0 ELSE 0.0 END) AS cov
             FROM read_parquet('${file}') ${whereSql} GROUP BY 1 ORDER BY 1`;
  }
  const rows = await query(sql);
  return rows.map(plain);
}

module.exports = { listRuns, getRun, getStates };
